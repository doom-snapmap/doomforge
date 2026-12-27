"""Repeatable mounted checks on the actual emitted weapon mod, without a game process."""
import json
import math

import numpy as np
from pathlib import Path
import re
import subprocess

from mounts.sdk.core import paths
from mounts.sdk.core.decl import decltext
from mounts.doom3.doom3 import emit, md5, models, poses, read, skin_check, sound
from mounts.doom3.doom3.weapon import DAMAGE_SCALE
from mounts.sdk.doom2016.anim.player_clip import profile_from_bmd6skl, verify_player_clip
from mounts.sdk.doom2016.checks import draws, hands_web, native_gate
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.modfolder import authoring, modjson
from mounts.sdk.doom2016.modfolder.weapon import weapon_contract
from mounts.sdk.doom2016.weapon import spin, view
from mounts.sdk.local_paths import resolve_local_path, sdk_lua
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _audit_weapon(w, tile, entry, edited, data, proj, damage, check):
    """Compare served inputs with retail fields, independently of the emit report."""
    c, p, scale = w.constants, w.projectile, md5.SCALE
    recipe = dict(re.findall(r"^    (\w+) = ([-+.\deE]+),$", entry, re.M))

    def number(node, path, value):
        actual = node.scalar(*path.split("."))
        check(actual is not None and math.isclose(float(actual), value, abs_tol=1e-5), f"{path} expected {value:g}")

    def script(key, value):
        check(key in recipe and math.isclose(float(recipe[key]), value), f"script {key} expected {value:g}")

    def flag(node, path, expected):
        check(node.scalar(*path.split(".")) == str(bool(expected)).lower(), f"wrong {path}")

    head = 0 if "radius" in w.damage else 1
    amount = DAMAGE_SCALE * int(w.damage.get("damage", 0))
    number(damage, "damageParms.headshotAddDamageScale", head)
    number(damage, "damageParms.minDamage", 0 if "radius" in w.damage else amount)
    number(damage, "damageParms.maxDamage", amount)
    number(damage, "damageParms.maxDamageScalar", c["MAXPOWER"] if w.kind == "bfg" else 1)
    check(decltext.unquote(proj.scalar("damageDecl")) == f"decls/damage/bullets/{tile}", "wrong damage link")
    if w.splash:
        path = f"decls/damage/bullets/{tile}_splash"
        check(decltext.unquote(proj.scalar("splashDamageDecl")) == path, "wrong splash link")
        splash = edited(path)
        number(splash, "damageParms.maxDamage", DAMAGE_SCALE * int(w.splash["damage"]))
        number(splash, "damageParms.headshotAddDamageScale", 0)
        number(splash, "damageParms.radius", float(w.splash["radius"]) * scale)
        flag(proj, "splashDamageIgnoresDirectTarget", True)

    free = w.kind in {"melee", "saw", "soul", "grabber", "artifact"}
    flag(data, "infiniteAmmo", free)
    flag(data, "noAmmoCache", not w.clip)
    flag(data, "hasReloadOut", "RELOADRATE" in c)
    number(data, "validAmmoClips.item[0].ammoPerShot", 0 if free else c.get("REQUIRED", 1))
    if w.clip:
        script("clip", w.clip)
        number(data, "desiredReloadDurationSecs", 0)
    elif w.pickup:
        script("pool_max", w.maximum)
    if "CENTER_PROJECTILES" in c:
        for key, field in (("count", "NUMPROJECTILES"), ("center", "CENTER_PROJECTILES"),
                           ("center_x", "CENTER_WIDTH"), ("center_y", "CENTER_HEIGHT"),
                           ("outer_x", "BIG_WIDTH"), ("outer_y", "BIG_HEIGHT"), ("shells", "REQUIRED")):
            script(key, c[field])
    recoil = list(map(float, w.fields.get("recoilangles", "0 0 0").split()))
    for axis, value in zip(("pitch", "yaw", "roll"), recoil, strict=True):
        number(data, "recoilAngles." + axis, value)
    number(data, "weaponFeedBack.kickPitch.kick", abs(recoil[0]))
    number(data, "weaponFeedBack.kickPitch.recoveryMS", int(w.fields.get("recoiltime", 0)))
    for field in ("spreadIncreasedByMovement", "spreadIncreasedByAiming", "spreadAdditionPerShot"):
        number(data, "spreadParams." + field, 0)

    flag(proj, "hitscan", not p)
    speed = 0
    if p:
        speed = math.dist([0, 0, 0], list(map(float, p["velocity"].split()))) * scale
        if w.kind == "soul":
            speed = float(p["startingvelocity"]) * scale
            script("souls", int(w.fields["ammorequired"]))
            script("finish", float(p["endingvelocity"]) * scale)
        if w.kind == "grenade":
            speed *= c["MINPOWER"]
            script("gravity", float(p["gravity"]) * scale)
            script("fuse", c["FUSE"])
            number(proj, "notHitscanInfo.physicsProperties.bounciness", float(p["bounce"]))
            for limit in ("min", "max"):
                number(proj, "notHitscanInfo.grenadeInfo." + limit + "DetonationDelay", round(1000 * float(p["fuse"])))
        if w.kind == "bfg":
            script("radius", float(p["damageradius"]) * scale)
            script("beam_width", float(p["beam_widthfly"]) * scale)
            script("max_power", c["MAXPOWER"])
        for field in ("notHitscanInfo.speed", "clientMinSpeed", "clientMaxSpeed"):
            number(proj, field, speed)
        number(proj, "maxRange", speed * float(p["fuse"]))
        flag(proj, "notHitscanInfo.fireFromMuzzle", p.get("launchfrombarrel") == "1")
        flag(proj, "notHitscanInfo.explodeOnImpact", p["detonate_on_world"] == "1")
        flag(proj, "notHitscanInfo.physicsProperties.noGravity", not float(p["gravity"]))
    elif w.kind in ("melee", "saw"):
        number(proj, "maxRange", float(w.fields["melee_distance"]) * scale)
    elif w.kind == "artifact":
        script("souls", w.maximum // int(w.fields["ammorequired"]))
        script("duration", c["DURATION"])
    if w.kind == "grabber":
        for key, value in (("range", 384*scale), ("throw", 1000*scale), ("hold", 72*scale),
                           ("limit", 3), ("cooldown", 1), ("reach", float(w.fields["melee_distance"])*scale),
                           ("shock", DAMAGE_SCALE * int(w.other[w.fields["def_melee"].lower()]["damage"]))):
            script(key, value)
        for i in range(1, 5):
            script(f"beep{i}", c[f"WARNING_BEEP_{i}"])
        for cue in ("snd_startfire", "snd_fireloop", "snd_electroloop", "snd_warning", "snd_release", "snd_stopfire"):
            check(cue + " =" in entry, "missing " + cue)
        catches = [key for key in w.other if key.endswith("_catch")]
        check(len(catches) == 7, "missing catch definitions")
        for key in catches:
            name = f"{tile}/{key}"
            value = DAMAGE_SCALE * int(w.other[key]["damage"])
            script(key, value)
            returned = edited("decls/projectile/bullets/" + name)
            hit = edited("decls/damage/bullets/" + name)
            number(hit, "damageParms.maxDamage", value)
            number(hit, "damageParms.headshotAddDamageScale", 1)
            number(returned, "notHitscanInfo.speed", 1000*scale)
            flag(returned, "notHitscanInfo.explodeOnImpact", True)
            flag(returned, "notHitscanInfo.physicsProperties.noGravity", True)
            entity = "entities/projectile/" + name
            check(decltext.unquote(returned.scalar("damageDecl")) == "decls/damage/bullets/" + name
                  and decltext.unquote(returned.scalar("notHitscanInfo", "entityDef")) == entity
                  and decltext.unquote(edited(entity).scalar("projectileDecl")) == "decls/projectile/bullets/" + name,
                  f"wrong projectile return linkage for {key}")
    if w.kind in ("melee", "grabber") and w.fields.get("flashpointlight") == "0":
        grab = w.kind == "grabber"
        if not grab:
            script("distance", float(w.fields["flashtarget"].split()[2]) * scale)
        radius = float(w.fields["light_barrel_upper_radius"] if grab else w.fields["flashradius"]) * scale
        fx = edited("effects/" + tile).get("editEvents").get("item[0]")
        number(fx, "lightParms.radius.x", radius if grab else radius / 2)
        check(decltext.unquote(fx.scalar("originType")) == "FX_ORG_TRACK_POS"
              and f'uses("entities/{tile}_lamp")' in entry, "untracked beam light")
    return dict(damage=amount, head_scale=head, speed=speed, pellets=int(proj.scalar("spawnCount")),
                spread=float(data.scalar("spreadParams", "spread")), recoil=recoil,
                clip=w.clip, capacity=w.maximum, charges=recipe.get("souls"))


def _check_timing(mount, w, states, hand_events, audit, check):
    roles = []
    if w.clip:
        roles = ["reloadinto", "reload", "reloadout"] if "RELOADRATE" in w.constants else ["reload"]
    if w.kind == "grabber":
        roles = ["d3_open", "d3_idleopen", "d3_close"]
    for role in roles:
        state = states[role]
        raw = mount.text(state["path"])
        frames, fps = (int(re.search(r"\b" + k + r"\s+(\d+)", raw)[1]) for k in ("numFrames", "frameRate"))
        check((frames, fps) == (state["frames"], state["fps"]), f"wrong source timing for {role}")
        audit[role + "_seconds"] = (frames - 1) / fps
        if role == "reload":
            # Leave the final three frames to the host's native exit blend.
            margin = w.constants.get("RELOAD_FRAME", w.constants.get("RELOAD_TO_IDLE", 0))
            expected = max(0, frames - 1 - (4 if "RELOADRATE" in w.constants else max(4, int(margin))))
            cue = re.search(r'event "ae_reloadWeaponRight"\s*\{\s*frame (\d+)', hand_events)
            check(cue and int(cue[1]) == expected, f"reload credit expected on frame {expected}")
            audit["reload_credit_frame"] = expected


def _check_member(mount, folder, pkg, salt, report, materials, stock, carrier, counts, findings):
    source = read.weapon(mount, pkg.source["weapon"])
    w = models.frame_view(mount, source)
    tile = pkg.target["tile"]
    base = folder / "meshes" / tile
    anims = folder / "animations" / tile
    prefix = f"mods/{salt}/"
    counts["weapons"] += 1

    def check(condition, message):
        if not condition:
            findings.append(f"{tile}: {message}")

    def material(raw):
        ref = raw.decode("ascii")
        check(ref.startswith(prefix) and (folder / "materials" / (ref[len(prefix):] + ".decl")).is_file(),
              f"unserved mesh material {ref}")

    def edited(stem):
        return decltext.parse((folder / (stem + ".decl")).read_text()).get("edit")

    entry = (folder / "scripts" / (tile + ".lua")).read_text()
    owners = set(re.findall(r'^owns\("([^"]+)"\)$', entry, re.MULTILINE))
    check(owners == {f"weapon/player/{tile}", f"weapons/{tile}", f"snapmaps/pickups/weapons/{tile}",
                     f"coop/pickup/{tile}_drop", f"coop/pickup/{tile}_one_use"} and
          'require("doom3_weapon").register(' in entry, "incomplete weapon script ownership")
    if w.kind == "artifact":
        env = folder / f"environments/{tile}_helltime.decl"
        check(env.is_file() and re.match(r"\s*\{\s*type\s+environment\b", env.read_text())
              and f'uses("environments/{tile}_helltime")' in entry, "missing typed Helltime environment")
    data = edited("decls/weapon/weapon/player/" + tile)
    ammo = edited("decls/ammo/ammo/player/" + tile)
    proj = edited("decls/projectile/bullets/" + tile)
    damage = edited("decls/damage/bullets/" + tile)
    check(report["source"] == w.name, "source entity changed")
    check(report["pickup_ammo"] == w.pickup, "pickup ammo changed")
    if w.pickup:
        prop = edited("decls/propitem/weapon/coop/" + tile)
        for key in ("additionalInventoryDecl", "alternateInventoryDecl"):
            check(int(prop.scalar(key, "item[0]", "count")) == w.pickup, "incorrect inventory grant")
    if not w.clip and w.pickup:
        check(f"pool_grant = {w.pickup}," in entry, "pool pickup amount missing")
    if "RELOADRATE" in w.constants:
        check("segmented = true" in entry and data.scalar("fireBreaksReload") == "true",
              "segmented reload lost its shoot transition")
    check(int(ammo.scalar("maxCount")) == (w.maximum or 1), "ammo capacity differs from player_base")
    audit = _audit_weapon(w, tile, entry, edited, data, proj, damage, check)
    check(tuple(report["offset"]) == w.view.offset and w.view.offset[0] > source.view.offset[0],
          "missing widescreen camera adjustment")
    check(decltext.unquote(data.scalar("zoomMode")) == "ZOOM_NONE", "inherited zoom")
    for layer in ("center", "center2", "light", "frame"):
        name = "d3_crosshair" + layer
        check(f'uses("materials/{name}")' in entry and (folder / f"images/{name}.bimage").is_file()
              and (folder / f"materials/{name}.decl").is_file(), "missing cursor layer " + layer)
    if w.kind == "soul":
        check("snd_ready =" in entry, "missing ready cue")
    check(int(proj.scalar("spawnCount")) == int(w.constants.get("NUMPROJECTILES", 1)), "wrong pellet count")
    check(float(data.scalar("spreadParams", "spread")) == float(w.fields.get("spread", 0)), "spread changed")
    check(decltext.unquote(data.scalar("subweb_normal")) == tile, "wrong hands subweb")
    if w.clip:
        check(int(data.scalar("validAmmoClips", "item[0]", "clipSize")) == w.clip, "wrong clip")
        check(int(data.scalar("validAmmoClips", "item[0]", "ammoPerReload")) ==
              w.constants.get("RELOADRATE", w.clip), "reload increment changed")
    if w.projectile:
        ent = decltext.unquote(proj.scalar("notHitscanInfo", "entityDef"))
        check(ent == f"entities/projectile/{tile}" and
              decltext.unquote(edited(ent).scalar("projectileDecl")) == "decls/projectile/bullets/" + tile,
              "projectile entity must point back to this weapon's own projectile")
    profiles = {}
    for stem in ("view", "world") if w.world else ("view",):
        model = w.view if stem == "view" else w.world
        rig = md5.read_mesh(mount.text(model.mesh))
        rot, _ = models.idle_pose(mount, model, rig, None if stem == "view" else models._grip(mount, w))
        info = (base / (stem + ".md6.decl")).read_text()
        joints = {name.lower(): i for i,name in enumerate(rig.joints)}
        for name, joint in (("muzzle", joints.get("barrel", joints.get("flash", joints.get("beam", 0)))),
                            ("shell_eject", joints.get("eject"))):
            if joint is None:
                continue
            for suffix in ("", "_right"):
                tag = re.search(r'tag "' + name + suffix + r'"\s*\{[^}]*rot \( ([^)]+)\)\s*parent "([^"]+)"', info)
                check(tag and tag[2] == rig.joints[joint], f"{stem} wrong joint for {name}{suffix}")
                if tag:
                    q = np.fromstring(tag[1], sep=" ")
                    axis = md5.quat_matrix(rot[joint]) @ md5.quat_matrix(q)
                    check(np.allclose(axis, np.eye(3), atol=1e-5), f"{stem} unaligned {name}{suffix}")
        mesh = parse_mesh((base / (stem + ".bmd6model")).read_bytes())
        skl = authoring.engine_name(salt, f"meshes/{tile}/{stem}.md6skl").encode()
        check(skl == mesh.skeleton_name and bool(mesh.meshes) == (w.name != "weapon_fists"),
              f"{stem} mesh or skeleton path mismatch")
        if stem == "view":
            from mounts.doom3.doom3 import material as d3mat
            split_indices = [
                si for si, s in enumerate(rig.surfaces)
                if s.material not in models.ARM_MATERIALS and d3mat.split_cutout_surface(mount, s) is not None
            ]
            digit_slots = 20 if report["screen"] is not None else 0
            for draw in mesh.meshes:
                index = int(draw.name.decode().removeprefix("surface_"))
                layer = index - len(report["surfaces"])
                if 0 <= layer < digit_slots:
                    ref = f"materials/screens/digit_{layer // 10}_{layer % 10}"
                    check(report["screen"] is not None and draw.material.decode() == authoring.engine_name(salt, ref),
                          "missing screen glyph")
                    continue
                if 0 <= layer - digit_slots < len(report["overlays"]):
                    source_index = report["overlays"][layer - digit_slots]
                    ref = materials[report["surfaces"][source_index]["shader"]]["overlays"][layer - digit_slots]
                    check(draw.material.decode() == authoring.engine_name(salt, ref), "wrong glow stage")
                    continue
                layer -= len(report["overlays"])
                if layer >= digit_slots:
                    src_i = split_indices[layer - digit_slots]
                    shader = report["surfaces"][src_i]["shader"]
                    ref = materials[shader]["material"]
                    check(draw.material.decode() == authoring.engine_name(salt, ref), f"wrong cutout view material for {shader}")
                    continue
                shader = report["surfaces"][index]["shader"]
                row = materials[shader]
                ref = row["screens"][w.name] if "screens" in row else (
                    row["opaque"] if index in split_indices else row["material"]
                )
                check(draw.material.decode() == authoring.engine_name(salt, ref), f"wrong view material for {shader}")
            info = (base / "view.md6.decl").read_text()
            check('tag "melee_trace"' in info, "missing melee_trace contact tag on view.md6")
            if not w.world:
                check(report["states"]["shoot"]["path"] != report["states"]["shoot_again"]["path"],
                      "missing second punch")
        profiles[stem] = profile_from_bmd6skl((base / (stem + ".bmd6skl")).read_bytes(), skl)
        for draw in mesh.meshes:
            material(draw.material)
            counts["triangles"] += len(draw.indices) // 6
        counts["rigs"] += 1
    pickup = bmodel.parse_surfaces((base / "pickup.bmodel").read_bytes())
    for name, *_ in pickup["ranges"]:
        material(name)
    web = (folder / f"decls/hands_subweb/{tile}.decl").read_text()
    check("hidden.md6anim" not in web and not (anims / "hidden.bmd6anim").exists(), "arms hidden in web")
    for clip in set(re.findall(r'"(animations/[^"]+\.md6anim)"', web)):
        check((folder / clip.replace(".md6anim", ".bmd6anim")).is_file(), f"missing animation {clip}")
    hand_events = (base / "hands.md6.decl").read_text()
    if w.view.takes("idle_empty"):
        check("Lerp(anim0,anim1,weaponLoadedBlend)" in web and
              f'"animations/{tile}/idle_empty.md6anim"' in web and
              f'"animations/{tile}/idle_empty_hands.md6anim"' in web, "empty magazine idle blend is missing")
    check(hand_events.count('"ae_fireWeaponRight"') == (3 if w.kind == "grenade" else 2),
          "missing or repeated primary fire event")
    check(hand_events.count('"ae_reloadWeaponRight"') == int(w.clip > 0), "wrong reload event count")
    check(hand_events.count('"ae_handsStartMeleeTraceTag"') == 1 and
          hand_events.count('"ae_handsEndMeleeTrace"') == 1 and
          "heavy_ar/mp_meleeforward" not in web, "missing authored two-tree melee state or trace event")
    decoded = {}
    for path in anims.glob("*.bmd6anim"):
        raw = path.read_bytes()
        info = verify_player_clip(raw)
        profile = carrier.profile if info["skel"] == view.STOCK_HANDS else profiles["view"]
        check(info["crc"] == profile.crc and info["skel"].encode() == profile.skel_path,
              f"{path.name} does not match its skeleton")
        if path.stem == "spin":
            check(spin.is_full_turn(raw), "barrel clip is not a full turn")
        decoded[path.stem] = info
        counts["clips"] += 1
    for state in report["states"].values():
        for key in ("hands", "clip"):
            info = decoded[Path(state[key]).stem]
            check((info["num_frames"], info["frame_rate"]) == (state["frames"], state["fps"]),
                  f"{state[key]} misses the source timeline")
        for frame, event, _ in state["events"]:
            check(0 <= frame < state["frames"] - 1, f"{event} outside playable frames")
    _check_timing(mount, w, report["states"], hand_events, audit, check)
    fire = decoded["shoot_hands"]
    check(int(data.scalar("firingInterval")) == w.interval_ms((fire["num_frames"] - 1) / fire["frame_rate"]),
          "wrong shot interval")
    comparison = poses.compare(mount, w, base, anims, report["states"], report["screen"], report["overlays"])
    check(comparison["max_error"] <= poses.ERROR_LIMIT,
          f"{comparison['worst']} exceeds the pose tolerance at {comparison['max_error']} units")
    comparison["hands"] = poses.compare_hands(mount, w, base, anims, report, stock, carrier)
    poses.check_hands(comparison["hands"], tile)
    comparison["weapon"] = audit
    return comparison


def verify(adapter, target, folder):
    folder = Path(folder)
    report = json.loads(folder.with_name(folder.name + ".emit.json").read_text())
    meta = modjson.read_sources(folder)
    salt = modjson.folder_salt(meta)
    packages = emit.members(target)
    findings = []
    if report["salt"] != salt or {p.id for p in packages} != set(report["members"]):
        raise ValueError("The emit report belongs to a different mod or weapon set.")
    files = emit.manifest(folder)
    for file in sorted(files.keys() | report["files"].keys()):
        if files.get(file) != report["files"].get(file):
            findings.append(f"File changed since emit: {file}")
    if findings:
        return {"ok": False, "findings": findings}
    doom = Path(resolve_local_path("DOOM_INSTALL"))
    sdk = sdk_lua()
    if sdk is None:
        raise ValueError("Set SNAPMAP_SDK_LUA to the Snapmap+ checkout's src/sdk/lua directory.")
    product = sdk.parents[2]
    counts = dict(weapons=0, rigs=0, clips=0, triangles=0, images=0)
    pose_checks = {}
    tiles = json.loads((folder / "editor/toybox.json").read_text())["tiles"]
    if set(tiles) != {"weapons/" + p.target["tile"] for p in packages}:
        findings.append("The Toybox entries do not match the package list.")
    if {p.stem for p in (folder / "scripts").glob("*.lua")} != {p.target["tile"] for p in packages}:
        findings.append("Unexpected or missing weapon entry script.")
    skin = {}
    expansion = next((p.source["expansion"] for p in packages if "expansion" in p.source), None)
    with read.Mount(adapter.locate(), expansion) as mount, read.Mount(adapter.locate()) as base:
        for name, identity in report["base_archives"].items():
            if name not in base.members or [base.archive(name), f"{base.members[name][1].CRC:08x}"] != identity:
                findings.append(f"Mounted base file has changed: {name}")
        for name, identity in report["archives"].items():
            if name not in mount.members or [mount.archive(name), f"{mount.members[name][1].CRC:08x}"] != identity:
                findings.append(f"Mounted source file has changed: {name}")
        stock, carrier, _ = view.stock_hands(str(doom))
        if target.id == "doom3-weapons":
            expected = json.loads(target.path.read_text(encoding="utf-8"))["player_skins"]
            if meta.get("player_skins") != expected:
                findings.append("Player skin differs from the pack manifest.")
            skin = skin_check.check(mount, folder, stock, report)
        for pkg in packages:
            pose_checks[pkg.target["tile"]] = _check_member(
                mount if pkg.source.get("expansion") else base, folder, pkg, salt, report["members"][pkg.id], report["materials"], stock, carrier, counts, findings)
    for key in ("clips", "frames", "source_wrists", "parked_wrists"):
        counts["hands_" + key] = sum(c["hands"][key] for c in pose_checks.values())
    for key in ("max_wrist_error", "max_wrist_degrees", "max_mount_error", "max_park_error", "max_reach",
                "max_upper_degrees", "min_finger_dot", "min_segment_dot", "min_elbow_dot"):
        reduce = min if key.startswith("min_") else max
        counts[key] = reduce(c["hands"][key] for c in pose_checks.values())
    counts["view_frames"] = sum(c["frames"] for c in pose_checks.values())
    counts["max_vertex_error_units"] = max(c["max_error"] for c in pose_checks.values())
    for path in (folder / "images").rglob("*.bimage"):
        bimage.parse(path.read_bytes())
        counts["images"] += 1
    findings.extend(sound.verify_sounds(folder, report["sound"], salt))
    contract = weapon_contract(folder)
    findings.extend(contract["findings"])
    native = native_gate.run(folder, doom_root=doom, sdk_lua=sdk)
    findings.extend(native["failures"])
    with paths.work_directory() as tmp:
        result = hands_web.check_folder(folder, product, doom, tmp)
        findings.extend(result["findings"])
        listing = tmp / "served.txt"
        if listing.is_file():
            # The product adds a content hash to each shared bank's request name.
            served = {re.sub(r"\.[0-9a-f]{16}\.bnk$", ".bnk", line.split("\t")[0])
                      for line in listing.read_text(encoding="utf-8", errors="replace").splitlines()
                      if "\tNOT SERVED\t" not in line}
            requested = set(authoring.EngineView(folder).requests())
            counts["requests"] = len(requested)
            findings.extend(f"Not served: {name}" for name in sorted(requested - served))
        else:
            findings.append("Missing product request listing.")
        for web in result["webs"]:
            web.pop("composed", None)
            if set(web["subwebs"]["added"]) != {p.target["tile"] for p in packages}:
                findings.append(f"Weapon subweb set differs on {web['web']}")
        if not result["webs"]:
            findings.append("No hands web was composed.")
    placed = ",".join(f"mods/{salt}/snapmaps/pickups/weapons/{p.target['tile']}" for p in packages)
    parity = draws.run(folder, target.id, salt, product, doom, placed=placed)
    if parity.get("exit") != 0 or not parity.get("summary") or parity["black"] or parity["diverges"]:
        findings.append(draws.text(parity))
    skin_parity = {}
    if skin:
        skin_parity = draws.run(folder, target.id, salt, product, doom, placed=f"mods/{salt}/player_skins/doom3_marine")
        if (skin_parity.get("exit") != 0 or not skin_parity.get("summary") or
                skin_parity["black"] or skin_parity["diverges"]):
            findings.append(draws.text(skin_parity))
    import os
    run = subprocess.run([paths.lua_host(), Path(__file__).with_name("probe.lua"), folder / "scripts",
                          *(p.target["tile"] for p in packages)], capture_output=True, text=True, timeout=30,
                         env={**os.environ, "SNAPMAP_SDK_LUA": str(sdk)})
    if run.returncode:
        findings.append(run.stderr.strip() or "Lua probe failed.")
    return {"ok": not findings, "counts": counts, "findings": findings, "contract": contract,
            "native": native, "hands": result, "parity": parity, "scripts": run.stdout.strip(),
            "pose_checks": pose_checks, "skin": skin, "skin_parity": skin_parity}


def gate(adapter, target, folder):
    out = Path(folder).with_name(Path(folder).name + ".gate.json")
    try:
        data = verify(adapter, target, folder)
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
        data = {"ok": False, "findings": [str(exc)]}
    from mounts.sdk.core.cachefs import atomic_write_bytes
    atomic_write_bytes(out, (json.dumps(data, indent=2) + "\n").encode())
    print(f"{target.name} offline gate {'passed' if data['ok'] else 'failed'}. {out}")
    print(data.get("counts", {}))
    for error in data["findings"][:12]:
        print(error)
    return 0 if data["ok"] else 1
