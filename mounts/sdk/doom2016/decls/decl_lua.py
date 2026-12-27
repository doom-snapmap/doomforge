"""Generic idDecl tree -> Lua literal emitter, with metre-to-unit rules.

Faithful by construction: every key of every block is emitted, in source order;
``num``/``item[i]`` blocks become Lua arrays (``num`` is checked, not dropped:
a mismatch is recorded as a warning); a block carrying ``className`` becomes
``{ class = "...", params = { ... } }`` so an evaluator can dispatch on the class
name; scalar text is kept verbatim (numbers keep their decl spelling, strings are
unquoted and re-escaped, ``true``/``false`` become booleans).

Units: Eternal distances are metres, DOOM 2016's are its own units (x the
Doomforge ``UNITS_PER_METRE``, doomforge.doom2016.units). A value is converted only when a ``UnitRule``
names it (class pattern + parameter path pattern); the converted number is
written with the original beside it as a comment (``--[[ Eternal 50 m ]]``).
Every other key whose name suggests a distance and that no rule converts is
reported in ``Emitter.suspects`` so a missing rule cannot pass silently.
"""

from __future__ import annotations

import dataclasses
import re

from mounts.sdk.core.decl import iddecl_text as t

from mounts.sdk.doom2016.units import UNITS_PER_METRE

_NUM = re.compile(r"^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LUA_KEYWORDS = {
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if", "in",
    "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while",
}
_SUSPECT = re.compile(r"(range|radius|distance|diameter|height|width|offset|size|threshold)", re.I)


@dataclasses.dataclass(frozen=True)
class UnitRule:
    """Convert metres to units where ``cls`` matches the owning class and ``path`` the param path."""

    cls: str      # regex over the owning className ("" when the value has no class context)
    path: str     # regex over the dot path inside the class's params (full match)

    def matches(self, cls: str, path: str) -> bool:
        return re.fullmatch(self.cls, cls or "") is not None and re.fullmatch(self.path, path) is not None


# The metre-valued FSM parameters (SC1 3.5.1, TY4 A section 3). Angles, seconds and counts stay.
FSM_UNIT_RULES = (
    UnitRule(r"(idAICondition_)?Shared_EnemyInRangeAndAngle", r"(range|verticalRange)\.(minRange|maxRange)"),
    UnitRule(r"(idAICondition_)?Shared_IsEnemyInRadius", r"radius"),
    UnitRule(r"idShared_MoveToward(Enemy|Entity)", r"arrivalRadius"),
    UnitRule(r"Shared_TargetDistanceFilter", r"pathLengthRange\.(minRange|maxRange)"),
    UnitRule(r"idAISnippet_ExtendedSense_StartBoundsQueries", r"diameter"),
    UnitRule(r"Shared_ReachedViablePosition", r"boundsTraceSize"),
    UnitRule(r"Shared_ChargeMelee", r"range"),
)
# Attack graph distances (TY4 A 4.5 to 4.7).
ATTACKGRAPH_UNIT_RULES = (
    UnitRule(r".*", r"(.*\.)?(distanceRange|distanceRange_absolute)\.(minRange|maxRange)"),
)
# Positioning parms (TY4 A section 5).
POSITIONING_UNIT_RULES = (
    UnitRule(r".*", r"(.*\.)?(minEnemyPathDistance|minDistanceFromEnemy|maxDistanceFromEnemy|"
                    r"minOptimalDistanceFromEnemy|maxOptimalDistanceFromEnemy|desiredFiringSolutionOffset|"
                    r"desiredFiringSolutionRadius)"),
)


def lua_string(s: str) -> str:
    out = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return '"' + out + '"'


def lua_key(k: str) -> str:
    if _IDENT.match(k) and k not in _LUA_KEYWORDS:
        return k
    return "[" + lua_string(k) + "]"


def scalar(text: str):
    """Decl scalar text -> (kind, value, original text); kind is 'str', 'num' or 'bool'."""
    v = text.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return "str", v[1:-1], v
    if v in ("true", "false"):
        return "bool", v == "true", v
    if _NUM.match(v):
        return "num", v, v
    return "str", v, v          # bare identifiers are kept as strings, verbatim


def is_array(node: t.Node) -> bool:
    kids = node.children or []
    return any(k.key == "num" for k in kids) and all(k.key == "num" or k.key.startswith("item[") for k in kids)


