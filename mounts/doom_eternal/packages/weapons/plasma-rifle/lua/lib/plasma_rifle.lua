-- DOOM Eternal Plasma Rifle runtime library for SnapMap+ v2.
-- Loaded by the owned entry script (scripts/plasma-rifle.lua or scripts/main.lua).

local weapon_hud = require("weapon_hud")
local variants = {
    stock = "weapon/player/plasma_rifle",
    heat = "weapon/player/plasma_rifle_heat_blast",
    mastered_heat = "weapon/player/plasma_rifle_heat_blast_mastered",
    beam = "weapon/player/plasma_rifle_microwave_beam",
    mastered_beam = "weapon/player/plasma_rifle_microwave_beam_mastered",
    surge = "weapon/player/plasma_rifle_power_surge",
}
local full_names = {}
local function owns_weapon(name, path)
    if type(name) ~= "string" or (name ~= path and name:sub(-#path-1) ~= "/" .. path) then return false end
    -- A different mod may legitimately use the same author-relative name.
    if not full_names[path] then full_names[path] = decl("weapon", path):name() end
    return name == full_names[path]
end
local function variant(name)
    for kind, path in pairs(variants) do if owns_weapon(name, path) then return kind end end
end

local function is_client_realm()
    return type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true
end

local function resolve_local_player()
    return player.local_player()
end

local function play_local_cue(ply, ev, channel)
    if type(audio) == "table" and type(audio.post_event) == "function" then
        pcall(audio.post_event, ev, ply)
    elseif not is_client_realm() then
        pcall(ply.play_sound, ply, ev, channel or "item")
    end
end

local heat_web = "eternal_plasma_rifle_heat_blast/"
local beam_web = "eternal_plasma_rifle_microwave_beam/"
local swaps = {
    heat = {variants.beam, beam_web, "play_plasma_mod_swap_1"},
    mastered_heat = {variants.mastered_beam, beam_web, "play_plasma_mod_swap_1"},
    beam = {variants.heat, heat_web, "play_plasma_mod_swap_2"},
    mastered_beam = {variants.mastered_heat, heat_web, "play_plasma_mod_swap_2"},
    surge = {variants.mastered_beam, beam_web, "play_plasma_mod_swap_1"},
}
local function equip(ply, path, action)
    return ply:swap_weapon_variant(path, {
        give = true, take_old = true, preserve_ammo = true, instant = true, action = action,
    })
end

-- The source's secondaryFire_ForceBeam.aiKillList and microwave damage mitigation,
-- with DOOM 2016's corresponding monster type. New types use the source's medium fallback.
local targets = {
    AI_MONSTER_IMP = {"small", .2}, AI_MONSTER_ZOMBIE = {"small", .2},
    AI_MONSTER_HELLIFIED_SOLDIER = {"small", .4}, AI_MONSTER_LASER_SOLDIER = {"small", .4},
    AI_MONSTER_HELLIFIED_SHOTGUNNER = {"small", .5}, AI_MONSTER_LOSTSOUL = {"small", .1},
    AI_MONSTER_HELLKNIGHT = {"medium", .5}, AI_MONSTER_PINKY = {"medium", .2},
    AI_MONSTER_PINKY_SPECTRE = {"medium", .5}, AI_MONSTER_REVENANT = {"medium", .4},
    AI_MONSTER_CACODEMON = {"large", .5}, AI_MONSTER_MANCUBUS = {"large", .699},
    AI_MONSTER_BARON = {"super", .681}, AI_MONSTER_ARCHVILE = {"super", .545},
    AI_MONSTER_CYBERDEMON = {"super", .909},
}
local default_target = {"medium", 1}
local explosions = {
    small = {"damage/player/plasma_rifle_secondary_microwave_small", "damage/player/plasma_rifle_secondary_microwave_small_concussive", "plasma_rifle/overload_small", "play_mw_explosion_fodder"},
    medium = {"damage/player/plasma_rifle_secondary_microwave_medium", "damage/player/plasma_rifle_secondary_microwave_medium_concussive", "plasma_rifle/overload_medium", "play_mw_explosion_regular"},
    large = {"damage/player/plasma_rifle_secondary_microwave_large", "damage/player/plasma_rifle_secondary_microwave_large_concussive", "plasma_rifle/overload_large", "play_mw_explosion_heavy"},
    super = {"damage/player/plasma_rifle_secondary_microwave_super", "damage/player/plasma_rifle_secondary_microwave_super_concussive", "plasma_rifle/overload_super", "play_mw_explosion_superheavy"},
}
local ribbons = {"plasma_rifle/microwave_core", "plasma_rifle/microwave_glow", "plasma_rifle/microwave_outer"}
local ribbon_colors = {{.45,.92,1,1}, {.18,.58,1,.35}, {.15,.80,1,.75}}
local heat_fx = {"plasma_rifle/heat_blast_1", "plasma_rifle/heat_blast_2", "plasma_rifle/heat_blast_3"}
local heat_fire = {"play_plasma_heat_blast_fire_switch_1", "play_plasma_heat_blast_fire_switch_2", "play_plasma_heat_blast_fire_switch_3"}
local metres_per_unit = .01905
local units_per_metre = 1 / metres_per_unit
local states = {}
local target_loops = {}
local falter_radius = {small = 12, medium = 18, large = 24, super = 30}
local function state(ply)
    if not states[ply] then states[ply] = {} end
    return states[ply]
end

local function lerp(a, b, f)
    return a + (b - a) * f
end

-- Drive outsidegun's dynamic entity-level shader channels (effects.inc HEAT_GLOW &
-- HIGHLIGHT_EFFECT, lighting.inc colorScale*color) on the local player's 1P hands weapon.
local function apply_weapon_glow(ply, s, kind, glow, cr, cg, cb, c2r, c2g, c2b, scale, hr, hg, hb, hi)
    if not ply or ply ~= resolve_local_player() or not ply.weapon_set_render_parm then return end
    local function q(v) return math.floor(v * 50 + .5) * .02 end
    local qg = q(glow)
    local qcr, qcg, qcb = q(cr), q(cg), q(cb)
    local qc2r, qc2g, qc2b = q(c2r), q(c2g), q(c2b)
    local qs = q(scale)
    local qhr, qhg, qhb, qhi = q(hr), q(hg), q(hb), q(hi)
    local key = string.format("%s:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f:%.2f",
        kind or "", qg, qcr, qcg, qcb, qc2r, qc2g, qc2b, qs, qhr, qhg, qhb, qhi)
    if s.glow_key == key then return end
    s.glow_key = key
    ply:weapon_set_render_parm("gunglow", {qg, qg, qg, 1})
    ply:weapon_set_render_parm("color", {qcr, qcg, qcb, 1})
    ply:weapon_set_render_parm("color2", {qc2r, qc2g, qc2b, 1})
    ply:weapon_set_render_parm("colorscale", {qs, qs, qs, qs})
    ply:weapon_set_render_parm("highlightparms", {qhr, qhg, qhb, qhi})
end

local function reset_weapon_glow(ply, s)
    if not s or not s.glow_key then return end
    if ply and ply == resolve_local_player() and ply.weapon_set_render_parm then
        ply:weapon_set_render_parm("gunglow", {0, 0, 0, 1})
        ply:weapon_set_render_parm("color", {1, 1, 1, 1})
        ply:weapon_set_render_parm("color2", {1, 1, 1, 1})
        ply:weapon_set_render_parm("colorscale", {1, 1, 1, 1})
        ply:weapon_set_render_parm("highlightparms", {0, 0, 0, 0})
    end
    s.glow_key = nil
end

local function update_weapon_glow(ply, s, kind, charge, t)
    if t < (s.flash_until or 0) then
        local rem = (s.flash_until - t) / .35
        apply_weapon_glow(ply, s, kind, 1,
            1, lerp(.35, .85, rem), lerp(.08, .45, rem),
            1, lerp(.25, .75, rem), lerp(.05, .35, rem),
            .12, 1, .45, .10, lerp(.22, .55, rem))
    elseif kind == "surge" then
        local pulse = .5 + .5 * math.sin(t * 14)
        apply_weapon_glow(ply, s, kind, 1,
            1, .14, .02,
            1, lerp(.08, .24, pulse), .01,
            .10, 1, .14, .02, lerp(.24, .40, pulse))
    elseif kind == "heat" or kind == "mastered_heat" then
        if charge <= .02 then
            apply_weapon_glow(ply, s, kind, 0, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0)
        elseif charge < 1/3 then
            local f = charge * 3
            apply_weapon_glow(ply, s, kind, lerp(.25, .58, f),
                lerp(1, .55, f), lerp(1, .88, f), 1,
                lerp(.35, 1, f), lerp(.75, .72, f), lerp(1, .22, f),
                lerp(1, 1.4, f), .25, .75, 1, lerp(.02, .08, f))
        elseif charge < 2/3 then
            local f = (charge - 1/3) * 3
            apply_weapon_glow(ply, s, kind, lerp(.58, .86, f),
                1, lerp(.72, .42, f), lerp(.22, .06, f),
                1, lerp(.62, .28, f), lerp(.16, .04, f),
                lerp(.90, .25, f), 1, lerp(.60, .34, f), .06, lerp(.08, .18, f))
        else
            local f = (charge - 2/3) * 3
            local pulse = .5 + .5 * math.sin(t * 10)
            apply_weapon_glow(ply, s, kind, lerp(.86, 1, f),
                1, lerp(.38, .16, f), .02,
                1, lerp(.26, .10, f), .01,
                .15, 1, lerp(.30, .14, f), .02, lerp(.18, .30 + .08 * pulse, f))
        end
    elseif kind == "beam" or kind == "mastered_beam" then
        if s.channel then
            local pulse = .5 + .5 * math.sin(t * 22)
            apply_weapon_glow(ply, s, kind, 1,
                .08, .80, 1,
                .15, lerp(.82, 1, pulse), 1,
                3.0, .10, .86, 1, lerp(.26, .44, pulse))
        elseif s.aimed then
            apply_weapon_glow(ply, s, kind, .72,
                .12, .74, 1,
                .15, .86, 1,
                1.8, .10, .80, 1, .14)
        else
            apply_weapon_glow(ply, s, kind, 0, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0)
        end
    else
        apply_weapon_glow(ply, s, kind, 0, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0)
    end
end

local function center(ent)
    local p = ent:position()
    if not p then return end
    local lo, hi = ent:bounds()
    if not hi then return p end
    return {x = p.x + (lo.x + hi.x) / 2, y = p.y + (lo.y + hi.y) / 2, z = p.z + (lo.z + hi.z) / 2}
end

local function can_hit(ply, ent)
    if not ent or not ent:alive() or not ent:monster_type() or ent:off_limits() then return end
    for _, rel in ipairs(ent:relations() or {}) do
        if rel.entity == ply and (rel.emotion == "friendly" or rel.emotion == "squadmate" or rel.emotion == "partner") then return end
    end
    return true
end

local function aim_point(ply, eye, ent, range, limit)
    if not can_hit(ply, ent) then return end
    local point = center(ent)
    if not point then return end
    local dx, dy, dz = point.x-eye.x, point.y-eye.y, point.z-eye.z
    if dx*dx + dy*dy + dz*dz > range*range then return end
    local angle = ply:view_angle_to(point, true)
    if not angle or angle > limit then return end
    local hit = physics.trace(eye, point, {radius = 0, ignore = ply})
    if hit and hit.entity ~= ent then return end
    return point, angle
end

local function acquire(ply, eye, s, range)
    if s.target then
        local point = aim_point(ply, eye, s.target, range, 30)
        if point then return s.target, point end
    end
    local best, best_point, best_angle
    for _, ent in ipairs(physics.entities_near(eye, range)) do
        local point, angle = aim_point(ply, eye, ent, range, 20)
        if point and (not best_angle or angle < best_angle) then
            best, best_point, best_angle = ent, point, angle
        end
    end
    return best, best_point
end

local function stop_muzzle_fx(s)
    if s.muzzle_fx then
        if s.muzzle_fx:alive() then render.stop_effect(s.muzzle_fx) end
        s.muzzle_fx = nil
    end
    s.next_muzzle_fx = nil
end

local function end_channel(ply, s, animate)
    if not s.channel then return end
    s.channel = nil
    if s.emitters then
        for _, emitter in pairs(s.emitters) do emitter:remove() end
        s.emitters = nil
    end
    stop_muzzle_fx(s)
    ply:play_sound("play_microwave_end", "weapon")
    ply:play_sound("stop_microwave_beam_fire_loop", "weapon")
    ply:play_sound("stop_microwave_mechanical_wheel_spin_loop", "weapon")
    s.fire_loop = false
    s.end_posted = true
    if s.target and target_loops[s.target] then
        local count = target_loops[s.target] - 1
        if count <= 0 then
            target_loops[s.target] = nil
            if s.target:position() then s.target:play_sound("stop_microwave_damage_loop", "body") end
        else
            target_loops[s.target] = count
        end
    end
    if animate and ply:alive() then ply:hands_play_action(beam_web .. "shootstate_recovery") end
end

local function end_aim(ply, s, animate)
    local was_aimed = s.aimed
    end_channel(ply, s, animate)
    if s.idle_loop then
        ply:play_sound("stop_plasma_microwave_idle", "weapon")
        s.idle_loop = false
    end
    if was_aimed and not s.end_posted then
        ply:play_sound("play_microwave_end", "weapon")
        s.end_posted = true
    end
    s.target, s.acquired, s.aimed, s.meter = nil, nil, nil, nil
end

local function beam_basis(dx, dy, dz, dist)
    local fx, fy, fz = dx / dist, dy / dist, dz / dist
    local rx, ry, rz = 0, 0, 1
    if math.abs(fz) > .9 then rx, ry, rz = 1, 0, 0 end
    local ux = fy * rz - fz * ry
    local uy = fz * rx - fx * rz
    local uz = fx * ry - fy * rx
    local ulen = math.sqrt(ux * ux + uy * uy + uz * uz)
    if ulen > 1e-6 then ux, uy, uz = ux / ulen, uy / ulen, uz / ulen end
    local vx = fy * uz - fz * uy
    local vy = fz * ux - fx * uz
    local vz = fx * uy - fy * ux
    return ux, uy, uz, vx, vy, vz
end

local strand_specs = {
    { amp = .105 * units_per_metre, freq = 3.8, speed = -9.5, helix = 0,   phase = 0 },
    { amp = .20  * units_per_metre, freq = 2.1, speed = -6.0, helix = .55, phase = 2.1 },
    { amp = .32  * units_per_metre, freq = 4.6, speed = -7.5, helix = 1.0, phase = 4.2 },
}

local function draw_beam(s, muzzle, axis, point, t)
    if not s.emitters then s.emitters = {} end
    local dx, dy, dz = point.x - muzzle.x, point.y - muzzle.y, point.z - muzzle.z
    local dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    if dist < 1 then return end
    local metres = dist * metres_per_unit
    local segments = math.max(12, math.min(28, math.ceil(metres * 2.5)))
    local ux, uy, uz, vx, vy, vz = beam_basis(dx, dy, dz, dist)
    for i, name in ipairs(ribbons) do
        local spec = strand_specs[i]
        local path = {}
        for j = 0, segments do
            local f = j / segments
            local px = muzzle.x + dx * f
            local py = muzzle.y + dy * f
            local pz = muzzle.z + dz * f
            if j > 0 and j < segments then
                local dm = f * metres
                local fade_in = math.min(1, dm / 1.5)
                local fade_out = math.min(1, (1 - f) / .18)
                local env = fade_in * fade_out * math.sin(math.pi * f)
                local wave = f * spec.freq * 6.2831853 + t * spec.speed + spec.phase
                local jitter = math.sin(wave * 1.9 + i * 1.7) * .35
                local ou, ov
                if spec.helix > 0 then
                    local ang = f * 14.0 - t * 11.0 + spec.phase
                    local rad = spec.amp * env * (.65 + .35 * math.sin(wave))
                    ou = (math.cos(ang) * spec.helix + math.sin(wave) * (1 - spec.helix)) * rad
                    ov = (math.sin(ang) * spec.helix + jitter * (1 - spec.helix)) * rad
                else
                    ou = (math.sin(wave) + jitter) * spec.amp * env
                    ov = (math.cos(wave * 1.3 + spec.phase) - jitter * .7) * spec.amp * env
                end
                px = px + ux * ou + vx * ov
                py = py + uy * ou + vy * ov
                pz = pz + uz * ou + vz * ov
            end
            path[#path + 1] = {px, py, pz}
        end
        local emitter = s.emitters[i]
        if not emitter then
            emitter = entity.spawn(name, muzzle)
            s.emitters[i] = emitter
        end
        if emitter then emitter:draw_ribbon(path, ribbon_colors[i]) end
    end
    if axis and t >= (s.next_muzzle_fx or 0) then
        stop_muzzle_fx(s)
        s.muzzle_fx = render.play_effect("plasma_rifle/microwave_muzzle", muzzle, axis)
        s.next_muzzle_fx = t + .40
    end
end

local function concussion(ply, victim, point, size, blast)
    weapon.radius_damage(point, blast[2], ply)
    local radius = falter_radius[size] / metres_per_unit
    for _, ent in ipairs(physics.entities_near(point, radius)) do
        if can_hit(ply, ent) then
            local pos = center(ent)
            if pos then
                local dx, dy, dz = pos.x-point.x, pos.y-point.y, pos.z-point.z
                if dx*dx + dy*dy + dz*dz <= radius*radius then
                    local hit = physics.trace(point, pos, {radius = 0, ignore = victim})
                    if not hit or hit.entity == ent then ent:request_pain("PAIN_FALTER", 1) end
                end
            end
        end
    end
end

local function tick(ply, s, target, point, mastered)
    local ammo = ply:weapon_ammo("clip")
    if not ammo or ammo < 1 or not ply:set_weapon_ammo(ammo-1, "clip") then
        end_channel(ply, s, true)
        return false
    end
    local profile = targets[target:monster_type()] or default_target
    local before = target:health()
    if not before or before <= 0 then return false end
    local amount = 50 * profile[2]
    local final = before <= amount
    local hit = target:damage_hit({
        damage = final and "damage/player/plasma_rifle_secondary_microwave_gib_ai" or "damage/player/plasma_rifle_secondary_microwave",
        amount = final and 9999 or amount, attacker = ply, from = ply, force_gib = final, falter = true,
    })
    if target:alive() then
        if not hit then return false end
        target:request_pain("PAIN_STUN", amount)
        return true
    end
    local blast = explosions[profile[1]]
    local source = weapon.explode(point, blast[1], blast[3], ply)
    if source then
        source:play_sound(blast[4], "body")
        after(1.085, function() if source:alive() then render.stop_effect(source) end end)
    end
    if mastered then
        after(.085, function()
            if ply:alive() then concussion(ply, target, point, profile[1], blast) end
            local burst = render.play_effect(blast[3] .. "_concussive", point)
            if burst then after(1, function() if burst:alive() then render.stop_effect(burst) end end) end
        end)
    end
    end_aim(ply, s, true)
    return false
end

local function microwave(ply, cmd, s, t, mastered, gear)
    local zoom, altfire = cmd:held("ZOOM"), cmd:held("ALTFIRE")
    s.beam_trigger_held = zoom or altfire
    if altfire then cmd:clear_button("ALTFIRE") end
    if not (zoom or altfire) or cmd.inhibited then
        end_aim(ply, s, true)
        return
    end
    if not zoom then cmd:set_button("ZOOM") end
    local firing = cmd:held("ATTACK1")
    cmd:clear_button("ATTACK1")
    local eye = ply:run_event("getViewPos")
    if not eye then end_aim(ply, s, true); return end
    local range = (mastered and 30 or 20) / metres_per_unit
    local target, point = acquire(ply, eye, s, range)
    local speed = target and .6 or .85
    cmd.forward = math.floor(cmd.forward * speed + .5)
    cmd.right = math.floor(cmd.right * speed + .5)
    if not s.aimed then
        if gear and gear.fire_mode == 0 then
            local cells = ply:weapon_ammo("clip")
            if cells then ply:set_weapon_ammo(cells, "clip") end
        end
        s.aimed = t
        s.end_posted = false
        s.idle_loop = true
        ply:play_sound("play_plasma_microwave_idle", "weapon")
        if not target then ply:play_sound("play_microwave_no_target_alert_01", "item") end
    end
    if s.target ~= target then
        end_channel(ply, s, true)
        s.target, s.acquired = target, t
        ply:play_sound(target and "play_microwave_lockon_alert_01" or "play_microwave_no_target_alert_01", "item")
    end
    s.meter = target and math.min(1, (t-s.acquired)/.25) or 0
    if not target or not firing or s.meter < 1 or t-s.aimed < (mastered and .25 or .75) then
        end_channel(ply, s, true)
        return
    end
    local muzzle, axis = ply:weapon_muzzle_pos()
    if not muzzle or (ply:weapon_ammo("clip") or 0) <= 0 then
        end_channel(ply, s, true)
        return
    end
    if not s.channel then
        s.channel, s.next_tick = t, t
        s.end_posted = false
        s.fire_loop = true
        s.emitters = {}
        ply:play_sound("play_microwave_fire_start", "weapon")
        if not target_loops[target] then target:play_sound("play_microwave_damage_loop", "body") end
        target_loops[target] = (target_loops[target] or 0) + 1
        ply:hands_play_action(beam_web .. "shootstate_into")
        s.hold_started = false
    elseif not s.hold_started and t-s.channel >= 20/30 then
        local hands = ply:hands_state()
        if hands and hands.node ~= "shootstate" then
            ply:hands_play_action(beam_web .. "shootstate")
        end
        s.hold_started = true
    end
    draw_beam(s, muzzle, axis, point, t)
    s.next_tick = math.max(s.next_tick, t-.1)
    while s.channel and t+.000001 >= s.next_tick do
        s.next_tick = s.next_tick + .05
        if not tick(ply, s, target, point, mastered) then break end
    end
end

if not is_client_realm() then
    on.weapon_fire("eternal_pr_surge", function(ply, name, info)
        local kind = variant(name)
        local secondary = info and (info.mode == "secondary" or info.fire_mode == 1)
        if kind == "beam" or kind == "mastered_beam" then
            if secondary or (states[ply] and states[ply].beam_trigger_held) then return false end
        elseif owns_weapon(name, "weapon/player/plasma_rifle_secondary_microwave_beam") or
               owns_weapon(name, "weapon/player/plasma_rifle_secondary_microwave_beam_mastered") then
            return false
        elseif (kind == "heat" or kind == "mastered_heat") and secondary then
            local s = state(ply)
            local st = ply:weapon_state()
            s.discharged = math.max(st and st.charge or 0, s.last_charge or 0)
        end
    end)

    on.before_weapon_holster("eternal_pr_holster", function(ply, weap, next_weap)
        local s = states[ply]
        if not s then return end
        local leaving = not variant(next_weap)
        if variant(weap) or leaving then
            end_aim(ply, s, false)
            if leaving then reset_weapon_glow(ply, s) end
        end
    end)

    on.before_player_input("eternal_pr_input", function(ply, cmd)
        local kind = ply:alive() and variant(ply:active_weapon()) or nil
        local s = states[ply]
        if not kind then
            if s then
                end_aim(ply, s, false)
                reset_weapon_glow(ply, s)
                if s.sent_health and s.sent_health >= 0 then net.send(ply, "plasma_gauge", {0, -1}) end
                states[ply] = nil
            end
            return
        end
        s = s or state(ply)
        local t = now()
        local st = ply:weapon_state()
        local charge = math.max(0, math.min(1, st and st.charge or 0))
        local is_local = (ply == resolve_local_player())
        if kind == "heat" or kind == "mastered_heat" then
            local previous = s.last_charge
            if is_local and previous and previous < 1/3 and charge >= 1/3 then
                play_local_cue(ply, "play_plasma_heat_blast_charge_level_1", "item")
            end
            if is_local and previous and previous < 2/3 and charge >= 2/3 then
                play_local_cue(ply, "play_plasma_heat_blast_charge_level_2", "item")
            end
            if previous and previous > 0 and charge < .001 and st and st.charge_state == 5 then
                s.discharged = math.max(previous, s.discharged or 0)
            end
            s.last_charge = charge
        else
            s.last_charge = nil
        end
        if s.discharged then
            local tier = math.min(3, math.floor(s.discharged*3 + .0001))
            s.discharged = nil
            if tier > 0 and (kind == "heat" or kind == "mastered_heat") then
                ply:play_sound(heat_fire[tier], "weapon")
                s.flash_until = t + .35
                local muzzle, axis = ply:weapon_muzzle_pos()
                if muzzle and axis then
                    local effect = render.play_effect(heat_fx[tier], muzzle, axis)
                    if effect then
                        after(2, function() if effect:alive() then render.stop_effect(effect) end end)
                    end
                end
            end
            if tier == 3 and kind == "mastered_heat" and equip(ply, variants.surge) then
                s.surge_until, kind, s.glow_key = t + 3.75, "surge", nil
            end
        elseif kind == "surge" and t >= (s.surge_until or 0) then
            if equip(ply, variants.mastered_heat) then
                s.surge_until, kind, s.glow_key = nil, "mastered_heat", nil
            end
        end
        local pair = swaps[kind]
        if pair and cmd:pressed("SPRINT") and not cmd.inhibited and ply:weapon_prop("enable_mod_switching") ~= false then
            cmd:clear_button("SPRINT")
            if t >= (s.next_swap or 0) and equip(ply, pair[1], pair[2] .. "generic_unhide_mod_select") then
                end_aim(ply, s, false)
                ply:play_sound(pair[3], "weapon")
                s.surge_until, s.discharged, s.flash_until, s.glow_key = nil, nil, nil, nil
                s.next_swap = t + .35
                return
            end
        end
        if kind == "beam" or kind == "mastered_beam" then
            microwave(ply, cmd, s, t, kind == "mastered_beam", st)
        else
            end_aim(ply, s, false)
        end
        update_weapon_glow(ply, s, kind, charge, t)
    end)
end

-- Sprite bounds and transforms are from hud_reticle.swf's plasma, plasma_aoe
-- and plasma_microwave display lists on the 3840 x 2160 source stage.
local materials = {
    corner = "reticle/plasma/corner_base_top", glow = "reticle/plasma/corner_base_glow",
    surge = "reticle/plasma/corner_mastery_glow", heat = "reticle/plasma/heat_pip_fill_top",
    heat_border = "reticle/plasma/heat_pip_border_top", heat_glow = "reticle/plasma/heat_pip_fill_glow",
    beam = "reticle/plasma/microwave_pip_top", health = "reticle/plasma/microwave_pip_fill_top",
    health_border = "reticle/plasma/microwave_pip_border_top",
}
local base = {.894, 1, .408, 1}
local glow = {.627, 1, .137, .502}
local red = {1, .047, .137, 1}
local corners = {{-1, 1, 0, true}, {1, 1, 180, false}, {-1,-1, 0, false}, {1,-1, 180, true}}
local pips = {{-46, 0, 0}, {0, 59, 90}, {44, 0, 0}}

local function image(h, name, x, y, w, height, angle, color, uv)
    local scale = h.height / 2160
    h.image_rot(h.width/2 + (x-w/2)*scale, h.height/2 + (y-height/2)*scale,
                w*scale, height*scale, angle, materials[name], color, uv)
end

local function gauge(s)
    if not s or not s.target or not s.target:alive() then return 0, -1 end
    local hp, maximum = s.target:health(), s.target:max_health()
    if not hp or not maximum or maximum <= 0 then return s.meter or 0, -1 end
    return s.meter or 0, math.max(0, math.min(1, hp/maximum))
end

local remote_meter, remote_health = 0, -1
if is_client_realm() then
    net.on("plasma_gauge", function(_, value)
        if type(value) == "table" and type(value[1]) == "number" and type(value[2]) == "number" then
            remote_meter = math.max(0, math.min(1, value[1]))
            remote_health = math.max(-1, math.min(1, value[2]))
        end
    end)

    -- Co-op Client 1P weapon glow, Heat Blast charge cues, [R] sprint-lurch clear, and Microwave Beam input prediction.
    on.before_player_input("eternal_pr_client_input", function(ply, cmd)
        local local_ply = resolve_local_player()
        if not local_ply or ply ~= local_ply then return end
        local kind = ply:alive() and variant(ply:active_weapon()) or nil
        local s = states[ply]
        if not kind then
            if s then
                reset_weapon_glow(ply, s)
                states[ply] = nil
            end
            return
        end
        s = s or state(ply)
        if s.last_kind and s.last_kind ~= kind then
            s.glow_key = nil
        end
        s.last_kind = kind

        local t = now()
        local st = ply:weapon_state()
        local charge = math.max(0, math.min(1, st and st.charge or 0))
        if kind == "heat" or kind == "mastered_heat" then
            local previous = s.last_charge
            if previous and previous < 1/3 and charge >= 1/3 then
                play_local_cue(ply, "play_plasma_heat_blast_charge_level_1", "item")
            end
            if previous and previous < 2/3 and charge >= 2/3 then
                play_local_cue(ply, "play_plasma_heat_blast_charge_level_2", "item")
            end
            if previous and previous >= 1/3 and charge < .02 then
                s.flash_until = t + .35
            end
            s.last_charge = charge
        else
            s.last_charge = nil
        end

        local pair = swaps[kind]
        if pair and cmd:pressed("SPRINT") and not cmd.inhibited then
            local ok_prop, allow_swap = pcall(function() return ply:weapon_prop("enable_mod_switching") end)
            if not ok_prop or allow_swap ~= false then
                cmd:clear_button("SPRINT")
            end
        end

        if kind == "beam" or kind == "mastered_beam" then
            local zoom, altfire = cmd:held("ZOOM"), cmd:held("ALTFIRE")
            if altfire then cmd:clear_button("ALTFIRE") end
            if (zoom or altfire) and not cmd.inhibited then
                if not zoom then cmd:set_button("ZOOM") end
                local firing = cmd:held("ATTACK1")
                cmd:clear_button("ATTACK1")
                local speed = (remote_health >= 0) and .6 or .85
                cmd.forward = math.floor(cmd.forward * speed + .5)
                cmd.right = math.floor(cmd.right * speed + .5)
                s.aimed = s.aimed or t
                local warmup = (kind == "mastered_beam") and .25 or .75
                s.channel = (firing and remote_meter >= 1 and (t - s.aimed) >= warmup) and (s.channel or t) or nil
            else
                s.aimed, s.channel = nil, nil
            end
        else
            s.aimed, s.channel = nil, nil
        end

        update_weapon_glow(ply, s, kind, charge, t)
    end)
else
    on.before_player_input("eternal_pr_gauge", function(ply)
        local s = states[ply]
        if not s or not net.is_multiplayer() or net.player_peer(ply) == net.local_peer() then return end
        local meter, health = gauge(s)
        meter = math.floor(meter * 100 + .5) / 100
        health = math.floor(health * 100 + .5) / 100
        if meter ~= s.sent_meter or health ~= s.sent_health then
            if net.send(ply, "plasma_gauge", {meter, health}) then
                s.sent_meter, s.sent_health = meter, health
            end
        end
    end)
end

on.hud_paint("eternal_pr_hud", function(h)
    local ply = resolve_local_player()
    local st = ply and ply:alive() and ply:weapon_state()
    local kind = st and variant(st.weapon)
    weapon_hud.hide_reticle("plasma_rifle", kind ~= nil and kind ~= false)
    if not kind then return end
    for _, c in ipairs(corners) do
        local uv = c[4] and {0,1,1,0} or nil
        image(h, "glow", c[1]*20, c[2]*24, 70, 80, c[3], glow, uv)
        image(h, "corner", c[1]*20, c[2]*24, 70, 80, c[3], base, uv)
        if kind == "surge" then image(h, "surge", c[1]*26, c[2]*31, 70, 80, c[3], red, uv) end
    end
    if kind == "heat" or kind == "mastered_heat" or kind == "surge" then
        local charge = math.max(0, math.min(1, st.charge or 0)) * 3
        for i, pip in ipairs(pips) do
            local level = math.max(0, math.min(1, charge-i+1))
            image(h, "heat_border", pip[1], pip[2], 60, 90, pip[3], base)
            if level > 0 then
                local y = 45 * (1-level)
                local radians = math.rad(pip[3])
                local x = pip[1] - y*math.sin(radians)
                local cy = pip[2] + y*math.cos(radians)
                local uv = {0, 1-level, 1, 1}
                image(h, "heat_glow", x, cy, 60, 90*level, pip[3], glow, uv)
                image(h, "heat", x, cy, 60, 90*level, pip[3], base, uv)
            end
        end
    elseif kind == "beam" or kind == "mastered_beam" then
        local lock, health = remote_meter, remote_health
        if not is_client_realm() then lock, health = gauge(states[ply]) end
        local tint = lock >= 1 and red or base
        image(h, "beam", -25, 0, 90, 50, 0, tint)
        image(h, "beam", 25, 0, 90, 50, 180, tint)
        if health >= 0 then
            image(h, "health_border", 0, 90, 128, 46, 0, base)
            if health > 0 then
                image(h, "health", -64*(1-health), 90, 128*health, 46, 0, tint, {0,0,health,1})
            end
        end
    end
end)

on.map_end(function()
    local client = is_client_realm()
    for ply, s in pairs(states) do
        if not client then end_aim(ply, s, false) end
        reset_weapon_glow(ply, s)
    end
    states = {}
    remote_meter, remote_health = 0, -1
    weapon_hud.hide_reticle("plasma_rifle", false)
end)

return true
