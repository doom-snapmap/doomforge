"""The draw check: every surface of the placed demon draws in every mode the product meets a map in (R-HD1).

A ported demon's head drew pitch black (owner, 2026-11-23): its material is a layered look, the product compiles it
to name a parameter image it derives itself (``snapmapplus/look/<hash>``), and no mode served that image. Every
earlier section passed, since none asks the product what it serves. This section does: the product's own
``tests/parity_test.exe`` (built by its ``tests/run-tests.ps1``) runs the emitted folder as a real mod set, placing
the demon's entityDef, in each of its seven modes (the editor, Play from it, a launch, a published map on its author's
machine and on a clean player's, and both kept in the editor), each from a fresh process state. It fails on

- ``DRAWS BLACK``: an image a served material draws with that the mode does not serve and that is not the game's own
  (a name of the mod, or one the product derives);
- ``DIVERGES``: a file the placed demon reaches that one mode serves with other bytes than the editor.

The folder is never written: the product copies it to a scratch folder first, through a junction made here. What is
tested is the checkout's serving code, as its tests build it, not the DLL installed in the game.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from mounts.sdk.core.paths import io_path, scratch


def _writable_then(fn, path, _exc):
    import stat

    os.chmod(path, stat.S_IWRITE)
    fn(path)


REBUILD = "powershell -NoProfile -ExecutionPolicy Bypass -File tests\\run-tests.ps1 -Only parity_test"


_INC_DIRS = re.compile(r'\$incDirs\s*=\s*@\(([^)]*)\)')
_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M)


def product_test_sources(product: Path, name: str) -> list[Path] | None:
    """The named test's source files and local includes, resolved the same way as the product test builder."""
    manifest = product / "tests" / "run-tests.ps1"
    try:
        text = manifest.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    row = re.search(r'@\{\s*name\s*=\s*"' + re.escape(name) + r'"\s*;[^\n]*?\bsrc\s*=\s*\'([^\']*)\'', text)
    if row is None:
        return None
    inc = _INC_DIRS.search(text)
    inc_dirs = [product / d.replace("\\", "/") for d in re.findall(r'"([^"]+)"', inc.group(1))] if inc else []
    stack = [(product / "tests" / s.replace("\\", "/")).resolve() for s in row.group(1).split()]
    if any(f.name == "modbundle.c" for f in stack):
        backend = product / "src/backend"
        stack.extend(backend / f for f in ("clip_events_rule.c", "attach_tags_rule.c", "md6_registry.c"))
    seen: dict[str, Path] = {}
    while stack:
        f = stack.pop()
        if str(f).lower() in seen or not f.is_file():
            continue
        seen[str(f).lower()] = f
        for name in _INCLUDE.findall(f.read_text(encoding="utf-8", errors="replace")):
            for base in [f.parent] + inc_dirs:
                cand = (base / name).resolve()
                if cand.is_file():
                    stack.append(cand)
                    break
    return sorted(seen.values())


def parity_sources(product: Path) -> list[Path] | None:
    return product_test_sources(product, "parity_test")


def parity_exe(product: Path | None) -> tuple[Path | None, str]:
    """The checkout's built parity run, or None and why. It must be built from a source that has the draw check
    (``DRAWS BLACK``), or an earlier build would pass a black surface; and no source it is compiled from may be newer
    than it, or the gate reports the serving code of an older commit as the checkout's (R-UC1: a lane checkout's binary
    built at an older commit than its sources showed three fixed divergences as live)."""
    if product is None:
        return None, "no product checkout: set SNAPMAP_SDK_LUA to a snapmap-plus checkout's src/sdk/lua"
    src, exe = product / "tests" / "parity_test.c", product / "tests" / "obj" / "parity_test.exe"
    if not src.is_file() or "DRAWS BLACK" not in src.read_text(encoding="utf-8", errors="replace"):
        return None, f"the product checkout {product} has no draw check in tests/parity_test.c (a build before R-HD1)"
    if not exe.is_file():
        return None, f"no parity_test.exe built in {product} (run {REBUILD} there)"
    sources = parity_sources(product)
    if sources is None:
        return None, (f"the product checkout {product} names no parity_test sources in tests/run-tests.ps1, so whether "
                      f"its parity_test.exe is current cannot be told")
    built = exe.stat().st_mtime
    newer = max(((f.stat().st_mtime, f) for f in sources), default=(0.0, None))
    if newer[0] > built:
        return None, (f"the product's parity_test.exe is older than its checkout's sources ({newer[1].relative_to(product.resolve()).as_posix()} "
                      f"changed after it was built; checkout {product} at {built_from(product)}): rebuild it with "
                      f"{REBUILD} in that checkout")
    return exe, ""


