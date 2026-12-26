/* worldedit_terrain.cpp -- Doomforge Phase 7 Interactive 3D Heightfield Terrain & Splat Engine:
 *   - Arbitrary-resolution heightfield terrain patches (16x16..64x64 cells) in .world.json.
 *   - df_worldedit_sculpt_terrain implementing all 7 deterministic brushes:
 *       1. raise        (smooth C1 cosine radial falloff: 0.5 * (1 + cos(pi * d / r)))
 *       2. lower        (smooth C1 cosine radial falloff)
 *       3. flatten      (lerp toward target_z)
 *       4. smooth       (order-independent 3x3 Laplacian neighbor relaxation)
 *       5. ramp_grade   (carves smooth walkable incline between center_xy and end_xy clamped <= 42 deg!)
 *       6. noise_crags  (seeded deterministic 4-octave FBM ridged Hell/canyon terrain stamp)
 *       7. paint_layer  (normalized 4-layer splat weights: 0=rock, 1=ash_dirt, 2=tech_metal, 3=hell_lava)
 *   - Exact area-weighted per-vertex normals, blended 4-layer splat RGB colors, exact per-cell
 *     triangle slope angles, and steep_unwalkable (> 46 deg) flags for the 3D walkability overlay.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "df_composer.h"
#include "../workbenches/worlddoc/wbwd_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

/* ---------------- Shared Internal WorldEdit Scene & Terrain Model ---------------- */
namespace df_we {

struct WeFaceOverride {
    std::string face;     /* "-x", "+x", "-y", "+y", "-z", "+z" */
    std::string material;
    float uv_scale[2] = { 1.0f, 1.0f };
    float uv_offset[2] = { 0.0f, 0.0f };
    float uv_rot_deg = 0.0f;
};

struct WeBrush {
    std::string id;
    std::string name;
    std::string shape = "box";
    float mins[3] = { -128.0f, -128.0f, 0.0f };
    float maxs[3] = {  128.0f,  128.0f, 128.0f };
    std::string material = "foundry_wall_panel";
    float uv_scale[2] = { 1.0f, 1.0f };
    float uv_offset[2] = { 0.0f, 0.0f };
    float uv_rot_deg = 0.0f;
    std::vector<WeFaceOverride> face_overrides;
    float wall_thickness = 32.0f;
    int step_count = 8;
    bool auto_player_clip_ramp = true;
    int yaw_deg = 0;
    int sides = 8;
    uint32_t mask = 0x19u;
    bool visible = true;
    bool locked = false;
};

struct WeTerrain {
    std::string id;
    std::string name;
    float origin[3] = { -1024.0f, -1024.0f, 0.0f };
    float size[2] = { 2048.0f, 2048.0f };
    int cells_x = 32;
    int cells_y = 32;
    std::string layer_materials[4] = {
        "hell_basalt_rock",
        "hell_ash_dirt",
        "uac_tech_metal",
        "hell_molten_lava"
    };
    std::vector<float> heights;
    std::vector<float> splats;
    bool visible = true;
    bool locked = false;
};

struct WeVolume {
    std::string id;
    std::string name;
    std::string kind = "collision_solid";
    std::string preset;
    float mins[3] = { -64.0f, -64.0f, 0.0f };
    float maxs[3] = {  64.0f,  64.0f, 128.0f };
    uint32_t mask = 0x19u;
    std::string material;
    float start_xyz[3] = { 0.0f, 0.0f, 0.0f };
    float end_xyz[3] = { 0.0f, 128.0f, 128.0f };
    bool bidirectional = true;
    float max_hull_radius = 64.0f;
    uint16_t travel_time = 85u;
    float fog_color_rgb[3] = { 0.14f, 0.15f, 0.18f };
    float fog_density = 0.0018f;
    float height_fog_density = 0.0045f;
    float height_fog_falloff = 0.0080f;
    float height_fog_base_z = 0.0f;
    float inscatter_color_rgb[3] = { 0.86f, 0.58f, 0.34f };
    uint16_t environment_slot = 1u;
    std::string reverb_bus = "reverb_industrial_hall";
    std::string gun_environment = "gun_indoor_large";
    float pos[3] = { 0.0f, 0.0f, 220.0f };
    float dir[3] = { 0.0f, 0.0f, -1.0f };
    float color_rgb[3] = { 1.0f, 0.90f, 0.78f };
    float radius = 640.0f;
    float spot_outer_deg = 75.0f;
    float spot_inner_deg = 45.0f;
    int mobility = 2;
    bool cast_shadows = true;
    bool flickering = false;
    int yaw_deg = 0;
    bool visible = true;
    bool locked = false;
};

struct WeSceneDoc {
    std::string room_name = "arena_starter";
    std::string display_name = "Arena Starter";
    std::string template_id = "arena_starter";
    std::string theme = "#str_snap_module_theme_industrial";
    float grid_snap = 16.0f;
    bool open_roof_sky = false;
    std::string sky_material = "hell_canyon_sky";
    int next_id = 1;
    std::vector<WeBrush> brushes;
    std::vector<WeTerrain> terrains;
    std::vector<WeVolume> volumes;
};

struct WeTri {
    float v[3][3];
    float n[3];
    float uv[3][2];
    uint32_t mask = 0x19u;
    bool emit_render = true;
    bool is_terrain = false;
    bool terrain_steep = false;
    float slope_deg = 0.0f;
    std::string brush_id;
    std::string face_tag;
    std::string material;
};

struct WeTerrainDerived {
    std::vector<float> normals;
    std::vector<float> splat_colors;
    std::vector<float> cell_slopes;
    std::vector<uint8_t> cell_steep;
    int steep_count = 0;
    std::vector<WeTri> tris;
};

struct WeShadowSummary {
    int light_count = 0;
    int runtime_lights = 0;
    int shadow_casting_lights = 0;
    int shadow_slices_used = 0;
    int worst_frustum_slices = 0;
    bool exceeds_safe_160 = false;
    bool exceeds_default_256 = false;
    bool exceeds_gl_819 = false;
    bool exceeds_vk_1024 = false;
};

std::string we_world_rel_path(const std::string &room_name);
uint32_t we_parse_mask_str(const std::string &s, uint32_t def_mask);
std::string we_format_mask_str(uint32_t mask);
bool we_load_scene_doc(const char *mod_dir, const char *room_name, WeSceneDoc &out_doc, df_diag_list_t *diags);
bool we_save_scene_doc(const char *mod_dir, const WeSceneDoc &doc, bool record_undo, const char *actor, df_diag_list_t *diags);
WeShadowSummary we_compute_shadow_summary(const WeSceneDoc &doc);
wbwd::JsonVal we_shadow_summary_to_json(const WeShadowSummary &ss);

void we_init_terrain_arrays(WeTerrain &t);
void we_seed_outdoor_canyon_terrain(WeTerrain &t);
void we_eval_terrain_derived(const WeTerrain &t, WeTerrainDerived &out_der);

} /* namespace df_we */

