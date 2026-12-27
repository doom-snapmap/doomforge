"""DOOM 2016's own blood (doomforge.doom2016.decls.blood), offline over a stock double; the installed game's census
when it is there (skips plainly without it). R-LK1: blood colour, splatters, pools and the sss values are borrowed."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.doom2016.decls import blood as B

GRAPH = """{
	edit = {
		object = {
			damageSplatterDecals = {
				num = 1;
				item[0] = {
					decalMat = "textures/decals/blood_splatter/blood_splatter_%s";
					size = { x = 128; y = 128; }
				}
			}
			bloodPools = {
				num = 1;
				item[0] = {
					tagJoint = "fx_stomach";
					sizeVariance = 0.2;
					decalParms = {
						num = 1;
						item[0] = { decalMat = "textures/decals/blood_splatter/blood_pool_01"; size = { x = 120; y = 120; } lifetime = 5000; }
					}
				}
			}
		}
	}
}
"""


class _Stock:
    def __init__(self, decls: dict[tuple[str, str], str]):
        self._d = decls
        self.rows = [SimpleNamespace(type=t, name=n, path=n) for t, n in decls]

    def read(self, path):
        return next(v for (t, n), v in self._d.items() if n == path).encode("latin-1")


def _stock():
    d = {("goreGraph", f"ai/demon{i}"): GRAPH % ("01" if i < 3 else "02") for i in range(5)}
    d[("goreGraph", "mp/player")] = GRAPH % "03"
    d[("goreGraph", "corpses/x")] = GRAPH % "03"
    d[("goreGraph", "corpses/y")] = GRAPH % "03"
    d[("goreGraph", "corpses/z")] = GRAPH % "03"
    for n in ("blood_splatter_01", "blood_splatter_02", "blood_splatter_fine_01", "blood_splatter_fine_02",
              "blood_pool_01", "blood_splatter_small_01"):
        d[("material", "textures/decals/blood_splatter/" + n)] = "{}"
    d[("material", "textures/decals/other/x")] = "{}"
    return _Stock(d)


def test_the_demons_graphs_give_the_most_common_splatters_and_the_pool_decal():
    got = B.stock_gore_blood(_stock())
    assert got["graphs"] == 5 and got["sharing"] == 3        # only ai/ graphs: the player's and the corpses' are not
    mat = unquote(got["splatters"].find("item[0]").scalar("decalMat"))
    assert mat.endswith("blood_splatter_01")
    assert unquote(got["pool_decal"].scalar("decalMat")).endswith("blood_pool_01")
    assert got["size_variance"] == "0.2"


def test_no_rows_no_blood():
    assert B.stock_gore_blood(SimpleNamespace()) is None
    assert B.stock_blood_decals(SimpleNamespace()) == []


def test_a_source_blood_decal_is_drawn_with_2016s_of_its_name_or_family():
    names = B.stock_blood_decals(_stock())
    assert all(n.startswith(B.BLOOD_FOLDER) for n in names) and len(names) == 6
    f = "textures/decals/blood_splatter/"
    assert B.blood_decal_for(f + "blood_splatter_small_01", names) == f + "blood_splatter_small_01"
    assert B.blood_decal_for(f + "blood_splatter_05", names) == f + "blood_splatter_01"      # 5th of 2: (5-1) % 2
    assert B.blood_decal_for(f + "blood_splatter_fine_03", names) == f + "blood_splatter_fine_01"
    assert B.blood_decal_for(f + "blood_pool_02", names) == f + "blood_pool_01"
    assert B.blood_decal_for("art/decals/blood/blood_sprays_09", names) == f + "blood_splatter_01"
    assert B.blood_decal_for("art/decals/blood/blood_drop_small_2", names) == f + "blood_splatter_fine_02"
    assert B.blood_decal_for(f + "blood_splatter_01", []) is None


def _installed():
    from mounts.sdk.local_paths import resolve_local_path
    try:
        p = Path(resolve_local_path("DOOM_INSTALL"))
    except Exception:       # noqa: BLE001
        return None
    return p if (p / "base").is_dir() else None


@pytest.mark.mounted
def test_the_installed_game_shares_one_blood_and_the_material_writers_sss_values_are_its_own():
    root = _installed()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.vt import material as VM
    import re
    idx = StockIndex(root)
    got = B.stock_gore_blood(idx)
    assert got and unquote(got["pool_decal"].scalar("decalMat")) == B.BLOOD_FOLDER + "blood_pool_01"
    # Every subsurface parameter the 2016 writer emits is a real stock render parm on the donor
    # material, with smooth forward-scatter exponent (w >= 2.0) and unclipped sssmaskscale 1.0
    # to avoid the stock cyberdemon_torso's camera-relative red cutoff seam (f6374fce1).
    for stock, consts in (("models/monsters/cyberdemon/cyberdemon_torso", VM.SKIN),
                          ("models/monsters/archvile/archvile_wounds", VM.WOUNDS)):
        text = idx.read(stock).decode("latin-1")
        for k, v in consts.items():
            m = re.search(r"(?im)^\s*" + k + r"\s+(.+?)\s*$", text)
            assert m, (stock, k)
            if k == "sssmaskscale":
                assert v == "1.000000"
            elif k == "ssscattering":
                nums = [float(x) for x in re.findall(r"[0-9.+-]+", v)]
                assert len(nums) == 4 and nums[3] >= 2.0, (stock, v)
