"""``python -m doomforge.eternal.audit <demon> --mod <emitted mod folder> --out <dir>``"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mounts.doom_eternal.eternal.audit.core import REPO
from mounts.doom_eternal.eternal.audit.run import build


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "brain":
        from mounts.doom_eternal.eternal.audit.brain import main as brain_main
        return brain_main(argv[1:])
    if argv and argv[0] == "census-mod":
        from mounts.doom_eternal.eternal.audit.census import main as census_main
        return census_main(argv[1:])
    if argv and argv[0] == "shade":
        from mounts.doom_eternal.eternal.audit.shade import main as shade_main
        return shade_main(argv[1:])
    if argv and argv[0] == "picture":
        from mounts.doom_eternal.eternal.audit.picture import main as picture_main
        return picture_main(argv[1:])
    if argv and argv[0] == "census-measure":
        from mounts.doom_eternal.eternal.audit.census import measure_main
        return measure_main(argv[1:])
    if argv and argv[0] == "particles":
        from mounts.doom_eternal.eternal.audit.particles import main as particles_main
        return particles_main(argv[1:])
    if argv and argv[0] == "loops":
        from mounts.doom_eternal.eternal.audit.loops import main as loops_main
        return loops_main(argv[1:])
    if argv and argv[0] == "timeline":
        from mounts.doom_eternal.eternal.audit.timeline import main as timeline_main
        return timeline_main(argv[1:])
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit",
                                 description="Item-by-item ledger of what the Eternal demon does against what the emitted mod holds.")
    ap.add_argument("demon")
    ap.add_argument("--mod", required=True, help="the emitted mod folder (mod.json and its folders; an old engine-layout folder with assets/ is read too)")
    ap.add_argument("--out", type=output_arg, default=None, help="output folder (default .local/doomforge/cache/<demon>/audit)")
    ap.add_argument("--doom", default=None, help="DOOM 2016 install (stock vocabulary and names)")
    ap.add_argument("--trace-tag", default="fx_blade", help="the tag to trace end to end")
    a = ap.parse_args(argv)
    from mounts.sdk.core import paths as P
    from mounts.sdk.core.package import PackageError
    from mounts.doom_eternal.eternal.source import require_supported_package

    try:
        require_supported_package(a.demon, "audit")
    except (ValueError, PackageError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    out = Path(a.out) if a.out else P.cache(a.demon) / "audit"
    L = build(a.demon, Path(a.mod), out, a.doom, trace_tag=a.trace_tag)
    print(f"wrote {out / 'ledger.json'} and {out / 'ledger.md'}")
    for s, c in L["counts"].items():
        print(f"  {s}: {c}")
    for k, v in L["errors"].items():
        print(f"  ERROR in {k}: {v.strip().splitlines()[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
