from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages import gore


class _FakeFragments:
    def bind(self, full, destructibles):
        items = full.ensure("destructibles")
        items.set("num", str(len(destructibles)))
        rows = []
        for i, item in enumerate(destructibles):
            target = "decls/breakable/" + item["decl"].rsplit("/", 1)[-1]
            items.ensure(f"item[{i}]").set("decl", f'"{target}"')
            rows.append({"target": target})
        return rows


def _fbg_wound(wound_type="GORETYPE_FULL_BODY_GIBS"):
    return {
        "woundType": wound_type,
        "woundFlags": "WOUND_FLAGS_FULLBODY_GIB WOUND_FLAGS_HIDE_ATTACHMENTS",
        "damageRequirements": {
            "damageRange": {"minRange": "0", "maxRange": "-1"},
            "frameDamageRequiredToGore": "0",
        },
        "visuals": {"hideRenderModel": "true"},
        "effects": {"soundEvent": "play_gore_gibs_full_body"},
        "destructibles": {
            "num": "3",
            "item[0]": {"decl": "lostsoul/lf_fbg_upper_chunk_base", "fxTagName": "head_jnt"},
            "item[1]": {"decl": "lostsoul/md_fbg_lower_chunk_base", "fxTagName": "jaw_jnt"},
            "item[2]": {"decl": "lostsoul/rt_fbg_upper_chunk_base", "fxTagName": "head_jnt"},
        },
    }


def test_write_wounds_emits_goregraph_for_full_body_gibs_without_living_wounds(monkeypatch, tmp_path):
    monkeypatch.setattr(gore, "_groups", lambda model, skeleton: ({}, {}))
    monkeypatch.setattr(gore, "cut_bounds", lambda catalog, container, mesh: {})

    presentation = SimpleNamespace(
        gore={"name": "characters/monsters/lostsoul/lostsoul_base"},
        wounds={
            "gorewound/characters/monsters/lostsoul/gore_fbg_base": _fbg_wound("GORETYPE_FULL_BODY_GIBS"),
            "gorewound/characters/monsters/lostsoul/gore_fbg_heavy": _fbg_wound("GORETYPE_FBG_HEAVY"),
        },
    )
    model = parse('{\n\tedit = {\n\t\tmodel = "models/lostsoul.md6mesh";\n\t}\n}\n')
    skeleton = SimpleNamespace(joint_names=("origin", "head_jnt", "jaw_jnt"), inverse_bind=[])
    surfaces = SimpleNamespace(kits={})
    audio = SimpleNamespace(receipt={"events": {"play_gore_gibs_full_body"}})

    graph_path, ledger = gore.write_wounds(
        catalog=None,
        p=presentation,
        folder=tmp_path,
        model=model,
        skeleton=skeleton,
        surfaces=surfaces,
        audio=audio,
        gibs={},
        fragments=_FakeFragments(),
    )

    assert graph_path == "decls/goregraph/body"
    assert ledger["gore_fbg_base"]["status"] == "full-body-gib"
    assert ledger["gore_fbg_heavy"]["status"] == "full-body-gib"
    assert len(ledger["gore_fbg_base"]["breakables"]) == 3

    body_file = tmp_path / "decls/goregraph/body.decl"
    assert body_file.is_file()
    body_text = body_file.read_text(encoding="utf-8")
    assert '"gore_fbg_base"' in body_text
    assert '"gore_fbg_heavy"' in body_text
    assert '"GORETYPE_FULL_BODY_GIBS"' in body_text
    assert '"sounds/play_gore_gibs_full_body"' in body_text

    parsed = parse(body_text)
    names = parsed.find("edit", "object", "genericFullBodyGibNames")
    assert names is not None
    assert names.scalar("num") == "2"
    assert names.scalar("item[0]") == '"gore_fbg_base"'
    assert names.scalar("item[1]") == '"gore_fbg_heavy"'


def test_write_wounds_returns_none_when_neither_nodes_nor_full_body_gibs_emit(monkeypatch, tmp_path):
    monkeypatch.setattr(gore, "_groups", lambda model, skeleton: ({}, {}))
    monkeypatch.setattr(gore, "cut_bounds", lambda catalog, container, mesh: {})

    presentation = SimpleNamespace(
        gore={"name": "characters/monsters/empty"},
        wounds={
            "gorewound/characters/monsters/empty/non_damage": {
                "woundType": "GORETYPE_NORMAL",
                "woundFlags": "WOUND_FLAGS_NON_DAMAGE_TRIGGERED",
            }
        },
    )
    model = parse('{\n\tedit = {\n\t\tmodel = "models/empty.md6mesh";\n\t}\n}\n')
    skeleton = SimpleNamespace(joint_names=("origin",), inverse_bind=[])
    surfaces = SimpleNamespace(kits={})
    audio = SimpleNamespace(receipt={"events": set()})

    graph_path, ledger = gore.write_wounds(
        catalog=None,
        p=presentation,
        folder=tmp_path,
        model=model,
        skeleton=skeleton,
        surfaces=surfaces,
        audio=audio,
        gibs={},
        fragments=_FakeFragments(),
    )

    assert graph_path is None
    assert ledger["non_damage"]["status"] == "source-only"
    assert not (tmp_path / "decls/goregraph/body.decl").exists()
