"""The Eternal coverage ledger (doomforge.eternal.ledger): each case seeds a closure item a rule leaves unhandled and
requires the ledger to report it, and one that a rule handles and requires it not to. The last case reads the two
ported demons' ledgers when an emit wrote them (skips plainly otherwise)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from mounts.sdk.core.ledger import BORROW, DEVIATION, DROPPED, GATE, READ, TRANSFORMED, UNHANDLED, Ledger
from mounts.doom_eternal.eternal.ledger import policy
from mounts.doom_eternal.eternal.ledger.collect import EternalLedger
from mounts.doom_eternal.eternal.ledger.luakeys import LuaKeys, leaf, library


def test_dump_preserves_nested_condition_and_snippet(tmp_path):
    from mounts.doom_eternal.eternal.audit.brain import lua_exe

    if not lua_exe():
        pytest.skip("no Lua host")
    (tmp_path / "example.lua").write_text("""
local condition = {class="Check", params={expected=true}}
local action = {class="Toggle", params={value=1}}
local wrapper = {class="If", params={conditions={condition}, snippets={action}}}
local state = {class="Idle", params={onEnterSnippets={wrapper}}}
return {root="f", fsm_order={"f"}, links={},
        fsms={f={state_order={"idle"}, states={idle=state}}}}
""")
    e = ledger_for({}, LUA, tmp_path)
    e._graph("aifsmmanager/test", tmp_path, "example")
    assert {item.value for item in e.ledger.items("graph.object")} == {"If", "Check", "Toggle"}
    assert {item.key.split(" :: ")[-1] for item in e.ledger.items("graph.param")} == {
        "Check.expected", "Toggle.value"}


def test_repeated_graph_parameters_keep_their_object_paths(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.audit import brain
    from mounts.doom_eternal.eternal.ledger import collect

    first = {"owner": "state f/idle", "class": "Shared_ShouldAttack", "path": "onEnter.1",
             "params": {"categoryName": "open", "onlyHere": "once"}}
    second = {"owner": "state f/idle", "class": "Shared_ShouldAttack", "path": "onExit.1",
              "params": {"categoryName": "close"}}
    graph = {"states": [], "links": [], "objects": [first, second]}
    (tmp_path / "graph.lua").write_text("return {}")
    monkeypatch.setattr(brain, "lua_exe", lambda: "lua")
    monkeypatch.setattr(collect.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(graph)))
    for order in ([first, second], [second, first]):
        graph["objects"] = order
        e = ledger_for({}, LUA, tmp_path)
        e._graph("aifsmmanager/test", tmp_path, "graph")
        params = {r.key: r.value for r in e.ledger.items("graph.param")}
        assert params == {"state f/idle :: onEnter.1 :: Shared_ShouldAttack.categoryName": "open",
                          "state f/idle :: onExit.1 :: Shared_ShouldAttack.categoryName": "close",
                          "state f/idle :: Shared_ShouldAttack.onlyHere": "once"}


def test_rig_renaming_only_counts_when_the_written_figure_has_the_joint(tmp_path):
    e = ledger_for({}, LUA, tmp_path)
    src = "articulatedfigure/test"
    e.sources[src] = ("articulatedfigure", "test")
    for name in ("Foot_A", "Foot_B"):
        e.ledger.item("figure.body", src, name, "body_" + name)
        e.ledger.item("figure.constraint", src, "link_" + name, name)
    text = '{\nsettings {\n}\nbody "a" {\n joint "leftfoot"\n}\nhinge "leftfoot" {\n}\n}\n'
    e.resolve({("articulatedfigure", "test"): text}, joint_renames={"foot_a":"leftfoot", "foot_b":"rightfoot"})
    assert {r["key"] for r in e.ledger.unhandled()} == {"Foot_B", "link_Foot_B"}


def test_only_equipped_inherited_figure_maps_to_variant(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.read import gore

    (tmp_path / "package.json").write_text('{"source":{"entity":"child"}}')
    e = ledger_for({"entitydef/child": '{ edit = { afProperties = { articulatedFigure = "parent"; } } }'},
                   LUA, tmp_path)
    e.decls.tree = lambda k, n: parse(e.decls.text(k, n))
    e.decls.inventory_path = tmp_path
    g = SimpleNamespace(main_md6def="md6def/child.md6", md6def_skeleton=lambda n: "common",
                        figures={n: {"model": "parent.md6", "inherited": True, "ragdoll": "parent"}
                                 for n in ("parent", "neighbor")})
    monkeypatch.setattr(gore, "EternalGore", lambda inv: g)
    for n in g.figures:
        src = "articulatedfigure/" + n
        e.sources[src] = ("articulatedfigure", n)
        for body in ("leftfoot", "rightfoot"):
            e.ledger.item("figure.body", src, body, body)
    text = '{\nsettings {\n}\nbody "a" {\n joint "leftfoot"\n}\n}\n'
    e.resolve({("articulatedfigure", "child_auto"): text})
    assert {(r["source"], r["key"]) for r in e.ledger.unhandled()} == {
        ("articulatedfigure/parent", "rightfoot"),
        ("articulatedfigure/neighbor", "leftfoot"),
        ("articulatedfigure/neighbor", "rightfoot")}


def test_old_reference_scan_cannot_cover_an_unused_field(tmp_path):
    e = ledger_for({"weapon/w": '{ edit = { unused = "ref"; used = "ref"; } }'}, "", tmp_path)
    e.enumerate()
    e.resolve({}, observed=[["decl.field", "weapon/w", "edit.unused", "mounts.doom_eternal.eternal.rules.chassis.plan._scalars", 1],
                            ["decl.field", "weapon/w", "edit.used", "weapon rule", 1]])
    assert [r["key"] for r in e.ledger.unhandled()] == ["edit.unused"]


class FakeDecls:
    def __init__(self, texts: dict, assets=()):
        self.texts = texts
        self.rows = {tuple(k.split("/", 1)): {} for k in texts}
        self.assets = list(assets)

    def _read(self, t, n):
        return self.texts[f"{t}/{n}"]

    text = _read

    def has(self, t, n):
        return f"{t}/{n}" in self.texts

    def names(self, t):
        return sorted(n for (tt, n) in self.rows if tt == t)

    def asset(self, name):
        return None


def ledger_for(texts: dict, lua: str, tmp_path: Path, assets=()) -> EternalLedger:
    lib = tmp_path / "lua"
    lib.mkdir(exist_ok=True)
    (lib / "eternal_classes.lua").write_text(lua, encoding="utf-8")
    e = EternalLedger.__new__(EternalLedger)
    e.demon, e.ledger, e.decls, e.package_dir, e.sources = "x", Ledger("x"), FakeDecls(texts, assets), tmp_path, {}
    e.ledger.infrastructure, e.ledger.recorded = ("mounts.doom_eternal.eternal.read.decls",), ()
    e.keys = LuaKeys(lib / "eternal_classes.lua", [])
    return e


LUA = """
local M = {}
function M.build(cfg)
  local C, S, N = {}, {}, {}
  C.Shared_ShouldAttack = function(ctx, p)
    return p.categoryName
  end
  local function helper(p) return p.minSecondsInState end
  return C
