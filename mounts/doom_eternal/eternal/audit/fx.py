"""Sections 2 and 3: fx decl items and particle decls, source against emitted, with existence checks."""

from __future__ import annotations

import re
from collections import Counter

from mounts.doom_eternal.eternal.audit.core import child, diff_flat, flat, items, list_values, tree, unq

REF_KINDS = [  # (leaf key regex, kind)
    (re.compile(r"declPrt$|^particle$"), "particle"),
    (re.compile(r"staticModel$|Model$|^model$"), "model"),
    (re.compile(r"(^|\.)(ribbon|declRibbon|ribbon2|declRibbon2)$"), "ribbon"),
    (re.compile(r"Mtr$|(^|\.)material$"), "material"),
    (re.compile(r"(^|\.)(sound|stopSound|startSoundEvent|stopSoundEvent)$"), "sound"),
    (re.compile(r"declRenderParm$"), "renderparm"),
]
FX_RENAMES = {"delayMin": "delay.x", "delayMax": "delay.y",
              # 2016's stopSound is a bool, not Eternal's stop event (doomforge.eternal.rules.sound_loops): no rename
              "soundParms.startSoundEvent": "soundParms.sound"}
_LIST_PREFIXES = ("startCondition", "stopCondition", "tagNames")
FX_NOISE = {"decalParms.skipAlbedoTextureRead"}      # editor flag on every Eternal item; 2016 has no such field
VARIANT = re.compile(r"darklord|_icy$|/icy")


def fx_items(text: str) -> list[dict]:
    root = tree(text)
    out = []
    for it in items(child(root, "edit", "editEvents")):
        f = flat(it)
        refs = []
        for k, v in f.items():
            if not v or k.startswith(_LIST_PREFIXES) or v in ("true", "false"):
                continue
            leaf = k.rsplit(".", 1)[-1]
            parent = k.rsplit(".", 1)[0] if "." in k else ""
            for rx, kind in REF_KINDS:
                if rx.search(leaf) or (kind == "ribbon" and parent.startswith(("ribbonParms", "ribbon2Parms"))
                                       and "/" in v and not re.match(r"^-?[\d.]+$", v)):
                    if "/" in v or kind in ("sound", "renderparm", "ribbon", "particle"):
                        refs.append((kind, v, k))
                    break
        out.append({"name": f.get("name", it.key), "group": f.get("group", ""), "type": f.get("type", ""),
                    "tags": list_values(it.child("tagNames")), "start": list_values(it.child("startCondition")),
                    "stop": list_values(it.child("stopCondition")), "flat": f, "refs": refs, "key": it.key})
    return out


def resolve(kind: str, name: str, mod, stock) -> dict:
    """Where a named thing lives: the mod, stock 2016, or nowhere."""
    if kind == "model":
        in_mod, in_stock = mod.has_model(name), stock.has(name) or stock.has(re.sub(r"\.lwo$", "", name))
    elif kind == "renderparm":
        in_mod, in_stock = mod.has("renderparm", name), stock.has(name, "renderParm")
    elif kind == "ribbon":
        in_mod, in_stock = mod.has("ribbon", name), stock.has(name)
    else:
        in_mod, in_stock = mod.has(kind, name), stock.has(name, kind if kind != "sound" else None)
    return {"kind": kind, "name": name, "where": "mod" if in_mod else "stock" if in_stock else "missing"}


MATERIAL_IMG = re.compile(r'^\s*(\w*map\w*|\w*texture\w*)\s+"?([^\s"{]+)"?', re.I | re.M)


def material_images(text: str | None) -> list[str]:
    if not text:
        return []
    out = []
    for _k, v in MATERIAL_IMG.findall(text):
        if v.startswith("_") or v in ("{", "}", "borderClamp", "clamp", "zeroclamp", "clampToBorder", "linear", "nearest"):
            continue
        out.append(v)
    return out


def source_material_images(text: str | None) -> list[str]:
    return re.findall(r'filePath = "([^"]+)"', text or "")


