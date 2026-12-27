"""Offline FX, particle, and md6def tag/reference fidelity audit for any emitted mod."""

from __future__ import annotations

from functools import cache
from pathlib import Path
import re
import struct

from .readers import declarations
from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.modfolder.authoring import EngineView
from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC, STOCK_MAX_PARTICLE_VERTICES

_TAG_DEF_RE = re.compile(r'^\s*tag\s+"([^"]+)"', re.MULTILINE)
_FX_TAG_RE = re.compile(r'tagName\s*=\s*"([^"]+)"')
_FX_PARTICLE_RE = re.compile(r'\b(?:declPrt|particleDecl)\s*=\s*"([^"]+)"')
_STATIC_DATA_RE = re.compile(r'\bstaticData\s*=\s*"([^"]+)"')
_FX_MATERIAL_RE = re.compile(r'\b(?:material|decalMtr|lightMtr)(?:\s*=)?\s*"([^"]+)"')
_STAGE_FADE_IN_RE = re.compile(r'\bfadeInFraction\s*=\s*([-+0-9.eE]+)')
_STAGE_FADE_OUT_RE = re.compile(r'\bfadeOutFraction\s*=\s*([-+0-9.eE]+)')
_ZERO_COLOR_RE = re.compile(r'color\s*=\s*\{\s*x\s*=\s*0(?:\.0*)?\s*;\s*y\s*=\s*0(?:\.0*)?\s*;\s*z\s*=\s*0(?:\.0*)?\s*;\s*w\s*=\s*0(?:\.0*)?\s*;')
_EMPTY_EVENT_ARG_RE = re.compile(r'^\s+([A-Za-z_][A-Za-z0-9_:]*)[ \t]+$', re.MULTILINE)
_NULL_TAG_PARENT_RE = re.compile(r'^\s*parent\s+"(?:\(null\)|)"', re.MULTILINE | re.IGNORECASE)


