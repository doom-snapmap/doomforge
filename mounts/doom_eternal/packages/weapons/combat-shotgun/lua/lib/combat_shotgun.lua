-- DOOM Eternal Combat Shotgun runtime library for SnapMap+ v2.
-- Loaded by the owned entry script (scripts/combat-shotgun.lua or scripts/main.lua).
--
-- Supports all 5 Combat Shotgun variants:
--   - base              (weapon/player/combat_shotgun): Stock primary-only, stock reticle, no [R] swap
--   - sticky            (weapon/player/combat_shotgun_sticky): 3-pip Sticky Bombs reticle, swaps <-> fullauto
--   - sticky_mastered   (weapon/player/combat_shotgun_sticky_mastered): 5-pip Sticky Bombs reticle, swaps <-> fullauto_mastered
--   - fullauto          (weapon/player/combat_shotgun_fullauto): Full Auto reticle, swaps <-> sticky, no Salvo Extender
--   - fullauto_mastered (weapon/player/combat_shotgun_fullauto_mastered): Full Auto reticle, swaps <-> sticky_mastered, Salvo Extender shell refund on kill

local BASE_DECL              = "weapon/player/combat_shotgun"
local STICKY_DECL            = "weapon/player/combat_shotgun_sticky"
local STICKY_MASTERED_DECL   = "weapon/player/combat_shotgun_sticky_mastered"
local FULLAUTO_DECL          = "weapon/player/combat_shotgun_fullauto"
local FULLAUTO_MASTERED_DECL = "weapon/player/combat_shotgun_fullauto_mastered"

local PASSIVE_RELOAD_SOUND   = "play_cs_sticky_reload_passive"
local STICKY_RELOAD_ACTION   = "eternal_combat_shotgun_sticky/secondary_reload"
local STICKY_RELOAD_DELAY    = 0.25

local SWAP_COOLDOWN_SEC       = 0.35
local SALVO_WINDOW_SEC        = 1.25
local SALVO_SHELL_REFUND      = 2

local last_swap_time = {}
local last_fullauto_fire = {}
local last_sticky_ready = {}
local last_sticky_overheated = {}
local pending_sticky_reload_at = {}
local last_fullauto_zoomed = {}
local weapon_hud = require("weapon_hud")

local function ends_with_decl(actual, suffix)
    if type(actual) ~= "string" or actual == "" then return false end
    if actual == suffix then return true end
    local n = #suffix
    return #actual > n and actual:sub(#actual - n) == "/" .. suffix
end

local function weapon_variant(name)
    if ends_with_decl(name, STICKY_MASTERED_DECL) then return "sticky_mastered" end
    if ends_with_decl(name, FULLAUTO_MASTERED_DECL) then return "fullauto_mastered" end
    if ends_with_decl(name, STICKY_DECL) then return "sticky" end
    if ends_with_decl(name, FULLAUTO_DECL) then return "fullauto" end
    if ends_with_decl(name, BASE_DECL) then return "base" end
    return nil
end

local function is_sticky_variant(variant)
    return variant == "sticky" or variant == "sticky_mastered"
end

local function is_fullauto_variant(variant)
    return variant == "fullauto" or variant == "fullauto_mastered"
end

local function uses_custom_reticle(variant)
    return variant == "sticky" or variant == "sticky_mastered"
        or variant == "fullauto" or variant == "fullauto_mastered"
end

local function clamp(v, lo, hi)
    if v < lo then return lo end
    if v > hi then return hi end
    return v
end

local function sticky_pip_state(st, max_pips)
    local heat = clamp(tonumber(st.heat) or 0, 0, 1) * max_pips
    local overheated = (st.overheated == true) or ((tonumber(st.overheat_ms) or 0) > 0)
    local spent = overheated and max_pips or clamp(math.ceil(heat - 0.05), 0, max_pips)
    local ready = max_pips - spent
    local returning = (spent > 0 and not overheated) and (ready + 1) or 0
    local progress = clamp(spent - heat, 0, 1)
    return ready, spent, returning, progress
end

