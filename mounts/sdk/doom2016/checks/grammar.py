"""Every emitted decl against DOOM 2016's own grammar: what each block of an md6Def and an animWeb accepts, and the
typed value of every md6Def frame row (R-RF1).

The decl parsers refuse a decl at the first token they do not read (a lexer error: the decl is "NOT READY" and every
decl that needs it falls with it). Two refusals shipped in one pack, each through a converter table that disagreed
with the engine: an md6Def row ``vec3`` with no value ("expected '(' but found '}'": the frame-row parser reads a vec3
as three numbers in parentheses) and an animWeb node ``props`` key ``debugFlags`` ("Unknown token 'debugFlags' in anim
web node 'props' block": Eternal's node parser reads the key, 2016's does not). So this check takes its accept sets
from the engine and the installed game, never from the converter's tables (``doomforge.doom2016.anim.vocab``):

* **md6Def frame rows**, the frame-command parser (VK FUN_141711420 / GL FUN_141711e10, identical): a row is
  ``event "<command>" { frame <int> row <int> locked <int> <arg>... }``. Each argument is a type token and its value,
  read by the token: ``bool``, ``int`` and ``float`` one number; ``vec3`` and ``angles`` three numbers in parentheses
  (the compared constant holds "vec3" on both renderers, VK 0x14221c0c8 / GL 0x142235e18); ``string``, ``joint``,
  ``jointName`` and ``animalias`` one token; a decl type name one token (the decl manager resolves any type,
  ``typeinfo.decl_types``); an enum type name one or more of its constants on the line. Any other token is "unknown
  event arg". Each argument's token must fit the command's registered format character at its position
  (``tests/fixtures/md6/md6_framecommand_catalog_2016.json``, re-read from both executables by TY5), otherwise the
  lexer error "Invalid argument for event arg" fires. A row with another argument count than its format warns.
  Census of the installed game (1,302 md6Defs, 163,984 rows): every token stock writes is one of these, ``vec3``
  always with three numbers in parentheses (1,309 rows) and never ``vector``.
* **animWeb blocks**, the web parser (VK FUN_1416e2c10 / GL FUN_1416e3590), the node parser (VK FUN_141720c70 / GL
  FUN_1417216d0), the blend tree and alias parser (VK FUN_141721530 / GL FUN_141721f90), the edge parser (VK
  FUN_1418ed370 / GL FUN_1418e3460) and the blend parameter parser (VK FUN_1416e54b0); every key below is a string
  the parser compares (the same literals in the same order on both renderers), any other is a lexer error. The
  blocks come in a fixed order: a web is ``props``, optional ``layers``, ``states``, optional ``scalars``,
  ``subWebs``; a node is ``props``, ``blendTrees``, ``edges``.
  An edge's ``blendParms`` values are read by their key: a clip, a blend type and an origin blend as a quoted string
  (a bare ``blendType BLEND_EASEIN_EASEOUT`` is "expected a string but found 'BLEND_EASEIN_EASEOUT'": the web is
  withdrawn and every subweb a mod added to it goes with it), a frame count as one integer, a flag as the bare key
  (census of the 157 shipped webs, 22,807 edges: no key is written two ways).
* **hands subweb fragments** (``decls/hands_subweb/``): the pieces a mod adds to the player's hands web, which the
  product splices into the stock text: ``modelInfos``, ``states`` and ``subWebs`` in the web's own grammar, checked
  as the web's blocks are.
* **md6Def's other blocks** (``init``, ``aliases``, ``props``, ``jointGroups``): the keys the installed game's 1,302
  md6Defs write there (census, R-RF1): each block has an "Unknown token" refusal of its own, whose parser this check
  has not read; a key no stock md6Def writes is a finding. ``userChannelWeightGroupOverride`` holds at least one
  weight group name (476 of the 476 stock md6Defs that write the block; an empty one is "expected a string but found
  '}'" and the md6Def is refused).
* **every other decl**: it parses as a brace decl.

Pure: reads the folder, writes nothing. Grade: read (both renderers' parsers, the stock census).
"""
from __future__ import annotations

import dataclasses
import functools
import json
import re
import sys
from pathlib import Path


