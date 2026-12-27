"""The Eternal side of the SnapMap contract (doomforge.eternal.rules.snapmap.contract): the boss fact read from
Eternal's encounter budget, and the Toybox and codex text read from its codex and string tables. The rules on small
decl sets first, then (with the install) the class of every demon Eternal prices."""

from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.snapmap import contract as K


class FakeGame:
    def __init__(self, decls: dict[tuple[str, str], str], tables: dict[str, dict[str, str]] | None = None):
        self.decls, self.tables = decls, tables or {}

    def names(self, t):
        return sorted(n for (tt, n) in self.decls if tt == t)

    def tree(self, t, n):
        text = self.decls.get((t, n))
        return parse(text) if text is not None else None

    def languages(self):
        return sorted(self.tables)

    def text(self, key, lang):
        return self.tables[lang].get(key.lower())


def _entity(behavior=None, inherit=None, codex=None):
    edit = ""
    if behavior:
        edit += f'aiEditable = {{ behaviors = {{ decl = "{behavior}"; }} }}\n'
    if codex:
        edit += f'aiConstants = {{ aiDeathCodex = "{codex}"; }}\n'
    head = f'inherit = "{inherit}";\n' if inherit else ""
    return "{\n" + head + "edit = {\n" + edit + "}\n}\n"


def _behavior(cls):
    return '{\nedit = {\nmonsterClass = "%s";\n}\n}\n' % cls


DECLS = {
    ("aibehavior", "b/fodder"): _behavior("AI_SIZE_CLASS_FODDER"),
    ("aibehavior", "b/super"): _behavior("AI_SIZE_CLASS_SUPERHEAVY"),
    ("aibehavior", "b/boss"): _behavior("AI_SIZE_CLASS_BOSS"),
    ("entitydef", "ai/small"): _entity("b/fodder"),
    ("entitydef", "ai/big"): _entity("b/super"),
    ("entitydef", "ai/biggest"): _entity("b/super"),
    ("entitydef", "ai/biggest/variant"): _entity(inherit="ai/biggest"),
    ("entitydef", "ai/unpriced_boss"): _entity("b/boss"),
    ("entitydef", "ai/priced_boss"): _entity("b/boss"),
    ("actorpopulation", "pop/a"): """{ edit = { aiTypeDefAssignments = { num = 4;
        item[0] = { entityDef = "ai/small"; pointValue = 2; }
        item[1] = { entityDef = "ai/big"; pointValue = 70; }
        item[2] = { entityDef = "ai/biggest"; pointValue = 100; }
        item[3] = { entityDef = "ai/priced_boss"; pointValue = 250; } } } }""",
    ("actorpopulation", "pop/b"): "{ edit = { aiTypeDefAssignments = { num = 1; item[0] = { entityDef = \"ai/x\"; } } } }",
}


def test_the_boss_fact_is_the_boss_class_or_the_top_price_outside_it():
    game = FakeGame(DECLS)
    tree_of = game.tree
    K.encounter_prices.cache_clear()
    assert K.encounter_prices(game)["ai/biggest"] == (100, "AI_SIZE_CLASS_SUPERHEAVY")
    assert not K.boss(tree_of, "ai/small", game)
    assert not K.boss(tree_of, "ai/big", game)                 # its size class's top tier, below the top price
    assert K.boss(tree_of, "ai/biggest", game)                 # the top price outside the boss class
    assert K.boss(tree_of, "ai/biggest/variant", game)         # priced through its parent
    assert K.boss(tree_of, "ai/unpriced_boss", game)           # the boss class, priced or not
    assert K.boss(tree_of, "ai/priced_boss", game)
    assert K.size_class(tree_of, "ai/biggest/variant") == "AI_SIZE_CLASS_SUPERHEAVY"


RECIPE = {"string_keys": {"name": "n", "desc": "d"}, "strings": {"n": "Own name", "d": "Own words"}}


