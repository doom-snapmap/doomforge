"""Build the skinned props selected by the source execution cast."""

from collections import defaultdict
from hashlib import sha256

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages import effects, gore, render_parts, rig, sync_prop_fx, sync_visibility, sync_wounds
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.materials import MaterialRefs, write_body_materials
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, value
from mounts.doom_dark_ages.darkages.sync_assets import helper_stem
from mounts.doom_dark_ages.darkages.sync_materials import add_heat_mask, standalone


def _local_part(metadata, surfaces):
    names = {d.name for d in surfaces}
    part = dict(metadata)
    for key in ("event_kits", "copy_hides"):
        if key in part:
            part[key] = {k: [v for v in values if v in names] for k, values in part[key].items()}
    if vis := part.get("mesh_visibility"):
        part["mesh_visibility"] = {**vis, "initially_hidden": [n for n in vis["initially_hidden"] if n in names],
                                   "draws": {k: [n for n in v if n in names] for k, v in vis["draws"].items()}}
    return part


def write_helper_models(catalog, folder, salt, models, *, material_refs=None, helper_entities=None, helper_tracks=None,
                        switches=None, wound_transfer=None, copy_models=()):
    """Cook default and event-selected draws for the source clips that use each helper."""
    loaded, by_material, extras, cap_refs = {}, defaultdict(list), {}, {}
    for name in sorted(models):
        decl, model = model_binding(catalog, name)
        sk, draws = load_rigged_lod0(catalog, catalog.find("baseModel", model))
        text = decl.decode("utf-8-sig")
        visible = default_surfaces(draws, text)
        tree = parse(text)
        kit = tree.find("edit", "defaultMeshKit")
        defaults = {k.key: unquote(k.value) for k in kit.children} if kit else {}
        included = visible
        tracks = sorted((helper_tracks or {}).get(name, ()))
        if entity := (helper_entities or {}).get(name):
            source = actor_edit(catalog, actor_inheritance(catalog, entity)[0])
            effects_by_clip = effects._events(tree)
            extras[name] = {"source_render_info": value(source.get("renderModelInfo")),
                            "source_logic_events": {clip: [
                                {"frame": row["frame"], **row["logic"]} for row in effects_by_clip.get(clip, ())
                                if row["enabled"] and "logic" in row] for clip in tracks}}
            extras[name].update(sync_prop_fx.convert(catalog, folder, source, effects_by_clip, tracks))
            transfer = wound_transfer if name in copy_models else None
            part = sync_wounds.read_helper(catalog, source, tree, tracks, draws, transfer[0] if transfer else ())
            if part:
                if part["copied_wounds"]:
                    included, cap_refs[name] = sync_wounds.copied_model(
                        name, visible, draws, part, transfer[1], material_refs)
                else:
                    members = {n for values in part["event_kits"].values() for n in values}
                    if members & {d.name for d in visible}:
                        raise ValueError(f"A default and event kit overlap on {name}")
                    included = (*visible, *(d for d in draws if d.name in members))
                commands = {**extras[name].get("event_commands", {}), **part.get("event_commands", {})}
                extras[name].update(part)
                extras[name]["event_commands"] = commands
        if selected := (switches or {}).get(name):
            extra, visibility = sync_visibility.surfaces(draws, visible, selected)
            members = {d.name for d in included}
            included = (*included, *(d for d in extra if d.name not in members))
            extras.setdefault(name, {})["mesh_visibility"] = visibility
        loaded[name] = sk, included, len(draws), defaults, len(visible), tree, tracks
        for draw in included:
            if draw.material != gore.CAP_MATERIAL:
                by_material[draw.material].append(draw)

    refs, shaders, pages = {}, {}, []
    for name, batch in by_material.items():
        if isinstance(material_refs, MaterialRefs) and material_refs.covers(name, batch):
            refs[name] = material_refs[name]
            continue
        source = edit(catalog, "material2", name)
        if source.find("RenderLayers", "item[0]", "parms", "albedo", "filePath"):
            pages.extend(batch)
        else:
            stem, shaders[name] = standalone(catalog, folder, name, source)
            refs[name] = f"mods/{salt}/{stem}"
    if pages:
        refs.update(write_body_materials(catalog, pages, folder, salt, family="sync_cast"))

    result = {}
    for name, (skeleton, visible, count, defaults, default_count, tree, tracks) in loaded.items():
        metadata = extras.get(name, {})
        switched = {d for names in extras.get(name, {}).get("mesh_visibility", {}).get("draws", {}).values()
                    for d in names}
        switched.update(d for names in metadata.get("event_kits", {}).values() for d in names)
        switched.update(d for names in metadata.get("copy_hides", {}).values() for d in names)
        groups = render_parts.material_groups(visible, switched)
        stem = helper_stem(name)
        materials = {d.material: cap_refs[name] if d.material == gore.CAP_MATERIAL else refs[d.material] for d in visible}
        if extras.get(name, {}).get("heat_masks"):
            masks = []
            for source_name,ref in materials.items():
                record = add_heat_mask(catalog,folder,ref,edit(catalog,"material2",source_name), salt=salt)
                if record:
                    materials[source_name] = record["material"]
                    masks.append(record)
            extras[name]["heat_masks"] = masks
        draws = [g[0] for g in groups]
        split = len(skeleton.parents) > render_parts.MAX_PLAYBACK_JOINTS or len(draws) > 64
        if split:
            required = render_parts.actor_joints(catalog, tree, skeleton, effects.tags(tree), {})
            parts = render_parts.partition(skeleton, draws, actor_joints=required)
        else:
            parts = (render_parts.RenderPart(skeleton, {}, tuple(draws)),)
        descriptors = []
        for index, palette in enumerate(parts):
            target = f"{stem}_part{index}" if index else stem
            local = _local_part(metadata, palette.surfaces) if split else metadata
            engine_skeleton = f"md6/mods/{salt}/{target}.md6skl"
            mesh, bones = rig.build_skinned_model(palette.surfaces, palette.skeleton, materials, engine_skeleton)
            path = folder / ("meshes/" + target)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".bmd6model").write_bytes(mesh)
            path.with_suffix(".bmd6skl").write_bytes(bones)
            if "event_wounds" in local:
                sync_wounds.write_helper(catalog, folder, salt, name, tree, palette.skeleton, tracks, local,
                                         stem=target, visual_only=index > 0)
            descriptors.append({**local, "stem": target, "joints": list(palette.joint_map),
                                "skeleton_crc": rig.skeleton_crc(palette.skeleton)})
        result[name] = {"kits": "", "source_defaults": defaults, "source_draws": count,
                        "visible_draws": default_count, "target_draws": {d.name: members for d, members in groups},
                        "triangles": sum(len(d.indices)//3 for d in visible),
                        "vertices": sum(len(d.positions) for d in visible),
                        "source_joints": len(skeleton.parents), "skeleton_crc": rig.skeleton_crc(skeleton),
                        "materials": materials, "shader_adapters": {k: shaders[k] for k in materials if k in shaders},
                        **descriptors[0]}
        if split:
            result[name]["render_parts"] = descriptors
            from mounts.doom_dark_ages.darkages.pose_assets import write_program
            module = "cast_pose_" + sha256((salt + "/" + stem).encode()).hexdigest()[:16]
            result[name]["simulated_pose"] = write_program(catalog, folder, module, tree, parts)
    return result
