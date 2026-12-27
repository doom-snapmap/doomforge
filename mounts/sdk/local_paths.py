"""local_paths -- resolve one named machine path from env, .local/local-paths.md,
or an optional sibling research checkout's .re-discipline/local-paths.md."""
from __future__ import annotations

import os
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def _parse_map_file(pf: Path, key: str) -> str | None:
    if not pf.is_file():
        return None
    vals: dict[str, str] = {}
    with pf.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s.startswith("$") and "=" in s:
                k, v = s.split("=", 1)
                vals[k.strip()] = v.strip().strip('"')
    return vals.get(key)


def _candidate_maps(start: str | None = None) -> list[Path]:
    cands: list[Path] = [
        _REPO / ".local" / "local-paths.md",
        _REPO / ".re-discipline" / "local-paths.md",
        _REPO.parent / "snaphak-re" / ".re-discipline" / "local-paths.md",
    ]
    if start:
        d = Path(start).resolve()
        for parent in (d, *d.parents):
            cands.append(parent / ".local" / "local-paths.md")
            cands.append(parent / ".re-discipline" / "local-paths.md")
    return cands


def resolve_local_path(name: str, start: str | None = None) -> str:
    """Resolve one named machine path from env vars or local-paths.md."""
    env_name = name.lstrip("$")
    value = os.environ.get(env_name)
    if value:
        return value
    key = "$" + env_name
    for pf in _candidate_maps(start):
        found = _parse_map_file(pf, key)
        if found:
            return found
    raise RuntimeError(
        f"cannot resolve {env_name}: set the environment variable or "
        f"${env_name} in .local/local-paths.md"
    )


def sdk_lua() -> Path | None:
    """Resolve the configured SDK override, vendored submodule SDK, or sibling checkout."""
    cands: list[str] = []
    if os.environ.get("SNAPMAP_SDK_LUA"):
        cands.append(os.environ["SNAPMAP_SDK_LUA"])
    if os.environ.get("SNAPHAK_PRODUCT_ROOT"):
        cands.append(os.path.join(os.environ["SNAPHAK_PRODUCT_ROOT"], "src", "sdk", "lua"))
    cands.append(str(_REPO / "third_party" / "snapmap-plus" / "src" / "sdk" / "lua"))
    try:
        cands.append(resolve_local_path("SNAPMAP_SDK_LUA"))
    except RuntimeError:
        pass
    try:
        cands.append(os.path.join(resolve_local_path("SNAPHAK_PRODUCT_ROOT"), "src", "sdk", "lua"))
    except RuntimeError:
        pass
    for c in cands:
        if c and (Path(c) / "enemy.lua").is_file():
            return Path(c)
    return None


def lua_env() -> dict[str, str]:
    """Run Doomforge's Lua tools against the same SDK as its Python checks."""
    env = dict(os.environ)
    found = sdk_lua()
    if found is None:
        env.pop("SNAPMAP_SDK_LUA", None)
    else:
        env["SNAPMAP_SDK_LUA"] = str(found)
    return env
