"""Unit tests for the hands web a DOOM 2016 weapon writes: the forms 2016's parser reads, the states a port takes from
its host subweb, the hands states a weapon decl names, the pickup bases, the SnapMap weapon family and the spin clip."""

from __future__ import annotations

import math

import pytest

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.anim.decltree import parse_text, unq
from mounts.sdk.doom2016.anim.editor import md6def_tail_problem
from mounts.sdk.doom2016.checks import grammar as G
from mounts.sdk.doom2016.weapon import (
    HandsAliasSpec,
    HandsEdgeSpec,
    HandsNodeSpec,
    HandsTreeSpec,
    complete_from_host,
    hands_prop_md6def,
    hands_subweb_decl,
    pickup_entitydef_decl,
    read_host_subweb,
    weapon_hands_states,
)
from mounts.sdk.doom2016.weapon import family as F
from mounts.sdk.doom2016.weapon import spin

WEAPON = "mods/abcdefgh/objects/weapons/alpha.md6"


def _fragment_findings(text: str) -> list[dict]:
    out: list[dict] = []
    G.hands_fragment("decls/hands_subweb/alpha.decl", G.parse_text(text), out)
    return out


# ------------------------------------------------------------------ the forms 2016's parser reads
def test_blend_parms_are_written_as_2016_reads_each_key():
    nodes = [
        HandsNodeSpec(
            name="idle",
            trees=(HandsTreeSpec(0, "anim0", (HandsAliasSpec("md6/mods/abcdefgh/idle.md6anim", "WRAP_REPEAT"),)),),
            edges=(HandsEdgeSpec("shoot", blend_parms={
                "srcAnim": "", "destAnim": "md6/mods/abcdefgh/shoot.md6anim", "blendType": "BLEND_EASEIN_EASEOUT",
                "destDuration": 3.0, "exceptLooping": True, "sourceEndRelative": False,
            }),),
        ),
        HandsNodeSpec(
            name="shoot",
            trees=(HandsTreeSpec(0, "anim0", (HandsAliasSpec("md6/mods/abcdefgh/shoot.md6anim", "WRAP_CLAMP"),)),),
            edges=(HandsEdgeSpec("idle", blend_parms={"sourceDuration": 0, "sourceEndRelative": True}),),
        ),
    ]
    text = hands_subweb_decl("alpha_subweb", WEAPON, nodes)
    lines = [line.strip() for line in text.splitlines()]
    assert 'blendType "BLEND_EASEIN_EASEOUT"' in lines          # live: a bare one refused the whole composed web
    assert 'srcAnim ""' in lines and 'destAnim "md6/mods/abcdefgh/shoot.md6anim"' in lines
    assert "destDuration 3" in lines and "sourceDuration 0" in lines
    assert "exceptLooping" in lines and lines.count("sourceEndRelative") == 1
    assert _fragment_findings(text) == []
    bare = text.replace('blendType "BLEND_EASEIN_EASEOUT"', "blendType BLEND_EASEIN_EASEOUT")
    assert bare != text and [f["fault"] for f in _fragment_findings(bare)] == ["value"]

    with pytest.raises(ValueError, match="blendParms key 'easeIn'"):
        hands_subweb_decl("alpha_subweb", WEAPON, [
            HandsNodeSpec(name="idle", edges=(HandsEdgeSpec("idle", blend_parms={"easeIn": 1}),)),
        ])


def test_the_writer_and_the_gate_read_blend_parms_alike():
    assert G.AW_BLENDPARMS_FORMS == vocab.ANIMWEB_BLENDPARMS_2016


def test_an_md6def_with_no_weight_group_named_is_refused():
    text = hands_prop_md6def(WEAPON)
    assert '"MD6_WEIGHTGROUP_ALL"' in text and md6def_tail_problem(text) is None
    empty = text.replace('\t\t"MD6_WEIGHTGROUP_ALL"\n', "")
    assert empty != text
    assert "names no weight group" in md6def_tail_problem(empty)


# ------------------------------------------------------------------ a port's states and its host's
def _alias(clip: str, wrap: str = "WRAP_CLAMP", rate: str = "") -> str:
    return f'alias {{\nname "{clip}"\nwrap {wrap}\n{rate}}}\n'


def _tree(index: int, eq: str, *aliases: str) -> str:
    return f'tree {{\nmodelIndex {index}\nblendEq "{eq}"\nanims {{\n' + "".join(aliases) + "}\n}\n"


