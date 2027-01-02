<!-- markdownlint-disable MD013 MD033 MD036 MD041 -->
# BullShift

BullShift is a free Farming Simulator 25 mod that gives you a job board for your transport jobs.

[![Site](https://github.com/lusoris/bullshift/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/lusoris/bullshift/actions/workflows/pages.yml)
[![Code scanning](https://github.com/lusoris/bullshift/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/lusoris/bullshift/actions/workflows/codeql.yml)
[![REUSE](https://github.com/lusoris/bullshift/actions/workflows/reuse.yml/badge.svg?branch=main)](https://github.com/lusoris/bullshift/actions/workflows/reuse.yml)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/bullshift/brand-dark-static.svg">
  <img src="docs/assets/bullshift/brand-light-static.svg" width="760" alt="BullShift — All torque. No bull.">
</picture>

**[Player site](https://lusoris.github.io/bullshift/)** · [Installation](docs/install.md) · [Controls](docs/guide.md) · [Roadmap](docs/roadmap.md)

Take a load of wheat from the silo to the mill. Follow the route yourself or [hand the job to the game’s helper](docs/guide.md#let-a-helper-drive). The board records the litres you load and unload and saves your jobs with the career.

The long-term aim is to help plan real work on farms, in forests, in transport and on building sites. The game is the first place to try it. The mod works only inside the game.

## Play on PC

You need [Farming Simulator 25 for PC](https://www.farming-simulator.com/about.php?platform=pc&game=fs25). Start with a new single-player career or back up your save.

**[Build BullShift from source](docs/install.md#build-from-source)** · [FAE 0.1.0](https://github.com/lusoris/bullshift/releases/tag/v0.1.0) · [Earlier release notes](docs/releases/0.1.0.md)

BullShift loads the job board of a career saved with FAE 0.1.0. One such career was imported, saved and loaded again in FS25 1.26 on 2026-12-31. Back up your career, move the old mod outside the mods folder and check your jobs on a copy before saving.

1. Put `FS25_BullShift.zip` in your [mods folder](docs/install.md). Leave it zipped.
2. Select **BullShift Job Board** (**BullShift Auftragstafel** in German) when you open the career.
3. Press **Left Ctrl + J** to open the board. Choose **Add job** and enter the cargo, quantity, pickup and destination.

## Your first delivery

Select a job and choose **Next step** to claim it. Close the board to see directions. For a guided job, **Left Ctrl + K** gives the wheel to the game’s helper. Press it again to take over.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/figures/job-flow.dark.svg">
  <img src="docs/assets/figures/job-flow.light.svg" alt="A job moves from open to claimed to active to finished. Hand back a claimed or active job to reopen it. Left Ctrl plus Delete clears all finished jobs.">
</picture>

In an earlier FAE [single-player test on FS25 1.26.0.0](https://github.com/lusoris/bullshift/issues/237), the board restored a job after saving and reloading the career. [Issue 253](https://github.com/lusoris/bullshift/issues/253) tracks further controls and recovery checks.

See the [reference](docs/reference.md) for save recovery and limits. The board does not pay you. Multiplayer is disabled.

## The name

BullShift (pronounced “bull shift”) pairs the strength of a bull with a shift of work. The project began as Field Autonomy Engine (FAE).

## Contribute

The job board runs in [Lua](https://www.lua.org/). The [GIANTS scripting reference for FS25](https://gdn.giants-software.com/documentation_scripting_fs25.php) describes script version 1.20.0.0. We tested the mod on game version 1.26.0.0. Check version-specific behavior against the SDK bundled with your game. For calls missing from the public reference, see the runtime checks in [BullShiftMod.lua](lua/bullshift/BullShiftMod.lua).

See the [contributor guide](CONTRIBUTING.md), [security policy](SECURITY.md) and [development handoff](handoff/README.md). Run `make verify-all` before submitting changes.

The [BullShift artwork](LICENSES/LicenseRef-BullShift-Brand.txt) may be distributed with the project. The code is licensed under the [European Union Public Licence 1.2](LICENSE). It ships no game assets and copies no code from AutoDrive, Courseplay or other mods.

<details>
<summary>Repository checks and governance</summary>

<!-- praetor:readme-governance:start -->
[![HISS Adopted][praetor-hiss-badge]][praetor-hiss-agents]

Praetor manages this repository's declared governance policy. This managed
block records adoption state; it is not a verification certificate.

**Verification**: `make verify-all` runs the repository's configured
verification cascade.

**HISS Audit**: `praetorctl audit` enforces policy, generated-surface
integrity, and the debt ratchet.

**Context Sync**: `praetorctl compile-context --verify` verifies every
generated agent context against `AGENTS.md`.

**Debt Baseline**: `.standards-baseline.json` anchors the debt ratchet at
2 recorded infractions; audit forbids growth.

[praetor-hiss-badge]: https://img.shields.io/badge/Standards-HISS%20Adopted%20(2%20baselined)-yellow
[praetor-hiss-agents]: https://github.com/lusoris/bullshift/blob/HEAD/AGENTS.md
<!-- praetor:readme-governance:end -->

</details>
