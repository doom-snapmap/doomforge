-- Resurrection of Evil. The host owns capture, impact credit and powers.
local M = {}
local weapon_kit = require("weapon")
local held, thrown, powers, harvested, active = {}, {}, {}, {}, {}
local original_speed, environment

local function live(e)
    return e and e:exists() and e:alive()
end

local function stop(voice)
    if voice then voice:stop(30) end
end

local function view(p)
    local angles = p:view_angles()
    local forward = angles and physics.angle_vectors(angles)
    if not forward then return end
    local _, hi = p:bounds()
    local eye = p:position() + physics.vec3(0,0,hi and hi.z*.9 or 64)
    return eye, forward
end

-- d3xp/Weapon.cpp Event_LaunchProjectilesEllipse takes independent radii
-- and a shared spin. Redirect each actual round after native launch.
function M.pellet(p, q, r, s)
    local a = p:view_angles()
    if not a then return end
    local f,right,up = physics.angle_vectors(a)
    local inner = (s.pellet or 0) < r.center
    local x = math.sin(math.rad(inner and r.center_x or r.outer_x)*math.random())
    local y = math.sin(math.rad(inner and r.center_y or r.outer_y)*math.random())
    local spin = 2*math.pi*math.random()
    local dir = f + right*(x*math.cos(spin)) + up*(y*math.sin(spin))
    local v = q:velocity()
    if v then q:set_velocity(dir:normalized()*v:length()) end
    s.pellet = ((s.pellet or 0)+1)%r.count
end

local function catch_key(e)
    local d = (e:definition() or ""):lower()
    if d:find("mancubus") then return "damage_mancubusblast_catch" end
    if d:find("revenant") or d:find("rocket") then return "damage_revrocket_catch" end
    if d:find("cacodemon") then return "damage_cacodemon_fireball_catch" end
    if d:find("knight") or d:find("baron") then return "damage_fireball_hellknight_catch" end
    if d:find("invul") then return "damage_fireball_invul_catch" end
    if d:find("vulgar") then return "damage_vulgar_fireball_catch" end
    return "damage_impfireball_catch"
end

local function light_actor(e)
    local name = (e:definition() or ""):lower():gsub("[_%-]", "")
    for _,kind in ipairs({"forgotten","lostsoul","cherub","trite","tick","maggot"}) do
        if name:find(kind,1,true) then return true end
    end
    return false
end

local function dynamic(e)
    if e:is_pushable() then return true end
    local class = (e:class() or ""):lower()
    return (class:find("^idprop") or class:find("^idexplosive") or class:find("^iddynamicentity")
        or class:find("^idgoreentity") or (e:definition() or ""):lower():find("barrel"))
        and e:physics_body() and (e:mass() or 0)>0
end

local function controller(r)
    if not r.beam then
        r.beam = weapon_kit.tractor_beam({
            range=r.range, distance=r.hold, speed=r.throw, radius=r.radius,
            max_speed=r.max_speed, padding=r.trace, actor=light_actor, prop=dynamic,
            filter=function(e) return not thrown[e] end,
            round=function(e) return r.round.."/"..catch_key(e) end,
        })
    end
    return r.beam
end

local function impact(e,target,point)
    local h = thrown[e]
    if not h or target == h.owner or target == e then return end
    thrown[e] = nil
    if not live(h.owner) then return end
    local r = h.recipe
    if target and target:exists() then
        target:damage_hit({amount=h.damage, attacker=h.owner, from=point, dir=h.direction,
                           impulse=r.throw, falter=true})
    end
    if e:exists() and (h.kind=="actor" or h.explosive) then
        e:damage_hit({amount=math.max(h.damage,e:health() or 0), attacker=h.owner,
                      dir=h.direction, impulse=r.throw})
    end
end

function M.collision(e, hit)
    if thrown[e] then impact(e,hit.victim or hit.entity,hit.point or hit.pos or thrown[e].last) end
end

