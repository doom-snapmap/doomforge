"""Convert and verify a full multi-archive extraction into DOOM 2016 formats.

    python -m doomforge.eternal.rules.model.convert <inventory.extract.json> \
        --out <folder> --inventory <inventory.json>

Reads the extraction inventory (:mod:`doomforge.eternal.extract`), the
bodies from the owner's object store, and runs the maintained codecs:

* skeletons: :func:`doomforge.eternal.rules.model.skeleton.convert`, then the 2016 reader
  round-trip and an exact joint-name/order comparison with the Eternal source;
* meshes (LOD0; the other streamed LODs are inventoried, not converted):
  :func:`doomforge.eternal.rules.model.mesh.decode_lod0_with_materials` and
  :func:`doomforge.eternal.rules.model.mesh.build_2016`, 2016 reader round-trip;
* every animation: :func:`doomforge.eternal.rules.model.animation.convert_clip_bytes`, then
  (a) the R1 segment codec round-trip of the converted blob, (b) the clip's
  skeleton identity and every joint index it drives against that skeleton's
  joint count, (c) for every clip, all frames, a numeric comparison of each
  driven joint transform decoded from the Eternal source and from the 2016
  output (rotation angle between quaternions in degrees, translation distance
  in units after the metre to unit scale), including the constant channels
  and the root-motion start/end deltas.

Outputs land under ``--out`` at their native resource paths
(``python -m doomforge extract`` runs this pass into
``.local/doomforge/sources/<demon>/converted``).  Animations keep the Eternal skeleton path in their
container; the emitter rewrites that length-prefixed name to the salted path
by re-running :func:`convert_clip_bytes` with the salted name.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import time
from collections import Counter
from pathlib import Path

from mounts.sdk.doom2016.anim import anim_r1 as R1
from mounts.doom_eternal.eternal.rules.model import mesh as CM
from mounts.doom_eternal.eternal.rules.model import skeleton as CS
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame, dequant3
from mounts.sdk.doom2016.anim.anim_tracks import quant3
from mounts.doom_eternal.eternal.rules.model.animation import _parse_eternal_normalized_bytes, convert_clip_bytes
from mounts.sdk.doom2016.model import md6_codec as M
from mounts.doom_eternal.eternal.read.eternal_md6 import parse_skl as parse_eternal_skl

REPO = Path(__file__).resolve().parents[5]


def _shown(path: Path) -> str:
    """A written path for the report: ``home:<path>`` under .local/doomforge (where ``python -m doomforge extract``
    writes), repository-relative when inside the repository, else absolute."""
    from mounts.sdk.core import paths as P

    for root, show in ((P.home(), P.object_name), (REPO, None)):
        try:
            rel = P.resolved_path(path).relative_to(P.resolved_path(root))
        except ValueError:
            continue
        return show(path) if show else rel.as_posix()
    return Path(path).resolve().as_posix()
from mounts.sdk.doom2016.units import UNITS_PER_METRE
READING = "msb_stored"
LAYOUT = "contiguous"


def _body(row) -> bytes:
    from mounts.sdk.core import paths as P

    return P.object_file(row["object"]).read_bytes()


def _write(out_root: Path, name: str, body: bytes) -> dict:
    path = out_root.joinpath(*name.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    import hashlib

    return {
        "path": _shown(path),
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }


def _qangle(a, b) -> float:
    dot = abs(sum(x * y for x, y in zip(a, b)))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return math.degrees(2.0 * math.acos(max(-1.0, min(1.0, dot / (na * nb)))))


def _dist(a, b) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _rotation_residual(source, actual, error, repartitioned):
    """At an inserted R1 key the expected pose is the nearest encodable quaternion."""
    if not repartitioned:
        return error
    return _qangle(dequant3(*quant3(source))[0], actual)


def convert_skeleton(body: bytes, *, scale: float = 1.0) -> tuple[bytes, dict]:
    out, info = CS.convert(body, scale=scale)
    parsed = M.parse_skl(out)
    eternal = parse_eternal_skl(body)
    eternal_names = eternal["names"][: info["nj"]]
    out_names = [n.decode() for n in parsed.names[: parsed.num_joints]]
    check = {
        "joints": info["nj"],
        "user_channels": info["nc"],
        "roundtrip": M.serialize_skl(parsed) == out,
        "joint_count_match": parsed.num_joints == info["nj"] == eternal["fields"]["numJoints"],
        "joint_order_match": out_names == eternal_names,
    }
    return out, {**check, "names": out_names}


def _blob_view(blob: bytes, endian: str) -> AnimBlob:
    return AnimBlob(blob, endian)


def _legacy_bind(constants, bind):
    """An old unit clip has local offsets matching the host bind pose before scaling.

    At least half of the skeleton and 16 distinct nonzero joints must
    agree within 1e-4. An accessory can have a sub-thousandth export
    drift (0.000246 on one hand joint). Never count it as evidence.
    Root motion and padding never count as evidence of skeletal units.
    """
    matches = 0
    for j, local in constants.items():
        if not 0 < j < len(bind):
            continue
        error = math.dist(local, bind[j])
        if not error < 1e-3:
            return False
        if error < 1e-4 and math.hypot(*bind[j]) >= 1.:
            matches += 1
    return matches >= 16 and matches * 2 >= len(bind)


def clip_units(source: bytes, skeleton: bytes | None, *, actor_scale=1.) -> float:
    """Translation multiplier from the clip's authoring units to 2016 units."""
    if not skeleton:
        return UNITS_PER_METRE
    src = _blob_view(_parse_eternal_normalized_bytes(source)["blob"], "<")
    if src.h["flags"] & 1 or len(src.maps["constT"]) < 16:
        return UNITS_PER_METRE
    from mounts.sdk.doom2016.model.skeleton_edit import bind_pose

    constants = {j: src.constT[3*i:3*i+3] for i, j in enumerate(src.maps["constT"])}
    bind = [tuple(x / actor_scale for x in t) for _, t in bind_pose(skeleton)]
    return 1. if _legacy_bind(constants, bind) else UNITS_PER_METRE


