"""Section 7: the aim graph, Eternal ``fkgraph`` and its tracking parms against the emitted 2016 ``fkGraph`` and
``trackingparms`` decls, with the existence checks the engine's own warnings come from (R-M4-aim A7, A9):
a tag the fk init cannot find in the md6Def ``_info`` prop becomes an identity effector, a node joint missing from
the skeleton is an error, and an ``ae_setOverrideFocusTagName`` name must be both an effector and an ``_info`` tag."""

from __future__ import annotations

import re

from mounts.doom_eternal.eternal.rules.aim import _items, _obj, _val, read_graph
from mounts.sdk.core.decl.decltext import Node, parse, unquote

from mounts.doom_eternal.eternal.audit.tags import info_tags


def read_emitted(text: str) -> dict:
    """The emitted 2016 fkGraph (stock layout: ``subGraph = { object = {..} nodes = { node = .. } links = {..} }``)."""
    root = parse(text)
    subs = root.find("edit", "subGraphs")
    graphs = []
    for sg in [c for c in (subs.children if subs is not None else []) if c.key == "subGraph"]:
        o = sg.find("object", "object")
        effectors = [{c.key: (unquote(c.value) if not c.is_block else None) for c in e.children}
                     for e in _items(o.get("effectors"))]
        maps = [{c.key: unquote(c.value) for c in m.children} for m in _items(o.get("webNodeMappings"))]
        nodes = []
        for n in [c for c in (sg.get("nodes").children if sg.get("nodes") is not None else []) if c.key == "node"]:
            no = n.find("object", "object")
            nodes.append({"name": unquote(no.scalar("name")), "weight": no.scalar("weight"), "root": no.scalar("root") == "true"})
        links = []
        for l in (sg.get("links").children if sg.get("links") is not None else []):
            for lk in [c for c in l.children if c.key == "link"]:
                links.append({"name": unquote(lk.find("object", "object").scalar("name")),
                              "start": unquote(lk.scalar("startNode")), "end": unquote(lk.scalar("endNode"))})
        graphs.append({"name": unquote(o.scalar("name")), "effectors": effectors, "maps": maps, "nodes": nodes,
                       "links": links})
    return {"graphs": graphs}


def read_tracking(text: str) -> dict:
    root = parse(text)
    e = root.get("edit")
    p = e.find("parms", "item[0]") if e is not None else None
    rng = e.get("trackerRange") if e is not None else None
    return {"rate": _val(p, "rate"), "minRateInDecel": _val(p, "minRateInDecel"), "acceleration": _val(p, "acceleration"),
            "deceleration": _val(p, "deceleration"),
            "range": {k: _val(rng, k) for k in ("minYaw", "maxYaw", "minPitch", "maxPitch")} if rng is not None else {},
            "focus": unquote(e.scalar("default_focusTag")) if e is not None else None,
            "orientation": unquote(e.scalar("default_orientationTag")) if e is not None else None}


def _row(id_, status, source, emitted, notes=None, checks=None, dropped=None):
    return {"section": "aim", "id": id_, "status": status, "source": source, "emitted": emitted,
            "notes": notes or [], "emitted_checks": checks or [], "fields_dropped": dropped or []}


def _where(ok: bool) -> str:
    return "emitted" if ok else "missing"


