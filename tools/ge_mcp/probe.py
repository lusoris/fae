# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Start the ge-mcp launcher over stdio like an MCP client, list its tools, optionally call one.

Run it with the venv interpreter, which carries the mcp client:
``.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py [--call NAME] [--args JSON]``.
It refuses a tool name outside the launcher allow-list before any process
starts, checks that the server lists exactly the allow-list with
readOnlyHint true on every tool, and prints one JSON report on stdout.
A call whose text carries an upstream error tag or no-answer sentence
counts as failed even when the MCP result is not an error.
Exit 0 when the report is ok, 1 when not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import asyncio
import builtins
import importlib.util
import json
import os
import re
import sys
import time
from collections.abc import Iterable
from pathlib import Path

# Python 3.10 has no builtin exception groups; its client stack raises the
# backport's, which the lock pins for Python < 3.11.
GROUP = getattr(builtins, "BaseExceptionGroup", None)
if GROUP is None:
    from exceptiongroup import BaseExceptionGroup as GROUP

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT = 30
MAX_LEAVES = 100
# Upstream tools report a failure in the result text, not as an MCP error:
# a leading [ERR], [ERROR] or [BLOCKED] tag; the same tag on the line after
# a leading [OK] (helpers.call_helper and snippets.py prefix the Lua
# helper's own "[ERR] ..." reply that way); or a line that opens with one of
# the pinned code's no-answer sentences (bridge.py deadline, core.py ping,
# scene.py save check, the scene-filename lookups and the scene-file read
# in hygiene.py, terrain.py and fields.py).
RESULT_ERROR_TAGS = ("[ERR]", "[ERROR]", "[BLOCKED]")
RESULT_OK_TAG = "[OK]"
RESULT_NO_ANSWER = re.compile(r"^(?:No response within \d+s\.|Bridge not (?:responding|answering)\b"
                              r"|Could not get the scene filename from the editor\."
                              r"|Scene file not found on disk: |Failed to parse map i3d: )", re.M)


class ProbeError(Exception):
    """A usage error: tool name off the allow-list, bad --args, bad --timeout, no mcp client."""


# tools/ge_mcp is no package on sys.path: bootstrap fetch.py, then use its load_sibling.
_FETCH = importlib.util.spec_from_file_location("ge_mcp_fetch", HERE / "fetch.py")
fetch = importlib.util.module_from_spec(_FETCH)
_FETCH.loader.exec_module(fetch)
launch = fetch.load_sibling("launch")


def check_listing(tools: list[tuple[str, bool | None]], allow: Iterable[str]) -> list[str]:
    """Return problems: names missing from or extra to ``allow``, duplicates, readOnlyHint not True."""
    allowed = set(allow)
    names = [name for name, _ in tools]
    problems = [f"missing tool {name}" for name in sorted(allowed - set(names))]
    problems += [f"extra tool {name}" for name in sorted(set(names) - allowed)]
    if len(names) != len(set(names)):
        problems.append("duplicate tool names in the listing")
    problems += [f"{name}: readOnlyHint is {hint}, not true" for name, hint in sorted(tools, key=str) if hint is not True]
    return problems


def parse_call(name: str, args_json: str, allow: Iterable[str]) -> dict:
    """Refuse a tool off the allow-list; decode ``args_json`` to a JSON object."""
    if name not in set(allow):
        raise ProbeError(f"{name} is not on the fae allow-list")
    try:
        arguments = json.loads(args_json)
    except ValueError as exc:
        raise ProbeError(f"--args is not valid JSON: {exc}") from exc
    if not isinstance(arguments, dict):
        raise ProbeError("--args must be a JSON object")
    return arguments


