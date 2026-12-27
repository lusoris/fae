# fae

Offline-first, free and modular operations framework. First target: a
Farming Simulator 25 (FS25) mod that serves people who want to play the game,
not only automate it: a manual job board, guided work, mixed human and
automated work, and full delegation where the game's own state shows the
vehicle can do the job.

Status: first mod slice, not released. The manual job board (work package P05)
is in `lua/fae/` and `mod/`: add a job, claim it, start it, finish it or hand
it back, and keep the board in the savegame. Its tests run outside the game
against stubbed game calls. The packaged board retained one job after saving and reloading a
single-player career on FS25 1.26.0.0. [Issue 237](https://github.com/lusoris/fae/issues/237)
tracks the remaining in-game checks.

## The name

FAE stands for Field Autonomy Engine and sounds like “fay”. The original
name was [Farm Autonomy Engine](docs/research/v048-import.md). “Field” also covers work in forests,
transport and construction.

## Start here

- [Installation](docs/install.md) covers setup, updates and removal.
- [Player guide](docs/guide.md) shows how to add and complete a job.
- [Reference](docs/reference.md) lists controls, limits and save recovery.
- [docs/releases/0.1.0.md](docs/releases/0.1.0.md): what the first version
  does and does not do.
- [handoff/README.md](handoff/README.md): what the handoff pack is and what it
  is missing.
- [handoff/AGENTS.md](handoff/AGENTS.md): mission and operating rules for
  coding agents.
- [handoff/controller/START-HERE.md](handoff/controller/START-HERE.md): the
  execution sequence (work packages P00 to P17).
- [handoff/registries/modules.json](handoff/registries/modules.json): the
  logical module owners M01 to M18.
- [docs/p01/fs25-census.md](docs/p01/fs25-census.md): what the installed
  FS25 build and its SDK show, what stays unknown, and the probe plan.
- [docs/research/v048-import.md](docs/research/v048-import.md): the
  cumulative research archive v0.48, verified and reconciled against the
  handoff evidence. It supersedes the v0.48 gap in the handoff's recovery
  notes.
- [research/v0.48/README.md](research/v0.48/README.md): the v0.48 research
  text itself, byte for byte (Markdown and JSON; the Python experiments
  follow later, see the import record).
- [docs/adr/0001-giants-editor-mcp.md](docs/adr/0001-giants-editor-mcp.md):
  a proposal, not yet adopted, for which GIANTS Editor MCP server fae would
  use as development tooling, and why only its read-only tools. Nothing in
  the tree runs it yet.

`handoff/` is evidence and stays byte-identical to its manifest, with one
recorded exception: `handoff/AGENTS.md` was rewritten in the terse agent
register and its manifest row updated. New work goes outside `handoff/`.
Research archives imported with `handoff/tools/import_archive.py` land in
`handoff/imports/`, which git ignores.

## Check the tree

```sh
make verify-all
```

This runs the Praetor gates (agent context, audit, secret scan) and then:

- `python3 -I handoff/tools/verify.py`: every handoff file matches the size
  and SHA-256 in `handoff/MANIFEST.json`.
- `reuse lint`: every file has a licence and copyright statement.
- `python3 -I handoff/tools/run_references.py`: the five synthetic reference
  experiments in `handoff/evidence/recent/` reproduce their recorded results.
  These are synthetic test references, not game or real-world data.
- `python3 -I -m unittest discover -s tests -p 'test_*.py'`: unit tests for
  the tools in `tools/`, run on synthetic fixtures (no game install needed).
  The suite needs PyYAML 6 (`python-yaml` from the system packages, or
  `pip install pyyaml`); the YAML oracle tests fail, not skip, without it.

The targets live in the [Makefile](Makefile).

## Clean room

fae copies no code from AutoDrive, Courseplay or any other FS mod, and ships
no game assets. Those mods are benchmarks: their observable behaviour, their
reported problems and measured baselines, which fae aims to beat. Game
behaviour is taken from the installed game and the publisher's documentation,
never invented.

## Licence

Licensed under the [European Union Public Licence v. 1.2](LICENSE)
(EUPL-1.2). Licence and copyright data for every file follow the
[REUSE](https://reuse.software/) specification; see [REUSE.toml](REUSE.toml)
and [LICENSES/](LICENSES/).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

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
