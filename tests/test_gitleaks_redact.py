# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
r"""Enforce bare --redact on every tracked gitleaks scan command and Python argv literal.

Model
-----
1. Tracked tree enumeration and regular-file reads:
   `tracked_scan_paths` reads the Git index through `tools/checkout_scope/tree.py` (`tree.tracked_entries` with
   inherited `GIT_*` removed, `GIT_CONFIG_GLOBAL` set to `os.devnull`, and `GIT_CONFIG_NOSYSTEM` set to `"1"`),
   bounded by `MAX_TRACKED_FILES`. Only regular Git modes (`100644`, `100755`) at stage `0` are accepted; any other
   mode or conflict stage raises `ValueError`. `read_regular_utf8` opens each eligible file with
   `os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK`, checks `stat.S_ISREG` on the descriptor, enforces
   `MAX_FILE_BYTES`, and decodes strict UTF-8. Platforms without `os.O_NOFOLLOW` or `os.O_NONBLOCK` skip this
   module with that stated reason (HISS-21).

2. Text rule:
   Applies to every tracked file whose repository-relative path equals `Makefile` or ends with `.yml`, `.yaml`,
   `.sh`, `.py`, or `.toml`. Physical `CRLF` line endings normalize to `LF` (`MAX_LINES` cap), and any physical
   line before the final split element that ends with an odd number of backslashes joins the following physical
   line by removing the single continuation backslash and `LF` (an even count is an escaped backslash and does not
   join). Each joined logical line keeps the 1-based physical line number where it began. On root `Makefile`
   recipe lines starting with a tab, leading tabs and any `@`, `+`, and `-` prefixes after them are stripped.
   Each logical line splits into command segments at `;`, `|`, `&&`, and `||` (`MAX_SEGMENTS_PER_LINE` cap).
   Within a segment, every gitleaks scan command (`MAX_COMMANDS_PER_SEGMENT` cap) — the word `gitleaks` not
   preceded by `[A-Za-z0-9_.-]` (matching bare `gitleaks` and quoted or path-prefixed forms such as
   `"${bin_dir}/gitleaks"`, `/usr/local/bin/gitleaks`, and `./gitleaks`, while excluding names such as
   `.gitleaks.toml` or `--ignore-gitleaks-allow`), optionally closed by `'`, `"`, `` ` ``, `\'`, or `\"`, then
   horizontal whitespace, then one of `git`, `dir`, `detect`, `protect`, or `stdin`, then horizontal whitespace,
   then a token starting with `-` — must hold the bare flag `--redact` before that command ends (the next gitleaks
   scan command in the segment, `;`, `|`, `&&`, `||`, or newline). Bare `--redact` must be preceded by horizontal
   whitespace and followed by horizontal whitespace, `\n`, a closing quote/backtick/parenthesis, or the end of the
   command span. `--redact=<value>` does not count because gitleaks reads a numeric value as a partial redaction
   percentage. A scan that passes `--redact=<value>` as well as a bare `--redact` is a finding in either order:
   gitleaks takes the last value, so a percentage after the bare flag shows part of each secret. The valued flag
   must follow horizontal whitespace and at most one quote (`'`, `"`, `\'`, or `\"`). Non-scan commands
   (`gitleaks version`, `command -v gitleaks`) and prose where the subcommand is followed by a word rather than `-`
   (such as `"missing full-history gitleaks git step"`) do not match.

3. Python argv rule:
   Applies to every tracked `.py` file. The file is parsed with `ast.parse` (a `SyntaxError` becomes a finding so
   invalid syntax cannot bypass the scan), walking at most `MAX_AST_NODES` nodes iteratively. Every `ast.List` or
   `ast.Tuple` literal (`MAX_LIST_ELEMENTS` cap) with at least two syntactic elements whose second element
   (`elts[1]`) is a `str` constant in `{"git", "dir", "detect", "protect", "stdin"}` must hold a `str` constant
   element equal to `"--redact"`, unless its first element is a `str` constant that does not name the binary: a
   first text item counts only as `gitleaks` or `gitleaks.exe`, bare or as the last part of a path, so a pair such
   as `("vcs", "git")` is no finding. A first element that is not a `str` constant, such as a variable holding the
   binary path, is still checked. Starred elements (`*extra`) count as unknown, so a literal that spreads another
   sequence must still include `"--redact"` itself. `"--redact=<value>"` elements do not count, and a literal that
   holds a `str` constant starting with `"--redact="` as well as `"--redact"` is a finding in either order.

Outside the model
-----------------
- `argv` sequences built at run time from non-literal parts (`append`, `extend`, `+` concatenation, comprehensions,
  helper return values, or a starred prefix `[*head, ...]` that moves the subcommand out of `elts[1]`), a global
  flag placed before the subcommand in an `argv` literal, and the position of `"--redact"` in the literal: it
  counts even after the option terminator `"--"`, where gitleaks reads it as a positional argument.
- Commands assembled at run time by string concatenation, formatting, or interpolation across expressions, or split
  across adjacent Python string literals without a physical backslash-newline continuation on an unredacted line.
- A single `&`, which does not split segments, so a `--redact` in the command after it covers the scan before it.
- YAML structure: a folded `run: >` scalar is read line by line, not as the one command the workflow runs.
- Global flags placed before the subcommand in text commands, scan invocations with zero flags after the subcommand,
  full shell quoting or expansion parsing (comments and string literals in eligible files are scanned lexically by
  the same text rule, command separators inside quoted flag arguments still split segments, and `--redact` inside a
  quoted argument of another flag on the same command span is not distinguished from a top-level flag), non-target
  paths (such as Markdown files or subdirectory Makefiles), and external tools outside this repository (such as
  `praetorctl security secrets`).
"""

