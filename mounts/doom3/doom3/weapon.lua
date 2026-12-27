-- Retail weapon scripts supply the timing. idHands owns playback, shots and magazines.
-- Each generated scripts/<tile>.lua calls owns for its weapon, Toybox row
-- and pickup before requiring this library. No global support entry runs.
local hud = require("hud")
local M = {}
local recipes, rounds, damage, players, flights = {}, {}, {}, {}, {}
local cube, artifact, roe, magazine_hud
local publishing = type(hud.publish_weapon) == "function"
local function state(p)
    if not players[p] then players[p] = {kills=0} end
    return players[p]
end

local function clear_active(s)
    if roe then roe.clear(s) end
    if s.lamp then render.stop_effect(s.lamp) end
    if s.hum then s.hum:stop(30) end
    if s.motor then s.motor:stop(30) end
    s.flash, s.raw_r, s.reload = nil, nil, nil
    s.card_recipe, s.received_shot, s.charging = nil, nil, nil
    s.active, s.lamp, s.hum, s.motor, s.started, s.locked, s.pending = nil, nil, nil, nil, nil, nil, nil
    s.speed, s.time, s.next_spin, s.last_clip = 0, nil, nil, nil
    s.reload_node, s.reload_start = nil, nil
end

local function local_sound(p, name, loop)
    if p and name and p == player.local_player() then
        return audio.play_at(name, p:position(), {looping=loop or false})
    end
end

local function action(p, name)
    if p == player.local_player() then
        -- Schedule the native idle edge after the entry blend. Holding the
        -- last frame prevents firing, pickup changes and holstering.
        local hold = name == "d3_throw_start" or name == "d3_fire_begin"
                  or name == "d3_open" or name == "d3_idleopen"
        return p:hands_play_action("*/" .. name, {return_to_idle=not hold})
    end
end

local function alive(e)
    return e and e:exists() and e:alive()
end

local function demon(e)
    return alive(e) and not e:is_player() and e:monster_type() ~= nil
end

local function center(e)
    -- idClipModel.bounds is local to the entity.
    local lo, hi = e:bounds()
    if lo and hi then return e:position() + (lo + hi) * 0.5 end
    return e:position()
end

local function visible(src, pos, target)
    local hit = physics.trace(pos, center(target), {ignore=src})
    return not hit or hit.entity == target or hit.fraction == 1
end

local function lamp(p, r, s)
    local pos = p:weapon_muzzle_pos()
    local angles = p:view_angles()
    if not pos or not angles then return end
    local aim = physics.angle_vectors(angles)
    local hit = physics.trace(pos, pos + aim * r.distance, {ignore=p})
    local at = hit and hit.pos and hit.pos - aim * 12 or pos + aim * r.distance
    if not s.lamp or not s.lamp:exists() then
        s.lamp = render.play_effect(r.lamp, at, aim)
    else
        render.move_effect(s.lamp, at, aim)
    end
end

local function spin(p, cmd, r, s, t)
    local held = cmd:held("PRIMARY") and not cmd:held("RELOAD") and (p:weapon_ammo() or 0) > 0
    local dt = t - (s.time or t)
    s.time = t
    if held and not s.started then
        s.started = t
        action(p, "d3_windup")
    elseif not held and s.started then
        s.started = nil
        if s.motor then s.motor:stop(40); s.motor = nil end
        action(p, "d3_winddown")
    end
    s.speed = math.max(0, math.min(1, s.speed + dt * (held and 1/r.up or -1/r.down)))
    if held then
        local w = p:weapon_state()
        p:weapon_spin_impulse(math.max(0, s.speed * r.rpm_dps - (w and w.spin_dps or 0)))
        if s.speed < 1 then
            cmd:clear_button("PRIMARY")
        elseif not s.motor then
            s.motor = local_sound(p, r.snd_spin, true)
        end
    end
    if s.motor then s.motor:set_position(p:position()) end
end