namespace df_we {

namespace {

constexpr float kPi = 3.14159265358979323846f;
constexpr float kRadToDeg = 180.0f / kPi;
/* Max ramp_grade slope clamped safely <= 42.0 deg (using 41.2 deg = tan 0.8754 so discrete grid triangles never exceed 42.0 deg) */
constexpr float kMaxRampSlopeDeg = 41.2f;
constexpr float kMaxRampTan = 0.875433f;
constexpr float kSteepWalkLimitDeg = 46.0f;

/* 4 DOOM splat palettes: 0=rock, 1=ash_dirt, 2=tech_metal, 3=hell_lava */
static const float kSplatPaletteRgb[4][3] = {
    { 0.36f, 0.31f, 0.28f }, /* rock: basalt crag */
    { 0.48f, 0.42f, 0.33f }, /* ash_dirt: canyon ash */
    { 0.42f, 0.46f, 0.52f }, /* tech_metal: UAC plating */
    { 0.95f, 0.32f, 0.08f }  /* hell_lava: glowing magma */
};

float c1_cosine_falloff(float dist, float radius)
{
    if (radius <= 1e-4f || dist >= radius) return 0.0f;
    if (dist <= 0.0f) return 1.0f;
    return 0.5f * (1.0f + std::cos(kPi * (dist / radius)));
}

uint32_t hash_2d_u32(int ix, int iy, uint32_t seed)
{
    uint32_t h = seed ^ 0x9E3779B9u;
    h ^= static_cast<uint32_t>(ix) * 0x85EBCA6Bu;
    h = (h << 13) | (h >> 19);
    h ^= static_cast<uint32_t>(iy) * 0xC2B2AE35u;
    h *= 0x27D4EB2Fu;
    h ^= h >> 16;
    return h;
}

float value_noise_2d(float x, float y, uint32_t seed)
{
    int ix = static_cast<int>(std::floor(x));
    int iy = static_cast<int>(std::floor(y));
    float fx = x - static_cast<float>(ix);
    float fy = y - static_cast<float>(iy);
    /* Quintic C2 fade curve */
    float ux = fx * fx * fx * (fx * (fx * 6.0f - 15.0f) + 10.0f);
    float uy = fy * fy * fy * (fy * (fy * 6.0f - 15.0f) + 10.0f);

    auto corner = [&](int dx, int dy) -> float {
        uint32_t h = hash_2d_u32(ix + dx, iy + dy, seed);
        return static_cast<float>(h & 0xFFFFu) / 65535.0f;
    };
    float c00 = corner(0, 0), c10 = corner(1, 0);
    float c01 = corner(0, 1), c11 = corner(1, 1);
    float nx0 = c00 + ux * (c10 - c00);
    float nx1 = c01 + ux * (c11 - c01);
    return nx0 + uy * (nx1 - nx0);
}

/* 4-octave deterministic ridged multifractal FBM in [-0.35 .. +1.0] for Hell/canyon crags */
float ridged_fbm_2d(float world_x, float world_y, uint32_t seed)
{
    float freq = 1.0f / 192.0f;
    float amp = 0.58f;
    float sum = 0.0f;
    float norm = 0.0f;
    for (int oct = 0; oct < 4; ++oct) {
        float n = value_noise_2d(world_x * freq + static_cast<float>(oct) * 17.3f,
                                 world_y * freq - static_cast<float>(oct) * 11.7f,
                                 seed + static_cast<uint32_t>(oct) * 1013u);
        float ridge = 1.0f - std::fabs(2.0f * n - 1.0f);
        ridge *= ridge;
        sum += ridge * amp;
        norm += amp;
        freq *= 2.07f;
        amp *= 0.50f;
    }
    return (norm > 1e-6f) ? (sum / norm) : 0.0f;
}

float sample_terrain_bilinear_z(const WeTerrain &t, float wx, float wy)
{
    const int nx = t.cells_x + 1;
    const int ny = t.cells_y + 1;
    if (t.heights.size() < static_cast<size_t>(nx * ny)) return t.origin[2];

    float u = (wx - t.origin[0]) / std::max(1.0f, t.size[0]) * static_cast<float>(t.cells_x);
    float v = (wy - t.origin[1]) / std::max(1.0f, t.size[1]) * static_cast<float>(t.cells_y);
    u = std::clamp(u, 0.0f, static_cast<float>(t.cells_x));
    v = std::clamp(v, 0.0f, static_cast<float>(t.cells_y));

    int x0 = std::min(static_cast<int>(std::floor(u)), t.cells_x - 1);
    int y0 = std::min(static_cast<int>(std::floor(v)), t.cells_y - 1);
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    int x1 = std::min(x0 + 1, t.cells_x);
    int y1 = std::min(y0 + 1, t.cells_y);
    float tx = u - static_cast<float>(x0);
    float ty = v - static_cast<float>(y0);

    float z00 = t.heights[static_cast<size_t>(y0 * nx + x0)];
    float z10 = t.heights[static_cast<size_t>(y0 * nx + x1)];
    float z01 = t.heights[static_cast<size_t>(y1 * nx + x0)];
    float z11 = t.heights[static_cast<size_t>(y1 * nx + x1)];
    float zx0 = z00 + tx * (z10 - z00);
    float zx1 = z01 + tx * (z11 - z01);
    return zx0 + ty * (zx1 - zx0);
}

void blend_splat_at_vertex(WeTerrain &t, size_t v_idx, int layer, float alpha)
{
    layer = std::clamp(layer, 0, 3);
    alpha = std::clamp(alpha, 0.0f, 1.0f);
    if (alpha <= 1e-6f) return;

    float *sp = &t.splats[v_idx * 4u];
    float sum = 0.0f;
    for (int k = 0; k < 4; ++k) {
        float target = (k == layer) ? 1.0f : 0.0f;
        sp[k] = std::max(0.0f, sp[k] + alpha * (target - sp[k]));
        sum += sp[k];
    }
    if (sum > 1e-6f) {
        for (int k = 0; k < 4; ++k) sp[k] /= sum;
    } else {
        sp[0] = 1.0f; sp[1] = sp[2] = sp[3] = 0.0f;
    }
}

} /* namespace */

void we_init_terrain_arrays(WeTerrain &t)
{
    t.cells_x = std::clamp(t.cells_x, 4, 64);
    t.cells_y = std::clamp(t.cells_y, 4, 64);
    const size_t vcnt = static_cast<size_t>(t.cells_x + 1) * static_cast<size_t>(t.cells_y + 1);
    t.heights.assign(vcnt, t.origin[2]);
    t.splats.assign(vcnt * 4u, 0.0f);
    for (size_t i = 0; i < vcnt; ++i) {
        t.splats[i * 4u + 0u] = 1.0f; /* 100% layer 0 (rock) initially */
    }
}

void we_seed_outdoor_canyon_terrain(WeTerrain &t)
{
    we_init_terrain_arrays(t);
    const int nx = t.cells_x + 1;
    const int ny = t.cells_y + 1;

    for (int iy = 0; iy < ny; ++iy) {
        float wy = t.origin[1] + (static_cast<float>(iy) / static_cast<float>(t.cells_y)) * t.size[1];
        for (int ix = 0; ix < nx; ++ix) {
            float wx = t.origin[0] + (static_cast<float>(ix) / static_cast<float>(t.cells_x)) * t.size[0];
            size_t vi = static_cast<size_t>(iy * nx + ix);

            /* North/South steep canyon walls (> 46 deg near |wy| > 620) + flat East-West walkable valley */
            float ay = std::fabs(wy);
            float z = t.origin[2];
            if (ay > 520.0f) {
                float t_wall = std::min(1.0f, (ay - 520.0f) / 300.0f);
                z += 220.0f * t_wall * t_wall + 42.0f * ridged_fbm_2d(wx, wy, 0xD0062016u) * t_wall;
            } else {
                /* Gentle walkable undulations along valley floor */
                float portal_keepout = std::clamp((820.0f - std::fabs(wx)) / 220.0f, 0.0f, 1.0f);
                z += 14.0f * (ridged_fbm_2d(wx, wy, 0xCA4104u) - 0.35f) * portal_keepout;
            }

            /* Molten lava basin in south-central trench */
            float dlx = (wx - 0.0f) / 130.0f;
            float dly = (wy + 470.0f) / 180.0f;
            float lava_r2 = dlx * dlx + dly * dly;
            if (lava_r2 < 1.0f) {
                float dip = 1.0f - lava_r2;
                z -= 28.0f * dip;
                blend_splat_at_vertex(t, vi, 3, std::min(1.0f, dip * 1.35f)); /* hell_lava */
            } else if (ay < 340.0f) {
                blend_splat_at_vertex(t, vi, 1, 0.72f); /* ash_dirt trail */
            }
            t.heights[vi] = z;
        }
    }
}

void we_eval_terrain_derived(const WeTerrain &t, WeTerrainDerived &out_der)
{
    out_der = WeTerrainDerived{};
    const int cx_cnt = std::max(1, t.cells_x);
    const int cy_cnt = std::max(1, t.cells_y);
    const int nx = cx_cnt + 1;
    const int ny = cy_cnt + 1;
    const size_t vcnt = static_cast<size_t>(nx) * static_cast<size_t>(ny);
    const size_t ccnt = static_cast<size_t>(cx_cnt) * static_cast<size_t>(cy_cnt);

    out_der.normals.assign(vcnt * 3u, 0.0f);
    out_der.splat_colors.assign(vcnt * 3u, 0.0f);
    out_der.cell_slopes.assign(ccnt, 0.0f);
    out_der.cell_steep.assign(ccnt, 0u);
    out_der.tris.reserve(ccnt * 2u);

    if (t.heights.size() < vcnt) {
        for (size_t i = 0; i < vcnt; ++i) out_der.normals[i * 3u + 2u] = 1.0f;
        return;
    }

    /* Blended 4-layer splat RGB colors */
    for (size_t vi = 0; vi < vcnt; ++vi) {
        float r = 0.0f, g = 0.0f, b = 0.0f;
        if (t.splats.size() >= (vi + 1u) * 4u) {
            for (int L = 0; L < 4; ++L) {
                float w = t.splats[vi * 4u + static_cast<size_t>(L)];
                r += w * kSplatPaletteRgb[L][0];
                g += w * kSplatPaletteRgb[L][1];
                b += w * kSplatPaletteRgb[L][2];
            }
        } else {
            r = kSplatPaletteRgb[0][0];
            g = kSplatPaletteRgb[0][1];
            b = kSplatPaletteRgb[0][2];
        }
        out_der.splat_colors[vi * 3u + 0u] = std::clamp(r, 0.0f, 1.0f);
        out_der.splat_colors[vi * 3u + 1u] = std::clamp(g, 0.0f, 1.0f);
        out_der.splat_colors[vi * 3u + 2u] = std::clamp(b, 0.0f, 1.0f);
    }

    const float dx = t.size[0] / static_cast<float>(cx_cnt);
    const float dy = t.size[1] / static_cast<float>(cy_cnt);

    auto vpos = [&](int ix, int iy, float out_p[3]) {
        out_p[0] = t.origin[0] + static_cast<float>(ix) * dx;
        out_p[1] = t.origin[1] + static_cast<float>(iy) * dy;
        out_p[2] = t.heights[static_cast<size_t>(iy * nx + ix)];
    };

    auto dominant_mat = [&](size_t i0, size_t i1, size_t i2) -> const std::string & {
        if (t.splats.size() < vcnt * 4u) return t.layer_materials[0];
        int best_L = 0;
        float best_w = -1.0f;
        for (int L = 0; L < 4; ++L) {
            float w = t.splats[i0 * 4u + static_cast<size_t>(L)] +
                      t.splats[i1 * 4u + static_cast<size_t>(L)] +
                      t.splats[i2 * 4u + static_cast<size_t>(L)];
            if (w > best_w) { best_w = w; best_L = L; }
        }
        return t.layer_materials[best_L];
    };

    auto accum_tri = [&](int i0, int i1, int i2, const float p0[3], const float p1[3], const float p2[3],
                         float &out_deg, WeTri &out_wt) {
        float ux = p1[0] - p0[0], uy = p1[1] - p0[1], uz = p1[2] - p0[2];
        float vx = p2[0] - p0[0], vy = p2[1] - p0[1], vz = p2[2] - p0[2];
        /* Area-weighted normal (CCW from +Z -> crossz = dx * dy > 0) */
        float cx = uy * vz - uz * vy;
        float cy = uz * vx - ux * vz;
        float cz = ux * vy - uy * vx;

        const int idxs[3] = { i0, i1, i2 };
        for (int k = 0; k < 3; ++k) {
            size_t b = static_cast<size_t>(idxs[k]) * 3u;
            out_der.normals[b + 0u] += cx;
            out_der.normals[b + 1u] += cy;
            out_der.normals[b + 2u] += cz;
        }

        float len = std::sqrt(cx * cx + cy * cy + cz * cz);
        float nx_u = 0.0f, ny_u = 0.0f, nz_u = 1.0f;
        if (len > 1e-6f) { nx_u = cx / len; ny_u = cy / len; nz_u = cz / len; }
        out_deg = std::acos(std::clamp(nz_u, -1.0f, 1.0f)) * kRadToDeg;

        std::memcpy(out_wt.v[0], p0, 12u);
        std::memcpy(out_wt.v[1], p1, 12u);
        std::memcpy(out_wt.v[2], p2, 12u);
        out_wt.n[0] = nx_u; out_wt.n[1] = ny_u; out_wt.n[2] = nz_u;
        for (int c = 0; c < 3; ++c) {
            out_wt.uv[c][0] = out_wt.v[c][0] / 256.0f;
            out_wt.uv[c][1] = out_wt.v[c][1] / 256.0f;
        }
        out_wt.mask = 0x19u;
        out_wt.emit_render = t.visible;
        out_wt.is_terrain = true;
        out_wt.slope_deg = out_deg;
        out_wt.brush_id = t.id;
        out_wt.face_tag = "+z";
        out_wt.material = dominant_mat(static_cast<size_t>(i0), static_cast<size_t>(i1), static_cast<size_t>(i2));
    };

    for (int iy = 0; iy < cy_cnt; ++iy) {
        for (int ix = 0; ix < cx_cnt; ++ix) {
            int i00 = iy * nx + ix;
            int i10 = iy * nx + (ix + 1);
            int i11 = (iy + 1) * nx + (ix + 1);
            int i01 = (iy + 1) * nx + ix;

            float p00[3], p10[3], p11[3], p01[3];
            vpos(ix, iy, p00);
            vpos(ix + 1, iy, p10);
            vpos(ix + 1, iy + 1, p11);
            vpos(ix, iy + 1, p01);

            float deg0 = 0.0f, deg1 = 0.0f;
            WeTri wt0, wt1;
            accum_tri(i00, i10, i11, p00, p10, p11, deg0, wt0);
            accum_tri(i00, i11, i01, p00, p11, p01, deg1, wt1);

            float cell_deg = std::max(deg0, deg1);
            bool steep = (cell_deg > kSteepWalkLimitDeg);
            size_t ci = static_cast<size_t>(iy * cx_cnt + ix);
            out_der.cell_slopes[ci] = cell_deg;
            out_der.cell_steep[ci] = steep ? 1u : 0u;
            if (steep) out_der.steep_count++;

            wt0.terrain_steep = steep;
            wt1.terrain_steep = steep;
            out_der.tris.push_back(std::move(wt0));
            out_der.tris.push_back(std::move(wt1));
        }
    }

    /* Normalize area-weighted per-vertex normals */
    for (size_t vi = 0; vi < vcnt; ++vi) {
        float *n = &out_der.normals[vi * 3u];
        float len = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        if (len > 1e-6f) {
            n[0] /= len; n[1] /= len; n[2] /= len;
        } else {
            n[0] = 0.0f; n[1] = 0.0f; n[2] = 1.0f;
        }
    }
}

} /* namespace df_we */

