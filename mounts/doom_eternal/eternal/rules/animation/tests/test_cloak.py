import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import decltree as md
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.rules.animation.cloak import bind_events, entry_commands, switches


def action(index, key, value="", enabled="true"):
    return f"""
        item[{index}] = {{
            enabled = {enabled};
            type = "FX_RENDERPARM";
            startCondition = {{ num = 1; item[0] = "{key}"; }}
            renderParmParms = {{
                declRenderParm = "instancespectre";
                parmType = "FX_PARM_VEC4";
                {value}
            }}
        }}
    """


def test_only_enabled_binary_switched_effects_control_the_material():
    def detect(*rows):
        return switches(parse("{edit={editEvents={" + "".join(rows) + "}}}"))

    reveal = 'vec4 = { x = 0; y = 2; z = 2; w = 0; }'
    on = action(0, "on")
    assert detect(on, action(1, "off", reveal), action(2, "on", reveal, "false"),
                  action(3, "FX_NONE")) == {"on": True, "off": False}
    with pytest.raises(ValueError, match="ambiguous"):
        detect(on, action(1, "on", reveal))
    with pytest.raises(ValueError, match="unsupported"):
        detect(action(0, "off", "vec4 = {x = 0.5;}"))


def test_switches_follow_converted_and_conditional_frames_without_duplicate_disabled_events():
    model = md.parse_text("""events {
        anim "attack" {
            event "ae_startFX" {
                frame 3
                row 1
                fxCondition_t show
            }
            event "ae_startFXWithAutoStop" {
                frame 18
                row 3
                fxCondition_t hide
            }
            event "ae_startFX" {
                frame 22
                disabled 1
                fxCondition_t show
            }
        }
    }""")
    source = """events {
        anim "test/stagger/front" {
            event "ae_startFX_CheckPainReaction" {
                frame 5.6
                painType_t PAIN_STAGGER_VULNERABLE
                fxCondition_t show
            }
            event "ae_startFX_CheckPainReaction" {
                frame 8
                flags ANIM_EVENT_FLAG_DISABLED
                fxCondition_t hide
            }
        }
    }"""
    names = NameMap("abc123de")
    surfaces = {"shell": ("outer", "refract"), "arm$3": ("hand", "clear")}
    switches = {"show": False, "hide": True}
    assert bind_events(model, source, names, switches, surfaces) == {"show": 2, "hide": 1}
    events = md.parse_text(md.write(model)).find("events")
    rows = [(a.name, e.value("frame"), e.find("string").name, e.find("material").name)
            for a in events.all("anim") for e in a.all("event") if e.name == "ae_setMaterial"]
    assert rows == [("attack", "3", "shell", "outer"), ("attack", "3", "arm$3", "hand"),
                    ("attack", "18", "shell", "refract"), ("attack", "18", "arm$3", "clear"),
                    ("mods/abc123de/test/stagger/front", "6", "shell", "outer"),
                    ("mods/abc123de/test/stagger/front", "6", "arm$3", "hand")]
    with pytest.raises(ValueError, match="unknown conditional"):
        bind_events(model, source.replace("/stagger/", "/idle/"), names, switches, surfaces)


def test_only_the_selected_combat_idle_and_death_entry_restore_materials():
    web = md.parse_text("""subWebs {
        subWeb "death" {
            node "death" { blendTrees { tree { anims { alias { name "die" } } } } }
            node "despawn" { blendTrees { tree { anims { alias { name "exit" } } } } }
        }
        subWeb "hands_combat" {
            node "idle" { blendTrees { tree { anims { alias { name "ready" } } } } }
        }
    }""")
    graph = parse("""{edit={links={num=1;item[0]={object={
        endNode="idle";
        transitionType={className="OC_AttackIdle";object={
            onTakenSnippets={num=1;item[0]={className="idAISnippet_Shared_FXConditions";
                object={startConditions={num=1;item[0]="cloak";}}
            }}
        }}
    }}}}}""")
    starts = {"cloak": True, "FX_START_DEATH_1": False}
    assert entry_commands(web, [], starts) == {"die": "FX_START_DEATH_1"}
    assert entry_commands(web, [graph], starts) == {"die": "FX_START_DEATH_1", "ready": "cloak"}
