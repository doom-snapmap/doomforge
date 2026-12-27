-- Exercise the emitted Lua entry points under deterministic server input.
-- Native collisions, rendering, net delivery and controller feel require a live pass.
local root = arg[1] .. "/"
package.path = root .. "lib/?.lua;" .. assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua"
local active, hooks, timers, sound, clock, blasts, lamp, targets = {}, {}, {}, {}, 0, 0, nil, {}
local function full(path) return "mods/test0001/" .. path end
function decl(_, path) return {name=function() return full(path) end} end
function owns(path) assert(type(path) == "string") end
function uses(path) assert(type(path) == "string") end
function now() return clock end
function after(t, fn) table.insert(timers, {clock+t, fn}) end
local function step(t)
    clock = t
    for i=#timers,1,-1 do
        if timers[i][1] <= t then table.remove(timers,i)[2]() end
    end
end
on = setmetatable({}, {__index=function(_, name)
    return function(key, f)
        if name == "map_end" or name == "tick" then
            local prev, fn = hooks[name], f or key
            hooks[name] = function(...) if prev then prev(...) end; fn(...) end
            return
        end
        assert(not hooks[name], "duplicate hook " .. name)
        hooks[name] = f or key
    end
end})
local function actor(hp)
    local a = {hp=hp, pos=0, rounds=4, actions={}, hits={}, speed=0}
    function a:weapon_prop(k) return self.props and self.props[k] end
    function a:definition() return self.def or "" end
    function a:incoming_projectiles() return self.incoming or {} end
    function a:active_weapon() return self.weapon end
    function a:has_weapon(path) return active[path] end
    function a:alive() return self.hp>0 end
    function a:exists() return not self.gone end
    function a:weapon_set_submesh(mesh, visible, slot)
        assert(slot == "right" and mesh:match("^surface_%d+$") and type(visible) == "boolean")
        self.cards = self.cards or {}
        self.cards[mesh] = visible
        return true
    end
    function a:weapon_state() return {spin_dps=self.speed} end
    function a:weapon_spin_impulse(v) self.speed = self.speed + v end
    function a:weapon_magazine() return self.rounds, 4, 16 end
    function a:hands_state() return {node=self.node or "idle", state="ready", weapon=self.weapon} end
    function a:weapon_ammo() return self.rounds end
    function a:set_weapon_ammo(n) self.rounds=n; return true end
    function a:item() return {owner=function() return self end} end
    function a:position() return self.pos end
    function a:distance(v) return math.abs(self.pos-v) end
    function a:bounds() return -2, 2 end
    function a:view_angle_to() return 0 end
    function a:view_angles() if self.weapon ~= full("weapon/player/d3_grabber") then return 0 end return self.angles end
    function a:weapon_muzzle_pos() return self.pos end
    function a:health() return self.hp end
    function a:max_health() return 100 end
    function a:set_health(v) self.hp = v end
    function a:hands_play_action(name) table.insert(self.actions, name); return true end
    function a:is_player() return self.human end
    function a:monster_type() if not self.human then return "monster" end end
    function a:set_gravity(g) self.gravity=g end
    function a:set_solid(v) self.solid=v end
    function a:velocity() return self.v or 20 end
    function a:set_velocity(v) self.v=v end
    function a:steer(point,speed) self.dest=point; self.speed=speed end
    function a:explode() self.exploded=true; hooks.projectile_explode(self) end
    function a:damage(path, p)
        assert(p and p:is_player())
        self.hits[path] = (self.hits[path] or 0)+1
        hooks.before_damage(self, {damage=full(path), attacker=p})
    end
    return a
end
local p = actor(40)
p.human = true
player = {local_player=function() return p end}
net = {is_client=function() return false end, is_multiplayer=function() return false end}
local hidden = {}
function native(path) return path end
ui = {
    hide_widget=function(k,v) hidden[k]=v; return true end,
    hud_material=function(mat) return full(mat) end,
    measure_text=function(s,opts) return #s*10*opts.scale,16*opts.scale end,
    hud_state=function()
        return {time_ms=clock*1000, stock_weapon={decl=p.weapon,slots={},wheel={open=false,wedges={}}},
                active_hud={theme="default",theme_salt="",crosshair="default"}}
    end
}
local function paint_hud(h)
    if hooks.hud_collect then
        h.salt,h.layers,h.quad = "test0001",{},function() end
        hooks.hud_collect(h.salt,function(layer)
            layer.salt=h.salt
            table.insert(h.layers,layer)
        end)
    end
    hooks.hud_paint(h)
