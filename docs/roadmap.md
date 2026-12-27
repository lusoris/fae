# Roadmap

FAE is meant for four fields of work: farm, forest, transport and building. It
begins in Farming Simulator 25, where a plan can be tried in a model world at
little cost. Real operations are the later direction. FAE cannot do that today:
it sends no command to a real machine, and values from the game are not
measurements of real work.

Open work
is tracked on the [GitHub milestones page](https://github.com/lusoris/fae/milestones)
and the [issue list](https://github.com/lusoris/fae/issues).

## Status today

- The manual single-player job board (`lua/fae/` and `mod/`) and the release
  packer (`tools/release_pack/pack.py`) are in the repository.
- Automated tests run outside the game against stubbed game calls.
- On 27 December 2026, FS25 1.26.0.0 under Proton loaded the ZIP built from
  `c37a81e50d41` in a new single-player career. The game reported ModDesc 117,
  accepted the mod’s descriptor version 104 and logged `FAE: job board ready, 0 jobs`.
  After adding a job, saving and returning to the menu, the same career
  reloaded with one job. The board file stayed unchanged during reload.
  [Issue 237](https://github.com/lusoris/fae/issues/237) records the test results.
  [Issue 253](https://github.com/lusoris/fae/issues/253) tracks further input and recovery checks.

## 0.1.0

The first version covers the manual single-player job board. See the
[release notes](releases/0.1.0.md) for features and the
[releases page](https://github.com/lusoris/fae/releases) for downloads.

## 0.2.0

Planned scope on top of the job board:

- GPS guidance for manual driving
- Automation
- Road routing
- Multiplayer support
- Measured grain deliveries

## Later

After 0.2.0, the plan continues in this order, with no dates set:

1. Several machines working on one job
2. Field coverage
3. Loading and unloading
4. Whole-farm plan
5. More domains
6. Realism presets
7. Prediction and an optional language assistant
8. Studio and observer
9. Public beta
10. Headless research
