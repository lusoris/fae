# Use the BullShift job board

The board is a list of transport jobs you keep by hand in single player. For a
claimed job, BullShift displays route guidance and measures what you load and unload.
You can also press a key to hand a guided job to the game's own helper.
BullShift never steers your vehicle in guidance, and the board does not pay you.

See the [roadmap](roadmap.md) for earlier test notes. The previous FAE build was checked in FS25 1.26 on
2026-12-29 in a single-player career: opening the dialog on foot and in a
vehicle (`Esc` closes), the empty-board line, adding and cancelling an add,
claiming, starting, finishing, handing back and removing finished jobs, a new
career starting empty, reloading a saved board, two saves keeping the previous
board, loading the previous board when the main file is missing, and refusing
two damaged files while carrying them across a career save. On 2026-12-31 an
Xbox pad (simulated) worked all five buttons and the list selection inside the
dialog. Opening the board with a pad button, a steering wheel, multiplayer, and
a save the game cannot write have not been checked.

In FAE single-player run 5 on a normal map (FS25 1.26.0.0, 2026-12-30), the turn
instructions followed the drive. The game's helper unloaded once and stopped
with looping off. The job was delivered and the vehicle was free again.
Multiplayer has not been tried yet.
It is switched off in `modDesc.xml`, so players cannot use the shared
board in a session yet.

## Controls

Press `Left Ctrl + J` to open the job board in the game's menu style; pressing
`Left Ctrl + J` again does not close the dialog, and `Esc` (**Back**, menu
back) closes it. Inside the open dialog, keyboard and mouse select rows in the
list and trigger the five buttons along the bottom. An Xbox pad does the same,
and the button signs change to match it. Steering wheel buttons are expected to
work but have not been tried in the game:

| Control | What it does |
| --- | --- |
| `Left Ctrl + J` (`Job board`) | Open the board dialog when no menu is open (does not close it) |
| List selection (mouse, arrows, gamepad D-pad; wheel expected, not yet tried) | Choose a job across all rows |
| **Claim** / **Start** / **Finish** / **Next step** (menu accept) | Advance the chosen job one step |
| **Hand back** (menu cancel) | Return a `claimed` or `active` job to `open` |
| **Add job** (menu activate) | Close the board, ask cargo, quantity, source and destination, then reopen |
| **Remove finished** (`MENU_EXTRA_1`) | Remove all `finished` jobs |
| **Back** (`Esc`, menu back) | Close the board dialog |
| `Left Ctrl + K` (`Helper: hand over or take back the job`) | Give the job to the game's helper or take it back |

If the list changes, BullShift tries to keep your job highlighted. If the job
disappears or the list cannot follow it to its new row, **Claim**, **Start**,
**Finish**, **Next step** and **Hand back** show `There is no job` and leave the other
jobs alone. Select a row again or reopen the board to continue. If you use
**Remove finished** to clear your own selection, you can act on the next
row straight away. An empty list also resets the selection.
This behaviour has not been tried in the game yet.

For a gamepad or steering wheel, bind **Job board** once in the game's control
settings to open the dialog. Inside it, an Xbox pad uses A for the next step, Y to
hand back, X to add, the left stick button to remove finished jobs and B to go
back. Opening the board with a bound pad button and using a steering wheel have
not been tried in the game yet.

If the menu dialog cannot load or open in a game version, BullShift logs the fallback
in `log.txt` and uses the on-screen text board instead: there `Left Ctrl + J`
toggles the text board open and closed (hiding any yellow on-screen notice and
clearing any refusal message), with `Left Ctrl + Up / Down` to select,
`Left Ctrl + N` to add, `Left Ctrl + Enter` for the next step,
`Left Ctrl + Backspace` to hand back, and `Left Ctrl + Delete` to remove
finished jobs.

Type quantities without a thousands separator (`18000`, or a decimal fraction
such as `12.5`, `12,5` or `0,125`). If the part before `.` or `,` is greater
than zero, exactly three digits after it look like a thousands group. The
board refuses these entries, including `5,000`, `05,000`, `1000,000` and
`1.250`. Write `5000` for five thousand or `1.25` (or `1.2500`) for one and
a quarter. The first job step after adding is to claim it.

## One job from add to clear

