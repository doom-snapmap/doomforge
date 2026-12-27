import json
from types import SimpleNamespace

import pytest

from mounts.doom_eternal.roster import maps, natural


def test_encounter_uses_its_own_inherited_refs(tmp_path):
    files = {
        "mod.json": '{"name":"Pack","snapmap-plus":{"salt":"abcd1234"}}',
        "editor/toybox.json": '{"tiles":{"mist":{"entity":"entities/wrapper","template":"editor/templates/tile.decl"}}}',
        "entities/wrapper.decl": '{inherit = "entities/base";}',
        "entities/base.decl": '{edit = {encounterToSpawn = "decls/snapaiencounter/single";}}',
        "editor/templates/tile.decl": '{edit = {buildGameRefEntityDefs = {num = 1; item[0] = "entities/monster";}}}',
    }
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    case, = natural.encounters(tmp_path)
    assert case["actors"] == ["mods/abcd1234/monster"]
    assert case["placeable"] == "mods/abcd1234/wrapper"


@pytest.mark.parametrize(("layout", "offset"), [("front", 1000), ("rear", -600)])
def test_open_arena_places_idle_host_on_the_selected_side(tmp_path, layout, offset):
    file = tmp_path / "encounter.rawmap.json"
    tile = "mods/abcd1234/monster"
    plan = maps.build([tile], "abcd1234", "Pack", file, host_side=layout)
    data = json.loads(file.read_bytes())
    assert plan["validator"]["safe"] and not data.get("connections")
    assert len(plan["entities"]) == 1
    assert plan["start"][0] - plan["entities"]["monster"]["at"][0] == offset
    actor, = [r["entityDef"] for r in data["entities"] if r["entityDef"].get("inherit") == tile]
    assert set(actor["state"]["edit"]) == {"spawnPosition"}
    if layout == "rear":
        assert plan["start"][:2] == [-1800, 1000] and plan["entities"]["monster"]["at"][:2] == [-1200, 1000]
    assert data["snapmap-plus"]["mods"][0]["roots"] == [tile]


def test_named_actor_matches_the_native_saved_shape_and_only_its_own_instance(tmp_path):
    actor = "mods/abcd1234/ai/demon/tyrant"
    file = tmp_path / "direct.rawmap.json"
    plan = maps.build([actor], "abcd1234", "Pack", file, host_side="front", direct_actor=True)
    data = json.loads(file.read_bytes())
    placed, = [e for e in data["entities"] if e["entityDef"]["className"] == "idAI2"]
    assert placed["entityDef"]["inherit"] == actor
    assert set(placed["entityDef"]["state"]["edit"]) == {"spawnPosition"}
    assert not any(e["entityDef"]["className"] == "idPlaceableSnapAIEncounter" for e in data["entities"])
    uid = placed["uniqueId"]
    for name in ("entityEntRefs", "entityVarRefs"):
        indices = data["references"][name]["keyValues"]
        assert indices[uid] == indices[uid + 1]
    saved, = data["snapmap-plus"]["mods"]
    assert plan["validator"]["safe"] and saved["local"] and saved["roots"] == [actor] and "build" not in saved
    case = {"actors": [actor], "placement": "actor", "uid": uid}
    assert natural._subject(f"room/{actor}_{uid}", case)
    assert not natural._subject(f"room/{actor}_{uid + 1}", case)
    assert not natural._subject(f"room/snapmaps/unknown_{uid}", case)
    assert not natural._subject(f"room/{actor}_{uid}", dict(case, placement="toybox"))


RUNNING = "Pack: running, 2 of 2 files loaded, 16 handlers registered, 1 entity driven."


def row(t, hp=100, target=True):
    return {"s": t, "targets": {"currentEnemy": {"is_player": target}}, "player_health": {"cur": hp, "dead": hp <= 0}}


def shot(t, relation="owned"):
    return {"t": t, "kind": "proj.launch", "rel": relation}


def test_engagement_requires_sustained_own_attacks_and_a_healthy_script():
    trial = {"samples": [row(0), row(18), row(40)], "events": [shot(2000), shot(36000)],
             "start_ms": 1000, "scripts": [RUNNING, "Script stopped: Other, line 44"]}
    assert natural.verdict(trial, "Pack")["verdict"] == "pass"
    for change in ({"events": []}, {"events": [shot(36000, "near")]}, {"events": [shot(2000)]},
                   {"samples": [row(0), row(7)]}, {"samples": [row(0), row(18), row(40, target=False)]},
                   {"scripts": ["Other: running, 1 of 1 file loaded, 8 handlers registered, 1 entity driven."]},
                   {"scripts": [RUNNING, "Script stopped: Pack, line 1686"]}):
        assert natural.verdict({**trial, **change}, "Pack")["verdict"] == "fail", change