# -- the decl text as lines and blocks (this check's own reader: it shares no code with the converter) ------------------
@dataclasses.dataclass
class Node:
    head: list[str]
    block: bool = False
    children: list["Node"] = dataclasses.field(default_factory=list)

    @property
    def key(self) -> str:
        return self.head[0] if self.head else ""

    @property
    def name(self) -> str | None:
        return self.head[1].strip('"') if len(self.head) > 1 else None

    def find(self, key: str) -> "Node | None":
        return next((c for c in self.children if c.key == key), None)

    def all(self, key: str) -> list["Node"]:
        return [c for c in self.children if c.key == key]


_TOKEN = re.compile(r'"[^"\n]*"|\([^()\n]*\)|//[^\n]*|/\*.*?\*/|\{|\}|\n|[^\s{}"()]+', re.S)


def parse_text(text: str) -> Node:
    """Lines and blocks of a brace decl: a line's tokens are one node, ``( ... )`` one token, comments dropped."""
    root = Node(head=[], block=True)
    stack = [root]
    pending: list[str] = []
    for m in _TOKEN.finditer(text.replace("\r", "")):
        t = m.group(0)
        if t.startswith("//") or t.startswith("/*"):
            continue
        if t == "\n" or t in "{}":
            if pending and t != "{":
                stack[-1].children.append(Node(head=pending))
                pending = []
            if t == "{":
                n = Node(head=pending, block=True)
                stack[-1].children.append(n)
                stack.append(n)
                pending = []
            elif t == "}":
                if len(stack) == 1:
                    raise ValueError("unbalanced '}'")
                stack.pop()
            continue
        pending.append(t)
    if pending:
        stack[-1].children.append(Node(head=pending))
    if len(stack) != 1:
        raise ValueError("unbalanced '{'")
    if len(root.children) == 1 and root.children[0].block and not root.children[0].head:
        return root.children[0]
    return root

# -- md6Def frame rows -------------------------------------------------------------------------------------------------
ROW_META = ("frame", "row", "locked")
NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
VEC3 = re.compile(r"\(\s*" + r"\s+".join([NUMBER.pattern] * 3) + r"\s*\)")
ENUM_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# token -> (value shape, format characters it fits); read in FUN_141711420
ROW_TOKENS = {
    "bool": ("number", "b"),
    "int": ("number", "i"),
    "float": ("number", "f"),
    "vec3": ("vec3", "v"),
    "angles": ("vec3", "a"),
    "string": ("token", "s215"),
    "joint": ("token", "2"),
    "jointName": ("token", "2"),
    "animalias": ("token", None),
}

