#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Pack deterministic release artefacts and SHA256SUMS for lusoris/fae.

Validates ``--out`` before writing: if ``--out`` already exists it must be a real,
non-symlink directory with zero entries, and if absent it is created only after all
repository checks and ``git archive`` succeed, so any refused run writes no ``--out``
directory. Strips inherited ``GIT_*`` environment overrides via
``checkout_scope.tree.git_environment`` while preserving ``GIT_CONFIG_GLOBAL=os.devnull``
and ``GIT_CONFIG_NOSYSTEM="1"`` when already set to those fixture-isolation values.
Requires ``git status --porcelain`` to exit 0 with empty stdout and reads the 40-hex
commit ID from ``git rev-parse HEAD`` (each under a 30-second timeout). Resolves
``VERSION`` from ``GITHUB_REF_NAME`` with one leading ``v`` removed when
``GITHUB_REF_NAME`` is present in the environment (including empty), or from the first
12 characters of ``HEAD`` when ``GITHUB_REF_NAME`` is unset, requiring ``VERSION`` to
fullmatch ``[0-9A-Za-z][0-9A-Za-z.+-]{0,63}``. Reads ``handoff/MANIFEST.json`` via
``ge_mcp.pinlib.open_regular`` (up to 16 MiB), captures
``git archive --format=tar --prefix=fae-<VERSION>/ HEAD`` (120-second timeout, up to
512 MiB), compresses ``fae-<VERSION>.tar.gz`` with ``gzip.GzipFile`` (empty filename
and ``mtime=0``), copies ``handoff-MANIFEST.json``, hashes both files via
``ge_mcp.pinlib.sha256_file``, and writes ``SHA256SUMS`` (``<sha256>  <name>`` lines
sorted by file name). On CLI or packing failure, writes one ``release-pack: <reason>``
line to stderr and exits with status 2.
"""

from __future__ import annotations

import argparse
import gzip
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from typing import BinaryIO, NoReturn, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from checkout_scope import tree
    from ge_mcp import pinlib
finally:
    sys.path.pop(0)

GIT_TIMEOUT_S = 30
ARCHIVE_TIMEOUT_S = 120
CHUNK_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARGV = 64
COMMIT_RE = re.compile(r"[0-9a-f]{40}")
VERSION_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}")
MANIFEST_REL = Path("handoff") / "MANIFEST.json"
DIST_MANIFEST_NAME = "handoff-MANIFEST.json"
CHECKSUMS_NAME = "SHA256SUMS"


class PackError(Exception):
    """Raised when release packing refuses an invalid argument, tree state, or command error."""


class _ArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that turns CLI usage errors into PackError instead of multi-line banners."""

    def error(self, message: str) -> NoReturn:
        """Raise PackError with whitespace collapsed to one line."""
        raise PackError(" ".join(message.splitlines()))


def format_error_line(message: str) -> str:
    """Format an error text as one LF-terminated stderr line starting with 'release-pack: '."""
    single = " ".join(message.splitlines()).strip() or "pack failed"
    return f"release-pack: {single}\n"


def isolated_git_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Strip inherited GIT_* variables while preserving null-device global and no-system barriers."""
    source = os.environ if environ is None else environ
    if environ is None:
        env = tree.git_environment()
    else:
        # The comprehension visits at most len(source) environment entries.
        env = {key: value for key, value in source.items() if not key.startswith("GIT_")}
    if source.get("GIT_CONFIG_GLOBAL") == os.devnull:
        env["GIT_CONFIG_GLOBAL"] = os.devnull
    if source.get("GIT_CONFIG_NOSYSTEM") == "1":
        env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def parse_out_arg(argv: Sequence[str] | None) -> Path:
    """Parse CLI arguments within MAX_ARGV, rejecting empty or whitespace-only --out values."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) > MAX_ARGV:
        raise PackError(f"too many arguments ({len(args)} exceeds {MAX_ARGV})")
    parser = _ArgumentParser(prog="release-pack", description="Pack deterministic release artefacts.")
    parser.add_argument("--out", required=True, help="Destination directory for release artefacts.")
    parsed = parser.parse_args(args)
    if not parsed.out or not parsed.out.strip():
        raise PackError("--out must name a non-empty directory path")
    return Path(parsed.out)


def check_out_dir(out_dir: Path) -> None:
    """Refuse an existing --out path that is a symlink, not a directory, or non-empty."""
    try:
        info = out_dir.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise PackError(f"cannot inspect output path {out_dir}: {exc}") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise PackError(f"output path is not a directory: {out_dir}")
    try:
        with os.scandir(out_dir) as entries:
            has_entry = next(entries, None) is not None
    except OSError as exc:
        raise PackError(f"cannot list output directory {out_dir}: {exc}") from exc
    if has_entry:
        raise PackError(f"output directory is not empty: {out_dir}")


