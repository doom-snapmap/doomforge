"""The full treatment: every item a ported demon must carry, checked from its emit and its source data.

docs/PLATFORM.md, "Every port gets the full treatment" (owner, 2026-11-19): no demon is a lesser port than the first.
The gate's seventh section (``python -m doomforge gate <demon>``) checks each item of that list for one demon from what
the emit wrote (the folder, its report ``<folder>.emit.json``, its gore and sync tables) and what the demon's Eternal
closure says, and names the live step of each item only an eye or a run can judge. One row per check:
``{"item", "check", "ok", "detail"}``; ``live`` names the step of the one scripted confirmation where a row needs it.

Items (the first port's checklist, .re-discipline/archive/snapmap-plus-1-0/MILESTONES.md):

- **SnapMap rows**: the Toybox row (a stock row's heir naming the placeable, its strings in every language the mod
  carries, its icon), the placeable and its single encounter of the demon's number, the conductor's aiTypeList row
  (the stand-in's flag beside the number: the product's spawn-type registry) and globalAIMods row and no other edit of
  a game file: no wave, director table or group recipe (the owner, 2026-11-23), the kill stat and codex entry on the
  entityDef, and every SnapMap lookup a stock demon gets by its spawn type answered for the port (the data rows above,
  and the product's routes: the kill score and the Player Score).
- **Co-op**: every field the 18 stock co-op demons' entityDefs set alike is set alike on the port's.
- **The teleport-in**: the spawn entity is an heir of 2016's own with ``fxSizeScalar`` by height.
- **Legs**: when Eternal's rig decl gives two three-joint legs, 2016's leg rig is carried (the ground following on
  slopes and stairs): its walk IK decl named by the entity, the median clip's legs reproduced by 2016's solve, every
  base-pose knee bent to its clips' side.
- **Looks**: every hair card (a material whose Eternal passes are the hair programs) is drawn on 2016's own hair
  programs with its colour and alpha test.
- **Wounds**: every living wound of the Eternal container is a 2016 wound (or the reason it is not); each damage wound
  has its spheres, a damage group the md6Def has, a threshold the demon's health can take, and spheres a 2016 hit on
  the hit-test shapes of its damage groups' joints can enter (in the bind pose); every wound the brain reads is the
  engine's own (no count of the brain's) and every living wound shows what Eternal's shows (pieces, skin, sound,
  spray); and no wound opening, alone or in a kill, shows the room where Eternal's own drawing shows body (R-GV1).
- **Kills**: every Eternal sync interaction of the entity is written and playable, or not written for a reason (a
  crucible kill is not carried: PLATFORM Fidelity); glory, chainsaw and berserk each present when Eternal has them;
  every sound a clip row of the mod names is a sound decl the mod carries.
- **Attacks**: every attack-graph entry's via and destination node is a node of the emitted animWeb, and every node
  the brain can force names a clip the mod carries.
- **Clip rows**: no row on a clip's last frame (2016 never dispatches it on a clip stopped at its end, and dispatches it
  every think on a clip held there: md6def.last_row_frame), every sync's player release before its sync model's end
  (2016 stops the player's clip at the end; R-RF1), and no row that sets the pain field behind the alert cycle
  (``ae_enterPainState``: no state ever clears that pain, and the brain would hold on it for good; R-SK1).
- **Figures**: no constraint of a body's figure is stretched at the body's ragdoll start unless a row of that clip
  breaks it first (an AF solve that starts on a stretched constraint throws the bodies), and every hinge lies along
  one of its child joint's bind-pose axes, as 2016's own do (a hinge off its joint's axis made the solver spin the
  first port's cut-body arms at their angular cap and throw the body, R-RG1).
- **Console**: given the live bench's console summaries of the port and of a stock demon on the same run
  (``--console``), no warning class that names the port's own files and the stock demon does not raise.
- **The brain, stock numbers, death path, product API, targets**: the gate's sections 2 to 6, referenced.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from mounts.sdk.core.decl.decltext import parse, unquote

# a constraint whose anchor joint's distance to its parent body's joint differs this much (2016 units) from the bind
# pose at a ragdoll start is stretched: measured over 2016's own figures (850 md6Defs, 109 figures, 7,682 constraint
# starts on their clips' ae_aFStart / ae_startRagdoll rows: median 0, 99th percentile 6.2, the largest 25.06 on the
# hellified soldier's left_scapula in berserk_front_l), while the first port's thrown cut body started at 60 and 104
# (R-SO1, work/SO1/tools/stockaf.py)
STRETCH_UNITS = 25.1
CONDUCTOR = "generated/decls/entitydef/ai/conductor/coop/snapmap_default.decl"
# the Snapmap+ calls that answer a ported spawn type with its stand-in's (snapmap-plus kill_score.c)
PRODUCT_ROUTES = {"the kill's challenge score (snapAIScore)": "SnapAIScoreLookup",
                  "the map's Player Score field": "SnapPlayerScoreByType"}


def _row(rows, item, check, ok, detail="", live=None):
    r = {"item": item, "check": check, "ok": bool(ok), "detail": detail}
    if live:
        r["live"] = live
    rows.append(r)
    return r


def _tree(decls, t, n):
    text = decls.get((t, n))
    try:
        return parse(text) if text else None
    except Exception:       # noqa: BLE001 - a decl the reader cannot parse is reported by its own check
        return None


def _scalar(node, *path):
    if node is None:
        return None
    v = node.scalar(*path)
    return unquote(v) if v is not None else None


# ------------------------------------------------------------------------------------------------- SnapMap
def _q(text: str | None, key: str) -> list[str]:
    """Every quoted value a decl text writes for ``key``."""
    return re.findall(rf'\b{key}\s*=\s*"([^"]*)"', text or "")


def snapmap(rows, decls, report, mod, product: Path | None, peers: tuple[str, ...] = ()):
    """``peers``: the single encounters of the other demons of a pack's folder (each member is judged on its own rows;
    the folder carries every member's)."""
    item = "SnapMap rows"
    names = report.get("names", {})
    salt = report.get("salt", "")
    pre = f"mods/{salt}/"
    sm = report.get("snapmap") or {}

    def own(n):
        return n[len(pre):] if n and n.startswith(pre) else n
    toybox, entity, encounter = (own(names.get(k)) for k in ("toybox", "entitydef", "encounter"))
    text = decls.get(("snapeditorentitydef", toybox))
    _row(rows, item, "Toybox row present", text is not None, toybox or "no toybox name in the emit report",
         live="L-TOYBOX")
    placeables = [n for (t, n) in decls if t == "entitydef" and n.startswith("snapmaps/placeablesnapaiencounter/")]
    named = [own(v) for v in _q(text, "entityDef")] if text is not None else []
    if text is not None:
        inherit = (re.findall(r'\binherit\s*=\s*"([^"]*)"', text) or [None])[0]
        _row(rows, item, "Toybox row inherits its stand-in's row", inherit == sm.get("stands_in_for"),
             f"inherit {inherit}, stand-in {sm.get('stands_in_for')}")
        _row(rows, item, "Toybox row names the placeable", bool(named) and all(n in placeables for n in named),
             ", ".join(named) or "no entityDef")
        icon = _q(text, "previewImage")
        _row(rows, item, "Toybox icon is the mod's own image", bool(icon) and icon[0].startswith(pre),
             ", ".join(icon) or "no previewImage", live="L-TOYBOX")
        mj = json.loads((Path(mod) / "mod.json").read_text(encoding="utf-8")) if (Path(mod) / "mod.json").is_file()             else {}
        from mounts.sdk.doom2016.modfolder.authoring import read_catalogs
        strings = read_catalogs(Path(mod), mj)
        keys = sorted({k[len(salt) + 1:] if k.startswith(salt + "_") else k
                       for k in re.findall(r'"#str_([^"]+)"', text) if not k.startswith("snapproperty")})
        missing = [(lang, k) for lang, table in strings.items() for k in keys if k not in table]
        _row(rows, item, "Toybox strings in every language the mod carries", bool(keys and strings) and not missing,
             f"{len(keys)} strings x {len(strings)} languages" + (f"; missing {missing[:4]}" if missing else ""))
    for p in (named or placeables):
        to = [own(v) for v in _q(decls.get(("entitydef", p)), "encounterToSpawn")]
        _row(rows, item, "the placeable spawns the demon's single encounter", to == [encounter], f"{p} -> {to}")
    member = _q(decls.get(("snapaiencounter", encounter)), "memberType")
    number = str(sm.get("number"))
    _row(rows, item, "single encounter of the demon's number", member == [number],
         f"{encounter}: memberType {member}, number {number}")
    cond = mod_text(mod, CONDUCTOR) or ""
    want = f"{sm.get('conductor_type') or sm.get('spawn_flag')} {number}"
    _row(rows, item, "conductor aiTypeList row (the stand-in's flag beside the number: the product's type registry)",
         f'"{want}"' in cond, want, live="L-SCORE")
    # the owner, 2026-11-23: a port joins no wave, director table or group recipe; it is placed by its single encounter
    encounters = sorted(n for (t, n) in decls if t == "snapaiencounter")
    _row(rows, item, "no encounter but its single one (a port joins no wave)",
         encounters == sorted({encounter, *(own(p) for p in peers)}), ", ".join(encounters))
    edits = sorted(r for r in _requests(mod) if r.startswith("generated/decls/") and f"/{pre}" not in r)
    _row(rows, item, "no game file edited but the conductor (no director table, wave or group recipe)",
         edits == [CONDUCTOR], ", ".join(edits))
    stock_cond = _stock_text(CONDUCTOR)
    if stock_cond is not None and cond:              # no conductor edit at all: the aiTypeList row above says so
        added = _added_rows(stock_cond, cond)
        _row(rows, item, "the conductor edit adds the type rows alone (aiTypeList, globalAIMods)",
             bool(added) and all(k in ("aiTypeList", "globalAIMods") for k, _v in added),
             "; ".join(f"{k}: {v}" for k, v in added))
    stat = _q(decls.get(("entitydef", entity)), "aiDeathStat")
    _row(rows, item, "kill stat on the entityDef is the stand-in's", stat == [sm.get("kill_stat")],
         f"{stat} (stand-in {sm.get('kill_stat')})")
    # the demon's own entry: the one its entityDef names (a pack's folder carries every member's, each counting its own
    # stand-in's kill stat; judging them all against this member's failed the third member's pack, R-RF1)
    codex = [n for n in (own(v) for v in _q(decls.get(("entitydef", entity)), "aiDeathCodex")) if ("codex", n) in decls]
    kills = [v for n in codex for v in re.findall(r'killsStat\s*=\s*"([^"]*)"', decls[("codex", n)])]
    _row(rows, item, "codex entry from Eternal's text, counting the stand-in's kill stat",
         bool(codex) and kills == [sm.get("kill_stat")] * len(codex), ", ".join(codex) or "none", live="L-CODEX")
    _row(rows, item, "no snapAIScore of its own (the product answers the stand-in's)",
         not [n for (t, n) in decls if t == "snapaiscore"], ", ".join(n for (t, n) in decls if t == "snapaiscore"))
    # every SnapMap lookup keyed by spawn type a stock demon gets: the data rows above, and the product's routes
    if product is None:
        _row(rows, item, "product routes for spawn-type lookups", False, "no product checkout (SNAPMAP_SDK_LUA)")
    else:
        backend = product / "src" / "backend"
        table = backend / "signatures_table.gen.h"
        routes = backend / "kill_score.c"
        registry = table.read_text(encoding="utf-8") if table.is_file() else ""
        src = routes.read_text(encoding="utf-8") if routes.is_file() else ""
        for what, sig in PRODUCT_ROUTES.items():
            consumer = "lookup" if sig == "SnapAIScoreLookup" else "score"
            # Check both the signature and its live consumer. A table entry alone
            # need not be installed or translate the custom spawn type.
            registered = f'"{sig}"' in registry and f"sh_sig_resolve_id(module_base, SH_SIG_{sig}," in src
            translated = f"g_{consumer}(rules, sh_kill_score_type(type, sh_modserve_spawn_type_standin)" in src
            _row(rows, item, f"spawn-type lookup answered as the stand-in: {what}", registered and translated,
                 f"{sig} in {table.name} and {consumer}_detour in {routes.name}", live="L-SCORE")