def built_from(product: Path | None) -> str:
    """The product commit a current parity_test.exe was built from: its checkout's HEAD, with a note when the sources
    it compiles (parity_sources) differ from that commit."""
    if product is None:
        return "no checkout"
    try:
        head = subprocess.run(["git", "-C", str(product), "rev-parse", "--show-toplevel", "--short=10", "HEAD"], capture_output=True,
                              text=True, timeout=30)
        lines = head.stdout.splitlines()
        if head.returncode or len(lines) != 2 or Path(lines[0]).resolve() != product.resolve():
            return "an unknown commit (not a git checkout)"
        files = [str(f) for f in (parity_sources(product) or [])]
        dirty = subprocess.run(["git", "-C", str(product), "status", "--porcelain", "-uno", "--", *files],
                               capture_output=True, text=True, timeout=60) if files else None
    except (OSError, subprocess.SubprocessError):
        return "an unknown commit (git did not answer)"
    return lines[1] + (" with local changes" if dirty is not None and dirty.stdout.strip() else "")


def placed_name(mod: Path, demon: str, salt: str) -> str | None:
    """The demon's own entityDef as a map places it (``mods/<salt>/<entityDef>``), when the folder holds it: the
    recipe's ``entity.entitydef`` (doomforge/demons/<demon>/emit.json: a demon id and its entityDef can differ), else ``ai/demon/<demon>``."""
    import json

    recipe = Path(__file__).resolve().parents[3] / "doom_eternal" / "packages" / "demons" / demon / "emit.json"
    names = [f"ai/demon/{demon}"]
    try:
        names.insert(0, json.loads(recipe.read_text(encoding="utf-8"))["entity"]["entitydef"])
    except (OSError, KeyError, TypeError, ValueError):
        pass
    for n in names:
        if (mod / "entities" / f"{n}.decl").is_file():
            return f"mods/{salt}/{n}"
    return None


def parse(text: str) -> dict:
    black = [ln.strip()[len("DRAWS BLACK: "):] for ln in text.splitlines() if ln.strip().startswith("DRAWS BLACK: ")]
    diverges = [ln.strip()[len("DIVERGES: "):] for ln in text.splitlines() if ln.strip().startswith("DIVERGES: ")]
    summary = next((ln.strip() for ln in text.splitlines() if "file(s) reached;" in ln), "")
    return {"black": black, "diverges": diverges, "summary": summary}


def run(mod: Path, demon: str, salt: str, product: Path | None, doom: Path, *,
        placed: str | None = None, timeout: int = 3600) -> dict:
    exe, why = parity_exe(product)
    if exe is None:
        return {"error": why}
    placed = placed or placed_name(mod, demon, salt)
    if placed is None:
        return {"error": f"no entityDef entities/ai/demon/{demon}.decl in {mod}"}
    work = Path(tempfile.mkdtemp(prefix="d", dir=scratch()))
    mods = work / "mods"
    try:
        import _winapi

        mods.mkdir()
        _winapi.CreateJunction(str(Path(mod).resolve()), str(mods / Path(mod).name))
        p = subprocess.run([str(exe), f"mods={mods}", f"placed={placed}", f"doom={doom}", f"out={work / 'report.txt'}"],
                           env={**os.environ, "TMP": str(work), "TEMP": str(work)},
                           capture_output=True, text=True, errors="replace", timeout=timeout)
        out = parse(p.stdout)
    finally:
        j = mods / Path(mod).name
        if j.exists():
            os.rmdir(j)          # the junction only, never what it points at
        shutil.rmtree(io_path(work), onexc=_writable_then)
    out.update({"exe": str(exe), "built_from": built_from(product), "placed": placed, "exit": p.returncode})
    if p.returncode not in (0, 1):
        out["error"] = f"parity_test exited {p.returncode}: {(p.stderr or '').strip()[-300:]}"
    return out


def text(out: dict) -> str:
    if "error" in out:
        return f"draws: could not run ({out['error']})\n"
    head = (f"draws: {len(out['black'])} surface image(s) drawn black, {len(out['diverges'])} divergence(s) over seven "
            f"modes ({out['summary']}; the serving code of {out['exe']}, built from snapmap-plus "
            f"{out.get('built_from', 'an unknown commit')}, not the installed DLL)")
    lines = [head] + [f"   DRAWS BLACK: {b}" for b in out["black"][:40]] + [f"   DIVERGES: {d}" for d in out["diverges"][:40]]
    return "\n".join(lines) + "\n"
