#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan a research tree for content that must not be published.

Run it on any tree before it goes into this public repository. Each class
below fails the scan (exit 1):

- ``steamid64``: a 17-digit SteamID64 (prefix 7656119), even glued to a
  letter or underscore.
- ``email``: an address-shaped string, with ``@`` or its JSON escape
  ``\\u0040``, non-ASCII letters, every combining mark and every format
  character (zero-width space, soft hyphen) included, whose last label is
  two or more letters or an ``xn--`` label. Mark and format classes are
  built from this Python's Unicode database at start-up. A package version
  (``name@1.2.3``) and an image scale name (``icon@2x.png``) are not
  addresses.
- ``home_path``: a home folder (``/home/<user>``, ``/Users/<user>`` in any
  case, ``C:\\Users\\<user>``, JSON-escaped ``\\/home\\/<user>``, non-ASCII user
  names), the root user's ``/root/`` and the Proton prefix user
  ``steamuser`` in any case. ``/home/``, ``/Users/`` and ``/root/`` count
  only where no letter, digit, ``_``, ``.`` or ``-`` comes right before
  them (``/var/home/`` excepted), so ``docs/home/index.md`` is a relative
  path, not a home folder;
  ``/root/`` counts wherever it starts a segment, an XPath-like
  ``/root/child`` included. A ``/home/`` segment inside an ``http`` or
  ``https`` web address (host name, address or bracketed IPv6 literal) is
  skipped (the rule's reserved ``fae_url_path`` branch, which an
  ``--extra`` rule may not use); ``file://`` addresses and
  ``/var/home/<user>`` still count.
- ``savegame_key``: Farming Simulator savegame licence fields
  (``usedKey``, ``extraContent``).
- ``token``: common credential prefixes (GitHub ``ghp_``, ``gho_``,
  ``ghu_``, ``ghs_``, ``ghr_``, ``github_pat_``; GitLab ``glpat-``; AWS
  ``AKIA``, ``ASIA``, ``ABIA``, ``ACCA``; Google ``AIza``; JSON web
  tokens; Stripe ``sk_live_``/``rk_test_``; and others) and private-key
  armour, PEM and PGP. ``sk-`` counts only at a word start, so
  ``risk-adjusted`` is prose.
- ``private_ip``: RFC 1918 and carrier-grade NAT IPv4 addresses, each
  octet 0 to 255, not part of a longer dotted number (``1.10.0.0.1`` and
  ``10.0.1.2.3`` are versions).
