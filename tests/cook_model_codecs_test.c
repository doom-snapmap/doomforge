/* cook_model_codecs_test.c -- Hermetic binary round-trip verification suite
 * for static .bmodel (+ UV1 lightmap unwrap & material rebind), 12-joint rigged
 * .gltf -> .bmd6skl / .bmd6model / .bmd6anim (enforcing both R-004 invariants),
 * multi-piece breakables .dmodel, and particle meshes .pmodel.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cook/df_cook.h"
#include "cook/model/df_model_ext.h"
#include "snappack.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static int write_bytes_file(const char *path, const void *data, size_t len)
{
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    size_t n = len ? fwrite(data, 1, len, f) : 0;
    fclose(f);
    return n == len;
}

static uint8_t *read_bytes_file(const char *path, size_t *out_len)
{
    *out_len = 0;
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0) { fclose(f); return NULL; }
    uint8_t *b = (uint8_t *)malloc((size_t)sz + 1u);
    if (!b) { fclose(f); return NULL; }
    if (sz > 0 && fread(b, 1, (size_t)sz, f) != (size_t)sz) {
        free(b);
        fclose(f);
        return NULL;
    }
    fclose(f);
    b[sz] = 0;
    *out_len = (size_t)sz;
    return b;
}

static float rd_be_f32(const uint8_t *p)
{
    uint32_t u = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
    float f = 0.0f;
    memcpy(&f, &u, 4u);
    return f;
}

/* Verify SnapMap+ runtime snappack recognizes and losslessly transposes the cooked binary! */
static int verify_snappack_roundtrip(const uint8_t *raw, size_t len, unsigned expected_mod)
{
    spk_span *spans = NULL;
    size_t nspans = spk_plan(raw, len, &spans);
    if (nspans == 0 || !spans) {
        free(spans);
        return 0;
    }
    int mod_ok = (spans[0].module == expected_mod);
    int rt_ok = 1;
    for (size_t i = 0; i < nspans; ++i) {
        size_t cap = spans[i].size * 2u + 4096u;
        uint8_t *enc = (uint8_t *)malloc(cap);
        uint8_t *dec = (uint8_t *)malloc(spans[i].size ? spans[i].size : 1u);
        size_t stored = spk_encode(raw, len, &spans[i], enc, cap);
        if (stored == 0 || !spk_decode(enc, stored, dec, spans[i].size) ||
            memcmp(dec, raw + spans[i].offset, spans[i].size) != 0) {
            rt_ok = 0;
        }
        free(enc);
        free(dec);
    }
    free(spans);
    return mod_ok && rt_ok;
}

/* 1. Static .OBJ -> .bmodel with scale & automatic UV1 lightmap unwrap */
static void test_obj_static_bmodel_uv1(const char *tmp_dir)
{
    const char *obj_src =
        "# Simple unit cube without UV1\n"
        "o room_box\n"
        "usemtl materials/test/wall_a\n"
        "v -1 -1 -1\n"
        "v  1 -1 -1\n"
        "v  1  1 -1\n"
        "v -1  1 -1\n"
        "v -1 -1  1\n"
        "v  1 -1  1\n"
        "v  1  1  1\n"
        "v -1  1  1\n"
        "vt 0 0\n"
        "vt 1 0\n"
        "vt 1 1\n"
        "vt 0 1\n"
        "f 1/1 4/4 3/3 2/2\n"
        "f 5/1 6/2 7/3 8/4\n"
        "f 1/1 2/2 6/3 5/4\n"
        "f 3/1 4/2 8/3 7/4\n"
        "f 1/1 5/2 8/3 4/4\n"
        "f 2/1 3/2 7/3 6/4\n";

    char obj_path[1200], bmodel_path[1200];
    snprintf(obj_path, sizeof(obj_path), "%s\\room_box.obj", tmp_dir);
    snprintf(bmodel_path, sizeof(bmodel_path), "%s\\room_box.bmodel", tmp_dir);
    CHECK(write_bytes_file(obj_path, obj_src, strlen(obj_src)), "wrote room_box.obj");

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    df_cook_model_req_t req;
    memset(&req, 0, sizeof(req));
    req.kind = DF_MODEL_STATIC_BMODEL;
    req.input_path = obj_path;
    req.output_path = bmodel_path;
    req.scale = 16.0f;
    req.auto_uv_unwrap_uv1 = 1;

    CHECK(df_cook_model(&req, &diags) == 1, "df_cook_model DF_MODEL_STATIC_BMODEL (.obj) succeeded");

    size_t raw_len = 0;
    uint8_t *raw = read_bytes_file(bmodel_path, &raw_len);
    CHECK(raw != NULL && raw_len > 128u, "cooked .bmodel exists on disk");
    if (raw) {
        CHECK(verify_snappack_roundtrip(raw, raw_len, SPK_MOD_GEOM), "snappack SPK_MOD_GEOM round-trips cooked .bmodel");

        df_bmodel_parsed_t parsed;
        CHECK(df_bmodel_parse(raw, raw_len, &parsed, &diags) == 1, "df_bmodel_parse accepted cooked .bmodel");
        CHECK(parsed.surface_count == 1u, ".bmodel has 1 draw surface");
        if (parsed.surface_count == 1u) {
            const df_bmodel_surface_t *sf = &parsed.surfaces[0];
            CHECK(strcmp(sf->material, "materials/test/wall_a") == 0, ".bmodel material preserved");
            CHECK(sf->index_count == 36u, "cube triangulated to 12 triangles (36 indices)");
            CHECK(sf->vert_count == 24u, "UV1 chart unwrap split 6 cube faces into 24 seam-free vertices");
            CHECK(fabsf(sf->bmin[0] + 16.0f) < 1e-3f && fabsf(sf->bmax[0] - 16.0f) < 1e-3f, ".bmodel scale=16 bounds accurate");

            int uv1_in_range = 1;
            int uv1_nonzero = 0;
            for (uint32_t v = 0; v < sf->vert_count; ++v) {
                const uint8_t *dv = sf->verts_raw + (size_t)v * 48u;
                float u1 = rd_be_f32(dv + 0x20u);
                float v1 = rd_be_f32(dv + 0x24u);
                if (u1 < 0.01f || u1 > 0.99f || v1 < 0.01f || v1 > 0.99f) uv1_in_range = 0;
                if (u1 > 0.05f || v1 > 0.05f) uv1_nonzero = 1;
            }
            CHECK(uv1_in_range && uv1_nonzero, "auto_uv_unwrap_uv1 packed lightmap UV1 into [0.02, 0.98]^2");
        }
        df_bmodel_free(&parsed);
        free(raw);
    }
    df_diag_list_free(&diags);
}

