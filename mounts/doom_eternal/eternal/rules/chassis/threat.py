"""DOOM 2016's threat table from the demon's own Eternal damage-state graph (R-GAPS-B gap 1, "Port rule").

Rule (keyed on Eternal's data: the graph's ``idAIDamageState_LinkCondition_SDPS`` entries, the damage collections
they list, the player weapons' damage decls and the demon's Eternal ``monsterType``):

* **The entries.** From the graph's rest node (the first node of its first subgraph) every link is followed in order;
  a destination with actions is a candidate (its ``StateAction_Pain`` reaction, its ``StateAction_Buckets``
  ``clearThisBucket``, its ``minReEnterSeconds``), a destination without actions is passed through (Eternal's
  search, ``FUN_140721970``).  Each SDPS entry of the link into a candidate gives one entry: bucket type,
  ``totalDamageNeeded`` (none: any amount), ``overrideMinReEnterSeconds`` (else the node's), the listed damage
  collections and decls, the excluded ones.  The stagger reactions belong to ``doomforge.eternal.rules.sync.stagger``
  and are left to it; entries gated on health or on ``overrideDecls`` are not weapon rows.
* **Who stands for whom.** ``threat_counterparts.json`` (data, not a demon's choice): each 2016 campaign damage decl
  (the decl SnapMap's threat lookup sees, ``aiThreatOverrideDamageDecl``) and the Eternal collection or decl it
  stands for.  An entry applies to a counterpart when it lists it (or a collection holding it), refuses it when it
  excludes it, and applies to every damage when it lists nothing.
* **The rows.** The default mapping holds the entries that list nothing (Eternal: any decl reaches them; on both
  graphs read only the twitch heavy, so an unlisted 2016 weapon no longer falters).  A counterpart gets a mapping when its
  entries differ from the default's or it has a stimulus scale: row 0 the scale row (``totalDamageNeeded``
  ``SCALE_ROW_NEED``, ``stimulusScale S``, ``PAIN_NONE``, no clear: 2016's ``FUN_1406E05A0`` returns the stimulus
  scale of the first row whose need is below the stagger bucket), then the entries' rows with Eternal's need and
  re-entry and ``clearThisBucket``, then the stagger row last (when the sync rule gives one; ``rows`` says why
  last).  ``useFullSearch``
  ``FULL_SEARCH``, so a mapped decl never borrows the default's rows.
* **S** = F_eternal / F_2016 (R-GAPS-B rule 4): the fill per second when each side's fire interval is under its
  game's bucket ``decayDelay`` (no leak between shots: only the rate matters), else the fill per shot.  A side's fill
  per shot is, over its damage decls, pellets (the projectile's ``spawnCount``, 1 with ``onlyOneTraceCanDealDamage``)
  x the damage figure (``DAMAGE_FIGURE``) x the mitigation row for the receiver (Eternal: the demon's own Eternal
  ``monsterType``; 2016: the port's ``AI_MONSTER_GENERIC``; first row naming the type, else the first row naming
  none) capped by its ``maxDamage`` (per frame unless ``damagePerFrame false``) x ``aiStimulusScale``.  Every number
  is read from the decls (Eternal's from its archives, 2016's from the installed game), inheritance merged field by
  field and lists by index (R-GAPS-B ``edmg.py`` / ``sdmg.py``); only the fire intervals are stated in the JSON with
  their source.

Checked on the two demons' graphs extracted to date (same shape, different needs and re-entries, the dash
smash in the falter list of one and the special list of the other).  Grade: read (both executables and the data,
R-GAPS-B); nothing here is watched.  What must be measured live before trusting it is in the switches below.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from mounts.sdk.core.decl.decltext import Node, fmt, num, parse, unquote

COUNTERPARTS = Path(__file__).with_name("threat_counterparts.json")

#: Write the per-decl scale row (row 0, PAIN_NONE, ``stimulusScale S``).  Unproven live (R-GAPS-B "measure (a)"): that
#: a negative need parses (stock ``threat/drone`` and ``threat/cacodemon_defensive`` write -0.1) and that
#: ``FUN_1406E05A0`` returns this row's scale, so the demon's bucket delta per hit is S x damage.  False retreats to
#: S = 1 everywhere (the rows stay).
SCALE_ROW = True
#: the scale row's need: below any bucket value, so it is the first row the stimulus lookup passes
SCALE_ROW_NEED = -1
#: ``useFullSearch``.  False so a mapped decl never borrows the default mapping's rows (R-GAPS-B rule 3).  Unproven
#: live ("measure (b)"): that with it false a passing PAIN_NONE row gives no pain and lets a higher row win.
FULL_SEARCH = False
#: the damage figure a decl's fill is read at: "point_blank" (``pointBlankDamage`` where the decl writes one, else
#: the mean of its minimum and maximum) or "mean" (always the mean).  Point blank on both sides: the 2016 super
#: shotgun's measured 1,200 a blast at 250 units (R-G5) is 16 x its point-blank 75, and both games' shotguns hold
#: point blank to about 10 m.  A splash decl's mean keeps the ratio of two splashes at the same fraction of radius.
DAMAGE_FIGURE = "point_blank"
#: the port's 2016 monster type (doomforge.eternal.rules.chassis.aibuild.MONSTER_TYPE), whose mitigation rows 2016 applies
DOOM2016_MONSTER_TYPE = "AI_MONSTER_GENERIC"
#: reactions another rule writes (doomforge.eternal.rules.sync.stagger)
STAGGER_REACTIONS = ("PAIN_STAGGER_VULNERABLE", "PAIN_STAGGER")

_SDPS = "idAIDamageState_LinkCondition_SDPS"
_PAIN = "idAIDamageState_StateAction_Pain"
_BUCKETS = "idAIDamageState_StateAction_Buckets"


# ------------------------------------------------------------------ decl helpers
def items(node: Node | None) -> list[Node]:
    if node is None or not node.is_block:
        return []
    return sorted((c for c in node.children if c.key.startswith("item[")), key=lambda c: int(c.key[5:-1]))


def _obj(item: Node) -> Node:
    return item.get("object") if item.get("object") is not None else item


def _cls(item: Node) -> str:
    return unquote(item.scalar("className") or "") or ""


def _strings(node: Node | None) -> tuple[str, ...]:
    return tuple(unquote(c.value) for c in items(node) if not c.is_block)


def merge(base: Node | None, over: Node) -> Node:
    """Inheritance: fields merged one by one, list items by index (R-GAPS-B edmg.py / sdmg.py)."""
    if base is None or not over.is_block or not base.is_block:
        return over.copy()
    out = base.copy()
    for c in over.children:
        b = out.get(c.key)
        if b is None:
            out.children.append(c.copy())
        else:
            out.children[out.children.index(b)] = merge(b, c)
    return out


def resolved(text: Callable[[str], str | None], name: str, depth: int = 0) -> Node | None:
    """A decl's ``edit`` block merged down its ``inherit`` chain (``text(name)`` gives a decl's text or None)."""
    body = text(name)
    if body is None or depth > 16:
        return None
    tree = parse(body)
    edit = tree.get("edit") or Node("edit", children=[])
    inherit = unquote(tree.scalar("inherit") or "")
    if inherit:
        base = resolved(text, inherit, depth + 1)
        if base is not None:
            return merge(base, edit)
    return edit


# ------------------------------------------------------------------ the graph
@dataclass(frozen=True)
class Entry:
    link: str
    node: str
    reaction: str
    bucket: str
    need: float | None                 # None: any amount
    reenter_s: float | None
    clear: bool
    collections: tuple[str, ...] = ()
    decls: tuple[str, ...] = ()
    excluded_collections: tuple[str, ...] = ()
    excluded_decls: tuple[str, ...] = ()

    @property
    def any_damage(self) -> bool:
        return not self.collections and not self.decls


def entries(graph: Node) -> list[Entry]:
    """The weapon entries reachable from the graph's rest node, in Eternal's search order."""
    e = graph.get("edit") if graph.get("edit") is not None else graph
    subgraphs = items(e.get("subGraphs"))
    nodes: dict[str, Node] = {}
    order: list[str] = []
    for sg in subgraphs:
        for n in items(_obj(sg).get("nodes")):
            o = _obj(n)
            name = unquote(o.scalar("name") or "")
            nodes[name] = o
            order.append(name)
    if not order:
        return []
    rest = order[0]
    links: dict[str, list[Node]] = {}
    for link in items(e.get("links")):
        lo = _obj(link)
        links.setdefault(unquote(lo.scalar("startNode") or ""), []).append(lo)
    out: list[Entry] = []

    def candidate(o: Node) -> tuple[str, bool] | None:
        reaction, clear = None, False
        for a in items(o.get("actions")):
            ao = _obj(a)
            if _cls(a) == _PAIN and reaction is None:
                reaction = unquote(ao.scalar("reaction") or "")
        for a in items(o.get("actions")):
            ao = _obj(a)
            if _cls(a) == _BUCKETS and unquote(ao.scalar("painType") or reaction) == reaction:
                clear = (ao.scalar("clearThisBucket") or "false") == "true"
        return (reaction, clear) if reaction else None

    def walk(start: str, seen: set[str], minimum: float | None = None) -> None:
        for lo in links.get(start, []):
            end = unquote(lo.scalar("endNode") or "")
            o = nodes.get(end)
            if o is None or (o.scalar("enabled") or "true") == "false" or end in seen:
                continue
            sdps = [c for c in items(lo.get("conditions")) if _cls(c) == _SDPS]
            if o.get("actions") is None:            # passed through
                lower_bound = minimum
                if sdps:
                    # A plain accumulated damage gate before a split applies
                    # to every branch below it, never to its siblings.
                    gates = items(_obj(sdps[0]).get("entries"))
                    if (len(sdps) != 1 or len(gates) != 1
                            or [v.key for v in gates[0].children] != ["totalDamageNeeded"]
                            or (amount := num(gates[0].scalar("totalDamageNeeded"))) is None):
                        raise NotImplementedError(f"unsupported SDPS filters on pass-through link {lo.scalar('name')}")
                    lower_bound = max(minimum or 0, amount)
                walk(end, seen | {end}, lower_bound)
                continue
            got = candidate(o)
            if got is None or got[0] in STAGGER_REACTIONS:
                continue
            reaction, clear = got
            node_s = num(o.scalar("minReEnterSeconds", "value"))
            for cond in sdps:
                for entry in items(_obj(cond).get("entries")):
                    if entry.scalar("prerequisiteHealthFraction") is not None or entry.get("overrideDecls") is not None:
                        continue
                    over = num(entry.scalar("overrideMinReEnterSeconds", "value"))
                    need = num(entry.scalar("totalDamageNeeded"))
                    if minimum is not None:
                        need = max(minimum, need or 0)
                    out.append(Entry(
                        link=unquote(lo.scalar("name") or ""), node=end, reaction=reaction,
                        bucket=unquote(entry.scalar("bucketType") or reaction), need=need,
                        reenter_s=over if over is not None else node_s, clear=clear,
                        collections=_strings(entry.get("damageCollections")), decls=_strings(entry.get("damageDecls")),
                        excluded_collections=_strings(entry.get("excludeDamageCollections")),
                        excluded_decls=_strings(entry.get("excludeDamageDecls"))))

    walk(rest, {rest})
    return out


# ------------------------------------------------------------------ membership
class Collections:
    """Eternal's damage collections (``aidamagedeclcollection``), their decls and child collections."""

    def __init__(self, tree: Callable[[str], Node | None]):
        self._tree = tree
        self._memo: dict[str, tuple[set[str], set[str]]] = {}

    def closure(self, name: str) -> tuple[set[str], set[str]]:
        """(collections, decls) a collection holds, itself included."""
        if name in self._memo:
            return self._memo[name]
        self._memo[name] = ({name}, set())
        cols, decls = {name}, set()
        t = self._tree(name)
        e = t.get("edit") if t is not None else None
        if e is not None:
            decls |= set(_strings(e.get("damageDecls")))
            for child in _strings(e.get("childCollections")):
                c2, d2 = self.closure(child)
                cols |= c2
                decls |= d2
        self._memo[name] = (cols, decls)
        return cols, decls


