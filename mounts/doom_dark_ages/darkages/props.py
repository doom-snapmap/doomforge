"""Build a SnapMap+ mod pack of static, posed, and animated props from Dark Ages assets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.decl import decltext
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import materials, model as static_cook, render_preview, rig
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.gore import AtlasOverflow
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.static_model import StaticSurface, lod0 as load_static_lod0
from mounts.sdk.doom2016.anim import editor as editor_anim
from mounts.sdk.doom2016.anim.anim_r1 import MAX_PLAYBACK_JOINTS, encode_r1_to_2016, require_playback_joints
from mounts.sdk.doom2016.image import bimage, gui
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model import bmodel


ICONS_ROOT = Path(__file__).resolve().parents[3] / ".local" / "icons"
DEFAULT_PROP_ICON = "textures/guis/snapmaps/entity_icons/prop/prop_base"
_PREVIEW_IMAGE_RE = re.compile(r'(\bpreviewImage\s*=\s*")[^"]*(";)')
_EDIT_OPEN_RE = re.compile(r"(\bedit\s*=\s*\{\s*\r?\n)")


STOCK_TABS = {
    "props": "#str_snapentity_category_props",
    "hell_props": "#str_snapentity_category_hell_props",
    "custom": "snapmap-plus/custom",
}

_SKIP_MATERIALS = frozenset({
    "_geodecal",
    "art/design/gameplay/nodraw",
})

_MAX_EDITOR_BOX = 1024.0


@dataclass(frozen=True)
class PropAnim:
    id: str
    label: str
    source_anim: str
    loop: bool = True


@dataclass(frozen=True)
class Attachment:
    source_model: str
    offset: tuple[float, float, float] = (0., 0., 0.)
    angles: tuple[float, float, float] = (0., 0., 0.)
    scale: float = 1.


@dataclass(frozen=True)
class PanoramaWindow:
    """A 2:1 panorama embedded in a 2:1 texture. All coordinates are normalized."""
    left: float
    top: float
    span: float
    yaw_degrees: float = 0.

    def __post_init__(self):
        if not (0 <= self.left < 1 and 0 <= self.top < 1 and 0 < self.span <= 1 - self.top
                and np.isfinite(self.yaw_degrees)):
            raise SourceError("Invalid panorama window bounds or yaw.")

    def sample(self, source):
        height, width = source.shape[:2]
        rows = round(height * self.span)
        top = round(height * self.top)
        if rows < 2 or top + rows > height:
            raise SourceError("The mounted mip is too small for the panorama window.")
        columns = 2 * rows
        shift = round(columns * self.yaw_degrees / 360.)
        x = round(width * self.left) + (np.arange(columns) + shift) % columns
        return np.take(source[top:top + rows], x, axis=1, mode="wrap")


@dataclass(frozen=True)
class Sky:
    id: str
    name: str
    description: str
    faces: dict[str, Path]
    resource_group: str | None = None
    source_image: str | None = None
    side: int = 512
    exposure: float = 1.
    panorama_window: PanoramaWindow | None = None


@dataclass(frozen=True)
class PropEntry:
    id: str
    name: str
    description: str
    kind: str  # "static" | "posed_static" | "animated" | "fx"
    resource_group: str
    source_model: str
    tab: str = "cosmic-props"
    base_tile: str | None = None
    scale: float = 1.0
    solid: bool = True
    cast_shadows: bool = True
    pose_anim: str | None = None
    animations: tuple[PropAnim, ...] = ()
    sound_pickup: str = "play_sfx_snapmaps_pickupobject"
    sound_putdown: str = "play_sfx_snapmaps_putdownobject"
    surface_type: str = "surftype_stone"
    attachments: tuple[Attachment, ...] = ()
    particles: tuple[str, ...] = ()
    fx_size: tuple[float, float, float] = (128., 128., 128.)
    base_anchor: bool = False
    particle_offset: tuple[float, float, float] = (0., 0., 0.)  # local metres before prop scale
    particle_angles: tuple[float, float, float] = (0., 0., 0.)  # local pitch, yaw, roll


@dataclass(frozen=True)
class PropPackSpec:
    id: str
    name: str
    description: str
    source_game: str
    tabs: dict[str, str]
    props: tuple[PropEntry, ...]
    salt: str | None = None
    skies: tuple[Sky, ...] = ()


def _vector(value, field):
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or not all(isinstance(v, (int, float)) and np.isfinite(v) for v in value)):
        raise SourceError(f"{field} needs three finite coordinates.")
    return tuple(map(float, value))


def _scale(value):
    scale = float(value)
    if not np.isfinite(scale) or scale <= 0:
        raise SourceError("A prop or attachment scale must be positive and finite.")
    return scale


def _check_description(entry):
    from tools.mods.campaign_tile_descriptions import check

    problems = check(entry["description"])
    technical = re.search(r"\b(mesh(?:es)?|models?|props?|entit(?:y|ies)|prefabs?|decls?|md6\w*|lwo|fx|shaders?|"
                          r"collision|clipmodels?|ports?|dark ages)\b", entry["description"], re.I)
    if technical:
        problems.append(f"technical word {technical[0]!r}")
    if problems:
        raise SourceError(f"{entry['id']}: {', '.join(problems)}")


def load_prop_pack(path: Path) -> PropPackSpec:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    tabs = dict(data.get("tabs") or {})
    entries = []
    seen_ids = set()
    skies = []
    for raw in [*data.get("props", []), *data.get("skyboxes", [])]:
        pid = raw["id"]
        if not re.fullmatch(r"[a-z0-9_-]+", pid):
            raise SourceError(f"Invalid entry id {pid!r} in {path}")
        if pid in seen_ids:
            raise SourceError(f"Duplicate prop id {pid!r} in {path}")
        seen_ids.add(pid)
        _check_description(raw)
    for raw in data.get("skyboxes", []):
        faces = raw.get("faces", {})
        source = raw.get("source_image")
        if source and (faces or not raw.get("resource_group")):
            raise SourceError(f"{raw['id']}: use a grouped panorama or six separate faces.")
        if not source and set(faces) != set(bimage.CUBE_FACES):
            raise SourceError(f"{raw['id']} needs the six native cube faces.")
        side = raw.get("side", 512)
        if not isinstance(side, int) or side < 4 or side & (side - 1):
            raise SourceError(f"{raw['id']}: cube face size must be a power of two.")
        window = raw.get("panorama_window")
        if window is not None and not source:
            raise SourceError(f"{raw['id']}: a panorama window requires a source image.")
        skies.append(Sky(raw["id"], raw["name"], raw["description"],
                         {k: Path(path).parent / f for k, f in faces.items()},
                         raw.get("resource_group"), source, side, _scale(raw.get("exposure", 1)),
                         PanoramaWindow(**window) if window is not None else None))
    for raw in data.get("props", []):
        pid = raw["id"]
        attachments = tuple(Attachment(a["source_model"], _vector(a.get("offset", (0,)*3), "offset"),
                                       _vector(a.get("angles", (0,)*3), "angles"), _scale(a.get("scale", 1)))
                            for a in raw.get("attachments", []))
        if attachments and raw["kind"] != "static":
            raise SourceError(f"{pid}: static attachments need a static parent.")
        emitter = raw["kind"] == "fx"
        names = raw.get("particles", [])
        if not isinstance(names, list) or any(not isinstance(n, str) or not n.strip() for n in names):
            raise SourceError(f"{pid}: particles must be a list of particle names.")
        if emitter and not names:
            raise SourceError(f"{pid}: name at least one particle for the emitter.")
        fx_size = _vector(raw.get("fx_size", (128,)*3), "fx_size")
        if min(fx_size) <= 0:
            raise SourceError(f"{pid}: fx_size values must be positive.")
        anims = tuple(
            PropAnim(
                id=a["id"],
                label=a["label"],
                source_anim=a["source_anim"],
                loop=bool(a.get("loop", True)),
            )
            for a in (raw.get("animations") or [])
        )
        entries.append(PropEntry(
            id=pid,
            name=raw["name"],
            description=raw["description"],
            kind=raw["kind"],
            resource_group=raw["resource_group"],
            source_model="" if emitter else raw["source_model"],
            tab=raw.get("tab", next(iter(tabs), "hell_props")),
            base_tile=raw.get("base_tile"),
            scale=_scale(raw.get("scale", 1.0)),
            solid=bool(raw.get("solid", raw["kind"] in {"static", "posed_static"})),
            cast_shadows=bool(raw.get("cast_shadows", not emitter)),
            pose_anim=raw.get("pose_anim"),
            animations=anims,
            sound_pickup=raw.get("sound_pickup", "play_sfx_snapmaps_pickupobject"),
            sound_putdown=raw.get("sound_putdown", "play_sfx_snapmaps_putdownobject"),
            surface_type=raw.get("surface_type", "surftype_stone"),
            attachments=attachments,
            particles=tuple(names),
            fx_size=fx_size,
            base_anchor=bool(raw.get("base_anchor", False)),
            particle_offset=_vector(raw.get("particle_offset", (0,)*3), "particle_offset"),
            particle_angles=_vector(raw.get("particle_angles", (0,)*3), "particle_angles"),
        ))
    return PropPackSpec(
        id=data["id"],
        name=data["name"],
        description=data.get("description", ""),
        source_game=data.get("source_game", "doom-the-dark-ages"),
        tabs=tabs,
        props=tuple(entries),
        salt=data.get("salt"),
        skies=tuple(skies),
    )


def _find_static_model(catalog, source_model: str):
    exact = catalog.find("model", source_model)
    if exact is not None:
        return exact
    prefix = source_model.casefold()
    matches = sorted(
        (name, asset) for (kind, name), asset in catalog.assets.items()
        if kind == "model" and (name == prefix or name.startswith(prefix + "$"))
    )
    if not matches:
        raise SourceError(f"Static model {source_model!r} is not mounted in this resource group.")
    for name, asset in matches:
        if "vpaint_variants" not in name:
            return asset
    return matches[0][1]


def _origin_blockout_cube(draw):
    """Recognize the small six-face red design marker at the source model pivot."""
    if draw.material.casefold() != "art/design/blockout/red_01" or len(draw.indices) != 36:
        return False
    triangles = draw.positions[draw.indices].reshape(12, 3, 3)
    # The three independently quantized mounted meshes agree to 0.2 mm at the corners.
    if not np.allclose(abs(triangles), .16165, rtol=0, atol=.001):
        return False
    corners = np.sign(triangles)
    if len(np.unique(corners.reshape(-1, 3), axis=0)) != 8:
        return False
    for axis in range(3):
        for side in (-1, 1):
            faces = corners[np.all(corners[:, :, axis] == side, axis=1)]
            if len(faces) != 2 or len(np.unique(faces.reshape(-1, 3), axis=0)) != 4:
                return False
    return True


def _filter_render_surfaces(surfaces):
    kept = tuple(s for s in surfaces if s.material.casefold() not in _SKIP_MATERIALS)
    # A standalone blockout prop is intentional. Only discard a witnessed marker alongside real art.
    if len(kept) > 1:
        art = tuple(draw for draw in kept if not _origin_blockout_cube(draw))
        kept = art or kept
    if not kept:
        raise SourceError("No visible surfaces remain after removing non-rendering materials.")
    for draw in kept:
        points = draw.positions[draw.indices].reshape(-1, 3, 3)
        area = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
        if not np.isfinite(points).all() or not np.any(area):
            raise SourceError(f"{draw.name}: expected a finite, non-degenerate visible surface.")
    return kept


def _bounds_size_from_points(lo, hi) -> tuple[float, float, float]:
    ext = np.clip((hi - lo) * UNITS_PER_METRE, 16.0, _MAX_EDITOR_BOX)
    return (round(float(ext[0]), 2), round(float(ext[1]), 2), round(float(ext[2]), 2))


def _bounds_size(surfaces, scale: float = 1.0) -> tuple[float, float, float]:
    lo = np.min([s.positions.min(axis=0) for s in surfaces], axis=0) * scale
    hi = np.max([s.positions.max(axis=0) for s in surfaces], axis=0) * scale
    return _bounds_size_from_points(lo, hi)


def _prop_motion(catalog, skeleton, surfaces, anim):
    """Keep shot motion relative to its first visible pose, including unkeyed origin joints."""
    asset = catalog.find("anim", anim.source_anim)
    if asset is None:
        raise SourceError(f"Animation {anim.source_anim!r} is not mounted.")
    clip = render_preview._remap_source_motion(catalog, skeleton, read_animation(catalog, asset), anim.source_anim)
    lo, hi = render_preview.visible_bounds(skeleton, surfaces, clip)
    if not np.isfinite([lo, hi]).all() or np.count_nonzero(hi - lo > 1e-6) < 2:
        raise SourceError(f"{anim.source_anim}: frame zero has no visible area.")
    delta = np.zeros(3)
    if anim.source_anim.casefold().startswith("md6/cinematics/"):
        roots = [i for i, parent in enumerate(skeleton.parents) if parent < 0]
        if len(roots) != 1:
            raise SourceError(f"{anim.source_anim}: expected a single cinematic root.")
        root = roots[0]
        delta = -(lo + hi) / 2
        children = [i for i, parent in enumerate(skeleton.parents) if parent == root]
        root_weighted = any(np.any((surface.joints == root) & (surface.weights > 0)) for surface in surfaces)
        stationary_axes = all(root not in channel for channel in clip.joint_maps[4:6])
        if children and stationary_axes and not root_weighted:
            # AnimWeb consumes the origin joint as motion. Keep the placement
            # correction on the pose joints, where it survives native playback.
            rotation, scale, translation = render_preview._first_controls(skeleton, clip)
            axes = render_preview._pose(skeleton, rotation, scale, translation)[root, :3, :3]
            local_delta = np.linalg.solve(axes, delta / UNITS_PER_METRE)
            for child in children:
                clip = clip.translate_joint(child, skeleton.translations[child], local_delta)
        else:
            clip = clip.translate_root(root, skeleton.translations[root], delta / UNITS_PER_METRE)
        lo, hi = render_preview.visible_bounds(skeleton, surfaces, clip)
        if not np.allclose(lo + hi, 0, atol=.01):
            raise SourceError(f"{anim.source_anim}: failed to center frame zero.")
        # The shot's stored culling box may be in the set's axes. Enclose the actual local poses.
        bounds = np.concatenate(render_preview.visible_bounds(skeleton, surfaces, clip, all_frames=True))
        bounds = tuple((bounds + np.repeat([-1., 1.], 3)) / UNITS_PER_METRE)
        clip = replace(clip, bounds=bounds, local_bounds=bounds)
    return clip, lo, hi, delta


def _attachment_surfaces(catalog, attachment):
    """Source metres and pitch/yaw/roll in degrees. Parent scale applies after the local transform."""
    pitch, yaw, roll = np.radians(attachment.angles)
    cp, cy, cr = np.cos([pitch, yaw, roll])
    sp, sy, sr = np.sin([pitch, yaw, roll])
    rotation = (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @
                np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]]) @
                np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))
    asset = _find_static_model(catalog, attachment.source_model)
    for s in _filter_render_surfaces(load_static_lod0(catalog, asset)):
        yield replace(s, positions=(s.positions @ rotation.T)*attachment.scale + attachment.offset,
                      normals=s.normals @ rotation.T)


def _scale_surfaces(surfaces, scale: float):
    if abs(scale - 1.0) < 1e-6:
        return surfaces
    return tuple(replace(s, positions=s.positions * scale) for s in surfaces)


def _pose_rigged_surfaces(catalog, model_name: str, pose_anim: str | None, scale: float):
    definition, mesh_path = model_binding(catalog, model_name)
    mesh_asset = catalog.find("baseModel", mesh_path) if mesh_path else None
    if mesh_asset is None:
        raise SourceError(f"Rigged model {model_name!r} has no mounted baseModel.")
    skeleton, draws = load_rigged_lod0(catalog, mesh_asset)
    surfaces = _filter_render_surfaces(default_surfaces(draws, definition.decode("utf-8-sig")))
    if not surfaces:
        raise SourceError(f"Rigged model {model_name!r} has no default visible surfaces.")
    if pose_anim:
        anim_asset = catalog.find("anim", pose_anim)
        if anim_asset is None:
            raise SourceError(f"Pose animation {pose_anim!r} for {model_name!r} is not mounted.")
        clip = read_animation(catalog, anim_asset)
        clip = render_preview._remap_source_motion(catalog, skeleton, clip, pose_anim)
        skin = render_preview.first_skin(skeleton, clip)
        posed = []
        for draw in surfaces:
            weights = np.asarray(draw.weights, dtype=np.float64)
            wsum = weights.sum(axis=1, keepdims=True)
            weights = np.divide(weights, wsum, out=np.zeros_like(weights), where=wsum > 0)
            joints = draw.joints
            hom = np.column_stack((draw.positions, np.ones(len(draw.positions))))
            pts = np.einsum("nwc,nwdc->nd", hom[:, None, :] * weights[:, :, None], skin[joints])
            rot = skin[joints, :, :3]
            nrm = np.einsum("nwc,nwdc->nd", draw.normals[:, None, :] * weights[:, :, None], rot)
            nlen = np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm = np.divide(nrm, nlen, out=np.zeros_like(nrm), where=nlen > 0)
            posed.append(StaticSurface(draw.name, draw.material, pts * scale, nrm, draw.uvs, draw.indices))
        return tuple(posed)
    return tuple(
        StaticSurface(s.name, s.material, s.positions * scale, s.normals, s.uvs, s.indices)
        for s in surfaces
    )


def _prop_md6def(mesh_rel: str, clips: list[tuple[str, str]]) -> str:
    alias_lines = []
    for alias_name, clip_rel in clips:
        alias_lines.append(
            "\t\talias {\n"
            f'\t\t\tname "{alias_name}"\n'
            "\t\t\tflags {\n"
            "\t\t\t\tforceLoad\n"
            "\t\t\t}\n"
            f'\t\t\tanim "{clip_rel}"\n'
            "\t\t}\n"
        )
    return (
        "{\n"
        "\tinit {\n"
        f'\t\tmesh "{mesh_rel}"\n'
        "\t\toffset ( 0 0 0 )\n"
        "\t\tcalcRefBoundsFromJoints 0\n"
        "\t}\n"
        "\tuserProps {\n\t}\n"
        "\tjointGroups {\n\t}\n"
        "\tevents {\n\t}\n"
        "\taliases {\n"
        + "".join(alias_lines)
        + "\t}\n"
        + editor_anim.md6def_tail()
        + "}\n"
    )


def _animated_animweb(md6_author: str, anim_specs: list[tuple[str, str, bool]], *, editor_states: bool) -> str:
    """Build a valid DOOM 2016 animWeb with one node per animation and optional editor states."""
    states = [a_id for a_id, _, _ in anim_specs]
    if editor_states:
        for s in editor_anim.STATES:
            if s not in states:
                states.append(s)

    def node_block(name: str, alias: str, loop: bool, x: int, y: int, edges: list[tuple[str, bool]]):
        wrap = "WRAP_REPEAT" if loop else "WRAP_CLAMP"
        edge_txt = "".join(editor_anim._edge(to, end) for to, end in edges)
        # Keep randomStart on Play subwebs so ambient props de-synchronize in game,
        # but omit it on Editor preview subwebs so studio icon capture starts deterministically
        # at frame 0 on every load when paired with editor_anim_freeze.
        rand_start = "\t\t\t\t\t\t\t\trandomStart\n" if (loop and not editor_states) else ""
        return (
            f'\t\t\tnode "{name}" {{\n'
            "\t\t\t\tprops {\n"
            "\t\t\t\t\tdelta DELTA_DEFAULT\n"
            f"\t\t\t\t\tpos ( {x} {y} 0 )\n"
            "\t\t\t\t}\n"
            "\t\t\t\tblendTrees {\n"
            "\t\t\t\t\ttree {\n"
            "\t\t\t\t\t\tmodelIndex 0\n"
            '\t\t\t\t\t\tblendEq "anim0"\n'
            "\t\t\t\t\t\tanims {\n"
            "\t\t\t\t\t\t\talias {\n"
            f'\t\t\t\t\t\t\t\tname "{alias}"\n'
            + rand_start
            + f"\t\t\t\t\t\t\t\twrap {wrap}\n"
            "\t\t\t\t\t\t\t}\n"
            "\t\t\t\t\t\t}\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\tedges {\n"
            + edge_txt
            + "\t\t\t\t}\n"
            "\t\t\t}\n"
        )

    out = [
        "{\n"
        "\tprops {\n"
        "\t\tgridSize 32\n\t\tsnapToGrid 1\n\t\tshowGrid 1\n\t\talwaysShowIntraSubwebLinks 1\n"
        "\t\tdefaultBlendOutWindow 10\n\t\tdefaultBlendDuration 10\n\t\tdefaultBlendType BLEND_EASEIN_EASEOUT\n"
        f'\t\tmodelInfos {{\n\t\t\t"{md6_author}" ""\n\t\t}}\n'
        "\t}\n"
        "\tlayers {\n\t}\n"
        "\tstates {\n"
    ]
    for s in states:
        out.append(f'\t\tstate "{s}" {{\n\t\t}}\n')
    out.append("\t}\n\tscalars {\n\t}\n\tsubWebs {\n")

    if editor_states:
        default_alias = anim_specs[0][1]
        out.append(
            '\t\tsubWeb "editor" {\n'
            "\t\t\tprops {\n\t\t\t\tcolor ( 0 1 0.06 1 )\n\t\t\t\thub 0\n\t\t\t\tvisible 1\n\t\t\t}\n"
        )
        for i, s in enumerate(editor_anim.STATES):
            wrap_mode, _, edges = editor_anim._NODES[s]
            out.append(node_block(s, default_alias, wrap_mode == "WRAP_REPEAT", -256 + 160 * i, -192, list(edges)))
        out.append("\t\t}\n")

    out.append(
        '\t\tsubWeb "ambient" {\n'
        "\t\t\tprops {\n\t\t\t\tcolor ( 0.2 0.8 1 1 )\n\t\t\t\thub 0\n\t\t\t\tvisible 1\n\t\t\t}\n"
    )
    all_ids = [a_id for a_id, _, _ in anim_specs]
    for i, (a_id, alias, loop) in enumerate(anim_specs):
        edges = [(other, False) for other in all_ids if other != a_id]
        out.append(node_block(a_id, alias, loop, -256 + 192 * i, 128, edges))
    out.append("\t\t}\n")
    out.append("\t}\n}\n")
    return "".join(out)


def _anim_inspector_decl(prop_id: str, anims: tuple[PropAnim, ...], string_keys: dict[str, str]) -> str:
    play_web = f"decls/animweb/props/{prop_id}_play"
    ed_web = f"decls/animweb/props/{prop_id}_editor"
    items = []
    for idx, anim in enumerate(anims):
        skey = f"{prop_id}_anim_{anim.id}"
        string_keys[skey] = anim.label
        items.append(
            f"\t\t\titem[{idx}] = {{\n"
            f'\t\t\t\tdisplayName = "#str_{skey}";\n'
            f'\t\t\t\tpreviewValue = "{ed_web}/ambient/{anim.id}";\n'
            f'\t\t\t\tvalue = "{play_web}/ambient/{anim.id}";\n'
            "\t\t\t}\n"
        )
    return (
        "{\n"
        "\tedit = {\n"
        "\t\tanimWebPathList = {\n"
        f"\t\t\tnum = {len(items)};\n"
        + "".join(items)
        + "\t\t}\n"
        "\t}\n"
        "}\n"
    )


def _static_entity_decl(prop: PropEntry, bounds=None) -> str:
    entity = decltext.Node("", children=[])
    entity.set("class", '"idProp_Coop"')
    edit = entity.ensure("edit")
    if prop.particles:
        edit.set("fxDecl", decltext.quote(f"effects/{prop.id}"))
    render = edit.ensure("renderModelInfo")
    render.set("model", decltext.quote(f"meshes/{prop.id}.lwo"))
    if not prop.cast_shadows:
        render.set("noShadows", "true")
    if prop.solid:
        if bounds is None:
            raise ValueError(f"{prop.id}: a solid prop requires cooked mesh bounds")
        lo, hi = (np.asarray(v, dtype=float) for v in bounds)
        if not np.all(np.isfinite([lo, hi])) or np.any(hi < lo):
            raise ValueError(f"{prop.id}: invalid cooked mesh bounds")
        size = np.maximum(hi - lo, 1.0)
        offset = (lo + hi) / 2
        offset[2] -= size[2] / 2
        clip = edit.ensure("clipModelInfo")
        clip.set("type", '"CLIPMODEL_BOX"')
        for key, values in (("size", size), ("offset", offset)):
            vector = clip.ensure(key)
            for axis, value in zip("xyz", values):
                vector.set(axis, f"{value:.6f}")
        clip.set("ignoreUnfixCollisionOffsetBug", "true")
        edit.set("dynamicObstacle", "true")
        edit.set("forceContentSolidOnSpawn", "true")
    else:
        edit.set("isSolid", "false")
    return decltext.write(entity)


def pack_icons_dir(pack_id: str, icons_root: Path | None = None) -> Path:
    """Default directory holding pre-rendered `<prop.id>.bimage` icons for a prop pack."""
    return Path(icons_root or ICONS_ROOT) / pack_id


def icon_material_name(prop_id: str) -> str:
    """Format-2 author material name for a prop's Toybox icon."""
    return f"materials/icons/{prop_id}"


