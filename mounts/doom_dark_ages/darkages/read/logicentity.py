"""Read animation-notified projectile launches from actor logicEntity graphs."""

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.brain import _items
from mounts.doom_dark_ages.darkages.read import fxdispatch, logicfx
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit


def _string_cases(node):
    obj = logicfx._field(node, "model", "object")
    for case in logicfx._rows(obj, "cases"):
        if fxdispatch._number(case, "value", "className") != fxdispatch._identity("idLogicVariableModelString"):
            continue
        text = fxdispatch._string(logicfx._field(case, "value", "object", "value"))
        pin = ((fxdispatch._number(case, "id") << 2) | 3) & 0xffffffff
        yield text, pin


def _launch(graph, name, node):
    row = graph.nodes[node]
    ref = graph.refs.get(fxdispatch._pin(row, 7))
    if not ref or ref[0] != "projectile":
        raise SourceError(f"logicEntity {name} ProjectileLaunch node {node} has no projectile reference.")
    tag_links = graph.incoming(node, 3)
    if len(tag_links) != 1:
        raise SourceError(f"logicEntity {name} ProjectileLaunch node {node} has no unique tag source.")
    tags = graph.tags(*tag_links[0])
    if len(tags) != 1:
        raise SourceError(f"logicEntity {name} ProjectileLaunch node {node} resolved {len(tags)} tags.")
    return {"graph": name, "node": str(node), "tag": tags[0], "projectile": ref[1]}


def wall_barrages(catalog, actor_chain):
    """Read wall-projectile barrage logicEntity overrides from entityDef.logicEntityList."""
    entries = _items(actor_edit(catalog, actor_chain).get("logicEntityList"))
    barrages = {}
    for entry in entries:
        name = unquote(entry.scalar("decl"))
        if not name or name == "NULL":
            continue
        props_key = name.replace("/", "_")
        props = entry.get(props_key)
        if not props:
            continue
        proj_a = unquote(props.scalar("Projectile_A", default='""'))
        proj_b = unquote(props.scalar("Projectile_B", default='""'))
        if not proj_a and not proj_b:
            continue
        proj_a_final = unquote(props.scalar("Projectile_A_Final", default='""')) or proj_a
        proj_b_final = unquote(props.scalar("Projectile_B_Final", default='""')) or proj_b
        offset = props.get("Height_Offset")
        height_offset = {axis: float(offset.scalar(axis, default="0")) for axis in "xyz"} if offset else {"x": 0.0, "y": 0.0, "z": 0.0}
        barrages["OnWallAttackStart"] = {
            "decl": name,
            "initial_delay_ms": float(props.scalar("Initial_Delay", default="0")),
            "fire_rate_ms": float(props.scalar("Fire_Rate", default="1500")),
            "lateral_distance": float(props.scalar("Lateral_Distance", default="0")),
            "height_offset": height_offset,
            "projectile_a": proj_a,
            "projectile_b": proj_b,
            "projectile_a_final": proj_a_final,
            "projectile_b_final": proj_b_final,
            "shots": int(float(props.scalar("Num_Shots", default="4"))),
            "end_event": "OnWallAttackEnd",
            "done_key": "ElectricWallEnd",
        }
    return barrages


def notify_projectiles(catalog, actor_chain):
    """Map ae_notifyLogic string keys to projectile launches wired in entityDef.logicEntityList."""
    entries = _items(actor_edit(catalog, actor_chain).get("logicEntityList"))
    launches = {}
    for entry in entries:
        name = unquote(entry.scalar("decl"))
        if not name or name == "NULL":
            continue
        if catalog.find("logicEntity", name) is None:
            raise SourceError(f"Missing logicEntity {name} on {actor_chain[0]}.")
        graph = fxdispatch.Graph.read(catalog, name, kind="logicEntity")
        for receiver in graph.receivers(*fxdispatch.NOTIFY):
            for switch, pin in graph.outgoing(receiver, 5):
                if pin != 1 or graph.kind(switch) != fxdispatch._class("Switch"):
                    continue
                if not any(src == receiver for src, _ in graph.incoming(switch, 2)):
                    continue
                for notify, out_pin in _string_cases(graph.nodes[switch]):
                    for target, dst_pin in graph.outgoing(switch, out_pin):
                        if dst_pin == 0 and graph.kind(target) == fxdispatch._class("ProjectileLaunch"):
                            launches.setdefault(notify, []).append(_launch(graph, name, target))
    return launches
