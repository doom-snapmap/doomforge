"""Compile authored prediction weights and the release pose of a thrown actor."""

from bisect import bisect_right
from math import acos, sin

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.particle_curve import points
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
from mounts.sdk.doom2016.anim import limbs
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame, dequant3
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.sdk.doom2016.units import metres_to_units


def _difficulty(row):
    levels = ("EASY", "MEDIUM", "HARD", "ULTRAVIOLENT", "NIGHTMARE")
    return levels.index(row.get("difficulty", "DIFFICULTY_EASY").removeprefix("DIFFICULTY_"))


def prediction(catalog, globals_, parents):
    tables = {}
    for row in globals_.get("projectilePredictionTables", []):
        curve = points(catalog, row["table"])
        xs = [x for x, _ in curve]
        if any(b <= a for a, b in zip(xs, xs[1:])):
            raise SourceError(f"Unordered prediction curve {row['table']}")
        bins = []
        for i in range(20):
            x = i / 20
            k = bisect_right(xs, x)
            if k == 0 or k == len(xs):
                weight = curve[0 if k == 0 else -1][1]
            else:
                a, b = curve[k-1], curve[k]
                weight = a[1] + (b[1]-a[1]) * (x-a[0]) / (b[0]-a[0])
            if weight < 0:
                raise SourceError(f"Negative prediction weight in {row['table']}")
            bins.append((bins[-1] if bins else 0) + weight)
        if not bins[-1]:
            raise SourceError(f"Empty prediction distribution in {row['table']}")
        tables.setdefault(row.get("name", "default"), []).append({
            "difficulty": _difficulty(row), "cumulative": [weight / bins[-1] for weight in bins]})
    rows = {r["parentEntityDef"]: r for r in globals_.get("entityDifficultyMappings", []) if "parentEntityDef" in r}
    accuracy = next((values for name in parents if name in rows
                     and (values := rows[name].get("offensiveModifiers", {}).get("predictionAccuracy"))), [])
    scales = [{"difficulty": _difficulty(row), "range": metres_to_units(row.get("multiplier", .01905))}
              for row in accuracy]
    return {"tables": tables, "ranges": scales}


def linear_throws(catalog, names):
    from mounts.doom_dark_ages.darkages.projectiles import inherited
    profiles = {}
    for name in names:
        source = inherited(catalog, "projectile", name)
        flight = source.get("notHitscanInfo")
        if not flight or flight.scalar("physicsProperties", "noGravity") != "true":
            continue
        entity = inherited(catalog, "entityDef", unquote(flight.scalar("entityDef")))
        size = entity.find("clipModelInfo", "size")
        radius = max(float(size.scalar(k, default="0")) for k in "xyz") / 2 if size else 0
        profiles[name] = {"speed": float(flight.scalar("speed", "defaultValue")),
                          "range": float(source.scalar("maxRange")), "radius": radius,
                          "dot": float(source.scalar("maxJointDot", default="-1"))}
        if profiles[name]["speed"] <= 0:
            raise SourceError(f"Nonpositive throw speed on {name}")
    return profiles


def actor_throw(catalog, clip_name, tags, event_map):
    from mounts.doom_dark_ages.darkages.animation import _arguments
    hold = None
    releases = []
    for row in sorted(event_map.children, key=lambda r: float(r.scalar("details", "frameNum", default="0"))):
        name = unquote(row.scalar("eventHandle"))
        if name not in ("ae_throwLostSoulSpawn", "ae_throwLostSoulThrow"):
            continue
        if "ANIM_EVENT_FLAG_DISABLED" in unquote(row.scalar("details", "flags", default="")).split():
            continue
        if int(row.scalar("details", "requiredConditions", "num", default="0")):
            raise SourceError(f"Conditional held-actor throw on {clip_name}")
        if name == "ae_throwLostSoulSpawn":
            hold = unquote(_arguments(row)[1][1])
        elif hold:
            frame = float(row.scalar("details", "frameNum", default="0"))
            releases.append(dict(release_pose(catalog, clip_name, frame, tags[hold]), tag=hold))
            hold = None
    if len(releases) > 1:
        raise SourceError(f"Multiple held-actor trajectories on one clip of {clip_name}")
    return next(iter(releases), None)


def release_pose(catalog, clip_name, frame, tag):
    clip = read_animation(catalog, catalog.find("anim", clip_name))
    rig = parse_skeleton(catalog.body(catalog.find("skeleton", clip.skeleton)))
    bone, offset, rotation = tag
    chain = []
    j = rig.joint_names.index(bone)
    while j >= 0:
        chain.append(j)
        j = rig.parents[j]
    chain.reverse()
    projected = clip.project({j: k for k, j in enumerate(chain)}, {})
    blob = AnimBlob(projected.r1_blob(0, "<"), "<")
    rotations = [rig.rotations[j] for j in chain]
    translations = [rig.translations[j] for j in chain]
    for i, j in enumerate(blob.maps["constR"]):
        rotations[j] = dequant3(*blob.constR[3*i:3*i+3])[0]
    for i, j in enumerate(blob.maps["constT"]):
        translations[j] = blob.constT[3*i:3*i+3]
    if not 0 <= frame <= clip.frames-1:
        raise SourceError(f"Actor release outside {clip_name} at {frame}")
    left = int(frame)
    rate = frame-left
    lr, lt = decode_frame(blob, left, "msb_stored", "contiguous")
    rr, rt = decode_frame(blob, min(left+1, clip.frames-1), "msb_stored", "contiguous")
    for j, a in lr.items():
        b = rr[j]
        dot = sum(x*y for x,y in zip(a,b))
        if dot < 0:
            b, dot = [-x for x in b], -dot
        angle = acos(min(1., dot))
        u, v = ((sin((1-rate)*angle)/sin(angle), sin(rate*angle)/sin(angle))
                if angle > .0001 else (1-rate, rate))
        rotations[j] = [x*u+y*v for x,y in zip(a,b)]
    for j, a in lt.items():
        translations[j] = [x+(y-x)*rate for x,y in zip(a,rt[j])]
    xyz, quat = limbs.model_pose(range(-1, len(chain)-1), rotations, translations)
    local = limbs._rot(quat[-1], offset)
    return {"position": [metres_to_units(a+b) for a, b in zip(xyz[-1], local)],
            "forward": list(limbs._rot(qmul(quat[-1], rotation), (1, 0, 0)))}
