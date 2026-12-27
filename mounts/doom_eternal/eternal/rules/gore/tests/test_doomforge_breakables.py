"""mounts.doom_eternal.eternal.rules.gore.breakables: the Tyrant's Eternal destructibles as 2016 breakables (lane TY13)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mounts.sdk.doom2016.model import dmodel as D
from mounts.sdk.core import paths as P

pytestmark = pytest.mark.mounted

# the Tyrant's inventory and recipe (general code names no demon; these tests are the Tyrant's)
DEFAULT_INVENTORY = P.inventory("tyrant")
TYRANT_RECIPE = P.REPO / "doomforge" / "demons" / "tyrant" / "emit.json"

REPO = Path(__file__).resolve().parents[6]
SALT = "testsalt"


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

    out = tmp_path_factory.mktemp("tb")
    report = generate(out, recipe=TYRANT_RECIPE, doom_root=doom, salt=SALT,
                      corpus_cache=P.shared_cache() / "keys2016.json", log=lambda *_: None)
    return out / "contrib", report


def test_every_tyrant_destructible_is_a_breakable_with_its_own_model(generated):
    contrib, report = generated
    br = report["gore"]["breakables"]
    # 36 Eternal destructibles on 24 models; the gun's model has two materials and is two breakables (one
    # surface each), spawned from one tag: 41 breakables (the gun's five weapon variants) on 25 models
    assert len(br["models"]) == 25
    decls = sorted((contrib / "decls/breakable/breakable/tyrant").glob("*.decl"))
    ents = sorted((contrib / "decls/entitydef/breakable/tyrant").glob("*.decl"))
    assert len(decls) == 41 and len(ents) == 41
    models = sorted((contrib / "binaries/generated/discreteanimation").rglob("*.dmodel"))
    assert len(models) == 25
    for path in models:
        assert f"/mods/{SALT}/models/monsters/tyrant/destructables/" in path.as_posix()
        body = path.read_bytes()
        m = D.parse(body)
        assert D.emit(m) == body
        for h in m.hulls:
            assert len(h.verts) <= D.MAX_VERTS and len(h.edges) <= D.MAX_EDGES and len(h.planes) <= D.MAX_POLYS
            assert h.is_convex == 1
            # recomputed after the centre-of-mass shift (the engine computes them before it): the sharp-edge
            # branch differs by float rounding only
            for a, b in zip(D.engine_edge_normals(h), h.edge_normals):
                assert max(abs(x - y) for x, y in zip(a, b)) < 1e-5 * max(1.0, max(map(abs, b)))
        for s in m.surfaces:
            assert s.material.startswith(f"mods/{SALT}/models/monsters/tyrant/tyrant_")
            for v in s.verts:
                assert s.first_piece <= v.color[0] < s.first_piece + s.num_pieces
        assert [r.surface for r in m.remaps] == sorted(r.surface for r in m.remaps)
        # every installed 2016 dmodel draws one surface; a second binds the joint buffer at a 48-byte multiple
        # the Vulkan backend refuses ("UBO offset needs to be 256 byte aligned")
        assert len(m.surfaces) == 1


def test_breakable_decl_pieces_match_the_model(generated):
    contrib, report = generated
    for name, row in report["gore"]["breakables"]["decls"].items():
        text = (contrib / "decls/breakable" / (name + ".decl")).read_text()
        model = report["gore"]["breakables"]["models"][row["model"]]
        assert len(re.findall(r'^\t\t\d+ "', text, re.M)) == model["pieces"] == row["pieces"]
        assert f"mods/{SALT}/{row['model']}.lwo" in text
        ent = (contrib / "decls/entitydef" / (name + ".decl")).read_text()
        assert 'class = "idBreakable";' in ent and f'model = "mods/{SALT}/{name}.break";' in ent


def test_the_cannon_tip_flies_at_the_cannon_break_and_the_signature_gibs_at_the_signature_death(generated):
    contrib, _ = generated
    wound = (contrib / "decls/gorewounds/wounds/tyrant/gun_severed_left.decl").read_text()
    assert 'fxTagJoint = "arm_lower_chunk_lf_base";' in wound
    assert f'entityDef = "mods/{SALT}/breakable/tyrant/gun_tip_chunk";' in wound
    graph = (contrib / "decls/goregraph/ai/tyrant.decl").read_text()
    sig = graph[graph.index('"signature_death"'):]
    # Eternal's main-body gib spawns no piece; the signature model's own wound throws them from its tags
    assert "breakable/tyrant/signature_gibs" not in sig
    sigw = (contrib / "decls/gorewounds/wounds/tyrant/sig_death.decl").read_text()
    for leaf, tag in (("signature_gibs_gun", "gun_destructable"), ("signature_gibs_gun_tyrant_armleft_destructable", "gun_destructable"),
                      ("signature_gibs_torso", "torso_destructable"), ("signature_gibs_arm", "arm_destructable")):
        assert re.search(r'fxTagJoint = "%s";\s*entityDef = "mods/%s/breakable/tyrant/%s";' % (tag, SALT, leaf), sigw), leaf
    # the metal pieces bounce with Eternal's gore_metal sound (idBreakable.impactSoundTable)
    gun = (contrib / "decls/entitydef/breakable/tyrant/signature_gibs_gun.decl").read_text()
    assert f'impactSoundTable = "mods/{SALT}/breakable/play_metal_gore_chunk_bounce";' in gun
    snd = (contrib / "decls/impactsounds/breakable/play_metal_gore_chunk_bounce.decl").read_text()
    assert f'metalSound = "mods/{SALT}/play_metal_gore_chunk_bounce_{SALT}";' in snd
    torso = (contrib / "decls/entitydef/breakable/tyrant/signature_gibs_torso.decl").read_text()
    assert "impactSoundTable" not in torso          # gore_default names no sound
    # a wound plays its Eternal sound when it opens (2016 soundToPlay)
    assert f'soundToPlay = "mods/{SALT}/' in wound or "soundToPlay" not in wound
    corpse = (contrib / "decls/gorewounds/wounds/tyrant/sig_death.decl").read_text()
    abdomen = (contrib / "decls/gorewounds/wounds/tyrant/abdomen_chunk.decl").read_text()
    assert "play_gore_large_explosion" in corpse.split("soundToPlay", 1)[1].split(";", 1)[0]
    assert "play_gore_gib_small" in abdomen.split("soundToPlay", 1)[1].split(";", 1)[0]
    # Eternal's signature death has no upper damage bound (maxRange -1), and neither has the 2016 full body gib
    assert "minTotalDamageRequired = 50;" in sig and "maxTotalDamageRequired = -1;" in sig


def test_the_ragdoll_bounces_with_eternals_impact_sound(generated):
    """Eternal's superheavy afProperties.impactEffectTable (ragdoll_super_heavy: Play_body_fall_heavy) is 2016's
    afProperties.sndBounceTable, an impactSounds decl; without it the port inherits ragdoll/humanoid."""
    contrib, _ = generated
    ent = (contrib / "decls/entitydef/ai/demon/tyrant.decl").read_text()
    assert f'sndBounceTable = "mods/{SALT}/ragdoll/tyrant";' in ent
    snd = (contrib / "decls/impactsounds/ragdoll/tyrant.decl").read_text()
    assert snd.count(f'"mods/{SALT}/play_body_fall_heavy_{SALT}"') >= 20


def test_breakables_name_no_other_demons_asset(generated):
    contrib, report = generated
    for path in (contrib / "decls/breakable").rglob("*.decl"):
        for tok in re.findall(r"[A-Za-z0-9_./]+/[A-Za-z0-9_./]+", path.read_text()):
            low = tok.lower()
            if low.startswith("mods/"):
                continue
            # the blood decals are DOOM 2016's own (borrowed, owner 2026-11-16; doom2016.decls.blood), no demon's
            if low.startswith("textures/decals/blood_splatter/"):
                continue
            raise AssertionError(f"a breakable names game content: {tok}")   # trails, bounces, other decals: own
    for path in (contrib / "binaries").rglob("*.dmodel"):
        m = D.parse(path.read_bytes())
        for name in m.hull_materials:
            assert name in ("textures/common/collision/collision_metal", "textures/common/collision/collision_flesh")


def test_every_tyrant_material_names_a_program_stock_demons_use(generated):
    """Decision 28: the render program of every Tyrant material against the stock demons' (by kind).
    The rows the emitter or the lit-page lane must still change are listed in render_programs.known_open;
    any other row outside the stock set fails."""
    import json

    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.checks import render_programs as RP

    contrib, _ = generated
    recipe = json.loads((REPO / "mounts/doom_eternal/packages/demons/tyrant/emit.json").read_text(encoding="utf-8"))
    rows = RP.table(contrib, recipe)
    kinds = {r["kind"] for r in rows}
    assert {"body", "wound", "gib piece", "effect", "projectile model"} <= kinds
    bad = RP.violations(rows, RP.stock_effect_programs(StockIndex(_doom())))
    unexpected = [r for r in bad if RP.known_open(r) is None]
    assert not unexpected, unexpected
    assert not any(r["programs"][0] in ("outsideenv", "landscape", "skybox", "sky") for r in rows)


def test_the_decl_explosion_throws_nothing_and_the_pieces_take_eternals_caps_and_gravity(generated):
    """G6: Eternal sets each piece's velocity at the activation (the product's destructible() does it in 2016), so the
    breakable's own explosion keeps its fx and throws nothing; the caps are Eternal's Destructible_MaxLinearVelocity
    (30 m/s) and Destructible_MaxAngularVelocity (31.42 rad/s), the gravity Eternal's g_gravity (20.3073 m/s/s)."""
    from mounts.doom_eternal.eternal.rules.gore import breakables as BR
    from mounts.sdk.doom2016.units import UNITS_PER_METRE

    contrib, report = generated
    assert BR.IMPULSE_PER_FORCE == 0.0 and BR.ANGULAR_PER_SPEED == 0.0
    for name in report["gore"]["breakables"]["decls"]:
        text = (contrib / "decls/breakable" / (name + ".decl")).read_text()
        ex = re.search(r"explosion \{([^}]*)\}", text).group(1)
        assert re.search(r"\bimpulse\s+0\b", ex) and re.search(r"\bangular\s+0\b", ex), name
        assert "maxLinearVelocity\t\t%.6f" % (30.0 * UNITS_PER_METRE) in text
        assert "maxAngularVelocity\t\t31.420000" in text
        assert "gravity\t\t\t\t\t0.000000 0.000000 %.6f" % (-20.3073 * UNITS_PER_METRE) in text


