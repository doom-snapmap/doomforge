"""Build one Doom 3 weapon or the base arsenal in a single atomic publication."""
import hashlib
import json
from pathlib import Path
import re

from mounts.sdk.core import cachefs, package, paths
from mounts.doom3.doom3 import hud, marine, material, models, read, sound, weapon
from mounts.doom3.doom3.hands import ARM_MATERIALS
from mounts.doom3.doom3.md5 import SCALE
from mounts.doom3.doom3.weapon import DAMAGE_SCALE
from mounts.sdk.doom2016.checks import grammar
from mounts.sdk.doom2016.weapon import view
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.decls.decl_lua import lua_string
from mounts.sdk.doom2016.modfolder import modjson, preview
from mounts.sdk.doom2016.modfolder.weapon import emit_weapon_limits, weapon_contract


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="ascii")


def members(target):
    return target.packages if isinstance(target, package.ModSpec) else [target]


def _recipe(w, tile, sounds):
    c, p = w.constants, w.projectile
    data = {"kind": w.kind, "path": "weapon/player/" + tile, "round": "bullets/" + tile,
            "tile": tile, "warning": int(w.fields.get("lowammo", 0))}
    if w.clip:
        data["clip"] = w.clip
        if "RELOADRATE" in c:
            data["segmented"] = True
    elif w.pickup:
        data.update(pool_grant=w.pickup, pool_max=w.maximum)
    if "CENTER_PROJECTILES" in c:
        data.update(shells=int(c["REQUIRED"]), center=int(c["CENTER_PROJECTILES"]),
                    count=int(c["NUMPROJECTILES"]), center_x=c["CENTER_WIDTH"], center_y=c["CENTER_HEIGHT"],
                    outer_x=c["BIG_WIDTH"], outer_y=c["BIG_HEIGHT"])
    if w.kind == "grabber":
        # d3xp/Grabber.cpp (distance, impulse per unit mass and pickup limits)
        # and gamesys/SysCvar.cpp (g_grabberHoldSeconds).
        data.update(range=384*SCALE, hold=72*SCALE, throw=1000*SCALE, radius=96*SCALE,
                    max_speed=1500*SCALE, trace=3*SCALE, limit=3, cooldown=1)
        data.update(light=tile + "_lamp", reach=float(w.fields["melee_distance"])*SCALE,
                    shock=DAMAGE_SCALE * int(w.other[w.fields["def_melee"].lower()]["damage"]))
        for i in range(1, 5):
            data["beep" + str(i)] = c["WARNING_BEEP_" + str(i)]
        for k, v in w.other.items():
            if k.endswith("_catch"):
                data[k] = int(v["damage"]) * DAMAGE_SCALE
    if w.kind == "artifact":
        data.update(duration=c["DURATION"], souls=w.maximum // int(w.fields["ammorequired"]),
                    environment=tile + "_helltime", scale=.25)
    if w.kind in ("grabber", "artifact"):
        for k, v in w.fields.items():
            if k.startswith("snd_") and v in sounds:
                data[k] = sounds[v].removeprefix("sounds/")
    if w.kind == "rotary":
        data.update(up=c["BARREL_ACCEL_TIME"], down=c["BARREL_DECCEL_TIME"],
                    rpm_dps=60 * w.fps / c["FIRE_SKIPFRAMES"])
    if w.kind in ("grenade", "bfg"):
        data.update(fuse=c["FUSE"], minimum=c["MINRELEASETIME"], max_power=c["MAXPOWER"])
    if w.kind == "grenade":
        data.update(min_power=c["MINPOWER"], gravity=float(p["gravity"]) * SCALE,
                    quick=c["QUICKTHROWTIME"])
    if w.kind == "bfg":
        data.update(grace=c["SHORTFUSE"], radius=float(p["damageradius"]) * SCALE,
                    beam_width=float(p["beam_widthfly"]) * SCALE,
                    life=float(p["fuse"]))
    if w.kind == "soul":
        data.update(souls=int(w.fields["ammorequired"]), start=float(p["startingvelocity"]) * SCALE,
                    finish=float(p["endingvelocity"]) * SCALE, accel=float(p["acceltime"]),
                    range=float(p["fuse"]) * float(p["endingvelocity"]) * SCALE,
                    miss=256 * SCALE, contact=32 * SCALE, idle=w.idle_span)
    if w.kind == "melee" and w.fields.get("flashpointlight") == "0":
        data.update(lamp=tile + "_lamp", distance=float(w.fields["flashtarget"].split()[2]) * SCALE)
    for obj, keys in [(w.fields, ("lowammo", "hum", "spin", "startattack", "ready")),
                      (w.damage, ("hit",)), (p, ("return", "explode"))]:
        for k in keys:
            ref = obj.get("snd_" + k)
            if ref and ref in sounds:
                data["snd_" + k] = sounds[ref].removeprefix("sounds/")
    return data


