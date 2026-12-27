"""Orchestration: build the ledger for one demon and write ledger.json and ledger.md."""

from __future__ import annotations

import json
import re
import traceback
from collections import Counter
from pathlib import Path

from mounts.doom_eternal.eternal.audit import aim, decls, events, fx, fxtags, tags
from mounts.doom_eternal.eternal.audit.core import REPO, Mod, Source, Stock, flat, tree

SECTIONS = ("events", "fx", "particles", "tags", "weapons", "gore", "aim")
AIM_EVENTS = {"ae_setOverrideFocusTagName", "ae_clearOverrideFocusTag", "ae_setAimFocusToEnemy",
              "ae_selectAimFocusPoint", "ae_setOverrideTrackingParms", "ae_clearOverrideTrackingParms"}
WEAPON_TYPES = ["weapon", "ammo", "projectile", "damage", "explosion", "impacteffect", "aicomponent_lasertargeter",
                "aicomponent_waveblast"]
GORE_TYPES = ["gorewounds", "gorecontainer", "destructible"]


def _doom_root(arg: str | None) -> str:
    if arg:
        return arg
    from mounts.sdk.local_paths import resolve_local_path
    for key in ("DOOM_INSTALL", "DOOM2016_INSTALL", "DOOM_ROOT"):
        try:
            return str(resolve_local_path(key))
        except Exception:
            continue
    raise RuntimeError("DOOM 2016 install not configured; set DOOM_INSTALL in env or .local/local-paths.md")


def parse_skel_names(data: bytes) -> list[str]:
    return list(tags.parse_skeleton(data, True)["names"])


def _printable(data: bytes | None) -> list[str]:
    return sorted({m.decode() for m in re.findall(rb"[\w/\-.]{6,}", data or b"")})


def _not_compared(section: str, ids: list[str], why: str) -> list[dict]:
    return [{"section": section, "id": i, "status": "not compared", "notes": [why]} for i in ids]


def counts(rows: list[dict]) -> dict[str, int]:
    return dict(Counter(r["status"] for r in rows))


