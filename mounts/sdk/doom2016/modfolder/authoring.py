"""The mod folder an author writes, and the engine names it stands for (R-NM1).

The product (Snapmap+ ``src/backend/modauthor.c``) reads a mod folder laid out by what things are -- ``materials/``,
``images/``, ``meshes/``, ``collision/``, ``animations/``, ``effects/``, ``particles/``, ``entities/``, ``sounds/``,
``movies/``, ``scripts/``, ``map-modules/``, ``virtual-textures/``, ``atlases/<kind>/``, ``programs/``, ``decls/<type>/`` and
``native/<DOOM's own path>`` (a DOOM file the mod changes) -- and maps every path and every name to the engine's namespace under the mod's
salt. The author never writes the salt.

This module is the same table from the other side, for the two writers of 2016 mod folders in the workshop:

* Doomforge's emit composes a mod in the engine's own layout (``assets/`` at the engine's request paths, names under
  ``mods/<salt>/``) and :func:`translate_folder` turns it into the author's layout as its last step, so a converted
  demon's folder is one an author could have written;
* a development mod built by an earlier Snapmap+ of this line is translated the same way
  (``tools/mods/translate_mod.py``).

Every translated text is checked against :func:`engine_text`, a port of the product's forward rule: the product
reading the translated text gives back the engine's bytes exactly, or the translation refuses the file.

The name rule: a name that begins with one of the mod's folders is the mod's; every other name is DOOM's.
``native:<name>`` names one of DOOM's own whose name begins like a folder of a mod. A sound decl's last part takes
the namespace as a suffix (``sounds/play_x`` is ``mods/<salt>/play_x_<salt>``: the engine posts the Wwise event
``play_`` + that part, which every mod shares), and its bank's events are written ``play_<leaf>`` (:func:`author_bank`).
A strings key is the mod's unless it is one of the game's (a string edit); a text names it ``#str_<key>``.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from mounts.sdk.core import cachefs
from mounts.sdk.core.decl import decltext
from mounts.sdk.core.paths import io_path, scratch
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.strings import LANGUAGES

# (folder, extension, engine root): the salt goes after the root; first match wins (modauthor.c MA_ROWS).
ROWS: tuple[tuple[str, str, str], ...] = (
    ("materials", ".decl", "generated/decls/material/"),
    ("effects", ".decl", "generated/decls/fx/"),
    ("environments", ".decl", "generated/decls/env/"),
    ("particles", ".decl", "generated/decls/particle/"),
    ("entities", ".decl", "generated/decls/entitydef/"),
    ("sounds", ".decl", "generated/decls/sound/"),
    ("images", ".bimage", "generated/image/"),
    ("atlases/decals", ".bimage", "generated/decalatlas/"),
    ("atlases/lights", ".bimage", "generated/lightatlas/"),
    ("atlases/transparency", ".bimage", "generated/transsortatlas/"),
    ("meshes", ".decl", "generated/decls/md6def/"),
    ("meshes", ".bmd6model", "generated/basemodel/md6/"),
    ("meshes", ".bmd6skl", "generated/skeleton/md6/"),
    ("meshes", ".bmodel", "cooked/model/"),
    ("meshes", ".dmodel", "generated/discreteanimation/"),
    ("meshes", ".pmodel", "generated/"),
    ("collision", ".bmodel", "generated/model/md6/"),
    ("collision", ".bcm", "generated/cm/md6/"),
    ("animations", ".bmd6anim", "cooked/anim/md6/"),
    ("movies", ".bswf", "generated/swf/"),
    ("virtual-textures", ".mega2", "virtualtextures/"),
    ("virtual-textures", ".pages", "virtualtextures/"),
    ("movies", ".bimage", "generated/swf/"),
    ("programs/spirv/permutations", ".vspv", "generated/spirv/generated/renderprogs/permutations/"),
    ("programs/spirv/permutations", ".fspv", "generated/spirv/generated/renderprogs/permutations/"),
    ("programs/spirv/permutations", ".cspv", "generated/spirv/generated/renderprogs/permutations/"),
    ("programs/spirv", ".vspv", "generated/spirv/"),
    ("programs/spirv", ".fspv", "generated/spirv/"),
    ("programs/spirv", ".cspv", "generated/spirv/"),
    ("programs/permutations", ".decl", "generated/renderprogs/permutations/"),
    ("programs/permutations", ".bin", "generated/renderprogs/permutations/"),
    ("programs", ".decl", "generated/decls/renderprog/"),
    ("programs", ".bin", "generated/renderprogs/"),
)

# decl types with a folder of their own (modauthor.c MA_NAMED)
NAMED = {"material": "materials", "fx": "effects", "env": "environments", "particle": "particles", "entitydef": "entities",
         "sound": "sounds", "md6def": "meshes", "renderprog": "programs"}

FOLDERS = ("materials", "images", "meshes", "collision", "animations", "effects", "environments", "particles", "entities",
           "sounds", "movies", "scripts", "map-modules", "virtual-textures", "atlases", "programs", "decls", "native")

# the name prefixes a text writes, and the engine's spelling before the salt (modauthor.c MA_NAMES); meshes/ and
# decls/ are decided apart
NAMES = (("materials/", "mods/{s}/"), ("effects/", "mods/{s}/"), ("environments/", "mods/{s}/"),
         ("particles/", "mods/{s}/"), ("entities/", "mods/{s}/"), ("images/", "mods/{s}/"),
         ("animations/", "md6/mods/{s}/"), ("collision/", "md6/mods/{s}/"), ("movies/", "swf/mods/{s}/"),
         ("scripts/", "mods/{s}/scripts/"),
         ("map-modules/", "maps/modules/mods/{s}/"), ("virtual-textures/", "mods/{s}/"), ("programs/", "mods/{s}/"))

NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./$-+@~")
KEY_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")

IMAGE_EXTS = (".tga", ".png", ".dds", ".jpg", ".jpeg", ".bmp", ".bimage", ".exr", ".tif", ".tiff")
MESH_EXTS = (".lwo", ".ase", ".obj", ".fbx", ".ma", ".md6", ".bmodel", ".md6mesh", ".md6skl")

# mod.json's author keys renamed outright (R-NM1)
AUTHOR_KEYS = {"clip_events": "animation_events"}


class AuthoringError(ValueError):
    """A file the author layout cannot express; the sentence says which and why."""


def _ext(path: str) -> str:
    leaf = path.rsplit("/", 1)[-1]
    return "." + leaf.rsplit(".", 1)[1].lower() if "." in leaf else ""


# --------------------------------------------------------------------------------------------- paths ---------------

def engine_request(salt: str, path: str) -> str:
    """The engine request an author path stands for (the product's sh_ma_request)."""
    p = path.replace("\\", "/").lower()
    if "/" not in p:
        raise AuthoringError(f"{path}: beside mod.json, not part of the mod")
    if p.startswith("native/"):
        rest = p[7:]
        if not rest or rest.startswith("mods/") or "/mods/" in rest:
            raise AuthoringError(f"{path}: native/ holds DOOM's own files the mod changes, at DOOM's own paths")
        return rest
    if p.startswith("scripts/"):
        return f"mods/{salt}/{p}"
    if p.startswith("sounds/") and p.endswith(".bnk"):
        if "/" in p[7:]:
            raise AuthoringError(f"{path}: a sound bank goes in sounds/ itself")
        return f"sound/soundbanks/pc/{salt}_{p[7:]}"
    if p.startswith("sounds/") and p.endswith(".decl") and len(p) > 12:
        return sound_name("generated/decls/sound/", salt, p[7:], ".decl")
    if p.startswith("map-modules/"):
        rest = p[12:]
        if "/" not in rest and rest.endswith(".source.json"):
            raise AuthoringError(f"{path} is a stock recipe, not a module payload")
        if rest.startswith("palettes/"):
            pal, sep, tail = rest[9:].partition("/")
            if sep and tail:
                return f"maps/modules/palettes/{pal}/mods/{salt}/{tail}"
        if _ext(rest).startswith(".baas_"):
            return f"generated/maps/modules/mods/{salt}/{rest}"
        return f"maps/modules/mods/{salt}/{rest}"
    if p.startswith("decls/hands_subweb/"):
        if not p.endswith(".decl") or len(p) <= 24:
            raise AuthoringError(f"{path}: decls/hands_subweb/ holds hands subweb fragment decls (.decl)")
        return f"mods/{salt}/hands_subweb/{p[19:]}"
    if p.startswith("decls/"):
        t, _, rest = p[6:].partition("/")
        if not t or not rest or not rest.endswith(".decl"):
            raise AuthoringError(f"{path}: not a decls/<type>/ file")
        if t == "sound" and _sound_own(salt, rest[:-5]) is not None:
            raise AuthoringError(f"{path}: this mod's own sound event belongs in sounds/")
        if t in NAMED and t != "sound":
            raise AuthoringError(f"{path}: not a decls/<type>/ file")
        return f"generated/decls/{t}/mods/{salt}/{rest}"
    ext = _ext(p)
    for folder, fext, root in ROWS:
        if p.startswith(folder + "/") and ext == fext:
            return f"{root}mods/{salt}/{p[len(folder) + 1:]}"
    raise AuthoringError(f"{path}: not where anything of a mod goes")


def author_path(salt: str, request: str) -> str:
    """The author path of an engine request of the mod with `salt` (the product's sh_ma_path); a request that is not
    the mod's own is native/<request>."""
    r = request.replace("\\", "/")
    rl = r.lower()
    own = f"mods/{salt}/"
    if rl.startswith(own + "scripts/"):
        return r[len(own):]
    if rl.startswith(own + "hands_subweb/"):
        return "decls/hands_subweb/" + r[len(own) + 13:]
    bank = "sound/soundbanks/pc/"
    if rl.startswith(bank + salt + "_") and "/" not in rl[len(bank):]:
        return "sounds/" + r[len(bank) + len(salt) + 1:]
    if rl.startswith("generated/maps/modules/" + own):
        return "map-modules/" + r[23 + len(own):]
    if rl.startswith("maps/modules/" + own):
        return "map-modules/" + r[13 + len(own):]
    if rl.startswith("maps/modules/palettes/"):
        pal, sep, tail = r[22:].partition("/")
        if sep and tail.lower().startswith(own):
            return f"map-modules/palettes/{pal}/{tail[len(own):]}"
    if rl.startswith("generated/decls/"):
        t, _, rest = r[16:].partition("/")
        if rest.lower().startswith(own):
            tl = t.lower()
            if tl == "sound":
                inner = rest[len(own):]
                if inner.lower().endswith(".decl"):
                    stem = _sound_own(salt, inner[:-5])
                    if stem is not None:
                        return f"sounds/{stem}.decl"
                return f"decls/sound/{inner}"
            if tl in NAMED:
                return f"{NAMED[tl]}/{rest[len(own):]}"
            return f"decls/{tl}/{rest[len(own):]}"
    ext = _ext(rl)
    for folder, fext, root in ROWS:
        if rl.startswith(root + own) and ext == fext:
            return f"{folder}/{r[len(root) + len(own):]}"
    return "native/" + r


def _sound_own(salt: str, rest: str) -> str | None:
    """When the last path component of ``rest`` (without extension) ends with ``_<salt>``, return ``rest``
    without that suffix, else None (modauthor.c ma_sound_own)."""
    d, sep, leaf = rest.rpartition("/")
    suffix = "_" + salt.lower()
    if salt and len(leaf) > len(suffix) and leaf.lower().endswith(suffix):
        return d + sep + leaf[:-len(suffix)]
    return None


def sound_name(root: str, salt: str, rest: str, ext: str | None = None) -> str:
    """``root`` + ``mods/<salt>/`` + ``rest`` with ``_<salt>`` after its last part's name (before ``ext``)
    (modauthor.c ma_sound_name)."""
    if ext is None:
        ext = ".decl" if root and rest.lower().endswith(".decl") else ""
    if ext and rest.lower().endswith(ext.lower()):
        stem, tail = rest[:-len(ext)], rest[-len(ext):]
        return f"{root}mods/{salt}/{stem}_{salt}{tail}"
    return f"{root}mods/{salt}/{rest}_{salt}"


# --------------------------------------------------------------------------------------------- names ---------------

def engine_name(salt: str, name: str) -> str | None:
    """The engine name of a name a text writes (the product's sh_ma_engine_name), or None when it is the game's."""
    n = name
    nl = n.lower()
    if nl.startswith("native:") and len(n) > 7:
        return n[7:]
    if nl.startswith("sounds/") and len(n) > 7:
        return sound_name("", salt, n[7:])
    if nl.startswith("meshes/") and len(n) > 7:
        rest = n[7:]
        if rest.lower().endswith((".md6mesh", ".md6skl")):
            return f"md6/mods/{salt}/{rest}"
        return f"mods/{salt}/{rest}"
    if nl.startswith("decls/hands_subweb/") and len(n) > 19:
        return f"mods/{salt}/hands_subweb/{n[19:]}"
    if nl.startswith("decls/") and len(n) > 6:
        t, sep, rest = n[6:].partition("/")
        if not t or not sep or not rest:
            return None
        return f"mods/{salt}/{rest}"
    for folder, eng in NAMES:
        if nl.startswith(folder) and len(n) > len(folder):
            return eng.format(s=salt) + n[len(folder):]
    return None


def _in_native_call(text: str, i: int) -> bool:
    """True when the name at ``text[i]`` is the quoted argument of ``native("...")``
    (the Graphics SDK's other spelling of a DOOM name, modauthor.c ma_in_native_call)."""
    k = i
    if k == 0 or text[k - 1] != '"':
        return False
    k -= 1
    while k > 0 and text[k - 1] in (" ", "\t"):
        k -= 1
    if k == 0 or text[k - 1] != "(":
        return False
    k -= 1
    return (
        k >= 6
        and text[k - 6:k].lower() == "native"
        and (k == 6 or text[k - 7] not in NAME_CHARS)
    )


def _runs(text: str):
    """(start, end) of every run of name characters that the product's rewrite looks at (modauthor.c ma_rewrite):
    a run starts where the character before is not a name character, and it does not start with '/' or '.'."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        start = i == 0 or text[i - 1] not in NAME_CHARS
        if start and c == "#" and text.startswith("#str_", i):
            k = i + 5
            while k < n and text[k] in KEY_CHARS:
                k += 1
            yield ("key", i, k)
            i = k
            continue
        if start and c in NAME_CHARS and c not in "/.":
            if _in_native_call(text, i):
                while i < n and text[i] in NAME_CHARS:
                    i += 1
                continue
            k = i
            if text[i:i + 7].lower() == "native:" and i + 7 < n and text[i + 7] in NAME_CHARS:
                k = i + 7
            while k < n and text[k] in NAME_CHARS:
                k += 1
            yield ("name", i, k)
            i = k if k > i else i + 1
            continue
        i += 1


def engine_text(salt: str, text: str, own_keys: set[str]) -> str:
    """The product's forward rewrite of a text (sh_ma_text), for the check of every translated file."""
    out, last = [], 0
    for kind, a, b in _runs(text):
        if kind == "key":
            key = text[a + 5:b]
            if b > a + 5 and key in own_keys:
                out.append(text[last:a])
                out.append(f"#str_{salt}_{key}")
                last = b
            continue
        eng = engine_name(salt, text[a:b])
        if eng is not None:
            out.append(text[last:a])
            out.append(eng)
            last = b
    out.append(text[last:])
    return "".join(out)


@dataclass
class ModNames:
    """What a mod's own files are called, for choosing the folder a name of the engine's namespace is written in."""
    salt: str
    decls: dict[str, list[str]] = field(default_factory=dict)   # lower rest (no .decl) -> folders that hold it
    stems: dict[str, str] = field(default_factory=dict)         # lower rest without extension -> images/ or meshes/
    own_keys: set[str] = field(default_factory=set)              # the author's strings keys (without the salt)
    sounds: set[str] = field(default_factory=set)                # lower author sound names (sounds/<x>.decl -> x)

    def add(self, author: str) -> None:
        a = author.lower()
        folder, _, rest = a.partition("/")
        if folder == "decls":
            t, _, rest = rest.partition("/")
            folder = f"decls/{t}"
        elif folder == "atlases":
            return
        if folder == "sounds" and a.endswith(".decl"):
            self.sounds.add(rest[:-5])
            return
        if a.endswith(".decl") and folder not in ("map-modules", "programs/permutations"):
            if a.startswith("programs/permutations/"):
                return
            key = rest[:-5]
            self.decls.setdefault(key, [])
            if folder not in self.decls[key]:
                self.decls[key].append(folder)
            return
        if folder in ("images", "meshes"):
            self.stems.setdefault(rest.rsplit(".", 1)[0], folder)

    PRIORITY = ("entities", "materials", "effects", "particles", "sounds", "meshes", "programs")

    def folder_for(self, rest: str) -> str:
        r = rest.lower()
        held = self.decls.get(r)
        if held:
            for p in self.PRIORITY:
                if p in held:
                    return p
            return held[0]
        stem = r.rsplit(".", 1)[0] if "." in r.rsplit("/", 1)[-1] else r
        if stem in self.stems and _ext(r):
            return self.stems[stem]
        if r.endswith(IMAGE_EXTS):
            return "images"
        if r.endswith(MESH_EXTS):
            return "meshes"
        return "entities"


def author_text(names: ModNames, text: str, where: str) -> str:
    """A text of the engine's names as the author writes it; refuses what the author's form cannot say, and checks
    that the product's reading of the result is the text itself."""
    s = names.salt
    own = f"mods/{s}/"
    out, last = [], 0
    for kind, a, b in _runs(text):
        run = text[a:b]
        if kind == "key":
            key = run[5:]
            if key.startswith(s + "_") and key[len(s) + 1:] in names.own_keys:
                rep = "#str_" + key[len(s) + 1:]
            elif key in names.own_keys:
                raise AuthoringError(f"{where}: names the game's string #str_{key}, which has the name of one of "
                                     f"the mod's own strings; rename the mod's string")
            else:
                continue
        else:
            rl = run.lower()
            rep = None
            if rl.startswith("md6/" + own):
                rest = run[4 + len(own):]
                rep = ("meshes/" if rest.lower().endswith((".md6mesh", ".md6skl")) else "animations/") + rest
            elif rl.startswith("swf/" + own):
                rep = "movies/" + run[4 + len(own):]
            elif rl.startswith("maps/modules/" + own):
                rep = "map-modules/" + run[13 + len(own):]
            elif rl.startswith(own + "scripts/"):
                rep = run[len(own):]
            elif rl.startswith(own + "hands_subweb/"):
                rep = "decls/hands_subweb/" + run[len(own) + 13:]
            elif rl.startswith(own) and len(run) > len(own):
                rest = run[len(own):]
                sound = _sound_own(s, rest)
                if sound and sound.lower() in names.sounds:
                    rep = "sounds/" + sound      # a sound decl: its leaf carries the namespace
                else:
                    folder = names.folder_for(rest)
                    # An FX decl and its particle system can share the same engine name.
                    if (folder != "particles" and "particles" in names.decls.get(rest.lower(), ())
                            and re.search(r'\bdeclPrt\s*=\s*"?$', text[max(0, a - 64):a])):
                        folder = "particles"
                    rep = f"{folder}/{rest}"
            elif engine_name(s, run) is not None:
                rep = "native:" + run    # one of DOOM's own whose name begins like a folder of a mod
            if rep is None:
                continue
        out.append(text[last:a])
        out.append(rep)
        last = b
    out.append(text[last:])
    result = "".join(out)
    back = engine_text(s, result, names.own_keys)
    if back != text:
        raise AuthoringError(f"{where}: the author's form does not read back as the engine's text")
    return result


# --------------------------------------------------------------------------------------------- mod.json ------------

def _rewrite_json(value, fn, *, rewrite_keys: bool = True):
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_rewrite_json(v, fn, rewrite_keys=rewrite_keys) for v in value]
    if isinstance(value, dict):
        return {(fn(k) if rewrite_keys else k): _rewrite_json(v, fn, rewrite_keys=rewrite_keys)
                for k, v in value.items()}
    return value


