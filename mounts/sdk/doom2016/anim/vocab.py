"""DOOM 2016 (build 13954591) vocabulary the animation layer must conform to.

Sources of record (all read-only, all in the repository):

* frame-command names and registered argument formats:
  ``tests/fixtures/md6/md6_framecommand_catalog_2016.json`` (639 commands).
  The formats of every command the demon uses (42 plus ``ae_notify``) were
  re-read from both installed 13954591 executables by lane TY5
  (``work/TY5/scripts/fmtscan.py``; identical on Vulkan and OpenGL and
  identical to the fixture).
* enum constants: ``reference/snaphak_info/enumvals.hpp`` (2016 names).
* animWeb custom flags: the 31 ``AW_CF_*`` names present in both 13954591
  executables (byte scan, lane TY5); pinned below.

How 2016's md6 frame-command parser (VK 0x141711420 / GL 0x141711e10) reads
an explicit argument line: the TOKEN picks the reader and must agree with the
registered format character at that position, otherwise the lexer reporter
fires and the whole md6Def fails to parse.  ``ACCEPTS`` is that table.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
CATALOG = Path(__file__).resolve().parents[2] / "schemas" / "md6" / "md6_framecommand_catalog_2016.json"
ENUMVALS = REPO / "reference" / "snaphak_info" / "enumvals.hpp"

# format characters each body token is accepted for (parser VK 0x141711420 / GL 0x141711e10). The vector token is
# ``vec3`` on both renderers (the compared constant, VK 0x14221c0c8 / GL 0x142235e18, holds "vec3"; 1,309 stock rows
# write ``vec3 ( x y z )`` and none ``vector``); the token reads three numbers in parentheses, as ``angles`` does.
ACCEPTS = {
    "bool": "b",
    "int": "i",
    "float": "f",
    "vec3": "v",
    "angles": "a",
    "string": "s215",
    "joint": "2",
    "jointName": "2",
}
# decl-pointer tokens the converter names (a decl type keyword; format character 'd'). The parser takes any decl type
# name the decl manager resolves (``is_decl_token``); these are the ones the converter renames.
DECL_TOKENS = frozenset({"sound", "damage", "aiVoiceOver", "projectile"})
# read as one token and checked against no format (the parser's ``animalias`` branch)
UNTYPED_TOKENS = frozenset({"animalias"})


@functools.lru_cache(maxsize=1)
def _decl_type_names() -> frozenset[str]:
    from mounts.sdk.doom2016.decls.typeinfo import decl_types

    return frozenset(decl_types())


def is_decl_token(token: str) -> bool:
    """Is ``token`` a 2016 decl type name, which the row parser reads as a decl pointer (format 'd')?"""
    return token in DECL_TOKENS or token in _decl_type_names()


def is_enum_token(token: str) -> bool:
    """Is ``token`` read as an enum type name: no plain, untyped or decl token of the row grammar?"""
    return token not in ACCEPTS and token not in UNTYPED_TOKENS and not is_decl_token(token)

# The keys of an animWeb's top `props` block in DOOM 2016: every key the 411 shipped 2016 animWebs write there (census
# of the installed archives, R-LV4). The engine's parse refuses any other key ("Unknown token 'graphTool' in 'props'
# block": the second ported demon's web, live, R-LV4), and a refused web leaves its demon with no body anim-web (level 6).
ANIMWEB_PROPS_2016 = frozenset({
    "editPos", "gridSize", "snapToGrid", "showGrid", "alwaysShowIntraSubwebLinks", "defaultBlendOutWindow",
    "defaultBlendDuration", "defaultBlendType", "alwaysShowNodeProps", "showAbbreviatedNodeProps",
    "showIncomingLinks", "showAnimName", "showWrapMode", "showRate", "showDelta", "showBlendEq", "showTransition",
    "modelInfos", "subWebBlend", "models",
})

# The keys of an animWeb node's `props` block DOOM 2016 reads: the node props parser compares the token against these
# and refuses any other ("Unknown token '%s' in anim web node 'props' block.", a lexer error: the web fails to parse).
# Read on both renderers (VK FUN_141720c70, GL FUN_1417216d0; the last constant, VK 0x142604bb8, is "pos"); the stock
# webs write ten of them (524 animWebs: delta, pos, customFlags and the seven transition flags but ``transition``).
# Eternal's parser reads one more, ``debugFlags`` (animWebNodeDebugFlag_t, Eternal VK FUN_141906400).
ANIMWEB_NODE_PROPS_2016 = frozenset({
    "delta", "startTransition", "transition", "stopTransition", "stepTransition", "turnTransition",
    "genericTransition", "focusTransition", "customFlags", "metaData", "pos",
})

# The keys of an edge's `blendParms` block and how DOOM 2016 writes each value: census of the 157 shipped animWebs
# (22,807 edges). A clip, a blend type and an origin blend are quoted strings (``blendType "BLEND_EASEIN_EASEOUT"``:
# 2,492 of 2,492 quoted; the parser refuses a bare word, "expected a string but found 'BLEND_EASEIN_EASEOUT'", and the
# whole web with it), a frame count is a bare integer, and a flag is the bare key. The parser reads five more keys no
# stock web writes (``checks/grammar.py``); a writer of 2016's form does not write them.
ANIMWEB_BLENDPARMS_2016 = {
    "srcAnim": "string", "exceptSrcAnim": "string", "destAnim": "string",
    "sourceStartFrame": "number", "sourceDuration": "number", "destStartFrame": "number", "destDuration": "number",
    "originBlend": "string", "blendType": "string",
    "sourceEndRelative": "flag", "destEndRelative": "flag", "exceptLooping": "flag",
}

AW_CF_2016 = frozenset({
    "AW_CF_ALLOW_ADDITIVE_SHOOT", "AW_CF_ALLOW_RANDOM_REPEATS", "AW_CF_ATTACK",
    "AW_CF_AUTO_FK", "AW_CF_AUTO_SPHERE_MODEL_TRACE", "AW_CF_AVOID_RECENTLY_PLAYED",
    "AW_CF_CHECK_FAILSAFE_TIMER", "AW_CF_CONTEXTUAL_ACTION", "AW_CF_CORRECT_TO_GROUND",
    "AW_CF_COUNTER_TRACKING_ROTATION", "AW_CF_DODGE", "AW_CF_FORCE_DAMAGEDIR_FRONT",
    "AW_CF_HANGOUT_ATTACK", "AW_CF_IDLE_CYCLE", "AW_CF_INTERACT", "AW_CF_MOVE_CYCLE",
    "AW_CF_PASSTHROUGH", "AW_CF_PREVENT_MODEL_CLIPPING", "AW_CF_RECOVER",
    "AW_CF_RECOVER_ATTACK", "AW_CF_SUPPRESS_CLASSIC_DEATH", "AW_CF_SUPPRESS_DAMAGE",
    "AW_CF_SUPPRESS_DELTA_CORRECTION", "AW_CF_SUPPRESS_RIG_ALIGNER",
    "AW_CF_SUPPRESS_TRACKING", "AW_CF_SYNCGROUP_LOCO", "AW_CF_SYNC_DISABLE_FIRST_QUARTER",
    "AW_CF_SYNC_FORCE_MASTER", "AW_CF_SYNC_INIT", "AW_CF_UNINTERRUPTIBLE",
    "AW_CF_USE_MULTIPLE_INTERRUPT",
})


@functools.lru_cache(maxsize=1)
def formats() -> dict[str, str]:
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    return {r["name"]: r["fmt"] for r in rows}


@functools.lru_cache(maxsize=1)
def enum_names() -> frozenset[str]:
    rx = re.compile(r"static const \w+ (\w+) =")
    return frozenset(rx.findall(ENUMVALS.read_text(encoding="utf-8", errors="replace")))


def token_accepts(token: str, fmt_char: str) -> bool:
    """Would 2016's parser accept body token ``token`` for format ``fmt_char``?"""
    if token in ACCEPTS:
        return fmt_char in ACCEPTS[token]
    if token in UNTYPED_TOKENS:
        return True
    if is_decl_token(token):
        return fmt_char == "d"
    # anything else is an enum type name (e.g. fxCondition_t): format 'i'
    return fmt_char == "i"


def enum_value_known(value: str, enum_type: str = "") -> bool:
    """Is every name of ``value`` a 2016 constant of ``enum_type``?

    enumvals.hpp writes class-scoped enums as ``Scope__NAME``
    (``idDeclAIVoiceOver::aiVoiceOverCategory_t`` -> ``idDeclAIVoiceOver__CHATTER``)."""
    names = enum_names()
    scope = enum_type.split("::")[0] + "__" if "::" in enum_type else ""
    return all(part in names or (scope and scope + part in names) for part in value.split())