def build(demon: str, mod_path: Path, out_dir: Path, doom_root: str | None = None, repo: Path = REPO,
          trace_tag: str = "fx_blade", source: Source | None = None, stock=None, mod: Mod | None = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = source or Source(demon, repo)
    mod = mod or Mod(mod_path, member=demon)
    stock = stock or Stock(_doom_root(doom_root), out_dir)
    ledger: dict = {"demon": demon, "mod": str(mod_path), "salt": mod.salt, "sections": {}, "errors": {}}

    md_type, md_rel = src.main_md6def()
    src_md = src.text(md_type, md_rel) or ""
    found = mod.find(md_type, md_rel)
    emit_md = mod.text_of(*found) if found else None
    s_events = events.parse_events(src_md)
    e_events = events.parse_events(emit_md) if emit_md else {}

    # ---- 1 events
    ev = None
    try:
        registry = None
        try:
            from mounts.doom_eternal.eternal.rules.animation.frame_commands import load_2016_schema
            registry = set(load_2016_schema())
        except Exception:
            pass
        emitted_clips = {mod.norm(name): name for name in e_events}

        def anim_present(clip: str) -> bool:
            # Test the actual clip referenced by the MD6, even if the pack
            # also has another actor's unscoped copy of the same source.
            name = emitted_clips.get(clip, re.sub(r"^md6/", f"md6/mods/{mod.salt}/", clip))
            f = "cooked/anim/" + name.removesuffix(".md6anim") + ".bmd6anim"
            return f in mod.files()
        ev = events.audit_events(src_md, emit_md, mod, stock, registry, anim_present)
        ledger["sections"]["events"] = {"rows": ev["rows"], "counts": counts(ev["rows"]),
                                        **{k: v for k, v in ev.items() if k != "rows"}}
    except Exception:
        ledger["errors"]["events"] = traceback.format_exc()
        rows = [r for clip, es in s_events.items() for r in _not_compared("events", [f"{clip}#{e['i']}" for e in es], "section failed")]
        ledger["sections"]["events"] = {"rows": rows, "counts": counts(rows)}

    # ---- 4a: tags (needed by fx for the _info tag check)
    e_tags = tags.parse_tags(emit_md) if emit_md else {}
    mesh = re.search(r'mesh\s+"([^"]+)"', src_md)
    e_mesh = re.search(r'mesh\s+"([^"]+)"', emit_md or "")
    s_skel = src.binary(mesh.group(1).replace(".md6mesh", ".md6skl")) if mesh else None
    e_skel = None
    if e_mesh:
        p = mod.view.path("generated/skeleton/" + e_mesh.group(1).replace(".md6mesh", ".bmd6skl"))
        e_skel = p.read_bytes() if p is not None and p.is_file() else None
    tg = None
    try:
        aim_ev = [r for r in (ev["rows"] if ev else []) if r["source"]["name"] in AIM_EVENTS]
        fk_rel = next(iter(src.decls("fkgraph")), None)
        stock_fk = any(r.type.lower() == "fkgraph" for r in getattr(stock, "index").rows) if hasattr(stock, "index") else None
        tg = tags.audit_tags(src_md, emit_md, s_skel, e_skel, list(src.all_decl_texts()), list(mod.all_decl_texts()),
                             src.text("fkgraph", fk_rel) if fk_rel else None, bool(mod.refs("fkgraph")), aim_ev, stock_fk)
        main_ref = md_rel
        for rel in src.decls("md6def"):
            if rel == main_ref:
                continue
            st = src.text("md6def", rel) or ""
            s_t = tags.parse_tags(st)
            f2 = mod.find("md6def", rel)
            if not s_t:
                continue
            if not f2:
                tg["tag_rows"].append({"section": "tags", "id": f"{rel.rsplit('/', 1)[-1]}: {len(s_t)} tags", "status": "dropped",
                                       "notes": ["the md6def is not emitted"], "source": {"md6def": rel}, "emitted": None})
                continue
            sub = tags.audit_tags(st, mod.text_of(*f2), None, None, [], [], None, False, [])
            for r in sub["tag_rows"]:
                r["id"] = f"{rel.rsplit('/', 1)[-1]}:{r['id']}"
                tg["tag_rows"].append(r)
        tg["rows"] = tg["tag_rows"] + tg["aim_rows"]
        ledger["sections"]["tags"] = {"rows": tg["rows"], "counts": counts(tg["tag_rows"]),
                                      "aim_counts": counts(tg["aim_rows"]),
                                      **{k: v for k, v in tg.items() if k not in ("rows",)}}
    except Exception:
        ledger["errors"]["tags"] = traceback.format_exc()
        rows = _not_compared("tags", list(tags.parse_tags(src_md)), "section failed")
        ledger["sections"]["tags"] = {"rows": rows, "counts": counts(rows)}

    # ---- 2 fx and 3 particles
    fxa = pa = None
    try:
        tag_index: dict[str, set[str]] = {}
        for ref in mod.refs("md6def"):
            for tname in tags.parse_tags(mod.text_of("md6def", ref) or ""):
                tag_index.setdefault(tname, set()).add(ref.rsplit("/", 1)[-1])
        fxa = fx.audit_fx(src, mod, stock, tag_index, s_events, e_events)
        ledger["sections"]["fx"] = {"rows": fxa["rows"], "counts": counts(fxa["rows"]),
                                    "condition_links": fxa["condition_links"],
                                    "stock_fx_types": fxa["stock_fx_types"],
                                    "stock_start_conditions": fxa["stock_start_conditions"]}
    except Exception:
        ledger["errors"]["fx"] = traceback.format_exc()
        rows = _not_compared("fx", [f"{r}:{i['name']}" for r in src.decls("fx") for i in fx.fx_items(src.text("fx", r) or "")], "section failed")
        ledger["sections"]["fx"] = {"rows": rows, "counts": counts(rows)}
    try:
        pa = fx.audit_particles(src, mod, stock, fxa["rows"] if fxa else [])
        ledger["sections"]["particles"] = {"rows": pa["rows"], "counts": counts(pa["rows"]),
                                           "dropped_field_counts": pa["dropped_field_counts"],
                                           "editor_field_counts": pa["editor_field_counts"]}
    except Exception:
        ledger["errors"]["particles"] = traceback.format_exc()
        rows = _not_compared("particles", src.decls("particle"), "section failed")
        ledger["sections"]["particles"] = {"rows": rows, "counts": counts(rows)}

    # ---- 7 aim graph (fkGraph, trackingparms, their bindings and the override names)
    try:
        from mounts.doom_eternal.eternal.rules.aim import override_names
        fk_rel = next(iter(src.decls("fkgraph")), None)
        joints = set(parse_skel_names(e_skel)) if e_skel else set()
        ent_text = next((t for _ty, r, t in mod.all_decl_texts() if _ty == "entitydef" and found and ('model = "%s"' % found[1]) in t
                         and "class" not in t.split("edit")[0]), None)
        beh_ref = re.search(r'behaviors\s*=\s*\{[^}]*?decl\s*=\s*"([^"]+)"', ent_text or "", re.S)
        beh_text = mod.text_of("aibehavior", beh_ref.group(1)) if beh_ref else None
        web_ref = re.search(r'animWebs\[0\]\s*=\s*"([^"]+)"', ent_text or "")
        web_text = mod.text_of("animweb", web_ref.group(1)) if web_ref else None
        aa = aim.audit_aim(src.text("fkgraph", fk_rel) if fk_rel else None, override_names(src_md), mod, emit_md, joints,
                           ent_text, beh_text, web_text)
        ledger["sections"]["aim"] = {"rows": aa["rows"], "counts": counts(aa["rows"])}
    except Exception:
        ledger["errors"]["aim"] = traceback.format_exc()
        ledger["sections"]["aim"] = {"rows": [], "counts": {}}
    try:
        ledger["fx_tag_gate"] = fxtags.failures(mod, set(getattr(mod, "script_raised", ()) or ()))
    except Exception:
        ledger["errors"]["fx_tag_gate"] = traceback.format_exc()

    # ---- trace
    try:
        model_strings = {}
        for r in (fxa["rows"] if fxa else []):
            for ref in (r["source"] or {}).get("refs", []):
                k, _, n = ref.partition(":")
                if k == "model":
                    model_strings[n] = _printable(src.binary(n))
        ledger["trace"] = fx.trace_tag(trace_tag, src, mod, stock, fxa["rows"], pa["rows"] if pa else [],
                                       tg["tag_rows"] if tg else [], fxa["condition_links"], model_strings)
    except Exception:
        ledger["errors"]["trace"] = traceback.format_exc()

    # ---- 5 weapons
    try:
        wa = decls.audit_family(src, mod, stock, WEAPON_TYPES, "weapons")
        ledger["sections"]["weapons"] = {"rows": wa["rows"], "counts": counts(wa["rows"])}
    except Exception:
        ledger["errors"]["weapons"] = traceback.format_exc()
        rows = _not_compared("weapons", [f"{t}/{r}" for t in WEAPON_TYPES for r in src.decls(t)], "section failed")
        ledger["sections"]["weapons"] = {"rows": rows, "counts": counts(rows)}

    # ---- 6 gore
    try:
        ga = decls.audit_family(src, mod, stock, GORE_TYPES, "gore")
        s_mesh = src.binary(mesh.group(1)) if mesh else None
        e_meshf = mod.view.path("generated/basemodel/" + e_mesh.group(1).replace(".md6mesh", ".bmd6model")) if e_mesh else None
        e_mesh_b = e_meshf.read_bytes() if e_meshf is not None and e_meshf.is_file() else None
        wound = decls.wound_analysis(src_md, emit_md, mod, stock, decls.mesh_materials(s_mesh), decls.mesh_materials(e_mesh_b),
                                     {"source": decls.meshkits(src_md), "emitted": decls.meshkits(emit_md)})
        kit_rows = []
        sk, ek = wound["meshkits"]["source"], wound["meshkits"]["emitted"]
        for kit, names in sk.items():
            for n in names:
                present = n in ek.get(kit, [])
                kit_rows.append({"section": "gore", "id": f"meshKit {kit}/{n}", "status": "same" if present else "dropped",
                                 "notes": [] if present else ["kit entry absent from the emitted md6def"]})
        for kit in sk:
            if kit not in ek and not sk[kit]:
                kit_rows.append({"section": "gore", "id": f"meshKit {kit}", "status": "dropped" if kit not in ek else "same",
                                 "notes": ["empty kit block"]})
        ledger["sections"]["gore"] = {"rows": ga["rows"] + kit_rows, "counts": counts(ga["rows"] + kit_rows),
                                      "wound_layer": wound}
    except Exception:
        ledger["errors"]["gore"] = traceback.format_exc()
        rows = _not_compared("gore", [f"{t}/{r}" for t in GORE_TYPES for r in src.decls(t)], "section failed")
        ledger["sections"]["gore"] = {"rows": rows, "counts": counts(rows)}

    ledger["counts"] = {s: ledger["sections"][s]["counts"] for s in SECTIONS if s in ledger["sections"]}
    (out_dir / "ledger.json").write_text(json.dumps(ledger, indent=1, default=str), encoding="utf8")
    (out_dir / "ledger.md").write_text(render_md(ledger), encoding="utf8")
    return ledger


# ------------------------------------------------------------------ markdown
def _short(x, n=160) -> str:
    s = json.dumps(x, default=str) if not isinstance(x, str) else x
    return s if len(s) <= n else s[: n - 3] + "..."


def render_md(L: dict) -> str:
    o = [f"# Fidelity ledger: {L['demon']}", "", f"Mod: `{L['mod']}` (salt `{L['salt']}`)", ""]
    if L["errors"]:
        o += ["## Section errors", ""] + [f"- {k}: `{v.strip().splitlines()[-1]}`" for k, v in L["errors"].items()] + [""]
    o += ["## Counts", "", "| section | " + " | ".join(["same", "changed", "renamed", "hook", "dropped", "added", "not compared"]) + " |",
          "|---|" + "---|" * 7]
    for s, c in L["counts"].items():
        o.append(f"| {s} | " + " | ".join(str(c.get(k, 0)) for k in ("same", "changed", "renamed", "hook", "dropped", "added", "not compared")) + " |")
    o.append("")
    sec = L["sections"]
    if "events" in sec and "by_type" in sec["events"]:
        o += ["## 1. Animation events by type", "", "| event | same | renamed | hook | dropped | changed |", "|---|---|---|---|---|---|"]
        for k, v in sec["events"]["by_type"].items():
            o.append(f"| {k} | " + " | ".join(str(v.get(x, 0)) for x in ("same", "renamed", "hook", "dropped", "changed")) + " |")
        e = sec["events"]
        o += ["", f"Clips in source: {e['source_clips']}, in emitted md6def: {e['emitted_clips']}; missing: {len(e['clips_missing_from_emitted'])}.",
              f"`ae_notify` is a stock 2016 event name: {e['ae_notify_in_stock_vocab']}.",
              "Emitted event names outside the stock 2016 md6def vocabulary: " +
              (", ".join(f"{x['name']} x{x['count']}" for x in e["emitted_names_outside_stock_vocab"]) or "none"),
              f"Added events (in the emitted md6def, no Eternal source row): {len(e['added'])}", ""]
        o += ["Dropped events (excluding disabled-in-Eternal):", ""]
        for r in [r for r in sec["events"]["rows"] if r["status"] == "dropped" and not r["source"]["disabled"]][:80]:
            o.append(f"- `{r['id']}` {r['source']['name']} frame {r['source']['frame']:g} row {r['source']['row']} {_short(r['source']['args'], 90)}: {'; '.join(r['notes'])}")
        o.append("")
    for name, title in (("fx", "2. FX items"), ("particles", "3. Particles"), ("tags", "4. Tags and aim"),
                        ("weapons", "5. Weapons and projectiles"), ("gore", "6. Gore"), ("aim", "7. Aim graph")):
        if name not in sec:
            continue
        rows = sec[name]["rows"]
        o += [f"## {title}", "", f"Counts: {sec[name]['counts']}", ""]
        for r in [r for r in rows if r["status"] not in ("same",)][:250]:
            bits = [r.get("notes") and "; ".join(r["notes"])] if r.get("notes") else []
            if r.get("fields_changed"):
                bits.append("changed " + _short([c[0] for c in r["fields_changed"]], 120))
            if r.get("fields_dropped"):
                bits.append("dropped " + _short(r["fields_dropped"], 120))
            if r.get("flags"):
                bits.append("FLAGS " + "; ".join(r["flags"]))
            missing = [c for c in r.get("emitted_checks", []) if c["where"] == "missing"]
            if missing:
                bits.append("MISSING " + ", ".join(f"{c['kind']}:{c['name']}" for c in missing))
            if r.get("emitted_refs_missing"):
                bits.append("MISSING " + ", ".join(f"{c['kind']}:{c['name']}" for c in r["emitted_refs_missing"]))
            o.append(f"- [{r['status']}] `{r['id']}` " + " | ".join(str(b) for b in bits if b))
        o.append("")
    if L.get("fx_tag_gate"):
        o += ["## FX tag gate (items whose tag the owner's md6Def lacks)", "", fxtags.render(L["fx_tag_gate"]), ""]
    if "trace" in L:
        o += ["## Trace: tag `%s`" % L["trace"]["tag"], "", "```json", json.dumps(L["trace"], indent=1, default=str)[:12000], "```", ""]
    if "wound_layer" in sec.get("gore", {}):
        o += ["## Wound layer", "", "```json", json.dumps(sec["gore"]["wound_layer"], indent=1, default=str)[:8000], "```", ""]
    return "\n".join(o)
