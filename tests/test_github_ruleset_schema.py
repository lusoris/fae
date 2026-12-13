# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Verify the pinned GitHub ruleset schema and its extractor."""

import hashlib
import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from functools import partial
from types import ModuleType
from unittest import mock

from referencing import Registry
from referencing.jsonschema import DRAFT4

from test_renovate_preset import read_config
from tool_loader import ROOT, load_tool

EXTRACTOR = "tools/github_schema/extract_ruleset_schema.py"
FIXTURE = ROOT / "tests" / "fixtures" / "github-rest" / "repository-ruleset-request.json"
RULESET_PATH = "/repos/{owner}/{repo}/rulesets"
PINNED_SOURCE = {
    "repository": "https://github.com/github/rest-api-description",
    "commit": "ef7a4495e5650afb5bfd75fa2c07dd4621530cba",
    "path": "descriptions/api.github.com/api.github.com.2026-03-10.json",
    "sha256": "d4f76e375e011394bea25d9f33a360a1171e4c528cac0ca1dce192a6be95d38f",
    "openapi": "3.0.3",
    "operation": f"POST {RULESET_PATH}",
}
REFRESH = f"python3 -I -B {EXTRACTOR} DESCRIPTION COMMIT SHA256 --size BYTES"
SCHEMA_PREFIX = "#/components/schemas/"
FIXTURE_URI = "urn:fae:github-ruleset-fixture"
SYNTHETIC_COMMIT = "1" * 40
SYNTHETIC_SHA256 = "bbd1e3665212d2ad0a8ce7c4a3150f93beb195625cbc31b4bc7b019fa466ac0b"
SYNTHETIC_EXTRACT_DIGEST = "a97d9966f34b55427a42665dd8dcff8ed9b1a61ff7387b57d6c46775b4a6675d"


def _synthetic_description() -> dict:
    """Build two mutually referencing components and one unused component."""
    request = {"type": "object", "properties": {"rule": {"$ref": f"{SCHEMA_PREFIX}A"}}}
    schemas = {
        "A": {"type": "object", "properties": {"next": {"$ref": f"{SCHEMA_PREFIX}B"}}},
        "B": {"type": "array", "items": {"$ref": f"{SCHEMA_PREFIX}A"}},
        "Unused": {"type": "integer"},
    }
    return {
        "openapi": "3.0.3",
        "paths": {RULESET_PATH: {"post": {"requestBody": {"content": {"application/json": {"schema": request}}}}}},
        "components": {"schemas": schemas},
    }


