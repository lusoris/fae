#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan Git history from the checkout top level with Python 3.11 or newer.

The scanner refuses invocation outside the top level. Before the history walks and after Gitleaks returns,
it refuses shallow history and any entry at Git's resolved info/grafts path, including dangling symlinks.
A shallow boundary or graft path created and removed between checks can escape detection.
The history walks and Gitleaks ignore replace objects and commit-graph files regardless of local Git configuration.
The history walks use --no-color, --diff-merges=separate and --no-show-signature regardless of local Git configuration.
The preflight lists paths with --format=, --name-only and -z over the same revisions and diff filters as
the patch walk. It refuses an unterminated list or a path outside slash-separated ASCII segments made
of letters, digits, dot, underscore and hyphen. The path and attribute walks each refuse output above
8 MiB or past the deadline. The attribute walk also refuses unsafe attributes and excess fields.
The patch walk uses --default-prefix to fix the path prefixes at a/ and b/, --pretty=medium to fix
the commit header format, --no-abbrev-commit to keep the full commit ID, and --date=unix to override
log.date with Unix seconds that go-gitdiff 0.9.1 parses as a signed 64-bit integer.
The header walk refuses Git launch, pipe read or exit failures, a missing pipe, output over 8 MiB,
timeouts, and rendered lines over 16,384 bytes. Between a commit marker and its first blank line,
it accepts only Author: and Commit: fields without an unclosed first angle bracket, Date:, AuthorDate:
and CommitDate: fields with signed 64-bit decimal seconds after optional spaces, and Merge: fields.
Before and after the scan, the scanner refuses excess refs and any of the checkout's named refs or HEAD
that does not peel to a commit. A new ref at an existing commit tip passes within the ref limit.
It refuses Git diagnostics, empty or unterminated tip listings, excess tips, and malformed tip IDs in
either snapshot. It compares distinct commit tips before the attribute walk and after Gitleaks returns.
A ref or tip change reversed before its final check can escape detection.
The scanner refuses tracked or root .gitleaksignore paths before and after the scan.
An ignore file created and removed while Gitleaks runs can escape detection.
No Git child writes to the CI log. Diagnostics use fixed text, Git read labels and exit statuses,
exception class names, validated commit IDs and file modes, counts, limits, and record positions.
Attribute faults identify the line and, for attribute tokens, the token position and name only if Git documents it
in the fixed diagnostic allow-list. Diagnostics print repository attribute and ignore file paths as locators.
The path text is escaped for display and is not redacted.
It refuses a .gitleaks.toml policy that is not a regular file, changes device or inode at open,
exceeds 64 KiB, is invalid, or has expired exceptions.
Where supported, it opens the policy without following symlinks or waiting on a substituted FIFO.
Policy diagnostics report the table, field, index, key position and violated constraint as applicable,
using fixed names and omitting policy text apart from dates and categories matching the description format.
Invalid TOML diagnostics give only a line and column when present at the end of the parser error,
or report an unknown position. They omit the parser's fault text and policy content.
The scanner refuses Gitleaks errors and missing or invalid JSON reports. Exit 0 requires exactly the empty
array followed by one newline. Exit 1 requires a non-empty JSON array ending in exactly one newline, with each
entry an object containing the required Gitleaks 8.30.1 Finding keys and only its documented optional keys.
Each entry must have non-empty RuleID and File strings and a full lowercase hexadecimal Commit object ID.
It relays Gitleaks' commit count, byte count and duration, no-leaks summary, and leak count, and withholds
and counts every other Gitleaks output line.
Gitleaks scans added patch lines. Commit messages and annotated tag messages are outside the scan.
The scan excludes commits reached through submodule gitlinks and files inside archives.

The repository policy extends the Gitleaks 8.30.1 defaults, whose global allow-lists are appended in
config/config.go:487. The global path patterns in config/gitleaks.toml:24–50 skip every matching path before
rule checks in detect/detect.go:302–304. A secret in a matching path passes this scan. The first path pattern
matches any path containing the case-sensitive gitleaks.toml substring, including the root .gitleaks.toml.
The remaining path patterns ignore case because config/utils.go:29 joins them into one alternation and the
image pattern sets the flag for the rest. They cover selected image and font extensions, Word and Excel
documents, and the pdf, bin, socket, vsidx, v2, suo, wsuo, pdb, exe, and gltf extensions. The dll alternative
requires one character between the extension dot and dll. Go matches include paths ending in go.mod, go.sum,
go.work, or go.work.sum, plus vendor/modules.txt and vendor trees for github.com, golang.org/x,
google.golang.org, gopkg.in, istio.io, k8s.io, and sigs.k8s.io. The defaults also cover Gradle and Maven wrapper
scripts, Gradle lockfiles and paths containing verification-metadata.xml, and MavenWrapperDownloader.java
under .mvn/wrapper. JavaScript matches include node_modules and bower_components trees, Deno, npm, pnpm, and
Yarn lockfiles, javascript.json, and selected Angular, Bootstrap, jQuery, jQuery UI, Plotly, and Swagger UI
scripts and source maps. Python matches include Pipfile.lock, poetry.lock, library trees under env, venv, and
virtualenv, versioned Python 2 and 3 library trees, and versioned .dist-info metadata paths. Ruby matches
include vendor/bundle and vendor/ruby trees and .gem files. The list also covers paths containing Database
followed by one character and refactorlog, and paths ending in a .git component.

