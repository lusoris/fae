# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Start the ge-mcp launcher over stdio like an MCP client, list its tools, optionally call one.

Run it with the venv interpreter, which carries the mcp client:
``.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py [--call NAME] [--args JSON]``.
It refuses a tool name outside the launcher allow-list before any process
starts, checks that the server lists exactly the allow-list with
readOnlyHint true on every tool, and prints one JSON report on stdout.
A call whose head opens with an upstream error tag, failure head or
no-answer sentence counts as failed even when the MCP result is not an error.
Exit 0 when the report is ok, 1 when not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import asyncio
import builtins
import importlib.util
import json
import math
import os
import re
import sys
import time
from collections.abc import Iterable
from pathlib import Path

# Python 3.10 has no builtin exception groups; its client stack raises the
# backport's, which the lock pins for Python < 3.11. Without the backport on
# Python 3.10 the mcp client stack cannot run either, so the probe reports the
# import failure of the client, not a group.
GROUP = getattr(builtins, "BaseExceptionGroup", None)
if GROUP is None:
    try:
        from exceptiongroup import BaseExceptionGroup as GROUP
    except ImportError:
        GROUP = None
GROUPS: tuple[type[BaseException], ...] = (GROUP,) if GROUP is not None else ()

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT = 30
# Upstream tools report a failure at the head of the result text (the start
# of the text, or right after a leading [OK] line — helpers.call_helper and
# snippets.py prefix the Lua helper's reply with "[OK]\n"), not as an MCP
# error: an [ERR], [ERROR] or [BLOCKED] tag; one of the untagged failure
# heads from get_events (core.py) or read_log (vision.py); or one of the
# pinned code's no-answer or scene-file sentences (bridge.py deadline,
# core.py ping, scene.py save check, the scene-filename lookups and the
# scene-file read in hygiene.py, terrain.py and fields.py). Later lines are
# never checked, because a successful read_log reply lists raw editor log
# lines below its heading.
RESULT_ERROR_TAGS = ("[ERR]", "[ERROR]", "[BLOCKED]")
RESULT_OK_TAG = "[OK]"
RESULT_FAIL_HEADS = (
    "Could not read events (is the poller loaded?).",
    "Unexpected event payload:",
    "Event capture is NOT armed in the poller",
    "editor_log.txt not found at ",
)
RESULT_NO_ANSWER = re.compile(r"^(?:No response within \d+s\.|Bridge not (?:responding|answering)\b"
                              r"|Could not get the scene filename from the editor\."
                              r"|Scene file not found on disk: |Failed to parse map i3d: )")
NONFINITE_ERR = "--args holds NaN or Infinity; JSON numbers must be finite"


# tools/ge_mcp is no package on sys.path: bootstrap fetch.py, then use its load_sibling.
_FETCH = importlib.util.spec_from_file_location("ge_mcp_fetch", HERE / "fetch.py")
fetch = importlib.util.module_from_spec(_FETCH)
_FETCH.loader.exec_module(fetch)
launch = fetch.load_sibling("launch")
MAX_LEAVES = launch.MAX_LEAVES


class ProbeError(fetch.pinlib.DiagnosticError):
    """A usage error: tool name off the allow-list, bad --args, bad --timeout, no mcp client."""


class ProbeParser(argparse.ArgumentParser):
    """Emit one fixed usage diagnostic for probe."""

    def error(self, message: str) -> None:
        """Raise a usage error without writing unmasked arguments to stderr."""
        raise ProbeError("invalid arguments; see --help")


def check_listing(tools: list[tuple[str, bool | None]], allow: Iterable[str]) -> list[str]:
    """Report missing, unexpected or duplicate tools and incorrect read-only hints."""
    allowed = set(allow)
    names = [name for name, _ in tools]
    problems = [f"missing tool {name}" for name in sorted(allowed - set(names))]
    extra = set(names) - allowed
    if extra:
        problems.append(f"tool listing has {len(extra)} unexpected names")
    if len(names) != len(set(names)):
        problems.append("duplicate tool names in the listing")
    if any(hint is not True for _, hint in tools):
        problems.append("tool listing has a readOnlyHint other than true")
    return problems


def _reject_constant(_token: str) -> float:
    """Refuse JSON NaN, Infinity and -Infinity tokens in --args."""
    raise ProbeError(NONFINITE_ERR)


def _finite_float(raw: str) -> float:
    """Decode one JSON float token; refuse a number that overflows to Infinity."""
    value = float(raw)
    if not math.isfinite(value):
        raise ProbeError(NONFINITE_ERR)
    return value


def parse_call(name: str, args_json: str, allow: Iterable[str]) -> dict:
    """Refuse a tool off the allow-list, non-finite numbers or deep nesting; decode ``args_json`` to a JSON object."""
    if name not in set(allow):
        raise ProbeError("requested tool is not on the fae allow-list")
    try:
        arguments = json.loads(args_json, parse_constant=_reject_constant, parse_float=_finite_float)
    except RecursionError as exc:
        raise ProbeError("--args is nested too deeply") from exc
    except ValueError as exc:
        raise ProbeError("--args is not valid JSON") from exc
    if not isinstance(arguments, dict):
        raise ProbeError("--args must be a JSON object")
    return arguments


def _mcp_client() -> tuple:
    """Import the mcp client classes; raise ProbeError when this python has no mcp package."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ProbeError(f"cannot import the mcp client: {fetch.pinlib.error_kind(exc)}; run probe with the cache venv Python") from exc
    return ClientSession, StdioServerParameters, stdio_client


def _hint(tool) -> bool | None:
    """Return the tool's readOnlyHint, or None when it carries no annotations."""
    return tool.annotations.readOnlyHint if tool.annotations is not None else None


