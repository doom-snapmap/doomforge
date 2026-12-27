"""Eternal aiPainGraph and twitchPain -> DOOM 2016 grammar.

aiPainGraph.  2016 writes ``subGraphs { subGraph = { object = {...} nodes =
{ node = {...} ... } links = { <startNode> = { link = {...} } ... } } }`` with
every field explicit; Eternal writes ``subGraphs { num; item[i] }`` and one
global ``links`` list with omitted defaults.  Converted field by field:

* subgraph: name, position, painType; ``subwebName ""``, ``enabled true``
  (Eternal has neither field; 2016's empty value is the no-override value).
* node: name, position, anims, motionDir, painFlags, ignoreAnimTranslation,
  subgraphProxy, fallbackOnly; ``numDamageDirs
  DAMAGE_DIR_FRONT_BACK_LEFT_RIGHT`` (Eternal's anims are keyed by all four
  directions); ``internalOnly false``, ``contextFlags ""``, ``enabled true``.
* anim item: webNode -> ``<salted animWeb>/<subweb>/<node>``; damageDir
  (Eternal default DAMAGEDIR_FRONT written out); optionalString kept;
  ``stateName ""``, ``painFlags ""``, ``contextFlags ""``, ``animIndex -1``.
* PAINFLAG_IGNORE_OPTIONAL_STRING is not a 2016 flag (enumvals.hpp) and is
  carried as rows.  Both engines choose a row by the request's pain string
  (the blackboard value ``painString`` that a clip sets with
  ``ae_setBlackboardStringValue``): 2016 takes a row only when its
  optionalString is that same string (VK 0x1403F6640: ``*(row + 0x48) !=
  painString`` skips it; a node whose rows are all skipped is left with
  PAINREJECT_NO_NODE and its links are followed); Eternal takes it also when
  the node or the row has the flag (bit 7; FUN_14071c8b0, 0x14071d92c).  So a
  row under the flag is written once with its own optionalString and once
  more for each pain string the demon's clips can set (``pain_strings``):
  the fallback clips then play during the attacks that set a pain string,
  as in Eternal.
* PAINFLAG_IGNORE_INJURED_STATES is not a 2016 flag and is dropped: the
  the demon's stagger nodes carry no injured-state tag that differs between
  their aliases (checked by ``injured_state_tags_uniform``), so the drop
  changes no choice.
* link: filed under its start node's subgraph (2016 links may end in another
  subgraph: 40 of 183 shipped links do); ``rejectReason "PAINREJECT_TAGS
  PAINREJECT_TRANSLATION PAINREJECT_NO_NODE"``: Eternal links carry no reject
  filter (the field does not exist in Eternal), i.e. they are followed on any
  rejection, which is 2016's all-reasons mask.

* a stagger subgraph that only hands on to another (``OWN_TYPE_PAINS``): Eternal's graphs give
  PAIN_STAGGER_VULNERABLE a subgraph of one proxy node linked to the proxy of the PAIN_STAGGER subgraph.  2016
  follows that link (40 shipped links cross subgraphs) and the pain then PLAYS as the type of the subgraph that
  gave the node: measured live, StartStaggeringPain asked 10 and the pain was 9.  Three things in 2016 are keyed
  on the type that plays, not the one asked (read, VK 13954591): the threat row's ``minRetriggerTime`` reads the
  last time of its OWN reaction (row choice 0x1406DFE70, ``ai+0x506C[row.reaction]``) and SetPain (0x140748710,
  called by the stagger state's start with the type that plays) writes the slots of that type and below, so a
  row asking 10 whose pain plays as 9 never re-arms (live: a second stagger 3.6 s after the first); the sync
  filter pairs STATE_2 with 10; the stagger's length is taken by type.  Eternal times the re-entry on the
  damage-state node itself and tells its two stagger pains apart nowhere in a kill (Eternal 0x1406EE3B0), so the
  proxy costs it nothing.  Rule: such a subgraph gets copies of the nodes and links of the subgraph it hands on
  to (names suffixed with its own name), as the stock demons with a vulnerable stagger have their own
  (aipaingraph/baron: ``stagger_vulnerable`` with ``stationary_sv``, ``fallback_sv``).  Checked on the first
  ported demon; grade: read (the three engine sites), watched (10 plays as 10, the 10 s re-arm holds).

twitchPain.  2016 joint groups hold one ``aliasName`` plus ``blendInMs`` /
``blendOutMs``; Eternal holds ``aliasName`` plus variant ``aliasNames`` and
takes blend times and alpha from an ``info`` block.  Converted: the first
variant whose clip exists becomes the alias (2016 cannot pick at random among
variants); ``info.blendInMilliseconds``/``blendOutMilliseconds`` ->
per-group ``blendInMs``/``blendOutMs``; ``info.maxAlpha`` -> ``maxAlpha``;
``twitchDelayTime`` kept.  A group Eternal selects by ``optionalPainString``
(combo, seeker) becomes a 2016 group with that string as its ``weaponPrefix``,
written before the groups without a string: 2016 takes the first group whose
prefix is empty or equals the string the twitch is asked with (VK 0x1406EFBF0).  ``damageAlphaMappings``,
``damageDeclMappings``, ``maxPlaying``, ``backoff*`` and ``maxCurrentAlpha``
have no 2016 field and are dropped.
"""
from __future__ import annotations

