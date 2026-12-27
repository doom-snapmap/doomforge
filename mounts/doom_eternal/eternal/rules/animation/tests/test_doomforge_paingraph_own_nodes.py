"""A stagger subgraph that only hands on to another gets that subgraph's nodes (pain.own_nodes)."""
from mounts.doom_eternal.eternal.rules.animation import pain

GRAPH = """
{
	edit = {
		subGraphs = {
			num = 2;
			item[0] = {
				object = {
					name = "stagger_vulnerable";
					painType = "PAIN_STAGGER_VULNERABLE";
					nodes = {
						num = 1;
						item[0] = {
							object = {
								name = "proxy_sv";
								subgraphProxy = true;
							}
						}
					}
				}
			}
			item[1] = {
				object = {
					name = "stagger";
					painType = "PAIN_STAGGER";
					nodes = {
						num = 3;
						item[0] = {
							object = {
								name = "moving_s";
							}
						}
						item[1] = {
							object = {
								name = "stationary_s";
								anims = {
									num = 1;
									item[0] = {
										webNode = "stagger/front_into";
									}
								}
							}
						}
						item[2] = {
							object = {
								name = "proxy_s";
								subgraphProxy = true;
							}
						}
					}
				}
			}
		}
		links = {
			num = 3;
			item[0] = {
				object = {
					name = "proxy_sv_To_proxy_s";
					startNode = "proxy_sv";
					endNode = "proxy_s";
				}
			}
			item[1] = {
				object = {
					name = "proxy_s_To_moving_s";
					startNode = "proxy_s";
					endNode = "moving_s";
				}
			}
			item[2] = {
				object = {
					name = "moving_s_To_stationary_s";
					startNode = "moving_s";
					endNode = "stationary_s";
				}
			}
		}
	}
}
"""


def _subgraph(text: str, name: str) -> str:
    i = text.index('name = "%s";' % name)
    j = text.find("subGraph = {", i)
    return text[i:j if j > 0 else len(text)]


def test_a_proxy_only_stagger_subgraph_gets_the_nodes_it_hands_on_to():
    out, rep = pain.convert_paingraph(GRAPH, "mods/x/web", {"stagger/front_into"})
    assert rep["own_nodes"] == [{"subgraph": "stagger_vulnerable", "from": "stagger", "nodes": 2, "links": 2}]
    sv = _subgraph(out, "stagger_vulnerable")
    for node in ("proxy_sv", "moving_s_stagger_vulnerable", "stationary_s_stagger_vulnerable"):
        assert 'name = "%s";' % node in sv
    assert "mods/x/web/stagger/front_into" in sv                   # the clip rows came with the node
    assert 'endNode = "proxy_s"' not in sv                         # it no longer leaves for the other subgraph
    assert 'startNode = "proxy_sv"' in sv and 'endNode = "moving_s_stagger_vulnerable"' in sv
    assert 'startNode = "moving_s_stagger_vulnerable"' in sv and 'endNode = "stationary_s_stagger_vulnerable"' in sv
    s = _subgraph(out, "stagger")                                   # the other subgraph is as it was
    assert 'name = "moving_s";' in s and 'startNode = "proxy_s"' in s and "stagger_vulnerable" not in s


def test_a_subgraph_with_clips_of_its_own_is_left_alone():
    marker = 'name = "proxy_sv";'
    at = GRAPH.index(marker) + len(marker)
    own = GRAPH[:at] + GRAPH[at:].replace("subgraphProxy = true;", "subgraphProxy = false;", 1)
    out, rep = pain.convert_paingraph(own, "mods/x/web", {"stagger/front_into"})
    assert rep["own_nodes"] == []
    assert 'endNode = "proxy_s"' in _subgraph(out, "stagger_vulnerable")


def test_a_subgraph_of_a_pain_type_2016_lacks_is_not_carried_with_its_nodes_and_links():
    """R-RF1 (R-LV9: "reading unknown value PAIN_FIRE for enum painType_t"): Eternal's PAIN_FIRE subgraph goes, with
    the links into and out of its nodes."""
    from mounts.doom_eternal.eternal.rules.animation import pain as PG

    src = GRAPH.replace('name = "stagger_vulnerable";\n\t\t\t\t\tpainType = "PAIN_STAGGER_VULNERABLE";',
                        'name = "fire";\n\t\t\t\t\tpainType = "PAIN_FIRE";')
    assert "PAIN_FIRE" in src
    text, rep = PG.convert_paingraph(src, "mods/x/web", set())
    assert "PAIN_FIRE" not in text and "proxy_sv" not in text and "PAIN_STAGGER" in text
    assert rep["dropped_subgraphs"] == [{"subgraph": "fire", "painType": "PAIN_FIRE", "why": "2016's painType_t has no PAIN_FIRE"}]
    assert rep["dropped_links"] == ["proxy_sv_To_proxy_s"]
