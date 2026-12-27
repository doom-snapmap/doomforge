"""Install a generated mod through the product development lane."""

import json
import sys
from pathlib import Path


def install(folder: Path, lane: str, name: str) -> int:
    """The product receives the folder only through its own development route (tools/daemon/devinstall.py):
    the lane's previous folder of this name is removed (only one ``mod_install`` made) and the new one copied in."""
    from tools.daemon import devinstall as D

    folder_name = D.mod_folder_name(lane, name)
    old = D.mod_remove(lane, folder_name)
    if not old.get("ok") and old.get("reason") != "not_created_here":
        print(f"install: the lane's previous folder was not removed: {old}", file=sys.stderr)
        return 3
    res = D.mod_install(str(folder), lane, name)
    print(json.dumps({k: res.get(k) for k in ("ok", "folder", "path", "digest", "next", "reason", "message") if k in res}))
    return 0 if res.get("ok") else 3
