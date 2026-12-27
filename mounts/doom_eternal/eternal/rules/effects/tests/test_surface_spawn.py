"""Source surface births and genuine death groups keep separate conversion records."""
from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.ledger import Ledger
from mounts.doom_eternal.eternal.ledger.collect import EternalLedger
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx
from mounts.doom_eternal.eternal.rules.effects import fxbuild


def context():
    ctx = Ctx.__new__(Ctx)
    ctx.table, ctx.dropped, ctx.notes = [], [], []
    ctx.corpus = SimpleNamespace(_leaf_enum=lambda *args: ("FX_PARTICLE", "FX_LIGHT"))
    ctx.stock = SimpleNamespace(has_name=lambda name, kind: (name, kind) == ("deathfadeopacity", "renderParm"))
    ctx.src = SimpleNamespace(has=lambda *args: False)
    ctx.carry = lambda *args: None
    return ctx


def test_surface_action_is_reported_at_its_source_slot_with_burn_and_plain_controls():
    tree = parse('''{ edit = { editEvents = { num = 5;
        item[0] = { name = "fade"; type = "FX_RENDERPARM"; group = "burn";
            startCondition = { item[0] = "FX_START_DEATH_2"; }
            renderParmParms = { declRenderParm = "deathfadeopacity"; } }
        item[1] = { name = "embers"; type = "FX_PARTICLE"; group = "burn";
            startCondition = { item[0] = "FX_START_DEATH_2"; } }
        item[2] = { name = "summon fire"; type = "FX_PARTICLE"; group = "spawn";
            startCondition = { item[0] = "FX_SUMMON_START"; item[1] = "FX_EXPLOSIVE_ARMED"; }
            particleParms = { declPrt = "fx/fire"; surfaceSpawning = true; } }
        item[3] = { name = "plain"; type = "FX_PARTICLE"; particleParms = { declPrt = "fx/plain"; } }
        item[4] = { name = "off"; type = "FX_PARTICLE"; particleParms = { surfaceSpawning = false; } }
    } } }''')
    ctx = context()
    fxbuild.prepare_fx(ctx, tree, "a", "fx/a", {"FX_EXPLOSIVE_ARMED"})
    kept = tree.find("edit", "editEvents")
    assert [c.scalar("name") for c in kept.children if c.is_block] == ['"summon fire"', '"plain"', '"off"']
    assert kept.scalar("item[0]", "startCondition", "item[0]") == '"FX_EXPLOSIVE_ARMED"'
    assert kept.scalar("item[0]", "particleParms", "declPrt") == '"fx/fire"'
    assert kept.find("item[0]", "particleParms", "surfaceSpawning") is None

    ledger = EternalLedger.__new__(EternalLedger)
    ledger.ledger = Ledger("fixture")
    for index in range(5):
        ledger.ledger.item("decl.field", "fx/a", f"edit.editEvents.item[{index}].name")
    flag = "particleParms.surfaceSpawning"
    for index in (2, 4):
        ledger.ledger.item("decl.field", "fx/a", f"edit.editEvents.item[{index}].{flag}")
    ledger._generator({"drops": ctx.dropped}, emitted={})
    rows = {r["key"]: r for r in ledger.ledger.rows()}
    assert rows["edit.editEvents.item[1].name"]["category"] == "borrow"
    assert rows[f"edit.editEvents.item[2].{flag}"]["category"] == "deviation"
    assert "rendered surface" in rows[f"edit.editEvents.item[2].{flag}"]["why"]
    assert "disables" in rows[f"edit.editEvents.item[4].{flag}"]["why"]
    assert rows["edit.editEvents.item[3].name"]["fate"] == "unhandled"


def test_only_surface_mode_reports_a_legacy_emitter_count():
    text = '''{ item[5] = { newSystem = true; systemPropertiesNEW = {
        spawnMode = "%s"; emissionTime = 2; cpuSpawnRate = { baseValue = 0.0410000011; }
        lifeTime = { baseValue = 0.5; } maxGpuSpawnedParticles = 4096;
    } } }'''
    for mode in ("SURFACE", "RATE", "AMOUNT", "INSTANT"):
        ctx = context()
        stage = parse(text % ("PSPAWN_MODE_" + mode)).get("item[5]")
        result = fxbuild._rebuild_new(ctx, stage, "sparks", "particle/sparks")
        assert result.scalar("systemProperties", "totalParticles") == "1"
        rows = [row for row in ctx.table if row["eternal_key"].endswith("spawnMode")]
        if mode == "SURFACE":
            assert len(rows) == 1
            assert rows[0]["key"] == "edit.stages.item[5].systemProperties.totalParticles"
            assert "emitter count only" in rows[0]["rule"]
        else:
            assert rows == []


