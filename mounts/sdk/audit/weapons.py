"""Read-only authority gate shared by emitted weapon packs."""

from pathlib import Path
import re
import time

from mounts.sdk.doom2016.modfolder.weapon import weapon_contract

_COMMIT = re.compile(r""":hands_play_action\s*\(\s*["']reload["']""")
_CONSUME = re.compile(r"""\.reload\s*=\s*true\s*;?\s*\w+:clear_button\s*\(\s*["']RELOAD["']""")
_FORWARD = re.compile(r""":set_button\s*\(\s*["']RELOAD["']""")


def audit_weapons(root: Path) -> dict:
    report = weapon_contract(root)
    if not report["checked"].get("magazines"):
        return report
    # Detect the concrete lost-edge idiom. Clearing a disallowed partial
    # reload is valid and must not be confused with accepting a reload.
    start = time.perf_counter()
    for path in sorted((root / "scripts").rglob("*.lua")):
        source = path.read_text(encoding="utf-8")
        if "player_input" not in source:
            continue
        code = re.sub(r"--\[\[.*?\]\]|--[^\n]*", "", source, flags=re.S)
        if _COMMIT.search(code) and _CONSUME.search(code) and not _FORWARD.search(code):
            report["findings"].append({
                "kind": "weapon.reload_input", "file": path.relative_to(root).as_posix(),
                "message": "Accepted reload clears RELOAD and plays hands without forwarding the edge",
            })
            report["ok"] = False
    report["elapsed_s"] = round(report["elapsed_s"] + time.perf_counter() - start, 4)
    return report