def _holds(cols: tuple[str, ...], decls: tuple[str, ...], cp: dict, C: Collections) -> bool:
    if "collection" in cp:
        _, mine = C.closure(cp["collection"])
        return any(cp["collection"] in C.closure(c)[0] for c in cols) or bool(mine & set(decls))
    d = cp["decl"]
    return d in decls or any(d in C.closure(c)[1] for c in cols)


def applies(entry: Entry, cp: dict | None, C: Collections) -> bool:
    """Whether an entry reaches a hit of the counterpart (None: a decl no list names)."""
    if cp is not None and _holds(entry.excluded_collections, entry.excluded_decls, cp, C):
        return False
    if entry.any_damage:
        return True
    return cp is not None and _holds(entry.collections, entry.decls, cp, C)


# ------------------------------------------------------------------ the stimulus scale
def _mitigation(dp: Node | None, monster_type: str) -> Node | None:
    rows = items(dp.get("aiDamageMitigation")) if dp is not None else []
    for r in rows:
        if monster_type in (unquote(r.scalar("monsterType") or "") or "").split():
            return r
    for r in rows:
        if not r.scalar("monsterType"):
            return r
    return None


def _value(e: Node, key: str) -> float | None:
    """Eternal writes ``minDamage { defaultValue }`` on ``edit``; 2016 ``damageParms.minDamage``."""
    v = num(e.scalar(key, "defaultValue"))
    if v is None:
        v = num(e.scalar(key))
    if v is None:
        v = num(e.scalar("damageParms", key))
    return v


