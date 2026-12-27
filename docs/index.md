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

The aim is wider: Field Autonomy Engine should one day help plan real work on farms, in forests, in transport and on building sites, and the game is its first test world. It can't do any of that today.

If you like to keep track of what still needs hauling, write each job down, claim it and tick it off. The board is saved with your game. It doesn't drive for you, check your load or pay you.

[Install](install.md){ .md-button .md-button--primary }
[How it works](guide.md){ .md-button }

</div>

<div class="vx-hero__command" markdown>

Build the mod yourself

```bash
git clone --depth 1 https://github.com/lusoris/fae.git
cd fae
python3 tools/release_pack/pack.py --out dist
```

</div>

</div>

<div class="fae-status" markdown>

**Nobody has tried the packaged mod in the game yet**, so copy your savegame first. There is no download yet; the three commands above build the mod as `dist/FS25_FAE.zip`. It is made for single-player on PC, game version 1.26. [Issue 237](https://github.com/lusoris/fae/issues/237) tracks the first try in the game.

</div>

## Start here

<div class="vx-steps" markdown>

1. [Build and install](install.md) `FS25_FAE.zip` into your `mods` folder and enable **FAE Job Board** on a copy of your savegame.
2. [Follow the guide](guide.md) to open the board (`Left Ctrl + J`), add a job, and take it from open to finished.
3. [Check the reference](reference.md) for every key, state rule, limit, save file, screen notice and `log.txt` line.
4. [Read the roadmap](roadmap.md) to see what is planned next, or [report a problem](https://github.com/lusoris/fae/issues).

</div>

## Today and not yet

<div class="grid cards fae-cards" markdown>

- ### Today (0.1.0 in progress)

    ---

    - Single-player job board for PC, written for game version 1.26 (not proven in the game yet).
    - Add up to 256 jobs at once: cargo, quantity, source and destination.
    - Claim, start, finish or hand back each job by hand, and clear finished jobs.
    - Saved in the savegame folder with a backup file from the save before and a checksum check.
    - English and German text; keys can be changed in the game's control settings.

- ### Not yet

    ---

    - No published release download yet, and not loaded inside the game yet ([issue 237](https://github.com/lusoris/fae/issues/237)).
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
- [Issue list on GitHub](https://github.com/lusoris/fae/issues): open checks (including [issue 237](https://github.com/lusoris/fae/issues/237)) and bug reports.
- [Source repository on GitHub](https://github.com/lusoris/fae): Lua mod code, packer and tests under EUPL-1.2.

## The name

FAE stands for Field Autonomy Engine and is spoken as one word, like "fay". "Field" means work out in the field of any kind: farm, forest, transport or building site. The first working title was "Farm Autonomy Engine".