def _requests(mod: Path) -> set[str]:
    from mounts.sdk.doom2016.modfolder.authoring import EngineView

    return EngineView(Path(mod)).requests()


def _stock_text(request: str) -> str | None:
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.doom_eternal.eternal.emit.base import _doom_root

    try:
        return StockIndex(_doom_root()).read(request).decode("utf-8", "replace")
    except (KeyError, FileNotFoundError):
        return None


def _added_rows(stock: str, edited: str) -> list[tuple[str, str]]:
    """What an edited copy of a game decl changes under its ``edit`` block: (key, what) per list grown (its new items'
    text) or other field changed."""
    from mounts.sdk.core.decl.decltext import Node, write

    a, b = parse(stock).get("edit"), parse(edited).get("edit")
    out = []
    if a is None or b is None:
        return [("edit", "missing")]
    have = {c.key: c for c in a.children}
    for c in b.children:
        old = have.get(c.key)
        if old is not None and old.is_block == c.is_block and (
                write(Node("", children=[old])) == write(Node("", children=[c])) if c.is_block else old.value == c.value):
            continue
        if old is not None and c.is_block and old.is_block:
            ours = {write(x) for x in old.children if x.key.startswith("item[")}
            new = [x for x in c.children if x.key.startswith("item[") and write(x) not in ours]
            out += [(c.key, " ".join(write(x).split())[:120]) for x in new] or [(c.key, "changed")]
        else:
            out.append((c.key, "added" if old is None else "changed"))
    return out


def mod_text(mod: Path, request: str) -> str | None:
    from mounts.sdk.doom2016.modfolder.authoring import EngineView

    return EngineView(Path(mod)).text(request)


# ------------------------------------------------------------------------------------------------- co-op
def coop(rows, decls, report, root: Path):
    from mounts.sdk.core.decl.decltext import Node, write
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap import contract as C, stock as S

    index = StockIndex(root)
    st = S.StockText(index)
    demons = S.read(index)
    salt = report.get("salt", "")
    entity = (report.get("names", {}).get("entitydef") or "")[len(f"mods/{salt}/"):]
    ent = _tree(decls, "entitydef", entity)
    edit = ent.get("edit") if ent is not None else None
    bad = []
    for path, node in C.coop_deltas(st, demons):
        have = edit.find(*path) if edit is not None else None
        if have is None or write(Node("", children=[have])) != write(Node("", children=[node])):
            bad.append(".".join(path))
    _row(rows, "co-op", "the fields every stock co-op demon sets alike", edit is not None and not bad,
         f"{len(C.coop_deltas(st, demons))} fields" + (f"; differ {bad[:6]}" if bad else ""), live="L-COOP (read: co-op is read, not played)")


# ------------------------------------------------------------------------------------------------- teleport-in
def teleport(rows, decls, report):
    from mounts.sdk.doom2016.effects.teleport import TELEPORT_ENTITYDEF

    pre = f"mods/{report.get('salt', '')}/"
    entity = (report.get("names", {}).get("entitydef") or "")[len(pre):]
    fx = _q(decls.get(("entitydef", entity)), "spawnFXEntityDef")
    name = fx[0][len(pre):] if fx and fx[0].startswith(pre) else (fx[0] if fx else None)
    text = decls.get(("entitydef", name)) if name else None
    inherit = re.findall(r'\binherit\s*=\s*"([^"]*)"', text or "")
    scalar = re.findall(r"fxSizeScalar\s*=\s*([-\d.e]+)", text or "")
    _row(rows, "teleport-in", "the spawn entity is 2016's own teleport, scaled by the demon's height",
         text is not None and inherit == [TELEPORT_ENTITYDEF] and bool(scalar) and float(scalar[0]) > 0,
         f"{name}: inherit {inherit}, fxSizeScalar {scalar}", live="L-SPAWN")


# ------------------------------------------------------------------------------------------------- legs
def legs(rows, decls, report):
    """2016's leg rig carried when Eternal's rig decl gives two three-joint legs: the walk IK decl named by the entity,
    the median clip's legs reproduced by 2016's solve, and every base-pose knee bent to its clips' side (a knee bent
    against them makes 2016's solve turn the thigh over: legrig.bend_knees, R-SO2)."""
    from mounts.doom_eternal.eternal.rules.animation import legrig as LR

    item = "legs"
    rig = report.get("leg_rig") or {}
    if not rig.get("carried") and not rig.get("solve_error_median"):
        # the solve was never tried: no rig decl, or no two three-joint legs in it (a skipped tail does not count)
        _row(rows, item, "2016's leg rig is carried when Eternal's rig gives two three-joint legs", True,
             rig.get("reason") or "no leg rig in the report")
        return
    pre = f"mods/{report.get('salt', '')}/"
    entity = (report.get("names", {}).get("entitydef") or "")[len(pre):]
    walk = _q(decls.get(("entitydef", entity)), "walkIKDecl")
    median = rig.get("solve_error_median") or {}
    _row(rows, item, "2016's leg rig is carried (its walk IK decl named by the entity)",
         rig.get("carried") and walk == [rig.get("walkik")], rig.get("reason") or f"walkIKDecl {walk}", live="L-LEGS")
    _row(rows, item, "2016's solve reproduces the median clip's legs",
         median and median.get("knee", 99) <= LR.SOLVE_KNEE_LIMIT and median.get("thigh", 999) <= LR.SOLVE_THIGH_LIMIT,
         f"median clip knee {median.get('knee')} units, thigh {median.get('thigh')} degrees; worst "
         f"{(rig.get('solve_error') or {}).get('knee')} units, {(rig.get('solve_error') or {}).get('thigh')} degrees")
    knees = rig.get("knees") or {}
    against = [f"{side} {k.get('base_bend_after_deg')} deg" for side, k in sorted(knees.items())
               if k.get("clips_bend_to_hinge", 0) >= LR.HINGE_AGREEMENT and (k.get("base_bend_after_deg") or 0) <= 0]
    if not knees:
        detail = ("the emit report holds no knee check: the folder was emitted before the knee rule "
                  "(legrig.bend_knees); emit it again")
    else:
        detail = "; ".join(against) or ", ".join(f"{s} {k.get('base_bend_deg')} -> {k.get('base_bend_after_deg')} deg "
                                                 f"(clips {k.get('clips_median_bend_deg')} deg)"
                                                 for s, k in sorted(knees.items()))
    _row(rows, item, "every base-pose knee bends to the side its clips bend it", bool(knees) and not against, detail)


# ------------------------------------------------------------------------------------------------- looks
def hair(rows, decls, src):
    """Every material the mod writes whose Eternal passes are the hair programs is drawn on 2016's own hair programs,
    with its colour map and alpha test, its pre-pass, shadow and blended edge on Snapmap+'s variants that dissolve with
    the body (doomforge.eternal.rules.board.hair, R-SO2)."""
    from mounts.sdk.core.decl.inherit import chain, overlay
    from mounts.doom_eternal.eternal.rules.board import hair as H

    cards, wrong = [], []
    for name in src.names("material2"):
        text = decls.get(("material", name))
        if text is None:
            continue
        try:
            view = overlay(chain(lambda t, n: parse(src._read(t, n)) if src.has(t, n) else None, "material2", name))
        except ValueError:          # a decl the strict reader cannot parse (DeclSyntaxError) is no hair card's
            continue
        passes = view.find("edit", "Passes") if view is not None else None
        if passes is None or not H.is_hair({p.key: unquote(p.scalar("prog") or "") for p in passes.children
                                           if p.is_block}):
            continue
        cards.append(name)
        if not all(line in text for line in H.PROGRAM_LINES) or not re.search(r"^sparediffusemap\t\S", text, re.M) \
                or not re.search(r"^hairparms\t\{", text, re.M):
            wrong.append(name)
    _row(rows, "looks", "every hair card is drawn on 2016's hair programs with its colour, alpha test and death fade",
         not wrong,
         ("not on them: " + ", ".join(wrong)) if wrong else (", ".join(cards) or "no hair card"),
         live="L-HAIR" if cards else None)