Under the default OR condition, detect/detect.go:557 drops a finding at any path if a default regex matches
the secret value (the default regex target) or the lowercased secret contains a stopword. The first regex
matches values that start with true, contain false anywhere, or end with null. Its case-insensitive flag
applies to the entire value alternation. The other regexes cover repetitions of a single letter, asterisk,
or period, dollar-prefixed positional parameters and shell variable references with optional braces,
double-brace template expressions, GitHub Actions expressions with env, github, secrets, or vars references,
percent-delimited environment variables, single-character printf-style format specifiers with an optional flag,
brace-delimited placeholders with zero to two digits, at-sign-delimited placeholders, and absolute paths
under /Users and selected Unix directories. The two stopwords are a specific UUID and the full lowercase
English alphabet in order (config/gitleaks.toml:51–69).
"""

import datetime
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Collection
from concurrent.futures import Future
from pathlib import Path
from threading import Thread
from typing import BinaryIO, NamedTuple

IGNORE_NAME = ".gitleaksignore"
# The --all option starts from every ref under refs/ visible in this worktree, its HEAD, and other worktrees' HEADs.
# Only this worktree's per-worktree refs are walked.
# The --full-history option disables history pruning at merges by following every parent.
# The --diff-filter=uxdb option excludes unmerged, unknown, deleted and broken pairs.
# The --no-renames option presents renamed content as added at its new path, where different exceptions apply.
# The --no-textconv and --no-ext-diff options disable external conversion and diff drivers.
# The --root option diffs root commits against the empty tree regardless of log.showRoot.
# The --diff-merges=separate option diffs each merge against every parent regardless of log.diffMerges.
# The --no-color option disables diff colour regardless of color.ui and color.diff.
# The --no-show-signature option keeps signature verification text out of the walks regardless of log.showSignature.
HISTORY_OPTS = ("--full-history", "--all", "--diff-filter=uxdb", "--no-renames", "--no-textconv", "--no-ext-diff",
                "--root", "--diff-merges=separate", "--no-color", "--no-show-signature")
# The --text option forces patches for binary-marked files and files with the -diff attribute.
# The --default-prefix option overrides diff.noprefix, diff.srcPrefix, diff.dstPrefix and diff.mnemonicPrefix.
# The --pretty=medium option overrides format.pretty, and --no-abbrev-commit overrides log.abbrevCommit.
# The --date=unix option overrides log.date with Unix seconds for go-gitdiff 0.9.1's signed 64-bit parser.
LOG_OPTS = (*HISTORY_OPTS, "--text", "--default-prefix", "--pretty=medium", "--no-abbrev-commit", "--date=unix")
SCAN_TIMEOUT_S = 120
CHILD_REAP_TIMEOUT_S = 5
MAX_HISTORY_REFS = 16_384
# go-gitdiff 0.9.1 uses bufio.Scanner's 64 KiB limit in gitdiff/patch_header.go:239 and
# discards the header parse error in gitdiff/parser.go:45, leaving findings without a commit ID.
MAX_HEADER_LINE_BYTES = 16_384
# Gitleaks 8.30.1 writes this exact JSON report when a scan exits successfully without findings.
EMPTY_GITLEAKS_REPORT = b"[]\n"
# Gitleaks 8.30.1 report/finding.go:16–51 encodes these keys, omits Line and may omit Link and Fragment.
GITLEAKS_REQUIRED_KEYS = frozenset({
    "RuleID", "Description", "StartLine", "EndLine", "StartColumn", "EndColumn", "Match", "Secret",
    "File", "SymlinkFile", "Commit", "Entropy", "Author", "Email", "Date", "Message", "Tags", "Fingerprint",
})
GITLEAKS_OPTIONAL_KEYS = frozenset({"Link", "Fragment"})
# Both emitters always include a Kitchen clock: Gitleaks 8.30.1 logging/log.go:13–15 and cmd/root.go:269–272,
# with the latter copying zerolog 1.33.0 log/log.go:14–18. Zerolog console.go:283–334,374–387,397–498
# uses the same colour setting for the clock, level and message.
# Two patterns read these logs and they differ on purpose.
# The relay (GITLEAKS_SUMMARY_LINE) is an allow-list of two shapes only. Plain: a clock, INF or WRN, and a message.
# Coloured: the clock in colour 90, INF in colour 32 or WRN in colour 33, and the message in bold, each closed by
# a reset. Both need the clock and one colour mode throughout, and the message must be one of the four pinned
# summaries. Every other line is withheld and counted, so unknown or private text never reaches the CI log.
# A withheld line does not fail the scan by itself.
# The error refusal (GITLEAKS_ERROR_LINE) is the fail-closed barrier and is deliberately wider than anything
# Gitleaks prints. It runs on the stream with every SGR sequence removed and matches at the start of a line an
# optional clock and one space, then ERR, FTL or PNC (the three levels zerolog names at globals.go:141-149 and
# colours red at globals.go:129-137), then a space, tab, carriage return or the end of the line. A missing
# clock, one-sided colour or mixed colours still count, and the scan then fails whatever status Gitleaks returned.
# A level token other than those three (for example the ??? that zerolog console.go:32,437-447 prints for an
# unknown level) or ERR inside a message is not refused and is only withheld.
# The two differ because a missed shape in the relay costs only an unprinted line, while a missed error shape
# in the refusal lets a failed scan pass, so the relay may stay narrow and the refusal may not shrink with it.
GITLEAKS_CLOCK = rb"(?:1[0-2]|[1-9]):[0-5][0-9](?:AM|PM)"
GITLEAKS_PLAIN_PREFIX = GITLEAKS_CLOCK + rb" "
GITLEAKS_COLOURED_PREFIX = rb"\x1b\[90m" + GITLEAKS_CLOCK + rb"\x1b\[0m "
GITLEAKS_SGR = re.compile(rb"\x1b\[[0-9;]*m")
GITLEAKS_ERROR_LINE = re.compile(rb"(?m)^(?:" + GITLEAKS_CLOCK + rb" )?(?:ERR|FTL|PNC)(?=[ \t\r]|$)")
GITLEAKS_SUMMARY_LINE = re.compile(
    GITLEAKS_PLAIN_PREFIX + rb"(?:(?P<plain_info>INF)|WRN) (?P<plain_message>.*)|"
    + GITLEAKS_COLOURED_PREFIX + rb"\x1b\[(?:32m(?P<coloured_info>INF)|33mWRN)\x1b\[0m "
    + rb"\x1b\[1m(?P<coloured_message>.*)\x1b\[0m"
)
# bytesConvert omits the unit at zero and the fractional part when it rounds to .00.
GITLEAKS_SIZE_FRACTION = rb"(?:\.(?:0[1-9]|[1-9][0-9]))?"
GITLEAKS_SUMMARY_SIZE = (
    rb"(?:0|[1-9][0-9]{0,2} bytes|(?:[1-9][0-9]{0,2}" + GITLEAKS_SIZE_FRACTION + rb"|1000) [KM]B|"
    rb"[1-9][0-9]{0,10}" + GITLEAKS_SIZE_FRACTION + rb" GB)"
)
# FormatDuration rounds to at most two fractional digits per unit, then Go omits trailing zeros.
GITLEAKS_SUMMARY_DURATION = (
    rb"(?:[1-9][0-9]{0,2}ns|[1-9][0-9]{0,2}(?:\.[0-9]?[1-9])?(?:\xc2\xb5s|ms)|"
    rb"0s|(?:[1-5][0-9]|[1-9])(?:\.[0-9]?[1-9])?s|"
    rb"(?:[1-9][0-9]{0,6}h(?:[1-5][0-9]|[0-9])|[1-5][0-9]|[1-9])m"
    rb"(?:[1-5][0-9]|[0-9])(?:\.[0-9]?[1-9])?s)"
)
# Gitleaks 8.30.1 detect/detect.go:262 and cmd/root.go:445,449 print counts with %d.
GITLEAKS_COUNT = rb"(?:0|[1-9][0-9]{0,18})"
GITLEAKS_INFO_SUMMARY = re.compile(
    rb"(?:" + GITLEAKS_COUNT + rb" commits scanned\.|no leaks found|scanned ~" + GITLEAKS_COUNT + rb" bytes \("
    + GITLEAKS_SUMMARY_SIZE + rb"\) in " + GITLEAKS_SUMMARY_DURATION + rb")"
)
GITLEAKS_WARNING_SUMMARY = re.compile(rb"leaks found: " + GITLEAKS_COUNT)
ATTRIBUTE_PATHSPEC = ":(top,glob)**/.gitattributes"
MAX_ATTRIBUTE_FIELDS = 12_288
MAX_HISTORY_OUTPUT_BYTES = 8 * 1024 * 1024
HISTORY_READ_CHUNK_BYTES = 65_536
PATCH_PATH = re.compile(rb"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
MAX_ATTRIBUTE_BLOBS = 256
MAX_ATTRIBUTE_BYTES = 65_536
MAX_ATTRIBUTE_LINES = 1_024
OBJECT_ID = rb"[0-9a-f]{40}(?:[0-9a-f]{24})?"
HEADER_COMMIT_ID = re.compile(rb"commit (" + OBJECT_ID + rb")(?= |$)")
# Drop leading zeros from the integer conversion and bound the remaining input to 19 digits and a sign.
HEADER_UNIX_DATE = re.compile(rb" *([+-]?)0*([0-9]{1,19})")
ATTRIBUTE_DIFF = re.compile(rb"\n?:[0-7]{6} ([0-7]{6}) " + OBJECT_ID + rb" (" + OBJECT_ID + rb") [AMT]")
ATTRIBUTE_WHITESPACE = re.compile(r"[ \t\r]+")
BARE_ATTRIBUTES = frozenset({"text", "binary", "diff", "merge", "export-ignore"})
# Git 2.56.1 gitattributes(5), Reserved builtin_* Attributes, Effects and Using Macro Attributes.
DOCUMENTED_ATTRIBUTE_NAMES = frozenset({
    "builtin_objectmode", "text", "eol", "crlf", "working-tree-encoding", "ident", "filter", "diff", "merge",
    "conflict-marker-size", "whitespace", "export-ignore", "export-subst", "delta", "encoding", "binary",
})
# The allowed text and eol values normalise line endings. Other values that change content are refused.
ATTRIBUTE_VALUES = {"text": ("auto",), "eol": ("lf", "crlf")}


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
MAX_ALLOWLISTS = 64
MAX_POLICY_KEYS = 32
# The policy copy accepts up to 64 KiB, including comments and whitespace.
MAX_POLICY_BYTES = 65_536


class AttributeEntry(NamedTuple):
    commit: str
    path: str
    mode: str
    oid: str


class ScanFault(ValueError):
    """Carry a scanner-built diagnostic for the CI log."""

    def __init__(self, diagnostic: str) -> None:
        """Store the reviewed diagnostic separately from generic exception messages."""
        super().__init__(diagnostic)
        self.diagnostic = diagnostic


def is_rule_id(value: str) -> bool:
    """Return True when value is a non-empty trimmed rule identifier."""
    return bool(value) and value == value.strip()


def is_literal_path(pattern: str) -> bool:
    """Return True when pattern equals '^' + re.escape(literal) + '$' for its own non-empty literal."""
    if len(pattern) < 3 or not pattern.startswith("^") or not pattern.endswith("$"):
        return False
    literal = ESCAPED_CHAR.sub(r"\1", pattern[1:-1])
    return bool(literal) and pattern == f"^{re.escape(literal)}$"


def is_sha256_regex(pattern: str) -> bool:
    """Return True when pattern matches one anchored 64-character lowercase hex sha256 value."""
    return SHA256_REGEX.fullmatch(pattern) is not None


def policy_field(path: str, value: object) -> str:
    """Point to the first entry when a nonempty list is disallowed as the field value."""
    return f"{path}[0]" if isinstance(value, list) and value else path


def string_list_faults(item: dict, index: int, key: str, check, requirement: str) -> list[str]:
    """Return the faults of a required single-entry string list on allowlists[index]."""
    where = f"allowlists[{index}].{key}"
    values = item.get(key)
    if not isinstance(values, list):
        return [f"{where}: must be a single-entry list ({requirement}), got {type(values).__name__}"]
    if len(values) != 1:
        extra = f"{where}[1]" if values else where
        return [f"{extra}: must hold exactly 1 entry ({requirement}), got {len(values)}"]
    entry = values[0]
    if not isinstance(entry, str) or not check(entry):
        return [f"{where}[0]: invalid entry ({requirement})"]
    return []


def description_faults(value: object, index: int, today: datetime.date) -> list[str]:
    """Return the faults of allowlists[index].description against MEL category, interval and expiry."""
    where = policy_field(f"allowlists[{index}].description", value)
    if not isinstance(value, str):
        return [f"{where}: missing or non-string description"]
    match = DESCRIPTION.fullmatch(value)
    if match is None:
        return [f"{where}: must match '<reason> | category: <A-D> | entered: YYYY-MM-DD | expires: YYYY-MM-DD'"]
    try:
        entered = datetime.date.fromisoformat(match["entered"])
        expires = datetime.date.fromisoformat(match["expires"])
    except ValueError:
        return [f"{where}: invalid calendar date"]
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


def unexpected_key_faults(table: dict, where: str, known_keys: Collection[str], constraint: str) -> list[str]:
    """Report unknown keys by one-based position in a size-checked table's parsed order."""
    # Callers cap each table at MAX_POLICY_KEYS entries before checking key positions.
    return [
        f"{where}: unexpected key at position {position}; {constraint}"
        for position, key in enumerate(table, start=1) if key not in known_keys
    ]


