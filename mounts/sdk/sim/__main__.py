"""CLI entry point: python -m doomforge.sim [mod] [--sdk <dir>] [--def <entityDef>]."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .runner import run_mod_sim, run_sdk_sim
from .coop import run_coop_sim


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Tier 1 Headless Engine-Parity Simulator")
    p.add_argument("mod", nargs="?", help="Emitted mod folder containing scripts/main.lua (omit for SDK-only suite)")
    p.add_argument("--def", dest="entity_def", default=None, help="Specific entityDef to simulate")
    p.add_argument("--sdk", type=Path, help="Product src/sdk/lua directory")
    p.add_argument("--coop", action="store_true", help="Run the whole mod on two connected Lua peers")
    p.add_argument("--json", action="store_true", help="Emit full JSON payload")
    args = p.parse_args(argv)
    if args.sdk is not None and not args.sdk.is_dir():
        p.error(f"SDK directory does not exist: {args.sdk}")
    if args.coop:
        if not args.mod or args.entity_def:
            p.error("--coop expects one mod folder and exercises all actors")
        rep = run_coop_sim(args.mod, sdk=args.sdk)
    else:
        rep = (run_mod_sim(args.mod, entity_def=args.entity_def, sdk=args.sdk)
               if args.mod else run_sdk_sim(sdk=args.sdk))
    if args.json:
        print(json.dumps({"ok": rep.ok, "elapsed_s": rep.elapsed_s, **rep.payload}, indent=2))
    elif args.coop:
        print("[sim] co-op", "PASS" if rep.ok else "FAIL", rep.payload.get("coop") or rep.stderr)
    else:
        sdk = rep.payload.get("sdk") or {}
        print(f"[sim] sdk_contract: {sdk.get('passed', 0)}/{sdk.get('total', 0)} passed ({rep.elapsed_s:.3f}s)")
        for check in sdk.get("checks") or []:
            if not check.get("ok"):
                print(f"[sim] FAIL {check['name']} {check.get('detail', '')}")
        client = rep.payload.get("client") or {}
        for error in client.get("load_errors", []):
            print(f"[sim] client {error['file']}: {error['err']}")
        if client.get("error"):
            print(f"[sim] client ERROR: {client['error']}")
        mod = rep.payload.get("mod")
        if mod:
            for error in mod.get("load_errors", []):
                print(f"[sim] {error['file']}: {error['err']}")
            if mod.get("error"):
                print(f"[sim] mod_parity ERROR: {mod['error']}")
            if mod.get("no_enemy"):
                print(f"[sim] PASS no enemy in the mod; {mod.get('loaded')} script(s) loaded with no error")
            for r in mod.get("results") or []:
                status = "PASS" if r.get("ok") else "FAIL"
                if mod.get("suite") == "world_contract":
                    print(f"[sim] {status} {r['def']} placements={len(r['matrix'])} rotations=8 features={r['features']}")
                    continue
                print(
                    f"[sim] {status} {r['def']} anims={r.get('anim_changes')} moves={r.get('moves')} "
                    f"proj={r.get('projectiles')} fx={r.get('fx_calls')} "
                    f"checks={len(r.get('matrix') or [])} errs={len(r.get('errors') or [])}"
                )
                for e in (r.get("errors") or [])[:5]:
                    print(f"      ERR [{e.get('event')}]: {e.get('err')}")
        if not rep.ok and rep.stderr:
            print(rep.stderr, file=sys.stderr)
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
