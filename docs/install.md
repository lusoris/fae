# Install the FAE job board

FAE adds a job board to Farming Simulator 25. You write down a transport job,
claim it, do it yourself and tick it off. The board opens as a dialog in the
game's menu style. Keyboard, mouse and an Xbox pad (tried with a simulated one)
work inside it. Opening it with a pad button needs **Job board** bound in the
game's control settings; that and a steering wheel have not been tried in the
game yet. The on-screen text board is kept as a fallback. The board is saved
with your game.

Checked in FS25 1.26 on 2026-12-29 in a single-player career: opening the
dialog on foot and in a vehicle (`Esc` closes), the empty-board line, adding
and cancelling an add, claiming, starting, finishing, handing back and removing
finished jobs, a new career starting empty, reloading a saved board, two saves
keeping the previous board, loading the previous board when the main file is
missing, and refusing two damaged files while carrying them across a career
save. Opening the board with a pad button, a steering wheel, multiplayer, and a
save the game cannot write have not been checked; back up your save before
trying the mod.

## What you need

- Farming Simulator 25 on a PC. Version 0.1.0 is written for game version
  1.26.
- A single-player savegame. Multiplayer is switched off in this version.

Consoles are not supported: they take mods only from the publisher's ModHub.

## Install

1. [Download `FS25_FAE.zip` for version 0.1.0](https://github.com/lusoris/fae/releases/download/v0.1.0/FS25_FAE.zip)
   or [build from source](#build-from-source).
2. Copy `FS25_FAE.zip` into the game's `mods` folder. Keep the name and leave
   the ZIP packed. On Windows, use `Documents\My Games\FarmingSimulator2025\mods`.
   On Linux with Steam and Proton, use the same path inside the game's Proton
   prefix.
3. Start the game, open a copy of your savegame and tick **FAE Job Board**
   (**FAE Auftragstafel** in German) in the list of mods.

To verify a download, compare the SHA-256 of `FS25_FAE.zip` with its entry
in `SHA256SUMS` on the same release.

## Build from source

To build the mod yourself, use Git and Python 3.10 or later in a clean checkout.

```bash
git clone --depth 1 https://github.com/lusoris/fae.git
cd fae
python3 tools/release_pack/pack.py --out dist
```

This build has been run on Linux only so far, not yet on Windows.

If you build a second time in the same checkout, delete the `dist` folder
first: the packer refuses a non-empty output folder or extra untracked files in
the checkout.

The command creates `dist/FS25_FAE.zip` (alongside a source archive, a manifest
copy and `SHA256SUMS`). Continue with [installation step 2](#install).

## Next steps

- Step-by-step walkthrough and default keys: [Guide](guide.md).
- Full key rules, job states, limits, save files, on-screen notices and log
  lines: [Reference](reference.md).

## Update

Replace `FS25_FAE.zip` in the `mods` folder with the new file. Do not keep two
copies under different names.

## Remove

Untick the mod or delete `FS25_FAE.zip`. Saving the game without the mod may
drop the jobs on the board, so copy your savegame first if you want to keep them.

## When something goes wrong

Open `log.txt` in the folder that holds the `mods` folder and look for lines
that start with `FAE:`. `FAE: job board ready, 0 jobs` (with your job count)
and `FAE: menu board ready` mean the mod and its menu dialog are running;
`FAE: menu board unavailable (...), the text board is used` means FAE fell back
to the on-screen text board. A `FAE: the key for ...` line means that key is
probably taken; change it in the game's control settings. Every screen notice
and log message is listed in the [Reference](reference.md#log-lines). Report
problems in the [issue list](https://github.com/lusoris/fae/issues) with those
lines.
