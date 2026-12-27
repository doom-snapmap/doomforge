"""Lossless T4 WEAPONFILE key/value reader for loose and unlinked WeaponDefs."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path


@dataclass(frozen=True)
class WeaponDef:
    name: str
    fields: dict[str, str]

    def integer(self, key: str) -> int:
        return int(self.fields[key])

    def number(self, key: str) -> float:
        return float(self.fields[key])

    def milliseconds(self, key: str) -> int:
        # Text weapon files express times in seconds. Compiled T4 WeaponDefs use integer milliseconds.
        try:
            value = Decimal(self.fields[key]) * 1000
            if not value.is_finite() or value != value.to_integral_value():
                raise ValueError
            return int(value)
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{self.name}.{key} is not a whole number of milliseconds") from exc

    def notetrack_sounds(self) -> dict[str, str]:
        result = {}
        for line in self.fields.get("notetrackSoundMap", "").splitlines():
            if not line.strip():
                continue
            parts = line.split()
            if len(parts) != 2 or (parts[0] in result and result[parts[0]] != parts[1]):
                raise ValueError(f"Invalid notetrackSoundMap entry in {self.name}: {line!r}")
            result[parts[0]] = parts[1]
        return result

    def reload_add_ms(self, *, empty: bool) -> int:
        """T4's zero empty-reload override uses the ordinary ammo-transfer time."""
        if empty:
            override = self.milliseconds("reloadEmptyAddTime")
            if override:
                return override
        return self.milliseconds("reloadAddTime")

    def text(self) -> str:
        return "\\".join(["WEAPONFILE", *(v for pair in self.fields.items() for v in pair)])


def parse_weaponfile(name: str, data: bytes) -> WeaponDef:
    """Keep empty fields and embedded newlines, including the complete notetrack sound map."""
    parts = data.removesuffix(b"\0").decode("latin-1").split("\\")
    if parts[0] != "WEAPONFILE" or len(parts) < 3 or len(parts) % 2 != 1:
        raise ValueError(f"{name}: malformed WEAPONFILE prefix or key/value pair")
    fields = {}
    for key, value in zip(parts[1::2], parts[2::2]):
        if not key or key in fields:
            raise ValueError(f"{name}: empty or duplicate weapon field {key!r}")
        fields[key] = value
    return WeaponDef(name, fields)


def read_weaponfile(path: Path) -> WeaponDef:
    return parse_weaponfile(path.name, path.read_bytes())
