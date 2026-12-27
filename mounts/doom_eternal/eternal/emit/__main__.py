"""Create a SnapMap+ mod folder from a converted Eternal demon, weapon or pack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mounts.sdk.emit import install
from mounts.doom_eternal.eternal.emit.emitter import EmitError, emit, emit_pack
from mounts.doom_eternal.eternal.emit.publication import refusals


def parse_args(argv=None):
    from mounts.sdk.core.paths import output_arg

    parser = argparse.ArgumentParser(prog="python -m doomforge emit", description=__doc__,
                                     epilog="Use --editor-preview for a static source-model preview where supported.")
    parser.add_argument("demon", metavar="PACKAGE", help="a package or pack from mounts.sdk/demons or doomforge/weapons")
    parser.add_argument("--out", type=output_arg, help="the mod folder to create or update (default .local/doomforge/mods/<package>)")
    parser.add_argument("--install", metavar="LANE",
                        help="then put the folder on the product's development lane LANE (the daemon's mod_install: %%LOCALAPPDATA%%\\snapmap-plus\\mods\\<lane>-<demon>), replacing the folder this lane got before")
    parser.add_argument("--inventory", type=Path, help="the full inventory (default: the recipe's)")
    parser.add_argument("--recipe", type=Path, help="an emit recipe other than doomforge/demons/<demon>/emit.json")
    parser.add_argument("--contrib", type=Path, action="append", default=[],
                        help="a contribution folder written with Eternal names (repeatable; later wins)")
    parser.add_argument("--doom", type=Path, help="the DOOM 2016 install (default: $DOOM_INSTALL)")
    parser.add_argument("--cache", type=output_arg,
                        help="salt-independent intermediates (default: .local/doomforge/cache/<demon>)")
    parser.add_argument("--no-animlayer-build", action="store_true",
                        help="carry the animation layer folder as it is instead of rebuilding it from the inventory")
    parser.add_argument("--no-generators", action="store_true",
                        help="read the recipe's generated contribution folders as they are instead of regenerating them")
    parser.add_argument("--stepping-turns", action="store_true",
                        help="carry the stepping turn clips with their own root travel instead of in place")
    parser.add_argument("--no-leg-rig", action="store_true",
                        help="keep the clips' forward legs only: Eternal's leg rig is not carried to 2016's leg rig "
                             "and the feet do not follow slopes or steps")
    parser.add_argument("--leg-rig", action="store_true", help="the default (kept for old command lines)")
    parser.add_argument("--report", type=output_arg,
                        help="where to write the emit report (default: <out>.emit.json beside the folder)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, args=None) -> int:
    if args is None:
        args = parse_args(argv)
    if args.out is None:
        from mounts.sdk.core import paths as P

        args.out = P.mods(args.demon)

    from mounts.sdk.core import package

    try:
        from mounts.doom_eternal.eternal.source import require_supported_package
        require_supported_package(args.demon, "emit")
        is_pack = isinstance(package.build_target(args.demon), package.ModSpec)
        if is_pack:
            for flag, value in (("--recipe", args.recipe), ("--inventory", args.inventory), ("--cache", args.cache),
                                ("--contrib", args.contrib)):
                if value:
                    raise EmitError(f"{flag} names one demon's input; a pack's members read their own "
                                    f"(emit {args.demon} without {flag})")
            report = emit_pack(
                args.demon,
                args.out,
                report_path=args.report,
                doom_root=args.doom,
                build_animlayer=not args.no_animlayer_build,
                run_generators=not args.no_generators,
                step_turns_in_place=not args.stepping_turns,
                leg_rig=not args.no_leg_rig,
            )
        else:
            report = emit(
                args.demon,
                args.out,
                report_path=args.report,
                recipe=args.recipe,
                inventory=args.inventory,
                contribs=args.contrib,
                doom_root=args.doom,
                cache=args.cache,
                build_animlayer=not args.no_animlayer_build,
                run_generators=not args.no_generators,
                step_turns_in_place=not args.stepping_turns,
                leg_rig=not args.no_leg_rig,
            )
    except (EmitError, FileNotFoundError, ValueError, package.PackageError) as exc:
        print(f"emit failed: {exc}", file=sys.stderr)
        return 2
    report_path = args.report or args.out.with_name(args.out.name + ".emit.json")
    reasons = refusals(report)
    if reasons:
        print("emit refused: " + "; ".join(reasons), file=sys.stderr)
        print(f"Diagnostics: {report['diagnostics']}", file=sys.stderr)
        return 4
    if is_pack:
        once = report["stored_once"]
        print(
            f"emitted pack {report['pack']} ({', '.join(report['packages'])}): {report['files']} files, "
            f"{report['bytes'] / 1048576:.1f} MiB, salt {report['salt']} "
            f"({'reused' if report['salt_reused'] else 'new'}); {once['files']} files stored once "
            f"({once['bytes'] / 1048576:.1f} MiB not repeated), {len(report['differs'])} path(s) two members "
            f"write differently; {len(report['degraded'])} degraded, {len(report['failures'])} failure(s); "
            f"report {report_path}"
        )
        if args.install:
            return install(args.out, args.install, args.demon)
        return 0
    print(
        f"emitted {report['files']} files, {report['bytes'] / 1048576:.1f} MiB, salt {report['salt']} "
        f"({'reused' if report['salt_reused'] else 'new'}); {report['placeholders']['count']} placeholder(s), "
        f"{report['unfilled_references']['count']} unfilled reference(s); "
        f"{len(report['failures'])} failure(s); report {report_path}"
    )
    if args.install:
        return install(args.out, args.install, args.demon)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
