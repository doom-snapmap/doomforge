local recoil = require("kick")
local hud = require("hud")

local M = {}

local recipes = {}
local owned = {}
local remote
local controls = setmetatable({}, {__mode = "k"})
local recoil_state = setmetatable({}, {__mode = "k"})
local sim_recoil = setmetatable({}, {__mode = "k"})
local native_kick_active = setmetatable({}, {__mode = "k"})
local remote_shift_by_peer = {}
local client_last_shift = false
local pending_last_shot = nil

local has_tesla, has_flame = false, false
local tesla_by_proj = {}
local tesla_by_dmg = {}
local burn_by_dmg = {}
local flame_by_weapon = {}

local core_installed = false
local tesla_installed = false
local flame_installed = false

local burning = setmetatable({}, {__mode = "k"})
local shocked = setmetatable({}, {__mode = "k"})
local in_script_damage = false

local function is_client_realm()
    return type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true
end

local function is_multiplayer_session()
    return type(net) == "table" and type(net.is_multiplayer) == "function" and net.is_multiplayer() == true
end

local function resolve_local_player()
    return player.local_player()
end

local function is_local_player(ply)
    if not ply then return false end
    local lp = resolve_local_player()
    if lp ~= nil then return ply == lp end
    if is_client_realm() then return false end
    if type(net) == "table" and type(net.player_peer) == "function" and type(net.local_peer) == "function" then
        if not is_multiplayer_session() then return true end
        local ok, ppeer = pcall(net.player_peer, ply)
        return ok and ppeer == net.local_peer()
    end
    return true
end

local function broadcast_remote(channel, payload)
    if not is_multiplayer_session() or type(net) ~= "table" then return false end
    return net.send("remote", channel, payload)
end

local function send_client_shift(down)
    if down ~= client_last_shift and net.send("host", "waw_shift", down) then
        client_last_shift = down
    end
end

