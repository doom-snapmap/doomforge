"""Selectable player sources. Mirror modbundle_player.inc's flat SDK declarations."""

from pathlib import Path
import re

# Catalog key, directory, type, and the fields beyond name and description.
KINDS = {
    "player_skins": ("skins", "player_skin", ("first_person", "third_person", "fallback")),
    "player_huds": ("huds", "hud", ("script",)),
    "crosshairs": ("crosshairs", "crosshair", ("script", "material", "size")),
}
# SDK strings have no escape syntax. Keep separators and comment markers inside quotes.
_TOKEN = re.compile(r'"[^"\n]*"|//[^\n]*|/\*.*?\*/|[\w./$:#@+\\-]+|[ \t\r]+|.', re.S)


def _check(row, catalog):
    _, kind, extras = KINDS[catalog]
    if not isinstance(row, dict):
        raise ValueError(f"Expected an object in {catalog}")
    key = row.get("id")
    if not isinstance(key, str) or not re.fullmatch("[a-z0-9_-]+", key) or Path(key + ".decl").is_reserved():
        raise ValueError(f"Invalid {kind} ID {key!r}")
    if not row.get("name"):
        raise ValueError(f"Give {kind} {key} a name")
    for field, value in row.items():
        if field == "size" and field in extras:
            if type(value) not in (float, int) or not 0 < value <= 65535:
                raise ValueError(f"Invalid size for {kind} {key}")
        elif (field not in ("id", "name", "description", *extras) or not isinstance(value, str)
              or not value or any(c in value for c in '"\r\n\0')):
            raise ValueError(f"Invalid {field} for {kind} {key}")


def write_player(folder: Path, catalog: str, rows: list) -> None:
    if not isinstance(rows, list):
        raise ValueError(f"Expected an array in {catalog}")
    directory, kind, _ = KINDS[catalog]
    target = folder / "player" / directory
    for row in rows:
        _check(row, catalog)
        path = target / (row["id"] + ".decl")
        lines = ["{", f"    type {kind}"]
        for field, value in row.items():
            if field != "id":
                token = f'"{value}"' if isinstance(value, str) else str(value)
                lines.append(f"    {field} {token}")
        target.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise ValueError(f"Duplicate {kind} {row['id']}")
        path.write_text("\n".join([*lines, "}", ""]), encoding="utf-8", newline="\n")


def _read_player(path: Path, catalog: str) -> dict:
    _, kind, _ = KINDS[catalog]
    row = {"id": path.stem}
    items = [[]]
    for token in _TOKEN.findall(path.read_text(encoding="utf-8-sig")):
        if token == "\n" or token == ",":
            if items[-1]:
                items.append([])
        elif not token.isspace() and not token.startswith(("//", "/*")):
            items[-1].append(token)
    if not items[-1]:
        items.pop()
    if not items or items[0].pop(0) != "{" or not items[-1] or items[-1].pop() != "}":
        raise ValueError(f"Expected a declaration in {path}")
    fields = [item for item in items if item]
    if not fields or fields[0] != ["type", kind]:
        raise ValueError(f"Start {path} with type {kind}")
    for item in fields[1:]:
        if len(item) != 2 or item[0] in row:
            raise ValueError(f"Expected one value for each field in {path}")
        field, token = item
        if field == "size":
            value = float(token)
            row[field] = int(value) if value.is_integer() else value
        elif token.startswith('"') and len(token) > 1:
            row[field] = token[1:-1]
        elif re.fullmatch(r"[\w./$:#@+\\-]+", token) and not token.startswith("native:"):
            row[field] = token
        else:
            raise ValueError(f"Invalid {field} in {path}")
    _check(row, catalog)
    return row


def add_player(folder: Path, meta: dict) -> None:
    """Keep legacy order and append new rows in filename-ID order."""
    root = folder / "player"
    if root.is_symlink() or root.is_junction():
        raise ValueError("Use a regular player folder")
    if not root.exists():
        return
    by_dir = {directory: catalog for catalog, (directory, _, _) in KINDS.items()}
    for directory in root.iterdir():
        catalog = by_dir.get(directory.name.lower())
        if not catalog or directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise ValueError(f"Unexpected player folder entry {directory.name}")
        previous = meta.get(catalog, [])
        if not isinstance(previous, list) or any(not isinstance(row, dict) for row in previous):
            raise ValueError(f"Expected an array of objects in {catalog}")
        seen = {row["id"] for row in previous}
        for path in sorted(directory.iterdir(), key=lambda p: p.stem):
            if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".decl":
                raise ValueError(f"Expected a regular player declaration at {path}")
            if path.stem in seen:
                raise ValueError(f"Duplicate {catalog} ID {path.stem}")
            seen.add(path.stem)
            meta.setdefault(catalog, []).append(_read_player(path, catalog))