local function release(s, direction, t)
    local h = s.grip
    if not h then return end
    local e, r = h.entity, h.recipe
    s.grip, held[e] = nil,nil
    local launched = r.beam:release(h,direction)
    -- The new projectile owns both collision and damage. Only physical
    -- bodies need the swept impact check and scripted throw credit.
    if launched and not h.round then
        h.last, h.deadline, h.direction, h.time = h.point,t+2.5,direction,t
        thrown[e] = h
    end
    return launched
end

local function stop_active(s,t,fire)
    local a = active[s]
    if not a then return end
    active[s] = nil
    local r,p = a.recipe,a.owner
    stop(a.loop)
    stop(a.electro)
    if a.light then render.stop_effect(a.light) end
    if a.ball then render.stop_effect(a.ball) end
    s.open,s.warning,s.lock,s.recharge = nil,nil,nil,t+r.cooldown
    s.fired = not not fire
    if live(p) then
        a.sound(p,r.snd_stopfire)
        a.action(p,fire and "shoot" or "d3_close")
    end
end

local function burst(p,eye,f,r)
    local box = physics.vec3(r.trace,r.trace,r.trace)
    local hit = physics.trace_box(eye,eye+f*r.reach,box*(-1),box,{ignore=p})
    local from = p:weapon_muzzle_pos() or eye
    render.draw_beam(from,hit and hit.pos or eye+f*r.reach,
                     {decl="bfg_beam_arc",width=6,color={.35,.95,1,1}})
    if hit and hit.entity and hit.entity~=p and hit.entity:exists() then
        hit.entity:damage_hit({amount=r.shock,attacker=p,dir=f,from=eye,impulse=r.throw})
    end
end

local function light(fx,name,at,f)
    if not fx or not fx:exists() then return render.play_effect(name,at,f) end
    render.move_effect(fx,at,f)
    return fx
end

local function open(p,r,s,t,sound,action)
    local a = {owner=p,recipe=r,sound=sound,action=action,start=t,beep=1,idle=t+r.open_time}
    active[s],s.open = a,true
    a.opened = action(p,"d3_open")
    sound(p,r.snd_startfire)
    a.loop = sound(p,r.snd_fireloop,true)
    a.electro = sound(p,r.snd_electroloop,true)
    return a
end

local function sustain(a,t,beeps,at,holding)
    local p,r = a.owner,a.recipe
    if t >= a.idle then
        if a.action(p,"d3_idleopen") then a.idle=t+r.idle_time end
    elseif not a.opened then
        a.opened = a.action(p,"d3_open")
    end
    while a.beep<=beeps do
        a.sound(p,r.snd_warning)
        a.beep=a.beep+1
    end
    local from = p:weapon_muzzle_pos() or p:position()
    render.draw_beam(from,at,{decl="bfg_beam_arc",width=holding and 3 or 1.5,color={.1,.85,1,1}})
    if a.electro then a.electro:set_position(at) end
    if a.loop then a.loop:set_position(from) end
    return from
end

-- Client presentation follows the owner's private HUD state. No second
-- acquisition, physics writes, damage or per-frame network coordinates.
function M.present(p,r,s,t,info,sound,action)
    local a = active[s]
    if not info or not (info.searching or info.holding) then
        if a and a.holding then sound(p,info and info.fired and r.snd_release or r.snd_maindrop) end
        stop_active(s,t,info and info.fired)
        return
    end
    local eye,f = view(p)
    if not eye then return end
    a = a or open(p,r,s,t,sound,action)
    if info.holding and not a.holding then sound(p,r.snd_mainfire) end
    a.holding = info.holding
    local tip = eye+f*(a.holding and r.hold or r.range)
    local hit = physics.trace(eye,tip,{ignore=p})
    sustain(a,t,info.beeps or 0,hit and hit.pos or tip,a.holding)
end