Record a delivery of 5,000 litres of wheat from the silo to Grain Barge
Terminal 02 on the base map Riverbend Springs. You drive the load yourself and
clear the finished entry at the end. Station names are the names shown on the
game map; the cargo is the name the game shows (`Wheat`) or its engine name
(`WHEAT`).

### 1. Open the board

Press `Left Ctrl + J` (or a bound gamepad or wheel button, expected to work
though not yet tried in the game). The board dialog opens in the game's menu
style with the title `Job board - 0 jobs`, columns `Cargo`, `Quantity`,
`Source`, `Destination`, `State` and `Claimant`, and the line
`No jobs on the board.`. While the list is empty, **Next step**, **Hand back**
and **Remove finished** are disabled.

### 2. Add the job

Activate **Add job** (or press `Left Ctrl + N` on the fallback text board). The
board dialog closes and the game opens four text prompts one after another (up
to 64 characters each):

1. **Cargo**: type `WHEAT` and confirm **OK**. `Wheat`, the name the game
   shows, works too.
2. **Quantity (no thousands separator)**: type `5000` and confirm **OK**.
3. **Source**: type `Silo` and confirm **OK**.
4. **Destination**: type `Grain Barge Terminal 02` and confirm **OK**.

If you cancel a prompt or the game raises an error opening it, the unfinished
job is dropped. The board dialog reopens on the next frame with no other menu
visible. If you leave a field blank or enter an invalid quantity, the same
prompt opens again with the reason in front of the label.

Once all four fields are confirmed, the board dialog reopens on the next frame
with the new job listed as `open` and `-` as its claimant:

| Cargo | Quantity | Source | Destination | State | Claimant |
| --- | --- | --- | --- | --- | --- |
| `WHEAT` | `5000` | `Silo` | `Grain Barge Terminal 02` | `open` | `-` |

### 3. Claim the job

Select the job row and activate **Claim** (or `Left Ctrl + Enter` on the
fallback text board). Its state changes from `open` to `claimed`, the claimant
column shows `you`, and the action button caption changes to **Start**.

Close the board with **Back** (or `Left Ctrl + J` on the fallback text board).
While the board is closed, BullShift guides your first `claimed` or `active` job,
without ever steering your vehicle:

- When both stations and the cargo match on the map, BullShift requests an exclamation
  mark at the source station and draws two lines on the left of the screen, right of
  the game's key help. The first line shows
  `Pick up at Silo · <distance> · 5000 l left to load`.
  The second line shows the next road turn (`Turn left in <distance>`,
  `Turn right in <distance>`, `Turn around in <distance>`, or `Straight ahead`), or
  `Direct · <degrees>°` off the road network.
  If you face more than 120° away from the route with over 30 m of road left,
  the second line says `Turn around` without a distance. The usual instruction
  returns below 90°, when the heading is unknown or in the last 30 m.
  If a bend is less than 30 m ahead, guidance can match the road after
  the bend and skip the `Turn around` warning.
  Turning back on the same two-way road leaves the route unchanged.
  If you drive past the start of the route onto another road segment or
  take a separate opposite lane, BullShift looks for a new route after three
  seconds off route. If you already face the other way when BullShift first
  plans on a two-way road, the route starts in the direction you face
  and may turn back later. The warning was seen in the game on 2026-12-30.
  BullShift can skip a short yard road
  and guide you to a nearby main road. It tries up to eight road networks
  near both you and the station, starting with the shortest combined access
  distance. If no route starts within 25 m, BullShift looks up to 250 m away.
  `Direct` then points to where you can join the road. The map marker stays
  on the station. BullShift checks every 5 seconds and starts road directions
  once you are within 25 m of a usable road.
  `Direct` points to the station instead if no route works or if going
  straight there takes no more driving than the two off-road stretches alone.
  A third line, `No route`, means BullShift found roads but could not connect them.
  BullShift uses the largest reported width and the largest reported height of
  your vehicle and its attached tools. A trailer can set the width while
  another sets the height. A tool mounted off-centre or folded out can
  reach beyond that single width. This combined size has not been tried
  in the game yet. If no road fits, the `Direct` pointer leads you to the station.
  Drive the last stretch from the road to the station yourself.
- When a station name or cargo does not match, BullShift shows the station name you
  typed and the reason, such as `Silo: Station not found`,
  `Silo: Several stations match`, or
  `Grain Barge Terminal 02: Wrong cargo for this station` (the source first
  when both stations fail), instead of a route and map marker, and retries
  every 5 seconds. Everything on the board
  still works by hand: you can drive the load yourself and use **Start**,
  **Finish** and **Hand back** on the board.
