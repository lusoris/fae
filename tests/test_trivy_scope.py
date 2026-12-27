# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check Trivy's scope and run the secret scanner against isolated Git fixtures."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import scope_helpers
import tool_loader

scan = tool_loader.load_tool("tools/trivy_scan/scan.py")
IMPORT_SETTINGS = tuple(sorted(scan.tree.PYTHON_IMPORT_SETTINGS))
ROOT = Path(__file__).resolve().parent.parent
# The comprehension visits len(os.environ) inherited variables.
FIXTURE_ENV = {
    name: value for name, value in os.environ.items()
    if not name.startswith("GIT_") and name not in scan.tree.PYTHON_IMPORT_SETTINGS
}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
TOKEN_PATHS = (
    "sample.dist-info/a.py", "tests/a.py", "examples/a.py", "sub/vendor/a.py",
    "usr/share/a.py", "sub/locales/a.py", "README.md", "opt/yarn-v1.2/a.py",
    "usr/local/go/a.py", "usr/local/lib/python3.10/a.py", "usr/lib/gems/a.py",
    "usr/src/wordpress/a.py", "var/log/anaconda/a.py",
)
BINARY = bytes(range(32))

VERSION_LINE = 'env -i PATH=/usr/bin:/bin HOME="$HOME" "${bin_dir}/trivy" --version'
BIN_DIR_LINE = 'bin_dir="$(tail -n 1 "${GITHUB_PATH}")"'
INSTALL_STEP = "Install Trivy v0.76.2"
INSTALL_STEP_TEXT = (
    "      - name: Install Trivy v0.76.2\n"
    "        if: github.event.pull_request.draft != true\n"
    "        shell: bash\n"
    "        env:\n"
    "          ARCHIVE_SHA256: >-\n"
    "            bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf\n"
    "        run: |\n"
    "          set -euo pipefail\n"
    "          bash tools/release_install/install.sh \\\n"
    "            trivy \\\n"
    "            https://github.com/aquasecurity/trivy/releases/download/v0.76.2 \\\n"
    "            trivy_0.76.2_Linux-64bit.tar.gz \\\n"
    "            trivy_0.76.2_checksums.txt \\\n"
    '            "${ARCHIVE_SHA256}"\n'
    f"          {BIN_DIR_LINE}\n"
    f"          {VERSION_LINE}\n"
)


def indent_of(line: str) -> int:
    """Count the leading spaces of a line."""
    return len(line) - len(line.lstrip(" "))


def step_block(workflow: str, step_name: str) -> str:
    """Return the physical lines of one named workflow step, trailing blank lines stripped."""
    lines = workflow.split("\n")
    # The workflow supplies len(lines) physical lines.
    starts = [number for number, line in enumerate(lines) if line.strip() == f"- name: {step_name}"]
    if len(starts) != 1:
        raise AssertionError("expected exactly one workflow step with the requested name")
    start = starts[0]
    step_indent = indent_of(lines[start])
    stop = len(lines)
    # The step ends at the next non-empty line at or above step_indent.
    for number in range(start + 1, len(lines)):  # bound: len(lines) workflow lines
        if lines[number].strip() and indent_of(lines[number]) <= step_indent:
            stop = number
            break
    return "\n".join(lines[start:stop]).rstrip("\n") + "\n"


def run_lines(workflow: str, step_name: str) -> list[str]:
    """Return the stripped, non-empty, non-comment lines of one step's `run: |` block scalar.

    The step is resolved by step_block; its `run: |` key must appear inside that step, and the block is
    the lines indented at least as deep as its first non-empty line, which must be deeper than the key.
    A missing step or key raises AssertionError.
    """
    lines = step_block(workflow, step_name).rstrip("\n").split("\n")
    key = next((idx for idx, line in enumerate(lines[1:], start=1) if line.strip() == "run: |"), None)
    if key is None:
        raise AssertionError("expected a run block scalar in the requested workflow step")
    key_indent = indent_of(lines[key])
    block_indent = None
    collected = []
    # The block ends at the last of the len(lines) lines.
    for line in lines[key + 1:]:
        if not line.strip():
            continue
        if block_indent is None:
            block_indent = indent_of(line)
        if block_indent <= key_indent or indent_of(line) < block_indent:
            break
        if not line.strip().startswith("#"):
            collected.append(line.strip())
    return collected


