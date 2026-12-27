import pytest

from mounts.sdk.doom2016.vt.refraction import refractive_skin


def test_refractive_companion_retains_board_and_normal_without_alpha_or_shadow():
    source = """{
ambientprogram skinvmtr
shadowprogram shadowvmtrclipspheres
usewoundclip 1
diffusemap "diffuse.tga"
bumpmap "normal.tga"
specularmap "s.tga"
powermap "p.tga"
usevirtualmapping 1
virtualmapping { 1, 1, 0, 0 }
landpagefile "mods/abcd1234/test"
virtualtexturefeedbackfloat { 1, 1024, 245760, 16 }
pulsefreq { 0, 0, 0, 0 }
}"""
    out = refractive_skin(source)
    fields = dict(line.split(None, 1) for line in out.splitlines()[1:-1])
    assert fields["ambientprogram"] == "skinvmtrspectre"
    assert fields["zprepassprogram"] == "prezdrawwound"
    assert float(fields["usewoundclip"]) == 0
    assert fields["bumpmap"] == '"normal.tga"'
    assert fields["virtualmapping"] == "{ 1, 1, 0, 0 }"
    assert fields["landpagefile"] == '"mods/abcd1234/test"'
    assert not ({"pulsefreq", "shadowprogram", "blend"} & fields.keys())
    for invalid in ("usevirtualmapping 0", "virtualmapping { 0 }"):
        with pytest.raises(ValueError, match="virtual-texture surface"):
            refractive_skin(source.replace("usevirtualmapping 1", invalid))
