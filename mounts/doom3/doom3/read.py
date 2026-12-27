"""Retail id Tech 4 archives, entity definitions and frame commands.

Read against the twelve base weapons. FileSystem.cpp searches higher pak numbers
first. Anim_Blend.cpp groups numbered takes by their common animation name.
Only the declarative subset used by weapon and actor models is parsed. Scripts are data.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
import re
from zipfile import ZipFile

from mounts.sdk.core.sources import SourceError


def key(path: str) -> str:
    return path.replace("\\", "/").lower()


class Mount(ExitStack):
    """Case-insensitive pak overlay. Read members in place, never unpack a zip path."""

    def __init__(self, install: Path, expansion: str | bool | None = None):
        super().__init__()
        self.install = install
        self.members = {}
        self.used = set()
        try:
            if expansion is True:
                expansion = "d3xp"
            if expansion and not re.fullmatch(r"[a-zA-Z0-9_-]+", expansion):
                raise SourceError(f"Invalid Doom 3 expansion folder {expansion!r}")
            for layer in ("base", expansion) if expansion else ("base",):
                archives = sorted((install / layer).glob("pak[0-9][0-9][0-9].pk4"))
                if not archives:
                    raise SourceError(f"Set DOOM3_INSTALL to the Doom 3 folder containing {layer}/pak000.pk4.")
                for file in archives:
                    archive = self.enter_context(ZipFile(file))
                    for member in archive.infolist():
                        if not member.is_dir():
                            self.members[key(member.filename)] = archive, member
        except Exception:
            self.close()
            raise
        self.names = tuple(sorted(self.members))

    def read(self, path: str) -> bytes:
        name = key(path)
        if name not in self.members:
            raise FileNotFoundError(f"Mounted Doom 3 archives do not contain {path}.")
        self.used.add(name)
        archive, member = self.members[name]
        return archive.read(member)

    def text(self, path: str) -> str:
        return self.read(path).decode("latin-1").replace("\r", "")

    def archive(self, path: str) -> str:
        file = Path(self.members[key(path)][0].filename)
        return file.name if file.parent.name == "base" else file.parent.name + "/" + file.name

    def mesh(self, path):
        from .md5_read import read_mesh
        return read_mesh(self.text(path))

    def motion(self, path):
        from .md5_read import read_anim
        return read_anim(self.text(path))


def uncomment(text):
    return re.sub(r'"[^"]*"|//[^\n]*|/\*.*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else "\n", text, flags=re.S)


def blocks(text, kind):
    """Named outer blocks, balancing nested animation command lists."""
    for match in re.finditer(r"(?im)^\s*" + kind + r'\s+"?([\w/.-]+)"?\s*\{', text):
        depth = 1
        for token in re.finditer(r'"[^"]*"|[{}]', text[match.end():]):
            depth += (token[0] == "{") - (token[0] == "}")
            if not depth:
                yield match[1].lower(), text[match.end():match.end() + token.start()]
                break
        else:
            raise ValueError(f"Unclosed Doom 3 {kind} block {match[1]}")


def entities(text):
    # A quoted value can continue on the next line. Leaving the second
    # string in the token stream shifts every following key by one token.
    text = re.sub(r'"[ \t]*\\[ \t]*\r?\n[ \t]*"', '', uncomment(text))
    raw = {name: {k.lower(): v for k, v in re.findall(r'"([^"]+)"\s*"([^"]*)"', body)}
           for name, body in blocks(text, "entityDef")}

    def resolve(name, stack=()):
        if name in stack:
            raise ValueError(f"Cyclic Doom 3 entityDef inheritance at {name}")
        data = raw[name]
        parent = data.get("inherit", "").lower()
        return {**resolve(parent, (*stack, name)), **data} if parent in raw else data

    return {name: resolve(name) for name in raw}


@dataclass(frozen=True)
class Animation:
    path: str
    commands: tuple[tuple[int, str, str], ...]

    def sounds(self):
        return [(frame - 1, arg) for frame, op, arg in self.commands if op.startswith("sound")]


@dataclass(frozen=True)
class Model:
    mesh: str
    offset: tuple[float, ...]
    anims: dict[str, Animation]
    skin: str = ""
    attachment: str = ""

    def takes(self, role):
        return [a for name, a in self.anims.items() if name.rstrip("0123456789") == role]

    def first(self, role):
        choices = self.takes(role)
        if not choices:
            raise ValueError(f"{self.mesh} is missing its {role} animation.")
        return choices[0]


def model(body, parent: Model | None = None):
    mesh = re.search(r'(?im)^\s*mesh\s+"?([^\s"]+)', body)
    offset = re.search(r'(?im)^\s*offset\s*\(([^)]*)\)', body)
    skin = re.search(r'(?im)^\s*skin\s+"?([^\s"]+)', re.sub(r'\{[^}]*\}', '', body))
    anims = dict(parent.anims) if parent else {}
    for removed in re.findall(r"(?im)^\s*remove\s+(\w+)", body):
        for name in list(anims):
            if name == removed.lower() or name.rstrip("0123456789") == removed.lower():
                del anims[name]
    for row in re.finditer(r'(?im)^\s*anim\s+(\w+)\s+"?([^\s"{}]+)"?(?:\s*\{([^}]*)\})?', body):
        commands = re.findall(r"(?i)\bframe\s+(\d+)\s+(\w+)(?:[ \t]+([^\s}]+))?", row[3] or "")
        anims[row[1].lower()] = Animation(key(row[2]), tuple(
            (int(frame), op.lower(), arg.strip('"')) for frame, op, arg in commands))
    path = key(mesh[1]) if mesh else parent.mesh if parent else ""
    if not path or not anims:
        raise ValueError("Expected a mesh and animation bindings in Doom 3 model.")
    shift = tuple(map(float, offset[1].split())) if offset else parent.offset if parent else (0., 0., 0.)
    return Model(path, shift, anims, key(skin[1]) if skin else parent.skin if parent else "")


def defines(text):
    return {name: float(value) for name, value in re.findall(
        r"(?m)^\s*#define\s+(\w+)\s+([-.\d]+)\s*$", uncomment(text))}


@dataclass
class Weapon:
    name: str
    fields: dict
    view: Model
    world: Model | None
    projectile: dict
    damage: dict
    splash: dict
    other: dict
    constants: dict
    maximum: int
    fps: float
    tick: float
    idle_span: float

    @property
    def ammo(self):
        return self.fields["ammotype"].lower()

    @property
    def clip(self):
        return int(self.fields["clipsize"])

    @property
    def pickup(self):
        return int(self.fields.get("inv_" + self.ammo, 0))

    @property
    def kind(self):
        if "snd_cangrab" in self.fields:
            return "grabber"
        if self.ammo == "ammo_bloodstone":
            return "artifact"
        if "def_melee" in self.fields:
            return "saw" if self.view.takes("melee_loop") else "melee"
        actor = self.projectile["spawnclass"]
        if actor == "idSoulCubeMissile":
            return "soul"
        if actor == "idBFGProjectile":
            return "bfg"
        if "FIRE_SKIPFRAMES" in self.constants:
            return "rotary"
        if self.view.takes("throw_start"):
            return "grenade"
        if self.splash:
            return "rocket"
        return "plasma" if self.projectile.get("model") else "bullet"

    @property
    def fire(self):
        return {"saw": "melee_loop", "rotary": "idle", "grenade": "throw_quick"}.get(
            self.kind, "fire" if self.view.takes("fire") else "punch_left")

    def interval_ms(self, fire_span):
        if self.kind == "rotary":
            period = self.constants["FIRE_SKIPFRAMES"] * self.tick
        elif self.kind in ("soul", "bfg", "grenade", "melee", "artifact", "grabber"):
            period = fire_span
        else:
            period = self.constants.get("FIRERATE") or self.constants["FIREDELAY"]
        return max(1, round(period * 1000))

    def sound_names(self):
        sounds = {s for anim in self.view.anims.values() for _, s in anim.sounds()}
        for source, keys in ((self.fields, ("fire", "hum", "attack", "startattack", "stopattack", "lowammo", "spin", "ready")),
                             (self.projectile, ("fly", "explode", "throw", "return", "bounce")),
                             (self.damage, ("miss", "hit"))):
            sounds.update(source["snd_" + k] for k in keys if source.get("snd_" + k))
        if self.kind in ("artifact", "grabber"):
            sounds.update(v for k, v in self.fields.items() if k.startswith("snd_")
                          and k not in ("snd_acquire", "snd_respawn"))
        return {self.fields.get(s.lower(), s) for s in sounds}


def weapon(mount, name):
    if not re.fullmatch(r"weapon_[a-z0-9_]+", name):
        raise SourceError(f"Invalid Doom 3 weapon entityDef {name!r}.")
    text = uncomment(mount.text(f"def/{name}.def"))
    defs = entities(text)
    fields = defs[name]
    models = dict(blocks(text, "model"))
    view = model(models[fields["model_view"].lower()])
    world = model(models[fields["model_world"].lower()]) if fields.get("model_world") else None
    if fields.get("ammotype", "").lower() == "ammo_souls":
        fields["snd_ready"] = entities(mount.text("def/player.def"))["player_base"]["snd_soulcube_ready"]
    proj = defs.get(fields.get("def_projectile", "").lower(), {})
    effect = "snd_cangrab" in fields or fields["ammotype"].lower() == "ammo_bloodstone"
    damage = {} if effect else defs[(fields.get("def_melee") or proj["def_damage"]).lower()]
    splash = defs[proj["def_splash_damage"].lower()] if proj.get("def_splash_damage") else {}
    source = uncomment(mount.text(f"script/{name}.script"))
    script = defines(source)
    prefix = name.removeprefix("weapon_").upper() + "_"
    constants = {k[len(prefix):]: v for k, v in script.items() if k.startswith(prefix)}
    timing = defines(mount.text("script/doom_defs.script"))
    player = entities(mount.text("def/player.def"))["player_base"]
    ammo = fields["ammotype"].lower()
    if effect or "launchProjectilesEllipse" in source:
        xp = uncomment(mount.text("def/d3xp-player.def"))
        player = entities(xp)["player_base_d3xp_sp"]
        # The neutral pitch is the middle of the player's three aim tracks.
        aim = re.search(r"(?im)^\s*anim\s+" + name[7:] + r"_aim\s+([^\n]+)", xp)
        fields["aim_track"] = key(aim[1].split(",")[1].strip())
    if "launchProjectilesEllipse" in source:
        for part in ("CENTER", "BIG"):
            for field in ("PROJECTILES", "WIDTH", "HEIGHT"):
                k = part + "_" + field
                constants[k] = script["SHOTGUN_" + k]
        constants["NUMPROJECTILES"] = constants["CENTER_PROJECTILES"] + constants["BIG_PROJECTILES"]
    if "snd_cangrab" in fields:
        constants.update({k: v for k, v in script.items() if k.startswith("WARNING_BEEP_")})
        melee = fields["def_melee"].lower()
        defs[melee] = entities(mount.text("def/weapon_flashlight.def"))[melee]
    if ammo == "ammo_bloodstone":
        active = entities(mount.text("def/weapon_bloodstone_active.def"))
        for i in range(1, 4):
            upgrade = active["weapon_bloodstone_active" + str(i)]
            if upgrade["model_view"] != fields["model_view"]:
                raise SourceError("The active Artifact requires a different view rig.")
            mount.text("script/" + upgrade["weapon_scriptobject"] + ".script")
        mount.text("skins/skin_artifact.skin")
        fields.update({k: v for k, v in entities(xp)["player_doommarine"].items() if k.startswith("snd_helltime")})
        powers = re.findall(r'launchPowerup\(\s*"(\w+)",\s*(\d+),\s*(\d+)', source)
        if [p[0] for p in powers] != ["helltime", "berserk", "invulnerability"] or len({p[1] for p in powers}) != 1:
            raise SourceError("Unknown Artifact power sequence.")
        constants["DURATION"] = int(powers[0][1])
    maximum = int(player["max_" + ammo]) if ammo else 0
    idle = mount.text(view.first("idle").path)
    frames = int(re.search(r"\bnumFrames\s+(\d+)", idle)[1])
    rate = int(re.search(r"\bframeRate\s+(\d+)", idle)[1])
    return Weapon(name, fields, view, world, proj, damage, splash, defs, constants, maximum,
                  timing["GAME_FPS"], timing["GAME_FRAMETIME"], (frames - 1) / rate)
