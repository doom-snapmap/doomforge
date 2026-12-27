"""DOOM Eternal's own answers, as read: what Eternal's evaluator and classes decide, from Eternal's data alone.

This module never reads the port. It takes the demon's Eternal decls from its closure (the aifsmmanager graph as
Eternal writes it, in metres and seconds; the attack graph; the positioning parms and the behaviour through their
``inherit`` chains) and answers as Eternal's code does, by the readings named on each function (R-AR5's audit, TY4b,
R-AR3, R-M5; addresses in DOOMEternalx64vk.25216728). Where a reading is missing the answer is ``None``: not judged,
never guessed.

Two kinds of expectation come out of it:

- :func:`class_cases`: for every link and condition object of the graph whose class has a reading here, a grid of
  situations (range, bearing, a memory value) with Eternal's answer. ``doomforge.eternal.brain_check.check`` asks the
  port's classes the same question on the converted graph.
- :func:`evaluator_cases`: for every timer, gate and passthrough the graph writes, a small machine that isolates it,
  with the time or count Eternal's evaluator gives. The port's evaluator runs the same machine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mounts.sdk.core.decl.decltext import Node, num, parse, unquote

# ---------------------------------------------------------------- readings (evidence for each rule below)
READINGS = {
    "default category": "Shared_ShouldAttack's constructor FUN_14212bc50 writes \"default\" into categoryName "
                        "(R-AR5 K2, read); a subgraph's proxySubgraphNames add their attacks (TY4b, read)",
    "attack criteria": "subgraph, node and attack validationCriteria: distanceRange (min 0, max 20 m when absent), "
                       "distanceRange_absolute, arcDirection / arcHalfLength (R-AR5 K3, TY4b, read); "
                       "validWalkStates under VALIDATE_WALKSTATE, a standing AI needing _WHILE_STOPPED (FUN_140901660, "
                       "R-AR6, read); each check only under its validatorTypes bit, a block without validatorTypes running "
                       "every check for an attack and none for a node or a subgraph (FUN_140abb020, FUN_140abb930, "
                       "FUN_140abba00), an absent attack block the defaults; the subgraph's and node's blocks skipped under "
                       "AIATTACKFLAG_REVALIDATING, which only the engine's revalidation sets (FUN_14090b530, FUN_14090e500, "
                       "FUN_14090a310; R-AR7, read); a node whose decl writes enabled false offers no attack (R-SO1: the "
                       "third ported demon's from_old node; inferred from the field)",
    "range and angle": "Shared_EnemyInRangeAndAngle: range in metres, maxAngle in degrees each side (TY4b, read)",
    "cardinal range": "Shared_TargetDistanceFilter cardinalDistanceRange: metres x the AI's scale (strings "
                      "0x142aff8e0, R-AR5 D5, read)",
    "throw facing": "Shared_CanThrowProjectile: the facing dot to the target >= the aiBehavior's minThrowDot "
                    "(R-AR5 R7 / F5, read)",
    "memory key": "HasTempMemoryKey defaults keyValue 1, acceptGreaterThan true, acceptEntities true "
                  "(FUN_1421a6630, R-AR5 F7, read); a key never set reads 0 and passes when it equals keyValue, or "
                  "with acceptGreaterThan when keyValue <= it (FUN_1407d6f30, R-AR6, read)",
    "behaviour keys": "HasBehaviorKey is true only for a key in the AI's behaviour-key list (FUN_1407d6740), which "
                      "only the AI's aiEditable.behaviorKeys_allowed / _disabled and its behaviour sets fill "
                      "(FUN_140762a20, FUN_1407c6050): with none set the list is empty and the answer no (R-AR6, read)",
    "viable position": "Shared_ReachedViablePosition (FUN_140a05be0): the positioning parms of the link's "
                       "positioningParmsDecl, else the AI's own; over maxDistanceFromEnemy or maxOptimalDistanceFromEnemy "
                       "no (R-AR5 MV4, read)",
    "timers on taken": "timers_setOnTaken: set when the link is taken, before its onTakenSnippets (FUN_140a3d040, "
                       "R-AR5 S12, read)",
    "timers on evaluate": "timers_setOnEvaluate: set each time the link is evaluated (R-AR5 S13, inferred)",
    "min seconds": "minSecondsInState: the link is not tested before the state has run that long (TY4b, read)",
    "passthrough": "idShared_Passthrough_Immediate resolves in the same evaluation (FLAG_UPDATE_IMMEDIATELY, up to "
                   "5 evaluations an update; R-AR5 S7/S8, read)",
    "low-level strategy": "Shared_LowLevelStrategy (FUN_140a03000) matches the chooser FUN_1407b1cf0 (parms from "
                          "FUN_140a0d650: 2 s, 0 s, 2 s, 2 s, a 5 s sight window) against strategyList: no target or "
                          "below CONFIRMED FULL_FIRE; damaged within 2 s or a heavy aim not ended HOLD_FIRE; the target "
                          "unseen 5 s, or unseen now and not fired at within 2 s, PEEK_ONLY when threatened else FULL_FIRE; "
                          "else COVERED_FIRE when threatened (damage, fired at or aimed at within 2 s, the heavy aim) else "
                          "FULL_FIRE (timers 2, 15, 16, 18 of the enum table 0x14408c6d0; lowLevelStrategy_t 0x144071a40; "
                          "R-AR7, read; the two idAIVolatile flag bits it also reads are not identified and read clear)",
    "should charge": "Shared_ShouldCharge (FUN_140a077e0): no enemy or a blocked path answers none; the AI's encounter "
                     "role ROLE_CHARGE (7) answers SHOULD_MOVE (0x43), any other role STOP (0x47) (R-SO1, read). "
                     "SnapMap assigns no roles: STOP",
    "charge melee": "Shared_ChargeMelee (FUN_140a007d0): the charge_melee timer expired (unless ignoreChargeTimer), no "
                    "failed charge move in the last 2.5 s, not in turret mode, an enemy on an unblocked path, aware "
                    "(CONFIRMED) and seen, not injured, within range x the AI's scale; then yes (0xb0) (R-SO1, read)",
    "target off limits": "Shared_TargetOffLimits (FUN_140a0cb80): YES (8) when the target stands in the AI's off-limits "
                         "volumes, else NO (9) (R-SO1, read). SnapMap has no off-limits volumes: NO",
    "target type": "idAICondition_Shared_TargetFilter_TargetType (FUN_1407da280): the enemy (or the candidate list) "
                   "kept by kind: a player while players (+0x20), a non-actor while nonActors (+0x21), a demon whose "
                   "monster type is in monsters (+0x18); true when one remains (R-SO1, read). players defaults true "
                   "(inferred: the Soldier's graph leaves it unset on the link that must hold for a player)",
}
METRE_DEFAULT_MAX = 20.0          # an attack criterion's distanceRange.maxRange when the decl states none (K3)
HALF_ARC_DEFAULT = 45.0


def _val(x, default=None):
    if isinstance(x, dict):
        x = x.get("value", default)
    if x is None:
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _range(r) -> tuple[float | None, float | None]:
    if not isinstance(r, dict):
        return None, None
    return _val(r.get("minRange")), _val(r.get("maxRange"))


# ---------------------------------------------------------------- Eternal's decls
def merged(decls, folder: str, name: str, seen: frozenset = frozenset()) -> Node | None:
    """A closure decl's tree with its ``inherit`` chain applied (a parent outside the closure is not read)."""
    if not decls.has(folder, name) or (folder, name) in seen:
        return None
    own = parse(decls._read(folder, name))
    parent = unquote(own.scalar("inherit"))
    if not parent:
        return own
    base = merged(decls, folder, parent, seen | {(folder, name)})
    if base is None:
        return own
    _merge(base, own)
    return base


