"""Eternal assets the demon's effects and rocket need beyond the TY1 inventory.

The TY1 inventory carries most of the demon's closure (decls, images, the
mesh).  A few things it never followed: material templates
(``template/effect/cpu_particle`` ...), images a template names by default
(``effect/texture/ribbon/beam_laser_glow_tile``), the rocket mesh, skeleton,
material and images.  This module reads them from the installed DOOM Eternal
archives through ``doomforge.eternal.read.archives.EternalInstall`` (used as
it is), stores each body once in a content-addressed object store under the
``.local/doomforge/cache/<demon>/eternal_assets/`` and records rows of the
same shape as the inventory's in ``manifest.json``, so later runs need no
archive index.

Rows: decls ``{"name", "body": {object, sha256, bytes}}``; images add the
Eternal stub header and ``mips`` (``w``, ``h``, ``decoded``); models add the
LOD0 ``streams`` row the mesh codec reads.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from mounts.sdk.core import paths as P

from mounts.doom_eternal.eternal.read.decls import REPO, EternalDecls

SCHEMA = "doomforge.eternal-assets.v1"


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def clean(name: str) -> str:
    """An image name without ``$`` options and without ``.tga``."""

    base = name.split("$", 1)[0]
    return base[:-4] if base.lower().endswith(".tga") else base


class EternalAssets:
    def __init__(self, src: EternalDecls, cache: Path | None = None, log=print):
        """``cache``: default ``.local/doomforge/cache/<the inventory's owner>/eternal_assets``."""
        self.src = src
        self.cache = Path(cache) if cache else P.cache(src.owner) / "eternal_assets"
        self.objects = self.cache / "objects"
        self.manifest_path = self.cache / "manifest.json"
        self.log = log
        self._install = None
        self.rows: dict[str, dict] = {}
        if self.manifest_path.is_file():
            from mounts.sdk.core.cachefs import read_json

            doc = read_json(self.manifest_path) or {}
            if doc.get("schema") == SCHEMA:
                self.rows = doc["rows"]
        self.fetched: list[str] = []
        # inventory images by clean name (all variants)
        self.inv_images: dict[str, list[dict]] = {}
        for row in src.assets:
            if row.get("asset_type") == "image" and row.get("status") in ("extracted", "extracted-partial"):
                self.inv_images.setdefault(clean(row["name"]).lower(), []).append(row)

    # ------------------------------------------------------------ storage
    def _put(self, body: bytes) -> dict:
        digest = _sha(body)
        path = self.objects / digest
        if not path.exists():
            from mounts.sdk.core.cachefs import atomic_write_bytes

            atomic_write_bytes(path, body)      # a temporary of this process's own name (another run may write it too)
        return {"object": P.object_name(path), "sha256": digest, "bytes": len(body)}

    @staticmethod
    def read(ref: dict) -> bytes:
        body = P.object_file(ref["object"]).read_bytes()
        if _sha(body) != ref["sha256"]:
            raise ValueError(f"object store body differs from its record: {ref['object']}")
        return body

    def save(self) -> None:
        from mounts.sdk.core import cachefs

        # the demon's for every emit at once: merged with what another run saved meanwhile, written whole (R-RF1)
        with cachefs.entry_lock(self.manifest_path):
            doc = cachefs.read_json(self.manifest_path) or {}
            rows = dict(doc.get("rows") or {}) if doc.get("schema") == SCHEMA else {}
            rows.update(self.rows)
            self.rows = rows
            cachefs.atomic_write_text(self.manifest_path, json.dumps({"schema": SCHEMA, "rows": rows}, indent=1))

    @property
    def install(self):
        if self._install is None:
            from mounts.doom_eternal.eternal.read.archives import EternalInstall
            from mounts.sdk.local_paths import resolve_local_path

            self.log("eternal assets: indexing the DOOM Eternal archives")
            self._install = EternalInstall(resolve_local_path("ETERNAL_INSTALL"))
        return self._install

    # ------------------------------------------------------------ decls
    def decl_text(self, type_folder: str, name: str) -> str | None:
        if self.src.has(type_folder, name):
            return self.src.text(type_folder, name)
        key = f"decl|{type_folder.lower()}|{name}"
        row = self.rows.get(key)
        if row is None:
            ident = self.install.decl_key(type_folder, name)
            if ident is None:
                return None
            copy = self.install.best(ident)
            if copy is None:
                return None
            row = {"name": ident[1], "archive": copy.archive, "body": self._put(self.install.read(copy))}
            self.rows[key] = row
            self.fetched.append(key)
        return self.read(row["body"]).decode("utf-8", "replace")

    # ------------------------------------------------------------ images
    def image(self, file_path: str, prefer: str = "mtlkind=particle") -> dict | None:
        """The image row for an Eternal material ``filePath`` (inventory first,
        then the archives); the variant whose options contain ``prefer`` wins."""

        want = clean(file_path).lower()
        rows = self.inv_images.get(want)
        if rows:
            full = [r for r in rows if r.get("status") == "extracted"] or rows
            selected = min(full, key=lambda r: (prefer not in r["name"], r["name"]))
            if selected["status"] == "extracted":
                return selected
            # An older inventory can lack the top streamed mips that a newer
            # extraction of the same image found. Use only the same variant
            # and stub, so all pack members can write the same full image.
            key = f"mips|{selected['name']}|{selected['body']['sha256']}"
            if key not in self.rows:
                if self._install is None:
                    from mounts.sdk.local_paths import resolve_local_path

                    try:
                        root = resolve_local_path("ETERNAL_INSTALL")
                    except RuntimeError:
                        return selected
                    if not (Path(root) / "base").is_dir():
                        return selected
                try:
                    recovered = self._extract_image(("image", selected["name"]))
                except FileNotFoundError:
                    return selected
                if (not recovered or recovered["status"] != "extracted"
                        or recovered["body"]["sha256"] != selected["body"]["sha256"]):
                    return selected
                self.rows[key] = recovered
                self.fetched.append(key)
            return self.rows[key]
        key = f"image|{want}" + ("" if prefer == "mtlkind=particle" else f"|{prefer}")
        if key in self.rows:
            return self.rows[key]
        inst = self.install
        names = [n for n in inst.by_name_folded.get(want, [])] + [
            k for k in inst.by_name_folded.get(want + ".tga", [])]
        names = [k for k in names if k[0] == "image"]
        if not names:
            # names with $ options are indexed whole: scan
            names = [k for k in inst.copies if k[0] == "image" and clean(k[1]).lower() == want]
        if not names:
            return None
        names.sort(key=lambda k: (prefer not in k[1], k[1]))
        row = self._extract_image(names[0])
        if row is not None:
            self.rows[key] = row
            self.fetched.append(key)
        return row

    def _extract_image(self, key) -> dict | None:
        from mounts.doom_eternal.eternal.rules.texture import parse_bim_stub

        inst = self.install
        copy = inst.best(key)
        if copy is None:
            return None
        body = inst.read(copy)
        header, mips, tail = parse_bim_stub(body)
        streams = inst.locate_mips(copy.entry.stream_hash, mips, header["streamDBMipCount"])[0] \
            if header["streamDBMipCount"] else []
        out, pos = [], 0
        for ledger, mip in enumerate(mips):
            item = {"level": mip["level"], "w": mip["w"], "h": mip["h"]}
            if ledger < header["streamDBMipCount"]:
                located = streams[ledger]
                if located is None:
                    item["status"] = "missing"
                else:
                    rel, entry = located
                    stored = inst.read_stream(rel, entry)
                    decoded = inst.decode(stored, mip["decompressedSize"]) if mip["isCompressed"] else stored
                    item.update(status="extracted", decoded=self._put(decoded))
            else:
                item.update(status="extracted", decoded=self._put(tail[pos:pos + mip["decompressedSize"]]))
                pos += mip["decompressedSize"]
            out.append(item)
        status = "extracted" if out and out[0].get("status") == "extracted" else "extracted-partial"
        return {"asset_type": "image", "name": key[1], "archive": copy.archive, "status": status,
                "body": self._put(body), "mips": out,
                "image": {"width": header["width"], "height": header["height"], "format": header["textureFormat"]}}

    # ------------------------------------------------------------ models
    def model(self, name: str) -> dict | None:
        """A baseModel (md6mesh) row: stub body, LOD0 stream, skeleton, materials."""

        key = f"model|{name}"
        if key in self.rows:
            return self.rows[key]
        from mounts.doom_eternal.eternal.read.archives import calculate_stream_file_id
        from mounts.doom_eternal.eternal.read.eternal_md6 import parse_mesh_stub

        inst = self.install
        copy = inst.best(("baseModel", name))
        if copy is None:
            return None
        body = inst.read(copy)
        stub = parse_mesh_stub(body)
        lay = stub["layout"][0]
        file_id = calculate_stream_file_id(copy.entry.stream_hash, -6)
        cands = [c for c in inst.stream_candidates(file_id) if c[2].compressed_size == lay["comp"]]
        if not cands:
            return None
        path, _index, entry = cands[0]
        rel = path.relative_to(inst.base).as_posix()
        decoded = inst.decode(inst.read_stream(rel, entry), lay["decomp"])
        row = {"asset_type": "baseModel", "name": name, "archive": copy.archive, "status": "extracted",
               "body": self._put(body),
               "mesh": {"skeleton": stub["skl"], "materials": sorted({m["material"] for m in stub["meshes"]})},
               "streams": [{"lod": 0, "status": "extracted", "decoded": self._put(decoded)}]}
        self.rows[key] = row
        self.fetched.append(key)
        return row

    def particle_model(self, name: str) -> dict | None:
        """Resolve a mesh referenced by a particle read outside the original inventory."""
        key = f"staticParticleModel|{name}"
        if key not in self.rows:
            copy = self.install.best(("staticParticleModel", name))
            if not copy:
                return None
            self.rows[key] = {"asset_type": "staticParticleModel", "name": name, "archive": copy.archive,
                              "status": "extracted", "body": self._put(self.install.read(copy))}
            self.fetched.append(key)
        return self.rows[key]

    def skeleton(self, name: str) -> dict | None:
        key = f"skeleton|{name}"
        if key in self.rows:
            return self.rows[key]
        copy = self.install.best(("skeleton", name))
        if copy is None:
            return None
        row = {"asset_type": "skeleton", "name": name, "archive": copy.archive, "status": "extracted",
               "body": self._put(self.install.read(copy))}
        self.rows[key] = row
        self.fetched.append(key)
        return row

    def discrete_model(self, name: str) -> dict | None:
        """An Eternal ``discreteanimation2`` (destructible model) row: its body
        and every streamed block of render geometry (LOD index order)."""

        import struct as _struct

        key = f"discreteanimation2|{name}"
        if key in self.rows:
            return self.rows[key]
        from mounts.doom_eternal.eternal.read.archives import calculate_stream_file_id

        inst = self.install
        copy = inst.best(("discreteanimation2", name))
        if copy is None:
            return None
        body = inst.read(copy)
        (ns,) = _struct.unpack_from("<I", body, len(body) - 4 - 64)
        if _struct.unpack_from("<I", body, len(body) - 4 - 64 * ns)[0] != ns:
            raise ValueError(f"{name}: unexpected stream tail")
        base = calculate_stream_file_id(copy.entry.stream_hash, -6)
        streams = []
        for lod in range(ns):
            _ct, decomp, comp, _cum = _struct.unpack_from("<4I", body, len(body) - 16 * ns + 16 * lod)
            cands = [c for c in inst.stream_candidates(base + lod) if c[2].compressed_size == comp]
            if not cands:
                return None
            path, _index, entry = cands[0]
            rel = path.relative_to(inst.base).as_posix()
            streams.append({"lod": lod, "status": "extracted", "streamdb": rel,
                            "decoded": self._put(inst.decode(inst.read_stream(rel, entry), decomp))})
        row = {"asset_type": "discreteanimation2", "name": name, "archive": copy.archive, "status": "extracted",
               "body": self._put(body), "streams": streams}
        self.rows[key] = row
        self.fetched.append(key)
        return row


__all__ = ["EternalAssets", "CACHE", "clean"]
