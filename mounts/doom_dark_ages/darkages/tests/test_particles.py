from collections import Counter
from pathlib import Path
import struct

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.read.image import raw_mip, read_mip
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, stage_material
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as mounted:
        yield mounted


def test_interleaved_stages_preserve_source_cycles_and_offsets():
    props = parse('{ cpuSpawnRate={baseValue=8;} lifeTime={baseValue=1;} emissionTime=.25; cycles=6; timeOffset=.1; }')
    out = Node("", children=[])
    particles._timing(out.ensure("systemProperties"), props)
    result = []
    for row in particles._cycle_rows(out, props):
        s = row.get("systemProperties")
        assert s.scalar("totalParticles") == "2"
        assert s.scalar("spawnBunching") == "1"
        cycle = float(s.scalar("particleLife","val1")) + float(s.scalar("deadTime","val1",default="0"))
        result.extend(float(s.scalar("timeOffset")) + i*cycle for i in range(int(s.scalar("cycles"))))
    assert sorted(result) == pytest.approx([.1+i*.25 for i in range(6)])


def test_mounted_hard_particle_keeps_coverage_and_explicit_world_distance(catalog, tmp_path):
    from mounts.doom_dark_ages.darkages.particle_colour import rendering_stages
    from mounts.sdk.doom2016.graphics.looks import parse_particle_look

    with SOURCE.open("game/dlc/m18_cosmic_maze/m18_cosmic_maze") as mounted:
        stage, = rendering_stages(edit(mounted, "particle", "env_ambient/dust_motes_l_cosmic"))
        assert stage.scalar("rendering", "softParticleAlphaScale") == "0"
        row, _ = particles._stage(mounted, stage, "mote", tmp_path, [], {})
    assert row.scalar("colorAttributes", "softParticleAlphaScale") == "1"
    material = unquote(row.scalar("systemProperties", "material"))
    look = parse_particle_look((tmp_path / (material + ".decl")).read_text())
    assert look.softdistance == 0


@pytest.mark.parametrize("state, name, expected", [
    ("pe_attack_state","flame_left_jaw",13.948245), ("pe_alert_state","mouth_flame",253.230526),
])
def test_mounted_unlit_particle_keeps_linear_emission_and_independent_coverage(catalog,state,name,expected):
    from mounts.doom_dark_ages.darkages.particle_colour import rendering_stages
    from mounts.sdk.doom2016.graphics.looks import parse_particle_look

    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        source = edit(catalog, "particle", "character/lostsoul_pain/" + state)
        instance = next(i for i in items(source.get("instances")) if unquote(i.scalar("name")) == name)
        stage = rendering_stages(source)[int(instance.scalar("stageIndex"))]
        row, _ = particles._stage(catalog, stage, name, folder, [], {})
        path = unquote(row.scalar("systemProperties","material")) + ".decl"
        look = parse_particle_look((folder/path).read_text())
        assert look.glow == pytest.approx(expected, abs=.000001)
        assert look.coverage == (1.5,1.)


@pytest.mark.parametrize("state", ["pe_angry_state", "pe_attack_state"])
def test_source_jaw_mesh_keeps_independent_axes_and_original_uvs(catalog, state):
    source = edit(catalog, "particle", "character/lostsoul_pain/" + state)
    instances = dict((unquote(i.scalar("name")), int(i.scalar("stageIndex")))
                     for i in items(source.get("instances")) if i.scalar("stageIndex") is not None)
    with paths.work_directory() as dest:
        for side, sign in (("left", 1), ("right", -1)):
            name = f"flame_{side}_jaw"
            stage = items(source.get("stages"))[instances[name]]
            assert stage.scalar("size", "size", "baseValue") == "4"
            row, _ = particles._stage(catalog, stage, name, dest, [], {})
            assert row is not None
            sizes = row.find("size", "size")
            assert [float(sizes.scalar(f"size[{i}]", "val0")) for i in range(3)] == [1., 2., -6.]
            assert row.scalar("orientation", "type") == '"POR_XYZ"'
            assert row.scalar("texAnimationGPU", "startFrame") == "-32768"
            assert row.scalar("texAnimation", "useFrameBlending") == "true"
            angles = [float(row.scalar("initialRotation", "initialAngle", f"initialAngle[{i}]", "val0")) for i in range(3)]
            np.testing.assert_allclose(angles, [sign * 120.69103, 15.26349, sign * 70.540201], atol=.0001)
            offsets = row.find("offset", "offset")
            origin = [float(offsets.scalar(f"offset[{i}]", "val0")) for i in range(3)]
            np.testing.assert_allclose(origin, np.array([-.5, sign, .15]) * metres_to_units(1.))
            original = catalog.body(catalog.find("staticParticleModel", unquote(stage.scalar("systemProperties", "staticData"))))
            cooked = (dest / Path(unquote(row.scalar("systemProperties", "staticData"))).with_suffix(".pmodel")).read_bytes()
            assert struct.unpack_from(">I", original, 4)[0] == struct.unpack_from(">I", cooked, 8)[0] == 108
            for v in range(108):
                src, dst = 8 + 80*v, 12 + 48*v
                original_xyz = np.array(struct.unpack_from(">3f", original, src))
                np.testing.assert_allclose(struct.unpack_from(">3f", cooked, dst), original_xyz * metres_to_units(1.))
                assert original[src+32:src+40] == cooked[dst+12:dst+20]
                assert original[src+20:src+32] == cooked[dst+20:dst+32]