local function charge(p, cmd, r, s, t)
    local held = cmd:held("PRIMARY")
    local bfg = r.kind == "bfg"
    if s.pending then
        cmd:clear_button("PRIMARY")
        local h = p:hands_state()
        if not s.pending.sent and h and h.node == "idle" then
            s.pending.sent = true
            if bfg or s.pending.age < r.quick or not action(p, "d3_throw") then cmd:set_button("PRIMARY") end
        end
        return
    end
    if s.locked then
        if not held then s.locked = nil end
        cmd:clear_button("PRIMARY")
        return
    end
    if held and not s.started and not s.pending and (p:weapon_ammo() or 0) > 0 then
        s.started = t
        action(p, bfg and "d3_fire_begin" or "d3_throw_start")
    end
    if not s.started then return end
    cmd:clear_button("PRIMARY")
    local age = t - s.started
    if age >= r.fuse + (r.grace or 0) then
        s.started, s.locked = nil, true
        p:set_weapon_ammo(bfg and 0 or math.max(0, (p:weapon_ammo() or 0) - 1))
        action(p, "idle")
        local_sound(p, r.snd_explode)
        weapon.radius_damage(p, r.round .. (bfg and "_overload" or "_inhand"), p)
    elseif not held and age >= r.minimum then
        s.pending = {age=age, released=t}
        s.started = nil
        action(p, "idle")
    end
end

-- Translate the local bindset before the command goes over the wire. The
-- server sees the remote player's translated buttons, never the host keyboard.
local function magazine(p, cmd, s)
    local local_input = p == player.local_player()
    local requested = cmd:pressed("RELOAD")
    if local_input then
        local shift = cmd:key_held("SHIFT") or cmd:held("WALK")
        local raw = cmd:key_held("R")
        requested = requested or (not shift and cmd:pressed("SPRINT")) or (raw and not s.raw_r)
        s.raw_r = raw
        local moving = (cmd.forward or 0) ~= 0 or (cmd.right or 0) ~= 0
        if cmd:held("WALK") then cmd:clear_button("WALK") end
        if shift and moving and not requested and not cmd:held("PRIMARY") then
            cmd:set_button("SPRINT")
        else
            cmd:clear_button("SPRINT")
        end
    end
    if not s.active.clip or cmd.inhibited or cmd:held("MELEE") then
        s.reload = nil
        return
    end
    local n, cap, reserve = p:weapon_magazine()
    if not n then
        if requested and net.is_client() then cmd:set_button("RELOAD") end
        return
    end
    local empty = n == 0 and (s.last_clip ~= 0 or cmd:pressed("PRIMARY"))
    s.last_clip = n
    local h = p:hands_state()
    -- A pending reloadout path can consume an entire trigger tap before
    -- fireBreaksReload is evaluated. Take the direct shell-loop -> shoot
    -- edge. The authored event still fires and spends the round.
    if s.active.segmented and n > 0 and cmd:pressed("PRIMARY") and h
       and (h.node == "reloadinto" or h.node == "reload") then
        p:hands_play_action("*/shoot", {interrupt_path=2, interrupt_blend=1, return_to_idle=true})
    end
    if n >= cap or reserve <= 0 or s.pending or (s.active.kind == "bfg" and s.started)
       or (h and (h.pending_action == "reload" or (h.node or ""):match("^reload")
                  or (h.state or ""):match("^reloading"))) then
        s.reload = nil
        return
    end
    if empty or requested then s.reload = true end
    if not s.reload then return end
    cmd:clear_button("SPRINT")
    if net.is_client() then cmd:set_button("RELOAD") end
    if not h or (h.weapon and recipes[h.weapon] ~= s.active) then return end
    if p:hands_play_action("reload") then
        s.reload = nil
        cmd:clear_button("PRIMARY")
    end
end

local function update_cards(p, r, s, t)
    if not r.cards or p ~= player.local_player() then return end
    local sustained = (r.kind == "bfg" and (s.started ~= nil or s.charging))
        or (r.kind == "plasma" and (p:hands_state() or {}).node == "reload")
    for mesh, seconds in pairs(r.cards) do
        local visible = (seconds > 0 and s.flash ~= nil and t >= s.flash and t < s.flash + seconds)
            or (seconds == 0 and sustained)
        p:weapon_set_submesh(mesh, visible, "right")
    end
end

