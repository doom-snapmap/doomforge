import pytest

from mounts.doom_eternal.eternal.rules.animation.pain import convert_paingraph


EMPTY = """{
    edit = {
        subGraphs = {
            num = 0;
        }
        links = {
            num = 0;
        }
    }
}"""


def test_unbound_interrupt_uses_a_real_web_node_and_only_its_own_reaction():
    node = "stagger/guard"
    text, report = convert_paingraph(EMPTY, "actor", {node}, interrupt_node=node)
    assert text.count('webNode = "actor/stagger/guard"') == 5
    assert text.count('painType = "PAIN_INTERRUPT"') == 1
    assert text.count('painFlags = "PAINFLAG_FORCE_FRONT"') == 5
    assert report["webnodes_missing"] == []
    assert "PAIN_INTERRUPT" not in convert_paingraph(EMPTY, "actor", {node})[0]
    with pytest.raises(ValueError, match="invalid interrupt web node"):
        convert_paingraph(EMPTY, "actor", set(), interrupt_node=node)



def test_inherited_animation_damage_is_remapped_per_actor_and_in_one_pass():
    from mounts.doom_eternal.eternal.rules.animation.inherited import flatten

    base = ("original", """{
        init {
            mesh "main.md6mesh"
        }
        events {
            anim "hit" {
                event "ae_hit" {
                    damage "base"
                    string "base"
                }
            }
        }
    }""")
    child = ("child", """{
        init {
            inherit "original"
        }
    }""")
    counts = {}
    txt = flatten([child, base], damage={"base": "next", "next": "unexpected"}, counts=counts)
    assert 'damage "next"' in txt
    assert 'string "base"' in txt
    assert counts == {"base": 1}
    assert 'damage "base"' in flatten([child, base])
