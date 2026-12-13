# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that secret-scan exceptions live in .gitleaks.toml allowlists scoped by exact value, path, rule and expiry.

A HISS-12 entry in .standards.yaml matches on path and rule id only (or on a commit-bound fingerprint that a squash
merge invalidates), excusing every finding of that rule in the file instead of one known non-secret digest (PR 12,
Sourcery review 6111260304). Every secret exception therefore lives in .gitleaks.toml under [[allowlists]] with
[extend] useDefault = true, condition = "AND", single-entry targetRules, anchored literal paths and anchored 64-hex
sha256 value regexes, plus a MEL category, non-future entry date and non-expired expiry date in description;
.standards.yaml carries no HISS-12 text. Temporary replay fixtures verify gitleaks dir behavior, and workflow checks
verify .github/workflows/secrets.yml runs these checks before scanning git history.

The workflow runs pull request checks on pull_request_target, where the checkout without a ref is the trusted default
branch and the scanned commit sits in scan-target/ as data. The scan-target/ checkout sets
allow-unsafe-pr-checkout: true so actions/checkout checks out fork pull request heads under pull_request_target;
workflow_extra_faults refuses allow-unsafe-pr-checkout anywhere else (a second occurrence, a value other than true,
another step, a run block or a comment). The files read as data come from the scan root: FAE_SECRET_SCAN_ROOT when
set (an absolute directory that is not a symbolic link), else the repository root. Those are .gitleaks.toml (parsed,
and written to a temporary file that replay tests pass to gitleaks as its configuration) and .standards.yaml. Both are
read once at import through read_scan_file (a regular file, no symbolic link, at most MAX_SCAN_FILE_BYTES, strict
UTF-8) into GITLEAKS_TEXT and STANDARDS_TEXT, before any test or gitleaks call, so gitleaks never opens a link of the
scanned commit. The test code, .github/workflows/secrets.yml and the rulesets come from the trusted checkout. Nothing
under the scan root is executed or imported. A bad FAE_SECRET_SCAN_ROOT or an unreadable data file raises at import,
so the scope step fails closed. A platform without os.O_NOFOLLOW or os.O_NONBLOCK skips this module with that reason
(HISS-21), because read_scan_file cannot open a data file there without following a link or blocking.

The workflow scans the history twice. The first scan reads the .gitleaks.toml at the workspace root
(--config .gitleaks.toml): on pull_request_target that is the default branch tip, whatever base branch the pull
request targets (GitHub changelog 2025-11-07), and on push the new main tip, so a pull request cannot add an allowlist
entry that suppresses its own finding. Pull request events run under pull_request_target only, from the default branch
copy of the workflow and the trusted checkout; on merge_group the workflow file, the workspace root and both configs
come from the merge group commit, so merge_group runs are head-controlled. Scan scope: pull request events
scan the scanned head's history (SCAN_REFS is HEAD), push and merge_group scan every ref (SCAN_REFS is --all). The
second scan, after this module validated the scanned commit's copy (shape, scope, expiry), reads that copy
(--config scan-target/.gitleaks.toml): a pull request that removes an entry whose secret is still in history fails
before the merge, not on main. The log options (LOG_OPTS) keep --full-history and add three history channels the
gitleaks defaults leave out: --diff-filter=uxdb keeps type changes, --text prints files a .gitattributes marks binary
or -diff, and -m prints merge commits against every parent. They end with -- so a file named HEAD in the scanned tree
is not read as a revision. No history scan reads a file git stores converted by a working-tree-encoding attribute, so
check_scan_inputs refuses a scan root whose history, on any ref, adds that attribute to any .gitattributes
(encoding_attribute_faults). Since gitleaks 8.30.1 logs a git error and still exits 0 after reading no history
(gitleaks issue 2129), both scans copy their output to a log and the last step (ERROR_CHECK_CMD) fails when a log
holds an ERR line or is
missing; ScanRunReplayTests runs the scan steps and that check with bash against scratch repositories and logs.
The 'on' and concurrency blocks are exact (header_block_faults), so triggers cannot be added or dropped and the
group cannot collapse event names into a boolean expression.

The scanned commit cannot suppress a finding either: check_scan_inputs refuses a scan root that holds a
.gitleaksignore in any form, and the workflow scan passes --ignore-gitleaks-allow so inline allow comments of the
scanned commit are ignored. Two checks keep the data files from being read from the trusted root. trusted_root_reads
is a fast source tripwire for the spellings it names only (data file name literals outside their constants, ROOT or
__file__ loads outside ROOT_SCOPES, .parent and .parents on names assigned from them); it proves nothing about other
spellings. The defence for the class is test_no_data_file_is_opened_from_the_trusted_root: an audit hook in a child
process observes every in-process `open` audit event (io.open and os.open) during a full run of this module,
cwd-relative or absolute, except a relative name opened by shutil's _rmtree helpers (a dir_fd open the event cannot
place under a directory), and fails when either data file is opened from the trusted root by its name, or through
another name that is the same file by device and inode (os.stat follows a symbolic link; a hard link shares the
inode). Reads by child processes are not observed; gitleaks gets the temporary copy
(test_scan_fixture_gives_gitleaks_a_temporary_copy_of_the_validated_text).
"""

import ast
import datetime
import errno
import json
import os
import pathlib
import re
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
import warnings
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from types import FrameType, SimpleNamespace
from unittest import mock

from test_required_triggers import (
    EVENT_NAME_KEY,
    GROUP_KEYS,
    HEAD_CONTROLLED_PR,
    RULESET,
    UNSAFE_CHECKOUT_KEY,
    UNSAFE_CHECKOUT_LINE,
    WORKFLOW_LAYOUT,
    group_template_fault,
    ruleset_targets,
    trigger_and_group_faults,
    with_lines,
    workflow_steps,
)
from test_workflow_pins import MAX_LINES, pin_faults

ROOT = pathlib.Path(__file__).resolve().parent.parent
GITLEAKS_NAME = ".gitleaks.toml"
STANDARDS_NAME = ".standards.yaml"
GITLEAKSIGNORE_NAME = ".gitleaksignore"
SCAN_ROOT_ENV = "FAE_SECRET_SCAN_ROOT"
SCAN_ROOT_FAULT = "FAE_SECRET_SCAN_ROOT must name an absolute directory that is not a symbolic link"
MAX_SCAN_FILE_BYTES = 1_000_000


def scan_root(environ: Mapping[str, str]) -> pathlib.Path:
    """Return the directory that holds the files read as data: FAE_SECRET_SCAN_ROOT, else the repository root.

    A set value must be a non-empty absolute path whose own entry is a directory and not a symbolic link (a trailing
    slash is dropped first, so it cannot make a link look like a directory); anything else raises ValueError."""
    value = environ.get(SCAN_ROOT_ENV)
    if value is None:
        return ROOT
    path = pathlib.Path(value)
    try:
        mode = os.lstat(path).st_mode if value and path.is_absolute() else 0
    except (OSError, ValueError) as error:
        raise ValueError(SCAN_ROOT_FAULT) from error
    if not stat.S_ISDIR(mode):
        raise ValueError(SCAN_ROOT_FAULT)
    return path


def read_scan_file(path: pathlib.Path, limit: int) -> str:
    """Return the strict UTF-8 text of the regular file at path, read as data and never followed through a link.

    The file opens without following a symbolic link and without blocking, so a link, a FIFO, a directory or a missing
    file raises ValueError (regular file). At most limit + 1 bytes are read; more than limit raises ValueError (size),
    and bytes that are not UTF-8 raise ValueError (UTF-8). Messages name only the file name and the limit."""
    name = path.name
    regular = f"{name} in the scan root must be a regular file"
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise ValueError(regular) from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError(regular)
        handle = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{name} in the scan root exceeds {limit} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name} in the scan root is not valid UTF-8") from error


GIT_TIMEOUT_S = 30
# Defined before check_scan_inputs, which runs at import: a later definition raises NameError there instead.
GITLEAKSIGNORE_FAULT = (
    "the scan root must not hold .gitleaksignore; secret exceptions live in .gitleaks.toml [[allowlists]] "
    "with category and expiry"
)
ENCODING_FAULT = (
    "the scanned history must not set the working-tree-encoding attribute in a .gitattributes file: git stores "
    "such a file converted, so no history scan reads its text"
)
ENCODING_ATTRIBUTE = "working-tree-encoding"
MAX_REPORTED_FAULTS = 8  # faults named in the ENCODING_FAULT message; the rest are dropped from it
ENCODING_LOG_ARGS = (
    "log", "--all", "--full-history", "-m", "--text", "-p", "--no-ext-diff", "--no-textconv", "--format=commit %H",
    "--", ":(glob)**/.gitattributes",
)
ENCODING_COMMIT = re.compile(r"commit ([0-9a-f]{40}(?:[0-9a-f]{24})?)")


def read_encoding_log(process: subprocess.Popen[bytes], limit: int, deadline: float) -> bytearray:
    """Read at most limit + 1 bytes from git's stdout and wait for git at EOF, within the monotonic deadline."""
    assert process.stdout is not None
    output = bytearray()
    for _ in range(limit + 1):  # bound: each read adds at least one byte or reaches EOF
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
            raise subprocess.TimeoutExpired(process.args, GIT_TIMEOUT_S)
        chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - len(output)))
        if not chunk:
            process.wait(timeout=max(0, deadline - time.monotonic()))
            break
        output.extend(chunk)
        if len(output) > limit:
            break
    return output


def encoding_log_output(scan_dir: pathlib.Path, limit: int) -> bytearray | str:
    """Return git's bounded patch output or a fault for missing git, I/O failure, timeout, size or nonzero exit.

    Git runs without inherited GIT_* variables, global or system configuration, external diff or textconv.
    Git's stderr is discarded. Reading stdout and waiting at EOF share a GIT_TIMEOUT_S deadline set before
    Popen. Starting git can overrun that deadline because Popen runs to completion.

    After the read, an unfinished child is killed and waited on for up to another GIT_TIMEOUT_S. If that
    wait times out, the child is left unreaped and the size fault or read timeout takes precedence.
    """
    git = shutil.which("git")
    if git is None:
        return "git not on PATH; the working-tree-encoding history check cannot run"
    # bound: len(os.environ) inherited entries
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
    deadline = time.monotonic() + GIT_TIMEOUT_S
    try:
        process = subprocess.Popen(
            [git, "-C", str(scan_dir), *ENCODING_LOG_ARGS], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
        )
        assert process.stdout is not None
        with process.stdout:
            try:
                output = read_encoding_log(process, limit, deadline)
                if len(output) > limit:
                    return f"git log of .gitattributes history exceeds {limit} bytes"
            finally:
                if process.returncode is None:
                    try:
                        process.kill()
                    finally:
                        try:
                            process.wait(timeout=GIT_TIMEOUT_S)
                        except subprocess.TimeoutExpired:
                            # The read raised or exceeded the byte limit if the child still needs reaping.
                            pass
    except subprocess.TimeoutExpired:
        return f"git log of .gitattributes history timed out after {GIT_TIMEOUT_S} s"
    except (OSError, ValueError):
        return "git log of .gitattributes history could not run"
    if process.returncode != 0:
        return f"git log of .gitattributes history exited {process.returncode}"
    return output


def encoding_attribute_faults(scan_dir: pathlib.Path) -> list[str]:
    """List faults for added .gitattributes lines naming working-tree-encoding on any ref and at any depth.

    Merges are diffed against every parent. A commit marker or "diff --git " ends a hunk and "@@" starts one.
    Inside a hunk, added lines beginning "+++ " and comments count too. Faults name the commit and attribute,
    with no repository paths or line text. A git failure, patch output over MAX_SCAN_FILE_BYTES * 8 or a matching
    line without a commit marker yields one fault. A successful log without added attribute lines yields no faults."""
    limit = MAX_SCAN_FILE_BYTES * 8
    output = encoding_log_output(scan_dir, limit)
    if isinstance(output, str):
        return [output]
    faults: list[str] = []
    commit = ""
    in_hunk = False
    # Git prefixes each LF-delimited patch line. Other control characters can occur in repository content.
    lines = output.decode("utf-8", errors="replace").split("\n")
    for line in lines:  # bound: at most limit newlines and a trailing field
        marker = ENCODING_COMMIT.fullmatch(line)
        if marker:
            commit = marker[1]
            in_hunk = False
        elif line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif line.startswith("+") and in_hunk and ENCODING_ATTRIBUTE in line:
            if not commit:
                return ["git log of .gitattributes history is missing a commit marker"]
            faults.append(f"{commit}: adds {ENCODING_ATTRIBUTE} in a .gitattributes file")
    return faults


def check_scan_inputs(scan_dir: pathlib.Path) -> tuple[str, str]:
    """Return the texts of .gitleaks.toml and .standards.yaml in scan_dir, read once through read_scan_file.

    A scan_dir that holds .gitleaksignore in any form (regular file, link, dangling link, directory, FIFO) raises
    ValueError(GITLEAKSIGNORE_FAULT) before any read, so the scanned commit cannot add a .gitleaksignore that gitleaks
    would read from the scan root; inline allow comments are ignored by the --ignore-gitleaks-allow flag of the scan.
    Raises ValueError for a data file that is a link, a FIFO, a directory, missing, over MAX_SCAN_FILE_BYTES or not
    UTF-8, before any subprocess or gitleaks process starts. After both reads, encoding_attribute_faults runs git on
    scan_dir, which must be a git repository; any fault raises ValueError(ENCODING_FAULT plus the faults), because a
    file git stores converted holds text no history scan reads."""
    if os.path.lexists(scan_dir / GITLEAKSIGNORE_NAME):
        raise ValueError(GITLEAKSIGNORE_FAULT)
    gitleaks_text = read_scan_file(scan_dir / GITLEAKS_NAME, MAX_SCAN_FILE_BYTES)
    standards_text = read_scan_file(scan_dir / STANDARDS_NAME, MAX_SCAN_FILE_BYTES)
    faults = encoding_attribute_faults(scan_dir)
    if faults:
        raise ValueError(f"{ENCODING_FAULT}: {'; '.join(faults[:MAX_REPORTED_FAULTS])}")
    return gitleaks_text, standards_text