def validate_icon_bimage(blob: bytes, label: str = "icon") -> None:
    """Verify a pre-rendered Toybox icon is a 256x256 BC3 BIM-v7 image."""
    parsed = bimage.parse(blob)
    if (parsed.texture_type == bimage.TEXTURE_TYPE_CUBIC or parsed.width != 256 or parsed.height != 256
            or parsed.fmt != bimage.FMT_BC3 or not parsed.mips):
        raise ValueError(
            f"{label}: expected 256x256 BC3 .bimage with at least one mip, "
            f"got {parsed.width}x{parsed.height} fmt={parsed.fmt} mips={len(parsed.mips)}"
        )


def write_prop_icon(mod_root: Path, prop_id: str, blob: bytes) -> str:
    """Write a prop's format-2 `.bimage` and GUI material decl into `mod_root`; return the material name."""
    validate_icon_bimage(blob, prop_id)
    img_path = Path(mod_root) / "images" / "icons" / f"{prop_id}.bimage"
    mat_path = Path(mod_root) / "materials" / "icons" / f"{prop_id}.decl"
    img_path.parent.mkdir(parents=True, exist_ok=True)
    mat_path.parent.mkdir(parents=True, exist_ok=True)
    img_path.write_bytes(blob)
    mat_path.write_text(gui.material_decl(f"images/icons/{prop_id}.tga"), encoding="utf-8")
    return icon_material_name(prop_id)


