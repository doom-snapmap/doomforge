"""Salted names: every name a mod carries lives under ``mods/<salt>/``.

One rule for every resource, so a lane that writes decl text with the Eternal
names never needs to know the salt:

* an md6 resource ``md6/<rest>`` becomes ``md6/mods/<salt>/<rest>`` (the
  engine derives the cooked paths from it: ``generated/basemodel/<stem>.bmd6model``,
  ``generated/skeleton/<stem>.bmd6skl``, ``cooked/anim/<stem>.bmd6anim``);
* an image ``<name>.tga`` (Eternal's ``$`` options dropped) becomes
  ``mods/<salt>/<name>.tga`` at ``generated/image/mods/<salt>/<name>.bimage``;
* every other name (a decl of any type, an md6Def ``<x>.md6``, a model
  ``<x>.lwo``) becomes ``mods/<salt>/<name>``; a decl lives at
  ``generated/decls/<type folder>/mods/<salt>/<name>.decl``;
* a strings key ``<name>`` becomes ``<salt>_<name>`` (DECISIONS 5), referenced
  ``#str_<salt>_<name>``; a sound bank stem ``<stem>`` becomes ``<salt>_<stem>``.

Text rewriting replaces whole tokens only (a token is a run of
``[A-Za-z0-9_./$-]``, quoted or bare), and only tokens that name something the
mod carries, so references to engine-generic names stay untouched.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping

SALT_RE = re.compile(r"^[a-z][a-z0-9]{7}$")
_TOKEN_CHARS = r"A-Za-z0-9_./$\-"
_TOKEN = re.compile(rf"([{_TOKEN_CHARS}]+)", re.IGNORECASE)


def cooked(path: str) -> str:
    """The engine's spelling of a derived binary path (the builder's
    ``mb_binary_name``): every character outside ``[A-Za-z0-9$./]`` becomes
    ``_``, lower-cased.  A clip ``.../nm-e5m3-01_x/...`` is opened as
    ``.../nm_e5m3_01_x/...``."""

    return re.sub(r"[^A-Za-z0-9$./]", "_", path).lower()


def clean_image_name(name: str) -> str:
    """An Eternal image name without its ``$`` cooking options."""

    return name.split("$", 1)[0]


class NameMap:
    def __init__(self, salt: str):
        if not SALT_RE.fullmatch(salt or ""):
            raise ValueError(f"not a salt: {salt!r}")
        self.salt = salt
        self.prefix = f"mods/{salt}/"
        self._names: dict[str, str] = {}
        self._pattern: re.Pattern[str] | None = None

    # -------------------------------------------------------------- names
    def salted(self, name: str) -> str:
        """The salted spelling of one carried name (idempotent)."""

        name = clean_image_name(name.replace("\\", "/"))
        low = name.lower()
        if low.startswith("md6/"):
            rest = name[4:]
            if rest.lower().startswith(self.prefix):
                return name
            return "md6/" + self.prefix + rest
        if low.startswith(self.prefix):
            return name
        return self.prefix + name

    def add(self, name: str) -> str:
        """Record ``name`` as carried; text naming it is rewritten."""

        salted = self.salted(name)
        for spelling in {name, clean_image_name(name)}:
            if spelling and spelling.lower() != salted.lower():
                self._names[spelling.lower()] = salted
        self._pattern = None
        return salted

    def add_all(self, names: Iterable[str]) -> None:
        for name in names:
            self.add(name)

    def carried(self) -> Mapping[str, str]:
        return dict(self._names)

    def knows(self, name: str) -> bool:
        return clean_image_name(name).lower() in self._names

    # --------------------------------------------------------------- paths
    def skeleton_path(self, name: str) -> str:
        return cooked("generated/skeleton/" + _stem(self.salted(name), ".md6skl") + ".bmd6skl")

    def mesh_path(self, name: str) -> str:
        return cooked("generated/basemodel/" + _stem(self.salted(name), ".md6mesh") + ".bmd6model")

    def anim_path(self, name: str) -> str:
        return cooked("cooked/anim/" + _stem(self.salted(name), ".md6anim") + ".bmd6anim")

    def image_path(self, name: str) -> str:
        salted = self.salted(name)
        stem = salted.rsplit(".", 1)[0] if "." in salted.rsplit("/", 1)[-1] else salted
        return cooked("generated/image/" + stem + ".bimage")

    def raw_name(self, name: str) -> str:
        """A raw file's (an image's) salted name as bare decl text writes it:
        the engine's cooked spelling, so no '-' splits the token."""

        return cooked(self.salted(name))

    def decl_path(self, type_folder: str, name: str) -> str:
        return f"generated/decls/{type_folder.lower()}/{self.salted(name)}.decl"

    def string_key(self, key: str) -> str:
        return key if key.lower().startswith(self.salt + "_") else f"{self.salt}_{key}"

    def bank_stem(self, stem: str) -> str:
        return self.string_key(stem)

    # --------------------------------------------------------------- token
    TOKEN = "{{salt}}"

    def detoken(self, text: str) -> str:
        """Substitute the lanes' salt token ``{{salt}}`` (TY5's animation layer):
        ``mods/{{salt}}/md6/<rest>`` is an md6 resource and takes this map's
        md6 spelling ``md6/mods/<salt>/<rest>``; every other ``mods/{{salt}}/``
        becomes ``mods/<salt>/`` and ``{{salt}}_`` (a sound event or strings
        key) ``<salt>_``."""

        text = re.sub(r"mods/\{\{salt\}\}/md6/", "md6/" + self.prefix, text, flags=re.IGNORECASE)
        return text.replace(self.TOKEN, self.salt)

    # ---------------------------------------------------------------- text
    def rewrite(self, text: str, strings: Iterable[str] = ()) -> tuple[str, int]:
        """Rewrite every token naming a carried name; also ``#str_<key>`` for
        the given strings keys.  Returns the text and the number of rewrites."""

        count = 0
        if self._names:
            if self._pattern is None:
                # Scan each token once regardless of the pack size. Retain literal matching
                # for the occasional resource whose name spans more than one token.
                self._pattern = _TOKEN
                if not all(_TOKEN.fullmatch(a) for a in self._names):
                    alternatives = sorted(self._names, key=len, reverse=True)
                    self._pattern = re.compile(
                        rf"(?<![{_TOKEN_CHARS}])("
                        + "|".join(re.escape(a) for a in alternatives)
                        + rf")(?![{_TOKEN_CHARS}])",
                        re.IGNORECASE,
                    )

            def _sub(match: re.Match[str]) -> str:
                nonlocal count
                value = self._names.get(match.group(1).lower())
                if value is None:
                    return match.group(0)
                count += 1
                return value

            text = self._pattern.sub(_sub, text)
        keys = [k for k in strings if not k.lower().startswith(self.salt + "_")]
        if keys:
            pattern = re.compile(
                r"#str_(" + "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True)) + r")(?![A-Za-z0-9_])",
                re.IGNORECASE,
            )

            def _str(match: re.Match[str]) -> str:
                nonlocal count
                count += 1
                return "#str_" + self.string_key(match.group(1))

            text = pattern.sub(_str, text)
        return text, count


def _stem(name: str, suffix: str) -> str:
    return name[: -len(suffix)] if name.lower().endswith(suffix) else name


__all__ = ["NameMap", "SALT_RE", "clean_image_name", "cooked"]
