"""Readers of DOOM Eternal's files: archives, resources, stream databases, Oodle, decl text, geometry, audio."""

from .resources import (
    EMBEDDED_DEPENDENCY,
    RESOURCE_DEPENDENCY,
    ResourceArchiveError,
    ResourceArchive,
    ResourceArchiveIdentity,
    ResourceClosure,
    ResourceDependency,
    ResourceEdge,
    ResourceEntry,
    ResourceIndex,
    read_resource_body,
)
from .oodle import (
    OODLE_KRAKEN_COMPRESSION,
    OodleError,
    OodleKrakenDecoder,
    OodleLibraryIdentity,
)
from .streamdb import (
    LocatedStreamChunk,
    StreamDbEntry,
    StreamDbError,
    StreamDbIndex,
    locate_stream_chunk,
    read_stream_chunk,
)
from .geometry import (
    GeometrySourceError,
    ResolvedGeometry,
    StreamDbIdentity,
    StreamDbSource,
    resolve_lod0_geometry,
)

__all__ = [
    "EMBEDDED_DEPENDENCY",
    "RESOURCE_DEPENDENCY",
    "ResourceArchiveError",
    "ResourceArchive",
    "ResourceArchiveIdentity",
    "ResourceClosure",
    "ResourceDependency",
    "ResourceEdge",
    "ResourceEntry",
    "ResourceIndex",
    "read_resource_body",
    "OODLE_KRAKEN_COMPRESSION",
    "OodleError",
    "OodleKrakenDecoder",
    "OodleLibraryIdentity",
    "LocatedStreamChunk",
    "StreamDbEntry",
    "StreamDbError",
    "StreamDbIndex",
    "locate_stream_chunk",
    "read_stream_chunk",
    "GeometrySourceError",
    "ResolvedGeometry",
    "StreamDbIdentity",
    "StreamDbSource",
    "resolve_lod0_geometry",
]
