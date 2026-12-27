"""Mount typed T4 exports in patch order for the weapon converter."""

import hashlib
import json
from pathlib import Path

from mounts.cod_waw.codwaw.read.fastfile import unlink, unlinker
from mounts.sdk.core import cachefs, paths


def _stamp(path):
    stat = path.stat()
    return [path.name, stat.st_size, stat.st_mtime_ns]


def zone_exports(install: Path, zones: tuple[Path, ...]) -> list[Path]:
    asset_types = ("xmodel", "xanim", "material", "loadedsound", "sound", "fx")
    inputs = [_stamp(unlinker()), *(_stamp(p) for p in sorted((install / "main").glob("*.iwd")))]
    roots = []
    for index, zone in enumerate(zones):
        inputs.append(_stamp(zone))
        key = hashlib.sha256(json.dumps([asset_types, inputs]).encode()).hexdigest()[:20]
        root = paths.cache("codwaw") / "zones" / zone.stem / key
        if not (root / "export.json").is_file():
            with cachefs.build_directory(root, "export.json") as stage:
                unlink(install, zone, stage, asset_types=asset_types, load=zones[:index])
                (stage / "export.json").write_text(json.dumps(inputs), encoding="utf-8")
        roots.append(root)
    return roots[::-1]
