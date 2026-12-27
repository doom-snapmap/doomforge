"""The live path loads no module of the retired owner-pack pipeline (DFA step 3; ARCHITECTURE.md).

Imports every module of the emit's packages in a fresh interpreter and lists what of the old SourceBundle /
ImportPlan / AuthoringState / OwnerPack / synthesis pipeline ended up loaded."""

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]

LIVE = ["doomforge"]          # every module of the toolchain
LEGACY = ("doomforge.synthesis", "doomforge.scaffold", "doomforge.source", "doomforge.contracts", "doomforge.owner",
          "doomforge.workspace", "doomforge.authoring", "doomforge.demonspec", "doomforge.import_plan",
          "doomforge.synthesize", "doomforge.extraction", "doomforge.inspector", "doomforge.events",
          "doomforge.fsmport")
EXCLUDE: list = []

PROBE = r"""
import importlib, json, sys
from pathlib import Path
repo = Path(sys.argv[1]); live = json.loads(sys.argv[2]); legacy = tuple(json.loads(sys.argv[3]))
EXCLUDE = set(json.loads(sys.argv[4]))
mods = []
for entry in live:
    p = repo / entry
    files = [p] if p.is_file() else sorted(p.rglob("*.py")) if p.is_dir() else []
    for f in files:
        if "tests" in f.parts or f.name == "__main__.py" or f.relative_to(repo).as_posix() in EXCLUDE:
            continue
        rel = f.relative_to(repo).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        mods.append(".".join(parts))
failed = {}
for m in mods:
    try:
        importlib.import_module(m)
    except Exception as e:
        failed[m] = repr(e)[:200]
loaded = sorted(m for m in sys.modules if any(m == l or m.startswith(l + ".") for l in legacy))
print(json.dumps({"modules": len(mods), "failed": failed, "legacy_loaded": loaded}))
"""


def test_the_live_path_loads_nothing_of_the_old_pipeline():
    out = subprocess.run([sys.executable, "-c", PROBE, str(REPO), json.dumps(LIVE), json.dumps(LEGACY), json.dumps(EXCLUDE)],
                         cwd=REPO, capture_output=True, text=True, env={**__import__("os").environ,
                                                                       "PYTHONPATH": str(REPO)})
    assert out.returncode == 0, out.stderr[-2000:]
    res = json.loads(out.stdout.strip().splitlines()[-1])
    assert res["modules"] > 100
    assert res["failed"] == {}
    assert res["legacy_loaded"] == []
