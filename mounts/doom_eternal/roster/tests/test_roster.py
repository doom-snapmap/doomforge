"""The roster-driven harness offline: every demon's and every pack's cases come from its own data, and none is
missing. Live driving is never exercised here (tools.roster.live talks to the daemon only through ``run``).

The emitted-folder cases need each port's emit under .local/doomforge/mods (``python -m doomforge emit <demon>``);
they skip plainly without it. The roster cases need nothing but the repository."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mounts.sdk.core import paths
from mounts.doom_eternal.roster import __main__ as cli
from mounts.doom_eternal.roster import cases as C
from mounts.doom_eternal.roster import maps


def test_bench_replaces_completed_run_and_preserves_it_on_error(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    runs = iter(["stale", "current", "interrupted"])

    def run(args, work, destination):
        name = next(runs)
        (work / "summary.json").write_text("[]")
        (work / "maps").mkdir()
        (work / "maps" / name).touch()
        if name == "interrupted":
            raise RuntimeError(name)
        return 0

    monkeypatch.setattr(cli, "_run", run)
    for _ in range(2):
        assert cli.main(["run", "all"]) == 0
    with pytest.raises(RuntimeError, match="interrupted"):
        cli.main(["run", "all"])
    assert {p.name for p in (tmp_path / "bench/current/maps").iterdir()} == {"current"}


def test_bench_leaves_other_work_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    original = tmp_path / "bench" / "evidence" / "record.json"
    original.parent.mkdir(parents=True)
    original.write_text("keep")
    for args in (["--out", str(tmp_path / "mods")], ["--tag", "../mods"], ["--tag", "evidence"]):
        assert cli.main(["run", "all", *args]) == 2
    assert original.read_text() == "keep"


def test_tile_follows_its_own_full_encounter_reference(monkeypatch, tmp_path):
    member = C.Member("wing", tmp_path)
    prefix = "mods/example1/"
    tiles = "snapmaps/placeablesnapaiencounter/"
    encounter = prefix + "wing/single"
    rows = {("entitydef", tiles + "other"): '{edit = {encounterToSpawn = "mods/example1/other/single";}}',
            ("entitydef", tiles + "wing"): '{inherit = "mods/example1/base/wrapper";}',
            ("entitydef", "base/wrapper"): '{edit = {encounterToSpawn = "mods/example1/wing/single";}}',
            ("snapeditorentitydef", "menu/tile"): '{edit = {entityDef = "mods/example1/' + tiles + 'wing";}}'}
    names = {"encounter": encounter, "toybox": prefix + "menu/tile"}
    monkeypatch.setattr(C, "_emitted", lambda folder: (rows, {}, "example1"))
    monkeypatch.setattr(C, "_names", lambda m: names)
    assert C.placeable(member) == prefix + tiles + "wing"
    rows["entitydef", tiles + "duplicate"] = rows["entitydef", tiles + "wing"]
    assert C.placeable(member) == prefix + tiles + "wing"
    names["toybox"] = prefix + "missing"
    assert C.placeable(member) is None
    del names["toybox"]
    assert C.placeable(member) is None
    del rows["entitydef", tiles + "duplicate"]
    assert C.placeable(member) == prefix + tiles + "wing"


def test_live_actor_lookup_includes_stock_and_namespaced_ai(monkeypatch):
    from mounts.doom_eternal.roster import live

    stock = {"name": "ai/demon/mancubus_cyber_coop_2086"}
    port = {"name": "mods/zjpq12lo/ai/demon/tyrant_2149"}
    unrelated = {"name": "sound/mancubus_cyber_coop_412"}
    monkeypatch.setattr(live, "get", lambda path: {"actors": [stock, port, unrelated]})
    assert live.actors("ai/demon/mancubus_cyber_coop") == [stock]
    assert live.actors("mods/zjpq12lo/ai/demon/tyrant") == [port]

#: the ports every rule of the harness was checked on (their emits are the bench's)
PORTS = ("tyrant", "arachnotron", "soldier_blaster")


def test_case_verdict_counts_load_and_play_asset_faults(monkeypatch):
    from mounts.doom_eternal.roster import live

    lines = []
    monkeypatch.setattr(live, "get", lambda *a, **kw: {"lines": lines.copy()})
    monkeypatch.setattr(live, "load_map", lambda path: lines.append({
        "ts_ms": 1, "line": "<idDeclMD6.Parse() : Gore chest specifies an unknown mesh missing>"}))
    monkeypatch.setattr(live, "play", lambda: lines.extend([
        {"ts_ms": 2, "line": "'mods/abcdefgh/body.md6' has no meshes for shown mesh kit 'chest'"},
        {"ts_ms": 3, "line": "Resource deleted with staticResource set: mods/abcdefgh/decals/snow.tga"},
        {"ts_ms": 4, "line": "mods/abcdefgh/body.md6: missing twitch pain joint group for joint '(null)'"},
        {"ts_ms": 5, "line": "ai mods/abcdefgh/ai/demon/soldier_81 -- fk graph specifies joint Head_Part01_Md but that doesn't exist in skeleton"},
        {"ts_ms": 6, "line": "idFocusInfo::Update - Animated Entity mods/abcdefgh/ai/demon/soldier_81 has an NaN focus point!"},
        {"ts_ms": 7, "line": "AI mods/abcdefgh/ai/demon/soldier_81 was given focus information containing NaNs"},
        {"ts_ms": 8, "line": "AI mods/abcdefgh/ai/demon/soldier_81 needs a move graph constructed, can't move without one"},
        {"ts_ms": 9, "line": "AI mods/abcdefgh/ai/demon/soldier_81 move graph constructed"},
        {"ts_ms": 10, "line": "wwise: failed to start sound mods/abcdefgh/rocket_passby id -12 akevent id -12"},
        {"ts_ms": 11, "line": "wwise: failed to start sound stock/rocket_passby id 7 akevent id 7"},
    ]))
    monkeypatch.setattr(live, "post", lambda *a, **kw: None)
    monkeypatch.setattr(live, "stage", lambda: "EDITOR")
    monkeypatch.setitem(live.DRIVERS, "fight", lambda case, ctx: {"verdict": "pass", "seen": {}})
    result = live.run_case({"kind": "fight"}, {"map": "fixture"})
    assert result["verdict"] == "fail"
    assert [v["category"] for v in result["seen"]["asset_faults"]] == [
        "md6_parse", "empty_mesh_kit", "static_resource_deleted", "missing_twitch_joint",
        "missing_fk_joint", "invalid_focus", "invalid_focus", "missing_move_graph", "mod_sound_start"]
    assert result["seen"]["asset_faults"][-1]["event_id"] == "-12"


def test_the_roster_is_every_enemy_package_and_every_pack():
    from mounts.sdk.core import package as PK

    ids = C.roster()
    on_disk = sorted(f.parent.name for f in PK.DEMONS.glob("*/package.json")
                     if json.loads(f.read_text(encoding="utf-8")).get("kind") == "enemy")
    assert ids == on_disk and set(PORTS) <= set(ids)
    assert "eternal-demons" in C.packs()
    assert C.pack_members("eternal-demons") == ["tyrant", "arachnotron", "soldier_blaster"]


def test_every_package_yields_cases_and_an_emitted_one_yields_every_kind():
    """A package always yields its emit and gate; once emitted, a case of every live kind. A demon whose package and
    emit give none of a kind fails here (a new port is covered the day it lands, or this says what is missing)."""
    for demon in C.roster():
        m = C.member(demon)
        cs = C.member_cases(m)
        assert {c["kind"] for c in cs} >= {"emit", "gate"}, demon
        if not m.emitted:
            continue
        kinds = {c["kind"] for c in cs}
        assert kinds >= set(C.KINDS), f"{demon}: no {sorted(set(C.KINDS) - kinds)} case"


@pytest.mark.parametrize("demon", PORTS)
def test_the_three_ports_cases_come_from_their_emit(demon):
    m = C.member(demon)
    if not m.emitted:
        pytest.skip(f"no emit of {demon} ({m.folder})")
    cs = C.member_cases(m)
    sync = json.loads(m.side("sync-expected").read_text(encoding="utf-8"))
    gore = json.loads(m.side("gore-expected").read_text(encoding="utf-8"))
    kills = [c for c in cs if c["kind"] == "kills"]
    assert {c["expect"]["kill"] for c in kills} == {k["name"] for k in sync["kills"] if not k.get("alias_of")}
    assert all(c["drive"]["approach"] in ("front", "back", "above", "above_back", "left", "right") for c in kills)
    living = {w["wound"] for w in gore["wounds"] if w.get("alive") and (w.get("port") or {}).get("decl")}
    assert {c["expect"]["wound"] for c in cs if c["kind"] == "wounds"} == living
    fight = next(c for c in cs if c["kind"] == "fight")
    assert fight["expect"]["actions"] and fight["expect"]["states"] > 10
    assert set(fight["expect"]["attacks"]) <= set(fight["expect"]["actions"])
    twin = next(c for c in cs if c["kind"] == "isolation")
    assert twin["expect"] == {"killed": demon, "keeps_fighting": demon, "twin": True}
    snap = next(c for c in cs if c["kind"] == "snapmap")
    assert snap["expect"]["placeable"].endswith(snap["expect"]["placeable"].rsplit("/", 1)[-1])
    assert snap["expect"]["spawn_flag"].startswith("SPAWN_AI_TYPE_")


def test_the_pack_has_its_members_cases_and_its_own_isolation_cases():
    pack = "eternal-demons"
    if not all(C.member(d, pack).emitted for d in C.pack_members(pack)):
        pytest.skip("the pack is not emitted (python -m doomforge emit eternal-demons)")
    cs = C.pack_cases(pack)
    assert sum(c["kind"] == "emit" for c in cs) == 1                     # one emit writes the whole pack
    assert {c["demon"] for c in cs if c["kind"] == "gate"} == set(C.pack_members(pack))   # every member's gate
    iso = {(c["expect"]["killed"], c["expect"]["keeps_fighting"]) for c in cs if c["kind"] == "isolation"}
    members = C.pack_members(pack)
    assert iso == {(a, b) for a in members for b in members if a != b}             # the pack's pairs, no twins
    for d in C.pack_members(pack):
        own = {c["kind"] for c in cs if c["demon"] == d}
        assert own >= set(C.KINDS), f"{pack}/{d}: no {sorted(set(C.KINDS) - own)} case"


def test_an_approach_comes_from_the_interactions_own_validation():
    assert C.approach_of({"validInstigatorStates": "SYNC_PARTICIPANT_IN_AIR"}) == "above"
    assert C.approach_of({"validInstigatorStates": "SYNC_PARTICIPANT_IN_AIR", "commonSlideMove": "sync_back"}) == "above_back"
    assert C.approach_of({"validInstigatorStates": "SYNC_PARTICIPANT_ON_GROUND SYNC_PARTICIPANT_IN_AIR",
                          "commonSlideMove": "sync_left"}) == "left"
    assert C.approach_of({}) == "front"


def test_a_package_with_no_data_yields_no_live_case_and_says_so(tmp_path):
    m = C.Member("nobody", tmp_path / "nobody")
    cs = C.member_cases(m)
    assert [c["kind"] for c in cs] == ["emit", "gate"]


@pytest.mark.parametrize("target", PORTS + ("eternal-demons",))
def test_the_test_map_of_each_port_and_the_pack_is_built_and_valid(target, tmp_path):
    members = [C.member(d, target) for d in C.pack_members(target)] if target in C.packs() else [C.member(target)]
    if not all(m.emitted for m in members):
        pytest.skip(f"{target} not emitted")
    places = [C.placeable(m) for m in members]
    assert all(places), places
    salt = places[0].split("/")[1]
    berserk = any(c["kind"] == "kills" and c["drive"]["how"] == "berserk" for c in C.plan(target))
    plan = maps.build(places, salt, target, tmp_path / "m.rawmap.json", berserk=berserk)
    assert plan["validator"]["safe"]
    data = json.loads((tmp_path / "m.rawmap.json").read_text(encoding="utf-8"))
    inherits = [e["entityDef"]["inherit"] for e in data["entities"]]
    assert all(p in inherits for p in places) and (maps.BERSERK in inherits) == berserk
    assert data["snapmap-plus"]["mods"][0]["roots"] == places
    # the product refuses a map whose member is an earlier shape: the rows are format-3 local rows
    assert data["snapmap-plus"]["format"] == 3
    row = data["snapmap-plus"]["mods"][0]
    assert row["mod"] == salt and row["local"] is True and "@" not in row["mod"] and "names" not in row
    # the plan names the map's player start, by which the runner measures the map-to-world offset
    start = next(e for e in data["entities"] if e["entityDef"]["inherit"] == "player/coop/player_start")
    sp = start["entityDef"]["state"]["edit"]["spawnPosition"]
    assert plan["start"] == [sp.get("x", 0.0), sp.get("y", 0.0), sp.get("z", 0.0)]


def test_a_map_position_is_moved_to_the_world_by_the_measured_offset(monkeypatch):
    """A map's spawnPositions are not world positions: SnapMap puts the room at a module offset (the arena's
    (1152, -2944), R-LV9). The teleports to the berserk pickup and the isolation spots go through world(); before
    the fix they used the map's own numbers and put the player outside the room, so no berserk kill could start."""
    from mounts.doom_eternal.roster import live as L

    monkeypatch.setattr(L, "_START", [-1800.0, 1000.0, 0.3])
    monkeypatch.setattr(L, "_OFFSET", [0.0, 0.0, 0.0])
    monkeypatch.setattr(L, "get", lambda path, timeout=60: {"feet": [-648.0, -1944.0, 0.0]})
    L._measure_offset()
    assert L.world([-1650.0, 1000.0, 0.25]) == [-498.0, -1944.0, 0.25]       # the berserk pickup, as the game has it


