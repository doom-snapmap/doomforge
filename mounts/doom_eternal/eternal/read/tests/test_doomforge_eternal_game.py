"""DOOM Eternal's shared tables (doomforge.eternal.read.game): the string-table format, the cache an emit reads,
and, with the install, every language the game ships."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from mounts.sdk.core import idcrypt
from mounts.doom_eternal.eternal.read.game import EternalGame, parse_table


def _table(rows: dict[str, str], extra: dict[str, bytes] | None = None) -> bytes:
    out = bytearray(b"\x00\x00\x00\x03\x27\x03\x82\x8f") + struct.pack(">I", len(rows))
    for key, text in rows.items():
        out += struct.pack("<I", 0xC0FFEE)
        for field in (key.encode(), text.encode(), (extra or {}).get(key, b"")):
            out += struct.pack("<I", len(field)) + field
    return bytes(out)


def test_a_table_reads_to_its_last_byte():
    rows = {"#STR_SWF_ACCEPT": "Accept", "#str_decl_codex_x": "?n?c?de ??"}
    assert parse_table(_table(rows, {"#STR_SWF_ACCEPT": b"note"})) == rows
    with pytest.raises(ValueError):
        parse_table(_table(rows) + b"\x00")              # a byte past the last entry
    with pytest.raises(ValueError):
        parse_table(_table(rows)[:-3])                   # an entry cut short


def test_the_cache_answers_without_the_install(tmp_path):
    cache = tmp_path / "eternal"
    (cache / "decls" / "actorpopulation").mkdir(parents=True)
    (cache / "decls" / "actorpopulation.names.json").write_text(json.dumps(["a/b"]), encoding="utf-8")
    (cache / "decls" / "actorpopulation" / "a" ).mkdir()
    (cache / "decls" / "actorpopulation" / "a" / "b.decl").write_text("{\n\tedit = {\n\t}\n}\n", encoding="utf-8")
    (cache / "strings").mkdir()
    (cache / "strings" / "languages.json").write_text(json.dumps(["english"]), encoding="utf-8")
    (cache / "strings" / "english.json").write_text(json.dumps({"#str_k": "Text"}), encoding="utf-8")
    game = EternalGame(install=str(tmp_path / "no-install"), cache=cache)
    assert game.names("actorpopulation") == ["a/b"]
    assert game.tree("actorpopulation", "a/b").get("edit") is not None
    assert game.languages() == ["english"]
    assert game.text("#STR_K", "english") == "Text"           # keys fold case, as Eternal's lookup does


def _install():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("ETERNAL_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base").is_dir() else None


@pytest.fixture(scope="module")
def eternal(tmp_path_factory):
    root = _install()
    if root is None:
        pytest.skip("needs the DOOM Eternal install (ETERNAL_INSTALL)")
    return EternalGame(install=str(root), cache=tmp_path_factory.mktemp("eternal"))


def test_every_language_decrypts_and_reads(eternal):
    langs = eternal.languages()
    assert {"english", "french", "japanese", "traditional_chinese", "simplified_chinese"} <= set(langs)
    inst = eternal._install()
    for lang in langs:
        name = f"strings/{lang}.blang"
        table = parse_table(idcrypt.decrypt(inst.read(inst.best(("binaryFile", name))), name))
        assert len(table) > 10000, lang
    english = eternal.strings("english")
    assert english["#str_swf_accept"] == "Accept"