def author_modjson(names: ModNames, doc: dict) -> dict:
    """Translate names before splitting author data into the listing and source files."""
    s = names.salt
    out: dict = {}
    for key, value in doc.items():
        if key == "snapmap-plus":
            continue
        if key in modjson.LISTING:
            out[key] = value
            continue
        if key == "strings" and isinstance(value, dict):
            langs = {}
            for lang, table in value.items():
                langs[lang] = {(k[len(s) + 1:] if k.startswith(s + "_") else k): v for k, v in table.items()} \
                    if isinstance(table, dict) else table
            out[key] = langs
            continue
        if key == "editor" and isinstance(value, dict):
            out[key] = _rewrite_json(value, lambda t: author_text(names, t, "mod.json"), rewrite_keys=False)
            continue
        out[AUTHOR_KEYS.get(key, key)] = _rewrite_json(value, lambda t: author_text(names, t, "mod.json"))
    out["snapmap-plus"] = {"salt": s}
    return out


# --------------------------------------------------------------------------------------------- Lua -----------------

# the script API's renames (R-NM1); a call and a method spelled as before are rewritten, whole identifiers only
LUA_RENAMES = {
    "fx": "play_effect", "fx_move": "move_effect", "fx_stop": "stop_effect", "fx_hard_stops": "end_effects_at_once",
    "cvar": "console_variable", "anim_valid": "animation_fits", "anim_force_via": "force_animation_via",
    "anim_current": "current_animation", "anim_event": "animation_event", "anim_finished": "animation_finished",
    "anim_force": "force_animation", "anim_state": "animation_state", "nav_ground": "ground_below",
    "set_pos": "set_position", "event_args": "event_arguments",
}
# methods only (a bare global of these names is a different thing)
LUA_METHOD_RENAMES = {"pos": "position", "def": "definition", "event": "run_event", "post": "queue_event"}


