"""Build a SnapMap weapon family or unified multi-weapon pack from retail CoD:WaW zones."""

import json
import re
from pathlib import Path

from PIL import Image, ImageOps

from mounts.cod_waw.codwaw.anim import xanim_from_roots
from mounts.cod_waw.codwaw.balance import family_damage_scale
from mounts.cod_waw.codwaw.exports import zone_exports
from mounts.cod_waw.codwaw.gunplay import kick_lua
from mounts.cod_waw.codwaw.material import write_materials
from mounts.cod_waw.codwaw.read.fastfile import read_fastfile
from mounts.cod_waw.codwaw.read.iwd import IwdMount
from mounts.cod_waw.codwaw.read.iwi import parse_iwi
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.cod_waw.codwaw.read.sound import SoundZone
from mounts.cod_waw.codwaw.sound import weapon_sound_pair, write_sounds
from mounts.cod_waw.codwaw.spread import GROUND_MOVE_MIN_RATIO, hip_spread
from mounts.cod_waw.codwaw.weapon import entity_paths, write_variant
from mounts.cod_waw.codwaw.weapon_models import ACTIONS, emit_models, model_material_uses, resolve_anim_name
from mounts.sdk.core import cachefs, paths
from mounts.sdk.doom2016.decls.decl_lua import lua_string
from mounts.sdk.doom2016.image import bimage, gui
from mounts.sdk.doom2016.modfolder import modjson, preview
from mounts.sdk.doom2016.modfolder.weapon import emit_weapon_limits
from mounts.sdk.doom2016.weapon import hud


def _json(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2) + "\n", encoding="ascii")


def _safe_stem(name):
    return re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")


def _sounds(roots, weapons):
    aliases, spatial, locality = set(), set(), set()
    extra_actions = ("reloadStartAnim", "reloadEndAnim", "rechamberAnim", "adsRechamberAnim")
    extra_sound_fields = ("reloadStartSoundPlayer", "reloadEndSoundPlayer", "lastShotSoundPlayer", "projExplosionSound")
    for weapon in weapons:
        f = weapon.fields
        for field, value in f.items():
            if value and field.endswith(("Sound", "SoundPlayer")):
                aliases.add(value)
                if field.endswith("Sound"):
                    spatial.add(value)
        notes = weapon.notetrack_sounds()
        pair_fields = {"fireSoundPlayer", *(a.sound for a in ACTIONS.values() if a.sound), *extra_sound_fields}
        for field in pair_fields:
            if field.endswith("Player"):
                pair = weapon_sound_pair(f, field)
                if any(pair):
                    locality.add(pair)
        if f.get("weaponType", "").lower() == "gas":
            for own_a, wld_a in (
                ("weap_flamethrower_start", "weap_flamethrower_start_3p"),
                ("weap_flamethrower_fireloop", "weap_flamethrower_fireloop_3p"),
                ("weap_flamethrower_cooldown", "weap_flamethrower_cooldown_3p"),
            ):
                aliases.add(own_a)
                aliases.add(wld_a)
                spatial.add(wld_a)
                locality.add((own_a, wld_a))
        anim_names = set()
        for a in ACTIONS.values():
            try:
                anim_names.add(resolve_anim_name(f, a.field))
            except ValueError:
                pass
        for field in extra_actions:
            if f.get(field):
                anim_names.add(f[field])
        for name in anim_names:
            clip = xanim_from_roots(roots, name)
            aliases.update(notes[key] for key, _ in clip.notes if key in notes)
    return aliases, spatial, locality


def _materials(roots, weapons, hands):
    uses = {}
    for weapon in weapons:
        for key, bounds in model_material_uses(roots, weapon, hands_model=hands).items():
            u, v, x, y = uses.get(key, bounds)
            uses[key] = (min(u, bounds[0]), min(v, bounds[1]), max(x, bounds[2]), max(y, bounds[3]))
    return uses


