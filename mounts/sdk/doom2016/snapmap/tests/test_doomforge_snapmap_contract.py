"""The SnapMap contract writer proved on DOOM 2016's own 18 demons (needs the installed game; skips plainly without it).

Each stock demon fed to the writer as its own stand-in, with no number of its own, must give the rows the game ships
for it: its conductor rows, its score, its single encounter and placeable, its Toybox row's own fields, its kill
stat and the co-op deltas. A rule that cannot write a stock demon's rows is not trusted on a port."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from mounts.sdk.core.decl.decltext import Node, parse, unquote, write
from mounts.sdk.doom2016.snapmap import contract as C
from mounts.sdk.doom2016.snapmap import stock as S


@pytest.mark.parametrize("source_fov,stock_fov,origin,expected", [
    ("{ value = 140; }", "{ value = 360; }", "source", "140"),
    ("120", "{ value = 360; }", "source", "120"),
    (None, "{ value = 150; }", "stand-in", "150"),
    (None, None, None, None),
])
def test_perception_uses_source_or_standin_angle(source_fov, stock_fov, origin, expected):
    def edit(fov):
        entries = "" if fov is None else "fieldOfView = " + fov + ("" if fov.startswith("{") else ";")
        return parse("{ edit = { aiEditable = { perception = { " + entries + " } } } }")
    result = parse("{ edit = { aiEditable = { perception = { existing = 1; } } } }").get("edit")
    assert S.apply_field_of_view(result, edit(source_fov).get("edit"), edit(stock_fov)) == (origin, expected)
    assert result.scalar("aiEditable", "perception", "fieldOfView", "value") == expected
    assert result.scalar("aiEditable", "perception", "existing") == "1"


def test_scripted_combat_preserves_inherited_memory_and_marks_the_actor_once():
    from mounts.sdk.core.decl.inherit import resolved

    parent = parse('''{ edit = { aiEditable = { tempMemoryData = { num = 3;
        item[0] = { key = "inherited"; value = 42; }
        item[1] = { key = "local"; value = 8; }
        item[2] = { key = "unused"; value = 3; }
    } } } }''')
    child = parse('{ inherit = "base"; edit = { aiEditable = { tempMemoryData = { num = 2; } } } }')
    source = resolved(lambda _, n: {"base": parent, "actor": child}.get(n), "entitydef", "actor").get("edit")
    actor = parse('''{ aiEditable = { tempMemoryData = { num = 3;
        item[0] = { key = "smp_scripted_combat"; value = 0; }
        item[1] = { key = "local"; value = 9; }
        item[2] = { key = "smp_scripted_combat"; value = 2; }
    } } }''')
    behavior = parse('{ aiFSMManagerDeclLayersConfig = "baron"; }')
    for _ in range(2):
        S.bind_scripted_combat(actor, source, behavior)
        assert behavior.scalar("aiFSMManagerDeclLayersConfig") == '"common"'
        mem = actor.find("aiEditable", "tempMemoryData")
        assert mem.scalar("num") == "3"
        assert [(r.key, r.scalar("key"), r.scalar("value")) for r in S.items(mem)] == [
            ("item[0]", '"local"', "9"), ("item[1]", '"inherited"', "42"),
            ("item[2]", '"smp_scripted_combat"', "1")]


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

    index = StockIndex(root)
    return S.StockText(index), S.read(index)


def _value(node):
    return unquote(node.value) if node is not None and not node.is_block else None


def _own(d: S.StockDemon, st: S.StockText, number=None) -> C.Demon:
    """A stock demon described as its own stand-in, from its own row."""
    row = st.merged(f"snapeditorentitydef/{d.row}").get("edit")
    size = row.find("renderInfo", "size")
    return C.Demon(entitydef=d.entitydef, placeable=d.placeable, encounter=d.encounter,
                   name_tag=unquote(row.scalar("displayNameTag")), desc_tag=unquote(row.scalar("displayDescriptionTag")),
                   editor_model=unquote(row.scalar("renderInfo", "renderModelName")),
                   editor_web=unquote(row.scalar("eventInfo", "animWebDecl")), fx=unquote(row.scalar("fxInfo", "fxDecl")),
                   size=tuple(int(size.scalar(k)) for k in "xyz"), nav=_value(d.toybox["navMeshType"]),
                   defend=d.ranged, standin=d, number=number)


def test_the_eighteen_are_read_with_every_row(game):
    st, demons = game
    assert len(demons) == 18
    for d in demons.values():
        assert d.entitydef and d.placeable and d.encounter and d.health, d.flag
        assert st.has(f"snapaiencounter/{d.encounter}"), d.flag
    # every demon has a score decl but one (the game ships no snapAIScore for it: its kill scores nothing there)
    assert sum(d.score is None for d in demons.values()) == 1
    # the encounters SnapMap chooses: the director tables' and the group recipes'
    assert len(S.chosen_encounters(st)) > 100
    # the Summoner's row is the one an author cannot place, and no wave reaches it
    hidden = [d for d in demons.values() if not d.placeable_row]
    assert len(hidden) == 1 and not hidden[0].in_waves and not hidden[0].pickers


def test_a_stock_demons_own_facts_choose_a_demon_of_its_class(game):
    _st, demons = game
    for d in demons.values():
        chosen = C.choose_standin(C.stock_facts(d), demons)
        assert C.stock_facts(chosen) == C.stock_facts(d), (d.flag, chosen.flag)


def test_pack_numbers_stay_distinct_and_fit_the_registry():
    numbers = [C.number_for(i) for i in range(4096)]
    assert numbers[:11] == [1 << i for i in range(19, 30)]
    assert all(n & ((1 << 19) - 1) == 0 for n in numbers[:1034])
    assert len(set(numbers)) == len(numbers)
    assert all(0 < n < (1 << 31) and n not in S.SPAWN_FLAGS.values() for n in numbers)


def test_the_conductor_rows_encounter_and_placeable_are_the_stock_ones(game):
    st, demons = game
    conductor = st.merged(S.CONDUCTOR)
    rows = {unquote(it.scalar("entityDef")).lower(): it for it in S.items(conductor.find("edit", "aiTypeList"))}
    mods = {unquote(it.scalar("aiType")): it for it in S.items(conductor.find("edit", "globalAIMods"))}
    for d in demons.values():
        me = _own(d, st)
        stock_row = rows[d.entitydef.lower()]
        mine = C.conductor_row(me)
        assert _value(mine.get("aiType")) == unquote(stock_row.scalar("aiType")), d.flag
        assert _value(mine.get("entityDef")).lower() == unquote(stock_row.scalar("entityDef")).lower(), d.flag
        m = C.mods_row(me)
        if d.mods is None:
            assert m is None
        else:
            stock_mod = mods[d.flag]
            assert {c.key: c.value for c in m.children} == {c.key: c.value for c in stock_mod.children
                                                                if c.key != "aiType"} | {"aiType": m.get("aiType").value}
        if d.score is not None:
            # a port's kill takes its stand-in's snapAIScore through Snapmap+'s lookup (kill_score.h): the decl the
            # stand-in's type meets is the one the game ships
            assert st.tree(f"snapaiscore/{d.score['name']}").get("edit").scalar("baseScore") == d.score["baseScore"]
        single = st.tree(f"snapaiencounter/{d.encounter}")
        enc = C.encounter(C.Demon(**{**me.__dict__, "name_tag": unquote(single.scalar("edit", "displayStringId")),
                                     "desc_tag": unquote(single.scalar("edit", "descriptionStringId"))}), single)
        assert write(enc) == write(single), d.flag
        pl = C.placeable(me)
        stock_pl = st.tree(f"entitydef/{d.placeable}")
        assert unquote(pl.scalar("class")) == unquote(stock_pl.scalar("class")) == "idPlaceableSnapAIEncounter"
        assert pl.scalar("edit", "encounterToSpawn").lower() == stock_pl.scalar("edit", "encounterToSpawn").lower()


def test_the_toybox_rows_own_fields_are_the_stock_ones(game):
    st, demons = game
    for d in demons.values():
        mine = C.toybox_row(_own(d, st), demons).get("edit")
        stock_row = st.merged(f"snapeditorentitydef/{d.row}").get("edit")
        for path in (("navMeshType",), ("displayNameTag",), ("displayDescriptionTag",), ("sortPriority",),
                     ("entityDef",), ("renderInfo", "renderModelName"), ("renderInfo", "size", "x"),
                     ("renderInfo", "size", "z"), ("eventInfo", "animWebDecl"), ("fxInfo", "fxDecl"),
                     ("buildGameRefEntityDefs", "item[0]"),
                     ("propertySheets", "item[0]", "properties", "item[4]", "inspector"),
                     ("propertySheets", "item[0]", "properties", "item[4]", "descriptionTag")):
            assert mine.scalar(*path) == stock_row.scalar(*path), (d.flag, path)


def test_imported_arrows_match_all_stock_donors_at_any_hover_size(game):
    st, demons = game
    for donor in demons.values():
        stock = st.merged("snapeditorentitydef/" + donor.row).find("edit", "renderInfo")
        expected = max(1., max(float(stock.scalar("size", axis)) for axis in "xy") / 25)
        imported = replace(_own(donor, st), number=C.number_for(0), size=(328, 563, 447))
        render = C.toybox_row(imported, demons).find("edit", "renderInfo")
        assert [int(render.scalar("size", axis)) for axis in "xyz"] == list(imported.size)
        assert [float(render.scalar("arrowSize", axis)) for axis in "xyz"] == [expected, expected, 1]
        assert C.toybox_row(_own(donor, st), demons).find("edit", "renderInfo", "arrowSize") is None


def test_arrow_preserves_explicit_components_and_only_defaults_a_zero_vector():
    render = parse("{ size = { x = 5; y = 15; z = 400; } arrowSize = { x = 0; y = 7; z = 1; } }")
    assert write(C.placement_arrow(render.get("size"), render.get("arrowSize"))) == write(render.get("arrowSize"))
    zero = parse("{ arrowSize = { x = 0; y = 0; z = 0; } }").get("arrowSize")
    arrow = C.placement_arrow(render.get("size"), zero)
    assert [arrow.scalar(axis) for axis in "xyz"] == ["1", "1", "1"]


def test_a_row_walks_the_nav_class_of_its_entity(game):
    """16 of the 18 rows name the class their entity walks; the other two name a smaller class (2016's own choice
    for those rows), never a larger one."""
    st, demons = game
    order = list(C.AAS_NAV.values())
    smaller = []
    for d in demons.values():
        aas = st.merged(f"entitydef/{d.entitydef}").scalar("edit", "aiConstants", "movement", "aasName")
        rule, row = C.nav_of(aas, C.stock_facts(d).flying), _value(d.toybox["navMeshType"])
        if rule != row:
            assert rule and row and order.index(row) < order.index(rule), (d.flag, aas, row)
            smaller.append(d.flag)
    assert len(smaller) == 2, smaller


def test_the_kill_stat_and_the_coop_deltas(game):
    st, demons = game
    deltas = C.coop_deltas(st, demons)
    paths = {p for p, _n in deltas}
    assert ("outlineModel", "declOutline") in paths or ("outlineModel",) in paths
    for d in demons.values():
        own = st.tree(f"entitydef/{d.entitydef}").get("edit")
        for path, node in deltas:
            assert write(Node("", children=[own.find(*path)])) == write(Node("", children=[node])), (d.flag, path)
        written = dict(C.entity_deltas(_own(d, st), st, demons))
        assert unquote(written[("aiConstants", "aiDeathStat")].value) == d.death_stat
        # the faction graph relates actors by faction name: a stock demon fed as its own stand-in keeps its own
        merged = st.merged(f"entitydef/{d.entitydef}").get("edit")
        assert d.faction_name and unquote(written[("factionName",)].value) == unquote(merged.scalar("factionName"))
        assert write(Node("", children=[written[("faction",)]])) == write(Node("", children=[merged.find("faction")]))


def test_every_stand_in_names_a_node_of_the_coop_faction_graph(game):
    """A port carries its stand-in's faction name (R-TG1), so each must be a node of the faction graph co-op runs
    (aiglobalsettings/coop: factionGraph ai/coop), or the port would relate to no one by faction."""
    st, demons = game
    graph = write(st.tree("factiongraph/ai/coop"))
    for d in demons.values():
        assert f'name = "{d.faction_name}";' in graph, (d.flag, d.faction_name)


def _entries(tree, key):
    lst = tree.find("edit", key)
    return [write(Node("", children=[it])) for it in S.items(lst)], lst


