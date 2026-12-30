# Install the FAE job board

FAE 0.2.0 adds a transport job board to Farming Simulator 25. Drive with
on-screen directions and a map marker, or hand the job to a helper.
FAE saves the board and delivery receipts with your career.

## What you need

- Farming Simulator 25 on PC. Consoles are unsupported.
- A single-player career. **Multiplayer is switched off in 0.2.0.**

We checked the mod in FS25 1.26.0.0 on Linux with Proton on the base map.
We did not try a gamepad or steering wheel. See the
[release notes](releases/0.2.0.md) for helper limits and AutoDrive tests.

## Install

1. [Download `FS25_FAE.zip` for version 0.2.0](https://github.com/lusoris/fae/releases/download/v0.2.0/FS25_FAE.zip)
   or [build from source](#build-from-source).
2. Copy `FS25_FAE.zip` into the game's `mods` folder. Keep the name and leave
   the ZIP packed. On Windows, use `Documents\My Games\FarmingSimulator2025\mods`.
   On Linux with Steam and Proton, use the same path inside the game's Proton
   prefix.
3. Start a new career or open a copy of your save. Select **FAE Job Board**
   (**FAE Auftragstafel** in German) in the list of mods.
4. Press `Left Ctrl + J` to open the board. Choose **Add job**. If the menu
   cannot open, use `Left Ctrl + N` on the text board instead.

To verify a download, compare the SHA-256 of `FS25_FAE.zip` with its entry
in `SHA256SUMS` on the same release.

Upgrading from 0.1.0? Back up your save, then replace the ZIP. Keep your
board file. Your jobs carry over to 0.2.0.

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
