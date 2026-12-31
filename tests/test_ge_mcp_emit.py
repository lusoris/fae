# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check all runtime output sites and the pinned upstream diagnostic contract."""

from __future__ import annotations

import ast
import contextlib
import errno
import functools
import io
import logging
import re
import sys
import unittest

from tool_loader import ROOT, load_tool

launch = load_tool("tools/ge_mcp/launch.py")
emit = launch.emit
TOOLS = ROOT / "tools" / "ge_mcp"
UPSTREAM = ROOT / ".cache" / "ge-mcp" / "src" / "ge_mcp"
TAG = re.compile(r"\[[A-Z]+\]")
STREAMS = {"stdout", "stderr", "__stdout__", "__stderr__"}
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
DATA_WRITES = {
    ("editor.py", "_copy", "dst"): "Write the captured Lua bytes to a temporary regular file.",
    ("fetch.py", "_publish", "handle"): "Write bounded pin or receipt bytes before atomic replacement.",
}
# os.write is output unless its (file, enclosing function, first argument) is listed here.
DATA_FD_WRITES = {
    ("editor.py", "write_new", "fd"): "Write scene bytes to the unnamed O_TMPFILE descriptor before linking it; "
    "an unbuffered write leaves no flush at close that could hide a write error.",
}
UPSTREAM_SITES = {
    ("server.py", "main"): ast.parse(
        '''print(f"[ge-mcp] {total} tools in {len(registered)} group(s): "
                 + ", ".join(sorted(registered)), file=sys.stderr)'''
    ).body[0].value,
}
LUA_TOKENS = re.compile(
    r"--[^\r\n]*|\"(?:\\[\s\S]|[^\\\"\r\n])*\"|'(?:\\[\s\S]|[^\\'\r\n])*'|"
    r"[A-Za-z_][A-Za-z_0-9]*|\s+|."
)


def owner(node: ast.AST, parents: dict) -> str:
    """Return the closest enclosing function name for an output site."""
    for _ in range(len(parents)):
        node = parents.get(node)
        if node is None:
            break
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node.name
    return "<module>"


def call_sink(node: ast.Call, file: str, parents: dict) -> str | None:
    """Name an unapproved output call, allowing only the recorded file-data writers."""
    fn = node.func
    if isinstance(fn, ast.Name):
        return "print()" if fn.id == "print" else None
    if not isinstance(fn, ast.Attribute):
        return None
    target = ast.unparse(fn.value)
    qualified = f"{target}.{fn.attr}"
    if qualified == "os.write" and node.args:
        if (file, owner(node, parents), ast.unparse(node.args[0])) in DATA_FD_WRITES:
            return None
    if fn.attr in LOG_METHODS or qualified in {"os.write", "json.dump", "builtins.print"}:
        return qualified + "()"
    if target == "traceback" and fn.attr.startswith(("print_", "format_")):
        return qualified + "()"
    if fn.attr in {"write", "writelines"} and (file, owner(node, parents), target) not in DATA_WRITES:
        return qualified + "()"
    return None


def attribute_sink(node: ast.Attribute) -> str | None:
    """Name direct stdio references and writes to the exception hooks."""
    if isinstance(node.value, ast.Name):
        ref = node.value.id
        if ref == "sys" and node.attr in STREAMS:
            return f"sys.{node.attr}"
        if ref in {"sys", "threading"} and node.attr == "excepthook" and isinstance(node.ctx, ast.Store):
            return f"{ref}.excepthook assignment"
    return None


def sink_findings(source: str, file: str) -> list[str]:
    """Inventory output sites outside the single emitter."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    sites = set()
    for node in ast.walk(tree):
        message = None
        if isinstance(node, ast.Call):
            message = call_sink(node, file, parents)
        elif isinstance(node, ast.Attribute):
            message = attribute_sink(node)
        if message is not None:
            sites.add((node.lineno, message))
    return [f"{file}:{line}: output outside emit.py: {message}" for line, message in sorted(sites)]


def lua_findings(source: str, file: str) -> list[str]:
    """Flag any Lua print call whose argument list is not one short string literal."""
    tokens = [match for match in LUA_TOKENS.finditer(source)
              if not match[0].isspace() and not match[0].startswith("--")]
    findings = []
    for index in range(len(tokens) - 1):
        if tokens[index][0] != "print" or tokens[index + 1][0] != "(":
            continue
        args = [token[0] for token in tokens[index + 2:index + 4]]
        if (len(args) != 2 or len(args[0]) < 2 or args[0][0] not in "\"'"
                or args[0][-1] != args[0][0] or args[1] != ")"):
            line = source.count("\n", 0, tokens[index].start()) + 1
            findings.append(f"{file}:{line}: print() must take one string literal")
    return findings


def upstream_print_findings(tree: ast.AST, file: str) -> tuple[set[tuple[str, str]], list[str]]:
    """Match executable upstream prints to the catalogue source shapes."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    seen, findings = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            key = (file, owner(node, parents))
            expected = UPSTREAM_SITES.get(key)
            if key in seen or expected is None or ast.dump(expected) != ast.dump(node):
                findings.append(f"{file}:{node.lineno}: upstream print() has no catalogue pattern")
            seen.add(key)
    return seen, findings


