"""Eternal aifsmmanager FSM set -> Lua table module (SC1 design decision 4 / section 3.5.1).

Reads any DOOM Eternal ``aifsmmanager`` decl (``edit.subGraphs`` of ``idAIFSMGraphFSM`` and the
global ``edit.links`` of ``idAIFSMGraphTransition``) and writes a Lua module that a script
evaluator (``doomforge/eternal/lua/fsm.lua``, API v1 ``fsm.new``) runs with Eternal's
first-true-wins semantics. Nothing is dropped or reinterpreted:

* every FSM, state and link is emitted in source order, with its decl item index;
* each state lists its outgoing links in ``orderIndex`` order (ties keep source order, and are
  reported because the Eternal loader refuses them);
* every class (state type, transition type, required condition, snippet) is emitted as a named
  entry ``{ class = "<Eternal class>", params = { <decl fields> } }`` the evaluator dispatches on;
* parameters keep their decl names and spelling; metre values the unit rules name are converted to
  units with the metre value in a comment; any other key that looks like a distance is listed
  in the header as unconverted so a missing rule is visible;
* editor-only data (positions, render shapes) is kept under ``editor``; any key this module does
  not know is kept verbatim under ``extra``;
* ``debugFlags`` is kept raw and also decoded into ``disabled`` (DEBUGFLAG_DISABLED_STATE /
  DEBUGFLAG_DISABLED_TRANSITION), which Eternal's editor uses to switch states and links off.

Usage::

    python -m doomforge.eternal.rules.brain.fsm_lua fsm <decl> -o <out.lua> [--vocab <out.json>] [--root NAME]
    python -m doomforge.eternal.rules.brain.fsm_lua raw <decl> -o <out.lua> [--rules attackgraph|positioning|none]
"""

from __future__ import annotations

import argparse
import collections
import re
import hashlib
import json
import sys
from pathlib import Path

from mounts.sdk.core.decl import iddecl_text as t
from mounts.sdk.doom2016.decls import decl_lua as dl
from mounts.sdk.doom2016.units import UNITS_PER_METRE

GENERATOR = "mounts.doom_eternal.eternal.rules.brain.fsm_lua"
SCHEMA = 1

_FSM_KEYS = {"name", "nodes", "position", "layersMask", "fsmType", "fsmType_new", "updateFrequency"}
_STATE_KEYS = {"name", "position", "layersMask", "stateType", "isDefault", "childFSMName", "debugFlags",
               "incomingLinkRenderShape"}
_LINK_KEYS = {"name", "startNode", "endNode", "transitionType", "transCode", "orderIndex", "debugFlags"}
_EDITOR_KEYS = {"position", "incomingLinkRenderShape"}


class FsmSetError(ValueError):
    pass


def _obj(node):
    o = t.find_node(node.children, "object")
    if o is None or o.children is None:
        raise FsmSetError("item without object: %s" % node.key)
    return o.children


def _sval(children, key):
    for k in children:
        if k.key == key and k.children is None:
            return dl.scalar(k.value)[1]
    return None


def _flags(v):
    return set((v or "").split())


def _walk_vocab(node, role, out):
    """Collect class names by role from a decl subtree (snippets, conditions, nested classes)."""
    if node.children is None:
        return
    c = dl.class_of(node)
    if c is not None and role:
        out[role].add(c)
    for k in node.children:
        sub_role = None
        if k.key.endswith("Snippets"):
            sub_role = "snippets"
        elif k.key == "requiredConditions":
            sub_role = "conditions"
        if sub_role is not None and k.children is not None:
            for it in k.children:
                if it.key.startswith("item["):
                    _walk_vocab(it, sub_role, out)
        else:
            _walk_vocab(k, None, out)


def root_fsm(names: list, text: str, decl_name: str = "") -> str | None:
    """The FSM the machine starts in: the one no state of the set runs as a child (``childFSMName``); of several,
    the one whose name without underscores is the decl's own leaf (``.../aitypes/<x>combat``), else the first.

    Keyed on the decl's ``childFSMName`` references and its name. Checked on 2 demons: the first's top FSM is also its
    first subGraph (``<x>_combat``), the second's is its tenth (``<x>combat``; its first, a move-attack child, never
    leaves its done state on its own). Grade: read."""
    children = set(re.findall(r'childFSMName\s*=\s*"([^"]+)"', text))
    top = [n for n in names if n not in children] or list(names)
    leaf = decl_name.rsplit("/", 1)[-1].lower()
    return next((n for n in top if n.replace("_", "").lower() == leaf), top[0] if top else None)