@pytest.mark.parametrize("state", ["pe_angry_state", "pe_attack_state"])
def test_emitter_sprite_preserves_source_horn_plane_and_stretch(catalog, state):
    system = edit(catalog, "particle", "character/lostsoul_pain/" + state)
    horns = [i for i in items(system.get("instances")) if unquote(i.scalar("name")).endswith("_horn")]
    assert len(horns) == 2
    with paths.work_directory() as folder:
        for inst in horns:
            stage = items(system.get("stages"))[int(inst.scalar("stageIndex"))]
            assert float(stage.scalar("size", "stretch", "baseValue")) == .75
            row, limits = particles._stage(catalog, stage, unquote(inst.scalar("name")), folder, [], {})
            assert "size.stretch" not in limits
            assert row.get("texAnimationGPU") is None
            assert row.scalar("orientation", "type") == '"POR_XYZ"'
            width = float(row.scalar("size", "size", "size[0]", "val0"))
            ratio = float(row.scalar("size", "aspectRatio", "val0"))
            np.testing.assert_allclose([width, width*ratio], metres_to_units(1.)*np.array([1.5, 2.]))
            slots = [float(row.scalar("initialRotation", "initialAngle", f"initialAngle[{i}]", "val0")) for i in range(3)]
            np.testing.assert_allclose(slots, [-90., 120., 0.], atol=1e-6)
            mat = (folder / (unquote(row.scalar("systemProperties", "material")) + ".decl")).read_text()
            assert "viewanglefade\t0\n" in mat


def test_immortal_particle_inherits_owner_window_without_resetting_flipbook(catalog):
    name = "character/lostsoul_pain/pe_angry_state"
    with paths.work_directory() as dest:
        variants = []
        for timing in ((2., 1., None), (20., 0., None), None, (2., 1., None)):
            rows = []
            particles._particle(catalog, dest, name, False, .66, rows, owner_timing=timing)
            row = next(row for row in rows if row.get("particleParms"))
            variants.append(unquote(row.scalar("particleParms", "declPrt")))
        assert len(set(variants)) == 3 and variants[0] == variants[-1]
        for path, duration in zip(variants, (3., 20., 1., 3.), strict=True):
            declaration = parse((dest/(path+".decl")).read_text()).get("edit")
            picked = {unquote(s.scalar("stageName")):s for s in items(declaration.get("stages"))
                      if unquote(s.scalar("stageName")).endswith(("_jaw", "_horn"))}
            assert len(picked) == 4
            for stage in picked.values():
                props = stage.get("systemProperties")
                assert int(props.scalar("cycles")) == (0 if duration == 1 else 1)
                assert int(props.scalar("totalParticles")) == 1
                assert [float(props.scalar("particleLife", key)) for key in ("val0", "val1")] == [duration, duration]
                assert stage.scalar("texAnimation", "startFrame") == "-1"
                assert stage.scalar("texAnimation", "rate", "val0") == "32"


@pytest.mark.parametrize("change", ["child", "quantity", "expired", "normalized", "motion"])
def test_owner_window_leaves_duration_dependent_particles_on_their_original_clock(change):
    stage = parse('{ systemProperties={immortal=true;space="PSPACE_TYPE_EMITTER_SPACE";cpuSpawnRate={baseValue=1;}} }')
    props = stage.get("systemProperties")
    if change == "child":
        stage.ensure("spawnChildren").ensure("spawns").set("num", "1")
    elif change == "quantity":
        props.get("cpuSpawnRate").set("baseValue", "2")
    elif change == "expired":
        props.set("expireAtEndOfCycle", "true")
    elif change == "normalized":
        stage.ensure("texture").ensure("animation").set("type", '"PANIM_TYPE_CYLE"')
    else:
        stage.ensure("size").ensure("size").ensure("modifiers").set("num", "1")
    row = parse("{ systemProperties={ cycles=0; } }")
    assert not particles._hold_single_particle(stage, row, 12.)
    assert row.get("systemProperties").scalar("cycles") == "0"


@pytest.mark.parametrize("name,duration", [
    ("weapons/spear/spear_head_outer_glow_3p", 2000),
    ("character/generic/generic_blood_spray_stab_large", 750),
    ("character/baron/fire_ball_impact", 1966),
])
def test_renderer_receives_source_system_bounds_and_duration(catalog, name, duration):
    source = edit(catalog, "particle", name)
    with paths.work_directory() as folder:
        rows = []
        receipt = particles._particle(catalog, folder, name, False, 1., rows)
        output = next(row for row in rows if row.get("particleParms"))
        path = unquote(output.scalar("particleParms", "declPrt")) + ".decl"
        particle = parse((folder / path).read_text()).get("edit")
        assert int(particle.scalar("maxSystemDuration")) == duration
        source_stages = items(source.get("stages"))
        source_gun = {unquote(i.scalar("name")) for i in items(source.get("instances"))
                      if i.scalar("stageIndex") is not None
                      and source_stages[int(i.scalar("stageIndex"))].scalar("rendering", "gunParticle") == "true"}
        for target_stage in items(particle.get("stages")):
            stage_name = unquote(target_stage.scalar("stageName")).split("~")[0]
            assert (target_stage.scalar("systemProperties", "drawNear") == "true") == (stage_name in source_gun)
        if name == "weapons/spear/spear_head_outer_glow_3p":
            limits = receipt[0]["source_controls"]
            assert limits["systemProperties.immortal"] is True
            assert "systemProperties.alignment" not in limits
            assert items(particle.get("stages"))[0].scalar("orientation", "type") == '"POR_XYZ"'
            assert float(limits["emissive"]["scale"]["baseValue"]) == pytest.approx(1.1)
            pivot = limits["pivot"]["spriteOffsets"]["item[0]"]
            assert float(pivot["y"]["baseValue"]) == pytest.approx(.78)
        for corner in ("b[0]", "b[1]"):
            for axis in "xyz":
                original = float(source.scalar("estSpawnbounds", "b", corner, axis))
                assert float(particle.scalar("bounds", "b", corner, axis)) == pytest.approx(metres_to_units(original))


