"""Named wave components and directly authored ribbon materials."""
from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _sphere_list, build_positioning
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, PREFIX, length
from mounts.doom_eternal.eternal.rules.effects.effects import Effects
from mounts.doom_eternal.eternal.rules.effects.fxbuild import _absent_distortion


def test_named_sphere_converts_distances_and_emitter_only():
    ctx = Ctx(None, SimpleNamespace(is_enum_value=lambda v: False), None, set())
    ctx.names = SimpleNamespace(waveblast="components/test", animweb="test", md6="test")
    ctx.carry("entitydef", "fx/front")
    tree = parse('''{ edit = { sphereList = { num = 1; item[0] = {
        name = "large"; sphereData = { leadEmitter = "fx/front"; speed = 20.955;
        radius = 9.754; leadOffset = 0.001; emitterDensity = 1;
        leadEnergySpeedMultiplier = 0.0001; } } } } }''')
    item = _sphere_list(ctx, tree, "src").find("item[0]")
    assert item.scalar("name") == '"large"'
    data = item.get("sphereData")
    assert unquote(data.scalar("leadEmitter")) == PREFIX + "fx/front"
    assert data.scalar("speed") == length("20.955")
    assert data.scalar("radius") == length("9.754")
    assert data.scalar("leadOffset") == length("0.001")
    assert data.scalar("leadEnergySpeedMultiplier") == "0.0001"
    assert data.scalar("emitterDensity") == "1"


def test_empty_positioning_does_not_request_a_nameless_decl():
    build_positioning(SimpleNamespace(names=SimpleNamespace(positioning="")))


def test_direct_blend_ribbon_uses_its_own_transmap():
    src = '{ edit = { Passes = { MATERIALPASS_BLEND = { prog = "basicadd"; } } ' \
          'Parms = { transmap = { filePath = "art/test"; } } } }'
    fx = Effects(None, SimpleNamespace(decl_text=lambda t, n: src), SimpleNamespace(check=lambda _: []))
    fx._image = lambda name, kind: name + "_" + kind
    assert fx.ribbon("fx/trail") == PREFIX + "fx/trail"
    assert PREFIX + "art/test_ribbon.tga" in fx.materials["fx/trail"]["text"]


def test_distortion_requires_both_a_missing_map_and_no_colour_pass():
    nodes = {"material2": parse('''{ edit = {
        Passes = { MATERIALPASS_BLEND = NULL; MATERIALPASS_DISTORTION = { prog = "ribbondistort"; } }
        Parms = { particletexturemap = { filePath = "texture/trail"; } } } }'''),
             "ribbon2": parse('{ edit = { material = "fx/trail"; } }')}
    assets = SimpleNamespace(image=lambda path: {})
    src = SimpleNamespace(tree=lambda t, n: nodes[t], has=lambda t, n: True)
    ctx = SimpleNamespace(src=src, effects=SimpleNamespace(assets=assets))
    assert not _absent_distortion(ctx, "trail")
    assets.image = lambda path: None
    assert "texture/trail" in _absent_distortion(ctx, "trail")
    nodes["material2"].find("edit", "Passes").remove("MATERIALPASS_BLEND")
    assert not _absent_distortion(ctx, "trail")