def test_compacted_events_and_conditions_keep_their_original_fields(monkeypatch):
    from mounts.doom_eternal.eternal.rules.chassis.core import source_fields, transform

    tree = parse('''{ edit = { editEvents = { num = 3;
        item[0] = { type = "FX_LIGHT"; enabled = false; name = "same"; size = 99; }
        item[3] = { type = "FX_PARTICLE"; name = "same"; size = 2; badKey = 17;
            startCondition = { num = 2; item[0] = "FX_UNUSED"; item[2] = "FX_NONE"; }
            particleParms = { declPrt = "p"; } }
        item[7] = { type = "FX_LIGHT"; name = "lamp"; size = 7; }
    } } }''')
    ctx = context()
    ctx.corpus.has = lambda _, path, **kw: not path.endswith("badKey")
    ctx.corpus.is_enum_value = lambda value: False
    monkeypatch.setattr(fxbuild, "particle_stage_sounds", lambda *args: ["hum"])
    origins = source_fields(tree, "fx/a")
    fxbuild._prepare_fx_rows(ctx, tree, "a", "fx/a", {"FX_NONE"}, origins, 0)
    result = transform(ctx, tree, "fx", "a", "fx/a", [], origins=origins)
    events = result.find("edit", "editEvents")
    assert [item.scalar("name") for item in events.children if item.is_block] == ['"same"', '"lamp"', '"same_sound"']
    base = "edit.editEvents.item"
    rows = {r["key"]: r for r in ctx.table}
    assert rows[f"{base}[0].size"]["eternal_key"] == f"{base}[3].size"
    assert rows[f"{base}[0].size"]["eternal_value"] == "2"
    assert rows[f"{base}[0].startCondition.item[0]"]["eternal_key"] == f"{base}[3].startCondition.item[2]"
    assert rows[f"{base}[1].size"]["eternal_key"] == f"{base}[7].size"
    assert rows[f"{base}[2].name"]["eternal_decl"] == ""
    removed = {r["key"] for r in ctx.dropped}
    assert f"{base}[3].badKey" in removed
    assert f"{base}[3].startCondition.item[0]" in removed
    assert f"{base}[0].badKey" not in removed


def test_wound_actions_record_original_and_appended_slots():
    from mounts.doom_eternal.eternal.rules.gore.build import _carry_events

    source = parse('''{ item[7] = { type = "FX_LIGHT"; name = "blood";
        startCondition = { num = 1; item[0] = "FX_UNUSED"; } } }''').get("item[7]")
    host = parse('{ editEvents = { num = 1; item[0] = { name = "host"; } } }').get("editEvents")
    ctx = context()
    ctx.corpus.has = lambda *args, **kwargs: True
    ctx.corpus.is_enum_value = lambda value: False
    _carry_events(ctx, [("other", source)], "FX_NONE", "host", {"FX_NONE"}, host)
    assert host.scalar("item[1]", "name") == '"blood"'
    row, = [r for r in ctx.table if r["key"].endswith(".name")]
    assert (row["key"], row["eternal_decl"], row["eternal_key"]) == (
        "edit.editEvents.item[1].name", "fx/other", "edit.editEvents.item[7].name")


def test_sound_stop_fade_is_an_action_setting_in_the_source_only():
    from mounts.doom_eternal.eternal.rules.chassis.fields import mechanical_drop

    key = "edit.editEvents.item[71].soundParms.allowStopFade"
    refused = "no 2016 fx decl writes this key"
    assert "keep the sound action active" in mechanical_drop("fx", key, "true", refused)
    assert "disables" in mechanical_drop("fx", key, "false", refused)
    assert mechanical_drop("fx", key.replace("soundParms", "lightParms"), "true", refused) == refused
    assert mechanical_drop("fx", key, "true", "source field carried") == "source field carried"
