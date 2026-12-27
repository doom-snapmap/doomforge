"""Conformance of authored enemy effects, sync predicates and editor catalogs."""

import json
import math
from pathlib import Path
import re
import struct

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.effects.burnaway import BFG, BURN_CONDITION, FADE_PARM, POST_IDLE
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.snapmap.enemy_contract import order_wounds
from mounts.sdk.sim.runner import ai_declarations
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _rows(node):
    if node is None:
        return []
    return [node.get(f"item[{i}]") for i in range(int(node.scalar("num", default="0")))]


def _conditions(row, key):
    return {unquote(item.value) for item in _rows(row.get(key)) if item}


def _burns(data):
    fast, fallback = set(), False
    for row in _rows(parse(data).find("edit", "editEvents")):
        if not row or unquote(row.scalar("type")) != "FX_RENDERPARM":
            continue
        if unquote(row.scalar("renderParmParms", "declRenderParm")) != FADE_PARM:
            continue
        starts = _conditions(row, "startCondition")
        low, high = [float(row.scalar("delay", axis, default="0")) for axis in "xy"]
        ramp = float(row.scalar("fadeInTime", default="0"))
        if ramp <= 0:
            continue
        if (POST_IDLE in starts and min(low, high) >= 3
                and {BFG, BURN_CONDITION} <= _conditions(row, "stopCondition")):
            fallback = True
        if max(low, high) + ramp <= 1.5:
            fast.update(starts)
    return fallback and {BFG, BURN_CONDITION} <= fast


def _movement_graph_cycle(tree) -> list[str] | None:
    """Return a cycle path if idDeclAIMovementGraph links contain a cycle.

    DOOM 2016 recursively expands movement graphs from ``root`` into a flat tree
    without a visited set (build 13954591 VK ``0x6de6a0`` / GL ``0x6dda70``), so
    any cycle causes infinite recursion and a stack-overflow access violation.
    """
    edges: dict[str, list[str]] = {}
    subgraphs = tree.find("edit", "subGraphs")
    for sg in (subgraphs.children if subgraphs else ()):
        if not sg.is_block or sg.key != "subGraph":
            continue
        links_block = sg.get("links")
        for owner in (links_block.children if links_block else ()):
            if not owner.is_block:
                continue
            for link in owner.children:
                if not link.is_block or link.key != "link":
                    continue
                if link.scalar("object", "object", "enabled", default="true") == "false":
                    continue
                src = unquote(link.scalar("startNode") or "")
                dst = unquote(link.scalar("endNode") or "")
                if src and dst:
                    edges.setdefault(src, []).append(dst)

    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(u: str) -> list[str] | None:
        state[u] = 1
        stack.append(u)
        for v in edges.get(u, ()):
            st = state.get(v, 0)
            if st == 1:
                idx = stack.index(v)
                return [*stack[idx:], v]
            if st == 0:
                found = dfs(v)
                if found is not None:
                    return found
        stack.pop()
        state[u] = 2
        return None

    for node in sorted(edges):
        if state.get(node, 0) == 0:
            cycle = dfs(node)
            if cycle is not None:
                return cycle
    return None


def _resolve_actor_chain(root: Path, name: str) -> list[tuple[Path, object]]:
    chain: list[tuple[Path, object]] = []
    seen: set[str] = set()
    cur = name
    while cur and cur not in seen:
        seen.add(cur)
        p = root / "entities" / (cur + ".decl")
        if not p.is_file():
            break
        tree = parse(p.read_text(encoding="utf-8"))
        chain.append((p, tree))
        inh = unquote(tree.scalar("inherit") or "")
        cur = inh.removeprefix("entities/") if inh else ""
    return chain


def _resolve_actor_model_ref(root: Path, name: str) -> str:
    for _, tree in _resolve_actor_chain(root, name):
        model_ref = unquote(tree.scalar("edit", "renderModelInfo", "model") or "")
        if model_ref:
            return model_ref
    return ""


