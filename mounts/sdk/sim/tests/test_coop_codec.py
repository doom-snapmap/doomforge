"""Fault injection at the co-op snapshot, reliable and presentation boundaries."""
import json
from pathlib import Path
import subprocess

import pytest

from mounts.sdk.audit import audit_mod
from mounts.sdk.core import paths
from mounts.sdk.sim import run_coop_sim
from mounts.sdk.sim.__main__ import main


def write(root, name, text):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def mod(root, lua=""):
    write(root, "mod.json", json.dumps({"name": "Test", "snapmap-plus": {"salt": "test0001"}}))
    if lua:
        write(root, "scripts/main.lua", lua)
    return root


def lua_host():
    host = paths.lua_host()
    if not host.is_file():
        pytest.skip("Lua host is unavailable")
    return host


def run(root, lua):
    lua_host()
    return run_coop_sim(mod(root, lua))


@pytest.mark.parametrize("fault", ["", "spill", "no_tick", "stale", "wrong_hit", "no_cue", "unarmored"])
def test_replicated_recipient_status(tmp_path, fault):
    write(tmp_path, "scripts/lib/test_curse_status.lua", """
return {caster={damage={"claw","slash"},net_key="active",period=.25,alert="start",removed="end",
                blocked_damage="pellet",kill_damage="punch",
                dot_damage="burn",dot_amount=10,min_hp=25}}
""")
    result = run(tmp_path, 'local fault="' + fault + '"\n' + """
local spec=require("test_curse_status").caster
local marked=false
on.hud_paint("alert",function(hud)
  local p=player.local_player()
  local shown=p:net_var(spec.net_key) or false
  if shown~=marked and fault~="no_cue" then p:play_sound(shown and spec.alert or spec.removed) end
  marked=shown
  if shown or
      (fault=="spill" and net.slot_player(0):net_var(spec.net_key)) then
    hud.rect(0,0,10,10,{0,1,0,1})
  end
end)
if net.is_client() then return end
on.enemy("caster")
local who,source,t
on.before_damage("armor",function(e,hit)
  if e==source and hit.damage=="pellet" and fault~="unarmored" then return false end
end)
on.after_damage("mark",function(p,hit)
  if (hit.damage=="claw" or hit.damage=="slash") and (hit.dealt>0 or fault=="wrong_hit") then
    who,source,t=p,hit.attacker,0
    p:set_net_var("active",true)
  end
end)
on.tick("drain",function(dt)
  if not who then return end
  if not source:alive() or not who:alive() then
    if fault~="stale" then who:set_net_var("active",false) end
    who=nil
    return
  end
  t=t+dt
  if t>=spec.period and fault~="no_tick" and who:health()>spec.min_hp then
    t=0
    who:damage(spec.dot_damage,source)
  end
end)
""")
    if fault:
        error = result.payload["coop"]["error"]
        expected = {"spill": "unexpected curse HUD", "no_tick": "wrong periodic damage",
                    "stale": "curse state on recipient", "wrong_hit": "curse state on recipient",
                    "no_cue": "missing local curse cue", "unarmored": "ordinary damage penetrated"}
        assert not result.ok and expected[fault] in error, error
    else:
        assert result.ok, result.payload
        assert result.payload["coop"]["curse_checks"] == 8
        assert result.payload["coop"]["curse_kills"] == 4