def test_cinematic_liquid_preserves_the_mounted_flipbooks_and_launch(catalog):
    name = "character/generic/generic_blood_spray_stab_large"
    source = items(edit(catalog, "particle", name).get("stages"))
    with paths.work_directory() as dest:
        rows = []
        stages = particles._particle(catalog, dest, name, False, 1., rows)
        assert [s["status"] for s in stages] == ["native-particle", "native-particle"]
        assert rows[0].get("looping") is None
        target = parse((dest / (unquote(rows[0].scalar("particleParms", "declPrt")) + ".decl")).read_text())
        for i, (src, stage) in enumerate(zip(source, items(target.find("edit", "stages")), strict=True)):
            assert int(stage.scalar("systemProperties", "cycles")) == 1
            assert int(stage.scalar("texAnimation", "numColumns")) == (4, 8)[i]
            launch = stage.find("acceleration", "acceleration", "acceleration[0]")
            assert float(launch.scalar("val0")) == 0.
            assert float(launch.scalar("val1")) == pytest.approx(metres_to_units((3, 2)[i]))
            material = (dest / (unquote(stage.scalar("systemProperties", "material")) + ".decl")).read_text()
            assert "stageprogram\tliquidhighq" in material
            image = next(line.split()[1] for line in material.splitlines() if line.startswith("transmap\t"))
            cooked = bimage.parse((dest / Path(image).with_suffix(".bimage")).read_bytes())
            parms = edit(catalog, "material2", unquote(src.scalar("systemProperties", "material"))).get("Parms")
            asset = particles._source_image(catalog, unquote(parms.scalar("particletexturemap", "filePath")), "bc5")
            assert cooked.fmt == 25 and (cooked.width, cooked.height) == (2048, 2048)
            for mip in cooked.mips:
                assert mip.data == raw_mip(catalog, asset, mip.width)[2]


def test_swipe_uses_stock_ribbon_action_and_original_texture_channels(catalog):
    base = "character/baron/baron_attack_fireball_flames"
    source = edit(catalog, "particle", base)
    stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    native = parse(stock.read("generated/decls/fx/fx/creatures/baron.decl").decode())
    action = next(row for row in items(native.find("edit", "editEvents")) if row.scalar("name") == '"swipe_right_ribbon"')
    assert action.scalar("tagNames","item[0]") == '"fx_hand_right"'
    assert action.scalar("originType") == '"FX_ORG_TRACK_POS"'
    with paths.work_directory() as dest:
        rows = []
        receipt = particles._particle(catalog,dest,base,True,1.,rows)
        ribbons = [row for row in rows if row.scalar("type") == action.scalar("type")]
        assert [unquote(r.scalar("name")) for r in ribbons] == ["swipe1","swipe2"]
        for row, index in zip(ribbons, (2,4), strict=True):
            src = items(source.get("stages"))[index]
            out = parse((dest / (unquote(row.scalar("ribbonParms","declRibbon"))+".decl")).read_text()).get("edit")
            assert int(out.scalar("duration")) == round(float(src.scalar("systemProperties","lifeTime","baseValue")) * 1000)
            assert out.scalar("helix", "radius") == "-84004"
            assert out.scalar("helix", "distortion0", "y") == src.scalar("ribbon", "numKnots")
            assert out.scalar("helix", "distortion1", "x") == src.scalar("ribbon", "subDivisions")
            assert float(out.scalar("helix", "distortion0", "x")) == 1000 * float(src.scalar("ribbon", "maxRevealDuration"))
            mat = edit(catalog,"material2",unquote(src.scalar("systemProperties","material"))).get("Parms")
            img = particles._source_image(catalog,unquote(mat.scalar("particletexturemap","filePath")),
                  unquote(mat.scalar("particletexturemap","options","format")).lower().removeprefix("fmt_"))
            text = (dest / (unquote(out.scalar("material"))+".decl")).read_text()
            im = next(line.split()[1] for line in text.splitlines() if line.startswith("transmap"))
            cooked = bimage.parse((dest / Path(im).with_suffix(".bimage")).read_bytes())
            original = np.asarray(read_mip(catalog,img, max(cooked.width,cooked.height)).convert("RGBA")).astype(int)
            result = np.array(bimage.decode_mip(cooked.mips[0].data,cooked.width,cooked.height,cooked.fmt))
            result = result.reshape(cooked.height,cooked.width,4)
            assert np.median(abs(original[:,:,0] - result[:,:,0])) <= 3
            assert np.percentile(abs(original[:,:,1] - result[:,:,3]), 99) <= 4
        assert Counter(r["status"] for r in receipt) == {"native-ribbon":2,"native-particle":2,"native-light":1}
        original_refs = [unquote(row.scalar("ribbonParms", "declRibbon")) for row in ribbons]
        for tint in ([.01, 1., .04, .69], [1., .01, .04, .88]):
            colored = []
            particles._particle(catalog, dest, base, True, 1., colored, instance_color=tint)
            for row, original in zip((r for r in colored if r.get("ribbonParms")), original_refs, strict=True):
                ref = unquote(row.scalar("ribbonParms", "declRibbon"))
                assert ref != original and row.get("color") is None
                gains = []
                for path in (original, ref):
                    decl = parse((dest / (path + ".decl")).read_text())
                    material = (dest / (unquote(decl.scalar("edit", "material")) + ".decl")).read_text()
                    line = next(s for s in material.splitlines() if s.startswith("color2\t"))
                    gains.append(np.fromstring(line.split("{")[1].split("}")[0], sep=","))
                np.testing.assert_allclose(gains[1], gains[0] * tint)
        receipt = particles._particle(catalog,dest,"character/hellknight/swipe_ribbon",True,1.,[])
        assert [r["status"] for r in receipt] == ["native-ribbon","native-ribbon"]
        assert "distortion" in receipt[0]["source_controls"]


