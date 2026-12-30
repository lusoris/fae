---
hide:
  - navigation
  - toc
---

<!-- markdownlint-disable MD013 MD033 MD041 -->

<div class="vx-hero" markdown>

<div class="vx-hero__intro" markdown>

# A job board for your farm

FAE is a free Farming Simulator 25 mod that gives you a job board for your transport jobs.

Haul wheat from the silo to the mill, save halfway through the trip and pick up where you left off. You drive and mark each delivery complete. The board keeps the list with your save.

The long-term aim is to help plan real work on farms, in forests, in transport and on building sites. The game is the first place to try it. Today the mod only tracks jobs in the game.

Play in a single-player career on [Farming Simulator 25 for PC](https://www.farming-simulator.com/about.php?platform=pc&game=fs25).

[Download FS25_FAE.zip](https://github.com/lusoris/fae/releases/download/v0.1.0/FS25_FAE.zip){ .md-button .md-button--primary }
[Install](install.md){ .md-button }
[How it works](guide.md){ .md-button }

</div>

<picture class="fae-tractor">
  <source media="(max-width: 600px)" srcset="assets/readme-phone.svg">
  <img src="assets/readme.svg" width="100%" alt="fae — work in the field, game first. A red tractor crosses from pixel art into a wheat field.">
</picture>

</div>

<div class="fae-status" markdown>

**Try it in a new single-player career.** Keep the downloaded ZIP intact or [build it from source](install.md#build-from-source). On PC, Farming Simulator 25 version 1.26.0.0 loaded the ZIP and restored a job after saving and reloading the career. Back up an existing save before testing. [Issue 237](https://github.com/lusoris/fae/issues/237) records the test results.

</div>

## Start here

<div class="vx-steps" markdown>

1. [Install](install.md) `FS25_FAE.zip` into your `mods` folder and enable **FAE Job Board** on a copy of your savegame.
2. [Follow the guide](guide.md) to open the board (`Left Ctrl + J`), add a job, and take it from open to finished.
3. [Check the reference](reference.md) for every key, state rule, limit, save file, screen notice and `log.txt` line.
4. [Read the roadmap](roadmap.md) to see what is planned next, or [report a problem](https://github.com/lusoris/fae/issues).

</div>

## Today and not yet

<div class="grid cards fae-cards" markdown>

- ### Job board (0.1.0)

    ---

    - Single-player job board for PC, tested through save and reload on version 1.26.0.0.
    - Add up to 256 jobs at once: cargo, quantity, source and destination.
    - Claim, start, finish or hand back each job by hand, and clear finished jobs.
    - Saved in the savegame folder with a backup file from the save before and a checksum check.
    - English and German text; keys can be changed in the game's control settings.

- ### Not yet

    ---

    - Does not drive vehicles, guide you on the map or run helpers.
    - Does not check what cargo you loaded and does not pay money.
    - Does not run in multiplayer.
    - Does not run on consoles, which accept mods only from the publisher's ModHub.

</div>

## How a job moves through the board

<figure class="fae-figure" markdown>

![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.light.svg#only-light)
![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.dark.svg#only-dark)

<figcaption markdown>A new job starts as `open`. `Left Ctrl + Enter` steps the selected job forward (`claim`, `start`, `finish`), `Left Ctrl + Backspace` hands a `claimed` or `active` job back to `open`, and `Left Ctrl + Delete` removes all `finished` jobs from the board. On a small screen, [open the figure on its own](assets/figures/job-flow.light.svg) to zoom in.</figcaption>

</figure>

## Project links

- [Roadmap](roadmap.md): what 0.1.0, 0.2.0 and later versions cover. No dates are set.
- [Release notes](releases/0.1.0.md): what 0.1.0 contains.
- [Issue list on GitHub](https://github.com/lusoris/fae/issues): [input and recovery checks](https://github.com/lusoris/fae/issues/253) and bug reports.
- [Source repository on GitHub](https://github.com/lusoris/fae) with the [Lua](https://www.lua.org/) mod code, packer and tests under EUPL-1.2.
- The [GIANTS scripting reference for FS25](https://gdn.giants-software.com/documentation_scripting_fs25.php) describes script version 1.20.0.0. We tested the mod on game version 1.26.0.0. Check version-specific behavior against the SDK bundled with your game. See the [runtime checks in FaeMod.lua](https://github.com/lusoris/fae/blob/main/lua/fae/FaeMod.lua) for calls the reference omits.

## The name

FAE stands for Field Autonomy Engine and is spoken as one word, like "fay". "Field" means work out in the field of any kind: farm, forest, transport or building site. The first working title was "Farm Autonomy Engine".
