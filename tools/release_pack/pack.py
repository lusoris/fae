#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Pack release artefacts and per-build SHA256SUMS for lusoris/fae.

Rejects CLI argument lists longer than ``MAX_ARGV`` (64) and empty or whitespace-only
``--out`` values, then normalizes ``--out`` lexically via ``os.path.abspath`` (relative
to ``root``, default ``Path.cwd()``) without following symlinks. Requires ``--out``'s
parent to exist as a directory; if ``--out`` already exists it must be a real,
non-symlink directory with zero entries, and if absent it is created only by renaming a
completed sibling staging directory into place at the end.

Strips all inherited ``GIT_*`` environment variables (via
``checkout_scope.tree.git_environment`` when ``environ`` is ``None``, or filtering
``GIT_*`` keys from an explicit ``environ`` mapping) and unconditionally sets
``GIT_CONFIG_GLOBAL=os.devnull`` and ``GIT_CONFIG_NOSYSTEM="1"`` on every Git command.
Requires ``git status --porcelain --untracked-files=all`` to exit 0 with empty stdout
and reads the 40-hex commit ID from ``git rev-parse HEAD`` (each under a 30-second
timeout). Resolves ``VERSION`` from ``GITHUB_REF_NAME`` with one leading ``v`` removed
when ``GITHUB_REF_NAME`` is present in the environment (including empty), or from the
first 12 characters of ``HEAD`` when ``GITHUB_REF_NAME`` is unset, requiring ``VERSION``
to fullmatch ``[0-9A-Za-z][0-9A-Za-z.+-]{0,63}``.

Reads ``handoff/MANIFEST.json`` via ``ge_mcp.pinlib.open_regular`` (up to 16 MiB),
streams ``git -c tar.umask=0022 archive --format=tar --prefix=fae-<VERSION>/ HEAD``
stdout through a pipe into an unlinked temporary file in bounded chunks (up to 1 MiB,
120-second deadline, up to 4 KiB of stderr reported on non-zero exit) and immediately
kills and reaps (5-second wait timeout) the process on timeout, error, or as soon as
the byte count exceeds 512 MiB without writing more than 512 MiB to disk. Stages
``fae-<VERSION>.tar.gz`` (compressed via ``gzip.GzipFile`` with empty filename and
``mtime=0``), ``handoff-MANIFEST.json``, the installable mod zip ``FS25_FAE.zip`` and
``SHA256SUMS`` (``<sha256>  <name>`` LF lines for those three files, sorted by file name,
hashed via ``ge_mcp.pinlib.sha256_file``) inside a
``tempfile.mkdtemp`` directory in ``--out``'s parent, then renames it onto ``--out``
(handling an existing empty ``--out`` on Windows and restoring it if the rename fails).
Removes the staging directory on any failure so a refused or failed run leaves no
staging directory, creates no new ``--out`` directory, and leaves any pre-existing
``--out`` directory untouched.

``release_pack.mod_zip`` builds the zip from the same captured tar, so from the committed
tree at ``HEAD``; the committed ``LICENSES/EUPL-1.2.txt`` goes in as ``LICENSE.txt``. It refuses
the run when that text or ``mod/modDesc.xml`` is missing or the latter's content
fails the checks listed in that module; when ``GITHUB_REF_NAME`` is present, the first three
parts of the modDesc version must equal ``VERSION`` cut before its first ``-`` or ``+``, so
pre-release and build suffixes are accepted and any other difference is refused.

Equal tarball, mod zip and ``SHA256SUMS`` bytes hold only for the same commit packed with the
same zlib build; ``SHA256SUMS`` checksums are computed from the bytes of each build,
with no byte-equality claim across runner images. On CLI or packing failure, ``main``
writes one ``release-pack: <reason>`` LF line to stderr and exits with status 2.
"""

from __future__ import annotations

import argparse
import contextlib
import gzip
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from collections.abc import Mapping, Sequence
from typing import BinaryIO, NoReturn, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from checkout_scope import tree
    from ge_mcp import pinlib
    from release_pack import mod_zip
finally:
    sys.path.pop(0)

GIT_TIMEOUT_S = 30
ARCHIVE_TIMEOUT_S = 120
ARCHIVE_KILL_TIMEOUT_S = 5
CHUNK_BYTES = 1024 * 1024
MAX_STDERR_BYTES = 4096
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARGV = 64
COMMIT_RE = re.compile(r"[0-9a-f]{40}")
VERSION_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}")
MANIFEST_REL = Path("handoff") / "MANIFEST.json"
DIST_MANIFEST_NAME = "handoff-MANIFEST.json"
CHECKSUMS_NAME = "SHA256SUMS"


PackError = mod_zip.PackError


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
    """Strip inherited GIT_* variables and enforce null-device global and no-system Git config."""
    if environ is None:
        env = tree.git_environment()
    else:
        # The comprehension visits at most len(environ) environment entries.
        env = {key: value for key, value in environ.items() if not key.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def parse_out_arg(argv: Sequence[str] | None) -> Path:
    """Parse CLI arguments within MAX_ARGV, rejecting empty or whitespace-only --out values."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) > MAX_ARGV:
        raise PackError(f"too many arguments ({len(args)} exceeds {MAX_ARGV})")
    parser = _ArgumentParser(prog="release-pack", description="Pack release artefacts and SHA256SUMS.")
    parser.add_argument("--out", required=True, help="Destination directory for release artefacts.")
    parsed = parser.parse_args(args)
    if not parsed.out or not parsed.out.strip():
        raise PackError("--out must name a non-empty directory path")
    return Path(parsed.out)