def _figure(e: Node) -> tuple[float, str]:
    pb = num(e.scalar("damageParms", "pointBlankDamage"))
    if DAMAGE_FIGURE == "point_blank" and pb is not None:
        return pb, f"pointBlankDamage {fmt(pb)}"
    lo, hi = _value(e, "minDamage") or 0.0, _value(e, "maxDamage") or 0.0
    return (lo + hi) / 2, f"mean of {fmt(lo)}-{fmt(hi)}"


def _projectile_decls(p: Node) -> set[str]:
    out = set()
    for c in p.children or ():
        if not c.is_block and c.key.lower().endswith("damagedecl") and c.value:
            out.add(unquote(c.value))
    return out


def side_fill(side: dict, text: Callable[[str, str], str | None], monster_type: str) -> dict:
    """One game's fill per shot for a scale side of the counterpart JSON (``damage``, ``projectile``, ``interval_ms``)."""
    pellets, pnote = 1, "no projectile: 1 a shot"
    pdecls: set[str] = set()
    if side.get("projectile"):
        p = resolved(lambda n: text("projectile", n), side["projectile"])
        if p is None:
            raise LookupError(f"projectile {side['projectile']} not found")
        pdecls = _projectile_decls(p)
        if (p.scalar("onlyOneTraceCanDealDamage") or "false") == "true":
            pellets, pnote = 1, f"{side['projectile']} onlyOneTraceCanDealDamage"
        else:
            pellets = int(num(p.scalar("spawnCount")) or 1)
            pnote = f"{side['projectile']} spawnCount {pellets}"
    parts, total = [], 0.0
    for name in side["damage"]:
        if pdecls and name not in pdecls:
            raise ValueError(f"{side['projectile']} fires {sorted(pdecls)}, not {name}")
        e = resolved(lambda n: text("damage", n), name)
        if e is None:
            raise LookupError(f"damage decl {name} not found")
        fig, fnote = _figure(e)
        dp = e.get("damageParms")
        m = _mitigation(dp, monster_type)
        scalar = num(m.scalar("damageScalar")) if m is not None else None
        scalar = 1.0 if scalar is None else scalar
        cap = num(m.scalar("maxDamage")) if m is not None else None
        cap = cap if cap is not None and cap > 0 else None
        per_frame = m is None or (m.scalar("damagePerFrame") or "true") != "false"
        stim = num(dp.scalar("aiStimulusScale")) if dp is not None else None
        stim = 1.0 if stim is None else stim
        if cap is not None and per_frame:
            dmg = min(cap, pellets * fig * scalar)
        elif cap is not None:
            dmg = pellets * min(cap, fig * scalar)
        else:
            dmg = pellets * fig * scalar
        part = dmg * stim
        total += part
        parts.append({"decl": name, "pellets": pellets, "pellets_from": pnote, "figure": fig, "figure_from": fnote,
                      "mitigation": None if m is None else {"monsterType": unquote(m.scalar("monsterType") or "") or "(none)",
                                                             "damageScalar": scalar, "maxDamage": cap,
                                                             "damagePerFrame": per_frame},
                      "aiStimulusScale": stim, "fill": part})
    return {"per_shot": total, "interval_ms": side.get("interval_ms"), "parts": parts}


