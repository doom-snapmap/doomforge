"""Wwise event-name hash = FNV-1 32-bit over the lowercased ASCII name.

DIRECT-verified: the <Event Id="..." Name="..."> ids in DOOM 2016's
soundbanksinfo.xml equal fnv1_32(name.lower()) for 15/15 sampled pairs. The same
value is what the engine stores as idSoundShader.wwiseID (idlib.h offset 172), so
a `sound` decl named N resolves to the Wwise event whose id == fnv1_32(N.lower()).
"""

FNV_OFFSET = 2166136261
FNV_PRIME = 16777619


def fnv1_32(name):
    """FNV-1 (multiply THEN xor), 32-bit, over lowercased bytes -> the Wwise id."""
    h = FNV_OFFSET
    for b in name.lower().encode("utf-8"):
        h = (h * FNV_PRIME) & 0xFFFFFFFF
        h ^= b
    return h
