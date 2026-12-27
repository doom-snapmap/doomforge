"""doomforge.gore: the Tyrant's gore, wounds, ragdolls and signature death (lane TY12)."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from mounts.doom_eternal.eternal.rules.gore import graph as G
from mounts.doom_eternal.eternal.rules.gore.ragdoll import AF_TOKENS, af_tokens, build_af, hinge_axis, parse_settings
from mounts.sdk.core.decl import decltext as T
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.core import paths as P

# the Tyrant's inventory and recipe (general code names no demon; these tests are the Tyrant's)
DEFAULT_INVENTORY = P.inventory("tyrant")
TYRANT_RECIPE = P.REPO / "doomforge" / "demons" / "tyrant" / "emit.json"

REPO = Path(__file__).resolve().parents[6]
needs_inventory = pytest.mark.skipif(not DEFAULT_INVENTORY.is_file(), reason="needs the TY1 inventory")


@pytest.fixture(scope="module")
def eternal():
    if not DEFAULT_INVENTORY.is_file():
        pytest.skip("needs the TY1 inventory")
    from mounts.doom_eternal.eternal.read.gore import EternalGore

    return EternalGore(DEFAULT_INVENTORY)


# ---------------------------------------------------------------- pure
_MD6 = """{
\tjointGroups {
\t\tdamageGroup "left_lower_arm" {
\t\t\tarm_lower_lf
\t\t\tarm_hand_lf
\t\t}
\t\tdamageGroup "head" {
\t\t\thead_part01_md
\t\t}
\t\tgoreWoundHitGroup "arm_lower_left" {
\t\t\tarm_lower_lf {
\t\t\t\toffset ( 0.000000 0.000000 1.153563 )
\t\t\t\tradius 0.550000
\t\t\t}
\t\t}
\t}
}
"""


def test_joint_groups_map_gore_hit_groups_to_damage_groups():
    damage, gore = G.eternal_joint_groups(_MD6)
    assert damage == {"left_lower_arm": ["arm_lower_lf", "arm_hand_lf"], "head": ["head_part01_md"]}
    assert gore == {"arm_lower_left": ["arm_lower_lf"]}
    assert G.damage_groups_for(gore["arm_lower_left"], damage) == ["left_lower_arm"]


def test_the_arm_cannon_wound_keeps_eternals_default_flags_and_its_hit_spheres():
    """Eternal's gun_severed_left writes no woundFlags: the class default has no ALLOW_WHEN_ALIVE, so the port writes
    none (a living Tyrant keeps its cannon); its hit spheres are the wound's clipping spheres, its groups those of the
    spheres' joints, no gore hit-test group (G2)."""
    wound = T.parse("""{ edit = { contextFlagsToSet = "AICONTEXT_WOUND_LEFT";
        damageRequirements = { woundHitGroup = "arm_lower_left"; damageRange = { minRange = 3000; maxRange = -1; } }
        woundType = "GORETYPE_SMALL_WOUND GORETYPE_NONSKIPPABLE GORETYPE_WEAK_POINT"; requestedPainType = "PAIN_FALTER";
        visuals = { meshKits = { num = 1; item[0] = "arm_lower_chunk_lf_base"; }
                    disableMeskKits = { num = 1; item[0] = "gun_barrel_breakable_lf_base"; }
                    goreSpray = { sprayFX = "FX_CINEMATIC_1"; tagJoint = "arm_lower_chunk_lf_base"; } }
        destructibles = { num = 1; item[0] = { decl = "destructible/tyrant/gun_tip_chunk"; } } } }""")
    damage, gore = G.eternal_joint_groups(_MD6)
    rows, notes = [], []
    hit = {"arm_lower_left": [{"centre": [1.0, 2.0, 3.0], "w": 26.5}, {"centre": [4.0, 5.0, 6.0], "w": 29.1}]}
    out = G.convert_wound("gun_severed_left", wound, damage=damage, gore_groups=gore, clip_spheres={},
                          conditions={"FX_CINEMATIC_1"}, rows=rows, notes=notes, hit_spheres=hit, parents={})
    e = out.find("edit")
    assert e.scalar("woundFlags") is None
    assert e.scalar("woundType") == '"GORETYPE_SMALL_WOUND"'
    assert e.scalar("damageRequirements", "hitTestGroup") is None
    assert e.scalar("damageRequirements", "totalDamageRequiredToGore") == "3000"
    assert e.scalar("damageRequirements", "damageGroups", "item[0]") == '"left_lower_arm"'
    assert e.scalar("visuals", "clippingSpheres", "num") == "2"
    assert e.scalar("visuals", "clippingSpheres", "item[1]", "w") == "29.1"
    assert e.scalar("visuals", "meshKits", "item[0]") == '"arm_lower_chunk_lf_base"'
    assert e.scalar("visuals", "goreSpray", "sprayFX") == '"FX_CINEMATIC_1"'


