# Use the FAE job board

The board is a list you keep by hand while you play single player. It does not
drive, does not check what you loaded and does not pay you.

See the [roadmap](roadmap.md) for the in-game test results.

## Default keys

| Key | What it does |
| --- | --- |
| Left Ctrl + J | Open or close the board |
| Left Ctrl + Up / Down | Choose a job |
| Left Ctrl + N | Add a job: cargo, quantity, source, destination |
| Left Ctrl + Enter | Next step for the chosen job: claim, start, finish |
| Left Ctrl + Backspace | Hand the job back, so it is open again |
| Left Ctrl + Delete | Remove all finished jobs |

You can change the keys, or put them on a gamepad or wheel, in the game's
control settings. The in-game test covered adding a job and reloading the
career. Key bindings in vehicles and on foot still need separate checks.

Type quantities without a thousands separator: `18000`, not `18.000`, which is
read as 18 (a decimal point or comma such as `12.5` or `12,5` is read as a
decimal fraction). The first job step after adding is to claim it; all keys
except `Left Ctrl + J` work only while the board is open.

## One job from add to clear

Record a delivery of 18,000 litres of wheat from your farm silo to the bakery.
You drive the load yourself. When you arrive, mark the job as finished on the
board and clear the entry.

### 1. Open the board

Press `Left Ctrl + J`. The board appears on the left side of the screen:

```text
Job board - 0 jobs
Ctrl+Up/Down select, Return next step, Backspace hand back, N add, Delete clear
```

### 2. Add the job

Press `Left Ctrl + N`. The game opens four text prompts one after another (up
to 64 characters each):

1. **Cargo**: type `Wheat` and confirm **OK**.
2. **Quantity (no thousands separator)**: type `18000` and confirm **OK**.
3. **Source**: type `Farm silo` and confirm **OK**.
4. **Destination**: type `Bakery` and confirm **OK**.

If you cancel any prompt, the unfinished job is dropped. If you leave a field
blank or enter an invalid quantity, the same prompt opens again with the reason
in front of the label.

Once all four fields are confirmed, the new job sits on the board as `open`
with `-` as its holder, selected by `>`:

```text
Job board - 1 jobs
> Wheat | 18000 | Farm silo -> Bakery | open | -
Ctrl+Up/Down select, Return next step, Backspace hand back, N add, Delete clear
```

### 3. Claim the job

With the job selected (use `Left Ctrl + Up` or `Left Ctrl + Down` when several
jobs are on the board), press `Left Ctrl + Enter` once. Its state changes from
`open` to `claimed`, and the holder column shows `you`:

```text
> Wheat | 18000 | Farm silo -> Bakery | claimed | you
```

### 4. Start the job

When you begin loading or driving, press `Left Ctrl + Enter` a second time. Its
state changes from `claimed` to `active`:

```text
> Wheat | 18000 | Farm silo -> Bakery | active | you
```

If you need to put a `claimed` or `active` job aside, press
`Left Ctrl + Backspace`. That hands the job back to `open` with `-` as its
holder so you can claim it again later.

### 5. Finish the job

After you deliver the load yourself in the game, open the board if you closed
it, select the job, and press `Left Ctrl + Enter` a third time. Its state
changes from `active` to `finished` and keeps `you` as the claimant who
finished it:

```text
> Wheat | 18000 | Farm silo -> Bakery | finished | you
```

Pressing `Left Ctrl + Enter` again on a `finished` job leaves it unchanged and
shows `This job is already finished` above the hint line until your next valid
board action.

### 6. Save and clear

When you save the game, FAE writes the current board to your savegame folder
automatically. Return briefly from the pause menu after saving so you can see
if any yellow warning notice appeared above the board; details are in
[Save and load](reference.md#save-and-load).

When you want finished jobs off the list, press `Left Ctrl + Delete` while the
board is open. All `finished` jobs are removed together; `open`, `claimed` and
`active` jobs stay in the order they were added.
