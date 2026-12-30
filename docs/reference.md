# Reference

Every rule, limit and message on this page is taken from `mod/modDesc.xml` and
`lua/fae/`. If you have not installed the mod yet, start on
[Install](install.md); for a walkthrough of one job, see [Guide](guide.md).

## Keys and actions

Pressing `Left Ctrl + J` opens the job board as a dialog in the game’s own menu
style (`mod/gui/FaeBoardDialog.xml` and `mod/gui/FaeProfiles.xml`, controlled by
`lua/fae/BoardDialog.lua`). Pressing `Left Ctrl + J` again does not close the
open dialog, and `Esc` (**Back**, menu back) closes it: while the dialog is
open, `g_gui:getIsGuiVisible()` blocks `FAE_BOARD_TOGGLE` and the game’s menu
input context is active, so keyboard and mouse select rows and trigger the
dialog buttons (gamepad and steering wheel menu buttons are expected to do the
same, though not yet tried in the game) while the mod’s `Left Ctrl` actions
receive no events.

For a gamepad or steering wheel, bind **Job board** (`FAE_BOARD_TOGGLE`) once
in the game’s control settings to open the dialog; inside the open dialog, the
game’s standard menu buttons (including menu back to close it) are expected to
work without extra bindings, though neither device has been tried in the game
yet. At start, `dialogPart()` in `lua/fae/FaeMod.lua` checks
`g_currentModDirectory`, `Class`, `DialogElement` (`new`, `close`,
`onClickBack`) and `g_gui` (`loadProfiles`, `loadGui`, `showDialog`,
`getIsGuiVisible`, `closeDialogByName`). If a required name is missing or
loading either XML file fails, FAE logs the fallback and uses the on-screen
text board. If `g_gui:loadProfiles` returns `false`, the fallback line names
`gui/FaeProfiles.xml`. FAE skips dialog creation and `g_gui:loadGui`. A return
of `true` or `nil` lets setup continue with `gui/FaeBoardDialog.xml`.

In text mode, `Left Ctrl + J` toggles the board open and closed and all seven
`Left Ctrl` actions below remain active. List, button, text and class methods
called inside `BoardDialog` callbacks (`setDataSource`, `reloadData`, `getSelectedIndexInSection`,
`setDisabled`, `setText`, `superClass`; `setDelegate`, `super.onOpen` and
`super.onClose` are checked before calling) are not checked at start. An error
in `onCreate` selects the text board before the first toggle. An error in
`onOpen` closes the menu and opens the text board. Errors in other guarded
callbacks log `FAE: menu board <callback> failed: <problem>` and leave the
menu available.

Checked in FS25 1.26 on 2026-12-29 in a single-player career: opening the
dialog on foot and in a vehicle (`Esc` closes), the empty-board line, adding
and cancelling an add, claiming, starting, finishing, handing back and removing
finished jobs, a new career starting empty, reloading a saved board, two saves
keeping the previous board, loading the previous board when the main file is
missing, and refusing two damaged files while carrying them across a career
save. Gamepad and steering wheel controls, multiplayer, and a save the game
cannot write have not been checked.

`mod/modDesc.xml` declares all seven actions in the `ONFOOT VEHICLE` category.
`lua/fae/FaeMod.lua` registers them through
`PlayerInputComponent.registerGlobalPlayerActionEvents`: when the menu dialog
is in use (`Mod.state.dialog ~= nil`) or no board view is loaded
(`Mod.state == nil` or `Mod.state.view == nil`),
`setActionEventTextVisibility` keeps only `FAE_BOARD_TOGGLE` visible in the
game’s key help, while text-board fallback mode already active at registration
with a loaded view leaves all seven actions visible. If the menu fails to open,
FAE restores the hidden keys from each input component’s last registration
when the game’s key help method is available.

