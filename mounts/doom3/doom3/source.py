"""Doom 3 PC (base game) source adapter."""
import json
from pathlib import Path

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.extract import publish
from mounts.sdk.core.objects import ObjectStore
from mounts.sdk.core.sources import SourceError, SourceGame
from mounts.doom3.doom3.read import Mount, weapon
from mounts.sdk.local_paths import resolve_local_path


class Doom3(SourceGame):
    id = "doom3"
    title = "Doom 3"

    def read_world(self, package, context):
        from .world import read_world
        with Mount(self.locate()) as mount:
            return read_world(mount, package, context)

    def locate(self):
        try:
            root = Path(resolve_local_path("DOOM3_INSTALL"))
        except RuntimeError:
            # Steam often installs both titles in the same library.
            try:
                root = Path(resolve_local_path("DOOM_INSTALL")).parent / "Doom 3"
            except RuntimeError:
                root = None
        if not root or not (root / "base/pak000.pk4").is_file():
            raise SourceError("Set DOOM3_INSTALL to the original Doom 3 folder containing base/pak000.pk4.")
        return root

    def decls(self, pattern):
        with Mount(self.locate()) as mount:
            return [p for p in mount.names if p.endswith(".def") and pattern.lower() in p]

    def read_decl(self, path):
        with Mount(self.locate()) as mount:
            return mount.text(path)

    def extract(self, pkg, args):
        """Preserve source gameplay, rig and motion data for a weapon or enemy."""
        final = paths.sources(pkg.id)
        from mounts.doom3.doom3.expansions import mount_for
        source = (mount_for(self.locate(), pkg.source.get("campaign", "base"))
                  if pkg.kind == "enemy" else Mount(self.locate(), pkg.source.get("expansion")))
        with source as mount, cachefs.build_lock(final), paths.work_directory() as tmp:
            work = tmp / "new"
            with paths.extracting(final, work):
                store = ObjectStore(paths.objects(pkg.id))
                if pkg.kind == "enemy":
                    from mounts.doom3.doom3 import enemies
                    cat = enemies.Catalog(mount)
                    row = cat.inspect(pkg.source["entity"].lower())
                    fields = cat.defs[pkg.source["entity"].lower()]
                    mdef = cat.model(fields["model"])
                    assets = set(mount.used) | {mdef.mesh}
                    assets.update(p for a in mdef.anims.values() for p in a.path.split(",") if p in mount.members)
                    if ref := fields.get("def_head"):
                        rl = ref.lower()
                        cdef = cat.model(rl if rl in cat.models else cat.defs[rl]["model"])
                        assets.add(cdef.mesh)
                    records = [{"name": p, "archive": mount.archive(p), **store.put(mount.read(p))}
                               for p in sorted(assets)]
                    inventory = {"schema": "mounts.doom3.doom3.enemy.v1", "package": pkg.id,
                                 "game": self.id, "entity": pkg.source["entity"], "qualification": row,
                                 "objects": records}
                else:
                    src = weapon(mount, pkg.source["weapon"])
                    assets = set(mount.used)
                    if pkg.source.get("expansion"):
                        assets.add(src.fields["aim_track"])
                        if src.fields["model"].lower().endswith((".ase", ".lwo")):
                            assets.add(src.fields["model"])
                    for model in (src.view, src.world):
                        if model:
                            assets.add(model.mesh)
                            assets.update(a.path for a in model.anims.values())
                    records = [{"name": p, "archive": mount.archive(p), **store.put(mount.read(p))}
                               for p in sorted(assets)]
                    inventory = {"schema": "mounts.doom3.doom3.weapon.v1", "package": pkg.id,
                                 "game": self.id, "fields": src.fields, "projectile": src.projectile,
                                 "constants": src.constants, "damage": src.damage, "splash": src.splash,
                                 "objects": records}
                (work / "inventory.extract.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
            publish(final, tmp, args.inventory)
        print(f"{pkg.name} source inventory at {final / 'inventory.extract.json'}")
        return 0

    @staticmethod
    def _is_enemy(target) -> bool:
        pkgs = getattr(target, "packages", None)
        first = pkgs[0] if pkgs else target
        return getattr(first, "kind", None) == "enemy"

    def emit_full(self, target, destination):
        if self._is_enemy(target):
            from mounts.doom3.doom3.enemy_emit import build
            return build(self, target, destination)
        from mounts.doom3.doom3.emit import build
        return build(self, target, destination)

    emit_pack = emit_full

    def verify_mod(self, target, folder):
        if self._is_enemy(target):
            from mounts.doom3.doom3.enemy_verify import gate
            return gate(self, target, folder)
        from mounts.doom3.doom3.verify import gate
        return gate(self, target, folder)

    verify_pack = verify_mod


SOURCE = Doom3()