def test_ribbon_sampler_repeat_preserves_normalized_length_and_authored_uv_scale(catalog):
    from mounts.doom_dark_ages.darkages.particle_ribbon import convert

    source = edit(catalog, "particle", "character/baron/baron_attack_fireball_flames")
    smoke, wisps = [s for s in items(source.get("stages")) if s.get("ribbon")]
    assert smoke.scalar("texture", "textureRepeat") is None
    assert wisps.scalar("texture", "textureRepeat") == "true"
    assert all(s.find("texture", "ribbon") is None for s in (smoke, wisps))
    for stage in (smoke, wisps):
        for scale in (1., 2.):
            decl, material, _ = convert(stage, "trail.tga", scale, False, {})
            assert decl.scalar("edit", "textureRepeat") == "false"
            assert decl.find("edit", "textureRepeatDistance") is None
            assert "tiling\t{ 1, 1, 0, 0 }" in material
    tiled = wisps.copy()
    tiled.ensure("texture").ensure("u").ensure("scale").set("baseValue", "2")
    _, material, _ = convert(tiled, "trail.tga", 1., False, {})
    assert "tiling\t{ 2, 1, 0, 0 }" in material


def test_linked_squid_swipe_attaches_to_the_projectile_for_its_native_lifetime(catalog):
    name = "character/hell_squid/squid_attack_proctile_buckshot"
    with paths.work_directory() as dest:
        rows = []
        audit = particles._particle(catalog, dest, name, True, 1., rows)
        stage = next(s for s in audit if s["stage"] == "swipe")
        assert stage["status"] == "native-ribbon" and stage["source_controls"]["linked_cycles"]["knots_per_second"] == 10
        row = next(r for r in rows if r.scalar("name") == '"swipe"')
        assert row.scalar("type") == '"FX_RIBBON"' and row.scalar("originType") == '"FX_ORG_TRACK_POS"'
        assert row.scalar("startCondition", "item[0]") == '"FX_PROJECTILE_LAUNCH"'
        assert [r.value for r in items(row.get("stopCondition"))] == ['"FX_PROJECTILE_EXPLODE"', '"FX_PROJECTILE_STOP"']
        decl = parse((dest / (stage["declaration"] + ".decl")).read_text()).get("edit")
        assert int(decl.scalar("duration")) == 350
        assert float(decl.scalar("startWidth")) == pytest.approx(metres_to_units(3))
        material = (dest / (unquote(decl.scalar("material")) + ".decl")).read_text()
        assert "factor\t1\n" in material and "color2\t{ 10, 10, 10, 0.60000002 }" in material
        assert "textureRepeat" in [c.key for c in decl.children]
        assert next(s for s in material.splitlines() if s.startswith("colour")).endswith(", 0.5 }")
        assert next(s for s in material.splitlines() if s.startswith("deathcolour")).endswith(", 0 }")


