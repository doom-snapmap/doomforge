"""Read typed resources from the game's mounted common archives."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from mounts.sdk.core.oodle import OodleError, OodleKrakenDecoder
from mounts.sdk.core.sources import SourceError, SourceGame
from mounts.doom_dark_ages.darkages.read.resources import ResourceArchive, ResourceEntry, _identity
from mounts.sdk.local_paths import resolve_local_path


def _stat_id(path: Path) -> tuple[int, int, int, int]:
    return _identity(os.stat(path))


@lru_cache(maxsize=16)
def _load_archive(resolved: Path, identity: tuple[int, int, int, int]) -> ResourceArchive:
    return ResourceArchive.from_file(resolved)


def _cached_archive(path: Path) -> ResourceArchive:
    resolved = Path(path).resolve()
    return _load_archive(resolved, _stat_id(resolved))


_DECODERS: dict[Path, OodleKrakenDecoder] = {}


def _shared_decoder(path: Path) -> OodleKrakenDecoder:
    resolved = Path(path).resolve()
    decoder = _DECODERS.get(resolved)
    if decoder is None:
        decoder = OodleKrakenDecoder(resolved)
        _DECODERS[resolved] = decoder
    return decoder


@lru_cache(maxsize=8)
def _load_mount(base: Path, spec_id: tuple[int, int, int, int], meta_id: tuple[int, int, int, int],
                decoder_path: Path):
    from mounts.doom_dark_ages.darkages.read.mount import ResourceMount

    return ResourceMount.from_base(base, _shared_decoder(decoder_path))


def _cached_mount(base: Path, decoder_path: Path):
    resolved = base.resolve()
    return _load_mount(
        resolved,
        _stat_id(resolved / "packagemapspec.json"),
        _stat_id(resolved / "meta.resources"),
        decoder_path.resolve(),
    )


@lru_cache(maxsize=16)
def _load_catalog_index(
    paths_and_ids: tuple[tuple[Path, tuple[int, int, int, int]], ...],
    base: Path,
    spec_id: tuple[int, int, int, int],
    meta_id: tuple[int, int, int, int],
    decoder_path: Path,
) -> tuple[tuple[str, ...], dict[tuple[str, str], "Asset"]]:
    mount = _load_mount(base, spec_id, meta_id, decoder_path)
    assets: dict[tuple[str, str], Asset] = {}
    names: list[str] = []
    for path, ident in paths_and_ids:
        archive = _load_archive(path, ident)
        mask = mount.mask_for(archive)
        names.append(archive.path.name)
        for entry in archive.entries:
            if mask.enabled(entry.index) and entry.stored_size:
                key = entry.asset_type.casefold(), entry.name.casefold()
                assets.setdefault(key, Asset(archive, entry))
    return tuple(names), assets


@dataclass(frozen=True, slots=True)
class Asset:
    archive: ResourceArchive
    entry: ResourceEntry


class Catalog:
    def __init__(self, archives, decoder, mount=None, *, _preindexed=None):
        self.decoder = decoder
        self.mount = mount
        self._level_lookups: dict[tuple[str, str], Asset | None] = {}
        if _preindexed is not None:
            names, assets = _preindexed
            self.archives = list(names)
            self.assets = assets
            return
        self.assets: dict[tuple[str, str], Asset] = {}
        self.archives = []
        for archive, mask in archives:
            self.archives.append(archive.path.name)
            for entry in archive.entries:
                if mask.enabled(entry.index) and entry.stored_size:
                    key = entry.asset_type.casefold(), entry.name.casefold()
                    self.assets.setdefault(key, Asset(archive, entry))

    def find(self, kind: str, name: str) -> Asset | None:
        key = kind.casefold(), name.casefold()
        for candidate in (key, ("rs_streamfile", f"generated/decls/{key[0]}/{key[1]}.decl")):
            asset = self.assets.get(candidate)
            if asset is not None:
                return asset
        return None

    def body(self, asset: Asset) -> bytes:
        return asset.archive.read(asset.entry, self.decoder)

    def group_assets(self, group, kind, names):
        """Read named assets from a single package group in the game's mount order."""
        wanted = {name.casefold() for name in names}
        paths = {f"generated/decls/{kind.casefold()}/{name}.decl": name for name in wanted}
        found = {}
        if self.mount and wanted:
            for path in self.mount.family(group):
                archive = _cached_archive(path)
                mask = self.mount.mask_for(archive)
                for row in archive.entries:
                    name = row.name.casefold()
                    key = name if row.asset_type.casefold() == kind.casefold() else paths.get(name)
                    if key in wanted and row.stored_size and mask.enabled(row.index):
                        found.setdefault(key, Asset(archive, row))
                if len(found) == len(wanted):
                    break
        return found

    def level_assets(self, kind, names):
        """Resolve explicit references beyond common, rejecting divergent level-specific bodies."""
        kind = kind.casefold()
        requested = {n.casefold() for n in names if not self.find(kind, n)}
        wanted = {name for name in requested if (kind, name) not in self._level_lookups}
        resolved = {}
        if wanted and self.mount:
            for path in self.mount.supplemental_archives():
                archive = ResourceArchive.from_file(path)
                mask = self.mount.mask_for(archive)
                for row in archive.entries:
                    name = row.name.casefold()
                    if (row.asset_type.casefold() != kind or name not in wanted
                            or not row.stored_size or not mask.enabled(row.index)):
                        continue
                    asset = Asset(archive, row)
                    if name in resolved and self.body(resolved[name]) != self.body(asset):
                        raise SourceError(f"Different installed level archives provide different {kind} bodies for {name}.")
                    resolved.setdefault(name, asset)
        self._level_lookups.update(((kind, name), resolved.get(name)) for name in wanted)
        return {name: asset for name in requested if (asset := self._level_lookups[kind, name]) is not None}

    def decl_names(self):
        for kind, name in self.assets:
            if kind == "entitydef":
                yield f"entitydef/{name}.decl"
            elif kind == "rs_streamfile" and name.startswith("generated/decls/") and name.endswith(".decl"):
                yield name.removeprefix("generated/decls/")


