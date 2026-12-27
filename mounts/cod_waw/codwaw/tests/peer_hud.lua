-- Exercise Client and 2-Player Co-op Host realms for waw_weapon.lua.
local main = assert(arg[1])
local kick_path = main:gsub("weapon%.lua$", "kick.lua")

require = function(name)
    if name == "hud" then
        local kit = dofile(arg[2])
        kit.publish_weapon = nil -- exercise the SDK's legacy delta transport below
        return kit
    end
    assert(name == "kick", "unexpected require: " .. tostring(name))
    return dofile(kick_path)
end

local t_now = 10.0
now = function() return t_now end
clock = now

local test_kick = {
    max_pitch = 5, max_yaw = 5, interval = 0.1,
    hip = {
        gp0 = 0, gp1 = 0, gy0 = 0, gy1 = 0,
        vp0 = 20, vp1 = 20, vy0 = 0, vy1 = 0,
        center = 500, accel = 100, max_speed = 100,
        decay = 10, drag = 10,
        reduced_bullets = 0, reduced_percent = 0,
    },
    ads = {
        gp0 = 0, gp1 = 0, gy0 = 0, gy1 = 0,
        vp0 = 10, vp1 = 10, vy0 = 0, vy1 = 0,
        center = 500, accel = 100, max_speed = 100,
        decay = 10, drag = 10,
        reduced_bullets = 0, reduced_percent = 0,
    },
}

local function register_test_weapons(waw)
    waw.register("weapon/example", {
        title = "Example", warning = .2, icon = "hud_icon",
        scope_material = "scope_ret", spread_min = 2, spread_max = 5, ads_spread = 0,
        aim_in_ms = 200, aim_out_ms = 200, kick = test_kick,
    })
    waw.register("weapon/rocket", {
        title = "Panzerschreck", warning = .25,
        ads_fire_only = true, aim_in_ms = 500, aim_out_ms = 600,
        kick = test_kick,
    })
    waw.register("weapon/flame", {
        title = "Flamethrower", warning = 0, heat_weapon = true,
        damage_decl = "bullets/flamethrower",
        burn_decl = "bullets/flamethrower_burn",
        burn_fx_small = "waw/flame_burn_small_fx",
        burn_dmg = 42,
        kick = test_kick,
    })
    waw.register("weapon/tesla", {
        title = "Wunderwaffe", warning = .34,
        projectile_decl = "bullets/wunderwaffe",
        damage_decl = "bullets/wunderwaffe",
        splash_decl = "bullets/wunderwaffe_splash",
        tesla = {
            max_chains = 10, radius = 400, radius_decay = 27,
            chain_decl = "bullets/wunderwaffe_chain", chain_dmg = 1200,
            arc_beam = "waw/tesla_arc",
        },
        kick = test_kick,
    })
end

local net_handlers, hooks = {}, {}
local client = true
local fail_send = false
local sent_packets = {}
local decals, beams = {}, {}

on = {
    tick = function(_, f) hooks.tick = f end,
    camera = function(_, f) hooks.camera = f end,
    kill = function(_, f) hooks.kill = f end,
    before_player_input = function(_, f) hooks.input = f end,
    hud_paint = function(_, f) hooks.hud = f end,
    map_end = function(f) hooks.map_end = f end,
    projectile_impact = function(_, f) hooks.impact = f end,
    before_damage = function(_, f) hooks.before_damage = f end,
    weapon_fire = function(_, f) hooks.fire = f end,
}

decl = function(_, path)
    return {name = function() return "mods/test/" .. path end}
end