def test_conditional_parry_hand_light_and_curve_owners(catalog):
    with paths.work_directory() as dest:
        for side in ("left","right"):
            hand = "character/generic/parry_attack_hand_"+side
            rows = []
            audit = particles._particle(catalog,dest,hand,False,1.,rows,posed_points=True)
            assert Counter(r["status"] for r in audit) == {"native-particle":5,"animated-ribbon":1}
            strand = next(r["path"] for r in audit if r["status"] == "animated-ribbon")
            assert strand["kind"] == "particle_knots" and strand["knots"] == 4 and strand["strands"] == 2
            assert (strand["subdivisions"], strand["life"], strand["reveal"]) == pytest.approx((6, .3, 3))
            assert strand["speed"] == pytest.approx(metres_to_units(3))
            emitter = parse((dest/(strand["emitter"]+".decl")).read_text())
            ref = unquote(emitter.scalar("edit", "declRibbon"))
            material = unquote(parse((dest/(ref+".decl")).read_text()).scalar("edit", "material"))
            lines = (dest/(material+".decl")).read_text().splitlines()
            assert "factor\t1" in lines and "color2\t{ 11, 11, 11, 1 }" in lines
            tex = next(line.split()[1] for line in lines if line.startswith("transmap"))
            cooked = bimage.parse((dest/Path(tex).with_suffix(".bimage")).read_bytes())
            mask = np.array(bimage.decode_mip(cooked.mips[0].data, cooked.width, cooked.height, cooked.fmt))
            mask = mask.reshape((cooked.height, cooked.width, 4))[:,:,3]/255.
            asset = particles._source_image(catalog, "effect/texture/misc/plasma_wisps_beam_scroll.tga", "bc5")
            original = np.asarray(read_mip(catalog, asset, 256))[:,:,1] / 255.
            expected = np.rot90(np.clip((original-.8)/.2, 0., 1.), -1)
            assert np.quantile(abs(mask-expected), .99) < .065
            assert np.mean(mask > .1) == pytest.approx(np.mean(expected > .1), abs=.003)
            decl = parse((dest / (unquote(rows[0].scalar("particleParms","declPrt"))+".decl")).read_text()).get("edit")
            tables = [unquote(r.value) for r in items(decl.get("tableDecls"))]
            assert tables and all((dest/(ref+".decl")).is_file() for ref in tables)
            glow = next(row for row in items(decl.get("stages")) if row.scalar("stageName") == '"stage"')
            assert float(glow.scalar("offset","offset","offset[2]","val0")) == pytest.approx(metres_to_units(.7))
            assert glow.scalar("size","size","size[2]","val1") is not None
            assert 'glow' in (dest/(unquote(glow.scalar("systemProperties","material"))+".decl")).read_text()
            red = glow.find("colorAttributes","baseColor","baseColor[0]")
            green = glow.find("colorAttributes","baseColor","baseColor[1]")
            assert tables[int(red.scalar("tableIdx"))] != tables[int(green.scalar("tableIdx"))]
            energy = next(row for row in items(decl.get("stages"))
                          if "bfg_noisy_energy" in row.scalar("systemProperties", "material"))
            mat = (dest / (unquote(energy.scalar("systemProperties","material")) + ".decl")).read_text()
            image = next(line.split()[1] for line in mat.splitlines() if line.startswith("transmap\t"))
            cooked = bimage.parse((dest / Path(image).with_suffix(".bimage")).read_bytes())
            p = edit(catalog, "material2", "effect/misc/bfg_noisy_energy").get("Parms")
            original = particles._source_image(catalog, unquote(p.scalar("particletexturemap","filePath")), "bc5")
            assert (cooked.width, cooked.height, cooked.fmt) == (2048, 256, 25)
            assert int(energy.scalar("texAnimation","numColumns")) == 8
            for mip in cooked.mips:
                assert mip.data == raw_mip(catalog, original, mip.width)[2]
            ribbons = []
            unsupported = particles._particle(catalog,dest,"character/generic/helix_arm_"+side,True,1.,ribbons)
            assert not ribbons and all(r["curves"] for r in unsupported)
        unbound = particles._particle(catalog, dest, hand, True, 1., [])
        assert any(r.get("status") == "source-only" and "pose-bound" in r["reason"] for r in unbound)
        lamps = []
        particles._particle(catalog,dest,"character/generic/parry_attack_light",True,1.,lamps)
        light, = lamps
        assert light.scalar("duration") is None
        assert float(light.scalar("lightParms","radius","x")) == pytest.approx(metres_to_units(4))
        assert float(light.scalar("lightParms","intensity")) == 10.
        assert [float(light.scalar("color",k)) for k in "xyz"] == pytest.approx([.596077979,1.,.325489998])


def test_pose_bound_helix_matches_the_source_opacity_at_each_mip(catalog):
    asset = particles._source_image(catalog, "effect/texture/misc/plasma_wisps_beam_scroll.tga", "bc5")
    with paths.work_directory() as dest:
        for side in ("left", "right"):
            name = "character/generic/helix_arm_" + side
            source = items(edit(catalog, "particle", name).get("stages"))
            curves = {unquote(s.scalar("parmSplinePath", "curves", "item[0]", "curve", "name")): ["arm", "hand"]
                      for s in source}
            stages = particles._particle(catalog, dest, name, True, 1., [], curves=curves)
            for s, row in zip(source, stages, strict=True):
                factor = float(s.scalar("color", "erosion", "factor", "baseValue"))
                assert row["status"] == "animated-ribbon" and factor == pytest.approx(.7)
                assert s.scalar("texture", "rotation") == '"PTEXTURE_ROTATE_90_CW"'
                ribbon = parse((dest / (row["declaration"] + ".decl")).read_text())
                material = (dest / (unquote(ribbon.scalar("edit", "material")) + ".decl")).read_text()
                repeats = float(s.scalar("texture", "u", "scale", "baseValue", default="1"))
                assert f"tiling\t{{ {repeats:g}, 1, 0, 0 }}" in material
                tex = next(line.split()[1] for line in material.splitlines() if line.startswith("transmap"))
                cooked = bimage.parse((dest / Path(tex).with_suffix(".bimage")).read_bytes())
                assert [(m.width, m.height) for m in cooked.mips[:2]] == [(256, 256), (128, 128)]
                for m in cooked.mips:
                    src = np.asarray(read_mip(catalog, asset, max(m.width, m.height)), dtype=float) / 255.
                    expected = np.rot90(np.clip((src[:, :, 1] + factor - 1) / factor, 0., 1.), -1)
                    pixels = np.array(bimage.decode_mip(m.data, m.width, m.height, cooked.fmt))
                    actual = pixels.reshape(m.height, m.width, 4)[:, :, 3] / 255.
                    assert np.mean(abs(actual - expected)) < (.002 if m.level < 2 else .02)