- ``lua_code``: Lua code fences (backticks or tildes, ``lua`` in any
  case), Lua function definitions and ``local`` assignments at a statement
  start (a line start, or after ``do``, ``then``, ``else``, ``repeat``,
  ``end``, ``;`` or a number, closing bracket or quote, with spaces, tabs,
  form feeds or vertical tabs between; Lua 5.4 ``<const>``/``<close>``
  attributes included), anonymous functions, GIANTS engine calls and ``.lua`` or ``.luac`` file names
  (trailing spaces, dots and control characters ignored), the shapes
  copied incumbent or game code would take. A function whose parameter
  list, call defaults and ``: type`` return annotation included, is
  followed by ``{`` on the same line is JavaScript, TypeScript or shell,
  not Lua; so is a ``local`` whose value starts with ``$``. In ``.sh``,
  ``.bash``, ``.zsh`` and ``.ksh`` files a ``local`` counts only with a
  space before ``=``, since shell never spaces it; a compact
  ``local x=1`` Lua line in such a file is therefore missed. A lone CR
  ends a line, as it does for Lua.

File and folder names are scanned too, against every rule, and a hit in a
name counts like a hit in text (line 0). Each relative path is also scanned
as ``/<path>``, and a match that crosses a folder boundary (a home path
split over folders ``home/<user>/``) is a hit once, at the shallowest path
that holds it. Private terms (names, host names)
never live in this tracked file: pass them with ``--extra``, a TSV of
``class<TAB>regex`` lines kept out of git, read up to ``MAX_EXTRA_BYTES``.
A class is 1 to 64 letters, digits, ``_``, ``.`` or ``-`` and never
``unscanned``, so it can neither forge an output row nor reach the
terminal raw. Each extra line is its own rule, compiled on its own, so a
group or backreference in one line never binds to another; a class may
hold several rules. A line that fails to load or compile is reported by
line number and regex position only, never by its class or regex. Rules
match the whole file text, so a term may span lines; the hit line is the
line where the match starts.

Every match prints masked, in every class, on stdout and in ``--out``: the
first 3 characters and the length, or the length alone for a match under 8
characters. Every printed path masks each span that a rule matched, in a
name or across folders; overlapping spans are merged and masked from the
original text, so no part of a match is left in clear. The path is then
escaped (backslash, tab, CR, LF, every other control, line separator,
bidi control and lone surrogate), so a name can neither leak a value,
forge output nor break the UTF-8 ``--out`` write. An exit-2 message is
masked the same way by the built-in rules and by every ``--extra`` rule
that loaded, on the whole message and on each piece of it between path
separators, quotes and spaces (so a rule anchored to a whole name masks
that name inside a path), under the per-file CPU deadline; a message whose
masking passes that deadline is withheld, and the scan says so. A usage
error from the argument parser is masked by the built-in rules. A class
name that a loaded rule matches is refused (exit 2), since class names are
printed unmasked.

Text is UTF-8, or UTF-8, UTF-16 or UTF-32 marked by a byte-order mark;
anything else (or text holding a NUL) is never decoded with replacement:
it is reported unscanned. Symlinks, junctions, pipes and other special
files, files over the size bound and files past the total byte budget are
reported unscanned too, and every unscanned file fails the scan. Every
read file uses the byte budget, decoded or not. Past ``MAX_HITS`` kept
hits, matches are still counted per class but not kept or written; within
one file the earliest matches (by offset, then rule order) are the ones
kept, whichever rule found them.

Each file and each name is scanned under a ``SCAN_SECONDS`` CPU-time
deadline and the whole run under a ``RUN_SECONDS`` wall-clock deadline, both with POSIX
``setitimer``; a backtracking ``--extra`` rule or a blocked read stops
with exit 2. Where no deadline can run (no ``setitimer``, not the main
thread) the scan says so on stderr and refuses ``--extra``. A symlinked or
junction ``--tree`` root, an ``--out`` inside the tree or naming the same
file as a tree file or as ``--extra`` (by path, ignoring case, or by file
identity), a folder that cannot be read, a file or folder
swapped after listing and a tree that changed during the run are errors
(exit 2), never skipped; ``--out`` is then left as it was, and it is
always replaced whole, through a temporary file. The ``--out`` folder is
opened once and its descriptor pinned: every folder from it up to the top
(climbed through ``..`` by handle) is compared with the tree by identity,
which catches an alias that names miss (a case-insensitive disk, a bind
mount), again just before writing, and the file is written and renamed
relative to that descriptor, so a parent symlink swapped after the check
is never followed. Left open: a pinned folder moved into the tree between
that last check and the rename. Each file is read below
the root without following links, and each file read is hashed then and
hashed again after the scan, so a file rewritten in place (same size,
modification time put back) fails the run too.

Usage:
    python3 -I tools/research_import/content_scan.py --tree <dir>
        [--extra <private.tsv>] [--out <hits.tsv>]
Exit: 0 clean, 1 findings or unscanned files, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import hashlib
import heapq
import os
import pathlib
import re
import stat
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
USER = r"[^\s/\\\"'<>|:*?]+"


def category_classes() -> tuple:
    """Return regex class bodies of every combining mark (``Mn``, ``Mc``, ``Me``) and every format character (``Cf``).

    One pass over all code points with this Python's Unicode database, so
    no block is left out; each run is written as an escaped ``\\U`` range.
    """
    runs = {"M": [], "Cf": []}
    for code in range(0x110000):
        category = unicodedata.category(chr(code))
        found = runs.get(category[0]) if category[0] == "M" else runs.get(category)
        if found is None:
            continue
        if found and found[-1][1] == code - 1:
            found[-1][1] = code
        else:
            found.append([code, code])
    return tuple("".join(f"\\U{start:08x}-\\U{end:08x}" for start, end in runs[key]) for key in ("M", "Cf"))


MARK, FORMAT = category_classes()
URL_SKIP = "fae_url_path"
PCHAR = r"[\w.~%!$&*+,;=:@-]"
HOST = r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)"
AT = r"(?:@|\\u0040)"
LABEL = rf"(?:[^\W_]|[{MARK}{FORMAT}-])+"
TLD = rf"(?:xn--[A-Za-z0-9-]+|(?:[^\W\d_][{MARK}{FORMAT}]*){{2,}})"
NAME = r"[A-Za-z_]\w*(?:\s*<\s*[A-Za-z_]\w*\s*>)?"
STMT_START = (r"(?:^[ \t\f\x0b]*|(?<![\w.:])(?:do|then|else|repeat|end)[ \t\f\x0b]+|;[ \t\f\x0b]*"
              r"|(?<=[\d)\]}\"'])[ \t\f\x0b]+)")