def _merge(base: Node, own: Node) -> None:
    for c in own.children or ():
        if c.key == "inherit":
            continue
        have = base.get(c.key)
        if have is not None and have.is_block and c.is_block:
            _merge(have, c)
        elif have is not None:
            base.children[base.children.index(have)] = c.copy()
        else:
            base.children.append(c.copy())


def _tree_dict(node: Node | None):
    """A decl tree as plain dicts and lists (``item[i]`` blocks become a list), numbers as floats."""
    if node is None:
        return None
    if not node.is_block:
        v = unquote(node.value)
        n = num(node.value)
        return n if n is not None and not (node.value or "").startswith('"') else v
    items = [(c.key, c) for c in node.children if c.key.startswith("item[")]
    if items and len(items) + sum(1 for c in node.children if c.key == "num") == len(node.children):
        out = []
        for _k, c in sorted(items, key=lambda kc: int(kc[0][5:-1])):
            v = _tree_dict(c)
            out.append(v.get("object", v) if isinstance(v, dict) and "className" in v else v)
        return out
    return {c.key: _tree_dict(c) for c in node.children}


@dataclass
class EternalData:
    """What the oracle reads of one demon: its attack graph, positioning parms and behaviour, by Eternal name."""
    attackgraph: dict = field(default_factory=dict)       # subgraph name -> subgraph dict
    positioning: dict = field(default_factory=dict)       # "<folder name>" (e.g. "x/aggressive") -> data dict
    default_positioning: str | None = None
    min_throw_dot: float | None = None
    behavior_keys_set: bool | None = None     # whether the AI's entityDef allows or disables any behaviour key
    behavior_keys_set: bool | None = None     # whether the entityDef's aiEditable allows or disables any key

    @classmethod
    def read(cls, decls, behavior: str | None = None, attackgraph: str | None = None) -> "EternalData":
        d = cls()
        if attackgraph is None:
            names = decls.names("attackgraph")
            attackgraph = names[0] if len(names) == 1 else None
        if attackgraph:
            tree = merged(decls, "attackgraph", attackgraph)
            sgs = _tree_dict(tree.find("edit", "subGraphs")) if tree is not None else None
            for sg in sgs or []:
                if isinstance(sg, dict) and sg.get("name"):
                    d.attackgraph[sg["name"]] = sg
        for name in decls.names("aipositioningparms"):
            tree = merged(decls, "aipositioningparms", name)
            data = _tree_dict(tree.find("edit", "data")) if tree is not None else None
            if isinstance(data, dict):
                d.positioning[name] = data
                if name.endswith("/default"):
                    d.default_positioning = name
        if behavior is None:
            own = [n for n in decls.names("aibehavior") if n.endswith("/default") and n.count("/") >= 2]
            behavior = own[0] if len(own) == 1 else None
        if behavior:
            tree = merged(decls, "aibehavior", behavior)
            if tree is not None:
                d.min_throw_dot = num(tree.scalar("edit", "minThrowDot"))
        ents = [n for n in decls.names("entitydef") if n.startswith("ai/")]
        if len(ents) == 1:
            tree = merged(decls, "entitydef", ents[0])
            if tree is not None:
                ae = tree.find("edit", "aiEditable")
                d.behavior_keys_set = (ae is not None and any(ae.get(k) is not None for k in
                                                              ("behaviorKeys_allowed", "behaviorKeys_disabled")))
        return d