end
physics = {angle_vectors=function() return 1 end, trace=function() return {fraction=1} end,
           entities_near=function() return targets end}
weapon = {radius_damage=function(_, path, owner) assert(path and owner==p); blasts=blasts+1 end}
audio = {play_at=function(name)
    local voice = {stop=function(self) self.done=true end, set_position=function() end}
    sound[name]=voice
    return voice
end}
render = {play_effect=function(name) lamp=actor(1); return lamp end,
          stop_effect=function(fx) fx.gone=true end, move_effect=function() end, draw_beam=function() end}

for i=2,#arg do
    local tile = arg[i]
    active["weapon/player/"..tile] = true
    assert(loadfile(root .. tile .. ".lua"))()
end
local function input(who, name, t, down, buttons)
    step(t)
    who.weapon = full("weapon/player/"..name)
    local cmd = buttons or {}
    cmd.PRIMARY=down
    local edges={PRIMARY=down, SPRINT=cmd.SPRINT, RELOAD=cmd.RELOAD}
    function cmd:key_held(key) return self.key == key end
    function cmd:pressed(key) return edges[key] end
    function cmd:held(key) return self[key] end
    function cmd:set_button(key) self[key]=true end
    function cmd:clear_button(key) self[key]=false end
    hooks.before_player_input(who,cmd)
    -- The publisher updates conditional viewmodel meshes during collection.
    if who==p and hooks.hud_collect then hooks.hud_collect("test0001",function() end) end
    return cmd.PRIMARY
end
local function fire(who) return hooks.weapon_fire(who, who.weapon, {}) end
local function has(tile) return active["weapon/player/"..tile] end
assert(input(p,"other",0,true) and fire(p)==nil)
local foe = actor(30)
foe.pos=300
targets={foe}
if has("d3_bfg") then
    assert(not input(p,"d3_bfg",1,true))
    assert(p.cards.surface_5 and p.cards.surface_6 and p.cards.surface_7)
    assert(not input(p,"d3_bfg",1.02,false))
    -- The native charge state must return to idle before launch can be sent.
    assert(not input(p,"d3_bfg",2.1,false))
    p.node="d3_fire_begin"
    assert(not input(p,"d3_bfg",2.11,false))
    p.node="idle"
    assert(input(p,"d3_bfg",2.12,false))
    assert(not input(p,"d3_bfg",2.13,false))
    assert(not p.cards.surface_5 and not p.cards.surface_6 and not p.cards.surface_7)
    assert(fire(p)==nil and p.rounds==2) -- two extra cells plus the native shot
    local q=actor(1)
    hooks.weapon_projectile(p,q,"bullets/d3_bfg")
    local hit={attacker=p,inflictor=q,damage=full("bullets/d3_bfg")}
    assert(hooks.before_damage(foe,hit)==3)
    hooks.tick(.35,2.48)
    assert(foe.hits["bullets/d3_bfg_beam"]==3)
    q:explode()
    assert(foe.hits["bullets/d3_bfg_burst"]==3)
    assert(not input(p,"d3_bfg",3,true))
    assert(not input(p,"d3_bfg",5.6,true))
    assert(p.rounds==0 and blasts==1)
    p.rounds=4
    input(p,"d3_bfg",6,false)
    input(p,"d3_bfg",7,true)
    assert(input(p,"other",8,true))
    input(p,"d3_bfg",9,false)
    assert(fire(p)==false and blasts==1 and p.rounds==4)
