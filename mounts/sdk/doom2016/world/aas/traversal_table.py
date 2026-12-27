"""The baked-traversal recipe: which demon, which animation, what it costs.

Everything an AAS traversal reachability needs that is *not* geometry lives
here.  Three tables:

1. :data:`MONSTERS` -- the nine demons a baked AAS traversal can name, with
   the ``reachability.travel_flags`` and ``traversalPoint.d30`` word each one
   uses.  Both words are computed from ``traversalMonsterType_t`` by the
   formula in
   ``docs/engine/the-aas-traversal-travel-flags-encode-the-traversal-monster-type.md``
   (``idTraversalHelper::TraversalMonsterTypeToTraversalFlags``, RVA
   0x2EBFB0), and every value is cross-checked below against a shipped
   payload.  MARINE is in the enum but is the player, so it is not offered.
   **The Cyberdemon is not in the enum at all** and therefore cannot use a
   baked AAS traversal, even though it has a row in the universal traversal
   table.

2. The animation lookup, read from
   ``universaltraversaltable/universal_traversal_table.decl`` at run time.
   The paths are **irregular** -- ``archvile`` and ``revenant`` live under
   ``traversals`` (plural), the hellified soldier under ``rifle_traversal``,
   and the zombie's are ``climbledgeup128`` / ``fallledgedown128`` rather than
   ``jump_ledge_*`` -- so they must be looked up, never templated.  Rows whose
   ``path`` ends in ``/_`` are placeholders meaning *this demon has no
   animation for this traversal*; :func:`animation` returns ``None`` for them.

3. :data:`ANIM_TRAVEL_TIMES` (``anim_travel_times.json``) -- the
   ``reachability.travel_time`` observed for each animation path across the
   donor corpus.  ``study_anim_times.py`` regenerates it; 200 of the 207
   observed paths carry exactly one travel_time, so the cost is a property of
   the animation and can be reused verbatim.

Nothing here invents a value.  Where a value is copied from a donor without
being understood it is marked ``copied-not-understood`` in the comment.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))   # src/aas -> src -> repo

#: The universal traversal table, relative to the repository root.
DECL_PATH = os.path.join(REPO, "reference", "snaphak_info", "alldecls",
                         "universaltraversaltable",
                         "universal_traversal_table.decl")

#: Observed travel_time per animation path, harvested from the donor corpus.
TIMES_PATH = os.path.join(HERE, "anim_travel_times.json")

#: The six quantised distances the table *names* its LEDGE rows after.  They
#: are a naming convention for the animation, **not** a constraint on the
#: geometry: see :data:`MAX_STRETCH`.
LEGAL_DISTANCES: Tuple[int, ...] = (64, 128, 192, 256, 384, 512)

#: How far shipped data stretches a traversal animation past the number in its
#: own name, as the ratio ``actual |dz| / nominal``.
#:
#: Measured over the **2484** paired traversal records in the donor corpus
#: whose animation is a LEDGE row of ``universal_traversal_table.decl``
#: (``study_scaling.py``, ``study_rules.py``).  Only **10.5 %** of them have
#: ``|dz| == nominal``; 46.9 % are larger and 42.6 % smaller.  The ratio runs
#:
#:     p0 0.188  p1 0.580  p5 0.750  p50 1.000  p95 1.563  p99 2.000  p100 2.254
#:
#: and it is not an artefact of the campaign maps -- restricted to the SnapMap
#: modules alone it is still 0.19 .. 2.25.  Even when the shipped file used the
#: demon's *largest* available animation the drop still reached 2.25x nominal
#: (``argent_tower``, zombie ``fallledgedown256`` over a 577-unit drop).
#:
#: The engine mechanism is ``animDeltaCorrection_t`` on ``idAnimFSM``
#: (``reference/snaphak_info/idlib.h``): it carries ``endPoint``,
#: ``correctTranslation``, ``animSpaceEndTranslation`` (where the animation's
#: own root motion ends) and ``animSpaceGoalTranslation`` (where it must end),
#: with ``DELTA_CORRECTION_CATEGORY_TRAVERSAL = 2`` a first-class category
#: (``enumvals.hpp``), plus ``idAnimFSM::lastTraversalEndpoint`` /
#: ``scaleLastTraversal``.  The animation is warped onto the reachability's
#: real endpoints; the nominal number only selects which clip to warp.
#:
#: 2.0 is the corpus p99 and is used as the generator's refusal threshold.
MAX_STRETCH: float = 2.0
#: The largest ratio actually observed (``argent_tower``, zombie
#: ``fallledgedown256`` over 577 units).  The validator uses this, slightly
#: padded, so shipped payloads pass as controls; the generator uses the
#: tighter :data:`MAX_STRETCH`.
MAX_STRETCH_OBSERVED: float = 2.26
#: The other end of the same envelope (corpus p0 = 0.188).  It never binds in
#: practice: every demon has a LEDGE_*_64 animation and anything at or below
#: ``maxStepHeight`` is a plain walk, so the smallest ratio the generator can
#: ask for is 19/64 = 0.30.
MIN_SQUASH: float = 0.18


# --------------------------------------------------------------------------
# 1. the demons
# --------------------------------------------------------------------------

def _flags_for(m: int) -> int:
    """``reachability.travel_flags`` for traversal-monster mask ``M``."""
    return ((0x1000 | (m << 7) | 1) << 16) & 0xFFFFFFFF


def _d30_for(m: int) -> int:
    """``traversalPoint.d30`` for traversal-monster mask ``M``.

    The low bit is set on some shipped records and clear on others (both
    forms occur for the same demon in ``wc_office_arena``); its meaning is
    unknown, and ``classic_90_climb`` -- our template -- has it clear on all
    14 traversal records, so we emit it clear.  copied-not-understood.
    """
    return 0x02000000 | (m << 12) | 0x908


@dataclass(frozen=True)
class Monster:
    #: ``traversalMonsterType_t`` value
    type_id: int
    #: the name in ``universal_traversal_table.decl``
    decl_name: str
    #: ``F >> 12`` from ``TraversalMonsterTypeToTraversalFlags``
    mask: int

    @property
    def travel_flags(self) -> int:
        return _flags_for(self.mask)

    @property
    def d30(self) -> int:
        return _d30_for(self.mask)

    @property
    def key(self) -> str:
        return self.decl_name.lower().replace(" ", "_")


#: The nine demons offered, in ``traversalMonsterType_t`` order.  MARINE
#: (type 5, mask 10) is the player and is deliberately absent; the Cyberdemon
#: is absent from the enum itself.
MONSTERS: Tuple[Monster, ...] = (
    Monster(0, "Imp", 3),
    Monster(1, "Hellified Soldier", 9),
    Monster(2, "Archvile", 5),
    Monster(3, "Revenant", 17),
    Monster(4, "Baron", 6),
    Monster(6, "Hellknight", 18),
    Monster(7, "Zombie", 12),
    Monster(8, "Mancubus", 20),
    Monster(9, "Pinky", 24),
)

BY_KEY: Dict[str, Monster] = {m.key: m for m in MONSTERS}

#: Every distinct traversal ``travel_flags`` observed anywhere in the donor
#: corpus, with the demon its paired animation name identifies.  This is the
#: cross-check on :func:`_flags_for`; see ``study_traversal.py``.
OBSERVED_FLAGS: Dict[int, str] = {
    0x11810000: "imp",                 # classic_90_climb reach 32/35, 38/40
    0x12810000: "archvile",            # hell_long_hall_wide, 223 records
    0x13010000: "baron",               # wc_office_arena / hell_long_hall_wide
    0x14810000: "hellified_soldier",   # classic_90_climb reach 30/34, 36/42
    0x16010000: "zombie",              # classic_90_climb reach 39/43
    0x18810000: "revenant",            # wc_office_arena / hell_long_hall_wide
    0x19010000: "hellknight",          # classic_90_climb reach 31/33, 37/41
    0x1A010000: "mancubus",            # wc_office_arena / hell_long_hall_wide
    0x1C010000: "pinky",               # wc_office_arena / hell_long_hall_wide
}

#: ``traversalPoint`` fields that are the same on all 14 traversal records of
#: ``classic_90_climb.aas_monster48`` and are copied verbatim.
#: ``w38`` is the one that is genuinely not understood: 128 on all 15 records
#: there and on 1834 of the 1848 paired records in the whole donor corpus (the
#: other 14 carry 132).  copied-not-understood.
TP_W38 = 128
#: 0xFFFF on all 15 records of ``classic_90_climb`` and on every record of
#: ``wc_office_arena``.  copied-not-understood.
TP_W2C = 0xFFFF
TP_W2E = 0xFFFF
#: 0 on all 15 records of ``classic_90_climb``.
TP_ZERO_FIELDS = ("w1c", "w1e", "w20", "w22", "w26")
#: ``+0x3A`` is never written by the text parser (R-003 sec 1.4) and holds
#: uninitialised stack garbage in the shipped binaries (``classic_90_climb``
#: has 65535, 0, 27, 16256, ... on consecutive records).  Record 0 of that
#: file carries 0, which is what we write.
TP_W3A = 0

#: The unit magnitude of the int16 fixed-point facing direction stored in
#: ``traversalPoint.w18``/``w1a``.  0x7FFE on 214 of the 258 records of
#: ``wc_office_arena`` and on all 14 of ``classic_90_climb``; the remaining 44
#: carry 0x7FFF.
DIR_UNIT = 32766

#: The dummy ``traversalPoints`` record every shipped file starts with, copied
#: field for field from ``classic_90_climb.aas_monster48`` record 0.  The
#: engine's own validation ("traversal point %d has an invalid start area")
#: only fires for index > 0, which is what makes record 0 a permitted dummy.
DUMMY_POINT = dict(
    f0=0.0, f4=0.0, f8=0.0, fc=0.0, f10=0.0, f14=0.0,
    w18=0, w1a=0, w1c=0, w1e=0, w20=0, w22=0,
    w24=0xFFFF, w26=0, d28=0, w2c=0xFFFF, w2e=0xFFFF, d30=0,
    w34=0, w36=0, w38=128, w3a=0,
)


# --------------------------------------------------------------------------
# 2. the animation lookup
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Anim:
    path: str
    #: the decl's ``offset.x``: how far *behind* the ledge, against the
    #: direction of travel, the animation starts.  Reproduces the start x of
    #: all 14 traversal reachabilities of ``classic_90_climb`` exactly.
    offset_x: float
    x_scale: Optional[float]


def parse_decl(text: str) -> Dict[str, Dict[str, Anim]]:
    """``{monster: {traversal type: Anim}}`` from the universal table decl.

    The file is machine-generated idDeclFile syntax with one assignment per
    line, so a line scanner is exact.  A row whose path basename is ``_`` is a
    placeholder and is dropped -- the decl has 300 rows but only 242 real
    animations.
    """
    out: Dict[str, Dict[str, Anim]] = {}
    monster = None
    cur: Optional[dict] = None
    ttype: Optional[str] = None
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r'monster\s*=\s*"([^"]*)"\s*;', s)
        if m:
            monster = m.group(1)
            out.setdefault(monster, {})
            continue
        if re.match(r'traversal\[(\d+)\]\s*=\s*\{', s):
            cur, ttype = {}, None
            continue
        if cur is None:
            continue
        m = re.match(r'type\s*=\s*"([^"]*)"\s*;', s)
        if m:
            ttype = m.group(1)
            continue
        m = re.match(r'path\s*=\s*"([^"]*)"\s*;', s)
        if m:
            cur["path"] = m.group(1)
            continue
        m = re.match(r'xScale\s*=\s*([-\d.]+)\s*;', s)
        if m:
            cur["xScale"] = float(m.group(1))
            continue
        m = re.match(r'([xyz])\s*=\s*([-\d.]+)\s*;', s)
        if m:
            cur.setdefault("offset", {})[m.group(1)] = float(m.group(2))
            continue
        if s == "}" and ttype and "path" in cur:
            if cur["path"].rsplit("/", 1)[-1] != "_":
                out[monster][ttype] = Anim(
                    cur["path"],
                    float(cur.get("offset", {}).get("x", 0.0)),
                    cur.get("xScale"))
            cur, ttype = None, None
    return out


_TABLE: Optional[Dict[str, Dict[str, Anim]]] = None
_TIMES: Optional[Dict[str, int]] = None


def table(decl_path: str = None) -> Dict[str, Dict[str, Anim]]:
    global _TABLE
    if _TABLE is None or decl_path is not None:
        p = decl_path or DECL_PATH
        with open(p, encoding="utf-8", errors="replace") as fh:
            t = parse_decl(fh.read())
        if decl_path is None:
            _TABLE = t
        return t
    return _TABLE


def times() -> Dict[str, int]:
    global _TIMES
    if _TIMES is None:
        with open(TIMES_PATH, encoding="utf-8") as fh:
            _TIMES = json.load(fh)
    return _TIMES


def animation(monster: Monster, family: str, distance: int) -> Optional[Anim]:
    """``family`` is ``LEDGE_UP`` / ``LEDGE_DOWN`` / ...; ``None`` when this
    demon has no animation for that traversal (a ``_`` placeholder)."""
    return table().get(monster.decl_name, {}).get("%s_%d" % (family, distance))


def travel_time(monster: Monster, family: str, distance: int,
                anim: Anim) -> Tuple[int, str]:
    """``(travel_time, provenance)`` for one traversal.

    ``provenance`` is ``observed`` when the exact animation path is one the
    donor corpus uses, or ``substituted:<path>@<distance>`` when it is not and
    the same demon's nearest observed distance in the same family supplies the
    number instead.  A substitution is a *cost* only -- it cannot make the
    file malformed -- but every one is reported rather than hidden.
    """
    t = times()
    if anim.path in t:
        return t[anim.path], "observed"
    best = None
    for d in sorted(LEGAL_DISTANCES, key=lambda q: (abs(q - distance), q)):
        other = animation(monster, family, d)
        if other is not None and other.path in t:
            best = (t[other.path], "substituted:%s@%d" % (other.path, d))
            break
    if best is None:
        for fam in ("LEDGE_UP", "LEDGE_DOWN"):
            for d in sorted(LEGAL_DISTANCES,
                            key=lambda q: (abs(q - distance), q)):
                other = animation(monster, fam, d)
                if other is not None and other.path in t:
                    return t[other.path], ("substituted:%s@%d"
                                           % (other.path, d))
    return best if best else (0, "unknown")


def snap_distance(height: float) -> Tuple[int, float]:
    """Nearest legal quantised distance, and the signed error ``height - D``.

    Kept for the analysis scripts.  The generator uses
    :func:`select_distance`, which is per demon and does not refuse an
    unquantised height.
    """
    d = min(LEGAL_DISTANCES, key=lambda q: (abs(q - height), q))
    return d, height - d


def available(monster: Monster, family: str) -> List[int]:
    """The nominal distances this demon really has an animation for.

    58 of the table's 300 rows are ``<monster-folder>/_`` placeholders, so this
    is shorter than :data:`LEGAL_DISTANCES` for the zombie and the hellified
    soldier and empty for the Cyberdemon (which is not offered at all).
    """
    return [d for d in LEGAL_DISTANCES
            if animation(monster, family, d) is not None]


def select_distance(monster: Monster, family: str,
                    drop: float) -> Tuple[Optional[int], float, str]:
    """Pick the animation for an **arbitrary** drop.  ``(distance, ratio, why)``.

    Rule: **nearest available nominal**, ties to the smaller.  Justification,
    all from ``study_rules.py`` over the 2484 shipped LEDGE records:

    * it reproduces the animation the shipped file actually chose 62.6 % of the
      time, against 49.3 % for "smallest nominal that covers the drop" and
      40.9 % for "largest that does not exceed it";
    * it leaves the smallest residual between animation and geometry -- median
      ``|drop - nominal|`` 8.0 and p90 32.0, against 26.5 / 74.0 for
      smallest-covering.  Since the engine delta-corrects the animation onto
      the real endpoints either way (:data:`MAX_STRETCH`), the residual is
      exactly the visual error, so minimising it is the right objective;
    * "nearest by log ratio" scores marginally better (64.3 %) but differs from
      plain nearest on 3 % of records and is harder to explain, so it is not
      used.

    ``distance`` is ``None`` when the drop cannot be served: the demon has no
    animation in this family at all, or covering the drop would need a stretch
    beyond :data:`MAX_STRETCH` (or a squash below :data:`MIN_SQUASH`).  ``why``
    then names the reason.
    """
    cand = available(monster, family)
    if not cand:
        return None, 0.0, "no-animation-in-family"
    d = min(cand, key=lambda q: (abs(q - drop), q))
    ratio = drop / float(d)
    if ratio > MAX_STRETCH:
        return None, ratio, ("beyond-animation-reach: %g units needs %.2fx the "
                             "%d-unit animation, the largest %s has; shipped "
                             "data stretches at most %.2fx"
                             % (drop, ratio, d, monster.key, MAX_STRETCH))
    if ratio < MIN_SQUASH:
        return None, ratio, ("below-animation-reach: %g units is %.2fx the "
                             "%d-unit animation, the smallest %s has"
                             % (drop, ratio, d, monster.key))
    return d, ratio, "nearest"


def max_drop(monster: Monster, family: str) -> float:
    """The tallest drop this demon can be given in this family."""
    cand = available(monster, family)
    return max(cand) * MAX_STRETCH if cand else 0.0


def eligible(family: str, distance: int) -> List[Monster]:
    """The demons that have a real animation for ``family``_``distance``."""
    return [m for m in MONSTERS if animation(m, family, distance) is not None]


def eligible_for_drop(family: str, drop: float) -> List[Monster]:
    """The demons that can be given an **arbitrary** ``drop`` in ``family``."""
    return [m for m in MONSTERS
            if select_distance(m, family, drop)[0] is not None]


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------

def self_check(verbose: bool = False) -> List[str]:
    """Assertions that tie this module to the donors.  Returns failures."""
    bad: List[str] = []
    for flags, key in OBSERVED_FLAGS.items():
        want = BY_KEY[key].travel_flags
        if want != flags:
            bad.append("travel_flags for %s: table 0x%08X, corpus 0x%08X"
                       % (key, want, flags))
    t = table()
    if len(t) != 10:
        bad.append("decl has %d monsters, expected 10" % len(t))
    if "Cyberdemon" in t and t["Cyberdemon"]:
        bad.append("Cyberdemon has %d real animations, expected 0"
                   % len(t["Cyberdemon"]))
    # the seven traversalAnimNames of classic_90_climb, in file order
    donor = [
        ("Hellified Soldier", "LEDGE_UP", 192,
         "zion/characters/monsters/hellified_soldier/rifle_traversal/"
         "jump_ledge_up_192"),
        ("Hellknight", "LEDGE_UP", 192,
         "zion/characters/monsters/hellknight/traversal/jump_ledge_up_192"),
        ("Imp", "LEDGE_UP", 192,
         "zion/characters/monsters/imp/traversal/jump_ledge_up_192"),
        ("Hellified Soldier", "LEDGE_DOWN", 192,
         "zion/characters/monsters/hellified_soldier/rifle_traversal/"
         "jump_ledge_down_192"),
        ("Hellknight", "LEDGE_DOWN", 192,
         "zion/characters/monsters/hellknight/traversal/jump_ledge_down_192"),
        ("Imp", "LEDGE_DOWN", 192,
         "zion/characters/monsters/imp/traversal/jump_ledge_down_192"),
        ("Zombie", "LEDGE_DOWN", 192,
         "zion/characters/monsters/zombie/traversal/fallledgedown192"),
    ]
    for name, fam, dist, path in donor:
        got = animation(BY_KEY[name.lower().replace(" ", "_")], fam, dist)
        if got is None or got.path != path:
            bad.append("classic_90_climb anim %s %s_%d: got %r"
                       % (name, fam, dist, got and got.path))
    # the ledge lip of classic_90_climb: up traversals start at 384 + |offset|
    for name, want in (("Imp", 416), ("Hellified Soldier", 424),
                       ("Hellknight", 457)):
        a = animation(BY_KEY[name.lower().replace(" ", "_")], "LEDGE_UP", 192)
        if 384 + abs(a.offset_x) != want:
            bad.append("classic_90_climb up start for %s: 384+%g != %d"
                       % (name, abs(a.offset_x), want))
    # ...and the down traversals start at 320 - |offset|
    for name, want in (("Imp", 300), ("Hellified Soldier", 304),
                       ("Hellknight", 296), ("Zombie", 292)):
        a = animation(BY_KEY[name.lower().replace(" ", "_")],
                      "LEDGE_DOWN", 192)
        if 320 - abs(a.offset_x) != want:
            bad.append("classic_90_climb down start for %s: 320-%g != %d"
                       % (name, abs(a.offset_x), want))
    # travel times of classic_90_climb, read straight off the donor
    for name, fam, want in (("Hellified Soldier", "LEDGE_UP", 243),
                            ("Hellknight", "LEDGE_UP", 226),
                            ("Imp", "LEDGE_UP", 113),
                            ("Hellified Soldier", "LEDGE_DOWN", 210),
                            ("Hellknight", "LEDGE_DOWN", 176),
                            ("Imp", "LEDGE_DOWN", 103),
                            ("Zombie", "LEDGE_DOWN", 423)):
        mon = BY_KEY[name.lower().replace(" ", "_")]
        a = animation(mon, fam, 192)
        got, prov = travel_time(mon, fam, 192, a)
        if got != want or prov != "observed":
            bad.append("travel_time %s %s_192: got %d (%s), want %d"
                       % (name, fam, got, prov, want))
    # the manager's expected-value table for height 128
    expect128 = {
        "Archvile": "archvile/traversals/jump_ledge_up_128",
        "Revenant": "revenant/traversals/jump_ledge_up_128",
        "Baron": "baron/traversal/jump_ledge_up_128",
        "Hellknight": "hellknight/traversal/jump_ledge_up_128",
        "Imp": "imp/traversal/jump_ledge_up_128",
        "Mancubus": "mancubus/traversal/jump_ledge_up_128",
        "Pinky": "pinky/traversal/jump_ledge_up_128",
        "Hellified Soldier":
            "hellified_soldier/rifle_traversal/jump_ledge_up_128",
        "Zombie": "zombie/traversal/climbledgeup128",
    }
    for name, tail in expect128.items():
        mon = BY_KEY[name.lower().replace(" ", "_")]
        up = animation(mon, "LEDGE_UP", 128)
        want = "zion/characters/monsters/" + tail
        if up is None or up.path != want:
            bad.append("LEDGE_UP_128 %s: got %r want %r"
                       % (name, up and up.path, want))
        down = animation(mon, "LEDGE_DOWN", 128)
        wdown = want.replace("jump_ledge_up_128", "jump_ledge_down_128") \
                    .replace("climbledgeup128", "fallledgedown128")
        if down is None or down.path != wdown:
            bad.append("LEDGE_DOWN_128 %s: got %r want %r"
                       % (name, down and down.path, wdown))
    # --- the arbitrary-height policy ------------------------------------
    # An exact quantised height must still pick its own animation.
    for d in LEGAL_DISTANCES:
        for fam in ("LEDGE_UP", "LEDGE_DOWN"):
            for mon in eligible(fam, d):
                got, ratio, why = select_distance(mon, fam, float(d))
                if got != d or abs(ratio - 1.0) > 1e-9:
                    bad.append("select_distance(%s, %s, %d) = %r (%s), "
                               "expected the exact distance"
                               % (mon.key, fam, d, got, why))
    # 100 units: nearest is 128, not 64 (|100-128| = 28 < |100-64| = 36).
    imp = BY_KEY["imp"]
    for fam in ("LEDGE_UP", "LEDGE_DOWN"):
        got, ratio, _why = select_distance(imp, fam, 100.0)
        if got != 128:
            bad.append("select_distance(imp, %s, 100) = %r, expected 128"
                       % (fam, got))
        got, _r, _w = select_distance(imp, fam, 200.0)
        if got != 192:
            bad.append("select_distance(imp, %s, 200) = %r, expected 192"
                       % (fam, got))
        got, _r, _w = select_distance(imp, fam, 19.0)
        if got != 64:
            bad.append("select_distance(imp, %s, 19) = %r, expected 64"
                       % (fam, got))
    # The zombie's LEDGE_UP tops out at 128, so 2.0x it is its ceiling.
    zom = BY_KEY["zombie"]
    if available(zom, "LEDGE_UP") != [64, 128]:
        bad.append("zombie LEDGE_UP available = %r, expected [64, 128]"
                   % available(zom, "LEDGE_UP"))
    if max_drop(zom, "LEDGE_UP") != 256.0:
        bad.append("zombie LEDGE_UP max_drop = %g, expected 256"
                   % max_drop(zom, "LEDGE_UP"))
    if select_distance(zom, "LEDGE_UP", 257.0)[0] is not None:
        bad.append("zombie should not be offered a 257-unit climb")
    if select_distance(zom, "LEDGE_UP", 250.0)[0] != 128:
        bad.append("zombie should climb 250 with its 128 animation")
    # ...and the hellified soldier's at 192.
    hs = BY_KEY["hellified_soldier"]
    if available(hs, "LEDGE_UP") != [64, 128, 192]:
        bad.append("hellified_soldier LEDGE_UP available = %r"
                   % available(hs, "LEDGE_UP"))
    if max_drop(hs, "LEDGE_UP") != 384.0:
        bad.append("hellified_soldier LEDGE_UP max_drop = %g, expected 384"
                   % max_drop(hs, "LEDGE_UP"))
    # every demon can be given an arbitrary height inside its reach
    for mon in MONSTERS:
        for fam in ("LEDGE_UP", "LEDGE_DOWN"):
            for drop in (19.0, 37.5, 100.0, 137.0, 200.0, 201.0):
                if drop <= max_drop(mon, fam):
                    d, _r, why = select_distance(mon, fam, drop)
                    if d is None:
                        bad.append("select_distance(%s, %s, %g) refused: %s"
                                   % (mon.key, fam, drop, why))
    if verbose:
        print("traversal_table self-check: %d failures" % len(bad))
        for b in bad:
            print("   FAIL", b)
    return bad


if __name__ == "__main__":
    import sys
    fails = self_check(verbose=True)
    print()
    print("%-20s %-4s %-12s %-12s" % ("demon", "type", "travel_flags", "d30"))
    for m in MONSTERS:
        print("%-20s %-4d 0x%08X   0x%08X" % (m.decl_name, m.type_id,
                                              m.travel_flags, m.d30))
    print()
    for d in LEGAL_DISTANCES:
        up = eligible("LEDGE_UP", d)
        dn = eligible("LEDGE_DOWN", d)
        print("distance %3d: up %d/9 (%s)  down %d/9 (%s)"
              % (d, len(up), ", ".join(m.key for m in up),
                 len(dn), ", ".join(m.key for m in dn)))
    print()
    print("arbitrary-height reach (nominal x %.2f, the shipped p99 stretch):"
          % MAX_STRETCH)
    print("%-20s %-28s %-28s" % ("demon", "LEDGE_UP", "LEDGE_DOWN"))
    for m in MONSTERS:
        print("%-20s %-28s %-28s"
              % (m.key,
                 "%s -> up to %g" % (available(m, "LEDGE_UP"),
                                     max_drop(m, "LEDGE_UP")),
                 "%s -> up to %g" % (available(m, "LEDGE_DOWN"),
                                     max_drop(m, "LEDGE_DOWN"))))
    print()
    print("which demons can be given an arbitrary drop:")
    for drop in (18, 19, 40, 100, 137, 200, 256, 257, 300, 385, 512, 700,
                 1024, 1025):
        up = eligible_for_drop("LEDGE_UP", float(drop))
        dn = eligible_for_drop("LEDGE_DOWN", float(drop))
        print("  drop %4d: up %d/9  down %d/9   %s"
              % (drop, len(up), len(dn),
                 "" if len(up) == 9 and len(dn) == 9
                 else "missing up: %s | missing down: %s"
                      % (",".join(m.key for m in MONSTERS if m not in up)
                         or "-",
                         ",".join(m.key for m in MONSTERS if m not in dn)
                         or "-")))
    sys.exit(1 if fails else 0)