# ---------------------------------------------------------------- situations and classes
@dataclass(frozen=True)
class Situation:
    metres: float = 10.0
    angle: float = 0.0             # degrees left of the demon's facing
    visible: bool = True
    memory: tuple = ()             # ((key, value), ...)

    def as_dict(self) -> dict:
        return {"metres": self.metres, "angle": self.angle, "visible": self.visible,
                "memory": {k: v for k, v in self.memory}}


def _in(v: float, lo: float | None, hi: float | None) -> bool:
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _validates(vc: dict, block: str, check: str) -> bool:
    """Whether a criteria block runs `check` (FUN_140901660 tests each by its validatorTypes bit): a written
    validatorTypes runs the checks it lists; an attack's block that writes none runs every check (its constructor
    FUN_140abb020 keeps FUN_140abaf00's 0xffffffff), a subgraph's or a node's none (FUN_140abba00 / FUN_140abb930 write
    0 after FUN_140abaf00; R-AR7, read)."""
    types = vc.get("validatorTypes")
    if types is None:
        return block == "attack"
    return check in str(types)


def criteria(vc: dict | None, s: Situation, block: str = "attack") -> bool:
    """One validationCriteria block of an attack graph (``block``: attack, node or subgraph) in situation s. A block
    the decl leaves out is the constructor's: every check with the defaults for an attack (0..20 m, the arc 0 +- 45),
    no check for a node or a subgraph."""
    if not isinstance(vc, dict):
        if block != "attack":
            return True
        vc = {}
    if _validates(vc, block, "VALIDATE_DISTANCE"):
        lo, hi = _range(vc.get("distanceRange"))
        if not _in(s.metres, lo or 0.0, hi if hi is not None else METRE_DEFAULT_MAX):
            return False
        alo, ahi = _range(vc.get("distanceRange_absolute"))
        if not _in(s.metres, alo, ahi):
            return False
    if _validates(vc, block, "VALIDATE_DIRECTION"):
        if abs(_wrap(s.angle - _val(vc.get("arcDirection"), 0.0))) > _val(vc.get("arcHalfLength"), HALF_ARC_DEFAULT):
            return False
    if "VISIBILITY_REQUIRED" in str(vc.get("advancedFlags", "")) and not s.visible:
        return False
    # VALIDATE_WALKSTATE (FUN_140901660, R-AR6, read): a standing AI needs VALIDITY_USABLE_WHILE_STOPPED among the
    # block's validWalkStates (every situation here is of a standing AI)
    walks = vc.get("validWalkStates")
    if walks is not None and _validates(vc, block, "VALIDATE_WALKSTATE") \
            and "VALIDITY_USABLE_WHILE_STOPPED" not in str(walks):
        return False
    return True


