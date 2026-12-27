"""First-person hands attachment carrier and hands animWeb subweb fragment writer (G1 contract).

Target contract:
- 1P weapon prop attach: carrier ``md6Def`` inheriting ``"player/fp_hands.md6"`` (or
  ``"player/mp.md6"``) with ``props { prop "<weapon>.md6" { tag "right_hand" { ... parent
  "righthandattach" } } }``, listed in ``gameplay/carriers.json`` ``"attachment_tags"``.
- 1P hands animWeb subweb: standalone fragment decl under ``decls/hands_subweb/<subweb>.decl``
  (engine path ``mods/<salt>/hands_subweb/<subweb>.decl``), listed in ``gameplay/carriers.json``
  ``"hands_subwebs"``, with ``modelInfos`` naming the weapon model(s) and ``subWebs.item[0]``
  addressing hands as ``modelIndex = 0`` and the weapon model ``item[0]`` as ``modelIndex = 1``.

A fragment joins the SnapMap player's hands web (``HANDS_WEB``), whose state machine is DOOM 2016's
own: idHands asks every weapon's subweb for the same states (jump, fall, the landings, melee, the
throw, charge). A subweb written from another game's web has only that game's states, so the
states it lacks come from its host, the subweb of the stock weapon the port inherits
(``read_host_subweb``, ``complete_from_host``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from mounts.sdk.doom2016.anim import decltree, vocab
from mounts.sdk.doom2016.anim.editor import md6def_tail

DEFAULT_HANDS_BASE = "player/fp_hands.md6"
MP_HANDS_BASE = "player/mp.md6"
DEFAULT_3P_PLAYER_BASE = "zion/characters/humans/mp_male/mp_uac_striker.md6"
DEFAULT_ATTACH_TAG = "right_hand"
DEFAULT_PARENT_JOINT = "righthandattach"
HANDS_SUBWEB_FOLDER = "hands_subweb"
# The hands animWeb of the SnapMap player (entityDef ``player/mp``: ``handsAnimWeb``), the web a fragment joins.
HANDS_WEB = "player/fp_hands_mp"
# The edge filters of a ``blendParms`` block that name a clip.
CLIP_FILTERS = ("srcAnim", "exceptSrcAnim", "destAnim")


@dataclass(frozen=True)
class HandsAliasSpec:
    """One clip alias inside a hands or weapon blend tree."""
    clip: str
    wrap: str = "WRAP_CLAMP"
    rate: float | None = None


@dataclass(frozen=True)
class HandsTreeSpec:
    """One model's blend tree inside a two-model hands animWeb node.

    ``model_index == 0`` is the player's hands; ``model_index == 1`` is ``modelInfos.item[0]``.
    """
    model_index: int
    blend_eq: str
    anims: tuple[HandsAliasSpec, ...] = ()


@dataclass(frozen=True)
class HandsEdgeSpec:
    """One state transition edge out of a hands animWeb node."""
    to_state: str
    to_subweb: str | None = None
    blend_parms: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HandsNodeSpec:
    """One node inside a hands animWeb subweb fragment."""
    name: str
    trees: tuple[HandsTreeSpec, ...] = ()
    edges: tuple[HandsEdgeSpec, ...] = ()
    delta: str = "DELTA_DEFAULT"
    custom_flags: tuple[str, ...] = ()


def _fmt_num(v: float) -> str:
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def hands_prop_md6def(
    weapon_md6: str,
    *,
    base_md6: str = DEFAULT_HANDS_BASE,
    tag_name: str = DEFAULT_ATTACH_TAG,
    parent_joint: str = DEFAULT_PARENT_JOINT,
    trans: Sequence[float] = (0.0, 0.0, 0.0),
    rot: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
    extra_props: Sequence[tuple[str, str, str, Sequence[float], Sequence[float]]] = (),
    events_body: str = "",
) -> str:
    """Write the G1 hands carrier md6Def registering weapon attachment tag info.

    ``weapon_md6`` is the weapon's md6Def name (e.g. ``mods/<salt>/<weapon>.md6``).
    Optional ``events_body`` inserts preformatted ``anim "..." { ... }`` event blocks so the same
    carrier can also supply ``clip_events`` for retargeted 1P hands clips.
    """
    if not weapon_md6:
        raise ValueError("weapon_md6 must be non-empty")
    if len(trans) != 3 or len(rot) != 4:
        raise ValueError("trans must have 3 floats and rot must have 4 floats")
    entries = [(weapon_md6, tag_name, parent_joint, trans, rot), *extra_props]
    prop_blocks: list[str] = []
    for model_name, tname, pjoint, tvec, rvec in entries:
        t_str = " ".join(_fmt_num(x) for x in tvec)
        r_str = " ".join(_fmt_num(x) for x in rvec)
        prop_blocks.append(
            f'\t\tprop "{_esc(model_name)}" {{\n'
            f'\t\t\ttag "{_esc(tname)}" {{\n'
            f"\t\t\t\ttrans ( {t_str} )\n"
            f"\t\t\t\trot ( {r_str} )\n"
            f'\t\t\t\tparent "{_esc(pjoint)}"\n'
            f"\t\t\t}}\n"
            f"\t\t}}\n"
        )
    events_section = f"\tevents {{\n{events_body}\t}}\n" if events_body else "\tevents {\n\t}\n"
    return (
        "{\n"
        "\tinit {\n"
        f'\t\tinherit "{_esc(base_md6)}"\n'
        "\t}\n"
        "\tuserProps {\n\t}\n"
        "\tjointGroups {\n\t}\n"
        + events_section
        + "\taliases {\n\t}\n"
        + md6def_tail(props="".join(prop_blocks))
        + "}\n"
    )


def third_person_prop_md6def(
    weapon_3p_md6: str,
    *,
    base_md6: str = DEFAULT_3P_PLAYER_BASE,
    right_joint: str = "weapon_right",
    left_joint: str = "weapon_left",
    trans: Sequence[float] = (0.0, 0.0, 0.0),
    rot: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
) -> str:
    """Write the 3P player carrier md6Def registering ``right_hand`` and ``left_hand`` attachment
    tags for ``weapon_3p_md6`` on DOOM 2016's SnapMap 3P player body (``mp_uac_striker.md6``)."""
    if not weapon_3p_md6:
        raise ValueError("weapon_3p_md6 must be non-empty")
    if len(trans) != 3 or len(rot) != 4:
        raise ValueError("trans must have 3 floats and rot must have 4 floats")
    t_str = " ".join(_fmt_num(x) for x in trans)
    r_str = " ".join(_fmt_num(x) for x in rot)
    prop_block = (
        f'\t\tprop "{_esc(weapon_3p_md6)}" {{\n'
        f'\t\t\ttag "right_hand" {{\n'
        f"\t\t\t\ttrans ( {t_str} )\n"
        f"\t\t\t\trot ( {r_str} )\n"
        f'\t\t\t\tparent "{_esc(right_joint)}"\n'
        f"\t\t\t}}\n"
        f'\t\t\ttag "left_hand" {{\n'
        f"\t\t\t\ttrans ( {t_str} )\n"
        f"\t\t\t\trot ( {r_str} )\n"
        f'\t\t\t\tparent "{_esc(left_joint)}"\n'
        f"\t\t\t}}\n"
        f"\t\t}}\n"
    )
    return (
        "{\n"
        "\tinit {\n"
        f'\t\tinherit "{_esc(base_md6)}"\n'
        "\t}\n"
        "\tuserProps {\n\t}\n"
        "\tjointGroups {\n\t}\n"
        "\tevents {\n\t}\n"
        "\taliases {\n\t}\n"
        + md6def_tail(props=prop_block)
        + "}\n"
    )