render = {}
render.project_decal = function(mat, pos, normal)
    decals[#decals + 1] = {mat = mat, pos = pos, normal = normal}
    return true
end

render.draw_beam = function(a, b, mat, opts)
    assert(#a == 3 and #b == 3 and #opts.color == 4)
    beams[#beams + 1] = {mat = mat, pts = {a, b}, col = opts.color}
    return true
end

local current_local_player = nil
player = {}
player.local_player = function() return current_local_player end

net = {
    is_client = function() return client end,
    on = function(ch, f) net_handlers[ch] = f end,
    is_multiplayer = function() return true end,
    player_peer = function(p)
        assert(not client, "client queried server player_peer")
        return p and p._peer or nil
    end,
    local_peer = function()
        assert(not client, "client queried server local_peer")
        return 0
    end,
    send = function(target, ch, value, owner)
        if ch == "waw_hud_state" then assert(owner == target) end
        if fail_send then return false end
        sent_packets[#sent_packets + 1] = {target = target, channel = ch, value = value}
        return true
    end,
}

player.all = function() error("client HUD enumerated server players") end

local hidden = false
local text, rects, images = {}, {}, {}
ui = {
    hide_widget = function(_, show) hidden = show; return true end,
    measure_text = function(_, opts) assert(opts.scale); return 10, 15 end,
}
weapon = {}
physics = {trace = function() return nil end}
local h = {
    width = 1280, height = 720,
    rect = function(x, y, w, hh) rects[#rects + 1] = {x, y, w, hh} end,
    image = function(_, _, _, _, mat) images[mat] = (images[mat] or 0) + 1 end,
    text = function(_, _, v, opts) assert(opts.color and opts.scale); text[v] = true end,
}

local function make_cmd(opts)
    opts = opts or {}
    local held = opts.held or {}
    local pressed = opts.pressed or {}
    local keys = opts.keys or {}
    return {
        inhibited = opts.inhibited == true,
        forward = opts.forward or 0,
        right = opts.right or 0,
        held = function(_, b) return held[b] == true end,
        pressed = function(_, b) return pressed[b] == true end,
        key_held = function(_, k) return keys[k] == true end,
        clear_button = function(_, b) held[b] = false; pressed[b] = false end,
        set_button = function(_, b) held[b] = true end,
        _held = held,
        _pressed = pressed,
        _keys = keys,
    }
end

-- ============================================================================
-- 1. CLIENT REALM TESTS
-- ============================================================================
local waw_client = dofile(main)
register_test_weapons(waw_client)

-- Before spawn the receiver has no owner to match. Wait for the next sample.
hooks.hud(h)
assert(not hidden)
net_handlers.waw_hud_state(0, {weapon="mods/test/weapon/example", loaded=8, reserve=100, capacity=71,
                              reloading=true, extra={}})
hooks.hud(h)
assert(not hidden)

-- 1b. Client local_player() live sniper scope overlay, flamethrower heat bar, and client input.
local c_state = {zoom_fraction = 0, spread = 2.0, shot_count = 0, heat = 0, overheated = false}
local c_weapon = "mods/test/weapon/example"
local c_mag = {8, 71, 100}
local c_actions = {}
local c_kicks = {}
local c_ply = {
    alive = function() return true end,
    active_weapon = function() return c_weapon end,
    weapon_state = function() return c_state end,
    weapon_magazine = function() return c_mag[1], c_mag[2], c_mag[3] end,
    hands_state = function() return {node = "idle", state = "idle", weapon = c_weapon} end,
    hands_play_action = function(_, act) c_actions[#c_actions + 1] = act; return true end,
    set_view_kick = function(_, opts) c_kicks[#c_kicks + 1] = opts or {}; return true end,
    is_on_ground = function() return true end,
}
current_local_player = c_ply
hooks.hud(h)
assert(not text.RELOADING)
local reloading = {weapon=c_weapon, loaded=8, reserve=100, capacity=71, reloading=true, extra={}}
net_handlers.waw_hud_state(0, reloading, {})
hooks.hud(h)
assert(not text.RELOADING)
net_handlers.waw_hud_state(0, reloading, c_ply)
hooks.hud(h)
assert(hidden and text.RELOADING)
net_handlers.waw_hud_state(0, {weapon=c_weapon, loaded=7, reserve=99, capacity=71, extra={}}, c_ply)
hooks.hud(h)
assert(text["7 | 99"])
net_handlers.waw_hud_state(0, {}, c_ply)

-- Sniper scope overlay on Client at zoom_fraction = 0.96
c_state.zoom_fraction = 0.96
images, rects, text = {}, {}, {}
hooks.hud(h)
assert(images["scope_ret"] == 1, "client scope overlay did not draw")

-- Flamethrower live heat & OVERHEATED display on Client directly from weapon_state()
c_weapon = "mods/test/weapon/flame"
c_state.zoom_fraction = 0
c_state.heat = 0.85
c_state.overheated = true
images, rects, text = {}, {}, {}
hooks.hud(h)
assert(text["Flamethrower"] and text["OVERHEATED"], "client flamethrower overheat HUD missing")

-- Client on.before_player_input: [R] clears SPRINT (no native sprint lurch) and triggers reload; ALTFIRE -> ZOOM
c_weapon = "mods/test/weapon/example"
c_state.shot_count = 0
local c_cmd = make_cmd({
    forward = 127,
    held = {SPRINT = true, ALTFIRE = true},
    pressed = {SPRINT = true},
    keys = {SHIFT = false},
})
hooks.input(c_ply, c_cmd)
assert(not c_cmd._held.SPRINT, "client [R] left SPRINT held (would trigger sprint lurch)")
assert(c_cmd._held.RELOAD, "client [R] dropped the Co-op reload edge")
assert(#c_actions == 1 and c_actions[1] == "reload", "client [R] did not trigger hands reload action")
assert(not c_cmd._held.ALTFIRE and c_cmd._held.ZOOM, "client ALTFIRE did not remap to ZOOM")

-- Client local view kick runs when shot_count increments (tick 1 imparts kick velocity, tick 2 integrates angle)
c_state.shot_count = 1
t_now = t_now + 0.016
hooks.input(c_ply, make_cmd())
t_now = t_now + 0.016
hooks.input(c_ply, make_cmd())
assert(#c_kicks >= 3 and type(c_kicks[#c_kicks].pitch) == "number" and c_kicks[#c_kicks].pitch ~= 0,
       "client local set_view_kick did not drive view kick on shot")

-- Client ads_fire_only (Panzerschreck): pressing PRIMARY from hip clears PRIMARY and raises ZOOM
c_weapon = "mods/test/weapon/rocket"
c_state.zoom_fraction = 0.0
local r_cmd = make_cmd({held = {PRIMARY = true}})
hooks.input(c_ply, r_cmd)
assert(not r_cmd._held.PRIMARY and r_cmd._held.ZOOM, "client ads_fire_only did not gate hipfire into ADS")

-- Client edge-triggered waw_shift network messages
sent_packets = {}
hooks.input(c_ply, make_cmd({keys = {SHIFT = true}}))
hooks.input(c_ply, make_cmd({keys = {SHIFT = true}}))
assert(#sent_packets == 1 and sent_packets[1].channel == "waw_shift" and sent_packets[1].value == true,
       "client waw_shift did not edge-trigger on press")
hooks.input(c_ply, make_cmd({keys = {SHIFT = false}}))
assert(#sent_packets == 2 and sent_packets[2].channel == "waw_shift" and sent_packets[2].value == false,
       "client waw_shift did not edge-trigger on release")

-- Client waw_scorch & waw_arc replication handlers
net_handlers.waw_scorch(0, {{10, 20, 30}, {0, 0, 1}, false})
assert(#decals == 2, "client waw_scorch did not project scorch decals")
entity = {all = function() return {} end}
net_handlers.waw_arc(0, {{0, 0, 40}, {100, 0, 40}, {0.35, 0.88, 1.0, 1.0}, false, false, "waw/tesla_arc"})
hooks.camera(c_ply, {angles = {pitch = 0, yaw = 0, roll = 0}})
assert(#beams == 18 and beams[1].mat == "waw/tesla_arc", "client waw_arc did not draw replicated tesla arc")

-- ============================================================================
-- 2. HOST REALM & 2-PLAYER CO-OP ISOLATION TESTS
-- ============================================================================
client = false
net_handlers, hooks, sent_packets = {}, {}, {}
local waw_host = dofile(main)
register_test_weapons(waw_host)

local p1_kicks, p2_kicks = 0, 0
local p1_state = {zoom_fraction = 0, spread = 2, shot_count = 0}
local p2_state = {zoom_fraction = 0, spread = 2, shot_count = 0}
local p2_active, p2_alive = true, true

local host_p1 = {
    _peer = 0,
    alive = function() return true end,
    active_weapon = function() return "mods/test/weapon/example" end,
    weapon_state = function() return p1_state end,
    weapon_magazine = function() return 8, 71, 100 end,
    hands_state = function() return {node = "idle"} end,
    hands_play_action = function() return true end,
    set_view_kick = function() p1_kicks = p1_kicks + 1; return true end,
}

local remote_p2 = {
    _peer = 2,
    alive = function() return p2_alive end,
    active_weapon = function() return p2_active and "mods/test/weapon/example" or "other" end,
    weapon_state = function() return p2_state end,
    weapon_magazine = function() return 8, 71, 100 end,
    hands_state = function() return {node = "idle"} end,
    hands_play_action = function() return true end,
    set_view_kick = function() p2_kicks = p2_kicks + 1; return true end,
}

current_local_player = host_p1
player.all = function() return {host_p1, remote_p2} end

-- 2a. Host replicates magazine state to remote peer 2, retries on failed send, and clears on holster/death.
local function mag_packets()
    hooks.tick()
    local out = {}
    for _, pkt in ipairs(sent_packets) do
        if pkt.channel == "waw_hud_state" then
            assert(pkt.target==remote_p2)
            out[#out + 1] = pkt.value
        end
    end
    return out
end

hooks.input(remote_p2, make_cmd({inhibited = true}))
local mp = mag_packets()
assert(#mp == 1 and mp[1].loaded == 8 and mp[1].capacity == 71)
hooks.input(remote_p2, make_cmd({inhibited = true}))
assert(#mag_packets() == 1)
p2_active = false
fail_send = true
hooks.input(remote_p2, make_cmd({inhibited = true}))
assert(#mag_packets() == 1)
fail_send = false
hooks.input(remote_p2, make_cmd({inhibited = true}))
mp = mag_packets()
assert(#mp == 2 and next(mp[2]) == nil)
hooks.input(remote_p2, make_cmd({inhibited = true}))
assert(#mag_packets() == 2)
p2_active = true
hooks.input(remote_p2, make_cmd({inhibited = true}))
assert(#mag_packets()==3)

-- 2b. Host Shift key MUST NEVER sprint Player 2 or call set_view_kick on Player 2!
p2_state.shot_count = 3
local p2_cmd_no_shift = make_cmd({
    forward = 100,
    held = {PRIMARY = true},
    keys = {SHIFT = true}, -- Host's local keyboard SHIFT is held!
})
hooks.input(remote_p2, p2_cmd_no_shift)
assert(not p2_cmd_no_shift._held.SPRINT, "Host SHIFT leaked into Player 2 SPRINT button!")
assert(p2_cmd_no_shift._held.PRIMARY == true, "Host SHIFT blocked Player 2 primary fire!")
assert(p2_kicks == 0, "Host called set_view_kick on remote Player 2!")

-- Receiving waw_shift(2, true) from peer 2 makes Player 2 sprint cleanly without affecting Host Player 1!
net_handlers.waw_shift(2, true)
local p2_cmd_sprint = make_cmd({forward = 100, keys = {SHIFT = false}})
hooks.input(remote_p2, p2_cmd_sprint)
assert(p2_cmd_sprint._held.SPRINT == true, "Player 2 waw_shift=true did not set SPRINT on Player 2 on Host!")

local p1_cmd_walk = make_cmd({forward = 100, keys = {SHIFT = false}})
p1_state.shot_count = 1
hooks.input(host_p1, p1_cmd_walk)
assert(not p1_cmd_walk._held.SPRINT, "Player 2 waw_shift leaked into Host Player 1!")
assert(p1_kicks > 0, "Host did not drive local set_view_kick on Player 1!")

-- 2c. Death clears Player 2 magazine HUD and remote_shift state.
p2_alive = false
hooks.kill(remote_p2)
mp = mag_packets()
assert(#mp == 4 and next(mp[4]) == nil)

-- Wave 2 uses the same SDK-owned peer transport. Inspect what the provider
-- hands to it, including recipes added after the first registration.
local registered,provider
require = function(name)
    if name=="kick" then return dofile(kick_path) end
    assert(name=="hud")
    return {publish_weapon=function(map,spec)
        assert(not provider and spec.channel=="waw_wep")
        registered,provider=map,spec
    end}
end
hooks,net_handlers={},{}
register_test_weapons(dofile(main))
assert(not hooks.hud and not net_handlers.magazine)
local function read(name)
    local key = "weapon/"..name
    return provider.state(host_p1,key,registered[key])
end
local gun = read("example")
assert(gun.mode=="magazine" and gun.clip==8 and gun.clip_size==71 and gun.reserve==100)
assert(gun.low and not gun.empty and not gun.reloading and gun.icon=="hud_icon")
host_p1.weapon_magazine=function() return 0,3,12 end
host_p1.hands_state=function() return {node="reloadinto"} end
local tesla=read("tesla")
assert(tesla.reloading and tesla.empty and tesla.low and tesla.title=="Wunderwaffe")
p1_state.heat,p1_state.overheated=.85,true
local flame=read("flame")
assert(flame.mode=="heat" and flame.heat==.85 and flame.overheated and not flame.clip)
local ctx={player=host_p1,recipe=registered["weapon/example"]}
p1_state.zoom_fraction=.98
assert(provider.exclusive_cursor(ctx))
images={}
provider.cursor(ctx,{h=h})
assert(images.scope_ret==1)

print("remote HUD display, 2-player co-op shift/kick isolation, scope/heat HUD, and FX sync passed")
