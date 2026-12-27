"""The roster and every demon's cases, read from its package and its emit (no game, no per-demon code).

A case is a dict: ``{"id", "kind", "demon", "expect": {...}, "drive": {...}}``. ``kind`` is one of KINDS; ``expect`` is
what the demon's own data says the live run must see; ``drive`` is what the live runner does (tools.roster.live), as
data. ``plan(target)`` gives every case of one demon, of one pack (its members' cases in the pack's folder and the
pack's own isolation cases) or of ``all``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

#: the live kinds every emitted demon has cases of (the offline "emit" and "gate" come first); isolation: one demon of a
#: mod killed while another of the same mod (its twin, or a pack's other member) keeps its brain
KINDS = ("kills", "wounds", "fight", "deaths", "snapmap", "console", "isolation")
PACK_KINDS = ("isolation",)
#: the live kinds only some demons have cases of: weapon_loss, a wound the brain reacts to (its graph's IsWoundActive)
SOME_KINDS = ("weapon_loss",)
#: the damage directions of a wound's allowedDirections (DAMAGEDIR_*) the wound drive shoots from, as its sides
DIRECTIONS = ("FRONT", "FRONTLEFT", "LEFT", "BACKLEFT", "BACK", "BACKRIGHT", "RIGHT", "FRONTRIGHT")


class RosterError(Exception):
    pass


@dataclass(frozen=True)
class Member:
    """One demon as the harness tests it: in its own emit's folder, or in a pack's."""
    demon: str
    folder: Path                 # the emitted mod folder
    pack: str | None = None      # the pack whose folder it is, or None for the demon's own emit

    def side(self, table: str) -> Path:
        """A side table beside the folder (``<folder>.<table>.json``, a pack's per member)."""
        stem = f"{self.folder}.{self.demon}" if self.pack else str(self.folder)
        return Path(f"{stem}.{table}.json")

    @property
    def emitted(self) -> bool:
        return self.folder.is_dir() and self.side("sync-expected").is_file() and self.side("gore-expected").is_file()


def _paths():
    from mounts.sdk.core import paths as P
    return P


def roster() -> list[str]:
    """Every package of kind ``enemy`` under doomforge/demons (the folder name is the id)."""
    from mounts.sdk.core import package as PK

    out = []
    for f in sorted(PK.DEMONS.glob("*/package.json")):
        raw = json.loads(f.read_text(encoding="utf-8"))
        if raw.get("kind") == "enemy":
            out.append(f.parent.name)
    return out


def packs() -> list[str]:
    """Every declared demon pack, including a pack with its first member."""
    from mounts.sdk.core import package as PK

    return [PK.load_mod(f).id for f in sorted(PK.DEMONS.glob("*.mod.json"))]


def pack_members(pack: str) -> list[str]:
    from mounts.sdk.core import package as PK
    return [p.id for p in PK.load_mod(pack).packages]


def member(demon: str, pack: str | None = None) -> Member:
    return Member(demon, _paths().mods(pack or demon), pack)


# ------------------------------------------------------------------------------------------------ what the emit wrote
def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _emitted(folder: str):
    from mounts.doom_eternal.eternal.ledger.collect import emitted_from_mod
    return emitted_from_mod(Path(folder))


def _report(m: Member) -> dict:
    r = _json(Path(f"{m.folder}.emit.json"))
    return (r.get("members") or {}).get(m.demon, r) if m.pack else r


def _brain(demon: str) -> dict:
    return _json(_paths().REPO / "doomforge" / "demons" / demon / "brain.json")


def approach_of(validation: dict) -> str:
    """The side a sync interaction's own validation lets the player in from: an instigator that must be in the air
    comes from above (behind when the slide move is sync_back); otherwise the slide move's side; else the front."""
    states = str(validation.get("validInstigatorStates") or "")
    slide = str(validation.get("commonSlideMove") or "")
    side = {"sync_back": "back", "sync_left": "left", "sync_right": "right"}.get(slide, "front")
    if "IN_AIR" in states and "ON_GROUND" not in states:
        return "above_back" if side == "back" else "above"
    return side


def kills(m: Member) -> list[dict]:
    sync = _json(m.side("sync-expected"))
    by_name: dict[str, list[dict]] = {}
    for i in sync.get("interactions") or []:
        by_name.setdefault(i["name"], []).append(i)
    out, seen = [], set()
    for k in sync.get("kills") or []:
        if k.get("alias_of") or k["name"] in seen:
            continue
        seen.add(k["name"])
        inter = by_name.get(k["interaction"]) or []
        val = (inter[0].get("validation") if inter else None) or {}
        weapons = sorted({i.get("requiredEquipt") for i in inter if i.get("requiredEquipt")})
        how = ("chainsaw" if any("chainsaw" in w for w in weapons)
               else "berserk" if any(i.get("requiredBerserk") for i in inter) else "glory")
        approach = approach_of(val)
        out.append({"id": f"{m.demon}:kill:{k['name']}", "kind": "kills", "demon": m.demon,
                    "expect": {"kill": k["name"], "interaction": k["interaction"], "node": k.get("node"),
                               "events": len(k.get("events") or []), "sounds": len(k.get("sounds") or []),
                               "wounds": [w if isinstance(w, str) else w.get("wound") for w in k.get("wounds") or []],
                               "kill_frame": k.get("kill_frame"), "player_release_frame": k.get("player_release_frame")},
                    "drive": {"how": how, "approach": approach, "weapons": weapons,
                              "inputs": sorted({x for i in inter for x in i.get("inputs") or []})}})
    return out


def _allowed(decls: dict, decl_name: str, salt: str) -> list[str]:
    name = decl_name[len(f"mods/{salt}/"):] if decl_name.startswith(f"mods/{salt}/") else decl_name
    text = decls.get(("gorewounds", name)) or ""
    m = re.search(r"allowedDirections\s*=\s*\{(.*?)\}", text, re.S)
    return [d[len("DAMAGEDIR_"):] for d in re.findall(r'"(DAMAGEDIR_[A-Z]+)"', m.group(1))] if m else []


def wounds(m: Member) -> list[dict]:
    gore = _json(m.side("gore-expected"))
    decls, _scripts, salt = _emitted(str(m.folder))
    out = []
    for w in gore.get("wounds") or []:
        decl = (w.get("port") or {}).get("decl")
        if not w.get("alive") or not decl:
            continue          # a wound the living demon cannot show (a death or kill wound), or one 2016 carries none of
        allowed = _allowed(decls, decl, salt)
        out.append({"id": f"{m.demon}:wound:{w['wound']}", "kind": "wounds", "demon": m.demon,
                    "expect": {"wound": w["wound"], "threshold": w.get("threshold"), "allowed": allowed,
                               "hides": len((w.get("port") or {}).get("hidden_meshes") or [])},
                    "drive": {"side": "AUTO" if allowed else "FRONT"}})
    return out


_VIA = re.compile(r'viaNode\s*=\s*"([^"]+)"')
_DEST = re.compile(r'(?:destinationNode|destNode)\s*=\s*"([^"]+)"')


def _short(node: str) -> str:
    return "/".join(node.split("/")[-2:])


def actions_of(texts: list[str]) -> set[str]:
    """The animWeb nodes a brain plays as actions: every node its combat graph's states and its attack graph's entries
    pass through (viaNode), less the nodes they come to rest on (destinationNode, destNode: the combat idle). An
    attack, an evade, a throw, a taunt is a via; the idle a state returns to is a destination. Read on the three ports'
    graphs and checked on R-LV9's four live runs (tests/fixtures)."""
    vias = {_short(n) for t in texts for n in _VIA.findall(t)}
    rests = {_short(n) for t in texts for n in _DEST.findall(t)}
    return vias - rests


def fight_expect(m: Member) -> dict | None:
    """What a demon's brain plays in a fight, from its brain description and the modules its emit carries: the combat
    graph's states, its actions (actions_of over the graph and the attack graph) and, of them, its attacks (the attack
    graph's)."""
    brain = _brain(m.demon)
    lib = m.folder / "scripts" / "lib"
    graph = next((r["output"][:-4] for r in brain["sources"] if r["mode"] == "fsm"), None)
    attackgraph = next((r["output"] for r in brain["sources"] if "attackgraph" in r["output"]), None)
    texts = {name: (lib / name).read_text(encoding="utf-8") for name in (f"{graph}.lua", attackgraph)
             if name and (lib / name).is_file()}
    if not graph or f"{graph}.lua" not in texts:
        return None
    from mounts.doom_eternal.eternal.audit.brain import load_graph
    g = load_graph(lib, graph)
    states = sorted({s for f in g["fsms"].values() for s in f["states"]})
    actions = actions_of(list(texts.values()))
    attacks = actions_of([texts[attackgraph]]) if attackgraph in texts else set()
    if not states or not actions:
        return None
    return {"graph": graph, "states": len(states), "state_names": states, "actions": sorted(actions),
            "attacks": sorted(attacks)}


def fight(m: Member) -> list[dict]:
    exp = fight_expect(m)
    if exp is None:
        return []
    return [{"id": f"{m.demon}:fight", "kind": "fight", "demon": m.demon, "expect": exp,
             "drive": {"dist": 700, "seconds": 25}}]


_TRANSITION = re.compile(r"\{ -- \[\d+\] (\S+)\n(.*?)\n  \},", re.S)
_WOUND_COND = re.compile(r'IsWoundActive", params = \{ (invertLogic = true, )?woundList = \{ ([^}]*)\}')
_RANGE = re.compile(r"cardinalDistanceRange = \{ ([^}]*)\}")


def wound_branches(m: Member) -> dict:
    """The brain's wound-driven branches, from the converted combat graph's own transitions: for each wound an
    IsWoundActive condition names, the states its links enter once the wound is open (and every state of a child FSM
    they run), the states only links that need the wound closed enter (the weapon's attacks, barred after it), and the
    distance windows (metres; Shared_TargetDistanceFilter's cardinalDistanceRange) of the branch's links. A demon whose
    graph names no wound has none."""
    brain = _brain(m.demon)
    graph = next((r["output"][:-4] for r in brain["sources"] if r["mode"] == "fsm"), None)
    lib = m.folder / "scripts" / "lib"
    if not graph or not (lib / f"{graph}.lua").is_file():
        return {}
    text = (lib / f"{graph}.lua").read_text(encoding="utf-8")
    links = []
    for _name, body in _TRANSITION.findall(text):
        to = re.search(r'\n    to = "([^"]+)"', body)
        fsm = re.search(r'fsm = "([^"]+)"', body)
        if not to:
            continue
        conds = [(bool(inv), re.findall(r'"([^"]+)"', names)) for inv, names in _WOUND_COND.findall(body)]
        rng = _RANGE.search(body)
        window = None
        if rng:
            lo = re.search(r"minRange = ([\d.]+)", rng.group(1))
            hi = re.search(r"maxRange = ([\d.]+)", rng.group(1))
            window = [float(lo.group(1)) if lo else 0.0, float(hi.group(1)) if hi else None]
        links.append({"fsm": fsm.group(1) if fsm else None, "to": to.group(1), "conds": conds, "window": window})
    from mounts.doom_eternal.eternal.audit.brain import load_graph
    fsms = load_graph(lib, graph)["fsms"]
    child_of = {s: st.get("child") for f in fsms.values() for s, st in f["states"].items()}
    out: dict = {}
    for wound in sorted({w for lk in links for _inv, ws in lk["conds"] for w in ws}):
        opened = {lk["to"] for lk in links if any(not inv and wound in ws for inv, ws in lk["conds"])}
        closed = {lk["to"] for lk in links if any(inv and wound in ws for inv, ws in lk["conds"])}
        branch_fsms = {child_of[s] for s in opened if child_of.get(s)}
        branch = set(opened) | {s for f in branch_fsms if f in fsms for s in fsms[f]["states"]}
        windows: dict = {}
        for lk in links:
            if lk["fsm"] in branch_fsms and lk["window"]:
                windows.setdefault(lk["to"], []).append(lk["window"])
        out[wound] = {"enters": sorted(opened), "branch": sorted(branch), "barred": sorted(closed - branch),
                      "windows": windows}
    return out


def weapon_loss(m: Member) -> list[dict]:
    """A wound the brain reacts to (its graph's IsWoundActive): the demon fights, the wound is opened, and it fights
    on; after the opening its brain must run the wound's branch, never enter a state only the unwounded links reach,
    and enter a distance-gated state only inside that link's window."""
    living = {c["expect"]["wound"]: c for c in wounds(m)}
    out = []
    for wound, br in wound_branches(m).items():
        tail = wound.rsplit("/", 1)[-1]
        if tail not in living or not br["branch"]:
            continue
        w = living[tail]
        out.append({"id": f"{m.demon}:weapon_loss:{tail}", "kind": "weapon_loss", "demon": m.demon,
                    "expect": dict(br, wound=tail, threshold=w["expect"]["threshold"]),
                    "drive": {"side": w["drive"]["side"], "before_s": 20, "after_s": 30, "dist": 700,
                              "window_s": 20}})
    return out


def _names(m: Member) -> dict:
    return _report(m).get("names") or {}


def deaths(m: Member) -> list[dict]:
    names = _names(m)
    if not names.get("entitydef"):
        return []
    from mounts.sdk.doom2016.checks import death as D
    decls, _scripts, salt = _emitted(str(m.folder))
    own = names["entitydef"][len(f"mods/{salt}/"):]
    ent = next((e for e in D.entities(decls) if e.name == own), None)
    return [{"id": f"{m.demon}:death:plain", "kind": "deaths", "demon": m.demon,
             "expect": {"entity": names["entitydef"], "fx": ent.fx if ent else None, "burn": "FX_START_DEATH_2",
                        "removed_within_s": 20},
             "drive": {"how": "damage"}}]


def placeable(m: Member) -> str | None:
    """The mod's placed encounter that spawns this demon (``mods/<salt>/snapmaps/placeablesnapaiencounter/<x>``)."""
    from mounts.sdk.core.decl.decltext import parse, unquote
    from mounts.sdk.core.decl.inherit import resolved

    decls, _scripts, salt = _emitted(str(m.folder))
    names = _names(m)
    prefix = f"mods/{salt}/"
    encounter = names.get("encounter") or ""
    if not encounter.startswith(prefix):
        return None

    def tree_of(kind, name):
        text = decls.get((kind, name[len(prefix):])) if name.startswith(prefix) else None
        return parse(text) if text else None

    def selects(name):
        wrapper = resolved(tree_of, "entitydef", name)
        return wrapper and unquote(wrapper.scalar("edit", "encounterToSpawn")) == encounter

    if names.get("toybox"):
        tile = resolved(tree_of, "snapeditorentitydef", names["toybox"])
        name = unquote(tile.scalar("edit", "entityDef")) if tile else None
        return name if name and selects(name) else None
    matches = [prefix + name for kind, name in decls if kind == "entitydef"
               and name.startswith("snapmaps/placeablesnapaiencounter/") and selects(prefix + name)]
    return matches[0] if len(matches) == 1 else None


def snapmap(m: Member) -> list[dict]:
    rep = _report(m)
    sm, names = rep.get("snapmap") or {}, rep.get("names") or {}
    where = placeable(m)
    if not where or not sm:
        return []
    return [{"id": f"{m.demon}:snapmap", "kind": "snapmap", "demon": m.demon,
             "expect": {"placeable": where, "toybox": names.get("toybox"), "encounter": names.get("encounter"),
                        "entitydef": names.get("entitydef"), "stands_in_for": sm.get("stands_in_for"),
                        "spawn_flag": sm.get("spawn_flag"), "kill_stat": sm.get("kill_stat"),
                        "score": (sm.get("score") or {}).get("baseScore")},
             "drive": {"spawn_wait_s": 8}}]


def console(m: Member) -> list[dict]:
    sm = _report(m).get("snapmap") or {}
    if not sm.get("stands_in_for"):
        return []
    return [{"id": f"{m.demon}:console", "kind": "console", "demon": m.demon,
             "expect": {"against": sm["stands_in_for"], "gate": f"python -m doomforge gate {m.demon} --console PORT STOCK"},
             "drive": {"phases": ["idle", "walk", "attack", "hits", "die", "burn"]}}]


def member_cases(m: Member) -> list[dict]:
    """Every case of one demon: its emit and gate, then its live kinds (none when it has not been emitted)."""
    out = [{"id": f"{m.demon}:emit", "kind": "emit", "demon": m.demon, "expect": {"exit": 0},
            "drive": {"command": ["-m", "doomforge", "emit", m.pack or m.demon]}},
           {"id": f"{m.demon}:gate", "kind": "gate", "demon": m.demon, "expect": {"verdict": "pass"},
            "drive": {"command": ["-m", "doomforge", "gate", m.demon] + (["--mod", str(m.folder)] if m.pack else [])}}]
    if not m.emitted:
        return out
    for f in (kills, wounds, fight, deaths, snapmap, console, weapon_loss):
        out += f(m)
    if not m.pack:
        # two of the demon in its own mod: one killed, the other keeps its brain (one Lua state serves both)
        out.append(_isolation(m.demon, m.demon, None))
    return out


def _isolation(killed: str, other: str, pack: str | None) -> dict:
    return {"id": f"{pack + '/' if pack else ''}isolation:{killed}->{other}", "kind": "isolation", "demon": killed,
            **({"pack": pack} if pack else {}),
            "expect": {"killed": killed, "keeps_fighting": other, "twin": killed == other},
            "drive": {"modes": ["kill", "control"], "dist": 700, "seconds": 25, "wait_after_s": 12}}


def pack_cases(pack: str) -> list[dict]:
    demons = pack_members(pack)
    out = []
    for d in demons:
        for c in member_cases(member(d, pack)):
            if c["kind"] == "emit" and d != demons[0]:
                continue                              # one emit writes the whole pack
            out.append(dict(c, pack=pack, id=f"{pack}/{c['id']}"))
    for killed in demons:
        for other in demons:
            if other != killed:
                out.append(_isolation(killed, other, pack))
    return out


def plan(target: str) -> list[dict]:
    """Every case of ``target``: a demon of the roster, a pack, or ``all`` (every demon, then every pack)."""
    if target == "all":
        out = []
        for d in roster():
            out += member_cases(member(d))
        for p in packs():
            out += pack_cases(p)
        return out
    if target in packs():
        return pack_cases(target)
    if target in roster():
        return member_cases(member(target))
    raise RosterError(f"{target} is no demon of the roster ({', '.join(roster())}) and no pack ({', '.join(packs())})")


def counts(cases: list[dict]) -> dict:
    c: dict = {}
    for x in cases:
        key = (x.get("pack") or x["demon"], x["kind"])
        c[key] = c.get(key, 0) + 1
    return c


__all__ = ["KINDS", "PACK_KINDS", "Member", "actions_of", "fight_expect", "RosterError", "roster", "packs", "pack_members", "member",
           "approach_of", "member_cases", "pack_cases", "plan", "placeable", "counts"]
