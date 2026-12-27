from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from mounts.sdk.audit.store import audit_store
from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import props
from mounts.doom_dark_ages.darkages.read.image import read_mip
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import UNITS_PER_METRE


@pytest.mark.mounted
def test_hanging_strand_uses_its_fixed_cell_and_world_space_knot_envelope():
    from dataclasses import replace

    try:
        SOURCE.locate()
    except SourceError as error:
        pytest.skip(str(error))
    name = "fx_hanging_tentacle_ribbon_01"
    manifest = Path(__file__).resolve().parents[2] / "packs/dark-ages-cosmic-props.props.json"
    full = props.load_prop_pack(manifest)
    tile = next(p for p in full.props if p.id == name)
    spec = replace(full, id="ribbon-test", props=(tile,), skies=())
    with paths.work_directory() as work:
        folder = work / "mod"
        _, receipt = props.emit_prop_pack(SOURCE, spec, folder)
        record, = receipt["props"][0]["inputs"][0]["stages"]
        path = parse((folder / ("effects/"+name+".decl")).read_text()).find("edit","editEvents","item[0]")
        assert path.scalar("type") == '"FX_RIBBON"' and path.scalar("looping") == "true"
        assert path.scalar("rotationType") == '"FX_ROT_EXPLICIT_ANGLES"'
        assert path.scalar("ribbonParms","declRibbon") == '"' + record["declaration"] + '"'
        np.testing.assert_allclose(np.array(record["centers_units"])[:, 2], -5*UNITS_PER_METRE*np.arange(4)/3)
        np.testing.assert_allclose(record["width_units"], [2*UNITS_PER_METRE]*4)
        np.testing.assert_allclose(record["noise_half_amplitude_units"],
                                   .5*1.25*UNITS_PER_METRE*(np.arange(4)/3)**2)
        assert record["noise_speed"] == pytest.approx(1.3) and record["noise_frequency"] == pytest.approx(.01)
        cooked = bimage.parse((folder / record["target_image"]).read_bytes())
        assert record["atlas"] == [2, 2, 3] and (cooked.width,cooked.height) == (1024,1024)
        with SOURCE.open(tile.resource_group) as catalog:
            src = catalog.find("image", record["source_image"])
            original = np.asarray(read_mip(catalog, src, 2048))
        # For opcode CCW, target longitudinal U addresses source V. The
        # bottom-right cell's tip falls at U=1 and the wide root at U=0.
        expected = original[1024:,1024:,:2].transpose(1,0,2)
        decoded = np.asarray(Image.frombytes("RGBA",(1024,1024),cooked.mips[0].data,"bcn",(3,"")))
        np.testing.assert_array_less(np.abs(decoded[:,:,(0,3)].astype(int)-expected).mean(axis=(0,1)), [1.5,1.5])
        assert decoded[:,:128,3].mean() > 2*decoded[:,-128:,3].mean()
        store = audit_store(folder)
        assert store["ok"] and store["served_requests"] > 0, store
