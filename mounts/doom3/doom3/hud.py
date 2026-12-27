"""Extract the retail Doom 3 visor into an author folder.

Pass the first two results of material._catalog(mount) to emit_hud. The Lua
module is data only. layouts[active].order gives paint order, windows are
keyed by their original names and rects are parent-local in Desktop units.
Use abs(width/height) and the mirror flags for drawing. GUI expressions use
milliseconds and material expressions use seconds. No GUI script is executed.
"""

from __future__ import annotations

from pathlib import Path
import re

from mounts.sdk.doom2016.decls.decl_lua import lua_key, lua_string
from . import hud_font, hud_material, material, read, sound


_GUI = "guis/hud.gui"
_VECTORS = {"rect", "matcolor", "forecolor", "backcolor", "bordercolor", "shear"}
# neo/game/PlayerView.cpp binds these by name outside the GUI. AddBloodSpray
# is disabled in retail; preserve its asset without inventing a trigger.
_VIEW = ("armorvieweffect", "textures/decals/tunnel", "textures/decals/bloodspray")


def _expand(mount, name, includes, parents=()):
    if name in parents:
        raise ValueError(f"Recursive Doom 3 HUD include {name}")

    def expand_file(match):
        path = read.key(match[1])
        includes.append(path)
        return _expand(mount, path, includes, (*parents, name))

    return re.sub(r'(?im)^[ \t]*#include\s+"([^"]+)"', expand_file, read.uncomment(mount.text(name)))


def _value(text):
    text = text.strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?(?:\d+\.\d*|\.\d+)", text):
        return float(text)
    if re.fullmatch(r'"[^"]*"', text):
        return text[1:-1]
    return text  # Preserve expressions including quoted GUI variable names.


def _vector(text, size=4, separator=","):
    values = [_value(v) for v in text.split(separator)]
    if len(values) != size:
        raise ValueError(f"Expected {size} components in HUD vector {text!r}")
    return values


def _command(line):
    op, args = line.split(None, 1)
    if not re.fullmatch(r'(?:"[^"]*"\s*)+;?', args):
        raise ValueError(f"Invalid Doom 3 HUD command {line}")
    fields = re.findall(r'"([^"]*)"', args)
    if op == "transition":
        target, start, end, ms, *ease = fields
        result = dict(op=op, target=target, start=_vector(start, separator=None),
                      end_value=_vector(end, separator=None), ms=int(ms))
        if ease:
            result["accel"], result["decel"] = map(float, ease)
        return result
    if op == "set":
        target, value = fields
        field = target.lower().split("::")[-1]
        if field in _VECTORS and not value.startswith("$"):
            value = _vector(value, separator=None)
        elif field != "text":
            value = _value(value)
        return dict(op=op, target=target, value=value)
    if op == "resetTime":
        return dict(op=op, target=fields[0] if len(fields) == 2 else "", ms=int(fields[-1]))
    if op == "localSound":
        return dict(op=op, shader=fields[0].lower())
    raise ValueError(f"Unknown Doom 3 HUD command {line}")


def _property(window, key, value):
    key = key.lower()
    if key in _VECTORS:
        window[key] = _vector(value, 2 if key == "shear" else 4)
        if key == "rect":
            for axis, size in zip(("x", "y"), window[key][2:]):
                window["mirror_" + axis] = isinstance(size, (float, int)) and size < 0
    elif key in ("float", "definevec4"):
        symbol, initial = value.split(None, 1)
        variables = window.setdefault("variables", {})
        variables[_value(symbol)] = _vector(initial) if key == "definevec4" else _value(initial.strip('"'))
    else:
        window[key] = _value(value)


def parse_gui(text):
    """Read expanded retail windowDefs and event blocks, preserving nested if/else and duplicate times."""
    # One property/command per line. Braces can be on the next line or
    # surround an else. A quoted string can contain delimiter characters.
    tokens = iter(t.strip() for t in re.findall(r'(?:[^"\n{}]|"[^"\n]*")+|[{}]', text) if t.strip())
    windows = {}

    def expect(token):
        if next(tokens, None) != token:
            raise ValueError(f"Expected {token!r} in Doom 3 HUD")

    def commands():
        expect("{")
        result = []
        for line in tokens:
            if line == "}":
                return result
            if line == "else":
                result[-1]["otherwise"] = commands()
            elif re.match(r"if\s*\(", line):
                result.append(dict(op="if", condition=line[2:].strip(), commands=commands()))
            else:
                result.append(_command(line))
        raise ValueError("Unclosed Doom 3 HUD event")

    def window(header, parent):
        kind, name = header.split()
        if kind.lower() != "windowdef" or name in windows:
            raise ValueError(f"Invalid or duplicate HUD window {header}")
        expect("{")
        windows[name] = row = dict(parent=parent, events=[])
        for line in tokens:
            if line == "}":
                if "rect" not in row:
                    raise ValueError(f"Missing rect for HUD window {name}")
                return
            key, value = line.split(None, 1)
            if key.lower() == "windowdef":
                window(line, name)
            elif key.lower() == "ontime":
                row["events"].append(dict(ms=int(value), commands=commands()))
            elif key.lower() == "onnamedevent":
                row["events"].append(dict(name=value, commands=commands()))
            else:
                _property(row, key, value)
        raise ValueError(f"Unclosed Doom 3 HUD window {name}")

    window(next(tokens, ""), "")
    expect(None)
    return dict(order=list(windows), windows=windows)