def _rewrite_template_preview_image(text: str, icon_material: str) -> str:
    """Set or replace `previewImage` inside a tile template's `edit` block."""
    new, count = _PREVIEW_IMAGE_RE.subn(lambda m: m.group(1) + icon_material + m.group(2), text)
    if count == 1:
        return new
    if count > 1:
        raise ValueError(f"Expected at most one previewImage in template, found {count}")
    new, inserted = _EDIT_OPEN_RE.subn(
        lambda m: m.group(1) + f'\t\tpreviewImage = "{icon_material}";\n',
        text,
        count=1,
    )
    if inserted != 1:
        raise ValueError("Could not locate `edit = {` block in tile template to insert previewImage")
    return new


def _static_template_decl(
    prop: PropEntry,
    size: tuple[float, float, float],
    *,
    icon_material: str | None = None,
) -> str:
    sx, sy, sz = size
    base = prop.base_tile or ("fx/fx_base" if prop.kind == "fx" else "prop/prop_base_hell")
    preview_line = f'\t\tpreviewImage = "{icon_material}";\n' if icon_material else ""
    return (
        "{\n"
        f'\tinherit = "{base}";\n'
        "\tedit = {\n"
        + preview_line
        + "\t\trenderInfo = {\n"
        f"\t\t\tcastShadows = {'true' if prop.cast_shadows else 'false'};\n"
        "\t\t\tsize = {\n"
        f"\t\t\t\tx = {sx};\n"
        f"\t\t\t\ty = {sy};\n"
        f"\t\t\t\tz = {sz};\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\teventInfo = {\n"
        f'\t\t\tselectedEvent = {{\n\t\t\t\tsound = "{prop.sound_pickup}";\n\t\t\t}}\n'
        f'\t\t\tplacedEvent = {{\n\t\t\t\tsound = "{prop.sound_putdown}";\n\t\t\t}}\n'
        "\t\t}\n"
        "\t}\n"
        "}\n"
    )