BRACE_BODY = r"(?![^\n]{0,400}\)\s{0,40}(?::[^\n{]{0,200})?\{)"
LUA_SHARED = (r"(?:`{3,}|~{3,})[ \t]*(?i:lua)\b"
              rf"|{STMT_START}(?:local\s+)?function\s+[A-Za-z_][\w.:]*\s*\({BRACE_BODY}"
              r"|\bg_currentMission[.:]\w|\bSpecializationUtil\.\w+\(|\bInitEventClass\("
              r"|\bfunction\s*\(\s*(?:[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*(?:\s*,\s*\.\.\.)?|\.\.\.)?\s*\)(?!\s*\{)")
LUA_LOCAL = rf"|{STMT_START}local\s+{NAME}(?:\s*,\s*{NAME})*\s*=(?!=)(?![ \t]*\$)"
LUA_LOCAL_SHELL = rf"|{STMT_START}local\s+{NAME}(?:\s*,\s*{NAME})*\s+=(?!=)(?![ \t]*\$)"
SHELL_SUFFIXES = {".sh", ".bash", ".zsh", ".ksh"}
LONE_CR = re.compile(r"\r(?!\n)")
CLASS = re.compile(r"[A-Za-z0-9_.-]{1,64}")
RESERVED_CLASSES = frozenset({"unscanned"})

PATTERNS = {
    "steamid64": r"(?<!\d)7656119\d{10}(?!\d)",
    "email": (rf"(?<![\w{MARK}{FORMAT}.%+-])[\w{MARK}{FORMAT}.%+-]+{AT}(?!\d+(?:\.\d+)?[xX]\.)"
              rf"{LABEL}(?:\.{LABEL})*\.{TLD}(?![\w{MARK}{FORMAT}-])"),
    "home_path": (rf"(?P<{URL_SKIP}>https?:\\?/\\?/{HOST}(?::\d+)?(?:\\?/{PCHAR}*)*?\\?/home\\?/{PCHAR}*(?:\\?/{PCHAR}*)*)"
                  rf"|(?:(?<![\w.-])|(?<=[/\\]var))\\?/(?:home|(?i:users))\\?/{USER}|(?i:[A-Z]:\\+Users\\+){USER}"
                  r"|(?i:steamuser)"
                  r"|(?<![\w.-])\\?/root(?=\\?/)"),
    "savegame_key": r"usedKey|extraContent",
    "token": (r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"
              r"|(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"
              r"|(?<![0-9A-Z])(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}(?![0-9A-Z])"
              r"|(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{30,}"
              r"|(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{8,}"
              r"|(?<![A-Za-z0-9_-])[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"
              r"|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"),
    "private_ip": (rf"(?<![\d.])(?:10(?:\.{OCTET}){{3}}|192\.168(?:\.{OCTET}){{2}}"
                   rf"|172\.(?:1[6-9]|2\d|3[01])(?:\.{OCTET}){{2}}"
                   rf"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.{OCTET}){{2}})(?!\.?\d)"),
    "lua_code": LUA_SHARED + LUA_LOCAL,
}
SHELL_PATTERNS = {**PATTERNS, "lua_code": LUA_SHARED + LUA_LOCAL_SHELL}
NAME_PATTERNS = {"lua_code": rf"(?i)\.luac?[\s.\x00-\x1f\x7f{FORMAT}]*\Z"}
MAX_FILES = 20_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_HITS = 10_000
MAX_EXTRA = 200
MAX_EXTRA_BYTES = 64 * 1024
MAX_PRINTED = 20
SCAN_SECONDS = 10.0
RUN_SECONDS = 600.0
MAX_DEPTH = 4096
SEPARATORS = re.escape("".join(sorted({"/", os.sep, os.altsep or "/"})))
PIECE_SPLITS = (re.compile(f"[{SEPARATORS}]|: "), re.compile(f"[{SEPARATORS}\\s]|: "),
                re.compile(r"[/\\'\"]|: "), re.compile(r"[/\\'\"\s]|: "))