def stimulus_scale(scale: dict, eternal_text, doom_text, eternal_type: str, decay: tuple[float | None, float | None]) -> dict:
    """S for one counterpart row: ``eternal_text(type, name)`` / ``doom_text(type, name)`` give decl texts;
    ``decay`` the (Eternal, 2016) bucket ``decayDelay`` in ms."""
    fe = side_fill(scale["eternal"], eternal_text, eternal_type)
    fd = side_fill(scale["doom2016"], doom_text, DOOM2016_MONSTER_TYPE)
    te, td = fe["interval_ms"], fd["interval_ms"]
    rate = (te is not None and td is not None and decay[0] is not None and decay[1] is not None
            and te < decay[0] and td < decay[1])
    if rate:
        s = (fe["per_shot"] / te) / (fd["per_shot"] / td)
        form = f"per second: {fmt(fe['per_shot'])} / {fmt(te)} ms : {fmt(fd['per_shot'])} / {fmt(td)} ms"
    else:
        s = fe["per_shot"] / fd["per_shot"]
        form = f"per shot: {fmt(fe['per_shot'])} : {fmt(fd['per_shot'])}"
    return {"S": round(s, 4), "form": form, "eternal": fe, "doom2016": fd}


# ------------------------------------------------------------------ the table
@dataclass
class Table:
    default: list[Entry]
    mappings: list[dict] = field(default_factory=list)      # {"decl", "row", "entries", "scale"}
    entries: list[Entry] = field(default_factory=list)