def material_report(name: str, mod, stock, src=None) -> dict:
    """Emitted material: where it is, its images and where each image is."""
    if not name:
        return {"name": name, "where": "none", "images": []}
    if mod.has("material", name):
        where, text = "mod", mod.text_of("material", name) if mod.has("material", name) else None
        if text is None:
            from mounts.doom_eternal.eternal.audit.core import TYPE_MAP  # noqa: F401
            text = mod.text_of("material", name)
    elif stock.has(name, "material"):
        where, text = "stock", stock.read_text(name, "material")
    else:
        return {"name": name, "where": "missing", "images": []}
    imgs = []
    for v in material_images(text):
        w = "mod" if mod.has_image(v) else "stock" if stock.has_image(v) else "missing"
        imgs.append({"image": v, "where": w})
    return {"name": name, "where": where, "images": imgs}


def _tag_check(tag: str, index, vocab: dict) -> dict:
    """``index``: tag -> the emitted md6defs that define it (a set of names also works)."""
    where = index.get(tag) if isinstance(index, dict) else ({"_info"} if tag in index else None)
    return {"kind": "tag", "name": tag, "where": ("emitted md6def: " + ", ".join(sorted(where))) if where else "missing",
            "tag_used_by_stock_fx": tag in vocab.get("fx_tags", {}),
            "tag_defined_by_stock_md6defs": tag in vocab.get("md6_tags", {})}