def test_register_snapshot_pointer_and_cheat_boundaries(tmp_path):
    folder = Path(__file__).resolve().parents[1]
    write(tmp_path, "wire.lua", r'''
local wire=dofile(arg[1].."/coop_wire.lua")
local weapon=dofile(arg[1].."/coop_weapon.lua")
local function fails(msg,fn,...)
    local ok,why=pcall(fn,...)
    assert(not ok and tostring(why):find(msg,1,true),tostring(why))
end
local function header(v) return string.pack("<I4",v) end
local ghost={_key=292,_state=3,_def="rocket",_class="projectile"}
local function lookup(key,def,class)
    return wire.predicted({ghost},0,key,def,class)
end
assert(lookup(292,"rocket","projectile")==ghost)
assert(select(2,lookup(292,"other","projectile"))=="definition")
assert(select(2,lookup(292,"rocket","other"))=="class")
assert(select(2,lookup(293,"rocket","projectile"))=="absent")
assert(select(2,lookup(0xffffffff))=="authoritative")
assert(select(2,lookup(0x10000124))=="authoritative")
ghost._state=4
assert(lookup(292,"rocket","projectile")==ghost)
ghost._state=2
assert(not lookup(292,"rocket","projectile"))
ghost._state,ghost._removed=3,true
assert(not lookup(292,"rocket","projectile"))
-- First failure class: full 32-bit id loses the network byte under the wrong
-- template. A 32-bit subtraction would also borrow into the wrong byte.
local live=header(0x1010123)
assert(wire.restore(live,header(0x10000ff),header(0x10000ff))==live)
local restored=string.unpack("<I4",wire.restore(live,header(0x1000000),header(0)))
assert(restored==0x10123)
fails("ReadEntityFromSnapshot",wire.header,restored)
assert(string.unpack("<I4",wire.restore(live,header(0xff),header(0)))==0x1010124)
fails("ReadEntityFromSnapshot",wire.header,0x80000001)
assert(wire.header(0x1000000))
local w={serial=1,by_id={}}
local ai={_class="idAI2",_id=23,_def="actor"}
wire.register(w,ai,true)
assert(ai._sid==0x1000001 and wire.reference(ai)==1 and w.serial==2)
-- Second failure class: a forced snapshot attempts to take a live id.
local q={_class="idProjectile_Rocket",_id=24}
fails("SPAWNID CONFLICT",wire.register,w,q,true,ai._sid)
ai._removed=true
wire.register(w,q,true,ai._sid)
assert(w.serial==2)
local fx={_id=25,_def="local"}
wire.register(w,fx,false)
assert(fx._sid==2 and w.serial==3)
fails("non-networked",wire.reference,fx)
fails("non-networked",wire.reference,{_sid=0x1fffffe,_def="sentinel"})
fails("non-networked",wire.reference,{_sid=-1,_def="invalid"})
w.serial=0x1000000
fails("overflow",wire.register,w,{},true)
local pkt=wire.packet("TEST0001",1,"key",nil,5)
assert(pkt=="SH\1\1\8test0001\3key\7"..string.pack("<i8",5))
fails("512",wire.packet,"test",1,"chan",nil,("a"):rep(513))
fails("1024",wire.packet,"test",1,"chan",nil,("a"):rep(512),("b"):rep(512))
fails("non-host",wire.read,{salt="test",client=true},wire.packet("test",2,"var",nil,true),0)
fails("non-host",wire.read,{salt="TEST0001",client=true},pkt,5)
fails("invalid remote sender",wire.read,{salt="TEST0001",client=false},pkt,-1)
fails("invalid remote sender",wire.read,{salt="TEST0001",client=false},pkt,16)
local prefix=wire.packet("test",1,"chan",nil,nil):sub(1,-2)
for _,id in ipairs({0xfffffe,0x1000001}) do
    fails("invalid network entity id",wire.read,{salt="test",client=true},prefix.."\8"..string.pack("<I4",id),-1)
end
fails("ammo cheat",weapon.check_fire,-5,10,.5,true)
weapon.check_fire(-4,10,.5,true)
weapon.check_fire(-100,0,0,false)
fails("cooldown",weapon.check_throw,24,25)
weapon.check_throw(25,25)
local mag={_sid=0x1000001,_weapon="w",_ammo="a",_mode=0,_clip=5,_cap=12,_rate=3,_reserve=10}
local remote=setmetatable({},{__index=mag})
assert(weapon.transfer(mag,remote,0,0)==3)
fails("wrong magazine owner",weapon.transfer,mag,remote,0,1)
remote._sid=0x1000002
fails("wrong magazine owner",weapon.transfer,mag,remote,0,0)
remote._sid,remote._ammo=nil,"other"
fails("stale reload",weapon.transfer,mag,remote,0,0)
local clip,reserve=weapon.result(mag,3,{_clip=6,_reserve=7},8,7)
assert(clip==6 and reserve==7)
fails("stale reserve",weapon.result,mag,3,{_clip=6,_reserve=4},8,7)
''')
    subprocess.run([lua_host(), tmp_path / "wire.lua", folder], check=True)