# ------------------------------------------------------------------------------------------------- wounds
def _bind_world(skeleton: bytes) -> dict[str, tuple[tuple, tuple]]:
    """joint (lower case) -> (rotation x,y,z,w, position) in the bind pose model space, 2016 units."""
    from mounts.doom_eternal.eternal.rules.model.retarget import SE, _qmul, _rot

    table = SE.joint_table(skeleton)
    bind = SE.bind_pose(skeleton)
    world = []
    for j, (_name, parent) in enumerate(table):
        q, t = tuple(bind[j][0]), tuple(bind[j][1])
        n = math.sqrt(sum(c * c for c in q)) or 1.0
        q = tuple(c / n for c in q)
        if 0 <= parent < j:
            pq, pt = world[parent]
            world.append((_qmul(pq, q), tuple(pt[k] + _rot(pq, t)[k] for k in range(3))))
        else:
            world.append((q, t))
    return {name.lower(): world[j] for j, (name, _p) in enumerate(table)}


def _md6_groups(text: str) -> tuple[dict, dict]:
    """(damage group -> joints, hit-test group -> [(joint, offset, radius)]) of an emitted md6Def."""
    damage: dict[str, list[str]] = {}
    for m in re.finditer(r'damageGroup "([^"]+)" \{([^}]*)\}', text):
        damage[m.group(1)] = m.group(2).split()
    for m in re.finditer(r'damageGroup "([^"]+)" = damageGroup "([^"]+)"', text):
        damage[m.group(1)] = damage.get(m.group(2), [])
    hits: dict[str, list] = {}
    for m in re.finditer(r'hitTestGroup "([^"]+)" \{(.*?)\n\t\t\}', text, re.S):
        rows = []
        for s in re.finditer(r'(\w+) \{\s*offset \( ([-\d.e]+) ([-\d.e]+) ([-\d.e]+) \)\s*radius ([-\d.e]+)', m.group(2)):
            rows.append((s.group(1).lower(), tuple(float(s.group(i)) for i in (2, 3, 4)), float(s.group(5))))
        hits[m.group(1)] = rows
    return damage, hits


def _points(centre, radius, n=26):
    """Points on a sphere's surface: the six axes, the twelve edges and the eight corners of its cube, normalised."""
    dirs = []
    for x in (-1, 0, 1):
        for y in (-1, 0, 1):
            for z in (-1, 0, 1):
                if (x, y, z) != (0, 0, 0):
                    d = math.sqrt(x * x + y * y + z * z)
                    dirs.append((x / d, y / d, z / d))
    return [tuple(centre[k] + radius * d[k] for k in range(3)) for d in dirs[:n]]


def _shapes(hits: dict, bind: dict) -> list[tuple[tuple, float, str]]:
    """Every hit-test sphere of the md6Def's live groups (a group named for a damaged state stands in for one that is
    gone, not beside it) in the bind pose: (centre, radius, joint)."""
    from mounts.doom_eternal.eternal.rules.model.retarget import _rot

    out = []
    for g, rows in hits.items():
        if "damaged" in g.lower():
            continue
        for joint, off, rad in rows:
            if joint in bind:
                q, t = bind[joint]
                out.append((tuple(t[k] + _rot(q, off)[k] for k in range(3)), rad, joint))
    return out


