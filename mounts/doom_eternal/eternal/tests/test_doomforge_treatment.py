"""The gate's full-treatment section (doomforge.eternal.treatment): the pieces that need no emitted folder."""

from __future__ import annotations

from mounts.doom_eternal.eternal import treatment as T


def test_the_conductor_edit_is_read_as_the_rows_it_adds():
    stock = 'x {\n\tedit = {\n\t\taiTypeList = {\n\t\t\tnum = 1;\n\t\t\titem[0] = { aiType = "A"; }\n\t\t}\n' \
            '\t\tbaseDifficulty = 1;\n\t}\n}\n'
    edited = stock.replace('num = 1;\n\t\t\titem[0] = { aiType = "A"; }',
                           'num = 2;\n\t\t\titem[0] = { aiType = "A"; }\n\t\t\titem[1] = { aiType = "B 524288"; }')
    added = T._added_rows(stock, edited)
    assert [k for k, _v in added] == ["aiTypeList"] and "524288" in added[0][1]
    assert [k for k, _v in T._added_rows(stock, edited.replace("baseDifficulty = 1", "baseDifficulty = 2"))] == \
        ["aiTypeList", "baseDifficulty"]


def test_a_sync_clip_is_judged_on_the_model_that_plays_it():
    sync = {"interactions": [{"kills": [{"participants": [
        {"model": "mods/abcdefgh/characters/x/x_cut.md6", "clip": "md6/mods/abcdefgh/kill/x/cut_back_x.md6anim"},
        {"model": "mods/abcdefgh/characters/x/x.md6", "clip": "md6/mods/abcdefgh/kill/x/cut_back_x_hold.md6anim"}]}]}]}
    plays = T._sync_plays(sync)
    assert ("characters/x/x_cut.md6", "md6/kill/x/cut_back_x.md6anim") in plays
    assert ("characters/x/x.md6", "md6/kill/x/cut_back_x.md6anim") not in plays
    assert T._sync_plays(None) is None


def test_a_hinge_off_its_child_joints_axes_is_found():
    import math

    # the child joint turned 41 degrees about x: its y and z axes leave the model's
    a = math.radians(41.0) / 2
    bind = {"elbow": ((math.sin(a), 0.0, 0.0, math.cos(a)), (0.0, 0.0, 0.0)), "arm": ((0.0, 0.0, 0.0, 1.0), (0, 0, 0))}
    af = ('body "body_arm" {\n\tjoint "arm"\n}\nbody "body_elbow" {\n\tjoint "elbow"\n}\n'
          'hinge "model_axis" {\n\tbody1 "body_elbow"\n\tbody2 "body_arm"\n\taxis ( 0, 0, -1 )\n}\n'
          'hinge "joint_axis" {\n\tbody1 "body_elbow"\n\tbody2 "body_arm"\n\taxis ( 0, %f, %f )\n}\n'
          % (math.sin(2 * a), -math.cos(2 * a)))            # minus the joint's z
    rows = dict(T.hinge_alignment(af, bind))
    assert rows["model_axis"] < T.HINGE_AXIS_COS < rows["joint_axis"], rows
    assert abs(rows["joint_axis"] - 1.0) < 1e-6 and abs(rows["model_axis"] - math.cos(2 * a)) < 1e-6


