"""The simulator's enemy suite on a mod with no enemy: a folder with no AI entity passes on its scripts loading
clean, and a folder that carries one still fails when its scripts bind none."""

from __future__ import annotations

import json
from pathlib import Path

from mounts.sdk.audit import audit_mod
from mounts.sdk.sim import ai_entity_defs, run_mod_sim

HOOKS = """
local shots = 0
assert(ui.hud_material("icon") == decl("material","icon"):name())
on.weapon_fire("count_shots", function(ply, weap, info) shots = shots + 1 end)
on.hud_collect("collect", function(salt, publish) end)
on.hud_event("listen", function(event) end)
on.hud_paint("draw", function(hud) end)
on.camera("aim", function(player, camera) end)
on.map_end(function() shots = 0 end)
"""


def _mod(root: Path, script: str) -> Path:
    (root / "mod.json").write_text(json.dumps({"name": "hooks", "snapmap-plus": {"salt": "hooks001"}}))
    (root / "scripts").mkdir()
    (root / "scripts" / "main.lua").write_text(script, encoding="utf-8")
    return root


def _entity(root: Path, rel: str, body: str) -> None:
    path = root / "entities" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_a_mod_with_no_ai_entity_has_no_enemy_to_simulate(tmp_path: Path):
    root = _mod(tmp_path, HOOKS)
    _entity(root, "coop/pickup/thing_drop.decl", '{\n\tinherit = "coop/pickup/default_drop";\n}\n')
    assert ai_entity_defs(root) == []
    rep = run_mod_sim(root)
    assert rep.ok, rep.payload
    assert rep.payload["mod"] == {"suite": "mod_parity", "ok": True, "no_enemy": True, "loaded": 1}
    audit = audit_mod(root)
    assert audit.ok and audit.sections["sim"]["mod"]["no_enemy"] is True


def test_a_script_that_does_not_load_fails_with_or_without_an_enemy(tmp_path: Path):
    root = _mod(tmp_path, HOOKS + "\nerror('boom')\n")
    rep = run_mod_sim(root)
    assert not rep.ok and "boom" in rep.payload["mod"]["load_errors"][0]["err"]


def test_require_only_loads_mod_libraries_from_scripts_lib(tmp_path: Path):
    root = _mod(tmp_path, 'api = 1\nassert(require("magazine_fixture").rounds == 2)\n')
    misplaced = root / "scripts" / "magazine_fixture.lua"
    misplaced.write_text("return {rounds = 2}\n", encoding="ascii")
    assert not audit_mod(root).ok
    library = root / "scripts" / "lib"
    library.mkdir()
    misplaced.rename(library / misplaced.name)
    assert audit_mod(root).ok


def test_solo_host_channels_deliver_only_local_traffic(tmp_path: Path):
    script = """
        assert(net.realm() == "server" and net.is_host() and not net.is_client())
        assert(not net.is_multiplayer() and net.local_peer() == -1)
        local count = 0
        local hook = net.on("gauge", function(peer, body, channel)
            assert(peer == -1 and body.level == 3 and channel == "gauge")
            count = count + 1
        end)
        assert(net.send("remote", "gauge", {}) and count == 0)
        assert(net.send("all", "gauge", {level = 3}) and count == 1)
        hook:remove()
        assert(net.send("local", "gauge") and count == 1)
        assert(net.peer_count() == 1 and net.peers()[1] == net.peer(-1) and net.peer(-1):is_host())
        local listener = net.on_var("charge", function(v,k)
            assert(k == "charge" and net.var(k) == v)
            count = count + 1
        end)
        local ent = entity.spawn("test",physics.vec3(1,2,3))
        local per_entity = on.net_var(ent,"charge",function(e,v,k)
            assert(e == ent and k == "charge" and v == e:net_var(k))
            count = count + 1
        end)
        assert(net.set_var("charge",4) and count == 2)
        assert(ent:set_net_var("charge",5) and count == 3 and net.var("charge") == 4)
        assert(listener:remove() and per_entity:remove())
        assert(net.set_var("charge",6) and ent:set_net_var("charge",7) and count == 3)
    """
    rep = run_mod_sim(_mod(tmp_path, script))
    assert rep.ok, rep.payload


def test_sdk_flag_wins_over_default_for_both_sim_modes(tmp_path, monkeypatch, capsys):
    from mounts.sdk.local_paths import sdk_lua
    from mounts.sdk.sim.__main__ import main

    sdk = sdk_lua()
    assert sdk is not None
    monkeypatch.setattr("mounts.sdk.sim.runner.lua_env", lambda: {})
    args = ["--sdk", str(sdk)]
    assert main(args) == 0
    assert main([*args, str(_mod(tmp_path, HOOKS))]) == 0
    assert "1 script(s) loaded" in capsys.readouterr().out


