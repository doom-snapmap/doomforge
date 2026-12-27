"""The live runner: drives every case of a plan (tools.roster.cases) on the installed game through the daemon.

One driver at a time: the daemon's live-surface lock arbitrates, and a human who takes the surface stops the run (the
daemon refuses each step with ``remote_session_active``; the runner reports it and stops). Nothing is killed: the game
is quit by its own console and booted by the daemon's recipe. Each case's records and verdict are written under the
run folder (by default ``.local/doomforge/bench/current``):

    <renderer>/<case id>.json      the case, its records and its verdict
    summary.json, summary.txt      one row per case and renderer

Verdicts: ``pass``, ``fail`` (with what the data expected and what was seen), ``not_reached`` (the case could not be
driven: the target gone, a refusal), ``error`` (the runner itself failed: the traceback).
"""
from __future__ import annotations

import collections
import json
import math
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
PY = sys.executable

PHASES = ("idle", "walk", "attack", "hits", "die", "burn")


class Stop(Exception):
    """The run cannot go on (the human took the surface, the game is down)."""


# ------------------------------------------------------------------------------------------------ the daemon
def _http():
    from daemon import http_client
    return http_client


def post(step: str, timeout: float = 120, **body) -> dict:
    r = _http().post(step, timeout=timeout, **body)
    reason = (r or {}).get("reason") if isinstance(r, dict) else None
    if reason in ("remote_session_active", "remote_takeover_requested"):
        raise Stop(f"the human holds the live surface ({reason})")
    return r


def recipe(name: str, timeout: float = 600, **body) -> dict:
    return _http().request("POST", f"/recipe/{name}", body, timeout)


def get(path: str, timeout: float = 60) -> dict:
    return _http().get(path, timeout=timeout)


def stage() -> str | None:
    try:
        return get("/pipeline/state").get("stage")
    except Exception:                       # noqa: BLE001 - the daemon or the game is down
        return None