def test_spawn_animation_checks_the_bound_web_and_each_fk_chain(tmp_path):
    from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import cooked_skeleton

    actor = '''{ edit = { renderModelInfo = { model = "mods/demo/actor.md6"; }
    aiEditable = { behaviors = { decl = "mods/demo/beh"; } }
    aiConstants = { animation = { animWebs = { animWebs[0] = "mods/demo/web"; } fkGraph = "mods/demo/rig"; } } } }'''
    graph = '''{ edit = { subGraphs = { subGraph = { object = { object = { name = "aim"; } }
    nodes = { node = { object = { object = { name = "Head"; root = false; } } } } } } } }'''
    decls = {("entitydef", "actor"): actor, ("aibehavior", "beh"): "{ edit = { } }",
             ("fkgraph", "rig"): graph, ("animweb", "web"): 'subWeb "rifle_relaxed" { node "idle" { } }',
             ("animweb", "peer"): 'subWeb "hands_relaxed" { node "idle" { } }'}
    decls["md6def", "actor.md6"] = 'mesh "meshes/actor.md6mesh"'
    (tmp_path / "mod.json").write_text('{"snapmap-plus":{"salt":"demo"}}')
    skeleton = tmp_path / "assets/generated/skeleton/meshes/actor.bmd6skl"
    skeleton.parent.mkdir(parents=True)
    skeleton.write_bytes(cooked_skeleton([("origin", -1, (0, 0, 0, 1), (0, 0, 0)),
                                         ("head", 0, (0, 0, 0, 1), (0, 0, 1))]))
    report = {"names": {"entitydef": "mods/demo/actor"}, "salt": "demo"}
    rows = []
    T.spawn_animation(rows, decls, report, tmp_path)
    assert [r["ok"] for r in rows] == [False, False, False]
    decls["aibehavior", "beh"] = '{ edit = { defaultWeaponPrefix = "rifle_"; } }'
    decls["fkgraph", "rig"] = graph.replace("false", "true")
    rows = []
    T.spawn_animation(rows, decls, report, tmp_path)
    assert [r["ok"] for r in rows] == [True, True, False]
    assert "Head" in rows[-1]["detail"]
    decls["fkgraph", "rig"] = decls["fkgraph", "rig"].replace('"Head"', '"head"')
    rows = []
    T.spawn_animation(rows, decls, report, tmp_path)
    assert all(r["ok"] for r in rows)
    skeleton.unlink()
    rows = []
    T.spawn_animation(rows, decls, report, tmp_path)
    assert not rows[-1]["ok"]


def test_a_warning_class_of_the_ports_own_files_the_stock_demon_lacks_fails():
    port = ("   10  first +100 ms (die)\n        class: <path>: missing twitch pain joint group for joint '*'\n"
            "        e.g.   mods/abcdefgh/characters/x.md6: missing twitch pain joint group for joint '(null)'\n"
            "    5  first +1 ms (load)\n        class: Cvar '*' was modified to '*'\n"
            "        e.g.   Cvar 'mods/abcdefgh/x' was modified to '1'\n")
    stock = "    5  first +1 ms (load)\n        class: Cvar '*' was modified to '*'\n        e.g.   Cvar 'a' was modified to '1'\n"
    rows = []
    T.console(rows, "abcdefgh", port, stock)
    assert not rows[0]["ok"] and "twitch" in rows[0]["detail"] and "Cvar" not in rows[0]["detail"]
    rows = []
    T.console(rows, "abcdefgh", stock, stock)
    assert rows[0]["ok"]


def test_a_clip_row_that_sets_the_pain_field_behind_the_alert_cycle_fails():
    """R-SK1: ae_enterPainState writes the pain field with no alert-cycle state to clear it; the brain would hold."""
    def md6(*events):
        rows = "".join('\t\t\tevent "%s" {\n\t\t\t\tframe 3\n\t\t\t}\n' % e for e in events)
        return '{\n\tevents {\n\t\tanim "md6/x/idle.md6anim" {\n%s\n\t\t}\n\t}\n}\n' % rows
    rows = []
    T.pain_rows(rows, {("md6def", "characters/x/x"): md6("ae_sound", "ae_enterPainState")})
    assert not rows[0]["ok"] and "ae_enterPainState" in rows[0]["detail"]
    rows = []
    T.pain_rows(rows, {("md6def", "characters/x/x"): md6("ae_sound", "ae_recoverFromStagger")})
    assert rows[0]["ok"]


def _leg_report(**rig):
    base = {"carried": True, "rig_decl": "generated/decls/rigs/x.decl", "skipped": [], "walkik": "mods/abcdefgh/x",
            "solve_error_median": {"knee": 0.03, "thigh": 0.1}, "solve_error": {"knee": 4.8, "thigh": 11.5},
            "knees": {"left": {"base_bend_deg": -0.107, "base_bend_after_deg": 1.0, "clips_bend_to_hinge": 1.0},
                      "right": {"base_bend_deg": -0.107, "base_bend_after_deg": 1.0, "clips_bend_to_hinge": 1.0}}}
    base.update(rig)
    return {"salt": "abcdefgh", "names": {"entitydef": "mods/abcdefgh/ai/x"}, "leg_rig": base}


