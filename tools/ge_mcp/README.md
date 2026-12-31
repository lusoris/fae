<!-- SPDX-FileCopyrightText: 2026 Lusoris -->
<!-- SPDX-License-Identifier: EUPL-1.2 -->

# ge-mcp: read-only GIANTS Editor access for coding clients

The name ge-mcp ("gee-ee em-see-pee") comes from the upstream project: GE
for GIANTS Editor and MCP for the Model Context Protocol, the protocol that
coding clients use to call tools. This folder holds bullshift's launcher around
that upstream server. bullshift runs the server pinned and serves only read tools.
The decision record is
[docs/adr/0001-giants-editor-mcp.md](../../docs/adr/0001-giants-editor-mcp.md).

## 1. What and why

bullshift uses the editor for three development jobs:

- **Course and waypoint audits**: read editor splines, slopes and traffic
  splines.
- **Test map inspection**: audit bullshift's own test scenes before packing.
- **Census cross-check**: read and validate `modDesc.xml` files next to
  [docs/p01/fs25-census.md](../../docs/p01/fs25-census.md).

The upstream server can also write scenes and run any Lua in the editor. The
launcher [launch.py](launch.py) registers seven inspection tools and nothing
else, so the tool list is the read-only boundary (section 5). It holds for
every MCP client, because the server enforces it.

## 2. Setup

1. **Fetch.** Needs uv 0.8.18 or newer (`uv venv --no-clear`, added in
   0.8.18). Run `python3 -I tools/ge_mcp/fetch.py` from the repository
   root. [fetch.py](fetch.py) clones the commit pinned in
   [pin.json](pin.json) into the git-ignored `.cache/ge-mcp/src` and checks
   every file's size and sha256 against the pin. It then syncs
   `.cache/ge-mcp/venv` to the hashed lock [requirements.txt](requirements.txt)
   (`uv pip sync --require-hashes --only-binary :all:`, removing packages the
   lock does not list). Fetch invalidates the previous sync receipt before
   changing the venv and publishes the digest of the lock only after a
   successful sync. A complete venv is reused only when the previous receipt
   is a regular file (not a symlink or FIFO) that names the current lock
   (`test_symlinked_receipt_rebuilds_the_venv`,
   `test_fifo_receipt_rebuilds_the_venv_without_blocking`). Otherwise fetch
   deletes it and rebuilds it, so every installed wheel was checked against
   the current lock's hashes; a sync of the same version could otherwise keep
   a wheel installed under older hashes
   (`test_changed_lock_hashes_rebuild_the_venv`,
   `test_unknown_lock_origin_rebuilds_the_venv`,
   `test_failed_rebuild_leaves_no_receipt`). The launcher requires its
   interpreter prefix and the cache venv to refer to the same directory. It takes the dependency lock
   and checks the receipt beside the physical venv before importing MCP
   (`test_failed_dependency_sync_blocks_launcher_start`,
   `test_symlinked_venv_uses_its_physical_lock_and_receipt`). Launchers hold a
   shared dependency lock on POSIX until their tool workers finish. Fetch
   waits at most two seconds for the exclusive lock before updating an
   existing checkout or syncing the venv. On platforms using
   `msvcrt`, one launcher can run at a time
   (`test_main_composes_bridges_and_keeps_verified_helper`).
   Fetch never runs
   upstream code. A fresh clone checks out the pinned bytes and verifies the
   worktree in a temporary sibling folder before publishing `src`
   (`test_fresh_clone_publishes_only_after_checkout_and_verification`). A
   failed clone leaves nothing behind unless cleanup fails, in which case
   fetch reports the cleanup failure after the clone error
   (`test_failed_clone_leaves_no_partial`, `test_failed_clone_reports_cleanup_failure`).
   Checkout refuses to overwrite an ignored file that the new pin tracks
   (`test_checkout_refuses_ignored_file_from_next_pin`).
   Fetch keeps local lines in their original order, atomically places
   its marked policy block last in `.git/info/attributes`, and checks the
   effective conversion attributes with Git before writing tracked files
   (`test_repair_moves_managed_policy_after_conflicting_local_rule`,
   `test_fetch_refuses_nonmatching_effective_attributes_before_checkout`).
   Before disabling checkout conversion, fetch records affected paths and
   their verified blob IDs in `.cache/ge-mcp/checkout-repair.json`.
   An interrupted repair resumes only if the recorded paths still contain
   pinned or verified CRLF bytes
   (`test_interrupted_crlf_repair_retries_and_preserves_a_later_edit`). With
   conversion disabled and no matching repair entry, an EOL-only save found
   before detach is preserved and fetch refuses to update
   (`test_crlf_only_edit_with_conversion_disabled_is_preserved`). The
   post-detach verification fallback, when no earlier repair ran or was
   pending, has one overwrite case. If the rest of the checkout verifies,
   the index has no staged changes and the checkout policy in force can
   write CRLF for the path, a pinned text file whose saved bytes equal the
   pinned bytes with every LF replaced by CRLF is restored and included in
   the repair count on stderr. No other local edit qualifies for a rewrite
   (`test_post_checkout_conversion_is_named_only_when_the_policy_can_produce_it`,
   `test_post_checkout_crlf_and_content_edit_is_preserved`,
   `test_post_checkout_verification_refuses_unpinned_entry_without_repair`,
   `test_repair_preserves_unrelated_save_after_attribute_checks`). Fetch
   writes `* -text -eol` last in `.git/info/attributes` and turns off
   `core.autocrlf` before it detaches, so no policy in the checkout can
   produce CRLF afterwards: under that policy a post-detach save that differs
   from the pin only by line endings is a local edit, is never rewritten and
   blocks the update
   (`test_post_checkout_eol_only_save_is_refused_under_the_byte_policy`).
   A fresh clone retires a repair journal left by an earlier, removed
   checkout under the cache lock, in the same step that publishes the new
   checkout; a clone that fails before the journal is retired, a failed journal
   removal included, keeps the journal and publishes nothing, and if the
   publishing rename fails after the journal is retired the journal of the
   removed checkout is gone and nothing is published; resuming
   an existing checkout keeps its journal until repaired
   (`test_fresh_fetch_retires_a_stale_repair_journal_under_the_cache_lock`,
   `test_failed_fresh_clone_keeps_the_journal_and_publishes_nothing`,
   `test_failed_journal_removal_keeps_the_journal_and_publishes_nothing`,
   `test_failed_publish_rename_retires_the_journal_and_publishes_nothing`,
   `test_resuming_an_existing_checkout_keeps_its_journal_until_repaired`).
   Keep other writers out of the cache during fetch. A save to a selected
   path between its final check and rewrite can still be overwritten.
   A changed executable bit also blocks repair. If Git has
   `core.fileMode=false`, fetch reports that it skipped the mode comparison
   (`test_crlf_repair_refuses_executable_bit_edit`).
   An existing folder that
   is not the top of its own git checkout is refused with a hint to remove
   it (`test_existing_checkout_must_be_its_own_repository`). Fetch uses
   `uv venv --no-clear` to create the venv in an absent or empty folder.
   If a nonempty folder holds an incomplete venv, fetch leaves it in place
   and stops; move it aside and rerun fetch. A complete venv whose receipt
   is absent or names another lock is deleted and rebuilt, as described
   above. Fetch resolves the cache and venv paths before taking a lock or
   changing the checkout. It refuses a symlink or junction that redirects
   the venv (`test_non_venv_directory_is_preserved`,
   `test_pyvenv_cfg_alone_does_not_authorize_rebuilding`,
   `test_fetch_refuses_linked_venv_before_checkout_mutations`,
   `test_fetch_refuses_venv_indirection_without_symlink_type`).
   Fetch asks Git for its repository-local environment names once with the
   global and system config disabled and only `PATH` and `SystemRoot`
   carried over when present. It removes the reported names from all
   subsequent Git subprocess environments so an inherited
   `GIT_DIR` or `GIT_INDEX_FILE` cannot redirect the operation
   (`test_fresh_fetch_ignores_another_git_dir`,
   `test_fresh_fetch_ignores_alternate_index`).
   The bullshift tools run only `git`, `uv`, `systemctl` and `systemd-run`
   (`test_runner_refuses_other_programs`).
