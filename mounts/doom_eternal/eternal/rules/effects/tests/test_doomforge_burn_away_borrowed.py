"""The port's death burn-away is DOOM 2016's (doomforge.eternal.rules.effects.burnaway; R-TY7, synthetic, no game data).

Before the rule the first ported demon's fx kept Eternal's burn-away (its fire and ember particles, its 1.6 s ramp, no
sound) and the second's faded its whole model out: Eternal's items are not carried, a body's fx decl gets 2016's, a gore
graph's fx decl none."""
from __future__ import annotations

import types

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.effects import burnaway as B
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX
from mounts.doom_eternal.eternal.rules.effects import burnaway as EB


def _fx(*items):
    return parse("{ edit = { editEvents = { num = %d; %s } } }" % (len(items), " ".join(items)))


def _it(i, name, kind, starts, extra="", group="death_Copy_Copy"):
    conds = "".join(f'item[{k}] = "{c}"; ' for k, c in enumerate(starts))
    return (f'item[{i}] = {{ name = "{name}"; group = "{group}"; type = "{kind}"; '
            f'startCondition = {{ num = {len(starts)}; {conds}}} {extra} }}')


FADE = 'renderParmParms = { declRenderParm = "deathfadeopacity"; }'
ETERNAL = (_it(0, "blade", "FX_MODEL", ["FX_CINEMATIC_5"], group="swipe"),
           _it(1, "death_fade", "FX_RENDERPARM", ["FX_START_DEATH_2"], FADE),
           _it(2, "burn_away_fire", "FX_PARTICLE", ["FX_START_DEATH_2"], 'particleParms = { declPrt = "x/burn"; }'),
           _it(3, "burn_away_embers", "FX_PARTICLE", ["FX_START_DEATH_2"]))
STOCK = (_it(0, "death_fade", "FX_RENDERPARM", ["FX_START_DEATH_2"], FADE),
         _it(1, "sound_burn_away", "FX_SOUND", ["FX_START_DEATH_2"], 'soundParms = { sound = "play_imp_burn_away"; }'))


class _Ctx:
    def __init__(self):
        self.out, self.stock, self.refs, self.drops, self.rows, self.notes = {}, object(), [], [], [], []

    def stock_ref(self, t, n):
        self.refs.append((t, n))
        return n

    def drop(self, *a):
        self.drops.append(a)

    def row(self, *a):
        self.rows.append(a)

    def note(self, *a):
        self.notes.append(a)


def _names(root):
    return [unquote(i.scalar("name")) for i in B._items(root.find("edit", "editEvents"))]


def _convert(ctx, name, tree):
    """What prepare_fx keeps of an Eternal fx decl: every item but the burn-away (no other rule in this test)."""
    events = tree.find("edit", "editEvents")
    gone = EB.not_carried(ctx, name, f"fx/{name}", events)
    events.children = [c for c in events.children if all(c is not g for g in gone)]
    B.renumber(events)
    ctx.out[("fx", name)] = types.SimpleNamespace(root=tree)
    return tree


def test_a_body_burns_away_as_2016_and_a_gore_graphs_fx_burns_nothing(monkeypatch):
    stock = B.StockBurnAway(items=B._items(_fx(*STOCK).find("edit", "editEvents")), fx="fx/creatures/baron",
                            shared_by=["demons/baron_enc", "demons/pinky_enc"], demons=18)
    monkeypatch.setattr(B, "stock", lambda index: stock)
    ctx = _Ctx()
    for name, tree in (("x/demon", _fx(*ETERNAL)), ("x/demon_gore", _fx(*ETERNAL)), ("x/other", _fx(ETERNAL[0]))):
        _convert(ctx, name, tree)
    # Eternal's items are gone at conversion, before anything they name (a particle) is carried
    assert "x/burn" not in str([c.value for c in ctx.out[("fx", "x/demon")].root.find("edit", "editEvents").children])
    assert [d[2] for d in ctx.drops] == ["edit.editEvents.item[1] (death_fade)",
                                         "edit.editEvents.item[2] (burn_away_fire)",
                                         "edit.editEvents.item[3] (burn_away_embers)"] * 2
    for key, text in ((("entityDef", "ai/x"), '{ edit = { fxDecl = "%sx/demon"; } }'),
                      (("entityDef", "gore/x_body"), '{ edit = { fxDecl = "%sx/demon"; } }'),
                      (("goreGraph", "ai/x"), '{ edit = { gore = { fxDecl = "%sx/demon_gore"; } } }')):
        ctx.out[key] = types.SimpleNamespace(root=parse(text % PREFIX))
    report = EB.borrow(ctx)
    body = ctx.out[("fx", "x/demon")].root
    assert _names(body) == ["blade", "death_fade", "sound_burn_away", "post_idle_fade"]
    assert _names(ctx.out[("fx", "x/demon_gore")].root) == ["blade"]
    assert _names(ctx.out[("fx", "x/other")].root) == ["blade"]
    assert report["fx"]["x/demon"] == {"owner": "body", "removed": ["death_fade", "burn_away_fire", "burn_away_embers"],
                                       "added": ["death_fade", "sound_burn_away", "post_idle_fade"]}
    assert report["fx"]["x/demon_gore"]["owner"] == "gore graph" and report["fx"]["x/demon_gore"]["added"] == []
    assert "x/other" not in report["fx"]
    assert report["borrowed_from"]["fx"] == "fx/creatures/baron"
    assert ("sound", "play_imp_burn_away") in ctx.refs and ("renderParm", "deathfadeopacity") in ctx.refs
    events = body.find("edit", "editEvents")
    assert events.scalar("num") == "4"
    _, fast, sound, delayed = B._items(events)
    triggers = ["FX_START_DEATH_2", "FX_START_DEATH_BFG"]
    assert B._conditions(fast, "startCondition") == B._conditions(sound, "startCondition") == triggers
    assert B._conditions(delayed, "stopCondition") == triggers
    assert B.fades(delayed) and B._conditions(delayed, "startCondition") == ["FX_START_DEATH_1"]
    assert [row[6] for row in ctx.rows] == [", ".join(triggers)] * 2 + ["FX_START_DEATH_1"]


def test_without_a_burn_away_nothing_is_borrowed(monkeypatch):
    monkeypatch.setattr(B, "stock", lambda index: (_ for _ in ()).throw(AssertionError("no stock read")))
    ctx = _Ctx()
    _convert(ctx, "x/other", _fx(ETERNAL[0]))
    ctx.out[("entityDef", "ai/x")] = types.SimpleNamespace(root=parse('{ edit = { fxDecl = "%sx/other"; } }' % PREFIX))
    assert EB.borrow(ctx) == {"borrowed_from": None, "fx": {}}
    assert _names(ctx.out[("fx", "x/other")].root) == ["blade"]