def _entry(w, tile, sounds, model, title, layers, settings):
    recipe = _recipe(w, tile, sounds)
    if w.clip:
        recipe["reserve_max"] = w.maximum
        for node, clip in model["states"].items():
            if node.startswith("reload"):
                recipe[node + "_seconds"] = (clip["frames"] - 1) / clip["fps"]
    if w.kind == "grabber":
        opening = model["states"]["d3_open"]
        recipe["open_time"] = (opening["frames"] - 1) / opening["fps"]
        sustain = model["states"]["d3_idleopen"]
        recipe["idle_time"] = (sustain["frames"] - 1) / sustain["fps"]
    if w.kind == "artifact":
        recipe.update(harvest=128*SCALE, walk=140*SCALE)
        for key, lo in (("starting_charges", 0), ("power_tier", 1)):
            value = settings[key]
            if type(value) is not int or not lo <= value <= 3:
                raise ValueError(f"Set {key} to an integer from {lo} to 3.")
            recipe[key] = value
    if model.get("overlays"):
        recipe["overlay"] = len(model["surfaces"])
    if model["screen"] is not None:
        recipe["digits"] = len(model["surfaces"])
    recipe.update(title=title.removeprefix("DOOM 3 "), icon="hud_" + tile)
    fields = ",\n    ".join(f"{k} = {lua_string(v) if isinstance(v, str) else json.dumps(v)}" for k, v in recipe.items())
    cursor = ", ".join("{" + lua_string(name) + ", {" + ", ".join(map(str, tint)) + "}}"
                       for name, tint in layers)
    fields += ",\n    cursor = {" + cursor + "}"
    if model["conditional"]:
        windows = ", ".join(f"{name} = {secs}" for name, secs in model["conditional"].items())
        fields += ",\n    cards = {" + windows + "}"
    # Ownership is scanned literally on each entry, before its library runs.
    lines = ["api = 1", f'owns("weapon/player/{tile}")', f'owns("weapons/{tile}")',
             f'owns("coop/pickup/{tile}_drop")', f'owns("coop/pickup/{tile}_one_use")',
             f'owns("snapmaps/pickups/weapons/{tile}")', f'decl("weapon", "weapon/player/{tile}")',
             f'uses("decls/damage/bullets/{tile}")', f'uses("animations/{tile}/")',
             f'uses("meshes/{tile}/")', f'uses("decls/hands_subweb/{tile}")']
    for name in [recipe["icon"], *(name for name, _ in layers)]:
        lines.append(f'uses("materials/{name}")')
    if "aim_track" in w.fields:
        fields += ',\n    expansion = require("doom3_roe")'
    if "environment" in recipe:
        lines.append(f'uses("environments/{recipe["environment"]}")')
    if "light" in recipe:
        lines.append(f'uses("decls/projectile/bullets/{tile}/")')
        lines.append(f'uses("decls/damage/bullets/{tile}/")')
    if "lamp" in recipe or "light" in recipe:
        lines.append(f'uses("entities/{tile}_lamp")')
    lines.extend(f'uses("sounds/{v}")' for k, v in recipe.items() if k.startswith("snd_"))
    lines.append('require("doom3_weapon").register({\n    ' + fields + "\n})")
    return "\n".join(lines) + "\n"


def manifest(folder):
    return {f.relative_to(folder).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(folder.rglob("*")) if f.is_file() and ".build" not in f.parts}