def hands_subweb_path(subweb_name: str, *, salt: str | None = None) -> str:
    """Author path (when ``salt is None``) or engine request path for a hands_subweb fragment."""
    leaf = subweb_name.strip("/").removesuffix(".decl")
    if salt:
        return f"mods/{salt}/{HANDS_SUBWEB_FOLDER}/{leaf}.decl"
    return f"decls/{HANDS_SUBWEB_FOLDER}/{leaf}.decl"


def _render_blend_parms(parms: Mapping[str, Any], indent: str) -> list[str]:
    """An edge's ``blendParms`` block in 2016's form: each key written as ``vocab.ANIMWEB_BLENDPARMS_2016`` reads it
    (a clip, a blend type and an origin blend quoted, a frame count bare, a flag as the bare key)."""
    lines = [f"{indent}blendParms {{"]
    for key, value in parms.items():
        kind = vocab.ANIMWEB_BLENDPARMS_2016.get(key)
        if kind is None:
            raise ValueError(f"blendParms key {key!r} is not one DOOM 2016's animWebs write")
        if kind == "flag":
            if value:
                lines.append(f"{indent}\t{key}")
        elif kind == "number":
            lines.append(f"{indent}\t{key} {int(value)}")
        else:
            lines.append(f'{indent}\t{key} "{_esc(str(value))}"')
    lines.append(f"{indent}}}")
    return lines