| Default key / menu action | Action ID / button | Control settings or button label | Behaviour |
| --- | --- | --- | --- |
| Left Ctrl + J | `FAE_BOARD_TOGGLE` | Job board | With the menu board ready, opens `FaeBoardDialog` when no game GUI is visible (`g_gui:getIsGuiVisible()`) and does not close an open dialog (use `Esc` / menu back). Opening or closing shows no notice of its own. Opening dismisses any pending yellow HUD notice (`fae_notice_not_saved`, `fae_notice_save_off`, `fae_notice_not_loaded`, `fae_notice_previous`) and moves it into the dialog’s message line, or clears the message line if none is pending. If opening fails, FAE logs the fallback and opens the text board with that pending notice. In text-board fallback mode (`state.dialog == nil`), toggles the text board open and closed (`BoardView.toggle`), hides any pending yellow HUD notice, and clears any refusal message without showing a notice. When no board could be loaded (`state.view == nil`), keeps the board off and toggles `fae_notice_not_loaded` (`FAE: saved board not read. Back up any board files; see log.txt.`) off and back on. |
| Menu accept (`buttonOK`) / fallback Left Ctrl + Enter | `actButton` / `FAE_BOARD_ACT` | Claim, Start, Finish, or Next step / Job board: next step of the job | Steps the selected job from `open` to `claimed`, `claimed` to `active`, or `active` to `finished`. In the menu dialog the button caption names the next step (`Claim`, `Start`, `Finish`, else `Next step`) and is disabled when the list is empty; refuses on a `finished` job. |
| Menu cancel (`buttonCancel`) / fallback Left Ctrl + Backspace | `releaseButton` / `FAE_BOARD_RELEASE` | Hand back / Job board: hand the job back | Returns a selected `claimed` or `active` job to `open`. Disabled in the menu dialog when the list is empty; refuses when the selected job is `open` or `finished`. |
| Menu activate (`buttonActivate`) / fallback Left Ctrl + N | `addButton` / `FAE_BOARD_ADD` | Add job / Job board: add a job | Closes the menu dialog first (when open), opens the four `TextInputDialog` prompts in order (`Cargo`, `Quantity (no thousands separator)`, `Source`, `Destination`), and reopens the menu dialog from `draw` once the form ends (accepted, refused or cancelled). Refuses immediately if the board already holds 256 jobs. |
| `MENU_EXTRA_1` (`buttonActivate`) / fallback Left Ctrl + Delete | `clearButton` / `FAE_BOARD_CLEAR` | Remove finished / Job board: remove finished jobs | Removes every `finished` job from the board at once, retires their job IDs, preserves the order of remaining jobs, and clamps the selection to the remaining list. Disabled in the menu dialog when the list is empty. |
| Menu back (`Esc`, `buttonBack`) | `backButton` (`onClickBack`) | Back | Closes the menu dialog without showing a notice and sets `view.open` to `false`. |
| Fallback Left Ctrl + Up | `FAE_BOARD_UP` | Job board: job above | Text-board fallback only: moves the selection one line up, stopping at the first job. Requires the text board to be open. |
| Fallback Left Ctrl + Down | `FAE_BOARD_DOWN` | Job board: job below | Text-board fallback only: moves the selection one line down, stopping at the last job. Requires the text board to be open. |

## Job states and transitions

Each job on the board is in one of four states (`lua/fae/JobLifecycle.lua`):

| State (English / German) | Holder shown | What it means |
| --- | --- | --- |
| `open` / `offen` | `-` | Waiting on the board; no claimant holds it. |
| `claimed` / `übernommen` | `you` / `du` | Reserved by you before work starts. |
| `active` / `in Arbeit` | `you` / `du` | Work is under way. |
| `finished` / `erledigt` | `you` / `du` | Completed; stays on the board with who finished it until cleared. |

Which step leads where on the player board (`lua/fae/BoardView.lua`):

- **Add** (`Left Ctrl + N` and four confirmed prompts): creates a new job in `open` with a fresh numbered ID (`job-1`, `job-2`, and so on).
- **Claim** (`Left Ctrl + Enter` on `open`): moves `open` to `claimed`, binds claimant `"player"` (shown as `you`), and increments the job's claim epoch.
- **Start** (`Left Ctrl + Enter` on `claimed`): moves `claimed` to `active`.
- **Finish** (`Left Ctrl + Enter` on `active`): moves `active` to `finished`.
- **Hand back** (`Left Ctrl + Backspace` on `claimed` or `active`): releases the claim (`releaseReason = "handBack"`) and returns the job to `open`. Nothing resumes on its own.
- **Clear** (`Left Ctrl + Delete`): removes all `finished` jobs from the board and retires their IDs so an old ID is never reused on that board.

A job's ID, cargo, quantity, source and destination never change after the job
is created.

The underlying `JobLifecycle` and `JobBoard` modules also implement `cancel`,
`handOff` between claimants, `releaseClaimant`, and cargo custody tracking
(`recordCustody`, where `start` refuses a job whose custody was recorded under
an earlier claim until fresh custody is recorded). Version 0.1.0's manual
player view uses claimant `"player"` only, binds no key to `cancel` or
`handOff`, and records no custody observations.