def check_out_dir(out_dir: Path) -> None:
    """Require out_dir's parent to be a directory and refuse a symlink, non-directory, or non-empty out_dir."""
    parent = out_dir.parent
    try:
        parent_info = parent.stat()
    except FileNotFoundError:
        raise PackError(f"output parent directory does not exist: {parent}") from None
    except OSError as exc:
        raise PackError(f"cannot inspect output parent {parent}: {exc}") from exc
    if not stat.S_ISDIR(parent_info.st_mode):
        raise PackError(f"output parent is not a directory: {parent}")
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
    """Require a clean working tree via git status --porcelain --untracked-files=all and return HEAD."""
    status = run_git_text(root, git_env, ("status", "--porcelain", "--untracked-files=all"))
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


def _kill_timed_out_process(proc: subprocess.Popen[bytes], timed_out: threading.Event) -> None:
    """Mark timed_out and kill proc when ARCHIVE_TIMEOUT_S elapses."""
    timed_out.set()
    with contextlib.suppress(OSError):
        proc.kill()


def _stop_process(proc: subprocess.Popen[bytes]) -> None:
    """Kill proc if still unreaped, close its stdout pipe, and wait up to ARCHIVE_KILL_TIMEOUT_S."""
    needs_wait = proc.returncode is None
    if needs_wait:
        with contextlib.suppress(OSError):
            proc.kill()
    stdout = proc.stdout
    if stdout is not None:
        with contextlib.suppress(OSError):
            stdout.close()
    if needs_wait:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=ARCHIVE_KILL_TIMEOUT_S)


def _read_archive_stderr(err_tmp: BinaryIO, returncode: int) -> str:
    """Read up to MAX_STDERR_BYTES from err_tmp and format a fallback exit status if empty."""
    try:
        err_tmp.seek(0)
        raw = err_tmp.read(MAX_STDERR_BYTES)
    except OSError:
        raw = b""
    text = raw.decode("utf-8", errors="replace").strip()
    return text or f"exit {returncode}"


def _stream_archive_stdout(
    proc: subprocess.Popen[bytes], tar_tmp: BinaryIO, limit: int,
) -> int:
    """Stream proc.stdout into tar_tmp in bounded chunks, stopping proc immediately above limit."""
    stdout = proc.stdout
    if stdout is None:
        _stop_process(proc)
        raise PackError("git archive failed: stdout pipe unavailable")
    total = 0
    # Each non-EOF read returns >= 1 byte, so at most limit + 2 reads reach EOF or exceed limit.
    for _ in range(limit + 2):
        want = min(CHUNK_BYTES, limit + 1 - total)
        chunk = stdout.read(want)
        if not chunk:
            return total
        total += len(chunk)
        if total > limit:
            _stop_process(proc)
            raise PackError(f"git archive output exceeds {limit} bytes")
        tar_tmp.write(chunk)
    _stop_process(proc)
    raise PackError(f"git archive output exceeds {limit} bytes")


