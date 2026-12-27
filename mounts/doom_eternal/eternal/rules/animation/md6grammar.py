"""The md6Def grammar helpers the animation layer uses: Eternal md6Def text split into its top-level blocks,
and the joint groups, their surface tokens, the props and the mesh kits translated to DOOM 2016's form.

The body-variant surface selection is handled by the model converter. Highlight supports its empty group.
"""

from __future__ import annotations
from collections import Counter
import functools
import json
import pathlib
import re
from mounts.sdk.doom2016.decls import decl_text as dt

# Repository root, for the digest-pinned engine-vocabulary fixtures below.
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[5]


_PRESERVED_BLOCK_ORDER = (
    "userProps",
    "jointGroups",
    "aliases",
    "props",
    "eyeInfoCollection",
    "meshKits",
    "userChannelWeightGroupOverride",
)


_HANDLED_BLOCKS = frozenset({"init", "events", *_PRESERVED_BLOCK_ORDER})


# `rigs` names md6rig resources that live in the SOURCE game's archives. This
# pipeline converts no md6rig, so a preserved `rigs` entry always names a file
# the owner pack does not ship. The engine loads each named rig as a nested
# resource DURING the md6Def parse, and that failed nested load fails the whole
# parse -- so the owner's game md6Def never yields an animated model, and the
# play-spawn init (which requires an idTreeAnimator built from the md6Def)
# throws "No animated model specified for '<owner>'" and ejects the player.
# DIRECT, 2026-07-30 console capture: "Failed to read file while loading
# md6rig:characters/monsters/<demon>/base/<demon> from md6Def:<demon>.md6" (x2),
# immediately followed by "parse error while loading md6Def:<demon>.md6", with
# no other engine error between them; the owner's EDITOR md6Def, which carries
# no `rigs` block over the same mesh and skeleton, parses and animates. `rigs`
# is therefore recognized and recorded, but never emitted, until a rig
# conversion domain can ship the resource such a block would name.
_INERT_ETERNAL_BLOCKS = frozenset(
    {"discreteCollection", "rigs", "dependentModels"}
)


# The ONLY keys 2016's joint-group `args { }` parser accepts (0x147AF90 tests
# exactly these three, then raises a LEXER warning -- which fails the whole
# declaration). Eternal adds `userFlags`, which is harmless inside a group
# whose KIND we already drop but FATAL inside a kind 2016 keeps: archive-wide
# it appears 67 times inside `hitTestGroup` across 6 md6Defs (baron,
# baron_armor, baron_darklord, doomhunter, turret). Both current owners carry
# it only inside `targetingGroup`, which is why it has never fired here.
_2016_ARGS_KEYS = frozenset({"vec3", "surfType", "contentsFlags"})


# Eternal `args {}` keys reviewed and dispositioned. `userFlags` (noMelee /
# aimAssist) has no 2016 `args` counterpart, so the line is DROPPED and the
# group keeps its remaining args; an empty `args { }` is valid.
_INERT_ETERNAL_ARGS_KEYS = frozenset({"userFlags"})


# The joint-group kinds DOOM 2016's collection parser accepts. The first 13 are
# the kinds it actually consumes (its own fixed kind table; corroborated by the
# 13 distinct kinds observed across all 503 shipped 2016 md6Def declarations);
# the remaining 5 it recognizes and deliberately skips. `jointGroup` is the
# generic form it tests before the kind table. Any other leading token makes
# the parser raise a LEXER warning, which fails the whole declaration -- see
# _translate_joint_groups.
_2016_JOINT_GROUP_KINDS = frozenset({
    "damageGroup",
    "hitTestGroup",
    "twitchGroup",
    "painGroup",
    "deathGroup",
    "traceGroup",
    "headTrackingGroup",
    "focusGroup",
    "orientationGroup",
    "limblossGroup",
    "eyeGroup",
    "feetGroup",
    "silhouetteGroup",
    "radiusDamageGroup",
    "headTrackingIKGroup",
    "reparentGroup",
    "upgradeGroup",
    "autoblendGroup",
    "jointGroup",
})


_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


_VISIBLE_BY_DEFAULT_RE = re.compile(
    r"^[ \t]*visibleByDefault[ \t]+(?:true|false)[ \t]*(?:\n)?$"
)


_ETERNAL_EMPTY_MESH_KIT_RE = re.compile(
    r"(?m)^[ \t]*(Body|Highlight)[ \t]+0[ \t]*\{[ \t]*\n"
    r"[ \t]*\}[ \t]*(?:\n|$)"
)

