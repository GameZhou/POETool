-- SPDX-License-Identifier: GPL-3.0-only
local encoded = os.getenv("WORKSHOP_POB2_FILE_HEX")
if encoded and encoded:match("^%x+$") and #encoded % 2 == 0 then
    local file = encoded:gsub("..", function(pair) return string.char(tonumber(pair, 16)) end)
    -- The workshop manages this copy alongside its calculation engine.
    launch.CheckForUpdate = function() end
    local init = launch.OnInit
    function launch:OnInit()
        init(self)
        if self.main and self.main.modes and self.main.modes.BUILD and not self.promptMsg then
            if self.main.controls and self.main.controls.checkUpdate then
                self.main.controls.checkUpdate.shown = function() return false end
            end
            self.main:SetMode("BUILD", file, file:match("([^/]+)%.[xX][mM][lL]$"))
        end
    end
end
