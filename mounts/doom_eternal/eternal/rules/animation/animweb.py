"""Eternal animWeb -> DOOM 2016 animWeb, every node, edge and state.

The Eternal and 2016 animWeb grammars are the same grammar.  Measured: every
field path of the Eternal demon web except four occurs in the 157 shipped
2016 webs (``work/TY5/out/census_*_animweb.json``), and every value except the
ones below is in 2016's vocabulary.  Node kinds are not declared types in
either game; a node's kind is its blend tree, and every kind the demon uses
exists in 2016: single clip ``anim0``, scalar selector ``anim[ s ]`` (random
``#ai_random``/``_random2``, code-set ``painIndex``/``stepSelect``/
``select01``), tag-scored selection (tagGroups), 1-D blend space
``blendy1( angle, anim[ a, b ] )`` with per-alias ``coordinate``, rate
multipliers ``* scalar``, passthrough nodes (``AW_CF_PASSTHROUGH``, no tree),
step-transition nodes (``stepTransition``).

The differences, each converted in one stated way:

1. ``state "x"`` (Eternal, bare) -> ``state "x" { }`` (2016 writes the block,
   157/157 webs).
2. ``customFlags``: AW_CF_REMEMBER_PLAY_POSITION and
   AW_CF_ALLOW_BLEND_INTO_OVERRIDE are not in 2016's AW_CF enum (both
   13954591 executables) and are dropped; 2016 restarts ``idle_fire`` at frame
   0 and blends ``seeker/into`` normally instead.
3. ``death`` node: Eternal selects with ``anim[ deathIndex ]`` where Eternal
   code writes deathIndex from the same five tag groups; 2016 code never
   writes deathIndex (no such string in either executable) and scores tags in
   the blend equation instead, so the node uses 2016's own death expression
   over the identical tag groups:
   ``Best( type, Filter( direction, Filter( part, Filter( startingInjury,
   Filter( source ) ) ) ) )`` (shipped mancubus/hellified death nodes).  A
   clip chosen in Eternal by a tag 2016 never sets (``src_fire``: the burn
   death) leaves the tree: with the tag only dropped it matched every death.
4. ``modelInfos`` -> the salted md6Def; every alias -> the salted clip.
5. ``gridSize 32.00`` -> ``32`` (2016 writes an integer).
8. ``props`` keys 2016 does not know (Eternal's ``graphTool``, an editor key some of its webs write) are dropped
   and reported (``props_dropped``): 2016's parse refuses the whole web on the first unknown key, and the demon
   then has no body anim-web (the second ported demon, live, R-LV4). The kept keys are ``vocab.ANIMWEB_PROPS_2016``.
   The same holds for a node's ``props`` block: a key 2016's node props parser does not read
   (``vocab.ANIMWEB_NODE_PROPS_2016``, both renderers) is dropped and reported (``node_props_dropped``). Eternal's
   ``debugFlags DISABLED`` (animWebNodeDebugFlag_t, an editor debug flag) is the one Eternal key the ported webs write
   there; 2016's node has no debug-flag field (idDeclAnimWebNode, 13954591 type info), so the node is kept.
7. Rate factors 2016 never drives.  A blend equation ``<tree> * scalar`` plays
   its clip at the scalar's rate.  2016 leaves two kinds of rate scalar at 0,
   and a node that multiplies by one stands on its first frame and fires no
   clip event (measured on the first ported demon: every pain node is
   ``anim[ painIndex ] * falterRate``; through a whole PAIN_FALTER and a whole
   PAIN_PUSHBACK the node stayed current for more than 4 s with 0 clip events,
   so no pain voice either):

   * a scalar name 2016 binds to an AI variable its code never writes:
     ``falterRate`` (``idAnimWebAI::blendVariables_t.falterRate``, binding at
     VK 0x1404B60E6; read 0.0 at every sample).  Eternal binds the same name
     (ai+0x99C, binding in the function at 0x14088E2D6) and its code drives it
     with the difficulty's falter rate scale: 1 for a demon whose
     aiglobalsettings mapping carries no falter modifier (the demon);
   * a scalar only the web declares, with initial value 1 (``summonRate 1``).
     The decl row carries AWSFLAG_INIT_TO_1, but an AI animator's own row has
     flags 0 and its slot of the scalar block holds 0.0 from spawn (raw read
     of the animator's scalars list and scalarMem).

   Both are Eternal's 1, so the factor is taken out of the equation
   (``RATE_FACTORS_2016_NEVER_DRIVES``, ``ENGINE_BOUND_2016``).  A scalar of
   either kind read in any other form is reported, not converted.
6. The death node's tags are the ones 2016's death code sets (idAI2 death,
   Vulkan 13954591 FUN_140400130: it builds the tag list type / direction /
   part / injury / source and sets each chosen tag's scalar to 1,
   FUN_1403f2780): the uninjured tag is ``notinjured`` (the atomic string
   2016 sets; Eternal's ``not_injured`` is never set, TL3: 1,114 "uninitialized
   blend variable" lines), and the source tags are ``src_melee`` and
   ``src_push_back`` (FUN_140744a40); Eternal's ``src_fire`` has no 2016 setter
   and is dropped from the group and the clip tags.
"""
from __future__ import annotations

