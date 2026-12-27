"""Every module a demon's scripts load is served, under the product's own ``require`` (R-UC1).

The product's runtime loads a module only from the mod's ``scripts/lib/<name>.lua`` or the SDK's libraries
(snapmap-plus ``script_lib_base.c`` ``sb_require``). A brain asks for most of its modules by a name its spec passes on
(``require(spec.graph)``), and for its generated tables through ``pcall(require, ...)``, so a name that finds no file
is silent in the game: a demon whose package id differs from its brain's name had its gore, sync and breakables tables
emitted under the package id while its scripts asked for them under the brain's, and its wounds, glory-kill bodies
and breakables went without them in every mode (R-UC1).

``requires.lua`` runs each of the demon's entry scripts on the emitted folder with that ``require`` and stub product
calls, and lists every module asked for. A finding is

- a module required directly that the folder and the SDK do not hold (the product stops the script there);
- a module the converter generated for the demon (``generated``: kind -> module) that no entry of the demon loads: a
  ``pcall``'d require asked for it under another name, or nothing asked. A ``pcall``'d require that finds nothing is
  silent only when nothing was generated for it (a demon with no sync bodies has no sync table);
- a module the demon carries in ``scripts/lib/`` (``carried``: its emit's own files; the whole folder when unknown) that
  no entry script of the folder loads (every member's entry, so a library a pack shares is live when any member loads
  it): dead data that would come back unnoticed (R-UC1: two positioning modules whose data the demon's positionings
  module already carried).

What it cannot see: a module asked for only while the demon runs (inside an event handler), which no entry's
construction reaches; the brain's own construction asks for every module of the Eternal brains today. Source-neutral:
it knows the product's rule, never a source game's.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def trace(lua: str, scripts: Path, sdk: Path, entry: str, *, env=None, timeout: int = 300) -> dict:
    """What one entry script (``scripts/<entry>.lua``) asks for: ``loaded`` {name: "mod"|"sdk"}, ``missing``
    {name: "pcall"|"direct"}, ``entry`` "ok" or the error it stopped on."""
    r = subprocess.run([lua, str(HERE / "requires.lua"), str(scripts), str(sdk), entry], capture_output=True,
                       text=True, errors="replace", timeout=timeout, env=env)
    out = {"entry_script": entry, "loaded": {}, "missing": {}, "entry": None}
    for line in r.stdout.splitlines():
        word, _, rest = line.partition(" ")
        if word == "LOADED":
            where, _, name = rest.partition(" ")
            out["loaded"][name] = where
        elif word == "MISSING":
            name, _, how = rest.partition(" ")
            out["missing"][name] = how
        elif word == "ENTRY":
            out["entry"] = rest
    if out["entry"] is None:
        out["entry"] = f"error the harness did not finish (exit {r.returncode}): {(r.stderr or r.stdout)[-300:]}"
    return out


def check(lua: str, scripts: Path, sdk: Path, entries: list[str], generated: dict[str, str], *, env=None,
          carried: list[str] | None = None) -> dict:
    """The row for one demon: its ``entries`` (entry script names, no extension) traced on the folder's ``scripts``,
    against the modules ``generated`` for it (kind -> module name) and the library modules it ``carried``."""
    traces = [trace(lua, scripts, sdk, e, env=env) for e in entries]
    loaded = {n for t in traces for n in t["loaded"]}
    # the folder's other entries (a pack's other members) are traced for what they load, never judged here
    others = sorted(p.stem for p in Path(scripts).glob("*.lua") if p.stem not in entries)
    by_folder = loaded | {n for e in others for n in trace(lua, scripts, sdk, e, env=env)["loaded"]}
    if carried is None:
        carried = [p.stem for p in (Path(scripts) / "lib").glob("*.lua")]
    carried = sorted(set(carried))
    findings = []
    for t in traces:
        for name, how in sorted(t["missing"].items()):
            if how == "direct":
                findings.append(f"{t['entry_script']}.lua requires {name}, which is not in scripts/lib/ or the SDK")
        if t["entry"] != "ok" and not any(h == "direct" for h in t["missing"].values()):
            findings.append(f"{t['entry_script']}.lua stops: {t['entry']}")
    asked = sorted({n for t in traces for n, how in t["missing"].items() if how == "pcall"})
    unloaded = [(kind, module) for kind, module in sorted(generated.items()) if module not in loaded]
    for kind, module in unloaded:
        findings.append(f"the {kind} table {module} is generated for the demon and no entry loads it"
                        + (f" (pcall'd and not found: {', '.join(asked)})" if asked else ""))
    silent = [] if unloaded else asked   # a pcall'd miss is optional only when nothing generated goes unloaded
    generated_names = set(generated.values())
    dead = [m for m in carried if m not in by_folder and m not in generated_names]
    for m in dead:
        findings.append(f"scripts/lib/{m}.lua is carried and no entry script of the folder loads it")
    return {"entries": entries, "others": others, "generated": generated, "traces": traces, "loaded": len(loaded),
            "carried": len(carried), "dead": dead, "optional_absent": silent, "findings": findings}


def text(row: dict) -> str:
    if "error" in row:
        return f"requires: could not run ({row['error']})\n"
    head = (f"requires: {len(row['findings'])} finding(s); {row['loaded']} module(s) loaded by "
            f"{', '.join(e + '.lua' for e in row['entries']) or 'no entry'}, generated "
            f"{', '.join(f'{k} {m}' for k, m in sorted(row['generated'].items())) or 'none'}; "
            f"{row['carried'] - len(row['dead'])} of its {row['carried']} library module(s) loaded by the folder's entries")
    lines = [head] + [f"   FINDING: {f}" for f in row["findings"]]
    if row["optional_absent"]:
        lines.append(f"   optional, absent and generated by nothing: {', '.join(row['optional_absent'])}")
    return "\n".join(lines) + "\n"
