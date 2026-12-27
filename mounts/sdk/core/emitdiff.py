"""The identical-emit proof: ``python -m doomforge.core.emitdiff <baseline folder> <new folder>``.

Compares two emitted mod folders file by file (SHA-256 of every file under the folder, by path relative to it),
then the emit report beside each folder (``<folder>.emit.json``, or ``--report-a/--report-b``) and the gore
expected table (``<folder>.gore-expected.json``) when present.

The reports are compared after dropping their timings (``seconds``) and replacing every string that is a
filesystem location (absolute, or under the repository's ``doomforge/mods``, ``.re-discipline`` or a run folder)
with ``<path>``, and a generator's ``module`` name with ``<module>``: where an emit ran, where its code lives and how
long it took may differ; what it carried may not.

Exit status 0 when everything is identical, 1 otherwise. ``--json`` writes the full comparison.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

VOLATILE_KEYS = frozenset({"seconds", "elapsed", "elapsed_seconds"})
# where the code that ran lives (a generator's dotted module name): a location, like a path
LOCATION_KEYS = frozenset({"module"})
_PATHLIKE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)|[\\/](?:_cache|runs|mods|\.re-discipline|\.workspace)[\\/]|"
                       r"^(?:doomforge|\.re-discipline)[\\/]|^(?:sources|cache|home):")


def _long(p: Path) -> str:
    s = str(p.resolve())
    return s if s.startswith("\\\\?\\") or sys.platform != "win32" else "\\\\?\\" + s


def tree(folder: Path) -> dict[str, str]:
    """relative path (lower case, forward slashes) -> sha256 of every file under ``folder``."""
    folder = Path(folder)
    out: dict[str, str] = {}
    root = Path(_long(folder))
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for block in iter(lambda: f.read(1 << 24), b""):
                    h.update(block)
            out[p.relative_to(root).as_posix().lower()] = h.hexdigest()
    return out


def normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("<module>" if k in LOCATION_KEYS and isinstance(v, str) else normalize(v))
                for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [normalize(v) for v in value]
    if isinstance(value, str) and _PATHLIKE.search(value):
        return "<path>"
    return value


def _diff_json(a: Any, b: Any, where: str = "", out: list[str] | None = None, limit: int = 50) -> list[str]:
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{where}/{k}: only in new")
            elif k not in b:
                out.append(f"{where}/{k}: only in baseline")
            else:
                _diff_json(a[k], b[k], f"{where}/{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            _diff_json(x, y, f"{where}[{i}]", out, limit)
    elif a != b:
        out.append(f"{where}: {json.dumps(a)[:120]} != {json.dumps(b)[:120]}")
    return out


def _side(folder: Path, explicit: Path | None, suffix: str) -> Path | None:
    p = explicit or folder.with_name(folder.name + suffix)
    return p if p.is_file() else None


def compare(a: Path, b: Path, report_a: Path | None = None, report_b: Path | None = None) -> dict[str, Any]:
    ta, tb = tree(a), tree(b)
    changed = sorted(k for k in set(ta) & set(tb) if ta[k] != tb[k])
    result: dict[str, Any] = {
        "baseline": str(a), "new": str(b),
        "files": {"baseline": len(ta), "new": len(tb), "same": len(set(ta) & set(tb)) - len(changed)},
        "only_baseline": sorted(set(ta) - set(tb)), "only_new": sorted(set(tb) - set(ta)), "changed": changed,
        "tree_sha256": {
            "baseline": hashlib.sha256(json.dumps(ta, sort_keys=True).encode()).hexdigest(),
            "new": hashlib.sha256(json.dumps(tb, sort_keys=True).encode()).hexdigest(),
        },
    }
    for name, suffix, ea, eb in (("report", ".emit.json", report_a, report_b),
                                 ("gore_expected", ".gore-expected.json", None, None)):
        pa, pb = _side(Path(a), ea, suffix), _side(Path(b), eb, suffix)
        if pa is None and pb is None:
            result[name] = "absent in both"
            continue
        if pa is None or pb is None:
            result[name] = f"only in {'new' if pa is None else 'baseline'}"
            continue
        ja = normalize(json.loads(pa.read_text(encoding="utf-8")))
        jb = normalize(json.loads(pb.read_text(encoding="utf-8")))
        result[name] = "identical" if ja == jb else _diff_json(ja, jb)
    result["identical"] = (not result["only_baseline"] and not result["only_new"] and not changed
                           and all(result[k] in ("identical", "absent in both") for k in ("report", "gore_expected")))
    return result


def main(argv: list[str] | None = None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.core.emitdiff", description=__doc__.split("\n\n")[0])
    ap.add_argument("baseline", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--report-a", type=Path, help="the baseline's emit report (default <baseline>.emit.json)")
    ap.add_argument("--report-b", type=Path, help="the new emit report (default <new>.emit.json)")
    ap.add_argument("--json", type=output_arg, help="write the full comparison here")
    args = ap.parse_args(argv)
    res = compare(args.baseline, args.new, args.report_a, args.report_b)
    if args.json:
        args.json.write_text(json.dumps(res, indent=1), encoding="utf-8")
    f = res["files"]
    print(f"files: baseline {f['baseline']}, new {f['new']}, same {f['same']}; changed {len(res['changed'])}, "
          f"only baseline {len(res['only_baseline'])}, only new {len(res['only_new'])}")
    print(f"tree sha256: baseline {res['tree_sha256']['baseline'][:16]}, new {res['tree_sha256']['new'][:16]}")
    for k in ("report", "gore_expected"):
        v = res[k]
        print(f"{k}: {v if isinstance(v, str) else str(len(v)) + ' difference(s)'}")
        if not isinstance(v, str):
            for line in v[:20]:
                print("   ", line)
    for k in ("changed", "only_baseline", "only_new"):
        for p in res[k][:20]:
            print(f"   {k}: {p}")
    print("IDENTICAL" if res["identical"] else "DIFFERENT")
    return 0 if res["identical"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