QUOTES = ("'", '"')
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
    """Read ``class<TAB>regex`` lines from a private file of at most MAX_EXTRA_BYTES; ``#`` starts a comment.

    Each error names ``--extra`` and the line, never the file's path, its
    class or its regex: the rules are not loaded yet, so nothing masks a
    private folder name in the path. A class outside ``CLASS`` or in
    ``RESERVED_CLASSES`` raises ValueError, since it would reach the
    terminal and the TSV rows; so does a rule naming the reserved
    ``fae_url_path`` group (its matches would be dropped as web addresses,
    so the rule would never fire), a regex that does not compile and a
    class that a loaded rule matches (``check_labels``).
    """
    pairs = []
    lines = read_extra(path)
    if len(lines) > MAX_EXTRA:
        raise ValueError(f"--extra: more than {MAX_EXTRA} lines")
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cls, sep, regex = line.partition("\t")
        cls = cls.strip()
        if not sep or not regex:
            raise ValueError(f"--extra:{number}: want class<TAB>regex")
        if not CLASS.fullmatch(cls) or cls in RESERVED_CLASSES:
            raise ValueError(f"--extra:{number}: a class is 1 to 64 letters, digits, '_', '.' or '-', not 'unscanned'")
        if URL_SKIP in regex:
            raise ValueError(f"--extra:{number}: the group name {URL_SKIP} is reserved for the scanner")
        check_rule(number, cls, regex)
        pairs.append((cls, regex, number))
    check_labels(pairs)
    return [(cls, regex) for cls, regex, _ in pairs]


def read_extra(path: pathlib.Path) -> list:
    """Return the lines of the ``--extra`` file; a read error raises ValueError naming ``--extra``, never the path.

    A deadline (TimeoutError) passes through unchanged: its text names the
    run, not the file.
    """
    try:
        return tree_walk.read_regular(path, MAX_EXTRA_BYTES).decode("utf-8").splitlines()
    except TimeoutError:
        raise
    except OSError as exc:
        raise ValueError(f"--extra: cannot read it ({exc.strerror or type(exc).__name__})") from None
    except UnicodeDecodeError:
        raise ValueError("--extra: not UTF-8 text") from None
    except ValueError as exc:
        raise ValueError(f"--extra: {str(exc).rpartition(': ')[2]}") from None


def check_labels(pairs: list) -> None:
    """Raise ValueError naming the line of the first ``--extra`` class that a loaded rule matches.

    Class names are printed and written unmasked, so a class holding a
    private term would leak it; each is tried against the built-in rules
    and every extra rule, under the per-file CPU deadline.
    """
    rules = compile_patterns(merge_extra(PATTERNS, [(cls, regex) for cls, regex, _ in pairs]))
    with tree_walk.deadline(SCAN_SECONDS, "checking the --extra class names (check --extra rules)", "cpu"):
        for cls, _, number in pairs:
            if find_spans(cls, rules):
                raise ValueError(f"--extra:{number}: a loaded rule matches this class name; pick a neutral one")


def check_rule(number: int, cls: str, regex: str) -> None:
    """Compile one ``--extra`` rule; on failure raise ValueError naming its line and regex position, not its text."""
    try:
        compile_patterns([(cls, regex)])
    except ValueError as exc:
        where = getattr(exc.__cause__, "pos", None)
        at = f" at position {where}" if where is not None else f" ({type(exc.__cause__).__name__})"
        raise ValueError(f"--extra:{number}: bad regex{at}") from exc


def merge_extra(table: dict, pairs: list) -> list:
    """Return ``(class, regex)`` rules: every built-in class, then each extra pair as its own rule."""
    return list(table.items()) + [(cls, regex) for cls, regex in pairs]


def compile_patterns(rules) -> list:
    """Compile each rule (a class table or ``(class, regex)`` list) in multiline mode.

    A regex that is malformed, nested past the parser's recursion limit or
    holds a repeat count too large raises ValueError.
    """
    compiled = []
    for cls, regex in (rules.items() if isinstance(rules, dict) else rules):
        try:
            compiled.append((cls, re.compile(regex, re.M)))
        except (re.error, RecursionError, OverflowError) as exc:
            raise ValueError(f"class {cls}: bad regex: {exc}") from exc
    return compiled


MASK = compile_patterns(PATTERNS)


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
    """Return the text of UTF-8 bytes, or of UTF-8/16/32 bytes marked by a BOM; None if undecodable or holding NUL.

    A lone CR becomes LF, one character for one, so line-start rules and
    line numbers see the lines Lua sees and match offsets stay the same.
    """
    codec = next((name for bom, name in BOMS if raw.startswith(bom)), "utf-8")
    try:
        text = raw.decode(codec)
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else LONE_CR.sub("\n", text)


