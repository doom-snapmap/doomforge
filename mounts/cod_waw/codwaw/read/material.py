"""Read the T4 material's named texture and constant bindings from a zone export."""
import json
from pathlib import Path, PurePosixPath


def read_material(export_roots, name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"Invalid T4 material name {name!r}")
    names = [name] if "/" in name else [name, "mc/" + name]
    for root in export_roots:
        for key in names:
            location = Path(root) / "materials" / (key + ".json")
            if location.is_file():
                data = json.loads(location.read_bytes())
                if (data.get("_game"), data.get("_type"), data.get("_version")) != ("t4", "material", 1):
                    raise ValueError(f"Unsupported material schema in {location}")
                return data
    raise FileNotFoundError(f"Missing T4 material {name}")
