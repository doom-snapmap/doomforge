"""Several Eternal packages as one mod: ``python -m doomforge emit <pack>``.

One mod folder, one salt, one ``mod.json``. Each package of the pack is emitted by its own :class:`Emitter` (a
member) with the stages it runs alone, on the pack's shared ground:

* **one salt and one name map**: a name two demons carry is the same salted name;
* **each file once**: a member's files are a layer over what the earlier members carried. A path an earlier member
  carries with the same bytes is not stored again (the layer images of DOOM Eternal's multilayer materials, the
  effect images, the script library, a shared decl); with other bytes the first member's are kept and the report
  lists the path (``differs``: a rule that gave two answers for one Eternal name, so not yet general). The edit
  copies of game files (the conductor, the stock encounters a demon joins) are composed: each member adds its row to the
  copy the earlier ones carry; so are the md6Defs every demon's kills extend (the player body and blade:
  each member adds its kills' clips, aliases and props, doom2016.anim.md6compose). A path left in ``differs`` fails
  the pack's emit: a pack serves every member what its own emit serves, never the first member's alone (R-SK1);
* **one virtual-texture family** ``mods/<salt>/<pack id>`` for every member's board
  (:mod:`doomforge.doom2016.vt.family`): one record of the game's 31 whatever the number of demons, a material
  several demons name placed once, each demon's pages in a member file of its own while squares last;
* **per-demon data side by side**: each demon's models, clips, decls, scripts and expected tables
  (``<pack>.<demon>.gore-expected.json`` beside the folder).
* **sound banks by consumer**: each event is registered once across the pack.

The first package's files are what its own emit writes at the same salt, except the files the design changes: the
board's family name (so each board material's ``landpagefile``; the member's bytes are the same), ``mod.json``
(the pack's name and every member's strings), the grouped banks and the composed edit copies. ``python -m doomforge.core.emitdiff``
on the pack and a single emit shows exactly those.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from mounts.sdk.core import package
from mounts.sdk.doom2016.modfolder.modjson import BLOCK_KEY, folder_salt, new_salt, read_existing, store_salts
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

from .base import REPORT_SCHEMA, Carried, EmitError, _doom_root, load_recipe
from .stages.folder import FolderStage

PACK_REPORT_SCHEMA = "doomforge.pack-report.v1"


class LayeredFiles(dict):
    """A member's carried files: its own (what iterating gives, so a stage's passes touch only this demon's files)
    over the pack's (what a lookup also finds, so a file an earlier member carries is not made again)."""

    def __init__(self, base: dict[str, Carried]):
        super().__init__()
        self.base = base

    def __contains__(self, key) -> bool:
        return dict.__contains__(self, key) or key in self.base

    def __getitem__(self, key):
        return dict.__getitem__(self, key) if dict.__contains__(self, key) else self.base[key]

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        return self.base.get(key, default)


def _leaves(root, prefix: str = "") -> dict[str, str]:
    """{exact dotted key: value} of every scalar of a decl tree (list positions kept)."""
    out: dict[str, str] = {}
    for c in root.children or ():
        key = f"{prefix}.{c.key}" if prefix else c.key
        if c.is_block:
            out.update(_leaves(c, key))
        else:
            out[key] = c.value
    return out


def _plan_boards(members):
    """Attribute each plan's material and template reads before the shared bake."""
    boarded = []
    for member in members:
        member._ledger_open()
        try:
            if member._board_plan() is not None:
                boarded.append(member)
        finally:
            member._ledger_close()
    return boarded


def _digest(body) -> str:
    sha = getattr(body, "sha256", None)
    return sha() if callable(sha) else hashlib.sha256(bytes(body)).hexdigest()


def _merge_fields(target: dict, fields: dict, location: str, member: str) -> None:
    """Merge member metadata without silently replacing a translation or editor property."""
    for key, value in fields.items():
        if key not in target:
            target[key] = deepcopy(value)
        elif isinstance(target[key], dict) and isinstance(value, dict):
            _merge_fields(target[key], value, f"{location}.{key}", member)
        elif target[key] != value or type(target[key]) is not type(value):
            raise EmitError(f"{member} conflicts with another pack member at {location}.{key}")


