package.path = "scripts/lib/?.lua"
local map,provider
package.loaded.hud={publish_weapon=function(m,spec)
    assert(not provider and spec.channel=="waw_wep")
    map,provider=m,spec
end}
on,weapon,net={},{},{}
function owns() end
function decl(_,path) return {name=function() return "mods/test0001/"..path end} end
local ply={
    hands_state=function() return {pending_action="reload"} end,
    weapon_magazine=function() return 0,32,90 end,
    weapon_state=function() return {heat=.94,overheated=true} end,
}
local gauges,guns=0,0
for _,tile in ipairs(arg) do dofile("scripts/"..tile..".lua") end
for _,tile in ipairs(arg) do
    local path="weapon/player/"..tile
    local entry=assert(map[path],tile)
    local packet=provider.state(ply,path,entry)
    assert(packet.title==entry.title and packet.icon==entry.hud_icon)
    assert(io.open("materials/"..packet.icon..".decl","r")):close()
    if entry.overheat then
        assert(packet.mode=="heat" and packet.heat==.94 and packet.overheated and not packet.clip)
        gauges=gauges+1
    else
        assert(packet.mode=="magazine" and packet.clip==0 and packet.clip_size==32 and packet.reserve==90)
        assert(packet.low and packet.empty and packet.reloading)
        guns=guns+1
    end
end
assert(gauges>0 and guns>0)
print(guns.." magazines, "..gauges.." heat gauges")
