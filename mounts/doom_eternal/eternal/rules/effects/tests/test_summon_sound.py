from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis import summon
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx
from mounts.doom_eternal.eternal.rules.effects import fxbuild


def test_explode_hook_only_fills_empty_detonation_action_on_related_effect():
    ctx = Ctx.__new__(Ctx)
    ctx.table, ctx.dropped, ctx.notes = [], [], []
    ctx.corpus = SimpleNamespace(_leaf_enum=lambda *args: ("FX_SOUND",))
    source = {
        ("explosion", "blast"): parse('{ edit = { fxEntityDef = "emitter"; } }'),
        ("entitydef", "emitter"): parse('{ edit = { fxEffect = "glow"; } }'),
    }
    ctx.src = SimpleNamespace(has=lambda *key: key in source, tree=lambda *key: source[key])
    behavior = parse("""{ soundInfo = { soundHooks = { num = 2;
        item[0] = { name = "spawn"; soundEvent = "swoosh"; }
        item[1] = { name = "explode"; soundEvent = "bang"; }
    } } }""")
    summon._explosion_hook(ctx, "blast", "pet", behavior)
    for name in ("glow", "other"):
        tree = parse("""{ edit = { editEvents = { num = 3;
            item[0] = { name = "a"; type = "FX_SOUND"; startCondition = { item[0] = "FX_DETONATE_START"; } }
            item[1] = { name = "b"; type = "FX_SOUND"; startCondition = { item[0] = "FX_DETONATE_START"; }
                        soundParms = { startSoundEvent = "explicit"; } }
            item[2] = { name = "c"; type = "FX_SOUND"; startCondition = { item[0] = "FX_NONE"; } }
        } } }""")
        fxbuild.prepare_fx(ctx, tree, name, "fx/" + name, {"FX_DETONATE_START", "FX_NONE"})
        sounds = tree.find("edit", "editEvents")
        assert sounds.scalar("item[0]", "soundParms", "sound") == ('"bang"' if name == "glow" else None)
        assert sounds.scalar("item[1]", "soundParms", "sound") == '"explicit"'
        assert sounds.find("item[2]", "soundParms") is None
