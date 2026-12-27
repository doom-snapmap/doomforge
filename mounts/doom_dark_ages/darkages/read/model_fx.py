"""Read finite linear model animations from an owner's logic graph."""

from functools import lru_cache
import re

from farmhash import Fingerprint64

from mounts.doom_dark_ages.darkages.read import logicfx
from mounts.doom_dark_ages.darkages.read.fxdispatch import _pin
from mounts.doom_dark_ages.darkages.read.fxflow import Unsupported, _float, _integer, _vec
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.local_paths import resolve_local_path


@lru_cache(maxsize=32)
def _native_scalar(name):
    try:
        stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    except (FileNotFoundError, RuntimeError):
        return False
    path = f"generated/decls/renderparm/{name}.decl"
    if not stock.has_path(path):
        return False
    return re.fullmatch(rb"\s*\{\s*vec\s+[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?\s*\}\s*", stock.read(path), re.I) is not None


def _owner(flow, setter):
    model, output = flow.link(setter, 2)
    if model is not None and flow.kind(model, "EntityGetRenderModel") and output == 1:
        entity, out = flow.link(model, 0)
        if entity is not None and flow.kind(entity, "EntityGetHost") and out == 0:
            return
    raise Unsupported("render animation targets another model")


def _scalar(flow, node, pin, clock, output):
    source, source_pin = flow.link(node, pin)
    if source is None:
        value = _float(_pin(flow.g.nodes[node], pin))
        return value, value
    if (not flow.kind(source, "LerpFloat") or source_pin != 3 or flow.link(source, 2) != (clock, output)
            or any(flow.link(source, i)[0] is not None for i in (0, 1))):
        raise Unsupported("render animation uses a dynamic scalar")
    return tuple(_float(_pin(flow.g.nodes[source], n)) for n in (0, 1))


def scale(flow, node, clock=None, output=None):
    _owner(flow, node)
    vector, pin = flow.link(node, 3)
    if vector is None:
        value = _vec(_pin(flow.g.nodes[node], 3), "xyz", 1.)
        return {"field": "scale", "from": value, "to": value}
    if clock is None or not flow.kind(vector, "CreateVector3") or pin != 3:
        raise Unsupported("render scale uses a dynamic vector")
    start, end = zip(*(_scalar(flow, vector, n, clock, output) for n in range(3)))
    return {"field": "scale", "from": list(start), "to": list(end)}


def animation(flow, clock, table):
    row = flow.g.nodes[clock]
    tick, value, done, duration_pin = (3, 4, 5, 2) if table else (2, 3, 4, 1)
    # The source constructors select linear easing and a 1000 ms duration.
    if (flow.obj(clock) or flow.link(clock, duration_pin)[0] is not None or flow.g.outgoing(clock, done)
            or table and (flow.link(clock, 1)[0] is not None or flow.g.refs.get(_pin(row, 1)) != ("table", "linear"))):
        raise Unsupported("render animation requires a different clock or completion action")
    ms = _integer(_pin(row, duration_pin)) if _pin(row, duration_pin) else 1000
    target = flow.g.outgoing(clock, tick)
    if len(target) != 1 or target[0][1] != 0 or ms <= 0:
        raise Unsupported("render animation requires a single finite model update")
    setter, _ = target[0]
    if flow.g.outgoing(setter, 1):
        raise Unsupported("render animation tick drives another operation")
    if flow.kind(setter, "RenderModelSetScale"):
        action = scale(flow, setter, clock, value)
    elif flow.kind(setter, "RenderModelSetRenderParm"):
        _owner(flow, setter)
        parms = logicfx._rows(flow.obj(setter), "renderParms")
        if len(parms) != 1:
            raise Unsupported("render animation writes multiple material parameters")
        name = flow.g.refs.get(logicfx._field(parms[0], "decl"))
        if (not name or name[0] != "renderParm" or
                int.from_bytes(logicfx._field(parms[0], "type"), "little") != Fingerprint64(b"LOGIC_RENDER_PARM_FLOAT") or
                not _native_scalar(name[1])):
            raise Unsupported("render animation needs a matching native material parameter")
        start, end = _scalar(flow, setter, 3, clock, value)
        action = {"field": name[1], "from": start, "to": end}
    else:
        raise Unsupported("clock tick targets another operation")
    return dict(action, milliseconds=ms, setter=str(setter))