def _mcp_client() -> tuple:
    """Import the mcp client classes; raise ProbeError when this python has no mcp package."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ProbeError(f"no mcp client here ({exc}); run probe with .cache/ge-mcp/venv python") from exc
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
        if report["problems"] or call is None:
            return
        result = await session.call_tool(call, arguments)
        texts = [part.text for part in result.content if getattr(part, "type", "") == "text"]
        report["result_text"] = "\n".join(texts) if texts else None
        report["is_error"] = bool(result.isError)


def result_failed(text: str | None) -> bool:
    """True when the tool's text says it failed.

    That is an upstream error tag first, an error tag on the line after a
    leading ``[OK]`` line, or a line that opens with a no-answer sentence.
    """
    if text is None:
        return False
    head = text.lstrip()
    first, _, rest = head.partition("\n")
    if first.strip() == RESULT_OK_TAG:
        head = rest.lstrip()
    return head.startswith(RESULT_ERROR_TAGS) or RESULT_NO_ANSWER.search(text) is not None


def leaves(exc: BaseException) -> list[BaseException]:
    """Flatten nested exception groups (the client's task groups) into their leaf exceptions, bounded."""
    stack, found = [exc], []
    for _ in range(MAX_LEAVES):
        if not stack:
            break
        current = stack.pop()
        if isinstance(current, GROUP):
            stack.extend(reversed(current.exceptions))
        else:
            found.append(current)
    return found


def failure(exc: BaseException, timeout: int, elapsed: float) -> list[str]:
    """Name a session failure: a timeout when the deadline passed or a leaf is a timeout, else each leaf."""
    found = leaves(exc)
    if elapsed >= timeout or any(isinstance(leaf, TimeoutError) for leaf in found):
        return [f"timeout after {timeout} s"]
    named = [f"session failed: {type(leaf).__name__}: {leaf}" for leaf in found]
    return named or [f"session failed: {type(exc).__name__}: {exc} (nested past {MAX_LEAVES} levels)"]


def run_probe(client: tuple, call: str | None, arguments: dict, timeout: int) -> dict:
    """Run the session under one deadline and return the full report, keeping a listing made before a failure."""
    report = {"tools": [], "problems": [], "call": call, "arguments": arguments, "result_text": None,
              "is_error": False, "result_failed": False}
    start = time.monotonic()
    try:
        asyncio.run(asyncio.wait_for(_session(client, call, arguments, report), timeout))
    except GROUP as group:
        if any(isinstance(leaf, (KeyboardInterrupt, SystemExit)) for leaf in leaves(group)):
            raise
        report["problems"] = report["problems"] + failure(group, timeout, time.monotonic() - start)
    except Exception as exc:  # noqa: BLE001 - the client raises many types; report them, never hide them
        report["problems"] = report["problems"] + failure(exc, timeout, time.monotonic() - start)
    report["result_failed"] = result_failed(report["result_text"])
    report["ok"] = not report["problems"] and not report["is_error"] and not report["result_failed"]
    return report


def mask_json(value, home_re: re.Pattern[str]):
    """Return a copy of a decoded JSON value with every string in it, keys included, masked.

    Walks containers without recursion and gives up after MAX_LEAVES of them,
    returning a marker instead of a partly masked value.
    """
    top = [value]
    stack: list = [top]
    for _ in range(MAX_LEAVES):
        if not stack:
            break
        box = stack.pop()
        for key, item in list(box.items() if isinstance(box, dict) else enumerate(box)):
            if isinstance(item, str):
                box[key] = launch.mask(item, home_re)
            elif isinstance(item, dict):
                box[key] = {launch.mask(str(name), home_re): inner for name, inner in item.items()}
                stack.append(box[key])
            elif isinstance(item, list):
                box[key] = list(item)
                stack.append(box[key])
    return f"<masked: nested past {MAX_LEAVES} containers>" if stack else top[0]


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse --call, --args and --timeout; exit 2 on a usage error."""
    parser = argparse.ArgumentParser(prog="probe.py", description="List and optionally call the ge-mcp launcher tools.")
    parser.add_argument("--call", default=None, help="tool to call after the listing check (default: list only)")
    parser.add_argument("--args", default="{}", help="tool arguments as a JSON object")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="deadline for the whole session, s")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Print one JSON report; exit 0 ok, 1 not ok, 2 usage error."""
    args = parse_args(argv)
    try:
        if args.timeout <= 0:
            raise ProbeError("--timeout must be a positive number of seconds")
        arguments = parse_call(args.call, args.args, launch.ALLOW) if args.call is not None else {}
        client = _mcp_client()
    except ProbeError as exc:
        print(f"ge-mcp probe: {exc}", file=sys.stderr)
        return 2
    report = run_probe(client, args.call, arguments, args.timeout)
    home_re = launch.home_pattern(Path.home())
    report["problems"] = [launch.mask(problem, home_re) for problem in report["problems"]]
    report["arguments"] = mask_json(report["arguments"], home_re)
    if report["result_text"] is not None:
        report["result_text"] = launch.mask(report["result_text"], home_re)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
