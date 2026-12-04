# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay checkout inputs that can narrow the required gitleaks history scan."""

import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock

import test_secret_scope as secret_scope
import tool_loader

MODULE_PATH = "tools/secret_scan/scan_history.py"
scan_history = secret_scope.scan_history
OLD_LOG_OPTS = "--log-opts=--full-history --all --diff-filter=uxdb --text -m"
ROUND_ONE_LOG_OPTS = "--log-opts=--full-history --all --diff-filter=tuxdb --text"
TIMEOUT_S = secret_scope.GITLEAKS_TIMEOUT_S
FINDING = dict.fromkeys((
    "RuleID", "Description", "StartLine", "EndLine", "StartColumn", "EndColumn", "Match", "Secret",
    "File", "SymlinkFile", "Commit", "Entropy", "Author", "Email", "Date", "Message", "Tags", "Fingerprint",
)) | {"RuleID": "fixture", "File": "notes.txt", "Commit": "1" * 40}
SCANNER_FORMAT_FIELDS = {
    ("is_literal_path", "re.escape(literal)"): "Escaped candidate used only in an internal regex comparison.",
    ("policy_field", "path"): "Fixed policy field locator supplied by the caller.",
    ("string_list_faults", "index"): "Zero-based allowlists entry index.",
    ("string_list_faults", "key"): "Fixed policy field name supplied by the caller.",
    ("string_list_faults", "requirement"): "Fixed policy constraint text supplied by the caller.",
    ("string_list_faults", "type(values).__name__"): "TOML value type name.",
    ("string_list_faults", "where"): "Policy location composed of the entry index and a fixed field name.",
    ("string_list_faults", "extra"): "Policy location with a fixed extra-entry index.",
    ("string_list_faults", "len(values)"): "Count of values in a policy field.",
    ("description_faults", "index"): "Zero-based allowlists entry index.",
    ("description_faults", "where"): "Policy location from the entry index and the fixed description field name.",
    ("description_faults", "INTERVALS[category]"): "Fixed day count for the validated MEL category.",
    ("description_faults", "category"): "MEL category constrained to A through D.",
    ("description_faults", "entered"): "Parsed policy entry date.",
    ("description_faults", "expected"): "Calculated MEL expiry date.",
    ("description_faults", "expires"): "Parsed policy expiry date.",
    ("description_faults", "today"): "Current calendar date.",
    ("unexpected_key_faults", "constraint"): "Fixed constraint text supplied by the caller.",
    ("unexpected_key_faults", "position"): "One-based position of a key in the size-checked parsed table.",
    ("unexpected_key_faults", "where"): "Policy location supplied by the caller from fixed field names and indexes.",
    ("item_faults", "index"): "Zero-based allowlists entry index.",
    ("item_faults", "type(item).__name__"): "TOML table entry type name.",
    ("item_faults", "MAX_POLICY_KEYS"): "Fixed policy table key limit.",
    ("item_faults", "len(item)"): "Policy table key count.",
    ("item_faults", "allowed_keys"): "Joined constant policy key names.",
    ("item_faults", "where"): "Policy location from the entry index and the fixed condition field name.",
    ("top_level_faults", "MAX_POLICY_KEYS"): "Fixed policy table key limit.",
    ("top_level_faults", "len(config)"): "Top-level policy key count.",
    ("top_level_faults", "where"): "Fixed top-level locator with an optional fixed list index.",
    ("top_level_faults", "policy_field('title', config['title'])"):
        "Fixed title locator with an optional fixed list index.",
    ("top_level_faults", "len(extend)"): "Count of keys in the extend table.",
    ("allowlist_faults", "MAX_ALLOWLISTS"): "Fixed policy exception count limit.",
    ("allowlist_faults", "len(allowlists)"): "Count of policy exceptions.",
    ("git_exit_fault", "label"): "Fixed Git read label supplied by the caller.",
    ("git_exit_fault", "status"): "Git child exit status.",
    ("refuse_gitleaksignore", "ignore_path"): "Tracked or root .gitleaksignore path shown through repr as a locator.",
    ("attribute_faults", "MAX_ATTRIBUTE_LINES"): "Fixed attribute line limit.",
    ("attribute_faults", "number"): "One-based attribute line number.",
    ("attribute_faults", "documented_name"): "Attribute name drawn from the fixed Git manual allow-list.",
    ("attribute_faults", "fault"): "Attribute diagnostic from fixed text and a documented attribute name.",
    ("attribute_faults", "position"): "One-based attribute token position on a line.",
    ("history_attribute_entries", "MAX_ATTRIBUTE_FIELDS"): "Fixed raw history field count limit.",
    ("read_git_history", "MAX_HISTORY_OUTPUT_BYTES"): "Fixed byte limit for a history walk.",
    ("read_git_history", "label"): "Fixed Git read label supplied by the caller.",
    ("bounded_git_history", "label"): "Fixed Git read label supplied by the caller.",
    ("bounded_git_history", "SCAN_TIMEOUT_S"): "Fixed Git read deadline in seconds.",
    ("read_attribute_faults", "MAX_ATTRIBUTE_BYTES"): "Fixed attribute blob byte limit.",
    ("refuse_history_attributes", "mode"): "Six octal digits validated by the Git raw record parser.",
    ("refuse_history_attributes", "MAX_ATTRIBUTE_BLOBS"): "Fixed distinct attribute blob limit.",
    ("refuse_history_attributes", "commit"): "Full commit ID validated by the Git raw record parser.",
    ("refuse_history_attributes", "path"): "Historic attribute path shown through repr as a locator.",
    ("refuse_history_attributes", "type(error).__name__"): "Exception class name.",
    ("refuse_history_attributes", "fault"): "Attribute diagnostic from fixed text and a documented attribute name.",
    ("require_commit_refs", "MAX_HISTORY_REFS"): "Fixed ref and tip count limit.",
    ("require_commit_refs", "position"): "One-based position of a ref in the list with HEAD first.",
    ("history_tips", "MAX_HISTORY_REFS + 1"): "Internal Git max-count option with one overflow record.",
    ("history_tips", "MAX_HISTORY_REFS"): "Fixed ref and tip count limit.",
    ("require_unchanged_history_tips", "added"): "Count of added distinct tips.",
    ("require_unchanged_history_tips", "removed"): "Count of removed distinct tips.",
    ("require_commit_headers", "MAX_HEADER_LINE_BYTES"): "Fixed commit header line byte limit.",
    ("require_commit_headers", "commit[1].decode('ascii')"): "Full commit ID validated by the header marker regex.",
    ("require_commit_headers", "fault"): "Fixed diagnostic text, with the fixed header line limit.",
    ("require_commit_headers", "location"): "Fixed header locator containing a validated commit ID, or empty.",
    ("require_patch_paths", "position"): "One-based position of the patch path; the path text is not printed.",
    ("read_policy", "MAX_POLICY_BYTES"): "Fixed policy byte limit.",
    ("copied_policy_faults", "match[1]"): "Decimal TOML parser line number.",
    ("copied_policy_faults", "match[2]"): "Decimal TOML parser column number.",
    ("copied_policy_faults", "position"): "Numeric TOML parser line and column, or the fixed text position unknown.",
    ("relay_gitleaks_summaries", "withheld"): "Count of withheld Gitleaks log lines.",
    ("refuse_findings_report", "index"): "Zero-based finding entry index.",
    ("gitleaks_report_exit", "result.returncode"): "Gitleaks exit status.",
    ("run_gitleaks", "message"): "Joined scanner-built policy faults with raw line breaks removed.",
    ("main", "type(error).__name__"): "Exception class name.",
}


MODULE_SCOPE = "<module>"


def literal_format_fields(tree: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """Yield (innermost enclosing function name, argument) for each literal interpolation.

    The interpolations are those of f-strings, %-formats and .format calls. Code outside every function reports
    the fixed scope name MODULE_SCOPE.
    """
    stack = [(tree, MODULE_SCOPE)]
    # Each node of the parsed scanner module has one parent, so the walk pops each node once.
    while stack:
        node, scope = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = node.name
        # A node has a bounded number of children, so this pushes each node's children once.
        stack.extend((child, scope) for child in ast.iter_child_nodes(node))
        # There are at most as many fields as the node's f-string values, operands or call arguments.
        yield from ((scope, field) for field in node_format_fields(node))


def node_format_fields(node: ast.AST) -> Iterator[ast.expr]:
    """Yield the interpolation arguments of one literal f-string, %-format or .format call node."""
    if isinstance(node, ast.JoinedStr):
        # There are at most len(node.values) interpolation fields.
        yield from (part.value for part in node.values if isinstance(part, ast.FormattedValue))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and is_string_literal(node.left):
        # A percent format has one operand or len(node.right.elts) positional arguments.
        yield from node.right.elts if isinstance(node.right, ast.Tuple) else (node.right,)
    elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
          and node.func.attr == "format" and is_string_literal(node.func.value)):
        # There are at most len(node.args) positional interpolation fields.
        yield from node.args
        # There are at most len(node.keywords) keyword interpolation fields.
        yield from (keyword.value for keyword in node.keywords)


def is_string_literal(node: ast.AST) -> bool:
    """Recognise string and bytes literals that can serve as %-format operands."""
    return isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))


def leak_count_pattern(count: int) -> str:
    """Return a regex that matches the gitleaks leak count line for exactly the given count."""
    return rf"(?m)(?:\b|\x1b\[1m)leaks found: {count}(?:\x1b\[0m)?$"


