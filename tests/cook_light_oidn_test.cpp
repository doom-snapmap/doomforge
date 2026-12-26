/* cook_light_oidn_test.cpp -- End-to-end verification of Phase 4 hybrid path-traced
 * + Intel OpenImageDenoise (OIDN) / Joint A-Trous SVGF world light baker:
 *   1. 4-class light mobility & 160/256/819/1024 shadow-slice frustum auditor
 *   2. Dynamic OIDN 2.x/1.x DLL loader + 5-level SVGF edge-stopping HDR denoiser
 *   3. 2-chamber .bmodel 3-basis directional RNM baking (zero wall leak, asymmetric
 *      +Y tangent lobes, legacy tail8 backward compatibility, extra_names & subdivision)
 *   4. Raytraced & LOS-smoothed 9-band .ambientsh (0x21155702, >10x lit vs sealed L0)
 *   5. Scene-captured 128x128x6 7-mip GGX BC6H UF16 cubemap probes & UV1 lightmap .bimage
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "cook/light/df_light_ext.h"
#include "cook/image/df_image_ext.h"
#include "cook/model/df_model_ext.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

namespace {

void remove_dir_recursive(const char *dir) {
    char pattern[MAX_PATH + 32];
    WIN32_FIND_DATAA fd;
    std::snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            char child[MAX_PATH + 64];
            std::snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_dir_recursive(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

bool read_bytes(const char *path, std::vector<uint8_t> *out) {
    FILE *f = std::fopen(path, "rb");
    if (!f) return false;
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz < 0) { std::fclose(f); return false; }
    out->resize(static_cast<size_t>(sz));
    if (sz > 0 && std::fread(out->data(), 1u, static_cast<size_t>(sz), f) != static_cast<size_t>(sz)) {
        std::fclose(f);
        return false;
    }
    std::fclose(f);
    return true;
}

uint16_t rd_be16(const uint8_t *p) {
    return static_cast<uint16_t>((static_cast<uint16_t>(p[0]) << 8) | p[1]);
}

int16_t rd_bes16(const uint8_t *p) {
    return static_cast<int16_t>(rd_be16(p));
}

uint32_t rd_be32(const uint8_t *p) {
    return (static_cast<uint32_t>(p[0]) << 24) |
           (static_cast<uint32_t>(p[1]) << 16) |
           (static_cast<uint32_t>(p[2]) << 8) |
           static_cast<uint32_t>(p[3]);
}

float rd_bef32(const uint8_t *p) {
    uint32_t u = rd_be32(p);
    float f = 0.0f;
    std::memcpy(&f, &u, 4u);
    return f;
}

float f16_to_f32(uint16_t h) {
    uint32_t sign = (h >> 15) & 1u;
    uint32_t exp = (h >> 10) & 0x1Fu;
    uint32_t mant = h & 0x03FFu;
    float v = 0.0f;
    if (exp == 0u) {
        v = (mant == 0u) ? 0.0f : std::ldexp(static_cast<float>(mant), -24);
    } else if (exp == 31u) {
        v = 0.0f;
    } else {
        v = std::ldexp(static_cast<float>(1024u + mant), static_cast<int>(exp) - 25);
    }
    return sign ? -v : v;
}

float rgb_lum(const float c[3]) {
    return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2];
}

/* --------------------------------------------------------------------------
 * Test 1: 4-Class Light Mobility & Frustum Shadow-Slice Auditor
 * -------------------------------------------------------------------------- */
void test_shadow_frustum_auditor() {
    const float bounds[6] = { -512.0f, -512.0f, 0.0f, 512.0f, 512.0f, 256.0f };
    std::vector<df_authored_light_t> lights(45);

    for (size_t i = 0; i < 45; ++i) {
        df_authored_light_t &lt = lights[i];
        std::memset(&lt, 0, sizeof(lt));
        std::snprintf(lt.name, sizeof(lt.name), "point_fill_%zu", i);
        lt.shape = DF_LIGHT_SHAPE_POINT;
        lt.mobility = DF_LIGHT_MOB_STATIONARY_SHADOWED;
        lt.pos[0] = -400.0f + static_cast<float>(i % 9) * 100.0f;
        lt.pos[1] = -320.0f + static_cast<float>(i / 9) * 160.0f;
        lt.pos[2] = 128.0f;
        lt.color_rgb[0] = 1.0f;
        lt.color_rgb[1] = 0.9f;
        lt.color_rgb[2] = 0.8f;
        lt.radius = 450.0f + static_cast<float>(i) * 2.0f;
        lt.cast_shadows = 1;
    }

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_shadow_audit_report_t rep{};
    int rc = df_audit_shadow_frustums(bounds, lights.data(), lights.size(), &rep, &diags);
    CHECK(rc == 1, "df_audit_shadow_frustums executed on 45 shadowed point lights");
    CHECK(rep.total_authored_lights == 45u, "total_authored_lights == 45");
    CHECK(rep.runtime_entity_lights == 45u, "runtime_entity_lights == 45 before STATIC conversion");
    CHECK(rep.shadow_casting_lights == 45u, "shadow_casting_lights == 45");
    CHECK(rep.total_shadow_slices == 270u, "45 shadowed point lights = 270 total shadow slices");
    CHECK(rep.worst_frustum_slices == 270u, "worst_frustum_slices == 270 in open room sweep");
    CHECK(rep.exceeds_safe_160 == 1, "270 slices trips exceeds_safe_160 == 1");
    CHECK(rep.exceeds_default_256 == 1, "270 slices trips exceeds_default_256 == 1");
    CHECK(rep.exceeds_gl_819 == 0 && rep.exceeds_vk_1024 == 0, "270 slices stays below 819/1024 ext");
    CHECK(rep.ok == 0, "rep.ok == 0 when worst_frustum_slices > 160");
    CHECK(rep.offending_light_index >= 0 && rep.offending_light_index < 45,
          "valid offending_light_index identified");
    CHECK(diags.count >= 1u && diags.items[0].has_fix == 1,
          "df_diag_add_fix suggestion emitted when worst_frustum_slices > 160");
    df_diag_list_free(&diags);

    /* Convert 25 fill lights to STATIC (0 runtime, 0 slices), 5 to STATIONARY_UNSHADOWED (1 runtime, 0 slices),
     * and 5 key lights to SPOT (1 runtime, 1 slice), leaving 10 hero point lights (60 slices) + 5 spots (5 slices) = 65 slices. */
    for (size_t i = 0; i < 25; ++i) {
        lights[i].mobility = DF_LIGHT_MOB_STATIC;
    }
    for (size_t i = 25; i < 30; ++i) {
        lights[i].mobility = DF_LIGHT_MOB_STATIONARY_UNSHADOWED;
    }
    for (size_t i = 30; i < 35; ++i) {
        lights[i].shape = DF_LIGHT_SHAPE_SPOT;
        lights[i].dir[2] = -1.0f;
        lights[i].spot_outer_deg = 70.0f;
    }

    df_diag_list_init(&diags);
    std::memset(&rep, 0, sizeof(rep));
    rc = df_audit_shadow_frustums(bounds, lights.data(), lights.size(), &rep, &diags);
    CHECK(rc == 1, "df_audit_shadow_frustums executed after STATIC/SPOT optimization");
    CHECK(rep.runtime_entity_lights == 20u, "25 STATIC lights cost 0 runtime entities (45 - 25 = 20)");
    CHECK(rep.shadow_casting_lights == 15u, "10 point + 5 spot = 15 shadow-casting lights");
    CHECK(rep.total_shadow_slices == 65u, "10*6 + 5*1 = 65 total shadow slices");
    CHECK(rep.worst_frustum_slices <= 160u && rep.worst_frustum_slices == 65u,
          "worst_frustum_slices <= 160 after optimization");
    CHECK(rep.exceeds_safe_160 == 0 && rep.exceeds_default_256 == 0, "no shadow ceiling exceeded");
    CHECK(rep.offending_light_index == -1, "offending_light_index == -1 when within safe 160 budget");
    CHECK(rep.ok == 1, "rep.ok == 1 when worst_frustum_slices <= 160");
    CHECK(diags.count == 0u, "zero warnings emitted when worst_frustum_slices <= 160");
    df_diag_list_free(&diags);
}