def _canonical_json(data: dict) -> bytes:
    """Serialize a fixture payload for independent digest verification."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class GitHubRulesetSchemaTest(unittest.TestCase):
    def test_extract_digest_matches_fixture(self) -> None:
        """Check the digest of the request, components and source together."""
        payload = json.loads(read_config(FIXTURE))
        digest = payload.pop("extract_digest")
        self.assertEqual(hashlib.sha256(_canonical_json(payload)).hexdigest(), digest, f"Regenerate with {REFRESH}")

    def test_fixture_source_matches_pin(self) -> None:
        """Pin the source metadata of a fixture built from the full, SHA-256-verified description."""
        source = json.loads(read_config(FIXTURE))["source"]
        self.assertEqual(source, PINNED_SOURCE, f"Update the source pin and regenerate with {REFRESH}")

    def test_contributing_names_pinned_description_path(self) -> None:
        """Require CONTRIBUTING.md to name the extractor's pinned description path verbatim."""
        extractor = load_tool(EXTRACTOR)
        self.assertIn(extractor.DESCRIPTION_PATH, read_config(ROOT / "CONTRIBUTING.md"))

    def test_fixture_references_resolve_inside_its_components(self) -> None:
        """Resolve every reference from the request and all 36 bundled components."""
        fixture = json.loads(read_config(FIXTURE))
        schemas = fixture["components"]["schemas"]
        self.assertEqual(len(schemas), 36)
        registry = Registry().with_resource(FIXTURE_URI, DRAFT4.create_resource(fixture))
        resolver = registry.resolver(FIXTURE_URI)
        pending = [fixture["request"], schemas]
        for _ in range(100_000):
            if not pending:
                return
            node = pending.pop()
            if isinstance(node, dict):
                if "$ref" in node:
                    ref = node["$ref"]
                    self.assertTrue(ref.startswith(SCHEMA_PREFIX), ref)
                    self.assertEqual(resolver.lookup(ref).contents, schemas[ref.removeprefix(SCHEMA_PREFIX)])
                pending.extend(node.values())
            elif isinstance(node, list):
                pending.extend(node)
        self.fail("fixture schema exceeds the reference inspection bound")

    def _extract(
        self, description: dict, *, expected_sha256: str | None = None, expected_size: int | None = None,
        sliced: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], bytes | None]:
        """Run the extractor on a throwaway description and capture its output file."""
        data = _canonical_json(description)
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "description.json"
            output_path = pathlib.Path(directory) / "fixture.json"
            input_path.write_bytes(data)
            digest = expected_sha256 if expected_sha256 is not None else hashlib.sha256(data).hexdigest()
            size = len(data) if expected_size is None else expected_size
            result = self._run_extractor(input_path, output_path, digest, size, sliced=sliced)
            return result, output_path.read_bytes() if output_path.exists() else None

    def _run_extractor(
        self, input_path: pathlib.Path, output_path: pathlib.Path, digest: str, size: int, *, sliced: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """Run the extractor with an outer timeout, including for non-regular inputs."""
        command = [
            sys.executable, "-I", "-B", str(ROOT / EXTRACTOR), str(input_path), SYNTHETIC_COMMIT, digest,
            "--size", str(size), "--output", str(output_path),
        ]
        if sliced:
            command.append("--slice")
        return subprocess.run(command, capture_output=True, check=False, encoding="utf-8", timeout=10)

    def test_extractor_writes_pinned_fixture_for_cyclic_closure(self) -> None:
        """Keep both reachable components once each, omit the unused one and pin the serialized result."""
        description = _synthetic_description()
        schemas = description["components"]["schemas"]
        expected = {
            "source": {**PINNED_SOURCE, "commit": SYNTHETIC_COMMIT, "sha256": SYNTHETIC_SHA256},
            "request": {"type": "object", "properties": {"rule": {"$ref": f"{SCHEMA_PREFIX}A"}}},
            "components": {"schemas": {"A": schemas["A"], "B": schemas["B"]}},
            "extract_digest": SYNTHETIC_EXTRACT_DIGEST,
        }
        result, output = self._extract(description, expected_sha256=SYNTHETIC_SHA256, expected_size=401)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output, (json.dumps(expected, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    def test_extractor_marks_slice_sha256_unverified(self) -> None:
        """A slice skips the full size and digest checks and marks the digest unverified."""
        description = _synthetic_description()
        operation = description["paths"][RULESET_PATH]["post"]
        request = operation["requestBody"]["content"]["application/json"]["schema"]
        sliced = {"openapi": description["openapi"], "components": description["components"], "request": request}
        digest = "0" * 64
        result, output = self._extract(sliced, expected_sha256=digest, expected_size=1, sliced=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(output)
        source = json.loads(output)["source"]
        self.assertEqual(source["sha256"], digest)
        self.assertIs(source["sha256_verified"], False)

    def test_extractor_refuses_missing_reference(self) -> None:
        """Report a broken transitive reference before writing a fixture."""
        description = _synthetic_description()
        del description["components"]["schemas"]["B"]
        result, output = self._extract(description)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, f"unresolved schema reference: {SCHEMA_PREFIX}B\n")
        self.assertIsNone(output)

    def test_extractor_refuses_sha256_mismatch(self) -> None:
        """Refuse a correct-size description with the wrong digest."""
        bad_sha256 = "0" * 64
        result, output = self._extract(_synthetic_description(), expected_sha256=bad_sha256)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, f"description sha256 mismatch: expected {bad_sha256}, got {SYNTHETIC_SHA256}\n")
        self.assertIsNone(output)

    def test_extractor_refuses_size_mismatch(self) -> None:
        """Refuse a description with the correct digest but a different size."""
        result, output = self._extract(_synthetic_description(), expected_size=400)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "description size mismatch: expected 400 bytes, read 401\n")
        self.assertIsNone(output)

    def _assert_cli_value_error(
        self, description: dict, expected_error: str, *, sliced: bool = False,
    ) -> None:
        """Require CLI exit 1 with the exact diagnostic, no traceback and no written output."""
        result, output = self._extract(description, sliced=sliced)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, f"{expected_error}\n")
        self.assertNotIn("Traceback", result.stderr)
        self.assertIsNone(output)

    def _assert_slice_output_rejected(self, output_args: list[str]) -> None:
        """Require CLI exit 2 via parser.error for invalid --slice output options without changing FIXTURE."""
        before = read_config(FIXTURE)
        description = _synthetic_description()
        request = description["paths"][RULESET_PATH]["post"]["requestBody"]["content"]["application/json"]["schema"]
        sliced = {"openapi": description["openapi"], "components": description["components"], "request": request}
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "slice.json"
            input_path.write_bytes(_canonical_json(sliced))
            command = [
                sys.executable, "-I", "-B", str(ROOT / EXTRACTOR), str(input_path), SYNTHETIC_COMMIT,
                "0" * 64, "--size", "1", "--slice", *output_args,
            ]
            result = subprocess.run(
                command, capture_output=True, check=False, cwd=ROOT, encoding="utf-8", timeout=10,
            )
        expected = f"extract_ruleset_schema.py: error: --slice requires --output and must not resolve to {FIXTURE}"
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("usage: extract_ruleset_schema.py "))
        self.assertEqual(result.stderr.splitlines()[-1], expected)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(read_config(FIXTURE), before)

    def test_extractor_walks_schema_keywords_and_keeps_literal_refs(self) -> None:
        """Walk the OpenAPI 3.0.3 schema keywords while keeping $ref inside example and default literals."""
        names = ("AddProp", "All", "Any", "Item", "Not", "One", "Prop")
        schemas = {name: {"type": "string"} for name in (*names, "Unused")}
        request = {
            "type": "object",
            "additionalProperties": False,
            "example": {"$ref": "example.txt"},
            "default": {"$ref": "default.txt"},
            "properties": {
                "prop": {"$ref": f"{SCHEMA_PREFIX}Prop"},
                "bag": {"type": "object", "additionalProperties": {"$ref": f"{SCHEMA_PREFIX}AddProp"}},
                "list": {"type": "array", "items": {"$ref": f"{SCHEMA_PREFIX}Item"}},
                "denied": {"not": {"$ref": f"{SCHEMA_PREFIX}Not"}},
            },
            "allOf": [{"$ref": f"{SCHEMA_PREFIX}All"}],
            "anyOf": [{"$ref": f"{SCHEMA_PREFIX}Any"}],
            "oneOf": [{"$ref": f"{SCHEMA_PREFIX}One"}],
        }
        description = {
            "openapi": "3.0.3",
            "paths": {RULESET_PATH: {"post": {"requestBody": {"content": {"application/json": {"schema": request}}}}}},
            "components": {"schemas": schemas},
        }
        result, output = self._extract(description)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIsNotNone(output)
        written = json.loads(output)
        self.assertEqual(written["request"]["example"], {"$ref": "example.txt"})
        self.assertEqual(written["request"]["default"], {"$ref": "default.txt"})
        self.assertEqual(set(written["components"]["schemas"]), set(names))

    def test_extractor_refuses_non_string_ref(self) -> None:
        """Report a non-string $ref without a traceback or output file."""
        description = _synthetic_description()
        request = description["paths"][RULESET_PATH]["post"]["requestBody"]["content"]["application/json"]["schema"]
        request["properties"]["rule"]["$ref"] = 7
        self._assert_cli_value_error(description, "schema reference must be a string, got int")

    def test_extractor_refuses_deeply_nested_slice_json(self) -> None:
        """Convert a JSON decoder RecursionError on deeply nested --slice input into a CLI diagnostic."""
        nested = b"[" * 100_000 + b"]" * 100_000
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "nested.json"
            output_path = pathlib.Path(directory) / "fixture.json"
            input_path.write_bytes(nested)
            result = self._run_extractor(input_path, output_path, SYNTHETIC_SHA256, 1, sliced=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, "description JSON nests too deeply to decode\n")
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(output_path.exists())

    def test_extractor_refuses_non_object_request(self) -> None:
        """Refuse a scalar request schema before computing the closure or writing output."""
        sliced = {"openapi": "3.0.3", "components": {"schemas": {}}, "request": 42}
        self._assert_cli_value_error(sliced, "request schema must be a JSON object", sliced=True)

    def test_extractor_refuses_non_object_components_schemas(self) -> None:
        """Refuse non-object components or components/schemas before computing the closure."""
        for components in (42, {"schemas": 42}):  # Bound: non-dict components and non-dict schemas.
            with self.subTest(components=components):
                sliced = {"openapi": "3.0.3", "components": components, "request": {"type": "object"}}
                self._assert_cli_value_error(sliced, "components/schemas must be a JSON object", sliced=True)

    def test_extractor_accepts_object_request_without_references(self) -> None:
        """Keep an object request schema with zero references valid."""
        request = {"type": "object", "properties": {"name": {"type": "string"}}}
        sliced = {"openapi": "3.0.3", "components": {"schemas": {"Unused": {"type": "integer"}}}, "request": request}
        result, output = self._extract(sliced, sliced=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(output)
        written = json.loads(output)
        self.assertEqual(written["request"], request)
        self.assertEqual(written["components"]["schemas"], {})

    def test_extractor_refuses_slice_without_output(self) -> None:
        """Require --output when --slice is set and leave the tracked fixture untouched."""
        self._assert_slice_output_rejected([])

    def test_extractor_refuses_slice_output_at_tracked_fixture(self) -> None:
        """Refuse --slice when --output resolves to the tracked fixture path."""
        for target in (FIXTURE, FIXTURE.relative_to(ROOT)):  # Bound: absolute and relative fixture paths.
            with self.subTest(target=target):
                self._assert_slice_output_rejected(["--output", str(target)])

    def test_extractor_defaults_full_refresh_output_to_fixture(self) -> None:
        """Keep FIXTURE as the default output path for a full-description refresh."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "description.json"
            output_path = pathlib.Path(directory) / "default-fixture.json"
            input_path.write_bytes(_canonical_json(_synthetic_description()))
            argv = ["extract_ruleset_schema.py", str(input_path), SYNTHETIC_COMMIT, SYNTHETIC_SHA256, "--size", "401"]
            with (
                mock.patch.object(extractor, "FIXTURE", output_path),
                mock.patch.object(sys, "argv", argv),
            ):
                extractor.main()
            self.assertEqual(json.loads(output_path.read_bytes())["extract_digest"], SYNTHETIC_EXTRACT_DIGEST)

    @unittest.skipUnless(os.name == "posix", "requires a POSIX FIFO")
    def test_extractor_refuses_fifo_without_waiting_for_a_writer(self) -> None:
        """Reject a description FIFO with no writer before the subprocess timeout."""
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "description.fifo"
            output_path = pathlib.Path(directory) / "fixture.json"
            os.mkfifo(input_path)
            try:
                result = self._run_extractor(input_path, output_path, SYNTHETIC_SHA256, 401)
            except subprocess.TimeoutExpired:
                self.fail("extractor blocked on a description FIFO with no writer")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, f"{input_path}: description is not a regular file\n")
            self.assertFalse(output_path.exists())

    def test_extractor_refuses_directory_output(self) -> None:
        """Refuse a directory at the output path and leave it intact."""
        data = _canonical_json(_synthetic_description())
        with tempfile.TemporaryDirectory() as directory:
            input_path = pathlib.Path(directory) / "description.json"
            input_path.write_bytes(data)
            output_path = pathlib.Path(directory) / "fixture.json"
            output_path.mkdir()
            result = self._run_extractor(input_path, output_path, SYNTHETIC_SHA256, len(data))
            self.assertEqual(result.returncode, 1)
            self.assertIn(str(output_path), result.stderr)
            self.assertTrue(output_path.is_dir())

    @unittest.skipUnless(os.name == "posix", "requires POSIX final-component symlink refusal")
    def test_extractor_refuses_symlink_output(self) -> None:
        """Leave the final symlink and its referent intact when the output open fails."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            referent = pathlib.Path(directory) / "original.json"
            referent.write_bytes(b"original")
            path = referent.with_name("fixture.json")
            path.symlink_to(referent)
            with self.assertRaises(OSError):
                extractor.write_fixture(path, b"replacement")
            self.assertTrue(path.is_symlink())
            self.assertEqual(referent.read_bytes(), b"original")

    @contextmanager
    def _expect_descriptor_close(self, extractor: ModuleType, close_error: OSError | None = None) -> Iterator[None]:
        """Record close arguments while the test owns the backing descriptor; raise close_error from close."""
        with tempfile.TemporaryFile() as backing_file:
            descriptor = backing_file.fileno()
            closed = []

            def close(fd: int) -> None:
                closed.append(fd)
                if close_error is not None:
                    raise close_error

            with (
                mock.patch.object(extractor.os, "open", return_value=descriptor) as opened,
                mock.patch.object(extractor.os, "close", side_effect=close),
            ):
                yield
            opened.assert_called_once()
            self.assertEqual(closed, [descriptor])

    def test_extractor_closes_input_after_buffer_allocation_error(self) -> None:
        """Close the read descriptor once when buffer allocation raises MemoryError."""
        extractor = load_tool(EXTRACTOR)
        with (
            self._expect_descriptor_close(extractor),
            mock.patch.object(extractor, "bytearray", side_effect=MemoryError, create=True),
            self.assertRaises(MemoryError),
        ):
            extractor.read_description(pathlib.Path("description.json"), SYNTHETIC_SHA256, 1, False)

    def test_extractor_closes_output_after_first_write_error(self) -> None:
        """Close the write descriptor once when the first write raises."""
        extractor = load_tool(EXTRACTOR)
        with (
            self._expect_descriptor_close(extractor),
            mock.patch.object(extractor.os, "write", side_effect=OSError("write failed")) as write,
            self.assertRaisesRegex(OSError, "write failed"),
        ):
            extractor.write_fixture(pathlib.Path("fixture.json"), b"fixture")
        write.assert_called_once()

    def test_extractor_closes_descriptors_after_fstat_error(self) -> None:
        """Close either descriptor once when inspecting the opened file raises."""
        extractor = load_tool(EXTRACTOR)
        for writing in (False, True):  # Bound: one read and one write.
            with (
                self.subTest(writing=writing),
                self._expect_descriptor_close(extractor),
                mock.patch.object(extractor.os, "fstat", side_effect=OSError("fstat failed")),
                self.assertRaisesRegex(OSError, "fstat failed"),
            ):
                self._read_or_write(extractor, writing)

    @staticmethod
    def _read_or_write(extractor: ModuleType, writing: bool) -> None:
        """Write a fixture or read a one-byte description at fixture.json."""
        path = pathlib.Path("fixture.json")
        if writing:
            extractor.write_fixture(path, b"fixture")
        else:
            extractor.read_description(path, SYNTHETIC_SHA256, 1, False)

    def test_extractor_close_error_keeps_the_first_error(self) -> None:
        """A close error after a failed fstat leaves the fstat error; after a complete read or write it is raised."""
        extractor = load_tool(EXTRACTOR)
        fstat_failure = mock.patch.object(extractor.os, "fstat", side_effect=OSError("fstat failed"))
        cases = ((fstat_failure, "fstat failed"), (nullcontext(), "close failed"))
        for failure, expected in cases:  # Bound: two cases.
            for writing in (False, True):  # Bound: one read and one write.
                with (
                    self.subTest(expected=expected, writing=writing),
                    self._expect_descriptor_close(extractor, OSError("close failed")),
                    failure,
                    self.assertRaisesRegex(OSError, expected),
                ):
                    self._read_or_write(extractor, writing)

    @contextmanager
    def _expect_timeout_after_io(self, extractor: ModuleType, method: str) -> Iterator[None]:
        """Advance the clock after the first I/O call and require a timeout before the next."""
        clock = mock.Mock(return_value=0)
        operation = getattr(extractor.os, method)

        def call_then_expire(descriptor: int, argument: int | memoryview) -> bytes | int:
            result = operation(descriptor, argument)
            clock.return_value = extractor.IO_TIMEOUT_SECONDS
            return result

        with (
            mock.patch.object(extractor, "IO_CHUNK_BYTES", 4),
            mock.patch.object(extractor, "monotonic", clock),
            mock.patch.object(extractor.os, method, wraps=call_then_expire) as calls,
            self.assertRaisesRegex(TimeoutError, "I/O deadline exceeded"),
        ):
            yield
        calls.assert_called_once()

    def test_extractor_refuses_expired_read(self) -> None:
        """Report expiry after one read, whether it returns a chunk or EOF."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "description.json"
            for data in (b"abcdef", b""):  # Bound: one multi-chunk input and one empty input.
                with self.subTest(data=data):
                    path.write_bytes(data)
                    with self._expect_timeout_after_io(extractor, "read"):
                        extractor._read_description_bytes(path, 6)

    def test_extractor_refuses_expired_write(self) -> None:
        """Report expiry after one write, leaving only the bytes already written."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "fixture.json"
            for data in (b"abcdef", b"abcd"):  # Bound: one multi-chunk write and one single-chunk write.
                with self.subTest(data=data):
                    path.write_bytes(b"previous fixture")
                    with self._expect_timeout_after_io(extractor, "write"):
                        extractor.write_fixture(path, data)
                    self.assertEqual(path.read_bytes(), b"abcd")

    def test_extractor_retries_short_writes(self) -> None:
        """Advance by the count returned by each write until the whole fixture is written."""
        extractor = load_tool(EXTRACTOR)
        write = os.write
        data = b"abcdefg"
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "fixture.json"
            with mock.patch.object(extractor.os, "write", side_effect=lambda fd, chunk: write(fd, chunk[:2])):
                extractor.write_fixture(path, data)
            self.assertEqual(path.read_bytes(), data)

    @unittest.skipUnless(os.name == "posix", "the extractor requires O_NONBLOCK and O_NOFOLLOW")
    def test_extractor_passes_mode_0644_to_open(self) -> None:
        """Ask open for mode 0644, which the umask or a default ACL may narrow, and write the fixture."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "fixture.json"
            with mock.patch.object(extractor.os, "open", wraps=os.open) as opened:
                extractor.write_fixture(path, b"fixture")
            opened.assert_called_once()
            self.assertEqual(opened.call_args.args[2], 0o644)
            self.assertEqual(path.read_bytes(), b"fixture")

    def test_extractor_refuses_expiry_before_fstat(self) -> None:
        """Close once without fstat when the deadline expires during open, for reading and writing."""
        extractor = load_tool(EXTRACTOR)
        for writing in (False, True):  # Bound: one read and one write.
            clock = mock.Mock(return_value=0)
            with (
                self.subTest(writing=writing),
                self._expect_descriptor_close(extractor),
                mock.patch.object(extractor, "monotonic", clock),
                mock.patch.object(extractor.os, "fstat") as fstat,
                self.assertRaisesRegex(TimeoutError, "I/O deadline exceeded"),
            ):
                descriptor = extractor.os.open.return_value
                extractor.os.open.side_effect = partial(self._expire_then_return, clock, extractor, descriptor)
                self._read_or_write(extractor, writing)
            fstat.assert_not_called()

    @staticmethod
    def _expire_then_return(clock: mock.Mock, extractor: ModuleType, descriptor: int, *_: object) -> int:
        """Stand in for open: move the clock to the deadline and return the test-owned descriptor."""
        clock.return_value = extractor.IO_TIMEOUT_SECONDS
        return descriptor

    def test_extractor_truncates_existing_output_before_fstat(self) -> None:
        """An fstat error after opening an existing fixture leaves it empty."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "fixture.json"
            path.write_bytes(b"previous fixture")
            with (
                mock.patch.object(extractor.os, "fstat", side_effect=OSError("fstat failed")),
                self.assertRaisesRegex(OSError, "fstat failed"),
            ):
                extractor.write_fixture(path, b"replacement")
            self.assertEqual(path.read_bytes(), b"")

    @unittest.skipUnless(os.name == "posix", "requires POSIX file modes and inode numbers")
    def test_extractor_keeps_existing_output_mode_and_inode(self) -> None:
        """Truncate the existing fixture in place while preserving mode 0640."""
        extractor = load_tool(EXTRACTOR)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "fixture.json"
            path.write_bytes(b"previous fixture")
            path.chmod(0o640)
            inode = path.stat().st_ino
            extractor.write_fixture(path, b"new")
            result = path.stat()
            self.assertEqual(stat.S_IMODE(result.st_mode), 0o640)
            self.assertEqual(result.st_ino, inode)
            self.assertEqual(path.read_bytes(), b"new")
