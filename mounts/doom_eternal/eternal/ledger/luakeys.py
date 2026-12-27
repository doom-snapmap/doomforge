"""Which names the Eternal behaviour library's Lua reads: per class, and in its shared code.

A converted decl is carried into the brain whole (``doomforge.eternal.rules.brain.pack``); whether a field of it
does anything depends on the library code that reads it. This scan answers that the way R-AR5's audit did by hand
(``graph_keys_unread.tsv``): a field is read when its name occurs in the code of the class that owns it
(``C.X = ...`` / ``S.X`` / ``N.X`` in ``eternal_classes.lua``, up to the next class) or anywhere in the library's
shared code (every other line of every library file: the evaluator, the attack and sync modules, the adapter, the
demon's own spec). The product SDK consumes shared decl data and hooks, but never sees the converted FSM's
class parameters. Comments do not count; names inside strings do (``p["timers_setOnTaken"]``).

It is a name test, not a proof that the value is used as Eternal uses it: the brain checker
(``doomforge.eternal.brain_check``) judges that.
"""

from __future__ import annotations

import re
from pathlib import Path

_CLASS = re.compile(r"^\s*([CSN])\.([A-Za-z_][A-Za-z0-9_]*)\s*=", re.M)
_ALIAS = re.compile(r"^[ \t]*([CSN])\.(\w+)\s*=\s*\1\.(\w+)[ \t]*$", re.M)
# a definition at the top level or the build function's own level (two spaces), not a local inside a class body
_HELPER = re.compile(r"^ {0,2}(?:local\s+function\b|function\b|local\s+[A-Za-z_][A-Za-z0-9_, ]*=|M\.[A-Za-z_][A-Za-z0-9_.]*\s*=)",
                     re.M)
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_IMPORT = re.compile(r"""\brequire\s*\(?\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]""")
_LONG_COMMENT = re.compile(r"--\[(=*)\[.*?\]\1\]", re.S)
_LINE_COMMENT = re.compile(r"--[^\n]*")


def strip_comments(text: str) -> str:
    return _LINE_COMMENT.sub("", _LONG_COMMENT.sub("", text))


class LuaKeys:
    def __init__(self, classes_lua: Path, shared: list[Path], sdk: tuple[Path, ...] = (), *, extensions=()):
        text = "\n".join(strip_comments(Path(p).read_text(encoding="utf-8"))
                         for p in (classes_lua, *extensions))
        self.by_class: dict[str, set[str]] = {}
        # the file is cut at every class assignment and every function or table definition that is not one: a
        # class's segment runs to the next cut; everything else (helpers, tables, the build function's head) is shared
        cuts = sorted([(m.start(), m.group(2)) for m in _CLASS.finditer(text)] +
                      [(m.start(), None) for m in _HELPER.finditer(text)])
        outside = [text[:cuts[0][0]]] if cuts else [text]
        for i, (start, cls) in enumerate(cuts):
            end = cuts[i + 1][0] if i + 1 < len(cuts) else len(text)
            if cls is None:
                outside.append(text[start:end])
            else:
                self.by_class.setdefault(cls, set()).update(_TOKEN.findall(text[start:end]))
        # A direct table alias runs the same handler, including its parameter reads.
        for _, name, handler in _ALIAS.findall(text):
            self.by_class.setdefault(name, set()).update(self.by_class.get(handler, ()))
        self.graph_shared = set(_TOKEN.findall("\n".join(outside)))
        for p in shared:
            if p.is_file():
                self.graph_shared.update(_TOKEN.findall(strip_comments(p.read_text(encoding="utf-8", errors="replace"))))
        self.shared = self.graph_shared.copy()
        for p in sdk:
            if p.is_file():
                self.shared.update(_TOKEN.findall(strip_comments(p.read_text(encoding="utf-8", errors="replace"))))

    def classes(self) -> set[str]:
        return set(self.by_class)

    def implemented(self, cls: str) -> bool:
        return cls in self.by_class or cls.replace("idAICondition_", "") in self.by_class

    def reads(self, cls: str | None, key: str) -> bool:
        """Whether the class's code, or the shared code, names the last name of ``key`` (``a.b.item[3]`` -> ``b``)."""
        name = leaf(key)
        if not name:
            return True
        if name in (self.graph_shared if cls is not None else self.shared):
            return True
        if cls:
            for c in (cls, cls.replace("idAICondition_", "")):
                if name in self.by_class.get(c, ()):
                    return True
        return False


def leaf(key: str) -> str:
    """The field name a key path ends with, past list positions (``timers.item[2].range`` -> ``range``;
    ``links.3`` -> ``links``)."""
    parts = [p for p in re.split(r"[.]", key) if p]
    for p in reversed(parts):
        p = re.sub(r"\[\d+\]$", "", p)
        if p and not p.isdigit() and p != "item":
            return p
    return ""


def library(lua_dir: Path, demon_lua: Path | None = None, sdk_lua: Path | None = None) -> LuaKeys:
    """The library a demon's brain runs: doomforge/eternal/lua, the demon's own lua/ folder, the product SDK."""
    lua_dir = Path(lua_dir)
    from mounts.doom_eternal.eternal.source import package_modules
    from mounts.doom_eternal.eternal.rules.brain.scripts import ETERNAL

    extensions = package_modules(Path(demon_lua).parent, lua_dir) if demon_lua else []
    shared = sorted(p for p in lua_dir.glob("*.lua") if p.name in ETERNAL and p.name != "eternal_classes.lua")
    classes = lua_dir / "eternal_classes.lua"
    if demon_lua is not None:
        shared += sorted(Path(demon_lua).rglob("*.lua"))
    sdk = ()
    if sdk_lua is not None:
        # A token in a different SDK kit or a type declaration is not a
        # consumer of this graph. Follow the brain's literal imports only.
        imports = {name for p in (classes, *extensions, *shared)
                   for name in _IMPORT.findall(strip_comments(p.read_text(encoding="utf-8")))}
        sdk = tuple(Path(sdk_lua) / (name + ".lua") for name in sorted(imports))
    return LuaKeys(classes, shared, sdk, extensions=extensions)


__all__ = ["LuaKeys", "library", "leaf", "strip_comments"]