A claimant other than `player` appears by name. Cancelling an add prompt
clears the refusal message. The board checks the job count before opening
the form and checks for a free job number after the fourth answer. Running
out of numbers closes the form.

## Limits and number rules

- **Quantity range:** A trailing separator (`12.` or `12,`) is valid. The form
  rejects values that overflow to infinity.
- **Jobs on the board at once:** `256` (`JobBoard.MAX_JOBS`). Finished jobs can
  be cleared as often as you like.
- **Jobs shown at once:** the menu dialog lists every job on the board in a
  scrollable list (`BoardView.rows`); the text-board fallback draws up to `12`
  (`BoardView.MAX_LINES`) jobs around the selected job while still counting all
  jobs in the title line.
- **Text dialog length:** `64` characters per field (`MAX_CHARACTERS` in
  `lua/fae/FaeMod.lua`). Leading and trailing whitespace is trimmed; blank or
  whitespace-only answers are refused.
- **Quantity input:** digits with an optional decimal point (`.`) or decimal
  comma (`,`), strictly greater than zero (for example `18000`, `2,5`, `2.50`,
  `0,125`, `5000.125`, `1.2500`, `.5`). One to three digits with no leading
  zero followed by `,` or `.` and exactly three digits (`5,000`, `12.000`,
  `1,250`) is also refused with `fae_reason_quantity` (`Please enter a number
  above zero, without a thousands separator`) because it is ambiguous with a
  thousands separator. Quantities are stored as 64-bit floating-point numbers,
  so very large integers may round; save files store numbers with 17
  significant digits so a double reads back unchanged.
- **Job numbers and claim epochs:** up to `9,007,199,254,740,991` (`2^53 - 1`,
  `JobBoard.MAX_NUMBER` and `JobLifecycle.MAX_EPOCH`). At the bound a new ID or
  claim is refused rather than wrapped.
- **Retired ID table:** up to `4,096` entries (`JobBoard.MAX_RETIRED`). Retired
  numbered IDs (`job-<n>`) compact to the single highest retired number, so
  clearing ordinary numbered jobs uses at most one entry regardless of how many
  batches you clear; non-numbered IDs take one entry each.
- **Save format version:** `1` (`BoardSave.FORMAT_VERSION`).

## Files

| File | Where it lives | Purpose |
| --- | --- | --- |
| `FS25_FAE.zip` | Game `mods` folder (`Documents\My Games\FarmingSimulator2025\mods` on Windows; inside the Proton prefix on Linux) | Installable mod zip holding `modDesc.xml`, `icon_fae.dds`, `gui/FaeBoardDialog.xml`, `gui/FaeProfiles.xml`, `LICENSE.txt` (EUPL-1.2) and `lua/fae/*.lua`. Keep zipped and keep this exact file name. |
| `faeJobBoard.xml` | Savegame folder (`savegame1`, `savegame2`, ...) | Current saved job board (`formatVersion`, `jobCount`, `retiredCount`, `checksum`, jobs and retired IDs). |
| `faeJobBoardPrevious.xml` | Same savegame folder | Backup copy holding the board from the save before. |
| Copies of unread board files | User profile under `modSettings/FS25_FAE/unread/<savegame folder>/` | FAE uses the original filename or adds a suffix from `.2` to `.1000` to leave earlier copies untouched. If all names are taken, FAE logs the failure and continues without a new copy. |
| `log.txt` | Parent folder of `mods` (`Documents\My Games\FarmingSimulator2025\log.txt`) | Game log file where FAE writes `FAE:` status and diagnostic lines. |

## Save and load

The board is stored as `faeJobBoard.xml` in the savegame folder when you save
the game. A second file beside it, `faeJobBoardPrevious.xml`, keeps the board
of the save before.

### Loading a career

- A new career without a folder starts with an empty board. If the game cannot
  supply valid mission information, the board starts empty with a warning.
  Until a board save succeeds in any slot, FAE protects existing files
  it could not inspect. A failed write that leaves a main file lets FAE
  retry that slot. Without `delete` or `fileExists`, FAE skips loading
  both files, loads an empty board with the overlay closed and disables saving for the session.
- A missing or damaged file, including a checksum mismatch, lets FAE try
  the previous board. Check your jobs after recovery. Recent changes may be missing.
