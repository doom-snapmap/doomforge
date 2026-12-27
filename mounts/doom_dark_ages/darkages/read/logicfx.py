"""Read event listeners, connections and typed asset pins in v4 logic FX graphs."""

from collections import defaultdict
from dataclasses import dataclass
import struct

from farmhash import Fingerprint64
from mounts.doom_dark_ages.darkages.read.decls import decl_hash


def _members(data):
    off = 0
    while off < len(data):
        indexed = data[off]
        fmt = "<HBI" if indexed else "<QBI"
        header = 1 + struct.calcsize(fmt)
        if indexed not in (0, 1) or off + header > len(data):
            raise ValueError("Invalid logic declaration member")
        key, leaf, size = struct.unpack_from(fmt, data, off + 1)
        off += header
        if leaf > 1 or off + size > len(data):
            raise ValueError("Truncated logic declaration member")
        yield indexed, key, data[off:off + size]
        off += size


def _field(data, *path):
    for name in path:
        key = Fingerprint64(name.encode())
        data = next((b for i, k, b in _members(data) if not i and k == key), b"")
    return data


def _rows(data, name):
    table = _field(data, name)
    count = int.from_bytes(_field(table, "num"), "little")
    rows = {k: b for i, k, b in _members(table) if i}
    if set(rows) != set(range(count)):
        raise ValueError(f"Invalid indexed logic declaration field {name}")
    return [rows[i] for i in range(count)]


def _edit(catalog, asset):
    data = catalog.body(asset)
    if (asset.entry.resource_version != 4 or len(data) < 22 or data[0] != 0
            or int.from_bytes(data[1:5], "little") != len(data) - 5
            or data[13:18] != bytes((1, 0, 0, 0, 0)) or int.from_bytes(data[18:22], "little") != len(data) - 22):
        raise ValueError(f"Invalid version 4 logic graph {asset.entry.name}")
    return _field(data[22:], "edit")


def library(catalog, name):
    result = {}
    for event in _rows(_edit(catalog, catalog.find("logicLibrary", name)), "events"):
        text = _field(event, "name")
        if len(text) < 5 or int.from_bytes(text[:4], "little") != len(text) - 5 or text[-1]:
            raise ValueError(f"Invalid logic event name in {name}")
        result[int.from_bytes(_field(event, "id"), "little")] = text[4:-1].decode()
    return result


@dataclass
class Listener:
    nodes: dict
    edges: dict
    events: dict
    source_assets: set

    def reaches(self, event):
        seen, pending = set(), list(self.events.get(event, ()))
        while pending:
            i = pending.pop()
            if i not in seen:
                seen.add(i)
                pending.extend(self.edges.get(i, ()))
        return sorted({ref for i in seen for ref in self.nodes[i]})


def listener(catalog, name):
    asset = catalog.find("logicFX", name)
    if asset is None:
        raise ValueError(f"Missing logic FX graph {name}")
    references = {(d.asset_type, d.name) for d in asset.archive.dependencies_for(asset.entry)}
    by_hash = {decl_hash(*ref).to_bytes(8, "little"): ref for ref in references}
    graph = _field(_edit(catalog, asset), "mainGraph", "object")
    nodes, events, edges = {}, defaultdict(list), defaultdict(list)
    for row in _rows(graph, "nodes"):
        i = _field(row, "id")
        if not i or i in nodes:
            raise ValueError(f"Duplicate or absent logic node in {name}")
        nodes[i] = set()
        event = _field(row, "model", "object", "event")
        key = by_hash.get(_field(event, "decl", "value"))
        if key and key[0] == "logicLibrary":
            events[(key[1], int.from_bytes(_field(event, "id"), "little"))].append(i)
        for pin in _rows(row, "pins"):
            ref = by_hash.get(_field(pin, "variableModel", "object", "value"))
            if ref:
                nodes[i].add(ref)
    for link in _rows(graph, "links"):
        a, b = _field(link, "fromNodeId"), _field(link, "toNodeId")
        if a not in nodes or b not in nodes:
            raise ValueError(f"Dangling link in {name}")
        edges[a].append(b)
    return Listener(nodes, dict(edges), dict(events), references)
