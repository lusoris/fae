# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/ge_mcp/fetch.py, tools/ge_mcp/probe.py and .mcp.json without network or mcp.

Every git and uv call goes through a scripted fake runner that records
argv, cwd and timeout; a fake checkout and pin live in a temporary repo
root. The probe session runs against fake mcp client objects. The only
real subprocess calls are skip-guarded git runs: ``git --version``, a local
upstream in the line-ending class, and read-only queries on the real
upstream checkout for the pin byte-identity test.

Classes: positive (clean checkouts pass, commands run in order with the
hash flags, a clean listing passes), negative (drift, dirty pins, failed
clones, foreign programs, git failures, timeouts, off-list tools and bad
arguments are refused), boundary (NUL edges, name caps, timeouts, venv
reuse, the committed .mcp.json shape).
"""

from __future__ import annotations

import ast
import asyncio
import builtins
import contextlib
import errno
import functools
import hashlib
import inspect
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from tool_loader import ROOT, load_tool

fetch = load_tool("tools/ge_mcp/fetch.py")
probe = load_tool("tools/ge_mcp/probe.py")
pinlib = fetch.pinlib

EXC_GROUP = getattr(builtins, "ExceptionGroup", None)
BASE_EXC_GROUP = getattr(builtins, "BaseExceptionGroup", None)
if EXC_GROUP is None or BASE_EXC_GROUP is None:
    try:
        from exceptiongroup import BaseExceptionGroup as BASE_EXC_GROUP
        from exceptiongroup import ExceptionGroup as EXC_GROUP
    except ImportError:
        EXC_GROUP = BASE_EXC_GROUP = None

COMMIT = "ab" * 20
OTHER = "cd" * 20
FILES = {"LICENSE": "MIT fixture\n", "ge_mcp/__init__.py": "", "ge_mcp/tools/core.py": "def ping_editor():\n    return 1\n"}
ALLOW = sorted(probe.launch.ALLOW)


class FakeRunner:
    """Answer commands by longest matching argv prefix; record (argv, cwd, timeout)."""

    def __init__(self, answers: dict) -> None:
        """Keep the scripted answers, keyed by argv prefix."""
        self.answers = answers
        self.calls: list[tuple[list[str], pathlib.Path, float]] = []

    def __call__(self, argv, cwd, timeout):
        """Record the call and return the answer of the longest matching prefix, else rc 0."""
        self.calls.append((list(argv), cwd, timeout))
        for size in range(len(argv), 0, -1):
            answer = self.answers.get(tuple(argv[:size]))
            if answer is not None:
                return answer(argv) if callable(answer) else answer
        return (0, "", "")

    def heads(self, words: int = 3) -> list[str]:
        """Return the first ``words`` words of every recorded command."""
        return [" ".join(argv[:words]) for argv, _, _ in self.calls]


def write_files(base: pathlib.Path) -> None:
    """Write the fixture files under ``base``."""
    for rel, body in FILES.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))


def make_pin(checkout: pathlib.Path) -> dict:
    """Build the pin the fixture checkout matches."""
    files = {}
    for rel in sorted(FILES):
        files[rel] = {"sha256": pinlib.sha256_file(checkout / rel), "size": (checkout / rel).stat().st_size}
    return {
        "schema": 1, "name": "ge-mcp", "repo": "https://example.invalid/ge-mcp.git", "tag": "v0.0.1",
        "commit": COMMIT, "license": {"spdx": "MIT", "file": "LICENSE", "sha256": files["LICENSE"]["sha256"]},
        "reviewed": "2026-11-30", "files": files,
    }


def listing(names) -> str:
    """Render names as git ls-files -z output."""
    return "".join(f"{name}\0" for name in names)


def blob_sha1(data: bytes) -> str:
    """Return git's sha1 blob id of ``data``."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_listing(names=None) -> str:
    """Render git ls-tree -r -z output for the committed FILES bytes (or ``names`` of them)."""
    chosen = sorted(FILES) if names is None else names
    return "".join(f"100644 blob {blob_sha1(FILES[rel].encode('utf-8'))}\t{rel}\0" for rel in chosen)


def require_subprocess_imports(nodes: tuple[ast.AST, ...]) -> None:
    """Require a visible subprocess binding for the environment guard."""
    for node in nodes:
        if (isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "subprocess"
                and not (node.level == 0 and node.module == "subprocess"
                         and [(name.name, name.asname) for name in node.names] == [("TimeoutExpired", None)])):
            raise AssertionError(f"line {node.lineno}: subprocess must be imported as 'import subprocess'")
        if isinstance(node, ast.Import) and any(
            name.name.split(".")[0] == "subprocess" and (name.name != "subprocess" or name.asname is not None)
            for name in node.names
        ):
            raise AssertionError(f"line {node.lineno}: subprocess must be imported as 'import subprocess'")


def require_direct_subprocess(nodes: tuple[ast.AST, ...], calls: dict, attributes: dict) -> None:
    """Reject uses of the subprocess module that could hide a call from the env guard."""
    for node in nodes:
        if not (isinstance(node, ast.Name) and node.id == "subprocess" and isinstance(node.ctx, ast.Load)):
            continue
        member = attributes.get(node)
        if member not in calls:
            name = "subprocess" if member is None else f"subprocess.{member.attr}"
            raise AssertionError(f"line {node.lineno}: {name} must be called directly")


def implicit_subprocess_environments(source: str) -> list[int]:
    """Require direct subprocess calls and return call lines missing an explicit env."""
    nodes = tuple(ast.walk(ast.parse(source)))
    require_subprocess_imports(nodes)
    calls = {node.func: node for node in nodes if isinstance(node, ast.Call)}
    attributes = {node.value: node for node in nodes if isinstance(node, ast.Attribute)}
    require_direct_subprocess(nodes, calls, attributes)
    spawn_methods = {"run", "Popen", "call", "check_call", "check_output"}
    spawners = (
        node for node in nodes if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
        and node.value.id == "subprocess" and node.attr in spawn_methods
    )
    missing_env = []
    for spawner in spawners:
        call = calls[spawner]
        if all(keyword.arg != "env" for keyword in call.keywords):
            missing_env.append(call.lineno)
    return sorted(missing_env)


# Literal identifiers, numeric fields and checked pin names are scoped to
# their producer. Checked diagnostics only compose text from those sources.
DIAGNOSTIC_VALUES = {
    "editor.py": {
        "_home_refusal": ("error",),  # Fixed home rule and an optional numeric wait.
        "_open_regular": ("name", "pinlib.error_kind(exc)"),  # LOG_NAME or VDF_NAME.
        "_prepare_unit": ("UNIT",),
        "_start_command": ("args.wait",),
        "_wait_seconds": ("WAIT_TYPE_ERROR",),
        "appdata_from_env": ("exc.diagnostic",),  # Checked launcher AppData refusal.
        "armed_lines": ("MAX_CHUNKS * CHUNK",),
        "cmd_install": ("POLLER_REL", "exc.diagnostic", "copied", "pinlib.error_kind(exc)"),
        "cmd_start": ("args.wait", "UNIT", "rc", "LOG_NAME", "_failure_detail(exc)", "outcome"),  # Checked stop result.
        "dispatch": ("args.wait",),
        "bullshift_scene": ("pinlib.error_kind(exc)",),
        "last_armed_line": ("LOG_NAME", "pinlib.error_kind(exc)"),
        "main": ("_command_failure(exc, args.command)", "exc.diagnostic()"),  # Checked failure or SIGTERM outcome.
        "proton_path": ("PROTON_NOT_FOUND", "ignored"),
        "query_budget": ("preparation_wait",),
        "require_systemd": ("LAUNCHER", "rc", "MIN_SYSTEMD"),  # Fixed launcher name, exit status, minimum version.
        "scene_folder": ("rel", "pinlib.error_kind(exc)"),  # A SCENE_DIR prefix and the checked OS failure.
        "scene_stem": ("stem",),  # Matched SCENE_STEM: 1 to 64 ASCII letters, digits, _ and -.
        "stop_unit": ("rc", "UNIT"),
        "systemctl": ("fetch.command_label(argv)",),  # Fixed program/subcommand labels.
        "unit_argv": ("key",),  # Literal host-path field name.
        "unit_state": ("rc",),
        "wait_armed": ("ARMED", "wait_s", "UNIT", "LOG_NAME"),
        # SCENE_STEM-checked name plus .i3d and the checked OS failure kind.
        "_link_scene_output": ("name", "pinlib.error_kind(exc)"),
        # Fixed folder-check texts (module constants, no input) and the checked OS failure kind.
        "_check_scene_folder": (
            "UNCHECKED_AFTER", "UNCHECKED_BEFORE", "pinlib.error_kind(exc)", "MOVED_AFTER_LINK", "MOVED_FOLDER",
        ),
        # SCENE_STEM-checked name plus .i3d, the checked OS failure kind, and fixed NO_TMPFILE and
        # CLOSE_AFTER_LINK texts (module constants, no input).
        "write_new": ("name", "pinlib.error_kind(exc)", "NO_TMPFILE", "CLOSE_AFTER_LINK"),
    },
    "launch.py": {
        "SnapshotFinder.__init__": ("rel",),  # Validated pin key.
        "_ToolAdmission.reserve": ("TOOL_BUSY",),
        "_win_oserror": ("fallback",),
        "get_prompt": (),
        "masking_server.MaskingServer.get_prompt": ("emit_error(emit.Message.NO_PROMPTS, functools.partial(mask, home_re=home_re))",),
        "masking_server.MaskingServer.read_resource": ("emit_error(emit.Message.NO_RESOURCES, functools.partial(mask, home_re=home_re))",),
        "_acquire": ("wait_s",),
        "_guarded.wrapper": ("pinlib.error_kind(exc)",),
        "_import_group": ("pinlib.error_kind(exc)",),
        "_mailbox_entry": ("errno.EINVAL",),
        "_mcp_server": ("VENV_REQUIRED", "pinlib.error_kind(exc)", "exc.diagnostic"),  # Checked lock wait.
        "_pinned_bytes": ("rel", "kind", "pinlib.error_kind(exc)"),  # Validated pin key or literal, and fixed label.
        "_print_failure": ("line",),  # Checked startup diagnostics and masked exception-hook output.
        "helper_snapshot": ("HELPERS_REL",),
        "main": ("error",),  # Fixed home startup rule.
        "masked.wrapper": (
            "exc",  # The emitter reads only the checked diagnostic or the exception kind.
        ),
        "masking_server.MaskingServer.call_tool": ("emit_error(emit.Message.UNKNOWN_TOOL, mask_text)", "failure"),
        "register": ("len(extra)", "len(missing)"),
        "requirements_bytes": ("pinlib.error_kind(exc)",),
        "upstream_bridge": ("pinlib.error_kind(exc)",),
    },
    "probe.py": {
        "_finite_float": ("NONFINITE_ERR",),
        "_mcp_client": ("fetch.pinlib.error_kind(exc)",),
        "_reject_constant": ("NONFINITE_ERR",),
        "main": ("error", "launch.mask(exc.diagnostic, home_re)"),  # Fixed home and checked usage rules.
    },
    "pinlib.py": {
        "_check_file": ("rel", "size", "want.get('size')", "error_kind(exc)"),  # Validated key and integer size.
        "_pin_files": ("MAX_ENTRIES", "rel"),  # Name has passed the ASCII and component checks.
        "extra_entries": ("MAX_ENTRIES",),
        "extra_entries.refuse": ("error_kind(exc)",),
        "load_pin": ("MAX_PIN_BYTES", "error_kind(exc)"),
        "open_regular": ("errno.EINVAL", "errno.ENOTSUP"),
        "sha256_file": ("errno.EINVAL",),
        "open_windows_fd": ("label", "errno.EINVAL"),  # The two fixed Win32 open labels.
        "verify_tree": ("rel", "len(extra)"),  # The license name is already in the validated file list.
    },
    "fetch.py": {
        "_blob_conversion": ("pinlib.error_kind(exc)",),
        "_call": ("command_label(argv)",),
        "_output": ("command_label(argv)", "rc"),
        "_publish": ("pinlib.error_kind(exc)", "pinlib.error_kind(cleanup_exc)"),
        "subprocess_run": ("command_label(argv)",),
        "_read_metadata": ("MAX_METADATA_BYTES",),
        "_read_repair_journal": ("pinlib.error_kind(exc)",),
        "_venv_sync_lock": ("exc.diagnostic", "pinlib.error_kind(exc)"),  # Checked lock wait.
        "_write_repair_journal": ("MAX_METADATA_BYTES",),
        "build_pin": ("len(staged)", "len(dropped)", "pinlib.error_kind(exc)"),
        "byte_policy": ("MAX_METADATA_BYTES", "pinlib.error_kind(exc)"),
        "clone_fresh": ("pinlib.error_kind(exc)", "exc.diagnostic", "detail"),  # Checked failure and cleanup errno.
        "cmd_pin": ("pinlib.MAX_PIN_BYTES", "exc.diagnostic"),  # Checked pin metadata refusal.
        "git_local_env_vars": ("done.returncode", "pinlib.error_kind(exc)"),
        "guarded": ("what", "timeout", "pinlib.error_kind(exc)"),  # Fixed command label and numeric deadline.
        "main": ("command", "_failure_detail(exc)"),  # Literal subcommand choices and checked failure.
        "read_pin": ("exc.diagnostic",),  # Checked pin read or metadata refusal.
        "refuse_linked_venv": ("pinlib.error_kind(exc)",),
        "_discard_venv": ("pinlib.error_kind(exc)",),  # Checked venv removal failure.
        "refuse_local_edits": ("len(changed)",),
        "rematerialize": ("len(paths)",),
        "update_existing": ("_failure_detail(exc)", "pinlib.error_kind(cleanup)"),
        "verify": ("len(missing)", "len(extra)", "exc.diagnostic"),  # Checked pin verification refusal.
    },
}

DIAGNOSTIC_CLASSES = {
    "DiagnosticError", "PinError", "EditorError", "FetchError", "CheckoutConversions",
    "LaunchError", "LockBusy", "ProbeError", "ToolFailure",
}
DIAGNOSTIC_CONSTANTS = {
    "editor.py": {"PROTON_NOT_FOUND", "MOVED_FOLDER", "MOVED_AFTER_LINK"},
    "launch.py": {"TOOL_BUSY", "VENV_REQUIRED"},
    "probe.py": {"NONFINITE_ERR"},
}


def diagnostic_classes(tree: ast.AST) -> set[str]:
    """Find checked error subclasses even when this file defines a new one."""
    classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    names = set(DIAGNOSTIC_CLASSES)
    for _ in range(len(classes)):
        expanded = {node.name for node in classes
                    if any(ast.unparse(base).rsplit(".", 1)[-1] in names for base in node.bases)}
        if expanded <= names:
            break
        names.update(expanded)
    return names


def bare_checked_raise(node: ast.AST, classes: set[str], constants: set[str]) -> bool:
    """Reject an indirect diagnostic unless it is an explicitly approved module constant."""
    if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call) or not node.exc.args:
        return False
    if ast.unparse(node.exc.func).rsplit(".", 1)[-1] not in classes:
        return False
    value = node.exc.args[0]
    if isinstance(value, ast.Name):
        return value.id not in constants
    if isinstance(value, ast.Call):
        return not isinstance(value.func, ast.Attribute) or value.func.attr != "format"
    return isinstance(value, (ast.Attribute, ast.Subscript))


def argparse_findings(source: str) -> list[str]:
    """Report each argparse exit message that can reflect untrusted arguments."""
    findings = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != "exit":
            continue
        messages = node.args[1:2] + [item.value for item in node.keywords if item.arg == "message"]
        for message in messages:
            if not isinstance(message, ast.Constant) or not isinstance(message.value, (str, type(None))):
                findings.append(f"line {node.lineno}: nonliteral argparse exit message")
    return findings


def diagnostic_messages(tree: ast.AST):
    """Yield the tracked diagnostic builders and the functions that contain them."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        for message in message_arguments(node):
            owner = node
            names = []
            for _ in range(len(parents)):
                owner = parents.get(owner)
                if owner is None:
                    break
                if isinstance(owner, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.append(owner.name)
            yield ".".join(reversed(names)), message


def message_arguments(node: ast.AST) -> tuple:
    """Collect constructor messages, literal error fields and stderr print arguments."""
    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        return tuple(node.exc.args[:1])
    if isinstance(node, ast.Dict):
        return tuple(value for key, value in zip(node.keys, node.values)
                     if isinstance(key, ast.Constant) and key.value == "error")
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print"
            and any(key.arg == "file" and ast.unparse(key.value) == "sys.stderr" for key in node.keywords)):
        return tuple(node.args)
    return ()


def diagnostic_parts(message: ast.expr):
    """Walk message formatting iteratively and yield expressions that need explicit approval."""
    pending = [message]
    for _ in range(sum(1 for _ in ast.walk(message))):
        if not pending:
            break
        node = pending.pop()
        if isinstance(node, ast.Constant):
            continue
        if isinstance(node, ast.JoinedStr):
            pending.extend(reversed(node.values))
        elif isinstance(node, ast.FormattedValue):
            yield node.value
            if node.format_spec is not None:
                pending.append(node.format_spec)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            pending.extend(reversed((node.left, node.right)))
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "format":
            pending.extend(reversed((node.func.value, *node.args, *(key.value for key in node.keywords))))
        elif isinstance(node, (ast.Tuple, ast.List)):
            pending.extend(reversed(node.elts))
        elif isinstance(node, ast.Dict):
            pending.extend(reversed(node.values))
        else:
            yield node


def diagnostic_findings(source: str, approved: dict[str, tuple[str, ...]], constants=frozenset()) -> list[str]:
    """Report each diagnostic expression missing from its function's source allow-list."""
    tree = ast.parse(source)
    classes = diagnostic_classes(tree)
    bare = {node.exc.args[0] for node in ast.walk(tree) if bare_checked_raise(node, classes, constants)}
    findings = []
    for owner, message in diagnostic_messages(tree):
        if message in bare:
            segment = ast.get_source_segment(source, message)
            findings.append(f"line {message.lineno}: indirect checked diagnostic {segment}")
            continue
        allowed = approved.get(owner, ())
        for node in diagnostic_parts(message):
            segment = ast.get_source_segment(source, node)
            if segment not in allowed:
                findings.append(f"line {node.lineno}: unapproved diagnostic value {segment}")
    return sorted(findings)


class DiagnosticSources(unittest.TestCase):
    """Source checks for locally constructed diagnostic messages."""

    def test_diagnostics_use_only_approved_values(self) -> None:
        """Check each raise, JSON error field and stderr print in the five entry modules."""
        for name in ("editor.py", "launch.py", "probe.py", "pinlib.py", "fetch.py"):
            approved = DIAGNOSTIC_VALUES[name]
            source = (ROOT / "tools" / "ge_mcp" / name).read_text(encoding="utf-8")
            with self.subTest(file=name):
                self.assertEqual(diagnostic_findings(source, approved, DIAGNOSTIC_CONSTANTS.get(name, set())), [])

    def test_diagnostic_guard_refuses_planted_values(self) -> None:
        """Reject path-bearing expressions across message styles and diagnostic surfaces."""
        cases = (
            ('raise EditorError(f"cannot read {path}")', "path"),
                        ('print(f"command failed {err}", file=sys.stderr)', "err"),
            ('raise LaunchError("could not open %s" % path)', "path"),
            ('raise FetchError("could not open {}".format(path))', "path"),
            ('report = {"error": "could not open " + path}', "path"),
        )
        for source, value in cases:
            with self.subTest(source=source):
                self.assertEqual(diagnostic_findings(source, {}), [f"line 1: unapproved diagnostic value {value}"])

    def test_checked_raise_rejects_indirect_arguments_even_if_approved(self) -> None:
        """Keep diagnostic literals at checked raise sites, including new subclasses."""
        for expression in ("message", "exc.diagnostic", "format_message()", "values[0]"):
            with self.subTest(expression=expression):
                source = f"class LocalError(PinError): pass\nraise LocalError({expression})"
                self.assertEqual(diagnostic_findings(source, {"": (expression,)}),
                                 [f"line 2: indirect checked diagnostic {expression}"])

    def test_argparse_exit_uses_fixed_message(self) -> None:
        """Check each argparse wrapper for computed exit text and prove a planted use fails."""
        for name in ("editor.py", "fetch.py", "probe.py"):
            with self.subTest(name=name):
                self.assertEqual(argparse_findings((ROOT / "tools/ge_mcp" / name).read_text(encoding="utf-8")), [])
        self.assertEqual(argparse_findings("self.exit(2, message)"), ["line 1: nonliteral argparse exit message"])
        self.assertEqual(argparse_findings("self.exit(2, message='fixed')"), [])