# -- animWeb blocks (keys the parsers compare) -------------------------------------------------------------------------
AW_TOP_ORDER = ("props", "layers", "states", "scalars", "subWebs")
AW_TOP_REQUIRED = ("props", "states", "subWebs")
AW_PROPS = frozenset({
    "editPos", "gridSize", "showGrid", "alwaysShowIntraSubwebLinks", "snapToGrid", "alwaysShowNodeProps",
    "showAbbreviatedNodeProps", "showIncomingLinks", "defaultBlendOutWindow", "defaultBlendDuration",
    "defaultBlendType", "subWebBlend", "composite", "mergeModels", "modelInfos", "models", "showAnimName",
    "showWrapMode", "showRate", "showDelta", "showBlendEq", "showTransition", "showWeakRefs",
})
AW_BLOCKS = {
    # path of keys (node names dropped) -> the keys its parser reads; None: a block of names (data)
    ("props",): AW_PROPS,
    ("props", "modelInfos"): None,
    ("props", "models"): None,
    ("props", "composite"): None,
    ("layers",): frozenset({"layer"}),
    ("layers", "layer"): frozenset({"visible", "subwebs"}),
    ("layers", "layer", "subwebs"): None,
    ("states",): frozenset({"state"}),
    ("states", "state"): frozenset({"destination"}),
    ("scalars",): None,
    ("subWebs",): frozenset({"subWeb"}),
    ("subWebs", "subWeb"): frozenset({"props", "node"}),
    ("subWebs", "subWeb", "props"): frozenset({"color", "hub", "visible"}),
    ("subWebs", "subWeb", "node"): frozenset({"props", "blendTrees", "edges"}),
    ("subWebs", "subWeb", "node", "props"): frozenset({
        "delta", "startTransition", "transition", "stopTransition", "stepTransition", "turnTransition",
        "genericTransition", "focusTransition", "customFlags", "metaData", "pos"}),
    ("subWebs", "subWeb", "node", "props", "metaData"): None,
    ("subWebs", "subWeb", "node", "blendTrees"): frozenset({"tree"}),
    ("subWebs", "subWeb", "node", "blendTrees", "tree"): frozenset({"modelIndex", "blendEq", "tagGroup", "anims"}),
    ("subWebs", "subWeb", "node", "blendTrees", "tree", "tagGroup"): frozenset({"tag"}),
    ("subWebs", "subWeb", "node", "blendTrees", "tree", "anims"): frozenset({"alias"}),
    ("subWebs", "subWeb", "node", "blendTrees", "tree", "anims", "alias"): frozenset({
        "name", "md6anim", "wrap", "rate", "randomStart", "tags", "coordinate"}),
    ("subWebs", "subWeb", "node", "edges"): frozenset({"edge"}),
    ("subWebs", "subWeb", "node", "edges", "edge"): frozenset({
        "toState", "toSubWeb", "weightScale", "randomizeWeight", "blendParms", "customFlags"}),
    ("subWebs", "subWeb", "node", "edges", "edge", "blendParms"): frozenset({
        "srcAnim", "exceptSrcAnim", "exceptLooping", "destAnim", "sourceStartFrame", "sourceDuration",
        "destStartFrame", "destDuration", "duration", "durationf", "srcFirstFrame", "srcLastFrame", "destFrame",
        "originBlend", "blendType", "sourceEndRelative", "destEndRelative"}),
}
AW_NODE_ORDER = ("props", "blendTrees", "edges")
# how each blendParms key's value is written (the stock census; the five keys no stock web writes are not judged)
AW_BLENDPARMS_FORMS = {
    "srcAnim": "string", "exceptSrcAnim": "string", "destAnim": "string", "blendType": "string",
    "originBlend": "string",
    "sourceStartFrame": "number", "sourceDuration": "number", "destStartFrame": "number", "destDuration": "number",
    "sourceEndRelative": "flag", "destEndRelative": "flag", "exceptLooping": "flag",
}
AW_BLENDPARMS = ("subWebs", "subWeb", "node", "edges", "edge", "blendParms")
# a hands subweb fragment: the blocks the product splices into the stock hands web
AW_FRAGMENT_TOP = ("modelInfos", "states", "scalars", "subWebs")
QUOTED = re.compile(r'"[^"]*"')
# node props values: animDelta_t names (the parser's table of 8, PTR_s_DELTA_DEFAULT), bare transition flags, pos
AW_NODE_FLAGS = frozenset({"startTransition", "transition", "stopTransition", "stepTransition", "turnTransition",
                           "genericTransition", "focusTransition"})

# -- md6Def's other blocks (stock census) ------------------------------------------------------------------------------
MD6_TOP = frozenset({"init", "userProps", "jointGroups", "events", "aliases", "props", "eyeInfoCollection",
                     "meshKits", "rigs", "userChannelToAnimationAliasOverrides", "userChannelWeightGroupOverride"})
MD6_INIT = frozenset({"mesh", "offset", "calcRefBoundsFromJoints", "inherit"})
MD6_ALIAS = frozenset({"name", "anim", "flags"})
MD6_TAG = frozenset({"parent", "rot", "trans"})
MD6_GROUPS = frozenset({"damageGroup", "deathGroup", "eyeGroup", "feetGroup", "focusGroup", "headTrackingGroup",
                        "hitTestGroup", "limblossGroup", "orientationGroup", "painGroup", "silhouetteGroup",
                        "traceGroup", "twitchGroup"})
MD6_GROUP_ARGS = frozenset({"contentsFlags", "surfType"})
MD6_JOINT_KEYS = frozenset({"offset", "radius", "weight", "index"})


@functools.lru_cache(maxsize=1)
def _formats() -> dict[str, str]:
    path = Path(__file__).resolve().parents[2] / "schemas" / "md6" / "md6_framecommand_catalog_2016.json"
    return {r["name"]: r["fmt"] for r in json.loads(path.read_text(encoding="utf-8"))}


@functools.lru_cache(maxsize=1)
def _decl_types() -> frozenset[str]:
    from mounts.sdk.doom2016.decls.typeinfo import decl_types

    return frozenset(decl_types())


