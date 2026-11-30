<!-- SPDX-FileCopyrightText: 2026 Lusoris -->
<!-- SPDX-License-Identifier: EUPL-1.2 -->

# ge-mcp: read-only GIANTS Editor access for coding clients

The name ge-mcp ("gee-ee em-see-pee") comes from the upstream project: GE
for GIANTS Editor and MCP for the Model Context Protocol, the protocol that
coding clients use to call tools. This folder holds fae's launcher around
that upstream server. fae runs the server pinned and serves only read tools.
The decision record is
[docs/adr/0001-giants-editor-mcp.md](../../docs/adr/0001-giants-editor-mcp.md).

## 1. What and why

fae uses the editor for three development jobs:

- **Course and waypoint audits**: read editor splines, slopes and traffic
  splines.
- **Test map inspection**: audit fae's own test scenes before packing.
- **Census cross-check**: read and validate `modDesc.xml` files next to
  [docs/p01/fs25-census.md](../../docs/p01/fs25-census.md).

The upstream server can also write scenes and run any Lua in the editor. The
launcher [launch.py](launch.py) registers 15 inspection tools and nothing
else, so the tool list is the read-only boundary (section 5). It holds for
every MCP client, because the server enforces it.

## 2. Setup

1. **Fetch.** Run `python3 -I tools/ge_mcp/fetch.py` from the repository
   root. [fetch.py](fetch.py) clones the commit pinned in
   [pin.json](pin.json) into the git-ignored `.cache/ge-mcp/src` and checks
   every file's size and sha256 against the pin. It then builds
   `.cache/ge-mcp/venv` from the hashed lock [requirements.txt](requirements.txt)
   (`uv pip install --require-hashes --only-binary :all:`). It never runs
   upstream code.
2. **Environment.** Set two variables:
   - `FAE_GE_APPDATA` (required): the editor's AppData folder, the one that
     holds `editor_log.txt`. Under Proton it lies inside the Wine prefix.
   - `FAE_GE_GAME_DIR` (optional): the Farming Simulator 25 install folder.

   The launcher refuses to start when `FAE_GE_APPDATA` is unset, empty or
   not a folder (`test_require_env_refusals`).
3. **Editor side.** [editor.py](editor.py) installs the editor scripts and
   starts the editor, so nobody opens the Scripts menu. `start` needs a
   saved fae-owned scene under the git-ignored `.cache/fae-scenes/`
   folder. A fresh checkout holds none, so create and save one first (step
   4, **New scene**), then pass its path. The commands below use
   `fae-audit.i3d`, the scene of the ADR-0001 adoption check; put the name
   of the saved scene in its place:

   ```bash
   python3 -I tools/ge_mcp/editor.py install
   python3 -I tools/ge_mcp/editor.py start --scene .cache/fae-scenes/fae-audit.i3d
   python3 -I tools/ge_mcp/editor.py status
   ```

   The editor keeps running for the checks in section 4; stop it after
   them (section 4, **Cleanup**).

   - `install` checks the checkout against the pin, then copies
     `lua/ge_mcp_poller.lua` and the fae script
     [editor/fae_ge_mcp_autoload.lua](editor/fae_ge_mcp_autoload.lua) into
     the `scripts` folder under the editor's AppData folder.
   - `start` runs the editor of the version in the AppData folder name
     through `umu-run` and Proton as the systemd user unit
     `fae-giants-editor`, with the scene on its command line. The unit
     command starts with `env -i`, so the editor gets `WINEPREFIX`,
     `PROTONPATH` and the names in `PASS_ENV` (display, locale, Vulkan
     device and Proton log settings), not the user manager's environment
     (`test_unit_environment_is_only_the_allow_list`). The scene
     must be an `.i3d` file inside the checkout. `--restart` stops a running
     unit first. `start` succeeds when the editor log shows a fresh
     `[GE-MCP] bridge armed` line with the update loop playing, and fails
     early when the unit exits (`test_exited_unit_stops_the_wait_early`).
   - The autoload script is marked `AlwaysLoaded`, so the editor runs it at
     every start. It arms the poller each time a scene opens, never while it
     loads (`test_arms_nothing_while_loading`). The editor runs it before its
     own startup script defines the listener API, so it waits for that API
     through a temporary metatable on `_G`
     (`test_waits_for_hooks_then_arms_on_each_open`).
   - Proton comes from `FAE_GE_PROTONPATH`, or from the folder named by
     `FAE_GE_PROTON` (default `Proton 10.0`) in the Steam libraries.

   The upstream manual route still works: copy the poller into the
   `scripts` folder and start it from **Scripts → GE-MCP Bridge** in each
   editor session (upstream `INSTALL.md`, section B3).
