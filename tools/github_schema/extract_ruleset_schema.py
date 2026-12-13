# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Extract the POST repository ruleset request and its local schema dependencies.

The I/O deadline is cooperative. The extractor checks it before open, fstat,
and each read or write, and after closing on success. A blocked call can
outlast it. Asynchronous interrupts such as a signal-triggered KeyboardInterrupt
are outside this model. Opening files requires O_NONBLOCK and O_CLOEXEC.
Writing also requires O_NOFOLLOW.

--slice requires --output at a path that does not resolve to the tracked
fixture, skips the full description's size and SHA-256 checks, and marks the
fixture unverified. The fixture source pin test rejects such a fixture.
"""

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import stat
from collections.abc import Iterator
from time import monotonic
from types import MappingProxyType

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "github-rest" / "repository-ruleset-request.json"
REPOSITORY = "https://github.com/github/rest-api-description"
DESCRIPTION_PATH = "descriptions/api.github.com/api.github.com.2026-03-10.json"
DESCRIPTION_SIZE = 14_486_488
MAX_INPUT_BYTES = 32 * 1024 * 1024
IO_CHUNK_BYTES = 64 * 1024
IO_TIMEOUT_SECONDS = 5
MAX_SCHEMA_NODES = 100_000
RULESET_PATH = "/repos/{owner}/{repo}/rulesets"
SCHEMA_PREFIX = "#/components/schemas/"
# OpenAPI Specification 3.0.3 section 4.7.24 (Schema Object), subsections 4.7.24.1
# (Properties) and 4.7.24.2 (Fixed Fields): only these keywords carry Schema Objects.
SCHEMA_KEYWORDS = MappingProxyType({
    "properties": "map",
    "additionalProperties": "schema",
    "items": "schema",
    "allOf": "list",
    "anyOf": "list",
    "oneOf": "list",
    "not": "schema",
})


def extract_digest(payload: dict) -> str:
    """Hash sorted, compact JSON serialized as UTF-8."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _enqueue_subschemas(node: dict, pending: list) -> None:
    """Queue schema-valued children of node permitted by SCHEMA_KEYWORDS."""
    for keyword, kind in SCHEMA_KEYWORDS.items():  # Bound: seven OpenAPI 3.0.3 schema-valued keywords.
        value = node.get(keyword)
        if kind == "map" and isinstance(value, dict):
            pending.extend(value.values())
        elif kind == "list" and isinstance(value, list):
            pending.extend(value)
        elif kind == "schema" and isinstance(value, dict):
            pending.append(value)


def schema_closure(request: dict, schemas: dict) -> dict:
    """Collect local component schemas reachable from request via SCHEMA_KEYWORDS.

    Walk only the OpenAPI 3.0.3 Schema Object allow-list in SCHEMA_KEYWORDS:
    properties and its values, additionalProperties when a dict, items, allOf,
    anyOf, oneOf, and not. Literal values such as example, default, enum,
    description, and any other unlisted keyword are never walked. Raise
    ValueError on a non-string or unresolved $ref, or when the walk exceeds
    MAX_SCHEMA_NODES.
    """
    pending = [request]
    closure = {}
    for _ in range(MAX_SCHEMA_NODES):  # Bound: visit at most MAX_SCHEMA_NODES schema nodes.
        if not pending:
            break
        node = pending.pop()
        if not isinstance(node, dict):
            continue
        if "$ref" in node:
            ref = node["$ref"]
            if not isinstance(ref, str):
                raise ValueError(f"schema reference must be a string, got {type(ref).__name__}")
            name = ref.removeprefix(SCHEMA_PREFIX)
            if name == ref or name not in schemas:
                raise ValueError(f"unresolved schema reference: {ref}")
            if name not in closure:
                closure[name] = schemas[name]
                pending.append(schemas[name])
        _enqueue_subschemas(node, pending)
    if pending:
        raise ValueError(f"schema closure exceeds {MAX_SCHEMA_NODES} nodes")
    return closure


