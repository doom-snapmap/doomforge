"""Unit tests for Eternal md6Def null tag parent normalization."""

from __future__ import annotations

from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.md6def import fix_null_tag_parents


def test_fix_null_tag_parents_rewrites_null_and_empty_to_origin():
    src = """{
\tprops {
\t\tprop "_info" {
\t\t\ttag "gui_display" {
\t\t\t\ttrans ( -1.5 0.1 -0.6 )
\t\t\t\trot ( 0 0 0 1 )
\t\t\t\tparent "(null)"
\t\t\t}
\t\t\ttag "fx_hips" {
\t\t\t\ttrans ( 0 0 0 )
\t\t\t\trot ( 0 0 0 1 )
\t\t\t\tparent ""
\t\t\t}
\t\t\ttag "fx_muzzle" {
\t\t\t\ttrans ( 10 0 0 )
\t\t\t\trot ( 0 0 0 1 )
\t\t\t\tparent "barrel_joint"
\t\t\t}
\t\t}
\t}
}"""
    root = parse_text(src)
    props = root.find("props")
    fixed = fix_null_tag_parents(props)
    assert fixed == ["gui_display", "fx_hips"]
    out = write(root)
    assert '(null)' not in out
    assert 'parent ""' not in out
    assert out.count('parent "origin"') == 2
    assert 'parent "barrel_joint"' in out
