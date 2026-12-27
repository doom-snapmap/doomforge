"""Isolated enemy mounts. Loading an expansion never changes a base actor's defs."""
import re

from . import bfg, read
from mounts.sdk.local_paths import resolve_local_path


class LostMission(read.Mount):
    """Expose PC BFG definitions and cooked assets at their logical MD5 paths.

    Only d3le declarations are additional. Common references such as player_base
    and the sound shaders shared with the retail game use its uncompressed data.
    """
    def __init__(self, install, bfg_install):
        resources = bfg.lost_mission(bfg_install)
        super().__init__(install)
        self.binary = {}
        self.images = {}
        for name, entry in resources.items():
            if name.startswith(("def/d3le-", "script/d3le-")) or name.endswith(".mtr"):
                path = name
            elif name.startswith("generated/rendermodels/") and name.endswith(".bmd5mesh"):
                path = name.removeprefix("generated/rendermodels/").replace(".bmd5mesh", ".md5mesh")
            elif name.startswith("generated/anim/") and name.endswith(".bmd5anim"):
                path = name.removeprefix("generated/anim/").replace(".bmd5anim", ".md5anim")
            elif name.startswith("generated/images/") and name.endswith(".bimage"):
                path = name
                self.images[name.removeprefix("generated/images/").split("#", 1)[0]] = name
                self.images[name.removeprefix("generated/images/").removesuffix(".bimage")] = name
            else:
                continue
            self.binary[path] = entry
            self.members[path] = entry, entry
        self.names = tuple(sorted(self.members))

    def read(self, path):
        name = read.key(path)
        if name not in self.binary:
            return super().read(name)
        self.used.add(name)
        return self.binary[name].read()

    def mesh(self, path):
        if path in self.binary:
            return bfg.mesh(self.read(path))
        return super().mesh(path)

    def motion(self, path):
        if path in self.binary:
            return bfg.animation(self.read(path))
        return super().motion(path)

    def image(self, path, *, usage=None):
        name = re.sub(r"[\s(),]+", "/", read.key(path).replace(".tga", "")).strip("/")
        if usage is not None and (typed := f"{name}#__{usage:02d}00") in self.images:
            name = typed
        if name in self.images:
            return bfg.image(self.read(self.images[name]), normal=usage == 3)


def mount_for(install, campaign):
    if campaign == "d3le":
        return LostMission(install, resolve_local_path("DOOM3_BFG_INSTALL"))
    if campaign not in ("base", "d3xp"):
        raise ValueError(f"Unknown Doom 3 campaign {campaign}")
    return read.Mount(install, expansion=campaign == "d3xp")


def identity(mount):
    return {name: [mount.archive(name), f"{mount.members[name][1].CRC:08x}"]
            for name in sorted(mount.used)}