import re
from collections import Counter

from mounts.sdk.doom2016.anim import naming, vocab
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, parse_text, unq

_IDX = re.compile(r"^item\[(\d+)\]$")


def _v(node: Node | None, key: str, default=None):
    """Value of ``key = value;`` inside a ``key = {`` block node."""
    if node is None:
        return default
    for c in node.children:
        if c.key == key and not c.block:
            return " ".join(c.head[2:]).rstrip(";").strip()
    return default


def _b(node: Node | None, key: str) -> Node | None:
    if node is None:
        return None
    for c in node.children:
        if c.key == key and c.block:
            return c
    return None


def _items(node: Node | None) -> list[Node]:
    if node is None:
        return []
    return [c for c in node.children if c.block and _IDX.match(c.key)]


class _W:
    def __init__(self):
        self.lines: list[str] = []
        self.d = 0

    def open(self, key: str):
        self.lines.append("\t" * self.d + f"{key} = {{")
        self.d += 1

    def close(self):
        self.d -= 1
        self.lines.append("\t" * self.d + "}")

    def kv(self, key: str, value):
        self.lines.append("\t" * self.d + f"{key} = {value};")

    def text(self) -> str:
        return "{\n" + "\n".join(self.lines) + "\n}\n"


def _quoted(v: str | None, default: str = '""') -> str:
    return v if v is not None else default


IGNORE_OPTIONAL_STRING = "PAINFLAG_IGNORE_OPTIONAL_STRING"
_PAIN_STRING = re.compile(r"^blackboard:painString=(.*)$")


def pain_strings(rows) -> list[str]:
    """The pain strings a demon's clips can set: the values its ``ae_setBlackboardStringValue painString <v>``
    rows carry (the converted rows of ``convert_md6def``: ``args[0]`` is ``blackboard:painString=<v>``)."""
    out = set()
    for r in rows or ():
        if r.get("command") != "ae_setBlackboardStringValue":
            continue
        for a in r.get("args") or ():
            m = _PAIN_STRING.match(str(a))
            if m and m.group(1):
                out.add(m.group(1))
    return sorted(out)


#: the pain types whose subgraph must play as itself in 2016 (see the module text)
OWN_TYPE_PAINS = ("PAIN_STAGGER_VULNERABLE",)


def _set(node: Node, key: str, value: str) -> None:
    for c in node.children:
        if c.key == key and not c.block:
            c.head = [key, "=", value + ";"]
            return
    node.children.append(Node([key, "=", value + ";"]))


