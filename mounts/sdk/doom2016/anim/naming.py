"""Names the animation layer emits, with the mod salt left as a placeholder.

The converter writes templates: every name the demon owns carries the token
``{{salt}}``, which the one-shape emitter (lane TY2) replaces with the mod
folder's eight-character salt (``[a-z][a-z0-9]{7}``, modsalt.h) when it writes
the folder.  TY2 defined no token of its own, so this module defines it.

Rules (one rule per kind, so the emitter needs one substitution, nothing else):

* resource paths the demon ships (md6anim clips, the md6mesh):
  ``mods/{{salt}}/`` + the Eternal resource path;
* decl names the demon ships (md6Def, animWeb, aiPainGraph, twitchPain,
  damage, aiVoiceOver, ...): ``mods/{{salt}}/`` + the Eternal decl name with
  the Eternal type folder that some names carry (``md6def/``, ``animweb/``)
  removed, because 2016 names carry no type folder;
* Wwise event names: the Eternal event name + ``_{{salt}}`` (no ``/`` in a
  bank event; DF1 "salted events");
* sound arguments of frame commands (``ae_sound``): the full sound decl name
  ``mods/{{salt}}/`` + the Eternal event name, lower case, + ``_{{salt}}``, which is
  the decl the bank lane (``doomforge.eternal.rules.sound``) carries; the engine
  resolves that decl to the bank event ``play_<event>_{{salt}}`` (TY7);
* engine vocabulary (enum values, fxCondition, joint and tag names, laser,
  wave and weapon-slot names inside the demon's own component decls) is
  never salted.
"""
from __future__ import annotations

SALT = "{{salt}}"
PREFIX = f"mods/{SALT}/"

_TYPE_FOLDERS = ("md6def/", "animweb/")


def resource(path: str) -> str:
    return PREFIX + path


def decl(name: str) -> str:
    for folder in _TYPE_FOLDERS:
        if name.startswith(folder):
            name = name[len(folder):]
            break
    return PREFIX + name


def sound_event(name: str) -> str:
    return f"{name}_{SALT}"


def sound_decl(name: str) -> str:
    """The sound decl a frame command names for Eternal event ``name``:
    ``mods/{{salt}}/<event>_{{salt}}`` (``eternal_port.decl_name`` with the token)."""
    return f"{PREFIX}{name.lower()}_{SALT}"


def is_salted(text: str) -> bool:
    return SALT in text