/* --------------------------------------------------------------------------
 * Test 2: OIDN 2.x/1.x Dynamic Loader & 5-Level SVGF Joint HDR Denoiser
 * -------------------------------------------------------------------------- */
void test_oidn_and_svgf_denoiser() {
    constexpr int W = 64;
    constexpr int H = 64;
    constexpr size_t N = static_cast<size_t>(W) * H;

    std::vector<float> gt(N * 3u);
    std::vector<float> noisy(N * 3u);
    std::vector<float> albedo(N * 3u);
    std::vector<float> normal(N * 3u);

    uint32_t rng = 0x12345678u;
    auto next_signed = [&]() -> float {
        rng = rng * 1664525u + 1013904223u;
        float u = static_cast<float>(rng >> 8) * (1.0f / 16777216.0f);
        return u * 2.0f - 1.0f;
    };

    for (int y = 0; y < H; ++y) {
        for (int x = 0; x < W; ++x) {
            size_t idx = (static_cast<size_t>(y) * W + x) * 3u;
            bool left = (x < W / 2);
            float clean[3] = {
                left ? 2.40f : 0.18f,
                left ? 1.95f : 0.22f,
                left ? 1.40f : 0.30f
            };
            float alb[3] = {
                left ? 0.85f : 0.18f,
                left ? 0.72f : 0.22f,
                left ? 0.55f : 0.32f
            };
            float nrm[3] = {
                left ? 0.0f : 1.0f,
                0.0f,
                left ? 1.0f : 0.0f
            };

            float amp = left ? 0.85f : 0.14f;
            for (int c = 0; c < 3; ++c) {
                gt[idx + c] = clean[c];
                noisy[idx + c] = std::max(0.0f, clean[c] + next_signed() * amp);
                albedo[idx + c] = alb[c];
                normal[idx + c] = nrm[c];
            }
        }
    }

    auto compute_mse = [&](const std::vector<float> &img) -> double {
        double sum = 0.0;
        for (size_t i = 0; i < N * 3u; ++i) {
            double d = static_cast<double>(img[i]) - static_cast<double>(gt[i]);
            sum += d * d;
        }
        return sum / static_cast<double>(N * 3u);
    };

    double mse_noisy = compute_mse(noisy);
    CHECK(mse_noisy > 0.05, "synthetic Monte Carlo split image has strong initial noise");

    for (int prefer_oidn = 0; prefer_oidn <= 1; ++prefer_oidn) {
        std::vector<float> denoised(N * 3u, 0.0f);
        int used_oidn = -1;
        df_diag_list_t diags{};
        df_diag_list_init(&diags);

        int ok = df_denoise_hdr_oidn_or_svgf(W, H,
                                             noisy.data(),
                                             albedo.data(),
                                             normal.data(),
                                             prefer_oidn,
                                             denoised.data(),
                                             &used_oidn,
                                             &diags);
        std::printf("  [denoise prefer_oidn=%d] used_oidn=%d mse_noisy=%.5f mse_out=%.5f (%.1fx reduction)\n",
                    prefer_oidn, used_oidn, mse_noisy, compute_mse(denoised),
                    mse_noisy / std::max(1e-9, compute_mse(denoised)));

        CHECK(ok == 1, "df_denoise_hdr_oidn_or_svgf succeeded");
        if (prefer_oidn == 0) {
            CHECK(used_oidn == 0, "prefer_oidn=0 deterministically runs SVGF (used_oidn == 0)");
        } else {
            CHECK(used_oidn == 0 || used_oidn == 1, "prefer_oidn=1 reports valid used_oidn flag");
        }

        double mse_out = compute_mse(denoised);
        CHECK(mse_out * 4.0 < mse_noisy, "denoiser reduces Monte Carlo MSE against ground truth by > 4x");

        /* Verify sharp normal/albedo step edge at x=31 vs x=32 across middle rows. */
        float avg_left_edge = 0.0f;
        float avg_right_edge = 0.0f;
        for (int y = 8; y < H - 8; ++y) {
            avg_left_edge += rgb_lum(&denoised[(static_cast<size_t>(y) * W + 31u) * 3u]);
            avg_right_edge += rgb_lum(&denoised[(static_cast<size_t>(y) * W + 32u) * 3u]);
        }
        avg_left_edge /= static_cast<float>(H - 16);
        avg_right_edge /= static_cast<float>(H - 16);
        CHECK(avg_left_edge > 1.50f && avg_right_edge < 0.45f && (avg_left_edge - avg_right_edge) > 1.25f,
              "normal/albedo step edge at x=31|32 remains razor-sharp after denoising");

        df_diag_list_free(&diags);
    }
}

