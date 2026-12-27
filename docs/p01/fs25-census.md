<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# P01: FS25 census

## Career check on 27 December 2026

The [December census](https://github.com/lusoris/fae/blob/ab9a8b78a98cf7b2e21a7befb012f62dbce02299/docs/p01/fs25-census.json)
matched the installed version to the Steam header from the
[save and reload check](https://github.com/lusoris/fae/issues/237).
These are the relevant lines from `log.txt`, with other fields omitted.

```text
Farming Simulator 25 (Steam)
  Game-Version: 1.26.0.0
  Build-Id: b42740
  Time: 2026-12-27 15:20:28
  ModDesc Version: 117
```

The game reported descriptor level 117 and loaded FAE with descriptor 104.
The census reported `profile.log.applies_to_installed_version` as `true` and
cleared the `moddesc_version` gap. This does not establish a rejection
boundary or describe the older build below.

## First read-only pass on 30 November 2026

This was the first read-only census of an installed Farming Simulator 25 for
work package P01 ([handoff/registries/work-packages.json](../../handoff/registries/work-packages.json)).
It recorded the installation, the bundled SDK and the last game log.
The census left runtime questions for later probes. It changed no game
files and did not start the game.

- Checked: 2026-11-30, on the maintainer's workstation.
- Raw output: [original census](https://github.com/lusoris/fae/blob/b1b868d4cfa3947db10045bd0ffb53168bc91670/docs/p01/fs25-census.json),
  schema `fae.p01.census/1`.
- Tool: [tools/fs25_census/census.py](../../tools/fs25_census/census.py),
  tested by [tests/test_fs25_census.py](../../tests/test_fs25_census.py).

## Reproduce

The command refreshes the [working census](fs25-census.json). The dated
links above point to the original results.

```sh
python3 -I tools/fs25_census/census.py \
  --library <steam library root> \
  --profile "<Proton prefix>/drive_c/users/steamuser/Documents/My Games/FarmingSimulator2025" \
  --out docs/p01/fs25-census.json
```

The tool reads only allow-listed fields and emits no absolute paths. It never
reads the Steam account id (`LastOwner` in the app manifest), the DLC licence
file (`extraContent.xml`) or game settings, and it reports paid DLC as a
count, not by name. The tests plant a fake account id, home path, licence key
and DLC name and check that none of them reach the output.

## November installation

| Fact | Value | Source |
| :--- | :--- | :--- |
| Steam app id | 2300320 | app manifest |
| Steam build id | 26406045 (target 26406045, state 4 = fully installed) | app manifest |
| Game version | 1.25.1.0 | `VERSION` in the install folder |
| Last update | 2026-11-07T14:39:30Z | app manifest `LastUpdated` |
| Size on disk | 58,064,318,861 bytes | app manifest |
| Runtime | Proton 10.0-105 (Windows build on Linux) | prefix `version` file |
| Executables | `FarmingSimulator2025.exe`, `dedicatedServer.exe` | install folder |
| Base maps | `mapAS`, `mapEU`, `mapUS` | `data/maps/` |
| Paid DLC folders | 11 | `pdlc/` |
| Fill types (base) | 177, including `WHEAT` and `BARLEY` | `data/maps/maps_fillTypes.xml` |
| Vehicle specializations | 164 | `sdk/xmlDoku/specializations.xml` |

A dedicated server binary ships with the game, so the multiplayer
client/server split is a real target for P01's server/client fields. How mod
code behaves on each side is still unobserved (see the probe plan).

## November modding interface

| Source | What it held | Version it described |
| :--- | :--- | :--- |
| `sdk/debugger/scriptBinding.xml` | 819 engine functions in 32 categories (names, parameters, return values) | file dated 2026-10-17 |
| `sdk/debugger/gameSource.zip` | 1053 entries, 961 Lua files of the game's own scripts (vehicles 351, gui 130, placeables 97, ai 61, missions 6) | archive dated 2026-11-07 |
| `sdk/scriptBindingChanges.txt` | engine API changes per game version | file dated 2025-10-26 |
| `sdk/xmlDoku/` | 14 reference XML files (specializations, vehicle types, input actions, store categories and others) | shipped with the install |
| GDN online LuaDoc | class reference for the game scripts | script v1.20.0.0 |

The online LuaDoc (gdn.giants-software.com, "LUADOC - FARMING SIMULATOR 25")
documented script version 1.20.0.0, five minor versions behind the November
installation of 1.25.1.0. The bundled `gameSource.zip` was the closer
reference for that build. FAE uses it locally and never copies it into
this repository, quotes it or sends it to a hosted service.

No Lua file in the November `gameSource.zip` read `descVersion`. Neither
`scriptBinding.xml` nor `scriptBindingChanges.txt` mentioned it. Those files
could not establish the descriptor level for 1.25.1.0, and the December
career log applies only to 1.26.0.0.

## Gaps in the November census

| Fact | Last observation | Why unknown | Probe |
| :--- | :--- | :--- | :--- |
| modDesc `descVersion` accepted by 1.25.1.0 | 104, in the game log of 2025-11-01 on version 1.14.0.1 | the only log is from an older version; the SDK does not state it | A |
| Mod script load order and event hooks on 1.25.1.0 | none | needs a running game with a test mod | B |
| Native AI job types in a running session | 61 AI script files in `gameSource.zip` | file names are not runtime behaviour | B |
| Client/server behaviour of mod code | none | needs a hosted and a joined session | C |
| Applicable and unsupported operation types (P01 exit test) | none | depends on A to C | after A to C |

For reference, a GDN forum log from 2024-11-12 shows ModDesc version 92 at
FS25 launch, and the local log shows 104 on 1.14.0.1. The value has risen
with game updates, so 104 must not be assumed for 1.25.1.0.

## Probe plan

For the remaining probes, use a disposable save in an unused slot with only
the probe mod installed. Keep the game version, build number and time from
`log.txt` alongside the redacted census JSON.

- **A. Descriptor level.** The December career log supplies the level for
  1.26.0.0. No matching log was available for the November build.
- **B. Load order, hooks and native AI.** Load a probe mod that only logs:
  which of its source files load and in which order, which mission and
  vehicle events reach it, and which AI job types the game registers. The
  probe mod issues no commands, moves no vehicle and changes no money or
  fill level.
- **C. Client/server roles.** Host a local multiplayer session with the
  dedicated server binary or an in-game host, join from a second client,
  and record which side runs each hook from probe B.

After each probe, regenerate the census JSON and commit it with the
redacted log excerpt.
