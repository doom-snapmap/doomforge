"""mounts.sdk.doom2016.anim.md6compose: two members' copies of an md6Def every demon's kills extend, composed (R-SK1)."""
from __future__ import annotations

from mounts.sdk.doom2016.anim import md6compose as C


def md6(anims: dict, aliases=(), props=(), mesh="meshes/objects/syncentities/syncentity11/assets/mesh/syncentity11.md6mesh"):
    ev = "".join('\t\tanim "%s" {\n%s\t\t}\n' % (clip, "".join(
        '\t\t\tevent "%s" {\n\t\t\t\tframe %d\n\t\t\t\trow 0\n\t\t\t\tlocked 0\n\t\t\t}\n' % (e, f) for e, f in rows))
        for clip, rows in anims.items())
    al = "".join('\t\talias {\n\t\t\tname "%s"\n\t\t\tanim "%s"\n\t\t}\n' % (a, a + ".md6anim") for a in aliases)
    pr = "".join('\t\tprop "%s" {\n\t\t}\n' % p for p in props)
    return ("{\n\tinit {\n\t\tmesh \"%s\"\n\t}\n\tuserProps {\n\t}\n\tjointGroups {\n\t}\n\tevents {\n%s\t}\n"
            "\taliases {\n%s\t}\n\tprops {\n%s\t}\n\teyeInfoCollection 0 {\n\t}\n"
            "\tuserChannelWeightGroupOverride {\n\t\t\"MD6_WEIGHTGROUP_ALL\"\n\t}\n}\n") % (mesh, ev, al, pr)


def test_every_members_kill_clips_aliases_and_props_are_kept():
    first = md6({"k/a/kill_front.md6anim": [("ae_syncEnd", 40)]}, ["k/a/kill_front"], ["blade.md6"])
    later = md6({"k/b/cut_back.md6anim": [("ae_syncEnd", 58), ("ae_animSyncBoundsJointReference", 0)],
                 "k/a/kill_front.md6anim": [("ae_syncEnd", 40)]}, ["k/b/cut_back"], ["blade.md6", "saw.md6"])
    out, why = C.compose(first, later)
    assert why == "" and out is not None
    assert out.count('anim "k/a/kill_front.md6anim" {') == 1 and 'anim "k/b/cut_back.md6anim" {' in out
    assert 'name "k/a/kill_front"' in out and 'name "k/b/cut_back"' in out
    assert out.count('prop "blade.md6"') == 1 and 'prop "saw.md6"' in out
    assert C.compose(out, later) == (out, "")                         # composing again adds nothing
    assert C._top(out) is not None and out.index("ae_animSyncBoundsJointReference") < out.index("aliases {")


def test_a_clip_both_list_with_other_rows_or_another_block_has_no_composition():
    first = md6({"k/a/kill_front.md6anim": [("ae_syncEnd", 40)]})
    assert C.compose(first, md6({"k/a/kill_front.md6anim": [("ae_syncEnd", 41)]}))[0] is None
    other_mesh = md6({"k/b/cut.md6anim": [("ae_syncEnd", 1)]}, mesh="meshes/x.md6mesh")
    out, why = C.compose(first, other_mesh)
    assert out is None and "init" in why
    assert C.compose(first, "{ init { }")[0] is None
    alias_a = md6({}, ["kill_shared"])
    alias_b = alias_a.replace('"kill_shared.md6anim"', '"other/kill_shared.md6anim"')
    out, why = C.compose(alias_a, alias_b)
    assert out is None and "alias" in why and "kill_shared" in why
