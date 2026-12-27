from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.emit.stages.sound import EmitError, SoundStage
from mounts.doom_eternal.eternal.rules.sound import decl_name


def test_clip_substitution_needs_missing_cue_and_banked_donor():
    stage = SimpleNamespace(files={}, salt="zztest00")
    source = decl_name("old", stage.salt)
    donor = decl_name("alt", stage.salt)
    stage.files["model"] = model = SimpleNamespace(path="generated/decls/md6def/base.decl",
                                                  body=f'frame 45 sound "{source}"'.encode())
    report = {"missing_events": ["old"]}
    with pytest.raises(EmitError):
        SoundStage._clip_event_fallbacks(stage, {"old": "alt"}, report)
    stage.files["alt"] = SimpleNamespace(path=f"generated/decls/sound/{donor}.decl")
    SoundStage._clip_event_fallbacks(stage, {"old": "alt"}, {"missing_events": []})
    assert model.body == f'frame 45 sound "{source}"'.encode()
    SoundStage._clip_event_fallbacks(stage, {"old": "alt"}, report)
    assert model.body == f'frame 45 sound "{donor}"'.encode()
    assert report["clip_event_fallbacks"][0]["frames"] == 1