def _load_model_joints(
    root: Path,
    actor_name: str,
    model_ref: str,
    checked_models: dict[str, tuple[set[str], list[str], Path] | None],
    fail,
) -> tuple[set[str], list[str], Path] | None:
    if not model_ref:
        return None
    if model_ref in checked_models:
        return checked_models[model_ref]
    checked_models[model_ref] = None
    md6_path = root / (model_ref + ".decl")
    if not md6_path.is_file():
        return None
    md6_txt = md6_path.read_text(encoding="utf-8")
    if not re.search(r'\bhitTestGroup\s+"', md6_txt):
        fail("enemy.missing_hittest_group", md6_path,
             f"Actor {actor_name} md6Def has no hitTestGroup collision spheres for hitscan weapon traces")
    if not re.search(r'\bdamageGroup\s+"', md6_txt):
        fail("enemy.missing_damage_group", md6_path,
             f"Actor {actor_name} md6Def has no damageGroup joint mapping")
    m_mesh = re.search(r'\bmesh\s+"([^"]+)"', md6_txt)
    if not m_mesh:
        return None
    mesh_path = root / m_mesh.group(1).replace(".md6mesh", ".bmd6model")
    if not mesh_path.is_file():
        return None
    try:
        m_obj = parse_mesh(mesh_path.read_bytes())
        skl_str = m_obj.skeleton_name.decode("ascii", "replace")
        skl_rel = re.sub(r"^md6/mods/[^/]+/", "meshes/", skl_str).replace(".md6skl", ".bmd6skl")
        skl_path = root / skl_rel
        if not skl_path.is_file():
            return None
        parsed_skl = skeleton_edit._parse(skl_path.read_bytes())
        jw2 = parsed_skl["jw"][2]
        if jw2 not in parsed_skl["weights"] or not any(parsed_skl["weights"][jw2][:parsed_skl["nj"]]):
            fail("enemy.missing_torso_weight_group", skl_path,
                 f"Actor {actor_name} skeleton lacks WEIGHTGROUP_TORSO (slot 2), which crashes idAI2::Spawn")
        r0 = struct.unpack(">4f", parsed_skl["quat"][0])
        if abs(abs(r0[3]) - 1.0) > 1e-3:
            fail("enemy.non_identity_root_rotation", skl_path,
                 f"Actor {actor_name} root joint 0 bind rotation {tuple(round(v, 3) for v in r0)} is non-identity")
        nj_skl = int(parsed_skl["nj"])
        if 8 < nj_skl < 24 and (nj_skl % 8) != 0:
            fail("enemy.r1_origin_delta_joint_count_hazard", skl_path,
                 f"Actor {actor_name} skeleton has unpadded low joint count {nj_skl} (9..15 or 17..23), "
                 "which triggers DOOM 2016 DecodeMD6Anim origin-delta stack corruption")
        raw_joints = [n for n, _ in skeleton_edit.joint_table(skl_path.read_bytes())]
        skl_joints = {n.lower() for n in raw_joints}
        for tag_name, tag_body in re.findall(r'\btag\s+"([^"]+)"\s*\{([^{}]*)\}', md6_txt):
            m_par = re.search(r'\bparent\s+"([^"]*)"', tag_body)
            if m_par and m_par.group(1).lower() not in skl_joints:
                fail("enemy.invalid_tag_joint", md6_path,
                     f"Actor {actor_name} md6Def tag '{tag_name}' references missing skeleton joint '{m_par.group(1)}'")
        res = (skl_joints, raw_joints, skl_path)
        checked_models[model_ref] = res
        return res
    except (OSError, ValueError, struct.error) as exc:
        fail("enemy.skeleton_parse", mesh_path, str(exc))
        return None