local function grab(p,cmd,r,s,t,sound,action)
    local down = cmd:held("PRIMARY") and not cmd.inhibited
    cmd:clear_button("PRIMARY")
    if s.recharge and t < s.recharge then return end
    s.recharge = nil
    local eye, f = view(p)
    local a = active[s]
    if not eye or cmd.inhibited then
        release(s,nil,t)
        stop_active(s,t,false)
        s.lock=nil
        return
    end
    local beam = controller(r)
    if a and (not down or t-a.start >= r.limit) then
        local h = s.grip
        local launch = h and (t-a.start < r.limit or h.round)
        local direction = f
        if launch then
            local aim = physics.trace(eye,eye+f*r.range*16,{ignore=p})
            if aim and aim.pos and (aim.pos-h.point):dot(f)>0 then
                direction = (aim.pos-h.point):normalized()
            end
        end
        local fired = release(s,launch and direction or nil,t)
        if not h and not down then burst(p,eye,f,r) end
        if h then sound(p,fired and r.snd_release or r.snd_maindrop) end
        stop_active(s,t,fired or not down)
        return
    end
    if not s.grip then
        local target = beam:find(p,eye,f)
        if target and not s.lock then sound(p,r.snd_cangrab) end
        s.lock = target ~= nil
        if not down then return end
        a = a or open(p,r,s,t,sound,action)
        local h = beam:catch(p,target,t)
        if h then
            local e = h.entity
            h.recipe,h.damage = r,r.damage_impfireball_catch
            if not h.round then
                h.explosive = (e:definition() or ""):lower():find("barrel")
                    or (e:class() or ""):lower():find("explosive")
            end
            held[e],s.grip = h,h
            sound(p,r.snd_mainfire)
        end
    end
    local at
    if s.grip then
        at = beam:hold(s.grip,eye,f,t)
        if not at then
            release(s,nil,t)
            stop_active(s,t,false)
            return
        end
        if s.grip.round then a.ball=light(a.ball,r.light,at,f) end
    else
        local tip = eye+f*r.range
        local hit = physics.trace(eye,tip,{ignore=p})
        at = hit and hit.pos or tip
    end
    local beeps = 0
    while beeps<4 and t-a.start>=r["beep"..(beeps+1)] do beeps=beeps+1 end
    s.warning = beeps>0
    local from = sustain(a,t,beeps,at,s.grip)
    a.light = light(a.light,r.light,from,f)
end

local function end_power(p)
    local power = powers[p]
    if not power then return end
    powers[p]=nil
    stop(power.voice)
    if not next(powers) then
        if original_speed then game.set_time_scale(original_speed) end
        if environment then render.clear_environment() end
        original_speed, environment = nil,nil
        print("D3 Helltime restored scale=" .. tostring(game.time_scale()))
    end
    if live(p) then power.sound(p,power.recipe.snd_helltime_stop) end
end

local function settings(p,s,r)
    if s.charges ~= nil then return end
    local function setting(key,lo)
        local v = tonumber(p:weapon_prop(key,r.path)) or r[key]
        return math.max(lo,math.min(r.souls,math.floor(v)))
    end
    s.charges,s.tier = setting("starting_charges",0),setting("power_tier",1)
end

function M.harvest(p,e,r,s,sound,action)
    if not r or not live(p) or not p:is_player() or not p:has_weapon(r.path) or harvested[e] then return end
    settings(p,s,r)
    if s.charges >= r.souls then return end
    harvested[e] = true
    s.charges = s.charges+1
    sound(p,r.snd_chargewhisper)
    if s.active == r then action(p,"d3_absorb"); s.pose=nil end
    print("D3 Artifact absorbed soul charges=" .. s.charges)
end

function M.activate(p,s,r,sound)
    settings(p,s,r)
    if s.charges < 1 or powers[p] then return false end
    if not next(powers) then
        local scale = game.time_scale() or 1
        if not game.set_time_scale(r.scale) then return false end
        original_speed = scale
    end
    s.charges, s.pose = s.charges-1,nil
    local power = {recipe=r, tier=s.tier, sound=sound, expires=(game.real_time() or now())+r.duration}
    powers[p] = power
    if not environment then environment=render.set_environment(r.environment) end
    sound(p,r.snd_helltime_start)
    power.voice = sound(p,r.snd_helltime_loop,true)
    print("D3 Helltime tier="..s.tier.." charges="..s.charges.." scale="..tostring(game.time_scale()))
end

