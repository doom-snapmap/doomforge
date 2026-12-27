"""DOOM 2016's death burn-away (doom2016.effects.burnaway): the group rule on synthetic decls, then proved on the
installed game's own fx decls (skipped plainly without the installed game)."""
from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.effects import burnaway as B


def _item(i, name, group, kind, starts, extra=""):
    conds = "".join(f'item[{k}] = "{c}"; ' for k, c in enumerate(starts))
    return (f'item[{i}] = {{ name = "{name}"; group = "{group}"; type = "{kind}"; '
            f'startCondition = {{ num = {len(starts)}; {conds}}} {extra} }}')


FADE = 'renderParmParms = { declRenderParm = "deathfadeopacity"; }'
DEATHS = ["FX_START_DEATH_1", "FX_START_DEATH_2", "FX_START_DEATH_3", "FX_START_DEATH_4"]


def _events(*items):
    return parse("{ edit = { editEvents = { num = %d; %s } } }" % (len(items), " ".join(items))).find("edit", "editEvents")


def _names(items):
    return [unquote(i.scalar("name")) for i in items]


def test_the_burn_away_is_the_fade_group_on_the_burn_condition():
    ev = _events(_item(0, "blade", "swipe", "FX_MODEL", ["FX_CINEMATIC_5"]),
                 _item(1, "turn_off_glow", "death", "FX_RENDERPARM", DEATHS, 'renderParmParms = { declRenderParm = "color"; }'),
                 _item(2, "death_fade", "death", "FX_RENDERPARM", ["FX_START_DEATH_2"], FADE),
                 _item(3, "burn_away_fire", "death", "FX_PARTICLE", ["FX_START_DEATH_2"]),
                 _item(4, "reveal", "other", "FX_RENDERPARM", ["FX_START_DEATH_2"]),
                 _item(5, "spray", "death", "FX_PARTICLE", ["FX_START_DEATH_3"]))
    assert _names(B.burn_away(ev)) == ["turn_off_glow", "death_fade", "burn_away_fire"]


def test_a_model_fade_marks_the_group_too_and_no_fade_means_none():
    ev = _events(_item(0, "death_fade", "death_Copy", "FX_FADE_PARENT", ["FX_START_DEATH_2"]),
                 _item(1, "sound_burn_away", "death_Copy", "FX_SOUND", ["FX_START_DEATH_2"]))
    assert _names(B.burn_away(ev)) == ["death_fade", "sound_burn_away"]
    assert B.burn_away(_events(_item(0, "explosion", "Destroyed", "FX_SOUND", ["FX_START_DEATH_2"]))) == []
    assert B.burn_away(None) == []


def test_replace_takes_the_own_out_and_puts_the_borrowed_at_the_end():
    ev = _events(_item(0, "blade", "swipe", "FX_MODEL", ["FX_CINEMATIC_5"]),
                 _item(1, "death_fade", "death", "FX_RENDERPARM", ["FX_START_DEATH_2"], FADE),
                 _item(2, "burn_away_fire", "death", "FX_PARTICLE", ["FX_START_DEATH_2"]),
                 _item(3, "lights", "ambient", "FX_LIGHT", ["FX_NONE"]))
    borrowed = list(B._items(_events(_item(0, "death_fade", "death_Copy_Copy", "FX_RENDERPARM", ["FX_START_DEATH_2"], FADE),
                                     _item(1, "sound_burn_away", "death_Copy_Copy", "FX_SOUND", ["FX_START_DEATH_2"]))))
    removed, added = B.replace(ev, borrowed)
    assert removed == ["death_fade", "burn_away_fire"] and added == ["death_fade", "sound_burn_away"]
    assert [i.key for i in B._items(ev)] == [f"item[{k}]" for k in range(4)]
    assert _names(B._items(ev)) == ["blade", "lights", "death_fade", "sound_burn_away"]
    assert ev.scalar("num") == "4"
    assert B._items(ev)[2] is not borrowed[0]          # copies
    removed, added = B.replace(ev, None)               # a gore graph's fx: removed, nothing put in
    assert removed == ["death_fade", "sound_burn_away"] and added == [] and ev.scalar("num") == "2"