def item_faults(item: object, index: int, today: datetime.date) -> list[str]:
    """Return all allow-list faults of allowlists[index]."""
    if not isinstance(item, dict):
        return [f"allowlists[{index}]: expected table, got {type(item).__name__}"]
    if len(item) > MAX_POLICY_KEYS:
        return [f"allowlists[{index}]: {len(item)} keys exceed bound of {MAX_POLICY_KEYS}"]
    allowed_keys = ", ".join(ALLOWED_ITEM_KEYS)
    faults = unexpected_key_faults(item, f"allowlists[{index}]", ALLOWED_ITEM_KEYS, f"allowed keys are {allowed_keys}")
    faults.extend(description_faults(item.get("description"), index, today))
    if item.get("condition") != "AND":
        where = policy_field(f"allowlists[{index}].condition", item.get("condition"))
        faults.append(f"{where}: must be 'AND'")
    faults.extend(string_list_faults(item, index, "targetRules", is_rule_id, "non-empty rule id string"))
    faults.extend(string_list_faults(item, index, "paths", is_literal_path, "anchored re.escape(literal) path"))
    faults.extend(string_list_faults(item, index, "regexes", is_sha256_regex, "anchored 64-hex sha256 value"))
    return faults


def top_level_faults(config: dict) -> list[str]:
    """Return top-level and [extend] faults of a parsed gitleaks configuration."""
    if len(config) > MAX_POLICY_KEYS:
        return [f"config: {len(config)} keys exceed bound of {MAX_POLICY_KEYS}"]
    faults: list[str] = []
    if "allowlist" in config:
        where = policy_field("allowlist", config["allowlist"])
        faults.append(f"{where}: legacy singular [allowlist] table is forbidden; use [[allowlists]]")
    faults.extend(unexpected_key_faults(config, "top level", ALLOWED_TOP_KEYS | {"allowlist"},
                                       "allowed keys are title, extend, allowlists"))
    if "title" in config and not isinstance(config["title"], str):
        faults.append(f"{policy_field('title', config['title'])}: must be a string")
    extend = config.get("extend")
    if not isinstance(extend, dict):
        where = policy_field("extend", extend)
        faults.append(f"{where}.useDefault: [extend] table with useDefault = true is required")
    elif len(extend) > MAX_POLICY_KEYS:
        faults.append(f"extend: {len(extend)} keys exceed bound of {MAX_POLICY_KEYS}")
    else:
        if extend.get("useDefault") is not True:
            where = policy_field("extend.useDefault", extend.get("useDefault"))
            faults.append(f"{where}: must be true")
        faults.extend(unexpected_key_faults(extend, "[extend]", {"useDefault"}, "only useDefault is permitted"))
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
        # The loop visits at most MAX_ALLOWLISTS exceptions.
        for index, item in enumerate(allowlists):
            faults.extend(item_faults(item, index, today))
    return faults


