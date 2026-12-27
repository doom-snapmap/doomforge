"""A demon's threat entries come from its own damage-state graph (chassis.threat), the Toybox size rule
(chassis.size), the key gate's named levels (keys2016.canon) and the surface slot rule (board.slots). No game input."""

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.decls import keys2016
from mounts.doom_eternal.eternal.rules.board import slots
from mounts.doom_eternal.eternal.rules.chassis import size, threat

GRAPH = """
{
	edit = {
		subGraphs = {
			num = 1;
			item[0] = {
				object = {
					nodes = {
						num = 4;
						item[0] = { object = { name = "rest"; } }
						item[1] = { object = { name = "falter"; actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_FALTER"; } } } minReEnterSeconds = { value = 7; } } }
						item[2] = { object = { name = "push"; actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_PUSHBACK"; } } } minReEnterSeconds = { value = 8; } } }
						item[3] = { object = { name = "twitch"; actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain"; object = { reaction = "PAIN_TWITCH_HEAVY"; } } } } }
					}
				}
			}
		}
		links = {
			num = 4;
			item[0] = { object = { name = "rest_To_twitch"; startNode = "rest"; endNode = "twitch"; conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1; item[0] = { excludeDamageCollections = { num = 1; item[0] = "mod_x"; } bucketType = "PAIN_TWITCH_HEAVY"; totalDamageNeeded = 150; } } } } } } }
			item[1] = { object = { name = "rest_To_falter"; startNode = "rest"; endNode = "falter"; conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 3; item[0] = { damageCollections = { num = 1; item[0] = "mod_chaingun_turret"; } bucketType = "PAIN_FALTER"; totalDamageNeeded = 500; overrideMinReEnterSeconds = { value = 3.5; } } item[1] = { damageCollections = { num = 2; item[0] = "weapon_heavycannon"; item[1] = "weapon_shotgun"; } bucketType = "PAIN_FALTER"; totalDamageNeeded = 1000; } item[2] = { damageCollections = { num = 1; item[0] = "player_hammer"; } bucketType = "PAIN_FALTER"; } } } } } } }
			item[2] = { object = { name = "rest_To_push"; startNode = "rest"; endNode = "push"; conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1; item[0] = { damageCollections = { num = 2; item[0] = "weapon_gausscannon"; item[1] = "weapon_rocketlauncher"; } bucketType = "PAIN_PUSHBACK"; totalDamageNeeded = 775; } } } } } } }
			item[3] = { object = { name = "push_To_falter"; startNode = "push"; endNode = "falter"; conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = { entries = { num = 1; item[0] = { bucketType = "PAIN_FALTER"; totalDamageNeeded = 1; } } } } } } }
		}
	}
}
"""


def test_threat_entries_are_each_graphs_own():
    """The threat rule (R-SP1's, doomforge.eternal.rules.chassis.threat) reads a demon's rows from its own graph: a
    graph with other numbers gives other rows, in Eternal's search order, and nothing of another demon's."""
    got = threat.entries(parse(GRAPH))
    row = lambda e: (e.link, e.reaction, e.need, e.reenter_s, e.collections)     # noqa: E731
    assert [row(e) for e in got] == [
        ("rest_To_twitch", "PAIN_TWITCH_HEAVY", 150.0, None, ()),
        ("rest_To_falter", "PAIN_FALTER", 500.0, 3.5, ("mod_chaingun_turret",)),
        ("rest_To_falter", "PAIN_FALTER", 1000.0, 7.0, ("weapon_heavycannon", "weapon_shotgun")),
        ("rest_To_falter", "PAIN_FALTER", None, 7.0, ("player_hammer",)),
        ("rest_To_push", "PAIN_PUSHBACK", 775.0, 8.0, ("weapon_gausscannon", "weapon_rocketlauncher")),
    ]                                                   # the link that does not leave the rest node is not read
    assert [e.any_damage for e in got] == [True, False, False, False, False]
    assert got[0].excluded_collections == ("mod_x",)


def test_a_graph_without_entries_gives_none():
    assert threat.entries(parse("{ edit = { } }")) == []


def test_toybox_size_rule():
    decls = {"ai/x": '{\n\tinherit = "ai/base";\n\tedit = { }\n}',
             "ai/base": "{\n\tedit = {\n\t\tclipModelInfo = {\n\t\t\tsize = {\n\t\t\t\tx = 1.5;\n\t\t\t\ty = 1.5;\n\t\t\t\tz = 2;\n\t\t\t}\n\t\t}\n\t}\n}"}
    assert size.entity_size({"size": [185, 185, 256]}, decls.get, "ai/x") == ([185, 185, 256], {"from": "recipe"})
    got, how = size.entity_size({}, decls.get, "ai/x")
    assert got == [79, 79, 105] and how["from"] == "entitydef/ai/base clipModelInfo.size"       # 52.4934 units per metre
    assert size.entity_size({}, decls.get, "ai/none") == (size.DEFAULT, {"from": "default"})


def test_key_gate_named_levels():
    assert keys2016.canon("fkGraph", "edit.subGraphs.subGraph.links.spine_part01_md.link.endNode") == \
        "edit.subGraphs.subGraph.links.<name>.link.endNode"
    assert keys2016.canon("fx", "edit.links.a.b") == "edit.links.a.b"
    assert {"fkGraph", "trackingParms", "aiTurnParms", "impactSounds"} <= set(keys2016.TYPES)


class _Material:
    def __init__(self, layer0, parms):
        self._layer0, self._parms = layer0, parms

    def images(self):
        return self._layer0

    def parm_image(self, parm):
        return self._parms.get(parm), None


def test_surface_slots_by_template_parm_names():
    lit = _Material({"albedo": "a.tga", "normal": "n.tga"}, {})
    eye = _Material({}, {"eyealbedomap": "eye.tga", "eyeouterlayersmoothnessmap": "eye_g.tga", "eyeemissivemap": "eye_e.tga"})
    glow = _Material({}, {"surfaceemissivemask": "glow.tga"})
    assert slots.slot_image(lit, "albedo") == "a.tga" and slots.slot_image(lit, "specular") is None
    assert slots.slot_image(eye, "albedo") == "eye.tga" and slots.slot_image(eye, "smoothness") == "eye_g.tga"
    assert slots.slot_image(eye, "bloommaskmap") == "eye_e.tga"
    assert slots.slot_image(glow, "albedo") is None and slots.slot_image(glow, "bloommaskmap") == "glow.tga"
    assert set(slots.ABSENT) == set(slots.SLOT_PARMS)