def _write_named_portrait(stage, image, stem):
    canvas = Image.new("RGBA", (256, 256))
    art = ImageOps.contain(image.convert("RGBA"), (236, 236), method=Image.Resampling.LANCZOS)
    canvas.paste(art, ((256 - art.width) // 2, (256 - art.height) // 2))
    pixels = list(canvas.get_flattened_data())
    (stage / "images").mkdir(exist_ok=True)
    (stage / "materials").mkdir(exist_ok=True)
    (stage / f"images/{stem}.bimage").write_bytes(bimage.serialize(bimage.cook(pixels, 256, 256)))
    (stage / f"materials/{stem}.decl").write_text(gui.material_decl(f"images/{stem}.tga"), encoding="ascii")


def _icon(folder, roots, iwd, name, *, hud_stem="hud_icon", portrait_stem="portrait"):
    binding = read_material(roots, name)
    texture = next(t["image"] for t in binding["textures"] if t["name"] == "colorMap")
    image = parse_iwi(iwd.read(f"images/{texture}.iwi")).rgba()
    if portrait_stem == "portrait":
        preview.write_portrait(folder, image)
    else:
        _write_named_portrait(folder, image, portrait_stem)
    cooked, _, _ = hud.encode_hud_weapon_icon_bimage(list(image.get_flattened_data()), *image.size)
    (folder / "images").mkdir(exist_ok=True)
    (folder / "materials").mkdir(exist_ok=True)
    (folder / f"images/{hud_stem}.bimage").write_bytes(cooked)
    (folder / f"materials/{hud_stem}.decl").write_text(hud.icon_material_decl(f"images/{hud_stem}.tga"), encoding="ascii")


def _scope_overlay(folder, roots, iwd, shader_name, written):
    stem = "scope_" + _safe_stem(shader_name)
    if stem in written:
        return stem
    binding = read_material(roots, shader_name)
    texture = next(t["image"] for t in binding["textures"] if t["name"] == "colorMap")
    image = parse_iwi(iwd.read(f"images/{texture}.iwi")).rgba().convert("RGBA")
    # Preserve the native 1:1 square scope reticle aspect (never pass through
    # frame_hud_weapon_icon, which pads into a wide weapon-icon canvas and
    # squishes circular sniper reticles).
    side = min(512, max(image.width, image.height))
    side = 1 << (side - 1).bit_length()
    if image.size != (side, side):
        image = image.resize((side, side), Image.Resampling.LANCZOS)
    bi = bimage.cook(
        list(image.get_flattened_data()),
        side,
        side,
        fmt=bimage.FMT_BC3,
        tex_filter=5,
        repeat=0,
        min_dim=side,
    )
    (folder / "images").mkdir(exist_ok=True)
    (folder / "materials").mkdir(exist_ok=True)
    (folder / f"images/{stem}.bimage").write_bytes(bimage.serialize(bi))
    (folder / f"materials/{stem}.decl").write_text(hud.icon_material_decl(f"images/{stem}.tga"), encoding="ascii")
    written.add(stem)
    return stem


def _weapon_recipe_lua(weapon, tile, title_str, report_entry, sounds, *, icon_stem, scope_stem=None):
    f = weapon.fields
    wtype = f.get("weaponType", "bullet").lower()
    warning = weapon.number("lowAmmoWarningThreshold")
    aim_in = weapon.milliseconds("adsTransInTime")
    aim_out = weapon.milliseconds("adsTransOutTime")
    tracer = report_entry["effects"].get("tracer", {})
    _, (crouch_span, crouch_ticks) = hip_spread(weapon)
    title = lua_string(title_str)
    spread_min = weapon.number("hipSpreadStandMin")
    spread_max = weapon.number("hipSpreadMax")
    extras = [f'hud_icon={lua_string(icon_stem)}']
    if tracer.get("hide_first_person") and wtype == "bullet":
        extras.append("first_person_tracers=false")
    if f.get("noPartialReload") == "1" and f.get("segmentedReload") != "1" and wtype == "bullet":
        extras.append("no_partial_reload=true")
    if f.get("adsFire") == "1":
        extras.append("ads_fire_only=true")
    last_snd_plr = f.get("lastShotSoundPlayer", "")
    fire_snd_plr = f.get("fireSoundPlayer", "")
    if last_snd_plr and last_snd_plr != fire_snd_plr and last_snd_plr in sounds:
        extras.append(f'last_shot_event={lua_string("play_" + last_snd_plr.lower())}')
    if scope_stem:
        extras.append(f'scope_material={lua_string(scope_stem)}')
    if wtype == "gas":
        upgraded_gas = "upgraded" in weapon.name.lower() or "mastered" in tile.lower()
        entities = entity_paths(tile, weapon)
        extras.append("overheat=true")
        extras.append(f'damage_decl={lua_string("bullets/" + tile)}')
        extras.append(f'burn_decl={lua_string("bullets/" + tile + "_burn")}')
        extras.append(f'hazard_decl={lua_string("bullets/" + tile + "_hazard")}')
        for key in ("burn_fx_small", "burn_fx_medium", "burn_fx_large"):
            extras.append(f"{key}={lua_string(entities[key])}")
        extras.append(f'burn_dmg={64 if upgraded_gas else 42}')
        if upgraded_gas:
            extras.append("flame_upgraded=true")
    elif wtype == "projectile" and f.get("impactType") == "tank_shell" and weapon.number("damage") <= 1:
        clip = weapon.integer("clipSize")
        upgraded = clip >= 6
        max_chains = 24 if upgraded else 10
        radius = 480 if upgraded else 400
        decay = 20 if upgraded else 27
        chain_dmg = 2400 if upgraded else 1200
        col = "{1.0,0.22,0.18,1.0}" if upgraded else "{0.28,0.88,1.0,1.0}"
        shock = entity_paths(tile, weapon).get("shock_fx")
        shock_fx = f",shock_fx={lua_string(shock)}" if shock else ""
        extras.append(f'projectile_decl={lua_string("bullets/" + tile)}')
        extras.append(f'damage_decl={lua_string("bullets/" + tile)}')
        extras.append(f'splash_decl={lua_string("bullets/" + tile + "_splash")}')
        extras.append(
            f'tesla={{max_chains={max_chains},radius={radius},radius_decay={decay},'
            f'chain_decl={lua_string("bullets/" + tile + "_chain")},chain_dmg={chain_dmg},'
            f'arc_beam="waw/tesla_arc",color={col}{shock_fx}}}'
        )
    extra_str = (", " + ", ".join(extras)) if extras else ""
    return (
        f"{{title={title}, warning={warning}, "
        f"aim_in_ms={aim_in}, aim_out_ms={aim_out}, crouch_span={crouch_span}, "
        f"crouch_recovery_ticks={crouch_ticks}, move_rate={weapon.number('hipSpreadMoveAdd')}, "
        f"move_threshold={GROUND_MOVE_MIN_RATIO}, spread_min={spread_min}, spread_max={spread_max}, "
        f"kick={kick_lua(weapon)}{extra_str}}}"
    )


def _format_weapon_entry_lua(tile: str, recipe: str, weapon) -> str:
    path = f"weapon/player/{tile}"
    toybox = f"weapons/{tile}"
    owned = "".join(f"owns({lua_string(name)})\n" for name in entity_paths(tile, weapon).values())
    return (
        "api = 1\n"
        f"owns({lua_string(path)})\n"
        f"owns({lua_string(toybox)})\n"
        f"{owned}"
        f'decl("weapon", {lua_string(path)})\n'
        f'require("waw_weapon").register({lua_string(path)}, {recipe})\n'
    )


def _weapon_entry_lua(weapon, tile, title_str, report_entry, sounds, *, icon_stem, scope_stem=None):
    recipe = _weapon_recipe_lua(
        weapon, tile, title_str, report_entry, sounds, icon_stem=icon_stem, scope_stem=scope_stem
    )
    return _format_weapon_entry_lua(tile, recipe, weapon)


def _magazine_row(weapon, tile, title_str, report_entry, sounds, *, icon_stem, scope_stem=None):
    path = f"weapon/player/{tile}"
    recipe = _weapon_recipe_lua(
        weapon, tile, title_str, report_entry, sounds, icon_stem=icon_stem, scope_stem=scope_stem
    )
    return f'    ["{path}"] = {recipe},\n'


def _write_weapon_scripts(folder, entries):
    scripts = folder / "scripts"
    lib = scripts / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    for stem_name, src_name in (("waw_weapon.lua", "weapon.lua"), ("kick.lua", "kick.lua")):
        body = Path(__file__).with_name(src_name).read_bytes().replace(b"\r\n", b"\n")
        (lib / stem_name).write_bytes(body)
    items = entries.items() if isinstance(entries, dict) else entries
    for tile, entry_lua in items:
        (scripts / f"{tile}.lua").write_text(entry_lua, encoding="utf-8", newline="\n")


def emit_weapon(adapter, pkg, destination):
    from mounts.cod_waw.codwaw.effects import fx_model_materials, fx_sound_aliases, write_weapon_fx

    install = adapter.locate()
    zones = adapter.zones(pkg)
    roots = zone_exports(install, zones)
    selected = adapter.weapons(pkg)
    variants = pkg.target["variants"]
    if set(variants) != set(selected):
        raise ValueError("Every mounted weapon in this package needs a target variant")
    base = pkg.source["weapon"]
    damage_scale = family_damage_scale(selected[base])
    hands = pkg.source["hands"]
    iwd = IwdMount(install, pkg.source.get("language", "english"))
    uses = _materials(roots, selected.values(), hands)
    aliases, spatial, locality = _sounds(roots, selected.values())
    for weapon in selected.values():
        for key in fx_model_materials(roots, weapon, zones):
            uses.setdefault(key, (0, 0, 1, 1))
        extra = fx_sound_aliases(weapon, zones)
        aliases.update(extra)
        spatial.update(extra)
    banks = [(SoundZone.from_export(read_fastfile(z).payload, root), root) for z, root in zip(reversed(zones), roots)]
    destination = paths.output_path(destination)
    with cachefs.build_directory(destination, "mod.json", sidecars=(".emit.json",)) as folder:
        folder.mkdir(parents=True, exist_ok=True)
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or modjson.new_salt(modjson.store_salts())
        mats = write_materials(roots, iwd, uses, folder, salt)
        sounds = write_sounds(banks, iwd, aliases, folder, salt, spatial_aliases=spatial, locality_pairs=locality)
        _icon(folder, roots, iwd, selected[base].fields["hudIcon"])
        scopes_written = set()
        meta = {"name": pkg.name, "description": pkg.description}
        strings = {"waw_intro_title": "PLAY PICKUP ANIMATION",
                   "waw_intro_desc": "Play the weapon's first draw when the player picks it up."}
        tiles, report, entries = {}, {}, []
        for name, weapon in selected.items():
            tile = variants[name]["tile"]
            model = emit_models(roots, weapon, folder, salt, mats, sounds, hands_model=hands)
            for key in ("hands_subwebs", "attachment_tags", "animation_events"):
                meta.setdefault(key, []).extend(model[key])
            fx = write_weapon_fx(roots, weapon, folder, salt, zones=zones, iwd=iwd,
                                 material_map=mats, sound_map=sounds)
            effects = {"weapon": {key: fx[key] for key in ("weaponFX", "thirdPersonWeaponFX")},
                       "projectile": fx.get("projectile_fields", {})}
            if fx.get("projectileFX"):
                effects["projectileFX"] = fx["projectileFX"]
            scope_stem = None
            if weapon.fields.get("adsOverlayShader"):
                scope_stem = _scope_overlay(folder, roots, iwd, weapon.fields["adsOverlayShader"], scopes_written)
            row = write_variant(folder, weapon, tile, model, sounds, effects, icon="materials/hud_icon",
                                family_id=variants[base]["tile"], placeable=name == base,
                                damage_scale=damage_scale)
            row["icon"] = "materials/portrait"
            tiles["weapons/" + tile] = row
            strings[row["title"]] = variants[name]["title"]
            strings[row["description"]] = variants[name].get("description", pkg.description)
            report[name] = {"clip": weapon.integer("clipSize"), "reserve": weapon.integer("startAmmo"),
                            "fire_ms": weapon.milliseconds("fireTime"), "effects": fx.get("coverage", {})}
            entries.append((
                tile,
                _weapon_entry_lua(weapon, tile, variants[name]["title"], report[name], sounds,
                                  icon_stem="hud_icon", scope_stem=scope_stem),
            ))
        meta["requirements"] = {"cvars": {"g_useResourceBlackList": "0", "g_useImageBlackList": "0"}}
        _json(folder / "editor/toybox.json", {"tiles": tiles})
        _json(folder / "editor/strings/en.json", strings)
        _json(folder / "editor/panels.json", {"entity_properties": {
            "weapons/" + variants[base]["tile"]: {"play_pickup_animation": {
                "type": "bool", "title": "waw_intro_title", "description": "waw_intro_desc", "default": False}}}})
        _json(folder.with_name(folder.name + ".emit.json"), report)
        _write_weapon_scripts(folder, entries)
        modjson.write_sources(folder, meta, salt)
        emit_weapon_limits(folder)
    return salt


def emit_pack(adapter, spec, destination):
    """Build one unified World at War Weapons mod from all member packages in a ModSpec."""
    from mounts.cod_waw.codwaw.effects import fx_model_materials, fx_sound_aliases, write_weapon_fx

    install = adapter.locate()
    iwd = IwdMount(install, "english")

    # Cache zone exports and SoundZones once per unique zone chain across the whole pack.
    zone_cache = {}
    soundzone_cache = {}
    all_roots_ordered = []
    seen_roots = set()
    all_banks = []
    seen_banks = set()
    members = []

    for pkg in spec.packages:
        zones = adapter.zones(pkg)
        if zones not in zone_cache:
            zone_cache[zones] = zone_exports(install, zones)
        roots = zone_cache[zones]
        for z, root in zip(reversed(zones), roots):
            if root not in seen_roots:
                seen_roots.add(root)
                all_roots_ordered.append(root)
            bkey = (z, root)
            if bkey not in seen_banks:
                seen_banks.add(bkey)
                if bkey not in soundzone_cache:
                    soundzone_cache[bkey] = SoundZone.from_export(read_fastfile(z).payload, root)
                all_banks.append((soundzone_cache[bkey], root))
        selected = adapter.weapons(pkg)
        variants = pkg.target["variants"]
        if set(variants) != set(selected):
            raise ValueError(f"{pkg.id}: every mounted weapon in this package needs a target variant")
        base = pkg.source["weapon"]
        damage_scale = family_damage_scale(selected[base])
        hands = pkg.source["hands"]
        members.append((pkg, zones, roots, selected, variants, base, damage_scale, hands))

    # Collect unified material uses and sound aliases across all weapons in the pack.
    uses = {}
    aliases, spatial, locality = set(), set(), set()
    for pkg, zones, roots, selected, variants, base, damage_scale, hands in members:
        pkg_roots = list(dict.fromkeys([*roots, *all_roots_ordered]))
        for key, bounds in _materials(pkg_roots, selected.values(), hands).items():
            u, v, x, y = uses.get(key, bounds)
            uses[key] = (min(u, bounds[0]), min(v, bounds[1]), max(x, bounds[2]), max(y, bounds[3]))
        a, sp, loc = _sounds(pkg_roots, selected.values())
        aliases.update(a)
        spatial.update(sp)
        locality.update(loc)
        for weapon in selected.values():
            for key in fx_model_materials(pkg_roots, weapon, zones):
                uses.setdefault(key, (0, 0, 1, 1))
            extra = fx_sound_aliases(weapon, zones)
            aliases.update(extra)
            spatial.update(extra)

    destination = paths.output_path(destination)
    with cachefs.build_directory(destination, "mod.json", sidecars=(".emit.json",)) as folder:
        folder.mkdir(parents=True, exist_ok=True)
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or spec.salt or modjson.new_salt(modjson.store_salts())
        mats = write_materials(all_roots_ordered, iwd, uses, folder, salt)
        sounds = write_sounds(all_banks, iwd, aliases, folder, salt, spatial_aliases=spatial, locality_pairs=locality)

        meta = {
            "name": spec.name,
            "description": "Every Call of Duty: World at War firearm, wonder weapon, and Pack-a-Punched upgrade.",
        }
        strings = {}
        tiles, report, entries = {}, {}, []
        scopes_written = set()
        seen_tiles = set()
        seen_subwebs = set()

        for pkg, zones, roots, selected, variants, base, damage_scale, hands in members:
            pkg_roots = list(dict.fromkeys([*roots, *all_roots_ordered]))
            base_tile = variants[base]["tile"]
            hud_stem = f"hud_icon_{base_tile}"
            portrait_stem = f"portrait_{base_tile}"
            _icon(folder, pkg_roots, iwd, selected[base].fields["hudIcon"],
                  hud_stem=hud_stem, portrait_stem=portrait_stem)
            for name, weapon in selected.items():
                tile = variants[name]["tile"]
                if tile in seen_tiles:
                    raise ValueError(f"Duplicate weapon tile {tile!r} across packages in {spec.id}")
                seen_tiles.add(tile)
                model = emit_models(pkg_roots, weapon, folder, salt, mats, sounds,
                                    hands_model=hands, include_intro=False)
                if model["subweb"] in seen_subwebs:
                    raise ValueError(f"Duplicate hands subweb {model['subweb']!r} in {spec.id}")
                seen_subwebs.add(model["subweb"])
                for key in ("hands_subwebs", "attachment_tags", "animation_events"):
                    meta.setdefault(key, []).extend(model[key])
                fx = write_weapon_fx(pkg_roots, weapon, folder, salt, zones=zones, iwd=iwd,
                                     material_map=mats, sound_map=sounds)
                effects = {"weapon": {key: fx[key] for key in ("weaponFX", "thirdPersonWeaponFX")},
                           "projectile": fx.get("projectile_fields", {})}
                if fx.get("projectileFX"):
                    effects["projectileFX"] = fx["projectileFX"]
                scope_stem = None
                if weapon.fields.get("adsOverlayShader"):
                    scope_stem = _scope_overlay(folder, pkg_roots, iwd, weapon.fields["adsOverlayShader"], scopes_written)
                row = write_variant(folder, weapon, tile, model, sounds, effects,
                                    icon=f"materials/{hud_stem}", portrait=f"materials/{portrait_stem}",
                                    family_id=base_tile, placeable=(name == base),
                                    damage_scale=damage_scale)
                row["icon"] = f"materials/{portrait_stem}"
                tiles["weapons/" + tile] = row
                strings[row["title"]] = variants[name]["title"]
                strings[row["description"]] = variants[name].get("description", pkg.description)
                report[tile] = {
                    "package": pkg.id,
                    "source": name,
                    "title": variants[name]["title"],
                    "zone": pkg.source["zone"],
                    "type": weapon.fields.get("weaponType", "bullet"),
                    "class": weapon.fields.get("weaponClass", ""),
                    "fire_type": weapon.fields.get("fireType", ""),
                    "clip": weapon.integer("clipSize"),
                    "reserve": weapon.integer("startAmmo"),
                    "fire_ms": weapon.milliseconds("fireTime"),
                    "damage_scale": round(damage_scale, 6),
                    "subweb": model["subweb"],
                    "effects": fx.get("coverage", {}),
                }
                entries.append((
                    tile,
                    _weapon_entry_lua(weapon, tile, variants[name]["title"], report[tile], sounds,
                                      icon_stem=hud_stem, scope_stem=scope_stem),
                ))

        meta["requirements"] = {"cvars": {"g_useResourceBlackList": "0", "g_useImageBlackList": "0"}}
        _json(folder / "editor/toybox.json", {"tiles": tiles})
        _json(folder / "editor/strings/en.json", strings)
        from mounts.cod_waw.codwaw.skins import write_skins
        meta["player_skins"] = write_skins(folder, salt, all_roots_ordered, iwd,
                                            {member[-1] for member in members})
        _json(folder.with_name(folder.name + ".emit.json"), report)
        _write_weapon_scripts(folder, entries)
        modjson.write_sources(folder, meta, salt)
        emit_weapon_limits(folder)
    return salt