def own_nodes(subgraphs: list[Node], links: list[Node], pains=OWN_TYPE_PAINS) -> list[dict]:
    """Give each subgraph of ``pains`` that only hands on to another subgraph copies of that subgraph's nodes and
    links (in place); returns what was done: [{subgraph, from, nodes, links}]."""
    import copy

    def nodes_of(sg):
        return [_b(it, "object") for it in _items(_b(sg, "nodes"))]

    owner = {unq(_v(o, "name")): sg for sg in subgraphs for o in nodes_of(sg)}
    done = []
    for sg in subgraphs:
        if unq(_v(sg, "painType") or "") not in pains:
            continue
        mine = nodes_of(sg)
        if not mine or any(_items(_b(o, "anims")) or unq(_v(o, "subgraphProxy", "false")) != "true" for o in mine):
            continue                                    # it has clips of its own
        names = {unq(_v(o, "name")) for o in mine}
        out = [lk for lk in links if unq(_v(lk, "startNode")) in names and owner.get(unq(_v(lk, "endNode"))) not in (None, sg)]
        if len(out) != 1:
            continue
        entry, target = unq(_v(out[0], "startNode")), owner[unq(_v(out[0], "endNode"))]
        t_nodes = nodes_of(target)
        t_proxy = unq(_v(out[0], "endNode"))
        t_names = {unq(_v(o, "name")) for o in t_nodes}
        suffix = "_" + unq(_v(sg, "name"))
        new = {n: (entry if n == t_proxy else n + suffix) for n in t_names}
        block = _b(sg, "nodes")
        idx = len(_items(block))
        added = 0
        for it in _items(_b(target, "nodes")):
            o = _b(it, "object")
            if unq(_v(o, "name")) == t_proxy:
                continue
            cp = copy.deepcopy(it)
            cp.head = [f"item[{idx}]", "=", "{"] if len(it.head) >= 3 else [f"item[{idx}]"] + it.head[1:]
            _set(_b(cp, "object"), "name", '"%s"' % new[unq(_v(o, "name"))])
            block.children.append(cp)
            idx += 1
            added += 1
        for c in block.children:
            if c.key == "num" and not c.block:
                c.head = ["num", "=", f"{idx};"]
        n_links = 0
        for lk in list(links):
            a, b = unq(_v(lk, "startNode")), unq(_v(lk, "endNode"))
            if a in t_names and (b in t_names or owner.get(b) is not target):
                cp = copy.deepcopy(lk)
                _set(cp, "startNode", '"%s"' % new[a])
                _set(cp, "endNode", '"%s"' % new.get(b, b))
                _set(cp, "name", '"%s%s"' % (unq(_v(lk, "name") or a + "_To_" + b), suffix))
                links.append(cp)
                n_links += 1
        links.remove(out[0])
        done.append({"subgraph": unq(_v(sg, "name")), "from": unq(_v(target, "name")), "nodes": added, "links": n_links})
    return done


def pain_types() -> frozenset[str]:
    """DOOM 2016's painType_t (its enum of constants, PAIN_NONE to PAIN_MAX: doomforge.doom2016.decls.typeinfo)."""
    from mounts.sdk.doom2016.decls import typeinfo

    return typeinfo.enum_with("PAIN_NONE")


def foreign_subgraphs(subgraphs: list[Node], types: frozenset[str]) -> list[tuple[str, str]]:
    """[(subgraph name, its painType)] of the subgraphs whose pain type 2016's painType_t does not have.

    Eternal has pain types DOOM 2016 lacks (``PAIN_FIRE``, the melee reacts ``PAIN_MELEE_*``). 2016 reads such a value
    as no member ("reading unknown value PAIN_FIRE for enum painType_t", R-LV9 at a pack map's load) and no 2016 pain
    is ever of that type, so the subgraph is never entered as Eternal's and is not carried: its nodes, and every link
    that starts or ends in them, go with it, each named in the report's ``dropped_subgraphs``. Keyed on the subgraph's
    painType against 2016's enum; checked on three demons (two PAIN_FIRE subgraphs, one PAIN_MELEE_D5_FORWARD_REACT);
    grade: read (2016's enum), watched (the engine's warning)."""
    return [(unq(_v(sg, "name")), unq(_v(sg, "painType") or "")) for sg in subgraphs
            if types and unq(_v(sg, "painType") or "") not in types]


