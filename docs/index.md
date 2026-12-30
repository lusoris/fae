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

Haul wheat from the silo to the mill. Follow the turn directions or hand the job to a helper. FAE measures what you load and unload, then saves the receipts with your job board.

Play in a single-player career on [Farming Simulator 25 for PC](https://www.farming-simulator.com/about.php?platform=pc&game=fs25).

[Download FS25_FAE.zip](https://github.com/lusoris/fae/releases/download/v0.2.0/FS25_FAE.zip){ .md-button .md-button--primary }
[Install](install.md){ .md-button }
[How it works](guide.md){ .md-button }

</div>

<picture class="fae-tractor">
  <source media="(max-width: 600px)" srcset="assets/readme-phone.svg">
  <img src="assets/readme.svg" width="100%" alt="fae — work in the field, game first. A red tractor crosses from pixel art into a wheat field.">
</picture>

</div>

<div class="fae-status" markdown>

**Try FAE 0.2.0 in a new single-player career.** Keep the downloaded ZIP intact or [build it from source](install.md#build-from-source). Back up an existing save before testing. See [what we checked in FS25 1.26.0.0](releases/0.2.0.md#checked-in-the-game).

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

- ### Today (0.2.0)

    ---

    - Add, claim, start, finish or hand back jobs in the menu. Clear finished jobs.
    - See the next stop, distance and turns on screen. Find the green job sign on the map.
    - Press `Left Ctrl + K` in your vehicle with the menu closed to hand a guided job to a helper. Press it again to take over.
    - If the board file is missing or damaged, FAE loads the previous board when available and shows a message.

- ### Not yet

    ---

    - Multiplayer is switched off in 0.2.0. [Issue 152](https://github.com/lusoris/fae/issues/152) tracks it for 0.2.1.
    - [Courseplay support](https://github.com/lusoris/fae/issues/261) is not included. We tried AutoDrive, an optional mod, only on a road network linked by hand.
    - Gamepad and steering wheel controls are untested. Consoles are unsupported.
    - FAE does not check sale payments or control real machines.

</div>

## How a job moves through the board

Use the buttons in the menu. If the menu cannot open, the text board uses the shortcuts below.

<figure class="fae-figure" markdown>

![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.light.svg#only-light)
![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.dark.svg#only-dark)

<figcaption markdown>**Hand back** reopens a claimed or active job. **Remove finished** clears all finished jobs. [Open the figure on its own](assets/figures/job-flow.light.svg) to zoom in.</figcaption>

</figure>

## Project links

- [Roadmap](roadmap.md) for planned work.
- [Release notes](releases/0.2.0.md) for changes, limits and upgrade instructions.
- [Issue list on GitHub](https://github.com/lusoris/fae/issues) for bug reports.
- [Source repository on GitHub](https://github.com/lusoris/fae) with the [Lua](https://www.lua.org/) mod code, packer and tests under EUPL-1.2.
- The [GIANTS scripting reference for FS25](https://gdn.giants-software.com/documentation_scripting_fs25.php) describes script version 1.20.0.0. We tested the mod on game version 1.26.0.0. Check version-specific behavior against the SDK bundled with your game. See the [runtime checks in FaeMod.lua](https://github.com/lusoris/fae/blob/main/lua/fae/FaeMod.lua) for calls the reference omits.

## The name

The long-term aim is to help plan work on real farms, in forests, in transport and on building sites. The game is the first test environment.

FAE stands for Field Autonomy Engine and is spoken as one word, like "fay". "Field" means work out in the field of any kind: farm, forest, transport or building site. The first working title was "Farm Autonomy Engine".