def build(adapter, target, destination):
    destination = paths.output_path(destination)
    packages = members(target)
    skins = json.loads(target.path.read_text(encoding="utf-8")).get("player_skins", []) if isinstance(
        target, package.ModSpec) else []
    tiles = [pkg.target["tile"] for pkg in packages]
    if len(set(tiles)) != len(tiles) or any(not re.fullmatch(r"[a-z][a-z0-9_]+", t) for t in tiles):
        raise ValueError("Choose a distinct lowercase tile identifier for each Doom 3 weapon.")
    expansion = next((p.source["expansion"] for p in packages if "expansion" in p.source), None)
    with read.Mount(adapter.locate(), expansion) as mount, read.Mount(adapter.locate()) as base,  cachefs.build_directory(
            destination, "mod.json", sidecars=(".emit.json",)) as folder:
        folder.mkdir(exist_ok=True, parents=True)
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or getattr(target, "salt", None) or modjson.new_salt(modjson.store_salts())
        sources = [mount if pkg.source.get("expansion") else base for pkg in packages]
        weapons = [models.frame_view(src, read.weapon(src, pkg.source["weapon"]))
                   for src, pkg in zip(sources, packages, strict=True)]
        rigs = [models.Rigs.read(src, w) for src, w in zip(sources, weapons, strict=True)]
        pickups = {s for r in rigs for s in r.world.materials}
        pickups.update(s.material for r in rigs for s in r.pickup)
        shaders = pickups | {s for r in rigs for s in r.view.materials if s not in ARM_MATERIALS}
        refs, materials = material.write_materials(mount, shaders, folder, salt, pickups=pickups, weapons=weapons)
        skin_models = marine.sources(mount) if skins else {}
        skin_refs = refs
        if skin_models:
            skin_shaders = {s for rig in skin_models.values() for s in rig.materials}
            skin_refs, skin_materials = material.write_materials(
                mount, skin_shaders, folder, salt, world=True, prefix="skin_"
            )
            materials.update(skin_materials)
        sounds, bank = sound.write_sounds(mount, {n for w in weapons for n in w.sound_names()}, folder, salt)
        if bank["residuals"]:
            raise ValueError(" ".join(bank["residuals"]))
        meta = {"name": target.name, "description": getattr(target, "description", None) or
                "DOOM 3 and Resurrection of Evil weapons for SnapMap.",
                "hands_subwebs": [], "attachment_tags": [], "animation_events": [],
                "requirements": {"cvars": {"g_useResourceBlackList": "0", "g_useImageBlackList": "0"}}}
        report = {"game": adapter.id, "salt": salt, "members": {}, "materials": materials, "sound": bank}
        if skins:
            meta["player_skins"] = skins
            stock = view.stock_hands(resolve_local_path("DOOM_INSTALL"))[0]
            report["skin"] = marine.write(stock, folder, salt, skin_models, skin_refs)
        pack = isinstance(target, package.ModSpec) and target.id == "doom3-weapons"
        layers = material.write_cursor(base, folder, composite=pack)
        if pack:
            names = {tile: w.name for tile, w in zip(tiles, weapons, strict=True)}
            meta.update(hud.emit_theme(mount, folder, layers, names))
        entries, strings = {}, {}
        lib = folder / "scripts/lib"
        lib.mkdir(parents=True, exist_ok=True)
        (lib / "doom3_weapon.lua").write_bytes(Path(__file__).with_name("weapon.lua").read_bytes().replace(b"\r\n", b"\n"))
        if expansion:
            (lib / "doom3_roe.lua").write_bytes(Path(__file__).with_name("roe.lua").read_bytes().replace(b"\r\n", b"\n"))
        for pkg, tile, w, rig, src in zip(packages, tiles, weapons, rigs, sources, strict=True):
            icon = material.write_icon(src, w.name, folder, "hud_" + tile)
            preview.write_portrait(folder, icon, "portrait_" + tile)
            model = models.emit(src, folder, salt, w, rig, tile, refs, sounds, meta)
            row, stats = weapon.emit(folder, pkg, w, model, sounds)
            entries["weapons/" + tile] = row
            strings[row["title"]] = pkg.name
            strings[row["description"]] = pkg.description
            (folder / f"scripts/{tile}.lua").write_text(_entry(w, tile, sounds, model, pkg.name, layers, pkg.target), encoding="ascii", newline="\n")
            report["members"][pkg.id] = {"source": w.name, "tile": tile, **stats, **model}
        _write(folder / "editor/toybox.json", {"tiles": entries})
        _write(folder / "editor/strings/en.json", strings)
        modjson.write_sources(folder, meta, salt)
        emit_weapon_limits(folder)
        problems = weapon_contract(folder)["findings"] + grammar.check_folder(folder)["findings"]
        if problems:
            raise ValueError(f"Invalid 2016 weapon data: {problems[:6]}")
        report["archives"] = {name: [mount.archive(name), f"{mount.members[name][1].CRC:08x}"]
                              for name in sorted(mount.used)}
        report["base_archives"] = {name: [base.archive(name), f"{base.members[name][1].CRC:08x}"]
                                   for name in sorted(base.used)}
        report["files"] = manifest(folder)
        _write(folder.with_name(folder.name + ".emit.json"), report)
    return salt