/* 2. .glTF -> .bmodel + DF_MODEL_REBIND_MATERIALS byte-preserving rebind */
static void test_gltf_bmodel_and_rebind(const char *tmp_dir)
{
    /* Minimal binary buffer for 2-material triangle pair */
    float pos[18] = {
        0.0f, 0.0f, 0.0f,   2.0f, 0.0f, 0.0f,   0.0f, 2.0f, 0.0f,
        0.0f, 0.0f, 1.0f,   2.0f, 0.0f, 1.0f,   0.0f, 2.0f, 1.0f
    };
    float uvs[12] = {
        0.0f, 0.0f,  1.0f, 0.0f,  0.0f, 1.0f,
        0.0f, 0.0f,  1.0f, 0.0f,  0.0f, 1.0f
    };
    uint16_t idx[6] = { 0, 1, 2,  0, 1, 2 };

    uint8_t bin_buf[sizeof(pos) + sizeof(uvs) + sizeof(idx)];
    memcpy(bin_buf, pos, sizeof(pos));
    memcpy(bin_buf + sizeof(pos), uvs, sizeof(uvs));
    memcpy(bin_buf + sizeof(pos) + sizeof(uvs), idx, sizeof(idx));

    char bin_path[1200], gltf_path[1200], bmodel_path[1200], rebound_path[1200];
    snprintf(bin_path, sizeof(bin_path), "%s\\prop.bin", tmp_dir);
    snprintf(gltf_path, sizeof(gltf_path), "%s\\prop.gltf", tmp_dir);
    snprintf(bmodel_path, sizeof(bmodel_path), "%s\\prop.bmodel", tmp_dir);
    snprintf(rebound_path, sizeof(rebound_path), "%s\\prop_rebound.bmodel", tmp_dir);
    CHECK(write_bytes_file(bin_path, bin_buf, sizeof(bin_buf)), "wrote prop.bin");

    char gltf_json[4096];
    snprintf(gltf_json, sizeof(gltf_json),
        "{\n"
        "  \"asset\": { \"version\": \"2.0\" },\n"
        "  \"buffers\": [{ \"uri\": \"prop.bin\", \"byteLength\": %u }],\n"
        "  \"bufferViews\": [\n"
        "    { \"buffer\": 0, \"byteOffset\": 0, \"byteLength\": 36 },\n"
        "    { \"buffer\": 0, \"byteOffset\": 36, \"byteLength\": 36 },\n"
        "    { \"buffer\": 0, \"byteOffset\": 72, \"byteLength\": 24 },\n"
        "    { \"buffer\": 0, \"byteOffset\": 96, \"byteLength\": 24 },\n"
        "    { \"buffer\": 0, \"byteOffset\": 120, \"byteLength\": 6 },\n"
        "    { \"buffer\": 0, \"byteOffset\": 126, \"byteLength\": 6 }\n"
        "  ],\n"
        "  \"accessors\": [\n"
        "    { \"bufferView\": 0, \"componentType\": 5126, \"count\": 3, \"type\": \"VEC3\", \"min\": [0,0,0], \"max\": [2,2,0] },\n"
        "    { \"bufferView\": 1, \"componentType\": 5126, \"count\": 3, \"type\": \"VEC3\", \"min\": [0,0,1], \"max\": [2,2,1] },\n"
        "    { \"bufferView\": 2, \"componentType\": 5126, \"count\": 3, \"type\": \"VEC2\" },\n"
        "    { \"bufferView\": 3, \"componentType\": 5126, \"count\": 3, \"type\": \"VEC2\" },\n"
        "    { \"bufferView\": 4, \"componentType\": 5123, \"count\": 3, \"type\": \"SCALAR\" },\n"
        "    { \"bufferView\": 5, \"componentType\": 5123, \"count\": 3, \"type\": \"SCALAR\" }\n"
        "  ],\n"
        "  \"materials\": [\n"
        "    { \"name\": \"materials/prop/old_metal\" },\n"
        "    { \"name\": \"materials/prop/old_trim\" }\n"
        "  ],\n"
        "  \"meshes\": [{\n"
        "    \"name\": \"prop_mesh\",\n"
        "    \"primitives\": [\n"
        "      { \"attributes\": { \"POSITION\": 0, \"TEXCOORD_0\": 2 }, \"indices\": 4, \"material\": 0 },\n"
        "      { \"attributes\": { \"POSITION\": 1, \"TEXCOORD_0\": 3 }, \"indices\": 5, \"material\": 1 }\n"
        "    ]\n"
        "  }],\n"
        "  \"nodes\": [{ \"name\": \"prop_node\", \"mesh\": 0 }],\n"
        "  \"scenes\": [{ \"nodes\": [0] }],\n"
        "  \"scene\": 0\n"
        "}\n",
        (unsigned)sizeof(bin_buf));
    CHECK(write_bytes_file(gltf_path, gltf_json, strlen(gltf_json)), "wrote prop.gltf");

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    df_cook_model_req_t req;
    memset(&req, 0, sizeof(req));
    req.kind = DF_MODEL_STATIC_BMODEL;
    req.input_path = gltf_path;
    req.output_path = bmodel_path;
    req.scale = 1.0f;
    CHECK(df_cook_model(&req, &diags) == 1, "df_cook_model (.gltf -> .bmodel) succeeded");

    /* Rebind material 0 via old=new rule syntax while keeping material 1 untouched */
    df_cook_model_req_t rreq;
    memset(&rreq, 0, sizeof(rreq));
    rreq.kind = DF_MODEL_REBIND_MATERIALS;
    rreq.input_path = bmodel_path;
    rreq.output_path = rebound_path;
    rreq.material_path = "materials/prop/old_metal=materials/custom/rebound_chrome_albedo";
    CHECK(df_cook_model(&rreq, &diags) == 1, "df_cook_model DF_MODEL_REBIND_MATERIALS succeeded");

    size_t len_a = 0, len_b = 0;
    uint8_t *raw_a = read_bytes_file(bmodel_path, &len_a);
    uint8_t *raw_b = read_bytes_file(rebound_path, &len_b);
    CHECK(raw_a != NULL && raw_b != NULL, "read original and rebound .bmodel files");
    if (raw_a && raw_b) {
        char **mnames = NULL;
        size_t mcount = 0;
        CHECK(df_bmodel_inspect_materials(raw_b, len_b, &mnames, &mcount, &diags) == 1, "df_bmodel_inspect_materials succeeded");
        CHECK(mcount == 2u, "rebound .bmodel still has 2 distinct materials");
        if (mcount == 2u) {
            CHECK(strcmp(mnames[0], "materials/custom/rebound_chrome_albedo") == 0, "slot 0 rebound to target material");
            CHECK(strcmp(mnames[1], "materials/prop/old_trim") == 0, "slot 1 preserved verbatim");
        }
        df_bmodel_free_material_list(mnames, mcount);

        df_bmodel_parsed_t pa, pb;
        CHECK(df_bmodel_parse(raw_a, len_a, &pa, &diags) && df_bmodel_parse(raw_b, len_b, &pb, &diags),
              "both original and rebound .bmodel parse cleanly");
        CHECK(pa.surfaces[0].mat_hash_be != pb.surfaces[0].mat_hash_be, "rebound material CRC32 updated");
        CHECK(memcmp(pa.surfaces[0].verts_raw, pb.surfaces[0].verts_raw, (size_t)pa.surfaces[0].vert_count * 48u) == 0,
              "rebind preserved surface 0 48-byte vertex stream byte-for-byte");
        CHECK(memcmp(pa.surfaces[1].verts_raw, pb.surfaces[1].verts_raw, (size_t)pa.surfaces[1].vert_count * 48u) == 0,
              "rebind preserved surface 1 48-byte vertex stream byte-for-byte");
        df_bmodel_free(&pa);
        df_bmodel_free(&pb);
    }
    free(raw_a);
    free(raw_b);
    df_diag_list_free(&diags);
}