def test_a_two_leg_rig_not_carried_fails_and_a_rig_2016_cannot_solve_passes():
    decls = {("entitydef", "ai/x"): 'x {\n\tedit = {\n\t\twalkIKDecl = "mods/abcdefgh/x";\n\t}\n}\n'}
    rows = []
    T.legs(rows, decls, _leg_report())
    assert rows and all(r["ok"] for r in rows)
    # the third ported demon before R-SO2: the solve turned its thighs over and the rig was left out
    rows = []
    T.legs(rows, {}, _leg_report(carried=False, solve_error_median={"knee": 3.4, "thigh": 180.0}, knees={},
                                 reason="2016's leg solve does not reproduce the clips' legs"))
    assert [r["ok"] for r in rows] == [False, False, False]
    # a folder emitted before the knee rule: its report holds no knee check, and the row says to emit it again
    rows = []
    T.legs(rows, decls, _leg_report(knees={}))
    assert [r["ok"] for r in rows] == [True, True, False] and "emit it again" in rows[2]["detail"]
    # a base-pose knee left bent against its clips
    rows = []
    T.legs(rows, decls, _leg_report(knees={"left": {"base_bend_deg": -0.1, "base_bend_after_deg": -0.1,
                                                    "clips_bend_to_hinge": 1.0}}))
    assert [r["ok"] for r in rows] == [True, True, False]
    # four-joint limbs (2016's solve is two-bone): nothing to carry
    rows = []
    T.legs(rows, {}, {"leg_rig": {"carried": False, "rig_decl": "r", "skipped": ["a limb of 4"], "reason": "no"}})
    assert [r["ok"] for r in rows] == [True]
    # two legs and a skipped tail: the solve was tried and failed, so the rows judge it
    rows = []
    T.legs(rows, {}, _leg_report(carried=False, skipped=["a tail"], solve_error_median={"knee": 3.4, "thigh": 180.0},
                                 knees={}, reason="2016's leg solve does not reproduce the clips' legs"))
    assert [r["ok"] for r in rows] == [False, False, False]


def test_a_pack_member_is_gated_on_its_own_side_files_and_rows(tmp_path):
    """R-SK1: ``gate <demon> --mod <pack folder>`` reads the member's ledger and tables (<folder>.<demon>.*) and judges
    the member's own SnapMap rows; the folder's other members' placeables and encounters are theirs, not a fault."""
    from mounts.doom_eternal.eternal import gate

    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "mod.json").write_text('{"name": "p", "snapmap-plus": {"format": 2, "salt": "s"}}', encoding="utf-8")
    (tmp_path / "pack.tyrant.ledger.json").write_text("{}", encoding="utf-8")
    assert gate.side_stem("tyrant", pack) == tmp_path / "pack.tyrant"
    single = tmp_path / "solo"
    single.mkdir()
    (tmp_path / "solo.ledger.json").write_text("{}", encoding="utf-8")
    assert gate.side_stem("solo", single) == single
    rows = []
    def d(body):
        return "{ edit = { " + body + " } }"
    decls = {("snapeditorentitydef", "demons/a_enc"):
             '{ inherit = "demons/x_enc"; edit = { entityDef = "mods/s/snapmaps/placeablesnapaiencounter/a"; } }',
             ("entitydef", "snapmaps/placeablesnapaiencounter/a"): d('encounterToSpawn = "mods/s/single_a";'),
             ("entitydef", "snapmaps/placeablesnapaiencounter/b"): d('encounterToSpawn = "mods/s/single_b";'),
             ("snapaiencounter", "single_a"): d('memberType = "524288";'),
             ("snapaiencounter", "single_b"): d('memberType = "1";')}
    report = {"salt": "s", "names": {"toybox": "mods/s/demons/a_enc", "entitydef": "mods/s/ai/demon/a",
                                     "encounter": "mods/s/single_a"},
              "snapmap": {"stands_in_for": "demons/x_enc", "number": 524288}}
    T.snapmap(rows, decls, report, tmp_path / "pack", None, peers=("mods/s/single_b",))
    by = {r["check"]: r for r in rows}
    assert by["the placeable spawns the demon's single encounter"]["ok"]
    assert by["no encounter but its single one (a port joins no wave)"]["ok"]
    rows = []
    T.snapmap(rows, decls, report, tmp_path / "pack", None)
    assert not {r["check"]: r for r in rows}["no encounter but its single one (a port joins no wave)"]["ok"]


