"""Source-neutral DOOM 2016 weapon pickup chain writer.

Writes the four SnapMap weapon pickup decls:
1. ``propitem``: binds the pickup interaction to a flat ``weapon`` decl (``inventoryDecl``).
2. Pickup ``entityDef``: the placed pickup and the dropped one, each on its stock base, with
   ``renderModelInfo.model`` and ``useableComponentDecl`` (plus optional ``showHideMeshInfo``).
3. Spawner ``entityDef`` (``idSnapMapGameEntity_Spawner``): pairs static + drop pickups and sets
   ``useableComponentDecl`` and ``renderModelToUse``.
4. Toybox ``snapEditorEntityDef``: inherits ``weapons/weapon_base`` with preview image, tags,
   ``sortPriority``, and optional Weapon Mod property-sheet inspector binding.

Global editor pickers (``weapon_inspector.decl`` and ``weapon_spawner_inspector.decl``) are
composed at runtime by ``snapmap-plus``'s ``modregistry.c`` across all installed mods; individual
weapon mods never emit shadow overrides of those stock decls.
"""

from __future__ import annotations

from typing import Mapping, Sequence


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _list_block(name: str, values: Sequence[str], indent: str) -> list[str]:
    lines = [f"{indent}{name} = {{", f"{indent}\tnum = {len(values)};"]
    for i, item in enumerate(values):
        lines.append(f'{indent}\titem[{i}] = "{_esc(item)}";')
    lines.append(f"{indent}}}")
    return lines


def propitem_decl(
    weapon_decl: str,
    *,
    inherit: str = "weapon/coop/base",
    delay_before_useable_ms: int | None = None,
) -> str:
    """Write a DOOM 2016 ``propitem`` decl pointing ``inventoryDecl`` at ``weapon_decl``."""
    if not weapon_decl:
        raise ValueError("weapon_decl must be non-empty")
    lines = [
        "{",
        f'\tinherit = "{_esc(inherit)}";',
        "\tedit = {",
        f'\t\tinventoryDecl = "{_esc(weapon_decl)}";',
    ]
    if delay_before_useable_ms is not None:
        lines.append(f"\t\tdelayBeforeUseableMS = {int(delay_before_useable_ms)};")
    lines += ["\t}", "}"]
    return "\n".join(lines) + "\n"


PICKUP_STATIC_BASE = "coop/pickup/default"
PICKUP_DROP_BASE = "coop/pickup/default_drop"
TOYBOX_META_CATEGORY_TAG = "#str_snapentity_metacategory_toybox"
TOYBOX_WEAPONS_CATEGORY_TAG = "#str_snapentity_category_weapons"