def _audit_actor_entity(
    root: Path,
    actor_name: str,
    model_ref: str,
    checked_models: dict[str, tuple[set[str], list[str], Path] | None],
    fail,
    *, summoned=False,
) -> None:
    skl_info = _load_model_joints(root, actor_name, model_ref, checked_models, fail)
    skl_joints = skl_info[0] if skl_info else None
    raw_joints = skl_info[1] if skl_info else None
    skl_path = skl_info[2] if skl_info else None
    chain = _resolve_actor_chain(root, actor_name)
    if not chain:
        return
    ent_path, leaf_tree = chain[0]
    root_inherit = unquote(chain[-1][1].scalar("inherit") or "")

    def first_scalar(*keys: str) -> str:
        for _, t in chain:
            val = t.scalar(*keys)
            if val is not None:
                return unquote(val)
        return ""

    def first_node(*keys: str):
        for _, t in chain:
            node = t.find(*keys)
            if node is not None:
                return node
        return None

    # 1. idActor::InitInjuredStates invariant: injuredStates.num >= 1 (Level-6 fatal error if 0!)
    # and every referenced damageGroupName must exist in the actor's entityDamage decl (Level-4 warning!).
    inj_node = first_node("edit", "actorEditable", "injuredStates")
    ed_ref = first_scalar("edit", "actorEditable", "entityDamageComponent", "entityDamage")
    ed_groups: set[str] | None = None
    if ed_ref:
        ed_path = root / (ed_ref + ".decl")
        if ed_path.is_file():
            ed_tree = parse(ed_path.read_text(encoding="utf-8"))
            if not ed_tree.scalar("inherit"):
                ed_groups = {
                    unquote(r.scalar("groupName") or "").lower()
                    for r in _rows(ed_tree.find("edit", "damageGroups"))
                    if r and r.scalar("groupName")
                }

    if inj_node is not None:
        inj_num = int(inj_node.scalar("num", default="0"))
        if inj_num < 1:
            fail("enemy.empty_injured_states", ent_path,
                 f"Actor {actor_name} sets actorEditable.injuredStates.num = {inj_num}; idActor::InitInjuredStates requires >= 1 injured state (Level-6 spawn error)")
        elif ed_groups is not None:
            for st_row in _rows(inj_node):
                if not st_row:
                    continue
                for g_row in _rows(st_row.get("damageGroupMaxGoreLevels")):
                    if not g_row:
                        continue
                    g_name = unquote(g_row.scalar("damageGroupName") or "")
                    if g_name and g_name.lower() not in ed_groups:
                        fail("enemy.unknown_injured_damage_group", ent_path,
                             f"Actor {actor_name} injuredStates references damageGroupName '{g_name}' missing from {ed_ref}")

    # 2. ArticulatedFigure joint validation against skeleton (per-actor, even on shared model_ref!)
    af_ref = first_scalar("edit", "afProperties", "articulatedFigure")
    if skl_joints is not None and af_ref and af_ref != "NULL":
        af_path = root / (af_ref + ".decl")
        if af_path.is_file():
            af_txt = af_path.read_text(encoding="utf-8", errors="replace")
            raw_set = set(raw_joints or ())
            for b_name in re.findall(r'(?m)^\s*body\s+"([^"]+)"', af_txt):
                bl = b_name.lower()
                if bl in ("body_leftfoot", "body_rightfoot", "left_calf", "right_calf"):
                    req_j = "left_calf" if "left" in bl else "right_calf"
                    if req_j not in skl_joints and ("leftfoot" if "left" in bl else "rightfoot") not in skl_joints:
                        fail("enemy.reserved_af_body_name", af_path,
                             f"Actor {actor_name} articulatedFigure body '{b_name}' triggers idAnimator_AF::AddJointMod hardcoded retail foot-joint override")
            for j_ref in re.findall(r'\bjoint\s+"([^"]+)"', af_txt):
                if j_ref.lower() == "origin":
                    fail("enemy.af_origin_body_joint", af_path,
                         f"Actor {actor_name} articulatedFigure binds a body to joint 'origin', triggering idAnimator_AF::LoadBody's broken idStr fallback")
                elif j_ref.lower() not in skl_joints:
                    fail("enemy.af_unknown_joint", af_path,
                         f"Actor {actor_name} articulatedFigure references joint '{j_ref}' missing from skeleton")
                elif j_ref.lower() not in raw_set and skl_path is not None:
                    fail("enemy.uppercase_af_joint", skl_path,
                         f"Actor {actor_name} skeleton defines mixed-case joint matching AF '{j_ref}'; idDeclAF::ParseBody lowercases body joints and triggers idJointNameManager +0x30/+0x38 off-by-one handle mismatch")
            for j_ref in re.findall(r'\bjoint\s*\(\s*"([^"]+)"\s*\)', af_txt):
                if j_ref.lower() not in skl_joints:
                    fail("enemy.af_unknown_joint", af_path,
                         f"Actor {actor_name} articulatedFigure references joint '{j_ref}' missing from skeleton")

    # 3. Actor joint references (defaultHitJoint, radiusDamageJoints, aimPointJoints)
    if skl_joints is not None:
        dhj = first_scalar("edit", "aiConstants", "defaultHitJoint")
        if dhj and dhj != "NULL" and dhj.lower() not in skl_joints:
            fail("enemy.invalid_actor_joint", ent_path,
                 f"Actor {actor_name} defaultHitJoint '{dhj}' is missing from skeleton")
        rad_node = first_node("edit", "actorEditable", "radiusDamageJoints")
        if rad_node is not None:
            for i in range(int(rad_node.scalar("num", default="0"))):
                rj = unquote(rad_node.scalar(f"item[{i}]") or "")
                if rj and rj.lower() not in skl_joints:
                    fail("enemy.invalid_actor_joint", ent_path,
                         f"Actor {actor_name} radiusDamageJoints[{i}] '{rj}' is missing from skeleton")
        aim_node = first_node("edit", "actorConstants", "aimPointJoints")
        for a_row in _rows(aim_node):
            if a_row:
                aj = unquote(a_row.scalar("name") or "")
                if aj and aj.lower() not in skl_joints:
                    fail("enemy.invalid_actor_joint", ent_path,
                         f"Actor {actor_name} aimPointJoints '{aj}' is missing from skeleton")

    # 4. Entrance Anim & AnimWeb required subWebs (Level-4 console warnings if missing!)
    if root_inherit == "ai/default":
        ent_anim = first_scalar("edit", "aiEditable", "spawnSettings", "entranceAnimPath")
        expl_decl = first_scalar("edit", "aiEditable", "death", "explosionDecl")
        has_explosion_death = bool(expl_decl and expl_decl != "NULL")
        web_ref = first_scalar("edit", "aiConstants", "animation", "animWebs", "animWebs[0]")
        if web_ref:
            web_path = root / (web_ref + ".decl")
            if web_path.is_file():
                web_txt = web_path.read_text(encoding="utf-8", errors="replace")
                if summoned and ent_anim and ent_anim != "NULL":
                    fail("enemy.helper_entrance", ent_path, f"{actor_name} inherits a placement entrance")
                if not summoned and re.search(r'\bnode\s+"teleport_entrance"', web_txt) and (not ent_anim or ent_anim == "NULL"):
                    fail("enemy.missing_entrance_anim", ent_path,
                         f"Actor {actor_name} animWeb defines teleport_entrance but lacks aiEditable.spawnSettings.entranceAnimPath")
                req_subwebs = ("death",) if has_explosion_death else ("falter", "death")
                for req_sw in req_subwebs:
                    if not re.search(rf'\bsubWeb\s+"{req_sw}"', web_txt):
                        fail("enemy.missing_animweb_subweb", web_path,
                             f"Actor {actor_name} animWeb '{web_ref}' lacks required subWeb '{req_sw}'")


