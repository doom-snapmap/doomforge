"""Build a mod or an editor preview with the package's source adapter."""

import argparse
import sys

from mounts.sdk.core import package, paths, sources


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--editor-preview" not in argv and "--combat-exchange" not in argv:
        from mounts.doom_eternal.eternal.emit.__main__ import main as legacy_emit, parse_args
        args = parse_args(argv)
        try:
            from pathlib import Path
            world_root = Path(__file__).resolve().parents[2]/"doom2016"/"packages"/"worlds"
            world_pack = world_root / (str(args.demon) + ".mod.json")
            if world_pack.parent == world_root and world_pack.is_file():
                from mounts.sdk.emit import worlds
                out = args.out or paths.mods(args.demon)
                salt = worlds.emit(world_pack, out)
                print(f"Built {args.demon} in {out} (salt {salt}). Conversion report: {out}.emit.json")
                if args.install:
                    from mounts.sdk.emit import install
                    import shutil
                    with paths.work_directory() as tmp:
                        local = tmp / args.demon
                        shutil.copytree(out, local)
                        worlds.resolve_local_copy(local)
                        print("Development preview includes local map derivatives. Keep it on this machine.")
                        return install(local, args.install, args.demon)
                return 0
            if str(args.demon).endswith(".props.json"):
                from pathlib import Path
                from mounts.doom_dark_ages.darkages.props import load_prop_pack

                prop_spec = load_prop_pack(Path(args.demon))
                source = sources.source(prop_spec.source_game)
                out = args.out or paths.mods(prop_spec.id)
                salt = source.emit_props(prop_spec, out)
                print(f"Built {prop_spec.name} in {out} (salt {salt}). Conversion report: {out}.emit.json")
                if args.install:
                    from mounts.sdk.emit import install
                    return install(out, args.install, prop_spec.id)
                return 0
            target = package.build_target(args.demon)
            if target is None:
                return legacy_emit(args=args)
            if isinstance(target, package.ModSpec):
                source = sources.source(target.source_game)
                emit = source.emit_pack
            else:
                source = sources.source(target.source["game"])
                emit = source.emit_full
            if emit is None:
                return legacy_emit(args=args)
            if (args.recipe or args.inventory or args.contrib or args.cache or args.doom or args.no_generators or
                args.no_animlayer_build or args.stepping_turns or args.no_leg_rig or args.leg_rig or args.report):
                raise sources.SourceError(f"{source.title} reads the installed actor and writes its report beside the mod. "
                                          "Use --out to set the mod folder and --install for a development lane.")
            out = args.out or paths.mods(target.id)
            salt = emit(target, out)
            print(f"Built {target.name} in {out} (salt {salt}). Conversion report: {out}.emit.json")
            if args.install:
                from mounts.sdk.emit import install
                return install(out, args.install, target.id)
            return 0
        except (package.PackageError, sources.SourceError, OSError, ValueError) as exc:
            print(f"Build failed: {exc}", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(prog="python -m doomforge emit", description=__doc__)
    parser.add_argument("demon")
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--editor-preview", action="store_true")
    stage.add_argument("--combat-exchange", action="store_true")
    parser.add_argument("--out", type=paths.output_arg, help="destination mod folder")
    parser.add_argument("--install", metavar="LANE", help="install into a product development lane")
    args = parser.parse_args(argv)
    try:
        pkg = package.load(args.demon)
        name = f"{pkg.id}-exchange" if args.combat_exchange else f"{pkg.id}-preview"
        out = args.out or paths.mods(name)
        source = sources.source(pkg.source["game"])
        if args.combat_exchange:
            salt = source.emit_combat_exchange(pkg, out)
            print(f"Combat exchange: {out} (salt {salt}). Place {pkg.name} from Demons in the Toybox.")
        else:
            salt = source.emit_editor_preview(pkg, out)
            print(f"Editor preview: {out} (salt {salt}). Place {pkg.name} from Custom in the Toybox.")
        if args.install:
            from mounts.sdk.emit import install
            return install(out, args.install, name)
    except (package.PackageError, sources.SourceError, OSError, ValueError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
