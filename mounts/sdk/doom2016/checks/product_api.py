"""The API conformance check: every Snapmap+ script call an emitted mod's scripts make exists in the product.

R-AR6b found the SDK adapter calling ``fx`` and ``fx_stop``, which Snapmap+ never had; every call failed silently
inside a ``pcall``. The product's runtime now stops a mod on such a call (its API guard); this check finds them offline,
before the game runs the mod (docs/PLATFORM.md, "Correct on the first port").

Two readings, neither kept as a second list:

- **The product's catalogue** uses build/script_api.json, or the module JSON and kind accessors in an
  unbuilt checkout. Runtime-only registrations, sandbox libraries and vector methods come from C.
- **The scripts' references** (``references``): a Lua tokenizer with block scopes. A name that is no local in scope
  and not a table field is a global: read, or set when it is assigned. ``x:name(`` is a method call; ``function
  x:name`` / ``x.name = function`` / ``{ name = function`` define one. ``rawget(_G, "name")`` probes a global by name.
  An entity call is also asked for by name: a probe on an entity receiver (``e.name == nil``, ``type(e.name)``),
  a string index (``e["name"]``), and a row of a table of calls (``{ name = "x", kind = "method" }``
  read back as ``e[row.name]``, the pattern R-LV8 found stopping every sync kill: dcccd9796).

A finding (``check``): a global the scripts read or probe that is neither a catalogue global nor set by any of the
scripts, a method call whose name is neither a catalogue method, a method the scripts or the product's SDK
libraries define, nor one of Lua's string methods, and an entity call asked for by name that is no catalogue method
(the guard stops a mod at the read of such a key as at the call). The check cannot tell an entity from a Lua table, so a method a
Lua table defines under a product method's name passes (stated, not hidden).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------------------- the product's catalogue

# Lua 5.4's own libraries (the language, not the product's API): what each opens in a state
LUA_LIBS = {
    "LUA_GNAME": ("assert collectgarbage dofile error getmetatable ipairs load loadfile next pairs pcall print rawequal "
                  "rawget rawlen rawset require select setmetatable tonumber tostring type warn xpcall _G _VERSION"),
    "LUA_STRLIBNAME": "string", "LUA_TABLIBNAME": "table", "LUA_MATHLIBNAME": "math", "LUA_UTF8LIBNAME": "utf8",
    "LUA_COLIBNAME": "coroutine", "LUA_IOLIBNAME": "io", "LUA_OSLIBNAME": "os", "LUA_DBLIBNAME": "debug",
    "LUA_LOADLIBNAME": "package",
}
# The receivers an entity call is asked for on by name: the SDK's spelling of an entity (e, self, a target, a helper
# body). A probe or a string index on another table is that table's own business and is not read as an entity call.
ENTITY_NAMES = frozenset("e ent entity target helper victim owner demon".split())
# Lua's string methods (s:format(...) calls them through the string metatable)
STRING_METHODS = frozenset("byte char dump find format gmatch gsub len lower match pack packsize rep reverse sub unpack "
                           "upper".split())


@dataclass
class Catalogue:
    globals: set[str] = field(default_factory=set)
    methods: set[str] = field(default_factory=set)
    sources: list[str] = field(default_factory=list)
    fields: dict[str, set[str]] = field(default_factory=dict)
    hooks: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.globals and self.methods)


def _strip_c_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)


def _sdk_words(product: Path) -> dict[str, str]:
    f = product / "src" / "backend" / "sdkwords.h"
    if not f.is_file():
        return {}
    return dict(re.findall(r'X\((\w+),\s*"([^"]*)"\)', f.read_text(encoding="utf-8", errors="replace")))


def _table_rows(text: str, table: str) -> list[tuple[str | None, str]]:
    """The rows of the C array `table[] = { ... };`: (kind constant or None, name literal)."""
    m = re.search(r"\b" + re.escape(table) + r"\s*\[\s*\]\s*=\s*\{(.*?)\n\s*\};", text, flags=re.S)
    if not m:
        return []
    rows = []
    for row in re.findall(r"\{([^{}]*)\}", m.group(1)):
        km = re.match(r"\s*(SH_SCRIPT_API_GLOBAL|SH_SCRIPT_API_METHOD)\s*,\s*\"([^\"]+)\"", row)
        nm = re.match(r"\s*\"([^\"]+)\"", row)
        if km:
            rows.append((km.group(1), km.group(2)))
        elif nm:
            rows.append((None, nm.group(1)))
    return rows


def _api_rows(text: str) -> list[tuple[str, str]]:
    """Rows of generated `sh_script_api_row ...[] = { ... };` tables: (form, name)."""
    rows: list[tuple[str, str]] = []
    for body in re.findall(r"\bsh_script_api_row\s+\w+\s*\[\s*\]\s*=\s*\{(.*?)\n\s*\};", text, flags=re.S):
        for row in re.findall(r"\{([^{}]*)\}", body):
            m = re.match(
                r'\s*"([^"]+)"\s*,\s*[^,]+\s*,\s*(SH_SCRIPT_API_GLOBAL|SH_SCRIPT_API_METHOD)\b',
                row,
            )
            if m:
                rows.append((m.group(2), m.group(1)))
    return rows


def _global_namespaces(text: str) -> list[str]:
    """Global namespace names in `SH_API_NAMESPACES[...] = { { "name", 1, ... }, ... };`."""
    m = re.search(r"\bSH_API_NAMESPACES\s*\[[^\]]*\]\s*=\s*\{(.*?)\n\s*\};", text, flags=re.S)
    if not m:
        return []
    names: list[str] = []
    for row in re.findall(r"\{([^{}]*)\}", m.group(1)):
        nm = re.match(r'\s*"([^"]+)"\s*,\s*(\d+)\b', row)
        if nm and int(nm.group(2)):
            names.append(nm.group(1))
    return names


def _schema(product: Path, cat: Catalogue) -> bool:
    built = product / "build/script_api.json"
    modules = product / "src/sdk/api"
    paths = [built] if built.is_file() else sorted(modules.glob("*/*.json"))
    documents = []
    namespaces = {}
    for path in paths:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        documents.append(doc)
        cat.sources.append(path.relative_to(product).as_posix())
        for ns in doc.get("namespaces", []):
            key = ns["name"]
            namespaces[key] = ns
            if ns.get("global"):
                cat.fields.setdefault(key, set()).update(member["name"] for member in ns.get("fields", []))
        # The generator synthesizes singleton accessors from kinds/<module>.json.
        for kind in doc.get("kinds", []):
            if kind.get("singleton") and kind.get("accessor"):
                module = kind.get("module", path.stem)
                cat.fields.setdefault(module, set()).add(kind["accessor"])

    for doc in documents:
        for row in doc.get("api", []):
            form, name = row["form"], row["name"]
            if form == "global":
                cat.globals.add(name)
            elif form == "method":
                cat.methods.add(name)
            elif form == "hook":
                cat.hooks.add(name)
                cat.fields.setdefault("on", set()).add(name)
            elif form == "field":
                owner, member = name.split(".", 1)
                ns = namespaces.get(owner, {})
                if ns.get("call") == ":":
                    cat.methods.add(member)
                elif ns.get("global", True):
                    cat.fields.setdefault(owner, set()).add(member)
    if documents:
        cat.fields.setdefault("on", set()).update(("add", "list", "unhook"))
        cat.fields.setdefault("store", set()).update(("mod", "map", "player"))
        cat.globals.update(cat.fields)
    return bool(documents)


def catalogue(product: Path) -> Catalogue:
    """Use built schema in preference to source rows, plus runtime-only registrations."""
    product = Path(product)
    src = product / "src/backend/script"
    cat = Catalogue()
    base = src / "script_lib_base.c"
    if base.is_file():
        _base_library(_strip_c_comments(base.read_text(encoding="utf-8")), cat)
        cat.sources.append(base.relative_to(product).as_posix())
    schema = _schema(product, cat)
    words = _sdk_words(product)
    kinds = {"SH_SCRIPT_API_GLOBAL": cat.globals, "SH_SCRIPT_API_METHOD": cat.methods}
    files = {*src.rglob("*.c"), *src.rglob("vec3.h")}
    if not schema:
        files.update(src.rglob("*.gen.h"))
    for f in sorted(files):
        if f.name.endswith(".gen.c") and schema:
            continue
        text = _strip_c_comments(f.read_text(encoding="utf-8", errors="replace"))
        found = False
        if f.name in {"vec3.h", "script_lib_vec3.c"}:
            for body in re.findall(r'\b\w*methods\w*\s*\[\s*\]\s*=\s*\{(.*?)\};', text, re.S):
                cat.methods.update(n for n in re.findall(r'\{\s*"(\w+)"', body) if not n.startswith("__"))
                found = True
        if not schema:
            for row_kind, row_name in _api_rows(text):
                kinds[row_kind].add(row_name)
                found = True
            for ns in _global_namespaces(text):
                cat.globals.add(ns)
                found = True
        for kind, name in re.findall(r"sh_script_api_add\(\s*([\w\[\].]+)\s*,\s*([^,]+?)\s*,", text):
            if kind == "int kind":
                continue
            lit = re.fullmatch(r'"([^"]+)"', name)
            word = re.fullmatch(r"SDK_W\((\w+)\)", name)
            table = re.fullmatch(r"(\w+)\[\w+\]\.name", name)
            if lit and kind in kinds:
                kinds[kind].add(lit.group(1))
                found = True
            elif word and kind in kinds and word.group(1) in words:
                kinds[kind].add(words[word.group(1)])
                found = True
            elif table:
                for row_kind, row_name in _table_rows(text, table.group(1)):
                    target = kinds.get(row_kind or kind)
                    if target is not None:
                        target.add(row_name)
                        found = True
        for name in re.findall(r'lua_setglobal\(\s*L\s*,\s*"([^"]+)"\s*\)', text):
            cat.globals.add(name)
            found = True
        if found and f != base:
            cat.sources.append(f.relative_to(product).as_posix())
    return cat


def _base_library(text: str, cat: Catalogue) -> bool:
    """shs_open_libs: the Lua libraries it opens, the globals it removes and the ones it sets on _G."""
    m = re.search(r"void\s+shs_open_libs\s*\([^)]*\)\s*\{(.*?)\n\}", text, flags=re.S)
    if not m:
        return False
    body = m.group(1)
    for lib in re.findall(r"\{\s*(LUA_\w+NAME)\s*,", body):
        cat.globals.update(LUA_LIBS.get(lib, "").split())
    removed = re.search(r"removed\[\]\s*=\s*\{([^}]*)\}", body)
    if removed:
        cat.globals.difference_update(re.findall(r'"([^"]+)"', removed.group(1)))
    g = re.search(r"lua_pushglobaltable\(L\);(.*?)lua_pop\(L,\s*1\);", body, flags=re.S)
    if g:
        cat.globals.update(re.findall(r'lua_setfield\(L,\s*-2,\s*"([^"]+)"\)', g.group(1)))
        cat.globals.update(re.findall(r'wrap\(L,\s*"([^"]+)"', g.group(1)))
    return True


# --------------------------------------------------------------------------------------- the scripts' references

KEYWORDS = frozenset("and break do else elseif end false for function goto if in local nil not or repeat return then "
                     "true until while".split())
_TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<comment>--\[(?P<ceq>=*)\[.*?\](?P=ceq)\]|--[^\n]*)
  | (?P<long>\[(?P<leq>=*)\[.*?\](?P=leq)\])
  | (?P<str>"(?:\\z\s*|\\.|[^"\\\n])*"|'(?:\\z\s*|\\.|[^'\\\n])*')
  | (?P<num>0[xX][0-9a-fA-F.]+(?:[pP][+-]?\d+)?|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\.\.\.|\.\.|==|~=|<=|>=|<<|>>|//|::|[-+*/%^#&~|<>=(){}\[\];:,.])
""", re.X | re.S)


