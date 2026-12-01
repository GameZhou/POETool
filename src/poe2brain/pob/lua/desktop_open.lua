#@ SimpleGraphic
-- SPDX-License-Identifier: GPL-3.0-only
-- Start the installed PoB2 UI with a named file, just as its build list does.
local source, file = arg[1], arg[2]
arg[1], arg[2] = nil, nil
SetWorkDir(source)
GetScriptPath = function() return source end

-- SimpleGraphic normally resolves modules relative to the entrypoint.
local load, pload = LoadModule, PLoadModule
local function modulePath(name)
    if name:match("^%a:[/\\]") or name:match("^[/\\]") then return name end
    return source .. "/" .. name
end
LoadModule = function(name, ...) return load(modulePath(name), ...) end
PLoadModule = function(name, ...) return pload(modulePath(name), ...) end
LoadModule("Launch")

local init = launch.OnInit
function launch:OnInit()
    init(self)
    if self.main and self.main.modes and self.main.modes.BUILD and not self.promptMsg then
        local filename = file:match("([^/]+)$")
        self.main:SetMode("BUILD", file, filename:sub(1, -5))
    end
end