local function is_client_realm()
    return type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true
end

local function resolve_local_player()
    return player.local_player()
end

local function play_local_weapon_sound(ply, ev)
    if type(audio) == "table" and type(audio.post_event) == "function" then
        pcall(audio.post_event, ev, ply)
    elseif not is_client_realm() then
        pcall(ply.play_sound, ply, ev, "weapon")
    end
end

local function sync_stock_reticle(hide)
    weapon_hud.hide_reticle("combat_shotgun", hide)
end

local function fmt_vec3(v)
    if type(v) ~= "table" then return "0,0,0" end
    local x = tonumber(v.x or v[1]) or 0
    local y = tonumber(v.y or v[2]) or 0
    local z = tonumber(v.z or v[3]) or 0
    return string.format("%.2f,%.2f,%.2f", x, y, z)
end

local function is_shotgun_projectile(decl_name)
    if type(decl_name) ~= "string" or decl_name == "" then return false, false end
    local low = decl_name:lower()
    if low:find("combat_shotgun_sticky_bomb", 1, true) or low:find("shotgun_pop_rocket", 1, true) then
        return true, true
    end
    if low:find("combat_shotgun_primary", 1, true) or low:find("combat_shotgun_fullauto", 1, true) then
        return true, false
    end
    return false, false
end

local function update_local_1p_feedback(ply, variant, t_now)
    if is_sticky_variant(variant) then
        local st = ply:weapon_state()
        if st then
            local max_pips = (variant == "sticky_mastered") and 5 or 3
            local ready = sticky_pip_state(st, max_pips)
            local overheated = (st.overheated == true) or ((tonumber(st.overheat_ms) or 0) > 0)
            local prev = last_sticky_ready[ply]
            if prev and prev.variant == variant and ready > prev.ready then
                play_local_weapon_sound(ply, PASSIVE_RELOAD_SOUND)
            end
            if overheated and not last_sticky_overheated[ply] then
                pending_sticky_reload_at[ply] = t_now + STICKY_RELOAD_DELAY
            elseif not overheated then
                pending_sticky_reload_at[ply] = nil
            end
            if pending_sticky_reload_at[ply] and t_now >= pending_sticky_reload_at[ply] then
                pending_sticky_reload_at[ply] = nil
                pcall(function() ply:hands_play_action(STICKY_RELOAD_ACTION) end)
            end
            last_sticky_overheated[ply] = overheated
            last_sticky_ready[ply] = { variant = variant, ready = ready }
        end
    else
        last_sticky_ready[ply] = nil
        last_sticky_overheated[ply] = nil
        pending_sticky_reload_at[ply] = nil
    end

    if is_fullauto_variant(variant) then
        local st = ply:weapon_state()
        local aiming = (st ~= nil) and (
            st.zoomed == true or
            st.charging == true or
            st.fire_mode == 1 or
            (tonumber(st.charge) or 0) > 0.01
        )
        if aiming and not last_fullauto_zoomed[ply] then
            pcall(function() ply:weapon_spin_impulse(0, 360) end)
        end
        last_fullauto_zoomed[ply] = aiming
    else
        last_fullauto_zoomed[ply] = nil
    end
end

-- =========================================================================
-- Server-side & Client-side gameplay / 1P feedback hooks
-- =========================================================================

local SWAP_TARGETS = {
    sticky            = { decl = FULLAUTO_DECL,          action = "eternal_combat_shotgun_fullauto/generic_unhide_mod_select" },
    fullauto          = { decl = STICKY_DECL,            action = "eternal_combat_shotgun_sticky/generic_unhide_mod_select" },
    sticky_mastered   = { decl = FULLAUTO_MASTERED_DECL, action = "eternal_combat_shotgun_fullauto/generic_unhide_mod_select" },
    fullauto_mastered = { decl = STICKY_MASTERED_DECL,   action = "eternal_combat_shotgun_sticky/generic_unhide_mod_select" },
}