@dataclass
class Token:
    kind: str     # name, kw, str, num, op
    text: str
    line: int


def tokens(text: str) -> list[Token]:
    out, pos, line = [], 0, 1
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            pos += 1
            continue
        kind = m.lastgroup
        t = m.group(0)
        if kind in ("name",):
            out.append(Token("kw" if t in KEYWORDS else "name", t, line))
        elif kind in ("str", "long"):
            out.append(Token("str", t, line))
        elif kind in ("num", "op"):
            out.append(Token(kind, t, line))
        line += t.count("\n")
        pos = m.end()
    return out


@dataclass
class References:
    global_reads: list[tuple[str, int]] = field(default_factory=list)   # (name, line)
    global_sets: set[str] = field(default_factory=set)
    calls: list[tuple[str, int]] = field(default_factory=list)           # unshadowed direct calls
    probes: list[tuple[str, int]] = field(default_factory=list)          # rawget(_G, "name")
    method_calls: list[tuple[str, int]] = field(default_factory=list)
    defined: set[str] = field(default_factory=set)                       # methods and table functions the scripts define
    fields: list[tuple[str, str, int]] = field(default_factory=list)    # unshadowed namespace, field, line
    asked: list[tuple[str, int]] = field(default_factory=list)           # entity calls asked for by name (below)


def _unquote(s: str) -> str:
    return s[1:-1] if s[:1] in "\"'" else s


def references(text: str) -> References:
    """Globals read and set, rawget probes, method calls and Lua-defined functions of one Lua chunk."""
    toks = tokens(text)
    refs = References()
    scopes: list[set[str]] = [set()]
    pending: list[str] = []          # locals of a for loop or function, given to the scope the next opener makes
    brackets: list[str] = []         # ( [ { as opened
    blocks: list[str] = []           # what each open block is: function, do, then, repeat
    n = len(toks)

    def is_local(name: str) -> bool:
        return any(name in s for s in scopes)

    def open_scope(kind: str) -> None:
        blocks.append(kind)
        scopes.append(set(pending))
        pending.clear()

    def close_scope() -> None:
        if blocks:
            blocks.pop()
        if len(scopes) > 1:
            scopes.pop()

    i = 0
    while i < n:
        t = toks[i]
        prev = toks[i - 1] if i else None
        nxt = toks[i + 1] if i + 1 < n else None
        if t.kind == "op":
            if t.text in "([{":
                brackets.append(t.text)
            elif t.text in ")]}" and brackets:
                brackets.pop()
            i += 1
            continue
        if t.kind == "kw":
            w = t.text
            if w == "local":
                if nxt and nxt.text == "function":
                    scopes[-1].add(toks[i + 2].text)    # local function name: the name is in scope in its body
                    i += 1
                    continue
                j = i + 1
                while j < n and toks[j].kind == "name":
                    scopes[-1].add(toks[j].text)
                    j += 1
                    if j < n and toks[j].text == "<":      # an attribute: <const>, <close>
                        j += 3
                    if j < n and toks[j].text == ",":
                        j += 1
                    else:
                        break
                i = j
                continue
            if w == "function":
                j = i + 1
                if j < n and toks[j].kind == "name":     # function a.b:c(...) / function name(...)
                    names = [toks[j].text]
                    method = False
                    j += 1
                    while j + 1 < n and toks[j].text in (".", ":"):
                        method = method or toks[j].text == ":"
                        names.append(toks[j + 1].text)
                        j += 2
                    if len(names) == 1:
                        if not is_local(names[0]):
                            refs.global_sets.add(names[0])
                    else:
                        refs.defined.add(names[-1])
                        if not is_local(names[0]):
                            refs.global_reads.append((names[0], toks[i + 1].line))
                    if method:
                        pending.append("self")
                # parameters
                if j < n and toks[j].text == "(":
                    j += 1
                    while j < n and toks[j].text != ")":
                        if toks[j].kind == "name":
                            pending.append(toks[j].text)
                        j += 1
                open_scope("function")
                i = j + 1
                continue
            if w == "for":
                j = i + 1
                while j < n and toks[j].text not in ("=", "in"):
                    if toks[j].kind == "name":
                        pending.append(toks[j].text)
                    j += 1
                i = j
                continue
            if w in ("do", "then", "repeat"):
                # a while/for body or an if branch: the for loop's own names were pending
                open_scope(w)
            elif w in ("else", "elseif"):
                close_scope()
                if w == "else":
                    open_scope("then")
            elif w in ("end", "until"):
                close_scope()
            i += 1
            continue
        if t.kind == "str" and prev and prev.text == "[" and nxt and nxt.text == "]" and i >= 2:
            receiver = toks[i - 2].text
            if receiver in ENTITY_NAMES and (receiver != "entity" or is_local(receiver)):
                refs.asked.append((_unquote(t.text), t.line))
        if t.kind != "name":
            i += 1
            continue
        if prev and prev.text == "." and i >= 2 and toks[i - 2].text in ENTITY_NAMES:
            receiver = toks[i - 2].text
            after = nxt.text if nxt else ""
            before = toks[i - 4].text if i >= 4 and toks[i - 3].text == "(" else ""
            if (after in ("==", "~=") or before == "type") and (receiver != "entity" or is_local(receiver)):
                refs.asked.append((t.text, t.line))
        if (t.text == "name" and nxt and nxt.text == "=" and i + 2 < n and toks[i + 2].kind == "str"
                and brackets and brackets[-1] == "{"):
            # a row of a table of calls asked for by name ({ name = "x", kind = "method" }, then e[row.name])
            j = i + 3
            depth = 0
            while j < n and not (depth == 0 and toks[j].text == "}"):
                depth += toks[j].text == "{"
                depth -= toks[j].text == "}"
                if (depth == 0 and toks[j].text == "kind" and j + 2 < n and toks[j + 1].text == "="
                        and _unquote(toks[j + 2].text) == "method"):
                    refs.asked.append((_unquote(toks[i + 2].text), t.line))
                    break
                j += 1
        if prev is not None and prev.text in (".", ":"):
            if prev.text == ":" and nxt is not None and (nxt.text in ("(", "{") or nxt.kind == "str"):
                refs.method_calls.append((t.text, t.line))
            if prev.text == "." and nxt is not None and nxt.text == "=" and i + 2 < n and toks[i + 2].text == "function":
                refs.defined.add(t.text)
            i += 1
            continue
        if prev is not None and prev.text == "::" or (prev is not None and prev.text == "goto"):
            i += 1
            continue
        in_table = bool(brackets) and brackets[-1] == "{"
        if in_table and nxt is not None and nxt.text == "=" and prev is not None and prev.text in ("{", ",", ";"):
            if i + 2 < n and toks[i + 2].text == "function":
                refs.defined.add(t.text)
            i += 1
            continue
        if is_local(t.text):
            i += 1
            continue
        if nxt and (nxt.text in ("(", "{") or nxt.kind == "str"):
            refs.calls.append((t.text, t.line))
        if nxt and i + 2 < n:
            key = toks[i + 2]
            if nxt.text == "." and key.kind == "name":
                refs.fields.append((t.text, key.text, key.line))
            elif nxt.text == "[" and key.kind == "str" and i + 3 < n and toks[i + 3].text == "]":
                refs.fields.append((t.text, _unquote(key.text), key.line))
        if nxt is not None and nxt.text == "=" and not in_table:
            refs.global_sets.add(t.text)
        elif t.text == "rawget" and nxt is not None and nxt.text == "(" and i + 4 < n and toks[i + 2].text == "_G" \
                and toks[i + 3].text == "," and toks[i + 4].kind == "str":
            refs.global_reads.append((t.text, t.line))
            refs.probes.append((_unquote(toks[i + 4].text), t.line))
        else:
            refs.global_reads.append((t.text, t.line))
        i += 1
    return refs