def should_attack(data: EternalData, p: dict, s: Situation) -> bool | None:
    if p.get("waitForPendingAttackCheckAlways") in (True, "true", 1):
        return None        # it waits for the clip's own attack check (FUN_140a06a90, R-AR5 K1): a clip's row, not a situation
    cat = p.get("categoryName") or "default"                      # FUN_14212bc50
    if cat not in data.attackgraph:
        return None if not data.attackgraph else False
    # the request's flags are ShouldAttack's attackFlags (+0xf8, passed whole by FUN_14090d280 / d360 / d2f0 into the
    # request's +0x68); with AIATTACKFLAG_REVALIDATING (bit 25) the selection FUN_14090b530 skips the subgraph's and the
    # node's criteria. Only the attack manager's revalidation sets it itself (FUN_14090e500, FUN_14090a310; R-AR7, read)
    revalidating = "AIATTACKFLAG_REVALIDATING" in str(p.get("attackFlags", ""))
    return _subgraph_attacks(data, cat, p, s, set(), revalidating)


def _subgraph_attacks(data: EternalData, name: str, p: dict, s: Situation, seen: set, revalidating: bool = False) -> bool:
    """Whether a subgraph offers an attack here: its proxies' attacks first (proxySubgraphNames, TY4b), then its own
    nodes', each behind the subgraph's, the node's and the attack's criteria (the first two skipped when
    revalidating)."""
    sg = data.attackgraph.get(name)
    if sg is None or name in seen:
        return False
    seen.add(name)
    if any(_subgraph_attacks(data, px, p, s, seen, revalidating) for px in sg.get("proxySubgraphNames") or []):
        return True
    if not revalidating and not criteria(sg.get("validationCriteria"), s, "subgraph"):
        return False
    for node in sg.get("nodes") or []:
        if not isinstance(node, dict) or (p.get("nodeName") and node.get("name") != p.get("nodeName")):
            continue
        if node.get("enabled") in (False, "false", 0):      # a node the decl disables offers nothing (idDeclAttackNode)
            continue
        if not revalidating and not criteria(node.get("validationCriteria"), s, "node"):
            continue
        for a in node.get("attackList") or []:
            if isinstance(a, dict) and criteria(a.get("validationCriteria"), s, "attack"):
                return True
    return False

def in_range_angle(p: dict, s: Situation) -> bool:
    lo, hi = _range(p.get("range"))
    if not _in(s.metres, lo, hi):
        return False
    ang = _val(p.get("maxAngle"))
    return ang is None or abs(_wrap(s.angle)) <= ang


def distance_filter(p: dict, s: Situation) -> bool | None:
    if _val(p.get("deferredWaitTime"), 0.0) > 0 or p.get("pathKeyMemoryString"):
        return None        # a deferred path query: its first answers depend on the query's timing (not read)
    judged = False
    for key in ("cardinalDistanceRange", "pathLengthRange"):
        if key in p:
            judged = True
            lo, hi = _range(p[key])
            if not _in(s.metres, lo, hi):
                return False
    return True if judged else None