def audit_fx(src, mod, stock, emitted_info_tags: set[str], src_events: dict, emit_events: dict) -> dict:
    vocab = stock.vocab()
    v_types, v_start, v_stop = set(vocab["fx_types"]), set(vocab["start_conditions"]), set(vocab["stop_conditions"])
    rows = []
    # A wound can carry its source event onto the FX declaration of the body that raises it.
    emitted_all = {ref: fx_items(mod.text_of("fx", ref) or "") for ref in mod.refs("fx")}
    claimed: set[tuple[str, str]] = set()
    for rel in src.decls("fx"):
        s_items = fx_items(src.text("fx", rel) or "")
        found = mod.find("fx", rel)
        e_items = fx_items(mod.text_of(*[found[0], found[1]]) or "") if found else []
        used = set()
        for si in s_items:
            ei = None
            moved_to = None
            for j, e in enumerate(e_items):
                if j not in used and e["name"] == si["name"]:
                    ei = e
                    used.add(j)
                    break
            if ei is None:
                homes = [(ref, e) for ref, es in emitted_all.items() if not (found and ref == found[1])
                         for e in es if e["name"] == si["name"] and (ref, e["name"]) not in claimed]
                if len(homes) == 1 and homes[0][1]["type"] == si["type"]:
                    moved_to, ei = homes[0]
                    claimed.add((moved_to, ei["name"]))
            row = {"section": "fx", "id": f"{rel}:{si['name']}", "decl": rel, "scope": src.scope("fx", rel),
                   "source": {k: si[k] for k in ("name", "group", "type", "tags", "start", "stop")} |
                             {"refs": [f"{k}:{v}" for k, v, _ in si["refs"]]},
                   "emitted": None, "notes": [], "emitted_checks": [], "flags": []}
            if VARIANT.search(rel):
                row["notes"].append("variant skin decl; the recipe does not emit it")
            if moved_to:
                row["notes"].append(f"the item moved to fx {moved_to} (the converter starts it on the demon)")
            row["source_flags"] = []
            if si["type"] not in v_types and si["type"]:
                row["source_flags"].append(f"type {si['type']} is not used by any stock 2016 fx decl")
            bad = [c for c in si["start"] if c not in v_start]
            if bad:
                row["source_flags"].append(f"start conditions never used by stock 2016: {bad}")
            if ei is None:
                row["status"] = "dropped"
                row["notes"].append("fx decl not emitted" if not found else "item absent from the emitted fx decl")
                rows.append(row)
                continue
            sf = {k: v for k, v in si["flat"].items() if not k.startswith(_LIST_PREFIXES) and k != "name"}
            ef = {k: v for k, v in ei["flat"].items() if not k.startswith(_LIST_PREFIXES) and k != "name"}
            renames = dict(FX_RENAMES)
            for k in list(sf):
                if k.startswith("ribbon2Parms."):
                    renames[k] = "ribbonParms." + k[len("ribbon2Parms."):]
            d = diff_flat(sf, ef, mod.norm, renames)
            ct = []
            if si["type"] != ei["type"] and not (si["type"] == "FX_RIBBON_2" and ei["type"] == "FX_RIBBON"):
                ct.append(("type", si["type"], ei["type"]))
            if set(si["tags"]) != set(ei["tags"]):
                ct.append(("tagNames", si["tags"], ei["tags"]))
            if set(si["start"]) != set(ei["start"]):
                ct.append(("startCondition", si["start"], ei["start"]))
            if set(si["stop"]) != set(ei["stop"]):
                ct.append(("stopCondition", si["stop"], ei["stop"]))
            changed = d["changed"] + ct
            dropped = [(k, v) for k, v in d["dropped"] if k not in FX_NOISE]
            row["emitted"] = {k: ei[k] for k in ("name", "group", "type", "tags", "start", "stop")} | {
                "refs": [f"{k}:{v}" for k, v, _ in ei["refs"]]}
            row["fields_changed"] = [(k, a, b) for k, a, b in changed]
            row["fields_dropped"] = [k for k, _ in dropped]
            row["fields_added"] = [k for k, _ in d["added"]]
            row["fields_converted"] = d["converted"]
            row["status"] = "changed" if (changed or dropped) else "same"
            # existence of everything the emitted item names
            for kind, v, k in ei["refs"]:
                row["emitted_checks"].append(resolve(kind, v, mod, stock) | {"field": k})
            for t in ei["tags"]:
                row["emitted_checks"].append(_tag_check(t, emitted_info_tags, vocab))
            if ei["type"] not in v_types:
                row["flags"].append(f"emitted type {ei['type']} outside stock 2016 vocabulary")
            for c in ei["start"]:
                if c not in v_start:
                    row["flags"].append(f"emitted start condition {c} outside stock 2016 vocabulary")
            for c in ei["stop"]:
                if c not in v_stop:
                    row["flags"].append(f"emitted stop condition {c} outside stock 2016 vocabulary")
            rows.append(row)
        for j, e in enumerate(e_items):
            if j in used or (found and (found[1], e["name"]) in claimed):
                continue
            rows.append({"section": "fx", "id": f"{rel}:{e['name']}", "decl": rel, "scope": src.scope("fx", rel),
                         "source": None, "emitted": {k: e[k] for k in ("name", "group", "type", "tags", "start", "stop")},
                         "status": "added", "notes": ["item exists only in the emitted fx decl"],
                         "emitted_checks": [resolve(k, v, mod, stock) | {"field": f} for k, v, f in e["refs"]] +
                                           [_tag_check(t, emitted_info_tags, vocab) for t in e["tags"]], "flags": []})
    # an added row for an item some other source decl's row claimed as moved is not an addition
    def _is_claimed(r):
        f = mod.find("fx", r["decl"])
        name = r["id"].rsplit(":", 1)[-1]
        return r["status"] == "added" and f is not None and (f[1], name) in claimed
    rows = [r for r in rows if not _is_claimed(r)]
    # which fx conditions do the anim events raise, and who listens
    links = {}
    def raised(evs):
        c = Counter()
        for clip, es in evs.items():
            for e in es:
                for k, v in e["args"]:
                    if k == "fxCondition_t" and not e.get("disabled"):
                        c[(v, e["name"])] += 1
        return c
    rs, re_ = raised(src_events), raised(emit_events)
    listeners_src, listeners_emit = {}, {}
    for r in rows:
        if r["source"]:
            for c in r["source"]["start"]:
                listeners_src.setdefault(c, []).append(r["id"])
        if r["emitted"]:
            for c in r["emitted"]["start"]:
                listeners_emit.setdefault(c, []).append(r["id"])
    for cond in sorted({k[0] for k in rs} | {k[0] for k in re_}):
        links[cond] = {"events_source": sum(v for k, v in rs.items() if k[0] == cond),
                       "events_emitted": sum(v for k, v in re_.items() if k[0] == cond),
                       "in_stock_vocab": cond in v_start,
                       "source_listeners": listeners_src.get(cond, []), "emitted_listeners": listeners_emit.get(cond, [])}
    return {"rows": rows, "condition_links": links,
            "stock_fx_types": sorted(v_types), "stock_start_conditions": sorted(v_start)}


