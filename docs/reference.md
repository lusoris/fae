# Reference

Every rule, limit and message on this page is taken from `mod/modDesc.xml` and
`lua/fae/`. If you have not installed the mod yet, start on
[Install](install.md); for a walkthrough of one job, see [Guide](guide.md).

## Keys and actions

Pressing `Left Ctrl + J` opens the job board as a dialog in the game’s own menu
style (`mod/gui/FaeBoardDialog.xml` and `mod/gui/FaeProfiles.xml`, controlled by
`lua/fae/BoardDialog.lua`). Pressing `Left Ctrl + J` again does not close the
open dialog, and `Esc` (**Back**, menu back) closes it: while the dialog is
open, `g_gui:getIsGuiVisible()` blocks `FAE_BOARD_TOGGLE` and the game’s menu
input context is active, so keyboard and mouse select rows and trigger the
dialog buttons (a simulated Xbox pad did the same in the game on 2026-12-31;
a steering wheel has not been tried) while the mod’s `Left Ctrl` actions
receive no events.

For a gamepad or steering wheel, bind **Job board** (`FAE_BOARD_TOGGLE`) once
in the game’s control settings to open the dialog; inside the open dialog, the
game’s standard menu buttons (including menu back to close it) work on an Xbox
pad without extra bindings. Opening the dialog with a bound pad button and using
a steering wheel have not been tried in the game yet. At start,
`dialogPart()` in `lua/fae/FaeMod.lua` checks
`g_currentModDirectory`, `Class`, `DialogElement` (`new`, `close`,
`onClickBack`) and `g_gui` (`loadProfiles`, `loadGui`, `showDialog`,
`getIsGuiVisible`, `closeDialogByName`). If a required name is missing or
loading either XML file fails, FAE logs the fallback and uses the on-screen
text board. If `g_gui:loadProfiles` returns `false`, the fallback line names
`gui/FaeProfiles.xml`. FAE skips dialog creation and `g_gui:loadGui`. A return
of `true` or `nil` lets setup continue with `gui/FaeBoardDialog.xml`.

In text mode, `Left Ctrl + J` toggles the board open and closed and all eight
`Left Ctrl` actions below remain active. List, button, text and class methods
called inside `BoardDialog` callbacks (`setDataSource`, `reloadData`, `getSelectedIndexInSection`,
`setDisabled`, `setText`, `superClass`; `setDelegate`, `super.onOpen` and
`super.onClose` are checked before calling) are not checked at start. An error
in `onCreate` selects the text board before the first toggle. An error in
`onOpen` closes the menu and opens the text board. Errors in other guarded
callbacks log `FAE: menu board <callback> failed: <problem>` and leave the
menu available.

Checked in FS25 1.26 on 2026-12-29 in a single-player career: opening the
dialog on foot and in a vehicle (`Esc` closes), the empty-board line, adding
and cancelling an add, claiming, starting, finishing, handing back and removing
finished jobs, a new career starting empty, reloading a saved board, two saves
keeping the previous board, loading the previous board when the main file is
missing, and refusing two damaged files while carrying them across a career
save. Opening the board with a pad button, a steering wheel, multiplayer, and a
save the game cannot write have not been checked.

`mod/modDesc.xml` declares all eight actions in the `ONFOOT VEHICLE` category.
`lua/fae/FaeMod.lua` registers them through
`PlayerInputComponent.registerGlobalPlayerActionEvents`. When the menu dialog
is in use (`Mod.state.dialog ~= nil`), `setActionEventTextVisibility` keeps
only `FAE_BOARD_TOGGLE` and `FAE_HELPER` visible in the game’s key help; when
no board view is loaded (`Mod.state == nil` or `Mod.state.view == nil`), only
`FAE_BOARD_TOGGLE` stays visible. Text-board fallback mode already active at
registration with a loaded view leaves all eight actions visible. If the menu
fails to open, FAE restores hidden keys per input component and named context.
Without context names it keeps the last two sets for on-foot and vehicle input.
When available, `setActionEventTextPriority` requests `GS_PRIO_VERY_HIGH` for
the board toggle and helper keys, independently of visibility. A missing method
or priority logs once per name and leaves the keys registered.

| Default key / menu action | Action ID / button | Control settings or button label | Behaviour |
| --- | --- | --- | --- |
| Left Ctrl + J | `FAE_BOARD_TOGGLE` | Job board | With the menu board ready, opens the dialog when no game menu is visible and does not close an open dialog (use `Esc` / menu back). Opening passes any pending yellow notice into the dialog’s message line and dismisses save, load and helper-role notices from the HUD (`fae_notice_waiting` and `fae_notice_no_answer` stay active until a host board arrives). If the dialog does not open, logs the fallback and opens the text board with that notice. In text-board fallback mode, toggles the text board, clears any refusal message and dismisses non-waiting notices; when no board could be loaded, toggles `fae_notice_not_loaded` on and off (`lua/fae/FaeMod.lua`). |
| Menu accept (`buttonOK`) / fallback Left Ctrl + Enter | `actButton` / `FAE_BOARD_ACT` | Claim, Start, Finish, or Next step / Job board: next step of the job | Steps the selected job from `open` to `claimed`, `claimed` to `active`, or `active` to `finished`. In the menu dialog the button caption names the next step (`Claim`, `Start`, `Finish`, else `Next step`) and is disabled when the list is empty; refuses on a `finished` job. |
| Menu cancel (`buttonCancel`) / fallback Left Ctrl + Backspace | `releaseButton` / `FAE_BOARD_RELEASE` | Hand back / Job board: hand the job back | Returns a selected `claimed` or `active` job to `open`. Disabled in the menu dialog when the list is empty; refuses when the selected job is `open` or `finished`. |
| Menu activate (`buttonActivate`) / fallback Left Ctrl + N | `addButton` / `FAE_BOARD_ADD` | Add job / Job board: add a job | Closes the menu dialog first (when open), opens the four `TextInputDialog` prompts in order (`Cargo`, `Quantity (no thousands separator)`, `Source`, `Destination`), and reopens the menu dialog from `draw` once the form ends (accepted, refused or cancelled). Refuses immediately if the board already holds 256 jobs. |
| `MENU_EXTRA_1` (`buttonActivate`) / fallback Left Ctrl + Delete | `clearButton` / `FAE_BOARD_CLEAR` | Remove finished / Job board: remove finished jobs | Removes every `finished` job from the board at once, retires their job IDs, preserves the order of remaining jobs, and clamps the selection to the remaining list. Disabled in the menu dialog when the list is empty. |
| Menu back (`Esc`, `buttonBack`) | `backButton` (`onClickBack`) | Back | Closes the menu dialog without showing a notice and sets `view.open` to `false`. |
| Fallback Left Ctrl + Up | `FAE_BOARD_UP` | Job board: job above | Text-board fallback only: moves the selection one line up, stopping at the first job. Requires the text board to be open. |
| Fallback Left Ctrl + Down | `FAE_BOARD_DOWN` | Job board: job below | Text-board fallback only: moves the selection one line down, stopping at the last job. Requires the text board to be open. |
| Left Ctrl + K | `FAE_HELPER` | Helper: hand over or take back the job | When no game menu blocks toggle (`g_gui:getIsGuiVisible()` when the menu dialog is loaded), offers the player’s guided `claimed` or `active` job in the player’s occupied vehicle to AutoDrive first and the game’s `LOAD_AND_DELIVER` AI helper second, or stops a running helper and returns its claim to `"player"` (`lua/fae/FaeMod.lua`, `lua/fae/AutoShell.lua`). On a joined client, sets `fae_notice_host_only`. |

## Job states and transitions

Each job on the board is in one of four states (`lua/fae/JobLifecycle.lua`):

| State (English / German) | Holder shown | What it means |
| --- | --- | --- |
| `open` / `offen` | `-` | Waiting on the board; no claimant holds it. |
| `claimed` / `übernommen` | `you` / `du`, `helper` / `Helfer`, or claimant ID | Reserved by a claimant before work starts. |
| `active` / `in Arbeit` | `you` / `du`, `helper` / `Helfer`, or claimant ID | Work is under way. |
| `finished` / `erledigt` | `you` / `du`, `helper` / `Helfer`, or claimant ID | Completed; stays on the board with who finished it until cleared. |

Which step leads where on the player board (`lua/fae/BoardView.lua`):

- **Add** (`Left Ctrl + N` and four confirmed prompts): creates a new job in `open` with a fresh numbered ID (`job-1`, `job-2`, and so on).
- **Claim** (`Left Ctrl + Enter` on `open`): moves `open` to `claimed`, binds claimant `"player"` (shown as `you`), and increments the job's claim epoch.
- **Start** (`Left Ctrl + Enter` on `claimed`): moves `claimed` to `active`.
- **Finish** (`Left Ctrl + Enter` on `active`): moves `active` to `finished`.
- **Hand back** (`Left Ctrl + Backspace` on `claimed` or `active`): releases the claim (`releaseReason = "handBack"`) and returns the job to `open`. Nothing resumes on its own.
- **Clear** (`Left Ctrl + Delete`): removes all `finished` jobs from the board and retires their IDs so an old ID is never reused on that board.

A job's ID, cargo, quantity, source and destination never change after the job
is created.

The menu remembers the step shown on the button for the selected row.
If the job now has a different next step, the click refreshes the rows and
labels without flushing cargo or sending a request. This check also applies
to a joined client's copy of the board. The text board draws live rows each
frame. The menu check has not been tried in the game yet.

The underlying `JobLifecycle` (`lua/fae/JobLifecycle.lua`) and `JobBoard`
(`lua/fae/JobBoard.lua`) modules also implement `cancel`, `handOff` between
claimants, `releaseClaimant`, and cargo custody tracking. `JobLifecycle.start`
requires custody to be unrecorded or recorded under the current claim.

Pressing **Start** on a claimed job confirms that any cargo recorded under
an earlier claim is unchanged. After checking the claimant, state and claim
epoch, `SharedBoard` (`lua/fae/SharedBoard.lua`) calls `recordCustody` with
the same `loaded`, `delivered` and `carrier` under the current claim before
calling `start`. A refusal from `recordCustody` leaves the job unchanged.
The board skips this write when custody is already current or was never
recorded (`custodyEpoch = 0`).

`BoardView` (`lua/fae/BoardView.lua`) uses
local claimant `"player"` (`you` / `du`), translates any `"helper:*"` claimant
to `helper` / `Helfer`, displays any other claimant by name, and binds no key
to `cancel`. A joined client's view does not know which `"player:<serial>"`
claimant is its own, so it labels no claim `you` / `du`: the host's claim shows
as `player` and the client's own claim as its raw `player:<serial>` value,
because no text key for another player's claim exists. `Handover`
(`lua/fae/Handover.lua`) uses `handOff` between
`"player"` and `"helper:autodrive"` or `"helper:native"` and calls
`releaseClaimant` on load,
`SharedBoard` (`lua/fae/SharedBoard.lua`) calls `releaseClaimant` for departed
or reloaded `"player:*"` clients, and `Haul` (`lua/fae/Haul.lua`) calls
`recordCustody`, `start` and `finish` from measured cargo transfers.

