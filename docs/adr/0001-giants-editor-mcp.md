<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# ADR-0001: GIANTS Editor MCP server as read-only development tooling

- **Status**: Accepted
- **Date**: 2026-11-30 (proposed and accepted; accepted with the adoption
  change in `tools/ge_mcp/`)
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
   Fetch places the marked byte-policy block last in `.git/info/attributes`,
   preserves local lines, and checks the effective attributes with Git.
   A journal of verified path and blob pairs lets a later fetch resume
   interrupted CRLF conversion repair. Before detach, a CRLF-only save with
   conversion disabled and no matching journal entry is preserved. If the
   first verification after detach finds only exact LF-to-CRLF replacements
   and no earlier repair ran or was pending, fetch restores the matching files
   and reports a repair count. Git discovers repository-local variable names with global
   and system config disabled. Each subsequent Git subprocess omits the
   reported names from the caller's environment.
2. **Hash-pinned dependencies.** `mcp` and its dependencies install into a
   dedicated virtual environment with `uv pip sync --require-hashes --only-binary :all:`.
   Fetch creates the virtual environment in an absent or empty folder
   and preserves nonempty incomplete environments for manual recovery.
   Fetch resolves the cache and venv locations before locking or modifying
   the cache and refuses a venv redirected by a symlink or junction.
   The launcher checks that its interpreter prefix and the cache venv
   refer to the same directory and verifies the dependency receipt under
   the lock beside the resolved venv.
3. **Read-only at the MCP tool interface, enforced in the server, not per
   client.** Every upstream group registers its functions with
   `mcp.tool()(fn)` over a `TOOLS` list (`ge_mcp/tools/__init__.py`,
   `ge_mcp/server.py`). A fae launcher registers an allow-list of read-only
   functions instead, so Codex, Gemini CLI, opencode and Claude Code see the
   same tool set. Dispatch caps outstanding calls, including waiters, and
   reserves independent admission and one worker for `read_log`.
   `GE_MCP_GROUPS` cannot do this alone: the upstream server
   always adds the `core` group, which holds `run_lua`. The allow-list bounds
   what an MCP client can ask for. It does not bound the editor-side poller,
   which runs any Lua that a process of the same user writes to its request
   file (see Consequences).
4. **Hosted-safe default list.** The default allow-list serves seven tools:
   `ping_editor`, `get_events`, `get_selection`, `i3d_query`, `mod_ops`,
   `read_log` and `viewport_screenshot`. On Linux the launcher pins
   screenshots to engine render mode, since window mode starts PowerShell. Six more
   read-only tools return GIANTS material (shipped editor scripts, the game's
   XML schemas, the editor API text, names read from the game's `data`
   folder): `read_script`, `list_scripts`, `xml_schema`, `search_api`,
   `api_signature` and `list_foliage_layers`, which reads the foliage XMLs a
   scene references under `$data`. They stay off while a hosted model is the
   client, under the same rule as the local GIANTS script archive: a local
   reference that is never copied, quoted or sent to a hosted lane. For the
   same reason the launcher limits `mod_ops`, which routes several actions
   through one tool, to `desc`, `validate` and `placeable_validate`, requires
   `path` in the served schema, and
   refuses `fruit_types` and `fill_types`, which return name lists from the
   game's map configuration files. The last read-only tool, `list_snippets`,
   lists the upstream snippet library, which fae does not use. The launcher
   pins `get_events` to `clear=False`, so a client never wipes the
   editor's event buffer. The pinned Lua for `get_scene_tree`, `find_nodes`,
   `node_info`, `list_splines`, `spline_info`, `terrain_stats`, `audit_ops`
   and `traffic_ops` reaches recursive scene helpers. Those tools stay off
   until fae ships iterative helpers with a node budget.