def _interrupt_failures(web):
    # Match inside a single edge. A return-to-idle edge on the same node
    # may legitimately wait for the last frame.
    expected = {("death", state) for state in ("death", "death_flying", "falling_loop")}
    expected.update({("falter", "pain"), ("electrocute", "idle")})
    parts = re.split(r'\bsubWeb\s+"([^"]+)"\s*\{', web)
    combat = dict(zip(parts[1::2], parts[2::2])).get("hands_combat", "")
    nodes = re.split(r'\bnode\s+"([^"]+)"\s*\{', combat)
    if len(nodes) == 1:
        yield "Missing combat nodes"
    for name, body in zip(nodes[1::2], nodes[2::2]):
        direct = set()
        for edge in re.split(r'\bedge\s*\{', body)[1:]:
            dest = re.search(r'toState\s+"([^"]+)"\s+toSubWeb\s+"([^"]+)"', edge)
            if (dest and "sourceEndRelative" not in edge
                    and re.search(r'\bsourceStartFrame\s+0\b', edge)
                    and re.search(r'\bsourceDuration\s+32767\b', edge)
                    and re.search(r'\bdestDuration\s+[012]\b', edge)):
                direct.add((dest[2], dest[1]))
        if missing := expected - direct:
            yield f"{name} lacks direct transitions to {sorted(missing)}"


