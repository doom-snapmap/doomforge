"""The demon's sound bank carries every event its converted data names (M22): the converter names an Eternal
event when Eternal can play it and records the request; a particle stage's sound becomes an FX_SOUND item beside
the item that starts the particle; and the model's root joint joins a damage group as 2016's own demons have it."""

import json
from types import SimpleNamespace

from mounts.doom_eternal.eternal.rules.animation import md6def as M
from mounts.doom_eternal.eternal.emit.emitter import Emitter
from mounts.doom_eternal.eternal.rules.effects import fxbuild
from mounts.doom_eternal.eternal.rules.chassis.core import TOKEN, Ctx
from mounts.sdk.core.decl.decltext import Node, parse, unquote


def _ctx(table=(), eternal=()):
    ctx = Ctx.__new__(Ctx)
    ctx.sounds = set(table)
    ctx.eternal_events = {e.casefold() for e in eternal}
    ctx.sound_requests = set()
    return ctx


def test_an_event_eternal_has_is_named_and_requested():
    ctx = _ctx(table={"play_tyrant_pain"}, eternal={"play_rocket_fly_loop", "play_sfx_melee_impact_player"})
    assert ctx.sound("play_rocket_fly_loop") == f"mods/{TOKEN}/play_rocket_fly_loop_{TOKEN}"
    assert ctx.sound("play_tyrant_pain") == f"mods/{TOKEN}/play_tyrant_pain_{TOKEN}"
    assert ctx.sound("play_SFX_melee_impact_player") is not None        # Eternal's names are case-blind
    assert ctx.sound("play_melee_impact_armor") is None                 # absent from soundmetadata: silent there too
    assert ctx.sound("") is None
    assert ctx.sound_requests == {"play_rocket_fly_loop", "play_tyrant_pain", "play_SFX_melee_impact_player"}


def test_projectile_use_of_a_mixed_case_shot_and_boxed_speed():
    from mounts.doom_eternal.eternal.rules.chassis.build import build_projectiles
    from mounts.doom_eternal.eternal.rules.chassis.core import length

    tree = parse('''{ edit = { fireSoundStart = "Play_Rifle"; notHitscanInfo = { speed = { defaultValue = 45; } } } }''')
    corpus = SimpleNamespace(has=lambda *args, **kwargs: True, is_enum_value=lambda value: False)
    ctx = Ctx(SimpleNamespace(tree=lambda *args: tree), corpus, None, {"play_rifle"})
    ctx.eternal_events.add("play_rifle")
    ctx.plan = {"projectiles": ["bolt"]}
    build_projectiles(ctx)
    output = ctx.out["projectile", "bolt"].root.get("edit")
    assert output.scalar("notHitscanInfo", "speed") == length("45")
    assert unquote(output.scalar("fireSound")) == f"mods/{TOKEN}/play_rifle_{TOKEN}"
    assert ctx.sound_requests == {"play_rifle"}
    assert [r["eternal_key"] for r in ctx.table] == ["edit.fireSoundStart", "edit.notHitscanInfo.speed.defaultValue"]


def test_a_stop_event_a_decl_names_is_carried_as_its_sound_decl_too():
    """R-RF1: a beam damage's damageSoundLoopingStop kept Eternal's raw stop_ name, an event no bank holds, while its
    start was renamed; both prefixes are sound events in both games (2016 VK 0x141687210)."""
    from mounts.doom_eternal.eternal.rules.chassis.build import resolver

    ctx = _ctx(eternal={"play_laser_damage_loop_player", "stop_laser_damage_loop_player"})
    resolve = resolver(ctx)
    assert resolve("play_laser_damage_loop_player", "edit.damageParms.damageSoundLoopingStart") == \
        f"mods/{TOKEN}/play_laser_damage_loop_player_{TOKEN}"
    assert resolve("stop_laser_damage_loop_player", "edit.damageParms.damageSoundLoopingStop") == \
        f"mods/{TOKEN}/stop_laser_damage_loop_player_{TOKEN}"
    assert "stop_laser_damage_loop_player" in ctx.sound_requests


