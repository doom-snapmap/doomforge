"""Complete multi-archive extraction of one Eternal demon.

    python -m doomforge.eternal.extract <demon> --inventory <path>

Reads ``doomforge/demons/<owner>/closure.json``, indexes every
archive and stream database of ``$ETERNAL_INSTALL``, computes the closure
(:mod:`doomforge.eternal.closure`) and writes every body into the
content-addressed store ``.local/doomforge/sources/<owner>/objects/``
(gitignored; kept apart from the strict SourceBundle store): decl text, animations, skeletons, binary md6Defs, gore, rigs,
havok bodies, model stubs plus every streamed LOD, image stubs plus every
mip (stored chunk decoded, full resolution down to the smallest mip), and the
sound bank sources (the Wwise event graphs of every sound event the closure
reaches, media resolved newest patch first).

The inventory (JSON) lists every source asset with its archive, entry, copy
census, sizes, object digests and status, every referenced name no archive
holds, and the md6Def animation census.  It is the input of
:mod:`doomforge.eternal.rules.model.convert` and of later lanes.
"""

from __future__ import annotations

import json
import re
import struct
import sys
import time
from collections import Counter
from pathlib import Path

from mounts.sdk.core.extract import arguments, check_inventory, publish
from mounts.sdk.core.objects import ObjectStore

from mounts.doom_eternal.eternal.rules.texture import parse_bim_stub
from mounts.doom_eternal.eternal.closure import closure_from_recipe, family
from mounts.doom_eternal.eternal.read.archives import EternalInstall, calculate_stream_file_id, sha256

REPO = Path(__file__).resolve().parents[3]
from mounts.sdk.core import cachefs, paths as P  # noqa: E402
TOOL = "doomforge.full-extract.v1"


def _local_path(variable: str) -> str:
    from mounts.sdk.local_paths import resolve_local_path

    return resolve_local_path(variable)


def _model_streams(install, copy, stub_lods):
    """Every streamed LOD of a model; ``stub_lods`` = [(comp, decomp)] or None."""

    out = []
    base = calculate_stream_file_id(copy.entry.stream_hash, -6)
    for lod in range(5):
        file_id = base + lod
        candidates = install.stream_candidates(file_id)
        if stub_lods is not None:
            if lod >= len(stub_lods) or stub_lods[lod][0] == 0:
                break
            comp, decomp = stub_lods[lod]
            candidates = [c for c in candidates if c[2].compressed_size == comp]
        else:
            decomp = None
        if not candidates:
            if stub_lods is not None:
                out.append({"lod": lod, "file_id": f"{file_id:016x}", "status": "missing"})
            continue
        path, _index, entry = candidates[0]
        out.append(
            {
                "lod": lod,
                "file_id": f"{file_id:016x}",
                "streamdb": path.relative_to(install.base).as_posix(),
                "stream_entry": entry.index,
                "stored_bytes": entry.compressed_size,
                "decomp": decomp,
                "_entry": entry,
                "_path": path.relative_to(install.base).as_posix(),
            }
        )
    return out


def _closure_recipe_path(owner: str) -> Path:
    from mounts.sdk.core import package

    for root in package.KIND_DIRS.values():
        candidate = root / owner / "closure.json"
        if candidate.is_file():
            return candidate
    return REPO / "doomforge" / "demons" / owner / "closure.json"