# ------------------------------------------------------------------ particles
def stages(text: str) -> list[dict]:
    root = tree(text)
    out = []
    for i, st in enumerate(items(child(root, "edit", "stages"))):
        f = flat(st)
        mat = f.get("systemProperties.material") or f.get("systemPropertiesNEW.material") or ""
        out.append({"i": i, "name": f.get("stageName", f"#{i}"), "flat": f, "material": mat,
                    "new": f.get("newSystem") == "true",
                    "static_data": any(k.startswith("systemProperties.staticData") for k in f),
                    "model_like": {k: v for k, v in f.items() if re.search(r"mesh|model|ribbon|trail|staticData", k, re.I)
                                   and v}})
    return out


_NOISE = re.compile(r"(^|\.)(editCalcType|rendering\..*|tableDecls\..*|tableDecls|stageIndex|num)$")


def _stage_rename(k: str) -> str:
    k = re.sub(r"\.fadeColor\.([rgba])$", lambda m: ".fadeColor." + {"r": "x", "g": "y", "b": "z", "a": "w"}[m.group(1)], k)
    return k


def audit_particles(src, mod, stock, fx_rows: list[dict]) -> dict:
    named_by = {}
    for r in fx_rows:
        for c in r.get("emitted_checks", []):
            if c["kind"] == "particle":
                named_by.setdefault(mod.norm(c["name"]), []).append(r["id"])
    rows, agg_dropped, agg_noise = [], Counter(), Counter()
    for rel in src.decls("particle"):
        s_stages = stages(src.text("particle", rel) or "")
        found = mod.find("particle", rel)
        e_stages = stages(mod.text_of(found[0], found[1]) or "") if found else []
        row = {"section": "particles", "id": rel, "scope": src.scope("particle", rel),
               "emitted_ref": found[1] if found else None, "named_by_emitted_fx": named_by.get(rel, []),
               "stages": [], "notes": []}
        if not found:
            row["status"] = "dropped"
            row["notes"].append("particle decl not emitted")
            row["source_stages"] = [s["name"] for s in s_stages]
            rows.append(row)
            continue
        real_loss = 0
        e_by_name: dict[str, list[dict]] = {}
        for e in e_stages:
            e_by_name.setdefault(e["name"], []).append(e)
        by_index = len(s_stages) == len(e_stages)
        for s in s_stages:
            e = e_stages[s["i"]] if by_index else (e_by_name.get(s["name"]) or [None]).pop(0)
            st = {"name": s["name"], "new_system": s["new"], "src_material": s["material"], "static_data": s["static_data"],
                  "model_like_fields": s["model_like"]}
            if e is None:
                st["status"] = "dropped"
                real_loss += 1
                row["stages"].append(st)
                continue
            sf = {k: v for k, v in s["flat"].items() if not k.startswith(("newSystem",))}
            ef = e["flat"]
            renames = {k: _stage_rename(k) for k in sf if _stage_rename(k) != k}
            d = diff_flat(sf, ef, mod.norm, renames)
            noise = [k for k, _ in d["dropped"] if _NOISE.search(k)]
            conv_rename = [k for k, _ in d["dropped"] if k.startswith("colorAttributes.color.") or
                           k.startswith("systemPropertiesNEW") or k.startswith(("sizeNEW", "colorNEW", "velocity", "offsetNEW"))]
            lost = [(k, v) for k, v in d["dropped"] if not _NOISE.search(k) and not k.startswith("colorAttributes.color.")]
            st.update({"emit_material": e["material"], "status": "changed" if (lost or s["new"] or
                                                                              (mod.norm(e["material"]) != s["material"] and s["material"])) else "same",
                       "dropped_fields": [k for k, _ in lost], "editor_fields_dropped": len(noise),
                       "values_changed": [(k, a, b) for k, a, b in d["changed"]][:20],
                       "material_check": material_report(e["material"], mod, stock),
                       "src_material_images": source_material_images(src.text("material2", s["material"]))})
            if s["static_data"]:
                st["notes"] = ["Eternal particle-model attach (staticData) dropped"]
            for k, _ in lost:
                agg_dropped[re.sub(r"item\[\d+\]", "item[]", k)] += 1
            for k in noise:
                agg_noise[re.sub(r"item\[\d+\]", "item[]", k.rsplit(".", 1)[-1])] += 1
            if st["status"] != "same":
                real_loss += 1
            row["stages"].append(st)
        extra = [e["name"] for e in e_stages if e["name"] not in {s["name"] for s in s_stages}] if not by_index else []
        row["emitted_only_stages"] = extra
        row["status"] = "changed" if real_loss else "same"
        rows.append(row)
    return {"rows": rows, "dropped_field_counts": dict(agg_dropped.most_common(60)),
            "editor_field_counts": dict(agg_noise.most_common(20))}


