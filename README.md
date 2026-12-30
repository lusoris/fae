<!-- markdownlint-disable MD013 MD033 MD036 MD041 -->
# FAE

FAE is a free Farming Simulator 25 mod that gives you a job board for your transport jobs.

[![Site](https://github.com/lusoris/fae/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/pages.yml)
[![Code scanning](https://github.com/lusoris/fae/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/codeql.yml)
[![REUSE](https://github.com/lusoris/fae/actions/workflows/reuse.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/reuse.yml)

<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/readme-phone.svg">
  <img src="docs/assets/readme.svg" width="100%" alt="fae — work in the field, game first. A red tractor crosses from pixel art into a wheat field.">
</picture>

**[Player site](https://lusoris.github.io/fae/)** · [Installation](docs/install.md) · [Controls](docs/guide.md) · [Roadmap](docs/roadmap.md)

Haul wheat from the silo to the mill. Follow turn directions yourself or hand the job to a helper. FAE measures what you load and unload. Your board and delivery receipts stay with your save.

## Play on PC

You need [Farming Simulator 25 for PC](https://www.farming-simulator.com/about.php?platform=pc&game=fs25). **Multiplayer is switched off in 0.2.0.** Start a new single-player career or back up your save.

**[Download FAE 0.2.0 for single player](https://github.com/lusoris/fae/releases/download/v0.2.0/FS25_FAE.zip)** · [Release notes](docs/releases/0.2.0.md) · [Build from source](docs/install.md#build-from-source)

1. Put `FS25_FAE.zip` in your [mods folder](docs/install.md). Leave it zipped.
2. Select **FAE Job Board** (**FAE Auftragstafel** in German) when you open the career.
3. Press **Left Ctrl + J** to open the board. Choose **Add job** and enter the cargo, quantity, pickup and destination.

## Your first delivery

Select the job and choose **Claim**. Close the menu with **Esc**. Look for the next stop and distance on screen and the green sign on the map.

To [let a helper drive](docs/guide.md#let-a-helper-drive), press **Left Ctrl + K** in your vehicle. Press it again to take over. If you stop the game's helper early with **H**, claim the job again on the board.

Use **Start**, **Finish** or **Hand back** in the menu. If the menu cannot open, the text board uses the shortcuts below.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/figures/job-flow.dark.svg">
  <img src="docs/assets/figures/job-flow.light.svg" alt="A job moves from open to claimed to active to finished. Hand back a claimed or active job to reopen it. Left Ctrl plus Delete clears all finished jobs.">
</picture>

The game's helper can load more than the job asks for. FAE does not check the sale payment. See the [limits](docs/releases/0.2.0.md#limits) and [save recovery instructions](docs/reference.md#save-and-load).

## The name

FAE stands for Field Autonomy Engine and sounds like “fay”. The original
name was [Farm Autonomy Engine](docs/research/v048-import.md). “Field” also covers work in forests,
transport and construction.

## Contribute

The job board runs in [Lua](https://www.lua.org/). The [GIANTS scripting reference for FS25](https://gdn.giants-software.com/documentation_scripting_fs25.php) describes script version 1.20.0.0. We tested the mod on game version 1.26.0.0. Check version-specific behavior against the SDK bundled with your game. For calls missing from the public reference, see the runtime checks in [FaeMod.lua](lua/fae/FaeMod.lua).

See the [contributor guide](CONTRIBUTING.md), [security policy](SECURITY.md) and [development handoff](handoff/README.md). Run `make verify-all` before submitting changes.

FAE is licensed under the [European Union Public Licence 1.2](LICENSE). It ships no game assets and copies no code from AutoDrive, Courseplay or other mods.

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
[praetor-hiss-agents]: https://github.com/lusoris/fae/blob/HEAD/AGENTS.md
<!-- praetor:readme-governance:end -->

</details>
