"""The package: what a port is made of, as data.

    {
      "schema": "doomforge.package.v1",
      "kind": "enemy",
      "id": "<demon>",
      "name": "<Demon>",
      "description": "...",
      "source": { "game": "doom-eternal", "entity": "ai/<class>/<demon>" },
      "target": { "game": "doom-2016" },
      "facets": {
        "<facet>": { "status": "ported" | "partial" | "open", "provider": "<name>", ... }
      }
    }

A facet's other keys are its provider's own (file lists, module names, options). ``status`` is
the porter's claim; ``doomforge.core.check`` checks what it can check and reports the rest as stated.
Every refusal is a sentence that names the file and the key.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = "doomforge.package.v1"
STATUSES = ("ported", "partial", "open")
REPO = Path(__file__).resolve().parents[3]
MOUNTS_DIR = REPO / "mounts"
DEMONS = MOUNTS_DIR / "doom_eternal" / "packages" / "demons"
WEAPONS = MOUNTS_DIR / "doom_eternal" / "packages" / "weapons"
KIND_DIRS: dict[str, Path] = {
    "enemy": DEMONS,
    "weapon": WEAPONS,
}


class PackageError(Exception):
    pass


@dataclass
class Facet:
    name: str
    status: str
    provider: str | None
    data: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


@dataclass
class Package:
    path: Path
    kind: str
    id: str
    name: str
    description: str
    source: dict[str, Any]
    target: dict[str, Any]
    facets: dict[str, Facet]

    def facet(self, name: str) -> Facet | None:
        return self.facets.get(name)

    def resolve(self, relative: str) -> Path:
        """A path a facet names: ``sources:``/``cache:``/``home:`` under .local (mounts.sdk.core.paths),
        else relative to the package's folder, else legacy doomforge/<kind>/<id>/ mapped into mounts."""
        if relative.split(":", 1)[0] in ("sources", "cache", "home") and ":" in relative:
            from mounts.sdk.core import paths as P

            return P.resolve(relative, self.id)
        local = self.path.parent / relative
        if local.exists():
            return local
        # Legacy recipe strings like "mounts/doom_eternal/packages/demons/<id>/emit.json" resolve inside this package folder
        parts = relative.replace("\\", "/").split("/")
        if len(parts) >= 4 and parts[0] == "doomforge" and parts[1] in ("demons", "weapons", "worlds"):
            mapped = self.path.parent / "/".join(parts[3:])
            if mapped.exists():
                return mapped
        return REPO / relative


def _mount_package_roots(kind: str | None = None) -> list[Path]:
    """Scan every s&box-style mount under mounts/*/packages/{demons,weapons,worlds}."""
    sub_map = {"enemy": ("demons",), "weapon": ("weapons",), "world": ("worlds",)}
    subs = sub_map.get(kind, ("demons", "weapons", "worlds"))
    roots: list[Path] = []
    if MOUNTS_DIR.is_dir():
        for mdir in sorted(MOUNTS_DIR.iterdir()):
            if not mdir.is_dir() or mdir.name in ("sdk", "__pycache__") or mdir.name.startswith("."):
                continue
            for sub in subs:
                cand = mdir / "packages" / sub
                if cand.is_dir():
                    roots.append(cand)
    return roots


def _mount_pack_roots() -> list[Path]:
    roots: list[Path] = []
    if MOUNTS_DIR.is_dir():
        for mdir in sorted(MOUNTS_DIR.iterdir()):
            if not mdir.is_dir() or mdir.name in ("sdk", "__pycache__") or mdir.name.startswith("."):
                continue
            cand = mdir / "packs"
            if cand.is_dir():
                roots.append(cand)
    return roots


def _kind_dirs() -> dict[str, Path]:
    """Live package roots per kind (reads current ``DEMONS``/``WEAPONS`` so tests can monkeypatch them)."""
    return {"enemy": DEMONS, "weapon": WEAPONS}


def iter_packages(kind: str | None = None) -> list[Path]:
    """Every tracked package manifest across all mounts (and monkeypatched kind dirs)."""
    seen: set[Path] = set()
    found: list[Path] = []
    for root in [*_kind_dirs().values(), *_mount_package_roots(kind)]:
        if root.is_dir():
            for p in sorted(root.glob("*/package.json")):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)
    return found


