from pathlib import Path
import re
import subprocess

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, brain
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.checks import product_api
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import lua_env, sdk_lua

pytestmark = pytest.mark.mounted


def test_source_attack_and_replay():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    sdk = sdk_lua()
    if sdk is None or not paths.lua_host().is_file():
        pytest.skip("The combat replay needs the SnapMap+ SDK and Doomforge's Lua host.")
    with SOURCE.open() as c, paths.work_directory() as stage:
        a = brain.read_attack(c, "ai/baron", "combo_1", "first_right", "150_right")
        assert a.criteria[0]["height_min"] == pytest.approx(metres_to_units(-4))
        assert a.criteria[1]["distance_max"] == pytest.approx(metres_to_units(5.5))
        assert (a.criteria[1]["yaw"], a.criteria[1]["yaw_half"]) == (15, 50)
        assert a.visibility and a.direct_nav and a.finish_timers == {"attack": 1, "leap": 0}
        assert a.lead == pytest.approx(0.4)
        control = brain.read_attack(c, "ai/acolyte", "melee", "melee_near", "melee_near_forward")
        assert control.via == "animweb/characters/acolyte/melee/attack_melee_near_forward"
        assert control.criteria[-1]["distance_max"] == pytest.approx(metres_to_units(2))
        assert "yaw_half" not in control.criteria[-1]
        with pytest.raises(SourceError, match="VALIDATE_ANIM_DELTA"):
            brain.read_attack(c, "ai/hellknight", "melee", "normal_melee", "melee_forward_close")

        web = a.via.rsplit("/", 2)[0]
        model = "characters/baron/base/baron"
        clips = animation.source_node_clips(c, web, (a.via, a.dest))
        source_damage = "damage/ai/baron/melee"
        animation.write_actor_animation(c, model, clips, stage, "proof000", 0,
                                        source_web=web, damage_refs={source_damage: "decls/damage/melee"})
        brain.emit_brain(stage, "proof000", a, catalog=c, source_damage=source_damage)
        damage = parse((stage / "decls/damage/melee.decl").read_text()).find("edit", "damageParms")
        assert damage.scalar("minDamage") == damage.scalar("maxDamage") == "45"
        md6 = (stage / "meshes/body.md6.decl").read_text()
        sphere = re.search(r'traceGroup "right_arm"\s*\{\s*arm_hand_rt\s*\{[^}]*radius ([\d.]+)', md6)
        assert sphere and float(sphere[1]) == pytest.approx(metres_to_units(0.85))
        assert '"ae_startSphereModelTraceWithAutoStop"' in md6 and '"ae_endSphereModelTrace"' in md6
        assert '"darkages:attack_check"' in md6 and '"darkages:release_wait"' in md6
        scripts = {str(p.relative_to(stage)): p.read_text(encoding="utf-8")
                   for p in (stage / "scripts").rglob("*.lua")}
        assert product_api.check(scripts, product_api.catalogue(sdk.parents[2]), sdk) == []
        result = subprocess.run([paths.lua_host(), Path(__file__).with_name("first_attack_replay.lua"), stage],
                                capture_output=True, text=True, env=lua_env(), timeout=15)
        assert result.returncode == 0, result.stdout + result.stderr
