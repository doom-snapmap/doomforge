"""Two-model first-person hands animWeb subweb builder for DOOM Eternal -> DOOM 2016 (G1 contract).

Rules (keyed on Eternal's ``fp_hands`` animWeb subWeb, ``modelInfos``, and ``weaponModSelect``):

- Eternal's ``fp_hands`` animWeb holds every weapon's subWeb in one file, where ``modelIndex 0``
  is the hands md6Def and ``modelIndex K`` is the weapon's md6Def.
- Each node has up to two blend trees: a hands tree (remapped to ``modelIndex = 0``) and a weapon
  tree (remapped to ``modelIndex = 1``, addressing ``modelInfos.item[0]`` in the G1 fragment).
- **The mod selector.** ``anim[weaponModSelect]`` picks a clip by the mod whose behaviour is
  active: 0 while the primary fire mode shoots, the mod's index in the states only the mod's fire
  mode or its selection enters. DOOM 2016's hands web has no such scalar and a flat variant has one
  mod, so the selector becomes the variant's index (``collapse_mod_select``), except in a state
  the primary shot also enters (an edge from the primary shoot state, ``shoot``, leads there: the
  recovery both fire modes share). There it follows ``zoomPCT``: a mod fired while its button is
  held (``WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS``) is zoomed for as long as it is the
  active fire mode, and 2016 drives ``zoomPCT`` itself. Without it the pump after a primary shot
  played the mod's clip (the variant's index in ``shoot_delay``).
- **Scalars 2016's web does not declare.** A selector ``anim[<scalar>(+k)]`` reads the clip at
  ``k`` (the scalar at 0, its reset value), and a rate factor ``* <scalar>`` (a name ending in
  ``Rate`` or ``Scale``) is taken out (1 in Eternal). Any other becomes the literal 0, which stock
  equations also write as a weight (``Lerp( a, b, 0.0 )``).
- **Edge filters name clips.** ``srcAnim``, ``exceptSrcAnim`` and ``destAnim`` are clip resources
  and take the name their clip was carried under; a filter naming a clip that was not carried is
  cleared (the edge then applies to any clip). Left as Eternal's names they matched no clip of
  the port, and where DOOM 2016 ships a clip of the same path they named that stock clip.
- **States DOOM 2016 asks for.** With a host subweb (``doomforge.doom2016.weapon.hands``) the
  states Eternal's subWeb lacks come from the host.
- Hands clips (model 0) are retargeted onto DOOM 2016's hands skeleton via
  :func:`doomforge.eternal.rules.model.retarget.carry`.
- Missing source clips (absent from Eternal archives, M11) are skipped cleanly and listed in
  :attr:`HandsSubwebResult.missing_clips` rather than raising.

Evidence: read from DOOM Eternal ``animweb/player/fp_hands`` (one weapon, three nodes with the
selector) and DOOM 2016 ``animweb/player/fp_hands_mp``; G1 ``hands_subweb`` fragment contract.
Grade: read for the grammar and the clip names; inferred for the selector's meaning (Eternal's
``shoot_delay`` lists the pump clip at 0 and each mod's recovery at its index, and its
``generic_unhide_mod_select`` each mod's selection clip).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.weapon.hands import (
    CLIP_FILTERS,
    HandsAliasSpec,
    HandsEdgeSpec,
    HandsNodeSpec,
    HandsTreeSpec,
    HostSubweb,
    complete_from_host,
    hands_subweb_decl,
)
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, parse_text, unq

MOD_SELECT = "weaponModSelect"
ZOOM_SCALAR = "zoomPCT"
PRIMARY_SHOOT_STATE = "shoot"
ALT_SHOOT_STATE = "alt_shoot"

_FACTORS = r"((?:\s*\*\s*[A-Za-z_][A-Za-z0-9_]*)*)"
_MOD_TERM_RE = re.compile(r"\banim\s*\[\s*" + MOD_SELECT + r"\s*(?:\+\s*(\d+)\s*)?\]" + _FACTORS)
_BARE_MOD_SELECT_RE = re.compile(r"(?<![A-Za-z0-9_])" + MOD_SELECT + r"(?![A-Za-z0-9_])")
_ANIM_INDEX_RE = re.compile(r"\banim(\d+)\b")
_ANIM_SELECT_RE = re.compile(r"\banim\s*\[\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\+\s*(\d+)\s*)?\]")
_RATE_FACTOR_RE = re.compile(r"\s*\*\s*([A-Za-z_][A-Za-z0-9_]*)")
_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_BLENDEQ_BUILTINS = frozenset({"Lerp", "Add", "add", "lerp", "Clamp", "clamp", "anim"})

# Scalar parameters declared in stock DOOM 2016 animweb/player/fp_hands_mp.decl (the emit passes the installed
# web's own; this copy serves a caller with no game at hand).
STOCK_HANDS_SCALARS: frozenset[str] = frozenset({
    "bringDownAnimRate", "weaponLoadedBlend", "bringUpAnimRate", "fistsIdleSelect",
    "zoomPCT", "reloadAnimRate", "shootAgain2AnimSelect", "shootAnimRate",
    "genericHideAnimSelect", "meleeSelect", "throwAnimSelect", "shootAgain1AnimSelect",
    "chainsawImpactAlpha", "playerIsDoubleJumping", "playerIsInAir",
    "_random2", "_random3", "_random4", "shootDelayScale", "burstShotSelect",
    "shootAnimBarrelSelect", "blendFireRecoil", "shootAnimSelect",
    "loopingShootWeightAnim1", "loopingShootWeightAnim2", "loopingShootWeightAnim3",
    "blendChaingunBarrel", "blendInCover", "chargeIntoRateScale",
    "weaponLockPercent", "weaponHasLockedTarget", "hideWeaponAnimRate", "blendSwimLegsPitch",
})


def normalize_unknown_scalars(
    blend_eq: str,
    known_scalars: set[str] | frozenset[str] = STOCK_HANDS_SCALARS,
    fallback_weights: Mapping[str, str | float] | None = None,
) -> tuple[str, bool]:
    """Take the scalars DOOM 2016's hands web does not declare out of a blend equation.

    ``anim[<unknown>+k]`` becomes ``anim<k>``; a rate factor ``* <unknown>`` whose name ends in
    ``Rate`` or ``Scale`` is removed; any other unknown scalar becomes ``0``.
    """
    if not blend_eq:
        return blend_eq, False
    updated = _ANIM_SELECT_RE.sub(
        lambda m: m.group(0) if m.group(1) in known_scalars else f"anim{int(m.group(2) or 0)}",
        blend_eq,
    )
    updated = _RATE_FACTOR_RE.sub(
        lambda m: m.group(0) if (m.group(1) in known_scalars or not m.group(1).endswith(("Rate", "Scale"))) else "",
        updated,
    )

    def _replace_ident(m: re.Match[str]) -> str:
        tok = m.group(1)
        if tok in known_scalars or tok in _BLENDEQ_BUILTINS or re.fullmatch(r"anim\d+", tok):
            return tok
        fallback = (fallback_weights or {}).get(tok, 0)
        if isinstance(fallback, str) and fallback not in known_scalars:
            raise ValueError(f"Missing host animweb scalar {fallback!r} for {tok!r}")
        return str(fallback)

    updated = _IDENT_RE.sub(_replace_ident, updated)
    return updated, updated != blend_eq


@dataclass
class HandsSubwebResult:
    """Output of translating one Eternal hands+weapon subWeb to a G1 ``hands_subweb`` fragment."""
    subweb_name: str
    weapon_md6: str
    mod_index: int
    decl_text: str
    nodes: list[HandsNodeSpec] = field(default_factory=list)
    hands_clips: list[str] = field(default_factory=list)
    weapon_clips: list[str] = field(default_factory=list)
    missing_clips: list[str] = field(default_factory=list)
    collapsed_equations: list[dict[str, str]] = field(default_factory=list)
    dropped_flags: dict[str, int] = field(default_factory=dict)
    dropped_blend_parms: dict[str, int] = field(default_factory=dict)
    cleared_filters: list[str] = field(default_factory=list)
    host: dict | None = None


def collapse_mod_select(
    blend_eq: str,
    mod_index: int,
    anim_count: int,
    *,
    by_zoom: bool = False,
) -> tuple[str, bool]:
    """Write ``weaponModSelect`` out of a blend equation for one flat variant.

    ``anim[weaponModSelect+k]`` becomes ``anim<mod_index+k>``, clamped to the tree's clips. With
    ``by_zoom`` (a state the primary shot also enters) it becomes
    ``Lerp(anim<k>,anim<mod_index+k>,zoomPCT)``, each side keeping the term's rate factors. Any
    remaining bare ``weaponModSelect`` becomes ``str(mod_index)``. Returns ``(new_eq, changed)``.
    """
    if not blend_eq or MOD_SELECT not in blend_eq:
        return blend_eq, False
    last = max(0, anim_count - 1)

    def term(m: re.Match[str]) -> str:
        base = int(m.group(1) or 0)
        factors = m.group(2) or ""
        primary = max(0, min(base, last))
        mod = max(0, min(int(mod_index) + base, last))
        if not by_zoom or mod == primary:
            return f"anim{mod}{factors}"
        return f"Lerp(anim{primary}{factors},anim{mod}{factors},{ZOOM_SCALAR})"

    updated = _MOD_TERM_RE.sub(term, blend_eq)
    updated = _BARE_MOD_SELECT_RE.sub(str(int(mod_index)), updated)
    return updated, updated != blend_eq


def _model_index_map(root: Node) -> dict[int, str]:
    """Read ``modelIndex -> md6Def path`` from an animWeb's ``props.modelInfos`` block."""
    props = root.find("props")
    mi = props.find("modelInfos") if props is not None else None
    if mi is None:
        return {}
    return {i: unq(child.head[0]) for i, child in enumerate(mi.children) if child.head}


