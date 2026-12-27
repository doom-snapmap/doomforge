"""Where Doomforge reads and writes outside its source tree (doomforge/ARCHITECTURE.md, "Generated output").

Generated files live under ``.local/doomforge`` in the main research checkout:

    sources/<demon>/   the extracted Eternal closure: inventory.json and objects/ (game bytes; never tracked)
    cache/<demon>/     salt-independent intermediates and run folders (disposable)
    cache/_shared/     intermediates every demon shares (the 2016 key corpus, decl caches)
    mods/<demon>/      the emitted mod folder, with <demon>.emit.json and <demon>.gore-expected.json beside it
    tools/             built helper programs (the Lua host)

A recipe or package names a location in this tree with a prefix instead of a path: ``sources:<rel>`` and
``cache:<rel>`` resolve under the demon's folders, ``home:<rel>`` under the root; anything else is a path relative
to the repository. Nothing here names a campaign folder.
"""

from __future__ import annotations

import os
import re
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# the object stores an inventory written before .local/doomforge names, relative to the repository
_LEGACY_STORE = "doomforge/.workspace/full-sources/"
_LEGACY_ASSETS = re.compile(r"doomforge/mods/_cache/([a-z0-9_]+)_assets/")
_LEGACY_CONVERTED = re.compile(r"doomforge/mods/([a-z0-9_]+)_full/")
_extraction = ContextVar("doomforge_extraction", default=None)


def primary_home() -> Path:
    env = os.environ.get("DOOMFORGE_HOME")
    if env:
        return Path(env)
    return REPO / ".local"


def home() -> Path:
    return primary_home()


def io_path(value: Path) -> Path:
    """Use Windows' extended path syntax for trees containing long cooked asset names."""
    if os.name != "nt":
        return value
    path = str(value.absolute())
    if path.startswith("\\\\?\\"):
        return value
    if path.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + path[2:])
    return Path("\\\\?\\" + path)


def resolved_path(value: Path | str) -> Path:
    """Use one spelling for the same file when comparing paths or naming locks."""
    path = str(Path(value).resolve())
    if os.name == "nt" and path.startswith("\\\\?\\"):
        path = "\\\\" + path[8:] if path.startswith("\\\\?\\UNC\\") else path[4:]
    return Path(path)


def output_path(value: Path | str) -> Path:
    """Resolve a generated output beneath the main checkout's Doomforge home."""
    root = resolved_path(home())
    path = Path(value)
    target = resolved_path(path)
    if not path.is_absolute() and not target.is_relative_to(root):
        target = resolved_path(root / path)
    if target == root or not target.is_relative_to(root):
        raise ValueError(f"Choose an output inside {root}: {value}")
    return target


def output_arg(value: str) -> Path:
    from argparse import ArgumentTypeError

    try:
        return output_path(value)
    except ValueError as exc:
        raise ArgumentTypeError(str(exc)) from exc


def _named(area: str, name: str) -> Path:
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError(f"Expected a package name, got {name!r}")
    return output_path(home() / area / name)


def recorded_file(value: Path | str) -> Path:
    """Read a recorded pre-relocation file from the machine's primary research home."""
    path = Path(value)
    profile = os.environ.get("LOCALAPPDATA")
    if profile:
        old = Path(profile) / "doomforge"
        normal = Path(os.path.normpath(path))
        if normal.is_relative_to(old):
            return primary_home() / normal.relative_to(old)
    return path


def sources(demon: str) -> Path:
    return _source_file(_named("sources", demon))


@contextmanager
def extracting(final: Path, staging: Path):
    """Read the new generation privately while recording the permanent names in its inventories."""
    token = _extraction.set((final, staging))
    try:
        yield
    finally:
        _extraction.reset(token)


def _source_file(path: Path) -> Path:
    location = _extraction.get()
    if location and path.is_relative_to(location[0]):
        return location[1] / path.relative_to(location[0])
    return path


def inventory(demon: str) -> Path:
    return sources(demon) / "inventory.json"


def objects(demon: str) -> Path:
    return sources(demon) / "objects"


def cache(demon: str) -> Path:
    return _named("cache", demon)


def shared_cache() -> Path:
    return cache("_shared")


def mods(demon: str) -> Path:
    return _named("mods", demon)


def tools() -> Path:
    return output_path(home() / "tools")


def scratch() -> Path:
    """Parent of disposable directories used by converters and their offline checks."""
    folder = output_path(home() / "t")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@contextmanager
def work_directory():
    """Remove disposable builds even when a Windows asset exceeds the legacy path limit."""
    with tempfile.TemporaryDirectory(dir=io_path(scratch())) as work:
        yield resolved_path(work)


def lua_host() -> Path:
    """The Lua 5.4 host the brain tests and the audit run (``doomforge/tools/luahost/build.ps1`` builds it)."""
    return tools() / "lua" / "lua54.exe"


def resolve(value: str, demon: str | None = None) -> Path:
    """A location a recipe names: ``sources:``, ``cache:`` (the demon's), ``home:``, else repository-relative."""
    for prefix, root in (("sources:", sources), ("cache:", cache)):
        if value.startswith(prefix):
            if not demon:
                raise ValueError(f"{value!r} names a demon's folder but no demon was given")
            return root(demon) / value[len(prefix):]
    if value.startswith("home:"):
        return _source_file(home() / value[len("home:"):])
    return REPO / value


def object_file(rel: str) -> Path:
    """The file an inventory row's ``object`` names. Inventories name their store relative to the repository
    (``doomforge/.workspace/full-sources/<demon>/objects/<sha256>``); the stores now live in
    ``.local/doomforge/sources/<demon>/objects``."""
    rel = rel.replace("\\", "/")
    if rel.startswith(_LEGACY_STORE):
        demon, _, rest = rel[len(_LEGACY_STORE):].partition("/")
        return sources(demon) / rest
    a = _LEGACY_ASSETS.match(rel)
    if a:        # the old per-demon Eternal asset cache
        return cache(a.group(1)) / "eternal_assets" / rel[a.end():]
    m = _LEGACY_CONVERTED.match(rel)
    if m:        # full_convert's 2016 skeletons and clips, written beside the inventory
        return sources(m.group(1)) / "converted" / rel[m.end():]
    if rel.startswith("sources:"):
        demon, _, rest = rel[len("sources:"):].partition("/")
        return sources(demon) / rest
    if rel.startswith("home:"):
        return _source_file(home() / rel[len("home:"):])
    return REPO / rel


def object_name(path: Path) -> str:
    """How a store under ``.local/doomforge`` names one of its files in a row: ``home:<path below the root>``."""
    path = resolved_path(path)
    location = _extraction.get()
    if location and path.is_relative_to(location[1]):
        path = location[0] / path.relative_to(location[1])
    return "home:" + path.relative_to(resolved_path(home())).as_posix()
