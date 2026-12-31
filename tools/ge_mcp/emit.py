# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Render checked diagnostics and mask every GE-MCP output at its boundary."""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import logging
import ntpath
import re
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from enum import Enum
from pathlib import Path
from types import ModuleType


def load_sibling(name: str) -> ModuleType:
    """Load a sibling by path under isolated Python, without adding it to sys.path."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"ge_mcp_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load a ge-mcp sibling module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pinlib = load_sibling("pinlib")
Mask = Callable[[str], str]
MAX_ERROR_PARTS = 32
MAX_STDERR_LINE = 1024
UPSTREAM_ERROR_TAGS = ("[BLOCKED]", "[ERROR]", "[ERR]", "[NOHELPERS]")
UPSTREAM_GROUPS = (
    "assets", "core", "fields", "hygiene", "materials", "nodes", "scene", "snippets",
    "splines", "terrain", "traffic", "vision",
)
_GROUP = "(?:" + "|".join(UPSTREAM_GROUPS) + ")"
UPSTREAM_PRINT = re.compile(
    r"\[ge-mcp\] [0-9]{1,6} tools in [0-9]{1,6} group\(s\): "
    + _GROUP + r"(?:, " + _GROUP + r"){0,11}"
)
UPSTREAM_FAILURE_HEADS = (
    "Could not read events (is the poller loaded?).",
    "Unexpected event payload:",
    "Event capture is NOT armed in the poller",
    "editor_log.txt not found at ",
)
UPSTREAM_NO_ANSWER = re.compile(
    r"No response within [0-9]+s\.|Bridge not (?:responding|answering)\b"
    r"|Could not get the scene filename from the editor\."
    r"|Scene file not found on disk: |Failed to parse map i3d: "
)
LOGGER = re.compile(r"[A-Za-z0-9_.]{1,64}")
FRAME = re.compile(r"[A-Za-z0-9_]{1,64}\.py")
FUNCTION = re.compile(r"(?:[A-Za-z0-9_]{1,64}|<module>)")
ERROR_KIND = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}(?: \([A-Z][A-Z0-9_]{0,63}\))?")
LEVELS = {50: "CRITICAL", 40: "ERROR", 30: "WARNING", 20: "INFO", 10: "DEBUG", 0: "NOTSET"}


class Message(Enum):
    """Fixed diagnostic text and the templates with checked slots."""

    WITHHELD = "diagnostic withheld"
    LOG_WITHHELD = "message withheld"
    STDERR_WITHHELD = "upstream stderr line withheld"
    UPSTREAM_REPLY = "bullshift launcher tool {tool}: upstream reported {tag} (details withheld)"
    UPSTREAM_UNTAGGED = "bullshift launcher tool {tool}: upstream reported an error (details withheld)"
    TOOL_FAILURE = "bullshift launcher tool {tool}: {kind}"
    UNKNOWN_TOOL = "bullshift launcher: unknown tool"
    LAUNCH_FAILURE = "ge-mcp launch: "
    PROBE_FAILURE = "ge-mcp probe: "
    FETCH_FAILURE = "ge-mcp fetch: "
    FETCH_FILESYSTEM = "filesystem operation failed: {kind}"
    EDITOR_SCENE = "editor.py scene: "
    EDITOR_INSTALL = "editor.py install: "
    EDITOR_START = "editor.py start: "
    EDITOR_STOP = "editor.py stop: "
    EDITOR_STATUS = "editor.py status: "
    EDITOR_FILESYSTEM = "filesystem or process operation failed: {kind}"
    HOME_UNRESOLVED = "could not resolve the home folder"
    HOME_TIMEOUT = "resolving the home folder timed out after {number} s"
    HOME_COMPONENTS = "The configured home must not contain '.', '..' or empty interior components"
    HOME_START = (
        "refusing to start: the home must resolve to an existing folder within the startup deadline. "
        "The logical and resolved paths must be absolute, have at least one component beyond the root, "
        "use only ASCII letters, digits, '.', '_', '-' and space in path components, and must not contain "
        "a userdata folder. The configured home must not contain '.', '..' or empty interior components. "
        "Set HOME on POSIX or USERPROFILE on Windows to an existing folder that meets these rules"
    )
    LAUNCH_HOME = "ge-mcp launcher: "
    FETCH_USAGE = "fetch.py: invalid arguments; see --help"
    PROBE_USAGE = "ge-mcp probe: invalid arguments; see --help"
    EDITOR_FAILURE = "editor.py: "
    EDITOR_USAGE = "editor.py: invalid arguments; see --help"
    WAIT_TYPE = "editor.py start: error: argument --wait: --wait must be a whole number of seconds"
    WAIT_MIN = "editor.py: error: --wait must be at least {number} s"
    WAIT_MAX = "editor.py: error: --wait must be at most {number} s"
    SHUTDOWN_STALLED = "ge-mcp launch: transport or workers still running at the watchdog flush target"
    STDIN_LIMIT = "ge-mcp launch: stdio input frame or pending queue exceeds its limit"
    STDIN_CLOSED = "ge-mcp launch: stdio input closed unexpectedly"
    REMOVE_CLONE = "cannot remove incomplete clone: {kind}"
    SCENE_UNVERIFIED = "[ERR] bullshift launcher: open scene could not be verified before and after the read"
    MOD_PATH = "[ERR] bullshift launcher: mod_ops reads bullshift-owned files inside the checkout only"
    EVENTS_LIMIT = "[ERR] bullshift launcher: get_events limit must be an integer of 0 or more"
    HISTORY_UNAVAILABLE = "[ERR] bullshift launcher: editor history withheld until a bullshift scene session is verified"
    SHOT_BUSY = "[ERR] bullshift launcher: screenshot busy: "
    SHOT_LOCK = "[ERR] bullshift launcher: cannot take the screenshot lock: {kind}"
    BIND = "[ERR] bullshift launcher: cannot bind tool arguments: {kind}"
    MOD_ACTIONS = "[ERR] bullshift launcher allows mod_ops actions: desc, validate, placeable_validate"
    NO_PROMPTS = "This server serves no prompts"
    NO_RESOURCES = "This server serves no resources"
    TOOL_BUSY = "bullshift launcher: tool admission is busy; retry after an outstanding call completes"


class CheckedText(str):
    """Catalogue text already rendered by the error boundary."""


class ToolFailure(pinlib.DiagnosticError, RuntimeError):
    """A checked tool exception that must survive the SDK's wrapping."""