if not is_client_realm() then
    -- 1. Track Full Auto (Mastered) fire for the Salvo Extender mastery.
    on.weapon_fire("eternal_cs_fire", function(ply, weap, info)
        if weapon_variant(weap) ~= "fullauto_mastered" then return end
        local mode = (type(info) == "table" and info.mode) or nil
        local fmode = (type(info) == "table" and info.fire_mode) or nil
        if mode == "secondary" or fmode == 1 then
            last_fullauto_fire[ply] = now()
        else
            local st = ply:weapon_state()
            if st and (st.fire_mode == 1 or st.zoomed) then
                last_fullauto_fire[ply] = now()
            end
        end
    end)

    -- 2. In-play [R] mod switching + local 1P Sticky Bomb reload/recharge + Full Auto zoom-in barrel spin.
    on.before_player_input("eternal_cs_mod_swap", function(ply, cmd)
        if not ply:alive() then
            last_swap_time[ply] = nil
            last_fullauto_fire[ply] = nil
            last_sticky_ready[ply] = nil
            last_sticky_overheated[ply] = nil
            pending_sticky_reload_at[ply] = nil
            last_fullauto_zoomed[ply] = nil
            return
        end

        local active = ply:active_weapon()
        local variant = weapon_variant(active)
        local t_now = now()

        if ply == resolve_local_player() then
            update_local_1p_feedback(ply, variant, t_now)
        end

        local swap = variant and SWAP_TARGETS[variant] or nil
        if not swap then return end

        -- In SnapMap Play (bindset 2), [R] is bound to "_sprint" (BUTTON_SPRINT = 0x20),
        -- while 0x80 (BUTTON_WEAP_RELOAD) is shared with [TAB] ("_mpScoreboard").
        if cmd:pressed("SPRINT") then
            cmd:clear_button("SPRINT")
            if not ply:alive() then return end
            local ok_prop, allow_swap = pcall(function() return ply:weapon_prop("enable_mod_switching") end)
            if ok_prop and allow_swap == false then return end
            local prev = last_swap_time[ply] or -999.0
            if (t_now - prev) < SWAP_COOLDOWN_SEC then return end
            last_swap_time[ply] = t_now

            local swapped = ply:swap_weapon_variant(swap.decl, {
                preserve_ammo = true,
                take_old = true,
                give = true,
                instant = true,
                action = swap.action,
            })
            if swapped then
                last_sticky_ready[ply] = nil
                last_sticky_overheated[ply] = nil
                pending_sticky_reload_at[ply] = nil
                last_fullauto_zoomed[ply] = nil
            end
        end
    end)

    -- 3. Full Auto Salvo Extender mastery: refund shotgun shells ONLY on fullauto_mastered kills.
    on.kill("eternal_cs_salvo_extender", function(victim, info)
        if victim then
            last_swap_time[victim] = nil
            last_fullauto_fire[victim] = nil
            last_sticky_ready[victim] = nil
            last_sticky_overheated[victim] = nil
            pending_sticky_reload_at[victim] = nil
            last_fullauto_zoomed[victim] = nil
        end
        if type(info) ~= "table" then return end
        local attacker = info.attacker
        if not attacker or attacker == victim then return end
        local ok_ply, is_ply = pcall(function() return attacker:is_player() end)
        if not ok_ply or not is_ply then return end

        local active = attacker:active_weapon()
        if weapon_variant(active) ~= "fullauto_mastered" then return end

        local st = attacker:weapon_state()
        local in_secondary = (st ~= nil) and (st.fire_mode == 1 or st.zoomed or (st.spin_dps or 0) > 1.0)
        local recent = (now() - (last_fullauto_fire[attacker] or -999.0)) <= SALVO_WINDOW_SEC
        if not (in_secondary or recent) then return end

        local count, max_count = attacker:weapon_ammo()
        if count ~= nil and max_count ~= nil and count < max_count then
            local next_ammo = math.min(max_count, count + SALVO_SHELL_REFUND)
            if next_ammo > count then
                attacker:set_weapon_ammo(next_ammo)
                pcall(attacker.play_sound, attacker, PASSIVE_RELOAD_SOUND, "item")
            end
        end
    end)

    -- 4. Cross-mod weak-point signaling via SnapMap+'s engine event bus (ae_notify).
    on.projectile_impact("eternal_cs_weakpoint_signal", function(proj, info)
        if type(info) ~= "table" then return end
        local victim = info.victim
        if not victim or victim == info.owner then return end
        local matched, explosive = is_shotgun_projectile(info.decl)
        if not matched then return end

        local attacker_def = ""
        if info.owner then
            local ok_def, d = pcall(function() return info.owner:definition() end)
            if ok_def and type(d) == "string" then attacker_def = d end
        end
        local victim_def = ""
        do
            local ok_vdef, vd = pcall(function() return victim:definition() end)
            if ok_vdef and type(vd) == "string" then victim_def = vd end
        end
        local proj_def = ""
        if proj then
            local ok_pdef, pd = pcall(function() return proj:definition() end)
            if ok_pdef and type(pd) == "string" then proj_def = pd end
        end

        local payload = table.concat({
            "weakpoint_hit",
            "decl=" .. tostring(info.decl or ""),
            "explosive=" .. (explosive and "1" or "0"),
            "body_id=" .. tostring(tonumber(info.body_id) or -1),
            "surface_type=" .. tostring(tonumber(info.surface_type) or 0),
            "model_feature=" .. tostring(tonumber(info.model_feature) or 0),
            "point=" .. fmt_vec3(info.point),
            "normal=" .. fmt_vec3(info.normal),
            "attacker=" .. attacker_def,
            "victim=" .. victim_def,
            "projectile=" .. proj_def,
        }, ":")

        pcall(function()
            victim:run_event("ae_notify", payload)
        end)
    end)

    -- 5. Host reticle restoration on holster (guarded to the local player).
    on.before_weapon_holster("eternal_cs_holster", function(ply, weap, next_weap)
        last_sticky_ready[ply] = nil
        last_sticky_overheated[ply] = nil
        pending_sticky_reload_at[ply] = nil
        last_fullauto_zoomed[ply] = nil
        if ply ~= resolve_local_player() then return end
        if uses_custom_reticle(weapon_variant(weap)) and not uses_custom_reticle(weapon_variant(next_weap)) then
            sync_stock_reticle(false)
        end
    end)