4. **Steps no tool takes.** These stay with the operator:
   - **Editor install**: the installer download needs a sign-in to the
     GIANTS Developer Network with the operator's account. Once per editor
     version.
   - **Licence screens**: an install or a first start that asks to accept
     GIANTS' terms waits for the operator, because accepting terms is the
     operator's act. Once per install.
   - **New scene**: creating and saving a scene is a scene write. ADR-0001
     keeps every writer off the allow-list and never registers `run_lua`,
     so no fae tool can save a scene. Once per scene; a saved scene is
     reused.

## 3. Clients

[.mcp.json](../../.mcp.json) at the repository root is the project-scope
`mcpServers` file. It starts `.cache/ge-mcp/venv/bin/python -I
tools/ge_mcp/launch.py` and passes `FAE_GE_APPDATA` and `FAE_GE_GAME_DIR`
through `${VAR:-}` expansion. Its paths are relative, so the client must
start servers from the repository root. Codex, Gemini CLI, Antigravity,
opencode and Claude Code at local scope keep their own configuration files.
Each of them takes the same command, arguments and environment.

## 4. Check

| Check | Command | Expected |
| :--- | :--- | :--- |
| Checkout matches the pin | `python3 -I tools/ge_mcp/fetch.py check` | `ge-mcp fetch: check ok`, exit 0 |
| Served tool list | `.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py` | JSON report with 15 tools, `problems` empty, exit 0 |
| One call | `.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py --call ping_editor` | `result_text` holds the editor's pong, `result_failed` false |
| Editor scripts and unit | `python3 -I tools/ge_mcp/editor.py status` | `scripts` both `ok`, `unit` `active`, `last_armed` with `loop playing=true` |
| Tests | `python3 -I -m unittest discover -s tests -p 'test_ge_mcp_*.py'` | all pass; `test_ge_mcp_stub.py` replays the live check against a stub mailbox, without an editor |

**Cleanup.** After the checks, or once the tools are no longer needed,
stop the editor unit:

```bash
python3 -I tools/ge_mcp/editor.py stop
```

[probe.py](probe.py) refuses a tool off the allow-list before any process
starts. It checks that the server lists exactly the allow-list, with
`readOnlyHint` true on every tool, and prints one JSON report. It keeps the
tool list when a call later times out (`test_timeout_after_listing_keeps_listing`).
The upstream tools report failures as text, not as MCP errors, so the probe
also fails a call whose text starts with `[ERR]`, `[ERROR]` or `[BLOCKED]`
or carries an upstream no-answer sentence (`test_error_tag_in_text_is_not_ok`,
`test_bridge_timeout_text_is_not_ok`).

## 5. Allow-list

The 15 tools come from `ALLOW` in [launch.py](launch.py); the "group" column
is the upstream module under `ge_mcp/tools/`. Every text result and every
error message is masked before it leaves the server: the home folder becomes
`~`, in Linux and Wine drive form, and any Steam id becomes `<steam-id>`
(`test_mask_home_forms_and_steam_id`, `test_masked_error_hides_home`).

| Tool | Group | Reads | fae guard |
| :--- | :--- | :--- | :--- |
| `ping_editor` | core | poller liveness | masked |
| `get_events` | core | editor event buffer | `clear` forced to `False` (`test_get_events_fixed_to_no_clear`) |
| `get_selection` | nodes | selected scene nodes | masked |
| `get_scene_tree` | nodes | open scene graph | masked |
| `find_nodes` | nodes | open scene graph | masked |
| `node_info` | nodes | one scene node | masked |
| `list_splines` | splines | splines in the open scene | masked |
| `spline_info` | splines | one spline's geometry | masked |
| `terrain_stats` | terrain | height and slope inside a closed spline | masked |
| `audit_ops` | hygiene | scene, file references, textures, collisions, lights | actions `scene`, `file_refs`, `textures`, `collisions`, `lights` only; scene-file hook for `file_refs` and `textures` |
| `i3d_query` | hygiene | the saved scene file | scene-file hook |
| `traffic_ops` | traffic | traffic splines | actions `list`, `validate` only |
| `mod_ops` | assets | `modDesc.xml` and its file references | actions `desc`, `validate`, `placeable_validate` only; a given `path` must lie inside the checkout; scene-file hook when `path` is empty |
| `read_log` | vision | `editor_log.txt` | masked |
| `viewport_screenshot` | vision | engine render of the viewport | `mode` forced to `render` (`test_viewport_fixed_to_render`) |

**Scene-file hook.** `i3d_query`, `audit_ops` (`file_refs`, `textures`) and
`mod_ops` without a `path` read the saved scene file or its mod folder. They
first ask the editor for the scene filename. The launcher wraps that query in every group module
that holds the upstream `bridge` function (`patch_bridges`). It converts the
editor's Windows path to the host path through the Wine prefix and answers
only when the file lies inside this checkout. Otherwise the tool gets a
refusal (`test_scene_inside_root_reaches_tool_as_host_path`,
`test_scene_hook_refuses_foreign_scenes`). Action routing is refused before
the upstream function runs (`test_guard_refusals_never_reach_tool`).