def rename_lua(text: str, renames: dict[str, str] | None = None, methods: dict[str, str] | None = None) -> str:
    """The script API's renames applied to a Lua text: a global call `name(` and a method call `x:name(`. A field
    call `x.name(` is the script's own table and is left alone, except `on.anim(` (the API's event table)."""
    renames = LUA_RENAMES if renames is None else renames
    methods = LUA_METHOD_RENAMES if methods is None else methods

    def call(m: re.Match) -> str:
        pre, name = m.group(1), m.group(2)
        if pre == ".":
            return m.group(0)
        if pre == ":":
            new = methods.get(name) or renames.get(name)
            return pre + new if new else m.group(0)
        return pre + renames[name] if name in renames else m.group(0)

    text = re.sub(r"(^|[^A-Za-z0-9_.:]|[.:])([A-Za-z_][A-Za-z0-9_]*)(?=\s*\()", call, text, flags=re.M)
    return re.sub(r"(?<![A-Za-z0-9_.])on\.anim(?=\s*\()", "on.animation", text)


_LOOK_KEY = re.compile(r"\A(\s*\{\s*)look(\s+(?:layered|particle)\b)", re.I)


def material_type_key(text: str) -> str:
    """A Graphics SDK material's first key as it is now spelled: `look layered` / `look particle` -> `type ...`."""
    return _LOOK_KEY.sub(lambda m: m.group(1) + "type" + m.group(2), text, count=1)