def test_a_wound_keeps_the_directions_its_hit_may_come_from():
    """R-AR4: both games gate a wound on Eternal's allowedDirections (FUN_140c4f1e0; 2016's DamageActivatesWound,
    goreDamageInfo_t.allowedDirections). Without them every wound of one hit group opened on one hit: the second ported
    demon's jaw and mandibles (front and sides only) with its two face chunks (any direction). A name 2016 lacks is a
    dropped row; a wound with no list writes none."""
    damage, gore = G.eternal_joint_groups(_MD6)
    hit = {"arm_lower_left": [{"centre": [1.0, 2.0, 3.0], "w": 26.5}]}

    def convert(dirs: str):
        wound = T.parse("""{ edit = { damageRequirements = { woundHitGroup = "arm_lower_left";
            damageRange = { minRange = 250; maxRange = -1; } %s }
            woundType = "GORETYPE_SMALL_WOUND"; woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE"; } }""" % dirs)
        rows = []
        out = G.convert_wound("jaw", wound, damage=damage, gore_groups=gore, clip_spheres={}, conditions=set(),
                              rows=rows, notes=[], hit_spheres=hit, parents={})
        return out.find("edit"), rows

    e, rows = convert("""allowedDirections = { num = 3; item[0] = "DAMAGEDIR_FRONT"; item[1] = "DAMAGEDIR_LEFT";
                         item[2] = "DAMAGEDIR_SIDEWAYS"; }""")
    assert e.scalar("damageRequirements", "allowedDirections", "num") == "2"
    assert e.scalar("damageRequirements", "allowedDirections", "item[0]") == '"DAMAGEDIR_FRONT"'
    assert e.scalar("damageRequirements", "allowedDirections", "item[1]") == '"DAMAGEDIR_LEFT"'
    assert rows == [{"wound": "jaw", "dropped": "allowedDirections DAMAGEDIR_SIDEWAYS",
                     "why": "no 2016 damage direction of that name"}]
    e, rows = convert("")
    assert e.find("damageRequirements", "allowedDirections") is None and rows == []


def test_a_joint_no_damage_group_lists_is_struck_through_its_ancestors_group():
    damage = {"head": ["head_part01_md"], "chest": ["spine_part04_md"]}
    parents = {"horn_part03_rt": "horn_part02_rt", "horn_part02_rt": "head_part01_md", "head_part01_md": "neck"}
    assert G.damage_groups_of(["horn_part03_rt"], damage, parents) == ["head"]
    assert G.damage_groups_of(["spine_part04_md", "nowhere"], damage, parents) == ["chest"]


def test_hinge_axes_bend_the_way_eternal_limits_say():
    assert hinge_axis("Leg_Lower_Lf") == (0.0, 1.0, 0.0) and hinge_axis("Leg_Foot_Rt") == (0.0, 1.0, 0.0)
    assert hinge_axis("Arm_Lower_Lf") == (0.0, 0.0, -1.0)


def test_a_hinge_turns_about_its_child_joints_own_y_axis_signed_by_the_bend_direction():
    from mounts.doom_eternal.eternal.read.gore import Skeleton

    c, s = math.cos(math.radians(41.0)), math.sin(math.radians(41.0))
    axes = (((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            # an elbow on an arm hanging 41 degrees down: its Y axis tilted out of the vertical
            ((1.0, 0.0, 0.0), (0.0, -s, -c), (0.0, c, -s)),
            # a T-pose knee whose Y axis points against the lateral bend direction
            ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)))
    skel = Skeleton(names=("root", "Arm_Lower_Lf", "Leg_Lower_Lf"), parents=(-1, 0, 0),
                    positions=((0.0, 0.0, 0.0),) * 3, axes=axes)
    elbow = hinge_axis("Arm_Lower_Lf", skel)
    assert elbow == (0.0, -s, -c), elbow                     # the joint's own Y, not the vertical...
    assert sum(a * b for a, b in zip(elbow, (0.0, 0.0, -1.0))) > 0.7   # ...on the bend direction's side
    assert hinge_axis("Leg_Lower_Lf", skel) == (0.0, 1.0, 0.0)  # -local Y: the lateral bend direction kept
    # a skeleton read without joint axes keeps the bend direction
    assert hinge_axis("Arm_Lower_Lf", Skeleton(("Arm_Lower_Lf",), (-1,), ((0.0, 0.0, 0.0),))) == (0.0, 0.0, -1.0)


