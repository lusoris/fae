<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# ADR-0001: GIANTS Editor MCP server as read-only development tooling

- **Status**: Proposed
- **Date**: 2026-11-30
- **Authors**: fae maintainers

## Context

fae needs to look into GIANTS Editor 10 scenes during development, for three
jobs:

- **Waypoint audits**: check spline geometry, slopes and traffic splines of a
  test course against the terrain it runs on.
- **Test map**: audit a fae-owned test map (file references, scene structure)
  before it is packed.
- **Census**: read mod descriptions and validate `modDesc.xml` files, next to
  the read-only census in [docs/p01/fs25-census.md](../p01/fs25-census.md).

A Model Context Protocol (MCP) server lets a coding client read a running
editor through tool calls instead of screenshots and guesswork. Three
candidates were named or found. The facts below were checked on 2026-11-30
between 11:30 and 11:38 CET, from the GitHub API for the two public
repositories and from the publisher's product and membership pages for the
closed one.

| | ge-mcp | FSMW Editor MCP | TTSim-MCP |
| :--- | :--- | :--- | :--- |
| What it is | MCP server for GIANTS Editor 10, Python package `ge-mcp` | MCP server and skill for GIANTS Editor 10 by FS Modworks (FSMW) | MCP server for Tabletop Simulator (Steam app 286160), not GIANTS Editor |
| Source | public: `github.com/0h-MARVVV/giants-editor-mcp`, tag `v1.0.1` = commit `8da37bc7202020948b5377ed8d44991113ce9ee3`, also `main` at check time | closed: zip download after sign-in at fsmodworks.com, version 0.2.1 of 2026-10-11 | public: `github.com/PeterPeet/Claude-TTSim-MCPServer`, 25 commits from 2026-10-04 to 2026-10-05 |
| Licence | MIT (`LICENSE` at that commit) | FSMW Asset Licence 1.0: use and change allowed, passing the package on forbidden | GPL-3.0 |
| Cost | none | Fundator membership tier only: EUR 197.00 one-time, a founder price for the first 100 buyers | none |
| Tested editor and host | GIANTS Editor 10.0.13 on Windows (README); Linux untested | GIANTS Editor 10 on Linux under Proton, daily; Windows test pending (product page) | not applicable |
| Tools | 60 in 12 groups (`docs/TOOLS.md`; the README says 59) | 22 (product page; its FAQ still says 16) | about 12 board-game tools (README) |
| Read vs write | 22 read-only; 38 write the scene, run Lua or change the editor view; scene writes preview by default and apply with `commit=true` | read and write mixed; scenes always open as a copy, and there is no save tool (product page) | not applicable |
| Host footprint | Python 3.10+, the `mcp` package (unpinned upstream: `mcp>=1.2`), one Lua poller started from the editor's Scripts menu each session, mailbox files in the editor's AppData folder; window screenshots call PowerShell and work on Windows only | Python 3.10+, one bridge script in the editor, a work folder, a config file, a Proton launcher | not applicable |
| Fit: waypoint audits | `list_splines`, `spline_info`, `terrain_stats` (height and slope inside a closed spline), `traffic_ops validate` (pairing, direction, dead ends) | terrain height sampling, slope debug view, scene tree | none |
| Fit: test map | `audit_ops` (scene, file references, textures, collisions, lights), `i3d_query` on the saved file; building the map needs write tools | opens scenes as copies, places and moves objects | none |
| Fit: census | `mod_ops desc` and `validate` for `modDesc.xml` and its file references | asset index of the local install; no mod description check listed | none |

The TTSim-MCP entry was named as a GIANTS Editor candidate because its Glama
directory listing describes "59 tools for terrain editing, field creation,
asset placement, map audits". The repository has served Tabletop Simulator
since its first commit, and the description matches the ge-mcp README
instead. TTSim-MCP is therefore out of scope.

FSMW Editor MCP has the strongest safety model (scenes as copies, no save
tool) and the only vendor-tested Linux path; fae's own Linux check of ge-mcp
is recorded under Consequences. Its licence is not open, its source is not
public, and it needs a paid membership.

## Decision

Adopt ge-mcp at commit `8da37bc7202020948b5377ed8d44991113ce9ee3` as
project-scoped stdio tooling, read-only by default:

1. **Pinned checkout, not a package install.** The upstream package ships
   `ge_mcp/` only; the server reads `lua/ge_mcp_helpers.lua`,
   `known_functions.json` and `snippets/` relative to its checkout, so a
   `pip` or `uvx` install from git loses them. A fae fetch step clones the
   pinned commit into a git-ignored cache and refuses any other `HEAD`.
2. **Hash-pinned dependencies.** `mcp` and its dependencies install into a
   dedicated virtual environment with `uv pip install --require-hashes`
   (`uv run --with-requirements` documents no hash check in uv 0.13.10).
