from mounts.doom_eternal.eternal.audit.pain_stays import PainStays, joint_groups
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text


def _audit(rate=""):
    audit = PainStays.__new__(PainStays)
    md6 = parse_text("""jointGroups {
damageGroup gut { spine }
damageGroup left_forearm { elbow }
painGroup left_arm = damageGroup left_forearm
}""")
    audit.joints = ["elbow", "spine"]
    audit.entity = "ai/demon/test"
    audit.monster_type = "AI_MONSTER_GENERIC"
    audit.owners = joint_groups(md6, set(audit.joints))
    node = parse_text("""
node "hurt" {
  blendTrees { tree {
    blendEq "anim[ painIndex ]RATE"
    anims {
      alias { name "upper"
              tags chest }
      alias { name "arm"
              tags left_arm }
    }
  } }
  edges { edge { toState "restore"
                 blendParms { sourceStartFrame 5
                              sourceEndRelative } } }
}""".replace("RATE", rate)).find("node")
    audit.nodes = {("hit", "hurt"): (node, node.find("blendTrees").find("tree"))}
    audit.passthrough = {("hit", "restore"): [("move", "idle"), ("hit", "restore")]}
    audit.length = lambda clip: (66 if clip == "upper" else 54, 30)
    return audit


def _record(hit, *, index=None, rate=None, exit_node="idle", old=False):
    def event(kind, frame, time, **data):
        return dict(rel="self", kind=kind, f=frame, t=time, **data)

    values = {k: v for k, v in (("painIndex", index), ("timeScale", rate)) if v is not None}
    return [
        event("dmg.in", 1 if old else 18, 100, **hit),
        event("pain.set", 19, 105), event("anim.node", 20, 110, subweb="hit", node="hurt"),
        event("anim.scalars", 21, 115, subweb="hit", node="hurt", values=values),
        event("anim.node", 160, 2107, subweb="move", node=exit_node),
    ]


def test_gut_plays_the_chest_alias_and_follows_a_passthrough_exit():
    row, = _audit().compare(_record({"zones": ["gut"]}))
    assert (row["location_tags"], row["expected_ms"], row["delta_ms"]) == (["chest"], 2000, -3)
    assert row["candidates"][0]["clip"] == "upper"


def test_recorded_target_index_cannot_choose_the_wrong_source_clip():
    audit = _audit()
    tree = audit.nodes["hit", "hurt"][1]
    tree.find("anims").all("alias")[1].find("tags").head[1] = "gut"
    audit.source_zones = {"gut": {"gut"}, "chest": {"chest"}}
    audit.source_owners = audit.owners
    audit.decode_location = {}
    frozen, = audit.compare(_record({"zones": ["gut"]}, index=0))
    assert (frozen["expected_ms"], frozen["source_expected_ms"], frozen["source_clips"]) == (2000, 1600, ["arm"])
    assert frozen["source_delta_ms"] == 397
    audit.owners["painGroup", "spine"] = "private_gut"
    audit.decode_location = {"private_gut": "gut"}
    tree.find("anims").all("alias")[1].find("tags").head[1] = "private_gut"
    corrected, = audit.compare(_record({"zones": ["gut"]}, index=1))
    assert corrected["source_location_tags"] == ["gut"] and corrected["selected_location_agrees"]
    assert corrected["expected_ms"] == corrected["source_expected_ms"] == 1600


def test_joint_precedes_zone_and_a_recorded_alias_mismatch_remains_visible():
    row, = _audit().compare(_record({"joints": [0], "zones": ["gut"]}, index=0))
    assert row["location_tags"] == ["left_arm"]
    assert row["painIndex"] == 0 and row["selected_location_agrees"] is False


def test_node_start_clock_and_entry_frame_survive_late_sampling_and_another_actor():
    records = _record({"zones": ["gut"]})
    for row in records:
        row["ent"] = {"name": "subject", "def": "mods/prevsalt/ai/demon/test"}
    records[2].update(start=100, start_frame=3)
    records[-1].update(start=2000)
    records.insert(3, {**records[-1], "ent": {"name": "other", "def": "mods/othersalt/ai/demon/test"}})
    row, = _audit().compare(records)
    assert row["actor"] == "subject" and row["observed_ms"] == row["expected_ms"] == 1900


def test_an_old_hit_an_interrupt_and_a_missing_rate_do_not_claim_an_exact_stay():
    row, = _audit().compare(_record({"zones": ["gut"]}, old=True))
    assert not row["location_tags"] and row["expected_ms"] is None
    row, = _audit().compare(_record({"zones": ["gut"]}, exit_node="dead"))
    assert not row["end_relative_exit"] and row["expected_ms"] is None
    audit = _audit(" * timeScale")
    row, = audit.compare(_record({"zones": ["gut"]}, rate=float("nan")))
    assert row["expected_ms"] is None
    row, = audit.compare(_record({"zones": ["gut"]}, rate=2))
    assert row["expected_ms"] == 1000


def test_unnamed_native_scalars_belong_only_to_a_single_recording_target():
    records = _record({"zones": ["gut"]}, index=0, rate=2)
    actor = {"name": "subject", "def": "mods/testsalt/ai/demon/test"}
    for record in records:
        if record["kind"] != "anim.scalars":
            record["ent"] = actor
    audit = _audit(" * timeScale")
    row, = audit.compare(records)
    assert (row["actor"], row["painIndex"], row["expected_ms"]) == ("subject", 0, 1000)
    other = {"name": "foreign", "def": "mods/othersalt/ai/demon/other"}
    records.insert(1, {**records[0], "ent": other})
    row, = audit.compare(records)
    assert row["painIndex"] is None and row["expected_ms"] is None
    next(e for e in records if e["kind"] == "anim.scalars")["ent"] = actor
    row, = audit.compare(records)
    assert row["painIndex"] == 0 and row["expected_ms"] == 1000


def test_reentering_the_same_pain_node_starts_a_new_stay():
    events = _record({"zones": ["gut"]}, index=0)
    events[2]["start"] = 110
    events[4:4] = [
        {**events[0], "f":40, "t":510, "zones":["left_forearm"]},
        {**events[1], "f":40, "t":510},
        {**events[2], "f":40, "t":510, "start":510},
        {**events[3], "f":41, "t":515, "values":{"painIndex":1}},
    ]
    first, second = _audit().compare(events)
    assert first["observed_ms"] == 400 and first["expected_ms"] is None
    assert second["start"] == 510 and second["location_tags"] == ["left_arm"]
    assert second["painIndex"] == 1 and second["expected_ms"] == 1600