def first_gitleaksignore(tracked_paths: list[str]) -> str | None:
    """Return the first tracked Git path whose final component is .gitleaksignore."""
    # The loop visits at most len(tracked_paths) paths.
    for path in tracked_paths:
        if path.rpartition("/")[2] == IGNORE_NAME:
            return path
    return None


def git_exit_fault(label: str, status: int) -> ScanFault:
    """Build a Git exit diagnostic from a fixed read label and the child status."""
    return ScanFault(f"Git {label} exited with code {status}.")


def run_git(
    args: list[str], cwd: Path, env: dict[str, str], label: str, *,
    input_bytes: bytes | None = None, discard_output: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    """Keep both Git streams off the CI log and report nonzero exits by read label and status."""
    stream = subprocess.DEVNULL if discard_output else subprocess.PIPE
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, env=env, stdout=stream, stderr=stream,
            input=input_bytes, timeout=SCAN_TIMEOUT_S, check=True,
        )
    except subprocess.CalledProcessError as error:
        raise git_exit_fault(label, error.returncode) from None


def refused_ignore_path(cwd: Path, env: dict[str, str]) -> str | None:
    """Read the Git index and return the first forbidden ignore path in it or at the root."""
    listed = run_git(["ls-files", "--cached", "-z"], cwd, env, "index read")
    tracked_ignore = first_gitleaksignore(os.fsdecode(listed.stdout).split("\0"))
    if tracked_ignore is not None:
        return tracked_ignore
    try:
        (cwd / IGNORE_NAME).lstat()
    except FileNotFoundError:
        return None
    return IGNORE_NAME


def refuse_gitleaksignore(cwd: Path, env: dict[str, str]) -> bool:
    """Report whether the index or checkout root contains an ignore path and name the first one found."""
    ignore_path = refused_ignore_path(cwd, env)
    if ignore_path is None:
        return False
    print(f"::error::Forbidden gitleaks ignore path {ignore_path!r}. Use .gitleaks.toml for exceptions.")
    return True


def attribute_name_if_refused(token: str) -> str | None:
    """Return the attribute name when its spelling or state is outside the allow-list."""
    marked = token.startswith(("-", "!"))
    name, equals, value = (token[1:] if marked else token).partition("=")
    if re.fullmatch(r"linguist-[a-zA-Z0-9_.-]*", name) and not (marked and equals):
        return None
    if not equals and not token.startswith("!") and name in BARE_ATTRIBUTES:
        return None
    if not marked and equals and value in ATTRIBUTE_VALUES.get(name, ()):
        return None
    return name