def pickup_entitydef_decl(
    model_name: str,
    propitem_name: str,
    *,
    dropped: bool = False,
    show_hide: Mapping[str, Sequence[str]] | None = None,
    placeable: bool = False,
    editor_name: str = "",
    fx_decl: str | None = None,
) -> str:
    """Write a DOOM 2016 pickup ``entityDef`` referencing ``model_name`` and ``propitem_name``.

    ``dropped``: the pickup a player drops (the spawner's ``entityPinata``) instead of the placed one
    (``entityStatic``). The placed one inherits ``coop/pickup/default`` and stays shown when used
    (``hideOnUse = false``); the dropped one inherits ``coop/pickup/default_drop`` (touch pickup, drop physics, the
    kill trigger, the abandonment timer). Read from the stock pairs (every stock SnapMap weapon's ``_one_use`` and
    ``_drop`` pickup)."""
    if not model_name or not propitem_name:
        raise ValueError("model_name and propitem_name must be non-empty")
    lines = [
        "{",
        f'\tinherit = "{PICKUP_DROP_BASE if dropped else PICKUP_STATIC_BASE}";',
        "\teditorVars {",
        f"\t\tplaceable = {'true' if placeable else 'false'};",
        f'\t\teditorName = "{_esc(editor_name)}";',
        "\t}",
        "\tedit = {",
    ]
    if not dropped:
        lines.append("\t\thideOnUse = false;")
    if fx_decl:
        lines.append(f'\t\tfxDecl = "{_esc(fx_decl)}";')
    lines += [
        "\t\trenderModelInfo = {",
        f'\t\t\tmodel = "{_esc(model_name)}";',
    ]
    if show_hide:
        hide = list(show_hide.get("meshesToHide") or ())
        show = list(show_hide.get("meshesToShow") or ())
        if hide or show:
            lines.append("\t\t\tshowHideMeshInfo = {")
            if hide:
                lines.extend(_list_block("meshesToHide", hide, "\t\t\t\t"))
            if show:
                lines.extend(_list_block("meshesToShow", show, "\t\t\t\t"))
            lines.append("\t\t\t}")
    lines += [
        "\t\t}",
        f'\t\tuseableComponentDecl = "{_esc(propitem_name)}";',
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"


def spawner_entitydef_decl(
    display_name_tag: str,
    static_pickup: str,
    drop_pickup: str,
    propitem_name: str,
    render_model: str,
    *,
    spawn_on_start: bool = True,
) -> str:
    """Write a SnapMap ``idSnapMapGameEntity_Spawner`` weapon spawner ``entityDef``."""
    lines = [
        "{",
        '\tclass = "idSnapMapGameEntity_Spawner";',
        "\teditorVars {",
        "\t\trotatable = false;",
        "\t\tshowOrientation = false;",
        "\t\tshowFixedBox = false;",
        "\t\tshowInRenderMode = false;",
        "\t\tplaceable = false;",
        "\t\tplaceableInLayers = false;",
        "\t\tcolor = ( 1, 1, 1, 1 );",
        "\t\tsize = ( 0, 0, 0 );",
        "\t\toriginOffset = ( 0, 0, 0 );",
        '\t\tmaterial = "";',
        '\t\teditorName = "";',
        '\t\tdescription = "";',
        "\t}",
        "\tedit = {",
        "\t\tspawnerEntityPair = {",
        f'\t\t\tdisplayName = "{_esc(display_name_tag)}";',
        f'\t\t\tentityStatic = "{_esc(static_pickup)}";',
        f'\t\t\tentityPinata = "{_esc(drop_pickup)}";',
        "\t\t}",
        f'\t\tuseableComponentDecl = "{_esc(propitem_name)}";',
        f"\t\tspawnOnStart = {'true' if spawn_on_start else 'false'};",
        f'\t\trenderModelToUse = "{_esc(render_model)}";',
        "\t\tlootData = {",
        "\t\t\tenable = true;",
        "\t\t}",
        "\t\tpickupBecomesUsedEvent = true;",
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"


def toybox_weapon_decl(
    spawner_entity: str,
    display_name_tag: str,
    description_tag: str,
    preview_image: str,
    render_model: str,
    *,
    inherit: str = "weapons/weapon_base",
    placeable: bool = True,
    meta_category_tag: str | None = TOYBOX_META_CATEGORY_TAG,
    category_tag: str | None = TOYBOX_WEAPONS_CATEGORY_TAG,
    sort_priority: int | None = None,
    weapon_mod_inspector: str | None = None,
) -> str:
    """Write a Toybox ``snapEditorEntityDef`` row for a weapon pickup."""
    lines = [
        "{",
        f'\tinherit = "{_esc(inherit)}";',
        "\tedit = {",
    ]
    if meta_category_tag:
        lines.append(f'\t\tmetaCategoryNameTag = "{_esc(meta_category_tag)}";')
    if category_tag:
        lines.append(f'\t\tcategoryNameTag = "{_esc(category_tag)}";')
    lines += [
        f'\t\tpreviewImage = "{_esc(preview_image)}";',
        f'\t\tdisplayNameTag = "{_esc(display_name_tag)}";',
        f'\t\tdisplayDescriptionTag = "{_esc(description_tag)}";',
        f'\t\tentityDef = "{_esc(spawner_entity)}";',
    ]
    if sort_priority is not None:
        lines.append(f"\t\tsortPriority = {int(sort_priority)};")
    lines += [
        "\t\trenderInfo = {",
        f'\t\t\trenderModelName = "{_esc(render_model)}";',
        '\t\t\talternateRenderModelPath = "renderModelToUse";',
        "\t\t}",
    ]
    if weapon_mod_inspector:
        lines += [
            "\t\tpropertySheets = {",
            "\t\t\titem[0] = {",
            "\t\t\t\tproperties = {",
            "\t\t\t\t\tnum = 7;",
            "\t\t\t\t\titem[6] = {",
            '\t\t\t\t\t\tpath = "useableComponentDecl";',
            '\t\t\t\t\t\tdisplayNameTag = "#str_snapproperty_weapon_mod";',
            '\t\t\t\t\t\tdescriptionTag = "#str_snapproperty_weapon_mod_desc";',
            f'\t\t\t\t\t\tinspector = "{_esc(weapon_mod_inspector)}";',
            "\t\t\t\t\t}",
            "\t\t\t\t}",
            "\t\t\t}",
            "\t\t}",
        ]
    lines += [
        "\t\tflags = {",
        f"\t\t\tplaceable = {'true' if placeable else 'false'};",
        "\t\t}",
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"


__all__ = [
    "PICKUP_DROP_BASE",
    "PICKUP_STATIC_BASE",
    "TOYBOX_META_CATEGORY_TAG",
    "TOYBOX_WEAPONS_CATEGORY_TAG",
    "pickup_entitydef_decl",
    "propitem_decl",
    "spawner_entitydef_decl",
    "toybox_weapon_decl",
]
