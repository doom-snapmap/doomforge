"""ae_registry -- the DOOM 2016 anim-event schema (the conversion gate).

The md6def `events` block fires engine anim-events by name (`ae_sound`,
`ae_startFX`, `ae_leftFoot`, ...). DOOM 2016 registers 639 such `ae_*` events;
DOOM Eternal has a superset -- MORE events AND, for events that exist in both, an
Eternal event may carry EXTRA arguments 2016's registered signature does not
declare. Either mismatch is fatal to the md6def parse: an unknown-named event is
tolerated (the engine skips it), but a KNOWN event whose args do not match its 2016
signature makes the engine throw "Invalid argument for event arg N" and the whole
model fails to load. So the transform must (a) CLASSIFY each event 2016-known vs
Eternal-only, and (b) for a known event, TRIM its body args down to exactly the 2016
signature. This module loads the authoritative 2016 schema (name + ordered arg
types) from the source-of-record dump so both are exact.

Source-of-record [DIRECT]: reference/snaphak_info/dumpevent.txt -- the 639-entry
2016 `ae_*` registry. Each event is `name:` followed by `<argName> = <argType>`
lines; the FIRST arg is always the implicit `idMD6Anim*` (`anim`/`animHandle`) that
the enclosing `anim "<path>" { .. }` block supplies -- it is never a body line, so
the body-arg schema is the arg list AFTER the first.

Legitimate single-player game-modding research (DOOM 2016 SnapMap custom-asset import).
"""
import json
import os
import re
import functools

# Resolve reference/ relative to the dev-repo root (four levels up from this file:
# doomforge/eternal/rules/animation/frame_commands.py -> repo root). Overridable via env for portability.
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", ".."))
DUMPEVENT_DEFAULT = os.path.join(
    _REPO_ROOT, "reference", "snaphak_info", "dumpevent.txt"
)

_AE_RE = re.compile(r"\bae_[A-Za-z0-9_]+")
_HEADER_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*$")
_ARG_RE = re.compile(r"^\s+\S*\s*=\s*(\S+)")

# In the md6def body an arg is rendered as `<token> <value>`. The token is:
#   * the type name itself for PODs/enums (int, bool, float, string, fxCondition_t,
#     aiFireMode_t, animEventBool_t, animPhaseMarker_t, jointKeyframeFlags_t,
#     aiFoci_t, aiAnimDC*_t, idDeclAIVoiceOver::aiVoiceOverCategory_t, ...);
#   * `string` for a joint-name reference (schema type `idJointName&`);
#   * an editor keyword -- NOT the type name -- for a decl-pointer arg (`idFoo*`):
#     idSoundShader*->sound, idDeclDamage*->damage, idDeclAIVoiceOver*->aiVoiceOver,
#     idDeclVoiceOver*->voiceover. (`soundevent` is the Eternal spelling of the
#     idSoundShader* arg; the transform renames it to `sound` before matching.)
# All four cases are DIRECT: every one is corroborated by a md6def event whose
# observed body tokens line up 1:1 with its dumpevent signature (see the campaign's
# md6def-clip-deploy evidence -- the full 46-event-type observed-vs-schema diff).
_DECL_PTR_TOKENS = frozenset({"sound", "soundevent", "damage", "aiVoiceOver", "voiceover", "projectile"})


@functools.lru_cache(maxsize=None)
def load_2016_schema(dumpevent_path=None):
    """Return {event_name: (arg_type, ...)} -- the ordered arg types of every event in
    the 2016 dump, INCLUDING the implicit first `idMD6Anim*` arg. DIRECT/authoritative."""
    path = dumpevent_path or os.environ.get("SNAPHAK_DUMPEVENT") or DUMPEVENT_DEFAULT
    schema = {}
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.rstrip("\n")
            m = _HEADER_RE.match(ln)
            if m:
                cur = m.group(1)
                schema[cur] = []
            elif cur is not None:
                am = _ARG_RE.match(ln)
                if am:
                    schema[cur].append(am.group(1))
                elif ln.strip() == "":
                    cur = None
    if not schema:
        raise RuntimeError("no events parsed from %s" % path)
    return {k: tuple(v) for k, v in schema.items()}


@functools.lru_cache(maxsize=None)
def load_2016_registry(dumpevent_path=None):
    """Return the frozenset of 2016-known `ae_*` event names (the schema headers)."""
    reg = frozenset(k for k in load_2016_schema(dumpevent_path) if k.startswith("ae_"))
    if not reg:
        raise RuntimeError("no ae_* events parsed from schema")
    return reg


