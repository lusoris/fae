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
- ``token``: common credential prefixes (GitHub ``ghp_``, ``gho_``,
  ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``; GitLab ``glpat-``; and
  others) and private-key armour.
- ``private_ip``: RFC 1918 and carrier-grade NAT IPv4 addresses, each
  octet 0 to 255.
- ``lua_code``: Lua code fences, Lua function definitions and GIANTS
  engine calls, the shapes copied incumbent or game code would take.

Private terms (names, host names) never live in this tracked file: pass
them with ``--extra``, a TSV of ``class<TAB>regex`` lines kept out of git.
Each extra line is its own rule, compiled on its own, so a group or
backreference in one line never binds to another; a class may hold several
rules. Rules match the whole file text, so a term may span lines; the hit
line is the line where the match starts. Every match prints masked (first
3 characters and length), in every class, on stdout and in ``--out``;
printed names escape backslash, tab, CR and LF.

Text is UTF-8, or UTF-8, UTF-16 or UTF-32 marked by a byte-order mark;
anything else (or text holding a NUL) is never decoded with replacement:
it is reported unscanned. Symlinks, files over the size bound and files
past the total byte budget are reported unscanned too, and every unscanned
file fails the scan. Past ``MAX_HITS`` kept hits, matches are still
counted per class but not kept or written. Each file is scanned under a
``SCAN_SECONDS`` deadline where POSIX ``setitimer`` exists (stated on
stderr where it does not), so a backtracking ``--extra`` rule stops with
exit 2 naming the file. A symlinked ``--tree`` root, an ``--out`` inside
the tree, a folder that cannot be read and a file swapped after listing
are errors (exit 2), never skipped.

Usage:
    python3 -I tools/research_import/content_scan.py --tree <dir>
        [--extra <private.tsv>] [--out <hits.tsv>]
Exit: 0 clean, 1 findings or unscanned files, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import codecs
import pathlib
import re
import signal
import stat
import sys
import threading

HERE = pathlib.Path(__file__).resolve().parent
OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"

PATTERNS = {
    "steamid64": r"\b7656119\d{10}\b",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    "home_path": r"/home/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+|(?i:[A-Z]:\\+Users\\+)[A-Za-z0-9_.-]+|\bsteamuser\b",
    "savegame_key": r"\busedKey\b|\bextraContent\b",
    "token": (r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"
              r"|sk-[A-Za-z0-9_-]{20,}"
              r"|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "private_ip": (rf"\b(?:10(?:\.{OCTET}){{3}}|192\.168(?:\.{OCTET}){{2}}"
                   rf"|172\.(?:1[6-9]|2\d|3[01])(?:\.{OCTET}){{2}}"
                   rf"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.{OCTET}){{2}})\b"),
    "lua_code": (r"```lua\b|^[ \t]*(?:local\s+)?function\s+[A-Za-z_][\w.:]*\s*\("
                 r"|\bg_currentMission[.:]\w|\bSpecializationUtil\.\w+\(|\bInitEventClass\("),
}
MAX_FILES = 20_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_HITS = 10_000
MAX_EXTRA = 200
MAX_PRINTED = 20
SCAN_SECONDS = 10.0
BOMS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))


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
    """Return (regular files, unscanned relative paths) under ``tree``, bounded; nothing is followed."""
    files, unscanned = [], []
    for path in tree_walk.entries(tree, MAX_FILES):
        rel = path.relative_to(tree).as_posix()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            unscanned.append(f"{rel} (symlink)")
        elif not stat.S_ISREG(info.st_mode):
            continue
        elif info.st_size > MAX_FILE_BYTES:
            unscanned.append(f"{rel} (over {MAX_FILE_BYTES} bytes)")
        else:
            files.append(path)
    return files, unscanned


def decode(raw: bytes) -> str | None:
    """Return the text of UTF-8 bytes, or of UTF-8/16/32 bytes marked by a BOM; None if undecodable or holding NUL."""
    codec = next((name for bom, name in BOMS if raw.startswith(bom)), "utf-8")
    try:
        text = raw.decode(codec)
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else text


def shown(text: str) -> str:
    """Mask a match: its first 3 characters and its length, for every class."""
    return f"{text[:3]}…(len {len(text)})"


def scan_text(rel: str, text: str, compiled: list, room: int | None = None) -> tuple:
    """Return (hits, counts): at most ``room`` (default MAX_HITS) hits ordered by line, every match counted per class.

    A hit is (class, file, line, shown); a match may span lines and its line is
    the ``\\n``-counted line where it starts.
    """
    room = MAX_HITS if room is None else room
    hits, counts = [], {}
    for cls, rx in compiled:
        number, last, kept = 1, 0, 0
        for m in rx.finditer(text):
            counts[cls] = counts.get(cls, 0) + 1
            if kept < room:
                number += text.count("\n", last, m.start())
                last, kept = m.start(), kept + 1
                hits.append((cls, rel, number, shown(m.group(0))))
    hits.sort(key=lambda hit: hit[2])
    return hits[:room], counts


