"""DOOM 2016's languages (doomforge.doom2016.strings) against the installed game: every one is a string table the game
ships, each decrypts with id Tech's binaryFile key (doomforge.core.idcrypt), and its ``chinese`` table is Traditional
Chinese. Needs the installed game; skips plainly without it."""

from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.core import idcrypt
from mounts.sdk.doom2016.strings import DEFAULT, LANGUAGES

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def index():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    if not (root / "base" / "gameresources.pindex").is_file():
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

    return StockIndex(root)


def _text(index, stem: str) -> str:
    name = f"strings/{stem}.lang"
    return idcrypt.decrypt(index.read(name), name).decode("utf-8")


def test_every_language_is_a_table_the_game_ships(index):
    shipped = {r.name[len("strings/"):-len(".lang")] for r in index.rows
               if r.name.startswith("strings/") and r.name.endswith(".lang")}
    assert set(LANGUAGES.values()) == shipped
    assert LANGUAGES[DEFAULT] == "english"
    for stem in LANGUAGES.values():
        assert '"#str_snapentity_demon_imp"' in _text(index, stem), stem


def test_the_chinese_table_is_traditional(index):
    text = _text(index, LANGUAGES["zh-Hant"])
    for simplified, traditional in (("?", "?"), ("?", "?"), ("?", "?"), ("?", "?"), ("?", "?")):
        assert text.count(simplified) == 0 and text.count(traditional) > 100
