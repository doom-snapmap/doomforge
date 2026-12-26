# Deterministic \\.\pipe\doomforge-<hash16> named-pipe client, atomic .glb exporter,
# and headless doomforge.exe CLI fallback (zero external pip dependencies).

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import subprocess
import sys
import time
import bpy

from .gltf_ext import ensure_glb_snapmap_metadata, gather_collection_metadata
from .preflight import run_preflight_audit

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x00000080
PIPE_READMODE_MESSAGE = 0x00000002

ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3
ERROR_PIPE_BUSY = 231
ERROR_MORE_DATA = 234

INVALID_HANDLE_VALUES = {None, -1, ctypes.c_void_p(-1).value, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF}

_K32 = None


def _get_kernel32():
    global _K32
    if _K32 is not None or sys.platform != "win32":
        return _K32

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    k32.GetFullPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPWSTR, ctypes.c_void_p]
    k32.GetFullPathNameW.restype = wintypes.DWORD

    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE

    k32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    k32.WaitNamedPipeW.restype = wintypes.BOOL

    k32.SetNamedPipeHandleState.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    k32.SetNamedPipeHandleState.restype = wintypes.BOOL

    k32.WriteFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    k32.WriteFile.restype = wintypes.BOOL

    k32.ReadFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    k32.ReadFile.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    _K32 = k32
    return _K32


def canonicalize_mod_dir(mod_dir: str) -> str:
    """Exact bit-for-bit Python port of `coedit_bus.c:canonicalize_mod_dir`."""
    if not mod_dir:
        return ""
    pre = mod_dir.strip(" \t").replace("/", "\\")
    if not pre:
        return ""

    k32 = _get_kernel32()
    if k32 is not None:
        buf = ctypes.create_unicode_buffer(2048)
        n = k32.GetFullPathNameW(pre, 2048, buf, None)
        if n == 0 or n >= 2048:
            full = os.path.abspath(pre)
        else:
            full = buf.value
    else:
        full = os.path.abspath(pre)

    out = []
    for ch in full:
        c = "\\" if ch == "/" else ch
        o = ord(c)
        if 65 <= o <= 90:
            c = chr(o + 32)
        if c == "\\" and len(out) >= 2 and out[-1] == "\\":
            continue
        out.append(c)

    while out and out[-1] == "\\":
        out.pop()

    return "".join(out)


def compute_coedit_pipe_name(mod_dir: str) -> str:
    """Compute canonical named pipe path `\\\\.\\pipe\\doomforge-<16-lowercase-hex>`.

    Matches `df_coedit_pipe_name` in `src/core/ipc/coedit_bus.c` across slash, casing,
    relative `..`, and trailing-separator variants.
    """
    canon = canonicalize_mod_dir(mod_dir)
    if not canon:
        return ""
    hex16 = hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]
    return "\\\\.\\pipe\\doomforge-" + hex16