def load_counterparts(path: Path = COUNTERPARTS) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def counterpart_decls(path: Path = COUNTERPARTS) -> list[str]:
    """The 2016 player damage decls a threat table may name as mapping keys (the counterpart table's rows and native 2016 rows)."""
    doc = load_counterparts(path)
    out = [r["decl"] for r in doc["rows"]]
    seen = set(out)
    for r in doc.get("native_2016") or ():
        if r["decl"] not in seen:
            out.append(r["decl"])
            seen.add(r["decl"])
    return out


def paininfo_decay_delay(edit: Node | None) -> float | None:
    """``painInfo.decayDelay`` anywhere under a resolved entityDef ``edit`` (both games keep it under the actor's
    constants, at different depths)."""
    if edit is None:
        return None
    stack = [edit]
    while stack:
        n = stack.pop()
        for c in n.children or ():
            if c.key == "painInfo" and c.is_block and c.scalar("decayDelay") is not None:
                return num(c.scalar("decayDelay"))
            if c.is_block:
                stack.append(c)
    return None


def table(graph: Node, C: Collections, counterparts: dict, scale_of: Callable[[dict], dict | None]) -> Table:
    """The rows of the threat table: ``scale_of(row)`` gives a row's stimulus-scale record (None: S = 1)."""
    found = entries(graph)
    default = [e for e in found if applies(e, None, C)]
    t = Table(default=default, entries=found)
    mapped: set[str] = set()
    for row in counterparts["rows"]:
        cp = row.get("counterpart")
        mine = [e for e in found if applies(e, cp, C)]
        sc = scale_of(row) if row.get("scale") else None
        if mine == default and sc is None:
            continue
        t.mappings.append({"decl": row["decl"], "row": row, "entries": mine, "scale": sc})
        mapped.add(row["decl"])
    for native in counterparts.get("native_2016") or ():
        decl = native["decl"]
        if decl in mapped:
            continue
        reaction = native["reaction"]
        entry = Entry(link="native_2016", node="native_2016", reaction=reaction, bucket=reaction,
                      need=0.0, reenter_s=None, clear=False)
        t.mappings.append({"decl": decl,
                           "row": {"decl": decl, "basis": "native_2016", "counterpart": {"decl": decl}},
                           "entries": [entry], "scale": None})
        mapped.add(decl)
    return t