/* 3. Rigged 12-Joint .glTF -> .bmd6skl + .bmd6model + .bmd6anim (explicitly proving R-004 8 < nj < 24 padding!) */
static void test_rigged_12joint_md6_and_anim(const char *tmp_dir)
{
    /* Build a 12-joint chain (j0..j11, NO "origin" node!) in Y-up glTF space:
     *   j_k at Y = k * 2.0, skinned 4-vertex quad strip + 1 morph target + 0.5s animation clip
     *   rotating all 12 joints and translating j0!
     * Notice: 12 joints + auto-"origin" = 13 joints, which lies squarely inside the R-004
     * 8 < nj < 24 DecodeMD6Anim SIMD stack corruption window, so BOTH .bmd6skl AND .bmd6anim
     * MUST pad out to 24 joints!
     */
    typedef struct rig_bin_s {
        float    pos[4 * 3];
        float    uv[4 * 2];
        uint16_t joints[4 * 4];
        float    weights[4 * 4];
        float    morph_dpos[4 * 3];
        uint16_t indices[6];
        uint16_t pad_u16;
        float    ibms[12 * 16];
        float    anim_times[5];
        float    anim_rots[12][5][4];
        float    anim_pos0[5][3];
    } rig_bin_t;

    rig_bin_t rb;
    memset(&rb, 0, sizeof(rb));

    /* 4 vertices in Y-up space */
    float p4[4][3] = {
        { -1.0f,  0.0f, 0.0f },
        {  1.0f,  0.0f, 0.0f },
        {  1.0f, 22.0f, 0.0f },
        { -1.0f, 22.0f, 0.0f }
    };
    memcpy(rb.pos, p4, sizeof(p4));
    float uv4[4][2] = { {0,0}, {1,0}, {1,1}, {0,1} };
    memcpy(rb.uv, uv4, sizeof(uv4));

    /* Vertex skin weights referencing up to 4 bones across the 12-joint chain */
    uint16_t j4[4][4] = {
        { 0, 1, 2, 3 },
        { 1, 2, 3, 4 },
        { 8, 9, 10, 11 },
        { 11, 10, 9, 8 }
    };
    float w4[4][4] = {
        { 0.55f, 0.25f, 0.12f, 0.08f },
        { 0.60f, 0.20f, 0.15f, 0.05f },
        { 0.50f, 0.30f, 0.15f, 0.05f },
        { 0.70f, 0.20f, 0.10f, 0.00f }
    };
    memcpy(rb.joints, j4, sizeof(j4));
    memcpy(rb.weights, w4, sizeof(w4));

    /* Blendshape / wound morph delta on vertex 2 */
    rb.morph_dpos[2 * 3 + 0] = 0.5f;
    rb.morph_dpos[2 * 3 + 1] = 0.25f;
    rb.morph_dpos[2 * 3 + 2] = -0.5f;

    uint16_t idx6[6] = { 0, 1, 2,  0, 2, 3 };
    memcpy(rb.indices, idx6, sizeof(idx6));

    /* Column-major glTF inverseBindMatrices: joint k is at world Y = 2.0 * k -> IBM translates by -2.0 * k on Y */
    for (int j = 0; j < 12; ++j) {
        float *m = &rb.ibms[j * 16];
        m[0] = 1.0f; m[5] = 1.0f; m[10] = 1.0f; m[15] = 1.0f;
        m[13] = -2.0f * (float)j;
    }

    /* 5 animation keyframes over 0.0 .. 2.4s (at 30 fps -> 73 frames: 0..72, spanning 2 R1 framesets > 62 frames!) */
    for (int k = 0; k < 5; ++k) {
        rb.anim_times[k] = 0.6f * (float)k;
        float frac = (float)k / 4.0f;
        rb.anim_pos0[k][0] = 4.0f * frac; /* moves +4 along X */
        rb.anim_pos0[k][1] = 0.0f;
        rb.anim_pos0[k][2] = 0.0f;
        for (int j = 0; j < 12; ++j) {
            /* Rotate every one of the 12 joints around Y so all 12 joints have varying rotations! */
            float angle = (0.15f + 0.03f * (float)j) * frac;
            rb.anim_rots[j][k][0] = 0.0f;
            rb.anim_rots[j][k][1] = sinf(angle * 0.5f); /* glTF +Y rotation -> DOOM +Z yaw! */
            rb.anim_rots[j][k][2] = 0.0f;
            rb.anim_rots[j][k][3] = cosf(angle * 0.5f);
        }
    }

    char bin_path[1200], gltf_path[1200], mesh_path[1200], skl_path[1200], decl_path[1200], anim_path[1200];
    snprintf(bin_path,  sizeof(bin_path),  "%s\\rig12.bin", tmp_dir);
    snprintf(gltf_path, sizeof(gltf_path), "%s\\rig12.gltf", tmp_dir);
    snprintf(mesh_path, sizeof(mesh_path), "%s\\rig12.bmd6model", tmp_dir);
    snprintf(skl_path,  sizeof(skl_path),  "%s\\rig12.bmd6skl", tmp_dir);
    snprintf(decl_path, sizeof(decl_path), "%s\\rig12.md6.decl", tmp_dir);
    snprintf(anim_path, sizeof(anim_path), "%s\\rig12_idle.bmd6anim", tmp_dir);
    CHECK(write_bytes_file(bin_path, &rb, sizeof(rb)), "wrote rig12.bin");

    /* Format glTF 2.0 JSON for 12-joint chain + mesh node 12 */
    char *gltf = (char *)malloc(32768);
    size_t pos = 0;
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "{\n"
        "  \"asset\": { \"version\": \"2.0\" },\n"
        "  \"buffers\": [{ \"uri\": \"rig12.bin\", \"byteLength\": %u }],\n"
        "  \"bufferViews\": [\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
        (unsigned)sizeof(rb),
        (unsigned)offsetof(rig_bin_t, pos),        (unsigned)sizeof(rb.pos),
        (unsigned)offsetof(rig_bin_t, uv),         (unsigned)sizeof(rb.uv),
        (unsigned)offsetof(rig_bin_t, joints),     (unsigned)sizeof(rb.joints),
        (unsigned)offsetof(rig_bin_t, weights),    (unsigned)sizeof(rb.weights),
        (unsigned)offsetof(rig_bin_t, morph_dpos), (unsigned)sizeof(rb.morph_dpos),
        (unsigned)offsetof(rig_bin_t, indices),    (unsigned)sizeof(rb.indices),
        (unsigned)offsetof(rig_bin_t, ibms),       (unsigned)sizeof(rb.ibms),
        (unsigned)offsetof(rig_bin_t, anim_times), (unsigned)sizeof(rb.anim_times),
        (unsigned)offsetof(rig_bin_t, anim_pos0),  (unsigned)sizeof(rb.anim_pos0));
    for (int j = 0; j < 12; ++j) {
        pos += (size_t)snprintf(gltf + pos, 32768 - pos,
            ",\n    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
            (unsigned)(offsetof(rig_bin_t, anim_rots) + (size_t)j * sizeof(rb.anim_rots[0])),
            (unsigned)sizeof(rb.anim_rots[0]));
    }
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "\n  ],\n"
        "  \"accessors\": [\n"
        "    { \"bufferView\": 0, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC3\", \"min\": [-1,0,0], \"max\": [1,22,0] },\n"
        "    { \"bufferView\": 1, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC2\" },\n"
        "    { \"bufferView\": 2, \"componentType\": 5123, \"count\": 4, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 3, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 4, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC3\", \"min\": [0,0,-0.5], \"max\": [0.5,0.25,0] },\n"
        "    { \"bufferView\": 5, \"componentType\": 5123, \"count\": 6, \"type\": \"SCALAR\" },\n"
        "    { \"bufferView\": 6, \"componentType\": 5126, \"count\": 12, \"type\": \"MAT4\" },\n"
        "    { \"bufferView\": 7, \"componentType\": 5126, \"count\": 5, \"type\": \"SCALAR\", \"min\": [0.0], \"max\": [2.4] },\n"
        "    { \"bufferView\": 8, \"componentType\": 5126, \"count\": 5, \"type\": \"VEC3\" }");
    for (int j = 0; j < 12; ++j) {
        pos += (size_t)snprintf(gltf + pos, 32768 - pos,
            ",\n    { \"bufferView\": %d, \"componentType\": 5126, \"count\": 5, \"type\": \"VEC4\" }",
            9 + j);
    }
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "\n  ],\n"
        "  \"materials\": [{ \"name\": \"materials/monsters/test_demon\" }],\n"
        "  \"meshes\": [{\n"
        "    \"name\": \"demon_body\",\n"
        "    \"weights\": [0.0],\n"
        "    \"primitives\": [{\n"
        "      \"attributes\": { \"POSITION\": 0, \"TEXCOORD_0\": 1, \"JOINTS_0\": 2, \"WEIGHTS_0\": 3 },\n"
        "      \"indices\": 5,\n"
        "      \"material\": 0,\n"
        "      \"targets\": [{ \"POSITION\": 4 }]\n"
        "    }]\n"
        "  }],\n"
        "  \"nodes\": [\n");
    for (int j = 0; j < 12; ++j) {
        if (j < 11) {
            pos += (size_t)snprintf(gltf + pos, 32768 - pos,
                "    { \"name\": \"spine_%d\", \"translation\": [0.0, %0.1f, 0.0], \"children\": [%d] },\n",
                j, j == 0 ? 0.0f : 2.0f, j + 1);
        } else {
            pos += (size_t)snprintf(gltf + pos, 32768 - pos,
                "    { \"name\": \"spine_%d\", \"translation\": [0.0, 2.0, 0.0] },\n", j);
        }
    }
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "    { \"name\": \"skinned_mesh\", \"mesh\": 0, \"skin\": 0 }\n"
        "  ],\n"
        "  \"skins\": [{\n"
        "    \"inverseBindMatrices\": 6,\n"
        "    \"joints\": [0,1,2,3,4,5,6,7,8,9,10,11]\n"
        "  }],\n"
        "  \"animations\": [{\n"
        "    \"name\": \"idle_twist\",\n"
        "    \"samplers\": [\n"
        "      { \"input\": 7, \"interpolation\": \"LINEAR\", \"output\": 8 }");
    for (int j = 0; j < 12; ++j) {
        pos += (size_t)snprintf(gltf + pos, 32768 - pos,
            ",\n      { \"input\": 7, \"interpolation\": \"LINEAR\", \"output\": %d }", 9 + j);
    }
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "\n    ],\n"
        "    \"channels\": [\n"
        "      { \"sampler\": 0, \"target\": { \"node\": 0, \"path\": \"translation\" } }");
    for (int j = 0; j < 12; ++j) {
        pos += (size_t)snprintf(gltf + pos, 32768 - pos,
            ",\n      { \"sampler\": %d, \"target\": { \"node\": %d, \"path\": \"rotation\" } }", j + 1, j);
    }
    pos += (size_t)snprintf(gltf + pos, 32768 - pos,
        "\n    ]\n"
        "  }],\n"
        "  \"scenes\": [{ \"nodes\": [0, 12] }],\n"
        "  \"scene\": 0\n"
        "}\n");

    CHECK(write_bytes_file(gltf_path, gltf, pos), "wrote rig12.gltf");
    free(gltf);

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* Cook .bmd6model + .bmd6skl + .md6.decl */
    df_cook_model_req_t mreq;
    memset(&mreq, 0, sizeof(mreq));
    mreq.kind = DF_MODEL_SKELETAL_MD6;
    mreq.input_path = gltf_path;
    mreq.output_path = mesh_path;
    mreq.skeleton_path = skl_path;
    mreq.scale = 10.0f;
    CHECK(df_cook_model(&mreq, &diags) == 1, "df_cook_model DF_MODEL_SKELETAL_MD6 (12-joint glTF) succeeded");

    /* Verify .bmd6skl invariants */
    size_t skl_len = 0, mesh_len = 0, decl_len = 0;
    uint8_t *skl_raw  = read_bytes_file(skl_path, &skl_len);
    uint8_t *mesh_raw = read_bytes_file(mesh_path, &mesh_len);
    uint8_t *decl_raw = read_bytes_file(decl_path, &decl_len);
    CHECK(skl_raw != NULL && mesh_raw != NULL && decl_raw != NULL,
          "cooked .bmd6skl, .bmd6model, and companion .md6.decl all exist");

    uint16_t skl_crc = 0;
    if (skl_raw) {
        df_md6skl_parsed_t skl;
        CHECK(df_md6skl_parse(skl_raw, skl_len, &skl, &diags) == 1, "df_md6skl_parse accepted cooked .bmd6skl");
        CHECK(skl.num_joints == 24u && skl.padded_joints == 24u,
              "R-004 invariant: 12-joint rig (+origin = 13) padded out of (8, 24) to 24 joints");
        CHECK(!(skl.num_joints > 8u && skl.num_joints < 24u), "skeleton joint count strictly outside (8, 24)");
        CHECK((skl.num_joints % 8u) == 0u, "skeleton joint count 8-aligned");
        CHECK(strcmp(skl.joints[0].name, "origin") == 0 && skl.joints[0].parent == -1,
              "auto-inserted 'origin' root joint at index 0");
        CHECK(fabsf(skl.joints[0].local_quat[3] - 1.0f) < 1e-5f, "'origin' root joint has identity rotation");
        CHECK(strcmp(skl.joints[1].name, "spine_0") == 0 && skl.joints[1].parent == 0,
              "spine_0 parented to auto-inserted origin");
        CHECK(skl.torso_weights[1] == 255u && skl.torso_weights[12] == 255u && skl.torso_weights[23] == 0u,
              "WEIGHTGROUP_TORSO populated on real joints and zero on R1 pad joints");
        skl_crc = skl.crc;
        df_md6skl_free(&skl);
        free(skl_raw);
    }

    if (mesh_raw) {
        CHECK(verify_snappack_roundtrip(mesh_raw, mesh_len, SPK_MOD_GEOM),
              "snappack SPK_MOD_GEOM round-trips cooked .bmd6model");
        df_md6mesh_parsed_t pm;
        CHECK(df_md6mesh_parse(mesh_raw, mesh_len, &pm, &diags) == 1, "df_md6mesh_parse accepted cooked .bmd6model");
        CHECK(pm.mesh_count == 1u && pm.meshes[0].num_verts == 4u && pm.meshes[0].num_tris == 2u,
              ".bmd6model geometry counts match");
        CHECK(pm.meshes[0].num_blend_shapes == 1u, ".bmd6model preserved morph target blendshape stream");
        df_md6mesh_free(&pm);
        free(mesh_raw);
    }
    free(decl_raw);

    /* Cook .bmd6anim bound to the cooked .bmd6skl */
    df_cook_model_req_t areq;
    memset(&areq, 0, sizeof(areq));
    areq.kind = DF_MODEL_ANIM_MD6;
    areq.input_path = gltf_path;
    areq.output_path = anim_path;
    areq.skeleton_path = skl_path;
    areq.scale = 10.0f;
    CHECK(df_cook_model(&areq, &diags) == 1, "df_cook_model DF_MODEL_ANIM_MD6 (12-joint clip) succeeded");

    size_t anim_len = 0;
    uint8_t *anim_raw = read_bytes_file(anim_path, &anim_len);
    CHECK(anim_raw != NULL && anim_len > 164u, "cooked .bmd6anim exists on disk");
    if (anim_raw) {
        CHECK(verify_snappack_roundtrip(anim_raw, anim_len, SPK_MOD_ANIM),
              "snappack SPK_MOD_ANIM round-trips cooked .bmd6anim");

        df_md6anim_info_t ainfo;
        CHECK(df_md6anim_inspect(anim_raw, anim_len, &ainfo, &diags) == 1, "df_md6anim_inspect accepted cooked .bmd6anim");
        CHECK(ainfo.crc == skl_crc, ".bmd6anim CRC matches target .bmd6skl CRC");
        CHECK(ainfo.num_frames == 73u && ainfo.frame_rate == 30u && ainfo.num_frame_sets == 3u,
              ".bmd6anim sampled 73 frames at 30 fps partitioned across 3 R1 framesets (0..62, 62..72, 72..73)");
        CHECK(!(ainfo.anim_r_count > 8u && ainfo.anim_r_count < 24u),
              "R-004 invariant: .bmd6anim animR count padded out of (8, 24) DecodeMD6Anim SIMD crash window");
        CHECK(ainfo.anim_r_count == 24u, "12 animated rotation tracks promoted to 24 animR tracks");
        CHECK(!(ainfo.anim_t_count > 8u && ainfo.anim_t_count < 24u),
              "R-004 invariant: .bmd6anim animT count strictly outside (8, 24)");

        /* Decode frame 0, mid-frame 36, frameset-boundary frame 62, and final frame 72! */
        float q0[32][4], t0[32][3], qm[32][4], tm[32][3], qb[32][4], tb[32][3], q1[32][4], t1[32][3];
        uint8_t hr[32], ht[32];
        CHECK(df_md6anim_decode_frame(anim_raw, anim_len, 0u,  32u, q0, t0, hr, ht, &diags) == 1, "decoded frame 0");
        CHECK(df_md6anim_decode_frame(anim_raw, anim_len, 36u, 32u, qm, tm, hr, ht, &diags) == 1, "decoded mid-frame 36");
        CHECK(df_md6anim_decode_frame(anim_raw, anim_len, 62u, 32u, qb, tb, hr, ht, &diags) == 1, "decoded frameset-2 boundary frame 62");
        CHECK(df_md6anim_decode_frame(anim_raw, anim_len, 72u, 32u, q1, t1, hr, ht, &diags) == 1, "decoded end-frame 72");

        /* Joint 1 ("spine_0") translated from X=0 to X=+4*scale = +40.0 in DOOM Z-up space! */
        CHECK(fabsf(t0[1][0] - 0.0f) < 1e-3f && fabsf(tm[1][0] - 20.0f) < 0.25f && fabsf(t1[1][0] - 40.0f) < 1e-3f,
              "decoded spine_0 translation interpolates 0 -> 20 -> 40 across multi-frameset clip");

        /* Joint 1 ("spine_0") has parent 0 ("origin" = Identity) and rest bind B (Y-up -> Z-up +90 deg X),
         * so q1[1] = quat(B) * R_y(0.15), while child Joint 2 ("spine_1", parent = spine_0) has B cancelled
         * out and stores pure local R_y(0.18)! Verify both! */
        float expected_q2_y = sinf(0.18f * 0.5f);
        float expected_q2_w = cosf(0.18f * 0.5f);
        float dot_j2 = fabsf(q1[2][1] * expected_q2_y + q1[2][3] * expected_q2_w);
        CHECK(dot_j2 > 0.9999f, "decoded spine_1 smallest-three R1 quaternion matches exact local rotation");

        /* Also verify spine_0 relative delta from frame 0 to frame 12: inv(q0[1]) * q1[1] == R_y(0.15) */
        float q0_inv[4] = { -q0[1][0], -q0[1][1], -q0[1][2], q0[1][3] };
        float q_rel[4] = {
            q0_inv[3] * q1[1][0] + q0_inv[0] * q1[1][3] + q0_inv[1] * q1[1][2] - q0_inv[2] * q1[1][1],
            q0_inv[3] * q1[1][1] - q0_inv[0] * q1[1][2] + q0_inv[1] * q1[1][3] + q0_inv[2] * q1[1][0],
            q0_inv[3] * q1[1][2] + q0_inv[0] * q1[1][1] - q0_inv[1] * q1[1][0] + q0_inv[2] * q1[1][3],
            q0_inv[3] * q1[1][3] - q0_inv[0] * q1[1][0] - q0_inv[1] * q1[1][1] - q0_inv[2] * q1[1][2]
        };
        float expected_q1_y = sinf(0.15f * 0.5f);
        float expected_q1_w = cosf(0.15f * 0.5f);
        float dot_j1_rel = fabsf(q_rel[1] * expected_q1_y + q_rel[3] * expected_q1_w);
        CHECK(dot_j1_rel > 0.9999f, "decoded spine_0 frame-0->frame-12 rotation delta matches exact 0.15 rad yaw");

        free(anim_raw);
    }

    /* R-004 last_row_frame event clamping check */
    CHECK(df_md6_last_row_frame(20) == 18, "last_row_frame(20) == 18 (< numFrames - 1)");
    CHECK(df_md6_clamp_event_frame(19, 20) == 18 && df_md6_clamp_event_frame(25, 20) == 18,
          "df_md6_clamp_event_frame clamps frame >= numFrames - 1 to numFrames - 2");

    df_md6_decl_alias_t alias = { "melee_attack", "md6/rig12_idle.md6anim", 20 };
    df_md6_decl_event_t ev    = { "melee_attack", 19, "AE_MELEE", "damage/claw" };
    char *formatted_decl = NULL;
    CHECK(df_md6_format_decl("md6/rig12.md6mesh", &alias, 1u, &ev, 1u, &formatted_decl, &diags) == 1,
          "df_md6_format_decl succeeded");
    CHECK(formatted_decl != NULL && strstr(formatted_decl, "frame 18") != NULL && strstr(formatted_decl, "frame 19") == NULL,
          "df_md6_format_decl enforced frame < numFrames - 1 on .md6 event declaration");
    free(formatted_decl);

    df_diag_list_free(&diags);
}