end
if has("d3_handgrenade") then
    p.rounds=50
    input(p,"d3_handgrenade",9.8,false)
    assert(p.rounds==5)
    input(p,"other",9.85,false)
    p.rounds=50
    input(p,"d3_handgrenade",9.9,false)
    assert(p.rounds==50)
    p.rounds=4
    input(p,"d3_handgrenade",10,true)
    assert(not input(p,"d3_handgrenade",10.1,false))
    assert(input(p,"d3_handgrenade",10.11,false))
    assert(fire(p)==nil)
    local q=actor(1)
    step(10.65)
    hooks.weapon_projectile(p,q,"bullets/d3_handgrenade")
    assert(q.gravity and q.gravity>1000 and q.v>20)
    step(12.9); assert(not q.exploded)
    step(13.01); assert(q.exploded)
    input(p,"d3_handgrenade",14,true)
    input(p,"d3_handgrenade",15,false)
    assert(not input(p,"d3_handgrenade",15.01,false))
    assert(p.actions[#p.actions]=="*/d3_throw")
    assert(fire(p)==nil)
    local prior=blasts
    input(p,"d3_handgrenade",16,true)
    input(p,"d3_handgrenade",19.1,true)
    assert(blasts==prior+1 and p.rounds==3)
end
if has("d3_soulcube") then
    local friend=actor(100)
    friend.human=true
    assert(not input(p,"d3_soulcube",21,true))
    for i=1,5 do hooks.kill(foe,{attacker=p}) end
    assert(sound.d3_soulcube_energize)
    assert(not input(friend,"d3_soulcube",22,true))
    assert(input(p,"d3_soulcube",23,true) and fire(p)==nil)
    assert(not input(p,"d3_soulcube",24,true))
    local q=actor(1)
    hooks.weapon_projectile(p,q,"bullets/d3_soulcube")
    hooks.tick(.1,24.1)
    assert(q.dest==foe.pos and q.speed>0)
    q.pos=foe.pos
    hooks.tick(.1,24.2); step(24.2)
    assert(q.dest==p.pos and p.hp==70)
    q.pos=p.pos
    hooks.tick(.1,24.3)
    assert(q.exploded)
end
if has("d3_chaingun") then
    assert(not input(p,"d3_chaingun",26,true))
    assert(not input(p,"d3_chaingun",26.3,true))
    assert(input(p,"d3_chaingun",26.41,true) and p.speed>500)
    input(p,"other",27,true)
    assert(sound.d3_player_chaingun_motorloop.done)
end
if has("d3_flashlight") then
    input(p,"d3_flashlight",28,false)
    assert(lamp and lamp:exists())
    input(p,"other",29,false)
    assert(not lamp:exists())
end
if has("d3_chainsaw") then
    input(p,"d3_chainsaw",30,true)
    assert(p.actions[#p.actions]=="*/d3_melee_start")
    input(p,"d3_chainsaw",31,false)
    assert(p.actions[#p.actions]=="*/d3_melee_end")
end
if has("d3_shotgun") then
    p.rounds=2
    input(p,"d3_shotgun",31.01,true)
    fire(p)
    assert(p.cards.surface_4 and p.cards.surface_5 and p.cards.surface_6)
    input(p,"d3_shotgun",31.22,false)
    assert(not p.cards.surface_4 and not p.cards.surface_5 and not p.cards.surface_6)
    local before=#p.actions
    local sprint={SPRINT=true,key="SHIFT",forward=30}
    input(p,"d3_shotgun",31.23,false,sprint)
    assert(sprint.SPRINT and #p.actions==before)
    local reload={SPRINT=true,key="R"}
    input(p,"d3_shotgun",31.24,false,reload)
    assert(not reload.SPRINT and p.actions[before+1]=="reload" and p.rounds==2)
    p.node="reloadinto"
    input(p,"d3_shotgun",31.3,false,{RELOAD=true})
    assert(#p.actions==before+1)
    input(p,"d3_shotgun",31.32,true)
    assert(p.actions[before+2]=="*/shoot" and p.rounds==2)
    before=before+1
    p.node="idle"
    p.rounds=0
    input(p,"d3_shotgun",31.4,false)
    input(p,"d3_shotgun",31.5,false)
    assert(#p.actions==before+2 and p.actions[before+2]=="reload" and p.rounds==0)
    p.rounds=4
end
if has("d3_plasmagun") then
    p.node="reload"
    input(p,"d3_plasmagun",32,false)
    assert(p.cards.surface_5 and p.cards.surface_10 and not p.cards.surface_12)
    p.node="idle"
    input(p,"d3_plasmagun",32.1,false)
    assert(not p.cards.surface_5 and not p.cards.surface_10)
end
for i=2,#arg do
    input(p,arg[i],32+i,false)
    local material = "hud_"..arg[i]
    if hooks.hud_collect then material=full(material) end
    local text, images, labels = {}, {}, {}
    local function noop() end
    local paint={width=1920,height=1080,rect=noop,outline=noop,line=noop,bar=noop,
        image=function(x,y,w,h,name) images[name]={x=x+w/2,y=y+h/2} end,
        text=function(x,y,s,opts)
            text[s]=true
            if opts.color[1] ~= 0 then
                labels[#labels+1]={value=s,x=x,y=y,scale=opts.scale,align=opts.align}
            end
        end}
    for _,size in ipairs({{1280,720},{1920,1080},{1920,1200},{2560,1080}}) do
        paint.width,paint.height=size[1],size[2]
        labels={}
        paint_hud(paint)
        local unit=paint.height/720
        local icon=assert(images[material])
        if hooks.hud_collect then
            local data = assert(paint.layers[1].weapon)
            local status = data.status_text or (data.mode=="charge" and data.ready and "READY")
            assert(text[status or data.title] and data.icon==material, arg[i])
            if data.mode=="magazine" then assert(text["4"] and text["/ 16"]) end
        else
            local title=assert(labels[1])
            if arg[i]=="d3_rocketlauncher" then assert(title.value=="Rocket Launcher") end
            local readouts=0
            for _,v in ipairs(labels) do
                if v.scale > .9*unit then
                    -- Allow the title a full line, its shadow, and a gutter.
                    assert(v.y >= title.y + 16*title.scale + 6*unit)
                    assert(v.align=="center" and v.x>icon.x)
                    assert(v.y >= icon.y - 8*unit and v.y <= icon.y - 3*unit)
                    readouts=readouts+1
                end
            end
            assert(readouts==(text["16"] and 2 or 1))
        end
        local sight=images.d3_crosshaircenter
        assert(sight.x==paint.width/2 and sight.y==paint.height/2)
    end
    assert(hidden.reticle and hidden.weaponinfo and images[material])
    local reserve = hooks.hud_collect and "/ 16" or "16"
    if text[reserve] then
        p.rounds=2
        local prior=#p.actions
        local keys={key="R",ALTFIRE=true,ZOOM=true}
        input(p,arg[i],32.02+i,false,keys)
        input(p,arg[i],32.03+i,false,{key="R"})
        assert(not keys.ALTFIRE and not keys.ZOOM and #p.actions==prior+1 and p.actions[#p.actions]=="reload")
        text={}
        p.node="reload"
        paint_hud(paint)
        assert(text["2"] and text[reserve] and not text["4"] and text.RELOADING)
        p.node="idle"
        p.rounds=4
    end
    assert(input(p,"other",32.1+i,true))
    paint_hud(paint)
    assert(not hidden.reticle and not hidden.weaponinfo)
end
-- Exercise the actual entry files in a second, client-side module scope.
-- The server must read translated buttons and never sample a remote keyboard.
if has("d3_pistol") then
    local peer = actor(100)
    peer.human, peer.rounds = true, 2
    input(peer,"d3_pistol",60,false,{key="R"})
    assert(#peer.actions==0)
    input(peer,"d3_pistol",60.1,false,{RELOAD=true})
    assert(peer.actions[1]=="reload")
end
hooks.map_end()
if has("d3_pistol") then
    hooks = {}
    package.loaded.hud, package.loaded.doom3_weapon = nil, nil
    local listeners = {}
    net.is_client = function() return true end
    net.on = function(channel,fn,opts)
        assert(opts.from=="host")
        listeners[channel] = fn
        return {remove=function() listeners[channel]=nil end}
    end
    for i=2,#arg do assert(loadfile(root .. arg[i] .. ".lua"))() end
    assert(not hooks.weapon_fire and not hooks.kill and hooks.before_player_input)
    p.rounds=2
    local r={key="R",SPRINT=true}
    input(p,"d3_pistol",61,false,r)
    assert(r.RELOAD and not r.SPRINT)
    local held={key="R"}
    input(p,"d3_pistol",61.01,false,held)
    assert(not held.RELOAD)
    local text={}
    local function noop() end
    local paint={width=1920,height=1080,rect=noop,outline=noop,line=noop,bar=noop,image=noop,
                 text=function(_,_,s) text[s]=true end}
    if hooks.hud_collect then
        listeners.d3_wep_state(1,{weapon=p.weapon,mode="magazine",clip=7,clip_size=12,reserve=23,reloading=true})
    else
        listeners.d3_hud_state(1,{weapon=p.weapon,loaded=7,capacity=12,reserve=23,reloading=true,extra={}})
    end
    paint_hud(paint)
    assert(text["7"] and text[hooks.hud_collect and "/ 23" or "23"] and not text["12"] and text.RELOADING)
    input(p,"other",62,false)
    paint_hud(paint)
    assert(not hidden.reticle and not hidden.weaponinfo)
    hooks.map_end()
end
print(string.format("%d entries loaded and switched. Scripted input, ownership and cleanup passed under simulated hooks.",#arg-1))
