"""Co-op structural checks, independent of the optional Lua host."""
from collections import Counter
from pathlib import Path
import re

from mounts.sdk.doom2016.checks.product_api import tokens
from mounts.sdk.sim.coop import Contract, contract
from .weapons import audit_weapons


def _scripts(root: Path, plan: Contract) -> int:
    server = {name for key, form, name in (row for row in plan.rows if row[0] == "server")
              if form != "hook"}
    scripts = sorted((root / "scripts").rglob("*.lua"))
    # Conservative token rules. The dynamic pass handles aliases, callbacks,
    # early-return guards and calls selected from tables.
    for path in scripts:
        text = path.read_text(encoding="utf-8-sig")
        if not re.search(r"is_client|is_host|:set\b|\.all\b|\.spawn\b|on\.enemy|net\.set_var", text):
            continue
        tok = tokens(text)
        words = [t.text for t in tok]
        rel = path.relative_to(root).as_posix()
        for i, word in enumerate(words):
            if word == ":" and words[i+1:i+3] == ["set", "("] and i+3 < len(tok):
                key = words[i+3].strip("\"'").rsplit(".", 1)[-1].lower()
                if key in ("spawnid", "serializedspawnid", "serializedstate", "networkserialize"):
                    plan.fail("identity", rel, f"Line {tok[i].line} writes the native replication field {key}")
            if word != "if":
                continue
            j = i+1
            negated = words[j:j+1] == ["not"]
            j += negated
            if words[j:j+6] != ["net", ".", "is_host" if negated else "is_client", "(", ")", "then"]:
                continue
            j += 6
            if j+3 >= len(words) or words[j+3] != "(":
                continue
            name = words[j+2] if words[j+1] == ":" else "".join(words[j:j+3])
            if name in server:
                plan.fail("authority", rel, f"Line {tok[j].line} calls host-only {name} in a client branch")
    return len(scripts)


def audit_coop(root: Path, *, plan: Contract | None = None) -> dict:
    root = Path(root)
    if plan is None:
        inv = audit_weapons(root) if any((root / "decls" / kind).is_dir() for kind in ("weapon", "throwable")) else None
        plan = contract(root, inventory=inv)
    scripts = _scripts(root, plan)
    return {"ok": not plan.findings, "scripts": scripts, "checked": dict(Counter(r[0] for r in plan.rows)),
            "inventory": plan.inventory.get("checked", {}), "linked_damage": plan.inventory.get("linked_damage", 0),
            "findings": plan.findings}