def _edge(to_state: str, parms: str = "", to_subweb: str = "") -> str:
    return (f'edge {{\ntoState "{to_state}"\n' + (f'toSubWeb "{to_subweb}"\n' if to_subweb else "")
            + (f"blendParms {{\n{parms}}}\n" if parms else "") + "}\n")


def _node(name: str, trees: str, edges: str, flags: str = "") -> str:
    return (f'node "{name}" {{\nprops {{\ndelta DELTA_DEFAULT\n{flags}}}\nblendTrees {{\n{trees}}}\n'
            f"edges {{\n{edges}}}\n}}\n")


HOST_WEB = (
    '{\nprops {\nmodelInfos {\n"player/fp_hands.md6" ""\n"objects/weapons/stockgun.md6" ""\n'
    '"objects/items/grenade.md6" ""\n}\n}\n'
    "states {\n}\nscalars {\nzoomPCT 0\nshootAnimRate 1\n}\n"
    'subWebs {\nsubWeb "stockgun" {\n'
    + _node("idle",
            _tree(0, "anim0", _alias("md6/stock/hands/idle.md6anim", "WRAP_REPEAT")),
            _edge("shoot")
            + _edge("jump", 'srcAnim "md6/stock/hands/idle.md6anim"\ndestDuration 4\n'
                            'blendType "BLEND_EASEIN_EASEOUT"\n')
            + _edge("bringup", to_subweb="othergun"))
    + _node("shoot", "", _edge("charge", 'srcAnim "md6/stock/hands/stock_only.md6anim"\n'))
    + _node("jump",
            _tree(0, "anim0*shootAnimRate", _alias("md6/stock/hands/jump.md6anim"),
                  _alias("md6/stock/hands/idle.md6anim", "WRAP_REPEAT", "rate 0.5\n"))
            + _tree(1, "anim0", _alias("md6/stock/gun/jump.md6anim")),
            _edge("idle", 'destAnim "md6/stock/hands/idle.md6anim"\nsourceEndRelative\n')
            + _edge("bringup", to_subweb="othergun"),
            flags="customFlags AW_CF_REMEMBER_PLAY_POSITION\n")
    + _node("charge", _tree(1, "anim0", _alias("md6/stock/gun/shoot.md6anim")), _edge("idle"))
    + _node("throw", _tree(2, "anim0", _alias("md6/stock/grenade/throw.md6anim")), _edge("idle"))
    + "}\n}\n}\n"
)


def _port_nodes() -> list[HandsNodeSpec]:
    def pair(leaf: str, wrap: str) -> tuple[HandsTreeSpec, ...]:
        return (
            HandsTreeSpec(0, "anim0", (HandsAliasSpec(f"md6/mods/abcdefgh/hands/{leaf}.md6anim", wrap),)),
            HandsTreeSpec(1, "anim0", (HandsAliasSpec(f"md6/mods/abcdefgh/gun/{leaf}.md6anim", wrap),)),
        )

    return [
        HandsNodeSpec(name="idle", trees=pair("idle", "WRAP_REPEAT"), edges=(HandsEdgeSpec("shoot"),)),
        HandsNodeSpec(name="shoot", trees=pair("shoot", "WRAP_CLAMP"), edges=(HandsEdgeSpec("idle"),)),
    ]


def test_a_host_subweb_is_read_with_its_models_scalars_and_typed_blend_parms():
    # a stock web carries stray control bytes in node props; the game's lexer reads them as white space
    host = read_host_subweb(HOST_WEB.replace("delta DELTA_DEFAULT\n", "delta DELTA_DEFAULT\n\x11\x04\n", 1), "stockgun")
    assert host.models == ("player/fp_hands.md6", "objects/weapons/stockgun.md6", "objects/items/grenade.md6")
    assert host.scalars == frozenset({"zoomPCT", "shootAnimRate"})
    assert [n.name for n in host.nodes] == ["idle", "shoot", "jump", "charge", "throw"]
    jump = host.nodes[2]
    assert jump.custom_flags == ("AW_CF_REMEMBER_PLAY_POSITION",)
    assert [(t.model_index, t.blend_eq) for t in jump.trees] == [(0, "anim0*shootAnimRate"), (1, "anim0")]
    assert jump.trees[0].anims[1].rate == 0.5 and jump.trees[0].anims[0].rate is None
    assert host.nodes[0].edges[1].blend_parms == {
        "srcAnim": "md6/stock/hands/idle.md6anim", "destDuration": 4, "blendType": "BLEND_EASEIN_EASEOUT"}
    assert host.nodes[0].edges[2].to_subweb == "othergun"
    assert jump.edges[0].blend_parms == {"destAnim": "md6/stock/hands/idle.md6anim", "sourceEndRelative": True}
    with pytest.raises(ValueError, match="no subWeb 'absent'"):
        read_host_subweb(HOST_WEB, "absent")


