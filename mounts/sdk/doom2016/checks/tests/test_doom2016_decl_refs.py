"""Every decl a mod's decl names is of the type DOOM 2016's type info gives the field (doomforge.doom2016.checks.decl_refs,
R-RF1). Reads the tracked type info only (reference/idlib_schema.json, classes2016.json); the game's decls are stood in
for by the tables below."""

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.checks import decl_refs as DR
from mounts.sdk.doom2016.decls import typeinfo as TI

SALT = "abcdefgh"
WAVE = ('{\n\tedit = {\n\t\twaveAttacks = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n\t\t\t\tname = "seeker";\n'
        '\t\t\t\tleadEmitter = "mods/abcdefgh/ai/x/wave_lead";\n'
        '\t\t\t\twavefrontDamage = "mods/abcdefgh/damage/ai/x/furrow";\n'
        '\t\t\t\tmainEmitterData = {\n\t\t\t\t\tdensity = 1.5;\n\t\t\t\t\temitterSound = "%s";\n\t\t\t\t}\n'
        '\t\t\t}\n\t\t}\n\t}\n}\n')
SPEAKER = '{\n\tinherit = "speaker_beam";\n\tedit = {\n\t\tsoundShader = "mods/abcdefgh/abcdefgh_play_x_wave";\n\t}\n}\n'
STOCK = {"speaker_beam": {"entityDef"}, "func/fx": {"entityDef"}, "default": {"sound"}}
STOCK_TEXT = {("entityDef", "speaker_beam"): '{\n\tclass = "idSpeaker_Beam";\n\tedit = {\n\t}\n}\n'}


def _decls(emitter_sound: str) -> dict:
    return {("aicomponent_waveblast", "aicomponent/waveblast/x/seeker"): WAVE % emitter_sound,
            ("entitydef", "ai/x/wave_lead"): '{\n\tinherit = "func/fx";\n\tedit = {\n\t}\n}\n',
            ("damage", "damage/ai/x/furrow"): "{\n\tedit = {\n\t}\n}\n",
            ("sound", "abcdefgh_play_x_wave"): '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n',
            ("entitydef", "aicomponent/waveblast/x/seeker_speaker"): SPEAKER}


def _check(decls):
    return DR.check(decls, SALT, lambda n: STOCK.get(n, set()),
                    lambda t, n: parse(STOCK_TEXT[(t, n)]) if (t, n) in STOCK_TEXT else None)


def test_the_type_info_types_a_wave_emitter_sound_as_an_entitydef():
    # VK 0x1431995F8 (R-LB1 section 12): idDeclAIComponent_WaveBlast::waveEmitterData_t.emitterSound
    kind = TI.lookup("idDeclAIComponent_WaveBlast_waveEmitterData_t", "emitterSound")
    assert kind == TI.Kind("ref", decl_class="idDeclEntityDef")
    assert TI.type_of_class("idDeclEntityDef") == "entityDef" and TI.type_of_class("idSoundShader") == "sound"
    assert TI.lookup("idSpeaker_Beam", "soundShader").decl_class == "idSoundShader"     # through idSpeaker


def test_a_sound_decl_named_where_2016_reads_an_entitydef_fails():
    out = _check(_decls("mods/abcdefgh/abcdefgh_play_x_wave"))
    assert [(f["field"], f["fault"], f["found"]) for f in out["findings"]] == \
        [("waveAttacks.item[0].mainEmitterData.emitterSound", "mismatch", ["sound"])]


def test_the_speaker_entitydef_passes_and_its_sound_is_judged_as_a_sound():
    out = _check(_decls("mods/abcdefgh/aicomponent/waveblast/x/seeker_speaker"))
    assert out["findings"] == []
    # the wave's three references, the speaker's sound shader (its class read through its inherit from the game) and
    # three inherits (the lead's, the sound's, the speaker's)
    assert out["references"] == 7


def test_an_inherit_of_another_type_fails():
    decls = _decls("mods/abcdefgh/aicomponent/waveblast/x/seeker_speaker")
    decls[("entitydef", "ai/x/wave_lead")] = '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n'
    out = _check(decls)
    assert [(f["field"], f["fault"], f["found"]) for f in out["findings"]] == [("inherit", "mismatch", ["sound"])]


def test_a_name_no_decl_holds_is_missing():
    decls = _decls("mods/abcdefgh/aicomponent/waveblast/x/seeker_speaker")
    decls[("entitydef", "aicomponent/waveblast/x/seeker_speaker")] = SPEAKER.replace(
        "mods/abcdefgh/abcdefgh_play_x_wave", "stop_x_wave")
    out = _check(decls)
    assert [(f["field"], f["fault"]) for f in out["findings"]] == [("soundShader", "missing")]


