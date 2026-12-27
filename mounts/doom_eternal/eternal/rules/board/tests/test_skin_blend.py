"""Skinned transparent passes must stay off the opaque VT board."""
from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.board import blend


def test_blade_program_is_a_standalone_emissive_pass():
    for program in ("emissive_blade", "emissive", "ghost", "characteropaque"):
        text = '{ edit = { Passes = { MATERIALPASS_BLEND = { prog = "' + program + '"; } } } }'
        expected = None if program == "characteropaque" else program
        assert blend.program(parse(text)) == expected
    assert blend.program(parse('{ edit = { Passes = { MATERIALPASS_OPAQUE = { prog = "emissive_blade"; } } } }')) is None
