"""Read the mod identity and split an emitted source folder into its authoring domains.

Doomforge needs the salt before writing binaries that name mods/<salt>/.
The first emit assigns it. Subsequent emits read the original identity from
either a legacy format-2 block or a source block containing only the salt.
"""

from __future__ import annotations

import json
import re
import secrets
import string
from pathlib import Path
from typing import Any, Mapping

from mounts.sdk.doom2016.modfolder.names import SALT_RE
from . import player

BLOCK_KEY = "snapmap-plus"
_FIRST = string.ascii_lowercase
_REST = string.ascii_lowercase + string.digits


def new_salt(held: set[str] | frozenset[str] = frozenset()) -> str:
    """Eight random characters ``[a-z][a-z0-9]{7}``.  A salt holding
    ``initial`` is drawn again: the bank stem ``<salt>_<name>`` would be one the
    engine's listed-bank filter skips (the builder's ``sh_mb_bank_rule``)."""

    while True:
        salt = secrets.choice(_FIRST) + "".join(secrets.choice(_REST) for _ in range(7))
        if "initial" not in salt and salt not in held:
            return salt


def store_salts(store: Path | None = None) -> set[str]:
    """Salts the player's own Snapmap+ store already holds (read only), so a
    first emit never draws one: two root folders of one salt make the newer a
    copy, which the store re-salts, and a copy whose binaries name the salt is
    refused."""

    import os

    if store is None:
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            return set()
        store = Path(base) / "snapmap-plus" / "mods"
    held: set[str] = set()
    if not store.is_dir():
        return held
    for path in store.glob("**/mod.json"):
        if len(path.relative_to(store).parts) > 5:
            continue
        try:
            block = json.loads(path.read_text(encoding="utf-8-sig")).get(BLOCK_KEY)
        except (OSError, ValueError, AttributeError):
            continue
        salt = block.get("salt") if isinstance(block, dict) else None
        if isinstance(salt, str) and SALT_RE.fullmatch(salt):
            held.add(salt)
    return held


def read_existing(folder: Path) -> dict[str, Any] | None:
    path = Path(folder) / "mod.json"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError(f"{path} is not a JSON object")
    return value


def folder_salt(existing: Mapping[str, Any] | None) -> str | None:
    if not existing:
        return None
    block = existing.get(BLOCK_KEY)
    if block is None:
        return None
    if not isinstance(block, dict) or block.get("format", 2) != 2:
        raise ValueError("the folder's mod.json was not written for this mod shape (format 2)")
    salt = block.get("salt")
    if not isinstance(salt, str) or not SALT_RE.fullmatch(salt):
        raise ValueError("the folder's mod.json block has no valid salt")
    return salt


def render(author: Mapping[str, Any], block: Mapping[str, Any]) -> str:
    """Author keys in the given order, then the builder block last."""

    document = {key: value for key, value in author.items() if key != BLOCK_KEY}
    document[BLOCK_KEY] = dict(block)
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


LISTING = ("name", "description", "author", "tags")
_CARRIERS = {"hands_subwebs": list, "attachment_tags": list, "animation_events": list,
             "fonts": list, "companions": dict, "scenes": dict}


def _check_carriers(data: dict) -> None:
    for key, value in data.items():
        if key not in _CARRIERS or not isinstance(value, _CARRIERS[key]):
            raise ValueError(f"Invalid {key} in gameplay/carriers.json")
        if isinstance(value, list) and key != "fonts":
            if any(not isinstance(path, str) or not path or "\0" in path for path in value):
                raise ValueError(f"Use nonempty paths for {key} in gameplay/carriers.json")


def _sidecar(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def write_sources(folder: Path, author: Mapping[str, Any], salt: str) -> None:
    """Write the final author files in a fresh staging directory, after name translation."""
    block = {"salt": salt}
    folder_salt({BLOCK_KEY: block})
    if BLOCK_KEY in author and folder_salt(author) != salt:
        raise ValueError("The author folder has a different salt")
    unknown = author.keys() - {BLOCK_KEY, "requirements", "module_sources", "campaign_plan",
                               *LISTING, *_CARRIERS, *player.KINDS}
    if unknown:
        raise ValueError(f"Unrecognized author fields: {', '.join(sorted(unknown))}")
    for key in player.KINDS:
        if key in author:
            player.write_player(folder, key, author[key])
    carriers = {key: author[key] for key in _CARRIERS if key in author}
    if carriers:
        _check_carriers(carriers)
        _sidecar(folder / "gameplay/carriers.json", carriers)
    if "requirements" in author:
        requirements = _merge_requirements({}, author["requirements"])
        if requirements.get("cvars") or any(requirements.get("commands", {}).values()):
            _sidecar(folder / "gameplay/requirements.json", requirements)
    if "module_sources" in author:
        from .module_sources import write_modules
        write_modules(folder, author["module_sources"])
    listing = {key: author[key] for key in LISTING if key in author}
    (folder / "mod.json").write_text(render(listing, block), encoding="utf-8", newline="\n")


def _merge_requirements(requirements: dict, incoming: dict) -> dict:
    if not isinstance(incoming, dict) or incoming.keys() - {"commands", "cvars"}:
        raise ValueError("Use an object with cvars or commands in gameplay/requirements.json")
    if not isinstance(requirements, dict):
        raise ValueError("Use an object for requirements in mod.json")
    for group, values in incoming.items():
        target = requirements.setdefault(group, {})
        if not isinstance(values, dict) or not isinstance(target, dict):
            raise ValueError(f"Use an object for requirements.{group}")
        seen = {name.lower() for name in target}
        for name, value in values.items():
            if name.lower() in seen:
                raise ValueError(f"Duplicate requirements.{group}.{name}")
            if group == "commands":
                if (name not in ("activate", "deactivate") or not isinstance(value, list) or
                        any(not isinstance(line, str) or not line.strip() or ";" in line or
                            not re.fullmatch(r"[ -~]+", line) for line in value)):
                    raise ValueError(f"Invalid requirements.commands.{name}")
            elif (not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", name) or
                  not (isinstance(value, int) or isinstance(value, str) and re.fullmatch(r"[ -~]*", value))):
                raise ValueError(f"Invalid requirements.cvars.{name}")
            seen.add(name.lower())
            target[name] = value
    return requirements


def read_sources(folder: Path) -> dict:
    """Reconstruct the in-memory author descriptor from sidecars and legacy inline keys."""
    from .module_sources import add_modules

    meta = read_existing(folder)
    if meta is None:
        raise ValueError("Missing mod.json")
    add_modules(folder, meta)
    player.add_player(folder, meta)
    gameplay = folder / "gameplay"
    if gameplay.is_symlink() or gameplay.is_junction():
        raise ValueError("Use a regular gameplay folder")
    if gameplay.exists():
        for path in gameplay.iterdir():
            if path.is_symlink() or not path.is_file() or path.name.lower() not in ("requirements.json", "carriers.json"):
                raise ValueError(f"Unexpected gameplay entry {path.name}")
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(payload, dict):
                raise ValueError(f"Use a JSON object in gameplay/{path.name}")
            if path.name.lower() == "requirements.json":
                meta["requirements"] = _merge_requirements(meta.get("requirements", {}), payload)
            else:
                _check_carriers(payload)
                if duplicate := meta.keys() & payload.keys():
                    raise ValueError(f"Duplicate carrier keys in gameplay/{path.name}: {sorted(duplicate)}")
                meta.update(payload)
    return meta


__all__ = ["BLOCK_KEY", "LISTING", "folder_salt", "new_salt", "read_existing", "read_sources", "render",
           "store_salts", "write_sources"]
