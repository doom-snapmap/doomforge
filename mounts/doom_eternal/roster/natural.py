"""Check single-enemy encounters against an idle host on the installed build."""
from __future__ import annotations

import json
import math
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from mounts.doom_eternal.roster import live, maps


def encounters(folder: Path):
    """Use the authored tile, its wrapper and its declared game entities on either source game's port."""
    from mounts.sdk.core.decl.decltext import parse, unquote
    from mounts.sdk.core.decl.inherit import effective_items, resolved
    from mounts.sdk.doom2016.modfolder.authoring import engine_name

    mod = json.loads((folder / "mod.json").read_bytes())
    salt = mod["snapmap-plus"]["salt"]
    tiles = json.loads((folder / "editor/toybox.json").read_bytes())["tiles"]

    def local_tree(kind, name):
        if not name.startswith(("entities/", "editor/templates/")):
            return None
        file = (folder / name).with_suffix(".decl")
        return parse(file.read_text(encoding="utf-8")) if file.is_file() else None

    for tile, row in tiles.items():
        wrapper = row.get("entity", "")
        if not wrapper.startswith("entities/"):
            continue
        tree = resolved(local_tree, "entitydef", wrapper)
        if tree is None:
            raise ValueError(f"{tile} is missing {wrapper}")
        if not tree.scalar("edit", "encounterToSpawn"):
            continue
        template = resolved(local_tree, "snapeditorentitydef", row["template"].removesuffix(".decl"))
        refs = template.find("edit", "buildGameRefEntityDefs") if template else None
        actors = [engine_name(salt, unquote(item.value)) for item in effective_items(refs)]
        if not actors:
            raise ValueError(f"{tile} has no expected game entity")
        yield {"tile": tile, "placeable": engine_name(salt, wrapper), "actors": actors,
               "salt": salt, "pack": mod["name"]}


def verdict(record, pack):
    """Assess one isolated encounter. Keeping a target alone cannot pass this check."""
    rows = record["samples"]
    health = [r["player_health"]["cur"] for r in rows if r.get("player_health")]
    targeted = [r for r in rows if r["targets"]["currentEnemy"]["is_player"]]
    shots = [e for e in record["events"] if e["kind"] == "proj.launch" and e.get("rel") == "owned"]
    damaged = any(b < a for a, b in zip(health, health[1:]))
    killed = bool(rows and (rows[-1].get("player_health") or {}).get("dead") and damaged)
    timed = [r for r in rows if r.get("s") is not None]
    window = timed[-1]["s"] - timed[0]["s"] if len(timed) >= 2 else 0
    lines = record["scripts"]
    status = re.compile(re.escape(pack) + r": running, (\d+) of (\d+) files? loaded, \d+ handlers? registered, ([1-9]\d*) entit")
    running = any(m and int(m[1]) > 0 and m[1] == m[2] for m in (status.search(s) for s in lines))
    stopped = any(f"Script stopped: {pack}," in s or f"{pack}: stopped for this map" in s for s in lines)
    failures = []
    if not running or stopped:
        failures.append("The encounter's mod did not keep its scripts running on the actor.")
    if not targeted:
        failures.append("The actor did not acquire the host.")
    if not shots and not damaged:
        failures.append("The actor neither launched a projectile nor damaged the host.")
    if not killed:
        late_hit = any(b["s"] - timed[0]["s"] >= window / 2 and b["player_health"]["cur"] < a["player_health"]["cur"]
                       for a, b in zip(timed, timed[1:]) if a.get("player_health") and b.get("player_health"))
        shot_times = [e["t"] for e in shots if isinstance(e.get("t"), (int, float))]
        baseline = record.get("start_ms") or (min(shot_times) if shot_times else 0)
        late_shot = bool(shot_times and (max(shot_times) - baseline) / 1000 >= window / 2)
        final_target = any(r["targets"]["currentEnemy"]["is_player"] and r["s"] >= timed[-1]["s"] - 3 for r in timed)
        if window < 30 or not final_target or not (late_hit or late_shot):
            failures.append("The living encounter did not sustain engagement over the observation window.")
    return {"verdict": "fail" if failures else "pass", "failures": failures,
            "seconds": round(window, 2) if len(timed) >= 2 else None,
            "owned_shots": len(shots), "damaged_host": damaged, "killed_host": killed,
            "host_target_samples": len(targeted), "samples": len(rows)}