def _animated_snap_entity_index(salt: str, prop_id: str) -> int:
    """Stable per-prop snapEntityIndex so idSnapMapAction_Echo_Play never cross-talks across prop types."""
    digest = hashlib.sha256(f"{salt}:{prop_id}".encode("utf-8")).digest()
    return 100_000 + (int.from_bytes(digest[:4], "little") % 900_000_000)


def _animated_entity_decl(prop: PropEntry, salt: str = "") -> str:
    play_web = f"decls/animweb/props/{prop.id}_play"
    first_anim = prop.animations[0].id
    shadows = "\t\t\tnoShadows = true;\n" if not prop.cast_shadows else ""
    snap_idx = _animated_snap_entity_index(salt, prop.id)
    return (
        "{\n"
        '\tclass = "idAnimated_AnimWeb_Coop";\n'
        "\tedit = {\n"
        + (f'\t\tfxDecl = "effects/{prop.id}";\n' if prop.particles else "")
        + "\t\tflags = {\n"
        "\t\t\tnoknockback = true;\n"
        "\t\t}\n"
        "\t\trenderModelInfo = {\n"
        f'\t\t\tmodel = "meshes/{prop.id}.md6";\n'
        + shadows
        + "\t\t}\n"
        "\t\tanimWebParms = {\n"
        f'\t\t\twebDecl = "{play_web}";\n'
        f'\t\t\tinitialWebNode = "{play_web}/ambient/{first_anim}";\n'
        "\t\t}\n"
        "\t\tactivateThinks = true;\n"
        f'\t\tinitialAnimWebPath = "{play_web}/ambient/{first_anim}";\n'
        f"\t\tsnapEntityIndex = {snap_idx};\n"
        "\t}\n"
        "}\n"
    )


def _animated_set_anim_entity_decl(prop: PropEntry) -> str:
    play_web = f"decls/animweb/props/{prop.id}_play"
    first_anim = prop.animations[0].id
    return (
        "{\n"
        '\tinherit = "snapmaps/action/input_base";\n'
        '\tclass = "idSnapMapAction_Echo_Play";\n'
        "\teditorVars {\n"
        "\t\tplaceable = false;\n"
        "\t}\n"
        "\tedit = {\n"
        f'\t\tanimWebPath = "{play_web}/ambient/{first_anim}";\n'
        "\t}\n"
        "}\n"
    )


def _animated_set_anim_sedef_decl(prop: PropEntry) -> str:
    return (
        "{\n"
        '\tinherit = "action/input_base";\n'
        "\tedit = {\n"
        '\t\tpreviewImage = "textures/guis/snapmaps/entity_icons/action/echo/set_anim";\n'
        '\t\tdisplayNameTag = "#str_snapentity_action_echo_set_anim";\n'
        '\t\tdisplayDescriptionTag = "#str_snapentity_action_echo_set_anim_disp_desc";\n'
        f'\t\tentityDef = "entities/actions/{prop.id}_set_anim";\n'
        "\t\trenderInfo = {\n"
        '\t\t\tmodelIcon = "textures/guis/snapmaps/model_icons/action/echo/set_anim";\n'
        "\t\t}\n"
        "\t\tfxInfo = {\n"
        '\t\t\tstartCondition = "FX_NONE";\n'
        "\t\t}\n"
        "\t\tpropertySheets = {\n"
        "\t\t\titem[0] = {\n"
        "\t\t\t\tproperties = {\n"
        "\t\t\t\t\tnum = 3;\n"
        "\t\t\t\t\titem[2] = {\n"
        '\t\t\t\t\t\tpath = "animWebPath";\n'
        '\t\t\t\t\t\tdisplayNameTag = "#str_snapproperty_anim_web_path";\n'
        '\t\t\t\t\t\tdescriptionTag = "#str_snapproperty_anim_web_path_desc";\n'
        f'\t\t\t\t\t\tinspector = "decls/snappropertyinspector_animwebpath/props/{prop.id}_anim";\n'
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "}\n"
    )


