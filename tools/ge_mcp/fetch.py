# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Fetch the pinned ge-mcp upstream, check a checkout, or regenerate the pin.

``fetch`` (the default) clones the commit in tools/ge_mcp/pin.json into the
git-ignored .cache/ge-mcp/src, checks every file against the pin, and builds
.cache/ge-mcp/venv from the hashed lock tools/ge_mcp/requirements.txt. It
never installs or runs upstream code. ``check`` repeats the checks only.
``pin`` rewrites the pin from a reviewed checkout. Stdlib only; every
subprocess call goes through one injectable runner with a timeout.
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
GIT_TIMEOUT = 300
UV_TIMEOUT = 600
MAX_NAMES = 10
COMMIT = re.compile(r"^[0-9a-f]{40}$")

Runner = Callable[[list[str], Path, int], tuple[int, str, str]]


class FetchError(Exception):
    """A fetch, check or pin step failed; the message says which and why."""


def load_sibling(name: str) -> ModuleType:
    """Load tools/ge_mcp/<name>.py by path; tools/ge_mcp is not a package on sys.path."""
    spec = importlib.util.spec_from_file_location(f"ge_mcp_{name}", HERE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load tools/ge_mcp/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pinlib = load_sibling("pinlib")


def checkout_dir(root: Path) -> Path:
    """Return the git-ignored upstream checkout folder under ``root``."""
    return root / ".cache" / "ge-mcp" / "src"


def venv_dir(root: Path) -> Path:
    """Return the git-ignored venv folder under ``root``."""
    return root / ".cache" / "ge-mcp" / "venv"


def venv_python(root: Path) -> Path:
    """Return the venv interpreter: Scripts/python.exe on Windows, bin/python elsewhere."""
    if os.name == "nt":
        return venv_dir(root) / "Scripts" / "python.exe"
    return venv_dir(root) / "bin" / "python"


def subprocess_run(argv: list[str], cwd: Path, timeout: int) -> tuple[int, str, str]:
    """Run ``argv`` in ``cwd`` with a deadline; return (rc, stdout, stderr)."""
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    return done.returncode, done.stdout, done.stderr


def _call(run: Runner, argv: list[str], cwd: Path, timeout: int) -> str:
    """Run one command through ``run``; return stdout or raise FetchError with context."""
    what = " ".join(argv[:3])
    try:
        rc, out, err = run(argv, cwd, timeout)
    except subprocess.TimeoutExpired as exc:
        raise FetchError(f"{what}: timed out after {timeout} s") from exc
    except OSError as exc:
        raise FetchError(f"{what}: cannot run {argv[0]}: {exc}") from exc
    if rc != 0:
        raise FetchError(f"{what}: exit {rc}: {err.strip()}")
    return out


def read_pin(root: Path) -> dict:
    """Load and sanity-check the committed pin; wrap PinError."""
    try:
        pin = pinlib.load_pin(root / "tools" / "ge_mcp" / "pin.json")
    except pinlib.PinError as exc:
        raise FetchError(str(exc)) from exc
    if not COMMIT.match(str(pin.get("commit", ""))):
        raise FetchError("pin commit is not a 40-digit lowercase hex sha")
    if not str(pin.get("repo", "")).startswith("https://"):
        raise FetchError("pin repo is not an https URL")
    return pin


def tree_state(checkout: Path, run: Runner) -> tuple[str, set[str]]:
    """Return the checkout HEAD sha and its set of tracked paths."""
    head = _call(run, ["git", "rev-parse", "HEAD"], checkout, GIT_TIMEOUT).strip()
    listing = _call(run, ["git", "ls-files", "-z"], checkout, GIT_TIMEOUT)
    return head, {name for name in listing.split("\0") if name}


def _names(label: str, names: list[str]) -> str:
    """Format a label with at most MAX_NAMES names and a count of the rest."""
    shown = names[:MAX_NAMES]
    more = f" (+{len(names) - len(shown)} more)" if len(names) > len(shown) else ""
    return f"{label} {shown}{more}"


def verify(checkout: Path, pin: dict, run: Runner) -> None:
    """Refuse the checkout unless HEAD, the tracked set and every byte match the pin."""
    head, tracked = tree_state(checkout, run)
    if head != pin.get("commit"):
        raise FetchError(f"checkout HEAD {head} != pinned commit {pin.get('commit')}")
    pinned = set(pin["files"])
    missing, extra = sorted(pinned - tracked), sorted(tracked - pinned)
    if missing or extra:
        raise FetchError(f"tracked files differ from the pin: {_names('missing', missing)}, {_names('extra', extra)}")
    try:
        pinlib.verify_tree(checkout, pin)
    except pinlib.PinError as exc:
        raise FetchError(f"checkout differs from the pin: {exc}") from exc


def cmd_fetch(root: Path, run: Runner) -> None:
    """Clone or update the pinned commit, verify it, then build the venv from the hashed lock."""
    pin = read_pin(root)
    checkout = checkout_dir(root)
    if checkout.exists():
        _call(run, ["git", "fetch", "--no-tags", "origin", pin["commit"]], checkout, GIT_TIMEOUT)
    else:
        checkout.parent.mkdir(parents=True, exist_ok=True)
        _call(run, ["git", "clone", "--no-checkout", pin["repo"], str(checkout)], root, GIT_TIMEOUT)
    _call(run, ["git", "checkout", "--detach", pin["commit"]], checkout, GIT_TIMEOUT)
    verify(checkout, pin, run)
    if not venv_dir(root).exists():
        _call(run, ["uv", "venv", str(venv_dir(root))], root, UV_TIMEOUT)
    lock = root / "tools" / "ge_mcp" / "requirements.txt"
    install = ["uv", "pip", "install", "--python", str(venv_python(root)), "--require-hashes",
               "--only-binary", ":all:", "-r", str(lock)]
    _call(run, install, root, UV_TIMEOUT)


def cmd_check(root: Path, run: Runner) -> None:
    """Verify an existing checkout against the pin."""
    checkout = checkout_dir(root)
    if not checkout.is_dir():
        raise FetchError("no checkout at .cache/ge-mcp/src; run fetch first")
    verify(checkout, read_pin(root), run)


def build_pin(checkout: Path, pin_old: dict, tag: str, commit: str, reviewed: str, run: Runner) -> dict:
    """Return a new pin over every tracked file of ``checkout``, keys in the committed order."""
    _, tracked = tree_state(checkout, run)
    files = {}
    for rel in sorted(tracked):
        path = checkout / rel
        if path.is_symlink() or not path.is_file():
            raise FetchError(f"{rel}: tracked entry is not a regular file")
        files[rel] = {"sha256": pinlib.sha256_file(path), "size": path.stat().st_size}
    licence = pin_old["license"]
    if licence["file"] not in files:
        raise FetchError(f"license file {licence['file']} is not tracked at {commit}")
    return {
        "schema": 1,
        "name": pin_old["name"],
        "repo": pin_old["repo"],
        "tag": tag,
        "commit": commit,
        "license": {"spdx": licence["spdx"], "file": licence["file"], "sha256": files[licence["file"]]["sha256"]},
        "reviewed": reviewed,
        "files": files,
    }


def cmd_pin(root: Path, tag: str, commit: str, reviewed: str, out: Path, run: Runner) -> None:
    """Rewrite the pin from the checkout, refusing unless HEAD is the reviewed commit."""
    if not COMMIT.match(commit):
        raise FetchError("--commit must be a 40-digit lowercase hex sha")
    checkout = checkout_dir(root)
    if not checkout.is_dir():
        raise FetchError("no checkout at .cache/ge-mcp/src; run fetch first")
    head, _ = tree_state(checkout, run)
    if head != commit:
        raise FetchError(f"checkout HEAD {head} != --commit {commit}; check out the reviewed commit first")
    text = json.dumps(build_pin(checkout, read_pin(root), tag, commit, reviewed, run), indent=2) + "\n"
    out.write_bytes(text.encode("utf-8"))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the fetch, check and pin subcommands; no subcommand means fetch."""
    parser = argparse.ArgumentParser(prog="fetch.py", description="Fetch, check or re-pin the ge-mcp upstream.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("fetch", help="clone the pinned commit, check it, build the venv (default)")
    sub.add_parser("check", help="check the existing checkout against the pin")
    pin = sub.add_parser("pin", help="rewrite the pin from a reviewed checkout")
    pin.add_argument("--tag", required=True, help="upstream release tag of the reviewed commit")
    pin.add_argument("--commit", required=True, help="reviewed commit sha (40 hex digits)")
    pin.add_argument("--reviewed", default=datetime.date.today().isoformat(), help="review date, ISO 8601")
    pin.add_argument("--out", type=Path, default=None, help="output file (default tools/ge_mcp/pin.json)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, root: Path = ROOT, run: Runner = subprocess_run) -> int:
    """Run one subcommand; print FetchError on stderr and return 2 on failure."""
    args = parse_args(argv)
    command = args.command or "fetch"
    try:
        if command == "fetch":
            cmd_fetch(root, run)
        elif command == "check":
            cmd_check(root, run)
        else:
            out = args.out or root / "tools" / "ge_mcp" / "pin.json"
            cmd_pin(root, args.tag, args.commit, args.reviewed, out, run)
    except FetchError as exc:
        print(f"ge-mcp fetch: {exc}", file=sys.stderr)
        return 2
    print(f"ge-mcp fetch: {command} ok", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