local function input(p, cmd)
    local r = alive(p) and recipes[p:active_weapon()] or nil
    local s = players[p]
    if s and s.active and s.active ~= r then clear_active(s) end
    if roe and not net.is_client() then roe.move(p,cmd) end
    if not r then return end
    s = state(p)
    -- SnapMap initializes a noAmmoCache pool to maxCount. Apply the
    -- pickup quantity once per newly carried item. Keep refills and
    -- partially spent weapons across holsters.
    if r.pool_grant and not net.is_client() and (not s.pool or not s.pool:owner()) then
        local item = p:item(p:active_weapon())
        local amount = p:weapon_ammo()
        if item and amount and amount > 0 and
           (amount ~= r.pool_max or p:set_weapon_ammo(r.pool_grant, "clip")) then
            s.pool = item
        end
    end
    if not s.active then
        s.active, s.speed = r, 0
        s.hum = local_sound(p, r.snd_hum, true)
    end
    if s.hum then s.hum:set_position(p:position()) end
    -- The inherited rifle has no source-equivalent secondary action.
    cmd:clear_button("ALTFIRE")
    cmd:clear_button("ZOOM")
    magazine(p, cmd, s)
    if net.is_client() then
        if r.kind == "grabber" and not publishing then
            local state = magazine_hud.remote
            roe.present(p,r,s,now(),state and state.weapon==p:active_weapon() and state.extra,local_sound,action)
        end
        update_cards(p, r, s, now())
        return
    end
    if r.expansion then roe.input(p,cmd,r,s,now(),local_sound,action) end
    if r.lamp then lamp(p, r, s) end
    local t = now()
    if s.pending and t - s.pending.released > 1.5 then s.pending = nil end
    if r.kind == "rotary" then
        spin(p, cmd, r, s, t)
    elseif r.kind == "grenade" or r.kind == "bfg" then
        charge(p, cmd, r, s, t)
    elseif r.kind == "soul" then
        if s.kills < r.souls then cmd:clear_button("PRIMARY") end
        if not s.next_spin or t >= s.next_spin then
            if s.next_spin and not cmd:held("PRIMARY") then action(p, "d3_spin") end
            s.next_spin = t + (8 + math.random() * 8) * r.idle
        end
    elseif r.kind == "saw" then
        if cmd:held("PRIMARY") and not s.started then
            s.started = t
            local_sound(p, r.snd_startattack)
            action(p, "d3_melee_start")
        elseif not cmd:held("PRIMARY") and s.started then
            s.started = nil
            action(p, "d3_melee_end")
        end
    end
    update_cards(p, r, s, t)
end

local function staged(r, clip, age)
    return math.min(clip, r.max_power, math.floor(math.min(1, age/r.fuse) * r.max_power) + 1)
end

local function fire(p, name)
    local r = recipes[name]
    if not r then return end
    local s = state(p)
    local clip = p:weapon_ammo() or 0
    if r.kind == "grabber" then return false end
    if r.kind == "artifact" then
        return roe.activate(p,s,r,local_sound)
    elseif r.shells then
        if clip < r.shells then return false end
        s.pellet = 0
    elseif r.kind == "soul" then
        if s.kills < r.souls then return false end
        s.kills = 0
    elseif r.kind == "bfg" or r.kind == "grenade" then
        if not s.pending then return false end
        local shot = s.pending
        s.pending = nil
        -- idWeapon::Event_LaunchProjectiles truncates power, adds one and caps at the clip.
        if r.kind == "bfg" then
            local power = staged(r, clip, shot.age)
            if power < 1 then return false end
            if power > 1 then p:set_weapon_ammo(clip - power + 1, "clip") end
            shot.power = power
        end
        s[r.tile] = shot
    end
    if r.cards then
        s.shot = ((s.shot or 0) + 1) % 65536
        s.flash = now()
        update_cards(p, r, s, s.flash)
    end
    if clip == r.warning + 1 then local_sound(p, r.snd_lowammo) end
end

local function seek(p, q, r)
    -- entities_near is distance ordered, so retain the nearest visible
    -- demon if the player's angle event is unavailable during launch.
    local pos = q:position()
    local target, best = nil, math.huge
    for _, e in ipairs(physics.entities_near(pos, r.range)) do
        if demon(e) and (visible(q, pos, e) or visible(p, center(p), e)) then
            local angle = p:view_angle_to(e, true)
            if not target or (angle and angle < best) then
                target, best = e, angle or math.huge
            end
        end
    end
    return target
end