else
    -- Co-op Client 1P feedback (pip recharge cue, overheat reload anim, Full Auto spin, [R] sprint-lurch clear).
    on.before_player_input("eternal_cs_client_input", function(ply, cmd)
        local local_ply = resolve_local_player()
        if not local_ply or ply ~= local_ply then return end
        if not ply:alive() then
            last_sticky_ready[ply] = nil
            last_sticky_overheated[ply] = nil
            pending_sticky_reload_at[ply] = nil
            last_fullauto_zoomed[ply] = nil
            return
        end
        local active = ply:active_weapon()
        local variant = weapon_variant(active)
        update_local_1p_feedback(ply, variant, now())

        local swap = variant and SWAP_TARGETS[variant] or nil
        if swap and cmd:pressed("SPRINT") then
            local ok_prop, allow_swap = pcall(function() return ply:weapon_prop("enable_mod_switching") end)
            if not ok_prop or allow_swap ~= false then
                cmd:clear_button("SPRINT")
            end
        end
    end)
end

-- =========================================================================
-- Client-side reticles: DOOM Eternal's Combat Shotgun reticle sprites
-- =========================================================================

local STAGE_HEIGHT = 2160

local SPRITE = {
    arc          = { front = "reticle/arc",          glow = "reticle/arc_glow",          fw = 74, fh = 16, gw = 82, gh = 25 },
    arc_mastered = { front = "reticle/arc_mastered", glow = "reticle/arc_mastered_glow", fw = 37, fh = 5,  gw = 49, gh = 18 },
    pin          = { front = "reticle/pin",          glow = "reticle/pin_glow",          fw = 38, fh = 38, gw = 38, gh = 38 },
    chevron      = { front = "reticle/chevron",      glow = "reticle/chevron_glow",      fw = 43, fh = 51, gw = 43, gh = 51 },
    barrel       = { front = "reticle/barrel",       glow = "reticle/barrel_glow",       fw = 60, fh = 60, gw = 60, gh = 60 },
}

