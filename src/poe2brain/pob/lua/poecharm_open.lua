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
    local receipt = os.getenv("WORKSHOP_POB2_RECEIPT_HEX")
    if receipt and receipt:match("^%x+$") then
        receipt = receipt:gsub("..", function(pair) return string.char(tonumber(pair, 16)) end)
        local frame = launch.OnFrame
        function launch:OnFrame(...)
            frame(self, ...)
            local current = self.main and self.main.modes and self.main.modes.BUILD
            if self.main and self.main.mode == "BUILD" and current and current.dbFileName == file and current.calcsTab then
                local out = io.open(receipt, "wb")
                if out then
                    out:write(encoded)
                    out:close()
                    self.OnFrame = frame
                end
            end
        end
    end
end