def _find_weapon_source_index(
    model_infos: Mapping[int, str],
    subweb_node: Node,
    source_weapon_md6: str | None = None,
) -> int | None:
    """Determine which non-zero ``modelIndex`` in the source web corresponds to the weapon."""
    if source_weapon_md6:
        want = source_weapon_md6.lower().removeprefix("md6def/")
        for idx, path in model_infos.items():
            if idx == 0:
                continue
            if path.lower().removeprefix("md6def/") == want:
                return idx
    for node in subweb_node.all("node"):
        bt = node.find("blendTrees")
        for tree in (bt.all("tree") if bt else ()):
            raw_idx = tree.value("modelIndex")
            if raw_idx is not None:
                idx = int(raw_idx)
                if idx != 0:
                    return idx
    return None


def _parse_blend_parms(bp: Node | None, dropped: dict[str, int]) -> dict[str, object]:
    """An edge's ``blendParms`` as DOOM 2016 writes each key (``vocab.ANIMWEB_BLENDPARMS_2016``); a key no stock
    web writes is left out and counted in ``dropped``."""
    out: dict[str, object] = {}
    for c in (bp.children if bp is not None else ()):
        if c.block or not c.head:
            continue
        kind = vocab.ANIMWEB_BLENDPARMS_2016.get(c.key)
        if kind is None:
            dropped[c.key] = dropped.get(c.key, 0) + 1
        elif kind == "flag":
            out[c.key] = True
        elif kind == "number":
            out[c.key] = int(float(unq(c.head[1])))
        else:
            out[c.key] = unq(" ".join(c.head[1:]))
    return out


