"""The test map of a demon or a pack, built from its own emit: the arena room with each demon's placed encounter.

The room is ``rooms/arena.rawmap.json`` (the first port's room every live bench has used: one arena, its doors, the player
start), its own encounter taken out. Each demon of the case is placed by its mod's placed encounter (the emit's
``placeablesnapaiencounter``), ``SPACING`` units apart along x; a demon with a berserk kill gets the stock berserk
pickup spawner beside the player start, as its kills need. The map's mod row names the mod's salt and the encounters it
places; the product resolves them from the installed mod. Checked with the corpus validator.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOM = Path(__file__).with_name("rooms") / "arena.rawmap.json"
SPACING = 1400.0
BERSERK = "snapmaps/pickups/coop_pickup_spawner_powerup_berserk"
# The berserk pickup spawner (idSnapMapGameEntity_Spawner) holds one entity reference and no variable reference, read
# from the engine's own refusals: the encounters' (0, 0) makes it refuse the map ("Invalid Entity EntRefs ... expected
# 1 got 0", then "VarRefs ... expected 0 got 1" for (1, 1); GetLocalSavedMapEdit's RepairAndMigrate 4).
BERSERK_REFS = (1, 0)


def build(placeables: list[str], salt: str, name: str, out: Path, berserk: bool = False, *,
          host_side=None, direct_actor=False) -> dict:
    """Write the map placing every placeable (``mods/<salt>/snapmaps/placeablesnapaiencounter/<x>``) and return its
    plan (the unique ids, the positions, the validator's findings)."""
    import sys

    repo = Path(__file__).resolve().parents[3]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from src.corpus_validator import validate_rawmap
    from mounts.sdk.doom2016.rawmap.document import SnapMapDocument
    from tools.snapmap_contract import bench as B
    from tools.snapmap_contract import maprows

    m = json.loads(ROOM.read_text(encoding="utf-8"))
    own = [e["uniqueId"] for e in m["entities"] if e["entityDef"]["inherit"].startswith("mods/")]
    at = next(e for e in m["entities"] if e["uniqueId"] == own[0])["entityDef"]["state"]["edit"]["spawnPosition"]
    start = next((e for e in m["entities"] if e["entityDef"]["inherit"] == "player/coop/player_start"), None)
    if host_side is not None:
        if host_side not in ("front", "rear") or len(placeables) != 1 or berserk or start is None:
            raise ValueError("An unprovoked encounter needs one enemy and one player start")
        if host_side == "front":
            at = dict(at, x=-600.0, y=0.0)
            start["entityDef"]["state"]["edit"]["spawnPosition"].update(x=400.0, y=0.0)
        # The arena's original starts put the player 600 units behind a default-yaw encounter.
    refs = {} if direct_actor else B.palette_refs(placeables[0])
    for p in placeables:
        # A named idAI2 with only a pose saves with empty entity and variable reference lanes.
        refs.setdefault(p, (0, 0) if direct_actor else B.PLACEABLE_REFS)
    doc = SnapMapDocument(m, refs)
    doc.remove_entities(own)
    m.pop("snapmap-plus", None)
    plan = {"map": name, "salt": salt, "entities": {}}
    if start is not None:                     # the map's player start: the runner measures the map-to-world offset by it
        sp0 = start["entityDef"]["state"]["edit"]["spawnPosition"]
        plan["start"] = [sp0.get("x", 0.0), sp0.get("y", 0.0), sp0.get("z", 0.0)]

    def place(cls, inherit, pos, label):
        uid = doc.next_safe_uid()
        doc.data["entities"].append(doc.build_simple_entity(cls, uid, inherit, {"spawnPosition": pos}, label))
        doc.extend_instance_entities(uid, 0)
        doc.add_entity_refs(uid, inherit)
        plan["entities"][label] = {"uid": uid, "at": [pos["x"], pos["y"], pos["z"]]}

    seen: dict = {}
    for i, p in enumerate(placeables):
        tail = p.rsplit("/", 1)[-1]
        seen[tail] = seen.get(tail, 0) + 1                # a demon placed twice: <name>, <name>#2
        place("idAI2" if direct_actor else B.PLACEABLE_CLASS, p,
              {"x": at.get("x", 0.0) + SPACING * i, "y": at.get("y", 0.0), "z": at.get("z", 0.0)},
              tail if seen[tail] == 1 else f"{tail}#{seen[tail]}")
    if berserk and start is not None:
        sp = start["entityDef"]["state"]["edit"]["spawnPosition"]
        refs.setdefault(BERSERK, BERSERK_REFS)
        place(B._class_of_installed()(BERSERK), BERSERK,
              {"x": sp.get("x", 0.0) + 150.0, "y": sp.get("y", 0.0), "z": sp.get("z", 0.0) - 0.05}, "berserk")
    data = json.loads(doc.serialize())
    # the rows in the product's current shape (format 3 local rows): the product refuses an earlier member
    maprows.set_rows(data, [maprows.local_row(salt, name, list(dict.fromkeys(placeables)))])
    rpt = validate_rawmap(data)
    plan["validator"] = {"safe": rpt.is_safe(),
                         "findings": [f"{f.severity} {f.code} {f.message}" for f in getattr(rpt, "findings", [])]}
    if not rpt.is_safe():
        raise ValueError("the corpus validator refuses the map: " + "; ".join(plan["validator"]["findings"][:5]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return plan


__all__ = ["build", "ROOM", "SPACING", "BERSERK"]
