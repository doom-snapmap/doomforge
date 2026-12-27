"""Write the DOOM 2016 movement graph from indexed subgraphs and links."""

from collections import defaultdict

from mounts.sdk.core.decl.decltext import Node, fmt, quote, unquote
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.units import metres_to_units


def _objects(parent, key):
    table = parent.get(key)
    return [item.get("object") for item in table.children if item.key.startswith("item[")] if table else []


def _typed(name, *fields):
    return block("object", kv("className", quote(name)), block("object", *fields))


def _position(node):
    return block("position", *(kv(axis, node.scalar("position", axis, default="0")) for axis in ("x", "y")))


def movement_graph(edit: Node) -> Node:
    outgoing = defaultdict(list)
    for link in _objects(edit, "links"):
        name = unquote(link.scalar("startNode"))
        details = _typed("idDeclAIMovementLink", kv("name", link.scalar("name")),
                         kv("enabled", link.scalar("enabled", default="true")),
                         kv("rejectReason", link.scalar("rejectReason")))
        outgoing[name].append(block(name, block("link", details, kv("startNode", link.scalar("startNode")),
                                                kv("endNode", link.scalar("endNode")))))

    subgraphs = block("subGraphs")
    for source in _objects(edit, "subGraphs"):
        distance = source.scalar("maxWalkStateDist")
        settings = _typed("idDeclAIMovementSubGraph", kv("name", source.scalar("name")), _position(source),
                          kv("subwebName", '""'), kv("walkState", source.scalar("walkState", default='"WALKSTATE_MAX"')),
                          kv("enabled", "true"), kv("checkDist", "true" if distance else "false"),
                          kv("maxWalkStateDist", fmt(metres_to_units(float(distance))) if distance else "0"))
        nodes, links = block("nodes"), block("links")
        for node in _objects(source, "nodes"):
            settings_node = _typed("idDeclAIMovementNode", kv("name", node.scalar("name")), _position(node),
                                   kv("internalOnly", "false"), kv("stateName", node.scalar("stateName", default='""')),
                                   kv("nodeFlags", node.scalar("nodeFlags")), kv("enabled", "true"))
            nodes.children.append(block("node", settings_node))
            links.children.extend(outgoing[unquote(node.scalar("name"))])
        subgraph = block("subGraph", settings, nodes)
        if links.children:
            subgraph.children.append(links)
        subgraphs.children.append(subgraph)
    return block("", block("edit", subgraphs))
