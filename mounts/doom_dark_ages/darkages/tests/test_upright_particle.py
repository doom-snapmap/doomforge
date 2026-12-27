from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.read.image import read_mip
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.tests.test_ambient_families import _entry
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.units import UNITS_PER_METRE


@pytest.mark.mounted
def test_view_emitter_z_uses_source_flame_silhouette_at_wick():
    for slug in ("fx_candle_flame","candle_single_a","candle_single_b","candle_single_c"):
        entry = _entry(slug)
        with SOURCE.open(entry.resource_group) as catalog, paths.work_directory() as folder:
            receipt,=particles.ambient(catalog,folder,slug,entry.particles,entry.scale,offset=entry.particle_offset)
            rec,=receipt["stages"]
            p=parse((folder/(rec["target_particle"]+".decl")).read_text())
            stage,=items(p.find("edit","stages"))
            assert stage.scalar("orientation","type")=='"POR_VIEW_Z"'
            roll=stage.find("initialRotation","initialAngle","initialAngle[0]")
            assert roll.scalar("val0")==roll.scalar("val1")=="0"
            half_width=float(stage.scalar("size","size","size[0]","val0"))
            half_height=half_width*float(stage.scalar("size","aspectRatio","val0"))
            z=float(stage.scalar("offset","offset","offset[2]","val0"))
            assert half_width==pytest.approx(.15*1.375*2*.2*UNITS_PER_METRE)
            assert half_height==pytest.approx(.15*1.375*UNITS_PER_METRE)
            asset=particles._source_image(catalog,"effect/texture/fire/candle_flame_02.tga","bc5")
            alpha=np.asarray(read_mip(catalog,asset,2048))[:,:,1]
            cells=alpha.reshape(4,alpha.shape[0]//4,4,alpha.shape[1]//4).transpose(0,2,1,3).reshape(16,alpha.shape[0]//4,-1)
            for cell in cells:
                y=np.where(cell>12)[0]
                bottom=z+half_height*(1-2*(y.max()+.5)/cell.shape[0])
                assert -2<bottom<0
            material=(folder/(unquote(stage.scalar("systemProperties","material"))+".decl")).read_text()
            assert 'glow\t60\n' in material and 'texanimdims\t{ 4.000000, 4.000000' in material