def _finding(out: list, path: str, where: str, fault: str, detail: str) -> None:
    out.append({"decl": path, "where": where, "fault": fault, "detail": detail})


def _row_token(tok: str) -> tuple[str, str | None]:
    """(value shape, format characters) of an argument token as the frame-row parser reads it."""
    if tok in ROW_TOKENS:
        return ROW_TOKENS[tok]
    if tok in _decl_types():
        return "token", "d"
    return "enum", "i"


def md6_rows(path: str, root: Node, out: list) -> int:
    """Check every frame row of an md6Def tree; returns the number of rows read."""
    fmts = _formats()
    events = root.find("events")
    n = 0
    for anim in (events.all("anim") if events is not None else []):
        clip = anim.name or ""
        for ev in anim.all("event"):
            n += 1
            cmd = ev.name or ""
            where = f"{clip}: {cmd}"
            if cmd not in fmts:
                _finding(out, path, where, "row", f"'{cmd}' is no frame command 2016 registers")
                continue
            fmt = fmts[cmd][1:]
            args = []
            for c in ev.children:
                if c.block:
                    _finding(out, path, where, "row", f"a block '{c.key}' inside a row")
                    continue
                value = " ".join(c.head[1:])
                if c.key in ROW_META:
                    if not re.fullmatch(r"-?\d+", value):
                        _finding(out, path, where, "row", f"{c.key} '{value}' is not one integer")
                    continue
                args.append((c.key, value))
            for i, (tok, value) in enumerate(args):
                shape, fits = _row_token(tok)
                if not value:
                    _finding(out, path, where, "value", f"argument {i + 1} '{tok}' has no value (2016 reads the next "
                             f"token as its value)")
                    continue
                if shape == "number" and not NUMBER.fullmatch(value):
                    _finding(out, path, where, "value", f"argument {i + 1} '{tok} {value}' is not one number")
                elif shape == "vec3" and not VEC3.fullmatch(value):
                    _finding(out, path, where, "value", f"argument {i + 1} '{tok} {value}' is not ( x y z )")
                elif shape == "token" and not (re.fullmatch(r'"[^"]*"', value) or re.fullmatch(r"\S+", value)):
                    _finding(out, path, where, "value", f"argument {i + 1} '{tok} {value}' is not one token")
                elif shape == "enum" and not all(ENUM_WORD.fullmatch(w) for w in value.split()):
                    _finding(out, path, where, "value", f"argument {i + 1} '{tok} {value}' is no enum constant")
                if i < len(fmt) and fits is not None and fmt[i] not in fits:
                    _finding(out, path, where, "format", f"argument {i + 1} '{tok}' does not fit format "
                             f"'{fmt[i]}' ({cmd} {fmts[cmd]})")
            if len(args) != len(fmt):
                _finding(out, path, where, "arity", f"{len(args)} argument(s), the format has {len(fmt)} "
                         f"({cmd} {fmts[cmd]})")
    return n


