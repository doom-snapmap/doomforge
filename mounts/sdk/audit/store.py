"""Build and serve emitted mods with the product's own compilers and the retail stock index."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

from mounts.sdk.core.paths import io_path, work_directory
from mounts.sdk.doom2016.modfolder.module_sources import has_sources
from mounts.sdk.doom2016.checks.hands_web import served_cli
from mounts.sdk.local_paths import resolve_local_path


def audit_store(folder: Path, companions=(), *, product_root: Path | str | None = None) -> dict:
    """Mirror each folder into a fresh private store; the product writes build receipts there."""
    findings = []
    sources = tuple(dict.fromkeys(Path(root).resolve() for root in (folder, *companions)))
    requests = 0
    try:
        product = Path(product_root).resolve() if product_root else Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT"))
        tool, reason = served_cli(product)
        if tool is None:
            raise FileNotFoundError(reason)
        doom = Path(resolve_local_path("DOOM_INSTALL"))
        if not (doom / "base/snap_gameresources.pindex").is_file():
            raise FileNotFoundError(f"No SnapMap stock index under {doom}")
        with work_directory() as work:
            root = work / "mods"
            labels = {}
            for i, source in enumerate(sources):
                if not (source / "mod.json").is_file():
                    raise FileNotFoundError(f"Missing {source / 'mod.json'}")
                # The shipped tool serves folder salts. A short shelf name keeps the
                # stock Windows harness's MAX_PATH scratch paths independent of author names.
                key = f"m{i}"
                labels[key] = source.name
                shutil.copytree(io_path(source), io_path(root / key), ignore=shutil.ignore_patterns(".build"))
                if (source / "map-modules").is_dir() and has_sources(source):
                    from mounts.sdk.emit.worlds import resolve_local_copy
                    resolve_local_copy(root / key)
            listing = work / "served.txt"
            run = subprocess.run([str(tool), f"root={root}", f"out={listing}", f"doom={doom}"],
                                 capture_output=True, encoding="utf-8", errors="replace")
            if listing.is_file():
                with listing.open(encoding="utf-8", errors="replace") as lines:
                    for row in lines:
                        name, _, detail = row.rstrip("\r\n").partition("\t")
                        if name.startswith("!"):
                            findings.append({"kind": "store.build", "file": labels.get(name[1:], name[1:]),
                                             "message": detail})
                        elif detail.startswith("NOT SERVED\t"):
                            findings.append({"kind": "store.serve", "file": name,
                                             "message": "The product's serving index could not open this request"})
                        else:
                            requests += 1
            if not findings and (run.returncode or not listing.is_file()):
                detail = (run.stderr or run.stdout).strip()
                findings.append({"kind": "store.tool", "file": tool.name,
                                 "message": f"Exit {run.returncode}: {detail}"})
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        findings.append({"kind": "store.tool", "file": "", "message": str(exc)})
    return {"ok": not findings, "bundles_checked": len(sources), "served_requests": requests, "findings": findings}