def pipe_send_request(mod_dir: str, request_obj: dict, timeout_ms: int = 400):
    """Send a JSON request over `\\\\.\\pipe\\doomforge-<hash16>` to a running Doomforge bus.

    Returns `(connected: bool, response_dict_or_none, elapsed_ms: float)`.
    Returns `(False, None, elapsed_ms)` immediately (< 1 ms) when no IDE server is listening.
    """
    t0 = time.perf_counter()
    pipe_path = compute_coedit_pipe_name(mod_dir)
    k32 = _get_kernel32()
    if not pipe_path or k32 is None:
        return False, None, (time.perf_counter() - t0) * 1000.0

    deadline = t0 + (max(timeout_ms, 25) / 1000.0)
    h_pipe = None

    while True:
        ctypes.set_last_error(0)
        handle = k32.CreateFileW(
            pipe_path,
            GENERIC_READ | GENERIC_WRITE,
            0,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        if handle not in INVALID_HANDLE_VALUES:
            h_pipe = handle
            break

        err = ctypes.get_last_error()
        if err != ERROR_PIPE_BUSY:
            return False, None, (time.perf_counter() - t0) * 1000.0

        now = time.perf_counter()
        if now >= deadline:
            return False, None, (now - t0) * 1000.0

        rem_ms = int(min(25.0, max(1.0, (deadline - now) * 1000.0)))
        ctypes.set_last_error(0)
        if not k32.WaitNamedPipeW(pipe_path, rem_ms):
            werr = ctypes.get_last_error()
            if werr in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
                return False, None, (time.perf_counter() - t0) * 1000.0
            if time.perf_counter() >= deadline:
                return False, None, (time.perf_counter() - t0) * 1000.0
            time.sleep(0.001)

    try:
        mode = wintypes.DWORD(PIPE_READMODE_MESSAGE)
        if not k32.SetNamedPipeHandleState(h_pipe, ctypes.byref(mode), None, None):
            return False, None, (time.perf_counter() - t0) * 1000.0

        payload = json.dumps(request_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        written = wintypes.DWORD(0)
        if not k32.WriteFile(h_pipe, payload, len(payload), ctypes.byref(written), None):
            return False, None, (time.perf_counter() - t0) * 1000.0
        if int(written.value) != len(payload):
            return False, None, (time.perf_counter() - t0) * 1000.0

        chunks = []
        rx_buf = ctypes.create_string_buffer(16384)
        while True:
            got = wintypes.DWORD(0)
            ctypes.set_last_error(0)
            ok = k32.ReadFile(h_pipe, rx_buf, 16384, ctypes.byref(got), None)
            rerr = 0 if ok else ctypes.get_last_error()
            if got.value > 0:
                chunks.append(rx_buf.raw[:got.value])
            if ok:
                break
            if rerr == ERROR_MORE_DATA:
                continue
            return False, None, (time.perf_counter() - t0) * 1000.0

        raw_resp = b"".join(chunks).decode("utf-8", errors="replace")
        parsed = json.loads(raw_resp) if raw_resp else {"ok": False}
        return True, parsed, (time.perf_counter() - t0) * 1000.0
    finally:
        k32.CloseHandle(h_pipe)


def _supported_gltf_export_kwargs(**desired):
    """Filter `bpy.ops.export_scene.gltf` keyword arguments to properties supported by active Blender."""
    try:
        props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
    except Exception:
        return desired
    return {k: v for k, v in desired.items() if k in props}


def export_collection_glb(filepath: str, context=None, root_collection=None) -> dict:
    """Export active scene/collection atomically to `filepath` (.glb) with `SNAPMAP_studio_metadata`.

    Writes first to `<stem>.tmp_<pid>.glb` (ignored by Doomforge's `ReadDirectoryChangesW`
    scratch filter) so readers never observe a half-written binary, stamps/verifies
    `SNAPMAP_studio_metadata`, and returns `(tmp_path, sha256_hex, size_bytes, metadata)`.
    """
    scene = getattr(context, "scene", None) if context is not None else getattr(bpy.context, "scene", None)
    if root_collection is None and context is not None:
        root_collection = getattr(context, "collection", None)

    out_dir = os.path.dirname(os.path.abspath(filepath))
    os.makedirs(out_dir, exist_ok=True)

    base_name = os.path.basename(filepath)
    if base_name.lower().endswith(".glb"):
        base_stem = base_name[:-4]
    else:
        base_stem = base_name
    tmp_path = os.path.join(out_dir, f"{base_stem}.tmp_{os.getpid()}.glb")

    if getattr(bpy.context, "active_object", None) is not None:
        try:
            if bpy.context.active_object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass

    kwargs = _supported_gltf_export_kwargs(
        filepath=tmp_path,
        check_existing=False,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_skins=True,
        export_all_influences=False,
        export_morph=True,
        export_morph_normal=True,
        export_animations=True,
        export_extras=True,
        gltf_export_id="io_snapmap_studio",
    )
    res = bpy.ops.export_scene.gltf(**kwargs)
    if "FINISHED" not in res or not os.path.isfile(tmp_path):
        raise RuntimeError(f"bpy.ops.export_scene.gltf failed for {tmp_path}: {res}")

    metadata = gather_collection_metadata(scene=scene, root_collection=root_collection)
    ensure_glb_snapmap_metadata(tmp_path, metadata)

    with open(tmp_path, "rb") as fh:
        glb_bytes = fh.read()
    sha64 = hashlib.sha256(glb_bytes).hexdigest()

    return {
        "tmp_path": tmp_path,
        "target_path": os.path.abspath(filepath),
        "sha256": sha64,
        "bytes": len(glb_bytes),
        "metadata": metadata,
    }


def _discover_doomforge_exe(explicit_path: str = "", mod_dir: str = "") -> str:
    candidates = []
    if explicit_path:
        candidates.append(explicit_path)
    env_exe = os.environ.get("DOOMFORGE_EXE", "")
    if env_exe:
        candidates.append(env_exe)

    # Relative to packaged integrations/blender/io_snapmap_studio or build/
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.extend([
        os.path.abspath(os.path.join(here, "..", "..", "..", "doomforge.exe")),
        os.path.abspath(os.path.join(here, "..", "..", "..", "build", "doomforge.exe")),
    ])
    if mod_dir:
        candidates.append(os.path.join(mod_dir, "doomforge.exe"))

    for cand in candidates:
        if cand and os.path.isfile(cand):
            return os.path.abspath(cand)
    return ""


def live_sync_to_doomforge(
    context=None,
    root_collection=None,
    mod_dir: str = "",
    asset_slug: str = "",
    asset_role: str = "",
    doomforge_exe: str = "",
    as_proposal: bool = False,
    push_to_doom: bool = False,
    run_preflight: bool = True,
) -> dict:
    """Export `.glb` atomically and live-sync over `\\\\.\\pipe\\doomforge-<hash16>` (< 500 ms).

    Falls back seamlessly to headless `doomforge.exe cook` subprocess when no IDE pipe server is running.
    """
    t_total_start = time.perf_counter()
    scene = getattr(context, "scene", None) if context is not None else getattr(bpy.context, "scene", None)
    if root_collection is None and context is not None:
        root_collection = getattr(context, "collection", None)
    if root_collection is None and scene is not None:
        root_collection = scene.collection

    scn_sm = getattr(scene, "snapmap", None) if scene is not None else None
    col_sm = getattr(root_collection, "snapmap", None) if root_collection is not None else None

    eff_mod_dir = (mod_dir or (getattr(scn_sm, "mod_dir", "") if scn_sm else "")).strip()
    if eff_mod_dir:
        eff_mod_dir = bpy.path.abspath(eff_mod_dir)
    if not eff_mod_dir or not os.path.isdir(eff_mod_dir):
        raise ValueError(f"Mod directory does not exist: '{eff_mod_dir}'")

    eff_role = (asset_role or (getattr(col_sm, "asset_role", "ACTOR_MD6") if col_sm else "ACTOR_MD6")).strip()
    eff_slug = (asset_slug or (getattr(col_sm, "asset_slug", "") if col_sm else "")).strip().replace("\\", "/").strip("/")
    if not eff_slug:
        eff_slug = (root_collection.name if root_collection is not None else "asset").lower().replace(" ", "_")

    if scn_sm is not None:
        if not doomforge_exe:
            doomforge_exe = getattr(scn_sm, "doomforge_exe", "")
        if not as_proposal:
            as_proposal = bool(getattr(scn_sm, "sync_as_proposal", False))
        if not push_to_doom:
            push_to_doom = bool(getattr(scn_sm, "push_to_running_doom", False))

    if run_preflight:
        report = run_preflight_audit(context=context, root_collection=root_collection)
        if not report.ok:
            return {
                "ok": False,
                "stage": "preflight",
                "preflight": report.to_dict(),
                "elapsed_ms": (time.perf_counter() - t_total_start) * 1000.0,
            }
    else:
        report = None

    is_room = (eff_role == "ROOM_MODULE")
    source_subdir = ".studio/sources/rooms" if is_room else ".studio/sources/models"
    rel_glb_path = f"{source_subdir}/{eff_slug}.glb"
    abs_glb_path = os.path.join(eff_mod_dir, *rel_glb_path.split("/"))

    recipe_ext = "module.json" if is_room else "model.json"
    rel_recipe_path = f".studio/recipes/{eff_slug}.{recipe_ext}"
    abs_recipe_path = os.path.join(eff_mod_dir, *rel_recipe_path.split("/"))

    exported = export_collection_glb(abs_glb_path, context=context, root_collection=root_collection)
    tmp_path = exported["tmp_path"]
    sha64 = exported["sha256"]
    metadata = exported["metadata"]
    metadata["asset_role"] = eff_role
    metadata["asset_slug"] = eff_slug

    recipe_text = json.dumps(
        {
            "schema": 1,
            "slug": eff_slug,
            "role": eff_role,
            "source": rel_glb_path,
            "source_sha256": sha64,
            "metadata": metadata,
        },
        indent=2,
        ensure_ascii=True,
    ) + "\n"

    domain = "world" if is_room else "model"
    pipe_path = compute_coedit_pipe_name(eff_mod_dir)

    # 1. Notify running Doomforge co-edit pipe server BEFORE os.replace so expected SHA-256
    #    is pre-registered in ReadDirectoryChangesW expect_ring with zero self-echo.
    connected, notify_resp, pipe_ms = pipe_send_request(
        eff_mod_dir,
        {
            "cmd": "notify_cook",
            "domain": domain,
            "rel_path": rel_glb_path,
            "sha256": sha64,
        },
        timeout_ms=400,
    )

    os.replace(tmp_path, abs_glb_path)

    transport = "offline"
    recipe_resp = None
    cli_result = None

    if connected and isinstance(notify_resp, dict) and notify_resp.get("ok"):
        transport = "pipe"
        if as_proposal:
            _c2, recipe_resp, p2_ms = pipe_send_request(
                eff_mod_dir,
                {
                    "cmd": "propose_change",
                    "rel_path": rel_recipe_path,
                    "content": recipe_text,
                    "author_agent": "io_snapmap_studio",
                    "rationale": f"Blender live sync for {eff_slug} ({eff_role})",
                },
                timeout_ms=400,
            )
        else:
            _c2, recipe_resp, p2_ms = pipe_send_request(
                eff_mod_dir,
                {
                    "cmd": "patch_write",
                    "rel_path": rel_recipe_path,
                    "content": recipe_text,
                    "actor": "io_snapmap_studio",
                },
                timeout_ms=400,
            )
        pipe_ms += p2_ms
    else:
        # Seamless offline fallback: write recipe directly and invoke headless doomforge.exe cook if present
        os.makedirs(os.path.dirname(abs_recipe_path), exist_ok=True)
        with open(abs_recipe_path, "wb") as rfh:
            rfh.write(recipe_text.encode("utf-8"))

        exe_path = _discover_doomforge_exe(doomforge_exe, eff_mod_dir)
        if exe_path:
            transport = "cli"
            scale_arg = str(metadata.get("doom_units_scale", 1.0))
            if is_room:
                out_mod_dir = os.path.join(eff_mod_dir, "map-modules", *eff_slug.split("/"))
                cmd = [
                    exe_path, "cook", "world",
                    "--input", abs_glb_path,
                    "--out-dir", out_mod_dir,
                    "--name", os.path.basename(eff_slug),
                    "--snap-portals",
                    "--json",
                ]
            elif eff_role in ("ACTOR_MD6", "WEAPON_1P3P", "PLAYER_SKIN"):
                out_mesh = os.path.join(eff_mod_dir, "meshes", f"{eff_slug}.bmd6model")
                out_skl = os.path.join(eff_mod_dir, "meshes", f"{eff_slug}.bmd6skl")
                cmd = [
                    exe_path, "cook", "model",
                    "--kind", "md6",
                    "--input", abs_glb_path,
                    "--output", out_mesh,
                    "--skeleton", out_skl,
                    "--scale", scale_arg,
                    "--json",
                ]
            else:
                kind_str = "dmodel" if eff_role == "BREAKABLE_PROP" else "bmodel"
                ext_str = ".dmodel" if eff_role == "BREAKABLE_PROP" else ".bmodel"
                out_mesh = os.path.join(eff_mod_dir, "meshes", f"{eff_slug}{ext_str}")
                cmd = [
                    exe_path, "cook", "model",
                    "--kind", kind_str,
                    "--input", abs_glb_path,
                    "--output", out_mesh,
                    "--scale", scale_arg,
                    "--json",
                ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
            cli_result = {
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip(),
                "stderr": proc.stderr.strip(),
            }
            if push_to_doom and proc.returncode == 0:
                subprocess.run(
                    [exe_path, "reload-live", eff_mod_dir, "--json"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )

    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    if scn_sm is not None:
        scn_sm.last_sync_transport = transport
        scn_sm.last_sync_ms = float(pipe_ms if transport == "pipe" else total_ms)
        scn_sm.last_sync_status = f"OK ({transport}, {scn_sm.last_sync_ms:.1f} ms)"

    ok_flag = True
    if transport == "cli" and cli_result is not None and cli_result["returncode"] != 0:
        ok_flag = False

    return {
        "ok": ok_flag,
        "transport": transport,
        "pipe_path": pipe_path,
        "pipe_roundtrip_ms": round(pipe_ms, 3),
        "total_elapsed_ms": round(total_ms, 3),
        "glb_path": abs_glb_path,
        "rel_glb_path": rel_glb_path,
        "rel_recipe_path": rel_recipe_path,
        "sha256": sha64,
        "bytes": exported["bytes"],
        "notify_response": notify_resp,
        "recipe_response": recipe_resp,
        "cli_result": cli_result,
        "preflight": report.to_dict() if report is not None else None,
    }