if not (hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK")):
    raise unittest.SkipTest("read_scan_file needs os.O_NOFOLLOW and os.O_NONBLOCK, which this platform lacks")
SCAN_ROOT = scan_root(os.environ)
GITLEAKS_PATH = SCAN_ROOT / GITLEAKS_NAME
STANDARDS_PATH = SCAN_ROOT / STANDARDS_NAME
GITLEAKS_TEXT, STANDARDS_TEXT = check_scan_inputs(SCAN_ROOT)
SECRETS_WORKFLOW_PATH = ROOT / ".github" / "workflows" / "secrets.yml"
TESTS_DIR = pathlib.Path(__file__).resolve().parent

INTERVALS = {"B": 3, "C": 10, "D": 120}
ALLOWED_TOP_KEYS = frozenset({"title", "extend", "allowlists"})
ALLOWED_ITEM_KEYS = ("description", "condition", "targetRules", "paths", "regexes")
ESCAPED_CHAR = re.compile(r"\\(.)")
SHA256_REGEX = re.compile(r"\^[0-9a-f]{64}\$")
DESCRIPTION = re.compile(
    r"(?P<reason>.+\S) \| category: (?P<category>[ABCD])"
    r" \| entered: (?P<entered>\d{4}-\d{2}-\d{2})"
    r" \| expires: (?P<expires>\d{4}-\d{2}-\d{2})"
)
STANDARDS_HISS12_FAULT = (
    "secret exceptions live in .gitleaks.toml [[allowlists]] scoped by value with category and expiry "
    "(tests/test_secret_scope.py); a HISS-12 entry excuses every finding of its rule in its path, and a "
    "fingerprint entry binds one commit"
)
MAX_ALLOWLISTS = 64
MAX_AST_NODES = 500_000
ROOT_NAMES = frozenset({"ROOT", "__file__"})
PARENT_ATTRS = frozenset({"parent", "parents"})
NAME_SCOPES = {GITLEAKS_NAME: "GITLEAKS_NAME", STANDARDS_NAME: "STANDARDS_NAME"}
# The only scopes that may read ROOT or __file__: module-level assignments of these names and these functions.
ROOT_SCOPES = frozenset(
    {
        "ROOT",
        "SECRETS_WORKFLOW_PATH",
        "TESTS_DIR",
        "scan_root",
        "trusted_data_paths",
        "run_audit_child",
        "test_absent_value_gives_repository_root",
        "test_real_directory_is_the_scan_root",
        "test_scan_inputs_never_come_from_the_trusted_root",
    }
)
SYNTHETIC_STANDARDS = "register: internal\n"
MAX_KEYS = 32

# The anchor lint reads literals only. Build dollar signs needed at runtime.
DOLLAR = chr(0x24)
PLANTED_DIGEST = "a" * 64
VALID_PATH = r"^research/v0\.48/manifest\.json" + DOLLAR
VALID_DESCRIPTION = "manifest sha256 digest | category: D | entered: 2026-11-30 | expires: 2027-03-30"
TODAY_SAMPLE = datetime.date(2026, 12, 1)
MANIFEST_REL_PATH = "research/v0.48/manifest.json"
OTHER_REL_PATH = "research/v0.48/other.json"
MANIFEST_MEMBER_PARTS = ("research", "18-runtime-" + "api-evidence.md")
KNOWN_DIGEST_PARTS = (
    "400aea6836fece0546df03877029e5c4",
    "6b3d50b651f77e05c89afd76be67f508",
)
OTHER_DIGEST_PARTS = (
    "500aea6836fece0546df03877029e5c4",
    "6b3d50b651f77e05c89afd76be67f508",
)
PLANTED_VALUE_CHUNKS = ("zx9Qm7Lp", "4vBn8kRt", "2wYc6hJf", "3gDs5pWz")
GITLEAKS_TIMEOUT_S = 120
AUDIT_CHILD_TIMEOUT_S = 120
RECURSION_ENV = "FAE_SECRET_SCOPE_AUDIT_CHILD"
AUDIT_SKIP_REASON = "audit child process: the full run is not started again from inside itself"
# One child program serves three modes: run (discover and run this module), plant (two cwd-relative opens, by open()
# with a str and by pathlib) and alias (in a temporary directory, one symbolic link to each trusted data path, read by
# open() with a str and by pathlib; the rmtree of the directory afterwards must stay unreported). The hook records an
# open when the base name is a data file name or when os.stat of the path (following links) has the device and inode of
# a trusted data path, then it records the trusted path; both branches skip only a relative name opened from shutil's
# _rmtree functions: they open bare entry names with dir_fd, which the open event does not report, so such a name is no
# path under the cwd. argv: tests_dir, the two data file names, mode, the two trusted data paths.
# CPython 3.14 hands both io.open and os.open the path as str (os.open(pathlib.Path(p)) gives an audit argument of type
# str), so the path-like branch of the hook is defensive only and mutant m5 (str only) survives by construction.
AUDIT_CHILD_CODE = (
    "import json, os, pathlib, shutil, sys, tempfile, unittest\n"
    "tests_dir, names, mode = sys.argv[1], (sys.argv[2], sys.argv[3]), sys.argv[4]\n"
    "trusted = sys.argv[5:7]\n"
    "identity = {}\n"
    "for data_path in trusted:  # bound: two trusted data paths\n"
    "    try:\n"
    "        info = os.stat(data_path)\n"
    "    except OSError:\n"
    "        continue\n"
    "    identity[(info.st_dev, info.st_ino)] = data_path\n"
    "seen = set()\n"
    "def hook(event, args):\n"
    "    if event != 'open' or not args or not isinstance(args[0], (str, bytes, os.PathLike)):\n"
    "        return\n"
    "    given = os.fsdecode(args[0])\n"
    "    if sys._getframe(1).f_code.co_name.startswith('_rmtree') and not os.path.isabs(given):\n"
    "        return\n"
    "    path = os.path.abspath(given)\n"
    "    if os.path.basename(path) in names:\n"
    "        seen.add(path)\n"
    "        return\n"
    "    try:\n"
    "        info = os.stat(path)\n"
    "    except (OSError, ValueError):\n"
    "        return\n"
    "    if (info.st_dev, info.st_ino) in identity:\n"
    "        seen.add(identity[(info.st_dev, info.st_ino)])\n"
    "sys.addaudithook(hook)\n"
    "counts = [0, 0, 0]\n"
    "if mode == 'run':\n"
    "    sys.path.insert(0, tests_dir)\n"
    "    suite = unittest.defaultTestLoader.discover(tests_dir, pattern='test_secret_scope.py')\n"
    "    result = unittest.TestResult()\n"
    "    suite.run(result)\n"
    "    counts = [len(result.errors), len(result.failures), result.testsRun]\n"
    "elif mode == 'plant':\n"
    "    open(names[0]).close()\n"
    "    pathlib.Path(names[1]).read_bytes()\n"
    "else:\n"
    "    link_dir = tempfile.mkdtemp()\n"
    "    links = [os.path.join(link_dir, 'link0'), os.path.join(link_dir, 'link1')]\n"
    "    os.symlink(trusted[0], links[0])\n"
    "    os.symlink(trusted[1], links[1])\n"
    "    open(links[0]).close()\n"
    "    pathlib.Path(links[1]).read_bytes()\n"
    "    shutil.rmtree(link_dir)\n"
    "print(json.dumps([sorted(seen)] + counts))\n"
)
TOML_ASCII_FAULT = "toml_value renders ASCII strings only"
GITLEAKS_INSTALL_HINT = (
    "gitleaks not on PATH; install with mise use --global gitleaks@8.30.1 "
    "or the gitleaks v8.30.1 release archive binary"
)
HEX64_VALUE = re.compile(r"\b[0-9a-f]{64}\b")
SCOPE_STEP_CMD = "python3 -I -B -m unittest discover -s tests -p 'test_secret_scope.py'"
SCAN_ALLOW_FLAG = "--ignore-gitleaks-allow"
# git log options of both scan steps; OLD_LOG_OPTS is main's text before issue 114, kept to prove each channel test.
LOG_OPTS = "--full-history --diff-filter=uxdb --text -m ${SCAN_REFS} --"
OLD_LOG_OPTS = "--full-history --diff-filter=tuxdb ${SCAN_REFS} --"
# gitleaks logs one "<N> commits scanned" line per history scan; a scan that read no history logs N = 0.
COMMITS_SCANNED = re.compile(r"(\d+) commits scanned")


TRUSTED_SCAN_LOG = '"${RUNNER_TEMP}/gitleaks-trusted.log"'
HEAD_SCAN_LOG = '"${RUNNER_TEMP}/gitleaks-scanned.log"'


def scan_command(config: str, log: str) -> str:
    """Return the workflow scan run text that reads the gitleaks config named config and copies its output to log.

    --log-opts is LOG_OPTS. It keeps --full-history from the gitleaks defaults, which gitleaks drops once --log-opts is
    set, and adds three channels the defaults leave out: --diff-filter=uxdb keeps type changes (the default tuxdb drops
    them, so a symlink replaced by a file holding a value was not read), --text prints the diff of files a
    .gitattributes marks binary or -diff, and -m prints each merge commit's diff against every parent, so a value a
    merge resolution adds is read. SCAN_REFS is HEAD on pull request events and --all otherwise, and the closing --
    keeps a file named HEAD in the scanned tree from being read as a revision. gitleaks 8.30.1 logs a git error and
    still exits 0 after reading no history (gitleaks issue 2129), so the text copies stdout and stderr to log for the
    error check step (ERROR_CHECK_CMD); --no-color keeps the level plain text for its grep. Lines after the first
    carry their workflow indentation, so the text is both the run block of secrets.yml and a bash script
    (ScanRunReplayTests)."""
    return (
        f"gitleaks git --config {config} --redact --exit-code 1 --no-banner --no-color \\\n"
        f"            {SCAN_ALLOW_FLAG} \\\n"
        f'            --log-opts="{LOG_OPTS}" scan-target \\\n'
        f"            2>&1 | tee {log}"
    )


SCAN_STEP_CMD = scan_command(GITLEAKS_NAME, TRUSTED_SCAN_LOG)
HEAD_SCAN_STEP_CMD = scan_command(f"scan-target/{GITLEAKS_NAME}", HEAD_SCAN_LOG)
SCAN_STEP_NAME = "Scan git history with gitleaks"
HEAD_SCAN_STEP_NAME = "Scan git history with the scanned commit gitleaks config"
SCAN_ENV_LINES = (
    "        env:",
    "          SCAN_REFS: ${{ github.event.pull_request.head.sha && 'HEAD' || '--all' }}",
)


def scan_step_block(name: str, command: str) -> str:
    """Return the exact text of a scan step: name, draft guard, shell, SCAN_REFS env and the run command, nothing else.

    The text ends with one newline, like a step block of secrets.yml before the blank line that follows it."""
    lines = [
        f"      - name: {name}",
        "        if: github.event.pull_request.draft != true",
        "        shell: bash",
        *SCAN_ENV_LINES,
        "        run: |",
        f"          {command}",
    ]
    return "\n".join(lines) + "\n"


TRUSTED_BLOCK_FAULT, HEAD_BLOCK_FAULT = (
    f"secrets.yml: the {label} scan step must hold only name, if, shell: bash, env SCAN_REFS and its run command "
    "(no continue-on-error, working-directory or other run lines)"
    for label in ("trusted", "head")
)
SCAN_BLOCKS = (
    (TRUSTED_BLOCK_FAULT, SCAN_STEP_NAME, SCAN_STEP_CMD),
    (HEAD_BLOCK_FAULT, HEAD_SCAN_STEP_NAME, HEAD_SCAN_STEP_CMD),
)
SCOPE_ENV_LINE = "          FAE_SECRET_SCAN_ROOT: ${{ github.workspace }}/scan-target"
TRUSTED_WITH = ("          fetch-depth: 1", "          persist-credentials: false")
DATA_WITH = (
    "          repository: ${{ github.event.pull_request.head.repo.full_name || github.repository }}",
    "          ref: ${{ github.event.pull_request.head.sha || github.sha }}",
    "          path: scan-target",
    "          fetch-depth: 0",
    "          persist-credentials: false",
    UNSAFE_CHECKOUT_LINE,
)
TRUSTED_CHECKOUT_FAULT = "secrets.yml: trusted checkout must set only fetch-depth: 1 and persist-credentials: false"
DATA_CHECKOUT_FAULT = (
    "secrets.yml: data checkout must check out the pull request head into scan-target "
    "with fetch-depth: 0, persist-credentials: false and allow-unsafe-pr-checkout: true"
)
UNSAFE_CHECKOUT_FAULT = (
    "secrets.yml: allow-unsafe-pr-checkout is refused outside one allow-unsafe-pr-checkout: true line "
    "in the data checkout with: block"
)
CHECKOUT_USES = "uses: actions/checkout@"
CANCEL_LINE = "  cancel-in-progress: ${{ github.event_name == 'pull_request_target' }}"
CANCEL_FAULT = "secrets.yml: cancel-in-progress must name pull_request_target only"
DRAFT_STOP_STEP_LINES = (
    "      - name: Stop on a draft pull request",
    "        if: github.event.pull_request.draft == true",
    "        shell: bash",
    "        env:",
    "          TITLE: Gate not run on a draft",
    "          MESSAGE: >-",
    "            The gate did not run because the pull request is a draft.",
    "            It runs when the pull request is marked ready for review.",
    "        run: |",
    "          echo \"::error title=$TITLE::$MESSAGE\"",
    "          echo \"$MESSAGE\" >> \"$GITHUB_STEP_SUMMARY\"",
    "          exit 1",
)
INSTALL_STEP_LINES = (
    "      - name: Install gitleaks v8.30.1",
    "        if: github.event.pull_request.draft != true",
    "        shell: bash",
    "        env:",
    "          ARCHIVE_SHA256: >-",
    "            551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "        run: |",
    "          set -euo pipefail",
    "          # On pull_request_target the workspace root is the trusted checkout,",
    "          # so tools/release_install/install.sh is the trusted copy.",
    "          bash tools/release_install/install.sh \\",
    "            gitleaks \\",
    "            https://github.com/gitleaks/gitleaks/releases/download/v8.30.1 \\",
    "            gitleaks_8.30.1_linux_x64.tar.gz \\",
    "            gitleaks_8.30.1_checksums.txt \\",
    "            \"${ARCHIVE_SHA256}\"",
    "          bin_dir=\"$(tail -n 1 \"${GITHUB_PATH}\")\"",
    "          \"${bin_dir}/gitleaks\" version",
)
STEP_GUARD_LINE = "        if: github.event.pull_request.draft != true"
CHECKOUT_PIN_LINES = (
    "        # yamllint disable-line rule:line-length",
    "        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1",
    "        with:",
)
DATA_CHECKOUT_COMMENTS = (
    "        # Fork heads are checked out into scan-target as data only; no later",
    "        # step runs a file from scan-target. The job token is contents: read,",
    "        # persist-credentials is false, and the job reads no secrets. The",
    "        # trusted checkout keeps the default ref, so the guard leaves it alone.",
)
TRUSTED_CHECKOUT_LINES = (
    "      - name: Check out the trusted workflow source",
    STEP_GUARD_LINE,
    *CHECKOUT_PIN_LINES,
    *TRUSTED_WITH,
)
DATA_CHECKOUT_LINES = (
    "      - name: Check out the scanned commit as data",
    STEP_GUARD_LINE,
    *DATA_CHECKOUT_COMMENTS,
    *CHECKOUT_PIN_LINES,
    *DATA_WITH,
)
SCOPE_STEP_LINES = (
    "      - name: Check secret exception scope and expiry",
    STEP_GUARD_LINE,
    "        shell: bash",
    "        env:",
    "          FAE_REQUIRE_GITLEAKS: '1'",
    SCOPE_ENV_LINE,
    "        run: |",
    f"          {SCOPE_STEP_CMD}",
)
# The last step fails the job when either scan log holds an ERR line (grep status 0) or cannot be read (status 2).
# Its `if:` names no status function, so it implies success(): it runs only after both scans exited 0, which is the
# result gitleaks 8.30.1 gives after a git error.
ERROR_CHECK_STEP_NAME = "Fail when gitleaks logged an error"
ERROR_CHECK_CMD = (
    "status=0\n"
    f"          grep -q ' ERR ' {TRUSTED_SCAN_LOG} {HEAD_SCAN_LOG} || status=$?\n"
    '          if [ "${status}" -ne 1 ]; then\n'
    '            echo "::error title=gitleaks logged an error::A scan log holds an ERR line or is missing."\n'
    "            exit 1\n"
    "          fi"
)
ERROR_CHECK_STEP_LINES = (
    f"      - name: {ERROR_CHECK_STEP_NAME}",
    STEP_GUARD_LINE,
    "        shell: bash",
    "        run: |",
    f"          {ERROR_CHECK_CMD}",
)
EXPECTED_STEP_COUNT = 8
ERROR_CHECK_INDEX = EXPECTED_STEP_COUNT - 1
EXPECTED_STEPS = tuple(
    (index, lines[0].removeprefix("      - name: "), "\n".join(lines) + "\n")
    for index, lines in (
        (0, DRAFT_STOP_STEP_LINES), (1, TRUSTED_CHECKOUT_LINES), (2, DATA_CHECKOUT_LINES), (3, INSTALL_STEP_LINES),
        (4, SCOPE_STEP_LINES), (ERROR_CHECK_INDEX, ERROR_CHECK_STEP_LINES),
    )
)
EXPECTED_STEP_NAMES = {index: name for index, name, _text in EXPECTED_STEPS}
STEP_COUNT_FAULT = f"secrets.yml: the job must hold exactly {EXPECTED_STEP_COUNT} steps"
JOB_TAIL_FAULT = (
    "secrets.yml: no job key may follow the steps list (no if, continue-on-error, defaults or env after steps)"
)
TOP_LEVEL_LINES = ("name: Secret scan", "'on':", "permissions: {}", "concurrency:", "jobs:")
PULL_REQUEST_TYPES = "    types: [opened, synchronize, reopened, ready_for_review, edited]"
ON_LINES = (
    "'on':",
    "  pull_request_target:",
    PULL_REQUEST_TYPES,
    "  push:",
    "    branches: ['main']",
    "  merge_group:",
)
CONCURRENCY_LINES = (
    "  group: >-",
    "    ${{ github.workflow }}-${{ github.event_name }}-${{",
    "    github.event.pull_request.number }}-${{",
    "    github.event.pull_request.draft }}-${{",
    "    github.event.pull_request.head.sha || github.run_id }}",
    CANCEL_LINE,
)
ON_FAULT = (
    "secrets.yml: the 'on' block must be exactly pull_request_target with the five types, "
    "push to main and merge_group"
)
CONCURRENCY_FAULT = (
    "secrets.yml: the concurrency block must be exactly its comment lines, the group of workflow, event name, "
    "pull request number, draft state and head commit, and the cancel line"
)
JOB_HEADER_LINES = (
    "jobs:",
    "  secrets:",
    "    name: Secret scan",
    "    runs-on: ubuntu-26.04",
    "    timeout-minutes: 10",
    "    permissions:",
    "      contents: read",
    "    steps:",
)
TOP_LEVEL_FAULT = (
    "secrets.yml: top-level keys must be exactly name, 'on', permissions: {}, concurrency and jobs "
    "(no defaults or env)"
)
JOB_HEADER_FAULT = (
    "secrets.yml: the secrets job header must be exactly name, runs-on, timeout-minutes and permissions "
    "contents: read before steps (no if, continue-on-error, defaults, env, strategy or container)"
)
ONE_JOB_FAULT = "secrets.yml: jobs must hold only the secrets job"
DRAFT_KEY = "github.event.pull_request.draft"
# The exact group secrets.yml must hold, and the shared loader's fault for a tab where YAML wants indentation.
SECRETS_GROUP_FAULT = f"secrets.yml: {group_template_fault(GROUP_KEYS + (EVENT_NAME_KEY,))}"
TAB_YAML_FAULT = "secrets.yml: invalid YAML: found character '\\t' that cannot start any token"
# A text whose jobs.secrets.steps sequence the shared loader cannot compose (a tab, a renamed jobs key) gives no step
# blocks, so every step check faults, in this order, and the unsafe-flag check finds no data checkout to hold it.
STEPS_UNREAD_FAULTS = (
    STEP_COUNT_FAULT,
    "secrets.yml: missing draft pull request stop step at steps[0]",
    "secrets.yml: the job must hold exactly two checkout steps",
    "secrets.yml: install step must invoke tools/release_install/install.sh for gitleaks v8.30.1 and check its version",
    "secrets.yml: scope step must run test_secret_scope.py with FAE_REQUIRE_GITLEAKS: '1' "
    "and FAE_SECRET_SCAN_ROOT in scan-target",
    "secrets.yml: missing full-history gitleaks git step",
    "secrets.yml: missing the gitleaks git step with the scanned commit's .gitleaks.toml "
    "(catches a removed allowlist entry)",
)
HEAD_CONFIG = re.compile(r"--config[ =]+(?:\./)?scan-target/")
SECRETS_SPAN = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)
RUN_KEY = re.compile(r"(?P<indent> *)run:(?P<rest>.*)")
RUN_EXPRESSION_TAIL = "] run block holds a ${{ }} expression; pass values through env"
DRAFT_STOP_HEADER = (
    "      - name: Stop on a draft pull request\n"
    "        if: github.event.pull_request.draft == true\n"
)
DRAFT_STOP_RUN_EXIT = re.compile(
    r"^        run: \|[+-]?(?:\s+#.*)?\n(?:          [^\n]*\n|\n)*          exit 1\n*\Z",
    re.MULTILINE,
)
NON_DRAFT_STEP_HEADER = re.compile(
    r"\A      - name: [A-Za-z0-9][A-Za-z0-9 ._-]*\n"
    r"        if: github\.event\.pull_request\.draft != true(?:\n|\Z)"
)
STEP_IF_KEY = re.compile(
    r"^(?:      -\s+|        )(?:(?:[!&]\S*\s+)*(?:if|'if'|\"(?:if|[^\"\n]*\\[^\"\n]*)\")\s*:|\{[^}\n]*\bif\b\s*:)",
    re.MULTILINE,
)
INSTALL_STEP_MARKERS = (
    "tools/release_install/install.sh",
    "https://github.com/gitleaks/gitleaks/releases/download/v8.30.1",
    "gitleaks_8.30.1_linux_x64.tar.gz",
    "gitleaks_8.30.1_checksums.txt",
    "${ARCHIVE_SHA256}",
    "${GITHUB_PATH}",
    '"${bin_dir}/gitleaks" version',
)
DELETED_HISS12_ENTRY = (
    "  - rule: HISS-12\n"
    "    path: research/v0.48/manifest.json\n"
    "    tool: generic-api-key\n"
    "    reason: line 293 is the sha256 the byte-exact v0.48 research record lists for "
    "research/18-runtime-api-evidence.md, equal to that file's hash (tools/research_import/check_tree.py against "
    'docs/research/v048-members.tsv); gitleaks reads a hex digest beside a key name holding "api" as a key; '
    "editing the file breaks the receipt, so the finding is excused here; category D\n"
    '    expires: "2027-03-30"\n'
    "    category: D\n"
)


def is_rule_id(value: str) -> bool:
    """Return True when value is a non-empty trimmed rule identifier."""
    return bool(value) and value == value.strip()


def is_literal_path(pattern: str) -> bool:
    """Return True when pattern equals '^' + re.escape(literal) + '$' for its own non-empty literal."""
    if len(pattern) < 3 or not pattern.startswith("^") or not pattern.endswith(DOLLAR):
        return False
    literal = ESCAPED_CHAR.sub(r"\1", pattern[1:-1])
    return bool(literal) and pattern == f"^{re.escape(literal)}{DOLLAR}"


def is_sha256_regex(pattern: str) -> bool:
    """Return True when pattern matches one anchored 64-character lowercase hex sha256 value."""
    return SHA256_REGEX.fullmatch(pattern) is not None


def string_list_faults(item: dict, index: int, key: str, check, requirement: str) -> list[str]:
    """Return the faults of a required single-entry string list on allowlists[index]."""
    where = f"allowlists[{index}].{key}"
    values = item.get(key)
    if not isinstance(values, list):
        return [f"{where}: must be a single-entry list ({requirement}), got {type(values).__name__}"]
    if len(values) != 1:
        return [f"{where}: must hold exactly 1 entry ({requirement}), got {len(values)}"]
    entry = values[0]
    if not isinstance(entry, str) or not check(entry):
        return [f"{where}: invalid entry {entry!r} ({requirement})"]
    return []


def description_faults(value: object, index: int, today: datetime.date) -> list[str]:
    """Return the faults of allowlists[index].description against MEL category, interval and expiry."""
    where = f"allowlists[{index}].description"
    if not isinstance(value, str):
        return [f"{where}: missing or non-string description"]
    match = DESCRIPTION.fullmatch(value)
    if match is None:
        return [f"{where}: must match '<reason> | category: <A-D> | entered: YYYY-MM-DD | expires: YYYY-MM-DD'"]
    try:
        entered = datetime.date.fromisoformat(match["entered"])
        expires = datetime.date.fromisoformat(match["expires"])
    except ValueError as error:
        return [f"{where}: invalid calendar date ({error})"]
    faults: list[str] = []
    category = match["category"]
    if category in INTERVALS:
        expected = entered + datetime.timedelta(days=INTERVALS[category])
        if expires != expected:
            faults.append(
                f"{where}: category {category} expires {expires} != entered {entered} + "
                f"{INTERVALS[category]} days ({expected})"
            )
    elif expires <= entered:
        faults.append(f"{where}: category A expires {expires} must be after entered {entered}")
    if entered > today:
        faults.append(f"{where}: entered {entered} is after today {today}")
    if expires < today:
        faults.append(f"{where}: expired on {expires} (today is {today})")
    return faults


def item_faults(item: object, index: int, today: datetime.date) -> list[str]:
    """Return all allow-list faults of allowlists[index]."""
    if not isinstance(item, dict):
        return [f"allowlists[{index}]: expected table, got {type(item).__name__}"]
    if len(item) > MAX_KEYS:
        return [f"allowlists[{index}]: {len(item)} keys exceed bound of {MAX_KEYS}"]
    faults = [
        f"allowlists[{index}].{key}: unexpected key; allowed keys are {', '.join(ALLOWED_ITEM_KEYS)}"
        for key in sorted(set(item) - set(ALLOWED_ITEM_KEYS))
    ]
    faults.extend(description_faults(item.get("description"), index, today))
    if item.get("condition") != "AND":
        faults.append(f"allowlists[{index}].condition: must be 'AND', got {item.get('condition')!r}")
    faults.extend(string_list_faults(item, index, "targetRules", is_rule_id, "non-empty rule id string"))
    faults.extend(string_list_faults(item, index, "paths", is_literal_path, "anchored re.escape(literal) path"))
    faults.extend(string_list_faults(item, index, "regexes", is_sha256_regex, "anchored 64-hex sha256 value"))
    return faults


def top_level_faults(config: dict) -> list[str]:
    """Return top-level and [extend] faults of a parsed gitleaks configuration."""
    if len(config) > MAX_KEYS:
        return [f"config: {len(config)} keys exceed bound of {MAX_KEYS}"]
    faults: list[str] = []
    if "allowlist" in config:
        faults.append("allowlist: legacy singular [allowlist] table is forbidden; use [[allowlists]]")
    for key in sorted(set(config) - ALLOWED_TOP_KEYS - {"allowlist"}):
        faults.append(f"{key}: unexpected top-level key; allowed keys are title, extend, allowlists")
    if "title" in config and not isinstance(config["title"], str):
        faults.append("title: must be a string")
    extend = config.get("extend")
    if not isinstance(extend, dict):
        faults.append("extend.useDefault: [extend] table with useDefault = true is required")
    elif len(extend) > MAX_KEYS:
        faults.append(f"extend: {len(extend)} keys exceed bound of {MAX_KEYS}")
    else:
        if extend.get("useDefault") is not True:
            faults.append(f"extend.useDefault: must be true, got {extend.get('useDefault')!r}")
        for key in sorted(set(extend) - {"useDefault"}):
            faults.append(f"extend.{key}: unexpected key in [extend]; only useDefault is permitted")
    return faults


def allowlist_faults(config: dict, today: datetime.date) -> list[str]:
    """Return policy faults of a parsed .gitleaks.toml dict evaluated on today."""
    if not isinstance(today, datetime.date) or isinstance(today, datetime.datetime):
        raise TypeError("today must be a datetime.date")
    if not isinstance(config, dict):
        return ["config: expected top-level table"]
    faults = top_level_faults(config)
    allowlists = config.get("allowlists", [])
    if not isinstance(allowlists, list):
        faults.append("allowlists: must be a list of tables")
    elif len(allowlists) > MAX_ALLOWLISTS:
        faults.append(f"allowlists: {len(allowlists)} entries exceed bound of {MAX_ALLOWLISTS}")
    else:
        for index, item in enumerate(allowlists):
            faults.extend(item_faults(item, index, today))
    return faults


def standards_faults(text: str) -> list[str]:
    """Return a fault when .standards.yaml text contains any HISS-12 substring."""
    if "HISS-12" in text:
        return [STANDARDS_HISS12_FAULT]
    return []


def valid_item(**overrides: object) -> dict:
    """Return one valid [[allowlists]] item dict with optional field overrides."""
    item: dict[str, object] = {
        "description": VALID_DESCRIPTION,
        "condition": "AND",
        "targetRules": ["generic-api-key"],
        "paths": [VALID_PATH],
        "regexes": [f"^{PLANTED_DIGEST}{DOLLAR}"],
    }
    item.update(overrides)
    return item


def valid_config(items: list[dict] | None = None, **top_overrides: object) -> dict:
    """Return a valid parsed .gitleaks.toml dict with optional item list and top-level overrides."""
    config: dict[str, object] = {
        "title": "fae gitleaks policy",
        "extend": {"useDefault": True},
        "allowlists": [valid_item()] if items is None else items,
    }
    config.update(top_overrides)
    return config


def toml_value(value: object) -> str:
    """Return TOML text for a bool, an ASCII string or a list of ASCII strings; anything non-ASCII raises ValueError.

    json.dumps (CPython Lib/json/encoder.py ESCAPE_ASCII, ESCAPE_DCT) escapes quote and backslash with a backslash,
    \\b \\t \\n \\f \\r with their short escapes and every other character outside space..tilde as \\uXXXX; a TOML
    basic string accepts all of these. Non-ASCII characters are refused with TOML_ASCII_FAULT: json writes an astral
    one as a surrogate pair, which TOML rejects, and ensure_ascii=False would leave U+007F raw, which a TOML basic
    string forbids."""
    if isinstance(value, bool):
        return "true" if value else "false"
    texts = value if isinstance(value, list) else [value]
    if any(isinstance(text, str) and not text.isascii() for text in texts):
        raise ValueError(TOML_ASCII_FAULT)
    return json.dumps(value)


def render_gitleaks_toml(config: dict) -> str:
    """Return TOML text for the dict shape of valid_config: title, an [extend] table and [[allowlists]] tables."""
    allowlists = config["allowlists"]
    if len(allowlists) > MAX_ALLOWLISTS:
        raise ValueError(f"allowlists count {len(allowlists)} exceeds {MAX_ALLOWLISTS}")
    lines = [f"title = {toml_value(config['title'])}", "", "[extend]"]
    lines.extend(f"{key} = {toml_value(value)}" for key, value in config["extend"].items())
    for item in allowlists:  # bound: MAX_ALLOWLISTS tables
        lines.extend(["", "[[allowlists]]"])
        lines.extend(f"{key} = {toml_value(value)}" for key, value in item.items())
    return "\n".join(lines) + "\n"


def statement_scope(statement: ast.stmt) -> str:
    """Return the scope name of a module-level statement: a function name, a single assigned name, else ''."""
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return statement.name
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, ast.AnnAssign):
        targets = [statement.target]
    else:
        return ""
    names = [target.id for target in targets if isinstance(target, ast.Name)]
    return names[0] if len(names) == 1 else ""


def node_scopes(tree: ast.Module) -> dict[int, str]:
    """Return id(node) -> scope name for every node: the innermost function name, else the module-level assignment."""
    scopes: dict[int, str] = {}
    stack = [(statement, statement_scope(statement)) for statement in tree.body]
    for _step in range(MAX_AST_NODES):  # bound: MAX_AST_NODES nodes, one popped per step
        if not stack:
            return scopes
        node, scope = stack.pop()
        scopes[id(node)] = scope
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = node.name
        stack.extend((child, scope) for child in ast.iter_child_nodes(node))
    raise ValueError(f"source holds more than {MAX_AST_NODES} syntax nodes")


def names_in(node: ast.AST) -> set[str]:
    """Return the identifiers of every Name node at or under node."""
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def root_aliases(tree: ast.Module) -> set[str]:
    """Return ROOT_NAMES plus every name assigned from an expression that uses one of them, to a fixed point."""
    names = set(ROOT_NAMES)
    for _round in range(MAX_KEYS):  # bound: MAX_KEYS rounds, each adds at least one name or stops
        grown = set(names)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                if names_in(node.value) & names:
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    grown.update(target.id for target in targets if isinstance(target, ast.Name))
        if grown == names:
            return names
        names = grown
    raise ValueError(f"root aliases did not settle in {MAX_KEYS} rounds")


def is_trusted_root_read(node: ast.AST, scope: str, tainted: set[str]) -> bool:
    """Return True for an offence outside ROOT_SCOPES: a ROOT or __file__ load, or .parent on a tainted name."""
    if scope in ROOT_SCOPES:
        return False
    if isinstance(node, ast.Name):
        return isinstance(node.ctx, ast.Load) and node.id in ROOT_NAMES
    if isinstance(node, ast.Attribute) and node.attr in PARENT_ATTRS:
        return bool(names_in(node.value) & tainted)
    return False


def is_stray_name_literal(node: ast.AST, scope: str) -> bool:
    """Return True for a string constant equal to a data file name outside the constant that names it."""
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        return False
    return node.value in NAME_SCOPES and scope != NAME_SCOPES[node.value]


def trusted_data_paths() -> list[str]:
    """Return the paths of both data files under the trusted root, as the audit hook spells them."""
    return [str(ROOT / GITLEAKS_NAME), str(ROOT / STANDARDS_NAME)]


def trusted_root_reads(source: str) -> list[int]:
    """Return the sorted line numbers where source uses one of the spellings this tripwire names, by allow-list.

    A fast source check for those spellings only; the audit-hook test is the defence for the class. Offences: a data
    file name as a string constant anywhere but its own constant (GITLEAKS_NAME, STANDARDS_NAME); a
    ROOT or __file__ load outside ROOT_SCOPES; a .parent or .parents attribute applied to ROOT, __file__ or a name
    assigned from either, outside ROOT_SCOPES. Raises SyntaxError for source that does not parse."""
    tree = ast.parse(source)
    scopes = node_scopes(tree)
    tainted = root_aliases(tree)
    found: set[int] = set()
    for node in ast.walk(tree):
        scope = scopes.get(id(node), "")
        if is_trusted_root_read(node, scope, tainted) or is_stray_name_literal(node, scope):
            found.add(node.lineno)
    return sorted(found)


