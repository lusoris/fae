-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2
--
-- Author:fae
-- Name:fae GE-MCP autoload
-- Description: Arms the pinned GE-MCP poller each time a scene is opened
-- Icon:
-- Hide: yes
-- AlwaysLoaded: yes
--
-- tools/ge_mcp/editor.py install copies this file and the pinned upstream
-- poller (lua/ge_mcp_poller.lua, checked against tools/ge_mcp/pin.json)
-- into the editor's AppData scripts folder. The editor runs scripts marked
-- AlwaysLoaded when it starts, so nobody has to click Scripts > GE-MCP
-- Bridge.
--
-- This file arms nothing while it loads. Running the poller at that point,
-- before any scene exists, crashed GIANTS Editor 10.0.14 under Proton with
-- a null read (2026-11-30, see docs/adr/0001/adoption-check-2026-11-30.md).
-- It registers one scene-open listener instead; editor.py start passes the
-- scene on the command line, and the listener arms the poller once that
-- scene is open. A later open runs the poller again: it detaches its old
-- listener, clears the mailbox and keeps the update loop playing.
--
-- The editor loads AppData scripts before its own startup script, and that
-- script is what defines HookType and addEventListener. When they are not
-- there yet, this file watches new global assignments through a temporary
-- metatable on _G, registers the listener as soon as both exist, and then
-- removes the metatable again. It refuses to replace a metatable that
-- something else already set.

local FAE_GE_MCP_POLLER = "ge_mcp_poller.lua"

local function faeGeMcpPollerPath()
    local base = getAppDataPath()
    local last = string.sub(base, -1)
    if last ~= "/" and last ~= "\\" then
        base = base .. "/"
    end
    return base .. "scripts/" .. FAE_GE_MCP_POLLER
end

local function faeGeMcpArm(filepath)
    print("[fae] scene opened, arming the GE-MCP poller: " .. tostring(filepath))
    source(faeGeMcpPollerPath())
end

local function faeGeMcpHooksReady(globals)
    return rawget(globals, "HookType") ~= nil and rawget(globals, "addEventListener") ~= nil
end

local function faeGeMcpRegister()
    if rawget(_G, "__faeGeMcpOpenHandle") ~= nil then
        return
    end
    rawset(_G, "__faeGeMcpOpenHandle", addEventListener(HookType.ON_FILE_OPEN, faeGeMcpArm))
    print("[fae] GE-MCP autoload loaded: the poller arms when a scene opens")
end

local faeGeMcpWaiting = getmetatable(_G)

if faeGeMcpHooksReady(_G) then
    faeGeMcpRegister()
elseif type(faeGeMcpWaiting) == "table" and rawget(faeGeMcpWaiting, "__faeGeMcpWaiting") then
    print("[fae] GE-MCP autoload already waiting for the editor hooks")
elseif faeGeMcpWaiting ~= nil then
    print("[fae] _G already has a metatable: the GE-MCP poller is not armed")
else
    print("[fae] editor hooks not defined yet: waiting for them before arming the GE-MCP poller")
    setmetatable(_G, {
        __faeGeMcpWaiting = true,
        __newindex = function(globals, key, value)
            rawset(globals, key, value)
            if faeGeMcpHooksReady(globals) then
                setmetatable(globals, nil)
                faeGeMcpRegister()
            end
        end,
    })
end