def throw_facing(data: EternalData, p: dict, s: Situation) -> bool | None:
    if data.min_throw_dot is None:
        return None
    if math.cos(math.radians(s.angle)) < data.min_throw_dot:
        return False
    return None            # inside the facing gate the other gates (the arc, the projectile's range) decide


def memory_key(p: dict, s: Situation) -> bool:
    mem = dict(s.memory)
    v = mem.get(p.get("keyName"), 0.0)                             # FUN_1406f1690: a key never set reads 0
    want = _val(p.get("keyValue"), 1.0)
    greater = p.get("acceptGreaterThan", True) not in (False, "false", 0)
    return v == want or (greater and v >= want)


def behavior_key(data: EternalData, p: dict, s: Situation) -> bool | None:
    if data.behavior_keys_set is None:
        return None
    return False if not data.behavior_keys_set else None           # a filled list: its keys are not built here


def viable_position(data: EternalData, p: dict, s: Situation) -> bool | None:
    name = p.get("positioningParmsDecl")
    parms = data.positioning.get(name) if name else data.positioning.get(data.default_positioning or "")
    if parms is None:
        return None
    if not _in(s.metres, None, _val(parms.get("maxDistanceFromEnemy"))):
        return False
    if not _in(s.metres, None, _val(parms.get("maxOptimalDistanceFromEnemy"))):
        return False
    return s.visible


CLASSES = {
    "Shared_ShouldAttack": ("default category", lambda d, p, s: should_attack(d, p, s)),
    "Shared_EnemyInRangeAndAngle": ("range and angle", lambda d, p, s: in_range_angle(p, s)),
    "idAICondition_Shared_EnemyInRangeAndAngle": ("range and angle", lambda d, p, s: in_range_angle(p, s)),
    "Shared_TargetDistanceFilter": ("cardinal range", lambda d, p, s: distance_filter(p, s)),
    "Shared_CanThrowProjectile": ("throw facing", lambda d, p, s: throw_facing(d, p, s)),
    "idAICondition_Shared_HasTempMemoryKey": ("memory key", lambda d, p, s: memory_key(p, s)),
    "Shared_HasTempMemoryKey": ("memory key", lambda d, p, s: memory_key(p, s)),
    "Shared_ReachedViablePosition": ("viable position", lambda d, p, s: viable_position(d, p, s)),
    "idAICondition_Shared_HasBehaviorKey": ("behaviour keys", lambda d, p, s: behavior_key(d, p, s)),
    "Shared_LowLevelStrategy": ("low-level strategy", lambda d, p, s: strategy_matches(p, s)),
    "Shared_ShouldCharge": ("should charge", lambda d, p, s: should_charge(p, s)),
    "Shared_ChargeMelee": ("charge melee", lambda d, p, s: charge_melee(p, s)),
    "Shared_TargetOffLimits": ("target off limits", lambda d, p, s: "TRANSCODE_NO"),
    "idAICondition_Shared_TargetFilter_TargetType": ("target type", lambda d, p, s: target_type(p, s)),
}

# half a metre off the round numbers Eternal's decls write as range edges, so no answer turns on a rounding
DISTANCES = (1.5, 3.5, 6.5, 9.5, 12.5, 14.5, 18.5, 25.5, 36.5, 45.5)
ANGLES = (0.0, 40.0, 75.0, 120.0, 170.0)


def situations(cls: str, p: dict) -> list[Situation]:
    if "HasTempMemoryKey" in cls:
        key = p.get("keyName") or "k"
        return [Situation(memory=())] + [Situation(memory=((key, float(v)),)) for v in (0, 1, 2, 3)]
    if cls == "Shared_LowLevelStrategy":
        out = []
        for dmg in (None, 1.0, 3.0):
            for seen in (None, 3.0, 6.0):
                for fired in (None, 1.0):
                    for aimed in (None, 1.0):
                        for vis in (True, False):
                            mem = tuple((k + "_ago", v) for k, v in zip(STRATEGY_KEYS, (dmg, seen, fired, aimed))
                                        if v is not None)
                            out.append(Situation(metres=20.0, visible=vis, memory=mem))
        return out
    return [Situation(metres=m, angle=a) for m in DISTANCES for a in ANGLES]