@pytest.mark.parametrize("call", [
    'entity.spawn("x",Vec3())', 'p:damage("hit",p)', 'p:set_velocity(Vec3())', 'p:set_health(10)',
    'p:add_impulse(Vec3())', 'p:set_weapon_ammo(50)', 'p:give_weapon("w")', 'p:set_gravity(5)',
    'p:set_skin("default")', 'net.set_var("x",4)', 'game.set_time_scale(.5)', 'p:set_net_var("k",1)',
])
def test_client_cannot_mutate_even_inside_pcall(tmp_path, call):
    rep = run(tmp_path, 'on.tick("bad",function() if net.is_client() then '
              'local p=player.local_player(); pcall(function() ' + call + ' end) end end)')
    assert not rep.ok and "client attempted server-only" in rep.payload["coop"]["error"]


@pytest.mark.parametrize("operation", [
    'console.set("g_infiniteAmmo",1)', 'console.set("g_gravity", 0)',
    'render.set_cvar("g_permaGodMode",true)', 'console.run("killMonsters")',
])
def test_console_cannot_bypass_authority(tmp_path, operation):
    rep = run(tmp_path, 'if net.is_client() then pcall(function() ' + operation + ' end) end')
    assert not rep.ok and "shared session refused" in rep.payload["coop"]["error"]


def test_map_requirements_and_script_settings_have_different_writers(tmp_path):
    mod(tmp_path, 'assert(render.set_cvar("r_showDebugTools",false))\n'
        'if net.is_host() then assert(console.set("g_gravity",400)) end')
    write(tmp_path, "gameplay/requirements.json", '{"cvars":{"g_useResourceBlackList":"0"}}')
    assert audit_mod(tmp_path, coop_only=True).ok
    write(tmp_path, "gameplay/requirements.json", '{"cvars":{"g_infiniteAmmo":"1"}}')
    assert not audit_mod(tmp_path, coop_only=True).ok
    write(tmp_path, "gameplay/requirements.json", '{"commands":{"activate":["echo enter"]}}')
    assert not audit_mod(tmp_path, coop_only=True).ok


@pytest.mark.parametrize("operation", [
    'p:bind(fx)', 'p:bind_to_tag(fx,"origin")', 'p:set_enemy(fx)', 'p:set("target",fx)',
    'net.send("remote","beam",{helper=fx})', 'net.set_var("fx",fx)', 'fx:set_net_var("test",1)',
    'net.send_codex(p,fx)', 'net.send_transmission(p,fx)', 'net.activate_camera(p,fx)',
])
def test_unserialized_handles_cannot_enter_host_snapshot_or_transport(tmp_path, operation):
    rep = run(tmp_path, '''
if net.is_host() then
  on.map_start(function()
    local p=player.local_player()
    local fx=render.play_effect("sparks", p)
    ''' + operation + '''
  end)
end''')
    assert not rep.ok and "non-networked spawn ID" in rep.payload["coop"]["error"]


def test_map_load_must_allocate_identically(tmp_path):
    rep = run(tmp_path, 'if net.is_host() then entity.spawn("x",Vec3(0,0,0)) end')
    assert not rep.ok and "VERIFY_MAPSPAWNCOUNT" in rep.payload["coop"]["error"]


def test_slot_identity_wire_redelivery_and_fresh_round(tmp_path):
    rep = run(tmp_path, '''
assert(net.is_multiplayer() and net.peer_count()==2)
assert(player.all()[1]:slot()==0 and player.all()[2]:slot()==1)
assert(player.local_player():slot()==(net.is_host() and 0 or 1))
local received=0
net.on("reply",function(peer,p,v,key)
  assert(net.is_host() and net.peer(peer):player()==p and key=="reply" and v.ok==true)
  received=received+1
end,{from="client",args={"player","table"}})
if net.is_host() then
  on.map_start(function()
    local p=net.slot_player(1)
    assert(p:set_net_var("role","tester"))
    assert(net.set_var("marker",{player=p,id=1234}))
  end)
  on.map_end(function() assert(received>0,"reply did not cross") end)
else
  local sent=false
  on.tick("send",function()
    local p=player.local_player()
    assert(net.var("marker").player==p and p:net_var("role")=="tester")
    if sent then return end
    sent=true
    assert(net.send_host("reply",p,{ok=true}))
    assert(net.send_host("reply",false,1))
  end)
end''')
    assert rep.ok, rep.payload
    assert rep.payload["coop"]["messages"] >= 8 and rep.payload["coop"]["rounds"] == 2