def hands_subweb_decl(
    subweb_name: str,
    weapon_md6: str,
    nodes: Sequence[HandsNodeSpec],
    *,
    extra_models: Sequence[str] = (),
) -> str:
    """Write a standalone G1 ``hands_subweb`` fragment decl in native bare DOOM 2016 animWeb syntax.

    Matches stock ``animweb/player/fp_hands_mp.decl`` and ``snapmap-plus`` ``sh_hands_subweb_compose``:
    ``modelInfos`` lists ``weapon_md6`` first (referenced as ``modelIndex 1`` in blend trees;
    ``modelIndex 0`` is always the player's hands), ``states`` declares every node state used,
    and ``subWebs`` holds ``subWeb "<subweb_name>" { ... }``.
    """
    if not subweb_name:
        raise ValueError("subweb_name must be non-empty")
    if not weapon_md6:
        raise ValueError("weapon_md6 must be non-empty")

    models = [weapon_md6, *extra_models]
    state_names = list(dict.fromkeys(node.name for node in nodes))
    lines = [
        "{",
        "\tmodelInfos {",
    ]
    for model in models:
        lines.append(f'\t\t"{_esc(model)}" ""')
    lines.append("\t}")
    if state_names:
        lines.append("\tstates {")
        for st in state_names:
            lines.append(f'\t\tstate "{_esc(st)}" {{')
            lines.append("\t\t}")
        lines.append("\t}")
    lines += [
        "\tsubWebs {",
        f'\t\tsubWeb "{_esc(subweb_name)}" {{',
        "\t\t\tprops {",
        "\t\t\t\tcolor ( 0 0 1 1 )",
        "\t\t\t\thub 0",
        "\t\t\t\tvisible 1",
        "\t\t\t}",
    ]
    for node in nodes:
        lines += [
            f'\t\t\tnode "{_esc(node.name)}" {{',
            "\t\t\t\tprops {",
            f"\t\t\t\t\tdelta {node.delta}",
        ]
        if node.custom_flags:
            flags = " ".join(node.custom_flags)
            lines.append(f"\t\t\t\t\tcustomFlags {flags}")
        lines += [
            "\t\t\t\t}",
            "\t\t\t\tblendTrees {",
        ]
        for tree in node.trees:
            lines += [
                "\t\t\t\t\ttree {",
                f"\t\t\t\t\t\tmodelIndex {int(tree.model_index)}",
                f'\t\t\t\t\t\tblendEq "{_esc(tree.blend_eq)}"',
                "\t\t\t\t\t\tanims {",
            ]
            for alias in tree.anims:
                lines += [
                    "\t\t\t\t\t\t\talias {",
                    f'\t\t\t\t\t\t\t\tname "{_esc(alias.clip)}"',
                    f"\t\t\t\t\t\t\t\twrap {alias.wrap}",
                ]
                if alias.rate is not None and abs(alias.rate - 1.0) > 1e-6:
                    lines.append(f"\t\t\t\t\t\t\t\trate {_fmt_num(alias.rate)}")
                lines.append("\t\t\t\t\t\t\t}")
            lines += [
                "\t\t\t\t\t\t}",
                "\t\t\t\t\t}",
            ]
        lines.append("\t\t\t\t}")
        if node.edges:
            lines.append("\t\t\t\tedges {")
            for edge in node.edges:
                lines += [
                    "\t\t\t\t\tedge {",
                    f'\t\t\t\t\t\ttoState "{_esc(edge.to_state)}"',
                ]
                if edge.to_subweb:
                    lines.append(f'\t\t\t\t\t\ttoSubWeb "{_esc(edge.to_subweb)}"')
                if edge.blend_parms:
                    lines.extend(_render_blend_parms(edge.blend_parms, "\t\t\t\t\t\t"))
                lines.append("\t\t\t\t\t}")
            lines.append("\t\t\t\t}")
        lines.append("\t\t\t}")
    lines += [
        "\t\t}",
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class HostSubweb:
    """One subweb of a stock hands animWeb, as the completion reads it. A tree's ``model_index`` is the web's own
    index into ``models``."""
    web: str
    name: str
    models: tuple[str, ...]
    scalars: frozenset[str]
    nodes: tuple[HandsNodeSpec, ...]


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _read_blend_parms(block: decltree.Node | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in (block.children if block is not None else ()):
        kind = vocab.ANIMWEB_BLENDPARMS_2016.get(c.key)
        if kind == "flag":
            out[c.key] = True
        elif kind == "number":
            out[c.key] = int(float(c.head[1]))
        elif kind == "string":
            out[c.key] = decltree.unq(" ".join(c.head[1:]))
    return out


def read_host_subweb(web_text: str, subweb: str, *, web: str = HANDS_WEB) -> HostSubweb:
    """Read ``subweb`` of a stock hands animWeb (the installed game's text) with the web's models and scalars.

    Control bytes are white space to the game's lexer (a stock web carries stray ones in node props)."""
    root = decltree.parse_text(_CONTROL.sub(" ", web_text))
    props = root.find("props")
    infos = props.find("modelInfos") if props is not None else None
    models = tuple(decltree.unq(c.head[0]) for c in (infos.children if infos is not None else ()) if c.head)
    scalars = root.find("scalars")
    names = frozenset(c.key for c in (scalars.children if scalars is not None else ()) if c.head)
    subwebs = root.find("subWebs")
    found = subwebs.find("subWeb", subweb) if subwebs is not None else None
    if found is None:
        raise ValueError(f"animWeb {web} has no subWeb {subweb!r}")
    nodes: list[HandsNodeSpec] = []
    for node in found.all("node"):
        node_props = node.find("props")
        delta = node_props.value("delta", "DELTA_DEFAULT") if node_props is not None else "DELTA_DEFAULT"
        flags = tuple(node_props.find("customFlags").head[1:]) if (
            node_props is not None and node_props.find("customFlags") is not None) else ()
        trees: list[HandsTreeSpec] = []
        blend_trees = node.find("blendTrees")
        for tree in (blend_trees.all("tree") if blend_trees is not None else ()):
            anims = tree.find("anims")
            aliases = []
            for alias in (anims.all("alias") if anims is not None else ()):
                rate = alias.value("rate")
                aliases.append(HandsAliasSpec(
                    clip=decltree.unq(alias.value("name", "")),
                    wrap=alias.value("wrap", "WRAP_CLAMP"),
                    rate=float(rate) if rate is not None else None,
                ))
            trees.append(HandsTreeSpec(
                model_index=int(tree.value("modelIndex", "0")),
                blend_eq=decltree.unq(tree.value("blendEq", '"anim0"')),
                anims=tuple(aliases),
            ))
        edges: list[HandsEdgeSpec] = []
        edge_block = node.find("edges")
        for edge in (edge_block.all("edge") if edge_block is not None else ()):
            to_subweb = edge.value("toSubWeb")
            edges.append(HandsEdgeSpec(
                to_state=decltree.unq(edge.value("toState", "")),
                to_subweb=decltree.unq(to_subweb) if to_subweb is not None else None,
                blend_parms=_read_blend_parms(edge.find("blendParms")),
            ))
        nodes.append(HandsNodeSpec(name=node.name or "", trees=tuple(trees), edges=tuple(edges),
                                   delta=delta, custom_flags=flags))
    return HostSubweb(web=web, name=subweb, models=models, scalars=names, nodes=tuple(nodes))


def _clip_leaf(clip: str) -> str:
    return clip.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".md6anim")


def _clips_by_leaf(nodes: Sequence[HandsNodeSpec], model_index: int) -> dict[str, str]:
    """The clips ``model_index`` plays anywhere in ``nodes``, by leaf name; a leaf two clips share names neither."""
    seen: dict[str, set[str]] = {}
    for node in nodes:
        for tree in node.trees:
            if tree.model_index == model_index:
                for alias in tree.anims:
                    seen.setdefault(_clip_leaf(alias.clip), set()).add(alias.clip)
    return {leaf: next(iter(clips)) for leaf, clips in seen.items() if len(clips) == 1}


def _same_model(a: str, b: str) -> bool:
    return a.replace("\\", "/").lower() == b.replace("\\", "/").lower()


def complete_from_host(
    nodes: Sequence[HandsNodeSpec],
    host: HostSubweb,
    *,
    host_weapon_model: str | None = None,
) -> tuple[list[HandsNodeSpec], tuple[str, ...], dict[str, Any]]:
    """Give a port's subweb every state of its host's subweb that it lacks.

    ``nodes`` are the port's: ``model_index`` 0 the hands, 1 the port's weapon model. Each node of ``host`` the port
    has no node for is taken as the host writes it, clip by clip:

    - a hands clip the port also plays (the same leaf name: the two games' clips share their names) is the port's,
      so the hands hold the port's weapon as its own clips pose them; any other stays the host's stock clip;
    - the host weapon's tree (``host_weapon_model``, the md6Def the host weapon's decl animates) plays on the port's
      weapon only where the port's weapon has every clip of it by leaf name: a stock weapon clip drives a skeleton the
      port's weapon does not have;
    - a tree of any other stock model (a thrown item) stays, its model listed after the port's weapon.

    A node both have keeps the port's trees and edges and gains the host's edges into the states taken, so the path
    search reaches them as it does in the host. An edge to another subweb is not written here: the product composes
    the weapon-switch edges of the whole web. Returns ``(nodes, extra_models, report)``.

    Evidence: the 21 subwebs of ``player/fp_hands_mp`` each carry their own jump, fall, landing, melee and throw
    nodes (26 to 31 nodes a subweb), and a request for a state a subweb lacks has no path. Grade: read (the stock
    web); the hand pose of a stock clip on another weapon is watched only at the owner's look.
    """
    have = {node.name for node in nodes}
    hands = _clips_by_leaf(nodes, 0)
    weapon = _clips_by_leaf(nodes, 1)
    host_weapon_index = next(
        (i for i, model in enumerate(host.models) if host_weapon_model and _same_model(model, host_weapon_model)), None)
    host_by_name = {node.name: node for node in host.nodes}
    taken = [node for node in host.nodes if node.name not in have]
    extra_models: list[str] = []
    substituted: dict[str, str] = {}
    stock_clips: list[str] = []
    dropped_trees: list[str] = []

    def port_clip(clip: str, by_leaf: Mapping[str, str]) -> str:
        mine = by_leaf.get(_clip_leaf(clip))
        if mine is None:
            if clip not in stock_clips:
                stock_clips.append(clip)
            return clip
        substituted[clip] = mine
        return mine

    def port_tree(tree: HandsTreeSpec, owner: str) -> HandsTreeSpec | None:
        if tree.model_index == 0:
            return replace(tree, anims=tuple(replace(a, clip=port_clip(a.clip, hands)) for a in tree.anims))
        if tree.model_index == host_weapon_index:
            if any(_clip_leaf(a.clip) not in weapon for a in tree.anims):
                dropped_trees.append(owner)
                return None
            return replace(tree, model_index=1,
                           anims=tuple(replace(a, clip=port_clip(a.clip, weapon)) for a in tree.anims))
        model = host.models[tree.model_index]
        if model not in extra_models:
            extra_models.append(model)
        return replace(tree, model_index=2 + extra_models.index(model))

    def port_filters(parms: Mapping[str, Any]) -> dict[str, Any]:
        return {key: (substituted.get(value, value) if key in CLIP_FILTERS else value) for key, value in parms.items()}

    out: list[HandsNodeSpec] = []
    borrowed_trees: dict[str, tuple[HandsTreeSpec, ...]] = {}
    for node in taken:
        borrowed_trees[node.name] = tuple(
            t for t in (port_tree(tree, node.name) for tree in node.trees) if t is not None)
    taken_names = {node.name for node in taken}
    edges_added = 0
    for node in nodes:
        twin = host_by_name.get(node.name)
        reached = {edge.to_state for edge in node.edges if edge.to_subweb is None}
        added: list[HandsEdgeSpec] = []
        for edge in (twin.edges if twin is not None else ()):
            if edge.to_subweb is None and edge.to_state in taken_names and edge.to_state not in reached:
                reached.add(edge.to_state)
                parms = dict(edge.blend_parms)
                for key in ("srcAnim", "exceptSrcAnim"):
                    # the host filters on its own clip of this node; the port's node plays the port's clip of the
                    # same leaf, and an edge whose source clip the port lacks applies to any clip
                    if parms.get(key):
                        parms[key] = hands.get(_clip_leaf(parms[key]), "")
                added.append(replace(edge, blend_parms=port_filters(parms)))
        edges_added += len(added)
        out.append(replace(node, edges=(*node.edges, *added)) if added else node)
    for node in taken:
        out.append(replace(
            node,
            trees=borrowed_trees[node.name],
            edges=tuple(replace(edge, blend_parms=port_filters(edge.blend_parms))
                        for edge in node.edges if edge.to_subweb is None),
        ))
    report = {
        "host": f"{host.web}::{host.name}",
        "states_taken": [node.name for node in taken],
        "edges_into_taken_states": edges_added,
        "clips_the_port_plays": len(substituted),
        "stock_clips_kept": stock_clips,
        "weapon_trees_left_out": dropped_trees,
        "stock_models_kept": list(extra_models),
    }
    return out, tuple(extra_models), report


def weapon_hands_states(edit) -> dict[str, str]:
    """The hands states a 2016 ``weapon`` decl names, by field path: ``edit`` is the decl's resolved ``edit`` block
    (``doomforge.core.decl.decltext``). idHands asks the weapon's subweb for each by name: the shot's state
    (``overrideShootState``, a burst's ``burstShootState``, ``zoomShootState``) and the charge's
    (``chargeInfo.chargeAnimStateName``). Census of the stock weapon decls: 20 values over these four fields."""
    from mounts.sdk.core.decl.decltext import unquote

    out: dict[str, str] = {}
    for key in ("overrideShootState", "zoomShootState"):
        value = unquote(edit.scalar(key))
        if value:
            out[key] = value
    charge = edit.find("chargeInfo")
    value = unquote(charge.scalar("chargeAnimStateName")) if charge is not None else None
    if value:
        out["chargeInfo.chargeAnimStateName"] = value
    bursts = edit.find("burstInfo")
    for row in (bursts.children if bursts is not None and bursts.is_block else ()):
        value = unquote(row.scalar("burstShootState")) if row.is_block else None
        if value:
            out[f"burstInfo.{row.key}.burstShootState"] = value
    return out


def register_hands_in_modjson(
    author: Mapping[str, Any],
    *,
    attachment_tags: Sequence[str] = (),
    hands_subwebs: Sequence[str] = (),
) -> dict[str, Any]:
    """Return a copy of ``author`` with G1 hands fields registered before source splitting."""
    out = dict(author)
    if attachment_tags:
        merged_tags = list(dict.fromkeys([*(out.get("attachment_tags") or ()), *attachment_tags]))
        out["attachment_tags"] = merged_tags
    if hands_subwebs:
        merged_webs = list(dict.fromkeys([*(out.get("hands_subwebs") or ()), *hands_subwebs]))
        out["hands_subwebs"] = merged_webs
    return out


def _qnorm(q: Sequence[float]) -> tuple[float, float, float, float]:
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def _qinv(q: Sequence[float]) -> tuple[float, float, float, float]:
    x, y, z, w = _qnorm(q)
    return (-x, -y, -z, w)


def _qmul(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _qslerp(a: Sequence[float], b: Sequence[float], t: float) -> tuple[float, float, float, float]:
    a = _qnorm(a)
    b = _qnorm(b)
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b
    dot = sum(a[k] * b[k] for k in range(4))
    if dot < 0.0:
        b = tuple(-c for c in b)
        dot = -dot
    if dot > 0.9995:
        return _qnorm(tuple(a[k] + t * (b[k] - a[k]) for k in range(4)))
    theta = math.acos(max(-1.0, min(1.0, dot)))
    s = math.sin(theta)
    w0 = math.sin((1.0 - t) * theta) / s
    w1 = math.sin(t * theta) / s
    return _qnorm(tuple(w0 * a[k] + w1 * b[k] for k in range(4)))


def borrowed_clip_rebase_mode(clip_path: str) -> str | None:
    """Classify how a borrowed stock 2016 hands clip should be rebased onto the ported weapon's idle pose.

    - Airborne/locomotion clips (``jump*``, ``fall*``, ``land_*``) hold ``"full"`` weight (1.0) so
      they preserve DOOM 2016's bounce/bob while staying anchored at the ported weapon's exact rest
      pose instead of jumping forward to the stock weapon's rest pose.
    - Melee entry clips (``*melee*_into*``) ramp ``"ramp_out"`` (1.0 -> 0.0) so they depart cleanly
      from the ported weapon's idle pose into the strike.
    - Melee recovery clips (``*melee*_out*``) ramp ``"ramp_in"`` (0.0 -> 1.0) so they recover
      directly onto the ported weapon's rest pose without overshooting forward and snapping back.
    """
    leaf = _clip_leaf(clip_path)
    if leaf.startswith(("jump", "fall", "land_")):
        return "full"
    if "melee" in leaf and "_into" in leaf:
        return "ramp_out"
    if "melee" in leaf and "_out" in leaf:
        return "ramp_in"
    return None


def rebase_borrowed_hands_clip(
    clip_bytes: bytes,
    host_idle_bytes: bytes,
    port_idle_bytes: bytes,
    skeleton_2016: bytes,
    *,
    weight_mode: str = "full",
) -> bytes:
    """Rebase a stock DOOM 2016 hands clip from ``host_idle_bytes``'s rest pose to ``port_idle_bytes``'s.

    Stock DOOM 2016 ``fp_hands`` clips drive the arm IK rig joints (``rig_arm_*``) directly and leave
    ``LeftArm``/``RightArm``/``LeftForeArm``/``RightForeArm`` at bind pose. When ``clip_bytes`` already
    animates ``rig_*`` joints, we transfer ``q_out = slerp(q_f, q_port * inv(q_host) * q_f, w)`` and
    ``t_out = t_f + w * (t_port - t_host)`` directly over every joint animated by ``clip_bytes`` or
    ``host_idle_bytes`` (including ``rig_*``), without stripping ``rig_*`` or re-running IK from bind
    pose. For FK-only clips without ``rig_*`` tracks, we rebase non-rig joints and recompute the native
    IK rig tracks via :func:`doomforge.doom2016.anim.limbs.rig_tracks`.
    """
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.anim.limbs import rig_tracks
    from mounts.sdk.doom2016.model import skeleton_edit as SE

    if weight_mode not in ("full", "ramp_in", "ramp_out"):
        raise ValueError(f"unknown weight_mode {weight_mode!r}")

    table = SE.joint_table(skeleton_2016)
    bind = SE.bind_pose(skeleton_2016)
    rig_joints = {i for i, (name, _p) in enumerate(table) if name.lower().startswith("rig_")}
    n_joints = len(table)

    clip_frames = AT.sample(clip_bytes)
    n_frames = len(clip_frames)
    if n_frames == 0:
        return clip_bytes
    host_r, host_t = AT.sample(host_idle_bytes)[0]
    port_r, port_t = AT.sample(port_idle_bytes)[0]

    clip_has_rig = any(
        (j in rig_joints)
        for fr_r, fr_t in clip_frames
        for j in (*fr_r.keys(), *fr_t.keys())
    )

    active_r: set[int] = set()
    active_t: set[int] = set()
    for fr_r, fr_t in clip_frames:
        active_r.update(fr_r.keys())
        active_t.update(fr_t.keys())
    active_r.update(host_r.keys())
    active_t.update(host_t.keys())
    if clip_has_rig:
        active_r = {j for j in active_r if 0 <= j < n_joints}
        active_t = {j for j in active_t if 0 <= j < n_joints}
    else:
        active_r.update(port_r.keys())
        active_t.update(port_t.keys())
        active_r = {j for j in active_r if 0 <= j < n_joints and j not in rig_joints}
        active_t = {j for j in active_t if 0 <= j < n_joints and j not in rig_joints}

    dq_by_joint: dict[int, tuple[float, float, float, float]] = {}
    for j in active_r:
        qh = _qnorm(host_r.get(j, bind[j][0]))
        qp = _qnorm(port_r.get(j, bind[j][0]))
        dq_by_joint[j] = _qmul(qp, _qinv(qh))

    dt_by_joint: dict[int, tuple[float, float, float]] = {}
    for j in active_t:
        th = host_t.get(j, bind[j][1])
        tp = port_t.get(j, bind[j][1])
        dt_by_joint[j] = (tp[0] - th[0], tp[1] - th[1], tp[2] - th[2])

    weights: list[float] = []
    for f in range(n_frames):
        if weight_mode == "full":
            weights.append(1.0)
        elif n_frames == 1:
            weights.append(1.0 if weight_mode == "ramp_in" else 0.0)
        else:
            u = f / float(n_frames - 1)
            if weight_mode == "ramp_in":
                weights.append(0.5 * (1.0 - math.cos(math.pi * u)))
            else:
                weights.append(0.5 * (1.0 + math.cos(math.pi * u)))

    out_r: dict[int, list[tuple[float, float, float, float]]] = {}
    for j in sorted(active_r):
        dq = dq_by_joint[j]
        default_q = _qnorm(bind[j][0])
        track = []
        for f in range(n_frames):
            qf = _qnorm(clip_frames[f][0].get(j, default_q))
            qt = _qmul(dq, qf)
            track.append(_qslerp(qf, qt, weights[f]))
        out_r[j] = track

    out_t: dict[int, list[tuple[float, float, float]]] = {}
    for j in sorted(active_t):
        dx, dy, dz = dt_by_joint[j]
        default_t = bind[j][1]
        track = []
        for f in range(n_frames):
            tf = clip_frames[f][1].get(j, default_t)
            w = weights[f]
            track.append((tf[0] + w * dx, tf[1] + w * dy, tf[2] + w * dz))
        out_t[j] = track

    id_map = {j: j for j in range(n_joints)}
    stripped = AT.retarget(clip_bytes, id_map, channels="SU")
    rebuilt = AT.rebuild(stripped, rotations=out_r, translations=out_t)
    if not clip_has_rig:
        rebuilt, _rig = rig_tracks(rebuilt, skeleton_2016)
    return rebuilt


def bake_additive_weapon_clip(
    base_clip_bytes: bytes,
    additive_clip_bytes: bytes,
    skeleton_2016: bytes,
) -> bytes:
    """Compose an additive DOOM 2016 weapon clip onto frame 0 of ``base_clip_bytes`` into a
    standard non-additive full-pose ``bmd6anim`` usable directly inside a hands animWeb node.
    """
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container, serialize_2016
    from mounts.sdk.doom2016.model import skeleton_edit as SE

    table = SE.joint_table(skeleton_2016)
    bind = SE.bind_pose(skeleton_2016)
    n_joints = len(table)

    base_frames = AT.sample(base_clip_bytes)
    add_frames = AT.sample(additive_clip_bytes)
    n_frames = len(add_frames)
    if n_frames == 0:
        return additive_clip_bytes
    base_r, base_t = base_frames[0] if base_frames else ({}, {})

    active_r: set[int] = set(base_r.keys())
    active_t: set[int] = set(base_t.keys())
    for fr_r, fr_t in add_frames:
        active_r.update(fr_r.keys())
        active_t.update(fr_t.keys())
    active_r = {j for j in active_r if 0 <= j < n_joints}
    active_t = {j for j in active_t if 0 <= j < n_joints}

    ident_q = (0.0, 0.0, 0.0, 1.0)
    ident_t = (0.0, 0.0, 0.0)

    out_r: dict[int, list[tuple[float, float, float, float]]] = {}
    for j in sorted(active_r):
        qb = _qnorm(base_r.get(j, bind[j][0]))
        out_r[j] = [_qmul(qb, _qnorm(add_frames[f][0].get(j, ident_q))) for f in range(n_frames)]

    out_t: dict[int, list[tuple[float, float, float]]] = {}
    for j in sorted(active_t):
        tb = base_t.get(j, bind[j][1])
        track = []
        for f in range(n_frames):
            ta = add_frames[f][1].get(j, ident_t)
            track.append((tb[0] + ta[0], tb[1] + ta[1], tb[2] + ta[2]))
        out_t[j] = track

    id_map = {j: j for j in range(n_joints)}
    stripped = AT.retarget(additive_clip_bytes, id_map, channels="SU")
    rebuilt = AT.rebuild(stripped, rotations=out_r, translations=out_t)

    # Clear the additive flag bit (bit 0 at blob offset 0x0E..0x10, big-endian u16).
    cont = parse_container(rebuilt)
    blob = bytearray(cont["blob"])
    flags = int.from_bytes(blob[0x0E:0x10], "big") & ~1
    blob[0x0E:0x10] = flags.to_bytes(2, "big")
    return serialize_2016(
        cont["ts_anim"], cont["ts_skel"], cont["skel"], cont["tb"], cont["nb"],
        bytes(blob), cont["trailing"],
    )


def rewrite_subweb_clips(
    nodes: Sequence[HandsNodeSpec],
    clip_map: Mapping[str, str],
) -> list[HandsNodeSpec]:
    """Replace clip references (case-insensitive) in blend trees and edge filters across ``nodes``."""
    if not clip_map:
        return list(nodes)
    lower_map = {k.lower(): v for k, v in clip_map.items()}
    out: list[HandsNodeSpec] = []
    for node in nodes:
        new_trees = tuple(
            replace(
                tree,
                anims=tuple(
                    replace(a, clip=lower_map.get(a.clip.lower(), a.clip))
                    for a in tree.anims
                ),
            )
            for tree in node.trees
        )
        new_edges = []
        for edge in node.edges:
            if edge.blend_parms:
                bp = dict(edge.blend_parms)
                for key in CLIP_FILTERS:
                    val = bp.get(key)
                    if val and str(val).lower() in lower_map:
                        bp[key] = lower_map[str(val).lower()]
                new_edges.append(replace(edge, blend_parms=bp))
            else:
                new_edges.append(edge)
        out.append(replace(node, trees=new_trees, edges=tuple(new_edges)))
    return out


__all__ = [
    "CLIP_FILTERS",
    "DEFAULT_3P_PLAYER_BASE",
    "DEFAULT_ATTACH_TAG",
    "DEFAULT_HANDS_BASE",
    "DEFAULT_PARENT_JOINT",
    "HANDS_SUBWEB_FOLDER",
    "HANDS_WEB",
    "MP_HANDS_BASE",
    "HandsAliasSpec",
    "HandsEdgeSpec",
    "HandsNodeSpec",
    "HandsTreeSpec",
    "HostSubweb",
    "bake_additive_weapon_clip",
    "complete_from_host",
    "borrowed_clip_rebase_mode",
    "hands_prop_md6def",
    "hands_subweb_decl",
    "hands_subweb_path",
    "read_host_subweb",
    "rebase_borrowed_hands_clip",
    "register_hands_in_modjson",
    "rewrite_subweb_clips",
    "third_person_prop_md6def",
    "weapon_hands_states",
]