def _animated_template_decl(
    prop: PropEntry,
    size: tuple[float, float, float],
    *,
    icon_material: str | None = None,
) -> str:
    sx, sy, sz = size
    ed_web = f"decls/animweb/props/{prop.id}_editor"
    preview_image = icon_material or DEFAULT_PROP_ICON
    anim_sheet_item = ""
    prop_count = 2
    inputs = [
        "action/utils/hide",
        "action/utils/show",
        "action/utils/remove",
        "action/utils/set_poi",
        "action/utils/remove_poi",
    ]
    if len(prop.animations) > 1:
        prop_count = 3
        anim_sheet_item = (
            "\t\t\t\t\titem[2] = {\n"
            '\t\t\t\t\t\tpath = "initialAnimWebPath";\n'
            '\t\t\t\t\t\tdisplayNameTag = "#str_snapproperty_echo_initial_anim";\n'
            '\t\t\t\t\t\tdescriptionTag = "#str_snapproperty_echo_initial_anim_desc";\n'
            f'\t\t\t\t\t\tinspector = "decls/snappropertyinspector_animwebpath/props/{prop.id}_anim";\n'
            "\t\t\t\t\t}\n"
        )
        inputs.append(f"decls/snapeditorentitydef/actions/{prop.id}_set_anim")
    input_lines = "".join(f'\t\t\titem[{i}] = "{inp}";\n' for i, inp in enumerate(inputs))
    return (
        "{\n"
        "\tedit = {\n"
        f'\t\tpreviewImage = "{preview_image}";\n'
        '\t\tmetaCategoryNameTag = "#str_snapentity_metacategory_toybox";\n'
        '\t\tcategoryNameTag = "#str_snapentity_category_hell_props";\n'
        '\t\tshowOnSpawnPath = "showOnStart";\n'
        '\t\tnetworkStaticPath = "isNetworkStatic";\n'
        '\t\tplacementFlags = "SNAP_ENTITY_PLACE_AIR_UNALIGNED";\n'
        "\t\trenderInfo = {\n"
        "\t\t\talwaysDrawLabel = false;\n"
        f"\t\t\tcastShadows = {'true' if prop.cast_shadows else 'false'};\n"
        "\t\t\tsize = {\n"
        f"\t\t\t\tx = {sx};\n"
        f"\t\t\t\ty = {sy};\n"
        f"\t\t\t\tz = {sz};\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\teventInfo = {\n"
        f'\t\t\tanimWebDecl = "{ed_web}";\n'
        f'\t\t\tselectedEvent = {{\n\t\t\t\tsound = "{prop.sound_pickup}";\n\t\t\t}}\n'
        f'\t\t\tplacedEvent = {{\n\t\t\t\tsound = "{prop.sound_putdown}";\n\t\t\t}}\n'
        "\t\t}\n"
        "\t\tflags = {\n"
        "\t\t\tallowsDecals = true;\n"
        "\t\t\tisProp = true;\n"
        "\t\t}\n"
        "\t\tpropertySheets = {\n"
        "\t\t\tnum = 1;\n"
        "\t\t\titem[0] = {\n"
        "\t\t\t\tproperties = {\n"
        f"\t\t\t\t\tnum = {prop_count};\n"
        "\t\t\t\t\titem[0] = {\n"
        '\t\t\t\t\t\tpath = "displayName";\n'
        '\t\t\t\t\t\tdisplayNameTag = "#str_snapproperty_variable_name";\n'
        '\t\t\t\t\t\tdescriptionTag = "#str_snapproperty_variable_name_desc";\n'
        '\t\t\t\t\t\tinspector = "display_name_inspector";\n'
        "\t\t\t\t\t}\n"
        "\t\t\t\t\titem[1] = {\n"
        '\t\t\t\t\t\tpath = "showOnStart";\n'
        '\t\t\t\t\t\tdisplayNameTag = "#str_snapproperty_visible";\n'
        '\t\t\t\t\t\tdescriptionTag = "#str_snapproperty_visible_desc";\n'
        '\t\t\t\t\t\tinspector = "show_on_spawn_inspector";\n'
        "\t\t\t\t\t}\n"
        + anim_sheet_item
        + "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tlimits = {\n"
        "\t\t\teditorModels = 1;\n"
        "\t\t\trenderModels = 1;\n"
        "\t\t\tmemory = {\n"
        "\t\t\t\tgeneralMemoryKB = 80;\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tinputs = {\n"
        f"\t\t\tnum = {len(inputs)};\n"
        + input_lines
        + "\t\t}\n"
        "\t}\n"
        "}\n"
    )


def _load_group_item(catalog, prop: PropEntry):
    if prop.kind == "animated":
        definition, mesh_path = model_binding(catalog, prop.source_model)
        mesh_asset = catalog.find("baseModel", mesh_path) if mesh_path else None
        if mesh_asset is None:
            raise SourceError(f"Animated prop {prop.id} ({prop.source_model}) has no mounted baseModel.")
        skeleton, draws = load_rigged_lod0(catalog, mesh_asset)
        if len(skeleton.joint_names) > MAX_PLAYBACK_JOINTS:
            raise SourceError(
                f"Animated prop {prop.id} has {len(skeleton.joint_names)} joints (max {MAX_PLAYBACK_JOINTS}); "
                "use kind='posed_static'."
            )
        surfaces = _filter_render_surfaces(default_surfaces(draws, definition.decode("utf-8-sig")))
        if not surfaces:
            raise SourceError(f"Animated prop {prop.id} has no visible surfaces in its default mesh kit.")
        if not prop.animations:
            raise SourceError(f"Animated prop {prop.id} needs at least one animation entry.")
        return (skeleton, surfaces)
    if prop.kind == "posed_static":
        return (None, _pose_rigged_surfaces(catalog, prop.source_model, prop.pose_anim, prop.scale))
    if prop.kind == "static":
        asset = _find_static_model(catalog, prop.source_model)
        surfaces = _filter_render_surfaces(load_static_lod0(catalog, asset))
        surfaces += tuple(s for a in prop.attachments for s in _attachment_surfaces(catalog, a))
        if prop.base_anchor:
            # World-authored locations can be kilometres from the pivot. Translate
            # the completed assembly once, preserving all relative positions.
            low = np.min([s.positions.min(0) for s in surfaces], axis=0)
            high = np.max([s.positions.max(0) for s in surfaces], axis=0)
            anchor = (low + high) / 2
            anchor[2] = low[2]
            surfaces = tuple(replace(s, positions=s.positions-anchor) for s in surfaces)
        return (None, _scale_surfaces(surfaces, prop.scale))
    if prop.kind == "fx":
        return None, ()
    raise SourceError(f"Unsupported prop kind {prop.kind!r} for {prop.id}.")


def _bake_group_materials(catalog, loaded, stage: Path, salt: str, group_index: int) -> dict[str, str]:
    """Pack all props in a resource group into minimal shared virtual-texture squares."""
    stypes: dict[str, str] = {}
    all_surfaces = []
    for prop, (_, surfaces) in loaded:
        for s in surfaces:
            stypes.setdefault(s.material, prop.surface_type)
            all_surfaces.append(s)

    def _try_bake(batch_surfaces, family: str) -> dict[str, str]:
        return materials.write_body_materials(
            catalog, batch_surfaces, stage, salt, family=family,
            surfacetype="surftype_stone", surfacetype_by_material=stypes,
            emission_max_side=512,
        )

    try:
        return _try_bake(all_surfaces, f"props_g{group_index}")
    except AtlasOverflow:
        if len(stypes) <= 1:
            raise

    # Keep every draw for a material together, including UVs used by later props.
    # Layout detects overflow before any pages are cooked.
    draws_by_name = {}
    for draw in all_surfaces:
        draws_by_name.setdefault(draw.material, []).append(draw)
    names = list(draws_by_name)
    middle = len(names) // 2
    pending = [names[middle:], names[:middle]]
    merged = {}
    index = 0
    while pending:
        batch = pending.pop()
        draws = [draw for name in batch for draw in draws_by_name[name]]
        try:
            merged.update(_try_bake(draws, f"props_g{group_index}_{index}"))
        except AtlasOverflow:
            if len(batch) == 1:
                raise
            middle = len(batch) // 2
            pending.extend((batch[middle:], batch[:middle]))
        else:
            index += 1
    return merged


