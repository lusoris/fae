---
hide:
  - navigation
  - toc
---

<!-- markdownlint-disable MD013 MD033 MD041 -->

<div class="vx-hero" markdown>

<div class="vx-hero__intro" markdown>

# Work in the field, planned in one place

FAE, the Field Autonomy Engine, is a modular framework for work in the field: farm, forest, transport and building. It starts in Farming Simulator 25, because a game is a cheap model world that anyone can change. Use in real operations is the later direction, not something FAE can do today.

**What exists today** is a free, offline job board mod for single-player Farming Simulator 25 on PC. You write down transport jobs, drive them yourself and tick them off.

[Install](install.md){ .md-button .md-button--primary }
[How it works](guide.md){ .md-button }

</div>

<div class="vx-hero__command" markdown>

Build the mod zip

```bash
git clone --depth 1 https://github.com/lusoris/fae.git
cd fae
python3 tools/release_pack/pack.py --out dist
```

</div>

</div>

<div class="fae-status" markdown>

**Status today:** nobody has loaded the packaged mod in Farming Simulator 25 yet ([issue 237](https://github.com/lusoris/fae/issues/237)). No release exists yet, so there is nothing to download; build `dist/FS25_FAE.zip` with the three commands above. Automated tests currently run outside the game against stubbed game calls. Make a copy of your savegame before you try the mod.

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

- **Today (0.1.0 in progress)**

    ---

    - Single-player job board for PC, written for game version 1.26 (not proven in the game yet).
    - Add up to 256 jobs at once: cargo, quantity, source and destination.
    - Claim, start, finish or hand back each job by hand, and clear finished jobs.
    - Saved in the savegame folder with a backup file from the save before and a checksum check.
    - English and German text; keys can be changed in the game's control settings.

- **Not yet**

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

<figcaption markdown>A new job starts as `open`. `Left Ctrl + Enter` steps the selected job forward (`claim`, `start`, `finish`), `Left Ctrl + Backspace` hands a `claimed` or `active` job back to `open`, and `Left Ctrl + Delete` removes all `finished` jobs from the board.</figcaption>

</figure>

## Project links

- [Roadmap](roadmap.md): what 0.1.0, 0.2.0 and later work packages cover. No dates are set.
- [Release notes](releases/0.1.0.md): summary of the 0.1.0 slice.
- [Issue list on GitHub](https://github.com/lusoris/fae/issues): open checks (including [issue 237](https://github.com/lusoris/fae/issues/237)) and bug reports.
- [Source repository on GitHub](https://github.com/lusoris/fae): Lua mod code, packer and tests under EUPL-1.2.

## The name

FAE stands for Field Autonomy Engine. "Field" means work out in the field of any kind: farm, forest, transport or building site. The first working title was "Farm Autonomy Engine".
