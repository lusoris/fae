<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# ADR-0001 adoption check, 2026-11-30

This page holds the record behind the adoption check in
[ADR-0001](../0001-giants-editor-mcp.md), which moved the record to
Accepted. It covers the launcher in [tools/ge_mcp/](../../../tools/ge_mcp/)
around ge-mcp at commit `8da37bc7202020948b5377ed8d44991113ce9ee3`, the
commit in [pin.json](../../../tools/ge_mcp/pin.json). The earlier Linux
check, made before the launcher existed, is in
[live-check-2026-11-30.md](live-check-2026-11-30.md).

## How it ran

Every run used the chain an MCP client uses:

1. [probe.py](../../../tools/ge_mcp/probe.py) starts
   [launch.py](../../../tools/ge_mcp/launch.py) over stdio with the venv
   interpreter (`.cache/ge-mcp/venv/bin/python -I`), like a client started
   from [.mcp.json](../../../.mcp.json).
2. The launcher checks the pinned checkout, imports the upstream tool
   modules from source, registers the 15 allow-listed tools and serves them.
3. The probe lists the tools, checks the list and the read-only hints, calls
   at most one tool and prints one JSON report.

Paths below are replaced by placeholders: `<fae checkout>` is the fae
working tree, `<editor AppData>` is the editor's AppData folder inside the
Wine prefix, and `<temporary folder>` is a fresh folder made for a stub run.
The tool list in each report is shortened to its count; the probe fails the
run when the list differs from the allow-list.

## Tests

`python3 -I -m unittest discover -s tests -p 'test_ge_mcp_*.py'` runs 142
tests: 42 in `tests/test_ge_mcp_launch.py`, 40 in
`tests/test_ge_mcp_fetch.py`, 4 in `tests/test_ge_mcp_stub.py` and 56 in
`tests/test_ge_mcp_editor.py`. Each file holds positive, negative and
boundary cases. The stub tests replay the live check without an editor: a
stub poller thread answers the launcher's mailbox in a temporary folder. The
editor tests run the autoload script under every Lua interpreter on the
host (`lua5.1` and `luajit` here) against a stand-in for the editor's
startup order, and check that all of them print the same lines; they skip
with a stated reason when no interpreter is installed.

## Planted registrations

Each run added one forbidden tool to `ALLOW` in `launch.py`, ran the 142
tests, then restored the file byte for byte.

| Planted entry | Kind | Result |
| :--- | :--- | :--- |
| `run_lua` in group `core` | arbitrary Lua | red: 12 failures and 1 error across the launch, fetch and stub tests |
| `list_foliage_layers` in group `terrain` | GIANTS material | red: 8 failures across the launch, fetch and stub tests |
| none (tip) | | green: 142 tests OK |

The `run_lua` plant fails, among others,
`test_writers_and_giants_tools_never_registered`,
`test_register_refuses_extra_and_missing`,
`test_probe_main_refuses_before_any_process` and
`test_off_list_tool_never_reaches_mailbox`. The `list_foliage_layers` plant
fails the same allow-list pins and the stub replay.

## Planted editor and probe faults

The same method covered the editor start and the probe's result check:
each plant changed one line, ran the test file, and the file was restored
byte for byte afterwards.

| Planted fault | File | Result |
| :--- | :--- | :--- |
| the autoload sources the poller while it loads (the 22:38 crash) | `fae_ge_mcp_autoload.lua` | red: 5 failures |
| the wait ignores a unit that has exited | `editor.py` | red: 2 failures |
| the autoload keeps its metatable on `_G` after the hooks exist | `fae_ge_mcp_autoload.lua` | red: 1 failure |
| the autoload registers before the editor defines the hooks | `fae_ge_mcp_autoload.lua` | red: 4 failures |
| `ok` ignores a failed result text | `probe.py` | red: 2 failures |
| the no-answer sentences are not checked | `probe.py` | red: 1 failure |
| an error tag counts anywhere in the text, not only at its start | `probe.py` | red: 1 failure |
| none (tip) | | green |

## Stub replay

The first run had the stub poller answering, the second had no poller,
so the call ran into its deadline. The probe keeps the tool list it checked
before the call and exits 1.

```text
== ping, stub answering at 2026-11-30T22:58:51+0100: probe --call ping_editor -> rc 0; stub saw 1 request(s)
{
  "arguments": {},
  "call": "ping_editor",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "pong from GIANTS Editor",
  "tools": "15 tools (the allow-list)"
}

== ping, no poller at 2026-11-30T22:58:52+0100: probe --call ping_editor --timeout 5 -> rc 1; stub saw 0 request(s)
{
  "arguments": {},
  "call": "ping_editor",
  "is_error": false,
  "ok": false,
  "problems": [
    "timeout after 5 s"
  ],
  "result_failed": false,
  "result_text": null,
  "tools": "15 tools (the allow-list)"
}
```