def _interrupt(subgraphs, web_nodes, node):
    """Make an unbound source reaction selectable via the host's interrupt.

    A source shield can request a web node outside the pain graph. Use a
    separate reaction so ordinary falters never select the break animation.
    """
    if not node or node not in web_nodes or not re.fullmatch(r"[\w-]+/[\w-]+", node):
        raise ValueError(f"invalid interrupt web node {node!r}")
    if any(_v(sg, "painType") == '"PAIN_INTERRUPT"' for sg in subgraphs):
        raise ValueError("source already binds PAIN_INTERRUPT")
    rows = []
    for i, direction in enumerate(("", "front", "left", "right", "back")):
        rows.append(f"""item[{i}] = {{
            object = {{
                name = "script_interrupt_{i}";
                motionDir = "{direction}";
                numDamageDirs = "DAMAGE_DIR_FRONT";
                anims = {{
                    num = 1;
                    item[0] = {{
                        webNode = "{node}";
                    }}
                }}
            }}
        }}""")
    subgraphs.append(parse_text(f"""{{
        name = "script_interrupt";
        painType = "PAIN_INTERRUPT";
        nodes = {{
            num = {len(rows)};
            {chr(10).join(rows)}
        }}
    }}"""))


def convert_paingraph(text: str, web_path: str, web_nodes: set[str],
                      pain_strings: list[str] | tuple[str, ...] = (), *, interrupt_node=None) -> tuple[str, dict]:
    r = parse_text(text)
    edit = _b(r, "edit")
    subgraphs = [_b(it, "object") for it in _items(_b(edit, "subGraphs"))]
    links = [_b(it, "object") for it in _items(_b(edit, "links"))]
    if interrupt_node is not None:
        _interrupt(subgraphs, web_nodes, interrupt_node)
    foreign = foreign_subgraphs(subgraphs, pain_types())
    gone_nodes: set[str] = set()
    if foreign:
        names = {n for n, _t in foreign}
        for sg in subgraphs:
            if unq(_v(sg, "name")) in names:
                gone_nodes |= {unq(_v(_b(it, "object"), "name")) for it in _items(_b(sg, "nodes"))}
        subgraphs = [sg for sg in subgraphs if unq(_v(sg, "name")) not in names]
        dropped_links = [unq(_v(lk, "name") or "") for lk in links
                         if unq(_v(lk, "startNode")) in gone_nodes or unq(_v(lk, "endNode")) in gone_nodes]
        links = [lk for lk in links
                 if unq(_v(lk, "startNode")) not in gone_nodes and unq(_v(lk, "endNode")) not in gone_nodes]
    else:
        dropped_links = []
    own_rep = own_nodes(subgraphs, links)
    node_owner = {}
    for sg in subgraphs:
        for it in _items(_b(sg, "nodes")):
            node_owner[unq(_v(_b(it, "object"), "name"))] = unq(_v(sg, "name"))
    rep = Counter()
    dropped_flags = Counter()
    as_rows = {}
    missing_web = []
    w = _W()
    w.d = 1
    w.open("edit")
    w.open("subGraphs")
    for sg in subgraphs:
        sg_name = unq(_v(sg, "name"))
        rep["subgraphs"] += 1
        w.open("subGraph")
        w.open("object")
        w.kv("className", '"idDeclAIPainSubGraph"')
        w.open("object")
        w.kv("name", _v(sg, "name"))
        pos = _b(sg, "position")
        w.open("position")
        w.kv("x", _v(pos, "x", "0"))
        w.kv("y", _v(pos, "y", "0"))
        w.close()
        w.kv("painType", _v(sg, "painType"))
        w.kv("subwebName", '""')
        w.kv("enabled", "true")
        w.close()
        w.close()
        w.open("nodes")
        node_names = []
        for it in _items(_b(sg, "nodes")):
            o = _b(it, "object")
            nm = unq(_v(o, "name"))
            node_names.append(nm)
            rep["nodes"] += 1
            w.open("node")
            w.open("object")
            w.kv("className", '"idDeclAIPainNode"')
            w.open("object")
            w.kv("name", f'"{nm}"')
            pos = _b(o, "position")
            w.open("position")
            w.kv("x", _v(pos, "x", "0"))
            w.kv("y", _v(pos, "y", "0"))
            w.close()
            w.kv("internalOnly", "false")
            anims = _items(_b(o, "anims"))
            flags = unq(_v(o, "painFlags", '""')).split()
            rows = []                                    # (source anim, optionalString as written)
            for a in anims:
                rep["anims"] += 1
                own = _v(a, "optionalString", '""')
                rows.append((a, own))
                if IGNORE_OPTIONAL_STRING in flags or IGNORE_OPTIONAL_STRING in unq(_v(a, "painFlags", '""')).split():
                    for s in pain_strings:
                        if s != unq(own):
                            rows.append((a, f'"{s}"'))
                            rep["anims_for_pain_strings"] += 1
                            as_rows[f"{sg_name}/{nm}"] = as_rows.get(f"{sg_name}/{nm}", 0) + 1
            w.open("anims")
            w.kv("num", len(rows))
            for i, (a, opt) in enumerate(rows):
                wn = unq(_v(a, "webNode"))
                rel = wn.split("/")[-2:]
                rel_s = "/".join(rel)
                if rel_s not in web_nodes and wn not in missing_web:
                    missing_web.append(wn)
                w.open(f"item[{i}]")
                w.kv("webNode", f'"{web_path}/{rel_s}"')
                w.kv("stateName", '""')
                w.kv("painFlags", '""')
                w.kv("contextFlags", '""')
                w.kv("animIndex", "-1")
                w.kv("damageDir", _v(a, "damageDir", '"DAMAGEDIR_FRONT"'))
                w.kv("optionalString", opt)
                w.close()
            w.close()
            w.kv("motionDir", _quoted(_v(o, "motionDir")))
            keep = [f for f in flags if f in vocab.enum_names()]
            # 2016 has no DAMAGE_DIR_FRONT mode. Its force-front flag
            # selects the authored reaction even on a side or rear hit.
            if (anims and _v(o, "numDamageDirs") == '"DAMAGE_DIR_FRONT"'
                    and all(_v(a, "damageDir", '"DAMAGEDIR_FRONT"') == '"DAMAGEDIR_FRONT"' for a in anims)
                    and "PAINFLAG_FORCE_FRONT" not in keep):
                keep.append("PAINFLAG_FORCE_FRONT")
            for f in flags:
                if f == IGNORE_OPTIONAL_STRING:
                    continue                             # carried as rows above
                if f not in keep:
                    dropped_flags[f"{sg_name}/{nm}:{f}"] += 1
            w.kv("painFlags", '"' + " ".join(keep) + '"')
            w.kv("contextFlags", '""')
            w.kv("numDamageDirs", '"DAMAGE_DIR_FRONT_BACK_LEFT_RIGHT"')
            w.kv("ignoreAnimTranslation", _v(o, "ignoreAnimTranslation", "false"))
            w.kv("enabled", "true")
            w.kv("subgraphProxy", _v(o, "subgraphProxy", "false"))
            w.kv("fallbackOnly", _v(o, "fallbackOnly", "false"))
            w.close()
            w.close()
            w.close()
        w.close()
        w.open("links")
        for nm in node_names:
            w.open(nm)
            for lk in links:
                if unq(_v(lk, "startNode")) != nm:
                    continue
                rep["links"] += 1
                end = unq(_v(lk, "endNode"))
                if node_owner.get(end) != sg_name:
                    rep["links_cross_subgraph"] += 1
                w.open("link")
                w.open("object")
                w.kv("className", '"idDeclAIPainLink"')
                w.open("object")
                w.kv("name", _v(lk, "name"))
                w.kv("rejectReason", '"PAINREJECT_TAGS PAINREJECT_TRANSLATION PAINREJECT_NO_NODE"')
                w.kv("enabled", "true")
                w.close()
                w.close()
                w.kv("startNode", f'"{nm}"')
                w.kv("endNode", f'"{end}"')
                w.close()
            w.close()
        w.close()
        w.close()
    w.close()
    w.close()
    return w.text(), {"counts": dict(rep), "flags_dropped": dict(dropped_flags),
                      "pain_strings": list(pain_strings), "ignore_optional_string_rows": as_rows,
                      "webnodes_missing": missing_web, "links_in": len(links), "own_nodes": own_rep,
                      "dropped_subgraphs": [{"subgraph": n, "painType": t, "why": "2016's painType_t has no " + t}
                                            for n, t in foreign],
                      "dropped_links": dropped_links}