/* --------------------------------------------------------------------------
 * Helper: Emit a sealed 2-chamber .obj separated by a solid concrete wall at x = 0
 *   Chamber -X: [-512, -8] x [-256, 256] x [0, 256] (sealed dark concrete box)
 *   Dividing wall slab centered on x = 0: x in [-8, +8]
 *   Chamber +X: [ +8, 512] x [-256, 256] x [0, 256] (lit chamber)
 * -------------------------------------------------------------------------- */
void emit_inward_room_box_obj(FILE *f, int *io_vbase,
                              float x0, float y0, float z0,
                              float x1, float y1, float z1,
                              const char *mat_name) {
    int b = *io_vbase;
    std::fprintf(f, "usemtl %s\n", mat_name);

    auto emit_quad = [&](float ax, float ay, float az, float au, float av,
                         float bx, float by, float bz, float bu, float bv,
                         float cx, float cy, float cz, float cu, float cv,
                         float dx, float dy, float dz, float du, float dv,
                         float nx, float ny, float nz) {
        std::fprintf(f, "v %.3f %.3f %.3f\nv %.3f %.3f %.3f\nv %.3f %.3f %.3f\nv %.3f %.3f %.3f\n",
                     ax, ay, az, bx, by, bz, cx, cy, cz, dx, dy, dz);
        /* Note: world_mesh_io / model_bmodel OBJ loader converts vt v -> 1 - v; invert v here so
         * UV0 dP/du = +X and dP/dv = +Y on the floor! */
        std::fprintf(f, "vt %.4f %.4f\nvt %.4f %.4f\nvt %.4f %.4f\nvt %.4f %.4f\n",
                     au, 1.0f - av, bu, 1.0f - bv, cu, 1.0f - cv, du, 1.0f - dv);
        std::fprintf(f, "vn %.3f %.3f %.3f\n", nx, ny, nz);
        int vn_id = (b - 1) / 4 + 1;
        std::fprintf(f, "f %d/%d/%d %d/%d/%d %d/%d/%d\n",
                     b + 0, b + 0, vn_id, b + 1, b + 1, vn_id, b + 2, b + 2, vn_id);
        std::fprintf(f, "f %d/%d/%d %d/%d/%d %d/%d/%d\n",
                     b + 0, b + 0, vn_id, b + 2, b + 2, vn_id, b + 3, b + 3, vn_id);
        b += 4;
    };

    /* Floor (z = z0, normal +Z, T = +X, B = +Y) */
    emit_quad(x0, y0, z0, x0 / 128.0f, y0 / 128.0f,
              x1, y0, z0, x1 / 128.0f, y0 / 128.0f,
              x1, y1, z0, x1 / 128.0f, y1 / 128.0f,
              x0, y1, z0, x0 / 128.0f, y1 / 128.0f,
              0.0f, 0.0f, 1.0f);
    /* Ceiling (z = z1, normal -Z) */
    emit_quad(x0, y1, z1, 0.0f, 0.0f,
              x1, y1, z1, 1.0f, 0.0f,
              x1, y0, z1, 1.0f, 1.0f,
              x0, y0, z1, 0.0f, 1.0f,
              0.0f, 0.0f, -1.0f);
    /* West wall (x = x0, normal +X) */
    emit_quad(x0, y1, z0, 0.0f, 0.0f,
              x0, y0, z0, 1.0f, 0.0f,
              x0, y0, z1, 1.0f, 1.0f,
              x0, y1, z1, 0.0f, 1.0f,
              1.0f, 0.0f, 0.0f);
    /* East wall (x = x1, normal -X) */
    emit_quad(x1, y0, z0, 0.0f, 0.0f,
              x1, y1, z0, 1.0f, 0.0f,
              x1, y1, z1, 1.0f, 1.0f,
              x1, y0, z1, 0.0f, 1.0f,
              -1.0f, 0.0f, 0.0f);
    /* South wall (y = y0, normal +Y) */
    emit_quad(x0, y0, z0, 0.0f, 0.0f,
              x1, y0, z0, 1.0f, 0.0f,
              x1, y0, z1, 1.0f, 1.0f,
              x0, y0, z1, 0.0f, 1.0f,
              0.0f, 1.0f, 0.0f);
    /* North wall (y = y1, normal -Y) */
    emit_quad(x1, y1, z0, 0.0f, 0.0f,
              x0, y1, z0, 1.0f, 0.0f,
              x0, y1, z1, 1.0f, 1.0f,
              x1, y1, z1, 0.0f, 1.0f,
              0.0f, -1.0f, 0.0f);

    *io_vbase = b;
}

/* --------------------------------------------------------------------------
 * Tests 3, 4, 5: 2-Chamber World Light Bake (RNM .bmodel, .ambientsh, BC6H Probe, UV1 Lightmap)
 * -------------------------------------------------------------------------- */