def test_a_port_takes_the_states_it_lacks_from_its_host():
    host = read_host_subweb(HOST_WEB, "stockgun")
    nodes, extra, report = complete_from_host(_port_nodes(), host, host_weapon_model="objects/weapons/stockgun.md6")
    by_name = {n.name: n for n in nodes}
    assert [n.name for n in nodes] == ["idle", "shoot", "jump", "charge", "throw"]
    assert report["states_taken"] == ["jump", "charge", "throw"]

    # a hands clip the port plays under the same leaf name is the port's; another stays the host's stock clip
    jump = by_name["jump"]
    assert [a.clip for a in jump.trees[0].anims] == [
        "md6/stock/hands/jump.md6anim", "md6/mods/abcdefgh/hands/idle.md6anim"]
    assert jump.custom_flags == ("AW_CF_REMEMBER_PLAY_POSITION",) and jump.trees[0].blend_eq == "anim0*shootAnimRate"
    assert "md6/stock/hands/jump.md6anim" in report["stock_clips_kept"]
    # the host weapon's tree plays on the port's weapon only where the port has every clip of it
    assert [t.model_index for t in jump.trees] == [0]
    assert report["weapon_trees_left_out"] == ["jump"]
    charge = by_name["charge"]
    assert [(t.model_index, t.anims[0].clip) for t in charge.trees] == [(1, "md6/mods/abcdefgh/gun/shoot.md6anim")]
    # a tree of any other stock model stays, its model listed after the port's weapon
    assert extra == ("objects/items/grenade.md6",) and report["stock_models_kept"] == ["objects/items/grenade.md6"]
    assert [t.model_index for t in by_name["throw"].trees] == [2]

    # the port's own nodes keep their edges and gain the host's into the states taken, filters renamed to its clips
    assert [(e.to_state, e.blend_parms) for e in by_name["idle"].edges] == [("shoot", {}), ("jump", {
        "srcAnim": "md6/mods/abcdefgh/hands/idle.md6anim", "destDuration": 4, "blendType": "BLEND_EASEIN_EASEOUT"})]
    # a source clip the port lacks filters nothing: the edge applies to any clip
    assert [(e.to_state, e.blend_parms) for e in by_name["shoot"].edges] == [("idle", {}), ("charge", {"srcAnim": ""})]
    assert report["edges_into_taken_states"] == 2
    # no edge to another subweb is written here, and a taken node's filters name the port's clips
    assert all(e.to_subweb is None for n in nodes for e in n.edges)
    assert jump.edges[0].blend_parms == {"destAnim": "md6/mods/abcdefgh/hands/idle.md6anim", "sourceEndRelative": True}

    text = hands_subweb_decl("alpha_subweb", WEAPON, nodes, extra_models=extra)
    assert _fragment_findings(text) == []
    models = [unq(c.head[0]) for c in parse_text(text).find("modelInfos").children]
    assert models == [WEAPON, "objects/items/grenade.md6"]


def test_a_port_with_every_state_of_its_host_takes_nothing():
    host = read_host_subweb(HOST_WEB, "stockgun")
    port = _port_nodes() + [HandsNodeSpec(name=n) for n in ("jump", "charge", "throw")]
    nodes, extra, report = complete_from_host(port, host, host_weapon_model="objects/weapons/stockgun.md6")
    assert nodes == port and extra == () and report["states_taken"] == []