# --------------------------------------------------------------------------------------------- banks ---------------

def fnv1_32(text: str) -> int:
    """Wwise's id of a name: 32-bit FNV-1 (multiply, then xor) of the lower-cased bytes (modbundle.c sh_mb_fnv1_lower)."""
    h = 2166136261
    for b in text.lower().encode("ascii"):
        h = (h * 16777619) & 0xFFFFFFFF
        h ^= b
    return h


def bank_events(data: bytes, mapping: dict[int, int]) -> tuple[bytes, int]:
    """The bank with every HIRC Event id in ``mapping`` rewritten (modserve.c sh_modserve_bank_events); the count."""
    out = bytearray(data)
    at, hits = 0, 0
    while at + 8 <= len(out):
        tag = bytes(out[at:at + 4])
        size = int.from_bytes(out[at + 4:at + 8], "little")
        if size > len(out) - at - 8:
            break
        if tag == b"HIRC" and size >= 4:
            end, o = at + 8 + size, at + 12
            for _ in range(int.from_bytes(out[at + 8:at + 12], "little")):
                if o + 5 > end:
                    break
                body = int.from_bytes(out[o + 1:o + 5], "little")
                if body > end - o - 5:
                    break
                if out[o] == 4 and body >= 4:
                    eid = int.from_bytes(out[o + 5:o + 9], "little")
                    if eid in mapping:
                        out[o + 5:o + 9] = mapping[eid].to_bytes(4, "little")
                        hits += 1
                o += 5 + body
        at += 8 + size
    return bytes(out), hits