class Fixture(unittest.TestCase):
    """A temporary repo root holding a pin, a lock and a fake upstream checkout."""

    def setUp(self) -> None:
        """Build the repo root with the fake checkout, its pin and a lock file."""
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name).resolve()
        self.checkout = fetch.checkout_dir(self.root)
        write_files(self.checkout)
        (self.checkout / ".git").mkdir()
        self.pin = make_pin(self.checkout)
        (self.root / "tools" / "ge_mcp").mkdir(parents=True)
        self.pin_file = self.root / "tools" / "ge_mcp" / "pin.json"
        self.pin_file.write_bytes((json.dumps(self.pin, indent=2) + "\n").encode("utf-8"))
        (self.root / "tools" / "ge_mcp" / "requirements.txt").write_text("# lock\n", encoding="utf-8")

    def tearDown(self) -> None:
        """Remove the temporary folder."""
        self.tmp.cleanup()

    def runner(self, head: str = COMMIT, names=None, extra: dict | None = None) -> FakeRunner:
        """Return a fake runner whose git answers report ``head`` and ``names``."""
        answers = {
            ("git", "rev-parse", "HEAD"): (0, head + "\n", ""),
            ("git", "rev-parse", "--show-toplevel"): (0, str(self.checkout) + "\n", ""),
            ("git", "ls-files", "-z"): (0, listing(sorted(FILES) if names is None else names), ""),
            ("git", "ls-files", "--eol", "-z"): (
                0, listing(f"i/lf w/crlf attr/text\t{rel}" for rel in FILES
                           if (self.checkout / rel).is_file() and b"\r\n" in (self.checkout / rel).read_bytes()), ""
            ),
            ("git", "ls-tree"): (0, tree_listing(), ""),
            ("git", "config", "--bool"): (0, "true\n", ""),
            ("git", "config", "--type=bool-or-str"): (0, "true\n", ""),
            ("git", "config", "--default=native"): (0, "native\n", ""),
            ("git", "check-attr"): lambda argv: (0, listing([argv[-1], "text", "set",
                                                           argv[-1], "eol", "unspecified"]), ""),
            ("git", "check-attr", "-z", "--all"): lambda argv: (0, listing(
                field for attr in ("text", "eol", "ident", "filter", "working-tree-encoding", "crlf")
                for field in (argv[-1], attr, "unset")
            ), ""),
        }
        for body in FILES.values():
            data = body.encode("utf-8")
            answers[("git", "cat-file", "blob", blob_sha1(data))] = (0, data, "")
        answers.update(extra or {})
        return FakeRunner(answers)

    def make_venv(self, python: bool = True, cfg: bool = True) -> None:
        """Create the venv folder with its interpreter and/or pyvenv.cfg."""
        venv = fetch.venv_dir(self.root)
        venv.mkdir(parents=True, exist_ok=True)
        if python:
            fetch.venv_python(self.root).parent.mkdir(parents=True, exist_ok=True)
            fetch.venv_python(self.root).write_bytes(b"")
        if cfg:
            (venv / "pyvenv.cfg").write_text("home = /x\n", encoding="utf-8")

    def cache_entries(self) -> list[str]:
        """Return the names in .cache/ge-mcp."""
        return sorted(entry.name for entry in self.checkout.parent.iterdir())


class Positive(Fixture):
    def test_verify_passes(self) -> None:
        """A checkout that matches the pin passes."""
        fetch.verify(self.checkout, self.pin, self.runner())

    def test_build_pin_order_and_bytes(self) -> None:
        """build_pin writes the keys in order and reproduces the committed bytes."""
        built = fetch.build_pin(self.checkout, self.pin, "v0.0.1", COMMIT, "2026-11-30", self.runner())
        self.assertEqual(list(built), ["schema", "name", "repo", "tag", "commit", "license", "reviewed", "files"])
        self.assertEqual(json.dumps(built, indent=2) + "\n", self.pin_file.read_text(encoding="utf-8"))

    def test_cmd_fetch_fresh_order_and_flags(self) -> None:
        """A fresh fetch clones, checks out the pin, verifies, builds the venv and syncs it with hashes only."""
        clone_into = self.root / "seed"
        self.checkout.rename(clone_into)
        targets = []
        observed_locks = []

        def clone(argv):
            """Stand in for git clone: fill the empty clone target with the seed checkout."""
            target = pathlib.Path(argv[-1])
            targets.append((target, target.is_dir() and not any(target.iterdir()), self.checkout.exists()))
            target.rmdir()
            clone_into.rename(target)
            return (0, "", "")

        def sync(argv):
            """Record the exact lock snapshot sent to uv."""
            observed_locks.append(pathlib.Path(argv[-1]).read_bytes())
            return (0, "", "")

        run = self.runner(extra={("git", "clone"): clone, ("uv", "pip", "sync"): sync})
        fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads(), ["git clone --no-checkout", "git config core.autocrlf"]
                         + ["git check-attr -z"] * len(FILES)
                         + ["git checkout --detach", "git rev-parse HEAD", "git ls-files -z",
                            "uv venv --no-clear", "uv pip sync"])
        self.assertEqual(run.calls[-2][0], ["uv", "venv", "--no-clear", str(fetch.venv_dir(self.root))])
        [(target, empty, src_existed)] = targets
        self.assertEqual((target.parent, empty, src_existed), (self.checkout.parent, True, False))
        self.assertTrue(target.name.startswith(fetch.PARTIAL_PREFIX))
        self.assertEqual(self.cache_entries(), [probe.launch.SYNC_RECEIPT, "src", probe.launch.SYNC_LOCK])
        lock = self.root / "tools" / "ge_mcp" / "requirements.txt"
        self.assertEqual(
            run.calls[-1][0][:-1],
            ["uv", "pip", "sync", "--python", str(fetch.venv_python(self.root)),
             "--require-hashes", "--only-binary", ":all:"],
        )
        self.assertEqual(observed_locks, [lock.read_bytes()])
        self.assertFalse(pathlib.Path(run.calls[-1][0][-1]).exists())
        self.assertNotIn("uv pip install", run.heads())
        self.assertEqual(run.calls[1][0], ["git", "config", "core.autocrlf", "false"])
        self.assertEqual([argv[-1] for argv, _, _ in run.calls[2:2 + len(FILES)]], sorted(FILES))
        self.assertEqual(run.calls[2 + len(FILES)][0][-1], COMMIT)
        attributes = self.checkout / ".git" / "info" / "attributes"
        self.assertEqual(attributes.read_bytes(), fetch.BYTE_POLICY_BLOCK)

    def test_fresh_fetch_retires_a_stale_repair_journal_under_the_cache_lock(self) -> None:
        """A journal left for an earlier commit is gone once the verified replacement checkout is published."""
        clone_into = self.root / "seed"
        self.checkout.rename(clone_into)
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        journal.write_bytes(b'{"LICENSE": "' + b"a" * 40 + b'"}\n')
        held = []

        def clone(argv):
            """Stand in for git clone; the journal must still wait."""
            held.append(journal.is_file())
            target = pathlib.Path(argv[-1])
            target.rmdir()
            clone_into.rename(target)
            return (0, "", "")

        real_rename = os.rename

        def rename(source, target):
            """Record whether the cache lock is held and the journal is already gone at publication."""
            if pathlib.Path(target) == self.checkout:
                try:
                    with probe.launch.exclusive_lock(self.checkout.parent / probe.launch.SYNC_LOCK, 0):
                        held.append(False)
                except probe.launch.LockBusy:
                    held.append(True)
                held.append(journal.is_file())
            real_rename(source, target)

        with mock.patch.object(fetch.os, "rename", rename):
            fetch.cmd_fetch(self.root, self.runner(extra={("git", "clone"): clone}))
        self.assertEqual(held, [True, True, False])
        self.assertFalse(journal.exists())
        self.assertTrue(self.checkout.is_dir())

    def _raced_fetch(self, publish: Callable) -> bytes:
        """Fetch while another fetch publishes the checkout and leaves a journal; return the journal bytes."""
        clone_into = self.root / "seed"
        self.checkout.rename(clone_into)
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        content = b'{"LICENSE": "' + b"b" * 40 + b'"}\n'

        def clone(argv):
            """Stand in for git clone; meanwhile another fetch publishes and leaves a journal."""
            target = pathlib.Path(argv[-1])
            target.rmdir()
            clone_into.rename(target)
            publish()
            journal.write_bytes(content)
            return (0, "", "")

        with self.assertRaises(fetch.FetchError) as raised:
            fetch.cmd_fetch(self.root, self.runner(extra={("git", "clone"): clone}))
        self.assertEqual(raised.exception.diagnostic, "another fetch published the checkout first; run fetch again")
        self.assertEqual(journal.read_bytes(), content)
        self.assertEqual([p.name for p in self.checkout.parent.iterdir() if p.name.startswith(fetch.PARTIAL_PREFIX)], [])
        return content

    def test_fresh_fetch_refuses_a_checkout_another_fetch_published(self) -> None:
        """The other fetch's checkout and its journal survive; this fetch publishes nothing."""
        def publish():
            """Place the other fetch's folder with a marker file."""
            self.checkout.mkdir()
            (self.checkout / "other").write_bytes(b"theirs")

        self._raced_fetch(publish)
        self.assertEqual([p.name for p in self.checkout.iterdir()], ["other"])
        self.assertEqual((self.checkout / "other").read_bytes(), b"theirs")

    def test_fresh_fetch_refuses_an_empty_folder_at_the_checkout(self) -> None:
        """An empty folder would accept the rename on POSIX; the recheck refuses it first."""
        self._raced_fetch(self.checkout.mkdir)
        self.assertEqual(list(self.checkout.iterdir()), [])

    @unittest.skipUnless(hasattr(os, "symlink"), "requires symlinks")
    def test_fresh_fetch_refuses_a_dangling_symlink_at_the_checkout(self) -> None:
        """A dangling link is not found by exists(); lexists() refuses it."""
        self._raced_fetch(lambda: self.checkout.symlink_to(self.root / "nowhere"))
        self.assertTrue(self.checkout.is_symlink())

    def _stale_journal_and_seeded_clone(self):
        """Move the verified checkout aside, leave a stale journal, return (journal, clone callback filling the target)."""
        clone_into = self.root / "seed"
        self.checkout.rename(clone_into)
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        journal.write_bytes(b'{"LICENSE": "' + b"a" * 40 + b'"}\n')

        def clone(argv):
            """Fill the clone target with the verified seed checkout."""
            target = pathlib.Path(argv[-1])
            target.rmdir()
            clone_into.rename(target)
            return (0, "", "")

        return journal, clone

    def _assert_publish_failure(self, clone, failure: OSError) -> None:
        """Run the fetch, assert the publish-step error for failure, no checkout and no partial folder."""
        with self.assertRaises(fetch.FetchError) as raised:
            fetch.cmd_fetch(self.root, self.runner(extra={("git", "clone"): clone}))
        self.assertEqual(raised.exception.diagnostic,
                         f"cannot publish the finished clone: {fetch.pinlib.error_kind(failure)}")
        self.assertFalse(os.path.lexists(self.checkout))
        self.assertEqual([p.name for p in self.checkout.parent.iterdir() if p.name.startswith(fetch.PARTIAL_PREFIX)], [])

    def test_failed_fresh_clone_keeps_the_journal_and_publishes_nothing(self) -> None:
        """A clone that fails verification retires nothing: the journal stays for the next attempt."""
        journal, clone = self._stale_journal_and_seeded_clone()
        run = self.runner(head="f" * 40, extra={("git", "clone"): clone})
        with self.assertRaisesRegex(fetch.FetchError, "checkout HEAD differs from the pinned commit"):
            fetch.cmd_fetch(self.root, run)
        self.assertTrue(journal.is_file())
        self.assertFalse(self.checkout.exists())

    def test_failed_publish_rename_retires_the_journal_and_publishes_nothing(self) -> None:
        """When the publishing rename fails the journal is already retired, nothing is published, no partial remains."""
        journal, clone = self._stale_journal_and_seeded_clone()
        real_rename = os.rename
        failure = OSError(errno.EXDEV, "cross-device link")

        def rename(source, target):
            """Fail the publish call only; pass every other rename through."""
            if pathlib.Path(target) == self.checkout:
                raise failure
            real_rename(source, target)

        with mock.patch.object(fetch.os, "rename", rename):
            self._assert_publish_failure(clone, failure)
        self.assertFalse(journal.exists())

    def test_failed_journal_removal_keeps_the_journal_and_publishes_nothing(self) -> None:
        """When retiring the journal fails the journal stays, no publish rename runs, no partial remains."""
        journal, clone = self._stale_journal_and_seeded_clone()
        content = journal.read_bytes()
        real_unlink = pathlib.Path.unlink
        failure = PermissionError(errno.EACCES, "permission denied")

        def unlink(path, *args, **kwargs):
            """Fail the journal removal only; pass every other unlink through."""
            if path == journal:
                raise failure
            return real_unlink(path, *args, **kwargs)

        real_rename = os.rename
        renamed_to_checkout = []

        def rename(source, target):
            """Record any publish call, then pass it through."""
            if pathlib.Path(target) == self.checkout:
                renamed_to_checkout.append(source)
            real_rename(source, target)

        with mock.patch.object(fetch.Path, "unlink", unlink), mock.patch.object(fetch.os, "rename", rename):
            self._assert_publish_failure(clone, failure)
        self.assertEqual(journal.read_bytes(), content)
        self.assertEqual(renamed_to_checkout, [])

    def test_resuming_an_existing_checkout_keeps_its_journal_until_repaired(self) -> None:
        """An existing checkout never loses its journal to the fresh-clone path; a mismatching journal is refused in place."""
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        journal.write_bytes(b'{"LICENSE": "' + b"a" * 40 + b'"}\n')
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        with self.assertRaisesRegex(fetch.FetchError, "checkout repair journal does not match the current committed blobs"):
            fetch.cmd_fetch(self.root, run)
        self.assertTrue(journal.is_file())
        self.assertNotIn("git clone --no-checkout", run.heads())

    def test_cmd_fetch_existing_checkout_and_venv(self) -> None:
        """An existing checkout that is its own repository is fetched, not cloned, and a complete venv is synced."""
        self.make_venv()
        self.write_receipt()
        run = self.runner()
        fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads(), ["git rev-parse --show-toplevel", "git diff --cached", "git ls-tree -r",
                                       "git ls-files --eol", "git config --bool", "git fetch --no-tags", "git config core.autocrlf"]
                         + ["git check-attr -z"] * len(FILES)
                         + ["git checkout --detach", "git rev-parse HEAD", "git ls-files -z", "uv pip sync"])
        self.assertNotIn("uv pip install", run.heads())
        self.assertEqual(run.calls[5][0][-1], COMMIT)

    def write_receipt(self, lock: bytes | None = None) -> pathlib.Path:
        """Publish the receipt of ``lock`` (default: the current lock) beside the venv."""
        data = (self.root / "tools" / "ge_mcp" / "requirements.txt").read_bytes() if lock is None else lock
        receipt = fetch.venv_dir(self.root).parent / probe.launch.SYNC_RECEIPT
        receipt.write_bytes(probe.launch.requirements_receipt(data))
        return receipt

    def uv_runner(self, sync_rc: int = 0) -> FakeRunner:
        """Model uv: venv creates an empty venv, sync records whether the venv held a marker."""
        seen: list[bool] = []

        def create(argv):
            """Create the empty venv uv would build."""
            self.make_venv()
            return (0, "", "")

        def sync(argv):
            """Record whether the old environment survived, then succeed or fail."""
            seen.append((fetch.venv_dir(self.root) / "old-install").exists())
            return (sync_rc, "", "" if sync_rc == 0 else "boom")

        run = self.runner(extra={("uv", "venv"): create, ("uv", "pip", "sync"): sync})
        run.sync_saw_old_install = seen
        return run

    def test_changed_lock_hashes_rebuild_the_venv(self) -> None:
        """A lock that differs from the one the venv was built from never reuses installed packages."""
        self.make_venv()
        (fetch.venv_dir(self.root) / "old-install").write_text("x", encoding="utf-8")
        old = self.write_receipt(b"# old lock hashes\n")
        run = self.uv_runner()
        fetch.cmd_fetch(self.root, run)
        self.assertIn("uv venv --no-clear", run.heads())
        self.assertEqual(run.sync_saw_old_install, [False])
        self.assertEqual(old.read_bytes(),
                         probe.launch.requirements_receipt((self.root / "tools" / "ge_mcp" / "requirements.txt").read_bytes()))

    def test_unknown_lock_origin_rebuilds_the_venv(self) -> None:
        """A venv with no receipt (failed or foreign sync) is rebuilt, not reused."""
        self.make_venv()
        (fetch.venv_dir(self.root) / "old-install").write_text("x", encoding="utf-8")
        run = self.uv_runner()
        fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.sync_saw_old_install, [False])

    def test_symlinked_receipt_rebuilds_the_venv(self) -> None:
        """A receipt that is a symlink is no match, even when its target names the current lock."""
        self.make_venv()
        (fetch.venv_dir(self.root) / "old-install").write_text("x", encoding="utf-8")
        receipt = self.write_receipt()
        elsewhere = receipt.with_name("elsewhere-receipt")
        receipt.rename(elsewhere)
        try:
            receipt.symlink_to(elsewhere)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"cannot create a symlink here ({exc.__class__.__name__}: {exc})")
        run = self.uv_runner()
        fetch.cmd_fetch(self.root, run)
        self.assertIn("uv venv --no-clear", run.heads())
        self.assertEqual(run.sync_saw_old_install, [False])

    def test_fifo_receipt_rebuilds_the_venv_without_blocking(self) -> None:
        """A receipt that is a FIFO with no writer is no match and never blocks the fetch."""
        if not hasattr(os, "mkfifo"):
            self.skipTest("os.mkfifo is POSIX-only; this platform has no FIFO receipt to test")
        self.make_venv()
        (fetch.venv_dir(self.root) / "old-install").write_text("x", encoding="utf-8")
        receipt = fetch.venv_dir(self.root).parent / probe.launch.SYNC_RECEIPT
        os.mkfifo(receipt)
        run, errors = self.uv_runner(), []
        worker = threading.Thread(target=lambda: self._fetch_into(run, errors), daemon=True)
        worker.start()
        worker.join(10)
        if worker.is_alive():
            os.close(os.open(receipt, os.O_WRONLY | os.O_NONBLOCK))
            worker.join(10)
            self.fail("cmd_fetch blocked opening a FIFO receipt")
        self.assertEqual(errors, [])
        self.assertEqual(run.sync_saw_old_install, [False])

    def _fetch_into(self, run: FakeRunner, errors: list) -> None:
        """Run cmd_fetch with run, recording any exception into errors."""
        try:
            fetch.cmd_fetch(self.root, run)
        except Exception as exc:  # noqa: BLE001 - the calling test asserts the list is empty.
            errors.append(exc)

    def test_unchanged_lock_reuses_the_venv(self) -> None:
        """A receipt for the current lock keeps the venv and runs only the sync."""
        self.make_venv()
        (fetch.venv_dir(self.root) / "old-install").write_text("x", encoding="utf-8")
        self.write_receipt()
        run = self.uv_runner()
        fetch.cmd_fetch(self.root, run)
        self.assertNotIn("uv venv --no-clear", run.heads())
        self.assertEqual(run.sync_saw_old_install, [True])

    def test_failed_rebuild_leaves_no_receipt(self) -> None:
        """A rebuild whose sync fails publishes nothing, and the next fetch rebuilds again."""
        self.make_venv()
        receipt = self.write_receipt(b"# old lock hashes\n")
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_fetch(self.root, self.uv_runner(sync_rc=2))
        self.assertFalse(receipt.exists())
        run = self.uv_runner()
        fetch.cmd_fetch(self.root, run)
        self.assertIn("uv venv --no-clear", run.heads())
        self.assertTrue(receipt.is_file())

    def test_main_check_and_pin(self) -> None:
        """main runs check and pin; pin rewrites the committed bytes."""
        self.assertEqual(fetch.main(["check"], root=self.root, run=self.runner()), 0)
        out = self.root / "new-pin.json"
        argv = ["pin", "--tag", "v0.0.1", "--commit", COMMIT, "--reviewed", "2026-11-30", "--out", str(out)]
        self.assertEqual(fetch.main(argv, root=self.root, run=self.runner()), 0)
        self.assertEqual(out.read_bytes(), self.pin_file.read_bytes())

    def test_cmd_pin_publish_mode_and_content(self) -> None:
        """cmd_pin writes the committed JSON bytes with mode 0644 and leaves no temporary file."""
        out = self.root / "published-pin.json"
        out.write_bytes(b"old\n")
        if os.name == "posix":
            out.chmod(0o600)
        fetch.cmd_pin(self.root, "v0.0.1", COMMIT, "2026-11-30", out, self.runner())
        self.assertEqual(out.read_bytes(), self.pin_file.read_bytes())
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])
        if os.name != "posix":
            self.skipTest("POSIX file mode 0644 is not preserved on non-POSIX platforms")
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o644)

    def test_check_listing_clean(self) -> None:
        """A listing of exactly the allow-list, all read-only, has no problems."""
        self.assertEqual(probe.check_listing([(name, True) for name in ALLOW], probe.launch.ALLOW), [])

    def test_parse_call_accepts_allowed(self) -> None:
        """An allowed tool with a JSON object argument and finite numbers is accepted."""
        self.assertEqual(probe.parse_call("mod_ops", '{"action": "desc"}', probe.launch.ALLOW), {"action": "desc"})
        self.assertEqual(probe.parse_call("get_events", '{"a":1.5}', probe.launch.ALLOW), {"a": 1.5})
        self.assertEqual(probe.parse_call("get_events", '{"limit":10}', probe.launch.ALLOW), {"limit": 10})
        self.assertEqual(probe.parse_call("get_events", '{"a":-0.0}', probe.launch.ALLOW), {"a": -0.0})