_PAIN_GRAPH = """subGraph = { object = { className = "idDeclAIPainSubGraph"; object = { name = "falter";
 painType = "PAIN_FALTER"; subwebName = ""; enabled = true; } }
 nodes = { node = { object = { className = "idDeclAIPainNode"; object = { name = "stationary_f";
 anims = { num = 2; item[0] = { webNode = "falter/cannon_front"; } } } } } } }
subGraph = { object = { className = "idDeclAIPainSubGraph"; object = { name = "light";
 painType = "PAIN_FALTER_LIGHT"; subwebName = ""; enabled = true; } }
 nodes = { node = { object = { className = "idDeclAIPainNode"; object = { name = "proxy";
 anims = { num = 0; } } } } } }"""


def _gun(pain="PAIN_FALTER", alive=True):
    return {"wounds": [{"wound": "gun_severed", "alive": alive, "pain": pain, "threshold": 800.0},
                       {"wound": "jaw_chunk", "alive": True, "pain": None, "threshold": 100.0}]}


def _brain_scripts(table=True, required=True):
    s = {"lib/enemy_brain.lua": "if okp then B.wound_pain_tick(A, b, self, wound_pains) end\n"
                                "  local ok, why = A.wound_pain(self, best.pain, best.damage)",
         "lib/adapter_product.lua": "A.wound_pain = function(e, reaction, damage) return e:request_pain(reaction, damage) end",
         "lib/demon_brain.lua": 'wound_pains = "demon_wound_pains",' if required else ""}
    if table:
        s["lib/demon_wound_pains.lua"] = 'return {\n  ["gun_severed"] = { pain = "PAIN_FALTER", rank = 6, damage = 800.0 },\n}\n'
    return s


_PAIN_REPORT = {"salt": "testpack", "names": {"entitydef": "mods/testpack/actors/variant"}}


def _pain_decls(graph=_PAIN_GRAPH):
    return {
        ("entitydef", "actors/variant"):
            '{ edit = { aiEditable = { behaviors = { decl = "mods/testpack/behaviors/demon/hunt"; } } } }',
        ("aibehavior", "behaviors/demon/hunt"):
            '{ edit = { damageBehaviors = { painGraph = "mods/testpack/reactions/variant/light"; } } }',
        ("aipaingraph", "reactions/variant/light"): graph,
    }


def test_a_wound_that_requests_a_pain_is_asked_of_the_engine_when_it_opens():
    rows = []
    T.wound_pain(rows, _pain_decls(), _brain_scripts(), _gun(), _PAIN_REPORT)
    assert rows[-1]["ok"], rows[-1]
    # today's emit: no table, nothing required -> fails
    rows = []
    T.wound_pain(rows, _pain_decls(), _brain_scripts(table=False, required=False), _gun(), _PAIN_REPORT)
    assert not rows[-1]["ok"] and "gun_severed: not in <brain>_wound_pains" in rows[-1]["detail"]
    # a pack folder holds another member's pain table too: the emit report names this demon's
    rows = []
    s = _brain_scripts()
    s["lib/other_wound_pains.lua"] = 'return {\n  ["arm"] = { pain = "PAIN_FALTER_LIGHT", rank = 3, damage = 1.0 },\n}\n'
    T.wound_pain(rows, _pain_decls(), s, _gun(),
                 {**_PAIN_REPORT, "scripts": {"generated": {"wound_pains": "demon_wound_pains"}}})
    assert rows[-1]["ok"], rows[-1]
    # the pain graph has no clip for the reaction
    rows = []
    T.wound_pain(rows, _pain_decls(_PAIN_GRAPH.replace("num = 2", "num = 0")), _brain_scripts(), _gun(), _PAIN_REPORT)
    assert not rows[-1]["ok"] and "no enabled PAIN_FALTER subgraph" in rows[-1]["detail"]
    # a name 2016 lacks fails; a dead-only wound and a death ask nothing
    rows = []
    T.wound_pain(rows, {}, _brain_scripts(), _gun("PAIN_SNEEZE"), _PAIN_REPORT)
    assert not rows[-1]["ok"] and "no such painType_t" in rows[-1]["detail"]
    for g in (_gun(alive=False), _gun("PAIN_DEATH"), {"wounds": []}):
        rows = []
        T.wound_pain(rows, {}, {}, g, _PAIN_REPORT)
        assert rows[-1]["ok"] and "no wound requests" in rows[-1]["detail"]


