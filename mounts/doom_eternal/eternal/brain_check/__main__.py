"""``python -m doomforge.eternal.brain_check <demon> [--lib DIR] [--recording FILE ...] [--no-replay] [--out FILE]``:
the brain checker alone (the gate runs it too: ``python -m doomforge gate``)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mounts.sdk.core import paths as P
from mounts.doom_eternal.eternal.brain_check import check as C


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.brain_check")
    ap.add_argument("demon")
    ap.add_argument("--lib", type=Path, help="the emitted brain's scripts/lib (default the demon's emitted mod's)")
    ap.add_argument("--recording", type=Path, action="append", default=[])
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--out", type=output_arg, help="write the report as JSON")
    a = ap.parse_args(argv)
    lib = a.lib or (P.mods(a.demon) / "scripts" / "lib")
    try:
        r = C.run(a.demon, lib, recordings=a.recording, replay=not a.no_replay)
    except C.BrainCheckError as exc:
        print(f"brain check: {exc}", file=sys.stderr)
        return 2
    print(C.text(r))
    if a.out:
        a.out.write_text(json.dumps(r, indent=1), encoding="utf-8")
    bad = sum(v for k, v in r["summary"].items() if "diverge" in k or k.startswith(("replay", "recording")))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