import re
from collections import Counter

from mounts.sdk.doom2016.anim import naming, vocab
from mounts.sdk.doom2016.anim.web import declare_tag_scalars
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, block, leaf, parse_text, q, unq, write
from mounts.doom_eternal.eternal.rules.animation.pain_location import share_falter_locations, web_tags

DEATH_EQ = '"Best( type, Filter( direction, Filter( part, Filter( startingInjury, Filter( source ) ) ) ) )"'

# Rule 7. The scalar names an idAI2 animator binds to engine variables (read from a live animator's scalars list:
# the rows with a scalarPtr; idAnimWebAI::blendVariables_t and the move and damage tag structs).
ENGINE_BOUND_2016 = frozenset((
    "_random2 _random3 _random4 _random5 _random6 _random7 _random8 blendAngle forwardRunIndex idleIndex "
    "previousIdleIndex deathAnimIndex previousRunIndex forwardRunBlend forwardRunBlendLinear tagBlend aimAlpha walkRate "
    "runRate deathScale select01 diveIndex meleeIndex painIndex hangoutIndex prevHangoutIndex walkIndex "
    "additiveFocusAngle additiveFocusScale lookFocusYaw lookFocusYaw360 lookFocusPitch staggerRate falterRate attackRate "
    "genericLerp1 staggerTimescale ai_random departureSelect arrivalSelect stepSelect turnSelect climbSelect "
    "genericSelect fallHeightIndex bodyLookYaw bodyAimYaw bodyAimPitch bodyMoveAngle woundedPercent genericAnimScale "
    "departureMoveAngle leanAngle meleeLength meleeYaw genericLookYaw moving movingSlow light medium heavy front back "
    "left right head chest gut leftArm leftLeg rightArm rightLeg movementBlend departureBlend forwardTraversalBlend"
).split())
# Bound names 2016's code never writes, which Eternal's code holds at 1.
RATE_FACTORS_2016_NEVER_DRIVES = frozenset({"falterRate"})


