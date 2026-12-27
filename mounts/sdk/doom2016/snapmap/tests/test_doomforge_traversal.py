"""Exercise the native route selectors against the four original cooked animation webs."""

from copy import deepcopy
from collections import deque

import pytest

from mounts.sdk.core import paths
from mounts.sdk.doom2016.anim.decltree import parse_text, q, unq
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap import traversal
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def stock():
    try:
        return StockIndex(resolve_local_path("DOOM_INSTALL"))
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Installed DOOM 2016 is needed for the traversal selectors: {exc}")


def reachable(groups, start, goal):
    hubs = {s.name for s in groups.all("subWeb") if s.find("props").value("hub") == "1"}
    admitted = hubs | {start[0], goal[0]}
    seen = {start}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current == goal:
            return True
        node = groups.find("subWeb", current[0]).find("node", current[1])
        for edge in node.find("edges").all("edge"):
            dest = unq(edge.value("toSubWeb", q(current[0]))), unq(edge.value("toState"))
            if dest[0] in admitted and dest not in seen and groups.find("subWeb", dest[0]).find("node", dest[1]):
                seen.add(dest)
                queue.append(dest)
    return False


@pytest.mark.parametrize("pack,web_name,source_class,size,aas", [
    ("dark-ages-demons", "body", "BARON", (112.86, 112.86, 199.48), "aas_monster128"),
    ("eternal-demons", "characters/monsters/tyrant", "TYRANT", (68.24, 68.24, 209.97), "aas_monster96"),
    ("eternal-demons", "characters/monsters/arachnotron", "ARACHNATRON", (78.74, 78.74, 104.99), "aas_monster128"),
    ("eternal-demons", "characters/monsters/soldier_blaster", "HELLIFIED_SOLDIER", (31.50, 31.50, 96.01), "aas_monster48"),
])
def test_native_selectors_use_source_motion(stock, pack, web_name, source_class, size, aas):
    folder = paths.home() / "mods" / pack
    file = folder / "decls/animweb" / (web_name + ".decl")
    if not file.is_file():
        pytest.skip(f"Cook {pack} to exercise its own animations")
    web = parse_text(file.read_text(encoding="utf-8"))
    groups = web.find("subWebs")
    if previous := groups.find("subWeb", traversal.SUBWEB):
        groups.children.remove(previous)
    model_path = unq(web.find("props").find("modelInfos").children[0].key) + ".decl"
    model = parse_text((folder / model_path).read_text(encoding="utf-8"))
    profile = traversal.profile(stock, size, "TRAVERSALMONSTERTYPE_" + source_class)
    assert profile.aas == aas

    def clip(name):
        return (folder / name).with_suffix(".bmd6anim").read_bytes()

    variants = {}
    bindings = traversal.bind(stock, profile.monster, web, clip, model, variants.__setitem__)
    all_slots = {s for info in bindings["selectors"].values() for s in info["slots"]}
    assert {"LEDGE_UP_128", "LEDGE_DOWN_128", "LEAP_ACROSS_128"} <= all_slots
    dest = groups.find("subWeb", traversal.SUBWEB)
    for path, result in bindings["selectors"].items():
        actor_node = dest.find("node", path.rsplit("/", 1)[-1])
        group, state = result["source"].rsplit("/", 1)
        source_node = groups.find("subWeb", group).find("node", state)
        restored = deepcopy(actor_node.find("blendTrees"))
        for t in restored.all("tree"):
            for ref in t.find("anims").all("alias"):
                target = unq(ref.value("name"))
                if target in variants:
                    original = target.split("__snapmap_")[0] + ".md6anim"
                    assert model.find("events").find("anim", target).children == model.find("events").find("anim", original).children
                    ref.find("name").head[1] = q(original)
        assert restored == source_node.find("blendTrees")
        assert actor_node.find("props") == source_node.find("props")
        assert web.find("states").find("state", actor_node.name)
        for edge, original in zip(actor_node.find("edges").all("edge"), source_node.find("edges").all("edge"), strict=True):
            assert edge.find("blendParms") == original.find("blendParms")
            assert [f.key for f in edge.children[:2]] == ["toState", "toSubWeb"]
            assert groups.find("subWeb", unq(edge.value("toSubWeb"))).find("node", unq(edge.value("toState")))
        walks = [(s.name, "walk") for s in groups.all("subWeb") if s.name.endswith("_relaxed") and s.find("node", "walk")]
        for goal in walks:
            assert reachable(groups, (traversal.SUBWEB, actor_node.name), goal)
    assert traversal.bind(stock, profile.monster, web, clip, model) == bindings
    if source_class == "BARON":
        node = dest.find("node", "jump_ledge_up_128")
        private, = traversal._clips(node)
        source = private.split("__snapmap_")[0] + ".md6anim"
        end = traversal._endpoints(model)[source][1]
        a, b = (AnimBlob(parse_container(data)["blob"], ">") for data in (clip(source), variants[private]))
        for frame in range(a.h["numFrames"]):
            rot, pos = decode_frame(a, frame, "msb_stored", "contiguous")
            adjusted_rot, adjusted = decode_frame(b, frame, "msb_stored", "contiguous")
            assert adjusted_rot == rot and all(adjusted[k] == v for k, v in pos.items() if k)
            assert adjusted[0][2] == pos[0][2]
            if frame <= end:
                assert adjusted[0] == pos[0]
        runout = traversal.root.measure(variants[private], traversal._endpoints(model)[source]).tail
        assert (runout.real, runout.imag) == pytest.approx((-.968, 4.798), abs=.01)

    partial = deepcopy(web)
    partial_groups = partial.find("subWebs")
    partial_groups.children = [s for s in partial_groups.children if s.name not in (traversal.SUBWEB, "traversal")]
    missing = traversal.bind(stock, profile.monster, partial, clip, model)
    assert not missing["selectors"] and not partial_groups.find("subWeb", traversal.SUBWEB)
    assert set(missing["unsupported"]) == set(bindings["selectors"]) | set(bindings["unsupported"])


def test_displacement_must_fit_the_correct_axis_and_direction():
    assert traversal._fits(148, 105, 148, 128)
    assert traversal._fits(182.85, -157.48, 86.76, -63.86)
    assert not traversal._fits(331.28, -157.48, 43.57, -63.95)
    assert not traversal._fits(148, -105, 148, 128)
    assert not traversal._fits(700, 105, 148, 128)
    assert not traversal._fits(700, 0, 128, 0)