local BASE_RGB   = { 0.894, 1.0, 0.408 }
local GLOW_RGB   = { 0.627, 1.0, 0.137 }
local GLOW_ALPHA = 0.502
local DIM_RGB_SCALE, DIM_GLOW, DIM_FRONT = 0.8, 0.10, 0.20

local STICKY_RING = {
    {  39.04,  22.32,  38.30,  21.90,  120 },
    { -39.04,  22.33, -38.30,  21.90, -120 },
    {   0.00, -44.65,   0.00, -43.80,    0 },
}
local STICKY_MASTERED_RING = {}
do
    local angles = { 0, 72, 144, -144, -72 }
    for i = 1, #angles do
        local a = angles[i]
        local rad = math.rad(a)
        local sx, sy = math.sin(rad), -math.cos(rad)
        STICKY_MASTERED_RING[i] = { 44.65 * sx, 44.65 * sy, 43.80 * sx, 43.80 * sy, a }
    end
end

local FULLAUTO_RING = {
    {  39.54, -21.83,  38.80, -21.40,   60 },
    {   0.00,  44.65,   0.00,  43.80,  180 },
    { -38.04, -22.32, -37.30, -21.90,  -60 },
}
local STICKY_PIPS = {
    { -37.75, -21.07, -55, -32, -41, -23,  -60 },
    {   0.50,  43.50,   0,  62,   0,  51,  180 },
    {  37.75, -22.43,  55, -32,  41, -23,   60 },
}
local STICKY_MASTERED_PIPS = {}
do
    local angles = { -36, 36, 108, 180, -108 }
    for i = 1, #angles do
        local a = angles[i]
        local rad = math.rad(a)
        local sx, sy = math.sin(rad), -math.cos(rad)
        STICKY_MASTERED_PIPS[i] = {
            43.50 * sx, 43.50 * sy,
            63.00 * sx, 63.00 * sy,
            48.00 * sx, 48.00 * sy,
            a,
        }
    end
end

local FULLAUTO_PIPS = { { 45, 26 }, { -43, 25 }, { 0, -50 } }
local PULSE_SECONDS, PULSE_SCALE = 0.4, 2.5

local function lerp(a, b, t) return a + (b - a) * t end

local function layer(h, view, material, x, y, w, hgt, rot, rgb, alpha)
    if alpha <= 0.004 then return end
    local s = view.scale
    local c, sn = view.cos, view.sin
    local px = view.cx + (x * c - y * sn) * s
    local py = view.cy + (x * sn + y * c) * s
    h.image_rot(px - w * s * 0.5, py - hgt * s * 0.5, w * s, hgt * s, rot + view.turn, material,
                { rgb[1], rgb[2], rgb[3], alpha })
end

local function sprite(h, view, kind, gx, gy, fx, fy, rot, level, alpha, size)
    local sp = SPRITE[kind]
    local k = size or 1.0
    local shade = lerp(DIM_RGB_SCALE, 1.0, level)
    local glow_rgb = { GLOW_RGB[1] * shade, GLOW_RGB[2] * shade, GLOW_RGB[3] * shade }
    local face_rgb = { BASE_RGB[1] * shade, BASE_RGB[2] * shade, BASE_RGB[3] * shade }
    layer(h, view, sp.glow, gx, gy, sp.gw * k, sp.gh * k, rot, glow_rgb, lerp(DIM_GLOW, GLOW_ALPHA, level) * alpha)
    layer(h, view, sp.front, fx, fy, sp.fw * k, sp.fh * k, rot, face_rgb, lerp(DIM_FRONT, 1.0, level) * alpha)
end

local function ring(h, view, sections, arc_kind)
    local kind = arc_kind or "arc"
    for i = 1, #sections do
        local r = sections[i]
        sprite(h, view, kind, r[1], r[2], r[3], r[4], r[5], 1.0, 1.0)
    end