from __future__ import annotations

import ast
import contextlib
import errno
import itertools
import os
import pathlib
import re
import stat
import tempfile
import unittest
from unittest import mock

import tool_loader

if not (hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK")):
    raise unittest.SkipTest("test_gitleaks_redact needs os.O_NOFOLLOW and os.O_NONBLOCK")

tree = tool_loader.load_tool("tools/checkout_scope/tree.py")
ROOT = tool_loader.ROOT
# bound: len(os.environ) inherited environment variables
FIXTURE_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

MAKEFILE_NAME = "Makefile"
TEXT_SUFFIXES = (".yml", ".yaml", ".sh", ".py", ".toml")
SUBCOMMANDS = frozenset({"git", "dir", "detect", "protect", "stdin"})
REDACT_FLAG = "--redact"
BINARY_WORD = "gitleaks"
# Names the binary has as the first item of an argv literal, bare or as the last part of a path.
BINARY_NAMES = frozenset({BINARY_WORD, BINARY_WORD + ".exe"})
SELF_REL_PATH = "tests/test_gitleaks_redact.py"

MAX_TRACKED_FILES = 10_000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_LINES = 100_000
MAX_SEGMENTS_PER_LINE = 1_024
MAX_COMMANDS_PER_SEGMENT = 256
MAX_AST_NODES = 500_000
MAX_LIST_ELEMENTS = 4_096

COMMAND_END_RE = re.compile(r"&&|\|\||[;|]")
SCAN_START_RE = re.compile(
    rf"""(?<![A-Za-z0-9_.-])gitleaks(?:\\["']|["'`])?[ \t]+(?P<subcommand>{'|'.join(sorted(SUBCOMMANDS))})[ \t]+-"""
)
BARE_REDACT_RE = re.compile(r"""(?<=[ \t])--redact(?=[ \t]|\\n|\\["']|["'`)]|\Z)""")
VALUED_REDACT_RE = re.compile(r"""(?<=[ \t])(?:\\?["'])?--redact=""")


def is_text_target(rel_path: str) -> bool:
    """Return whether repository-relative path rel_path is scanned by the text rule."""
    return rel_path == MAKEFILE_NAME or rel_path.endswith(TEXT_SUFFIXES)


def read_regular_utf8(path: pathlib.Path, label: str) -> str:
    """Read strict UTF-8 text from a regular file without blocking or following a symlink in the last part of path.

    A symlinked parent folder is followed.

    Raises ValueError when path is missing, a symlink, not a regular file, over MAX_FILE_BYTES, or not UTF-8.
    A close error on that error path is suppressed, so it never replaces the error being raised.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ValueError(f"{label}: cannot open regular file ({exc.strerror or exc})") from exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError(f"{label}: not a regular file")
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        # A close error must not replace the open-check error being raised.
        with contextlib.suppress(OSError):
            os.close(descriptor)
        raise
    with stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(f"{label}: exceeds {MAX_FILE_BYTES} bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label}: invalid UTF-8 ({exc.reason})") from exc


def join_continuations(text: str) -> list[tuple[int, str]]:
    """Join physical lines ending with an odd number of backslashes before LF.

    CRLF normalizes to LF first. Each logical line removes the single continuation backslash and LF, and keeps the
    1-based physical line number where it began. Raises ValueError above MAX_LINES physical lines; a final LF ends
    the last line and does not count as a further line.
    """
    physical = text.replace("\r\n", "\n").split("\n")
    # A final LF ends the last line; the empty item split leaves after it is not a physical line.
    line_count = len(physical) - 1 if physical[-1] == "" else len(physical)
    if line_count > MAX_LINES:
        raise ValueError(f"input exceeds {MAX_LINES} physical lines")
    total = len(physical)
    joined: list[tuple[int, str]] = []
    start = 1
    pending: list[str] = []
    for number, line in enumerate(physical, start=1):  # bound: MAX_LINES + 1, the last empty after a final LF
        if not pending:
            start = number
        backslashes = len(line) - len(line.rstrip("\\"))
        if backslashes % 2 == 1 and number < total:
            pending.append(line[:-1])
            continue
        pending.append(line)
        joined.append((start, "".join(pending)))
        pending.clear()
    return joined


def segment_redact_findings(rel_path: str, line_number: int, segment: str) -> list[str]:
    """Return findings for gitleaks scan commands in one segment that lack bare --redact or also pass a valued one.

    Each command gives at most one finding. A bare flag does not excuse `--redact=<value>`, whichever comes first.
    """
    matches = list(itertools.islice(SCAN_START_RE.finditer(segment), MAX_COMMANDS_PER_SEGMENT + 1))
    if len(matches) > MAX_COMMANDS_PER_SEGMENT:
        raise ValueError(f"{rel_path}:{line_number}: segment exceeds {MAX_COMMANDS_PER_SEGMENT} commands")
    findings: list[str] = []
    for index, match in enumerate(matches):  # bound: at most MAX_COMMANDS_PER_SEGMENT matches
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(segment)
        args_span = segment[match.end("subcommand"):stop]
        subcommand = match.group("subcommand")
        if BARE_REDACT_RE.search(args_span) is None:
            findings.append(f"{rel_path}:{line_number}: gitleaks {subcommand} command missing bare --redact")
        elif VALUED_REDACT_RE.search(args_span) is not None:
            findings.append(f"{rel_path}:{line_number}: gitleaks {subcommand} command also passes --redact=<value>")
    return findings


def text_redact_findings(rel_path: str, text: str) -> list[str]:
    """Return text-rule findings for rel_path after joining backslash-newline continuations."""
    if not is_text_target(rel_path):
        return []
    findings: list[str] = []
    is_makefile = rel_path == MAKEFILE_NAME
    for line_number, logical in join_continuations(text):  # bound: MAX_LINES + 1, the last empty after a final LF
        candidate = logical.lstrip("\t").lstrip("@+-") if is_makefile and logical.startswith("\t") else logical
        segments = COMMAND_END_RE.split(candidate, maxsplit=MAX_SEGMENTS_PER_LINE + 1)
        if len(segments) > MAX_SEGMENTS_PER_LINE:
            raise ValueError(f"{rel_path}:{line_number}: line exceeds {MAX_SEGMENTS_PER_LINE} command segments")
        for segment in segments:  # bound: at most MAX_SEGMENTS_PER_LINE segments
            findings.extend(segment_redact_findings(rel_path, line_number, segment))
    return findings


def _is_str_constant(node: ast.AST) -> bool:
    """Return whether AST node is an ast.Constant holding a str value."""
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def is_binary_name(value: str) -> bool:
    """Return whether text value names the gitleaks binary, bare or as the last part of a path."""
    return value.replace("\\", "/").rsplit("/", 1)[-1] in BINARY_NAMES


def _literal_missing_redact(node: ast.List | ast.Tuple, rel_path: str) -> str | None:
    """Return an argv-rule finding when list or tuple node is an unredacted gitleaks scan literal, else None.

    The second item must be a scan subcommand. A first item that is a text constant must name the binary (see
    is_binary_name), so a pair such as ("vcs", "git") is not an argv literal; a first item that is not a constant,
    such as a variable holding the binary path, is checked. A literal that holds --redact is still a finding when it
    also holds a text constant starting with --redact=, whichever comes first.
    """
    if len(node.elts) > MAX_LIST_ELEMENTS:
        raise ValueError(f"{rel_path}:{node.lineno}: sequence literal exceeds {MAX_LIST_ELEMENTS} elements")
    if len(node.elts) < 2 or not _is_str_constant(node.elts[1]):
        return None
    subcommand = node.elts[1].value
    if subcommand not in SUBCOMMANDS:
        return None
    first = node.elts[0]
    if _is_str_constant(first) and not is_binary_name(first.value):
        return None
    # bound: at most MAX_LIST_ELEMENTS elements in node.elts
    texts = [elt.value for elt in node.elts if _is_str_constant(elt)]
    if REDACT_FLAG not in texts:
        return f"{rel_path}:{node.lineno}: gitleaks {subcommand} argv literal missing '--redact'"
    if any(text.startswith(REDACT_FLAG + "=") for text in texts):
        return f"{rel_path}:{node.lineno}: gitleaks {subcommand} argv literal also holds '--redact=<value>'"
    return None


def argv_redact_findings(rel_path: str, text: str) -> list[str]:
    """Return argv-rule findings for list and tuple literals in Python source text."""
    if not rel_path.endswith(".py"):
        return []
    try:
        parsed = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        line = exc.lineno or 1
        return [f"{rel_path}:{line}: invalid Python syntax ({exc.msg})"]
    nodes = list(itertools.islice(ast.walk(parsed), MAX_AST_NODES + 1))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError(f"{rel_path}: AST exceeds {MAX_AST_NODES} nodes")
    hits: list[tuple[int, int, str]] = []
    for node in nodes:  # bound: at most MAX_AST_NODES AST nodes
        if isinstance(node, (ast.List, ast.Tuple)):
            finding = _literal_missing_redact(node, rel_path)
            if finding is not None:
                hits.append((node.lineno, node.col_offset, finding))
    hits.sort()
    # bound: at most MAX_AST_NODES recorded findings
    return [finding for _, _, finding in hits]


def scan_tracked_text(rel_path: str, text: str) -> list[str]:
    """Return text-rule findings followed by Python argv-rule findings (sorted by line and column) for rel_path."""
    findings = text_redact_findings(rel_path, text)
    if rel_path.endswith(".py"):
        findings.extend(argv_redact_findings(rel_path, text))
    return findings


def tracked_scan_paths(root: pathlib.Path = ROOT) -> list[str]:
    """Return sorted distinct eligible tracked paths under root via tools/checkout_scope/tree.py."""
    entries = tree.tracked_entries(root, env=FIXTURE_ENV)
    if len(entries) > MAX_TRACKED_FILES:
        raise ValueError(f"{root}: Git index exceeds {MAX_TRACKED_FILES} entries")
    eligible: set[str] = set()
    for mode, stage, path in entries:  # bound: at most MAX_TRACKED_FILES index entries
        if mode not in tree.ALLOWED_MODES:
            raise ValueError(f"{path}: unsupported Git mode {mode}")
        if stage != 0:
            raise ValueError(f"{path}: unsupported Git stage {stage}")
        if is_text_target(path) or path.endswith(".py"):
            eligible.add(path)
    return sorted(eligible)


def scan_repository(root: pathlib.Path = ROOT) -> list[str]:
    """Scan all eligible tracked files under root and return every gitleaks --redact finding."""
    paths = tracked_scan_paths(root)
    findings: list[str] = []
    for rel_path in paths:  # bound: at most MAX_TRACKED_FILES eligible paths
        source = read_regular_utf8(root / rel_path, rel_path)
        findings.extend(scan_tracked_text(rel_path, source))
    return findings


def yaml_rel_path(stem: str, suffix: str = ".yml") -> str:
    """Assemble a YAML fixture path at run time so this module holds no YAML file constant (unique-yaml-reader)."""
    return f"{stem}{suffix}"


def join_words(*words: str) -> str:
    """Join tokens with single spaces so negative fixtures place no literal scan command in this module's text."""
    return " ".join(words)


def _planted_cases() -> tuple[tuple[str, str, str, list[str]], ...]:
    """Return the eight brief-mandated planted (label, path, text, expected_findings) cases."""
    workflow_path = yaml_rel_path(".github/workflows/secrets")
    workflow_missing = (
        "steps:\n"
        "  - run: |\n"
        f"      {join_words(BINARY_WORD, 'git', '--config', '.gitleaks.toml', '--exit-code', '1')}\n"
    )
    quoted_prefixed = join_words(
        f'"${{bin_dir}}/{BINARY_WORD}"', "dir", "--config", ".gitleaks.toml", "--exit-code", "1", "."
    )
    continued_redacted = (
        f"{join_words(BINARY_WORD, 'git', '--config', '.gitleaks.toml', '--exit-code', '1')} \\\n"
        "  --no-banner \\\n"
        "  --redact\n"
    )
    partial_redact = f"\t{join_words(BINARY_WORD, 'dir', '--config', '.gitleaks.toml', '--redact=50', '.')}\n"
    argv_missing = 'def args(binary: str, root: str) -> list[str]:\n    return [binary, "dir", root]\n'
    argv_redacted = 'def args(binary: str, root: str) -> list[str]:\n    return [binary, "dir", "--redact", root]\n'
    non_scan = (
        f"command -v {BINARY_WORD} >/dev/null 2>&1\n"
        f'"${{bin_dir}}/{BINARY_WORD}" version\n'
        f"{BINARY_WORD} version\n"
    )
    prose_line = 'FAULT = "secrets.yml: missing full-history gitleaks git step"\n'
    return (
        (
            "workflow_without_redact",
            workflow_path,
            workflow_missing,
            [f"{workflow_path}:3: gitleaks git command missing bare --redact"],
        ),
        (
            "path_prefixed_quoted_without_redact",
            "tools/check.sh",
            quoted_prefixed + "\n",
            ["tools/check.sh:1: gitleaks dir command missing bare --redact"],
        ),
        ("redact_on_continuation_line", workflow_path, continued_redacted, []),
        (
            "redact_percentage_value",
            MAKEFILE_NAME,
            partial_redact,
            ["Makefile:1: gitleaks dir command missing bare --redact"],
        ),
        (
            "argv_literal_without_redact",
            "tests/sample.py",
            argv_missing,
            ["tests/sample.py:2: gitleaks dir argv literal missing '--redact'"],
        ),
        ("argv_literal_with_redact", "tests/sample.py", argv_redacted, []),
        ("version_and_command_lookup", "tools/check.sh", non_scan, []),
        ("prose_subcommand_followed_by_word", "tests/sample.py", prose_line, []),
    )


def _review_planted_cases() -> tuple[tuple[str, str, str, list[str]], ...]:
    """Return the planted cases from the review of the first rule: an unrelated pair and a binary named by path."""
    return (
        ("argv_unrelated_tuple", "tests/sample.py", 'PAIR = ("vcs", "git")\n', []),
        (
            "argv_binary_path_without_redact",
            "tests/sample.py",
            f'ARGS = ("/usr/bin/{BINARY_WORD}", "git", "-v")\n',
            ["tests/sample.py:1: gitleaks git argv literal missing '--redact'"],
        ),
    )


class GitleaksRedactTests(unittest.TestCase):
    """Repository sweep plus planted positive, negative, and boundary tests for gitleaks --redact enforcement."""

    def test_repository_tracked_tree_has_zero_findings(self) -> None:
        """Every eligible tracked file in the repository carries bare --redact on gitleaks scans."""
        self.assertEqual(scan_repository(ROOT), [])

    def test_this_module_has_zero_findings(self) -> None:
        """This test module passes both the text rule and the Python argv rule once tracked."""
        source = read_regular_utf8(ROOT / SELF_REL_PATH, SELF_REL_PATH)
        self.assertEqual(scan_tracked_text(SELF_REL_PATH, source), [])

    def test_planted_cases_match_exact_findings(self) -> None:
        """Replay the ten planted cases through scan_tracked_text with exact finding text."""
        for label, path, text, expected in _planted_cases() + _review_planted_cases():  # bound: ten planted cases
            with self.subTest(case=label):
                self.assertEqual(scan_tracked_text(path, text), expected)

    def test_all_subcommands_enforced_in_text_and_argv(self) -> None:
        """Every scan subcommand (git, dir, detect, protect, stdin) is checked in both rules."""
        for subcommand in sorted(SUBCOMMANDS):  # bound: five gitleaks scan subcommands
            with self.subTest(subcommand=subcommand):
                bad_cmd = join_words(BINARY_WORD, subcommand, "--no-banner") + "\n"
                good_cmd = join_words(BINARY_WORD, subcommand, "--no-banner", "--redact") + "\n"
                self.assertEqual(
                    scan_tracked_text("tools/run.sh", bad_cmd),
                    [f"tools/run.sh:1: gitleaks {subcommand} command missing bare --redact"],
                )
                self.assertEqual(scan_tracked_text("tools/run.sh", good_cmd), [])
                bad_tuple = f'ARGS = (binary, "{subcommand}", root)\n'
                good_tuple = f'ARGS = (binary, "{subcommand}", "--redact", root)\n'
                self.assertEqual(
                    scan_tracked_text("tests/sub.py", bad_tuple),
                    [f"tests/sub.py:1: gitleaks {subcommand} argv literal missing '--redact'"],
                )
                self.assertEqual(scan_tracked_text("tests/sub.py", good_tuple), [])

    def test_command_terminators_and_escaped_backslashes_bound_redact(self) -> None:
        """A --redact after ;, |, &&, ||, or an even-backslash line end does not satisfy an earlier scan command."""
        unredacted = join_words(BINARY_WORD, "git", "--exit-code", "1")
        cases = (
            ("semicolon", f"{unredacted} ; echo --redact\n", ["a.sh:1: gitleaks git command missing bare --redact"]),
            ("pipe", f"{unredacted} | tee log --redact\n", ["a.sh:1: gitleaks git command missing bare --redact"]),
            ("and_if", f"{unredacted} && echo --redact\n", ["a.sh:1: gitleaks git command missing bare --redact"]),
            ("or_if", f"{unredacted} || echo --redact\n", ["a.sh:1: gitleaks git command missing bare --redact"]),
            (
                "second_command_missing",
                f"{unredacted} --redact && {join_words(BINARY_WORD, 'protect', '--staged')}\n",
                ["a.sh:1: gitleaks protect command missing bare --redact"],
            ),
            (
                "even_trailing_backslashes_do_not_join",
                f"{unredacted} \\\\\n  --redact\n",
                ["a.sh:1: gitleaks git command missing bare --redact"],
            ),
            (
                "adjacent_scan_in_same_segment",
                f"wrap {unredacted} {join_words(BINARY_WORD, 'dir', '--no-banner', '--redact')}\n",
                ["a.sh:1: gitleaks git command missing bare --redact"],
            ),
            ("crlf_continuation_joins", f"{unredacted} \\\r\n  --redact\r\n", []),
            ("stderr_redirect_before_pipe", f"{unredacted} --redact 2>&1 | tee out.log\n", []),
            ("makefile_dash_prefix", f"\t-{unredacted}\n", ["Makefile:1: gitleaks git command missing bare --redact"]),
        )
        for label, text, expected in cases:  # bound: ten boundary cases
            path = MAKEFILE_NAME if label == "makefile_dash_prefix" else "a.sh"
            with self.subTest(case=label):
                self.assertEqual(scan_tracked_text(path, text), expected)

    def test_valued_redact_next_to_bare_redact_is_refused_in_text(self) -> None:
        """A percentage flag next to a bare one is one finding in either order; look-alike flags are not."""
        scan = join_words(BINARY_WORD, "git", "--no-banner")
        finding = "a.sh:1: gitleaks git command also passes --redact=<value>"
        cases = (
            ("bare_then_value", f"{scan} --redact --redact=50\n", [finding]),
            ("value_then_bare", f"{scan} --redact=50 --redact\n", [finding]),
            ("quoted_value", f'{scan} --redact "--redact=50"\n', [finding]),
            ("escaped_quote_value", f'{scan} --redact \\"--redact=50\\"\n', [finding]),
            ("value_only_keeps_its_message", f"{scan} --redact=50\n",
             ["a.sh:1: gitleaks git command missing bare --redact"]),
            ("bare_only", f"{scan} --redact\n", []),
            ("look_alike_flags", f"{scan} --redact --redacted=1 --no-redact=1\n", []),
            ("value_in_next_segment", f"{scan} --redact ; echo --redact=50\n", []),
            (
                "value_in_next_scan",
                f"{scan} --redact {join_words(BINARY_WORD, 'dir', '--redact', '--redact=50')}\n",
                ["a.sh:1: gitleaks dir command also passes --redact=<value>"],
            ),
        )
        for label, text, expected in cases:  # bound: nine cases
            with self.subTest(case=label):
                self.assertEqual(scan_tracked_text("a.sh", text), expected)

    def test_valued_redact_next_to_bare_redact_is_refused_in_argv(self) -> None:
        """An argv literal with both flags is one finding in either order; look-alike flags are not."""
        source = (
            'BARE_THEN_VALUE = [binary, "git", "--redact", "--redact=50"]\n'
            'VALUE_THEN_BARE = (binary, "dir", "--redact=50", "--redact")\n'
            'BARE_ONLY = [binary, "git", "--redact", root]\n'
            'LOOK_ALIKE = [binary, "git", "--redact", "--redacted=1", "--no-redact=1"]\n'
        )
        self.assertEqual(
            scan_tracked_text("tests/argv_cases.py", source),
            [
                "tests/argv_cases.py:1: gitleaks git argv literal also holds '--redact=<value>'",
                "tests/argv_cases.py:2: gitleaks dir argv literal also holds '--redact=<value>'",
            ],
        )

    def test_argv_starred_elements_and_near_misses(self) -> None:
        """Starred elements and --redact=<value> do not satisfy the argv rule; non-subcommand positions pass."""
        source = (
            'EXTRA = ["--redact"]\n'
            'SPREAD_ONLY = [binary, "dir", *EXTRA, root]\n'
            'SPREAD_WITH_REDACT = [binary, "dir", "--redact", *EXTRA, root]\n'
            'PARTIAL_VALUE = [binary, "git", "--redact=100", root]\n'
            'FIRST_POS = ("git", "ls-files", "-z")\n'
            'SYNTAX_ORDER = [\n'
            '    [binary, "stdin", root],\n'
            ']\n'
        )
        self.assertEqual(
            scan_tracked_text("tests/argv_cases.py", source),
            [
                "tests/argv_cases.py:2: gitleaks dir argv literal missing '--redact'",
                "tests/argv_cases.py:4: gitleaks git argv literal missing '--redact'",
                "tests/argv_cases.py:7: gitleaks stdin argv literal missing '--redact'",
            ],
        )

    def test_target_filtering_syntax_errors_and_git_fixture_scan(self) -> None:
        """Non-target paths are skipped and invalid Python syntax is a finding.

        scan_repository scans the entries tree.tracked_entries returns, mocked here, so no Git index is read. An entry
        with a symlink mode or a conflict stage is refused, and so is a symlink on disk.
        """
        unredacted = join_words(BINARY_WORD, "dir", "--exit-code", "1") + "\n"
        self.assertEqual(scan_tracked_text("docs/notes.md", unredacted), [])
        self.assertEqual(scan_tracked_text("sub/Makefile", unredacted), [])
        self.assertEqual(scan_tracked_text("config.toml", 'args = ["bin", "dir", "."]\n'), [])
        syntax_findings = scan_tracked_text("tests/broken.py", "def broken(:\n")
        self.assertEqual(len(syntax_findings), 1)
        self.assertIn("tests/broken.py:1: invalid Python syntax", syntax_findings[0])
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            workflow_rel = yaml_rel_path(".github/workflows/check")
            workflow_file = repo / workflow_rel
            workflow_file.parent.mkdir(parents=True)
            workflow_file.write_text(f"run: {unredacted}", encoding="utf-8")
            (repo / "README.md").write_text(unredacted, encoding="utf-8")
            staged = [("100644", 0, workflow_rel), ("100644", 0, "README.md")]
            with mock.patch.object(tree, "tracked_entries", return_value=staged):
                self.assertEqual(
                    scan_repository(repo),
                    [f"{workflow_rel}:1: gitleaks dir command missing bare --redact"],
                )
            with (
                mock.patch.object(tree, "tracked_entries", return_value=[("120000", 0, workflow_rel)]),
                self.assertRaisesRegex(ValueError, r"unsupported Git mode 120000"),
            ):
                tracked_scan_paths(repo)
            with (
                mock.patch.object(tree, "tracked_entries", return_value=[("100644", 1, workflow_rel)]),
                self.assertRaisesRegex(ValueError, r"unsupported Git stage 1"),
            ):
                tracked_scan_paths(repo)
            with self.subTest(case="symlink"):
                self.assert_symlink_refused(repo, workflow_file)

    def assert_symlink_refused(self, repo: pathlib.Path, target: pathlib.Path) -> None:
        """Assert read_regular_utf8 refuses a symlink to target; skip where the host denies symlinks (HISS-21)."""
        link = repo / "link.sh"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"this host denies creating symlinks: {exc}")
        with self.assertRaisesRegex(ValueError, r"link\.sh: cannot open regular file"):
            read_regular_utf8(link, "link.sh")

    def test_symlink_check_skips_where_symlinks_are_denied(self) -> None:
        """A host that refuses symlink creation skips the symlink check instead of failing the suite (HISS-21)."""
        for denial in (OSError(errno.EPERM, "Operation not permitted"), NotImplementedError("no symlinks")):
            with self.subTest(denial=type(denial).__name__), tempfile.TemporaryDirectory() as tmp:
                repo = pathlib.Path(tmp)
                with (
                    mock.patch.object(pathlib.Path, "symlink_to", side_effect=denial),
                    self.assertRaises(unittest.SkipTest),
                ):
                    self.assert_symlink_refused(repo, repo / "target.sh")

    def test_resource_caps_and_regular_file_guards(self) -> None:
        """Enforce every declared MAX_* cap and reject directories, oversize files, and non-UTF-8 bytes."""
        with mock.patch(f"{__name__}.MAX_LINES", 2):
            self.assertEqual(join_continuations("a\nb\n")[:2], [(1, "a"), (2, "b")])
            self.assertEqual(join_continuations("a\nb")[:2], [(1, "a"), (2, "b")])
            for over in ("a\nb\nc\n", "a\nb\nc", "a\nb\n\n"):  # bound: three inputs one line over the cap
                with self.subTest(over=over), self.assertRaisesRegex(ValueError, r"exceeds 2 physical lines"):
                    join_continuations(over)
        with (
            mock.patch(f"{__name__}.MAX_SEGMENTS_PER_LINE", 2),
            self.assertRaisesRegex(ValueError, r"exceeds 2 command segments"),
        ):
            text_redact_findings("a.sh", "echo 1 ; echo 2 ; echo 3")
        cmd_one = join_words(BINARY_WORD, "git", "-v", "--redact")
        cmd_two = join_words(BINARY_WORD, "dir", "-v", "--redact")
        with (
            mock.patch(f"{__name__}.MAX_COMMANDS_PER_SEGMENT", 1),
            self.assertRaisesRegex(ValueError, r"exceeds 1 commands"),
        ):
            segment_redact_findings("a.sh", 1, f"{cmd_one} {cmd_two}")
        with (
            mock.patch(f"{__name__}.MAX_LIST_ELEMENTS", 2),
            self.assertRaisesRegex(ValueError, r"exceeds 2 elements"),
        ):
            argv_redact_findings("a.py", 'X = [a, "dir", "--redact"]\n')
        with mock.patch(f"{__name__}.MAX_AST_NODES", 3), self.assertRaisesRegex(ValueError, r"exceeds 3 nodes"):
            argv_redact_findings("a.py", "X = 1\nY = 2\n")
        two_entries = [("100644", 0, "a.sh"), ("100644", 0, "b.sh")]
        with (
            mock.patch(f"{__name__}.MAX_TRACKED_FILES", 1),
            mock.patch.object(tree, "tracked_entries", return_value=two_entries),
            self.assertRaisesRegex(ValueError, r"exceeds 1 entries"),
        ):
            tracked_scan_paths(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            with self.assertRaisesRegex(ValueError, r"dir: not a regular file"):
                read_regular_utf8(base, "dir")
            bad_utf8 = base / "bad.sh"
            bad_utf8.write_bytes(b"\xff")
            with self.assertRaisesRegex(ValueError, r"bad\.sh: invalid UTF-8"):
                read_regular_utf8(bad_utf8, "bad.sh")
            big = base / "big.sh"
            big.write_bytes(b"abcd")
            with mock.patch(f"{__name__}.MAX_FILE_BYTES", 4):
                self.assertEqual(read_regular_utf8(big, "big.sh"), "abcd")
            big.write_bytes(b"abcde")
            with mock.patch(f"{__name__}.MAX_FILE_BYTES", 4), self.assertRaisesRegex(ValueError, r"exceeds 4 bytes"):
                read_regular_utf8(big, "big.sh")


if __name__ == "__main__":
    unittest.main()