def md6_blocks(path: str, root: Node, out: list) -> None:
    """The keys of an md6Def's other blocks against the stock census."""
    for c in root.children:
        if c.key not in MD6_TOP:
            _finding(out, path, "md6Def", "key", f"'{c.key}' is no block a stock md6Def writes")
    init = root.find("init")
    for c in (init.children if init is not None else []):
        if c.key not in MD6_INIT:
            _finding(out, path, "init", "key", f"'{c.key}'")
    aliases = root.find("aliases")
    seen_aliases: dict[str, str] = {}
    for a in (aliases.children if aliases is not None else []):
        if a.key != "alias":
            _finding(out, path, "aliases", "key", f"'{a.key}', expected 'alias'")
            continue
        alias_name, alias_anim = "", ""
        for c in a.children:
            if c.key not in MD6_ALIAS:
                _finding(out, path, f"aliases/{a.name}", "key", f"'{c.key}'")
            elif c.key == "name" and len(c.head) >= 2:
                alias_name = c.head[1]
            elif c.key == "anim" and len(c.head) >= 2:
                alias_anim = c.head[1]
        if alias_name:
            if alias_name in seen_aliases:
                _finding(out, path, f"aliases/{alias_name}", "duplicate",
                         f"alias {alias_name} already maps to {seen_aliases[alias_name]}")
            else:
                seen_aliases[alias_name] = alias_anim or alias_name
    props = root.find("props")
    for p in (props.children if props is not None else []):
        if p.key != "prop":
            _finding(out, path, "props", "key", f"'{p.key}'")
            continue
        for t in p.children:
            if t.key != "tag":
                _finding(out, path, "props/prop", "key", f"'{t.key}'")
                continue
            for c in t.children:
                if c.key not in MD6_TAG:
                    _finding(out, path, f"props/prop/tag {t.name}", "key", f"'{c.key}'")
    weights = root.find("userChannelWeightGroupOverride")
    if weights is not None and not any(QUOTED.fullmatch(tok) for c in weights.children for tok in c.head):
        _finding(out, path, "userChannelWeightGroupOverride", "value",
                 'no weight group name: 2016 reads a string there (stock writes "MD6_WEIGHTGROUP_ALL")')
    groups = root.find("jointGroups")
    for g in (groups.children if groups is not None else []):
        if g.key not in MD6_GROUPS:
            _finding(out, path, "jointGroups", "key", f"'{g.key}' is no joint group kind a stock md6Def writes")
            continue
        for c in g.children:
            if c.key == "args":
                for a in c.children:
                    if a.key not in MD6_GROUP_ARGS:
                        _finding(out, path, f"jointGroups/{g.key} {g.name}/args", "key", f"'{a.key}'")
            elif c.block:
                for a in c.children:
                    if a.key not in MD6_JOINT_KEYS:
                        _finding(out, path, f"jointGroups/{g.key} {g.name}/{c.key}", "key", f"'{a.key}'")


def _walk_web(path: str, node: Node, keys: tuple[str, ...], where: str, out: list) -> None:
    accepts = AW_BLOCKS.get(keys, ())
    if accepts is None:
        return
    if keys == ("subWebs", "subWeb", "node"):
        kids = [c.key for c in node.children]
        if kids != list(AW_NODE_ORDER):
            _finding(out, path, where, "order", f"blocks {kids}: 2016 reads {list(AW_NODE_ORDER)}")
    for c in node.children:
        if c.key not in accepts:
            _finding(out, path, where, "key", f"'{c.key}' is no key 2016 reads in {'/'.join(keys) or 'the web'}")
            continue
        value = " ".join(c.head[1:])
        if keys == ("subWebs", "subWeb", "node", "props"):
            if c.key in AW_NODE_FLAGS and value:
                _finding(out, path, where, "value", f"'{c.key}' is a bare flag, written with '{value}'")
            elif c.key == "pos" and not VEC3.fullmatch(value):
                _finding(out, path, where, "value", f"pos '{value}' is not ( x y z )")
            elif c.key == "delta" and not re.fullmatch(r"DELTA_[A-Z_]+", value):
                _finding(out, path, where, "value", f"delta '{value}' is no animDelta_t name")
        elif keys == AW_BLENDPARMS:
            form = AW_BLENDPARMS_FORMS.get(c.key)
            if form == "string" and not QUOTED.fullmatch(value):
                _finding(out, path, where, "value", f"{c.key} '{value}' is not a quoted string (2016 reads a string)")
            elif form == "number" and not re.fullmatch(r"-?\d+", value):
                _finding(out, path, where, "value", f"{c.key} '{value}' is not one integer")
            elif form == "flag" and value:
                _finding(out, path, where, "value", f"'{c.key}' is a bare flag, written with '{value}'")
        if c.block:
            _walk_web(path, c, keys + (c.key,), f"{where}/{c.key}" + (f" {c.name}" if c.name else ""), out)


def animweb(path: str, root: Node, out: list) -> None:
    """Every block of an animWeb tree against the keys 2016's parsers read, in their order."""
    seen = [c.key for c in root.children]
    if any(k not in AW_TOP_ORDER for k in seen):
        for k in seen:
            if k not in AW_TOP_ORDER:
                _finding(out, path, "animWeb", "key", f"'{k}'")
    order = [k for k in seen if k in AW_TOP_ORDER]
    if order != sorted(order, key=AW_TOP_ORDER.index) or any(k not in order for k in AW_TOP_REQUIRED):
        _finding(out, path, "animWeb", "order", f"blocks {order}: 2016 reads {list(AW_TOP_ORDER)} in that order, "
                 f"{list(AW_TOP_REQUIRED)} required")
    for c in root.children:
        if c.key in AW_TOP_ORDER and c.block:
            _walk_web(path, c, (c.key,), c.key, out)


