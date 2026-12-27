"""Emit one converted demon as a Snapmap+ mod folder.

The private build uses engine paths. FolderStage translates them into the
author layout, with listing and salt in mod.json and separate gameplay,
editor and player sources. Every carried file lives under ``mods/<salt>/`` at the engine path the
product's builder expects; an edit of a game file is a copy at its game path
(the builder records it as a derived edit and the product composes it per map).

Sources, in order (a later source replaces an earlier one at the same path):

1. the converted demon: the TY1 full inventory (``doomforge.eternal.rules.model.convert``
   output plus the raw Eternal bodies in the owner's object store); skeletons,
   meshes and every clip are re-encoded here with the salted skeleton and
   material names inside the binaries, and the mesh materials' images cooked;
2. the mod's own virtual-texture board (``tools/vt``: Eternal images decoded,
   every lit surface baked at Eternal's resolution as
   ``virtualtextures/mods/<salt>/<family>_sq<N>.mega2`` -- body, wounds, gore
   kit, meat chunks, the rocket, with the emissive and subsurface masks in the
   pages -- and validated through the game's own page decoder on both
   renderers) with one lit material per layout entry naming ``landpagefile
   "mods/<salt>/<family>"`` on the program stock demons use for its kind
   (body ``skinvmtr``, wound and gib ``skinvmtrwounds``, projectile
   ``skinvmtr``); the gib and projectile entries a contribution's binaries
   name are written after the contributions; ordinary maps are carried only
   as the small fallback images the material form names, plus each wound
   material's woundbloodblend image;
3. the sound bank (``doomforge.eternal.rules.sound``, built for this salt):
   ``sound/soundbanks/pc/<salt>_<owner>.bnk`` and one sound decl per event,
   checked by ``doomforge.doom2016.sound.bank_check``;
4. the animation layer (``doomforge.animlayer``, rebuilt from the inventory):
   md6Defs with every frame event (``ae_sound`` names the bank's sound decls),
   the animWeb, the pain graphs; written with the ``{{salt}}`` token;
5. the emitter's own decls: the placeholder entityDef, stand-in materials for
   any mesh material no layout bakes, and the SnapMap contract's edit copies
   of game files (the conductor's rows, the stock encounters the demon joins);
6. contributions (``--contrib DIR``, repeatable) from the other lanes, written
   with the Eternal (unsalted) names; the emitter salts their paths and text.

The report (``<folder>.emit.json``) lists every placeholder still carried and
every ``mods/<salt>/`` name the carried text references that nothing carries.

Nothing borrowed from another demon is emitted.  The engine-generic names the
emitted decls use are listed in the recipe (``engine_generic``) and checked
against the installed game.
"""

from __future__ import annotations

from .base import (  # noqa: F401 - the names the stage methods use, as in the one-file emitter
    dataclasses,
    hashlib,
    json,
    os,
    re,
    shutil,
    tempfile,
    time,
    Path,
    Any,
    Iterable,
    Mapping,
    BLOCK_KEY,
    folder_salt,
    new_salt,
    read_existing,
    render,
    store_salts,
    NameMap,
    clean_image_name,
    cooked,
    StockIndex,
    P,
    REPO,
    RECIPE_SCHEMA,
    REPORT_SCHEMA,
    _IMAGE_SLOTS,
    _MATERIAL_TAIL,
    CONDUCTOR,
    EmitError,
    Carried,
    _sha,
    _MappedFile,
    _read_object,
    fallback_bimage,
    _layout_images,
    load_recipe,
    _doom_root,
    _append_list_item,
    WOUND_LAYER_KEYS,
    is_wound_layer,
    strip_wound_layer_keys,
    _lua_value,
    destructibles_lua,
)
from .stages.model import ModelStage
from .stages.board import BoardStage
from .stages.snapmap import SnapMapStage
from .stages.animation import AnimationStage
from .stages.sound import SoundStage
from .stages.decls import DeclsStage
from .stages.brain import BrainStage
from .stages.gore import GoreStage
from .stages.checks import ChecksStage
from .stages.folder import FolderStage
from .stages.blade import BladeStage
from .stages.ledger import LedgerStage
from .stages.weapon import WeaponStage