# Shared_LowLevelStrategy's chooser (FUN_1407b1cf0, R-AR7, read). The situation's memory gives the ages, in seconds, of
# the events the chooser reads ("<key>_ago"; a key left out was never set, as an Eternal timer that counts from 0):
# __last_damage (TIMER_LAST_DAMAGE), __last_seen (the perception's last sight), __last_fired_at (TIMER_LAST_FIRED_AT),
# __last_aimed_at (TIMER_LAST_AIMED_AT); visible is the sight this frame. The target is held at CONFIRMED.
STRATEGY_KEYS = ("__last_damage", "__last_seen", "__last_fired_at", "__last_aimed_at")


def low_level_strategy(s: Situation) -> str:
    mem = dict(s.memory)

    def within(key: str, seconds: float) -> bool:
        age = mem.get(key + "_ago")
        return age is not None and age < seconds

    damaged = within("__last_damage", 2.0)
    fired_at = within("__last_fired_at", 2.0)
    threatened = damaged or fired_at or within("__last_aimed_at", 2.0)
    if damaged:
        return "STRAT_HOLD_FIRE"
    if not (s.visible or within("__last_seen", 5.0)) or (not s.visible and not fired_at):
        return "STRAT_PEEK_ONLY" if threatened else "STRAT_FULL_FIRE"
    return "STRAT_COVERED_FIRE" if threatened else "STRAT_FULL_FIRE"


def should_charge(p: dict, s: Situation) -> str:
    return "TRANSCODE_STOP"                     # SnapMap gives no encounter role (A.encounter_role: ROLE_NONE)


def charge_melee(p: dict, s: Situation) -> bool:
    return s.visible and s.metres <= _val(p.get("range"), 0.0)


def target_type(p: dict, s: Situation) -> bool:
    return p.get("players", True) not in (False, "false", 0)      # the situation's enemy is the player


def strategy_matches(p: dict, s: Situation) -> bool:
    return low_level_strategy(s) in [str(x) for x in (p.get("strategyList") or [])]


def class_cases(raw_graph: dict, data: EternalData) -> list[dict]:
    """Every link and condition object of the raw graph (Eternal's own values) whose class has a reading, across
    its situations, with Eternal's answer. A case names its place in the graph (``link`` position or ``object``
    owner and path) so the port is asked with its own converted parameters for the same object."""
    out = []
    for l in raw_graph["links"]:
        if l.get("disabled") or l["class"] not in CLASSES:
            continue
        reading, f = CLASSES[l["class"]]
        for s in situations(l["class"], l["params"] or {}):
            want = f(data, l["params"] or {}, s)
            if want is not None:
                out.append({"id": f"link {l['pos']} {l['name']}", "class": l["class"], "where": {"link": l["pos"]},
                            "situation": s.as_dict(), "eternal": want, "reading": reading})
    for o in raw_graph["objects"]:
        if o["class"] not in CLASSES:
            continue
        reading, f = CLASSES[o["class"]]
        for s in situations(o["class"], o["params"] or {}):
            want = f(data, o["params"] if isinstance(o["params"], dict) else {}, s)
            if want is not None:
                out.append({"id": f"{o['owner']} :: {o['path']}", "class": o["class"],
                            "where": {"owner": o["owner"], "path": o["path"]}, "situation": s.as_dict(),
                            "eternal": want, "reading": reading})
    return out


# ---------------------------------------------------------------- the evaluator
def _timers(lst) -> list[tuple[str, float, float]]:
    out = []
    for t in lst or []:
        if isinstance(t, dict) and t.get("name"):
            lo, hi = _range(t.get("range"))
            out.append((t["name"], lo or 0.0, hi if hi is not None else (lo or 0.0)))
    return out