def fake_client(tools, result=None, hang=False, cursor=None):
    """Build (session class, params class, stdio_client) stand-ins for the mcp client."""
    calls = []

    class Session:
        def __init__(self, read, write):
            """Accept the stream pair like the mcp ClientSession."""

        async def __aenter__(self):
            """Enter the session."""
            return self

        async def __aexit__(self, *exc):
            """Leave the session without suppressing errors."""
            return False

        async def initialize(self):
            """Finish the handshake."""
            return

        async def list_tools(self):
            """Return the scripted tool listing."""
            return types.SimpleNamespace(tools=tools, nextCursor=cursor)

        async def call_tool(self, name, arguments):
            """Record the call and return the scripted result."""
            calls.append((name, arguments))
            return result

    class Stdio:
        def __init__(self, params):
            """Keep the server parameters."""
            self.params = params

        async def __aenter__(self):
            """Return the stream pair, after a 30 s hang when ``hang`` is set."""
            if hang:
                await asyncio.sleep(30)
            return ("read", "write")

        async def __aexit__(self, *exc):
            """Close the streams without suppressing errors."""
            return False

    return (Session, lambda **kw: kw, Stdio), calls


def tool(name, hint=True):
    """Return a listed tool with the given readOnlyHint, or no annotations for None."""
    annotations = None if hint is None else types.SimpleNamespace(readOnlyHint=hint)
    return types.SimpleNamespace(name=name, annotations=annotations)


def run_bounded(case: unittest.TestCase, fifo: pathlib.Path, func, *args):
    """Run ``func`` in a daemon thread and return its exception, or fail the test when it blocks.

    The join is bounded at 5 s. A blocked call is released by opening the
    FIFO for writing without waiting (at most 50 tries), then the test fails.
    """
    outcome: list = []

    def target() -> None:
        """Store the exception the call raises, or None."""
        try:
            func(*args)
            outcome.append(None)
        except BaseException as exc:  # the test inspects every outcome
            outcome.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(5)
    if thread.is_alive():
        for _ in range(50):
            try:
                os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
                break
            except OSError:
                thread.join(0.1)
        case.fail("the call blocked on a FIFO")
    return outcome[0]


