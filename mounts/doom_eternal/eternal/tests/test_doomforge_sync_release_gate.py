"""The gate follows the selected actor's controller and each cast's model and animation set."""
import pytest

from mounts.doom_eternal.eternal import treatment
from mounts.doom_eternal.eternal.rules.sync.observer import PLAYER_GAME


def cast(member, first=87, observer=39, observer_end=41):
    prefix = "mods/abcdefgh/"
    ref = "sync/" + member
    actor = "ai/" + member
    model = ref + ".md6"
    carrier = member + "_player.md6"
    def md6(clips):
        rows = [f'anim "{clip}" {{\n event "{command}" {{\n frame {frame}\n }}\n }}' for clip,command,frame in clips]
        return "{\nevents {\n" + "\n".join(rows) + "\n}\n}"
    def tree(i,clip):
        return f'tree {{\n modelIndex {i}\n anims {{\n alias {{\n name "{clip}"\n }}\n }}\n }}'
    infos = [(prefix+model,"main_clock"),("player/tp_body.md6",""),(prefix+model,"watch_clock"),(PLAYER_GAME,"watch_body")]
    clips = ["first_clock","first_player","other_clock","other_player"]
    web = "{\n props {\n modelInfos {\n" + "\n".join(f'"{m}" "{s}"' for m,s in infos) + "\n}\n}\n"
    web += 'subWebs {\nsubWeb "kill" {\nnode "same" {\nblendTrees {\n'
    web += "\n".join(tree(i,clip) for i,clip in enumerate(clips)) + "\n}\n}\n}\n}\n}"
    own = '{ edit = { aiConstants = { syncMelee = { syncMeleeEntityDefs = { num = 1; item[0] = "'+prefix+ref+'"; } } } } }'
    control = '{ edit = { animWeb = "'+prefix+ref+'"; renderModelInfo = { model = "'+prefix+model+'"; }'
    control += ' syncEntityAnimSetName = "main_clock"; thirdPersonSyncEntityAnimSetName = "watch_clock";'
    control += ' participants = { num = 1; item[0] = { entityDef = "player"; } }'
    control += ' thirdPersonParticipants = { num = 1; item[0] = { entityDef = "player/mp"; animSetName = "watch_body"; } } } }'
    ends = [(clips[0],"ae_syncEnd",88)]
    if observer_end is not None:
        ends.append((clips[2],"ae_syncEnd",observer_end))
    return {("entitydef",actor):own, ("entitydef",ref):control, ("animweb",ref):web,
            ("md6def",model):md6(ends), ("md6def",carrier):md6([(clips[1],"ae_releasePlayerFromSync",first)]),
            ("md6def",PLAYER_GAME):md6([] if observer is None else [(clips[3],"ae_releasePlayerFromSync",observer)])}


def check(decls, member):
    rows = []
    sync = {"carrier": "mods/abcdefgh/"+member+"_player.md6", "sync_entity": "mods/abcdefgh/sync/" + member,
            "kills": [{"node": "kill/same", "player_release_frame":87}]}
    treatment.sync_release(rows, decls, "mods/abcdefgh/ai/"+member, sync)
    return rows[0]


@pytest.mark.parametrize("first,observer,expected", [(87, 39, None), (88, 39, "participants kill/same release 88 end 88"),
                                                      (87, 41, "thirdPersonParticipants kill/same release 41 end 41")])
def test_each_release_precedes_its_own_conductors_end(first, observer, expected):
    row = check(cast("one",first,observer),"one")
    assert row["ok"] == (expected is None)
    assert (expected or "2 sync performances") in row["detail"]


def test_an_observer_needs_its_own_end_even_if_its_player_has_no_release():
    assert check(cast("one",observer=None),"one")["ok"]
    bad = check(cast("one",observer=None,observer_end=None),"one")
    assert not bad["ok"] and "thirdPersonParticipants kill/same: no conductor end" in bad["detail"]


def test_the_authored_release_must_be_present_on_the_owning_player():
    decls = cast("one")
    decls["md6def", "one_player.md6"] = decls["md6def", "one_player.md6"].replace("ae_releasePlayerFromSync", "ae_notify")
    row = check(decls, "one")
    assert not row["ok"] and "expected player release missing" in row["detail"]


def test_two_members_with_the_same_node_and_clip_names_use_their_own_controller_and_carrier():
    decls = cast("good") | cast("broken",first=101)
    decls["md6def","unrelated"] = decls["md6def","broken_player.md6"]
    assert check(decls, "good")["ok"]
    row = check(decls, "broken")
    assert not row["ok"] and "sync/broken participants kill/same release 101 end 88" in row["detail"]


def test_follows_inherited_owner_and_cast_through_their_full_names():
    decls = cast("one") | cast("unrelated", first=110)
    decls["entitydef", "base/owner"] = decls["entitydef", "ai/one"].replace(
        'num = 1;', 'num = 2; item[1] = "mods/abcdefgh/sync/unrelated";')
    decls["entitydef", "base/cast"] = decls["entitydef", "sync/one"]
    decls["entitydef", "ai/one"] = '{ inherit = "mods/abcdefgh/base/owner"; }'
    decls["entitydef", "sync/one"] = '{ inherit = "mods/abcdefgh/base/cast"; }'
    row = check(decls, "one")
    assert row["ok"] and "2 sync performances" in row["detail"]
    for parent in ("base/owner", "mods/othermod/base/owner"):
        child = '{ inherit = "' + parent + '"; }'
        assert not check(decls | {("entitydef", "ai/one"): child}, "one")["ok"]


def test_child_controller_and_cast_lists_override_parent_members_by_index_and_size():
    decls = cast("one")
    decls["entitydef", "base/owner"] = decls["entitydef", "ai/one"].replace("sync/one", "sync/wrong")
    decls["entitydef", "base/cast"] = decls["entitydef", "sync/one"].replace('entityDef = "player"', 'entityDef = "other"')
    owner = '''{ inherit = "mods/abcdefgh/base/owner"; edit = { aiConstants = { syncMelee = {
        syncMeleeEntityDefs = { num = 1; item[0] = "mods/abcdefgh/sync/one"; } } } } }'''
    ctrl = '''{ inherit = "mods/abcdefgh/base/cast"; edit = { participants = {
        num = 1; item[0] = { entityDef = "player"; } } } }'''
    decls.update({("entitydef", "ai/one"): owner, ("entitydef", "sync/one"): ctrl})
    assert check(decls, "one")["ok"]
    for name, child, reason in (("ai/one", owner, "does not select"), ("sync/one", ctrl, "expected player release missing")):
        bad = check(decls | {("entitydef", name): child.replace("num = 1", "num = 0")}, "one")
        assert not bad["ok"] and reason in bad["detail"]


def test_a_nonplayable_web_node_cannot_supply_or_fail_the_expected_performance():
    decls = cast("one")
    key = "animweb", "sync/one"
    text = decls[key]
    node = text[text.index('node "same"'):].rsplit("}", 3)[0].rstrip()
    earlier = node.replace('node "same"', 'node "unused"').replace('name "first_clock"', 'name "wrong"')
    decls[key] = text.replace(node, earlier + "\n" + node)
    assert check(decls, "one")["ok"]
    decls[key] = decls[key].replace('node "same"', 'node "elsewhere"')
    bad = check(decls, "one")
    assert not bad["ok"] and "expected player release missing" in bad["detail"]