def run_git_text(root: Path, git_env: Mapping[str, str], args: Sequence[str]) -> str:
    """Run one Git subcommand in root under GIT_TIMEOUT_S and return its UTF-8 stdout."""
    subcommand = args[0] if args else "git"
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=root,
            env=dict(git_env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PackError(f"git {subcommand} failed: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise PackError(f"git {subcommand} failed: {detail}")
    return completed.stdout


def require_clean_head(root: Path, git_env: Mapping[str, str]) -> str:
    """Require a clean working tree via git status --porcelain and return the 40-hex HEAD commit."""
    status = run_git_text(root, git_env, ("status", "--porcelain"))
    if status:
        raise PackError("working tree is dirty")
    commit = run_git_text(root, git_env, ("rev-parse", "HEAD")).strip()
    if COMMIT_RE.fullmatch(commit) is None:
        raise PackError(f"unexpected git rev-parse HEAD output: {commit!r}")
    return commit


def resolve_version(commit: str, environ: Mapping[str, str]) -> str:
    """Resolve VERSION from GITHUB_REF_NAME (minus one leading 'v') when set, else 12-char commit."""
    raw_ref = environ.get("GITHUB_REF_NAME")
    version = raw_ref.removeprefix("v") if raw_ref is not None else commit[:12]
    if VERSION_RE.fullmatch(version) is None:
        raise PackError(f"invalid version {version!r}")
    return version


def read_manifest_bytes(root: Path) -> bytes:
    """Read handoff/MANIFEST.json as a regular non-symlink file within MAX_MANIFEST_BYTES."""
    manifest_path = root / MANIFEST_REL
    try:
        with pinlib.open_regular(manifest_path) as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise PackError(f"cannot read {MANIFEST_REL.as_posix()}: {exc}") from exc
    if len(data) > MAX_MANIFEST_BYTES:
        raise PackError(f"{MANIFEST_REL.as_posix()} exceeds {MAX_MANIFEST_BYTES} bytes")
    return data


def capture_git_tar(root: Path, git_env: Mapping[str, str], prefix: str, tar_tmp: BinaryIO) -> int:
    """Write git archive --format=tar --prefix=<prefix> HEAD to tar_tmp and return its byte size."""
    try:
        completed = subprocess.run(
            ["git", "archive", "--format=tar", f"--prefix={prefix}", "HEAD"],
            cwd=root,
            env=dict(git_env),
            stdout=tar_tmp,
            stderr=subprocess.PIPE,
            timeout=ARCHIVE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PackError(f"git archive failed: {exc}") from exc
    if completed.returncode != 0:
        stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        detail = stderr_text or f"exit {completed.returncode}"
        raise PackError(f"git archive failed: {detail}")
    try:
        tar_tmp.flush()
        size = os.fstat(tar_tmp.fileno()).st_size
        if size > MAX_ARCHIVE_BYTES:
            raise PackError(f"git archive output exceeds {MAX_ARCHIVE_BYTES} bytes")
        tar_tmp.seek(0)
    except OSError as exc:
        raise PackError(f"cannot inspect temporary tar archive: {exc}") from exc
    return size


def write_deterministic_gzip(tar_tmp: BinaryIO, tar_size: int, dest: Path) -> None:
    """Compress tar_size bytes from tar_tmp into dest with an empty gzip filename and mtime 0."""
    max_chunks = (tar_size + CHUNK_BYTES - 1) // CHUNK_BYTES
    remaining = tar_size
    try:
        with dest.open("wb") as raw_out:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0) as gz_out:
                # Stream at most max_chunks blocks of CHUNK_BYTES bytes each.
                for _ in range(max_chunks):
                    want = min(CHUNK_BYTES, remaining)
                    chunk = tar_tmp.read(want)
                    if len(chunk) != want:
                        raise PackError("temporary tar archive shrank during compression")
                    gz_out.write(chunk)
                    remaining -= len(chunk)
                if remaining != 0 or tar_tmp.read(1) != b"":
                    raise PackError("temporary tar archive changed size during compression")
    except OSError as exc:
        raise PackError(f"cannot write {dest.name}: {exc}") from exc


def write_outputs(
    out_dir: Path, tarball_name: str, tar_tmp: BinaryIO, tar_size: int, manifest_bytes: bytes,
) -> None:
    """Create out_dir and write the tarball, handoff-MANIFEST.json, and sorted SHA256SUMS."""
    asset_names = sorted((tarball_name, DIST_MANIFEST_NAME))
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        write_deterministic_gzip(tar_tmp, tar_size, out_dir / tarball_name)
        (out_dir / DIST_MANIFEST_NAME).write_bytes(manifest_bytes)
        lines: list[str] = []
        # Hash each of the two packed release files in sorted filename order.
        for name in asset_names:
            digest = pinlib.sha256_file(out_dir / name)
            lines.append(f"{digest}  {name}\n")
        (out_dir / CHECKSUMS_NAME).write_text("".join(lines), encoding="utf-8", newline="\n")
    except OSError as exc:
        raise PackError(f"cannot write release outputs to {out_dir}: {exc}") from exc


def pack_release(
    out: Path, *, root: Path | None = None, environ: Mapping[str, str] | None = None,
) -> Path:
    """Validate repository state and VERSION, then write deterministic release files into out."""
    repo_root = Path.cwd() if root is None else root
    env = os.environ if environ is None else environ
    git_env = isolated_git_env(env)
    out_dir = out if out.is_absolute() else repo_root / out
    check_out_dir(out_dir)
    commit = require_clean_head(repo_root, git_env)
    version = resolve_version(commit, env)
    manifest_bytes = read_manifest_bytes(repo_root)
    tarball_name = f"fae-{version}.tar.gz"
    try:
        with tempfile.TemporaryFile() as tar_tmp:
            tar_size = capture_git_tar(repo_root, git_env, f"fae-{version}/", tar_tmp)
            write_outputs(out_dir, tarball_name, tar_tmp, tar_size, manifest_bytes)
    except OSError as exc:
        raise PackError(f"cannot open temporary archive file: {exc}") from exc
    return out_dir


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entry point returning 0 on success or 2 with one 'release-pack: ' stderr line."""
    err_stream = sys.stderr if stderr is None else stderr
    try:
        out_arg = parse_out_arg(argv)
        pack_release(out_arg, root=root, environ=environ)
    except PackError as exc:
        err_stream.write(format_error_line(str(exc)))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