def test_no_runner_module_names_a_demon():
    """The runner, the case builder and the map builder hold no per-demon code: every name comes from the roster."""
    from mounts.sdk.core import package as PK

    names = [f.parent.name for f in PK.DEMONS.glob("*/package.json")]
    names += [n.split("_")[0] for n in names]
    here = Path(C.__file__).parent
    for f in here.glob("*.py"):
        text = f.read_text(encoding="utf-8").lower()
        for n in set(names):
            assert n.lower() not in text.replace("tools.roster", ""), f"{f.name} names {n}"


FIXTURES = Path(__file__).with_name("fixtures")


def test_an_action_is_a_via_node_and_never_the_node_a_state_rests_on():
    graph = ('a = { viaNode = "web/x/shoot/fire", destinationNode = "web/x/combat/idle" } '
             'b = { viaNode = "web/x/combat/idle" } c = { viaNode = "web/x/grenade/throw" }')
    assert C.actions_of([graph]) == {"shoot/fire", "grenade/throw"}


@pytest.mark.parametrize("run,demon,pack", [("lv9sk1-kill", "tyrant", None), ("lv9sk1-ctl", "tyrant", None),
                                            ("lv9sk1-mix-kill", "arachnotron", "eternal-demons"),
                                            ("lv9sk1-mix-ctl", "arachnotron", "eternal-demons")])
