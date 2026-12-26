# Roadmap

FAE is meant for four fields of work: farm, forest, transport and building. It
begins in Farming Simulator 25, where a plan can be tried in a model world at
little cost. Real operations are the later direction. FAE cannot do that today:
it sends no command to a real machine, and values from the game are not
measurements of real work.

No release date is set for any version or work package on this page. Open work
is tracked on the [GitHub milestones page](https://github.com/lusoris/fae/milestones)
and the [issue list](https://github.com/lusoris/fae/issues).

## Status today

- The manual single-player job board (`lua/fae/` and `mod/`) and the release
  packer (`tools/release_pack/pack.py`) are in the repository.
- Automated tests run outside the game against stubbed game calls.
- Nobody has loaded the packaged mod inside Farming Simulator 25 yet;
  [issue 237](https://github.com/lusoris/fae/issues/237) tracks that check.
- No release exists yet, so there is nothing to download on the releases page.

## 0.1.0

First version: the manual single-player job board proven in Farming Simulator
25 ([release notes](releases/0.1.0.md)).

## 0.2.0

Planned scope on top of the job board:

- GPS guidance for manual driving
- Automation
- Road routing
- Multiplayer support
- Measured grain deliveries

## Later

After 0.2.0, planned work follows work packages P08 to P17 in order (with no
dates set):

1. **P08:** Several machines working on one job
2. **P09:** Field coverage
3. **P10:** Loading and unloading
4. **P11:** Whole-farm plan
5. **P12:** More domains
6. **P13:** Realism presets
7. **P14:** Prediction and an optional language assistant
8. **P15:** Studio and observer
9. **P16:** Public beta
10. **P17:** Headless research
