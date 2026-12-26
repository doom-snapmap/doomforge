/* cook_world_map_test.c -- End-to-end verification of native DOOM 2016 world & light
 * compilers: TrenchBroom Valve 220 & DOOM 3 brushDef3 .map half-space CSG + .obj mesh ->
 * 512x256 SnapMap portal snapping, multi-mask BCM8 (0x01 solid + 0x18 actor-clip + 0x4000 flight,
 * 0x9400 cleared, auto-KD leaf scratch <= 928 bytes), all 8 native AAS2 v3.29 classes
 * (numNodes >= 2, walk + ledge-drop reachabilities), single/multi-zone SND v11 .sbsp,
 * inline .bmodel + module .decl, and 9-band .ambientsh (0x21155702).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cook/df_cook.h"
#include "cook/world/df_world_ext.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_dir_recursive(const char *dir)
{
    char pattern[MAX_PATH + 32];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[MAX_PATH + 64];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_dir_recursive(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static int read_whole_file(const char *path, uint8_t **out_buf, size_t *out_len)
{
    FILE *f = NULL;
    *out_buf = NULL;
    *out_len = 0u;
    if (fopen_s(&f, path, "rb") != 0 || !f) return 0;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0) { fclose(f); return 0; }
    uint8_t *b = (uint8_t *)malloc((size_t)sz + 1u);
    if (!b) { fclose(f); return 0; }
    if (sz > 0 && fread(b, 1u, (size_t)sz, f) != (size_t)sz) {
        free(b);
        fclose(f);
        return 0;
    }
    b[sz] = 0u;
    fclose(f);
    *out_buf = b;
    *out_len = (size_t)sz;
    return 1;
}

static int bytes_contain_ascii(const uint8_t *hay, size_t hay_len, const char *needle)
{
    size_t nlen = strlen(needle);
    if (nlen == 0u || hay_len < nlen) return 0;
    for (size_t i = 0u; i + nlen <= hay_len; i++) {
        if (memcmp(hay + i, needle, nlen) == 0) return 1;
    }
    return 0;
}

/* Emit a 6-face TrenchBroom Valve 220 brush with per-face materials:
 * mats[0]=-X, mats[1]=+X, mats[2]=-Y, mats[3]=+Y, mats[4]=-Z, mats[5]=+Z.
 */
static void emit_valve220_box(FILE *f, float x0, float y0, float z0,
                              float x1, float y1, float z1, const char *mats[6])
{
    fprintf(f, "{\n");
    /* -X: outward (-1, 0, 0) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
            x0, y0, z0, x0, y1, z0, x0, y0, z1, mats[0]);
    /* +X: outward (+1, 0, 0) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
            x1, y0, z0, x1, y0, z1, x1, y1, z0, mats[1]);
    /* -Y: outward (0, -1, 0) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
            x0, y0, z0, x0, y0, z1, x1, y0, z0, mats[2]);
    /* +Y: outward (0, +1, 0) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
            x0, y1, z0, x1, y1, z0, x0, y1, z1, mats[3]);
    /* -Z: outward (0, 0, -1) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n",
            x0, y0, z0, x1, y0, z0, x0, y1, z0, mats[4]);
    /* +Z: outward (0, 0, +1) */
    fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n",
            x0, y0, z1, x0, y1, z1, x1, y0, z1, mats[5]);
    fprintf(f, "}\n");
}

static void emit_valve220_uniform_box(FILE *f, float x0, float y0, float z0,
                                      float x1, float y1, float z1, const char *mat)
{
    const char *m[6] = { mat, mat, mat, mat, mat, mat };
    emit_valve220_box(f, x0, y0, z0, x1, y1, z1, m);
}

