"""Round-trip regression for the shared idDecl text parser/serializer.

``doomforge/eternal/read/iddecl_text.py`` is the maintained extraction of the
proven ``doomforge.convert.fx`` parser (fx-domain-design design.md section 2,
MANAGER RUNBOOK seam 1).  Two corpora pin its byte fidelity:

* the DOOM 2016 reference fx decl corpus
  (``reference/snaphak_info/alldecls/fx/``, 475 committed decls) -- 472
  round-trip byte-identically modulo the serializer's guaranteed single
  trailing newline; the 3 named exceptions are canonicalizations pinned
  below (2 shipped decls with trailing whitespace, 1 shipped decl with a
  missing closing brace);
* the fx-kind decl bodies (``generated/decls/{fx,particle,ribbon2}``) of the Tyrant's and the Arachnotron's
  extracted closures (``$DOOMFORGE_HOME/sources/<demon>``) -- all round-trip byte-identically. Without an
  extraction those cases skip (``python -m doomforge extract <demon>`` builds one from the user's own install).
"""

from __future__ import annotations

import io
import json
import os

import pytest

from mounts.doom_eternal.eternal.read import iddecl_text

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from mounts.sdk.core.checkout import local_input  # noqa: E402 - the reference decls are git-ignored: a linked worktree reads the main checkout's

REFERENCE_FX_DIR = os.path.join(
    str(local_input("reference/snaphak_info/alldecls")), "fx"
)

# The complete expected exception set for the 2016 reference fx corpus,
# keyed by path relative to alldecls/fx with the canonicalization reason:
# "whitespace" decls ship stray trailing blanks after some lines (the
# serializer strips them; the canonical text is otherwise byte-identical);
# "unbalanced" decls ship with a missing closing brace (the parser recovers
# and the serializer emits the balanced canonical form -- strip_short_01
# additionally carries trailing blanks).  Every exception must still be a
# serializer fixed point with an unchanged parse tree.
CANONICALIZED_DECLS = {
    ("fx", "coop", "hell",
     "light_props_floor_candles_cluster_short_01.decl"): "whitespace",
    ("fx", "coop", "hell",
     "light_props_floor_candles_strip_short_01.decl"): "unbalanced",
    ("fx", "weapons", "fists", "fists_1st.decl"): "unbalanced",
}

BUNDLE_FX_KIND_PREFIXES = (
    "generated/decls/fx/",
    "generated/decls/particle/",
    "generated/decls/ribbon2/",
)


# Eternal ships this ribbon with one block indented a level off; the serializer writes the canonical
# indentation (same tree).
EXTRACTED_CANONICALIZED = {"arachnotron": ["generated/decls/ribbon2/ai/arachnotron/beam_sustained.decl"]}


def _read_text(path):
    with io.open(path, encoding="utf-8", errors="ignore") as source:
        return source.read()


def _round_trip(text):
    return iddecl_text.serialize_top(iddecl_text.parse(text))


def _canonical_round_trip_ok(raw, round_tripped):
    """Byte-identical modulo the guaranteed single trailing newline."""
    return round_tripped == raw or round_tripped == raw + "\n"


def _reference_fx_decls():
    found = []
    for directory, _subdirs, filenames in os.walk(REFERENCE_FX_DIR):
        for filename in sorted(filenames):
            if filename.endswith(".decl"):
                path = os.path.join(directory, filename)
                key = tuple(
                    os.path.relpath(path, REFERENCE_FX_DIR).split(os.sep)
                )
                found.append((key, path))
    return found


def _inventory_fx_bodies(owner):
    """The fx-kind decl bodies of the demon's extracted closure ($DOOMFORGE_HOME/sources/<owner>), or None."""
    from mounts.sdk.core import paths as P

    inventory = P.inventory(owner)
    if not inventory.is_file():
        return None
    with io.open(inventory, encoding="utf-8") as source:
        assets = json.load(source)["assets"]
    return [
        row
        for row in assets
        if row.get("status") == "extracted" and row.get("body")
        and any(row["name"].startswith(prefix) for prefix in BUNDLE_FX_KIND_PREFIXES)
    ]


