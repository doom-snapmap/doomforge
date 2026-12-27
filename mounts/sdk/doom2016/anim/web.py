"""Target animation-web conventions shared by source adapters."""

from .decltree import Node, leaf, unq


def declare_tag_scalars(r: Node) -> list[str]:
    """Declare in the web's ``scalars`` every tag a blend tree selects by (its
    ``tagGroup`` rows and each clip's ``tags``), at 0, as every stock web does
    (Baron: ``bleedout 0``, ``notinjured 0``, ``src_melee 0`` ...).  An
    undeclared tag is read every frame as an "uninitialized blend variable"
    (TL4 live: 1,105 lines for each of the seven death tags); the engine sets
    only the tags it chooses.  Returns the names added."""
    sc = r.find("scalars")
    if sc is None:
        return []
    have = {c.key for c in sc.children}
    seen: list[str] = []
    for sw in r.find("subWebs").all("subWeb"):
        for n in sw.all("node"):
            bt = n.find("blendTrees")
            for t in (bt.all("tree") if bt else []):
                for g in t.all("tagGroup"):
                    for c in g.children:
                        if c.key == "tag" and len(c.head) > 1:
                            seen.append(unq(c.head[1]))
                anims = t.find("anims")
                for a in (anims.all("alias") if anims else []):
                    for c in a.children:
                        if c.key == "tags":
                            seen.extend(c.head[1:])
    added = []
    for name in seen:
        if name not in have:
            have.add(name)
            added.append(name)
            sc.children.append(leaf(name, "0"))
    return added
