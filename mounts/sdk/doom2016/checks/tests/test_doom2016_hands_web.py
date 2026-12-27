"""The hands web gates: a fragment's grammar, an md6Def's weight group, and the composed web's three conditions
(2016 reads it, the weapon is drawn and put away, its states are reached) on synthetic webs."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from mounts.sdk.doom2016.checks import grammar as G
from mounts.sdk.doom2016.checks import hands_web as H

STATES = ("idle", "bringup", "bringup_intro", "bringdown", "shoot", "alt_shoot")


def _edge(state: str, subweb: str = "", parms: str = "") -> str:
    return ('edge {\ntoState "%s"\n' % state + ('toSubWeb "%s"\n' % subweb if subweb else "")
            + ("blendParms {\n%s}\n" % parms if parms else "") + "}\n")


def _node(name: str, edges: str, model_index: int = 0) -> str:
    return ('node "%s" {\nprops {\ndelta DELTA_DEFAULT\n}\nblendTrees {\ntree {\nmodelIndex %d\nblendEq "anim0"\n'
            'anims {\nalias {\nname "md6/%s.md6anim"\nwrap WRAP_CLAMP\n}\n}\n}\n}\nedges {\n%s}\n}\n'
            % (name, model_index, name, edges))


def _subweb(name: str, switch: str, *, intro: bool = False, extra: str = "", idle_to: tuple[str, ...] = ()) -> str:
    return ('subWeb "%s" {\n' % name
            + _node("idle", _edge("bringdown") + "".join(_edge(s) for s in idle_to))
            + _node("bringup", _edge("idle"))
            + (_node("bringup_intro", _edge("idle")) if intro else "")
            + _node("bringdown", _edge("bringup") + switch)       # a switch called off draws the weapon again
            + extra + "}\n")


def _web(models: tuple[str, ...], subwebs: str) -> bytes:
    return ("{\nprops {\nmodelInfos {\n" + "".join('"%s" ""\n' % m for m in models) + "}\n}\n"
            "states {\n" + "".join('state "%s" {\n}\n' % s for s in STATES) + "}\n"
            "subWebs {\n" + subwebs + "}\n}\n").encode()


STOCK_MODELS = ("player/fp_hands.md6", "objects/weapons/a.md6")
STOCK = _web(STOCK_MODELS,
             _subweb("a", _edge("bringup", "b"), intro=True)
             + _subweb("b", _edge("bringup", "a") + _edge("bringup_intro", "a")))
MOD_NODES = _node("shoot", _edge("idle"), model_index=2) + _node("alt_shoot", _edge("idle"))
NAMED = [{"decl": "mods/abcdefgh/weapon/player/m", "field": "overrideShootState", "state": "alt_shoot", "subweb": "m"}]


def _composed(*, a_out: str = "", b_out: str = "", m_out: str | None = None, m_idle: tuple[str, ...] = ("shoot",
              "alt_shoot"), m_nodes: str = MOD_NODES) -> bytes:
    """The stock web with subweb ``m`` composed in: each stock bringdown gains its edge into ``m`` and ``m``'s has
    one to every stock bringup and bringup_intro, unless an argument says otherwise."""
    m_switch = (_edge("bringup", "a") + _edge("bringup_intro", "a") + _edge("bringup", "b")) if m_out is None else m_out
    return _web(STOCK_MODELS + ("mods/abcdefgh/objects/weapons/m.md6",),
                _subweb("a", _edge("bringup", "b") + (a_out or _edge("bringup", "m")), intro=True)
                + _subweb("b", _edge("bringup", "a") + _edge("bringup_intro", "a") + (b_out or _edge("bringup", "m")))
                + _subweb("m", m_switch, extra=m_nodes, idle_to=m_idle))


def _faults(out: dict) -> list[tuple[str, str]]:
    return sorted((f["fault"], f["where"]) for f in out["findings"])


def test_a_composed_web_with_every_switch_edge_and_state_passes():
    out = H.check(_composed(), STOCK, ["m"], NAMED)
    assert out["findings"] == []
    assert out["subwebs"] == {"stock": 2, "composed": 3, "added": ["m"]}
    assert out["models"] == {"stock": 2, "composed": 3}
    assert out["switch_edges"] == 5 and out["states_named"] == 1        # in from a and b; out to a, a's intro, b


def test_a_weapon_no_other_subweb_draws_or_puts_away_is_found():
    # the composer that only splices the fragment in: no stock bringdown leads to the weapon, and its own nowhere
    out = H.check(_composed(a_out=_edge("idle"), b_out=_edge("idle"), m_out=_edge("idle")), STOCK, ["m"])
    assert [f for f in _faults(out) if f[0] == "switch"] == [
        ("switch", "a::bringdown"), ("switch", "b::bringdown"),
        ("switch", "m::bringdown"), ("switch", "m::bringdown"), ("switch", "m::bringdown")]
    # a stock subweb that gained anything but its switch edge into the added subweb no longer reads as the game's
    assert ("stock", "a") in _faults(out) and ("stock", "b") in _faults(out)


def test_a_state_a_weapon_decl_names_must_be_a_node_reached_from_idle():
    gone = H.check(_composed(m_nodes=_node("shoot", _edge("idle"))), STOCK, ["m"], NAMED)
    assert ("named", "m::alt_shoot") in _faults(gone)
    assert ("edge", "m::idle") in _faults(gone)                         # idle's edge names a state that is no node
    unreached = H.check(_composed(m_idle=("shoot",)), STOCK, ["m"], NAMED)
    assert _faults(unreached) == [("named", "m::alt_shoot")]
    assert "no path leads there from idle" in unreached["findings"][0]["detail"]


def test_pack_checks_named_states_of_every_member(tmp_path, monkeypatch):
    from mounts.sdk.doom2016.modfolder import stock2016

    folder = tmp_path / "pack"
    fragment = folder / "decls/hands_subweb/m.decl"
    fragment.parent.mkdir(parents=True)
    fragment.write_text(FRAGMENT)
    expected = {"first": NAMED, "second": [dict(NAMED[0], subweb="absent")]}
    report = {"members": {key: {"weapon_checks": {"hands_states_named": rows}} for key, rows in expected.items()}}
    folder.with_suffix(".emit.json").write_text(json.dumps(report))
    monkeypatch.setattr(stock2016, "StockIndex", lambda doom: SimpleNamespace(read=lambda req: STOCK))
    monkeypatch.setattr(H, "compose", lambda *args: (_composed(m_idle=("shoot",)), ""))
    out = H.check_folder(folder, tmp_path, tmp_path, tmp_path)
    assert all(web["states_named"] == 2 for web in out["webs"])
    assert _faults(out) == [("fragment", "absent"), *[("named", f"{web}: m::alt_shoot") for web in H.HANDS_WEBS]]


def test_product_refusal_reports_the_asset_that_blocked_the_build(tmp_path, monkeypatch):
    folder = tmp_path / "pack"
    folder.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(H, "served_cli", lambda product: ("tool", ""))

    def refuse(args, **kwargs):
        (work / "served.txt").write_text("!pack\tdecls/weapon/a.decl needs entityDef b, which resolves to nothing\n")
        return SimpleNamespace(returncode=1, stderr="not served: hands web", stdout="")

    monkeypatch.setattr(H.subprocess, "run", refuse)
    data, why = H.compose(folder, tmp_path, tmp_path, work)
    assert data is None and "needs entityDef b" in why


def test_a_state_with_no_way_back_to_idle_and_a_tree_of_no_model_are_found():
    stuck = MOD_NODES.replace('node "shoot" {', 'node "shoot_x" {', 1) + _node("shoot", "", model_index=7)
    out = H.check(_composed(m_nodes=stuck), STOCK, ["m"])
    faults = _faults(out)
    assert ("path", "m::shoot") in faults and ("model", "m::shoot") in faults
    assert ("state", "m::shoot_x") in faults                            # the web's states block does not declare it


def test_the_composed_web_is_held_to_the_grammar_and_to_the_stock_web():
    bare = _composed().replace(b'toState "idle"\n}\n}\n}\n', b'toState "idle"\nblendParms {\nblendType BLEND_LINEAR\n}'
                               b"\n}\n}\n}\n", 1)
    out = H.check(bare, STOCK, ["m"])
    assert [f["fault"] for f in out["findings"] if f["fault"] == "grammar"] == ["grammar"]
    missing = H.check(STOCK, STOCK, ["m"])
    assert _faults(missing) == [("composed", "m")]
    moved = _composed().replace(b'"player/fp_hands.md6" ""\n"objects/weapons/a.md6" ""\n',
                                b'"objects/weapons/a.md6" ""\n"player/fp_hands.md6" ""\n')
    assert ("stock", "modelInfos") in _faults(H.check(moved, STOCK, ["m"]))


FRAGMENT = (
    '{\nmodelInfos {\n"mods/abcdefgh/objects/weapons/m.md6" ""\n}\n'
    'states {\nstate "shoot" {\n}\n}\n'
    'subWebs {\n' + _subweb("m", "", extra=MOD_NODES) + "}\n}\n"
)


def _fragment(text: str) -> list[dict]:
    out: list[dict] = []
    G.hands_fragment("decls/hands_subweb/m.decl", G.parse_text(text), out)
    return out


def test_a_hands_fragment_is_read_as_the_web_it_is_spliced_into():
    assert _fragment(FRAGMENT) == []
    # a scalar its subwebs use that the web does not declare is the fragment's to give; a layer is not
    assert _fragment(FRAGMENT.replace("subWebs {", "scalars {\nmodCharge 0\n}\nsubWebs {", 1)) == []
    assert [(f["fault"], f["where"]) for f in _fragment(FRAGMENT.replace("states {", "layers {\n}\nstates {", 1))] == [
        ("key", "fragment")]
    unquoted = FRAGMENT.replace('"mods/abcdefgh/objects/weapons/m.md6" ""', "mods/abcdefgh/objects/weapons/m.md6")
    assert [(f["fault"], f["where"]) for f in _fragment(unquoted)] == [("value", "modelInfos")]
    empty = '{\nmodelInfos {\n}\nstates {\n}\nsubWebs {\n}\n}\n'
    assert [(f["fault"], f["where"]) for f in _fragment(empty)] == [("order", "fragment")]
    typed = FRAGMENT.replace('toState "bringdown"\n', 'toState "bringdown"\nblendParms {\ndestDuration 2.5\n'
                             'sourceEndRelative 1\nsrcAnim md6/a.md6anim\n}\n', 1)
    assert sorted(f["detail"].split()[0].strip("'") for f in _fragment(typed)) == [
        "destDuration", "sourceEndRelative", "srcAnim"]


MD6 = '''{
	init {
	}
	userProps {
	}
	jointGroups {
	}
	events {
	}
	aliases {
	}
	props {
	}
	eyeInfoCollection 0 {
	}
	userChannelWeightGroupOverride {
%s	}
}
'''


def test_an_md6def_weight_group_block_names_a_group():
    def blocks(text: str) -> list[dict]:
        out: list[dict] = []
        G.md6_blocks("meshes/m.md6.decl", G.parse_text(text), out)
        return out

    assert blocks(MD6 % '\t\t"MD6_WEIGHTGROUP_ALL"\n') == []
    assert [(f["fault"], f["where"]) for f in blocks(MD6 % "")] == [("value", "userChannelWeightGroupOverride")]


def test_a_folders_fragments_are_counted_and_read(tmp_path: Path):
    frag = tmp_path / "decls" / "hands_subweb" / "m.decl"
    frag.parent.mkdir(parents=True)
    frag.write_text(FRAGMENT.replace('toState "bringdown"\n', 'toState "bringdown"\nblendParms {\n'
                                     "blendType BLEND_LINEAR\n}\n", 1), encoding="utf-8")
    out = G.check_folder(tmp_path)
    assert out["counts"]["handsweb"] == 1 and out["counts"]["animweb"] == 0
    assert [(f["fault"], f["detail"].split()[0]) for f in out["findings"]] == [("value", "blendType")]
    assert H.fragment_subwebs(tmp_path) == {"m": ["mods/abcdefgh/objects/weapons/m.md6"]}
    findings: list[dict] = []
    assert G.check_decl("decls/hands_subweb/m.decl", FRAGMENT.encode(), findings) == "handsweb" and findings == []
