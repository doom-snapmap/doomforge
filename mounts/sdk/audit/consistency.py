"""Cross-demon consistency auditor for DOOM 2016 enemy mods (Dark Ages & Eternal).

Enforces invariants that must hold uniformly across every ported demon:
- Playable spawn exits, reachable animation routes and relocated Toybox parents
- Editor/Toybox 3D preview (`subWeb "editor"` on actor animWebs or their editor preview webs)
- Bounded gore & breakable fade/removal (`idGoreEntity.fadeAndRemoval`, `idBreakable.fadeTime/fadeDelay`)
- First-person chainsaw sync participant (`gore/player/chainsaw` when chainsaw interactions exist)
- Berserk sync weapon contract (`weapon/zion/player/sp/fists`)
- Ragdoll articulated-figure structural sanity (bodies, constraint refs, finite numbers)
- Gore wound meshKit cross-reference against mod md6Defs (catches mesh-hole regressions)
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
import re

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.checks.openings import gore_pairs
from mounts.sdk.doom2016.modfolder import authoring

_CLASS_RE = re.compile(r'\bclass\s*=\s*"([^"]+)"')
_FADE_AFTER_RE = re.compile(r'\bfadeAfterMS\s*=\s*([0-9.]+)')
_REMOVE_AFTER_RE = re.compile(r'\bremoveAfterMS\s*=\s*([0-9.]+)')
_FADE_TIME_RE = re.compile(r'\bfadeTime\s*=\s*([0-9.]+)')
_FADE_DELAY_RE = re.compile(r'\bfadeDelay\s*=\s*([0-9.]+)')
_SUBWEB_EDITOR_RE = re.compile(r'\bsubWeb\s+"editor"')
_REQ_EQUIP_RE = re.compile(r'\brequiredEquipt\s*=\s*"([^"]+)"')
_REQ_BERSERK_RE = re.compile(r'\brequiredBerserk\s*=\s*true\b')
_AF_BODY_RE = re.compile(r'\bbody\s+"([^"]+)"\s*\{')
_AF_BODY1_RE = re.compile(r'\bbody1\s+"([^"]+)"')
_AF_BODY2_RE = re.compile(r'\bbody2\s+"([^"]+)"')
_AF_NONFINITE_RE = re.compile(r'\b(?:nan|inf|-inf|1#ind|1#inf)\b', re.IGNORECASE)
_ANIMWEB_SLOT_RE = re.compile(r'\banimWebs\[\d+\]\s*=\s*"([^"]+)"')
_ANIMWEB_FIELD_RE = re.compile(r'\banimWeb(?:Decl)?\s*=\s*"([^"]+)"')
_ENTITY_REF_RE = re.compile(r'\bentityDef\s*=\s*"([^"]+)"')
_EXCLUDED_ANIMWEB_DIRS = frozenset({"sync", "syncmelee", "hands", "hands_subweb", "props"})
_MODS_PREFIX_RE = re.compile(r'^mods/[^/]+/', re.IGNORECASE)


def _rel(root: Path, p: Path) -> str:
    return str(p.relative_to(root)).replace("\\", "/")


def _first_person_block(txt: str) -> str:
    idx = txt.find("participants")
    if idx < 0:
        return ""
    tp = txt.find("thirdPersonParticipants", idx)
    return txt[idx:tp] if tp > idx else txt[idx:]


def _resolve_animweb_ref(root: Path, ref: str) -> Path | None:
    """Resolve a decl/author animWeb reference to a local `.decl` file inside ``root``, if present."""
    clean = ref.strip().replace("\\", "/")
    if not clean:
        return None
    low = clean.lower()
    for prefix in ("decls/animweb/", "animweb/"):
        if low.startswith(prefix):
            clean = clean[len(prefix):]
            low = clean.lower()
            break
    else:
        m = _MODS_PREFIX_RE.match(clean)
        if m:
            clean = clean[m.end():]
            low = clean.lower()
            if low.startswith("animweb/"):
                clean = clean[8:]
    if clean.lower().endswith(".decl"):
        clean = clean[:-5]
    for base in (root / "decls/animweb", root / "animweb"):
        cand = base / f"{clean}.decl"
        if cand.is_file():
            return cand.resolve()
    return None


def _entity_key(ref: str) -> str:
    clean = ref.strip().replace("\\", "/").lower()
    for prefix in ("entities/", "decls/entitydef/"):
        if clean.startswith(prefix):
            clean = clean[len(prefix):]
            break
    else:
        m = _MODS_PREFIX_RE.match(clean)
        if m:
            clean = clean[m.end():]
    if clean.endswith(".decl"):
        clean = clean[:-5]
    return clean


def _is_excluded_animweb(rel_to_base: Path) -> bool:
    parts = [part.lower() for part in rel_to_base.parts[:-1]]
    if any(part in _EXCLUDED_ANIMWEB_DIRS for part in parts):
        return True
    stem = rel_to_base.stem.lower()
    return stem == "editor_preview" or stem.endswith(("_snapeditor", "_play"))


def _list_nonempty(node) -> bool:
    """True when a decl list block has ``num > 0`` (or at least one ``item[...]`` when ``num`` is absent)."""
    if node is None:
        return False
    num = node.scalar("num")
    if num is not None:
        try:
            return int(num) > 0
        except ValueError:
            pass
    return any(ch.key.startswith("item[") for ch in node.children)


def _list_strings(node) -> list[str]:
    if node is None:
        return []
    out: list[str] = []
    for ch in node.children:
        if ch.key.startswith("item[") and ch.value is not None:
            val = decltext.unquote(ch.value)
            if val:
                out.append(val)
    return out


@cache
def _stock_editor_names() -> set[str]:
    """Check exact stock spellings. One shipped encounter name contains a space."""
    from mounts.sdk.core import sources
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap.stock import StockText

    stock = StockText(StockIndex(sources.source("doom2016-stock").locate()))
    return {name.lower() for name in stock.names("snapeditorentitydef")}


def _editor_rows(root: Path):
    """Use actual tile IDs after template overrides and namespace relocation."""
    prefix = "generated/decls/snapeditorentitydef/"
    rows = {}
    salt = "local"
    if (root / "mod.json").is_file():
        view = authoring.EngineView(root, editor_only=True)
        salt = view.salt or salt
        for request in sorted(view.requests()):
            if request.startswith(prefix) and request.endswith(".decl"):
                path = view.path(request)
                file = path.relative_to(view.root).as_posix() if path else request
                rows[request[len(prefix):-5]] = (file, view.text(request))
    if not rows:
        # A loose declaration folder has no compiled tile layout.
        for base in (root / "editor/templates", root / "decls/snapeditorentitydef"):
            for path in sorted(base.rglob("*.decl")):
                name = path.relative_to(base).with_suffix("").as_posix().lower()
                text = path.read_text(encoding="utf-8", errors="replace")
                rows[f"mods/{salt}/{name}"] = (_rel(root, path), authoring.engine_text(salt, text, set()))
    return rows


def _blend_issues(text: str):
    """Spawn exits are direct requests. Other paths can route to a playable tree."""
    webs = decltree.parse_text(text).find("subWebs")
    if not webs:
        return
    models, edges, routers = {}, {}, set()
    for web in webs.all("subWeb"):
        for node in web.all("node"):
            key = f"{web.name}/{node.name}"
            props, trees, exits = node.find("props"), node.find("blendTrees"), node.find("edges")
            models[key] = set()
            for tree in trees.all("tree") if trees else ():
                if tree.value("blendEq", "").endswith('\\"'):
                    yield "animweb.blend_equation", f"{key} has an escaped closing quote in blendEq"
                anims = tree.find("anims")
                if anims and any(decltree.unq(a.value("name", "")) for a in anims.all("alias")):
                    models[key].add(tree.value("modelIndex", "0"))
            if not models[key]:
                if props and "AW_CF_PASSTHROUGH" in props.value("customFlags", "").split():
                    routers.add(key)
                else:
                    yield "animweb.empty_blend", f"{key} has no playable blend tree"
            edges[key] = []
            for edge in exits.all("edge") if exits else ():
                sub = decltree.unq(edge.value("toSubWeb", "")) or web.name
                edges[key].append(sub + "/" + decltree.unq(edge.value("toState", "")))

    # Native path search may follow several routers. A cycle with no playable
    # exit cannot supply a pose. Never bless such a node as a direct spawn exit.
    for source, targets in edges.items():
        if source.startswith("spawn/"):
            for target in targets:
                for index in sorted(models[source] - models.get(target, set())):
                    yield "animweb.spawn_blend", f"{source} -> {target} lacks a next blend tree for model {index}"
    playable = {key for key, indices in models.items() if indices}
    while more := {key for key in routers - playable if any(dst in playable for dst in edges[key])}:
        playable.update(more)
    for key in sorted(routers - playable):
        if any(key in targets for targets in edges.values()):
            yield "animweb.empty_blend", f"{key} has incoming transitions but no playable exit"


def audit_consistency(mod_root: Path) -> dict:
    """Audit cross-demon consistency invariants across an emitted DOOM 2016 mod."""
    root = Path(mod_root)
    findings: list[dict] = []
    warnings: list[dict] = []

    gore_entities = 0
    breakables = 0
    sync_entities = 0
    ragdolls = 0
    actor_webs = 0
    gore_wounds = 0

    # Collect editor-template / snapeditorentitydef preview animWebs and which actor entities they cover.
    preview_webs: set[Path] = set()
    covered_entities: set[str] = set()
    try:
        rows = _editor_rows(root)
        for name, (file, txt) in rows.items():
            dt = decltext.parse(txt)
            parent = decltext.unquote(dt.scalar("inherit"))
            if parent is not None:
                key = parent.lower()
                local = key in rows and not re.search(r"\s", key)
                if key == name:
                    findings.append({"kind": "editor.self_inheritance", "file": file,
                                     "message": f"Toybox template inherits itself ({parent})"})
                elif not local and (key.startswith("mods/") or key not in _stock_editor_names()):
                    findings.append({"kind": "editor.missing_parent", "file": file,
                                     "message": f"Unknown Toybox parent {parent!r}"})
            previews = [pw for ref in _ANIMWEB_FIELD_RE.findall(txt) if (pw := _resolve_animweb_ref(root, ref))]
            if previews:
                preview_webs.update(previews)
                covered_entities.update(map(_entity_key, _ENTITY_REF_RE.findall(txt)))
                covered_entities.update(map(_entity_key, _list_strings(dt.find("edit", "buildGameRefEntityDefs"))))
    except (OSError, RuntimeError, ValueError) as exc:
        findings.append({"kind": "editor.invalid_parent", "file": "editor", "message": str(exc)})

    # 2. Entities: idGoreEntity fadeAndRemoval, idBreakable fadeTime/fadeDelay, idSyncEntity 1P chainsaw cast,
    #    plus actor/sync animWeb discovery for Check #1.
    sync_entity_docs: dict[str, str] = {}
    sync_webs: set[Path] = set()
    entity_actor_webs: dict[Path, str] = {}
    for base in (root / "entities", root / "decls/entitydef"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            rel = _rel(root, p)
            txt = p.read_text(encoding="utf-8", errors="replace")
            m_cls = _CLASS_RE.search(txt)
            cls = m_cls.group(1) if m_cls else ""
            if cls == "idGoreEntity":
                gore_entities += 1
                fa = _FADE_AFTER_RE.search(txt)
                ra = _REMOVE_AFTER_RE.search(txt)
                if not fa or not ra:
                    findings.append({
                        "kind": "gore.missing_fade",
                        "file": rel,
                        "message": "idGoreEntity lacks fadeAndRemoval (fadeAfterMS/removeAfterMS); gore body will linger indefinitely",
                    })
                else:
                    fa_ms = float(fa.group(1))
                    if fa_ms > 15000:
                        warnings.append({
                            "kind": "gore.excessive_fade",
                            "file": rel,
                            "message": f"idGoreEntity fadeAfterMS={fa_ms:.0f}ms exceeds 15000ms target ceiling",
                        })
            elif cls == "idBreakable":
                breakables += 1
                ft = _FADE_TIME_RE.search(txt)
                fd = _FADE_DELAY_RE.search(txt)
                if not ft or not fd:
                    findings.append({
                        "kind": "breakable.missing_fade",
                        "file": rel,
                        "message": "idBreakable gore fragment lacks fadeTime/fadeDelay; debris pieces will linger",
                    })
                elif float(fd.group(1)) > 15.0:
                    warnings.append({
                        "kind": "breakable.excessive_fade",
                        "file": rel,
                        "message": f"idBreakable fadeDelay={fd.group(1)}s exceeds 15s ceiling",
                    })
            elif cls == "idSyncEntity":
                sync_entities += 1
                sync_entity_docs[rel] = txt
                for ref in _ANIMWEB_FIELD_RE.findall(txt):
                    sw = _resolve_animweb_ref(root, ref)
                    if sw is not None:
                        sync_webs.add(sw)
            else:
                ent_key = _entity_key(rel)
                for ref in _ANIMWEB_SLOT_RE.findall(txt):
                    aw = _resolve_animweb_ref(root, ref)
                    if aw is not None:
                        entity_actor_webs.setdefault(aw, ent_key)

    # 1. Actor animWebs: must include subWeb "editor" (or a dedicated editor preview web)
    #    so the SnapMap Editor/Toybox renders a 3D pose, not an empty wireframe box.
    snapeditor_by_stem: dict[str, Path] = {}
    discovered_actor_webs: set[Path] = set()
    for base in (root / "decls/animweb", root / "animweb"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            rp = p.resolve()
            rel_base = p.relative_to(base)
            stem_l = p.stem.lower()
            if stem_l.endswith("_snapeditor"):
                snapeditor_by_stem[stem_l[:-len("_snapeditor")]] = rp
                continue
            if rp in sync_webs or _is_excluded_animweb(rel_base):
                continue
            discovered_actor_webs.add(rp)
    for aw in entity_actor_webs:
        if aw not in sync_webs:
            discovered_actor_webs.add(aw)

    checked_webs: set[Path] = set()
    root_resolved = root.resolve()

    def _check_editor_subweb(web_path: Path) -> None:
        nonlocal actor_webs
        if web_path in checked_webs:
            return
        checked_webs.add(web_path)
        actor_webs += 1
        txt = web_path.read_text(encoding="utf-8", errors="replace")
        if not _SUBWEB_EDITOR_RE.search(txt):
            findings.append({
                "kind": "editor.missing_editor_idle",
                "file": _rel(root_resolved, web_path),
                "message": 'actor animWeb lacks subWeb "editor" (SnapMap Editor/Toybox will show an empty wireframe cube)',
            })

    for pw in sorted(preview_webs):
        _check_editor_subweb(pw)

    for p in sorted(discovered_actor_webs | preview_webs):
        try:
            for kind, issue in _blend_issues(p.read_text(encoding="utf-8", errors="replace")):
                findings.append({"kind": kind, "file": _rel(root_resolved, p), "message": issue})
        except ValueError as exc:
            findings.append({"kind": "animweb.syntax", "file": _rel(root_resolved, p), "message": str(exc)})
        if p in checked_webs:
            continue
        sib = (p.parent / "editor_preview.decl").resolve()
        if sib.is_file():
            _check_editor_subweb(sib)
            continue
        snap_ed = snapeditor_by_stem.get(p.stem.lower())
        if snap_ed is not None:
            _check_editor_subweb(snap_ed)
            continue
        if p in entity_actor_webs and entity_actor_webs[p] in covered_entities:
            continue
        _check_editor_subweb(p)

    # 3. Sync interactions: chainsaw 1P cast & berserk weapon contract.
    has_chainsaw_sync = False
    for base in (root / "decls/syncinteractions", root / "syncinteractions"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            rel = _rel(root, p)
            txt = p.read_text(encoding="utf-8", errors="replace")
            eq = _REQ_EQUIP_RE.search(txt)
            if eq and "chainsaw" in eq.group(1).lower():
                has_chainsaw_sync = True
            if _REQ_BERSERK_RE.search(txt) and (not eq or "fists" not in eq.group(1).lower()):
                warnings.append({
                    "kind": "sync.berserk_inventory",
                    "file": rel,
                    "message": "berserk syncInteraction does not require weapon/zion/player/sp/fists",
                })

    if has_chainsaw_sync and sync_entity_docs:
        for rel, txt in sync_entity_docs.items():
            fp = _first_person_block(txt)
            has_3p = "gore/player/mp_chainsaw" in txt
            has_1p = ("gore/player/chainsaw" in fp) or ("gore/player/mp_chainsaw" in fp)
            if has_3p and not has_1p:
                warnings.append({
                    "kind": "sync.missing_1p_chainsaw",
                    "file": rel,
                    "message": "idSyncEntity has thirdPerson gore/player/mp_chainsaw but no first-person chainsaw participant (chainsaw disappears in 1P hand)",
                })

    # 4. Ragdoll articulated figures: bodies, constraint references, finite values.
    for base in (root / "decls/articulatedfigure", root / "articulatedfigure"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            ragdolls += 1
            rel = _rel(root, p)
            txt = p.read_text(encoding="utf-8", errors="replace")
            bodies = set(_AF_BODY_RE.findall(txt))
            if not bodies:
                findings.append({
                    "kind": "ragdoll.empty_af",
                    "file": rel,
                    "message": "articulatedFigure declares zero body blocks",
                })
                continue
            if _AF_NONFINITE_RE.search(txt):
                findings.append({
                    "kind": "ragdoll.non_finite_number",
                    "file": rel,
                    "message": "articulatedFigure contains NaN/Inf numeric token",
                })
            for ref in (*_AF_BODY1_RE.findall(txt), *_AF_BODY2_RE.findall(txt)):
                if ref not in bodies and ref != "world":
                    findings.append({
                        "kind": "ragdoll.bad_constraint_ref",
                        "file": rel,
                        "message": f"articulatedFigure constraint references missing body '{ref}'",
                    })

    # 5. Gore wound meshKit validation against mod md6Defs (catches mesh-hole regressions)
    #    plus duplicate md6Def alias detection (catches idDeclMD6.Parse alias load errors).
    md6_kits: set[str] = set()
    alias_block_re = re.compile(r'\balias\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}', re.S)
    alias_name_re = re.compile(r'\bname\s+"([^"]+)"')
    for base in (root / "meshes", root / "decls/md6def"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            txt = p.read_text(encoding="utf-8", errors="replace")
            md6_kits.update(gore_pairs(txt).keys())
            seen_aliases: set[str] = set()
            for m_al in alias_block_re.finditer(txt):
                m_nm = alias_name_re.search(m_al.group(1))
                if not m_nm:
                    continue
                nm = m_nm.group(1)
                if nm in seen_aliases:
                    findings.append({
                        "kind": "md6.duplicate_alias",
                        "file": _rel(root, p),
                        "message": f"duplicate md6Def alias name '{nm}'",
                    })
                else:
                    seen_aliases.add(nm)

    for base in (root / "decls/gorewounds", root / "gorewounds"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.decl")):
            gore_wounds += 1
            txt = p.read_text(encoding="utf-8", errors="replace")
            dt = decltext.parse(txt)
            kits_found: list[str] = []
            seen_mk: set[int] = set()
            for mk in (dt.find("edit", "visuals", "meshKits"), dt.find("edit", "meshKits")):
                if mk is not None and id(mk) not in seen_mk:
                    seen_mk.add(id(mk))
                    kits_found.extend(_list_strings(mk))
            if md6_kits:
                for kit in kits_found:
                    if kit not in md6_kits:
                        warnings.append({
                            "kind": "gore.unverified_meshkit",
                            "file": _rel(root, p),
                            "message": f"gore wound references meshKit '{kit}' not found in mod md6Defs",
                        })
            # Check for exterior mesh hide without interior cap or replacement debris (mesh-hole risk).
            hides_mesh = (
                _list_nonempty(dt.find("edit", "meshesToHide"))
                or _list_nonempty(dt.find("edit", "visuals", "meshesToHide"))
                or bool(decltext.unquote(dt.scalar("edit", "hideMesh")))
                or bool(decltext.unquote(dt.scalar("edit", "visuals", "hideMesh")))
            )
            has_cap_or_replacement = (
                bool(kits_found)
                or _list_nonempty(dt.find("edit", "spawning", "spawnBreakables"))
                or _list_nonempty(dt.find("edit", "spawnBreakables"))
                or _list_nonempty(dt.find("edit", "spawning", "spawnEntities"))
                or _list_nonempty(dt.find("edit", "spawnEntities"))
            )
            if hides_mesh and not has_cap_or_replacement:
                warnings.append({
                    "kind": "gore.unpatched_mesh_hole",
                    "file": _rel(root, p),
                    "message": "gore wound hides exterior mesh surface(s) with no interior meshKit cap or spawned replacement",
                })

    return {
        "ok": len(findings) == 0,
        "actor_webs_checked": actor_webs,
        "gore_entities_checked": gore_entities,
        "breakables_checked": breakables,
        "sync_entities_checked": sync_entities,
        "ragdolls_checked": ragdolls,
        "gore_wounds_checked": gore_wounds,
        "md6_gore_kits_found": len(md6_kits),
        "findings": findings,
        "warnings": warnings,
    }