def attribute_faults(text: str) -> list[str]:
    """Return faults by line and token position, naming only attributes in the documentation allow-list."""
    lines = text.removeprefix("\ufeff").removesuffix("\n").split("\n", MAX_ATTRIBUTE_LINES)
    if len(lines) > MAX_ATTRIBUTE_LINES:
        return [f"attribute file exceeds {MAX_ATTRIBUTE_LINES} lines"]
    faults = []
    # The loop visits at most MAX_ATTRIBUTE_LINES lines.
    for number, line in enumerate(lines, start=1):
        line = line.strip(" \t\r")
        if not line or line.startswith("#"):
            continue
        if line.startswith('"'):
            faults.append(f"line {number}: forbidden quoted pattern")
            continue
        if line.startswith("[attr]"):
            faults.append(f"line {number}: forbidden [attr] macro")
            continue
        _, *tokens = ATTRIBUTE_WHITESPACE.split(line)
        if not tokens:
            faults.append(f"line {number}: pattern has no attribute tokens")
        # The loop visits at most len(line) tokens.
        for position, token in enumerate(tokens, start=1):
            name = attribute_name_if_refused(token)
            if name is None:
                continue
            if name in DOCUMENTED_ATTRIBUTE_NAMES:
                documented_name = name
                fault = f"forbidden attribute {documented_name!r}"
            else:
                fault = "forbidden unlisted attribute"
            faults.append(f"line {number}, token {position}: {fault}")
    return faults


def history_attribute_entries(cwd: Path, env: dict[str, str]) -> list[AttributeEntry]:
    """Parse bounded raw Git history into attribute changes with their commits and tree modes."""
    # The raw log includes the full commit hash so each fault can name its commit.
    args = [
        "git", "log", *HISTORY_OPTS, "--no-abbrev", "--raw", "-z", "--format=%H", "--ignore-submodules=none",
        "--", ATTRIBUTE_PATHSPEC,
    ]
    # The read enforces a byte limit and a deadline before the field limit is checked.
    fields = bounded_git_history(args, cwd, env, "attribute history").split(b"\0", MAX_ATTRIBUTE_FIELDS + 1)
    if fields[-1] or len(fields) - 1 > MAX_ATTRIBUTE_FIELDS:
        raise ScanFault(f"attribute history is unterminated or exceeds {MAX_ATTRIBUTE_FIELDS} NUL-separated fields")
    entries = {}
    commit = None
    remaining = iter(fields[:-1])
    # The loop consumes at most MAX_ATTRIBUTE_FIELDS fields, including paths read with next().
    for field in remaining:
        if re.fullmatch(OBJECT_ID, field):
            commit = field.decode("ascii")
            continue
        match = ATTRIBUTE_DIFF.fullmatch(field)
        if match is None or commit is None:
            raise ScanFault("unexpected Git raw attribute history record")
        path = os.fsdecode(next(remaining, b""))
        if path.rpartition("/")[2] != ".gitattributes":
            raise ScanFault("unexpected path in Git raw attribute history")
        mode, oid = match.groups()
        entry = AttributeEntry(commit, path, mode.decode("ascii"), oid.decode("ascii"))
        entries[entry] = None
    return list(entries)


def read_git_history(stream: BinaryIO, result: Future[bytearray], label: str) -> None:
    """Read bounded chunks through EOF and deliver the bytes or a read or size error."""
    output = bytearray()
    try:
        # At most MAX_HISTORY_OUTPUT_BYTES + 1 reads reach EOF or overflow because each read makes progress.
        for _ in range(MAX_HISTORY_OUTPUT_BYTES + 1):
            remaining = MAX_HISTORY_OUTPUT_BYTES - len(output)
            chunk = stream.read(min(HISTORY_READ_CHUNK_BYTES, remaining + 1))
            if len(output) + len(chunk) > MAX_HISTORY_OUTPUT_BYTES:
                raise ScanFault(f"{label} exceeds {MAX_HISTORY_OUTPUT_BYTES} bytes")
            if not chunk:
                break
            output.extend(chunk)
    except (OSError, ValueError) as error:
        result.set_exception(error)
    else:
        result.set_result(output)


def bounded_git_history(args: list[str], cwd: Path, env: dict[str, str], label: str) -> bytes:
    """Read Git history through EOF and exit, killing and reaping a live child on excess bytes or time."""
    deadline = time.monotonic() + SCAN_TIMEOUT_S
    child = subprocess.Popen(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    stream = child.stdout
    try:
        if stream is None:
            raise ScanFault(f"Git {label} pipe is missing")
        result: Future[bytearray] = Future()
        # One reader keeps the deadline enforceable while reading from a pipe on any platform.
        reader = Thread(target=read_git_history, args=(stream, result, label), daemon=True)
        reader.start()
        output = result.result(timeout=max(0, deadline - time.monotonic()))
        status = child.wait(timeout=max(0, deadline - time.monotonic()))
        if time.monotonic() >= deadline:
            raise TimeoutError
        if status:
            raise git_exit_fault(label, status)
        return bytes(output)
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        raise ScanFault(f"{label} exceeded the {SCAN_TIMEOUT_S:g}-second deadline") from error
    finally:
        try:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=CHILD_REAP_TIMEOUT_S)
        finally:
            if stream is not None:
                stream.close()


def read_attribute_faults(oid: str, cwd: Path, env: dict[str, str]) -> list[str]:
    """Read an attribute blob without Git's checkout transformations."""
    size = run_git(["cat-file", "-s", oid], cwd, env, "attribute blob size read")
    if int(size.stdout) > MAX_ATTRIBUTE_BYTES:
        return [f"attribute blob exceeds {MAX_ATTRIBUTE_BYTES} bytes"]
    blob = run_git(["cat-file", "blob", oid], cwd, env, "attribute blob read")
    return attribute_faults(blob.stdout.decode("utf-8", errors="surrogateescape"))