def clear_caches() -> None:
    """Release cached archive indexes between multi-group cooks to keep RAM bounded."""
    import gc

    _load_catalog_index.cache_clear()
    _load_archive.cache_clear()
    gc.collect()


def _decoder_path() -> Path:
    try:
        configured = resolve_local_path("OODLE_LIBRARY")
    except RuntimeError:
        try:
            path = Path(resolve_local_path("ETERNAL_INSTALL")) / "oo2core_8_win64.dll"
        except RuntimeError:
            path = None
        if path is None or not path.is_file():
            raise SourceError("Set OODLE_LIBRARY to a local Oodle decoder to read compressed Dark Ages resources.") from None
        return path
    return Path(configured)


class DarkAges(SourceGame):
    id = "doom-the-dark-ages"
    title = "DOOM: The Dark Ages"

    def locate(self) -> Path:
        try:
            root = Path(resolve_local_path("DARK_AGES_INSTALL"))
        except RuntimeError as exc:
            raise SourceError(str(exc)) from exc
        if not (root / "base" / "packagemapspec.json").is_file():
            raise SourceError("DARK_AGES_INSTALL must point to an installation containing base/packagemapspec.json.")
        return root

    @contextmanager
    def open(self, group="common"):
        base = (self.locate() / "base").resolve()
        decoder_path = _decoder_path().resolve()
        try:
            decoder = _shared_decoder(decoder_path)
            spec_id = _stat_id(base / "packagemapspec.json")
            meta_id = _stat_id(base / "meta.resources")
            mount = _load_mount(base, spec_id, meta_id, decoder_path)
            paths_and_ids = tuple((p.resolve(), _stat_id(p)) for p in mount.for_level(group))
            preindexed = _load_catalog_index(paths_and_ids, base, spec_id, meta_id, decoder_path)
            yield Catalog((), decoder, mount, _preindexed=preindexed)
        except (OodleError, OSError, ValueError) as exc:
            raise SourceError(str(exc)) from exc

    def open_package(self, pkg):
        group = pkg.source.get("resource_group")
        return self.open(group) if group is not None else self.open()

    def decls(self, pattern: str) -> list[str]:
        with self.open() as catalog:
            return sorted(name for name in catalog.decl_names() if pattern.casefold() in name)

    def read_decl(self, path: str) -> str:
        kind, _, name = path.casefold().removesuffix(".decl").partition("/")
        if not kind or not name:
            raise SourceError(f"Expected a Dark Ages declaration type and name, got {path!r}.")
        with self.open() as catalog:
            asset = catalog.assets.get(("rs_streamfile", f"generated/decls/{kind}/{name}.decl"))
            if asset is None and kind == "entitydef":
                asset = catalog.find(kind, name)
            if asset is None:
                raise SourceError(f"The common Dark Ages archives have no declaration {path}.")
            if asset.entry.asset_type.casefold() == "entitydef":
                from mounts.doom_dark_ages.darkages.read.decls import decode_entity_def

                original = decode_entity_def(catalog.body(asset)).original_edit
                if original:
                    return original
                raise SourceError(f"{path} has no embedded authoring text. Use extract for its runtime fields.")
            return catalog.body(asset).decode("utf-8-sig")

    def extract(self, pkg, args) -> int:
        from mounts.doom_dark_ages.darkages.extract import run

        with self.open_package(pkg) as catalog:
            return run(pkg, args, catalog)


    def emit_editor_preview(self, pkg, destination) -> str:
        from mounts.doom_dark_ages.darkages.emit import emit_editor_preview
        return emit_editor_preview(self, pkg, destination)

    def verify_mod(self, pkg, folder):
        from mounts.doom_dark_ages.darkages.verification import check
        return check(pkg, folder)

    def verify_pack(self, spec, folder):
        from mounts.doom_dark_ages.darkages.pack import verify_pack

        return verify_pack(self, spec, folder)

    def emit_full(self, pkg, destination) -> str:
        from mounts.doom_dark_ages.darkages.playable import emit_actor

        return emit_actor(self, pkg, destination)

    def emit_pack(self, spec, destination) -> str:
        from mounts.doom_dark_ages.darkages.pack import emit_pack

        return emit_pack(self, spec, destination)

    def emit_props(self, spec, destination) -> str:
        from mounts.doom_dark_ages.darkages.props import emit_prop_pack

        salt, _ = emit_prop_pack(self, spec, destination)
        return salt

    def emit_combat_exchange(self, pkg, destination) -> str:
        from mounts.doom_dark_ages.darkages.playable import emit_exchange

        return emit_exchange(self, pkg, destination)


SOURCE = DarkAges()
