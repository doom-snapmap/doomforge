"""The brain checker: a demon's emitted brain against DOOM Eternal's own evaluator and classes, offline.

``run`` does, for one demon and the brain its mod carries (``scripts/lib``):

1. **The graph as Eternal writes it.** The demon's aifsmmanager decl from its closure, converted with no unit rule
   (``fsm_lua.convert(..., rules=())``: metres and seconds as Eternal stores them) and dumped (``graph_dump.lua``).
2. **Eternal's answers** (``oracle``): per link and condition object a grid of situations with Eternal's answer
   (``class_cases``); per timer, gate and passthrough of the graph a small machine with Eternal's result
   (``evaluator_cases``).
3. **The port's answers** (``probe.lua``): the same questions to the shipped brain's classes and evaluator, built as
   the game builds them (``enemy_brain.class_config``) on the mod's converted modules, with the real attack graph,
   positioning parms and web flags.
4. **The demon's acceptance facts**: ``doomforge/demons/<demon>/brain_facts.lua`` when the demon has one (the first
   is R-AR5's ``test_eternal_facts.lua``), each line ``AGREE`` or ``DIVERGE``.
5. **The whole machine** (``replay.lua``): the shipped brain run for a minute in each fixed situation, its trace checked
   by ``trace.check`` (stays, gates, timers, re-entry, absent links).
6. **Recordings**: each live inspector recording given, checked by ``trace.check``.

The result is a report: one row per finding with Eternal's answer beside the port's, and a verdict.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from mounts.sdk.core import paths as P
from mounts.doom_eternal.eternal.brain_check import oracle as O
from mounts.doom_eternal.eternal.brain_check import trace as T

HERE = Path(__file__).resolve().parent
LUA = HERE.parent / "lua"
REPO = Path(__file__).resolve().parents[4]
DEMONS = REPO / "doomforge" / "demons"
SCENARIOS = ((3.0, 0.0), (8.0, 0.0), (15.0, 0.0), (20.0, 0.0), (20.0, 150.0), (35.0, 0.0))
REPLAY_SECONDS = 60


class BrainCheckError(RuntimeError):
    pass


def lua_literal(v) -> str:
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) else str(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(v, (list, tuple)):
        return "{" + ", ".join(lua_literal(x) for x in v) + "}"
    if isinstance(v, dict):
        return "{" + ", ".join(f"[{lua_literal(k)}] = {lua_literal(x)}" for k, x in v.items()) + "}"
    raise TypeError(type(v))


def _lua(args: list[str], timeout: int = 900) -> str:
    from mounts.doom_eternal.eternal.audit.brain import lua_exe

    exe = lua_exe()
    if not exe:
        raise BrainCheckError("no Lua 5.4 interpreter (DOOMFORGE_LUA, or .local/doomforge/tools/lua/lua54.exe)")
    from mounts.sdk.local_paths import lua_env

    r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, env=lua_env())
    if r.returncode:
        raise BrainCheckError(f"{Path(args[0]).name} failed: {(r.stderr or r.stdout)[-800:]}")
    return r.stdout


def holds(answer) -> bool | None:
    """The port's answer as Eternal's yes or no (a class returns a code, true or false)."""
    if answer is None:
        return None
    return answer not in ("false", "nil", "TRANSCODE_NO", "TRANSCODE_NO_ENEMIES", "TRANSCODE_FAILED")


class Demon:
    """One demon's brain inputs: its closure, its brain description, its spec module."""

    def __init__(self, demon: str, inventory: Path | None = None):
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        self.demon = demon
        self.brain = json.loads((DEMONS / demon / "brain.json").read_text(encoding="utf-8"))
        self.decls = EternalDecls(Path(inventory) if inventory else P.inventory(demon))
        self.spec_module = Path(self.brain["library"][0]).stem
        self.graph_module = next(s["output"][:-4] for s in self.brain["sources"] if s.get("mode") == "fsm")
        fsm_src = next(s for s in self.brain["sources"] if s.get("mode") == "fsm")
        self.fsm_decl = None
        for c in fsm_src["candidates"]:
            t, _, name = c[:-5].partition("/") if c.endswith(".decl") else c.partition("/")
            if self.decls.has(t, name):
                self.fsm_decl = (t, name)
                break
        if self.fsm_decl is None:
            raise BrainCheckError(f"{demon}: the closure holds none of {fsm_src['candidates']}")

    def raw_graph(self, work: Path) -> dict:
        from mounts.doom_eternal.eternal.rules.brain import fsm_lua
        from mounts.doom_eternal.eternal.source import actor_preset

        text = self.decls._read(*self.fsm_decl)
        graph = next(s for s in self.brain["sources"] if s.get("mode") == "fsm")
        preset = actor_preset(self.brain, graph, lambda t, n: self.decls._read(t, n) if self.decls.has(t, n) else None)
        lua, _rep = fsm_lua.convert(text, decl_name=self.fsm_decl[1], rules=(), layer_config=preset)
        (work / f"{self.graph_module}.lua").write_text(lua, encoding="utf-8")
        return json.loads(_lua([str(HERE / "graph_dump.lua"), str(work), self.graph_module]))

    def longest_clip(self) -> float | None:
        best = None
        for a in self.decls.assets:
            v = a.get("verify") or {}
            if a.get("family") == "anim" and a.get("scope") == "owner" and v.get("frames") and v.get("frame_rate"):
                s = v["frames"] / v["frame_rate"]
                best = s if best is None or s > best else best
        return best