def test_the_text_is_the_codex_entrys_in_every_language_2016_holds():
    decls = dict(DECLS)
    decls[("entitydef", "ai/coded")] = _entity("b/super", codex="codex/x")
    decls[("codex", "codex/x")] = '{ edit = { headerName = "#str_x"; discoveredDescription = "#str_x_desc"; } }'
    tables = {"english": {"#str_x": "Name", "#str_x_desc": "Words"},
              "traditional_chinese": {"#str_x": "?", "#str_x_desc": "?"},
              "korean": {"#str_x": "??", "#str_x_desc": "?"}}          # DOOM 2016 has no Korean table
    game = FakeGame(decls, tables)
    out = K.strings(game.tree, "ai/coded", RECIPE, game)
    assert out == {"en": {"n": "Name", "d": "Words"}, "zh-Hant": {"n": "?", "d": "?"}}
    # no codex text: the recipe's own (English)
    assert K.strings(game.tree, "ai/small", RECIPE, game) == {"en": {"n": "Own name", "d": "Own words"}}


def test_short_toybox_text_keeps_codex_and_other_locales():
    decls = {
        ("entitydef", "ai/coded"): _entity("b/super", codex="codex/x"),
        ("codex", "codex/x"): '{ edit = { headerName = "#str_n"; discoveredDescription = "#str_d"; } }',
    }
    game = FakeGame(decls, {"english": {"#str_n": "Name", "#str_d": "Story"},
                            "french": {"#str_n": "Nom", "#str_d": "Histoire"}})
    recipe = {"string_keys": dict(RECIPE["string_keys"], toybox="brief"),
              "strings": dict(RECIPE["strings"], brief="Take cover.")}
    assert K.strings(game.tree, "ai/coded", recipe, game) == {
        "en": {"n": "Name", "d": "Story", "brief": "Take cover."},
        "fr": {"n": "Nom", "d": "Histoire", "brief": "Histoire"}}
    assert K.strings(game.tree, "ai/none", recipe, game)["en"]["brief"] == "Take cover."
    d = K.C.Demon("", "", "", "#str_n", "#str_d", "", "", "", (1, 1, 1), None, False, None, 1)
    editor = K._editor_demon(d, recipe)
    single = parse('{ edit = { memberList = { num = 1; item[0] = { memberType = "unused"; } } } }')
    assert K.C.encounter(editor, single).scalar("edit", "descriptionStringId") == '"#str_brief"'
    assert K._editor_demon(d, RECIPE).desc_tag == d.desc_tag == "#str_d"
    with pytest.raises(ValueError, match="toybox"):
        K.strings(game.tree, "ai/coded", dict(recipe, strings=RECIPE["strings"]), game)


def _install():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("ETERNAL_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base").is_dir() else None


@pytest.fixture(scope="module")
def eternal(tmp_path_factory):
    root = _install()
    if root is None:
        pytest.skip("needs the DOOM Eternal install (ETERNAL_INSTALL)")
    from mounts.doom_eternal.eternal.read.game import EternalGame

    return EternalGame(install=str(root), cache=tmp_path_factory.mktemp("eternal"))


def test_on_eternals_data_the_top_superheavy_is_the_boss_and_the_rest_join(eternal):
    """R-SM3's class table: of the superheavy class only the top price stays out; the boss class stays out; the
    heavies are unaffected."""
    tree_of = lambda t, n: eternal.tree(t, n) if n else None
    K.encounter_prices.cache_clear()
    boss = {n: K.boss(tree_of, n, eternal) for n in (
        "ai/superheavy/tyrant", "ai/superheavy/baron", "ai/superheavy/marauder", "ai/superheavy/doom_hunter",
        "ai/superheavy/archvile", "ai/heavy/arachnotron", "ai/boss/gladiator", "ai/boss/khan_maykr",
        "ai/boss/icon_of_sin_base", "ai/boss/samuel", "ai/boss/darklord")}
    assert {n for n, b in boss.items() if b} == {"ai/superheavy/tyrant", "ai/boss/gladiator", "ai/boss/khan_maykr",
                                                 "ai/boss/icon_of_sin_base", "ai/boss/samuel", "ai/boss/darklord"}
    names = K.codex_text_keys(tree_of, "ai/superheavy/tyrant")
    assert names and eternal.text(names[0], "english") == "Tyrant"