def convert(text: str, *, decl_name: str = "", root: str | None = None, rules=dl.FSM_UNIT_RULES, runtime=False,
            source="Eternal", layer_config: str | None = None):
    """Return (lua_text, report dict) for one aifsmmanager decl text."""
    tree = t.parse(text.replace("\r", ""))
    edit = t.find_node(tree, "edit")
    if edit is None or edit.children is None:
        raise FsmSetError("no edit block")
    em = dl.Emitter(rules, source)
    vocab = collections.defaultdict(set)

    # An actor's behavior selects one named preset of this shared graph.
    # Apply its mask before duplicate-name resolution and link numbering.
    active = set()
    if layer_config:
        configs = t.find_node(edit.children, "layersConfigs")
        for preset in (dl.array_items(configs) if configs and configs.children else []):
            if _sval(preset.children, "name") == layer_config:
                active = _flags(_sval(preset.children, "layersMask"))
                break
        if not active:
            raise FsmSetError(f"{decl_name}: missing or empty layer preset {layer_config!r}")

    def selected(children):
        mask = _flags(_sval(children, "layersMask"))
        return not active or not mask or not mask.isdisjoint(active)

    excluded = set()
    excluded_links = []
    excluded_graphs = []
    sub = t.find_node(edit.children, "subGraphs")
    if sub is None or sub.children is None:
        sub = t.Node("subGraphs", children=[t.Node("num", value="0")])   # a layer-only decl
    fsms = []                 # (index, name, decl_class, obj children)
    state_owner = {}          # state name -> fsm name
    states = collections.OrderedDict()   # fsm name -> list of (index, name, decl_class, obj children)
    for g in dl.array_items(sub):
        oc = _obj(g)
        name = _sval(oc, "name")
        idx = int(g.key[5:-1])
        keep_graph = selected(oc)
        if keep_graph:
            fsms.append((idx, name, dl.class_of(g), oc))
        else:
            excluded_graphs.append(name)
        nodes = t.find_node(oc, "nodes")
        lst = []
        for nd in (dl.array_items(nodes) if nodes is not None and nodes.children else []):
            so = _obj(nd)
            sname = _sval(so, "name")
            if not keep_graph or not selected(so):
                excluded.add(sname)
                continue
            if sname in state_owner:
                # Links name states, so a repeated name is ambiguous. Keep every copy: the first
                # owns the name (links resolve to it), later copies are emitted as "<name>~dupN".
                n = 1
                while ("%s~dup%d" % (sname, n)) in state_owner:
                    n += 1
                em.warnings.append("state name %s repeated (in %s, first in %s); copy kept as %s~dup%d"
                                   % (sname, name, state_owner[sname], sname, n))
                sname = "%s~dup%d" % (sname, n)
            state_owner[sname] = name
            lst.append((int(nd.key[5:-1]), sname, dl.class_of(nd), so))
        if keep_graph:
            states[name] = lst

    links_node = t.find_node(edit.children, "links")
    links = []                # (index, obj children, decl_class)
    for ln in (dl.array_items(links_node) if links_node is not None and links_node.children else []):
        lo = _obj(ln)
        idx = int(ln.key[5:-1])
        if not selected(lo) or any(_sval(lo, key) in excluded and _sval(lo, key) not in state_owner
                                   for key in ("startNode", "endNode")):
            excluded_links.append(idx)
            continue
        links.append((idx, lo, dl.class_of(ln)))

    # ---- group links by start state, order by orderIndex (stable on source order) ----------------
    out_links = collections.defaultdict(list)
    link_fsm = {}
    for pos, (idx, lo, _c) in enumerate(links):
        a, b = _sval(lo, "startNode"), _sval(lo, "endNode")
        if a not in state_owner or b not in state_owner:
            raise FsmSetError("link %d %s: unknown state %s or %s" % (idx, _sval(lo, "name"), a, b))
        if state_owner[a] != state_owner[b]:
            raise FsmSetError("link %d crosses FSMs: %s -> %s" % (idx, a, b))
        link_fsm[pos] = state_owner[a]
        oi = int(_sval(lo, "orderIndex") or 0)
        out_links[a].append((oi, pos))
    for a, lst in out_links.items():
        lst.sort()
        dup = [oi for oi, n in collections.Counter(oi for oi, _ in lst).items() if n > 1]
        if dup:
            em.warnings.append("state %s: duplicate orderIndex %s (Eternal's loader refuses this)" % (a, dup))

    # ---- emit -----------------------------------------------------------------------------------
    L = []
    w = L.append
    n_states = sum(len(v) for v in states.values())
    root_name = root or root_fsm([f[1] for f in fsms], text, decl_name)
    body = []
    b = body.append
    b("M.fsm_order = { %s }" % ", ".join(dl.lua_string(f[1]) for f in fsms))
    b("M.root = %s" % (dl.lua_string(root_name) if root_name else "nil"))
    for k in edit.children:
        if k.key in ("subGraphs", "links"):
            continue
        # The editor lists every possible layer and preset. The evaluator only reads the actor's graph.
        if runtime and k.key in ("layers", "layersConfigs"):
            continue
        b("M.%s = %s" % (k.key, em.value(k, "", k.key, 0)) if dl.lua_key(k.key) == k.key
          else "M.edit_extra = M.edit_extra or {}; M.edit_extra[%s] = %s" % (dl.lua_string(k.key), em.value(k, "", k.key, 0)))
    b("")
    b("M.fsms = {}")
    for fidx, fname, fcls, oc in fsms:
        defaults = [s[1] for s in states[fname] if _sval(s[3], "isDefault") is True]
        if len(defaults) != 1:
            em.warnings.append("FSM %s: %d default states %s" % (fname, len(defaults), defaults))
        b("")
        b("-- FSM %d: %s (%d states)" % (fidx, fname, len(states[fname])))
        b("M.fsms[%s] = {" % dl.lua_string(fname))
        b("  index = %d, name = %s, decl_class = %s," % (fidx, dl.lua_string(fname), dl.lua_string(fcls or "")))
        b("  default = %s," % (dl.lua_string(defaults[0]) if defaults else "nil"))
        for k in oc:
            if k.key in ("name", "nodes", "position"):
                continue
            if k.key in _FSM_KEYS:
                if k.key == "fsmType_new":
                    vocab["fsm_types"].add(dl.class_of(k) or "")
                    _walk_vocab(k, None, vocab)
                b("  %s = %s," % (dl.lua_key(k.key), em.value(k, fname, k.key, 1)))
        pos = t.find_node(oc, "position")
        if pos is not None:
            b("  editor = { position = %s }," % em.value(pos, "", "position", 1))
        extra = [k for k in oc if k.key not in _FSM_KEYS]
        if extra:
            b("  extra = %s," % em.block(extra, fname, "", 1))
        b("  state_order = {")
        for i in range(0, len(states[fname]), 6):
            b("    " + " ".join(dl.lua_string(s[1]) + "," for s in states[fname][i:i + 6]))
        b("  },")
        b("  states = {")
        for sidx, sname, scls, so in states[fname]:
            st = t.find_node(so, "stateType")
            cls = dl.class_of(st) if st is not None else None
            vocab["states"].add(cls or "")
            if st is not None:
                _walk_vocab(st, None, vocab)
            dflags = _sval(so, "debugFlags")
            b("    [%s] = {" % dl.lua_string(sname))
            b("      index = %d, name = %s, decl_class = %s," % (sidx, dl.lua_string(_sval(so, "name")), dl.lua_string(scls or "")))
            if st is not None:
                obj = t.find_node(st.children, "object")
                params = em.block(obj.children, cls, "", 3) if obj is not None and obj.children else "{}"
                b("      class = %s," % dl.lua_string(cls or ""))
                b("      params = %s," % params)
                stx = [k for k in st.children if k.key not in ("className", "object")]
                if stx:
                    b("      stateType_extra = %s," % em.block(stx, cls, "", 3))
            for k in so:
                if k.key in ("isDefault", "childFSMName", "layersMask", "debugFlags"):
                    key = "childFSM" if k.key == "childFSMName" else k.key
                    b("      %s = %s," % (key, em.value(k, cls, k.key, 3)))
            b("      disabled = %s," % ("true" if "DEBUGFLAG_DISABLED_STATE" in _flags(dflags) else "false"))
            ed = [k for k in so if k.key in _EDITOR_KEYS]
            if ed:
                b("      editor = %s," % em.block(ed, "", "", 3))
            extra = [k for k in so if k.key not in _STATE_KEYS]
            if extra:
                b("      extra = %s," % em.block(extra, cls, "", 3))
            lk = out_links.get(sname, [])
            b("      links = { %s }, -- M.links positions in orderIndex order" % ", ".join(str(p + 1) for _, p in lk))
            b("    },")
        b("  },")
        b("}")
    b("")
    if layer_config:
        b("-- Links in decl source order. index retains the original edit.links item number.")
    else:
        b("-- Links in decl source order (edit.links item[i] is M.links[i + 1]).")
    b("M.links = {")
    for pos, (idx, lo, lcls) in enumerate(links):
        tt = t.find_node(lo, "transitionType")
        cls = dl.class_of(tt) if tt is not None else None
        vocab["transitions"].add(cls or "")
        if tt is not None:
            _walk_vocab(tt, None, vocab)
        dflags = _sval(lo, "debugFlags")
        tc = _sval(lo, "transCode")
        b("  { -- [%d] %s" % (pos + 1, _sval(lo, "name")))
        b("    index = %d, decl_class = %s, fsm = %s," % (idx, dl.lua_string(lcls or ""), dl.lua_string(link_fsm[pos])))
        for k in lo:
            if k.key in ("name", "startNode", "endNode", "orderIndex", "transCode", "debugFlags"):
                key = {"startNode": "from", "endNode": "to"}.get(k.key, k.key)
                b("    %s = %s," % (key, em.value(k, cls, k.key, 2)))
        if tt is not None:
            obj = t.find_node(tt.children, "object")
            b("    class = %s," % dl.lua_string(cls or ""))
            b("    params = %s," % (em.block(obj.children, cls, "", 2) if obj is not None and obj.children else "{}"))
            ttx = [k for k in tt.children if k.key not in ("className", "object")]
            if ttx:
                b("    transitionType_extra = %s," % em.block(ttx, cls, "", 2))
        unbound = lcls == "idAIFSMGraphTransition" and tt is None and tc is None
        if unbound:
            # An editor edge without a condition object or return code
            # has nothing to dispatch. Keep its index for graph inspection.
            b('    class = "", params = {}, unbound = true,')
        if tc is None:
            b("    -- transCode absent in the decl: the class's own success code (see fsm.lua match_code)")
        disabled = unbound or "DEBUGFLAG_DISABLED_TRANSITION" in _flags(dflags)
        b("    disabled = %s," % ("true" if disabled else "false"))
        extra = [k for k in lo if k.key not in _LINK_KEYS]
        if extra:
            b("    extra = %s," % em.block(extra, cls, "", 2))
        b("  },")
    b("}")

    vocab_sorted = {k: sorted(x for x in v if x) for k, v in vocab.items()}
    b("")
    b("M.vocabulary = {")
    for role in ("states", "transitions", "conditions", "snippets", "fsm_types"):
        names = vocab_sorted.get(role, [])
        b("  %s = {" % role)
        for nm in names:
            b("    %s," % dl.lua_string(nm))
        b("  },")
    b("}")
    b("")
    b("return M")

    raw = text.encode("utf-8", "surrogateescape")
    digest = hashlib.sha256(raw).hexdigest()
    w("-- Generated by %s (schema %d). Do not edit: regenerate from the decl." % (GENERATOR, SCHEMA))
    w("-- Source: %s, %d bytes, sha256 %s" % (decl_name or "<text>", len(raw), digest))
    w("-- %d FSMs, %d states, %d links. Distances: %s metres x %s = 2016 units, metre value in the" % (
        len(fsms), n_states, len(links), source, UNITS_PER_METRE))
    w("-- comment beside each converted number (%d values converted)." % len(em.conversions))
    if em.suspects:
        w("-- Not converted (no unit rule; the unit is not established as metres):")
        for c, p in sorted(em.suspects):
            w("--   %s %s" % (c, p))
    for wn in em.warnings:
        w("-- WARNING: " + wn)
    w("local M = {}")
    w("M.schema = %d" % SCHEMA)
    w("M.generator = %s" % dl.lua_string(GENERATOR))
    w("M.source = { decl = %s, bytes = %d, sha256 = %s }" % (
        dl.lua_string(decl_name), len(raw), dl.lua_string(digest)))
    w("M.units = { units_per_metre = %s, converted = %d }" % (UNITS_PER_METRE, len(em.conversions)))
    w("M.counts = { fsms = %d, states = %d, links = %d }" % (len(fsms), n_states, len(links)))
    lua = "\n".join(L + body) + "\n"
    report = {
        "decl": decl_name, "sha256": digest,
        "fsms": len(fsms), "states": n_states, "links": len(links),
        "fsm_names": [f[1] for f in fsms],
        "disabled_states": sorted(s[1] for v in states.values() for s in v
                                  if "DEBUGFLAG_DISABLED_STATE" in _flags(_sval(s[3], "debugFlags"))),
        "disabled_links": [_sval(lo, "name") for _, lo, _ in links
                           if "DEBUGFLAG_DISABLED_TRANSITION" in _flags(_sval(lo, "debugFlags"))],
        "unit_conversions": len(em.conversions),
        "unconverted_suspects": sorted("%s %s" % s for s in em.suspects),
        "warnings": em.warnings,
        "vocabulary": vocab_sorted,
    }
    if layer_config:
        report.update(layer_config=layer_config, layers=sorted(active), excluded_fsms=excluded_graphs,
                      excluded_states=sorted(excluded), excluded_links=excluded_links)
    return lua, report