def _local_edges(node: Node, source_subweb: str) -> list[Node]:
    edges_node = node.find("edges")
    out = []
    for edge in (edges_node.all("edge") if edges_node else ()):
        to_sw = unq(edge.value("toSubWeb")) if edge.value("toSubWeb") else None
        if to_sw is None or to_sw == source_subweb:
            out.append(edge)
    return out


def build_hands_subweb(
    eternal_animweb_text: str,
    source_subweb: str,
    *,
    weapon_md6: str,
    out_subweb: str | None = None,
    mod_index: int = 0,
    source_weapon_md6: str | None = None,
    available_clips: set[str] | frozenset[str] | None = None,
    hands_clip_namer: Callable[[str], str] | None = None,
    weapon_clip_namer: Callable[[str], str] | None = None,
    fallback_weights: Mapping[str, str | float] | None = None,
    keep_external_edges: bool = False,
    host: HostSubweb | None = None,
    host_weapon_model: str | None = None,
) -> HandsSubwebResult:
    """Extract one Eternal hands+weapon subWeb and emit a DOOM 2016 G1 ``hands_subweb`` decl.

    - ``modelIndex 0`` trees remain hands (index 0); the weapon's source ``modelIndex`` is
      remapped to ``modelIndex = 1`` (matching ``modelInfos.item[0] = weapon_md6``).
    - ``weaponModSelect`` is written out for ``mod_index`` in every blend equation.
    - When ``available_clips`` is provided (case-insensitive set of Eternal clip paths), any alias
      naming an absent clip is skipped cleanly and recorded in ``missing_clips``.
    - ``host``: the stock subweb whose states complete the port's, with ``host_weapon_model`` the
      md6Def the host's weapon tree animates; the equations keep the host web's scalars.
    """
    root = parse_text(eternal_animweb_text)
    subwebs = root.find("subWebs")
    if subwebs is None:
        raise ValueError("Eternal animWeb has no subWebs block")
    target_sw = next((sw for sw in subwebs.all("subWeb") if sw.name == source_subweb), None)
    if target_sw is None:
        raise ValueError(f"Eternal animWeb has no subWeb named {source_subweb!r}")

    model_infos = _model_index_map(root)
    src_weapon_idx = _find_weapon_source_index(model_infos, target_sw, source_weapon_md6)
    avail_lower = {c.lower() for c in available_clips} if available_clips is not None else None
    subweb_out_name = out_subweb or source_subweb
    known_scalars = host.scalars if host is not None else STOCK_HANDS_SCALARS

    primary_shoot = next((n for n in target_sw.all("node") if n.name == PRIMARY_SHOOT_STATE), None)
    shared_with_primary = {
        unq(edge.value("toState")) for edge in (_local_edges(primary_shoot, source_subweb) if primary_shoot else ())
        if edge.value("toState")
    }
    source_node_names = {n.name for n in target_sw.all("node")}
    alt_callers = {
        n.name for n in target_sw.all("node")
        if n.name == ALT_SHOOT_STATE or n.name.startswith("alt_")
    }
    alt_targets = {
        unq(edge.value("toState"))
        for n in target_sw.all("node")
        if n.name in alt_callers
        for edge in _local_edges(n, source_subweb)
        if edge.value("toState")
    }

    def _node_splits_by_mod(node: Node) -> bool:
        """True when a shared recovery node selects different clips for primary (0) vs ``mod_index``."""
        if int(mod_index) == 0:
            return False
        bt = node.find("blendTrees")
        for tree in (bt.all("tree") if bt else ()):
            raw_idx = tree.value("modelIndex")
            src_idx = int(raw_idx) if raw_idx is not None else 0
            if src_idx != 0 and (src_weapon_idx is None or src_idx != src_weapon_idx):
                continue
            anims_node = tree.find("anims")
            raw_aliases = list(anims_node.all("alias")) if anims_node else []
            eq_node = tree.find("blendEq")
            raw_eq = unq(" ".join(eq_node.head[1:])) if eq_node is not None else "anim0"
            if MOD_SELECT not in raw_eq:
                continue
            eq_pri, _ = collapse_mod_select(raw_eq, 0, len(raw_aliases), by_zoom=False)
            eq_mod, _ = collapse_mod_select(raw_eq, mod_index, len(raw_aliases), by_zoom=False)
            if eq_pri != eq_mod:
                return True
        return False

    # When both primary ``shoot`` and ``alt_shoot`` transition into a shared recovery state (e.g.
    # ``shoot_delay``) whose equation uses ``weaponModSelect``, blending them with ``zoomPCT``
    # leaks frame events (such as a second ``ae_ejectShell``) whenever RMB is released during
    # recovery. Split the recovery state into a pure primary state (mod 0) and a dedicated
    # ``alt_<state>`` companion (``mod_index``), and route ``alt_*`` edges into the companion.
    split_recovery_map: dict[str, str] = {}
    for node in target_sw.all("node"):
        if node.name in shared_with_primary and node.name in alt_targets and _node_splits_by_mod(node):
            alt_name = f"alt_{node.name}"
            if alt_name not in source_node_names:
                split_recovery_map[node.name] = alt_name

    nodes: list[HandsNodeSpec] = []
    hands_clips: list[str] = []
    weapon_clips: list[str] = []
    hands_seen: set[str] = set()
    weapon_seen: set[str] = set()
    missing_clips: list[str] = []
    missing_seen: set[str] = set()
    collapsed: list[dict[str, str]] = []
    dropped_flags: dict[str, int] = {}
    dropped_parms: dict[str, int] = {}
    carried_as: dict[str, str] = {}

    def _build_node(
        node: Node,
        out_name: str,
        *,
        effective_mod_index: int,
        use_by_zoom: bool,
        retarget_edges: Mapping[str, str] | None = None,
        record_drops: bool = True,
    ) -> HandsNodeSpec:
        props = node.find("props")
        delta = unq(props.value("delta")) if props and props.value("delta") else "DELTA_DEFAULT"
        kept_flags: list[str] = []
        if props is not None:
            for c in props.children:
                if c.key == "customFlags":
                    for flag in c.head[1:]:
                        if flag in vocab.AW_CF_2016:
                            kept_flags.append(flag)
                        elif record_drops:
                            k = f"{out_name}:{flag}"
                            dropped_flags[k] = dropped_flags.get(k, 0) + 1

        trees: list[HandsTreeSpec] = []
        bt = node.find("blendTrees")
        for tree in (bt.all("tree") if bt else ()):
            raw_idx = tree.value("modelIndex")
            src_idx = int(raw_idx) if raw_idx is not None else 0
            if src_idx == 0:
                dst_idx = 0
            elif src_weapon_idx is not None and src_idx == src_weapon_idx:
                dst_idx = 1
            else:
                continue

            anims_node = tree.find("anims")
            raw_aliases = list(anims_node.all("alias")) if anims_node else []
            eq_node = tree.find("blendEq")
            raw_eq = unq(" ".join(eq_node.head[1:])) if eq_node is not None else "anim0"

            new_eq, did_collapse = collapse_mod_select(
                raw_eq, effective_mod_index, len(raw_aliases), by_zoom=use_by_zoom)
            new_eq, did_norm = normalize_unknown_scalars(new_eq, known_scalars, fallback_weights)
            if did_collapse or did_norm:
                collapsed.append({
                    "node": out_name,
                    "model_index": str(dst_idx),
                    "before": raw_eq,
                    "after": new_eq,
                })

            built_aliases: list[HandsAliasSpec] = []
            for alias in raw_aliases:
                nm = alias.find("name")
                if nm is None or len(nm.head) < 2:
                    continue
                src_clip = unq(nm.head[1])
                if avail_lower is not None and src_clip.lower() not in avail_lower:
                    if src_clip.lower() not in missing_seen:
                        missing_seen.add(src_clip.lower())
                        missing_clips.append(src_clip)
                    continue
                if dst_idx == 0 and src_clip.lower() not in hands_seen:
                    hands_seen.add(src_clip.lower())
                    hands_clips.append(src_clip)
                elif dst_idx == 1 and src_clip.lower() not in weapon_seen:
                    weapon_seen.add(src_clip.lower())
                    weapon_clips.append(src_clip)
                namer = hands_clip_namer if dst_idx == 0 else weapon_clip_namer
                out_clip = namer(src_clip) if namer is not None else src_clip
                carried_as[src_clip.lower()] = out_clip
                wrap = unq(alias.value("wrap")) if alias.value("wrap") else "WRAP_CLAMP"
                rate_raw = alias.value("rate")
                rate = float(rate_raw) if rate_raw is not None else None
                built_aliases.append(HandsAliasSpec(clip=out_clip, wrap=wrap, rate=rate))

            if not built_aliases:
                continue

            # Clamp any animN index that fell out of bounds after dropping missing source clips
            max_idx = len(built_aliases) - 1
            new_eq = _ANIM_INDEX_RE.sub(
                lambda m: f"anim{min(int(m.group(1)), max_idx)}",
                new_eq,
            )
            trees.append(HandsTreeSpec(model_index=dst_idx, blend_eq=new_eq, anims=tuple(built_aliases)))

        edges: list[HandsEdgeSpec] = []
        edges_node = node.find("edges")
        parms_sink = dropped_parms if record_drops else {}
        for edge in (edges_node.all("edge") if edges_node else ()):
            to_state = unq(edge.value("toState")) if edge.value("toState") else ""
            if not to_state:
                continue
            to_sw = unq(edge.value("toSubWeb")) if edge.value("toSubWeb") else None
            if to_sw == source_subweb:
                to_sw = None
            elif to_sw is not None and not keep_external_edges:
                continue
            if to_sw is None and retarget_edges and to_state in retarget_edges:
                to_state = retarget_edges[to_state]
            bp = _parse_blend_parms(edge.find("blendParms"), parms_sink)
            edges.append(HandsEdgeSpec(to_state=to_state, to_subweb=to_sw, blend_parms=bp))

        return HandsNodeSpec(
            name=out_name,
            trees=tuple(trees),
            edges=tuple(edges),
            delta=delta,
            custom_flags=tuple(kept_flags),
        )

    for node in target_sw.all("node"):
        if node.name in split_recovery_map:
            # Primary path uses primary clip (0) directly with no zoomPCT blend;
            # companion alt_<state> plays mod_index directly for alt_* callers.
            nodes.append(_build_node(
                node,
                node.name,
                effective_mod_index=0,
                use_by_zoom=False,
            ))
            nodes.append(_build_node(
                node,
                split_recovery_map[node.name],
                effective_mod_index=mod_index,
                use_by_zoom=False,
                record_drops=False,
            ))
        else:
            nodes.append(_build_node(
                node,
                node.name,
                effective_mod_index=mod_index,
                use_by_zoom=node.name in shared_with_primary,
                retarget_edges=split_recovery_map if node.name in alt_callers else {},
            ))

    # every clip is carried now: the edge filters take the names their clips were carried under
    cleared: list[str] = []
    for i, node in enumerate(nodes):
        renamed: list[HandsEdgeSpec] = []
        for edge in node.edges:
            parms = dict(edge.blend_parms)
            for key in CLIP_FILTERS:
                clip = parms.get(key)
                if clip:
                    parms[key] = carried_as.get(str(clip).lower(), "")
                    if not parms[key]:
                        cleared.append(f"{node.name} -> {edge.to_state}: {key} {clip}")
            renamed.append(HandsEdgeSpec(to_state=edge.to_state, to_subweb=edge.to_subweb, blend_parms=parms))
        nodes[i] = HandsNodeSpec(name=node.name, trees=node.trees, edges=tuple(renamed), delta=node.delta,
                                 custom_flags=node.custom_flags)

    extra_models: tuple[str, ...] = ()
    host_report = None
    if host is not None:
        nodes, extra_models, host_report = complete_from_host(nodes, host, host_weapon_model=host_weapon_model)

    # Ensure generic_unhide_mod_select (Eternal's in-place weapon mod-swap animation) is directly
    # reachable from idle, bringup, and bringdown when present in the subweb, so in-play mod swaps
    # can transition straight into it without bouncing through generic_hide.
    if any(n.name == "generic_unhide_mod_select" for n in nodes):
        mod_select_blend = {
            "srcAnim": "",
            "exceptSrcAnim": "",
            "destAnim": "",
            "sourceStartFrame": 0,
            "sourceDuration": 32767,
            "destStartFrame": 0,
            "destDuration": 3,
        }
        for i, node in enumerate(nodes):
            if node.name in ("idle", "bringup", "bringdown"):
                if not any(e.to_subweb is None and e.to_state == "generic_unhide_mod_select" for e in node.edges):
                    nodes[i] = HandsNodeSpec(
                        name=node.name,
                        trees=node.trees,
                        edges=(*node.edges, HandsEdgeSpec(to_state="generic_unhide_mod_select", blend_parms=dict(mod_select_blend))),
                        delta=node.delta,
                        custom_flags=node.custom_flags,
                    )

    decl_text = hands_subweb_decl(subweb_out_name, weapon_md6, nodes, extra_models=extra_models)
    return HandsSubwebResult(
        subweb_name=subweb_out_name,
        weapon_md6=weapon_md6,
        mod_index=mod_index,
        decl_text=decl_text,
        nodes=nodes,
        hands_clips=hands_clips,
        weapon_clips=weapon_clips,
        missing_clips=missing_clips,
        collapsed_equations=collapsed,
        dropped_flags=dropped_flags,
        dropped_blend_parms=dropped_parms,
        cleared_filters=cleared,
        host=host_report,
    )


def retarget_hands_clips(
    clips_2016_form: Mapping[str, bytes],
    eternal_hands_skeleton: bytes,
    doom2016_hands_skeleton: bytes,
    skeleton_name: str = "md6/player/human/base/assets/mesh/marine.md6skl",
) -> tuple[dict[str, bytes], dict[str, dict]]:
    """Retarget a map of 1P hands clips (already in 2016 container/units) onto DOOM 2016's hands
    skeleton via :func:`doomforge.eternal.rules.model.retarget.carry`.

    Returns ``(retargeted_bytes_by_name, reports_by_name)``.
    """
    from mounts.doom_eternal.eternal.rules.model import retarget as RT

    out_clips: dict[str, bytes] = {}
    reports: dict[str, dict] = {}
    for name, body in clips_2016_form.items():
        retargeted, rep = RT.carry(body, eternal_hands_skeleton, doom2016_hands_skeleton, skeleton_name)
        out_clips[name] = retargeted
        reports[name] = rep
    return out_clips, reports


__all__ = [
    "HandsSubwebResult",
    "build_hands_subweb",
    "collapse_mod_select",
    "normalize_unknown_scalars",
    "retarget_hands_clips",
]