def sound_event_ids(salt: str, leaves) -> dict[int, int]:
    """Served id -> author id of each sound decl's event: the engine posts play_<leaf>_<salt> for the decl
    mods/<salt>/.../<leaf>_<salt>, which the author's bank names play_<leaf> (modbundle_scan.c sh_mb_sound_event)."""
    return {fnv1_32(f"play_{leaf}_{salt}"): fnv1_32(f"play_{leaf}") for leaf in leaves}


def author_bank(data: bytes, salt: str, leaves, where: str) -> bytes:
    """A bank of the engine's layout (events play_<leaf>_<salt>) as the author writes it (events play_<leaf>); the
    product maps them back at serve, so the engine is handed the same bytes. Refuses an author id another event of
    the bank already holds."""
    mapping = sound_event_ids(salt, leaves)
    out, _ = bank_events(data, mapping)
    back, _ = bank_events(out, {v: k for k, v in mapping.items()})
    if back != data:
        raise AuthoringError(f"{where}: an event of the bank already has the id of one of the mod's sounds without "
                             f"the namespace; rename that sound")
    return out


# --------------------------------------------------------------------------------------------- a folder ------------

TEXT_EXTS = (".decl",)


def is_engine_folder(folder: Path) -> bool:
    return (Path(folder) / "assets").is_dir()