def _emit_animated_prop(
    catalog,
    prop: PropEntry,
    skeleton,
    surfaces,
    mat_map,
    stage: Path,
    salt: str,
    strings: dict[str, str],
    *,
    icon_material: str | None = None,
):
    skl_engine_path = f"md6/mods/{salt}/{prop.id}.md6skl"
    mesh_bytes, skl_bytes = rig.build_skinned_model(
        surfaces, skeleton, mat_map, skl_engine_path, scale=prop.scale,
    )
    (stage / f"meshes/{prop.id}.bmd6model").write_bytes(mesh_bytes)
    (stage / f"meshes/{prop.id}.bmd6skl").write_bytes(skl_bytes)

    anim_dir = stage / "animations" / prop.id
    anim_dir.mkdir(parents=True, exist_ok=True)
    clips_md6 = []
    anim_specs = []
    poses = []
    crc = rig.skeleton_crc(skeleton)
    unit_scale = UNITS_PER_METRE * prop.scale
    for anim in prop.animations:
        clip, lo, hi, delta = _prop_motion(catalog, skeleton, surfaces, anim)
        poses.append({"id": anim.id, "low": (lo*prop.scale).tolist(), "high": (hi*prop.scale).tolist(),
                      "translation": (delta*prop.scale).tolist()})
        require_playback_joints(len(skeleton.joint_names), f"{prop.id}/{anim.id}")
        data = {
            "blob": clip.r1_blob(crc, "<"),
            "tb": clip.bounds,
            "nb": clip.local_bounds,
            "trailing": b"\0\0",
        }
        cooked_anim = encode_r1_to_2016(data, skl_engine_path.encode("utf-8"), unit_scale=unit_scale)
        clip_author = f"animations/{prop.id}/{anim.id}.md6anim"
        (anim_dir / f"{anim.id}.bmd6anim").write_bytes(cooked_anim)
        alias_name = f"ambient/{anim.id}"
        clips_md6.append((alias_name, clip_author))
        anim_specs.append((anim.id, alias_name, anim.loop))

    mesh_author = f"meshes/{prop.id}.md6mesh"
    md6_author = f"meshes/{prop.id}.md6"
    (stage / f"meshes/{prop.id}.md6.decl").write_text(_prop_md6def(mesh_author, clips_md6), encoding="utf-8")

    aw_dir = stage / "decls/animweb/props"
    aw_dir.mkdir(parents=True, exist_ok=True)
    (aw_dir / f"{prop.id}_play.decl").write_text(
        _animated_animweb(md6_author, anim_specs, editor_states=False), encoding="utf-8",
    )
    (aw_dir / f"{prop.id}_editor.decl").write_text(
        _animated_animweb(md6_author, anim_specs, editor_states=True), encoding="utf-8",
    )

    if len(prop.animations) > 1:
        insp_dir = stage / "decls/snappropertyinspector_animwebpath/props"
        insp_dir.mkdir(parents=True, exist_ok=True)
        (insp_dir / f"{prop.id}_anim.decl").write_text(
            _anim_inspector_decl(prop.id, prop.animations, strings), encoding="utf-8",
        )
        act_ent_dir = stage / "entities/actions"
        act_ent_dir.mkdir(parents=True, exist_ok=True)
        (act_ent_dir / f"{prop.id}_set_anim.decl").write_text(
            _animated_set_anim_entity_decl(prop), encoding="utf-8",
        )
        act_sedef_dir = stage / "decls/snapeditorentitydef/actions"
        act_sedef_dir.mkdir(parents=True, exist_ok=True)
        (act_sedef_dir / f"{prop.id}_set_anim.decl").write_text(
            _animated_set_anim_sedef_decl(prop), encoding="utf-8",
        )

    (stage / f"entities/{prop.id}.decl").write_text(_animated_entity_decl(prop, salt), encoding="utf-8")
    size = _bounds_size_from_points(*(np.array(poses[0][k])/UNITS_PER_METRE for k in ("low", "high")))
    tpl_rel = f"editor/templates/{prop.id}.decl"
    (stage / tpl_rel).write_text(_animated_template_decl(prop, size, icon_material=icon_material), encoding="utf-8")
    receipt = {
        "id": prop.id, "kind": "animated", "joints": len(skeleton.joint_names),
        "surfaces": len(surfaces), "animations": len(prop.animations), "size": size,
        "template": tpl_rel, "poses": poses,
    }
    if icon_material:
        receipt["icon"] = icon_material
    return receipt


def _emit_static_prop(
    prop: PropEntry,
    surfaces,
    mat_map,
    stage: Path,
    *,
    icon_material: str | None = None,
):
    cooked = static_cook.build_editor_model(surfaces, mat_map)
    (stage / f"meshes/{prop.id}.bmodel").write_bytes(cooked)
    bounds = bmodel.draw_bounds(cooked) if prop.solid else None
    (stage / f"entities/{prop.id}.decl").write_text(_static_entity_decl(prop, bounds), encoding="utf-8")
    size = _bounds_size(surfaces, 1.0)
    tpl_rel = f"editor/templates/{prop.id}.decl"
    (stage / tpl_rel).write_text(_static_template_decl(prop, size, icon_material=icon_material), encoding="utf-8")
    receipt = {
        "id": prop.id, "kind": prop.kind, "surfaces": len(surfaces), "size": size,
        "template": tpl_rel,
    }
    if icon_material:
        receipt["icon"] = icon_material
    return receipt


def _load_icon_bimage(icons_dir: Path | None, prop_id: str, *, translucent: bool = False) -> bytes | None:
    """Load pre-rendered `<id>.bimage`, falling back to encoding tracked `png/<id>.png`."""
    if icons_dir is None:
        return None
    base = Path(icons_dir)
    from tools.mods.campaign_tile_icons_capture import editor_gizmo

    def rejected(pixels):
        image = np.asarray(pixels, dtype=np.float32).reshape(256, 256, 4) / 255
        alpha = image[:, :, 3]
        opaque = alpha > .8
        if translucent and not opaque.any():
            # Inspect the visible core of mist and additive sprites on their own opacity range.
            opaque = alpha > max(.1, .8 * float(alpha.max()))
        return editor_gizmo(image[:, :, :3], opaque)

    bimage_path = base / f"{prop_id}.bimage"
    if bimage_path.is_file():
        blob = bimage_path.read_bytes()
        validate_icon_bimage(blob, prop_id)
        image = bimage.parse(blob)
        if not rejected(bimage.decode_mip(image.mips[0].data, 256, 256, image.fmt)):
            return blob
    png_path = base / "png" / f"{prop_id}.png"
    if not png_path.is_file():
        return None
    from PIL import Image

    with Image.open(png_path) as image:
        rgba = image.convert("RGBA")
    if rgba.size != (256, 256):
        raise ValueError(f"Expected 256x256 icon PNG for {prop_id}, got {rgba.size}")
    pixels = list(rgba.get_flattened_data())
    if rejected(pixels):
        return None
    return bimage.serialize(bimage.cook(pixels, 256, 256))


def _emit_icon_if_present(stage: Path, icons_dir: Path | None, prop_id: str, *, translucent: bool = False) -> str | None:
    blob = _load_icon_bimage(icons_dir, prop_id, translucent=translucent)
    if blob is None:
        return None
    return write_prop_icon(stage, prop_id, blob)


