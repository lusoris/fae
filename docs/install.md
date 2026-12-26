# Install the FAE job board

FAE adds a job board to Farming Simulator 25. You write down a transport job,
claim it, do it yourself and tick it off. The board is saved with your game.

**Not proven yet:** no one has loaded the packaged mod in the game so far, so it
is not proven on version 1.26, the one it is written for. No release has been
published, so there is nothing to download. The open check is
[issue 237](https://github.com/lusoris/fae/issues/237). Make a copy of your
savegame before you try it.

## What you need

- Farming Simulator 25 on a PC. Version 0.1.0 is written for game version
  1.26.
- A single-player savegame. Multiplayer is switched off in this version.
- Git and Python 3 (standard library only) to build the mod zip from the source.

Consoles are not supported: they take mods only from the publisher's ModHub.

## Install

### Build the zip (today)

Because no release exists yet, build `FS25_FAE.zip` from a clean copy of the
source repository:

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
copy and `SHA256SUMS`).

1. Copy `dist/FS25_FAE.zip` into the game's `mods` folder. Do not unpack it and
   do not rename it: the game takes the mod's name from the file name. On
   Windows the folder is `Documents\My Games\FarmingSimulator2025\mods`. On
   Linux with Steam and Proton the same path lies inside the game's Proton
   prefix.
2. Start the game, open a copy of your savegame and tick **FAE Job Board**
   (**FAE Auftragstafel** in German) in the list of mods.

### Download a release (when one exists)

Once a release is published on the
[releases page](https://github.com/lusoris/fae/releases):

1. Download `FS25_FAE.zip` from the
   [releases page](https://github.com/lusoris/fae/releases). Do not unpack it
   and do not rename it: the game takes the mod's name from the file name.
2. Put the file in the game's `mods` folder (`Documents\My Games\FarmingSimulator2025\mods`
   on Windows, or the same path inside the game's Proton prefix on Linux with
   Steam and Proton).
3. Start the game, open your savegame and tick **FAE Job Board** in the list
   of mods.

To check that a release download is complete, compare its SHA-256 with the line
for `FS25_FAE.zip` in `SHA256SUMS` on the same release.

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
means the mod is running. A `FAE: the key for ...` line means that key is
probably taken; change it in the game's control settings. Every screen notice
and log message is listed in the [Reference](reference.md#log-lines). Report
problems in the [issue list](https://github.com/lusoris/fae/issues) with those
lines.