def translate_folder(src: Path, dst: Path, *, lua: bool = True, flat_strings: bool = False,
                     shared_tabs: dict[str, str] | None = None, author_defaults: dict | None = None) -> dict:
    """Write the author's layout of the engine-layout mod folder `src` (mod.json and assets/) into `dst` (created;
    must not exist). Returns a summary: files by folder, texts rewritten, the salt."""
    src, dst = io_path(Path(src)), io_path(Path(dst))
    doc = json.loads((src / "mod.json").read_text(encoding="utf-8-sig"))
    salt = (doc.get("snapmap-plus") or {}).get("salt")
    if not salt:
        raise AuthoringError(f"{src}: mod.json has no salt; build it once with Snapmap+ first")
    if dst.exists():
        raise AuthoringError(f"{dst} exists already")
    dst.mkdir(parents=True)
    assets = src / "assets"
    files: list[tuple[str, str]] = []                       # (request, author path)
    for p in sorted(assets.rglob("*")):
        if p.is_file():
            req = p.relative_to(assets).as_posix()
            ap = author_path(salt, req)
            if ap.startswith("native/") and (f"mods/{salt}/" in req.lower() or req.lower().startswith("mods/")):
                raise AuthoringError(f"assets/{req}: the mod's own file at an engine path the author layout has no "
                                     f"folder for")
            files.append((req, ap))
    names = ModNames(salt)
    for _, ap in files:
        names.add(ap)
    for lang in (doc.get("strings") or {}).values():
        if isinstance(lang, dict):
            for k in lang:
                if k.startswith(salt + "_"):
                    names.own_keys.add(k[len(salt) + 1:])
    seen: dict[str, str] = {}
    texts = 0
    by_folder: dict[str, int] = {}
    tiles, tabs = {}, {}
    for req, ap in files:
        key = ap.lower()
        if key in seen:
            raise AuthoringError(f"assets/{req} and assets/{seen[key]} land on one author path {ap}")
        seen[key] = req
        if engine_request(salt, ap) != req.lower():
            raise AuthoringError(f"assets/{req}: its author path {ap} does not map back")
        out = dst / ap
        data = (assets / req).read_bytes()
        if ap.endswith(TEXT_EXTS):
            text = data.decode("latin-1")
            new = author_text(names, text, ap)
            if ap.startswith("materials/"):
                new = material_type_key(new)
            if new != text:
                texts += 1
            data = new.encode("latin-1")
        elif ap.startswith("sounds/") and ap.endswith(".bnk"):
            data = author_bank(data, salt, sorted({x.rsplit("/", 1)[-1] for x in names.sounds}), ap)
        elif lua and ap.endswith(".lua"):
            text = data.decode("utf-8")
            new = rename_lua(text)
            data = new.encode("utf-8")
        if ap.startswith("decls/snapeditorentitydef/") and ap.endswith(".decl"):
            root = decltext.parse(data.decode("latin-1"))
            edit = {k: decltext.unquote(root.scalar("edit", k)) for k in
                    ("entityDef", "displayNameTag", "displayDescriptionTag", "previewImage", "categoryNameTag")}
            entity = edit["entityDef"]
            if isinstance(entity, str) and entity.startswith("entities/"):
                tile_id = ap.removeprefix("decls/snapeditorentitydef/").removesuffix(".decl")
                template = f"editor/templates/{tile_id}.decl"
                tile = {"entity": entity, "template": template}
                for native, field in (("displayNameTag", "title"), ("displayDescriptionTag", "description")):
                    key = edit.get(native)
                    if isinstance(key, str) and re.fullmatch(r"#str_[a-zA-Z0-9_]+", key):
                        tile[field] = key[5:]
                if edit.get("previewImage"):
                    tile["icon"] = edit["previewImage"]
                tag = (edit.get("categoryNameTag") or "").removeprefix("#str_")
                if shared_tabs and tag in shared_tabs:
                    tile["tab"] = shared_tabs[tag]
                    tabs[tile["tab"]] = {"title": tag}
                tiles[tile_id] = tile
                out = dst / template
        if re.match(r"native/generated/decls/(?:snapeditor|snappropertyinspector|snappalette)[^/]*/", ap) and "/mods/" not in ap and ap.endswith(".decl"):
            out = dst / "editor" / ap
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        top = ap.split("/", 1)[0]
        by_folder[top] = by_folder.get(top, 0) + 1
    descriptor = author_modjson(names, doc)
    catalogs = {}
    codes = {stem: code for code, stem in LANGUAGES.items()}
    for lang, table in descriptor.pop("strings", {}).items():
        code = codes.get(lang.lower(), lang)
        if not re.fullmatch(r"[a-z]{2,3}(?:-(?:[A-Z]{2}|[0-9]{3}|[A-Z][a-z]{3}))*", code) or Path(code + ".json").is_reserved():
            raise AuthoringError(f"invalid catalog language {lang!r}")
        target = catalogs.setdefault(code, {})
        for key, value in table.items():
            if key in target and target[key] != value:
                raise AuthoringError(f"conflicting {code} translations for {key}")
            target[key] = value
    if flat_strings and catalogs:
        flat = {}
        for code in sorted(catalogs, key=lambda c: (c != "en", c)):
            for key, value in catalogs[code].items():
                flat.setdefault(key, value)
        _write_json(dst / "editor/strings.json", flat)
    else:
        for code, table in catalogs.items():
            _write_json(dst / "editor" / "strings" / (code + ".json"), table)
    if tiles:
        layout = {"tiles": tiles}
        if tabs:
            layout["tabs"] = tabs
        _write_json(dst / "editor" / "toybox.json", layout)
    editor_extra = descriptor.pop("editor", None)
    if isinstance(editor_extra, dict) and editor_extra:
        _write_json(dst / "editor" / "panels.json", editor_extra)
    # Existing author paths already have their folder spelling. Translating them
    # again would mark local player scripts and models as native game assets.
    modjson.write_sources(dst, {**(author_defaults or {}), **descriptor}, salt)
    return {"salt": salt, "files": len(files), "texts_rewritten": texts, "folders": dict(sorted(by_folder.items()))}