# ---------------------------------------------------------------- the Eternal sources
@needs_inventory
def test_ragdolls_are_typed_and_bind_to_the_tyrants_own_joints(eternal):
    for name, sk in (("tyrant", "tyrant"), ("tyrant_cstorsohorizontal", "tyrant_cstorsohorizontal")):
        rd = eternal.ragdolls[name]
        skel = eternal.skeletons[sk]
        assert len(rd.bodies) == 14 and len(rd.constraints) == 13
        for b in rd.bodies:
            p = skel.pos(b.joint)
            err = sum((x * UNITS_PER_METRE - y) ** 2 for x, y in zip(b.position_m, p)) ** 0.5
            assert err < 0.127 * UNITS_PER_METRE, (b.joint, err)   # within 0.127 m: the body record's position is the joint's bind pose
        kinds = {c.child.split("_", 1)[-1] if name != "tyrant" else c.child: c.kind for c in rd.constraints}
        assert sum(1 for k in kinds.values() if k == "hinge") == 7
        assert all(abs(c.friction - 0.8) < 1e-6 for c in rd.constraints)
    cons = {c.child: c for c in eternal.ragdolls["tyrant"].constraints}
    assert (cons["Leg_Lower_Lf"].low_deg, cons["Leg_Lower_Lf"].high_deg) == (0.0, 90.0)
    assert cons["Arm_Upper_Lf"].cone_deg == 90.0 and cons["Head_Part01_Md"].cone_deg == 45.0


@needs_inventory
def test_articulated_figure_uses_only_tokens_2016_reads(eternal):
    settings = parse_settings(eternal.body("generated/decls/articulatedfigure/characters/monsters/tyrant.decl").decode())
    text, rep = build_af(eternal.ragdolls["tyrant"], eternal.skeletons["tyrant"], "mods/x/t.md6", settings)
    for kind, toks in af_tokens(text).items():
        assert toks <= AF_TOKENS[kind], (kind, toks - AF_TOKENS[kind])
    assert "havokragdoll" not in text and "e-0" not in text
    assert text.count('\nbody "') == 14 and text.count("\nhinge ") == 7 and text.count("\nballAndSocketJoint ") == 6
    assert rep["root"] == "hips_part01_md"
    assert 'clipMaterial "textures/common/ai_hitbox"' in text


# ---------------------------------------------------------------- the generator output
def _doom():
    try:
        from mounts.sdk.local_paths import resolve_local_path

        p = Path(resolve_local_path("DOOM_INSTALL"))
    except Exception:
        return None
    return p if (p / "base" / "gameresources.pindex").is_file() else None


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    doom = _doom()
    if doom is None or not DEFAULT_INVENTORY.is_file():
        pytest.skip("needs the DOOM 2016 install and the TY1 inventory")
    from mounts.doom_eternal.eternal.rules.chassis.decls import generate

    out = tmp_path_factory.mktemp("tyrant_gore")
    report = generate(out, recipe=TYRANT_RECIPE, doom_root=doom, corpus_cache=P.shared_cache() / "keys2016.json",
                      log=lambda *_: None)
    return out / "contrib" / "decls", report


def test_every_eternal_wound_has_one_disposition(generated):
    _, report = generated
    ledger = report["gore"]["wounds"]
    assert len(ledger) == 44 and len({w["wound"] for w in ledger}) == 44
    nodes = {w["wound"] for w in ledger if w["disposition"] == "wound node"}
    assert "gun_severed_left" in nodes and "head_severed" in nodes and len(nodes) == 20
    assert "head_horn_chunk_left" not in nodes        # not in the Tyrant's container