BEGIN_STAGES: dict[str, tuple[str, ...]] = {
    "enemy": ("_convert_binaries", "_blade"),
    "weapon": ("_convert_binaries", "_weapon_static_models"),
}

PRE_STAGES: dict[str, tuple[str, ...]] = {
    "enemy": ("_virtual_textures",),
    "weapon": ("_virtual_textures",),
}

STAGE_LISTS: dict[str, tuple[str, ...]] = {
    "enemy": (
        "_materials",
        "_animlayer_or_md6defs",
        "_encounter_chain",
        "_generators",
        "_sound",
        "_contributions",
        "_toybox_icon",
        "_board_materials",
        "_rewrite_texts",
        "_bind_traversal",
        "_particle_pool",
        "_prune_gore_hit_groups",
        "_scripts",
        "_sync_expected",
        "_leg_rig_if_enabled",
        "_check",
        "_ledger",
    ),
    "weapon": (
        "_materials",
        "_weapon_models_and_md6",
        "_weapon_hands_web",
        "_weapon_decls",
        "_sound",
        "_contributions",
        "_rewrite_texts",
        "_weapon_pickup_and_hud",
        "_weapon_scripts",
        "_particle_pool",
        "_weapon_check",
        "_check",
        "_ledger",
    ),
}

STAGE_CLASSES_BY_KIND: dict[str, tuple[type, ...]] = {
    "enemy": (
        ModelStage,
        BoardStage,
        SnapMapStage,
        AnimationStage,
        SoundStage,
        DeclsStage,
        BrainStage,
        GoreStage,
        ChecksStage,
        FolderStage,
        BladeStage,
        LedgerStage,
    ),
    "weapon": (
        ModelStage,
        AnimationStage,
        SoundStage,
        DeclsStage,
        WeaponStage,
        ChecksStage,
        FolderStage,
        LedgerStage,
    ),
}


def stage_list_for(kind: str) -> tuple[str, ...]:
    """Return the ordered stage method list for package kind ``kind`` (``enemy`` or ``weapon``)."""
    if kind not in STAGE_LISTS:
        raise EmitError(f"unknown emit kind {kind!r}; expected one of {', '.join(sorted(STAGE_LISTS))}")
    return STAGE_LISTS[kind]