local switch_buttons = {"CHANGEWEAPON", "WEAP_NEXT", "WEAP_PREV"}
for slot = 0, 9 do switch_buttons[#switch_buttons + 1] = "WEAP_" .. slot end

local function switch_or_melee(cmd)
    if cmd:held("MELEE") then return true end
    for _, button in ipairs(switch_buttons) do
        if cmd:held(button) then return true end
    end
    return false
end

-- The source enter, loop and exit nodes own their subsequent transitions.
local hold_state = {return_to_idle = false}
local interrupt_reload = {interrupt_path = 2, interrupt_blend = 1, return_to_idle = false}

local function request_node(ply, control, node, target, options)
    if control.from == node and control.to == target then return true end
    if ply.hands_play_action and ply:hands_play_action("*/" .. target, options or hold_state) then
        control.from, control.to = node, target
        return true
    end
    return false
end

local function is_reloading(hands)
    return hands and (hands.node == "reload" or hands.node == "reloadfromempty"
                      or hands.node == "reloadinto" or hands.node == "reloadout"
                      or hands.node == "reloadoutfromempty"
                      or hands.state == "reloading" or hands.state == "reloading_double") or false
end

local function handle_input(ply, cmd, control, recipe, loaded, capacity, reserve, shift_held)
    local hands = ply.hands_state and ply:hands_state() or nil
    if not hands or (hands.weapon and hands.weapon ~= control.weapon) then return end
    local node = hands.node
    local busy = is_reloading(hands)
    local moving = cmd.forward ~= 0 or cmd.right ~= 0
    -- In SnapMap bindset 2, R is bound to _sprint (BUTTON_SPRINT). Dedicate R
    -- strictly to reload and bind sprint strictly to Shift (or stock WALK if rebound).
    local reload_pressed = cmd.pressed and (cmd:pressed("RELOAD") or
                           (not shift_held and cmd:pressed("SPRINT"))) or false
    local can_reload
    if recipe.overheat then
        can_reload = false
    elseif recipe.no_partial_reload then
        can_reload = (loaded == 0) and (reserve > 0)
        if loaded > 0 and cmd:held("RELOAD") then
            cmd:clear_button("RELOAD")
        end
    else
        can_reload = loaded < capacity and reserve > 0
    end
    if cmd.inhibited or switch_or_melee(cmd) then
        control.clip = loaded
        control.reload = nil
        control.ads_fire_hold = nil
        return
    end
    -- Authentic CoD:WaW adsFire behavior (Panzerschreck, Bazooka): pressing primary
    -- fire from the hip raises sights to full ADS before releasing the rocket.
    if recipe.ads_fire_only and not busy then
        local w = ply.weapon_state and ply:weapon_state() or nil
        local zf = (w and type(w.zoom_fraction) == "number") and w.zoom_fraction or 0
        if cmd:held("PRIMARY") and loaded > 0 then
            if zf < 0.92 then
                cmd:clear_button("PRIMARY")
                cmd:set_button("ZOOM")
                control.ads_fire_hold = true
            elseif control.ads_fire_hold then
                cmd:set_button("ZOOM")
            end
        else
            control.ads_fire_hold = nil
        end
    else
        control.ads_fire_hold = nil
    end
    if reload_pressed and can_reload then
        control.reload = true
    end
    local sprint = shift_held and moving and not control.reload and not reload_pressed
                   and not cmd:held("PRIMARY") and not cmd:held("ZOOM") and not cmd:held("ALTFIRE")
    if cmd:held("WALK") then cmd:clear_button("WALK") end
    if sprint then
        cmd:set_button("SPRINT")
    elseif cmd:held("SPRINT") then
        cmd:clear_button("SPRINT")
    end

    local target
    local sprinting_hands = (node == "sprint_in" or node == "sprint" or node == "sprint_out")
    if node == "sprint_out" then target = "idle"
    elseif node == "sprint_in" then target = sprint and "sprint" or "sprint_out"
    elseif node == "sprint" then target = not sprint and "sprint_out" or nil
    elseif sprint and (busy or node == "idle" or node == "shoot" or node == "shoot_again" or node == "dryfire") then
        target = "sprint_in"
    end
    -- Suppress PRIMARY while weapon hands are lowered in sprint or pulling up out of sprint;
    -- otherwise idWeapon (which stays WEAPON_READY during Lua-driven sprint states) re-triggers
    -- fire/ignition sounds every tick while sprint_out raises back to idle.
    if sprinting_hands or target == "sprint_in" or target == "sprint_out" then
        if cmd:held("PRIMARY") then cmd:clear_button("PRIMARY") end
    end
    if target then
        local interrupt = busy and target == "sprint_in" and interrupt_reload or nil
        if request_node(ply, control, node, target, interrupt) then control.sprinting = true end
    elseif node ~= "sprint" then
        control.from, control.to = nil, nil
        local auto = (not recipe.overheat) and loaded == 0
                     and (control.clip ~= 0 or (cmd.pressed and cmd:pressed("PRIMARY")) or control.sprinting)
        if not busy and can_reload and (control.reload or auto) then
            -- Preserve the engine's reload edge for Co-op, including remapped R
            -- and empty-clip reloads. Only the animation event commits rounds.
            if is_client_realm() then cmd:set_button("RELOAD") end
            if ply.hands_play_action then ply:hands_play_action("reload") end
        end
        control.sprinting, control.reload = nil, nil
    end
    control.clip = loaded
    if cmd:held("ALTFIRE") then
        cmd:clear_button("ALTFIRE")
        cmd:set_button("ZOOM")
    end
end

local function telemetry(ply, weapon, recipe)
    local data = {title=recipe.title, icon=recipe.hud_icon}
    if recipe.overheat then
        local w = ply:weapon_state() or {}
        data.mode, data.heat = "heat", math.max(0, math.min(1, w.heat or 0))
        data.overheated = not not w.overheated
        data.ready = not data.overheated
        data.cooldown_frac = w.cooling_frac
    else
        local loaded, capacity, reserve = ply:weapon_magazine()
        if loaded == nil then return end
        local hands = ply:hands_state() or {}
        data.mode, data.clip, data.clip_size, data.reserve = "magazine", loaded, capacity, reserve
        data.reloading = hands.pending_action == "reload" or is_reloading(hands)
        data.low, data.empty = loaded <= capacity * recipe.warning, loaded == 0
    end
    return data
end

local function magazine_recipe(weapon)
    if type(weapon) ~= "string" then return nil end
    for path, recipe in pairs(recipes) do
        if weapon:sub(-#path) == path then
            if not owned[path] then
                local d = decl("weapon", path)
                owned[path] = (type(d) == "userdata" or type(d) == "table") and d.name and type(d.name) == "function"
                              and d:name() or (type(d) == "table" and d.name) or path
            end
            if weapon == owned[path] or weapon == path then return recipe end
        end
    end
end

local function clear_view_kick(ply)
    sim_recoil[ply] = nil
    if native_kick_active[ply] then
        native_kick_active[ply] = nil
        if ply and ply.set_view_kick then pcall(ply.set_view_kick, ply) end
    end
end

local function drive_native_view_kick(ply, weapon, recipe)
    if not ply or not ply.set_view_kick or not ply.weapon_state or not recipe.kick then return end
    local w = ply:weapon_state()
    if not w or w.shot_count == nil then return end
    local t = type(now) == "function" and now() or 0
    local sr = sim_recoil[ply]
    if not sr or sr.weapon ~= weapon then
        sim_recoil[ply] = recoil.new(weapon, w.shot_count, t)
        local ok, res = pcall(ply.set_view_kick, ply)
        if ok and res ~= false then native_kick_active[ply] = true end
        return
    end
    local zf = type(w.zoom_fraction) == "number" and w.zoom_fraction or 0
    local k, reset = recoil.step(sr, recipe.kick, zf, w.shot_count, t)
    if reset then
        sim_recoil[ply] = recoil.new(weapon, w.shot_count, t)
        pcall(ply.set_view_kick, ply)
    elseif k then
        local ok, res
        if k.p == 0 and k.y == 0 and k.roll == 0 then
            ok, res = pcall(ply.set_view_kick, ply)
        else
            ok, res = pcall(ply.set_view_kick, ply, {pitch = k.p, yaw = k.y, roll = k.roll})
        end
        if ok and res ~= false then native_kick_active[ply] = true end
    end
end

-- Wunderwaffe DG-2 / DG-3 JZ 3D chain-lightning beams (zero-entity idRibbon2, client-rendered, co-op synced)
local active_arcs = {}

local function live_chest_pos(ent, fallback)
    if ent and ent.position and (not ent.alive or ent:alive()) then
        local ok, p = pcall(ent.position, ent)
        if ok and p then return {x = p.x, y = p.y, z = p.z + 44} end
    end
    return fallback
end

local function find_entity_near_chest(pt)
    if not pt then return nil end
    local px, py, pz = pt.x or pt[1], pt.y or pt[2], pt.z or pt[3]
    if not px or not py or not pz then return nil end
    local best, best_d2 = nil, 84 * 84
    local ok_list, list = pcall(entity.all)
    if not ok_list or type(list) ~= "table" then return nil end
    for _, ent in ipairs(list) do
        if ent and (not ent.is_player or not ent:is_player()) and (not ent.alive or ent:alive()) and ent.position then
            local ok_p, p = pcall(ent.position, ent)
            if ok_p and p then
                local dx, dy, dz = p.x - px, p.y - py, (p.z + 44) - pz
                local d2 = dx * dx + dy * dy + dz * dz
                if d2 < best_d2 then
                    best, best_d2 = ent, d2
                end
            end
        end
    end
    return best
end

local function push_arc(a, b, color, ent_a, ent_b, arc_beam)
    local t = type(now) == "function" and now() or 0
    active_arcs[#active_arcs + 1] = {
        a = a, b = b, ent_a = ent_a, ent_b = ent_b,
        beam = arc_beam,
        color = color or {0.35, 0.88, 1.0, 1.0},
        expires = t + 0.82,
    }
end

local function jitter_polyline(a, b, segs, amp)
    local pts = {}
    local ax, ay, az = a.x or a[1], a.y or a[2], a.z or a[3]
    local bx, by, bz = b.x or b[1], b.y or b[2], b.z or b[3]
    for k = 0, segs do
        local f = k / segs
        local j = (k == 0 or k == segs) and 0 or (amp * math.sin(f * math.pi))
        pts[#pts + 1] = {
            ax + (bx - ax) * f + j * (math.random() * 2 - 1),
            ay + (by - ay) * f + j * (math.random() * 2 - 1),
            az + (bz - az) * f + j * (math.random() * 2 - 1),
        }
    end
    return pts
end

-- The renderer takes one pair of endpoints per beam. Keep the jittered path.
local function draw_arc(decl_name, points, color)
    local opts = {color = color}
    for i = 2, #points do
        if not render.draw_beam(points[i-1], points[i], decl_name, opts) then return false end
    end
    return true
end

local function draw_active_arcs(t)
    if #active_arcs == 0 or type(render.draw_beam) ~= "function" then return end
    local keep = {}
    for i = 1, #active_arcs do
        local arc = active_arcs[i]
        local alive_a = arc.ent_a and arc.ent_a.alive and arc.ent_a:alive()
        local alive_b = arc.ent_b and arc.ent_b.alive and arc.ent_b:alive()
        local any_ent = (arc.ent_a ~= nil) or (arc.ent_b ~= nil)
        local expired_dead = any_ent and (not alive_a) and (not alive_b) and (t > (arc.expires - 0.55))
        if t < arc.expires and not expired_dead then
            keep[#keep + 1] = arc
            local pa = live_chest_pos(arc.ent_a, arc.a)
            local pb = live_chest_pos(arc.ent_b, arc.b)
            local alpha = math.max(0.18, (arc.expires - t) / 0.82)
            local col = {arc.color[1], arc.color[2], arc.color[3], alpha}
            local pts1 = jitter_polyline(pa, pb, 10, 14)
            local ok, drawn = false, false
            if type(arc.beam) == "string" and arc.beam ~= "" then
                ok, drawn = pcall(draw_arc, arc.beam, pts1, col)
            end
            if not ok or not drawn then
                ok, drawn = pcall(draw_arc, "arccannon", pts1, col)
            end
            if not ok or not drawn then
                pcall(draw_arc, "lightning_3rd_charged", pts1, col)
            end
            local pts2 = jitter_polyline(pa, pb, 8, 22)
            local ok2, drawn2 = pcall(draw_arc, "arccannon_sub", pts2, col)
            if not ok2 or not drawn2 then
                pcall(draw_arc, "lightning_3rd_charged", pts2, col)
            end
        end
    end
    active_arcs = keep
end

local function project_flame_scorch(pos, normal, upgraded)
    if type(render.project_decal) ~= "function" or not pos or not normal then return end
    if upgraded then
        pcall(render.project_decal, "textures/effects/decals/player/ca_mp_freeze_tag_snow_lit", pos, normal, {
            size = 96, depth = 26, lifetime = 26.0, fade_out = 6.0,
            cull = false,
        })
        pcall(render.project_decal, "textures/effects/decals/impacts/mp_mancubus_overheat", pos, normal, {
            size = 76, depth = 28, lifetime = 20.0, fade_out = 6.0,
            emissive_lifetime = 4.0, emissive_tint = {0.12, 0.72, 1.0, 12.0},
            cull = true,
        })
    else
        pcall(render.project_decal, "textures/effects/decals/impacts/ca_mp_flare_rifle_primary", pos, normal, {
            size = 96, depth = 26, lifetime = 26.0, fade_out = 6.0,
            cull = false,
        })
        pcall(render.project_decal, "textures/effects/decals/impacts/mp_mancubus_overheat", pos, normal, {
            size = 76, depth = 28, lifetime = 20.0, fade_out = 6.0,
            emissive_lifetime = 4.0, emissive_tint = {1.0, 0.26, 0.02, 12.0},
            cull = true,
        })
    end
end

local function stop_burn_fx(ent, state)
    if state and state.fx and type(render.stop_effect) == "function" then
        pcall(render.stop_effect, state.fx)
        state.fx = nil
    end
    if not ent then return end
    if type(ent.set_burn) == "function" then
        pcall(ent.set_burn, ent, false)
    elseif type(ent.stop_fx) == "function" then
        pcall(ent.stop_fx, ent, "FX_BURN_1_START")
        pcall(ent.stop_fx, ent, "FX_BURN_2_START")
        pcall(ent.stop_fx, ent, "FX_BURN_3_START")
    end
end

local function stop_shock_fx(ent, state)
    if state and state.fx and type(render.stop_effect) == "function" then
        pcall(render.stop_effect, state.fx)
        state.fx = nil
    end
end

-- Dynamic World at War 4-tick hipfire crosshair driven by live engine spread,
-- movement/sprint state, airborne state, and smooth ADS fade-out.
local xhair_deg, xhair_alpha, xhair_t
local V_HALF_TAN = math.tan(math.rad(29.35)) -- 90 deg horizontal FOV at 16:9

local function draw_scope_overlay(h, recipe, ply)
    if not recipe.scope_material or not ply or not ply.weapon_state then return false end
    local w = ply:weapon_state()
    if not w then return false end
    local zf = type(w.zoom_fraction) == "number" and w.zoom_fraction or 0
    -- Gate strictly on zoom_fraction so the rifle smoothly pulls up into the eye
    -- (matching hideHandsOnZoomDelay) before entering the 1:1 scope overlay.
    if zf < 0.90 then return false end
    local alpha = math.min(1.0, (zf - 0.90) / 0.10)
    local size = h.height
    local left = math.floor((h.width - size) * 0.5)
    local right = left + size
    local black = {0, 0, 0, alpha}
    if left > 0 then
        h.rect(0, 0, left, h.height, black)
        h.rect(right, 0, h.width - right, h.height, black)
    end
    h.image(left, 0, size, size, recipe.scope_material, {1, 1, 1, alpha})
    return true
end

local function draw_crosshair(h, recipe, ply, scale)
    local min_deg = recipe.spread_min or 2.0
    local max_deg = recipe.spread_max or (min_deg + 3.0)
    local w = ply and ply.weapon_state and ply:weapon_state() or nil
    local hands = ply and ply.hands_state and ply:hands_state() or nil
    local node = hands and hands.node or nil
    local sprinting = (node == "sprint" or node == "sprint_in")
    local hidden_state = (node == "melee" or node == "melee_into" or node == "melee_charge"
                          or node == "bringdown" or node == "bringdown_empty")
    local zf = (w and type(w.zoom_fraction) == "number") and w.zoom_fraction or 0
    local target_deg = (w and type(w.spread) == "number" and w.spread >= 0) and w.spread or min_deg
    if sprinting then
        target_deg = math.max(target_deg, max_deg * 1.45)
    end
    if ply and ply.is_on_ground and not ply:is_on_ground() then
        target_deg = target_deg + math.max(1.8, (max_deg - min_deg) * 0.75)
    end
    local target_alpha = hidden_state and 0 or (sprinting and 0.72 or 0.88)
    if zf > 0.02 or (w and w.zoomed) then
        target_alpha = target_alpha * math.max(0, 1 - zf * 1.6)
    end
    local t = type(now) == "function" and now() or nil
    if xhair_deg == nil or not t or not xhair_t or t <= xhair_t then
        xhair_deg = target_deg
        xhair_alpha = target_alpha
    else
        local dt = math.min(0.05, t - xhair_t)
        local spread_rate = target_deg > xhair_deg and 24 or 12
        xhair_deg = xhair_deg + (target_deg - xhair_deg) * math.min(1, dt * spread_rate)
        xhair_alpha = xhair_alpha + (target_alpha - xhair_alpha) * math.min(1, dt * 18)
    end
    xhair_t = t
    if xhair_alpha < 0.02 then return end

    local cx, cy = h.width * 0.5, h.height * 0.5
    local proj = (h.height * 0.5) / V_HALF_TAN
    local gap = math.tan(math.rad(math.max(0.25, xhair_deg))) * proj
    gap = math.max(6 * scale, math.min(130 * scale, gap))
    local len = math.max(6, math.floor(8.5 * scale + 0.5))
    local thick = math.max(2, math.floor(1.8 * scale + 0.5))
    local half_t = thick * 0.5
    local out = 1
    local shadow = {0, 0, 0, xhair_alpha * 0.55}
    local fill = {0.96, 0.98, 1, xhair_alpha}
    local bars = {
        {cx - half_t, cy - gap - len, thick, len},
        {cx - half_t, cy + gap, thick, len},
        {cx - gap - len, cy - half_t, len, thick},
        {cx + gap, cy - half_t, len, thick},
    }
    for i = 1, 4 do
        local b = bars[i]
        h.rect(b[1] - out, b[2] - out, b[3] + 2 * out, b[4] + 2 * out, shadow)
        h.rect(b[1], b[2], b[3], b[4], fill)
    end
end

local function scoped(ctx)
    local w = ctx.player:weapon_state()
    return ctx.recipe.scope_material ~= nil and (w and w.zoom_fraction or 0) >= .90
end

local function cursor(ctx,c)
    local recipe, ply = ctx.recipe, ctx.player
    local h = c.h or c
    if not draw_scope_overlay(h, recipe, ply) then
        draw_crosshair(h, recipe, ply, math.max(.7, h.height / 720))
    end
end

-- Clients without a local magazine use the most recent snapshot for the
-- input remap. The SDK owns replication, retries and clearing on holster.
local function remember_magazine(ctx)
    if not is_client_realm() then return end
    local data = ctx.packet or ctx
    local loaded, capacity, reserve = data.clip or ctx.loaded, data.clip_size or ctx.capacity, data.reserve
    if loaded == nil and ctx.player and ctx.player.weapon_magazine then
        loaded, capacity, reserve = ctx.player:weapon_magazine()
    end
    if loaded ~= nil and capacity and reserve ~= nil then
        remote = {weapon=ctx.weapon, loaded=loaded, capacity=capacity, reserve=reserve}
    elseif remote and remote.weapon ~= ctx.weapon then
        remote = nil
    end
end

local function ensure_core_hooks()
    if core_installed then return end
    core_installed = true

    if on.camera then
        on.camera("source_weapon_zoom", function(ply, view)
            local t = type(now) == "function" and now() or 0
            if pending_last_shot then
                local ev = pending_last_shot
                pending_last_shot = nil
                if audio and type(audio.post_event) == "function" then
                    pcall(audio.post_event, ev, ply)
                end
            end
            if has_tesla then draw_active_arcs(t) end
            local weapon = ply:active_weapon()
            local recipe = magazine_recipe(weapon)
            if not recipe or not ply:alive() or view.drawviewer then recoil_state[ply] = nil; return end
            if ply.retime_weapon_zoom then
                ply:retime_weapon_zoom(recipe.aim_in_ms, recipe.aim_out_ms)
            end
            local w = ply.weapon_state and ply:weapon_state() or nil
            if not w or w.shot_count == nil then return end
            local s = recoil_state[ply]
            if not s or s.weapon ~= weapon then
                recoil_state[ply] = recoil.new(weapon, w.shot_count, t)
                return
            end
            local use_native = native_kick_active[ply] == true
            local result, reset = recoil.frame(s, recipe.kick, w.zoom_fraction, w.shot_count, t, view.angles, use_native)
            if reset then recoil_state[ply] = recoil.new(weapon, w.shot_count, t) end
            return result
        end)
    end

    if is_client_realm() then
        if type(net) == "table" and type(net.on) == "function" then
            net.on("waw_lastshot", function(_, ev)
                if type(ev) == "string" and ev ~= "" then pending_last_shot = ev end
            end)
        end
        if on.before_player_input then
            on.before_player_input("magazine_input", function(ply, cmd)
                local lp = resolve_local_player()
                if lp and ply ~= lp then return end
                local weapon = ply.active_weapon and ply:active_weapon() or nil
                local recipe = magazine_recipe(weapon)
                if not recipe or (ply.alive and not ply:alive()) then
                    clear_view_kick(ply)
                    controls[ply] = nil
                    remote = nil
                    if client_last_shift then send_client_shift(false) end
                    return
                end
                local raw_shift = (cmd.key_held and cmd:key_held("SHIFT")) == true
                send_client_shift(raw_shift)
                if is_local_player(ply) then
                    drive_native_view_kick(ply, weapon, recipe)
                end
                local loaded, capacity, reserve
                if ply.weapon_magazine then
                    loaded, capacity, reserve = ply:weapon_magazine()
                end
                if loaded == nil then
                    if recipe.overheat then
                        loaded, capacity, reserve = 1, 1, 0
                    elseif remote and remote.weapon == weapon and remote.loaded then
                        loaded, capacity, reserve = remote.loaded, remote.capacity, remote.reserve
                    else
                        -- Before magazine state replicates, still protect R from triggering sprint and ALTFIRE -> ZOOM.
                        if cmd.pressed and cmd:pressed("SPRINT") then cmd:clear_button("SPRINT") end
                        if cmd:held("ALTFIRE") then
                            cmd:clear_button("ALTFIRE")
                            cmd:set_button("ZOOM")
                        end
                        return
                    end
                end
                local control = controls[ply]
                if not control or control.weapon ~= weapon then
                    control = {weapon = weapon}
                    controls[ply] = control
                end
                local shift_held = raw_shift or cmd:held("WALK")
                handle_input(ply, cmd, control, recipe, loaded, capacity, reserve, shift_held)
            end)
        end
        if on.map_end then
            on.map_end(function()
                client_last_shift = false
                remote = nil
                active_arcs = {}
            end)
        end
    else
        if type(net) == "table" and type(net.on) == "function" then
            net.on("waw_shift", function(peer, down)
                if type(peer) == "number" and peer >= 0 then
                    remote_shift_by_peer[peer] = (down == true)
                end
            end)
        end
        local function cleanup_all_fx()
            for ent, st in pairs(burning) do
                burning[ent] = nil
                stop_burn_fx(ent, st)
            end
            for ent, st in pairs(shocked) do
                shocked[ent] = nil
                stop_shock_fx(ent, st)
            end
            remote_shift_by_peer = {}
            active_arcs = {}
        end
        if on.map_end then
            on.map_end(cleanup_all_fx)
        end
        if on.kill then
            on.kill("magazine_clear", function(victim)
                clear_view_kick(victim)
                if type(net) == "table" and type(net.player_peer) == "function" then
                    local ok_p, peer = pcall(net.player_peer, victim)
                    if ok_p and type(peer) == "number" and peer >= 0 then
                        remote_shift_by_peer[peer] = nil
                    end
                end
                if burning[victim] then
                    local st = burning[victim]
                    burning[victim] = nil
                    stop_burn_fx(victim, st)
                end
                if shocked[victim] then
                    local st = shocked[victim]
                    shocked[victim] = nil
                    stop_shock_fx(victim, st)
                end
            end)
        end
        if on.before_player_input then
            on.before_player_input("magazine_input", function(ply, cmd)
                local weapon = ply:active_weapon()
                local recipe = magazine_recipe(weapon)
                if not recipe or not ply:alive() then
                    clear_view_kick(ply)
                    controls[ply] = nil
                    return
                end
                local local_ply = is_local_player(ply)
                -- Drive real native weaponKickComponent ONLY on the local player; remote clients run
                -- their own local set_view_kick in their client realm.
                if local_ply then
                    drive_native_view_kick(ply, weapon, recipe)
                end
                local loaded, capacity, reserve = ply:weapon_magazine()
                if loaded == nil then
                    if recipe.overheat then
                        loaded, capacity, reserve = 1, 1, 0
                    else
                        return
                    end
                end
                local control = controls[ply]
                if not control or control.weapon ~= weapon then
                    control = {weapon = weapon}
                    controls[ply] = control
                end
                -- Trigger last-shot sound (e.g. M1 Garand en-bloc clip ping) strictly when a shot
                -- transitions the active clip from > 0 to 0 (never on non-empty rounds or dryfire).
                if recipe.last_shot_event and loaded == 0 and control.clip and control.clip > 0 then
                    if not local_ply and is_multiplayer_session() then
                        net.send(ply, "waw_lastshot", recipe.last_shot_event)
                    else
                        pending_last_shot = recipe.last_shot_event
                    end
                end
                local shift_held
                if local_ply then
                    shift_held = ((cmd.key_held and cmd:key_held("SHIFT")) == true) or cmd:held("WALK")
                else
                    local peer = nil
                    if type(net) == "table" and type(net.player_peer) == "function" then
                        local ok_p, p_idx = pcall(net.player_peer, ply)
                        if ok_p then peer = p_idx end
                    end
                    shift_held = (type(peer) == "number" and remote_shift_by_peer[peer] == true) or cmd:held("WALK")
                end
                handle_input(ply, cmd, control, recipe, loaded, capacity, reserve, shift_held)
            end)
        end
    end

    if type(hud.publish_weapon) == "function" then
        hud.publish_weapon(recipes, {
            channel="waw_wep", state=telemetry, viewmodel=remember_magazine,
            cursor=cursor, exclusive_cursor=scoped,
        })
    else
        hud.weapon_hud({
            key="waw_magazine", channel="waw_hud", weapons=recipes, draw_reticle=cursor,
            extra=function(p,r) return r.overheat and telemetry(p,nil,r) or {} end,
            draw=function(ctx,c)
                remember_magazine(ctx)
                local data = ctx.extra
                local x,y = c:anchor("bottom_right",-190,-68)
                local color = {.89,.95,1,1}
                c:text(x,y,ctx.recipe.title,{color=color,scale=.8})
                local value = data.overheated and "OVERHEATED"
                    or data.heat and string.format("%d%%", math.floor(data.heat*100+.5))
                    or ctx.reloading and "RELOADING"
                    or string.format("%d | %d", ctx.loaded or 0, ctx.reserve or 0)
                c:text(x,y+24,value,{color=color,scale=1.2})
            end,
        })
    end
end

local function ensure_tesla_hooks()
    if tesla_installed then return end
    tesla_installed = true

    if is_client_realm() then
        if type(net) == "table" and type(net.on) == "function" then
            net.on("waw_arc", function(_, v)
                if type(v) == "table" and type(v[1]) == "table" and type(v[2]) == "table" then
                    local pa = {x = v[1][1], y = v[1][2], z = v[1][3]}
                    local pb = {x = v[2][1], y = v[2][2], z = v[2][3]}
                    local ent_a = (v[4] == true) and find_entity_near_chest(pa) or nil
                    local ent_b = (v[5] == true) and find_entity_near_chest(pb) or nil
                    local arc_beam = type(v[6]) == "string" and v[6] or nil
                    push_arc(pa, pb, v[3], ent_a, ent_b, arc_beam)
                end
            end)
        end
        return
    end

    if not (on.projectile_impact or on.before_damage) then return end

    local function match_map(tbl, decl_name)
        if type(decl_name) ~= "string" then return nil end
        for suffix, recipe in pairs(tbl) do
            if decl_name:sub(-#suffix) == suffix then return recipe end
        end
    end
    local function is_chain_target(owner, ent)
        if not ent or ent == owner then return false end
        if ent.alive and not ent:alive() then return false end
        if ent.is_player and ent:is_player() then return false end
        if not ent.monster_type then return false end
        local ok_m, mtype = pcall(ent.monster_type, ent)
        return ok_m and type(mtype) == "string" and mtype ~= ""
    end
    local function chest_pos(ent)
        local p = ent and ent.position and ent:position() or nil
        if not p then return nil end
        return {x = p.x, y = p.y, z = p.z + 44}
    end
    local function dist_sq(a, b)
        local dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
        return dx * dx + dy * dy + dz * dz
    end
    local function seg_dist_sq(p, a, b)
        local abx, aby, abz = b.x - a.x, b.y - a.y, b.z - a.z
        local len2 = abx * abx + aby * aby + abz * abz
        if len2 < 1e-4 then return dist_sq(p, a) end
        local t = ((p.x - a.x) * abx + (p.y - a.y) * aby + (p.z - a.z) * abz) / len2
        if t < 0 then t = 0 elseif t > 1 then t = 1 end
        local cx, cy, cz = a.x + abx * t, a.y + aby * t, a.z + abz * t
        local dx, dy, dz = p.x - cx, p.y - cy, p.z - cz
        return dx * dx + dy * dy + dz * dz
    end
    local function apply_chain_kill(ent, chain_decl, chain_dmg, owner, from_pos)
        in_script_damage = true
        local killed = false
        if type(ent.damage_hit) == "function" then
            local ok, landed = pcall(ent.damage_hit, ent, {
                damage = chain_decl,
                amount = chain_dmg or 100000,
                attacker = owner,
                from = from_pos,
            })
            killed = ok and landed
            if not killed then
                pcall(ent.damage_hit, ent, {
                    archetype = "bfg",
                    amount = chain_dmg or 100000,
                    attacker = owner,
                    from = from_pos,
                })
            end
        elseif type(ent.damage) == "function" then
            pcall(ent.damage, ent, chain_decl, owner, from_pos)
        end
        in_script_damage = false
    end
    local function electrify_target(ent, chain_decl, chain_dmg, owner, from_pos, shock_fx)
        if shock_fx then
            if type(ent.emp_stun) == "function" then
                pcall(ent.emp_stun, ent, true, {fx = false})
            end
            if shocked[ent] then
                stop_shock_fx(ent, shocked[ent])
                shocked[ent] = nil
            end
            if type(render.play_effect) == "function" then
                local ok, fx_ent = pcall(render.play_effect, shock_fx, ent)
                if ok and fx_ent then shocked[ent] = {fx = fx_ent} end
            end
        else
            if type(ent.emp_stun) == "function" then
                pcall(ent.emp_stun, ent, true)
            end
            if type(ent.start_fx) == "function" then
                pcall(ent.start_fx, ent, "FX_PLASMA_STUN")
                pcall(ent.start_fx, ent, "FX_BFG_STUN")
            end
        end
        local total_dmg = chain_dmg or 1200
        local tick1_dmg = math.max(100, math.floor(total_dmg * 0.30 + 0.5))
        local tick2_dmg = math.max(100, total_dmg - tick1_dmg)
        local function finish_shock_if_dead()
            if (not ent or (ent.alive and not ent:alive())) and shocked[ent] then
                local st = shocked[ent]
                shocked[ent] = nil
                stop_shock_fx(ent, st)
            end
        end
        if type(after) == "function" then
            after(0.45, function()
                if ent and (not ent.alive or ent:alive()) and chain_decl then
                    apply_chain_kill(ent, chain_decl, tick1_dmg, owner, from_pos)
                end
                finish_shock_if_dead()
            end)
            after(0.95, function()
                if ent and (not ent.alive or ent:alive()) and chain_decl then
                    apply_chain_kill(ent, chain_decl, tick2_dmg, owner, from_pos)
                end
                finish_shock_if_dead()
            end)
            after(1.45, function()
                if shocked[ent] then
                    local st = shocked[ent]
                    shocked[ent] = nil
                    stop_shock_fx(ent, st)
                end
                if ent and (not ent.alive or ent:alive()) and type(ent.emp_stun) == "function" then
                    pcall(ent.emp_stun, ent, false)
                end
            end)
        elseif chain_decl then
            apply_chain_kill(ent, chain_decl, total_dmg, owner, from_pos)
            finish_shock_if_dead()
        end
    end
    local last_chain_at = setmetatable({}, {__mode = "k"})
    local function launch_tesla_chain(owner, first_ent, origin, recipe)
        local t = type(now) == "function" and now() or 0
        local key = owner or "world"
        if last_chain_at[key] and (t - last_chain_at[key]) < 0.22 then return end
        last_chain_at[key] = t
        local visited = {}
        local function is_visited(e)
            for i = 1, #visited do
                if visited[i] == e then return true end
            end
            return false
        end
        local function mark_visited(e)
            if e and not is_visited(e) then visited[#visited + 1] = e end
        end
        local cur_ent = first_ent
        local max_chains = recipe.tesla.max_chains or 10
        local radius = recipe.tesla.radius or 400
        local decay = recipe.tesla.radius_decay or 27
        local chain_decl = recipe.tesla.chain_decl or recipe.damage_decl
        local chain_dmg = recipe.tesla.chain_dmg or 100000
        local arc_color = recipe.tesla.color or {0.35, 0.88, 1.0, 1.0}
        local arc_beam = recipe.tesla.arc_beam
        local shock_fx = recipe.tesla.shock_fx
        local mp = (owner and owner.weapon_muzzle_pos) and owner:weapon_muzzle_pos() or nil
        if not origin and cur_ent and cur_ent.position then origin = cur_ent:position() end
        if not origin then return end
        if not is_chain_target(owner, cur_ent) and type(physics.entities_near) == "function" then
            local best_d2 = 160 * 160
            local probes = {origin}
            if mp then
                local dx, dy, dz = origin.x - mp.x, origin.y - mp.y, origin.z - mp.z
                local len = math.sqrt(dx * dx + dy * dy + dz * dz)
                local steps = math.min(6, math.max(1, math.floor(len / 240)))
                for s = 1, steps do
                    local f = s / (steps + 1)
                    probes[#probes + 1] = {x = mp.x + dx * f, y = mp.y + dy * f, z = mp.z + dz * f}
                end
            end
            local seen_cand = {}
            for _, probe in ipairs(probes) do
                for _, cand in ipairs(physics.entities_near(probe, 200)) do
                    if not seen_cand[cand] and is_chain_target(owner, cand) then
                        seen_cand[cand] = true
                        local cpos = chest_pos(cand)
                        if cpos then
                            local d2 = dist_sq(cpos, origin)
                            if mp then
                                local sd2 = seg_dist_sq(cpos, mp, origin)
                                if sd2 < 96 * 96 and sd2 < d2 then d2 = sd2 end
                            end
                            if d2 < best_d2 then
                                best_d2 = d2
                                cur_ent = cand
                            end
                        end
                    end
                end
            end
        end
        local cur_pos = origin
        if is_chain_target(owner, cur_ent) then
            mark_visited(cur_ent)
            cur_pos = chest_pos(cur_ent) or origin
            electrify_target(cur_ent, chain_decl, chain_dmg, owner, mp or origin, shock_fx)
            if mp then
                push_arc(mp, cur_pos, arc_color, nil, cur_ent, arc_beam)
                broadcast_remote("waw_arc", {{mp.x, mp.y, mp.z}, {cur_pos.x, cur_pos.y, cur_pos.z}, arc_color, false, true, arc_beam})
            end
        end
        local function step(hop, from_pos, from_ent)
            local hop_r = math.max(96, radius - (hop - 1) * decay)
            if hop > max_chains or type(physics.entities_near) ~= "function" then return end
            local best, best_pos, best_d2 = nil, nil, hop_r * hop_r
            for _, cand in ipairs(physics.entities_near(from_pos, hop_r)) do
                if not is_visited(cand) and is_chain_target(owner, cand) then
                    local cpos = chest_pos(cand)
                    if cpos then
                        local d2 = dist_sq(cpos, from_pos)
                        if d2 < best_d2 then
                            best, best_pos, best_d2 = cand, cpos, d2
                        end
                    end
                end
            end
            if not best then return end
            mark_visited(best)
            electrify_target(best, chain_decl, chain_dmg, owner, from_pos, shock_fx)
            push_arc(from_pos, best_pos, arc_color, from_ent, best, arc_beam)
            broadcast_remote("waw_arc", {{from_pos.x, from_pos.y, from_pos.z}, {best_pos.x, best_pos.y, best_pos.z}, arc_color, from_ent ~= nil, true, arc_beam})
            if type(after) == "function" then
                after(0.08, function() step(hop + 1, best_pos, best) end)
            else
                step(hop + 1, best_pos, best)
            end
        end
        if type(after) == "function" then
            after(0.05, function() step(1, cur_pos, cur_ent) end)
        else
            step(1, cur_pos, cur_ent)
        end
    end
    if on.before_damage then
        on.before_damage("waw_tesla_damage_chain", function(target, info)
            if in_script_damage or not target or not info then return end
            local dname = info.damage or info.decl
            local recipe = match_map(tesla_by_dmg, dname)
            if not recipe then return end
            local owner = info.attacker
            if not is_chain_target(owner, target) then return end
            launch_tesla_chain(owner, target, target.position and target:position() or nil, recipe)
        end)
    end
    if on.projectile_impact then
        on.projectile_impact("waw_tesla_chain", function(_, info)
            if not info or not info.decl then return end
            local recipe = match_map(tesla_by_proj, info.decl)
            if not recipe then return end
            launch_tesla_chain(info.owner, info.victim, info.point, recipe)
        end)
    end
end

local function ensure_flame_hooks()
    if flame_installed then return end
    flame_installed = true

    if is_client_realm() then
        if type(net) == "table" and type(net.on) == "function" then
            net.on("waw_scorch", function(_, v)
                if type(v) == "table" and type(v[1]) == "table" and type(v[2]) == "table" then
                    local pos = {x = v[1][1], y = v[1][2], z = v[1][3]}
                    local normal = {x = v[2][1], y = v[2][2], z = v[2][3]}
                    project_flame_scorch(pos, normal, v[3] == true)
                end
            end)
        end
        return
    end

    if not (on.before_damage or on.weapon_fire) then return end

    local LARGE_MONSTERS = {
        AI_MONSTER_BARON = true,
        AI_MONSTER_MANCUBUS = true,
        AI_MONSTER_CYBERMANCUBUS = true,
        AI_MONSTER_CYBERDEMON = true,
        AI_MONSTER_SPIDERMASTERMIND = true,
        AI_MONSTER_PINKY = true,
        AI_MONSTER_SPECTRE = true,
    }
    local MEDIUM_MONSTERS = {
        AI_MONSTER_HELLKNIGHT = true,
        AI_MONSTER_REVENANT = true,
        AI_MONSTER_CACODEMON = true,
        AI_MONSTER_PROWLER = true,
        AI_MONSTER_SUMMONER = true,
        AI_MONSTER_HARVESTER = true,
        AI_MONSTER_HELLRAZOR = true,
    }
    local SMALL_MONSTERS = {
        AI_MONSTER_IMP = true,
        AI_MONSTER_LOSTSOUL = true,
        AI_MONSTER_ZOMBIE_EARTH = true,
        AI_MONSTER_ZOMBIE_T1_SCREECHER = true,
        AI_MONSTER_ZOMBIE_HELL = true,
        AI_MONSTER_POSSESSED_SCIENTIST = true,
        AI_MONSTER_POSSESSED_WORKER = true,
        AI_MONSTER_POSSESSED_SOLDIER = true,
        AI_MONSTER_POSSESSED_SECURITY = true,
    }
    local function burn_fx_for_target(target, burn_cfg)
        if target then
            if target.position and target.tag then
                local ok_p, pos = pcall(target.position, target)
                if ok_p and pos then
                    for _, tag_name in ipairs({"head", "neck", "spine2"}) do
                        local ok_t, tpos = pcall(target.tag, target, tag_name)
                        if ok_t and tpos and type(tpos.z) == "number" then
                            local dz = tpos.z - pos.z
                            if dz >= 90 then return burn_cfg.fx_large, 84
                            elseif dz >= 68 then return burn_cfg.fx_medium, 68
                            elseif dz > 10 then return burn_cfg.fx_small, 54 end
                        end
                    end
                end
            end
            if target.monster_type then
                local ok_m, mtype = pcall(target.monster_type, target)
                if ok_m and type(mtype) == "string" then
                    if LARGE_MONSTERS[mtype] then return burn_cfg.fx_large, 84 end
                    if MEDIUM_MONSTERS[mtype] then return burn_cfg.fx_medium, 68 end
                    if SMALL_MONSTERS[mtype] then return burn_cfg.fx_small, 54 end
                end
            end
            if target.max_health then
                local ok_h, mh = pcall(target.max_health, target)
                if ok_h and type(mh) == "number" then
                    if mh >= 2000 then return burn_cfg.fx_large, 84
                    elseif mh >= 500 then return burn_cfg.fx_medium, 68
                    else return burn_cfg.fx_small, 54 end
                end
            end
        end
        return burn_cfg.fx_medium, 68
    end
    local function is_burnable_demon(attacker, ent)
        if not ent or ent == attacker then return false end
        if ent.alive and not ent:alive() then return false end
        if ent.is_player and ent:is_player() then return false end
        if not ent.monster_type then return false end
        local ok_m, mtype = pcall(ent.monster_type, ent)
        return ok_m and type(mtype) == "string" and mtype ~= ""
    end
    local function trigger_burn_pain(target, dmg)
        if not target or not target.request_pain then return end
        local cur_pain = target.pain and select(2, pcall(target.pain, target)) or nil
        if cur_pain == "PAIN_STAGGER" or cur_pain == "PAIN_STAGGER_VULNERABLE" then return end
        for _, reaction in ipairs({"PAIN_FALTER", "PAIN_FALTER_LIGHT", "PAIN_TWITCH_HEAVY", "PAIN_TWITCH"}) do
            local ok, started = pcall(target.request_pain, target, reaction, dmg)
            if ok and started then return end
        end
    end
    local function ignite_target(target, attacker, burn_cfg)
        if not burn_cfg or not is_burnable_demon(attacker, target) or type(after) ~= "function" then return end
        local state = burning[target]
        if state then
            state.ticks = 10
            if type(target.set_burn) == "function" then
                pcall(target.set_burn, target, true, {intensity = 0.85, rate = 0.0, attacker = attacker})
            end
            return
        end
        local active_burns = 0
        for _ in pairs(burning) do active_burns = active_burns + 1 end
        if active_burns >= 16 then return end
        local fx_ent_name, spread_radius = burn_fx_for_target(target, burn_cfg)
        state = {ticks = 10, pain_cd = 0, spread_radius = spread_radius}
        burning[target] = state
        if type(target.set_burn) == "function" then
            pcall(target.set_burn, target, true, {intensity = 0.85, rate = 0.0, attacker = attacker})
        elseif type(target.start_fx) == "function" then
            pcall(target.start_fx, target, "FX_BURN_2_START")
            pcall(target.start_fx, target, "FX_BURN_3_START")
            pcall(target.start_fx, target, "FX_BURN_ACQUIRE")
        end
        if fx_ent_name and type(render.play_effect) == "function" then
            local ok, fx_ent = pcall(render.play_effect, fx_ent_name, target, {owner = attacker})
            if ok and fx_ent then state.fx = fx_ent end
        end
        trigger_burn_pain(target, burn_cfg.dmg)
        local function tick()
            if not burning[target] or state.ticks <= 0 or (target.alive and not target:alive()) then
                burning[target] = nil
                stop_burn_fx(target, state)
                return
            end
            state.ticks = state.ticks - 1
            state.pain_cd = state.pain_cd + 1
            local tick_dmg = burn_cfg.dmg
            if target.max_health then
                local ok_mh, mh = pcall(target.max_health, target)
                if ok_mh and type(mh) == "number" and mh > 0 then
                    local pct = math.min(180, math.floor(mh * (burn_cfg.upgraded and 0.16 or 0.12)))
                    if pct > tick_dmg then tick_dmg = pct end
                end
            end
            in_script_damage = true
            if type(target.damage_hit) == "function" then
                local ok, landed = pcall(target.damage_hit, target, {
                    damage = burn_cfg.decl,
                    amount = tick_dmg,
                    attacker = attacker,
                    falter = false,
                })
                if not (ok and landed) then
                    pcall(target.damage_hit, target, {
                        archetype = "fire",
                        amount = tick_dmg,
                        attacker = attacker,
                        falter = false,
                    })
                end
            end
            in_script_damage = false
            if target.alive and not target:alive() then
                burning[target] = nil
                stop_burn_fx(target, state)
                return
            end
            if type(physics.entities_near) == "function" and target.position then
                local ok_p, tpos = pcall(target.position, target)
                if ok_p and tpos then
                    for _, cand in ipairs(physics.entities_near(tpos, state.spread_radius or 68)) do
                        if cand ~= target and not burning[cand] and is_burnable_demon(attacker, cand) then
                            ignite_target(cand, attacker, burn_cfg)
                        end
                    end
                end
            end
            if state.pain_cd >= 3 then
                state.pain_cd = 0
                trigger_burn_pain(target, tick_dmg)
            end
            after(0.50, tick)
        end
        after(0.50, tick)
    end
    if on.before_damage then
        on.before_damage("waw_flame_dot", function(target, info)
            if in_script_damage then return end
            local dname = info and (info.damage or info.decl) or nil
            if not target or type(dname) ~= "string" then return end
            local burn_cfg
            for suffix, cfg in pairs(burn_by_dmg) do
                if dname:sub(-#suffix) == suffix then burn_cfg = cfg; break end
            end
            if not burn_cfg then return end
            ignite_target(target, info.attacker, burn_cfg)
        end)
    end
    if on.weapon_fire and type(physics.trace) == "function" then
        local last_scorch_at = setmetatable({}, {__mode = "k"})
        local last_scorch_pos = setmetatable({}, {__mode = "k"})
        on.weapon_fire("waw_flame_scorch", function(ply, weapon)
            if not ply or type(weapon) ~= "string" then return end
            local burn_cfg
            for suffix, cfg in pairs(flame_by_weapon) do
                if weapon:sub(-#suffix) == suffix then burn_cfg = cfg; break end
            end
            if not burn_cfg then return end
            local t = type(now) == "function" and now() or 0
            local want_scorch = (not last_scorch_at[ply]) or (t - last_scorch_at[ply]) >= 0.14
            local mp, mdir
            if ply.weapon_muzzle_pos then
                mp, mdir = ply:weapon_muzzle_pos()
            end
            if not mp or not mdir then
                local p = ply.position and ply:position() or nil
                local ang = ply.view_angles and ply:view_angles() or nil
                if not p or not ang then return end
                local pr = math.rad(ang.pitch or 0)
                local yr = math.rad(ang.yaw or 0)
                local cp = math.cos(pr)
                mp = {x = p.x, y = p.y, z = p.z + 58}
                mdir = {x = cp * math.cos(yr), y = cp * math.sin(yr), z = -math.sin(pr)}
            end
            local to = {x = mp.x + mdir.x * 720, y = mp.y + mdir.y * 720, z = mp.z + mdir.z * 720}
            local hit = physics.trace(mp, to, {radius = 8, ignore = ply})
            if hit and hit.entity and is_burnable_demon(ply, hit.entity) then
                ignite_target(hit.entity, ply, burn_cfg)
            elseif hit and hit.position and hit.normal and want_scorch then
                local prev = last_scorch_pos[ply]
                local far = true
                if prev then
                    local dx = hit.position.x - prev.x
                    local dy = hit.position.y - prev.y
                    local dz = hit.position.z - prev.z
                    far = (dx * dx + dy * dy + dz * dz) >= (34 * 34)
                end
                if far then
                    last_scorch_at[ply] = t
                    last_scorch_pos[ply] = {x = hit.position.x, y = hit.position.y, z = hit.position.z}
                    project_flame_scorch(hit.position, hit.normal, burn_cfg.upgraded)
                    broadcast_remote("waw_scorch", {
                        {hit.position.x, hit.position.y, hit.position.z},
                        {hit.normal.x, hit.normal.y, hit.normal.z},
                        burn_cfg.upgraded == true,
                    })
                end
            end
        end)
    end
end

function M.register(path, recipe)
    assert(type(path) == "string" and path ~= "", "waw_weapon.register requires a weapon decl path")
    assert(type(recipe) == "table", "waw_weapon.register requires a recipe table")
    recipe.overheat = recipe.overheat or recipe.heat_weapon
    recipe.hud_icon = recipe.hud_icon or recipe.icon
    recipes[path] = recipe
    owned[path] = nil
    if recipe.crouch_span and type(weapon.set_weapon_spread_response) == "function" then
        assert(weapon.set_weapon_spread_response(path, recipe.crouch_span, recipe.crouch_recovery_ticks,
                                          recipe.move_rate, recipe.move_threshold))
    end
    if recipe.first_person_tracers == false and type(weapon.set_first_person_weapon_tracers) == "function" then
        assert(weapon.set_first_person_weapon_tracers(path, false), "Could not set first-person tracer visibility")
    end
    ensure_core_hooks()
    if recipe.tesla then
        has_tesla = true
        if recipe.projectile_decl then tesla_by_proj[recipe.projectile_decl] = recipe end
        if recipe.damage_decl then tesla_by_dmg[recipe.damage_decl] = recipe end
        if recipe.splash_decl then tesla_by_dmg[recipe.splash_decl] = recipe end
        ensure_tesla_hooks()
    end
    if recipe.damage_decl and recipe.burn_decl then
        has_flame = true
        local cfg = {
            decl = recipe.burn_decl,
            dmg = recipe.burn_dmg or 42,
            fx_small = recipe.burn_fx_small or recipe.burn_fx,
            fx_medium = recipe.burn_fx_medium or recipe.burn_fx,
            fx_large = recipe.burn_fx_large or recipe.burn_fx,
            upgraded = recipe.flame_upgraded == true,
        }
        burn_by_dmg[recipe.damage_decl] = cfg
        if recipe.hazard_decl then burn_by_dmg[recipe.hazard_decl] = cfg end
        flame_by_weapon[path] = cfg
        ensure_flame_hooks()
    end
    return recipe
end

return M