- A different format version in the main file rules out that fallback.
  If the format differs or no existing board can be read, the board and saving
  are disabled for the session: `Left Ctrl + J` only toggles the warning notice
  and FAE writes no new board. At load, FAE tries to keep a copy of each
  unread file in the user profile. A career save copies missing files from
  the loaded folder into the new save folder unchanged. If a failed copy
  and a folder swap leave a file missing, the next save can use the profile
  copy made during this session. FAE never loads these copies as boards.
  Check `log.txt` for `was not carried to` and the game’s `savegameBackup`
  for the old folder. Back up the files before you repair or remove them.

### Saving a loaded board

Saving works with the overlay open or closed when saving is enabled.

FAE copies a readable board to the previous file before replacing the main
file. It reads each write back and checks the jobs and retired IDs. If the
backup fails, it leaves the main file alone and tries to restore the older backup.

If an XML function needed during backup, writing or read-back verification
is missing, the save can fail with the “NOT saved” notice. Writing uses
`createXMLFile`, `setXMLString`, `setXMLInt` and `saveXMLFile`. Reading uses
`loadXMLFile` and `getXMLInt`, plus `getXMLString` for jobs and retired IDs.

If writing the main file fails but leaves its original board intact, FAE tries
to restore the older backup. If that fails and the backup matches neither board,
FAE tries once to write the intact board to the backup. A later save may replace
a failed file this session wrote. FAE keeps an unverified write out of the backup.

Check for a yellow notice when the menu closes after a save. If saving
failed, keep the game open while you check the log and back up your files.

## Menu dialog and on-screen lines

### Menu board dialog (default)

When `FAE: menu board ready` is logged, `Left Ctrl + J` tries to open `FaeBoardDialog`
(pressing `Left Ctrl + J` again does not close it; `Esc` / `MENU_BACK` closes
it) and `draw()` renders no HUD text rows while the dialog is open:

1. **Title:** `Job board - <N> jobs` (`Auftragstafel - <N> Aufträge`).
2. **Columns:** `Cargo`, `Quantity`, `Source`, `Destination`, `State`, `Claimant`
   (`Ladung`, `Menge`, `Von`, `Nach`, `Status`, `Bearbeiter`), populated from
   `BoardView.rows` for all jobs on the board.
3. **Empty-list line:** `No jobs on the board.` (`Keine Aufträge auf der Tafel.`)
   when the board holds zero jobs.
4. **Message line:** shows any pending save/load notice passed in on open or any
   refusal message from the last button click.
5. **Buttons:** `Back` (`Esc`, `MENU_BACK`), `Claim` / `Start` / `Finish` /
   `Next step` (`MENU_ACCEPT`), `Hand back` (`MENU_CANCEL`), `Add job`
   (`MENU_ACTIVATE`), and `Remove finished` (`MENU_EXTRA_1`). Every visible
   caption is set from Lua via `setText`.

### Fallback text board (while open)

Used only when the menu dialog could not be loaded or opened, toggled open and
closed with `Left Ctrl + J`, and drawn on the left side of the screen:

1. **Title:** `Job board - <N> jobs` (`Auftragstafel - <N> Aufträge`).
2. **Job rows (up to 12 around the selection):** selected row prefixed with
   `> ` in bold yellow, other rows prefixed with two spaces in white:
   `<cargo> | <quantity> | <source> -> <destination> | <state> | <claimant>`
   (quantity formatted to 14 significant digits).
3. **Message line.** If the menu fails to open, the text board keeps the
   notice passed to the menu. A refused action displays a message until the
   next valid action. Possible refusals include the following.
   - `There is no job`
   - `This job is already finished`
   - `Only a claimed or active job can be handed back`
   - `Please enter a text`
   - `Please enter a number above zero, without a thousands separator`
   - `The board is full: 256 jobs. Finish jobs and remove them first.`
   - `No job number is left`
   - `Adding jobs is not available in this game version`
   - Or a direct refusal string from `JobBoard` / `JobLifecycle` if a saved
     record carries another claimant or stale custody, a job has exhausted
     its claim counter, or clearing finished jobs would exceed the limit of
     4,096 retained IDs.
4. **Hint line:**
   `Ctrl+Up/Down select, Return next step, Backspace hand back, N add, Delete clear`.

### Notice lines (on screen while closed, and in the dialog)