def test_graph_names_every_wound_and_the_signature_death(generated):
    decls, report = generated
    text = (decls / "goregraph/ai/tyrant.decl").read_text()
    body = (decls / "goregraph/ai/tyrant_cs_horizontal.decl").read_text()
    wounds = sorted(p.stem for p in (decls / "gorewounds/wounds/tyrant").glob("*.decl"))
    # the wounds only the pre-cut kill model's container lists are its graph's (test_doomforge_gore_events)
    elsewhere = {w["wound"] for w in report["gore"]["wounds"] if w.get("in_container") is False}
    for w in wounds:
        if w != "sig_death":
            graph = body if w in elsewhere else text
            assert f'areaWoundDecl = "mods/{{{{salt}}}}/wounds/tyrant/{w}";' in graph
    assert 'entityDef = "mods/{{salt}}/ai/superheavy/tyrant/sig_death";' in text
    assert 'aliasRef = "death/signature/signature_front";' in text
    assert 'fxDecl = "mods/{{salt}}/character/tyrant/tyrant_gore";' in text
    chassis = (decls / "entitydef/ai/demon/tyrant.decl").read_text()
    assert 'goreGraph = "mods/{{salt}}/ai/tyrant";' in chassis
    assert 'articulatedFigure = "mods/{{salt}}/characters/monsters/tyrant";' in chassis


def test_cannon_wound_raises_its_source_events_on_its_gore_graph(generated):
    from mounts.sdk.core.decl.decltext import parse, unquote
    from mounts.doom_eternal.eternal.rules.gore.graph import items, strings

    decls, _ = generated
    wound = parse((decls / "gorewounds/wounds/tyrant/gun_severed_left.decl").read_text())
    condition = unquote(wound.scalar("edit", "visuals", "goreSpray", "sprayFX"))
    graph = parse((decls / "fx/character/tyrant/tyrant_gore.decl").read_text())
    events = {unquote(e.scalar("name")): strings(e.get("startCondition"))
              for e in items(graph.find("edit", "editEvents"))}
    assert condition == "FX_CINEMATIC_1"
    assert condition in events["left_gun_smoke"] and condition in events["left_gun_sparks"]
    main = (decls / "fx/character/tyrant/tyrant.decl").read_text()
    assert "left_gun_smoke" not in main and "left_gun_sparks" not in main


def test_no_reference_is_a_2016_demons_gore_ragdoll_or_wound(generated):
    decls, _ = generated
    demons = ("baron", "mancubus", "hellknight", "imp", "revenant", "pinky", "cacodemon", "archvile", "cyberdemon",
              "zombie", "hellified", "spectre", "lost_soul", "summoner", "spider")
    for path in list(decls.rglob("*.decl")):
        rel = path.relative_to(decls).as_posix()
        if not rel.startswith(("goregraph/", "gorewounds/", "articulatedfigure/")) and "sig_death" not in rel \
                and rel != "entitydef/ai/demon/tyrant.decl":
            continue
        text = path.read_text()
        for name in re.findall(r'"([^"]+)"', text):
            low = name.lower()
            if low.startswith("mods/"):
                continue
            assert not low.startswith(("wounds/", "gorechunk/", "breakable/", "zion/gore", "zion/characters/monsters",
                                       "ai/demon/", "fx/gore", "fx/creatures")), (rel, name)
            if "/" in low:      # a decl or asset name (enum words are not references)
                assert not any(re.search(rf"(^|[/_]){d}($|[/_.])", low) for d in demons), (rel, name)


# ---------------------------------------------------------------- animation-layer rows (TY12, TB2 requests)
_CLIP = "md6/characters/monsters/tyrant/base/motion/combat/x.md6anim"


def _rows(body: str):
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
    from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer, convert_events

    ev = parse_text("{\nevents {\n" + f'anim "{_CLIP}" {{\n' + body + "\n}\n}\n}").find("events")
    out, rep, rows = convert_events(ev, {_CLIP}, {_CLIP: 60}, DeclNamer({}))
    assert rep["problems"] == []
    return write(out), rows


def test_hide_with_stop_gore_fx_tells_the_brain_to_stop_the_wound_effects():
    text, _ = _rows('event "ae_hideRenderModelWithFXControl" {\nframe 15.085\nrow 2\nlocked 0\nbool 0\nbool 0\nbool 1\n}')
    assert 'event "ae_hideRenderModelWithFXControl"' in text and 'string "gore_fx_stop"' in text
    text, _ = _rows('event "ae_hideRenderModelWithFXControl" {\nframe 15\nrow 2\nlocked 0\nbool 0\nbool 0\nbool 0\n}')
    assert "gore_fx_stop" not in text


