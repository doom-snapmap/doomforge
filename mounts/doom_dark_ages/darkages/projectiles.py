"""Translate source projectile and damage declarations, including projectile-grid dependencies."""

from collections import Counter
from pathlib import Path
import re

from mounts.sdk.core.decl.decltext import Node, fmt, parse, quote, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.brain import _items
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit
from mounts.sdk.doom2016.decls.typeinfo import enum_with
from mounts.sdk.doom2016.units import metres_to_units


PROJECTILE_SOUNDS = {
    ("fireSoundStart",): ("fireSound",),
    ("notHitscanInfo", "explodeSound"): ("notHitscanInfo", "explodeSound"),
    ("notHitscanInfo", "flySound"): ("notHitscanInfo", "flySound"),
    ("notHitscanInfo", "whizBySound"): ("notHitscanInfo", "whizBySound"),
}


def bind_sounds(folder, report, audio):
    for shot, fields in report["sounds"].items():
        root = "decls/projectile/" + shot
        decl = parse((folder / (root + ".decl")).read_text(encoding="utf-8"))
        for field, record in fields.items():
            cue = record["source"]
            if cue not in audio.sound_refs:
                record["unavailable"] = audio.receipt["unavailable"][cue]
                continue
            block = decl.get("edit")
            *parents, key = field.split("/")
            for parent in parents:
                block = block.ensure(parent)
            record["target"] = audio.sound_refs[cue]
            block.set(key, quote(record["target"]))
        _save(folder, root, decl)


def inherited(catalog, kind, name):
    if kind.lower() == "entitydef":
        chain, *_ = actor_inheritance(catalog, name)
        return actor_edit(catalog, chain)
    return edit(catalog, kind, name)


def _path(kind, source_name):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*", source_name) or ".." in source_name.split("/"):
        raise SourceError(f"Invalid source declaration name {source_name!r}.")
    folder = "entities" if kind == "entitydef" else "decls/" + kind
    return folder + "/" + source_name


def _save(folder, path, tree):
    dest = folder / (path + ".decl")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(write(tree), encoding="utf-8", newline="\n")


def _scalar(tree, key):
    field = tree.get(key)
    if field is None:
        return None
    return field.scalar("defaultValue") if field.is_block else field.value


def _name(tree, key):
    name = unquote(tree.scalar(key))
    return name if name and name != "NULL" else None


def _damage(catalog, folder, names, *, reflected=()):
    from mounts.doom_dark_ages.darkages.chassis import scale_health
    reflected = set(reflected)
    mapped = {}
    for name in sorted(names):
        d = inherited(catalog, "damage", name)
        if "DAMAGETYPE_SPLASH" in unquote(d.scalar("damageTypes", default="")).split():
            base = "range_splash_base"
        elif "DAMAGESRC_MELEE" in unquote(d.scalar("damageSource", default="")).split():
            base = "melee_base"
        else:
            base = "range_single_base"
        parms = Node("damageParms", children=[])
        for key in ("damageName", "minDamage", "maxDamage", "intensity",
                    "minRetriggerTimeInSeconds", "selfDamage"):
            value = _scalar(d, key)
            if value is not None:
                if name in reflected and key in ("minDamage", "maxDamage"):
                    value = fmt(scale_health(float(value)))
                parms.set(key, value)
        if dt_raw := _scalar(d, "damageTypes"):
            dt_flags = [flag for flag in unquote(dt_raw).split() if flag in enum_with("DAMAGETYPE_HEALTH")]
            if dt_flags:
                parms.set("damageTypes", quote(" ".join(dt_flags)))
        flags = unquote(d.scalar("damageSource", default="")).split()
        supported = [flag for flag in flags if flag in enum_with("DAMAGESRC_MELEE")]
        if supported:
            parms.set("damageSource", quote(" ".join(supported)))
        for key in ("radius", "radiusInner", "minRadius", "maxRadius"):
            if value := _scalar(d, key):
                parms.set(key, fmt(metres_to_units(float(value))))
        # Dark Ages starts radial damage immediately unless the declaration specifies a moving wave.
        speed = float(_scalar(d, "expansionSpeed") or -1)
        parms.set("expansionSpeed", fmt(metres_to_units(speed) if speed > 0 else speed))
        amounts = [d.get(key) for key in ("minDamage", "maxDamage")]
        zero = all(field is not None and
                   (not field.is_block or [item.key for item in field.children] == ["defaultValue"]) and
                   float(_scalar(d, field.key)) == 0 for field in amounts)
        # Stock tesla_rocket_visual keeps the contact damage decl to deliver its effects.
        parms.set("playerDamageScale", "0" if zero else "1")
        mapped[name] = _path("damage", name)
        _save(folder, mapped[name], Node("", children=[Node("inherit", quote("damage/zion/ai/" + base)),
                                                        Node("edit", children=[parms])]))
    return mapped