# Eternal's Body kit group with its kits (a mesh shared by body variants): the converted model carries the kit its
# entity picks and leaves the other kits' surfaces out (doomforge.eternal.rules.model.kits), so the group has
# nothing left to say, and DOOM 2016, which has no Body slot, is not given it
_ETERNAL_BODY_KITS_RE = re.compile(
    r'(?m)^[ \t]*(Body)[ \t]+[1-9]\d*[ \t]*\{[ \t]*\n(?:[ \t]*"[^"]+"[ \t]*=[ \t]*"[^"]*"[ \t]*\n)*'
    r"[ \t]*\}[ \t]*(?:\n|$)"
)


# DOOM 2016's idDeclMD6 carries exactly five mesh-kit slots -- idlib.h:
# `idList<idPair<idStr, idList<int>>>[5] meshKitGroups` -- and every shipped
# 2016 declaration that has the block writes all five, in this order (503-decl
# corpus: 103 carry `meshKits`, and each spells these five names in this
# sequence). The ORDINAL is the engine's kit index, which is what makes the
# order load-bearing rather than cosmetic: MESH_KIT_GORE = 2 is `Gore`, and
# index 4 is `Melee_Highlight` -- exactly the two groups
# idTreeAnimator::idTreeAnimator (0x1414b8fc0) auto-hides after initialising
# the animator's 64-bit per-mesh visibility mask (animator+0xee8) to
# all-visible. Hiding is therefore driven entirely by kit MEMBERSHIP: a
# surface named by no kit group keeps its bit set and renders unconditionally,
# which is why a declaration that omits `meshKits` draws its intact body and
# every gore chunk at once.
_2016_MESH_KIT_SLOTS = (
    "Heads",
    "Gear",
    "Gore",
    "Door",
    "Melee_Highlight",
)


_MESH_KIT_SLOT_RE = re.compile(
    r"(?m)^[ \t]*([A-Za-z_][A-Za-z0-9_]*)[ \t]+(\d+)[ \t]*\{"
)


# The mesh name on the right may legitimately be EMPTY: the shipped Eternal
# decl of the second ported demon declares `"Unibrow_sock" = ""`, a kit group that names no
# surface and so contributes no visibility bits. Counting it is what the
# declaration's own slot count does, so the pattern must accept it.
_MESH_KIT_PAIR_RE = re.compile(
    r'(?m)^[ \t]*"([^"]+)"[ \t]*=[ \t]*"([^"]*)"[ \t]*$'
)


# Eternal's DESTRUCTIBLE family -- intact armour plating that the breakable
# system detaches on damage -- is marked by a `breakable` token in the mesh
# surface name (`gun_barrel_breakable_lf_base`, `mechleg_upper_breakable_rt_
# base`, the second ported demon's `gun_breakable_base`). It is NOT gore geometry.
#
# DOOM 2016 never kit-assigns such a surface: across all 103 shipped 2016
# md6Defs that carry a `meshKits` block -- 676 kit pairs -- exactly ZERO name
# a breakable on either side of the pair, and 2016's own kit surfaces follow a
# different convention entirely (`wound_*`, 490 of 676). 2016 renders
# breakable armour unconditionally and removes it through the breakable /
# gore-wound system, never through kit hiding.
#
# Eternal is not self-consistent here, so copying its block verbatim is not
# "faithful" -- it is arbitrary. The first ported demon's Eternal decl puts 4 of its 5 breakable
# surfaces in `Gore` but leaves `cables_abdomen_breakable_base` out; the
# second ported demon's Eternal decl leaves its only breakable out. Carrying the first demon's 4
# into 2016 puts intact armour in a group the animator auto-hides at spawn,
# and NO emitted gore wound ever shows those groups again -- so the gun barrel
# and the mechanical leg plating are hidden permanently and the demon spawns
# already reading as damaged.
_ETERNAL_BREAKABLE_SURFACE_TOKEN = "breakable"


def _is_breakable_surface(name: str) -> bool:
    """True when a mesh-kit name marks Eternal's destructible family."""

    return _ETERNAL_BREAKABLE_SURFACE_TOKEN in name.split("_")