class TrivyScopeTests(unittest.TestCase):
    """Check coverage decisions and refusal of conflicting scanner options."""

    def setUp(self) -> None:
        """Remove inherited Python import settings via scope_helpers.clear_import_settings."""
        scope_helpers.clear_import_settings(self, IMPORT_SETTINGS)

    def test_setup_removes_inherited_import_settings(self) -> None:
        """TrivyScopeTests.setUp clears every inherited Python import variable."""
        with mock.patch.dict(os.environ, dict.fromkeys(IMPORT_SETTINGS, "inherited")):
            case = TrivyScopeTests("test_pip_lock_coverage")
            case.setUp()
            try:
                self.assertTrue(set(IMPORT_SETTINGS).isdisjoint(os.environ))
            finally:
                case.doCleanups()

    def test_secret_coverage_requires_ten_bytes(self):
        covered = "scanned.txt"
        small = "nine.txt"
        missing = "ten.txt"
        binary = "known.bin"
        sizes = {covered: 20, small: 9, missing: 10, binary: 64}
        self.assertEqual(scan.coverage_faults(set(sizes), sizes, {covered}, (binary,)), [missing])

    def test_binary_exemptions_match_the_tracked_binary_files(self) -> None:
        """Every tracked file with a NUL that needs a secret scan is exempt by name, and every exemption is tracked."""
        listed = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, env=FIXTURE_ENV, capture_output=True, check=True, timeout=60,
        ).stdout
        tracked = {os.fsdecode(name) for name in listed.split(b"\0") if name}
        binary = set()
        for path in tracked:  # bound: the tracked files of the checkout
            file = ROOT / path
            if file.is_file() and not file.is_symlink():
                data = file.read_bytes()
                if len(data) >= scan.MIN_SECRET_BYTES and b"\0" in data:
                    binary.add(path)
        self.assertEqual(sorted(binary - set(scan.BINARY_PATHS)), [], "binary files without an exemption")
        self.assertEqual(sorted(set(scan.BINARY_PATHS) - tracked), [], "exemptions of untracked files")

    def test_stale_binary_exemptions(self):
        sizes = {"scanned.bin": 20}
        self.assertEqual(
            scan.coverage_faults(set(sizes), sizes, set(sizes), ("untracked.bin", "scanned.bin")),
            ["scanned.bin", "untracked.bin"],
        )

    def test_pip_lock_coverage(self):
        tracked = {"a/requirements.txt", "requirements-test.txt", "README.md"}
        self.assertEqual(scan.lock_faults(tracked, {"requirements-test.txt", "README.md"}), ["a/requirements.txt"])
        self.assertEqual(scan.lock_faults(tracked, tracked - {"README.md"}), [])
        extra = "nested/requirements-dev.txt"
        self.assertEqual(scan.lock_faults(tracked | {extra}, tracked | {extra}), [extra])

    def test_consumed_repository_locks_pass(self) -> None:
        """Check the three repository workflow pip locks and skip the Trivy step with no pip install."""
        locks = {
            ".config/docs/requirements.txt",
            ".config/reuse/requirements.txt",
            ".config/semgrep/requirements.txt",
        }
        tracked = locks | {
            ".github/workflows/pages.yml",
            ".github/workflows/reuse.yml",
            ".github/workflows/semgrep.yml",
            ".github/workflows/trivy.yml",
        }
        self.assertTrue(scan.consumer_locks_ok(ROOT, tracked, locks))
        # None of the three workflow locks may be absent from the pip report.
        for path in sorted(locks):
            output = io.StringIO()
            with self.subTest(path=path), contextlib.redirect_stdout(output):
                self.assertFalse(scan.consumer_locks_ok(ROOT, tracked, locks - {path}))
            self.assertIn(repr(path), output.getvalue())

    def test_scan_requires_each_consumed_lock(self) -> None:
        """Fail the scan for missing coverage or tracking across supported pip lock forms."""
        commands = (
            "pip install -r locks/deps.txt",
            "pip3 install --requirement=locks/deps.txt",
            "python3 -m pip install -c locks/deps.txt",
            "pip install " + "\\" + "\n  --constraint=locks/deps.txt",
            "pip install -rlocks/deps.txt",
            "pip install --constr=locks/deps.txt",
            "pip install --requirem locks/deps.txt",
            "pip --isolated install -r locks/deps.txt",
            "python3 -m pip --cache-dir build/cache -q install -r locks/deps.txt",
            "pip3 --cache-dir=build/cache -vv -qq install -r locks/deps.txt",
            "pip install -Ur locks/deps.txt",
            "pip install -qUrlocks/deps.txt",
            "python3 -m pip install -IUc locks/deps.txt",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            consumer, lock = "install.sh", "locks/deps.txt"
            (root / lock).parent.mkdir()
            (root / lock).write_text("jinja2==2.10\n", encoding="utf-8")
            template = {"SchemaVersion": 2, "ArtifactName": ".", "ArtifactType": "filesystem"}
            covered = dict(template, Results=[{"Target": lock, "Class": "lang-pkgs", "Type": "pip"}])
            # The fixture matrix contains len(commands) pip install forms.
            for command in commands:
                (root / consumer).write_text(f"# pip install -r ignored.txt\n{command}\n", encoding="utf-8")
                # Each install form has three tracking and pip coverage combinations.
                for tracked, report, expected in (
                    ({consumer, lock}, covered, 0), ({consumer, lock}, template, 1), ({consumer}, covered, 1),
                ):
                    run = subprocess.CompletedProcess("trivy", 0, json.dumps(report).encode())
                    output = io.StringIO()
                    with self.subTest(command=command, tracked=tracked, expected=expected):
                        with (
                            mock.patch.object(scan, "tracked_paths", return_value=tracked),
                            mock.patch.object(scan, "tracked_sizes", return_value={}),
                            mock.patch.object(scan, "BINARY_PATHS", ()),
                            mock.patch.object(scan, "coverage_targets", return_value=(tracked, set())),
                            mock.patch.object(scan, "run_trivy", return_value=run),
                            contextlib.redirect_stdout(output),
                        ):
                            self.assertEqual(scan.scan_checkout(root, root, "vuln,secret", FIXTURE_ENV), expected)
                        if expected:
                            self.assertIn(f"::error::{consumer}:2: pip lock {lock!r}", output.getvalue())

    def shell_locks_ok(self, text: str) -> bool:
        """Run the consumer lock check on one tracked shell script whose example.txt is no pip target."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "install.sh").write_text(text, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                return scan.consumer_locks_ok(root, {"install.sh", "example.txt"}, set())

    def test_print_only_commands_name_no_pip_install(self) -> None:
        """Pip words after echo or printf only print; the same words as a command need coverage."""
        self.assertTrue(self.shell_locks_ok("printf '%s' pip install -r example.txt\n"))
        self.assertTrue(self.shell_locks_ok("echo pip install -r example.txt\n"))
        self.assertFalse(self.shell_locks_ok("pip install -r example.txt\n"))
        self.assertFalse(self.shell_locks_ok("python3 -m pip install -r example.txt\n"))
        self.assertFalse(self.shell_locks_ok("echo x; pip install -r example.txt\n"))
        self.assertFalse(self.shell_locks_ok("xargs pip install -r example.txt\n"))
        self.assertFalse(self.shell_locks_ok("echo pip install -r example.txt | sh\n"))

    def test_pip_short_option_clusters_follow_optparse(self) -> None:
        """Short option clusters name locks as pip's optparse reads them; an unlisted letter raises."""
        cases = (
            (["-Ur", "a.txt"], ["a.txt"]),
            (["-qUra.txt"], ["a.txt"]),
            (["-Ic", "b.txt", "-r", "a.txt"], ["b.txt", "a.txt"]),
            (["-ir", "a.txt"], []),
            (["-e", "."], []),
            (["-U", "-qq", "-v"], []),
            (["-Ur"], [""]),
            (["-c=a.txt"], ["=a.txt"]),
            (["--cons=a.txt", "--requ", "b.txt"], ["a.txt", "b.txt"]),
            (["--requirement", "a.txt", "--re", "b.txt"], ["a.txt", "b.txt"]),
            (["--require-hashes", "--report", "r.json", "--compile", "--co", "c.txt"], ["c.txt"]),
            (["--r"], [""]),
            (["--", "x"], []),
        )
        # The fixture contains len(cases) argument lists.
        for words, expected in cases:
            with self.subTest(words=words):
                self.assertEqual(list(scan.pip_lock_arguments(words)), expected)
        # The fixture contains three clusters with an unlisted letter and two script-requirement spellings.
        for word in ("-Zr", "-1", "-Uxr", "--requirements-from-script", "--requirements=a.py"):
            with self.subTest(word=word), self.assertRaises(ValueError):
                list(scan.pip_lock_arguments([word, "a.txt"]))
        self.assertFalse(self.shell_locks_ok("pip install -Zr example.txt\n"))
        self.assertFalse(self.shell_locks_ok("pip install -Ur example.txt\n"))
        self.assertTrue(self.shell_locks_ok("pip install -Ue .\n"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # The fixture holds an attached form pip reads as written and one carrying optparse's literal "=".
            for command, expected in (("pip install -cx.txt\n", True), ("pip install -c=x.txt\n", False)):
                (root / "install.sh").write_text(command, encoding="utf-8")
                output = io.StringIO()
                with self.subTest(command=command), contextlib.redirect_stdout(output):
                    self.assertEqual(scan.consumer_locks_ok(root, {"install.sh", "x.txt"}, {"x.txt"}), expected)
                self.assertEqual("'=x.txt'" in output.getvalue(), not expected)

    def test_pip_option_values_never_hide_a_lock(self) -> None:
        """Skip the value of every value-taking pip option, so a value such as -Ur cannot hide the lock pip reads."""
        cases = (
            (["--target", "-Ur", "--requirement=a.txt"], ["a.txt"]),
            (["--tar", "-Ur", "--requirement=a.txt"], ["a.txt"]),
            (["-t", "-Ur", "-r", "a.txt"], ["a.txt"]),
            (["-C", "-r", "--constraint", "a.txt"], ["a.txt"]),
            (["--index-url", "-r", "a.txt"], []),
            (["--root", "-c", "a.txt"], []),
            (["--target=-Ur", "-r", "a.txt"], ["a.txt"]),
            (["--root-user-action", "ignore", "-r", "a.txt"], ["a.txt"]),
        )
        # The fixture contains len(cases) argument lists.
        for words, expected in cases:
            with self.subTest(words=words):
                self.assertEqual(list(scan.pip_lock_arguments(words)), expected)
        # The fixture contains one unlisted, one ambiguous and one overlong long option; pip refuses all three.
        for word in ("--no-such-option", "--no", "--target-dir"):
            with self.subTest(word=word), self.assertRaises(ValueError):
                list(scan.pip_lock_arguments([word, "a.txt"]))
        decoy = "--requirement=/tmp/requirements.txt"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # The fixture holds a long and a short value option whose value is a lock cluster.
            for command in (f"pip install --target -Ur {decoy}\n", f"pip install -t -Ur {decoy}\n"):
                (root / "install.sh").write_text(command, encoding="utf-8")
                output = io.StringIO()
                with self.subTest(command=command), contextlib.redirect_stdout(output):
                    self.assertFalse(scan.consumer_locks_ok(root, {"install.sh", decoy}, {decoy}))
                    self.assertIn("pip lock '/tmp/requirements.txt'", output.getvalue())

    def test_replaced_or_substituted_print_commands_name_pip_install(self) -> None:
        """A redefined echo, a checkout executable and a backtick substitution run pip, so they fail like pip."""
        plain = "pip install -r example.txt\n"
        self.assertFalse(self.shell_locks_ok(plain))
        for label, text in (
            ("function", 'echo() { "$@"; }\necho pip install -r example.txt\n'),
            ("backtick", "echo ` pip install -r example.txt `\n"),
            ("checkout executable", "tools/echo pip install -r example.txt\n"),
            ("split definition", 'ec\\\nho() { "$@"; }\necho pip install -r example.txt\n'),
        ):
            with self.subTest(form=label):
                self.assertFalse(self.shell_locks_ok(text))

    def test_unknown_pip_global_option_is_refused(self) -> None:
        """Name an unsupported global option before checking the subcommand."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "install.sh").write_text("pip --no-such-option install -r x.txt\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertFalse(scan.consumer_locks_ok(root, {"install.sh"}, set()))
        self.assertEqual(
            output.getvalue(),
            "::error::install.sh:1: unsupported pip option '--no-such-option' before the subcommand\n",
        )

    def test_pip_locks_resolve_from_workflow_working_directory(self) -> None:
        """Resolve step, job and workflow directories in precedence order and require the effective lock."""
        consumer = ".github/workflows/install.yml"
        lock = "tools/example/requirements.txt"
        defaults = "defaults:\n  run:\n    working-directory: tools/example\n"
        jobs = "jobs:\n  build:\n"
        steps = "    steps:\n      - run: pip install -r requirements.txt\n"
        job_defaults = "    defaults:\n      run:\n        working-directory: tools/example\n"
        step_directory = "        working-directory: tools/example\n"
        cases = {
            "step": jobs + steps + step_directory,
            "job": jobs + job_defaults + steps,
            "workflow": defaults + jobs + steps,
            "step overrides job": jobs + job_defaults.replace("tools/example", "other") + steps + step_directory,
            "job overrides workflow": defaults.replace("tools/example", "other") + jobs + job_defaults + steps,
            "job defaults after steps": jobs + steps + job_defaults,
            "block run": jobs + steps.replace("run: pip", "run: |-\n          pip") + step_directory,
            "preceding step": jobs + steps.replace("      - run:", "      - name: First step\n"
                                                   "        working-directory: other\n      - run:") + step_directory,
            "literal with comment": jobs + steps + '        working-directory: "./tools/example" # directory\n',
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True)
            # The fixture has len(cases) working-directory placements.
            for label, workflow in cases.items():
                with self.subTest(placement=label):
                    (root / consumer).write_text(workflow, encoding="utf-8")
                    line = workflow[:workflow.index("pip install")].count("\n") + 1
                    self.assertTrue(scan.consumer_locks_ok(root, {consumer, lock}, {lock}))
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        root_lock = {"requirements.txt"}
                        self.assertFalse(scan.consumer_locks_ok(root, {consumer} | root_lock, root_lock))
                    self.assertIn(f"::error::{consumer}:{line}: pip lock {lock!r}", output.getvalue())

    def test_shell_script_beside_workflows_resolves_locks_from_root(self) -> None:
        """A shell script in the workflows directory still resolves pip locks from the checkout root."""
        consumer = ".github/workflows/install.sh"
        lock = "requirements.txt"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True)
            (root / consumer).write_text(f"pip install -r {lock}\n", encoding="utf-8")
            self.assertTrue(scan.consumer_locks_ok(root, {consumer, lock}, {lock}))

    def test_pip_locks_refuse_unsupported_workflow_paths_and_structures(self) -> None:
        """Name the install line when its directory or YAML placement cannot be resolved."""
        consumer = ".github/workflows/install.yml"
        steps = "jobs:\n  build:\n    steps:\n"
        run = "      - run: pip install -r requirements.txt\n"
        cases = (
            (steps + run + '        working-directory: ${{ runner.temp }}\n', "working-directory"),
            (steps + run + "        working-directory: ../x\n", "working-directory"),
            (steps + run + "        working-directory: /tmp\n", "working-directory"),
            (steps + run.replace("requirements.txt", "../../requirements.txt"), "pip lock"),
            (steps + run.replace("      ", "\t"), "cannot place command"),
            (steps + "      - {run: pip install -r requirements.txt}\n", "cannot place command"),
            (steps.replace("steps:", "steps: [") + run + "    ]\n", "cannot place command"),
            (steps.replace("build:", "build: &build") + run, "cannot place command"),
            (steps + run.replace("run: pip", "run: &script pip"), "cannot place command"),
            (steps + run + "        working-directory: *dir\n", "working-directory"),
            (steps + run + "        <<: *common\n", "cannot place command"),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True)
            # The fixture exercises len(cases) unsupported paths and YAML shapes.
            for workflow, diagnostic in cases:
                with self.subTest(workflow=workflow):
                    (root / consumer).write_text(workflow, encoding="utf-8")
                    line = workflow[:workflow.index("pip install")].count("\n") + 1
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        tracked = {consumer, "requirements.txt"}
                        self.assertFalse(scan.consumer_locks_ok(root, tracked, {"requirements.txt"}))
                    self.assertIn(f"::error::{consumer}:{line}:", output.getvalue())
                    self.assertIn(diagnostic, output.getvalue())

    def locks_result(self, workflow: str, tracked: set[str], covered: set[str]) -> tuple[bool, str]:
        """Run the consumer lock check on a temporary workflow and return the verdict and its output."""
        consumer = ".github/workflows/install.yml"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / consumer).parent.mkdir(parents=True)
            (root / consumer).write_text(workflow, encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                verdict = scan.consumer_locks_ok(root, tracked | {consumer}, covered)
        return verdict, output.getvalue()

    def test_pip_version_and_help_checks_install_nothing(self) -> None:
        """Version and help options before the subcommand give no lock paths and no error."""
        steps = "jobs:\n  build:\n    steps:\n      - run: "
        # The fixture contains four pip version and help spellings.
        for option in ("--version", "-V", "--help", "-h"):
            with self.subTest(option=option):
                self.assertEqual(scan.pip_install_arguments([option]), [])
                self.assertEqual(scan.pip_install_arguments([option, "install", "-r", "x.txt"]), [])
                self.assertEqual(self.locks_result(f"{steps}pip {option}\n", set(), set()), (True, ""))
                self.assertEqual(
                    self.locks_result(f"{steps}pip {option} install -r missing.txt\n", set(), set()), (True, ""),
                )
        self.assertEqual(scan.pip_install_arguments(["--isolated", "--version", "install"]), [])
        self.assertEqual(scan.PIP_TERMINAL_OPTIONS, frozenset({"-V", "--version", "-h", "--help"}))

    def test_pip_global_flags_still_reach_the_install_lock_check(self) -> None:
        """A listed global flag does not hide the lock, and an unlisted lookalike is refused."""
        workflow = "jobs:\n  build:\n    steps:\n      - run: pip --isolated install -r requirements.txt\n"
        self.assertEqual(
            scan.pip_install_arguments(["--isolated", "install", "-r", "requirements.txt"]), ["-r", "requirements.txt"],
        )
        self.assertEqual(self.locks_result(workflow, {"requirements.txt"}, {"requirements.txt"}), (True, ""))
        verdict, output = self.locks_result(workflow, set(), set())
        self.assertFalse(verdict)
        self.assertEqual(
            output,
            "::error::.github/workflows/install.yml:4: pip lock 'requirements.txt' must be tracked and reported "
            "as a pip target\n",
        )
        verdict, output = self.locks_result(workflow.replace("--isolated", "--verbose-x"), set(), set())
        self.assertFalse(verdict)
        self.assertEqual(
            output,
            "::error::.github/workflows/install.yml:4: unsupported pip option '--verbose-x' before the subcommand\n",
        )
        for word in ("--versions", "-Vx", "--helps"):
            with self.subTest(word=word), self.assertRaises(ValueError):
                scan.pip_install_arguments([word])

    def test_pip_text_outside_run_values_is_not_an_install(self) -> None:
        """Pip words in env, with or name values are skipped; the same text in run still fails."""
        job = "jobs:\n  build:\n"
        cases = {
            "step env": job + "    steps:\n      - name: x\n        env:\n"
                              "          HELP: pip install -r requirements.txt\n"
                              "        run: echo \"$HELP\"\n",
            "job env": job + "    env:\n      HELP: pip install -r requirements.txt\n    steps:\n      - run: echo\n",
            "top env before jobs": (
                "env:\n  HELP: pip install -r requirements.txt\n" + job + "    steps:\n      - run: echo\n"
            ),
            "top env after jobs": (
                job + "    steps:\n      - run: echo\nenv:\n  HELP: pip install -r requirements.txt\n"
            ),
            "step with": job + "    steps:\n      - uses: a/b@v1\n        with:\n"
                               "          help: pip install -r requirements.txt\n",
            "step name": job + "    steps:\n      - name: pip install -r requirements.txt\n        run: echo\n",
        }
        # The fixture contains len(cases) placements outside a run value.
        for label, workflow in cases.items():
            with self.subTest(placement=label):
                self.assertEqual(self.locks_result(workflow, set(), set()), (True, ""))
        run = job + "    steps:\n      - run: pip install -r missing.txt\n"
        verdict, output = self.locks_result(run, set(), set())
        self.assertFalse(verdict)
        self.assertEqual(
            output,
            "::error::.github/workflows/install.yml:4: pip lock 'missing.txt' must be tracked and reported as a "
            "pip target\n",
        )
        block = job + "    steps:\n      - run: |\n          echo\n          pip install -r missing.txt\n"
        self.assertEqual(self.locks_result(block, set(), set())[0], False)

    def test_pip_text_with_unreadable_workflow_structure_still_fails(self) -> None:
        """A pip line in a workflow whose structure cannot be read raises the placement error."""
        cases = (
            "env:\n  HELP: pip install -r requirements.txt\nbad line\njobs:\n  build:\n    steps:\n      - run: echo\n",
            "jobs:\n  build:\n    env:\n      HELP: pip install -r requirements.txt\n x: y\n"
            "    steps:\n      - run: echo\n",
            "env:\n  HELP: pip install -r requirements.txt\n",
        )
        # The fixture contains len(cases) unreadable structures.
        for workflow in cases:
            with self.subTest(workflow=workflow):
                verdict, output = self.locks_result(workflow, set(), set())
                self.assertFalse(verdict)
                self.assertRegex(
                    output,
                    r"::error::.github/workflows/install.yml:[0-9]+: "
                    r"cannot place command in a block-style workflow run step\n",
                )

    def check_install_version(self, workflow: str) -> None:
        """Pin the exact Trivy install step block and require bin_dir lookup before the isolated version check.

        Archive download, sha256sum verification, extraction and GITHUB_PATH publication moved to
        tools/release_install/install.sh and are tested in tests/test_release_install.py.
        """
        install = run_lines(workflow, INSTALL_STEP)
        self.assertIn(VERSION_LINE, install)
        self.assertIn(BIN_DIR_LINE, install)
        self.assertLess(install.index(BIN_DIR_LINE), install.index(VERSION_LINE))
        self.assertEqual(step_block(workflow, INSTALL_STEP), INSTALL_STEP_TEXT)

    def test_workflow_uses_allow_list_and_fixture_isolation(self) -> None:
        """The install check and same-process fixture scan use their respective isolated environments."""
        workflow = (ROOT / ".github/workflows/trivy.yml").read_text(encoding="utf-8")
        self.check_install_version(workflow)
        planted = workflow.split("- name: Check that Trivy rejects planted findings", 1)[1].split("- name:", 1)[0]
        self.assertEqual(planted.count("python3 -I -B"), 1)
        self.assertIn('env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")', planted)
        self.assertIn('subprocess.run([*git, *args], env=env,', planted)
        self.assertIn('raise SystemExit(scan["main"](git_env=env))', planted)

    def test_run_lines_counts_only_command_lines_of_one_block(self) -> None:
        """Comments, trailing comments, a missing key, reordered lines and step edits fail check_install_version."""
        workflow = (ROOT / ".github/workflows/trivy.yml").read_text(encoding="utf-8")
        self.assertEqual(run_lines(workflow, INSTALL_STEP).count(VERSION_LINE), 1)
        indent = " " * 10
        commented = workflow.replace(f"{indent}{VERSION_LINE}\n", f"{indent}# {VERSION_LINE}\n")
        self.assertNotEqual(commented, workflow)
        self.assertNotIn(VERSION_LINE, run_lines(commented, INSTALL_STEP))
        trailing = workflow.replace(f"{indent}{VERSION_LINE}\n", f"{indent}true  # {VERSION_LINE}\n")
        self.assertNotEqual(trailing, workflow)
        self.assertNotIn(VERSION_LINE, run_lines(trailing, INSTALL_STEP))
        self.assertIn(f"true  # {VERSION_LINE}", run_lines(trailing, INSTALL_STEP))
        self.check_install_version(workflow)
        bin_line = f"{indent}{BIN_DIR_LINE}\n"
        reordered = workflow.replace(
            f"{bin_line}{indent}{VERSION_LINE}\n", f"{indent}{VERSION_LINE}\n{bin_line}",
        )
        wrong_archive = workflow.replace("trivy_0.76.2_Linux-64bit.tar.gz", "other_archive.tar.gz", 1)
        # Each altered workflow violates the pinned step or isolated version command.
        for altered in (commented, trailing, reordered, wrong_archive):  # bound: four altered workflows
            self.assertNotEqual(altered, workflow)
            with self.assertRaises(AssertionError):
                self.check_install_version(altered)
        keyless = workflow.replace(
            "        run: |\n          set -euo pipefail\n",
            "        run: true\n",
            1,
        )
        self.assertNotEqual(keyless, workflow)
        with self.assertRaises(AssertionError) as raised:
            run_lines(keyless, INSTALL_STEP)
        self.assertEqual(str(raised.exception), "expected a run block scalar in the requested workflow step")
        with self.assertRaises(AssertionError) as raised:
            run_lines(workflow, "No such step")
        self.assertEqual(str(raised.exception), "expected exactly one workflow step with the requested name")

    def test_run_lines_block_ends_at_a_shallower_line(self) -> None:
        """A line indented one space less than the block content ends the block."""
        workflow = (
            "steps:\n"
            "  - name: S\n"
            "    run: |\n"
            "      first\n"
            "\n"
            "      # note\n"
            "      second\n"
            "     shallow\n"
            "      after\n"
            "  - name: T\n"
            "    run: |\n"
            "      other\n"
        )
        self.assertEqual(run_lines(workflow, "S"), ["first", "second"])
        self.assertEqual(run_lines(workflow, "T"), ["other"])

    def test_run_lines_step_ends_at_a_parent_key(self) -> None:
        """A key at or above the step's indent ends the step, so a later `run: |` is not taken."""
        workflow = "steps:\n  - name: S\n    uses: x\nnext:\n    run: |\n      other\n"
        with self.assertRaises(AssertionError) as raised:
            run_lines(workflow, "S")
        self.assertEqual(str(raised.exception), "expected a run block scalar in the requested workflow step")

    def test_disabled_allow_rules_match_pinned_trivy(self) -> None:
        """Pin the exact order of the thirteen Trivy 0.76.2 path allow-rule IDs."""
        self.assertEqual(scan.DISABLED_ALLOW_RULES, (
            "dist-info", "tests", "examples", "vendor", "usr-dirs", "locale-dir", "markdown",
            "node.js", "golang", "python", "rubygems", "wordpress", "anaconda-log",
        ))

    def test_trivy_override_name_boundaries(self):
        self.assertEqual(scan.trivy_overrides({"PATH": "x"}), [])
        self.assertEqual(scan.trivy_overrides({"TRIVY": "x", "XTRIVY_A": "x"}), [])
        self.assertEqual(scan.trivy_overrides({"TRIVY_SKIP_FILES": "x", "TRIVY_": "y"}), ["TRIVY_", "TRIVY_SKIP_FILES"])

    def test_trivy_override_stops_before_scan_and_omits_value(self):
        overrides = {"TRIVY_SKIP_FILES": "omitted-value", "TRIVY_CACHE_DIR": "another-omitted-value"}
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": "dummy", **overrides}), contextlib.redirect_stdout(output):
            with mock.patch.object(scan, "scan_checkout") as checkout:
                self.assertEqual(scan.main(), 1)
        checkout.assert_not_called()
        self.assertIn("::error::remove inherited Trivy option TRIVY_SKIP_FILES", output.getvalue().splitlines())
        self.assertIn("::error::remove inherited Trivy option TRIVY_CACHE_DIR", output.getvalue().splitlines())
        self.assertNotIn("omitted-value", output.getvalue())

    def test_empty_cache_stops_before_scan(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": ""}), contextlib.redirect_stdout(output):
            with mock.patch.object(scan, "scan_checkout") as checkout:
                self.assertEqual(scan.main(), 1)
        checkout.assert_not_called()
        self.assertIn("::error::FAE_TRIVY_CACHE must name a cache directory", output.getvalue())

    @unittest.skipUnless(
        os.name == "posix", "the trivy stub is a shebang script found on PATH; Windows cannot launch it")
    def test_scan_reports_bounded_redacted_trivy_errors(self) -> None:
        """Report only the last five severe Trivy log lines with URL user information removed."""
        stamp = "2026-12-03T22:39:29+01:00"
        # The stub writes seven severe log lines, including a URL and an overlong line.
        severe = [f"{stamp}\tERROR\terror {index}" for index in range(6)]
        severe.append(
            f"{stamp}\tFATAL\tFatal error\trun error: https://user:planted@proxy.example café "
            + "x" * 300 + "outside-cap",
        )
        stderr = "\n".join(["unstructured planted-token", f"{stamp}\tINFO\tinfo-token", *severe])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stub = root / "trivy"
            # The two stub statuses cover process failure and malformed JSON after exit 0.
            for status, reason in ((2, "exited 2"), (0, "exited 0 without a valid JSON report")):
                stub.write_text(
                    f"#!{sys.executable} -I\nimport sys\nsys.stderr.write({stderr!r})\nsys.exit({status})\n",
                    encoding="utf-8",
                )
                stub.chmod(0o755)
                output = io.StringIO()
                with (
                    self.subTest(status=status),
                    mock.patch.dict(os.environ, {"PATH": temp, "FAE_TRIVY_CACHE": temp}),
                    mock.patch.object(scan, "tracked_paths", return_value={"tracked.txt"}),
                    mock.patch.object(scan, "tracked_sizes", return_value={}),
                    contextlib.redirect_stdout(output),
                ):
                    self.assertEqual(scan.main(root, git_env=FIXTURE_ENV), 1)
                    annotation, = output.getvalue().splitlines()
                    self.assertTrue(annotation.startswith(f"::error::Trivy coverage scan {reason}: "))
                    self.assertIn("Fatal error?run error: https://***@proxy.example caf?", annotation)
                    self.assertIn("(2 earlier lines omitted)", annotation)
                    self.assertEqual(annotation.count(f"{stamp}?ERROR?"), 4)
                    self.assertIn("error 2", annotation)
                    self.assertNotIn("error 1", annotation)
                    self.assertNotIn("planted", annotation)
                    self.assertNotIn("info-token", annotation)
                    self.assertNotIn("outside-cap", annotation)

    def test_secret_scans_include_svg_and_other_default_skips(self):
        """Use identical path coverage for inventory and findings."""
        for coverage in (True, False):
            with self.subTest(coverage=coverage):
                self.assertIn("skip-patterns: []", scan.secret_config(coverage=coverage).splitlines())

    def test_findings_must_agree_with_exit_status(self):
        finding = ("requirements-test.txt", "CVE-2019-10906", "HIGH", "Vulnerabilities")
        scan.validate_finding_status(0, [])
        scan.validate_finding_status(1, [finding])
        with self.assertRaisesRegex(ValueError, "exit status 1"):
            scan.validate_finding_status(1, [])
        with self.assertRaisesRegex(ValueError, "exit status 0"):
            scan.validate_finding_status(0, [finding])

    def test_coverage_findings_are_checked_even_when_the_real_scan_is_clean(self) -> None:
        """A clean findings report cannot cancel a HIGH or CRITICAL coverage secret."""
        cases = ((None, 0), ("MEDIUM", 0), ("HIGH", 1), ("CRITICAL", 1))
        # The four cases cover a canary alone and three severities.
        for severity, expected in cases:
            with self.subTest(severity=severity), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = "source.txt"
                (root / path).write_text("a regular fixture\n", encoding="utf-8")
                secrets = [{"RuleID": "fae-coverage", "Severity": "CRITICAL"}]
                if severity:
                    secrets.append({"RuleID": "fixture-rule", "Severity": severity})
                reports = {"SchemaVersion": 2, "ArtifactName": ".", "ArtifactType": "filesystem"}
                coverage = dict(reports, Results=[{"Target": path, "Secrets": secrets}])
                # The fixture supplies a coverage report and an empty findings report.
                runs = [
                    subprocess.CompletedProcess("trivy", 0, json.dumps(report).encode())
                    for report in (coverage, reports)
                ]
                output = io.StringIO()
                with (
                    mock.patch.object(scan, "tracked_paths", return_value={path}),
                    mock.patch.object(scan, "tracked_sizes", return_value={}),
                ):
                    with mock.patch.object(scan, "BINARY_PATHS", ()):
                        with mock.patch.object(scan, "run_trivy", side_effect=runs) as runner:
                            with contextlib.redirect_stdout(output):
                                self.assertEqual(scan.scan_checkout(root, root, "secret", FIXTURE_ENV), expected)
                self.assertEqual(runner.call_count, 2)
                message = f"::error::{path}: fixture-rule ({severity})" if expected else (
                    "Trivy scope: 1 tracked paths, 1 coverage targets, 0 exempt paths"
                )
                self.assertEqual(output.getvalue().splitlines(), [message])

    def test_only_critical_secret_canary_earns_coverage(self) -> None:
        """An ID collision or lower secret severity cannot credit a target."""
        report = {
            "SchemaVersion": 2, "ArtifactName": ".", "ArtifactType": "filesystem",
            "Results": [
                {
                    "Target": "vuln.txt",
                    "Vulnerabilities": [{"VulnerabilityID": "fae-coverage", "Severity": "CRITICAL"}],
                },
                {"Target": "high.txt", "Secrets": [{"RuleID": "fae-coverage", "Severity": "HIGH"}]},
                {"Target": "critical.txt", "Secrets": [{"RuleID": "fae-coverage", "Severity": "CRITICAL"}]},
            ],
        }
        run = subprocess.CompletedProcess("trivy", 0, json.dumps(report).encode())
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.object(scan, "run_trivy", return_value=run), contextlib.redirect_stdout(io.StringIO()):
                targets, secrets = scan.coverage_targets(root, root, root / "config.yaml", FIXTURE_ENV)
        self.assertEqual(targets, {"critical.txt"})
        self.assertEqual(secrets, {("high.txt", "fae-coverage", "HIGH")})

    def test_main_refuses_pythonpath_before_scanning(self) -> None:
        """An inherited Python import setting causes an error before Trivy starts."""
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"PYTHONPATH": "fixture-value", "FAE_TRIVY_CACHE": "unused"}):
            with mock.patch.object(scan, "run_trivy") as runner, contextlib.redirect_stdout(output):
                self.assertEqual(scan.main(), 1)
            runner.assert_not_called()
        self.assertEqual(output.getvalue(), "::error::remove inherited Python import setting PYTHONPATH\n")

    @unittest.skipUnless(
        os.name == "posix", "the trivy stub is a shebang script found on PATH; Windows cannot launch it")
    def test_trivy_children_receive_only_allow_listed_environment(self) -> None:
        """The coverage and findings subprocesses omit GIT_DIR and unrelated names."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stub = root / "trivy"
            stub.write_text(
                f"#!{sys.executable} -I\nimport json, os\nprint(json.dumps(sorted(os.environ)))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            runtime = {"PATH": temp, "HOME": temp, "LANG": "C", "LC_ALL": "C", "TMPDIR": temp, "NO_COLOR": "1"}
            expected = sorted([*runtime, "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"])
            with mock.patch.dict(os.environ, dict(runtime, GIT_DIR="unwanted", FAE_EXTRA="unwanted")):
                # The module runs one coverage scan and one findings scan.
                for coverage in (True, False):
                    with self.subTest(coverage=coverage):
                        run = scan.run_trivy(
                            root, root, root / "config", "secret", coverage=coverage, git_env=FIXTURE_ENV,
                        )
                        self.assertEqual(run.returncode, 0, run.stderr)
                        self.assertEqual(json.loads(run.stdout), expected)


class TrivyLiveTests(unittest.TestCase):
    """Compare the protected secret scan with Trivy's defaults on planted inputs."""

    def setUp(self) -> None:
        """Clear inherited Python import settings via scope_helpers and create the live fixture checkout and cache."""
        scope_helpers.clear_import_settings(self, IMPORT_SETTINGS)
        if shutil.which("trivy") is None:
            message = "Trivy v0.76.2 is required on PATH for the live scope cases"
            if os.environ.get("FAE_REQUIRE_TRIVY") == "1":
                self.fail(message)
            self.skipTest(message)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        temp = Path(temp_dir.name)
        self.root = temp / "checkout"
        self.root.mkdir()
        self.cache = temp / "cache"
        self.cache.mkdir()

    def fixture_git(self, *args: str, input_data: bytes | None = None) -> bytes:
        """Run Git with isolated fixture configuration and optional stdin bytes, then return stdout."""
        completed = subprocess.run(
            [
                "git", "-c", "user.name=Trivy Fixture", "-c", "user.email=trivy@example.invalid",
                "-c", "commit.gpgsign=false", *args,
            ],
            cwd=self.root, env=FIXTURE_ENV, input=input_data, capture_output=True, check=True, timeout=30,
        )
        return completed.stdout

    def stage(self, files: dict[str, bytes]):
        """Commit the requested files and a binary at each reviewed exemption path."""
        files = {**dict.fromkeys(scan.BINARY_PATHS, BINARY), **files}
        # The fixture specifies len(files) paths, including the reviewed binaries.
        for path, content in files.items():
            destination = self.root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        commands = (["init", "-q", "--template="], ["add", "--", *files], ["commit", "-qm", "Plant Trivy fixture"])
        # Each fixture runs exactly three Git commands.
        for args in commands:
            self.fixture_git(*args)

    def module_run(self) -> tuple[int, list[str]]:
        """Run the module entry point with only the secret scanner enabled."""
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": str(self.cache)}), contextlib.redirect_stdout(output):
            status = scan.main(self.root, scanners="secret", git_env=FIXTURE_ENV)
        return status, output.getvalue().splitlines()

    def default_findings(self, *args: str) -> list[scan.Finding]:
        """Read finding metadata from Trivy without the module's configuration."""
        self.assertTrue(scan.trivy_environment_ok(os.environ))
        run = subprocess.run(
            [
                "trivy", "fs", "--scanners", "secret", "--format", "json", "--cache-dir", str(self.cache),
                "--skip-version-check", "--disable-telemetry", "--skip-db-update", "--skip-java-db-update", *args, ".",
            ],
            cwd=self.root, env=scan.tree.scanner_environment(FIXTURE_ENV),
            capture_output=True, check=False, timeout=120,
        )
        self.assertEqual(run.returncode, 0)
        return scan.report_findings(scan.report_results(run, coverage=True))

    def test_tracked_lfs_filter_is_refused_before_scan(self) -> None:
        """A tracked LFS filter produces one diagnostic per affected path before Trivy runs."""
        attributes = b"* filter=lfs\n"
        source = b"print('hello')\n"
        self.stage({".gitattributes": attributes, "source.py": source})
        self.assertEqual(self.fixture_git("show", ":.gitattributes"), attributes)
        self.assertEqual(self.fixture_git("show", ":source.py"), source)
        with mock.patch.object(scan, "run_trivy", wraps=scan.run_trivy) as run_trivy:
            status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, [
            "::error::.gitattributes: unsupported Git attribute filter: 'lfs'",
            "::error::handoff/registries/research.sqlite3: unsupported Git attribute filter: 'lfs'",
            "::error::mod/icon_fae.dds: unsupported Git attribute filter: 'lfs'",
            "::error::source.py: unsupported Git attribute filter: 'lfs'",
        ])
        run_trivy.assert_not_called()

    def test_tracked_symlink_is_refused_before_scan(self) -> None:
        """A tracked symlink is refused with its index mode before Trivy runs."""
        self.stage({"target.py": b"print('hello')\n"})
        (self.root / "link.py").symlink_to("target.py")
        self.fixture_git("add", "--", "link.py")
        self.assertRegex(
            self.fixture_git("ls-files", "--stage", "--", "link.py"), rb"^120000 [0-9a-f]+ 0\tlink\.py\n\Z",
        )
        with mock.patch.object(scan, "run_trivy", wraps=scan.run_trivy) as run_trivy:
            status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, ["::error::link.py: unsupported Git mode 120000"])
        run_trivy.assert_not_called()

    def test_tracked_text_eol_attribute_allows_scan(self) -> None:
        """Tracked text and LF attributes still allow Trivy to check coverage."""
        attributes = b"* text eol=lf\n"
        source = b"print('hello')\n"
        self.stage({".gitattributes": attributes, "source.py": source})
        self.assertEqual(self.fixture_git("show", ":.gitattributes"), attributes)
        self.assertEqual(self.fixture_git("show", ":source.py"), source)
        status, lines = self.module_run()
        self.assertEqual(status, 0, lines)
        self.assertEqual(lines, ["Trivy scope: 4 tracked paths, 2 coverage targets, 2 exempt paths"])

    def test_default_skips_are_scanned_for_real_findings(self):
        """Prove that Trivy reports planted secrets in normally skipped paths."""
        paths = ("node_modules/a.py", "sub/node_modules/a.py", "docs/diagram.svg")
        self.stage({path: planted_token() for path in paths})
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, [f"::error::{path}: github-pat (CRITICAL)" for path in sorted(paths)])

    def test_checkout_paths_skipped_by_trivy_are_refused(self):
        files = {
            "dev/a.py": b"ignored = True\n",
            "fae-trivy-secret.yaml": b"ignored: true\n",
            "unlisted.bin": BINARY,
        }
        self.stage(files)
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(
            lines[:-1],
            [
                "::error::dev/a.py: missing secret coverage or stale binary exemption",
                "::error::fae-trivy-secret.yaml: missing secret coverage or stale binary exemption",
                "::error::unlisted.bin: missing secret coverage or stale binary exemption",
            ],
        )

    def test_nested_dev_is_scanned_and_small_files_are_exempt(self):
        self.stage({"sub/dev/a.py": b"1234567890", "nine.txt": b"123456789"})
        status, lines = self.module_run()
        self.assertEqual(status, 0, lines)
        self.assertEqual(lines, ["Trivy scope: 4 tracked paths, 1 coverage targets, 3 exempt paths"])

    def test_truncated_working_file_still_requires_coverage(self) -> None:
        """A 10-byte index blob requires coverage even after its working file shrinks to 9 bytes."""
        self.stage({"big.txt": b"1234567890"})
        (self.root / "big.txt").write_bytes(b"123456789")
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertIn("::error::big.txt: missing secret coverage or stale binary exemption", lines)

    def test_replace_ref_cannot_exempt_truncated_working_file(self) -> None:
        """A 9-byte replacement blob leaves coverage required for a 10-byte index blob and 9-byte working file."""
        self.stage({"big.txt": b"1234567890"})
        staged_blob = self.fixture_git("rev-parse", ":0:big.txt").decode("ascii").strip()
        small = b"123456789"
        replacement_blob = self.fixture_git("hash-object", "-w", "--stdin", input_data=small).decode("ascii").strip()
        self.fixture_git("replace", "-f", staged_blob, replacement_blob)
        (self.root / "big.txt").write_bytes(small)
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertIn("::error::big.txt: missing secret coverage or stale binary exemption", lines)

    def test_grown_working_file_counts_as_covered(self) -> None:
        """A working file grown from 9 to 10 bytes earns a coverage target when Trivy scans it."""
        self.stage({"nine.txt": b"123456789"})
        (self.root / "nine.txt").write_bytes(b"1234567890")
        status, lines = self.module_run()
        self.assertEqual(status, 0, lines)
        self.assertEqual(lines, ["Trivy scope: 3 tracked paths, 1 coverage targets, 2 exempt paths"])

    def test_tracked_sizes_use_larger_file_and_index_sizes(self) -> None:
        """The reader handles a colon and space in a path and keeps the larger size in either direction."""
        self.stage({"1:a b.txt": b"12345678", "grown.txt": b"123456789", "shrunk.txt": b"1234567890"})
        (self.root / "1:a b.txt").write_bytes(b"1234567")
        (self.root / "grown.txt").write_bytes(b"1234567890")
        (self.root / "shrunk.txt").write_bytes(b"123456789")
        expected = {"1:a b.txt": 8, "grown.txt": 10, "shrunk.txt": 10}
        self.assertEqual(scan.tracked_sizes(self.root, set(expected), FIXTURE_ENV), expected)

    def test_tracked_sizes_reject_short_object_response(self) -> None:
        """A batch with one record for two paths names the path without a record."""
        self.stage({"a.txt": b"1234567890", "b.txt": b"1234567890"})
        run = subprocess.CompletedProcess("git", 0, b"blob 10\0")
        with mock.patch.object(scan.subprocess, "run", return_value=run):
            with self.assertRaisesRegex(ValueError, r"^b\.txt:"):
                scan.tracked_sizes(self.root, {"a.txt", "b.txt"}, FIXTURE_ENV)

    def test_tracked_sizes_reject_invalid_object_records(self) -> None:
        """A missing object, non-blob, malformed size or unterminated record names its path."""
        self.stage({"source.txt": b"1234567890"})
        records = (b":0:source.txt missing\0", b"tree 10\0", b"blob -10\0", b"blob 10")
        # The fixture supplies four invalid batch responses for one path.
        for record in records:
            run = subprocess.CompletedProcess("git", 0, record)
            with self.subTest(record=record), mock.patch.object(scan.subprocess, "run", return_value=run):
                with self.assertRaisesRegex(ValueError, r"^source\.txt:"):
                    scan.tracked_sizes(self.root, {"source.txt"}, FIXTURE_ENV)

    def test_tracked_sizes_reject_sizes_longer_than_twenty_digits(self) -> None:
        """The reader names the tracked path when the index size has 21 or 4301 digits."""
        self.stage({"source.txt": b"1234567890"})
        # The fixture checks two digit counts above the limit.
        for digits in (21, 4301):
            run = subprocess.CompletedProcess("git", 0, b"blob " + b"1" * digits + b"\0")
            with self.subTest(digits=digits), mock.patch.object(scan.subprocess, "run", return_value=run):
                with self.assertRaisesRegex(ValueError, r"^source\.txt:"):
                    scan.tracked_sizes(self.root, {"source.txt"}, FIXTURE_ENV)

    def test_tracked_sizes_accept_twenty_digit_size(self) -> None:
        """The reader returns the maximum unsigned 64-bit index size for a smaller working file."""
        self.stage({"source.txt": b"1234567890"})
        run = subprocess.CompletedProcess("git", 0, b"blob 18446744073709551615\0")
        with mock.patch.object(scan.subprocess, "run", return_value=run):
            self.assertEqual(
                scan.tracked_sizes(self.root, {"source.txt"}, FIXTURE_ENV), {"source.txt": 18446744073709551615},
            )

    def test_tracked_sizes_reject_trailing_bytes_after_complete_record(self) -> None:
        """Reject trailing bytes after a complete record with a ValueError naming the path."""
        self.stage({"source.txt": b"1234567890"})
        run = subprocess.CompletedProcess("git", 0, b"blob 10\0blob 10")
        with mock.patch.object(scan.subprocess, "run", return_value=run):
            with self.assertRaisesRegex(ValueError, r"^source\.txt:"):
                scan.tracked_sizes(self.root, {"source.txt"}, FIXTURE_ENV)

    def test_default_allow_rules_hide_all_thirteen_plants(self) -> None:
        """Defaults hide all thirteen matching plants, and the module reports each one."""
        paths = (*TOKEN_PATHS, "vendor/a.py")
        # The fixture plants one secret per allow rule and one unfiltered control.
        self.stage({path: planted_token() for path in paths})
        self.assertEqual(
            self.default_findings("--secret-config", ""), [("vendor/a.py", "github-pat", "CRITICAL", "Secrets")],
        )
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        # All fourteen fixture paths contain a planted secret.
        self.assertEqual(lines, [f"::error::{path}: github-pat (CRITICAL)" for path in sorted(paths)])

    def test_checkout_configuration_does_not_hide_the_plant(self):
        self.stage({
            "settings.py": planted_token(),
            "trivy-secret.yaml": b"disable-rules: [github-pat]\n",
            "trivy.yaml": b"scan:\n  skip-files: [settings.py]\n",
            ".trivyignore": b"github-pat\n",
        })
        self.assertEqual(self.default_findings(), [])
        self.assertEqual(
            self.default_findings("--config", "", "--ignorefile", "", "--secret-config", ""),
            [("settings.py", "github-pat", "CRITICAL", "Secrets")],
        )
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, ["::error::settings.py: github-pat (CRITICAL)"])


def planted_token() -> bytes:
    """Assemble a synthetic GitHub token in memory for the fixture."""
    return b"token = '" + b"gh" + b"p_" + b"k9Qm7Lp2F3Vx" + b"1yNb4R8t6JwS" + b"u0Gd5CzAaEoH" + b"'\n"
