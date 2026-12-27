"""Offline material, shader, and virtual-texture fidelity audit for any emitted mod."""

from __future__ import annotations

import json
from pathlib import Path
import re

from .readers import declarations

_IMAGE_KEYS = ("transmap", "diffusemap", "bumpmap", "specularmap", "powermap", "sssmap", "rgbemissivemap")
_VEC4_RE = re.compile(r"\{\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)(?:\s*,\s*([-+0-9.eE]+))?\s*\}")


def _parse_fields(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s in ("{", "}") or s.startswith("//"):
            continue
        parts = s.split(None, 1)
        if len(parts) == 2:
            out[parts[0].lower()] = parts[1].strip()
    return out


def _unquote(v: str) -> str:
    return v.strip().strip('"')


def _vec4(v: str) -> tuple[float, ...] | None:
    m = _VEC4_RE.search(v or "")
    if not m:
        return None
    return tuple(float(x) for x in m.groups() if x is not None)


def _image_exists(mod_root: Path, ref: str) -> bool:
    clean = _unquote(ref)
    if not clean or clean.startswith("_"):
        return True
    # Stock game textures live outside mod folder unless under images/ or mods/
    if not (clean.startswith("images/") or clean.startswith("mods/")):
        return True
    rel = clean.split("/", 2)[-1] if clean.startswith("mods/") else clean
    candidates = [mod_root / rel]
    if clean.startswith("mods/"):
        candidates.append(mod_root / "images" / rel)
    return any(p.is_file() or p.with_suffix(".bimage").is_file() or p.with_suffix(".tga").is_file()
               for p in candidates)


def audit_materials(mod_root: Path) -> dict:
    """Audit every material decl, image/VT reference, emissive contract, and receipt in mod_root."""
    mod_root = Path(mod_root)
    mat_files = sorted((mod_root / "materials").rglob("*.decl")) if (mod_root / "materials").is_dir() else []
    findings: list[dict] = []
    warnings: list[dict] = []

    for mf, data in declarations(mat_files):
        rel = str(mf.relative_to(mod_root)).replace("\\", "/")
        fields = _parse_fields(data)
        prog = _unquote(fields.get("stageprogram") or fields.get("ambientprogram") or "")

        # 1. Cosmic Lost Soul guard: basicemissive multiplies $color * $color2; static emissives must not zero color2
        if prog == "basicemissive" and "color2" in fields:
            c2 = _vec4(fields["color2"])
            if c2 is not None and max(c2[:3]) <= 0.0 and "heat_mask" not in rel.lower():
                findings.append({
                    "kind": "material.zero_color2",
                    "file": rel,
                    "message": "basicemissive material has zero RGB color2 (renders black unless animated by FX_RENDERPARM)",
                })

        # 2. Check local image references resolve to a shipped .bimage/.tga
        for k in _IMAGE_KEYS:
            if k in fields and not _image_exists(mod_root, fields[k]):
                findings.append({
                    "kind": "material.missing_image",
                    "file": rel,
                    "key": k,
                    "ref": _unquote(fields[k]),
                    "message": f"missing referenced image {fields[k]}",
                })

        # 3. Check virtual texture landpagefile resolves to a .mega2 in virtual-textures/ (preserving subdirs)
        if fields.get("usevirtualmapping", "").startswith("1") and "landpagefile" in fields:
            lp = _unquote(fields["landpagefile"])
            vt_dir = mod_root / "virtual-textures"
            rel_lp = lp[len("virtual-textures/"):] if lp.startswith("virtual-textures/") else lp.rsplit("/", 1)[-1]
            parent_dir = (vt_dir / rel_lp).parent
            stem = Path(rel_lp).name
            found = (
                (parent_dir.is_dir() and any(parent_dir.glob(f"{stem}*.mega2")))
                or (vt_dir.is_dir() and any(vt_dir.rglob(f"{stem}*.mega2")))
            )
            if not found:
                findings.append({
                    "kind": "material.missing_vt",
                    "file": rel,
                    "landpagefile": lp,
                    "message": f"virtual-mapped material references missing mega2 for {lp}",
                })

        # 4. Check rgbemissiveuv is finite when rgbemissivemap is used
        if "rgbemissivemap" in fields and "rgbemissiveuv" in fields:
            uv = _vec4(fields["rgbemissiveuv"])
            if uv is None or len(uv) < 4 or abs(uv[0]) < 1e-9 or abs(uv[1]) < 1e-9:
                findings.append({
                    "kind": "material.invalid_emissive_uv",
                    "file": rel,
                    "message": f"degenerate rgbemissiveuv {fields['rgbemissiveuv']}",
                })

    # 5. If an emission receipt exists (inside folder or sibling <mod>.emit.json), surface dropped source_only blends
    receipt_paths = sorted(mod_root.glob("*receipt*.json")) + sorted(mod_root.glob("*.emit.json"))
    sibling_emit = mod_root.with_name(mod_root.name + ".emit.json")
    if sibling_emit.is_file():
        receipt_paths.append(sibling_emit)
    for rec_path in receipt_paths:
        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        members = rec.get("members")
        for row in [rec, *(members.values() if isinstance(members, dict) else ())]:
            # An Eternal emission lists the material names. Other receipts
            # store layer accounting in a nested materials object.
            materials = row.get("materials")
            nested = materials if isinstance(materials, dict) else {}
            baked = row.get("baked_detail_layers") or nested.get("baked_detail_layers") or {}
            for mat_name, info in baked.items():
                dropped = info.get("source_only") or []
                if dropped:
                    warnings.append({
                        "kind": "material.dropped_detail_layers",
                        "material": mat_name,
                        "count": len(dropped),
                        "layers": dropped,
                    })

    return {
        "ok": len(findings) == 0,
        "materials_checked": len(mat_files),
        "findings": findings,
        "warnings": warnings,
    }
