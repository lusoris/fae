<!-- markdownlint-disable MD013 MD033 MD036 MD041 -->
# FAE

FAE is a free Farming Simulator 25 mod that gives you a job board for your transport jobs.

[![Site](https://github.com/lusoris/fae/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/pages.yml)
[![Code scanning](https://github.com/lusoris/fae/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/codeql.yml)
[![REUSE](https://github.com/lusoris/fae/actions/workflows/reuse.yml/badge.svg?branch=main)](https://github.com/lusoris/fae/actions/workflows/reuse.yml)

**[Player site](https://lusoris.github.io/fae/)** · [Installation](docs/install.md) · [Controls](docs/guide.md) · [Roadmap](docs/roadmap.md)

Haul wheat from the silo to the mill, save halfway through the trip and pick up where you left off. You drive and mark each delivery complete. The board keeps the list with your save.

## Try it on PC

**Single player, build from source.** In a new career on FS25 1.26.0.0, the game loaded the ZIP and restored one job after a save and reload. [Issue 237](https://github.com/lusoris/fae/issues/237) tracks the remaining checks. Back up your save first.

With Git and Python 3.10 or later, build from a clean checkout.

```sh
git clone --depth 1 https://github.com/lusoris/fae.git
cd fae
python3 tools/release_pack/pack.py --out dist
```

1. Copy `dist/FS25_FAE.zip` into your [mods folder](docs/install.md). Leave it zipped.
2. Select **FAE Job Board** (**FAE Auftragstafel** in German) when you open the career.
3. Press **Left Ctrl + J** to open the board. Press **Left Ctrl + N** to add cargo, quantity, pickup and destination.

## Your first delivery

Select a job with **Left Ctrl + ↑ / ↓**. Press **Left Ctrl + Enter** to claim it, again to start it and once more to finish. Use **Left Ctrl + Backspace** to hand it back.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/figures/job-flow.dark.svg">
  <img src="docs/assets/figures/job-flow.light.svg" alt="A job moves from open to claimed to active to finished. Hand back a claimed or active job to reopen it. Left Ctrl plus Delete clears all finished jobs.">
</picture>

See the [reference](docs/reference.md) for save recovery and limits. FAE does not drive, verify loads or pay you.

## The name

FAE stands for Field Autonomy Engine and sounds like “fay”. The original
name was [Farm Autonomy Engine](docs/research/v048-import.md). “Field” also covers work in forests,
transport and construction.

## Contribute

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