def _head_sightlines(base, groups, web):
    """Check the face from the front, both quarter views and both sides on decoded idle."""
    idle = re.search(r'\bnode\s+"idle"\s*\{.*?\bname\s+"(animations/[^"]+\.md6anim)"', web, re.S)
    if not idle:
        raise ValueError("Missing idle pose")
    clip = base.parents[1] / idle[1].replace(".md6anim", ".bmd6anim")
    return head_sightlines((base / "body.bmd6skl").read_bytes(), clip.read_bytes(), groups)


def head_sightlines(skeleton: bytes, idle: bytes, groups: str, torso: str = "chest") -> bool:
    """Whether all five views are clear."""
    return all(head_sightline_angles(skeleton, idle, groups, torso).values())


def head_sightline_angles(skeleton: bytes, idle: bytes, groups: str, torso: str = "chest") -> dict[int, bool]:
    """First idle pose, with each view keyed by its angle in degrees from frontal."""
    from mounts.sdk.doom2016.anim import anim_tracks, limbs

    table = skeleton_edit.joint_table(skeleton)
    indices = {name.casefold(): i for i, (name, _) in enumerate(table)}
    rotations, positions = anim_tracks.sample(idle)[0]
    bind = skeleton_edit.bind_pose(skeleton)
    points, orientations = limbs.model_pose(
        [p for _, p in table], [rotations.get(i, q) for i, (q, _) in enumerate(bind)],
        [positions.get(i, t) for i, (_, t) in enumerate(bind)])

    def spheres(name):
        block = re.search(rf'hitTestGroup\s+"{name}"\s*\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}', groups)
        for joint, xyz, radius in re.findall(
                r'(\w+)\s*\{\s*(?:offset\s*\(([^)]+)\)\s*)?radius\s+([\d.]+)', block[1] if block else ""):
            index = indices[joint.casefold()]
            offset = limbs._rot(orientations[index], tuple(map(float, (xyz or '0 0 0').split())))
            yield tuple(a+b for a, b in zip(points[index], offset)), float(radius)

    body = list(spheres(re.escape(torso)))
    heads = list(spheres("head"))
    clear = dict.fromkeys((-90, -45, 0, 45, 90), bool(heads and body))
    for (x, y, z), radius in heads:
        for (cx, cy, cz), r in body:
            for degrees in clear:
                angle = math.radians(degrees)
                dx, dy = cx-x, cy-y
                along = dx*math.cos(angle) + dy*math.sin(angle)
                side = dx*math.sin(angle) - dy*math.cos(angle)
                chord = r*r - side*side - (z-cz)**2
                if chord >= 0 and along+math.sqrt(chord) >= radius:
                    clear[degrees] = False
    return clear