def write_damage_projectiles(catalog, folder, source_damage, projectiles, *, salt=None):
    from mounts.doom_dark_ages.darkages.combat import source_value
    from mounts.doom_dark_ages.darkages.effects import projectile_presentation
    from mounts.doom_dark_ages.darkages.projectile_model import write as write_model
    from mounts.doom_dark_ages.darkages.parry import reflected_damage

    folder = Path(folder)
    wanted = {source_damage} if isinstance(source_damage, str) else set(source_damage)
    todo = list(sorted(set(projectiles)))
    loaded, grids, entities, curve_names = {}, {}, {}, set()
    swaps, player_swaps = {}, None
    while todo:
        name = todo.pop()
        if name in loaded:
            continue
        p = inherited(catalog, "projectile", name)
        loaded[name] = p
        if p.scalar("canParry") == "true":
            if player_swaps is None:
                player_swaps = inherited(catalog, "entityDef", "player").find(
                    "playerMechanicShieldParry", "projectileSwapParms", "projectileSwapMap")
            row = player_swaps.get(quote(name)) if player_swaps else None
            outgoing = unquote(row.scalar("baseParrySwap", "outgoing", "defaultValue")) if row else None
            if outgoing and outgoing != "NULL":
                swaps[name] = outgoing
                todo.append(outgoing)
        for field in ("damageDecl", "splashDamageDecl"):
            if damage := _name(p, field):
                wanted.add(damage)
        flight = p.get("notHitscanInfo")
        if flight:
            for key in ("accelerationTable",):
                if curve := _name(flight, key):
                    curve_names.add(curve)
        for comp in _items(p.get("projectileComponents")):
            if curve := unquote(comp.scalar("object", "turnSpeedCurve")):
                curve_names.add(curve)
        entity = _name(flight, "entityDef") if flight else None
        if entity and entity not in entities:
            entities[entity] = inherited(catalog, "entityDef", entity)
        grid = entities[entity].get("gridSpaceConstruct") if entity else None
        if grid:
            params = source_value(grid)
            params["patterns"] = {}
            for ref in params.get("gridSpaceDecls", []):
                params["patterns"][ref] = source_value(inherited(catalog, "gridSpaceData", ref))
            for row in params.get("gridSpaceAttributeTable") or ():
                if isinstance(row.get("behaviors"), dict):
                    row["behaviors"] = [v for _, v in sorted(row["behaviors"].items(),
                                                             key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)
                                        if v is not None]
            grids[name] = params
            for group in _items(grid.get("gridSpaceAttributeTable")):
                if child := _name(group, "projectileDecl"):
                    todo.append(child)
                if (behaviors := group.get("behaviors")) is not None:
                    for i in range(int(behaviors.scalar("num", default="0"))):
                        if (step := behaviors.get(f"item[{i}]")) is not None and (curve := _name(step, "table")):
                            curve_names.add(curve)
    melee_returns, credits = {}, {}
    damage_queue = sorted(wanted)
    while damage_queue:
        name = damage_queue.pop()
        data = inherited(catalog, "damage", name).get("parryDamageData")
        if not data:
            continue
        if direct := _name(data, "directDamage"):
            melee_returns[name] = direct
            if direct not in wanted:
                wanted.add(direct)
                damage_queue.append(direct)
        if data.scalar("parryMeterValue"):
            credits[name] = source_value(data)
    reflected = {damage: shot for shot in swaps.values() if (damage := _name(loaded[shot], "damageDecl"))}
    reflected_sources = reflected_damage(catalog)
    for damage in sorted(reflected_sources.keys() - credits.keys()):
        data = inherited(catalog, "damage", damage).get("parryDamageData")
        if data and data.scalar("parryMeterValue"):
            credits[damage] = source_value(data)
    damage_refs = _damage(catalog, folder, wanted, reflected=set(reflected) | set(melee_returns.values()))
    refs = {n: _path("projectile", n) for n in sorted(loaded)}
    entity_uses = Counter(_name(body, "entityDef") for shot in loaded.values()
                          if (body := shot.get("notHitscanInfo")) is not None)
    visuals, flights, presentation, collisions = {}, {}, {}, {}
    tables = catalog.group_assets("core", "table", curve_names)
    curves = {}
    for name in sorted(curve_names):
        asset = catalog.find("table", name) or tables.get(name)
        if asset:
            edit = parse(catalog.body(asset).decode("utf-8-sig")).get("edit")
            tab = source_value(edit.get("table"))
            values = tab["values"]
            count = values["numKnots"]
            knots = [[values.get("times", {}).get(f"times[{i}]", 0),
                      values.get("values", {}).get(f"values[{i}]", 0)] for i in range(count)]
            curves[name] = {"lo": tab.get("_min", 0), "hi": tab.get("_max", 1), "knots": knots,
                            "left": float(edit.scalar("left", default="0")), "right": float(edit.scalar("right", default="1")),
                            "boundary": values.get("boundaryType", "")}
    for name, d in loaded.items():
        e = Node("edit", children=[])
        e.set("hitscan", d.scalar("hitscan", default="false"))
        collision = collisions[name] = {"projectile_flags": {}, "untranslated": {}}
        if value := d.scalar("canParry"):
            collision["canParry"] = value == "true"
        for key in ("overrideDefaultClipMask", "customContentsOnCollide", "shouldSendHitScanHit", "shouldSendHitScanIfDead"):
            if value := d.scalar(key):
                e.set(key, value)
                collision["projectile_flags"][key] = value
        for key in ("overrideClipMask", "contentsOnCollide", "contentsProjectilePenetrates"):
            if value := _name(d,key):
                unsupported = set(value.split()) - enum_with("CONTENTS_PROJECTILE")
                if unsupported:
                    raise SourceError(f"{name} {key} references unavailable DOOM 2016 contents {sorted(unsupported)}.")
                e.set(key, quote(value))
                collision["projectile_flags"][key] = value
        for field in ("damageDecl", "splashDamageDecl"):
            ref = _name(d, field)
            e.set(field, quote(damage_refs[ref]) if ref else "NULL")
        for key in ("maxRange", "optimalRange", "maxOptimalRange"):
            if value := _scalar(d, key):
                e.set(key, fmt(metres_to_units(float(value))))
        source = d.get("notHitscanInfo")
        if source:
            flights[name] = {"speed": float(_scalar(source, "speed") or 0),
                             "acceleration_curve": _name(source, "accelerationTable") or ""}
            for key in ("acceleration", "removeAfterDistance"):
                if val := _scalar(source, key):
                    flights[name][key] = float(val)
            limit = source.scalar("physicsProperties", "motionProperties", "maxLinearSpeed")
            if limit:
                flights[name]["speed_limit"] = float(limit)
            for comp in _items(d.get("projectileComponents")):
                if unquote(comp.scalar("className")) == "idProjectileSeekData":
                    seek = source_value(comp.get("object"))
                    if seek.get("useDefaultTurnSpeed") and "defaultTurnSpeed" not in seek:
                        seek["defaultTurnSpeed"] = 90
                    mode = seek.get("turnSpeedCurveType", "TURN_SPEED_CURVE_TYPE_DIST_TO_TARGET")
                    seek["curve_only"] = (not (seek.keys() - {"turnSpeedCurve", "turnSpeedCurveType"})
                                          and seek.get("turnSpeedCurve") in curves
                                          and mode in {"TURN_SPEED_CURVE_TYPE_DIST_TO_TARGET",
                                                       "TURN_SPEED_CURVE_TYPE_DIST_TRAVELED",
                                                       "TURN_SPEED_CURVE_TYPE_TIME_SINCE_SEEK_START"})
                    flights[name]["seek"] = seek
            flight = e.ensure("notHitscanInfo")
            entity = _name(source, "entityDef")
            if not entity:
                raise SourceError(f"{name} is missing a projectile entity.")
            entity_path = _path("entitydef", entity)
            if entity_uses[entity] > 1:
                entity_path += "/variants/" + name
            flight.set("entityDef", quote(entity_path))
            for key in ("speed", "whizByDist"):
                if value := _scalar(source, key):
                    flight.set(key, fmt(metres_to_units(float(value))))
            for key in ("explodeOnImpact", "parabolicFlight", "autoDetonateSpeedHack", "passThroughFriendlies", "clientStuckTimeoutMS"):
                if value := _scalar(source, key):
                    flight.set(key, value)
            for key in ("minTrajectoryTime", "maxTrajectoryTime"):
                if value := _scalar(source, key):
                    flight.set(key, fmt(float(value) / 1000))
            if grenade := source.get("grenadeInfo"):
                for key in ("minDetonationDelay", "maxDetonationDelay"):
                    if value := grenade.scalar(key):
                        flight.ensure("grenadeInfo").set(key, value)
            gravity = source.scalar("physicsProperties", "noGravity")
            if gravity:
                flight.ensure("physicsProperties").set("noGravity", gravity)
            radius = source.scalar("physicsProperties", "actorClipRadius")
            if radius is not None:
                units = metres_to_units(float(radius))
                flight.ensure("physicsProperties").set("playerClipRadius", fmt(units))
                collision["player_clip_radius"] = {"source_metres": float(radius), "target_units": units,
                    "scope": "2016 exposes a separate player radius. Other actors use the projectile's clip model."}
            body = Node("edit", children=[])
            original = entities[entity]
            clip = original.get("clipModelInfo")
            if clip:
                cooked = body.ensure("clipModelInfo")
                if mask := _name(clip,"clipMask"):
                    collision["source_shape_mask"] = mask
                if source_filter := clip.get("contentsFilter"):
                    allowed = {"playerClip","monsterClip","moveableClip","shotClip","ikClip","opaqueClip","allTeamsShotClip"}
                    filtered = cooked.ensure("contentsFilter")
                    for flag in source_filter.children:
                        if flag.key in allowed:
                            filtered.children.append(flag.copy())
                        else:
                            collision["untranslated"][flag.key] = flag.value
                shape = _name(clip, "type")
                if shape:
                    # DOOM 2016's round chargeball uses the bounded dodecahedron hull.
                    cooked.set("type", quote("CLIPMODEL_DODECAHEDRON" if shape == "CLIPMODEL_SPHERE" else shape))
                for field in ("size", "offset"):
                    for axis in "xyz":
                        if value := clip.scalar(field, axis):
                            cooked.ensure(field).set(axis, fmt(metres_to_units(float(value))))
            body.set("projectileDecl", quote(refs[name]))
            for key in ("passThroughActors", "explosionEvent", "explodeOnImpact", "explodeOnActors", "explodeWhenHit",
                        "canHitWithShotclip", "isDamagedByRadiusDamage", "removeProjectileTimeOnExplode"):
                if value := original.scalar(key):
                    body.set(key, value)
            if distance := original.scalar("collisionDelayDist"):
                collision["untranslated"]["collisionDelayDist"] = float(distance)
            if entity not in presentation:
                presentation[entity] = projectile_presentation(
                    catalog, folder, entity, original, body, salt=salt, projectile_fx=_name(d, "fxDecl"))
                presentation[entity]["render_model"] = write_model(catalog, folder, salt, original, presentation[entity]["graphs"])
            model = presentation[entity]["render_model"].get("target")
            render = body.ensure("renderModelInfo")
            render.set("model", quote(model) if model else "NULL")
            if model:
                for key in ("noShadows", "scale"):
                    if setting := original.find("renderModelInfo", key):
                        render.children.append(setting.copy())
            _save(folder, entity_path, Node("", children=[Node("inherit", quote("projectile_ent/zion/base/rocket")), body]))
            fx = presentation[entity].get("fx_decl")
            e.set("fxDecl", quote(fx) if fx else "NULL")
            visuals[name] = [r.value for r in _walk_fields(original) if r.key in ("decl", "particle") and r.value]
        _save(folder, refs[name], Node("", children=[e]))
    sounds = {}
    for name, source in loaded.items():
        bindings = {}
        for original, target in PROJECTILE_SOUNDS.items():
            cue = unquote(source.scalar(*original))
            if cue and cue != "NULL":
                bindings["/".join(target)] = {"source": cue}
        if bindings:
            sounds[name] = bindings
    return damage_refs, refs, {"grids": grids, "flights": flights, "curves": curves, "presentation": presentation, "sounds": sounds,
                               "collision": collisions, "parry": {"melee_returns": melee_returns, "projectile_swaps": swaps,
                                   "returned_shots": reflected, "credits": credits, "reflected_damage": reflected_sources},
                               "unresolved_curves": sorted(curve_names - curves.keys()), "visual_sources": visuals}


def _walk_fields(node):
    yield node
    for child in node.children or ():
        yield from _walk_fields(child)