local function launched(p, q, name)
    local r = rounds[name]
    if not r or not q:exists() then return end
    local s = state(p)
    local shot = s[r.tile]
    s[r.tile] = nil
    local t = now()
    if r.shells then
        roe.pellet(p,q,r,s)
    elseif r.kind == "grenade" and shot then
        local power = math.min(r.max_power, r.min_power + shot.age)
        q:set_gravity(r.gravity)
        local velocity = q:velocity()
        if velocity then q:set_velocity(velocity * (power / r.min_power)) end
        after(math.max(0, r.fuse - shot.age - (t - shot.released)), function()
            if q:exists() then q:explode() end
        end)
    elseif r.kind == "bfg" then
        local list = {}
        local pos = q:position()
        for _, e in ipairs(physics.entities_near(pos, r.radius)) do
            if demon(e) and visible(q, pos, e) then list[#list+1] = e end
        end
        flights[q] = {p=p, r=r, targets=list, power=shot and shot.power or 1, pulse=t + .333,
                      pos=pos,
                      deadline=t + r.life - (shot and shot.age or 0)}
    elseif r.kind == "soul" then
        local target = seek(p, q, r)
        local velocity = q:velocity()
        q:set_solid(false)
        flights[q] = {p=p, r=r, target=target, start=t,
                      miss=velocity and q:position() + velocity * (r.miss / r.start)}
    end
end

local function soul(q, f, t)
    local r = f.r
    local dest = f.returning and center(f.p) or (alive(f.target) and center(f.target) or f.miss)
    if not dest or (q:distance(dest) or math.huge) < r.contact then
        if f.returning then
            flights[q] = nil
            local_sound(f.p, r.snd_return)
            q:explode()
            return
        end
        if demon(f.target) then f.target:damage(r.round, f.p, q:position()) end
        f.returning = true
        dest = center(f.p)
    end
    -- idSoulCubeMissile::Think uses the sum of the two velocities during acceleration.
    local speed = r.start + (r.start + r.finish) * math.min(1, (t - f.start) / r.accel)
    q:steer(dest, f.returning and .65 * speed or speed)
end

local function beams(q, f, final, pulse)
    local pos = q:exists() and q:position() or f.pos
    f.pos = pos
    for _, e in ipairs(f.targets) do
        if demon(e) and visible(q, pos, e) then
            render.draw_beam(pos, center(e), {decl="bfg_beam_arc", width=f.r.beam_width})
            if pulse then
                for _ = 1, f.power do e:damage(f.r.round .. (final and "_burst" or "_beam"), f.p, pos) end
            end
        end
    end
end

local function tick(_, t)
    if roe then roe.tick(t) end
    for q, f in pairs(flights) do
        if not q:exists() or not alive(f.p) then
            flights[q] = nil
        elseif f.targets then
            if t >= f.deadline then
                f.deadline = math.huge
                q:explode()
            else
                beams(q, f, false, t >= f.pulse)
                if t >= f.pulse then f.pulse = t + .333 end
            end
        else
            soul(q, f, t)
        end
    end
end

local function before_damage(target, hit)
    local r = damage[hit.damage]
    local scale = roe and roe.damage(target,hit,r)
    if scale == false or not r then return scale end
    if r.kind == "bfg" then
        local f = flights[hit.inflictor]
        local s = players[hit.attacker]
        return (scale or 1) * (f and f.power or (s and s[r.tile] and s[r.tile].power) or 1)
    elseif r.kind == "soul" and demon(target) and alive(hit.attacker) then
        local p, health = hit.attacker, target:health()
        after(0, function()
            if alive(p) then
                p:set_health(math.min(p:max_health(), p:health() + health))
            end
        end)
    end
    return scale
end

local function kill(e, info)
    local s = players[e]
    if s then clear_active(s); players[e] = nil end
    if roe then roe.dead(e) end
    local p = info and info.attacker
    if artifact and alive(p) and p:is_player() and e:monster_type() then
        roe.harvest(p,e,artifact,state(p),local_sound,action)
    end
    if cube and alive(p) and p:is_player() and e:monster_type() and p:has_weapon(cube.path) then
        local counter = state(p)
        if counter.kills < cube.souls then
            counter.kills = counter.kills + 1
            if counter.kills == cube.souls then
                if p == player.local_player() then local_sound(p, cube.snd_ready)
                else net.send(p, "d3_ready", true) end
            end
        end
    end
end

-- Read the same hands node and clip timing as the weapon. For segmented
-- reloads the loop starts again at each insertion, without an extra timer.
local function reload_state(p, r, s, t)
    local h = p:hands_state() or {}
    local node = (h.node or ""):match("^reload%w*")
    if not node and h.pending_action ~= "reload" and not (h.state or ""):match("^reloading") then
        s.reload_node = nil
        return false, 0
    end
    if node ~= s.reload_node then s.reload_node, s.reload_start = node, t end
    if not node then return true, 0 end
    local duration = r[node .. "_seconds"] or r.reload_seconds
    if not duration or duration <= 0 then return true, 0 end
    local progress = (t - s.reload_start) / duration
    if node == "reload" and r.segmented then progress = progress % 1 end
    return true, math.min(1, math.max(0, progress))
end

local function telemetry(p, decl_name, r)
    local s, t = state(p), now()
    local kind = r.kind
    local data = {mode="none", title=r.title, icon=r.icon}
    if kind == "soul" then
        data.mode, data.charges, data.max_charges = "charge", s.kills, r.souls
        data.progress, data.ready = s.kills / r.souls, s.kills >= r.souls
        data.extra = {soulcube=true}
    elseif kind == "artifact" then
        local info = roe.extra(p,s,{})
        local charges, tier = info.charges or r.starting_charges, info.power or 0
        data.mode, data.charges, data.max_charges = "charge", charges, r.souls
        data.progress, data.active, data.ready = charges/r.souls, tier > 0, charges > 0 and tier == 0
        data.extra = {artifact=true, active_tier=tier, tier=info.tier or r.power_tier}
    elseif kind == "grabber" then
        local info = roe.extra(p,s,{})
        local remaining = info.recharge and math.max(0, s.recharge-t)/r.cooldown or 0
        local heat = info.field_start and (t-info.field_start)/r.limit or remaining
        data.mode, data.heat = "heat", math.max(0, math.min(1, heat))
        data.overheated, data.ready = not not info.recharge, not info.recharge
        data.cooldown_frac = info.recharge and 1-remaining or 0
        data.status_text = info.warning and "WARNING" or info.holding and "HOLDING"
            or info.recharge and "COOLING" or info.lock and "LOCK" or info.searching and "SEARCHING" or "READY"
        data.extra = {warning=info.warning, lock=info.lock, holding=info.holding, searching=info.searching,
                      beeps=info.beeps, fired=info.fired}
    elseif kind == "grenade" then
        data.mode, data.count, data.max = "pool", p:weapon_ammo() or 0, r.pool_max
        data.extra = {grenade=true}
        if s.started and s.active == r then
            data.aux = {kind="meter", value=math.max(0, 1-(t-s.started)/r.fuse), state="warn"}
        end
    elseif r.clip then
        local clip, size, reserve = p:weapon_magazine()
        if clip == nil then return end
        data.mode, data.clip, data.clip_size = "magazine", clip, size or r.clip
        data.reserve, data.reserve_max = reserve, r.reserve_max
        data.reloading, data.reload_frac = reload_state(p, r, s, t)
        data.low, data.empty = clip <= r.warning, clip == 0
        if kind == "bfg" and s.started and s.active == r then
            local age = math.max(0, t-s.started)
            data.aux = {kind="meter", value=math.min(1, age/r.fuse),
                        state=age >= r.fuse and "danger" or "warn",
                        count=staged(r,clip,age), max=r.max_power}
        end
        if r.cards then
            data.extra = {shot=s.shot or 0, charging=kind=="bfg" and s.active==r and s.started~=nil}
        end
    end
    return data
end

local function context(ctx)
    -- publish_weapon supplies the host snapshot in packet. The legacy
    -- weapon_hud callback carries the same fields directly on ctx.
    local data = ctx.packet or ctx
    return ctx.recipe, data, data.extra or {}
end

local function viewmodel(ctx)
    local r, data, info = context(ctx)
    local loaded = data.clip or ctx.loaded
    local p = ctx.player
    if r.cards then
        local s, t = state(p), now()
        if net.is_client() then
            -- Each peer starts its own clock. A join or equip snapshot only
            -- establishes a baseline. Repeated samples never extend a pulse.
            if s.card_recipe ~= r then
                s.card_recipe, s.received_shot, s.flash = r, nil, nil
            end
            if ctx.shot_time then
                s.flash = ctx.shot_time
            elseif info.shot and s.received_shot and info.shot ~= s.received_shot then
                s.flash = t
            end
            s.received_shot = info.shot or s.received_shot
            s.charging = info.charging == true
        end
        update_cards(p, r, s, t)
    end
    if r.kind == "grabber" and publishing and net.is_client() then
        roe.present(p,r,state(p),now(),info,local_sound,action)
    end
    if r.overlay then
        local count = math.min(data.charges or info.charges or 0, info.tier or 0)
        for i=1,3 do p:weapon_set_submesh("surface_"..(r.overlay+i-1),i<=count,"right") end
    end
    if r.digits then
        if loaded == nil and p.weapon_magazine then loaded = p:weapon_magazine() end
        -- Each hands transition can reset the whole mask, even at the same count.
        for i=0,19 do
            local digit = loaded and (i < 10 and math.floor(loaded/10)%10 or loaded%10)
            p:weapon_set_submesh("surface_" .. (r.digits+i), i%10 == digit, "right")
        end
    end
end

local amber, red = {1,.60,0,1}, {1,.21,.12,1}
local function cursor(ctx,c)
    local r, _, info = context(ctx)
    local x,y = c:anchor("center")
    local half = (c.height or 720)/30
    for _,layer in ipairs(r.cursor) do
        local tint = info.warning and red or info.lock and amber or layer[2]
        c:image(x-half,y-half,2*half,2*half,layer[1],tint)
    end
end

-- Older SDKs only understand weapon_hud's magazine snapshot.
local function legacy_display(ctx,c)
    viewmodel(ctx)
    local r, info = ctx.recipe, ctx.extra
    local x,y = c:anchor("bottom_right",-253,-99)
    local color = {.7,1,.91,1}
    c:text(x,y,r.title,{scale=.62,color=color})
    c:image(x,y+21,77,28,r.icon,color)
    local value = ctx.loaded or 0
    if r.kind == "artifact" or r.kind == "soul" then
        value = (info.charges or info.kills or 0) .. " / " .. r.souls
    elseif not r.clip and r.kind ~= "grenade" then
        value = r.kind == "grabber" and "IPL" or "UAC"
    end
    c:text(x+113,y+31,value,{scale=1.65,color=color,align="center"})
    if r.clip then c:text(x+181,y+28,ctx.reserve or 0,{scale=.96,color=color,align="center"}) end
    if ctx.reloading then c:text(x,y+53,"RELOADING",{scale=.55,color=amber}) end
end

local function full(kind, name)
    return decl(kind, name):name() or name
end

function M.register(r)
    local first = next(recipes) == nil
    recipes[r.path], recipes[full("weapon", r.path)] = r, r
    rounds[r.round], rounds[full("projectile", r.round)] = r, r
    damage[r.round], damage[full("damage", r.round)] = r, r
    if r.kind == "bfg" then
        local splash = r.round .. "_splash"
        damage[splash], damage[full("damage", splash)] = r, r
    elseif r.kind == "soul" then cube = r end
    if r.kind == "artifact" then artifact = r end
    if r.expansion and not roe then
        roe = r.expansion
        if not net.is_client() then
            on.collide("d3_collision",function(e,_,hit) roe.collision(e,hit) end)
        end
    end
    if not first then return end
    on.before_player_input("d3_input", input)
    if publishing then
        hud.publish_weapon(recipes, {
            channel="d3_wep", state=telemetry, viewmodel=viewmodel, cursor=cursor,
            exclusive_cursor=function(ctx)
                local r = context(ctx)
                return r.kind == "grabber"
            end,
        })
    else
        magazine_hud = hud.weapon_hud({
            key="d3_magazine", channel="d3_hud",
            resolve=function(_,name) return recipes[name] end,
            extra=function(p,r)
                local s = players[p] or {}
                local data = {kills=s.kills, started=r.fuse and s.started, shot=s.shot or 0,
                              charging=r.kind=="bfg" and s.active==r and s.started~=nil}
                return roe and roe.extra(p,s,data) or data
            end,
            draw=legacy_display, draw_reticle=cursor
        })
    end
    on.map_end(function()
        for _, s in pairs(players) do clear_active(s) end
        if roe then roe.reset() end
        players, flights = {}, {}
    end)
    if net.is_client() then
        net.on("d3_ready", function()
            if cube then local_sound(player.local_player(), cube.snd_ready) end
        end, {from="host", args={"boolean"}})
        return
    end
    on.weapon_fire("d3_fire", fire)
    on.weapon_projectile("d3_launch", launched)
    on.before_damage("d3_damage", before_damage)
    on.after_damage("d3_hit", function(_, hit)
        local w = damage[hit.damage]
        if w and w.snd_hit then local_sound(hit.attacker, w.snd_hit) end
    end)
    on.kill("d3_souls", kill)
    on.tick("d3_flight", tick)
    on.projectile_explode("d3_end", function(q)
        -- Keep the charge attached through the explosion's damage callbacks.
        local f = flights[q]
        if f then
            if f.targets and alive(f.p) then beams(q, f, true, true) end
            after(0, function() flights[q] = nil end)
        end
    end)
end

return M