Cancelling an add prompt clears the refusal message (`lua/fae/FaeMod.lua`).
If a prompt fails to open, FAE drops the form. When the form came from the
menu board, `draw` reopens it once no other GUI is visible.
The board checks the job count before opening the form and checks for a free job
number after the fourth answer (`lua/fae/BoardView.lua`,
`lua/fae/SharedBoard.lua`). Running out of numbers closes the form.

## Guidance

In run 5 (FS25 1.26.0.0, 2026-12-30, normal map, single player), the turn
lines followed the drive. Guidance and the marker label used the game's
station names. Load and unload receipts for 8000 l matched within the default
tolerance. Exact game quantisation remains unmeasured. Multiplayer has not
been tried yet.

Guidance informs a driver where the next station lies and never steers,
accelerates or brakes any vehicle (`lua/fae/Guidance.lua`,
`lua/fae/JobDrive.lua`). It runs only on hosts and in single player; joined
clients never run guidance or place map markers (`lua/fae/FaeMod.lua`).

`DriveShell` (`lua/fae/DriveShell.lua`) selects the first `claimed` or `active`
job in board order held by the active claimant (`"helper:autodrive"` or
`"helper:native"` while a helper trip runs, otherwise `"player"`,
`lua/fae/AutoShell.lua`). Position and
heading come from the helper’s vehicle while a helper trip is active or still
stopping, else the player’s occupied vehicle (`getWorldTranslation` and
`localDirectionToWorld`), or `g_localPlayer:getPosition()` without heading on
foot (`lua/fae/FaeMod.lua`). `DriveShell` converts coordinates through
`Units.frame` (`lua/fae/Units.lua`) with `east = "x"`, `north = "-z"` and
`metresPerUnit = 1`. While a station target is active, `lua/fae/FaeMod.lua`
places one `PlaceableHotspot` with the station’s name on `source` (`to_source`,
`loading`) or `destination` (`to_destination`, `unloading`, `done`) and removes
it when idle, during a shell retry, or on hotspot failure. FAE reuses the marker
for the same placeable. When the owner changes, FAE removes and deletes the old
hotspot before creating another. The station keeps its placeable.

FAE looks up the station by placeable ID with `GameCargo.find`. If the ID or
owner is missing, FAE silently skips that target and tries again on the next
target. Otherwise it calls `setPlaceable` with the station’s owner, then
`setPlaceableType(PlaceableHotspot.TYPE.EXCLAMATION_MARK)`, then checks `icon` before
`addMapHotspot`. The full map page needs the full-size icon. Setting the type
alone can leave only the minimap icon and cause a draw error every frame.
FAE requests an exclamation mark to distinguish the job from the unloading icon.
Whether the job marker appears in the game still needs checking.
If either setter, the numeric exclamation mark type or the full-size icon is missing,
FAE logs the missing name once, deletes the new hotspot and disables markers
for the rest of the map session. Text guidance stays visible in either case.

Guidance, notice and fallback-board rows are drawn from x `0.2` (`TEXT_X`),
right of the game’s key help list, with the top row (the notice) at y `0.95`
(`TEXT_Y + TEXT_STEP`, `TEXT_Y = 0.928`, `TEXT_STEP = 0.022`). Each row is
drawn first in black at alpha `0.75`, `0.001` right and down, then in its own
colour; bold and colour go back to plain white after the rows, also when a
drawing call raises (`lua/fae/FaeMod.lua`).

On the first guided trip on a map, `lua/fae/DriveShell.lua` imports road
splines from `g_currentMission.aiSystem:getRoadSplines()` through
`RoadImport.fingerprint`, `RoadImport.read` and `RoadImport.build`
(`lua/fae/RoadImport.lua`) with two-way edges (`direction = "both"`), default
clearance `width = 6` m and `height = 10` m, and sample step `5` game units
(`RoadImport.DEFAULT_STEP`, `lua/fae/FaeMod.lua`). When both ends of a road
piece merge into one node, FAE splits the piece at the horizontally farthest
interior sample outside that node's join or rise limit. If all samples lie
within both limits, the piece adds no edge. This split has not been tried
in the game yet.

If that initial import fails, `DriveShell` logs
`FAE: using direct guidance: <reason>` once per
distinct reason and starts on an empty `RoadGraph` (`lua/fae/RoadGraph.lua`)
with direct compass bearings. While a guided trip is held, `DriveShell`
compares `RoadImport.fingerprint` every `10` s of tick time and before planning
when a trip is picked up again after an idle period (making no spline calls
while idle). The fingerprint includes the spline ID, length, closed flag,
both clearance attributes and positions at the start, midpoint and end.
A missing clearance has a fixed marker. Numeric text and its equivalent
number compare equal. Invalid clearances exclude the spline. A raised
attribute read fails the check. Edits between the three sampled positions
can escape detection. Equal fingerprints leave the graph untouched.
When the fingerprint differs from both the loaded and last failed versions,
FAE runs `RoadImport.read`, `RoadImport.build` and `Guidance.index` in one
protected call. On success it logs
`FAE: roads <R>, nodes <N>, edges <E>, components <C>, skipped <S>, gaps <G>`,
where `<S>` counts splines `RoadImport.read` skipped plus closed roads
`RoadImport.build` left out because they lie wholly within one join radius
(each listed in the build stats `skipped` with its id and reason).
If a refresh fails while a road network is already loaded, `DriveShell` keeps
that network, logs `FAE: road import failed, keeping current roads: <reason>`
once per distinct reason. A failed import remembers its fingerprint and is
tried again only when the fingerprint changes; a failure before any
fingerprint is read (for example an unreadable spline list) retries at the next
`10` s interval.

When a rebuild succeeds, `RoadImport.closeChanged` (`lua/fae/RoadImport.lua`)
indexes the new directed edges by first and last map point and closes on the
old `RoadGraph` through `RoadGraph.closeEdge` every open edge lacking a new
directed edge with the exact same point list, `width`, `height` and open state,
never altering the new graph. `JobDrive.rebase` (`lua/fae/JobDrive.lua`) checks
what remains of the active route on its graph with `RoadGraph.checkRoute`: if
the remaining edges still hold, guidance finishes that route without a line or
distance jump and switches to the newest network on the next leg or off-route
replan (keeping the previous network in memory only while a drive still uses
it); otherwise (or when no route was active) it plans at once on the new
network from the last observed position, falling back to `direct` or `no_route`
when needed while keeping job, places, phase and cargo readings unchanged. No
confirmed game report exists for dynamic obstacles on a road: guidance stays
unchanged until leaving the route replans after `3` s on the newest network
(`lua/fae/Guidance.lua`, `lua/fae/JobDrive.lua`), and a blocked helper gives
the job back to `open` (`lua/fae/AutoShell.lua`, `lua/fae/Handover.lua`). Live
road-change tracking has not been tried in the game yet. If any engine global
required by `guidanceAvailable` in `lua/fae/FaeMod.lua` is missing, FAE logs
the missing name once, clears guidance and the marker, and keeps the board and
running helper polls active.

### How guidance picks a road

On each plan or replan, `JobDrive` looks for roads near the driver and the
current station. For each connected part of the map (a component), it keeps
the nearest open edge at each end. The station limit is 250 m inclusive.
Live guidance first requires a start within 25 m. Initial plans and
replans prefer a road aligned with the driver's heading. A leg change
looks up roads within 250 m and applies the 25 m limit without a heading
preference. If no goal qualifies, the same search allows a start up to
250 m away. Leaving a station after a road refresh uses the same search
as a leg change, even if the target stays the same. A change in vehicle
size during the drive keeps the heading preference for the new plan.
`JobDrive.goal` always allows 250 m at both ends.

Only components near both ends qualify. `JobDrive` tries at most eight,
ordered by the sum of the two straight distances to the nearest edges,
then by component number. It calls `Guidance.start` for both endpoints of
each station edge (at most 16 calls per search). A shared component can still have
a closed road, a wrong-way stretch or too little clearance. Guidance
checks the directed route and skips any endpoint it cannot reach.

The shortest total wins. It includes the straight approach to the driver's
road, the road distance still to drive and the straight line from the chosen
endpoint to the station. Equal totals favour the station edge's `from` end,
then the lower component number. A short yard road can win a local trip
without blocking a longer trip on a nearby main road. Guidance never adds
a turn across a gap. It keeps the chosen route between plans.

When only the wider search succeeds, `Direct` points to the driver's
projection on the chosen road. The marker stays on the station. Each frame
updates the bearing and adds the distance to that entry point to the
remaining road distance and the last stretch. There are no turns or
lookahead points yet. If the station is no farther away than the two
off-road stretches combined, `Direct` points straight to the station instead.

Guidance retries every 5 seconds and starts giving road directions as soon
as a retry finds a plan within 25 m. Each retry makes at most 32 calls to
`Guidance.start` across both searches. Frames between retries make none
unless a new leg or a road edit triggers a new plan.

If either end lacks an open road in range, `JobDrive.goal` returns
`fae_drive_no_road` and live guidance points to the station. With roads at both ends
but no usable connection among the eight candidates, `JobDrive.goal` returns
`fae_drive_no_route`. If both searches fail, live guidance keeps the first
search's result. It shows `Direct` to the station and adds `No route` on
line 3 when both ends had roads in range but no route worked. On a leg
change the driver lookup covers 250 m even in the first search.

An invalid world or index on start or rebase, or an invalid vehicle on
start, also returns `fae_drive_no_road`. An invalid drive on rebase or
stop returns `fae_drive_no_route`.

### Station names and matching

`GameCargo.stations` (`lua/fae/GameCargo.lua`) reads loading stations from
`storageSystem:getLoadingStations()` for `source` and unloading stations from
`storageSystem:getUnloadingStations()` for `destination` (up to `5,000` entries
per table, `MAX_ENTRIES`). Each station snapshot takes `station:getName()`, any
non-empty unique ID from `station.owningPlaceable:getUniqueId()`, AI target
coordinates `(x, z)` from `station:getAITargetPositionAndDirection` using the
lowest-index fill type, and cargo names from `station.supportedFillTypes` (plus
`station.acceptedFillTypes` when `station.isSellingPoint` is `true`), resolved
through `fillTypeManager:getFillTypeByIndex(index).name` and excluding
`FillType.UNKNOWN`.

`DriveShell` (`lua/fae/DriveShell.lua`) resolves the typed `job.cargo` to an
engine fill type name with `GameCargo.resolve` at each station scan. Spaces at
both ends are ignored. The exact engine name wins, then the engine name and
then the shown title (`fill.title`), both with ASCII case folded, over
`fillTypeManager:getFillTypes()` (up to `5,000` entries). A folded name or
title that two fill types share matches nothing. Without `getFillTypes`, only
the exact engine name resolves (`getFillTypeIndexByName`). Text that does not
resolve stays as typed, so it matches only a station listing that exact engine
name. Station matching, the cargo and stock readings, `DriveShell.plan` (and
with it the helper plan) and new receipts use the resolved name. The board
keeps and shows the typed text; saved jobs and network data do not change. When
the job’s older receipts carry the typed text, new receipts keep the typed text,
because the ledger holds one cargo name per job (`lua/fae/Receipts.lua`).