async def _session(client: tuple, call: str | None, arguments: dict, report: dict) -> None:
    """List the launcher's tools into ``report`` and, when the listing is clean, call one."""
    session_cls, params_cls, stdio_client = client
    params = params_cls(command=str(fetch.venv_python(ROOT)), args=["-I", str(HERE / "launch.py")],
                        env=dict(os.environ), cwd=str(ROOT))
    async with stdio_client(params) as (read, write), session_cls(read, write) as session:
        await session.initialize()
        listing = await session.list_tools()
        tools = [(tool.name, _hint(tool)) for tool in listing.tools]
        report["tools"] = sorted(name for name, _ in tools)
        report["problems"] = check_listing(tools, launch.ALLOW)
        if listing.nextCursor is not None:
            report["problems"].append("tool listing is paginated")
        if report["problems"] or call is None:
            return
        result = await session.call_tool(call, arguments)
        texts = [part.text for part in result.content if getattr(part, "type", "") == "text"]
        report["result_text"] = "\n".join(texts) if texts else None
        report["is_error"] = bool(result.isError)


def result_failed(text: str | None) -> bool:
    """True when the tool's text says it failed.

    The head (the text after leading whitespace and an optional leading
    ``[OK]`` line) must open with an upstream error tag, an untagged
    failure head, or a no-answer or scene-file sentence; later lines are
    not checked.
    """
    if text is None:
        return False
    head = text.lstrip()
    first, _, rest = head.partition("\n")
    if first.strip() == RESULT_OK_TAG:
        head = rest.lstrip()
    return (
        head.startswith(RESULT_ERROR_TAGS)
        or head.startswith(RESULT_FAIL_HEADS)
        or RESULT_NO_ANSWER.match(head) is not None
    )


def leaves(exc: BaseException) -> list[BaseException]:
    """Flatten nested exception groups (the client's task groups) into their leaf exceptions, bounded."""
    stack, found = [exc], []
    for _ in range(MAX_LEAVES):
        if not stack:
            break
        current = stack.pop()
        if isinstance(current, GROUPS):
            stack.extend(reversed(current.exceptions))
        else:
            found.append(current)
    return found


TIMEOUTS = (TimeoutError, asyncio.TimeoutError)


def failure(exc: BaseException, timeout: int, elapsed: float) -> list[str]:
    """Name a session failure: timeout first when timed out, plus each non-timeout leaf (or the nesting fallback)."""
    found = leaves(exc)
    timed_out = elapsed >= timeout or has_timeout(exc)
    prefix = [f"timeout after {timeout} s"] if timed_out else []
    if not found:
        return prefix + [f"session failed: {fetch.pinlib.error_kind(exc)} (nested past {MAX_LEAVES} levels)"]
    named = [f"session failed: {fetch.pinlib.error_kind(leaf)}" for leaf in found if not isinstance(leaf, TIMEOUTS)]
    return prefix + named


def has_timeout(exc: BaseException) -> bool:
    """Classify the full exception tree via the same group traversal used for interrupts."""
    if isinstance(exc, GROUPS):
        return exc.subgroup(TIMEOUTS) is not None
    return isinstance(exc, TIMEOUTS)


def run_probe(client: tuple, call: str | None, arguments: dict, timeout: int) -> dict:
    """Run the session under one deadline and return the full report, keeping a listing made before a failure."""
    report = {"tools": [], "problems": [], "call": call, "arguments": arguments, "result_text": None,
              "is_error": False, "result_failed": False}
    start = time.monotonic()
    try:
        asyncio.run(asyncio.wait_for(_session(client, call, arguments, report), timeout))
    except GROUPS as group:
        interrupt, _ = group.split((KeyboardInterrupt, SystemExit))
        if interrupt is not None:
            raise
        report["problems"] = report["problems"] + failure(group, timeout, time.monotonic() - start)
    except Exception as exc:  # noqa: BLE001 - the client raises many types; report them, never hide them
        report["problems"] = report["problems"] + failure(exc, timeout, time.monotonic() - start)
    report["result_failed"] = result_failed(report["result_text"])
    report["ok"] = not report["problems"] and not report["is_error"] and not report["result_failed"]
    return report


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse --call, --args and --timeout; raise ProbeError on a usage error."""
    parser = ProbeParser(prog="probe.py", description="List and optionally call the ge-mcp launcher tools.")
    parser.add_argument("--call", default=None, help="tool to call after the listing check (default: list only)")
    parser.add_argument("--args", default=None, help="tool arguments as a JSON object (requires --call)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="deadline for the whole session, s")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Print one JSON report; exit 0 ok, 1 not ok, 2 usage error."""
    startup = launch.read_startup_home()
    home_re = None if startup is None else startup[1]
    if error := launch.home_start_error(home_re, program="probe"):
        print(error, file=sys.stderr)
        return 2
    try:
        args = parse_args(argv)
        if args.timeout <= 0:
            raise ProbeError("--timeout must be a positive number of seconds")
        if args.args is not None and args.call is None:
            raise ProbeError("--args requires --call")
        args_json = "{}" if args.args is None else args.args
        arguments = parse_call(args.call, args_json, launch.ALLOW) if args.call is not None else {}
        client = _mcp_client()
    except ProbeError as exc:
        print(f"ge-mcp probe: {launch.mask(exc.diagnostic, home_re)}", file=sys.stderr)
        return 2
    report = run_probe(client, args.call, arguments, args.timeout)
    masked_report = launch.mask_json(report, home_re)
    if isinstance(masked_report, str):
        # A deeply nested argument can exhaust the masking budget. Preserve the report shape.
        masked_report = launch.mask_json({**report, "arguments": masked_report}, home_re)
    print(json.dumps(masked_report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