class Md6DefBuildError(ValueError):
    """Stable coded failure while translating one source md6Def."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _skip_layout(text: str, cursor: int) -> int:
    """Skip whitespace and comments between top-level blocks."""

    length = len(text)
    while cursor < length:
        if text[cursor].isspace():
            cursor += 1
            continue
        if text.startswith("//", cursor):
            end = text.find("\n", cursor + 2)
            return length if end < 0 else _skip_layout(text, end + 1)
        if text.startswith("/*", cursor):
            end = text.find("*/", cursor + 2)
            if end < 0:
                raise Md6DefBuildError(
                    "md6def_source_malformed",
                    "source declaration has an unterminated comment",
                )
            cursor = end + 2
            continue
        break
    return cursor


def _top_level_blocks(text: str) -> dict[str, str]:
    text = text.replace("\r\n", "\n")
    start = 0
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        raise Md6DefBuildError(
            "md6def_source_malformed",
            "source declaration has no outer declaration block",
        )
    try:
        close = dt.find_matching_brace(text, start)
    except (AssertionError, ValueError) as exc:
        raise Md6DefBuildError(
            "md6def_source_malformed",
            "source declaration has unbalanced braces",
        ) from exc
    if text[close + 1 :].strip():
        raise Md6DefBuildError(
            "md6def_source_malformed",
            "source declaration has trailing non-layout data",
        )

    root = text[start + 1 : close]
    blocks: dict[str, str] = {}
    cursor = 0
    while True:
        cursor = _skip_layout(root, cursor)
        if cursor >= len(root):
            break
        match = _IDENTIFIER_RE.match(root, cursor)
        if match is None:
            raise Md6DefBuildError(
                "md6def_source_malformed",
                "source declaration has an unsupported top-level token",
            )
        name = match.group(0)
        block_open = root.find("{", match.end())
        if block_open >= len(root) or root[block_open] != "{":
            raise Md6DefBuildError(
                "md6def_source_malformed",
                f"top-level {name!r} is not a brace block",
            )
        header = root[match.end() : block_open].strip()
        if header and not (
            name == "eyeInfoCollection"
            and re.fullmatch(r"[0-9]+", header) is not None
        ):
            raise Md6DefBuildError(
                "md6def_source_malformed",
                f"top-level {name!r} has an unsupported block header",
            )
        try:
            block_close = dt.find_matching_brace(root, block_open)
        except (AssertionError, ValueError) as exc:
            raise Md6DefBuildError(
                "md6def_source_malformed",
                f"top-level {name!r} block is unbalanced",
            ) from exc
        if name in blocks:
            raise Md6DefBuildError(
                "md6def_source_block_duplicate",
                f"top-level {name!r} appears more than once",
            )
        blocks[name] = root[cursor : block_close + 1]
        cursor = block_close + 1

    unknown = sorted(
        set(blocks) - _HANDLED_BLOCKS - _INERT_ETERNAL_BLOCKS
    )
    if unknown:
        raise Md6DefBuildError(
            "md6def_source_block_unsupported",
            f"source declaration has unreviewed top-level blocks {unknown!r}",
        )
    for required in ("init", "events"):
        if required not in blocks:
            raise Md6DefBuildError(
                "md6def_source_block_missing",
                f"source declaration has no {required!r} block",
            )
    return blocks


def _translate_props(block: str | None) -> tuple[str | None, int]:
    if block is None:
        return None, 0
    occurrences = len(re.findall(r"\bvisibleByDefault\b", block))
    lines = block.splitlines(keepends=True)
    output = [
        line for line in lines if _VISIBLE_BY_DEFAULT_RE.fullmatch(line) is None
    ]
    removed = len(lines) - len(output)
    if occurrences != removed:
        raise Md6DefBuildError(
            "md6def_property_translation_unsupported",
            (
                "visibleByDefault appears outside the exact reviewed "
                "Eternal property form"
            ),
        )
    return "".join(output), removed


def _translate_joint_groups(
    block: str | None,
) -> tuple[str | None, dict[str, int]]:
    """Drop joint groups whose KIND DOOM 2016's parser does not know.

    2016's joint-group collection parser consumes a fixed 13-kind table and
    additionally recognizes-and-skips 5 more. Any OTHER leading token makes it
    emit a LEXER warning -- and a lexer warning is fatal to the decl: the decl
    parse wrapper fails the declaration when either the lexer error flag
    (+0x6c8) or the lexer WARNING flag (+0x6c9) is set, and the joint-group
    reporter sets +0x6c9. A failed owner md6Def yields no animated model, so
    play-spawn throws "No animated model specified" and ejects the player.

    Worse, on an unknown kind the parser reports WITHOUT consuming the group
    body, so it then reads the group's own name and brace as further stray
    tokens (the observed `Unknown token 'traversalGroup'` immediately followed
    by `Unknown token 'head'`).

    So an Eternal-only kind must never be emitted. The 2016 gore/damage path
    reads the kinds this keeps (damageGroup + hitTestGroup, with meshKits Gore),
    so dropping Eternal's own gore/traversal/targeting group vocabulary costs
    nothing 2016 could have consumed.
    """
    if block is None:
        return None, {}
    removed: Counter[str] = Counter()
    output: list[str] = []
    depth = 0
    skipping_at: int | None = None
    for line in block.splitlines(keepends=True):
        delta = line.count("{") - line.count("}")
        if skipping_at is not None:
            depth += delta
            if depth <= skipping_at:
                skipping_at = None
            continue
        stripped = line.strip()
        if depth == 1 and stripped and not stripped.startswith("}"):
            kind = stripped.split()[0]
            if kind not in _2016_JOINT_GROUP_KINDS:
                removed[kind] += 1
                skipping_at = depth
                depth += delta
                if depth <= skipping_at:
                    skipping_at = None
                continue
        output.append(line)
        depth += delta
    if skipping_at is not None:
        raise Md6DefBuildError(
            "md6def_joint_group_translation_unsupported",
            "an unknown joint group never closed its block",
        )
    return "".join(output), dict(sorted(removed.items()))


_SURFTYPE_MAP_FIXTURE = (
    _REPO_ROOT
    / "mounts"
    / "sdk"
    / "schemas"
    / "md6"
    / "md6def_surftype_map_eternal_to_2016.json"
)


_SURFTYPE_CATALOG_FIXTURE = (
    _REPO_ROOT / "mounts" / "sdk" / "schemas" / "md6" / "md6def_surftype_catalog_2016.json"
)


@functools.lru_cache(maxsize=1)
def _surftype_tables() -> tuple[dict[str, str | None], frozenset[str]]:
    """The DERIVED Eternal->2016 surfType map plus the 2016 valid-token set.

    The 2016 vocabulary is the compiled ``surfTypes_t`` reflection enum (42
    tokens); an unknown token raises a LEXER warning, which fails the whole
    md6Def. The Eternal side is likewise a closed reflection enum (54
    constants) whose every shipped token this map covers, so a new demon
    needs no per-demon discovery -- only a genuinely novel Eternal token
    fails, and it fails by name.
    """

    rows = json.loads(_SURFTYPE_MAP_FIXTURE.read_text(encoding="utf-8"))["rows"]
    catalog = json.loads(_SURFTYPE_CATALOG_FIXTURE.read_text(encoding="utf-8"))
    valid = frozenset(row["token"] for row in catalog["tokens"])
    mapping: dict[str, str | None] = {}
    for row in rows:
        target = None if row["action"] == "omit" else row["target_2016_token"]
        if target is not None and target not in valid:
            raise Md6DefBuildError(
                "md6def_surftype_target_invalid",
                "surfType map target is not a 2016 token: "
                f"{row['eternal_token']} -> {target}",
            )
        mapping[row["eternal_token"].casefold()] = target
    return mapping, valid


def _translate_joint_group_tokens(
    block: str | None, *, surface_overrides: dict[str, str] | None = None,
) -> tuple[str | None, dict[str, int]]:
    """Conform the surviving joint groups to 2016's TOKEN vocabularies.

    Two positions inside a kept group are fatal on an unknown token, and both
    carry Eternal spellings verbatim from the source md6Def:

    * ``args { surfType <token> }`` and the per-joint ``surfType <token>``
      (resolver 0x147B540) -- rewritten through the derived map, or dropped
      when the target is the parse default (SURFTYPE_FLESH=3, which 2016's
      own writer omits, so dropping is byte-identical to a native round-trip).
    * any other ``args { }`` key (0x147AF90 accepts exactly three) -- an
      Eternal-only key reviewed as inert is dropped; the group keeps its
      remaining args.

    Anything unrecognized fails the build by name rather than shipping a
    declaration the engine will reject wholesale.
    """

    if block is None:
        return None, {}
    mapping, valid = _surftype_tables()
    if surface_overrides:
        mapping = dict(mapping)
        for source, target in surface_overrides.items():
            if source.casefold() not in mapping or target not in valid:
                raise Md6DefBuildError("md6def_surftype_override_invalid", f"unknown surface {source} -> {target}")
            mapping[source.casefold()] = target
    disposition: Counter[str] = Counter()
    unknown_surf: Counter[str] = Counter()
    unknown_args: Counter[str] = Counter()
    output: list[str] = []
    in_args = False
    args_depth = 0
    depth = 0
    for line in block.splitlines(keepends=True):
        stripped = line.strip()
        head = stripped.split()[0] if stripped else ""
        if in_args and depth < args_depth:
            in_args = False
        if head == "surfType":
            parts = stripped.split()
            if len(parts) >= 2:
                token = parts[1].strip('"')
                key = token.casefold()
                if key in mapping:
                    target = mapping[key]
                    if target is None:
                        disposition[f"omit:{token}"] += 1
                        depth += line.count("{") - line.count("}")
                        continue
                    if target != token:
                        disposition[f"{token}->{target}"] += 1
                        line = line.replace(token, target, 1)
                    else:
                        disposition[f"keep:{token}"] += 1
                elif token in valid:
                    disposition[f"keep:{token}"] += 1
                else:
                    unknown_surf[token] += 1
        elif in_args and head and head not in _2016_ARGS_KEYS and head != "}":
            if head in _INERT_ETERNAL_ARGS_KEYS:
                disposition[f"args-omit:{head}"] += 1
                depth += line.count("{") - line.count("}")
                continue
            unknown_args[head] += 1
        if head == "args":
            in_args = True
            args_depth = depth + 1
        output.append(line)
        depth += line.count("{") - line.count("}")
    if unknown_surf or unknown_args:
        details = []
        if unknown_surf:
            details.append(
                "surfType: "
                + ", ".join(f"{n} x{c}" for n, c in sorted(unknown_surf.items()))
            )
        if unknown_args:
            details.append(
                "args keys: "
                + ", ".join(f"{n} x{c}" for n, c in sorted(unknown_args.items()))
            )
        raise Md6DefBuildError(
            "md6def_joint_group_token_unknown",
            "joint-group tokens are neither mapped nor valid in DOOM 2016 -- "
            "one unknown token fails the whole declaration: " + "; ".join(details),
        )
    return "".join(output), dict(sorted(disposition.items()))


def _translate_mesh_kits(
    block: str | None,
) -> tuple[str | None, dict[str, int]]:
    if block is None:
        return None, {}
    occurrences = Counter(
        re.findall(r"\b(?:Body|Highlight)\b", block)
    )
    removed: Counter[str] = Counter()

    def drop(match: re.Match[str]) -> str:
        removed[match.group(1)] += 1
        return ""

    output = _ETERNAL_EMPTY_MESH_KIT_RE.sub(drop, block)
    output = _ETERNAL_BODY_KITS_RE.sub(drop, output)
    if occurrences != removed:
        raise Md6DefBuildError(
            "md6def_meshkit_translation_unsupported",
            (
                "Body or Highlight meshKit appears outside the exact "
                "reviewed empty Eternal group form"
            ),
        )
    # Eternal's destructible surfaces are not gore geometry and must reach
    # 2016 in NO kit slot. The dropped pairs are visible in the output block's
    # recorded metadata; they are deliberately not a separate receipt field,
    # which would change the build schema this seam does not own.
    output, _stripped_breakables = _strip_breakable_mesh_kits(output)
    _validate_mesh_kit_slots(output)
    _validate_no_breakable_mesh_kits(output)
    return output, dict(sorted(removed.items()))


def _strip_breakable_mesh_kits(block: str) -> tuple[str, dict[str, int]]:
    """Drop destructible-family surfaces from every kit slot.

    Returns the rewritten block and ``{slot name: pairs dropped}``.  Each
    slot's declared count is decremented to match, because the count and the
    pairs that follow it must agree.
    """

    headers = list(_MESH_KIT_SLOT_RE.finditer(block))
    if not headers:
        return block, {}
    removed: dict[str, int] = {}
    pieces = [block[: headers[0].start()]]
    for index, header in enumerate(headers):
        end = (
            headers[index + 1].start()
            if index + 1 < len(headers)
            else len(block)
        )
        kept: list[str] = []
        dropped = 0
        for line in block[header.end():end].splitlines(keepends=True):
            pair = _MESH_KIT_PAIR_RE.match(line)
            if pair is not None and (
                _is_breakable_surface(pair.group(1))
                or _is_breakable_surface(pair.group(2))
            ):
                dropped += 1
                continue
            kept.append(line)
        if dropped:
            removed[header.group(1)] = removed.get(header.group(1), 0) + dropped
        pieces.append(
            re.sub(
                r"\d+(?=[ \t]*\{)",
                str(int(header.group(2)) - dropped),
                block[header.start():header.end()],
                count=1,
            )
        )
        pieces.append("".join(kept))
    return "".join(pieces), removed


def _validate_no_breakable_mesh_kits(block: str) -> None:
    """Fail closed on any destructible surface left in a kit slot.

    A breakable in a kit slot is invisible geometry, not a parse error: the
    declaration loads, the pack builds, and the demon simply spawns missing
    its armour.  Only the shipped corpus says it is wrong -- 0 of 676 kit
    pairs across the 103 shipped 2016 md6Defs name one -- so the corpus fact
    is what this gate encodes.
    """

    offenders = sorted(
        {
            surface or group
            for group, surface in _MESH_KIT_PAIR_RE.findall(block)
            if _is_breakable_surface(group) or _is_breakable_surface(surface)
        }
    )
    if offenders:
        raise Md6DefBuildError(
            "md6def_meshkit_breakable_assigned",
            (
                "meshKits assigns Eternal destructible surfaces "
                f"{offenders} to a kit slot -- DOOM 2016 kit-assigns no "
                "breakable in any of its 103 shipped declarations (0 of 676 "
                "kit pairs), and a kit-hidden breakable is armour the demon "
                "never gets back"
            ),
        )


def _mesh_kit_slots(block: str) -> list[tuple[str, int, int]]:
    """Return ``[(slot name, declared count, actual pair count)]`` in order."""

    headers = list(_MESH_KIT_SLOT_RE.finditer(block))
    slots: list[tuple[str, int, int]] = []
    for index, header in enumerate(headers):
        end = (
            headers[index + 1].start()
            if index + 1 < len(headers)
            else len(block)
        )
        body = block[header.end():end]
        slots.append(
            (
                header.group(1),
                int(header.group(2)),
                len(_MESH_KIT_PAIR_RE.findall(body)),
            )
        )
    return slots


def _validate_mesh_kit_slots(block: str) -> None:
    """Fail closed unless the translated block is 2016's exact kit layout.

    The slot ORDINAL is the engine's kit index (``MESH_KIT_GORE = 2``), so a
    missing, extra, or reordered slot silently reassigns which surfaces the
    animator auto-hides.  A declared count that disagrees with the pairs that
    follow it is the same defect class this campaign has now met repeatedly:
    the declaration parses, builds, and ships, and only the rendered demon
    shows that the gore geometry was never gated.
    """

    slots = _mesh_kit_slots(block)
    names = tuple(name for name, _, _ in slots)
    unknown = [name for name in names if name not in _2016_MESH_KIT_SLOTS]
    if unknown:
        raise Md6DefBuildError(
            "md6def_meshkit_slots_invalid",
            (
                "meshKits declares slots DOOM 2016 has no kit index for "
                f"{sorted(set(unknown))} -- 2016 knows exactly "
                f"{list(_2016_MESH_KIT_SLOTS)}"
            ),
        )
    # Order, not just membership: the slot ORDINAL is the engine's kit index
    # (Gore = 2, Melee_Highlight = 4), and all 103 shipped 2016 declarations
    # that carry the block write their slots in this sequence. An empty or
    # partial block is left alone -- only a REORDERING is rejected, because
    # that is the shape that would silently move which surfaces get hidden.
    canonical_rank = {
        name: index for index, name in enumerate(_2016_MESH_KIT_SLOTS)
    }
    ranks = [canonical_rank[name] for name in names]
    if ranks != sorted(ranks):
        raise Md6DefBuildError(
            "md6def_meshkit_slots_invalid",
            (
                "meshKits slots are out of DOOM 2016's canonical order "
                f"{list(_2016_MESH_KIT_SLOTS)} -- the ordinal is the engine "
                f"kit index (Gore = 2, Melee_Highlight = 4); got {list(names)}"
            ),
        )
    mismatched = [
        f"{name} declares {declared} but carries {actual}"
        for name, declared, actual in slots
        if declared != actual
    ]
    if mismatched:
        raise Md6DefBuildError(
            "md6def_meshkit_count_mismatch",
            (
                "meshKits slot count disagrees with its declared pairs: "
                + "; ".join(mismatched)
            ),
        )
