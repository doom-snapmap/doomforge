"""python -m doomforge check <package> [--offline]   |   python -m doomforge surfaces <kind>   |   python -m doomforge mod <mod>"""

from __future__ import annotations

import argparse
import sys

from mounts.sdk.core import kinds, package

KINDS = kinds.KINDS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m doomforge")
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="validate a package and print what is covered and what is open")
    c.add_argument("package")
    c.add_argument("--offline", action="store_true", help="do not read the source game (skips the brain's class check)")
    s = sub.add_parser("surfaces", help="every surface of the target game a kind has to meet")
    s.add_argument("kind", choices=sorted(KINDS))
    m = sub.add_parser("mod", help="a mod made of several packages: each package's state and its boards")
    m.add_argument("mod")
    a = ap.parse_args(argv)

    if a.command == "mod":
        try:
            spec = package.load_mod(a.mod)
        except package.PackageError as e:
            print(e)
            return 2
        print(f"{spec.name}: {len(spec.packages)} package(s), one script library, one virtual-texture board each")
        worst = 0
        for pkg in spec.packages:
            report = KINDS[pkg.kind].check(pkg, read_source=False)
            states = sorted(set(report["facets"].values()))
            print(f"  {pkg.name:14s} facets: {', '.join(f'{n} {s}' for n, s in report['facets'].items())}")
            for prob in report["problems"]:
                print("  PROBLEM: " + prob)
                worst = 1
            if states != ["ported"]:
                worst = max(worst, 1 if "open" in states else 0)
        return worst

    if a.command == "surfaces":
        kind = KINDS[a.kind]
        for area in dict.fromkeys(x.area for x in kind.SURFACES):
            print(area)
            for x in kind.surfaces(area):
                print(f"  {x.name:58s} {x.who:7s} {x.proof:8s} {x.note}")
        counts: dict[str, int] = {}
        for x in kind.SURFACES:
            counts[x.proof] = counts.get(x.proof, 0) + 1
        print(", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
        return 0

    try:
        pkg = package.load(a.package)
    except package.PackageError as e:
        print(e)
        return 2
    if pkg.kind not in KINDS:
        print(f"{pkg.path}: kind {pkg.kind} has no SDK yet; the kinds are {', '.join(sorted(KINDS))}.")
        return 2
    report = KINDS[pkg.kind].check(pkg, read_source=not a.offline)
    print(f"{pkg.name} ({pkg.kind}) from {pkg.source['game']} to {pkg.target['game']}")
    for name, status in report["facets"].items():
        print(f"  {name:10s} {status}")
    for mode, who, proof in report["locomotion"]:
        print(f"  locomotion {mode}: {who}, {proof}")
    if report["brain_gap"]:
        for role, names in report["brain_gap"].items():
            print(f"  brain classes to write, {role} ({len(names)}): {', '.join(names)}")
    elif report["brain_gap"] is not None:
        print("  brain: every class its graph names is implemented")
    for p in report["problems"]:
        print("PROBLEM: " + p)
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
