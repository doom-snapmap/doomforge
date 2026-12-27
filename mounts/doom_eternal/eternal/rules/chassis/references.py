"""Every name the demon's text names that resolves to DOOM 2016 content (lane TY10).

``scan(folder)`` reads every decl (``.decl``) under an emitted mod folder or a
contribution tree and lists each quoted or material-value name that the
installed game's indexes hold (by name or by its ``.tga``-less form) and that is
not this mod's own (``mods/<salt>/``, ``md6/mods/<salt>/``, ``mods/{{salt}}/``).
Each is classified:

* ``render program`` / ``render parameter``: a 2016 renderProg or renderParm (engine
  built-ins a material or fx event must name);
* ``generic base``: one of ``ALLOWED`` with its reason (generic bases the decls
  inherit, engine light falloffs, the player-weapon damage keys, ...);
* ``game content``: anything else -- the fidelity bar allows none.

``python -m doomforge.eternal.rules.chassis.references <folder>`` prints the table.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

from mounts.sdk.doom2016.decls.blood import BLOOD_FOLDER

_QUOTED = re.compile(r'"([^"\s]+)"')
_LOCAL_IDENT = re.compile(r'^\s*(tag|subWeb|prop|parent|joint|jointName|name|node|alias|group)\s*=?\s*"[^"]*"', re.M)
_MATERIAL_VALUE =re.compile(r"^[a-z0-9]+\t([^\s{][^\s]*)$", re.M)
# a bare path value in the indented decl grammars (a breakable's model, trail particles and decal lists;
# an articulated figure's model): "<key> <path>" or "<path>" alone on a line
_BARE_VALUE = re.compile(r"^\s*(?:[A-Za-z][A-Za-z0-9_]*\s+)?([A-Za-z0-9_]+/[^\s{}\"]+)\s*$", re.M)


def allowed() -> dict[tuple[str, str], str]:
    from mounts.doom_eternal.eternal.rules.chassis import build
    from mounts.doom_eternal.eternal.rules.effects import fxbuild

    rows = {k: v for k, v in build.STOCK.items()}
    for m in set(fxbuild.LIGHTS.values()):
        rows[("material", m)] = "engine light falloff (2016 lights sample only the engine light atlas)"
    from mounts.doom_eternal.eternal.rules.chassis import threat

    for n in threat.counterpart_decls():
        rows[("damage", n)] = "player weapon damage decl named as a damage-scale key (draws nothing)"
    rows[("snapEditorEntityDef", "demons/demon_base")] = "generic Toybox demon row base"
    rows[("entityDamage", "zion/ai/default")] = "generic AI damage groups"
    rows[("aiThreatManagement", "threat/default")] = "generic pain thresholds"
    # gore (lane TY12): the player's full-body-gib view shake and rumble, the AI figures' clip material --
    # engine-generic, no demon's gore, ragdoll or wound asset (bullet-hole decals are the mod's own; the blood decals
    # are DOOM 2016's own, borrowed: scan() below)
    from mounts.doom_eternal.eternal.rules.gore import build as gore_build

    rows[gore_build.SHAKE] = "the player's full-body-gib view shake (generic, names no demon)"
    rows[gore_build.RUMBLE] = "the player's full-body-gib controller rumble (generic)"
    rows[("material", "textures/common/ai_hitbox")] = "engine clip material every 2016 AI figure names"
    # glory kills (doomforge.eternal.rules.sync): what the player must hold or not hold for a kill, the player as a
    # participant, and the player body a kill's clip plays on and its events carrier inherits; the player's, no demon's
    from mounts.doom_eternal.eternal.rules.sync import interactions as SI, plan as SP, web as SW

    for names in SI.INVENTORY_2016.values():
        for n in names:
            rows[("*", n)] = "a player weapon or ammo a glory kill requires or refuses (names the player's, draws nothing)"
    rows[("*", SI.BERSERK_FISTS)] = "the player's fists a berserk kill requires (every stock berserk interaction)"
    rows[("*", "berzerkattack/base")] = "the player's berserk attack a glory kill refuses while in use (stock form)"
    rows[("entityDef", SP.PLAYER)] = "the player as a sync participant (matched by ancestry, every stock sync entity)"
    for n in SP.GAME_MODELS.values():
        rows[("md6Def", n)] = "the player body a glory kill's player clip plays on (every stock sync web)"
    rows[("md6Def", SW.PLAYER_BODY_2016)] = "the player body the kill clips' event carrier inherits (clip_events)"
    from mounts.doom_eternal.eternal.rules.chassis import aibuild as _AB

    # the teleport-in is DOOM 2016's own: the spawn entity of its largest demons, sized by the demon's height
    rows[("entityDef", _AB.TELEPORT_ENTITYDEF)] = "DOOM 2016's own teleport-in (borrowed, sized by fxSizeScalar)"
    # a wave's emitter sound is an entity in 2016: the speaker base its own waves' sound entities inherit (R-RF1)
    rows[("entityDef", _AB.WAVE_SPEAKER)] = "the speaker base of a wave's sound entity (2016's emitterSound is an entityDef)"
    # the emitter's own engine-generic names (recipe engine_generic) and edit copies
    for n, why in (("ai/conductor/coop/snapmap_default", "SnapMap encounter conductor (edit copy)"),
                   ("_emptyname", "engine empty material")):
        rows[("*", n)] = why
    return rows


def _observer_players(text: str) -> set[str]:
    """Stock player resources used exclusively by the matching observer role."""
    from mounts.sdk.core.decl.decltext import parse, unquote
    from mounts.doom_eternal.eternal.rules.sync import observer
    from mounts.doom_eternal.eternal.rules.sync.plan import items

    matches = Counter()
    if '"idSyncEntity"' in text and ("thirdPersonParticipants" in text or "participants" in text):
        root = parse(text)
        if unquote(root.scalar("class") or "") == "idSyncEntity":
            for block_name in ("participants", "thirdPersonParticipants"):
                for row in items(root.find("edit", block_name)):
                    role = unquote(row.scalar("animSetName") or "")
                    entity = unquote(row.scalar("entityDef") or "")
                    if block_name == "thirdPersonParticipants" and role == observer.PLAYER and entity == "player/mp" and unquote(row.scalar("spawnAction") or "") == "SPAWN_NEVER":
                        matches[entity] += 1
                    if role in (observer.HELPER, observer.FP_SAW_ROLE) and entity == "gore/player/mp_chainsaw" and unquote(row.scalar("type") or "") == "HELPER":
                        matches[entity] += 1
                        skin = unquote(row.scalar("customSkinItem") or "")
                        if skin == "weapon/player/coop/loadout/chainsaw_mp_base":
                            matches[skin] += 1
    if "modelInfos" in text and (observer.PLAYER in text or observer.FP_SAW_ROLE in text):
        from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
        props = parse_text(text).find("props")
        models = props.find("modelInfos") if props else None
        for row in models.children if models else ():
            fields = tuple(map(unq, row.head))
            if fields in ((observer.PLAYER_GAME, observer.PLAYER), (observer.SAW_GAME, observer.HELPER),
                          (observer.SAW_GAME, observer.FP_SAW_ROLE)):
                matches[fields[0]] += 1
    return {name for name, count in matches.items() if text.count('"' + name + '"') == count}


def scan(folder: Path, stock=None, salt: str | None = None) -> list[dict]:
    if stock is None:
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.sdk.local_paths import resolve_local_path

        stock = StockIndex(Path(resolve_local_path("DOOM_INSTALL")))
    from mounts.sdk.doom2016.snapmap import contract as snapmap

    ok = allowed()
    ok.update({("*", n): why for n, why in snapmap.borrowed(stock).items()})
    # the death burn-away is DOOM 2016's own (borrowed): the stock names its items carry
    from mounts.sdk.doom2016.effects import burnaway
    from mounts.doom_eternal.eternal.rules.effects.burnaway import STOCK_REASON

    ok.update({key: STOCK_REASON for key in burnaway.stock(stock).stock_names()})
    own = re.compile(r"^(md6/)?mods/(\{\{salt\}\}|" + (re.escape(salt) if salt else r"[a-z][a-z0-9]{7}") + r")/", re.I)
    seen: dict[tuple[str, str, str], dict] = {}
    for path in sorted(Path(folder).rglob("*.decl")):
        rel = path.relative_to(folder).as_posix()
        # an edit copy at a game path is the game's own decl, carried edited (the emitter's conductor/whitelists)
        if "generated/decls/" in rel and not re.search(r"(^|/)mods/", rel):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        players = _observer_players(text) if "thirdPerson" in text else ()
        # local identifiers (an md6Def's tag and joint names, an animWeb's subWeb and node
        # names) are not references, even when one spells like a game decl ("light", "melee")
        text = _LOCAL_IDENT.sub("", text)
        names = set(_QUOTED.findall(text)) | set(_MATERIAL_VALUE.findall(text)) | set(_BARE_VALUE.findall(text))
        for raw in names:
            name = raw.split("$", 1)[0]
            if own.match(name) or not re.search(r"[a-z_]", name):
                continue
            candidates = [name] + ([name[:-4]] if name.lower().endswith(".tga") else [])
            types = set()
            for c in candidates:
                types |= stock.types_of(c)
            if not types:
                continue
            key_type = sorted(types)[0]
            if "renderProg" in types:
                cls, why = "render program", "engine render program"
            elif types == {"renderParm"}:
                cls, why = "render parameter", "engine render parameter (material and fx parameter slots)"
            else:
                why = next((ok[(t, c)] for t in sorted(types) for c in candidates if (t, c) in ok), None) \
                    or ok.get(("*", name))
                if name in players:
                    why = "stock multiplayer player or carried chainsaw in its observer role"
                if not why and types == {"material"} and name.lower().startswith(BLOOD_FOLDER):
                    why = ("DOOM 2016's own blood decal (blood colour, splatters and pools are borrowed, owner "
                           "2026-11-16; doom2016.decls.blood)")
                cls ="generic base" if why else "game content"
                why = why or "2016 content a ported demon must not borrow"
            row = seen.setdefault((key_type, name, cls), {"name": name, "types": sorted(types), "class": cls,
                                                     "reason": why, "named_by": []})
            if rel not in row["named_by"]:
                row["named_by"].append(rel)
    return sorted(seen.values(), key=lambda r: (r["class"], r["name"]))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    rows = scan(Path(argv[0]))
    for r in rows:
        print(f"{r['class']:15} {'/'.join(r['types']):22} {r['name']:70} {len(r['named_by']):3}  {r['reason']}")
    bad = [r for r in rows if r["class"] == "game content"]
    print(f"{len(rows)} names resolve to DOOM 2016 content; {len(bad)} of them are game content")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