def test_a_pack_members_wounds_are_its_own_and_its_tables_carry_the_brains_name():
    decls = {("gorewounds", "wounds/arachnotron/cr_front"): "a", ("gorewounds", "wounds/tyrant/cr_front"): "t"}
    assert T._own_wounds(decls, "arachnotron") == {"cr_front": ("wounds/arachnotron/cr_front", "a")}
    assert T._own_wounds(decls, "tyrant")["cr_front"][1] == "t"
    assert T._generated({"scripts": {"generated": {"gore": "soldier_gore"}}}) == {"gore": "soldier_gore"}
    assert T._generated(None) == {}


def test_a_pack_members_rows_read_its_own_graphs_not_another_members():
    # R6: another member's falter clips do not stand for this one's
    rows = []
    T.wound_pain(rows, {("aipaingraph", "other"): _PAIN_GRAPH}, _brain_scripts(), _gun(), _PAIN_REPORT)
    assert not rows[-1]["ok"] and "no enabled PAIN_FALTER subgraph" in rows[-1]["detail"]
    decls = _pain_decls("mine")
    decls["aipaingraph", "light"] = "unrelated graph"
    decls["aipaingraph", "demon"] = "unrelated graph"
    assert T._own_pain_graph(decls, _PAIN_REPORT) == "mine"
    behavior = ("aibehavior", "behaviors/demon/hunt")
    decls["aibehavior", "behaviors/demon/inactive"] = decls[behavior]
    decls[behavior] = decls[behavior].replace("mods/testpack/", "mods/foreign1/")
    assert T._own_pain_graph(decls, _PAIN_REPORT) == ""
    del decls[behavior]
    assert T._own_pain_graph(decls, _PAIN_REPORT) == ""
    # R1, R2, R4: the member's gore graphs are its model's, its kill bodies' and its kill wounds'
    decls = {("goregraph", "ai/demon"): "model", ("goregraph", "ai/demon_cs"): "body",
             ("goregraph", "ai/demon_wound"): "kill wound", ("goregraph", "ai/other"): "sibling"}
    gore = {"container": "ai/heavy/demon", "helpers": [{"graph": "ai/demon_cs"}],
            "event_wounds": [{"graph": "ai/demon_wound"}]}
    assert T._own_graphs(decls, gore) == {"ai/demon": "model", "ai/demon_cs": "body", "ai/demon_wound": "kill wound"}
    # R1: another member's wound read by its own brain is not this member's
    rows = []
    scripts = {"lib/x.lua": 'IsWoundActive", params = { woundList = { "other/gun" }'}
    T.wound_state(rows, decls, scripts, {"demon": "demon"}, "salt")
    assert rows[0]["ok"] and "reads no wound" in rows[0]["detail"]