- While a guided job is held, BullShift checks the map's road splines every 10
  seconds, and also checks before planning when you pick up a job again after
  being idle (`lua/bullshift/DriveShell.lua`, `lua/bullshift/RoadImport.lua`; no road reads
  run while no job is guided). The check includes width and height limits,
  even when the road stays in place. It samples the start, middle and end,
  so it can miss edits between those points. If BullShift detects that a road on
  your remaining route was removed, moved, closed, split by a new junction
  or made too narrow or too low for the route, BullShift
  replans at once on the updated roads (or falls back to `Direct · <degrees>°`
  or `No route` until a passable road returns, without changing your job, phase
  or counted litres, `lua/bullshift/JobDrive.lua`). Edits to roads off your remaining
  route leave your current line and remaining distance steady and take effect
  on the next leg or off-route replan; a failed road refresh logs the reason
  once and keeps the current road network. The game exposes no confirmed report
  for dynamic obstacles on a road: driving around one onto another road for 3
  seconds replans on the newest road network (`lua/bullshift/Guidance.lua`,
  `lua/bullshift/JobDrive.lua`), and a blocked hired helper returns the job to `open`
  (`lua/bullshift/AutoShell.lua`). In a game run on 2026-12-30 a road on the route was
  hidden and guidance went on over another road. Driving around an obstacle has
  not been tried in the game yet.

### 4. Start the job and load

When you begin loading or driving, you can select the job on the board and
activate **Start**. Its state changes from `claimed` to `active`, and the
action button caption changes to **Finish**.

Within 40 metres of the matched source station, the guidance line changes to
`Load at Silo · <distance> · 5000 l left to load` with
`Direct · <degrees>°` below it. While you sit in your vehicle within 60 metres
of the source station, BullShift reads the cargo in your vehicle and coupled trailers
twice a second. When you load more than 1 litre and the reading stays steady
for 2 seconds (or you drive past 60 metres), BullShift records a load receipt. If the
job was still `claimed`, that counted load (or a counted unload, after you
claimed the job again with cargo still aboard) moves it to `active` by itself.

If that happens while the menu still shows **Start**, clicking **Start**
refreshes the row and shows **Finish**. Only a separate click on **Finish**
finishes the job manually. This has not been tried in the game yet.

If more than 1.5 seconds pass between readings, BullShift starts counting a load,
return or delivery only if the earlier baseline already showed the same
station at the same end of the job. Otherwise it starts fresh from the new
reading and logs changes over 1 litre without changing your on-screen
notice. A transfer can continue at the same station. If a reading closes
one transfer and could start another, BullShift checks the gap before counting
the new one. This rule has not been tried in the game.

Once your load fills the trailer, covers what the job needs, or leaves 60
metres from the source, the map marker moves to the destination and the
guidance line switches to
`Deliver to Grain Barge Terminal 02 · <distance> · <amount> l aboard`.
The amount shows how many litres of the job's recorded cargo you still carry.
For a full load in this example, it reads `5000 l aboard`. Returning cargo to the
source station reduces your counted load again.

If you need to put a `claimed` or `active` job aside, activate **Hand back**
(or `Left Ctrl + Backspace` on the fallback text board). That returns the job
to `open` with `-` as its claimant, clears guidance and the map marker, and
keeps any receipts already recorded so you can claim the job again later.
When you press **Start** again, you take over the recorded load, carrier and
delivered amount without counting any litres twice.
If a load or unload is still settling when you hand back or press the current step,
BullShift first records it as a receipt at the litres aboard at that moment, so
cargo that went on or off in those last seconds still counts. When that receipt
already starts or finishes the job, the button takes no further step.

### 5. Unload and finish the job

Within 40 metres of the matched destination station, the guidance line changes
to `Unload at Grain Barge Terminal 02 · <distance> · <amount> l aboard`.
The amount falls as you unload.
BullShift remembers which trailers gained cargo for the job. You can uncouple
a trailer and bring it back with another tractor, hand back the job and
claim it again, or let a helper take over. Unloading the same crop from
a replacement trailer that was loaded elsewhere does not count.
Cargo you move from one of your trailers to another does not count either:
the credit stays with the trailer that was loaded for the job.