def evaluator_cases(raw_graph: dict) -> list[dict]:
    """Small machines that isolate one evaluator rule each, built from the graph's own links: what Eternal's
    evaluator gives (a dwell in seconds, a count of evaluations) beside the machine (``fsm.lua``'s graph form)."""
    out = []
    seen = set()
    for l in raw_graph["links"]:
        if l.get("disabled"):
            continue
        p = l["params"] if isinstance(l["params"], dict) else {}
        for name, lo, hi in _timers(p.get("timers_setOnTaken")):
            key = ("taken", name, lo, hi)
            if key in seen:
                continue
            seen.add(key)
            out.append({"id": f"timers_setOnTaken {name} ({l['name']})", "rule": "timers on taken",
                        "graph": _mini_taken(name, lo, hi), "measure": "dwell", "state": "aim", "next": "shot",
                        "seconds": hi + 2.0, "eternal": [lo, hi]})
        evals = _timers(p.get("timers_setOnEvaluate"))
        required = {n for n, _a, _b in _timers(p.get("timers_required"))}
        for name, lo, hi in evals:
            if name in required and ("eval", name, lo, hi) not in seen:
                seen.add(("eval", name, lo, hi))
                out.append({"id": f"timers_setOnEvaluate {name} ({l['name']})", "rule": "timers on evaluate",
                            "graph": _mini_evaluate(name, lo, hi), "measure": "count", "state": "checks", "seconds": 1.0,
                            "eternal": [math.floor(1.0 / hi) if hi > 0 else 0, math.ceil(1.0 / lo) + 1 if lo > 0 else 999]})
        ms = _val(p.get("minSecondsInState"))
        if ms and ("min", ms) not in seen:
            seen.add(("min", ms))
            out.append({"id": f"minSecondsInState {ms:g} ({l['name']})", "rule": "min seconds",
                        "graph": _mini_min(ms), "measure": "dwell", "state": "a", "next": "b",
                        "seconds": ms + 2.0, "eternal": [ms, ms]})
    passthroughs = [s for s in raw_graph["states"] if s["class"] == "idShared_Passthrough_Immediate" and not s["disabled"]]
    if passthroughs:
        out.append({"id": f"idShared_Passthrough_Immediate ({len(passthroughs)} states)", "rule": "passthrough",
                    "graph": _mini_passthrough(), "measure": "same_update", "state": "p", "next": "b",
                    "eternal": [0, 0]})
    return out


def _g(states: dict, links: list, default: str) -> dict:
    order = list(states)
    for i, l in enumerate(links):
        states[l["from"]].setdefault("links", []).append(i + 1)
    return {"root": "f", "fsm_order": ["f"], "fsms": {"f": {"name": "f", "default": default, "state_order": order,
            "states": {n: dict(s, name=n, params=s.get("params", {}), links=s.get("links", [])) for n, s in states.items()}}},
            "links": links}


def _mini_taken(name, lo, hi):
    return _g({"check": {"class": "idAIState"}, "aim": {"class": "idAIState"}, "shot": {"class": "idAIState"}},
              [{"name": "check_To_aim", "from": "check", "to": "aim", "class": "Shared_DefaultUse",
                "params": {"timers_setOnTaken": [{"name": name, "range": {"minRange": lo, "maxRange": hi}}]}},
               {"name": "aim_To_shot", "from": "aim", "to": "shot", "class": "Shared_DefaultUse",
                "params": {"timers_required": [{"name": name}]}}], "check")


def _mini_evaluate(name, lo, hi):
    return _g({"idle": {"class": "idAIState"}, "checks": {"class": "idShared_Passthrough_Immediate"}},
              [{"name": "idle_To_checks", "from": "idle", "to": "checks", "class": "Shared_DefaultUse",
                "params": {"timers_required": [{"name": name}],
                           "timers_setOnEvaluate": [{"name": name, "range": {"minRange": lo, "maxRange": hi}}]}},
               {"name": "checks_To_idle", "from": "checks", "to": "idle", "class": "Shared_DefaultUse", "params": {}}],
              "idle")


def _mini_min(ms):
    return _g({"a": {"class": "idAIState"}, "b": {"class": "idAIState"}},
              [{"name": "a_To_b", "from": "a", "to": "b", "class": "Shared_DefaultUse",
                "params": {"minSecondsInState": {"value": ms}}}], "a")


def _mini_passthrough():
    return _g({"a": {"class": "idAIState"}, "p": {"class": "idShared_Passthrough_Immediate"}, "b": {"class": "idAIState"}},
              [{"name": "a_To_p", "from": "a", "to": "p", "class": "Shared_DefaultUse",
                "params": {"minSecondsInState": {"value": 0.1}}},
               {"name": "p_To_b", "from": "p", "to": "b", "class": "Shared_DefaultUse", "params": {}}], "a")


__all__ = ["READINGS", "EternalData", "Situation", "class_cases", "evaluator_cases", "CLASSES", "merged"]
