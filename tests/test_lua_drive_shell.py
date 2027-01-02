# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the drive shell and require each planted defect to fail its named Lua case."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
SHELL = SOURCE / "DriveShell.lua"


class DriveShellSpecTest(lua_spec.LuaSpecCase):
    """Run the real road, cargo, board and guidance modules with a stand-in engine."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "drive_shell_spec.lua"
    MODULES = (
        SOURCE / "Units.lua", SOURCE / "RoadGraph.lua", SOURCE / "RoadImport.lua", SOURCE / "Guidance.lua",
        SOURCE / "GameCargo.lua", SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "JobDrive.lua",
        SOURCE / "Receipts.lua", SOURCE / "Haul.lua", SHELL,
    )
    MUTATED = SHELL
    MUTANTS = (
        ("handover reading dropped", "shell.haul.closing = closing", "shell.haul.closing = nil"),
        ("handover frame ignored", "trip.lastSample - trip.now - seconds", "trip.lastSample - trip.now"),
        ("failed handover sample accepted", "if not sampled then shell.haul.closing = nil end", ""),
        ("coverage missing", "Haul.canUnload(shell.haul, trip.job)", "false"),
        ("failed read covered", "return nil, false", "return nil, true"),
        ("bad reading resets size", "if keep then return end", ""),
        ("size read once", "if scheduled and ok then sampleSize",
         "if scheduled and ok and not trip.drive then sampleSize"),
        ("free only", "capacity = trip.litres + trip.capacity", "capacity = trip.capacity"),
        ("no destination id", " or not places.destination.id", ""),
        ("raw cargo", "Haul.carried(shell.haul, trip.job, litres)", "litres"),
        ("stock dropped", "index and Cargo.stock(station, index)", "nil"),
        ("frame instead of sample", "trip.now - (trip.lastSample or trip.now)", "1 / 60"),
        ("reach too far", "metres > 60", "metres > 61"),
        ("notice omitted", "if notice then", "if false then"),
        ("flush ignored", "Haul.flush(shell.haul, board, trip.receiptJob)", ""),
        ("stale after flush", "trip.carried = Haul.carried(shell.haul, trip.job, trip.litres)", ""),
        ("finish log missing", 'log(shell, string.format("job %s delivered, %g l", job.id, job.delivered))', ""),
        ("roads built each tick", "            return trip\n        end\n        Haul.prune",
         "            world(shell)\n            return trip\n        end\n        Haul.prune"),
        ("claimant ignored", "job.claimant == claimant and ", ""),
        ("released job kept", "and held(job, claimant) and job.claimEpoch", "and job.claimEpoch"),
        ("finished job kept", 'job.state == "active"', 'job.state ~= "open"'),
        ("old cargo on walking lost", "if ok and vehicle == nil then", "if ok and vehicle == nil then\n"
         "        trip.carried = 0"),
        ("early sample", "trip.now + 0.5", "trip.now + 0.4"),
        ("last reading lost", 'warn(shell, "cargo",', 'trip.carried = 0\n        warn(shell, "cargo",'),
        ("custody ignored", "delivered = custody.delivered", "delivered = 0"),
        ("north reversed", 'north = "-z"', 'north = "z"'),
        ("retry every frame", "trip.now + 5", "trip.now + 0"),
        ("station scan too soon", "trip.now + 10", "trip.now + 5"),
        ("wrong destination kind", "trip.stations.unloading, job.destination",
         "trip.stations.loading, job.destination"),
        ("frame rounding ignored", "deadline - EPSILON", "deadline"),
        ("epoch ignored", " and job.claimEpoch == trip.epoch", ""),
        ("width ignored", "options and options.vehicle or ", ""),
        ("job written", "trip.phase = report.phase", "trip.job.quantity = 1\n        trip.phase = report.phase"),
        ("comparison skipped", "assert(Import.closeChanged(old.graph, old.shapes, result.graph, result.shapes))", ""),
        ("network dropped after a failed read",
         'warn(shell, "keep:" .. why, "road import failed, keeping current roads: " .. why)',
         'shell.world = emptyWorld()\n            warn(shell, "keep:" .. why, "failed: " .. why)'),
        ("interval ignored",
         "local function world(shell)\n    shell.roads, shell.idle = shell.now + 10, false",
         "local function world(shell)\n    shell.roads, shell.idle = shell.now + 0, false"),
        ("idle resume check skipped", "if shell.idle or due(shell, shell.roads) then",
         "if due(shell, shell.roads) then"),
        ("initial failed import never retried", "if fingerprint == current or fingerprint == shell.failed then",
         "if current == nil or fingerprint == current or fingerprint == shell.failed then"),
        ("failed fingerprint read again", "fingerprint == current or fingerprint == shell.failed",
         "fingerprint == current"),
        ("flush without fresh sample", "local sampled = position and trip.places and sample(",
         "local sampled = false and sample("),
        ("wanted cargo dropped", "Cargo.carried(vehicle, game, trip.cargo)", "Cargo.carried(vehicle, game)"),
        ("typed cargo used", "trip.cargo = Cargo.resolve(game, job.cargo) or job.cargo", "trip.cargo = job.cargo"),
        ("older typed receipt refused", "if first and first.cargo == job.cargo then", "if false then"),
        ("station unnamed", "        if trip.station then\n", "        if false then\n"),
    )
    MUTANT_CASES = {
        "handover reading dropped": "a flowing load and unload span direct handovers",
        "handover frame ignored": "handover measures the entire gap through a failed first sample",
        "failed handover sample accepted": "only a fresh uninterrupted handover carries a sample",
        "coverage missing": "flush reports coverage only for a fresh reading",
        "failed read covered": "flush reports coverage only for a fresh reading",
        "bad reading resets size": "a failed reading keeps the last size and route until the vehicle changes",
        "size read once": "a trailer changes the plan once and the road edit uses its size",
        "free only": "plan needs a current claim two station ids and a cargo reading",
        "no destination id": "plan needs a current claim two station ids and a cargo reading",
        "raw cargo": "preclaim cargo stays at source and a failed sample never closes a load",
        "stock dropped": "sixty frame ticks finish one job against live station stock",
        "frame instead of sample": "sixty frame ticks finish one job against live station stock",
        "reach too far": "outside reach never counts and flush retires a delivered job",
        "notice omitted": "a ground notice follows all three guidance lines",
        "flush ignored": "outside reach never counts and flush retires a delivered job",
        "stale after flush": "save flush updates guidance before another cargo sample",
        "finish log missing": "sixty frame ticks finish one job against live station stock",
        "roads built each tick": "a thousand ticks reuse roads and leave both board records untouched",
        "claimant ignored": "idle and foreign claims make no engine calls",
        "released job kept": "release and clear drop guidance but keep the map",
        "finished job kept": "an active claim stays selected until finished then the next is taken",
        "old cargo on walking lost": "half second samples move the target and walking preserves cargo",
        "early sample": "half second samples move the target and walking preserves cargo",
        "last reading lost": "failed cargo reads keep the last load and warn once",
        "custody ignored": "delivered follows custody without waiting for another sample",
        "north reversed": "a failed road read gives a direct bearing and no repeat import",
        "retry every frame": "unknown station retries every five seconds with ten second scans",
        "station scan too soon": "unknown station retries every five seconds with ten second scans",
        "wrong destination kind": "half second samples move the target and walking preserves cargo",
        "frame rounding ignored": "frame rounding never postpones a due station retry",
        "epoch ignored": "half second samples move the target and walking preserves cargo",
        "width ignored": "vehicle dimensions select a passable route",
        "job written": "a thousand ticks reuse roads and leave both board records untouched",
        "comparison skipped": "road removal on the route replans on the check tick while off-route edits stay steady",
        "network dropped after a failed read":
            "failed road refreshes keep the network log once per reason and recover next interval",
        "interval ignored": "no spline reads run while idle or before ten seconds and resuming checks before planning",
        "idle resume check skipped":
            "no spline reads run while idle or before ten seconds and resuming checks before planning",
        "initial failed import never retried":
            "failed road refreshes keep the network log once per reason and recover next interval",
        "failed fingerprint read again":
            "import failure with an unchanged fingerprint reads once, with a changed fingerprint again",
        "flush without fresh sample": "save during a flowing load closes at the fresh litres",
        "wanted cargo dropped": "an empty trailer of unknown type plans its free capacity",
        "typed cargo used": "a job typed Wheat runs from claim to delivered on the engine name",
        "older typed receipt refused":
            "reload of a half done job counts an older receipt with the typed or engine name",
        "station unnamed": "a refusal names the typed source station",
    }

    def test_agent_dimensions(self) -> None:
        """The first and fifth agent results contribute to clearance independently of length."""
        self.MUTATED = SOURCE / "GameCargo.lua"
        case = "live clearance takes the wider detour only above the road limit"
        self.MUTANT_CASES = {"swapped dimensions": case, "length as height": case}
        self.check_mutants(self.first_runtime(), (
            ("swapped dimensions", "local width, _, _, _, height =", "local height, _, _, _, width ="),
            ("length as height", "local width, _, _, _, height =", "local width, height, _, _, _ ="),
        ))


if __name__ == "__main__":
    unittest.main()