class Census(unittest.TestCase):
    """Make new output sites and changes to the pinned contract explicit."""

    def test_only_emitter_writes_output(self) -> None:
        """Check every Python source beside the emitter.

        File-data writes pass only through DATA_WRITES and DATA_FD_WRITES; the one os.write exemption is
        write_new writing scene bytes to its unnamed O_TMPFILE descriptor ``fd``.
        """
        findings = []
        for path in sorted(TOOLS.glob("*.py")):
            if path.name != "emit.py":
                findings.extend(sink_findings(path.read_text(encoding="utf-8"), path.name))
        self.assertEqual(findings, [])

    def test_census_rejects_planted_sinks(self) -> None:
        """Require exact findings for each of the five planted direct output calls."""
        cases = {
            "print(str(exc), file=sys.stderr)": ("print()", "sys.stderr"),
            'logger.warning("%s", exc)': ("logger.warning()",),
            "sys.stderr.write(text)": ("sys.stderr", "sys.stderr.write()"),
            "os.write(2, data)": ("os.write()",),
            "traceback.print_exc()": ("traceback.print_exc()",),
            "sys.excepthook = hook": ("sys.excepthook assignment",),
            "threading.excepthook = hook": ("threading.excepthook assignment",),
            "json.dump(data, stream)": ("json.dump()",),
            "target.writelines(lines)": ("target.writelines()",),
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(sink_findings(source, "editor.py"),
                                 [f"editor.py:1: output outside emit.py: {item}" for item in expected])

    def test_census_allows_only_the_recorded_descriptor_write(self) -> None:
        """Allow positional os.write only on write_new's fd in editor.py; report non-positional or other writes."""
        allowed = "def write_new(fd, data):\n    os.write(fd, data)\n"
        self.assertEqual(sink_findings(allowed, "editor.py"), [])
        cases = (
            ("editor.py", "def write_new(fd, data):\n    os.write(2, data)\n", ("os.write()",)),
            ("editor.py", "def write_new(fd, data):\n    os.write(1, data)\n", ("os.write()",)),
            ("editor.py", "def write_new(fd, data):\n    os.write(sys.stdout.fileno(), data)\n",
             ("os.write()", "sys.stdout")),
            ("editor.py", "def write_new(fd, data):\n    os.write()\n", ("os.write()",)),
            ("editor.py", "def write_new(fd, data):\n    os.write(fd=2, data=data)\n", ("os.write()",)),
            ("editor.py", "def _copy(fd, data):\n    os.write(fd, data)\n", ("os.write()",)),
            ("fetch.py", "def write_new(fd, data):\n    os.write(fd, data)\n", ("os.write()",)),
            ("editor.py", "def write_new(handle, data):\n    handle.write(data)\n", ("handle.write()",)),
        )
        # bound: eight planted writes.
        for file, source, expected in cases:
            with self.subTest(file=file, source=source):
                self.assertEqual(sink_findings(source, file),
                                 [f"{file}:2: output outside emit.py: {item}" for item in expected])

    def test_lua_output_is_literal(self) -> None:
        """Refuse path interpolation in every editor-side Lua print."""
        findings = []
        for path in sorted((TOOLS / "editor").glob("*.lua")):
            findings.extend(lua_findings(path.read_text(encoding="utf-8"), path.name))
        self.assertEqual(findings, [])

    def test_lua_guard_rejects_planted_interpolations(self) -> None:
        """Detect concatenation, function calls and variables across lines."""
        for argument in ('"marker " .. tostring(filepath)', "tostring(filepath)", "filepath", '"marker", filepath'):
            with self.subTest(argument=argument):
                text = f"-- print(example)\nprint(\n  {argument}\n)\n"
                self.assertEqual(lua_findings(text, "fixture.lua"),
                                 ["fixture.lua:2: print() must take one string literal"])

    def test_pinned_upstream_tags_and_print_sites(self) -> None:
        """Require catalogue coverage for every tag and executable upstream print."""
        if not UPSTREAM.is_dir():
            self.skipTest("pinned upstream source cache is absent at .cache/ge-mcp/src/ge_mcp")
        tags, sites, findings = set(), set(), []
        for path in sorted(UPSTREAM.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and (tag := TAG.match(node.value)):
                    tags.add(tag[0])
            file_sites, errors = upstream_print_findings(tree, path.relative_to(UPSTREAM).as_posix())
            sites.update(file_sites)
            findings.extend(errors)
        self.assertEqual(tags - {"[OK]"}, set(emit.UPSTREAM_ERROR_TAGS))
        self.assertEqual(findings, [])
        self.assertEqual(sites, set(UPSTREAM_SITES))

    def test_stderr_catalogue_covers_pinned_group_names(self) -> None:
        """Tie the tool count pattern's allowed groups to the pinned upstream registry."""
        if not UPSTREAM.is_dir():
            self.skipTest("pinned upstream source cache is absent at .cache/ge-mcp/src/ge_mcp")
        tree = ast.parse((UPSTREAM / "tools/__init__.py").read_text(encoding="utf-8"))
        (groups,) = [node.value for node in tree.body if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == "GROUPS" for target in node.targets)]
        self.assertEqual(set(emit.UPSTREAM_GROUPS), {key.value for key in groups.keys})
        line = f"[ge-mcp] 72 tools in {len(groups.keys)} group(s): " + ", ".join(sorted(emit.UPSTREAM_GROUPS))
        self.assertEqual(emit.UPSTREAM_PRINT.fullmatch(line)[0], line)

    def test_upstream_print_check_refuses_planted_site(self) -> None:
        """Reject an additional upstream print even inside a previously approved function."""
        tree = ast.parse("def main():\n    print(path, file=sys.stderr)\n")
        _, findings = upstream_print_findings(tree, "server.py")
        self.assertEqual(findings, ["server.py:2: upstream print() has no catalogue pattern"])


class Output(unittest.TestCase):
    """Exercise the error contract and its separate masking barrier."""

    def setUp(self) -> None:
        """Use a synthetic lexical POSIX home independent of the test host."""
        from pathlib import PurePosixPath

        self.home = "/srv/team/qa"
        self.mask = functools.partial(launch.mask, home_re=launch.home_pattern(PurePosixPath(self.home)))

    def test_error_discards_plain_strings_and_os_values(self) -> None:
        """A raw string is withheld and an OSError contributes only class and errno."""
        with contextlib.redirect_stderr(io.StringIO()) as output:
            emit.error(f"planted {self.home}/x", self.mask, stderr=True)
            emit.error(OSError(errno.EACCES, "Permission denied", f"{self.home}/x"), self.mask, stderr=True)
        self.assertEqual(output.getvalue(), "diagnostic withheld\nPermissionError (EACCES)\n")

    def test_error_masks_checked_diagnostic_at_sink(self) -> None:
        """The independent masker covers a checked diagnostic containing home text."""
        with contextlib.redirect_stderr(io.StringIO()) as output:
            emit.error(launch.LaunchError(f"checked {self.home}/x"), self.mask, stderr=True)
        self.assertEqual(output.getvalue(), "checked ~/x\n")

    def test_log_metadata_and_multiple_handlers(self) -> None:
        """Withhold unapproved log metadata and keep one stable message across handlers."""
        left, right = io.StringIO(), io.StringIO()
        record = logging.LogRecord("/outside-home", logging.DEBUG, __file__, 1, "%s",
                                   (PermissionError(errno.EACCES, "raw", "/outside-home"),), None)
        sanitizer = emit.MaskLog(self.mask)
        for stream in (left, right):
            handler = logging.StreamHandler(stream)
            handler.addFilter(sanitizer)
            handler.handle(record)
        self.assertEqual(left.getvalue(), "DEBUG log: PermissionError (EACCES)\n")
        self.assertEqual(right.getvalue(), left.getvalue())
        record = logging.LogRecord("fixture", logging.INFO, __file__, 1, "raw message", (), None)
        record.stack_info = "/outside-home"
        sanitizer.filter(record)
        self.assertEqual(record.msg, "INFO fixture: message withheld")

    def test_untagged_upstream_error_uses_catalogue(self) -> None:
        """Classify a known untagged upstream error without exposing its path."""
        value = "Scene file not found on disk: /outside-home/map.i3d"
        text = emit.tool_result(value, self.mask, "i3d_query", launch.ALLOW)
        self.assertEqual(text, "bullshift launcher tool i3d_query: upstream reported an error (details withheld)")
        self.assertEqual(emit.is_tool_refusal(text), True)

    def test_stderr_only_allows_the_pinned_print_shape(self) -> None:
        """Allow print fragments for the tool count line and reject appended or partial text."""
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream), emit.upstream_stderr(self.mask):
            print("[ge-mcp] 2 tools in 2 group(s): core, nodes", file=sys.stderr)
            print(f"[ge-mcp] 2 tools in 2 group(s): core, nodes {self.home}/x", file=sys.stderr)
            print("[ge-mcp] 1 tools in 1 group(s): private", file=sys.stderr)
            sys.stderr.write("partial")
        self.assertEqual(stream.getvalue(), "[ge-mcp] 2 tools in 2 group(s): core, nodes\n"
                         + "upstream stderr line withheld\n" * 3)
