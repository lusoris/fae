#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Refuse unsafe history attributes and tracked or root .gitleaksignore paths before scanning.

Use .gitleaks.toml for finding exemptions.
The scan walks every local ref and HEAD.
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

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

IGNORE_NAME = ".gitleaksignore"
# The --all option starts from every local ref and HEAD.
# The --full-history option disables history pruning at merges by following every parent.
# The --diff-filter=uxdb option excludes unmerged, unknown, deleted and broken pairs.
# The --no-renames option presents renamed content as added at its new path, where different exceptions apply.
# The --no-textconv and --no-ext-diff options disable external conversion and diff drivers.
# The --root option diffs root commits against the empty tree regardless of log.showRoot.
# The -m option diffs merge commits against each parent.
HISTORY_OPTS = ("--full-history", "--all", "--diff-filter=uxdb", "--no-renames", "--no-textconv", "--no-ext-diff",
                "--root", "-m")
# The --text option forces patches for binary-marked files and files with the -diff attribute.
LOG_OPTS = (*HISTORY_OPTS, "--text")
SCAN_TIMEOUT_S = 120
# Gitleaks 8.30.1 can prefix the level with a clock time and colour both fields.
GITLEAKS_ERROR_LINE = re.compile(
    rb"(?m)^(?:(?:\x1b\[90m)?[0-9]{1,2}:[0-9]{2}(?:AM|PM)(?:\x1b\[0m)? )?"
    rb"(?:ERR|\x1b\[31mERR\x1b\[0m)(?=[ \t\r]|$)"
)
ATTRIBUTE_PATHSPEC = ":(top,glob)**/.gitattributes"
MAX_ATTRIBUTE_FIELDS = 12_288
MAX_ATTRIBUTE_BLOBS = 256
MAX_ATTRIBUTE_BYTES = 65_536
MAX_ATTRIBUTE_LINES = 1_024
OBJECT_ID = rb"[0-9a-f]{40}(?:[0-9a-f]{24})?"
ATTRIBUTE_DIFF = re.compile(rb"\n?:[0-7]{6} ([0-7]{6}) " + OBJECT_ID + rb" (" + OBJECT_ID + rb") [AMT]")
ATTRIBUTE_WHITESPACE = re.compile(r"[ \t\r]+")
BARE_ATTRIBUTES = frozenset({"text", "binary", "diff", "merge", "export-ignore"})
# The allowed text and eol values normalise line endings. Other values that change content are refused.
ATTRIBUTE_VALUES = {"text": ("auto",), "eol": ("lf", "crlf")}


class AttributeEntry(NamedTuple):
    commit: str
    path: str
    mode: str
    oid: str


def first_gitleaksignore(tracked_paths: list[str]) -> str | None:
    """Return the first tracked Git path whose final component is .gitleaksignore."""
    # The loop visits at most len(tracked_paths) paths.
    for path in tracked_paths:
        if path.rpartition("/")[2] == IGNORE_NAME:
            return path
    return None


def refused_ignore_path(cwd: Path, env: dict[str, str]) -> str | None:
    """Read the Git index and return the first forbidden ignore path in it or at the root."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "-z"],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=SCAN_TIMEOUT_S,
        check=True,
    )
    tracked_ignore = first_gitleaksignore(os.fsdecode(listed.stdout).split("\0"))
    if tracked_ignore is not None:
        return tracked_ignore
    try:
        (cwd / IGNORE_NAME).lstat()
    except FileNotFoundError:
        return None
    return IGNORE_NAME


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
    """Return the line-numbered faults in one .gitattributes blob."""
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
        for token in tokens:
            name = attribute_name_if_refused(token)
            if name is not None:
                faults.append(f"line {number}: forbidden attribute {name!r}")
    return faults


def history_attribute_entries(cwd: Path, env: dict[str, str]) -> list[AttributeEntry]:
    """List the new side of every attribute change, retaining its commit and tree mode."""
    # The raw log includes the full commit hash so each fault can name its commit.
    listed = subprocess.run(
        [
            "git", "log", *HISTORY_OPTS, "--no-abbrev", "--raw", "-z", "--format=%H", "--ignore-submodules=none",
            "--", ATTRIBUTE_PATHSPEC,
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=SCAN_TIMEOUT_S,
        check=True,
    )
    # The timeout limits the Git read. The field count limits parsing after the read finishes.
    fields = listed.stdout.split(b"\0", MAX_ATTRIBUTE_FIELDS + 1)
    if fields[-1] or len(fields) - 1 > MAX_ATTRIBUTE_FIELDS:
        raise ValueError(f"attribute history is unterminated or exceeds {MAX_ATTRIBUTE_FIELDS} NUL-separated fields")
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
            raise ValueError("unexpected Git raw attribute history record")
        path = os.fsdecode(next(remaining, b""))
        if path.rpartition("/")[2] != ".gitattributes":
            raise ValueError("unexpected path in Git raw attribute history")
        mode, oid = match.groups()
        entry = AttributeEntry(commit, path, mode.decode("ascii"), oid.decode("ascii"))
        entries[entry] = None
    return list(entries)


def read_attribute_faults(oid: str, cwd: Path, env: dict[str, str]) -> list[str]:
    """Read an attribute blob without Git's checkout transformations."""
    size = subprocess.run(
        ["git", "cat-file", "-s", oid], cwd=cwd, env=env, capture_output=True, timeout=SCAN_TIMEOUT_S, check=True,
    )
    if int(size.stdout) > MAX_ATTRIBUTE_BYTES:
        return [f"attribute blob exceeds {MAX_ATTRIBUTE_BYTES} bytes"]
    blob = subprocess.run(
        ["git", "cat-file", "blob", oid], cwd=cwd, env=env, capture_output=True, timeout=SCAN_TIMEOUT_S, check=True,
    )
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
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                faults = [f"cannot read attribute blob: {error}"]
            by_oid[oid] = faults
        # The loop visits at most one fault per byte in a bounded blob, or one read or mode fault.
        for fault in faults:
            print(f"::error::{commit} {path!r}: {fault}")
            refused = True
    return refused