def shown(text: str) -> str:
    """Mask a match: its first 3 characters and its length, or its length alone under 8 characters."""
    size = len(text)
    return f"…(len {size})" if size < 8 else f"{text[:3]}…(len {size})"


def counted(rx: re.Pattern, m: re.Match) -> bool:
    """Return False for a match taken by the reserved ``fae_url_path`` branch (a web address), True otherwise."""
    return URL_SKIP not in rx.groupindex or m.start(URL_SKIP) < 0


def keep_earliest(heap: list, room: int, rank: tuple, cls: str, m: re.Match) -> None:
    """Keep in ``heap`` the ``room`` matches with the smallest ``rank`` (start offset, rule number).

    ``heap`` is a max-heap through negated ranks, so its top is the latest
    match kept; it never holds more than ``room`` items, and a match is
    masked only when it is kept.
    """
    negated = (-rank[0], -rank[1])
    if len(heap) < room:
        heapq.heappush(heap, (negated, cls, shown(m.group(0))))
    elif heap and negated > heap[0][0]:
        heapq.heapreplace(heap, (negated, cls, shown(m.group(0))))


def scan_text(rel: str, text: str, compiled: list, kept: list | None = None, cap: int | None = None) -> tuple:
    """Return (kept, counts): add the earliest hits to ``kept`` up to ``cap`` (default MAX_HITS); count every match.

    A hit is (class, file, line, shown); a match may span lines and its line
    is the ``\\n``-counted line where it starts. Across all rules, the
    matches with the smallest start offsets (ties: rule order) fill the room
    left under the cap, so an early match of a later rule is never displaced
    by a late match of an earlier rule, and no more than that room is held
    at any time. The hits added here are ordered by offset. A match taken by
    the reserved web-address branch is not counted.
    """
    kept = [] if kept is None else kept
    room = max((MAX_HITS if cap is None else cap) - len(kept), 0)
    heap, counts = [], {}
    for number, (cls, rx) in enumerate(compiled):
        for m in rx.finditer(text):
            if counted(rx, m):
                counts[cls] = counts.get(cls, 0) + 1
                keep_earliest(heap, room, (m.start(), number), cls, m)
    line, last = 1, 0
    for negated, cls, masked in sorted(heap, reverse=True):
        line += text.count("\n", last, -negated[0])
        last = -negated[0]
        kept.append((cls, rel, line, masked))
    return kept, counts


def add_counts(total: dict, more: dict) -> None:
    """Add per-class counts from ``more`` into ``total``."""
    for cls, count in more.items():
        total[cls] = total.get(cls, 0) + count


def find_spans(text: str, compiled: list, shift: int = 0) -> list:
    """Return the ``(start, end)`` span of every counted, non-empty rule match in ``text``, moved by ``shift``."""
    spans = []
    for _, rx in compiled:
        spans += [(m.start() + shift, m.end() + shift) for m in rx.finditer(text)
                  if m.end() > m.start() and counted(rx, m)]
    return spans


def mask_spans(text: str, spans: list) -> str:
    """Replace each run of overlapping or touching spans with the masked form of the original characters it covers."""
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts, cursor = [], 0
    for start, end in merged:
        parts += [text[cursor:start], shown(text[start:end])]
        cursor = end
    return "".join(parts) + text[cursor:]


def path_hits(rel: str, compiled: list, seen: set) -> tuple:
    """Return (new ``(class, shown)`` hits, spans) of matches in ``/<rel>`` that cross a folder boundary.

    The leading ``/`` counts as a boundary, so a top-level ``root/`` folder
    is a hit. Spans are in ``rel`` coordinates. A match counts once: one
    already seen at a shallower path (same class, start and matched prefix)
    is not new.
    """
    full, hits, spans = "/" + rel, [], []
    for cls, rx in compiled:
        for m in rx.finditer(full):
            if "/" not in full[m.start():m.end()] or not counted(rx, m):
                continue
            spans.append((max(m.start() - 1, 0), m.end() - 1))
            key = (cls, m.start(), full[:m.end()])
            if key not in seen:
                seen.add(key)
                hits.append((cls, shown(m.group(0))))
    return hits, spans