`JobDrive.place` (`lua/fae/JobDrive.lua`, `MAX_STATIONS = 5000`) matches
`job.source` and `job.destination` with the resolved cargo name in two steps:

1. **Exact placeable ID:** compares `item.id == wanted` with no trimming or
   case folding. An exact ID match takes priority over station names even if
   that station does not support the cargo. Two exact ID matches fail with
   `fae_drive_place_twice`.
2. **Folded station name:** trims leading and trailing whitespace and folds
   ASCII uppercase `A-Z` to `a-z` (leaving non-ASCII bytes unchanged,
   `GameCargo.folded`). Among stations whose folded name matches, it filters to
   stations where `item.cargo[cargo] == true` (the resolved engine name,
   compared exact; up to `10,000` cargo entries per station in `copyStation`).
   More than one cargo-compatible match fails with `fae_drive_place_twice`;
   one or more name matches with none supporting the cargo fail with
   `fae_drive_wrong_cargo`; zero matches fail with `fae_drive_no_place`; a
   matched station without finite target coordinates fails with
   `fae_drive_no_position`.

### Guidance distances, limits and timers

- **Station arrival and departure:** `NEAR = 40.0` m enters `loading` at
  `source` or `unloading` at `destination`; `LEAVE = 60.0` m leaves `loading`
  or `unloading` and also latches a partially loaded vehicle (`carried > 0.5` l)
  to `destination` once past `60.0` m from `source` (`lua/fae/JobDrive.lua`).
- **Phase quantity threshold:** `TOLERANCE = 0.5` l (`lua/fae/JobDrive.lua`).
  Phase is `done` when `quantity - delivered <= 0.5` l. Guidance targets
  `destination` when `carried > 0.5` l and either it is the trip’s first
  observation, `destination` is already targeted (latched until
  `carried <= 0.5` l), `quantity - delivered - carried <= 0.5` l, free vehicle
  capacity `<= 0.5` l, or distance from `source > 60.0` m; otherwise it targets
  `source`.
- **Road graph and index bounds:** up to `16,384` splines
  (`RoadImport.MAX_ROADS`), at most `7` engine calls per spline in
  `RoadImport.fingerprint` (`getSplineLength`, `getIsSplineClosed`,
  `getUserAttribute` for `maxWidth` and `maxHeight`, and
  `getSplinePosition` at `t = 0`, `0.5`, `1`), `4,096` samples per spline
  (`RoadImport.MAX_SAMPLES`, up to `MAX_SAMPLES + 2` shape points with node
  endpoints in `RoadImport.closeChanged`), `2.0` m horizontal merge radius
  (`RoadImport.DEFAULT_JOIN`) and `2.0` m height merge limit
  (`RoadImport.DEFAULT_RISE`) in `lua/fae/RoadImport.lua`; up to `65,536` nodes
  (`RoadGraph.MAX_NODES`) and `262,144` edges (`RoadGraph.MAX_EDGES`) in
  `lua/fae/RoadGraph.lua`; `50` m grid cells (`CELL = 50` in
  `lua/fae/DriveShell.lua`), up to `4,098` polyline points per edge
  (`Guidance.MAX_SHAPE_POINTS`) and `262,144` grid entries
  (`Guidance.MAX_INDEX_CELLS`) in `lua/fae/Guidance.lua`.
- **Vehicle clearance.** Every 0.5 seconds, `DriveShell` samples the guided
  vehicle and its attached tools. `GameCargo.vehicleSize` reads `size.width`
  and `size.height` from the vehicle and its `getChildVehicles()` list,
  up to 200 vehicles in all. It skips members without a `size` table.
  It also uses the first and fifth results of `getAIAgentSize()` when
  available. The chain alone suffices if the method is missing or returns
  no size. FAE takes the largest width and largest height independently
  and applies the same `metresPerUnit` scale as for positions. A tool mounted
  off-centre or folded out can reach beyond the largest single width.
  This combined size has not been tried in the game yet.

  A non-numeric, non-finite or non-positive dimension invalidates the
  whole reading. If a read fails or gives no size, FAE keeps the last
  valid size for the same vehicle on this trip without replanning.
  A gap on foot also preserves that size. Without a valid reading for
  the current vehicle on this trip, FAE uses 3 m wide and 4 m high.
  FAE logs one size warning until the vehicle changes. A missing size
  after a good reading is silent unless the read failed.
  An edge at the exact limit is usable. If either dimension changes by at
  least 0.05 m from the size used to plan, `JobDrive.resize` discards the old
  route. Guidance replans with the new size and keeps the job, phase and
  cargo amounts. If no road route fits, the distance and direct pointer
  still lead to the station.
- **Leg distances.** For both players and helpers, `JobDrive` keeps the
  first guidance distance for each trip to pick up or deliver cargo.
  The log gives this distance in whole metres before display rounding.
  An approach to a road entry point includes the planned distance from
  there to the station. If the leg starts with only a direct bearing to
  the station, the log says `no road route`.
  A handover between player and helper or loading the savegame starts
  a new measurement at that point. The arrival line then covers the rest
  of the leg. FAE sums horizontal steps between observations, including
  steps on foot, through arrival within 40 m of the station. A step over
  50 m is skipped and adds `, incomplete` to the line. The line counts
  successful replacements of an earlier road plan on that leg, for example
  `, replanned 2 times`. If road guidance first starts on a retry, the log
  keeps the original distance or `no road route` and the count stays at zero.
  Replacing a plan after a road refresh or a change in vehicle size counts
  once. Failed searches do not count.
  These measurements appear only in the log and stay out of the board file.
- **Road snap, corridor and arrival:** `REACH = 250.0` m
  (`lua/fae/JobDrive.lua`) from a station to an open road edge (and for driver
  lookup in `JobDrive.goal` and `planLeg` retargets);
  `Guidance.DEFAULT_WITHIN = 25` m (`lua/fae/Guidance.lua`) from the driver to
  an open road on initial snap, `Guidance.retarget`, and off-route road
  detection; `Guidance.DEFAULT_LEAVE = 30` m route corridor before counting as
  off route; `Guidance.DEFAULT_ARRIVE = 15` m around the goal road node to
  report `arrived`; `Guidance.DEFAULT_VIEW = 150` m lookahead polyline
  (`ahead`).
- **Turn geometry and formatting:** at nodes with more than one outgoing edge,
  `lua/fae/Guidance.lua` compares `10` m chords (`Guidance.TURN_SAMPLE_METRES`):
  angles below `30`° (`Guidance.STRAIGHT_MAX_DEGREES`) are straight and not
  announced, `30`° to `150`° announce `left` or `right`, and angles above
  `150`° (`Guidance.UTURN_MIN_DEGREES`) announce `u_turn` (rendered on line 2
  as `Turn around in <distance>` in `lua/fae/JobDrive.lua`). Distances below `1,000` m round
  to the nearest `10` m (`<N> m`); `1,000` m and above print as `<N.N> km`.
- **Heading warning.** While the status is `driving`, `Guidance.track` supplies
  the cosine of the angle between the heading and the matched road segment.
  With more than 30 m left on the road route, an angle over 120° replaces
  the usual second line with `Turn around` until the angle drops below 90°.
  The warning clears on a new plan, outside road guidance, at 30 m or less,
  or when the heading is missing, zero or non-finite. The station approach
  does not count towards the 30 m.

  If a bend is less than 30 m ahead, the next route edge can win the
  match. Its heading can leave the driver without a `Turn around` warning.

  On a two-way road, the first plan starts in the direction the driver
  faces, even if the route then turns back. Once a route exists, turning
  against it on the same stretch keeps the route and the `driving` status.
  The two edges must have reversed endpoints and matching projections
  and distances from the driver. Guidance uses the planned edge for the
  angle and resets the off-route timer. At a planned U-turn, the heading
  selects the direction of travel. Driving past the first retained edge
  onto a road outside the route or taking a separate opposite lane can
  still trigger a replan after three seconds off route. The warning has
  not been tried in the game yet.
- **Cargo on line 1.** At pickup, `%s l left to load` shows
  `max(0, quantity - delivered - carried)`. During delivery and unloading,
  `%s l aboard` shows the job cargo attributed to the vehicles present,
  capped by the recorded balance. Both amounts round to whole litres
  (`lua/fae/Haul.lua`, `lua/fae/JobDrive.lua`).
- **Timers:** `10` s road-spline fingerprint check (`shell.roads = shell.now + 10`,
  plus a check before planning after an idle period), `10` s station list
  refresh (`trip.refresh = trip.now + 10`), `5` s shell retry after a station,
  position or start refusal (`trip.retry = trip.now + 5`), and `0.5` s cargo
  sampling step (`trip.sample = trip.now + 0.5`) in `lua/fae/DriveShell.lua`;
  `RETRY = 5.0` s route-plan retry in `lua/fae/JobDrive.lua`;
  `Guidance.DEFAULT_PATIENCE = 3` s off-route wait on another open road before
  replanning (`lua/fae/Guidance.lua`, `lua/fae/JobDrive.lua`, while a closed or
  altered route edge replans immediately).

### Guidance texts

All `fae_drive_*` texts live in `mod/modDesc.xml` and are produced by
`lua/fae/DriveShell.lua` and `lua/fae/JobDrive.lua` (drawn while the board is
closed by `lua/fae/FaeMod.lua`). `fae_drive_no_place`, `fae_drive_place_twice`
and `fae_drive_wrong_cargo` are shown as `<typed name>: <text>`, where
`<typed name>` is the job’s `source` or `destination` as the board shows it,
whole (the source when both stations fail, `lua/fae/DriveShell.lua`). "The
cargo" below is the resolved engine name:

