from pathlib import Path
import subprocess

import pytest

from mounts.cod_waw.codwaw.gunplay import kick_lua, kick_recipe, weapon_fields
from mounts.cod_waw.codwaw.read.weapon import WeaponDef


def source(name, interval):
    fields = {"fireType": "Full Auto", "fireTime": interval, "gunMaxPitch": "8", "gunMaxYaw": "40",
              "clipSize": "115" if name == "zombie_ppsh_upgraded" else "71"}
    for pose, values in (("hip", (-5,-30,-25,25,1000,1200,100,100,0,20,35,30,-30,1500)),
                         ("ads", (5,15,-10,15,700,2000,35,10,75,25,40,35,-40,1700))):
        names = ("GunKickPitchMin","GunKickPitchMax","GunKickYawMin","GunKickYawMax","GunKickAccel",
                 "GunKickSpeedMax","GunKickSpeedDecay","GunKickStaticDecay","GunKickReducedKickPercent",
                 "ViewKickPitchMin","ViewKickPitchMax","ViewKickYawMin","ViewKickYawMax","ViewKickCenterSpeed")
        fields.update({pose+k: str(v) for k,v in zip(names, values, strict=True)})
        fields[pose+"GunKickReducedKickBullets"] = "0"
    return WeaponDef(name, fields)


@pytest.mark.parametrize("name,interval,ms", [
    ("zombie_ppsh", ".048", 48), ("zombie_ppsh_upgraded", ".038", 38),
])
def test_retail_firing_and_independent_kick(name, interval, ms):
    weapon = source(name, interval)
    fields = weapon_fields(weapon)
    assert fields["initialBurstMode"] == "BURSTMODE_FULLAUTO" and fields["hasLoopingShootState"]
    assert not fields["hasShootAgainState"] and fields["shotsPerLoopingShootAnim"] == weapon.integer("clipSize")
    assert fields["ignoreFiringInterval"] and not fields["scaleShootAnimToFiringInterval"]
    assert fields["firingInterval"] == fields["otherFireModeFiringInterval"] == ms
    assert fields["hasWeaponFeedBackADS"]
    for key in ("weaponFeedBack", "weaponFeedBackADS"):
        assert all(fields[key][axis]["kick"] == 0 for axis in ("kickPitch", "kickYaw", "kickRoll", "kickFov"))
    profile = kick_recipe(weapon)
    assert profile["hip"]["gp1"] == -30 and profile["ads"]["gp1"] == 15
    assert profile["hip"]["drag"] == 100 and profile["ads"]["drag"] == 10
    assert profile["hip"]["center"] == 1500 and profile["ads"]["center"] == 1700


def test_kick_runtime_respects_signs_caps_and_centering(tmp_path):
    import os
    from mounts.sdk.core.paths import lua_host
    binary = Path(os.environ.get("DOOMFORGE_LUA", lua_host()))
    if not binary.is_file():
        pytest.skip("Lua 5.4 is unavailable")
    script = """local m=dofile(arg[1]); local p=""" + kick_lua(source("fixture", ".048")) + """
    local function sample(z)
        local s=m.new('w',0,0); m.shot(s,p,z,0,function() return .25 end)
        assert(s.view[3][2] == -.5*s.view[2][2])
        local velocity=s.gun[1][2]; m.advance(s,p,z,.005)
        local pos=s.gun[1][1]; assert(s.view[1][1]<0)
        m.advance(s,p,z,1); assert(s.view[1][1]==0 and s.gun[1][1]==0)
        return pos,velocity
    end
    local hip,hv=sample(0); local ads,av=sample(1)
    assert(hv==-11.25 and av==7.5 and hip<0 and ads>0)
    local s=m.new('w',0,0); s.gun[1]={7,10000}; m.advance(s,p,0,.005)
    assert(s.gun[1][1]==8 and s.gun[1][2]<=0)
    m.shot(s,p,0,.05,function() return 0 end)
    m.shot(s,p,0,.10,function() return 1 end)
    assert(s.view[1][2]==-35 and s.view[2][2]==-30 and s.burst==2)
    -- A fixed impulse makes the frame-sign and settling-time assertions repeatable.
    math.random = function() return .5 end
    local base={pitch=9,yaw=22,roll=3}; local t=m.new('w',10,0)
    assert(m.frame(t,p,0,10,.04,base)==nil)
    m.frame(t,p,0,13,.16,base); assert(t.shot==13 and t.burst==3)
    local result=m.frame(t,p,0,13,.165,base)
    assert(result and result.angles.pitch<base.pitch and result.hands_angles.pitch<0)
    local _,reset=m.frame(t,p,0,0,.170,base); assert(reset)
    assert(m.frame(t,p,0,13,.95,base)==nil)
    """
    harness = tmp_path / "impulses.lua"
    harness.write_text(script.replace("arg[1]", repr((Path(__file__).resolve().parents[1] / "kick.lua").as_posix())), encoding="ascii")
    result = subprocess.run([str(binary), str(harness)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