def scan_names(tree: pathlib.Path, pairs: list, compiled: list, kept: list) -> tuple:
    """Scan every entry name, and every path across folders, against every rule; return (masked labels, counts).

    Hits go into ``kept`` (line 0) while it holds under MAX_HITS; every
    match is counted. A label masks the spans of its parent, of its own
    name and of every match crossing a folder boundary in its path. Each
    name gets its own ``SCAN_SECONDS`` CPU deadline, so a long tree never
    runs out of time on rules that are fast per name.
    """
    labels, spans, counts, seen = {}, {}, {}, set()
    rules = compiled + compile_patterns(NAME_PATTERNS)
    for path, _ in pairs:
        rel, start = path.relative_to(tree).as_posix(), len(kept)
        with tree_walk.deadline(SCAN_SECONDS, "a file name scan (check --extra rules)", "cpu"):
            _, found = scan_text(rel, path.name, rules, kept)
            crossing, cross_spans = path_hits(rel, compiled, seen)
            own = find_spans(path.name, compiled, len(rel) - len(path.name))
        kept[start:] = [hit[:2] + (0,) + hit[3:] for hit in kept[start:]]
        add_counts(counts, found)
        for cls, text in crossing:
            counts[cls] = counts.get(cls, 0) + 1
            if len(kept) < MAX_HITS:
                kept.append((cls, rel, 0, text))
        parent = path.parent.relative_to(tree).as_posix()
        spans[rel] = ([] if parent == "." else spans[parent]) + own + cross_spans
        labels[rel] = mask_spans(rel, spans[rel])
    return labels, counts


def read_file(path: pathlib.Path, listed, room: int, tree: pathlib.Path) -> bytes | None:
    """Return the bytes of a listed file, opened below ``tree`` without following links from one identity-checked
    handle, or None when over ``room`` bytes."""
    handle, info = tree_walk.open_regular(path, listed, tree)
    with handle:
        if info.st_size > room:
            return None
        raw = handle.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError(f"{path}: changed while reading")
    return raw


def scan_files(tree: pathlib.Path, files: list, rule_sets: tuple, kept: list, labels: dict) -> tuple:
    """Return (counts, files scanned, unscanned, digests) for the listed files, within byte, hit and time budgets.

    ``rule_sets`` is (rules, shell rules); a file with a SHELL_SUFFIXES
    suffix is scanned with the shell rules, every other file with the rules.
    ``digests`` maps each file read to (listed status, sha256 of the bytes
    read), for ``tree_walk.recheck`` to hash it again after the scan.
    """
    counts, scanned, unscanned, budget, digests = {}, 0, [], MAX_TOTAL_BYTES, {}
    for path, listed in files:
        rel = path.relative_to(tree).as_posix()
        raw = read_file(path, listed, min(budget, MAX_FILE_BYTES), tree)
        if raw is None:
            unscanned.append((rel, f"over total budget of {MAX_TOTAL_BYTES} bytes"))
            continue
        budget -= len(raw)
        digests[path] = (listed, hashlib.sha256(raw).hexdigest())
        text = decode(raw)
        if text is None:
            unscanned.append((rel, "not UTF-8 text: undecodable or holds NUL"))
            continue
        compiled = rule_sets[path.suffix.lower() in SHELL_SUFFIXES]
        with tree_walk.deadline(SCAN_SECONDS, f"scan of {labels[rel]} (check --extra rules)", "cpu"):
            _, found = scan_text(rel, text, compiled, kept)
        add_counts(counts, found)
        scanned += 1
    return counts, scanned, unscanned, digests


def write_out(folder: int, name: str, result: tuple) -> None:
    """Replace ``name`` in the pinned folder ``folder`` whole with every kept hit and unscanned path as TSV rows,
    paths masked, every field escaped."""
    hits, _, _, unscanned, labels = result
    field = tree_walk.tsv_field
    rows = ["class\tfile\tline\tshown"]
    rows += [f"{field(cls)}\t{field(labels[rel])}\t{line}\t{field(text)}" for cls, rel, line, text in hits]
    rows += [f"unscanned\t{field(f'{labels[rel]} ({why})')}\t0\t" for rel, why in unscanned]
    tree_walk.write_at(folder, name, "\n".join(rows) + "\n")