| Key | English text | Cause |
| --- | --- | --- |
| `fae_drive_no_place` | `Station not found` | `source` or `destination` matched no loading or unloading station by exact placeable ID or folded name, or the station list failed validation. |
| `fae_drive_place_twice` | `Several stations match` | Two stations shared the exact placeable ID, or no exact ID matched and two or more folded-name matches supported the cargo. |
| `fae_drive_wrong_cargo` | `Wrong cargo for this station` | An exact-ID station does not support the cargo, one or more folded-name stations matched without supporting the cargo, or a station’s cargo table was invalid. |
| `fae_drive_no_position` | `Position unknown` | Vehicle or player coordinates could not be read or converted, or the matched station had no finite AI target position. |
| `fae_drive_no_road` | `No road nearby` | No open edge in range at one or both ends. Live guidance uses `Direct`. |
| `fae_drive_no_route` | `No route` | No shared component or no usable route in the first eight candidates. |
| `fae_drive_to_source` | `Pick up at %s · %s · %s l left to load` | Line 1 while guiding to `source` outside `40.0` m (`NEAR`), or outside `60.0` m (`LEAVE`) after loading began. |
| `fae_drive_loading` | `Load at %s · %s · %s l left to load` | Line 1 at `source` (entered within `40.0` m, held up to `60.0` m). |
| `fae_drive_to_destination` | `Deliver to %s · %s · %s l aboard` | You are taking cargo to the destination. |
| `fae_drive_unloading` | `Unload at %s · %s · %s l aboard` | You have reached the destination with cargo. |
| `fae_drive_done` | `Delivery complete` | Line 1 when `quantity - delivered <= 0.5` l while the job is still `claimed` or `active`. |
| `fae_drive_turn_left` | `Turn left in %s` | Line 2 while `driving` on a road route when the next multi-branch junction turns counter-clockwise by `30`° to `150`°. |
| `fae_drive_turn_right` | `Turn right in %s` | Line 2 while `driving` on a road route when the next multi-branch junction turns clockwise by `30`° to `150`°. |
| `fae_drive_u_turn` | `Turn around in %s` | Line 2 for a U-turn. |
| `fae_drive_turn_around` | `Turn around` | The heading warning overrides the next turn or straight instruction. |
| `fae_drive_straight` | `Straight ahead` | Line 2 while `driving` on a road route when no turn of `30`° or more remains before the goal node. |
| `fae_drive_direct` | `Direct · %d°` | Line 2 compass bearing (`0`° north, `90`° east) at a station (`loading`, `unloading`), within `15` m of the road goal node (`arrived`), off road (`no_road`, `direct`), during the `3` s `off_route` window, or when `no_route` applies. |

## Measured delivery

Every `0.5` s while a guided job has a tracked vehicle
(`lua/fae/DriveShell.lua`), `GameCargo.carried` (`lua/fae/GameCargo.lua`) reads
the root vehicle and every distinct vehicle in `getChildVehicles()`, summing
fill levels (`byCargo`) and free capacities (`free`). It records the
resolved cargo's litres by vehicle ID in `holds` and checks whether any
vehicle in the chain has
`getDischargeState() == Dischargeable.DISCHARGE_STATE_GROUND`. When horizontal
distance to the matched `source` or `destination` is at most `60` m
(`reachable` in `lua/fae/DriveShell.lua`), `GameCargo.stock` sums
`getFillLevel` once per storage across `sourceStorages` and `targetStorages`
for non-selling-point stations that carry a unique placeable ID.

### What counts

`Haul.observe` (`lua/fae/Haul.lua`) and `Receipts.record`
(`lua/fae/Receipts.lua`) record three transfer kinds in litres (`unit = "l"`),
numbered `<jobId>/1`, `<jobId>/2`, and so on:

- **`load`:** carrier litres increase by more than `1.0` l (`tolerance`) within
  `60` m of `source`. Adds to ledger `loaded` and `onCarrier`. If the job is
  still `claimed`, `lua/fae/Haul.lua` calls `JobBoard.start` to move it to
  `active`.
- **`unload`:** carrier litres decrease by more than `1.0` l (`tolerance`)
  within `60` m of `destination` (checked before `source` if both lie within
  `60` m). Adds to ledger `delivered` and reduces `onCarrier`. A job that is
  still `claimed` is started first, as for a `load`.
- **`giveBack`:** carrier litres decrease by more than `1.0` l (`tolerance`)
  within `60` m of `source` (while outside `60` m of `destination`). Reduces
  ledger `loaded` and `onCarrier` without adding to `delivered`.

When no transfer is open and more than `1.5` seconds have passed since the
last reading, `Haul.observe` checks the baseline before starting a transfer.
It must name the same source for a load or return, or the same destination
for an unload. Otherwise FAE uses the new reading as its baseline, keeps
the current notice and logs the signed change only if it exceeds the
tolerance in magnitude. At or below the time limit, a transfer can start
without a station in the baseline. A transfer can continue across a gap.
If the reading closes it on departure or reversal, the gap check applies
before a new transfer starts. This rule has not been tried in the game.

An open transfer closes when carrier litres stay unchanged
for `2.0` s (`settle`), when the vehicle leaves `60` m of that station (or the
station name changes), when the cargo change reverses direction, when the root
`carrier` or coupled `chain` ID list changes (closing against the old chain
before rebasing), or when `DriveShell.flush` runs before a career save, a
helper handover/exit, a **Hand back** or the current step on the board (menu dialog
button or key, on the host or offline only), or the clearing of guidance when
its game names become unavailable (`lua/fae/Haul.lua`, `lua/fae/DriveShell.lua`,
`lua/fae/FaeMod.lua`). `DriveShell.flush` first takes one fresh position and
cargo sample, so a flowing load closes at the litres aboard at that moment; a
failed or missing read closes the transfer at the last half-second reading.

On a direct handover in either direction, the old holder keeps the transfer
through the fresh closing reading. The next holder's first reading measures
from those same litres. Both readings must cover the same carrier and
coupled vehicles and reach the same station at the same end of the job.
At most `1.5` seconds may pass, including any failed reads. The usual
tolerance and ground discharge rules still apply. If any condition fails,
the closing reading is missing, the job reopens or changes, or guidance
is cleared, FAE starts again from the first new reading. The closing
reading does not survive a reload. A take-back from the helper during
unloading was tried in the game on 2026-12-31; the other direction was not
(`lua/fae/DriveShell.lua`, `lua/fae/Haul.lua`).

When before-and-after station stock readings exist at the same station and
agree with the carrier change within `1.0` l (`tolerance`), the receipt is
`verified` with `quantity = min(carrierChange, stationChange)`; without station
stock readings (such as at a selling point or a station without a placeable ID
or readable storages), the receipt is `observed` with `quantity = carrierChange`
(`lua/fae/Receipts.lua`). Each counted receipt updates job custody through
`JobBoard.recordCustody` (`lua/fae/Haul.lua`), clamping job `delivered` and
`loaded` to `job.quantity` while keeping full readings in the ledger. If
rounding puts their sum above the limit, FAE reduces `loaded` by up to two
relative floating-point increments before the strict custody check. This
correction has not been tried in the game yet. When
`delivered >= job.quantity - 0.5` on an `active` job, `lua/fae/Haul.lua` calls
`JobBoard.finish` and `lua/fae/DriveShell.lua` clears guidance and the marker.
A counted `load` or `unload` on a job that is still `claimed` (for example
after a hand back and a new claim with cargo still aboard) records custody
under the present claim and starts the job first, so an `unload` that
completes it also finishes it; a counted `giveBack` records custody and leaves
the job `claimed` (`lua/fae/Haul.lua`).

For each job, `Receipts` keeps a separate balance called `aboard` for
checking unloads and returns. Each counted load adds the full carrier gain.
Each counted unload or return subtracts the full carrier loss, down to zero.
For example, three unloads of 100 l each empty a 300 l balance even if
the station credits only 99 l each time. The ledger credits 297 l delivered.
Disputes leave the balance unchanged. Two loads that each add 100 l to the
carrier and remove 99 l from the station credit 198 l but allow a 200 l
unload. The reported `onCarrier` remains `max(0, loaded - delivered)`.
Replaying the readings rebuilds `aboard` without a new save field. This
handling of accumulated differences has not been tried in the game.

Within a session, `Haul` credits each vehicle ID with its gain on a counted
load. An unload or return debits the vehicles that lost cargo. If any loss
exceeds that vehicle's share by more than the tolerance (normally 1 l),
FAE refuses the transfer without a receipt.
Changing tractors, uncoupling, claiming again and handing control to a
helper leave the shares in place. Finished and removed jobs lose them.

The save contains no vehicle shares. For a job with an open balance,
FAE waits for the first nonempty reading after reload and allocates the
balance once in vehicle ID order. Each vehicle gets at most what it holds.
This can credit a replacement trailer or leave some balance unassigned.
Vehicle tracking has not been tried in the game yet.

After a new claim, **Start** can confirm the previous cargo amounts and
carrier even when neither station resolves. This confirmation writes no
receipt and counts no litres. A later counted unload uses the existing
ledger balance and can finish the job as usual.

### Partial unload and repeat trips

Stopping an unload for `2.0` s (`settle`) or leaving `60` m records the partial
`unload` receipt and advances `delivered` (`lua/fae/Haul.lua`). `Haul.carried`
sums the smaller of the attributed and measured litres for each present
vehicle and caps the result at `totals.onCarrier`. While that
counted cargo aboard remains above `0.5` l (`TOLERANCE` in
`lua/fae/JobDrive.lua`) and `quantity - delivered > 0.5` l, `JobDrive` keeps
targeting `destination`; once `carried <= 0.5` l with cargo still needed,
guidance returns to `source` for the next load.

### What does not count and haul texts

Small movements at a station can accumulate against the baseline until the
change exceeds `1.0` l. Changes outside `60` m of the relevant station,
changes on an already `finished` job, and cargo
already aboard when claiming an open job or coupling a different vehicle chain are
rebased without writing a receipt or showing a haul notice (`lua/fae/Haul.lua`).
If `Dischargeable.DISCHARGE_STATE_GROUND` is missing in the game version,
`lua/fae/FaeMod.lua` logs that ground discharge detection is off once and
cannot distinguish ground tipping from a regular drop (`lua/fae/GameCargo.lua`).

A ground discharge, dispute or refused receipt sets one `fae_haul_*` notice
(`mod/modDesc.xml`), drawn below the guidance lines while the board is closed
until the next counted receipt on that trip or a trip reset
(`lua/fae/Haul.lua`, `lua/fae/DriveShell.lua`):

| Key | English text | Cause |
| --- | --- | --- |
| `fae_haul_ground` | `Tipped on the ground: not counted` | During an `unload` or `giveBack`, a vehicle in the chain reported `Dischargeable.DISCHARGE_STATE_GROUND` (`lua/fae/GameCargo.lua`). Writes no receipt and changes no custody (`lua/fae/Haul.lua`). |
| `fae_haul_disputed` | `Amounts disagree: not counted` | Both carrier and station stock were read, and their changes differed by more than `1.0` l (`tolerance`). Recorded in the ledger as `state = "mismatch"` (`quantity = 0`) without updating job custody (`lua/fae/Receipts.lua`, `lua/fae/Haul.lua`). |
| `fae_haul_refused` | `Transfer not counted` | A vehicle lost more than its share plus the tolerance or the ledger refused the transfer. |

FAE refuses an `unload` or `giveBack` whose quantity exceeds `aboard` by
more than the tolerance (normally 1 l). This can happen when unloading
cargo picked up before the job. FAE also refuses new receipts once the
save holds 10,000 entries (`lua/fae/Receipts.lua`, `lua/fae/Haul.lua`).

### Measured delivery tolerances and limits

- **Transfer and verification tolerance:** `tolerance = 1.0` l (`Haul.new` in
  `lua/fae/Haul.lua`, checked in `lua/fae/Receipts.lua`).
- **Gap between readings:** `options.gap` defaults to `1.5` s in `Haul.new`
  (`lua/fae/Haul.lua`).
- **Transfer settle delay:** `settle = 2.0` s without carrier change
  (`Haul.new` in `lua/fae/Haul.lua`).
