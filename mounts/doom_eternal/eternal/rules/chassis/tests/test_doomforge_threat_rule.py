"""mounts.doom_eternal.eternal.rules.chassis.threat: the 2016 threat table from Eternal's damage-state graph (R-GAPS-B gap 1).

The synthetic-graph tests need nothing outside the repository. The demon tests read the demons' extracted closures
under $DOOMFORGE_HOME and skip without them; the stimulus-scale tests also read the installed DOOM Eternal archives and
the installed DOOM 2016 resources and skip without them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mounts.sdk.core import paths as P
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_eternal.eternal.rules.chassis import threat as TH

REPO = Path(__file__).resolve().parents[6]


# ---------------------------------------------------------------- a graph of Eternal's shape, no install needed
GRAPH = """{ edit = {
  subGraphs = { num = 1; item[0] = { className = "idDeclAIDamageStateSubGraph"; object = { name = "default"; nodes = {
    num = 6;
    item[0] = { className = "idDeclAIDamageStateNode"; object = { name = "rest"; flags = "DSF_HALT_EVALUATION_HERE"; } }
    item[1] = { className = "idDeclAIDamageStateNode"; object = { name = "falter";
      actions = { num = 2;
        item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_FALTER"; } }
        item[1] = { className = "idAIDamageState_StateAction_Buckets"; object = { painType = "PAIN_FALTER"; clearThisBucket = true; } } }
      minReEnterSeconds = { value = 7; } } }
    item[2] = { className = "idDeclAIDamageStateNode"; object = { name = "twitch";
      actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_TWITCH_HEAVY"; } } } } }
    item[3] = { className = "idDeclAIDamageStateNode"; object = { name = "pass"; } }
    item[4] = { className = "idDeclAIDamageStateNode"; object = { name = "special";
      actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_PUSHBACK"; } } } } }
    item[5] = { className = "idDeclAIDamageStateNode"; object = { name = "off"; enabled = false;
      actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_FALTER_LIGHT"; } } } } }
  } } } }
  links = { num = 5;
    item[0] = { className = "idDeclAIDamageStateLink"; object = { name = "rest_To_twitch"; startNode = "rest"; endNode = "twitch";
      conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1;
        item[0] = { excludeDamageCollections = { num = 1; item[0] = "missiles"; } bucketType = "PAIN_TWITCH_HEAVY"; totalDamageNeeded = 300; } } } } } } }
    item[1] = { className = "idDeclAIDamageStateLink"; object = { name = "rest_To_falter"; startNode = "rest"; endNode = "falter";
      conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 2;
        item[0] = { damageCollections = { num = 1; item[0] = "gun"; } bucketType = "PAIN_FALTER"; totalDamageNeeded = 1500;
                    overrideMinReEnterSeconds = { value = 5.25; } }
        item[1] = { damageCollections = { num = 1; item[0] = "parent"; } bucketType = "PAIN_FALTER"; totalDamageNeeded = 2000; } } } } } } }
    item[2] = { className = "idDeclAIDamageStateLink"; object = { name = "rest_To_pass"; startNode = "rest"; endNode = "pass"; } }
    item[3] = { className = "idDeclAIDamageStateLink"; object = { name = "pass_To_special"; startNode = "pass"; endNode = "special";
      conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1;
        item[0] = { damageDecls = { num = 1; item[0] = "damage/x/barrel"; } bucketType = "PAIN_PUSHBACK"; } } } } } } }
    item[4] = { className = "idDeclAIDamageStateLink"; object = { name = "rest_To_off"; startNode = "rest"; endNode = "off";
      conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1;
        item[0] = { bucketType = "PAIN_FALTER_LIGHT"; totalDamageNeeded = 10; } } } } } } }
  }
} }"""

COLLECTIONS = {
    "gun": "{ edit = { damageDecls = { num = 1; item[0] = \"damage/x/gun\"; } } }",
    "parent": "{ edit = { childCollections = { num = 1; item[0] = \"child\"; } } }",
    "child": "{ edit = { damageDecls = { num = 1; item[0] = \"damage/x/child\"; } } }",
    "missiles": "{ edit = { damageDecls = { num = 1; item[0] = \"damage/x/missile\"; } } }",
}


def _C(texts=COLLECTIONS) -> TH.Collections:
    return TH.Collections(lambda n: parse(texts[n]) if n in texts else None)


def test_entries_follow_eternals_search_from_the_rest_node():
    es = TH.entries(parse(GRAPH))
    got = [(e.link, e.reaction, e.need, e.reenter_s, e.clear) for e in es]
    assert got == [("rest_To_twitch", "PAIN_TWITCH_HEAVY", 300, None, False),
                   ("rest_To_falter", "PAIN_FALTER", 1500, 5.25, True),     # the entry's re-entry override
                   ("rest_To_falter", "PAIN_FALTER", 2000, 7, True),        # else the node's
                   ("pass_To_special", "PAIN_PUSHBACK", None, None, False)]  # through the pass node; the disabled node skipped


def test_intermediate_damage_threshold_binds_only_descendant_reactions():
    gate = '''conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS";
      object = { entries = { num = 1; item[0] = { totalDamageNeeded = 400; } } } } }'''
    graph = GRAPH.replace('endNode = "pass";', 'endNode = "pass"; ' + gate)
    assert [e.need for e in TH.entries(parse(graph))] == [300, 1500, 2000, 400]
    stronger = graph.replace('bucketType = "PAIN_PUSHBACK";', 'bucketType = "PAIN_PUSHBACK"; totalDamageNeeded = 500;')
    assert TH.entries(parse(stronger))[-1].need == 500
    with pytest.raises(NotImplementedError, match="rest_To_pass"):
        TH.entries(parse(graph.replace("totalDamageNeeded = 400;", "prerequisiteHealthFraction = 0.3;")))


def test_membership_by_collection_child_collection_decl_and_exclusion():
    es = {(e.reaction, e.need): e for e in TH.entries(parse(GRAPH))}
    C = _C()
    twitch, gun, parent = es[("PAIN_TWITCH_HEAVY", 300)], es[("PAIN_FALTER", 1500)], es[("PAIN_FALTER", 2000)]
    assert TH.applies(twitch, None, C) and TH.applies(twitch, {"collection": "gun"}, C)
    assert not TH.applies(twitch, {"collection": "missiles"}, C)
    assert not TH.applies(twitch, {"decl": "damage/x/missile"}, C)            # a decl of an excluded collection
    assert TH.applies(gun, {"collection": "gun"}, C) and not TH.applies(gun, None, C)
    assert TH.applies(parent, {"collection": "child"}, C)                     # a child collection of a listed one
    assert TH.applies(parent, {"decl": "damage/x/child"}, C)
    assert not TH.applies(parent, {"decl": "damage/x/other"}, C)              # a decl no list names


def test_table_default_holds_only_what_lists_nothing_and_unlisted_decls_get_no_mapping():
    cps = {"rows": [{"decl": "d16/gun", "counterpart": {"collection": "gun"}},
                    {"decl": "d16/missile", "counterpart": {"collection": "missiles"}},
                    {"decl": "d16/other", "counterpart": {"decl": "damage/x/other"}}]}
    t = TH.table(parse(GRAPH), _C(), cps, lambda r: None)
    assert [(e.reaction, e.need) for e in t.default] == [("PAIN_TWITCH_HEAVY", 300)]
    m = {x["decl"]: x for x in t.mappings}
    assert [(e.reaction, e.need) for e in m["d16/gun"]["entries"]] == [("PAIN_TWITCH_HEAVY", 300), ("PAIN_FALTER", 1500)]
    assert m["d16/missile"]["entries"] == []                                  # excluded from the twitch heavy, in no list
    assert "d16/other" not in m                                               # same as the default: no mapping


def test_rows_put_the_scale_row_first_then_needs_highest_first_and_the_stagger_row_last_in_a_mapping():
    es = [e for e in TH.entries(parse(GRAPH)) if e.need is not None]
    stagger = parse("{ item[0] = { prerequisiteHealthFraction = 0.05; reaction = \"PAIN_STAGGER_VULNERABLE\"; } }").get("item[0]")
    rows = TH.rows(es, stagger, 1.25)
    assert [r.key for r in rows] == [f"item[{i}]" for i in range(len(rows))]
    assert (rows[0].scalar("totalDamageNeeded"), rows[0].scalar("stimulusScale"), unquote(rows[0].scalar("reaction"))) == \
        (str(TH.SCALE_ROW_NEED), "1.25", "PAIN_NONE")
    assert rows[0].get("clearThisBucket") is None
    # a mapping: 2016 returns the last row that passes, and only a stagger row passes over a higher need before it
    assert unquote(rows[-1].scalar("reaction")) == "PAIN_STAGGER_VULNERABLE"
    assert [rows[i].scalar("totalDamageNeeded") for i in range(1, len(rows) - 1)] == ["2000", "1500", "300"]
    assert rows[2].scalar("minRetriggerTime", "value") == "5250"
    # the default mapping: the stagger row first, the stock order (a row is only checked above the choice so far)
    d = TH.rows(es, stagger, None, mapped=False)
    assert unquote(d[0].scalar("reaction")) == "PAIN_STAGGER_VULNERABLE"
    assert [r.scalar("totalDamageNeeded") for r in d[1:]] == ["2000", "1500", "300"]
    assert TH.rows(es, None, None)[0].scalar("totalDamageNeeded") == "2000"   # no scale: no scale row


def test_the_key_gate_accepts_stimulus_scale_because_2016s_reaction_struct_has_it():
    from mounts.sdk.doom2016.decls.build import EXE_KEYS

    schema = json.loads((REPO / "reference" / "idlib_schema.json").read_text(encoding="utf-8"))["structs"]
    fields = {f["name"]: f for f in schema["SDPSReaction_t"]["fields"]}
    assert fields["stimulusScale"]["type"] == "float" and fields["stimulusScale"]["offset"] == 8
    for m in ("defaultMapping", "mappings.item[]"):
        assert ("aiThreatManagement", f"edit.{m}.table.reactions.item[].stimulusScale") in EXE_KEYS
    mgmt = {f["name"] for f in schema["idDeclAIThreatManagement"]["fields"]}
    assert "useFullSearch" in mgmt


def test_the_counterpart_table_is_data_with_a_basis_per_row():
    doc = TH.load_counterparts()
    decls = [r["decl"] for r in doc["rows"]]
    assert len(decls) == len(set(decls))
    for r in doc["rows"]:
        assert r["basis"] in ("name", "function")
        assert len(r["counterpart"]) == 1 and set(r["counterpart"]) <= {"collection", "decl"}
        for side in (r.get("scale") or {}).values():
            assert side["damage"] and isinstance(side["interval_ms"], (int, float))
    expected = list(decls)
    for r in doc.get("native_2016") or ():
        if r["decl"] not in expected:
            expected.append(r["decl"])
    assert TH.counterpart_decls() == expected


# ---------------------------------------------------------------- the demons' own graphs
def _closure(demon: str):
    inv = P.sources(demon) / "inventory.json"
    if not inv.is_file():
        pytest.skip(f"needs the {demon} extracted closure ({inv})")
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    src = EternalDecls(inv)
    C = TH.Collections(lambda n: src.tree("aidamagedeclcollection", n) if src.has("aidamagedeclcollection", n) else None)
    return src, C


def _table(demon: str, scale_of=lambda r: None):
    src, C = _closure(demon)
    graph = src.tree("aidamagestategraph", "monsters/" + demon)
    return TH.table(graph, C, TH.load_counterparts(), scale_of)


def _rows(t, decl):
    m = {x["decl"]: x for x in t.mappings}
    return None if decl not in m else [(e.reaction, e.need, e.reenter_s) for e in m[decl]["entries"]]


SP = "damage/zion/firearm/sp/"


def test_the_tyrants_graph_gives_gaps_b_rows():
    t = _table("tyrant")
    assert [(e.reaction, e.need) for e in t.default] == [("PAIN_TWITCH_HEAVY", 300)]      # no default falter
    assert _rows(t, SP + "12_gauge_double") == [("PAIN_TWITCH_HEAVY", 300, None), ("PAIN_PUSHBACK", 1550, 8)]
    assert _rows(t, SP + "gauss_rifle_cylindrical") == [("PAIN_TWITCH_HEAVY", 300, None), ("PAIN_PUSHBACK", 1550, 8)]
    assert _rows(t, "damage/zion/player/sp/weapons/gauss_concuss")[-1] == ("PAIN_PUSHBACK", 1550, 8)
    assert _rows(t, SP + "chaingun") == [("PAIN_TWITCH_HEAVY", 300, None), ("PAIN_FALTER", 1500, 5.25)]
    assert _rows(t, SP + "chaingun_turret")[-1] == ("PAIN_FALTER", 1000, 3.5)
    assert _rows(t, SP + "heavy_rifle")[-1] == ("PAIN_FALTER", 2000, 7)
    assert _rows(t, SP + "12_gauge")[-1] == ("PAIN_FALTER", 2000, 7)
    # the micromissiles' counterpart: excluded from the twitch heavy and in no list
    assert _rows(t, SP + "heavy_rifle_burst") == [] and _rows(t, SP + "heavy_rifle_burst_splash") == []
    # Eternal decls in no list (owner calls) and an unlisted burst: the default mapping, no falter, no pushback
    for d in ("chaingun_gatling", "gauss_cannon_siege_mode_cylindrical", "12_gauge_burst"):
        assert _rows(t, SP + d) is None, d
    # Native DOOM 2016 Plasma Stun Bomb and Chainsaw slash rows
    for d in ("plasma_rifle_secondary_stun", "plasma_rifle_secondary_stun_splash",
              "plasma_rifle_secondary_stun_mastery", "plasma_rifle_secondary_stun_splash_mastery"):
        assert _rows(t, SP + d) == [("PAIN_STUN", 0.0, None)], d
    assert _rows(t, "damage/chainsaw/slash") == [("PAIN_STUN_LOOP", 0.0, None)]


def test_the_arachnotrons_graph_gives_its_own_needs():
    t = _table("arachnotron")
    assert [(e.reaction, e.need) for e in t.default] == [("PAIN_TWITCH_HEAVY", 150)]
    assert _rows(t, SP + "12_gauge_double") == [("PAIN_TWITCH_HEAVY", 150, None), ("PAIN_PUSHBACK", 775, 6)]
    assert _rows(t, SP + "chaingun")[-1] == ("PAIN_FALTER", 750, 3.75)
    assert _rows(t, SP + "chaingun_turret")[-1] == ("PAIN_FALTER", 500, 2.5)
    assert _rows(t, SP + "heavy_rifle_burst") == []


# ---------------------------------------------------------------- the stimulus scale from both games' decls
@pytest.fixture(scope="module")
def readers():
    try:
        from mounts.sdk.local_paths import resolve_local_path
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.doom_eternal.eternal.read.assets import EternalAssets

        doom = Path(resolve_local_path("DOOM_INSTALL"))
        stock = StockIndex(doom)
        src, _ = _closure("tyrant")
        assets = EternalAssets(src, log=lambda *a: None)
        assert assets.decl_text("damage", "damage/firearm/12_gauge_double") is not None
    except pytest.skip.Exception:
        raise
    except Exception as ex:   # noqa: BLE001 -- any missing install skips plainly
        pytest.skip(f"needs the installed DOOM 2016 and DOOM Eternal ({ex})")

    def doom_text(t, n):
        p = f"generated/decls/{t.lower()}/{n}.decl"
        return stock.read(p).decode("utf-8", "replace") if stock.has_path(p) else None

    return assets.decl_text, doom_text


def _scale(readers, decl, monster="AI_MONSTER_TYRANT"):
    row = next(r for r in TH.load_counterparts()["rows"] if r["decl"] == decl)
    return TH.stimulus_scale(row["scale"], readers[0], readers[1], monster, (1000, 1000))


def test_super_shotgun_scale_is_eternals_capped_blast_over_2016s_point_blank_blast(readers):
    s = _scale(readers, SP + "12_gauge_double")
    assert s["S"] == pytest.approx(1600 / 1200, abs=1e-4) and s["form"].startswith("per shot")
    e = s["eternal"]["parts"][0]
    assert e["pellets"] == 16 and e["figure"] == 100
    assert e["mitigation"]["monsterType"] == "AI_MONSTER_TYRANT" and e["mitigation"]["maxDamage"] == 1600
    d = s["doom2016"]["parts"][0]
    assert d["pellets"] == 16 and d["figure"] == 75 and d["fill"] == 1200


def test_scales_follow_gaps_b_rule_4(readers):
    want = {SP + "12_gauge": 4 / 3, SP + "plasma_rifle": 1.4, SP + "plasma_splash": 1.0,
            SP + "chaingun": 1000 / 380, SP + "rocket_launcher": 0.625, SP + "rocket_launcher_splash": 300 / 175,
            SP + "gauss_rifle_cylindrical": 800 / 650, "damage/zion/player/sp/weapons/gauss_concuss": 0.75,
            SP + "heavy_rifle": (35 / 140) / (40 / 130)}
    for decl, s in want.items():
        assert _scale(readers, decl)["S"] == pytest.approx(s, abs=1e-4), decl


def test_the_mitigation_row_is_read_per_receiving_monster_type(readers):
    # the same weapon against a type the super shotgun's Eternal rows do not name: no Tyrant x1.4 row applies
    other = _scale(readers, SP + "12_gauge_double", monster="AI_MONSTER_ARACHNOTRON")["eternal"]["parts"][0]
    assert other["mitigation"] is None or other["mitigation"]["monsterType"] != "AI_MONSTER_TYRANT"
