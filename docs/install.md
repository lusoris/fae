# Install the FAE job board

FAE adds a job board to Farming Simulator 25. You write down a transport job,
claim it, do it yourself and tick it off. The board is saved with your game.

**Not proven yet:** no one has loaded the packaged mod in the game so far, so it
is not proven on version 1.26, the one it is written for. The open check is
[issue 237](https://github.com/lusoris/fae/issues/237). Make a copy of your
savegame before you try it.

## What you need

- Farming Simulator 25 on a PC. Version 0.1.0 is written for game version
  1.26.
- A single-player savegame. Multiplayer is switched off in this version.

Consoles are not supported: they take mods only from the publisher's ModHub.

## Install

1. Download `FS25_FAE.zip` from the
   [releases page](https://github.com/lusoris/fae/releases). Do not unpack it
   and do not rename it: the game takes the mod's name from the file name.
2. Put the file in the game's `mods` folder. On Windows that is
   `Documents\My Games\FarmingSimulator2025\mods`. On Linux with Steam and
   Proton the same path lies inside the game's Proton prefix.
3. Start the game, open your savegame and tick **FAE Job Board** in the list
   of mods.

To check that the download is complete, compare its SHA-256 with the line for
`FS25_FAE.zip` in `SHA256SUMS` on the same release.

## Use the board

| Key | What it does |
| --- | --- |
| Left Ctrl + J | Open or close the board |
| Left Ctrl + Up / Down | Choose a job |
| Left Ctrl + N | Add a job: cargo, quantity, source, destination |
| Left Ctrl + Enter | Next step for the chosen job: claim, start, finish |
| Left Ctrl + Backspace | Hand the job back, so it is open again |
| Left Ctrl + Delete | Remove all finished jobs |

You can change the keys, or put them on a gamepad or wheel, in the game's
control settings.

Type quantities without a thousands separator: `18000`, not `18.000`, which is
read as 18. The first job step after adding is to claim it; all keys except
Left Ctrl + J work only while the board is open.

The board is a list you keep by hand. It does not drive, does not check what
you loaded and does not pay you.

## Save and load

The board is stored as `faeJobBoard.xml` in the savegame folder when you save
the game. A second file beside it, `faeJobBoardPrevious.xml`, keeps the board
of the save before.

If `faeJobBoard.xml` is missing or damaged, the mod loads the board from the
second file, if that one can be read. Check the jobs: the last changes may be
gone.

A board file whose content does not match the checksum stored in it counts as
damaged. So a file you edit by hand is refused, or replaced by the second one.

If a saved board is there and neither file can be read, or if
`faeJobBoard.xml` comes from a newer version of the mod, the board stays closed
for that session and the mod writes over neither file. The game itself may
remove them when it saves. So copy `faeJobBoard.xml` and
`faeJobBoardPrevious.xml` out of the savegame folder before the game saves
again, then leave without saving; `log.txt` names the reason.

The mod also says this in one line on the screen, above the place of the board,
also while the board is closed. There are four such lines: the board was not
saved with this game, the board cannot be saved in this session, the saved
board was not read, or the board of the save before was loaded. Left Ctrl + J
hides the line. You may only see it after the menu closes, so save, return to
the game, look, and only then leave.

The board holds 256 jobs at once; finished jobs can be cleared as often as you
like.

## Update

Replace `FS25_FAE.zip` in the `mods` folder with the new file. Do not keep two
copies under different names.

## Remove

Untick the mod or delete `FS25_FAE.zip`. Saving the game without the mod may
drop the jobs on the board, so copy your savegame first if you want to keep them.

## When something goes wrong

Open `log.txt` in the folder that holds the `mods` folder and look for lines
that start with `FAE:`. `FAE: job board ready` means the mod is running. A
`FAE: the key for ...` line means that key is probably taken; change it in the game's
control settings. Report problems in the
[issue list](https://github.com/lusoris/fae/issues) with those lines.