def test_every_breakable_carries_its_eternal_activation_for_the_brain(generated):
    """Each 2016 breakable's spec (destructible_spec): the Tyrant's living chunks are angel wings 3..8 m/s, limitAngles
    20/60, positional, in the owner's frame, the force z 3 at 8 m/s and 2 rad/s, ignoring the hit; the signature gun's
    pieces are spherical 10..16 m/s with restrictBottomAngle 60 and take the hit."""
    from mounts.sdk.doom2016.units import UNITS_PER_METRE

    contrib, report = generated
    specs = report["gore"]["breakables"]["destructibles"]
    assert set(specs) == set(report["gore"]["breakables"]["decls"])
    chest = specs["breakable/tyrant/chest_chunk_left"]
    assert chest["ignore_external"] and len(chest["pieces"]) == 4
    assert abs(chest["max_speed"] - 30 * UNITS_PER_METRE) < 0.01 and chest["max_spin"] == 31.42
    p = chest["pieces"][0]
    assert p["preset"] == 4 and p["pitch"] == 20 and p["yaw"] == 60 and p["owner"] and not p["random"]
    assert abs(p["min"] - 3 * UNITS_PER_METRE) < 0.01 and abs(p["max"] - 8 * UNITS_PER_METRE) < 0.01
    assert (p["spin_min"], p["spin_max"]) == (3, 8) and p["dir"] == [0.0, 0.0, 3.0] and p["spin"] == 2
    assert abs(p["speed"] - 8 * UNITS_PER_METRE) < 0.01
    gun = specs["breakable/tyrant/signature_gibs_gun"]
    assert not gun["ignore_external"] and {q["preset"] for q in gun["pieces"]} == {3}
    assert {q["bottom"] for q in gun["pieces"]} == {60}
    assert all(abs(q["max"] - 16 * UNITS_PER_METRE) < 0.01 for q in gun["pieces"])
    # the emitter's Lua table for the brain
    from mounts.doom_eternal.eternal.emit.emitter import destructibles_lua

    lua = destructibles_lua(specs)
    assert lua.startswith("-- Generated by doomforge.eternal.emit ") and lua.rstrip().endswith("}")
    assert '["breakable/tyrant/chest_chunk_left"] = { ignore_external = true, max_speed = ' in lua
    assert "owner = true, pitch = 20" in lua and "preset = 4" in lua