def test_each_laser_state_row_is_a_brain_notify_on_the_same_frame():
    text, rows = _rows('event "ae_setLaserState" {\nframe 10\nrow 6\nlocked 0\nbool 1\nstring "laser_sources"\n}\n'
                       'event "ae_setLaserState" {\nframe 20\nrow 6\nlocked 0\nbool 0\nstring "main"\n}')
    assert 'string "laser_state:laser_sources:1"' in text and 'string "laser_state:main:0"' in text
    assert 'event "ae_setLaserState"' not in text       # the row is the script layer's alone (2016 switches by tag only)
    by = {r["args"][0]: r["frame_2016"] for r in rows if r.get("command_2016") == "ae_notify"}
    assert by == {"laser_state:laser_sources:1": 10, "laser_state:main:0": 20}


def test_each_trigger_pull_and_equip_row_has_its_fire_control_notify():
    # TL4: the brain's script-side fire control fires the clip's own pulls (the rain volley)
    text, rows = _rows('event "ae_aIPullTrigger" {\nframe 40.2561\nrow 1\nlocked 0\nstring "left_hand"\nbool 0\n}\n'
                       'event "ae_equipInventoryItem" {\nframe 15.1405\nrow 1\nlocked 0\nint 2\n}')
    assert text.count('event "ae_aIPullTrigger"') == 1 and text.count('event "ae_equipInventoryItem"') == 1
    by = {r["args"][0]: r["frame_2016"] for r in rows if r.get("command_2016") == "ae_notify"}
    assert set(by) == {"pull_trigger:left_hand:0", "equip:2"}


def test_gore_hit_groups_become_2016_hit_test_groups():
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_gore_hit_groups

    jg = parse_text('{\njointGroups {\nhitTestGroup "head" {\nhead_part01_md {\nradius 1\n}\n}\n}\n}').find("jointGroups")
    added = add_gore_hit_groups(jg, _MD6.split("{", 1)[1].rsplit("}", 1)[0])
    assert added == ["gore_arm_lower_left"]
    assert 'hitTestGroup "gore_arm_lower_left"' in write(jg)


def test_weapons_use_fire_control_and_the_behaviour_has_one_weapon_use_behaviour(generated):
    decls, _ = generated
    weapons = sorted((decls / "weapon").rglob("*.decl"))
    assert len(weapons) == 4
    for w in weapons:
        assert "usesFireControl = true;" in w.read_text(), w
    beh = next((decls / "aibehavior").rglob("*.decl")).read_text()
    assert re.search(r'weaponUseBehaviorList = \{\s*num = \d+;\s*item\[0\] = \{\s*name = "default";\s*data = \{.*?minTriggerHoldDurationClose.*?\}\s*\}', beh, re.S)


def test_every_gore_body_with_a_figure_ends_by_the_stock_timer():
    """R-AR4b (R-GT1 Q4): a gib's remains with a figure (Eternal writes {1600, 3000, no condition} on one) takes the
    fadeAndRemoval most stock gore bodies with a figure write, the timer from the body's spawn; a row names Eternal's."""
    from types import SimpleNamespace

    from mounts.sdk.doom2016.effects.gorebody import BodyEnd
    from mounts.doom_eternal.eternal.rules.gore import build as B

    eternal = T.parse('{ edit = { fadeAndRemoval = { fadeAfterMS = 1600; removeAfterMS = 3000; } } }')
    ent = G.build_sig_entity("m.md6", "fx/x", "ai/x_corpse", "af/x", eternal)
    ctx = SimpleNamespace(gore_body_end=BodyEnd(4000, 1000, "FX_START_DEATH_2", 194, 220))
    rows: list = []
    B._stock_end(ctx, ent, "ai/x/sig_death", rows, "the signature death remains")
    fade = ent.find("edit", "fadeAndRemoval")
    assert (fade.scalar("fadeAfterMS"), fade.scalar("removeAfterMS"), fade.scalar("fxCondition")) == (
        "4000", "1000", '"FX_START_DEATH_2"')
    (row,) = rows
    assert row["body"] == "ai/x/sig_death" and row["eternal"]["fadeAfterMS"] == "1600"