5. **Machine paths stay out of git.** `.mcp.json` passes `FAE_GE_APPDATA`
   (the editor's AppData folder) and `FAE_GE_GAME_DIR` (the game folder)
   through `${VAR:-}` expansion (Claude Code MCP documentation). The launcher
   refuses to start without an existing AppData folder. Before any upstream
   import it sets the upstream `GE_APPDATA` and `GE_GAME_DIR` from them,
   because the upstream bridge reads `LOCALAPPDATA` at import time when
   `GE_APPDATA` is unset. The game folder is optional; upstream resolves
   `$data` references through it.
6. **fae-owned scenes only.** For each live selection or screenshot call,
   the launcher queries scene ownership before and after the read under
   one mailbox lock. It withholds the result for blank, foreign or changed
   scenes. Event and log history use their own verified scene checkpoint.
   Tools that read saved files also require the resolved path to be inside fae.
7. **Home folder masked in results.** The launcher and probe resolve the
   home once at startup with strict resolution and a deadline. The resolved
   home must be an existing folder. The logical and resolved paths must be
   absolute with a component beyond the root,
   must use only ASCII letters, digits, `.`, `_`, `-` and space in path
   components, and must not contain a `userdata` folder, ignoring case.
   The launcher, probe and editor reject `.`, `..` and empty interior
   components in the configured home before path normalization. They allow
   one trailing separator (`test_home_start_refuses_raw_dot_and_empty_components`,
   `test_editor_refuses_raw_home_aliases`).
   Local refusals name the rule without exposing a user path. An OS failure
   reports the exception class and symbolic errno. Non-ASCII homes
   are refused because the masker cannot cover every escaped or normalised
   spelling (`test_home_start_refuses_disallowed_components`,
   `test_home_start_refuses_userdata`, `test_home_start_refuses_symlink_loop`,
   `test_home_start_refuses_regular_file`).
   The masker is the second barrier. It masks Steam IDs before replacing the
   startup home spellings with `~` in Linux, Windows and Wine forms, comparing
   path components after Unicode NFD normalisation and case folding
   (`test_mask_steam_ids_before_home`,
   `test_home_start_accepts_and_masks_unc_child`). The emitter uses checked
   diagnostics and exception kinds for failures. For tagged upstream replies
   it keeps the registered tool name and tag. The upstream stderr writer
   permits the pinned tool-count line. Warnings, exception logs and uncaught
   hooks withhold raw exception text. The masker covers every diagnostic
   (`test_tagged_upstream_replies_withhold_details`,
   `test_stderr_only_allows_the_pinned_print_shape`,
   `test_mask_home_before_exception_and_log_formatting`,
   `test_uncaught_process_and_daemon_thread_errors_are_masked`).
8. **Scene paths converted for the Linux host.** Under Proton the editor
   reports the open scene as a Windows path (`getSceneFilename()`), which
   upstream passes to the host file system unchanged. The launcher
   converts it to the host path of the Wine prefix before `i3d_query`
   reads the scene. The launcher wraps the upstream `bridge` in every tool
   module that imports it. For the scene filename query, it finds the Wine prefix
   that holds the AppData folder, maps the drive letter through that
   prefix's `dosdevices` link and resolves symlinks. It returns the host path
   only when the file lies inside the fae checkout; any other scene gets a
   refusal. The launcher strictly resolves the converted `mod_ops` path once,
   checks that value against the checkout and passes it upstream
   (`test_mod_path_resolves_once_before_using_it_upstream`).
9. **Pin checked at every start.** Before any upstream import the launcher
   loads a bounded regular pin file, checks its relative POSIX names and
   file metadata, compares the size and SHA-256 of every pinned file, and
   refuses any file, folder or symlink the pin does not explain. It then
   imports upstream modules from source only, with no bytecode read or
   written. Neither a planted module nor a stale `.pyc` can then run instead
   of the reviewed bytes.
10. **Editor start without hand steps.** `tools/ge_mcp/editor.py` copies
    the pinned poller and a fae autoload script into the editor's AppData
    scripts folder, checking the poller against the pin. It then starts the
    editor as a systemd user unit with a fae-owned scene on the command
    line, and waits until the editor log shows the poller armed or the unit
    exits. The autoload script is marked `AlwaysLoaded`, so the editor runs
    it at every start. It arms nothing while it loads, because sourcing the
    poller before any scene exists crashed the editor. Instead it registers
    one scene-open listener, and that listener sources the poller. The
    editor runs AppData scripts before its own startup script, which defines
    the listener API, so the autoload script waits for that API through a
    temporary metatable on `_G`, which it removes once it has registered. It
    leaves alone a metatable that something else set.

Setup, client configuration, the allow-list table and the residual risks
are in [tools/ge_mcp/README.md](../../tools/ge_mcp/README.md).

Write tools, camera tools and arbitrary Lua need a new record that supersedes
this one.

## Consequences

- **Positive**: Clients can inspect the live selection and viewport, query
  the saved scene, and check `modDesc.xml` from the same toolset.
  No third-party code enters the fae tree; the pin, the allow-list and the
  dependency hashes are reviewable in one place.
- **Negative**: The upstream has one maintainer, 3 stars and no commits since
  2026-07-06, and its author has not tested Linux. GIANTS Editor 10.0.14 is
  newer than the 10.0.13 the author tested. The poller runs any Lua written
  to its request file by any process of the same user, for as long as it is
  loaded, so the allow-list is no boundary against a local process of that
  user. With the autoload script of item 10 installed, the poller is
  loaded at every scene open, so this exposure lasts whenever the editor
  has a scene open, not only after someone starts the bridge by hand.
  Isolating the poller, for example by running the editor as a separate
  user or in a sandbox, is out of scope for this record. The venv
  packages are hash-checked when they are installed, not at every start, so
  a local process of that user that changes them also runs code in the
  launcher; this is the same trust boundary. If the editor switches away
  and back between the queries in item 6, both can verify the original
  scene even though the read ran against another one. The upstream
  repository carries notes from inspecting the editor
  binary and function signatures mined from game scripts; fae copies none of
  it.
- **Linux check, 2026-11-30**: GIANTS Editor 10.0.14 runs on the development
  host under Proton 10.0, started through `umu-run` as a systemd user unit
  with Vulkan pinned to one GPU. The operator installed it and started the
  poller from the Scripts menu (both operator acts). The poller reported
  automatic mode. A client built on the allow-list as it stood then (15
  tools plus `list_foliage_layers`) ran against the live editor at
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
- **Adoption check, 2026-11-30**: the adoption change carries the launcher,
  `.mcp.json` with the pin, the upstream licence notice and 142 tests. The
  tests turn red when `run_lua` or `list_foliage_layers` is planted into
  the allow-list, and when the editor start or the probe's result check is
  broken on purpose. On the Linux host, `editor.py` started the editor with
  the fae-owned scene `fae-audit.i3d` and armed the poller with no hand
  step. A scene audit through the launcher read the scene and its saved
  file, which checks item 8, and the launcher refused a path outside the
  checkout and an `audit_ops` action off its list. An earlier run, made
  before the poller was armed, showed that the upstream tools report
  failures as text and that the probe passed them: the probe now fails a
  call whose text starts with an error tag or carries a no-answer
  sentence. The record, with the transcript and the planted runs, is in
  [0001/adoption-check-2026-11-30.md](0001/adoption-check-2026-11-30.md).