def test_new_package_uses_its_source_actor_and_the_product_trace_for_both_hosts(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace
    from mounts.sdk.core import package
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.roster.cases import roster

    packages = tmp_path / "packages"
    folder = packages / "future_recipe"
    folder.mkdir(parents=True)
    source_name = "ai/new/source_actor"
    data = {"schema": package.SCHEMA, "kind": "enemy", "id": folder.name, "name": "Future",
            "source": {"game": "doom-eternal", "entity": source_name}, "target": {"game": "doom-2016"}, "facets": {}}
    (folder / "package.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(package, "DEMONS", packages)
    assert roster() == [folder.name]

    salt = "abcd1234"
    prefix = f"mods/{salt}/"
    actor, source_behavior, behavior = "ai/demon/mobile_variant", "behaviors/variant/one", "behaviors/future_recipe/one"
    report = {"names": {"entitydef": prefix + actor}, "salt": salt}
    entity = '{ edit = { aiEditable = { behaviors = { decl = "%s"; } } } }'
    source = {("entitydef", source_name): '{ inherit = "base"; }', ("entitydef", "base"): entity % source_behavior,
              ("aibehavior", source_behavior): "{ edit = {} }"}
    reader = SimpleNamespace(has=lambda kind, key: (kind, key) in source,
                             tree=lambda kind, key: parse(source[kind, key]))
    selected, selected_tree = T.source_behavior_for(folder.name, reader)
    assert selected == behavior and selected_tree is not None
    decls = {("entitydef", actor): entity % (prefix + behavior), ("aibehavior", behavior): "{ edit = {} }"}
    tests = tmp_path / "product/tests"
    tests.mkdir(parents=True)
    (tests / "run-tests.ps1").write_text('@{ name = "script_e2e_test"; src = \'driver.c\' }', encoding="utf-8")
    (tests / "driver.c").write_text("/* probe */", encoding="utf-8")
    exe = tests / "obj/script_e2e_test.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"fixture")
    verdict = dict.fromkeys(("ok", "named", "direct", "stock", "absent", "shared"), True)

    def run(args, **kwargs):
        assert args == [str(exe), "--enemy-host", str(folder.resolve()), salt, prefix + actor, prefix + behavior]
        return subprocess.CompletedProcess(args, 0, json.dumps(verdict), "")

    monkeypatch.setattr(subprocess, "run", run)
    def probe():
        rows = []
        T.behavior_host(rows, decls, report, selected, folder, tests.parent)
        return rows[0]

    assert probe()["native"] == verdict and probe()["ok"]
    for key in ("named", "direct", "stock", "absent", "shared"):
        verdict[key] = False
        assert not probe()["ok"]
        verdict[key] = True
    for ref in ("", "behaviors/zion/default", prefix + "different"):
        decls["entitydef", actor] = entity % ref
        assert not probe()["ok"]
    decls["entitydef", actor] = entity % (prefix + behavior)
    del decls["aibehavior", behavior]
    assert not probe()["ok"]


def test_pack_registrations_with_a_shared_behavior_reject_both_inline_brains(tmp_path):
    import json
    import pytest
    from mounts.doom_eternal.eternal.ledger.collect import emitted_from_mod
    from mounts.sdk.local_paths import sdk_lua

    from mounts.sdk.doom2016.checks.draws import product_test_sources

    sdk = sdk_lua()
    if sdk is None or not (sdk.parents[2] / "tests/obj/script_e2e_test.exe").is_file():
        pytest.skip("requires a product checkout with the script end-to-end test built")
    product = sdk.parents[2]
    # behavior_host refuses a probe older than its sources (it would test other code), as it must; such a
    # probe is not the built test this needs either
    probe = product / "tests/obj/script_e2e_test.exe"
    stale = [f.name for f in product_test_sources(product, "script_e2e_test") or []
             if f.stat().st_mtime > probe.stat().st_mtime]
    if stale:
        pytest.skip(f"the product's script_e2e_test.exe is older than {', '.join(stale[:3])}: rebuild it "
                    "(run-tests.ps1 -Only script_e2e_test in the product checkout)")
    salt = "siblings"
    members = {"first": "behaviors/first", "second": "behaviors/second"}
    (tmp_path / "mod.json").write_text(json.dumps({"name": "Siblings", "snapmap-plus": {"format": 2, "salt": salt}}))
    for folder in ("entities", "decls/aibehavior/behaviors", "scripts"):
        (tmp_path / folder).mkdir(parents=True)
    for member, behavior in members.items():
        (tmp_path / "decls/aibehavior" / (behavior + ".decl")).write_text("{ edit = {} }")
        (tmp_path / "scripts" / (member + ".lua")).write_text(
            'api = 1\nlocal function event() end\nrequire("enemy").bind("' + member + '", ' +
            '{spawn=event, think=event, damage=event, death=event, remove=event, pain=event, projectile=event, frame=event})')

    def check():
        for member, behavior in members.items():
            (tmp_path / "entities" / (member + ".decl")).write_text(
                '{ inherit = "ai/default"; edit = { aiEditable = { behaviors = { decl = "decls/aibehavior/' +
                behavior + '"; } } } }')
        decls, _, _ = emitted_from_mod(tmp_path)
        rows = []
        for member, behavior in members.items():
            report = {"salt": salt, "names": {"entitydef": f"mods/{salt}/{member}"}}
            T.behavior_host(rows, decls, report, behavior, tmp_path, product)
        return rows

    assert all(row["ok"] for row in check())
    members["second"] = members["first"]
    for row in check():
        assert not row["ok"] and row["native"]["named"] and not row["native"]["direct"]