def _write_json(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_catalogs(folder: Path, descriptor: dict) -> dict:
    catalogs = dict(descriptor.get("strings") or {})
    flat = folder / "editor/strings.json"
    if flat.is_file():
        if "en" in catalogs:
            raise AuthoringError(f"two default catalogs in {folder}")
        catalogs["en"] = json.loads(flat.read_text(encoding="utf-8-sig"))
    for path in sorted((folder / "editor" / "strings").glob("*.json")):
        if path.stem in catalogs:
            raise AuthoringError(f"two catalogs for {path.stem} in {folder}")
        catalogs[path.stem] = json.loads(path.read_text(encoding="utf-8-sig"))
    return catalogs


@contextmanager
def author_destination(folder: Path):
    """Build the whole author folder privately and replace it on success."""
    research = scratch()
    folder.parent.mkdir(parents=True, exist_ok=True)
    staging = research if research.stat().st_dev == folder.parent.stat().st_dev else folder.parent
    with tempfile.TemporaryDirectory(prefix=".author-", dir=io_path(staging)) as transfer:
        work = Path(transfer) / "ready"
        yield work
        with cachefs.entry_lock(research / "author-publish"):
            cachefs.replace_dir(work, folder, rollback_parent=staging)


def translate_in_place(folder: Path, *, lua: bool = True) -> dict:
    """Write the emit's author layout, retaining the other files beside its assets."""
    folder = Path(folder)
    with author_destination(folder) as work:
        summary = translate_folder(folder, work, lua=lua)
        for extra in folder.iterdir():
            if extra.name not in ("mod.json", "assets"):
                target = work / extra.name
                if extra.is_dir():
                    shutil.copytree(extra, target)
                else:
                    shutil.copy2(extra, target)
    return summary



# --------------------------------------------------------------------------------------------- stock strings / tabs -

_BAKED_STRING_KEYS_FALLBACK: frozenset[str] = frozenset({
    "smp_render_unlock", "smp_render_unlock_help",
    "smp_grid_room_size", "smp_grid_room_modern_help", "smp_grid_room_classic_help",
    "snapentity_metacategory_unknownroot", "snapentity_metacategory_unknownroot_disp",
    "snapentity_category_unknownroot",
    "sh_category_1", "sh_timeline", "sh_timeline_desc", "sh_unknown", "sh_unknown_desc",
    "sh_bv_navigation", "sh_bv_navigation_desc",
    "smp_bounds_limit", "smp_bounds_limit_help",
})


def _fnv1a_64_lower(key: str) -> int:
    """64-bit FNV-1a of ASCII-lowercased ``key`` (strkeys.c sk_hash)."""
    h = 0xCBF29CE484222325
    for b in key.encode("latin-1"):
        if 65 <= b <= 90:
            b += 32
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


@functools.lru_cache(maxsize=1)
def _stock_string_tables() -> tuple[frozenset[str], frozenset[int]]:
    """Load the product's baked string IDs (``strids_baked.h``) and DOOM 2016 stock string key hashes
    (``strkeys_game.h``) from ``SNAPHAK_PRODUCT_ROOT``, falling back to the embedded baked set."""
    baked: set[str] = set(_BAKED_STRING_KEYS_FALLBACK)
    game_hashes: set[int] = set()
    try:
        from mounts.sdk.local_paths import resolve_local_path

        backend = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "src" / "backend"
    except RuntimeError:
        backend = None
    if backend is not None:
        baked_hdr = backend / "strids_baked.h"
        if baked_hdr.is_file():
            text = baked_hdr.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r'\{\s*"([^"]+)"\s*,', text):
                baked.add(m.group(1).lower())
        game_hdr = backend / "strkeys_game.h"
        if game_hdr.is_file():
            text = game_hdr.read_text(encoding="utf-8", errors="replace")
            game_hashes.update(int(h, 16) for h in re.findall(r"0x([0-9a-fA-F]+)ull", text))
    return frozenset(baked), frozenset(game_hashes)


def _str_row_defined(name: str) -> bool:
    """True when the row ``#str_<name>`` is one the product bakes or DOOM 2016 defines (strkeys.c sk_str). The
    game table hashes each whole key, ``#`` and prefix included."""
    baked, game_hashes = _stock_string_tables()
    return name.lower() in baked or _fnv1a_64_lower("#str_" + name) in game_hashes


def string_key_author(key: str) -> tuple[str, str]:
    """Class and name of a strings key as an author writes it (strkeys.c sh_strkey_author): ``("own", name)``
    is the mod's own string (engine row ``#str_<salt>_<name>``), ``("str", name)`` an edit of ``#str_<name>``,
    ``("raw", name)`` an edit of the whole key ``#<name>`` (``#swf_...``, ``#dlc_...``)."""
    if len(key) > 5 and key[:5].lower() == "#str_":
        name = key[5:]
        return ("str" if _str_row_defined(name) else "own", name)
    if len(key) > 1 and key[0] == "#":
        return ("raw", key[1:])
    if key:
        if _str_row_defined(key):
            return ("str", key)
        if _fnv1a_64_lower("#" + key) in _stock_string_tables()[1]:
            return ("raw", key)
    return ("own", key)


def is_stock_string_key(key: str) -> bool:
    """True when the strings key ``key``, in any form an author writes, edits a string the game or the product
    defines instead of naming one of the mod's own."""
    return bool(key) and string_key_author(key)[0] != "own"


_EDITOR_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-/")


def _editor_id_valid(value: str) -> bool:
    """editor_ids.h sh_editor_id_valid."""
    if not value or value.startswith("/") or value.endswith("/") or ".." in value or "//" in value:
        return False
    return all(c in _EDITOR_ID_CHARS for c in value)


def editor_tab_tag(salt: str, tab_id: str) -> str | None:
    """Map an author ``tab`` id to its native ``categoryNameTag`` (editor_ids.h sh_editor_tab_tag)."""
    if not tab_id or not salt:
        return None
    tag = "#str_sh_category_1" if tab_id == "snapmap-plus/custom" else tab_id
    if tag.startswith("#str_"):
        return tag if _editor_id_valid(tag[5:]) else None
    if not _editor_id_valid(tab_id):
        return None
    digest = hashlib.sha256(tab_id.encode("utf-8")).hexdigest()
    ns = "smp" if tab_id.startswith("shared/") else salt
    return f"#str_{ns}_tab_{digest}"


