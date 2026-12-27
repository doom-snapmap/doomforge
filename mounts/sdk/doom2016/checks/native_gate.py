"""Source-neutral DOOM 2016 offline invariant gate for any emitted mod folder.

Runs the five platform checks shared across every source adapter:
- death path (doom2016.checks.death)
- decl references and 2016 enums (doom2016.checks.decl_refs)
- decl grammar (doom2016.checks.grammar)
- product Lua API catalogue (doom2016.checks.product_api)
- target selection and damage attribution (doom2016.checks.targets)
"""

from __future__ import annotations

from pathlib import Path

from mounts.sdk.core import paths as P
from mounts.sdk.doom2016.checks import death as D
from mounts.sdk.doom2016.checks import decl_refs as DRF
from mounts.sdk.doom2016.checks import grammar as GR
from mounts.sdk.doom2016.checks import product_api as PA
from mounts.sdk.doom2016.checks import targets as TG
from mounts.sdk.doom2016.modfolder.authoring import EngineView
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap import stock as S
from mounts.sdk.local_paths import resolve_local_path, sdk_lua as resolve_sdk_lua


def read_emitted(folder: Path) -> tuple[dict[tuple[str, str], str], dict[str, str], str]:
    """Read an emitted mod's own decls, scripts and salt through EngineView."""
    view = EngineView(Path(folder))
    salt = view.salt
    pre = f"mods/{salt}/"
    decls: dict[tuple[str, str], str] = {}
    scripts: dict[str, str] = {}
    decl_prefix = "generated/decls/"
    script_prefix = pre + "scripts/"
    for req in sorted(view.requests()):
        low = req.lower()
        if low.startswith(decl_prefix) and low.endswith(".decl"):
            rest = req[len(decl_prefix):-5]
            dtype, sep, name = rest.partition("/")
            if sep and name.lower().startswith(pre):
                decls[(dtype.lower(), name[len(pre):])] = view.text(req) or ""
        elif low.startswith(script_prefix) and low.endswith(".lua"):
            scripts[req[len(script_prefix):]] = view.text(req) or ""
    return decls, scripts, salt


def run(folder: Path, *, doom_root: Path | None = None, sdk_lua: Path | None = None) -> dict:
    """Run DOOM 2016's five native invariant checks on an emitted mod folder."""
    folder = Path(folder)
    root = Path(doom_root) if doom_root is not None else Path(resolve_local_path("DOOM_INSTALL"))
    sdk = Path(sdk_lua) if sdk_lua is not None else resolve_sdk_lua()
    decls, scripts, salt = read_emitted(folder)
    failures: list[str] = []

    stock_index = StockIndex(root)
    stock_text = S.StockText(stock_index)

    death_rows = D.check(decls, D.Stock.read(root), stock_text)
    if death_rows:
        failures.append(f"death: {len(death_rows)} difference(s) from 2016's sequence")

    stock_types, stock_tree = DRF.stock_readers(root)
    refs = DRF.check(
        decls,
        salt,
        stock_types,
        stock_tree,
        DRF.StockTypes.load_or_build(root, P.shared_cache() / DRF.CACHE_NAME),
    )
    if refs["findings"]:
        failures.append(f"decl_refs: {len(refs['findings'])} invalid decl or enum reference(s)")

    gram = GR.check_folder(folder)
    if gram["findings"]:
        failures.append(f"grammar: {len(gram['findings'])} decl line(s) 2016's parsers refuse")

    product = sdk.parents[2] if sdk else None
    if product is None or not (product / "src" / "backend" / "script").is_dir():
        api_out: dict = {"error": "no product checkout: set SNAPMAP_SDK_LUA to a snapmap-plus checkout's src/sdk/lua"}
        failures.append(f"product_api: {api_out['error']}")
    else:
        cat = PA.catalogue(product)
        if not cat:
            api_out = {"error": f"the product's script API could not be read from {product}"}
            failures.append(f"product_api: {api_out['error']}")
        else:
            unknown = PA.check(scripts, cat, sdk)
            api_out = {
                "product": str(product),
                "globals": len(cat.globals),
                "methods": len(cat.methods),
                "unknown": unknown,
                "summary": PA.text(unknown, cat).splitlines()[0],
            }
            if unknown:
                failures.append(f"product_api: {len(unknown)} call(s) to an unregistered product API name")

    target_rows = TG.check(scripts, sdk)
    if target_rows:
        failures.append(f"targets: {len(target_rows)} script target/damage finding(s)")

    counts = {
        "death": len(death_rows),
        "decl_refs": len(refs["findings"]),
        "grammar": len(gram["findings"]),
        "product_api": len(api_out.get("unknown", ())) if "error" not in api_out else -1,
        "targets": len(target_rows),
    }
    return {
        "ok": not failures,
        "salt": salt,
        "counts": counts,
        "death": death_rows,
        "decl_refs": refs,
        "grammar": gram,
        "product_api": api_out,
        "targets": target_rows,
        "failures": failures,
    }


def summary(report: dict) -> str:
    """Format a compact summary of the five native 2016 checks."""
    c = report["counts"]
    status = "PASS" if report["ok"] else "FAIL"
    lines = [
        f"Native 2016 checks: {status} "
        f"(death={c['death']}, decl_refs={c['decl_refs']}, grammar={c['grammar']}, "
        f"product_api={c['product_api']}, targets={c['targets']})"
    ]
    for f in report["failures"]:
        lines.append(f"  - {f}")
    return "\n".join(lines)


__all__ = ["read_emitted", "run", "summary"]