class ScanHistoryTests(unittest.TestCase):
    def test_scanner_literal_interpolations_are_allowlisted(self) -> None:
        """Bind each allow-list key to one (function name, expression text) pair of the scanner module.

        An interpolation passes only when its innermost enclosing function has an entry for its exact expression
        text, so an expression allowed in one function stays refused in every other function and at module level
        (scope MODULE_SCOPE). A failure names the function, line and expression. The test also fails for each
        listed key that no longer occurs, so a stale entry cannot hide drift. One key binds one function name to one
        exact expression text. It does not bind the line, the number of occurrences in that function, or the value
        the expression holds at run time, which only the reason text describes.
        """
        source = (secret_scope.ROOT / MODULE_PATH).read_text(encoding="utf-8")
        seen = set()
        # The loop checks each literal interpolation argument in the parsed scanner module.
        for function, field in literal_format_fields(ast.parse(source)):
            expression = ast.unparse(field)
            seen.add((function, expression))
            with self.subTest(function=function, line=field.lineno, expression=expression):
                self.assertIn((function, expression), SCANNER_FORMAT_FIELDS)
        # The loop visits at most len(SCANNER_FORMAT_FIELDS) listed keys.
        for function, expression in sorted(set(SCANNER_FORMAT_FIELDS) - seen):
            with self.subTest(stale_function=function, stale_expression=expression):
                self.fail(f"stale allow-list entry: {expression!r} no longer occurs in {function}")

    def test_leak_count_pattern_matches_coloured_and_plain_exact_counts(self) -> None:
        """The leak count pattern matches coloured and plain lines and rejects other counts."""
        self.assertRegex("\x1b[33mWRN\x1b[0m \x1b[1mleaks found: 2\x1b[0m\n", leak_count_pattern(2))
        one_leak = leak_count_pattern(1)
        self.assertRegex("WRN leaks found: 1\n", one_leak)
        self.assertNotRegex("WRN leaks found: 12\n", one_leak)
        self.assertNotRegex("WRN leaks found: 2\n", one_leak)

    def test_find_first_exact_ignore_basename(self) -> None:
        """The ignore file lookup returns the first path whose basename is exactly .gitleaksignore."""
        self.assertEqual(scan_history.first_gitleaksignore([".gitleaksignore"]), ".gitleaksignore")
        paths = [".gitleaksignore.bak", "a/b/.gitleaksignore", ".gitleaksignore"]
        self.assertEqual(scan_history.first_gitleaksignore(paths), "a/b/.gitleaksignore")

    def test_ignore_name_lookalikes_are_allowed(self) -> None:
        """Names that only resemble .gitleaksignore, and an empty path list, are not refused."""
        paths = [".gitleaksignore.bak", "x.gitleaksignore", "gitleaksignore"]
        self.assertIsNone(scan_history.first_gitleaksignore(paths))
        self.assertIsNone(scan_history.first_gitleaksignore([]))

    def test_arguments_keep_text_and_all_refs_and_ignore_inline_allows(self) -> None:
        """Pin the Git patch options, redacted JSON and ignored inline suppressions."""
        args = scan_history.gitleaks_args("gitleaks", ".gitleaks.toml", "report.json")
        self.assertEqual(args, [
            "gitleaks", "git", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner",
            "--ignore-gitleaks-allow", "--report-format", "json", "--report-path", "report.json",
            "--log-opts=--full-history --all --diff-filter=uxdb --no-renames --no-textconv --no-ext-diff "
            "--root --diff-merges=separate --no-color --no-show-signature "
            "--text --default-prefix --pretty=medium --no-abbrev-commit --date=unix",
            ".",
        ])

    def test_allowed_attributes(self) -> None:
        """Allowed attributes, including line-ending normalisation, produce no faults."""
        attributes = (
            ".devcontainer/Dockerfile.praetor text eol=lf\n"
            "*.png binary\n*.py -diff\ndocs/** linguist-documentation\n"
            "\n# Comment\n * -text -binary diff -merge export-ignore\r\n"
            "* text=auto eol=crlf !linguist-generated linguist-language=Python\n"
        )
        self.assertEqual(scan_history.attribute_faults(attributes), [])

    def test_refused_attributes(self) -> None:
        """Each attribute that can change or hide scanned content produces exactly one fault naming it."""
        cases = {
            "*.txt working-tree-encoding=UTF-16LE": "working-tree-encoding",
            "* filter=lfs": "filter",
            "* ident": "ident",
            "* diff=x": "diff",
            "* text=x": "text",
            "* eol=cr": "eol",
            "* !text": "text",
            "* -eol=lf": "eol",
            "[attr]m filter=x": "[attr]",
            '"a b" text': "quoted pattern",
            '\ufeff"a" text': "quoted pattern",
            "\u00a0# filter=lfs": "filter",
        }
        # The loop visits one case per dictionary entry.
        for attributes, expected in cases.items():
            with self.subTest(attributes=attributes):
                faults = scan_history.attribute_faults(attributes)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(expected, faults[0])

    def test_attribute_fault_omits_unlisted_name_and_value(self) -> None:
        """Report line and token positions and disclose only a documented attribute name."""
        attributes = "# comment\n*.txt text REVIEW_SENTINEL !diff=PRIVATE_VALUE\n"
        self.assertEqual(scan_history.attribute_faults(attributes), [
            "line 2, token 2: forbidden unlisted attribute",
            "line 2, token 3: forbidden attribute 'diff'",
        ])

    def test_attribute_blob_fault_omits_exception_text(self) -> None:
        """A blob read exception contributes its class, with the commit and attribute path as locators."""
        commit = "1" * 40
        entry = scan_history.AttributeEntry(commit, "sub/.gitattributes", "100644", "2" * 40)
        output = io.StringIO()
        with (
            mock.patch.object(scan_history, "history_attribute_entries", return_value=[entry]),
            mock.patch.object(scan_history, "read_attribute_faults", side_effect=OSError("PRIVATE_EXCEPTION")),
            contextlib.redirect_stdout(output),
        ):
            self.assertTrue(scan_history.refuse_history_attributes(Path.cwd(), {}))
        self.assertEqual(output.getvalue(), f"::error::{commit} 'sub/.gitattributes': cannot read attribute blob: "
                                            "OSError\n")

    def test_attribute_line_limit_is_inclusive(self) -> None:
        """An attribute file at the line limit is accepted and one line more is refused."""
        limit = scan_history.MAX_ATTRIBUTE_LINES
        at_limit = "* text\n" * limit
        self.assertEqual(scan_history.attribute_faults(at_limit), [])
        self.assertEqual(scan_history.attribute_faults(at_limit + "\n"), [f"attribute file exceeds {limit} lines"])

    def test_attribute_history_field_limit_and_terminator(self) -> None:
        """Raw attribute history accepts exactly the field limit and rejects excess or unterminated fields."""
        commit, oid = b"1" * 40, b"2" * 40
        record = commit + b"\0\n:000000 100644 " + b"0" * 40 + b" " + oid + b" A\0.gitattributes\0"
        expected = scan_history.AttributeEntry(commit.decode(), ".gitattributes", "100644", oid.decode())
        with (
            mock.patch.object(scan_history, "MAX_ATTRIBUTE_FIELDS", 3),
            mock.patch.object(scan_history, "bounded_git_history", return_value=record) as read,
        ):
            self.assertEqual(scan_history.history_attribute_entries(Path.cwd(), {}), [expected])
            # The loop checks two invalid records immediately beyond the accepted boundary.
            for bad_record in (record + commit + b"\0", record[:-1]):
                with self.subTest(record=bad_record):
                    read.return_value = bad_record
                    with self.assertRaisesRegex(ValueError, "unterminated or exceeds 3 NUL-separated fields"):
                        scan_history.history_attribute_entries(Path.cwd(), {})

    def test_attribute_history_byte_limit_is_inclusive(self) -> None:
        """The streaming reader accepts four bytes and refuses five before returning the buffered output."""
        env = secret_scope.isolated_git_env()
        args = [sys.executable, "-I", "-B", "-c", "import sys; sys.stdout.buffer.write(b'x' * int(sys.argv[1]))"]
        with mock.patch.object(scan_history, "MAX_HISTORY_OUTPUT_BYTES", 4):
            self.assertEqual(scan_history.bounded_git_history([*args, "4"], Path.cwd(), env, "attribute history"),
                             b"xxxx")
            with self.assertRaisesRegex(ValueError, "attribute history exceeds 4 bytes"):
                scan_history.bounded_git_history([*args, "5"], Path.cwd(), env, "attribute history")

    def test_attribute_history_deadline_kills_and_reaps_child(self) -> None:
        """The deadline kills and reaps a stalled child with either an open or a closed stdout."""
        env = secret_scope.isolated_git_env()
        # The loop checks a stall during each of the two stages covered by the deadline.
        for prefix in ("", "import os; os.close(1); "):
            with self.subTest(closes_stdout=bool(prefix)):
                args = [sys.executable, "-I", "-B", "-c", prefix + "import time; time.sleep(10)"]
                spawn = subprocess.Popen
                children = []

                def start(*args, **kwargs) -> subprocess.Popen:
                    """Start the real child and register cleanup in case an assertion fails."""
                    child = spawn(*args, **kwargs)
                    children.append(child)
                    self.addCleanup(child.wait, timeout=TIMEOUT_S)
                    self.addCleanup(child.kill)
                    return child

                with (
                    mock.patch.object(scan_history, "SCAN_TIMEOUT_S", 0.25),
                    mock.patch.object(scan_history.subprocess, "Popen", side_effect=start),
                    self.assertRaisesRegex(ValueError, "attribute history exceeded the 0.25-second deadline"),
                ):
                    scan_history.bounded_git_history(args, Path.cwd(), env, "attribute history")
                self.assertEqual(len(children), 1)
                child = children[0]
                self.assertIsNotNone(child.returncode)
                self.assertNotEqual(child.returncode, 0)

    def test_bounded_git_history_reports_read_label_and_exit_status(self) -> None:
        """A child exit is reported by read label and status without its arguments."""
        env = secret_scope.isolated_git_env()
        args = [sys.executable, "-I", "-B", "-c", "raise SystemExit(7)", "PRIVATE_ARGUMENT"]
        with self.assertRaisesRegex(ValueError, r"^Git attribute history exited with code 7\.$"):
            scan_history.bounded_git_history(args, Path.cwd(), env, "attribute history")

    def gitleaks_result(
        self, result: subprocess.CompletedProcess[bytes], raw_report: bytes = b"[]\n",
    ) -> tuple[int, bytes, bytes]:
        """Validate a canned Gitleaks report and capture both streams."""
        with (
            tempfile.TemporaryDirectory() as temporary,
            io.TextIOWrapper(io.BytesIO(), newline="\n", write_through=True) as output,
            io.TextIOWrapper(io.BytesIO(), newline="\n", write_through=True) as errors,
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            report = Path(temporary) / "report.json"
            report.write_bytes(raw_report)
            rc = scan_history.gitleaks_report_exit(result, report)
            return rc, output.buffer.getvalue(), errors.buffer.getvalue()

    def test_gitleaks_error_logs_refuse_success_exit(self) -> None:
        """An error-level line in any colour shape on either raw stream fails the scan and is also withheld.

        The refusal removes every SGR sequence, including one whose parameters carry a semicolon, then matches an
        optional clock and ERR, FTL or PNC at the start of any line. The level must be followed by a space, a tab, a
        carriage return or the end of the line. So a missing clock, a one-sided colour, every colour mix, a tab or a
        carriage return after the level and a semicolon SGR are refused. The two tests after this one pin the shapes
        that are withheld without a refusal and the error line that follows a relayed summary line.
        """
        diagnostic = b"::error::Gitleaks logged an error while scanning history.\n"
        withheld = b"Gitleaks output lines withheld: 1.\n"
        message = b"[git] fatal: unable to read blob"
        bold = b"\x1b[1m" + message + b"\x1b[0m"
        rows = [
            (b"ERR", b"3:01PM ERR " + message),
            (b"ERR", b"ERR " + message),
            (b"ERR", b"3:01PM ERR"),
            (b"ERR", b"3:01PM ERR " + message + b"\r"),
            (b"ERR", b"\x1b[90m3:01PM\x1b[0m \x1b[31mERR\x1b[0m " + bold),
            (b"ERR", b"\x1b[90m3:01PM ERR " + message),
            (b"ERR", b"3:01PM\x1b[0m ERR " + message),
            (b"ERR", b"\x1b[90m3:01PM\x1b[0m ERR " + message),
            (b"ERR", b"3:01PM \x1b[31mERR\x1b[0m " + message),
            (b"ERR", b"\x1b[31mERR\x1b[0m " + bold),
            (b"ERR", b"3:01PM ERR\t" + message),
            (b"ERR", b"3:01PM ERR\r"),
            (b"ERR", b"3:01PM ERR\r" + message),
            (b"ERR", b"\x1b[1;31mERR\x1b[0m " + message),
            (b"ERR", b"3:01PM \x1b[1;31mERR\x1b[0m " + message),
            (b"ERR", b"\x1b[90m3:01PM\x1b[0m \x1b[1;31mERR\x1b[0m " + bold),
        ]
        # The loop adds two rows (plain and coloured) for each of the two other error levels.
        for level in (b"FTL", b"PNC"):
            rows.append((level, b"3:01PM " + level + b" " + message))
            rows.append((level, b"\x1b[90m3:01PM\x1b[0m \x1b[31m" + level + b"\x1b[0m " + bold))
        report = b"3:01PM INF no leaks found\r\n"
        # The loop checks each row on both streams.
        for level, row in rows:
            line = row + b"\n"
            with self.subTest(level=level, line=line):
                result = subprocess.CompletedProcess(["gitleaks"], 0, line, report)
                self.assertEqual(self.gitleaks_result(result), (1, withheld + diagnostic, report))
                result = subprocess.CompletedProcess(["gitleaks"], 0, report, line)
                self.assertEqual(self.gitleaks_result(result), (1, report + withheld + diagnostic, b""))

    def test_gitleaks_warning_and_letter_lines_withheld_not_refused(self) -> None:
        """A WRN line naming ERR and a level token followed by a letter are withheld, counted and not refused.

        ERRx, ERRORS, FTLx and PNCx at the line start, plain or coloured, with or without the clock, fail the
        level lookahead (a space, tab, carriage return or the end of the line), so the scan keeps the exit status 0.
        """
        withheld = b"Gitleaks output lines withheld: 1.\n"
        report = b"3:01PM INF no leaks found\r\n"
        letters = (
            b"3:01PM ERRx appears\n",
            b"\x1b[90m3:01PM\x1b[0m \x1b[31mERRx\x1b[0m \x1b[1mappears\x1b[0m\n",
            b"ERRORS appear\n",
            b"\x1b[31mERRORS\x1b[0m \x1b[1mappear\x1b[0m\n",
            b"3:01PM FTLx appears\n",
            b"\x1b[31mPNCx\x1b[0m \x1b[1mappears\x1b[0m\n",
        )
        warnings = (
            b"3:01PM WRN ERR appears in a message\n",
            b"\x1b[90m3:01PM\x1b[0m \x1b[33mWRN\x1b[0m \x1b[1mERR appears in a message\x1b[0m\n",
            *letters,
        )
        # The loop checks each warning and letter row on both streams, withheld and not refused.
        for warning in warnings:
            with self.subTest(warning=warning):
                result = subprocess.CompletedProcess(["gitleaks"], 0, report, warning)
                self.assertEqual(self.gitleaks_result(result), (0, report + withheld, b""))
                result = subprocess.CompletedProcess(["gitleaks"], 0, warning, report)
                self.assertEqual(self.gitleaks_result(result), (0, withheld, report))

    def test_gitleaks_error_after_relayed_summary_refuses_success_exit(self) -> None:
        """An error line after a relayed summary line, with LF or CRLF endings, is refused on either stream.

        The refusal matches the start of every line, not only the start of the stream. The summary line is still
        relayed on its own stream, the error line is withheld and counted, and the diagnostic follows the count.
        """
        diagnostic = b"::error::Gitleaks logged an error while scanning history.\n"
        withheld = b"Gitleaks output lines withheld: 1.\n"
        error = b"3:01PM ERR [git] fatal: unable to read blob\n"
        # The loop checks the two line endings of the summary line.
        for ending in (b"\n", b"\r\n"):
            summary = b"3:01PM INF no leaks found" + ending
            with self.subTest(ending=ending):
                result = subprocess.CompletedProcess(["gitleaks"], 0, summary + error, b"")
                self.assertEqual(self.gitleaks_result(result), (1, summary + withheld + diagnostic, b""))
                result = subprocess.CompletedProcess(["gitleaks"], 0, b"", summary + error)
                self.assertEqual(self.gitleaks_result(result), (1, withheld + diagnostic, summary))

    def test_gitleaks_summaries_relay_only_exact_forms(self) -> None:
        """Both streams relay pinned summaries and contribute all other lines to one withheld count."""
        sentinel = b"PRIVATE_SENTINEL"
        forms = (
            (b"INF", b"32", b"2 commits scanned."),
            (b"INF", b"32", b"scanned ~2064 bytes (2.06 KB) in 86.5ms"),
            (b"INF", b"32", b"no leaks found"),
            (b"WRN", b"33", b"leaks found: 1"),
        )
        # The loop checks each of the four summaries in both emitter colour modes.
        for level, colour, message in forms:
            plain = level + b" " + message
            coloured = b"\x1b[" + colour + b"m" + level + b"\x1b[0m \x1b[1m" + message + b"\x1b[0m"
            accepted = b"\n".join((
                b"3:01PM " + plain, b"\x1b[90m3:01PM\x1b[0m " + coloured, b"",
            ))
            with self.subTest(message=message):
                result = subprocess.CompletedProcess(
                    ["gitleaks"], 0, accepted + sentinel + b" " + plain + b"\n",
                    accepted + plain + b" " + sentinel + b"\n",
                )
                self.assertEqual(
                    self.gitleaks_result(result), (0, accepted + b"Gitleaks output lines withheld: 2.\n", accepted),
                )
        rejected = (
            b"3:01PM WRN config/config.go:487 " + sentinel,
            b"3:01PM WRN Auto packing the repository in background for optimum performance. " + sentinel,
            b"3:01PM WRN partial scan completed in 5ms",
            b"3:01PM INF scanned ~16 bytes (" + sentinel + b" bytes) in 5ms",
            b"3:01PM INF scanned ~16 bytes (16 bytes) in 5" + sentinel + b"ms",
            b"3:01PM INF scanned ~16 bytes (16.00 bytes) in 5ms",
            b"3:01PM INF scanned ~16 bytes (16 bytes) in 5.000ms",
            b"3:01PM INF leaks found: 1",
            b"3:01PM WRN no leaks found",
            b"3:01PM WRN 1 commits scanned.",
        )
        result = subprocess.CompletedProcess(
            ["gitleaks"], 0, b"\n".join((*rejected[:3], b"")), b"\n".join((*rejected[3:], b"")),
        )
        _, stdout, stderr = outcome = self.gitleaks_result(result)
        self.assertNotIn(sentinel, stdout)
        self.assertNotIn(sentinel, stderr)
        self.assertEqual(outcome, (0, b"Gitleaks output lines withheld: 10.\n", b""))

    def test_gitleaks_summaries_withhold_missing_and_mixed_colours(self) -> None:
        """Withhold clockless, partly coloured and mixed records, plain or bold, and relay both emitter forms."""
        plain = b"INF no leaks found\n"
        coloured = b"\x1b[32mINF\x1b[0m \x1b[1mno leaks found\x1b[0m\n"
        accepted = b"3:01PM " + plain + b"\x1b[90m3:01PM\x1b[0m " + coloured
        withheld = (
            plain + coloured
            + b"\x1b[90m3:01PM " + plain
            + b"3:01PM\x1b[0m " + plain
            + b"\x1b[90m3:01PM " + coloured
            + b"\x1b[90m3:01PM\x1b[0m " + plain
            + b"3:01PM " + coloured
            + b"3:01PM INF \x1b[1mno leaks found\x1b[0m\n"
            + b"\x1b[90m3:01PM\x1b[0m \x1b[32mINF\x1b[0m no leaks found\n"
            + b"\x1b[90m3:01PM\x1b[0m INF \x1b[1mno leaks found\x1b[0m\n"
            + b"\x1b[90m3:01PM\x1b[0m WRN \x1b[1mleaks found: 1\x1b[0m\n"
            + b"3:01PM \x1b[33mWRN\x1b[0m \x1b[1mleaks found: 1\x1b[0m\n"
        )
        result = subprocess.CompletedProcess(["gitleaks"], 0, accepted, withheld)
        self.assertEqual(self.gitleaks_result(result), (0, accepted + b"Gitleaks output lines withheld: 12.\n", b""))

    def test_gitleaks_summaries_withhold_invalid_clocks_and_counts(self) -> None:
        """Reject each invalid Kitchen clock and each noncanonical or overlong count."""
        lines = (
            b"99:99AM INF no leaks found",
            b"13:00PM INF no leaks found",
            b"0:30AM INF no leaks found",
            b"03:04PM INF no leaks found",
            b"3:01PM INF 0002 commits scanned.",
            b"3:01PM WRN leaks found: 01",
            b"3:01PM INF scanned ~01 bytes (1 bytes) in 1ms",
            b"3:01PM INF 10000000000000000000 commits scanned.",
        )
        # Each of the eight rows must add one withheld line.
        for line in lines:
            with self.subTest(line=line):
                result = subprocess.CompletedProcess(["gitleaks"], 0, b"", line + b"\n")
                self.assertEqual(self.gitleaks_result(result), (0, b"Gitleaks output lines withheld: 1.\n", b""))

    def test_gitleaks_summaries_relay_clock_and_count_boundaries(self) -> None:
        """Relay valid clock endpoints and zero, unit and 19-digit counts."""
        lines = (
            b"12:59AM INF 0 commits scanned.\n"
            b"1:00PM WRN leaks found: 1\n"
            b"1:00PM INF scanned ~9223372036854775807 bytes (9223372036 GB) in 1ms\n"
        )
        result = subprocess.CompletedProcess(["gitleaks"], 0, b"", lines)
        self.assertEqual(self.gitleaks_result(result), (0, b"", lines))

    def test_gitleaks_report_refuses_malformed_findings_without_entry_text(self) -> None:
        """Exit 1 requires exactly one final LF and a pinned finding object at every index."""
        valid = json.dumps([FINDING]).encode("ascii")
        entry_fault = b"::error::Gitleaks report has an invalid finding at index 0.\n"
        newline_fault = b"::error::Gitleaks findings report must end with exactly one newline.\n"
        without_commit = dict(FINDING)
        del without_commit["Commit"]
        cases = (
            ("null entry", b"[null]\n", entry_fault),
            ("integer entry", b"[1]\n", entry_fault),
            ("missing newline", valid, newline_fault),
            ("extra key", json.dumps([FINDING | {"PRIVATE_KEY": "PRIVATE_VALUE"}]).encode("ascii") + b"\n",
             entry_fault),
            ("missing commit", json.dumps([without_commit]).encode("ascii") + b"\n", entry_fault),
            ("short commit", json.dumps([FINDING | {"Commit": "1" * 39}]).encode("ascii") + b"\n", entry_fault),
            ("extra newline", valid + b"\n\n", newline_fault),
            ("empty rule", json.dumps([FINDING | {"RuleID": ""}]).encode("ascii") + b"\n", entry_fault),
            ("non-string file", json.dumps([FINDING | {"File": 1}]).encode("ascii") + b"\n", entry_fault),
            ("second entry", valid[:-1] + b",null]\n",
             b"::error::Gitleaks report has an invalid finding at index 1.\n"),
        )
        result = subprocess.CompletedProcess(["gitleaks"], 1, b"", b"")
        # The loop checks the ten malformed report cases independently.
        for case, report, diagnostic in cases:
            with self.subTest(case=case):
                self.assertEqual(self.gitleaks_result(result, report), (1, diagnostic, b""))
        self.assertEqual(self.gitleaks_result(result, valid + b"\n"), (1, b"", b""))
        with_optional_keys = FINDING | {"Link": "fixture", "Fragment": {}, "Commit": "1" * 64}
        report = json.dumps([with_optional_keys]).encode("ascii") + b"\n"
        self.assertEqual(self.gitleaks_result(result, report), (1, b"", b""))

    def test_commit_header_accepts_known_fields_and_signed_date_limits(self) -> None:
        """Accept each supported field, both signed date limits, and free text after the blank line."""
        commit = b"1" * 40
        headers = (
            b"commit " + commit + b" (from " + b"2" * 40 + b")\n"
            b"Merge: 2222222 3333333\n"
            b"Author: Fixture <author@example.invalid>\n"
            b"Commit: Fixture without an email\n"
            b"Date:   0\n"
            b"AuthorDate: -9223372036854775808\n"
            b"CommitDate: 9223372036854775807\n"
            b"\n"
            b"    Unknown: commit message text\n"
        )
        with mock.patch.object(scan_history, "bounded_git_history", return_value=headers):
            scan_history.require_commit_headers(Path.cwd(), {})

    def test_commit_header_refuses_fields_outside_allowlist(self) -> None:
        """Refuse unsupported fields with a fixed fault and a validated commit ID."""
        commit = b"1" * 40
        fields = (
            b"Author: Fixture <unclosed",
            b"Commit: Fixture > <unclosed",
            b"Date:   today",
            b"Date:   ",
            b"AuthorDate: 9223372036854775808",
            b"CommitDate: -9223372036854775809",
            b"Unknown: fixture",
        )
        # The loop checks the seven fields above independently.
        for field in fields:
            with self.subTest(field=field):
                headers = b"commit " + commit + b"\n" + field + b"\n\n"
                self.assert_commit_headers_rejected(
                    headers, f"Unsupported Git commit header field in commit {commit.decode('ascii')}.",
                )

    def assert_commit_headers_rejected(self, headers: bytes, diagnostic: str) -> None:
        """Check that the header walk raises exactly the expected fault for the staged bytes."""
        with mock.patch.object(scan_history, "bounded_git_history", return_value=headers):
            with self.assertRaises(ValueError) as error:
                scan_history.require_commit_headers(Path.cwd(), {})
        self.assertEqual(str(error.exception), diagnostic)

    def test_commit_header_refuses_oversized_lines_with_only_validated_ids(self) -> None:
        """Refuse a 16,385-byte line and omit a commit marker that is outside the ID pattern."""
        line = b"Author: " + b"a" * (16_385 - len(b"Author: "))
        cases = ((b"1" * 64, " in commit " + "1" * 64), (b"1" * 40 + b"sentinel", ""))
        # The loop checks one valid SHA-256 ID and one malformed marker.
        for commit, location in cases:
            with self.subTest(commit=commit):
                headers = b"commit " + commit + b"\n" + line + b"\n\n"
                self.assert_commit_headers_rejected(headers, f"Git commit header line exceeds 16384 bytes{location}.")

    def test_main_reports_unexpected_scan_exit(self) -> None:
        """The scan fails and reports an error when gitleaks exits with an unexpected code."""
        result = subprocess.CompletedProcess(["gitleaks"], 2, b"", b"")
        self.assertEqual(self.gitleaks_result(result), (1, b"::error::Gitleaks exited with code 2.\n", b""))

    def test_scan_config_copy_is_outside_checkout_and_removed(self) -> None:
        """An exact external policy copy and a fresh report path are removed after success, findings or timeout."""
        with tempfile.TemporaryDirectory() as temporary:
            cwd = Path(temporary).resolve() / "checkout"
            cwd.mkdir()
            contents = b'# \xc3\xa9\r\ntitle = "test config"\r\n[extend]\r\nuseDefault = true\r\n'
            (cwd / ".gitleaks.toml").write_bytes(contents)

            def scan(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
                """Verify the exact policy bytes and fresh report path before simulating a scan."""
                config = Path(args[args.index("--config") + 1])
                report = Path(args[args.index("--report-path") + 1])
                self.assertTrue(config.is_absolute(), config)
                self.assertFalse(config.resolve().is_relative_to(cwd), config)
                self.assertEqual(config.read_bytes(), contents)
                self.assertEqual(report.parent, config.parent)
                self.assertFalse(report.exists())
                if returncode is None:
                    raise subprocess.TimeoutExpired(args, TIMEOUT_S)
                report.write_bytes(json.dumps([FINDING] if returncode else []).encode("ascii") + b"\n")
                return subprocess.CompletedProcess(args, returncode, b"", b"")

            # The loop checks three subprocess outcomes with the default temp location inside the checkout.
            for returncode in (0, 1, None):
                with (
                    self.subTest(returncode=returncode),
                    mock.patch("tempfile.gettempdir", return_value=str(cwd)),
                    mock.patch.object(scan_history.subprocess, "run", side_effect=scan) as run,
                ):
                    if returncode is None:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            scan_history.run_gitleaks(cwd, {})
                    else:
                        self.assertEqual(scan_history.run_gitleaks(cwd, {}), returncode)
                    run.assert_called_once()
                    args = run.call_args.args[0]
                    config = Path(args[args.index("--config") + 1])
                    self.assertFalse(config.parent.exists(), config.parent)

    def test_policy_io_faults_omit_exception_messages(self) -> None:
        """The scanner reports whether the policy read or copy failed without the OS exception text."""
        sentinel = "PRIVATE_POLICY_IO_ERROR"
        with tempfile.TemporaryDirectory() as temporary:
            cwd = Path(temporary)
            (cwd / ".gitleaks.toml").write_bytes(b"[extend]\nuseDefault = true\n")
            cases = (
                (scan_history, "read_policy", r"^\.gitleaks\.toml policy could not be read$"),
                (Path, "write_bytes", r"^\.gitleaks\.toml policy copy could not be written$"),
            )
            # The loop checks the two policy I/O operations.
            for owner, method, diagnostic in cases:
                with (
                    self.subTest(method=method),
                    mock.patch.object(owner, method, side_effect=OSError(sentinel)),
                    self.assertRaisesRegex(ValueError, diagnostic),
                ):
                    scan_history.run_gitleaks(cwd, secret_scope.isolated_git_env())

    def test_main_isolates_git_and_gitleaks_children(self) -> None:
        """All children use the C locale without LANGUAGE and isolated Git settings.

        The isolated Git settings disable replacements and graphs.
        """
        tip = b"1" * 40
        attribute_record = tip + b"\0\n:000000 100644 " + b"0" * 40 + b" " + b"2" * 40 + b" A\0.gitattributes\0"
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        checkout = Path(temporary.name).resolve()
        (checkout / ".gitleaks.toml").write_bytes(b"[extend]\nuseDefault = true\n")
        graft_path = os.fsencode(checkout / "grafts") + b"\n"
        refs, types, snapshot = b"refs/heads/main\n", b"commit\ncommit\n", tip + b"\n"
        outputs = (os.fsencode(checkout) + b"\n", b"", b"false\n", graft_path, refs, types, snapshot,
                   b"7\n", b"* text\n", b"", b"", b"", b"false\n", graft_path, refs, types, snapshot)
        pending = iter(outputs)
        attribute_child = mock.Mock(stdout=io.BytesIO(attribute_record), wait=mock.Mock(return_value=0),
                                    poll=mock.Mock(return_value=0))
        header_child = mock.Mock(stdout=io.BytesIO(b"commit " + tip + b"\n"), wait=mock.Mock(return_value=0),
                                 poll=mock.Mock(return_value=0))
        path_child = mock.Mock(stdout=io.BytesIO(b".gitattributes\0"), wait=mock.Mock(return_value=0),
                               poll=mock.Mock(return_value=0))

        def finish(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            """Return the next mocked output and write a clean report for the Gitleaks invocation."""
            if args[0] == "gitleaks":
                Path(args[args.index("--report-path") + 1]).write_bytes(b"[]\n")
            return subprocess.CompletedProcess(args, 0, next(pending), b"")

        with (
            mock.patch.dict(os.environ, {"GIT_DIR": "fixture-git-dir", **secret_scope.GERMAN_LOCALE}),
            mock.patch.object(scan_history.Path, "cwd", return_value=checkout),
            mock.patch.object(scan_history.subprocess, "Popen",
                              side_effect=[attribute_child, header_child, path_child]) as started,
            mock.patch.object(scan_history.subprocess, "run", side_effect=finish) as run,
        ):
            self.assertEqual(scan_history.main(), 0)
        self.assertEqual(run.call_count, len(outputs))
        self.assertEqual(started.call_count, 3)
        # The loop checks len(outputs) completed children and three streamed walks.
        for call in [*run.call_args_list, *started.call_args_list]:
            env = call.kwargs["env"]
            # The comprehension examines at most len(env) entries.
            git_env = {key: value for key, value in env.items() if key.startswith("GIT_")}
            self.assertEqual(git_env, {
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_REPLACE_OBJECTS": "1",
                "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.commitGraph", "GIT_CONFIG_VALUE_0": "false",
            })
            self.assertEqual(env.get("LC_ALL"), "C", call.args[0])
            self.assertNotIn("LANGUAGE", env, call.args[0])
            if call.args[0][0] == "git":
                self.assertIn(call.kwargs.get("stderr"), (subprocess.PIPE, subprocess.DEVNULL), call.args[0])
        replay, scan = run.call_args_list[9:11]
        self.assertEqual(run.call_args_list[6], run.call_args_list[-1])
        self.assertEqual(replay.args[0][:4], ["git", "log", "-p", "-U0"])
        self.assertEqual(scan.args[0][-2], "--log-opts=" + " ".join(replay.args[0][4:]))
        self.assertIs(replay.kwargs["check"], True)
        self.assertEqual(started.call_args_list[1].args[0], ["git", "log", *replay.args[0][4:], "--no-patch"])
        self.assertEqual(started.call_args.args[0],
                         ["git", "log", *scan_history.HISTORY_OPTS, "--format=", "--name-only", "-z"])

    def test_patch_paths_require_nul_termination(self) -> None:
        """The path preflight refuses a path record with no final NUL separator."""
        with mock.patch.object(scan_history, "bounded_git_history", return_value=b"notes.txt"):
            with self.assertRaisesRegex(ValueError, "Git patch path history is not NUL-terminated"):
                scan_history.require_patch_paths(Path.cwd(), {})

    def test_history_tips_require_a_nonempty_newline_terminated_listing(self) -> None:
        """A successful Git process must emit at least one tip and terminate the last record."""
        tip = b"1" * 40
        result = subprocess.CompletedProcess(["git"], 0, tip + b"\n", b"")
        with mock.patch.object(scan_history.subprocess, "run", return_value=result):
            self.assertEqual(scan_history.history_tips(Path.cwd(), {}), (tip,))
            # The loop checks the empty listing and one unterminated record.
            for listing in (b"", tip):
                with self.subTest(listing=listing):
                    result.stdout = listing
                    with self.assertRaisesRegex(ValueError, "unexpected Git history tip record"):
                        scan_history.history_tips(Path.cwd(), {})

    def test_policy_refuses_inode_changed_between_stat_and_open(self) -> None:
        """A different regular file opened after lstat is refused before its contents are read."""
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / ".gitleaks.toml"
            other = path.with_suffix(".other.toml")
            path.touch()
            other.touch()

            def open_other(_path: str, flags: int) -> int:
                """Open the other regular file in place of the path inspected by lstat."""
                return os.open(other, flags)

            with mock.patch.object(scan_history, "open_policy_readonly", side_effect=open_other):
                with self.assertRaisesRegex(ValueError, "policy changed while opening"):
                    scan_history.read_policy(path)

    def test_main_stops_when_git_index_read_fails(self) -> None:
        """An index read failure stops the scan with only the read label and exit status."""
        output = io.StringIO()
        error = subprocess.CalledProcessError(128, ["git", "ls-files", "--cached", "-z"], stderr=b"PRIVATE_STDERR")
        top_level = subprocess.CompletedProcess([], 0, stdout=os.fsencode(Path.cwd()) + b"\n")
        with mock.patch.object(scan_history.subprocess, "run", side_effect=[top_level, error]) as run:
            with contextlib.redirect_stdout(output):
                self.assertNotEqual(scan_history.main(), 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0], error.cmd)
        self.assertEqual(output.getvalue(),
                         "::error::Secret history scan failed: Git index read exited with code 128.\n")

    def test_main_reports_unexpected_exception_class_only(self) -> None:
        """Unknown Git launch errors contribute their class and omit exception text."""
        output = io.StringIO()
        with (
            mock.patch.object(scan_history.subprocess, "run", side_effect=OSError("PRIVATE_EXCEPTION")),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(scan_history.main(), 1)
        self.assertEqual(output.getvalue(), "::error::Secret history scan failed: OSError\n")


class ScanHistoryReplayTests(unittest.TestCase):
    resolve_gitleaks = secret_scope.GitleaksReplayTests.resolve_gitleaks

    def setUp(self) -> None:
        """Create a temporary repository with the Gitleaks policy and Git isolated from inherited configuration."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.env = secret_scope.isolated_git_env()
        self.git("init", "--initial-branch=main", "--template=", "--object-format=sha1")
        shutil.copyfile(secret_scope.GITLEAKS_PATH, self.repo / ".gitleaks.toml")

    def invoke(
        self, args: list[str], *, check: bool = False, cwd: Path | None = None, timeout: int = TIMEOUT_S,
    ) -> subprocess.CompletedProcess[str]:
        """Run a command with the scrubbed fixture environment and the given timeout."""
        return subprocess.run(
            args, cwd=cwd or self.repo, env=self.env, timeout=timeout, capture_output=True, text=True, check=check,
        )

    def git(self, *args: str) -> str:
        """Run Git with a fixed identity and signing disabled, and return stdout on success."""
        return self.invoke([
            "git", "-c", "user.name=Secret Scan Tests", "-c", "user.email=secret-scan@example.invalid",
            "-c", "commit.gpgsign=false", *args,
        ], check=True).stdout

    def write(self, name: str, content: str) -> None:
        """Write the content to a file in the test repository and create missing parent directories."""
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")

    def commit(self, name: str, content: str) -> None:
        """Write the content to a file in the test repository and commit it."""
        self.write(name, content)
        self.commit_path(name)

    def commit_path(self, name: str) -> None:
        """Stage the given path in the test repository and commit it."""
        self.git("add", "--", name)
        self.git("commit", "-m", f"Add {name}")

    def commit_planted_value(self, name: str = "settings.txt", suffix: str = "", *, prefix: str = "") -> None:
        """Commit a file holding the planted token with the given prefix and suffix."""
        self.commit(name, f"{prefix}{self.planted_pat()}{suffix}\n")

    def planted_pat(self) -> str:
        """Assemble a synthetic GitHub-format token from split fixture values."""
        return "".join(("ghp_", *secret_scope.PLANTED_VALUE_CHUNKS, "4Ht8"))

    def old_scan(self, *options: str) -> subprocess.CompletedProcess[str]:
        """Run gitleaks over the repository history with the given extra options and return the result."""
        return self.invoke([
            self.resolve_gitleaks(), "git", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner",
            *options, ".",
        ])

    def fixed_scan(self, config: str = ".gitleaks.toml") -> subprocess.CompletedProcess[str]:
        """Run Gitleaks directly with the scanner's arguments and write report.json in the fixture."""
        return self.invoke(scan_history.gitleaks_args(self.resolve_gitleaks(), config, "report.json"))

    def run_script(self, cwd: Path | None = None, *, timeout: int = TIMEOUT_S) -> subprocess.CompletedProcess[str]:
        """Require Gitleaks and run the history scan script in the fixture with the given timeout."""
        self.resolve_gitleaks()
        return self.invoke([sys.executable, "-I", "-B", str(tool_loader.ROOT / MODULE_PATH)], cwd=cwd, timeout=timeout)

    def assert_exit(self, result: subprocess.CompletedProcess[str], expected: int) -> None:
        """Assert that the result has the expected exit code."""
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def assert_detected(self, result: subprocess.CompletedProcess[str], count: int = 1) -> None:
        """Assert that the result is exit code 1 and reports exactly the given number of leaks."""
        self.assert_exit(result, 1)
        self.assertRegex(result.stderr, leak_count_pattern(count))

    def assert_reported_finding(
        self, rule_id: str, path: str, commit: str | None = None, *,
        scan: Callable[[Path], None] | None = None, date: str | None = None,
    ) -> None:
        """Check one fresh JSON finding from direct Gitleaks or a supplied scanner.

        The finding must match the rule, path and any supplied commit or date.
        """
        report = self.repo / "report.json"
        report.unlink(missing_ok=True)
        if scan is None:
            self.assert_detected(self.fixed_scan())
        else:
            scan(report)
        findings = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(len(findings), 1)
        self.assertEqual((findings[0]["RuleID"], findings[0]["File"]), (rule_id, path))
        if commit is not None:
            self.assertEqual(findings[0]["Commit"], commit)
        if date is not None:
            self.assertEqual(findings[0]["Date"], date)

    def assert_unsupported_patch_path(self, name: str) -> None:
        """Require a numbered path refusal without the rejected path or a Gitleaks scan summary."""
        result = self.run_script()
        self.assert_exit(result, 1)
        self.assertRegex(result.stdout, r"\A::error::Secret history scan failed: "
                         r"unsupported Git patch path at position [1-9][0-9]*\n\Z")
        self.assertNotIn(ascii(name), result.stdout)
        self.assertNotIn("commits scanned", result.stderr)
        self.assertNotIn("leaks found", result.stderr)

    @unittest.skipIf(os.name == "nt", "Windows reserves backslashes as path separators.")
    def test_script_refuses_lone_path_with_trailing_backslash(self) -> None:
        """A commit with only a backslash-ending patch path is refused before Gitleaks starts."""
        name = "nested/x\\"
        self.commit_planted_value(name)
        self.assert_unsupported_patch_path(name)

    @unittest.skipIf(os.name == "nt", "Windows reserves backslashes as path separators.")
    def test_script_refuses_trailing_backslash_alongside_safe_path(self) -> None:
        """A safe finding in the same commit cannot mask the refusal of a backslash-ending patch path."""
        name = "a\\"
        value = self.planted_pat() + "\n"
        self.write(name, value)
        self.write("b.txt", value)
        self.git("add", "--", name, "b.txt")
        self.git("commit", "-m", "Add two paths")
        self.assert_unsupported_patch_path(name)

    @unittest.skipIf(os.name == "nt", "Windows disallows tabs in file names.")
    def test_script_omits_refused_tab_in_patch_path(self) -> None:
        """A tab in a patch path results in a numbered diagnostic without the path text."""
        name = "nested/tab\tname.txt"
        self.commit_planted_value(name)
        self.assert_unsupported_patch_path(name)

    def test_script_refuses_non_ascii_patch_path(self) -> None:
        """A non-ASCII patch path results in a numbered diagnostic without the path text."""
        name = "nested/caf\u00e9.txt"
        self.commit_planted_value(name)
        self.assert_unsupported_patch_path(name)

    def test_script_scans_nested_path_with_all_allowed_characters(self) -> None:
        """Mixed case, digits, dot, underscore and hyphen in nested paths allow the finding through."""
        self.commit_planted_value("Dir_0/Inner-9/MiX_ed-12.txt")
        self.assert_detected(self.run_script())

    def test_report_keeps_path_when_diff_noprefix_is_true(self) -> None:
        """The report retains the complete repository-relative path with diff.noprefix enabled."""
        path = "nested/deeper/notes.txt"
        self.commit_planted_value(path)
        self.git("config", "--local", "diff.noprefix", "true")
        self.assert_reported_finding("github-pat", path)

    def test_report_keeps_path_with_custom_diff_prefixes(self) -> None:
        """The report retains the repository-relative path with single- or multi-segment custom prefixes."""
        path = "nested/deeper/notes.txt"
        self.commit_planted_value(path)
        # The loop checks two prefix pairs, one with one segment and one with two.
        for source, destination in (("x/", "y/"), ("x/prefix/", "y/prefix/")):
            with self.subTest(destination=destination):
                self.git("config", "--local", "diff.srcPrefix", source)
                self.git("config", "--local", "diff.dstPrefix", destination)
                self.assert_reported_finding("github-pat", path)

    def test_report_keeps_commit_with_oneline_pretty_format(self) -> None:
        """The report retains the full commit ID when the local default format is oneline."""
        path = "notes.txt"
        self.commit_planted_value(path)
        self.git("config", "--local", "format.pretty", "oneline")
        self.assert_reported_finding("github-pat", path, self.head())

    def test_report_keeps_commit_with_abbrev_commit_true(self) -> None:
        """The report retains the full commit ID when local configuration requests abbreviation."""
        path = "notes.txt"
        self.commit_planted_value(path)
        self.git("config", "--local", "log.abbrevCommit", "true")
        self.assert_reported_finding("github-pat", path, self.head())

    def test_report_keeps_commit_with_relative_or_human_log_date(self) -> None:
        """Relative and human local date settings leave the finding's full commit ID intact."""
        path = "notes.txt"
        self.commit_planted_value(path)
        # The loop checks the two local date formats that go-gitdiff 0.9.1 cannot parse.
        for date_format in ("relative", "human"):
            with self.subTest(date_format=date_format):
                self.git("config", "--local", "log.date", date_format)
                self.assert_reported_finding("github-pat", path, self.head())

    def test_report_keeps_utc_commit_with_relative_log_date(self) -> None:
        """A commit with UTC author and committer dates retains its ID under log.date=relative."""
        path = "notes.txt"
        date = "2026-01-02T03:04:05 +0000"
        with mock.patch.dict(self.env, {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}):
            self.commit_planted_value(path)
        self.git("config", "--local", "log.date", "relative")
        self.assert_reported_finding("github-pat", path, self.head())

    def test_report_keeps_commit_with_author_year_10000(self) -> None:
        """A year-10000 author date retains the full commit ID in a real scan finding."""
        self.resolve_gitleaks()
        path = "notes.txt"
        with mock.patch.dict(self.env, {"GIT_AUTHOR_DATE": "@253402300800 +0000"}):
            self.commit_planted_value(path)
        self.assert_reported_finding("github-pat", path, self.head(), scan=self.scan_with_report)

    def test_report_keeps_utc_date_with_non_utc_author_zone(self) -> None:
        """A +0530 author date still yields the same UTC instant in a real scan finding."""
        self.resolve_gitleaks()
        path = "notes.txt"
        with mock.patch.dict(self.env, {"GIT_AUTHOR_DATE": "@1700000000 +0530"}):
            self.commit_planted_value(path)
        self.assert_reported_finding(
            "github-pat", path, self.head(), scan=self.scan_with_report, date="2023-11-14T22:13:20Z",
        )

    def test_stated_limit_commit_messages_are_not_scanned(self) -> None:
        """A token present only in a commit message produces no finding and the scan exits zero."""
        self.write("README.md", "Clean history.\n")
        self.git("add", "--", "README.md")
        self.git("commit", "-m", "Add README", "-m", self.planted_pat())
        result = self.run_script()
        self.assert_exit(result, 0)
        self.assertIn("no leaks found", result.stderr)

    def test_stated_limit_annotated_tag_messages_are_not_scanned(self) -> None:
        """A token present only in an annotated tag message produces no finding and exit zero."""
        self.commit("README.md", "Clean history.\n")
        self.git("tag", "-a", "-m", self.planted_pat(), "fixture")
        result = self.run_script()
        self.assert_exit(result, 0)
        self.assertIn("no leaks found", result.stderr)

    def test_inline_allow_cannot_hide_a_finding(self) -> None:
        """A gitleaks:allow comment does not hide a planted finding."""
        self.commit_planted_value(suffix=" # gitleaks:allow")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_root_diff_attribute_cannot_hide_a_finding(self) -> None:
        """A root diff attribute does not hide a planted finding."""
        self.commit_planted_value()
        self.commit(".gitattributes", "* -diff\n")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_nested_binary_attribute_cannot_hide_a_finding(self) -> None:
        """A nested binary attribute does not hide a planted finding."""
        self.commit_planted_value("sub/settings.txt")
        self.commit("sub/.gitattributes", "* binary\n")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_forcing_text_keeps_side_branch_in_scope(self) -> None:
        """Forcing text mode keeps a finding on a side branch in scope."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit_planted_value()
        self.git("switch", "main")
        self.assert_detected(self.old_scan())
        self.assert_exit(self.old_scan("--log-opts=--text"), 0)
        self.assert_detected(self.fixed_scan())

    def create_symlink(self, name: str, target: str) -> Path:
        """Create a symlink in the test repository, failing or skipping when the platform refuses it."""
        link = self.repo / name
        try:
            os.symlink(target, link)
        except (NotImplementedError, OSError) as error:
            reason = f"Cannot create a symlink in the test repository: {error}"
            if os.environ.get("FAE_REQUIRE_GITLEAKS") == "1":
                self.fail(reason)
            self.skipTest(reason)
        return link

    def test_type_change_is_scanned(self) -> None:
        """A file changed from a symlink to a regular file with a planted value is scanned."""
        name = "settings.txt"
        link = self.create_symlink(name, "target")
        self.commit_path(name)
        link.unlink()
        self.commit_planted_value(name)
        self.assert_exit(self.old_scan(ROUND_ONE_LOG_OPTS), 0)
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def start_merge_with_side_branch(self) -> None:
        """Start merging the side branch into main and leave the merge uncommitted."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit("side.txt", "Clean side branch.\n")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "--no-commit", "side")

    def test_content_added_by_merge_is_scanned(self) -> None:
        """Content added during a merge is reported against both parents with log.diffMerges set to off."""
        self.start_merge_with_side_branch()
        self.commit_planted_value()
        self.assert_exit(self.old_scan(ROUND_ONE_LOG_OPTS), 0)
        self.assert_exit(self.old_scan(), 0)
        self.git("config", "--local", "log.diffMerges", "off")
        self.assert_detected(self.run_script(), count=2)

    def test_script_reports_finding_with_color_ui_always(self) -> None:
        """The script reports one planted finding when local color.ui is always."""
        self.commit_planted_value()
        self.git("config", "--local", "color.ui", "always")
        self.assert_detected(self.run_script())

    def test_script_reports_finding_with_color_diff_always(self) -> None:
        """The script reports one planted finding when local color.diff is always."""
        self.commit_planted_value()
        self.git("config", "--local", "color.diff", "always")
        self.assert_detected(self.run_script())

    def planted_fingerprint(self) -> str:
        """Commit the planted value, check one github-pat finding and return its fingerprint line."""
        self.commit_planted_value()
        self.assert_detected(self.old_scan("--report-format", "json", "--report-path", "report.json"))
        findings = json.loads((self.repo / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["RuleID"], "github-pat")
        return findings[0]["Fingerprint"] + "\n"

    def assert_ignore_refused(self, name: str) -> None:
        """Assert that the script fails with one error line naming the ignore file."""
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertTrue(lines[0].startswith("::error::"), lines[0])
        self.assertIn(name, lines[0])
        self.assertEqual(result.stderr, "")

    def test_script_refuses_tracked_root_ignore_file(self) -> None:
        """The script refuses a tracked root ignore file that would suppress a finding."""
        self.commit(".gitleaksignore", self.planted_fingerprint())
        self.assert_exit(self.old_scan(), 0)
        self.assert_ignore_refused(".gitleaksignore")

    def test_script_refuses_untracked_root_ignore_file(self) -> None:
        """The script refuses an untracked root ignore file that would suppress a finding."""
        self.write(".gitleaksignore", self.planted_fingerprint())
        self.assert_exit(self.old_scan(), 0)
        self.assert_ignore_refused(".gitleaksignore")

    def test_scan_refuses_root_ignore_created_during_gitleaks(self) -> None:
        """Refuse a root ignore file containing the finding fingerprint after either Gitleaks exit."""
        fingerprint = self.planted_fingerprint()
        diagnostic = "::error::Forbidden gitleaks ignore path '.gitleaksignore'. Use .gitleaks.toml for exceptions.\n"
        # The loop checks both clean and finding results, with and without the late ignore file.
        for status in (0, 1):
            with self.subTest(status=status):
                self.assertEqual(self.scan_during_gitleaks(status=status), (status, ""))
                written = self.scan_during_gitleaks(lambda: self.write(".gitleaksignore", fingerprint), status=status)
                (self.repo / ".gitleaksignore").unlink()
                self.assertEqual(written, (1, diagnostic))

    def test_script_refuses_nested_tracked_ignore_file(self) -> None:
        """The script refuses a tracked nested ignore file."""
        name = "sub/.gitleaksignore"
        self.commit(name, self.planted_fingerprint())
        self.assert_detected(self.old_scan())
        self.assert_ignore_refused(name)

    def test_script_exits_one_for_a_plain_finding(self) -> None:
        """The script exits with code 1 for a planted finding."""
        self.commit_planted_value()
        self.assert_detected(self.run_script())

    def test_script_exits_zero_for_clean_history(self) -> None:
        """The script exits with code 0 for a clean history."""
        self.commit("README.md", "Clean history.\n")
        self.assert_exit(self.run_script(), 0)

    def test_invalid_gitleaks_rule_does_not_reach_either_stream(self) -> None:
        """A syntactically valid policy naming an unknown rule fails without logging its value."""
        self.commit("README.md", "Clean history.\n")
        sentinel = "PRIVATE_SENTINEL"
        policy = (
            "[extend]\nuseDefault = true\n"
            "[[allowlists]]\n"
            'description = "Fixture digest | category: A | entered: 2000-01-01 | expires: 2099-01-01"\n'
            'condition = "AND"\n'
            'targetRules = ["generic-api-key"]\n'
            "paths = ['^notes$']\n"
            f"regexes = ['^{secret_scope.PLANTED_DIGEST}$']\n"
        )
        self.write(".gitleaks.toml", policy)
        self.assert_exit(self.run_script(), 0)
        self.write(".gitleaks.toml", policy.replace("generic-api-key", sentinel))
        result = self.run_script()
        self.assert_exit(result, 1)
        self.assertNotIn(sentinel, result.stdout)
        self.assertNotIn(sentinel, result.stderr)
        self.assertIn("::error::Gitleaks logged an error while scanning history.\n", result.stdout)

    def commit_with_subject_line(self, length: int) -> str:
        """Commit a finding with an ASCII subject that renders at the specified byte length."""
        subject = "s" * (length - len("    "))
        self.write("subject.txt", subject + "\n")
        self.write("notes.txt", f"{self.planted_pat()}\nFixture header length {length}\n")
        self.git("add", "--", "notes.txt")
        self.git("commit", "-F", "subject.txt")
        header = self.git("log", *scan_history.LOG_OPTS, "--no-patch", "-1")
        self.assertIn("    " + subject, header.splitlines())
        self.assertEqual(len(header.splitlines()[-1].encode("ascii")), length)
        return self.git("rev-parse", "HEAD").strip()

    def test_commit_header_line_at_limit_keeps_finding_commit(self) -> None:
        """Gitleaks retains the commit ID when the rendered subject line is exactly 16,384 bytes."""
        commit = self.commit_with_subject_line(16_384)
        self.assert_reported_finding("github-pat", "notes.txt", commit, scan=self.scan_with_report)

    def assert_commit_header_refused(self, commit: str) -> None:
        """Require the fixed diagnostic with the commit ID and confirm Gitleaks never starts."""
        result, marker = self.scan_with_fake_gitleaks()
        self.assert_exit(result, 1)
        self.assertFalse(marker.exists())
        self.assertEqual(result.stdout, "::error::Secret history scan failed: "
                         f"Git commit header line exceeds 16384 bytes in commit {commit}.\n")
        self.assertEqual(result.stderr, "")

    def test_commit_subject_over_header_limit_refuses_before_gitleaks(self) -> None:
        """A rendered subject line of 16,385 or 71,684 bytes stops the scan before Gitleaks."""
        # The loop checks the first refused length and a 70 KiB subject plus Git's four-byte indent.
        for length in (16_385, 70 * 1024 + 4):
            with self.subTest(rendered_bytes=length):
                self.assert_commit_header_refused(self.commit_with_subject_line(length))

    def test_commit_author_over_header_limit_refuses_before_gitleaks(self) -> None:
        """A rendered author line of 16,385 bytes stops the scan before Gitleaks."""
        identity = " <author@example.invalid>"
        author = "a" * (16_385 - len("Author: " + identity)) + identity
        self.write("notes.txt", "Clean history.\n")
        self.git("add", "--", "notes.txt")
        self.git("commit", "--author", author, "-m", "Short subject")
        header = self.git("log", *scan_history.LOG_OPTS, "--no-patch", "-1")
        author_line = header.splitlines()[1]
        self.assertEqual(author_line, "Author: " + author)
        self.assertEqual(len(author_line.encode("ascii")), 16_385)
        self.assert_commit_header_refused(self.git("rev-parse", "HEAD").strip())

    def scan_with_fake_gitleaks(
        self, status: int = 0, report: bytes | None = b"[]\n",
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        """Run main with real Git and a staged Gitleaks exit, marking startup and writing any staged report."""
        marker = self.repo / "gitleaks-started"
        marker.unlink(missing_ok=True)
        run = scan_history.subprocess.run

        def finish(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
            """Delegate non-Gitleaks argv unchanged and stage the report and status for Gitleaks argv."""
            if args[0] != "gitleaks":
                return run(args, **kwargs)
            marker.touch()
            if report is not None:
                Path(args[args.index("--report-path") + 1]).write_bytes(report)
            return subprocess.CompletedProcess(["gitleaks"], status, b"", b"")

        with (
            io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n", write_through=True) as output,
            io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n", write_through=True) as errors,
            mock.patch.object(scan_history.Path, "cwd", return_value=self.repo),
            mock.patch.object(scan_history.subprocess, "run", side_effect=finish),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            code = scan_history.main()
            streams = output.buffer.getvalue().decode("utf-8"), errors.buffer.getvalue().decode("utf-8")
        return subprocess.CompletedProcess([MODULE_PATH], code, *streams), marker

    def assert_policy_refused(self, policy: str, expected: str) -> subprocess.CompletedProcess[str]:
        """Require one policy diagnostic before the Gitleaks stub starts and return the captured result."""
        self.commit("README.md", "Clean history.\n")
        self.write(".gitleaks.toml", policy)
        result, marker = self.scan_with_fake_gitleaks()
        self.assert_exit(result, 1)
        self.assertFalse(marker.exists())
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertTrue(result.stdout.startswith("::error::.gitleaks.toml policy refused:"))
        self.assertIn(expected, result.stdout)
        return result

    def test_script_refuses_policy_without_default_rules(self) -> None:
        """A policy that omits useDefault is refused before Gitleaks starts."""
        self.assert_policy_refused('[extend]\n', "extend.useDefault: must be true")

    def test_script_refuses_expired_policy_exception(self) -> None:
        """An otherwise valid expired exception is refused before Gitleaks starts."""
        policy = "\n".join((
            "[extend]",
            "useDefault = true",
            "[[allowlists]]",
            'description = "Fixture digest | category: B | entered: 2000-01-01 | expires: 2000-01-04"',
            'condition = "AND"',
            'targetRules = ["generic-api-key"]',
            r"paths = ['^notes\.txt$']",
            f"regexes = ['^{secret_scope.PLANTED_DIGEST}$']",
        ))
        self.assert_policy_refused(policy, "allowlists[0].description: expired on 2000-01-04")

    def test_script_refuses_invalid_toml_policy(self) -> None:
        """An unterminated TOML table reports an unknown position before Gitleaks starts."""
        self.assert_policy_refused("[extend", "policy is not valid TOML (position unknown)")

    def test_script_refuses_duplicate_toml_table_without_echoing_name(self) -> None:
        """A duplicate table reports its line and column without exposing the table name."""
        sentinel = "PRIVATE_SENTINEL"
        result = self.assert_policy_refused(f"[{sentinel}]\n[{sentinel}]\n",
                                            "policy is not valid TOML (line 2, column 18)")
        self.assertNotIn(sentinel, result.stdout)
        self.assertNotIn(sentinel, result.stderr)

    def test_policy_diagnostics_omit_rejected_tokens(self) -> None:
        """Refused keys, values and table names stay out of both streams, with a policy location reported."""
        self.commit("README.md", "Clean history.\n")
        extend = "[extend]\nuseDefault = true\n"
        item = (
            "[[allowlists]]\n"
            'description = "Fixture digest | category: A | entered: 2000-01-01 | expires: 2099-01-01"\n'
            'condition = "AND"\n'
            'targetRules = ["generic-api-key"]\n'
            "paths = ['^notes$']\n"
            f"regexes = ['^{secret_scope.PLANTED_DIGEST}$']\n"
        )
        cases = (
            ("top_scalar", "TOP_SCALAR", "TOP_SCALAR = 1\n" + extend, "top level: unexpected key at position 1"),
            ("top_list", "TOP_LIST", "TOP_LIST = [1]\n" + extend, "top level: unexpected key at position 1"),
            ("extend_key", "EXTEND_KEY", extend + "EXTEND_KEY = 1\n", "[extend]: unexpected key at position 2"),
            ("item_scalar", "ITEM_SCALAR", extend + item + "ITEM_SCALAR = 1\n",
             "allowlists[0]: unexpected key at position 6"),
            ("item_list", "ITEM_LIST", extend + item + "ITEM_LIST = [1]\n",
             "allowlists[0]: unexpected key at position 6"),
            ("description", "BAD_DESCRIPTION", extend + item.replace("Fixture digest |", "BAD_DESCRIPTION"),
             "allowlists[0].description:"),
            ("condition", "BAD_CONDITION", extend + item.replace('"AND"', '"BAD_CONDITION"'),
             "allowlists[0].condition:"),
            ("rule", "BAD_RULE", extend + item.replace('"generic-api-key"', '" BAD_RULE "'),
             "allowlists[0].targetRules[0]:"),
            ("path", "BAD_PATH", extend + item.replace("^notes$", "BAD_PATH"), "allowlists[0].paths[0]:"),
            ("regex", "BAD_REGEX", extend + item.replace(secret_scope.PLANTED_DIGEST, "BAD_REGEX"),
             "allowlists[0].regexes[0]:"),
            ("title", "BAD_TITLE", 'title = ["BAD_TITLE"]\n' + extend, "title[0]: must be a string"),
            ("dotted_key", "DOTTED_KEY", "DOTTED_KEY.child = 1\n" + extend, "top level: unexpected key at position 1"),
            ("quoted_key", "QUOTED KEY !", '"QUOTED KEY !" = 1\n' + extend, "top level: unexpected key at position 1"),
            ("inline_table", "INLINE_VALUE", extend + item.replace('"AND"', '{ inside = "INLINE_VALUE" }'),
             "allowlists[0].condition:"),
            ("nested_table", "NESTED_TABLE", extend + item + "[allowlists.NESTED_TABLE]\nchild = 1\n",
             "allowlists[0]: unexpected key at position 6"),
            ("duplicate_table", "DUPLICATE_TABLE", extend + "[DUPLICATE_TABLE]\n[DUPLICATE_TABLE]\n",
             ".gitleaks.toml policy refused: policy is not valid TOML"),
            ("duplicate_key", "DUPLICATE_KEY", extend + "DUPLICATE_KEY = 1\nDUPLICATE_KEY = 2\n",
             ".gitleaks.toml policy refused: policy is not valid TOML"),
            ("calendar", "CALENDAR_REASON", extend + item.replace("Fixture digest", "CALENDAR_REASON").replace(
                "2000-01-01", "2000-02-30"), "allowlists[0].description: invalid calendar date\n"),
        )
        # The loop replays each of the 18 complete policies above.
        for name, sentinel, policy, expected in cases:
            with self.subTest(case=name):
                self.write(".gitleaks.toml", policy)
                result, marker = self.scan_with_fake_gitleaks()
                self.assert_exit(result, 1)
                self.assertFalse(marker.exists())
                self.assertNotIn(sentinel, result.stdout)
                self.assertNotIn(sentinel, result.stderr)
                self.assertTrue(result.stdout.startswith("::error::.gitleaks.toml policy refused:"))
                self.assertIn(expected, result.stdout)

    def test_script_refuses_policy_symlink(self) -> None:
        """A symlink to a valid policy outside the checkout is refused as a non-regular file."""
        self.commit("README.md", "Clean history.\n")
        with tempfile.TemporaryDirectory(dir=self.repo.parent) as temporary:
            external = Path(temporary) / ".gitleaks.toml"
            (self.repo / ".gitleaks.toml").replace(external)
            self.create_symlink(".gitleaks.toml", str(external))
            result = self.run_script()
        self.assert_exit(result, 1)
        self.assertIn(".gitleaks.toml policy must be a regular file", result.stdout)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "This platform does not provide os.mkfifo.")
    def test_script_refuses_policy_fifo_without_blocking(self) -> None:
        """A FIFO at the policy path is refused within the subprocess timeout."""
        self.commit("README.md", "Clean history.\n")
        policy = self.repo / ".gitleaks.toml"
        policy.unlink()
        os.mkfifo(policy)
        result = self.run_script(timeout=10)
        self.assert_exit(result, 1)
        self.assertIn(".gitleaks.toml policy must be a regular file", result.stdout)

    def test_script_accepts_policy_at_byte_limit_and_refuses_one_byte_more(self) -> None:
        """A comment-padded policy at the cap is scanned and a one-byte excess makes it fail."""
        self.commit("README.md", "Clean history.\n")
        cap = scan_history.MAX_POLICY_BYTES
        policy = self.repo / ".gitleaks.toml"
        contents = policy.read_bytes()
        lines, extra = divmod(cap - len(contents), 2)
        at_cap = contents + b"#\n" * lines + b"#" * extra
        self.assertEqual(len(at_cap), cap)
        policy.write_bytes(at_cap)
        self.assert_exit(self.run_script(), 0)
        policy.write_bytes(at_cap + b"#")
        result = self.run_script()
        self.assert_exit(result, 1)
        self.assertIn(f".gitleaks.toml policy exceeds {cap} bytes", result.stdout)

    def test_script_checks_report_against_fake_gitleaks_exit(self) -> None:
        """Check report validation diagnostics for both supported scanner exits."""
        self.commit("README.md", "Clean history.\n")
        cases = (
            (0, None, 1, "Gitleaks wrote no readable JSON report."),
            (0, b"[{}]\n", 1, "exit code 0 requires the pinned empty JSON report"),
            (0, b"not-json\n", 1, "report is invalid JSON"),
            (0, b"null\n", 1, "exit code 0 requires the pinned empty JSON report"),
            (0, b"[]", 1, "exit code 0 requires the pinned empty JSON report"),
            (1, b"[]\n", 1, "exit code 1 requires a non-empty JSON list"),
            (1, b"[NaN]\n", 1, "report is invalid JSON"),
            (1, b'[{"RuleID":"fixture"}]\n', 1, "invalid finding at index 0"),
            (0, b"[]\n", 0, ""),
        )
        # The loop checks each of the nine report and exit combinations once.
        for status, report, expected, message in cases:
            with self.subTest(status=status, report=report):
                result, marker = self.scan_with_fake_gitleaks(status, report)
                self.assert_exit(result, expected)
                self.assertTrue(marker.exists())
                if message:
                    self.assertTrue(result.stdout.startswith("::error::"), result.stdout)
                    self.assertIn(message, result.stdout)
                else:
                    self.assertEqual(result.stdout, "")

    def assert_ref_refused(self, name: str) -> None:
        """Require exit 1 and a ref position without the non-commit ref's name."""
        result = self.run_script()
        self.assert_exit(result, 1)
        self.assertIn("::error::Secret history scan failed: ref at position 3 does not peel to a commit", result.stdout)
        self.assertNotIn(f"refs/tags/{name}", result.stdout)

    def test_script_refuses_lightweight_tag_on_blob(self) -> None:
        """A lightweight tag pointing at a blob prevents the history scan."""
        self.commit("README.md", "Clean history.\n")
        self.git("tag", "blob", "HEAD:README.md")
        self.assert_ref_refused("blob")

    def test_script_refuses_annotated_tag_on_tree(self) -> None:
        """An annotated tag pointing at a tree prevents the history scan."""
        self.commit("README.md", "Clean history.\n")
        self.git("tag", "-a", "-m", "Fixture tree", "tree", "HEAD^{tree}")
        self.assert_ref_refused("tree")

    def tag_through_annotation(self, target: str) -> None:
        """Create a two-level annotated tag and remove the inner tag's direct ref."""
        self.git("tag", "-a", "-m", "Inner fixture tag", "inner", target)
        self.git("tag", "-a", "-m", "Outer fixture tag", "outer", "inner")
        self.git("tag", "-d", "inner")

    def test_script_refuses_nested_tag_on_blob(self) -> None:
        """A nested annotated tag whose final object is a blob prevents the scan."""
        self.commit("README.md", "Clean history.\n")
        self.tag_through_annotation("HEAD:README.md")
        self.assert_ref_refused("outer")

    def test_script_accepts_nested_tag_on_commit(self) -> None:
        """A nested annotated tag whose final object is a commit passes the ref check and scan."""
        self.commit("README.md", "Clean history.\n")
        self.tag_through_annotation("HEAD")
        self.assert_exit(self.run_script(), 0)

    def test_ref_limit_includes_head(self) -> None:
        """The ref count accepts HEAD plus one named ref and refuses one more."""
        self.commit("README.md", "Clean history.\n")
        with mock.patch.object(scan_history, "MAX_HISTORY_REFS", 2):
            scan_history.require_commit_refs(self.repo, self.env)
            self.git("tag", "extra")
            with self.assertRaisesRegex(ValueError, "ref limit \\(2 including HEAD\\)"):
                scan_history.require_commit_refs(self.repo, self.env)

    def test_history_tip_snapshot_limit_is_inclusive(self) -> None:
        """The snapshot accepts two distinct tips at a limit of two and refuses a third."""
        self.commit("README.md", "First commit.\n")
        first = self.head().encode("ascii")
        self.git("branch", "first")
        self.commit("README.md", "Second commit.\n")
        second = self.head().encode("ascii")
        with mock.patch.object(scan_history, "MAX_HISTORY_REFS", 2):
            self.assertEqual(scan_history.history_tips(self.repo, self.env), tuple(sorted((first, second))))
            self.git("branch", "second")
            self.commit("README.md", "Third commit.\n")
            with self.assertRaisesRegex(ValueError, "history tip snapshot exceeds the limit \\(2\\)"):
                scan_history.history_tips(self.repo, self.env)

    def scan_during_gitleaks(self, change: Callable[[], object] | None = None, *, status: int = 0) -> tuple[int, str]:
        """Return the scanner's status and stdout after an optional mutation and a staged Gitleaks exit."""
        def finish(_cwd: Path, _env: dict[str, str]) -> int:
            """Apply the optional fixture mutation before returning the staged Gitleaks exit."""
            if change is not None:
                change()
            return status

        output = io.StringIO()
        runner = mock.Mock(side_effect=finish)
        with (
            mock.patch.object(scan_history.Path, "cwd", return_value=self.repo),
            mock.patch.object(scan_history, "run_gitleaks", runner),
            contextlib.redirect_stdout(output),
        ):
            status = scan_history.main()
        runner.assert_called_once()
        return status, output.getvalue()

    def test_scan_refuses_ref_advance_with_unchanged_tip_count(self) -> None:
        """A clean scan passes with stable refs and fails when the only tip advances."""
        self.commit("README.md", "Clean history.\n")
        self.assertEqual(self.scan_during_gitleaks(), (0, ""))
        self.assertEqual(
            self.scan_during_gitleaks(lambda: self.git("commit", "--allow-empty", "-m", "Advance main during scan")),
            (1, "::error::Secret history scan failed: history tips changed during scan (1 added, 1 removed)\n"),
        )

    def test_scan_accepts_ref_added_at_existing_tip(self) -> None:
        """Adding a lightweight tag at the current tip passes within the ref limit."""
        self.commit("README.md", "Clean history.\n")
        self.assertEqual(self.scan_during_gitleaks(lambda: self.git("tag", "alias")), (0, ""))

    def test_scan_refuses_blob_tag_added_during_gitleaks(self) -> None:
        """A late lightweight tag on a blob is refused even when the commit tips are unchanged."""
        self.commit("README.md", "Clean history.\n")
        self.assertEqual(
            self.scan_during_gitleaks(lambda: self.git("tag", "blob", "HEAD:README.md")),
            (1, "::error::Secret history scan failed: ref at position 3 does not peel to a commit\n"),
        )

    def test_scan_refuses_ref_limit_crossed_during_gitleaks(self) -> None:
        """A late alias is refused when it brings the ref count over the bound including HEAD."""
        self.commit("README.md", "Clean history.\n")
        with mock.patch.object(scan_history, "MAX_HISTORY_REFS", 2):
            self.assertEqual(
                self.scan_during_gitleaks(lambda: self.git("tag", "alias")),
                (1, "::error::Secret history scan failed: history exceeds the ref limit (2 including HEAD)\n"),
            )

    def test_scan_refuses_deleting_last_ref_at_reachable_tip(self) -> None:
        """Removing the last ref at an ancestor changes the tip set even while HEAD can reach it."""
        self.commit("README.md", "First commit.\n")
        self.git("branch", "older")
        self.git("branch", "older-alias")
        self.commit("README.md", "Second commit.\n")
        self.assertEqual(self.scan_during_gitleaks(lambda: self.git("branch", "-d", "older-alias")), (0, ""))
        self.assertEqual(
            self.scan_during_gitleaks(lambda: self.git("branch", "-d", "older")),
            (1, "::error::Secret history scan failed: history tips changed during scan (0 added, 1 removed)\n"),
        )

    def test_script_refuses_subdirectory_with_policy(self) -> None:
        """A Git subdirectory carrying its own valid policy is refused with the top-level diagnostic."""
        self.commit("README.md", "Clean history.\n")
        nested_policy = (self.repo / ".gitleaks.toml").read_text(encoding="utf-8")
        self.write("sub/.gitleaks.toml", nested_policy)
        result = self.run_script(self.repo / "sub")
        self.assert_exit(result, 1)
        self.assertIn("run the secret history scan from the Git checkout top level", result.stdout)

    def test_inherited_path_allowlist_skips_root_policy(self) -> None:
        """Pin a known limit of the inherited defaults so a Gitleaks upgrade that scans this path fails here."""
        policy = (self.repo / ".gitleaks.toml").read_text(encoding="utf-8")
        self.commit_path(".gitleaks.toml")
        self.commit_planted_value(".gitleaks.toml", prefix=policy + "\n# ")
        self.assert_exit(self.run_script(), 0)

    def test_inherited_path_allowlist_leaves_notes_in_scope(self) -> None:
        """Require the script to reject the same comment in notes.txt and Gitleaks to report github-pat."""
        self.commit_planted_value("notes.txt", prefix="# ")
        self.assert_detected(self.run_script())
        self.assert_reported_finding("github-pat", "notes.txt")

    def test_inherited_value_allowlist_skips_pat_containing_false(self) -> None:
        """Pin a known limit of the inherited defaults so an upgrade that reports this token fails here."""
        value = "".join(("ghp_", "zx9Qm7Lp4vBn8kRt", "false", "2wYc6hJf3gDs5pW"))
        self.commit("notes.txt", value + "\n")
        self.assert_exit(self.run_script(), 0)

    def assert_generic_value_limit(self, prefix: str = "", suffix: str = "") -> None:
        """Verify the default exclusion and show the same synthetic assignment without the trigger is found."""
        lhs = "_".join(("api", "key"))
        value = "".join(secret_scope.PLANTED_VALUE_CHUNKS)
        self.commit("settings.txt", f'{lhs} = "{prefix}{value}{suffix}"\n')
        self.assert_exit(self.run_script(), 0)
        self.commit("settings.txt", f'{lhs} = "{value}"\n')
        self.assert_detected(self.run_script())

    def test_inherited_value_allowlist_skips_true_prefix(self) -> None:
        """The inherited value regex excuses an assignment starting with true, and the control is found."""
        self.assert_generic_value_limit(prefix="true")

    def test_inherited_value_allowlist_skips_null_suffix(self) -> None:
        """The inherited value regex excuses an assignment ending in null, and the control is found."""
        self.assert_generic_value_limit(suffix="null")

    def test_inherited_value_allowlist_skips_alphabet_stopword(self) -> None:
        """The inherited alphabet stopword excuses an assignment containing it, and the control is found."""
        self.assert_generic_value_limit(suffix="".join(("abcdefghijkl", "mnopqrstuvwxyz")))

    def test_script_skips_files_inside_zip_archive(self) -> None:
        """A committed zip member is outside the scan, and the same content in a plain file is found."""
        content = self.planted_pat() + "\n"
        with zipfile.ZipFile(self.repo / "fixture.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("settings.txt", content)
        self.commit_path("fixture.zip")
        self.assert_exit(self.run_script(), 0)
        self.commit("settings.txt", content)
        self.assert_detected(self.run_script())

    def test_script_skips_commits_behind_gitlink(self) -> None:
        """Submodule commits behind a gitlink are skipped, and the same file in main history is found."""
        content = self.planted_pat() + "\n"
        self.write("module/settings.txt", content)
        self.git("-C", "module", "init", "--initial-branch=main", "--template=")
        self.git("-C", "module", "add", "settings.txt")
        self.git("-C", "module", "commit", "-m", "Add submodule fixture")
        self.write(".gitmodules", '[submodule "module"]\n\tpath = module\n\turl = ./module\n')
        self.git("add", "--", ".gitmodules", "module")
        self.git("commit", "-m", "Add submodule gitlink")
        self.assertTrue(self.git("ls-tree", "HEAD", "module").startswith("160000 commit "))
        self.assert_exit(self.run_script(), 0)
        self.commit("settings.txt", content)
        self.assert_detected(self.run_script())

    def test_external_config_copy_exposes_historical_root_config(self) -> None:
        """Call Gitleaks directly with a custom rule and compare an in-tree policy to an external copy."""
        config_name = ".gitleaks.toml"
        # This fixture isolates the config-path skip from the inherited global path allow-list.
        config = '[[rules]]\nid = "planted-token"\nregex = "ghp_[0-9a-zA-Z]{36}"\n'
        self.commit(config_name, config)
        self.git("switch", "-c", "historical-config")
        self.commit_planted_value(config_name, prefix=config + "\n# ")
        self.git("switch", "main")
        self.assert_exit(self.fixed_scan(config_name), 0)
        with tempfile.TemporaryDirectory(dir=self.repo.parent) as temporary:
            external = Path(temporary) / config_name
            shutil.copyfile(self.repo / config_name, external)
            self.assert_detected(self.fixed_scan(str(external)))

    def test_rename_outside_the_allowlisted_path_is_reported(self) -> None:
        """Renaming an allowed digest unchanged produces one finding at the new path."""
        original, renamed = secret_scope.MANIFEST_REL_PATH, secret_scope.OTHER_REL_PATH
        self.commit(original, secret_scope.manifest_fixture_text("".join(secret_scope.KNOWN_DIGEST_PARTS)))
        self.assert_exit(self.run_script(), 0)
        self.git("config", "--local", "diff.renames", "true")
        self.git("mv", "--", original, renamed)
        self.git("commit", "-m", "Rename manifest")
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.run_script())
        self.assert_reported_finding("generic-api-key", renamed)

    def test_script_refuses_incomplete_git_patch_walk(self) -> None:
        """A missing blob produces Git errors in both Gitleaks modes and the scanner reports the replay status."""
        self.commit("README.md", "Ordinary data.\n")
        oid = self.git("rev-parse", "HEAD:README.md").strip()
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        with mock.patch.dict(os.environ, secret_scope.GERMAN_LOCALE):
            # The loop checks exactly two Gitleaks color modes regardless of the caller's setting.
            for no_color in (None, "1"):
                with self.subTest(no_color=no_color):
                    self.env = secret_scope.isolated_git_env()
                    if no_color is None:
                        self.env.pop("NO_COLOR", None)
                    else:
                        self.env["NO_COLOR"] = no_color
                    old = self.fixed_scan()
                    self.assert_exit(old, 0)
                    self.assertIn("[git] fatal:", old.stderr)
                    self.assertTrue(scan_history.has_gitleaks_error_line(old.stderr.encode()))
                    self.assertEqual("\x1b[31mERR\x1b[0m" in old.stderr, no_color is None)
                    # The Python entry point inherits German settings so it must reset the locale itself.
                    with mock.patch.dict(self.env, secret_scope.GERMAN_LOCALE):
                        result = self.run_script()
                    self.assert_exit(result, 1)
                    self.assertEqual(result.stdout,
                                     "::error::Secret history scan failed: Git history replay exited with code 128.\n")
                    self.assertEqual(result.stderr, "")
                    self.assertNotIn("::error::Gitleaks logged an error", result.stdout)
                    self.assertNotIn("leaks found", result.stderr)

    def test_script_forces_root_diffs_with_show_root_disabled(self) -> None:
        """The scan and attribute walk both include root changes with log.showRoot disabled."""
        self.write(".gitattributes", "* text\n")
        self.git("add", ".gitattributes")
        self.commit_planted_value()
        self.git("config", "--local", "log.showRoot", "false")
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.run_script())
        entries = scan_history.history_attribute_entries(self.repo, self.env)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].commit, entries[0].path), (self.head(), ".gitattributes"))

    def test_script_ignores_replacement_commit_trees(self) -> None:
        """Replacing the only commit with an empty tree leaves its original finding in scope."""
        self.commit_planted_value()
        original = self.head()
        self.git("rm", "settings.txt")
        empty_tree = self.git("write-tree").strip()
        replacement = self.git("commit-tree", empty_tree, "-m", "Replacement root").strip()
        self.git("replace", original, replacement)
        self.assert_exit(self.fixed_scan(), 0)
        self.assert_detected(self.run_script())

    def write_two_commit_graph(self) -> str:
        """Write a single-file graph for a planted addition and its deletion, with graph reads enabled locally."""
        self.commit_planted_value()
        addition = self.head()
        self.git("rm", "settings.txt")
        self.git("commit", "-m", "Remove fixture file")
        self.git("config", "--local", "core.commitGraph", "true")
        self.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable")
        return addition

    def remove_tip_parent_from_commit_graph(self) -> None:
        """Remove HEAD's first parent from the two-commit SHA-1 graph and update its checksum."""
        path = self.repo / ".git/objects/info/commit-graph"
        graph = bytearray(path.read_bytes())
        self.assertEqual(graph[:6], b"CGPH\x01\x01")
        chunks = {}
        # The one-byte header count bounds the table to 255 entries, excluding the terminator.
        for offset in range(8, 8 + graph[6] * 12, 12):
            name, start = struct.unpack_from(">4sQ", graph, offset)
            chunks[name] = start
        commit_ids = struct.unpack_from(">20s20s", graph, chunks[b"OIDL"])
        tip_index = commit_ids.index(bytes.fromhex(self.head()))
        # Each SHA-1 CDAT entry starts with a 20-byte tree ID followed by the first parent.
        first_parent = chunks[b"CDAT"] + tip_index * 36 + 20
        struct.pack_into(">I", graph, first_parent, 0x70000000)
        graph[-20:] = hashlib.sha1(graph[:-20], usedforsecurity=False).digest()
        path.chmod(0o644)
        path.write_bytes(graph)

    def scan_with_report(self, report: Path) -> None:
        """Run main with real Git and Gitleaks, require a single finding, and save its report before cleanup."""
        self.resolve_gitleaks()
        report_exit = scan_history.gitleaks_report_exit

        def copy_report(result: subprocess.CompletedProcess[bytes], path: Path) -> int:
            """Copy Gitleaks' report before returning the scanner's normal report validation result."""
            shutil.copyfile(path, report)
            return report_exit(result, path)

        with (
            io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as errors,
            mock.patch.object(scan_history.Path, "cwd", return_value=self.repo),
            mock.patch.object(scan_history, "gitleaks_report_exit", side_effect=copy_report),
            contextlib.redirect_stderr(errors),
        ):
            status = scan_history.main()
            diagnostics = errors.buffer.getvalue().decode("utf-8", errors="replace")
        self.assertEqual(status, 1, diagnostics)
        self.assertRegex(diagnostics, leak_count_pattern(1))

    def test_script_reports_addition_with_unedited_commit_graph(self) -> None:
        """An unedited commit-graph leaves the planted addition visible after deletion."""
        addition = self.write_two_commit_graph()
        self.assert_reported_finding("github-pat", "settings.txt", addition, scan=self.scan_with_report)

    def test_script_reports_addition_with_edited_commit_graph(self) -> None:
        """The scan finds the addition even when a graph read hides it from Git's default walk."""
        addition = self.write_two_commit_graph()
        self.remove_tip_parent_from_commit_graph()
        self.assertEqual(self.git("log", "--all", "--format=%H").splitlines(), [self.head()])
        self.assert_reported_finding("github-pat", "settings.txt", addition, scan=self.scan_with_report)

    def assert_grafts_refused(self) -> None:
        """Require one graft-path diagnostic and no Gitleaks output."""
        result = self.run_script()
        self.assert_exit(result, 1)
        self.assertEqual(result.stdout, "::error::Secret history scan failed: Git grafts path info/grafts exists\n")
        self.assertEqual(result.stderr, "")

    def test_script_refuses_grafts_with_deprecation_advice_disabled(self) -> None:
        """A graft that cuts off a planted ancestor is refused even when Git prints no advice."""
        self.commit_planted_value()
        self.git("rm", "settings.txt")
        self.git("commit", "-m", "Remove fixture file")
        self.git("config", "--local", "advice.graftFileDeprecated", "false")
        self.assert_detected(self.run_script())
        self.write(".git/info/grafts", self.head() + "\n")
        self.assert_grafts_refused()

    def test_script_refuses_empty_grafts(self) -> None:
        """An empty graft file at the resolved path is refused."""
        self.commit("README.md", "Clean history.\n")
        self.write(".git/info/grafts", "")
        self.assert_grafts_refused()

    def test_script_refuses_grafts_directory(self) -> None:
        """A directory at the resolved graft path is refused."""
        self.commit("README.md", "Clean history.\n")
        (self.repo / ".git/info/grafts").mkdir(parents=True)
        self.assert_grafts_refused()

    def test_script_refuses_dangling_grafts_symlink(self) -> None:
        """A dangling symlink at the resolved graft path is refused."""
        self.commit("README.md", "Clean history.\n")
        (self.repo / ".git/info").mkdir(exist_ok=True)
        self.create_symlink(".git/info/grafts", "missing")
        self.assert_grafts_refused()

    def test_scan_refuses_grafts_created_during_gitleaks(self) -> None:
        """A graft file left by a clean runner is refused even when the tip set is unchanged."""
        self.commit("README.md", "Clean history.\n")
        self.git("config", "--local", "advice.graftFileDeprecated", "false")
        graft = self.head() + "\n"
        self.assertEqual(
            self.scan_during_gitleaks(lambda: self.write(".git/info/grafts", graft)),
            (1, "::error::Secret history scan failed: Git grafts path info/grafts exists\n"),
        )

    def test_scan_refuses_history_made_shallow_during_gitleaks(self) -> None:
        """A non-tip shallow boundary left during either Gitleaks exit is refused after the scan."""
        self.commit("root.txt", "Root.\n")
        self.commit("middle.txt", "Middle.\n")
        boundary = self.head() + "\n"
        self.commit("tip.txt", "Tip.\n")
        shallow = self.repo / ".git" / "shallow"
        diagnostic = "::error::Secret history scan requires a full clone. This is a shallow clone.\n"
        # The loop checks both clean and finding results with and without the late shallow boundary.
        for status in (0, 1):
            with self.subTest(status=status):
                self.assertEqual(self.scan_during_gitleaks(status=status), (status, ""))
                result = self.scan_during_gitleaks(lambda: self.write(".git/shallow", boundary), status=status)
                self.assertEqual(self.git("rev-parse", "--is-shallow-repository").strip(), "true")
                shallow.unlink()
                self.assertEqual(result, (1, diagnostic))

    def test_script_refuses_shallow_clone_and_scans_full_clone(self) -> None:
        """A shallow clone drops the planted commit and is refused, while a full clone reports it."""
        self.commit_planted_value()
        self.git("rm", "settings.txt")
        self.git("commit", "-m", "Remove fixture file")
        shallow, full = self.repo / "shallow", self.repo / "full"
        source = self.repo.as_uri()
        # The loop creates two local clones, one shallow and one full.
        for clone, options in ((shallow, ("--depth", "1")), (full, ())):
            self.git("clone", "--template=", *options, source, str(clone))
            shutil.copyfile(secret_scope.GITLEAKS_PATH, clone / ".gitleaks.toml")
        result = self.run_script(shallow)
        self.assert_exit(result, 1)
        self.assertRegex(result.stdout, r"(?m)^::error::.*shallow clone")
        self.assert_detected(self.run_script(full))

    def head(self) -> str:
        """Return the commit id of HEAD in the test repository."""
        return self.invoke(["git", "rev-parse", "HEAD"], check=True).stdout.strip()

    def assert_attributes_refused(self, *faults: tuple[str, str, str]) -> None:
        """Assert that the script refuses with exactly one error per expected commit, path and attribute."""
        result = self.run_script()
        self.assert_exit(result, 1)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(faults), result.stdout + result.stderr)
        # The loop visits the expected faults once each.
        for commit, path, attribute in faults:
            expected = rf"(?m)^::error::{commit} {re.escape(repr(path))}: .*{re.escape(attribute)}"
            self.assertRegex(result.stdout, expected)
        self.assertEqual(result.stderr, "")

    def test_script_refuses_encoding_that_hides_a_finding(self) -> None:
        """The script refuses an encoding attribute that hides a finding from the old scan."""
        self.commit(".gitattributes", "*.txt working-tree-encoding=UTF-16LE\n")
        attributes_commit = self.head()
        self.commit_planted_value("s.txt", prefix="token  = ")
        self.assertEqual((self.repo / "s.txt").stat().st_size, 50)
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.invoke([
            self.resolve_gitleaks(), "dir", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner",
        ]))
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "working-tree-encoding"))

    def test_script_checks_root_and_nested_attribute_paths(self) -> None:
        """The script checks attribute files at the root and in subdirectories."""
        self.commit(".gitattributes", "* ident diff=driver\n")
        root_commit = self.head()
        self.commit("sub/.gitattributes", "* filter=lfs\n")
        self.assert_attributes_refused(
            (root_commit, ".gitattributes", "'ident'"),
            (root_commit, ".gitattributes", "'diff'"),
            (self.head(), "sub/.gitattributes", "'filter'"),
        )

    def test_script_refuses_deleted_attributes(self) -> None:
        """The script refuses a refused attribute even after a later commit deletes its file."""
        self.commit(".gitattributes", "* filter=lfs\n")
        attributes_commit = self.head()
        self.git("rm", "--", ".gitattributes")
        self.git("commit", "-m", "Delete attributes")
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "filter"))

    def test_script_refuses_attributes_added_by_merge(self) -> None:
        """The script refuses attributes added by a merge even with log.diffMerges set to off."""
        self.start_merge_with_side_branch()
        self.commit(".gitattributes", "* filter=lfs\n")
        self.git("config", "--local", "log.diffMerges", "off")
        self.assert_attributes_refused((self.head(), ".gitattributes", "filter"))

    def test_script_refuses_attributes_on_side_ref(self) -> None:
        """The script refuses attributes committed on a side ref."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit(".gitattributes", "* filter=lfs\n")
        attributes_commit = self.head()
        self.git("switch", "main")
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "filter"))

    def test_script_refuses_non_regular_attribute_mode(self) -> None:
        """The script refuses an attribute file that is a symlink."""
        self.create_symlink(".gitattributes", "* text")
        self.commit_path(".gitattributes")
        self.assert_attributes_refused((self.head(), ".gitattributes", "mode 120000"))

    def test_script_refuses_oversized_attribute_blob(self) -> None:
        """The script refuses an attribute blob above the byte limit."""
        self.commit(".gitattributes", "#" * (scan_history.MAX_ATTRIBUTE_BYTES + 1))
        self.assert_attributes_refused((self.head(), ".gitattributes", "attribute blob exceeds"))

    def test_script_accepts_attribute_blob_at_byte_limit(self) -> None:
        """An attribute blob of exactly MAX_ATTRIBUTE_BYTES bytes is accepted."""
        limit = scan_history.MAX_ATTRIBUTE_BYTES
        self.commit(".gitattributes", ("#" + " " * 62 + "\n") * (limit // 64))
        self.assertEqual(int(self.git("cat-file", "-s", "HEAD:.gitattributes")), limit)
        self.assert_exit(self.run_script(), 0)

    def test_script_accepts_signed_attributes_with_log_show_signature(self) -> None:
        """A signed allowed attribute change passes even when local Git would print verification text."""
        ssh_keygen = shutil.which("ssh-keygen", path=self.env.get("PATH", ""))
        if ssh_keygen is None:
            self.fail("ssh-keygen is required to exercise signed attribute history")
        key = self.repo / "signing-key"
        self.invoke([ssh_keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        signer = "secret-scan@example.invalid"
        public_key = key.with_suffix(".pub").read_text(encoding="ascii")
        self.write("allowed-signers", f"{signer} {public_key}")
        self.git("config", "--local", "gpg.ssh.allowedSignersFile", str(self.repo / "allowed-signers"))
        self.git("config", "--local", "gpg.format", "ssh")
        self.git("config", "--local", "user.signingkey", str(key))
        self.git("config", "--local", "commit.gpgsign", "true")
        self.git("config", "--local", "log.showSignature", "true")
        self.write(".gitattributes", "* text\n")
        self.git("add", "--", ".gitattributes")
        self.invoke([
            "git", "-c", "user.name=Secret Scan Tests", "-c", f"user.email={signer}",
            "commit", "-m", "Add signed attributes",
        ], check=True)

        # The filter visits len(HISTORY_OPTS) options and leaves Git's local signature setting in effect.
        options = [opt for opt in scan_history.HISTORY_OPTS if opt != "--no-show-signature"]
        raw = self.git("log", *options, "--no-abbrev", "--raw", "-z", "--format=%H", "--ignore-submodules=none",
                       "--", scan_history.ATTRIBUTE_PATHSPEC)
        self.assertIn(f'Good "git" signature for {signer}', raw)
        self.assert_exit(self.run_script(), 0)

    def test_attribute_blob_limit_is_inclusive(self) -> None:
        """The attribute blob count limit accepts the limit and refuses one more blob."""
        self.commit(".gitattributes", "* text\n")
        with mock.patch.object(scan_history, "MAX_ATTRIBUTE_BLOBS", 1):
            self.assertFalse(scan_history.refuse_history_attributes(self.repo, self.env))
            self.commit("sub/.gitattributes", "* -text\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertTrue(scan_history.refuse_history_attributes(self.repo, self.env))
        self.assertIn("::error::", output.getvalue())
        self.assertIn("history exceeds the attribute blob limit (1)", output.getvalue())

    def test_script_scans_with_allowed_attributes(self) -> None:
        """The script scans normally and detects a planted finding when attributes are allowed."""
        self.commit(".gitattributes", "* text eol=lf\n")
        self.assert_exit(self.run_script(), 0)
        self.commit_planted_value()
        self.assert_detected(self.run_script())

    def test_script_reports_finding_after_crlf_normalisation(self) -> None:
        """A CRLF-terminated fixture normalised by text and eol still produces a finding."""
        self.commit(".gitattributes", "* text eol=crlf\n")
        self.commit_planted_value(suffix="\r")
        stored_bytes = int(self.git("cat-file", "-s", "HEAD:settings.txt"))
        self.assertEqual(stored_bytes, (self.repo / "settings.txt").stat().st_size - 1)
        self.assert_detected(self.run_script())