def _ribbon_fields(text: str | None) -> dict:
    f = flat(tree(text or ""))
    return {k: v for k, v in f.items() if re.search(r"material|mtr|width|texture|segment|lifespan|duration|tag", k, re.I)}


# ------------------------------------------------------------------ the blade, end to end
def trace_tag(tag: str, src, mod, stock, fx_rows, particle_rows, tag_rows, condition_links, model_strings) -> dict:
    """Everything the Eternal demon draws on ``tag`` and what the emitted mod draws there."""
    trow = next((r for r in tag_rows if r["id"] == tag), None)
    out = {"tag": tag, "tag_row": {k: trow.get(k) for k in ("source", "emitted", "status", "bind_pose_distance_in",
                                                           "bind_pose_position_source_in", "bind_pose_position_emitted_in")}
           if trow else None, "items": []}
    p_by = {r["id"]: r for r in particle_rows}
    for r in fx_rows:
        s, e = r["source"], r["emitted"]
        if not ((s and tag in s["tags"]) or (e and tag in e["tags"])):
            continue
        entry = {"item": r["id"], "status": r["status"], "source": s, "emitted": e, "notes": r["notes"],
                 "emitted_checks": r["emitted_checks"], "draws_in_source": [], "draws_in_emitted": []}
        for ref in (s or {}).get("refs", []):
            kind, _, name = ref.partition(":")
            if kind == "particle" and name in p_by:
                pr = p_by[name]
                entry["draws_in_source"].append({"particle": name, "stages": [
                    {"stage": st["name"], "material": st["src_material"],
                     "images": st.get("src_material_images", [])} for st in pr["stages"]]})
            elif kind == "model":
                entry["draws_in_source"].append({"model": name, "model_file_strings": model_strings.get(name, [])})
            elif kind == "ribbon":
                entry["draws_in_source"].append({"ribbon": name, "decl_fields": _ribbon_fields(src.text("ribbon2", name))})
            else:
                entry["draws_in_source"].append({kind: name})
        for ref in (e or {}).get("refs", []):
            kind, _, name = ref.partition(":")
            if kind == "particle":
                pr = p_by.get(mod.norm(name))
                if pr:
                    entry["draws_in_emitted"].append({"particle": name, "stages": [
                        {"stage": st["name"], "material": st.get("emit_material"),
                         "material_where": (st.get("material_check") or {}).get("where"),
                         "images": (st.get("material_check") or {}).get("images", [])} for st in pr["stages"]]})
            elif kind == "ribbon":
                ftxt = mod.text_of("ribbon", name)
                fl = _ribbon_fields(ftxt)
                mat = fl.get("material") or fl.get("ribbonParms.material") or next(
                    (v for k, v in fl.items() if k.endswith("material")), "")
                entry["draws_in_emitted"].append({"ribbon": name, "decl_fields": fl,
                                                  "material_check": material_report(mod.norm(mat) if False else mat, mod, stock)})
            else:
                entry["draws_in_emitted"].append({kind: name})
        out["items"].append(entry)
    conds = sorted({c for it in out["items"] for c in ((it["source"] or {}).get("start", []) +
                                                       (it["emitted"] or {}).get("start", []))})
    out["conditions"] = {c: condition_links.get(c) for c in conds}
    return out