def test_body_burn_is_cancellable_idempotent_and_checked():
    from mounts.sdk.core.decl.decltext import write
    from mounts.sdk.doom2016.checks import death

    source = _events(_item(0, "death_fade", "death", "FX_RENDERPARM", [B.BURN_CONDITION], FADE),
                     _item(1, "glow", "death", "FX_RENDERPARM", DEATHS))
    group = B.StockBurnAway(B._items(source), "body", [], 1)
    tree = parse("{ edit = { editEvents = { num = 0; } } }")
    events = tree.find("edit", "editEvents")
    B.replace(events, group.body_items())
    first = write(tree)
    B.replace(events, group.body_items())
    assert write(tree) == first
    assert B.fade_conditions(source) == {"FX_START_DEATH_2"}
    fast, glow, slow = B._items(events)
    assert B._conditions(glow, "startCondition") == [*DEATHS, "FX_START_DEATH_BFG"]
    assert B._conditions(fast, "startCondition") == B._conditions(slow, "stopCondition") == [
        "FX_START_DEATH_2", "FX_START_DEATH_BFG"]
    assert B._conditions(slow, "startCondition") == ["FX_START_DEATH_1"]
    for item, delay in ((fast, "0.1"), (slow, "3.1")):
        assert all(item.scalar("delay", axis) == delay for axis in "xy")
        assert item.scalar("fadeInTime") == "0.95" and B.fades(item)
    assert slow.scalar("duration") == "20"
    expected, early = death.death_items(first)
    assert not early and len(expected) == 3
    slow.remove("stopCondition")
    assert death._sig(death.death_items(write(tree))[0]) != death._sig(expected)


# ------------------------------------------------------------------ the installed game

def _doom():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base" / "snap_gameresources.pindex").is_file() else None


@pytest.fixture(scope="module")
def game():
    root = _doom()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap.stock import StockText

    index = StockIndex(root)
    return index, StockText(index)


def test_the_rule_reads_every_stock_demons_burn_away(game):
    _index, st = game
    found, left = 0, {}
    for name in st.names("fx"):
        if not name.startswith("fx/creatures/"):
            continue
        ev = parse(st.text(f"fx/{name}")).find("edit", "editEvents")
        rule = B.burn_away(ev)
        found += bool(rule)
        out = [unquote(i.scalar("name")) for i in B._items(ev) if B._starts_burn(i) and all(i is not r for r in rule)]
        if out:
            left[name] = out
    assert found == 31
    assert left == {"fx/creatures/pinky_spectre": ["FADE_IN_DEATH"],
                    "fx/creatures/spider_mastermind/smm_pillar": ["particle", "explosion"]}


def test_no_stock_gore_graph_fx_has_one(game):
    import re

    _index, st = game
    fx = {m.group(1) for g in st.names("goregraph") for m in [re.search(r'fxDecl = "([^"]+)"', st.text(f"goregraph/{g}"))]
          if m}
    assert len(fx) == 9
    assert not [f for f in fx if st.has(f"fx/{f}") and B.burn_away(parse(st.text(f"fx/{f}")).find("edit", "editEvents"))]


def test_2016s_burn_away_is_the_set_most_stock_demons_write(game):
    index, _st = game
    s = B.stock(index)
    assert s.demons == 18 and s.fx == "fx/creatures/baron"
    assert sorted(s.shared_by) == sorted(["demons/baron_enc", "demons/pinky_enc", "demons/zombie_scientist_enc",
                                          "demons/zombie_security_enc", "demons/zombie_unwilling_enc",
                                          "demons/hellified_marine _enc", "demons/hellified_marine_shotgunner_enc"])
    assert s.names() == ["death_fade", "sound_burn_away", "death_fire_light", "turn_off_glow"]
    fade = s.items[0]
    assert (fade.scalar("delay", "x"), fade.scalar("duration"), fade.scalar("fadeInTime")) == ("0.6000000238", "3", "1")
    assert ("sound", "play_imp_burn_away") in s.stock_names()
    assert all(index.has_name(n, t) for t, n in s.stock_names())


@pytest.mark.mounted
def test_mounted_body_effect_roundtrip(game, tmp_path):
    from mounts.doom_dark_ages.darkages.effects import inject_burnaway
    from mounts.sdk.doom2016.checks import death

    index, _ = game
    inject_burnaway(tmp_path, "effects/body", index)
    dest = tmp_path / "effects/body.decl"
    before = dest.read_bytes()
    inject_burnaway(tmp_path, "effects/body", index)
    assert dest.read_bytes() == before
    rows, early = death.death_items(before.decode())
    assert not early and len(rows) == 5
    assert {c for row in rows if row["parm"] == "deathfadeopacity" for c in row["starts"]} == {
        "FX_START_DEATH_1", "FX_START_DEATH_2", "FX_START_DEATH_BFG"}
