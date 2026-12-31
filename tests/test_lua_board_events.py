# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Require the stream loopback to reject each planted board event defect in its named case."""

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
EVENTS = SOURCE / "BoardEvents.lua"

DEFECTS = (
    ("refresh not called", "Shared.refresh(shared)", "shared.revision",
     "tick only refreshes a joined board at the send interval"),
    ("mirror kept over a map change", "link.mirror = Shared.mirror()", "link.mirror = link.mirror or Shared.mirror()",
     "reset drops connections timers and the client mirror without registering again"),
    ("drop add", 'if payload[1] == "hello" then',
     'if payload[1] == "add" then return end if payload[1] == "hello" then',
     "a joined view waits for server snapshots through the full job lifecycle"),
    ("payload claimant", "Shared.apply(view.shared, peer.claimant, payload)",
     "Shared.apply(view.shared, payload[2], payload)",
     "VS08 two hellos and a claim race converge on the first connection"),
    ("hello optional", "if not peer then return answer(link, connection, BAD) end",
     'peer = peer or { claimant = "player:0" }', "a request before hello is refused"),
    ("one recipient", "sendParts(link, connection, peer, parts)\n        end",
     "sendParts(link, connection, peer, parts) break\n        end",
     "VS08 two hellos and a claim race converge on the first connection"),
    ("leave skipped", "Shared.leave(shared, peer.claimant)", "0",
     "a departed user releases only that connection's jobs and loses access"),
    ("no send limit", "link.elapsed < 1", "false", "tick batches two changes within a second"),
    ("wrong direction", "connection:getIsServer() ~= fromServer", "false",
     "wrong direction drops ask board and answer before dispatch"),
    ("no count limit", "count > limit", "count > 255", "oversized counts stop after the byte for each class"),
    ("forgot revision", "peer.revision = tonumber(parts[1][1])", "peer.revision = 0",
     "tick remembers the sent revision and sends a touch"),
    ("log flood", "if link.logged[connection] then return end", "",
     "bad input logs once per connection even before hello"),
    ("no reply method", "if not canSend(link, connection) then return end", "",
     "missing connection methods drop requests before applying them"),
    ("unbounded clients", "link.count >= MAX_CLIENTS", "false",
     "the sixty fifth connection waits for a slot and gets a fresh claimant"),
)


class BoardEventsSpecTest(lua_spec.LuaSpecCase):
    """Run on installed Lua 5.1 runtimes and require the first to reject all mutants."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "board_events_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Receipts.lua",
               SOURCE / "BoardSave.lua", SOURCE / "SharedBoard.lua", SOURCE / "BoardView.lua", EVENTS)
    MUTATED = EVENTS
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects
