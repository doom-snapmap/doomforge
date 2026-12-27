"""General DOOM Eternal -> DOOM 2016 player weapon translation rules.

Every module here is keyed solely on Eternal decl schemas, enums, and asset structure,
never on any weapon or enemy package name.
"""

from __future__ import annotations

from mounts.doom_eternal.eternal.rules.weapon.decls import (
    ETERNAL_ONLY_FX_CONDITIONS,
    ETERNAL_ONLY_PROJECTILE_FIELDS,
    ETERNAL_ONLY_WEAPON_FIELDS,
    BuiltDecl,
    build_player_ammo,
    build_player_damage,
    build_player_projectile,
    build_player_weapon,
    filter_weapon_fx_conditions,
)
from mounts.doom_eternal.eternal.rules.weapon.handsweb import (
    HandsSubwebResult,
    build_hands_subweb,
    collapse_mod_select,
    retarget_hands_clips,
)
from mounts.doom_eternal.eternal.rules.weapon.meshvis import (
    MeshVisResult,
    body_kit_to_show_hide,
    resolve_mesh_visibility,
    show_hide_to_node,
)
from mounts.doom_eternal.eternal.rules.weapon.variants import (
    NumericOverride,
    ReticleSpec,
    WeaponVariantSpec,
    read_reticle,
    resolve_variants,
)

__all__ = [
    "ETERNAL_ONLY_FX_CONDITIONS",
    "ETERNAL_ONLY_PROJECTILE_FIELDS",
    "ETERNAL_ONLY_WEAPON_FIELDS",
    "BuiltDecl",
    "HandsSubwebResult",
    "MeshVisResult",
    "NumericOverride",
    "ReticleSpec",
    "WeaponVariantSpec",
    "body_kit_to_show_hide",
    "build_hands_subweb",
    "build_player_ammo",
    "build_player_damage",
    "build_player_projectile",
    "build_player_weapon",
    "collapse_mod_select",
    "filter_weapon_fx_conditions",
    "read_reticle",
    "resolve_mesh_visibility",
    "resolve_variants",
    "retarget_hands_clips",
    "show_hide_to_node",
]