# ------------------------------------------------------------------ the hands states a weapon decl names
def test_the_hands_states_a_weapon_decl_names():
    edit = decltext.parse("""{
        edit = {
            overrideShootState = "alt_shoot";
            zoomShootState = "";
            chargeInfo = { chargeAnimStateName = "charge"; chargeTimeMS = 300; }
            burstInfo = {
                num = 2;
                item[0] = { burstCount = 1; }
                item[1] = { burstShootState = "shoot_burst"; }
            }
        }
    }""").find("edit")
    assert weapon_hands_states(edit) == {
        "overrideShootState": "alt_shoot",
        "chargeInfo.chargeAnimStateName": "charge",
        "burstInfo.item[1].burstShootState": "shoot_burst",
    }
    assert weapon_hands_states(decltext.parse("{ edit = { maxAmmo = 4; } }").find("edit")) == {}


# ------------------------------------------------------------------ pickups
def test_a_placed_pickup_and_a_dropped_one_inherit_their_own_stock_base():
    placed = decltext.parse(pickup_entitydef_decl("mods/abcdefgh/a.bmodel", "mods/abcdefgh/weapon/coop/alpha"))
    assert decltext.unquote(placed.scalar("inherit")) == "coop/pickup/default"
    assert placed.scalar("edit", "hideOnUse") == "false"
    drop = decltext.parse(
        pickup_entitydef_decl("mods/abcdefgh/a.bmodel", "mods/abcdefgh/weapon/coop/alpha", dropped=True))
    assert decltext.unquote(drop.scalar("inherit")) == "coop/pickup/default_drop"
    assert drop.find("edit").get("hideOnUse") is None             # the drop base's own: the pickup goes when taken


# ------------------------------------------------------------------ SnapMap weapon family
class _Row:
    def __init__(self, type_: str, name: str, text: str):
        self.type, self.name, self.path, self.text = type_, name, f"generated/decls/{type_}/{name}.decl", text


class _Stock:
    def __init__(self, rows):
        self.rows = rows

    def read(self, path: str) -> bytes:
        return next(r.text for r in self.rows if r.path == path).encode()


def test_a_mods_weapon_takes_a_family_no_stock_weapon_or_mod_list_names():
    names = F.families()
    assert "WEAPON_FAMILY_PLASMA_RIFLE" in names and "WEAPON_FAMILY_POWER_WEAPONS" in names
    assert F.UNSET not in names
    held = [n for n in names if n not in ("WEAPON_FAMILY_POWER_WEAPONS", "WEAPON_FAMILY_PISTOL")]
    stock = _Stock(
        [_Row("weapon", f"weapon/w{i}", f'{{ edit = {{ snapWeaponFamily = "{n}"; }} }}') for i, n in enumerate(held)]
        + [_Row("weapon", "weapon/w0", f'{{ edit = {{ snapWeaponFamily = "{held[0]}"; }} }}'),      # a second copy
           _Row(F.MOD_LIST_TYPE, "inspector/pistol_mods", '{ edit = { weaponFamily = "WEAPON_FAMILY_PISTOL"; } }'),
           _Row("ammo", "ammo/shells", '{ edit = { snapWeaponFamily = "WEAPON_FAMILY_POWER_WEAPONS"; } }')])
    use = F.stock_use(stock)
    assert use["weapons"][held[0]] == ["weapon/w0"]
    assert use["mod_lists"] == {"WEAPON_FAMILY_PISTOL": ["inspector/pistol_mods"]}
    assert F.free_families(stock) == ["WEAPON_FAMILY_POWER_WEAPONS"]


# ------------------------------------------------------------------ the clip an animatedSpinnyThing spins
def _turn_frames(total_degrees: float, frames: int, joint: int = 8):
    out = []
    for i in range(frames):
        half = math.radians(total_degrees * i / max(1, frames - 1)) / 2.0
        out.append(({joint: [0.0, 0.0, math.sin(half), math.cos(half)], 0: [0.0, 0.0, 0.0, 1.0]}, {}))
    return out


def test_a_spin_clip_is_one_whole_turn_of_its_joint(monkeypatch):
    clips = {b"whole": _turn_frames(360.0, 13), b"third": _turn_frames(120.0, 13), b"still": _turn_frames(0.0, 1)}
    monkeypatch.setattr(spin.anim_tracks, "sample", lambda body: clips[body])
    assert spin.turn_degrees(b"whole") == pytest.approx(360.0)
    assert spin.is_full_turn(b"whole")
    assert spin.turn_degrees(b"third") == pytest.approx(120.0) and not spin.is_full_turn(b"third")
    assert spin.turn_degrees(b"still") == 0.0 and not spin.is_full_turn(b"still")
