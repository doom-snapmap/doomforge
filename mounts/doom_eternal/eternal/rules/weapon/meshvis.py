"""Translate Eternal weapon ``showHideMeshInfo`` / ``showHideMeshInfo3rd`` and 3P ``meshKits``
into DOOM 2016 ``meshShowHideInfo_t`` blocks.

Rule (keyed on Eternal ``showHideMeshInfo``, ``showHideMeshInfo3rd``, and md6Def ``meshKits.Body``):
- An upgrade decl's ``showHideMeshInfo`` / ``showHideMeshInfo3rd`` takes precedence over a secondary
  weapon decl's own list when the upgrade specifies concrete surfaces (some Eternal secondary decls
  carry legacy placeholder names that are absent from the mesh, while the upgrade decl carries the
  exact surface names).
- When the target mesh's actual surface names are known, any listed name not present on the mesh
  (e.g. Eternal editor helper names or legacy kit aliases) is dropped and recorded with its reason
  so the 2016 decl references only real mesh surfaces.
- A 3P md6Def's ``meshKits.Body`` group maps a chosen kit to ``meshesToShow`` (the kit's surfaces)
  and ``meshesToHide`` (surfaces belonging to other Body kits and not to the chosen kit).

Evidence: read from DOOM Eternal weapon, upgrade, and 3P md6Def decls; DOOM 2016
``idMD6Util::meshShowHideInfo_t`` reflection. Grade: read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from mounts.sdk.core.decl.decltext import Node, quote, unquote
from mounts.doom_eternal.eternal.rules.model.kits import body_kits


@dataclass
class MeshVisResult:
    """Resolved DOOM 2016 ``meshShowHideInfo_t`` surface lists plus dropped non-surface names."""
    meshes_to_hide: list[str] = field(default_factory=list)
    meshes_to_show: list[str] = field(default_factory=list)
    dropped: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, list[str]]:
        return {
            "meshesToHide": list(self.meshes_to_hide),
            "meshesToShow": list(self.meshes_to_show),
        }


def extract_show_hide_lists(block: Node | None) -> tuple[list[str], list[str]]:
    """Read ``(meshesToHide, meshesToShow)`` string lists from a ``showHideMeshInfo`` decl block."""
    if block is None or not block.is_block:
        return [], []

    def _items(key: str) -> list[str]:
        sub = block.find(key)
        if sub is None or not sub.is_block:
            return []
        out: list[str] = []
        for child in sub.children:
            if not child.is_block and child.key.startswith("item["):
                val = unquote(child.value)
                if val:
                    out.append(val)
        return out

    return _items("meshesToHide"), _items("meshesToShow")


def _surface_names(surfaces: Sequence[str] | None) -> dict[str, list[str]] | None:
    """Index both draw surfaces and the authored mesh groups split by material."""
    if surfaces is None:
        return None
    names: dict[str, list[str]] = {}
    for surface in surfaces:
        key = surface.lower()
        names.setdefault(key, []).append(surface)
        group, separator, material_index = key.rpartition("$")
        if separator and material_index.isdecimal():
            names.setdefault(group, []).append(surface)
    return names


def _filter_to_mesh(
    names: Sequence[str],
    valid_surfaces: Mapping[str, Sequence[str]] | None,
    list_name: str,
    dropped: list[dict[str, str]],
) -> list[str]:
    seen: set[str] = set()
    kept: list[str] = []
    for raw in names:
        matches = [raw] if valid_surfaces is None else valid_surfaces.get(raw.lower(), ())
        if not matches:
            dropped.append({
                "list": list_name,
                "surface": raw,
                "reason": "named in Eternal showHideMeshInfo but absent from target mesh surfaces",
            })
            continue
        for surface in matches:
            key = surface.lower()
            if key not in seen:
                seen.add(key)
                kept.append(surface)
    return kept


def resolve_mesh_visibility(
    *,
    base_block: Node | None = None,
    secondary_block: Node | None = None,
    upgrade_block: Node | None = None,
    mesh_surfaces: Sequence[str] | None = None,
) -> MeshVisResult:
    """Resolve effective DOOM 2016 ``meshesToHide`` / ``meshesToShow`` for one weapon variant.

    Precedence: ``upgrade_block`` > ``secondary_block`` > ``base_block`` (the first source whose
    lists contain at least one surface present on the mesh when ``mesh_surfaces`` is given, or
    the first non-empty source otherwise).
    """
    valid = _surface_names(mesh_surfaces)

    candidates = [
        ("upgrade", upgrade_block),
        ("secondary", secondary_block),
        ("base", base_block),
    ]
    chosen_hide: list[str] = []
    chosen_show: list[str] = []
    dropped: list[dict[str, str]] = []

    for label, blk in candidates:
        if blk is None:
            continue
        hide, show = extract_show_hide_lists(blk)
        if not hide and not show:
            continue
        if valid is not None:
            any_match = any(n.lower() in valid for n in (*hide, *show))
            if not any_match:
                for n in hide:
                    dropped.append({
                        "list": "meshesToHide",
                        "surface": n,
                        "reason": f"{label} showHideMeshInfo names no surface of the target mesh; superseded",
                    })
                for n in show:
                    dropped.append({
                        "list": "meshesToShow",
                        "surface": n,
                        "reason": f"{label} showHideMeshInfo names no surface of the target mesh; superseded",
                    })
                continue
        chosen_hide, chosen_show = hide, show
        break

    final_hide = _filter_to_mesh(chosen_hide, valid, "meshesToHide", dropped)
    final_show = _filter_to_mesh(chosen_show, valid, "meshesToShow", dropped)
    show_lower = {s.lower() for s in final_show}
    final_hide = [s for s in final_hide if s.lower() not in show_lower]
    return MeshVisResult(meshes_to_hide=final_hide, meshes_to_show=final_show, dropped=dropped)


def body_kit_to_show_hide(
    md6def_text: str,
    kit_name: str | None = None,
    *,
    mesh_surfaces: Sequence[str] | None = None,
) -> MeshVisResult:
    """Convert an Eternal 3P md6Def's ``meshKits.Body`` group for ``kit_name`` into DOOM 2016
    ``meshesToHide`` / ``meshesToShow`` lists.

    When ``kit_name`` is None, selects the first declared Body kit (Eternal's default).
    """
    kits = body_kits(md6def_text)
    if not kits:
        return MeshVisResult()
    chosen_key = None
    if kit_name:
        for k in kits:
            if k.lower() == kit_name.lower():
                chosen_key = k
                break
    if chosen_key is None:
        chosen_key = next(iter(kits))
    shown = list(kits[chosen_key])
    shown_lower = {s.lower() for s in shown}
    hidden: list[str] = []
    seen_hidden: set[str] = set()
    for other_kit, members in kits.items():
        if other_kit == chosen_key:
            continue
        for surf in members:
            sl = surf.lower()
            if sl not in shown_lower and sl not in seen_hidden:
                seen_hidden.add(sl)
                hidden.append(surf)
    valid = _surface_names(mesh_surfaces)
    dropped: list[dict[str, str]] = []
    return MeshVisResult(
        meshes_to_hide=_filter_to_mesh(hidden, valid, "meshesToHide", dropped),
        meshes_to_show=_filter_to_mesh(shown, valid, "meshesToShow", dropped),
        dropped=dropped,
    )


def show_hide_to_node(result: MeshVisResult, block_key: str = "showHideMeshInfo") -> Node:
    """Serialize a :class:`MeshVisResult` into a ``decltext.Node`` ``meshShowHideInfo_t`` block."""
    children: list[Node] = []
    for key, values in (("meshesToHide", result.meshes_to_hide), ("meshesToShow", result.meshes_to_show)):
        if not values:
            continue
        items = [Node("num", str(len(values)))] + [
            Node(f"item[{i}]", quote(v)) for i, v in enumerate(values)
        ]
        children.append(Node(key, children=items))
    return Node(block_key, children=children)


__all__ = [
    "MeshVisResult",
    "body_kit_to_show_hide",
    "extract_show_hide_lists",
    "resolve_mesh_visibility",
    "show_hide_to_node",
]