def _kind(exc: BaseException | None) -> str:
    """Accept only a class name and optional symbolic errno as an error kind."""
    kind = pinlib.error_kind(exc) if exc is not None else ""
    return kind if ERROR_KIND.fullmatch(kind) else Message.WITHHELD.value


def _detail(value: object, *, tool: str, tag: str, number: int,
            cause: BaseException | None) -> str:
    """Render a catalogue member or a checked exception without formatting exception values."""
    if isinstance(value, pinlib.DiagnosticError):
        return pinlib.checked_diagnostic(value)
    if isinstance(value, BaseException):
        return _kind(value)
    if isinstance(value, Message):
        return value.value.format(tool=tool, tag=tag, number=number, kind=_kind(cause))
    return Message.WITHHELD.value


def _write(text: str, stream) -> None:
    """Write one complete masked line, tolerating a closed output stream."""
    with contextlib.suppress(OSError, ValueError):
        stream.write(text + "\n")


def _stderr():
    """Get the emitter's output stream even while upstream stderr is mediated."""
    stream = sys.stderr
    return stream.target if isinstance(stream, UpstreamStderr) else stream


def error(value: object, mask: Mask, *, prefix: Message | None = None,
          tool: str = "unknown", registered=(), tag: str = "", number: int = 0,
          cause: BaseException | None = None, stderr: bool = False,
          json_output: bool = False) -> CheckedText:
    """Render a closed diagnostic and optionally emit it to stderr or as a JSON refusal."""
    try:
        label = prefix.value if isinstance(prefix, Message) else ""
        detail = _detail(value, tool=tool if tool in registered else "unknown",
                         tag=tag if tag in UPSTREAM_ERROR_TAGS else "", number=number if type(number) is int else 0,
                         cause=cause)
        text = CheckedText(mask(" ".join((label + detail).splitlines())))
    except Exception:  # noqa: BLE001 - malformed exceptions and masking failures fail closed
        text = CheckedText(Message.WITHHELD.value)
    if stderr:
        _write(text, _stderr())
    if json_output:
        _write(json.dumps({"ok": False, "error": text}, indent=2, sort_keys=True), sys.stdout)
    return text


def flush_shutdown(mask: Mask) -> None:
    """Emit the watchdog status and attempt to flush each output independently."""
    error(Message.SHUTDOWN_STALLED, mask, stderr=True)
    for stream in (_stderr(), sys.stdout):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()


