"""Bind the stock charge controller's two animation requests to the imported web."""

from copy import deepcopy
from pathlib import PurePosixPath

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.anim.decltree import block, parse_text, q, write


def stock_path(native):
    graph = native.tree("aifsmmanager/states/lostsoulcombat").find("edit", "subGraphs")
    group, = [g for g in graph.children if unquote(g.scalar("object", "object", "name")) == "lostsoul_combatcharge"]
    nodes = [n.find("object", "object") for n in group.get("nodes").children]
    if not any(unquote(n.scalar("stateType", "className")) == "idLostSoulCombat_ChargeAttackMoveV2" for n in nodes):
        raise SourceError("The Lost Soul donor has no native charge movement state.")
    anim, = [n.find("stateType", "object") for n in nodes if unquote(n.scalar("stateType", "className")) == "idShared_Animation"]
    return [unquote(anim.scalar(key)).rsplit("/", 2)[-2:] for key in ("viaNode", "destinationNode")]


def bind_web(folder, motion, host_path, routes):
    path = folder / (motion["web"] + ".decl")
    web = parse_text(path.read_text(encoding="utf-8"))
    requested, = {r["animation"] for r in routes.values()}
    via, destination = host_path
    group = web.find("subWebs").find("subWeb", destination[0])
    if not group or via[0] != destination[0] or requested.split("/")[0] != destination[0]:
        raise SourceError("The native and imported charge use different animation subwebs.")
    if all(group.find("node", state) for _, state in host_path):
        return
    # The host's entry clip also exists in the source, under a different state name.
    intro = [n.name for n in group.all("node") if any(
        PurePosixPath(a.find("name").name).stem == via[1]
        for t in n.find("blendTrees").all("tree") for a in t.find("anims").all("alias"))]
    if len(intro) != 1:
        raise SourceError(f"Cannot identify the source entry clip for the native {via[1]} charge.")
    aliases = {intro[0]: via[1], requested.split("/")[-1]: destination[1]}
    for original, alias in aliases.items():
        if alias == original:
            continue
        if group.find("node", alias):
            raise SourceError(f"Native charge animation {alias} collides with an authored state.")
        node = deepcopy(group.find("node", original))
        node.head[1] = q(alias)
        group.children.append(node)
        if not web.find("states").find("state", alias):
            web.find("states").children.append(block("state", q(alias)))
    for node in group.all("node"):
        edges = node.find("edges")
        for edge in edges.all("edge") if edges else ():
            old = edge.find("toState").name
            if old in aliases and aliases[old] != old:
                new = deepcopy(edge)
                new.find("toState").head[1] = q(aliases[old])
                edges.children.append(new)
    path.write_text(write(web), encoding="utf-8")