def test_particle_light_uses_its_stage_age_and_transformed_offset(catalog):
    import re
    from mounts.doom_dark_ages.darkages import particle_light
    from mounts.doom_dark_ages.darkages.ribbon_path import _radius_curve
    cases = [("baron_attack_fireball_flames", 10., "y", .4),
             ("fire_ball_impact", 250., "z", 1.), ("fire_ball_king_impact", 500., "z", 1.)]
    with paths.work_directory() as folder:
        for name, gain, axis, offset in cases:
            stages = items(edit(catalog, "particle", "character/baron/" + name).get("stages"))
            source = next(stage for stage in stages if stage.get("light"))
            row = Node("", children=[])
            assert not particle_light.configure(catalog, source, 1.2, folder, row)
            assert float(row.scalar("offset", axis)) == pytest.approx(metres_to_units(offset) * 1.2)
            table = (folder / (unquote(row.scalar("lightParms", "intensityTable")) + ".decl")).read_text()
            samples = [[float(k),float(v)] for k,v in re.findall(r"([\d.e+-]+):([\d.e+-]+)",table)]
            curve = _radius_curve(catalog, "effect/noise/fast_flicker") if "flames" in name else [(0,1), (1,0)]
            np.testing.assert_allclose(samples, [(t, v*gain) for t, v in curve], rtol=1e-7)


@pytest.mark.parametrize("radius", [4., 7.2, 9.6])
def test_point_light_keeps_metric_radius_and_falloff(radius):
    from PIL import Image
    from mounts.doom_dark_ages.darkages import point_falloff

    with paths.work_directory() as dest:
        material, profile = point_falloff.write(dest, radius)
        assert profile["target_axis_extent_m"] == radius
        assert profile["normalized_rms"] < .036
        assert profile["maximum_error"] < .11
        assert profile["maximum_outside_source_radius"] < .004
        program = (dest / (material + ".decl")).read_text()
        ref = "images/" + profile["atlas"].removeprefix("atlases/lights/").removesuffix(".bimage") + ".tga"
        assert program.count('"' + ref + '"') == 2
        atlas = bimage.parse((dest / profile["atlas"]).read_bytes())
        assert atlas.fmt == 24 and [m.width for m in atlas.mips] == [128,64,32,16,8,4]
        mip = atlas.mips[0]
        tex = np.asarray(Image.frombytes("L",(128,128),mip.data,"bcn",4))/255.
        xy = (np.arange(64)+.5)/64.
        expected = point_falloff.source_response(xy*radius, radius)
        np.testing.assert_allclose(tex[63,64:]**2, expected, atol=.035)


def test_hand_erosion_keeps_original_peak_mask(catalog):
    source = items(edit(catalog,"particle","character/generic/parry_attack_hand_left").get("stages"))
    with paths.work_directory() as dest:
        rows = []
        particles._particle(catalog,dest,"character/generic/parry_attack_hand_left",True,1.,rows)
        particle = parse((dest / (unquote(rows[0].scalar("particleParms","declPrt"))+".decl")).read_text())
        emitted = items(particle.find("edit","stages"))
        for original, stage, coverage in zip(source[:3],emitted[:3],[.03537,.08263,.03456],strict=True):
            material = (dest / (unquote(stage.scalar("systemProperties","material"))+".decl")).read_text()
            assert "erosion\t\tyes" in material or any(l.split()==["erosion","yes"] for l in material.splitlines())
            assert stage.find("genericParm","genericParm","genericParm[1]").get("tableIdx")
            mat = edit(catalog,"material2",unquote(original.scalar("systemProperties","material"))).get("Parms")
            image = particles._source_image(catalog,unquote(mat.scalar("particletexturemap","filePath")),"bc5")
            green = np.asarray(read_mip(catalog,image,2048))[:,:,1]/255.
            factor = float(original.scalar("color","erosion","factor","baseValue"))
            mask = np.clip((green+factor-1.)/factor,0.,1.)
            assert (mask>.005).mean() == pytest.approx(coverage,abs=.0001)
            assert (mask>.005).mean() < .11*(green>.005).mean()


def test_source_size_reset_and_point_launch_use_native_units(catalog):
    from mounts.doom_dark_ages.darkages import particle_kinematics, particle_stage
    from mounts.sdk.doom2016.effects.particle_motion import read
    source = parse('{velocityCone={speed={baseValue=2;} pitchAngle={baseValue=90;} yawAngle={baseValue=90;}}}')
    target = Node("",children=[])
    target.ensure("systemProperties")
    with paths.work_directory() as dest:
        _, _, controls = particle_stage.attributes(source,target,None,[],dest,{},catalog)
        particle_kinematics.apply(source,target,None,{},controls)
    motion = read(target)
    assert motion.uniform_volume and motion.cone_speeds == pytest.approx([metres_to_units(2)]*2)
    assert motion.cone_angles == pytest.approx([np.pi/2]*2)
    assert float(target.scalar("size","size","size[0]","val0")) == pytest.approx(metres_to_units(.02))