def audit_aim(src_fk_text: str | None, src_md_events: dict, mod, emit_md_text: str | None, skeleton_joints: set[str] | None,
              entity_text: str | None, behavior_text: str | None, animweb_text: str | None = None) -> dict:
    rows: list[dict] = []
    if not src_fk_text:
        return {"rows": [], "notes": ["no Eternal fkgraph"]}
    src = read_graph(parse(src_fk_text))
    # the folder the emitted tracking parms are in: the one the entity's trackingParmsList names
    tp = re.search(r'aimTrackingParms\s*=\s*"(?:mods/[^/]+/)?(trackingparms/[^"]*/)[^/"]*"', entity_text or "")
    tracking = tp.group(1) if tp else "trackingparms/"
    binding = re.search(r'\bfkGraph\s*=\s*"([^"]+)"', entity_text or "")
    available = mod.refs("fkgraph")
    fk_ref = binding.group(1) if binding else (available[0] if len(available) == 1 else None)
    fk_text = mod.text_of("fkgraph", fk_ref) if fk_ref else None
    emit = read_emitted(fk_text) if fk_text else {"graphs": []}
    e_graphs = {g["name"]: g for g in emit["graphs"]}
    tags = set(info_tags(emit_md_text or ""))
    def joint_ok(j):
        return not skeleton_joints or j in skeleton_joints

    for g in src["graphs"]:
        eg = e_graphs.get(g["name"])
        if eg is None:
            rows.append(_row(f"fkgraph sub graph {g['name']}", "dropped", {"name": g["name"]}, None, ["sub graph not emitted"]))
            continue
        e_eff = {e["name"]: e for e in eg["effectors"]}
        for e in g["effectors"]:
            ee = e_eff.get(e["name"])
            if ee is None:
                rows.append(_row(f"effector {g['name']}/{e['name']}", "dropped", e, None, ["effector not emitted"]))
                continue
            dropped = [k for k in ("endJoint", "poseFrame", "trackingParmsName", "DANGER_perfectTracking",
                                   "subtractOriginRotation", "parentInheritType") if e.get(k) is not None]
            changed = []
            if ee["tagName"] != (e.get("tagName") or e["name"]):
                changed.append(f"tagName {e.get('tagName')} -> {ee['tagName']} (an _info copy: the tag is not in _info in Eternal)")
            checks = [{"kind": "tag", "name": ee["tagName"], "where": _where(ee["tagName"] in tags)},
                      {"kind": "joint", "name": ee["animParentJoint"], "where": _where(joint_ok(ee["animParentJoint"]))},
                      {"kind": "joint", "name": ee["chainParentJoint"], "where": _where(joint_ok(ee["chainParentJoint"]))}]
            rows.append(_row(f"effector {g['name']}/{e['name']}", "changed" if (dropped or changed) else "same", e, ee,
                             changed, checks, dropped))
        # a node 2016's chain cannot hold (its joint is off the skeleton path to the chain's last joint) is left
        # out and its neighbours linked: the emitted graph then links the node before it to the node after it
        e_links = {(x["start"].casefold(), x["end"].casefold()): x for x in eg["links"]}
        e_nodes = {x["name"].casefold(): x for x in eg["nodes"]}
        bridged = set()
        for n in g["nodes"]:
            if n["name"].casefold() in e_nodes:
                continue
            before = [l["start"] for l in g["links"] if l["end"] == n["name"]]
            after = [l["end"] for l in g["links"] if l["start"] == n["name"]]
            if any((a.casefold(), b.casefold()) in e_links for a in before for b in after):
                bridged.add(n["name"])
        for n in g["nodes"]:
            en = e_nodes.get(n["name"].casefold())
            if en is None:
                if n["name"] in bridged:
                    rows.append(_row(f"node {g['name']}/{n['name']}", "changed", n, None,
                                     ["left out: its joint is not on the skeleton path of the 2016 chain; its "
                                      "neighbours are linked"], [], ["node"]))
                else:
                    rows.append(_row(f"node {g['name']}/{n['name']}", "dropped", n, None, ["node not emitted"]))
                continue
            dropped = ["recompose"] if n["recompose"] else []
            notes = ["uses the skeleton's joint spelling"] if n["name"] != en["name"] else []
            rows.append(_row(f"node {g['name']}/{n['name']}", "changed" if dropped or notes else "same", n, en, notes,
                             [{"kind": "joint", "name": en["name"], "where": _where(joint_ok(en["name"]))}], dropped))
        for l in g["links"]:
            emitted = e_links.get((l["start"].casefold(), l["end"].casefold()))
            if not emitted and (l["start"] in bridged or l["end"] in bridged):
                rows.append(_row(f"link {g['name']}/{l['start']}->{l['end']}", "changed", l, None,
                                 ["one end is a node left out of the 2016 chain; its neighbours are linked"], [], ["link"]))
                continue
            status = "dropped" if not emitted else "same" if emitted == l else "changed"
            rows.append(_row(f"link {g['name']}/{l['start']}->{l['end']}", status, l, emitted))
        if g["nodes"] and len(g["nodes"]) > 1 and not eg["links"]:
            rows.append(_row(f"chain {g['name']}", "dropped", {"nodes": len(g["nodes"])}, {"links": 0},
                             ["the emitted sub graph has no links: 2016's chain is then its first node alone"]))
        for m in g["maps"]:
            # the emitted web path keeps the source's subweb/node under the mod's animWeb
            tail = "/" + "/".join(m["webPath"].rsplit("/", 2)[-2:])
            em = next((x for x in eg["maps"] if x["effectorName"] == m["effectorName"] and
                       x["webPath"].endswith(tail)), None)
            checks = []
            if em is not None and animweb_text is not None:
                tail = em["webPath"].rsplit("/", 2)
                ok = bool(re.search(r'subWeb\s+"%s"' % re.escape(tail[-2]), animweb_text)) and \
                    bool(re.search(r'node\s+"%s"' % re.escape(tail[-1]), animweb_text))
                checks.append({"kind": "animweb node", "name": em["webPath"], "where": _where(ok)})
            rows.append(_row(f"web mapping {g['name']}/{m['webPath'].rsplit('/', 1)[-1]}->{m['effectorName']}",
                             "changed" if em and m.get("autoClear") is not None else ("same" if em else "dropped"), m, em,
                             [], checks, ["autoClear"] if m.get("autoClear") is not None else []))
        # tracking parms: each entry against its emitted decl
        for p in g["parms"]:
            leaf = f"{'aim' if g['name'] == 'aim' else 'look'}_{p['name']}"
            # the emitted decl of this entry: the one the entity's list names, else the mod's of the same name
            ref = next((r for r in mod.refs("trackingparms") if r.rsplit("/", 1)[-1] == leaf), None) or mod.ref(tracking + leaf)
            text = mod.text_of("trackingparms", ref)
            if text is None:
                rows.append(_row(f"trackingparms {g['name']}:{p['name']}", "dropped", p, None, ["decl not emitted"]))
                continue
            ep = read_tracking(text)
            same = all(ep[k] == p[k] for k in ("rate", "minRateInDecel", "acceleration", "deceleration")) and ep["range"] == p["range"]
            dropped = ["trackerRange.turnYaw"] if p.get("turnYaw") else []
            checks = [{"kind": "tag", "name": t, "where": _where(t in tags)} for t in (ep["focus"], ep["orientation"]) if t]
            rows.append(_row(f"trackingparms {g['name']}:{p['name']}", "same" if same and not dropped else "changed", p, ep,
                             [] if same else ["values differ"], checks, dropped))

    # the names the clips' override events use must be effectors AND _info tags (engine: "can't find effector named")
    effector_names = {e["name"] for g in emit["graphs"] for e in g["effectors"]}
    used = {n for ev in ("ae_setOverrideFocusTagName", "ae_setOverrideOrientationTagName")
            for n in src_md_events.get(ev, [])}
    emitted_events = set()
    for ev in ("ae_setOverrideFocusTagName", "ae_setOverrideOrientationTagName"):
        for m in re.finditer(r'event\s+"%s"\s*\{(.*?)\n\t\t\t\}' % ev, emit_md_text or "", re.S):
            s = re.search(r'string\s+"([^"]*)"', m.group(1))
            if s:
                emitted_events.add(s.group(1))
    for n in sorted(used | emitted_events):
        rows.append(_row(f"override name {n}", "same" if n in effector_names and n in tags else "dropped",
                         {"used_by_source": n in used}, {"used_by_emitted": n in emitted_events},
                         [] if n in effector_names and n in tags else ["an override name must be an effector name and an _info tag"],
                         [{"kind": "effector", "name": n, "where": _where(n in effector_names)},
                          {"kind": "tag", "name": n, "where": _where(n in tags)}]))
    # bindings
    et = entity_text or ""
    bt = behavior_text or ""
    for what, ok in (("entity fkGraph", bool(fk_ref) and ("fkGraph = \"%s\"" % fk_ref) in et),
                     ("entity trackingParmsList", "trackingParmsList" in et),
                     ("behaviour turnParms", "turnParms" in bt),
                     ("behaviour focusTrackBehavior", "focusTrackBehavior" in bt)):
        rows.append(_row(f"binding {what}", "added" if ok else "dropped", None, {"present": ok},
                         [] if ok else ["not bound: the engine would not use the aim graph"]))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"rows": rows, "counts": counts}