def test_a_family_heir_2016_names_in_a_base_field_is_accepted():
    # stock 2016 names weapon decls in idDeclInventory fields (an entity's startingInventory): the family table
    families = DR.StockTypes({"extra": {"idDeclInventory": ["weapon"]}})
    assert families.accepted("idDeclInventory") >= {"inventoryitem", "weapon"}
    assert families.accepted("idDeclEntityDef") == {"entitydef"}
    assert families.accepted("idDecl") is None                    # no list: the reader searches every type


def test_a_structs_bases_are_the_engines_own_record():
    assert TI.chain("idDeclWeapon") == ["idDeclWeapon", "idDeclInventory", "idGameDeclTypeInfo", "idDeclTypeInfo",
                                        "idDecl", "idResource"]
    assert TI.lookup("idDeclWeapon", "itemUse") is not None                 # a weapon reads its inventory base's field
    assert "idTypeInfoGraphNode" in TI.chain("idDeclAIPainNode")
    # a struct nested in a decl class is no heir of it: it reads none of the class's fields
    assert TI.chain("idDeclAF_Body") == ["idDeclAF_Body"]
    assert TI.chain("idPlayer")[:3] == ["idPlayer", "idActor", "idAnimatedEntity"]


PAIN = ('{\n\tedit = {\n\t\tsubGraphs = {\n\t\t\tsubGraph = {\n\t\t\t\tobject = {\n\t\t\t\t\tclassName = "idDeclAIPainSubGraph";\n'
        '\t\t\t\t\tobject = {\n\t\t\t\t\t\tname = "fire";\n\t\t\t\t\t\tpainType = "%s";\n\t\t\t\t\t}\n\t\t\t\t}\n'
        '\t\t\t\tnodes = {\n\t\t\t\t\tnode = {\n\t\t\t\t\t\tobject = {\n\t\t\t\t\t\t\tclassName = "idDeclAIPainNode";\n'
        '\t\t\t\t\t\t\tobject = {\n\t\t\t\t\t\t\t\tname = "moving_fire";\n'
        '\t\t\t\t\t\t\t\tpainFlags = "PAINFLAG_MOVING";\n\t\t\t\t\t\t\t}\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n'
        '\t\t\t}\n\t\t}\n\t}\n}\n')


def test_the_enums_are_2016s_own_by_name():
    pains = TI.enum_with("PAIN_NONE")
    assert pains == TI.enum_members("painType_t")
    assert {"PAIN_STAGGER", "PAIN_STAGGER_VULNERABLE", "PAIN_MAX"} <= pains and "PAIN_FIRE" not in pains
    assert "DAMAGESRC_PLASMA" in TI.enum_with("DAMAGESRC_BULLET")       # a class's nested enum, by its member
    # an enum ends where the game ends it: the constants declared after it are another enum's
    assert "RESTRICT_TRUE" not in TI.enum_members("idDamageParms::damageType_t")
    assert "DT_INVALID" in TI.enum_members("demonType_t") and TI.enum_members("noSuchEnum_t") is None
    assert TI.lookup("idDeclAIPainSubGraph", "painType") == TI.Kind("value", cpp="painType_t")


def test_an_enum_value_2016s_enum_lacks_fails_and_a_member_passes():
    """R-LV9 at a pack map's load: "reading unknown value PAIN_FIRE for enum painType_t"."""
    run = lambda v: DR.check({("aipaingraph", "x"): PAIN % v}, SALT, lambda n: set(), lambda t, n: None)
    out = run("PAIN_FIRE")
    assert [(f["field"], f["fault"], f["found"]) for f in out["findings"]] == \
        [("subGraphs.subGraph.object.object.painType", "enum", ["PAIN_FIRE"])]
    assert run("PAIN_STAGGER")["findings"] == [] and run("PAIN_STAGGER")["enum_values"] >= 1


def test_an_md6def_rows_enum_argument_2016_lacks_fails():
    md6 = ('{\n\tevents {\n\t\tanim "md6/x/perch.md6anim" {\n\t\t\tevent "ae_setContextFlags" {\n\t\t\t\tframe 2\n'
           '\t\t\t\trow 1\n\t\t\t\tlocked 0\n\t\t\t\taiContextFlags_t %s\n\t\t\t}\n\t\t}\n\t}\n}\n')
    run = lambda v: DR.check({("md6def", "x.md6"): md6 % v}, SALT, lambda n: set(), lambda t, n: None)
    assert [(f["field"], f["found"]) for f in run("AICONTEXT_HANGOUT")["findings"]] == \
        [("perch.md6anim:ae_setContextFlags", ["AICONTEXT_HANGOUT"])]
    assert run("AICONTEXT_FLYING")["findings"] == []
    assert "KICK_ONLY_POSITIVE" in TI.enum_words()            # a doubly scoped enum's value
