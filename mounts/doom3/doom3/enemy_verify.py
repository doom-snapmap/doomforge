"""Offline gate verification for emitted DOOM 3 enemy mods."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import re

from mounts.sdk.audit.mod_gate import audit_mod
from mounts.sdk.core import paths
from mounts.doom3.doom3 import enemies, enemy_emit, expansions, md5, read, sound
from mounts.sdk.doom2016.anim.player_clip import profile_from_bmd6skl, verify_player_clip
from mounts.sdk.doom2016.checks import native_gate, requires
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.modfolder import authoring, modjson
from mounts.sdk.local_paths import lua_env, resolve_local_path, sdk_lua
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _source_checks(cat, folder, rec, report, counts, findings):
    """Remount the model, script and attachments independently of the cook."""
    slug = rec["slug"]
    fields = cat.defs[rec["source"].lower()]
    model = cat.model(fields["model"])
    text = (folder / f"scripts/{slug}.lua").read_text(encoding="utf8")
    body = (folder / f"meshes/{slug}/body.md6.decl").read_text(encoding="utf8")
    bindings = rec["bindings"]
    actions = rec["actions"]

    def check(ok, message):
        if not ok:
            findings.append(f"{slug}: {message}")

    script = cat.scripts[fields["scriptobject"].lower()]
    check(script == rec["script"], "script object resolves to a different file")
    ai = read.uncomment(cat.mount.text(script))
    c = read.defines(ai)
    counts["scripts"] += 1
    check("attacks = " + enemy_emit._lua_table(actions, 2) in text, "Lua action list differs from receipt")
    check(bool(actions), "empty combat plan")
    counts["attacks"] += len(actions)
    if rec["archetype"] != "stationary":
        check(float(fields.get("damage_scale head", 1)) == rec["head_scale"]
              and fields.get("damage_zone head") == rec["head_zone"], "source head damage mismatch")
    expected = {v.lower() for k, v in fields.items() if k.startswith("def_projectile") and v}
    if fields.get("def_guided"):
        expected = {fields["def_guided"].lower()}
    if fields.get("def_asteroid"):
        expected.add(fields["def_asteroid"].lower())
    check(expected <= set(rec["source_projectiles"]), "missing source projectile")
    for shot in rec["projectiles"]:
        check((folder / (shot+".decl")).is_file() and f'decl("projectile", "{shot.split("/")[-1]}")' in text,
              f"unbound projectile {shot}")
        counts["projectiles"] += 1

    # The source script can deliver damage outside a frame command.
    if kick := fields.get("def_kickdamage"):
        check(kick.lower() in ai.lower() and any(a["kind"] == "melee" and a.get("hull")
              and a["damage"].endswith(kick.lower()) and a["windup"] == .5 for a in actions),
              "missing scripted kick")
    if "WRAITH_INVISIBLE_DELAY_MIN" in c:
        check("phase_shift =" in text, "missing phase cycle")
    for key, value in c.items():
        if key.endswith(("_CHARGE_SPEED", "_LEAP_SPEED")):
            check(any(abs(a.get("speed", 0) - value*md5.SCALE) < .01 for a in actions),
                  f"missing speed from {key}")
    if "def_tentacle" in fields:
        check(any(a.get("damage", "").endswith(fields["def_tentacle"].lower()) for a in actions),
              "missing tentacle damage")
    if "TURRET_FIRE_RATE" in c:
        check(any(a.get("interval") == c["TURRET_FIRE_RATE"] for a in actions), "incorrect turret cadence")
    if "def_poundgrounddamage" in fields:
        check("d3.pound(" in text and any(a["kind"] == "charge" for a in actions),
              "missing radial pound or charge")
    if "MALEDICT_FLAME_WALL_NUM" in c or "ARCH_FLAME_WALL_NUM" in c or "GUARDIAN_NUM_PROJECTILES" in c:
        check(rec["helper"] and any(a["kind"] == "summon" for a in actions), "missing summon")
    if "ARCH_FLAME_WALL_NUM" in c:
        check("d3.fire_line(" in text and "d3.incinerate(" in text, "missing fire attack")
    if "HUNTER_BERSERK_DURATION" in c or "INVUL_ATTACK_RATE_INVUL" in c:
        check("cycle =" in text, "missing powered cycle")
    if "HELLTIME_DODGE_RATE" in c:
        check("blink_delay =" in text, "missing dodge")
    if "damage_vagaryobject" in ai.lower() or "throwmoveable" in ai.lower():
        check("telekinetic" in text, "missing object throw")

    def materials(m, skin):
        key = read.key(skin or m.skin).removesuffix(".skin")
        return enemies.visible(cat.rig(m).materials, cat.skins.get(key, {}))

    draws = materials(model, fields.get("skin_xray") or fields.get("skin"))
    if ref := fields.get("def_head"):
        ref = ref.lower()
        child = cat.model(ref if ref in cat.models else cat.defs[ref]["model"])
        draws += materials(child, fields.get("skin_head_xray"))
    check(draws == rec["surfaces"], "visible model or head surfaces differ")
    prefix = "" if rec["campaign"] == "base" else rec["campaign"] + "_"
    for surface in draws:
        check(prefix + surface in report["materials"], f"unresolved surface {surface}")
        counts["surfaces"] += 1

    # Cover, activation and map sequences are retained clips. They are not
    # independent attacks in a free-standing arena. The Bernie family has a
    # dormant launch command without any projectile in its melee-only def.
    contexts = ("stepout", "rotout", "leanout", "crate", "surprise", "on_activate", "erebus6_intro")
    timings = {}
    for name, anim in model.anims.items():
        counts["bindings"] += 1
        row = bindings.get(name)
        if not row:
            check(False, f"missing animation {name}")
            continue
        paths = anim.path.split(",")
        check(row["paths"] == paths and row["commands"] == list(map(list, anim.commands)),
              f"{name} lost a take or frame command")
        for path in paths:
            if path not in timings:
                if path in getattr(cat.mount, "binary", {}):
                    motion = cat.mount.motion(path)
                    timings[path] = len(motion.positions), motion.fps
                else:
                    header = cat.mount.text(path)
                    timings[path] = tuple(int(re.search(rf"\b{k}\s+(\d+)", header)[1])
                                          for k in ("numFrames", "frameRate"))
        frames = max(2, sum(timings[p][0] for p in paths)-len(paths)+1)
        check(row["frames"] == frames and {timings[p][1] for p in paths} == {row["fps"]},
              f"{name} does not cover all source frames")
        events = re.search(r'\banim\s+"' + re.escape(row["clip"]) + r'"\s*\{((?:[^{}]|\{[^{}]*\})*)\}', body)
        for f, op, arg in anim.commands:
            if not op.startswith("sound") or not arg:
                continue
            key = arg.lower()
            if key.startswith("snd_"):
                key = fields.get(key, key).lower()
            if key in report["sound"]["silent"]:
                counts["silent_cues"] += 1
                continue
            sound_ref = rec["source_sounds"].get(key)
            frame = min(max(0, f-1), frames-2)
            check(sound_ref and events and re.search(
                rf'frame\s+{frame}\b[^}}]*sound\s+"{re.escape(sound_ref)}"', events[1]),
                f"{name} missing sound {key} at {frame}")
            counts["sound_cues"] += 1
        if name.startswith(contexts):
            continue
        rows = [a for a in actions if a.get("animation") == "hands_combat/" + name]
        shots = [(f, arg) for f, op, arg in anim.commands if op == "launch_missile"]
        if shots and expected:
            check(any(a.get("frames") == [f for f, _ in shots] and
                      a.get("tags") == [enemy_emit._canon_actor_joint(arg) for _, arg in shots] for a in rows),
                  f"{name} missing launch frames or joints")
        contacts = [(f, arg.lower()) for f, op, arg in anim.commands if op in ("melee", "attack_begin")]
        if contacts and name.startswith(("melee", "walk_attack", "invuln_melee", "helltime_attack", "berzerk_hit")):
            check(any(a["kind"] == "melee" and a.get("hull")
                      and a.get("frames") == [f for f, _ in contacts]
                      and all(h["damage"].endswith(arg) for h, (_, arg) in
                              zip(a.get("hits") or [a]*len(contacts), contacts, strict=True)) for a in rows),
                  f"{name} missing hull melee, contact frames or damage bindings")
        for f, op, arg in anim.commands:
            if op == "object_call" and arg in ("tentacle_attack_start", "incinerate", "flame_wall",
                                              "forgotten_spawn", "artillery_strike", "fire_bfg"):
                check(any(f in a.get("frames", [a.get("frame")]) for a in rows),
                      f"{name} missing {arg} at frame {f}")
    for role in ("walk", "run"):
        if role in model.anims or not all(role+s in model.anims for s in ("_left", "_right")):
            continue
        left, right = (bindings[role+s] for s in ("_left", "_right"))
        commands = left["commands"] + [[f+left["frames"]-1, op, arg] for f, op, arg in right["commands"]]
        check(bindings.get(role, {}).get("commands") == commands, f"{role} loses step commands")
        counts["paired_gaits"] += 1


def verify(adapter, target, folder: Path) -> dict:
    folder = Path(folder)
    report = json.loads(folder.with_name(folder.name + ".emit.json").read_text(encoding="utf-8"))
    meta = modjson.read_existing(folder)
    salt = modjson.folder_salt(meta)
    packages = enemy_emit.members(target)
    findings: list[str] = []

    if report.get("salt") != salt or {p.id for p in packages} != set(report.get("members", {})):
        raise ValueError("The emit report belongs to a different mod or DOOM 3 enemy set.")

    files = enemy_emit.manifest(folder)
    for file in sorted(files.keys() | report["files"].keys()):
        if files.get(file) != report["files"].get(file):
            findings.append(f"File changed since emit: {file}")
    if findings:
        return {"ok": False, "findings": findings}

    doom = Path(resolve_local_path("DOOM_INSTALL"))
    sdk = sdk_lua()
    if sdk is None:
        raise ValueError("Set SNAPMAP_SDK_LUA to the Snapmap+ checkout's src/sdk/lua directory.")

    counts = dict(enemies=0, rigs=0, clips=0, preview_bmodels=0, triangles=0, images=0,
                  scripts=0, attacks=0, projectiles=0, bindings=0, sound_cues=0, silent_cues=0,
                  paired_gaits=0, surfaces=0)
    prefix = f"mods/{salt}/"

    tiles = json.loads((folder / "editor/toybox.json").read_text(encoding="utf-8"))["tiles"]
    if set(tiles) != {p.target["slug"] for p in packages}:
        findings.append("Toybox tile keys do not match the enemy package list.")
    if {p.stem for p in (folder / "scripts").glob("*.lua")} != {p.target["slug"] for p in packages}:
        findings.append("Entry scripts in scripts/ do not match the enemy package list.")

    archives = report.get("campaign_archives") or {"base": report["archives"]}
    for campaign, sources in archives.items():
        with expansions.mount_for(adapter.locate(), campaign) as mount:
            cat = enemies.Catalog(mount)
            for rec in report["members"].values():
                if rec["campaign"] == campaign:
                    _source_checks(cat, folder, rec, report, counts, findings)
            for name, identity in sources.items():
                if name not in mount.members or [mount.archive(name), f"{mount.members[name][1].CRC:08x}"] != identity:
                    findings.append(f"Mounted {campaign} source file has changed: {name}")

    for pkg in packages:
        slug = pkg.target["slug"]
        counts["enemies"] += 1
        base = folder / "meshes" / slug
        anims = folder / "animations" / slug

        mesh = parse_mesh((base / "body.bmd6model").read_bytes())
        skl_eng = authoring.engine_name(salt, f"meshes/{slug}/body.md6skl").encode("ascii")
        if mesh.skeleton_name != skl_eng or not mesh.meshes:
            findings.append(f"{slug}: body.bmd6model skeleton mismatch or empty draw list")
        profile = profile_from_bmd6skl((base / "body.bmd6skl").read_bytes(), skl_eng)
        counts["rigs"] += 1

        for draw in mesh.meshes:
            ref = draw.material.decode("ascii")
            if not ref.startswith(prefix) or not (folder / "materials" / (ref[len(prefix):] + ".decl")).is_file():
                findings.append(f"{slug}: unserved MD6 material {ref}")
            counts["triangles"] += len(draw.indices) // 6

        prev = bmodel.parse_surfaces((base / "preview.bmodel").read_bytes())
        counts["preview_bmodels"] += 1
        for mat_raw, *_ in prev["ranges"]:
            ref = mat_raw.decode("ascii")
            if not ref.startswith(prefix) or not (folder / "materials" / (ref[len(prefix):] + ".decl")).is_file():
                findings.append(f"{slug}: unserved preview.bmodel material {ref}")

        web = (folder / f"decls/animweb/{slug}.decl").read_text(encoding="utf-8")
        for clip_ref in sorted(set(re.findall(r'"(animations/[^"]+\.md6anim)"', web))):
            if not (folder / clip_ref.replace(".md6anim", ".bmd6anim")).is_file():
                findings.append(f"{slug}: animWeb references missing clip {clip_ref}")

        expected = {row["clip"].replace(".md6anim", ".bmd6anim"): (row["frames"], row["fps"])
                    for row in report["members"][pkg.id]["bindings"].values()}
        for clip_path in sorted(anims.glob("*.bmd6anim")):
            info = verify_player_clip(clip_path.read_bytes())
            if info["crc"] != profile.crc or info["skel"].encode("ascii") != profile.skel_path:
                findings.append(f"{slug}: {clip_path.name} skeleton CRC or path mismatch")
            name = clip_path.relative_to(folder).as_posix()
            if name in expected and expected.pop(name) != (info["num_frames"], info["frame_rate"]):
                findings.append(f"{slug}: decoded frame count or rate mismatch in {name}")
            counts["clips"] += 1
        if expected:
            findings.append(f"{slug}: missing bound clips {sorted(expected)}")

    for img_path in sorted((folder / "images").rglob("*.bimage")):
        bimage.parse(img_path.read_bytes())
        counts["images"] += 1

    findings.extend(sound.verify_sounds(folder, report["sound"], salt, bank_stem="enemy", allow_residuals=True))

    audit = audit_mod(folder, run_sim=True, run_store=True)
    if not audit.ok:
        for sec_name, sec_data in audit.sections.items():
            if isinstance(sec_data, dict) and not sec_data.get("ok", True):
                findings.append(f"audit.{sec_name} failed: {json.dumps(sec_data.get('findings') or sec_data)[:240]}")

    native = native_gate.run(folder, doom_root=doom, sdk_lua=sdk)
    findings.extend(native["failures"])

    req = requires.check(
        str(paths.lua_host()),
        folder / "scripts",
        sdk,
        [p.target["slug"] for p in packages],
        {},
        env=lua_env(),
    )
    findings.extend(req["findings"])

    return {
        "ok": not findings,
        "counts": counts,
        "findings": findings,
        "audit": asdict(audit),
        "native": native,
        "requires": {k: v for k, v in req.items() if k != "traces"},
    }


def gate(adapter, target, folder: Path) -> int:
    out = Path(folder).with_name(Path(folder).name + ".gate.json")
    try:
        data = verify(adapter, target, folder)
    except Exception as exc:
        data = {"ok": False, "findings": [str(exc)]}
    from mounts.sdk.core.cachefs import atomic_write_bytes

    atomic_write_bytes(out, (json.dumps(data, indent=2, default=str) + "\n").encode("utf-8"))
    print(f"{target.name} offline gate {'passed' if data['ok'] else 'failed'}. {out}")
    print(data.get("counts", {}))
    for error in data["findings"][:12]:
        print(error)
    return 0 if data["ok"] else 1
