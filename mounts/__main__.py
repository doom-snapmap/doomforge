"""python -m mounts <command>: unified CLI over Doomforge's s&box-style Game Mounts.

    list                         list all packages across mounts/*/packages/
    check <package> [--offline]  validate a package and print what is covered and what is open
    surfaces <enemy|weapon>      every surface of DOOM 2016 a kind has to meet
    mod <mod>                    a mod pack made of several packages
    extract <target>             read source assets into .local/sources/<target>/
    emit <target> [--out DIR]    emit a mod folder into .local/mods/<target>/
    audit <target> ...           compare an emitted mod against source-game expectations
    gate <target> [--mod DIR]    verify an emitted mod against its source adapter and DOOM 2016
"""

from __future__ import annotations

import sys


def _list() -> int:
    from mounts.sdk.core import package

    for pkg_file in package.iter_packages():
        try:
            pkg = package.load(pkg_file)
        except package.PackageError as e:
            print(f"{pkg_file.parent.name}: {e}")
            continue
        states = ", ".join(f"{n} {f.status}" for n, f in pkg.facets.items())
        print(f"{pkg.id:28s} {pkg.name} ({pkg.kind}, from {pkg.source['game']}): {states}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    if command == "list":
        return _list()
    if command in ("check", "surfaces", "mod"):
        from mounts.sdk.core.check import main as check_main
        return check_main([command, *rest])
    if command == "extract":
        from mounts.sdk.core.extract import main as extract_main
        return extract_main(rest) or 0
    if command in ("emit", "build"):
        from mounts.sdk.emit.__main__ import main as emit_main
        return emit_main(rest)
    if command == "gate":
        from mounts.doom_eternal.eternal.gate import main as gate_main
        return gate_main(rest)
    if command == "audit":
        from mounts.doom_eternal.eternal.audit.__main__ import main as audit_main
        return audit_main(rest)
    print(f"python -m mounts: no command {command!r}; expected list, check, surfaces, mod, extract, emit, audit, gate",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