def test_a_melee_kill_can_finish_before_the_window_but_already_dead_cannot():
    record = {"samples": [row(0), row(3, 0)], "events": [], "scripts": [RUNNING]}
    assert natural.verdict(record, "Pack")["verdict"] == "pass"
    assert natural.verdict(dict(record, samples=[row(1, 0)]), "Pack")["verdict"] == "fail"


def test_observer_arms_an_in_frame_clock_without_holding_or_pinning(monkeypatch):
    from daemon.inspector.sections import registry

    requests = []
    def post(step, **args):
        requests.append((step, args))
        return {"ok": True}
    monkeypatch.setattr(natural.live, "post", post)
    monkeypatch.setattr(natural.live, "mark", lambda _: 3)
    assert natural._arm_observer(SimpleNamespace(result=lambda: {"verdict": "CLEAN_PLAY"}), 0x456) == 3
    (step, args), = requests
    assert step == "inspect_arm" and args["address"] == "0x456" and args["scope"] == "target"
    assert "hold" not in args and "pin" not in args
    sites = {site for name in args["sections"] for site in registry()[name].SITES}
    assert {"view_render_view", "proj_launch_effective"} <= sites


def test_sampler_keeps_health_when_physics_is_absent_at_spawn_or_death(monkeypatch):
    from daemon.inspector import mem as inspector
    from daemon.readers import combat

    actor, host = 1, 2
    mem = SimpleNamespace(p=None, r=None, off=lambda *_: 0, entity_slot=lambda e: (e * 10, 1),
                          u=lambda *_: 1, ptr=lambda addr: {18: actor, 28: host, 100: host}[addr])
    hp = iter([None, {"cur": 100, "dead": False}, {"cur": 0, "dead": True}])
    pos = iter([None, None, [0, 0, 0], [10, 0, 0], [1, 0, 0], None])
    monkeypatch.setattr(inspector, "walk", lambda *args: (100, None))
    monkeypatch.setattr(combat, "_origin", lambda *args: next(pos))
    monkeypatch.setattr(combat, "_health", lambda *args: next(hp))
    monkeypatch.setattr(combat, "_health_layout", lambda *args: None)
    monkeypatch.setattr(natural.time, "sleep", lambda _: None)
    clock = iter([None, 2000, 2900])
    rows = list(natural._sample(mem, actor, host, 30, lambda: next(clock)))
    assert [r["distance"] for r in rows] == [None, 10, None]
    assert [r["s"] for r in rows] == [None, 0, .9]
    assert natural.verdict({"samples": rows, "events": [], "scripts": [RUNNING]}, "Pack")["killed_host"]
    monkeypatch.setattr(combat, "_health", lambda *args: {"cur": 100, "dead": False})
    monkeypatch.setattr(combat, "_origin", lambda *args: [0, 0, 0])
    clock = iter([1500, 16500, 31500])
    rows = list(natural._sample(mem, actor, host, 30, lambda: next(clock)))
    idle = natural.verdict({"samples": rows, "events": [], "scripts": [RUNNING]}, "Pack")
    assert idle["seconds"] == 30 and idle["verdict"] == "fail" and not idle["damaged_host"]
    wall = iter([0.0, 80.0])
    monkeypatch.setattr(natural.time, "monotonic", lambda: next(wall))
    with pytest.raises(natural.live.Stop, match="game clock did not advance"):
        list(natural._sample(mem, actor, host, 30, lambda: 1500))


