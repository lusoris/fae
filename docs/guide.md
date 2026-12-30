# Use the FAE job board

The board is a list you keep by hand while you play single player. It does not
drive, does not check what you loaded and does not pay you.

See the [roadmap](roadmap.md) for earlier test notes. Checked in FS25 1.26 on
2026-12-29 in a single-player career: opening the dialog on foot and in a
vehicle (`Esc` closes), the empty-board line, adding and cancelling an add,
claiming, starting, finishing, handing back and removing finished jobs, a new
career starting empty, reloading a saved board, two saves keeping the previous
board, loading the previous board when the main file is missing, and refusing
two damaged files while carrying them across a career save. Gamepad and
steering wheel controls, multiplayer, and a save the game cannot write have not
been checked.

## Controls

Press `Left Ctrl + J` to open the job board in the game's menu style; pressing
`Left Ctrl + J` again does not close the dialog, and `Esc` (**Back**, menu
back) closes it. Inside the open dialog, keyboard and mouse select rows in the
list and trigger the five buttons along the bottom (gamepad and steering wheel
menu buttons are expected to do the same, though not yet tried in the game):

| Control | What it does |
| --- | --- |
| `Left Ctrl + J` (`Job board`) | Open the board dialog when no menu is open (does not close it) |
| List selection (mouse, arrows; gamepad or wheel D-pad / stick expected, not yet tried) | Choose a job across all rows |
| **Claim** / **Start** / **Finish** / **Next step** (menu accept) | Advance the chosen job one step |
| **Hand back** (menu cancel) | Return a `claimed` or `active` job to `open` |
| **Add job** (menu activate) | Close the board, ask cargo, quantity, source and destination, then reopen |
| **Remove finished** (`MENU_EXTRA_1`) | Remove all `finished` jobs |
| **Back** (`Esc`, menu back) | Close the board dialog |

For a gamepad or steering wheel, bind **Job board** once in the game's control
settings to open the dialog; the game's own menu buttons (including menu back
to close it) are then expected to work inside the dialog, though neither device
has been tried in the game yet.

If the menu dialog cannot load or open in a game version, FAE logs the fallback
in `log.txt` and uses the on-screen text board instead: there `Left Ctrl + J`
toggles the text board open and closed (hiding any yellow on-screen notice and
clearing any refusal message), with `Left Ctrl + Up / Down` to select,
`Left Ctrl + N` to add, `Left Ctrl + Enter` for the next step,
`Left Ctrl + Backspace` to hand back, and `Left Ctrl + Delete` to remove
finished jobs.

Type quantities without a thousands separator (`18000`, or a decimal fraction
such as `12.5`, `12,5` or `0,125`). One to three digits with no leading zero
followed by `.` or `,` and three digits (such as `5,000`, `12.000` or `1,250`)
is refused as ambiguous; write `5000` for five thousand or `1.25` (or
`1.2500`) for one and a quarter. The first job step after adding is to claim
it.

## One job from add to clear

Record a delivery of 18,000 litres of wheat from your farm silo to the bakery.
You drive the load yourself. When you arrive, mark the job as finished on the
board and clear the entry.

### 1. Open the board

Press `Left Ctrl + J` (or a bound gamepad or wheel button, expected to work
though not yet tried in the game). The board dialog opens in the game's menu
style with the title `Job board - 0 jobs`, columns `Cargo`, `Quantity`,
`Source`, `Destination`, `State` and `Claimant`, and the line
`No jobs on the board.`. While the list is empty, **Next step**, **Hand back**
and **Remove finished** are disabled.

### 2. Add the job

Activate **Add job** (or press `Left Ctrl + N` on the fallback text board). The
board dialog closes and the game opens four text prompts one after another (up
to 64 characters each):

1. **Cargo**: type `Wheat` and confirm **OK**.
2. **Quantity (no thousands separator)**: type `18000` and confirm **OK**.
3. **Source**: type `Farm silo` and confirm **OK**.
4. **Destination**: type `Bakery` and confirm **OK**.

If you cancel any prompt, the unfinished job is dropped and the board dialog
opens again. If you leave a field blank or enter an invalid quantity, the same
prompt opens again with the reason in front of the label.

Once all four fields are confirmed, the board dialog reopens on the next frame
with the new job listed as `open` and `-` as its claimant:

| Cargo | Quantity | Source | Destination | State | Claimant |
| --- | --- | --- | --- | --- | --- |
| `Wheat` | `18000` | `Farm silo` | `Bakery` | `open` | `-` |

### 3. Claim the job

Select the job row and activate **Claim** (or `Left Ctrl + Enter` on the
fallback text board). Its state changes from `open` to `claimed`, the claimant
column shows `you`, and the action button caption changes to **Start**.

### 4. Start the job

When you begin loading or driving, select the job and activate **Start**. Its
state changes from `claimed` to `active`, and the action button caption changes
to **Finish**.

If you need to put a `claimed` or `active` job aside, activate **Hand back**
(or `Left Ctrl + Backspace` on the fallback text board). That returns the job
to `open` with `-` as its claimant so you can claim it again later.

### 5. Finish the job

After you deliver the load yourself in the game, open the board, select the
job, and activate **Finish**. Its state changes from `active` to `finished`,
keeping `you` as the claimant who finished it, and the button caption changes
to **Next step**.

Activating **Next step** again on a `finished` job leaves it unchanged and
shows `This job is already finished` on the dialog's message line.

### 6. Save and clear

Close the board dialog with `Esc` (**Back**) before opening the game's pause
menu to save. When you save the game, FAE writes the current board to your savegame
folder automatically. Return briefly from the pause menu after saving so you
can see if any yellow warning notice appeared on screen (or in the dialog's
message line the next time you open the board); details are in
[Save and load](reference.md#save-and-load).

When you want finished jobs off the list, open the board and activate
**Remove finished** (or `Left Ctrl + Delete` on the fallback text board). All
`finished` jobs are removed together; `open`, `claimed` and `active` jobs stay
in the order they were added.