def test_the_activation_spec_reads_the_preset_data_and_falls_back_to_the_global():
    from mounts.doom_eternal.eternal.rules.gore.destructibles import decl_motion, destructible_spec
    from mounts.sdk.core.decl.decltext import parse

    base = parse('{ edit = { globalAttribs = { impactTable = "impacteffect/breakables/gore_default"; } '
                 'globalForce = { linearDirection = { z = 3; } linearSpeed = 8; angularSpeed = 2; } '
                 'globalPresetData = { preset = "IMPULSE_ANGEL_WINGS"; minForce = 1.5; maxForce = 3; '
                 'angelWingsData = { limitAngles = { pitch = 20; yaw = 60; } inheritParentTransform = true; } } '
                 'removalTime = 2000; } }')
    decl = parse('{ inherit = "destructible/gore_base"; edit = { discreteAnimation = "m"; '
                 'flags = "DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE"; globalPresetData = { preset = "IMPULSE_ANGEL_WINGS"; '
                 'minForce = 3; maxForce = 8; angelWingsData = { limitAngles = { pitch = 20; yaw = 60; } '
                 'changeDirRandomly = false; inheritParentTransform = true; } } pieces = { num = 1; item[0] = { '
                 'name = "geo_2"; activateInfo = { presetData = { preset = "IMPULSE_SPHERICAL"; minForce = 7; '
                 'maxForce = 9; sphereData = { restrictBottomAngle = 90; } } } } } } }')
    model, motions, glob = decl_motion(decl, [base])
    spec = destructible_spec(["geo_1", "geo_2"], motions, glob)
    assert model == "m" and spec["ignore_external"]
    a, b = spec["pieces"]
    assert a["preset"] == 4 and a["spin_min"] == 3 and a["owner"] and a["dir"] == [0.0, 0.0, 3.0]
    # a listed piece is activated by its own entry: no force block, no force (not the global one)
    assert b["preset"] == 3 and b["bottom"] == 90 and b["spin_max"] == 9 and b["dir"] == [0.0, 0.0, 0.0]
    assert b["speed"] == 0 and b["spin"] == 0


def test_a_breakable_fades_eternals_removal_time_after_its_pieces_stop():
    """R-ST1: 2016 starts a breakable's fade fadeDelay after the break (VK FUN_14079e840) and stops its pieces at
    maxSimulationTime (FUN_14079efa0); Eternal removes them removalTime after they go inactive. The 500 ms gun had
    faded 0.5 s after the break, in flight."""
    from mounts.doom_eternal.eternal.rules.gore import breakables as BR

    gun = BR.entity_def("breakable/x/gun", 500.0)
    assert gun.scalar("edit", "fadeDelay") == "3.5" and BR.simulation_s(500.0) == 3.0
    assert BR.entity_def("breakable/x/chunk", 2000.0).scalar("edit", "fadeDelay") == "5"
    assert BR.fade_delay_s(5000.0) == BR.simulation_s(5000.0) + 5.0 == 11.0