def refuse_history_attributes(cwd: Path, env: dict[str, str]) -> bool:
    """Print every attribute fault and indicate whether to refuse the history scan."""
    by_oid: dict[str, list[str]] = {}
    refused = False
    # The loop visits at most MAX_ATTRIBUTE_FIELDS history entries.
    for commit, path, mode, oid in history_attribute_entries(cwd, env):
        if mode not in {"100644", "100755"}:
            faults = [f"forbidden attribute file mode {mode}"]
        elif oid in by_oid:
            faults = by_oid[oid]
        elif len(by_oid) >= MAX_ATTRIBUTE_BLOBS:
            print(f"::error::{commit} {path!r}: history exceeds the attribute blob limit ({MAX_ATTRIBUTE_BLOBS})")
            return True
        else:
            try:
                faults = read_attribute_faults(oid, cwd, env)
            except ScanFault as error:
                faults = [error.diagnostic]
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                faults = [f"cannot read attribute blob: {type(error).__name__}"]
            by_oid[oid] = faults
        # The loop visits at most one fault per byte in a bounded blob, or one read or mode fault.
        for fault in faults:
            print(f"::error::{commit} {path!r}: {fault}")
            refused = True
    return refused


def gitleaks_args(binary: str, config: str, report: str) -> list[str]:
    """Request redacted JSON, ignore inline suppressions and use the pinned Git text-patch options."""
    return [
        binary,
        "git",
        "--config",
        config,
        "--redact",
        "--exit-code",
        "1",
        "--no-banner",
        "--ignore-gitleaks-allow",
        "--report-format",
        "json",
        "--report-path",
        report,
        "--log-opts=" + " ".join(LOG_OPTS),
        ".",
    ]


def shallow_repository(cwd: Path, env: dict[str, str]) -> bool:
    """Ask Git whether this checkout has shallow history."""
    result = run_git(["rev-parse", "--is-shallow-repository"], cwd, env, "shallow status read")
    state = result.stdout.strip()
    if state not in (b"true", b"false"):
        raise ScanFault("unexpected Git shallow repository status")
    return state == b"true"


def refuse_shallow_repository(cwd: Path, env: dict[str, str]) -> bool:
    """Report and refuse a checkout Git identifies as shallow, propagating errors from the check."""
    if not shallow_repository(cwd, env):
        return False
    print("::error::Secret history scan requires a full clone. This is a shallow clone.")
    return True


def require_no_grafts(cwd: Path, env: dict[str, str]) -> None:
    """Refuse Git path lookup errors, malformed output, or any entry at the resolved graft path.

    Resolve a relative path from the checkout root and inspect the entry without following symlinks.
    An entry created and removed between checks can escape detection.
    """
    result = run_git(["rev-parse", "--git-path", "info/grafts"], cwd, env, "grafts path lookup")
    path = result.stdout.removesuffix(b"\n")
    if result.stderr or not path or not result.stdout.endswith(b"\n") or b"\0" in path:
        raise ScanFault("Git could not resolve the grafts path cleanly")
    try:
        os.lstat(cwd / os.fsdecode(path))
    except FileNotFoundError:
        return
    raise ScanFault("Git grafts path info/grafts exists")


def require_checkout_root(cwd: Path, env: dict[str, str]) -> None:
    """Refuse a scan when the resolved working directory differs from Git's checkout top level."""
    result = run_git(["rev-parse", "--show-toplevel"], cwd, env, "checkout root lookup")
    root = Path(os.fsdecode(result.stdout.removesuffix(b"\n")))
    if not root.is_absolute() or cwd.resolve() != root.resolve():
        raise ScanFault("run the secret history scan from the Git checkout top level")


def require_commit_refs(cwd: Path, env: dict[str, str]) -> None:
    """Check the refs listed in this worktree plus its HEAD.

    Refuse excess refs, Git diagnostics and refs that fail to peel to a commit, naming their position with HEAD first.
    """
    listed = run_git(
        ["for-each-ref", f"--count={MAX_HISTORY_REFS}", "--format=%(refname)"],
        cwd, env, "ref enumeration",
    )
    if listed.stderr:
        raise ScanFault("Git could not enumerate all refs cleanly")
    refs = [b"HEAD", *listed.stdout.splitlines()]
    if len(refs) > MAX_HISTORY_REFS:
        raise ScanFault(f"history exceeds the ref limit ({MAX_HISTORY_REFS} including HEAD)")
    # The comprehension sends at most MAX_HISTORY_REFS fully peeled ref queries.
    queries = b"".join(ref + b"^{}\n" for ref in refs)
    checked = run_git(
        ["cat-file", "--batch-check=%(objecttype)"], cwd, env, "ref peel", input_bytes=queries,
    )
    types = checked.stdout.splitlines()
    if len(types) != len(refs):
        raise ScanFault("Git returned the wrong number of peeled ref types")
    # The loop checks at most MAX_HISTORY_REFS peeled object types.
    for position, object_type in enumerate(types, start=1):
        if object_type != b"commit":
            raise ScanFault(f"ref at position {position} does not peel to a commit")
    if checked.stderr:
        raise ScanFault("Git could not peel all refs cleanly")


def history_tips(cwd: Path, env: dict[str, str]) -> tuple[bytes, ...]:
    """Return sorted unique Git log start tips from a nonempty, newline-terminated listing.

    Refuse Git diagnostics, excess records and malformed object IDs.
    """
    # One extra record detects overflow. Git walks ancestors if --max-count comes after --no-walk.
    listed = run_git(
        ["log", "--all", f"--max-count={MAX_HISTORY_REFS + 1}", "--no-walk=unsorted", "--format=%H",
         "--no-show-signature", "--"],
        cwd, env, "history tip enumeration",
    )
    if listed.stderr:
        raise ScanFault("Git could not enumerate history tips cleanly")
    if not listed.stdout.endswith(b"\n"):
        raise ScanFault("unexpected Git history tip record")
    tips = listed.stdout.splitlines()
    if len(tips) > MAX_HISTORY_REFS:
        raise ScanFault(f"history tip snapshot exceeds the limit ({MAX_HISTORY_REFS})")
    # The check visits at most MAX_HISTORY_REFS records.
    if any(re.fullmatch(OBJECT_ID, tip) is None for tip in tips):
        raise ScanFault("unexpected Git history tip record")
    return tuple(sorted(set(tips)))