def _binding_contract(root, rec, fail):
    """Verify actor packs that export per-animation source bindings."""
    from mounts.sdk.doom2016.anim.player_clip import verify_player_clip

    slug = rec["slug"]
    web_path = root / f"decls/animweb/{slug}.decl"
    web = web_path.read_text(encoding="utf8")
    for error in _interrupt_failures(web):
        fail("enemy.interrupt", web_path, error)
    bindings = rec["bindings"]
    for name, binding in bindings.items():
        if name in ("walk", "run") and name+"_left" in bindings and name+"_right" in bindings:
            left, right = (bindings[name+suffix] for suffix in ("_left", "_right"))
            if (binding["paths"] != left["paths"] + right["paths"]
                    or binding["frames"] != left["frames"] + right["frames"] - 1):
                fail("enemy.gait", web_path, f"{name} loses a step")
        if len(binding["paths"]) > 1:
            path = root / binding["clip"].replace(".md6anim", ".bmd6anim")
            clip = verify_player_clip(path.read_bytes())
            if (clip["num_frames"], clip["frame_rate"]) != (binding["frames"], binding["fps"]):
                fail("enemy.multiclip", path, f"{name} does not cover the bound timeline")
            if name in ("walk", "run") and not re.search(
                    rf'\bnode\s+"{name}"\s*\{{(?:(?!\bnode\s+).)*?name\s+"{re.escape(binding["clip"])}"', web, re.S):
                fail("enemy.gait", web_path, f"{name} uses another clip")
    for role in ("walk", "run"):
        if role+"_left" in bindings and role+"_right" in bindings and role not in bindings:
            fail("enemy.gait", web_path, f"{role} has no full cycle")
    base = root / "meshes" / slug
    ent = root / f"entities/{slug}.decl"
    text = ent.read_text(encoding="utf8")
    death = parse(text).find("edit", "aiEditable", "death")
    mode = rec["death_mode"]
    if (not death or (death.scalar("enableRagdollOnDeath") == "true") != (mode == "ragdoll")
            or (death.scalar("useDeathAnims") == "true") != (mode == "death_anim")
            or (mode == "burst" and not death.scalar("explosionDecl"))):
        fail("enemy.death_mode", ent, f"Death settings disagree with {mode}")
    for action in rec["actions"]:
        if action["kind"] == "melee" and not action.get("hull"):
            fail("enemy.melee_reach", ent, "Melee ignores collision hulls")
    if rec["archetype"] == "stationary":
        if 'defaultMovementMode = "AIMOVEMODE_STATIC"' not in text or re.search(
                r'attackPathBlockers\s*=\s*true|aasType\s*=\s*"(?!NULL)', text):
            fail("enemy.stationary", ent, "Fixed mount can use ground navigation")
    else:
        md6 = base / "body.md6.decl"
        groups = md6.read_text(encoding="utf8")
        damage = root / f"decls/entitydamage/{slug}.decl"
        head = next((x for x in _rows(parse(damage.read_text(encoding="utf8")).find("edit", "damageGroups"))
                     if unquote(x.scalar("groupName")) == "head"), None)
        scales = _rows(head.get("damageGroupScalarInfo")) if head else []
        if not any(x.scalar("damageFlags", "headShot") == "true"
                   and float(x.scalar("damageScale", default="0")) == rec["head_scale"] for x in scales):
            fail("enemy.head_damage", damage, "Missing headshot flag or incorrect source multiplier")
        joint = re.escape(rec["tags"]["head"])
        if not re.search(rf'hitTestGroup\s+"head"\s*\{{\s*{joint}\s*\{{[^}}]*radius\s+[1-9]', groups):
            fail("enemy.head_sphere", md6, "No head sphere attached to the resolved head joint")
        elif not _head_sightlines(base, groups, web):
            fail("enemy.head_occluded", md6, "A body sphere masks a head in the first idle pose")
    mesh = parse_mesh((base / "body.bmd6model").read_bytes())
    for draw in mesh.meshes:
        ref = draw.material.decode("ascii").split("/", 2)[-1]
        path = root / "materials" / (ref + ".decl")
        text = path.read_text(encoding="utf8")
        if not re.search(r'\b(?:stage|ambient)program\s+', text):
            fail("enemy.skin_burn", path, f"{slug} has no base or overlay program")
        if re.search(r'\bambientprogram\s+', text):
            family = re.search(r'\blandpagefile\s+"([^"]+)"', text)
            if not (re.search(r'\bambientprogram\s+"?(?:snapmapplus/emissive/)?skinvmtr(?:wounds)?\b', text)
                    and family and (root / (family[1]+"_sq1.mega2")).is_file()
                    and "pulsefreq" in text and "pulseinfo" in text):
                fail("enemy.skin_burn", path, f"{slug} lacks a mapped death-fade and stagger shader")
        if re.search(r'\b(?:stage|add)program\s+', text) and FADE_PARM not in text:
            fail("enemy.card_burn", path, f"{slug} overlay ignores the body fade")


