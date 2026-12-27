"""Sections 5 and 6: weapon, projectile and gore decls, field by field; and the wound-layer analysis."""

from __future__ import annotations

import re
from collections import Counter

from mounts.doom_eternal.eternal.audit.core import diff_flat, flat, tree
from mounts.doom_eternal.eternal.audit.fx import resolve

HOT = re.compile(r"tag|fx|model|mtr|material|offset|speed|velocity|muzzle|launch|attach|start|origin|particle|sound|"
                 r"wound|zone|mesh|hide|show|surface|trail|impact|explosion|projectile|damage|ammo|gore|gib|chunk",
                 re.I)
REF_KEYS = [
    (re.compile(r"(FX|Fx|fx)$|^fx$"), "fx"),
    (re.compile(r"declPrt$|[Pp]article$"), "particle"),
    (re.compile(r"[Mm]odel$|^model$|[Mm]esh$"), "model"),
    (re.compile(r"Mtr$|[Mm]aterial$"), "material"),
    (re.compile(r"^snd|[Ss]ound(Event)?$"), "sound"),
    (re.compile(r"[Dd]amage(Decl)?$"), "damage"),
    (re.compile(r"[Aa]mmoDecl$|^ammo$"), "ammo"),
    (re.compile(r"[Pp]rojectile(Decl)?$"), "projectile"),
    (re.compile(r"[Ii]mpactEffect(Table)?$"), "projectileimpacteffect"),
    (re.compile(r"MD6$|md6$"), "md6def"),
    (re.compile(r"[Ee]ntity[Dd]ef$"), "entitydef"),
]


def _check_ref(kind: str, v: str, mod, stock) -> dict:
    if kind == "md6def":
        ok_mod = mod.has("md6def", re.sub(r"^md6def/", "", v)) or mod.has("md6def", v)
        return {"kind": kind, "name": v, "where": "mod" if ok_mod else "stock" if stock.has(re.sub(r"^md6def/", "", v)) else "missing"}
    if kind in ("fx", "particle", "material", "sound", "model"):
        return resolve(kind, v, mod, stock)
    in_mod = mod.has(kind, v)
    stock_kind = "entityDef" if kind == "entitydef" else kind
    return {"kind": kind, "name": v, "where": "mod" if in_mod else "stock" if stock.has(v, stock_kind) else "missing"}


def audit_family(src, mod, stock, types, section: str) -> dict:
    rows = []
    for t in types:
        for rel in src.decls(t):
            s_text = src.text(t, rel) or ""
            found = mod.find(t, rel)
            row = {"section": section, "id": f"{t}/{rel}", "decl_type": t, "scope": src.scope(t, rel), "notes": [],
                   "emitted_ref": f"{found[0]}/{found[1]}" if found else None}
            if not found:
                row["status"] = "dropped"
                row["notes"].append("no emitted decl of this name")
                rows.append(row)
                continue
            sf, ef = flat(tree(s_text)), flat(tree(mod.text_of(*found) or ""))
            # units: the emitter converts lengths and times; a converted value is not a change
            d = diff_flat(sf, ef, mod.norm)
            hot = lambda ks: [k for k in ks if HOT.search(k)]
            row.update({"fields_changed": [(k, a, b) for k, a, b in d["changed"]],
                        "fields_dropped": [k for k, _ in d["dropped"]], "fields_added": [k for k, _ in d["added"]],
                        "fields_converted": len(d["converted"]), "fields_same": len(d["same"]),
                        "hot_changed": hot([k for k, _, _ in d["changed"]]),
                        "hot_dropped": hot([k for k, _ in d["dropped"]]),
                        "hot_added": hot([k for k, _ in d["added"]])})
            row["status"] = "changed" if (d["changed"] or d["dropped"] or d["added"]) else "same"
            refs = []
            for k, v in ef.items():
                if not v or " " in v or re.match(r"^-?[\d.]+$", v) or v in ("true", "false"):
                    continue
                leaf = k.rsplit(".", 1)[-1]
                for rx, kind in REF_KEYS:
                    if rx.search(leaf) and "/" in v:
                        refs.append(_check_ref(kind, v, mod, stock) | {"field": k})
                        break
            row["emitted_refs"] = refs
            row["emitted_refs_missing"] = [r for r in refs if r["where"] == "missing"]
            rows.append(row)
    return {"rows": rows}


# ------------------------------------------------------------------ wound layer
def _keys(text: str) -> dict[str, str]:
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"\s*(\w+)\s+(.*?)\s*$", line)
        if m and m.group(1) not in ("{", "}"):
            out[m.group(1)] = m.group(2).strip('"')
    return out


def wound_analysis(src_md6def: str, emit_md6def: str | None, mod, stock, src_mesh_strings: dict, emit_mesh_strings: dict,
                   kits) -> dict:
    """What would draw a wound layer on an undamaged body, from the emitted material, mesh and md6def."""
    stock_keys: Counter = Counter()
    stock_programs: Counter = Counter()
    n = 0
    for row in stock.index.rows if hasattr(stock, "index") else []:
        if row.type == "material" and "wound" in row.name.lower() and "hud" not in row.name:
            n += 1
            k = _keys(stock.index.read(row.name).decode("latin-1"))
            stock_keys.update(k.keys())
            for p in ("ambientprogram", "shadowprogram", "zprepassprogram"):
                if p in k:
                    stock_programs[f"{p}={k[p]}"] += 1
    emitted = []
    for ref in mod.refs("material"):
        if "wound" in ref.lower():
            k = _keys(mod.text_of("material", ref))
            extra = sorted(set(k) - set(stock_keys)) if stock_keys else []
            emitted.append({"material": ref, "ambientprogram": k.get("ambientprogram"), "zprepassprogram": k.get("zprepassprogram"),
                            "shadowprogram": k.get("shadowprogram"), "usewoundclip": k.get("usewoundclip"),
                            "bloommask": k.get("bloommask"), "bloommaskscale": k.get("bloommaskscale"),
                            "bloomcolor": k.get("bloomcolor"), "keys_no_stock_wound_material_has": extra,
                            "programs_outside_stock": [f"{p}={k[p]}" for p in ("ambientprogram", "shadowprogram", "zprepassprogram")
                                                       if p in k and f"{p}={k[p]}" not in stock_programs]})
    return {"stock_wound_materials_read": n, "stock_wound_program_counts": dict(stock_programs),
            "emitted_wound_materials": emitted,
            "mesh_surface_materials_source": src_mesh_strings, "mesh_surface_materials_emitted": emit_mesh_strings,
            "meshkits": kits}


def mesh_materials(data: bytes | None) -> list[str]:
    if not data:
        return []
    return sorted({m.decode() for m in re.findall(rb"(?:mods/[\w]+/)?models/[\w/\-]+", data) if m})


def meshkits(md6def_text: str | None) -> dict[str, list[str]]:
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
    if not md6def_text:
        return {}
    root = parse_text(md6def_text)
    mk = root.find("meshKits")
    out = {}
    for kit in (mk.children if mk else []):
        out[kit.head[0]] = [unq(c.head[0]) for c in kit.children]
    return out