def reaction_row(e: Entry) -> Node:
    from mounts.sdk.doom2016.decls.build import block, kv, q

    b = block("item[0]")
    b.children.append(kv("totalDamageNeeded", fmt(e.need if e.need is not None else 0)))
    if e.reenter_s:
        b.children.append(block("minRetriggerTime", kv("value", int(round(e.reenter_s * 1000)))))
    b.children.append(kv("reaction", q(e.reaction)))
    if e.clear:
        b.children.append(kv("clearThisBucket", "true"))
    return b


def scale_row(s: float) -> Node:
    from mounts.sdk.doom2016.decls.build import block, kv, q

    return block("item[0]", kv("totalDamageNeeded", fmt(SCALE_ROW_NEED)), kv("stimulusScale", fmt(s)),
                 kv("reaction", q("PAIN_NONE")))


def rows(es: list[Entry], stagger: Node | None, scale: float | None, mapped: bool = True) -> list[Node]:
    """A table's rows, in the order DOOM 2016's choice needs for Eternal's answer (the stagger wins a hit that also
    fills a weapon bucket: Eternal's damage-state search plays the reachable state of the highest reaction).

    * A damage decl's mapping (``mapped``): the scale row, the entries by need highest first, the stagger row LAST.
      2016's mapped loop (``FUN_1406DFE70``, read) returns the last row that passes; a later row must need more than
      the choice so far, and only a stagger row (reactions 9, 10) or a need of -1 skips that test.  A stagger row
      (need 0) written before the weapon rows is therefore replaced by any of them that passes on the same hit: a
      hit of 650 that left the demon alive under its stagger fraction chose the twitch or the pushback and no
      stagger was asked (watched: 0 of 6 kills, the row's answers in R-GK3).  Stock: the six per-weapon tables read
      that hold a stagger row (the chainsaw's) write it last.
    * The default mapping: the stagger row first, as the six stock default tables read do; the default loop only
      checks a row whose reaction is above the choice so far, so a passed stagger is never replaced there.

    Grade: read (both loops and the stock tables), watched on one demon.
    """
    out: list[Node] = []
    if scale is not None and SCALE_ROW:
        out.append(scale_row(scale))
    if stagger is not None and not mapped:
        out.append(stagger.copy())
    out += [reaction_row(e) for e in sorted(es, key=lambda e: -(e.need or 0))]
    if stagger is not None and mapped:
        out.append(stagger.copy())
    for i, r in enumerate(out):
        r.key = f"item[{i}]"
    return out


__all__ = ["COUNTERPARTS", "DAMAGE_FIGURE", "FULL_SEARCH", "SCALE_ROW", "SCALE_ROW_NEED", "Collections", "Entry",
           "Table", "applies", "counterpart_decls", "entries", "load_counterparts", "paininfo_decay_delay", "resolved",
           "rows", "side_fill", "stimulus_scale", "table"]