class ProbeSession(unittest.TestCase):
    def test_clean_listing_calls_tool(self) -> None:
        """A clean listing leads to one call; the report joins its text parts and has a fixed key set."""
        text = types.SimpleNamespace(type="text", text="scene ok")
        result = types.SimpleNamespace(content=[text, types.SimpleNamespace(type="image")], isError=False)
        client, calls = fake_client([tool(name) for name in ALLOW], result)
        report = probe.run_probe(client, "mod_ops", {"action": "desc"}, 5)
        self.assertEqual(calls, [("mod_ops", {"action": "desc"})])
        self.assertEqual((report["ok"], report["result_text"], report["tools"]), (True, "scene ok", ALLOW))
        self.assertEqual(sorted(report), ["arguments", "call", "is_error", "ok", "problems", "result_failed", "result_text", "tools"])

    def test_call_outside_the_listing_is_refused(self) -> None:
        """A clean listing and a tool name it does not hold gives no call and one fixed problem."""
        client, calls = fake_client([tool(name) for name in ALLOW])
        report = probe.run_probe(client, "audit_ops", {"action": "scene"}, 5)
        self.assertEqual(calls, [])
        self.assertFalse(report["ok"])
        self.assertEqual(report["problems"], ["requested tool is not in the tool listing"])
        self.assertEqual(report["call"], "audit_ops")

    def test_planted_listing_blocks_call(self) -> None:
        """An unexpected listing entry blocks the call."""
        client, calls = fake_client([tool(name) for name in ALLOW] + [tool("run_lua")])
        report = probe.run_probe(client, "ping_editor", {}, 5)
        self.assertEqual(calls, [])
        self.assertFalse(report["ok"])
        self.assertIn("tool listing has 1 unexpected names", report["problems"])

    def test_paginated_listing_refuses_even_exact_first_page(self) -> None:
        """A continuation cursor, including the empty string, blocks the tool call."""
        for cursor in ("next-page", ""):
            with self.subTest(cursor=cursor):
                client, calls = fake_client([tool(name) for name in ALLOW], cursor=cursor)
                report = probe.run_probe(client, "ping_editor", {}, 5)
                self.assertEqual(report["tools"], ALLOW)
                self.assertEqual(report["problems"], ["tool listing is paginated"])
                self.assertFalse(report["ok"])
                self.assertEqual(calls, [])

    def test_tool_error_is_not_ok(self) -> None:
        """A tool result flagged isError with neutral text sets ok False, is_error True and result_failed False."""
        result = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="x")], isError=True)
        client, _ = fake_client([tool(name) for name in ALLOW], result)
        report = probe.run_probe(client, "ping_editor", {}, 5)
        self.assertEqual((report["ok"], report["is_error"], report["result_failed"]), (False, True, False))

    def call_text(self, text: str) -> dict:
        """Probe one mod_ops call whose result is ``text`` and return the report."""
        result = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=text)], isError=False)
        client, _ = fake_client([tool(name) for name in ALLOW], result)
        return probe.run_probe(client, "mod_ops", {"action": "desc"}, 5)

    def test_error_tag_in_text_is_not_ok(self) -> None:
        """Text that starts with an upstream error tag fails the call."""
        for text in ("[ERR] bullshift launcher allows audit_ops actions: scene", "[ERROR]\nlua failed", "  [BLOCKED] off",
                     "[OK]\n[ERR] auditScene: no scene open", "[OK]\r\n  [ERROR] helper failed", " [OK] \n[BLOCKED] x"):
            report = self.call_text(text)
            self.assertEqual((report["ok"], report["is_error"], report["result_failed"]), (False, False, True), text)

    def test_scene_file_refusals_are_not_ok(self) -> None:
        """The upstream scene-file sentences fail the call, the launcher's foreign-scene refusal included."""
        for text in ("Could not get the scene filename from the editor.\n" + probe.launch.OUTSIDE,
                     "Scene file not found on disk: maps/bullshift-audit.i3d",
                     "Failed to parse map i3d: not well-formed (invalid token): line 1, column 0"):
            report = self.call_text(text)
            self.assertEqual((report["ok"], report["result_failed"]), (False, True), text)

    def test_bridge_timeout_text_is_not_ok(self) -> None:
        # The first live audit (2026-11-30 22:24, poller not armed) returned these shapes with ok true.
        """Upstream no-answer sentences fail the call."""
        for text in ("No response within 120s. Is ge_mcp_poller.lua loaded?",
                     "[OK]\nNo response within 30s. Is the loop playing?",
                     "Bridge not responding (checked for 5s). Open GIANTS Editor, then ping again.",
                     "Bridge not answering; cannot verify a save. No response within 6s.",
                     "Could not get the scene filename from the editor.\n[lua error]"):
            self.assertFalse(self.call_text(text)["ok"], text)

    def test_ok_text_mentioning_tags_stays_ok(self) -> None:
        """Tags or sentences that are not at a line start leave the call ok."""
        for text in ("[OK]\nscene audit: 2 nodes", "lists [ERR] lines later", "No response within reach",
                     "pong from GIANTS Editor", "a Bridge not responding note mid-line", "",
                     "[OK]\nscene audit: 2 nodes\n[ERR] counts listed later", "[OK] [ERR] on one line", "[OK]",
                     "a note: Scene file not found on disk: mid-line"):
            report = self.call_text(text)
            self.assertEqual((report["ok"], report["result_failed"]), (True, False), text)

    def test_untagged_upstream_failure_heads_are_not_ok(self) -> None:
        """Untagged get_events and read_log failure heads at the start of the text fail the call."""
        heads = (
            "Could not read events (is the poller loaded?).\nmailbox error",
            "Unexpected event payload:\n<bad>",
            ("Event capture is NOT armed in the poller -- reload ge_mcp_poller.lua "
             "from the editor's Scripts menu (latest seq=4)."),
            "editor_log.txt not found at C:/AppData/editor_log.txt",
        )
        for text in heads:
            with self.subTest(text=text):
                report = self.call_text(text)
                self.assertEqual((report["ok"], report["result_failed"]), (False, True), text)

    def test_read_log_body_and_empty_events_stay_ok(self) -> None:
        """Failure tags or heads on later lines of read_log, and a clean empty events reply, do not fail."""
        log_ok = (
            "3 error/warning line(s) in the log; showing last 3\n"
            "[ERR] shader compile warning\n"
            "editor_log.txt not found at C:/AppData/editor_log.txt\n"
            "Unexpected event payload: raw"
        )
        for text in (log_ok, "No editor events. (armed; latest seq=3)", "Editor events (latest seq=3):\n[1] open"):
            with self.subTest(text=text[:30]):
                report = self.call_text(text)
                self.assertEqual((report["ok"], report["result_failed"]), (True, False), text)

    def test_read_log_body_with_no_answer_lines_stays_ok(self) -> None:
        """No-answer and scene-file sentences inside a read_log body or after a non-head line do not fail."""
        lines = (
            "Failed to parse map i3d: invalid token",
            "No response within 120s. Is ge_mcp_poller.lua loaded?",
            "Scene file not found on disk: maps/x.i3d",
            "Bridge not responding (checked for 5s).",
            "Bridge not answering; cannot verify a save.",
            "Could not get the scene filename from the editor.",
        )
        heading = "3 error/warning line(s) in the log; showing last 3"
        samples = ("\n".join((heading, *lines[:5])), "\n".join((heading, *lines)),
                   *(f"[OK]\nlog:\n{line}" for line in lines))
        for text in samples:
            with self.subTest(text=text[:40]):
                report = self.call_text(text)
                self.assertEqual((report["ok"], report["result_failed"]), (True, False), text)

    def test_timeout_reported(self) -> None:
        """A session that hangs before the listing ends on the deadline."""
        client, _ = fake_client([], hang=True)
        report = probe.run_probe(client, None, {}, 1)
        self.assertEqual(report["problems"], ["timeout after 1 s"])
        self.assertFalse(report["ok"])

    def test_timeout_after_listing_keeps_listing(self) -> None:
        """A call that hangs ends on the deadline and keeps the listing in the report."""
        class Slow:
            content, isError = [], False

        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class SlowSession(session_cls):
            async def call_tool(self, name, arguments):
                """Hang past the deadline."""
                await asyncio.sleep(30)
                return Slow()

        report = probe.run_probe((SlowSession, params, stdio), "ping_editor", {}, 1)
        self.assertEqual((report["problems"], report["tools"]), (["timeout after 1 s"], ALLOW))

    def test_group_failure_names_leaves(self) -> None:
        """A nested exception group is reported by its leaf errors."""
        if EXC_GROUP is None:
            self.skipTest("no builtin ExceptionGroup or exceptiongroup backport")
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Broken(session_cls):
            async def initialize(self):
                """Fail with a nested exception group."""
                raise EXC_GROUP("task group", [EXC_GROUP("inner", [OSError("pipe closed")])])

        report = probe.run_probe((Broken, params, stdio), None, {}, 5)
        self.assertEqual(report["problems"], ["session failed: OSError (UNKNOWN_ERRNO)"])
        self.assertFalse(report["ok"])

    def test_group_with_interrupt_is_raised(self) -> None:
        """A group holding a KeyboardInterrupt is raised, not reported."""
        if BASE_EXC_GROUP is None:
            self.skipTest("no builtin BaseExceptionGroup or exceptiongroup backport")
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Interrupted(session_cls):
            async def initialize(self):
                """Fail with a group that holds a KeyboardInterrupt."""
                raise BASE_EXC_GROUP("task group", [KeyboardInterrupt()])

        with self.assertRaises(BASE_EXC_GROUP):
            probe.run_probe((Interrupted, params, stdio), None, {}, 5)

    def test_group_interrupt_past_leaf_cap_is_raised(self) -> None:
        """A group holding SystemExit or a nested KeyboardInterrupt past MAX_LEAVES is still raised."""
        if BASE_EXC_GROUP is None:
            self.skipTest("no builtin BaseExceptionGroup or exceptiongroup backport")
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client
        cases = (
            ("system_exit_after_99", BASE_EXC_GROUP("task group", [*(ValueError(str(i)) for i in range(99)), SystemExit(3)])),
            (
                "nested_interrupt_after_150",
                BASE_EXC_GROUP(
                    "task group",
                    [*(ValueError(str(i)) for i in range(150)), BASE_EXC_GROUP("inner", [KeyboardInterrupt()])],
                ),
            ),
        )
        for label, group_exc in cases:
            class Interrupted(session_cls):
                """Session stand-in raising a scripted BaseExceptionGroup on initialize."""

                async def initialize(self, exc=group_exc):
                    """Fail with the planted exception group."""
                    raise exc

            with self.subTest(case=label):
                with self.assertRaises(BASE_EXC_GROUP) as caught:
                    probe.run_probe((Interrupted, params, stdio), None, {}, 5)
                self.assertIs(caught.exception, group_exc)

    def test_group_ordinary_errors_past_cap_stay_bounded(self) -> None:
        """A group of 150 ValueErrors without interrupts is reported with problems capped at 99."""
        if EXC_GROUP is None:
            self.skipTest("no builtin ExceptionGroup or exceptiongroup backport")
        many = EXC_GROUP("task group", [ValueError(str(i)) for i in range(150)])
        want = (["session failed: ValueError"] * 99)
        self.assertEqual(len(probe.failure(many, 5, 0.1)), 99)
        self.assertEqual(probe.failure(many, 5, 0.1), want)
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Broken(session_cls):
            """Session stand-in raising 150 ordinary ValueErrors on initialize."""

            async def initialize(self):
                """Fail with 150 ordinary ValueErrors."""
                raise many

        report = probe.run_probe((Broken, params, stdio), None, {}, 5)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["problems"]), 99)
        self.assertEqual(report["problems"], want)

    def test_session_params(self) -> None:
        """The probe starts the launcher with the venv python under -I."""
        seen = {}
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, _, stdio = client

        def params(**kw):
            """Record the server parameters and return them."""
            seen.update(kw)
            return kw

        report = probe.run_probe((session_cls, params, stdio), None, {}, 5)
        self.assertTrue(report["ok"])
        self.assertEqual(seen["command"], str(fetch.venv_python(ROOT)))
        self.assertEqual(seen["args"], ["-I", str(ROOT / "tools" / "ge_mcp" / "launch.py")])

    def test_failure_without_builtin_exception_group_is_reported(self) -> None:
        """With no builtin BaseExceptionGroup a session failure is still reported, never a NameError."""
        client, _ = fake_client([tool(name) for name in ALLOW])
        session_cls, params, stdio = client

        class Broken(session_cls):
            async def initialize(self):
                """Fail with a plain error."""
                raise RuntimeError("planted")

        has_builtin = hasattr(builtins, "BaseExceptionGroup")
        if has_builtin:
            saved = builtins.BaseExceptionGroup
            del builtins.BaseExceptionGroup
        try:
            report = probe.run_probe((Broken, params, stdio), None, {}, 5)
        finally:
            if has_builtin:
                builtins.BaseExceptionGroup = saved
        self.assertEqual(report["problems"], ["session failed: RuntimeError"])

    def test_exception_group_alias_falls_back_to_the_backport(self) -> None:
        """Without a builtin BaseExceptionGroup (Python 3.10) probe.py takes the backport's class."""
        if BASE_EXC_GROUP is None:
            self.skipTest("no builtin BaseExceptionGroup or exceptiongroup backport")

        class Backport(BaseException):
            """Stand in for exceptiongroup.BaseExceptionGroup."""

        fake = types.ModuleType("exceptiongroup")
        fake.BaseExceptionGroup = Backport
        has_builtin = hasattr(builtins, "BaseExceptionGroup")
        if has_builtin:
            saved = builtins.BaseExceptionGroup
            del builtins.BaseExceptionGroup
        try:
            with mock.patch.dict(sys.modules, {"exceptiongroup": fake}):
                fresh = load_tool("tools/ge_mcp/probe.py")
        finally:
            if has_builtin:
                builtins.BaseExceptionGroup = saved
            sys.modules["probe"] = probe
        self.assertIs(fresh.GROUP, Backport)
        self.assertIs(probe.GROUP, BASE_EXC_GROUP)

    def test_probe_loads_without_exception_group_backport(self) -> None:
        """Without builtin exception groups or the backport, probe.py loads and reports session errors."""
        saved = {}
        for name in ("BaseExceptionGroup", "ExceptionGroup"):
            if hasattr(builtins, name):
                saved[name] = getattr(builtins, name)
                self.addCleanup(setattr, builtins, name, saved[name])
                delattr(builtins, name)
        self.addCleanup(sys.modules.__setitem__, "probe", probe)
        try:
            with mock.patch.dict(sys.modules, {"exceptiongroup": None}):
                fresh = load_tool("tools/ge_mcp/probe.py")
            self.assertIsNone(fresh.GROUP)
            leaf = ValueError("x")
            self.assertEqual(fresh.leaves(leaf), [leaf])
            client, _ = fake_client([tool(name) for name in ALLOW])
            session_cls, params, stdio = client

            class Broken(session_cls):
                async def initialize(self):
                    """Fail with a plain RuntimeError."""
                    raise RuntimeError("planted")

            report = fresh.run_probe((Broken, params, stdio), None, {}, 5)
        finally:
            for name, value in saved.items():
                setattr(builtins, name, value)
            sys.modules["probe"] = probe
        self.assertFalse(report["ok"])
        self.assertEqual(report["problems"], ["session failed: RuntimeError"])

    def test_main_masks_the_echoed_arguments(self) -> None:
        """--args echoed in the report is masked like problems and result_text, Wine form and int SteamID64 included."""
        tmp = tempfile.TemporaryDirectory(prefix="planted-user-")
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name)
        steam = "7656119" + "0123456789"
        steam_int = 76561197960287930
        wine_path = "Z:" + str(home).replace("/", "\\") + r"\y.i3d"
        args = json.dumps({
            "path": f"{home}/x.i3d", "id": steam, "int_id": steam_int, "wine": wine_path,
            "list": [f"{home}/a"], f"{home}/key": {"deep": f"{home}/b"},
        })
        client, _ = fake_client([tool(name) for name in ALLOW])
        out = io.StringIO()
        with mock.patch.object(probe, "_mcp_client", return_value=client), \
                mock.patch.object(probe.Path, "home", return_value=home), contextlib.redirect_stdout(out):
            probe.main(["--call", "ping_editor", "--args", args, "--timeout", "5"])
        self.assertNotIn("planted-user", out.getvalue())
        self.assertNotIn(steam, out.getvalue())
        self.assertNotIn(str(steam_int), out.getvalue())
        self.assertIn("<steam-id>", out.getvalue())

    def test_main_masks_unexpected_tool_names(self) -> None:
        """Mask a synthetic SteamID64 in the listing and count the unexpected tool."""
        steam = "7656119" + "0123456789"
        name = f"planted_{steam}"
        client, _ = fake_client([tool(tool_name) for tool_name in ALLOW + [name]])
        out = io.StringIO()
        with mock.patch.object(probe, "_mcp_client", return_value=client), contextlib.redirect_stdout(out):
            self.assertEqual(probe.main([]), 1)
        report = json.loads(out.getvalue())
        self.assertIn("planted_<steam-id>", report["tools"])
        self.assertIn("tool listing has 1 unexpected names", report["problems"])

    def test_main_masks_usage_errors(self) -> None:
        """Both argparse and semantic errors omit the supplied values."""
        name = "planted_76561190123456789"
        cases = ((["--call", name], "requested tool is not on the bullshift allow-list"),
                 (["--timeout", name], "invalid arguments; see --help"),
                 (["--" + name], "invalid arguments; see --help"))
        for argv, message in cases:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(probe.main(argv), 2)
                self.assertEqual(err.getvalue(), f"ge-mcp probe: {message}\n")

    def test_probe_usage_omits_attached_option_value(self) -> None:
        """A partial argv value is never rendered by the probe parser."""
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(probe.main([f"--timeout={folder}/./qa"]), 2)
        self.assertEqual(err.getvalue(), "ge-mcp probe: invalid arguments; see --help\n")

    def test_probe_main_refuses_args_without_call(self) -> None:
        """Explicit arguments require a call even when they are malformed or empty JSON."""
        for raw in ("{", "{}"):
            with self.subTest(raw=raw), contextlib.redirect_stderr(io.StringIO()) as err, \
                    mock.patch.object(probe, "_mcp_client") as client:
                self.assertEqual(probe.main(["--args", raw]), 2)
                self.assertEqual(err.getvalue(), "ge-mcp probe: --args requires --call\n")
                client.assert_not_called()

    def test_probe_main_defaults_to_listing_and_empty_call_args(self) -> None:
        """Omitting --args keeps listing mode and sends an empty object for a named call."""
        for call in (None, "ping_editor"):
            with self.subTest(call=call):
                result = types.SimpleNamespace(content=[], isError=False)
                client, calls = fake_client([tool(name) for name in ALLOW], result)
                argv = [] if call is None else ["--call", call]
                with mock.patch.object(probe, "_mcp_client", return_value=client), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(probe.main(argv), 0)
                self.assertEqual(calls, [] if call is None else [(call, {})])
                report = json.loads(out.getvalue())
                self.assertEqual((report["tools"], report["arguments"]), (ALLOW, {}))

    def test_deep_argument_mask_keeps_report_as_an_object(self) -> None:
        """Mask an oversized argument structure without changing the report's JSON shape."""
        steam = "7656119" + "0123456789"
        depth = probe.MAX_LEAVES + 1
        args = '{"items":' + "[" * depth + json.dumps(steam) + "]" * depth + "}"
        result = types.SimpleNamespace(content=[], isError=False)
        client, _ = fake_client([tool(name) for name in ALLOW], result)
        out = io.StringIO()
        with mock.patch.object(probe, "_mcp_client", return_value=client), contextlib.redirect_stdout(out):
            self.assertEqual(probe.main(["--call", "ping_editor", "--args", args]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["tools"], ALLOW)
        self.assertTrue(report["arguments"].startswith("<masked:"))
        self.assertNotIn(steam, out.getvalue())


class Negative(Fixture):
    @unittest.skipUnless(hasattr(os, "mkfifo"), "pin FIFO coverage requires os.mkfifo")
    def test_load_pin_refuses_fifo_without_waiting(self) -> None:
        """A pin FIFO with no writer must fail before the subprocess deadline."""
        path = self.pin_file.with_name("fifo-pin")
        os.mkfifo(path)
        script = (
            "import pathlib, runpy, sys\n"
            "api = runpy.run_path(sys.argv[1])\n"
            "try:\n"
            "    api['load_pin'](pathlib.Path(sys.argv[2]))\n"
            "except api['PinError'] as exc:\n"
            "    print(exc)\n"
            "    sys.exit(2)\n"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", script, str(ROOT / "tools/ge_mcp/pinlib.py"), str(path)],
            env=os.environ.copy(), capture_output=True, text=True, timeout=5, check=False,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "cannot read pin.json as a regular file: OSError (EINVAL)\n", ""))

    def test_pin_read_error_omits_filename_and_strerror(self) -> None:
        """A pin read error names the rule, class and errno without exception arguments."""
        failure = PermissionError(errno.EACCES, "planted error text", str(self.pin_file))
        with mock.patch.object(pinlib, "open_regular", side_effect=failure), self.assertRaises(pinlib.PinError) as caught:
            pinlib.load_pin(self.pin_file)
        self.assertEqual(str(caught.exception), "cannot read pin.json as a regular file: PermissionError (EACCES)")

    def test_load_pin_refuses_unsafe_names(self) -> None:
        """Reject every forbidden component or character before using any pin name."""
        for rel in ("/root", "dir//file", "./file", "dir/../file", "dir/", "private\nfile", "foo\\bar", "café", ""):
            with self.subTest(rel=rel):
                self.pin_file.write_text(json.dumps({**self.pin, "files": {rel: self.pin["files"]["LICENSE"]}}),
                                         encoding="utf-8")
                with self.assertRaises(pinlib.PinError) as caught:
                    pinlib.load_pin(self.pin_file)
                self.assertEqual(str(caught.exception),
                                 "pin.json file names must be relative POSIX names with safe ASCII components")

    def test_load_pin_refuses_oversized_file(self) -> None:
        """Refuse a pin above the byte cap before reading its contents."""
        with self.pin_file.open("wb") as handle:
            handle.truncate(pinlib.MAX_PIN_BYTES + 1)
        with self.assertRaises(pinlib.PinError) as caught:
            pinlib.load_pin(self.pin_file)
        self.assertEqual(str(caught.exception), f"pin.json exceeds {pinlib.MAX_PIN_BYTES} bytes")

    def test_verify_refuses_drift(self) -> None:
        """Another HEAD, an extra tracked file or a missing one is refused and named."""
        extra = sorted(FILES) + ["ge_mcp/evil.py"]
        missing = sorted(FILES)[1:]
        for label, run, needle in (
            ("head", self.runner(head=OTHER), "checkout HEAD differs from the pinned commit"),
            ("extra", self.runner(names=extra), "tracked files differ from the pin: 0 missing, 1 extra"),
            ("missing", self.runner(names=missing), "tracked files differ from the pin: 1 missing, 0 extra"),
        ):
            with self.subTest(case=label), self.assertRaises(fetch.FetchError) as caught:
                fetch.verify(self.checkout, self.pin, run)
            self.assertEqual(str(caught.exception), needle)

    def test_verify_refuses_changed_bytes(self) -> None:
        """A tracked file whose bytes differ from the pin is refused."""
        (self.checkout / "ge_mcp" / "tools" / "core.py").write_text("def ping_editor():\n    return 2\n", encoding="utf-8")
        with self.assertRaises(fetch.FetchError):
            fetch.verify(self.checkout, self.pin, self.runner())

    def test_fetch_rematerializes_once_then_refuses(self) -> None:
        """A repair that leaves converted bytes is refused once and retains its journal."""
        (self.checkout / "ge_mcp" / "tools" / "core.py").write_bytes(b"def ping_editor():\r\n    return 1\r\n")
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaisesRegex(
            fetch.FetchError, r"cannot complete checkout repair: checkout has local edits .*again\Z"
        ):
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(run.heads().count("git checkout-index --force"), 1)
        self.assertTrue((self.checkout.parent / fetch.REPAIR_JOURNAL).is_file())
        self.assertNotIn("git checkout --detach", run.heads())
        self.assertFalse(any(head.startswith("uv ") for head in run.heads()))
        self.assertIn("rematerializing", err.getvalue())

    def _repair_with_denied_unlink(
        self, reverification: fetch.FetchError | None,
    ) -> tuple[fetch.FetchError, mock.MagicMock, dict[str, str]]:
        """Return the repair error, unlink mock, and converted paths for the given reverification outcome."""
        path = "ge_mcp/tools/core.py"
        converted = fetch.CheckoutConversions("converted bytes", {path: "a" * 40})
        cleanup = PermissionError(errno.EACCES, "journal unlink denied")
        with (
            mock.patch.object(fetch, "verify", side_effect=[converted, reverification]),
            mock.patch.object(fetch, "rematerialize"),
            mock.patch.object(fetch.Path, "unlink", autospec=True, side_effect=cleanup) as unlink,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(fetch.FetchError) as caught,
        ):
            fetch.update_existing(self.checkout, self.pin, self.runner())
        return caught.exception, unlink.mock, converted.paths

    def test_failed_reverification_keeps_repair_journal(self) -> None:
        """Reverification raises the original error, skips unlink, and preserves the journal paths."""
        failure = fetch.FetchError("re-verification failed")
        caught, unlink, converted_paths = self._repair_with_denied_unlink(failure)
        self.assertIs(caught, failure)
        unlink.assert_not_called()
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        self.assertEqual(json.loads(journal.read_bytes()), converted_paths)

    def test_repair_journal_unlink_error_after_reverification(self) -> None:
        """Wrap the sole journal unlink's EACCES, keep its cause context-free, and preserve the journal paths."""
        caught, unlink, converted_paths = self._repair_with_denied_unlink(None)
        cleanup = unlink.side_effect
        journal = self.checkout.parent / fetch.REPAIR_JOURNAL
        unlink.assert_called_once_with(journal)
        self.assertEqual(json.loads(journal.read_bytes()), converted_paths)
        self.assertEqual(str(caught), "cannot complete checkout repair: PermissionError (EACCES)")
        self.assertIs(caught.__cause__, cleanup)
        self.assertIsNone(cleanup.__context__)

    def test_pin_reports_unreadable_tracked_file_and_keeps_old_pin(self) -> None:
        """PermissionError on a tracked file returns exit 2 and preserves the old pin."""
        before = self.pin_file.read_bytes()
        argv = ["pin", "--tag", "v0.0.1", "--commit", COMMIT, "--reviewed", "2026-11-30", "--out", str(self.pin_file)]
        err = io.StringIO()
        with mock.patch.object(fetch, "file_digests", side_effect=PermissionError("fixture denied")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(fetch.main(argv, root=self.root, run=self.runner()), 2)
        self.assertEqual(err.getvalue(), "ge-mcp fetch: cannot read a tracked file: PermissionError (UNKNOWN_ERRNO)\n")
        self.assertEqual(self.pin_file.read_bytes(), before)

    def assert_clone_cache_denied(self) -> None:
        """Check the CLI refusal and confirm a cache creation error starts no process."""
        run = self.runner()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(fetch.main(["fetch"], root=self.root, run=run), 2)
        self.assertEqual(err.getvalue(),
                         "ge-mcp fetch: cannot prepare clone cache: PermissionError (EACCES)\n")
        self.assertEqual(run.calls, [])

    @unittest.skipUnless(os.name == "posix", "a read-only cache requires POSIX directory modes")
    def test_fetch_refuses_read_only_clone_cache(self) -> None:
        """The partial folder cannot be created in a read-only cache."""
        if os.geteuid() == 0:
            self.skipTest("root can write to a read-only cache folder")
        shutil.rmtree(self.checkout)
        cache = self.checkout.parent
        old_mode = stat.S_IMODE(cache.stat().st_mode)
        cache.chmod(0o500)
        try:
            self.assert_clone_cache_denied()
        finally:
            cache.chmod(old_mode)

    def test_fetch_refuses_uncreatable_clone_cache(self) -> None:
        """Cache mkdir permission errors get the same exit-2 diagnostic."""
        shutil.rmtree(self.checkout.parent)
        denied = PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        with mock.patch.object(pathlib.Path, "mkdir", side_effect=denied):
            self.assert_clone_cache_denied()

    def test_failed_clone_leaves_no_partial(self) -> None:
        """A clone that fails or times out after writing leaves neither src nor a src.partial-* folder."""
        shutil.rmtree(self.checkout)

        def failing(outcome):
            """Return a clone stand-in that writes into its target, then fails with ``outcome``."""
            def clone(argv):
                """Write a half clone, then fail."""
                (pathlib.Path(argv[-1]) / ".git").mkdir()
                if isinstance(outcome, BaseException):
                    raise outcome
                return outcome
            return clone

        for label, outcome in (("exit", (128, "", "fatal: early EOF")), ("timeout", subprocess.TimeoutExpired(["git"], 300))):
            run = self.runner(extra={("git", "clone"): failing(outcome)})
            with self.subTest(case=label):
                with self.assertRaises(fetch.FetchError):
                    fetch.cmd_fetch(self.root, run)
                self.assertEqual(self.cache_entries(), [])
                self.assertEqual(run.heads(), ["git clone --no-checkout"])

    def test_failed_clone_reports_cleanup_failure(self) -> None:
        """Report both clone and cleanup failures, with the original clone failure as cause."""
        shutil.rmtree(self.checkout)
        run = self.runner(extra={("git", "clone"): (128, "", "fatal: early EOF")})
        cleanup = PermissionError(errno.EACCES, "partial removal denied")

        def deny_removal(_path, *, ignore_errors=False):
            """Raise the planted cleanup error unless the caller ignores errors."""
            if not ignore_errors:
                raise cleanup

        with (
            mock.patch.object(fetch.shutil, "rmtree", side_effect=deny_removal) as remove,
            self.assertRaises(fetch.FetchError) as caught,
        ):
            fetch.cmd_fetch(self.root, run)
        partial, = self.checkout.parent.glob(f"{fetch.PARTIAL_PREFIX}*")
        self.assertTrue(partial.is_dir())
        remove.assert_called_once_with(partial)
        self.assertEqual(str(caught.exception), "git clone --no-checkout: exit 128; "
                         "cannot remove incomplete clone: PermissionError (EACCES)")
        original = caught.exception.__cause__
        self.assertIsInstance(original, fetch.FetchError)
        self.assertEqual(str(original), "git clone --no-checkout: exit 128")
        self.assertIs(caught.exception.__context__, original)

    def test_existing_checkout_must_be_its_own_repository(self) -> None:
        """A src without .git, a src that is a file, or a src inside another repository is refused before any fetch."""
        def no_git():
            """Remove the checkout's .git folder."""
            shutil.rmtree(self.checkout / ".git")

        def as_file():
            """Replace the checkout folder with a file."""
            shutil.rmtree(self.checkout)
            self.checkout.write_text("not a folder\n", encoding="utf-8")

        top = {("git", "rev-parse", "--show-toplevel"): (0, str(self.root) + "\n", "")}
        for label, plant, extra, needle in (("no .git", no_git, None, "no .git folder"),
                                            ("file", as_file, None, "is not a folder"),
                                            ("nested", lambda: None, top, "not the top of its own git repository")):
            with self.subTest(case=label):
                self.tearDown()
                self.setUp()
                plant()
                run = self.runner(extra=extra)
                with self.assertRaises(fetch.FetchError) as caught:
                    fetch.cmd_fetch(self.root, run)
                self.assertRegex(str(caught.exception), needle)
                self.assertIn("remove it and run fetch again", str(caught.exception))
                self.assertNotIn("git fetch --no-tags", run.heads())

    def test_runner_refuses_other_programs(self) -> None:
        """The default runner starts only git, uv, systemctl and systemd-run, by bare name; nothing else starts."""
        with mock.patch.object(fetch.subprocess, "run", side_effect=AssertionError("a process started")):
            for argv in ([], [sys.executable, "-c", "1"], ["sh", "-c", "true"], ["/usr/bin/git", "status"],
                         ["git ", "status"], ["GIT", "status"], ["umu-run", "x"]):
                with self.subTest(argv=argv), self.assertRaisesRegex(fetch.FetchError, "refusing to run"):
                    fetch.subprocess_run(argv, self.root, 5)

    def test_build_pin_refuses_dirty_checkout(self) -> None:
        """An edited file, an added or removed index entry, or a commit entry that is no regular file is refused."""
        blob = blob_sha1(b"x")

        def edit(checkout):
            """Change one tracked file in the working tree."""
            (checkout / "ge_mcp" / "tools" / "core.py").write_text("def ping_editor():\n    return 2\n", encoding="utf-8")

        cases = (
            ("edited", edit, {}, "a working file differs from the reviewed commit; pin only a clean checkout"),
            ("added", None, {("git", "ls-files", "-z"): (0, listing(sorted(FILES) + ["new.py"]), "")},
             "index differs from the reviewed commit: 1 added, 0 removed"),
            ("removed", None, {("git", "ls-files", "-z"): (0, listing(sorted(FILES)[1:]), "")},
             "index differs from the reviewed commit: 0 added, 1 removed"),
            ("symlink", None, {("git", "ls-tree"): (0, tree_listing() + f"120000 blob {blob}\tlink\0", "")},
             "git ls-tree returned a non-regular file entry"),
            ("gitlink", None, {("git", "ls-tree"): (0, tree_listing() + f"160000 commit {OTHER}\tsub\0", "")},
             "git ls-tree returned a non-regular file entry"),
            ("garbled", None, {("git", "ls-tree"): (0, "garbage\0", "")}, "git ls-tree gave an invalid entry"),
        )
        for label, plant, extra, needle in cases:
            with self.subTest(case=label):
                self.tearDown()
                self.setUp()
                out = self.root / "x.json"
                if plant is not None:
                    plant(self.checkout)
                with self.assertRaisesRegex(fetch.FetchError, needle):
                    fetch.cmd_pin(self.root, "v0.0.1", COMMIT, "2026-11-30", out, self.runner(extra=extra))
                self.assertFalse(out.exists())

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a non-root POSIX user: root lists any folder")
    def test_unlistable_folder_refused(self) -> None:
        """A folder that can be entered but not listed is refused; os.walk would skip its children silently."""
        folder = self.checkout / "ge_mcp"
        (folder / "evil.py").write_text("planted\n", encoding="utf-8")
        mode = folder.stat().st_mode
        folder.chmod(0o111)
        try:
            with self.assertRaisesRegex(pinlib.PinError, "cannot list checkout entries"):
                pinlib.verify_tree(self.checkout, self.pin)
        finally:
            folder.chmod(mode)

    def test_git_failure_omits_stderr(self) -> None:
        """A failed git call reports its fixed command label and exit code."""
        run = self.runner(extra={("git", "rev-parse", "HEAD"): (128, "", "fatal: not a git repository")})
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_check(self.root, run)
        self.assertEqual(str(caught.exception), "git rev-parse: exit 128")

    def test_runner_exceptions_wrapped(self) -> None:
        """A timeout or a missing git becomes a FetchError."""
        def boom(exc):
            """Return an answer that raises ``exc``."""
            def answer(argv):
                """Raise the planted exception."""
                raise exc
            return answer

        for exc in (subprocess.TimeoutExpired(["git"], 300), FileNotFoundError("git")):
            run = self.runner(extra={("git", "rev-parse", "HEAD"): boom(exc)})
            with self.subTest(exc=type(exc).__name__), self.assertRaises(fetch.FetchError):
                fetch.cmd_check(self.root, run)

    def test_pin_and_check_refusals(self) -> None:
        """pin refuses another or malformed commit and writes nothing; check needs a checkout."""
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_pin(self.root, "v0.0.1", OTHER, "2026-11-30", self.root / "x.json", self.runner())
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_pin(self.root, "v0.0.1", "-c core.x", "2026-11-30", self.root / "x.json", self.runner())
        self.assertFalse((self.root / "x.json").exists())
        self.checkout.rename(self.root / "moved")
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_check(self.root, self.runner())
        self.assertIn("run fetch first", str(caught.exception))

    def _assert_pin_write_failure(self, attr: str, reason: str = "disk full") -> None:
        """Patch fetch.os.<attr> to fail; assert cmd_pin raises FetchError, keeps old bytes and leaves no temp file."""
        out = self.root / "kept-pin.json"
        old_bytes = b'{"kept": true}\n'
        out.write_bytes(old_bytes)
        with mock.patch.object(fetch.os, attr, side_effect=OSError(reason)), \
                self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_pin(self.root, "v0.0.1", COMMIT, "2026-11-30", out, self.runner())
        self.assertEqual(str(caught.exception), "writing ge-mcp metadata failed: OSError (UNKNOWN_ERRNO)")
        self.assertEqual(out.read_bytes(), old_bytes)
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])

    def test_cmd_pin_write_failure_keeps_old_pin(self) -> None:
        """A failed os.replace in cmd_pin raises FetchError, keeps the old pin and removes the temporary file."""
        self._assert_pin_write_failure("replace")

    def test_cmd_pin_fsync_failure_keeps_old_pin(self) -> None:
        """A failed os.fsync in cmd_pin raises FetchError, keeps the old pin and removes the temporary file."""
        self._assert_pin_write_failure("fsync")

    def test_publish_write_error_survives_close_failure(self) -> None:
        """Report the write error, not the close error, when both fail, and keep the old pin bytes."""
        out = self.root / "kept-pin.json"
        out.write_bytes(b"old")
        failure = OSError(errno.ENOSPC, "disk full")
        cleanup = OSError(errno.EIO, "close failed")
        handle = mock.MagicMock(spec=io.BufferedWriter)
        handle.write.side_effect = failure
        handle.close.side_effect = cleanup
        handle.__enter__.return_value = handle
        handle.__exit__.side_effect = lambda *_: handle.close()
        with (
            mock.patch.object(fetch.os, "fdopen", return_value=handle),
            self.assertRaises(fetch.FetchError) as caught,
        ):
            fetch._publish(out, b"new")
        self.assertEqual(str(caught.exception), "writing ge-mcp metadata failed: OSError (ENOSPC)")
        self.assertIs(caught.exception.__cause__, failure)
        self.assertIs(caught.exception.__context__, failure)
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        handle.close.assert_called_once_with()
        self.assertEqual(out.read_bytes(), b"old")
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])

    @contextlib.contextmanager
    def _record_publish_descriptor(self, close_error: BaseException | None = None):
        """Record allocations and closes, optionally raise after a close, and release skipped descriptors."""
        real_mkstemp = fetch.tempfile.mkstemp
        real_close = fetch.os.close
        opened = []

        def record_mkstemp(*args, **kwargs):
            """Create the temporary file and record its descriptor and path."""
            entry = real_mkstemp(*args, **kwargs)
            opened.append(entry)
            return entry

        def record_close(fd):
            """Close the descriptor, then raise the planted close error when one is set."""
            real_close(fd)
            if close_error is not None:
                raise close_error

        with (
            mock.patch.object(fetch.tempfile, "mkstemp", side_effect=record_mkstemp),
            mock.patch.object(fetch.os, "close", side_effect=record_close) as close,
        ):
            try:
                yield opened, close
            finally:
                for fd, _ in opened:
                    if mock.call(fd) not in close.call_args_list:
                        real_close(fd)

    def test_publish_success_closes_descriptor_once(self) -> None:
        """Close the temporary descriptor once on success, write the new bytes and leave no temporary file."""
        out = self.root / "pin.json"
        with self._record_publish_descriptor() as (opened, close):
            fetch._publish(out, b"new")
            [(fd, raw)] = opened
            close.assert_called_once_with(fd)
        self.assertEqual(out.read_bytes(), b"new")
        self.assertFalse(pathlib.Path(raw).exists())

    def test_publish_fdopen_failure_closes_descriptor(self) -> None:
        """Close the raw descriptor once after fdopen fails, report that error and keep the old pin bytes."""
        out = self.root / "kept-pin.json"
        out.write_bytes(b"old")
        failure = OSError(errno.EINVAL, "fdopen failed")
        cleanup = OSError(errno.EIO, "descriptor close failed")
        with self._record_publish_descriptor(cleanup) as (opened, close):
            with mock.patch.object(fetch.os, "fdopen", side_effect=failure), \
                    self.assertRaises(fetch.FetchError) as caught:
                fetch._publish(out, b"new")
            [(fd, _)] = opened
            close.assert_called_once_with(fd)
        self.assertEqual(str(caught.exception), "writing ge-mcp metadata failed: OSError (EINVAL)")
        self.assertIs(caught.exception.__cause__, failure)
        self.assertEqual(out.read_bytes(), b"old")
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])

    def test_publish_descriptor_cleanup_propagates_interrupt_after_write_error(self) -> None:
        """Propagate an interrupt raised by the descriptor close after a write error."""
        out = self.root / "pin.json"
        interrupt = KeyboardInterrupt("closing the raw descriptor")
        handle = mock.Mock(spec=io.BufferedWriter)
        handle.write.side_effect = OSError(errno.ENOSPC, "disk full")
        with (
            self._record_publish_descriptor(interrupt) as (opened, close),
            mock.patch.object(fetch.os, "fdopen", return_value=handle),
            self.assertRaises(KeyboardInterrupt) as caught,
        ):
            fetch._publish(out, b"new")
        [(fd, raw)] = opened
        close.assert_called_once_with(fd)
        self.assertIs(caught.exception, interrupt)
        self.assertTrue(pathlib.Path(raw).is_file())
        self.assertFalse(out.exists())

    def test_publish_path_interrupt_closes_descriptor_once(self) -> None:
        """Close the descriptor once when building the temporary path is interrupted."""
        out = self.root / "pin.json"
        interrupt = KeyboardInterrupt("constructing temporary path")
        with self._record_publish_descriptor() as (opened, close):
            with mock.patch.object(fetch, "Path", side_effect=interrupt) as path, \
                    self.assertRaises(KeyboardInterrupt) as caught:
                fetch._publish(out, b"new")
            [(fd, raw)] = opened
            path.assert_called_once_with(raw)
            close.assert_called_once_with(fd)
        self.assertIs(caught.exception, interrupt)
        self.assertTrue(pathlib.Path(raw).is_file())
        self.assertFalse(out.exists())

    def test_publish_line_interrupts_close_descriptor_once(self) -> None:
        """Interrupt _publish after descriptor acquisition and before its success close; it closes once."""
        lines, start = inspect.getsourcelines(fetch._publish)
        after_open = next(i for i, line in enumerate(lines) if "tempfile.mkstemp(" in line) + 1
        # Skip the ownership update when present so the interrupt hits the first protected statement.
        if lines[after_open].strip() == "descriptor_open = True":
            after_open += 1
        # Search only _publish's AST nodes and each try's immediate body.
        success_close = next(statement.lineno - 1 for node in ast.walk(ast.parse("".join(lines)))
                             if isinstance(node, ast.Try) for statement in node.body
                             if lines[statement.lineno - 1].strip() == "os.close(fd)")
        for boundary, offset in (("after acquisition", after_open), ("before success close", success_close)):
            with self.subTest(boundary=boundary), self._record_publish_descriptor() as (opened, close):
                out = self.root / "pin.json"
                interrupt = KeyboardInterrupt(boundary)
                previous_trace = sys.gettrace()

                def trace(frame, event, _arg):
                    """Raise the interrupt on the chosen line of _publish and keep tracing its frame."""
                    if frame.f_code is not fetch._publish.__code__:
                        return None
                    if event == "line" and frame.f_lineno == start + offset:
                        raise interrupt
                    return trace

                with self.assertRaises(KeyboardInterrupt) as caught:
                    sys.settrace(trace)
                    try:
                        fetch._publish(out, b"new")
                    finally:
                        sys.settrace(previous_trace)
                self.assertIs(caught.exception, interrupt)
                [(fd, raw)] = opened
                close.assert_called_once_with(fd)
                self.assertTrue(pathlib.Path(raw).is_file())
                self.assertFalse(out.exists())

    def test_publish_does_not_retry_failed_descriptor_close(self) -> None:
        """Close the descriptor once when that close fails, report EIO and keep the old pin bytes."""
        out = self.root / "kept-pin.json"
        out.write_bytes(b"old")
        failure = OSError(errno.EIO, "descriptor close failed")
        with self._record_publish_descriptor(failure) as (opened, close):
            with self.assertRaises(fetch.FetchError) as caught:
                fetch._publish(out, b"new")
            [(fd, raw)] = opened
            close.assert_called_once_with(fd)
        self.assertEqual(str(caught.exception), "writing ge-mcp metadata failed: OSError (EIO)")
        self.assertIs(caught.exception.__cause__, failure)
        self.assertEqual(out.read_bytes(), b"old")
        self.assertFalse(pathlib.Path(raw).exists())

    def test_publish_close_failure_after_successful_write_keeps_old_bytes(self) -> None:
        """Keep the old pin bytes and no temporary file when the close after a good write fails."""
        out = self.root / "kept-pin.json"
        out.write_bytes(b"old")
        failure = OSError(errno.EIO, "close failed")
        real_fdopen = fetch.os.fdopen

        def open_with_close_error(fd, mode, **kwargs):
            """Open the real handle and wrap it so its close raises after closing."""
            handle = real_fdopen(fd, mode, **kwargs)

            def close_with_error():
                """Close the real handle, then raise the planted close error."""
                handle.close()
                raise failure

            wrapper = mock.Mock(spec=io.BufferedWriter, wraps=handle)
            wrapper.close.side_effect = close_with_error
            return wrapper

        with (
            mock.patch.object(fetch.os, "fdopen", side_effect=open_with_close_error),
            self.assertRaises(fetch.FetchError) as caught,
        ):
            fetch._publish(out, b"new")
        self.assertIs(caught.exception.__cause__, failure)
        self.assertEqual(out.read_bytes(), b"old")
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])

    def test_cmd_pin_chmod_and_cleanup_errors_wrapped(self) -> None:
        """A failed chmod or missing/unremovable temp file in _publish still keeps old bytes and raises FetchError."""
        self._assert_pin_write_failure("chmod", "chmod denied")
        out = self.root / "kept-pin.json"
        old_bytes = b'{"kept": true}\n'
        out.write_bytes(old_bytes)

        def vanish_then_fail(src, dst):
            """Remove the temp file before failing so _publish sees FileNotFoundError on unlink."""
            pathlib.Path(src).unlink()
            raise OSError("lost temp")

        with mock.patch.object(fetch.os, "replace", side_effect=vanish_then_fail), \
                self.assertRaises(fetch.FetchError) as vanished:
            fetch.cmd_pin(self.root, "v0.0.1", COMMIT, "2026-11-30", out, self.runner())
        self.assertEqual(str(vanished.exception), "writing ge-mcp metadata failed: OSError (UNKNOWN_ERRNO)")
        self.assertNotIn("removing", str(vanished.exception))
        self.assertEqual(out.read_bytes(), old_bytes)

        failure = OSError(errno.ENOSPC, "disk full")
        cleanup = PermissionError(errno.EACCES, "unlink denied")
        with mock.patch.object(fetch.os, "replace", side_effect=failure), \
                mock.patch.object(pathlib.Path, "unlink", autospec=True, side_effect=cleanup) as unlink, \
                self.assertRaises(fetch.FetchError) as cleanup_err:
            fetch.cmd_pin(self.root, "v0.0.1", COMMIT, "2026-11-30", out, self.runner())
        self.assertEqual(str(cleanup_err.exception), "writing ge-mcp metadata failed: OSError (ENOSPC); "
                         "removing temporary metadata failed: PermissionError (EACCES)")
        self.assertIs(cleanup_err.exception.__cause__, failure)
        self.assertIs(cleanup_err.exception.__context__, failure)
        partial, = out.parent.glob(f".{out.name}.*.tmp")
        unlink.assert_called_once_with(partial, missing_ok=True)
        self.assertEqual(out.read_bytes(), old_bytes)

    def test_main_pin_refuses_missing_old_license(self) -> None:
        """Return the fixed old-pin metadata error before a replacement can be written."""
        self.pin.pop("license")
        self.pin_file.write_text(json.dumps(self.pin), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            rc = fetch.main(["pin", "--tag", "v0.0.1", "--commit", COMMIT], root=self.root, run=self.runner())
        self.assertEqual((rc, err.getvalue()), (2, "ge-mcp fetch: pin has no license object\n"))

    def test_fetch_cli_withholds_unknown_option(self) -> None:
        """An unknown option exits 2 with exactly the fixed usage line."""
        token = "--planted-private-option"
        command = [sys.executable, "-I", "-B", str(ROOT / "tools/ge_mcp/fetch.py"), "check", token]
        result = subprocess.run(command, env={"PATH": os.defpath}, capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "", "fetch.py: invalid arguments; see --help\n"))
        self.assertNotIn(token, result.stderr)

    def test_main_pin_write_failure_exit_2(self) -> None:
        """main returns 2 and prints ge-mcp fetch: writing ... with no traceback when writing the pin fails."""
        out = self.root / "kept-pin.json"
        old_bytes = self.pin_file.read_bytes()
        out.write_bytes(old_bytes)
        argv = ["pin", "--tag", "v0.0.1", "--commit", COMMIT, "--reviewed", "2026-11-30", "--out", str(out)]
        err = io.StringIO()
        with mock.patch.object(fetch.os, "replace", side_effect=OSError("disk full")), \
                contextlib.redirect_stderr(err):
            rc = fetch.main(argv, root=self.root, run=self.runner())
        stderr = err.getvalue()
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("ge-mcp fetch: writing"), stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertEqual(out.read_bytes(), old_bytes)
        self.assertEqual(list(out.parent.glob(f".{out.name}.*.tmp")), [])

    def test_read_pin_refuses_bad_fields(self) -> None:
        """A pin with an option-like or upper-case commit or a non-https repo is refused."""
        cases = (("commit", "-c evil"), ("commit", COMMIT.upper()), ("commit", 10 ** 39),
                 ("repo", "http://example.invalid/x"))
        for field, value in cases:
            pin = dict(self.pin, **{field: value})
            self.pin_file.write_text(json.dumps(pin), encoding="utf-8")
            with self.subTest(field=field, value=value), self.assertRaises(fetch.FetchError):
                fetch.read_pin(self.root)

    def test_commit_validation_refuses_a_trailing_newline(self) -> None:
        """Both pin entry points reject a newline before any Git operation or write."""
        bad = COMMIT + "\n"
        self.pin_file.write_text(json.dumps(dict(self.pin, commit=bad)), encoding="utf-8")
        run = self.runner()
        with self.subTest(entry="read_pin"):
            with self.assertRaises(fetch.FetchError) as read_error:
                fetch.read_pin(self.root)
            self.assertEqual(str(read_error.exception), "pin commit is not a 40-digit lowercase hex sha")
        with self.subTest(entry="cmd_pin"):
            with self.assertRaises(fetch.FetchError) as pin_error:
                fetch.cmd_pin(self.root, "v0.0.1", bad, "2026-11-30", self.pin_file, run)
            self.assertEqual(str(pin_error.exception), "--commit must be a 40-digit lowercase hex sha")
        self.assertEqual(run.calls, [])

    def test_main_returns_2_on_failure(self) -> None:
        """main exits 2 when check fails."""
        self.assertEqual(fetch.main(["check"], root=self.root, run=self.runner(head=OTHER)), 2)

    def test_main_check_unreadable_pinned_file_exit_2(self) -> None:
        """main check exits 2 with ge-mcp fetch: on stderr and no traceback or full path when a file is unreadable."""
        target = self.checkout / "LICENSE"
        err = io.StringIO()
        denied = PermissionError(13, "Permission denied", str(target))
        with mock.patch.object(pinlib, "sha256_file", side_effect=denied), contextlib.redirect_stderr(err):
            rc = fetch.main(["check"], root=self.root, run=self.runner())
        stderr = err.getvalue()
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("ge-mcp fetch:"), stderr)
        self.assertIn("LICENSE: cannot read: PermissionError (EACCES)", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertNotIn(str(self.checkout), stderr)

    def test_check_listing_flags(self) -> None:
        """Detect extra and missing tools, duplicates and incorrect tool hints."""
        clean = [(name, True) for name in ALLOW]
        cases = {
            "run_lua": (clean + [("run_lua", True)], "tool listing has 1 unexpected names"),
            "giants": (clean + [("list_foliage_layers", True)], "tool listing has 1 unexpected names"),
            "missing": (clean[1:], f"missing tool {ALLOW[0]}"),
            "false": (clean[:-1] + [(ALLOW[-1], False)], "tool listing has a readOnlyHint other than true"),
            "none": (clean[:-1] + [(ALLOW[-1], None)], "tool listing has a readOnlyHint other than true"),
            "duplicate": (clean + [clean[0]], "duplicate tool names in the listing"),
        }
        for label, (tools, problem) in cases.items():
            with self.subTest(case=label):
                self.assertIn(problem, probe.check_listing(tools, probe.launch.ALLOW))

    def test_parse_call_refusals(self) -> None:
        """Off-list tools and arguments that are not a JSON object are refused."""
        for name, args in (("run_lua", "{}"), ("read_script", "{}"), ("ping_editor", "[]"), ("ping_editor", "not json")):
            with self.subTest(name=name, args=args), self.assertRaises(probe.ProbeError):
                probe.parse_call(name, args, probe.launch.ALLOW)

    def test_parse_call_refuses_non_finite_numbers(self) -> None:
        """NaN, Infinity, -Infinity and overflow in --args raise ProbeError and exit 2 before starting a process."""
        bad_args = ('{"limit":NaN}', '{"a":[Infinity]}', '{"a":{"b":-Infinity}}', '{"a":1e999}')
        with mock.patch.object(probe, "run_probe", side_effect=AssertionError("started")), \
                mock.patch.object(probe, "_mcp_client", side_effect=AssertionError("client")):
            for raw in bad_args:
                with self.subTest(raw=raw):
                    with self.assertRaises(probe.ProbeError):
                        probe.parse_call("get_events", raw, probe.launch.ALLOW)
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(probe.main(["--call", "get_events", "--args", raw]), 2)

    def test_parse_call_refuses_deeply_nested_args(self) -> None:
        """A RecursionError from the JSON decoder raises ProbeError and exits 2 without starting a client.

        The error is injected: the depth that triggers it depends on the stack limit of the host. The 50-level case
        runs the real decoder and stays valid.
        """
        raw = '{"a": []}'
        too_deep = RecursionError("injected")
        with mock.patch.object(probe.json, "loads", side_effect=too_deep) as loads, \
                self.assertRaises(probe.ProbeError) as caught:
            probe.parse_call("get_events", raw, probe.launch.ALLOW)
        loads.assert_called_once()
        self.assertEqual(str(caught.exception), "--args is nested too deeply")
        self.assertIs(caught.exception.__cause__, too_deep)
        err = io.StringIO()
        with mock.patch.object(probe, "run_probe", side_effect=AssertionError("started")), \
                mock.patch.object(probe, "_mcp_client", side_effect=AssertionError("client")), \
                mock.patch.object(probe.json, "loads", side_effect=too_deep) as loads, \
                contextlib.redirect_stderr(err):
            rc = probe.main(["--call", "get_events", "--args", raw])
        loads.assert_called_once()
        self.assertEqual(rc, 2)
        self.assertEqual(err.getvalue(), "ge-mcp probe: --args is nested too deeply\n")
        shallow = '{"a":' + "[" * 50 + "]" * 50 + "}"
        expected: list = []
        for _ in range(49):
            expected = [expected]
        self.assertEqual(probe.parse_call("get_events", shallow, probe.launch.ALLOW), {"a": expected})

    def test_probe_main_refuses_before_any_process(self) -> None:
        """Usage errors exit 2 before any client or launcher process starts."""
        with mock.patch.object(probe, "run_probe", side_effect=AssertionError("started")), \
                mock.patch.object(probe, "_mcp_client", side_effect=AssertionError("client")):
            for argv in (["--call", "run_lua"], ["--call", "read_script"], ["--call", "ping_editor", "--args", "[]"],
                         ["--timeout", "0"]):
                with self.subTest(argv=argv):
                    self.assertEqual(probe.main(argv), 2)

    def test_byte_policy_write_failure_is_a_fetch_error(self) -> None:
        """A denied atomic replacement preserves the previous attributes file."""
        attributes = self.checkout / ".git" / "info" / "attributes"
        attributes.parent.mkdir(exist_ok=True)
        original = b"*.md diff=markdown\r\n"
        attributes.write_bytes(original)
        run = self.runner()
        with mock.patch.object(fetch.os, "replace", side_effect=PermissionError("Permission denied")), \
                self.assertRaises(fetch.FetchError) as caught:
            fetch.byte_policy(self.checkout, run)
        self.assertEqual(str(caught.exception), "writing ge-mcp metadata failed: PermissionError (UNKNOWN_ERRNO)")
        self.assertEqual(attributes.read_bytes(), original)
        self.assertEqual(list(attributes.parent.iterdir()), [attributes])
        self.assertEqual(run.calls, [])
        self.assertIsInstance(caught.exception.__cause__, PermissionError)

    @unittest.skipUnless(
        os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0,
        "needs non-root POSIX: Windows chmod(0o555) allows creating files and root writes read-only folders",
    )
    def test_byte_policy_readonly_info_dir_posix(self) -> None:
        """On non-root POSIX an unwritable .git/info raises FetchError with Permission denied."""
        info = self.checkout / ".git" / "info"
        info.mkdir(parents=True, exist_ok=True)
        info.chmod(0o555)
        try:
            with self.assertRaises(fetch.FetchError) as caught:
                fetch.byte_policy(self.checkout, self.runner())
            self.assertEqual(caught.exception.__cause__.errno, errno.EACCES)
        finally:
            info.chmod(0o755)

    def test_symlinked_venv_is_refused(self) -> None:
        """A symlink in place of the venv folder is refused before uv runs."""
        target = self.root / "elsewhere"
        target.mkdir()
        venv = fetch.venv_dir(self.root)
        venv.parent.mkdir(parents=True, exist_ok=True)
        try:
            venv.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"no symlink here: {exc}")
        run = self.runner()
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.ensure_venv(self.root, run)
        self.assertEqual(str(caught.exception),
                         "venv resolves outside its expected location; remove the link and run fetch again")
        self.assertEqual(run.calls, [])
        self.assertTrue(target.is_dir())


