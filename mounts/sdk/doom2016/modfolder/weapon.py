"""Resolve the 2016 inventory graph and emit authored charge maxima."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import re
import time

from mounts.sdk.core.decl.decltext import parse, unquote, walk, write
from . import modjson

# The host follows these seven direct pointers on each inventory projectile.
_DAMAGE = ("damageDecl", "splashDamageDecl", "altDamageDecl", "altSplashDamageDecl",
           "electricDamageDecl", "aoeSplashDamageDecl", "cylindricalDamageDecl")
_RELOAD = re.compile(r'\bevent\s+"ae_reloadWeaponRight(?:Force|SavedAmmo)?"')
_KNOT = re.compile(r':\s*([^\s,}]+)')


_DATA = ("weaponData", "weaponDataArcCannon", "weaponDataRailGun", "weaponDataStaticCannon")


def weapon_contract(root: Path, *, staged_edits=None) -> dict:
    """Resolve local references. Non-local names belong to the engine or a companion."""
    start = time.perf_counter()
    findings = []
    counts = defaultdict(int)
    meta = modjson.read_sources(root)
    salt = (meta.get("snapmap-plus") or {}).get("salt")
    decls = {}
    tables = {}
    # Overlap cold file opens. Hundreds of animation tables in a pack can
    # be unrelated to combat, so open only the tables a charge mode names.
    files = [path for kind in ("weapon", "throwable", "ammo", "projectile", "damage", *_DATA)
             for path in sorted((root / "decls" / kind).rglob("*.decl"))]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for path, body in zip(files, pool.map(lambda p: p.read_text(encoding="utf-8"), files)):
            name = path.relative_to(root).with_suffix("").as_posix()
            decls[name] = parse(body)
            counts[name.split("/")[1]] += 1

    def problem(kind, file, message):
        findings.append({"kind": "weapon." + kind, "file": file, "message": message})

    def local(kind, ref):
        if ref and salt and ref.startswith(f"mods/{salt}/"):
            return f"decls/{kind}/" + ref.split("/", 2)[2]
        return ref if ref and ref.startswith(f"decls/{kind}/") else None

    def edits(name):
        seen = set()
        while name and name in decls:
            if name in seen:
                problem("inheritance", name, "Cyclic local decl inheritance")
                return
            seen.add(name)
            node = decls[name]
            if edit := node.get("edit"):
                yield edit
            name = local(name.split("/")[1], unquote(node.scalar("inherit")))

    def field(name, *keys, default=None):
        for edit in edits(name):
            value = edit.scalar(*keys)
            if value is not None:
                return unquote(value)
        return default

    def link(name, kind, *keys):
        target = local(kind, field(name, *keys))
        if target and target not in decls:
            problem("missing_decl", name, f"Missing {target}")
            return None
        return target

    def scalar(name, *keys):
        try:
            value = float(field(name, *keys, default="1"))
            if not math.isfinite(value) or value < 0:
                raise ValueError
            return value
        except ValueError:
            problem("scalar", name, f"Invalid {keys[-1]}")
            return 1.0

    def predicted(name):
        maximum = scalar(name, "damageScale")
        sources = [name]
        data = field(name, "weaponData")
        if data:
            sources.extend(ref for kind in _DATA if (ref := local(kind, data)) in decls)
        for edit in (node for source in sources for node in edits(source)):
            for _, row in walk(edit):
                if row.key != "chargeDamageScaleTable":
                    continue
                ref = local("table", unquote(row.value))
                if ref and ".." not in Path(ref).parts:
                    try:
                        if ref not in tables:
                            body = (root / (ref + ".decl")).read_text(encoding="utf-8")
                            samples = [float(v) for v in _KNOT.findall(body)]
                            if not samples or not all(math.isfinite(v) for v in samples):
                                raise ValueError
                            tables[ref] = max(samples)
                        maximum = max(maximum, tables[ref])
                    except (OSError, ValueError):
                        problem("charge_table", name, f"No readable charge samples in {ref}")
        return maximum

    events = set(meta.get("animation_events", ()))
    reached = defaultdict(float)
    carried = set()
    projectiles = defaultdict(float)
    for name in decls:
        if name.startswith("decls/throwable/"):
            for key in ("projectileDecl", "boostProjectileDecl"):
                if p := link(name, "projectile", key):
                    projectiles[p] = max(projectiles[p], predicted(name))
        if not name.startswith("decls/weapon/"):
            continue
        link(name, "weapon", "secondaryFireDecl")
        scale = predicted(name)
        clips = set()
        for edit in edits(name):
            group = edit.get("validAmmoClips")
            if group:
                for item in group.children:
                    if item.key.startswith("item["):
                        clips.add(item.key)
        initial = link(name, "ammo", "initialAmmoDecl")
        owned = set()
        for key in sorted(clips):
            ammo = link(name, "ammo", "validAmmoClips", key, "validAmmoDecl")
            if not ammo:
                continue
            owned.add(ammo)
            if p := link(ammo, "projectile", "projectileDecl"):
                projectiles[p] = max(projectiles[p], scale, predicted(ammo))
        if initial and initial not in owned:
            problem("clip", name, f"{initial} is absent from validAmmoClips")
        if field(name, "noAmmoCache") == "false" and owned:
            counts["magazines"] += 1
            # A custom hands subweb using an authored event carrier needs a
            # real commit frame. Stock hands use the game's animation events.
            view = field(name, "handsModelMD6", default="")
            if view.startswith("meshes/") and ".." not in Path(view).parts:
                carriers = [s for s in events if Path(s).parent == Path(view).parent]
                if carriers or field(name, "subweb_normal"):
                    if not any((root / (s + ".decl")).is_file() and
                               _RELOAD.search((root / (s + ".decl")).read_text(encoding="utf-8"))
                               for s in carriers):
                        problem("reload", name, "No registered hands reload event for this private magazine")

    if counts["weapon"] or counts["throwable"]:
        for name in decls:
            if not name.startswith("decls/projectile/"):
                continue
            for key in _DAMAGE:
                d = link(name, "damage", key)
                if not d:
                    continue
                if name in projectiles:
                    carried.add(d)
                reached[d] = max(reached[d], projectiles.get(name, 1.0), scalar(name, "damageScale"))
        for name, required in reached.items():
            # The host compares damage pointers, not projectile identity.
            if name not in carried and field(name, "damageParms", "nonInventoryDamage") != "true":
                problem("ownership", name, "No inventory projectile owns this damage declaration")
            limit = scalar(name, "damageParms", "maxDamageScalar")
            if limit < required:
                if staged_edits is not None and required > 1 and name in carried:
                    staged_edits[name] = (decls[name], required)
                problem("damage_scale", name, f"maxDamageScalar {limit:g} is below authored scale {required:g}")

    return {"ok": not findings, "elapsed_s": round(time.perf_counter() - start, 4),
            "checked": dict(counts), "linked_damage": len(reached), "findings": findings}


def emit_weapon_limits(folder: Path) -> None:
    """Complete private damage declarations before publishing a staged folder."""
    if not any((folder / "decls" / kind).is_dir() for kind in ("weapon", "throwable")):
        return
    updates = {}
    result = weapon_contract(folder, staged_edits=updates)
    if any(row["kind"] in {"weapon.scalar", "weapon.charge_table", "weapon.inheritance"}
           for row in result["findings"]):
        raise ValueError(f"Cannot resolve authored damage scales: {result['findings']}")
    for name, (node, required) in updates.items():
        node.ensure("edit").ensure("damageParms").set("maxDamageScalar", format(required, ".17g"))
        (folder / (name + ".decl")).write_text(write(node), encoding="utf-8")
