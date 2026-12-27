-- Use independent copies of the SDK as the two mods would. Only the C
-- snapshot, drawing primitives, material resolution and network are mocked.
local sdk,waw = arg[1],arg[2]
package.path = "scripts/lib/?.lua;"..waw.."/?.lua"
local function noop() end
owns,uses,weapon = noop,noop,{}
local ray,m2 = "mods/q5sqh7e7/weapon/player/ray_gun","mods/q5sqh7e7/weapon/player/flamethrower"
local held,alive,remote = "stock",true,false
local ply = {
    active_weapon=function() return held end,
    alive=function() return alive end,
    hands_state=function() return {} end,
    weapon_state=function() return {heat=.85,overheated=true} end,
    weapon_magazine=function() if not remote then return 9,20,112 end end,
}
local current = ply
player = {all=function() return {ply} end, local_player=function() return current end}
local cfg = {theme="doom3_visor",theme_salt="etsulvql",crosshair="default"}
local t,scope = 0
function clock() return t / 1000 end
local hidden,images,strings = {},{},{}
function native(path) return {resolved=path} end
ui = {
    hide_widget=function(k,v) hidden[k]=v end,
    hud_state=function()
        return {time_ms=t,active_hud=cfg,vitals={health=100,armor=50,alive=alive,stamina=.8},
                stock_weapon={decl=held,uses_ammo=true,count=64,heat=0,slots={},wheel={open=true,wedges={}}}}
    end,
    hud_material=function(path) return "mods/"..scope.."/"..path end,
    measure_text=function(s,opts) return #s*12*opts.scale,16*opts.scale end,
}
local function realm(salt)
    scope=salt
    local realm = {salt=salt}
    on = {map_end=noop}
    for _,event in ipairs({"hud_collect","hud_paint","hud_event","tick"}) do
        on[event]=function(_,fn) realm[event]=fn end
    end
    package.loaded.hud=dofile(sdk)
    if salt=="etsulvql" then
        dofile("scripts/huds/doom3_visor.lua")
    else
        local w = dofile(waw.."/weapon.lua")
        w.register("weapon/player/ray_gun",{title="Ray Gun",hud_icon="ray",warning=.33})
        w.register("weapon/player/flamethrower",{title="M2",hud_icon="flame",warning=0,overheat=true})
    end
    return realm
end
local sent,receive = {},nil
net = {
    is_client=function() return remote end,
    is_multiplayer=function() return true end,
    send=function(p,channel,data,owner)
        assert(p==ply and owner==p and channel=="waw_wep_state")
        sent[#sent+1]=data
        return #sent>1
    end,
    on=function(channel,fn,opts)
        if channel=="waw_wep_state" then assert(opts.from=="host") receive=fn end
    end,
}
local visor,gun = realm("etsulvql"),realm("q5sqh7e7")
local function paint(ms)
    t,images,strings=ms,{},{}
    local h={width=2560,height=1080,salt=visor.salt,layers={},quad=noop,line=noop,rect=noop,
        outline=noop,bar=noop,image_rot=noop,
        image=function(x,y,w,h,mat)
            if type(mat)=="table" then images[mat.resolved]=true end
            if mat=="d3_crosshaircenter" then assert(x+w/2==1280 and y+h/2==540 and w==72) end
        end,
        text=function(_,_,s) strings[s]=true end}
    for _,item in ipairs({gun,visor}) do
        scope=item.salt
        item.hud_collect(scope,function(row)
            row.salt=scope
            h.layers[#h.layers+1]=row
        end)
    end
    visor.hud_paint(h)
    assert(hidden.weaponinfo and hidden.reticle and not hidden.weapon_sel)
end
paint(0)
assert(strings["64"])
held=ray
paint(250)
assert(strings["9"] and strings["112"] and images["mods/q5sqh7e7/ray"])
held=m2
paint(500)
assert(strings.OVER and strings["85"] and images["mods/q5sqh7e7/flame"])

-- Fail a send, retry, suppress unchanged records, clear on holster and
-- death. A client receiving the packet cannot query the host magazine.
current,scope,held={},gun.salt,ray
gun.tick() gun.tick() gun.tick()
assert(#sent==2 and sent[2].clip==9)
held="other"
gun.tick()
assert(#sent==3 and next(sent[3])==nil)
held=ray
gun.tick()
alive=false
gun.tick()
assert(#sent==5 and next(sent[5])==nil)
current,alive,remote=ply,true,true
gun=realm("q5sqh7e7")
receive(1,sent[4],{})
paint(700)
assert(strings["64"] and not strings["112"])
receive(1,sent[4],ply)
paint(750)
assert(strings["9"] and strings["112"] and images["mods/q5sqh7e7/ray"])
ply.weapon_magazine=function() return 8,20,112 end
paint(766)
assert(strings["8"] and strings["112"])
ply.weapon_magazine=function() end
receive(1,sent[5],ply)
paint(800)
assert(strings["64"] and not strings["112"])