class SecretScopeTests(unittest.TestCase):
    """Positive, negative and boundary checks for .gitleaks.toml and .standards.yaml secret scoping."""

    def test_repository_gitleaks_toml_passes_today(self) -> None:
        """The repository .gitleaks.toml parses with tomllib, holds allowlists and has zero faults today."""
        config = tomllib.loads(GITLEAKS_TEXT)
        self.assertTrue(config.get("allowlists"), ".gitleaks.toml holds no [[allowlists]] entries")
        self.assertEqual(allowlist_faults(config, datetime.date.today()), [])

    def test_repository_standards_yaml_has_no_hiss12(self) -> None:
        """The repository .standards.yaml carries no HISS-12 entry."""
        text = STANDARDS_TEXT
        self.assertEqual(standards_faults(text), [])

    def test_deleted_hiss12_entry_gives_one_fault(self) -> None:
        """The pre-fix HISS-12 entry removed from .standards.yaml produces exactly one fault."""
        self.assertEqual(standards_faults(DELETED_HISS12_ENTRY), [STANDARDS_HISS12_FAULT])

    def test_paths_only_and_rule_only_items_are_refused(self) -> None:
        """A paths-only item and a rule-only item are both refused with per-key faults."""
        paths_only = {"description": VALID_DESCRIPTION, "condition": "AND", "paths": [VALID_PATH]}
        rule_only = {"description": VALID_DESCRIPTION, "condition": "AND", "targetRules": ["generic-api-key"]}
        paths_faults = allowlist_faults(valid_config([paths_only]), TODAY_SAMPLE)
        rule_faults = allowlist_faults(valid_config([rule_only]), TODAY_SAMPLE)
        self.assertEqual(len(paths_faults), 2, paths_faults)
        self.assertTrue(any("allowlists[0].targetRules" in fault for fault in paths_faults))
        self.assertTrue(any("allowlists[0].regexes" in fault for fault in paths_faults))
        self.assertEqual(len(rule_faults), 2, rule_faults)
        self.assertTrue(any("allowlists[0].paths" in fault for fault in rule_faults))
        self.assertTrue(any("allowlists[0].regexes" in fault for fault in rule_faults))

    def test_condition_or_and_missing_condition_are_refused(self) -> None:
        """condition = 'OR' and a missing condition key each produce a condition fault."""
        or_faults = allowlist_faults(valid_config([valid_item(condition="OR")]), TODAY_SAMPLE)
        without_condition = valid_item()
        del without_condition["condition"]
        missing_faults = allowlist_faults(valid_config([without_condition]), TODAY_SAMPLE)
        self.assertEqual(len(or_faults), 1, or_faults)
        self.assertIn("allowlists[0].condition", or_faults[0])
        self.assertEqual(len(missing_faults), 1, missing_faults)
        self.assertIn("allowlists[0].condition", missing_faults[0])

    def test_unanchored_or_non_literal_paths_are_refused(self) -> None:
        """Paths missing ^ or $, wildcard paths and unescaped metacharacters are refused."""
        bad_paths = (
            r"research/v0\.48/manifest\.json" + DOLLAR,
            r"^research/v0\.48/manifest\.json",
            r"research/v0\.48/manifest\.json",
            r"^research/.*" + DOLLAR,
            r"^research/v0.48/manifest.json" + DOLLAR,
            r"^research/foo\$",
            r"^research/foo\\\$",
            r"^" + DOLLAR,
            "^research/a\nb" + DOLLAR,
            "^research/a\\\nb" + DOLLAR,
        )
        for bad_path in bad_paths:
            with self.subTest(path=bad_path):
                faults = allowlist_faults(valid_config([valid_item(paths=[bad_path])]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].paths", faults[0])

    def test_non_value_regexes_are_refused(self) -> None:
        """Wildcard regexes and sha256 character-class patterns (not one digest value) are refused."""
        bad_regexes = (
            ".*",
            "^[0-9a-f]{64}" + DOLLAR,
            PLANTED_DIGEST,
            f"^{PLANTED_DIGEST[:63]}{DOLLAR}",
            f"^{PLANTED_DIGEST.upper()}{DOLLAR}",
        )
        for bad_regex in bad_regexes:
            with self.subTest(regex=bad_regex):
                faults = allowlist_faults(valid_config([valid_item(regexes=[bad_regex])]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].regexes", faults[0])

    def test_extra_item_keys_are_refused(self) -> None:
        """Extra [[allowlists]] keys such as commits and regexTarget are refused by name."""
        for extra_key, extra_val in (("commits", ["abc"]), ("regexTarget", "line"), ("stopwords", ["key"])):
            with self.subTest(key=extra_key):
                faults = allowlist_faults(valid_config([valid_item(**{extra_key: extra_val})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{extra_key}", faults[0])

    def test_legacy_allowlist_and_non_default_extend_are_refused(self) -> None:
        """A legacy singular [allowlist] table and [extend] useDefault = false are both refused."""
        legacy = tomllib.loads('[extend]\nuseDefault = true\n\n[allowlist]\npaths = ["^a$"]\n')
        legacy_faults = allowlist_faults(legacy, TODAY_SAMPLE)
        self.assertEqual(len(legacy_faults), 1, legacy_faults)
        self.assertIn("allowlist", legacy_faults[0])

        no_default = tomllib.loads("[extend]\nuseDefault = false\n")
        extend_faults = allowlist_faults(no_default, TODAY_SAMPLE)
        self.assertEqual(len(extend_faults), 1, extend_faults)
        self.assertIn("extend.useDefault", extend_faults[0])

        disabled = valid_config(extend={"useDefault": True, "disabledRules": ["generic-api-key"]})
        disabled_faults = allowlist_faults(disabled, TODAY_SAMPLE)
        self.assertEqual(len(disabled_faults), 1, disabled_faults)
        self.assertIn("extend.disabledRules", disabled_faults[0])

    def test_description_missing_fields_and_wrong_intervals_are_refused(self) -> None:
        """Descriptions missing category or expires, or with wrong MEL interval math, are refused."""
        bad_descriptions = (
            "manifest sha256 digest | entered: 2026-11-30 | expires: 2027-03-30",
            "manifest sha256 digest | category: D | entered: 2026-11-30",
            "manifest sha256 digest | category: D | entered: 2026-11-30 | expires: 2027-03-31",
            "manifest sha256 digest | category: A | entered: 2026-12-01 | expires: 2026-12-01",
            "manifest sha256 digest | category: D | entered: 2026-02-29 | expires: 2026-06-29",
        )
        for desc in bad_descriptions:
            with self.subTest(description=desc):
                faults = allowlist_faults(valid_config([valid_item(description=desc)]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn("allowlists[0].description", faults[0])

    def test_expired_entry_and_entry_at_expiry_are_refused(self) -> None:
        """An entry expired on 2026-01-01 fails on 2026-12-01, and a synthetic entry fails the day after its expiry."""
        expired_desc = "manifest sha256 digest | category: D | entered: 2025-09-03 | expires: 2026-01-01"
        expired_item = valid_item(description=expired_desc)
        self.assertEqual(allowlist_faults(valid_config([expired_item]), datetime.date(2026, 1, 1)), [])
        expired_faults = allowlist_faults(valid_config([expired_item]), datetime.date(2026, 12, 1))
        self.assertEqual(len(expired_faults), 1, expired_faults)
        self.assertIn("allowlists[0].description", expired_faults[0])

        config = valid_config([valid_item(description=VALID_DESCRIPTION)])
        self.assertEqual(allowlist_faults(config, datetime.date(2027, 3, 30)), [])
        at_expiry = allowlist_faults(config, datetime.date(2027, 3, 31))
        self.assertEqual(len(at_expiry), 1, at_expiry)
        self.assertIn("allowlists[0].description", at_expiry[0])

    def test_mel_categories_a_b_c_and_escaped_paths_pass(self) -> None:
        """MEL categories A, B (+3d) and C (+10d) and re.escape literals with metacharacters pass."""
        cases = (
            ("reason | category: A | entered: 2026-11-30 | expires: 2026-12-01", "docs/research/v048-members.tsv"),
            ("reason | category: B | entered: 2026-11-30 | expires: 2026-12-03", "dir/c++_[1].json"),
            ("reason | category: C | entered: 2026-11-30 | expires: 2026-12-10", "a/b.txt"),
        )
        for desc, literal in cases:
            with self.subTest(description=desc):
                escaped = f"^{re.escape(literal)}{DOLLAR}"
                self.assertEqual(allowlist_faults(valid_config([valid_item(description=desc, paths=[escaped])]),
                                                  TODAY_SAMPLE), [])

    def test_single_entry_scope_lists_pass(self) -> None:
        """An allow-list item with exactly one targetRules, one paths and one regexes entry passes."""
        item = valid_item()
        self.assertEqual(len(item["targetRules"]), 1)
        self.assertEqual(len(item["paths"]), 1)
        self.assertEqual(len(item["regexes"]), 1)
        self.assertEqual(allowlist_faults(valid_config([item]), TODAY_SAMPLE), [])

    def test_empty_scope_lists_are_refused(self) -> None:
        """An empty or non-list paths, targetRules or regexes field gives one fault naming the key."""
        for key in ("paths", "targetRules", "regexes"):
            with self.subTest(key=key):
                faults = allowlist_faults(valid_config([valid_item(**{key: []})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{key}", faults[0])
                self.assertIn("got 0", faults[0])
        scalar_faults = allowlist_faults(valid_config([valid_item(paths=VALID_PATH)]), TODAY_SAMPLE)
        self.assertEqual(len(scalar_faults), 1, scalar_faults)
        self.assertIn("allowlists[0].paths", scalar_faults[0])

    def test_multiple_paths_rules_or_regexes_are_refused(self) -> None:
        """Two paths, two targetRules or two regexes each produce one fault naming the key and count 2."""
        second_path = f"^{re.escape('docs/research/v048-members.tsv')}{DOLLAR}"
        cases = (
            ("paths", [VALID_PATH, second_path]),
            ("targetRules", ["generic-api-key", "github-pat"]),
            ("regexes", [f"^{PLANTED_DIGEST}{DOLLAR}", f"^{'b' * 64}{DOLLAR}"]),
        )
        for key, values in cases:
            with self.subTest(key=key):
                faults = allowlist_faults(valid_config([valid_item(**{key: values})]), TODAY_SAMPLE)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(f"allowlists[0].{key}", faults[0])
                self.assertIn("got 2", faults[0])

    def test_entered_equal_to_today_passes(self) -> None:
        """An entry whose entered date equals today passes at the boundary."""
        desc_d = "manifest sha256 digest | category: D | entered: 2026-12-01 | expires: 2027-03-31"
        desc_a = "manifest sha256 digest | category: A | entered: 2026-12-01 | expires: 2026-12-02"
        for desc in (desc_d, desc_a):
            with self.subTest(description=desc):
                self.assertEqual(allowlist_faults(valid_config([valid_item(description=desc)]), TODAY_SAMPLE), [])

    def test_future_entered_date_is_refused(self) -> None:
        """An entered date one day after today produces one fault naming the item index and both dates."""
        future_d = "manifest sha256 digest | category: D | entered: 2026-12-02 | expires: 2027-04-01"
        faults = allowlist_faults(valid_config([valid_item(description=future_d)]), TODAY_SAMPLE)
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("allowlists[0].description", faults[0])
        self.assertIn("2026-12-02", faults[0])
        self.assertIn("2026-12-01", faults[0])

        second_faults = allowlist_faults(valid_config([valid_item(), valid_item(description=future_d)]), TODAY_SAMPLE)
        self.assertEqual(len(second_faults), 1, second_faults)
        self.assertIn("allowlists[1].description", second_faults[0])


def manifest_fixture_text(digest: str) -> str:
    """Build a minimal JSON object holding the v0.48 manifest line 293 key shape for digest."""
    member = "/".join(MANIFEST_MEMBER_PARTS)
    return '{\n    "' + member + '": "' + digest + '"\n}\n'


def step_index(steps: list[str], needle: str) -> int | None:
    """Return the single step index containing needle, or None when absent or duplicated."""
    if len(steps) > MAX_KEYS:
        raise ValueError(f"workflow step count {len(steps)} exceeds {MAX_KEYS}")
    matches = [idx for idx, step in enumerate(steps) if needle in step]
    return matches[0] if len(matches) == 1 else None


def has_all_markers(text: str, markers: tuple[str, ...]) -> bool:
    """Return True when every marker substring appears in text."""
    return all(marker in text for marker in markers)


def only_index(indexes: list[int]) -> int | None:
    """Return the one index of indexes, or None when it holds none or several."""
    return indexes[0] if len(indexes) == 1 else None


def checkout_faults(steps: list[str]) -> tuple[list[str], int | None, int | None]:
    """Return the checkout faults and the indexes of the trusted checkout (no `path:`) and the data checkout.

    Exactly two steps must hold `uses: actions/checkout@`, else one fault and no indexes. The trusted checkout's
    `with:` lines must equal TRUSTED_WITH and the data checkout's must equal DATA_WITH, which holds
    `path: scan-target` and `allow-unsafe-pr-checkout: true`."""
    checkouts = [idx for idx, step in enumerate(steps) if CHECKOUT_USES in step]
    if len(checkouts) != 2:
        return ["secrets.yml: the job must hold exactly two checkout steps"], None, None
    trusted = only_index([idx for idx in checkouts if "path:" not in steps[idx]])
    data = only_index([idx for idx in checkouts if "path: scan-target" in steps[idx]])
    faults: list[str] = []
    if trusted is None or with_lines(steps[trusted]) != list(TRUSTED_WITH):
        faults.append(TRUSTED_CHECKOUT_FAULT)
    if data is None or with_lines(steps[data]) != list(DATA_WITH):
        faults.append(DATA_CHECKOUT_FAULT)
    return faults, trusted, data


def step_block_fault(index: int) -> str:
    """Return the fault text for step index (0-4 or 7) whose whole block differs from EXPECTED_STEPS."""
    return f"secrets.yml: steps[{index}] must equal its exact block ({EXPECTED_STEP_NAMES[index]})"


def step_differs(step: str, expected: str) -> bool:
    """Return True when a step block differs from its expected text, ignoring trailing blank lines."""
    return step.rstrip() != expected.rstrip()


def step_block_faults(steps: list[str]) -> list[str]:
    """Return the step-count fault, or one fault per step 0-4 or 7 whose whole block differs from EXPECTED_STEPS.

    Exactly EXPECTED_STEP_COUNT steps must exist; with another count the single count fault is given and no block is
    compared (positions shifted). Steps 5 and 6 are the scan steps, compared by scan_block_faults, and step 7 is the
    error check, so it runs after both scans. Each block is an allow-list: an added key (continue-on-error,
    timeout-minutes, working-directory), a changed run line or a plain-scalar continuation under `if:` differs."""
    if len(steps) != EXPECTED_STEP_COUNT:
        return [STEP_COUNT_FAULT]
    return [
        step_block_fault(index)
        for index, _name, text in EXPECTED_STEPS  # bound: EXPECTED_STEPS
        if step_differs(steps[index], text)
    ]


def scan_block_faults(steps: list[str], found: tuple[int | None, int | None]) -> list[str]:
    """Return one fault for each found scan step (steps 5 and 6) whose whole block differs from scan_step_block.

    found holds the trusted and head scan indexes; None is skipped (a missing step has its own fault). The block is an
    allow-list: any extra key (continue-on-error, working-directory) or run line before the command differs."""
    faults: list[str] = []
    for (fault, name, command), index in zip(SCAN_BLOCKS, found):  # bound: SCAN_BLOCKS
        if index is not None and step_differs(steps[index], scan_step_block(name, command)):
            faults.append(fault)
    return faults


def scan_step_faults(steps: list[str]) -> tuple[list[str], int | None, int | None]:
    """Return the scan faults and the indexes of the trusted scan step and the scanned commit's scan step.

    Each step is found by its exact command (SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD), then its whole block must equal the
    expected one (scan_block_faults). With the trusted scan missing, a step other than the head scan that reads
    `--config scan-target/` gets the named fault, else the generic one."""
    scan = step_index(steps, SCAN_STEP_CMD)
    head = step_index(steps, HEAD_SCAN_STEP_CMD)
    faults: list[str] = []
    if scan is None and any(HEAD_CONFIG.search(step) for idx, step in enumerate(steps) if idx != head):  # bound: steps
        faults.append(
            "secrets.yml: scan step must read the trusted .gitleaks.toml, "
            "not the scanned commit's scan-target/.gitleaks.toml"
        )
    elif scan is None:
        faults.append("secrets.yml: missing full-history gitleaks git step")
    if head is None:
        faults.append(
            "secrets.yml: missing the gitleaks git step with the scanned commit's .gitleaks.toml "
            "(catches a removed allowlist entry)"
        )
    faults.extend(scan_block_faults(steps, (scan, head)))
    return faults, scan, head


def strictly_increasing(order: tuple[int, ...]) -> bool:
    """Return True when every index is strictly less than the next one (a tie fails); the caller passes no None."""
    return all(left < right for left, right in zip(order, order[1:]))  # bound: order


def secrets_step_faults(steps: list[str]) -> list[str]:
    """Return step-content and step-ordering faults for the secrets.yml job steps.

    Checkouts, install, scope and both scans (trusted config, then the scanned commit's config) must be present and
    ordered trusted checkout < data checkout < install < scope < trusted scan < head scan."""
    faults, trusted, data = checkout_faults(steps)
    install = step_index(steps, "gitleaks_8.30.1_linux_x64.tar.gz")
    scope = step_index(steps, SCOPE_STEP_CMD)
    if install is None or not has_all_markers(steps[install], INSTALL_STEP_MARKERS):
        faults.append(
            "secrets.yml: install step must invoke tools/release_install/install.sh for gitleaks v8.30.1 "
            "and check its version"
        )
    elif HEX64_VALUE.search(steps[install]) is None:
        faults.append("secrets.yml: install step must carry the expected 64-hex archive sha256")
    if (
        scope is None
        or "FAE_REQUIRE_GITLEAKS: '1'" not in steps[scope]
        or SCOPE_ENV_LINE not in steps[scope].splitlines()
    ):
        faults.append(
            "secrets.yml: scope step must run test_secret_scope.py with FAE_REQUIRE_GITLEAKS: '1' "
            "and FAE_SECRET_SCAN_ROOT in scan-target"
        )
    scan_faults, scan, head = scan_step_faults(steps)
    faults.extend(scan_faults)
    order = (trusted, data, install, scope, scan, head)
    if None not in order and not strictly_increasing(order):
        faults.append(
            "secrets.yml: step order must be trusted checkout < data checkout < install < scope < scan "
            f"< head scan, got {order}"
        )
    return faults


def run_text(lines: list[str]) -> str:
    """Return the rest of the first `run:` line and the lines under it indented deeper, or "" without a run key."""
    for number, line in enumerate(lines):
        key = RUN_KEY.fullmatch(line)
        if key is None:
            continue
        indent = len(key["indent"])
        parts = [key["rest"]]
        for follow in lines[number + 1:]:
            if follow.strip() and len(follow) - len(follow.lstrip(" ")) <= indent:
                break
            parts.append(follow)
        return "\n".join(parts)
    return ""


def run_block_faults(steps: list[str]) -> list[str]:
    """Return a fault for each step whose `run:` line or the block under it holds a ${{ }} expression.

    The block is the lines after the `run:` key that are indented deeper than it (or blank); values reach a script
    through env, never through an expression pasted into the script text."""
    if len(steps) > MAX_KEYS:
        raise ValueError(f"workflow step count {len(steps)} exceeds {MAX_KEYS}")
    faults: list[str] = []
    for index, step in enumerate(steps):
        lines = step.splitlines()
        if len(lines) > MAX_LINES:
            raise ValueError(f"workflow step line count {len(lines)} exceeds {MAX_LINES}")
        if "${{" in run_text(lines):
            faults.append("secrets.yml: steps[" + str(index) + RUN_EXPRESSION_TAIL)
    return faults


def draft_step_faults(steps: list[str]) -> list[str]:
    """Return faults when step 0 is not the draft stop step or any later step lacks the non-draft guard."""
    step_count = len(steps)
    if step_count > MAX_KEYS:
        raise ValueError(f"workflow step count {step_count} exceeds {MAX_KEYS}")
    if step_count == 0:
        return ["secrets.yml: missing draft pull request stop step at steps[0]"]
    faults: list[str] = []
    first = steps[0]
    if (
        not first.startswith(DRAFT_STOP_HEADER)
        or DRAFT_STOP_RUN_EXIT.search(first) is None
        or len(STEP_IF_KEY.findall(first)) != 1
    ):
        faults.append(
            "secrets.yml: steps[0] must be 'Stop on a draft pull request' with "
            "`if: github.event.pull_request.draft == true` and `exit 1`"
        )
    for index in range(1, step_count):
        step = steps[index]
        if NON_DRAFT_STEP_HEADER.match(step) is None or len(STEP_IF_KEY.findall(step)) != 1:
            faults.append(
                f"secrets.yml: steps[{index}] must carry `if: github.event.pull_request.draft != true` after `- name:`"
            )
    return faults


def job_permission_lines(lines: list[str]) -> list[str] | None:
    """Return the lines indented by six spaces under the first `    permissions:` line, or None without that key."""
    if "    permissions:" not in lines:
        return None
    block: list[str] = []
    for line in lines[lines.index("    permissions:") + 1:]:
        if not line.startswith("      "):
            break
        block.append(line)
    return block


def job_tail_faults(lines: list[str]) -> list[str]:
    """Return the tail fault when a line after the first `    steps:` is neither a step line nor a comment.

    Every line after the steps key that is not empty, spaces only or a comment must be indented by six spaces or
    more, so no job key (`if`, `continue-on-error`, `defaults`, `env`) follows the steps list. Indentation is spaces
    only: a line whose first character after its spaces is a tab or other whitespace is a fault, even when YAML reads
    it as blank or as a comment, so the check fails closed. Lines at column 0 and column 2 are left to the top-level
    and one-job checks; a second job's deeper keys are still a tail fault."""
    if "    steps:" not in lines:
        return []
    tail = lines[lines.index("    steps:") + 1:MAX_LINES]
    for line in tail:  # bound: MAX_LINES lines
        indent = len(line) - len(line.lstrip(" "))
        rest = line[indent:]
        if rest and not rest.startswith("#") and (rest[0].isspace() or (indent not in (0, 2) and indent < 6)):
            return [JOB_TAIL_FAULT]
    return []


def workflow_shape_faults(lines: list[str]) -> list[str]:
    """Return faults when the top-level keys, the job header or the job list differ from the exact allow-list.

    Top-level lines (not starting with a space, and not empty, a comment or `---`) must equal TOP_LEVEL_LINES, so a
    line led by a tab or other whitespace counts as one and is a fault, even when YAML reads it as blank or as a
    comment (fails closed). The lines from `jobs:` to the first `    steps:` must equal JOB_HEADER_LINES, so an `if`,
    `continue-on-error`, `defaults`, `env`, `strategy`, a comment or a missing line is a fault. After `jobs:` the
    only two-space key may be `  secrets:`, and no job key may follow the steps list (job_tail_faults). Together with
    the exact step blocks (step_block_faults and scan_block_faults) every step and the whole job shape are exact."""
    faults: list[str] = []
    top = [
        line for line in lines[:MAX_LINES]  # bound: MAX_LINES lines
        if line and not line.startswith(" ") and not line.startswith("#") and line != "---"
    ]
    if top != list(TOP_LEVEL_LINES):
        faults.append(TOP_LEVEL_FAULT)
    if "jobs:" not in lines or "    steps:" not in lines[lines.index("jobs:"):]:
        faults.append(JOB_HEADER_FAULT)
        return faults
    start = lines.index("jobs:")
    end = lines.index("    steps:", start)
    if lines[start:end + 1] != list(JOB_HEADER_LINES):
        faults.append(JOB_HEADER_FAULT)
    jobs = [
        line for line in lines[start + 1:MAX_LINES]  # bound: MAX_LINES lines
        if line.startswith("  ") and not line.startswith("   ") and line.strip() and not line.strip().startswith("#")
    ]
    if jobs != ["  secrets:"]:
        faults.append(ONE_JOB_FAULT)
    return faults + job_tail_faults(lines)


def unsafe_checkout_allowed(text: str, lines: list[str]) -> bool:
    """Return True when `allow-unsafe-pr-checkout` is absent or appears once as `true` in the data checkout `with:`.

    Any second occurrence (in another step, a comment or a `run:` block), any value other than `true`, or an
    occurrence when no unique `path: scan-target` checkout holds `allow-unsafe-pr-checkout: true` returns False."""
    count = text.count(UNSAFE_CHECKOUT_KEY)
    if count == 0:
        return True
    if count != 1:
        return False
    steps = workflow_steps(lines)
    data = only_index(
        [  # bound: MAX_LINES steps
            idx for idx, step in enumerate(steps) if CHECKOUT_USES in step and "path: scan-target" in step
        ]
    )
    return data is not None and with_lines(steps[data]).count(UNSAFE_CHECKOUT_LINE) == 1


def workflow_extra_faults(text: str, lines: list[str]) -> list[str]:
    """Return faults for secrets or token expressions, misplaced allow-unsafe-pr-checkout, permissions or cancel line.

    `allow-unsafe-pr-checkout` is refused whenever it appears more than once or anywhere other than
    `allow-unsafe-pr-checkout: true` inside the `path: scan-target` data checkout's `with:` block."""
    faults: list[str] = []
    spans = SECRETS_SPAN.findall(text)
    if any("secrets." in span or "secrets[" in span or "github.token" in span for span in spans):
        faults.append("secrets.yml: an expression reads secrets or the token")
    if not unsafe_checkout_allowed(text, lines):
        faults.append(UNSAFE_CHECKOUT_FAULT)
    if job_permission_lines(lines) != ["      contents: read"]:
        faults.append("secrets.yml: job permissions must be exactly contents: read")
    if CANCEL_LINE not in lines:
        faults.append(CANCEL_FAULT)
    return faults


def top_level_block(lines: list[str], key: str) -> list[str] | None:
    """Return the lines after the top-level line key up to the next top-level line, trailing empty lines dropped.

    A top-level line is non-empty and starts with neither a space nor `#`, as in workflow_shape_faults, so a tab-led
    line ends the block (fails closed). Returns None when key is absent or appears more than once."""
    if lines.count(key) != 1:
        return None
    block: list[str] = []
    for line in lines[lines.index(key) + 1:MAX_LINES]:  # bound: MAX_LINES lines
        if line and not line.startswith((" ", "#")):
            break
        block.append(line)
    last = max((idx for idx, line in enumerate(block) if line), default=-1)
    return block[:last + 1]


def header_block_faults(lines: list[str]) -> list[str]:
    """Return faults when the 'on' or the concurrency block differs from its exact lines.

    trigger_faults checks only the pull-request triggers (refusing pull_request and requiring pull_request_target), so
    it passes changed push or merge_group triggers or extra events, and group_faults only asks that each key is a name
    inside an expression, so a value such as ${{ github.event_name == 'push' }} that collapses pull_request_target and
    merge_group into one boolean bucket passes it. Both blocks are therefore exact: the 'on' block equals ON_LINES,
    and the concurrency block holds only comment lines (`  #` or `  # ...`) before CONCURRENCY_LINES. A comment inside
    the folded group value is part of the value, so it is a fault. Only empty lines may follow either block."""
    faults: list[str] = []
    on_block = top_level_block(lines, "'on':")
    if on_block is None or ["'on':", *on_block] != list(ON_LINES):
        faults.append(ON_FAULT)
    group = top_level_block(lines, "concurrency:") or []
    first = next(
        (idx for idx, line in enumerate(group) if line != "  #" and not line.startswith("  # ")), len(group)
    )
    if group[first:] != list(CONCURRENCY_LINES):
        faults.append(CONCURRENCY_FAULT)
    return faults


def secrets_workflow_faults(text: str, branches: list[str]) -> list[str]:
    """Return faults when secrets.yml misses triggers, pins, draft guards, release install, data checkout or scope checks.

    Archive checksum verification and single-binary extraction moved to tools/release_install/install.sh and are tested
    in tests/test_release_install.py.
    The first scan step must read the trusted .gitleaks.toml and a second scan step, after the scope step, the scanned
    commit's copy (scan-target/.gitleaks.toml). It also refuses an
    expression in a run block, secrets or the token in an expression, allow-unsafe-pr-checkout outside its single true
    line in the data checkout with: block, job permissions other than contents: read and a cancel-in-progress line other
    than pull_request_target only. Keys
    outside the exact top-level and job-header allow-lists and a second job are faults (workflow_shape_faults); the
    required-line presence checks stay, so a changed runner or permission also gives the header fault. Every step is
    exact: eight steps, steps 0-4 and 7 equal EXPECTED_STEPS and the scan steps scan_step_block, and no job key may
    follow the steps list, so every step and the whole job shape are exact. The 'on' and concurrency blocks are exact
    too (header_block_faults)."""
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        return [f"secrets.yml: {len(lines)} lines exceed bound of {MAX_LINES}"]
    # GROUP_KEYS already names the draft state (DRAFT_KEY); only the event name is extra here.
    faults = trigger_and_group_faults(text, branches, "secrets.yml", GROUP_KEYS + (EVENT_NAME_KEY,))
    pins, pin_count = pin_faults(text, ".github/workflows/secrets.yml")
    faults.extend(pins)
    if pin_count < 1:
        faults.append("secrets.yml: holds no pinned uses: line")
    for required in ("permissions: {}", "    runs-on: ubuntu-26.04", "      contents: read"):
        if required not in lines:
            faults.append(f"secrets.yml: missing `{required.strip()}`")
    steps = workflow_steps(lines)
    faults.extend(step_block_faults(steps))
    faults.extend(draft_step_faults(steps))
    faults.extend(secrets_step_faults(steps))
    faults.extend(run_block_faults(steps))
    faults.extend(workflow_shape_faults(lines))
    faults.extend(workflow_extra_faults(text, lines))
    faults.extend(header_block_faults(lines))
    return faults


def gitleaks_dir_args(
    binary: str, report_path: pathlib.Path, config_path: pathlib.Path, extra: tuple[str, ...] = ()
) -> list[str]:
    """Return the redacted gitleaks dir argument list used by scan_fixture, with extra flags before the source.

    config_path is a temporary file holding the config text of the replay, never the scan-root file."""
    return [
        binary,
        "dir",
        "--config",
        str(config_path),
        "--no-banner",
        "--redact",
        "--report-format",
        "json",
        "--report-path",
        str(report_path),
        "--exit-code",
        "1",
        *extra,
        ".",
    ]


def require_tool(case: unittest.TestCase, name: str, hint: str) -> str:
    """Return the path of name on PATH; fail case when FAE_REQUIRE_GITLEAKS=1, else skip it with hint."""
    binary = shutil.which(name, path=os.environ.get("PATH", ""))
    if binary is not None:
        return binary
    if os.environ.get("FAE_REQUIRE_GITLEAKS") == "1":
        case.fail(f"{hint} (FAE_REQUIRE_GITLEAKS=1)")
    raise unittest.SkipTest(hint)


def replay_gitleaks_text(today: datetime.date) -> str:
    """Return the test-owned gitleaks config of the digest replays: the defaults plus one v0.48 allow-list entry.

    The entry has the enforced shape (condition AND, one targetRules entry generic-api-key, the anchored literal path
    MANIFEST_REL_PATH, the anchored regex of the digest in KNOWN_DIGEST_PARTS) and a category D description entered
    today and expiring today + INTERVALS["D"] days, so it never expires. It does not read the scan root."""
    expires = today + datetime.timedelta(days=INTERVALS["D"])
    item = valid_item(
        description=f"replay of the v0.48 manifest digest | category: D | entered: {today} | expires: {expires}",
        paths=["^" + re.escape(MANIFEST_REL_PATH) + DOLLAR],
        regexes=[f"^{''.join(KNOWN_DIGEST_PARTS)}{DOLLAR}"],
    )
    return render_gitleaks_toml(valid_config([item]))


REPLAY_GITLEAKS_TEXT = replay_gitleaks_text(datetime.date.today())


class GitleaksReplayTests(unittest.TestCase):
    """Replay tests that run gitleaks dir against temporary fixtures.

    The planted-assignment, inline-allow and workflow replays use GITLEAKS_TEXT, the validated live copy. The digest
    replays (scan_digest) use REPLAY_GITLEAKS_TEXT, so they prove how gitleaks applies an entry of the enforced shape
    and do not depend on the entry the scanned commit carries."""

    def resolve_gitleaks(self) -> str:
        """Return the gitleaks binary on PATH, skipping unless FAE_REQUIRE_GITLEAKS=1 demands failure."""
        return require_tool(self, "gitleaks", GITLEAKS_INSTALL_HINT)

    def assert_planted_settings_finding(self, rc: int, findings: list[dict], value: str) -> None:
        """Assert rc 1 and one generic-api-key finding in settings.toml whose JSON does not hold value."""
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], "settings.toml")
        self.assertNotIn(value, json.dumps(findings))

    def scan_fixture(
        self, files: dict[str, str], extra: tuple[str, ...] = (), config_text: str = GITLEAKS_TEXT
    ) -> tuple[int, list[dict]]:
        """Write files into a TemporaryDirectory and run gitleaks dir with cwd set to the fixture root.

        extra holds additional gitleaks flags such as SCAN_ALLOW_FLAG. config_text is written to a temporary file
        outside the fixture and the scan root and passed as the configuration; it defaults to the validated live
        copy."""
        binary = self.resolve_gitleaks()
        if len(files) > MAX_KEYS:
            raise ValueError(f"fixture file count {len(files)} exceeds {MAX_KEYS}")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = pathlib.Path(tmp)
            fixture_dir = tmp_root / "fixture"
            fixture_dir.mkdir()
            for rel_path, content in files.items():
                target = fixture_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            report_path = tmp_root / "r.json"
            config_path = tmp_root / "gitleaks.toml"
            config_path.write_text(config_text, encoding="utf-8")
            proc = subprocess.run(
                gitleaks_dir_args(binary, report_path, config_path, extra),
                cwd=fixture_dir,
                capture_output=True,
                text=True,
                timeout=GITLEAKS_TIMEOUT_S,
                check=False,
            )
            self.assertTrue(report_path.is_file(), f"gitleaks wrote no report (rc={proc.returncode}): {proc.stderr}")
            return proc.returncode, json.loads(report_path.read_text(encoding="utf-8"))

    def test_scan_fixture_args_pass_bare_redact_once(self) -> None:
        """The scan_fixture argument list holds bare --redact once without a percent value."""
        args = gitleaks_dir_args("gitleaks", pathlib.Path("r.json"), pathlib.Path("c.toml"))
        self.assertEqual(args[args.index("--config") + 1], "c.toml")
        self.assertLessEqual(len(args), MAX_KEYS)
        redact_args = [arg for arg in args[:MAX_KEYS] if arg.startswith("-") and "redact" in arg.lower()]
        self.assertEqual(args.count("--redact"), 1, args)
        self.assertEqual(redact_args, ["--redact"], args)

    def scan_recorded(self, run: Callable[[], object]) -> list[tuple[str, str]]:
        """Call run (a callable taking no argument) with gitleaks stubbed; return each config path and its text.

        The stub reads the configuration file named in the arguments, writes an empty report and reports success."""
        seen: list[tuple[str, str]] = []

        def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess:
            """Record the config path and its text, write an empty report, and report success."""
            config = pathlib.Path(args[args.index("--config") + 1])
            seen.append((str(config), config.read_text(encoding="utf-8")))
            pathlib.Path(args[args.index("--report-path") + 1]).write_text("[]", encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")

        with (
            mock.patch.object(self, "resolve_gitleaks", return_value="gitleaks"),
            mock.patch.object(subprocess, "run", side_effect=fake_run),
        ):
            run()
        return seen

    def test_scan_fixture_gives_gitleaks_a_temporary_copy_of_the_validated_text(self) -> None:
        """scan_fixture passes gitleaks a config outside the scan root whose bytes equal GITLEAKS_TEXT."""
        seen = self.scan_recorded(lambda: self.scan_fixture({"a.txt": "x\n"}))
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0][0], str(GITLEAKS_PATH))
        self.assertFalse(pathlib.Path(seen[0][0]).is_relative_to(SCAN_ROOT))
        self.assertEqual(seen[0][1], GITLEAKS_TEXT)

    def test_digest_replay_gives_gitleaks_the_replay_config_and_no_scan_root_file(self) -> None:
        """A digest replay hands gitleaks the bytes of REPLAY_GITLEAKS_TEXT in a file outside the scan root.

        The scan-root copy of .gitleaks.toml is not the configuration, so a scanned commit that replaces the v0.48
        entry cannot change the replay; the live shape, scope and expiry checks judge that entry instead."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        seen = self.scan_recorded(lambda: self.scan_digest(MANIFEST_REL_PATH, digest))
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0][0], str(GITLEAKS_PATH))
        self.assertFalse(pathlib.Path(seen[0][0]).is_relative_to(SCAN_ROOT))
        self.assertEqual(seen[0][1], REPLAY_GITLEAKS_TEXT)

    def test_replay_config_passes_the_live_validator_with_the_entered_and_expiry_dates(self) -> None:
        """REPLAY_GITLEAKS_TEXT has zero faults in the validator test_repository_gitleaks_toml_passes_today uses.

        It also holds one entry that is valid today and 119 days on (category D expires after 120 days), and a replay
        config built for a date 121 days ago is expired today, so the dates follow the day the module is imported."""
        today = datetime.date.today()
        config = tomllib.loads(REPLAY_GITLEAKS_TEXT)
        self.assertEqual(len(config["allowlists"]), 1)
        self.assertEqual(allowlist_faults(config, today), [])
        self.assertEqual(allowlist_faults(config, today + datetime.timedelta(days=INTERVALS["D"] - 1)), [])
        stale = tomllib.loads(replay_gitleaks_text(today - datetime.timedelta(days=INTERVALS["D"] + 1)))
        self.assertEqual(len(allowlist_faults(stale, today)), 1)

    def scan_digest(self, rel_path: str, digest: str) -> tuple[int, list[dict]]:
        """Run scan_fixture on the manifest-shaped file for digest at rel_path with the test-owned replay config."""
        return self.scan_fixture({rel_path: manifest_fixture_text(digest)}, config_text=REPLAY_GITLEAKS_TEXT)

    def test_known_digest_at_allowlisted_path_is_allowed(self) -> None:
        """The known v0.48 manifest sha256 at research/v0.48/manifest.json exits 0 with an empty report."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        rc, findings = self.scan_digest(MANIFEST_REL_PATH, digest)
        self.assertEqual(rc, 0, findings)
        self.assertEqual(findings, [])

    def test_different_digest_at_allowlisted_path_is_reported(self) -> None:
        """A different 64-hex value at research/v0.48/manifest.json with the same key shape is reported."""
        digest = "".join(OTHER_DIGEST_PARTS)
        rc, findings = self.scan_digest(MANIFEST_REL_PATH, digest)
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], MANIFEST_REL_PATH)

    def test_known_digest_at_other_path_is_reported(self) -> None:
        """The known sha256 value at research/v0.48/other.json is reported as generic-api-key."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        rc, findings = self.scan_digest(OTHER_REL_PATH, digest)
        self.assertEqual(rc, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0]["RuleID"], "generic-api-key")
        self.assertEqual(findings[0]["File"], OTHER_REL_PATH)

    def test_planted_generic_api_key_assignment_is_reported(self) -> None:
        """An assignment assembled at run time is reported as generic-api-key with Secret redacted."""
        lhs = "_".join(("api", "key"))
        value = "".join(PLANTED_VALUE_CHUNKS)
        rc, findings = self.scan_fixture({"settings.toml": f'{lhs} = "{value}"\n'})
        self.assert_planted_settings_finding(rc, findings, value)
        self.assertEqual(findings[0]["Secret"], "REDACTED")

    def test_inline_allow_comment_is_honoured_only_without_the_flag(self) -> None:
        """A planted assignment with a trailing allow comment is silent by default and reported with SCAN_ALLOW_FLAG."""
        marker = ":".join(("gitleaks", "allow"))
        lhs = "_".join(("api", "key"))
        value = "".join(PLANTED_VALUE_CHUNKS)
        files = {"settings.toml": f'{lhs} = "{value}"  # {marker}\n'}
        rc_default, findings_default = self.scan_fixture(files)
        self.assertEqual((rc_default, findings_default), (0, []))
        rc, findings = self.scan_fixture(files, (SCAN_ALLOW_FLAG,))
        self.assert_planted_settings_finding(rc, findings, value)

    def test_secrets_workflow_file_has_no_gitleaks_findings(self) -> None:
        """The repository .github/workflows/secrets.yml produces zero gitleaks findings."""
        workflow_text = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        rc, findings = self.scan_fixture({".github/workflows/secrets.yml": workflow_text})
        self.assertEqual(rc, 0, findings)
        self.assertEqual(findings, [])

    def test_missing_gitleaks_skips_without_require_env(self) -> None:
        """With PATH patched to an empty directory and FAE_REQUIRE_GITLEAKS unset, replay skips with hint."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        with tempfile.TemporaryDirectory() as empty_dir, mock.patch.dict(os.environ, {"PATH": empty_dir}):
            os.environ.pop("FAE_REQUIRE_GITLEAKS", None)
            try:
                self.scan_digest(MANIFEST_REL_PATH, digest)
            except unittest.SkipTest as skipped:
                self.assertIn("gitleaks not on PATH;", str(skipped))
            else:
                self.fail("expected SkipTest when gitleaks is absent and FAE_REQUIRE_GITLEAKS is unset")

    def test_missing_gitleaks_fails_when_require_env_is_set(self) -> None:
        """With PATH patched to an empty directory and FAE_REQUIRE_GITLEAKS=1, replay fails instead of skipping."""
        digest = "".join(KNOWN_DIGEST_PARTS)
        env_patch = {"PATH": "", "FAE_REQUIRE_GITLEAKS": "1"}
        with tempfile.TemporaryDirectory() as empty_dir:
            env_patch["PATH"] = empty_dir
            with mock.patch.dict(os.environ, env_patch):
                try:
                    self.scan_digest(MANIFEST_REL_PATH, digest)
                except unittest.SkipTest as skipped:
                    self.fail(f"FAE_REQUIRE_GITLEAKS=1 skipped instead of failing: {skipped}")
                except AssertionError as error:
                    self.assertIn("gitleaks not on PATH;", str(error))
                else:
                    self.fail("expected failure when gitleaks is absent and FAE_REQUIRE_GITLEAKS=1")


RUN_INDENT = "          "
SCAN_ERROR_TITLE = "::error title=gitleaks logged an error::"


JOB_TAIL_CMDS = (SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD, ERROR_CHECK_CMD)


def scan_run_script(command: str) -> str:
    """Return the script GitHub runs for a step: the run text with its ten-space block indentation removed."""
    lines = (RUN_INDENT + command).splitlines()
    return "".join(line.removeprefix(RUN_INDENT) + "\n" for line in lines[:MAX_LINES])  # bound: MAX_LINES lines


class ScanRunReplayTests(unittest.TestCase):
    """Replay tests that run the scan steps' and the error check's run text with bash -eo pipefail (what shell: bash
    runs).

    Each gitleaks case builds scan-target/ as a scratch git repository in a temporary workspace whose .gitleaks.toml
    files are copies of the validated GITLEAKS_TEXT, so the run text reads no file of the scan root. The error check
    case writes its two logs itself and needs no gitleaks."""

    def scan_env(self, root: pathlib.Path) -> dict[str, str]:
        """Return a minimal environment: PATH, HOME, a temporary RUNNER_TEMP, and no global or system git config.

        HOME stays, because a version-manager shim for gitleaks on PATH reads its configuration from there; git reads
        neither the user's nor the system's configuration."""
        (root / "runner").mkdir()
        return {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", str(root)),
            "RUNNER_TEMP": str(root / "runner"),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "LC_ALL": "C",
        }

    def run_git(self, root: pathlib.Path, env: dict[str, str], commands: list[list[str]]) -> bytes:
        """Run up to MAX_KEYS git commands in scan-target/ with a throwaway identity and signing off.

        Use env and GIT_TIMEOUT_S for each command. A nonzero exit raises CalledProcessError. Return the last
        command's stdout, or empty bytes if no commands run.
        """
        git = require_tool(self, "git", "git not on PATH")
        base = [git, "-C", str(root / "scan-target"), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                "-c", "commit.gpgsign=false"]
        output = b""
        for args in commands[:MAX_KEYS]:  # bound: MAX_KEYS commands
            result = subprocess.run([*base, *args], env=env, check=True, capture_output=True, timeout=GIT_TIMEOUT_S)
            output = result.stdout
        return output

    def test_run_git_with_no_commands_returns_empty_bytes(self) -> None:
        with mock.patch.object(shutil, "which", return_value="/stub/git"), mock.patch.object(subprocess, "run") as run:
            output = self.run_git(pathlib.Path.cwd(), {}, [])
        self.assertEqual(output, b"")
        run.assert_not_called()

    def test_run_git_caps_the_number_of_commands(self) -> None:
        """Of MAX_KEYS + 1 numbered commands, run_git runs the first MAX_KEYS in order."""
        commands = [["version", str(number)] for number in range(MAX_KEYS + 1)]
        with mock.patch.object(shutil, "which", return_value="/stub/git"), mock.patch.object(subprocess, "run") as run:
            self.run_git(pathlib.Path.cwd(), {}, commands)
        ran = [call.args[0][-1] for call in run.call_args_list]
        self.assertEqual(ran, [str(number) for number in range(MAX_KEYS)])

    def build_repo(self, root: pathlib.Path, env: dict[str, str], plant: bool, head_branch: bool) -> None:
        """Create scan-target/ under root: two commits on main, the tip holding a file named HEAD, and a side commit.

        The side commit sits on refs/heads/side only, made from the first commit and holding a clean file, so HEAD
        reads the two commits of main and --all reads three. With plant it also removes the planted file, so the
        side commit adds no second finding.

        With plant the first commit holds a planted assignment in settings.toml that the tip removes, so only a scan
        of the history finds it. With head_branch a branch named HEAD points at the tip, so git warns that the revision
        HEAD is ambiguous on stderr, which gitleaks 8.30.1 logs as an ERR line before it exits 0."""
        repo = root / "scan-target"
        repo.mkdir()
        (root / GITLEAKS_NAME).write_text(GITLEAKS_TEXT, encoding="utf-8")
        (repo / GITLEAKS_NAME).write_text(GITLEAKS_TEXT, encoding="utf-8")
        if plant:
            lhs = "_".join(("api", "key"))
            (repo / "settings.toml").write_text(f'{lhs} = "{"".join(PLANTED_VALUE_CHUNKS)}"\n', encoding="utf-8")
        self.run_git(root, env, [["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "one"]])
        if plant:
            (repo / "settings.toml").unlink()
        (repo / "HEAD").write_text("not a revision\n", encoding="utf-8")
        tail = [["add", "-A"], ["commit", "-q", "-m", "two"]]
        self.run_git(root, env, tail + ([["update-ref", "refs/heads/HEAD", "main"]] if head_branch else []))
        self.run_git(root, env, [["switch", "-q", "-c", "side", "main~1"]])
        if plant:
            (repo / "settings.toml").unlink()
        (repo / "side.txt").write_text("clean\n", encoding="utf-8")
        self.run_git(root, env, [["add", "-A"], ["commit", "-q", "-m", "side"], ["switch", "-q", "main"]])

    def plant_channel(self, root: pathlib.Path, env: dict[str, str], channel: str) -> None:
        """Add commits on main of scan-target/ whose planted assignment only the history channel `channel` holds.

        root_no_diff: a root .gitattributes marks *.toml -diff. nested_binary: sub/.gitattributes marks *.toml binary.
        type_change: settings.toml is a symlink, then a regular file holding the value. merge_only: the value enters
        in the resolution of a merge whose parents both lack it. encoding: git reads even-length ASCII bytes as
        UTF-16LE and stores a converted blob without the value. The type_change case skips if symlinks are
        unavailable."""
        repo = root / "scan-target"
        line = f'{"_".join(("api", "key"))} = "{"".join(PLANTED_VALUE_CHUNKS)}"\n'
        commit = [["add", "-A"], ["commit", "-q", "-m", channel]]
        if channel == "root_no_diff":
            (repo / ".gitattributes").write_text("*.toml -diff\n", encoding="utf-8")
            (repo / "settings.toml").write_text(line, encoding="utf-8")
        elif channel == "nested_binary":
            (repo / "sub").mkdir()
            (repo / "sub" / ".gitattributes").write_text("*.toml binary\n", encoding="utf-8")
            (repo / "sub" / "settings.toml").write_text(line, encoding="utf-8")
        elif channel == "type_change":
            try:
                (repo / "settings.toml").symlink_to("missing.txt")
            except OSError as error:
                self.skipTest(f"no symlinks on this file system: {error}")
            self.run_git(root, env, commit)
            (repo / "settings.toml").unlink()
            (repo / "settings.toml").write_text(line, encoding="utf-8")
        elif channel == "merge_only":
            self.run_git(root, env, [["switch", "-q", "-c", "feature"]])
            (repo / "feature.txt").write_text("feature\n", encoding="utf-8")
            self.run_git(root, env, [*commit, ["switch", "-q", "main"]])
            (repo / "main.txt").write_text("main\n", encoding="utf-8")
            self.run_git(root, env, [*commit, ["merge", "-q", "--no-ff", "--no-commit", "feature"]])
            (repo / "settings.toml").write_text(line, encoding="utf-8")
        elif channel == "encoding":
            (repo / ".gitattributes").write_text("*.toml working-tree-encoding=UTF-16LE\n", encoding="utf-8")
            raw = line.encode("ascii")
            (repo / "settings.toml").write_bytes(raw + b"\n" * (len(raw) % 2))
        else:
            raise ValueError(f"unknown history channel {channel!r}")
        self.run_git(root, env, commit)

    def run_steps(
        self, commands: tuple[str, ...], refs: str, plant: bool = False, head_branch: bool = False,
        channel: str | None = None,
    ) -> tuple[int, str]:
        """Build the scratch workspace, optionally plant a history channel, and return the steps' status and output."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            env = self.scan_env(root)
            self.build_repo(root, env, plant, head_branch)
            if channel is not None:
                self.plant_channel(root, env, channel)
            return self.run_workspace_steps(root, env, commands, refs)

    def run_workspace_steps(
        self, root: pathlib.Path, env: dict[str, str], commands: tuple[str, ...], refs: str,
    ) -> tuple[int, str]:
        """Run each step in its own bash -eo pipefail process with SCAN_REFS=refs, in an existing scratch workspace.

        Return the first nonzero status, or 0 if all steps pass, and the joined output from the steps that ran."""
        bash = require_tool(self, "bash", "bash not on PATH")
        require_tool(self, "gitleaks", GITLEAKS_INSTALL_HINT)
        output = ""
        script = root / "runner" / "step.sh"
        for command in commands[:MAX_KEYS]:  # bound: MAX_KEYS steps
            script.write_text(scan_run_script(command), encoding="utf-8")
            result = subprocess.run(
                [bash, "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=root,
                env={**env, "SCAN_REFS": refs}, capture_output=True, text=True, timeout=GITLEAKS_TIMEOUT_S,
                check=False,
            )
            output += result.stdout + result.stderr
            if result.returncode != 0:
                return result.returncode, output
        return 0, output

    def test_scan_runs_read_the_history_past_a_file_named_head(self) -> None:
        """Both scans read the history of a clean repository whose tip holds a file named HEAD, on HEAD and --all.

        HEAD reads the two commits of main and --all reads three (a side ref holds the third), so a scan that treated
        --all as HEAD, or the reverse, changes the count. The job tail (both scans, then the error check) passes.
        Without the closing -- in --log-opts git reads HEAD as both a revision and a path, gitleaks logs an ERR line
        and exits 0 after reading no commit, and the error check turns the clean run red."""
        for refs, commits in (("HEAD", 2), ("--all", 3)):  # bound: two scan scopes
            with self.subTest(refs=refs):
                rc, output = self.run_steps(JOB_TAIL_CMDS, refs)
                self.assertEqual(rc, 0, output)
                self.assertEqual(output.count(f"{commits} commits scanned"), 2, output)
                self.assertNotIn(SCAN_ERROR_TITLE, output)

    def test_scan_runs_fail_when_gitleaks_logs_an_error(self) -> None:
        """A branch named HEAD makes git warn and gitleaks log ERR and exit 0 in both scans; the error check exits 1.

        Dropping --no-color (the level is then wrapped in colour codes), 2>&1 (the log then misses stderr) or the error
        check lets this run pass."""
        rc, output = self.run_steps(JOB_TAIL_CMDS, "HEAD", head_branch=True)
        self.assertEqual(rc, 1, output)
        self.assertIn(" ERR ", output)
        self.assertEqual(output.count(SCAN_ERROR_TITLE), 1, output)

    def test_scan_runs_find_a_value_only_older_history_holds(self) -> None:
        """A planted assignment removed by the tip fails each scan alone on HEAD and --all, with the value redacted."""
        value = "".join(PLANTED_VALUE_CHUNKS)
        for refs in ("HEAD", "--all"):  # bound: two scan scopes
            for command in (SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD):  # bound: two scan steps
                with self.subTest(refs=refs, head_config="scan-target/" in command):
                    rc, output = self.run_steps((command,), refs, plant=True)
                    self.assertEqual(rc, 1, output)
                    self.assertIn("leaks found: 1", output)
                    self.assertNotIn(value, output)

    def assert_channel_found(self, channel: str) -> None:
        """Both scans fail on HEAD and --all with the value redacted when only `channel` holds it; OLD_LOG_OPTS pass.

        The OLD_LOG_OPTS run is the same step text with main's options before issue 114, so each case is a channel
        that the old scan missed. That control must read history: it exits 0 with one commit count above 0 and at
        most the new run's count, one "no leaks found" and no ERR log line."""
        value = "".join(PLANTED_VALUE_CHUNKS)
        for refs in ("HEAD", "--all"):  # bound: two scan scopes
            for command in (SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD):  # bound: two scan steps
                with self.subTest(channel=channel, refs=refs, head_config="scan-target/" in command):
                    rc, output = self.run_steps((command,), refs, channel=channel)
                    self.assertEqual(rc, 1, output)
                    self.assertIn("leaks found:", output)
                    self.assertNotIn(value, output)
                    old = command.replace(LOG_OPTS, OLD_LOG_OPTS)
                    self.assertNotEqual(old, command)
                    rc_old, output_old = self.run_steps((old,), refs, channel=channel)
                    self.assertEqual(rc_old, 0, output_old)
                    scanned = COMMITS_SCANNED.findall(output)
                    scanned_old = COMMITS_SCANNED.findall(output_old)
                    self.assertEqual(len(scanned), 1, output)
                    self.assertEqual(len(scanned_old), 1, output_old)
                    self.assertTrue(0 < int(scanned_old[0]) <= int(scanned[0]), output_old)
                    self.assertEqual(output_old.count("no leaks found"), 1, output_old)
                    self.assertNotIn(" ERR ", output_old)

    def test_scope_refuses_an_encoding_that_both_scans_miss(self) -> None:
        """Verify the planted assignment in the ASCII worktree text and its value's absence from the stored blob.

        Assert the sole history fault and the full scope error name the adding commit without exposing the value.
        Both scans report no leaks and no error log lines, with three commits on HEAD and four on --all.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            env = self.scan_env(root)
            self.build_repo(root, env, plant=False, head_branch=False)
            repo = root / "scan-target"
            (repo / STANDARDS_NAME).write_text(STANDARDS_TEXT, encoding="utf-8")
            self.plant_channel(root, env, "encoding")
            value = "".join(PLANTED_VALUE_CHUNKS)
            line = f'{"_".join(("api", "key"))} = "{value}"\n'
            self.assertIn(line, (repo / "settings.toml").read_bytes().decode("ascii"))
            blob = self.run_git(root, env, [["cat-file", "-p", "HEAD:settings.toml"]])
            self.assertNotIn(value.encode("ascii"), blob)
            commit = self.run_git(root, env, [["rev-parse", "HEAD"]]).decode("ascii").strip()
            fault = f"{commit}: adds working-tree-encoding in a .gitattributes file"
            self.assertEqual(encoding_attribute_faults(repo), [fault])
            with self.assertRaises(ValueError) as caught:
                check_scan_inputs(repo)
            self.assertEqual(str(caught.exception), f"{ENCODING_FAULT}: {fault}")
            self.assertNotIn(value, str(caught.exception))
            for refs, commits in (("HEAD", 3), ("--all", 4)):  # bound: two scan scopes
                with self.subTest(refs=refs):
                    rc, output = self.run_workspace_steps(root, env, (SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD), refs)
                    self.assertEqual(rc, 0, output)
                    self.assertEqual(output.count(f"{commits} commits scanned"), 2, output)
                    self.assertEqual(output.count("no leaks found"), 2, output)
                    self.assertNotIn(" ERR ", output)

    def test_scan_runs_find_a_value_behind_a_root_no_diff_attribute(self) -> None:
        """--text makes git print the diff of a file that a root .gitattributes marks -diff."""
        self.assert_channel_found("root_no_diff")

    def test_scan_runs_find_a_value_behind_a_nested_binary_attribute(self) -> None:
        """--text makes git print the diff of a file that a nested .gitattributes marks binary."""
        self.assert_channel_found("nested_binary")

    def test_scan_runs_find_a_value_in_a_symlink_to_file_type_change(self) -> None:
        """--diff-filter=uxdb keeps the type change (T) that turns a symlink into a file holding the value."""
        self.assert_channel_found("type_change")

    def test_scan_runs_find_a_value_only_a_merge_resolution_adds(self) -> None:
        """-m makes git print a merge commit's diff against each parent, so a value the resolution adds is read."""
        self.assert_channel_found("merge_only")

    def test_error_check_reads_both_logs_and_fails_closed(self) -> None:
        """The error check exits 1 when either log holds an ERR line or is missing, and 0 when both are clean.

        Each case writes the logs under RUNNER_TEMP (or leaves one out) and runs only the error check's run text. A
        check that reads one log, or passes on grep status 2, fails a case."""
        bash = require_tool(self, "bash", "bash not on PATH")
        clean, error = "1:07AM INF 2 commits scanned.\n", "1:07AM ERR [git] fatal: bad revision 'HEAD'\n"
        cases = (
            ("both_clean", clean, clean, 0),
            ("trusted_error", error, clean, 1),
            ("scanned_error", clean, error, 1),
            ("trusted_missing", None, clean, 1),
            ("scanned_missing", clean, None, 1),
        )
        for label, trusted, scanned, want in cases:  # bound: five cases
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                logs = {"gitleaks-trusted.log": trusted, "gitleaks-scanned.log": scanned}
                for name, text in logs.items():  # bound: two logs
                    if text is not None:
                        (root / name).write_text(text, encoding="utf-8")
                script = root / "check.sh"
                script.write_text(scan_run_script(ERROR_CHECK_CMD), encoding="utf-8")
                result = subprocess.run(
                    [bash, "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=root,
                    env={"PATH": os.environ.get("PATH", ""), "RUNNER_TEMP": str(root), "LC_ALL": "C"},
                    capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False,
                )
                self.assertEqual(result.returncode, want, result.stdout + result.stderr)
                self.assertEqual(SCAN_ERROR_TITLE in result.stdout, want == 1, result.stdout)


class ScanRootTests(unittest.TestCase):
    """scan_root names the directory read as data: the repository root, or a checked FAE_SECRET_SCAN_ROOT."""

    def test_absent_value_gives_repository_root(self) -> None:
        """Without FAE_SECRET_SCAN_ROOT the scan root is the repository root, whatever else the mapping holds."""
        self.assertEqual(scan_root({}), ROOT)
        self.assertEqual(scan_root({"PATH": "/usr/bin"}), ROOT)

    def test_real_directory_is_the_scan_root(self) -> None:
        """An absolute path of a real directory is returned as a path, with or without a trailing slash."""
        with tempfile.TemporaryDirectory() as tmp:
            real = str(pathlib.Path(tmp).resolve())
            self.assertEqual(scan_root({SCAN_ROOT_ENV: real}), pathlib.Path(real))
            self.assertEqual(scan_root({SCAN_ROOT_ENV: real + os.sep}), pathlib.Path(real))
            self.assertNotEqual(scan_root({SCAN_ROOT_ENV: real}), ROOT)

    def test_refused_values_raise_the_scan_root_error(self) -> None:
        """A relative path, an empty value, a missing path, a file, a NUL byte and links to directories are refused."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp).resolve()
            (base / "dir").mkdir()
            (base / "file.txt").write_text("x", encoding="utf-8")
            (base / "link").symlink_to(base / "dir", target_is_directory=True)
            refused = (
                "relative/dir",
                "",
                str(base / "missing"),
                str(base / "file.txt"),
                str(base / "dir") + chr(0),
                str(base / "link"),
                str(base / "link") + os.sep,
            )
            for value in refused:
                with self.subTest(value=value.replace(str(base), "<tmp>")):
                    with self.assertRaises(ValueError) as caught:
                        scan_root({SCAN_ROOT_ENV: value})
                    self.assertEqual(str(caught.exception), SCAN_ROOT_FAULT)

    def test_toml_value_refuses_non_ascii_text_with_one_fixed_sentence(self) -> None:
        """An astral string, a BMP non-ASCII string and a list holding one non-ASCII element raise TOML_ASCII_FAULT."""
        for value in ("\U0001F600", "\u00e9", ["ok", "\u00e9"]):
            with self.subTest(value=ascii(value)):
                with self.assertRaises(ValueError) as caught:
                    toml_value(value)
                self.assertEqual(str(caught.exception), TOML_ASCII_FAULT)

    def test_toml_title_with_every_ascii_escape_class_reads_back_equal(self) -> None:
        """Boundary: a title with quote, backslash, tab, U+001F and U+007F survives render and tomllib.loads."""
        title = 'a"b\\c\td\x1fe\x7ff'
        text = render_gitleaks_toml(valid_config(title=title))
        self.assertEqual(tomllib.loads(text)["title"], title)

    def test_override_end_to_end_reads_the_scan_root_copies(self) -> None:
        """Synthetic inputs in a temp scan root pass the checks on TODAY_SAMPLE, and planted faults are seen."""
        expired = "manifest sha256 digest | category: D | entered: 2025-09-03 | expires: 2026-01-01"
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp).resolve()
            (base / GITLEAKS_NAME).write_text(render_gitleaks_toml(valid_config()), encoding="utf-8")
            (base / STANDARDS_NAME).write_text(SYNTHETIC_STANDARDS, encoding="utf-8")
            root = scan_root({SCAN_ROOT_ENV: str(base)})
            config = tomllib.loads(read_scan_file(root / GITLEAKS_NAME, MAX_SCAN_FILE_BYTES))
            standards = read_scan_file(root / STANDARDS_NAME, MAX_SCAN_FILE_BYTES)
            self.assertEqual(config, valid_config())
            self.assertEqual(allowlist_faults(config, TODAY_SAMPLE), [])
            self.assertEqual(standards_faults(standards), [])
            (base / STANDARDS_NAME).write_text(standards + "# HISS-12\n", encoding="utf-8")
            planted = read_scan_file(root / STANDARDS_NAME, MAX_SCAN_FILE_BYTES)
            self.assertEqual(standards_faults(planted), [STANDARDS_HISS12_FAULT])
            stale = render_gitleaks_toml(valid_config([valid_item(description=expired)]))
            (base / GITLEAKS_NAME).write_text(stale, encoding="utf-8")
            stale_config = tomllib.loads(read_scan_file(root / GITLEAKS_NAME, MAX_SCAN_FILE_BYTES))
            stale_faults = allowlist_faults(stale_config, TODAY_SAMPLE)
            self.assertEqual(len(stale_faults), 1, stale_faults)
            self.assertIn("allowlists[0].description", stale_faults[0])


class ReadScanFileTests(unittest.TestCase):
    """read_scan_file reads a bounded strict UTF-8 regular file and refuses every other shape."""

    NAME = GITLEAKS_NAME

    def refused(self, path: pathlib.Path, limit: int, message: str) -> ValueError:
        """Assert reading path raises ValueError with exactly message and return the error."""
        with self.assertRaises(ValueError) as caught:
            read_scan_file(path, limit)
        self.assertEqual(str(caught.exception), message)
        return caught.exception

    def test_regular_file_is_read(self) -> None:
        """A regular file reads back as text, multibyte text included, and the limit constant is one million."""
        self.assertEqual(MAX_SCAN_FILE_BYTES, 1_000_000)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / self.NAME
            path.write_text("title = 'caf\u00e9'\n", encoding="utf-8")
            self.assertEqual(read_scan_file(path, MAX_SCAN_FILE_BYTES), "title = 'caf\u00e9'\n")

    def test_size_boundary(self) -> None:
        """Exactly limit bytes pass, limit + 1 bytes are refused, and an empty file passes with limit 0."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / self.NAME
            path.write_bytes(b"a" * 8)
            self.assertEqual(read_scan_file(path, 8), "a" * 8)
            self.refused(path, 7, f"{self.NAME} in the scan root exceeds 7 bytes")
            path.write_bytes(b"")
            self.assertEqual(read_scan_file(path, 0), "")
            path.write_bytes(b"a")
            self.refused(path, 0, f"{self.NAME} in the scan root exceeds 0 bytes")

    def test_invalid_utf8_is_refused(self) -> None:
        """Bytes that are not UTF-8 raise the UTF-8 error."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / self.NAME
            path.write_bytes(b"ok\xff\xfe")
            self.refused(path, 100, f"{self.NAME} in the scan root is not valid UTF-8")

    def test_symlink_to_regular_file_is_refused(self) -> None:
        """A symbolic link to a regular file is refused, and the open error is its cause."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / "real.txt").write_text("a", encoding="utf-8")
            (base / self.NAME).symlink_to(base / "real.txt")
            error = self.refused(base / self.NAME, 100, f"{self.NAME} in the scan root must be a regular file")
            self.assertIsInstance(error.__cause__, OSError)
            self.assertEqual(error.__cause__.errno, errno.ELOOP)

    def test_directory_and_missing_path_are_refused(self) -> None:
        """A directory and a missing path both give the regular-file error."""
        regular = f"{self.NAME} in the scan root must be a regular file"
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / self.NAME).mkdir()
            self.refused(base / self.NAME, 100, regular)
            error = self.refused(base / "missing" / self.NAME, 100, regular)
            self.assertIsInstance(error.__cause__, FileNotFoundError)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is absent on this platform")
    def test_fifo_without_writer_is_refused_without_blocking(self) -> None:
        """A FIFO with no writer gives the regular-file error at once instead of blocking the open."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / self.NAME
            os.mkfifo(path)
            self.refused(path, 100, f"{self.NAME} in the scan root must be a regular file")


def run_scratch_git(repo: pathlib.Path, commands: list[list[str]]) -> bytes:
    """Run each git command in repo with a throwaway identity, commit signing off and no GIT_*, user or system config.

    At most MAX_KEYS commands run, each within GIT_TIMEOUT_S; a failing command raises CalledProcessError. Return
    the last command's stdout, or empty bytes if no commands run."""
    git = shutil.which("git")
    if git is None:
        raise AssertionError("git not on PATH; the scan-root history check needs it")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    base = [git, "-C", str(repo), *identity]
    output = b""
    for args in commands[:MAX_KEYS]:  # bound: MAX_KEYS commands
        output = subprocess.run([*base, *args], env=env, check=True, capture_output=True, timeout=GIT_TIMEOUT_S).stdout
    return output


class EncodingAttributeTests(unittest.TestCase):
    """check_scan_inputs refuses a scan root whose history sets working-tree-encoding in any .gitattributes."""

    def assert_attribute_fault(self, root: pathlib.Path, ref: str) -> None:
        """Assert the exact scope fault naming the commit resolved from ref in the scratch repository."""
        commit = run_scratch_git(root, [["rev-parse", ref]]).decode("ascii").strip()
        with self.assertRaises(ValueError) as caught:
            check_scan_inputs(root)
        self.assertEqual(
            str(caught.exception), f"{ENCODING_FAULT}: {commit}: adds working-tree-encoding in a .gitattributes file",
        )

    def assert_stub_output(
        self, code: str, expected: str, *, cleanup_times_out: bool = False, scan_history: bool = False,
    ) -> None:
        """Check the stub's fault and reap state, optionally forcing cleanup wait expiry or using the history check.

        Assert that the stub invocation and fixture cleanup emit no ResourceWarning.
        """
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            self.run_encoding_stub(
                pathlib.Path(tmp), code, expected, cleanup_times_out=cleanup_times_out, scan_history=scan_history,
            )
        # bound: warnings recorded during one stub invocation
        self.assertFalse(any(issubclass(warning.category, ResourceWarning) for warning in caught), caught)

    def run_encoding_stub(
        self, root: pathlib.Path, code: str, expected: str, *, cleanup_times_out: bool, scan_history: bool,
    ) -> None:
        """Check the stub's fault at the history cap or the reader's eight-byte limit, with a one-second timeout.

        Check the child's reap state before fixture cleanup. If cleanup_times_out is set, force the wait after kill
        to expire and check that the child is still unreaped before the fixture reaps it.
        """
        stub = root / "git"
        stub.write_text(f"#!/usr/bin/env python3\n{code}\n", encoding="utf-8")
        stub.chmod(0o700)
        path = os.pathsep.join((str(root), os.environ.get("PATH", os.defpath)))
        which = shutil.which
        popen = subprocess.Popen
        children: list[subprocess.Popen[bytes]] = []
        expired_wait = mock.Mock(side_effect=subprocess.TimeoutExpired("git stub", 1))

        with ExitStack() as stack:
            def start(*args, **kwargs) -> subprocess.Popen[bytes]:
                """Start the real child, record it and register its reaping at fixture exit."""
                child = popen(*args, **kwargs)
                children.append(child)

                def reap() -> None:
                    """Kill and wait for the child if the code under test left it running."""
                    if child.returncode is None:
                        child.kill()
                        child.wait(timeout=1)

                stack.callback(reap)
                if cleanup_times_out:
                    kill = child.kill

                    def kill_and_expire_wait() -> None:
                        """Kill the child, then make its next wait raise TimeoutExpired."""
                        kill()
                        stack.enter_context(mock.patch.object(child, "wait", expired_wait))

                    stack.enter_context(mock.patch.object(child, "kill", kill_and_expire_wait))
                return child

            stack.enter_context(mock.patch.object(shutil, "which", side_effect=lambda name: which(name, path=path)))
            stack.enter_context(mock.patch.object(subprocess, "Popen", side_effect=start))
            stack.enter_context(mock.patch.object(sys.modules[__name__], "GIT_TIMEOUT_S", 1))
            if scan_history:
                self.assertEqual(encoding_attribute_faults(root), [expected])
            else:
                self.assertEqual(encoding_log_output(root, 8), expected)
            (child,) = children
            if cleanup_times_out:
                expired_wait.assert_called_once_with(timeout=1)
                self.assertIsNone(child.returncode)
            else:
                self.assertIsNotNone(child.returncode)

    def make_repo(
        self, base: pathlib.Path, attributes: dict[str, str], remove: bool, *, object_format: str = "sha1",
    ) -> pathlib.Path:
        """Return a git repository under base holding both data files and the given .gitattributes files.

        attributes maps relative .gitattributes paths to their text. With remove a second commit deletes them.
        object_format selects the repository's hash algorithm.
        """
        root = base / "root"
        root.mkdir()
        (root / GITLEAKS_NAME).write_text(GITLEAKS_TEXT, encoding="utf-8")
        (root / STANDARDS_NAME).write_text(STANDARDS_TEXT, encoding="utf-8")
        for name, text in list(attributes.items())[:MAX_KEYS]:  # bound: MAX_KEYS files
            os.makedirs(root / os.path.dirname(name), exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        run_scratch_git(root, [
            ["init", "-q", "-b", "main", f"--object-format={object_format}"],
            ["add", "-A"], ["commit", "-q", "-m", "one"],
        ])
        if remove:
            run_scratch_git(root, [["rm", "-q", *attributes], ["commit", "-q", "-m", "two"]])
        return root

    def test_attribute_set_in_history_is_refused_at_root_and_nested(self) -> None:
        """A root or nested .gitattributes that sets working-tree-encoding, even one a later commit removes, raises
        ENCODING_FAULT naming the commit that added the attribute."""
        line = "*.txt working-tree-encoding=UTF-16LE\n"
        for name in (".gitattributes", "sub/.gitattributes"):  # bound: two depths
            for remove in (False, True):  # bound: kept and removed
                with self.subTest(name=name, remove=remove), tempfile.TemporaryDirectory() as tmp:
                    root = self.make_repo(pathlib.Path(tmp), {name: line}, remove)
                    self.assert_attribute_fault(root, "HEAD~1" if remove else "HEAD")

    def test_attribute_fault_omits_secret_bearing_path(self) -> None:
        """An attribute under a directory containing the planted value yields a fault without the directory or value."""
        value = "".join(PLANTED_VALUE_CHUNKS)
        directory = f"settings-{value}"
        attributes = {f"{directory}/.gitattributes": "*.txt working-tree-encoding=UTF-16LE\n"}
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), attributes, False)
            with self.assertRaises(ValueError) as caught:
                check_scan_inputs(root)
            message = str(caught.exception)
            self.assertTrue(message.startswith(ENCODING_FAULT), message)
            self.assertNotIn(directory, message)
            self.assertNotIn(value, message)

    def test_attribute_line_that_prints_as_a_header_is_refused(self) -> None:
        """An added .gitattributes line "++ working-tree-encoding=UTF-16LE" prints in the diff as "+++ ..." inside a
        hunk; it counts as an added line and raises ENCODING_FAULT naming its commit and the attribute."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {".gitattributes": "++ working-tree-encoding=UTF-16LE\n"}, False)
            self.assert_attribute_fault(root, "HEAD")

    def test_attribute_on_another_ref_is_refused(self) -> None:
        """An attribute absent from the checked-out branch yields a fault naming the commit on the side branch."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {}, False)
            run_scratch_git(root, [["switch", "-q", "-c", "side"]])
            (root / ".gitattributes").write_text("*.txt working-tree-encoding=UTF-16LE\n", encoding="utf-8")
            run_scratch_git(root, [["add", "-A"], ["commit", "-q", "-m", "side"], ["switch", "-q", "main"]])
            self.assertFalse((root / ".gitattributes").exists())
            self.assert_attribute_fault(root, "side")

    def test_merge_resolution_attribute_is_refused(self) -> None:
        """A merge that introduces .gitattributes yields one fault naming the merge in each parent's diff."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {}, False)
            (root / "main.txt").touch()
            run_scratch_git(root, [["add", "-A"], ["commit", "-q", "-m", "main"]])
            (root / "main.txt").unlink()
            (root / "side.txt").touch()
            tree = run_scratch_git(root, [["add", "-A"], ["write-tree"]]).decode("ascii").strip()
            side = run_scratch_git(root, [["commit-tree", tree, "-p", "HEAD~1", "-m", "side"]]).decode("ascii").strip()
            (root / "main.txt").touch()
            (root / ".gitattributes").write_text("*.txt working-tree-encoding=UTF-16LE\n", encoding="utf-8")
            tree = run_scratch_git(root, [["add", "-A"], ["write-tree"]]).decode("ascii").strip()
            merge = run_scratch_git(
                root, [["commit-tree", tree, "-p", "HEAD", "-p", side, "-m", "merge resolution"]],
            ).decode("ascii").strip()
            run_scratch_git(root, [["update-ref", "HEAD", merge]])
            fault = f"{merge}: adds working-tree-encoding in a .gitattributes file"
            self.assertEqual(encoding_attribute_faults(root), [fault, fault])

    def test_sha256_history_attribute_is_refused(self) -> None:
        """The refusal in a SHA-256 repository names the full 64-character commit ID."""
        with tempfile.TemporaryDirectory() as tmp:
            attributes = {".gitattributes": "*.txt working-tree-encoding=UTF-16LE\n"}
            root = self.make_repo(pathlib.Path(tmp), attributes, False, object_format="sha256")
            commit = run_scratch_git(root, [["rev-parse", "HEAD"]]).decode("ascii").strip()
            self.assertRegex(commit, r"^[0-9a-f]{64}\Z")
            self.assert_attribute_fault(root, "HEAD")

    def test_added_line_that_prints_as_a_header_keeps_the_hunk(self) -> None:
        """An added "++ b/elsewhere" inside a hunk leaves a later attribute line detectable and passes on its own."""
        attribute = "++ b/elsewhere\n*.txt working-tree-encoding=UTF-16LE\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {"sub/.gitattributes": attribute}, False)
            self.assert_attribute_fault(root, "HEAD")
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {".gitattributes": "*.txt text\n++ b/elsewhere\n"}, False)
            self.assertEqual(check_scan_inputs(root), (GITLEAKS_TEXT, STANDARDS_TEXT))

    def test_other_attributes_pass(self) -> None:
        """Boundary: a .gitattributes that sets only text and eol passes and returns both data texts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(pathlib.Path(tmp), {".gitattributes": "*.txt text eol=lf\n"}, False)
            self.assertEqual(check_scan_inputs(root), (GITLEAKS_TEXT, STANDARDS_TEXT))

    def test_scan_root_that_is_not_a_repository_is_refused(self) -> None:
        """A scan root git cannot read as a repository fails closed with git's exit code."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / GITLEAKS_NAME).write_text(GITLEAKS_TEXT, encoding="utf-8")
            (root / STANDARDS_NAME).write_text(STANDARDS_TEXT, encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                check_scan_inputs(root)
            self.assertEqual(str(caught.exception), f"{ENCODING_FAULT}: git log of .gitattributes history exited 128")

    def test_attribute_history_hunk_and_commit_marker(self) -> None:
        """A working-tree-encoding addition in a hunk without a commit marker yields one missing-marker fault.

        A preceding marker gives one fault naming the commit. The same line before the first hunk gives no fault.
        """
        commit = "a" * 40
        marker = f"commit {commit}\n".encode("ascii")
        line = b"+*.txt working-tree-encoding=UTF-16LE\n"
        hunk = b"@@ -0,0 +1 @@\n" + line
        cases = (
            ("missing commit marker", hunk, ["git log of .gitattributes history is missing a commit marker"]),
            ("after commit marker", marker + hunk, [f"{commit}: adds working-tree-encoding in a .gitattributes file"]),
            ("before first hunk", marker + line, []),
        )
        for case, output, expected in cases:  # bound: three cases
            with self.subTest(case=case), mock.patch.object(
                sys.modules[__name__], "encoding_log_output", return_value=output,
            ):
                self.assertEqual(encoding_attribute_faults(pathlib.Path.cwd()), expected)

    def assert_patch_faults(self, output: bytes, expected: list[str]) -> None:
        """Check the exact faults from parsing a stubbed git log patch."""
        with mock.patch.object(sys.modules[__name__], "encoding_log_output", return_value=output):
            self.assertEqual(encoding_attribute_faults(pathlib.Path.cwd()), expected)

    def test_added_attribute_comment_is_refused(self) -> None:
        """An added comment naming the attribute yields a fault for its commit."""
        commit = "a" * 40
        patch = f"commit {commit}\n@@ -0,0 +1 @@\n+# working-tree-encoding=UTF-16LE\n"
        fault = f"{commit}: adds working-tree-encoding in a .gitattributes file"
        self.assert_patch_faults(patch.encode("ascii"), [fault])

    def test_attribute_in_file_header_is_ignored(self) -> None:
        """A new file header ends the previous hunk before a path naming the attribute appears."""
        patch = (
            f"commit {'a' * 40}\n@@ -0,0 +1 @@\n+*.txt text\n"
            "diff --git a/working-tree-encoding/.gitattributes b/working-tree-encoding/.gitattributes\n"
            "+++ b/working-tree-encoding/.gitattributes\n"
        )
        self.assert_patch_faults(patch.encode("ascii"), [])

    def test_attribute_before_new_commit_hunk_is_ignored(self) -> None:
        """A new commit marker ends the previous hunk before a plus-prefixed attribute line appears."""
        patch = (
            f"commit {'a' * 40}\n@@ -0,0 +1 @@\n+*.txt text\n"
            f"commit {'b' * 40}\n+*.txt working-tree-encoding=UTF-16LE\n"
        )
        self.assert_patch_faults(patch.encode("ascii"), [])

    def test_attribute_after_non_lf_control_character_is_refused(self) -> None:
        """Vertical tab, form feed and file separator keep the attribute on its added patch line."""
        commit = "a" * 40
        fault = f"{commit}: adds working-tree-encoding in a .gitattributes file"
        for separator in ("\v", "\f", "\x1c"):
            with self.subTest(separator=repr(separator)):
                patch = f"commit {commit}\n@@ -0,0 +1 @@\n+*.txt{separator}working-tree-encoding=UTF-16LE\n"
                self.assert_patch_faults(patch.encode("ascii"), [fault])

    def test_invalid_commit_markers_are_refused(self) -> None:
        """A marker with an invalid width or a character outside lowercase hex yields the missing-marker fault."""
        for marker in ("a" * 41, "a" * 63, "A" * 40, "g" * 64):
            with self.subTest(marker=marker):
                patch = f"commit {marker}\n@@ -0,0 +1 @@\n+*.txt working-tree-encoding=UTF-16LE\n"
                self.assert_patch_faults(
                    patch.encode("ascii"), ["git log of .gitattributes history is missing a commit marker"],
                )

    def test_oversized_history_output_is_refused(self) -> None:
        """Read only nine bytes from a larger output, report the size fault and reap the child."""
        read = os.read
        bytes_read = 0

        def count_bytes(fd: int, size: int) -> bytes:
            """Read through os.read and add the bytes returned to bytes_read."""
            nonlocal bytes_read
            chunk = read(fd, size)
            bytes_read += len(chunk)
            return chunk

        with mock.patch.object(os, "read", side_effect=count_bytes):
            self.assert_stub_output(
                "import os, time; os.write(1, b'x' * 100000); time.sleep(3)",
                "git log of .gitattributes history exceeds 8 bytes",
            )
        self.assertEqual(bytes_read, 9)

    def test_history_check_passes_the_byte_cap_to_the_reader(self) -> None:
        """The history check asks the reader for at most MAX_SCAN_FILE_BYTES * 8 bytes of patch output."""
        root = pathlib.Path.cwd()
        with mock.patch.object(sys.modules[__name__], "encoding_log_output", return_value=bytearray()) as read:
            self.assertEqual(encoding_attribute_faults(root), [])
        read.assert_called_once_with(root, MAX_SCAN_FILE_BYTES * 8)

    def test_history_check_refuses_one_byte_over_its_cap(self) -> None:
        """A stub git printing one byte over MAX_SCAN_FILE_BYTES * 8 gives the history check one size fault."""
        limit = MAX_SCAN_FILE_BYTES * 8
        self.assert_stub_output(
            f"import sys; sys.stdout.buffer.write(b'x' * {limit + 1})",
            f"git log of .gitattributes history exceeds {limit} bytes",
            scan_history=True,
        )

    def assert_history_clock_case(
        self, ticks: tuple[int, ...], chunks: tuple[bytes, ...], eof_times_out: bool,
        expected_read: bytes | int, expected_log: bytes | str, reads: int | None = None,
    ) -> None:
        """Check reader output or timeout, the number of reads (len(chunks) unless reads is given), and the
        caller's result for a mock child whose stdout is readable while chunks is not empty."""
        clock = iter(ticks)
        pending = iter(chunks)
        stdout = mock.MagicMock()
        stdout.fileno.return_value = 5
        child = SimpleNamespace(stdout=stdout, args=["git"], returncode=None, kill=mock.Mock())
        wait_results = iter((eof_times_out,))
        reader = read_encoding_log
        results: list[bytearray | subprocess.TimeoutExpired] = []

        def wait(*, timeout: int) -> int:
            if next(wait_results, False):
                raise subprocess.TimeoutExpired(child.args, timeout)
            child.returncode = -9 if child.kill.called else 0
            return child.returncode

        def select_stdout(_readers, _writers, _errors, timeout: int) -> tuple[list, list, list]:
            if timeout < 0:
                raise ValueError("timeout must be non-negative")
            return ([stdout] if chunks else [], [], [])

        def record_read(process: subprocess.Popen[bytes], limit: int, deadline: float) -> bytearray:
            try:
                output = reader(process, limit, deadline)
            except subprocess.TimeoutExpired as error:
                results.append(error)
                raise
            results.append(output)
            return output

        child.wait = wait
        with (
            mock.patch.object(shutil, "which", return_value="/stub/git"),
            mock.patch.object(time, "monotonic", side_effect=lambda: next(clock, ticks[-1])),
            mock.patch.object(subprocess, "Popen", return_value=child),
            mock.patch.object(select, "select", side_effect=select_stdout),
            mock.patch.object(os, "read", side_effect=lambda _fd, _size: next(pending, b"")) as read,
            mock.patch.object(sys.modules[__name__], "read_encoding_log", side_effect=record_read),
        ):
            log = encoding_log_output(pathlib.Path.cwd(), 8)

        self.assertIsInstance(log, bytearray if isinstance(expected_log, bytes) else str)
        self.assertEqual(log, expected_log)
        (result,) = results
        if isinstance(expected_read, int):
            self.assertIsInstance(result, subprocess.TimeoutExpired)
            self.assertEqual((result.cmd, result.timeout), (child.args, expected_read))
        else:
            self.assertIsInstance(result, bytearray)
            self.assertEqual(result, expected_read)
        self.assertEqual(read.call_count, len(chunks) if reads is None else reads)

    def test_history_reader_clock_cases_cover_every_line(self) -> None:
        """Check six fake-clock scenarios and require each executable reader line to run."""
        timeout = f"git log of .gitattributes history timed out after {GIT_TIMEOUT_S} s"
        size = "git log of .gitattributes history exceeds 8 bytes"
        cases = (
            ("spawn exhausts budget", (0, GIT_TIMEOUT_S + 1), (), False, GIT_TIMEOUT_S, timeout),
            ("select times out", (0, 1), (), False, GIT_TIMEOUT_S, timeout),
            ("chunk then EOF", (0, 1, 2, 3), (b"x", b""), False, b"x", b"x"),
            ("EOF wait times out", (0, 1, 2), (b"",), True, GIT_TIMEOUT_S - 2, timeout),
            ("limit plus one", (0, 1, 2), (b"1234", b"56789"), False, b"123456789", size),
            ("immediate EOF", (0, 1, 2), (b"",), False, b"", b""),
        )
        code = read_encoding_log.__code__
        # bound: one entry per bytecode range; exclude the definition and ranges with no executable line
        executable = {
            line for start, end, line in code.co_lines()
            if start < end and line is not None and line != code.co_firstlineno
        }
        visited: set[int] = set()

        def trace(frame: FrameType, event: str, _arg: object) -> Callable | None:
            if frame.f_code is not code:
                return None
            if event == "line":
                visited.add(frame.f_lineno)
            return trace

        previous = sys.gettrace()
        try:
            sys.settrace(trace)
            for name, ticks, chunks, eof_times_out, expected_read, expected_log in cases:  # bound: six cases
                with self.subTest(case=name):
                    self.assert_history_clock_case(ticks, chunks, eof_times_out, expected_read, expected_log)
        finally:
            sys.settrace(previous)

        missing = sorted(executable - visited)
        self.assertFalse(missing, f"uncovered read_encoding_log lines: {missing}")

    def test_history_reader_times_out_at_exactly_zero_remaining(self) -> None:
        """A spawn that leaves exactly zero time gives the timeout before any read, although output is ready."""
        timeout = f"git log of .gitattributes history timed out after {GIT_TIMEOUT_S} s"
        self.assert_history_clock_case((0, GIT_TIMEOUT_S), (b"x", b""), False, GIT_TIMEOUT_S, timeout, reads=0)

    def test_history_read_and_eof_wait_share_the_pre_spawn_deadline(self) -> None:
        """With a fake clock, the deadline is read before Popen; each select and the EOF wait get the time left, and
        the wait after kill gets its own GIT_TIMEOUT_S."""
        root = pathlib.Path.cwd()
        stdout = mock.MagicMock()
        stdout.fileno.return_value = 5
        events = mock.Mock()
        child = SimpleNamespace(stdout=stdout, args=["git"], returncode=None, wait=events.wait, kill=events.kill)
        events.monotonic.side_effect = (100, 103, 107, 111)
        events.start.return_value = child
        events.select.return_value = ([stdout], [], [])
        events.read.side_effect = (b"x", b"")
        events.wait.side_effect = (subprocess.TimeoutExpired(child.args, GIT_TIMEOUT_S - 11), -9)

        with (
            mock.patch.object(shutil, "which", return_value="/stub/git"),
            mock.patch.object(time, "monotonic", events.monotonic),
            mock.patch.object(subprocess, "Popen", new=lambda *args, **kwargs: events.start()),
            mock.patch.object(select, "select", events.select),
            mock.patch.object(os, "read", events.read),
        ):
            fault = encoding_log_output(root, 8)

        self.assertEqual(fault, f"git log of .gitattributes history timed out after {GIT_TIMEOUT_S} s")
        self.assertEqual(events.mock_calls, [
            mock.call.monotonic(),
            mock.call.start(),
            mock.call.monotonic(),
            mock.call.select([stdout], [], [], GIT_TIMEOUT_S - 3),
            mock.call.read(5, 9),
            mock.call.monotonic(),
            mock.call.select([stdout], [], [], GIT_TIMEOUT_S - 7),
            mock.call.read(5, 8),
            mock.call.monotonic(),
            mock.call.wait(timeout=GIT_TIMEOUT_S - 11),
            mock.call.kill(),
            mock.call.wait(timeout=GIT_TIMEOUT_S),
        ])

    def test_history_git_starts_with_isolated_config_and_diff_options(self) -> None:
        """Git starts with stderr discarded, no inherited GIT_* variable, global and system config off, and the
        --no-ext-diff and --no-textconv options."""
        root = pathlib.Path.cwd()
        with (
            mock.patch.dict(os.environ, {"GIT_DIR": "inherited-dir", "GIT_EXTERNAL_DIFF": "true"}),
            mock.patch.object(shutil, "which", return_value="/stub/git"),
            mock.patch.object(subprocess, "Popen", side_effect=OSError) as popen,
        ):
            encoding_log_output(root, 8)

        (spawn,) = popen.call_args_list
        (argv,) = spawn.args
        self.assertEqual(spawn.kwargs.get("stderr"), subprocess.DEVNULL)
        env = spawn.kwargs["env"]
        git_keys = {key for key in env if key.startswith("GIT_")}  # bound: len(env) entries
        self.assertEqual(git_keys, {"GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"})
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertIn("--no-ext-diff", argv)
        self.assertIn("--no-textconv", argv)

    def test_history_git_finds_the_attribute_with_silent_parent_diff_drivers(self) -> None:
        """A parent environment whose global config and GIT_EXTERNAL_DIFF name diff drivers that print nothing does not
        hide a planted working-tree-encoding line from the history check."""
        attributes = {".gitattributes": ".gitattributes diff=silent\n*.txt working-tree-encoding=UTF-16LE\n"}
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            root = self.make_repo(base, attributes, False)
            commit = run_scratch_git(root, [["rev-parse", "HEAD"]]).decode("ascii").strip()
            config = base / "gitconfig"
            config.write_text('[diff]\n\texternal = true\n[diff "silent"]\n\ttextconv = true\n', encoding="utf-8")
            parent_env = {
                "PATH": os.environ.get("PATH", os.defpath),
                "GIT_CONFIG_GLOBAL": str(config),
                "GIT_EXTERNAL_DIFF": "true",
            }
            # Model the inherited Git settings in memory for the guard.
            fixture_os = SimpleNamespace(environ=parent_env, devnull=os.devnull, read=os.read)
            with mock.patch.object(sys.modules[__name__], "os", fixture_os):
                faults = encoding_attribute_faults(root)
        self.assertEqual(faults, [f"{commit}: adds working-tree-encoding in a .gitattributes file"])

    def test_history_read_error_after_start_is_refused_and_child_is_reaped(self) -> None:
        """An EIO from the read after git started gives the could-not-run fault, and the child is reaped."""
        read_log = read_encoding_log
        read = mock.Mock(side_effect=OSError(errno.EIO, os.strerror(errno.EIO)))

        def read_with_error(process: subprocess.Popen[bytes], limit: int, deadline: float) -> bytearray:
            """Run the real reader with os.read failing."""
            with mock.patch.object(os, "read", read):
                return read_log(process, limit, deadline)

        with mock.patch.object(sys.modules[__name__], "read_encoding_log", side_effect=read_with_error):
            self.assert_stub_output(
                "import os, time; os.write(1, b'x'); time.sleep(3)",
                "git log of .gitattributes history could not run",
            )
        read.assert_called_once()

    def test_history_timeout_is_refused(self) -> None:
        """Report the timeout fault and reap a child that stays silent past the deadline."""
        self.assert_stub_output("import time; time.sleep(3)", "git log of .gitattributes history timed out after 1 s")

    def test_history_eof_timeout_is_refused(self) -> None:
        """Report the timeout fault and reap a child that closes stdout and keeps running."""
        self.assert_stub_output(
            "import os, time; os.close(1); time.sleep(3)", "git log of .gitattributes history timed out after 1 s",
        )

    def test_history_nonzero_exit_is_refused(self) -> None:
        """Report the exact nonzero exit fault once the child is reaped."""
        self.assert_stub_output("raise SystemExit(7)", "git log of .gitattributes history exited 7")

    def test_history_size_fault_survives_cleanup_timeout(self) -> None:
        """An expired cleanup wait leaves the child unreaped and preserves the size fault."""
        self.assert_stub_output(
            "import os, time; os.write(1, b'x' * 100000); time.sleep(3)",
            "git log of .gitattributes history exceeds 8 bytes",
            cleanup_times_out=True,
        )

    def test_history_read_timeout_survives_cleanup_timeout(self) -> None:
        """An expired cleanup wait leaves the child unreaped and preserves the read timeout fault."""
        self.assert_stub_output(
            "import time; time.sleep(3)", "git log of .gitattributes history timed out after 1 s",
            cleanup_times_out=True,
        )

    def test_history_start_failure_is_refused(self) -> None:
        """A failure to start git yields a fixed fault without the exception's text."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            subprocess, "Popen", side_effect=OSError("detail"),
        ):
            faults = encoding_attribute_faults(pathlib.Path(tmp))
        self.assertEqual(faults, ["git log of .gitattributes history could not run"])

    def test_module_import_reports_the_fault_from_the_scan_root(self) -> None:
        """Importing this module with FAE_SECRET_SCAN_ROOT naming a refused root fails with the fault text, as the scope
        step does: the encoding attribute and .gitleaksignore each give their own ValueError, not a NameError."""
        cases = (("encoding", ENCODING_FAULT), ("gitleaksignore", GITLEAKSIGNORE_FAULT))
        for label, fault in cases:  # bound: two cases
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                attributes = {".gitattributes": "*.txt working-tree-encoding=UTF-16LE\n"} if label == "encoding" else {}
                root = self.make_repo(pathlib.Path(tmp).resolve(), attributes, False)
                if label == "gitleaksignore":
                    (root / GITLEAKSIGNORE_NAME).write_text("0" * 8, encoding="utf-8")
                code = f"import sys; sys.path.insert(0, {str(TESTS_DIR)!r}); import test_secret_scope"
                done = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp,
                                      env={**os.environ, SCAN_ROOT_ENV: str(root), RECURSION_ENV: "1"},
                                      capture_output=True, text=True, timeout=GIT_TIMEOUT_S * 4, check=False)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"ValueError: {fault}", done.stderr)
                self.assertNotIn("NameError", done.stderr)


class ImportCheckTests(unittest.TestCase):
    """check_scan_inputs refuses hostile scan roots before gitleaks or a test reads them."""

    def make_root(self, base: pathlib.Path) -> pathlib.Path:
        """Create a scan root under base holding regular copies of the two data files and return it."""
        root = base / "root"
        root.mkdir()
        (root / GITLEAKS_NAME).write_text(GITLEAKS_TEXT, encoding="utf-8")
        (root / STANDARDS_NAME).write_text(STANDARDS_TEXT, encoding="utf-8")
        return root

    def test_check_scan_inputs_reads_both_files(self) -> None:
        """A clean root (a git repository without commits) returns both texts; the import-time texts are not empty."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_root(pathlib.Path(tmp))
            run_scratch_git(root, [["init", "-q"]])
            self.assertEqual(check_scan_inputs(root), (GITLEAKS_TEXT, STANDARDS_TEXT))
        self.assertTrue(GITLEAKS_TEXT and STANDARDS_TEXT)

    def test_linked_config_is_refused_before_any_subprocess(self) -> None:
        """A .gitleaks.toml symlink raises the regular-file error and starts no process.

        Both process entry points are watched: subprocess.run, and subprocess.Popen, which the Git history read in
        encoding_attribute_faults uses, so reading history before validating the file fails here."""
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(subprocess, "run") as run,
            mock.patch.object(subprocess, "Popen") as popen,
        ):
            base = pathlib.Path(tmp)
            root = self.make_root(base)
            (root / GITLEAKS_NAME).unlink()
            (root / GITLEAKS_NAME).symlink_to(root / STANDARDS_NAME)
            with self.assertRaises(ValueError) as caught:
                check_scan_inputs(root)
            self.assertEqual(str(caught.exception), ".gitleaks.toml in the scan root must be a regular file")
            run.assert_not_called()
            popen.assert_not_called()

    def test_gitleaksignore_in_any_form_is_refused_before_any_read(self) -> None:
        """Every form of .gitleaksignore raises exactly GITLEAKSIGNORE_FAULT and starts no process.

        Forms: a regular file, a link, a dangling link and a directory. Both subprocess.run and subprocess.Popen (the
        Git history read) are watched, so a history read before the .gitleaksignore check fails here.
        """
        makers = {
            "regular_file": lambda path, base: path.write_text("0" * 8, encoding="utf-8"),
            "symlink_to_file": lambda path, base: path.symlink_to(base / "target.txt"),
            "dangling_symlink": lambda path, base: path.symlink_to(base / "missing.txt"),
            "directory": lambda path, base: path.mkdir(),
        }
        for label, make in makers.items():
            with (
                self.subTest(form=label),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.object(subprocess, "run") as run,
                mock.patch.object(subprocess, "Popen") as popen,
            ):
                base = pathlib.Path(tmp)
                (base / "target.txt").write_text("a", encoding="utf-8")
                root = self.make_root(base)
                make(root / GITLEAKSIGNORE_NAME, base)
                with self.assertRaises(ValueError) as caught:
                    check_scan_inputs(root)
                self.assertEqual(str(caught.exception), GITLEAKSIGNORE_FAULT)
                run.assert_not_called()
                popen.assert_not_called()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is absent on this platform")
    def test_gitleaksignore_fifo_is_refused_without_blocking(self) -> None:
        """A FIFO named .gitleaksignore raises exactly GITLEAKSIGNORE_FAULT, even where both data files are absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            os.mkfifo(root / GITLEAKSIGNORE_NAME)
            with self.assertRaises(ValueError) as caught:
                check_scan_inputs(root)
            self.assertEqual(str(caught.exception), GITLEAKSIGNORE_FAULT)

    def test_scan_root_without_gitleaksignore_passes(self) -> None:
        """Boundary: the same root without .gitleaksignore passes, and the fault holds no path."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_root(pathlib.Path(tmp))
            run_scratch_git(root, [["init", "-q"]])
            self.assertFalse(os.path.lexists(root / GITLEAKSIGNORE_NAME))
            self.assertEqual(check_scan_inputs(root), (GITLEAKS_TEXT, STANDARDS_TEXT))
            self.assertNotIn(os.sep, GITLEAKSIGNORE_FAULT)
            self.assertNotIn(tmp, GITLEAKSIGNORE_FAULT)

    def test_replay_config_is_a_temporary_copy(self) -> None:
        """The gitleaks arguments take the config path they are given and never the scan-root file."""
        args = gitleaks_dir_args("gitleaks", pathlib.Path("r.json"), pathlib.Path("tmp.toml"))
        self.assertIn("tmp.toml", args)
        self.assertNotIn(str(GITLEAKS_PATH), args)


class ScanInputSourceTests(unittest.TestCase):
    """Platform and source guards for the import-time reads of the scan inputs."""

    def test_missing_open_flag_skips_the_module_instead_of_erroring(self) -> None:
        """Without os.O_NOFOLLOW or os.O_NONBLOCK, discovery reports the module skipped and raises no error."""
        code = (
            "import json, os, sys, unittest\n"
            "delattr(os, sys.argv[2])\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern='test_secret_scope.py')\n"
            "result = unittest.TestResult()\n"
            "suite.run(result)\n"
            "print(json.dumps([len(result.errors), len(result.skipped), result.testsRun]))\n"
        )
        for flag in ("O_NOFOLLOW", "O_NONBLOCK"):
            with self.subTest(flag=flag):
                done = subprocess.run(
                    [sys.executable, "-I", "-c", code, str(TESTS_DIR), flag],
                    capture_output=True, text=True, timeout=60, check=False,
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                errors, skipped, _ran = json.loads(done.stdout)
                self.assertEqual(errors, 0)
                self.assertGreaterEqual(skipped, 1)

    def run_audit_child(self, mode: str) -> tuple[list[str], int, int, int, pathlib.Path]:
        """Run AUDIT_CHILD_CODE in mode (run, plant or alias) with cwd ROOT; return opened paths, errors, failures,
        tests run and the scan root.

        argv of the child: tests directory, both data file names, mode, both trusted data paths (the child maps their
        device and inode, so a read through another name is recorded as the trusted path). In run mode the child sees
        FAE_SECRET_SCAN_ROOT naming a temporary directory with byte copies of both data files and the recursion guard
        variable, so it never starts a child of its own."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp).resolve()
            (base / GITLEAKS_NAME).write_bytes(GITLEAKS_TEXT.encode("utf-8"))
            (base / STANDARDS_NAME).write_bytes(STANDARDS_TEXT.encode("utf-8"))
            run_scratch_git(base, [["init", "-q"]])  # check_scan_inputs reads the scan root's git history
            env = {**os.environ, SCAN_ROOT_ENV: str(base), RECURSION_ENV: "1"}
            args = [str(TESTS_DIR), GITLEAKS_NAME, STANDARDS_NAME, mode, *trusted_data_paths()]
            done = subprocess.run(
                [sys.executable, "-I", "-c", AUDIT_CHILD_CODE, *args],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=AUDIT_CHILD_TIMEOUT_S, check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            opened, errors, failures, ran = json.loads(done.stdout.strip().splitlines()[-1])
            return opened, errors, failures, ran, base

    def test_no_data_file_is_opened_from_the_trusted_root(self) -> None:
        """An audit hook sees no in-process open of either data file under ROOT during a full run of this module."""
        if os.environ.get(RECURSION_ENV) == "1":
            self.skipTest(AUDIT_SKIP_REASON)
        opened, errors, failures, ran, base = self.run_audit_child("run")
        self.assertEqual((errors, failures), (0, 0))
        self.assertGreater(ran, 0)
        for path in trusted_data_paths():
            self.assertNotIn(path, opened)
        for name in (GITLEAKS_NAME, STANDARDS_NAME):
            self.assertIn(str(base / name), opened)

    def test_audit_hook_sees_a_cwd_relative_open_of_a_trusted_root_data_file(self) -> None:
        """Planted: cwd-relative opens of both data files in ROOT, by open() with a str and by pathlib, are reported."""
        if os.environ.get(RECURSION_ENV) == "1":
            self.skipTest(AUDIT_SKIP_REASON)
        opened, errors, failures, ran, _base = self.run_audit_child("plant")
        self.assertEqual((errors, failures, ran), (0, 0, 0))
        self.assertEqual(opened, sorted(trusted_data_paths()))

    def test_audit_hook_sees_a_trusted_root_data_file_read_through_a_link(self) -> None:
        """Planted: reads of both trusted data files through symbolic links of other names are reported as the files."""
        if os.environ.get(RECURSION_ENV) == "1":
            self.skipTest(AUDIT_SKIP_REASON)
        opened, errors, failures, ran, _base = self.run_audit_child("alias")
        self.assertEqual((errors, failures, ran), (0, 0, 0))
        self.assertEqual(opened, sorted(trusted_data_paths()))

    def test_scan_inputs_never_come_from_the_trusted_root(self) -> None:
        """Fast tripwire: no spelling that trusted_root_reads names reaches a data file from ROOT in this source."""
        source = pathlib.Path(__file__).read_text(encoding="utf-8")
        self.assertEqual(
            trusted_root_reads(source),
            [],
            "use GITLEAKS_TEXT, STANDARDS_TEXT or SCAN_ROOT, never ROOT, for these files",
        )

    def test_trusted_root_reads_allows_the_constants_and_the_allow_listed_scopes(self) -> None:
        """The two name constants, the ROOT assignments and scan_root give no offence; a swapped constant does."""
        allowed = (
            f'{"GITLEAKS_NAME"} = "{GITLEAKS_NAME}"\n{"STANDARDS_NAME"} = "{STANDARDS_NAME}"\n',
            "import pathlib\nROOT = pathlib.Path(__file__).resolve().parent.parent\n"
            'SECRETS_WORKFLOW_PATH = ROOT / "a"\n\ndef scan_root():\n    return ROOT\n',
            "def other():\n    return 1\n",
        )
        for source in allowed:
            with self.subTest(source=source):
                self.assertEqual(trusted_root_reads(source), [])
        swapped = f'GITLEAKS_NAME = "{STANDARDS_NAME}"\n'
        self.assertEqual(trusted_root_reads(swapped), [1])

    def test_trusted_root_reads_flags_every_escape_spelling(self) -> None:
        """Each way to reach a data file from ROOT or this file's directory is planted and gives offences."""
        gitleaks, standards = f'"{GITLEAKS_NAME}"', f'"{STANDARDS_NAME}"'
        plants = {
            "joinpath": f"x = ROOT.joinpath({gitleaks})\n",
            "path_call": f"import pathlib\nx = pathlib.Path(ROOT, {standards})\n",
            "path_operand": f"import pathlib\nx = ROOT / pathlib.Path({gitleaks})\n",
            "workflow_parent": f"x = SECRETS_WORKFLOW_PATH.parent.parent / {gitleaks}\n",
            "alias": f"base = ROOT\nx = base / {gitleaks}\n",
            "file_parent": f"import pathlib\nx = pathlib.Path(__file__).parent.parent / {gitleaks}\n",
            "copyfile": f"import shutil\nshutil.copyfile(ROOT / {gitleaks}, dst)\n",
            "literal_only": f"import shutil\nshutil.copyfile(other / {gitleaks}, dst)\n",
            "name_constant": "x = ROOT / GITLEAKS_NAME\n",
            "parent_only": (
                "import pathlib\nROOT = pathlib.Path(__file__).resolve()\n"
                'SECRETS_WORKFLOW_PATH = ROOT / "a"\n\ndef f():\n    return SECRETS_WORKFLOW_PATH.parent.parent\n'
            ),
        }
        for label, source in plants.items():
            with self.subTest(plant=label):
                self.assertNotEqual(trusted_root_reads(source), [])
        self.assertEqual(trusted_root_reads(plants["copyfile"]), [2])
        self.assertEqual(trusted_root_reads(plants["parent_only"]), [6])
        self.assertEqual(trusted_root_reads(plants["literal_only"]), [2])


class SecretsWorkflowTests(unittest.TestCase):
    """Checks that .github/workflows/secrets.yml enforces draft guards, runner, expiry and scope before gitleaks."""

    def _assert_planted_faults(self, base: str, branches: list[str], cases) -> None:
        """Assert each case changes the workflow and reports the expected fault count and tokens."""
        for label, mutated, tokens in cases:
            with self.subTest(case=label):
                self.assertNotEqual(mutated, base)
                faults = secrets_workflow_faults(mutated, branches)
                self.assertEqual(len(faults), len(tokens), faults)
                for token in tokens:
                    self.assertTrue(any(token in fault for fault in faults), faults)

    def test_repository_secrets_workflow_enforces_expiry_before_scan(self) -> None:
        """The repository secrets.yml passes trigger, pin, runner, draft-stop, install-step and step-ordering checks.

        Archive checksum and extraction checks moved to tests/test_release_install.py."""
        branches, _ = ruleset_targets(json.loads(RULESET.read_text(encoding="utf-8")))
        text = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(text, branches), [])
        self.assertIn("        # yamllint disable-line rule:line-length\n        uses: actions/checkout@", text)
        self.assertNotIn("          # yamllint", text)

    def test_secrets_workflow_refuses_missing_or_misordered_steps(self) -> None:
        """Removing the scope check, FAE_REQUIRE_GITLEAKS, fetch-depth or install helper/archive, or swapping steps, fails.

        Archive sha256sum and extraction checks moved to tests/test_release_install.py. Each plant in steps 0-4 also
        differs from its exact block, so it gives the step-block fault as well (step block exact); a removed step gives
        the step-count fault."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        scope_block = "\n".join(SCOPE_STEP_LINES) + "\n"
        scan_block = scan_step_block(SCAN_STEP_NAME, SCAN_STEP_CMD)
        swapped = base.replace(scope_block + "\n" + scan_block, scan_block + "\n" + scope_block)
        self.assertNotEqual(swapped, base)
        scope_fault = (
            "scope step must run test_secret_scope.py with FAE_REQUIRE_GITLEAKS: '1' "
            "and FAE_SECRET_SCAN_ROOT in scan-target"
        )
        trusted_fault = "trusted checkout must set only fetch-depth: 1 and persist-credentials: false"
        data_fault = "data checkout must check out the pull request head into scan-target"
        install_fault = (
            "install step must invoke tools/release_install/install.sh for gitleaks v8.30.1 and check its version"
        )
        mutations = (
            ("missing_scope_step", base.replace(scope_block, ""), (scope_fault, STEP_COUNT_FAULT)),
            ("disabled_require_env", base.replace("FAE_REQUIRE_GITLEAKS: '1'", "FAE_REQUIRE_GITLEAKS: '0'"),
             (scope_fault, step_block_fault(4))),
            ("shallow_data_checkout", base.replace("fetch-depth: 0", "fetch-depth: 1"),
             (data_fault, step_block_fault(2))),
            ("deep_trusted_checkout", base.replace("fetch-depth: 1", "fetch-depth: 0"),
             (trusted_fault, step_block_fault(1))),
            ("persisted_credentials", base.replace("persist-credentials: false", "persist-credentials: true"),
             (trusted_fault, data_fault, step_block_fault(1), step_block_fault(2))),
            ("missing_install_helper", base.replace("tools/release_install/install.sh", "true"),
             (install_fault, step_block_fault(3))),
            ("wrong_install_archive",
             base.replace("gitleaks_8.30.1_linux_x64.tar.gz", "trivy_0.76.2_Linux-64bit.tar.gz"),
             (install_fault, step_block_fault(3))),
            ("scan_before_scope", swapped,
             ("step order must be trusted checkout < data checkout < install < scope < scan < head scan, "
              "got (1, 2, 3, 5, 4, 6)", step_block_fault(4))),
        )
        self._assert_planted_faults(base, branches, mutations)
        steps = workflow_steps(base.splitlines())
        self.assertEqual(len(steps), EXPECTED_STEP_COUNT)
        self.assertEqual(
            secrets_step_faults([steps[0], steps[1], steps[2], steps[4], steps[3], steps[5], steps[6], steps[7]]),
            [
                (
                    "secrets.yml: step order must be trusted checkout < data checkout < install < scope < scan "
                    "< head scan, got (1, 2, 4, 3, 5, 6)"
                )
            ],
        )

    def _assert_exact_faults(self, base: str, cases: list[tuple[str, str, list[str]]]) -> None:
        """Assert each planted copy differs from base and gives exactly the listed faults, in order."""
        for label, mutated, want in cases:
            with self.subTest(case=label):
                self.assertNotEqual(mutated, base)
                self.assertEqual(secrets_workflow_faults(mutated, ["main", "lts-*"]), want)

    def test_secrets_workflow_refuses_unsafe_data_checkout_plants(self) -> None:
        """Plants in the checkout steps, the scope env, the scan target and the step order give exact fault lists.

        A plant in steps 0-4 also differs from its exact block (step block exact), so its step-block fault
        comes first; dropping `path: scan-target` also leaves `allow-unsafe-pr-checkout` outside a `scan-target`
        checkout."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        trusted_fault = TRUSTED_CHECKOUT_FAULT
        data_fault = DATA_CHECKOUT_FAULT
        scope_fault = (
            "secrets.yml: scope step must run test_secret_scope.py with FAE_REQUIRE_GITLEAKS: '1' "
            "and FAE_SECRET_SCAN_ROOT in scan-target"
        )
        order_fault = (
            "secrets.yml: step order must be trusted checkout < data checkout < install < scope < scan "
            "< head scan, got (1, 3, 2, 4, 5, 6)"
        )
        ref_line = "          ref: ${{ github.event.pull_request.head.sha || github.sha }}\n"
        data_tail = "          path: scan-target\n          fetch-depth: 0\n          persist-credentials: false\n"
        data_block, install_block = steps[2] + "\n", steps[3] + "\n"
        cases = [
            ("data_persists_credentials", base.replace(data_tail, data_tail.replace("false", "true")),
             [step_block_fault(2), data_fault]),
            ("data_without_ref", base.replace(ref_line, ""), [step_block_fault(2), data_fault]),
            ("data_without_path", base.replace("          path: scan-target\n", ""),
             [step_block_fault(2), trusted_fault, data_fault, UNSAFE_CHECKOUT_FAULT]),
            ("third_checkout", base.replace(data_block, data_block + steps[1].replace("trusted workflow source",
                                                                                      "again") + "\n"),
             [STEP_COUNT_FAULT, "secrets.yml: the job must hold exactly two checkout steps"]),
            ("trusted_with_ref",
             base.replace("          fetch-depth: 1\n", "          fetch-depth: 1\n          ref: main\n"),
             [step_block_fault(1), trusted_fault]),
            ("scan_aimed_at_dot", base.replace(SCAN_STEP_CMD, "gitleaks git --config .gitleaks.toml --redact "
                                                              "--exit-code 1 --no-banner ."),
             ["secrets.yml: missing full-history gitleaks git step"]),
            ("scan_without_ignore_allow",
             base.replace(SCAN_STEP_CMD, SCAN_STEP_CMD.replace(f" \\\n            {SCAN_ALLOW_FLAG}", "")),
             ["secrets.yml: missing full-history gitleaks git step"]),
            ("scope_env_without_root", base.replace(SCOPE_ENV_LINE + "\n", ""), [step_block_fault(4), scope_fault]),
            ("scope_root_not_scan_target", base.replace(SCOPE_ENV_LINE, SCOPE_ENV_LINE + "-x"),
             [step_block_fault(4), scope_fault]),
            ("data_after_install", base.replace(data_block + install_block, install_block + data_block, 1),
             [step_block_fault(2), step_block_fault(3), order_fault]),
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_scan_reads_the_trusted_config(self) -> None:
        """The scan reads the trusted .gitleaks.toml: the live workflow is clean; head-config spellings get faults.

        The trusted step's text copied whole from the head scan (config and log) matches HEAD_SCAN_STEP_CMD twice, so
        neither scan is found and the head scan's missing fault joins the trusted-config fault."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        self.assertIn("--config .gitleaks.toml ", SCAN_STEP_CMD)
        head_fault = (
            "secrets.yml: scan step must read the trusted .gitleaks.toml, "
            "not the scanned commit's scan-target/.gitleaks.toml"
        )
        generic = "secrets.yml: missing full-history gitleaks git step"
        head_missing = (
            "secrets.yml: missing the gitleaks git step with the scanned commit's .gitleaks.toml "
            "(catches a removed allowlist entry)"
        )
        old = "--config .gitleaks.toml "
        cases = [
            ("head_config", base.replace(old, "--config scan-target/.gitleaks.toml "), [head_fault]),
            ("head_config_and_log", base.replace(SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD, 1), [head_fault, head_missing]),
            ("head_config_dot_slash", base.replace(old, "--config ./scan-target/.gitleaks.toml "), [head_fault]),
            ("boundary_dot_slash_trusted", base.replace(old, "--config ./.gitleaks.toml "), [generic]),
            ("boundary_equals_spelling", base.replace(old, "--config=.gitleaks.toml "), [generic]),
            ("boundary_other_name", base.replace(old, "--config scan-target-x.toml "), [generic]),
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_scan_also_reads_the_scanned_commits_config(self) -> None:
        """A second scan reads the scanned commit's config, so a removed allowlist entry fails before the merge."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        self.assertIn("--config scan-target/.gitleaks.toml ", HEAD_SCAN_STEP_CMD)
        head_block = "\n" + scan_step_block(HEAD_SCAN_STEP_NAME, HEAD_SCAN_STEP_CMD)
        self.assertEqual(base.count(head_block), 1)
        scope_head = "      - name: Check secret exception scope and expiry\n"
        missing = (
            "secrets.yml: missing the gitleaks git step with the scanned commit's .gitleaks.toml "
            "(catches a removed allowlist entry)"
        )
        order_fault = (
            "secrets.yml: step order must be trusted checkout < data checkout < install < scope < scan "
            "< head scan, got (1, 2, 3, 5, 6, 4)"
        )
        cases = [
            ("head_scan_removed", base.replace(head_block, ""), [STEP_COUNT_FAULT, missing]),
            ("head_scan_before_scope", base.replace(head_block, "").replace(
                scope_head, head_block.lstrip("\n") + "\n" + scope_head), [step_block_fault(4), order_fault]),
            ("head_scan_reads_trusted_config", base.replace(HEAD_SCAN_STEP_CMD, SCAN_STEP_CMD),
             ["secrets.yml: missing full-history gitleaks git step", missing]),
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_scan_scope_follows_the_event(self) -> None:
        """Both scans carry SCAN_REFS and --log-opts, so a pull request scans its head only, push scans every ref.

        Without SCAN_REFS the block differs (that scan's block fault). Without --log-opts the command is no longer the
        exact one, so the scan step counts as missing (missing-step fault) and no block fault fires for it."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        self.assertIn("${SCAN_REFS}", SCAN_STEP_CMD)
        self.assertIn("${SCAN_REFS}", HEAD_SCAN_STEP_CMD)
        env_text = "\n".join(SCAN_ENV_LINES) + "\n"
        trusted_block = scan_step_block(SCAN_STEP_NAME, SCAN_STEP_CMD)
        head_block = scan_step_block(HEAD_SCAN_STEP_NAME, HEAD_SCAN_STEP_CMD)
        log_opts = f' \\\n            --log-opts="{LOG_OPTS}"'
        missing_trusted = "secrets.yml: missing full-history gitleaks git step"
        missing_head = (
            "secrets.yml: missing the gitleaks git step with the scanned commit's .gitleaks.toml "
            "(catches a removed allowlist entry)"
        )
        cases = [
            ("trusted_without_scan_refs", base.replace(trusted_block, trusted_block.replace(env_text, "")),
             [TRUSTED_BLOCK_FAULT]),
            ("head_without_scan_refs", base.replace(head_block, head_block.replace(env_text, "")),
             [HEAD_BLOCK_FAULT]),
            ("trusted_without_log_opts", base.replace(SCAN_STEP_CMD, SCAN_STEP_CMD.replace(log_opts, ""), 1),
             [missing_trusted]),
            ("head_without_log_opts", base.replace(HEAD_SCAN_STEP_CMD, HEAD_SCAN_STEP_CMD.replace(log_opts, "")),
             [missing_head]),
        ]
        self._assert_exact_faults(base, cases)

    def test_scan_steps_must_equal_their_exact_block(self) -> None:
        """A run line before the command, continue-on-error or working-directory on a scan step gives its block fault.

        Each plant leaves the command text intact, so the step is still found and only its block fault fires."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        cases: list[tuple[str, str, list[str]]] = []
        for label, name, command, fault in (
            ("trusted", SCAN_STEP_NAME, SCAN_STEP_CMD, TRUSTED_BLOCK_FAULT),
            ("head", HEAD_SCAN_STEP_NAME, HEAD_SCAN_STEP_CMD, HEAD_BLOCK_FAULT),
        ):  # bound: two scan steps
            block = scan_step_block(name, command)
            shell = "        shell: bash\n"
            plants = (
                ("exit_zero_before_command", block.replace("        run: |\n", "        run: |\n          exit 0\n")),
                ("continue_on_error", block.replace(shell, shell + "        continue-on-error: true\n")),
                ("working_directory", block.replace(shell, shell + "        working-directory: scan-target\n")),
            )
            cases.extend((f"{label}_{plant}", base.replace(block, mutated), [fault]) for plant, mutated in plants)
        self._assert_exact_faults(base, cases)

    def test_step_order_check_refuses_ties_and_accepts_increasing_order(self) -> None:
        """Both scan commands in one step tie on the index, which the order check refuses; increasing passes.

        The merged step is not the exact block of either scan, and the job holds six steps, so the two block faults and
        the step-count fault come with the order fault."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertTrue(strictly_increasing((1, 2, 3, 4, 5, 6)))
        self.assertFalse(strictly_increasing((1, 2, 3, 4, 5, 5)))
        self.assertFalse(strictly_increasing((1, 2, 3, 4, 6, 5)))
        head_block = "\n" + scan_step_block(HEAD_SCAN_STEP_NAME, HEAD_SCAN_STEP_CMD)
        both = SCAN_STEP_CMD + "\n          " + HEAD_SCAN_STEP_CMD
        merged = base.replace(head_block, "").replace(SCAN_STEP_CMD, both)
        self.assertNotEqual(merged, base)
        faults = secrets_workflow_faults(merged, ["main", "lts-*"])
        order_fault = (
            "secrets.yml: step order must be trusted checkout < data checkout < install < scope < scan "
            "< head scan, got (1, 2, 3, 4, 5, 5)"
        )
        self.assertEqual(faults, [STEP_COUNT_FAULT, TRUSTED_BLOCK_FAULT, HEAD_BLOCK_FAULT, order_fault])
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])

    def test_secrets_group_names_the_draft_state(self) -> None:
        """A draft run and a ready run of one head use separate groups; dropping the draft piece is a fault."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        piece = "    github.event.pull_request.draft }}-${{\n"
        self.assertEqual(base.count(piece), 1)
        self._assert_exact_faults(
            base, [("group_without_draft", base.replace(piece, ""),
                    [SECRETS_GROUP_FAULT, CONCURRENCY_FAULT])]
        )

    def test_secrets_triggers_and_concurrency_blocks_are_exact(self) -> None:
        """Adding pull_request or dropping pull_request_target gives its trigger_faults fault plus ON_FAULT (and
        ON_FAULT alone in header_block_faults); an extra event or a key after the cancel line give the block fault
        alone, because trigger_faults and group_faults pass them. A collapsed group value fails the exact group
        template as well.

        Comment lines before the group are optional (boundary: none passes), but a comment inside the folded value is
        part of the value and fails the block and the template; a tab-led line inside the 'on' block fails the block
        and is invalid YAML."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        self.assertEqual(header_block_faults(base.splitlines()), [])
        prt = "  pull_request_target:\n" + PULL_REQUEST_TYPES + "\n"
        plain = "  pull_request:\n" + PULL_REQUEST_TYPES + "\n"
        with_pr = base.replace(prt, plain + prt, 1)
        without_prt = base.replace(prt, "", 1)
        self.assertEqual(header_block_faults(with_pr.splitlines()), [ON_FAULT])
        self.assertEqual(header_block_faults(without_prt.splitlines()), [ON_FAULT])
        group_head = "  group: >-\n"
        lines = base.splitlines(keepends=True)
        start = lines.index("concurrency:\n") + 1
        comments = [line for line in lines[start:start + MAX_KEYS] if line.startswith("  #")]  # bound: MAX_KEYS
        self.assertGreater(len(comments), 0)
        uncommented = base.replace("concurrency:\n" + "".join(comments), "concurrency:\n", 1)
        self.assertNotEqual(uncommented, base)
        self.assertEqual(secrets_workflow_faults(uncommented, ["main", "lts-*"]), [])
        cases = [
            ("with_pull_request", with_pr, [f"secrets.yml: {HEAD_CONTROLLED_PR}", ON_FAULT]),
            ("without_pull_request_target", without_prt, ["secrets.yml: no pull_request_target trigger", ON_FAULT]),
            ("extra_event", base.replace("  merge_group:\n", "  merge_group:\n  workflow_dispatch:\n", 1),
             [ON_FAULT]),
            ("tab_in_on_block", base.replace("  push:\n", "\t\n  push:\n", 1),
             [TAB_YAML_FAULT, *STEPS_UNREAD_FAULTS, TOP_LEVEL_FAULT, UNSAFE_CHECKOUT_FAULT, ON_FAULT]),
            ("collapsed_event_value",
             base.replace("${{ github.event_name }}", "${{ github.event_name == 'push' }}", 1),
             [SECRETS_GROUP_FAULT, CONCURRENCY_FAULT]),
            ("comment_in_group_value", base.replace(group_head, group_head + "    # note\n", 1),
             [SECRETS_GROUP_FAULT, CONCURRENCY_FAULT]),
            ("key_after_cancel", base.replace(CANCEL_LINE + "\n", CANCEL_LINE + "\n  queue: max\n", 1),
             [CONCURRENCY_FAULT]),
        ]
        self._assert_exact_faults(base, cases)
        self.assertEqual(header_block_faults([]), [ON_FAULT, CONCURRENCY_FAULT])

    def test_secrets_workflow_refuses_unsafe_expression_and_scope_plants(self) -> None:
        """Plants in the group, cancel line, run blocks, expressions, unsafe checkout and permissions fail exactly."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        old_cancel = "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}"
        two_event_cancel = (
            "  cancel-in-progress: ${{ github.event_name == 'pull_request' "
            "|| github.event_name == 'pull_request_target' }}"
        )
        with_two_event_cancel = base.replace(CANCEL_LINE, two_event_cancel)
        self.assertEqual(
            workflow_extra_faults(with_two_event_cancel, with_two_event_cancel.splitlines()),
            [CANCEL_FAULT],
        )
        group_plain = "-${{ github.event_name }}-${{\n    github.event.pull_request.number }}"
        env_line = "          FAE_REQUIRE_GITLEAKS: '1'\n"
        data_tail = "          path: scan-target\n"
        cases = [
            ("group_without_event_name", base.replace(group_plain, "-${{\n    github.event.pull_request.number }}"),
             [SECRETS_GROUP_FAULT, CONCURRENCY_FAULT]),
            ("old_cancel_line", base.replace(CANCEL_LINE, old_cancel),
             [CANCEL_FAULT, CONCURRENCY_FAULT]),
            ("two_event_cancel_line", with_two_event_cancel,
             [CANCEL_FAULT, CONCURRENCY_FAULT]),
            ("title_in_scan_run",
             base.replace(SCAN_STEP_CMD, SCAN_STEP_CMD + " ${{ github.event.pull_request.title }}"),
             [TRUSTED_BLOCK_FAULT,
              "secrets.yml: steps[5] run block holds a ${{ }} expression; pass values through env"]),
            ("secrets_in_env_value", base.replace(env_line, env_line + "          TOKEN: ${{ secrets.X }}\n"),
             [step_block_fault(4), "secrets.yml: an expression reads secrets or the token"]),
            ("token_in_env_value", base.replace(env_line, env_line + "          TOKEN: ${{ github.token }}\n"),
             [step_block_fault(4), "secrets.yml: an expression reads secrets or the token"]),
            ("allow_unsafe_checkout", base.replace(data_tail, data_tail + "          allow-unsafe-pr-checkout: true\n"),
             [f"secrets.yml: {WORKFLOW_LAYOUT}: found duplicate key 'allow-unsafe-pr-checkout'",
              step_block_fault(2), DATA_CHECKOUT_FAULT, UNSAFE_CHECKOUT_FAULT]),
            ("second_job_permission",
             base.replace("      contents: read\n", "      contents: read\n      pull-requests: write\n"),
             [JOB_HEADER_FAULT, "secrets.yml: job permissions must be exactly contents: read"]),
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_workflow_allows_unsafe_checkout_only_once_on_data_step(self) -> None:
        """The real workflow passes; moving, duplicating, commenting, falsifying or removing the flag faults."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertEqual(secrets_workflow_faults(base, ["main", "lts-*"]), [])
        self.assertEqual(workflow_extra_faults(base, base.splitlines()), [])
        flag_line = UNSAFE_CHECKOUT_LINE + "\n"
        trusted_anchor = "          fetch-depth: 1\n          persist-credentials: false\n"
        install_guard = "      - name: Install gitleaks v8.30.1\n" + STEP_GUARD_LINE + "\n"
        install_run = "          set -euo pipefail\n"
        without_flag = base.replace(flag_line, "", 1)
        moved_to_trusted = without_flag.replace(trusted_anchor, trusted_anchor + flag_line, 1)
        comment_only = f"# {UNSAFE_CHECKOUT_KEY}: true\n" + without_flag
        cases = [
            ("on_trusted_checkout", moved_to_trusted,
             [step_block_fault(1), step_block_fault(2), TRUSTED_CHECKOUT_FAULT, DATA_CHECKOUT_FAULT,
              UNSAFE_CHECKOUT_FAULT]),
            ("twice_across_checkouts", base.replace(trusted_anchor, trusted_anchor + flag_line, 1),
             [step_block_fault(1), TRUSTED_CHECKOUT_FAULT, UNSAFE_CHECKOUT_FAULT]),
            ("twice_with_top_comment", f"# {UNSAFE_CHECKOUT_KEY}: true\n" + base, [UNSAFE_CHECKOUT_FAULT]),
            ("twice_with_install_comment",
             base.replace(install_guard, install_guard + f"        # {UNSAFE_CHECKOUT_KEY}: true\n", 1),
             [step_block_fault(3), UNSAFE_CHECKOUT_FAULT]),
            ("twice_with_run_block",
             base.replace(install_run, install_run + f"          : '{UNSAFE_CHECKOUT_KEY}'\n", 1),
             [step_block_fault(3), UNSAFE_CHECKOUT_FAULT]),
            ("only_in_comment_elsewhere", comment_only,
             [step_block_fault(2), DATA_CHECKOUT_FAULT, UNSAFE_CHECKOUT_FAULT]),
            ("data_flag_false", base.replace(flag_line, f"          {UNSAFE_CHECKOUT_KEY}: false\n", 1),
             [step_block_fault(2), DATA_CHECKOUT_FAULT, UNSAFE_CHECKOUT_FAULT]),
            ("data_flag_missing", without_flag, [step_block_fault(2), DATA_CHECKOUT_FAULT]),
        ]
        self._assert_exact_faults(base, cases)
        self.assertEqual(workflow_extra_faults(comment_only, comment_only.splitlines()), [UNSAFE_CHECKOUT_FAULT])

    def test_run_block_faults_read_only_the_run_text(self) -> None:
        """An expression in a run block or on the run line is a fault; env, names and later keys are not."""
        tail = "] run block holds a ${{ }} expression; pass values through env"
        clean = "      - name: a\n        env:\n          V: ${{ github.sha }}\n        run: |\n          echo \"$V\"\n"
        block = clean.replace('echo "$V"', "echo ${{ github.sha }}")
        inline = "      - name: a\n        run: echo ${{ github.sha }}\n"
        after = block.replace("        run: |", "        shell: bash\n        run: |") + "        if: true\n"
        later = "      - name: a\n        run: |\n          echo ok\n        if: ${{ github.sha }}\n"
        self.assertEqual(run_block_faults([clean, later]), [])
        self.assertEqual(run_block_faults([clean, block]), ["secrets.yml: steps[1" + tail])
        self.assertEqual(run_block_faults([inline]), ["secrets.yml: steps[0" + tail])
        self.assertEqual(run_block_faults([after]), ["secrets.yml: steps[0" + tail])
        self.assertEqual(run_block_faults([]), [])
        with self.assertRaises(ValueError):
            run_block_faults([clean] * (MAX_KEYS + 1))
        with self.assertRaises(ValueError):
            run_block_faults(["x\n" * (MAX_LINES + 1)])

    def test_secrets_workflow_trusted_checkout_and_job_shape(self) -> None:
        """The live workflow keeps two checkouts, the exact with blocks, read-only permissions and no run expression."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        self.assertEqual(checkout_faults(steps), ([], 1, 2))
        self.assertEqual(with_lines(steps[1]), list(TRUSTED_WITH))
        self.assertEqual(with_lines(steps[2]), list(DATA_WITH))
        self.assertEqual(run_block_faults(steps), [])
        self.assertEqual(job_permission_lines(base.splitlines()), ["      contents: read"])
        self.assertIsNone(job_permission_lines(["jobs:"]))
        self.assertEqual(workflow_extra_faults(base, base.splitlines()), [])

    def test_secrets_workflow_refuses_missing_or_malformed_archive_sha256(self) -> None:
        """Install step copies with the archive sha256 removed, 63-hex or 65-hex give the step-block and
        sha256 faults."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        self.assertEqual(step_index(steps, "gitleaks_8.30.1_linux_x64.tar.gz"), 3)
        digest = HEX64_VALUE.search(steps[3]).group(0)
        self.assertEqual(base.count(digest), 1)
        expected = [step_block_fault(3), "secrets.yml: install step must carry the expected 64-hex archive sha256"]
        for label, replacement in (
            ("digest_removed", ""),
            ("boundary_63_hex", digest[:-1]),
            ("boundary_65_hex", digest + "0"),
        ):
            with self.subTest(case=label):
                planted = base.replace(digest, replacement, 1)
                self.assertNotEqual(planted, base)
                self.assertEqual(secrets_workflow_faults(planted, branches), expected)

    def test_secrets_workflow_refuses_draft_and_runner_regressions(self) -> None:
        """Planted copies missing the stop step, exit 1, non-draft guards or ubuntu-26.04, or misordered, fail.

        A scan step without its guard also differs from its exact block, so steps 5 and 6 give a second fault, and a
        plant in steps 0-4 or 7 gives the step-block fault (step block exact); a removed step gives the step-count
        fault."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        steps = workflow_steps(base.splitlines())
        self.assertEqual(len(steps), EXPECTED_STEP_COUNT)
        stop_block = steps[0] + "\n"
        checkout_block = steps[1] + "\n"
        moved_after_checkout = base.replace(stop_block + checkout_block, checkout_block + stop_block, 1)
        later_names = (
            (1, "Check out the trusted workflow source"),
            (2, "Check out the scanned commit as data"),
            (3, "Install gitleaks v8.30.1"),
            (4, "Check secret exception scope and expiry"),
            (5, "Scan git history with gitleaks"),
            (6, "Scan git history with the scanned commit gitleaks config"),
            (ERROR_CHECK_INDEX, ERROR_CHECK_STEP_NAME),
        )
        cases: list[tuple[str, str, tuple[str, ...]]] = [
            ("missing_stop_step", base.replace(stop_block, "", 1), ("steps[0]", STEP_COUNT_FAULT)),
            ("stop_after_checkout", moved_after_checkout,
             ("steps[0]", "steps[1]", step_block_fault(0), step_block_fault(1))),
            ("stop_without_exit_1", base.replace("          exit 1\n", "", 1), ("steps[0]", step_block_fault(0))),
            ("runner_ubuntu_24_04", base.replace("    runs-on: ubuntu-26.04\n", "    runs-on: ubuntu-24.04\n", 1),
             ("runs-on: ubuntu-26.04", "the secrets job header must be exactly")),
        ]
        for index, name in later_names:
            guarded = f"      - name: {name}\n        if: github.event.pull_request.draft != true\n"
            tokens = (f"steps[{index}]",) + (
                ("scan step must hold only",) if index in (5, 6) else (step_block_fault(index),)
            )
            cases.append((f"missing_guard_step_{index}", base.replace(guarded, f"      - name: {name}\n", 1), tokens))
        self._assert_planted_faults(base, branches, cases)

    def test_secrets_workflow_refuses_inverted_or_bypassed_draft_conditions(self) -> None:
        """An inverted `draft != true` stop condition, empty/excess steps or duplicate/commented tokens fail.

        A duplicate `if:` on the trusted scan step also differs from its exact block, so it gives a second fault; a
        change to the draft stop also gives the step-block fault (step block exact)."""
        branches = ["main", "lts-*"]
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        inverted = base.replace(
            DRAFT_STOP_HEADER,
            "      - name: Stop on a draft pull request\n"
            "        if: github.event.pull_request.draft != true\n",
            1,
        )
        self.assertNotEqual(inverted, base)
        inverted_faults = secrets_workflow_faults(inverted, branches)
        self.assertEqual(len(inverted_faults), 2, inverted_faults)
        self.assertEqual(inverted_faults[0], step_block_fault(0))
        self.assertIn("steps[0]", inverted_faults[1])

        dup_stop_if = base.replace("        shell: bash\n", "        if: false\n        shell: bash\n", 1)
        dup_later_if = base.replace(
            "      - name: Scan git history with gitleaks\n"
            "        if: github.event.pull_request.draft != true\n",
            "      - name: Scan git history with gitleaks\n"
            "        if: github.event.pull_request.draft != true\n"
            "        if: always()\n",
            1,
        )
        commented_exit = base.replace("          exit 1\n", "          # exit 1\n", 1)
        stop_token = "steps[0] must be 'Stop on a draft pull request'"
        cases = (
            # A repeated `if:` key is also a workflow layout fault: GitHub refuses a
            # workflow that defines a key twice in one mapping.
            ("dup_stop_if", dup_stop_if, (WORKFLOW_LAYOUT, stop_token, step_block_fault(0))),
            ("dup_later_if", dup_later_if, (WORKFLOW_LAYOUT, "steps[5] must carry", "trusted scan step must hold only")),
            ("commented_exit", commented_exit, (stop_token, step_block_fault(0))),
        )
        self._assert_planted_faults(base, branches, cases)
        self.assertEqual(draft_step_faults([]), ["secrets.yml: missing draft pull request stop step at steps[0]"])
        with self.assertRaises(ValueError):
            draft_step_faults(["      - name: x"] * (MAX_KEYS + 1))

    def test_secrets_workflow_shape_checks_pass_on_the_live_file(self) -> None:
        """The live secrets.yml matches the top-level, job-header and one-job allow-lists, so no shape fault shows."""
        lines = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8").splitlines()
        self.assertEqual(workflow_shape_faults(lines), [])

    def test_secrets_workflow_refuses_settings_in_the_job_header(self) -> None:
        """A key between `timeout-minutes` and `steps:` can skip, soften or redirect the scan, so the header is exact.

        An `if` skips the job (a skipped job counts as passed), continue-on-error hides a failure, defaults moves the
        trusted scan into scan-target/, env and strategy change the runtime; each gives only the header fault."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        anchor = "    timeout-minutes: 10\n"
        plants = {
            "if_key": "    if: github.event.pull_request.draft != true\n",
            "continue_on_error": "    continue-on-error: true\n",
            "defaults": "    defaults:\n      run:\n        working-directory: scan-target\n",
            "env": "    env:\n      GITLEAKS_CONFIG: scan-target/.gitleaks.toml\n",
            "strategy": "    strategy:\n      fail-fast: false\n",
        }
        cases = [
            (label, base.replace(anchor, anchor + plant, 1), [JOB_HEADER_FAULT])
            for label, plant in plants.items()
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_workflow_job_header_allow_list_is_exact(self) -> None:
        """A comment inside the header or a renamed `jobs:` breaks the exact header; the rename also drops a top key."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        anchor = "    timeout-minutes: 10\n"
        cases = [
            ("header_comment", base.replace(anchor, anchor + "    # note\n", 1), [JOB_HEADER_FAULT]),
            ("jobs_renamed", base.replace("\njobs:\n", "\njobs2:\n", 1),
             [*STEPS_UNREAD_FAULTS, TOP_LEVEL_FAULT, JOB_HEADER_FAULT, UNSAFE_CHECKOUT_FAULT]),
        ]
        self._assert_exact_faults(base, cases)
        self.assertEqual(workflow_shape_faults([]), [TOP_LEVEL_FAULT, JOB_HEADER_FAULT])

    def test_secrets_workflow_empty_steps_report_every_step_fault(self) -> None:
        """An empty `steps: []` gives no step block, so every step check faults instead of the reader raising."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        empty = base[:base.index("\n    steps:\n") + 1] + "    steps: []\n"
        self._assert_exact_faults(base, [
            ("empty_steps", empty, ["secrets.yml: holds no pinned uses: line", *STEPS_UNREAD_FAULTS, JOB_HEADER_FAULT]),
        ])

    def test_secrets_workflow_refuses_top_level_defaults_and_env(self) -> None:
        """A top-level `defaults` or `env` changes every job (working directory, config path), so the keys are exact."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        plants = {
            "defaults": "defaults:\n  run:\n    working-directory: scan-target\n\n",
            "env": "env:\n  GITLEAKS_CONFIG: scan-target/.gitleaks.toml\n\n",
        }
        cases = [
            (label, base.replace("\njobs:\n", "\n" + plant + "jobs:\n", 1), [TOP_LEVEL_FAULT])
            for label, plant in plants.items()
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_workflow_refuses_a_second_job(self) -> None:
        """A second job under `jobs:` runs outside the checked steps, so only the secrets job is allowed.

        Its four-space keys follow the steps list, so the tail fault comes with the one-job fault."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        other = "  other:\n    runs-on: ubuntu-26.04\n    steps:\n      - run: echo ok\n"
        mutated = base.rstrip("\n") + "\n\n" + other
        self.assertNotEqual(mutated, base)
        faults = secrets_workflow_faults(mutated, ["main", "lts-*"])
        self.assertIn(ONE_JOB_FAULT, faults)
        self.assertEqual(faults, [ONE_JOB_FAULT, JOB_TAIL_FAULT], faults)

    def test_secrets_workflow_refuses_job_keys_after_the_steps_list(self) -> None:
        """YAML allows job keys after `steps:`, so an `if`, continue-on-error or defaults at the end must fail.

        A comment line before the key does not hide it. Each plant gives only the tail fault; a tab-led key also
        gives the top-level fault, since both checks count only spaces as indentation. A line holding only a tab, or
        a tab before a comment, fails both checks too although YAML reads it as blank (fails closed); a line of
        spaces only is blank."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        tails = {
            "if_key": "    if: false\n",
            "continue_on_error": "    continue-on-error: true\n",
            "defaults": "    defaults:\n      run:\n        working-directory: scan-target\n",
            "comment_then_if": "    # x\n    if: false\n",
        }
        cases = [(label, base.rstrip("\n") + "\n" + tail, [JOB_TAIL_FAULT]) for label, tail in tails.items()]
        # The comment joins the final step block (workflow_steps), so that step's block differs as well.
        cases[-1] = ("comment_then_if", cases[-1][1], [step_block_fault(ERROR_CHECK_INDEX), JOB_TAIL_FAULT])
        unread = [TAB_YAML_FAULT, *STEPS_UNREAD_FAULTS, TOP_LEVEL_FAULT, JOB_TAIL_FAULT, UNSAFE_CHECKOUT_FAULT]
        cases.append(("tab_led_if", base.rstrip("\n") + "\n\tif: false\n", unread))
        cases.append(("tab_only_line", base.rstrip("\n") + "\n\t\n", unread))
        self._assert_exact_faults(base, cases)
        self.assertEqual(job_tail_faults(["    steps:", "      - run: x", "", "      # c", "# top"]), [])
        self.assertEqual(job_tail_faults(["    steps:", "  \tif: false"]), [JOB_TAIL_FAULT])
        self.assertEqual(job_tail_faults(["    steps:", "\t"]), [JOB_TAIL_FAULT])
        self.assertEqual(job_tail_faults(["    steps:", "\t# c"]), [JOB_TAIL_FAULT])
        self.assertEqual(job_tail_faults(["    steps:", "   "]), [])
        self.assertEqual(job_tail_faults(["jobs:"]), [])

    def test_comment_before_a_step_key_does_not_end_the_step_list(self) -> None:
        """A comment at column 4, 2 or 0 after the last step, then continue-on-error, gives the error check block fault.

        A line whose first non-space character is # is a comment at any indentation, so the key after it belongs to
        the final step. A step list that ended at a comment indented less than six spaces (only column 0 allowed)
        lost the key, the exact block check passed, and the job tail check accepts the line at indent 8."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        key = "        continue-on-error: true\n"
        cases = [
            (f"comment_at_column_{column}", base.rstrip("\n") + "\n" + " " * column + "# x\n" + key,
             [step_block_fault(ERROR_CHECK_INDEX)])
            for column in (4, 2, 0)  # bound: three comment columns
        ]
        self._assert_exact_faults(base, cases)
        # The YAML reader takes steps from jobs.<id>.steps, so the fragment carries its job header.
        self.assertEqual(
            workflow_steps(["jobs:", "  a:", "    steps:", "      - run: x", "    # c", "        shell: bash"]),
            ["      - run: x\n    # c\n        shell: bash"],
        )

    def test_secrets_workflow_refuses_keys_added_to_exact_steps(self) -> None:
        """A last key in a checkout, install, scope or error check step (continue-on-error, working-directory,
        timeout) fails.

        The needles of the named checks still match, so only the exact step block catches it (step block exact)."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        keys = ("continue-on-error: true", "working-directory: scan-target", "timeout-minutes: 1")
        cases = [
            (f"step_{index}_{key.split(':')[0]}", base.replace(block, block + f"        {key}\n", 1),
             [step_block_fault(index)])
            for index, _name, block in EXPECTED_STEPS
            if index >= 1
            for key in keys
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_workflow_refuses_a_draft_stop_that_continues_on_error(self) -> None:
        """`continue-on-error` in the draft stop lets a draft run pass unscanned, so the stop block is exact."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        header = DRAFT_STOP_HEADER
        planted = base.replace(header, header + "        continue-on-error: true\n", 1)
        self._assert_exact_faults(base, [("stop_continue_on_error", planted, [step_block_fault(0)])])

    def test_secrets_workflow_refuses_a_scope_command_that_cannot_fail(self) -> None:
        """`|| true` on the scope command and a plain-scalar continuation under its `if:` change its effect."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        guard = "      - name: Check secret exception scope and expiry\n" + STEP_GUARD_LINE + "\n"
        cases = [
            ("or_true", base.replace(SCOPE_STEP_CMD, SCOPE_STEP_CMD + " || true", 1), [step_block_fault(4)]),
            ("if_continuation", base.replace(guard, guard + "          && false\n", 1), [step_block_fault(4)]),
        ]
        self._assert_exact_faults(base, cases)

    def test_secrets_workflow_refuses_an_extra_step_before_the_scan(self) -> None:
        """A step that deletes scan-target/.git before the trusted scan is a step-count fault, not a needle match."""
        base = SECRETS_WORKFLOW_PATH.read_text(encoding="utf-8")
        scan_block = scan_step_block(SCAN_STEP_NAME, SCAN_STEP_CMD)
        extra = "      - name: Tidy\n" + STEP_GUARD_LINE + "\n        shell: bash\n"
        extra += "        run: rm -rf scan-target/.git\n\n"
        planted = base.replace(scan_block, extra + scan_block, 1)
        self._assert_exact_faults(base, [("extra_step", planted, [STEP_COUNT_FAULT])])


if __name__ == "__main__":
    unittest.main()
