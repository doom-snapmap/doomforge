-- Load every pack entry in one realm. The publisher must see recipes added
-- after the first weapon, both local and salted, without a second hook.
package.path = "scripts/lib/?.lua"
local map,spec,t,held,node,count = nil,nil,0,nil,"idle",4
local hooks,meshes = {},{}
local function full(path) return "mods/test0001/"..path end
local function noop() return nil end
function decl(kind,path) return {name=function() return full(path) end} end
function now() return t end
owns,uses=noop,noop
on=setmetatable({},{__index=function(_,event)
    return function(k,f) hooks[event]=f or k end
end})
net={is_client=function() return false end}
game={time_scale=function() return 1 end,real_time=now,set_time_scale=function() return true end}
audio={play_at=noop}
render={set_environment=noop,stop_effect=noop,play_effect=noop,draw_beam=noop}
physics={angle_vectors=function() return 1 end,vec3=function() return 0 end,
         entities_near=function() return {} end,trace=noop}
package.loaded.hud={publish_weapon=function(recipes,provider)
    assert(not spec)
    map,spec=recipes,provider
end}
package.loaded.weapon={tractor_beam=function() return {find=noop,catch=noop} end}
local function yes() return true end
local p={exists=yes,alive=yes,is_player=yes,has_weapon=yes,hands_play_action=yes,
    weapon_muzzle_pos=noop,weapon_prop=noop,item=noop,bounds=noop,view_angles=yes,
    position=function() return 0 end,weapon_ammo=function() return count end,
    hands_state=function() return {node=node} end,
    active_weapon=function() return held end,
    weapon_magazine=function() return count,map[held].clip,103 end,
    weapon_set_submesh=function(_,name,visible,side)
        assert(side=="right")
        meshes[name]=visible
        return true
    end}
player={local_player=function() return p end}
for _,tile in ipairs(arg) do dofile("scripts/"..tile..".lua") end
assert(#arg==15 and spec.channel=="d3_wep" and not hooks.hud_paint)
local function packet(tile)
    local path="weapon/player/"..tile
    held=full(path)
    local entry=assert(map[held])
    assert(entry==map[path])
    local a=spec.state(p,held,entry)
    local ctx={player=p,weapon=held,recipe=entry,packet=a}
    assert(a.title==entry.title and a.icon==entry.icon)
    assert(spec.exclusive_cursor(ctx)==(entry.kind=="grabber"))
    spec.viewmodel(ctx)
    return a,ctx
end
local modes={melee="none",saw="none",soul="charge",artifact="charge",grabber="heat",grenade="pool"}
for _,tile in ipairs(arg) do
    local a,ctx=packet(tile)
    assert(a.mode==(modes[ctx.recipe.kind] or "magazine"))
    if a.mode=="magazine" then
        assert(a.clip==4 and a.clip_size==ctx.recipe.clip and a.reserve==103 and not a.reloading)
    elseif a.mode=="none" then assert(not a.count and not a.clip) end
end
local function input(tile,time,down)
    t,held=time,full("weapon/player/"..tile)
    hooks.before_player_input(p,{held=function(_,k) return down and k=="PRIMARY" end,
        pressed=noop,key_held=noop,clear_button=noop,set_button=noop})
    return packet(tile)
end
node,count="reload",13
local plasma,ctx=input("d3_plasmagun",1,false)
assert(plasma.reloading and plasma.reload_frac==0)
assert(meshes.surface_5 and meshes.surface_10 and meshes.surface_15 and meshes.surface_27)
plasma=input("d3_plasmagun",1+ctx.recipe.reload_seconds/2,false)
assert(math.abs(plasma.reload_frac-.5)<.0001)
node,count="idle",4
input("d3_plasmagun",3,false)
assert(not meshes.surface_5 and not meshes.surface_15 and meshes.surface_14 and meshes.surface_28)
input("d3_bfg",4,true)
local bfg=input("d3_bfg",5,true)
assert(bfg.aux.value==.5 and bfg.aux.count==3 and bfg.aux.max==4 and bfg.aux.state=="warn")
assert(meshes.surface_5 and meshes.surface_7)
bfg=input("d3_bfg",6.1,true)
assert(bfg.aux.value==1 and bfg.aux.state=="danger" and bfg.aux.count==4)
input("d3_handgrenade",7,true)
local frag=input("d3_handgrenade",8.5,true)
assert(frag.count==4 and frag.max==50 and frag.aux.value==.5 and frag.extra.grenade)
local cube=input("d3_soulcube",9,false)
assert(cube.extra.soulcube and cube.charges==0 and not cube.ready)
for i=1,5 do hooks.kill({monster_type=yes},{attacker=p}) end
cube=packet("d3_soulcube")
assert(cube.charges==5 and cube.ready and cube.progress==1 and cube.max_charges==5)
input("d3_grabber",11,true)
local grab,grab_ctx=input("d3_grabber",12.5,true)
assert(grab.heat==.5 and grab.extra.warning and not grab.overheated)
local cursor={height=480,anchor=function() return 320,240 end,
              image=function(_,x,y,w,h,mat,color) assert(x==304 and w==32 and color[1]==1) end}
spec.cursor(grab_ctx,cursor)
grab=input("d3_grabber",14,true)
assert(grab.overheated and grab.heat==1)
grab=input("d3_grabber",14.5,false)
assert(grab.heat==.5 and grab.cooldown_frac==.5)
local artifact=input("d3_artifact",16,false)
assert(artifact.extra.artifact and artifact.max_charges==3 and meshes.surface_5)
hooks.weapon_fire(p,held)
artifact=packet("d3_artifact")
assert(artifact.active and artifact.charges==2 and artifact.extra.active_tier==3)
assert(meshes.surface_3 and meshes.surface_4 and not meshes.surface_5)

-- A late join's first sample can be arbitrarily old. Only the next shot
-- starts a pulse and a lost HUD paint must not leave the cards visible.
local _,gun=input("d3_pistol",20,false)
net.is_client=yes
gun.packet.extra={shot=83}
spec.viewmodel(gun)
assert(not meshes.surface_2 and not meshes.surface_3)
gun.packet.extra.shot=84
spec.viewmodel(gun)
assert(meshes.surface_2 and meshes.surface_3)
t=20.2
spec.viewmodel(gun)
assert(not meshes.surface_2 and not meshes.surface_3)
meshes.surface_2=true
hooks.before_player_input(p,{held=noop,pressed=noop,key_held=noop,clear_button=noop,set_button=noop})
assert(not meshes.surface_2)
