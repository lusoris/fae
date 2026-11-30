#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan a research tree for content that must not be published.

Run it on any tree before it goes into this public repository. Each class
below fails the scan (exit 1):

- ``steamid64``: a 17-digit SteamID64 (prefix 7656119), even glued to a
  letter or underscore.
- ``email``: an address-shaped string.
- ``home_path``: a home folder (``/home/<user>``, ``/Users/<user>``,
  ``C:\\Users\\<user>``, JSON-escaped ``\\/home\\/<user>``, non-ASCII user
  names), the root user's ``/root/`` and the Proton prefix user
  ``steamuser`` in any case.
- ``savegame_key``: Farming Simulator savegame licence fields
  (``usedKey``, ``extraContent``).
- ``token``: common credential prefixes (GitHub ``ghp_``, ``gho_``,
  ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``; GitLab ``glpat-``; AWS
  ``AKIA``, ``ASIA``, ``ABIA``, ``ACCA``; and others) and private-key
  armour. ``sk-`` counts only at a word start, so ``risk-adjusted`` is prose.
- ``private_ip``: RFC 1918 and carrier-grade NAT IPv4 addresses, each
  octet 0 to 255.
- ``lua_code``: Lua code fences, Lua function definitions, anonymous
  functions, ``local`` assignments, GIANTS engine calls and ``.lua`` or
  ``.luac`` file names, the shapes copied incumbent or game code would take.

File and folder names are scanned too, against every rule, and a hit in a
name counts like a hit in text (line 0). Private terms (names, host names)
never live in this tracked file: pass them with ``--extra``, a TSV of
``class<TAB>regex`` lines kept out of git, read up to ``MAX_EXTRA_BYTES``.
Each extra line is its own rule, compiled on its own, so a group or
backreference in one line never binds to another; a class may hold several
rules. Rules match the whole file text, so a term may span lines; the hit
line is the line where the match starts.

Every match prints masked, in every class, on stdout and in ``--out``: the
first 3 characters and the length, or the length alone for a match under 8
characters. Every printed path masks a name part that a rule matched, then
escapes backslash, tab, CR, LF, every other control, line separator and
bidi control, so a name can neither leak a value nor forge output.

Text is UTF-8, or UTF-8, UTF-16 or UTF-32 marked by a byte-order mark;
anything else (or text holding a NUL) is never decoded with replacement:
it is reported unscanned. Symlinks, junctions, pipes and other special
files, files over the size bound and files past the total byte budget are
reported unscanned too, and every unscanned file fails the scan. Every
read file uses the byte budget, decoded or not. Past ``MAX_HITS`` kept
hits, matches are still counted per class but not kept or written.

Each file is scanned under a ``SCAN_SECONDS`` CPU-time deadline and the
whole run under a ``RUN_SECONDS`` wall-clock deadline, both with POSIX
``setitimer``; a backtracking ``--extra`` rule or a blocked read stops
with exit 2. Where no deadline can run (no ``setitimer``, not the main
thread) the scan says so on stderr and refuses ``--extra``. A symlinked or
junction ``--tree`` root, an ``--out`` inside the tree or naming the same
file as a tree file, a folder that cannot be read, a file or folder
swapped after listing and a tree that changed during the run are errors
(exit 2), never skipped; ``--out`` is then left as it was, and it is
always replaced whole, through a temporary file.

Usage:
    python3 -I tools/research_import/content_scan.py --tree <dir>
        [--extra <private.tsv>] [--out <hits.tsv>]
Exit: 0 clean, 1 findings or unscanned files, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import codecs
import os
import pathlib
import re
import stat
import sys

HERE = pathlib.Path(__file__).resolve().parent
OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
USER = r"[^\s/\\\"'<>|:*?]+"

