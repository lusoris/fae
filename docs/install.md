# Install the BullShift job board

BullShift adds a job board to Farming Simulator 25. Claim a transport job,
then drive or [use the game’s helper](guide.md#let-a-helper-drive). The board opens as a dialog in the
game's menu style. Keyboard, mouse and an Xbox pad (tried with a simulated one)
work inside it. Opening it with a pad button needs **Job board** bound in the
game's control settings; that and a steering wheel have not been tried in the
game yet. The on-screen text board is kept as a fallback. The board is saved
with your game.

The previous FAE build was checked in FS25 1.26 on 2026-12-29 in a single-player career: opening the
dialog on foot and in a vehicle (`Esc` closes), the empty-board line, adding
and cancelling an add, claiming, starting, finishing, handing back and removing
finished jobs, a new career starting empty, reloading a saved board, two saves
keeping the previous board, loading the previous board when the main file is
missing, and refusing two damaged files while carrying them across a career
save. Opening the board with a pad button, a steering wheel, multiplayer, and a
save the game cannot write have not been checked. On 2026-12-31 BullShift loaded a board of three
jobs saved with FAE 0.1.0, saved it and loaded it again in the game. Back up your save before trying the mod.

## What you need

- Farming Simulator 25 on a PC. Use game version 1.26 for the test career.
- A single-player savegame. Multiplayer is switched off in this version.

Consoles are not supported: they take mods only from the publisher's ModHub.

## Install

1. [Build BullShift](#build-from-source) and back up your career. Remove
   `FS25_FAE.zip` from the mods folder. Keep the original save and its board files together.
2. Copy `FS25_BullShift.zip` into the game's `mods` folder. Keep the name and leave
   the ZIP packed. On Windows, use `Documents\My Games\FarmingSimulator2025\mods`.
   On Linux with Steam and Proton, use the same path inside the game's Proton
   prefix.
3. Start the game, open a copy of your savegame and tick **BullShift Job Board**
   (**BullShift Auftragstafel** in German) in the list of mods.

For the original mod, use the [FAE 0.1.0](https://github.com/lusoris/bullshift/releases/tag/v0.1.0) release and its checksums. Renaming that ZIP does not convert it to BullShift.

## Build from source

To build the mod yourself, use Git and Python 3.10 or later in a clean checkout.

```bash
git clone --depth 1 https://github.com/lusoris/bullshift.git
cd bullshift
python3 tools/release_pack/pack.py --out dist
```

This build has been run on Linux only so far, not yet on Windows.

If you build a second time in the same checkout, delete the `dist` folder
first: the packer refuses a non-empty output folder or extra untracked files in
the checkout.

The command creates `dist/FS25_BullShift.zip` (alongside a source archive, a manifest
copy and `SHA256SUMS`). Continue with [installation step 2](#install).

## Moving an existing career

1. Copy the entire savegame folder before opening the career. Keep the backup outside the game folder.
2. Remove `FS25_FAE.zip` from `mods` and open the copy. The game says that
   **FAE Job Board** is not installed: choose **Continue**. Then tick **BullShift Job Board**
   in the list of mods; the game does not tick it for you on an old save.
   Leave `faeJobBoard.xml` and `faeJobBoardPrevious.xml` under their original names.
   If neither BullShift file exists, BullShift imports the jobs and retired IDs
   from the main file or recovers the previous board. Release 0.1.0 had no delivery receipts.
3. Press **Left Ctrl + J**. Check your jobs and quantities before saving. If anything
   is missing, quit without saving and keep the original backup. The next career
   save writes the [BullShift files](reference.md#save-and-load), and the old FAE board files
   then remain only in the backup the game makes (`savegameBackup`) and in your own copy.
4. Set your custom keys again in the controls menu. BullShift uses new action names,
   so your key bindings return to the defaults.

## Next steps

- Step-by-step walkthrough and default keys: [Guide](guide.md).
- Full key rules, job states, limits, save files, on-screen notices and log
  lines: [Reference](reference.md).

## Update

Replace `FS25_BullShift.zip` in the `mods` folder with the new file. Do not keep two
copies under different names.

## Remove

Untick the mod or delete `FS25_BullShift.zip`. Saving the game without the mod may
drop the jobs on the board, so copy your savegame first if you want to keep them.

## When something goes wrong

Open `log.txt` in the folder that holds the `mods` folder and look for lines
that start with `BullShift:`. `BullShift: job board ready, 0 jobs` (with your job count)
and `BullShift: menu board ready` mean the mod and its menu dialog are running.
On import, the first line reads `BullShift: imported <filename>, <N> jobs` and
names the FAE file that loaded.
`BullShift: menu board unavailable (...), the text board is used` means BullShift fell back
to the on-screen text board. A `BullShift: the key for ...` line means that key is
probably taken; change it in the game's control settings. Every screen notice
and log message is listed in the [Reference](reference.md#log-lines). Report
problems in the [issue list](https://github.com/lusoris/bullshift/issues) with those
lines.