def _check_deadline(path: pathlib.Path, deadline: float) -> None:
    """Raise if the cooperative deadline has elapsed."""
    if monotonic() >= deadline:
        raise TimeoutError(f"{path}: I/O deadline exceeded")


def _open_file(path: pathlib.Path, flags: int) -> int:
    """Open with nonblocking and close-on-exec flags and transfer ownership to the caller."""
    if not hasattr(os, "O_NONBLOCK") or not hasattr(os, "O_CLOEXEC"):
        raise OSError(f"{path}: opening a file requires O_NONBLOCK and O_CLOEXEC")
    flags |= os.O_NONBLOCK | os.O_CLOEXEC | getattr(os, "O_BINARY", 0)
    return os.open(path, flags, 0o644)


def _require_regular_file(fd: int, path: pathlib.Path, purpose: str) -> None:
    """Reject an opened descriptor unless it refers to a regular file."""
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise ValueError(f"{path}: {purpose} is not a regular file")


@contextlib.contextmanager
def _regular_file_descriptor(path: pathlib.Path, flags: int, deadline: float, purpose: str) -> Iterator[int]:
    """Own the descriptor from open through fstat, the caller's I/O, and close.

    Attempt one close per successful open on ordinary paths. On failure,
    suppress a close OSError and propagate the first error. On success,
    propagate a close error or check the deadline after closing.

    A signal-triggered KeyboardInterrupt during error-path close becomes the
    raised exception. An interrupt between statements can leave the descriptor open.
    """
    _check_deadline(path, deadline)
    fd = _open_file(path, flags)
    try:
        _check_deadline(path, deadline)
        _require_regular_file(fd, path, purpose)
        yield fd
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.close(fd)
    _check_deadline(path, deadline)


def _read_description_bytes(path: pathlib.Path, limit: int) -> bytearray:
    """Read a regular file in chunks, allowing one extra byte to detect overflow.

    Check the cooperative deadline before each read and after closing on success.
    """
    deadline = monotonic() + IO_TIMEOUT_SECONDS
    with _regular_file_descriptor(path, os.O_RDONLY, deadline, "description") as fd:
        data = bytearray()
        for _ in range(limit + 1):  # Bound: each nonempty read adds at least one byte.
            remaining = limit + 1 - len(data)
            if remaining == 0:
                break
            _check_deadline(path, deadline)
            chunk = os.read(fd, min(remaining, IO_CHUNK_BYTES))
            if not chunk:
                break
            data.extend(chunk)
    return data


def read_description(path: pathlib.Path, expected_sha256: str, expected_size: int, sliced: bool) -> dict:
    """Decode bounded input and verify the full description's size and SHA-256.

    --slice skips comparing the input against the full description's size
    and SHA-256. The declared size must still be in range, and the slice
    has the same maximum byte limit. Extraction marks that fixture
    unverified, and the fixture source pin test rejects it. Convert a JSON
    decoding RecursionError into ValueError.
    """
    if not 0 < expected_size <= MAX_INPUT_BYTES:
        raise ValueError(f"description size must be from 1 to {MAX_INPUT_BYTES} bytes")
    limit = MAX_INPUT_BYTES if sliced else expected_size
    data = _read_description_bytes(path, limit)
    if sliced:
        if len(data) > limit:
            raise ValueError(f"input slice exceeds {limit} bytes")
    elif len(data) != expected_size:
        raise ValueError(f"description size mismatch: expected {expected_size} bytes, read {len(data)}")
    elif (actual_sha256 := hashlib.sha256(data).hexdigest()) != expected_sha256:
        raise ValueError(f"description sha256 mismatch: expected {expected_sha256}, got {actual_sha256}")
    try:
        return json.loads(data)
    except RecursionError as error:
        raise ValueError("description JSON nests too deeply to decode") from error