function M.input(p,cmd,r,s,t,sound,action)
    if r.kind == "grabber" then
        grab(p,cmd,r,s,t,sound,action)
    elseif r.kind == "artifact" then
        settings(p,s,r)
        if s.charges == 0 or powers[p] then cmd:clear_button("PRIMARY") end
        local pose = s.charges == 0 and "d3_idle_petrified"
        local node = (p:hands_state() or {}).node
        if pose and not cmd:held("PRIMARY") and node=="idle" and (s.pose ~= pose or t >= (s.repeat_at or 0)) then
            if action(p,pose) then s.pose,s.repeat_at = pose,t+.3 end
        end
        if s.charges < r.souls and t >= (s.search or 0) then
            s.search=t+.2
            for _,e in ipairs(physics.entities_near(p:position(),r.harvest)) do
                if e~=p and e:exists() and not harvested[e] and not e:is_player() then
                    local name=(e:definition() or ""):lower()
                    if name:find("corpse") or name:find("dead_body") or (e:monster_type() and not e:alive()) then
                        M.harvest(p,e,r,s,sound,action)
                        if s.charges >= r.souls then break end
                    end
                end
            end
        end
    end
end

function M.damage(target,hit,recipe)
    if held[hit.inflictor] or thrown[hit.inflictor] then return false end
    if powers[target] and powers[target].tier == 3 then return false end
    local power = powers[hit.attacker]
    if power and power.tier >= 2 then
        local melee = recipe and (recipe.kind=="melee" or recipe.kind=="saw")
        return (melee or (hit.damage or ""):lower():find("melee")) and 30 or 2
    end
end

function M.tick(t)
    for s,a in pairs(active) do
        if not live(a.owner) then M.clear(s) end
    end
    for e,h in pairs(thrown) do
        if not e:exists() or not e:position() or t>=h.deadline or not live(h.owner) then
            thrown[e]=nil
        else
            local at = e:position()+h.offset
            if h.kind=="actor" then
                local step = math.max(0,t-h.time)*h.recipe.throw
                if (at-h.last):dot(h.direction)<step then at=h.last+h.direction*step end
            end
            local hit = physics.trace_box(h.last,at,h.half*(-1),h.half,{ignore={e,h.owner}})
            h.last,h.time = at,t
            if hit and hit.fraction<1 then
                impact(e,hit.entity,hit.pos)
            elseif h.kind=="actor" and e:exists() then
                e:set_position(at-h.offset)
                e:set_velocity(h.direction*h.recipe.throw)
            end
        end
    end
    for p,power in pairs(powers) do
        if not live(p) or (game.real_time() or t) >= power.expires then end_power(p)
        elseif power.voice then power.voice:set_position(p:position()) end
    end
end

function M.move(p,cmd)
    local power=powers[p]
    if not power or not live(p) or cmd.inhibited then return end
    -- Apply the unscaled wish speed on the horizontal plane only.
    local f,r = cmd.forward or 0,cmd.right or 0
    if f==0 and r==0 then return end
    local angles,v=p:view_angles(),p:velocity()
    if not angles or not v then return end
    local ahead,right=physics.angle_vectors({pitch=0,yaw=angles.yaw,roll=0})
    local speed=power.recipe.walk * (power.tier>=2 and 1.7 or 1) / power.recipe.scale
    p:set_velocity((ahead*f + right*r):normalized()*speed + physics.vec3(0,0,v.z))
end

function M.clear(s)
    release(s,nil,now())
    stop_active(s,now(),false)
    s.lock,s.warning,s.pose,s.open=nil,nil,nil,nil
end

function M.dead(p)
    end_power(p)
    for e,h in pairs(thrown) do if h.owner==p then thrown[e]=nil end end
end

function M.reset()
    for s in pairs(active) do M.clear(s) end
    for p in pairs(powers) do end_power(p) end
    held,thrown,harvested = {},{},{}
end

function M.extra(p,s,data)
    data.charges,data.tier = s.charges,s.tier
    data.lock,data.warning,data.holding = s.lock,s.warning,s.grip~=nil
    data.searching = s.open and not s.grip or false
    data.beeps = active[s] and active[s].beep-1
    data.field_start = active[s] and active[s].start
    data.fired = s.fired
    data.power = powers[p] and powers[p].tier
    data.recharge = s.recharge and now()<s.recharge
    return data
end

return M