void test_two_chamber_world_bake(const char *work_dir) {
    /* Verify legacy k_bmodel_tail8 = {FF,FF,00,00, 00,00,00,00} decodes to exact (0,0,0). */
    const uint8_t legacy_tail8[8] = { 0xFFu, 0xFFu, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u };
    float dec1[3] = { 1.0f, 1.0f, 1.0f };
    float dec2[3] = { 1.0f, 1.0f, 1.0f };
    df_decode_irradiance_rgba8(legacy_tail8 + 0u, dec1);
    df_decode_irradiance_rgba8(legacy_tail8 + 4u, dec2);
    CHECK(dec1[0] == 0.0f && dec1[1] == 0.0f && dec1[2] == 0.0f &&
          dec2[0] == 0.0f && dec2[1] == 0.0f && dec2[2] == 0.0f,
          "legacy {FF,FF,00,00,00,00,00,00} .bmodel tail8 decodes to exact (0,0,0)");

    /* Build 2-chamber .obj and cook to .bmodel. */
    char obj_path[MAX_PATH], bmodel_in[MAX_PATH], bmodel_out[MAX_PATH];
    char ambientsh_out[MAX_PATH], lightmap_out[MAX_PATH], probes_dir[MAX_PATH];
    std::snprintf(obj_path, sizeof(obj_path), "%s\\two_chambers.obj", work_dir);
    std::snprintf(bmodel_in, sizeof(bmodel_in), "%s\\two_chambers_in.bmodel", work_dir);
    std::snprintf(bmodel_out, sizeof(bmodel_out), "%s\\two_chambers_lit.bmodel", work_dir);
    std::snprintf(ambientsh_out, sizeof(ambientsh_out), "%s\\two_chambers.ambientsh", work_dir);
    std::snprintf(lightmap_out, sizeof(lightmap_out), "%s\\two_chambers_lm.bimage", work_dir);
    std::snprintf(probes_dir, sizeof(probes_dir), "%s\\lightprobes", work_dir);

    FILE *of = std::fopen(obj_path, "wb");
    CHECK(of != nullptr, "create 2-chamber .obj");
    if (!of) return;
    /* Mark .obj as DOOM 2016 Z-up game units so df_cook_model preserves exact Z-up coordinates. */
    std::fprintf(of, "# exported by SnapMap+ from DOOM (2016)\n");
    int vbase = 1;
    /* Sealed dark Chamber -X (x in [-512, -8]) and lit Chamber +X (x in [+8, +512]), separated by solid concrete wall at x = 0. */
    emit_inward_room_box_obj(of, &vbase, -512.0f, -256.0f, 0.0f,  -8.0f, 256.0f, 256.0f, "concrete_dark_chamber");
    emit_inward_room_box_obj(of, &vbase,   8.0f, -256.0f, 0.0f, 512.0f, 256.0f, 256.0f, "concrete_lit_chamber");
    std::fclose(of);

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_cook_model_req_t mreq{};
    mreq.kind = DF_MODEL_STATIC_BMODEL;
    mreq.input_path = obj_path;
    mreq.output_path = bmodel_in;
    mreq.scale = 1.0f;
    mreq.auto_uv_unwrap_uv1 = 1;
    CHECK(df_cook_model(&mreq, &diags) == 1, "cook 2-chamber .bmodel with UV1");

    /* Bright STATIC light in Chamber +X angled from +Y, plus a DYNAMIC light in Chamber -X
     * (verifying DYNAMIC lights are strictly excluded from the static bake!). */
    df_authored_light_t lights[2];
    std::memset(lights, 0, sizeof(lights));

    std::snprintf(lights[0].name, sizeof(lights[0].name), "chamber_pos_static_key");
    lights[0].shape = DF_LIGHT_SHAPE_POINT;
    lights[0].mobility = DF_LIGHT_MOB_STATIC;
    lights[0].pos[0] = 260.0f;
    lights[0].pos[1] = 220.0f; /* Strongly angled from +Y across Chamber +X floor! */
    lights[0].pos[2] = 150.0f;
    lights[0].color_rgb[0] = 3.2f;
    lights[0].color_rgb[1] = 2.8f;
    lights[0].color_rgb[2] = 2.2f;
    lights[0].radius = 750.0f;
    lights[0].cast_shadows = 0;

    std::snprintf(lights[1].name, sizeof(lights[1].name), "chamber_neg_dynamic_alarm");
    lights[1].shape = DF_LIGHT_SHAPE_POINT;
    lights[1].mobility = DF_LIGHT_MOB_DYNAMIC;
    lights[1].pos[0] = -260.0f;
    lights[1].pos[1] = 0.0f;
    lights[1].pos[2] = 128.0f;
    lights[1].color_rgb[0] = 4.0f;
    lights[1].color_rgb[1] = 0.0f;
    lights[1].color_rgb[2] = 0.0f;
    lights[1].radius = 500.0f;
    lights[1].cast_shadows = 1;

    df_light_probe_spec_t probes[2];
    std::memset(probes, 0, sizeof(probes));
    std::snprintf(probes[0].stem, sizeof(probes[0].stem), "probe_chamber_pos");
    probes[0].origin[0] = 260.0f;
    probes[0].origin[1] = 0.0f;
    probes[0].origin[2] = 96.0f;
    probes[0].influence_radius = 400.0f;

    std::snprintf(probes[1].stem, sizeof(probes[1].stem), "probe_chamber_neg");
    probes[1].origin[0] = -260.0f;
    probes[1].origin[1] = 0.0f;
    probes[1].origin[2] = 96.0f;
    probes[1].influence_radius = 400.0f;

    df_bake_world_light_req_t breq{};
    breq.bmodel_in_path = bmodel_in;
    breq.bmodel_out_path = bmodel_out;
    breq.out_ambientsh_path = ambientsh_out;
    breq.out_lightmap_bimage = lightmap_out;
    breq.out_probes_dir = probes_dir;
    breq.lights = lights;
    breq.light_count = 2u;
    breq.probes = probes;
    breq.probe_count = 2u;
    breq.ambient_sky_rgb[0] = 0.0f;
    breq.ambient_sky_rgb[1] = 0.0f;
    breq.ambient_sky_rgb[2] = 0.0f;
    breq.samples_per_element = 32;
    breq.bounce_count = 2;
    breq.lightmap_resolution = 128;
    breq.subdivide_shadow_edges = 1;
    breq.prefer_oidn = 1;

    df_bake_world_light_report_t brep{};
    int bok = df_bake_world_lighting(&breq, &brep, &diags);
    if (!bok) {
        for (size_t i = 0; i < diags.count; ++i) {
            std::fprintf(stderr, "bake diag[%zu]: %s: %s\n", i, diags.items[i].code, diags.items[i].message);
        }
    }
    std::printf("  [world bake] ok=%d used_oidn=%d verts=%u dir_verts=%u sh_samples=%u probes=%u lm=%d elapsed=%.1f ms\n",
                brep.ok, brep.used_oidn, brep.vertices_baked, brep.rnm_directional_vertices,
                brep.ambientsh_samples, brep.probes_baked, brep.lightmap_baked, brep.elapsed_ms);

    CHECK(bok == 1 && brep.ok == 1, "df_bake_world_lighting succeeded on 2-chamber room");
    CHECK(diags.error_count == 0u, "df_bake_world_lighting emitted zero errors");
    CHECK(brep.vertices_baked > 48u, "subdivide_shadow_edges + 3-basis RNM baked all vertices");
    CHECK(brep.rnm_directional_vertices > 0u, "baked directional RNM vertices > 0");
    CHECK(brep.shadow_audit.runtime_entity_lights == 1u && brep.shadow_audit.total_shadow_slices == 6u,
          "shadow_audit accounts 0 slices for STATIC light and 6 slices for DYNAMIC point light");

    /* Test 3: Inspect baked .bmodel vertices in Chamber +X vs sealed Chamber -X. */
    std::vector<uint8_t> bm_raw;
    CHECK(read_bytes(bmodel_out, &bm_raw), "read baked .bmodel bytes");
    df_bmodel_parsed_t parsed{};
    CHECK(df_bmodel_parse(bm_raw.data(), bm_raw.size(), &parsed, &diags) == 1,
          "baked .bmodel passes authoritative df_bmodel_parse");

    float max_pos_b0 = 0.0f;
    float max_neg_any = 0.0f;
    float sum_floor_b1 = 0.0f;
    float sum_floor_b2 = 0.0f;
    uint32_t floor_pos_samples = 0u;

    for (uint32_t s = 0; s < parsed.surface_count; ++s) {
        const df_bmodel_surface_t &sf = parsed.surfaces[s];
        for (uint32_t v = 0; v < sf.vert_count; ++v) {
            const uint8_t *vp = sf.verts_raw + static_cast<size_t>(v) * 48u;
            float px = rd_bef32(vp + 0x00);
            float py = rd_bef32(vp + 0x04);
            float pz = rd_bef32(vp + 0x08);
            float nz = (static_cast<float>(vp[0x16]) - 128.0f) / 127.0f;

            float b0[3], b1[3], b2[3];
            df_decode_irradiance_rgba8(vp + 0x1C, b0);
            df_decode_irradiance_rgba8(vp + 0x28, b1);
            df_decode_irradiance_rgba8(vp + 0x2C, b2);

            float l0 = rgb_lum(b0);
            float l1 = rgb_lum(b1);
            float l2 = rgb_lum(b2);

            if (px > 0.0f) {
                max_pos_b0 = std::max(max_pos_b0, l0);
                /* Check Chamber +X floor vertices south of the +Y light (py <= 64, pz ~ 0, normal +Z). */
                if (pz < 1.0f && nz > 0.9f && py <= 64.0f) {
                    sum_floor_b1 += l1;
                    sum_floor_b2 += l2;
                    floor_pos_samples++;
                }
            } else if (px < 0.0f) {
                max_neg_any = std::max({ max_neg_any, l0, l1, l2 });
            }
        }
    }
    df_bmodel_free(&parsed);

    CHECK(max_pos_b0 > 0.25f, "Chamber +X vertices have bright non-zero decoded RNM Basis 0 irradiance");
    CHECK(max_neg_any == 0.0f, "sealed Chamber -X vertices have zero wall-leak (and exclude DYNAMIC light)");
    CHECK(floor_pos_samples > 0u && sum_floor_b1 > 2.5f * sum_floor_b2,
          "angled +Y light produces strongly asymmetric Basis 1 (0x28..0x2B) vs Basis 2 (0x2C..0x2F) tangent lobes");

    /* Test 4: Validate raytraced .ambientsh (0x21155702) and Chamber +X > 10x Chamber -X L0 energy. */
    df_ambientsh_info_t sh_info{};
    CHECK(df_validate_ambientsh_file(ambientsh_out, &sh_info, &diags) == 1,
          "raytraced .ambientsh passes df_validate_ambientsh_file");
    CHECK(sh_info.magic == 0x21155702u && sh_info.has_nonzero_irradiance == 1,
          "raytraced .ambientsh has 0x21155702 magic and nonzero irradiance");

    std::vector<uint8_t> sh_raw;
    CHECK(read_bytes(ambientsh_out, &sh_raw), "read .ambientsh bytes");
    uint32_t sh_nodes = rd_be32(sh_raw.data() + 4u);
    uint32_t sh_samples = rd_be32(sh_raw.data() + 8u);
    const uint8_t *sbase = sh_raw.data() + 12u + static_cast<size_t>(sh_nodes) * 32u;
    double pos_l0_sum = 0.0, neg_l0_sum = 0.0;
    uint32_t pos_probes = 0u, neg_probes = 0u;
    for (uint32_t i = 0; i < sh_samples; ++i) {
        const uint8_t *sp = sbase + static_cast<size_t>(i) * 60u;
        float l0_rgb[3] = {
            f16_to_f32(rd_be16(sp + 0u)),
            f16_to_f32(rd_be16(sp + 2u)),
            f16_to_f32(rd_be16(sp + 4u))
        };
        int16_t sx = rd_bes16(sp + 54u);
        float e = std::max(0.0f, rgb_lum(l0_rgb));
        if (sx > 0) { pos_l0_sum += e; pos_probes++; }
        else if (sx < 0) { neg_l0_sum += e; neg_probes++; }
    }
    double avg_pos_l0 = pos_probes ? (pos_l0_sum / pos_probes) : 0.0;
    double avg_neg_l0 = neg_probes ? (neg_l0_sum / neg_probes) : 0.0;
    CHECK(pos_probes > 0u && neg_probes > 0u, ".ambientsh placed probes in both Chamber +X and Chamber -X");
    CHECK(avg_pos_l0 > 0.05 && avg_pos_l0 > 10.0 * avg_neg_l0,
          "Chamber +X .ambientsh L0 energy is > 10x sealed Chamber -X probe energy");

    /* Test 5: Validate 128x128x6 7-mip BC6H cubemap probes and UV1 denoised lightmap .bimage. */
    char probe_pos_path[MAX_PATH], probe_neg_path[MAX_PATH];
    std::snprintf(probe_pos_path, sizeof(probe_pos_path), "%s\\probe_chamber_pos_compressed.bimage", probes_dir);
    std::snprintf(probe_neg_path, sizeof(probe_neg_path), "%s\\probe_chamber_neg_compressed.bimage", probes_dir);

    df_bimage_file_t cube_pos{}, cube_neg{};
    CHECK(df_bimage_read_file(probe_pos_path, &cube_pos, &diags) == 1, "parse Chamber +X BC6H probe .bimage");
    CHECK(df_bimage_read_file(probe_neg_path, &cube_neg, &diags) == 1, "parse Chamber -X BC6H probe .bimage");
    CHECK(cube_pos.texture_type == DF_BIM_TT_CUBIC &&
          cube_pos.width == 128u && cube_pos.height == 128u &&
          cube_pos.mip_level_count == 7u && cube_pos.mip_record_count == 42u &&
          cube_pos.fmt_block[0] == DF_BIM_FMT_BC6H,
          "scene-captured probe is valid BIM v7 TT_CUBIC 128x128x6 7-mip FMT_BC6H (22)");

    double pos_cube_energy = 0.0, neg_cube_energy = 0.0;
    for (size_t f = 0; f < 6u; ++f) {
        uint8_t *rgba = nullptr;
        uint32_t fw = 0, fh = 0;
        if (df_bimage_decode_mip_rgba8(&cube_pos, f, &rgba, &fw, &fh, &diags) && rgba) {
            for (size_t p = 0; p < static_cast<size_t>(fw) * fh; ++p) {
                pos_cube_energy += rgba[p * 4u + 0u] + rgba[p * 4u + 1u] + rgba[p * 4u + 2u];
            }
            std::free(rgba);
        }
        if (df_bimage_decode_mip_rgba8(&cube_neg, f, &rgba, &fw, &fh, &diags) && rgba) {
            for (size_t p = 0; p < static_cast<size_t>(fw) * fh; ++p) {
                neg_cube_energy += rgba[p * 4u + 0u] + rgba[p * 4u + 1u] + rgba[p * 4u + 2u];
            }
            std::free(rgba);
        }
    }
    CHECK(pos_cube_energy > 1000.0 && neg_cube_energy == 0.0,
          "Chamber +X BC6H cubemap reflects lit room geometry while sealed Chamber -X probe is dark");
    df_bimage_free(&cube_pos);
    df_bimage_free(&cube_neg);

    df_bimage_file_t lm_img{};
    CHECK(brep.lightmap_baked == 1 && df_bimage_read_file(lightmap_out, &lm_img, &diags) == 1,
          "UV1 denoised lightmap .bimage is valid BIM v7");
    CHECK(lm_img.texture_type == DF_BIM_TT_2D && lm_img.width == 128u && lm_img.height == 128u &&
          lm_img.fmt_block[0] == DF_BIM_FMT_BC7,
          "UV1 denoised lightmap .bimage has expected 2D BC7 mip chain");
    uint8_t *lm_rgba = nullptr;
    uint32_t lmw = 0, lmh = 0;
    CHECK(df_bimage_decode_mip_rgba8(&lm_img, 0u, &lm_rgba, &lmw, &lmh, &diags) == 1 && lm_rgba != nullptr,
          "decode UV1 denoised lightmap mip 0");
    if (lm_rgba) {
        size_t bright_texels = 0u;
        for (size_t p = 0; p < static_cast<size_t>(lmw) * lmh; ++p) {
            if (lm_rgba[p * 4u + 0u] > 20u) bright_texels++;
        }
        CHECK(bright_texels > 64u, "UV1 denoised lightmap contains lit chart texels");
        std::free(lm_rgba);
    }
    df_bimage_free(&lm_img);

    df_diag_list_free(&diags);
}