/* 4. Multi-piece .OBJ -> .dmodel breakable & low-poly .OBJ -> .pmodel particle mesh */
static void test_dmodel_and_pmodel(const char *tmp_dir)
{
    /* 3 breakable shards across 2 materials (piece 0 & 1 share glass_a -> surface 0; piece 2 uses frame_b -> surface 1) */
    const char *shards_obj =
        "o shard_0\n"
        "usemtl materials/break/glass_a\n"
        "v 0 0 0\nv 4 0 0\nv 0 4 0\nv 0 0 4\n"
        "vt 0 0\nvt 1 0\nvt 0 1\n"
        "f 1/1 3/3 2/2\nf 1/1 2/2 4/3\nf 2/1 3/2 4/3\nf 3/1 1/2 4/3\n"
        "o shard_1\n"
        "usemtl materials/break/glass_a\n"
        "v 6 0 0\nv 10 0 0\nv 6 4 0\nv 6 0 4\n"
        "f 5/1 7/3 6/2\nf 5/1 6/2 8/3\nf 6/1 7/2 8/3\nf 7/1 5/2 8/3\n"
        "o shard_2_flat_panel\n"
        "usemtl materials/break/frame_b\n"
        "v 0 8 0\nv 5 8 0\nv 5 12 0\nv 0 12 0\n"
        "f 9/1 10/2 11/3 12/1\n";

    char dobj_path[1200], dmodel_path[1200];
    snprintf(dobj_path, sizeof(dobj_path), "%s\\breakable.obj", tmp_dir);
    snprintf(dmodel_path, sizeof(dmodel_path), "%s\\breakable.dmodel", tmp_dir);
    CHECK(write_bytes_file(dobj_path, shards_obj, strlen(shards_obj)), "wrote breakable.obj");

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    df_cook_model_req_t dreq;
    memset(&dreq, 0, sizeof(dreq));
    dreq.kind = DF_MODEL_DISCRETE_DMODEL;
    dreq.input_path = dobj_path;
    dreq.output_path = dmodel_path;
    dreq.scale = 1.0f;
    CHECK(df_cook_model(&dreq, &diags) == 1, "df_cook_model DF_MODEL_DISCRETE_DMODEL succeeded");

    size_t dlen = 0;
    uint8_t *draw = read_bytes_file(dmodel_path, &dlen);
    CHECK(draw != NULL && dlen > 3u * 0x600u, "cooked .dmodel exists on disk");
    if (draw) {
        CHECK(verify_snappack_roundtrip(draw, dlen, SPK_MOD_GEOM),
              "snappack SPK_MOD_GEOM round-trips cooked .dmodel");
        df_dmodel_info_t dinfo;
        CHECK(df_dmodel_inspect(draw, dlen, &dinfo, &diags) == 1, "df_dmodel_inspect accepted cooked .dmodel");
        CHECK(dinfo.piece_count == 3u && dinfo.surface_count == 2u && dinfo.remap_count == 3u,
              ".dmodel grouped 3 pieces into 2 contiguous material surfaces and 3 piece remaps");
        CHECK(dinfo.radius > 1.0f, ".dmodel computed positive hull radius");
        free(draw);
    }

    /* Particle mesh: 1 quad (2 paired triangles) + 1 standalone triangle -> 2 quads == 8 particle vertices */
    const char *part_obj =
        "o spark_flake\n"
        "v -1 -1 0\nv  1 -1 0\nv  1  1 0\nv -1  1 0\n"
        "v  2  0 0\nv  3  0 0\nv  2  1 0\n"
        "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
        "f 1/1 2/2 3/3 4/4\n"
        "f 5/1 6/2 7/3\n";

    char pobj_path[1200], pmodel_path[1200];
    snprintf(pobj_path, sizeof(pobj_path), "%s\\spark.obj", tmp_dir);
    snprintf(pmodel_path, sizeof(pmodel_path), "%s\\spark.pmodel", tmp_dir);
    CHECK(write_bytes_file(pobj_path, part_obj, strlen(part_obj)), "wrote spark.obj");

    df_cook_model_req_t preq;
    memset(&preq, 0, sizeof(preq));
    preq.kind = DF_MODEL_PARTICLE_PMODEL;
    preq.input_path = pobj_path;
    preq.output_path = pmodel_path;
    preq.scale = 2.0f;
    CHECK(df_cook_model(&preq, &diags) == 1, "df_cook_model DF_MODEL_PARTICLE_PMODEL succeeded");

    size_t plen = 0;
    uint8_t *praw = read_bytes_file(pmodel_path, &plen);
    CHECK(praw != NULL && plen == 12u + 8u * 48u, "cooked .pmodel size is 12 + 8 * 48 = 396 bytes");
    if (praw) {
        df_pmodel_info_t pinfo;
        CHECK(df_pmodel_inspect(praw, plen, &pinfo, &diags) == 1, "df_pmodel_inspect accepted cooked .pmodel");
        CHECK(pinfo.vert_count == 8u && pinfo.quad_count == 2u, ".pmodel paired 3 triangles into 2 native particle quads (8 verts)");
        CHECK(fabsf(pinfo.bmin[0] + 2.0f) < 1e-3f && fabsf(pinfo.bmax[0] - 6.0f) < 1e-3f, ".pmodel scale=2 bounds accurate");
        free(praw);
    }

    df_diag_list_free(&diags);
}

