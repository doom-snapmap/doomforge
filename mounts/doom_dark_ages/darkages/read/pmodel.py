"""Convert the 80-byte vertices of a v4 static particle mesh to the 2016 format."""

import struct

from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC, StaticModelError, particle_model


def cook(body):
    if len(body) < 8 or body[:4] != b"\x04LMP":
        raise StaticModelError("unknown particle mesh header")
    count, = struct.unpack_from(">I", body, 4)
    if not count or count % 4 or len(body) != 8 + 80 * count:
        raise StaticModelError("invalid v4 particle quad vertex count")
    compact = bytearray(PMODEL_MAGIC + body[4:8])
    for off in range(8, len(body), 80):
        if any(body[off+48:off+80]):
            raise StaticModelError("particle mesh uses additional v4 vertex attributes")
        compact.extend(body[off:off+48])
    return particle_model(compact)
