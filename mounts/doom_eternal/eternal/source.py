"""The DOOM Eternal source-game adapter (doomforge.core.sources): finds the install and reads its decls, and says
which classes of a brain graph the Eternal behaviour library (doomforge/eternal/lua/eternal_classes.lua) lacks."""

from __future__ import annotations

import json
import re
from pathlib import Path

from mounts.sdk.core.sources import SourceError, SourceGame, TARGETS, known, source  # noqa: F401 - the adapter's callers

LUA = Path(__file__).resolve().parent / "lua"
_IMPLEMENTED = re.compile(r"^\s+([CSN])\.([A-Za-z_0-9]+)\s*=", re.M)
_ROLES = {"states": "S", "transitions": "C", "conditions": "C", "snippets": "N"}


def implemented_classes(lua: Path = LUA / "eternal_classes.lua") -> dict[str, set[str]]:
    out: dict[str, set[str]] = {"C": set(), "S": set(), "N": set()}
    for letter, name in _IMPLEMENTED.findall(lua.read_text(encoding="utf-8")):
        out[letter].add(name)
    return out


def package_modules(folder: Path, lua_dir: Path = LUA) -> list[Path]:
    """Shared Lua extensions this package actually includes in its brain."""
    recipe = folder / "brain.json"
    if not recipe.is_file():
        return []
    return [lua_dir / name for name in json.loads(recipe.read_text(encoding="utf-8")).get("library", [])
            if re.fullmatch(r"\w+\.lua", name) and (lua_dir / name).is_file()
            and not (folder / "lua" / name).is_file()]


def actor_preset(brain, graph, read):
    """Read a shared graph's active preset from its bound behavior and parents."""
    from mounts.sdk.core.decl.decltext import parse, unquote
    from mounts.sdk.core.decl.inherit import resolved

    if not graph or not graph.get("behavior"):
        return None
    module = graph["behavior"]
    source = next((row for row in brain["sources"] if row["output"] == module), None)
    if not source:
        raise SourceError(f"Unknown graph behavior {module}")

    def tree(t, name):
        text = read(t, name)
        return parse(text.replace("\r", "")) if text else None

    for path in source["candidates"]:
        kind, _, name = path.removesuffix(".decl").partition("/")
        node = resolved(tree, kind, name)
        if node is not None:
            preset = unquote(node.scalar("edit", "aiFSMManagerDeclLayersConfig") or "")
            if preset:
                return preset
            raise SourceError(f"No FSM layer preset for {path}")
    raise SourceError(f"No source behavior for {module}")


def brain_gap(fsm_text: str, decl_name: str = "", *, spec: Path | None = None,
              layer_config: str | None = None) -> dict[str, list[str]]:
    """The classes a converted Eternal FSM names that eternal_classes.lua does not implement, by
    role (states, transitions, conditions, snippets)."""
    from mounts.doom_eternal.eternal.rules.brain import fsm_lua
    _lua, report = fsm_lua.convert(fsm_text, decl_name=decl_name, layer_config=layer_config)
    have = implemented_classes()
    # Only scan optional shared modules included by this package's script recipe.
    if spec is not None:
        for module in package_modules(spec.parent.parent):
            for key, classes in implemented_classes(module).items():
                have[key].update(classes)
    gap: dict[str, list[str]] = {}
    for role, letter in _ROLES.items():
        names = report["vocabulary"].get(role, [])
        missing = [n for n in names if n not in have[letter] and ("idAICondition_" + n) not in have[letter]]
        if missing:
            gap[role] = missing
    return gap


class DoomEternal(SourceGame):
    id = "doom-eternal"
    title = "DOOM Eternal"

    def __init__(self) -> None:
        self._install = None
        self._by_path: dict[str, object] = {}

    def locate(self) -> Path:
        from mounts.sdk.local_paths import resolve_local_path
        try:
            return Path(resolve_local_path("ETERNAL_INSTALL"))
        except Exception as e:                       # the local-paths file names the cause
            raise SourceError(f"The DOOM Eternal install was not found: {e}") from None

    def _open(self):
        if self._install is None:
            from mounts.doom_eternal.eternal.read.archives import EternalInstall
            self._install = EternalInstall(str(self.locate()))
            for (_type, _name), key in self._install.decls.items():
                path = key[1]
                if path.startswith("generated/decls/"):
                    self._by_path[path[len("generated/decls/"):].lower()] = key
        return self._install

    def decls(self, pattern: str) -> list[str]:
        self._open()
        return sorted(p for p in self._by_path if pattern.lower() in p)

    def read_decl(self, path: str) -> str:
        inst = self._open()
        key = self._by_path.get(path.lower())
        copy = inst.best(key) if key is not None else None
        if copy is None:
            raise SourceError(f"DOOM Eternal has no decl {path}.")
        return inst.read(copy).decode("utf-8", errors="replace")

    def brain_gap(self, text: str, decl_name: str = "", *, spec=None) -> dict[str, list[str]]:
        preset = None
        if spec is not None and (recipe := spec.parent.parent / "brain.json").is_file():
            brain = json.loads(recipe.read_text(encoding="utf-8"))
            graph = next((s for s in brain.get("sources", []) if s.get("mode") == "fsm"
                          and any(Path(p).stem == decl_name for p in s["candidates"])), None)

            def read(t, name):
                path = f"{t}/{name}.decl"
                return self.read_decl(path) if path.lower() in self._by_path else None

            preset = actor_preset(brain, graph, read)
        return brain_gap(text, decl_name, spec=spec, layer_config=preset)

    def extract(self, pkg, args) -> int:
        from mounts.doom_eternal.eternal.extract import run
        return run(pkg.id, args)


SOURCE = DoomEternal()


def require_supported_package(name: str, command: str) -> None:
    """Check a registered package or pack before running an Eternal-only stage."""
    from mounts.sdk.core import package

    members = None
    for root in package.KIND_DIRS.values():
        if (root / f"{name}.mod.json").is_file():
            members = package.load_mod(name).packages
            break
        if (root / name / "package.json").is_file():
            members = [package.load(name)]
            break
    if members is None:
        return  # A standalone Eternal emit recipe can supply its own name.
    for member in members:
        game = member.source["game"]
        if game != SOURCE.id:
            raise ValueError(f"Doomforge has no {command} stage for {game}. Use extract to inspect {member.name}.")