def test_foreign_view_arms_and_hud_fail(tmp_path):
    rep = run(tmp_path, 'on.hud_paint("view",function() player.all()[1]:set_fp_hands("skin") end)')
    assert not rep.ok and "remote first-person" in rep.payload["coop"]["error"]
    rep = run(tmp_path, 'on.hud_paint("view",function() player.all()[1]:weapon_magazine() end)')
    assert not rep.ok and "remote first-person" in rep.payload["coop"]["error"]


def test_timed_flash_cannot_use_a_foreign_clock(tmp_path):
    write(tmp_path, "decls/weapon/test.decl", '{edit={handsModelMD6="test";}}')
    script = '''
local hud=require("hud")
local flash
on.weapon_fire("fire",function() flash=now() end)
hud.publish_weapon({test={cards={flash=.1}}},{
  state=function() return {mode="none",extra={flash=flash}} end,
  viewmodel=function(ctx)
    local started=ctx.packet and ctx.packet.extra.flash
    ctx.player:weapon_set_submesh("flash",started~=nil and now()<started+.1)
  end
})
'''
    rep = run(tmp_path, script)
    assert not rep.ok and "stuck muzzle" in rep.payload["coop"]["error"], rep.payload


def test_two_player_projectile_launch_and_removal(tmp_path):
    write(tmp_path, "decls/weapon/test.decl", '''{edit={handsModelMD6="test";
      initialAmmoDecl="decls/ammo/test"; validAmmoClips={num=1;
      item[0]={validAmmoDecl="decls/ammo/test";clipSize=3;}}}}''')
    write(tmp_path, "decls/ammo/test.decl", '{edit={maxCount=18;projectileDecl="decls/projectile/rocket";}}')
    write(tmp_path, "decls/projectile/rocket.decl", '''{edit={hitscan=false;
      notHitscanInfo={entityDef="entities/rocket";speed=100;}}}''')
    rep = run(tmp_path, '''
local count=0
on.weapon_projectile("launch",function(p,q,name)
   assert(net.is_host() and q:owner()==p and q:is_projectile() and name=="rocket")
   count=count+1
end)
on.projectile_explode("end",function(q) assert(q:owner():exists()) end)
on.map_end(function() assert(count==(net.is_host() and 2 or 0)) end)''')
    assert rep.ok, rep.payload
    assert rep.payload["coop"]["launches"] == rep.payload["coop"]["reloads"] == 4
    summary = rep.payload["coop"]
    assert summary["hit_markers"] == 6 and summary["idle_packets"] == 0
    assert summary["native_visor"] == 6
    assert 0 < summary["burst_packets"] < 256 and summary["burst_peak"] <= 8


def test_generated_carrier_and_direct_damage_contract(tmp_path):
    from mounts.sdk.sim.coop import Contract
    from mounts.sdk.sim.coop_fidelity import check_damage, check_pose

    plan = Contract()
    spec = 'handsModelMD6 = "meshes/x/view.md6"; thirdPersonMD6 = "meshes/x/world.md6";'
    write(tmp_path, "meshes/x/world.md6.decl", "{}")
    check_pose(plan, tmp_path, tmp_path/"gun.decl", spec)
    write(tmp_path, "decls/damage/test.decl", 'inherit = "damage/zion/firearm/sp/heavy_rifle"; '
          'headshotAddDamageScale = 0.5;')
    check_damage(plan, tmp_path)
    assert [r["kind"] for r in plan.findings] == ["coop.pose", "coop.pose", "coop.headshot"]
    good = Contract()
    write(tmp_path, "meshes/x/body.md6.decl",
          'prop "meshes/x/world.md6" { tag "right_hand" { parent "weapon_right" } }')
    check_pose(good, tmp_path, tmp_path/"gun.decl",
               spec + ' weaponAnimSet = "WEAPONANIM_PISTOL"; thirdPersonAttachTag = "right_hand";')
    write(tmp_path, "decls/damage/test.decl", 'inherit = "damage/zion/firearm/sp/heavy_rifle"; '
          'headshotAddDamageScale = 1;')
    check_damage(good, tmp_path)
    assert not good.findings and [r[0] for r in good.rows] == ["pose", "direct"]