def require_unchanged_history_tips(cwd: Path, env: dict[str, str], before: tuple[bytes, ...]) -> None:
    """Refuse differences between the snapshots and report added and removed tip counts.

    A tip change reversed between the two snapshots can escape detection.
    """
    after = history_tips(cwd, env)
    if before != after:
        added = len(set(after).difference(before))
        removed = len(set(before).difference(after))
        raise ScanFault(f"history tips changed during scan ({added} added, {removed} removed)")


def verify_git_history(cwd: Path, env: dict[str, str]) -> None:
    """Require Git to finish producing the same patches that gitleaks reads."""
    run_git(["log", "-p", "-U0", *LOG_OPTS], cwd, env, "history replay", discard_output=True)


def is_supported_commit_field(line: bytes) -> bool:
    """Allow Merge fields and identity and Unix date fields within go-gitdiff's parse limits."""
    field, colon, value = line.partition(b":")
    if not colon:
        return False
    if field in (b"Author", b"Commit"):
        _, opening, email = value.partition(b"<")
        return not opening or b">" in email
    if field in (b"Date", b"AuthorDate", b"CommitDate"):
        match = HEADER_UNIX_DATE.fullmatch(value)
        return match is not None and -(1 << 63) <= int(match[1] + match[2]) < (1 << 63)
    return field == b"Merge"


def require_commit_headers(cwd: Path, env: dict[str, str]) -> None:
    """Bound the walk and line lengths, then check fields before the first blank line of each header."""
    args = ["git", "log", *LOG_OPTS, "--no-patch"]
    headers = bounded_git_history(args, cwd, env, "commit header history")
    commit = None
    in_fields = False
    # Each line consumes at least one byte, so the loop visits at most MAX_HISTORY_OUTPUT_BYTES lines.
    for raw in io.BytesIO(headers):
        line = raw.removesuffix(b"\n")
        starts_header = not in_fields and line.startswith(b"commit ")
        if starts_header:
            commit = HEADER_COMMIT_ID.match(line)
            in_fields = True
        if len(line) > MAX_HEADER_LINE_BYTES:
            fault = f"Git commit header line exceeds {MAX_HEADER_LINE_BYTES} bytes"
        elif not line:
            in_fields = False
            continue
        elif in_fields and not starts_header and not is_supported_commit_field(line):
            fault = "Unsupported Git commit header field"
        else:
            continue
        location = f" in commit {commit[1].decode('ascii')}" if commit else ""
        raise ScanFault(f"{fault}{location}.")


def require_patch_paths(cwd: Path, env: dict[str, str]) -> None:
    """Refuse unterminated history or name the position of a patch path outside the ASCII allow-list."""
    args = ["git", "log", *HISTORY_OPTS, "--format=", "--name-only", "-z"]
    fields = bounded_git_history(args, cwd, env, "patch path history").split(b"\0")
    if fields[-1]:
        raise ScanFault("Git patch path history is not NUL-terminated")
    # Each path consumes at least its NUL separator, so the loop visits at most MAX_HISTORY_OUTPUT_BYTES fields.
    for position, path in enumerate(fields[:-1], start=1):
        if PATCH_PATH.fullmatch(path) is None:
            raise ScanFault(f"unsupported Git patch path at position {position}")


def open_policy_readonly(path: str, flags: int) -> int:
    """Open for reading and use nonblocking and no-follow flags where available against path swaps."""
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))


def read_policy(path: Path) -> bytes:
    """Read a regular policy with matching device and inode, refusing content over the byte limit."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ScanFault(".gitleaks.toml policy must be a regular file")
    with open(path, "rb", opener=open_policy_readonly) as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise ScanFault(".gitleaks.toml policy changed while opening")
        # One extra byte distinguishes a file at the limit from a larger one.
        policy = source.read(MAX_POLICY_BYTES + 1)
    if len(policy) > MAX_POLICY_BYTES:
        raise ScanFault(f".gitleaks.toml policy exceeds {MAX_POLICY_BYTES} bytes")
    return policy


def copied_policy_faults(policy: bytes) -> list[str]:
    """Return current allow-list faults or a fixed diagnostic for an exception.

    A TOML parse error ending in a line and column contributes only those numbers.
    Other decoding or validation errors report an unknown position.
    """
    try:
        return allowlist_faults(tomllib.loads(policy.decode("utf-8")), datetime.date.today())
    except tomllib.TOMLDecodeError as error:
        match = re.search(r"\(at line ([0-9]+), column ([0-9]+)\)\Z", str(error))
        position = f"line {match[1]}, column {match[2]}" if match else "position unknown"
        return [f"policy is not valid TOML ({position})"]
    except (ValueError, OverflowError, RecursionError):
        return ["policy could not be decoded or validated (position unknown)"]


def reject_non_json_number(_value: str) -> None:
    """Reject NaN and infinity tokens that Python's JSON decoder accepts by default."""
    raise ValueError("invalid JSON number")


def is_gitleaks_summary(line: bytes) -> bool:
    """Match the four pinned summaries with a mandatory clock and one colour mode throughout."""
    match = GITLEAKS_SUMMARY_LINE.fullmatch(line)
    if match is None:
        return False
    message = match["plain_message"] if match["plain_message"] is not None else match["coloured_message"]
    summary = GITLEAKS_INFO_SUMMARY if match["plain_info"] or match["coloured_info"] else GITLEAKS_WARNING_SUMMARY
    return summary.fullmatch(message) is not None


def has_gitleaks_error_line(stream: bytes) -> bool:
    """Return True when any line, once SGR sequences are removed, starts with an optional clock and ERR, FTL or PNC."""
    return GITLEAKS_ERROR_LINE.search(GITLEAKS_SGR.sub(b"", stream)) is not None


def relay_gitleaks_summaries(result: subprocess.CompletedProcess[bytes]) -> None:
    """Relay summaries on their original streams and print one combined count of withheld lines if any."""
    withheld = 0
    # The loop visits the two captured streams.
    for stream, target in ((result.stdout, sys.stdout), (result.stderr, sys.stderr)):
        # LF delimits log records, so the loop visits at most len(stream) lines.
        for line in io.BytesIO(stream):
            if is_gitleaks_summary(line.removesuffix(b"\r\n").removesuffix(b"\n")):
                target.buffer.write(line if line.endswith(b"\n") else line + b"\n")
            else:
                withheld += 1
    if withheld:
        print(f"Gitleaks output lines withheld: {withheld}.")


