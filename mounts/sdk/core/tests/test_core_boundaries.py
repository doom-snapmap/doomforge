"""Architecture boundary ratchets for s&box-style Game Mounts.

1. Zero demon/weapon ids in general SDK/mount code (excluding idTech class names).
2. Strict mount isolation:
   - mounts/sdk/core imports neither mounts/sdk/doom2016 nor any mount adapter.
   - mounts/sdk/doom2016 imports only mounts/sdk/core.
   - No mount imports another mount or any packages/ directory.
3. World IDs remain pure data in packages/worlds/.
"""

import ast
import json
import re
from pathlib import Path

from mounts.sdk.core.sources import ADAPTERS

MOUNTS = Path(__file__).resolve().parents[4]
SDK = MOUNTS / "sdk"
FROZEN = Path(__file__).with_name("boundaries.json")

MOUNT_DIRS = sorted(
    p for p in MOUNTS.iterdir()
    if p.is_dir() and p.name not in ("sdk", "__pycache__") and not p.name.startswith(".")
)

DEMONS = sorted(p.parent.name for m in MOUNT_DIRS for p in (m / "packages" / "demons").glob("*/package.json"))
WEAPONS = sorted(p.parent.name for m in MOUNT_DIRS for p in (m / "packages" / "weapons").glob("*/package.json"))
PORTED_IDS = sorted(set(DEMONS) | set(WEAPONS))
WORD = re.compile("|".join(re.escape(d) for d in PORTED_IDS), re.IGNORECASE) if PORTED_IDS else None

# Map each adapter folder to (root_path, logical_name, banned_prefixes)
ETERNAL_CLASS = re.compile(r"\bid[A-Z][A-Za-z0-9]*_[A-Za-z0-9_]+")

ADAPTER_MAP = {
    "stock2016": MOUNTS / "doom2016" / "stock2016",
    "eternal": MOUNTS / "doom_eternal" / "eternal",
    "darkages": MOUNTS / "doom_dark_ages" / "darkages",
    "doom3": MOUNTS / "doom3" / "doom3",
    "codwaw": MOUNTS / "cod_waw" / "codwaw",
}


def _code_parts() -> list[tuple[str, Path]]:
    parts = [("core", SDK / "core"), ("doom2016", SDK / "doom2016")]
    for name, path in sorted(ADAPTER_MAP.items()):
        if path.is_dir():
            parts.append((name, path))
    return parts


def _files(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in (".py", ".lua") and "tests" not in p.relative_to(root).parts:
            yield p


def demon_names() -> dict:
    if WORD is None:
        return {}
    out = {}
    for _name, root in _code_parts():
        for p in _files(root):
            n = len(WORD.findall(ETERNAL_CLASS.sub("", p.read_text(encoding="utf-8", errors="replace"))))
            if n:
                out[p.relative_to(MOUNTS).as_posix()] = n
    return out


def crossings() -> dict:
    out = {}
    mount_prefixes = {
        "stock2016": "mounts.doom2016",
        "eternal": "mounts.doom_eternal",
        "darkages": "mounts.doom_dark_ages",
        "doom3": "mounts.doom3",
        "codwaw": "mounts.cod_waw",
    }
    for part, root in _code_parts():
        banned = [p_pref for k, p_pref in mount_prefixes.items() if k != part]
        if part == "core":
            banned.append("mounts.sdk.doom2016")
        for p in _files(root):
            if p.suffix != ".py":
                continue
            hits = set()
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module]
                for n in names:
                    if ".packages." in n:
                        hits.add(n)
                    for b in banned:
                        if n == b or n.startswith(b + "."):
                            hits.add(".".join(n.split(".")[:3]))
            if hits:
                out[p.relative_to(MOUNTS).as_posix()] = sorted(hits)
    return out


def test_world_ids_are_data():
    names = {p.parent.name for m in MOUNT_DIRS for p in (m / "packages" / "worlds").glob("*/package.json")}
    for _part, root in _code_parts():
        for path in _files(root):
            if path.suffix != ".py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            forbidden = {"map-modules/" + name for name in names}
            if "world" in path.parts or path.stem.startswith("world"):
                forbidden.update(names)
            assert not forbidden.intersection(literals), f"world id in {path}"


def test_demon_names_in_general_code_only_go_down():
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))["demon_names"] if FROZEN.is_file() else {}
    now = demon_names()
    grew = {f: (frozen.get(f, 0), n) for f, n in now.items() if n > frozen.get(f, 0)}
    assert not grew, f"demon names added to general code (file: frozen, now): {grew}"


def test_the_import_rule_breaks_only_where_it_did():
    frozen = {f: set(v) for f, v in json.loads(FROZEN.read_text(encoding="utf-8"))["crossings"].items()} if FROZEN.is_file() else {}
    now = {f: set(v) for f, v in crossings().items()}
    new = {f: sorted(v - frozen.get(f, set())) for f, v in now.items() if v - frozen.get(f, set())}
    assert not new, f"mount boundary violation: {new}"
