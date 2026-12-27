"""The Tyrant's aim graph (fkGraph and trackingparms), the fx tag gate and the editor model's Gore kit: synthetic input
for every converter change, plus the real Eternal graph when the inventory is present."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mounts.sdk.doom2016.anim.editor import editor_md6def
from mounts.doom_eternal.eternal.rules.animation.md6def import gore_kit_surfaces, wound_gore_gaps
from mounts.doom_eternal.eternal.audit import aim, fxtags
from mounts.doom_eternal.eternal.audit.core import DictMod, Mod
from mounts.doom_eternal.eternal.rules import aim as A
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, Ctx, OutDecl, block, kv, q
from mounts.sdk.core.decl.decltext import norm, parse, walk
from mounts.doom_eternal.eternal.rules.effects.fxbuild import strip_ownerless_tags
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.sdk.core import paths as P
from mounts.sdk.core.checkout import local_input
from types import SimpleNamespace

# the Tyrant's inventory and recipe (general code names no demon; these tests are the Tyrant's)
DEFAULT_INVENTORY = P.inventory("tyrant")
TYRANT_RECIPE = P.REPO / "doomforge" / "demons" / "tyrant" / "emit.json"
NAMES = SimpleNamespace(tracking_prefix="trackingparms/tyrant/", turn_prefix="aiturnparms/tyrant/",
                        animweb="characters/monsters/tyrant", fkgraph="tyrant",
                        md6="characters/monsters/tyrant/base/tyrant.md6")

STOCK = Path("reference/snaphak_info/alldecls")

ETERNAL = '''{
\tedit = {
\t\tsubGraphs = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tclassName = "idDeclFKSubGraph";
\t\t\t\tobject = {
\t\t\t\t\tname = "aim";
\t\t\t\t\tnodes = {
\t\t\t\t\t\tnum = 4;
\t\t\t\t\t\titem[0] = { className = "idDeclFKNode"; object = { name = "spine"; position = { x = 16; y = 16; } root = true; } }
\t\t\t\t\t\titem[1] = { className = "idDeclFKNode"; object = { name = "arm"; recompose = true; } }
\t\t\t\t\t\titem[2] = { className = "idDeclFKNode"; object = { name = "hand"; weight = 0; } }
\t\t\t\t\t\titem[3] = { className = "idDeclFKNode"; object = { name = "gun"; weight = 0; } }
\t\t\t\t\t}
\t\t\t\t\teffectors = {
\t\t\t\t\t\tnum = 4;
\t\t\t\t\t\titem[0] = { name = "orientation_aim"; tagName = "orientation_aim"; chainParentJoint = "origin"; poseReferenceAnim = "combat/idle"; effectorType = "FKEFFECTOR_ORIENTATION"; }
\t\t\t\t\t\titem[1] = { name = "focus_aim"; tagName = "muzzlereference"; chainParentJoint = "origin"; endJoint = "spine"; poseReferenceAnim = "combat/idle"; poseFrame = 0; }
\t\t\t\t\t\titem[2] = { name = "focus_aim_precise"; tagName = "rocket"; chainParentJoint = "gun"; parentInheritType = "FKINHERIT_ANIM_AND_FK"; trackingParmsName = "precise"; DANGER_perfectTracking = true; }
\t\t\t\t\t\titem[3] = { name = "focus_aim_idle"; tagName = "rocket"; chainParentJoint = "gun"; parentInheritType = "FKINHERIT_ANIM_AND_FK"; trackingParmsName = "idle"; }
\t\t\t\t\t}
\t\t\t\t\twebNodeMappings = {
\t\t\t\t\t\tnum = 1;
\t\t\t\t\t\titem[0] = { webPath = "animweb/characters/monsters/tyrant/rocket_combat/idle"; effectorName = "focus_aim_idle"; autoClear = false; }
\t\t\t\t\t}
\t\t\t\t\ttrackingParms = {
\t\t\t\t\t\tnum = 2;
\t\t\t\t\t\titem[0] = { parms = { rate = { value = 300; } acceleration = { value = 720; } deceleration = { value = 720; } minRateInDecel = { value = 5; } }
\t\t\t\t\t\t\ttrackerRange = { minYaw = { value = -45; } maxYaw = { value = 45; } minPitch = { value = -45; } maxPitch = { value = 30; } } name = "default"; }
\t\t\t\t\t\titem[1] = { parms = { rate = { value = 600; } acceleration = { value = 2000; } deceleration = { value = 720; } minRateInDecel = { value = 5; } }
\t\t\t\t\t\t\ttrackerRange = { minYaw = { value = -70; } maxYaw = { value = 120; } minPitch = { value = -45; } maxPitch = { value = 30; } turnYaw = { minRange = -30; maxRange = 70; } } name = "idle"; }
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tclassName = "idDeclFKSubGraph";
\t\t\t\tobject = {
\t\t\t\t\tname = "look";
\t\t\t\t\tnodes = { num = 1; item[0] = { className = "idDeclFKNode"; object = { name = "neck"; root = true; } } }
\t\t\t\t\teffectors = { num = 1; item[0] = { name = "focus_look"; tagName = "focus_look"; chainParentJoint = "neck"; } }
\t\t\t\t\ttrackingParms = { num = 1; item[0] = { parms = { rate = { value = 1000; } } trackerRange = { minYaw = { value = -100; } maxYaw = { value = 80; } minPitch = { value = -45; } maxPitch = { value = 30; } } } }
\t\t\t\t}
\t\t\t}
\t\t}
\t\tlinks = {
\t\t\tnum = 3;
\t\t\titem[0] = { className = "idDeclFKLink"; object = { name = "a"; startNode = "spine"; endNode = "arm"; } }
\t\t\titem[1] = { className = "idDeclFKLink"; object = { name = "b"; startNode = "arm"; endNode = "hand"; } }
\t\t\titem[2] = { className = "idDeclFKLink"; object = { name = "c"; startNode = "hand"; endNode = "gun"; } }
\t\t}
\t}
}
'''
# the skeleton: the gun joint hangs off the arm beside the hand, as the gun joint of the Tyrant off its lower arm
PARENTS = {"spine": None, "arm": "spine", "hand": "arm", "gun": "arm", "neck": "spine"}
MD6 = '''{
\tevents {
\t\tanim "a.md6anim" {
\t\t\tevent "ae_setOverrideFocusTagName" {
\t\t\t\tframe 20
\t\t\t\trow 0
\t\t\t\tlocked 0
\t\t\t\taiFoci_t AIFOCI_AIM
\t\t\t\tstring "focus_aim_precise"
\t\t\t}
\t\t\tevent "ae_setOverrideTrackingParms" {
\t\t\t\tframe 20
\t\t\t\trow 1
\t\t\t\tlocked 0
\t\t\t\taiFoci_t AIFOCI_AIM
\t\t\t\tstring "precise"
\t\t\t}
\t\t}
\t}
}
'''


@pytest.fixture(scope="module")
def converted():
    return A.convert(parse(ETERNAL), MD6, names=NAMES, joint_parent=PARENTS.get)


# ---------------------------------------------------------------- the converter
def test_effector_rules_and_dropped_fields_are_listed(converted):
    eff = {e["name"]: e for e in converted["effectors"]}
    # FK only: animation to origin, FK to the Eternal chain parent (stock hellknight focus_look: anim origin, chain spine3)
    assert (eff["focus_aim"]["animParentJoint"], eff["focus_aim"]["chainParentJoint"]) == ("origin", "origin")
    assert eff["focus_aim"]["tagName"] == "muzzlereference" and eff["focus_aim"]["effectorType"] == "FKEFFECTOR_FOCUS"
    assert eff["orientation_aim"]["effectorType"] == "FKEFFECTOR_ORIENTATION"
    # an ANIM_AND_FK effector of Eternal on a chain joint rides the chain in 2016 too (both parents that joint,
    # as the muzzlereference effector of the stock soldier): it keeps its own tag, the _info copy of the weapon tag
    assert (eff["focus_aim_precise"]["animParentJoint"], eff["focus_aim_precise"]["chainParentJoint"]) == ("gun", "gun")
    assert eff["focus_aim_precise"]["tagName"] == "focus_aim_precise"
    assert any(r["where"] == "aim/focus_aim_precise" and r["field"] == "rides" for r in converted["rows"])
    assert not any(r["where"] == "aim/focus_aim_precise" and r["field"] == "anchor" for r in converted["rows"])
    # the engine's muzzle-reference aim asks for an effector of this name; it is there, on the body anchor
    assert eff["muzzlereference"]["tagName"] == "focus_aim" and eff["muzzlereference"]["chainParentJoint"] == "origin"
    assert set(converted["tags_needed"]) >= {"focus_aim_precise", "focus_aim_idle", "muzzlereference", "orientation_aim"}
    # a stock effector always names a pose reference; Eternal's missing ones take the sub graph's
    assert eff["focus_aim_precise"]["poseReferenceAnim"] == "combat/idle"
    dropped = {(d["where"], d["field"]) for d in converted["dropped"]}
    assert ("aim/focus_aim", "endJoint") in dropped and ("aim/focus_aim", "poseFrame") in dropped
    assert ("aim/focus_aim_precise", "DANGER_perfectTracking") in dropped
    assert ("aim/focus_aim_precise", "trackingParmsName") in dropped
    assert ("aim/arm", "recompose") in dropped
    assert any(f == "autoClear" for (_w, f) in dropped)
    assert ("trackingParms aim:idle", "trackerRange.turnYaw") in dropped
    assert converted["web_paths"] == [PREFIX + "characters/monsters/tyrant/rocket_combat/idle"]


def test_fkgraph_text_has_the_stock_layout_and_parses(converted):
    text = converted["fkgraph"]
    root = parse(text)
    stock = parse(local_input(STOCK / "fkgraph/hellknight.decl").read_text(encoding="utf-8"))

    def shapes(tree):
        out = set()
        for path, node in walk(tree):
            if node.is_block:
                continue
            p = [norm(k) for k in path]
            if "links" in p:                      # a link block is keyed by its start node's name
                p[p.index("links") + 1] = "<start>"
            out.add(tuple(p))
        return out

    got, want = shapes(root), shapes(stock)
    # every key path the stock pair writes for the sub graph, node, link and effector appears in ours
    for path in want:
        joined = ".".join(path)
        if ".webNodeMappings." in joined:
            continue
        assert path in got, joined
    assert text.count("subGraph = {") == 2 and text.count("node = {") == 4
    # the links of Eternal are one list at the top of the decl: each goes into its sub graph, keyed by its start
    # node, and the hand (not on the skeleton path to the gun joint) is left out with its neighbours linked
    assert re.findall(r'startNode = "([^"]+)";\s*endNode = "([^"]+)"', text) == [("spine", "arm"), ("arm", "gun")]
    assert '"hand"' not in text
    # an effector carries exactly the six reflected 2016 fields
    block_text = text[text.index("effectors = {"):text.index("webNodeMappings")]
    fields = set(re.findall(r"^\t+(\w+) = ", block_text, re.M)) - {"num"}
    assert fields <= set(A.EFFECTOR_FIELDS) | {"item"}
    for gone in ("endJoint", "poseFrame", "parentInheritType", "trackingParmsName", "recompose", "autoClear", "turnYaw"):
        assert gone not in text
    assert text.count("absoluteConstraints_modelSpace_min") == 4          # one per node, all zero like stock
    # the arm node's weight is Eternal's default (1), the gun's explicit 0
    assert re.search(r'name = "arm";.*?weight = 1;', text, re.S) and re.search(r'name = "gun";.*?weight = 0;', text, re.S)


def test_the_chain_is_the_linked_run_on_the_skeleton_path(converted):
    assert converted["nodes"] == {"aim": ["spine", "arm", "gun"], "look": ["neck"]}
    assert ("aim/hand", "node") in {(d["where"], d["field"]) for d in converted["dropped"]}
    g = A.read_graph(parse(ETERNAL))["graphs"][0]
    assert [(l["start"], l["end"]) for l in g["links"]] == [("spine", "arm"), ("arm", "hand"), ("hand", "gun")]
    assert A.chain_order(g) == ["spine", "arm", "hand", "gun"]
    # without a skeleton the linked run is kept whole
    assert A.skeleton_path(g, None) == (["spine", "arm", "hand", "gun"], [])
    assert A.skeleton_path(g, PARENTS.get) == (["spine", "arm", "gun"], ["hand"])
    mixed = A.read_graph(parse(ETERNAL.replace('"spine"', '"Spine"').replace('"gun"', '"Gun"')))["graphs"][0]
    assert A.skeleton_path(mixed, PARENTS.get) == (["Spine", "arm", "Gun"], ["hand"])
    # a sub graph with no link at all is its root alone (what 2016 makes of it)
    assert A.skeleton_path({**g, "links": []}, PARENTS.get) == (["spine"], ["arm", "hand", "gun"])
    # links written inside a sub graph are read too
    inner = ETERNAL.replace("\t\tlinks = {", "\t\tnolinks = {").replace(
        "\t\t\t\t\ttrackingParms = {\n\t\t\t\t\t\tnum = 2;",
        "\t\t\t\t\tlinks = { num = 1; item[0] = { className = \"idDeclFKLink\"; object = { name = \"a\"; "
        "startNode = \"spine\"; endNode = \"arm\"; } } }\n\t\t\t\t\ttrackingParms = {\n\t\t\t\t\t\tnum = 2;")
    assert [(l["start"], l["end"]) for l in A.read_graph(parse(inner))["graphs"][0]["links"]] == [("spine", "arm")]


def test_trackingparms_texts_are_stock_form_and_keep_eternal_numbers(converted):
    t = converted["trackingparms"]
    assert set(t) == {"trackingparms/tyrant/aim_default", "trackingparms/tyrant/aim_idle", "trackingparms/tyrant/look_default"}
    stock = parse(local_input(STOCK / "trackingparms/trackingparms/aim_default.decl").read_text(encoding="utf-8"))
    stock_paths = {tuple(norm(k) for k in p) for p, n in walk(stock) if not n.is_block}
    for text in t.values():
        paths = {tuple(norm(k) for k in p) for p, n in walk(parse(text)) if not n.is_block}
        assert paths == stock_paths
    idle = parse(t["trackingparms/tyrant/aim_idle"])
    assert idle.scalar("edit", "parms", "item[0]", "rate", "value") == "600"
    assert idle.scalar("edit", "parms", "item[0]", "deceleration", "value") == "720"       # degrees both, no scaling
    assert idle.scalar("edit", "trackerRange", "maxYaw", "value") == "120"
    assert idle.scalar("edit", "default_focusTag") == '"focus_aim_idle"'                  # the effector Eternal binds it to
    assert [e["name"] for e in converted["tracking_entries"] if "aim" in e] == ["default", "idle"]
    assert converted["override"]["ae_setOverrideTrackingParms"] == ["precise"]
    assert converted["override"]["ae_setOverrideFocusTagName"] == ["focus_aim_precise"]


def test_fk_nodes_links_and_both_effector_parents_use_the_rigs_exact_spelling():
    from mounts.doom_eternal.eternal.audit.tags import fk_joints

    rig = {"Spine": None, "ARM": "Spine", "hand": "ARM", "Gun": "ARM", "neck": "Spine"}
    converted = A.convert(parse(ETERNAL), MD6, names=NAMES, rig=rig)
    graph = aim.read_emitted(converted["fkgraph"])["graphs"][0]
    assert [node["name"] for node in graph["nodes"]] == ["Spine", "ARM", "Gun"]
    assert [(link["start"], link["end"]) for link in graph["links"]] == [("Spine", "ARM"), ("ARM", "Gun")]
    precise = next(e for e in graph["effectors"] if e["name"] == "focus_aim_precise")
    assert precise["animParentJoint"] == precise["chainParentJoint"] == "Gun"
    assert set(fk_joints(ETERNAL)) == {"arm", "gun", "hand", "neck", "spine"}


def test_default_look_hangs_above_the_neck_even_when_the_source_uses_its_tip():
    source = ETERNAL.replace(
        'nodes = { num = 1; item[0] = { className = "idDeclFKNode"; object = { name = "neck"; root = true; } } }',
        'nodes = { num = 2; item[0] = { className = "idDeclFKNode"; object = { name = "neck"; root = true; } } '
        'item[1] = { className = "idDeclFKNode"; object = { name = "head"; } } }',
    ).replace('chainParentJoint = "neck"', 'chainParentJoint = "head"')
    source = source.replace('num = 3;\n\t\t\titem[0] = { className = "idDeclFKLink"',
                            'num = 4;\n\t\t\titem[0] = { className = "idDeclFKLink"')
    source = source.replace('endNode = "gun"; } }', 'endNode = "gun"; } }\n'
                            'item[3] = { className = "idDeclFKLink"; object = { '
                            'name = "d"; startNode = "neck"; endNode = "head"; } }')
    result = A.convert(parse(source), MD6, names=NAMES, joint_parent={**PARENTS, "head": "neck"}.get)
    assert result["nodes"]["look"] == ["neck", "head"]
    eff = {e["name"]: e for e in result["effectors"]}
    assert eff["focus_look"]["chainParentJoint"] == "spine"
    assert eff["focus_aim_precise"]["chainParentJoint"] == "gun"


def test_turn_parms_allow_turns_to_focus(converted):
    for text in converted["turnparms"].values():
        n = parse(text)
        assert n.scalar("edit", "allowTurns") == "true" and n.scalar("edit", "turnToFocus") == "true"
    assert parse(converted["turnparms"]["aiturnparms/tyrant/combat_idle"]).scalar("edit", "turnDelay") == "0"


def test_the_real_eternal_graph_converts_with_every_override_name_an_effector():
    if not DEFAULT_INVENTORY.is_file():
        pytest.skip("needs the TY1 inventory")
    src = EternalDecls(DEFAULT_INVENTORY)
    md6 = src.text("md6def", "md6def/" + NAMES.md6)
    parents = A.skeleton_parents(src, A.mesh_skeleton(src, md6))
    r = A.convert(src.tree("fkgraph", "tyrant"), md6, names=NAMES, joint_parent=parents.get)
    names = {e["name"] for e in r["effectors"]}
    # the arm chain from the first spine joint to the gun joint, the hand (a sibling of the gun joint) left out
    assert r["nodes"]["aim"] == ["spine_part01_md", "spine_part02_md", "spine_part03_md", "spine_part04_md",
                                 "arm_clavicle_lf", "arm_upper_lf", "arm_lower_lf", "gunmain_part02_lf"]
    assert r["nodes"]["look"] == ["neck_part01_md", "neck_part02_md", "neck_part03_md", "head_part01_md"]
    assert len(re.findall(r"startNode = ", r["fkgraph"])) == 10
    eff = {e["name"]: e for e in r["effectors"]}
    for name in ("focus_aim_precise", "focus_aim_walking", "focus_aim_idle"):
        assert (eff[name]["tagName"], eff[name]["animParentJoint"], eff[name]["chainParentJoint"]) == (
            name, "gunmain_part02_lf", "gunmain_part02_lf")
    assert (eff["focus_aim"]["tagName"], eff["focus_aim"]["animParentJoint"]) == ("focus_aim", "origin")
    used = set(r["override"]["ae_setOverrideFocusTagName"]) | set(r["override"]["ae_setOverrideOrientationTagName"])
    assert {"focus_aim", "focus_aim_precise", "focus_look_precise"} <= used
    assert used <= names                                   # one effector per name an override event uses
    assert {"orientation_aim", "focus_aim", "orientation_look", "focus_look"} <= names
    assert set(r["override"]["ae_setOverrideTrackingParms"]) == {"precise"}
    assert {e["name"] for e in r["tracking_entries"] if "aim" in e} >= {"default", "precise"}
    assert len(r["nodes"]["aim"]) == 8 and len(r["nodes"]["look"]) == 4


# ---------------------------------------------------------------- the audit section
def test_audit_aim_rows_report_dropped_fields_and_missing_tags(converted):
    md6 = ('{\n\tprops {\n\t\tprop "_info" {\n' + "".join(
        f'\t\t\ttag "{t}" {{\n\t\t\t\ttrans ( 0 0 0 )\n\t\t\t\trot ( 0 0 0 1 )\n\t\t\t\tparent "origin"\n\t\t\t}}\n'
        for t in ("orientation_aim", "muzzlereference", "focus_aim_precise", "focus_look")) + "\t\t}\n\t}\n}\n")
    decls = {("fkgraph", "mods/abcd/tyrant"): converted["fkgraph"].replace("{{salt}}", "abcd"),
             ("trackingparms", "mods/abcd/trackingparms/tyrant/aim_default"): converted["trackingparms"]["trackingparms/tyrant/aim_default"],
             ("trackingparms", "mods/abcd/trackingparms/tyrant/aim_idle"): converted["trackingparms"]["trackingparms/tyrant/aim_idle"],
             ("trackingparms", "mods/abcd/trackingparms/tyrant/look_default"): converted["trackingparms"]["trackingparms/tyrant/look_default"]}
    out = aim.audit_aim(ETERNAL, {"ae_setOverrideFocusTagName": ["focus_aim_precise", "ghost"]}, DictMod(decls), md6, None,
                        'fkGraph = "mods/abcd/tyrant"\ntrackingParmsList = {', "turnParms = {\nfocusTrackBehavior = {")
    rows = {r["id"]: r for r in out["rows"]}
    assert rows["effector aim/focus_aim"]["status"] == "changed"
    assert "endJoint" in rows["effector aim/focus_aim"]["fields_dropped"]
    assert rows["effector aim/orientation_aim"]["status"] == "same"
    assert rows["node aim/arm"]["fields_dropped"] == ["recompose"]
    # focus_aim_idle has no _info tag in this synthetic md6Def: the check says so
    assert any(c["where"] == "missing" for c in rows["effector aim/focus_aim_idle"]["emitted_checks"])
    assert rows["trackingparms aim:idle"]["fields_dropped"] == ["trackerRange.turnYaw"]
    assert rows["override name focus_aim_precise"]["status"] == "same"          # an effector and an _info tag
    assert rows["override name ghost"]["status"] == "dropped"                   # neither: the engine would warn
    assert rows["binding entity fkGraph"]["status"] == "added" and rows["binding behaviour turnParms"]["status"] == "added"


# ---------------------------------------------------------------- the fx tag gate
def _md6(tags_by_prop: dict[str, list[str]], events: str = "") -> str:
    props = ""
    for prop, tags in tags_by_prop.items():
        props += f'\t\tprop "{prop}" {{\n' + "".join(
            f'\t\t\ttag "{t}" {{\n\t\t\t\ttrans ( 0 0 0 )\n\t\t\t\trot ( 0 0 0 1 )\n\t\t\t\tparent "origin"\n\t\t\t}}\n' for t in tags) + "\t\t}\n"
    return "{\n\tevents {\n" + events + "\t}\n\tprops {\n" + props + "\t}\n}\n"


def _fx(item: str, tag: str, start: str) -> str:
    return ('{\n\tedit = {\n\t\teditEvents = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n\t\t\t\tname = "%s";\n\t\t\t\ttype = "FX_PARTICLE";\n'
            '\t\t\t\ttagNames = {\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = "%s";\n\t\t\t\t}\n'
            '\t\t\t\tstartCondition = {\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = "%s";\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n') % (item, tag, start)


ENTITY = ('{\n\tinherit = "ai/default";\n\tedit = {\n\t\trenderModelInfo = {\n\t\t\tmodel = "mods/abcd/m/demon.md6";\n\t\t}\n'
          '\t\tfxDecl = "mods/abcd/fx/demon";\n\t}\n}\n')


def _mod(info_tags, fx_tag="fx_chest", start="FX_PLASMA_STUN", extra=None, md6_extra="") -> DictMod:
    d = {("entitydef", "mods/abcd/ai/demon"): ENTITY,
         ("md6def", "mods/abcd/m/demon.md6"): _md6({"_info": info_tags}, md6_extra),
         ("fx", "mods/abcd/fx/demon"): _fx("chest_light", fx_tag, start)}
    d.update(extra or {})
    return DictMod(d)


def test_fx_tag_gate_passes_when_the_info_tag_exists_and_fails_when_not():
    assert fxtags.failures(_mod(["fx_chest"])) == []
    bad = fxtags.failures(_mod(["fx_head"]))
    assert [(r["fx"], r["item"], r["tag"], r["kind"]) for r in bad] == [("mods/abcd/fx/demon", "chest_light", "fx_chest", "ai")]
    assert "origin" in bad[0]["why"]


def test_fx_tag_gate_reads_only_the_info_prop():
    # a tag in a weapon attachment prop (Eternal's `rocket`) is not found by an fx item
    m = DictMod({("entitydef", "mods/abcd/ai/demon"): ENTITY,
                 ("md6def", "mods/abcd/m/demon.md6"): _md6({"_info": ["a"], "mods/abcd/w.md6": ["fx_chest"]}),
                 ("fx", "mods/abcd/fx/demon"): _fx("chest_light", "fx_chest", "FX_PLASMA_STUN")})
    assert len(fxtags.failures(m)) == 1


def test_fx_tag_gate_checks_an_item_only_where_something_can_start_it():
    ev = '\t\tanim "x.md6anim" {\n\t\t\tevent "ae_startFX" {\n\t\t\t\tfxCondition_t FX_CINEMATIC_3\n\t\t\t}\n\t\t}\n'
    # event-driven condition nothing raises on this owner: inert, not checked
    assert fxtags.failures(_mod([], start="FX_CINEMATIC_3")) == []
    # the owner's own animation event raises it: checked
    assert len(fxtags.failures(_mod([], start="FX_CINEMATIC_3", md6_extra=ev))) == 1
    # the script starts it: checked
    assert len(fxtags.failures(_mod([], start="FX_CINEMATIC_9"), {"FX_CINEMATIC_9"})) == 1
    # a weapon condition on an AI is not raised by the engine there
    assert fxtags.failures(_mod([], start="FX_WEAPON_START_FIRE")) == []


def test_script_start_on_actor_preserves_real_helper_frame_checks():
    from types import SimpleNamespace
    import pytest

    emitter = SimpleNamespace(recipe={"fx_script_raised": ["FX_CINEMATIC_9"],
                                      "fx_script_starts": {"FX_NEW": "FX_CINEMATIC_9"},
                                      "entity": {"entitydef": "ai/demon"}},
                              names=SimpleNamespace(salted=lambda name: "mods/abcd/" + name))
    starts = fxtags.script_starts(emitter)
    cut = ENTITY.replace('inherit = "ai/default"', 'class = "idGoreEntity"').replace('m/demon', 'm/cut')
    helpers = {("entitydef", "mods/abcd/cut"): cut, ("md6def", "mods/abcd/m/cut.md6"): _md6({"_info": []})}
    actor = _mod(["fx_chest"], start="FX_CINEMATIC_9", extra=helpers)
    assert fxtags.failures(actor, **starts) == []
    assert [r["kind"] for r in fxtags.failures(actor, starts["script_raised"])] == ["gore"]
    missing = _mod([], start="FX_CINEMATIC_9", extra=helpers)
    assert [r["kind"] for r in fxtags.failures(missing, **starts)] == ["ai"]
    with pytest.raises(ValueError, match="absent on its actor"):
        fxtags.failures(_mod(["fx_chest"], start="FX_CINEMATIC_8", extra=helpers), **starts)
    ev = '\t\tanim "cut.md6anim" {\n\t\t\tevent "ae_startFX" {\n\t\t\t\tfxCondition_t FX_CINEMATIC_9\n\t\t\t}\n\t\t}\n'
    helpers["md6def", "mods/abcd/m/cut.md6"] = _md6({"_info": []}, ev)
    actor = _mod(["fx_chest"], start="FX_CINEMATIC_9", extra=helpers)
    assert [r["kind"] for r in fxtags.failures(actor, **starts)] == ["gore"]


def test_fx_tag_gate_weapon_projectile_and_inherited_owner():
    weapon = {("weapon", "mods/abcd/w/gun"): '{\n\tedit = {\n\t\tthirdPersonMD6 = "mods/abcd/m/gun.md6";\n\t\tweaponFX = "mods/abcd/fx/gun";\n\t}\n}\n',
              ("fx", "mods/abcd/fx/gun"): _fx("flash", "muzzle_3rd", "FX_WEAPON_START_FIRE"),
              ("md6def", "mods/abcd/m/gun.md6"): _md6({"_info": ["muzzle"]})}
    bad = fxtags.failures(DictMod(weapon))
    assert [(r["tag"], r["kind"]) for r in bad] == [("muzzle_3rd", "weapon")]
    weapon[("md6def", "mods/abcd/m/gun.md6")] = _md6({"_info": ["muzzle", "muzzle_3rd"]})
    assert fxtags.failures(DictMod(weapon)) == []
    # a projectile's fx runs on its entity, whose model an inherited entityDef supplies
    proj = {("projectile", "mods/abcd/p/rocket"): '{\n\tedit = {\n\t\tfxDecl = "mods/abcd/fx/trail";\n\t\tnotHitscanInfo = {\n\t\t\tentityDef = "mods/abcd/pe/rocket2";\n\t\t}\n\t}\n}\n',
            ("entitydef", "mods/abcd/pe/rocket2"): '{\n\tinherit = "mods/abcd/pe/rocket";\n\tedit = {\n\t}\n}\n',
            ("entitydef", "mods/abcd/pe/rocket"): '{\n\tedit = {\n\t\trenderModelInfo = {\n\t\t\tmodel = "mods/abcd/m/rocket.md6";\n\t\t}\n\t}\n}\n',
            ("md6def", "mods/abcd/m/rocket.md6"): _md6({"_info": ["exhaust"]}),
            ("fx", "mods/abcd/fx/trail"): _fx("trail", "exhaust", "FX_PROJECTILE_TRAIL")}
    assert fxtags.failures(DictMod(proj)) == []
    proj[("md6def", "mods/abcd/m/rocket.md6")] = _md6({"_info": ["other"]})
    assert [(r["tag"], r["kind"]) for r in fxtags.failures(DictMod(proj))] == [("exhaust", "projectile")]


def test_projectile_fx_tags_require_an_explicitly_empty_model_to_drop():
    for model, remove in (('model = "";', True), ('model = "body.md6";', False), ("", False)):
        ctx = Ctx(None, None, None, set())
        effect = parse(_fx("ribbon", "edge", "FX_PROJECTILE_LAUNCH"))
        ctx.add(OutDecl("fx", "trail", effect, []))
        proj = parse('{ edit = { fxDecl = "%strail"; notHitscanInfo = { entityDef = "%sbody"; } } }'
                     % (PREFIX, PREFIX))
        ctx.add(OutDecl("projectile", "shot", proj, []))
        body = parse('{ edit = { renderModelInfo = { %s } } }' % model)
        ctx.add(OutDecl("entityDef", "body", body, []))
        assert strip_ownerless_tags(ctx) == (["trail"] if remove else [])
        assert (effect.find("edit", "editEvents", "item[0]", "tagNames") is None) == remove


def test_strip_ownerless_tags_drops_tags_only_for_model_less_effect_emitters():
    ctx = Ctx(None, None, None, set())
    fx_text = parse(_fx("decal", "orientation_aim", "FX_CINEMATIC_1"))
    ctx.add(OutDecl("fx", "character/x/impact", fx_text, []))
    ctx.add(OutDecl("entityDef", "ai/impact", parse('{\n\tinherit = "func/fx";\n\tedit = {\n\t\tfxDecl = "%scharacter/x/impact";\n\t}\n}\n' % PREFIX), []))
    other = parse(_fx("keep", "fx_chest", "FX_PLASMA_STUN"))
    ctx.add(OutDecl("fx", "character/x/demon", other, []))
    ctx.add(OutDecl("entityDef", "ai/demon", parse(ENTITY.replace("mods/abcd/", PREFIX)), []))
    changed = strip_ownerless_tags(ctx)
    assert changed == ["character/x/impact"]
    assert fx_text.find("edit", "editEvents", "item[0]", "tagNames") is None
    assert other.find("edit", "editEvents", "item[0]", "tagNames") is not None
    assert ctx.dropped and ctx.dropped[0]["value"] == "orientation_aim"


# ---------------------------------------------------------------- the editor model's Gore kit
KITS = ('meshKits {\n\t\tHeads 0 {\n\t\t}\n\t\tGear 0 {\n\t\t}\n\t\tGore 2 {\n\t\t\t"wound_a" = "wound_a"\n'
        '\t\t\t"wound_b" = "wound_b"\n\t\t}\n\t\tDoor 0 {\n\t\t}\n\t\tMelee_Highlight 0 {\n\t\t}\n\t}')


def test_editor_md6def_carries_all_five_kit_slots_in_the_stock_form():
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", KITS)
    assert "\n\tmeshKits {\n\t\tHeads 0 {" in text                 # one tab, like stock baron_snapeditor.md6
    root = parse_md6(text)
    slots = [c.head[0] for c in root.find("meshKits").children]
    assert slots == ["Heads", "Gear", "Gore", "Door", "Melee_Highlight"]
    assert text.index("eyeInfoCollection") < text.index("meshKits") < text.index("userChannelWeightGroupOverride")
    assert gore_kit_surfaces(text) == {"wound_a", "wound_b"}


def parse_md6(text):
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
    return parse_text(text)


def test_every_wound_surface_must_be_in_gore():
    surfaces = {"wound_a": "models/m/demon_wounds", "wound_b": "models/m/demon_wounds", "wound_c": "models/m/demon_wounds",
                "body": "models/m/demon_torso", "gun": "models/m/demon_gun"}
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", KITS)
    assert wound_gore_gaps(surfaces, text) == ["wound_c"]
    surfaces.pop("wound_c")
    assert wound_gore_gaps(surfaces, text) == []


@pytest.fixture
def tyrant_mod():
    folder = P.mods("tyrant")
    if not (folder / "mod.json").is_file():
        pytest.skip("needs the emitted Tyrant mod")
    return Mod(folder)


def test_the_emitted_tyrant_mesh_has_every_wound_surface_in_gore_of_both_md6defs(tyrant_mod):
    from mounts.sdk.doom2016.model import md6_codec as M

    base = tyrant_mod.ref("characters/monsters/tyrant/base/tyrant")
    mesh = tyrant_mod.view.path("generated/basemodel/md6/" + tyrant_mod.ref(
        "characters/monsters/tyrant/base/assets/mesh/tyrant.bmd6model"))
    assert mesh is not None
    parsed = M.parse_mesh(mesh.read_bytes())
    surfaces = {m.name.decode() if isinstance(m.name, bytes) else m.name:
                (m.material.decode() if isinstance(m.material, bytes) else m.material) for m in parsed.meshes}
    wounds = [s for s, mat in surfaces.items() if mat.endswith("_wounds")]
    assert wounds                                           # the wound layer exists
    for name in (base + ".md6", base + "_snapeditor.md6"):
        text = tyrant_mod.text_of("md6def", name)
        assert text and wound_gore_gaps(surfaces, text) == [], name
        assert set(wounds) <= gore_kit_surfaces(text)


# ---------------------------------------------------------------- engine tags per md6Def
def test_engine_tags_are_added_per_md6def_from_the_table():
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_engine_tags
    from mounts.doom_eternal.eternal.rules.animation.table import load_table
    DEFAULT_TABLE = P.REPO / "doomforge" / "demons" / "tyrant" / "animation.json"

    table = load_table(DEFAULT_TABLE)
    weapon = dict((n, how) for n, how in table["engine_tags_by_md6def"]["md6def/objects/weapons/ai/tyrant_rocket_base.md6"])
    assert weapon == {"muzzle_3rd": {"copy": "muzzle"}, "rocket": {"copy": "muzzle"}}
    assert dict(table["engine_tags"])["fx_chest"] == {"parent": "spine_part04_md"}
    assert dict(table["engine_tags"])["focus_aim_idle"] == {"copy": "rocket"}
    root = parse_text('{\n\tjointGroups {\n\t}\n\tprops {\n\t\tprop "_info" {\n\t\t\ttag "muzzle" {\n\t\t\t\ttrans ( 0 0 0 )\n'
                      '\t\t\t\trot ( 0 0 0 1 )\n\t\t\t\tparent "origin"\n\t\t\t}\n\t\t}\n\t}\n}\n')
    props, jg = root.find("props"), root.find("jointGroups")
    rep = add_engine_tags(props, jg, [list(x) for x in table["engine_tags_by_md6def"]["md6def/objects/weapons/ai/tyrant_rocket_base.md6"]])
    assert rep["added"] == ["muzzle_3rd", "rocket"] and rep["skipped"] == []
    names = [t.head[1].strip('"') for t in props.find("prop", "_info").all("tag")]
    assert names == ["muzzle", "muzzle_3rd", "rocket"]


def test_the_emitted_tyrant_md6defs_define_the_tags_their_fx_name(tyrant_mod):
    from mounts.doom_eternal.eternal.audit.tags import info_tags

    def tags(rel):
        text = tyrant_mod.text_of("md6def", tyrant_mod.ref(rel))
        assert text, rel
        return set(info_tags(text))

    t = tags("characters/monsters/tyrant/base/tyrant.md6")
    assert {"fx_chest", "arm_lower_chunk_lf_base", "focus_aim", "orientation_aim", "focus_look", "orientation_look",
            "muzzlereference", "focus_aim_precise", "focus_aim_walking", "focus_aim_idle", "focus_look_precise"} <= t
    assert {"muzzle_3rd", "rocket", "muzzle"} <= tags("objects/weapons/ai/tyrant_rocket_base.md6")
    assert "fx_ai_on_fire" in tags("characters/monsters/tyrant/gore/death/tyrant_gore.md6")


# ---------------------------------------------------------------- the audit follows a moved fx item
def test_audit_fx_finds_an_item_the_converter_moved_to_another_fx_decl():
    from mounts.doom_eternal.eternal.audit.core import DictSource, DictStock
    from mounts.doom_eternal.eternal.audit.fx import audit_fx

    def fx(*items):
        body = "".join('\t\t\titem[%d] = {\n\t\t\t\tname = "%s";\n\t\t\t\ttype = "FX_PARTICLE";\n\t\t\t}\n' % (i, n)
                       for i, n in enumerate(items))
        return '{\n\tedit = {\n\t\teditEvents = {\n\t\t\tnum = %d;\n%s\t\t}\n\t}\n}\n' % (len(items), body)

    src = DictSource({("fx", "character/t/gore"): fx("left_gun_smoke", "kept"), ("fx", "character/t/main"): fx("stomp")})
    mod = DictMod({("fx", "mods/abcd/character/t/gore"): fx("kept"),
                   ("fx", "mods/abcd/character/t/main"): fx("stomp", "left_gun_smoke")})
    out = audit_fx(src, mod, DictStock(fx_types={"FX_PARTICLE"}), set(), {}, {})
    rows = {r["id"]: r for r in out["rows"]}
    assert rows["character/t/gore:left_gun_smoke"]["status"] != "dropped"
    assert any("moved to fx mods/abcd/character/t/main" in n for n in rows["character/t/gore:left_gun_smoke"]["notes"])
    assert "character/t/main:left_gun_smoke" not in rows          # not an addition either


def test_split_wound_cells_join_their_source_kit():
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_duplicate_surface_names, empty_gore_kits

    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", KITS)
    surfaces = {s: "m/d_wounds" for s in ["wound_a@shoulder", "wound_b", "wound_b@neck+chest",
                                            "wound_b$1@waist@hip", "wound_base@arm"]}
    cells = {s for s in surfaces if "@" in s}
    new, added = add_duplicate_surface_names(text, surfaces, cut_cells=cells)
    assert set(added) == {"wound_a@shoulder", "wound_b@neck+chest", "wound_b$1@waist@hip"}
    assert '"wound_a" = "wound_a@shoulder"' in new
    assert '"wound_b" = "wound_b wound_b@neck+chest wound_b$1@waist@hip"' in new
    assert empty_gore_kits(new, surfaces) == []
    assert wound_gore_gaps(surfaces, new) == ["wound_base@arm"]
    assert add_duplicate_surface_names(new, surfaces, cut_cells=cells) == (new, [])


def test_duplicate_surface_names_join_the_kit_pair_that_names_them():
    """R-GW1: a repeated surface the mesh converter named <name>$<n> joins the pair that names <name>, as one
    space-separated value (DOOM 2016's own list form): the wound that shows the kit shows every piece."""
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_duplicate_surface_names
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", KITS)
    surfaces = {"wound_a": "m/d_wounds", "wound_b": "m/d_wounds", "wound_a$1": "m/d_wounds", "other$1": "m/d_wounds"}
    new, added = add_duplicate_surface_names(text, surfaces)
    assert added == ["wound_a$1"] and "Gore 2 {" in new
    assert '"wound_a" = "wound_a wound_a$1"' in new and '"wound_b" = "wound_b"' in new
    assert wound_gore_gaps({"wound_a$1": "m/d_wounds", "wound_a": "m/d_wounds", "wound_b": "m/d_wounds"}, new) == []
    assert add_duplicate_surface_names(new, surfaces) == (new, [])          # idempotent


def test_a_kit_whose_surface_was_only_split_names_the_pieces_and_drops_the_missing_name():
    """The pre-cut kill model's case (Eternal: two surfaces named abdomen_chunk_base, one wound flesh, one the cut's
    cap): the converter wrote abdomen_chunk_base$0 and $1 and no surface of the bare name. The pair must name both
    pieces and not the bare name, which 2016's parser would report as an unknown mesh (VK 0x1416da1e0)."""
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_duplicate_surface_names
    kits = KITS.replace('"wound_a" = "wound_a"', '"wound_a" = "wound_a"\n\t\t\t"chunk_base" = "chunk_base"').replace(
        "Gore 2 {", "Gore 3 {")
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", kits)
    surfaces = ["wound_a", "wound_b", "chunk_base$0", "chunk_base$1", "chunk_base$1@a_wound", "chunk_base_other$0",
                "body$0"]
    new, added = add_duplicate_surface_names(text, surfaces)
    assert '"chunk_base" = "chunk_base$0 chunk_base$1"' in new
    assert added == ["chunk_base$0", "chunk_base$1"]
    assert gore_kit_surfaces(new) == {"wound_a", "wound_b", "chunk_base$0", "chunk_base$1"}
    assert "Gore 3 {" in new                                                  # no pair added


def test_a_kit_pair_that_names_no_surface_is_found():
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_duplicate_surface_names, empty_gore_kits
    kits = KITS.replace('"wound_a" = "wound_a"', '"wound_a" = "wound_a"\n\t\t\t"chunk_base" = "chunk_base"')
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", kits)
    surfaces = ["wound_a", "wound_b", "chunk_base$0", "chunk_base$1"]
    assert empty_gore_kits(text, surfaces) == ["chunk_base"]
    assert empty_gore_kits(add_duplicate_surface_names(text, surfaces)[0], surfaces) == []
    assert empty_gore_kits(text, ["wound_a"]) == ["chunk_base", "wound_b"]


def test_every_gore_kit_pair_of_an_emitted_mod_names_a_surface_of_its_mesh():
    """Real data (skips without an emitted mod): every md6Def of every emitted demon, its Gore pairs against its own
    mesh's surfaces, as DOOM 2016's parser resolves them (R-GW1: a pair that named only a split surface drew no
    flesh in the pre-cut kill model's wounds)."""
    from mounts.doom_eternal.eternal.rules.animation.md6def import empty_gore_kits
    from mounts.sdk.doom2016.model import md6_codec as M
    checked = 0
    for demon in ("tyrant", "arachnotron"):
        root = P.mods(demon)
        report = root.with_name(demon + ".emit.json")
        if not report.is_file() or "gore_kit_empty" not in report.read_text(encoding="utf-8"):
            continue                                # no emit, or one older than the rule (R-GW1)
        for d in sorted(root.glob("meshes/**/*.md6.decl")):
            text = d.read_text(encoding="utf-8")
            mesh = re.search(r'\bmesh\s+"([^"]+)\.md6mesh"', text)
            if not mesh or "\n\t\tGore " not in text:
                continue
            model = root / (mesh.group(1) + ".bmd6model")
            if not model.is_file():
                continue
            names = [m.name.decode() if isinstance(m.name, bytes) else m.name
                     for m in M.parse_mesh(model.read_bytes()).meshes]
            assert empty_gore_kits(text, names) == [], d.relative_to(root).as_posix()
            checked += 1
    if not checked:
        pytest.skip("needs an emitted demon mod")


def test_gore_kit_surfaces_reads_a_space_separated_value_as_several_meshes():
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", KITS.replace('"wound_b" = "wound_b"', '"wound_b" = "b1 b2"'))
    assert gore_kit_surfaces(text) == {"wound_a", "b1", "b2"}


def test_prune_dropped_gore_kits_removes_body_kit_dropped_surfaces_and_updates_count():
    from mounts.doom_eternal.eternal.rules.animation.md6def import empty_gore_kits, prune_dropped_gore_kits

    kits = KITS.replace(
        '"wound_b" = "wound_b"',
        '"shield_meshes" = "shield_meshes"\n\t\t\t"mixed" = "keep_me shield_meshes$0"\n\t\t\t"Unibrow_sock" = ""',
    ).replace("Gore 2 {", "Gore 4 {")
    text = editor_md6def("md6/m.md6mesh", "a/b.md6anim", kits)
    pruned, removed = prune_dropped_gore_kits(text, {"shield_meshes"})
    assert removed == ["mixed:shield_meshes$0", "shield_meshes:shield_meshes"]
    assert "\n\t\tGore 3 {" in pruned
    assert '"shield_meshes"' not in pruned
    assert '"mixed" = "keep_me"' in pruned
    assert '"Unibrow_sock" = ""' in pruned
    assert prune_dropped_gore_kits(pruned, {"shield_meshes"}) == (pruned, [])
    # Non-dropped missing meshes remain caught by empty_gore_kits
    assert empty_gore_kits(pruned, ["wound_a"]) == ["mixed"]
