"""The look proof: a converted mod's look materials against the product's own compile of the old keys.

    python -m doomforge.doom2016.graphics.prove_looks <before_mod> <after_mod> <look_cli.exe> [--report FILE]

``before_mod`` is an emit written with the old keys (the layered program's vectors, the particle program's four
vectors), ``after_mod`` the same emit written as looks. For every material decl whose bytes differ, the product's
compiler CLI (``tests\\look_cli.exe <in.decl> <out_dir>``, built in the product by tests/run-tests.ps1) compiles the NEW
file (a look) and the OLD file (the product rewrites old keys itself), and the two compiled outputs are compared: the
same program, the same keys, the same values (a key's floats exactly; a derived image texel by texel, decoded from
RGBA16F, which must be identical because both go through the same mapping). The comparison table is written to
``--report`` (default: the PG1 work folder's ``looks-proof.md``). Exit status 0 when every material is identical.

What the CLI writes into its output folder is read this way: the compiled material is the ``.decl`` file (or the one
text file) there, its lines ``key<TAB>value``; a key whose value names a file the CLI wrote beside it (by path or by
file name) is a derived image, a cooked ``bimage`` (the product's tga container) whose first mip is compared; every
other file the CLI wrote is compared by its file name. An image is decoded when it is RGBA16F (format 2), else its
bytes are compared.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from mounts.sdk.core import paths

PROGRAM_KEYS = ("ambientprogram", "stageprogram")


# ------------------------------------------------------------------------------------------------ the mods
def material_decls(mod: Path) -> dict[str, Path]:
    """material name as the engine names it (relative path under generated/decls/material/, forward slashes, no
    suffix) -> decl file of an emitted mod folder in either layout (the author's, or the engine's assets/)."""
    from mounts.sdk.doom2016.modfolder.authoring import EngineView
    view = EngineView(Path(mod))
    root = "generated/decls/material/"
    return {r[len(root):-5]: view.path(r) for r in sorted(view.requests()) if r.startswith(root) and r.endswith(".decl")}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def differing(before: Path, after: Path) -> tuple[list[str], list[str], list[str]]:
    """(materials in both whose bytes differ, only in before, only in after)."""
    a, b = material_decls(before), material_decls(after)
    both = sorted(n for n in a if n in b and _sha(a[n]) != _sha(b[n]))
    return both, sorted(set(a) - set(b)), sorted(set(b) - set(a))


# ------------------------------------------------------------------------------------------------ the compile
def compile_one(cli: str, decl: Path, work: Path, tag: str) -> Path:
    """Run the CLI on a copy of ``decl`` (same file name for both sides, so a derived image is named alike) and
    return its output folder."""
    src = work / tag / "in"
    out = work / tag / "out"
    src.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    copy = src / decl.name
    shutil.copyfile(decl, copy)
    done = subprocess.run([cli, str(copy), str(out)], capture_output=True, text=True, timeout=300)
    if done.returncode != 0:
        raise RuntimeError("%s failed (%d) on %s: %s" % (cli, done.returncode, decl, (done.stderr or done.stdout).strip()[:400]))
    return out


def read_compiled(out: Path) -> tuple[dict[str, str], dict[str, bytes]]:
    """(the compiled material's keys, every other file the CLI wrote by file name)."""
    files = {p.name: p for p in sorted(out.rglob("*")) if p.is_file()}
    decls = [n for n in files if n.lower().endswith(".decl")]
    if not decls:
        decls = [n for n, p in files.items() if _is_text(p)]
    if len(decls) != 1:
        raise RuntimeError("expected one compiled material in %s, found %s" % (out, decls or "none"))
    keys = {}
    for line in files[decls[0]].read_text(encoding="utf-8", errors="replace").splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            keys.setdefault(k.strip(), v.strip())
    return keys, {n: p.read_bytes() for n, p in files.items() if n != decls[0]}


def _is_text(path: Path) -> bool:
    try:
        path.read_bytes()[:4096].decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _floats(value: str):
    m = re.fullmatch(r"\{([^}]*)\}", value.strip())
    if not m:
        return None
    try:
        return [float(x) for x in m.group(1).split(",")]
    except ValueError:
        return None


def decode_image(data: bytes):
    """The texels of a cooked bimage's first mip: an (h, w, 4) float array when it is RGBA16F, else the raw bytes."""
    from mounts.sdk.doom2016.image import bimage as B

    try:
        image = B.parse(data)
    except B.BimageError:
        return data
    mip = image.mips[0]
    if image.fmt == 2 and len(mip.data) == mip.width * mip.height * 8:
        return np.frombuffer(mip.data, "<f2").reshape(mip.height, mip.width, 4).astype(np.float32)
    return bytes(mip.data)


def _image_file(value: str, files: dict) -> str | None:
    """The file the CLI wrote for a key value that names an image (a material path such as ``mods/x/ml/a.tga``; the CLI
    names a registered image by its ``generated/image/<name>.bimage`` path with ``/`` replaced by ``_``), or None."""
    v = value.strip().strip('"').replace("\\", "/")
    if not v or v.startswith("{"):
        return None
    stem = re.sub(r"\.(tga|bimage)$", "", v, flags=re.I).replace("/", "_").lower()
    for name in files:
        low = re.sub(r"\.(tga|bimage)$", "", name, flags=re.I).lower()
        if low == stem or low == "generated_image_" + stem or low.endswith("_" + stem):
            return name
    return None


def _same_image(a: bytes, b: bytes) -> bool:
    x, y = decode_image(a), decode_image(b)
    if isinstance(x, bytes) or isinstance(y, bytes):
        return isinstance(x, bytes) and isinstance(y, bytes) and x == y
    return x.shape == y.shape and bool(np.array_equal(x.view(np.uint32), y.view(np.uint32)))


def _unread(keys: dict) -> dict[str, tuple]:
    """Components of a compiled particle material its mode does not read (the old keys carried them, a look has no
    field for them): the emissive mask colour of an unlit stage (``particleuberparms2`` xyz) and the second gradient
    colour of a stage that is not an explosion (``particleuberparms3`` xyz). Compared on the others only."""
    u1 = _floats(keys.get("particleuberparms1", ""))
    if not u1 or len(u1) < 3 or "stageprogram" not in keys:
        return {}
    mode = int(u1[2]) % 16 if u1[2] >= 8 else int(u1[2])
    out = {}
    if mode == 0:
        out["particleuberparms2"] = (0, 1, 2)
    if mode != 4:
        out["particleuberparms3"] = (0, 1, 2)
    return out


def compare(old_keys, old_files, new_keys, new_files) -> list[str]:
    """The differences between the two compiled outputs, one sentence each (none: identical)."""
    diffs = []
    ignore = _unread(old_keys)
    for k in PROGRAM_KEYS:
        if old_keys.get(k) != new_keys.get(k):
            diffs.append("program %s: %s vs %s" % (k, old_keys.get(k), new_keys.get(k)))
    for k in sorted(set(old_keys) | set(new_keys)):
        if k in PROGRAM_KEYS:
            continue
        o, n = old_keys.get(k), new_keys.get(k)
        o, n = (o if o is None else o.strip('"')), (n if n is None else n.strip('"'))     # the engine reads both alike
        if o is None or n is None:
            diffs.append("key %s only in the %s" % (k, "old" if n is None else "new"))
            continue
        fo, fn = _floats(o), _floats(n)
        if fo is not None and fn is not None:
            if k in ignore:
                fo = [x for i, x in enumerate(fo) if i not in ignore[k]]
                fn = [x for i, x in enumerate(fn) if i not in ignore[k]]
            if fo != fn:
                diffs.append("key %s: %s vs %s" % (k, o, n))
            continue
        io, in_ = _image_file(o, old_files), _image_file(n, new_files)
        if io and in_:
            if not _same_image(old_files[io], new_files[in_]):
                diffs.append("key %s: the derived image differs" % k)
        elif o != n:
            diffs.append("key %s: %s vs %s" % (k, o, n))
    for name in sorted(set(old_files) | set(new_files)):
        if name in old_files and name in new_files and not _same_image(old_files[name], new_files[name]):
            diffs.append("file %s differs" % name)
        elif (name in old_files) != (name in new_files):
            # a file only one side wrote: named by a key (compared above by that key) is not a difference of its own
            if name not in (_image_file(v, old_files) for v in old_keys.values()) and                     name not in (_image_file(v, new_files) for v in new_keys.values()):
                diffs.append("file %s only in the %s" % (name, "old" if name not in new_files else "new"))
    return diffs


# ------------------------------------------------------------------------------------------------ the proof
def prove(before: Path, after: Path, cli: str, work: Path | None = None) -> list[dict]:
    if work is None:
        with tempfile.TemporaryDirectory(prefix="looks-proof-", dir=paths.scratch()) as workdir:
            return prove(before, after, cli, Path(workdir))
    both, only_before, only_after = differing(Path(before), Path(after))
    a, b = material_decls(before), material_decls(after)
    rows = []
    for name in both:
        row = {"material": name, "look": "", "diffs": [], "error": ""}
        text = b[name].read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^look\s+(\w+)", text, re.M)
        row["look"] = m.group(1) if m else "(not a look)"
        try:
            tag = hashlib.sha1(name.encode()).hexdigest()[:12]
            old_out = compile_one(cli, a[name], work, tag + "-old")
            new_out = compile_one(cli, b[name], work, tag + "-new")
            ok, of = read_compiled(old_out)
            nk, nf = read_compiled(new_out)
            row["program"] = nk.get("ambientprogram") or nk.get("stageprogram") or "-"
            row["keys"] = len(set(ok) | set(nk))
            row["diffs"] = compare(ok, of, nk, nf)
        except Exception as exc:        # noqa: BLE001 - one material's failure is its row, the rest still run
            row["error"] = str(exc)
        rows.append(row)
    rows.append({"only_before": only_before, "only_after": only_after})
    return rows


def table(rows: list[dict], before: Path, after: Path) -> str:
    res = [r for r in rows if "material" in r]
    extra = next((r for r in rows if "only_before" in r), {"only_before": [], "only_after": []})
    bad = [r for r in res if r["diffs"] or r["error"]]
    out = ["# Look proof", "", "before: `%s`  " % before, "after: `%s`  " % after, "",
           "%d materials differ between the two emits; %d compile identically (same program, keys and values, derived "
           "images texel for texel), %d do not." % (len(res), len(res) - len(bad), len(bad)), "",
           "| material | look | program | keys | result |", "|---|---|---|---|---|"]
    for r in res:
        result = "error: " + r["error"] if r["error"] else ("identical" if not r["diffs"] else "%d difference(s)" % len(r["diffs"]))
        out.append("| %s | %s | %s | %s | %s |" % (r["material"], r["look"], r.get("program", ""), r.get("keys", ""), result))
    for r in bad:
        out += ["", "## " + r["material"], ""] + ["- " + d for d in (r["diffs"] or [r["error"]])]
    if extra["only_before"] or extra["only_after"]:
        out += ["", "Materials in one emit only: before %s; after %s." % (extra["only_before"] or "none", extra["only_after"] or "none")]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("before_mod", type=Path)
    ap.add_argument("after_mod", type=Path)
    ap.add_argument("look_cli", help="the product's tests\\look_cli.exe")
    ap.add_argument("--report", type=output_arg, default=paths.home() / "bench/looks-proof.md")
    ap.add_argument("--work", type=output_arg, help="a folder for the CLI's outputs (default: a temporary one)")
    args = ap.parse_args(argv)
    rows = prove(args.before_mod, args.after_mod, args.look_cli, args.work)
    text = table(rows, args.before_mod, args.after_mod)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(text, encoding="utf-8")
    print(text.splitlines()[5] if len(text.splitlines()) > 5 else text)
    return 0 if not any(r.get("diffs") or r.get("error") for r in rows if "material" in r) else 1


if __name__ == "__main__":
    sys.exit(main())