def capture_git_tar(root: Path, git_env: Mapping[str, str], prefix: str, tar_tmp: BinaryIO) -> int:
    """Stream git -c tar.umask=0022 archive into tar_tmp within ARCHIVE_TIMEOUT_S and MAX_ARCHIVE_BYTES."""
    timed_out = threading.Event()
    try:
        with tempfile.TemporaryFile() as err_tmp:
            proc = subprocess.Popen(
                ["git", "-c", "tar.umask=0022", "archive", "--format=tar", f"--prefix={prefix}", "HEAD"],
                cwd=root,
                env=dict(git_env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=err_tmp,
            )
            timer = threading.Timer(ARCHIVE_TIMEOUT_S, _kill_timed_out_process, args=(proc, timed_out))
            timer.daemon = True
            timer.start()
            try:
                size = _stream_archive_stdout(proc, tar_tmp, MAX_ARCHIVE_BYTES)
                if proc.stdout is not None:
                    proc.stdout.close()
                returncode = proc.wait(timeout=ARCHIVE_KILL_TIMEOUT_S)
            finally:
                timer.cancel()
                _stop_process(proc)
            if timed_out.is_set():
                raise PackError(f"git archive failed: timed out after {ARCHIVE_TIMEOUT_S} seconds")
            if returncode != 0:
                raise PackError(f"git archive failed: {_read_archive_stderr(err_tmp, returncode)}")
        tar_tmp.flush()
        tar_tmp.seek(0)
    except PackError:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        if timed_out.is_set():
            raise PackError(f"git archive failed: timed out after {ARCHIVE_TIMEOUT_S} seconds") from exc
        raise PackError(f"git archive failed: {exc}") from exc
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


def _publish_staged_dir(staging_dir: Path, out_dir: Path) -> None:
    """Rename staging_dir onto out_dir, handling and restoring an existing empty out_dir on Windows."""
    removed_existing = False
    if os.name == "nt":
        check_out_dir(out_dir)
        if out_dir.exists():
            out_dir.rmdir()
            removed_existing = True
    try:
        os.replace(staging_dir, out_dir)
    except BaseException:
        if removed_existing:
            with contextlib.suppress(OSError):
                out_dir.mkdir()
        raise


def write_outputs(
    out_dir: Path, tarball_name: str, tar_tmp: BinaryIO, tar_size: int, manifest_bytes: bytes,
    *, prefix: str, tag_version: str | None,
) -> None:
    """Stage tarball, handoff-MANIFEST.json, mod zip and SHA256SUMS next to out_dir, then rename into place."""
    asset_names = sorted((tarball_name, DIST_MANIFEST_NAME, mod_zip.ZIP_NAME))
    try:
        staging_dir = Path(
            tempfile.mkdtemp(prefix=f".{out_dir.name}.staging-", dir=out_dir.parent)
        )
    except OSError as exc:
        raise PackError(f"cannot create staging directory in {out_dir.parent}: {exc}") from exc
    published = False
    try:
        mod_zip.write_mod_zip(tar_tmp, prefix, tag_version, staging_dir / mod_zip.ZIP_NAME)
        write_deterministic_gzip(tar_tmp, tar_size, staging_dir / tarball_name)
        (staging_dir / DIST_MANIFEST_NAME).write_bytes(manifest_bytes)
        lines: list[str] = []
        # Hash each of the three staged release files in sorted filename order.
        for name in asset_names:
            digest = pinlib.sha256_file(staging_dir / name)
            lines.append(f"{digest}  {name}\n")
        (staging_dir / CHECKSUMS_NAME).write_text("".join(lines), encoding="utf-8", newline="\n")
        _publish_staged_dir(staging_dir, out_dir)
        published = True
    except PackError:
        raise
    except OSError as exc:
        raise PackError(f"cannot write release outputs to {out_dir}: {exc}") from exc
    finally:
        if not published:
            with contextlib.suppress(OSError):
                shutil.rmtree(staging_dir)


def pack_release(
    out: Path, *, root: Path | None = None, environ: Mapping[str, str] | None = None,
) -> Path:
    """Validate repository state and VERSION, then stage and publish release artefacts into out.

    Repeated runs on the same commit with the same zlib build produce equal bytes; SHA256SUMS
    digests are taken from the bytes produced by each build, with no claim across runner images.
    """
    repo_root = Path.cwd() if root is None else root
    git_env = isolated_git_env(environ)
    env = os.environ if environ is None else environ
    raw_out = out if out.is_absolute() else repo_root / out
    out_dir = Path(os.path.abspath(raw_out))
    check_out_dir(out_dir)
    commit = require_clean_head(repo_root, git_env)
    version = resolve_version(commit, env)
    manifest_bytes = read_manifest_bytes(repo_root)
    tarball_name = f"fae-{version}.tar.gz"
    prefix = f"fae-{version}/"
    tag_version = version if "GITHUB_REF_NAME" in env else None
    try:
        with tempfile.TemporaryFile() as tar_tmp:
            tar_size = capture_git_tar(repo_root, git_env, prefix, tar_tmp)
            write_outputs(
                out_dir, tarball_name, tar_tmp, tar_size, manifest_bytes,
                prefix=prefix, tag_version=tag_version,
            )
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