def tool_failure(exc: BaseException, mask: Mask, tool: str, registered) -> ToolFailure:
    """Build the final checked exception before the SDK can format upstream details."""
    if isinstance(exc, pinlib.DiagnosticError):
        return ToolFailure(error(exc, mask))
    return ToolFailure(error(Message.TOOL_FAILURE, mask, tool=tool, registered=registered, cause=exc))


def tool_result(value: object, mask: Mask, tool: str, registered):
    """Render a tagged upstream failure or apply the ordinary success masker."""
    if not isinstance(value, str):
        return value
    if isinstance(value, CheckedText):
        return mask(value)
    head = tool_text_head(value)
    for tag in UPSTREAM_ERROR_TAGS:
        if head.startswith(tag):
            return error(Message.UPSTREAM_REPLY, mask, tool=tool, registered=registered, tag=tag)
    if is_untagged_failure(head):
        return error(Message.UPSTREAM_UNTAGGED, mask, tool=tool, registered=registered)
    return mask(value)


def tool_text_head(text: str) -> str:
    """Get the first significant text, past an optional upstream success envelope."""
    head = text.lstrip()
    first, _, rest = head.partition("\n")
    return rest.lstrip() if first.strip() == "[OK]" else head


def is_untagged_failure(head: str) -> bool:
    """Recognize known upstream error heads that have no square-bracket tag."""
    return head.startswith(UPSTREAM_FAILURE_HEADS) or UPSTREAM_NO_ANSWER.match(head) is not None


def is_tool_refusal(head: str) -> bool:
    """Recognize the launcher representation of an upstream tool refusal."""
    return re.fullmatch(
        r"bullshift launcher tool [A-Za-z0-9_]{1,64}: upstream reported "
        r"(?:\[[A-Z]+\]|an error) \(details withheld\)", head.partition("\n")[0].strip(),
    ) is not None


def report(value, mask: Callable, *, stderr: bool = False, json_output: bool = False,
           fallback_field: str | None = None) -> None:
    """Write a masked success or progress report, preserving a requested JSON shape."""
    checked = mask(value)
    if json_output:
        if isinstance(checked, str) and fallback_field is not None:
            checked = mask({**value, fallback_field: checked})
        checked = json.dumps(checked, indent=2, sort_keys=True)
    _write(checked, _stderr() if stderr else sys.stdout)


class ArgumentParser(argparse.ArgumentParser):
    """Route argparse's help, usage and exit output through the boundary."""

    output_mask: Mask
    usage_error: Message

    def _print_message(self, message: str, file=None) -> None:
        """Write argparse's generated help or usage to the selected masked stream."""
        if message:
            (sys.stderr if file is None else file).write(self.output_mask(message))

    def exit(self, status: int = 0, message: str | None = None) -> None:
        """Discard arbitrary argparse error text and use the parser's catalogue entry."""
        if message or status:
            value = self.usage_error if message == self.usage_error.value + "\n" else Message.WITHHELD
            error(value, self.output_mask, stderr=True)
        raise SystemExit(status)

    def usage_failure(self, message: Message, *, number: int = 0) -> None:
        """Show generated usage and one selected catalogue error."""
        self.print_usage(sys.stderr)
        error(message, self.output_mask, number=number, stderr=True)
        raise SystemExit(2)


def _log_exception(record: logging.LogRecord) -> BaseException | None:
    """Find an exception without converting a logging message or its arguments to text."""
    if record.exc_info and isinstance(record.exc_info[1], BaseException):
        return record.exc_info[1]
    if isinstance(record.msg, BaseException):
        return record.msg
    values = record.args.values() if isinstance(record.args, Mapping) else (record.args or ())
    return next((value for value in values if isinstance(value, BaseException)), None)


def _frames(trace) -> Iterator[str]:
    """Describe bounded traceback frames using only checked basenames and functions."""
    for _ in range(MAX_ERROR_PARTS):
        if trace is None:
            return
        code = trace.tb_frame.f_code
        basename = ntpath.basename(code.co_filename)
        if FRAME.fullmatch(basename) and FUNCTION.fullmatch(code.co_name):
            yield f"{basename}:{trace.tb_lineno} in {code.co_name}"
        else:
            yield "<frame>"
        trace = trace.tb_next


def _masked_progress(record: logging.LogRecord, mask: Mask) -> str:
    """Mask a progress message's string arguments before formatting and mask the result."""
    if isinstance(record.args, Mapping):
        record.args = {key: mask(value) if isinstance(value, str) else value for key, value in record.args.items()}
    elif record.args:
        record.args = tuple(mask(value) if isinstance(value, str) else value for value in record.args)
    return mask(record.getMessage())


