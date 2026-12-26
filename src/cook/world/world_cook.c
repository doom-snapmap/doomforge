/* world_cook.c -- Unified native DOOM 2016 room & world module compiler:
 * .map (Quake / Valve 220 / DOOM 3 brushDef3 CSG) + .obj/.fbx/.glb/.gltf ->
 * 512x256 portals, multi-mask BCM8, all 8 native AAS2 classes, multi-zone SND v11 .sbsp,
 * inline .bmodel + SnapMap module .decl, and 9-band .ambientsh.
 */
#include "world_internal.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void derive_module_stem(const char *input_path, const char *req_name, char out_stem[128])
{
    const char *src = (req_name && req_name[0]) ? req_name : input_path;
    const char *slash1 = strrchr(src, '\\');
    const char *slash2 = strrchr(src, '/');
    const char *base = src;
    if (slash1 && slash1 + 1 > base) base = slash1 + 1;
    if (slash2 && slash2 + 1 > base) base = slash2 + 1;

    size_t n = 0u;
    while (base[n] && base[n] != '.' && n + 1u < 128u) {
        unsigned char ch = (unsigned char)base[n];
        if (isalnum(ch) || ch == '_') {
            out_stem[n] = (char)tolower(ch);
        } else {
            out_stem[n] = '_';
        }
        n++;
    }
    if (n == 0u) {
        memcpy(out_stem, "room_module", 12u);
    } else {
        out_stem[n] = '\0';
    }
}

