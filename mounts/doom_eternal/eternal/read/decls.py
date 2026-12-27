"""Read the demon's Eternal decls from the TY1 full inventory and its object store."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from mounts.sdk.core import paths as P

from mounts.sdk.core.decl.decltext import Node, parse

REPO = Path(__file__).resolve().parents[4]
class EternalDecls:
    def __init__(self, inventory: Path):
        self.inventory_path = Path(inventory)
        inv = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        if inv.get("schema") != "doomforge.full-inventory.v1":
            raise ValueError(f"{inventory} is not a full inventory")
        self.install = inv.get("install", {})
        self.owner = inv.get("owner", "")         # the demon whose closure this is
        self.rows: dict[tuple[str, str], dict] = {}
        self.assets = inv["assets"]
        for row in inv["assets"]:
            name = row["name"]
            if not name.startswith("generated/decls/") or row.get("status") != "extracted":
                continue
            rest = name[len("generated/decls/"):]
            type_folder, _, tail = rest.partition("/")
            if tail.endswith(".decl"):
                self.rows[(type_folder.lower(), tail[:-5])] = row
        self._cache: dict[tuple[str, str], str] = {}

    def has(self, type_folder: str, name: str) -> bool:
        return (type_folder.lower(), name) in self.rows

    def text(self, type_folder: str, name: str) -> str:
        """The decl's text. A rule that reads a decl as text is reported to the coverage ledger (a no-op outside a
        conversion: doomforge.core.ledger)."""
        from mounts.sdk.core.ledger import observe

        text = self._read(type_folder, name)
        observe("decl.text", f"{type_folder.lower()}/{name}")
        return text

    def _read(self, type_folder: str, name: str) -> str:
        key = (type_folder.lower(), name)
        if key not in self._cache:
            row = self.rows[key]
            body = P.object_file(row["body"]["object"]).read_bytes()
            if hashlib.sha256(body).hexdigest() != row["body"]["sha256"]:
                raise ValueError(f"object store body differs from the inventory: {name}")
            self._cache[key] = body.decode("utf-8", "replace")
        return self._cache[key]

    def tree(self, type_folder: str, name: str) -> Node:
        """The decl's tree; during a conversion every value a rule reads from it is observed by the coverage
        ledger (doomforge.core.ledger.track)."""
        from mounts.sdk.core.ledger import track

        return track(parse(self._read(type_folder, name)), f"{type_folder.lower()}/{name}")

    def sha(self, type_folder: str, name: str) -> str:
        return self.rows[(type_folder.lower(), name)]["body"]["sha256"]

    def archive(self, type_folder: str, name: str) -> str:
        return self.rows[(type_folder.lower(), name)].get("archive", "")

    def names(self, type_folder: str) -> list[str]:
        return sorted(n for (t, n) in self.rows if t == type_folder.lower())

    def asset(self, name: str) -> dict | None:
        for row in self.assets:
            if row["name"] == name:
                return row
        return None