def convert_raw(text: str, *, decl_name: str = "", rules=(), source="Eternal"):
    """Any decl -> ``return { ... }`` Lua literal (generic, for attack graphs, positioning, pain data)."""
    tree = t.parse(text.replace("\r", ""))
    em = dl.Emitter(rules, source)
    digest = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()
    head = ["-- Generated by %s raw (schema %d). Source: %s sha256 %s" % (GENERATOR, SCHEMA, decl_name, digest)]
    body = em.block(tree, "", "", 0)
    if em.suspects:
        head.append("-- Not converted (no unit rule): " + "; ".join("%s %s" % s for s in sorted(em.suspects)))
    head += ["-- WARNING: " + x for x in em.warnings]
    return "\n".join(head) + "\nreturn " + body + "\n", {"conversions": len(em.conversions),
                                                        "suspects": sorted("%s %s" % s for s in em.suspects),
                                                        "warnings": em.warnings}


RULESETS = {"none": (), "fsm": dl.FSM_UNIT_RULES, "attackgraph": dl.ATTACKGRAPH_UNIT_RULES,
            "positioning": dl.POSITIONING_UNIT_RULES}


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m " + GENERATOR, description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("fsm", help="aifsmmanager decl -> FSM Lua module")
    f.add_argument("decl")
    f.add_argument("-o", "--out", type=output_arg, required=True)
    f.add_argument("--name", default=None, help="decl name recorded in the module (default: file path)")
    f.add_argument("--root", default=None, help="root FSM (default: the first subGraph)")
    f.add_argument("--vocab", type=output_arg, default=None, help="write the report (counts, vocabulary) as JSON")
    r = sp.add_parser("raw", help="any decl -> Lua literal")
    r.add_argument("decl")
    r.add_argument("-o", "--out", type=output_arg, required=True)
    r.add_argument("--name", default=None)
    r.add_argument("--rules", choices=sorted(RULESETS), default="none")
    a = ap.parse_args(argv)
    raw = Path(a.decl).read_bytes()
    text = raw.decode("utf-8", errors="surrogateescape")
    name = a.name or a.decl
    if a.cmd == "fsm":
        lua, rep = convert(text, decl_name=name, root=a.root)
        if a.vocab:
            Path(a.vocab).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    else:
        lua, rep = convert_raw(text, decl_name=name, rules=RULESETS[a.rules])
    Path(a.out).write_text(lua, encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("vocabulary",)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