def report(compiled: list, result: tuple) -> None:
    """Print counts per class, hits over the cap, then up to MAX_PRINTED masked hits; every field escaped."""
    hits, counts, scanned, unscanned, labels = result
    field = tree_walk.tsv_field
    print(f"files scanned: {scanned}, unscanned: {len(unscanned)}")
    for cls in dict.fromkeys(cls for cls, _ in compiled):
        print(f"{field(cls)}\t{counts.get(cls, 0)}")
    if sum(counts.values()) > len(hits):
        print(f"hits over cap: {sum(counts.values()) - len(hits)}")
    lines = [f"{field(c)}\t{field(labels[r])}:{n}\t{field(t)}" for c, r, n, t in hits]
    lines += [f"unscanned\t{field(labels[r])} ({why})" for r, why in unscanned]
    for line in lines[:MAX_PRINTED]:
        print(line)


def check_out(tree: pathlib.Path, out: pathlib.Path | None, pairs: list, extra: pathlib.Path | None = None):
    """Return a descriptor pinning the folder of ``--out`` (None without ``--out``), checked to lie outside the tree.

    ValueError when ``--out`` names no file, names the ``--extra`` file or
    a tree file, or lies inside the scanned tree by name, by resolved path or
    by folder identity (``refuse_inside``), so an alias the names miss (a
    case-insensitive disk, a bind mount) is refused too.
    """
    if out is None:
        return None
    if out.name in ("", ".", ".."):
        raise ValueError(f"{out}: --out must name a file")
    if extra is not None and tree_walk.same_target(out, extra):
        raise ValueError(f"{out}: --out names the same file as --extra")
    lexical = pathlib.Path(os.path.abspath(out)).is_relative_to(os.path.abspath(tree))
    if lexical or out.resolve().is_relative_to(tree.resolve()):
        raise ValueError(f"{out}: --out is inside the scanned tree")
    folder = os.open(out.parent, tree_walk.DIR_FLAGS & ~getattr(os, "O_NOFOLLOW", 0))
    try:
        refuse_inside(folder, tree, out)
        try:
            info = os.stat(out.name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return folder
        if any(tree_walk.same_file(info, listed) for _, listed in pairs):
            raise ValueError(f"{out}: --out is the same file as a scanned tree file")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(folder)
        raise
    return folder


def refuse_inside(folder: int, tree: pathlib.Path, out: pathlib.Path) -> None:
    """Raise ValueError when the folder open as ``folder`` is ``tree`` or lies below it, by identity.

    It climbs ``..`` from the descriptor, one handle per level, up to
    MAX_DEPTH levels, and compares each folder with ``tree``; the walk ends
    at the top, where ``..`` is the folder itself.
    """
    target = os.stat(tree)
    current = os.dup(folder)
    try:
        for _ in range(MAX_DEPTH):
            info = os.fstat(current)
            if tree_walk.same_file(info, target):
                raise ValueError(f"{out}: --out is inside the scanned tree")
            parent = os.open("..", tree_walk.DIR_FLAGS, dir_fd=current)
            current, below = parent, current
            os.close(below)
            if tree_walk.same_file(os.fstat(current), info):
                return
    finally:
        with contextlib.suppress(OSError):
            os.close(current)
    raise ValueError(f"{out}: the --out folder is more than {MAX_DEPTH} levels deep")


def run(args: argparse.Namespace, compiled: list, extra: list) -> tuple:
    """List, scan names and files with ``compiled`` (built-in plus ``extra`` rules), re-list and re-hash to prove
    the tree held still, then write ``--out`` into its pinned folder, checked again first; return the result."""
    shell = compile_patterns(merge_extra(SHELL_PATTERNS, extra))
    pairs = tree_walk.entries(args.tree, MAX_FILES)
    folder = check_out(args.tree, args.out, pairs, args.extra)
    try:
        files, unscanned = list_files(args.tree, pairs)
        hits = []
        labels, counts = scan_names(args.tree, pairs, compiled, hits)
        found, scanned, late, digests = scan_files(args.tree, files, (compiled, shell), hits, labels)
        add_counts(counts, found)
        tree_walk.recheck(args.tree, MAX_FILES, tree_walk.snapshot(pairs), digests)
        result = (hits, counts, scanned, unscanned + late, labels)
        if folder is not None:
            refuse_inside(folder, args.tree, args.out)
            write_out(folder, args.out.name, result)
    finally:
        if folder is not None:
            with contextlib.suppress(OSError):
                os.close(folder)
    return result


def piece_spans(piece: str, masks: list, shift: int) -> list:
    """Return the spans of ``masks`` in ``piece``, also tried with a quote cut off its start, its end or both.

    A quoted path keeps its quote on its first and last piece
    (``"dir/name"``), so a rule anchored to the whole name is tried
    without that quote as well.
    """
    lead = 1 if piece.startswith(QUOTES) else 0
    tail = 1 if len(piece) > lead and piece.endswith(QUOTES) else 0
    spans = []
    for start, end in dict.fromkeys(((0, len(piece)), (lead, len(piece)), (0, len(piece) - tail),
                                     (lead, len(piece) - tail))):
        spans += find_spans(piece[start:end], masks, shift + start)
    return spans


def message_spans(text: str, masks: list) -> list:
    """Return the span of every match of ``masks`` in ``text`` and in each piece of it between separators.

    A message quotes a name inside a path or after ``: ``, so a rule
    anchored to a whole name (``^name$``), which matches in the name scan,
    is tried on each piece too: pieces between this system's path
    separators and ``: ``, then between those and white space, so a name
    holding a quote (or, on POSIX, a backslash) stays whole; then the same
    with ``/``, ``\\`` and quotes all as separators. Each piece is also
    tried with a quote cut off either end (see ``piece_spans``).
    """
    spans = find_spans(text, masks)
    for splitter in PIECE_SPLITS:
        cursor = 0
        for cut in [*splitter.finditer(text), None]:
            end = len(text) if cut is None else cut.start()
            spans += piece_spans(text[cursor:end], masks, cursor)
            cursor = end if cut is None else cut.end()
    return spans


def masked(text: str, masks: list) -> str:
    """Return ``text`` as one escaped line with every match of ``masks`` masked, under the per-file CPU deadline.

    Past the deadline (a backtracking ``--extra`` rule) the text is
    withheld and the returned text says so, rather than printed unmasked.
    """
    try:
        with tree_walk.deadline(SCAN_SECONDS, "masking the error message", "cpu"):
            return tree_walk.tsv_field(mask_spans(text, message_spans(text, masks)))
    except TimeoutError:
        return f"error message withheld: masking it passed the {SCAN_SECONDS} s deadline (check --extra rules)"


def exc_text(exc: Exception) -> str:
    """Return ``exc`` as text; an ``OSError`` path is written as it is, not quoted and escaped as ``str`` does.

    ``str`` of an ``OSError`` quotes its path and may escape a quote,
    backslash or hidden character in it, so a rule anchored to a name
    would no longer see that name whole; ``masked`` escapes the text once
    it is masked.
    """
    if not isinstance(exc, OSError) or exc.filename is None or not exc.strerror:
        return str(exc)
    paths = [name for name in (exc.filename, exc.filename2) if name is not None]
    shown = [os.fsdecode(name) if isinstance(name, (str, bytes, os.PathLike)) else str(name) for name in paths]
    return f"[Errno {exc.errno}] {exc.strerror}: {' -> '.join(shown)}"


def error_text(exc: Exception, masks: list) -> str:
    """Return ``exc`` (see ``exc_text``) as one escaped line masked by ``masks`` (see ``masked``)."""
    return masked(exc_text(exc), masks)


class MaskedParser(argparse.ArgumentParser):
    """An argument parser whose usage errors are masked by the built-in rules before they reach stderr.

    A stray argument may be a path holding an address or a home folder;
    the usage line and exit status 2 stay as argparse makes them.
    """

    def error(self, message: str):
        """Print the usage and the masked ``message`` to stderr and exit with status 2."""
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {masked(message, MASK)}\n")


def main(argv: list | None = None) -> int:
    """Scan ``--tree``; return 0 clean, 1 findings or unscanned, 2 usage or read error.

    An error message is masked by the built-in rules and, once they have
    loaded, by every ``--extra`` rule too.
    """
    parser = MaskedParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--extra", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    masks = MASK
    try:
        if not tree_walk.can_alarm():
            if args.extra:
                raise ValueError("--extra needs a per-file deadline (POSIX setitimer in the main thread); none here")
            print("content_scan: no deadline here (needs setitimer in the main thread)", file=sys.stderr)
        with tree_walk.deadline(RUN_SECONDS, "the scan run", "real"):
            extra = load_extra(args.extra) if args.extra else []
            masks = compile_patterns(merge_extra(PATTERNS, extra))
            result = run(args, masks, extra)
    except (OSError, ValueError) as exc:
        print(f"content_scan: {error_text(exc, masks)}", file=sys.stderr)
        return 2
    report(masks, result)
    return 1 if result[1] or result[3] else 0


if __name__ == "__main__":
    sys.exit(main())