def extract(owner: str, inventory_path: Path, *, audio: bool = True) -> dict:
    recipe_path = _closure_recipe_path(owner)
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    install_root = _local_path(recipe["install_variable"].lstrip("$"))
    started = time.time()
    install = EternalInstall(install_root)
    closure = closure_from_recipe(install, recipe)
    store = ObjectStore(P.objects(owner))

    assets = []
    status_counts: Counter = Counter()
    for key in sorted(closure.nodes):
        node = closure.nodes[key]
        copy = install.best(key)
        row = {
            "asset_type": key[0],
            "name": key[1],
            "family": family(key),
            "scope": "owner" if node.owner else "shared",
            "traversal": node.mode or "none",
            "depth": node.depth,
            "via": [list(v) for v in node.via[:4]],
        }
        if copy is None:
            row["status"] = "placeholder-only"
            status_counts[row["status"]] += 1
            assets.append(row)
            continue
        row.update(
            {
                "archive": copy.archive,
                "entry_index": copy.entry.index,
                "resource_version": copy.entry.resource_version,
                "timestamp": copy.entry.timestamp,
                "stored_bytes": copy.entry.data_size,
                "copy_census": install.alternatives(key),
            }
        )
        try:
            body = install.read(copy)
        except Exception as exc:
            row["status"] = "unreadable"
            row["error"] = repr(exc)
            status_counts[row["status"]] += 1
            assets.append(row)
            continue
        row["body"] = store.put(body)
        row["status"] = "extracted"
        try:
            if key[0] in ("baseModel", "model"):
                stub_lods = None
                if key[0] == "baseModel":
                    from mounts.doom_eternal.eternal.read.eternal_md6 import parse_mesh_stub

                    stub = parse_mesh_stub(body)
                    stub_lods = [(lay["comp"], lay["decomp"]) for lay in stub["layout"]]
                    row["mesh"] = {
                        "skeleton": stub["skl"],
                        "surfaces": len(stub["meshes"]),
                        "vertices_lod0": sum(m["lods"][0]["nverts"] for m in stub["meshes"]),
                        "faces_lod0": sum(m["lods"][0]["nfaces"] for m in stub["meshes"]),
                        "materials": sorted({m["material"] for m in stub["meshes"]}),
                    }
                streams = _model_streams(install, copy, stub_lods)
                for stream in streams:
                    entry = stream.pop("_entry", None)
                    path = stream.pop("_path", None)
                    if entry is None:
                        continue
                    stored = install.read_stream(path, entry)
                    decomp = stream.get("decomp")
                    if decomp:
                        decoded = install.decode(stored, decomp)
                        stream["decoded"] = store.put(decoded)
                    else:
                        stream["stored"] = store.put(stored)
                    stream["status"] = "extracted"
                row["streams"] = streams
                if stub_lods is not None and any(s.get("status") == "missing" for s in streams):
                    row["status"] = "extracted-partial"
            elif key[0] == "image":
                header, mips, _tail = parse_bim_stub(body)
                row["image"] = {
                    "width": header["width"],
                    "height": header["height"],
                    "mip_count": header["mipCount"],
                    "format": header["textureFormat"],
                    "material_kind": header["materialKind"],
                    "texture_type": header["textureType"],
                    "streamed_mips": header["streamDBMipCount"],
                }
                streams, base = (
                    install.locate_mips(copy.entry.stream_hash, mips, header["streamDBMipCount"])
                    if header["streamDBMipCount"]
                    else ([], None)
                )
                tail_pos = 0
                out_mips = []
                for ledger, mip in enumerate(mips):
                    item = {
                        "ledger": ledger,
                        "level": mip["level"],
                        "w": mip["w"],
                        "h": mip["h"],
                        "decoded_bytes": mip["decompressedSize"],
                    }
                    if ledger < header["streamDBMipCount"]:
                        item["file_id"] = f"{base - ledger:016x}"
                        located = streams[ledger]
                        if located is None:
                            item["status"] = "missing"
                        else:
                            rel, entry = located
                            stored = install.read_stream(rel, entry)
                            decoded = (
                                install.decode(stored, mip["decompressedSize"])
                                if mip["isCompressed"]
                                else stored
                            )
                            item["streamdb"] = rel
                            item["decoded"] = store.put(decoded)
                            item["status"] = "extracted"
                    else:
                        decoded = _tail[tail_pos:tail_pos + mip["decompressedSize"]]
                        tail_pos += mip["decompressedSize"]
                        item["resident"] = True
                        item["decoded"] = store.put(decoded)
                        item["status"] = "extracted"
                    out_mips.append(item)
                row["mips"] = out_mips
                missing = [m for m in out_mips if m["status"] == "missing"]
                if missing:
                    row["status"] = (
                        "extracted-partial" if len(missing) < len(out_mips) else "stub-only"
                    )
                    row["missing_mips"] = [m["level"] for m in missing]
                row["full_resolution"] = bool(out_mips) and out_mips[0]["status"] == "extracted"
            elif key[0] == "anim":
                length = struct.unpack_from("<I", body, 0)[0]
                row["anim"] = {"skeleton": body[4:4 + length].decode("ascii", "replace")}
        except Exception as exc:
            row["status"] = "extracted-stub-error"
            row["error"] = repr(exc)
        status_counts[row["status"]] += 1
        assets.append(row)

    # md6Def animation census
    primary = recipe.get("primary") or {}
    md6def_census = {}
    md6_key = install.decl_key("md6def", primary["md6def"]) if primary.get("md6def") else None
    if md6_key:
        text = install.read(install.best(md6_key)).decode("utf-8")
        named = sorted(set(re.findall(r'\banim\s+"([^"]+\.md6anim)"', text)))
        present = [n for n in named if ("anim", n) in install.copies]
        md6def_census = {
            "md6def": primary["md6def"],
            "archive": install.best(md6_key).archive,
            "named": len(named),
            "present": len(present),
            "absent": [n for n in named if ("anim", n) not in install.copies],
        }
    anims_in_closure = {a["name"] for a in assets if a["asset_type"] == "anim"}
    owner_anims_not_named = sorted(
        n for (t, n) in install.copies
        if t == "anim" and recipe["owner_alias"] in n.casefold()
        and n not in set(re.findall(r'"([^"]+\.md6anim)"', text if md6_key else ""))
    )

    missing = {
        name: [list(v) for v in vias[:4]] for name, vias in sorted(closure.missing.items())
    }
    report = {
        "schema": "doomforge.full-inventory.v1",
        "tool": TOOL,
        "owner": owner,
        "recipe": recipe_path.relative_to(REPO).as_posix(),
        "recipe_sha256": sha256(recipe_path.read_bytes()),
        "install": {
            "archives_indexed": len(install.indexes),
            "resource_keys": len(install.copies),
            "executable_bytes": (Path(install_root) / "DOOMEternalx64vk.exe").stat().st_size,
            "executable_sha256": sha256((Path(install_root) / "DOOMEternalx64vk.exe").read_bytes()),
        },
        "object_store": P.object_name(P.objects(owner)),
        "counts": {
            "assets": len(assets),
            "by_status": dict(status_counts),
            "by_family": dict(Counter(a["family"] for a in assets)),
            "owner_assets": sum(1 for a in assets if a["scope"] == "owner"),
            "missing_references": len(missing),
            "anims_in_closure": len(anims_in_closure),
        },
        "md6def_animation_census": md6def_census,
        "owner_anims_outside_md6def": owner_anims_not_named,
        "missing_references": missing,
        "ambiguous_values_not_followed": {
            value: [f"{t}:{n}" for t, n in keys[:6]]
            for value, keys in sorted(closure.ambiguous.items())
        },
        "assets": assets,
    }
    if audio:
        from mounts.doom_eternal.eternal.closure_audio import extract_audio

        event_names = sorted(
            {
                a["name"][len("generated/decls/soundevent/"):-len(".decl")]
                for a in assets
                if a["family"] == "decl/soundevent"
            }
            | set(recipe.get("extra_sound_events", []))
        )
        report["audio"] = extract_audio(Path(install_root), event_names, store)
    report["elapsed_seconds"] = round(time.time() - started, 1)
    report["object_store_written"] = {"objects": store.written, "bytes": store.bytes}
    inventory_path.parent.mkdir(parents=True, exist_ok=True)
    inventory_path.write_text(json.dumps(report, indent=1, sort_keys=False), encoding="utf-8")
    return report


