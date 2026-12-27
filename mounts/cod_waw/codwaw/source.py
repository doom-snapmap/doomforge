"""Package-selected World at War zones in game mount order."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from mounts.cod_waw.codwaw.read.fastfile import unlink, weapon_names
from mounts.cod_waw.codwaw.read.weapon import WeaponDef, parse_weaponfile
from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.extract import publish
from mounts.sdk.core.objects import ObjectStore
from mounts.sdk.core.sources import SourceError, SourceGame
from mounts.sdk.local_paths import resolve_local_path


def _name(value: str, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]+", value) or value in (".", ".."):
        raise SourceError(f"Expected one World at War {label} name, got {value!r}")
    return value


def _list(values, label: str) -> tuple[str, ...]:
    if not isinstance(values, (tuple, list)):
        raise SourceError(f"Expected a list for World at War {label}")
    return tuple(_name(value, label) for value in values)


def _identity(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@lru_cache(maxsize=8)
def _zone_weapons(install: Path, mount: tuple[Path, ...], identities: tuple) -> dict[str, bytes]:
    # Each invocation gets its own empty output folder. A patch cannot inherit files
    # left behind by a previous extraction or silently replace a missing definition.
    with paths.work_directory() as folder:
        unlink(install, mount[-1], folder, asset_types=("weapon",), load=mount[:-1])
        return {p.name: p.read_bytes() for p in (folder / "weapons").glob("*") if p.is_file()}


@lru_cache(maxsize=256)
def _names(install: Path, zone: Path, identity: tuple) -> tuple[str, ...]:
    return weapon_names(install, zone)


class WorldAtWar(SourceGame):
    id = "codwaw"
    title = "Call of Duty: World at War"

    def locate(self) -> Path:
        try:
            root = Path(resolve_local_path("COD_WAW_INSTALL")).resolve()
        except RuntimeError as exc:
            raise SourceError(str(exc)) from exc
        if not (root / "main").is_dir() or not (root / "zone").is_dir():
            raise SourceError("COD_WAW_INSTALL must contain the retail main and zone folders.")
        return root

    def zones(self, pkg) -> tuple[Path, ...]:
        src = pkg.source
        folder = self.locate() / "zone" / _name(src.get("language", "english"), "language")
        names = (*_list(src.get("load", ()), "load"), _name(src.get("zone"), "zone"),
                 *_list(src.get("patches", ()), "patches"))
        files = tuple(folder / (name.removesuffix(".ff") + ".ff") for name in names)
        if len(set(files)) != len(files):
            raise SourceError(f"{pkg.name} contains a repeated FastFile in its mount order.")
        for path in files:
            if not path.is_file():
                raise SourceError(f"Missing World at War FastFile: {path}")
        return files

    def _selected(self, pkg) -> dict[str, tuple[Path, bytes]]:
        names = (_name(pkg.source.get("weapon"), "weapon"), *_list(pkg.source.get("variants", ()), "variants"))
        if len(names) != len(set(names)):
            raise SourceError(f"{pkg.name} lists the same weapon more than once.")
        install = self.locate()
        zones = self.zones(pkg)
        identities = tuple(_identity(zone) for zone in zones)
        found = {}
        for index, zone in enumerate(zones, 1):
            entries = _zone_weapons(install, zones[:index], identities[:index])
            for name in names:
                if name in entries:
                    found[name] = zone, entries[name]
        missing = [name for name in names if name not in found]
        if missing:
            raise SourceError(f"No WeaponDef for {', '.join(missing)} in {', '.join(z.name for z in zones)}.")
        return {name: found[name] for name in names}

    def weapons(self, pkg) -> dict[str, WeaponDef]:
        return {key: parse_weaponfile(key, data) for key, (_, data) in self._selected(pkg).items()}

    def decls(self, pattern: str) -> list[str]:
        """List zone-qualified WeaponDef paths across the installed English FastFiles."""
        install = self.locate()
        needle = pattern.casefold()
        found = []
        zones = sorted((install / "zone" / "english").glob("*.ff"))
        zone_suffix, separator, _ = needle.partition("/weapon/")
        for zone in zones:
            if separator and not zone.stem.casefold().endswith(zone_suffix):
                continue
            for name in _names(install, zone, _identity(zone)):
                path = f"{zone.stem}/weapon/{name}"
                if needle in path.casefold():
                    found.append(path)
        return sorted(found)

    def read_decl(self, path: str) -> str:
        parts = path.split("/")
        if len(parts) != 3 or parts[1] != "weapon":
            raise SourceError("Expected a World at War declaration path of zone/weapon/name.")
        install = self.locate()
        zone = install / "zone" / "english" / (_name(parts[0], "zone") + ".ff")
        name = _name(parts[2], "weapon")
        if not zone.is_file():
            raise SourceError(f"No World at War zone named {parts[0]}.")
        entries = _zone_weapons(install, (zone,), (_identity(zone),))
        if name not in entries:
            raise SourceError(f"No World at War declaration named {path}.")
        return entries[name].decode("latin-1")

    def extract(self, pkg, args) -> int:
        selected = self._selected(pkg)
        final = paths.sources(pkg.id)
        with cachefs.build_lock(final), paths.work_directory() as tmp:
            work = tmp / "new"
            with paths.extracting(final, work):
                store = ObjectStore(paths.objects(pkg.id))
                records = []
                for name, (zone, raw) in selected.items():
                    weapon = parse_weaponfile(name, raw)
                    records.append({"name": name, "zone": zone.name, **store.put(raw), "fields": weapon.fields})
                report = {"schema": "mounts.cod_waw.codwaw.weapons.v1", "package": pkg.id, "game": self.id,
                          "zones": [p.name for p in self.zones(pkg)], "weapons": records}
                (work / "inventory.extract.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            publish(final, tmp, args.inventory)
        print(f"{pkg.name}: {len(selected)} mounted WeaponDefs. Source inventory: {final / 'inventory.extract.json'}")
        return 0

    def read_world(self, package, unit):
        from .world import read_world
        install = self.locate()
        base = install / "zone" / _name(package.get("language", "english"), "language")
        names = (*_list(package.get("load", ()), "load"), _name(package["map"], "map"))
        return read_world(install, tuple(base/(n+".ff") for n in names), package, unit)

    def emit_full(self, pkg, destination) -> str:
        from mounts.cod_waw.codwaw.emit import emit_weapon
        return emit_weapon(self, pkg, destination)

    def emit_pack(self, spec, destination) -> str:
        from mounts.cod_waw.codwaw.emit import emit_pack
        return emit_pack(self, spec, destination)


SOURCE = WorldAtWar()