def payload_arg_types(event_name, dumpevent_path=None):
    """The ordered arg TYPES that appear as md6def body lines for a 2016 event -- i.e.
    its signature AFTER the implicit first `idMD6Anim*` (anim/animHandle) arg. Returns
    a tuple (possibly empty) for a 2016-known event, or None if the event is
    Eternal-only (absent from the 2016 schema -> the engine skips it; keep it inert)."""
    args = load_2016_schema(dumpevent_path).get(event_name)
    if args is None:
        return None
    return args[1:]  # drop the implicit anim/animHandle idMD6Anim* first arg


def token_matches_type(token, arg_type):
    """Does a md6def body-line token render the given 2016 schema arg type? (See
    _DECL_PTR_TOKENS.) Used to match observed args against the signature IN ORDER, so
    an Eternal-only EXTRA arg (which matches no remaining signature slot) is dropped."""
    if token == arg_type:                        # POD / enum, rendered as its type name
        return True
    if arg_type == "idJointName&" and token == "string":   # joint-name ref -> `string`
        return True
    if arg_type.endswith("*"):                   # a decl-pointer arg (idFoo*)
        if token in _DECL_PTR_TOKENS:            # the observed editor keywords (DIRECT)
            return True
        # generalization backstop (INFERRED): a decl-pointer arg renders as an editor
        # keyword, never a POD/enum token -- so any token that is NOT a POD name, not an
        # `_t` enum, and not a `::`-qualified enum can only be that decl-pointer. This
        # keeps a future demon's unlisted decl keyword from being dropped as a false
        # extra. It never fires for the first ported demon (all its decl tokens are in the allowlist).
        return (token not in ("int", "bool", "float", "string")
                and not token.endswith("_t") and "::" not in token)
    return False


def classify(event_name, dumpevent_path=None):
    """'known' if event_name is in the 2016 registry, else 'eternal_only'."""
    return "known" if event_name in load_2016_registry(dumpevent_path) else "eternal_only"


# The RECOGNIZED Eternal-only frame-command names: AI/FSM commands the Eternal
# sources fire that DOOM 2016 never registered. Under the disposition pass
# (`eternal_only_policy="inert"`) these are recorded in the build receipt and
# never emitted. NOTE ON WHY (corrected 2026-07-30 by the Ghidra vocabulary
# sweep): an unmatched frame-command NAME is reported through the level-4
# engine Warning and is NOT fatal on its own -- the campaign's earlier
# attribution of the first ported demon's parse failure to these names was wrong (the actual
# killer was an unknown `surfType` token, which routes through the LEXER
# warning). Emitting them is still incorrect (they name behavior 2016 cannot
# run) and is still ledgered, but the fail-closed gate below exists for
# hygiene, not to avert a parse error. A source event name in NEITHER
# vocabulary fails the owner build loudly -- never a silent drop.
#
# Derivation (evidence, not hand-belief): the 639-name registry is doubly
# attested: reference/snaphak_info/dumpevent.txt and the Ghidra-extracted
# catalog fixture tests/fixtures/md6/md6_framecommand_catalog_2016.json carry
# IDENTICAL name sets (pinned by tests/test_doomforge_scaffold_event_fidelity).
# First ported demon residue: 5 names / 31 enabled rows; second ported demon: 8 names / 101 rows.
#
# The Eternal side is now COMPLETE, not sampled. The 13 curated names were
# exactly the union of the two demons we happened to own --
# correct, but 7% of the real vocabulary, so demon #3 would have failed the
# build on a name nobody had seen (the per-demon discovery cycle). The table
# is now DERIVED from an archive-wide census of DOOM Eternal (109/109
# .resources archives, 4,703 md6Def entries, 1,065 unique bodies -> 462
# distinct frame-command names, of which 191 are absent from 2016's 639) and
# is loaded from the digest-pinned fixture below. The 13 curated names are a
# verified conflict-free SUBSET. A name in neither vocabulary still fails the
# build loudly by name -- that case is now an Eternal patch, not a new demon.
_ETERNAL_ONLY_FIXTURE = os.path.join(
    _REPO_ROOT,
    "mounts",
    "sdk",
    "schemas",
    "md6",
    "md6def_framecommand_map_eternal_to_2016.json",
)


@functools.lru_cache(maxsize=1)
def _load_eternal_only_frame_commands():
    with open(_ETERNAL_ONLY_FIXTURE, "r", encoding="utf-8") as fh:
        rows = json.load(fh)["rows"]
    return frozenset(
        row["eternal_token"] for row in rows if row["action"] == "inert"
    )


ETERNAL_ONLY_FRAME_COMMANDS = _load_eternal_only_frame_commands()
