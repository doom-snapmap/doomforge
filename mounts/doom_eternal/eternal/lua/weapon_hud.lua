-- SnapMap+ owns stock HUD visibility per mod. Weapons in one pack share its mask.
local owners = {}

local function hide_reticle(owner, hidden)
    if (owners[owner] or false) == hidden then return end
    if type(ui) ~= "table" or type(ui.hide_widget) ~= "function" then return end
    local was_hidden = next(owners) ~= nil
    owners[owner] = hidden or nil
    local is_hidden = next(owners) ~= nil
    if was_hidden ~= is_hidden then
        ui.hide_widget("reticle", is_hidden)
    end
end

return { hide_reticle = hide_reticle }