def _sample(mem, actor, host, seconds, clock):
    from daemon.inspector.mem import walk
    from daemon.readers.combat import _health, _health_layout, _origin

    info, _ = walk(mem, actor, "idAI2", "aiVolatile.memory.enemyMemory.currentEnemy.info")
    target = info + mem.off("idEntityPtrInfo", "ptr")
    slots = [(e, mem.entity_slot(e)) for e in (actor, host)]
    health = _health_layout(mem.r, "idPlayer", "playerHealth")
    if not all(slot for _, slot in slots):
        raise ValueError("Missing host or actor slot")
    deadline = time.monotonic() + seconds * 2 + 15
    first = previous = None
    while True:
        for e, (slot, generation) in slots:
            if mem.u(slot, 8) != generation or mem.ptr(slot + 8) != e:
                raise ValueError("The host or encounter changed during the observation")
        hp = _health(mem.p, host, health)
        pos, dest = (_origin(mem.p, mem.r, e) for e in (actor, host))
        now = clock()
        if previous is not None and now is not None and now < previous:
            raise live.Stop("The game clock reset during the encounter")
        if now is not None:
            previous = now
            if first is None:
                first = now
        elapsed = (now - first) / 1000 if now is not None else None
        distance = math.dist(pos, dest) if pos is not None and dest is not None else None
        yield {"s": elapsed, "game_ms": now, "actor": pos, "player": dest, "distance": distance,
               "player_health": hp, "targets": {"currentEnemy": {"is_player": mem.ptr(target) == host}}}
        if (hp and hp["dead"]) or (elapsed is not None and elapsed >= seconds):
            return
        if time.monotonic() >= deadline:
            raise live.Stop("The game clock did not advance through the encounter")
        time.sleep(.25)


def _health_check(client, started_ms, baseline=None):
    from daemon.export_map import engine_error_level
    import psutil

    game = client.request("GET", "/game_state")
    if (game.get("doom_running") is not True or game.get("frida_attached") is not True or
            game.get("window_responsive") is not True or game.get("frozen") is not False or
            game.get("heartbeat_stale") is not False):
        raise live.Stop("The game is frozen, unresponsive or detached")
    pid = (game.get("build") or {}).get("pid")
    if type(pid) is not int or pid <= 0:
        raise live.Stop("The game process could not be identified")
    created_ms = int(psutil.Process(pid).create_time() * 1000)
    level = engine_error_level(client.request("GET", "/diagnostics/engine_error"))
    if level >= 6:
        raise live.Stop(f"Engine error level {level} contaminates this encounter")
    crash = client.request("GET", "/diagnostics/last_crash")
    if not isinstance(crash, dict) or (crash and type(crash.get("ts_ms")) is not int):
        raise live.Stop("The crash diagnostic is unavailable")
    state = (pid, created_ms, crash.get("ts_ms"), crash.get("rip"), crash.get("exception_type"))
    if crash and (crash["ts_ms"] >= started_ms or crash["ts_ms"] >= created_ms):
        raise live.Stop("The crash diagnostic reports a fault in the current game process")
    if baseline is not None and state != baseline:
        raise live.Stop("The game process or its crash record changed during this encounter")
    return state


def _script_status(pack):
    marker = "roster_" + uuid.uuid4().hex
    begin, end = marker + "_begin", marker + "_end"
    for command in (f"sh_scripts log {begin}", "sh_scripts", f"sh_scripts log {end}"):
        if not live.post("console", command=command).get("ok"):
            raise live.Stop("The game refused the script-status request")
    deadline = time.monotonic() + 6
    # The script console acknowledges an unknown log name only after its command has run.
    begin, end = (f'No mod named "{key}" has a script log from this map or the last one.' for key in (begin, end))
    while time.monotonic() < deadline:
        lines = [r["line"].strip() for r in live.get("/diagnostics/console_window?max_lines=1000")["lines"]]
        if begin in lines and end in lines:
            reply = lines[lines.index(begin) + 1:lines.index(end)]
            if any("Scripts run during Play" in s for s in reply):
                return [s for s in reply if pack in s]
            break
        time.sleep(.1)
    raise live.Stop("The current Play session did not answer sh_scripts")


def _subject(native_def, case):
    for actor in case["actors"]:
        if native_def == actor:
            return True
        if case.get("placement") == "actor":
            instance = f"{actor}_{case['uid']}"
            if native_def == instance or (native_def or "").endswith("/" + instance):
                return True
    return False


def _arm_observer(play, address):
    result = play.result()
    if result.get("verdict") != "CLEAN_PLAY":
        raise live.Stop(f"The encounter map did not enter Play: {result}")
    # With no hold or pin, the view-render probe supplies the game clock even when the enemy stands still.
    if not live.post("inspect_arm", address=hex(address), scope="target", sections=["hold", "projectile"]).get("ok"):
        raise live.Stop("Could not observe the encounter actor")
    return live.mark("Observe natural combat")