PATTERNS = {
    "steamid64": r"(?<!\d)7656119\d{10}(?!\d)",
    "email": r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    "home_path": (rf"\\?/home\\?/{USER}|\\?/Users\\?/{USER}|(?i:[A-Z]:\\+Users\\+){USER}|(?i:steamuser)"
                  r"|(?<![\w.-])\\?/root(?=\\?/)"),
    "savegame_key": r"usedKey|extraContent",
    "token": (r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"
              r"|(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"
              r"|(?<![0-9A-Z])(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}(?![0-9A-Z])"
              r"|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "private_ip": (rf"(?<!\d)(?:10(?:\.{OCTET}){{3}}|192\.168(?:\.{OCTET}){{2}}"
                   rf"|172\.(?:1[6-9]|2\d|3[01])(?:\.{OCTET}){{2}}"
                   rf"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.{OCTET}){{2}})(?!\d)"),
    "lua_code": (r"```lua\b|^[ \t]*(?:local\s+)?function\s+[A-Za-z_][\w.:]*\s*\("
                 r"|\bg_currentMission[.:]\w|\bSpecializationUtil\.\w+\(|\bInitEventClass\("
                 r"|^[ \t]*local\s+[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*\s*=(?!=)"
                 r"|\bfunction\s*\(\s*(?:[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*(?:\s*,\s*\.\.\.)?|\.\.\.)?\s*\)"),
}
NAME_PATTERNS = {"lua_code": r"(?i)\.luac?\Z"}
MAX_FILES = 20_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_HITS = 10_000
MAX_EXTRA = 200
MAX_EXTRA_BYTES = 64 * 1024
MAX_PRINTED = 20
SCAN_SECONDS = 10.0
RUN_SECONDS = 600.0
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
    """Read ``class<TAB>regex`` lines from a private file of at most MAX_EXTRA_BYTES; ``#`` starts a comment."""
    pairs = []
    lines = tree_walk.read_regular(path, MAX_EXTRA_BYTES).decode("utf-8").splitlines()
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


def list_files(tree: pathlib.Path, pairs: list | None = None) -> tuple:
    """Return (regular ``(path, status)`` pairs, unscanned ``(rel, reason)``) under ``tree``; nothing is followed."""
    files, unscanned = [], []
    for path, info in (tree_walk.entries(tree, MAX_FILES) if pairs is None else pairs):
        rel = path.relative_to(tree).as_posix()
        if tree_walk.is_link(info):
            unscanned.append((rel, "symlink"))
        elif stat.S_ISDIR(info.st_mode):
            continue
        elif not stat.S_ISREG(info.st_mode):
            unscanned.append((rel, "not a regular file"))
        elif info.st_size > MAX_FILE_BYTES:
            unscanned.append((rel, f"over {MAX_FILE_BYTES} bytes"))
        else:
            files.append((path, info))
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
    """Mask a match: its first 3 characters and its length, or its length alone under 8 characters."""
    size = len(text)
    return f"…(len {size})" if size < 8 else f"{text[:3]}…(len {size})"


def scan_text(rel: str, text: str, compiled: list, kept: list | None = None, cap: int | None = None) -> tuple:
    """Return (kept, counts): add hits to ``kept`` while it holds under ``cap`` (default MAX_HITS); count every match.

    A hit is (class, file, line, shown); a match may span lines and its line is
    the ``\\n``-counted line where it starts. The cap is checked before each
    hit is added, across all rules; the hits added here are ordered by line.
    """
    kept = [] if kept is None else kept
    cap = MAX_HITS if cap is None else cap
    start, counts = len(kept), {}
    for cls, rx in compiled:
        number, last = 1, 0
        for m in rx.finditer(text):
            counts[cls] = counts.get(cls, 0) + 1
            if len(kept) < cap:
                number += text.count("\n", last, m.start())
                last = m.start()
                kept.append((cls, rel, number, shown(m.group(0))))
    kept[start:] = sorted(kept[start:], key=lambda hit: hit[2])
    return kept, counts


def add_counts(total: dict, more: dict) -> None:
    """Add per-class counts from ``more`` into ``total``."""
    for cls, count in more.items():
        total[cls] = total.get(cls, 0) + count


def mask_name(name: str, compiled: list) -> str:
    """Return ``name`` with every rule match replaced by its masked form."""
    for _, rx in compiled:
        name = rx.sub(lambda m: shown(m.group(0)), name)
    return name


def scan_names(tree: pathlib.Path, pairs: list, compiled: list, kept: list) -> tuple:
    """Scan every entry name against every rule; return (masked label per relative path, counts per class)."""
    labels, counts = {}, {}
    rules = compiled + compile_patterns(NAME_PATTERNS)
    with tree_walk.deadline(SCAN_SECONDS, "file name scan (check --extra rules)", "cpu"):
        for path, _ in pairs:
            rel, start = path.relative_to(tree).as_posix(), len(kept)
            _, found = scan_text(rel, path.name, rules, kept)
            kept[start:] = [hit[:2] + (0,) + hit[3:] for hit in kept[start:]]
            add_counts(counts, found)
            parent = path.parent.relative_to(tree).as_posix()
            masked = mask_name(path.name, compiled)
            labels[rel] = masked if parent == "." else f"{labels[parent]}/{masked}"
    return labels, counts


def read_file(path: pathlib.Path, listed, room: int) -> bytes | None:
    """Return the bytes of a listed file from one identity-checked handle, or None when over ``room`` bytes."""
    handle, info = tree_walk.open_regular(path, listed)
    with handle:
        if info.st_size > room:
            return None
        raw = handle.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError(f"{path}: changed while reading")
    return raw


def scan_files(tree: pathlib.Path, files: list, compiled: list, kept: list, labels: dict) -> tuple:
    """Return (counts, files scanned, unscanned) for the listed files, within byte, hit and time budgets."""
    counts, scanned, unscanned, budget = {}, 0, [], MAX_TOTAL_BYTES
    for path, listed in files:
        rel = path.relative_to(tree).as_posix()
        raw = read_file(path, listed, min(budget, MAX_FILE_BYTES))
        if raw is None:
            unscanned.append((rel, f"over total budget of {MAX_TOTAL_BYTES} bytes"))
            continue
        budget -= len(raw)
        text = decode(raw)
        if text is None:
            unscanned.append((rel, "not UTF-8 text: undecodable or holds NUL"))
            continue
        with tree_walk.deadline(SCAN_SECONDS, f"scan of {labels[rel]} (check --extra rules)", "cpu"):
            _, found = scan_text(rel, text, compiled, kept)
        add_counts(counts, found)
        scanned += 1
    return counts, scanned, unscanned


def write_out(out: pathlib.Path, result: tuple) -> None:
    """Replace ``out`` whole with every kept hit and unscanned path as TSV rows, paths masked, fields escaped."""
    hits, _, _, unscanned, labels = result
    field = tree_walk.tsv_field
    rows = ["class\tfile\tline\tshown"]
    rows += [f"{cls}\t{field(labels[rel])}\t{line}\t{field(text)}" for cls, rel, line, text in hits]
    rows += [f"unscanned\t{field(f'{labels[rel]} ({why})')}\t0\t" for rel, why in unscanned]
    tree_walk.write_atomic(out, "\n".join(rows) + "\n")


def report(compiled: list, result: tuple) -> None:
    """Print counts per class, hits over the cap, then up to MAX_PRINTED masked hits."""
    hits, counts, scanned, unscanned, labels = result
    field = tree_walk.tsv_field
    print(f"files scanned: {scanned}, unscanned: {len(unscanned)}")
    for cls in dict.fromkeys(cls for cls, _ in compiled):
        print(f"{cls}\t{counts.get(cls, 0)}")
    if sum(counts.values()) > len(hits):
        print(f"hits over cap: {sum(counts.values()) - len(hits)}")
    lines = [f"{c}\t{field(labels[r])}:{n}\t{field(t)}" for c, r, n, t in hits]
    lines += [f"unscanned\t{field(labels[r])} ({why})" for r, why in unscanned]
    for line in lines[:MAX_PRINTED]:
        print(line)


def check_out(tree: pathlib.Path, out: pathlib.Path | None, pairs: list) -> None:
    """Raise ValueError when ``--out`` lies inside the scanned tree or names the same file as a tree file."""
    if out is None:
        return
    lexical = pathlib.Path(os.path.abspath(out)).is_relative_to(os.path.abspath(tree))
    if lexical or out.resolve().is_relative_to(tree.resolve()):
        raise ValueError(f"{out}: --out is inside the scanned tree")
    try:
        info = os.stat(out)
    except FileNotFoundError:
        return
    if any(tree_walk.same_file(info, listed) for _, listed in pairs):
        raise ValueError(f"{out}: --out is the same file as a scanned tree file")


def run(args: argparse.Namespace) -> tuple:
    """List, scan names and files, re-list to prove the tree held still, then write ``--out``; return the result."""
    compiled = compile_patterns(merge_extra(PATTERNS, load_extra(args.extra) if args.extra else []))
    pairs = tree_walk.entries(args.tree, MAX_FILES)
    check_out(args.tree, args.out, pairs)
    files, unscanned = list_files(args.tree, pairs)
    hits = []
    labels, counts = scan_names(args.tree, pairs, compiled, hits)
    found, scanned, late = scan_files(args.tree, files, compiled, hits, labels)
    add_counts(counts, found)
    tree_walk.recheck(args.tree, MAX_FILES, tree_walk.snapshot(pairs))
    result = (hits, counts, scanned, unscanned + late, labels)
    if args.out:
        write_out(args.out, result)
    return compiled, result


def main(argv: list | None = None) -> int:
    """Scan ``--tree``; return 0 clean, 1 findings or unscanned, 2 usage or read error."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--extra", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    try:
        if not tree_walk.can_alarm():
            if args.extra:
                raise ValueError("--extra needs a per-file deadline (POSIX setitimer in the main thread); none here")
            print("content_scan: no deadline here (needs setitimer in the main thread)", file=sys.stderr)
        with tree_walk.deadline(RUN_SECONDS, "the scan run", "real"):
            compiled, result = run(args)
    except (OSError, ValueError) as exc:
        print(f"content_scan: {tree_walk.tsv_field(str(exc))}", file=sys.stderr)
        return 2
    report(compiled, result)
    return 1 if result[1] or result[3] else 0


if __name__ == "__main__":
    sys.exit(main())