def run(demon: str, lib: Path, *, recordings: list[Path] = (), inventory: Path | None = None,
        replay: bool = True, eternal_lua: Path = LUA) -> dict:
    d = Demon(demon, inventory)
    lib = Path(lib)
    if not (lib / f"{d.graph_module}.lua").is_file():
        raise BrainCheckError(f"{lib} carries no {d.graph_module}.lua (give the mod's scripts/lib)")
    data = O.EternalData.read(d.decls)
    report: dict = {"demon": demon, "lib": str(lib), "graph": "/".join(d.fsm_decl), "readings": O.READINGS}
    with tempfile.TemporaryDirectory(prefix="gt1-brain-", dir=P.scratch()) as tmp:
        work = Path(tmp)
        raw = d.raw_graph(work)
        report["graph_counts"] = {"fsms": len(raw["fsms"]), "states": len(raw["states"]), "links": len(raw["links"])}
        ccases, ecases = O.class_cases(raw, data), O.evaluator_cases(raw)
        cases_file = work / "cases.lua"
        cases_file.write_text("return " + lua_literal({
            "classes": [{k: c[k] for k in ("id", "class", "where", "situation")} for c in ccases],
            "evaluator": [{k: c[k] for k in ("id", "graph", "measure", "state", "next", "seconds") if k in c}
                          for c in ecases]}), encoding="utf-8")
        port = json.loads(_lua([str(HERE / "probe.lua"), str(eternal_lua), str(lib), d.spec_module, str(cases_file)]))
        report["classes"] = compare_classes(ccases, port["classes"])
        report["evaluator"] = compare_evaluator(ecases, port["evaluator"])
        report["acceptance"] = acceptance(demon, lib, eternal_lua)
        if replay:
            report["replay"] = replay_check(d, raw, data, lib, eternal_lua, work)
        report["recordings"] = [recording_check(Path(r), raw, d.longest_clip()) for r in recordings]
    report["summary"] = summary(report)
    return report


def compare_classes(cases: list[dict], answers: list[dict]) -> list[dict]:
    """One row per graph object: AGREE when every situation agrees, else DIVERGE with the first situations that do
    not (Eternal's answer beside the port's)."""
    by: dict[str, dict] = {}
    for c, a in zip(cases, answers):
        row = by.setdefault(c["id"], {"id": c["id"], "class": c["class"], "reading": O.READINGS[c["reading"]],
                                      "situations": 0, "diverge": [], "errors": []})
        row["situations"] += 1
        if a.get("error"):
            if a["error"] not in row["errors"]:
                row["errors"].append(a["error"])
            continue
        # a code-valued answer (a transition type's TRANSCODE) is compared as the code; a yes or no by its sense
        got = a.get("answer") if isinstance(c["eternal"], str) else holds(a.get("answer"))
        if got != c["eternal"]:
            s = c["situation"]
            row["diverge"].append({"situation": s, "eternal": c["eternal"], "port": a.get("answer")})
    out = []
    for row in by.values():
        row["verdict"] = "ERROR" if row["errors"] and not row["diverge"] else ("DIVERGE" if row["diverge"] else "AGREE")
        row["diverge"] = row["diverge"][:4] + ([{"more": len(row["diverge"]) - 4}] if len(row["diverge"]) > 4 else [])
        out.append(row)
    return sorted(out, key=lambda r: (r["verdict"] != "DIVERGE", r["id"]))


def compare_evaluator(cases: list[dict], answers: list[dict]) -> list[dict]:
    out = []
    think = 2.0 / 60
    for c, a in zip(cases, answers):
        got = a.get("answer")
        lo, hi = c["eternal"]
        if c["measure"] == "dwell":
            ok = got is not None and lo - think <= got <= hi + think
        elif c["measure"] == "count":
            ok = got is not None and lo <= got <= hi
        else:
            ok = got == 0
        out.append({"id": c["id"], "rule": c["rule"], "reading": O.READINGS[c["rule"]], "eternal": [lo, hi],
                    "port": got, "measure": c["measure"], "verdict": "AGREE" if ok else "DIVERGE"})
    return sorted(out, key=lambda r: (r["verdict"] != "DIVERGE", r["id"]))