def test_location_damage_needs_both_groups_and_real_root(tmp_path, monkeypatch):
    from mounts.sdk.sim.coop import Contract
    from mounts.sdk.sim.coop_fidelity import check_groups, skeleton_edit

    monkeypatch.setattr(skeleton_edit, "joint_table", lambda _: [("origin", -1), ("hips", 0), ("head", 1)])
    write(tmp_path, "decls/entitydamage/a.decl", '{edit={damageGroups={item[0]={groupName="head";}}}}')
    write(tmp_path, "meshes/body.bmd6skl", "")
    write(tmp_path, "meshes/body.md6.decl",
          'mesh "meshes/body.md6mesh" damageGroup "head" { head } damageGroup "chest" { origin }')
    plan = Contract()
    check_groups(plan, tmp_path)
    assert [r["kind"] for r in plan.findings] == ["coop.headshot", "coop.groups", "coop.groups"]
    assert "hips" in plan.findings[1]["message"]


def test_damage_groups_use_the_skeleton_named_in_a_skinned_model(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mounts.sdk.sim.coop import Contract
    from mounts.sdk.sim import coop_fidelity as cf

    write(tmp_path, "decls/entitydamage/a.decl", '{edit={}}')
    write(tmp_path, "meshes/red/body.md6.decl",
          'mesh "meshes/red/body.md6mesh" damageGroup "body" { origin hips }')
    write(tmp_path, "meshes/red/body.bmd6model", "")
    write(tmp_path, "meshes/red/body.bmd6skl", "other")
    write(tmp_path, "meshes/body.bmd6skl", "shared")
    model = SimpleNamespace(skeleton_name=b"md6/mods/abcdefgh/body.md6skl")
    monkeypatch.setattr(cf, "parse_mesh", lambda _: model)
    seen = []
    monkeypatch.setattr(cf.skeleton_edit, "joint_table", lambda data: seen.append(data) or [("origin", -1), ("hips", 0)])
    plan = Contract()
    cf.check_groups(plan, tmp_path)
    assert not plan.findings and seen == [b"shared"]
    model.skeleton_name = b"md6/mods/abcdefgh/absent.md6skl"
    cf.check_groups(plan, tmp_path)
    assert [r["kind"] for r in plan.findings] == ["coop.groups"]


def test_route_cache_checks_incoming_and_outgoing_independently():
    import struct
    from mounts.sdk.sim.coop_fidelity import route_bounds

    def table(n, reverse=False):
        out = bytearray(b"2SAA\x03\x1d".ljust(394, b"\0"))
        for i in range(22):
            if i == 4:
                out += struct.pack(">I", n)
                for j in range(n):
                    a, b = 1, 1+j%2
                    out += struct.pack(">6xHH30x", b if reverse else a, a if reverse else b)
            elif i == 5:
                out += struct.pack(">I44x12xHH28x12xHH28x", 3, 1, 0, 1, 1)
            elif i == 9:
                out += struct.pack(">I16xII8x", 2, 2, 2)
            else:
                out += bytes(4)
        return out

    assert route_bounds(table(256)) == (128, 256)
    for reverse in (False, True):
        with pytest.raises(ValueError, match="256-link"):
            route_bounds(table(257, reverse))


def test_cli_runs_without_scripts_and_rejects_a_bad_module(tmp_path, capsys):
    lua_host()
    mod(tmp_path)
    assert main([str(tmp_path), "--coop", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["coop"]["skin_checks"] == 24
    write(tmp_path, "map-modules/room.decl", "{edit={module={entities={num=1;}}}}")
    assert main([str(tmp_path), "--coop"]) == 1
    assert "coop.map_spawn" in capsys.readouterr().out


def test_inherited_local_actor_attachment_and_static_lua_guards(tmp_path):
    mod(tmp_path, '''-- if net.is_client() then entity.spawn("ignored") end
if net.is_client() then net.set_var("k",true) end
local function bad(e) e:set("entity.serializedState",2) end''')
    write(tmp_path, "entities/local.decl", '{edit={serializedState="ESS_NEVER_SEND";}}')
    write(tmp_path, "entities/helper.decl", '{inherit="entities/local";}')
    write(tmp_path, "entities/parent.decl", '{class="idAI2"; edit={attachment="entities/helper";}}')
    write(tmp_path, "entities/wrong.decl", '{edit={networkSerialize=true;}}')
    write(tmp_path, "decls/throwable/grenade.decl", '{edit={quickUseCoolDown=-1;}}')
    rep = audit_mod(tmp_path, coop_only=True, run_sim=False)
    assert not rep.ok
    assert sorted(row["kind"] for row in rep.sections["coop"]["findings"]) == [
        "coop.authority", "coop.cooldown", "coop.identity", "coop.local_reference", "coop.serialization"]


@pytest.mark.parametrize("change,expected", [
    (None, []),
    ("bad bonus", ["coop.headshot"]),
    ("no soft target", ["coop.headshot"]),
    ("missing explicit clear", ["coop.headshot"]),
    ("inconsistent count", ["coop.headshot"]),
    ("stale indexed scalar", ["coop.headshot"]),
    ("unlinked table", ["coop.headshot"]),
    ("no critical joint", ["coop.groups"]),
    ("no head volume", ["coop.groups"]),
])
def test_location_damage_can_explicitly_move_a_bonus_to_a_soft_target(tmp_path, monkeypatch, change, expected):
    from mounts.sdk.sim.coop import Contract
    from mounts.sdk.sim.coop_fidelity import check_groups, skeleton_edit

    joints = [("origin", -1), ("hips", 0), ("head", 1), ("tail", 1)]
    monkeypatch.setattr(skeleton_edit, "joint_table", lambda _: joints)
    if change != "unlinked table":
        write(tmp_path, "entities/actor.decl", 'entityDamage = "decls/entitydamage/body"; model = "meshes/body.md6";')
    table = '''{ inherit = "zion/ai/default"; edit = { damageGroups = {
        num = 3;
        item[0] = { groupName = "head"; locationArmor = 0; damageGroupScalarInfo = { num = 0; } }
        item[1] = { groupName = "chest"; locationArmor = 0; damageGroupScalarInfo = { num = 0; } }
        item[2] = { groupName = "back"; softTarget = true;
            damageGroupScalarInfo = { num = 1; item[0] = { damageScale = 1.5; } }
        }
    } } }'''
    if change == "bad bonus":
        table = table.replace("1.5", "1")
    elif change == "no soft target":
        table = table.replace("softTarget = true;", "")
    elif change == "missing explicit clear":
        table = table.replace("num = 0;", "", 1)
    elif change == "inconsistent count":
        table = table.replace("num = 3;", "num = 2;")
    elif change == "stale indexed scalar":
        table = table.replace("num = 0;", "num = 0; item[0] = { damageScale = 1; }", 1)
    write(tmp_path, "decls/entitydamage/body.decl", table)
    write(tmp_path, "meshes/body.bmd6skl", "")
    model = '''mesh "meshes/body.md6mesh"
        damageGroup "head" { head } damageGroup "chest" { origin hips } damageGroup "back" { tail }
        hitTestGroup "head" { head { radius 3 } }
        hitTestGroup "back" { tail { radius 7 } }'''
    if change == "no critical joint":
        model = model.replace("tail { radius", "arm { radius")
    elif change == "no head volume":
        model = model.replace('hitTestGroup "head"', 'hitTestGroup "bad"')
    write(tmp_path, "meshes/body.md6.decl", model)
    plan = Contract()
    check_groups(plan, tmp_path)
    assert [r["kind"] for r in plan.findings] == expected