## Live scene audit

The audit ran on the Linux host on 2026-11-30 with GIANTS Editor 10.0.14
under Proton 10.0. The scene was `.cache/fae-scenes/fae-audit.i3d`, an empty
fae-owned scene of 403 bytes that is saved in the editor and not tracked.
After that save nobody touched the editor:

1. `tools/ge_mcp/editor.py install` copied the autoload script and the
   pinned poller into the editor's AppData scripts folder.
2. `editor.py start --restart --scene .cache/fae-scenes/fae-audit.i3d`
   started the editor as the systemd user unit `fae-giants-editor`, with
   the scene on its command line. It then waited for the poller's armed
   line in the editor log.
3. The probe ran the calls in the transcript below.

### Editor start attempts

| Time | What ran | Result |
| :--- | :--- | :--- |
| 22:24 | probe calls with the scene open and the poller not armed | each editor call returned an upstream no-answer text, yet the probe reported `ok: true` and exit 0; this led to the result check below |
| 22:38 | first `editor.py start`; the autoload script sourced the poller while it loaded | the editor crashed with a null read before any scene existed |
| 22:47 | second start; the autoload script registered a scene-open listener while it loaded | the editor loads AppData scripts before the startup script that defines `HookType` and `addEventListener`, so nothing was armed; `editor.py start` failed when its 240 s wait ran out |
| 22:54 | third start with the deferred registration in this change | the bridge armed 25 s after the install began (22:54:14 to 22:54:39) |

The fae and bridge lines from the editor log of the third start are below,
in order. The editor printed lines of its own between the second and third
line: its startup lines, a start-event line, the scene load, then a
file-open line. Those lines come from GIANTS scripts and are left out. The
mailbox path is replaced by its placeholder.

```text
[fae] editor hooks not defined yet: waiting for them before arming the GE-MCP poller
[fae] GE-MCP autoload loaded: the poller arms when a scene opens
[fae] scene opened, arming the GE-MCP poller: nil
[GE-MCP] bridge armed. listener id=1  loop playing=true
[GE-MCP] mailbox: <editor AppData>/mcp_request.xml
[GE-MCP] event capture: selection (polled) + 5 engine hooks (save/clone/delete/file).
[GE-MCP] AUTOMATIC mode active -- commands will run on their own.
```

The scene-open event carries no file path when the scene comes from the
command line, so the listener prints `nil`. The poller does not use the
path.

### Result check in the probe

The upstream tools report a failure as text, not as an MCP error: the text
starts with `[ERR]`, `[ERROR]` or `[BLOCKED]`, or it is a no-answer
sentence such as "No response within 6s.". The 22:24 run showed that a
probe trusting only `is_error` passes every one of those. `probe.py` now
sets `result_failed` when the text starts with an error tag or contains a
no-answer sentence at the start of a line, and a failed result makes the
run fail. The tests in `tests/test_ge_mcp_fetch.py` pin both sides: the
22:24 texts fail, and successful texts that mention a tag or a similar
phrase further in still pass.

### Unit environment

A systemd user service inherits the user manager's environment, and
`systemd-run --setenv` only adds to it. The first `editor.py` passed its
variables that way, so every name of the manager (80 at 23:58) reached
the editor, among them GPU and Proton overrides set for other programs. The unit
command now starts with `env -i` and passes only `WINEPREFIX`,
`PROTONPATH` and the names in `editor.PASS_ENV`. The 23:58 run started
the editor this way on `fae-audit.i3d`; it compared variable names only,
never values:

| Process | Names | Names from the manager outside the allow-list |
| :--- | ---: | :--- |
| user manager | 80 | not applicable |
| unit main process (`umu-run`) | 13 | none |
| `editor.exe` | 97 | `DBUS_SESSION_BUS_ADDRESS`, `PWD`, `XDG_DATA_DIRS`: absent from the unit main process, so `umu-run` or a process it starts sets them |

The poller armed with the update loop playing, `ping_editor` returned the
editor's pong, and `editor.py stop` left the unit inactive.

### Audit transcript

After the tool listing, the probe made five read calls and two calls that
the launcher has to refuse. The two refusals exit 1 because their text
starts with `[ERR]`; in the 22:24 run the same refusals exited 0. The `stderr:` lines are the MCP
SDK's request log.