def _word(name: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9_#])" + re.escape(name) + r"(?![A-Za-z0-9_])")


def _factor(name: str) -> re.Pattern:
    return re.compile(r"\s*\*\s*" + re.escape(name) + r"(?![A-Za-z0-9_])")

# Death tags 2016 never sets, as the name 2016 sets (None: dropped).
DEATH_TAGS_2016 = {"not_injured": "notinjured", "src_fire": None}


def add_summon_recovery(text, commands):
    """Allow the host to return to combat when the guard ends mid-summon.

    A summon can return only to the blocking loop in the source web.
    2016 also requests combat idle directly during a handoff. Reuse the
    authored exit blend, leaving the normal blocking transition intact.
    """
    from copy import deepcopy
    clips = {naming.resource(row["clip"]) for row in commands if row["command"] == "ae_spawnSomething"}
    if not clips:
        return text
    root = parse_text(text)
    webs = root.find("subWebs")
    hub = webs.find("subWeb", "combat") if webs else None
    if not hub or not hub.find("node", "idle"):
        return text
    for web in webs.all("subWeb"):
        for node in web.all("node"):
            trees, edges = node.find("blendTrees"), node.find("edges")
            if not trees or not edges or len(list(edges.all("edge"))) != 1:
                continue
            if not any(unq(a.value("name", "")) in clips for tree in trees.all("tree")
                       for anims in tree.all("anims") for a in anims.all("alias")):
                continue
            edge = deepcopy(edges.find("edge"))
            state, sub = edge.find("toState"), edge.find("toSubWeb")
            if not state or not sub or (state.name == "idle" and sub.name == "combat"):
                continue
            state.head[1], sub.head[1] = q("idle"), q("combat")
            edges.children.append(edge)
    return write(root)


def inherited_actor_web(text: str, primary: str, ancestors: set[str]) -> str:
    """Use the selected body in a single-model web inherited from one of its ancestors."""
    if not ancestors:
        return text
    root = parse_text(text)
    props = root.find("props")
    models = props.find("modelInfos") if props else None
    if models is None or len(models.children) != 1 or unq(models.children[0].key) not in ancestors:
        return text
    models.children[0].head[0] = q(primary)
    return write(root)


def actor_web(text: str, primary: str, scope: dict) -> str:
    """Specialize a shared, single-model web for a selected actor.

    The package identifies the original model and isolated sibling subwebs.
    Refuse a mismatched source or an edge into a removed subweb.
    """
    root = parse_text(text)
    models = root.find("props").find("modelInfos")
    if models is None or len(models.children) != 1 or unq(models.children[0].key) != scope["source_model"]:
        raise ValueError("animweb_scope needs its exact single source model")
    webs = root.find("subWebs")
    omit = set(scope["exclude_subwebs"])
    available = {w.name for w in webs.all("subWeb")}
    if not omit or not omit < available:
        raise ValueError("animweb_scope needs an existing proper subset of subwebs")
    webs.children = [w for w in webs.children if w.key != "subWeb" or w.name not in omit]
    for web in webs.all("subWeb"):
        for node in web.all("node"):
            edges = node.find("edges")
            for edge in edges.all("edge") if edges else []:
                target = edge.find("toSubWeb")
                if target and target.name in omit:
                    raise ValueError(f"animweb_scope would break {web.name}/{node.name} -> {target.name}")
    models.children[0].head[0] = q(primary)
    return write(root)


def _playable_models(node: Node) -> set[str]:
    return {tree.value("modelIndex", "0") for trees in node.all("blendTrees") for tree in trees.all("tree")
            if any(unq(alias.value("name", "")) for anims in tree.all("anims") for alias in anims.all("alias"))}


def restore_light_exits(root: Node) -> int:
    """Reuse the full reaction's idle edge when its light variant has none.

    Inferred from one of the 20 actor webs. Five light reactions lead to
    the same empty passthrough. Its full counterpart names the destination
    and supplies the blend timing. Keep unrelated branches untouched.
    """
    from copy import deepcopy

    webs = root.find("subWebs")
    restored = 0
    for web in webs.all("subWeb"):
        if not web.name.endswith("_light"):
            continue
        full = webs.find("subWeb", web.name.removesuffix("_light"))
        if not full:
            continue
        for node in web.all("node"):
            props, edges = node.find("props"), node.find("edges")
            if not props or "AW_CF_PASSTHROUGH" not in props.value("customFlags", "").split():
                continue
            if not edges or edges.all("edge") or _playable_models(node):
                continue
            sibling = full.find("node", node.name)
            exits = sibling.find("edges") if sibling else None
            if not exits:
                continue
            idle = [e for e in exits.all("edge") if e.value("toState") == '"idle"' and e.value("toSubWeb")]
            if len(idle) != 1:
                continue
            dest = webs.find("subWeb", unq(idle[0].value("toSubWeb")))
            if dest and (pose := dest.find("node", "idle")) and _playable_models(pose):
                edges.children.append(deepcopy(idle[0]))
                restored += 1
    return restored


def direct_spawn_exits(root: Node) -> int:
    """The 2016 spawn blend needs a destination tree on the actor's model.

    The source can finish a spawn through a routing node without a pose.
    Keep each incoming edge's clip filters and timing, and expose the
    router's ordered destinations directly. Other subwebs use normal path
    search and can keep their passthroughs.
    """
    from copy import deepcopy

    webs = root.find("subWebs")
    spawn = webs.find("subWeb", "spawn") if webs else None
    if not spawn:
        return 0
    nodes = {(sw.name, node.name): node for sw in webs.all("subWeb") for node in sw.all("node")}

    def destinations(sub, edge, seen):
        key = (unq(edge.value("toSubWeb", '""')) or sub, unq(edge.value("toState", '""')))
        node = nodes.get(key)
        if node is None or key in seen:
            raise ValueError(f"Missing or cyclic spawn destination {key}")
        if _playable_models(node):
            yield key
            return
        props, exits = node.find("props"), node.find("edges")
        if not props or "AW_CF_PASSTHROUGH" not in props.value("customFlags", "").split():
            raise ValueError(f"Spawn destination {key} has no blend tree")
        if not exits or not exits.find("edge"):
            raise ValueError(f"Spawn destination {key} is an empty router")
        for child in exits.all("edge"):
            yield from destinations(key[0], child, seen | {key})

    count = 0
    for node in spawn.all("node"):
        edges = node.find("edges")
        required = _playable_models(node)
        if not edges or not required:
            continue
        result = []
        for edge in edges.children:
            if edge.key != "edge":
                result.append(edge)
                continue
            for sub, state in destinations(spawn.name, edge, set()):
                if not required <= _playable_models(nodes[sub, state]):
                    raise ValueError(f"Spawn destination {sub}/{state} lacks a matching model tree")
                if sub == (unq(edge.value("toSubWeb", '""')) or spawn.name) and state == edge.find("toState").name:
                    result.append(edge)
                    continue
                direct = deepcopy(edge)
                direct.find("toState").head[1] = q(state)
                if direct.find("toSubWeb"):
                    direct.find("toSubWeb").head[1] = q(sub)
                elif sub != spawn.name:
                    direct.children.insert(direct.children.index(direct.find("toState")) + 1, leaf("toSubWeb", q(sub)))
                result.append(direct)
                count += 1
        edges.children = result
    return count


_LINEAR_BLEND = re.compile(
    r'blendy(\(\s*\w+\s*,\s*anim\[\s*(\d+)\s*,\s*(\d+)\s*\]\s*\))\\?'
)


def normalize_linear_blend(tree: Node) -> bool:
    """Write a one-axis blend in the stock form, preserving its scalar and clip range.

    Read in two related source webs: an unnumbered blendy call ends in a
    stray backslash that escapes the author's closing quote in Snapmap+.
    Eight stock 2016 equations use blendy1 for the same four-way movement.
    Infer the dimension from the selected aliases, never from the node name.
    """
    eq = tree.find("blendEq")
    if eq is None or len(eq.head) != 2:
        return False
    match = _LINEAR_BLEND.fullmatch(unq(eq.head[1]))
    if not match:
        return False
    animations = tree.find("anims")
    aliases = animations.all("alias") if animations else []
    first, last = int(match[2]), int(match[3])
    if not 0 <= first <= last < len(aliases) or not all(
        re.fullmatch(r"\(\s*[-+]?(?:\d+(?:\.\d*)?|\.\d+)\s*\)", a.value("coordinate", ""))
        for a in aliases[first:last + 1]
    ):
        raise ValueError(f"Expected one coordinate per selected alias in {eq.head[1]}")
    eq.head[1] = q("blendy1" + match[1])
    return True


def convert_animweb(text: str, converted: set[str], *, pain_location: str | None = None) -> tuple[str, dict]:
    r = parse_text(text)
    rep = Counter()
    dropped_flags = Counter()
    missing_refs = []
    sc = r.find("scalars")
    undriven = set(RATE_FACTORS_2016_NEVER_DRIVES)
    for c in (sc.children if sc is not None else []):
        if c.key not in ENGINE_BOUND_2016 and len(c.head) > 1 and c.head[1] == "1":
            undriven.add(c.key)
    undriven_read = []
    node_props_dropped = Counter()
    props = r.find("props")
    props_dropped = sorted({c.key for c in props.children if c.key not in vocab.ANIMWEB_PROPS_2016})
    props.children = [c for c in props.children if c.key in vocab.ANIMWEB_PROPS_2016]
    for c in props.children:
        if c.key == "gridSize":
            c.head[1] = str(int(round(float(c.head[1]))))
    mi = props.find("modelInfos")
    if mi is not None:
        for c in mi.children:
            c.head[0] = q(naming.decl(unq(c.head[0])))
    states = r.find("states")
    for i, c in enumerate(states.children):
        if c.key == "state" and not c.block:
            states.children[i] = block("state", c.head[1])
            rep["states"] += 1
    share_falter_locations(r.find("subWebs"))
    for sw in r.find("subWebs").all("subWeb"):
        for n in sw.all("node"):
            rep["nodes"] += 1
            p = n.find("props")
            for c in p.children:
                if c.key == "customFlags":
                    keep = [f for f in c.head[1:] if f in vocab.AW_CF_2016]
                    for f in c.head[1:]:
                        if f not in vocab.AW_CF_2016:
                            dropped_flags[f"{sw.name}/{n.name}:{f}"] += 1
                    c.head[1:] = keep
            p.children = [c for c in p.children if not (c.key == "customFlags" and len(c.head) == 1)]
            for c in p.children:
                if c.key not in vocab.ANIMWEB_NODE_PROPS_2016:
                    node_props_dropped[f"{c.key} {' '.join(c.head[1:])}".strip()] += 1
            p.children = [c for c in p.children if c.key in vocab.ANIMWEB_NODE_PROPS_2016]
            bt = n.find("blendTrees")
            for t in (bt.all("tree") if bt else []):
                web_tags(t, pain_location)
                if normalize_linear_blend(t):
                    rep["linear_blends_normalized"] += 1
                eq = t.find("blendEq")
                if eq is not None and "deathIndex" in " ".join(eq.head[1:]):
                    eq.head[1:] = [DEATH_EQ]
                    rep["death_equations_replaced"] += 1
                if eq is not None and " ".join(eq.head[1:]) == DEATH_EQ:
                    rep["death_tags_converted"] += death_tags_2016(t)
                if eq is not None:
                    for name in sorted(undriven):
                        for i in range(1, len(eq.head)):
                            new, n_sub = _factor(name).subn("", eq.head[i])
                            if n_sub:
                                eq.head[i] = new
                                rep["rate_factors_2016_never_drives_removed"] += n_sub
                            if _word(name).search(eq.head[i]):
                                undriven_read.append(f"{sw.name}/{n.name}: {name}")
                anims = t.find("anims")
                for a in (anims.all("alias") if anims else []):
                    nm = a.find("name")
                    path = unq(nm.head[1])
                    # The stock fallback occupies a tag or blend index but has
                    # no per-mod clip. Keep it in place, as shipped 2016 webs do.
                    if path == "_default.md6anim":
                        rep["default_aliases"] += 1
                    else:
                        if path not in converted:
                            missing_refs.append(f"{sw.name}/{n.name}: {path}")
                        nm.head[1] = q(naming.resource(path))
                    rep["aliases"] += 1
            for e in (n.find("edges").all("edge") if n.find("edges") else []):
                rep["edges"] += 1
    restored = restore_light_exits(r)
    if restored:
        rep["light_exits_restored"] = restored
    direct = direct_spawn_exits(r)
    if direct:
        rep["direct_spawn_exits"] = direct
    declared = declare_tag_scalars(r)
    if declared:
        rep["tag_scalars_declared"] = len(declared)
    added = add_relaxed_step_transitions(r)
    if added:
        rep["relaxed_step_transitions_added"] = len(added)
    return write(r), {"counts": dict(rep), "flags_dropped": dict(dropped_flags), "props_dropped": props_dropped,
                      "node_props_dropped": dict(node_props_dropped),
                      "rate_scalars_2016_never_drives": sorted(undriven),
                      "equations_still_reading_them": undriven_read,
                      "aliases_naming_missing_clips": missing_refs,
                      "relaxed_step_transitions": added}


def death_tags_2016(tree: Node) -> int:
    """Rename or drop the death tree's tags 2016 never sets (``DEATH_TAGS_2016``)
    in its tag groups and in each clip's ``tags``; returns the edits made."""
    edits = 0
    for g in tree.all("tagGroup"):
        kept = []
        for c in g.children:
            name = unq(c.head[1]) if c.key == "tag" and len(c.head) > 1 else None
            if name in DEATH_TAGS_2016:
                edits += 1
                if DEATH_TAGS_2016[name] is None:
                    continue
                c.head[1] = q(DEATH_TAGS_2016[name])
            kept.append(c)
        g.children = kept
    anims = tree.find("anims")
    # A clip that carries a tag 2016 never sets was chosen through that tag alone in Eternal (the demon's burn
    # death: every tag of the other groups plus src_fire). With the tag only dropped it matches every death and,
    # being the one clip with every "type" tag, wins Best( type, ... ) each time (measured: every death of the port
    # played burn_01, by its ae_playAIVO row at frame 11 where the other sixteen clips have theirs at frame 1).
    # 2016 has no such death, so the clip leaves the tree.
    if anims is not None:
        gone = [a for a in anims.all("alias")
                if any(DEATH_TAGS_2016.get(tg, "") is None for c in a.children if c.key == "tags" for tg in c.head[1:])]
        if gone:
            anims.children = [c for c in anims.children if not any(c is a for a in gone)]
            edits += len(gone)
    for a in (anims.all("alias") if anims else []):
        for c in a.children:
            if c.key != "tags":
                continue
            out = []
            for tg in c.head[1:]:
                if tg in DEATH_TAGS_2016:
                    edits += 1
                    if DEATH_TAGS_2016[tg] is None:
                        continue
                    tg = DEATH_TAGS_2016[tg]
                out.append(tg)
            c.head[1:] = out
    return edits


def add_relaxed_step_transitions(r: Node) -> list[str]:
    """Give each ``*_relaxed`` subweb the turn-in-place node of its ``*_combat`` twin.

    2016 turns an idle demon in place only through a ``stepTransition`` node
    next to the node it stands in (AnimFSM_StateIdle -> the idle turn,
    13954591 Vulkan FUN_140517250 -> FUN_140516850 -> FUN_1404fbd20); every
    stock web that has a relaxed idle gives it one (Baron ``hands_relaxed/
    steptransitions``).  Eternal's demon has turn clips only in
    ``rocket_combat/stationary_turns``, so its relaxed idle never turned (TL3
    live: ``face`` held the yaw for 8 s, no transition was asked for).  The
    closest construction: the same node and clips copied into the relaxed
    subweb, with the combat idle's edge into it, and its edge back to the
    relaxed idle.
    """
    import copy

    sws = {sw.name: sw for sw in r.find("subWebs").all("subWeb")}
    added = []
    for name, sw in sws.items():
        if not name.endswith("_relaxed"):
            continue
        combat = sws.get(name[: -len("_relaxed")] + "_combat")
        idle = sw.find("node", "idle")
        if combat is None or idle is None:
            continue
        if any(n.find("props") is not None and n.find("props").find("stepTransition") is not None
               for n in sw.all("node")):
            continue
        step = next((n for n in combat.all("node")
                     if n.find("props") is not None and n.find("props").find("stepTransition") is not None), None)
        c_idle = combat.find("node", "idle")
        if step is None or c_idle is None:
            continue
        into = next((e for e in (c_idle.find("edges").all("edge") if c_idle.find("edges") else [])
                     if unq(e.value("toState") or "") == step.name and e.find("toSubWeb") is None), None)
        if into is None:
            continue
        new = copy.deepcopy(step)
        # its edges lead back to "idle" of the subweb it now sits in
        for e in (new.find("edges").all("edge") if new.find("edges") else []):
            if e.find("toSubWeb") is not None:
                e.children = [c for c in e.children if c.key != "toSubWeb"]
        nodes = sw.children
        nodes.insert(nodes.index(idle) + 1, new)
        if idle.find("edges") is None:
            idle.children.append(block("edges"))
        idle.find("edges").children.append(copy.deepcopy(into))
        added.append(f"{name}/{step.name}")
    return added


def node_index(text: str) -> dict:
    """subweb/node -> {aliases, edges[(subweb,state)], delta, flags, eq} for any animWeb text."""
    r = parse_text(text)
    states = {unq(c.head[1]) for c in r.find("states").children if c.key == "state"}
    out = {}
    for sw in r.find("subWebs").all("subWeb"):
        for n in sw.all("node"):
            p = n.find("props")
            bt = n.find("blendTrees")
            aliases, eqs, wraps, rates = [], [], [], []
            for t in (bt.all("tree") if bt else []):
                eqs.append(" ".join(t.find("blendEq").head[1:]) if t.find("blendEq") else "")
                an = t.find("anims")
                for a in (an.all("alias") if an else []):
                    aliases.append(unq(a.find("name").head[1]))
                    wraps.append(a.value("wrap"))
                    # per-alias playback rate (absent = 1); the node plays the
                    # clip at this multiple of its own frame rate
                    rates.append(float(a.value("rate", "1")))
            edges = []
            for e in (n.find("edges").all("edge") if n.find("edges") else []):
                tsw = unq(e.value("toSubWeb")) if e.value("toSubWeb") else sw.name
                bp = e.find("blendParms")
                edges.append({"to": f"{tsw}/{unq(e.value('toState'))}",
                              "blend": {c.key: " ".join(c.head[1:]) for c in (bp.children if bp else [])}})
            out[f"{sw.name}/{n.name}"] = {
                "aliases": aliases, "wraps": wraps, "rates": rates, "edges": edges, "blendEq": eqs,
                "delta": p.value("delta") if p else None,
                "flags": (p.value("customFlags") or "").split() if p else [],
                "stepTransition": bool(p and p.find("stepTransition")),
            }
    return {"states": states, "nodes": out}