2. **Environment.** Set two variables:
   - `BULLSHIFT_GE_APPDATA` (required): the editor's AppData folder, the one that
     holds `editor_log.txt`. Under Proton this path may be a symlink into the
     Wine prefix. The launcher checks lexical ancestors first, which keeps
     a symlinked `drive_c` working, then checks the resolved ancestors.
     For `editor.py start`, use the name `GIANTS Editor 64bit <version>`
     for the symlink so the editor version can be read from it.
   - `BULLSHIFT_GE_GAME_DIR` (optional): the Farming Simulator 25 install folder.

   The launcher refuses to start when `BULLSHIFT_GE_APPDATA` is unset, empty or
   not a folder (`test_require_env_refusals`). [editor.py](editor.py) reads
   only `BULLSHIFT_GE_APPDATA`, so a stale `BULLSHIFT_GE_GAME_DIR` does not block it
   (`test_stale_game_dir_does_not_block`).
3. **Editor side.** [editor.py](editor.py) installs the editor scripts and
   starts the editor, so nobody opens the Scripts menu. `start` takes an
   existing bullshift-owned `.i3d` file whose resolved path stays inside this
   checkout. The git-ignored `.cache/bullshift-scenes/` folder is the suggested
   place to save it. A fresh checkout holds none, so `scene --new` writes
   an empty one there first. The commands below use `bullshift-audit.i3d`, the
   scene of the ADR-0001 adoption check; put another name in its place for
   a second scene:

   ```bash
   python3 -I tools/ge_mcp/editor.py scene --new bullshift-audit
   python3 -I tools/ge_mcp/editor.py install
   python3 -I tools/ge_mcp/editor.py start --scene .cache/bullshift-scenes/bullshift-audit.i3d
   python3 -I tools/ge_mcp/editor.py status
   ```

   The editor keeps running for the checks in section 4; stop it after
   them (section 4, **Cleanup**).

   - `scene --new NAME` writes `.cache/bullshift-scenes/NAME.i3d`: an empty
     i3D 1.6 scene with the Asset, Files, Materials, Shapes and Scene
     elements of an editor-saved empty scene and no Export element naming
     the editor (`test_new_scene_matches_the_editor_saved_shape`). It needs
     no editor, settings, pin or lock (`test_new_scene_on_fresh_checkout`).
     It never replaces a file: it writes a staging file and links it to
     the name, which fails at any existing entry, and a failure removes
     only the staging file (`test_cleanup_never_removes_a_replacement_scene`).
     It makes and opens each scene folder part relative to the one above
     it without following a symlink, so a part swapped in during the run
     is refused too (`test_scene_folder_part_swapped_after_mkdir_is_not_followed`).
     Before and after the link it re-opens the folder path from the
     checkout without following symlinks and refuses when the folder it
     writes into is no longer there. Before the link, nothing is linked and
     only the staging file is removed, best effort: if that removal fails,
     the staging file stays in the moved folder
     (`test_scene_folder_moved_before_staging_is_refused`,
     `test_failed_staging_cleanup_keeps_only_the_staging_file`). After the
     link, the scene stays in the moved folder, because it never removes
     the scene name: a name can be replaced between any check and a
     removal (`test_scene_folder_moved_at_the_link_keeps_the_scene_there`,
     `test_scene_folder_replaced_during_write_is_refused`,
     `test_moved_folder_keeps_a_scene_it_did_not_write`,
     `test_moved_folder_refusal_never_unlinks_the_scene_name`). A move
     after the final check cannot be detected.
     It refuses a symlinked scene folder, and takes 1 to 64 ASCII letters,
     digits, `_` and `-` starting
     with a letter or digit, not a Windows device name
     (`test_existing_scene_is_never_replaced`,
     `test_symlinked_scene_folder_is_refused`, `test_bad_names_are_refused`,
     `test_name_length_boundaries`). The editor loading such a scene has no
     live check yet; until it has, a scene saved in the editor (step 4,
     **New scene**) is the fallback when `start` refuses it.
   - `install` reads `lua/ge_mcp_poller.lua` once and checks the captured
     bytes against the pin. It refuses a snapshot larger than the launcher
     snapshot limit or the opened source file
     (`test_install_refuses_snapshot_size_above_limit`). It writes those bytes
     and the bullshift script
     [editor/bullshift_ge_mcp_autoload.lua](editor/bullshift_ge_mcp_autoload.lua) into
     the `scripts` folder under the editor's AppData folder. Each file is
     flushed and synced before replacement. On POSIX the installed scripts
     become mode 0600. The editor runs as the same user. A link, junction or
     file at `scripts` is refused before any write, so a copy never lands in
     another folder (`test_linked_scripts_folder_is_refused_before_any_write`,
     `test_scripts_file_is_refused_and_a_plain_folder_installs`).
   - `start` runs the editor of the version in the AppData folder name
     through `umu-run` and Proton as the systemd user unit
     `bullshift-giants-editor`, with the scene on its command line. The unit
     command starts with `env -i`, so the editor gets `WINEPREFIX`,
     `PROTONPATH` and the names in `PASS_ENV` (display, locale, Vulkan
     device and Proton log settings), not the user manager's environment
     (`test_unit_environment_is_only_the_allow_list`). The scene
     must be an `.i3d` file inside the checkout (resolved before its suffix
     and checkout bounds are checked, with no literal `\` on POSIX;
     `test_bullshift_scene_resolves_before_suffix_and_accepts_valid_alias`,
     `test_windows_path_refuses_literal_backslash_in_basename`). `--restart`
     stops a running unit first. On Linux `start` needs systemd 254 or later
     (`systemd-run --expand-environment=no`): it runs `systemd-run
     --version`, the same launcher name the unit launch uses, not
     `systemctl --version`, before any stop or log rotation and refuses an
     older `systemd-run`, or one
     without a parsable version, with an upgrade hint
     (`test_systemd_minimum_is_checked_before_any_stop`,
     `test_systemd_minimum_reads_the_launcher_not_systemctl`,
     `test_systemd_minimum_and_newer_start`). `--wait` sets one deadline for startup reads,
     systemd calls and readiness in whole
     seconds (`POLL_S` = 2 s to `MAX_WAIT` = 3600 s, default `DEFAULT_WAIT` =
     240 s; values outside `2..3600` exit 2 before touching the unit,
     `test_wait_below_poll_interval_is_a_usage_error`,
     `test_wait_upper_bound_and_overflow_are_usage_errors`). Usage
     diagnostics use fixed text before any filesystem lookup
     (`test_usage_does_not_render_a_partial_argv_value`).
     Strict home resolution shares the `--wait` deadline for start and gets
     `DEFAULT_WAIT` for install, stop and status. A resolution timeout
     returns exit 1 and a JSON error before any systemd call
     (`test_stalled_home_resolution_respects_command_deadline`,
     `test_home_resolution_just_before_deadline_uses_original_budget`). The
     configured home cannot contain `.`, `..` or empty interior components.
     One trailing separator is allowed (`test_editor_refuses_raw_home_aliases`).
     Each startup systemd call gets the time left in the `--wait` budget, capped at
     `SYSTEMCTL_TIMEOUT`. Start checks the deadline before stopping a running
     editor and before rotating its log. Failed-start cleanup has its own
     systemd timeouts (`test_query_budget_boundaries`,
     `test_late_initial_state_leaves_running_editor_and_log_untouched`,
     `test_restart_with_time_remaining_caps_every_systemd_call`,
     `test_late_restart_confirmation_leaves_log_untouched`,
     `test_start_wait_keeps_cleanup_timeout`,
     `test_armed_line_at_exhausted_deadline_refuses_without_readiness_query`,
     `test_wait_armed_skips_query_at_deadline_without_armed_line`,
     `test_guarded_formats_whole_and_fractional_timeouts`). Deadline-bound
     workers load the pin, resolve the start paths, verify the installed
     scripts before and after launch, and scan the readiness log. A stalled
     pre-start read can time out and release the lock while the worker is
     still blocked, without calling systemd (`test_stalled_pre_start_pin_times_out_and_releases_lock`,
     `test_stalled_start_plan_times_out_and_releases_lock`,
     `test_stalled_pre_start_script_hash_times_out_and_releases_lock`). A
     timeout in a post-start read stops the unit even if that read is still blocked
     (`test_stalled_readiness_scan_times_out_and_stops_unit`,
     `test_stalled_post_arm_script_hash_times_out_and_stops`). Before
     the unit starts, the previous `editor_log.txt`
     moves to `editor_log.bullshift-prev.txt`, so an armed line from an earlier
     session never counts (`test_start_rotates_the_log`,
     `test_previous_armed_line_does_not_count`). `start` succeeds when the
     new log shows a newline-terminated `[GE-MCP] bridge armed` record with a listener ID and the update loop
     playing, the installed scripts still match the pin and the final
     unit-state query confirms readiness within the deadline
     (`test_armed_record_requires_a_newline`,
     `test_final_active_reply_past_deadline_still_stops_the_unit`). It fails early
     when the unit exits (`test_exited_unit_stops_the_wait_early`). After
     attempting `systemd-run`, a failed start attempts to stop the unit and
     reports the outcome
     (`test_timeout_stops_the_unit`,
     `test_script_change_during_start_stops_the_unit`). An interrupted or
     terminated start stops the unit too, exiting 143 on `SIGTERM`. The
     handlers are installed before the pin wait, so a `SIGTERM` before the
     replacement launch also exits 143 with the JSON report and stops no
     unit (`test_sigterm_before_launch_reports_and_stops_nothing`). The
     readiness scan runs once more in the last sleep before the deadline,
     so a line armed during that sleep is found, while one written after
     the final scan is still too late
     (`test_line_armed_in_the_last_sleep_is_found_by_the_final_scan`,
     `test_line_after_the_final_scan_is_too_late`).
     Cleanup defers `SIGINT` and `SIGTERM` until the stop attempt returns
     (`test_interrupt_during_wait_stops_the_unit`,
     `test_interrupt_after_arm_before_pin_check_stops_the_unit`,
     `test_sigterm_during_wait_stops_the_unit`,
     `test_sigterm_during_cleanup_is_deferred_until_the_stop`,
     `test_sigint_during_cleanup_is_deferred_until_the_stop`,
     `test_sigterm_during_interrupt_cleanup_chains_terminated`,
     `test_sigterm_handler_restored_after_success`). An armed line from
     a unit that already exited is a failed start
     (`test_armed_line_from_an_exited_unit_is_refused`). When the cleanup
     cannot read the unit state, it still sends the stop
     (`test_unknown_state_after_failed_start_still_sends_stop`).
     A failed or timed-out `systemd-run` and an unreadable script file go
     through the same cleanup (`test_systemd_run_timeout_stops_the_unit`,
     `test_failed_systemd_run_goes_through_cleanup`,
     `test_unreadable_script_after_arm_stops_the_unit`).
   - `install`, `start` and `stop` hold one lifecycle lock per user,
     `bullshift-giants-editor.lock` in `/run/user/<uid>`, refuse without that
     folder (`test_lock_path_refuses_a_missing_runtime_folder`) and refuse
     while another run holds it, from any checkout and with or without
     `XDG_RUNTIME_DIR` (`test_held_lock_refuses_install_start_and_stop`,
     `test_lock_is_shared_without_xdg_runtime_dir_and_across_checkouts`).
     `install` reads the pin and scripts and copies the files while holding
     the lock. `start` rotates the log while holding it. Those operations
     have no filesystem deadline. A stall in one of them holds the lock
     and `stop` is refused until the lock is released.
     `status` only reads, takes no lock and scans the whole log in bounded
     chunks; a missing `editor_log.txt` reports `last_armed` null, while any
     other log read error (such as a folder at the log path) is a refusal
     (`test_status_refuses_directory_log`). Installed scripts are hashed
     through regular-file descriptors, so a FIFO yields a JSON refusal
     (`test_status_refuses_fifo_instead_of_waiting_for_a_writer`). `stop` needs
     no pin, so a broken checkout never keeps the editor running
     (`test_stop_runs_without_a_pin`). The emitter masks successful
     `editor.py` reports with `launch.mask_json` using the startup pattern
     before JSON encoding. The masker covers non-ASCII
     home paths, Wine spellings and the physical home path in successful reports
     (`test_editor_main_masks_symlink_home_start_report`). Error reports omit
     user paths (`test_status_oserror_omits_filename_with_newline`).
   - A `systemctl is-active` answer without a state word, as without a
     user bus, is a refusal, never a stopped unit
     (`test_query_without_a_state_word_refused`).
   - The autoload script is marked `AlwaysLoaded`, so the editor runs it at
     every start. It arms the poller each time a scene opens, never while it
     loads (`test_arms_nothing_while_loading`). The scene-open message is the
     fixed marker `[bullshift] scene opened, arming the GE-MCP poller`
     (`test_lua_output_is_literal`). The editor runs it before its
     own startup script defines the listener API, so it waits for that API
     through a temporary metatable on `_G`
     (`test_waits_for_hooks_then_arms_on_each_open`).
   - Proton comes from `BULLSHIFT_GE_PROTONPATH` (a relative path is taken from
     the folder the command runs in and passed on as an absolute path,
     `test_relative_protonpath_becomes_absolute`). An expansion failure
     returns a fixed JSON refusal (`test_start_refuses_unexpandable_proton_home`).
     Without `BULLSHIFT_GE_PROTONPATH`, Proton comes from the folder named
     by `BULLSHIFT_GE_PROTON` (default `Proton 10.0`) in the Steam libraries
     (`libraryfolders.vdf` is opened non-blocking and must be a regular file
     when present, bounded by `MAX_READ`;
     `test_steam_libraries_missing_directory_and_regular`,
     `test_steam_libraries_fifo_refused_without_blocking`).
     Relative Steam library entries are ignored. If no Proton is found, the
     error reports how many relative entries were ignored, if any
     (`test_relative_library_is_skipped_for_absolute_library`,
     `test_only_relative_library_reports_ignored_entry`). `umu-run` and `env`
     found on `PATH` are passed to the unit as absolute paths. The `umu-run`
     path is checked for `=` after it is made absolute
     (`test_relative_commands_become_absolute`,
     `test_relative_umu_path_with_equals_in_cwd_refused`). The unit command is
     refused if any of the `env`, `umu-run`, Wine prefix, Proton or `editor.exe`
     paths is relative (`test_unit_argv_refuses_each_relative_host_path`).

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
   - **New scene**: only when the editor does not open a scene from
     `scene --new` (step 3). Saving a scene from the editor is a scene
     write. ADR-0001 keeps every writer off the allow-list and never
     registers `run_lua`, so no bullshift tool can save a scene through the
     editor. Once per scene; a saved scene is reused.

## 3. Clients

[.mcp.json](../../.mcp.json) at the repository root is the project-scope
`mcpServers` file. It starts `.cache/ge-mcp/venv/bin/python -I
tools/ge_mcp/launch.py` and passes `BULLSHIFT_GE_APPDATA` and `BULLSHIFT_GE_GAME_DIR`
through `${VAR:-}` expansion. Its paths are relative, so the client must
start servers from the repository root. Codex, Gemini CLI, Antigravity,
opencode and Claude Code at local scope keep their own configuration files.
Each of them takes the same command, arguments and environment.

## 4. Check

| Check | Command | Expected |
| :--- | :--- | :--- |
| Checkout matches the pin | `python3 -I tools/ge_mcp/fetch.py check` | `ge-mcp fetch: check ok`, exit 0 |
| Served tool list | `.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py` | JSON report with seven tools, `problems` empty, exit 0 |
| One call | `.cache/ge-mcp/venv/bin/python -I tools/ge_mcp/probe.py --call ping_editor` | `result_text` holds the editor's pong, `result_failed` false |
| Editor scripts and unit | `python3 -I tools/ge_mcp/editor.py status` | `scripts` both `ok`, `unit` `active`, `last_armed` with `loop playing=true` |
| Tests | `python3 -I -m unittest discover -s tests -p 'test_ge_mcp_*.py'` | all pass; `test_ge_mcp_stub.py` replays the live check against a stub mailbox, without an editor |

**Cleanup.** After the checks, or once the tools are no longer needed,
stop the editor unit:

```bash
python3 -I tools/ge_mcp/editor.py stop
```

[probe.py](probe.py) lists the tools by default. `--call` without `--args`
sends `{}`. Explicit `--args` requires `--call` and otherwise exits 2
before loading the client (`test_probe_main_refuses_args_without_call`).
The probe also refuses a `--call` name that is not in the served tool
listing, with the problem `requested tool is not in the tool listing` and no
call (`test_call_outside_the_listing_is_refused`).
The probe refuses a tool off the allow-list or non-finite numbers
(`NaN`, `Infinity`, `-Infinity` or float overflow) in `--args` before any
process starts (`test_parse_call_refuses_non_finite_numbers`). It also refuses
deeply nested `--args` JSON with exit 2 before any process starts
(`test_parse_call_refuses_deeply_nested_args`). It checks that
the server lists exactly the allow-list in one page, with `readOnlyHint` true on every
tool, and prints one JSON report (`test_paginated_listing_refuses_even_exact_first_page`).
The probe masks its JSON report and uses fixed text for argparse errors
(`test_main_masks_unexpected_tool_names`, `test_main_masks_usage_errors`).
It keeps the tool list when a call later
times out (`test_timeout_after_listing_keeps_listing`). The upstream tools
report failures as text, not as MCP errors, so the probe also fails a call
whose head (start of the text, or after a leading `[OK]` line) opens with
the launcher's `upstream reported … (details withheld)` diagnostic,
`[ERR]`, `[ERROR]`, `[BLOCKED]`, `[NOHELPERS]`, one of the untagged `get_events` and
`read_log` failure heads (`Could not read events (is the poller loaded?).`,
`Unexpected event payload:`, `Event capture is NOT armed in the poller`,
`editor_log.txt not found at `), or an upstream no-answer or scene-file
sentence (`test_error_tag_in_text_is_not_ok`,
`test_untagged_upstream_failure_heads_are_not_ok`,
`test_bridge_timeout_text_is_not_ok`, `test_scene_file_refusals_are_not_ok`).
Every check runs on that head only, so log lines inside a successful
`read_log` reply never fail the call, the no-answer and scene-file
sentences included (`test_read_log_body_and_empty_events_stay_ok`,
`test_read_log_body_with_no_answer_lines_stays_ok`).

On Python 3.10 the probe takes exception groups from the
`exceptiongroup` backport the lock pins when installed, and still loads
without it (`test_exception_group_alias_falls_back_to_the_backport`,
`test_probe_loads_without_exception_group_backport`).

The report uses the startup pattern to mask the logical and strictly resolved
home folder paths and masks Steam ids in `problems`,
`result_text` and the echoed `arguments`, keys and integer SteamID64s
included, in Linux form and with any drive letter in raw or
backslash-escaped Windows or Wine form
(`test_main_masks_the_echoed_arguments`,
`test_mask_home_in_escaped_windows_form`, `test_mask_json_steam_id_int`,
`test_mask_symlink_home_logical_physical_and_wine`).

## 5. Allow-list

The seven tools come from `ALLOW` in [launch.py](launch.py). The "group" column
names the upstream module under `ge_mcp/tools/`. The launcher and
probe resolve the home once at startup with `os.path.realpath(..., strict=True)`
under a 5-second deadline. The resolved home must be an existing folder.
Both the logical and resolved home paths must be absolute with a component
beyond the root. Their components may contain ASCII letters, digits, `.`, `_`, `-`
and space. The launcher and probe refuse a `userdata` folder, ignoring case, and
non-ASCII home paths. The configured home for the launcher, probe and editor
must also omit `.`, `..` and empty interior components. One trailing separator
is allowed (`test_home_start_refuses_raw_dot_and_empty_components`,
`test_editor_refuses_raw_home_aliases`).

[emit.py](emit.py) publishes fixed diagnostics, checked local refusals and
exception kinds. OS failures report the class and symbolic errno. A checked
local diagnostic may identify a repository file or a validated pin-relative name.
For tagged upstream errors, including the `[BLOCKED]` name suggestions from
`run_lua`, callers see only the registered tool name and tag. Known untagged
upstream failures receive a fixed details-withheld reply with the tool name.
Success replies keep the usual masking
(`test_tagged_upstream_replies_withhold_details`,
`test_untagged_upstream_error_uses_catalogue`). The upstream stderr stream
allows the pinned tool count line and replaces other lines with
`upstream stderr line withheld` (`test_stderr_only_allows_the_pinned_print_shape`).

Logging records at WARNING or above and records carrying exception or stack
information publish the level, checked logger name and exception kind or
`message withheld`. Exception frames carry a checked Python basename, line
number and function name or `<frame>`. Lower-level progress still uses the
startup pattern (`test_mask_home_before_exception_and_log_formatting`,
`test_log_metadata_and_multiple_handlers`). The masker is the second barrier
on every diagnostic and keeps the original physical home spelling after a
symlink retarget (`test_error_masks_checked_diagnostic_at_sink`).
The masker chooses the longest matching spelling and substitutes `~` in
Linux, Windows (including UNC) and Wine paths, including backslash-escaped
forms. It compares components after Unicode NFD normalisation and case
folding (`test_home_start_accepts_and_masks_unc_child`,
`test_mask_unicode_home_in_logs_and_tool_results`).
The three textual Steam id
forms —
SteamID64 (candidates match `(?<!\d)76561(?:19|20)\d{10}(?!\d)`),
Steam2 (`(?<![A-Za-z0-9])STEAM_[0-5]:[01]:\d+(?!\d)`) and
Steam3 (`\[U:1:\d+\]`) — become `<steam-id>`
(`test_mask_home_forms_and_steam_id`,
`test_mask_adjacent_steam_ids_and_userdata`,
`test_mask_home_in_escaped_windows_form`,
`test_mask_escaped_form_non_matches_unchanged`,
`test_mask_symlink_home_logical_physical_and_wine`,
`test_mask_symlink_home_leaves_longer_leaf_names_unchanged`,
`test_mask_symlink_home_longer_first_and_non_symlink_unchanged`,
`test_home_pattern_realpath_errors_fall_back_to_logical`,
`test_home_pattern_pure_path_stays_lexical`,
`test_mask_steam_id_non_matches_unchanged`,
`test_mask_steam_id_and_userdata_non_matches`,
`test_mask_steam_id_and_userdata_boundaries`,
`test_mask_steam_id64_upper_bound`,
`test_mask_steam_id64_upper_prefix_requires_17_digits`,
`test_masked_error_hides_home`, `test_mask_unicode_home_in_logs_and_tool_results`).
Launcher failures exit with status 1 and one diagnostic on stderr. Uncaught
main-thread and background-thread exceptions use the startup mask once
resolved and the configured logical home before then
(`test_main_omits_exception_group_values_from_server_run`,
`test_uncaught_process_and_daemon_thread_errors_are_masked`).
SDK validation failures raised before a tool runs report the registered tool
name and exception kind (`test_masking_server_masks_call_tool_error`,
`test_masking_server_discards_validation_messages`,
`test_fastmcp_async_adapter_and_masked_validation`).
Prompt and resource lookups return fixed errors
(`test_prompt_and_resource_handlers_return_fixed_errors`).
The SDK's pre-dispatch unknown-tool warning and protocol error use fixed
messages
(`test_unknown_tool_masks_protocol_result_and_sdk_log`).
The public individual desktop range is `76561197960265728` through
`76561202255233023`, from `(1 << 56) | (1 << 52) | (1 << 32)` plus a 32-bit
account ID (`test_steam_id64_public_individual_range_constants`).
Masking keeps the entire legacy `7656119` range and leaves `7656120`
candidates above the maximum unchanged. Before the home substitution, the
masker replaces textual Steam IDs and a 1-to-10-digit folder name after a
`userdata` path component with `<steam-id>`
(`test_mask_steam_ids_before_home`). Repeated or mixed forward slashes, backslashes and
JSON-escaped backslashes are preserved
(`test_userdata_masks_mixed_and_repeated_separators`). JSON masking
(`launch.mask_json`) applies the same SteamID64 masking range to integers and
preserves booleans (`test_mask_json_steam_id_int`,
`test_mask_json_steam_id64_upper_bound`). A bare 32-bit account number
cannot be told from other numbers, so it is masked only as the folder name
after `userdata`.

| Tool | Group | Reads | bullshift guard |
| :--- | :--- | :--- | :--- |
| `ping_editor` | core | poller liveness | masked |
| `get_events` | core | editor event buffer | scoped to events after the scene checkpoint (`test_histories_start_at_a_verified_scene_checkpoint`), `clear` forced to `False`, raw `limit` checked before Pydantic coercion so any value that is no JSON int of 0 or more is refused (`test_get_events_fixed_to_no_clear`, `test_negative_event_limit_never_reaches_upstream`, `test_raw_arg_error_refuses_coercible_limit_and_step`, `test_fastmcp_raw_limit_and_step_before_pydantic_coercion`) |
| `get_selection` | nodes | selected scene nodes | masked |
| `i3d_query` | hygiene | the saved scene file | scene-file hook |
| `mod_ops` | assets | `modDesc.xml` and its file references | The schema lists `desc`, `validate` and `placeable_validate` and requires `path` (`test_served_mod_ops_schema_requires_path_and_lists_only_allowed_actions`). The launcher resolves the path once, checks that value is inside the checkout and passes it upstream (`test_mod_path_resolves_once_before_using_it_upstream`). For `desc` and `validate`, the folder's `modDesc.xml` must also exist and resolve inside the checkout (`test_moddesc_symlink_out_of_root_is_refused`). |
| `read_log` | vision | `editor_log.txt` | Complete lines appended after the scene checkpoint (`test_histories_start_at_a_verified_scene_checkpoint`). The launcher uses one `SceneHistory` lock for event reads and every log mode, including updates to the `mode="new"` cursor (`test_scene_history_read_log_contends_with_events`). |
| `viewport_screenshot` | vision | engine render of the viewport | `mode` forced to `render`, one call at a time across launchers, render target rewritten to its Wine drive path under Proton and refused outside Windows without a Wine prefix (`test_viewport_fixed_to_render`, `test_screenshot_holds_its_lock_for_the_whole_call`, `test_wine_path_and_shot_bridge_rewrite`, `test_shot_bridge_refuses_missing_prefix_off_windows`) |

**Worker threads.** Tools run through `async_tools` on at most `TOOL_WORKERS`
(4) worker threads, so the server keeps answering while a tool waits, and the
cross-launcher locks also exclude threads of one launcher
(`test_async_tools_offload_concurrency_and_cancel_lock`,
`test_exclusive_lock_excludes_threads_of_one_process`).
Dispatch admits up to 16 running or waiting calls across tools other
than `read_log`, with a separate limit of four for `read_log`.
A full queue returns a busy tool error immediately
(`test_dispatch_refuses_overload_without_waiting_and_keeps_read_log_admitted`).
A call cancelled while it waits for a worker permit never reaches the
worker: the permit wait propagates cancellation even on CPython 3.10, where
`asyncio.wait_for` can return a just-granted permit, and returns that
permit and the admission slot
(`test_cancel_racing_a_completed_permit_acquire_submits_nothing`,
`test_permit_wait_timeout_returns_the_admission_slot_and_cancels_the_request`).
A daemon reads stdin independently of the SDK writer and arms a
best-effort shutdown watchdog when input ends, including on errors or
limits. The input queue holds up to 32 pending frames of at most 1 MiB each.
Exceeding either limit closes input.
The launcher interrupts editor lock and reply waits during shutdown
(`test_shutdown_interrupts_pinned_mailbox_and_joins_worker`). If the
transport or workers stall, the watchdog attempts a short flush. It exits
with status 2 if the server and worker pool are both still shutting down
(`test_eof_exits_when_stdout_is_full_and_unread`,
`test_shutdown_exits_with_stuck_mailbox_worker`,
`test_input_watchdog_arms_before_terminal_diagnostics`,
`test_watchdog_rechecks_completion_after_using_remaining_flush_budget`,
`test_watchdog_observes_joiner_completion_and_flushes_stuck_worker_diagnostic`).
Process exit releases the mailbox lock. See R7 for conditions that can
delay exit.

**Editor history.** The first history call verifies the foreground bullshift
scene through the mailbox and records the current event sequence and log
offset. Later calls serve entries produced after that checkpoint. Reopening
a scene establishes a new checkpoint. The launcher withholds history when it
cannot verify the scene or the log boundary
(`test_histories_start_at_a_verified_scene_checkpoint`). A busy mailbox or
an unarmed poller withholds the answer but keeps the verified checkpoint;
only a confirmed scene, poller or sequence change resets it, and another
scene or no verified scene counts as a confirmed scene change
(`test_busy_mailbox_keeps_the_verified_log_checkpoint`,
`test_busy_mailbox_then_confirmed_scene_change_resets_the_checkpoint`,
`test_busy_mailbox_then_poller_change_resets_the_checkpoint`,
`test_unverified_scene_then_reopen_starts_a_new_event_checkpoint`,
`test_unverified_second_event_observation_clears_the_session`,
`test_scene_holding_a_line_break_clears_the_session`,
`test_unverified_scene_resets_the_log_checkpoint`).
The launcher compares each observation with the latest verified one, not
with the checkpoint: a sequence that drops below it resets the checkpoint
(`test_latest_sequence_is_tracked_apart_from_the_checkpoint`). The poller
keeps 300 events and reports the sequence of the newest scene open among
them, or 0 when none is there. An open value of 0 proves no scene switch
only while the sequence grew by at most 300; after a larger gap the launcher
starts a new checkpoint at the current event sequence and log end, so no
event or log line from before it is served
(`test_aged_out_scene_open_withholds_and_resets_the_checkpoint`,
`test_open_absent_from_the_window_keeps_the_checkpoint_within_the_window`).
A `mode="new"` cursor that no longer fits the current suffix, or whose
preceding bytes changed, gives the history-unavailable reply and a new log
checkpoint
(`test_log_cursor_outside_the_current_suffix_rechecks_the_log`,
`test_log_append_serves_only_new_complete_lines`).
`read_log` has its own worker permit. Its scene queries allow up to 250 ms
to take the mailbox lock and wait for an earlier request to be consumed
(`test_mailbox_admission_preserves_worker_for_log_tail`). After a fresh
scene check, the launcher checkpoints past a suffix that contains the
scene-open marker and withholds that suffix
(`test_ambiguous_log_suffix_does_not_hide_later_lines`).

**Scene-file hook.** `i3d_query` asks the editor for the open scene
filename before reading the saved scene file. The launcher wraps that query in every group module that holds
the upstream `bridge` function (`patch_bridges`). It converts the editor's
Windows path to the host path through the Wine prefix and answers only when
the resolved path is an existing regular `.i3d` file (suffix compared
ignoring case) inside this checkout and the upstream readers can use
the path byte for byte. Otherwise the tool gets a refusal
(`test_scene_inside_root_reaches_tool_as_host_path`,
`test_scene_hook_refuses_foreign_scenes`,
`test_scene_path_requires_the_i3d_suffix`). On native Windows a UNC path
inside the checkout is accepted and a malformed or foreign one is refused
(`test_scene_path_accepts_a_native_windows_unc_path_inside_the_checkout`,
`test_scene_path_refuses_a_native_windows_unc_path_outside_the_checkout`,
`test_host_path_refuses_malformed_unc_paths`). The upstream helper module holds
its own reference to `bridge`, so the launcher replaces every module
attribute that is the upstream function, not a fixed list of names
(`test_patch_bridges_patches_every_bridge_name`,
`test_helper_path_goes_through_hook`). Inside the live tool's mailbox hold,
the launcher checks the editor helper table's bullshift SHA-256 marker and
injects the startup-verified bytes when the marker is missing or differs
(`test_main_composes_bridges_and_keeps_verified_helper`,
`test_pinned_helper_marker_controls_injection_under_the_scene_lock`).
The live scene tools serve data only when the history observation before
and after the call shows one session: same verified scene, same poller, a
sequence that did not go back, and either the open event seen before the
call or no open in the poller's 300-event window while the sequence grew
by at most 300. A scene switched away and back during the call has the
same path on both sides and is still refused, and so is a call across
which more than 300 events passed with no open left in the window; the
observation moves no history checkpoint
(`test_scene_reopened_during_a_live_read_is_refused`,
`test_live_read_observation_leaves_history_checkpoints_alone`).
Action routing is refused before the
upstream function runs (`test_guard_refusals_never_reach_tool`).

**Mailbox lock.** The editor serves one request file at a time. The
launcher wraps every editor call in an exclusive lock on
`mcp_mailbox.bullshift.lock` in the editor AppData folder (mode 0600 on POSIX,
never followed through a symlink: `O_NOFOLLOW` on POSIX, `CreateFileW` with
`FILE_FLAG_OPEN_REPARSE_POINT` and handle attribute validation on Windows,
and failing closed on any other platform without `O_NOFOLLOW`,
`test_windows_lock_open_refuses_transient_link_swap`,
`test_open_lock_fd_fails_closed_without_nofollow`).
A call waits for the lock in bounded polls (`test_lock_wait_is_bounded`)
for up to `MAILBOX_WAIT_S` (150 s), longer than the upstream default bridge
deadline (`DEFAULT_TIMEOUT` = 120 s) plus the consumption wait
(`test_lock_wait_covers_upstream_deadline`). A live call can hold the
mailbox across several requests. A second launcher can report the mailbox
busy while the first is still running.
A continuously busy lock or an invalid lock path returns an error before
any call reaches the editor (`test_mailbox_busy_reaches_tools_as_error`,
`test_mailbox_lock_refuses_odd_paths`).

The poller publishes its response before deleting `mcp_request.xml`
(`test_mailbox_bridge_delayed_deletion_replay`). While holding the lock,
the launcher checks that the previous request is gone before writing the
next one. It refuses non-regular entries at the request and temporary
paths without following links
(`test_fifo_at_temporary_mailbox_path_is_refused`). The consumption wait
also covers a bridge call that timed out while the editor
was still running Lua, or a request left by a killed launcher. The poller
clears stale requests at startup. If a regular request file remains after
`MAILBOX_CONSUME_S` (10 s), the bridge returns
`[ERR] bullshift launcher: previous editor request was not consumed within the wait: 10 s`
and sends no request (`test_mailbox_bridge_refuses_unconsumed_entries`).
The tool reply uses the upstream error rule above when the tool wraps that
bridge failure.
The lock coordinates bullshift launchers. Other mailbox writers can bypass it (R1).

**Screenshot lock and Wine target path.** Upstream `viewport_screenshot`
removes, requests and reads one fixed image file (`mcp_shot.png`) in the editor
AppData folder. The launcher holds the mailbox lock across both scene checks
and the screenshot call. Under
Proton (`prefix` found), `shot_bridge` rewrites that Linux host path in the
`renderScreenshot` call to its longest-matching `<LETTER>:/...` Wine drive path
from `<prefix>/dosdevices`, refusing without calling the editor when no drive
maps the target or the path holds `"`, `\` or a control character; on native
Windows (`prefix` is `None` with `native=True`) calls pass unchanged, and the
host path stays what upstream polls and reads
(`test_wine_path_and_shot_bridge_rewrite`,
`test_shot_bridge_refuses_unmapped_or_unsafe_target`). Outside Windows, when
no Wine prefix is found above `BULLSHIFT_GE_APPDATA` (such as an alias outside the
prefix into a symlinked `drive_c`), `shot_bridge` refuses without calling the
editor (`test_shot_bridge_refuses_missing_prefix_off_windows`). The launcher holds a
second lock, `mcp_screenshot.bullshift.lock` next to the mailbox lock, around the
whole call, so two launchers never read each other's image
(`test_screenshot_holds_its_lock_for_the_whole_call`). It is its own file
because the call's editor request takes the mailbox lock. A busy lock, or a
lock path that is no regular file, reaches the tool as an error text and
never runs the screenshot (`test_screenshot_busy_lock_is_an_error`,
`test_screenshot_lock_refuses_a_folder`).

## 6. Excluded tools

These are never registered (`test_writers_and_giants_tools_never_registered`,
plus the planted-registration runs in the pull request evidence):

- **Writers and arbitrary Lua**: `run_lua`, `setup`, `batch_ops`,
  `save_scene` and every other tool that changes the scene, the editor view
  or the camera.
- **Recursive scene helpers.** `get_scene_tree`, `find_nodes`, `node_info`,
  `list_splines`, `spline_info`, `terrain_stats`, `audit_ops` and `traffic_ops`
  stay off until bullshift ships iterative helpers with a node budget. This includes
  terrain calls at previously permitted step sizes
  (`test_terrain_stats_bad_step_never_reaches_upstream`,
  `test_terrain_stats_unserved_at_previous_steps`,
  `test_fastmcp_raw_limit_and_step_before_pydantic_coercion`).
- **Snippet tools**: `list_snippets` and its siblings, which serve the
  upstream snippet library. bullshift does not use it.
- **GIANTS material**: `read_script`, `list_scripts`, `xml_schema`,
  `search_api`, `api_signature`, `list_foliage_layers`. They return shipped
  editor scripts, the game's XML schemas, editor API text or names read from
  the game's `data` folder. bullshift never passes that material to hosted
  clients.
- **`mod_ops` actions `fruit_types` and `fill_types`**, for the same reason
  (name lists from the game's map configuration).

## 7. Hosted clients

While a hosted model is the client, open bullshift-owned scenes only. The
scene-file hook covers tools that read the saved file. The launcher holds
the mailbox lock across the live read and its two scene queries. It serves
the result only if both queries resolve to the same existing regular file
in the checkout (`test_live_reads_require_the_same_owned_scene_under_one_lock`).
This covers `get_selection` and `viewport_screenshot`. Empty and
whitespace-only replies cannot verify ownership
(`test_blank_scene_replies_cannot_authorize_live_data`). The
history tools `get_events` and `read_log` use the scene checkpoint described
above.

## 8. Load-time defences

[launch.py](launch.py) runs these checks before any upstream import, in this
order:

1. **Pin check.** The loader reads at most 4 MiB plus one overflow byte
   from a regular file. It checks each file key for safe relative POSIX
   components and each entry for a 64-digit hexadecimal SHA-256 and a
   non-negative integer size
   (`test_load_pin_refuses_fifo_without_waiting`,
   `test_status_refuses_invalid_pin_entries`).
   `pinlib.verify_tree` compares every pinned file's size and
   sha256 (`test_verify_tree_refuses_tampering`,
   `test_verify_tree_refuses_changed_bytes`) and wraps read `OSError`s as
   `PinError`s that name the validated pin-relative file, exception class
   and symbolic errno
   (`test_verify_tree_unreadable_file_is_pin_error`,
   `test_main_unreadable_pinned_file_is_masked_refusal`,
   `test_main_check_unreadable_pinned_file_exit_2`). It refuses any entry
   the pin does not explain: a stale `__pycache__`, a planted package that
   would shadow a pinned module, a top-level module that would shadow the
   standard library, an empty folder or any symlink
   (`test_planted_package_shadows_pinned_module`,
   `test_verify_tree_refuses_unpinned_entries`,
   `test_verify_tree_refuses_symlinked_pinned_folder`).
2. **Source-only imports.** The launcher captures and verifies the pinned
   Python sources before import. Imports use those bytes, with no bytecode
   cache access. A later checkout edit or a planted unchecked-hash `.pyc`
   cannot change the loaded code (`test_module_import_uses_verified_snapshot`,
   `test_module_snapshot_refuses_a_digest_mismatch`, `test_planted_bytecode_is_ignored`).
3. **Exact registration.** `register` refuses a tool set with an extra or
   missing name (`test_register_refuses_extra_and_missing`). Every tool
   carries `readOnlyHint` true, `destructiveHint` false.

## 9. Residual risks

- **R1**: the editor poller runs any Lua that a local process of the same
  user writes to its mailbox file in the editor AppData folder. This is the
  upstream design. The allow-list bounds MCP clients, not local processes.
  With the autoload script installed, the mailbox is armed whenever the
  editor has a scene open.
- **R2**: the editor can switch scenes between the two ownership queries
  inside one mailbox lock hold. If it switches away and back before the
  second query, both replies can name the original file even when the
  intervening read ran against a different scene.
- **R3**: the poller loads upstream helper Lua, which defines writer
  functions, into the editor state. No allow-listed tool calls them.
- **R4**: the venv packages (`mcp` and its dependencies) are hash-checked
  when `fetch.py` syncs the venv, not at launcher start. A local process of the same user that changes files
  in `.cache/ge-mcp/venv`, or adds a `.pth` file there, runs code in the
  launcher. This is the same trust boundary as R1.
- **R5**: the editor runs every `AlwaysLoaded` script in its
  `AppData/scripts` folder unchecked. That folder is writable by the same
  user, so a hash check stored there would be no barrier. `editor.py`
  checks the installed scripts against the pin before each start and again
  once the poller armed, and stops the unit on a mismatch; `status`
  reports them. A change between two checks is the R1 boundary again.
- **R6**: `mod_ops` actions `validate` and `placeable_validate` check
  paths referenced by an in-checkout `modDesc.xml` or placeable XML,
  respectively. A reference can resolve outside the checkout. The result
  can disclose whether the referenced file exists, without reading its
  contents. The pinned `placeable_validate` checks the base I3D reference
  with `is_file()` in `.cache/ge-mcp/src/ge_mcp/tools/assets.py:271`
  (ge-mcp v1.0.1, commit `8da37bc7`).
- **R7**: a client that closes stdin and never reads stdout can keep the
  launcher alive past the watchdog target if the watchdog thread cannot
  run or the stdin reader never observes the end of input. The editor can
  still execute a request published before exit.

### Known limits: local diagnostic output

Review c13 found six places where local diagnostic text can carry what the
masking boundary is meant to withhold, such as an absolute path outside the
home folder or an operating-system error message. The text stays on the
local terminal or in the probe's local JSON report; none of it goes to an
MCP client. Issue #73 tracks the fixes.

- **L1**: `probe.py` `_session` copies the tool's reply text into
  `result_text` before the reply is classified. `launch.mask_json` replaces
  only the home folder and Steam ids, so a failed reply whose text names a
  path outside the home folder prints that path in the JSON report.
- **L2**: `probe.py` starts the launcher through the SDK's `stdio_client`
  with its default `errlog`, the probe's own standard error (mcp 1.30.0).
  The launcher's standard error therefore reaches the terminal without the
  probe's masking, for example a startup failure that names a fixture path.
- **L3**: `emit.MaskLog` replaces a record's message, arguments, exception
  and stack fields, but not `pathname`, `filename`, `module` or `funcName`.
  A handler whose format uses `%(pathname)s` prints the source path of a
  warning, home folder included.
- **L4**: the sink census in `tests/test_ge_mcp_emit.py` scans only the
  `*.py` files directly in `tools/ge_mcp`, misses sinks imported by name
  (`from logging import warning`), and exempts any `.write(...)` call in
  `_copy` without checking which handle it writes to.
- **L5**: the checked-raise guard in `tests/test_ge_mcp_fetch.py` reads
  only the positional arguments of a direct `raise`. A checked exception
  built with a keyword argument, or built before the `raise`, passes it.
- **L6**: `emit.report` accepts any string as standard-error progress. A
  change that passes `str(exc)` as progress passes the census and the
  checked-raise guard and prints operating-system error text.

L1 to L3 are output paths. L4 to L6 are gaps in the test guards: they let a
future change add an unmasked output without a failing test.

## 10. Windows note

On Windows the venv interpreter is `.cache\ge-mcp\venv\Scripts\python.exe`
(`fetch.venv_python`). `.mcp.json` therefore covers Linux and macOS. On
Windows, add a local-scope server entry with that command and the same
arguments and environment.

## 11. Pin update

1. Review the new upstream commit's source.
2. Check it out in `.cache/ge-mcp/src`.
3. Run `python3 -I tools/ge_mcp/fetch.py pin --tag <tag> --commit <sha>`.
   It refuses unless the checkout `HEAD` is that commit and the tracked
   files match it. It validates the old name, repository URL and licence
   fields, then writes the new pin to a temporary file in the same
   folder and replaces [pin.json](pin.json) in one step; a failed write
   leaves the old pin unchanged and exits 2 with the reason
   (`test_cmd_pin_write_failure_keeps_old_pin`,
   `test_main_pin_write_failure_exit_2`).
4. Stop the editor (`python3 -I tools/ge_mcp/editor.py stop`), run
   `python3 -I tools/ge_mcp/editor.py install` so `AppData/scripts` receives
   the pinned `lua/ge_mcp_poller.lua`, and start the editor again with the
   section 2 procedure.
5. Rerun the tests and the probe.
6. Update section 5 and ADR-0001.

`test_pin_byte_identity` rebuilds the committed pin from the checkout and
compares it byte for byte.

## 12. Credit and licence

The upstream is giants-editor-mcp by MARVVV, at
`https://github.com/0h-MARVVV/giants-editor-mcp`, MIT licence. Its notice
reads "Copyright (c) 2026 MARVVV". Its `LICENSE` stays in the pinned
checkout and is hash-checked through `license.sha256` in [pin.json](pin.json).
bullshift copies no upstream code: [launch.py](launch.py) imports it at run time
from the git-ignored checkout. The files in this folder are EUPL-1.2.
