# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the digest-pinned actionlint release binary from PATH.

For nonempty input, select the platform and locate actionlint with shutil.which.
Resolve the entry with os.path.realpath and read at most 64 MiB plus one byte
through a single descriptor after checking that it refers to a regular file.
The table contains SHA-256 digests of the executable members of the six v1.7.12
release archives verified against the release checksum list on 2026-12-03.
Write the verified bytes to a new file in a private temporary directory so a
change to the PATH entry or its target after verification cannot affect the
binary that runs. The subprocess has a 30-second timeout. The gate uses no
network.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import platform
import shutil
import stat
import subprocess
import tempfile

VERSION = "1.7.12"
BINARY_DIGESTS = {
    # actionlint_1.7.12_linux_amd64.tar.gz sha256: 8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
    ("Linux", "amd64"): ("actionlint", "c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"),
    # actionlint_1.7.12_linux_arm64.tar.gz sha256: 325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6
    ("Linux", "arm64"): ("actionlint", "ac0323433c2853ec3fb978c611430c5b3dc5d43c58d1a1ec031b00ab572beb60"),
    # actionlint_1.7.12_darwin_amd64.tar.gz sha256: 5b44c3bc2255115c9b69e30efc0fecdf498fdb63c5d58e17084fd5f16324c644
    ("Darwin", "amd64"): ("actionlint", "d1f7cee75ae2873609bd9567b4600bebc5315a5e733e73202987a44fafdd53b2"),
    # actionlint_1.7.12_darwin_arm64.tar.gz sha256: aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f
    ("Darwin", "arm64"): ("actionlint", "8db11704dc296f096216db4db65d86cd7f0ebfdf4c38453a1da276b137b88388"),
    # actionlint_1.7.12_windows_amd64.zip sha256: 6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9
    ("Windows", "amd64"): ("actionlint.exe", "54ca21be3de4c7cfa26914aa8b61bd76bf573ef3caac5f80d110558cdf241718"),
    # actionlint_1.7.12_windows_arm64.zip sha256: cadcf7ea4efe3a68728893813643cebe1185e5b1d4be5b96245f65c9a4d5ea41
    ("Windows", "arm64"): ("actionlint.exe", "dc172c9dd32275b4a563143a318a48c91dff44fabafb23b7d1a05ed9c106a488"),
}
MACHINE_ALIASES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
MAX_BINARY_BYTES = 64 * 1024 * 1024
ACTIONLINT_TIMEOUT_S = 30.0
INSTALL_HINT = (
    f"Install the actionlint {VERSION} release binary, for example with mise as aqua:rhysd/actionlint@{VERSION} "
    "with its install folder (not the mise shim, which resolves to mise itself) on PATH, "
    f"or the binary from the v{VERSION} release archive (a Go-built actionlint does not carry the release digest)."
)


class ActionlintUnavailable(RuntimeError):
    """The pinned tool or a usable lint result could not be obtained."""


def _binary_details() -> tuple[str, str, str]:
    """Return the release member name, platform name and digest for this host."""
    system, machine = platform.system(), platform.machine()
    key = system, MACHINE_ALIASES.get(machine.lower())
    if key not in BINARY_DIGESTS:
        raise ActionlintUnavailable(f"actionlint {VERSION} is unavailable for {system}/{machine}")
    member, digest = BINARY_DIGESTS[key]
    return member, f"{system}/{key[1]}", digest


def _read_binary(path: str) -> bytes:
    """Read a regular file through one descriptor, stopping at EOF or one byte over the cap."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ActionlintUnavailable(f"actionlint {VERSION} binary {path} is not a regular file")
        data = bytearray()
        limit = MAX_BINARY_BYTES + 1
        # A nonempty read advances by at least one byte.
        for _ in range(limit):
            chunk = os.read(fd, min(65536, limit - len(data)))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) == limit:
                break
        raise ActionlintUnavailable(f"actionlint {VERSION} binary {path} exceeds {MAX_BINARY_BYTES} bytes")
    finally:
        os.close(fd)


def _verified_binary(entry: str, platform_name: str, expected: str) -> bytes:
    """Resolve the PATH entry and return its bytes only if they match the release digest."""
    path = entry
    try:
        path = os.path.realpath(entry)
        data = _read_binary(path)
    except OSError as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} could not read binary {path}: {error}") from error
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ActionlintUnavailable(
            f"actionlint {VERSION} checksum mismatch for PATH entry {entry} resolved to {path} "
            f"on {platform_name} (expected {expected}, got {actual}). {INSTALL_HINT}"
        )
    return data


def _write_binary(path: pathlib.Path, data: bytes) -> None:
    """Create the executable copy exclusively and write the verified bytes."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o700)
    try:
        with os.fdopen(fd, "wb", closefd=False) as copy:
            copy.write(data)
    finally:
        os.close(fd)


def _format_findings(stdout: str, files: set[str]) -> dict[str, list[str]]:
    """Group validated JSON findings by their workflow paths relative to the run folder."""
    findings = json.loads(stdout)
    if not isinstance(findings, list) or not findings:
        raise ValueError("expected a nonempty array of findings")
    by_file: dict[str, list[str]] = {}
    for entry in findings:
        path = pathlib.Path(entry["filepath"]).as_posix()
        line, column = entry["line"], entry["column"]
        message, kind = entry["message"], entry["kind"]
        if path not in files or type(line) is not int or type(column) is not int:
            raise ValueError("unexpected path or position")
        if not isinstance(message, str) or not isinstance(kind, str):
            raise ValueError("expected string message and kind")
        by_file.setdefault(path, []).append(f"{path}:{line}:{column}: {message} [{kind}]")
    return by_file


def lint_workflows(folder: pathlib.Path, files: list[pathlib.Path], config: pathlib.Path) -> dict[str, list[str]]:
    """Lint the paths relative to folder and return formatted findings grouped by path."""
    if not files:
        return {}
    member, platform_name, digest = _binary_details()
    entry = shutil.which(member.removesuffix(".exe"))
    if entry is None:
        raise ActionlintUnavailable(f"actionlint {VERSION} is not on PATH. {INSTALL_HINT}")
    data = _verified_binary(entry, platform_name, digest)
    relative = [path.relative_to(folder).as_posix() for path in files]
    with tempfile.TemporaryDirectory() as directory:
        binary = pathlib.Path(directory) / member
        _write_binary(binary, data)
        command = [
            str(binary), "-no-color", "-shellcheck=", "-pyflakes=",
            "-config-file", str(config.resolve()), "-format", "{{json .}}",
            *[str(path.resolve()) for path in files],
        ]
        try:
            result = subprocess.run(
                command, cwd=folder, capture_output=True, encoding="utf-8", errors="replace",
                timeout=ACTIONLINT_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ActionlintUnavailable(f"actionlint {VERSION} execution failed: {error}") from error
    if result.returncode == 0:
        return {}
    stderr = result.stderr.partition("\n")[0].rstrip("\r") or "<empty stderr>"
    if result.returncode != 1:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc {result.returncode}: {stderr}")
    try:
        return _format_findings(result.stdout, set(relative))
    except (KeyError, TypeError, ValueError) as error:
        raise ActionlintUnavailable(f"actionlint {VERSION} rc 1, invalid JSON findings: {stderr}") from error