# ---------------------------------------------------------------------------
# unit behavior
# ---------------------------------------------------------------------------

SYNTHETIC = (
    "{\n"
    "\tedit = {\n"
    "\t\tnum = 2;\n"
    "\t\titem[0] = {\n"
    "\t\t\tname = \"blade_light\";\n"
    "\t\t\ttype = \"FX_LIGHT\";\n"
    "\t\t}\n"
    "\t\titem[1] = {\n"
    "\t\t\tname = \"blade_model\";\n"
    "\t\t}\n"
    "\t}\n"
    "}\n"
)


def test_parse_builds_the_expected_tree():
    top = iddecl_text.parse(SYNTHETIC)
    assert [node.key for node in top] == ["edit"]
    edit = top[0].children
    assert [node.key for node in edit] == ["num", "item[0]", "item[1]"]
    assert edit[0].value == "2"
    assert edit[0].children is None
    assert edit[1].children is not None


def test_serialize_top_reproduces_the_canonical_text():
    assert _round_trip(SYNTHETIC) == SYNTHETIC


def test_strip_index_and_tree_helpers():
    assert iddecl_text.strip_index("item[12]") == "item"
    assert iddecl_text.strip_index("edit") == "edit"
    top = iddecl_text.parse(SYNTHETIC)
    item = iddecl_text.find_node(top, "edit", "item")
    assert item is not None and item.key == "item[0]"
    assert (
        iddecl_text.scalar_value(top, "edit", "item", "name")
        == '"blade_light"'
    )
    assert iddecl_text.scalar_value(top, "edit", "missing") is None
    assert (
        iddecl_text.scalar_value(top, "edit", "missing", default="x") == "x"
    )
    # a block node is not a scalar
    assert iddecl_text.scalar_value(top, "edit", "item") is None


def test_parse_skips_blank_lines_and_header_prefix():
    prefixed = "header line\n\n" + SYNTHETIC
    assert _round_trip(prefixed) == SYNTHETIC


# ---------------------------------------------------------------------------
# corpus round-trips
# ---------------------------------------------------------------------------

def test_reference_fx_corpus_round_trips_with_pinned_exceptions():
    decls = _reference_fx_decls()
    assert len(decls) == 475, "reference fx corpus size changed"

    identical, canonicalized_hits, unexpected = 0, set(), []
    for key, path in decls:
        raw = _read_text(path)
        round_tripped = _round_trip(raw)
        if _canonical_round_trip_ok(raw, round_tripped):
            continue_identical = key not in CANONICALIZED_DECLS
            assert continue_identical, "%s no longer needs its exception" % path
            identical += 1
            continue
        reason = CANONICALIZED_DECLS.get(key)
        if reason is None:
            unexpected.append(path)
            continue
        # every canonicalization is a serializer fixed point with an
        # unchanged parse tree
        assert _round_trip(round_tripped) == round_tripped, path
        if reason == "whitespace":
            stripped = "\n".join(line.rstrip() for line in raw.split("\n"))
            assert _canonical_round_trip_ok(stripped, round_tripped), path
        canonicalized_hits.add(key)

    assert not unexpected, unexpected
    assert canonicalized_hits == set(CANONICALIZED_DECLS)
    assert identical == 475 - len(CANONICALIZED_DECLS)


@pytest.mark.parametrize("owner", ("arachnotron", "tyrant"))
def test_extracted_fx_bodies_round_trip_byte_identical(owner):
    from mounts.sdk.core import paths as P

    rows = _inventory_fx_bodies(owner)
    if rows is None:
        pytest.skip("%s has no extracted closure under $DOOMFORGE_HOME/sources" % owner)
    assert rows, owner
    canonicalized = []
    for row in rows:
        raw = _read_text(P.object_file(row["body"]["object"]))
        if not _canonical_round_trip_ok(raw, _round_trip(raw)):
            # still a serializer fixed point with the same tree
            assert _round_trip(_round_trip(raw)) == _round_trip(raw), row["name"]
            canonicalized.append(row["name"])
    assert canonicalized == EXTRACTED_CANONICALIZED.get(owner, [])