3. **Read-only at the MCP tool interface, enforced in the server, not per
   client.** Every upstream group registers its functions with
   `mcp.tool()(fn)` over a `TOOLS` list (`ge_mcp/tools/__init__.py`,
   `ge_mcp/server.py`). A fae launcher registers an allow-list of read-only
   functions instead, so Codex, Gemini CLI, opencode and Claude Code see the
   same tool set. `GE_MCP_GROUPS` cannot do this alone: the upstream server
   always adds the `core` group, which holds `run_lua`. The allow-list bounds
   what an MCP client can ask for. It does not bound the editor-side poller,
   which runs any Lua that a process of the same user writes to its request
   file (see Consequences).
4. **Hosted-safe default list.** The default allow-list holds the 15 tools
   that read the open scene, its mod and the editor log: `ping_editor`,
   `get_events`, `get_selection`, `get_scene_tree`, `find_nodes`,
   `node_info`, `list_splines`, `spline_info`, `terrain_stats`,
   `audit_ops`, `i3d_query`, `traffic_ops`, `mod_ops`, `read_log`,
   `viewport_screenshot`. On Linux the launcher pins `viewport_screenshot` to
   the engine render mode, since the window mode starts PowerShell. Six more
   read-only tools return GIANTS material (shipped editor scripts, the game's
   XML schemas, the editor API text, names read from the game's `data`
   folder): `read_script`, `list_scripts`, `xml_schema`, `search_api`,
   `api_signature` and `list_foliage_layers`, which reads the foliage XMLs a
   scene references under `$data`. They stay off while a hosted model is the
   client, under the same rule as the local GIANTS script archive: a local
   reference that is never copied, quoted or sent to a hosted lane. For the
   same reason the launcher limits `mod_ops`, which routes several actions
   through one tool, to `desc`, `validate` and `placeable_validate`, and
   refuses `fruit_types` and `fill_types`, which return name lists from the
   game's map configuration files. The last read-only tool, `list_snippets`,
   lists the upstream snippet library, which fae does not use.
5. **Machine paths stay out of git.** `.mcp.json` reads the editor's AppData
   folder and the game folder from environment variables (`${VAR}` expansion,
   Claude Code MCP documentation). Linux needs both, because the upstream
   bridge reads `LOCALAPPDATA` at import time when `GE_APPDATA` is unset.
6. **fae-owned scenes only.** With a hosted client attached, the editor opens
   fae's own test scenes, not base-game maps, and `mod_ops` and `audit_ops`
   point at fae-owned files only.
7. **Home folder masked in results.** The launcher replaces the host home
   folder with `~` in every text result before it leaves the server, in its
   Linux form and in its Wine drive form (`Z:` with either slash). Editor logs
   and file-reference audits otherwise carry local paths to the client.
8. **Scene paths converted for the Linux host.** Under Proton the editor
   reports the open scene as a Windows path (`getSceneFilename()`), which
   `i3d_query`, `audit_ops` and `mod_ops` pass to the host file system
   unchanged, so they cannot find the file. The launcher converts that path
   to the host path of the Wine prefix before those tools read it. The
   adoption change picks the conversion method.

Write tools, camera tools and arbitrary Lua need a new record that supersedes
this one.

## Consequences

- **Positive**: Scene audits, spline and slope reads, traffic-spline
  validation and `modDesc.xml` checks become tool calls with logged results.
  No third-party code enters the fae tree; the pin, the allow-list and the
  dependency hashes are reviewable in one place.
- **Negative**: The upstream has one maintainer, 3 stars and no commits since
  2026-07-06, and its author has not tested Linux. GIANTS Editor 10.0.14 is
  newer than the 10.0.13 the author tested. The poller runs any Lua written
  to its request file by any process of the same user, for as long as it is
  loaded, so the allow-list is no boundary against a local process of that
  user. Isolating the poller, for example by running the editor as a
  separate user or in a sandbox, is out of scope for this record. The
  upstream repository carries notes from inspecting the editor
  binary and function signatures mined from game scripts; fae copies none of
  it.
- **Linux check, 2026-11-30**: GIANTS Editor 10.0.14 runs on the development
  host under Proton 10.0, started through `umu-run` as a systemd user unit
  with Vulkan pinned to one GPU. The operator installed it and started the
  poller from the Scripts menu (both operator acts). The poller reported
  automatic mode. A client built on the allow-list as it stood then (the 15
  tools of item 4 plus `list_foliage_layers`) ran against the live editor at
  21:18 CET:
  - `list_tools` returned exactly those 16 tools.
  - A `run_lua` call was refused as an unknown tool.
  - `ping_editor` was answered by the editor, which logged one handled
    command and left the mailbox empty.

  The transcript, the editor-side read-back and an earlier run of the same
  client against a stub mailbox are in
  [0001/live-check-2026-11-30.md](0001/live-check-2026-11-30.md). One
  earlier start ended on its own after six minutes, before the poller was
  loaded. Its log stops at the editor's update check, and the cause is not
  known yet.
- **Open before Accepted**: the adoption change (`.mcp.json` with the pin,
  the allow-list launcher, its tests and the upstream licence notice) carries
  the live check as a script, with a stub test that replays it without an
  editor. Its live run adds one scene audit on the Linux host, which checks
  item 8. The record moves to Accepted with that change.