def _commands(commands):
    for cmd in commands:
        yield cmd
        if cmd["op"] == "if":
            yield from _commands(cmd["commands"])
            yield from _commands(cmd.get("otherwise", ()))


def _layout(mount):
    includes = []
    text = _expand(mount, _GUI, includes)
    layout = parse_gui(text)
    layout["includes"] = includes
    layout["archive"] = mount.archive(_GUI)
    # The two player defs assign different weapons to the same GUI slot.
    xp = "guis/d3xp-weapons.pd" in includes
    path, entity = ("def/d3xp-player.def", "player_base_d3xp_sp") if xp else ("def/player.def", "player_base")
    player = read.entities(mount.text(path))[entity]
    layout["weapons"] = {player["def_weapon" + match[1]]: name for name in layout["order"]
                         if (match := re.fullmatch(r"WeapIcon(\d+)", name, re.I))}
    return layout, text


def _strings(mount, keys):
    result = {}
    for name in mount.names:
        if name.startswith("strings/english") and name.endswith(".lang"):
            for key, value in re.findall(r'"(#str_\d+)"\s+"((?:\\.|[^"\\])*)"', mount.text(name)):
                if key in keys:
                    result[key] = value
    if missing := keys - result.keys():
        raise ValueError(f"Missing English Doom 3 HUD strings {sorted(missing)}")
    return result


def _tables(mount, tables, text):
    keys = set(re.findall(r"\b(\w+)\s*\[", text.lower()))
    values = {k: tables[k] for k in sorted(keys)}
    # The shared material catalog stores samples only. Retain the addressing
    # and interpolation flags as well (e.g. the damage tunnel clamps).
    flags = {}
    for path in mount.names:
        if path.endswith(".mtr"):
            for key, modes in re.findall(r"\btable\s+(\w+)\s*\{\s*((?:(?:clamp|snap)\s*)+)\{",
                                         read.uncomment(mount.text(path)).lower()):
                if key in keys:
                    flags[key] = {mode: True for mode in modes.split()}
    return values, flags


def _sounds(mount, names):
    """Document actual sample paths. The weapon bank owns Soul Cube ready."""
    shaders = sound._shaders(mount, names)
    result = {}
    for name in sorted(names):
        if name in shaders:
            files = shaders[name].files
        elif name.endswith((".ogg", ".wav")):
            files = [name]
        elif name == "guisounds_powerup":
            # hud_powerup.pd names it but no retail sndshd defines it.
            result[name] = dict(undeclared=True)
            continue
        else:
            raise ValueError(f"No Doom 3 HUD sound shader {name}")
        samples = [sound.sample_path(mount, path) for path in files]
        result[name] = dict(samples=samples, archives=[mount.archive(p) for p in samples])
    return result