When the board is closed, a pending notice appears in yellow on screen (and one
line above the fallback text board when the fallback is open). Pressing
`Left Ctrl + J` (when no game menu is already visible in menu-dialog mode)
dismisses the HUD notice: opening the menu dialog moves that notice into the
dialog’s message line, toggling the fallback text board hides it without copying
it to the board’s message line, and when no board could be loaded
(`fae_notice_not_loaded`), pressing `Left Ctrl + J` toggles that unread-board
notice off and back on.

A successful save clears the pending notice. It also clears the notice copied
to the message line on opening, including on the fallback text board, if that
line still shows the same notice. A refusal that replaced it stays visible.
FAE refreshes the menu once if it is open. If the refresh fails, FAE logs the
error and the board remains saved. A later failed or blocked save sets a new
notice. When a board loads without a working save hook,
the saving-disabled notice takes precedence over both the missing-directory
warning and the recovery notice.

| English text | When it appears |
| --- | --- |
| `FAE: job board NOT saved. Save again or into another slot; see log.txt.` | Saving failed, a save directory was missing, or saving was skipped to protect an unread board file. |
| `FAE: the job board cannot be saved in this session; log.txt names the reason.` | The save hook could not be installed, or `delete` or `fileExists` was missing at load. For XML failures during a save, see [Saving a loaded board](#saving-a-loaded-board). |
| `FAE: saved board not read. Back up any board files; see log.txt.` | A saved board file exists (or the savegame directory could not be read from the engine) and could not be loaded. A load error, such as a missing `loadXMLFile` when a saved file exists, also triggers this notice. Saving with no board loaded shows it again. |
| `FAE: saved board missing or damaged, loaded the board of the save before; see log.txt.` | `faeJobBoard.xml` was missing or failed checks, and `faeJobBoardPrevious.xml` loaded cleanly. |

## Log lines

Every line FAE prints to `log.txt` starts with `FAE:`. Control characters inside
reasons or paths are escaped as `\DDD` three-digit byte codes so saved text
cannot start a forged log line.

| `log.txt` line | Meaning |
| --- | --- |
| `FAE: job board ready, <N> jobs` | The mod loaded and the board holds `<N>` jobs. |
| `FAE: menu board ready` | `gui/FaeProfiles.xml` and `gui/FaeBoardDialog.xml` loaded and the menu dialog is active. |
| `FAE: menu board unavailable (<part>), the text board is used` | A startup GUI check, profile or XML load, `onCreate` or `onOpen` failed, or `g_gui:showDialog` raised an error or returned `nil`. FAE uses the text board for the rest of the session. |
| `FAE: this savegame has no folder yet, starting an empty board` | A newly started career slot has not been saved to disk yet. |
| `FAE: the key for <ACTION> was not registered; another action may use its key` | The game reported a key binding collision for `<ACTION>`; rebind it in the control settings (logged once per action). |
| `FAE: <path> was not read: <reason>; the board of the save before was loaded from <previous>` | Primary board file was missing or damaged; backup file loaded instead. |
| `FAE: <previous> was not read: <reason>` | Primary board file failed and the backup file also failed to read. |
| `FAE: <path> was not read: <reason>; the job board and saving are off; a career save carries the file over unchanged; back it up before you repair or remove it` | Saved board could not be read (including a different format version); the board and saving stay off for the session, and a career save carries unread board files over unchanged. |
| `FAE: the board was not saved: <path> holds a board that was not read` | FAE protected an existing file it could not inspect at load. The path names `faeJobBoard.xml` or, if that file is absent, `faeJobBoardPrevious.xml`. The file may be intact. |
| `FAE: the board was not saved: the earlier board was not kept in <previous>: <reason>` | Copying the previous board to `faeJobBoardPrevious.xml` failed, so `faeJobBoard.xml` was left untouched. |
| `FAE: the board was not saved to <path>: <reason>` | Writing or read-back verification of `faeJobBoard.xml` failed. |
| `FAE: the older board was not put back into <previous>: <reason>` | Restoring `faeJobBoardPrevious.xml` after a failed save did not succeed. |
| `FAE: <name> is missing in this game version, <what> is off` | An expected game engine global or method is missing; the affected feature is disabled (logged once per name). If the entire `TextInputDialog` is missing, adding jobs is unavailable without this log line. If `g_i18n` is absent, text falls back to translation keys without this line either. |
| `FAE: <what> failed: <problem>` | An unexpected runtime error was caught without crashing the game (drawing errors log once). |
| `FAE: JobBoard, BoardSave, BoardView or BoardDialog is not loaded, the job board is off` | Required FAE Lua script was not loaded before `FaeMod.lua`. |