end

local function draw_sticky_reticle(h, view, st, mastered)
    local zoom = clamp(tonumber(st.zoom_fraction) or 0, 0, 1)
    local pips = mastered and STICKY_MASTERED_PIPS or STICKY_PIPS
    local sections = mastered and STICKY_MASTERED_RING or STICKY_RING
    local arc_kind = mastered and "arc_mastered" or "arc"
    local ready, _spent, returning, progress = sticky_pip_state(st, #pips)

    ring(h, view, sections, arc_kind)
    for i = 1, #pips do
        local p = pips[i]
        local lit = (i <= ready) and 1.0 or 0.0
        local pin_level = lit
        if i == returning then
            pin_level = 0.2 + 0.8 * math.abs(math.sin(now() * math.pi * 1.5))
        end
        sprite(h, view, "pin", p[1], p[2], p[1], p[2], p[7], pin_level, 1.0 - zoom)
        local hip_level = (i == returning) and progress or 0.0
        local cx, cy = lerp(p[3], p[5], zoom), lerp(p[4], p[6], zoom)
        sprite(h, view, "chevron", cx, cy, cx, cy, p[7], lerp(hip_level, lit, zoom), 1.0)
    end
end

local function draw_fullauto_reticle(h, view, st)
    local zoom = clamp(tonumber(st.zoom_fraction) or 0, 0, 1)
    local charge = clamp(tonumber(st.charge) or 0, 0, 1) * zoom
    local turned = {
        cx = view.cx, cy = view.cy, scale = view.scale, turn = 0, cos = 1, sin = 0,
    }
    if zoom > 0 then
        local a = (tonumber(st.spin_degs) or 0) % 360
        turned.turn = a
        turned.cos, turned.sin = math.cos(math.rad(a)), math.sin(math.rad(a))
    end

    ring(h, turned, FULLAUTO_RING)
    local sp = SPRITE.barrel
    for i = 1, #FULLAUTO_PIPS do
        local p = FULLAUTO_PIPS[i]
        local alpha = lerp(0.5, 1.0, charge)
        if charge >= 0.999 then
            local t = (now() % PULSE_SECONDS) / PULSE_SECONDS
            layer(h, turned, sp.glow, p[1], p[2], sp.gw * lerp(1.0, PULSE_SCALE, t), sp.gh * lerp(1.0, PULSE_SCALE, t),
                  0, GLOW_RGB, (1.0 - t) * GLOW_ALPHA)
            layer(h, turned, sp.glow, p[1], p[2], sp.gw, sp.gh, 0, GLOW_RGB, GLOW_ALPHA)
        end
        layer(h, turned, sp.glow, p[1], p[2], sp.gw, sp.gh, 0, GLOW_RGB, GLOW_ALPHA * alpha)
        layer(h, turned, sp.front, p[1], p[2], sp.fw, sp.fh, 0, BASE_RGB, alpha)
    end
end

on.hud_paint("eternal_cs_hud", function(hud)
    local ply = resolve_local_player()
    local st = (ply and ply:alive()) and ply:weapon_state() or nil
    local variant = st and st.weapon and weapon_variant(st.weapon) or nil
    if not uses_custom_reticle(variant) then
        sync_stock_reticle(false)
        return
    end
    sync_stock_reticle(true)

    local view = {
        cx = hud.width * 0.5, cy = hud.height * 0.5,
        scale = hud.height / STAGE_HEIGHT,
        turn = 0, cos = 1, sin = 0,
    }
    if variant == "sticky" then
        draw_sticky_reticle(hud, view, st, false)
    elseif variant == "sticky_mastered" then
        draw_sticky_reticle(hud, view, st, true)
    else
        draw_fullauto_reticle(hud, view, st)
    end
end)

on.map_end(function()
    sync_stock_reticle(false)
    last_swap_time = {}
    last_fullauto_fire = {}
    last_sticky_ready = {}
    last_sticky_overheated = {}
    pending_sticky_reload_at = {}
    last_fullauto_zoomed = {}
end)

return true
