#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan a research tree for content that must not be published.

Run it on any tree before it goes into this public repository. Each class
below fails the scan (exit 1):

- ``steamid64``: a 17-digit SteamID64 (prefix 7656119).
- ``email``: an address-shaped string.
- ``home_path``: a home folder (``/home/<user>``, ``/Users/<user>``,
  ``C:\\Users\\<user>``) or the Proton prefix user ``steamuser``.
- ``savegame_key``: Farming Simulator savegame licence fields
  (``usedKey``, ``extraContent``).
- ``token``: common credential prefixes and private-key armour.
- ``private_ip``: RFC 1918 and carrier-grade NAT IPv4 addresses.
- ``lua_code``: Lua code fences, Lua function definitions and GIANTS
  engine calls, the shapes copied incumbent or game code would take.

Private terms (names, host names) never live in this tracked file: pass
them with ``--extra``, a TSV of ``class<TAB>regex`` lines kept out of git.
Each extra line is its own rule, compiled on its own, so a group or
backreference in one line never binds to another; a class may hold several
rules. Rules match the whole file text, so a term may span lines; the hit
line is the line where the match starts. Matches print masked (first 3
characters and length), except ``lua_code``, which prints a short excerpt
for review. Symlinks and files over the size bound are reported as
unscanned and fail the scan; a folder that cannot be read is a read error
(exit 2), never skipped.

Usage:
    python3 -I tools/research_import/content_scan.py --tree <dir>
        [--extra <private.tsv>] [--out <hits.tsv>]
Exit: 0 clean, 1 findings or unscanned files, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent

PATTERNS = {
    "steamid64": r"\b7656119\d{10}\b",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    "home_path": r"/home/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+|[A-Za-z]:\\+Users\\+[A-Za-z0-9_.-]+|\bsteamuser\b",
    "savegame_key": r"\busedKey\b|\bextraContent\b",
    "token": (r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}"
              r"|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "private_ip": (r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}"
                   r"|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
                   r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2})\b"),
    "lua_code": (r"```lua\b|^[ \t]*(?:local\s+)?function\s+[A-Za-z_][\w.:]*\s*\("
                 r"|\bg_currentMission[.:]\w|\bSpecializationUtil\.\w+\(|\bInitEventClass\("),
}
EXCERPT_CLASSES = {"lua_code"}
MAX_FILES = 20_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_EXTRA = 200
MAX_PRINTED = 20


def load_tree_walk():
    """Import the sibling tree_walk.py from this tracked folder (reused, not copied)."""
    sys.path.insert(0, str(HERE))
    try:
        import tree_walk  # noqa: PLC0415  (path set above)
    finally:
        sys.path.pop(0)
    return tree_walk


tree_walk = load_tree_walk()


def load_extra(path: pathlib.Path) -> list:
    """Read ``class<TAB>regex`` lines from a private file; ``#`` starts a comment."""
    pairs = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_EXTRA:
        raise ValueError(f"{path}: more than {MAX_EXTRA} lines")
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cls, sep, regex = line.partition("\t")
        if not sep or not cls.strip() or not regex:
            raise ValueError(f"{path}:{number}: want class<TAB>regex")
        pairs.append((cls.strip(), regex))
    return pairs


def merge_extra(table: dict, pairs: list) -> list:
    """Return ``(class, regex)`` rules: every built-in class, then each extra pair as its own rule."""
    return list(table.items()) + [(cls, regex) for cls, regex in pairs]


def compile_patterns(rules) -> list:
    """Compile each rule (a class table or ``(class, regex)`` list) in multiline mode; bad regex raises ValueError."""
    compiled = []
    for cls, regex in (rules.items() if isinstance(rules, dict) else rules):
        try:
            compiled.append((cls, re.compile(regex, re.M)))
        except re.error as exc:
            raise ValueError(f"class {cls}: bad regex: {exc}") from exc
    return compiled


def list_files(tree: pathlib.Path) -> tuple:
    """Return (scannable files, unscanned relative paths) under ``tree``, bounded."""
    files, unscanned = [], []
    for path in tree_walk.entries(tree, MAX_FILES):
        rel = path.relative_to(tree).as_posix()
        if path.is_symlink():
            unscanned.append(f"{rel} (symlink)")
        elif not path.is_file():
            continue
        elif path.stat().st_size > MAX_FILE_BYTES:
            unscanned.append(f"{rel} (over {MAX_FILE_BYTES} bytes)")
        else:
            files.append(path)
    return files, unscanned


def shown(cls: str, text: str) -> str:
    """Mask a match (first 3 characters and length), or excerpt it for review classes."""
    if cls in EXCERPT_CLASSES:
        return text.strip()[:40]
    return f"{text[:3]}…(len {len(text)})"


def scan_text(rel: str, text: str, compiled: list) -> list:
    """Return (class, file, line, shown) for every match in the whole text, ordered by line.

    A match may span lines; its line is the ``\n``-counted line where it starts.
    """
    hits = []
    for cls, rx in compiled:
        number, last = 1, 0
        for m in rx.finditer(text):
            number += text.count("\n", last, m.start())
            last = m.start()
            hits.append((cls, rel, number, shown(cls, m.group(0))))
    hits.sort(key=lambda hit: hit[2])
    return hits


def write_out(out: pathlib.Path, hits: list, unscanned: list) -> None:
    """Write every hit and unscanned path as TSV rows."""
    rows = ["class\tfile\tline\tshown"]
    rows += [f"{cls}\t{rel}\t{line}\t{text}" for cls, rel, line, text in hits]
    rows += [f"unscanned\t{rel}\t0\t" for rel in unscanned]
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")


def report(compiled: list, files: list, hits: list, unscanned: list) -> None:
    """Print counts per class, then up to MAX_PRINTED masked hits."""
    counts = dict.fromkeys((cls for cls, _ in compiled), 0)
    for cls, _, _, _ in hits:
        counts[cls] += 1
    print(f"files scanned: {len(files)}, unscanned: {len(unscanned)}")
    for cls, count in counts.items():
        print(f"{cls}\t{count}")
    lines = [f"{c}\t{r}:{n}\t{t}" for c, r, n, t in hits] + [f"unscanned\t{r}" for r in unscanned]
    for line in lines[:MAX_PRINTED]:
        print(line)


def main(argv: list | None = None) -> int:
    """Scan ``--tree``; return 0 clean, 1 findings or unscanned, 2 usage or read error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--extra", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    try:
        if not args.tree.is_dir():
            raise ValueError(f"{args.tree}: not a directory")
        compiled = compile_patterns(merge_extra(PATTERNS, load_extra(args.extra) if args.extra else []))
        files, unscanned = list_files(args.tree)
        hits = []
        for path in files:
            text = path.read_bytes().decode("utf-8", errors="replace")
            hits += scan_text(path.relative_to(args.tree).as_posix(), text, compiled)
        if args.out:
            write_out(args.out, hits, unscanned)
    except (OSError, ValueError) as exc:
        print(f"content_scan: {exc}", file=sys.stderr)
        return 2
    report(compiled, files, hits, unscanned)
    return 1 if hits or unscanned else 0


if __name__ == "__main__":
    sys.exit(main())