class _LogMessage(str):
    """Mark a record already sanitized for another handler."""


class MaskLog(logging.Filter):
    """Send warnings and exception records through the closed error renderer."""

    def __init__(self, mask: Mask) -> None:
        """Keep the launcher's startup masker for the lifetime of the handler."""
        super().__init__()
        self.mask = mask

    def filter(self, record: logging.LogRecord) -> bool:
        """Replace exception and warning fields before any handler formats them."""
        if isinstance(record.msg, _LogMessage):
            return True
        exc = _log_exception(record)
        if exc is not None or record.exc_info or record.exc_text or record.stack_info or record.levelno >= logging.WARNING:
            name = record.name if isinstance(record.name, str) and LOGGER.fullmatch(record.name) else "log"
            level = LEVELS.get(record.levelno, "LOG")
            text = error(exc if exc is not None else Message.LOG_WITHHELD, self.mask)
            frames = _frames(record.exc_info[2]) if record.exc_info else ()
            record.msg = _LogMessage(self.mask("\n".join((f"{level} {name}: {text}", *frames))))
            record.levelname, record.name = level, name
        else:
            record.msg = _LogMessage(_masked_progress(record, self.mask))
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


@contextlib.contextmanager
def logs(mask: Mask, *, enable_info: bool = True) -> Iterator[None]:
    """Filter root handler output before an SDK can configure its own handlers."""
    root = logging.getLogger()
    level = root.level
    own = logging.StreamHandler() if not root.handlers else None
    if own is not None:
        root.addHandler(own)
        if enable_info:
            root.setLevel(logging.INFO)
    handlers = tuple(root.handlers)
    redactor = MaskLog(mask)
    for handler in handlers:
        handler.addFilter(redactor)
    try:
        yield
    finally:
        for handler in handlers:
            handler.removeFilter(redactor)
        if own is not None:
            root.removeHandler(own)
            root.setLevel(level)
            own.close()


def install_hooks(mask: Mask, prefix: Message) -> None:
    """Send uncaught main-thread and background-thread exceptions through error."""

    def report_exception(_kind, exc: BaseException, _traceback) -> None:
        """Emit an exception without its values or traceback."""
        error(exc, mask, prefix=prefix, stderr=True)

    def report_thread(args: threading.ExceptHookArgs) -> None:
        """Keep the default silence for a thread that exits via SystemExit."""
        if not isinstance(args.exc_value, SystemExit):
            report_exception(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = report_exception
    threading.excepthook = report_thread


class UpstreamStderr(io.TextIOBase):
    """Expose a line writer which accepts only the pinned upstream print shape."""

    def __init__(self, target, mask: Mask) -> None:
        """Keep an independent bounded partial line for each writer thread."""
        super().__init__()
        self.target = target
        self.mask = mask
        self.partial = threading.local()

    def writable(self) -> bool:
        """Advertise the text writer interface."""
        return True

    def _line(self, line: str) -> None:
        """Pass the checked tool count line and withhold everything else."""
        if UPSTREAM_PRINT.fullmatch(line):
            _write(self.mask(line), self.target)
        else:
            _write(error(Message.STDERR_WITHHELD, self.mask), self.target)

    def write(self, text: str) -> int:
        """Buffer print's fragments until newline without retaining oversized lines."""
        pending = getattr(self.partial, "line", "")
        start = 0
        for _ in range(len(text)):
            newline = text.find("\n", start)
            end = len(text) if newline == -1 else newline
            limit = max(0, MAX_STDERR_LINE + 1 - len(pending))
            pending += text[start:min(end, start + limit)]
            if newline == -1:
                break
            self._line(pending.removesuffix("\r") if len(pending) <= MAX_STDERR_LINE else "")
            pending = ""
            start = end + 1
            if start == len(text):
                break
        self.partial.line = pending
        return len(text)

    def flush(self) -> None:
        """Withhold any unterminated fragment and flush the original stream."""
        if getattr(self.partial, "line", ""):
            self._line("")
            self.partial.line = ""
        self.target.flush()


@contextlib.contextmanager
def upstream_stderr(mask: Mask) -> Iterator[None]:
    """Mediate upstream stderr during imports, serving and shutdown."""
    original = sys.stderr
    stream = UpstreamStderr(original, mask)
    sys.stderr = stream
    try:
        yield
    finally:
        sys.stderr = original
        stream.flush()
