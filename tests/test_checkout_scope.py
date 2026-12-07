# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Verify checkout index and attribute handling against isolated Git repositories."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar
from unittest import mock

import tool_loader

tree = tool_loader.load_tool("tools/checkout_scope/tree.py")
# The comprehension visits at most len(os.environ) inherited variables.
FIXTURE_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
# A workflow check returns the working directory or the run-value verdict.
T = TypeVar("T")


def git(cwd: Path, *arguments: str) -> str:
    """Run Git with the fixture's isolated configuration."""
    completed = subprocess.run(
        ["git", *arguments], cwd=cwd, env=FIXTURE_ENV,
        timeout=30, check=True, capture_output=True, text=True,
    )
    return completed.stdout.strip()


def commit(cwd: Path) -> str:
    """Commit the staged fixture and return its object ID."""
    git(cwd, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-m", "Stage checkout fixture")
    return git(cwd, "rev-parse", "HEAD")


class CheckoutScopeTests(unittest.TestCase):
    """Check allowed index entries and reject checkout transformations."""

    def test_shell_comments_start_at_word_boundaries(self) -> None:
        """Keep quoted, escaped and embedded hashes while discarding comments at word boundaries."""
        pip = ["pip", "install", "-r"]
        cases = (
            ("pip install -r fixtures#old/requirements.txt", [*pip, "fixtures#old/requirements.txt"]),
            ("pip install -r ${dir#./}/requirements.txt", [*pip, "${dir#./}/requirements.txt"]),
            ("pip install -r requirements.txt # comment", [*pip, "requirements.txt"]),
            ("echo a;# c", ["echo", "a", ";"]),
            ("""echo '#' "a#b" """, ["echo", "#", "a#b"]),
            (r"echo a\ #b \#c", ["echo", "a #b", "#c"]),
            ("""echo ''#a "b "#c""", ["echo", "#a", "b #c"]),
        )
        # The fixture contains len(cases) placements of a hash.
        for line, words in cases:
            with self.subTest(line=line):
                self.assertEqual(tree.shell_words(line), words)

    def test_mode_and_stage_allow_lists(self) -> None:
        """The two regular modes at stage zero are the only allowed entries."""
        cases = (
            ("100644", 0, None), ("100755", 0, None), ("100664", 0, "mode 100664"),
            ("120000", 0, "mode 120000"), ("160000", 0, "mode 160000"),
            ("100644", 1, "stage 1"), ("100644", 2, "stage 2"), ("100644", 3, "stage 3"),
        )
        # The matrix contains eight mode and stage combinations.
        for mode, stage, diagnostic in cases:
            with self.subTest(mode=mode, stage=stage):
                faults = tree.tree_faults([(mode, stage, "p")], {})
                if diagnostic is None:
                    self.assertEqual(faults, {})
                else:
                    self.assertEqual(set(faults), {"p"})
                    self.assertIn(diagnostic, faults["p"])

    def test_attribute_value_allow_lists(self) -> None:
        """Only absent attributes and an unconfigured unset filter are accepted."""
        cases = (
            ("", None), ("-filter", None), ("filter=unset", None),
            ("filter=unspecified", "unsupported Git attribute filter: 'unspecified'"),
            ("working-tree-encoding=unset", "unsupported Git attribute working-tree-encoding: 'unset'"),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "--template=")
            (root / "p.py").write_text("pass\n", encoding="utf-8")
            git(root, "add", "--", "p.py")
            attrs = root / ".gitattributes"
            # The fixture matrix contains five attribute cases.
            for rule, diagnostic in cases:
                with self.subTest(rule=rule):
                    attrs.write_text(f"p.py {rule}\n" if rule else "", encoding="utf-8")
                    git(root, "add", "--", ".gitattributes")
                    self.assertEqual(self.live_faults(root), {"p.py": diagnostic} if diagnostic else {})
            attrs.write_text("p.py filter=unset\n", encoding="utf-8")
            git(root, "add", "--", ".gitattributes")
            git(root, "config", "filter.unset.clean", "cat")
            self.assertEqual(self.live_faults(root), {"p.py": "unsupported Git attribute filter: 'unset'"})

    def test_attributes_must_agree_in_index_and_worktree(self) -> None:
        """Refuse an attribute visible in only one Git view and name both values."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "--template=")
            attrs = root / ".gitattributes"
            attrs.write_text("", encoding="utf-8")
            (root / "p.py").write_text("pass\n", encoding="utf-8")
            git(root, "add", "--", ".gitattributes", "p.py")
            attrs.write_text("p.py -filter\n", encoding="utf-8")
            self.assertEqual(self.live_faults(root), {
                "p.py": "Git attribute filter differs: index absent, working tree 'unset'",
            })
            git(root, "add", "--", ".gitattributes")
            attrs.write_text("", encoding="utf-8")
            self.assertEqual(self.live_faults(root), {
                "p.py": "Git attribute filter differs: index 'unset', working tree absent",
            })

    def test_minus_filter_and_filter_unset_are_the_same_value(self) -> None:
        """Git prints `unset` for both forms, so mixing them passes only while no filter.unset key exists."""
        pairs = (("p.py -filter", "p.py filter=unset"), ("p.py filter=unset", "p.py -filter"))
        refused = {"p.py": "unsupported Git attribute filter: 'unset'"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "--template=")
            attrs = root / ".gitattributes"
            (root / "p.py").write_text("pass\n", encoding="utf-8")
            # The fixture matrix contains two index and working-tree pairs.
            for indexed, working in pairs:
                with self.subTest(indexed=indexed, working=working):
                    attrs.write_text(f"{indexed}\n", encoding="utf-8")
                    git(root, "add", "--", ".gitattributes", "p.py")
                    attrs.write_text(f"{working}\n", encoding="utf-8")
                    self.assertEqual(self.live_faults(root), {})
            git(root, "config", "filter.unset.clean", "cat")
            # The same two pairs now meet a configured filter named unset.
            for indexed, working in pairs:
                with self.subTest(configured=True, indexed=indexed, working=working):
                    attrs.write_text(f"{indexed}\n", encoding="utf-8")
                    git(root, "add", "--", ".gitattributes")
                    attrs.write_text(f"{working}\n", encoding="utf-8")
                    self.assertEqual(self.live_faults(root), refused)
            attrs.write_text("", encoding="utf-8")
            self.assertEqual(self.live_faults(root), {
                "p.py": "Git attribute filter differs: index 'unset', working tree absent",
            })

    def test_multiple_faults_for_one_path_are_reported_once(self) -> None:
        """Conflicting entries produce one diagnostic for the path."""
        entries = [("120000", 1, "p"), ("100644", 2, "p"), ("100755", 3, "p")]
        self.assertEqual(tree.tree_faults(entries, {}), {"p": "unsupported Git mode 120000"})

    def test_clean_checkout_and_nul_delimited_paths(self) -> None:
        """Tabs, newlines and spaces in a tracked path survive both readers."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            name = "a b\tc\nx.py"
            git(root, "init", "-q", "--template=")
            (root / name).write_text("pass\n", encoding="utf-8")
            git(root, "add", "--", name)
            with mock.patch.object(tree, "git_environment", return_value=FIXTURE_ENV):
                entries = tree.tracked_entries(root)
                values = tree.attribute_faults(root, [name])
            self.assertEqual(entries, [("100644", 0, name)])
            self.assertEqual(values, {})
            self.assertEqual(tree.tree_faults(entries, values), {})

    def test_explicit_git_environment_is_used_by_both_readers(self) -> None:
        """Both readers use the supplied fixture environment for Git."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "--template=")
            (root / ".gitattributes").write_text("*.py filter=lfs\n", encoding="utf-8")
            (root / "source.py").write_text("pass\n", encoding="utf-8")
            git(root, "add", "--", ".gitattributes", "source.py")
            with mock.patch.object(tree, "git_environment", side_effect=AssertionError("fixture environment ignored")):
                with mock.patch.object(tree.subprocess, "run", wraps=subprocess.run) as run:
                    entries = tree.tracked_entries(root, env=FIXTURE_ENV)
                    values = tree.attribute_faults(root, [".gitattributes", "source.py"], env=FIXTURE_ENV)
            self.assertEqual(entries, [("100644", 0, ".gitattributes"), ("100644", 0, "source.py")])
            self.assertEqual(
                tree.tree_faults(entries, values), {"source.py": "unsupported Git attribute filter: 'lfs'"},
            )
            self.assertEqual(run.call_count, 3)
            # Git runs once for the entries and once per attribute view.
            for call in run.call_args_list:
                self.assertIs(call.kwargs["env"], FIXTURE_ENV)

    def test_committed_symlink_and_gitlink(self) -> None:
        """Git index modes expose a symlink and a gitlink before scanning."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "--template=")
            (root / "target.py").write_text("pass\n", encoding="utf-8")
            (root / "link.py").symlink_to("target.py")
            git(root, "add", "--", "target.py", "link.py")
            parent = commit(root)
            git(root, "update-index", "--add", "--cacheinfo", f"160000,{parent},submodule")
            self.assertEqual(self.live_faults(root), {
                "link.py": "unsupported Git mode 120000",
                "submodule": "unsupported Git mode 160000",
            })

    def test_tracked_attributes_refuse_filter_and_encoding(self) -> None:
        """Tracked attributes can request a filter or a worktree encoding."""
        cases = (
            ("* filter=x", "filter", "x", "pass\n".encode("utf-8")),
            ("*.py working-tree-encoding=UTF-16LE", "working-tree-encoding", "UTF-16LE",
             "pass\n".encode("utf-16-le")),
        )
        # There are two checkout transformations in the fixture matrix.
        for rule, attribute, value, source in cases:
            with self.subTest(attribute=attribute), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                git(root, "init", "-q", "--template=")
                (root / ".gitattributes").write_text(rule + "\n", encoding="utf-8")
                (root / "p.py").write_bytes(source)
                git(root, "add", "--", ".gitattributes", "p.py")
                expected = {"p.py": f"unsupported Git attribute {attribute}: {value!r}"}
                if attribute == "filter":
                    expected[".gitattributes"] = expected["p.py"]
                self.assertEqual(self.live_faults(root), expected)

    def workflow_line(self, workflow: str, needle: str, check: Callable[[Path, str, int], T]) -> T:
        """Call a tree workflow check on the first line holding the needle in a temporary workflow."""
        consumer = ".github/workflows/w.yml"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True)
            (root / consumer).write_text(workflow, encoding="utf-8")
            line = workflow[:workflow.index(needle)].count("\n") + 1
            return check(root, consumer, line)

    def directory(self, workflow: str, needle: str = "pip install") -> str:
        """Resolve the working directory of the first line holding the needle in a temporary workflow."""
        return self.workflow_line(workflow, needle, tree.workflow_working_directory)

    def in_run(self, workflow: str, needle: str) -> bool:
        """Report whether the first line holding the needle in a temporary workflow is a run value line."""
        return self.workflow_line(workflow, needle, tree.workflow_line_in_run)

    def test_quoted_workflow_keys_resolve_like_bare_keys(self) -> None:
        """Single and double quotes around a key at every level read as the bare key."""
        template = (
            "jobs:\n  build:\n    steps:\n      - run: pip install -r requirements.txt\n"
            "        working-directory: tools/example\n"
        )
        quoted = (
            ("jobs", "'jobs'"), ("jobs", '"jobs"'), ("build", "'build'"), ("steps", '"steps"'),
            ("- run", "- 'run'"), ("- run", '- "run"'), ("working-directory", '"working-directory"'),
            ("working-directory", "'working-directory'"),
        )
        self.assertEqual(self.directory(template), "tools/example")
        # The fixture contains len(quoted) quoted key positions.
        for bare, key in quoted:
            with self.subTest(key=key):
                self.assertEqual(self.directory(template.replace(bare + ":", key + ":")), "tools/example")
        self.assertEqual(
            self.directory(template.replace("jobs:", "'jobs':").replace("run:", "'run':")), "tools/example",
        )

    def test_quoted_top_level_trigger_key_is_a_key(self) -> None:
        """The quoted trigger key keeps reading as `on`, and a bare and a quoted `on` are duplicates."""
        lines = ["name: x", "'on': push", '"on-x": y', "jobs:", "  a: b"]
        entries = tree.workflow_entries(lines, 0, len(lines))
        self.assertEqual([entry.key for entry in entries], ["name", "on", "on-x", "jobs"])
        self.assertEqual(entries[1].value, "push")
        with self.assertRaisesRegex(ValueError, tree.WORKFLOW_PLACEMENT_ERROR):
            tree.workflow_keys(tree.workflow_entries(["on: a", "'on': b"], 0, 2))

    def test_quoted_and_bare_duplicate_keys_are_refused(self) -> None:
        """A quoted key and its bare spelling in one mapping are one key written twice."""
        base = "{jobs}:\n  build:\n    steps:\n      - run: pip install\n{extra}"
        cases = (
            ("jobs", "'jobs':\n  other: x\n"), ("'jobs'", "jobs:\n  other: x\n"),
            ('"jobs"', "'jobs':\n  other: x\n"),
        )
        # The fixture contains len(cases) duplicate spellings.
        for first, extra in cases:
            with self.subTest(first=first, extra=extra):
                with self.assertRaises(ValueError) as caught:
                    self.directory(base.format(jobs=first, extra=extra))
                self.assertEqual(str(caught.exception), tree.WORKFLOW_PLACEMENT_ERROR)

    def test_malformed_quoted_workflow_keys_are_refused(self) -> None:
        """Mismatched or empty quotes, spaces, escapes and other characters keep the placement error."""
        keys = (
            "'jobs\":", "'':", "'jo bs':", "'jo\\'bs':", '"jo\\"bs":',
            "'jo.bs':", "'jobs'x:", "'jobs'':", "''jobs'':",
        )
        # The fixture contains len(keys) malformed top-level keys.
        for key in keys:
            with self.subTest(key=key):
                workflow = f"{key}\n  x: y\njobs:\n  build:\n    steps:\n      - run: pip install\n"
                with self.assertRaises(ValueError) as caught:
                    self.directory(workflow)
                self.assertEqual(str(caught.exception), tree.WORKFLOW_PLACEMENT_ERROR)

    def test_run_value_lines_are_separated_from_other_keys(self) -> None:
        """Only lines in a step's run value count as run lines; other spans are outside."""
        head = "name: x\n"
        job = "jobs:\n  build:\n"
        cases = (
            ("inline run", head + job + "    steps:\n      - run: pip install\n", True),
            ("first step key", head + job + "    steps:\n      - run: pip install\n        name: n\n", True),
            ("block run", head + job + "    steps:\n      - name: n\n        run: |\n          pip install\n", True),
            ("quoted run", head + job + "    steps:\n      - 'run': pip install\n", True),
            ("step env", head + job + "    steps:\n      - env:\n          H: pip install\n        run: echo\n", False),
            ("step with", head + job + "    steps:\n      - with:\n          h: pip install\n"
             "        run: echo\n", False),
            ("step name", head + job + "    steps:\n      - name: pip install\n        run: echo\n", False),
            ("step without run", head + job + "    steps:\n      - uses: a/b@v1\n        with: pip install\n", False),
            ("job env", head + job + "    env:\n      H: pip install\n    steps:\n      - run: echo\n", False),
            ("job without steps", head + job + "    uses: ./a.yml\n    with:\n      h: pip install\n", False),
            ("top env before jobs", "env:\n  H: pip install\n" + job + "    steps:\n      - run: echo\n", False),
            ("top env after jobs", head + job + "    steps:\n      - run: echo\nenv:\n  H: pip install\n", False),
        )
        # The fixture contains len(cases) line placements.
        for label, workflow, expected in cases:
            with self.subTest(placement=label):
                self.assertEqual(self.in_run(workflow, "pip install"), expected)
                if not expected:
                    with self.assertRaisesRegex(ValueError, tree.WORKFLOW_PLACEMENT_ERROR):
                        self.directory(workflow)

    def test_run_value_check_refuses_unreadable_structure_and_run_forms(self) -> None:
        """Unreadable structure and unsupported run forms still raise, so the scan stays fail-closed."""
        job = "jobs:\n  build:\n    steps:\n"
        cases = (
            ("stray top line", "env:\n  H: pip install\nbad line\n" + job + "      - run: echo\n"),
            ("stray jobs indent", "jobs:\n  build:\n    steps:\n      - run: echo\n x: y\n    env:\n"
                                  "      H: pip install\n"),
            ("missing jobs", "env:\n  H: pip install\n"),
            ("flow run", job + "      - run: &s pip install\n"),
            ("flow mapping step", job + "      - {run: pip install}\n"),
            ("plain multi-line run", job + "      - run: echo\n          pip install\n"),
            ("inline steps", "jobs:\n  build:\n    steps: [pip install]\n"),
            ("duplicate step key", job + "      - run: pip install\n        run: echo\n"),
        )
        # The fixture contains len(cases) unreadable shapes.
        for label, workflow in cases:
            with self.subTest(shape=label):
                with self.assertRaises(ValueError) as caught:
                    self.in_run(workflow, "pip install")
                self.assertEqual(str(caught.exception), tree.WORKFLOW_PLACEMENT_ERROR)

    def command_pairs(self, consumer: str, text: str, needle: str) -> list[tuple[int, str]]:
        """Read the pip words `command_words` returns for the first line holding the needle."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True, exist_ok=True)
            (root / consumer).write_text(text, encoding="utf-8")
            line = text[:text.index(needle)].count("\n") + 1
            words = tree.shell_words(text.split("\n")[line - 1])
            return tree.command_words(root, consumer, line, words, lambda word: word.rsplit("/", 1)[-1] == "pip")

    def test_command_words_drop_print_only_arguments(self) -> None:
        """Print-only arguments are dropped at a listed terminator; every other command or ending is read."""
        cases = (
            ("plain pip", "pip install -r a.txt", [(0, "pip")]),
            ("printf argument", "printf '%s' pip install -r a.txt", []),
            ("echo argument", "echo pip install -r a.txt", []),
            ("pip after semicolon", "echo x; pip install -r a.txt", [(3, "pip")]),
            ("pip around a pipe", "echo pip | pip install -r a.txt", [(1, "pip"), (3, "pip")]),
            ("pipe to shell", "echo pip install -r a.txt | sh", [(1, "pip")]),
            ("redirect to file", "printf pip > out.sh", [(1, "pip")]),
            ("append to file", "printf pip >> out.sh", [(1, "pip")]),
            ("and list", "echo pip install -r a.txt && true", []),
            ("or list", "echo pip install -r a.txt || true", []),
            ("background", "echo pip &", []),
            ("semicolon end", "echo pip; true", []),
            ("dash-prefixed command is not skipped", "- echo pip install -r a.txt", [(2, "pip")]),
            ("run prefix on a shell script", "run: echo pip install", [(2, "pip")]),
            ("assignment then printf", "A=1 printf pip", []),
            ("assignment then pip", "A=1 pip install", [(1, "pip")]),
            ("path names an executable, not the builtin", "/usr/bin/printf pip", [(1, "pip")]),
            ("checkout executable echo", "tools/echo pip install -r a.txt", [(1, "pip")]),
            ("relative executable echo", "./echo pip install -r a.txt", [(1, "pip")]),
            ("backtick substitution with spaces", "echo ` pip install -r a.txt `", [(2, "pip")]),
            ("variable argument", "echo $X pip install -r a.txt", [(2, "pip")]),
            ("backslash kept in single quotes", "echo 'a\\b' pip install -r a.txt", [(2, "pip")]),
            ("dollar-paren substitution", "echo $(pip install -r a.txt)", [(3, "pip")]),
            ("path prefix is not the command", "/usr/bin/xprintf pip", [(1, "pip")]),
            ("xargs stays read", "xargs pip install -r a.txt", [(1, "pip")]),
            ("sudo stays read", "sudo pip install -r a.txt", [(1, "pip")]),
            ("env stays read", "env pip install -r a.txt", [(1, "pip")]),
            ("pip path", "/usr/bin/pip install", [(0, "/usr/bin/pip")]),
        )
        # The fixture contains len(cases) shell lines.
        for label, line, expected in cases:
            with self.subTest(line=label):
                self.assertEqual(self.command_pairs("x.sh", line + "\n", "pip"), expected)
        self.assertEqual(tree.PRINT_ONLY_COMMANDS, ("echo", "printf"))
        self.assertEqual(tree.PRINT_ONLY_TERMINATORS, (";", "&&", "||", "&"))
        self.assertEqual(tree.PRINT_ONLY_ARGUMENT.pattern, r"[A-Za-z0-9 _.,:/=+%@-]*")
        self.assertEqual(tree.SOURCING_COMMANDS, (".", "source", "eval"))
        self.assertEqual(tree.STARTUP_ENVIRONMENT, "BASH_ENV")

    def test_scan_commands_exempt_only_the_bare_print_names(self) -> None:
        """The scan alone, before any consumer check, drops arguments of a bare name and not of a path."""
        self.assertEqual(tree.scan_commands(["echo", "pip", "x"]).dropped, {1, 2})
        self.assertEqual(tree.scan_commands(["printf", "pip"]).commands, [0])
        for command in ("tools/echo", "./echo", "/usr/bin/printf", "xecho"):
            with self.subTest(command=command):
                self.assertEqual(tree.scan_commands([command, "pip"]).dropped, set())
        self.assertEqual(tree.scan_commands(["echo", "a", "`", "pip"]).dropped, set())

    def test_print_arguments_must_match_the_allow_list(self) -> None:
        """Plain words pass the allow-list; a backtick, dollar, backslash, quote, glob or brace fails it."""
        for word in ("pip", "-r", "a.txt", "x=1", "50%", ""):
            with self.subTest(word=word):
                self.assertIsNotNone(tree.PRINT_ONLY_ARGUMENT.fullmatch(word))
        for word in ("`", "$X", "a\\b", "'a'", "*.txt", "{a,b}", "a;b", "a\n"):
            with self.subTest(word=word):
                self.assertIsNone(tree.PRINT_ONLY_ARGUMENT.fullmatch(word))

    def test_command_words_read_everything_when_the_consumer_redefines_print(self) -> None:
        """A function, alias, sourcing, eval or BASH_ENV sign in the consumer keeps the echo line's pip read."""
        line = "echo pip install -r a.txt\n"
        cases = (
            ("function definition", 'echo() { "$@"; }\n'),
            ("function keyword", 'function echo { "$@"; }\n'),
            ("alias", "alias echo=command\n"),
            ("dot", ". ./lib.sh\n"),
            ("source", "source lib.sh\n"),
            ("eval", "eval x\n"),
            ("startup file", "export BASH_ENV=x\n"),
            ("printf function", 'printf() { "$@"; }\n'),
            ("builtin", "builtin echo hi\n"),
        )
        # The fixture contains len(cases) redefinition signs.
        for label, sign in cases:
            with self.subTest(sign=label):
                self.assertEqual(self.command_pairs("x.sh", sign + line, "pip"), [(1, "pip")])
        env = ".github/workflows/w.yml"
        text = "env:\n  BASH_ENV: x\njobs:\n  build:\n    steps:\n      - run: echo pip install -r a.txt\n"
        self.assertEqual(self.command_pairs(env, text, "pip"), [(3, "pip")])

    def test_command_words_read_everything_when_a_line_does_not_tokenize(self) -> None:
        """A definition split by a continuation or a multi-line quote is missed per line.

        The file then loses the exemption.
        """
        line = "echo pip install -r x.txt\n"
        cases = (
            ("continuation", 'ec\\\nho() { "$@"; }\n'),
            ("multi-line quote", "x='a\n'; echo() { \"$@\"; }\n"),
        )
        # The fixture contains len(cases) split definitions.
        for label, head in cases:
            with self.subTest(split=label):
                self.assertEqual(self.command_pairs("x.sh", head + line, "pip"), [(1, "pip")])
        self.assertEqual(self.command_pairs("x.sh", "x=1\n" + line, "pip"), [])
        self.assertEqual(tree.shell_tokens("a 'b"), (["a"], False))
        self.assertFalse(tree.shell_tokens("a\\")[1])
        self.assertEqual(tree.shell_tokens("a 'b'"), (["a", "b"], True))

    def test_command_words_keep_dropping_in_a_consumer_of_print_lines(self) -> None:
        """Print-only lines alone prove nothing redefined; echo lines drop and a pip line is read."""
        text = "echo pip a\necho pip b\nprintf '%s' pip c\npip install -r a.txt\n"
        self.assertEqual(self.command_pairs("x.sh", text, "pip a"), [])
        self.assertEqual(self.command_pairs("x.sh", text, "pip c"), [])
        self.assertEqual(self.command_pairs("x.sh", text, "pip install"), [(0, "pip")])

    def test_command_words_skip_the_workflow_run_prefix(self) -> None:
        """Inline `run:` and `- run:` prefixes are skipped on workflows only, so echo drops there."""
        consumer = ".github/workflows/w.yml"
        head = "jobs:\n  build:\n    steps:\n"
        cases = (
            ("step echo", "      - run: echo pip install -r a.txt\n", []),
            ("step printf", "      - run: printf pip\n", []),
            ("key echo", "      - name: n\n        run: echo pip install -r a.txt\n", []),
            ("step pip", "      - run: pip install -r a.txt\n", [(2, "pip")]),
            ("step echo then pip", "      - run: echo x; pip install -r a.txt\n", [(5, "pip")]),
            ("step echo into shell", "      - run: echo pip install -r a.txt | sh\n", [(3, "pip")]),
            ("step other prefix", "      - run: xargs pip install -r a.txt\n", [(3, "pip")]),
        )
        # The fixture contains len(cases) workflow step shapes.
        for label, step, expected in cases:
            with self.subTest(step=label):
                self.assertEqual(self.command_pairs(consumer, head + step, "pip"), expected)

    def test_command_words_skip_workflow_lines_outside_run(self) -> None:
        """A workflow `name` line yields no pairs, a `run` line yields them, unreadable structure raises."""
        consumer = ".github/workflows/w.yml"
        head = "jobs:\n  build:\n    steps:\n"
        name = head + "      - name: pip install\n        run: echo\n"
        run = head + "      - name: n\n        run: pip install\n"
        self.assertEqual(self.command_pairs(consumer, name, "pip"), [])
        self.assertEqual(self.command_pairs(consumer, run, "pip"), [(1, "pip")])
        with self.assertRaisesRegex(ValueError, tree.WORKFLOW_PLACEMENT_ERROR):
            self.command_pairs(consumer, "run: pip install\n", "pip")
        block = head + "      - run: |\n          echo pip install\n          pip install\n"
        self.assertEqual(self.command_pairs(consumer, block, "pip"), [])
        self.assertEqual(self.command_pairs(consumer, block, "          pip"), [(0, "pip")])

    def live_faults(self, cwd: Path) -> dict[str, str]:
        """Read the fixture index and its effective attributes."""
        with mock.patch.object(tree, "git_environment", return_value=FIXTURE_ENV):
            entries = tree.tracked_entries(cwd)
            # The comprehension visits at most len(entries) index entries.
            paths = [path for _, _, path in entries]
            return tree.tree_faults(entries, tree.attribute_faults(cwd, paths))