def fixture_payload(description: dict, commit: str, sha256: str, sliced: bool) -> dict:
    """Build the fixture and mark the source digest unverified for a slice.

    Require both the request schema and components/schemas to be JSON objects
    before computing the referenced schema closure.
    """
    if sliced:
        request = description["request"]
    else:
        operation = description["paths"][RULESET_PATH]["post"]
        request = operation["requestBody"]["content"]["application/json"]["schema"]
    if not isinstance(request, dict):
        raise ValueError("request schema must be a JSON object")
    components = description["components"]
    if not isinstance(components, dict) or not isinstance(components["schemas"], dict):
        raise ValueError("components/schemas must be a JSON object")
    source = {
        "repository": REPOSITORY,
        "commit": commit,
        "path": DESCRIPTION_PATH,
        "sha256": sha256,
        "openapi": description["openapi"],
        "operation": f"POST {RULESET_PATH}",
    }
    if sliced:
        source["sha256_verified"] = False
    schemas = schema_closure(request, components["schemas"])
    payload = {"source": source, "request": request, "components": {"schemas": schemas}}
    return {**payload, "extract_digest": extract_digest(payload)}


def write_fixture(path: pathlib.Path, data: bytes) -> None:
    """Write a regular file in place, refusing a symlink at the final path component.

    Writing requires platform support for O_NOFOLLOW.
    Check the cooperative deadline before each write and after closing on success.

    The in-place write is non-atomic and can leave an empty or partial fixture.
    Git retains the committed version. O_TRUNC empties an existing regular file
    at open, before the fstat check, so an fstat failure leaves it empty.

    On Linux, a directory or a FIFO without a reader fails at open with EISDIR
    or ENXIO, respectively. If another non-regular output opens, the fstat check rejects it.

    New files use mode 0o644 before the umask or a default ACL applies.
    Existing regular files keep their inode and ordinary permission bits.
    """
    deadline = monotonic() + IO_TIMEOUT_SECONDS
    if not hasattr(os, "O_NOFOLLOW"):
        raise OSError(f"{path}: writing a fixture requires O_NOFOLLOW")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    with _regular_file_descriptor(path, flags, deadline, "output") as fd:
        view = memoryview(data)
        offset = 0
        for _ in range(len(view)):  # Bound: each successful write advances at least one byte.
            if offset == len(view):
                break
            _check_deadline(path, deadline)
            written = os.write(fd, view[offset:offset + IO_CHUNK_BYTES])
            if written == 0:
                raise OSError(f"{path}: writing the fixture made no progress")
            offset += written


def main() -> None:
    """Read CLI input and write the fixture after validating CLI options and extraction.

    Default --output to FIXTURE for a full description; require an explicit
    --output that does not resolve to FIXTURE when --slice is set.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("description", type=pathlib.Path)
    parser.add_argument("commit")
    parser.add_argument("sha256")
    parser.add_argument("--size", type=int, default=DESCRIPTION_SIZE, help="byte size of the full description")
    parser.add_argument(
        "--slice", action="store_true",
        help=(
            "read a request and components slice, skip the source size and SHA-256 checks, "
            "and mark it unverified (requires --output other than the tracked fixture)"
        ),
    )
    parser.add_argument(
        "--output", type=pathlib.Path, default=None,
        help="destination path (defaults to the tracked fixture unless --slice is set)",
    )
    args = parser.parse_args()
    try:
        if args.slice:
            if args.output is None or args.output.resolve() == FIXTURE.resolve():
                parser.error(f"--slice requires --output and must not resolve to {FIXTURE}")
        output = FIXTURE if args.output is None else args.output
        description = read_description(args.description, args.sha256, args.size, args.slice)
        fixture = fixture_payload(description, args.commit, args.sha256, args.slice)
        data = (json.dumps(fixture, indent=2, sort_keys=True) + "\n").encode("utf-8")
        write_fixture(output, data)
    except (OSError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
