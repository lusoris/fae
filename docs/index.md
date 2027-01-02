---
hide:
  - navigation
  - toc
---

<!-- markdownlint-disable MD013 MD033 MD041 -->

<div class="vx-hero" markdown>

<div class="vx-hero__intro" markdown>

# BullShift

Keep track of transport jobs in Farming Simulator 25. Haul wheat from the silo to the mill. Follow the directions yourself or hand the job to the game’s helper. The board keeps a record of each load.

[Build the mod](install.md#build-from-source){ .md-button .md-button--primary }
[Your first delivery](guide.md){ .md-button }

</div>

<picture class="bullshift-brand">
  <img src="assets/bullshift/brand-dark-static.svg" width="760" alt="BullShift — All torque. No bull.">
</picture>

</div>

<div class="bullshift-status" markdown>

**Moving from FAE?** BullShift loads the job board of a career saved with FAE 0.1.0. One such career was imported, saved and loaded again in FS25 1.26 on 2026-12-31. Keep the original career safe and check your jobs on a copy. See [Moving an existing career](install.md#moving-an-existing-career). The earlier [FAE 0.1.0](https://github.com/lusoris/bullshift/releases/tag/v0.1.0) download remains available. Its in-game test results apply to that build.

</div>

## Start here

<div class="vx-steps" markdown>

1. [Install](install.md) `FS25_BullShift.zip` into your `mods` folder and enable **BullShift Job Board** on a copy of your savegame.
2. [Follow the guide](guide.md) to open the board (`Left Ctrl + J`), add a job, and take it from open to finished.
3. [Check the reference](reference.md) for every key, state rule, limit, save file, screen notice and `log.txt` line.
4. [Read the roadmap](roadmap.md) to see what is planned next, or [report a problem](https://github.com/lusoris/bullshift/issues).

</div>

## Today and not yet

<div class="grid cards bullshift-cards" markdown>

- ### Job board

    ---

    - Single-player job board for PC. FAE 0.1.0 passed a save and reload test on FS25 1.26.0.0.
    - Add up to 256 jobs at once: cargo, quantity, source and destination.
    - Claim, start, finish or hand back each job by hand, and clear finished jobs.
    - Follow route guidance, track litres and [hand a job to the game’s helper](guide.md#let-a-helper-drive).
    - Saved with your career, with a checksum and a backup from the previous save.
    - English and German text; keys can be changed in the game's control settings.

- ### Not yet

    ---

    - No payments for completing jobs.
    - No handover to AutoDrive or Courseplay.
    - Does not run in multiplayer.
    - Does not run on consoles, which accept mods only from the publisher's ModHub.

</div>

## How a job moves through the board

<figure class="bullshift-figure" markdown>

![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.light.svg#only-light)
![Job states: open moves to claimed, active and finished with Left Ctrl + Enter; claimed and active return to open with Left Ctrl + Backspace; finished jobs are removed with Left Ctrl + Delete.](assets/figures/job-flow.dark.svg#only-dark)

<figcaption markdown>A new job starts as `open`. `Left Ctrl + Enter` steps the selected job forward (`claim`, `start`, `finish`), `Left Ctrl + Backspace` hands a `claimed` or `active` job back to `open`, and `Left Ctrl + Delete` removes all `finished` jobs from the board. On a small screen, [open the figure on its own](assets/figures/job-flow.light.svg) to zoom in.</figcaption>

</figure>

## Project links

- [Roadmap](roadmap.md): what 0.1.0, 0.2.0 and later versions cover. No dates are set.
- [Release notes](releases/0.1.0.md): what 0.1.0 contains.
- [Issue list on GitHub](https://github.com/lusoris/bullshift/issues): [input and recovery checks](https://github.com/lusoris/bullshift/issues/253) and bug reports.
- [Source repository on GitHub](https://github.com/lusoris/bullshift) with the [Lua](https://www.lua.org/) mod code, packer and tests under EUPL-1.2.
- The [GIANTS scripting reference for FS25](https://gdn.giants-software.com/documentation_scripting_fs25.php) describes script version 1.20.0.0. The earlier FAE tests used game version 1.26.0.0. Check version-specific behavior against the SDK bundled with your game. See the [runtime checks in BullShiftMod.lua](https://github.com/lusoris/bullshift/blob/main/lua/bullshift/BullShiftMod.lua) for calls the reference omits.

## The name

BullShift (pronounced “bull shift”) pairs the strength of a bull with a shift of work. The project began as Field Autonomy Engine (FAE).