def _lua(value):
    if isinstance(value, dict):
        return "{" + ",".join(lua_key(k) + "=" + _lua(v) for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "{" + ",".join(map(_lua, value)) + "}"
    if isinstance(value, str):
        return lua_string(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    raise TypeError(f"Invalid HUD value {value!r}")


def _gui_assets(layouts):
    names, cues, families = set(), set(), set()
    for layout in layouts.values():
        windows = layout["windows"]
        targets = {k.lower() for k in windows}
        for row in windows.values():
            if "text" in row:
                families.add(row.get("font", "fonts"))
            background = row.get("background")
            if background and not background.lower().startswith("gui::"):
                names.add(read.key(background))
        events = (event for row in windows.values() for event in row["events"])
        for event in events:
            for cmd in _commands(event["commands"]):
                if cmd["op"] == "localSound":
                    cues.add(cmd["shader"])
                elif cmd["op"] == "set" and cmd["target"].lower().endswith("::background"):
                    if cmd["target"].split("::")[0].lower() in targets:
                        names.add(read.key(cmd["value"]))
                    else:
                        # Both GUIs still set Hr::background after removing the Hr window.
                        cmd["missing_target"] = True
    return names, cues, families


def _game_assets(mount):
    """Resolve inherited damage blobs, dynamic pickup backgrounds and their cues."""
    defs = read.entities("\n".join(mount.text(p) for p in mount.names
                                   if p.startswith("def/") and p.endswith(".def")))
    damage, pickups = {}, {}
    for entity, fields in defs.items():
        if blob := fields.get("mtr_blob"):
            damage[entity] = dict(material=blob.lower(), **{
                k: _value(v) for k, v in fields.items() if k.startswith("blob_")})
        if fields.get("inv_icon") or fields.get("snd_acquire"):
            pickup = pickups[entity] = {}
            if icon := fields.get("inv_icon"):
                pickup["icon"] = read.key(icon).removesuffix(".tga")
            if cue := fields.get("snd_acquire"):
                pickup["sound"] = read.key(cue)
    slots = {}
    for layout, player in (("base", "player_base"), ("d3xp", "player_base_d3xp_sp")):
        for key, weapon in defs.get(player, {}).items():
            slot = key.removeprefix("def_weapon")
            if weapon and slot != key and slot.isdigit():
                slots[weapon] = (layout, "WeapIcon" + slot)
    return pickups, damage, defs["player_base"]["snd_soulcube_ready"].lower(), slots


def emit_hud(mount: read.Mount, catalog: dict, tables: dict, folder: Path, *, cursor=None, weapons=None) -> dict:
    """Write the visor and return the same data exported by doom3_visor_data.lua.

    An expansion replaces hud.gui entirely. Read the shadowed layout through
    its own base mount so the combined pack retains both weapon inventories.
    """
    active = mount.archive(_GUI).rpartition("/")[0] or "base"
    layouts, texts = {}, {}
    if active != "base":
        with read.Mount(mount.install) as base:
            layouts["base"], texts["base"] = _layout(base)
    layouts[active], texts[active] = _layout(mount)

    names, cues, families = _gui_assets(layouts)
    pickups, damage, ready, slots = _game_assets(mount)
    cues.add(ready)
    cues.update(p["sound"] for p in pickups.values() if "sound" in p)
    names.update(_VIEW)
    names.update(d["material"] for d in damage.values())
    names.update(p["icon"] for p in pickups.values() if "icon" in p)
    # Maps can assign icons independently of the retail item definitions.
    names.update(p[:-4] for p in mount.names if p.endswith(".tga") and
                 p.startswith(("guis/assets/hud/icons/", "guis/assets/hud/items/")))
    materials = hud_material.write_materials(mount, catalog, names, folder)
    gui = "\n".join(texts.values())
    curves, flags = _tables(mount, tables, gui + "\n" + "\n".join(catalog.get(k, "") for k in names))
    _, _, width, height = layouts[active]["windows"]["Desktop"]["rect"]
    result = dict(active=active, width=width, height=height, layouts=layouts,
                  materials=materials, tables=curves, table_flags=flags,
                  fonts=hud_font.write_fonts(mount, families, folder),
                  strings=_strings(mount, set(re.findall(r"#str_\d+", gui))),
                  sounds=_sounds(mount, cues), soulcube_ready=ready,
                  pickups=pickups, damage=damage, view=_VIEW)
    path = folder / "scripts/huds/doom3_visor_data.lua"
    path.parent.mkdir(parents=True, exist_ok=True)
    if cursor is not None:
        # Only scripts/lib is loadable via require. Keep the extractor's
        # entry path and its return value without duplicating the layout.
        result["cursor"] = cursor
        result["weapon_icons"] = {tile: slots[name] for tile, name in (weapons or {}).items()}
        path.write_text('api = 1\nowns("player_huds/doom3_visor")\nreturn require("doom3_visor_data")\n',
                        encoding="ascii", newline="\n")
        path = folder / "scripts/lib" / path.name
        path.parent.mkdir(parents=True, exist_ok=True)
    fields = (f"{key}={_lua(value)}" for key, value in result.items())
    path.write_text("return {\n" + ",\n".join(fields) + "\n}\n", encoding="utf-8", newline="\n")
    return result


def emit_theme(mount, folder, cursor, weapons):
    """Bundle a selectable visor with the arsenal, independently of any placed weapon."""
    catalog, tables, _ = material._catalog(mount)
    data = emit_hud(mount, catalog, tables, folder, cursor=cursor, weapons=weapons)
    script = "scripts/huds/doom3_visor.lua"
    (folder / script).write_text(Path(__file__).with_name("visor_hud.lua").read_text(encoding="utf-8"),
                                 encoding="utf-8", newline="\n")
    return {
        "player_huds": [dict(id="doom3_visor", name="DOOM 3 UAC Visor", script=script,
                             description="UAC combat visor with curved armor and ammo displays, radio and objectives.")],
        "crosshairs": [dict(id="doom3_combat", name="DOOM 3 Combat Reticle", size=48,
                            material="materials/d3_combat")],
        "fonts": [dict(id=stem, name="DOOM 3 " + stem[3:].title(), file=f"fonts/{stem}.json")
                  for stem in data["fonts"].values()],
    }