class EngineView:
    """What the engine is handed from a mod folder in either layout: every request, its file, and a decl's text with
    the mod's names as the engine names them (the product's reading, :func:`engine_text`). For readers of an emitted
    mod (the audit) that compare with the engine's names."""

    def __init__(self, folder: Path, *, editor_only: bool = False):
        self.root = io_path(Path(folder))
        doc = json.loads((self.root / "mod.json").read_text(encoding="utf-8-sig"))
        self.salt = (doc.get("snapmap-plus") or {}).get("salt") or ""
        self.own_keys = {
            name
            for lang in read_catalogs(self.root, doc).values()
            if isinstance(lang, dict)
            for cls, name in map(string_key_author, lang)
            if cls == "own"
        }
        self.paths: dict[str, Path] = {}
        self.tiles: dict[str, dict] = {}
        assets = self.root / "assets"
        if assets.is_dir():
            self.engine_layout = True
            base = assets / "generated/decls/snapeditorentitydef" if editor_only else assets
            for p in base.rglob("*"):
                if p.is_file():
                    self.paths[p.relative_to(assets).as_posix().lower()] = p
        else:
            self.engine_layout = False
            patches = self.root / "editor" / "native"
            for patch in patches.rglob("*.decl"):
                self.paths[patch.relative_to(patches).as_posix().lower()] = patch
            for layout in sorted((self.root / "editor").glob("*.json")):
                for name, row in json.loads(layout.read_text(encoding="utf-8-sig")).get("tiles", {}).items():
                    if "entity" not in row:
                        continue
                    request = engine_request(self.salt, f"decls/snapeditorentitydef/{name}.decl")
                    if request in self.tiles:
                        raise AuthoringError(f"duplicate editor tile {name} in {layout}")
                    self.tiles[request] = row
                    if "template" in row:
                        template = (self.root / row["template"]).resolve()
                        if not template.is_relative_to((self.root / "editor" / "templates").resolve()):
                            raise AuthoringError(f"{name} has a template outside editor/templates")
                        self.paths[request] = template
            # The Toybox audit only needs the compiled tile names and parents.
            # Do not enumerate the pack's meshes, animation clips and images.
            folders = ([self.root / "decls/snapeditorentitydef"] if editor_only else
                       (p for p in self.root.iterdir() if p.name.lower() in FOLDERS))
            for top in folders:
                if not top.is_dir():
                    continue
                for p in top.rglob("*"):
                    if p.is_file():
                        try:
                            self.paths[engine_request(self.salt, p.relative_to(self.root).as_posix())] = p
                        except AuthoringError:
                            pass

    def requests(self) -> set[str]:
        return set(self.paths) | self.tiles.keys()

    def path(self, request: str) -> Path | None:
        return self.paths.get(request.lower())

    def text(self, request: str) -> str | None:
        p = self.path(request)
        row = self.tiles.get(request.lower())
        if p is not None:
            t = p.read_text(encoding="latin-1")
        elif row is None:
            return None
        elif "base" in row:
            t = "{ edit = { } }"
        else:
            t = '{ edit = { metaCategoryNameTag = "#str_snapentity_metacategory_toybox"; categoryNameTag = "#str_sh_category_1"; } }'
        if self.engine_layout or not request.lower().endswith(".decl"):
            return t
        if row:
            root = decltext.parse(t)
            edit = root.ensure("edit")
            changed = False
            for field, parent, native in (("base", root, "inherit"), ("entity", edit, "entityDef"),
                                          ("title", edit, "displayNameTag"), ("description", edit, "displayDescriptionTag"),
                                          ("icon", edit, "previewImage")):
                if field in row:
                    value = row[field]
                    if field in ("title", "description") and not value.startswith("#str_"):
                        value = "#str_" + value
                    if decltext.unquote(parent.scalar(native)) != value:
                        parent.set(native, decltext.quote(value))
                        changed = True
            if changed:
                t = decltext.write(root)
        t = engine_text(self.salt, t, self.own_keys)
        if row and ("tab" in row or "order" in row):
            root = decltext.parse(t)
            edit = root.ensure("edit")
            changed = False
            if "tab" in row and isinstance(row["tab"], str):
                tab_tag = editor_tab_tag(self.salt, row["tab"])
                if tab_tag is not None:
                    if decltext.unquote(edit.scalar("categoryNameTag")) != tab_tag:
                        edit.set("categoryNameTag", decltext.quote(tab_tag))
                        changed = True
                    meta_tag = "#str_snapentity_metacategory_toybox"
                    if decltext.unquote(edit.scalar("metaCategoryNameTag")) != meta_tag:
                        edit.set("metaCategoryNameTag", decltext.quote(meta_tag))
                        changed = True
            if "order" in row:
                order = row["order"]
                if isinstance(order, int) and not isinstance(order, bool) and -(1 << 31) <= order < (1 << 31):
                    order_str = str(order)
                    if edit.scalar("sortPriority") != order_str:
                        edit.set("sortPriority", order_str)
                        changed = True
            if changed:
                t = decltext.write(root)
        return t

def main(argv: list[str] | None = None) -> int:
    from mounts.sdk.core.paths import output_arg

    import argparse
    ap = argparse.ArgumentParser(description="Translate an engine-layout mod folder into the author's layout.")
    ap.add_argument("src")
    ap.add_argument("dst", type=output_arg)
    ap.add_argument("--no-lua", action="store_true", help="copy scripts unchanged")
    a = ap.parse_args(argv)
    print(json.dumps(translate_folder(Path(a.src), Path(a.dst), lua=not a.no_lua), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