# --------------------------------------------------------------------------------------- the check

def defined_in(texts) -> set[str]:
    out: set[str] = set()
    for text in texts:
        out |= references(text).defined
    return out


def check(scripts: dict[str, str], cat: Catalogue, sdk_lua: Path | None = None) -> list[dict]:
    """One row per call of a name the product does not have: {file, line, kind, name}."""
    refs = {path: references(text) for path, text in scripts.items()}
    sets = set().union(*(r.global_sets for r in refs.values())) if refs else set()
    defined = set().union(*(r.defined for r in refs.values())) if refs else set()
    if sdk_lua and Path(sdk_lua).is_dir():
        defined |= defined_in(p.read_text(encoding="utf-8", errors="replace") for p in Path(sdk_lua).glob("*.lua"))
    rows = []
    for path in sorted(refs):
        r = refs[path]
        seen = set()
        for name, line in r.global_reads + [(p, ln) for p, ln in r.probes]:
            if name in cat.globals or name in sets or (name, "global") in seen:
                continue
            seen.add((name, "global"))
            rows.append({"file": path, "line": line, "kind": "global", "name": name})
        # The old entity(name) lookup now resolves to a namespace table. A plain
        # global-name check alone would silently accept that call.
        for name, line in r.calls:
            if name in cat.fields and (name, "namespace") not in seen:
                seen.add((name, "namespace"))
                rows.append({"file": path, "line": line, "kind": "namespace", "name": name})
        for ns, member, line in r.fields:
            if ns not in cat.fields or member in cat.fields[ns]:
                continue
            if ns == "on" and member == "enemy" and sdk_lua and (Path(sdk_lua) / "enemy.lua").is_file():
                continue
            kind = "hook" if ns == "on" else "field"
            name = f"{ns}.{member}"
            if (name, kind) not in seen:
                seen.add((name, kind))
                rows.append({"file": path, "line": line, "kind": kind, "name": name})
        for name, line in r.method_calls:
            if name in cat.methods or name in defined or name in STRING_METHODS or (name, "method") in seen:
                continue
            seen.add((name, "method"))
            rows.append({"file": path, "line": line, "kind": "method", "name": name})
        for name, line in r.asked:
            # under the product's guard an entity key that is no method stops the mod at the read, so a probe or a
            # call asked for by name (a CALLS table, e["x"]) is as fatal as a call
            if name in {"x", "y", "z", "pitch", "yaw", "roll"}:
                continue
            if name in cat.methods or name in defined or (name, "asked") in seen:
                continue
            seen.add((name, "asked"))
            rows.append({"file": path, "line": line, "kind": "asked", "name": name})
    return rows


def text(rows: list[dict], cat: Catalogue) -> str:
    head = (f"product API: {len(cat.globals)} globals and {len(cat.methods)} methods read from "
            f"{len(cat.sources)} product files; {len(rows)} call(s) to a name the product does not have")
    return "\n".join([head] + [f"  {r['file']} line {r['line']}: {r['kind']} {r['name']}" for r in rows]) + "\n"
