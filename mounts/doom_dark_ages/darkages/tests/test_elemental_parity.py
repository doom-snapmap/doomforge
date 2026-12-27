"""Unit tests for reactions, threat table parity, team targeting, and Cosmic Lost Soul package."""

from mounts.sdk.core import package
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages import reactions, sync_host
from mounts.sdk.doom2016.anim.decltree import parse_text


def test_twitch_aliases_missing_md6_twitch_groups_and_cleans_source_info():
    source = parse("""
    {
        edit = {
            info = {
                blendOutMilliseconds = 0;
            }
            defaultPains = {
                num = 1;
                item[0] = {
                    damageDirectionGroups = {
                        num = 1;
                        item[0] = {
                            damageDir = "DAMAGEDIR_FRONT";
                            jointGroups = {
                                num = 2;
                                item[0] = {
                                    jointGroupName = "spine";
                                    aliasName = "pain/twitch/additive/back";
                                }
                                item[1] = {
                                    jointGroupName = "left_upper_arm";
                                    aliasName = "pain/twitch/additive/leftarm";
                                    info = {
                                        maxAlpha = 0.7;
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    """).get("edit")
    aliases = {"pain/twitch/additive/back", "pain/twitch/additive/leftarm"}
    root, report = reactions._twitch(source, aliases, None, twitch_groups=("back", "left_upper_arm"))
    groups = root.find("edit", "defaultPains", "item[0]", "damageDirectionGroups", "item[0]", "jointGroups")
    rows = {unquote(r.scalar("jointGroupName")): r for r in reactions.array(groups)}
    assert "back" in rows
    assert unquote(rows["back"].scalar("aliasName")) == "pain/twitch/additive/back"
    assert rows["left_upper_arm"].get("info") is None
    assert rows["back"].scalar("blendInMs") == "50" and rows["back"].scalar("blendOutMs") == "100"
    assert report["native_joint_rows"] == 3


def test_pain_cycles_accept_hands_combat_idle_without_idle_cycle_flag():
    web = parse_text("""
    {
        subWebs {
            subWeb "electrocute" {
                node "into" {
                    props { }
                    edges {
                        edge {
                            toState "stun_loop"
                        }
                    }
                }
                node "stun_loop" {
                    props { }
                    edges {
                        edge {
                            toState "to_idle"
                        }
                    }
                }
                node "to_idle" {
                    props { }
                    edges {
                        edge {
                            toState "idle"
                            toSubWeb "hands_combat"
                        }
                    }
                }
            }
            subWeb "hands_combat" {
                node "idle" {
                    props {
                        customFlags AW_CF_USE_MULTIPLE_INTERRUPT
                    }
                    edges { }
                }
            }
        }
    }
    """)
    nodes = {f"{sw.name}/{n.name}": n for sw in web.find("subWebs").all("subWeb") for n in sw.all("node")}
    sel = parse("""
    {
        destCycleAnim = "animweb/test/electrocute/stun_loop";
        anims = {
            num = 1;
            item[0] = { webNode = "animweb/test/electrocute/into"; }
        }
    }
    """)
    cycles = reactions._pain_cycles([sel], "animweb/test", nodes)
    assert len(cycles) == 1
    assert cycles[0]["exit"] == "electrocute/to_idle"
    assert cycles[0]["release_destinations"] == ["hands_combat/idle"]


def test_threat_tables_strip_pain_death_and_remap_stun(tmp_path):
    table = parse("""
    {
        edit = {
            defaultMapping = {
                table = {
                    reactions = {
                        num = 2;
                        item[0] = { totalDamageNeeded = 600; reaction = "PAIN_FALTER"; }
                        item[1] = { totalDamageNeeded = 150; reaction = "PAIN_TWITCH_HEAVY"; }
                    }
                }
            }
            mappings = {
                num = 2;
                item[0] = {
                    damageDecl = "damage/siege";
                    table = { reactions = { num = 1; item[0] = { totalDamageNeeded = 1; reaction = "PAIN_DEATH"; } } }
                }
                item[1] = {
                    damageDecl = "damage/stun";
                    table = { reactions = { num = 1; item[0] = { reaction = "PAIN_STUN"; } } }
                }
            }
        }
    }
    """)
    config = parse('{ num = 1; item[0] = { decl = "threat/test"; } }')

    class FakeStock:
        def merged(self, name):
            assert name == "aithreatmanagement/threat/test"
            return table.copy()

    out_cfg, max_needed = sync_host._threat_tables(
        FakeStock(), config, set(), tmp_path, remaps={"PAIN_STUN": "PAIN_STUN_LOOP"}
    )
    assert max_needed == 600.0
    written = parse((tmp_path / "decls/aithreatmanagement/threat/test.decl").read_text(encoding="utf-8"))
    assert unquote(out_cfg.scalar("item[0]", "decl")) == "decls/aithreatmanagement/threat/test"
    siege = written.find("edit", "mappings", "item[0]", "table", "reactions")
    assert siege.scalar("num") == "0"
    stun = written.find("edit", "mappings", "item[1]", "table", "reactions", "item[0]")
    assert unquote(stun.scalar("reaction")) == "PAIN_STUN_LOOP"


def test_cosmic_lost_soul_package_loads():
    pkg = package.load("cosmic-lost-soul")
    assert pkg.id == "cosmic-lost-soul"
    assert pkg.source["entity"] == "ai/fodder/lostsoul_pain"
    assert pkg.facet("combat").provider == "native"


def test_rle_splits_contiguous_joint_runs_at_127():
    import pytest
    from mounts.sdk.doom2016.anim import anim_frames, anim_tracks

    joints = list(range(200))
    encoded = anim_tracks._rle(joints)
    assert encoded == bytes([200, 127, 0, 73, 127])
    assert anim_frames.parse_rle(encoded, 0) == joints
    with pytest.raises(Exception):
        anim_frames.parse_rle(bytes([200, 200, 0]), 0)


def test_apply_clip_model_writes_offset_and_flag_only_when_shifted():
    from types import SimpleNamespace
    from mounts.sdk.core.decl.decltext import Node
    from mounts.doom_dark_ages.darkages import chassis

    flying = SimpleNamespace(clip_size=(126.0, 126.0, 176.4), clip_offset=(0.0, 0.0, -73.5))
    edit = Node("edit", children=[])
    chassis.apply_clip_model(edit, flying)
    assert edit.scalar("clipModelInfo", "offset", "z") == "-73.5"
    assert edit.scalar("clipModelInfo", "ignoreUnfixCollisionOffsetBug") == "true"

    grounded = SimpleNamespace(clip_size=(112.0, 112.0, 199.0), clip_offset=(0.0, 0.0, 0.0))
    edit2 = Node("edit", children=[])
    chassis.apply_clip_model(edit2, grounded)
    assert edit2.find("clipModelInfo", "offset") is None
    assert edit2.scalar("clipModelInfo", "ignoreUnfixCollisionOffsetBug") is None