def _audit_md6defs(mod_root: Path, findings: list[dict]) -> set[str]:
    tags: set[str] = set()
    for base in (mod_root / "decls/md6def", mod_root / "md6def", mod_root / "meshes"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            rel = str(p.relative_to(mod_root)).replace("\\", "/")
            txt = p.read_text(encoding="utf-8", errors="replace")
            tags.update(_TAG_DEF_RE.findall(txt))
            if p.name.endswith(".md6.decl") or base.name == "md6def":
                for m in _EMPTY_EVENT_ARG_RE.finditer(txt):
                    tok = m.group(1)
                    if tok not in ("{", "}"):
                        line_no = txt.count("\n", 0, m.start()) + 1
                        findings.append({
                            "kind": "md6def.empty_event_arg",
                            "file": rel,
                            "line": line_no,
                            "token": tok,
                            "message": f"md6Def line {line_no} has empty argument value after '{tok}' (DOOM 2016 idLexer will swallow '}}')",
                        })
                for m in _NULL_TAG_PARENT_RE.finditer(txt):
                    line_no = txt.count("\n", 0, m.start()) + 1
                    findings.append({
                        "kind": "md6def.null_tag_parent",
                        "file": rel,
                        "line": line_no,
                        "message": f"md6Def line {line_no} has null/empty tag parent (idTagInfo::FindJoint warns at boot; rewrite to 'origin')",
                    })
    for base in (mod_root / "decls/aimovementgraph", mod_root / "aimovementgraph"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            rel = str(p.relative_to(mod_root)).replace("\\", "/")
            txt = p.read_text(encoding="utf-8", errors="replace")
            if "subGraph" not in txt:
                findings.append({
                    "kind": "aimovementgraph.empty_subgraphs",
                    "file": rel,
                    "message": "aiMovementGraph has zero subGraph blocks (DOOM 2016 crashes reading subGraph[0]+0x30 on spawn)",
                })
    return tags


def _mod_decl_exists(mod_root: Path, decl_type: str, ref: str) -> bool:
    folder = {"particle": "particles", "material": "materials"}[decl_type]
    if ref.startswith((folder + "/", "decls/" + decl_type + "/")):
        return (mod_root / (ref + ".decl")).is_file()
    if ref.startswith("mods/"):
        tail = ref.split("/", 2)[-1] + ".decl"
        return any((mod_root / base / tail).is_file()
                   for base in (folder, decl_type, "decls/" + decl_type, ""))
    return True


def _weapon_tags(root: Path):
    """Resolve each owned weapon FX action against that view's MD6 _info prop."""
    if not (root / "mod.json").is_file():
        return []
    if not any((root / folder).is_dir() for folder in
               ("decls/weapon", "native/generated/decls/weapon", "editor/native/generated/decls/weapon",
                "assets/generated/decls/weapon")):
        return []
    view = EngineView(root)
    prefix = "generated/decls/"
    problems = []

    @cache
    def model_tags(name, ancestors=()):
        text = view.text(f"{prefix}md6def/{name}.decl")
        if text is None:
            return set(), False  # Another bundle or the stock model owns these tags.
        model = parse_text(text)
        props = model.find("props")
        group = props.find("prop", "_info") if props else None
        tags = {row.name for row in group.all("tag")} if group else set()
        init = model.find("init")
        parent = init.find("inherit") if init else None
        if parent and parent.name and parent.name not in (*ancestors, name):
            inherited, complete = model_tags(parent.name, (*ancestors, name))
            return tags | inherited, complete
        return tags, True

    @cache
    def actions(name):
        text = view.text(f"{prefix}fx/{name}.decl")
        if text is None:
            return []
        events = decltext.parse(text).find("edit", "editEvents")
        out = []
        for event in events.children if events else []:
            names = event.get("tagNames")
            start = event.get("startCondition")
            fires = any(decltext.unquote(c.value) == "FX_WEAPON_START_FIRE" for c in (start.children if start else []))
            for tag in names.children if names else []:
                if tag.key.startswith("item["):
                    out.append((event.key, decltext.unquote(tag.value), fires))
        return out

    for request in sorted(p for p in view.requests() if p.startswith(prefix + "weapon/") and p.endswith(".decl")):
        edit = decltext.parse(view.text(request)).find("edit")
        if not edit:
            continue
        for fx_field, model_field in (("weaponFX", "handsModelMD6"), ("thirdPersonWeaponFX", "thirdPersonMD6")):
            fx, model = (decltext.unquote(edit.scalar(field)) for field in (fx_field, model_field))
            if not fx or not model:
                continue
            tags, complete = model_tags(model)
            if complete:
                rows = actions(fx)
                if fx_field == "weaponFX" and any(fires for _, _, fires in rows):
                    # The active attack indexes a closed native table. FX tag names can be arbitrary.
                    if not any(re.fullmatch(r"muzzle(?:_(?:left[23]?|right[23]?|alt_(?:left|right)|burst_[1-6]|123_[1-3]))?", t)
                               for t in tags):
                        problems.append({"kind": "weapon_fx.missing_native_muzzle", "file": request, "ref": model,
                                         "message": f"{model} fires with no native attack muzzle in its _info prop"})
                for item, tag, _ in rows:
                    if tag not in tags:
                        problems.append({"kind": "weapon_fx.missing_owner_tag", "file": request, "ref": fx,
                                         "tag": tag, "message": f"{fx_field} {item} needs _info tag {tag!r} on {model}"})
    return problems


def audit_fx(mod_root: Path) -> dict:
    """Verify FX decl references, particle stages, material references, and tag availability."""
    mod_root = Path(mod_root)
    findings: list[dict] = _weapon_tags(mod_root)
    warnings: list[dict] = []

    fx_files = []
    for base in (mod_root / "effects", mod_root / "decls/fx", mod_root / "fx"):
        if base.is_dir():
            fx_files.extend(sorted(base.rglob("*.decl")))

    particle_files = []
    for base in (mod_root / "decls/particle", mod_root / "particles", mod_root / "particle"):
        if base.is_dir():
            particle_files.extend(sorted(base.rglob("*.decl")))

    known_tags = _audit_md6defs(mod_root, findings)

    for fp, txt in declarations(fx_files):
        rel = str(fp.relative_to(mod_root)).replace("\\", "/")
        for pref in _FX_PARTICLE_RE.findall(txt):
            if not _mod_decl_exists(mod_root, "particle", pref):
                findings.append({
                    "kind": "fx.missing_particle",
                    "file": rel,
                    "ref": pref,
                    "message": f"FX references missing mod particle decl {pref}",
                })
        for mref in _FX_MATERIAL_RE.findall(txt):
            if not _mod_decl_exists(mod_root, "material", mref):
                findings.append({
                    "kind": "fx.missing_material",
                    "file": rel,
                    "ref": mref,
                    "message": f"FX references missing mod material decl {mref}",
                })
        if known_tags:
            fx_tags = set(_FX_TAG_RE.findall(txt))
            if "tagNames" in txt:
                try:
                    events = decltext.parse(txt).find("edit", "editEvents")
                    for ev in events.children if events else []:
                        names = ev.get("tagNames")
                        for item in names.children if names else []:
                            if item.key.startswith("item["):
                                t = decltext.unquote(item.value)
                                if t:
                                    fx_tags.add(t)
                except Exception:
                    pass
            for tag in sorted(fx_tags):
                if tag and tag not in known_tags and tag != "origin":
                    warnings.append({
                        "kind": "fx.unverified_tag",
                        "file": rel,
                        "tag": tag,
                    })

    checked_meshes = {}
    for pp, txt in declarations(particle_files):
        rel = str(pp.relative_to(mod_root)).replace("\\", "/")
        if not txt.strip():
            findings.append({"kind": "particle.empty", "file": rel, "message": "empty particle decl"})
            continue
        for ref in _STATIC_DATA_RE.findall(txt):
            path = Path(ref)
            if ref.startswith("mods/"):
                path = Path("meshes") / ref.split("/", 2)[-1]
            elif not ref.startswith("meshes/"):
                continue  # Stock particle geometry.
            path = path.with_suffix(".pmodel")
            if path not in checked_meshes:
                file = mod_root / path
                valid = False
                if ".." not in path.parts and file.is_file():
                    with file.open("rb") as stream:
                        header = stream.read(12)
                    if len(header) == 12 and header[:4] == PMODEL_MAGIC:
                        count, = struct.unpack_from(">i", header, 8)
                        valid = (0 < count <= STOCK_MAX_PARTICLE_VERTICES and count % 4 == 0 and
                                 file.stat().st_size == 12 + 48 * count)
                checked_meshes[path] = valid
            if not checked_meshes[path]:
                findings.append({"kind": "particle.static_model", "file": rel, "ref": ref,
                                 "message": f"Missing or invalid particle mesh {path.as_posix()}"})
        for mref in _FX_MATERIAL_RE.findall(txt):
            if not _mod_decl_exists(mod_root, "material", mref):
                findings.append({
                    "kind": "particle.missing_material",
                    "file": rel,
                    "ref": mref,
                    "message": f"particle references missing mod material decl {mref}",
                })
        if _ZERO_COLOR_RE.search(txt):
            warnings.append({
                "kind": "particle.zero_rgba_stage",
                "file": rel,
                "message": "particle stage has fully zeroed RGBA color (0,0,0,0)",
            })
        fin = [float(x) for x in _STAGE_FADE_IN_RE.findall(txt)]
        fout = [float(x) for x in _STAGE_FADE_OUT_RE.findall(txt)]
        if fin and fout and len(fin) == len(fout):
            for a, b in zip(fin, fout):
                if a + b > 1.05:
                    warnings.append({
                        "kind": "particle.overlapping_fades",
                        "file": rel,
                        "message": f"fadeInFraction ({a}) + fadeOutFraction ({b}) > 1.0",
                    })

    return {
        "ok": len(findings) == 0,
        "fx_checked": len(fx_files),
        "particles_checked": len(particle_files),
        "static_meshes_checked": len(checked_meshes),
        "md6_tags_indexed": len(known_tags),
        "findings": findings,
        "warnings": warnings,
    }