The save keeps receipts but loses the link to individual vehicles.
After loading a save, BullShift waits for the first reading with that crop
aboard. It assigns the recorded balance once, in vehicle ID order,
up to the litres each holds. A replacement trailer can inherit credit
at that point. Bring the original trailers first. If another vehicle with
that crop is read first, the original trailer has no credit left and its
unload shows `Transfer not counted`. This tracking has not been tried in
the game yet.

When you unload more than 1 litre within 60 metres of the destination and the
reading settles for 2 seconds (or you leave 60 metres), BullShift records an unload
receipt:

- If the job takes more than one trailer load, emptying the trailer switches
  guidance and the map marker back to `Pick up at Silo` for the next trip.
- When counted deliveries reach within 0.5 litres of the job quantity on an
  `active` job, the job moves to `finished` by itself, guidance clears, and the
  map marker disappears. If a guided job already has 0.5 litres or less left to
  deliver before finishing, the line shows `Delivery complete`.
- If you tip cargo on the ground instead of into the station, BullShift shows
  `Tipped on the ground: not counted`. If the station storage change and your
  trailer change disagree by more than 1 litre, BullShift shows
  `Amounts disagree: not counted`. If a transfer is refused, such as unloading
  cargo that was not loaded under the job, BullShift shows `Transfer not counted`.

When the station and trailer changes agree to within 1 litre, BullShift credits
the smaller change. It remembers the full gain in your trailer on each
counted load, so small differences across several loads still allow you
to unload the full amount. This has not been tried in the game.

When a station name or cargo did not match, or when you deliver without
measured receipts, open the board, select the job, and activate **Finish** by
hand. Its state changes from `active` to `finished`, keeping `you` as the
claimant who finished it, and the button caption changes to **Next step**.

Activating **Next step** again on a `finished` job leaves it unchanged and
shows `This job is already finished` on the dialog's message line.

### 6. Save and clear