def valid_finding(finding: object) -> bool:
    """Check the pinned finding key set, nonempty RuleID and File strings, and full Commit object ID."""
    if not isinstance(finding, dict):
        return False
    if not GITLEAKS_REQUIRED_KEYS <= finding.keys() <= GITLEAKS_REQUIRED_KEYS | GITLEAKS_OPTIONAL_KEYS:
        return False
    rule, file, commit = finding.get("RuleID"), finding.get("File"), finding.get("Commit")
    return (
        isinstance(rule, str) and bool(rule)
        and isinstance(file, str) and bool(file)
        and isinstance(commit, str) and re.fullmatch(OBJECT_ID, commit.encode("ascii", errors="replace")) is not None
    )


def refuse_findings_report(raw: bytes, findings: object) -> bool:
    """Refuse an invalid findings array and report at most the first invalid entry's index."""
    if not isinstance(findings, list) or not findings:
        print("::error::Gitleaks exit code 1 requires a non-empty JSON list of findings.")
        return True
    if raw[len(raw.rstrip()):] != b"\n":
        print("::error::Gitleaks findings report must end with exactly one newline.")
        return True
    # The loop checks at most len(findings) report entries.
    for index, finding in enumerate(findings):
        if not valid_finding(finding):
            print(f"::error::Gitleaks report has an invalid finding at index {index}.")
            return True
    return False


def gitleaks_report_exit(result: subprocess.CompletedProcess[bytes], path: Path) -> int:
    """Relay only Gitleaks summaries and refuse error-level lines in any colour shape, bad exits and bad reports."""
    relay_gitleaks_summaries(result)
    if has_gitleaks_error_line(result.stdout) or has_gitleaks_error_line(result.stderr):
        print("::error::Gitleaks logged an error while scanning history.")
        return 1
    if result.returncode not in (0, 1):
        print(f"::error::Gitleaks exited with code {result.returncode}.")
        return 1
    try:
        raw = path.read_bytes()
    except OSError:
        print("::error::Gitleaks wrote no readable JSON report.")
        return 1
    try:
        findings = json.loads(raw, parse_constant=reject_non_json_number)
    except (ValueError, RecursionError):
        print("::error::Gitleaks report is invalid JSON.")
        return 1
    if result.returncode == 0 and raw != EMPTY_GITLEAKS_REPORT:
        print("::error::Gitleaks exit code 0 requires the pinned empty JSON report.")
        return 1
    if result.returncode == 1 and refuse_findings_report(raw, findings):
        return 1
    return result.returncode


def run_gitleaks(cwd: Path, env: dict[str, str]) -> int:
    """Validate an exact external policy copy, run Gitleaks, and check its diagnostics and JSON report.

    Policy reads and copy writes report a fixed fault on OS errors.
    """
    checkout = cwd.resolve()
    temp_parent = Path(tempfile.gettempdir()).resolve()
    if temp_parent.is_relative_to(checkout):
        temp_parent = checkout.parent
        if temp_parent == checkout:
            raise ScanFault("Cannot place the gitleaks config copy outside the checkout.")
    # Gitleaks 8.30.1 sets the config path in cmd/root.go:274–282 and skips a fragment at that exact path
    # in detect/detect.go:293–298. The external absolute path cannot match a repository-relative Git path.
    with tempfile.TemporaryDirectory(dir=temp_parent) as temporary:
        config_copy = Path(temporary) / ".gitleaks.toml"
        report = Path(temporary) / "report.json"
        try:
            policy = read_policy(cwd / ".gitleaks.toml")
        except OSError:
            raise ScanFault(".gitleaks.toml policy could not be read") from None
        try:
            config_copy.write_bytes(policy)
        except OSError:
            raise ScanFault(".gitleaks.toml policy copy could not be written") from None
        faults = copied_policy_faults(policy)
        if faults:
            message = re.sub(r"[\r\n]", " ", " | ".join(faults))
            print(f"::error::.gitleaks.toml policy refused: {message}")
            return 1
        result = subprocess.run(
            gitleaks_args("gitleaks", str(config_copy), str(report)),
            cwd=cwd, env=env, capture_output=True, timeout=SCAN_TIMEOUT_S, check=False,
        )
        return gitleaks_report_exit(result, report)


def final_history_status(cwd: Path, env: dict[str, str], before: tuple[bytes, ...], status: int) -> int:
    """Recheck ignore paths, shallow history, grafts and commit refs, then compare the distinct tip sets.

    A change reversed before its final check can escape detection.
    """
    if refuse_gitleaksignore(cwd, env) or refuse_shallow_repository(cwd, env):
        return 1
    require_no_grafts(cwd, env)
    require_commit_refs(cwd, env)
    require_unchanged_history_tips(cwd, env, before)
    return status


def main() -> int:
    """Preflight the checkout, history and policy, then recheck history inputs after Gitleaks returns."""
    # The comprehension examines at most len(os.environ) inherited entries.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1")
    # Force Git to read parents from commit objects even when local configuration enables commit-graph reads.
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.commitGraph", GIT_CONFIG_VALUE_0="false")
    # Git prints messages in English so gitleaks 8.30.1 can match them.
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    try:
        cwd = Path.cwd()
        require_checkout_root(cwd, env)
        if refuse_gitleaksignore(cwd, env) or refuse_shallow_repository(cwd, env):
            return 1
        require_no_grafts(cwd, env)
        require_commit_refs(cwd, env)
        before = history_tips(cwd, env)
        if refuse_history_attributes(cwd, env):
            return 1
        require_commit_headers(cwd, env)
        verify_git_history(cwd, env)
        require_patch_paths(cwd, env)
        status = run_gitleaks(cwd, env)
        return final_history_status(cwd, env, before, status)
    except ScanFault as error:
        print("::error::Secret history scan failed:", error.diagnostic)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::Secret history scan failed: {type(error).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