def test_a_failed_open_saves_the_case_and_cleans_up(tmp_path, monkeypatch):
    from mounts.sdk.core import paths
    from tools.daemon import devinstall
    from mounts.doom_eternal.roster import cases

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    monkeypatch.setattr(cases, "packs", lambda: ["pack"])
    monkeypatch.setattr(devinstall, "default_paths", lambda: SimpleNamespace(mods=tmp_path / "mods"))
    monkeypatch.setattr(natural, "encounters", lambda folder: [
        {"tile": "enemy", "placeable": "tile", "actors": ["actor"], "salt": "s", "pack": "Pack"}])
    monkeypatch.setattr(maps, "build", lambda *args, **kwargs: {"entities": {"test": {"uid": 42}}})
    def watch(case, path):
        raise natural.live.Stop("editor refused")
    monkeypatch.setattr(natural, "_watch", watch)
    calls = []
    monkeypatch.setattr(natural.live, "post", calls.append)
    monkeypatch.setattr(natural.live, "stage", lambda: "EDITOR")
    with pytest.raises(natural.live.Stop, match="editor refused"):
        natural.run("pack")
    result = json.loads((tmp_path / "bench/natural-combat/pack/result.json").read_bytes())
    assert result["enemy"] == {"verdict": "error", "failures": ["editor refused"]}
    assert calls == ["inspect_disarm"]
    with pytest.raises(ValueError, match="declared"):
        natural.run("../pack")
    monkeypatch.setattr(natural, "_watch", lambda case, path: {
        "samples": [row(0), row(20, 0)], "events": [], "scripts": [RUNNING]})
    assert natural.run("pack", "both", "both") == 0
    reports = tmp_path / "bench/natural-combat/pack"
    assert {p.relative_to(reports).as_posix() for p in reports.rglob("result.json")} == {
        "result.json", "rear/result.json", "actor/result.json", "actor/rear/result.json"}
    rear = tmp_path / "bench/natural-combat/pack/rear/result.json"
    assert json.loads(rear.read_bytes())["enemy"]["killed_host"]
    def missing(folder):
        raise FileNotFoundError("missing Toybox")
    monkeypatch.setattr(natural, "encounters", missing)
    with pytest.raises(FileNotFoundError):
        natural.run("pack")
    result = json.loads((tmp_path / "bench/natural-combat/pack/result.json").read_bytes())
    assert result == {"setup": {"verdict": "error", "failures": ["missing Toybox"]}}
    assert json.loads(rear.read_bytes())["enemy"]["verdict"] == "pass"


@pytest.mark.parametrize("fault", ["frozen", "heartbeat_stale", "window_responsive", "doom_running", "frida_attached",
                                  "fatal", "new_crash", "current_process_crash", "changed_identity", "new_process"])
def test_unhealthy_game_invalidates_previous_fight_evidence(fault, monkeypatch):
    import psutil
    monkeypatch.setattr(psutil, "Process", lambda pid: SimpleNamespace(create_time=lambda: .008))
    game = {"doom_running": True, "frida_attached": True, "window_responsive": True,
            "frozen": False, "heartbeat_stale": False, "build": {"pid": 110}}
    answers = {"/game_state": game, "/diagnostics/last_crash": {"ts_ms": 5, "rip": "old"},
               "/diagnostics/engine_error": {"recorded": False}}
    client = SimpleNamespace(request=lambda _, path: answers[path])
    boundary = natural._health_check(client, 10)
    assert natural._health_check(client, 10, boundary) == boundary
    if fault in game:
        game[fault] = not game[fault]
    elif fault == "fatal":
        answers["/diagnostics/engine_error"] = {"level": 6}
    elif fault == "new_crash":
        answers["/diagnostics/last_crash"] = {"ts_ms": 10, "rip": "old"}
    elif fault == "current_process_crash":
        answers["/diagnostics/last_crash"] = {"ts_ms": 9, "rip": "old"}
    elif fault == "new_process":
        game["build"]["pid"] = 111
    else:
        answers["/diagnostics/last_crash"] = {"ts_ms": 5, "rip": "new"}
    with pytest.raises(natural.live.Stop):
        natural._health_check(client, 10, boundary)


def test_only_status_inside_the_current_console_query_counts(monkeypatch):
    lines = [RUNNING, "Scripts run during Play, on the host."]
    def post(step, *, command):
        if " log " in command:
            key = command.split()[-1]
            lines.append(f'No mod named "{key}" has a script log from this map or the last one.')
        else:
            lines.extend(["Script stopped: Pack, line 1686", "Scripts run during Play, on the host."])
        return {"ok": True}
    monkeypatch.setattr(natural.live, "post", post)
    monkeypatch.setattr(natural.live, "get", lambda _: {"lines": [{"line": s} for s in lines]})
    assert natural._script_status("Pack") == ["Script stopped: Pack, line 1686"]
    monkeypatch.setattr(natural.live, "post", lambda *args, **kwargs: {"ok": False})
    with pytest.raises(natural.live.Stop, match="refused"):
        natural._script_status("Pack")
