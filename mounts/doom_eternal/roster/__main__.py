"""``python -m tools.roster``: the roster-driven test harness (see tools/roster/__init__.py)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mounts.doom_eternal.roster import cases as C

LIVE_KINDS = C.KINDS + C.PACK_KINDS + C.SOME_KINDS


def _targets(target: str) -> list[str]:
    return C.roster() + C.packs() if target == "all" else [target]


def _members(target: str) -> list[C.Member]:
    if target in C.packs():
        return [C.member(d, target) for d in C.pack_members(target)]
    return [C.member(target)]


def cmd_list(_a) -> int:
    for d in C.roster():
        m = C.member(d)
        cs = C.member_cases(m)
        print(f"{d:16s} {'emitted' if m.emitted else 'not emitted':12s} {len(cs)} cases  {m.folder}")
    for p in C.packs():
        print(f"{p:16s} pack of {', '.join(C.pack_members(p))}: {len(C.pack_cases(p))} cases")
    return 0


def cmd_plan(a) -> int:
    cases = C.plan(a.target)
    if a.json:
        print(json.dumps(cases, indent=1))
        return 0
    for (who, kind), n in sorted(C.counts(cases).items()):
        print(f"{who:16s} {kind:10s} {n}")
    return 0


def _offline(case: dict) -> dict:
    t0 = time.time()
    r = subprocess.run([sys.executable, *case["drive"]["command"]], cwd=str(C.REPO), capture_output=True, text=True)
    ok = r.returncode == 0
    return {"verdict": "pass" if ok else "fail", "seen": {"exit": r.returncode, "seconds": round(time.time() - t0, 1),
                                                          "tail": (r.stdout + r.stderr)[-1500:]}}


def cmd_offline(a) -> int:
    bad = 0
    for t in _targets(a.target):
        for case in C.plan(t):
            if case["kind"] in ("emit", "gate"):
                r = _offline(case)
                bad += r["verdict"] != "pass"
                print(f"{case['id']:50s} {r['verdict']} ({r['seen']['seconds']} s)")
    return 1 if bad else 0


def _context(target: str, members: list[C.Member], out: Path) -> dict:
    from mounts.doom_eternal.roster import maps

    names = {m.demon: (C._report(m).get("names") or {}) for m in members}
    salt = next(iter(names.values())).get("entitydef", "mods/x/").split("/")[1]
    plan = C.plan(target)
    berserk = any(c["kind"] == "kills" and c["drive"]["how"] == "berserk" for c in plan)
    places = [C.placeable(m) for m in members]
    mp = out / "maps" / f"{target}.rawmap.json"
    built = maps.build(places, salt, target, mp, berserk=berserk)
    # the isolation map: a pack's members as they are, or the demon twice (two of one demon in one mod)
    iso, iso_plan = mp, built
    if len(members) == 1:
        iso = out / "maps" / f"{target}-twin.rawmap.json"
        iso_plan = maps.build(places * 2, salt, f"{target}-twin", iso)
    spots: dict = {m.demon: [] for m in members}           # each demon's placed spots on the isolation map, in order
    for label, row in iso_plan["entities"].items():
        base = label.split("#")[0]
        for m, p in zip(members, places):
            if p.rsplit("/", 1)[-1] == base:
                spots[m.demon].append(row["at"])
    fights = {c["demon"]: c for c in plan if c["kind"] == "fight"}
    first = {}
    for c in plan:
        if c["kind"] == "kills" and c["drive"]["how"] == "glory" and c["demon"] not in first:
            first[c["demon"]] = c
    return {"map": mp, "map_plan": built, "iso_map": iso, "iso_spots": spots, "salt": salt, "entitydefs": {d: n.get("entitydef") for d, n in names.items()},
            "sync_expected": {m.demon: str(m.side("sync-expected")) for m in members},
            "berserk_at": (built["entities"].get("berserk") or {}).get("at"), "start_at": built.get("start"),
            "fight": fights, "first_kill": first}


def cmd_run(a) -> int:
    from mounts.sdk.core import cachefs, paths

    bench = paths.output_path(paths.home() / "bench")
    try:
        tag = a.tag or "current"
        if Path(tag).name != tag or tag in (".", ".."):
            raise ValueError("use a folder name for --tag")
        dest = paths.output_path(a.out) if a.out else paths.output_path(bench / tag)
        if not dest.is_relative_to(bench) or dest == bench:
            raise ValueError(f"choose a run folder inside {bench}")
        if a.target not in [*C.roster(), *C.packs(), "all"]:
            raise ValueError(f"unknown roster target {a.target!r}")
    except ValueError as exc:
        print(f"roster: {exc}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(dir=paths.scratch(), prefix="roster-") as staging:
        with cachefs.entry_lock(dest):
            entries = {p.name for p in dest.iterdir()} if dest.is_dir() else set()
            if ((dest.exists() and not dest.is_dir()) or
                    (entries and not (dest / "summary.json").is_file()) or
                    entries - {"summary.json", "summary.txt", "maps", "vulkan", "opengl"}):
                print(f"roster: {dest} already contains other work", file=sys.stderr)
                return 2
            work = Path(staging) / "run"
            work.mkdir()
            result = _run(a, work, dest)
            cachefs.replace_dir(work, dest, rollback_parent=Path(staging))
    print(f"summary: {dest / 'summary.txt'}")
    return result


def _run(a, out: Path, dest: Path) -> int:
    from mounts.doom_eternal.roster import live

    renderers = ["vulkan", "opengl"] if a.renderer == "both" else [a.renderer]
    parts = set(a.parts.split(",")) if a.parts else set(LIVE_KINDS)
    rows = []
    try:
        for target in _targets(a.target):
            cases = C.plan(target)
            if not a.no_emit:
                for case in cases:
                    if case["kind"] in ("emit", "gate"):
                        r = _offline(case)
                        rows.append({"case": case["id"], "renderer": "-", **r})
                        print(f"{case['id']:50s} {r['verdict']}")
                if any(r["verdict"] != "pass" for r in rows if r["renderer"] == "-" and r["case"].startswith(target)):
                    print(f"{target}: its emit or gate fails; its live cases are not run")
                    continue
            members = _members(target)
            if not all(m.emitted for m in members):
                print(f"{target}: not emitted (python -m doomforge emit {target}); no live case")
                continue
            ctx0 = _context(target, members, out)
            if a.plan_only:
                print(json.dumps({k: str(dest / v.relative_to(out)) if isinstance(v, Path) else v for k, v in ctx0.items()
                                  if k not in ("fight", "first_kill", "map_plan")}, indent=1, default=str))
                continue
            if not a.no_install:
                print(live.install(members[0].folder, a.lane, target))
            live_cases = [c for c in cases if c["kind"] in parts and c["kind"] in LIVE_KINDS
                          and (not a.cases or any(s in c["id"] for s in a.cases.split(",")))]
            for rend in renderers:
                live.renderer(rend)
                rdir = out / rend
                rdir.mkdir(parents=True, exist_ok=True)
                for case in live_cases:
                    ctx = dict(ctx0, dir=str(rdir), result_dir=str(dest / rend), entitydef=ctx0["entitydefs"].get(case["demon"]),
                               sync_expected=ctx0["sync_expected"].get(case["demon"]))
                    r = live.run_case(case, ctx)
                    (rdir / (case["id"].replace(":", "_").replace("/", "_").replace(">", "") + ".json")).write_text(
                        json.dumps({"case": case, **r}, indent=1, default=str), encoding="utf-8")
                    rows.append({"case": case["id"], "renderer": rend, "verdict": r["verdict"],
                                 "seen": {k: v for k, v in (r.get("seen") or {}).items() if k != "trace"}})
                    print(f"{rend:7s} {case['id']:50s} {r['verdict']}")
    except live.Stop as exc:
        print(f"stopped: {exc}")
        rows.append({"case": "-", "renderer": "-", "verdict": "stopped", "seen": {"why": str(exc)}})
    (out / "summary.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")
    lines = [f"{r['renderer']:7s} {r['case']:55s} {r['verdict']}" for r in rows]
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if all(r["verdict"] == "pass" for r in rows) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.roster", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("natural", help="test each installed pack encounter against an idle host")
    p.add_argument("pack", choices=C.packs())
    p.add_argument("--layout", choices=("front", "rear", "both"), default="front",
                   help="where the idle host spawns in the open arena (default: front)")
    p.add_argument("--placement", choices=("toybox", "actor", "both"), default="toybox",
                   help="test the Toybox encounter, its named idAI2, or both (default: toybox)")
    p = sub.add_parser("plan")
    p.add_argument("target")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("offline")
    p.add_argument("target")
    p = sub.add_parser("run")
    p.add_argument("target")
    p.add_argument("--renderer", choices=("vulkan", "opengl", "both"), default="both")
    p.add_argument("--parts", help="a comma list of " + ", ".join(LIVE_KINDS) + " (default: all)")
    p.add_argument("--cases", help="a comma list of case-id parts: run only the cases whose id holds one (a rerun)")
    p.add_argument("--lane", default="roster", help="the product lane the mod is installed on (default roster)")
    output = p.add_mutually_exclusive_group()
    output.add_argument("--tag", help="bench folder to replace (default: current)")
    output.add_argument("--out", help="run folder under Doomforge's bench directory")
    p.add_argument("--no-install", action="store_true")
    p.add_argument("--no-emit", action="store_true", help="skip the emit and gate (use the folders as they are)")
    p.add_argument("--plan-only", action="store_true", help="build the maps and print the context; drive nothing")
    a = ap.parse_args(argv)
    if a.cmd == "natural":
        from mounts.doom_eternal.roster import natural
        return natural.run(a.pack, a.layout, a.placement)
    return {"list": cmd_list, "plan": cmd_plan, "offline": cmd_offline, "run": cmd_run}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