def _watch(case, fixture):
    from daemon.fixture_open import FixtureClient
    from daemon.inspector.mem import Mem
    from daemon.inspector.stream import events
    from daemon.procmem import backend_log_path

    started_ms = time.time_ns() // 1_000_000
    client = FixtureClient("http://127.0.0.1:8765", time.monotonic() + 180)
    baseline = _health_check(client, started_ms)
    if live.stage() == "PLAYING":
        live.post("exit_play")
    if not live.wait_stage("EDITOR", 45):
        raise live.Stop("Open a SnapMap editor map to run the roster check")
    log = backend_log_path()
    offset = log.stat().st_size
    if not live.post("open_rawmap", path=str(fixture)).get("ok"):
        raise live.Stop("The editor refused the encounter map")
    opened = client.wait_open(log, str(fixture), offset)
    if not opened.get("returned_ok") or opened.get("terminal"):
        raise live.Stop(f"Could not load the encounter map: {opened}")
    client.settled_editor()
    with closing(Mem()) as mem, ThreadPoolExecutor(max_workers=2) as executor:
        play = executor.submit(live.recipe, "play_test", return_to_editor=False)
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if play.done() and play.result().get("verdict") != "CLEAN_PLAY":
                raise live.Stop(f"The encounter map did not enter Play: {play.result()}")
            actors, hosts = [], []
            for e, n in mem.entities():
                if n == "player1" and "idPlayer" in mem.classes(e):
                    hosts.append(e)
                elif n and "idAI2" in mem.classes(e) and _subject(mem.entity(e)["def"], case):
                    actors.append(e)
            if len(actors) == len(hosts) == 1:
                break
            time.sleep(.08)
        else:
            raise ValueError("Expected one host and one modded enemy in the arena")
        actor = mem.entity(actors[0])["def"]
        armed = executor.submit(_arm_observer, play, actors[0])
        def clock():
            if not armed.done():
                return None
            armed.result()
            agent = live.post("inspect_status").get("agent") or {}
            ms = agent.get("t")
            return ms if agent.get("clock") == "ok" and type(ms) is int and ms > 0 else None

        rows = list(_sample(mem, actors[0], hosts[0], 40, clock))
        mark = armed.result()
        marks = events(live.post, max(0, mark - 1), ["mark"])
        launches = events(live.post, mark, ["proj.launch"])
    if live.stage() != "PLAYING":
        raise live.Stop("The encounter left Play before its script status could be checked")
    lines = _script_status(case["pack"])
    _health_check(client, started_ms, baseline)
    return {"actor": actor, "samples": rows, "start_ms": next((r["t"] for r in marks if r["seq"] == mark), None),
            "events": launches, "scripts": lines}


def run(pack, layout="front", placement="toybox"):
    if layout == "both" or placement == "both":
        sides = ("front", "rear") if layout == "both" else (layout,)
        modes = ("toybox", "actor") if placement == "both" else (placement,)
        return max(run(pack, side, mode) for mode in modes for side in sides)
    if layout not in ("front", "rear"):
        raise ValueError("Choose a front or rear start")
    if placement not in ("toybox", "actor"):
        raise ValueError("Choose a Toybox or named actor placement")
    from mounts.sdk.core import paths
    from tools.daemon.devinstall import default_paths
    from mounts.doom_eternal.roster.cases import packs

    if pack not in packs() or Path(pack).name != pack:
        raise ValueError("Choose a declared demon pack")
    mods = default_paths().mods.resolve()
    folder = (mods / pack).resolve()
    bench = (paths.home() / "bench").resolve()
    expected = bench / "natural-combat" / pack
    if placement == "actor":
        expected = expected / placement
    if layout == "rear":
        expected = expected / layout
    dest = paths.output_path(expected)
    if folder.parent != mods or dest.resolve() != expected:
        raise ValueError("The installed pack or its results directory is redirected")
    dest.mkdir(parents=True, exist_ok=True)
    fixture, report = dest / "encounter.rawmap.json", dest / "result.json"
    if any(file.resolve().parent != dest or file.is_symlink() for file in (fixture, report)):
        raise ValueError("The encounter map or results file is redirected")
    result = {}
    try:
        cases = list(encounters(folder))
        if not cases:
            raise ValueError(f"{folder} has no authored encounter tiles")
    except (OSError, KeyError, TypeError, ValueError) as error:
        report.write_text(json.dumps({"setup": {"verdict": "error", "failures": [str(error)]}}, indent=1), encoding="utf-8")
        raise
    for case in cases:
        tile = case["tile"]
        row = result[tile] = {"verdict": "error", "failures": []}
        try:
            if placement == "actor" and len(case["actors"]) != 1:
                raise ValueError(f"{tile} does not identify one actor to place directly")
            subject = case["actors"][0] if placement == "actor" else case["placeable"]
            plan = maps.build([subject], case["salt"], case["pack"], fixture, host_side=layout,
                              direct_actor=placement == "actor")
            entity, = plan["entities"].values()
            record = _watch(dict(case, placement=placement, uid=entity["uid"]), fixture)
            row.update(verdict(record, case["pack"]), record=record)
        except live.Stop as error:
            row["failures"].append(str(error))
            raise
        except Exception as error:
            row["failures"].append(f"{type(error).__name__}: {error}")
        finally:
            try:
                live.post("inspect_disarm")
                if live.stage() == "PLAYING":
                    live.post("exit_play")
            except Exception as error:
                row["verdict"] = "error"
                row["failures"].append(f"Could not finish the encounter: {error}")
                raise
            finally:
                report.write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(placement, layout, tile, row["verdict"], flush=True)
    return int(any(r["verdict"] != "pass" for r in result.values()))