def _project_sky(source, side, exposure=1., window=None):
    """Sample a supplied 2:1 linear RGB panorama or a six-face linear RGB array.

    Latitude increases toward +Z. Longitude zero is +X. Wrap across the
    meridian, clamp at the poles and apply a single exposure to every face.
    """
    source = np.asarray(source, dtype=np.float32)
    cube = source.ndim == 4
    if cube:
        if source.shape != (6, side, side, 3):
            raise SourceError("Expected six equal native RGB faces at the configured size.")
    elif (source.ndim != 3 or source.shape[0] < 2 or source.shape[1] != 2*source.shape[0]
          or source.shape[2] != 3):
        raise SourceError("Expected a 2:1 linear RGB panorama.")
    elif window is not None:
        source = window.sample(source)
    if not np.isfinite(source).all():
        raise SourceError("Sky radiance must be finite.")
    axis = (np.arange(side, dtype=np.float32)+.5)*2/side-1
    u,v = np.meshgrid(axis,axis)
    one = np.ones_like(u)
    # Native cube sampler directions. Stock classic/mars_classic has sky on
    # px's left, nx's right, py's bottom and ny's top, adjoining the pz face.
    axes = ((one,-v,-u),(-one,-v,u),(u,one,v),(u,-one,-v),(u,-v,one),(-u,-v,-one))
    for i,(x,y,z) in enumerate(axes):
        if cube:
            rgb = source[i]
        else:
            h,w = source.shape[:2]
            radius = np.hypot(x, y)
            longitude = np.where(radius == 0, 0., np.arctan2(y, x))
            sx = (longitude/(2*np.pi)+.5)*w-.5
            sy = np.clip((.5-np.arctan2(z,radius)/np.pi)*h-.5,0,h-1)
            ix,iy = np.floor(sx).astype(int),np.floor(sy).astype(int)
            fx,fy = (sx-ix)[...,None],(sy-iy)[...,None]
            def sample(row):
                return source[row,ix%w]*(1-fx)+source[row,(ix+1)%w]*fx
            rgb = sample(iy)*(1-fy) + sample(np.minimum(iy+1,h-1))*fy
        radiance = np.maximum(rgb,0.)*exposure
        mapped = radiance/(1.+radiance)
        srgb = np.where(mapped <= .0031308, 12.92*mapped, 1.055*mapped**(1/2.4)-.055)
        yield bimage.CUBE_FACES[i], np.rint(srgb*255).astype(np.uint8)


def _sky_source(adapter):
    """Load an optional local radiance override or the referenced mounted BIM."""
    from mounts.doom_dark_ages.darkages.read.image import read_hdr_mip

    root = (paths.home() / "sky-sources").resolve()

    def load(group, image):
        path = (root / group / (image + ".npy")).resolve()
        if not path.is_relative_to(root):
            raise SourceError(f"Sky image path escapes sky-sources: {group}/{image}")
        if path.is_file():
            return np.load(path, allow_pickle=False, mmap_mode="r")
        with adapter.open(group) as catalog:
            asset = catalog.find("image", image)
            if asset is None:
                raise SourceError(f"No mounted sky image {image} in {group}")
            return read_hdr_mip(catalog, asset)

    return load


def _emit_sky(stage, sky, strings, sky_source=None):
    from PIL import Image

    pixels = {}
    horizon = {}
    side = None
    if sky.source_image:
        if sky_source is None:
            raise SourceError(f"{sky.id}: supply a linear RGB source for {sky.source_image}.")
        side = sky.side
        source = sky_source(sky.resource_group, sky.source_image)
        for face, array in _project_sky(source, side, sky.exposure, sky.panorama_window):
            rgba = Image.fromarray(array).convert("RGBA")
            pixels[face] = list(rgba.get_flattened_data())
            if face in ("px", "nx", "py", "ny"):
                horizon[face] = rgba.resize((256, 256), Image.Resampling.LANCZOS)
    for face in sky.faces:
        with Image.open(sky.faces[face]) as src:
            if side is None:
                side = src.width
            if src.size != (side, side):
                raise SourceError(f"{sky.id}: all six faces must be equal squares.")
            rgba = src.convert("RGBA")
            pixels[face] = list(rgba.get_flattened_data())
            if face in ("px", "nx", "py", "ny"):
                horizon[face] = rgba.resize((256, 256), Image.Resampling.LANCZOS)
    # Choose a detailed horizon, then rotate the native cube axes into a
    # +Z-up picker view. Empty or uniform faces have zero luminance contrast.
    face = max(horizon, key=lambda name: np.std(horizon[name].convert("L")))
    upright = {"px": Image.Transpose.TRANSPOSE, "nx": Image.Transpose.TRANSVERSE,
               "py": Image.Transpose.FLIP_TOP_BOTTOM, "ny": Image.Transpose.FLIP_LEFT_RIGHT}
    preview = horizon[face].transpose(upright[face])
    cube = bimage.cook_cube(pixels, side)
    image = f"images/skies/{sky.id}_px"
    material = f"materials/skies/{sky.id}"
    for sub in ("images/skies", "materials/skies"):
        (stage / sub).mkdir(parents=True, exist_ok=True)
    (stage / (image + ".bimage")).write_bytes(bimage.serialize(cube))
    (stage / (material + ".decl")).write_text(
        "{\n\ttype sky\n\timage " + image + ".tga\n}\n", encoding="utf-8")
    icon = bimage.cook(list(preview.get_flattened_data()), 256, 256)
    title, desc = f"{sky.id}_name", f"{sky.id}_desc"
    strings[title], strings[desc] = sky.name, sky.description
    return {"title": title, "description": desc, "category": "skyboxes", "material": material,
            "icon": write_prop_icon(stage, sky.id, bimage.serialize(icon))}


def _emit_emitter(stage: Path, prop: PropEntry, icon: str | None) -> dict:
    """Use the stock SnapMap ambient hazard and its centered, selectable volume."""
    template = decltext.parse(_static_template_decl(prop, prop.fx_size, icon_material=icon))
    render = template.find("edit", "renderInfo")
    offset = render.ensure("offset")
    offset.set("z", str(-prop.fx_size[2] / 2))
    # An all-zero vector selects the bounds-derived placement arrow on both renderers.
    arrow = render.ensure("arrowSize")
    arrow.set("x", "0")
    arrow.set("y", "0")
    arrow.set("z", "1")

    entity = decltext.Node("", children=[])
    entity.set("inherit", '"snapmaps/hazards/ambient_embers"')
    edit = entity.ensure("edit")
    edit.set("startOn", "true")
    edit.set("fxDecl", decltext.quote(f"effects/{prop.id}"))
    # Preserve the donor's box type, collision offset handling and zero default damage.
    edit.ensure("clipModelInfo").children.extend([render.get("size"), offset])
    (stage / f"entities/{prop.id}.decl").write_text(decltext.write(entity), encoding="utf-8")
    tpl = f"editor/templates/{prop.id}.decl"
    (stage / tpl).write_text(decltext.write(template), encoding="utf-8")
    return {"id": prop.id, "kind": "fx", "template": tpl, "size": prop.fx_size, "icon": icon}


def _emit_group(adapter, group, items, stage, salt, index, icons):
    from mounts.doom_dark_ages.darkages import particles
    from mounts.sdk.doom2016.vt import mega2

    for d in ("meshes", "entities", "editor/templates"):
        (stage / d).mkdir(parents=True, exist_ok=True)
    receipts, strings = {}, {}
    with adapter.open(group) as catalog:
        loaded = [(p, _load_group_item(catalog, p)) for p in items]
        mat_map = _bake_group_materials(catalog, loaded, stage, salt, index) if any(
            surfaces for _, (_, surfaces) in loaded) else {}
        for prop, (skeleton, surfaces) in loaded:
            icon = _emit_icon_if_present(stage, icons, prop.id, translucent=prop.kind == "fx")
            if prop.kind == "animated":
                row = _emit_animated_prop(catalog, prop, skeleton, surfaces, mat_map, stage, salt,
                                          strings, icon_material=icon)
            elif prop.kind == "fx":
                row = _emit_emitter(stage, prop, icon)
            else:
                row = _emit_static_prop(prop, surfaces, mat_map, stage, icon_material=icon)
            if prop.particles:
                row["inputs"] = particles.ambient(catalog, stage, prop.id, prop.particles, prop.scale,
                                                  offset=prop.particle_offset, angles=prop.particle_angles)
                row["fx"] = f"effects/{prop.id}"
                if prop.kind != "fx":
                    (stage / "scripts").mkdir(exist_ok=True)
                    (stage / f"scripts/{prop.id}.lua").write_text(
                        f'api = 1\nowns("entities/{prop.id}")\n'
                        f'on.entity_created("{prop.id}", function(e)\n'
                        f'    if e:definition() == "{prop.id}" then render.play_effect(e, "FX_NONE") end\n'
                        'end)\n', encoding="utf-8")
            receipts[prop.id] = row
    pyramids = {path.relative_to(stage).as_posix(): mega2.verify_canonical(path, build_dir=stage / ".build")
                for path in sorted(stage.rglob("*.mega2"))}
    return stage, receipts, strings, pyramids


