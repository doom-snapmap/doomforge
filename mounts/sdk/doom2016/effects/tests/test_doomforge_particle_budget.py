"""DOOM 2016's per-stage vertex budget and the split that keeps a stage's count (doom2016.effects.particle_budget).
Made-up decl text; no game data."""
from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse, write
from mounts.sdk.doom2016.effects import particle_budget as PB

DECL = """{
\tedit = {
\t\tstages = {
\t\t\tnum = 3;
\t\t\titem[0] = {
\t\t\t\tsystemProperties = { material = "m/a"; totalParticles = 1600; cycles = 1; }
\t\t\t\torientation = { type = "POR_AIMED"; }
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tstageName = "trail";
\t\t\t\tsystemProperties = { material = "m/b"; totalParticles = 50; diversity = 7; }
\t\t\t\torientation = { type = "POR_TRAIL"; numTrails = 3; }
\t\t\t}
\t\t\titem[2] = {
\t\t\t\tsystemProperties = { material = "m/c"; totalParticles = 12; }
\t\t\t}
\t\t}
\t}
}"""


def test_the_budget_is_682_vertices_a_stage():
    t = parse(DECL).find("edit", "stages")
    a, b, c = (t.get("item[%d]" % i) for i in range(3))
    assert PB.MAX_STAGE_VERTS == 682
    assert PB.budget(a) == 170 and PB.budget(c) == 170
    assert PB.verts_per_particle(b) == 16 and PB.budget(b) == 42


def test_a_stage_over_its_budget_is_split_into_copies_that_share_its_count():
    root = parse(DECL)
    stages = root.find("edit", "stages")
    done = PB.split_over_budget(stages)
    assert done == [(0, 1600, 9), (1, 50, 1)]
    items = {c.key: c for c in stages.children if c.is_block}
    assert stages.scalar("num") == "13" and len(items) == 13
    counts = [int(items["item[0]"].scalar("systemProperties", "totalParticles"))]
    counts += [int(items["item[%d]" % k].scalar("systemProperties", "totalParticles")) for k in range(3, 12)]
    assert sum(counts) == 1600 and max(counts) <= 170
    assert int(items["item[1]"].scalar("systemProperties", "totalParticles")) + \
        int(items["item[12]"].scalar("systemProperties", "totalParticles")) == 50
    # the stages that were there keep their index; each copy names its stage and draws its own randoms
    assert items["item[2]"].scalar("systemProperties", "material") == '"m/c"'
    assert PB.split_of(items["item[3]"].scalar("stageName").strip('"')) == 0
    assert PB.split_of(items["item[12]"].scalar("stageName").strip('"')) == 1
    divs = {items["item[%d]" % k].scalar("systemProperties", "diversity") for k in range(3, 12)}
    assert len(divs) == 9 and None not in divs and items["item[0]"].scalar("systemProperties", "diversity") is None
    assert items["item[12]"].scalar("systemProperties", "diversity") == str(7 + PB.DIVERSITY_STEP)
    assert "~0" in write(root)


def test_a_stage_within_its_budget_is_left_alone():
    root = parse(DECL)
    stages = root.find("edit", "stages")
    stages.get("item[0]").get("systemProperties").get("totalParticles").value = "170"
    stages.get("item[1]").get("systemProperties").get("totalParticles").value = "42"
    assert PB.split_over_budget(stages) == [] and stages.scalar("num") == "3"


def test_a_decl_asking_more_than_its_pool_share_is_scaled_to_it():
    st = parse(DECL).find("edit", "stages")
    PB.split_over_budget(st)
    d = PB.demand(st)
    assert d == 1600 * 4 + 50 * 16 + 12 * 4
    assert PB.cap_to_pool_share(st, share=d) is None
    before, after = PB.cap_to_pool_share(st, share=2000)
    assert before == d and after <= 2000 and after > 1500
    counts = [int(c.get("systemProperties").scalar("totalParticles")) for c in st.children
              if c.is_block and c.key.startswith("item[")]
    assert all(n >= 1 for n in counts)


def test_the_pool_and_share_are_2016s():
    assert PB.POOL_VERTS == 65532 and PB.POOL_SHARE == 65532 // 8