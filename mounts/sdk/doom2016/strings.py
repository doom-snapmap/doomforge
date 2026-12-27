"""DOOM 2016 languages and their author catalog names in editor/strings/.

DOOM 2016 ships one string table per language, ``strings/<stem>.lang`` (an id Tech encrypted ``binaryFile``,
``doomforge.core.idcrypt``), and loads the one ``sys_lang`` names. A mod's ``strings`` object is keyed by language
code; ``en`` is the one every mod has (snapmap-plus ``docs/authoring.md``). Read on build 13954591: the 11 tables
below, each decrypting to the game's text. Its ``chinese`` table is Traditional Chinese (no Simplified-only form of
five common characters, which its Traditional forms hold 699 to 1,762 times each; R-SM3).
"""

from __future__ import annotations

# code -> the game's table stem
LANGUAGES = {
    "en": "english",
    "fr": "french",
    "de": "german",
    "it": "italian",
    "es": "spanish",
    "es-419": "latin_spanish",
    "pt": "portuguese",
    "pl": "polish",
    "ru": "russian",
    "ja": "japanese",
    "zh-Hant": "chinese",
}
DEFAULT = "en"

__all__ = ["LANGUAGES", "DEFAULT"]