end
return M
"""


def test_a_value_carried_into_the_brain_that_no_library_code_names_is_unhandled(tmp_path):
    e = ledger_for({"aibehavior/b/default": "{ edit = { minThrowDot = 0.5; recoilAnimAlias = \"r\"; } }"},
                   LUA + "\n-- recoilAnimAlias\nlocal x = t.recoilAnimAlias\n", tmp_path)
    e.enumerate()
    brain = {"sources": [{"output": "b.lua", "candidates": ["aibehavior/b/default.decl"], "mode": "raw"}]}
    e.resolve({}, {}, [], brain)
    rows = {r["key"]: r for r in e.ledger.rows()}
    assert rows["edit.recoilAnimAlias"]["fate"] == READ
    assert rows["edit.minThrowDot"]["fate"] == UNHANDLED                     # the seeded fault (R-AR5 F5)
    assert "no library code names 'minThrowDot'" in rows["edit.minThrowDot"]["why"]


def test_a_generator_key_gate_drop_alone_is_unhandled_and_a_borrow_is_a_drop(tmp_path):
    e = ledger_for({"fx/a": '{ edit = { editEvents = { num = 2; item[0] = { name = "blur"; type = "FX_BLUR_RADIAL"; } '
                            'item[1] = { name = "glow"; type = "FX_LIGHT"; radius = 2; } } } }',
                    "aibehavior/b": "{ edit = { minThrowDot = 0.5; } }"}, LUA, tmp_path)
    e.enumerate()
    gen = {"table": [{"eternal_decl": "fx/a", "eternal_key": "edit.editEvents.item[1].radius", "rule": "metres -> units"}],
           "drops": [{"eternal_decl": "aibehavior/b", "key": "edit.minThrowDot", "reason": "no 2016 aiBehavior decl writes this key"},
                     {"eternal_decl": "fx/a", "key": "edit.editEvents.item[0] (blur)",
                      "reason": "not carried: borrowed from DOOM 2016, which has no radial blur"}]}
    e.resolve({}, {}, [gen], None)
    rows = {(r["kind"], r["key"]): r for r in e.ledger.rows()}
    assert rows[("decl.field", "edit.minThrowDot")]["fate"] == UNHANDLED
    assert rows[("decl.field", "edit.editEvents.item[0].name")]["category"] == BORROW
    assert rows[("decl.field", "edit.editEvents.item[1].radius")]["fate"] == TRANSFORMED
    fx = {k: r for (kind, k), r in rows.items() if kind == "fx.item"}
    assert fx['item[0] "blur" "FX_BLUR_RADIAL"']["fate"] == DROPPED
    assert fx['item[1] "glow" "FX_LIGHT"']["fate"] == TRANSFORMED


MD6 = """{
events {
\tanim "md6/k/kill.md6anim" {
\t\tevent "ae_sound" {
\t\t\tframe 3
\t\t\trow 0
\t\t\tsound "play_x"
\t\t}
\t\tevent "ae_newThing" {
\t\t\tframe 5
\t\t\trow 0
\t\t\tstring "a"
\t\t}
\t\tevent "ae_forceStartBurnFade" {
\t\t\tframe 9
\t\t\trow 0
\t\t}
\t}
}
}"""
EMITTED_MD6 = """{
events {
\tanim "md6/mods/abcdefgh/k/kill.md6anim" {
\t\tevent "ae_sound" {
\t\t\tframe 3
\t\t\trow 0
\t\t\tsound "mods/abcdefgh/abcdefgh_play_x"
\t\t}
\t\tevent "ae_notify" {
\t\t\tframe 5
\t\t\trow 0
\t\t\tstring "eternal:newThing:a"
\t\t}
\t}
}
}"""


def test_clip_lookup_preserves_eight_character_words(tmp_path):
    source = MD6.replace("kill.", "sentinel_kill_sentinel.")
    written = EMITTED_MD6.replace("kill.", "sentinel_kill_sentinel.")
    e = ledger_for({"md6def/m.md6": source}, LUA, tmp_path,
                   assets=[{"name": "md6/k/sentinel_kill_sentinel.md6anim", "family": "anim"}])
    e.enumerate()
    e.resolve({("md6def", "m.md6"): written})
    assert [r["key"].split(" ")[-1] for r in e.ledger.unhandled()] == ["ae_newThing@5"]


@pytest.mark.parametrize("mod", ["both", "orientation", None])
def test_global_figure_override_requires_every_body(tmp_path, mod):
    e = ledger_for({}, LUA, tmp_path)
    src = "articulatedfigure/example"
    e.sources[src] = ("articulatedfigure", "example")
    for name in ("hip", "toe"):
        e.ledger.item("figure.body", src, name, "body_" + name)
    e.ledger.item("figure.setting", src, "doOverrideJointMods", "1")
    e.ledger.item("figure.setting", src, "overrideJointMod", "both")
    text = '{\nsettings {\n}\nbody "one" {\n joint "hip"\n mod both\n}\n'
    if mod:
        text += 'body "two" {\n joint "toe"\n mod ' + mod + '\n}\n'
    e.resolve({("articulatedfigure", "example"): text + "}\n"})
    fates = {r["fate"] for r in e.ledger.rows() if r["kind"] == "figure.setting"}
    assert fates == {TRANSFORMED if mod == "both" else UNHANDLED}


def test_alias_shares_handler_fields_but_not_other_class_fields(tmp_path):
    path = tmp_path / "classes.lua"
    path.write_text("S.Pursue = { enter = function(ctx,p) return p.radius end }\n"
                    "S.Chase = S.Pursue\nS.Idle = {}\n", encoding="utf-8")
    keys = LuaKeys(path, [])
    assert keys.reads("Chase", "radius")
    assert not keys.reads("Idle", "radius")


def test_literal_acceptance_only_matches_its_item(tmp_path):
    from mounts.doom_eternal.eternal.ledger.collect import acceptances

    row = dict(kind="decl.field", source="config/test", key="items[0].detail", items=1, why="Reviewed field")
    (tmp_path / "ledger.json").write_text(json.dumps({"reason": "File", "accept": [row]}))
    ledger = Ledger()
    for index in (0, 1):
        ledger.item("decl.field", "config/test", f"items[{index}].detail")
    ledger.accept(acceptances(tmp_path))
    assert ledger.rows()[0]["why"] == "Reviewed field"
    assert [r["key"] for r in ledger.unhandled()] == ["items[1].detail"]
    ledger.accept([dict(kind="decl.field", source="config/*", key="items[*].detail", reason="Later")])
    assert [r["why"] for r in ledger.rows()] == ["Reviewed field", "Later"]


def test_a_frame_command_written_as_a_script_hook_no_script_reads_is_unhandled(tmp_path):
    e = ledger_for({"md6def/m.md6": MD6}, LUA, tmp_path, assets=[{"name": "md6/k/kill.md6anim", "family": "anim"}])
    e.enumerate()
    e.resolve({("md6def", "m.md6"): EMITTED_MD6}, {}, [], None)
    rows = {r["key"].split(" ", 1)[1]: r for r in e.ledger.rows() if r["kind"] == "md6.event"}
    assert rows["ae_sound@3"]["fate"] in ("carried", "transformed")
    assert rows["ae_newThing@5"]["fate"] == UNHANDLED and "no library code reads" in rows["ae_newThing@5"]["why"]
    assert rows["ae_forceStartBurnFade@9"]["fate"] == DROPPED and rows["ae_forceStartBurnFade@9"]["category"] == BORROW
    # the library learns the hook: handled
    e2 = ledger_for({"md6def/m.md6": MD6}, LUA + "\nlocal hooks = { newThing = true }\n", tmp_path,
                    assets=[{"name": "md6/k/kill.md6anim", "family": "anim"}])
    e2.enumerate()
    e2.resolve({("md6def", "m.md6"): EMITTED_MD6}, {}, [], None)
    assert {r["key"].split(" ", 1)[1]: r["fate"] for r in e2.ledger.rows()
            if r["kind"] == "md6.event"}["ae_newThing@5"] == TRANSFORMED


def test_absent_wound_decision_needs_both_source_and_output(tmp_path):
    src = MD6.replace("ae_newThing", "ae_goreEnableByName")
    for source, output, fate in (("cut", "cut", DROPPED), ("a", "cut", UNHANDLED), ("cut", "a", UNHANDLED)):
        e = ledger_for({"md6def/m.md6": src,
                        "gorecontainer/base": '{ edit = { wounds = { item[0] = "body/' + source + '"; } } }'},
                       LUA, tmp_path, assets=[{"name": "md6/k/kill.md6anim", "family": "anim"}])
        e.enumerate()
        e.resolve({("md6def", "m.md6"): EMITTED_MD6, ("goregraph", "g"): '{ name = "' + output + '"; }'})
        row = next(r for r in e.ledger.rows() if "ae_goreEnableByName@" in r["key"])
        assert row["fate"] == fate
        if fate == DROPPED:
            assert row["category"] == DEVIATION


def test_shared_folder_checks_the_gore_graph_of_the_model_that_raises_the_event(tmp_path):
    e = ledger_for({"gorecontainer/base": '{ edit = { wounds = { item[0] = "body/cut"; } } }'}, LUA, tmp_path)
    e.enumerate()
    emitted = {
        ("entitydef", "a"): '''{ edit = {
            renderModelInfo = { model = "mods/abcdefgh/m.md6"; }
            goreComponent = { goreGraph = "mods/abcdefgh/g"; }
        } }''',
        ("goregraph", "g"): '{ name = "cut"; }',
        ("goregraph", "unrelated"): '{ name = "other"; }',
    }
    assert e._known_wound_names(emitted, "m.md6") == {"cut"}
    del emitted["goregraph", "g"]
    assert e._known_wound_names(emitted, "m.md6") is None


def test_a_non_sentinel_md6_event_past_clip_eof_is_a_deviation_drop(tmp_path):
    src = """{
events {
\tanim "md6/k/run.md6anim" {
\t\tevent "ae_leftFoot" {
\t\t\tframe 10
\t\t\trow 0
\t\t}
\t\tevent "ae_leftFoot" {
\t\t\tframe 60
\t\t\trow 0
\t\t}
\t\tevent "ae_kill" {
\t\t\tframe 60
\t\t\trow 0
\t\t}
\t}
}
}"""
    emitted = """{
events {
\tanim "md6/mods/abcdefgh/k/run.md6anim" {
\t\tevent "ae_sound" {
\t\t\tframe 3
\t\t\trow 0
\t\t\tsound "mods/abcdefgh/abcdefgh_play_x"
\t\t}
\t}
}
}"""
    e = ledger_for({"md6def/m.md6": src}, LUA, tmp_path,
                   assets=[{"name": "md6/k/run.md6anim", "family": "anim", "verify": {"frames": 59}}])
    e.enumerate()
    e.resolve({("md6def", "m.md6"): emitted}, {}, [], None)
    rows = {r["key"].split(" ", 1)[1]: r for r in e.ledger.rows() if r["kind"] == "md6.event"}
    assert rows["ae_leftFoot@60"]["fate"] == DROPPED and rows["ae_leftFoot@60"]["category"] == DEVIATION
    assert rows["ae_leftFoot@10"]["fate"] == UNHANDLED
    assert rows["ae_kill@60"]["fate"] == UNHANDLED


def test_the_policy_sorts_reasons_and_editor_data_by_eternals_own_words():
    assert policy.category("no 2016 aiBehavior decl writes this key") == GATE
    assert policy.category("names Eternal content this mod does not carry") == GATE
    assert policy.category("not carried: borrowed from DOOM 2016, which has no radial blur") == BORROW
    assert policy.category("multiplayer only") == DEVIATION
    assert policy.editor_only("particle", "edit.stages.item[0].size.editCalcType")
    assert policy.editor_only("attackgraph", "edit.subGraphs.item[0].object.nodes.item[0].object.position.y")
    assert not policy.editor_only("entitydef", "edit.position.y")


def test_sdk_attack_fields_cannot_claim_unrelated_fsm_parameters(tmp_path):
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    (sdk / "enemy.lua").write_text("return attack.priority, cfg.minVisibility", encoding="utf-8")
    # Isolate the SDK import from the real evaluator, which records priority on its own.
    (tmp_path / "eternal_classes.lua").write_text('local sdk = require("enemy")\n')
    keys = library(tmp_path, sdk_lua=sdk)
    assert keys.reads(None, "minVisibility")
    assert keys.reads(None, "priority")
    assert not keys.reads("idShared_Attack", "priority")


def test_luakeys_credits_a_class_only_with_its_own_or_shared_code(tmp_path):
    keys = ledger_for({}, LUA, tmp_path).keys
    assert keys.implemented("Shared_ShouldAttack") and not keys.implemented("Shared_Other")
    assert keys.reads("Shared_ShouldAttack", "categoryName") and keys.reads("X", "minSecondsInState")
    assert not keys.reads("Shared_Other", "categoryName")
    assert leaf("timers_setOnTaken.1.range.maxRange") == "maxRange" and leaf("a.item[2]") == "a"


@pytest.mark.parametrize("demon", ["tyrant", "arachnotron"])
def test_a_ported_demons_ledger_names_every_unhandled_item_with_a_reason(demon):
    from mounts.sdk.core import paths as P

    f = Path(str(P.mods(demon)) + ".ledger.json")
    if not f.is_file():
        pytest.skip(f"no ledger beside {P.mods(demon)} (python -m doomforge emit {demon})")
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["summary"]["items"] > 10000 and data["inputs"]["observed"]
    for r in data["rows"]:
        assert r["why"] or r["fate"] != UNHANDLED
        if r["fate"] == DROPPED:
            assert r["category"] in (BORROW, DEVIATION) and r["why"]


from mounts.doom_eternal.eternal.ledger.collect import LUA as LIB_DIR  # noqa: E402  the behaviour library


# R-TG1: the Tyrant's and the Arachnotron's emits failed the ledger when the relation condition handed its fields to the
# product SDK (enemy_target.lua) and the emit read no SDK: a graph parameter must be claimed by the library's own class.
def _graph_params(demon: str, tmp_path: Path):
    """Every (class, param path) of the demon's converted combat graph, as the ledger reads it (graph_dump.lua)."""
    import subprocess

    from mounts.doom_eternal.eternal.audit.brain import lua_exe
    from mounts.doom_eternal.eternal.ledger.collect import GRAPH_DUMP
    from mounts.doom_eternal.eternal.ledger.collect import _param_leaves
    from mounts.doom_eternal.eternal.rules.brain import pack as brain_pack
    from mounts.sdk.core import paths as P

    exe = lua_exe()
    decls = P.cache(demon) / "eternal_decls"
    brain = P.REPO / "doomforge" / "demons" / demon / "brain.json"
    if not exe or not (decls / "aifsmmanager").is_dir():
        pytest.skip(f"no Lua host or no extracted Eternal decls for the {demon}")
    out = tmp_path / demon
    brain_pack.generate([decls], out, brain_pack.load_brain(brain))
    module = next(p.stem for p in out.glob("*combat.lua"))
    r = subprocess.run([exe, str(GRAPH_DUMP), str(out), module], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    g = json.loads(r.stdout)
    rows = []
    for o in g["states"] + g["links"] + g["objects"]:
        if not o.get("disabled"):
            rows += [(o["class"], path) for path, _v in _param_leaves(o["params"])]
    return rows


def test_sdk_read_credit_requires_a_direct_import(tmp_path):
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    (tmp_path / "eternal_classes.lua").write_text('local a = require("used")\n-- require("other")\n')
    (sdk / "used.lua").write_text("return p.myField")
    (sdk / "other.lua").write_text("return p.unrelatedField")
    keys = library(tmp_path, None, sdk)
    assert keys.reads(None, "myField")
    assert not keys.reads(None, "unrelatedField")


@pytest.mark.parametrize("demon", ["tyrant", "arachnotron"])
def test_no_graph_parameter_of_a_port_is_read_only_through_the_product_sdk(demon, tmp_path):
    from mounts.sdk.core import paths as P

    rows = _graph_params(demon, tmp_path)
    alone = library(LIB_DIR, P.REPO / "doomforge" / "demons" / demon / "lua", None)
    condition = [(c, p) for c, p in rows if c == "Shared_SocialRelationAvailable"]
    assert condition, "the port's graph names the relation condition"
    assert [(c, p) for c, p in condition if not alone.reads(c, p)] == []
    from mounts.sdk.local_paths import sdk_lua

    sdk = sdk_lua()
    if sdk is not None:
        both = library(LIB_DIR, P.REPO / "doomforge" / "demons" / demon / "lua", sdk)
        only_sdk = sorted({(c, p) for c, p in rows if alone.implemented(c) and both.reads(c, p) and not alone.reads(c, p)})
        assert only_sdk == [], only_sdk


def test_every_field_eternal_gives_the_relation_condition_is_claimed_by_its_class():
    """Every parameter DOOM Eternal's graphs give Shared_SocialRelationAvailable (all 46 that name it, the ports'
    and every other demon's) is read by the class itself, not through the SDK."""
    import re

    from mounts.doom_eternal.eternal.source import DoomEternal, SourceError

    src = DoomEternal()
    try:
        paths = [p for p in src.decls("aifsmmanager/") if p.endswith(".decl")]
    except SourceError as exc:
        pytest.skip(str(exc))
    keys = set()
    for p in paths:
        t = src.read_decl(p)
        for m in re.finditer(r'className\s*=\s*"Shared_SocialRelationAvailable";\s*object\s*=\s*\{', t):
            depth, j = 1, m.end()
            while depth and j < len(t):
                depth += {"{": 1, "}": -1}.get(t[j], 0)
                j += 1
            d = 0
            for line in t[m.end():j - 1].split("\n"):
                k = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                if d == 0 and k:
                    keys.add(k.group(1))
                d += line.count("{") - line.count("}")
    # the class's own fields (Eternal's constructor FUN_1420DED20 writes +0xF8..+0x126); the rest of what the graphs
    # give it (priority, updateFrequency, timers_required, requiredConditions, onTakenSnippets ...) are the base
    # transition condition's, which the evaluator owns for every class and the port test above covers on the ports
    own = {"rangeString", "maxRange", "use2DChecks", "minRespect", "maxRespect", "minEmotion", "maxEmotion",
           "awareness_min", "awareness_max", "setActionTarget", "setPotentialTargets", "ambientOnly", "playersOnly",
           "noPlayers", "filterOutOffLimits", "checkActionTargetObsolete"}
    assert {"maxEmotion", "awareness_min", "filterOutOffLimits", "maxRange", "rangeString", "use2DChecks"} <= keys
    alone = library(LIB_DIR, None, None)
    assert sorted(k for k in own if not alone.reads("Shared_SocialRelationAvailable", k)) == []
    unread_base = sorted(k for k in keys - own if not alone.reads("Shared_SocialRelationAvailable", k))
    assert {"priority", "updateFrequency"} <= keys
    assert unread_base == []  # scheduling fields are recorded on each evaluated transition


def test_a_pack_members_sound_event_whose_decl_an_earlier_member_stored_is_carried(tmp_path):
    """R-SK1: a pack stores a path an earlier member wrote with the same bytes once (doomforge.eternal.emit.pack), so the
    second member's own files lack the shared sound decl. Its ledger reads what the folder serves it (served_files):
    the event its clip names and the pack's bank carries is carried, not unhandled (eternal-demons: 13 for the
    Arachnotron)."""
    from mounts.doom_eternal.eternal.emit.base import Carried
    from mounts.doom_eternal.eternal.emit.pack import LayeredFiles
    from mounts.doom_eternal.eternal.ledger.collect import emitted_from_files

    salt = "abcdefgh"
    shared = Carried(f"generated/decls/sound/mods/{salt}/play_glory_kill_duck_{salt}.decl", b"{ }", "decl", "sound")
    own = Carried(f"generated/decls/md6def/mods/{salt}/characters/x/x.md6.decl",
                  b'{ events { anim "md6/k/kill.md6anim" { event "ae_sound" { frame 3 args "play_glory_kill_duck" } } } }',
                  "decl", "emitter")
    pack_files = {shared.path.lower(): shared}               # the first member's, stored once
    member = LayeredFiles(pack_files)
    dict.__setitem__(member, own.path.lower(), own)          # the second member's own: the clip, not the bank's decl
    decls, _ = emitted_from_files(member, salt)
    assert ("sound", f"play_glory_kill_duck_{salt}") in decls and ("md6def", "characters/x/x.md6") in decls
    e = ledger_for({"soundevent/play_glory_kill_duck": "{ }"}, LUA, tmp_path)
    e.enumerate()
    e._sounds(decls)
    rows = [r for r in e.ledger.rows() if r["kind"] == "sound.event"]
    assert rows and all(r["fate"] == TRANSFORMED for r in rows), rows


def test_a_positioning_decl_the_positionings_module_carries_is_credited_to_it(tmp_path):
    """R-UC1: a positioning decl the brain's positionings module carries by name, which no source row of the brain
    names, is credited to that module (read where the library names the key); one a source row carries keeps the
    source row's credit."""
    from mounts.doom_eternal.eternal.rules.brain.pack import positioning_lua, positioning_module_decls

    decls = tmp_path / "decls" / "aipositioningparms" / "x"
    decls.mkdir(parents=True)
    (decls / "default.decl").write_text("{ edit = { data = { categoryName = 1; } } }", encoding="utf-8")
    (decls / "object.decl").write_text('{ inherit = "x/default"; edit = { data = { categoryName = 2; '
                                       "minSecondsInState = 3; factor_unread = 4; } } }", encoding="utf-8")
    text, rep = positioning_lua([tmp_path / "decls"], "x/default", ["x/default", "x/missing", "x/object"])
    assert positioning_module_decls(text) == ["x/default", "x/object"] and rep["missing"] == ["x/missing"]
    graph = tmp_path / "lib"
    graph.mkdir()
    (graph / "x_positionings.lua").write_text(text, encoding="utf-8")
    e = ledger_for({"aipositioningparms/x/default": (decls / "default.decl").read_text(encoding="utf-8"),
                    "aipositioningparms/x/object": (decls / "object.decl").read_text(encoding="utf-8")},
                   LUA + "\nlocal y = t.minSecondsInState\n", tmp_path)
    e.enumerate()
    brain = {"positionings": "x_positionings.lua",
             "sources": [{"output": "x_positioning.lua", "candidates": ["aipositioningparms/x/default.decl"], "mode": "raw"}]}
    e.resolve({}, {}, [], brain, graph_dir=graph)
    rows = {(r["source"], r["key"]): r for r in e.ledger.rows()}
    assert rows[("aipositioningparms/x/default", "edit.data.categoryName")]["rules"]
    assert all("x_positioning.lua" in rule for rule in rows[("aipositioningparms/x/default", "edit.data.categoryName")]["rules"])
    assert rows[("aipositioningparms/x/object", "edit.data.minSecondsInState")]["fate"] == READ
    assert rows[("aipositioningparms/x/object", "edit.data.minSecondsInState")]["rules"] == \
        ["brain library (carried in x_positionings.lua)"]
    assert rows[("aipositioningparms/x/object", "edit.data.factor_unread")]["fate"] == UNHANDLED
    # the module carries the decl merged down its inherit chain: its inherit is the rule's input, and a parent's field
    # the child overrides (categoryName) is not carried through the merge
    assert rows[("aipositioningparms/x/object", "inherit")]["fate"] == TRANSFORMED
    assert "brain.pack (x_positionings.lua): read through its inherit chain" in \
        rows[("aipositioningparms/x/object", "inherit")]["rules"]
    assert not any("x_positionings" in rule for rule in rows[("aipositioningparms/x/default", "edit.data.categoryName")]["rules"])


def test_a_field_only_a_parent_sets_is_credited_to_the_module_that_carries_the_child(tmp_path):
    """R-UC1: the brain carries a decl as its inherit chain resolves it, so a field only an ancestor in the closure
    sets is carried in the child's module."""
    e = ledger_for({"aipositioningparms/x/default": "{ edit = { data = { minSecondsInState = 1; } } }",
                    "aipositioningparms/x/object": '{ inherit = "x/default"; edit = { data = { factor_own = 2; } } }'},
                   LUA, tmp_path)
    e.enumerate()
    brain = {"sources": [{"output": "x_object.lua", "candidates": ["aipositioningparms/x/object.decl"], "mode": "raw"}]}
    e.resolve({}, {}, [], brain)
    rows = {(r["source"], r["key"]): r for r in e.ledger.rows()}
    assert rows[("aipositioningparms/x/default", "edit.data.minSecondsInState")]["fate"] == READ
    assert rows[("aipositioningparms/x/default", "edit.data.minSecondsInState")]["rules"] == \
        ["brain library (carried in x_object.lua)"]
    assert rows[("aipositioningparms/x/object", "inherit")]["fate"] == TRANSFORMED


def _ported():
    """(package, emitted folder, its ledger beside it) for every port with a brain and every member of every pack."""
    from mounts.sdk.core import package as PK
    from mounts.sdk.core import paths as P

    rows = []
    for demon in sorted(p.name for p in (P.REPO / "doomforge" / "demons").iterdir() if (p / "brain.json").is_file()):
        rows.append((demon, P.mods(demon), Path(str(P.mods(demon)) + ".ledger.json")))
    for f in sorted((P.REPO / "doomforge" / "demons").glob("*.mod.json")):
        pack = PK.load_mod(f.name[:-len(".mod.json")])
        for p in pack.packages:
            if p.source["game"] == "doom-eternal":
                rows.append((p.id, P.mods(pack.id), Path(f"{P.mods(pack.id)}.{p.id}.ledger.json")))
    return rows


@pytest.mark.parametrize("demon,folder,side", _ported(), ids=lambda v: v if isinstance(v, str) else Path(v).name)
def test_every_port_and_pack_member_ledger_resolves_with_no_unhandled_item(demon, folder, side):
    """R-SK1: the ledger of every port (each package with a brain) and of every pack member, resolved again from its
    emitted folder with the code as it is now, as the gate resolves it: a rule, a library read or a module a change
    renamed that drops a claim shows here as an unhandled item, before an emit refuses it (the Soldier's
    aipositioningparms minVisibility, read only by the product's SDK, which the emit then had no resolver to find)."""
    from mounts.sdk.core import paths as P
    from mounts.sdk.core.ledger import report as LR
    from mounts.doom_eternal.eternal.ledger.collect import acceptances, emitted_from_mod
    from mounts.sdk.local_paths import sdk_lua

    if not folder.is_dir() or not side.is_file():
        pytest.skip(f"no emitted folder and ledger for {demon} ({folder}, {side.name})")
    if sdk_lua() is None:
        pytest.skip("no product script SDK found (doomforge.local_paths.sdk_lua)")
    try:
        inv = P.inventory(demon)
    except (FileNotFoundError, KeyError, ValueError):
        pytest.skip(f"no extracted closure for {demon}")
    decls, scripts, _salt = emitted_from_mod(folder)
    saved = LR.load(side).get("inputs") or {}
    e = EternalLedger(demon, inv, sdk_lua=sdk_lua())
    e.enumerate()
    brain = json.loads((e.package_dir / "brain.json").read_text(encoding="utf-8"))
    e.resolve(decls, scripts, saved.get("generator", []), brain, acceptances(e.package_dir),
              graph_dir=folder / "scripts" / "lib", observed=saved.get("observed", []),
              joint_renames=saved.get("joint_renames"))
    left = [f"{r['kind']} {r['source']} {r['key']}" for r in e.ledger.unhandled()]
    if left:
        # the test reads machine state: say whether the folder is stale (emitted before the rules that decide its
        # ledger changed) or the code is at fault
        assert False, f"{_staleness(folder, LR.load(side).get('made_at'))}; unhandled: {left[:10]}"


# the files whose change can alter an emitted ledger's verdict when it is resolved again
LEDGER_RULES = ["doomforge/eternal/ledger", "doomforge/eternal/read", "doomforge/eternal/rules", "doomforge/core/ledger",
                "doomforge/demons"]


def _staleness(folder: Path, made_at: dict | None) -> str:
    """Why a saved ledger no longer resolves: "re-emit <folder>: emitted at <commit>, ledger rules changed since",
    or that the rules are unchanged since its emit (then the fault is the code's)."""
    from mounts.sdk.core import revision

    if not made_at or not made_at.get("commit"):
        return f"re-emit {folder}: emitted before an emit recorded its commit"
    changed = revision.changed_since(made_at["commit"], LEDGER_RULES)
    if changed is None:
        return f"re-emit {folder}: emitted at {made_at['commit']}, which this checkout does not have"
    if changed or made_at.get("dirty"):
        files = (changed or []) + [f"{p} (uncommitted at the emit)" for p in made_at.get("dirty") or []]
        return (f"re-emit {folder}: emitted at {made_at['commit']}, ledger rules changed since "
                f"({', '.join(files[:5])}{'...' if len(files) > 5 else ''})")
    return f"{folder} was emitted at {made_at['commit']} and no ledger rule changed since: the code is at fault"


def test_a_stale_folder_is_named_with_the_commit_it_was_emitted_at(tmp_path):
    from mounts.sdk.core import revision

    assert "emitted before an emit recorded its commit" in _staleness(tmp_path, None)
    head = revision.made_at()
    if head is None:
        pytest.skip("no git checkout")
    assert "does not have" in _staleness(tmp_path, {"commit": "0000000000", "dirty": []})
    now = _staleness(tmp_path, {"commit": head["commit"], "dirty": []})
    assert now.startswith(f"re-emit {tmp_path}") if revision.changed_since(head["commit"], LEDGER_RULES) \
        else "the code is at fault" in now


def test_the_emit_and_the_gate_find_the_product_sdk_without_the_variable(monkeypatch):
    """R-SK1: the emit's ledger and the gate read the product's script SDK by the one resolver; with SNAPMAP_SDK_LUA
    unset they still find it (an emit that found none judged the Soldier's minVisibility, read only by the SDK, as
    unhandled), and so do the Lua scripts they run (the brain checker's probe could not load the SDK's enemy_target);
    an emit that finds none at all refuses with what to set instead of a false verdict."""
    from mounts.doom_eternal.eternal import gate
    from mounts.doom_eternal.eternal.emit.stages import ledger as stage
    from mounts.sdk.local_paths import sdk_lua

    monkeypatch.delenv("SNAPMAP_SDK_LUA", raising=False)
    found = sdk_lua()
    if found is None:
        pytest.skip("no product script SDK on this machine")
    assert stage._sdk_lua() == found and gate._sdk_lua() == found and (found / "enemy.lua").is_file()
    from mounts.sdk.local_paths import lua_env

    assert lua_env()["SNAPMAP_SDK_LUA"] == str(found)          # the brain checker's and the ledger's Lua scripts


@pytest.mark.parametrize("owner,expected", [("m.md6", DROPPED), ("unmatched.md6", UNHANDLED)])
def test_absent_wound_on_stand_in_only(tmp_path, owner, expected):
    src = MD6.replace("ae_newThing", "ae_goreEnableByName")
    e = ledger_for({"md6def/m.md6": src,
                    "gorecontainer/base": '{ edit = { model = "md6def/' + owner
                    + '"; wounds = { item[0] = "body/cut"; } } }',
                    "gorecontainer/other": '{ edit = { model = "md6def/split.md6"; '
                    'wounds = { item[0] = "other/a"; } } }'},
                   LUA, tmp_path, assets=[{"name": "md6/k/kill.md6anim", "family": "anim"}])
    e.enumerate()
    e.resolve({("md6def", "m.md6"): EMITTED_MD6, ("goregraph", "g"): '{ name = "cut"; }'})
    row = next(r for r in e.ledger.rows() if "ae_goreEnableByName@" in r["key"])
    assert row["fate"] == expected


def test_pack_credits_only_the_selected_skin_and_graph_type(tmp_path):
    e = ledger_for({"animweb/body": "{}", "aifsmmanager/body": "{}", "animweb/other": "{}"}, "", tmp_path)
    e.enumerate()
    e._whole({("animweb", "skins/x/body"): "{}", ("animweb", "skins/y/other"): "{}"})
    rows = {r["source"]: r["fate"] for r in e.ledger.rows() if r["kind"] == "decl"}
    assert rows == {"animweb/body": TRANSFORMED, "aifsmmanager/body": UNHANDLED, "animweb/other": UNHANDLED}


def test_flattened_parent_checks_its_mesh_owner_before_other_baked_skins(tmp_path):
    e = ledger_for({"gorecontainer/base": '{ edit = { model = "md6def/base.md6"; '
                                          'wounds = { item[0] = "body/cut"; } } }'}, "", tmp_path)
    emitted = {("md6def", "skins/x/base.md6"): 'init { mesh "md6/skins/x/body.md6mesh" }'}
    for skin, wound in (("x", "cut"), ("y", "helmet")):
        emitted["md6def", skin + ".md6"] = 'init { mesh "md6/skins/' + skin + '/body.md6mesh" }'
        emitted["entitydef", skin] = ('{ edit = { renderModelInfo = { model = "mods/abcdefgh/' + skin +
                                      '.md6"; } goreComponent = { goreGraph = "mods/abcdefgh/' + skin + '"; } } }')
        emitted["goregraph", skin] = '{ name = "' + wound + '"; }'
    assert e._known_wound_names(emitted, "skins/x/base.md6") == {"cut"}
    emitted["goregraph", "x"] = '{ name = "helmet"; }'
    assert e._known_wound_names(emitted, "skins/x/base.md6") == {"cut", "helmet"}


def test_package_animation_stem_compares_the_selected_twitch_source_only(tmp_path):
    from mounts.doom_eternal.eternal.rules.animation.table import REQUIRED

    source = "twitchpain/twitchpain/short"
    other = "twitchpain/twitchpain/other"
    row = "{ edit = { maxAlpha = 1; twitchDelayTime = 3; } }"
    e = ledger_for({source: row, other: row}, "", tmp_path)
    table = tmp_path / "layer.json"
    fields = dict.fromkeys(REQUIRED, "unused")
    fields.update(decl_stem="long", twitch_pain=source)
    table.write_text(json.dumps(fields))
    (tmp_path / "emit.json").write_text(json.dumps({"animlayer_table": str(table)}))
    e.enumerate()
    e._animation_fields({("twitchpain", "long"): "{ edit = { maxAlpha = 1; twitchDelayTime = 4; } }"})
    fates = {(r["source"], r["key"]): r["fate"] for r in e.ledger.rows()}
    assert fates[source, "edit.maxAlpha"] == "carried"
    assert fates[source, "edit.twitchDelayTime"] == UNHANDLED
    assert fates[other, "edit.maxAlpha"] == UNHANDLED
