"""The openings gate: a wounded port shows the room only where DOOM Eternal's own drawing does (R-GV1).

Eternal's drawing of a set of open wounds (25216728, read): idRenderModelSkinned's init (FUN_1419cfd30) shows every
surface, then hides every kit of the Gore and Melee_Highlight groups (FUN_1419cf2b0, groups 2 and 4); a wound shows
the kits its ``visuals.meshKits`` names and hides them again when it closes (FUN_140c50310: "Showing mesh kit",
"Disabling Mesh kit"), the kits its ``disableMeskKits`` names are shown while it is closed and hidden while it is open
(the same function), and a wound closes the wounds its ``excludeWounds`` names (FUN_140c56c70); the skin is cut per
pixel where the interpolated low nibble of the open wounds' baked masks, kept at its maximum, is above 7.5
(doomforge.eternal.rules.gore.masks). Nothing is drawn from inside: of Eternal's 764 render programs the 95 with the
two-sided state bit (0x8000, ORed in by FUN_141C53CB0) are hair, particles, GUI, water and tools, and no character
material2 writes MATERIAL_TWOSIDED.

The port's drawing is doomforge.doom2016.checks.openings. For each model of the demon (its own and each body a kill
plays in its place) and each set of wounds it can show (every wound alone, and every kill's wounds on that body in
the clip's order), lines of sight are cast at the skin either drawing removes (doomforge.core.sightlines.rays_at,
bind pose, a fixed seed); a line sees the room when it meets no drawn triangle front-on. A line that sees the room
in the port and meets body in Eternal's drawing is a hole the port made; the rest of the room the port shows is
Eternal's own (a kill that blows the head open, a severed part) and is reported beside it.

Grade: read (both games' show, hide and cut), computed (the lines of sight)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from mounts.sdk.core import sightlines as SL
from mounts.sdk.doom2016.checks import openings as OP
from mounts.doom_eternal.eternal.rules.gore.masks import CUT

# lines along the cut's own edge differ between a per-pixel cut and 2016's cut cells (the cut's new vertices lie on
# the 7.5 line, R-G7: 76 px at most in the held views): a wound set fails on more than this share of its lines
EDGE_SHARE = 0.01
EDGE_MIN = 3


class EternalDrawing:
    """One Eternal mesh (decoded) with its container's bake and its md6Def's Gore kits."""

    def __init__(self, meshes: list[dict], bake: dict, listed: list[str], kits: dict[str, list[str]],
                 wound_kits: dict[str, list[str]], excludes: dict[str, list[str]],
                 disables: dict[str, list[str]] | None = None):
        rows = []
        for m in meshes:
            p = np.array([v[0] for v in m["verts"]], dtype=np.float64)
            n = np.array([v[2] for v in m["verts"]], dtype=np.float64)
            rows.append((m["name"], p, n, np.array(m["idx"], dtype=np.int64).reshape(-1, 3)))
        self.s = OP.Surfaces(rows)
        # Eternal's kit names every surface of an equal name (25216728 FUN_1419ab840, R-GW1); the decoder tells
        # surfaces of one name apart by a "$<n>" suffix
        self.kit_of = {k: [n for n in self.s.names if n.split("$", 1)[0] in v] for k, v in kits.items()}
        self.kit_surfaces = {n for v in self.kit_of.values() for n in v}
        self.wound_kits, self.excludes, self.disables = wound_kits, excludes, disables or {}
        self.rows = {leaf: bake["wounds"][i]["meshes"] for i, leaf in enumerate(listed)}

    def open_after(self, wounds: list[str]) -> list[str]:
        """The wounds open after ``wounds`` open in order: each closes those it excludes."""
        open_: list[str] = []
        for w in wounds:
            open_ = [o for o in open_ if o not in self.excludes.get(w, [])]
            if w not in open_:
                open_.append(w)
        return open_

    def weights(self, wounds: list[str]) -> np.ndarray:
        cols: dict[int, np.ndarray] = {}
        for w in wounds:
            for m in self.rows.get(w, []):
                idx, val = m["lods"][0]
                if m["mesh"] >= len(self.s.verts):
                    continue
                col = cols.setdefault(m["mesh"], np.zeros(len(self.s.verts[m["mesh"]])))
                for vi, b in zip(idx, val):
                    if vi < len(col):
                        col[vi] = max(col[vi], float(b & 15))
        w = np.zeros(self.s.corner.shape)
        for si, col in cols.items():
            sel = self.s.surface == si
            w[sel] = col[self.s.corner[sel]]
        return w

    def drawn(self, wounds: list[str]) -> np.ndarray:
        """Every surface no Gore kit names; a kit a wound's ``disableMeskKits`` names, shown at the gore component's
        start (every closed wound's visuals run their close: FUN_140c50310 "( disableMeskKits ) Enabling Mesh kit")
        and hidden while that wound is open; and the kits the open wounds show."""
        shown = {n for w in wounds for k in self.wound_kits.get(w, []) for n in self.kit_of.get(k, [])}
        plates = {n for ks in self.disables.values() for k in ks for n in self.kit_of.get(k, [])}
        off = {n for w in wounds for k in self.disables.get(w, []) for n in self.kit_of.get(k, [])}
        return self.s.mask(({n for n in self.s.names if n not in self.kit_surfaces} | plates | shown) - off)


def compare(port: OP.Surfaces, port_kits: dict, port_wound_kits: dict, hides: dict, eternal: EternalDrawing,
            sets: list[tuple[str, list[str]]], limit: int = 150) -> list[dict]:
    rows = []
    for label, wounds in sets:
        drawn, hidden = OP.drawing(port, port_kits, port_wound_kits, hides, wounds)
        e_open = eternal.open_after(wounds)
        w = eternal.weights(e_open)
        e_drawn = eternal.drawn(e_open)
        cut = e_drawn & (w.mean(1) > CUT)
        sel = port.mask(hidden)
        if not sel.any() and not cut.any():
            continue
        o1, d1 = SL.rays_at(port.scene.t[sel], port.scene.n[sel], limit=limit)
        o2, d2 = SL.rays_at(eternal.s.scene.t[cut], eternal.s.scene.n[cut], limit=limit, seed=11)
        o, d = np.concatenate([o1, o2]), np.concatenate([d1, d2])
        p_front, _b, _f = port.scene.meets(o, d, port.mask(drawn))
        e_front, _b, _f = eternal.s.scene.meets(o, d, e_drawn, w)
        holes = int((~p_front & e_front).sum())
        rows.append({"set": label, "wounds": wounds, "rays": int(len(o)), "port_room": int((~p_front).sum()),
                     "eternal_room": int((~e_front).sum()), "holes": holes,
                     "eternal_only": int((p_front & ~e_front).sum()),
                     "fails": holes > max(EDGE_MIN, EDGE_SHARE * len(o))})
    return rows


def _eternal(g, container: str, cache: Path, wound_trees: dict, body_kits: dict | None = None) -> EternalDrawing | None:
    from mounts.doom_eternal.eternal.read.gore import strings
    from mounts.doom_eternal.eternal.read.md6def import mesh_kits_text
    from mounts.doom_eternal.eternal.rules.gore.graph import wound_key
    from mounts.doom_eternal.eternal.rules.gore import masks as GM
    from mounts.doom_eternal.eternal.rules.model import mesh as CM

    if not g.has_decl("gorecontainer", container):
        return None
    body = GM.load(container, cache)
    if body is None:
        return None
    bake = GM.parse(body)
    tree = g.model_container(container)
    model = (tree.scalar("edit", "model") or "").strip('"')
    if not model or bake["mesh"] not in g.assets:
        return None
    full = strings(tree.find("edit", "wounds"))
    if len(full) != len(bake["wounds"]):
        return None
    leaves = [wound_key(f) for f in full]
    meshes, _b = CM.decode_lod0_with_materials(*g.mesh_parts(bake["mesh"]))
    # the body the entity shows: the surfaces of the Body kits it does not pick are not drawn (Eternal's mesh kit
    # selection; the converter leaves them out the same way: doomforge.eternal.rules.model.kits)
    row = body_kits.get(bake["mesh"].lower()) if body_kits else None
    if row is not None:
        from mounts.doom_eternal.eternal.rules.model import kits as K

        gone = set(K.dropped([m["name"] for m in meshes], row[0], row[1]))
        meshes = [m if m["name"] not in gone else dict(m, idx=[]) for m in meshes]
    text = g.model_text(model)
    kits = OP.gore_pairs(mesh_kits_text(text))
    wk, ex, dis = {}, {}, {}
    for f, leaf in zip(full, leaves):
        t = wound_trees.get(leaf)
        if t is None and g.has_decl("gorewounds", f):
            t = g.decl("gorewounds", f)
        if t is None or t.find("edit") is None:
            continue
        wk[leaf] = strings(t.find("edit", "visuals", "meshKits"))
        ex[leaf] = [x.rsplit("/", 1)[-1] for x in strings(t.find("edit", "excludeWounds"))]
        dis[leaf] = strings(t.find("edit", "visuals", "disableMeskKits"))
    return EternalDrawing(meshes, bake, leaves, kits, wk, ex, dis)


def own_wound_kits(decls: dict, demon: str) -> dict:
    """{wound leaf: the kits its 2016 gorewounds decl shows} for the demon's own wounds: a pack's folder holds every
    member's, and members share leaf names (head_severed), so only the demon's folder (rules.gore.graph.wound_dir)."""
    from mounts.doom_eternal.eternal.rules.gore import graph as GG

    own = GG.wound_dir(demon)
    return {n.rsplit("/", 1)[-1]: OP.decl_kits(t) for (ty, n), t in decls.items()
            if ty == "gorewounds" and n.startswith(own)}


def check(demon: str, view, decls: dict, scripts: dict, salt: str, md6def: str, sync: dict | None,
          gore: dict | None, limit: int = 150, names: dict | None = None) -> dict:
    """Every model of the demon the gore table names: its own (``md6def``, its container ``gore["container"]``) and
    each sync helper body (``gore["helpers"]``: entity, container)."""
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.gore import EternalGore

    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    from mounts.doom_eternal.eternal.rules.model import kits as K

    g = EternalGore(P.inventory(demon))
    from mounts.sdk.core import package

    body_kits = K.mesh_kits(EternalDecls(P.inventory(demon)), package.load(demon).source["entity"])
    cache = P.cache(demon) / "gore-masks"
    port_wk = own_wound_kits(decls, demon)
    # the generated tables carry the brain's name (the emit report's ``scripts.generated``), else the demon's
    names = names or {}
    hides_main = OP.lua_hides(scripts.get(f"lib/{names.get('gore') or demon + '_gore'}.lua", ""))
    helpers = OP.sync_hides(scripts.get(f"lib/{names.get('sync') or demon + '_sync'}.lua", ""))
    target_kills, helper_kills = [], []
    for k in (sync or {}).get("kills", []):
        by = k.get("wounds_by_participant") or {}
        target_kills.append((k["name"], [w["wound"] for w in by.get("target", [])]))
        for role, ws in by.items():
            if role != "target":
                helper_kills.append((k["name"], [w["wound"] for w in ws]))
    models = []
    if gore and gore.get("container"):
        models.append((md6def, gore["container"], hides_main, OP.wound_sets(sorted(hides_main), target_kills)))
    for h in (gore or {}).get("helpers") or []:
        ent = h["entity"]
        tree = decls.get(("entitydef", ent), "")
        m = re.search(r'model = "(?:mods/%s/)?([^"]+\.md6)"' % re.escape(salt), tree)
        table = helpers.get(ent, {})
        if m:
            models.append((m.group(1), h["container"], table, OP.wound_sets(sorted(table), helper_kills)))
    out = {"models": [], "holes": 0, "eternal_room": 0}
    for md6, container, hides, sets in models:
        text = decls.get(("md6def", md6)) or ""
        mesh = re.search(r'mesh "([^"]+)\.md6mesh"', text)
        path = view.path("generated/basemodel/" + mesh.group(1) + ".bmd6model") if mesh else None
        et = _eternal(g, container, cache, {}, body_kits)
        if path is None or not Path(path).is_file() or et is None:
            out["models"].append({"md6def": md6, "error": "no emitted mesh" if et else "no Eternal bake"})
            continue
        port = OP.Surfaces.read(Path(path).read_bytes())
        rows = compare(port, OP.gore_pairs(text), port_wk, hides, et, sets, limit=limit)
        out["models"].append({"md6def": md6, "container": container, "rows": rows})
        out["holes"] += sum(r["holes"] for r in rows if r["fails"])
    return out


def text(out: dict, n: int = 12) -> str:
    bad = [(m["md6def"], r) for m in out["models"] for r in m.get("rows", []) if r["fails"]]
    sets = sum(len(m.get("rows", [])) for m in out["models"])
    edge = sum(r["holes"] for m in out["models"] for r in m.get("rows", []) if not r["fails"])
    lines = [f"openings: {out['holes']} line(s) of sight see the room in the port where Eternal's drawing shows body, "
             f"in {len(bad)} of {sets} wound set(s) on {len(out['models'])} model(s) ({edge} more along cut edges, "
             f"under {EDGE_SHARE:.0%} of a set's lines)"]
    for md6, r in bad[:n]:
        lines.append(f"  {md6.rsplit('/', 1)[-1]}: {r['set']}: {r['holes']} of {r['rays']} "
                     f"(the room in the port {r['port_room']}, in Eternal {r['eternal_room']})")
    own = [(m["md6def"], r) for m in out["models"] for r in m.get("rows", []) if r["eternal_room"] and not r["holes"]]
    for md6, r in sorted(own, key=lambda x: -x[1]["eternal_room"])[:4]:
        lines.append(f"  Eternal's own: {md6.rsplit('/', 1)[-1]}: {r['set']}: the room in {r['eternal_room']} of "
                     f"{r['rays']} in both")
    return "\n".join(lines) + "\n"


__all__ = ["check", "compare", "text", "EternalDrawing"]