def run(owner, args) -> int:
    final = P.sources(owner)
    with cachefs.build_lock(final), P.work_directory() as tmp:
        work = tmp / "new"
        with P.extracting(final, work):
            raw = work / "inventory.extract.json"
            report = extract(owner, raw, audio=not args.no_audio)
            if not args.no_convert:
                from mounts.doom_eternal.eternal.rules.model import convert

                summary = convert.run(raw, work / "converted", work / "inventory.json")
        publish(final, tmp, args.inventory)
    print(json.dumps(report["counts"], indent=1))
    print("md6def:", {k: v for k, v in report["md6def_animation_census"].items() if k != "absent"},
          "absent", len(report["md6def_animation_census"].get("absent", [])))
    if "audio" in report:
        print("audio:", report["audio"].get("summary"))
    print("elapsed", report["elapsed_seconds"], "written", report["object_store_written"])
    if args.no_convert:
        return 0
    print("converted:", {k: summary[k] for k in ("anims_attempted", "anims_converted_verified", "owner_clips_verified",
                                                  "max_rotation_error_deg", "max_position_error_in")},
          "failed", len(summary["anims_failed"]), "elapsed", summary["elapsed_seconds"])
    print("inventory:", P.inventory(owner))
    return 0


def main(argv=None) -> int:
    parser, args = arguments(argv)
    check_inventory(parser, args.owner, args.inventory)
    return run(args.owner, args)


if __name__ == "__main__":
    sys.exit(main())