def find(package: str | Path) -> Path:
    """A package by id across all mounts/*/packages/ or by path."""
    p = Path(package)
    if p.suffix == ".json" and p.is_file():
        return p
    checked: list[Path] = []
    for root in [*_kind_dirs().values(), *_mount_package_roots()]:
        candidate = root / str(package) / "package.json"
        if candidate.is_file():
            return candidate
        checked.append(candidate)
    locations = ", ".join(str(c) for c in checked[:6])
    raise PackageError(f"There is no package named {package} across mounts ({locations}).")


def load(package: str | Path) -> Package:
    path = find(package)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise PackageError(f"{path} is not valid JSON: {e.msg} at line {e.lineno}.") from None
    if not isinstance(raw, dict):
        raise PackageError(f"{path} must hold one JSON object.")

    def need(key: str, kind: type, where: dict = raw, label: str = "") -> Any:
        value = where.get(key)
        if not isinstance(value, kind) or (kind is str and not value):
            what = {str: "text", dict: "an object"}[kind]
            raise PackageError(f"{path}: {label}{key} must be {what}.")
        return value

    if raw.get("schema") != SCHEMA:
        raise PackageError(f"{path}: schema must be \"{SCHEMA}\", not {json.dumps(raw.get('schema'))}.")
    kind = need("kind", str)
    ident = need("id", str)
    source = need("source", dict)
    need("game", str, source, "source.")
    target = need("target", dict)
    need("game", str, target, "target.")
    facets_raw = need("facets", dict)
    facets: dict[str, Facet] = {}
    for name, body in facets_raw.items():
        if not isinstance(body, dict):
            raise PackageError(f"{path}: facets.{name} must be an object.")
        status = body.get("status")
        if status not in STATUSES:
            raise PackageError(f"{path}: facets.{name}.status must be one of {', '.join(STATUSES)}, "
                               f"not {json.dumps(status)}.")
        provider = body.get("provider")
        if provider is not None and not isinstance(provider, str):
            raise PackageError(f"{path}: facets.{name}.provider must be text.")
        data = {k: v for k, v in body.items() if k not in ("status", "provider")}
        facets[name] = Facet(name, status, provider, data)
    return Package(path, kind, ident, need("name", str), str(raw.get("description", "")), source, target, facets)


MOD_SCHEMA = "doomforge.mod.v1"


@dataclass
class ModSpec:
    """One mod made of several packages (two demons in one "Eternal Demons"
    mod): one salt, one copy of the script library, and one virtual-texture board per package, so
    a published map that uses one demon carries that demon's board and not the others'."""
    path: Path
    id: str
    name: str
    packages: list[Package]
    salt: str | None = None
    root_package: str | None = None

    @property
    def source_game(self) -> str:
        games = {member.source["game"] for member in self.packages}
        if len(games) != 1:
            raise PackageError(f"{self.name} mixes source games: {', '.join(sorted(games))}.")
        return next(iter(games))


def load_mod(spec: str | Path) -> ModSpec:
    p = Path(spec)
    if p.suffix == ".json" and p.is_file():
        path = p
    else:
        path = None
        checked: list[Path] = []
        for root in [*_kind_dirs().values(), *_mount_pack_roots()]:
            candidate = root / f"{spec}.mod.json"
            if candidate.is_file():
                path = candidate
                break
            checked.append(candidate)
        if path is None:
            locations = ", ".join(str(c) for c in checked)
            raise PackageError(f"There is no mod named {spec}: {locations} do not exist.")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise PackageError(f"{path} is not valid JSON: {e.msg} at line {e.lineno}.") from None
    if not isinstance(raw, dict) or raw.get("schema") != MOD_SCHEMA:
        raise PackageError(f"{path}: schema must be \"{MOD_SCHEMA}\".")
    for key in ("id", "name"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise PackageError(f"{path}: {key} must be text.")
    names = raw.get("packages")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
        raise PackageError(f"{path}: packages must be a list of package names.")
    if len(set(names)) != len(names):
        raise PackageError(f"{path}: packages names one package twice.")
    root = raw.get("root_package")
    if root is not None and (not isinstance(root, str) or not root):
        raise PackageError(f"{path}: root_package must be a package name.")
    return ModSpec(path, raw["id"], raw["name"], [load(n) for n in names], raw.get("salt"), root)


def build_target(name: str) -> ModSpec | Package | None:
    for root in [*_kind_dirs().values(), *_mount_pack_roots()]:
        if (root / f"{name}.mod.json").is_file():
            return load_mod(name)
    for root in [*_kind_dirs().values(), *_mount_package_roots()]:
        if (root / name / "package.json").is_file():
            return load(name)
    return None
