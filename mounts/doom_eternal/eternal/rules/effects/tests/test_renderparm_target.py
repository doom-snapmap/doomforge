"""A kept render-parameter action must have a destination in the target engine."""
from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.ledger import Ledger, session, track
from mounts.doom_eternal.eternal.ledger.collect import EternalLedger
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx
from mounts.doom_eternal.eternal.rules.effects import fxbuild


def test_renderparm_actions_keep_their_target_and_timing_or_are_omitted_together():
    ctx = Ctx.__new__(Ctx)
    ctx.table, ctx.dropped, ctx.notes = [], [], []
    ctx.src = SimpleNamespace(has=lambda *args: False)
    ctx.corpus = SimpleNamespace(_leaf_enum=lambda *args: {"FX_RENDERPARM", "FX_LIGHT"})
    ctx.stock = SimpleNamespace(has_name=lambda name, kind: kind == "renderParm" and name == "supported_tint")
    items = parse('''{ edit = { editEvents = { num = 5;
        item[0] = { name = "future_lid"; type = "FX_RENDERPARM";
            renderParmParms = { declRenderParm = "unsupported_tint"; } }
        item[1] = { name = "empty"; type = "FX_RENDERPARM"; renderParmParms = {} }
        item[2] = { name = "no_block"; type = "FX_RENDERPARM"; }
        item[3] = { name = "row_needing_no_parm"; type = "FX_LIGHT"; duration = 50; }
        item[4] = { name = "future_fade"; type = "FX_RENDERPARM"; duration = 4000;
            fadeInTime = 600; startCondition = { num = 1; item[0] = "FX_START_DEATH_1"; }
            renderParmParms = { declRenderParm = "supported_tint"; forceValueWhenStopped = true; } }
    } } }''')
    fxbuild.prepare_fx(ctx, items, "future_fx", "fx/future_fx", {"FX_START_DEATH_1"})
    events = items.find("edit", "editEvents")
    assert events.scalar("num") == "2"
    assert events.get("item[0]").scalar("name") == '"row_needing_no_parm"'
    healthy = events.get("item[1]")
    assert healthy.scalar("name") == '"future_fade"'
    assert healthy.scalar("renderParmParms", "declRenderParm") == '"supported_tint"'
    assert healthy.scalar("renderParmParms", "forceValueWhenStopped") == "true"
    assert healthy.scalar("startCondition", "item[0]") == '"FX_START_DEATH_1"'
    assert (healthy.scalar("duration"), healthy.scalar("fadeInTime")) == ("4000", "600")
    assert [(r["key"], unquote(r["value"])) for r in ctx.dropped] == [
        ('edit.editEvents.item[0] ("future_lid")', "unsupported_tint"),
        ('edit.editEvents.item[1] ("empty")', ""),
        ('edit.editEvents.item[2] ("no_block")', ""),
    ]
    ledger = EternalLedger.__new__(EternalLedger)
    ledger.ledger = Ledger("fixture")
    field = "edit.editEvents.item[0].renderParmParms.declRenderParm"
    ledger.ledger.item("decl.field", "fx/future_fx", field, '"unsupported_tint"')
    ledger._generator({"drops": ctx.dropped}, emitted={})
    row, = ledger.ledger.rows()
    assert row["fate"] == "dropped" and row["category"] == "deviation" and "unsupported_tint" in row["why"]


def test_unavailable_destructible_target_does_not_claim_a_converted_start():
    text = '''{ edit = { editEvents = { num = 1; item[7] = { name = "chill"; type = "FX_RENDERPARM";
        startCondition = { num = 1; item[0] = "FX_DESTRUCT_START"; }
        renderParmParms = { declRenderParm = "winter_mask"; } } } } }'''
    name = "elsewhere/chill"
    src = "fx/" + name
    ctx = Ctx(SimpleNamespace(has=lambda *a: True, tree=lambda *a: track(parse(text), src)),
              SimpleNamespace(record=lambda *a: {"enum": ["FX_NONE"]}), SimpleNamespace(has_name=lambda *a: False), set())
    record = EternalLedger.__new__(EternalLedger)
    record.ledger = Ledger("fixture")
    fields = ("name", "type", "startCondition.item[0]", "renderParmParms.declRenderParm")
    for key in fields:
        record.ledger.item("decl.field", src, "edit.editEvents.item[7]."+key)
    with session(record.ledger):
        assert fxbuild.convert_fx(ctx, name, fxbuild.DESTRUCT_CONDITIONS, receiver="elsewhere/plates") is None
    record.ledger.apply_observed()
    record._generator({"table": ctx.table, "drops": ctx.dropped}, emitted={})
    assert not ctx.table
    assert all(r["fate"] == "dropped" and "winter_mask" in r["why"] for r in record.ledger.rows())