def wait_stage(want: str, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if stage() == want:
            return True
        time.sleep(0.5)
    return False


def events(since: int = 0) -> list:
    from daemon.inspector import stream
    return stream.events(lambda step, **kw: _http().post(step, **kw), since)


def mark(label: str) -> int:
    return post("inspect_mark", label=label).get("seq") or 0


# ------------------------------------------------------------------------------------------------ the session
def install(folder: Path, lane: str, name: str) -> dict:
    return recipe("mod_install", source=str(folder), lane=lane, name=name)


def renderer(want: str) -> None:
    """Boot the game on ``want`` (vulkan | opengl): the daemon's renderer switch, the game quit by its own console when
    it runs on the other one, then booted to the editor."""
    running = ((get("/game_state") or {}).get("build") or {}).get("renderer")
    if running and str(running).lower().startswith(want) and stage() in ("EDITOR", "PLAYING"):
        return
    recipe("renderer_switch", renderer=want)              # the boot renderer (DOOMConfig.local r_renderAPI)
    if stage() == "PLAYING":
        post("exit_play", timeout=180)
    if stage() in ("EDITOR", "PLAYING", "MENU"):
        post("console", command="quit")
        time.sleep(20)
    r = recipe("reach_editor", boot_if_down=True, timeout=900)
    if not wait_stage("EDITOR", 600):
        raise Stop(f"the game did not reach the editor on {want}: {str(r)[:200]}")


def load_map(path: Path) -> None:
    if stage() == "PLAYING":
        post("exit_play", timeout=180)
    if stage() != "EDITOR":
        recipe("reach_editor", boot_if_down=False)
        if not wait_stage("EDITOR", 120):
            raise Stop("the editor could not be reached")
    post("console", command='sh_rawmaps load "%s"' % str(path).replace("\\", "/"))
    time.sleep(12)


# A map's own positions (its entities' edit spawnPosition) are not the world's: SnapMap puts the map's room at a module
# offset (the arena's is (1152, -2944), R-LV9). play() measures it as the player's world feet at the spawn less the map's
# player start, and world() moves a map position by it; a teleport to a map position needs it (the berserk pickup, the
# isolation spots). z is left as the map's (the arena's floor is at 0 in both).
_START: list | None = None
_OFFSET = [0.0, 0.0, 0.0]


def world(spot: list) -> list:
    return [spot[0] + _OFFSET[0], spot[1] + _OFFSET[1], spot[2] + _OFFSET[2]]


def _measure_offset() -> None:
    if not _START:
        return
    end = time.time() + 15
    while time.time() < end:
        try:
            f = get("/read/player_feet").get("feet") or []
        except Exception:                   # noqa: BLE001 - the reader is busy; try again
            f = []
        if len(f) == 3 and (abs(f[0]) > 1 or abs(f[1]) > 1):
            _OFFSET[0], _OFFSET[1] = f[0] - _START[0], f[1] - _START[1]
            return
        time.sleep(0.5)
    raise Stop("the player's world position at the spawn could not be read (the map-to-world offset)")


def play() -> None:
    post("play")
    if not wait_stage("PLAYING", 60):
        raise Stop("the map did not reach Play")
    time.sleep(6)
    _measure_offset()                      # before any teleport: the player stands on the map's player start
    for c in ("god", "infiniteHealth", "g_infiniteAmmo 1"):
        post("console", command=c)


def actors(entitydef: str) -> list[dict]:
    tail = entitydef.split("/", 2)[-1] if entitydef.startswith("mods/") else entitydef
    a = get("/read/combat?inventory=0&all_actors=1").get("actors", [])
    leaf = tail.rsplit("/", 1)[-1]
    return [row for row in a if (name := row.get("name")) and leaf in name and "/ai/" in "/" + name]


def arm(entitydef: str, sections: list[str], hold: str | None = None, scope: str = "all") -> dict:
    tail = entitydef.split("/", 2)[-1] if entitydef.startswith("mods/") else entitydef
    body = dict(entity_def=tail, nearest_player=True, scope=scope, capacity=400000, sections=sections)
    if hold:
        body["hold"] = hold
    return post("inspect_arm", **body)


def pulse() -> dict:
    return (post("inspect_status").get("agent") or {}).get("pulse") or {}


def face(dist: float, side_deg: float = 90.0) -> bool:
    """The player ``dist`` units from the armed demon's origin at ``side_deg`` degrees about it, looking at it."""
    p = pulse()
    pos = p.get("pos")
    if p.get("gone") or not pos:
        return False
    a = math.radians(side_deg)
    ex, ey, ez = pos[0] + math.cos(a) * dist, pos[1] + math.sin(a) * dist, pos[2] + 90.0
    dx, dy, dz = pos[0] - ex, pos[1] - ey, pos[2] + 150.0 - ez
    post("player_teleport", x=ex, y=ey, z=ez, yaw=math.degrees(math.atan2(dy, dx)),
         pitch=-math.degrees(math.atan2(dz, math.hypot(dx, dy))), mode="view")
    return True


def give(weapon: str) -> None:
    post("console", command=f"give {weapon}")
    time.sleep(2.5)


def damage_stagger(since: int, limit: float = 90.0):
    """Rockets to 1,500 health, then the chaingun, until the armed demon's own threat table staggers it (a sync.pain
    into a stagger): the stagger its alert cycle takes and ends. Never the debug cvar ai_alwaysStagger, which
    staggers every AI of the map for good (R-SK1)."""
    def started():
        return next((e for e in events(since) if e.get("kind") == "sync.pain" and "STAGGER" in str(e.get("to"))
                     and e.get("rel") == "self"), None)

    def health():
        hs = [e for e in events(since) if e.get("kind") == "pain.row_result" and e.get("health_fraction") is not None]
        return hs[-1]["health_fraction"] * 10000 if hs else 10000.0

    t0 = time.time()
    give("weapon/player/coop/loadout/rocket_launcher_mp_base")
    while time.time() - t0 < limit and health() > 1500 and not started():
        if not face(500):
            return None
        post("player_fire", seconds=0.12, presses=1, settle_ms=0)
        time.sleep(0.9)
    give("weapon/player/coop/loadout/chaingun_mp_base")
    while time.time() - t0 < limit and not started():
        if not face(500):
            return None
        post("player_fire", seconds=0.2, presses=1, settle_ms=0)
    return started()


# ------------------------------------------------------------------------------------------------ the console
def klass(text: str) -> str:
    """A console line's class: its text with quoted names, hex, paths and numbers replaced (the gate's console rows
    compare classes)."""
    t = text.strip()
    t = re.sub(r"^\[snapmap\+\] \S+ \S+ ", "[snapmap+] ", t)
    t = re.sub(r'"[^"]*"', '"*"', t)
    t = re.sub(r"'[^']*'", "'*'", t)
    t = re.sub(r"0x[0-9a-fA-F]+", "0x*", t)
    t = re.sub(r"\b[\w./\\-]+/[\w./\\-]+", "<path>", t)
    t = re.sub(r"-?\d+(\.\d+)?", "#", t)
    return t[:200]


class Console(threading.Thread):
    def __init__(self, since_ms: int):
        super().__init__(daemon=True)
        self.since, self.lines, self.seen = since_ms, [], set()
        self.finished = threading.Event()

    def poll(self):
        r = get(f"/diagnostics/console_window?since_ms={self.since}&max_lines=10000", timeout=30)
        for ln in r.get("lines") or []:
            key = (ln["ts_ms"], ln["line"])
            if key not in self.seen:
                self.seen.add(key)
                self.lines.append(ln)
                self.since = max(self.since, ln["ts_ms"])

    def run(self):
        while not self.finished.is_set():
            try:
                self.poll()
            except Exception:              # noqa: BLE001 - one failed read; the next one takes it up
                pass
            self.finished.wait(2)

    def finish(self):
        if not self.finished.is_set():
            self.finished.set()
            self.join()
            self.poll()


def summary_text(lines: list, phases: list, t0: int) -> str:
    """The console capture in the form the gate's console section reads (``gate --console PORT STOCK``)."""
    def where(ts):
        name = "load"
        for n, w in phases:
            if ts >= w:
                name = n
        return name
    classes = collections.OrderedDict()
    for ln in lines:
        k = klass(ln["line"])
        c = classes.setdefault(k, {"count": 0, "first_ms": ln["ts_ms"] - t0, "first_phase": where(ln["ts_ms"]),
                                   "phases": collections.Counter(), "examples": []})
        c["count"] += 1
        c["phases"][where(ln["ts_ms"])] += 1
        if len(c["examples"]) < 2 and ln["line"].strip() not in c["examples"]:
            c["examples"].append(ln["line"].strip()[:300])
    out = []
    for k, c in sorted(classes.items(), key=lambda kv: -kv[1]["count"]):
        out.append(f"{c['count']:6d}  first +{c['first_ms']} ms ({c['first_phase']}); per phase {dict(c['phases'])}")
        out.append(f"        class: {k}")
        out += [f"        e.g.   {e}" for e in c["examples"]]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------------ the cases
def _kill(case: dict, ctx: dict) -> dict:
    from daemon.inspector import syncdrive as SD
    from daemon.inspector.sections import sync as SYNC

    d, exp = case["drive"], case["expect"]
    arm(ctx["entitydef"], ["identity", "sync", "anim", "sound", "gore", "hold"], hold="place")
    since = mark(case["id"])
    if d["how"] == "chainsaw":
        cmd = [PY, "-m", "daemon.inspector.syncdrive", exp["kill"], "--from", d["approach"], "--chainsaw", "--free-fuel",
               "--expected", str(ctx["sync_expected"])]
        r = subprocess.run(cmd, cwd=str(TOOLS), capture_output=True, text=True, timeout=600)
        log = r.stdout[-4000:]
    elif d["how"] == "berserk" and ctx.get("berserk_at"):
        log = _berserk(case, ctx)
        since = log.pop("since")
    else:
        SD.arm_kill(d["approach"])
        damage_stagger(since)
        time.sleep(10)
        log = ""
    ev = events(since)
    t = SYNC.trace(ev, json.loads(Path(ctx["sync_expected"]).read_text(encoding="utf-8")))
    row = next((k for k in t["kills"] if k.get("kill") == exp["kill"]), None) or {}
    v = row.get("verdict")
    return {"verdict": "pass" if v == "played" else "not_reached" if v in (None, "not_reached") else "fail",
            "seen": {k: row.get(k) for k in ("verdict", "missing", "why", "sound_verdict")}, "log": log, "records": ev}


def _berserk(case: dict, ctx: dict) -> dict:
    """A berserk kill: the player takes the map's berserk pickup (teleported onto it, at its world position), then
    meets the demon at the kill's approach and punches. A berserk kill asks no stagger (its interactions' required pain
    is PAIN_NONE), so the reaction fires on the demon's next sync query instead of on a stagger, and the damage drive is
    not run (with the berserk the player holds the fists, and a punch at the approach is the kill's input)."""
    from daemon.inspector import syncdrive as SD

    d, exp = case["drive"], case["expect"]
    bx, by, bz = world(ctx["berserk_at"])
    post("player_teleport", x=bx, y=by, z=bz + 20, yaw=0, mode="teleport")
    weapon = None
    for _ in range(12):
        time.sleep(0.5)
        weapon = str((get("/read/combat?inventory=0").get("player") or {}).get("weapon") or "")
        if "fist" in weapon.lower() or "berserk" in weapon.lower():
            break
    arm(ctx["entitydef"], ["identity", "sync", "anim", "sound", "gore", "hold"], hold="place")
    since = mark(case["id"])
    table = json.loads(Path(ctx["sync_expected"]).read_text(encoding="utf-8"))
    tries = 0
    for tries in range(1, 5):
        SD.arm_kill(d["approach"], on={"kind": "sync.query"}, timeout_s=20.0)
        time.sleep(4)
        if SD.started(events(since), table, exp["kill"]):
            break
    time.sleep(10)
    return {"since": since, "weapon_after_pickup": weapon, "tries": tries}


def _wound(case: dict, ctx: dict) -> dict:
    exp = case["expect"]
    arm(ctx["entitydef"], ["identity", "gore", "damage", "hold"], hold="place")
    out = Path(ctx["dir"]) / (case["id"].replace(":", "_").replace("/", "_") + ".gore.json")
    # enough shots to pass the wound's own threshold: goredrive's 10 heavy-rifle rounds lose at most about 200 health
    # on a sphere (R-LV9: a leg wound of threshold 250 refused 10 of 10 by "threshold"); it stops at
    # the opening (--stop-open), so a low threshold costs nothing more
    shots = max(10, int(float(exp.get("threshold") or 0) / 20.0 * 1.5) + 5)
    cmd = [PY, "-m", "daemon.inspector.goredrive", exp["wound"], "--side", case["drive"]["side"], "--stop-open",
           "--shots", str(shots), "--out", str(out)]
    r = subprocess.run(cmd, cwd=str(TOOLS), capture_output=True, text=True, timeout=600)
    log = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    row = next((w for run in log.get("runs") or [] for w in (run.get("trace") or {}).get("wounds") or []
                if w.get("wound") == exp["wound"]), None) or {}
    v = row.get("verdict")
    return {"verdict": "pass" if v == "opened" else "not_reached" if v in (None, "not_tested") else "fail",
            "seen": {"verdict": v, "allowed": exp.get("allowed")}, "log": r.stdout[-3000:]}


def fight_verdict(records: list, expect: dict) -> dict:
    """The verdict of a fight from its brain and anim records (the demon's own, ``rel`` self): pass when the brain
    entered states of its graph and played an action of its own (tools.roster.cases.actions_of: an attack, an evade,
    a throw). Each name is the demon's own, from its brain description and emit; none is written here."""
    mine = [e for e in records if e.get("rel", "self") == "self"]
    names = set(expect.get("state_names") or [])
    entered = collections.Counter(str(e.get("state")) for e in mine if e.get("kind") == "brain.enter"
                                  and (not names or str(e.get("state")) in names))
    nodes = collections.Counter(f"{e.get('subweb')}/{e.get('node')}" for e in mine if e.get("kind") == "anim.node")
    acted = sorted(n for n in nodes if n in set(expect["actions"]))
    return {"verdict": "pass" if entered and acted else "fail",
            "seen": {"states_entered": sum(entered.values()), "states": entered.most_common(10),
                     "actions_played": acted, "attacks_played": sorted(n for n in acted if n in set(expect["attacks"]))}}


def _fight(case: dict, ctx: dict, entitydef: str | None = None) -> dict:
    d = case["drive"]
    # the demon first, then the arm: armed before the player faced it, the fight case read nothing on either renderer
    # (R-LV9 roster3), while the isolation case, armed after the player stands by, read the brain
    face(d["dist"])
    time.sleep(1)
    armed = arm(entitydef or ctx["entitydef"], ["identity", "anim", "brain"], scope="target")
    since = mark(case["id"])
    time.sleep(d["seconds"])
    ev = events(since)
    return dict(fight_verdict(ev, case["expect"]), records=ev, armed=armed)


def _brain_window(since: int, feet: list | None) -> dict:
    """The armed demon's brain after ``since``: the states entered (in order, with the demon's distance from the
    standing player in metres when the record carries the demon's position) and the attacks picked."""
    upm = 52.49343832020997                 # DOOM 2016 units per Eternal metre (doomforge/doom2016/units.py)
    ev = events(since)
    entered = []
    for e in ev:
        # a state is entered by an FSM's start (brain.enter) or by a link taken into it (brain.link, its "to")
        if e.get("kind") in ("brain.enter", "brain.link") and e.get("rel", "self") == "self":
            at = e.get("at")
            dist = (round(math.dist(at[:2], feet[:2]) / upm, 2)
                    if isinstance(at, list) and len(at) >= 2 and feet else None)
            state = e.get("state") if e.get("kind") == "brain.enter" else e.get("to")
            entered.append({"t": e.get("t"), "state": str(state), "fsm": e.get("fsm"), "dist_m": dist})
    attacks = collections.Counter(str(e.get("node") or e.get("pick")) for e in ev
                                  if e.get("kind") == "brain.attack" and e.get("rel", "self") == "self")
    return {"entered": entered, "attacks": dict(attacks), "records": ev}


def _weapon_loss(case: dict, ctx: dict) -> dict:
    """Fight, open the wound the brain reacts to, fight on; the brain's states and attacks before and after."""
    d, exp = case["drive"], case["expect"]
    sections = ["identity", "anim", "brain"]
    arm(ctx["entitydef"], sections, scope="target")
    face(d["dist"])
    since = mark(case["id"] + " before")
    time.sleep(d["before_s"])
    before = _brain_window(since, (get("/read/player_feet") or {}).get("feet"))
    # the opening, with the brain's notes on (R-GV1): goredrive drives the armed target, so the gore and damage
    # sections it reads ride with the brain's (its W note at the opening) and sync's (the pain the falter sets)
    arm(ctx["entitydef"], ["identity", "gore", "damage", "brain", "sync", "anim", "hold"], hold="place")
    opening = mark(case["id"] + " opening")
    shots = max(10, int(float(exp.get("threshold") or 0) / 20.0 * 1.5) + 5)
    out = Path(ctx["dir"]) / (case["id"].replace(":", "_").replace("/", "_") + ".gore.json")
    cmd = [PY, "-m", "daemon.inspector.goredrive", exp["wound"], "--side", d["side"], "--stop-open",
           "--shots", str(shots), "--out", str(out)]
    r = subprocess.run(cmd, cwd=str(TOOLS), capture_output=True, text=True, timeout=900)
    log = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    row = next((w for run in log.get("runs") or [] for w in (run.get("trace") or {}).get("wounds") or []
                if w.get("wound") == exp["wound"]), None) or {}
    opened = row.get("verdict") == "opened"
    time.sleep(3)                           # the falter's clip plays out
    open_ev = events(opening)
    w_notes = [str(e.get("text")) for e in open_ev if e.get("kind") == "brain.note" and str(e.get("text", "")).startswith("W")]
    pains = [{"t": e.get("t"), "from": e.get("from"), "to": e.get("to")} for e in open_ev
             if e.get("kind") == "sync.pain" and e.get("rel", "self") == "self"]
    pain_left = pains[-1]["to"] if pains else None
    arm(ctx["entitydef"], sections, scope="target")
    face(d["dist"])                         # the player stands still from here: each distance is to this spot
    feet = (get("/read/player_feet") or {}).get("feet")
    since = mark(case["id"] + " after")
    time.sleep(d["after_s"])
    after = _brain_window(since, feet)
    # then one stand inside each window the case reads (a bounded window's middle; an open one 2 m past its edge),
    # d["window_s"] each, so every window can be seen entered in one run
    upm = 52.49343832020997
    stands = []
    for state, wins in exp["windows"].items():
        for lo, hi in wins:
            metres = (lo + hi) / 2.0 if hi is not None else lo + 2.0
            face(metres * upm)
            sfeet = (get("/read/player_feet") or {}).get("feet")
            s = mark(f"{case['id']} {state} at {metres:g} m")
            time.sleep(d.get("window_s", 20))
            w = _brain_window(s, sfeet)
            stands.append({"state": state, "window": [lo, hi], "stand_m": metres, **w})
    windows_seen = []
    for st in stands:
        lo, hi = st["window"]
        hit = [e for s2 in stands for e in s2["entered"] if e["state"] == st["state"] and e["dist_m"] is not None
               and e["dist_m"] >= lo - 0.5 and (hi is None or e["dist_m"] <= hi + 0.5)]
        hit += [e for e in after["entered"] if e["state"] == st["state"] and e["dist_m"] is not None
                and e["dist_m"] >= lo - 0.5 and (hi is None or e["dist_m"] <= hi + 0.5)]
        windows_seen.append({"state": st["state"], "window": [lo, hi], "entries": len(hit)})
    every = after["entered"] + [e for st in stands for e in st["entered"]]
    branch, barred = set(exp["branch"]), set(exp["barred"])
    in_branch = sorted({e["state"] for e in every if e["state"] in branch})
    in_barred = sorted({e["state"] for e in every if e["state"] in barred})
    outside = []
    for e in every:
        wins = exp["windows"].get(e["state"])
        if wins and e["dist_m"] is not None and not any(
                e["dist_m"] >= lo - 0.5 and (hi is None or e["dist_m"] <= hi + 0.5) for lo, hi in wins):
            outside.append(e)
    # R-GV1: the brain asks the engine for the wound's pain once the engine opened it (a W note: taken, or why not),
    # and the pain field is clear again once the falter's clip ended
    pain_ok = not pains or str(pain_left or "PAIN_NONE") == "PAIN_NONE"
    ok = (opened and in_branch and not in_barred and not outside
          and all(w["entries"] for w in windows_seen) and bool(w_notes) and pain_ok)
    seen = {"opened": opened, "wound_verdict": row.get("verdict"), "w_notes": w_notes, "pains": pains,
            "pain_left": pain_left, "branch_entered": in_branch,
            "barred_entered": in_barred, "outside_window": outside, "windows_seen": windows_seen,
            "before": {"states": sorted({e["state"] for e in before["entered"]}), "attacks": before["attacks"]},
            "after": {"states": sorted({e["state"] for e in after["entered"]}), "attacks": after["attacks"],
                      "gated": [e for e in after["entered"] if e["state"] in exp["windows"]]},
            "stands": [{k: st[k] for k in ("state", "window", "stand_m", "attacks")}
                       | {"states": sorted({e["state"] for e in st["entered"]}),
                          "gated": [e for e in st["entered"] if e["state"] in exp["windows"]]} for st in stands]}
    return {"verdict": "pass" if ok else "fail", "seen": seen, "log": r.stdout[-3000:],
            "records": {"before": before["records"], "opening": open_ev, "after": after["records"],
                        "stands": [st["records"] for st in stands]}}


def _death(case: dict, ctx: dict) -> dict:
    arm(ctx["entitydef"], ["identity", "fx", "anim"], scope="target")
    since = mark(case["id"])
    give("weapon/player/coop/loadout/heavy_assault_rifle_mp_base")
    post("console", command="ai_damageScale 40")
    t0 = time.time()
    gone = False
    while time.time() - t0 < 60:
        if pulse().get("gone"):
            gone = True
            break
        if face(400):
            post("player_fire", seconds=0.3, presses=1, settle_ms=0)
        time.sleep(0.4)
    post("console", command="ai_damageScale 1")
    ev = events(since)
    burn = any(e.get("kind") == "fx.start" and e.get("cond") == case["expect"]["burn"] for e in ev)
    death_node = any(e.get("kind") == "anim.node" and "death" in str(e.get("subweb") or "") for e in ev)
    return {"verdict": "pass" if gone and burn else "fail",
            "seen": {"removed": gone, "burn_started": burn, "death_node_played": death_node,
                     "fx_conds": sorted({str(e.get("cond")) for e in ev if e.get("kind") == "fx.start"}),
                     "seconds": round(time.time() - t0, 1)}, "records": ev}


def _snapmap(case: dict, ctx: dict) -> dict:
    found = actors(case["expect"]["entitydef"])
    return {"verdict": "pass" if found else "fail",
            "seen": {"spawned": [a.get("name") for a in found], "expect": case["expect"]}}


def _console(case: dict, ctx: dict) -> dict:
    """The demon's life (idle, walk, attack, hits, die, burn) with the console read throughout; the summary goes beside
    the case for the gate's console section (the stock stand-in's capture is the same run on its own map)."""
    t0 = int(time.time() * 1000)
    rd = ctx["console"]
    phases = []

    def phase(name, seconds, action=None):
        phases.append((name, int(time.time() * 1000)))
        if action:
            action()
        time.sleep(seconds)
    arm(ctx["entitydef"], ["identity"], scope="target")
    post("console", command="notarget")
    phase("idle", 20)
    post("console", command="notarget")
    phase("walk", 25, lambda: face(1200))
    phase("attack", 20, lambda: face(350))
    post("console", command="ai_damageScale 0.15")
    phase("hits", 15, lambda: [post("player_fire", seconds=0.3, presses=1, settle_ms=0) for _ in range(10)])
    post("console", command="ai_damageScale 40")
    phase("die", 10, lambda: [post("player_fire", seconds=0.3, presses=1, settle_ms=0) for _ in range(10)])
    post("console", command="ai_damageScale 1")
    phase("burn", 12)
    rd.finish()
    text = summary_text(rd.lines, phases, t0)
    out = Path(ctx["dir"]) / (case["id"].replace(":", "_").replace("/", "_") + ".console.txt")
    out.write_text(text, encoding="utf-8")
    report = Path(ctx["result_dir"]) / out.name
    return {"verdict": "pass", "seen": {"lines": len(rd.lines), "summary": str(report),
                                        "next": case["expect"]["gate"].replace("PORT", str(report))}}


def _stand_by(spot: list, dist: float) -> None:
    """The player ``dist`` units from a placed spot (+y, away from the other demons along x), so that arming on the
    nearest demon takes the demon of that spot."""
    x, y, z = world(spot)
    post("player_teleport", x=x, y=y + dist, z=z + 100, yaw=-90, mode="teleport")
    time.sleep(1)


def _isolation(case: dict, ctx: dict) -> dict:
    """One demon of a mod killed (staggered by damage, its own first glory kill) while another demon of the same mod
    (its twin, or a pack's other member) keeps fighting; and the control, the same steps without the kill."""
    exp = case["expect"]
    spots = ctx["iso_spots"]
    killed_at = spots[exp["killed"]][0]
    other_at = spots[exp["keeps_fighting"]][1 if exp.get("twin") else 0]
    first_kill = ctx["first_kill"].get(exp["killed"])
    out = {}
    for mode in case["drive"]["modes"]:
        load_map(ctx["iso_map"])
        play()
        _stand_by(killed_at, 600)
        arm(ctx["entitydefs"][exp["killed"]], ["identity", "sync", "anim", "damage", "hold"], hold="place")
        since = mark(f"{case['id']} {mode}")
        if mode == "kill" and first_kill:
            from daemon.inspector import syncdrive as SD
            SD.arm_kill(first_kill["drive"]["approach"])
        damage_stagger(since)
        time.sleep(case["drive"].get("wait_after_s", 12))
        post("inspect_disarm")
        _stand_by(other_at, case["drive"]["dist"])
        fake = {"expect": ctx["fight"][exp["keeps_fighting"]]["expect"], "drive": case["drive"], "id": case["id"]}
        arm(ctx["entitydefs"][exp["keeps_fighting"]], ["identity", "anim", "brain"], scope="target")
        since = mark(f"{case['id']} {mode} other")
        time.sleep(case["drive"]["seconds"])
        out[mode] = fight_verdict(events(since), fake["expect"])
        post("inspect_disarm")
        if stage() == "PLAYING":
            post("exit_play", timeout=180)
    ok = all(r["verdict"] == "pass" for r in out.values())
    return {"verdict": "pass" if ok else "fail", "seen": {m: r["seen"] for m, r in out.items()}}


DRIVERS = {"kills": _kill, "wounds": _wound, "fight": _fight, "deaths": _death, "snapmap": _snapmap,
           "console": _console, "isolation": _isolation, "weapon_loss": _weapon_loss}


def run_case(case: dict, ctx: dict) -> dict:
    from daemon.console_verdict import parse

    global _START
    _START = ctx.get("start_at")
    rd = Console(int(time.time() * 1000))
    ctx = dict(ctx, console=rd)
    rd.start()
    try:
        if case["kind"] not in ("snapmap", "isolation"):
            load_map(ctx["map"])
            play()
        elif case["kind"] == "snapmap":
            load_map(ctx["map"])
            play()
            time.sleep(case["drive"].get("spawn_wait_s", 8))
        r = DRIVERS[case["kind"]](case, ctx)
        rd.finish()
        faults = [v for v in parse(rd.lines) if v["category"] in
                  ("md6_parse", "empty_mesh_kit", "static_resource_deleted", "missing_twitch_joint",
                   "missing_fk_joint", "invalid_focus", "missing_move_graph", "mod_sound_start")]
        if faults:
            r.setdefault("seen", {})["asset_faults"] = faults
            if r["verdict"] == "pass":
                r["verdict"] = "fail"
    except Stop:
        raise
    except Exception as exc:               # noqa: BLE001 - one case's failure is its row, the run goes on
        r = {"verdict": "error", "seen": {"error": repr(exc), "trace": traceback.format_exc()[-2000:]}}
    finally:
        rd.finished.set()
        rd.join()
        try:
            post("inspect_disarm")
            if stage() == "PLAYING":
                post("exit_play", timeout=180)
        except Stop:
            raise
        except Exception:                  # noqa: BLE001
            pass
    return r


__all__ = ["Stop", "DRIVERS", "fight_verdict", "run_case", "renderer", "install", "load_map", "play", "summary_text", "klass", "PHASES"]