int df_cook_world_ex(const df_cook_world_ext_req_t *ext, df_diag_list_t *diags)
{
    if (!ext || !ext->base.input_path || !ext->base.input_path[0] ||
        !ext->base.out_dir || !ext->base.out_dir[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_INVALID_REQ", "", 0,
                    "df_cook_world requires non-empty input_path and out_dir.");
        return 0;
    }

    const df_cook_world_req_t *req = &ext->base;
    char stem[128];
    derive_module_stem(req->input_path, req->module_name, stem);

    world_scene_t scene;
    world_scene_init(&scene);

    if (!world_parse_mesh_file(req->input_path, &scene, diags)) {
        world_scene_free(&scene);
        return 0;
    }

    /* Merge caller-supplied portals, sound zones, and lights. */
    for (size_t i = 0; i < ext->portal_count && ext->portals; i++) {
        world_scene_add_portal(&scene, &ext->portals[i]);
    }
    for (size_t i = 0; i < ext->sound_zone_count && ext->sound_zones; i++) {
        world_scene_add_zone(&scene, &ext->sound_zones[i]);
    }
    for (size_t i = 0; i < ext->light_count && ext->lights; i++) {
        world_scene_add_light(&scene, &ext->lights[i]);
    }

    world_scene_compute_bounds(&scene);
    if (!scene.has_bounds) {
        world_scene_free(&scene);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_EMPTY_BOUNDS", req->input_path, 0,
                    "Scene produced empty bounding box.");
        return 0;
    }

    if (!world_snap_and_cut_portals(&scene, req->snap_portals_512x256, diags)) {
        world_scene_free(&scene);
        return 0;
    }

    if (!w_ensure_dir_tree(req->out_dir)) {
        world_scene_free(&scene);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MKDIR_FAILED", req->out_dir, 0,
                    "Failed to create module output directory.");
        return 0;
    }

    char path[1200];

    /* 1. Multi-mask BCM8 (_combo/world.bcm + <stem>_floor_collision.bcm + flight volumes). */
    w_buf_t world_bcm;
    w_buf_init(&world_bcm);
    if (!world_compile_bcm8(scene.tris, scene.tri_count, 0, &world_bcm, diags) ||
        !df_validate_bcm8_bytes(world_bcm.data, world_bcm.len, NULL, diags)) {
        w_buf_free(&world_bcm);
        world_scene_free(&scene);
        return 0;
    }
    size_t world_bcm_bytes = world_bcm.len;
    snprintf(path, sizeof(path), "%s\\_combo\\world.bcm", req->out_dir);
    if (!w_write_file(path, world_bcm.data, world_bcm.len)) {
        w_buf_free(&world_bcm);
        world_scene_free(&scene);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_BCM_WRITE_FAILED", path, 0,
                    "Failed to write _combo/world.bcm.");
        return 0;
    }
    w_buf_free(&world_bcm);

    w_buf_t floor_bcm;
    w_buf_init(&floor_bcm);
    if (!world_compile_bcm8(scene.tris, scene.tri_count, 1, &floor_bcm, diags) ||
        !df_validate_bcm8_bytes(floor_bcm.data, floor_bcm.len, NULL, diags)) {
        w_buf_free(&floor_bcm);
        world_scene_free(&scene);
        return 0;
    }
    snprintf(path, sizeof(path), "%s\\%s_floor_collision.bcm", req->out_dir, stem);
    if (!w_write_file(path, floor_bcm.data, floor_bcm.len)) {
        w_buf_free(&floor_bcm);
        world_scene_free(&scene);
        return 0;
    }
    w_buf_free(&floor_bcm);

    for (size_t f = 0; f < scene.flight_count; f++) {
        w_buf_t fbcm;
        w_buf_init(&fbcm);
        if (!world_compile_flight_bcm8(scene.flight_boxes[f].b, &fbcm, diags) ||
            !df_validate_bcm8_bytes(fbcm.data, fbcm.len, NULL, diags)) {
            w_buf_free(&fbcm);
            world_scene_free(&scene);
            return 0;
        }
        snprintf(path, sizeof(path), "%s\\volume_flight_%zu.bcm", req->out_dir, f);
        int fok = w_write_file(path, fbcm.data, fbcm.len);
        w_buf_free(&fbcm);
        if (!fok) {
            world_scene_free(&scene);
            return 0;
        }
    }

    /* 2. AAS2 v3.29 Navigation (all 8 native DOOM 2016 classes or SnapMap 3 classes). */
    static const int k_all8_classes[8] = { 0, 1, 2, 3, 4, 5, 6, 7 };
    static const int k_snap3_classes[3] = { 3, 4, 5 };
    const int *cls_list = req->bake_all_8_aas_classes ? k_all8_classes : k_snap3_classes;
    size_t cls_count = req->bake_all_8_aas_classes ? 8u : 3u;

    for (size_t ci = 0; ci < cls_count; ci++) {
        int cls = cls_list[ci];
        w_buf_t aas;
        w_buf_init(&aas);
        if (!world_compile_aas2_class(cls, scene.bounds, scene.portals, scene.portal_count,
                                      scene.tris, scene.tri_count, &aas, diags) ||
            !df_validate_aas2_bytes(aas.data, aas.len, NULL, diags)) {
            w_buf_free(&aas);
            world_scene_free(&scene);
            return 0;
        }
        snprintf(path, sizeof(path), "%s\\%s%s", req->out_dir, stem, df_aas_class_extension(cls));
        int aok = w_write_file(path, aas.data, aas.len);
        w_buf_free(&aas);
        if (!aok) {
            world_scene_free(&scene);
            df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_AAS_WRITE_FAILED", path, 0,
                        "Failed to write AAS2 navigation binary.");
            return 0;
        }
    }

    /* 3. Acoustic SND v11 (.sbsp). */
    w_buf_t sbsp;
    w_buf_init(&sbsp);
    if (!world_compile_sbsp(scene.bounds, scene.sound_zones, scene.sound_zone_count, &sbsp, diags) ||
        !df_validate_sbsp_bytes(sbsp.data, sbsp.len, NULL, diags)) {
        w_buf_free(&sbsp);
        world_scene_free(&scene);
        return 0;
    }
    snprintf(path, sizeof(path), "%s\\%s.sbsp", req->out_dir, stem);
    if (!w_write_file(path, sbsp.data, sbsp.len)) {
        w_buf_free(&sbsp);
        world_scene_free(&scene);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_SBSP_WRITE_FAILED", path, 0,
                    "Failed to write .sbsp acoustic BSP.");
        return 0;
    }
    w_buf_free(&sbsp);

    /* 4. Inline BMODELs + module .decl + snapmoduleinfo.decl + world_meta.json. */
    if (!world_emit_bmodels_and_decls(&scene, req->out_dir, stem, ext->salt, world_bcm_bytes, diags)) {
        world_scene_free(&scene);
        return 0;
    }

    /* 5. Default 9-band .ambientsh light probe field. */
    float amb_rgb[3] = { 0.06f, 0.06f, 0.07f };
    if (ext->has_ambient_override) {
        memcpy(amb_rgb, ext->ambient_rgb, sizeof(amb_rgb));
    }
    w_buf_t sh;
    w_buf_init(&sh);
    if (!light_bake_ambientsh_scene(scene.bounds, 2, 2, 1, amb_rgb,
                                    scene.lights, scene.light_count, &sh, diags) ||
        !df_validate_ambientsh_bytes(sh.data, sh.len, NULL, diags)) {
        w_buf_free(&sh);
        world_scene_free(&scene);
        return 0;
    }
    snprintf(path, sizeof(path), "%s\\%s.ambientsh", req->out_dir, stem);
    int sh_ok = w_write_file(path, sh.data, sh.len);
    w_buf_free(&sh);
    world_scene_free(&scene);
    if (!sh_ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_AMBIENTSH_WRITE_FAILED", path, 0,
                    "Failed to write .ambientsh probe binary.");
        return 0;
    }
    return 1;
}

int df_cook_world(const df_cook_world_req_t *req, df_diag_list_t *diags)
{
    if (!req) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_INVALID_REQ", "", 0,
                    "df_cook_world received NULL request.");
        return 0;
    }
    df_cook_world_ext_req_t ext;
    memset(&ext, 0, sizeof(ext));
    ext.base = *req;
    ext.salt = "modworld";
    return df_cook_world_ex(&ext, diags);
}
