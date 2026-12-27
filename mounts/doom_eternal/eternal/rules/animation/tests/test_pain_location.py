from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.pain_location import location_alias, model_groups, web_tags


WEB = """{
subWebs { subWeb "react" { node "hit" { blendTrees { tree {
    blendEq "anim[ painIndex ] * falterRate"
    tagGroup "location" {
        tag "gut"
        tag "chest"
    }
    anims {
        alias { name "belly_clip"
                tags gut }
        alias { name "chest_clip"
                tags chest }
    }
} } } } }
}"""

MODEL = """jointGroups {
damageGroup "gut" { hip }
painGroup "gut" = damageGroup "gut"
twitchGroup "gut" = damageGroup "gut"
otherGroup "linked" = painGroup "gut"
painGroup "chest" { sternum }
}"""


def test_distinct_source_gut_uses_a_free_pain_label_and_keeps_both_clips():
    alias = location_alias([MODEL + '\n// eternal_pain_gut'], WEB, {"gut": {"gut"}, "chest": {"chest"}})
    assert alias == "eternal_pain_gut_"
    groups = parse_text(MODEL).find("jointGroups")
    model_groups(groups, alias)
    assert groups.find("painGroup", alias).head[3:] == ["damageGroup", '"gut"']
    assert groups.find("twitchGroup", "gut").head[3:] == ["damageGroup", '"gut"']
    assert groups.find("otherGroup", "linked").head[-1] == '"eternal_pain_gut_"'
    assert groups.find("painGroup", "chest").children[0].key == "sternum"
    tree = parse_text(WEB).find("subWebs").find("subWeb").find("node").find("blendTrees").find("tree")
    web_tags(tree, alias)
    assert [t.name for t in tree.find("tagGroup").all("tag")] == [alias, "chest"]
    assert [(a.value("name"), a.value("tags")) for a in tree.find("anims").all("alias")] == [
        ('"belly_clip"', alias + " not_injured"), ('"chest_clip"', "chest not_injured")]
    assert tree.find("tagGroup", "injuredState").find("tag", "not_injured")


def test_gut_mapping_to_chest_and_unrelated_trees_keep_native_names():
    assert location_alias([MODEL], WEB, {"gut": {"chest"}}) is None
    assert location_alias([MODEL], WEB, {"gut": {"gut", "chest"}}) is None
    death = WEB.replace("painIndex", "deathIndex")
    assert location_alias([MODEL], death, {"gut": {"gut"}}) is None
    tree = parse_text(death).find("subWebs").find("subWeb").find("node").find("blendTrees").find("tree")
    before = write(tree)
    web_tags(tree, "eternal_pain_gut")
    assert write(tree) == before


def test_unindexed_heavy_recoil_inherits_locations_before_rate_conversion():
    from mounts.doom_eternal.eternal.rules.animation.pain_location import share_falter_locations

    web = parse_text(WEB.replace('"react"', '"falter"')).find("subWebs")
    single = parse_text('''{
        subWeb "falter_heavy" { node "hit" { blendTrees { tree {
            blendEq "anim0 * falterRate"
            anims { alias { name "push" } }
        } } } }
    }''').find("subWeb")
    web.children.append(single)
    share_falter_locations(web)
    share_falter_locations(web)
    tree = single.find("node").find("blendTrees").find("tree")
    web_tags(tree, None)
    assert tree.value("blendEq") == '"anim[ painIndex ] * falterRate"'
    assert [a.value("tags") for a in tree.find("anims").all("alias")] == [
        "gut not_injured", "chest not_injured"]


def test_companion_damage_groups_cover_child_joints_without_owner_aliases():
    from mounts.doom_eternal.eternal.rules.animation.pain_location import bind_damage_locations

    model = '{ jointGroups { damageGroup "head" { skull } } }'
    joints = [("origin", -1), ("skull", 0), ("ear", 1)]
    out = bind_damage_locations(model, joints, {})
    groups = parse_text(out).find("jointGroups")
    assert groups.find("damageGroup", "head").find("ear")
    for kind in ("painGroup", "twitchGroup", "deathGroup"):
        assert groups.find(kind, "head").head[3:] == ["damageGroup", '"head"']
    assert bind_damage_locations(out, joints, {}) == out
