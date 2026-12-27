"""DOOM 2016's own blood: the splatter decals, the blood pool and the blood decal materials its demons use.

Borrowed from DOOM 2016, not recreated (owner, 2026-11-16; docs/PLATFORM.md "Fidelity"): a converted demon's
blood is drawn with the host game's. Everything here is read from the installed game, never written by hand:

- ``stock_gore_blood``: the ``damageSplatterDecals`` block and the blood pool's decal of the stock demons'
  goreGraphs (``ai/...``), the form most of them share (read 2026-11-18, build 13954591, `work/LK1/stock_splat_census.py`:
  ``blood_splatter_01`` .. ``04`` 128 x 128 with their drips at opacity 0.5; the pool ``blood_pool_01`` 120 x 120,
  size variance 0.2, lifetime 5000, fade-in 2000).
- ``stock_blood_decals`` and ``blood_decal_for``: the blood decal materials 2016 ships
  (``textures/decals/blood_splatter/``) and the one of them that stands for a source game's blood decal: the same
  name when 2016 ships it, else one of the same family (the name without its number: ``blood_splatter``,
  ``blood_pool``, ``blood_splatter_fine``; a family 2016 lacks falls to the fine splatters when its name says small
  or fine, else to the splatters), chosen by the source decal's number.

Source-neutral: nothing here names a source game or a demon."""
from __future__ import annotations

import collections
import re

from mounts.sdk.core.decl.decltext import Node, parse, write

BLOOD_FOLDER = "textures/decals/blood_splatter/"


def stock_blood_decals(stock) -> list[str]:
    """The blood decal materials the installed game ships (``textures/decals/blood_splatter/*``), sorted; [] when
    ``stock`` lists no rows (a test double)."""
    return sorted({r.name for r in getattr(stock, "rows", None) or ()
                   if r.type == "material" and r.name.startswith(BLOOD_FOLDER)})


def _family(name: str) -> tuple[str, int]:
    leaf = name.rsplit("/", 1)[-1].lower()
    m = re.fullmatch(r"(.*?)_?(\d+)", leaf)
    return (m.group(1), int(m.group(2))) if m else (leaf, 1)


def blood_decal_for(name: str, stock_names: list[str]) -> str | None:
    """The stock blood decal that draws a source game's blood decal ``name`` (see the module), or None when the
    installed game ships no blood decal at all."""
    if not stock_names:
        return None
    if name in stock_names:
        return name
    fam, n = _family(name)
    by_family: dict[str, list[str]] = collections.defaultdict(list)
    for s in stock_names:
        by_family[_family(s)[0]].append(s)
    pick = by_family.get(fam)
    if not pick:
        small = any(t in fam for t in ("small", "fine", "drop"))
        want = "blood_splatter_fine" if small else ("blood_pool" if "pool" in fam else "blood_splatter")
        pick = by_family.get(want) or by_family.get("blood_splatter") or sorted(stock_names)
    pick = sorted(pick)
    return pick[(max(n, 1) - 1) % len(pick)]


def stock_gore_blood(stock) -> dict | None:
    """The blood of the stock goreGraphs, the form most of them share: ``{"splatters": <damageSplatterDecals
    block>, "pool_decal": <the pool's decalParms item[0] block>, "size_variance": <the pool's sizeVariance>,
    "graphs": <how many goreGraphs were read>, "sharing": <how many share the splatters>}``; None when the installed
    game holds no goreGraph."""
    splats: collections.Counter = collections.Counter()
    pools: collections.Counter = collections.Counter()
    nodes: dict[str, Node] = {}
    graphs = 0
    seen = set()
    for row in getattr(stock, "rows", None) or ():
        # the demons' own graphs (ai/...): the player's, the corpses' and the gore chunks' are other bodies
        if row.type.lower() != "goregraph" or row.name in seen or not row.name.startswith("ai/"):
            continue
        seen.add(row.name)
        try:
            root = parse(stock.read(row.path or row.name).decode("latin-1"))
        except Exception:       # noqa: BLE001 - an unreadable stock decl is left out of the census
            continue
        obj = root.find("edit", "object")
        if obj is None:
            continue
        graphs += 1
        s = obj.find("damageSplatterDecals")
        if s is not None:
            key = write(Node("", children=[s]))
            splats[key] += 1
            nodes.setdefault(key, s)
        p = obj.find("bloodPools", "item[0]")
        d = p.find("decalParms", "item[0]") if p is not None else None
        if d is not None:
            key = write(Node("", children=[d])) + "|" + (p.scalar("sizeVariance") or "")
            pools[key] += 1
            nodes.setdefault(key, (d, p.scalar("sizeVariance")))
    if not splats or not pools:
        return None
    sk, sn = splats.most_common(1)[0]
    pk, _pn = pools.most_common(1)[0]
    decal, variance = nodes[pk]
    return {"splatters": nodes[sk], "pool_decal": decal, "size_variance": variance, "graphs": graphs,
            "sharing": sn}
