"""Names of one Dark Ages actor inside a shared author folder."""

from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import Path, PurePosixPath
import re

from mounts.sdk.doom2016.modfolder import authoring
from mounts.sdk.doom2016.decls.typeinfo import decl_types


@cache
def _reserved_roots():
    return {"mods", "editor", *authoring.FOLDERS, *(name.lower() for name in decl_types())}


@dataclass(frozen=True)
class Member:
    scope: str = ""
    ordinal: int = 0

    def child(self, name):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name, re.ASCII):
            raise ValueError(f"Invalid child asset scope {name!r}.")
        return Member(self.scope + "/" + name if self.scope else name)

    @cached_property
    def path(self):
        if not self.scope:
            return ""
        # Bare raw-file names in DOOM declarations split at a hyphen.
        path = self.scope.replace("_", "__").replace("-", "_h")
        return "_r" + path if path.partition("/")[0] in _reserved_roots() else path

    def engine_prefix(self, salt):
        return salt + "/" + self.path if self.scope else salt

    def asset(self, name):
        return self.path + "/" + name if self.scope else name

    def flat(self, name):
        prefix = self.path.replace("/", "_s")
        return prefix + "_" + name if prefix else name

    def string(self, name):
        return self.flat(name)

    def author(self, name):
        if not self.scope:
            return name
        folder, slash, tail = name.partition("/")
        if not slash or not tail:
            return name
        if folder in ("decls", "atlases") or name.startswith("editor/templates/"):
            kind, sep, rest = tail.partition("/")
            return f"{folder}/{kind}/{self.asset(rest)}" if sep and rest else name
        if folder == "sounds":
            return "sounds/" + self.flat(tail)
        if folder in authoring.FOLDERS and folder not in ("scripts", "native"):
            return folder + "/" + self.asset(tail)
        return name

    def text(self, text, keys):
        pieces, last = [], 0
        for kind, start, stop in authoring._runs(text):
            token = text[start:stop]
            if kind == "key" and token[5:] in keys:
                replacement = "#str_" + self.string(token[5:])
            else:
                replacement = self.author(token)
            if replacement != token:
                pieces.extend((text[last:start], replacement))
                last = stop
        return "".join([*pieces, text[last:]])

    def values(self, value, keys=()):
        if isinstance(value, str):
            return self.text(value, keys)
        if isinstance(value, dict):
            return {key: self.values(item, keys) for key, item in value.items()}
        if isinstance(value, list):
            return [self.values(item, keys) for item in value]
        return value

    def local_text(self, text):
        """Read qualified pack declarations in the same terms as the source conversion receipt."""
        pieces, last = [], 0
        for kind, start, stop in authoring._runs(text):
            token = text[start:stop]
            if kind == "key":
                prefix = "#str_" + self.string("")
                replacement = "#str_" + token[len(prefix):] if token.startswith(prefix) else token
            else:
                parts = token.split("/")
                if parts[0] == "sounds" and len(parts) == 2 and parts[1].startswith(self.flat("")):
                    replacement = "sounds/" + parts[1][len(self.flat("")):]
                else:
                    index = 2 if parts[0] in ("atlases", "decls", "editor") else 1
                    replacement = token
                    prefix = self.path.split("/")
                    if parts[index:index + len(prefix)] == prefix:
                        candidate = "/".join(parts[:index] + parts[index + len(prefix):])
                        if self.author(candidate) == token:
                            replacement = candidate
                if replacement == token and self.author(token) != token:
                    raise ValueError(f"Pack member {self.scope} refers outside its own assets: {token}")
            if replacement != token:
                pieces.extend((text[last:start], replacement))
                last = stop
        return "".join([*pieces, text[last:]])


class MemberView:
    """The verifier reads the final pack at each source-relative file name."""

    def __init__(self, folder, member):
        self.folder = folder
        self.member = member

    def __truediv__(self, name):
        return _MemberFile(self.folder / self.member.author(PurePosixPath(name).as_posix()), self.member)


@dataclass
class _MemberFile:
    path: Path
    member: Member

    @property
    def name(self):
        return self.path.name

    def with_suffix(self, suffix):
        return _MemberFile(self.path.with_suffix(suffix), self.member)

    def is_file(self):
        return self.path.is_file()

    def read_text(self, **kwargs):
        return self.member.local_text(self.path.read_text(**kwargs))

    def read_bytes(self):
        return self.path.read_bytes()


ROOT = Member()