## 6. Excluded tools

These are never registered (`test_writers_and_giants_tools_never_registered`,
plus the planted-registration runs in the pull request evidence):

- **Writers and arbitrary Lua**: `run_lua`, `setup`, `batch_ops`,
  `save_scene` and every other tool that changes the scene, the editor view
  or the camera.
- **Snippet tools**: `list_snippets` and its siblings, which serve the
  upstream snippet library. fae does not use it.
- **GIANTS material**: `read_script`, `list_scripts`, `xml_schema`,
  `search_api`, `api_signature`, `list_foliage_layers`. They return shipped
  editor scripts, the game's XML schemas, editor API text or names read from
  the game's `data` folder. fae never passes that material to hosted
  clients.
- **`mod_ops` actions `fruit_types` and `fill_types`**, for the same reason
  (name lists from the game's map configuration).

## 7. Hosted clients

While a hosted model is the client, open fae-owned scenes only. The
scene-file hook covers the tools that read the saved file. These tools read
the live editor state and report whatever scene is open:
`get_selection`, `get_scene_tree`, `find_nodes`, `node_info`,
`list_splines`, `spline_info`, `terrain_stats`, `audit_ops` (`scene`,
`collisions`, `lights`), `traffic_ops`, `viewport_screenshot`, `get_events`
and `read_log`.

## 8. Load-time defences

[launch.py](launch.py) runs these checks before any upstream import, in this
order:

1. **Pin check.** `pinlib.verify_tree` compares every pinned file's size and
   sha256 (`test_verify_tree_refuses_tampering`,
   `test_verify_tree_refuses_changed_bytes`). It refuses any entry the pin
   does not explain: a stale `__pycache__`, a planted package that would
   shadow a pinned module, a top-level module that would shadow the standard
   library, an empty folder or any symlink (`test_planted_package_shadows_pinned_module`,
   `test_verify_tree_refuses_unpinned_entries`,
   `test_verify_tree_refuses_symlinked_pinned_folder`).
2. **Source-only imports.** Upstream modules load from the checked `.py`
   bytes, with no bytecode read or written. A planted unchecked-hash `.pyc`
   is ignored (`test_planted_bytecode_is_ignored`).
3. **Exact registration.** `register` refuses a tool set with an extra or
   missing name (`test_register_refuses_extra_and_missing`). Every tool
   carries `readOnlyHint` true, `destructiveHint` false.

## 9. Residual risks

- **R1**: the editor poller runs any Lua that a local process of the same
  user writes to its mailbox file in the editor AppData folder. This is the
  upstream design. The allow-list bounds MCP clients, not local processes.
  With the autoload script installed, the mailbox is armed whenever the
  editor has a scene open.
- **R2**: the live-scene tools of section 7 report the open scene whatever
  its owner. The rule in section 7 is procedural.
- **R3**: the poller loads upstream helper Lua, which defines writer
  functions, into the editor state. No allow-listed tool calls them.
- **R4**: the venv packages (`mcp` and its dependencies) are hash-checked
  at install time only. A local process of the same user that changes files
  in `.cache/ge-mcp/venv`, or adds a `.pth` file there, runs code in the
  launcher. This is the same trust boundary as R1.

## 10. Windows note

On Windows the venv interpreter is `.cache\ge-mcp\venv\Scripts\python.exe`
(`fetch.venv_python`). `.mcp.json` therefore covers Linux and macOS. On
Windows, add a local-scope server entry with that command and the same
arguments and environment.

## 11. Pin update

1. Review the new upstream commit's source.
2. Check it out in `.cache/ge-mcp/src`.
3. Run `python3 -I tools/ge_mcp/fetch.py pin --tag <tag> --commit <sha>`.
   It refuses unless the checkout `HEAD` is that commit, then rewrites
   [pin.json](pin.json).
4. Rerun the tests and the probe.
5. Update section 5 and ADR-0001.

`test_pin_byte_identity` rebuilds the committed pin from the checkout and
compares it byte for byte.

## 12. Credit and licence

The upstream is giants-editor-mcp by MARVVV, at
`https://github.com/0h-MARVVV/giants-editor-mcp`, MIT licence. Its notice
reads "Copyright (c) 2026 MARVVV". Its `LICENSE` stays in the pinned
checkout and is hash-checked through `license.sha256` in [pin.json](pin.json).
fae copies no upstream code: [launch.py](launch.py) imports it at run time
from the git-ignored checkout. The files in this folder are EUPL-1.2.
