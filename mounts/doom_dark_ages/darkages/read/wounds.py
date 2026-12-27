"""Read the named cut bounds in mounted v19 binary gore containers."""

import math
import struct


def cut_bounds(catalog, name, mesh):
    asset = catalog.find("binaryGoreContainer", name)
    if not asset:
        return {}
    if asset.entry.resource_version != 19:
        raise ValueError(f"Unsupported binary gore container for {name}")
    data = catalog.body(asset)
    pos = 0
    def read(fmt):
        nonlocal pos
        out = struct.unpack_from("<" + fmt, data, pos)
        pos += struct.calcsize("<" + fmt)
        return out
    def string():
        nonlocal pos
        size, = read("I")
        if not size or pos + size > len(data):
            raise ValueError("Invalid binary gore container string")
        text = data[pos:pos + size].decode("utf-8")
        pos += size
        return text
    source = string()
    if source != mesh:
        raise ValueError(f"Gore container for {source} does not match {mesh}")
    lods, count = read("II")
    result = {}
    for _ in range(count):
        wound = string()
        *sphere, masked = read("4fI")
        if masked or wound in result or not all(map(math.isfinite, sphere)) or sphere[3] < 0:
            raise ValueError(f"Unsupported wound mask or invalid cut bound on {name}/{wound}")
        result[wound] = sphere
    if pos != len(data):
        raise ValueError(f"Trailing bytes in gore container {name}")
    return result