/* 5. Binary .GLB (> 65,535-vert auto-splitting) & ASCII .FBX (ufbx) Ingestion -> .bmodel */
static void test_glb_chunking_and_fbx_ingestion(const char *tmp_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* A. Build a binary .glb with 66,000 unindexed vertices (22,000 triangles) to verify > 65,535-vert chunking */
    const uint32_t VC = 66000u;
    size_t bin_len = (size_t)VC * 3u * sizeof(float);
    float *pos = (float *)malloc(bin_len);
    for (uint32_t t = 0; t < VC / 3u; ++t) {
        float ox = (float)(t % 200u);
        float oy = (float)(t / 200u);
        pos[(t * 3u + 0u) * 3u + 0u] = ox;        pos[(t * 3u + 0u) * 3u + 1u] = oy;        pos[(t * 3u + 0u) * 3u + 2u] = 0.0f;
        pos[(t * 3u + 1u) * 3u + 0u] = ox + 0.5f; pos[(t * 3u + 1u) * 3u + 1u] = oy;        pos[(t * 3u + 1u) * 3u + 2u] = 0.0f;
        pos[(t * 3u + 2u) * 3u + 0u] = ox;        pos[(t * 3u + 2u) * 3u + 1u] = oy + 0.5f; pos[(t * 3u + 2u) * 3u + 2u] = 0.0f;
    }

    char json[1024];
    int jlen = snprintf(json, sizeof(json),
        "{\"asset\":{\"version\":\"2.0\"},"
        "\"buffers\":[{\"byteLength\":%u}],"
        "\"bufferViews\":[{\"buffer\":0,\"byteOffset\":0,\"byteLength\":%u}],"
        "\"accessors\":[{\"bufferView\":0,\"componentType\":5126,\"count\":%u,\"type\":\"VEC3\",\"min\":[0,0,0],\"max\":[200,200,0]}],"
        "\"materials\":[{\"name\":\"materials/large/grid\"}],"
        "\"meshes\":[{\"primitives\":[{\"attributes\":{\"POSITION\":0},\"material\":0}]}],"
        "\"nodes\":[{\"mesh\":0}],\"scenes\":[{\"nodes\":[0]}],\"scene\":0}",
        (unsigned)bin_len, (unsigned)bin_len, (unsigned)VC);
    while ((jlen & 3) != 0) json[jlen++] = ' ';

    uint32_t total_glb = 12u + 8u + (uint32_t)jlen + 8u + (uint32_t)bin_len;
    uint8_t *glb = (uint8_t *)malloc(total_glb);
    uint32_t hdr3[3] = { 0x46546C67u, 2u, total_glb };
    uint32_t jhdr[2] = { (uint32_t)jlen, 0x4E4F534Au };
    uint32_t bhdr[2] = { (uint32_t)bin_len, 0x004E4942u };
    memcpy(glb, hdr3, 12u);
    memcpy(glb + 12u, jhdr, 8u);
    memcpy(glb + 20u, json, (size_t)jlen);
    memcpy(glb + 20u + (size_t)jlen, bhdr, 8u);
    memcpy(glb + 28u + (size_t)jlen, pos, bin_len);
    free(pos);

    char glb_path[1200], glb_bmodel[1200];
    snprintf(glb_path, sizeof(glb_path), "%s\\dense66k.glb", tmp_dir);
    snprintf(glb_bmodel, sizeof(glb_bmodel), "%s\\dense66k.bmodel", tmp_dir);
    CHECK(write_bytes_file(glb_path, glb, total_glb), "wrote dense66k.glb");
    free(glb);

    df_cook_model_req_t greq;
    memset(&greq, 0, sizeof(greq));
    greq.kind = DF_MODEL_STATIC_BMODEL;
    greq.input_path = glb_path;
    greq.output_path = glb_bmodel;
    greq.scale = 1.0f;
    CHECK(df_cook_model(&greq, &diags) == 1, "df_cook_model (.glb 66,000 verts -> .bmodel) succeeded");
    {
        size_t blen = 0;
        uint8_t *braw = read_bytes_file(glb_bmodel, &blen);
        df_bmodel_parsed_t bp;
        CHECK(braw != NULL && df_bmodel_parse(braw, blen, &bp, &diags) == 1, "parsed auto-split 66k-vert .bmodel");
        CHECK(bp.surface_count == 2u &&
              bp.surfaces[0].vert_count <= 65535u &&
              bp.surfaces[0].vert_count + bp.surfaces[1].vert_count == VC,
              "R-004 invariant: > 65,535-vertex surface auto-split cleanly along triangle boundary into 2 uint16 surfaces");
        df_bmodel_free(&bp);
        free(braw);
    }

    /* B. Minimal ASCII FBX 7.4 -> ufbx -> .bmodel */
    const char *fbx_ascii =
        "; FBX 7.4.0 project file\n"
        "FBXHeaderExtension:  {\n"
        "    FBXHeaderVersion: 1003\n"
        "    FBXVersion: 7400\n"
        "}\n"
        "Objects:  {\n"
        "    Geometry: 100, \"Geometry::fbx_quad\", \"Mesh\" {\n"
        "        Vertices: *12 {\n"
        "            a: -2,0,-2, 2,0,-2, 2,0,2, -2,0,2\n"
        "        }\n"
        "        PolygonVertexIndex: *4 {\n"
        "            a: 0,1,2,-4\n"
        "        }\n"
        "        GeometryVersion: 124\n"
        "    }\n"
        "    Model: 200, \"Model::fbx_floor\", \"Mesh\" {\n"
        "        Version: 232\n"
        "    }\n"
        "    Material: 300, \"Material::materials/fbx/floor_tile\", \"\" {\n"
        "        Version: 102\n"
        "    }\n"
        "}\n"
        "Connections:  {\n"
        "    C: \"OO\",200,0\n"
        "    C: \"OO\",100,200\n"
        "    C: \"OO\",300,200\n"
        "}\n";

    char fbx_path[1200], fbx_bmodel[1200];
    snprintf(fbx_path, sizeof(fbx_path), "%s\\floor.fbx", tmp_dir);
    snprintf(fbx_bmodel, sizeof(fbx_bmodel), "%s\\floor.bmodel", tmp_dir);
    CHECK(write_bytes_file(fbx_path, fbx_ascii, strlen(fbx_ascii)), "wrote floor.fbx");

    df_cook_model_req_t freq;
    memset(&freq, 0, sizeof(freq));
    freq.kind = DF_MODEL_STATIC_BMODEL;
    freq.input_path = fbx_path;
    freq.output_path = fbx_bmodel;
    freq.scale = 4.0f;
    CHECK(df_cook_model(&freq, &diags) == 1, "df_cook_model (.fbx via ufbx -> .bmodel) succeeded");
    {
        size_t flen = 0;
        uint8_t *fraw = read_bytes_file(fbx_bmodel, &flen);
        df_bmodel_parsed_t fp;
        CHECK(fraw != NULL && df_bmodel_parse(fraw, flen, &fp, &diags) == 1, "parsed FBX-cooked .bmodel");
        CHECK(fp.surface_count == 1u && fp.surfaces[0].index_count == 6u &&
              strcmp(fp.surfaces[0].material, "materials/fbx/floor_tile") == 0,
              "ufbx triangulated FBX quad and preserved material name");
        df_bmodel_free(&fp);
        free(fraw);
    }

    df_diag_list_free(&diags);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char tmp_dir[MAX_PATH + 64];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(tmp_dir, sizeof(tmp_dir), "%sdf_cook_model_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(tmp_dir);
    CreateDirectoryA(tmp_dir, NULL);

    test_obj_static_bmodel_uv1(tmp_dir);
    test_gltf_bmodel_and_rebind(tmp_dir);
    test_rigged_12joint_md6_and_anim(tmp_dir);
    test_dmodel_and_pmodel(tmp_dir);
    test_glb_chunking_and_fbx_ingestion(tmp_dir);

    remove_tree_ascii(tmp_dir);
    printf("cook_model_codecs_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