def test_shield_contact_emits_the_original_forward_spray(catalog):
    from mounts.sdk.doom2016.effects import particle_motion as pm

    name = "weapons/shield/shield_parry_success"
    source = items(edit(catalog, "particle", name).get("stages"))[0]
    assert source.scalar("velocityCone", "axis", "x") == "1"
    assert source.scalar("velocityCone", "axis", "z") == "0"
    with paths.work_directory() as dest:
        audit = particles._particle(catalog, dest, name, False, 1., [])
        sparks, = [row for row in audit if row["stage"] == "sparks_"]
        assert not {"velocityCone", "velocity.alignWithEmitter", "size.alignmentStretch"} & sparks["source_controls"].keys()
        decl = parse((dest / (sparks["target_particle"] + ".decl")).read_text())
        rows = [s for s in items(decl.find("edit", "stages")) if unquote(s.scalar("stageName")) in sparks["target_stage_names"]]
        assert len(rows) == 2 and sum(int(s.scalar("systemProperties", "totalParticles")) for s in rows) == 200
        for stage in rows:
            flux = pm.read(stage)
            assert flux.cone_angles == pytest.approx([np.deg2rad(42.)]*2, abs=1e-6)
            assert flux.cone_angle_span == pytest.approx([np.deg2rad(36.)]*2, abs=1e-6)
            assert flux.cone_speeds == pytest.approx([metres_to_units(n) for n in (-3.3, -2.7)])
            assert flux.stretch * metres_to_units(3) == pytest.approx(4.5, abs=.0001)
            assert float(stage.scalar("offset", "offset", "offset[0]", "val0")) == pytest.approx(metres_to_units(.2))
            assert stage.get("acceleration") is None
            # Original shader columns for axis +X are (0,0,-1), (0,1,0), (1,0,0).
            for seed in range(256):
                uniform = pm.uniform
                pitch, yaw = np.deg2rad([42 + 36*uniform(seed, 0x7ffffffb, i) for i in (0, 1)])
                mid = (pitch + yaw)/2
                phi = 2*np.pi*uniform(seed, 0x7ffffffd, 0)
                r = np.sqrt(uniform(seed, 0x7ffffffd, 1))*np.sin(mid)
                sampled = np.array([-mid*np.cos(mid), yaw*r*np.sin(phi), pitch*r*np.cos(phi)])
                speed = metres_to_units(-3.3 + .6*uniform(seed, 0x7ffffffd, 2))
                expected = sampled * speed / np.linalg.norm(sampled)
                actual = pm.launch_velocity(flux, seed, (0,0,0))
                np.testing.assert_allclose(actual, expected, atol=.0002)
                assert actual[0] > 0


@pytest.mark.parametrize("axis", [(0, 0, -1), (.2, -.4, -.8), (-.6, .9, .3)])
def test_arbitrary_cones_use_the_source_projection(axis):
    from mounts.doom_dark_ages.darkages.particle_kinematics import _cone_rotation
    from mounts.sdk.doom2016.model.fragments import quat_matrix

    x, y, z = axis / np.linalg.norm(axis)
    sign = 1 if z >= 0 else -1
    a = -1 / (sign + z)
    b = x*y*a
    expected = [[1+sign*x*x*a, sign*b, -sign*x], [b,sign+y*y*a,-y], [x,y,z]]
    np.testing.assert_allclose(quat_matrix(_cone_rotation(axis)), expected, atol=1e-12)


@pytest.mark.parametrize("name,stage_name,aligned,post", [
    ("character/baron/fire_ball_impact", "embers1", 2., .005),
    ("character/baron/fire_ball_king_impact", "embers", 2., .005),
    ("character/cacodemon/cacodemon_electric_wall_impact", "embers", .05, 1.),
    ("wall_projectiles/wall_projectiles_dragon_impact", "sparks2", .1, 1.),
])
def test_ranged_impact_embers_keep_both_source_stretch_factors(catalog, name, stage_name, aligned, post):
    from mounts.doom_dark_ages.darkages import particle_kinematics
    from mounts.sdk.doom2016.effects import particle_motion as pm

    source = edit(catalog, "particle", name)
    inst, = [i for i in items(source.get("instances")) if unquote(i.scalar("name")) == stage_name]
    stage = items(source.get("stages"))[int(inst.scalar("stageIndex"))]
    assert float(stage.scalar("size", "alignmentStretch", "baseValue")) == pytest.approx(aligned)
    assert float(stage.scalar("size", "stretch", "baseValue", default="1")) == pytest.approx(post)
    target = Node("", children=[])
    limits = {}
    particle_kinematics.apply(stage, target, None, {}, limits)
    motion = pm.read(target)
    assert motion.stretch * metres_to_units(1.) == pytest.approx(50 * aligned * post, abs=.00005)
    assert motion.cone_rotation is None
    assert "size.alignmentStretch" not in limits