def on_alarm(signum: int, frame) -> None:
    """Turn the per-file deadline alarm into an error inside the running scan."""
    raise TimeoutError(f"signal {signum}")


def can_alarm() -> bool:
    """Return True where a per-file deadline can run: POSIX ``setitimer`` in the main thread."""
    return hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()


def scan_timed(rel: str, text: str, compiled: list, room: int) -> tuple:
    """Run scan_text under the SCAN_SECONDS deadline; a deadline hit raises TimeoutError naming the file."""
    previous = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, SCAN_SECONDS)
    try:
        return scan_text(rel, text, compiled, room)
    except TimeoutError as exc:
        raise TimeoutError(f"{rel}: scan passed the {SCAN_SECONDS} s deadline (check --extra rules)") from exc
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def read_file(path: pathlib.Path, room: int) -> tuple:
    """Return (raw bytes, or None when over ``room`` bytes; size) from one no-follow handle."""
    handle, info = tree_walk.open_regular(path)
    with handle:
        if info.st_size > room:
            return None, info.st_size
        raw = handle.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError(f"{path}: changed while reading")
    return raw, info.st_size


def scan_files(tree: pathlib.Path, files: list, compiled: list) -> tuple:
    """Return (hits, counts, files scanned, unscanned) for the listed files, within byte and hit budgets."""
    hits, counts, scanned, unscanned, budget = [], {}, 0, [], MAX_TOTAL_BYTES
    timed = scan_timed if can_alarm() else scan_text
    for path in files:
        rel = path.relative_to(tree).as_posix()
        raw, size = read_file(path, min(budget, MAX_FILE_BYTES))
        text = None if raw is None else decode(raw)
        if raw is None:
            unscanned.append(f"{rel} (over total budget of {MAX_TOTAL_BYTES} bytes)")
        elif text is None:
            unscanned.append(f"{rel} (not UTF-8 text: undecodable or holds NUL)")
        else:
            found, per_class = timed(rel, text, compiled, MAX_HITS - len(hits))
            hits += found
            budget, scanned = budget - size, scanned + 1
            for cls, count in per_class.items():
                counts[cls] = counts.get(cls, 0) + count
    return hits, counts, scanned, unscanned


def write_out(out: pathlib.Path, hits: list, unscanned: list) -> None:
    """Write every kept hit and unscanned path as TSV rows, fields escaped."""
    field = tree_walk.tsv_field
    rows = ["class\tfile\tline\tshown"]
    rows += [f"{cls}\t{field(rel)}\t{line}\t{field(text)}" for cls, rel, line, text in hits]
    rows += [f"unscanned\t{field(rel)}\t0\t" for rel in unscanned]
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")


def report(compiled: list, result: tuple) -> None:
    """Print counts per class, hits over the cap, then up to MAX_PRINTED masked hits."""
    hits, counts, scanned, unscanned = result
    field = tree_walk.tsv_field
    print(f"files scanned: {scanned}, unscanned: {len(unscanned)}")
    for cls in dict.fromkeys(cls for cls, _ in compiled):
        print(f"{cls}\t{counts.get(cls, 0)}")
    if sum(counts.values()) > len(hits):
        print(f"hits over cap: {sum(counts.values()) - len(hits)}")
    lines = [f"{c}\t{field(r)}:{n}\t{field(t)}" for c, r, n, t in hits]
    lines += [f"unscanned\t{field(r)}" for r in unscanned]
    for line in lines[:MAX_PRINTED]:
        print(line)


def check_out(tree: pathlib.Path, out: pathlib.Path | None) -> None:
    """Raise ValueError when ``--out`` would land inside the scanned tree."""
    if out is not None and out.resolve().is_relative_to(tree.resolve()):
        raise ValueError(f"{out}: --out is inside the scanned tree")


def main(argv: list | None = None) -> int:
    """Scan ``--tree``; return 0 clean, 1 findings or unscanned, 2 usage or read error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--extra", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    try:
        tree_walk.check_root(args.tree)
        check_out(args.tree, args.out)
        compiled = compile_patterns(merge_extra(PATTERNS, load_extra(args.extra) if args.extra else []))
        if not can_alarm():
            print("content_scan: no per-file deadline here (needs setitimer in the main thread)", file=sys.stderr)
        files, unscanned = list_files(args.tree)
        hits, counts, scanned, late = scan_files(args.tree, files, compiled)
        if args.out:
            write_out(args.out, hits, unscanned + late)
    except (OSError, ValueError) as exc:
        print(f"content_scan: {exc}", file=sys.stderr)
        return 2
    report(compiled, (hits, counts, scanned, unscanned + late))
    return 1 if counts or unscanned or late else 0


if __name__ == "__main__":
    sys.exit(main())