class Boundary(Fixture):
    def test_ls_files_nul_edges(self) -> None:
        """ls-files output with or without a final NUL, empty or one NUL parses right."""
        for raw, want in (("a\0b\0", {"a", "b"}), ("a\0b", {"a", "b"}), ("", set()), ("\0", set())):
            run = FakeRunner({("git", "ls-files", "-z"): (0, raw, ""), ("git", "rev-parse", "HEAD"): (0, COMMIT, "")})
            with self.subTest(raw=raw):
                self.assertEqual(fetch.tree_state(self.checkout, run), (COMMIT, want))

    def test_mcp_json_shape(self) -> None:
        """The committed .mcp.json registers the launcher under -I with the two editor variables and the decision server."""
        config = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(list(config), ["mcpServers"])
        self.assertEqual(sorted(config["mcpServers"]), ["asdecided", "ge-mcp"])
        self.assertEqual(config["mcpServers"]["asdecided"],
                         {"type": "stdio", "command": "praetorctl", "args": ["decisions", "serve"]})
        server = config["mcpServers"]["ge-mcp"]
        self.assertEqual(server["type"], "stdio")
        self.assertEqual(server["command"], ".cache/ge-mcp/venv/bin/python")
        self.assertEqual(server["args"], ["-I", "tools/ge_mcp/launch.py"])
        self.assertEqual(server["env"], {"BULLSHIFT_GE_APPDATA": "${BULLSHIFT_GE_APPDATA:-}", "BULLSHIFT_GE_GAME_DIR": "${BULLSHIFT_GE_GAME_DIR:-}"})

    def test_every_call_has_timeout(self) -> None:
        """Every git and uv call carries a deadline; uv calls carry UV_TIMEOUT."""
        fetch.venv_dir(self.root).mkdir(parents=True)
        run = self.runner()
        fetch.cmd_fetch(self.root, run)
        self.assertTrue(run.calls)
        self.assertTrue(all(timeout > 0 for _, _, timeout in run.calls))
        self.assertEqual({timeout for argv, _, timeout in run.calls if argv[0] == "uv"}, {fetch.UV_TIMEOUT})

    def test_guarded_formats_whole_and_fractional_timeouts(self) -> None:
        """guarded formats integer and whole-float timeouts without .0 and preserves fractional seconds."""
        argv = ["systemctl", "--user", "is-active", "bullshift-giants-editor.service"]

        def hang(cmd: list[str], _cwd: pathlib.Path, timeout: float) -> tuple[int, str, str]:
            """Raise TimeoutExpired carrying the passed timeout."""
            raise subprocess.TimeoutExpired(cmd, timeout)

        for timeout, want in ((60, "60 s"), (60.0, "60 s"), (1.8, "1.8 s"), (0.4, "0.4 s")):
            with self.subTest(timeout=timeout), self.assertRaises(fetch.FetchError) as caught:
                fetch.guarded(hang, argv, self.root, timeout)
            self.assertEqual(str(caught.exception), f"systemctl --user is-active: timed out after {want}")

    def test_verify_counts_unexpected_names(self) -> None:
        """A refusal counts unexpected tracked names without displaying them."""
        extra = sorted(FILES) + [f"x{index:02d}.py" for index in range(11)]
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.verify(self.checkout, self.pin, self.runner(names=extra))
        self.assertEqual(str(caught.exception), "tracked files differ from the pin: 0 missing, 11 extra")

    def test_leaves_bounded_and_flattened(self) -> None:
        """leaves flattens nested groups and stops below MAX_LEAVES."""
        if EXC_GROUP is None:
            self.skipTest("no builtin ExceptionGroup or exceptiongroup backport")
        many = EXC_GROUP("many", [ValueError(str(index)) for index in range(probe.MAX_LEAVES + 50)])
        self.assertEqual(len(probe.leaves(many)), probe.MAX_LEAVES - 1)
        nested = EXC_GROUP("a", [ValueError("1"), EXC_GROUP("b", [KeyError("2")])])
        self.assertEqual([type(leaf) for leaf in probe.leaves(nested)], [ValueError, KeyError])
        self.assertEqual(probe.leaves(ValueError("x"))[0].args, ("x",))

    def test_failure_timeout_edges(self) -> None:
        """failure keeps timeout first, appends non-timeout leaves, omits timeout leaves and keeps the fallback."""
        if EXC_GROUP is None:
            self.skipTest("no builtin ExceptionGroup or exceptiongroup backport")
        mixed = EXC_GROUP("g", [TimeoutError(), OSError("pipe closed")])
        want_mixed = ["timeout after 5 s", "session failed: OSError (UNKNOWN_ERRNO)"]
        self.assertEqual(probe.failure(mixed, 5, 5.0), want_mixed)
        self.assertEqual(probe.failure(mixed, 5, 0.1), want_mixed)
        self.assertEqual(probe.failure(TimeoutError(), 5, 5.0), ["timeout after 5 s"])
        self.assertEqual(probe.failure(EXC_GROUP("g", [TimeoutError()]), 5, 0.1), ["timeout after 5 s"])
        self.assertEqual(probe.failure(ValueError("x"), 5, 5.0), ["timeout after 5 s", "session failed: ValueError"])
        self.assertEqual(probe.failure(ValueError("x"), 5, 4.99), ["session failed: ValueError"])
        deep = ValueError("leaf")
        for _ in range(probe.MAX_LEAVES + 1):
            deep = EXC_GROUP("g", [deep])
        self.assertEqual(len(probe.failure(deep, 5, 0.1)), 1)
        self.assertTrue(probe.failure(deep, 5, 0.1)[0].startswith("session failed: ExceptionGroup"))

    def test_timeout_after_named_error_cap_is_reported(self) -> None:
        """A nested timeout after 100 errors is reported first, before the original 99 named errors."""
        if EXC_GROUP is None:
            self.skipTest("no builtin ExceptionGroup or exceptiongroup backport")
        errors = [ValueError(str(index)) for index in range(100)]
        group = EXC_GROUP("outer", [*errors, EXC_GROUP("inner", [TimeoutError()])])
        report = probe.failure(group, 5, 0.1)
        self.assertEqual(report, ["timeout after 5 s", *(["session failed: ValueError"] * 99)])

    def test_subprocess_run_real(self) -> None:
        """subprocess_run returns exit code, stdout and stderr of a real allowed program."""
        if shutil.which("git") is None:
            self.skipTest("no git on PATH: the real-runner check needs git")
        rc, out, err = fetch.subprocess_run(["git", "--version"], self.root, 30)
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(out.startswith("git version "), out)

    def test_git_environment_discovery_refuses_command_failure(self) -> None:
        """A failed discovery names the Git command and prevents the intended Git operation."""
        command = ["git", "rev-parse", "--local-env-vars"]
        response = subprocess.CompletedProcess(command, 7, "", "planted discovery failure\n")
        fetch.git_local_env_vars.cache_clear()
        with mock.patch.object(fetch.subprocess, "run", return_value=response) as run, \
                self.assertRaises(fetch.FetchError) as caught:
            fetch.subprocess_run(["git", "rev-parse", "HEAD"], self.root, 30)
        self.assertEqual(str(caught.exception), "git rev-parse --local-env-vars: exit 7")
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], command)
        self.assertEqual(run.call_args.kwargs["timeout"], fetch.GIT_TIMEOUT)
        system = {name: os.environ[name] for name in ("PATH", "SystemRoot") if name in os.environ}
        self.assertEqual(run.call_args.kwargs["env"],
                         {**system, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})

    def test_git_environment_discovery_ignores_caller_config(self) -> None:
        """Cold discovery isolates its config whether the caller supplies fixture variables or none."""
        command = ["git", "rev-parse", "--local-env-vars"]
        ordinary = ["git", "rev-parse", "HEAD"]
        self.addCleanup(fetch.git_local_env_vars.cache_clear)
        system = {"PATH": "fixture-bin", "SystemRoot": "fixture-system"}
        isolation = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        callers = ({**system, **isolation, "GIT_DIR": "fixture-repository", "HOME": "fixture-home"}, {})
        for caller in callers:
            with self.subTest(caller_has_config=bool(caller)):
                fetch.git_local_env_vars.cache_clear()
                replies = [subprocess.CompletedProcess(command, 0, "GIT_DIR\n", ""),
                           subprocess.CompletedProcess(ordinary, 0, f"{COMMIT}\n".encode(), b"")]
                with mock.patch.object(fetch.os, "environ", caller), \
                        mock.patch.object(fetch.subprocess, "run", side_effect=replies) as run:
                    self.assertEqual(fetch.subprocess_run(ordinary, self.root, 30), (0, f"{COMMIT}\n", ""))
                first, second = run.call_args_list
                self.assertEqual(first.args[0], command)
                self.assertEqual(first.kwargs["env"], {**(system if caller else {}), **isolation})
                self.assertEqual(second.args[0], ordinary)
                self.assertEqual(second.kwargs["env"], {key: value for key, value in caller.items() if key != "GIT_DIR"})

    def test_subprocess_calls_explicitly_pass_env(self) -> None:
        """Require env at every subprocess boundary, including the shared runner for non-Git commands."""
        for path in sorted((ROOT / "tools" / "ge_mcp").glob("*.py")):
            with self.subTest(path=path.name):
                self.assertEqual(implicit_subprocess_environments(path.read_text(encoding="utf-8")), [])

    def test_subprocess_environment_guard_detects_planted_calls(self) -> None:
        """Flag both missing-env subprocess APIs and accept a call with an explicit env."""
        source = 'import subprocess\nsubprocess.run(["git"])\nsubprocess.Popen(["git"])\nsubprocess.run(["git"], env={})\n'
        self.assertEqual(implicit_subprocess_environments(source), [2, 3])

    def test_subprocess_environment_guard_refuses_planted_imports(self) -> None:
        """Reject direct and aliased imports that could hide a subprocess call from the guard."""
        for source in ('from subprocess import run\nrun(["git"])\n',
                       'import subprocess as sp\nsp.Popen(["git"])\n'):
            with self.subTest(source=source):
                with self.assertRaises(AssertionError) as caught:
                    implicit_subprocess_environments(source)
                self.assertEqual(str(caught.exception), "line 1: subprocess must be imported as 'import subprocess'")

    def test_subprocess_environment_guard_refuses_planted_references(self) -> None:
        """Refuse an alias assignment and a subprocess function passed as an argument."""
        for source, line in (("import subprocess\nrun_child = subprocess.run\nrun_child([])\n", 2),
                             ("import subprocess\n\nsubmit(subprocess.run, [])\n", 3)):
            with self.subTest(source=source):
                with self.assertRaises(AssertionError) as caught:
                    implicit_subprocess_environments(source)
                self.assertEqual(str(caught.exception), f"line {line}: subprocess.run must be called directly")

    def test_subprocess_environment_guard_refuses_module_values(self) -> None:
        """Reject module aliases, reflection and module arguments while accepting a direct call."""
        for use in ('child = subprocess\nchild.run(["git", "--version"])',
                    'getattr(subprocess, "run")(["git"])', 'submit(subprocess)', 'return subprocess'):
            with self.subTest(use=use), self.assertRaises(AssertionError) as caught:
                implicit_subprocess_environments(f"import subprocess\n{use}")
            self.assertEqual(str(caught.exception), "line 2: subprocess must be called directly")
        self.assertEqual(implicit_subprocess_environments("import subprocess\nsubprocess.run([], env={})"), [])

    def test_venv_reused_only_when_complete(self) -> None:
        """Create in an empty directory and reuse a complete venv."""
        for label, python, cfg, created in (("empty", False, False, True), ("complete", True, True, False)):
            with self.subTest(case=label):
                shutil.rmtree(fetch.venv_dir(self.root), ignore_errors=True)
                self.make_venv(python=python, cfg=cfg)
                run = self.runner()
                fetch.cmd_fetch(self.root, run)
                self.assertEqual("uv venv --no-clear" in run.heads(), created)
                self.assertEqual(run.heads()[-1], "uv pip sync")
                self.assertNotIn("uv pip install", run.heads())

    def test_non_venv_directory_is_preserved(self) -> None:
        """Refuse a nonempty directory with no pyvenv.cfg before uv can clear it."""
        venv = fetch.venv_dir(self.root)
        venv.mkdir()
        notes = venv / "notes.txt"
        notes.write_bytes(b"keep these bytes\r\n")
        run = self.runner()
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.ensure_venv(self.root, run)
        self.assertEqual(str(caught.exception), "the cache venv is not a virtual environment")
        self.assertEqual(notes.read_bytes(), b"keep these bytes\r\n")
        self.assertEqual(run.calls, [])

    def test_pyvenv_cfg_alone_does_not_authorize_rebuilding(self) -> None:
        """A nonempty incomplete folder with a regular marker is preserved before uv runs."""
        self.make_venv(python=False)
        venv = fetch.venv_dir(self.root)
        cfg = venv / "pyvenv.cfg"
        notes = venv / "notes.txt"
        notes.write_bytes(b"keep notes\n")
        before = cfg.read_bytes()
        run = self.runner()
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.ensure_venv(self.root, run)
        self.assertEqual(str(caught.exception), "the cache venv is incomplete; move the folder aside and run fetch again")
        self.assertEqual((cfg.read_bytes(), notes.read_bytes(), run.calls), (before, b"keep notes\n", []))

    def test_venv_creation_refuses_late_files_without_clearing(self) -> None:
        """Require uv's fail-if-nonempty mode when a file arrives at the process boundary."""
        self.make_venv(python=False, cfg=False)
        venv = fetch.venv_dir(self.root)
        notes = venv / "late.txt"

        def late_file(argv):
            """Insert a file after our emptiness check and model uv's no-clear refusal."""
            notes.write_bytes(b"late data\n")
            self.assertEqual(argv, ["uv", "venv", "--no-clear", str(venv)])
            return (2, "", "directory is not empty")

        run = self.runner(extra={("uv", "venv"): late_file})
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.ensure_venv(self.root, run)
        self.assertEqual(str(caught.exception), "uv venv: exit 2")
        self.assertEqual(notes.read_bytes(), b"late data\n")

    def test_absent_venv_is_created(self) -> None:
        """An absent directory is passed to the uv stub for creation."""
        venv = fetch.venv_dir(self.root)
        self.assertFalse(venv.exists())

        def create(argv):
            """Record the target through FakeRunner and model uv creating the venv."""
            self.assertEqual(argv[-1], str(venv))
            self.make_venv()
            return (0, "", "")

        run = self.runner(extra={("uv", "venv"): create})
        fetch.ensure_venv(self.root, run)
        self.assertTrue(fetch.venv_ready(self.root))
        self.assertEqual(run.calls, [(["uv", "venv", "--no-clear", str(venv)], self.root, fetch.UV_TIMEOUT)])

    def test_byte_policy_bytes_and_fixture_bytes_are_lf(self) -> None:
        """The byte policy file and the fixture files hold LF bytes even under a CRLF text-mode default."""
        real = pathlib.Path.write_text

        def crlf(path, data, encoding=None, errors=None, newline=None):
            """Write the way a Windows text-mode default would."""
            return real(path, data, encoding=encoding, errors=errors, newline="\r\n")

        base = self.root / "lf"
        case = Positive("test_main_check_and_pin")
        with mock.patch.object(pathlib.Path, "write_text", crlf):
            write_files(base)
            fetch.byte_policy(self.checkout, self.runner())
            case.setUp()
            try:
                self.assertNotIn(b"\r\n", case.pin_file.read_bytes())
                out = case.root / "new-pin.json"
                fetch.cmd_pin(case.root, "v0.0.1", COMMIT, "2026-11-30", out, case.runner())
                self.assertEqual(out.read_bytes(), case.pin_file.read_bytes())
            finally:
                case.tearDown()
        for rel, body in FILES.items():
            with self.subTest(file=rel):
                self.assertEqual((base / rel).read_bytes(), body.encode("utf-8"))
        attributes = self.checkout / ".git" / "info" / "attributes"
        self.assertEqual(attributes.read_bytes(), fetch.BYTE_POLICY_BLOCK)

    def test_file_digests_widths_and_size_change(self) -> None:
        """file_digests gives git's sha1 or sha256 blob id with the plain sha256, and refuses a size change mid-read."""
        path = self.checkout / "LICENSE"
        data = path.read_bytes()
        header = b"blob %d\0" % len(data)
        self.assertEqual(fetch.file_digests(path, 40), (hashlib.sha256(data).hexdigest(), blob_sha1(data), len(data)))
        self.assertEqual(fetch.file_digests(path, 64)[1], hashlib.sha256(header + data).hexdigest())
        real_fstat = os.fstat

        def short_fstat(fd):
            """Report one byte more than the file holds."""
            result = real_fstat(fd)
            return types.SimpleNamespace(st_size=result.st_size + 1, st_mode=result.st_mode)

        with mock.patch.object(fetch.os, "fstat", short_fstat), \
                self.assertRaisesRegex(fetch.FetchError, "changed size while it was hashed"):
            fetch.file_digests(path, 40)

    def test_file_digests_empty_file(self) -> None:
        """An empty regular file gives the digests of no bytes and size 0."""
        path = self.root / "empty.bin"
        path.write_bytes(b"")
        self.assertEqual(fetch.file_digests(path, 40), (hashlib.sha256(b"").hexdigest(), blob_sha1(b""), 0))

    def test_file_digests_refuses_a_final_symlink(self) -> None:
        """A symlink to a regular file is refused with OSError, not followed."""
        target = self.checkout / "LICENSE"
        link = self.root / "link.bin"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("fixture needs symlink support")
        if not getattr(os, "O_NOFOLLOW", 0):
            self.skipTest("no O_NOFOLLOW on this platform")
        with self.assertRaises(OSError):
            fetch.file_digests(link, 40)

    def test_file_digests_refuses_a_fifo_without_blocking(self) -> None:
        """A FIFO at the path raises OSError at once; the call never waits for a writer."""
        if not hasattr(os, "mkfifo"):
            self.skipTest("os.mkfifo is absent on this platform")
        fifo = self.root / "pipe.bin"
        os.mkfifo(fifo)
        failure = run_bounded(self, fifo, fetch.file_digests, fifo, 40)
        self.assertIsInstance(failure, OSError)

    def test_crlf_comparison_refuses_a_fifo_without_blocking(self) -> None:
        """The CRLF comparison's open never waits on a FIFO and reports the fixed read failure."""
        if not hasattr(os, "mkfifo"):
            self.skipTest("os.mkfifo is absent on this platform")
        fifo = self.root / "pipe.bin"
        os.mkfifo(fifo)
        entry = ("0" * 40, "100644")
        run = lambda argv, cwd, timeout: (0, b"a\n", "")  # noqa: E731 - stub runner
        with mock.patch.object(fetch, "file_digests", return_value=("", "1" * 40, 0)), \
                mock.patch.object(pathlib.Path, "is_file", return_value=True):
            failure = run_bounded(self, fifo, fetch._blob_conversion, self.root, "pipe.bin", entry, run, True, False)
        self.assertIsInstance(failure, fetch.FetchError)
        self.assertEqual(str(failure), "cannot read a tracked file: OSError (EINVAL)")

    def test_subprocess_run_refuses_non_utf8_stdout(self) -> None:
        """Non-Git stdout that is not UTF-8 raises the fixed refusal through guarded."""
        argv = ["systemctl", "--user", "is-active", "x.service"]
        done = subprocess.CompletedProcess(argv, 0, b"\xff", b"")
        with mock.patch.object(fetch.subprocess, "run", return_value=done) as run, \
                self.assertRaises(fetch.FetchError) as caught:
            fetch.guarded(fetch.subprocess_run, argv, self.root, 5)
        self.assertEqual(str(caught.exception), "systemctl --user is-active: output is not valid UTF-8")
        self.assertFalse({"text", "universal_newlines", "encoding", "errors"} & set(run.call_args.kwargs))

    def test_subprocess_run_decodes_stderr_with_surrogateescape(self) -> None:
        """Undecodable stderr never raises and keeps its bytes as surrogate escapes."""
        argv = ["systemctl", "--user", "is-active", "x.service"]
        done = subprocess.CompletedProcess(argv, 3, b"inactive\n", b"\xff")
        with mock.patch.object(fetch.subprocess, "run", return_value=done):
            self.assertEqual(fetch.subprocess_run(argv, self.root, 5), (3, "inactive\n", os.fsdecode(b"\xff")))

    def test_subprocess_run_returns_text_for_utf8_and_empty_stdout(self) -> None:
        """Valid UTF-8 stdout comes back as str, empty stdout as the empty string."""
        argv = ["systemctl", "--version"]
        for raw, text in (("\u00e4k\n".encode(), "\u00e4k\n"), (b"", "")):
            with self.subTest(raw=raw), mock.patch.object(
                    fetch.subprocess, "run", return_value=subprocess.CompletedProcess(argv, 0, raw, b"")):
                self.assertEqual(fetch.subprocess_run(argv, self.root, 5), (0, text, ""))

    def test_subprocess_run_git_outputs_keep_their_forms(self) -> None:
        """Git -z stdout is fsdecoded text; cat-file blob stdout stays bytes."""
        fetch.git_local_env_vars.cache_clear()
        self.addCleanup(fetch.git_local_env_vars.cache_clear)
        with mock.patch.object(fetch, "git_local_env_vars", return_value=frozenset()):
            for argv, raw, want in ((["git", "ls-files", "-z"], b"a\0b\xff\0", "a\0b" + os.fsdecode(b"\xff") + "\0"),
                                    (["git", "cat-file", "blob", "x"], b"\xff\r\n", b"\xff\r\n")):
                with self.subTest(argv=argv), mock.patch.object(
                        fetch.subprocess, "run", return_value=subprocess.CompletedProcess(argv, 0, raw, b"")):
                    self.assertEqual(fetch.subprocess_run(argv, self.root, 5), (0, want, ""))

    def test_mask_json_masks_keys_items_and_values(self) -> None:
        """mask_json masks strings and SteamID64 ints at every level, keeps other values and leaves input unchanged."""
        home_re = probe.launch.home_pattern(pathlib.Path("/home/u"))
        value = {"/home/u/k": ["/home/u/v", 3, None, {"x": "/home/u/w"}], "n": 1.5}
        self.assertEqual(probe.launch.mask_json(value, home_re), {"~/k": ["~/v", 3, None, {"x": "~/w"}], "n": 1.5})
        self.assertEqual(value["/home/u/k"][0], "/home/u/v")
        self.assertEqual(probe.launch.mask_json("/home/u", home_re), "~")

    def test_mask_json_stops_past_max_leaves(self) -> None:
        """A value nested deeper than MAX_LEAVES containers becomes a marker, never a partly masked value."""
        home_re = probe.launch.home_pattern(pathlib.Path("/home/u"))
        deep = "/home/u/x"
        for _ in range(probe.launch.MAX_LEAVES + 5):
            deep = [deep]
        self.assertTrue(probe.launch.mask_json(deep, home_re).startswith("<masked: nested past"))