static void emit_bd3_box(FILE *f, float x0, float y0, float z0,
                         float x1, float y1, float z1, const char *mat)
{
    fprintf(f, "{\nbrushDef3\n{\n");
    fprintf(f, " ( -1 0 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  x0, mat);
    fprintf(f, " (  1 0 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -x1, mat);
    fprintf(f, " ( 0 -1 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  y0, mat);
    fprintf(f, " ( 0  1 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -y1, mat);
    fprintf(f, " ( 0 0 -1 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  z0, mat);
    fprintf(f, " ( 0 0  1 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -z1, mat);
    fprintf(f, "}\n}\n");
}

static void test_valve220_full_arena(const char *tmp_root)
{
    char map_path[MAX_PATH], out_dir[MAX_PATH], pbuf[MAX_PATH + 64];
    snprintf(map_path, sizeof(map_path), "%s\\arena_v220.map", tmp_root);
    snprintf(out_dir, sizeof(out_dir), "%s\\out_v220", tmp_root);

    FILE *mf = NULL;
    CHECK(fopen_s(&mf, map_path, "wb") == 0 && mf != NULL, "create Valve 220 .map");
    if (!mf) return;

    fprintf(mf, "// Game: DOOM 2016\n// Format: Valve\n{\n\"classname\" \"worldspawn\"\n\"mapversion\" \"220\"\n");
    /* Floor slab: top is industrial/floor_metal, underside/edges are caulk. */
    {
        const char *fm[6] = {
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "textures/industrial/floor_metal"
        };
        emit_valve220_box(mf, -512.0f, -512.0f, -16.0f, 512.0f, 512.0f, 0.0f, fm);
    }
    /* 4 perimeter walls with nodraw on exterior faces and wall_panel on interior faces. */
    {
        const char *wx_neg[6] = {
            "textures/common/nodraw", "textures/industrial/wall_panel",
            "textures/common/nodraw", "textures/common/nodraw",
            "textures/common/nodraw", "textures/common/nodraw"
        };
        const char *wx_pos[6] = {
            "textures/industrial/wall_panel", "textures/common/nodraw",
            "textures/common/nodraw", "textures/common/nodraw",
            "textures/common/nodraw", "textures/common/nodraw"
        };
        const char *wy_neg[6] = {
            "textures/common/nodraw", "textures/common/nodraw",
            "textures/common/nodraw", "textures/industrial/wall_panel",
            "textures/common/nodraw", "textures/common/nodraw"
        };
        const char *wy_pos[6] = {
            "textures/common/nodraw", "textures/common/nodraw",
            "textures/industrial/wall_panel", "textures/common/nodraw",
            "textures/common/nodraw", "textures/common/nodraw"
        };
        emit_valve220_box(mf, -512.0f, -512.0f, 0.0f, -496.0f, 512.0f, 384.0f, wx_neg);
        emit_valve220_box(mf,  496.0f, -512.0f, 0.0f,  512.0f, 512.0f, 384.0f, wx_pos);
        emit_valve220_box(mf, -496.0f, -512.0f, 0.0f,  496.0f, -496.0f, 384.0f, wy_neg);
        emit_valve220_box(mf, -496.0f,  496.0f, 0.0f,  496.0f,  512.0f, 384.0f, wy_pos);
    }
    /* Elevated walkable ledge platform (z = 64 > AAS_STEP 18) for ledge-drop reachability. */
    emit_valve220_uniform_box(mf, -400.0f, -400.0f, 0.0f, -96.0f, -96.0f, 64.0f, "textures/industrial/ledge_top");
    /* Invisible playerclip barrier + visible shoot-through grate (both 0x18 actor-clip). */
    emit_valve220_uniform_box(mf, 128.0f, -128.0f, 0.0f, 160.0f, 128.0f, 96.0f, "textures/common/playerclip");
    emit_valve220_uniform_box(mf, 208.0f, -128.0f, 0.0f, 224.0f, 128.0f, 96.0f, "textures/industrial/floor_grate");
    fprintf(mf, "}\n");

    /* Off-grid func_portal near +X wall -> snapped to 512x256 aperture at x=512, y=[-256,256], z=[0,256]. */
    fprintf(mf, "{\n\"classname\" \"func_portal\"\n");
    emit_valve220_uniform_box(mf, 492.0f, -210.0f, 12.0f, 512.0f, 230.0f, 250.0f, "textures/common/portal");
    fprintf(mf, "}\n");

    /* Two touching acoustic zones splitting room across x = 0. */
    fprintf(mf, "{\n\"classname\" \"trigger_sound_zone\"\n\"slot\" \"1\"\n");
    emit_valve220_uniform_box(mf, -512.0f, -512.0f, 0.0f, 0.0f, 512.0f, 384.0f, "textures/common/nodraw");
    fprintf(mf, "}\n");
    fprintf(mf, "{\n\"classname\" \"trigger_sound_zone\"\n\"slot\" \"3\"\n");
    emit_valve220_uniform_box(mf, 0.0f, -512.0f, 0.0f, 512.0f, 512.0f, 384.0f, "textures/common/nodraw");
    fprintf(mf, "}\n");

    /* Flight volume brush -> volume_flight_0.bcm (0x4000 trigger mask). */
    fprintf(mf, "{\n\"classname\" \"volume_flight\"\n");
    emit_valve220_uniform_box(mf, -256.0f, -256.0f, 128.0f, 256.0f, 256.0f, 320.0f, "textures/common/trigger");
    fprintf(mf, "}\n");

    /* Point light entity for 9-band .ambientsh baking. */
    fprintf(mf, "{\n\"classname\" \"light\"\n\"origin\" \"64 64 220\"\n\"_color\" \"1.0 0.85 0.65\"\n\"radius\" \"600\"\n}\n");
    fclose(mf);

    df_diag_list_t diags = { 0 };
    df_cook_world_req_t req;
    memset(&req, 0, sizeof(req));
    req.input_path = map_path;
    req.out_dir = out_dir;
    req.module_name = "v220_arena";
    req.snap_portals_512x256 = 1;
    req.bake_all_8_aas_classes = 1;

    int ok = df_cook_world(&req, &diags);
    if (!ok) {
        for (size_t i = 0; i < diags.count; i++) {
            fprintf(stderr, "diag[%zu]: %s: %s\n", i, diags.items[i].code, diags.items[i].message);
        }
    }
    CHECK(ok == 1, "df_cook_world succeeded on Valve 220 .map");
    CHECK(diags.error_count == 0u, "df_cook_world emitted zero errors");

    /* 1. Multi-mask BCM8 check */
    df_bcm_info_t bcm_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\world.bcm", out_dir);
    CHECK(df_validate_bcm8_file(pbuf, &bcm_info, &diags) == 1, "validate _combo/world.bcm");
    CHECK(bcm_info.model_mask == (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_ACTORCLIP),
          "BCM8 model_mask combines 0x01 solid and 0x18 shoot-through actor-clip");
    CHECK((bcm_info.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u,
          "BCM8 strictly clears forbidden 0x9400 mask bits");
    CHECK(bcm_info.solid_polygons > 0u, "BCM8 has solid 0x01 polygons");
    CHECK(bcm_info.actorclip_polygons > 0u, "BCM8 has shoot-through 0x18 polygons");
    CHECK(bcm_info.max_area_scratch_bytes <= DF_BCM_MAX_SCRATCH_BYTES,
          "BCM8 visited-primitive scratch <= 928 bytes");

    /* Flight volume BCM8 check */
    df_bcm_info_t fbcm_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\volume_flight_0.bcm", out_dir);
    CHECK(df_validate_bcm8_file(pbuf, &fbcm_info, &diags) == 1, "validate volume_flight_0.bcm");
    CHECK(fbcm_info.model_mask == DF_BCM_CONTENTS_TRIGGER && fbcm_info.trigger_brushes == 1u,
          "flight volume BCM8 carries 0x4000 trigger brush");

    /* 2. Render .bmodel material filtering check (caulk/nodraw/playerclip excluded; grate kept) */
    uint8_t *bm_bytes = NULL;
    size_t bm_len = 0u;
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\_world.bmodel", out_dir);
    CHECK(read_whole_file(pbuf, &bm_bytes, &bm_len) && bm_len > 64u, "read _world.bmodel");
    if (bm_bytes) {
        const uint8_t k_lmb[4] = { 0x1B, 0x4C, 0x4D, 0x42 };
        CHECK(memcmp(bm_bytes, k_lmb, 4u) == 0, "_world.bmodel has 0x1B4C4D42 LMB header");
        CHECK(bytes_contain_ascii(bm_bytes, bm_len, "floor_metal") == 1, "render bmodel keeps structural floor material");
        CHECK(bytes_contain_ascii(bm_bytes, bm_len, "floor_grate") == 1, "render bmodel keeps visible grate material");
        CHECK(bytes_contain_ascii(bm_bytes, bm_len, "caulk") == 0, "render bmodel strips caulk faces");
        CHECK(bytes_contain_ascii(bm_bytes, bm_len, "nodraw") == 0, "render bmodel strips nodraw faces");
        CHECK(bytes_contain_ascii(bm_bytes, bm_len, "playerclip") == 0, "render bmodel strips invisible playerclip faces");
        free(bm_bytes);
    }

    /* 3. Module .decl 512x256 portal snap check */
    uint8_t *decl_bytes = NULL;
    size_t decl_len = 0u;
    snprintf(pbuf, sizeof(pbuf), "%s\\v220_arena.decl", out_dir);
    CHECK(read_whole_file(pbuf, &decl_bytes, &decl_len) && decl_len > 64u, "read v220_arena.decl");
    if (decl_bytes) {
        CHECK(bytes_contain_ascii(decl_bytes, decl_len,
              "b[0] = { x = 512.0000; y = -256.0000; z = 0.0000; }; b[1] = { x = 512.0000; y = 256.0000; z = 256.0000; }") == 1,
              "func_portal snapped to exact 512x256 SnapMap aperture coordinates");
        free(decl_bytes);
    }

    /* 4. All 8 native DOOM 2016 AAS2 navigation classes check */
    for (int cls = 0; cls < DF_AAS_CLASS_COUNT; cls++) {
        df_aas_info_t aas_info;
        snprintf(pbuf, sizeof(pbuf), "%s\\v220_arena%s", out_dir, df_aas_class_extension(cls));
        CHECK(df_validate_aas2_file(pbuf, &aas_info, &diags) == 1, df_aas_class_extension(cls));
        CHECK(aas_info.node_count >= 2u, "AAS2 enforces numNodes >= 2 crash gate");
        CHECK(aas_info.area_count >= 2u, "AAS2 contains walkable areas");
        CHECK(strcmp(aas_info.class_name, df_aas_class_name(cls)) == 0, "AAS2 embeds exact 65-byte class tag");
        if (cls == DF_AAS_PLAYER || cls == DF_AAS_BOTPLAYER || cls == DF_AAS_MONSTER48) {
            CHECK(aas_info.walk_reach_count > 0u, "AAS2 encodes bidirectional walk/step reachabilities");
            CHECK(aas_info.ledge_drop_reach_count > 0u, "AAS2 encodes directed ledge-drop reachabilities from z=64 ledge");
        }
    }

    /* 5. Multi-zone SND v11 (.sbsp) check */
    df_sbsp_info_t sbsp_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\v220_arena.sbsp", out_dir);
    CHECK(df_validate_sbsp_file(pbuf, &sbsp_info, &diags) == 1, "validate multi-zone .sbsp");
    CHECK(sbsp_info.area_count == 3u, "multi-zone .sbsp has sentinel + 2 sound zones");
    CHECK(sbsp_info.portal_face_count == 1u, "multi-zone .sbsp emits shared x=0 acoustic portal");
    CHECK(sbsp_info.node_count >= 2u && sbsp_info.environment_count == 4u,
          "multi-zone .sbsp encodes KD nodes and max_slot + 1 environments");

    /* 6. Default & standalone 9-band .ambientsh checks */
    df_ambientsh_info_t sh_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\v220_arena.ambientsh", out_dir);
    CHECK(df_validate_ambientsh_file(pbuf, &sh_info, &diags) == 1, "validate default cooked .ambientsh");
    CHECK(sh_info.magic == 0x21155702u && sh_info.has_nonzero_irradiance == 1 && sh_info.max_dag_depth <= 11u,
          "default .ambientsh has magic 0x21155702, non-zero irradiance, and DAG depth <= 11");

    char custom_sh[MAX_PATH + 64];
    snprintf(custom_sh, sizeof(custom_sh), "%s\\custom_baked.ambientsh", out_dir);
    df_cook_light_req_t lreq;
    memset(&lreq, 0, sizeof(lreq));
    lreq.world_dir = out_dir;
    lreq.out_ambientsh_path = custom_sh;
    lreq.grid_x = 4;
    lreq.grid_y = 4;
    lreq.grid_z = 2;
    lreq.ambient_rgb[0] = 0.08f;
    lreq.ambient_rgb[1] = 0.09f;
    lreq.ambient_rgb[2] = 0.12f;
    CHECK(df_cook_ambientsh(&lreq, &diags) == 1, "standalone df_cook_ambientsh succeeded");
    CHECK(df_validate_ambientsh_file(custom_sh, &sh_info, &diags) == 1, "validate standalone .ambientsh");
    CHECK(sh_info.sample_count >= 16u && sh_info.max_dag_depth <= 11u && sh_info.has_nonzero_irradiance == 1,
          "standalone 4x4x2 .ambientsh baked unique probes and valid octree DAG");

    df_diag_list_free(&diags);
}

static void test_doom3_brushdef3_and_convex_aas(const char *tmp_root)
{
    char map_path[MAX_PATH], out_dir[MAX_PATH], pbuf[MAX_PATH + 64];
    snprintf(map_path, sizeof(map_path), "%s\\d3_bd3.map", tmp_root);
    snprintf(out_dir, sizeof(out_dir), "%s\\out_bd3", tmp_root);

    FILE *mf = NULL;
    CHECK(fopen_s(&mf, map_path, "wb") == 0 && mf != NULL, "create DOOM 3 Version 2 brushDef3 .map");
    if (!mf) return;

    fprintf(mf, "Version 2\n// entity 0\n{\n\"classname\" \"worldspawn\"\n");
    /* Simple single-slab convex floor + monster_clip column + 7-plane chamfered brush. */
    emit_bd3_box(mf, -384.0f, -384.0f, -16.0f, 384.0f, 384.0f, 0.0f, "textures/base_floor/metal_floor");
    emit_bd3_box(mf, 160.0f, 160.0f, 0.0f, 224.0f, 224.0f, 128.0f, "textures/common/monster_clip");

    /* 7-plane beveled pillar (AABB [-224,-224,0]..[-160,-160,128] clipped by 45-degree bevel plane) */
    fprintf(mf, "{\nbrushDef3\n{\n");
    fprintf(mf, " ( -1 0 0 224 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/pillar\" 0 0 0\n");
    fprintf(mf, " (  1 0 0 160 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/pillar\" 0 0 0\n");
    fprintf(mf, " ( 0 -1 0 224 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/pillar\" 0 0 0\n");
    fprintf(mf, " ( 0  1 0 160 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/pillar\" 0 0 0\n");
    fprintf(mf, " ( 0 0 -1 0 )   ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/common/caulk\" 0 0 0\n");
    fprintf(mf, " ( 0 0  1 -128 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/pillar\" 0 0 0\n");
    fprintf(mf, " ( 0.70710678 0.70710678 0 240.4163 ) ( ( 0.015625 0 0 ) ( 0 0.015625 0 ) ) \"textures/base_wall/bevel\" 0 0 0\n");
    fprintf(mf, "}\n}\n}\n");
    fclose(mf);

    df_diag_list_t diags = { 0 };
    df_cook_world_req_t req;
    memset(&req, 0, sizeof(req));
    req.input_path = map_path;
    req.out_dir = out_dir;
    req.module_name = "bd3_room";
    req.snap_portals_512x256 = 0;
    req.bake_all_8_aas_classes = 1;

    CHECK(df_cook_world(&req, &diags) == 1, "df_cook_world succeeded on DOOM 3 brushDef3 .map");

    df_bcm_info_t bcm_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\world.bcm", out_dir);
    CHECK(df_validate_bcm8_file(pbuf, &bcm_info, &diags) == 1, "validate brushDef3 world.bcm");
    CHECK(bcm_info.model_mask == (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_ACTORCLIP),
          "brushDef3 BCM8 combines solid 0x01 and monster_clip 0x18");
    CHECK((bcm_info.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u, "brushDef3 BCM8 has 0x9400 cleared");

    for (int cls = 0; cls < DF_AAS_CLASS_COUNT; cls++) {
        df_aas_info_t aas_info;
        snprintf(pbuf, sizeof(pbuf), "%s\\bd3_room%s", out_dir, df_aas_class_extension(cls));
        CHECK(df_validate_aas2_file(pbuf, &aas_info, &diags) == 1, "validate brushDef3 AAS2 class");
        CHECK(aas_info.node_count >= 2u, "brushDef3 AAS2 enforces numNodes >= 2");
    }

    df_sbsp_info_t sbsp_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\bd3_room.sbsp", out_dir);
    CHECK(df_validate_sbsp_file(pbuf, &sbsp_info, &diags) == 1, "validate single-zone brushDef3 .sbsp");
    CHECK(sbsp_info.area_count == 2u && sbsp_info.node_count == 7u && sbsp_info.portal_face_count == 0u,
          "single-zone .sbsp emits 6-plane box shell with 1 occupied area");

    df_diag_list_free(&diags);
}

static void test_highpoly_obj_bcm8_kd_partition(const char *tmp_root)
{
    char obj_path[MAX_PATH], out_dir[MAX_PATH], pbuf[MAX_PATH + 64];
    snprintf(obj_path, sizeof(obj_path), "%s\\terrain_split.obj", tmp_root);
    snprintf(out_dir, sizeof(out_dir), "%s\\out_obj", tmp_root);

    FILE *of = NULL;
    CHECK(fopen_s(&of, obj_path, "wb") == 0 && of != NULL, "create high-poly .obj");
    if (!of) return;

    /* 32 x 28 grid = 1,792 triangles (> 1,200 leaf threshold -> forces KD-BSP multi-leaf split). */
    const int NX = 32, NY = 28;
    for (int iy = 0; iy <= NY; iy++) {
        for (int ix = 0; ix <= NX; ix++) {
            float x = -512.0f + (1024.0f * (float)ix) / (float)NX;
            float y = -512.0f + (1024.0f * (float)iy) / (float)NY;
            float z = 4.0f * sinf(0.3f * (float)ix) * cosf(0.3f * (float)iy);
            fprintf(of, "v %.3f %.3f %.3f\n", x, y, z);
        }
    }
    fprintf(of, "usemtl industrial_floor\n");
    for (int iy = 0; iy < NY; iy++) {
        if (iy == NY - 2) fprintf(of, "usemtl catwalk_grate\n");
        for (int ix = 0; ix < NX; ix++) {
            int i00 = iy * (NX + 1) + ix + 1;
            int i10 = i00 + 1;
            int i01 = (iy + 1) * (NX + 1) + ix + 1;
            int i11 = i01 + 1;
            fprintf(of, "f %d %d %d\n", i00, i10, i11);
            fprintf(of, "f %d %d %d\n", i00, i11, i01);
        }
    }
    fclose(of);

    df_diag_list_t diags = { 0 };
    df_cook_world_req_t req;
    memset(&req, 0, sizeof(req));
    req.input_path = obj_path;
    req.out_dir = out_dir;
    req.module_name = "obj_split";
    req.snap_portals_512x256 = 0;
    req.bake_all_8_aas_classes = 0; /* also exercises default 3-class SnapMap mode */

    CHECK(df_cook_world(&req, &diags) == 1, "df_cook_world succeeded on high-poly .obj");

    df_bcm_info_t bcm_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\world.bcm", out_dir);
    CHECK(df_validate_bcm8_file(pbuf, &bcm_info, &diags) == 1, "validate multi-leaf split world.bcm");
    CHECK(bcm_info.outer_node_count >= 1u && bcm_info.area_count >= 2u,
          "BCM8 auto-KD-partitioned >1200-tri mesh into multiple leaves");
    CHECK(bcm_info.max_area_scratch_bytes <= DF_BCM_MAX_SCRATCH_BYTES,
          "every split BCM8 leaf stays <= 928-byte scratch bitset limit");
    CHECK(bcm_info.max_area_edges <= DF_BCM_MAX_EDGES,
          "every split BCM8 leaf stays <= 16384-edge 14-bit limit");
    CHECK(bcm_info.solid_polygons > 0u && bcm_info.actorclip_polygons > 0u,
          "high-poly .obj preserves both 0x01 solid and 0x18 catwalk_grate masks");

    df_diag_list_free(&diags);
}

static void test_glb_and_fbx_world_cook(const char *tmp_root)
{
    /* 1. Synthesize a binary glTF 2.0 (.glb) 512x512 floor room and cook end-to-end. */
    char glb_path[MAX_PATH], glb_out[MAX_PATH], pbuf[MAX_PATH + 64];
    snprintf(glb_path, sizeof(glb_path), "%s\\room_floor.glb", tmp_root);
    snprintf(glb_out, sizeof(glb_out), "%s\\out_glb", tmp_root);

    const char *gltf_json =
        "{\"asset\":{\"version\":\"2.0\"},"
        "\"buffers\":[{\"byteLength\":60}],"
        "\"bufferViews\":[{\"buffer\":0,\"byteOffset\":0,\"byteLength\":48},"
                        "{\"buffer\":0,\"byteOffset\":48,\"byteLength\":12}],"
        "\"accessors\":[{\"bufferView\":0,\"componentType\":5126,\"count\":4,\"type\":\"VEC3\"},"
                      "{\"bufferView\":1,\"componentType\":5123,\"count\":6,\"type\":\"SCALAR\"}],"
        "\"materials\":[{\"name\":\"uac_glb_floor\"}],"
        "\"meshes\":[{\"primitives\":[{\"attributes\":{\"POSITION\":0},\"indices\":1,\"material\":0}]}],"
        "\"nodes\":[{\"mesh\":0}],\"scenes\":[{\"nodes\":[0]}],\"scene\":0}";
    size_t jlen = strlen(gltf_json);
    size_t jpad = (jlen + 3u) & ~3u;
    float pos4[12] = {
        -256.0f, -256.0f, 0.0f,
         256.0f, -256.0f, 0.0f,
         256.0f,  256.0f, 0.0f,
        -256.0f,  256.0f, 0.0f
    };
    uint16_t idx6[6] = { 0u, 1u, 2u, 0u, 2u, 3u };
    uint32_t bin_len = 60u;
    uint32_t total_len = (uint32_t)(12u + 8u + jpad + 8u + bin_len);

    FILE *gf = NULL;
    CHECK(fopen_s(&gf, glb_path, "wb") == 0 && gf != NULL, "create binary .glb room");
    if (gf) {
        uint32_t hdr[3] = { 0x46546C67u, 2u, total_len };
        uint32_t jchk[2] = { (uint32_t)jpad, 0x4E4F534Au };
        uint32_t bchk[2] = { bin_len, 0x004E4942u };
        fwrite(hdr, 4u, 3u, gf);
        fwrite(jchk, 4u, 2u, gf);
        fwrite(gltf_json, 1u, jlen, gf);
        for (size_t p = jlen; p < jpad; p++) fputc(' ', gf);
        fwrite(bchk, 4u, 2u, gf);
        fwrite(pos4, 4u, 12u, gf);
        fwrite(idx6, 2u, 6u, gf);
        fclose(gf);
    }

    df_diag_list_t diags = { 0 };
    df_cook_world_req_t req = { glb_path, glb_out, "glb_room", 0, 1 };
    CHECK(df_cook_world(&req, &diags) == 1, "df_cook_world succeeded on binary .glb");
    df_bcm_info_t bcm_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\world.bcm", glb_out);
    CHECK(df_validate_bcm8_file(pbuf, &bcm_info, &diags) == 1 && bcm_info.solid_polygons >= 2u,
          ".glb room emitted valid BCM8 solid collision");
    df_aas_info_t aas_info;
    snprintf(pbuf, sizeof(pbuf), "%s\\glb_room.baas_player", glb_out);
    CHECK(df_validate_aas2_file(pbuf, &aas_info, &diags) == 1 && aas_info.node_count >= 2u,
          ".glb room emitted valid AAS2 navigation with numNodes >= 2");

    /* 2. Synthesize an ASCII FBX 7.4 room (loaded via ufbx) and cook end-to-end. */
    char fbx_path[MAX_PATH], fbx_out[MAX_PATH];
    snprintf(fbx_path, sizeof(fbx_path), "%s\\room_floor.fbx", tmp_root);
    snprintf(fbx_out, sizeof(fbx_out), "%s\\out_fbx", tmp_root);
    const char *fbx_ascii =
        "; FBX 7.4.0 project file\n"
        "FBXHeaderExtension:  {\n"
        "\tFBXHeaderVersion: 1003\n"
        "\tFBXVersion: 7400\n"
        "}\n"
        "GlobalSettings:  {\n"
        "\tVersion: 1000\n"
        "\tProperties70:  {\n"
        "\t\tP: \"UpAxis\", \"int\", \"Integer\", \"\",2\n"
        "\t\tP: \"UpAxisSign\", \"int\", \"Integer\", \"\",1\n"
        "\t\tP: \"FrontAxis\", \"int\", \"Integer\", \"\",1\n"
        "\t\tP: \"FrontAxisSign\", \"int\", \"Integer\", \"\",-1\n"
        "\t\tP: \"CoordAxis\", \"int\", \"Integer\", \"\",0\n"
        "\t\tP: \"CoordAxisSign\", \"int\", \"Integer\", \"\",1\n"
        "\t}\n"
        "}\n"
        "Objects:  {\n"
        "\tGeometry: 100, \"Geometry::Floor\", \"Mesh\" {\n"
        "\t\tVertices: *12 {\n"
        "\t\t\ta: -256,-256,0,256,-256,0,256,256,0,-256,256,0\n"
        "\t\t}\n"
        "\t\tPolygonVertexIndex: *4 {\n"
        "\t\t\ta: 0,1,2,-4\n"
        "\t\t}\n"
        "\t}\n"
        "\tModel: 200, \"Model::Floor\", \"Mesh\" {\n"
        "\t\tVersion: 232\n"
        "\t}\n"
        "\tMaterial: 300, \"Material::uac_fbx_floor\", \"\" {\n"
        "\t}\n"
        "}\n"
        "Connections:  {\n"
        "\tC: \"OO\",200,0\n"
        "\tC: \"OO\",100,200\n"
        "\tC: \"OO\",300,200\n"
        "}\n";
    FILE *ff = NULL;
    CHECK(fopen_s(&ff, fbx_path, "wb") == 0 && ff != NULL, "create ASCII .fbx room");
    if (ff) {
        fwrite(fbx_ascii, 1u, strlen(fbx_ascii), ff);
        fclose(ff);
    }
    df_cook_world_req_t freq = { fbx_path, fbx_out, "fbx_room", 0, 1 };
    CHECK(df_cook_world(&freq, &diags) == 1, "df_cook_world succeeded on .fbx via ufbx");
    snprintf(pbuf, sizeof(pbuf), "%s\\_combo\\world.bcm", fbx_out);
    CHECK(df_validate_bcm8_file(pbuf, &bcm_info, &diags) == 1 && bcm_info.solid_polygons >= 2u,
          ".fbx room emitted valid BCM8 solid collision");
    snprintf(pbuf, sizeof(pbuf), "%s\\fbx_room.baas_monster48", fbx_out);
    CHECK(df_validate_aas2_file(pbuf, &aas_info, &diags) == 1 && aas_info.node_count >= 2u,
          ".fbx room emitted valid AAS2 navigation with numNodes >= 2");

    df_diag_list_free(&diags);
}

int main(void)
{
    char tmp_dir[MAX_PATH];
    DWORD tlen = GetTempPathA(MAX_PATH, tmp_dir);
    char work_dir[MAX_PATH];
    snprintf(work_dir, sizeof(work_dir), "%sdf_world_test_%lu",
             (tlen > 0 && tlen < MAX_PATH) ? tmp_dir : ".\\",
             (unsigned long)GetCurrentProcessId());
    remove_dir_recursive(work_dir);
    CreateDirectoryA(work_dir, NULL);

    test_valve220_full_arena(work_dir);
    test_doom3_brushdef3_and_convex_aas(work_dir);
    test_highpoly_obj_bcm8_kd_partition(work_dir);
    test_glb_and_fbx_world_cook(work_dir);

    remove_dir_recursive(work_dir);

    printf("cook_world_map_test: %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