```text
## live scene audit 2026-11-30T22:56:34+0100
scene file: <fae checkout>/.cache/fae-scenes/fae-audit.i3d, 403 bytes
env: FAE_GE_APPDATA=<editor AppData>, FAE_GE_GAME_DIR unset

== list only at 22:56:34: probe (no call) -> rc 0
{
  "arguments": {},
  "call": null,
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": null,
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest

== ping_editor at 22:56:35: probe --call ping_editor -> rc 0
{
  "arguments": {},
  "call": "ping_editor",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "pong from GIANTS Editor",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== audit_ops scene at 22:56:36: probe --call audit_ops --args {"action": "scene"} -> rc 0
{
  "arguments": {
    "action": "scene"
  },
  "call": "audit_ops",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "[OK]\nscene audit: 2 nodes (1 TG, 0 shapes, 0 splines, 0 lights, 1 cameras)\nempty transform groups (excl. field structure): 0\nduplicate sibling names: 0 parent/name pair(s)\nout of bounds (beyond +-1280.0m): 0\nsuspicious scale (<0.01, >100 or negative): 0\n(lists capped; use find_nodes / node_info to chase individuals. clean_empty_groups can remove the empty TGs.)",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== audit_ops file_refs (scene-file hook) at 22:56:37: probe --call audit_ops --args {"action": "file_refs"} -> rc 0
{
  "arguments": {
    "action": "file_refs"
  },
  "call": "audit_ops",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "file_refs audit: 0 file reference(s), 0 MISSING\nall references resolve on disk -- safe to pack",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== i3d_query count (scene-file hook) at 22:56:38: probe --call i3d_query --args {"xpath": ".//Scene", "count_only": true} -> rc 0
{
  "arguments": {
    "count_only": true,
    "xpath": ".//Scene"
  },
  "call": "i3d_query",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "1 match(es) for .//Scene",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== i3d_query rows (scene-file hook) at 22:56:38: probe --call i3d_query --args {"xpath": ".//Scene", "limit": 5} -> rc 0
{
  "arguments": {
    "limit": 5,
    "xpath": ".//Scene"
  },
  "call": "i3d_query",
  "is_error": false,
  "ok": true,
  "problems": [],
  "result_failed": false,
  "result_text": "1 match(es) for .//Scene:\n  <Scene>",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== mod_ops desc, path outside the checkout (refusal expected) at 22:56:39: probe --call mod_ops --args {"action": "desc", "path": "/"} -> rc 1
{
  "arguments": {
    "action": "desc",
    "path": "/"
  },
  "call": "mod_ops",
  "is_error": false,
  "ok": false,
  "problems": [],
  "result_failed": true,
  "result_text": "[ERR] fae launcher: mod_ops reads fae-owned files inside the checkout only",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== audit_ops action off the list (launcher refusal expected) at 22:56:41: probe --call audit_ops --args {"action": "clean"} -> rc 1
{
  "arguments": {
    "action": "clean"
  },
  "call": "audit_ops",
  "is_error": false,
  "ok": false,
  "problems": [],
  "result_failed": true,
  "result_text": "[ERR] fae launcher allows audit_ops actions: scene, file_refs, textures, collisions, lights",
  "tools": "15 tools (the allow-list)"
}
stderr: Processing request of type ListToolsRequest
Processing request of type CallToolRequest

== editor_log GE-MCP lines, last 12
[GE-MCP] handled a command (successful) Time=22:54:51
[GE-MCP] handled a command (successful) Time=22:54:51
[GE-MCP] handled a command (successful) Time=22:54:51
[GE-MCP] handled a command (successful) Time=22:54:52
[GE-MCP] handled a command (successful) Time=22:54:53
[GE-MCP] handled a command (successful) Time=22:54:54
[GE-MCP] handled a command (successful) Time=22:56:35
[GE-MCP] handled a command (successful) Time=22:56:36
[GE-MCP] handled a command (successful) Time=22:56:36
[GE-MCP] handled a command (successful) Time=22:56:37
[GE-MCP] handled a command (successful) Time=22:56:38
[GE-MCP] handled a command (successful) Time=22:56:39

rcs: [0, 0, 0, 0, 0, 0, 1, 1]
```

## What it does not show

- The audit read one empty fae-owned scene. It shows the scene path
  conversion of ADR-0001 item 8 on a live editor, not the audit results on a
  real map.
- The tools that read live editor state report whatever scene is open; the
  launcher cannot tell a fae-owned scene from another one there (ADR-0001
  item 6, `tools/ge_mcp/README.md` section 7).
- The check covers the MCP tool interface only. The editor-side poller still
  runs any Lua that a local process of the same user writes to its mailbox
  (ADR-0001, Consequences). With the autoload script installed, the mailbox
  is armed on every scene the editor opens, not only after someone clicks
  the bridge script.
- The automatic start ran on one Linux host under Proton 10.0. It was not
  run on Windows. The deferred registration depends on the editor's startup
  script setting `HookType` and `addEventListener` as plain globals; if a
  later editor release changes that, the poller stays unarmed and
  `editor.py start` fails when its wait runs out, as it did at 22:47.