/* ---------------- Public C API: df_worldedit_sculpt_terrain ---------------- */

extern "C" int df_worldedit_sculpt_terrain(df_core_ctx_t *core_opt,
                                           const char *mod_dir,
                                           const char *room_name,
                                           const df_worldedit_brush_req_t *stroke,
                                           int record_undo,
                                           df_diag_list_t *diags)
{
    (void)core_opt;
    if (!mod_dir || !mod_dir[0] || !room_name || !room_name[0] || !stroke || !stroke->op || !stroke->op[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_SCULPT_BAD_ARGS", "", 0,
                    "df_worldedit_sculpt_terrain requires mod_dir, room_name, and non-null stroke->op.");
        return 0;
    }

    df_we::WeSceneDoc doc;
    if (!df_we::we_load_scene_doc(mod_dir, room_name, doc, diags)) {
        return 0;
    }
    if (doc.terrains.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_SCULPT_NO_TERRAIN", room_name, 0,
                    "Scene has no heightfield terrain patch to sculpt.");
        return 0;
    }

    df_we::WeTerrain *ter = nullptr;
    if (stroke->terrain_id && stroke->terrain_id[0]) {
        for (auto &t : doc.terrains) {
            if (t.id == stroke->terrain_id) { ter = &t; break; }
        }
        if (!ter) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WE_SCULPT_TERRAIN_NOT_FOUND", stroke->terrain_id, 0,
                        "Target terrain_id was not found in .world.json.");
            return 0;
        }
    } else {
        ter = &doc.terrains[0];
    }

    if (ter->locked) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_SCULPT_LOCKED", ter->id.c_str(), 0,
                    "Target terrain patch is locked.");
        return 0;
    }

    std::string op;
    for (const char *p = stroke->op; *p; ++p) {
        op.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(*p))));
    }

    const int nx = ter->cells_x + 1;
    const int ny = ter->cells_y + 1;
    const size_t vcnt = static_cast<size_t>(nx) * static_cast<size_t>(ny);
    if (ter->heights.size() != vcnt || ter->splats.size() != vcnt * 4u) {
        df_we::we_init_terrain_arrays(*ter);
    }

    const float rad = std::max(8.0f, stroke->radius);
    const float dx = ter->size[0] / static_cast<float>(ter->cells_x);
    const float dy = ter->size[1] / static_cast<float>(ter->cells_y);
    const std::vector<float> old_h = ter->heights;

    if (op == "ramp_grade") {
        /* Carve a smooth walkable incline between center_xy (A) and end_xy (B) clamped <= 42 deg! */
        float ax = stroke->center_xy[0], ay = stroke->center_xy[1];
        float bx = stroke->end_xy[0],    by = stroke->end_xy[1];
        float zA = df_we::sample_terrain_bilinear_z(*ter, ax, ay);
        float zB = df_we::sample_terrain_bilinear_z(*ter, bx, by);
        if (std::fabs(zB - zA) < 1e-3f && std::fabs(stroke->target_z - zA) > 1e-3f) {
            zB = stroke->target_z;
        }

        float vx = bx - ax;
        float vy = by - ay;
        float seg_len = std::sqrt(vx * vx + vy * vy);
        if (seg_len < 1e-3f) { vx = 1.0f; vy = 0.0f; seg_len = 1.0f; }
        float dir_x = vx / seg_len;
        float dir_y = vy / seg_len;

        /* Enforce slope <= 42 deg: if |zB - zA| / seg_len exceeds tan(41.2 deg), extend ramp span symmetrically
         * so both cliff landings meet zA and zB continuously with every cell slope strictly <= 42 deg! */
        float dz = zB - zA;
        float min_len = std::fabs(dz) / df_we::kMaxRampTan;
        float eff_len = std::max(seg_len, min_len);
        float mid_x = 0.5f * (ax + bx);
        float mid_y = 0.5f * (ay + by);
        float a_eff_x = mid_x - 0.5f * eff_len * dir_x;
        float a_eff_y = mid_y - 0.5f * eff_len * dir_y;

        /* Ensure transverse roadway deck is wide enough for AI hulls and discrete grid cells */
        float cell_diag = std::sqrt(dx * dx + dy * dy);
        float half_w = std::max(rad, cell_diag * 1.5f);
        float core_w = std::max(0.55f * half_w, cell_diag * 0.85f);
        if (core_w > 0.85f * half_w) core_w = 0.85f * half_w;
        float landing_pad = std::max(cell_diag, 0.35f * half_w);
        float str_blend = (std::fabs(stroke->strength) > 1e-4f)
                        ? std::clamp(std::fabs(stroke->strength), 0.0f, 1.0f)
                        : 1.0f;

        for (int iy = 0; iy < ny; ++iy) {
            float wy = ter->origin[1] + static_cast<float>(iy) * dy;
            for (int ix = 0; ix < nx; ++ix) {
                float wx = ter->origin[0] + static_cast<float>(ix) * dx;
                float rx = wx - a_eff_x;
                float ry = wy - a_eff_y;
                float s_along = rx * dir_x + ry * dir_y;
                float d_perp = std::fabs(-rx * dir_y + ry * dir_x);
                if (d_perp >= half_w) continue;
                if (s_along < -landing_pad || s_along > eff_len + landing_pad) continue;

                float t_ramp = (eff_len > 1e-4f) ? std::clamp(s_along / eff_len, 0.0f, 1.0f) : 0.0f;
                float z_grade = zA + t_ramp * dz;

                float w_lat = 1.0f;
                if (d_perp > core_w) {
                    w_lat = df_we::c1_cosine_falloff(d_perp - core_w, half_w - core_w);
                }
                float w_end = 1.0f;
                if (s_along < 0.0f) {
                    w_end = df_we::c1_cosine_falloff(-s_along, landing_pad);
                } else if (s_along > eff_len) {
                    w_end = df_we::c1_cosine_falloff(s_along - eff_len, landing_pad);
                }
                float alpha = str_blend * w_lat * w_end;
                size_t vi = static_cast<size_t>(iy * nx + ix);
                ter->heights[vi] = old_h[vi] + alpha * (z_grade - old_h[vi]);
            }
        }
    } else if (op == "raise" || op == "lower" || op == "flatten" ||
               op == "smooth" || op == "noise_crags" || op == "paint_layer") {
        const float cx = stroke->center_xy[0];
        const float cy = stroke->center_xy[1];

        for (int iy = 0; iy < ny; ++iy) {
            float wy = ter->origin[1] + static_cast<float>(iy) * dy;
            for (int ix = 0; ix < nx; ++ix) {
                float wx = ter->origin[0] + static_cast<float>(ix) * dx;
                float dist = std::sqrt((wx - cx) * (wx - cx) + (wy - cy) * (wy - cy));
                float fall = df_we::c1_cosine_falloff(dist, rad);
                if (fall <= 1e-6f) continue;

                size_t vi = static_cast<size_t>(iy * nx + ix);
                if (op == "raise") {
                    float amt = (std::fabs(stroke->strength) > 1e-4f) ? std::fabs(stroke->strength) : 32.0f;
                    ter->heights[vi] = old_h[vi] + amt * fall;
                } else if (op == "lower") {
                    float amt = (std::fabs(stroke->strength) > 1e-4f) ? std::fabs(stroke->strength) : 32.0f;
                    ter->heights[vi] = old_h[vi] - amt * fall;
                } else if (op == "flatten") {
                    /* Flat plateau core (0..0.70*R) + smooth C1 cosine shoulder (0.70*R..R) */
                    float flat_core = 0.70f * rad;
                    float flat_fall = (dist <= flat_core)
                                    ? 1.0f
                                    : df_we::c1_cosine_falloff(dist - flat_core, std::max(1.0f, rad - flat_core));
                    float s = (std::fabs(stroke->strength) > 1e-4f)
                            ? std::clamp(std::fabs(stroke->strength), 0.0f, 1.0f)
                            : 1.0f;
                    float alpha = s * flat_fall;
                    ter->heights[vi] = old_h[vi] + alpha * (stroke->target_z - old_h[vi]);
                } else if (op == "smooth") {
                    /* 3x3 Laplacian neighbor relaxation */
                    float sum = 0.0f;
                    int cnt = 0;
                    for (int oy = -1; oy <= 1; ++oy) {
                        int ny_i = iy + oy;
                        if (ny_i < 0 || ny_i >= ny) continue;
                        for (int ox = -1; ox <= 1; ++ox) {
                            int nx_i = ix + ox;
                            if (nx_i < 0 || nx_i >= nx) continue;
                            if (ox == 0 && oy == 0) continue;
                            sum += old_h[static_cast<size_t>(ny_i * nx + nx_i)];
                            cnt++;
                        }
                    }
                    if (cnt > 0) {
                        float avg = sum / static_cast<float>(cnt);
                        float s = (std::fabs(stroke->strength) > 1e-4f)
                                ? std::clamp(std::fabs(stroke->strength), 0.0f, 1.0f)
                                : 0.80f;
                        ter->heights[vi] = old_h[vi] + (s * fall) * (avg - old_h[vi]);
                    }
                } else if (op == "noise_crags") {
                    float amp = (std::fabs(stroke->strength) > 1e-4f) ? stroke->strength : 64.0f;
                    float crag = df_we::ridged_fbm_2d(wx, wy, stroke->seed);
                    ter->heights[vi] = old_h[vi] + amp * fall * crag;
                } else if (op == "paint_layer") {
                    float s = (std::fabs(stroke->strength) > 1e-4f)
                            ? std::clamp(std::fabs(stroke->strength), 0.0f, 1.0f)
                            : 1.0f;
                    df_we::blend_splat_at_vertex(*ter, vi, stroke->paint_layer, s * fall);
                }
            }
        }
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_SCULPT_UNKNOWN_OP", stroke->op, 0,
                    "Unsupported terrain brush op (expected raise, lower, flatten, smooth, ramp_grade, noise_crags, or paint_layer).");
        return 0;
    }

    return df_we::we_save_scene_doc(mod_dir, doc, record_undo != 0, "worldedit-sculpt", diags) ? 1 : 0;
}
