"""Voice alternates must come from the same table and an actual bank event."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.emit.stages.sound import EmitError, SoundStage
from mounts.doom_eternal.eternal.rules.sound import decl_path


def voice_stage(*events):
    stage = SoundStage()
    stage.salt = "abc12345"
    table = SimpleNamespace(path="generated/decls/aivoiceover/example.decl", body=b"""{
        edit = { categories = { ptr = {
            ptr[0] = { categoryType = "DEATH"; soundShader = "mods/abc12345/play_short_abc12345"; essential = true; }
            ptr[1] = { categoryType = "DEATH_LONG"; soundShader = "mods/abc12345/play_long_abc12345"; }
        } } }
    }""")
    stage.files = {e: SimpleNamespace(path=decl_path(e, stage.salt)) for e in events}
    stage.files["table"] = table
    return stage, table


def test_category_fallback_preserves_slot_and_priority():
    stage, table = voice_stage("play_long")
    report = {"missing_events": ["play_short"]}
    stage._voice_category_fallbacks({"DEATH": "DEATH_LONG"}, report)
    slot = parse(table.body.decode()).find("edit", "categories", "ptr", "ptr[0]")
    assert slot.scalar("soundShader") == '"mods/abc12345/play_long_abc12345"'
    assert slot.scalar("essential") == "true"
    assert slot.scalar("categoryType") == '"DEATH"'
    assert report["voice_category_fallbacks"][0]["alternate"] == "DEATH_LONG"


def test_fallback_requires_missing_event_and_banked_donor():
    stage, table = voice_stage()
    original = table.body
    stage._voice_category_fallbacks({"DEATH": "DEATH_LONG"}, {"missing_events": ["other"]})
    assert table.body == original
    with pytest.raises(EmitError, match="missing voice alternate"):
        stage._voice_category_fallbacks({"DEATH": "DEATH_LONG"}, {"missing_events": ["play_short"]})