- **Job completion threshold:** `0.5` l (`delivered >= job.quantity - 0.5` in
  `lua/fae/Haul.lua`; `TOLERANCE = 0.5` in `lua/fae/JobDrive.lua`).
- **Sampling interval and station reach:** every `0.5` s, within `60` m of the
  matched station (`lua/fae/DriveShell.lua`).
- **Ledger cap:** `MAX_RECEIPTS = 10000` receipts per save
  (`lua/fae/Receipts.lua`, `lua/fae/BoardSave.lua`).
- **Vehicle and station table caps:** `MAX_VEHICLES = 200` child vehicles per
  chain, `MAX_UNITS = 100` fill units per vehicle, and `MAX_ENTRIES = 5000`
  stations, storages or fill types per engine table (`lua/fae/GameCargo.lua`).

## Hired helper

`FAE_HELPER` (`Left Ctrl + K`) offers the guided job to AutoDrive first and the
game’s native helper second. Press it again to take the job back.
FAE tries the next driver only after a refused check, while the handover is
idle and the player still holds the unfinished job at the same epoch.
A failed start triggers cleanup and rollback.
The last refusal or the start failure appears on screen. On a native check
refusal, FAE appends up to 80 characters of the game's validation text to the
translated message, stripping controls and line breaks. The board displays
both `"helper:autodrive"` and `"helper:native"` as `helper` / `Helfer`
(`lua/fae/FaeMod.lua`, `lua/fae/AutoShell.lua`, `lua/fae/BoardView.lua`).
Courseplay is not supported yet: `setupAuto` in `lua/fae/FaeMod.lua` builds
`drivers` from `AutoDriveDriver` (`"autodrive"`, when loaded) and
`HelperDriver` (`"native"`), so FAE hands a job to AutoDrive or to the game’s
own helper ([Issue 261](https://github.com/lusoris/fae/issues/261)).

### AutoDrive

`lua/fae/AutoDriveDriver.lua` uses the vehicle interface of
[AutoDrive](https://github.com/Stephan-S/FS25_AutoDrive) by Stephan and
contributors (MIT licence, version 3.0.1.4, commit `8fc6741a4e5c`).
Vehicles without AutoDrive go straight to the native helper without an AutoDrive
refusal log. Other AutoDrive check refusals log once per offer. If the adapter script
is missing, FAE logs that at setup and registers only the native driver.

The adapter requires the server, an idle vehicle, the AutoDrive methods,
a valid fill type and a positive whole trip count. For each station it picks
the nearest marker within 40 m of the station’s AI target in the horizontal
plane. The lower marker ID wins a tie. The two nearest markers must be
different. AutoDrive vehicles can use direct guidance without AI road splines.

After the board grants the claim, FAE disables handoff to another helper,
selects pickup and delivery, clears both automatic targets, sets the fill type
and selection, and requests exactly `trips` loops starting at zero completed.
The selection setter adds missing types. FAE copies the live list before
removing other types and checks the active type and the single remaining
selection before calling `StartDriving`. If this fails, FAE tries to restore
the old settings without starting the vehicle.
It verifies activation, mode, both markers and fill type immediately. If the
active order differs at start, FAE stops it. A later change, including marker
rotation, blocks the trip and triggers a stop. A player stop ends the trip
once FAE sees AutoDrive inactive. FAE leaves any subsequent run alone.

FAE clears helper handoff again before stopping AutoDrive. It retries a stop
until it can confirm inactivity. On the first inactive reading it
tries to restore the previous mode, fill type, crop selection, loop count
and helper handoff setting where the values still match its own writes.
It does not restore markers, automatic targets or completed loops.
The integration has not run in the game yet. Marker distance
and loading order at the trigger need verification. AutoDrive may load more
than the job still needs.

### Helper states and lifecycle

`Handover` (`lua/fae/Handover.lua`) tracks three states.

- **`idle`** means no helper holds a job and no stop retry is pending.
- **`driving`** means the selected helper holds the job (`JobBoard.handOff` raises
  `claimEpoch` and preserves `claimed` or `active` state and custody).
  `HelperDriver.poll` (`lua/fae/HelperDriver.lua`) allows `2` s after
  `aiSystem:startJob` for initial activation before requiring the job in
  `aiSystem.activeJobs` and `vehicle:getIsAIActive() == true`. When
  either driver reports `"ended"`, `lua/fae/AutoShell.lua` keeps
  reporting `"driving"` and sampling cargo for `3` s (`auto.now + 3`) before
  calling `DriveShell.flush` so a final unload (`2.0` s settle) finishes the
  job cleanly.
- **`stopping`** means the driver’s `stop` returned `false` or
  raised an error. `Handover` revokes the helper’s board claim immediately (or
  rolls back to `"player"` after a failed start), logs
  `FAE: helper stop failed, retrying`, keeps `AutoShell.vehicle` bound to the
  helper’s vehicle, and retries `stop` on each `update` tick until it returns
  `true` (`lua/fae/Handover.lua`, `lua/fae/AutoShell.lua`).

While `auto.job` is active and the board is closed, `AutoShell.line`
(`lua/fae/AutoShell.lua`, drawn by `lua/fae/FaeMod.lua`) shows
`fae_auto_driving` or `fae_auto_driving_autodrive`. After a refusal, takeover
or non-finishing exit, the `fae_auto_*` message remains visible for `10` s of
tick time (`auto.now + 10`) unless a flush finished the job. At map
load, `Handover.restore` (`lua/fae/Handover.lua`, called by
`lua/fae/AutoShell.lua`) releases every `"helper:*"` claimant back to `open`
(`releaseReason = "handBack"`). While either helper holds a job, clicking
**Start**, **Finish** or **Hand back** on that row as `"player"` in the board
dialog refuses with `fae_shared_taken` (`lua/fae/SharedBoard.lua`);
`Left Ctrl + K` takes the job back via `Handover.takeOver`.

### Conditions for handover

- Host or single-player session (on a joined client, `FAE_HELPER` sets
  `fae_notice_host_only` instead), with no open game GUI blocking toggle
  (`lua/fae/FaeMod.lua`).
- `Handover` is `idle` and no prior helper vehicle is still stopping
  (`lua/fae/AutoShell.lua`, `lua/fae/Handover.lua`).
- `"player"` holds the currently guided `claimed` or `active` job, and the job
  stays held and unfinished after `DriveShell.flush` (`lua/fae/AutoShell.lua`).
- The player is inside a vehicle (`g_localPlayer:getIsInVehicle()`,
  `lua/fae/FaeMod.lua`).
- `DriveShell.plan` (`lua/fae/DriveShell.lua`) has resolved both `source` and
  `destination` with non-empty placeable unique IDs
  (`owningPlaceable:getUniqueId()`), taken at least one cargo reading, and
  measured total capacity `carried + free > 0` for the resolved cargo name. An
  empty fill unit reports the game's unknown fill type; it adds its free
  capacity for the cargo only when `getFillUnitSupportsFillType(unit, fillType)`
  is true
  (a missing function adds nothing), so a fuel tank never counts
  (`lua/fae/GameCargo.lua`). After flushing, `AutoShell` reads the plan again,
  checks the same job, claimant and epoch and requires positive capacity.
  A failed sample during that flush returns `fae_auto_check` before any
  driver check or claim transfer. FAE uses the fresh capacity when it sets
  `trips = max(1, ceil((quantity - delivered) / totalCapacity))`. The
  native `LOAD_AND_DELIVER` job loops when `trips > 1` (`lua/fae/AutoShell.lua`,
  `lua/fae/HelperDriver.lua`).
- For the native helper, the AI and cargo names checked by `fillNative` and
  `fillHelper` (`lua/fae/FaeMod.lua`) must be present.
  `g_currentMission:getIsServer()` is `true`,
  `aiSystem:getAILimitedReached()` is `false`, `vehicle:getIsAIActive()` is
  `false`, `vehicle:getCanStartAIVehicle()` is `true`, `LOAD_AND_DELIVER`
  exists and `getIsAvailableForVehicle(vehicle)` is `true`, `farmId`, both
  stations and `fillType` resolve. FAE validates this job first
  (`lua/fae/HelperDriver.lua`).

If `LOAD_AND_DELIVER` fails validation, for example because the source is
empty, FAE tries `DELIVER` once if the handover sample shows a positive
amount of recorded job cargo aboard and a fresh check finds at least one
unloadable unit. Every unit named by a discharge node must hold a positive
amount of the job crop. `GameCargo.canDeliver` reads each vehicle's
`getDischargeNodeByIndex` until nil, within 100 calls per vehicle. Vehicles
without that method contribute no units. Fuel and other consumables without
a discharge node are ignored. Empty units, other cargo, incomplete reads
and errors leave the original loading refusal in place.
FAE also keeps that refusal if the vehicles in the chain together hold more
than `haul.tolerance` (default `1` l) of the job crop beyond their assigned
shares. `Haul.canUnload` adds up the excess of each vehicle after the handover
flush. A vehicle below its share does not offset the excess of another one.
This check has not been tried in the game yet.
The delivery uses the same vehicle, farm and destination. It runs once,
with looping off when the parameter exists. If the second job is unavailable,
raises an error or fails validation, FAE keeps the original refusal.
FAE has not started this delivery job in the game yet.

The earlier load stays in the ledger. A delivery trip adds an unload
receipt when the transfer counts. It needs no new load receipt. A full
delivery finishes the job. If the helper stops with work outstanding,
the claim reopens after the final readings settle or the wait expires.

### Helper texts

The helper keys returned by `lua/fae/AutoShell.lua` and `lua/fae/Handover.lua`
use the translations in `mod/modDesc.xml`.

| Key | English text | Cause |
| --- | --- | --- |
| `fae_auto_driving` | `Helper is driving the job` | The native helper holds the job. |
| `fae_auto_driving_autodrive` | `AutoDrive is driving the job` | AutoDrive holds the job. |
| `fae_auto_manual` | `You have the job again` | Shown for `10` s after `Left Ctrl + K` stops the helper and hands the claim back to `"player"` (unless the flush finished the job). |
| `fae_auto_job` | `Claim a job on the board first` | `"player"` has no guided `claimed` or `active` job (including when guidance is off), or the job finished or changed claim during the pre-handover flush. |
| `fae_auto_vehicle` | `Get into the vehicle first` | `"player"` holds a guided job and pressed `Left Ctrl + K` while on foot. |
| `fae_auto_check` | `Helper cannot take this vehicle or route` | Plan unavailable or all checks refused. |
| `fae_auto_start` | `Helper could not start, try again on a clear road` | Start failed after the claim transferred. |
| `fae_auto_busy` | `Helper is still stopping, wait a moment` | A handover or exit was requested while a previous helper trip is still in `stopping` (`auto.vehicle` retained). |
| `fae_auto_board` | `Board refused the handover, check the job on the board` | `JobBoard.handOff`, `JobBoard.handBack` or `JobBoard.releaseClaimant` refused the transition (for example at `MAX_EPOCH`). |
| `fae_auto_driver` | `Helper is unavailable, drive the job yourself` | No valid four-method driver was registered under the driver name in `Handover`. |
| `fae_auto_idle` | `No helper is driving right now` | `Handover.takeOver` or `Handover.giveBack` was called when `Handover` was already `idle`. |
| `fae_auto_stale` | `Job changed on the board, check the board` | The helper’s board claim or epoch no longer matched its token after `start`, during `tick`, or on takeover; `Handover` stops the helper without writing to the board. |
| `fae_auto_returned` | `Helper handed the job back, claim it on the board` | `Handover.giveBack` released the helper’s claim to `open` (`FaeMod` itself binds `FAE_HELPER` to `takeOver`). |
| `fae_auto_ended` | `Helper stopped early, claim the job again` | The job is unfinished after settling. |
| `fae_auto_blocked` | `Helper is blocked, clear the way and claim the job again` | Read failure or changed order. |
| `fae_auto_gone` | `Helper left the job, claim it again` | The trip token no longer matches. |
| `fae_auto_poll` | `Lost track of the helper, claim the job again` | `driver.poll` raised an error or returned an unknown status; `Handover` hands the job back to `open`. |

## Shared board

`mod/modDesc.xml` sets `<multiplayer supported="false"/>`, so players cannot
use the shared board in a multiplayer session in this version. The network
event bindings in `lua/fae/BoardEvents.lua` have also not been run in a
two-player game yet.

### Who decides

Only the host (`server`, where `g_server` is a table in
`lua/fae/BoardEvents.lua` and `lua/fae/FaeMod.lua`) owns the board, assigns
claimants, applies requests in arrival order, reads and writes
`faeJobBoard.xml` and `faeJobBoardPrevious.xml`, records receipts, and runs
guidance, map markers and the hired helper. The host uses claimant `"player"`
(`you` / `du`), and assigns each joined connection `"player:<serial>"`
(`player:1`, `player:2`, ...) on its first `"hello"`
(`lua/fae/BoardEvents.lua`).

A joined client (`g_client` without `g_server`) starts with an empty view and
never reads or writes save files, never edits its local board copy, and never
runs guidance, markers, cargo measurement or the helper (`lua/fae/FaeMod.lua`,
`lua/fae/BoardView.lua`, `lua/fae/SharedBoard.lua`). Pressing `Left Ctrl + K`
on a client shows `Only the host can use the helper so far`
(`fae_notice_host_only`). Board snapshots sent by the host carry
`receiptCount = 0`; receipts stay on the host (`lua/fae/SharedBoard.lua`). When
`g_currentMission.userManager:getUserByUserId` reports a joined player gone
(leave detection looks up the user id the client itself sent in its first
`"hello"`, `lua/fae/BoardEvents.lua`) or when the host loads a saved board
from disk
(`SharedBoard.reopen` in `lua/fae/FaeMod.lua`), all `claimed` and `active` jobs
held by `"player:*"` return to `open` (`releaseReason = "handBack"`).

### What a joined player may ask

Through `BoardView` (`lua/fae/BoardView.lua`) and `FaeBoardAskEvent`
(`lua/fae/BoardEvents.lua`, validated by `lua/fae/SharedBoard.lua`), a joined
client may send:

- **`hello`** (with `g_currentMission.playerUserId`): registers the connection
  and asks the host for all parts of the current board snapshot.
- **`add`** (`cargo`, `quantity`, `source`, `destination`): asks the host to
  create a new `open` job with the next `job-<n>` ID.
- **`claim`**, **`start`**, **`finish`**, **`handBack`** (`jobId`, expected
  `state`, expected `claimEpoch`): asks the host to advance or release that
  job. `start`, `finish` and `handBack` require the client’s own claimant to
  hold the job, and all four require the host’s current `state` and
  `claimEpoch` to match what the client saw.
- **`clear`**: asks the host to run `removeFinished` across all `finished`
  jobs.

The host also advances the board revision when loaded litres, delivered
litres or the carrier ID changes under the same claim. These progress
updates have not been tried in the game yet.

`cancel` and `handOff` cannot be requested by a joined client
(`lua/fae/SharedBoard.lua`). Submitting a request on a client only transmits it
to the host; the client’s rows update when the host broadcasts the next
complete board snapshot, preserving the selected job ID when still present
(`lua/fae/BoardView.lua`, `lua/fae/FaeMod.lua`). When the host refuses a
request, it replies on `FaeBoardAnswerEvent` with an `l10n` key shown on the
client’s board message line (`lua/fae/BoardEvents.lua`, `lua/fae/FaeMod.lua`):

| Key | English text | Cause |
| --- | --- | --- |
| `fae_shared_taken` | `Another player has this job now` | The job is `claimed` or `active` under another claimant (also shown locally when `"helper:autodrive"` or `"helper:native"` holds the job). |
| `fae_shared_changed` | `The job has changed. Look again and retry` | The job’s `state` or `claimEpoch` on the host differs from the client’s request (for example when another player claimed an `open` job first). |
| `fae_shared_gone` | `This job is no longer on the board` | The requested job ID is not on the host’s board (such as after finished jobs were cleared). |
| `fae_shared_bad` | `Invalid job board message` | Malformed request, unknown peer (before `"hello"`), `64`-client cap or `2^53 - 1` revision cap reached, client `BoardEvents.send` error, or a non-`fae_` refusal mapped for wire transport. |

### Shared board limits and timers

- **Connected clients:** `MAX_CLIENTS = 64` on the host
  (`lua/fae/BoardEvents.lua`).
- **Request wire bounds:** `1` to `5` strings (`MAX_ASK = 5`), each `1` to
  `256` bytes with no control characters (`lua/fae/SharedBoard.lua`,
  `lua/fae/BoardEvents.lua`).
- **Snapshot part bounds:** up to `64` (`ENTRIES`) `BoardSave` triples (`195`
  strings) per `FaeBoardEvent`, up to `117` parts (`MAX_PARTS`) per snapshot,
  unsigned integer values up to `2,147,483,647`, and at most one pending newer
  revision buffered in `SharedBoard.mirror` (`lua/fae/SharedBoard.lua`,
  `lua/fae/BoardEvents.lua`).
- **Revision bound:** `1` to `9,007,199,254,740,991` (`2^53 - 1`,
  `JobBoard.MAX_NUMBER` in `lua/fae/SharedBoard.lua`).
- **Client join hello retries:** up to `24` attempts (`MAX_HELLOS = 24`) spaced
  `5,000` ms (`HELLO_INTERVAL_MS = 5000`, `5` s) apart before logging and
  setting `fae_notice_no_answer` (`lua/fae/FaeMod.lua`).
- **Host sync and leave checks:** broadcasts host board changes at most once
  per `1` s and checks `userManager:getUserByUserId` every `2` s while peers
  are connected (`lua/fae/BoardEvents.lua`). A change counts when the job count
  or a job's id, `state`, `claimant`, `claimEpoch`, `loaded`, `delivered` or
  `carrier` differs (`lua/fae/SharedBoard.lua`).

## Limits and number rules

- **Quantity range:** A trailing separator (`12.` or `12,`) is valid. The form
  rejects values that overflow to infinity.
- **Jobs on the board at once:** `256` (`JobBoard.MAX_JOBS`). Finished jobs can
  be cleared as often as you like.
- **Jobs shown at once:** the menu dialog lists every job on the board in a
  scrollable list (`BoardView.rows`); the text-board fallback draws up to `12`
  (`BoardView.MAX_LINES`) jobs around the selected job while still counting all
  jobs in the title line.
- **Text dialog length:** `64` characters per field (`MAX_CHARACTERS` in
  `lua/fae/FaeMod.lua`). Leading and trailing whitespace is trimmed; blank or
  whitespace-only answers are refused.
- **Quantity input:** digits with an optional decimal point (`.`) or decimal
  comma (`,`), strictly greater than zero (for example `18000`, `2,5`, `2.50`,
  `0,125`, `.125`, `1000,5`, `1000,0000`, `1.2500`, `.5`). If the integer
  part is greater than zero, exactly three digits after `,` or `.` are
  ambiguous with a thousands group. The board refuses such input regardless
  of integer length or leading zeros (`5,000`, `0005.000`, `5000.125`) with
  `fae_reason_quantity` (`Please enter a number above zero, without a thousands
  separator`). Quantities are stored as 64-bit floating-point numbers,
  so very large integers may round. Save files store numbers with 17
  significant digits so a double reads back unchanged.
- **Job numbers and claim epochs:** up to `9,007,199,254,740,991` (`2^53 - 1`,
  `JobBoard.MAX_NUMBER` and `JobLifecycle.MAX_EPOCH`). At the bound a new ID or
  claim is refused rather than wrapped.
- **Retired ID table:** up to `4,096` entries (`JobBoard.MAX_RETIRED`). Retired
  numbered IDs (`job-<n>`) compact to the single highest retired number, so
  clearing ordinary numbered jobs uses at most one entry regardless of how many
  batches you clear; non-numbered IDs take one entry each.
- **Save format version:** `2` (`BoardSave.FORMAT_VERSION` in
  `lua/fae/BoardSave.lua`), with up to `10,000` (`MAX_RECEIPTS` in
  `lua/fae/Receipts.lua`) delivery receipts per save.

## Files

| File | Where it lives | Purpose |
| --- | --- | --- |
| `FS25_FAE.zip` | Game `mods` folder (`Documents\My Games\FarmingSimulator2025\mods` on Windows; inside the Proton prefix on Linux) | Installable mod zip holding `modDesc.xml`, `icon_fae.dds`, `gui/FaeBoardDialog.xml`, `gui/FaeProfiles.xml`, `LICENSE.txt` (EUPL-1.2) and `lua/fae/*.lua`. Keep zipped and keep this exact file name. |
| `faeJobBoard.xml` | Savegame folder (`savegame1`, `savegame2`, ...) | Current board and receipts. |
| `faeJobBoardPrevious.xml` | Same savegame folder | Board and receipts from the previous save. |
| Copies of unread board files | User profile under `modSettings/FS25_FAE/unread/<savegame folder>/` | FAE uses the original filename or adds a suffix from `.2` to `.1000` to leave earlier copies untouched. If all names are taken, FAE logs the failure and continues without a new copy. |
| `log.txt` | Parent folder of `mods` (`Documents\My Games\FarmingSimulator2025\log.txt`) | Game log file where FAE writes `FAE:` status and diagnostic lines. |

## Save and load

Version 2 (`BoardSave.FORMAT_VERSION = 2` in `lua/fae/BoardSave.lua`) stores
jobs, retired IDs and delivery receipts together in `faeJobBoard.xml`. One
checksum (modulo `2,147,483,647`, `CHECKSUM_MODULUS`) covers the jobs, retired
IDs, receipt scope and ordered receipts, including their counts. Clearing
finished jobs keeps their receipts. Each file has its own ledger, so restoring
the previous board also restores its delivery totals (`lua/fae/FaeMod.lua`,
`lua/fae/BoardSave.lua`). Joined multiplayer clients skip file loading and
saving altogether (`lua/fae/FaeMod.lua`).

The root attributes on `faeJobBoard` are `formatVersion`, `jobCount`,
`retiredCount`, `receiptCount`, `receiptScope` (`"fae"`), `checksum` and
optional `rejected` (`lua/fae/BoardSave.lua`). `rejected` is an optional whole
number from `0` to `2,147,483,646` (`CHECKSUM_MODULUS - 1`) written on
`faeJobBoardPrevious.xml` to record the checksum of a `faeJobBoard.xml` file
that failed read-back verification while remaining readable; it lies outside
`checksum` and keeps `formatVersion` unchanged, so version 1 and version 2
files carrying `rejected` still load in readers without `rejected` support.
`BoardSave.read` returns `(board, ledger, checksum, rejected)` and refuses any
non-`nil` `rejected` value that is not a whole number in `0..2,147,483,646`.
Zero-based `jobs.job(i)#<field>` entries store the
13 job fields (`id`, `source`, `destination`, `cargo`, `quantity`, `state`,
`claimant`, `claimEpoch`, `releaseReason`, `loaded`, `delivered`, `carrier`,
`custodyEpoch`, omitting `nil` fields), `retired.id(i)#value` stores retired
IDs, and `receipts.receipt(i)#<field>` stores the 14 transfer fields plus
`state` and `quantity`. Loading replays every receipt in order through
`Receipts.fromRecords` (`lua/fae/Receipts.lua`), including receipts for cleared
jobs. A damaged receipt or checksum mismatch invalidates the file.

Version 1 files from release 0.1.0 load with their original version 1 checksum
(covering jobs and retired IDs only) and a new empty `"fae"` receipt ledger
(`lua/fae/BoardSave.lua`). The next save writes format version 2 to both
`faeJobBoardPrevious.xml` and `faeJobBoard.xml` (`lua/fae/FaeMod.lua`,
`lua/fae/BoardSave.lua`).

### Loading a career

- A new career without a folder starts with an empty board
  (`lua/fae/FaeMod.lua`). If the game cannot supply valid mission information,
  the board starts empty with a warning. When a saved board loads from disk,
  `lua/fae/FaeMod.lua` reopens any `claimed` or `active` jobs held by
  `"player:*"` (`lua/fae/SharedBoard.lua`) or `"helper:*"`
  (`lua/fae/AutoShell.lua`, `lua/fae/Handover.lua`) to `open`
  (`releaseReason = "handBack"`), while keeping `"player"` claims, custody and
  receipts. Until a board save succeeds in any slot, FAE protects existing
  files it could not inspect. A failed write that leaves a main file lets FAE
  retry that slot. Without `delete` or `fileExists`, FAE skips loading both
  files, loads an empty board with the overlay closed and disables saving for
  the session.
- A missing or damaged file, including a missing `formatVersion` or a checksum
  mismatch, or a `faeJobBoard.xml` whose `checksum` equals the `rejected`
  attribute on a readable `faeJobBoardPrevious.xml` (`the file failed the check
  of the save before`), lets FAE load `faeJobBoardPrevious.xml` (`lua/fae/FaeMod.lua`,
  `lua/fae/BoardSave.lua`), keeping `faeJobBoard.xml` marked for the session so
  an in-place save does not copy the rejected file into
  `faeJobBoardPrevious.xml` while stripping `rejected` from `state.stored`. A
  second file that does not read, carries no `rejected` attribute, or carries
  another checksum leaves `faeJobBoard.xml` accepted. Check your jobs after
  recovery. Recent changes may be missing.
- An explicit unsupported `formatVersion` (other than `1` or `2`, checked by
  `BoardSave.otherFormat` in `lua/fae/BoardSave.lua`) in the main file rules
  out that fallback. If the format is unsupported or no existing board can be
  read, the board is disabled for the session (`lua/fae/FaeMod.lua`):
  `Left Ctrl + J` cannot open the board and instead toggles the yellow
  `fae_notice_not_loaded` notice on and off. On a career save into a new
  `tempsavegame` folder, `carryUnread` copies any existing board files across
  unchanged with `copyFile` and writes no new board (`lua/fae/FaeMod.lua`). At
  load, FAE also tries to keep a copy of each unread file in the user profile.
  If a failed copy and a folder swap leave a file missing, the next save can
  use the profile copy made during this session. FAE never loads these copies
  as boards. If `copyFile` is missing or fails, FAE logs `was not carried to`;
  the game keeps the older folder in `savegameBackup`. Back the files up before
  you repair or remove them.

### Saving a loaded board

Saving works with the overlay open or closed when saving is enabled
(`lua/fae/FaeMod.lua`).

FAE first flushes any open cargo transfer through `DriveShell.flush` using the
latest readings (`lua/fae/FaeMod.lua`, `lua/fae/DriveShell.lua`). If this
raises an error, FAE logs it and continues saving. When the game saves into a
fresh empty `tempsavegame` folder, FAE writes the last disk snapshot
(`state.stored`) to `faeJobBoardPrevious.xml` first (logging one line and still
saving `faeJobBoard.xml` if that backup write fails); when saving in place into
a folder that already holds a board file, FAE copies the readable main file to
`faeJobBoardPrevious.xml` first and stops the save (restoring the older backup)
if that backup fails (`lua/fae/FaeMod.lua`). Every write is read back and
checked across jobs, retired IDs, receipt scope and all receipts
(`BoardSave.matches` in `lua/fae/BoardSave.lua`).

If an XML function needed during backup, writing or read-back verification
is missing, the save can fail with the “NOT saved” notice. Writing uses
`createXMLFile`, `setXMLString`, `setXMLInt` and `saveXMLFile`. Reading uses
`loadXMLFile` and `getXMLInt`, plus `getXMLString` for jobs, retired IDs, receipt scope and receipts.

If writing the main file fails but leaves its original board intact, FAE tries
to restore the older backup. If that fails and the backup matches neither board,
FAE tries once to write the intact board to the backup and logs if that repair
also fails. When writing `faeJobBoard.xml` fails verification and leaves a
marked, readable wrong board file, FAE rewrites `faeJobBoardPrevious.xml`
through `writeAndCheck` (holding `state.stored` in a new `tempsavegame` folder,
or what `recover` left in `faeJobBoardPrevious.xml` on the in-place path) with
`rejected` set to that wrong file’s `checksum` (`lua/fae/FaeMod.lua`). On the
first save of a new career (`state.stored` is `nil` and no
`faeJobBoardPrevious.xml` exists), no second file and no mark are written
because there is no earlier board to protect. If writing the mark fails, FAE
logs one line and runs the single unmarked repair try once when
`faeJobBoardPrevious.xml` no longer holds the unmarked board. A later save may
replace a failed file this session wrote; `state.stored` never retains
`rejected`, and when an in-place save verifies a new `faeJobBoard.xml` without
having rewritten `faeJobBoardPrevious.xml`, FAE clears `faeJobBoardPrevious.xml`
after verifying `faeJobBoard.xml` whenever its `rejected` mark equals the new
board file’s `checksum` (keeping `faeJobBoard.xml` marked and setting
`fae_notice_not_saved` if clearing fails while that matching mark remains). FAE
keeps an unverified write out of the backup.

Check for a yellow notice when the menu closes after a save. If saving
failed, keep the game open while you check the log and back up your files.

## Menu dialog and on-screen lines

### Menu board dialog (default)

When `FAE: menu board ready` is logged, `Left Ctrl + J` tries to open `FaeBoardDialog`
(pressing `Left Ctrl + J` again does not close it; `Esc` / `MENU_BACK` closes
it) and `draw()` (`lua/fae/FaeMod.lua`) renders no HUD text rows while the
dialog is open (while the board is closed, `draw()` renders any yellow notice
line above up to three white guidance lines, any white `fae_haul_*` notice, and
any white `fae_auto_*` helper line):

1. **Title:** `Job board - <N> job` for 1 job or `Job board - <N> jobs`
   otherwise (`Auftragstafel - <N> Auftrag` / `Auftragstafel - <N> Aufträge`,
   `lua/fae/BoardView.lua`).
2. **Columns:** `Cargo`, `Quantity`, `Source`, `Destination`, `State`, `Claimant`
   (`Ladung`, `Menge`, `Von`, `Nach`, `Status`, `Bearbeiter`), populated from
   `BoardView.rows` for all jobs on the board.
3. **Empty-list line:** `No jobs on the board.` (`Keine Aufträge auf der Tafel.`)
   when the board holds zero jobs.
4. **Message line:** shows any pending save/load notice passed in on open or any
   refusal message from the last button click.
5. **Buttons:** `Back` (`Esc`, `MENU_BACK`), `Claim` / `Start` / `Finish` /
   `Next step` (`MENU_ACCEPT`), `Hand back` (`MENU_CANCEL`), `Add job`
   (`MENU_ACTIVATE`), and `Remove finished` (`MENU_EXTRA_1`). Every visible
   caption is set from Lua via `setText`.

For a job step or **Hand back**, `BoardDialog` passes the ID from the selected
row to `FaeMod`, which finds its current position before acting. If the ID
has disappeared, the action stops with `fae_reason_no_job` and the rows
refresh. **Remove finished** still applies to all finished jobs.
After a refresh, the dialog tries to follow the selected ID. If the ID
is gone, the list keeps its own index. If the job moved and the list
cannot select it, job steps and **Hand back** report `fae_reason_no_job`
until a new selection. The guarded `setSelectedIndex` call is unconfirmed
in public documentation and has not been tried in the game yet.

### Fallback text board (while open)

Used only when the menu dialog could not be loaded or opened, toggled open and
closed with `Left Ctrl + J`, and drawn on the left of the screen, right of the
game’s key help:

1. **Title:** `Job board - <N> jobs` (`Auftragstafel - <N> Aufträge`).
2. **Job rows (up to 12 around the selection):** selected row prefixed with
   `> ` in bold yellow, other rows prefixed with two spaces in white:
   `<cargo> | <quantity> | <source> -> <destination> | <state> | <claimant>`
   (quantity formatted to 14 significant digits).
3. **Message line.** If the menu fails to open, the text board keeps the
   notice passed to the menu. A refused action displays a message until the
   next valid action. Possible refusals include the following.
   - `There is no job`
   - `This job is already finished`
   - `Only a claimed or active job can be handed back`
   - `Please enter a text`
   - `Please enter a number above zero, without a thousands separator`
   - `The board is full: 256 jobs. Finish jobs and remove them first.`
   - `No job number is left`
   - `Adding jobs is not available in this game version`
   - `Another player has this job now`
   - `The job has changed. Look again and retry`
   - `This job is no longer on the board`
   - `Invalid job board message`
   - Or a direct refusal string from `JobBoard` / `JobLifecycle` if a job
     has exhausted its claim counter or clearing finished jobs would exceed
     the limit of 4,096 retained IDs.
4. **Hint line:**
   `Ctrl+Up/Down select, Return next step, Backspace hand back, N add, Delete clear`.

### Notice lines (on screen while closed, and in the dialog)

When the board is closed, a pending notice (`mod/modDesc.xml`,
`lua/fae/FaeMod.lua`) appears in yellow on screen (and one line above the
fallback text board when the fallback is open). Pressing `Left Ctrl + J` (when
no game menu is already visible in menu-dialog mode) dismisses save, load and
helper-role HUD notices: opening the menu dialog moves the notice into the
dialog’s message line, and toggling the fallback text board hides it without
copying it to the board’s message line. When no board view is loaded, the key
toggles `fae_notice_not_loaded` off and back on. On a joined client,
`fae_notice_waiting` and `fae_notice_no_answer` stay set across `Left Ctrl + J`
until a complete host board arrives.

A successful save clears the pending notice. It also clears the notice copied
to the message line on opening, including on the fallback text board, if that
line still shows the same notice. A refusal that replaced it stays visible.
FAE refreshes the menu once if it is open. If the refresh fails, FAE logs the
error and the board remains saved. A later failed or blocked save sets a new
notice. When a board loads without a working save hook,
the saving-disabled notice takes precedence over both the missing-directory
warning and the recovery notice.

| English text | When it appears |
| --- | --- |
| `FAE: job board NOT saved. Save again or into another slot; see log.txt.` | Saving failed, a save directory was missing, or saving was skipped to protect an unread board file (`fae_notice_not_saved`). |
| `FAE: the job board cannot be saved in this session; log.txt names the reason.` | The save hook could not be installed, or `delete` or `fileExists` was missing at load (`fae_notice_save_off`). For XML failures during a save, see [Saving a loaded board](#saving-a-loaded-board). |
| `FAE: saved board not read. Back up any board files; see log.txt.` | A saved board file exists (or the savegame directory could not be read from the engine) and could not be loaded (`fae_notice_not_loaded`). A load error, such as a missing `loadXMLFile` when a saved file exists, also triggers this notice. Saving with no board loaded shows it again. |
| `FAE: saved board missing or damaged, loaded the board of the save before; see log.txt.` | `faeJobBoard.xml` was missing or failed checks, and `faeJobBoardPrevious.xml` loaded cleanly (`fae_notice_previous`). |
| `Waiting for the job board of the host` | A joined client has a working event link and is polling `"hello"` while waiting for the first complete board snapshot from the host (`fae_notice_waiting`). |
| `The host sent no job board` | A joined client has no event link, sent a request without a link, or finished all `24` `"hello"` attempts (`5` s apart) without receiving a complete board (`fae_notice_no_answer`). |
| `Only the host can use the helper so far` | A joined client pressed `Left Ctrl + K` (`FAE_HELPER`) outside an open game menu (`fae_notice_host_only`). |

## Log lines

Every line FAE prints to `log.txt` starts with `FAE:`. Control characters inside
reasons or paths are escaped as `\DDD` three-digit byte codes so saved text
cannot start a forged log line.

| `log.txt` line | Meaning |
| --- | --- |
| `FAE: job board ready, <N> jobs` | The mod loaded and the board holds `<N>` jobs. |
| `FAE: menu board ready` | `gui/FaeProfiles.xml` and `gui/FaeBoardDialog.xml` loaded and the menu dialog is active. |
| `FAE: menu board unavailable (<part>), the text board is used` | A startup GUI check, profile or XML load, `onCreate` or `onOpen` failed, or `g_gui:showDialog` raised an error or returned `nil`. FAE uses the text board for the rest of the session. |
| `FAE: this savegame has no folder yet, starting an empty board` | A newly started career slot has not been saved to disk yet. |
| `FAE: the key for <ACTION> was not registered; another action may use its key` | The game answered `false` for `<ACTION>`, which has not registered since the map load; rebind it in the control settings (logged once per action and map load). Once the action registered, a later `false` prints nothing: the game registers again, for example after a change of vehicle, and answers `false` while the earlier event is still there. |
| `FAE: <path> was not read: <reason>; the board of the save before was loaded from <previous>` | Primary board file was missing, damaged, or matched the `rejected` checksum mark in `faeJobBoardPrevious.xml` (`the file failed the check of the save before`); backup file loaded instead. |
| `FAE: <previous> was not read: <reason>` | Primary board file failed and the backup file also failed to read. |
| `FAE: <path> was not read: <reason>; the job board and saving are off; a career save carries the file over unchanged; back it up before you repair or remove it` | Saved board could not be read (including a different format version); the board and saving stay off for the session, and a career save carries unread board files over unchanged. |
| `FAE: the board was not saved: <path> holds a board that was not read` | FAE protected an existing file it could not inspect at load. The path names `faeJobBoard.xml` or, if that file is absent, `faeJobBoardPrevious.xml`. The file may be intact. |
| `FAE: the board was not saved: the earlier board was not kept in <previous>: <reason>` | In-place save: copying the readable main board to `faeJobBoardPrevious.xml` failed, so `faeJobBoard.xml` was left untouched (`lua/fae/FaeMod.lua`). |
| `FAE: the earlier board was not kept in <previous>: <reason>` | Fresh-folder (`tempsavegame`) save: writing `state.stored` to `faeJobBoardPrevious.xml` failed; FAE logs the failure and still writes `faeJobBoard.xml` (`lua/fae/FaeMod.lua`). |
| `FAE: <source> was not carried to <target>[: <reason>]; savegameBackup still has it` | Carrying an unread board file into a new `tempsavegame` folder with `copyFile` failed (`lua/fae/FaeMod.lua`). |
| `FAE: the board was not saved to <path>: <reason>` | Writing or read-back verification of `faeJobBoard.xml` failed. |
| `FAE: the older board was not put back into <previous>: <reason>` | Restoring `faeJobBoardPrevious.xml` after a failed save did not succeed. |
| `FAE: the second board file was not repaired in <previous>: <reason>` | The single unmarked repair attempt on `faeJobBoardPrevious.xml` after a failed put-back or failed mark write did not succeed (`lua/fae/FaeMod.lua`). |
| `FAE: the rejected board was not marked in <previous>: <reason>` | Writing the `rejected` checksum mark into `faeJobBoardPrevious.xml` after a failed save check did not succeed (`lua/fae/FaeMod.lua`). |
| `FAE: the rejected mark was not cleared in <previous>: <reason>` | Clearing a matching `rejected` mark from `faeJobBoardPrevious.xml` after a verified in-place save did not succeed (`lua/fae/FaeMod.lua`). |
| `FAE: roads <R>, nodes <N>, edges <E>, components <C>, skipped <S>, gaps <G>` | Initial road spline import or a rebuild after a `10` s or post-idle fingerprint change succeeded (`lua/fae/DriveShell.lua`). |
| `FAE: using direct guidance: <reason>` | Road spline import failed with no road network loaded yet; guidance uses direct bearings on an empty road graph (logged once per distinct reason, `lua/fae/DriveShell.lua`). |
| `FAE: road import failed, keeping current roads: <reason>` | A `10` s or post-idle road spline refresh failed while a road network was already loaded; guidance keeps the current road network (logged once per distinct reason, `lua/fae/DriveShell.lua`). |
| `FAE: guidance <phase> <place>, <metres> m` | Guidance entered a new phase for `<place>` (`lua/fae/DriveShell.lua`). |
| `FAE: vehicle size unavailable, using 3 m wide and 4 m high` | FAE has no valid size for this vehicle on this trip. |
| `FAE: vehicle size unavailable, keeping the last size` | A read failed. FAE kept the last size for this vehicle. |
| `FAE: no road route found (vehicle 6.4 m wide and 3.9 m high)` | FAE logs the size once per size and trip. |
| `FAE: leg to Farm Silo: planned 702 m, driven 731 m` | FAE logs the first plan and measured distance on arrival. |
| `FAE: leg to Farm Silo: no road route, driven 731 m` | The leg began with direct guidance alone. |
| `FAE: PlaceableHotspot.setPlaceable is missing in this game version, the guidance marker is off` | No owner setter. |
| `FAE: PlaceableHotspot.TYPE.EXCLAMATION_MARK is missing in this game version, the guidance marker is off` | No type. |
| `FAE: PlaceableHotspot.icon is missing in this game version, the guidance marker is off` | No full-size icon. |
| `FAE: guidance position read failed` | Reading or converting the guided vehicle or player position failed (logged once per map, `lua/fae/DriveShell.lua`). |
| `FAE: cargo read failed, keeping the last reading` | Reading vehicle cargo failed during a `0.5` s sample (logged once per map, `lua/fae/DriveShell.lua`). |
| `FAE: cargo changed between readings, not counted: <+/-litres> l` | The station was unconfirmed after a gap. |
| `FAE: receipt <id> <kind> <quantity> l at <place>, <state>` | `Haul` recorded a `verified` or `observed` transfer receipt (`lua/fae/Haul.lua`). |
| `FAE: receipt refused: <reason>` | `Receipts` refused a transfer (`lua/fae/Haul.lua`). |
| `FAE: board refused <id>: <problem>` | Updating board custody, `start` or `finish` after a counted receipt was refused (`lua/fae/Haul.lua`). |
| `FAE: job <id> delivered, <quantity> l` | Measured deliveries finished `<id>` and cleared guidance (`lua/fae/DriveShell.lua`). |
| `FAE: AutoShell or HelperDriver is not loaded, the hired helper is off` | Required helper scripts were absent when setting up the board (`lua/fae/FaeMod.lua`). |
| `FAE: AutoDriveDriver is not loaded, using the native helper only` | `AutoDriveDriver` was absent when setting up the board; only `HelperDriver` is registered (`lua/fae/FaeMod.lua`). |
| `FAE: the hired helper is off: <reason>` | `AutoShell.new` refused setup or `Handover.restore` failed at load (`lua/fae/FaeMod.lua`). |
| `FAE: <driver> refused: <reason>` | Once per refused check, including the last driver. See AutoDrive above. |
| `FAE: native helper delivers the cargo aboard, loading was refused: <message>` | FAE started a single delivery. |
| `FAE: helper stop failed, retrying` | The active helper driver’s `stop` failed; `Handover` entered `stopping` and retries on each tick (`lua/fae/Handover.lua`). |
| `FAE: the board network: <reason>` | Network event setup, transport or validation diagnostic (logged once per distinct line, `lua/fae/FaeMod.lua`, `lua/fae/BoardEvents.lua`). |
| `FAE: the host sent no job board` | A joined client exhausted all `24` `"hello"` attempts without receiving a board (`lua/fae/FaeMod.lua`). |
| `FAE: <name> is missing in this game version, <what> is off` | An expected game engine global or method is missing; the affected feature is disabled (logged once per name). If the entire `TextInputDialog` is missing, adding jobs is unavailable without this log line. If `g_i18n` is absent, text falls back to translation keys without this line either. |
| `FAE: <what> failed: <problem>` | An unexpected runtime error was caught without crashing the game (drawing, guidance update, marker and board-network errors log once, `lua/fae/FaeMod.lua`). |
| `FAE: JobBoard, BoardSave, BoardView or BoardDialog is not loaded, the job board is off` | Required FAE Lua script was not loaded before `FaeMod.lua`. |