def test_the_decl_transform_hands_a_stop_value_to_the_resolver():
    """R-RF1: the generic transform sent only values with a / or a play_ prefix to the resolver, so a stop_ value was
    copied as Eternal wrote it (the beam damages' damageSoundLoopingStop)."""
    from mounts.doom_eternal.eternal.rules.chassis.build import resolver
    from mounts.doom_eternal.eternal.rules.chassis.core import transform

    ctx = _ctx(eternal={"play_laser_damage_loop_player", "stop_laser_damage_loop_player"})
    ctx.table, ctx.dropped, ctx.carried = [], [], {}
    tree = parse('{ edit = { damageParms = { damageSoundLoopingStart = "play_laser_damage_loop_player"; '
                 'damageSoundLoopingStop = "stop_laser_damage_loop_player"; } } }')
    out = transform(ctx, tree, "damage", "d", "damage/d", [], resolver(ctx), validate_keys=False)
    assert out.scalar("edit", "damageParms", "damageSoundLoopingStop") == \
        f'"mods/{TOKEN}/stop_laser_damage_loop_player_{TOKEN}"'
    assert out.scalar("edit", "damageParms", "damageSoundLoopingStart") == \
        f'"mods/{TOKEN}/play_laser_damage_loop_player_{TOKEN}"'


def test_the_emitter_builds_the_bank_with_the_generators_requests(tmp_path):
    run = tmp_path / "gen-0"
    (run / "contrib").mkdir(parents=True)
    (run / "sound_requests.json").write_text(json.dumps({"events": ["play_rocket_fly_loop", "play_a", "play_a"]}))
    em = SimpleNamespace(generated_contribs=[run / "contrib", tmp_path / "none" / "contrib"], report={})
    assert Emitter._generator_sound_requests(em) == ["play_rocket_fly_loop", "play_a"]
    assert em.report["sound_requests"] == 2


RAIN_PRT = """{
	edit = {
		stages = {
			num = 2;
			item[0] = {
				stageName = "a";
			}
			item[1] = {
				stageName = "ShockwaveFloor";
				sound = {
					event = "play_mortar_incoming";
				}
			}
		}
	}
}"""

RAIN_ITEM = """{
	item[0] = {
		name = "shockwave_large";
		group = "rain_target";
		type = "FX_PARTICLE";
		duration = 1000;
		delay = {
			x = 0.2;
			y = 0.2;
		}
		tagNames = {
			num = 1;
			item[0] = "fx_blade";
		}
		startCondition = {
			num = 1;
			item[0] = "FX_NONE";
		}
		stopCondition = {
			num = 1;
			item[0] = "FX_NONE";
		}
		originType = "FX_ORG_TRACK_POS";
		particleParms = {
			declPrt = "character/tyrant/rain_target";
		}
	}
}"""


def test_a_particle_stage_sound_becomes_an_fx_sound_item():
    src = SimpleNamespace(tree=lambda t, n: parse(RAIN_PRT) if (t, n) == ("particle", "character/tyrant/rain_target")
                          else (_ for _ in ()).throw(KeyError(n)))
    ctx = SimpleNamespace(src=src)
    assert fxbuild.particle_stage_sounds(ctx, "character/tyrant/rain_target") == ["play_mortar_incoming"]
    assert fxbuild.particle_stage_sounds(ctx, "nothing/here") == []
    ev = parse(RAIN_ITEM).get("item[0]")
    snd = fxbuild.particle_sound_item(ev, "play_mortar_incoming")
    assert unquote(snd.scalar("type")) == "FX_SOUND"
    assert unquote(snd.scalar("name")) == "shockwave_large_sound"
    assert unquote(snd.scalar("soundParms", "sound")) == "play_mortar_incoming"
    for key in ("startCondition", "stopCondition", "delay", "originType", "tagNames", "group"):
        assert snd.get(key) is not None, key
    assert snd.get("particleParms") is None and snd.get("duration") is None


def _groups(text):
    return M.parse_text("{\n" + text + "\n}").find("jointGroups")


def test_the_root_joint_joins_the_torso_group_once():
    jg = _groups('jointGroups {\n\tdamageGroup "head" {\n\t\thead\n\t}\n\tdamageGroup "chest" {\n\t\tspine\n\t}\n}')
    assert M.add_root_to_damage_group(jg) == "chest"
    assert M.add_root_to_damage_group(jg) is None
    out = M.write(jg)
    assert out.count("origin") == 1 and out.index("origin") > out.index('"chest"')


def test_the_root_joint_falls_back_to_the_first_group_and_leaves_a_listed_root():
    jg = _groups('jointGroups {\n\tdamageGroup "body" {\n\t\tspine\n\t}\n}')
    assert M.add_root_to_damage_group(jg) == "body"
    jg = _groups('jointGroups {\n\tdamageGroup "base" {\n\t\torigin\n\t}\n\tdamageGroup "chest" {\n\t\tspine\n\t}\n}')
    assert M.add_root_to_damage_group(jg) is None