/* --------------------------------------------------------------------------
 * Test 6: .bmodel with extra_names > 0, Zeroed UV1 Auto-Unwrap, and In-Place Alias Bake
 * -------------------------------------------------------------------------- */
void test_extra_names_and_inplace_alias(const char *work_dir) {
    char bm_path[MAX_PATH], lm_path[MAX_PATH];
    std::snprintf(bm_path, sizeof(bm_path), "%s\\extra_names_room.bmodel", work_dir);
    std::snprintf(lm_path, sizeof(lm_path), "%s\\extra_names_auto_uv1.bimage", work_dir);

    /* Construct a minimal valid .bmodel v0x1b with 2 extra_names strings and 1 floor quad (4 verts, 6 indices). */
    std::vector<uint8_t> raw;
    const uint8_t hdr8[8] = { 0x1B, 0x4C, 0x4D, 0x42, 0x50, 0xE5, 0xBC, 0x05 };
    const uint8_t desc4[4] = { 0x00, 0x01, 0x80, 0x1F };
    const uint8_t magic4[4] = { 0x1B, 0x4C, 0x4D, 0x42 };
    const float hfloats[10] = { 1, 1, 1, 0, 0, 0, 1, 1, 0, 0 };

    auto put_be16 = [&](uint16_t v) { raw.push_back(static_cast<uint8_t>(v >> 8)); raw.push_back(static_cast<uint8_t>(v)); };
    auto put_be32 = [&](uint32_t v) {
        raw.push_back(static_cast<uint8_t>(v >> 24));
        raw.push_back(static_cast<uint8_t>(v >> 16));
        raw.push_back(static_cast<uint8_t>(v >> 8));
        raw.push_back(static_cast<uint8_t>(v));
    };
    auto put_le32 = [&](uint32_t v) {
        raw.push_back(static_cast<uint8_t>(v));
        raw.push_back(static_cast<uint8_t>(v >> 8));
        raw.push_back(static_cast<uint8_t>(v >> 16));
        raw.push_back(static_cast<uint8_t>(v >> 24));
    };
    auto put_bef32 = [&](float f) { uint32_t u = 0; std::memcpy(&u, &f, 4u); put_be32(u); };
    auto put_str = [&](const char *s) {
        uint32_t n = static_cast<uint32_t>(std::strlen(s));
        put_le32(n);
        raw.insert(raw.end(), reinterpret_cast<const uint8_t *>(s), reinterpret_cast<const uint8_t *>(s) + n);
    };

    raw.insert(raw.end(), hdr8, hdr8 + 8u);
    put_be32(1u); /* 1 surface */
    put_str("materials/industrial/floor_extra");
    put_be32(0x12345678u);
    put_be32(0xFFFFFFFFu);
    put_be32(0u);
    put_be32(2u); /* 2 extra_names strings! */
    put_str("textures/industrial/detail_a");
    put_str("textures/industrial/detail_b");
    put_be32(4u); /* nv */
    put_be32(6u); /* ni */
    raw.insert(raw.end(), desc4, desc4 + 4u);
    for (int i = 0; i < 10; ++i) put_bef32(hfloats[i]);

    const float quad_xy[4][2] = { { -128.0f, -128.0f }, { 128.0f, -128.0f }, { 128.0f, 128.0f }, { -128.0f, 128.0f } };
    for (int v = 0; v < 4; ++v) {
        put_bef32(quad_xy[v][0]);
        put_bef32(quad_xy[v][1]);
        put_bef32(0.0f);
        put_bef32(quad_xy[v][0] / 128.0f);
        put_bef32(quad_xy[v][1] / 128.0f);
        /* normal (0,0,+1) = (128,128,255,0), tangent (+1,0,0) = (255,128,128,128) */
        const uint8_t nt_col[12] = { 128, 128, 255, 0, 255, 128, 128, 128, 255, 255, 255, 255 };
        raw.insert(raw.end(), nt_col, nt_col + 12u);
        /* zeroed UV1 (8 bytes) + legacy tail8 */
        const uint8_t zero_uv1_tail[16] = { 0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0 };
        raw.insert(raw.end(), zero_uv1_tail, zero_uv1_tail + 16u);
    }
    const uint16_t idx6[6] = { 0, 2, 1, 0, 3, 2 };
    for (int k = 0; k < 6; ++k) put_be16(idx6[k]);
    put_bef32(-128.0f); put_bef32(-128.0f); put_bef32(0.0f);
    put_bef32( 128.0f); put_bef32( 128.0f); put_bef32(0.0f);
    put_be32(0u);
    raw.insert(raw.end(), magic4, magic4 + 4u);
    put_be32(0u); /* 0 trailing ranges */

    FILE *bf = std::fopen(bm_path, "wb");
    CHECK(bf != nullptr, "write extra_names fixture .bmodel");
    if (!bf) return;
    std::fwrite(raw.data(), 1u, raw.size(), bf);
    std::fclose(bf);

    df_authored_light_t lt{};
    std::snprintf(lt.name, sizeof(lt.name), "overhead_spot");
    lt.shape = DF_LIGHT_SHAPE_SPOT;
    lt.mobility = DF_LIGHT_MOB_STATIC;
    lt.pos[0] = 0.0f; lt.pos[1] = 64.0f; lt.pos[2] = 180.0f;
    lt.dir[0] = 0.0f; lt.dir[1] = -0.3f; lt.dir[2] = -0.95f;
    lt.color_rgb[0] = 2.5f; lt.color_rgb[1] = 2.5f; lt.color_rgb[2] = 2.5f;
    lt.radius = 500.0f;
    lt.spot_outer_deg = 85.0f;
    lt.spot_inner_deg = 50.0f;

    df_bake_world_light_req_t req{};
    req.bmodel_in_path = bm_path;
    req.bmodel_out_path = bm_path; /* In-place aliasing! */
    req.out_lightmap_bimage = lm_path;
    req.lights = &lt;
    req.light_count = 1u;
    req.samples_per_element = 16;
    req.bounce_count = 1;
    req.lightmap_resolution = 64;
    req.prefer_oidn = 0;

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_bake_world_light_report_t rep{};
    CHECK(df_bake_world_lighting(&req, &rep, &diags) == 1 && rep.ok == 1,
          "in-place .bmodel bake with extra_names=2 and auto-UV1 unwrap succeeded");
    CHECK(rep.vertices_baked == 4u && rep.lightmap_baked == 1,
          "extra_names .bmodel baked 4 vertices and emitted auto-UV1 lightmap");

    std::vector<uint8_t> after;
    CHECK(read_bytes(bm_path, &after) && after.size() == raw.size(),
          "in-place extra_names .bmodel preserved exact byte size including extra_names table");
    df_diag_list_free(&diags);
}