def _scaled_keys(values, units=UNITS_PER_METRE):
    """R1 stores translations as float32. Interpolate only after rounding the keys.

    Read on the long traversal of one actor. At 34830 units even a correctly
    rounded stored coordinate can differ by more than 0.001 units.
    """
    fmt = f">{len(values)}f"
    return struct.unpack(fmt, struct.pack(fmt, *(x * units for x in values)))


def _rotation_keys(anim):
    from mounts.sdk.doom2016.anim.anim_frames import channel_keys

    keys = set()
    joints = anim.maps["animR"]
    for block in anim.fs:
        starts, _, _ = channel_keys(block, "R", READING, LAYOUT, len(joints))
        for joint, offsets in zip(joints, starts):
            keys.add((block["frameStart"], joint))
            keys.update((block["frameStart"] + t, joint) for t in offsets)
    return keys


def verify_clip(eternal_bytes: bytes, out_bytes: bytes, joint_count: int | None, all_frames: bool,
                *, units=UNITS_PER_METRE):
    """Return a verification record for one converted clip."""

    eternal = _parse_eternal_normalized_bytes(eternal_bytes)
    container = R1.parse_container(out_bytes)
    blob = container["blob"]
    segments = R1.decompose_blob(blob, ">")
    roundtrip = R1.recompose_blob(segments, ">") == blob
    src = _blob_view(eternal["blob"], "<")
    dst = _blob_view(blob, ">")
    driven = set()
    for key in ("constR", "constT", "animR", "animT"):
        driven.update(src.maps[key])
    # scale/user maps run over the skeleton's padded joint slots (multiple of 8)
    scaled = set(src.maps["constS"]) | set(src.maps["animS"])
    maps_equal = all(src.maps[k] == dst.maps[k] for k in src.maps)
    record = {
        "translation_multiplier": units,
        "codec_roundtrip": roundtrip,
        "frames": src.h["numFrames"],
        "frame_rate": src.h["frameRate"],
        "framesets": src.h["numFrameSets"],
        "driven_joints": len(driven),
        "max_joint_index": max(driven) if driven else -1,
        "joint_maps_equal": maps_equal,
    }
    record["max_scale_index"] = max(scaled) if scaled else -1
    if joint_count is not None:
        padded = (joint_count + 7) & ~7
        # Every channel map indexes the skeleton's padded joint slots; source
        # clips of some shared skeletons carry constant channels on padding
        # slots, which is legal R1 and preserved verbatim.
        record["joints_within_skeleton"] = (
            max(record["max_joint_index"], record["max_scale_index"]) < padded
        )
        record["drives_padding_slots"] = record["max_joint_index"] >= joint_count
    rot_err = 0.0
    pos_err = 0.0
    pos_residual = 0.0
    # constant channels
    for i in range(len(src.maps["constR"])):
        a = dequant3(*src.constR[3 * i:3 * i + 3])[0]
        b = dequant3(*dst.constR[3 * i:3 * i + 3])[0]
        rot_err = max(rot_err, _qangle(a, b))
    for i in range(len(src.maps["constT"])):
        a = [v * units for v in src.constT[3 * i:3 * i + 3]]
        b = dst.constT[3 * i:3 * i + 3]
        error = _dist(a, b)
        pos_err = max(pos_err, error)
        pos_residual = max(pos_residual, _dist(_scaled_keys(src.constT[3 * i:3 * i + 3], units), b))
    frames = range(src.h["numFrames"]) if all_frames else sorted(
        {0, src.h["numFrames"] // 2, src.h["numFrames"] - 1}
    )
    # Partitioning for the host's 16 KiB windows turns interpolated poses into
    # stored smallest-three keys. Only those new keys incur a quantization step.
    extra_keys = _rotation_keys(dst) - _rotation_keys(src)
    # Decode the original key schedule a second time only on large motions.
    # No target values or key positions enter this independent reference.
    rounded = None
    residual = rot_err
    for frame in frames:
        ra, ta = decode_frame(src, frame, READING, LAYOUT)
        rb, tb = decode_frame(dst, frame, READING, LAYOUT)
        if set(ra) != set(rb) or set(ta) != set(tb):
            raise ValueError("decoded joint sets differ at frame %d" % frame)
        for joint, value in ra.items():
            error = _qangle(value, rb[joint])
            rot_err = max(rot_err, error)
            residual = max(residual, _rotation_residual(value, rb[joint], error, (frame, joint) in extra_keys))
        rounded_frame = None
        for joint, value in ta.items():
            expected = [v * units for v in value]
            error = _dist(expected, tb[joint])
            pos_err = max(pos_err, error)
            if error >= 1e-3:
                if rounded is None:
                    rounded = _blob_view(eternal["blob"], "<")
                    for block in rounded.fs:
                        for key in ("firstTv", "rangeTv"):
                            block[key] = _scaled_keys(block[key], units)
                if rounded_frame is None:
                    rounded_frame = decode_frame(rounded, frame, READING, LAYOUT)[1]
                error = _dist(rounded_frame[joint], tb[joint])
            pos_residual = max(pos_residual, error)
    # root-motion deltas
    sd_a = struct.unpack_from("<12f", eternal["blob"], 0x28)
    sd_b = struct.unpack_from(">12f", blob, 0x28)
    delta_err = max(
        abs(sd_a[i] * (units if i in (8, 9, 10) else 1.0) - sd_b[i]) for i in range(12)
    )
    ed_a = struct.unpack_from("<12f", eternal["blob"], 0x58)
    ed_b = struct.unpack_from(">12f", blob, 0x58)
    delta_err = max(
        delta_err,
        max(abs(ed_a[i] * (units if i in (8, 9, 10) else 1.0) - ed_b[i]) for i in range(12)),
    )
    record.update(
        {
            "frames_compared": len(frames),
            "max_rotation_error_deg": rot_err,
            "max_rotation_residual_deg": residual,
            "inserted_rotation_keys": len(extra_keys),
            "max_position_error_in": pos_err,
            "max_position_residual_in": pos_residual,
            "max_root_delta_error": delta_err,
        }
    )
    return record


def classify_clip(name: str) -> str:
    n = name.casefold()
    for label, words in (
        ("death", ("death", "dead", "die")),
        ("pain", ("pain", "stagger", "flinch", "additive_hit")),
        ("traversal", ("traversal", "jump", "leap_", "_leap", "climb", "drop_")),
        ("locomotion", ("walk", "run_", "turn", "strafe", "idle", "move")),
        ("attack", ("stomp", "beam", "missile", "rocket", "blade", "scythe", "swipe",
                    "wave", "shoot", "fire", "attack", "melee", "swat", "seeker")),
        ("sync", ("sync", "glory", "kill_")),
        ("spawn", ("spawn", "teleport", "taunt")),
    ):
        if any(w in n for w in words):
            return label
    return "other"


def _owner_skeleton(inv: dict, by_key: dict) -> str | None:
    """The skeleton of the owner's own model: the mesh its md6Def (the extraction's md6def census) names."""
    import re

    md6def = (inv.get("md6def_animation_census") or {}).get("md6def")
    row = by_key.get(("rs_streamfile", f"generated/decls/md6def/{md6def}.decl")) if md6def else None
    if not row or not row.get("body"):
        return None
    m = re.search(r'\bmesh\s+"([^"]+)"', _body(row["body"]).decode("utf-8", "replace"))
    mesh = by_key.get(("baseModel", m.group(1))) if m else None
    return ((mesh or {}).get("mesh") or {}).get("skeleton")


def run(extract_inventory: Path, out_root: Path, inventory_out: Path) -> dict:
    started = time.time()
    inv = json.loads(extract_inventory.read_text(encoding="utf-8"))
    assets = inv["assets"]
    by_key = {(a["asset_type"], a["name"]): a for a in assets}
    out_root.mkdir(parents=True, exist_ok=True)
    skeletons: dict[str, dict] = {}
    cooked = {}

    # skeletons
    for a in assets:
        if a["asset_type"] != "skeleton" or a["status"] != "extracted":
            continue
        try:
            out, check = convert_skeleton(_body(a["body"]))
            a["converted"] = [{**_write(out_root, a["name"], out), "kind": "md6skl"}]
            a["verify"] = {k: v for k, v in check.items() if k != "names"}
            ok = check["roundtrip"] and check["joint_count_match"] and check["joint_order_match"]
            a["convert_status"] = "converted" if ok else "converted-unverified"
            skeletons[a["name"]] = {"joints": check["joints"], "ok": ok}
            cooked[a["name"]] = out
        except Exception as exc:
            a["convert_status"] = "failed"
            a["convert_error"] = repr(exc)

    # meshes (LOD0)
    for a in assets:
        if a["asset_type"] != "baseModel" or a["status"] not in ("extracted", "extracted-partial"):
            continue
        try:
            lod0 = next(s for s in a.get("streams", []) if s["lod"] == 0 and s.get("status") == "extracted")
            geometry = _body(lod0["decoded"])
            stub = _body(a["body"])
            meshes, bindings = CM.decode_lod0_with_materials(geometry, stub)
            skl_name = a["mesh"]["skeleton"]
            joints = skeletons.get(skl_name, {}).get("joints")
            if joints is None:
                raise ValueError("mesh skeleton %s not converted" % skl_name)
            model, _bounds = CM.build_2016(
                meshes,
                skl_name.encode("utf-8"),
                next(iter(bindings.values())),
                real_bindings=True,
                num_skl_joints=joints,
                material_of=dict(bindings),
            )
            body = M.serialize_mesh(model)
            parsed = M.parse_mesh(body)
            a["converted"] = [{**_write(out_root, a["name"], body), "kind": "md6mesh-lod0"}]
            verts = sum(g.num_verts for g in parsed.meshes)
            tris = sum(g.num_tris for g in parsed.meshes)
            a["verify"] = {
                "roundtrip": M.serialize_mesh(parsed) == body,
                "skeleton_name": parsed.skeleton_name.decode(),
                "surfaces": len(parsed.meshes),
                "vertices": verts,
                "triangles": tris,
                "source_vertices_lod0": a["mesh"]["vertices_lod0"],
                "source_faces_lod0": a["mesh"]["faces_lod0"],
                "surface_joint_counts": sorted({g.num_joints for g in parsed.meshes}),
                "lods_inventoried": [s["lod"] for s in a.get("streams", []) if s.get("status") == "extracted"],
            }
            v = a["verify"]
            ok = v["roundtrip"] and v["surfaces"] == a["mesh"]["surfaces"]
            a["convert_status"] = "converted" if ok else "converted-unverified"
        except Exception as exc:
            a["convert_status"] = "failed"
            a["convert_error"] = repr(exc)

    # animations
    clip_rows = []
    failures = []
    for a in assets:
        if a["asset_type"] != "anim" or a["status"] != "extracted":
            continue
        skeleton = a.get("anim", {}).get("skeleton", "")
        joints = skeletons.get(skeleton, {}).get("joints")
        try:
            source = _body(a["body"])
            units = clip_units(source, cooked.get(skeleton))
            out = convert_clip_bytes(source, skeleton.encode("ascii"), scale=units / UNITS_PER_METRE)
            a["converted"] = [{**_write(out_root, a["name"], out), "kind": "md6anim"}]
        except Exception as exc:
            a["convert_status"] = "failed"
            a["convert_error"] = repr(exc)
            failures.append({"name": a["name"], "cause": repr(exc), "stage": "convert"})
            continue
        try:
            record = verify_clip(source, out, joints, all_frames=True, units=units)
            record["category"] = classify_clip(a["name"])
            record["skeleton"] = skeleton
            record["skeleton_converted"] = joints is not None
            a["verify"] = record
            ok = (
                record["codec_roundtrip"]
                and record["joint_maps_equal"]
                and record.get("joints_within_skeleton", True)
                and record["max_rotation_residual_deg"] < 1e-3
                and record["max_position_residual_in"] < 1e-3
            )
            a["convert_status"] = "converted" if ok else "converted-unverified"
            clip_rows.append((a["name"], record))
            if not ok:
                failures.append({"name": a["name"], "cause": "verification", "record": record, "stage": "verify"})
        except Exception as exc:
            a["convert_status"] = "converted-unverified"
            a["verify_error"] = repr(exc)
            failures.append({"name": a["name"], "cause": repr(exc), "stage": "verify"})

    owner_skl = inv.get("primary_skeleton") or _owner_skeleton(inv, by_key)
    owner_clips = [(n, r) for n, r in clip_rows if r["skeleton"] == owner_skl]
    by_cat = Counter(r["category"] for _n, r in owner_clips)
    summary = {
        "skeletons": {n: v for n, v in skeletons.items()},
        "meshes": {
            a["name"]: a.get("convert_status")
            for a in assets
            if a["asset_type"] == "baseModel"
        },
        "anims_attempted": sum(1 for a in assets if a["asset_type"] == "anim" and a["status"] == "extracted"),
        "anims_converted_verified": sum(
            1 for a in assets if a["asset_type"] == "anim" and a.get("convert_status") == "converted"
        ),
        "anims_failed": failures,
        "owner_clips_verified": len(owner_clips),
        "owner_clip_categories": dict(by_cat),
        "max_rotation_error_deg": max((r["max_rotation_error_deg"] for _n, r in clip_rows), default=None),
        "max_position_error_in": max((r["max_position_error_in"] for _n, r in clip_rows), default=None),
        "max_position_residual_in": max((r["max_position_residual_in"] for _n, r in clip_rows), default=None),
        "max_root_delta_error": max((r["max_root_delta_error"] for _n, r in clip_rows), default=None),
        "frames_compared": sum(r["frames_compared"] for _n, r in clip_rows),
        "out_root": _shown(out_root),
        "out_bytes": sum(
            c["bytes"] for a in assets for c in a.get("converted", [])
        ),
        "elapsed_seconds": round(time.time() - started, 1),
    }
    inv["schema"] = "doomforge.full-inventory.v1"
    inv["conversion"] = summary
    inventory_out.write_text(json.dumps(inv, indent=1), encoding="utf-8")
    return summary


def main(argv=None) -> int:
    from mounts.sdk.core import cachefs, paths

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("extract_inventory", type=Path)
    parser.add_argument("--out", type=paths.output_arg, required=True)
    parser.add_argument("--inventory", type=paths.output_arg, required=True)
    args = parser.parse_args(argv)
    raw = args.extract_inventory.resolve()
    if (args.inventory == raw or raw.is_relative_to(args.out) or args.out.is_relative_to(args.inventory)
            or args.inventory.is_relative_to(args.out) or args.inventory.is_dir()):
        parser.error("Use separate paths for the source inventory, converted folder and output inventory.")
    official = args.out.name == "converted" and args.out.parent.parent == paths.home() / "sources"
    prior = cachefs.read_json(args.inventory) or {}
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir()) and not (
        official or prior.get("conversion", {}).get("out_root") == _shown(args.out)
    )):
        parser.error(f"The destination already contains other files: {args.out}")
    with cachefs.build_lock(args.out.parent if official else args.out), paths.work_directory() as tmp:
        candidate = tmp / "converted"
        inventory = tmp / "inventory.json"
        with paths.extracting(args.out, candidate):
            summary = run(raw, candidate, inventory)
        cachefs.replace_outputs({args.out: candidate, args.inventory: inventory}, set(), tmp / "previous")
    printable = dict(summary)
    printable["anims_failed"] = [(f["name"], f["stage"], str(f["cause"])[:160]) for f in summary["anims_failed"]]
    print(json.dumps(printable, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