def array_items(node: t.Node):
    items = [k for k in node.children if k.key.startswith("item[")]
    items.sort(key=lambda k: int(k.key[5:-1]))
    return items


def class_of(node: t.Node):
    if node.children is None:
        return None
    for k in node.children:
        if k.key == "className" and k.children is None:
            return scalar(k.value)[1]
    return None


class Emitter:
    """Turns decl nodes into Lua literal text; collects warnings, suspects and unit conversions."""

    def __init__(self, rules=(), source="Eternal"):
        self.rules = tuple(rules)
        self.source = source
        self.warnings: list[str] = []
        self.suspects: set[tuple[str, str]] = set()
        self.conversions: list[tuple[str, str, str, str]] = []   # (class, path, metres, units)

    def scalar_text(self, text: str, cls: str, path: str) -> str:
        kind, val, orig = scalar(text)
        if kind == "bool":
            return "true" if val else "false"
        if kind == "str":
            return lua_string(val)
        for r in self.rules:
            if r.matches(cls, path):
                units = float(val) * UNITS_PER_METRE
                s = ("%.4f" % units).rstrip("0").rstrip(".")
                if s in ("-0", ""):
                    s = "0"
                self.conversions.append((cls, path, orig, s))
                return "%s --[[ %s %s m ]]" % (s, self.source, orig)
        leaf = path.rsplit(".", 1)[-1]
        if _SUSPECT.search(leaf):
            self.suspects.add((cls or "-", path))
        return val

    def value(self, node: t.Node, cls: str, path: str, ind: int) -> str:
        if node.children is None:
            return self.scalar_text(node.value, cls, path)
        if class_of(node) is not None:
            return self.class_obj(node, ind)
        if is_array(node):
            items = array_items(node)
            num = next((k for k in node.children if k.key == "num"), None)
            if num is not None and str(len(items)) != num.value.strip():
                self.warnings.append("%s %s: num=%s, %d items written (the rest are default elements, {})" % (cls, path, num.value.strip(), len(items)))
            # Eternal's decl writer omits an item that equals the element type's default, and the
            # reader default-constructs every index below num: an absent item[i] is a default
            # element, emitted as {} at its own position (index order is kept).
            by_index = {int(it.key[5:-1]): it for it in items}
            try:
                count = int(num.value.strip()) if num is not None else 0
            except ValueError:
                count = 0
            count = max(count, (max(by_index) + 1) if by_index else 0)
            parts = [self.value(by_index[i], cls, path + "[]", ind + 1) if i in by_index else "{}"
                     for i in range(count)]
            if not parts:
                return "{}"
            if all(it.children is None for it in items) and sum(len(p) for p in parts) < 90 \
                    and "--" not in "".join(parts):
                return "{ " + ", ".join(parts) + " }"
            pad = "  " * (ind + 1)
            return "{\n" + ",\n".join(pad + p for p in parts) + ",\n" + "  " * ind + "}"
        return self.block(node.children, cls, path, ind)

    def block(self, children, cls: str, path: str, ind: int, skip=()) -> str:
        kids = [k for k in children if k.key not in skip]
        if not kids:
            return "{}"
        pad = "  " * (ind + 1)
        lines = []
        seen = set()
        for k in kids:
            if k.key in seen:
                self.warnings.append("%s %s: duplicate key %s" % (cls, path, k.key))
            seen.add(k.key)
            sub = (path + "." + k.key) if path else k.key
            lines.append("%s%s = %s," % (pad, lua_key(k.key), self.value(k, cls, sub, ind + 1)))
        one = " ".join(l.strip() for l in lines)
        if len(one) < 100 and "\n" not in one and "--" not in one:
            return "{ " + one.rstrip(",") + " }"
        return "{\n" + "\n".join(lines) + "\n" + "  " * ind + "}"

    def class_obj(self, node: t.Node, ind: int) -> str:
        """``{ className = X; object = {...} }`` -> ``{ class = "X", params = {...} }`` (other keys kept)."""
        c = class_of(node)
        obj = None
        extra = []
        for k in node.children:
            if k.key == "className":
                continue
            if k.key == "object" and k.children is not None and obj is None:
                obj = k
            else:
                extra.append(k)
        params = self.block(obj.children, c, "", ind + 1) if obj is not None else "{}"
        s = "{ class = %s, params = %s" % (lua_string(c), params)
        if extra:
            s += ", decl_extra = " + self.block(extra, c, "", ind + 1)
        return s + " }"