def test_value_types_and_input_frame_edits(tmp_path: Path):
    script = """
        local a,b = physics.vec3(3,4,0), Vec3(0,0,1)
        assert(a:length() == 5 and a:dot(b) == 0 and a:cross(b) == Vec3(4,-3,0))
        assert((2*a-a):distance(a) == 0 and math.abs(a:normalized():length()-1) < 1e-6)
        local f,r,u = physics.angle_vectors(Angles(0,90,0))
        assert(f:distance(Vec3(0,1,0)) < 1e-6 and math.abs(physics.to_angles(f).yaw-90) < 1e-6)
        assert(r:cross(f) == u)
        local cmd = usercmd({buttons=33, pressed_buttons=1, released_buttons=16, keys={R=true}})
        assert(cmd:button("SPRINT") == 32 and cmd:held("PRIMARY") and cmd:pressed("ATTACK1"))
        assert(cmd:released("ZOOM") and cmd:key_held("R"))
        cmd:clear_button("SPRINT")
        cmd:clear_button("PRIMARY")
        assert(cmd:pressed("PRIMARY") and not cmd:held("PRIMARY"))
        cmd:set_button("RELOAD")
        assert(cmd:button(32) == 0 and cmd:held("RELOAD"))
        cmd:set_move(5,-4,3)
        local x,y,z = cmd:move()
        assert(x == 5 and y == -4 and z == 3)
        cmd:clear_move()
        assert(cmd.forward == 0 and cmd.right == 0 and cmd.up == 0)
    """
    rep = run_mod_sim(_mod(tmp_path, script))
    assert rep.ok, rep.payload


def test_world_registrations_effects_and_actor_state(tmp_path: Path):
    script = """
        assert(not trace and not spawn and not players and not on.player_input and not net.broadcast)
        local p = physics.vec3(0,0,1)
        local e = entity.spawn("prop", p, {yaw=42, args={value=7}})
        assert(e:yaw() == 42 and e:get("value") == 7 and e:is_on_ground())
        assert(physics.trace(p,p) == nil and physics.ground_below(e).z == 0)
        assert(physics.entities_near(p,10)[1] == e and #physics.overlap_box(e,Vec3(3,3,3)) == 0)
        assert(physics.overlap_box(p, Vec3(3,3,3))[1] == e)
        assert(on.touch("contact",error) and on.add("touch","contact",function() end))
        assert(on.untouch(e,error,{priority=5}) and #on.list() == 2)
        assert(on.unhook("untouch",e) and on.unhook("touch","contact") and #on.list() == 0)
        local ok,idx = bot.add()
        local ply = player.local_player()
        assert(ok and #player.all() == 1 and ply:team() ~= e:team() and e:is_hostile_to(ply))
        assert(e:damage("hit",ply) and e:damage_hit({damage="hit",attacker=ply}) and e:health() == 998)
        assert(e:start_fx("glow") and e:stop_fx("glow") and e:play_sound("hit"))
        local fx = render.play_effect("glow",e)
        assert(render.move_effect(fx,p*2) and fx:position() == p*2)
        assert(render.stop_effect(fx) and not fx:exists())
        local s = audio.play_at("hit",p)
        assert(s:is_playing() and s:stop() and not s:is_playing())
        local started,id = audio.speak("start")
        assert(started and audio.is_voice_playing(id) and audio.stop_voice(id))
        assert(store.mod:set("key",false) and store.mod:get("key",true) == false and store.map:get("key") == nil)
        assert(bot.remove(idx) and #player.all() == 0)
        local t = every(1, error)
        assert(t:active() and t:cancel() and not t:active())
    """
    rep = run_mod_sim(_mod(tmp_path, script))
    assert rep.ok, rep.payload


def test_a_mod_that_carries_an_ai_entity_must_bind_it(tmp_path: Path):
    cases = (("ai/demon/thing.decl", "{\n}\n"),
             ("monsters/thing.decl", '{\n\tinherit = "ai/default";\n}\n'),
             ("monsters/thing.decl", '{\n\tclass = "idAI2";\n}\n'))
    for i, (rel, body) in enumerate(cases):
        root = tmp_path / f"case{i}"
        root.mkdir()
        _mod(root, HOOKS)
        _entity(root, rel, body)
        assert ai_entity_defs(root) == [rel[:-len(".decl")]]
        rep = run_mod_sim(root)
        assert not rep.ok and rep.payload["mod"]["error"] == "mod registered zero entityDefs"
        assert not audit_mod(root).ok


