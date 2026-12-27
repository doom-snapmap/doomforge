"""The product's particle-motion channel is judged by what it carries, not by the stock values of the GPU keys it
borrows (R-FX9b; the first-port gate's stock check, R-GT1)."""
from __future__ import annotations

from dataclasses import fields

from mounts.sdk.core.decl.decltext import Node, num, parse, walk, write
from mounts.sdk.doom2016.checks import stock_population as SP
from mounts.sdk.doom2016.effects import particle_motion as PM


def _full_motion() -> PM.Motion:
    m = PM.Motion(uniform_volume=True, cone_rotation=(0.5, 0.5, 0.5, 0.5))
    for i, f in enumerate(fields(m)):
        if f.name in ("uniform_volume", "cone_rotation", "normalized_curl"):
            continue
        v = getattr(m, f.name)
        setattr(m, f.name, tuple(1.0 + i + k for k in range(len(v))) if isinstance(v, tuple) else 1.0 + i)
    return m


def _stage(m: PM.Motion | None, gpu: bool = False) -> Node:
    st = parse('{ item[0] = { systemProperties = { totalParticles = 4; } } }').get("item[0]")
    if m is not None:
        PM.write(st, m)
    if gpu:
        st.children.insert(0, parse("{ gpuStage = true; }").get("gpuStage"))
    return st


def test_the_channel_names_every_number_the_motion_writes():
    st = _stage(_full_motion())
    written = {
        ".".join(p)
        for p, n in walk(st)
        if not n.is_block and (num(n.value) is not None or n.value in ("true", "false"))
    }
    written.discard("systemProperties.totalParticles")
    written.discard("vectorFieldGPU.repeat")
    assert written == set(PM.CHANNEL)
    # The tagged screen-quad variant shares noise_drag's slot.
    assert {f for f, _u in PM.CHANNEL.values()} | {"normalized_curl"} == {f.name for f in fields(PM.Motion)}
    assert PM.CHANNEL["colorGPU.fadeColor.x"] == ("collide_thickness", "units")
    assert PM.CHANNEL["vectorFieldGPU.initialRotationVariation.yaw"] == ("noise_scale", "1/units")
    assert PM.CHANNEL["systemPropertiesGPU.boundsExpansion.x"] == ("launch", "units/s")


def test_normalized_curl_requires_both_the_drag_sentinel_and_the_screen_tag():
    slot = "vectorFieldGPU.initialRotationVariation.roll"
    assert PM.CHANNEL[slot][0] == "noise_drag"
    stage = _stage(PM.Motion(normalized_curl=True))
    assert num(stage.scalar(*slot.split("."))) == -1
    assert not PM.read(stage).normalized_curl
    PM.write_screen_size(stage, 1, 2, 1, False)
    decoded = PM.read(stage)
    assert decoded.normalized_curl and decoded.noise_drag == 0
    stage.find("vectorFieldGPU", "initialRotationVariation").set("roll", "2")
    decoded = PM.read(stage)
    assert not decoded.normalized_curl and decoded.noise_drag == 2


def test_a_gpu_stage_or_a_stage_without_motion_keeps_2016s_meaning():
    assert PM.channel_paths(_stage(None)) == {}
    assert PM.channel_paths(_stage(_full_motion(), gpu=True)) == {}
    assert PM.channel_paths(_stage(_full_motion())) == PM.CHANNEL


def _population():
    # 2016's GPU stages: fadeColor a colour (0 .. 1), initialRotationVariation an angle (10 .. 360)
    data = {"types": {"particle": {
        "edit.stages.item[].colorGPU.fadeColor.x": SP._summary([0.005 + i / 50 for i in range(47)]),
        "edit.stages.item[].vectorFieldGPU.initialRotationVariation.yaw": SP._summary([10.0 + 2 * i for i in range(164)]),
    }}}
    return SP.Population(data)


def _decl(stage: Node) -> str:
    root = parse("{ edit = { stages = { num = 1; } } }")
    root.find("edit", "stages").children.append(stage)
    return write(root)


def test_the_stock_check_does_not_judge_the_motion_by_the_gpu_keys_stock_values():
    m = PM.Motion(collide_thickness=2 * 52.4934, noise_scale=1 / 52.4934, noise_drag=1.0)
    carried = _decl(_stage(m))
    root = parse(carried)
    written = [n for p, n in walk(root) if not n.is_block and num(n.value) is not None and "GPU" in ".".join(p)]
    assert len(SP.motion_nodes(root)) == len(written) > 0
    rows = SP.check({("particle", "p"): carried}, _population())
    assert not [r for r in rows if "GPU" in r["path"]]
    # the same numbers on a GPU stage are 2016's own quantities and are judged
    gpu = _decl(_stage(m, gpu=True))
    rows = SP.check({("particle", "p"): gpu}, _population())
    assert {r["path"] for r in rows} >= {"edit.stages.item[].colorGPU.fadeColor.x",
                                         "edit.stages.item[].vectorFieldGPU.initialRotationVariation.yaw"}