def gitleaks_args(binary: str, config: str) -> list[str]:
    """Build the redacted history scan with inline suppressions disabled and Git patches forced to text."""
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
        "--log-opts=" + " ".join(LOG_OPTS),
        ".",
    ]


def shallow_repository(cwd: Path, env: dict[str, str]) -> bool:
    """Ask Git whether this checkout has shallow history."""
    result = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"],
        cwd=cwd, env=env, capture_output=True, timeout=SCAN_TIMEOUT_S, check=True,
    )
    state = result.stdout.strip()
    if state not in (b"true", b"false"):
        raise ValueError("unexpected Git shallow repository status")
    return state == b"true"


def verify_git_history(cwd: Path, env: dict[str, str]) -> None:
    """Require Git to finish producing the same patches that gitleaks reads."""
    subprocess.run(
        ["git", "log", "-p", "-U0", *LOG_OPTS],
        cwd=cwd, env=env, stdout=subprocess.DEVNULL, timeout=SCAN_TIMEOUT_S, check=True,
    )


def run_gitleaks(cwd: Path, env: dict[str, str]) -> int:
    """Scan with an external copy of the checkout policy and treat gitleaks error logs as failures."""
    checkout = cwd.resolve()
    temp_parent = Path(tempfile.gettempdir()).resolve()
    if temp_parent.is_relative_to(checkout):
        temp_parent = checkout.parent
        if temp_parent == checkout:
            raise ValueError("Cannot place the gitleaks config copy outside the checkout.")
    # Gitleaks 8.30.1 sets the config path in cmd/root.go:274–282 and skips a fragment at that exact path
    # in detect/detect.go:293–298. The external absolute path cannot match a repository-relative Git path.
    with tempfile.TemporaryDirectory(dir=temp_parent) as temporary:
        config_copy = Path(temporary) / ".gitleaks.toml"
        config_copy.write_bytes((cwd / ".gitleaks.toml").read_bytes())
        result = subprocess.run(
            gitleaks_args("gitleaks", str(config_copy)),
            cwd=cwd, env=env, capture_output=True, timeout=SCAN_TIMEOUT_S, check=False,
        )
    sys.stdout.buffer.write(result.stdout)
    sys.stderr.buffer.write(result.stderr)
    if GITLEAKS_ERROR_LINE.search(result.stdout) or GITLEAKS_ERROR_LINE.search(result.stderr):
        print("::error::Gitleaks logged an error while scanning history.")
        return 1
    if result.returncode not in (0, 1):
        print(f"::error::Gitleaks exited with code {result.returncode}.")
        return 1
    return result.returncode


def main() -> int:
    """Check history scope and Git's patch walk before running gitleaks."""
    # The comprehension examines at most len(os.environ) inherited entries.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1")
    # Git prints messages in English so gitleaks 8.30.1 can match them.
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    try:
        cwd = Path.cwd()
        ignore_path = refused_ignore_path(cwd, env)
        if ignore_path is not None:
            print(f"::error::Forbidden gitleaks ignore path {ignore_path!r}. Use .gitleaks.toml for exceptions.")
            return 1
        if shallow_repository(cwd, env):
            print("::error::Secret history scan requires a full clone. This is a shallow clone.")
            return 1
        if refuse_history_attributes(cwd, env):
            return 1
        try:
            verify_git_history(cwd, env)
        except (OSError, subprocess.SubprocessError) as error:
            print(f"::error::Git history replay failed: {error}")
            return 1
        return run_gitleaks(cwd, env)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::Secret history scan failed: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