_FACT = re.compile(r"^(AGREE|DIVERGE)\s+(.*)$")


def acceptance(demon: str, lib: Path, eternal_lua: Path) -> dict:
    facts = DEMONS / demon / "brain_facts.lua"
    if not facts.is_file():
        return {"file": None, "cases": []}
    out = _lua([str(LUA / "tests/sdk_host.lua"), str(facts), str(eternal_lua), str(lib)])
    cases, cur = [], None
    for line in out.splitlines():
        m = _FACT.match(line.strip())
        if m:
            cur = {"verdict": m.group(1), "case": m.group(2).strip(), "detail": []}
            cases.append(cur)
        elif cur is not None and line.startswith("     "):
            cur["detail"].append(line.strip())
    return {"file": str(facts.relative_to(REPO)), "cases": cases}


def replay_check(d: Demon, raw: dict, data: "O.EternalData", lib: Path, eternal_lua: Path, work: Path) -> list[dict]:
    scen = [{"id": f"{m:g} m, {a:g} deg", "metres": m, "angle": a, "seconds": REPLAY_SECONDS} for m, a in SCENARIOS]
    f = work / "scenarios.lua"
    f.write_text("return " + lua_literal(scen), encoding="utf-8")
    runs = json.loads(_lua([str(HERE / "replay.lua"), str(eternal_lua), str(lib), d.spec_module, str(f)]))
    longest = d.longest_clip()
    out = []
    for sc, r in zip(scen, runs):
        rows = T.check(r["events"], raw, longest_clip=longest, situation=O.Situation(sc["metres"], sc["angle"]),
                       data=data, until=float(r["seconds"]))
        entered = sorted({e.get("to") for e in r["events"] if e.get("to")})
        out.append({"id": r["id"], "error": r.get("error"), "transitions": len(r["events"]),
                    "states_entered": len(entered), "findings": rows})
    return out


def recording_check(path: Path, raw: dict, longest: float | None) -> dict:
    events = [e for e in json.loads(path.read_text(encoding="utf-8"))
              if str(e.get("kind", "")).startswith("brain.") and e.get("rel", "self") == "self"]
    rows = T.check(events, raw, longest_clip=longest)
    return {"recording": str(path), "brain_records": len(events), "findings": rows}


def summary(report: dict) -> dict:
    c = defaultdict(int)
    for r in report.get("classes", []):
        c["classes " + r["verdict"].lower()] += 1
    for r in report.get("evaluator", []):
        c["evaluator " + r["verdict"].lower()] += 1
    for r in report.get("acceptance", {}).get("cases", []):
        c["acceptance " + r["verdict"].lower()] += 1
    for r in report.get("replay", []):
        for f in r["findings"]:
            c["replay " + f["check"]] += 1
    for r in report.get("recordings", []):
        for f in r["findings"]:
            c["recording " + f["check"]] += 1
    return dict(sorted(c.items()))


def text(report: dict) -> str:
    out = [f"brain check: {report['demon']} ({report['graph']}: {report['graph_counts']['states']} states, "
           f"{report['graph_counts']['links']} links)"]
    out.append("  " + ", ".join(f"{k} {v}" for k, v in report["summary"].items()))
    for r in report["classes"]:
        if r["verdict"] != "AGREE":
            first = r["diverge"][0] if r["diverge"] else {"situation": {}, "eternal": None, "port": r["errors"][:1]}
            s = first["situation"]
            where = f"{s.get('metres', '')} m {s.get('angle', '')} deg" if "metres" in s else json.dumps(s.get("memory"))
            out.append(f"  {r['verdict']} class {r['id']} [{r['class']}] at {where}: Eternal {first['eternal']}, "
                       f"port {first['port']} ({r['reading']})")
    for r in report["evaluator"]:
        if r["verdict"] != "AGREE":
            out.append(f"  DIVERGE evaluator {r['id']}: Eternal {r['eternal']}, port {r['port']} ({r['reading']})")
    for r in report["acceptance"]["cases"]:
        if r["verdict"] != "AGREE":
            out.append(f"  DIVERGE fact {r['case']}: {' | '.join(r['detail'][:1])}")
    for sc in report.get("replay", []):
        for f in sc["findings"]:
            out.append(f"  {f['check'].upper()} replay {sc['id']}: {f['fsm']}/{f['state']} {f.get('link', '')} {f['why']}")
        if sc.get("error"):
            out.append(f"  ERROR replay {sc['id']}: {sc['error']}")
    for rec in report.get("recordings", []):
        for f in rec["findings"]:
            out.append(f"  {f['check'].upper()} {Path(rec['recording']).name}: {f['fsm']}/{f['state']} "
                       f"{f.get('link', '')} {f['why']}")
    return "\n".join(out)


__all__ = ["run", "text", "holds", "Demon", "BrainCheckError", "lua_literal"]