class LineEndings(unittest.TestCase):
    """Local Git fixtures exercise the byte policy with checkout conversion enabled."""

    def setUp(self) -> None:
        """Build a local upstream with pinned LF text and a PNG-like binary blob."""
        if shutil.which("git") is None:
            self.skipTest("no git on PATH: the line-ending check needs a real git")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(base),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        self.upstream = base / "upstream"
        for rel, body in FILES.items():
            (self.upstream / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.upstream / rel).write_bytes(body.encode("utf-8"))
        self.binary_rel = "demo.png"
        self.binary = b"\x89PNG\r\n\x1a\n\x00fixture"
        (self.upstream / self.binary_rel).write_bytes(self.binary)
        self.git(["init", "-q", "-b", "main"], self.upstream)
        self.git(["add", "-A"], self.upstream)
        self.git(["-c", "user.name=bullshift-test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-q", "-m", "fixture"], self.upstream)
        self.root = base / "root"
        (self.root / "tools" / "ge_mcp").mkdir(parents=True)
        pin = make_pin(self.upstream)
        pin["files"][self.binary_rel] = {
            "sha256": hashlib.sha256(self.binary).hexdigest(), "size": len(self.binary)
        }
        pin["files"] = dict(sorted(pin["files"].items()))
        pin["commit"] = self.git(["rev-parse", "HEAD"], self.upstream).strip()
        self.repo = pin["repo"]
        (self.root / "tools" / "ge_mcp" / "pin.json").write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
        (self.root / "tools" / "ge_mcp" / "requirements.txt").write_text("# lock\n", encoding="utf-8")

    def git(self, args: list[str], cwd: pathlib.Path) -> str:
        """Run one fixture git command under the test config; return stdout."""
        done = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, timeout=60, check=True)
        return done.stdout

    def runner(self, argv, cwd, timeout, *, git_env=None):
        """Run git for real with the pin URL pointed at the local upstream; stand in for uv."""
        if argv[0] == "uv":
            return (0, "", "")
        argv = [str(self.upstream) if word == self.repo else word for word in argv]
        if argv[1] == "clone":
            argv[2:2] = ["-c", "core.autocrlf=true"]
        with mock.patch.object(fetch.os, "environ", self.env if git_env is None else git_env):
            return fetch.subprocess_run(argv, cwd, timeout)

    def test_fresh_fetch_keeps_pinned_bytes(self) -> None:
        """A fresh fetch under core.autocrlf=true passes the byte pin and leaves autocrlf off in the checkout."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        self.assertEqual((checkout / "LICENSE").read_bytes(), FILES["LICENSE"].encode("utf-8"))
        self.assertEqual(self.git(["config", "core.autocrlf"], checkout).strip(), "false")
        self.assertEqual(sorted(entry.name for entry in checkout.parent.iterdir()),
                         [probe.launch.SYNC_RECEIPT, "src", probe.launch.SYNC_LOCK])

    def test_fresh_fetch_ignores_alternate_index(self) -> None:
        """A caller's alternate index stays absent while fresh fetch and ordinary check succeed."""
        alternate = self.root / "alternate-index"
        self._fetch_with_git_env(GIT_INDEX_FILE=str(alternate))
        self.assertFalse(alternate.exists())

    def test_fresh_fetch_ignores_another_git_dir(self) -> None:
        """A caller's repository keeps its HEAD and index while fresh fetch and check succeed."""
        other = self.root.parent / "other"
        self.git(["clone", "-q", str(self.upstream), str(other)], self.root)
        git_dir = other / ".git"
        before = (self.git(["rev-parse", "HEAD"], other), (git_dir / "index").read_bytes())
        self._fetch_with_git_env(GIT_DIR=str(git_dir))
        self.assertEqual((self.git(["rev-parse", "HEAD"], other), (git_dir / "index").read_bytes()), before)

    def _fetch_with_git_env(self, **overrides: str) -> None:
        """Inject repository selectors into the production runner's isolated fixture environment."""
        runner = functools.partial(self.runner, git_env={**self.env, **overrides})
        fetch.cmd_fetch(self.root, runner)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(fetch.main(["check"], self.root, self.runner), 0)

    def test_checkout_refuses_ignored_file_from_next_pin(self) -> None:
        """A real Git checkout preserves ignored local bytes at the incoming path."""
        name = "incoming.lua"
        path = self.upstream / name
        start = self.git(["rev-parse", "HEAD"], self.upstream).strip()
        path.write_bytes(b"upstream")
        self.git(["add", "--", name], self.upstream)
        self.git(["-c", "user.name=bullshift-test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-q", "-m", "incoming tracked file"], self.upstream)
        target = self.git(["rev-parse", "HEAD"], self.upstream).strip()
        pin = {"commit": target, "files": fetch.committed_blobs(self.upstream, target, self.runner)}
        self.git(["checkout", "--detach", start], self.upstream)
        (self.upstream / ".git" / "info" / "exclude").write_text(name + "\n", encoding="utf-8")
        path.write_bytes(b"local")
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.checkout_pin(self.upstream, pin, self.runner)
        self.assertEqual(str(caught.exception), "git checkout: exit 1")
        self.assertEqual(path.read_bytes(), b"local")
        self.assertEqual(self.git(["rev-parse", "HEAD"], self.upstream).strip(), start)
        path.unlink()
        fetch.checkout_pin(self.upstream, pin, self.runner)
        self.assertEqual(path.read_bytes(), b"upstream")

    def test_failed_real_clone_leaves_nothing(self) -> None:
        """Real git: a clone of a missing upstream fails and leaves no src or src.partial-* folder."""
        shutil.rmtree(self.upstream)
        with self.assertRaises(fetch.FetchError):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(list(fetch.checkout_dir(self.root).parent.iterdir()), [])

    def test_fresh_clone_publishes_only_after_checkout_and_verification(self) -> None:
        """Interrupt during checkout and immediately after publish, then verify the published worktree."""
        checkout = fetch.checkout_dir(self.root)

        def interrupted_checkout(argv, cwd, timeout):
            """Interrupt before Git checks out the worktree."""
            if argv[:2] == ["git", "checkout"]:
                raise KeyboardInterrupt
            return self.runner(argv, cwd, timeout)

        with self.assertRaises(KeyboardInterrupt):
            fetch.cmd_fetch(self.root, interrupted_checkout)
        self.assertFalse(checkout.exists())
        self.assertEqual(list(checkout.parent.iterdir()), [])

        rename = os.rename

        def interrupted_publish(source, target):
            """Interrupt at the first possible moment after the atomic rename."""
            rename(source, target)
            raise KeyboardInterrupt

        with mock.patch.object(fetch.os, "rename", side_effect=interrupted_publish), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(KeyboardInterrupt):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(err.getvalue(), "")
        fetch.cmd_check(self.root, self.runner)

    def test_real_pin_clean_and_dirty(self) -> None:
        """Real git: a clean checkout re-pins to the same pin; an edit or a staged file is refused."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        pin = fetch.read_pin(self.root)
        build = functools.partial(fetch.build_pin, checkout, pin, pin["tag"], pin["commit"], pin["reviewed"], self.runner)
        self.assertEqual(build(), pin)
        (checkout / "LICENSE").write_bytes(b"MIT fixturE\n")
        with self.assertRaisesRegex(fetch.FetchError, "a working file differs from the reviewed commit; pin only a clean checkout"):
            build()
        (checkout / "LICENSE").write_bytes(FILES["LICENSE"].encode("utf-8"))
        (checkout / "new.py").write_bytes(b"planted\n")
        self.git(["add", "new.py"], checkout)
        with self.assertRaisesRegex(fetch.FetchError, "index differs from the reviewed commit: 1 added, 0 removed"):
            build()

    def test_pin_refuses_staged_blob_or_mode_with_restored_worktree(self) -> None:
        """Staged content or a mode change prevents publishing when the working bytes still match."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        pin = fetch.read_pin(self.root)
        path = checkout / "LICENSE"
        original = path.read_bytes()
        out = self.root / "pin-out.json"
        out.write_bytes(b"old pin\n")
        for change in ("blob", "mode"):
            with self.subTest(change=change):
                if change == "blob":
                    path.write_bytes(b"staged but absent from the worktree\n")
                    self.git(["add", "--", "LICENSE"], checkout)
                    path.write_bytes(original)
                else:
                    self.git(["reset", "HEAD", "--", "LICENSE"], checkout)
                    self.git(["update-index", "--chmod=+x", "LICENSE"], checkout)
                with self.assertRaises(fetch.FetchError) as caught:
                    fetch.cmd_pin(self.root, pin["tag"], pin["commit"], pin["reviewed"], out, self.runner)
                self.assertEqual(str(caught.exception), "index differs from the reviewed commit: 1 staged changes")
                self.assertEqual((path.read_bytes(), out.read_bytes()), (original, b"old pin\n"))

    def test_fetch_refuses_linked_venv_before_checkout_mutations(self) -> None:
        """A linked venv leaves the prior HEAD, receipt, and attributes untouched."""
        self._assert_linked_venv_refused()

    def test_fetch_refuses_venv_indirection_without_symlink_type(self) -> None:
        """Model a junction with real path indirection and a false is_symlink result."""
        self._assert_linked_venv_refused(hide_link_type=True)

    def test_fetch_refuses_venv_resolution_error_before_locking(self) -> None:
        """An inaccessible venv location reports the underlying error before any lock or command."""
        venv = fetch.venv_dir(self.root)
        run = mock.Mock(side_effect=self.runner)
        with mock.patch.object(fetch.os.path, "realpath", side_effect=PermissionError("planted resolve failure")), \
                mock.patch.object(fetch, "_venv_sync_lock") as lock, self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(str(caught.exception),
                         "cannot resolve the cache venv location: PermissionError (UNKNOWN_ERRNO); "
                         "remove the link and run fetch again")
        lock.assert_not_called()
        run.assert_not_called()

    def _assert_linked_venv_refused(self, *, hide_link_type: bool = False) -> None:
        """Check the same cache state before and after each linked-venv refusal."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        venv = fetch.venv_dir(self.root)
        other = self.root / "other-cache" / "venv"
        other.mkdir(parents=True)
        try:
            venv.symlink_to(other, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"no symlink here: {exc}")
        old_head = self.git(["rev-parse", "HEAD"], checkout)
        receipt = checkout.parent / probe.launch.SYNC_RECEIPT
        attributes = checkout / ".git" / "info" / "attributes"
        receipt_bytes, attributes_bytes = b"old receipt\n", b"LICENSE diff\n"
        receipt.write_bytes(receipt_bytes)
        attributes.write_bytes(attributes_bytes)
        self.git(["-c", "user.name=bullshift-test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-q", "--allow-empty", "-m", "next fixture commit"], self.upstream)
        pin_path = self.root / "tools" / "ge_mcp" / "pin.json"
        pin = fetch.read_pin(self.root)
        pin["commit"] = self.git(["rev-parse", "HEAD"], self.upstream).strip()
        pin_path.write_text(json.dumps(pin), encoding="utf-8")
        run = mock.Mock(side_effect=self.runner)
        link_check = mock.patch.object(pathlib.Path, "is_symlink", return_value=False)
        with (link_check if hide_link_type else contextlib.nullcontext()), self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(str(caught.exception),
                         "venv resolves outside its expected location; remove the link and run fetch again")
        self.assertEqual(self.git(["rev-parse", "HEAD"], checkout), old_head)
        self.assertEqual((receipt.read_bytes(), attributes.read_bytes()), (receipt_bytes, attributes_bytes))
        run.assert_not_called()

    def test_converted_cache_is_rematerialized(self) -> None:
        """A cache an earlier fetch checked out with CRLF is rematerialized once, named on stderr, and then passes."""
        checkout = fetch.checkout_dir(self.root)
        checkout.parent.mkdir(parents=True)
        self.git(["clone", "-q", "-c", "core.autocrlf=true", str(self.upstream), str(checkout)], self.root)
        self.assertIn(b"\r\n", (checkout / "LICENSE").read_bytes())
        fetch.venv_dir(self.root).mkdir(parents=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(fetch, "rematerialize", wraps=fetch.rematerialize) as rewrite:
            fetch.cmd_fetch(self.root, self.runner)
        rewrite.assert_called_once()
        self.assertEqual(rewrite.call_args.args[:3], (checkout, "HEAD", self.runner))
        self.assertEqual(rewrite.call_args.args[3]["LICENSE"], self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip())
        self.assertIn("rematerializing", err.getvalue())
        self.assertEqual((checkout / "LICENSE").read_bytes(), FILES["LICENSE"].encode("utf-8"))
        fetch.cmd_check(self.root, self.runner)

    def test_crlf_only_edit_with_conversion_disabled_is_preserved(self) -> None:
        """Refuse CRLF-only edits before fetch or checkout when the effective policy disables conversion."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        license_file = checkout / "LICENSE"
        edited = license_file.read_bytes().replace(b"\n", b"\r\n")
        license_file.write_bytes(edited)
        run = mock.Mock(side_effect=self.runner)
        with self.assertRaisesRegex(fetch.FetchError, r"checkout has local edits \(files: 1\); .*again\Z"):
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(license_file.read_bytes(), edited)
        self.assertFalse(any(call.args[0][1] == "fetch" for call in run.call_args_list))

    def test_crlf_conversion_obeys_attribute_and_config_precedence(self) -> None:
        """Exercise explicit EOL attributes, text conversion defaults, and per-path opt-outs in real Git."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        attrs = checkout / ".git" / "info" / "attributes"
        edited = path.read_bytes().replace(b"\n", b"\r\n")
        for autocrlf, eol, attributes, accepted in (
            ("false", "lf", "eol=crlf", True),
            ("false", "crlf", "text", True),
            ("false", "crlf", "crlf", True),
            ("false", "crlf", "", False),
            ("false", "crlf", "text=set", False),
            ("input", "crlf", "text", False),
            ("true", "crlf", "text eol=lf", False),
            ("true", "crlf", "-text eol=crlf", False),
            ("true", "crlf", "-crlf", False),
        ):
            with self.subTest(autocrlf=autocrlf, eol=eol, attributes=attributes):
                self.git(["config", "core.autocrlf", autocrlf], checkout)
                self.git(["config", "core.eol", eol], checkout)
                attrs.write_bytes(f"LICENSE {attributes}\n".encode())
                path.write_bytes(edited)
                if accepted:
                    blob = self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip()
                    self.assertEqual(fetch.refuse_local_edits(checkout, "HEAD", self.runner), {"LICENSE": blob})
                else:
                    with self.assertRaisesRegex(fetch.FetchError, r"checkout has local edits \(files: 1\); .*again\Z"):
                        fetch.refuse_local_edits(checkout, "HEAD", self.runner)
                self.assertEqual(path.read_bytes(), edited)

    def test_rematerialize_interruption_preserves_index(self) -> None:
        """An interruption after the first worktree rewrite operation leaves every indexed path intact."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        commit, tracked = fetch.tree_state(checkout, self.runner)
        self.assertTrue(tracked)
        path = checkout / "LICENSE"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        converted = {"LICENSE": self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip()}

        def interrupted(argv, cwd, timeout):
            """Run the first mutation for real and raise before any subsequent command can run."""
            result = self.runner(argv, cwd, timeout)
            if argv[1] in {"checkout-index", "rm", "reset"}:
                self.assertEqual(result[0], 0, result[2])
                raise InterruptedError("planted interruption")
            return result

        with self.assertRaisesRegex(fetch.FetchError, r"git checkout-index: cannot start the command: InterruptedError \(UNKNOWN_ERRNO\)\Z"):
            fetch.rematerialize(checkout, commit, interrupted, converted)
        self.assertEqual(fetch.tree_state(checkout, self.runner), (commit, tracked))

    def test_repair_preserves_unrelated_save_after_attribute_checks(self) -> None:
        """Rewrite a converted LICENSE and preserve an unrelated save immediately before checkout-index."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        attributes = checkout / ".git" / "info" / "attributes"
        attributes.write_bytes(attributes.read_bytes() + b"LICENSE text eol=crlf\n")
        path = checkout / "LICENSE"
        pinned = path.read_bytes()
        path.write_bytes(pinned.replace(b"\n", b"\r\n"))
        unrelated = checkout / "ge_mcp" / "tools" / "core.py"
        edited = b"concurrent save\n"

        def save_before_repair(argv, cwd, timeout):
            """Insert the save after rematerialize has checked paths and attributes."""
            if argv[1] == "checkout-index":
                unrelated.write_bytes(edited)
            return self.runner(argv, cwd, timeout)

        with self.assertRaisesRegex(fetch.FetchError, r"cannot complete checkout repair: checkout has local edits .*\Z"):
            fetch.cmd_fetch(self.root, save_before_repair)
        self.assertEqual(unrelated.read_bytes(), edited)
        self.assertEqual(path.read_bytes(), pinned)

    def test_post_checkout_eol_only_save_is_refused_under_the_byte_policy(self) -> None:
        """A CRLF-only save after the detach follows the pre-detach rule: no policy can write it, so it is refused untouched."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        pinned = path.read_bytes()
        edited = pinned.replace(b"\n", b"\r\n")
        self._assert_post_checkout_save_refused(path, pinned, edited)
        self.assertFalse((checkout.parent / fetch.REPAIR_JOURNAL).exists())

    def test_post_checkout_conversion_is_named_only_when_the_policy_can_produce_it(self) -> None:
        """The same EOL-only bytes are a conversion when the checkout policy writes CRLF and an edit when it cannot, even with uppercase pin hex."""
        pin_path = self.root / "tools/ge_mcp/pin.json"
        pin = fetch.read_pin(self.root)
        digest = pin["files"]["LICENSE"]["sha256"]
        pin["files"]["LICENSE"]["sha256"] = digest.upper()
        pin_path.write_text(json.dumps(pin), encoding="utf-8")
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        pinned = path.read_bytes()
        blob = self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip()
        attributes = checkout / ".git" / "info" / "attributes"
        managed = attributes.read_bytes()
        path.write_bytes(pinned.replace(b"\n", b"\r\n"))
        with self.assertRaises(fetch.FetchError) as refused:
            fetch.verify(checkout, pin, self.runner, find_conversions=True)
        self.assertIs(type(refused.exception), fetch.FetchError)
        attributes.write_bytes(b"LICENSE text eol=crlf\n")
        with self.assertRaises(fetch.CheckoutConversions) as named:
            fetch.verify(checkout, pin, self.runner, find_conversions=True)
        self.assertEqual(named.exception.paths, {"LICENSE": blob})
        attributes.write_bytes(managed)
        fetch.rematerialize(checkout, "HEAD", self.runner, {"LICENSE": blob})
        self.assertEqual(path.read_bytes(), pinned)
        fetch.cmd_check(self.root, self.runner)

    def test_post_checkout_crlf_and_content_edit_is_preserved(self) -> None:
        """A concurrent save that also changes a content byte keeps its bytes and fails verification."""
        fetch.cmd_fetch(self.root, self.runner)
        path = fetch.checkout_dir(self.root) / "LICENSE"
        pinned = path.read_bytes()
        edited = b"!" + pinned[1:].replace(b"\n", b"\r\n")
        self._assert_post_checkout_save_refused(path, pinned, edited)

    def test_post_checkout_without_lf_has_no_conversion_candidate(self) -> None:
        """An EOL-only save of an empty pinned file cannot create a repair candidate or notice."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "ge_mcp" / "__init__.py"
        pinned = path.read_bytes()
        self.assertEqual(pinned, b"")
        run = self._post_checkout_write(path, pinned.replace(b"\n", b"\r\n"))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(fetch.main(["fetch"], root=self.root, run=run), 0)
        self.assertEqual(err.getvalue(), "ge-mcp fetch: fetch ok\n")
        self.assertEqual(fetch._conversion_fingerprints(checkout, fetch.read_pin(self.root), self.runner), ({}, {}))
        self.assertFalse(any(call.args[0][1] == "checkout-index" for call in run.call_args_list))

    def test_post_checkout_verification_refuses_unpinned_entry_without_repair(self) -> None:
        """Propagate the original verification error, including when a conversion is also present."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        pinned = path.read_bytes()
        extra = checkout / "extra"
        extra.write_bytes(b"unpinned\n")
        for contents in (pinned, pinned.replace(b"\n", b"\r\n")):
            with self.subTest(contents=contents):
                path.write_bytes(pinned)
                run = self._post_checkout_write(path, contents)
                with self.assertRaises(fetch.FetchError) as caught:
                    fetch.cmd_fetch(self.root, run)
                with self.assertRaises(fetch.FetchError) as ordinary:
                    fetch.cmd_check(self.root, self.runner)
                self.assertIs(type(caught.exception), fetch.FetchError)
                self.assertEqual(str(caught.exception), str(ordinary.exception))
                self.assertEqual(path.read_bytes(), contents)
                self.assertFalse(any(call.args[0][1] == "checkout-index" for call in run.call_args_list))

    def _assert_post_checkout_save_refused(self, path: pathlib.Path, pinned: bytes, edited: bytes) -> None:
        """Save edited bytes just after detach; fetch must refuse them, keep them and run no checkout-index."""
        run = self._post_checkout_write(path, edited)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(fetch.main(["fetch"], root=self.root, run=run), 2)
        self.assertEqual(err.getvalue(),
                         f"ge-mcp fetch: checkout differs from the pin: LICENSE: size {len(edited)} != pinned {len(pinned)}\n")
        self.assertEqual(path.read_bytes(), edited)
        self.assertFalse(any(call.args[0][1] == "checkout-index" for call in run.call_args_list))

    def _post_checkout_write(self, path: pathlib.Path, contents: bytes) -> mock.Mock:
        """Record Git commands and change the selected file just after detach."""
        def write_after_detach(argv, cwd, timeout):
            """Complete a real Git command before introducing the post-checkout bytes."""
            result = self.runner(argv, cwd, timeout)
            if argv[1:3] == ["checkout", "--detach"]:
                path.write_bytes(contents)
            return result

        return mock.Mock(side_effect=write_after_detach)

    def test_interrupted_crlf_repair_retries_and_preserves_a_later_edit(self) -> None:
        """Persist the verified blob before flipping policy and reject new bytes on retry."""
        checkout = fetch.checkout_dir(self.root)
        checkout.parent.mkdir(parents=True)
        self.git(["clone", "-q", "-c", "core.autocrlf=true", str(self.upstream), str(checkout)], self.root)
        path = checkout / "LICENSE"
        converted = FILES["LICENSE"].encode().replace(b"\n", b"\r\n")
        self.assertEqual(path.read_bytes(), converted)
        journal = checkout.parent / fetch.REPAIR_JOURNAL

        def interrupted(argv, cwd, timeout):
            """Interrupt the actual fetch after the policy change and before the index checkout."""
            if argv[1] == "checkout-index":
                self.assertEqual(self.git(["config", "--get", "core.autocrlf"], checkout).strip(), "false")
                self.assertEqual(path.read_bytes(), converted)
                self.assertEqual(json.loads(journal.read_bytes())["LICENSE"],
                                 self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip())
                raise InterruptedError("planted interruption")
            return self.runner(argv, cwd, timeout)

        with self.assertRaisesRegex(fetch.FetchError, r"git checkout-index: cannot start the command: InterruptedError \(UNKNOWN_ERRNO\)\Z"):
            fetch.cmd_fetch(self.root, interrupted)
        edited = b"local edit\r\n"
        path.write_bytes(edited)
        with self.assertRaisesRegex(fetch.FetchError, r"checkout has local edits \(files: 1\); .*again\Z"):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(path.read_bytes(), edited)
        self.assertTrue(journal.is_file())
        path.write_bytes(converted)
        # Also model a path already converted by a partial checkout-index.
        core = "ge_mcp/tools/core.py"
        (checkout / core).write_bytes(FILES[core].encode())
        fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(path.read_bytes(), FILES["LICENSE"].encode())
        self.assertFalse(journal.exists())
        fetch.cmd_check(self.root, self.runner)

    @unittest.skipUnless(os.name == "posix", "requires POSIX executable mode bits")
    def test_crlf_repair_refuses_executable_bit_edit(self) -> None:
        """Converted text does not hide a second local edit to a file's executable mode."""
        checkout = fetch.checkout_dir(self.root)
        checkout.parent.mkdir(parents=True)
        self.git(["clone", "-q", "-c", "core.autocrlf=true", str(self.upstream), str(checkout)], self.root)
        self.git(["config", "core.fileMode", "true"], checkout)
        text = checkout / "LICENSE"
        self.assertIn(b"\r\n", text.read_bytes())
        unchanged = checkout / self.binary_rel
        unchanged.chmod(unchanged.stat().st_mode | stat.S_IXUSR)
        with self.assertRaisesRegex(fetch.FetchError, r"local edits \(files: 1\)"):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertTrue(unchanged.stat().st_mode & stat.S_IXUSR)
        self.assertIn(b"\r\n", text.read_bytes())
        self.git(["config", "core.fileMode", "false"], checkout)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            fetch.cmd_fetch(self.root, self.runner)
        self.assertIn("skipping executable-bit comparison because core.fileMode is false", err.getvalue())
        self.assertNotIn(b"\r\n", text.read_bytes())

    @unittest.skipUnless(os.name == "posix", "requires POSIX executable mode bits")
    def test_existing_cache_refuses_executable_bit_only_edit(self) -> None:
        """A mode-only edit is refused before fetching even when every file's bytes match the pin."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        self.git(["config", "core.fileMode", "true"], checkout)
        target = checkout / self.binary_rel
        target.chmod(target.stat().st_mode | stat.S_IXUSR)
        run = mock.Mock(side_effect=self.runner)
        with self.assertRaisesRegex(fetch.FetchError, r"local edits \(files: 1\)"):
            fetch.cmd_fetch(self.root, run)
        self.assertTrue(target.stat().st_mode & stat.S_IXUSR)
        self.assertFalse(any(call.args[0][:2] == ["git", "fetch"] for call in run.call_args_list))

    def test_binary_cr_removal_is_a_local_edit(self) -> None:
        """Removing a CR from a binary payload refuses fetch and preserves the edit."""
        fetch.cmd_fetch(self.root, self.runner)
        path = fetch.checkout_dir(self.root) / self.binary_rel
        edited = self.binary.replace(b"\r\n", b"\n", 1)
        path.write_bytes(edited)
        with self.assertRaisesRegex(fetch.FetchError, r"local edits \(files: 1\)"):
            fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(path.read_bytes(), edited)

    def test_dirty_tracked_bytes_are_refused_and_preserved(self) -> None:
        """A letter edit or missing final LF is named and preserved before any command that changes the checkout."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        for edited in (b"MIT fixturE\r\n", b"MIT fixture"):
            with self.subTest(edited=edited):
                path.write_bytes(edited)
                run = mock.Mock(side_effect=self.runner)
                with self.assertRaisesRegex(fetch.FetchError, r"local edits \(files: 1\).*restore.*\.cache/ge-mcp/src"):
                    fetch.cmd_fetch(self.root, run)
                self.assertEqual(path.read_bytes(), edited)
                read_only = {"rev-parse", "ls-files", "diff", "ls-tree", "cat-file", "check-attr"}
                config_queries = (
                    ["git", "config", "--bool", "--default=true", "--get", "core.fileMode"],
                    ["git", "config", "--type=bool-or-str", "--default=false", "--get", "core.autocrlf"],
                    ["git", "config", "--default=native", "--get", "core.eol"],
                )
                commands = [call.args[0] for call in run.call_args_list]
                self.assertTrue(all(command[1] in read_only or command in config_queries for command in commands))

    def test_clean_cache_is_not_rematerialized(self) -> None:
        """A second fetch on an already clean checkout verifies without rewriting any tracked file."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        before = path.stat().st_mtime_ns
        with mock.patch.object(fetch, "rematerialize", wraps=fetch.rematerialize) as rewrite:
            fetch.cmd_fetch(self.root, self.runner)
        rewrite.assert_not_called()
        self.assertEqual(path.stat().st_mtime_ns, before)
        fetch.cmd_check(self.root, self.runner)

    def test_fetch_preserves_local_attribute_lines_and_skips_identical_writes(self) -> None:
        """Keep both surrounding rules byte-identical across two fetches and leave an up-to-date file alone."""
        fetch.cmd_fetch(self.root, self.runner)
        attributes = fetch.checkout_dir(self.root) / ".git" / "info" / "attributes"
        self.assertEqual(attributes.read_bytes(), fetch.BYTE_POLICY_BLOCK)
        above = b"*.md diff=markdown\r\n"
        below = b"# local note\xff\n*.txt diff"
        begin, _, rest = fetch.BYTE_POLICY_BLOCK.partition(b"\n")
        attributes.write_bytes(above + begin + b"\n* text\n" + rest.split(b"\n", 1)[1] + below)
        fetch.cmd_fetch(self.root, self.runner)
        self.assertEqual(attributes.read_bytes(), above + below + b"\n" + fetch.BYTE_POLICY_BLOCK)
        with mock.patch.object(fetch, "_publish", wraps=fetch._publish) as publish:
            fetch.cmd_fetch(self.root, self.runner)
        self.assertNotIn(attributes, [call.args[0] for call in publish.call_args_list])
        self.assertEqual(attributes.read_bytes(), above + below + b"\n" + fetch.BYTE_POLICY_BLOCK)

    def test_repair_moves_managed_policy_after_conflicting_local_rule(self) -> None:
        """Restore pinned bytes whether the local CRLF rule was before or after the old block."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        path = checkout / "LICENSE"
        attributes = checkout / ".git" / "info" / "attributes"
        journal = checkout.parent / fetch.REPAIR_JOURNAL
        blob = self.git(["rev-parse", "HEAD:LICENSE"], checkout).strip()
        pinned = path.read_bytes()
        local = b"LICENSE text eol=crlf\n"
        for previous in (local + fetch.BYTE_POLICY_BLOCK, fetch.BYTE_POLICY_BLOCK + local):
            with self.subTest(local_before_block=previous.startswith(local)):
                attributes.write_bytes(previous)
                path.write_bytes(pinned.replace(b"\n", b"\r\n"))
                journal.write_text(json.dumps({"LICENSE": blob}), encoding="ascii")
                fetch.cmd_fetch(self.root, self.runner)
                self.assertEqual(path.read_bytes(), pinned)
                self.assertEqual(attributes.read_bytes(), local + fetch.BYTE_POLICY_BLOCK)
                self.assertFalse(journal.exists())

    def test_fetch_refuses_nonmatching_effective_attributes_before_checkout(self) -> None:
        """Let real Git see a rule added after policy publication and refuse before checkout."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        attributes = checkout / ".git" / "info" / "attributes"
        attributes.unlink()
        publish = fetch._publish

        def append_rule(path, data, **kwargs):
            """Model a concurrent attributes update between the write and the Git check."""
            if path == attributes:
                data += b"LICENSE eol=crlf\n"
            publish(path, data, **kwargs)

        run = mock.Mock(side_effect=self.runner)
        with mock.patch.object(fetch, "_publish", side_effect=append_rule), self.assertRaises(fetch.FetchError) as caught:
            fetch.cmd_fetch(self.root, run)
        self.assertEqual(str(caught.exception), "git check-attr found a ge-mcp byte policy mismatch; expected conversion attributes to be unset")
        self.assertFalse(any(call.args[0][1] in {"checkout-index", "checkout"} for call in run.call_args_list))

    @unittest.skipUnless(os.name == "posix", "a carriage return is only allowed in POSIX filenames")
    def test_real_pin_preserves_carriage_return_in_tracked_name(self) -> None:
        """Both Git lists preserve notes<CR>.txt, whose two bytes are pinned under that exact path."""
        fetch.cmd_fetch(self.root, self.runner)
        checkout = fetch.checkout_dir(self.root)
        name, contents = "notes\r.txt", b"x\n"
        try:
            (checkout / name).write_bytes(contents)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise
            self.skipTest(f"filesystem refuses a carriage-return filename: {exc}")
        self.git(["add", "--", name], checkout)
        self.git(["-c", "user.name=bullshift-test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-q", "-m", "CR filename"], checkout)
        commit = self.git(["rev-parse", "HEAD"], checkout).strip()
        pin = fetch.read_pin(self.root)
        result = fetch.build_pin(checkout, pin, pin["tag"], commit, pin["reviewed"], self.runner)
        self.assertEqual(set(result["files"]), set(FILES) | {self.binary_rel, name})
        self.assertEqual(result["files"][name], {"sha256": hashlib.sha256(contents).hexdigest(), "size": 2})


class RealPin(unittest.TestCase):
    """The committed pin is reproduced byte for byte from the real checkout (read-only git queries)."""

    def test_pin_byte_identity(self) -> None:
        """The committed pin is rebuilt byte for byte from the real checkout, which then passes check."""
        checkout = fetch.checkout_dir(ROOT)
        if not (checkout / ".git").exists():
            self.skipTest("no upstream checkout at .cache/ge-mcp/src (run tools/ge_mcp/fetch.py fetch)")
        pin_file = ROOT / "tools" / "ge_mcp" / "pin.json"
        pin = fetch.read_pin(ROOT)
        built = fetch.build_pin(checkout, pin, pin["tag"], pin["commit"], pin["reviewed"], fetch.subprocess_run)
        self.assertEqual((json.dumps(built, indent=2) + "\n").encode("utf-8"), pin_file.read_bytes())
        fetch.cmd_check(ROOT, fetch.subprocess_run)


if __name__ == "__main__":
    unittest.main()