SHOT_DIRECTIONS = [(math.cos(math.radians(a)) * math.cos(math.radians(e)), math.sin(math.radians(a)) *
                    math.cos(math.radians(e)), -math.sin(math.radians(e)))
                   for e in (0.0, 30.0) for a in (range(0, 360, 360 // 16) if e == 0.0 else range(0, 360, 90))]


def _shots(spheres: list, joints: set, shapes: list) -> tuple[int, int]:
    """Shots at a wound from 20 directions (16 level, 4 from 30 degrees above) at its sphere centres: how many first
    meet a hit-test shape of the wound's damage-group joints at a point inside one of its spheres (2016 counts a hit
    for the wound only so: the shape the shot meets names the joint, the spheres the wound)."""
    reached = total = 0
    for c, _r in spheres:
        for d in SHOT_DIRECTIONS:
            o = tuple(c[k] - d[k] * 4000.0 for k in range(3))
            best, first = None, None
            for sc, sr, joint in shapes:
                oc = tuple(o[k] - sc[k] for k in range(3))
                b = sum(oc[k] * d[k] for k in range(3))
                disc = b * b - (sum(x * x for x in oc) - sr * sr)
                if disc < 0:
                    continue
                t = -b - math.sqrt(disc)
                if t >= 0 and (best is None or t < best):
                    best, first = t, joint
            total += 1
            if first in joints:
                hit = tuple(o[k] + d[k] * best for k in range(3))
                reached += any(math.dist(hit, wc) <= wr for wc, wr in spheres)
    return reached, total


def weapon_overrides(demon: str) -> set[str]:
    """The wounds Eternal opens only in another wound's place when a named weapon strikes it
    (``weaponSpecificOverride``): DOOM 2016 has no weapon-specific wound, so the base wound is carried and these are
    not living wounds of their own."""
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    src = EternalDecls(P.inventory(demon))
    out = set()
    for name in src.names("gorewounds"):
        for m in re.finditer(r'\bwound\s*=\s*"([^"]+)"', src._read("gorewounds", name).split("weaponSpecificOverride", 1)[-1]
                             if "weaponSpecificOverride" in src._read("gorewounds", name) else ""):
            out.add(m.group(1).rsplit("/", 1)[-1])
    return out


def wounds(rows, decls, report, gore: dict | None, mod: Path, salt: str, overrides: set[str] = frozenset()):
    from mounts.doom_eternal.eternal.audit.core import Mod

    item = "wounds"
    if not gore:
        _row(rows, item, "the gore table is beside the folder", False, "no <folder>.gore-expected.json")
        return
    wd = {n.rsplit("/", 1)[-1]: n for (t, n) in decls if t == "gorewounds"}
    entity = (report.get("names", {}).get("entitydef") or "")[len(f"mods/{salt}/"):]
    ent = _tree(decls, "entitydef", entity)
    health = None
    for path in (("edit", "health"), ("edit", "aiHealth", "components", "components[0]", "max")):
        v = _scalar(ent, *path)
        if v:
            health = float(v)
            break
    m = Mod(mod)
    md6 = (report.get("names", {}).get("md6def") or "")
    md6_text = m.view.text(f"generated/decls/md6def/{md6}.decl") or ""
    damage, hits = _md6_groups(md6_text)
    mesh = re.search(r'mesh "([^"]+)"', md6_text)
    skl = m.view.path("generated/skeleton/" + mesh.group(1).replace(".md6mesh", ".bmd6skl")) if mesh else None
    bind = _bind_world(skl.read_bytes()) if skl and skl.is_file() else {}
    shapes = _shapes(hits, bind)
    missing, unreachable, over, ok_n = [], [], [], 0
    for w in gore.get("wounds", []):
        if w["wound"] not in gore.get("living", []) or w["wound"] in overrides:
            continue
        name = wd.get(w["wound"])
        if name is None:
            missing.append(w["wound"])
            continue
        tree = _tree(decls, "gorewounds", name)
        dr = tree.find("edit", "damageRequirements") if tree is not None else None
        groups = [unquote(c.value) for c in (dr.find("damageGroups").children if dr is not None and dr.find("damageGroups")
                                             else []) if c.key.startswith("item[")]
        need = float(_scalar(tree, "edit", "damageRequirements", "totalDamageRequiredToGore") or 0)
        if health and need >= health:
            over.append(f"{w['wound']} {need:g} >= {health:g}")
        spheres = []
        for s in re.finditer(r'x = ([-\d.e]+);\s*y = ([-\d.e]+);\s*z = ([-\d.e]+);\s*w = ([-\d.e]+);',
                             decls.get(("gorewounds", name), "")):
            spheres.append((tuple(float(s.group(i)) for i in (1, 2, 3)), float(s.group(4)) + 5.0))
        if not groups:
            ok_n += 1                      # a wound that lists no group opens on any hit of any group (2016's rule)
            continue
        joints = {j.lower() for g in groups for j in damage.get(g, [])}
        reached, total = _shots(spheres, joints, shapes)
        if not spheres or not reached:
            unreachable.append(f"{w['wound']} ({reached} of {total} shots)")
        else:
            ok_n += 1
            w["shot_share"] = round(reached / total, 3)
    _row(rows, item, "every living Eternal wound is a 2016 wound", not missing, ", ".join(missing[:8]))
    _row(rows, item, "a threshold the demon's health can take", not over, "; ".join(over[:6]) or f"health {health:g}"
         if health else "health not read")
    _row(rows, item, "a shot from outside the body reaches each damage wound: its first hit-test shape is of the wound's "
         "damage groups and the hit lies in its spheres", not unreachable,
         f"{ok_n} reachable" + (f"; unreachable {unreachable[:6]}" if unreachable else ""), live="L-WOUNDS")
    share = sorted((w.get("shot_share"), w["wound"]) for w in gore.get("wounds", []) if w.get("shot_share") is not None)
    if share:
        _row(rows, item, "the share of shots that reach each wound (rays from 20 directions at its spheres, bind pose; "
             "the lowest first)", True, ", ".join(f"{n} {c:.2f}" for c, n in share[:14]))


# what a wound the brain reads must be: the engine's own (R-GV1)
_WOUND_LIST = re.compile(r'IsWoundActive", params = \{ (?:invertLogic = true, )?woundList = \{ ([^}]*)\}')
_WOUND_ACTIVE = re.compile(r"\bA\.wound_active = function\((.*?)\n  end\n", re.S)


def wound_state(rows, decls, scripts: dict, gore: dict | None, salt: str):
    """Every wound the brain's graph reads (IsWoundActive) is the engine's: the demon's gore graph has a node of its
    name, and the brain asks the engine for it (the adapter's ``wound_active`` reads ``e:wounds_open()``), keeping no
    count of its own (R-GV1: a second count on the damage zone took the cannon away while the engine never opened the
    wound, so the player saw nothing). And every living wound shows what Eternal's shows: its pieces (a breakable for
    each destructible, its entityDef carried), the skin it cuts hidden (or a kit shown), its sound, and its spray on
    an item of the gore graph's effect decl."""
    item = "wounds"
    demon = (gore or {}).get("demon")
    # a pack's scripts and decls hold every member's: the member's wounds are those of its own Eternal folder
    # ("<demon>/<wound>"), its gore graphs its own (_own_graphs)
    named = sorted({w.strip().strip('"') for text in scripts.values() for m in _WOUND_LIST.finditer(text)
                    for w in m.group(1).split(",") if w.strip()})
    if demon:
        named = [w for w in named if w.split("/", 1)[0] == demon]
    graphs = "\n".join(_own_graphs(decls, gore).values())
    nodes = set(re.findall(r'\bname = "([^"]+)";\s*position', graphs))
    readers = [m.group(1) for text in scripts.values() for m in _WOUND_ACTIVE.finditer(text)]
    engine = bool(readers) and all("wounds_open(" in r for r in readers)
    missing = [w for w in named if w.rsplit("/", 1)[-1] not in nodes]
    detail = (f"{len(named)} wound(s) read: {', '.join(named[:6])}" if named else "the graph reads no wound") + \
             ("" if engine or not named else "; the brain counts them itself instead of asking the engine") + \
             (f"; no gore node for {', '.join(missing)}" if missing else "")
    _row(rows, item, "every wound the brain reads (IsWoundActive) is the engine's own: a gore node of its name, read "
         "with e:wounds_open(), no count of the brain's", (engine or not named) and not missing, detail,
         live="L-WEAPON-LOSS" if named else None)
    if not gore:
        return
    wd = {leaf: n for leaf, (n, _v) in _own_wounds(decls, gore.get("demon")).items()}
    fx_conditions = set()
    for g in re.findall(r'fxDecl = "(?:mods/%s/)?(?:effects/)?([^"]+)"' % re.escape(salt), graphs):
        fx_conditions |= set(re.findall(r'"(FX_[A-Z0-9_]+)"', decls.get(("fx", g), "")))
    short = []
    for w in gore.get("wounds", []):
        if w["wound"] not in gore.get("living", []) or w["wound"] not in wd:
            continue
        text = decls.get(("gorewounds", wd[w["wound"]]), "")
        lack = []
        pieces = [p for p in w.get("pieces") or [] if p.get("decl")]
        spawned = re.findall(r'entityDef = "(?:mods/%s/)?([^"]+)"' % re.escape(salt), text)
        if len(spawned) < len(pieces) or any(("entitydef", e) not in decls for e in spawned):
            lack.append(f"pieces {len(spawned)} of {len(pieces)}")
        port = w.get("port") or {}
        if w.get("skin_cut") and not port.get("hidden_meshes") and not w.get("shows"):
            lack.append("no skin hidden")
        if w.get("sound") and "soundToPlay" not in text:
            lack.append("no sound")
        spray = re.search(r'sprayFX = "([^"]+)"', text)
        if spray and spray.group(1) not in fx_conditions:
            lack.append(f"spray {spray.group(1)} raises no item of the gore effect decl")
        if lack:
            short.append(f"{w['wound']} ({'; '.join(lack)})")
    _row(rows, item, "every living wound shows what Eternal's shows: its pieces, the skin it cuts, its sound, its spray",
         not short, "; ".join(short[:6]), live="L-WOUNDS")


def _generated(report: dict | None) -> dict:
    """The tables the emitter generated beside the brain, kind -> module name (the emit report's ``scripts.generated``:
    the brain's name, R-UC1), {} for an emit that records none."""
    return dict((((report or {}).get("scripts") or {}).get("generated") or {}))


def _own_graphs(decls: dict, gore: dict | None) -> dict[str, str]:
    """The text of the demon's own 2016 gore graphs: its model's (``ai/<container leaf>``) and its sync bodies' and kill
    wounds' (the gore table's ``helpers`` and ``event_wounds``). Every gore graph of the folder when the table is
    missing. A pack's folder holds every member's, and one member's node or effect must not stand for another's."""
    every = {n: v for (ty, n), v in decls.items() if ty == "goregraph"}
    if not gore or not gore.get("container"):
        return every
    own = {"ai/" + gore["container"].rsplit("/", 1)[-1]}
    own |= {h.get("graph") for h in gore.get("helpers") or [] if h.get("graph")}
    own |= {r.get("graph") for r in gore.get("event_wounds") or [] if r.get("graph")}
    own = {g.split("/", 2)[-1] if g.startswith("mods/") else g for g in own}
    pending = list(own)
    while pending:
        text = every.get(pending.pop(), "")
        for entity in re.findall(r'entityDef = "(?:mods/[^/]+/|entities/)?([^"]+)"', text):
            body = decls.get(("entitydef", entity), "")
            for child in re.findall(r'goreGraph = "(?:mods/[^/]+/|decls/goregraph/)?([^"]+)"', body):
                if child not in own:
                    own.add(child)
                    pending.append(child)
    return {n: v for n, v in every.items() if n in own}


def _own_pain_graph(decls: dict, report: dict) -> str:
    """Follow the emitted actor's behavior to its complete, owned pain graph path."""
    prefix = f"mods/{report['salt']}/"

    def owned(ref):
        return ref[len(prefix):] if ref and ref.startswith(prefix) else ""

    actor = _tree(decls, "entitydef", owned(report["names"]["entitydef"]))
    behavior = _tree(decls, "aibehavior", owned(_scalar(actor, "edit", "aiEditable", "behaviors", "decl")))
    graph = owned(_scalar(behavior, "edit", "damageBehaviors", "painGraph"))
    return decls.get(("aipaingraph", graph), "")


def _own_wounds(decls: dict, demon: str | None) -> dict:
    """The demon's own 2016 gorewounds decls by leaf, {leaf: (name, text)}: a pack's folder holds every member's, and
    members share leaf names (cr_front, head_severed), so a wound is looked up in the demon's own folder
    (rules.gore.graph.wound_dir)."""
    from mounts.doom_eternal.eternal.rules.gore import graph as GG

    head = GG.wound_dir(demon) if demon else ""
    return {n.rsplit("/", 1)[-1]: (n, v) for (ty, n), v in decls.items() if ty == "gorewounds" and n.startswith(head)}


def wound_pain(rows, decls, scripts: dict, gore: dict | None, report: dict):
    """Every Eternal wound that requests a pain the living demon plays (``requestedPainType``,
    doomforge.eternal.rules.gore.pains) asks it of the engine when the engine opens it: its row in the generated
    <brain>_wound_pains table with the same reaction, that table required, the brain's wound pain tick asking through
    the adapter's ai:request_pain, and an enabled subgraph of that painType in the emitted pain graph with a clip (the
    engine's pain graph picks it). A request DOOM 2016 has no painType_t for fails."""
    from mounts.doom_eternal.eternal.rules.gore import pains as GP
    item = "wound pains"
    check = ("every wound that requests a pain the living demon plays asks it of the engine when the engine opens it "
             "(ai:request_pain), with a clip in the pain graph")
    table, notes, unmapped = GP.carried((gore or {}).get("wounds", []))
    if not table and not unmapped:
        _row(rows, item, check, True, "no wound requests a pain the living demon plays" +
             (f" ({'; '.join(notes)})" if notes else ""))
        return
    # the table carries the brain's name (rules.brain.scripts.generated_module): the emit report's own record of it,
    # since a pack's folder holds every member's tables; the requires row holds it to loading
    name = _generated(report).get("wound_pains")
    if not name:
        found = sorted(rel for rel in scripts if rel.startswith("lib/") and rel.endswith("_wound_pains.lua"))
        name = found[0][len("lib/"):-len(".lua")] if len(found) == 1 else "<brain>_wound_pains"
    mod = scripts.get(f"lib/{name}.lua", "")
    brain = scripts.get("lib/enemy_brain.lua", "")
    adapter = scripts.get("lib/adapter_product.lua", "")
    graphs = _own_pain_graph(decls, report)
    lack = [f"{u}: DOOM 2016 has no such painType_t" for u in unmapped]
    if not any(f'"{name}"' in text for rel, text in scripts.items() if rel != f"lib/{name}.lua"):
        lack.append(f"{name} is never required")
    if "B.wound_pain_tick(A, b, self, wound_pains)" not in brain or "A.wound_pain(self, best.pain" not in brain:
        lack.append("the brain does not ask a wound's pain")
    if "e:request_pain(" not in adapter:
        lack.append("the adapter does not call ai:request_pain")
    for wound, p in sorted(table.items()):
        if not re.search(r'\["%s"\] = \{ pain = "%s"' % (re.escape(wound), p["pain"]), mod):
            lack.append(f"{wound}: not in {name}")
        if not _pain_graph_plays(graphs, p["pain"]):
            lack.append(f"{wound}: the pain graph has no enabled {p['pain']} subgraph with a clip")
    detail = ", ".join(f"{w} {p['pain']}" for w, p in sorted(table.items()))
    if lack:
        detail += "; " + "; ".join(lack)
    elif notes:
        detail += f" (not asked: {'; '.join(notes)})"
    _row(rows, item, check, not lack, detail, live="L-WEAPON-LOSS")


def _pain_graph_plays(graphs: str, pain: str) -> bool:
    """An enabled subgraph of ``pain`` in the emitted aipaingraph text whose nodes list at least one clip."""
    for m in re.finditer(r'painType = "%s";' % re.escape(pain), graphs):
        start = graphs.rfind('className = "idDeclAIPainSubGraph"', 0, m.start())
        end = graphs.find('className = "idDeclAIPainSubGraph"', m.end())
        block = graphs[start if start >= 0 else 0:end if end >= 0 else len(graphs)]
        head = graphs[m.end():m.end() + 200]
        if re.search(r"enabled = false;", head.split("nodes", 1)[0]):
            continue
        if any(int(n) > 0 for n in re.findall(r"anims = \{\s*num = (\d+);", block)):
            return True
    return False


def pieces(rows, decls, scripts: dict, mod: Path, salt: str, demon: str, report: dict | None = None):
    """Every destructible an Eternal wound of the demon spawns is a breakable the port's wound spawns (R-GV1): the
    breakable entityDef, its breakable decl with as many pieces as the destructible, the pieces' model in the folder,
    and the destructible's launch in the generated <demon>_destructibles table (adapter M.destructible)."""
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.audit.core import Mod
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    try:
        src = EternalDecls(P.inventory(demon))
    except Exception as exc:          # noqa: BLE001 - no closure: the row says so
        _row(rows, "wounds", "every destructible an Eternal wound spawns is a breakable the port spawns", False, str(exc))
        return
    view = Mod(mod).view
    table = _generated(report).get("destructibles") or f"{demon}_destructibles"
    launch = set(re.findall(r'\["([^"]+)"\] = \{ ', scripts.get(f"lib/{table}.lua", "")))
    port = {leaf: v for leaf, (_n, v) in _own_wounds(decls, demon).items()}
    short, n_ok = [], 0
    for name in src.names("gorewounds"):
        leaf = name.rsplit("/", 1)[-1]
        if leaf not in port:
            continue
        tree = src.tree("gorewounds", name)
        for d in (tree.find("edit", "destructibles").children if tree.find("edit", "destructibles") is not None else []):
            if not d.key.startswith("item[") or d.find("decl") is None:
                continue
            dest = unquote(d.scalar("decl"))
            # the breakables made of it: one per material of its model (breakables.Breakables.convert), named
            # breakable/<demon>/<destructible>[_<material>]
            stem = dest.rsplit("/", 1)[-1]
            spawned = re.findall(r'entityDef = "(?:mods/%s/)?([^"]+)"' % re.escape(salt), port[leaf])
            ents = [e for e in spawned if e.startswith("breakable/") and
                    (e.rsplit("/", 1)[-1] == stem or e.rsplit("/", 1)[-1].startswith(stem + "_"))]
            if not ents:
                short.append(f"{leaf}: {dest} not spawned")
                continue
            dtree = src.tree("destructible", dest) if src.has("destructible", dest) else None
            plist = dtree.find("edit", "pieces") if dtree is not None else None
            eternal_n = len([c for c in plist.children or [] if c.key.startswith("item[")]) if plist is not None else 0
            n, lack = 0, []
            for ent in ents:
                bdecl = decls.get(("breakable", ent), "")
                n += len(re.findall(r'^\s*\d+ "[^"]*"\s*$', bdecl.split("pieceNames", 1)[-1].split("}", 1)[0], re.M))
                model = re.search(r'^\s*model\s+(\S+)\.lwo', bdecl, re.M)
                if not model or view.path("generated/discreteanimation/" + model.group(1) + ".dmodel") is None:
                    lack.append(f"{ent}: no model")
                if ent not in launch:
                    lack.append(f"{ent}: no launch row")
            if n < eternal_n:
                lack.append(f"{n} pieces of the {eternal_n} Eternal lists")
            if lack:
                short.append(f"{leaf}: {dest} ({', '.join(lack)})")
            else:
                n_ok += 1
    _row(rows, "wounds", "every destructible an Eternal wound spawns is a breakable the port's wound spawns, with the "
         "destructible's piece count, its model and its launch", not short,
         "; ".join(short[:6]) if short else f"{n_ok} destructible(s)", live="L-WOUNDS")


def generated_breakables(rows, decls, mod, report, stock_types):
    from mounts.sdk.doom2016.checks import breakables
    from mounts.sdk.doom2016.modfolder.authoring import EngineView
    from mounts.doom_eternal.eternal.rules.gore.breakables import out_dir

    check = "the member's generated breakables match their entities, typed references and physical pieces"
    if "contributions" not in report:
        _row(rows, "wounds", check, False, "no per-member contributions in the emit report")
        return
    paths = {r["path"].lower() for r in report["contributions"]}
    prefix = f"generated/decls/breakable/mods/{report['salt']}/"
    expected = {p[len(prefix):-5] for p in paths if p.startswith(prefix) and p.endswith(".decl")}
    folder = out_dir(report["demon"])
    expected.update(name for kind, name in decls if kind == "breakable" and name.startswith(folder))
    result = breakables.check(decls, EngineView(mod), expected, paths, stock_types)
    problems = result["findings"]
    row = _row(rows, "wounds", check, not problems, "; ".join(problems[:6]) if problems else
               f"{result['declarations']} declarations, {result['models']} discrete models")
    row["breakables"] = result


def _events_on(tree, cond: str) -> list[str]:
    """The names of an fx decl tree's events that start on ``cond``."""
    out = []
    ev = tree.find("edit", "editEvents") if tree is not None else None
    for e in (ev.children if ev is not None else []):
        sc = e.find("startCondition") if e.key.startswith("item[") else None
        if sc is not None and any(c.key.startswith("item[") and unquote(c.value) == cond for c in sc.children or []):
            out.append(unquote(e.scalar("name") or ""))
    return out


def _event_conditions(tree) -> dict[str, set[str]]:
    """event name -> its start conditions, of an fx decl tree."""
    out: dict[str, set[str]] = {}
    ev = tree.find("edit", "editEvents") if tree is not None else None
    for e in (ev.children if ev is not None else []):
        if not e.key.startswith("item["):
            continue
        sc = e.find("startCondition")
        out.setdefault(unquote(e.scalar("name") or ""), set()).update(
            unquote(c.value) for c in (sc.children if sc is not None else []) if c.key.startswith("item["))
    return out


def wound_fx(rows, decls, gore: dict | None, salt: str, demon: str, report: dict | None = None, scripts=None):
    """Check the wound's component effects on its gore graph and its separate owner effects on the entity."""
    from mounts.sdk.core import paths as P
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    from mounts.sdk.core.decl.inherit import resolved

    if not gore or not gore.get("container"):
        return
    try:
        src = EternalDecls(P.inventory(demon))
    except Exception as exc:          # noqa: BLE001
        _row(rows, "wounds", "every effect an Eternal wound fires at its opening is the port's", False, str(exc))
        return
    cont = resolved(lambda t, n: src.tree(t, n) if src.has(t, n) else None, "gorecontainer", gore["container"])
    gore_name = unquote(cont.scalar("edit", "fxDecl") or "") if cont is not None else ""
    entity = ((report or {}).get("names", {}).get("entitydef") or "")[len(f"mods/{salt}/"):]
    fxm = re.search(r'fxDecl = "(?:mods/%s/)?(?:effects/)?([^"]+)"' % re.escape(salt), decls.get(("entitydef", entity), ""))
    actor_name = fxm.group(1) if fxm else ""
    gore_fx = src.tree("fx", gore_name) if gore_name and src.has("fx", gore_name) else None
    actor_fx = src.tree("fx", actor_name) if actor_name and src.has("fx", actor_name) else None
    port = _own_wounds(decls, demon)
    by_wound: dict[str, dict[str, dict[str, set[str]]]] = {}
    for graph, text in _own_graphs(decls, gore).items():
        match = re.search(r'fxDecl = "(?:mods/%s/)?(?:effects/)?([^"]+)"' % re.escape(salt), text)
        fx = decls.get(("fx", match.group(1)), "") if match else ""
        events = _event_conditions(parse(fx)) if fx else {}
        for wound in set(re.findall(r'areaWoundDecl = "(?:mods/%s/)?(?:decls/gorewounds/)?([^"]+)"' % re.escape(salt), text)):
            by_wound.setdefault(wound, {})[graph] = events
    short, checked = [], 0
    for name in src.names("gorewounds"):
        leaf = name.rsplit("/", 1)[-1]
        if leaf not in port:
            continue
        tree = src.tree("gorewounds", name)
        spray = unquote(tree.scalar("edit", "visuals", "goreSpray", "sprayFX") or "")
        want = _events_on(gore_fx, spray) if gore_fx is not None and spray else []
        fts = tree.find("edit", "effects", "fxToStart")
        for item in (fts.children if fts is not None else []):
            if item.key.startswith("item["):
                cond = unquote(item.value)
                want += _events_on(gore_fx, cond)
        actor_spray = set(_events_on(actor_fx, spray)) if actor_fx is not None and spray else set()
        foreign = actor_spray - set(want)
        if not want and not foreign:
            continue
        checked += 1
        wound_name, wound_text = port[leaf]
        spray = re.search(r'sprayFX = "([^"]+)"', wound_text)
        raised = {spray.group(1)} if spray else set()
        for graph, started in by_wound.get(wound_name, {"no gore graph": {}}).items():
            missing = [e for e in want if not (started.get(e, set()) & raised)]
            wrong = sorted(e for e in foreign if started.get(e, set()) & raised)
            if wrong:
                short.append(f"{leaf} in {graph} raises another manager's {', '.join(wrong[:4])}")
            if missing:
                short.append(f"{leaf} in {graph} ({', '.join(missing[:4])})")
    _row(rows, "wounds", "each wound raises its gore-component spray and start effects on its gore graph",
         not short, "; ".join(short[:8]) if short else f"{checked} wound(s) with effects",
         live="L-WOUNDS")
    if scripts is not None:
        from mounts.sdk.core import package
        from mounts.doom_eternal.eternal.rules.gore.owner_fx import audit
        problems, count = audit(src, decls, scripts, _own_graphs(decls, gore), entity,
                                package.load(demon).source["entity"], salt)
        _row(rows, "wounds", "each opened wound raises its separately addressed owner effects on that entity",
             not problems, "; ".join(problems[:8]) if problems else f"{count} owner/wound route(s)", live="L-WOUNDS")


def openings(rows, decls, scripts: dict, report: dict, mod: Path, salt: str, sync: dict | None, gore: dict | None,
             demon: str):
    """The port shows the room through a wound only where DOOM Eternal's own drawing does (R-GV1; every wound alone
    and every kill's wounds, on the demon's model and each kill body: doomforge.eternal.audit.openings)."""
    from mounts.doom_eternal.eternal.audit import openings as OPN
    from mounts.doom_eternal.eternal.audit.core import Mod

    md6 = (report.get("names", {}).get("md6def") or "")[len(f"mods/{salt}/"):]
    try:
        out = OPN.check(demon, Mod(mod).view, decls, scripts, salt, md6, sync, gore, names=_generated(report))
    except Exception as exc:          # noqa: BLE001 - no closure or bake: the row says so
        _row(rows, "wounds", "the port shows the room through a wound only where Eternal's drawing does", False,
             f"could not run: {exc}")
        return
    lines = OPN.text(out, 4).strip().splitlines()
    _row(rows, "wounds", "the port shows the room through a wound only where Eternal's own drawing does (every wound "
         "alone and every kill's wounds, on the demon and each kill body, bind pose)", out["holes"] == 0,
         "; ".join(lines), live="L-OPENINGS")


# ------------------------------------------------------------------------------------------------- kills
KILL_KINDS = (("chainsaw", "/chainsaw/"), ("berserk", "/berserk/"), ("crucible", "/cruc"), ("glory", ""))


def kills(rows, decls, sync: dict | None, eternal_interactions: list[str], mod: Path):
    item = "kills"
    if sync is None:
        _row(rows, item, "the sync table is beside the folder", False, "no <folder>.sync-expected.json")
        return
    written = {i["eternal"]: i for i in sync.get("interactions", [])}
    not_written = {i["eternal"]: i for i in sync.get("not_written", [])}
    by_kind: dict[str, list] = {}
    lost = []
    for name in eternal_interactions:
        kind = next(k for k, frag in KILL_KINDS if frag in name)
        by_kind.setdefault(kind, []).append(name)
        if name in written:
            if not any(k.get("playable") for k in written[name].get("kills", [])):
                lost.append(f"{name}: written, no playable kill")
        elif name in not_written:
            if kind != "crucible":
                lost.append(f"{name}: not written ({not_written[name].get('reason')})")
        else:
            lost.append(f"{name}: neither written nor reported")
    _row(rows, item, "every Eternal sync interaction carried (crucible kills are not: PLATFORM Fidelity)", not lost,
         "; ".join(f"{k} {len(v)}" for k, v in sorted(by_kind.items())) + (f"; lost {lost[:6]}" if lost else ""),
         live="L-KILLS")
    for kind in ("glory", "chainsaw", "berserk"):
        if by_kind.get(kind):
            carried = [n for n in by_kind[kind] if n in written]
            _row(rows, item, f"{kind} kills written", len(carried) == len(by_kind[kind]),
                 f"{len(carried)} of {len(by_kind[kind])}")


def sounds(rows, decls):
    """Every sound a clip row of the mod's md6Defs names is a sound decl the mod carries."""
    have = {n for (t, n) in decls if t == "sound"}
    named, lost = set(), set()
    for (t, n), text in decls.items():
        if t != "md6def":
            continue
        for m in re.finditer(r'\bsound "([^"]+)"', text):
            s = m.group(1)
            s = s.split("/", 2)[2] if s.startswith("mods/") else s
            named.add(s)
            if s not in have and not s.startswith("sounds/") and s not in {h.split("/")[-1] for h in have}:
                lost.add(s)
            elif s.startswith("sounds/") and s[len("sounds/"):] not in {h.split("/", 1)[-1] for h in have} and s not in have:
                lost.add(s)
    _row(rows, "kills", "every sound a clip row names is carried", not lost,
         f"{len(named)} sounds named" + (f"; missing {sorted(lost)[:6]}" if lost else ""))


# ------------------------------------------------------------------------------------------------- attacks
def _web_nodes(texts) -> set[str]:
    """``subweb/node`` of every node of the animWeb texts."""
    nodes = set()
    for text in texts:
        for sub in re.finditer(r'subWeb "([^"]+)" \{', text):
            start = sub.end()
            nxt = text.find('subWeb "', start)
            for node in re.finditer(r'node "([^"]+)" \{', text[start: nxt if nxt > 0 else len(text)]):
                nodes.add(f"{sub.group(1)}/{node.group(1)}")
    return nodes


def source_behavior_for(demon, src):
    from mounts.sdk.core import package
    from mounts.sdk.core.decl.inherit import resolved
    from mounts.doom_eternal.eternal.rules.chassis.names import member_behavior

    def tree(kind, name):
        return src.tree(kind, name) if src.has(kind, name) else None

    actor = resolved(tree, "entitydef", package.load(demon).source["entity"])
    behavior = _scalar(actor, "edit", "aiEditable", "behaviors", "decl")
    source = resolved(tree, "aibehavior", behavior) if behavior else None
    return (member_behavior(demon, behavior), source) if source is not None else (None, None)


def behavior_graphs(rows, decls, report, source_behavior):
    if source_behavior is None:
        _row(rows, "behavior", "the source actor's active behavior is readable", False)
        return
    prefix = f"mods/{report['salt']}/"
    entity = report["names"]["entitydef"].removeprefix(prefix)
    actor = _tree(decls, "entitydef", entity)
    behavior = (_scalar(actor, "edit", "aiEditable", "behaviors", "decl") or "").removeprefix(prefix)
    active = _tree(decls, "aibehavior", behavior)
    for section, key, kind in (("movementBehaviors", "movementGraph", "aimovementgraph"),
                               ("damageBehaviors", "painGraph", "aipaingraph")):
        expected = _scalar(source_behavior, "edit", section, key)
        if not expected:
            continue
        bound = _scalar(active, "edit", section, key)
        graph = _tree(decls, kind, expected)
        subgraphs = graph.find("edit", "subGraphs") if graph else None
        playable = bool(subgraphs and any(sub.find("nodes", "node") for sub in subgraphs.children or ()))
        _row(rows, "behavior", f"the active behavior binds its generated {key}", bound == prefix + expected and playable,
             f"{entity} uses {behavior}: expected {kind}/{expected}, bound {bound or '(unset)'}")


def behavior_host(rows, decls, report, source_behavior, mod: Path, product: Path | None):
    import hashlib
    import subprocess
    from mounts.sdk.doom2016.checks.draws import product_test_sources

    check = "the emitted brain runs for its named actor and its map-owned actor with the same behavior"
    prefix = f"mods/{report['salt']}/"
    actor = report["names"]["entitydef"]
    entity = _tree(decls, "entitydef", actor.removeprefix(prefix))
    bound = _scalar(entity, "edit", "aiEditable", "behaviors", "decl")
    expected = prefix + source_behavior if source_behavior else None
    if not actor.startswith(prefix) or not expected or bound != expected or not _tree(decls, "aibehavior", source_behavior):
        _row(rows, "behavior", check, False, f"{actor} must select its own emitted source behavior {expected}, found {bound}")
        return
    name = "script_e2e_test"
    exe = product / "tests" / "obj" / (name + ".exe") if product else None
    sources = product_test_sources(product, name) if product else None
    if not exe or not exe.is_file() or not sources or any(f.stat().st_mtime > exe.stat().st_mtime for f in sources):
        _row(rows, "behavior", check, False, "build script_e2e_test in the selected SnapMap+ SDK checkout")
        return
    try:
        result = subprocess.run([str(exe), "--enemy-host", str(mod.resolve()), report["salt"], actor, expected],
                                cwd=product / "tests", capture_output=True, text=True, errors="replace", timeout=120)
        lines = result.stdout.strip().splitlines()
        receipt = json.loads(lines[-1]) if lines else {}
        passed = (result.returncode == 0 and isinstance(receipt, dict) and
                  all(receipt.get(k) is True for k in ("ok", "named", "direct", "stock", "absent", "shared")))
        row = _row(rows, "behavior", check, passed, f"{actor} selects {expected}" if passed else
                   (result.stderr.strip() or result.stdout.strip() or f"native probe exited {result.returncode}"))
        row["native"] = receipt
        with exe.open("rb") as binary:
            row["probe_sha256"] = hashlib.file_digest(binary, "sha256").hexdigest()
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        _row(rows, "behavior", check, False, f"{exe.name}: {error}")


def spawn_animation(rows, decls, report, mod):
    from mounts.sdk.doom2016.model.skeleton_edit import joint_table
    from mounts.doom_eternal.eternal.audit.aim import read_emitted
    from mounts.doom_eternal.eternal.audit.core import Mod

    prefix = f"mods/{report['salt']}/"
    entity = report["names"]["entitydef"].removeprefix(prefix)
    actor = _tree(decls, "entitydef", entity)
    behavior = (_scalar(actor, "edit", "aiEditable", "behaviors", "decl") or "").removeprefix(prefix)
    animation = ("edit", "aiConstants", "animation")
    web = (_scalar(actor, *animation, "animWebs", "animWebs[0]") or "").removeprefix(prefix)
    weapon = _scalar(_tree(decls, "aibehavior", behavior), "edit", "defaultWeaponPrefix")
    idle = (weapon if weapon is not None else "hands_") + "relaxed/idle"
    nodes = _web_nodes([decls.get(("animweb", web), "")])
    _row(rows, "animation", "the initial relaxed idle exists in the actor's web", idle in nodes, f"{web}: {idle}")

    graph = (_scalar(actor, *animation, "fkGraph") or "").removeprefix(prefix)
    if graph:
        groups = read_emitted(decls.get(("fkgraph", graph), ""))["graphs"]
        bad = [g["name"] for g in groups if sum(n["root"] for n in g["nodes"]) != 1]
        _row(rows, "animation", "each FK chain has one root", groups and not bad,
             f"{graph}: " + (", ".join(bad) if bad else "bound" if groups else "missing graph"))

        model = (_scalar(actor, "edit", "renderModelInfo", "model") or "").removeprefix(prefix)
        mesh = re.search(r'\bmesh\s+"([^"]+)\.md6mesh"', decls.get(("md6def", model), ""))
        skeleton = Mod(mod).view.path(f"generated/skeleton/{mesh.group(1)}.bmd6skl") if mesh else None
        joints = {name for name, _ in joint_table(skeleton.read_bytes())} if skeleton and skeleton.is_file() else set()
        used = set()
        for g in groups:
            used.update(n["name"] for n in g["nodes"])
            used.update(e[k] for e in g["effectors"] for k in ("animParentJoint", "chainParentJoint") if e.get(k))
            used.update(link[k] for link in g["links"] for k in ("start", "end"))
        missing = sorted(used - joints)
        _row(rows, "animation", "the FK graph names exact joints of the actor's cooked skeleton",
             joints and used and not missing,
             f"{model}: " + (", ".join(missing) if missing else f"{len(used)} FK joints in {len(joints)} model joints"))


def attacks(rows, decls, scripts: dict, eternal_webs: list[str] | None = None):
    """Every attack's via and destination node is a node of the emitted animWeb. A node Eternal's own web of the demon
    does not hold is Eternal's dead reference (its attack can never be chosen there either): listed, not failed."""
    item = "attacks"
    nodes = _web_nodes(text for (t, n), text in decls.items() if t == "animweb")
    eternal = _web_nodes(eternal_webs) if eternal_webs else None
    graph = next((v for k, v in scripts.items() if k.endswith("_attackgraph.lua")), "")
    vias = set(re.findall(r'(?:viaNode|destNode) = "([^"]+)"', graph))
    short = lambda v: "/".join(v.split("/")[-2:])          # noqa: E731
    absent = sorted(v for v in vias if short(v) not in nodes)
    dead = [v for v in absent if eternal is not None and short(v) not in eternal]
    missing = [v for v in absent if v not in dead]
    _row(rows, item, "every attack's via and destination node is in the emitted animWeb", bool(vias) and not missing,
         f"{len(vias)} nodes" + (f"; missing {missing[:6]}" if missing else "")
         + (f"; not in Eternal's own web either (dead in Eternal) {dead[:6]}" if dead else ""), live="L-ATTACKS")


# ------------------------------------------------------------------------------------------------- clip rows
def _clip_request(anim: str) -> str:
    return "cooked/anim/" + anim[:-len(".md6anim")] + ".bmd6anim"


def clip_rows(rows, decls, mod: Path):
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.doom_eternal.eternal.audit.core import Mod

    m = Mod(mod)
    bad, seen = [], 0
    frames_of: dict[str, int] = {}
    for (t, n), text in decls.items():
        if t != "md6def":
            continue
        for a in re.finditer(r'anim "([^"]+)" \{(.*?)\n\t\t\}', text, re.S):
            path = m.view.path(_clip_request(a.group(1)))
            if path is None or not path.is_file():
                continue
            if a.group(1) not in frames_of:
                try:
                    frames_of[a.group(1)] = AT.AnimBlob(AT.parse_container(path.read_bytes())["blob"], ">").h["numFrames"]
                except Exception:     # noqa: BLE001 - a clip the reader cannot parse is the anim stage's to report
                    continue
            nf = frames_of[a.group(1)]
            for f in re.findall(r"event \"\w+\" \{\s*frame (\d+)", a.group(2)):
                seen += 1
                if nf >= 3 and int(f) >= nf - 1:
                    bad.append(f"{n.rsplit('/', 1)[-1]} {a.group(1).rsplit('/', 1)[-1]} frame {f} of {nf}")
    _row(rows, "clip rows", "no row on a clip's last frame", not bad,
         f"{seen} rows in {len(frames_of)} clips" + (f"; on the last frame {bad[:6]}" if bad else ""))


def sync_release(rows, decls, actor, sync):
    """The release and end have to belong to the same performance of this actor's selected sync entity."""
    from mounts.doom_eternal.eternal.audit.sync_release import assess

    count, issues = assess(decls, actor, sync or {})
    _row(rows, "clip rows", "every sync releases the player before its sync model's end (ae_syncEnd)", not issues,
         f"{count} sync performances" + ("; " + "; ".join(issues[:6]) if issues else ""), live="L-KILLS")


# A clip row that writes the demon's pain field behind its alert cycle (R-SK1, VK 13954591, read): ae_enterPainState
# (event 587, handler 0x1407450A0) calls SetPainReaction (0x140748710) directly, and the field goes back to none only
# through ClearPain (0x140749F80), which the alert cycle's pain and stagger states call as they end. A pain no state
# took is never cleared; the brain holds its machine while the field reads a pain that takes the body
# (enemy_brain.step), so a port whose clip carried one would stand for good where a stock demon fights on.
PAIN_FIELD_ROWS = ("ae_enterPainState",)


def pain_rows(rows, decls):
    bad = []
    for (t, n), text in decls.items():
        if t != "md6def":
            continue
        for a in re.finditer(r'anim "([^"]+)" \{(.*?)\n\t\t\}', text, re.S):
            for ev in re.findall(r'event "(\w+)" \{', a.group(2)):
                if ev in PAIN_FIELD_ROWS:
                    bad.append(f"{n.rsplit('/', 1)[-1]} {a.group(1).rsplit('/', 1)[-1]} {ev}")
    _row(rows, "clip rows", "no row sets the pain field behind the alert cycle (ae_enterPainState)", not bad,
         f"on {bad[:6]}" if bad else "")


# ------------------------------------------------------------------------------------------------- figures
def _sync_plays(sync: dict | None) -> set[tuple[str, str]] | None:
    """(model, clip) of every participant of a written kill, names without the mod's namespace: a sync clip is judged
    only on the model that plays it (an md6Def lists the clips of every participant of its kills)."""
    if sync is None:
        return None
    strip = lambda s: re.sub(r"(^|/)mods/[a-z0-9]{8}/", r"\1", s or "")      # noqa: E731
    return {(strip(p.get("model")), strip(p.get("clip"))) for i in sync.get("interactions", [])
            for k in i.get("kills", []) for p in k.get("participants", [])}


def figures(rows, decls, mod: Path, sync: dict | None = None):
    """No constraint is stretched at a body's ragdoll start unless a row of that clip breaks it first. A sync clip is
    judged on the model the kill plays it on (the sync table); every other clip on the model whose md6Def lists it."""
    plays = _sync_plays(sync)
    strip = lambda s: re.sub(r"(^|/)mods/[a-z0-9]{8}/", r"\1", s or "")      # noqa: E731
    from mounts.doom_eternal.eternal.audit.core import Mod
    from mounts.doom_eternal.eternal.rules.model.retarget import SE, model_space

    m = Mod(mod)
    bad, checked = [], 0
    afs = {}                       # md6Def (the figure's settings model) -> figure text
    for (t, n), text in decls.items():
        if t == "articulatedfigure":
            mm = re.search(r'settings \{\s*model "([^"]+)"', text)
            if mm:
                afs[mm.group(1).split("/", 2)[2] if mm.group(1).startswith("mods/") else mm.group(1)] = text
    for (t, n), text in decls.items():
        if t != "md6def":
            continue
        mesh = re.search(r'mesh "([^"]+)"', text)
        af = afs.get(n)
        if not mesh or af is None:
            continue
        skl = m.view.path("generated/skeleton/" + mesh.group(1).replace(".md6mesh", ".bmd6skl"))
        if skl is None or not skl.is_file():
            continue
        sk = skl.read_bytes()
        names = [x.lower() for x, _p in SE.joint_table(sk)]
        bodies = {b.group(1).lower(): b.group(2).lower() for b in re.finditer(r'body "([^"]+)" \{\s*joint "([^"]+)"', af)}
        cons = [(c.group(1).lower(), c.group(2).lower(), c.group(3).lower(), c.group(4).lower()) for c in re.finditer(
            r'(?:ballAndSocketJoint|hinge|universalJoint|fixed|slider) "([^"]+)" \{\s*body1 "([^"]+)"\s*body2 "([^"]+)"'
            r'\s*anchor joint\( "([^"]+)" \)', af)]
        bind = _bind_world(sk)
        for a in re.finditer(r'anim "([^"]+)" \{(.*?)\n\t\t\}', text, re.S):
            starts = [int(f) for f in re.findall(r'event "(?:ae_aFStart|ae_startRagdoll)" \{\s*frame (\d+)', a.group(2))]
            if not starts:
                continue
            if "/syncmelee/" in a.group(1) and plays is not None and (n, strip(a.group(1))) not in plays:
                continue
            path = m.view.path(_clip_request(a.group(1)))
            if path is None or not path.is_file():
                continue
            start = min(starts)
            # Eternal's ae_breakConstraint rows, routed as "eternal:breakConstraint:ragdoll_<A>_to_ragdoll_<B>": the
            # constraint between bodies body_<a> and body_<b>, broken at its row's frame (before the start, or it is not)
            broken = set()
            for f, pair in re.findall(r'frame (\d+)[^}]*?"eternal:breakConstraint:ragdoll_([^:"]+)', a.group(2)):
                x, _, y = pair.partition("_to_ragdoll_")
                if int(f) <= start and y:
                    broken.add(frozenset(("body_" + x.lower(), "body_" + y.lower())))
            try:
                pos = model_space(path.read_bytes(), sk, [start])[0]
            except Exception:         # noqa: BLE001 - a clip the reader cannot sample is the anim stage's to report
                continue
            for cname, b1, b2, anchor in cons:
                j2 = bodies.get(b2, "")
                if anchor not in bind or j2 not in bind:
                    continue
                checked += 1
                rest = math.dist(bind[anchor][1], bind[j2][1])
                now = math.dist(pos[names.index(anchor)], pos[names.index(j2)])
                if abs(now - rest) > STRETCH_UNITS and frozenset((b1, b2)) not in broken:
                    bad.append(f"{n.rsplit('/', 1)[-1]} {a.group(1).rsplit('/', 1)[-1]} frame {start} {cname} "
                               f"{rest:.0f} -> {now:.0f}")
    _row(rows, "figures", "no stretched constraint at a ragdoll start that a row does not break first", not bad,
         f"{checked} constraint starts" + (f"; stretched {bad[:6]}" if bad else ""), live="L-BODIES")
    off_axis, hinges = hinge_axes(decls, m)
    _row(rows, "figures", "every hinge turns about one of its child joint's own bind-pose axes", not off_axis,
         f"{hinges} hinges" + (f"; off a joint axis {off_axis[:6]}" if off_axis else ""), live="L-BODIES")


# A hinge lies along one of its child joint's bind-pose axes: 2016's own demon figures, 320 hinges, the least |cos|
# 0.912 (work/RG1/stock-hingeaxes.txt); the first port's thrown cut figure wrote its elbows at 0.70 (R-RG1).
HINGE_AXIS_COS = 0.9


def hinge_axes(decls, m) -> tuple[list[str], int]:
    """(hinges whose axis lies along none of their child body's joint axes in the bind pose, hinges checked) over every
    figure of the mod, on the skeleton of the md6Def its settings name."""
    md6 = {n: text for (t, n), text in decls.items() if t == "md6def"}
    off, checked = [], 0
    for (t, n), af in decls.items():
        if t != "articulatedfigure":
            continue
        mm = re.search(r'settings \{\s*model "([^"]+)"', af)
        model = mm and (mm.group(1).split("/", 2)[2] if mm.group(1).startswith("mods/") else mm.group(1))
        mesh = re.search(r'mesh "([^"]+)"', md6.get(model) or "")
        skl = m.view.path("generated/skeleton/" + mesh.group(1).replace(".md6mesh", ".bmd6skl")) if mesh else None
        if skl is None or not skl.is_file():
            continue
        rows = hinge_alignment(af, _bind_world(skl.read_bytes()))
        checked += len(rows)
        off += [f"{n.rsplit('/', 1)[-1]} {h} {c:.2f}" for h, c in rows if c < HINGE_AXIS_COS]
    return off, checked


def hinge_alignment(af: str, bind: dict[str, tuple[tuple, tuple]]) -> list[tuple[str, float]]:
    """(hinge, |cos|) for every hinge of the figure text: how closely its axis lies along the nearest of its child
    body's joint axes in the bind pose (``bind``: joint -> (model rotation x,y,z,w, position), as _bind_world)."""
    from mounts.doom_eternal.eternal.rules.model.retarget import _rot

    bodies = {b.group(1).lower(): b.group(2).lower() for b in re.finditer(r'body "([^"]+)" \{\s*joint "([^"]+)"', af)}
    out = []
    for h in re.finditer(r'hinge "([^"]+)" \{(.*?)\n\}', af, re.S):
        b1 = re.search(r'body1 "([^"]+)"', h.group(2))
        ax = re.search(r"axis \(([^)]+)\)", h.group(2))
        joint = bodies.get(b1.group(1).lower(), "") if b1 else ""
        if not ax or joint not in bind:
            continue
        a = [float(x) for x in ax.group(1).split(",")]
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        q = bind[joint][0]
        out.append((h.group(1), max(abs(sum(x * y for x, y in zip(a, _rot(q, e)))) / na
                                    for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))))
    return out


# ------------------------------------------------------------------------------------------------- the section
def eternal_interactions(demon: str) -> list[str]:
    """The entityDef's syncInteractions (all groups), as its inherit chain gives them."""
    from mounts.sdk.core import package, paths as P
    from mounts.sdk.core.decl.inherit import resolved
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    src = EternalDecls(P.inventory(demon))
    tree = resolved(lambda t, n: src.tree(t, n) if n and src.has(t, n) else None, "entitydef",
                    package.load(demon).source["entity"])
    groups = tree.find("edit", "aiConstants", "syncMelee", "syncGroups") if tree is not None else None
    out = []
    for g in (groups.children if groups is not None else []):
        if not g.key.startswith("item["):
            continue
        si = g.find("syncInteractions")
        for c in (si.children if si is not None else []):
            if c.key.startswith("item[") and not c.is_block:
                out.append(unquote(c.value))
    return out


def console_classes(text: str) -> dict[str, list[str]]:
    """The warning classes of a console capture summary (the live bench's flood summary: a ``class:`` line per class,
    its ``e.g.`` examples below it): class -> examples."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("class:"):
            cur = s[len("class:"):].strip()
            out.setdefault(cur, [])
        elif s.startswith("e.g.") and cur is not None:
            out[cur].append(s[len("e.g."):].strip())
    return out


def console(rows, salt: str, port_text: str, stock_text: str):
    """A port raises no warning class a stock demon does not: every class of the port's capture whose example names
    the mod's own files (``mods/<salt>/``) must be a class of the stock demon's capture on the same bench."""
    port, stock = console_classes(port_text), console_classes(stock_text)
    own = sorted(c for c, ex in port.items() if any(f"mods/{salt}/" in e for e in ex) and c not in stock
                 and not c.startswith("[snapmap+]"))
    _row(rows, "console", "no warning class of the port's own files that the stock demon does not raise", not own,
         "; ".join(f"{c} (e.g. {port[c][0][:120]})" for c in own[:4]), live="L-CONSOLE")


def run(demon: str, mod: Path, decls: dict, scripts: dict, salt: str, root: Path, product: Path | None,
        earlier: dict, consoles: tuple[Path, Path] | None = None, *, stock_types=None) -> dict:
    mod = Path(mod)

    def side(suffix):
        # a pack's folder carries one report for the pack (its members under "members") and each member's side tables
        # as <folder>.<demon>.<table>.json
        own = Path(f"{mod}.{demon}{suffix}")
        return own if suffix != ".emit.json" and own.is_file() else Path(str(mod) + suffix)

    report = json.loads(side(".emit.json").read_text(encoding="utf-8")) if side(".emit.json").is_file() else {}
    peers: tuple[str, ...] = ()
    if "members" in report:
        peers = tuple((m.get("names") or {}).get("encounter") for d, m in report["members"].items() if d != demon)
        report = report["members"].get(demon) or {}
    gore = json.loads(side(".gore-expected.json").read_text(encoding="utf-8")) if side(".gore-expected.json").is_file() \
        else None
    sync = json.loads(side(".sync-expected.json").read_text(encoding="utf-8")) if side(".sync-expected.json").is_file() \
        else None
    rows: list[dict] = []
    if not report:
        _row(rows, "emit", "the emit report is beside the folder", False, "no <folder>.emit.json")
        return {"rows": rows, "failed": 1}
    snapmap(rows, decls, report, mod, product, peers)
    coop(rows, decls, report, root)
    teleport(rows, decls, report)
    legs(rows, decls, report)
    spawn_animation(rows, decls, report, mod)
    try:
        overrides = weapon_overrides(demon)
    except Exception:             # noqa: BLE001 - no closure: every living wound is asked for
        overrides = set()
    wounds(rows, decls, report, gore, mod, salt, overrides)
    wound_state(rows, decls, scripts, gore, salt)
    wound_pain(rows, decls, scripts, gore, report)
    pieces(rows, decls, scripts, mod, salt, demon, report)
    if stock_types is None:
        from mounts.sdk.doom2016.checks.decl_refs import stock_readers
        stock_types, _ = stock_readers(root)
    generated_breakables(rows, decls, mod, report, stock_types)
    wound_fx(rows, decls, gore, salt, demon, report, scripts)
    openings(rows, decls, scripts, report, mod, salt, sync, gore, demon)
    try:
        inter = eternal_interactions(demon)
    except Exception as exc:          # noqa: BLE001 - no closure: the row says so
        inter = []
        _row(rows, "kills", "the Eternal sync list is read", False, str(exc))
    kills(rows, decls, sync, inter, mod)
    sounds(rows, decls)
    try:
        from mounts.sdk.core import paths as P
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        src = EternalDecls(P.inventory(demon))
        eternal_webs = [src._read("animweb", n) for n in src.names("animweb")]
    except Exception:             # noqa: BLE001 - no closure: every node is asked for
        src, eternal_webs = None, None
    attacks(rows, decls, scripts, eternal_webs)
    if sync is not None:
        from mounts.sdk.core import package
        from mounts.doom_eternal.eternal.audit.observer import assess
        try:
            count, issues = assess(src, package.load(demon).source["entity"], mod, sync)
        except (AttributeError, KeyError, ValueError, OSError) as exc:
            count, issues = 0, [str(exc)]
        _row(rows, "co-op", "source-authored observer kills fit the multiplayer player body",
             not issues, f"{count} observer nodes" + ("; " + "; ".join(issues[:4]) if issues else ""),
             live="L-COOP")
    if src is not None:
        behavior, source_behavior = source_behavior_for(demon, src)
        behavior_graphs(rows, decls, report, source_behavior)
        hair(rows, decls, src)
    else:
        behavior = None
        _row(rows, "looks", "every hair card is drawn on 2016's hair programs", False, "no Eternal closure to read")
    behavior_host(rows, decls, report, behavior, mod, product)
    clip_rows(rows, decls, mod)
    sync_release(rows, decls, report["names"]["entitydef"], sync)
    pain_rows(rows, decls)
    figures(rows, decls, mod, sync)
    if consoles:
        console(rows, salt, Path(consoles[0]).read_text(encoding="utf-8", errors="replace"),
                Path(consoles[1]).read_text(encoding="utf-8", errors="replace"))
    else:
        _row(rows, "console", "no warning class of the port's own files that the stock demon does not raise", True,
             "judged live: python -m doomforge gate <demon> --console <port summary> <stock summary>", live="L-CONSOLE")
    for section, key in (("brain", "brain"), ("stock numbers", "stock"), ("death path", "death"), ("product API", "api"),
                         ("targets and damage", "targets")):
        _row(rows, section, f"gate section ({key})", earlier.get(key, True), "see its section")
    return {"rows": rows, "failed": sum(1 for r in rows if not r["ok"])}


def text(out: dict) -> str:
    lines = [f"full treatment: {len(out['rows'])} checks, {out['failed']} failing"]
    for r in out["rows"]:
        mark = "ok  " if r["ok"] else "FAIL"
        live = f" [live {r['live']}]" if r.get("live") else ""
        lines.append(f"  {mark} {r['item']}: {r['check']}{live}" + (f" -- {r['detail']}" if r["detail"] else ""))
    return "\n".join(lines) + "\n"


__all__ = ["run", "text", "STRETCH_UNITS", "PRODUCT_ROUTES", "PAIN_FIELD_ROWS", "eternal_interactions"]