def test_coop_client_realm_runs_weapons_and_demon_presentation_without_server_calls(tmp_path: Path):
    import subprocess
    import pytest
    from mounts.sdk.core import paths

    host = paths.lua_host()
    if not host.is_file():
        pytest.skip("Lua 5.4 host is unavailable")

    repo = paths.REPO
    harness = tmp_path / "client_realm.lua"
    harness.write_text(
        """
local repo = assert(arg[1]):gsub("\\\\", "/")
local real_require = require
local lib_dirs = {
    assert(arg[2]),
    repo .. "/mounts/doom_eternal/packages/weapons/combat-shotgun/lua/lib",
    repo .. "/mounts/doom_eternal/packages/weapons/plasma-rifle/lua/lib",
    repo .. "/doomforge/eternal/lua",
    repo .. "/doomforge/darkages/lua",
    repo .. "/doomforge/doom2016/lua",
}

local loaded_mods = {}
require = function(name)
    if loaded_mods[name] ~= nil then return loaded_mods[name] end
    for _, dir in ipairs(lib_dirs) do
        local p = dir .. "/" .. name .. ".lua"
        local f = io.open(p, "rb")
        if f then
            f:close()
            local v = assert(loadfile(p, "t", _ENV))(name)
            if v == nil then v = true end
            loaded_mods[name] = v
            return v
        end
    end
    error("missing test module: " .. tostring(name))
end

-- Strict Co-op Client realm: forbid all server-only hooks and globals.
local server_hooks = {
    weapon_fire = true, weapon_projectile = true, before_weapon_holster = true, weapon_deploy = true, weapon_reload = true,
    kill = true, projectile_impact = true, before_damage = true,
    spawn = true, remove = true, wound = true, frame_event = true,
    think = true, damage = true, hit = true, death = true, pain = true, projectile = true,
}
local client_inputs, client_huds, client_map_ends, client_polls = {}, {}, {}, {}
on = setmetatable({
    before_player_input = function(_, fn) client_inputs[#client_inputs + 1] = fn end,
    hud_paint = function(_, fn) client_huds[#client_huds + 1] = fn end,
    map_end = function(fn) client_map_ends[#client_map_ends + 1] = fn end,
    camera = function() end,
    tick = function(_, fn) client_polls[#client_polls + 1] = fn end,
    enemy = function()
        error("server on.enemy called on client without guard")
    end,
}, {
    __index = function(_, k)
        if server_hooks[k] then
            return function() error("server-only hook on." .. tostring(k) .. " called in client realm") end
        end
        error("unknown hook on." .. tostring(k))
    end,
})

for _, bad in ipairs({"sound", "end_effects_at_once", "destructible", "play_effect", "stop_effect", "spawn", "explode", "radius_damage"}) do
    _G[bad] = function() error("server-only global " .. bad .. " called in client realm") end
end

owns = function() end
uses = function() end
every = function(_, fn) client_polls[#client_polls + 1] = fn end
warn = error
local t_now = 5.0
now = function() return t_now end
decl = function(typ, name)
    return { type = function() return typ end, name = function() return "mods/test/" .. name end }
end

local audio_events = {}
audio = { post_event = function(ev) audio_events[#audio_events + 1] = ev; return true end }
ui = { hide_widget = function() return true end }

local net_channels = {}
net = {
    is_client = function() return true end,
    is_host = function() return false end,
    is_multiplayer = function() return true end,
    on = function(ch, fn) net_channels[ch] = fn end,
    send = function() return true end,
}

local spins, render_parms, actions = 0, {}, {}
local active_weap = "mods/test/weapon/player/combat_shotgun_fullauto"
local weap_st = {
    weapon = active_weap, zoomed = true, zoom_fraction = 1.0,
    charge = 0.5, heat = 0.0, overheated = false, spin_degs = 45,
}
local client_ply = {
    alive = function() return true end,
    active_weapon = function() return active_weap end,
    weapon_state = function() return weap_st end,
    weapon_spin_impulse = function(_, _, deg) assert(deg == 360); spins = spins + 1; return true end,
    weapon_set_render_parm = function(_, k, value) assert(#value == 4); render_parms[k] = value; return true end,
    weapon_prop = function() return true end,
    hands_play_action = function(_, a) actions[#actions + 1] = a; return true end,
}
local remote_host_ply = {
    alive = function() return true end,
    active_weapon = function() return "mods/test/weapon/player/plasma_rifle_heat_blast" end,
    weapon_state = function() return {weapon = "mods/test/weapon/player/plasma_rifle_heat_blast", charge = 1.0} end,
    weapon_spin_impulse = function() error("spun remote host weapon on client") end,
    weapon_set_render_parm = function() error("set render parm on remote host on client") end,
}
-- Remote host is player.all()[1], local client is player.all()[2], proving local_player() isolation!
player = {all = function() return {remote_host_ply, client_ply} end, local_player = function() return client_ply end}

-- 1. Load Combat Shotgun & Plasma Rifle entry scripts in Client realm
dofile(repo .. "/mounts/doom_eternal/packages/weapons/combat-shotgun/lua/main.lua")
dofile(repo .. "/mounts/doom_eternal/packages/weapons/plasma-rifle/lua/main.lua")

local function make_cmd(pressed_sprint)
    local held = {SPRINT = pressed_sprint == true, ZOOM = true, ATTACK1 = true}
    local pressed = {SPRINT = pressed_sprint == true}
    return {
        inhibited = false, forward = 100, right = 0,
        held = function(_, b) return held[b] == true end,
        pressed = function(_, b) return pressed[b] == true end,
        clear_button = function(_, b) held[b] = false; pressed[b] = false end,
        set_button = function(_, b) held[b] = true end,
        _held = held,
    }
end

local cmd1 = make_cmd(true)
for _, fn in ipairs(client_inputs) do
    fn(remote_host_ply, make_cmd(true)) -- must be ignored cleanly
    fn(client_ply, cmd1)
end
assert(spins == 1, "Combat Shotgun Full Auto did not spin rotary barrel on client")
assert(not cmd1._held.SPRINT, "Combat Shotgun [R] did not clear SPRINT on client")

-- Switch client to Plasma Rifle Heat Blast and verify 1P glow + tier audio cue
active_weap = "mods/test/weapon/player/plasma_rifle_heat_blast"
weap_st = {weapon = active_weap, charge = 0.10, zoomed = false, zoom_fraction = 0}
for _, fn in ipairs(client_inputs) do fn(client_ply, make_cmd(false)) end
weap_st.charge = 0.50
for _, fn in ipairs(client_inputs) do fn(client_ply, make_cmd(false)) end
assert(render_parms.gunglow and render_parms.gunglow[1] > 0.5, "Plasma Rifle 1P gunglow did not update on client")
assert(#audio_events == 1 and audio_events[1] == "play_plasma_heat_blast_charge_level_1", "Plasma Rifle tier cue missing on client")

local hud_draws = 0
local hud = {
    width = 1920, height = 1080,
    image_rot = function() hud_draws = hud_draws + 1 end,
}
for _, fn in ipairs(client_huds) do fn(hud) end
assert(hud_draws > 0, "Client HUD reticles did not paint for local_player()")

for _, fn in ipairs(client_map_ends) do fn() end

-- 2. Verify sync_pose client observer & Eternal sync client guard
local world_ents = {}
entity = {all = function() return world_ents end}
local bound_pose, unbound_pose = 0, 0
local sync_cond = {}
local role1 = {
    alive_v = true,
    alive = function(s) return s.alive_v end,
    definition = function() return "mods/test/sync_role_1" end,
    sync_partner = function() return nil, nil, sync_cond end,
    bind_pose = function(_, prog, others) assert(prog == "prog1" and #others == 1); bound_pose = bound_pose + 1; return true end,
    unbind_pose = function() unbound_pose = unbound_pose + 1 end,
}
local role2 = {
    alive_v = true,
    alive = function(s) return s.alive_v end,
    definition = function() return "mods/test/sync_role_2" end,
    sync_partner = function() return nil, nil, sync_cond end,
}
require("sync_pose").bind("prog1", {{"sync_role_1"}, {"sync_role_2"}})
world_ents = {role1, role2}
client_polls[#client_polls]()
assert(bound_pose == 1, "sync_pose did not bind cast pose on client")
role2.alive_v = false
client_polls[#client_polls]()
assert(unbound_pose == 1, "sync_pose did not unbind cast pose on client")

require("eternal_sync").bind({["helper/body"] = {nodes = {"n1"}}})
require("darkages_summons").bind_standalone("actor", {}, {})
require("darkages_model_fx").bind("actor", now, function() end, nil)
""",
        encoding="utf-8",
    )
    from mounts.sdk.local_paths import lua_env
    subprocess.run([host, harness, str(repo), lua_env()["SNAPMAP_SDK_LUA"]], check=True)
