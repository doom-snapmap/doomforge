"""Unified Tier 1 offline parity gate combining materials, FX, structure, and headless Lua sim."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import time

from mounts.sdk.core.paths import io_path
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.sim import run_mod_sim
from mounts.sdk.sim.coop import contract, run_coop_sim
from mounts.sdk.sim.runner import mod_entry_scripts
from .consistency import audit_consistency
from .coop import audit_coop
from .enemy import audit_enemies
from .fx import audit_fx
from .materials import audit_materials
from .models import audit_models
from .store import audit_store
from .weapons import audit_weapons


@dataclass(frozen=True)
class AuditReport:
    ok: bool
    elapsed_s: float
    mod_root: str
    sections: dict


def _pyramids(root):
    """Verify all author-layout virtual textures even if an earlier one failed."""
    from mounts.sdk.doom2016.vt.mega2 import verify_canonical

    members, findings = {}, []
    for folder in ("virtual-textures", "virtualtextures"):
        for file in sorted((root / folder).rglob("*.mega2")):
            name = file.relative_to(root).as_posix()
            try:
                members[name] = verify_canonical(file)
            except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
                findings.append({"kind": "vt.canonical", "file": name, "message": str(exc)})
    return {"ok": not findings, "verified": members, "findings": findings}


def audit_mod(mod_root: str | Path, *, run_sim: bool = True, entity_def: str | None = None,
              canonical_vt: bool = False, coop_only: bool = False,
              run_store: bool = False, companions=(), product_root: Path | str | None = None) -> AuditReport:
    """Run the Tier 1 offline gate, optionally rebuilding all VT pyramids for comparison."""
    t0 = time.perf_counter()
    root_path = Path(mod_root).resolve()
    root = io_path(root_path)
    sections: dict = {}

    mod_json = root / "mod.json"
    if not mod_json.is_file():
        return AuditReport(
            ok=False,
            elapsed_s=round(time.perf_counter() - t0, 3),
            mod_root=str(root_path),
            sections={"structure": {"ok": False, "error": f"missing {mod_json}"}},
        )

    try:
        meta = modjson.read_sources(root)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return AuditReport(False, round(time.perf_counter() - t0, 3), str(root_path),
                           {"structure": {"ok": False, "error": str(exc)}})
    entries = mod_entry_scripts(root)
    sections["structure"] = {
        "ok": True,
        "name": meta.get("name"),
        "salt": (meta.get("snapmap-plus") or {}).get("salt"),
        "entry_scripts": len(entries),
    }
    if (root / "decls/weapon").is_dir() or (root / "decls/throwable").is_dir():
        sections["weapons"] = audit_weapons(root)
    sdk = Path(product_root) / "src/sdk/lua" if product_root else None
    plan = contract(root, sdk, inventory=sections.get("weapons"))
    sections["coop"] = audit_coop(root, plan=plan)
    if run_sim and (coop_only or entries or any(r[0] in ("skin", "room", "weapon", "entity") for r in plan.rows)):
        sim = run_coop_sim(root_path, sdk=sdk, plan=plan)
        sections["coop_sim"] = {**sim.payload.get("coop", {}), "ok": sim.ok,
                                "elapsed_s": sim.elapsed_s, "stderr": sim.stderr}
    if coop_only:
        return AuditReport(all(s["ok"] for s in sections.values()), round(time.perf_counter() - t0, 3),
                           str(root_path), sections)
    if "module_sources" in meta or (root / "map-modules").is_dir():
        from .world import audit_world
        sections["world"] = audit_world(root)
    else:
        sections["materials"] = audit_materials(root)
        sections["models"] = audit_models(root, sections["structure"]["salt"])
        sections["fx"] = audit_fx(root)
        sections["enemies"] = audit_enemies(root)
        sections["consistency"] = audit_consistency(root)
    if canonical_vt:
        sections["pyramids"] = _pyramids(root)
    if run_store or companions:
        sections["store"] = audit_store(root, companions, product_root=product_root)

    if run_sim and entries:
        sim = run_mod_sim(root_path, entity_def=entity_def, sdk=sdk)
        sections["sim"] = {
            "ok": sim.ok,
            "elapsed_s": sim.elapsed_s,
            "stderr": sim.stderr,
            **sim.payload,
        }
    elif run_sim:
        sections["sim"] = {"ok": True, "skipped": True, "reason": "no scripts/*.lua"}

    all_ok = all(bool(sec.get("ok")) for sec in sections.values())
    return AuditReport(
        ok=all_ok,
        elapsed_s=round(time.perf_counter() - t0, 3),
        mod_root=str(root_path),
        sections=sections,
    )
