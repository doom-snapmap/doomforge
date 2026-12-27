"""The focus check (doomforge.doom2016.checks.tracking) and the aim rule's servo base (rules/aim.py TRACKING_BASE):
a look tracker without 2016's servo floor flooded "has an NaN focus point!" live (R-TG1)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.checks import tracking as TR
from mounts.doom_eternal.eternal.rules import aim as AIM

sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
from mounts.sdk.core.checkout import local_input  # noqa: E402

REF = local_input("reference/snaphak_info/alldecls") / "trackingparms"


def tracking(floor="5", rate="720", tag="focus_look"):
    return ("{\n\tedit = {\n\t\tparms = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n"
            f"\t\t\t\trate = {{\n\t\t\t\t\tvalue = {rate};\n\t\t\t\t}}\n"
            + (f"\t\t\t\tminRateInDecel = {{\n\t\t\t\t\tvalue = {floor};\n\t\t\t\t}}\n" if floor is not None else "")
            + "\t\t\t\tacceleration = {\n\t\t\t\t\tvalue = 720;\n\t\t\t\t}\n"
            "\t\t\t\tdeceleration = {\n\t\t\t\t\tvalue = 720;\n\t\t\t\t}\n\t\t\t}\n\t\t}\n"
            f"\t\tdefault_focusTag = \"{tag}\";\n\t}}\n}}\n")


def test_a_look_tracker_with_no_floor_is_found_and_one_with_the_base_floor_passes():
    rows = TR.check({("trackingparms", "trackingparms/arachnotron/look_look"): tracking("0"),
                     ("trackingparms", "trackingparms/arachnotron/look_none"): tracking(None),
                     ("trackingparms", "trackingparms/tyrant/look_default"): tracking("5")})
    assert {(r["decl"], r["rule"]) for r in rows} == {("trackingparms/arachnotron/look_look", "look floor"),
                                                     ("trackingparms/arachnotron/look_none", "look floor")}


def test_an_aim_floor_of_0_is_stock_and_a_zero_rate_is_not():
    rows = TR.check({("trackingparms", "trackingparms/revenant/aim_default"): tracking("0", tag="focus_aim"),
                     ("trackingparms", "trackingparms/x/aim_bad"): tracking("5", rate="0", tag="focus_aim")})
    assert [(r["decl"], r["field"]) for r in rows] == [("trackingparms/x/aim_bad", "rate")]


@pytest.mark.skipif(not REF.is_dir(), reason="the reference decls are not in this checkout")
def test_every_stock_tracking_decl_passes():
    decls = {("trackingparms", p.relative_to(REF).as_posix()[:-5]): p.read_text(encoding="utf-8")
             for p in REF.rglob("*.decl")}
    assert decls and TR.check(decls) == []


def test_an_omitted_servo_value_takes_the_base_decls_never_0():
    fk = parse("""{
\tedit = {
\t\tsubGraphs = {
\t\t\tnum = 2;
\t\t\titem[0] = { object = { name = "aim"; trackingParms = { num = 1; item[0] = { name = "default";
\t\t\t\tparms = { rate = { value = 600; } acceleration = { value = 2000; } deceleration = { value = 2000; } } } } } }
\t\t\titem[1] = { object = { name = "look"; trackingParms = { num = 1; item[0] = { name = "default";
\t\t\t\tparms = { rate = { value = 720; } } } } } }
\t\t}
\t}
}""")
    g = {x["name"]: x for x in AIM.read_graph(fk)["graphs"]}
    aim, look = g["aim"]["parms"][0], g["look"]["parms"][0]
    assert aim["minRateInDecel"] == "5" and aim["omitted"] == ["minRateInDecel"]
    assert look["minRateInDecel"] == "5" and look["acceleration"] == "720" and look["deceleration"] == "720"
    assert "0" not in (aim["minRateInDecel"], look["minRateInDecel"])
    text = AIM.tracking_text(look, "focus_look", "orientation_look", look=True)
    assert TR.check({("trackingparms", "trackingparms/x/look_default"): text}) == []


def fk(effector_chain, nodes=("head",), ends=()):
    eff = ("\t\t\t\t\t\titem[0] = {\n\t\t\t\t\t\t\tname = \"focus_look\";\n\t\t\t\t\t\t\ttagName = \"focus_look\";\n"
           f"\t\t\t\t\t\t\tanimParentJoint = \"origin\";\n\t\t\t\t\t\t\tchainParentJoint = \"{effector_chain}\";\n"
           "\t\t\t\t\t\t\tposeReferenceAnim = \"\";\n\t\t\t\t\t\t\teffectorType = \"FKEFFECTOR_FOCUS\";\n\t\t\t\t\t\t}\n")
    body = "".join(f"\t\t\t\tnode = {{ object = {{ className = \"idDeclFKNode\"; object = {{ name = \"{n}\"; }} }} }}\n"
                   for n in nodes)
    links = "".join(f"\t\t\t\tlink = {{ startNode = \"{a}\"; endNode = \"{b}\"; }}\n" for a, b in ends)
    return ("{\n\tedit = {\n\t\tsubGraphs = {\n\t\t\tsubGraph = {\n\t\t\t\tobject = {\n\t\t\t\t\tname = \"look\";\n"
            f"\t\t\t\t\teffectors = {{\n{eff}\t\t\t\t\t}}\n\t\t\t\t}}\n\t\t\t\tnodes = {{\n{body}\t\t\t\t}}\n"
            f"\t\t\t\tlinks = {{\n{links}\t\t\t\t}}\n\t\t\t}}\n\t\t}}\n\t}}\n}}\n")


def test_a_focus_effector_hung_from_its_chains_root_is_found():
    assert [r["rule"] for r in TR.check({("fkgraph", "x"): fk("head")})] == ["chain parent"]
    assert TR.check({("fkgraph", "x"): fk("spine3", nodes=("neck", "head"), ends=(("neck", "head"),))}) == []
    # riding a node past the root is stock (fkgraph/plasma_soldier focus_look_precise: head on neck -> head)
    assert TR.check({("fkgraph", "x"): fk("head", nodes=("neck", "head"), ends=(("neck", "head"),))}) == []


@pytest.mark.skipif(not REF.is_dir(), reason="the reference decls are not in this checkout")
def test_every_stock_fk_graph_passes():
    root = REF.parent / "fkgraph"
    decls = {("fkgraph", p.stem): p.read_text(encoding="utf-8") for p in root.glob("*.decl")}
    assert decls and TR.check(decls) == []
    assert all(r for t in decls.values() for _s, r, _e in TR._sub_graphs(t))


def test_the_arachnotrons_look_effectors_hang_from_the_heads_parent():
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    from types import SimpleNamespace

    inv = P.inventory("arachnotron")
    if not inv.is_file():
        pytest.skip("needs the Arachnotron's inventory")
    src = EternalDecls(inv)
    md6 = next(n for n in src.names("md6def") if n.endswith("base/arachnotron.md6"))
    text = src.text("md6def", md6)
    parents = AIM.skeleton_parents(src, AIM.mesh_skeleton(src, text))
    names = SimpleNamespace(tracking_prefix="trackingparms/arachnotron/", turn_prefix="aiturnparms/arachnotron/",
                            animweb="characters/monsters/arachnotron", fkgraph="arachnotron", md6=md6[len("md6def/"):])
    r = AIM.convert(src.tree("fkgraph", "arachnotron"), text, names=names, joint_parent=parents.get)
    looks = {e["name"]: e for e in r["effectors"] if e["graph"] == "look"} if "graph" in r["effectors"][0] else {
        e["name"]: e for e in r["effectors"]}
    assert looks["focus_look"]["chainParentJoint"] == parents["head_part01_md"] == "brain_part02_md"
    assert TR.check({("fkgraph", "arachnotron"): r["fkgraph"],
                     **{("trackingparms", k): v for k, v in r["trackingparms"].items()}}) == []
