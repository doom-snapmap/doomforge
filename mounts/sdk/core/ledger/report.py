"""The ledger in words: one plain line per item that is not handled, a summary, and the JSON beside the emit.

Line form (stable, so a diff between two conversions reads as what changed)::

    UNHANDLED decl.field aibehavior/behaviors/x/default edit.minThrowDot = 0.5: dropped by <rule> (<reason>) ...
    ACCEPTED  md6.event  <md6Def> <clip>@12 ae_x: <the package's reason>
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from mounts.sdk.core.ledger.ledger import ACCEPTED, DROPPED, Ledger, UNHANDLED

SCHEMA = "doomforge.ledger.v1"
_INDEX = re.compile(r"\[\d+\]")


def line(row: dict) -> str:
    value = f" = {row['value']}" if row.get("value") not in (None, "") else ""
    if len(value) > 80:
        value = value[:77] + "..."
    return f"{row['fate'].upper():9s} {row['kind']} {row['source']} {row['key']}{value}: {row['why']}"


def group(rows: list[dict]) -> list[tuple[str, str, str, int]]:
    """Unhandled rows grouped by kind, source family (the source's first folder) and key with indices folded:
    (kind, family, key pattern, count), largest first: the summary a reader takes in."""
    c: Counter = Counter()
    for r in rows:
        family = r["source"].split("/", 1)[0]
        c[(r["kind"], family, _INDEX.sub("[]", r["key"]))] += 1
    return [(k, f, key, n) for (k, f, key), n in c.most_common()]


def text(ledger: Ledger, limit_groups: int = 40) -> str:
    rows = ledger.rows()
    s = ledger.summary()
    bad = [r for r in rows if r["fate"] == UNHANDLED]
    out = [f"ledger: {s['subject']}: {s['items']} source items; " +
           ", ".join(f"{n} {f}" for f, n in sorted(s["fates"].items()))]
    for kind, fates in s["by_kind"].items():
        out.append(f"  {kind:22s} " + ", ".join(f"{n} {f}" for f, n in sorted(fates.items())))
    if bad:
        out.append(f"unhandled, grouped ({len(bad)} items):")
        for kind, fam, key, n in group(bad)[:limit_groups]:
            out.append(f"  {n:6d}  {kind} {fam}/* {key}")
    drops = Counter(r["why"] for r in rows if r["fate"] == DROPPED)
    if drops:
        out.append("dropped on purpose, by reason:")
        for why, n in drops.most_common(25):
            out.append(f"  {n:6d}  {why}")
    acc = Counter(r["why"] for r in rows if r["fate"] == ACCEPTED)
    if acc:
        out.append("accepted by the package:")
        for why, n in acc.most_common():
            out.append(f"  {n:6d}  {why}")
    return "\n".join(out)


def write(ledger: Ledger, path: Path, extra: dict | None = None) -> dict:
    """``<path>.ledger.json`` (every row) and ``<path>.ledger.txt`` (the summary, then one line per unhandled or
    accepted item). Returns the summary with the gate's verdict."""
    rows = ledger.rows()
    ok, bad = ledger.gate()
    summary = dict(ledger.summary(), gate="pass" if ok else "fail", unhandled=len(bad))
    path = Path(path)
    data = {"schema": SCHEMA, "summary": summary, "rows": rows, **(extra or {})}
    Path(str(path) + ".ledger.json").write_text(json.dumps(data, indent=0), encoding="utf-8")
    lines = [text(ledger), ""]
    lines += [line(r) for r in rows if r["fate"] in (UNHANDLED, ACCEPTED)]
    Path(str(path) + ".ledger.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"{path} is not a ledger ({SCHEMA})")
    return data


__all__ = ["SCHEMA", "line", "group", "text", "write", "load"]
