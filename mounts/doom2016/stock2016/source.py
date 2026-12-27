"""Typed read-only resource selection. Resolve loose land pages outside base/."""
from functools import cached_property
import re
import struct
from hashlib import file_digest, sha256
from pathlib import Path

from mounts.sdk.core.sources import SourceGame
from mounts.sdk.core.world import Resource
from mounts.sdk.local_paths import resolve_local_path
from tools.mods.campaign_interactables import index, payload


class Archive:
    def __init__(self, base):
        self.base = base
        entries = [e for e in index(base, "gameresources") if e[4]]
        self.physical = {e[2]: e for e in entries}
        self.logical = {(e[0].lower(), e[1]): e for e in entries}
        # Some built-in ambient events exist only in the SnapMap index.
        for e in index(base,"snap_gameresources"):
            if e[4] and e[0].lower()=="sound" and e[2] not in self.physical:
                self.physical[e[2]] = e
                self.logical.setdefault(("sound",e[1]),e)
        self.refs = {}

    @cached_property
    def banks(self):
        """Resolve SFX events against the installed XML and the actual HIRC event tables."""
        folder = self.base/"sound/soundbanks/pc"
        xml = (folder/"soundbanksinfo.xml").read_text(encoding="utf8")
        banks = {}
        for block in re.findall(r'<SoundBank [^>]*Language="SFX".*?</SoundBank>',xml,re.S):
            leaf = re.search(r"<Path>([^<]+)",block)
            if not leaf or not re.fullmatch(r"[\w.-]+\.bnk",leaf[1],re.I):
                continue
            file = folder/leaf[1]
            if not file.is_file():
                continue
            with file.open("rb") as stream:
                if struct.unpack("<4sII",stream.read(12))[::2] != (b"BKHD",113):
                    continue
                stream.seek(0)
                events = set()
                while chunk := stream.read(8):
                    kind,size = struct.unpack("<4sI",chunk)
                    if kind != b"HIRC":
                        stream.seek(size,1)
                        continue
                    payload = stream.read(size)
                    offset = 4
                    for _ in range(struct.unpack_from("<I",payload)[0]):
                        tag,n,identity = struct.unpack_from("<BII",payload,offset)
                        if tag==4:
                            events.add(identity)
                        offset += 5+n
                    if offset != size:
                        raise ValueError(f"Malformed HIRC table in {file.name}")
            for identity, name in re.findall(r'<Event Id="(\d+)" Name="([^"]+)"',block):
                if int(identity) in events:
                    banks.setdefault(name.lower(),[]).append(file.relative_to(self.base).as_posix())
        return banks

    def data(self, path):
        return payload(self.base, self.physical[path])

    def reference(self, path, role="dependency"):
        if (path, role) in self.refs:
            return self.refs[path, role]
        if re.fullmatch(r"sound/soundbanks/pc/[\w.-]+\.bnk",path,re.I):
            file = (self.base/path).resolve()
            if not file.is_relative_to(self.base.resolve()):
                raise ValueError("Invalid bank path")
            with file.open("rb") as stream:
                digest = file_digest(stream,"sha256").hexdigest()
            ref = Resource(role,path,file.stat().st_size,digest,"loose",path)
        elif path.startswith("virtualtextures/maps/game/") and path.endswith(".pages"):
            file = (self.base.parent / path).resolve()
            if not file.is_relative_to((self.base.parent / "virtualtextures/maps/game").resolve()):
                raise ValueError("Invalid loose map path")
            with file.open("rb") as stream:
                if stream.read(8) != bytes.fromhex("0699337703000000"):
                    raise ValueError(f"Invalid unique pages header for {path}")
                stream.seek(0)
                digest = file_digest(stream, "sha256").hexdigest()
            ref = Resource(role, path, file.stat().st_size, digest, "loose", path)
        else:
            row = self.physical[path]
            digest = sha256(self.data(path)).hexdigest()
            store = row[7]+(".patch" if row[6] else ".resources")
            ref = Resource(role, path, row[4], digest, store, row[1])
        self.refs[path, role] = ref
        return ref


class Stock(SourceGame):
    id = "doom2016-stock"
    title = "Installed campaign and multiplayer"

    def locate(self):
        return Path(resolve_local_path("DOOM_INSTALL"))

    def archive(self):
        return Archive(self.locate() / "base")

    def read_world(self, package, context):
        from .world import read_world
        return read_world(self.archive(), package)


SOURCE = Stock()
