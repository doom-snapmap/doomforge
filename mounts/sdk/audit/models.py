"""Check static draw limits and local breakable materials before mounting."""

import mmap
import struct
from pathlib import Path

from mounts.sdk.doom2016.model import bmodel, dmodel


def audit_models(root: Path, salt: str | None = None) -> dict:
    findings = []
    models = draws = 0
    for folder in (root / "meshes", root / "assets/cooked/model"):
        for path in sorted(folder.rglob("*.bmodel")):
            models += 1
            rel = path.relative_to(root).as_posix()
            try:
                with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as body:
                    for index, (material, count) in enumerate(bmodel.draw_vertex_counts(body)):
                        draws += 1
                        if count > bmodel.MAX_SURFACE_VERTICES:
                            name = material.decode("utf-8", "replace")
                            findings.append({
                                "kind": "bmodel.vertex_limit", "file": rel, "surface": index,
                                "material": name, "vertices": count,
                                "message": (f"draw {index} ({name}) has {count} vertices. "
                                            f"Split the draw at {bmodel.MAX_SURFACE_VERTICES} vertices or fewer."),
                            })
            except (OSError, ValueError) as exc:
                findings.append({"kind": "bmodel.read", "file": rel, "message": str(exc)})
    # Breakables can be the only users of a board row. Both surface and
    # piece remap names are binary and invisible to the text reference scan.
    prefix = f"mods/{salt}/".lower() if salt else ""
    available = {path.relative_to(root / "materials").as_posix()[:-5].lower()
                 for path in (root / "materials").rglob("*.decl")}
    for folder in (root / "meshes", root / "assets/generated/discreteanimation"):
        for path in sorted(folder.rglob("*.dmodel")):
            models += 1
            rel = path.relative_to(root).as_posix()
            try:
                model = dmodel.parse(path.read_bytes())
            except (OSError, ValueError, struct.error) as exc:
                findings.append({"kind": "dmodel.read", "file": rel, "message": str(exc)})
                continue
            draws += len(model.surfaces)
            for name in sorted({item.material.lower() for item in (*model.surfaces, *model.remaps)}):
                if prefix and name.startswith(prefix) and name[len(prefix):] not in available:
                    findings.append({"kind": "dmodel.missing_material", "file": rel, "material": name,
                                     "message": f"Missing local breakable material {name}"})
    return {"ok": not findings, "models_checked": models, "draws_checked": draws, "findings": findings}
