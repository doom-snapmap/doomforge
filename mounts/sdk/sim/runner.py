"""Python runner for the Tier 1 Headless Engine-Parity Simulator."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import time

from mounts.sdk.core import paths
from mounts.sdk.local_paths import lua_env

REPO = Path(__file__).resolve().parents[3]
MOCK_LUA = Path(__file__).resolve().parent / "mock_world.lua"


@dataclass(frozen=True)
class SimReport:
    ok: bool
    elapsed_s: float
    payload: dict
    stdout: str
    stderr: str


def _extra_lua_dirs() -> list[Path]:
    return [
        REPO / "doomforge/darkages/lua",
        REPO / "doomforge/eternal/lua",
    ]


def _run(args: list[str], timeout_s: float = 20.0, *, include_repo_lua: bool = True,
         sdk: Path | None = None) -> SimReport:
    host = paths.lua_host()
    if not host.is_file():
        raise FileNotFoundError(f"Lua host not found at {host}")
    env = lua_env()
    sdk_dir = sdk or env.get("SNAPMAP_SDK_LUA")
    if not sdk_dir or not Path(sdk_dir).is_dir():
        raise FileNotFoundError("SNAPMAP_SDK_LUA directory not found (check .re-discipline/local-paths.md)")
    cmd = [str(host), str(MOCK_LUA), "--sdk", str(sdk_dir)]
    if include_repo_lua:
        for d in _extra_lua_dirs():
            if d.is_dir():
                cmd.extend(["--extra", str(d)])
    cmd.extend(args)
    t0 = time.perf_counter()
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    elapsed = round(time.perf_counter() - t0, 3)
    payload = {}
    for line in res.stdout.splitlines():
        if line.startswith("SIM_RESULT "):
            payload = json.loads(line[len("SIM_RESULT "):])
            break
    ok = res.returncode == 0 and bool(payload.get("ok"))
    return SimReport(ok=ok, elapsed_s=elapsed, payload=payload, stdout=res.stdout, stderr=res.stderr)


def run_sdk_sim(timeout_s: float = 20.0, *, sdk: Path | None = None) -> SimReport:
    """Run the shared Enemy SDK contract suite headlessly (<0.5s)."""
    return _run(["--mode", "sdk"], timeout_s=timeout_s, sdk=sdk)


def mod_entry_scripts(mod_folder: str | Path) -> list[Path]:
    sdir = Path(mod_folder).resolve() / "scripts"
    if not sdir.is_dir():
        return []
    # Match sh_mb_script_request. Libraries load only through require().
    return sorted(p for subdir in ("", "huds", "crosshairs")
                  for p in (sdir / subdir).glob("*.lua") if p.is_file())


_DECL = re.compile(r'\b(class|inherit|fxDecl)\s*=\s*"([^"]+)"')


def ai_declarations(mod_folder: str | Path) -> dict[str, str]:
    """Resolve local actor inheritance, excluding non-AI attachments, FX and corpses."""
    edir = paths.io_path(Path(mod_folder).resolve()) / "entities"
    rows = {}
    for path in sorted(edir.rglob("*.decl")) if edir.is_dir() else ():
        name = path.relative_to(edir).as_posix()[:-5]
        rows[name] = dict(_DECL.findall(path.read_text(encoding="utf-8", errors="replace")))
    result = {}
    for name in rows:
        seen, current, fx = set(), name, ""
        while current in rows and current not in seen:
            seen.add(current)
            row = rows[current]
            fx = fx or row.get("fxDecl", "")
            base = row.get("inherit", "")
            if "class" in row:
                ai = row["class"] == "idAI2"
            elif base.startswith("entities/"):
                current = base[9:]
                continue
            else:
                ai = (base or current).startswith("ai/") and "/attachments/" not in base
            if ai:
                result[name] = fx
            break
    return result


def ai_entity_defs(mod_folder: str | Path) -> list[str]:
    return list(ai_declarations(mod_folder))


def run_mod_sim(mod_folder: str | Path, entity_def: str | None = None, timeout_s: float = 30.0,
                *, sdk: Path | None = None) -> SimReport:
    """Run SDK contract + full emitted mod headless behavioral parity (<2s). A mod whose folder carries an AI entity
    fails when its scripts bind no enemy; one that carries none passes on its scripts loading with no error."""
    # Lua joins module paths with forward slashes, which Windows extended paths reject.
    root = paths.resolved_path(mod_folder)
    args = ["--mode", "mod", "--mod", str(root)]
    meta_path = root / "mod.json"
    from mounts.sdk.doom2016.modfolder.module_sources import has_sources, materialized, read_plan, read_sources
    if meta_path.exists() and (has_sources(root) or ((root / "map-modules").is_dir() and
                                                    root.with_name(root.name + ".emit.json").is_file())):
        try:
            plan = read_plan(root, read_sources(root))
            args.extend(["--mode", "world"])
            for key, room in plan["modules"].items():
                if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
                    raise ValueError("Invalid room name")
                path = f"map-modules/{key}.decl"
                row = room["files"][path]
                body = root / path
                if row["mode"] == "derived" and not materialized(root, key, room):
                    if not re.fullmatch("[0-9a-f]{64}", row["sha256"]):
                        raise ValueError("Invalid module body digest")
                    body = paths.shared_cache() / "module-derivatives" / row["sha256"]
                bounds = ",".join(map(str, room["stats"]["bounds"]))
                args.extend(["--room", key, bounds, str(body)])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return SimReport(False, 0, {"mod": {"error": str(exc)}}, "", str(exc))
    for name in ai_entity_defs(root):
        args.extend(["--ai", name])
    for entry in mod_entry_scripts(root):
        args.extend(["--entry", str(entry)])
    if entity_def:
        args.extend(["--def", entity_def])
    return _run(args, timeout_s=timeout_s, include_repo_lua=False, sdk=sdk)