/* --------------------------------------------------------------------------
 * Test 7: Zero-Thickness x = 0 Wall Plane + STATIONARY_SHADOWED Indirect-Only GI
 * -------------------------------------------------------------------------- */
void test_zero_thickness_wall_and_stationary_shadowed_gi(const char *work_dir) {
    char obj_path[MAX_PATH], bm_path[MAX_PATH];
    std::snprintf(obj_path, sizeof(obj_path), "%s\\zero_thick_wall.obj", work_dir);
    std::snprintf(bm_path, sizeof(bm_path), "%s\\zero_thick_wall.bmodel", work_dir);

    FILE *of = std::fopen(obj_path, "wb");
    CHECK(of != nullptr, "create zero-thickness wall .obj");
    if (!of) return;
    std::fprintf(of, "# exported by SnapMap+ from DOOM (2016)\n");
    int vbase = 1;
    /* Touching chambers [-256, 0] and [0, 256] meeting directly on the plane x = 0.0f! */
    emit_inward_room_box_obj(of, &vbase, -256.0f, -128.0f, 0.0f,   0.0f, 128.0f, 192.0f, "concrete_neg_touch");
    emit_inward_room_box_obj(of, &vbase,    0.0f, -128.0f, 0.0f, 256.0f, 128.0f, 192.0f, "concrete_pos_touch");
    std::fclose(of);

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_cook_model_req_t mreq{};
    mreq.kind = DF_MODEL_STATIC_BMODEL;
    mreq.input_path = obj_path;
    mreq.output_path = bm_path;
    mreq.scale = 1.0f;
    mreq.auto_uv_unwrap_uv1 = 0;
    CHECK(df_cook_model(&mreq, &diags) == 1, "cook touching x=0 2-chamber .bmodel");

    /* STATIONARY_SHADOWED downward spotlight aimed strictly at floor center (+128, 0, 0):
     * ceiling (z = 192) is outside the downward cone, so ceiling receives ONLY multi-bounce indirect GI! */
    df_authored_light_t lt{};
    std::snprintf(lt.name, sizeof(lt.name), "hero_stationary_spot");
    lt.shape = DF_LIGHT_SHAPE_SPOT;
    lt.mobility = DF_LIGHT_MOB_STATIONARY_SHADOWED;
    lt.pos[0] = 128.0f; lt.pos[1] = 0.0f; lt.pos[2] = 160.0f;
    lt.dir[0] = 0.0f;   lt.dir[1] = 0.0f; lt.dir[2] = -1.0f;
    lt.color_rgb[0] = 4.0f; lt.color_rgb[1] = 3.5f; lt.color_rgb[2] = 3.0f;
    lt.radius = 600.0f;
    lt.spot_outer_deg = 70.0f;
    lt.spot_inner_deg = 40.0f;
    lt.cast_shadows = 1;

    df_bake_world_light_req_t breq{};
    breq.bmodel_in_path = bm_path;
    breq.bmodel_out_path = bm_path;
    breq.lights = &lt;
    breq.light_count = 1u;
    breq.samples_per_element = 48;
    breq.bounce_count = 2;
    breq.prefer_oidn = 0;

    df_bake_world_light_report_t brep{};
    CHECK(df_bake_world_lighting(&breq, &brep, &diags) == 1 && brep.ok == 1,
          "bake touching x=0 .bmodel with STATIONARY_SHADOWED hero spotlight");

    std::vector<uint8_t> bm_raw;
    CHECK(read_bytes(bm_path, &bm_raw), "read baked touching x=0 .bmodel");
    df_bmodel_parsed_t parsed{};
    CHECK(df_bmodel_parse(bm_raw.data(), bm_raw.size(), &parsed, &diags) == 1, "parse touching x=0 .bmodel");

    float max_pos_indirect = 0.0f;
    float max_neg_leak = 0.0f;
    for (uint32_t s = 0; s < parsed.surface_count; ++s) {
        const df_bmodel_surface_t &sf = parsed.surfaces[s];
        bool is_neg_chamber = (std::strstr(sf.material, "neg_touch") != nullptr);
        for (uint32_t v = 0; v < sf.vert_count; ++v) {
            const uint8_t *vp = sf.verts_raw + static_cast<size_t>(v) * 48u;
            float b0[3], b1[3], b2[3];
            df_decode_irradiance_rgba8(vp + 0x1C, b0);
            df_decode_irradiance_rgba8(vp + 0x28, b1);
            df_decode_irradiance_rgba8(vp + 0x2C, b2);
            float e = std::max({ rgb_lum(b0), rgb_lum(b1), rgb_lum(b2) });
            if (is_neg_chamber) max_neg_leak = std::max(max_neg_leak, e);
            else                max_pos_indirect = std::max(max_pos_indirect, e);
        }
    }
    df_bmodel_free(&parsed);
    df_diag_list_free(&diags);

    CHECK(max_pos_indirect > 0.02f,
          "STATIONARY_SHADOWED light bakes non-zero multi-bounce indirect GI onto Chamber +X");
    CHECK(max_neg_leak == 0.0f,
          "zero-thickness touching wall at x = 0.0f has exact 0.0 wall-leak even on x = 0 boundary vertices");
}

} /* namespace */

int main() {
    char tmp_dir[MAX_PATH];
    DWORD tlen = GetTempPathA(MAX_PATH, tmp_dir);
    char work_dir[MAX_PATH];
    std::snprintf(work_dir, sizeof(work_dir), "%sdf_light_oidn_test_%lu",
                  (tlen > 0 && tlen < MAX_PATH) ? tmp_dir : ".\\",
                  static_cast<unsigned long>(GetCurrentProcessId()));
    remove_dir_recursive(work_dir);
    CreateDirectoryA(work_dir, nullptr);

    test_shadow_frustum_auditor();
    test_oidn_and_svgf_denoiser();
    test_two_chamber_world_bake(work_dir);
    test_extra_names_and_inplace_alias(work_dir);
    test_zero_thickness_wall_and_stationary_shadowed_gi(work_dir);

    remove_dir_recursive(work_dir);

    std::printf("cook_light_oidn_test: %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