def test_instant_bolts_reveal_across_the_projectile_with_opposite_pan(catalog):
    import re
    particle = "character/baron/baron_chaos_child_01"
    with paths.work_directory() as dest:
        audit = particles._particle(catalog, dest, particle, True, 1., [], model_effects=True)
        bolts = [s for s in audit if s.get("source_renderer") == "instant ribbon"]
        assert [s["stage"] for s in bolts] == ["bolt_parent_left_top", "bolt_parent_left_top1"]
        decl = parse((dest / (bolts[0]["target_particle"] + ".decl")).read_text()).get("edit")
        native = items(decl.get("stages"))
        tables = [unquote(v.value) for v in items(decl.get("tableDecls"))]
        for source, sign in zip(bolts, (1, -1), strict=True):
            base = source["stage"]
            rows = [r for r in native if re.fullmatch(re.escape(base) + r"(?:_\d+)?", unquote(r.scalar("stageName")))]
            assert len(rows) == source["target_stages"] == 10
            assert source["life_seconds"] == pytest.approx([.16,.30])
            assert source["pan_u"] == sign*.5
            for i, row in enumerate(rows):
                assert float(row.scalar("systemProperties","timeOffset")) == pytest.approx(.2 + .1*i)
                life = float(row.scalar("systemProperties","particleLife","val0"))
                gap = float(row.scalar("systemProperties","deadTime","val0"))
                assert .16 <= life <= .30 and life+gap == pytest.approx(1.)
                assert row.scalar("emissionSpace", "emitWorldSpace") == "false"
                assert row.scalar("orientation", "type") == '"POR_TRAIL"'
                assert int(row.scalar("orientation", "numTrails")) + 2 == source["knots"] == 20
                assert float(row.scalar("orientation", "segmentLength")) == pytest.approx(life)
                table = tables[int(row.scalar("offset","offset","offset[1]","tableIdx"))]
                curve = (dest/(table+".decl")).read_text()
                pairs = np.array([(float(t),float(v)) for t,v in re.findall(r"([-\d.e+]+):([-\d.e+]+)",curve)])
                assert pairs[-2,0]*life == pytest.approx(.1)
                assert pairs[-2,1] == pairs[-1,1]
                assert (pairs[-1,1]-pairs[0,1])*sign > metres_to_units(.5)
                assert float(row.scalar("texAnimation","rate","val0")) == pytest.approx(7/.3)
            material = (dest/(unquote(rows[0].scalar("systemProperties","material"))+".decl")).read_text()
            image = next(line.split()[1] for line in material.splitlines() if line.startswith("transmap"))
            atlas = bimage.parse((dest/Path(image).with_suffix(".bimage")).read_bytes())
            asset = catalog.find("image", source["source_image"])
            _, (w,h), blocks = raw_mip(catalog, asset, 512)
            assert (w, h, atlas.width, atlas.height, atlas.fmt) == (512,128,4096,128,25)
            cells = np.frombuffer(atlas.mips[0].data, np.uint8).reshape(h//4,8,w//4,16)
            original = np.frombuffer(blocks, np.uint8).reshape(h//4,w//4,16)
            np.testing.assert_array_equal(cells[:,0],original)
            np.testing.assert_array_equal(cells[:,-1],np.roll(original,round(-sign*.5*.3*w/4),axis=1))


def test_electric_wall_impact_uses_the_original_default_dot(catalog):
    name = "character/cacodemon/cacodemon_electric_wall_impact"
    source = edit(catalog, "particle", name)
    definitions = items(source.get("stages"))
    stages = {unquote(inst.scalar("name")): definitions[int(inst.scalar("stageIndex"))]
              for inst in items(source.get("instances"))}
    assert {name for name, st in stages.items() if st.scalar("systemProperties", "material") is None} == {
        "embers", "implode_glow"}
    assert stage_material(stages["Distortion"]) == "effect/misc/distortion_ring"
    for explicit in ('""', '"NULL"'):
        stage = stages["embers"].copy()
        stage.get("systemProperties").set("material", explicit)
        assert stage_material(stage) == unquote(explicit)
    original = particles._source_image(catalog, "effect/texture/misc/dot", "bc5")
    assert original.entry.name.casefold().endswith("effect/texture/misc/dot.tga$bc5$streamed$mtlkind=particle")
    with paths.work_directory() as dest:
        audit = particles._particle(catalog, dest, name, False, 1, [])
        assert len(audit) == len(stages) == 7
        assert all(r["status"] == "native-particle" for r in audit)
        target = parse((dest / (audit[0]["target_particle"] + ".decl")).read_text())
        rows = items(target.find("edit", "stages"))
        assert Counter(unquote(r.scalar("stageName")) for r in rows) == Counter(
            n for stage in audit for n in stage["target_stage_names"])
        embers = [r.get("systemProperties") for r in rows if r.scalar("stageName").startswith('"embers')]
        assert [int(s.scalar("totalParticles")) for s in embers] == [167, 167, 166]
        assert len({s.scalar("diversity", default="0") for s in embers}) == 3
        assert all(float(s.scalar("timeOffset")) == pytest.approx(.003) for s in embers)
        glow = next(r.get("systemProperties") for r in rows if r.scalar("stageName") == '"implode_glow"')
        assert float(glow.scalar("particleLife", "val1")) == pytest.approx(.3)
        for props in (embers[0], glow):
            mat = (dest / (unquote(props.scalar("material")) + ".decl")).read_text()
            image = next(line.split()[1] for line in mat.splitlines() if line.startswith("transmap"))
            out = bimage.parse((dest / Path(image).with_suffix(".bimage")).read_bytes())
            assert out.fmt == 25 and out.mips[0].data == raw_mip(catalog, original, out.width)[2]
