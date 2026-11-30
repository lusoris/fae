<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# ADR-0001 live check, 2026-11-30

This page holds the record behind the Linux check in
[ADR-0001](../0001-giants-editor-mcp.md). The check ran ge-mcp at commit
`8da37bc7202020948b5377ed8d44991113ce9ee3` against GIANTS Editor 10.0.14
under Proton 10.0 on the development host.

## How it ran

The client was a probe script run in the development session, not yet in
the tree. It did what the launcher of ADR-0001 item 3 will do:

- It set `GE_APPDATA` and `GE_GAME_DIR` before any upstream import.
- It imported the upstream tool modules from the pinned checkout, never
  `ge_mcp/server.py`.
- It registered the allow-list on an in-process `FastMCP` server, with
  `get_events` fixed to `clear=False` and `viewport_screenshot` fixed to the
  render mode.

The probe then talked to that server over an in-memory MCP client session
(`mcp` 1.30.0), not over stdio. It made three calls: `list_tools`, `run_lua`
(expected to be refused) and `ping_editor`. The adoption change replaces the
script with a launcher served over stdio and a probe in the tree.

The allow-list then held 16 tools. Since the check, `list_foliage_layers`
has moved off the hosted-safe list (ADR-0001 item 4), which now holds 15.

Paths below are replaced by placeholders: `<checkout>` is the pinned
upstream checkout, `<editor AppData>` is the editor's AppData folder inside
the Wine prefix, and `<temporary folder>` is a fresh folder made for the stub
run.

## Stub run, 21:07 CET

The stub run used a temporary mailbox answered by a stub poller thread,
with no editor running. The stub answers only the ping request and refuses
any other Lua.

```text
probe --stub at 2026-11-30T21:07:15+0100 python 3.14.10
mcp 1.30.0 src <checkout> GE_APPDATA <temporary folder>
bridge.GE_APPDATA <temporary folder> version <temporary folder name>
list_tools: 16 tools: audit_ops find_nodes get_events get_scene_tree get_selection i3d_query list_foliage_layers list_splines mod_ops node_info ping_editor read_log spline_info terrain_stats traffic_ops viewport_screenshot
call run_lua: isError=True text='Unknown tool: run_lua'
call ping_editor: isError=False text='pong from GIANTS Editor'
stub mailbox saw 1 request(s): ['return "pong from GIANTS Editor"']
verdict: PASS (0 failure(s))
```

## Live run, 21:18 CET

The operator had installed the editor and started the poller from the
Scripts menu. The probe used the editor's own mailbox.

```text
probe --live at 2026-11-30T21:18:31+0100 python 3.14.10
mcp 1.30.0 src <checkout> GE_APPDATA <editor AppData>
bridge.GE_APPDATA <editor AppData> version 10.0.14
list_tools: 16 tools: audit_ops find_nodes get_events get_scene_tree get_selection i3d_query list_foliage_layers list_splines mod_ops node_info ping_editor read_log spline_info terrain_stats traffic_ops viewport_screenshot
call run_lua: isError=True text='Unknown tool: run_lua'
call ping_editor: isError=False text='pong from GIANTS Editor'
verdict: PASS (0 failure(s))
```

## Editor-side read-back, 21:18:47 CET

Read on the host right after the live run: the editor's systemd user unit,
the checkout state, the hash of the poller script loaded into the editor,
the mailbox files left over, and the poller's lines in `editor_log.txt`.

```text
unit: active since Mon 2026-11-30 21:14:58 CET
pin: 8da37bc7202020948b5377ed8d44991113ce9ee3, dirty files: 0
poller sha256: e84032518106cf1bc01beb1c86e8a17b7e8be5c627a3039f33b7cc83e950c0a5
mailbox files left: 0
editor_log GE-MCP lines:
[GE-MCP] bridge armed. listener id=1  loop playing=true
[GE-MCP] mailbox: C:/users/steamuser/AppData/Local/GIANTS Editor 64bit 10.0.14/mcp_request.xml
[GE-MCP] event capture: selection (polled) + 5 engine hooks (save/clone/delete/file).
[GE-MCP] AUTOMATIC mode active -- commands will run on their own.
[GE-MCP] handled a command (successful) Time=21:18:31
```

## What it does not show

- No tool that reads a scene ran: the probe called only `list_tools`,
  `run_lua` and `ping_editor`. ADR-0001 item 8 (scene path conversion) is
  checked by the scene audit in the adoption change's live run.
- The check covers the tool interface only. It does not test the poller
  against a local process that writes Lua to the mailbox directly; ADR-0001
  records that risk under Consequences.