Close the board dialog with `Esc` (**Back**) before opening the game's pause
menu to save. When you save the game, BullShift writes the current board to your savegame
folder automatically. Return briefly from the pause menu after saving so you
can see if any yellow warning notice appeared on screen (or in the dialog's
message line the next time you open the board); details are in
[Save and load](reference.md#save-and-load).

When you want finished jobs off the list, open the board and activate
**Remove finished** (or `Left Ctrl + Delete` on the fallback text board). All
`finished` jobs are removed together; `open`, `claimed` and `active` jobs stay
in the order they were added.

## Let a helper drive

Press `Left Ctrl + K` (**Helper: hand over or take back the job**) while no
game menu is open. Close the job board dialog first.

BullShift hands the guided job to the game's own load-and-deliver helper.
AutoDrive and Courseplay can stay installed, and BullShift does not hand jobs to them.
If the game's road spline interface is missing, BullShift logs the missing name
and switches off guidance for every vehicle. You can still use the board
by hand. If the helper fails to start after taking the job, BullShift shows the
failure and leaves the next attempt to you.

If the game rejects the load-and-deliver job during validation, for example
because the source is empty, BullShift checks whether you already carry recorded
cargo for this job. BullShift tries one direct delivery only if it finds at least
one unloadable compartment and every such compartment contains the job crop.
An empty compartment, another crop or an incomplete reading rules it out.
Even the same crop can rule out direct delivery. BullShift keeps the loading
refusal if the trailers together carry more than one litre beyond their recorded
shares of the job. That refusal has not been tried in the game yet.
Tractor fuel tanks without a discharge node do not count.
If delivery is unavailable or fails validation, you see the original refusal.
Drive that trip by hand then.
A successful start writes
`BullShift: native helper delivers the cargo aboard, loading was refused: <message>`
to the log. This worked in game runs on 2026-12-30 and 2026-12-31 with an
empty silo.

Check these four conditions before handing over the job.

1. You hold the currently guided `claimed` or `active` job (`you` in
   `Claimant`); otherwise BullShift shows `Claim a job on the board first`.
2. You are sitting inside the vehicle you want the helper to drive; otherwise
   BullShift shows `Get into the vehicle first`.
3. Guidance has matched both the source and destination stations with placeable
   IDs and sampled positive capacity for the job's cargo on your vehicle or
   trailer (checked twice a second); otherwise BullShift shows
   `Helper cannot take this vehicle or route`.
4. The vehicle is idle. The game's own helper also needs a free AI slot
   and a route the game accepts. If the helper cannot take the job, BullShift shows
   `Helper cannot take this vehicle or route`. If the game supplies a validation
   message, up to 80 characters follow on the same line. A failed start shows
   `Helper could not start, try again on a clear road`.

Before handover, BullShift closes any open transfer and checks your claim and
vehicle capacity again. If that reading fails, you keep the job and
see `Helper cannot take this vehicle or route`. BullShift uses the fresh
reading to work out how many trips remain.

If you hand the job directly to a helper or take it back during loading or
unloading, the next driver's receipt starts where the previous one ended.
BullShift needs a fresh reading at handover and another within 1.5 seconds, with
the same tractor and attached vehicles in reach of the same station at the
same end of the job. Otherwise BullShift starts measuring again at the next
reading. Cargo moved while the job is open does not count.

In a game run on 2026-12-31, the player took a 4000 l job back while the
helper was unloading. The helper's receipt ended at 3239.096 l, the player's
started there, and both together came to 4000 l. The other direction, from the
player to a helper while cargo is moving, has not been tried in the game yet.

The game's helper fills the whole trailer if the source has enough, even when
the job needs less. For another job, over 6000 l with 1019.5 l still to
deliver, it loaded 8000 l and unloaded all of it at the destination
([issue 273](https://github.com/lusoris/bullshift/issues/273)).

Once the helper starts, the `Claimant` column on the board shows `helper`, and
the line below guidance reads `Helper is driving the job` while the board is closed.
Guidance, cargo measuring and the map marker follow the helper's vehicle even
if you step out. If the helper unloads the full job quantity, BullShift waits up to
3 seconds for the final reading to settle and marks the job `finished` with
`helper` as its claimant.

In FAE run 5, stopping the game's helper with `H` reopened the unfinished job.
To take the job back at any time, press `Left Ctrl + K` again while no menu is
open. You do not need to be inside the helper's vehicle. BullShift returns the board
claim to `you`, asks the helper to stop and shows `You have the job again`
for 10 seconds. While `helper` holds a job, **Start**, **Finish** and
**Hand back** on that row in the board dialog refuse with
`Another player has this job now`.

If the helper stops early or gets blocked before the full quantity is
delivered, BullShift returns the job to `open` (`-` in `Claimant`) and shows a
10-second line such as `Helper stopped early, claim the job again` or
`Helper is blocked, clear the way and claim the job again`. Clear the road and
claim the job again on the board to continue.

BullShift never restarts a helper on load. When you load a savegame,
every `claimed` or `active` job that was held by `helper` returns to `open`
with its recorded loads and deliveries intact so you can claim it again.

## What is saved

When you save your career, BullShift writes the job board, retired job numbers and
all delivery receipts together under one checksum (format version 2). Removing
`finished` jobs from the board keeps their receipts in the save.

Moving from FAE 0.1.0? Back up the career and remove `FS25_FAE.zip` from
`mods` before opening it. Your keys return to the defaults, so set any custom
bindings again. Leave the old board files in the savegame folder.
If neither BullShift file exists, BullShift loads your jobs and retired job
numbers from `faeJobBoard.xml` with an empty receipt list. A missing, damaged
or rejected main file lets BullShift try `faeJobBoardPrevious.xml`. An unsupported
main file version stops recovery. Check the job count in `log.txt` before saving.
The next save writes the imported board as the previous board and your current
jobs as the latest board. See [Moving a career](install.md#moving-an-existing-career).
If the board opens empty, quit without saving. Do not rename the old files:
BullShift finds them by their original names.

BullShift keeps two files in your savegame folder:

- `bullshiftJobBoard.xml` stores the board and receipts from your latest save.
- `bullshiftJobBoardPrevious.xml` stores the board and receipts from the save before,
  with its own matching delivery totals, so BullShift can recover the earlier state
  if the main file is missing or damaged.

If you save in the middle of a delivery, BullShift first closes any load or unload
transfer already in progress using the latest cargo reading. Completed trips
and the amounts recorded as loaded and delivered stay on the job across reload.
Your own `claimed` or `active` job stays claimed by `you` and resumes guidance
for the remaining quantity after loading, whereas a job held by `helper`
returns to `open` so nothing drives off on its own. Full file and recovery
rules are in [Save and load](reference.md#save-and-load).