def hands_fragment(path: str, root: Node, out: list) -> None:
    """A hands subweb fragment: its ``states``, ``scalars`` and ``subWebs`` blocks as the web's own are read, its
    ``modelInfos`` one quoted md6Def name (and an alias) a line, at least one subWeb."""
    for c in root.children:
        if c.key not in AW_FRAGMENT_TOP:
            _finding(out, path, "fragment", "key", f"'{c.key}' is no block of a hands subweb fragment")
        elif c.key == "modelInfos":
            for m in c.children:
                if m.block or not m.head or not all(QUOTED.fullmatch(tok) for tok in m.head):
                    _finding(out, path, "modelInfos", "value", f"'{' '.join(m.head)}' is not a quoted md6Def name")
        elif c.block:
            _walk_web(path, c, (c.key,), c.key, out)
    subwebs = root.find("subWebs")
    if subwebs is None or not subwebs.all("subWeb"):
        _finding(out, path, "fragment", "order", "no subWeb: the fragment adds nothing to the hands web")


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def parse(data: bytes) -> Node:
    """A decl's tree as the lexer sees it: control bytes are white space to idLexer (a stock web carries stray
    ``\\x11\\x04`` lines in node props, and the game reads it)."""
    return parse_text(_CONTROL.sub(" ", data.decode("utf-8", "replace")))


def _kind(rel: str) -> str:
    low = "/" + rel.replace("\\", "/").lower()
    if low.endswith(".md6.decl"):
        return "md6def"
    if "/hands_subweb/" in low:
        return "handsweb"
    if "/decls/animweb/" in low:
        return "animweb"
    return "decl"


def check_decl(rel: str, data: bytes, findings: list, counts: dict | None = None) -> str:
    """One decl's bytes against 2016's grammar, by what its path says it is; returns the kind read."""
    kind = _kind(rel)
    if counts is not None:
        counts[kind] = counts.get(kind, 0) + 1
    try:
        root = parse(data)
    except Exception as exc:  # noqa: BLE001 - any parse failure is the finding
        _finding(findings, rel, "decl", "parse", str(exc)[:200])
        return kind
    if kind == "md6def":
        rows = md6_rows(rel, root, findings)
        if counts is not None:
            counts["rows"] = counts.get("rows", 0) + rows
        md6_blocks(rel, root, findings)
    elif kind == "animweb":
        animweb(rel, root, findings)
    elif kind == "handsweb":
        hands_fragment(rel, root, findings)
    return kind


def check_folder(folder: Path) -> dict:
    """Every decl of an emitted folder against 2016's grammar. Reads only."""
    folder = Path(folder)
    findings: list[dict] = []
    counts = {"md6def": 0, "animweb": 0, "handsweb": 0, "decl": 0, "rows": 0}
    for f in sorted(folder.rglob("*.decl")):
        check_decl(f.relative_to(folder).as_posix(), f.read_bytes(), findings, counts)
    return {"folder": str(folder), "counts": counts, "findings": findings}


def text(out: dict, limit: int = 20) -> str:
    c = out["counts"]
    f = out["findings"]
    by = {}
    for x in f:
        by[x["fault"]] = by.get(x["fault"], 0) + 1
    lines = [f"grammar: {c['md6def']} md6Defs ({c['rows']} frame rows), {c['animweb']} animWebs, "
             f"{c.get('handsweb', 0)} hands subweb fragments and {c['decl']} other decls against 2016's parsers, "
             f"{len(f)} finding(s)"
             + (" (" + ", ".join(f"{n} {k}" for k, n in sorted(by.items())) + ")" if by else "")]
    for x in f[:limit]:
        lines.append(f"  {x['fault']}: {x['decl']} [{x['where']}] {x['detail']}")
    if len(f) > limit:
        lines.append(f"  ... {len(f) - limit} more")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m doomforge.doom2016.checks.grammar <emitted folder>")
        return 2
    out = check_folder(Path(args[0]))
    sys.stdout.write(text(out, 60))
    return 1 if out["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["check_decl", "check_folder", "md6_rows", "md6_blocks", "animweb", "hands_fragment", "text"]
