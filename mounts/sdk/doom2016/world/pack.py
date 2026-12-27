"""Assemble one mod. Store local map derivatives by content outside its publishable tree."""
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path

from mounts.sdk.core import paths, cachefs
from mounts.sdk.doom2016.modfolder.authoring import engine_request
from . import acoustic, collision, decls, graphics, lighting, navigation


def derivative(digest):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Invalid derivative digest")
    return paths.shared_cache()/"module-derivatives"/digest


def module_source(recipe, key):
    """Public module root, separate from the local compiled entity list."""
    rows = ["{", " type module", " title "+json.dumps(recipe["title"]),
            " description "+json.dumps(recipe["description"]), " portals none"]
    if recipe.get("crop"):
        rows.extend([" source scene", f' scene "meshes/{key}.bmodel"'])
    else:
        rows.extend([" source stock", " map "+json.dumps(recipe["map"])])
    return "\n".join(rows+["}", ""]).encode("utf8")


def select(plan, keys):
    """Resolve only these units. Shared installed resources are deduplicated by source."""
    files, dependencies = {}, {}
    for key in dict.fromkeys(keys):
        unit = plan["modules"][key]
        for path, row in unit["files"].items():
            request = row["request"].lower()
            if request in files:
                raise ValueError(f"Multiple owners of {request}")
            files[request] = (key, path, row)
        for ref in unit["resources"]:
            name = ref["source"]
            if dependencies.setdefault(name, ref["digest"]) != ref["digest"]:
                raise ValueError(f"Conflicting provider for {name}")
    return files, dependencies


@dataclass
class Unit:
    folder: Path
    key: str
    salt: str
    family: str
    local: bool
    files: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)

    @property
    def palette(self):
        return f"map-modules/palettes/mega_blessed/{self.key}.bmodel"

    def write(self, path, data):
        data = data.encode("utf8") if isinstance(data,str) else data
        if path in self.files or not data or "\\" in path or ".." in path or Path(path).is_absolute():
            raise ValueError(f"Invalid or conflicting world asset {path}")
        digest = sha256(data).hexdigest()
        local = self.local and not path.startswith("scripts/")
        self.files[path] = dict(request=engine_request(self.salt,path),size=len(data),sha256=digest,
                                mode="derived" if local else "owned")
        if local:
            target = derivative(digest)
            if not target.exists() or sha256(target.read_bytes()).hexdigest() != digest:
                cachefs.atomic_write_bytes(target,data)
        else:
            target = self.folder/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(data)

    def alias(self, ref):
        if ref.role in ("input","external","dependency"):
            return
        path = self.palette if ref.role=="palette" else f"map-modules/{self.key}/"+ref.role.replace(
            "leaf.",self.key+".",1)
        if path in self.files:
            raise ValueError(f"Conflicting stock alias {path}")
        self.files[path] = dict(request=engine_request(self.salt,path),size=ref.size,
                                sha256=ref.digest,mode="stock",source=ref.source)

    def compile(self, scene, square):
        key = self.key
        for ref in scene.resources:
            self.alias(ref)
        names = graphics.materials(self,scene,square)
        if self.palette not in self.files:
            self.write(self.palette,graphics.model(scene.surfaces,names,scene.looks,scene))
        base = f"map-modules/{key}/"
        stem = base+key
        geo = scene.collision
        if base+"_combo/world.bcm" not in self.files:
            self.write(base+"_combo/world.bcm",
                       collision.encode(geo.solids, actor_clips=geo.actor_clips, nav_clips=geo.nav_clips))
        self.write(stem+"_floor_collision.bcm",collision.encode(geo.floors))
        bounds = scene.frame.bounds
        doors = tuple(p.bounds for p in scene.portals)
        snd = scene.acoustics
        if stem+".sbsp" not in self.files:
            self.write(stem+".sbsp",acoustic.encode(bounds,snd.nodes,snd.portals,snd.slots))
        for size in (48,96,128):
            nav = stem+f".baas_monster{size}"
            if nav not in self.files:
                self.write(nav,navigation.encode(size,bounds,doors,geo.nav_floors,geo.nav_blockers))
        if stem+".ambientsh" not in self.files:
            self.write(stem+".ambientsh",lighting.bake(scene))
        for probe in scene.probes:
            target = base+f"lightprobes/{probe.name}_compressed.bimage"
            if target not in self.files:
                self.write(target,lighting.probe_image(scene,probe))
        decls.write(self,scene,names)
        self.stats.update(bounds=bounds,portals=doors,lights=len(scene.lights),probes=len(scene.probes),
                          speakers=len(scene.speakers),emitters=len(scene.emitters),
                          movers=sum(bool(m.surfaces) for m in scene.models),
                          anchors=[asdict(a) for a in scene.anchors],floor_supports=len(geo.floors),
                          surfaces=len(scene.surfaces),flight=len(geo.flight),
                          triangles=sum(len(s.faces) for s in scene.surfaces),
                          features=[b.kind for b in scene.behaviors]+["teleporter"],**scene.evidence)