def test_a_recorded_run_where_the_other_demon_kept_fighting_passes(run, demon, pack):
    """R-LV9's four live runs (the other Tyrant after a kill and without one; the pack's Arachnotron after the Tyrant's
    kill and without it): each other demon entered 11 to 14 states and fired its own attacks. The verdict reads the
    demon's own state and action names from its brain description and emit, and passes all four (brainkeep3 counted
    three state names written for the first port and failed three)."""
    from mounts.doom_eternal.roster.live import fight_verdict

    m = C.member(demon, pack)
    if not m.emitted:
        pytest.skip(f"no emit of {demon}" + (f" in {pack}" if pack else ""))
    records = json.loads((FIXTURES / f"{run}-other.json").read_text(encoding="utf-8"))
    v = fight_verdict(records, C.fight_expect(m))
    assert v["verdict"] == "pass", v["seen"]
    assert v["seen"]["states_entered"] >= 11 and v["seen"]["actions_played"]


def test_the_frozen_run_of_the_bench_cvar_fails():
    """R-LV8's run under ai_alwaysStagger: the other Tyrant entered no state and played nothing for 25 s."""
    from mounts.doom_eternal.roster.live import fight_verdict

    m = C.member("tyrant")
    if not m.emitted:
        pytest.skip("no emit of the tyrant")
    records = json.loads((FIXTURES / "lv8vk18-bk2-other.json").read_text(encoding="utf-8"))
    v = fight_verdict(records, C.fight_expect(m))
    assert v["verdict"] == "fail" and v["seen"]["states_entered"] == 0


@pytest.mark.parametrize("demon", PORTS)
def test_a_wound_the_brain_reacts_to_yields_a_weapon_loss_case_from_the_graph(demon):
    """The weapon-loss case comes from the converted graph's own IsWoundActive links: the branch the open wound enters
    (with its child FSM's states), the states only the unwounded links reach, and the branch's distance windows. A
    graph that names no wound gives no case."""
    m = C.member(demon)
    if not m.emitted:
        pytest.skip(f"no emit of {demon}")
    cs = C.weapon_loss(m)
    br = C.wound_branches(m)
    assert len(cs) == len([w for w in br if br[w]["branch"]]) or not cs
    for c in cs:
        e = c["expect"]
        assert e["enters"] and set(e["enters"]) <= set(e["branch"]) and not set(e["barred"]) & set(e["branch"])
        assert e["threshold"] and c["kind"] in C.SOME_KINDS
        for wins in e["windows"].values():
            assert all(lo >= 0 and (hi is None or hi > lo) for lo, hi in wins)