def convert_twitchpain(text: str, alias_to_clip: dict[str, str], converted: set[str]) -> tuple[str, dict]:
    r = parse_text(text)
    edit = _b(r, "edit")
    info = _b(edit, "info")
    blend_in = _v(info, "blendInMilliseconds", "0")
    blend_out = _v(info, "blendOutMilliseconds", "0")
    rep = Counter()
    dropped_groups = []
    unresolved = []
    w = _W()
    w.d = 1
    w.open("edit")
    for pains in ("defaultPains", "heavyPains", "staggerPains", "staggerVulnerablePains", "special_1_Pains"):
        groups = _items(_b(edit, pains))
        if not groups:
            continue
        # A group Eternal selects by the AI's pain string (optionalPainString: the demon's combo and seeker) is
        # 2016's group with that string as its weaponPrefix: 2016 takes the first group whose weaponPrefix is empty
        # or equals the string the twitch is asked with (VK 0x1406EFBF0), so those groups go before the ones with
        # no string and the default group still answers every other string.
        named_groups, plain_groups = [], []
        for g in groups:
            ops = _v(g, "optionalPainString")
            if ops not in (None, '""'):
                if _v(g, "weaponPrefix", '""') != '""':
                    dropped_groups.append(f"{pains}: optionalPainString {ops} with a weaponPrefix of its own")
                    continue
                named_groups.append((g, ops))
                rep["pain_string_groups"] += 1
                continue
            plain_groups.append((g, None))
        keep_groups = named_groups + plain_groups
        w.open(pains)
        w.kv("num", len(keep_groups))
        for gi, (g, ops) in enumerate(keep_groups):
            w.open(f"item[{gi}]")
            w.kv("weaponPrefix", ops if ops is not None else _v(g, "weaponPrefix", '""'))
            dirs = _items(_b(g, "damageDirectionGroups"))
            w.open("damageDirectionGroups")
            w.kv("num", len(dirs))
            for di, d in enumerate(dirs):
                w.open(f"item[{di}]")
                w.kv("damageDir", _v(d, "damageDir"))
                jgs = _items(_b(d, "jointGroups"))
                emitted = []
                for jg in jgs:
                    cands = [unq(_v(jg, "aliasName", '""'))] + [
                        unq(" ".join(c.head[2:]).rstrip(";").strip()) for c in (_b(jg, "aliasNames").children if _b(jg, "aliasNames") else [])
                        if _IDX.match(c.key)]
                    pick = next((a for a in cands if a and alias_to_clip.get(a) in converted), None)
                    rep["variants_named"] += len([a for a in cands if a])
                    rep["variants_present"] += len([a for a in cands if a and alias_to_clip.get(a) in converted])
                    if pick is None:
                        unresolved.append(f"{pains}[{gi}] {_v(d, 'damageDir')} {_v(jg, 'jointGroupName')}")
                        continue
                    emitted.append((_v(jg, "jointGroupName"), pick))
                w.open("jointGroups")
                w.kv("num", len(emitted))
                for ji, (jgn, alias) in enumerate(emitted):
                    rep["joint_groups"] += 1
                    w.open(f"item[{ji}]")
                    w.kv("jointGroupName", jgn)
                    w.kv("aliasName", f'"{alias}"')
                    w.kv("blendInMs", blend_in)
                    w.kv("blendOutMs", blend_out)
                    w.close()
                w.close()
                w.close()
            w.close()
            w.close()
        w.close()
    w.kv("maxAlpha", _v(info, "maxAlpha", "1"))
    w.kv("twitchDelayTime", _v(edit, "twitchDelayTime", "0"))
    w.close()
    return w.text(), {"counts": dict(rep), "groups_dropped": dropped_groups,
                      "joint_groups_without_any_existing_clip": unresolved}


def injured_state_tags_uniform(web_text: str, subweb: str) -> dict:
    """For each node of ``subweb``: do all its aliases share one injured-state tag set?"""
    r = parse_text(web_text)
    res = {}
    for sw in r.find("subWebs").all("subWeb"):
        if sw.name != subweb:
            continue
        for n in sw.all("node"):
            tagsets = set()
            groups = []
            for t in n.find("blendTrees").all("tree"):
                for g in t.all("tagGroup"):
                    if "injur" in (g.name or "").lower():
                        groups = [unq(x.head[1]) for x in g.all("tag")]
                for a in (t.find("anims").all("alias") if t.find("anims") else []):
                    tags = set((a.value("tags") or "").split())
                    tagsets.add(frozenset(tags & set(groups)))
            res[n.name] = {"injured_tags": groups, "distinct_injured_sets": len(tagsets)}
    return res