def audit_enemies(root: Path) -> dict:
    actors = ai_declarations(root)
    findings, checked = [], {}
    checked_models: dict[str, set[str] | None] = {}
    syncs = 0

    def fail(key, path, reason):
        findings.append({"kind": key, "file": path.relative_to(root).as_posix(), "message": reason})

    # An inherited native body can be a sparse delta. Its item indices,
    # conditions and even entity class must be checked against the stock
    # parent. The campaign boss gate verifies the package and stock hashes.
    native_overlays = []
    scripted = any((root / "scripts").rglob("*.lua"))
    # Only a declared child binding can omit the donor's placement animation.
    report = root.with_name(root.name + ".emit.json")
    helpers = set()
    for script in (root / "scripts").glob("*.lua"):
        helpers.update(re.findall(r'\bhelper\s*=\s*true\b(?:(?!:bind).)*?:bind\("([^"]+)"\)',
                                  script.read_text(encoding="utf8", errors="replace"), re.S))
    if report.is_file():
        try:
            members = json.loads(report.read_text(encoding="utf8")).get("members")
        except (OSError, ValueError, AttributeError) as exc:
            fail("enemy.binding", root, f"Unreadable emission report: {exc}")
            members = None
        for rec in members.values() if isinstance(members, dict) else ():
            if not isinstance(rec, dict) or "bindings" not in rec:
                continue
            try:
                _binding_contract(root, rec, fail)
                if rec.get("helper"):
                    helper = rec["helper"].removeprefix("entities/")
                    if helper not in actors or helper not in helpers:
                        script = root / ("scripts/" + rec["slug"] + ".lua")
                        fail("enemy.helper_binding", script, f"Missing helper binding for {helper}")
            except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
                fail("enemy.binding", root, str(exc))
    for name, fx in actors.items():
        if not scripted:
            body = parse((root / "entities" / (name + ".decl")).read_text(encoding="utf8"))
            base = unquote(body.scalar("inherit") or "")
            overlay = root / (fx + ".decl")
            parent = (unquote(parse(overlay.read_text(encoding="utf8")).scalar("inherit") or "")
                      if overlay.is_file() else "")
            if (not body.scalar("class") and base.startswith(("ai/", "entities/"))
                    and (not fx or fx.startswith("fx/") or parent.startswith("fx/"))):
                native_overlays.append(name)
                continue
        if fx not in checked:
            path = root / (fx + ".decl")
            if not fx.startswith(("effects/", "decls/fx/")):
                path = root / "effects" / (fx + ".decl")
            try:
                checked[fx] = _burns(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError, IndexError):
                checked[fx] = False
        if not checked[fx]:
            fail("enemy.burn", root / "entities" / (name + ".decl"),
                 f"{fx or 'Missing body FX'} needs fast DEATH_2 and BFG ramps and a cancellable delayed DEATH_1 ramp")
        _audit_actor_entity(root, name, _resolve_actor_model_ref(root, name), checked_models, fail,
                            summoned=name in helpers)
    for path in (root / "decls/aicomponent_flight").rglob("*.decl"):
        try:
            fl_tree = parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            fail("enemy.flight_parse", path, str(exc))
            continue
        inh = unquote(fl_tree.scalar("inherit") or "")
        if "cacodemon" in inh:
            for key in ("deathFallingLoop", "deathGroundHit"):
                val = unquote(fl_tree.scalar("edit", key) or "")
                if not val or val.startswith("zion/"):
                    fail("enemy.flight_stock_death_anim", path,
                         f"{inh} inherits stock {key}; override it to the actor's own animWeb death node")
        if scripted:
            raw_delay = fl_tree.scalar("edit", "delayToHideAfterDeath", "value")
            if raw_delay is not None and float(raw_delay) >= 0.0:
                fail("enemy.flight_early_death_hide", path,
                     "Scripted flyers must set delayToHideAfterDeath < 0 so idAI2Component_Flight::DeadThink does not post EV_Remove(0) against deathStartTime == 0")
            elif inh and raw_delay is None:
                fail("enemy.flight_early_death_hide", path,
                     f"Scripted flyer inheriting {inh} must explicitly set delayToHideAfterDeath < 0")
    for path in (root / "decls/aimovementgraph").rglob("*.decl"):
        try:
            cycle = _movement_graph_cycle(parse(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            fail("enemy.movement_graph_parse", path, str(exc))
            continue
        if cycle is not None:
            fail("enemy.movement_graph_cycle", path,
                 f"idDeclAIMovementGraph must be acyclic (cycle: {' -> '.join(cycle)})")
    for tmpl_path in (root / "editor/templates").rglob("*.decl"):
        try:
            tmpl_tree = parse(tmpl_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            fail("enemy.template_parse", tmpl_path, str(exc))
            continue
        if unquote(tmpl_tree.scalar("inherit") or "") == "demons/hellified_marine_shotgunner_enc":
            att_num = tmpl_tree.scalar("edit", "renderInfo", "renderModelAttachments", "num")
            if att_num is None or int(att_num) != 0:
                fail("enemy.inherited_editor_attachment", tmpl_path,
                     "Template inheriting demons/hellified_marine_shotgunner_enc must set renderInfo.renderModelAttachments.num = 0 to avoid missing 'shield' tag warnings")
    for lua_path in (root / "scripts").rglob("*.lua"):
        lua_txt = lua_path.read_text(encoding="utf-8", errors="replace")
        if re.search(r'(?:play_effect|on_death)\s*\([^)\r\n]*_spawn_fx["\']', lua_txt):
            fail("enemy.permanent_spawn_fx_leak", lua_path,
                 "Spawning *_spawn_fx (func/fx) via render.play_effect/on_death leaks a permanent idEntityFx without EV_Remove")
    for path in (root / "decls/syncinteractions").rglob("*.decl"):
        syncs += 1
        data = path.read_text(encoding="utf-8")
        if "HAS_BLACKBOARD_ENTRY" in data:
            try:
                if order_wounds(parse(data)):
                    fail("sync.predicate_order", path, "Move GORED and NOT_GORED before HAS_BLACKBOARD_ENTRY")
            except (ValueError, IndexError) as exc:
                fail("sync.parse", path, str(exc))
    catalog = root / "editor/strings.json"
    if catalog.is_file() or (actors and (root / "editor").exists()):
        try:
            strings = json.loads(catalog.read_bytes())
            if not isinstance(strings, dict) or not all(isinstance(v, str) for v in strings.values()):
                raise ValueError("Expected a flat map of string keys to text")
        except (OSError, ValueError) as exc:
            fail("editor.strings", catalog, str(exc))
        for path in (root / "editor/strings").glob("*.json"):
            fail("editor.strings", path, "Use editor/strings.json for the enemy pack")
    return {"ok": not findings, "actors": list(actors), "effects": checked, "native_overlays": native_overlays,
            "syncs": syncs, "findings": findings}
