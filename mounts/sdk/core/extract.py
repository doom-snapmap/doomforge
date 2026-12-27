"""Select a source adapter from the demon package and run its extraction."""

import argparse
import shutil
import sys

from mounts.sdk.core import cachefs, package, paths, sources


def arguments(argv):
    parser = argparse.ArgumentParser(prog="python -m doomforge extract", description=__doc__)
    parser.add_argument("owner", help="demon package")
    parser.add_argument("--inventory", type=paths.output_arg, help="also write the extraction inventory to this file")
    parser.add_argument("--no-audio", action="store_true", help="skip extraction of audio media")
    parser.add_argument("--no-convert", action="store_true", help="skip conversion to target formats")
    args = parser.parse_args(argv)
    return parser, args


def check_inventory(parser, owner, inventory):
    final = paths.sources(owner)
    if inventory and (inventory.is_dir() or final.is_relative_to(inventory) or inventory == final / "inventory.json"
                      or any(inventory.is_relative_to(final / name) for name in ("objects", "converted"))):
        parser.error("The extraction inventory needs its own file.")


def publish(final, tmp, inventory):
    """Publish a staged extraction while its destination lock is held."""
    work = tmp / "new"
    raw = work / "inventory.extract.json"
    new = {final / p.name: p for p in work.iterdir()}
    if inventory and inventory != final / raw.name:
        copy = tmp / "inventory-copy.json"
        shutil.copyfile(raw, copy)
        new[inventory] = copy
    cachefs.replace_outputs(new, {final / "inventory.json", final / "converted"}, tmp / "previous")


def main(argv=None) -> int:
    parser, args = arguments(argv)
    try:
        pkg = package.load(args.owner)
        check_inventory(parser, pkg.id, args.inventory)
        return sources.source(pkg.source["game"]).extract(pkg, args)
    except (package.PackageError, sources.SourceError, OSError, ValueError) as exc:
        print(f"Extraction failed: {exc}", file=sys.stderr)
        return 2
