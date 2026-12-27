"""Multi-archive reference closure for one Eternal demon.

Walks, from recipe seeds, every reference an Eternal resource makes:

* typed dependency-table rows (models -> materials/skeleton, ...);
* quoted values inside UTF-8 decl bodies, resolved as an exact resource name
  of any type, as a decl name of any decl type, or as an image base path
  (``foo.tga`` -> every ``foo.tga$...`` image variant);
* md6Def ``anim "..."`` blocks and every other quoted ``.md6anim`` path
  (covered by the quoted-value rule);
* the skeleton an animation names in its container header.

Scope.  A node whose name carries the owner alias (``<demon>``) is an *owner*
node and is traversed completely.  A shared node reached from the owner is
always recorded, but traversed only when its family is a render/effect family
the port must carry physically (materials -> images, particles, ribbons, fx,
models) and it lies within ``shared_max_distance`` hops of an owner node; any
other shared decl follows only its ``inherit`` chain, so every decl's full
configuration is present without pulling in the whole game.  Decls matched by
``stop`` patterns (material templates, render programs) are recorded and never
traversed.  A quoted value without ``/`` that matches more than one decl
(``default``) is reported as ambiguous and not followed.

Unresolved quoted values that look like resource paths (contain ``/`` and a
known extension) are reported as missing.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import re
import struct
from collections import defaultdict, deque
from typing import Iterable

from mounts.doom_eternal.eternal.read.archives import EternalInstall


_QUOTED = re.compile(r'"([^"\r\n]{1,400})"')
_INHERIT = re.compile(r'^\s*inherit\s*(?:=\s*)?"([^"]+)"', re.MULTILINE)
_PATHLIKE_EXT = (
    ".md6anim", ".md6mesh", ".md6skl", ".md6", ".tga", ".png", ".lwo",
    ".bmodel", ".hkt", ".abc", ".bik", ".bnk", ".decl", ".swf",
)


@dataclasses.dataclass
class Node:
    key: tuple[str, str]
    depth: int
    via: list[tuple[str, str, str]]  # (source asset type, source name, how)
    shared_stop: bool = False
    owner: bool = False
    shared_distance: int = 0
    mode: str = ""


def _decl_ident(name: str) -> tuple[str, str] | None:
    if not (name.startswith("generated/decls/") and name.endswith(".decl")):
        return None
    rest = name[len("generated/decls/"):-len(".decl")]
    decl_type, _, decl_name = rest.partition("/")
    return (decl_type, decl_name) if decl_name else None


def family(key: tuple[str, str]) -> str:
    if key[0] == "rs_streamfile":
        ident = _decl_ident(key[1])
        if ident:
            return "decl/" + ident[0]
    return key[0]


class FullClosure:
    def __init__(
        self,
        install: EternalInstall,
        *,
        owner_alias: str,
        stop_patterns: Iterable[str] = (),
        ignore_values: Iterable[str] = (),
        shared_traverse_families: Iterable[str] = (),
        shared_max_distance: int = 3,
    ) -> None:
        self.install = install
        self.owner_alias = owner_alias.casefold()
        self.shared_traverse_families = frozenset(shared_traverse_families)
        self.shared_max_distance = shared_max_distance
        self.stop_patterns = tuple(stop_patterns)
        self.ignore_values = set(ignore_values)
        self.nodes: dict[tuple[str, str], Node] = {}
        self.missing: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        self.ambiguous: dict[str, list[tuple[str, str]]] = {}
        self.unread: dict[tuple[str, str], str] = {}
        self._image_bases: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for key in install.copies:
            if key[0] == "image":
                self._image_bases[key[1].split("$", 1)[0].casefold()].append(key)
        self._queue: deque = deque()

    # ---------------------------------------------------------------
    def _is_stop(self, key: tuple[str, str]) -> bool:
        ident = _decl_ident(key[1]) if key[0] == "rs_streamfile" else None
        label = f"{ident[0]}/{ident[1]}" if ident else f"{key[0]}:{key[1]}"
        return any(
            fnmatch.fnmatchcase(label, pattern) for pattern in self.stop_patterns
        )

    def _traverse_mode(self, node: Node) -> str:
        if node.shared_stop:
            return "none"
        if node.owner:
            return "full"
        if (
            family(node.key) in self.shared_traverse_families
            and node.shared_distance <= self.shared_max_distance
        ):
            return "full"
        return "inherit"

    def resolve_value(self, value: str) -> list[tuple[str, str]]:
        install = self.install
        out: list[tuple[str, str]] = []
        folded = value.casefold()
        exact = install.by_name.get(value, ())
        # authored references are case-insensitive (the syncmelee animWebs
        # name ``..._<DEMON>.md6anim`` for a lowercase archive entry)
        out.extend(exact if exact else install.by_name_folded.get(folded, ()))
        decls = install.decls_by_name.get(folded, ())
        if len(decls) > 1 and "/" not in value:
            self.ambiguous.setdefault(value, list(decls))
            decls = ()
        out.extend(decls)
        if "/" in value:
            out.extend(self._image_bases.get(folded, ()))
        seen, unique = set(), []
        for key in out:
            if key not in seen:
                seen.add(key)
                unique.append(key)
        return unique

    def _add(self, key, depth, via, parent: Node | None = None, *, seed: bool = False) -> None:
        # the demon's own: a name that carries its alias, or a decl its recipe seeds (a recipe names its roots
        # because they are the demon's: its FSM decl and its entityDef's own base need not carry the alias (the third
        # ported demon's FSM decl is named for its weapon, its base for its whole family), and are read whole like its
        # other decls)
        owner = seed or self.owner_alias in key[1].casefold()
        if owner or parent is None:
            distance = 0
        else:
            distance = 1 if parent.owner else parent.shared_distance + 1
        node = self.nodes.get(key)
        if node is None:
            node = Node(key, depth, [via] if via else [])
            node.shared_stop = self._is_stop(key)
            node.owner = owner
            node.shared_distance = distance
            self.nodes[key] = node
            self._queue.append(key)
            return
        if via and len(node.via) < 8:
            node.via.append(via)
        if distance < node.shared_distance:
            before = self._traverse_mode(node)
            node.shared_distance = distance
            if self._traverse_mode(node) != before:
                self._queue.append(key)

    def run(self, seeds: Iterable[tuple[str, str]]) -> "FullClosure":
        for key in seeds:
            if key not in self.install.copies:
                self.missing[f"{key[0]}:{key[1]}"].append(("seed", "", "seed"))
                continue
            self._add(key, 0, None, seed=True)
        while self._queue:
            key = self._queue.popleft()
            node = self.nodes[key]
            mode = self._traverse_mode(node)
            if mode == "none" or node.mode == mode or node.mode == "full":
                node.mode = node.mode or mode
                continue
            node.mode = mode
            copy = self.install.best(key)
            if copy is None:
                self.unread[key] = "placeholder-only"
                continue
            if mode == "full":
                for dependency in self.install.dependencies(copy):
                    target = self.install.resolve_dependency(dependency)
                    if target is None:
                        if dependency.kind == 2:
                            self.missing[
                                f"{dependency.asset_type}:{dependency.name}"
                            ].append((key[0], key[1], "dependency"))
                        continue
                    self._add(
                        target,
                        node.depth + 1,
                        (key[0], key[1], f"dep{dependency.kind}"),
                        node,
                    )
            if key[0] not in ("rs_streamfile", "anim"):
                continue
            try:
                body = self.install.read(copy)
            except Exception as exc:  # reported, never fatal
                self.unread[key] = repr(exc)
                continue
            if key[0] == "anim":
                self._anim_skeleton(key, node, body)
            else:
                self._scan_text(key, node, body, inherit_only=(mode != "full"))
        return self

    def _anim_skeleton(self, key, node, body: bytes) -> None:
        if len(body) < 8:
            return
        length = struct.unpack_from("<I", body, 0)[0]
        if not 0 < length < 400 or 4 + length > len(body):
            return
        try:
            skeleton = body[4:4 + length].decode("ascii")
        except UnicodeDecodeError:
            return
        target = ("skeleton", skeleton)
        if target in self.install.copies:
            self._add(target, node.depth + 1, (key[0], key[1], "anim-skeleton"), node)
        else:
            self.missing[f"skeleton:{skeleton}"].append(
                (key[0], key[1], "anim-skeleton")
            )

    def _scan_text(self, key, node, body: bytes, *, inherit_only: bool) -> None:
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return
        pattern = _INHERIT if inherit_only else _QUOTED
        how = "inherit" if inherit_only else "text"
        for match in pattern.finditer(text):
            value = match.group(1).strip()
            if (
                not value
                or value in self.ignore_values
                or value.startswith("#str")
            ):
                continue
            targets = self.resolve_value(value)
            if targets:
                for target in targets:
                    if target != key:
                        self._add(target, node.depth + 1, (key[0], key[1], how), node)
                continue
            lowered = value.casefold()
            if lowered.endswith(_PATHLIKE_EXT) and "/" in value:
                self.missing[value].append((key[0], key[1], how))


def load_recipe_seeds(install: EternalInstall, recipe: dict) -> list[tuple[str, str]]:
    seeds: list[tuple[str, str]] = []
    for row in recipe.get("seed_decls", []):
        decl_type, _, decl_name = row.partition("/")
        key = install.decl_key(decl_type, decl_name)
        seeds.append(
            key if key else ("rs_streamfile", f"generated/decls/{row}.decl")
        )
    for row in recipe.get("seed_resources", []):
        seeds.append((row["asset_type"], row["name"]))
    alias = recipe.get("alias_seed")
    if alias:
        excludes = recipe.get("alias_exclude", [])
        for key in install.copies:
            name = key[1].casefold()
            if alias in name and not any(
                fnmatch.fnmatchcase(name, pattern) for pattern in excludes
            ):
                seeds.append(key)
    unique, seen = [], set()
    for key in seeds:
        if key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def closure_from_recipe(install: EternalInstall, recipe: dict) -> FullClosure:
    return FullClosure(
        install,
        owner_alias=recipe["owner_alias"],
        stop_patterns=recipe.get("stop_patterns", ()),
        ignore_values=recipe.get("ignore_values", ()),
        shared_traverse_families=recipe.get("shared_traverse_families", ()),
        shared_max_distance=recipe.get("shared_max_distance", 3),
    ).run(load_recipe_seeds(install, recipe))


__all__ = [
    "FullClosure",
    "Node",
    "closure_from_recipe",
    "family",
    "load_recipe_seeds",
]
