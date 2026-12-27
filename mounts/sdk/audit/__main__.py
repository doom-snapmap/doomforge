"""CLI entry point: python -m doomforge.audit <mod_folder> [--no-sim] [--json]."""

from __future__ import annotations

import argparse
import json

from .mod_gate import audit_mod


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Tier 1 Unified Offline Fidelity & Parity Auditor")
    p.add_argument("mod", nargs="?", default=None, help="Path to emitted mod folder (containing mod.json)")
    p.add_argument("--pack", default=None, help="Pack or demon id under .local/doomforge/mods/")
    p.add_argument("--def", dest="entity_def", default=None, help="Specific entityDef to simulate")
    p.add_argument("--no-sim", action="store_true", help="Skip headless Lua behavioral simulation")
    p.add_argument("--coop", action="store_true", help="Only co-op structure, authority and two-peer checks")
    p.add_argument("--canonical-vt", action="store_true",
                   help="Rebuild author-layout .mega2 pyramids from L0 and check byte equality")
    p.add_argument("--store", action="store_true",
                   help="Build and serve the salted mod offline with the product's served_cli and installed DOOM")
    p.add_argument("--with-mod", action="append", default=[], metavar="FOLDER",
                   help="Build and serve this additional emitted mod in the same offline store (implies --store)")
    p.add_argument("--product", default=None, metavar="DIR",
                   help="Product checkout root supplying served_cli (defaults to SNAPHAK_PRODUCT_ROOT)")
    p.add_argument("--json", action="store_true", help="Emit full JSON report")
    args = p.parse_args(argv)

    target = args.mod
    if args.pack:
        from mounts.sdk.core import paths as P
        target = P.mods(args.pack)
    if target is None:
        p.error("either mod path or --pack is required")

    if args.coop and (args.canonical_vt or args.with_mod or args.store or args.entity_def):
        p.error("--coop checks a whole mod without store or VT rebuilds")
    rep = audit_mod(target, run_sim=not args.no_sim, entity_def=args.entity_def, coop_only=args.coop,
                    canonical_vt=args.canonical_vt, run_store=args.store, companions=args.with_mod, product_root=args.product)
    if args.json:
        print(json.dumps({"ok": rep.ok, "elapsed_s": rep.elapsed_s, "mod_root": rep.mod_root, "sections": rep.sections}, indent=2))
    else:
        st = "PASS" if rep.ok else "FAIL"
        print(f"[audit] {st} {rep.mod_root} ({rep.elapsed_s:.3f}s)")
        for name, sec in rep.sections.items():
            s_ok = "ok" if sec.get("ok") else "FAIL"
            extra = ""
            if name == "coop":
                extra = f"scripts={sec['scripts']} linked_damage={sec['linked_damage']} checked={sec['checked']}"
            elif name == "coop_sim":
                extra = (f"rounds={sec.get('rounds')} snapshots={sec.get('snapshots')} "
                         f"messages={sec.get('messages')} {sec.get('error') or sec.get('stderr') or ''}")
            elif name == "world":
                extra = f"verified={len(sec['modules'])} slices={sec['slices']} failures={len(sec['findings'])}"
                for key, row in sec["modules"].items():
                    print(f"      PASS {key} draws={row['draws']} triangles={row['triangles']} "
                          f"lights={row['lights']} probes={row['probes']} speakers={row['speakers']} "
                          f"pages={row['pages']} aliases={row['aliases']} derived={row['derived']}")
            elif name == "materials":
                extra = f"checked={sec.get('materials_checked')} findings={len(sec.get('findings') or [])} warnings={len(sec.get('warnings') or [])}"
            elif name == "models":
                extra = f"models={sec['models_checked']} draws={sec['draws_checked']} findings={len(sec['findings'])}"
            elif name == "pyramids":
                extra = f"verified={len(sec['verified'])} failures={len(sec['findings'])}"
            elif name == "fx":
                extra = f"fx={sec.get('fx_checked')} particles={sec.get('particles_checked')} findings={len(sec.get('findings') or [])}"
            elif name == "consistency":
                extra = (
                    f"gore={sec.get('gore_entities_checked')} breakables={sec.get('breakables_checked')} "
                    f"ragdolls={sec.get('ragdolls_checked')} sync={sec.get('sync_entities_checked')} "
                    f"findings={len(sec.get('findings') or [])} warnings={len(sec.get('warnings') or [])}"
                )
            elif name == "enemies":
                extra = (f"actors={len(sec['actors'])} body_fx={len(sec['effects'])} "
                         f"sync={sec['syncs']} findings={len(sec['findings'])}")
            elif name == "store":
                extra = f"bundles={sec['bundles_checked']} served={sec['served_requests']} findings={len(sec['findings'])}"
            elif name == "sim":
                if sec.get("skipped"):
                    extra = f"skipped ({sec.get('reason')})"
                else:
                    sdk = sec.get("sdk") or {}
                    mod = sec.get("mod") or {}
                    defs = (f"no enemy, {mod.get('loaded')} script(s) loaded" if mod.get("no_enemy")
                            else f"defs={len(mod.get('results') or [])}")
                    total = sum(len(row.get("matrix") or []) for row in mod.get("results") or [])
                    extra = f"sdk={sdk.get('passed')}/{sdk.get('total')} {defs} checks={total} ({sec.get('elapsed_s')}s)"
                    for realm in ("mod", "client"):
                        source = sec.get(realm) or {}
                        if source.get("error"):
                            print(f"      FAIL {realm} {source['error']}")
                        for error in source.get("load_errors", [])[:5]:
                            print(f"      FAIL {realm} {error['file']} {error['err']}")
                        for actor in source.get("results", []):
                            for error in (actor.get("errors") or [])[:5]:
                                print(f"      FAIL {actor['def']} {error['event']} {error['err']}")
            print(f"  - {name:10s}: {s_ok:4s} {extra}")
            for f in (sec.get("findings") or [])[:5]:
                print(f"      FAIL [{f.get('kind')}] {f.get('file', '')}: {f.get('message')}")
            for w in (sec.get("warnings") or [])[:5]:
                if name == "consistency":
                    print(f"      WARN [{w.get('kind')}] {w.get('file', '')}: {w.get('message')}")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