class Emitter(ModelStage, BoardStage, SnapMapStage, AnimationStage, SoundStage, DeclsStage, BrainStage, GoreStage, ChecksStage, FolderStage,
              BladeStage, LedgerStage, WeaponStage):
    def __init__(
        self,
        recipe: Mapping[str, Any],
        out: Path,
        *,
        inventory: Path | None = None,
        contribs: Iterable[Path] = (),
        doom_root: Path | None = None,
        cache: Path | None = None,
        build_animlayer: bool = True,
        run_generators: bool = True,
        step_turns_in_place: bool = True,
        leg_rig: bool = True,
        log=print,
        pack=None,
    ):
        self.recipe = recipe
        self.kind = str(recipe.get("kind", "enemy"))
        if self.kind not in STAGE_LISTS:
            raise EmitError(f"unknown emit kind {self.kind!r}; expected one of {', '.join(sorted(STAGE_LISTS))}")
        self.owner = str(recipe.get("demon") or recipe.get("weapon") or recipe.get("id") or "")
        self.out = Path(out)
        self.inventory_path = Path(inventory) if inventory else P.resolve(recipe["inventory"], self.owner)
        self.contribs = [Path(c) for c in contribs]
        self.doom_root = Path(doom_root) if doom_root else _doom_root()
        # salt-independent intermediates (decoded Eternal images, encoded sound
        # media, the animation layer's work tables): converted game content, so
        # the default is .local/doomforge/cache/<owner>, outside every repository (doomforge.core.paths)
        self.cache = Path(cache) if cache else P.cache(self.owner)
        self.build_animlayer = build_animlayer
        self.run_generators = run_generators
        # False: the stepping turn clips keep their own root travel (Eternal's turns; a
        # script turns with ai:face(pos, { travel = units })); True: carried in place
        self.step_turns_in_place = step_turns_in_place
        # True: 2016's leg rig from Eternal's rig decl (doomforge.eternal.rules.animation.legrig): the legs follow the ground.
        # The clips keep their forward leg tracks and the script layer asks the product for posed legs
        # (ai:posed_legs: each frame the rig's target and pole joints are set from the blended forward pose before
        # the game's aligner moves them by the ground), so every additive layer moves the feet as Eternal's
        # forward layering does; the rig joints' own tracks are what plays where that call is missing.
        # False: the clips' forward legs only, as Eternal poses them on a flat floor
        self.leg_rig = leg_rig
        self.vt_materials: dict[str, dict[str, Any]] = {}
        self.log = log
        # a member of a pack (doomforge.eternal.emit.pack) shares the pack's folder, salt and names; its
        # files are its own layer over the files the earlier members carried
        self.pack = pack
        self.files: dict[str, Carried] = pack.layer() if pack is not None else {}
        # where the files beside the folder go (<side>.gore-expected.json, <side>.sync-expected.json)
        self.side = self.out if pack is None else self.out.with_name(self.out.name + "." + recipe["demon"])
        self.report: dict[str, Any] = {"schema": REPORT_SCHEMA, "demon": recipe["demon"]}
        self.excluded: list[dict[str, str]] = []
        self.failures: list[dict[str, str]] = []
        self.degraded: list[dict[str, str]] = []
        # the mod's strings per language code (mod.json "strings"; doomforge.doom2016.strings)
        self.strings: dict[str, dict[str, str]] = {}

    # ---------------------------------------------------------- helpers
    def _fail(self, name: str, cause: str) -> None:
        if not any(f["name"] == name for f in self.failures):
            self.failures.append({"name": name, "cause": cause})

    def _degrade(self, name: str, what: str) -> None:
        """A limit or a missing input met on the way, absorbed: the emit goes on with what the source gives and the
        report says in one sentence what was drawn instead (``degraded``). Never an error (docs/PLATFORM.md, "Limits
        are problems to solve")."""
        row = {"name": name, "what": what}
        if row not in self.degraded:
            self.degraded.append(row)

    def _put(self, carried: Carried) -> None:
        key = carried.path.lower()
        if carried.kind == "decl" and "/decls/md6def/" in key.replace("\\", "/"):
            # an md6Def the 2016 parser refuses is withdrawn for the whole session (R-GK5: the arm blade's, so the
            # blade was attached with no model): wrong, not scarce, so the emit stops and says which and why
            from mounts.sdk.doom2016.anim.editor import md6def_tail_problem
            problem = md6def_tail_problem(carried.body.decode("utf-8", "replace"))
            if problem:
                raise EmitError(f"{carried.path}: {problem}")
        # Check the package's own writes here. Pack._take reconciles final bytes across packages,
        # including the binaries that all members build before any member runs its later stages.
        previous = dict.get(self.files, key)
        if previous and previous.origin == "converted" and not carried.origin.startswith("contrib"):
            raise EmitError(f"two sources emit {carried.path}")
        self.files[key] = carried

    def _decl(self, type_folder: str, name: str, text: str, origin: str = "emitter", slot: str = "") -> str:
        salted = self.names.add(name)
        path = self.names.decl_path(type_folder, name)
        self._put(Carried(path, text.encode("utf-8"), "decl", origin, name, slot))
        return salted

    # ---------------------------------------------------------- inputs
    def _load(self) -> None:
        inventory = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        if inventory.get("schema") != "doomforge.full-inventory.v1":
            raise EmitError(f"{self.inventory_path} is not a full inventory")
        self.inventory = inventory
        self.assets = inventory["assets"]
        self.by_name: dict[str, dict[str, Any]] = {}
        for asset in self.assets:
            self.by_name.setdefault(asset["name"].lower(), asset)
            if asset["family"] == "image":
                self.by_name.setdefault(clean_image_name(asset["name"]).lower(), asset)
        if self.pack is not None:
            self.stock, self.existing, self.salt, self.salt_reused, self.names = (
                self.pack.stock, self.pack.existing, self.pack.salt, self.pack.salt_reused, self.pack.names)
            return
        self.stock = StockIndex(self.doom_root)
        existing = read_existing(self.out)
        salt = folder_salt(existing)
        self.salt_reused = salt is not None
        self.salt = salt or new_salt(store_salts())
        self.existing = existing
        self.names = NameMap(self.salt)

    def run(self) -> dict[str, Any]:
        kind = getattr(self, "kind", "enemy")
        try:
            self.begin()
            for method_name in PRE_STAGES[kind]:
                getattr(self, method_name)()
            self.stages()
            return self.finish()
        finally:
            self._ledger_close()
            self.clean_scratch()

    def clean_scratch(self):
        import gc

        folders = [getattr(self, key, None) for key in ("_vt_work", "_private")]
        if any(folders):
            gc.collect()
            for folder in folders:
                if folder is not None and folder.is_dir():
                    shutil.rmtree(P.io_path(folder))

    def begin(self) -> None:
        """Load the inventory and convert the binaries (what the board plan needs: the meshes' materials)."""
        kind = getattr(self, "kind", "enemy")
        owner = getattr(self, "owner", None) or self.recipe.get("demon") or self.recipe.get("weapon") or ""
        self.started = time.time()
        self._load()
        self._ledger_begin()   # the coverage ledger: every source item and the rule that handled it (stages/ledger.py)
        try:
            if kind == "enemy":
                from mounts.doom_eternal.eternal.rules.model.inputs import model_inputs

                self.recipe = model_inputs(self.recipe, self.inventory_path)
            self.log(f"emit: {owner} ({kind}) -> {self.out} (salt {self.salt}, {'reused' if self.salt_reused else 'new'})")
            for method_name in BEGIN_STAGES[kind]:
                getattr(self, method_name)()
        finally:
            if self.pack is not None:
                self._ledger_close()

    def _animlayer_or_md6defs(self) -> None:
        if not self._animlayer():
            self._md6defs()
        elif self.kind == "enemy":
            from mounts.doom_eternal.eternal.rules.animation import cloak
            from mounts.doom_eternal.eternal.rules.animation.inherited import bind

            self._cloak = cloak.selection(self)
            if self._cloak or self.report.get("material_remaps"):
                bind(self)

    def _leg_rig_if_enabled(self) -> None:
        if self.leg_rig:
            self._leg_rig()
        # Use the final skeleton, including any host leg joint renames.
        if getattr(self, "damage_locations", None):
            from mounts.sdk.doom2016.model.skeleton_edit import joint_table
            from mounts.doom_eternal.eternal.rules.animation.pain_location import bind_damage_locations

            model = self.files.get(self.names.decl_path("md6def", self.recipe["entity"]["model"]).lower())
            if model and b"twitchGroup " not in model.body:
                skeleton = self.files[self.names.skeleton_path(self.recipe["skeletons"][0]).lower()]
                model.body = bind_damage_locations(model.body.decode("utf-8"), joint_table(skeleton.body),
                                                   self.damage_locations).encode("utf-8")

        from mounts.doom_eternal.eternal.rules.animation.preview import bind_actor
        bind_actor(self)
        if getattr(self, "_cloak", None):
            from .cloak import bind

            bind(self, self._cloak)

    def stages(self) -> None:
        """Every stage for this package kind, in order, on this package's own files."""
        self._ledger_open()
        for method_name in stage_list_for(getattr(self, "kind", "enemy")):
            getattr(self, method_name)()

    def finish(self) -> dict[str, Any]:
        """The references, the folder (a pack writes its own once) and the report."""
        started = self.started
        references = self._references(self.pack.files if self.pack is not None else None)
        author = self._write() if self.pack is None else {"strings": self._author_strings()}
        if getattr(self, "_assets", None) is not None:
            self._assets.save()
        by_kind: dict[str, dict[str, int]] = {}
        for carried in self.files.values():
            row = by_kind.setdefault(carried.kind, {"files": 0, "bytes": 0})
            row["files"] += 1
            row["bytes"] += len(carried.body)
        placeholders = sorted(
            ({"path": c.path, "slot": c.slot} for c in self.files.values() if c.origin == "placeholder"),
            key=lambda r: r["path"],
        )
        remaining = self._remaining(placeholders, references)
        e = self.recipe.get("entity") or {}
        slots_cfg = self.recipe.get("slots") or {}
        skels = self.recipe.get("skeletons") or []
        meshes = self.recipe.get("meshes") or []
        names_block: dict[str, Any] = {}
        if self.kind == "enemy":
            names_block = {
                "entitydef": self.names.salted(e["entitydef"]),
                "md6def": self.names.salted(e["model"]),
                "toybox": self.names.salted(e["toybox"]),
                "encounter": self.names.salted(e["encounter"]),
                "skeleton": self.names.salted(skels[0]),
                "mesh": self.report.get("skin_bindings", {}).get(self.names.salted(meshes[0]).lower(),
                                                                 self.names.salted(meshes[0])),
            }
        else:
            if skels:
                names_block["skeleton"] = self.names.salted(skels[0])
            if meshes:
                names_block["mesh"] = self.names.salted(meshes[0])
            if getattr(self, "weapon_attachment_tags", None):
                names_block["attachment_tags"] = list(self.weapon_attachment_tags)
            if getattr(self, "weapon_hands_subwebs", None):
                names_block["hands_subwebs"] = list(self.weapon_hands_subwebs)
        slots_block: dict[str, Any] = {
            "contribution_layout": "decls/<type>/<eternal name>.decl, edits/<game path>, scripts/<file>.lua, "
                                   "virtualtextures/<family>_sq<N>.mega2, sound/<stem>.bnk, images/<name>.bimage, decalatlas/<name>.bimage, "
                                   "binaries/<request path>, strings.json {\"en\": {...}}",
        }
        if "vt_family" in slots_cfg:
            slots_block["virtual_texture_member"] = (
                f"virtualtextures/mods/{self.salt}/{slots_cfg['vt_family']}_sq1.mega2 "
                f"(material text landpagefile \"mods/{self.salt}/{slots_cfg['vt_family']}\")"
            )
        if "bank" in slots_cfg:
            slots_block["sound_bank"] = f"sound/soundbanks/pc/{self.names.bank_stem(slots_cfg['bank'])}.bnk"
        if self.kind == "enemy":
            slots_block["scripts"] = f"mods/{self.salt}/scripts/*.lua (brain lanes)"
        self.report.update({
            "kind": self.kind,
            "salt": self.salt,
            "salt_reused": self.salt_reused,
            "folder": str(self.out),
            "inventory": str(self.inventory_path),
            "files": len(self.files),
            "bytes": sum(len(c.body) for c in self.files.values()),
            "by_kind": by_kind,
            "strings": author["strings"],
            "placeholders": {
                "count": len(placeholders),
                "by_slot": {s: sum(1 for p in placeholders if p["slot"] == s) for s in sorted({p["slot"] for p in placeholders})},
                "paths": placeholders,
            },
            "unfilled_references": references,
            "remaining": remaining,
            "slots": slots_block,
            "names": names_block,
            "engine_generic": self.recipe.get("engine_generic", []),
            "edits": [c.path for c in self.files.values() if c.kind == "edit"],
            "contributions": getattr(self, "contrib_rows", []),
            "excluded": self.excluded,
            "failures": self.failures,
            "degraded": self.degraded,
            "stock_name_collisions": self._collisions(),
            "seconds": round(time.time() - started, 1),
        })
        return self.report


def emit(demon: str, out: Path, **kwargs) -> dict[str, Any]:
    from .publication import publish

    recipe = load_recipe(demon, kwargs.pop("recipe", None))
    report_path = kwargs.pop("report_path", None)
    return publish(out, lambda candidate: Emitter(recipe, candidate, **kwargs).run(), report_path)


def emit_pack(pack: str, out: Path, **kwargs) -> dict[str, Any]:
    """Several demons as one mod folder with one salt (doomforge.eternal.emit.pack)."""
    from .pack import Pack

    from .publication import publish

    report_path = kwargs.pop("report_path", None)
    return publish(out, lambda candidate: Pack(pack, candidate, **kwargs).run(), report_path)


__all__ = [
    "BEGIN_STAGES",
    "EmitError",
    "Emitter",
    "PRE_STAGES",
    "STAGE_CLASSES_BY_KIND",
    "STAGE_LISTS",
    "emit",
    "emit_pack",
    "load_recipe",
    "stage_list_for",
]