class Pack(FolderStage):
    def __init__(self, pack: str, out: Path, *, doom_root: Path | None = None, log=print, **member_kwargs):
        self.spec = package.load_mod(pack)
        self.out = Path(out)
        self.doom_root = Path(doom_root) if doom_root else _doom_root()
        self.log = log
        self.member_kwargs = member_kwargs
        self.files: dict[str, Carried] = {}
        self.strings: dict[str, dict[str, str]] = {}
        self.differing: list[dict[str, Any]] = []
        self.shared: dict[str, int] = {}
        self.owner_of: dict[str, str] = {}
        self.composed: dict[str, int] = {}          # path -> how many members' parts the composed file holds
        self.not_composed: list[dict[str, str]] = []
        self.family_tokens: dict[str, str] = {}
        # the folder's author part: the pack's own name; FolderStage._write reads it as a recipe
        self.recipe = {"name": self.spec.name,
                       "description": "%s: %s." % (self.spec.name, ", ".join(p.name for p in self.spec.packages))}

    # ---- what a member shares
    def layer(self) -> LayeredFiles:
        return LayeredFiles(self.files)

    def same(self, a: Carried, b: Carried) -> bool:
        if len(a.body) != len(b.body):
            return False
        equal = _digest(a.body) == _digest(b.body)
        if equal:
            self.shared[a.kind] = self.shared.get(a.kind, 0) + 1
            self._shared_bytes = getattr(self, "_shared_bytes", 0) + len(a.body)
        return equal

    def compose(self, first: Carried, later: Carried) -> Carried | None:
        """A file two members write with other bytes that has a composition rule, composed from both: an md6Def every
        demon's kills extend (the player body and its blade: doom2016.anim.md6compose); None when the file has
        no rule or the two texts admit none (the pack then lists it in ``differs`` and the emit fails)."""
        if later.kind != "decl":
            return None
        if "/decls/md6def/" not in later.path.lower().replace("\\", "/"):
            return self._with_references(first, later)
        from mounts.sdk.doom2016.anim import md6compose

        text, why = md6compose.compose(first.body.decode("utf-8", "replace"), later.body.decode("utf-8", "replace"))
        if text is None:
            self.not_composed.append({"path": later.path, "why": why})
            return None
        self.composed[later.path] = self.composed.get(later.path, 1) + 1
        return Carried(later.path, text.encode("utf-8"), later.kind, first.origin, first.source, first.slot)

    def _carries_decl(self, name: str) -> bool:
        tail = f"/mods/{self.salt}/{name}.decl".lower()
        return any(k.lower().replace("\\", "/").startswith("generated/decls/") and k.lower().replace("\\", "/").endswith(tail)
                   for k in self.files)

    def _with_references(self, first: Carried, later: Carried) -> Carried | None:
        """One Eternal decl two members convert with the same values but where one names a decl the other could not:
        each member's generator drops a reference to a decl its own closure does not carry (a shared decl's closure
        follows only its ``inherit``), so a weapon base two demons carry names its ammo in the demon whose closure
        holds that ammo and not in the other (R-RF1: the third and the second ported demons' ``weapon/ai/assault_rifle``,
        ``initialAmmoDecl`` and ``validAmmoDecl`` naming ``ammo/ai/rifle``). The pack carries the named decl, so the text
        that names it serves both members: every value of the other is in it, and what it adds is only references to
        decls the pack carries. Returns that text (counted as composed), else None (the path stays in ``differs``)."""
        from mounts.sdk.core.decl.decltext import DeclSyntaxError, parse, unquote

        try:
            a = _leaves(parse(first.body.decode("utf-8", "replace")))
            b = _leaves(parse(later.body.decode("utf-8", "replace")))
        except DeclSyntaxError:
            return None
        prefix = f"mods/{self.salt}/"

        def adds_only_references(full: dict, lean: dict) -> bool:
            if any(full.get(k) != v for k, v in lean.items()):
                return False
            extra = [unquote(full[k]) or "" for k in full.keys() - lean.keys()]
            return bool(extra) and all(e.startswith(prefix) and self._carries_decl(e[len(prefix):]) for e in extra)

        if adds_only_references(a, b):
            kept = first
        elif adds_only_references(b, a):
            kept = later
        else:
            self.not_composed.append({"path": later.path, "why": "the two texts differ in more than references"})
            return None
        self.composed[later.path] = self.composed.get(later.path, 1) + 1
        return Carried(first.path, kept.body, first.kind, first.origin, first.source, first.slot)

    def differs(self, demon: str, first: Carried, later: Carried) -> None:
        self.differing.append({"path": first.path, "kind": first.kind, "kept": self.owner_of.get(first.path.lower()),
                               "kept_bytes": len(first.body), "other": demon, "other_bytes": len(later.body)})

    def _take(self, member) -> None:
        """Publish this member's finished files, comparing all overlaps, including begin-stage binaries."""
        owner = member.owner
        duplicates = {}
        for key, carried in member.files.items():
            if key in self.files:
                duplicates[key] = carried
            else:
                self.files[key] = carried
                self.owner_of[key] = owner
        for key, carried in duplicates.items():
            first = self.files[key]
            if self.same(first, carried):
                member.files[key] = first
                continue
            # Edit stages build on the earlier member's copy. Other declarations must compose explicitly.
            composed = carried if carried.kind == "edit" else self.compose(first, carried)
            if composed is None:
                self.differs(owner, first, carried)
            else:
                self.files[key] = composed
        _merge_fields(self.strings, member.strings, "strings", owner)
        if editor := member.recipe.get("editor"):
            _merge_fields(self.recipe.setdefault("editor", {}), editor, "editor", owner)

    def script_entry(self, owner: str) -> str:
        """Owned per-weapon entry script filename (`scripts/<owner>.lua`) inside a pack."""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", owner):
            raise EmitError(f"{owner!r} cannot name a packed weapon entry script")
        if owner.lower() == "main":
            raise EmitError("packed weapon owner cannot be 'main'")
        return f"{owner}.lua"

    def weapon_family(self, family_id: str, preferred: str) -> str:
        """Separate same-bit family hints *within* one mod. SnapMap+ assigns symbolic tokens a free bit."""
        family_id = family_id.strip().lower()
        if family_id not in self.family_tokens:
            reserved = {
                str(m.recipe["weapon"]["snap_weapon_family"])
                for m in self.members if m.kind == "weapon" and m.recipe.get("weapon", {}).get("snap_weapon_family")
            }
            if preferred in reserved or preferred in self.family_tokens.values():
                preferred = "df_family_" + hashlib.sha256(family_id.encode()).hexdigest()[:16]
            self.family_tokens[family_id] = preferred
        return self.family_tokens[family_id]

    def _hands_subwebs(self) -> list[str]:
        return list(dict.fromkeys(path for member in self.members for path in member._hands_subwebs()))

    def _clip_events(self) -> list[str]:
        out: list[str] = []
        for m in self.members:
            out += [e for e in m._clip_events() if e not in out]
        return out

    def _attachment_tags(self) -> list[str]:
        out: list[str] = []
        for m in self.members:
            out += [e for e in m._attachment_tags() if e not in out]
        return out

    def _sound_banks(self) -> None:
        from .base import _read_object
        from mounts.doom_eternal.eternal.read.audio.bank_groups import event_groups
        from mounts.doom_eternal.eternal.read.audio.closure import build_closure

        members = [m for m in self.members if getattr(m, "pack_sound_events", None)]
        profiles = {}
        bank_slots = {}
        for member in members:
            slot = member.recipe["slots"]["bank"].lower()
            if slot in bank_slots:
                raise EmitError(f"sound bank '{slot}' is named by both {bank_slots[slot]} and {member.owner}")
            bank_slots[slot] = member.owner
            spec = member.recipe["sound"]
            key = (member.inventory["audio"]["sfx_pck"]["sha256"], spec.get("codec", "adpcm"),
                   json.dumps(spec.get("trims") or {}, sort_keys=True))
            if spec.get("flatten_switches", member.kind == "weapon"):
                key += ("flatten_switches", json.dumps(spec.get("switch_choices") or {}, sort_keys=True))
            profiles.setdefault(key, []).append(member)
        seen = set()
        for settings, profile in profiles.items():
            requests = {m.recipe["slots"]["bank"]: m.pack_sound_events for m in profile}
            names = set.union(*requests.values())
            clash = seen & names
            if clash:
                raise EmitError(f"sound: conflicting source or calibration for {', '.join(sorted(clash))}")
            seen.update(names)
            player = {event for m in profile
                      for event in (getattr(m, "sync_layer", None) or {}).get("sound_requests", [])}
            closure = build_closure(_read_object(profile[0].inventory["audio"]["sfx_pck"]), sorted(names))
            for consumers, events in event_groups(closure, requests, player).items():
                donor = max(profile, key=lambda m: len(m.pack_sound_events.intersection(events)))
                if len(consumers) == 1:
                    owner = consumers[0]
                else:
                    group = json.dumps([settings, consumers], separators=(",", ":"))
                    owner = "shared_" + hashlib.sha256(group.encode()).hexdigest()[:16]
                keep = donor.cache / "sound-port" / owner
                detail = donor._sound_bank(owner, events, keep)
                key = detail["bank"].lower()
                bank = donor.files[key]
                self.files[key] = bank
                self.owner_of[key] = donor.recipe["demon"]
                for m in profile:
                    if m.pack_sound_events.intersection(events):
                        m.report["sound"]["banks"].append(detail)

    # ---- the run
    def run(self) -> dict[str, Any]:
        self.members = []
        try:
            return self._build()
        finally:
            for member in self.members:
                member.clean_scratch()

    def _build(self) -> dict[str, Any]:
        from .emitter import Emitter

        started = time.time()
        self.stock = StockIndex(self.doom_root)
        self.existing = read_existing(self.out)
        salt = folder_salt(self.existing)
        self.salt_reused = salt is not None
        if self.spec.salt is not None:
            folder_salt({BLOCK_KEY: {"format": 2, "salt": self.spec.salt}})
            if salt and salt != self.spec.salt:
                raise EmitError(f"The existing {self.spec.id} folder belongs to a different mod ({salt}).")
        self.salt = self.spec.salt or salt or new_salt(store_salts())
        self.names = NameMap(self.salt)
        self.log(f"emit: pack {self.spec.id} ({', '.join(p.id for p in self.spec.packages)}) -> {self.out} "
                 f"(salt {self.salt}, {'reused' if self.salt_reused else 'new'})")
        self.members = [Emitter(load_recipe(p.id), self.out, doom_root=self.doom_root, log=self.log, pack=self,
                                **self.member_kwargs) for p in self.spec.packages]
        # the binaries first (a board plan needs each demon's mesh materials), then one board for all, then each
        # demon's own stages on its own layer of the folder
        for m in self.members:
            m.begin()
        boarded = _plan_boards(self.members)
        if boarded:
            boarded[0]._bake_board(boarded, f"mods/{self.salt}/{self.spec.id}")
        for m in self.members:
            try:
                m.stages()
            finally:
                m._ledger_close()
            if m.report.get("material_remaps"):
                from .variants import bind_skin

                bind_skin(m)
            self._take(m)
        self._sound_banks()
        reports = {m.recipe["demon"]: m.finish() for m in self.members}
        author = self._write()
        self._side_tables()
        by_kind: dict[str, dict[str, int]] = {}
        per_member: dict[str, dict[str, int]] = {}
        for key, carried in self.files.items():
            row = by_kind.setdefault(carried.kind, {"files": 0, "bytes": 0})
            row["files"] += 1
            row["bytes"] += len(carried.body)
            own = per_member.setdefault(self.owner_of[key], {"files": 0, "bytes": 0})
            own["files"] += 1
            own["bytes"] += len(carried.body)
        return {
            "schema": PACK_REPORT_SCHEMA,
            "member_schema": REPORT_SCHEMA,
            "pack": self.spec.id,
            "packages": [p.id for p in self.spec.packages],
            "salt": self.salt,
            "salt_reused": self.salt_reused,
            "folder": str(self.out),
            "files": len(self.files),
            "bytes": sum(len(c.body) for c in self.files.values()),
            "by_kind": by_kind,
            "first_carried_by": per_member,
            "stored_once": {"files_by_kind": dict(sorted(self.shared.items())),
                            "files": sum(self.shared.values()), "bytes": getattr(self, "_shared_bytes", 0)},
            "differs": self.differing,
            "composed": [{"path": p, "members": n} for p, n in sorted(self.composed.items())],
            "not_composed": self.not_composed,
            "strings": author["strings"],
            "placeholders": {"count": sum(r["placeholders"]["count"] for r in reports.values())},
            "unfilled_references": {"count": sum(r["unfilled_references"]["count"] for r in reports.values())},
            "failures": [dict(f, demon=d) for d, r in reports.items() for f in r["failures"]],
            "degraded": [dict(f, demon=d) for d, r in reports.items() for f in r["degraded"]],
            "members": reports,
            "seconds": round(time.time() - started, 1),
        }

    def _side_tables(self) -> None:
        """The expected tables beside the folder are per demon (``<pack>.<demon>.<table>.json``). While only one
        member writes a table, it is also written under the pack's own name, where the test bench looks for a
        single demon's."""
        for table in ("gore-expected", "sync-expected"):
            mine = [self.out.with_name(f"{self.out.name}.{m.recipe['demon']}.{table}.json") for m in self.members]
            have = [p for p in mine if p.is_file()]
            plain = self.out.with_name(f"{self.out.name}.{table}.json")
            if len(have) == 1:
                shutil.copyfile(have[0], plain)
            elif plain.is_file():
                plain.unlink()


__all__ = ["LayeredFiles", "Pack", "PACK_REPORT_SCHEMA"]