def _merge_group(stage, group):
    """Install each unique file once. Refuse conflicting assets before publishing the folder."""
    for file in sorted(group.rglob("*")):
        if not file.is_file():
            continue
        rel = file.relative_to(group)
        output = stage / rel
        if output.exists():
            if rel.parts[:2] == (".build", "pyramid"):
                continue  # Machine-local proof bytes vary for the same content digest.
            with file.open("rb") as a, output.open("rb") as b:
                if hashlib.file_digest(a, "sha256").digest() != hashlib.file_digest(b, "sha256").digest():
                    raise SourceError(f"Two resource groups produced different content at {rel}.")
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            file.rename(output)


def emit_prop_pack(
    adapter,
    spec: PropPackSpec,
    destination: Path,
    *,
    icons_dir: Path | None = None,
    workers: int = 2,
    sky_source=None,
) -> tuple[str, dict]:
    """Emit a complete SnapMap+ mod folder for a Dark Ages prop & animated-model pack."""
    destination = paths.output_path(destination)
    if any(s.source_image for s in spec.skies) and sky_source is None:
        sky_source = _sky_source(adapter)
    resolved_icons_dir = Path(icons_dir) if icons_dir is not None else pack_icons_dir(spec.id)
    with cachefs.build_directory(destination, "mod.json", sidecars=(".emit.json",)) as stage:
        existing = modjson.read_existing(destination)
        block = (existing or {}).get(modjson.BLOCK_KEY)
        salt = spec.salt or modjson.folder_salt(existing) or modjson.new_salt(modjson.store_salts())
        if block and modjson.folder_salt(existing) != salt:
            raise SourceError("The destination belongs to a different mod salt.")
        for d in ("meshes", "entities", "editor/templates"):
            (stage / d).mkdir(parents=True, exist_ok=True)

        strings: dict[str, str] = {}
        tabs_json: dict[str, dict] = {}
        for tab_id, tab_title in spec.tabs.items():
            key = f"tab_{tab_id.replace('-', '_').replace('/', '_')}"
            strings[key] = tab_title
            tabs_json[tab_id] = {"title": key}

        by_group: dict[str, list[PropEntry]] = {}
        for prop in spec.props:
            by_group.setdefault(prop.resource_group, []).append(prop)

        receipts: dict[str, dict] = {}
        pyramids = {}
        from mounts.doom_dark_ages.darkages import source as da_source
        try:
            # Each group owns its catalog and output tree. Merge in manifest order.
            with ThreadPoolExecutor(max_workers=workers) as pool:
                jobs = [pool.submit(_emit_group, adapter, group, items, stage.parent / f"group{gi}",
                                    salt, gi, resolved_icons_dir)
                        for gi, (group, items) in enumerate(by_group.items())]
                for job in jobs:
                    directory, rows, labels, verified = job.result()
                    _merge_group(stage, directory)
                    receipts.update(rows)
                    strings.update(labels)
                    pyramids.update(verified)
        finally:
            da_source.clear_caches()

        tiles_json: dict[str, dict] = {}
        for order, prop in enumerate(spec.props):
            title_key = f"{prop.id}_name"
            desc_key = f"{prop.id}_desc"
            strings[title_key] = prop.name
            strings[desc_key] = prop.description
            tab_ref = STOCK_TABS.get(prop.tab, prop.tab)
            tile_entry = {
                "entity": f"entities/{prop.id}",
                "template": receipts[prop.id]["template"],
                "title": title_key,
                "description": desc_key,
                "tab": tab_ref,
                "order": order,
            }
            if receipts[prop.id].get("icon"):
                tile_entry["icon"] = receipts[prop.id]["icon"]
            if receipts[prop.id].get("fx"):
                tile_entry["fx"] = receipts[prop.id]["fx"]
            tiles_json[prop.id] = tile_entry

        toybox_doc: dict = {"tiles": tiles_json} if tiles_json else {}
        if spec.skies:
            toybox_doc["blocking_materials"] = {s.id: _emit_sky(stage, s, strings, sky_source) for s in spec.skies}
        if tabs_json:
            toybox_doc["tabs"] = tabs_json
        (stage / "editor/toybox.json").write_text(
            json.dumps(toybox_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
        )
        (stage / "editor/strings.json").write_text(
            json.dumps(strings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
        )
        modjson.write_sources(stage, {"name": spec.name, "description": spec.description}, salt)

        report = {"id": spec.id, "name": spec.name, "salt": salt, "props": [receipts[p.id] for p in spec.props],
                  "skyboxes": toybox_doc.get("blocking_materials", {}), "pyramids": pyramids}
        stage.with_name(stage.name + ".emit.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return salt, report


def apply_pack_updates(
    mod_dir: Path,
    spec: PropPackSpec,
    *,
    icons_dir: Path | None = None,
    update_descriptions: bool = True,
    update_icons: bool = True,
) -> dict:
    """Install pre-rendered Toybox icons and/or updated descriptions into an already-cooked mod folder.

    Avoids re-baking virtual-texture squares when iterating on descriptions or freshly captured icons.
    Updates `editor/strings.json` (migrating any legacy `editor/strings/en.json`), `images/icons/<id>.bimage`,
    `materials/icons/<id>.decl`, `editor/templates/<id>.decl`, and `editor/toybox.json` in place.
    """
    mod_dir = Path(mod_dir)
    if not (mod_dir / "mod.json").is_file():
        raise FileNotFoundError(f"Not a mod folder (missing mod.json): {mod_dir}")

    descriptions_updated = 0
    if update_descriptions:
        strings_path = mod_dir / "editor" / "strings.json"
        legacy_path = mod_dir / "editor" / "strings" / "en.json"
        source_path = strings_path if strings_path.is_file() else legacy_path
        strings = json.loads(source_path.read_text(encoding="utf-8-sig")) if source_path.is_file() else {}
        for tab_id, tab_title in spec.tabs.items():
            key = f"tab_{tab_id.replace('-', '_').replace('/', '_')}"
            strings[key] = tab_title
        for prop in (*spec.props, *spec.skies):
            strings[f"{prop.id}_name"] = prop.name
            strings[f"{prop.id}_desc"] = prop.description
            descriptions_updated += 1
        strings_path.parent.mkdir(parents=True, exist_ok=True)
        strings_path.write_text(json.dumps(strings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if legacy_path.is_file():
            legacy_path.unlink()
            try:
                legacy_path.parent.rmdir()
            except OSError:
                pass

    icons_applied: list[str] = []
    icons_missing: list[str] = []
    if update_icons:
        resolved_icons = Path(icons_dir) if icons_dir is not None else pack_icons_dir(spec.id)
        toybox_path = mod_dir / "editor" / "toybox.json"
        toybox = json.loads(toybox_path.read_text(encoding="utf-8-sig"))
        tiles = toybox.setdefault("tiles", {})
        for prop in spec.props:
            blob = _load_icon_bimage(resolved_icons, prop.id, translucent=prop.kind == "fx")
            if blob is None:
                icons_missing.append(prop.id)
                continue
            icon_mat = write_prop_icon(mod_dir, prop.id, blob)
            tpl_rel = (tiles.get(prop.id) or {}).get("template") or f"editor/templates/{prop.id}.decl"
            tpl_path = mod_dir / tpl_rel
            if tpl_path.is_file():
                tpl_text = tpl_path.read_text(encoding="utf-8")
                tpl_path.write_text(_rewrite_template_preview_image(tpl_text, icon_mat), encoding="utf-8")
            if prop.id in tiles:
                tiles[prop.id]["icon"] = icon_mat
            icons_applied.append(prop.id)
        toybox_path.write_text(json.dumps(toybox, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "mod_dir": str(mod_dir),
        "descriptions_updated": descriptions_updated,
        "icons_applied": icons_applied,
        "icons_missing": icons_missing,
    }
