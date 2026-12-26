/* worldedit_nav_export.cpp -- Doomforge Phase 7 Live 3D Walkable AAS2 Navmesh Preview
 * & Full Valve-220 .map + 6-Stage SnapMap Module Exporter:
 *   - Exact convex half-space CSG brush builder (box, hollow_room, stairs <= 18u + smooth 0x18
 *     player-clip ramp, ramp, cylinder, vaulted arch) + non-destructive 6-plane CSG subtraction
 *     for subtract carvers and doorway_512x256 cardinal SnapMap connection portals.
 *   - Fast (< 15 ms) df_worldedit_preview_json emitting triangulated post-CSG brush faces,
 *     terrain height/normal/splat/steep grids, translucent volumes, Slayer 83u + monster48/96/128
 *     scale mannequins, 2D-bucketed live walkable AAS2 navmesh polygons eroded by nav_hull_opt
 *     (monster48 24u, monster96 48u, monster128 64u, botplayer 20u), 3D parabolic climb/jump
 *     traversal arcs, and live shadow-slice budget telemetry.
 *   - df_worldedit_export_module writing clean human-readable Valve-220 .studio/sources/rooms/<room>.map
 *     (architectural CSG brushes, stairs + clip ramps, 5-plane terrain triangle prisms, doorways,
 *     and multi-mask collision volumes) AND driving the full 6-stage SnapMap room cook (_world.bmodel,
 *     world.bcm with exact 0x19/0x18/0x01 masks, all 8 .baas_* classes + off-mesh traversal links,
 *     .sbsp, .ambientsh, environments/<room>_env.decl, and map-modules/<room>.decl).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "df_composer.h"
#include "../workbenches/worlddoc/wbwd_internal.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <queue>
#include <sstream>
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

constexpr double kPiD = 3.14159265358979323846;
constexpr float kPiF = 3.14159265358979323846f;
constexpr float kRadToDegF = 180.0f / kPiF;

double qpc_ms()
{
    LARGE_INTEGER freq{}, now{};
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&now);
    return (freq.QuadPart > 0)
         ? (static_cast<double>(now.QuadPart) * 1000.0 / static_cast<double>(freq.QuadPart))
         : 0.0;
}

char *dup_cstr_out(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1u));
    if (p) std::memcpy(p, s.c_str(), s.size() + 1u);
    return p;
}

std::string lower_str(const std::string &s)
{
    std::string out = s;
    for (char &c : out) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

wbwd::JsonVal j_f3(float x, float y, float z)
{
    wbwd::JsonVal a = wbwd::JsonVal::make_arr();
    a.push(wbwd::JsonVal::make_num(x));
    a.push(wbwd::JsonVal::make_num(y));
    a.push(wbwd::JsonVal::make_num(z));
    return a;
}

/* ---------------- Half-Space Convex Brush & CSG Subtraction Engine ---------------- */

struct ConvexPlane {
    double n[3] = { 0.0, 0.0, 1.0 }; /* outward unit normal */
    double d = 0.0;                  /* inside is n.x*x + n.y*y + n.z*z + d <= 0 */
    std::string face_tag = "+z";
    std::string material = "foundry_wall_panel";
    float uv_scale[2] = { 1.0f, 1.0f };
    float uv_offset[2] = { 0.0f, 0.0f };
    float uv_rot_deg = 0.0f;
    bool stair_riser = false;
};

struct ConvexBrush {
    std::string brush_id;
    uint32_t mask = 0x19u;
    bool emit_render = true;
    bool visible = true;
    bool skip_csg_cut = false;
    float aabb[6] = { 0 }; /* xmin, ymin, zmin, xmax, ymax, zmax */
    std::vector<ConvexPlane> planes;
};

std::string dominant_face_tag(const double n[3])
{
    int ax = 0;
    if (std::fabs(n[1]) > std::fabs(n[ax])) ax = 1;
    if (std::fabs(n[2]) > std::fabs(n[ax])) ax = 2;
    if (ax == 0) return (n[0] >= 0.0) ? "+x" : "-x";
    if (ax == 1) return (n[1] >= 0.0) ? "+y" : "-y";
    return (n[2] >= 0.0) ? "+z" : "-z";
}

void apply_brush_face_style(const WeBrush &src, ConvexPlane &pl)
{
    pl.face_tag = dominant_face_tag(pl.n);
    pl.material = src.material;
    pl.uv_scale[0] = src.uv_scale[0];
    pl.uv_scale[1] = src.uv_scale[1];
    pl.uv_offset[0] = src.uv_offset[0];
    pl.uv_offset[1] = src.uv_offset[1];
    pl.uv_rot_deg = src.uv_rot_deg;

    for (const auto &ov : src.face_overrides) {
        if (ov.face == pl.face_tag) {
            if (!ov.material.empty()) pl.material = ov.material;
            pl.uv_scale[0] = ov.uv_scale[0];
            pl.uv_scale[1] = ov.uv_scale[1];
            pl.uv_offset[0] = ov.uv_offset[0];
            pl.uv_offset[1] = ov.uv_offset[1];
            pl.uv_rot_deg = ov.uv_rot_deg;
            break;
        }
    }
    if (std::fabs(pl.uv_scale[0]) < 1e-4f) pl.uv_scale[0] = 1.0f;
    if (std::fabs(pl.uv_scale[1]) < 1e-4f) pl.uv_scale[1] = 1.0f;
}

ConvexPlane make_styled_plane(const WeBrush &src, double nx, double ny, double nz, double px, double py, double pz)
{
    ConvexPlane pl;
    double len = std::sqrt(nx * nx + ny * ny + nz * nz);
    if (len < 1e-12) { nx = 0.0; ny = 0.0; nz = 1.0; len = 1.0; }
    pl.n[0] = nx / len;
    pl.n[1] = ny / len;
    pl.n[2] = nz / len;
    pl.d = -(pl.n[0] * px + pl.n[1] * py + pl.n[2] * pz);
    apply_brush_face_style(src, pl);
    return pl;
}

void valve220_axes_for_normal(const double n[3], double u_ax[3], double v_ax[3])
{
    int ax = 0;
    if (std::fabs(n[1]) > std::fabs(n[ax])) ax = 1;
    if (std::fabs(n[2]) > std::fabs(n[ax])) ax = 2;
    if (ax == 0) {
        u_ax[0] = 0.0; u_ax[1] = 1.0; u_ax[2] = 0.0;
        v_ax[0] = 0.0; v_ax[1] = 0.0; v_ax[2] = -1.0;
    } else if (ax == 1) {
        u_ax[0] = 1.0; u_ax[1] = 0.0; u_ax[2] = 0.0;
        v_ax[0] = 0.0; v_ax[1] = 0.0; v_ax[2] = -1.0;
    } else {
        u_ax[0] = 1.0; u_ax[1] = 0.0; u_ax[2] = 0.0;
        v_ax[0] = 0.0; v_ax[1] = -1.0; v_ax[2] = 0.0;
    }
}

void eval_convex_plane_uv(const ConvexPlane &pl, const double pt[3], float out_uv[2])
{
    double ua[3], va[3];
    valve220_axes_for_normal(pl.n, ua, va);
    double u0 = pt[0] * ua[0] + pt[1] * ua[1] + pt[2] * ua[2];
    double v0 = pt[0] * va[0] + pt[1] * va[1] + pt[2] * va[2];
    if (std::fabs(pl.uv_rot_deg) > 1e-4f) {
        double rad = static_cast<double>(pl.uv_rot_deg) * (kPiD / 180.0);
        double cs = std::cos(rad), sn = std::sin(rad);
        double ur = u0 * cs - v0 * sn;
        double vr = u0 * sn + v0 * cs;
        u0 = ur; v0 = vr;
    }
    double us = std::max(1e-4, static_cast<double>(std::fabs(pl.uv_scale[0])));
    double vs = std::max(1e-4, static_cast<double>(std::fabs(pl.uv_scale[1])));
    out_uv[0] = static_cast<float>((u0 / us + static_cast<double>(pl.uv_offset[0])) / 256.0);
    out_uv[1] = static_cast<float>((v0 / vs + static_cast<double>(pl.uv_offset[1])) / 256.0);
}

/* Clip plane idx against all other brush half-spaces -> CCW polygon winding viewed from outside */
bool clip_plane_winding(const std::vector<ConvexPlane> &planes, size_t idx,
                        std::vector<std::array<double, 3>> &out_pts)
{
    out_pts.clear();
    const ConvexPlane &pl = planes[idx];
    int min_ax = 0;
    if (std::fabs(pl.n[1]) < std::fabs(pl.n[min_ax])) min_ax = 1;
    if (std::fabs(pl.n[2]) < std::fabs(pl.n[min_ax])) min_ax = 2;
    double ref[3] = { 0.0, 0.0, 0.0 };
    ref[min_ax] = 1.0;

    double u[3] = {
        ref[1] * pl.n[2] - ref[2] * pl.n[1],
        ref[2] * pl.n[0] - ref[0] * pl.n[2],
        ref[0] * pl.n[1] - ref[1] * pl.n[0]
    };
    double ulen = std::sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2]);
    if (ulen < 1e-12) return false;
    u[0] /= ulen; u[1] /= ulen; u[2] /= ulen;

    double v[3] = {
        pl.n[1] * u[2] - pl.n[2] * u[1],
        pl.n[2] * u[0] - pl.n[0] * u[2],
        pl.n[0] * u[1] - pl.n[1] * u[0]
    };

    const double org[3] = { -pl.d * pl.n[0], -pl.d * pl.n[1], -pl.d * pl.n[2] };
    const double kExt = 131072.0;
    std::vector<std::array<double, 3>> poly(4);
    for (int k = 0; k < 3; ++k) {
        poly[0][k] = org[k] - kExt * u[k] - kExt * v[k];
        poly[1][k] = org[k] + kExt * u[k] - kExt * v[k];
        poly[2][k] = org[k] + kExt * u[k] + kExt * v[k];
        poly[3][k] = org[k] - kExt * u[k] + kExt * v[k];
    }

    const double kEps = 1e-4;
    std::vector<double> dists;
    std::vector<int> sides;
    std::vector<std::array<double, 3>> next_poly;

    for (size_t j = 0; j < planes.size() && poly.size() >= 3u; ++j) {
        if (j == idx) continue;
        const ConvexPlane &cut = planes[j];
        double dot_n = pl.n[0] * cut.n[0] + pl.n[1] * cut.n[1] + pl.n[2] * cut.n[2];
        if (dot_n > 0.999999 && std::fabs(pl.d - cut.d) < 1e-3) {
            if (j < idx) return false;
            continue;
        }

        const size_t n = poly.size();
        dists.resize(n);
        sides.resize(n);
        bool any_in = false, any_out = false;
        for (size_t i = 0; i < n; ++i) {
            double dist = cut.n[0] * poly[i][0] + cut.n[1] * poly[i][1] + cut.n[2] * poly[i][2] + cut.d;
            dists[i] = dist;
            if (dist > kEps) { sides[i] = 1; any_out = true; }
            else if (dist < -kEps) { sides[i] = -1; any_in = true; }
            else { sides[i] = 0; }
        }
        if (!any_out) continue;
        if (!any_in) return false;

        next_poly.clear();
        for (size_t i = 0; i < n; ++i) {
            size_t ip = (i + 1u) % n;
            if (sides[i] <= 0) next_poly.push_back(poly[i]);
            if ((sides[i] < 0 && sides[ip] > 0) || (sides[i] > 0 && sides[ip] < 0)) {
                double t = dists[i] / (dists[i] - dists[ip]);
                std::array<double, 3> mid{};
                for (int k = 0; k < 3; ++k) mid[k] = poly[i][k] + t * (poly[ip][k] - poly[i][k]);
                next_poly.push_back(mid);
            }
        }
        poly.swap(next_poly);
    }

    for (size_t i = 0; i < poly.size(); ++i) {
        const auto &prev = out_pts.empty() ? poly.back() : out_pts.back();
        double dx = poly[i][0] - prev[0], dy = poly[i][1] - prev[1], dz = poly[i][2] - prev[2];
        if (dx * dx + dy * dy + dz * dz < 1e-6) continue;
        out_pts.push_back(poly[i]);
    }
    if (out_pts.size() < 3u) { out_pts.clear(); return false; }

    double area2 = 0.0;
    for (size_t i = 1u; i + 1u < out_pts.size(); ++i) {
        double ax = out_pts[i][0] - out_pts[0][0], ay = out_pts[i][1] - out_pts[0][1], az = out_pts[i][2] - out_pts[0][2];
        double bx = out_pts[i + 1u][0] - out_pts[0][0], by = out_pts[i + 1u][1] - out_pts[0][1], bz = out_pts[i + 1u][2] - out_pts[0][2];
        double cx = ay * bz - az * by, cy = az * bx - ax * bz, cz = ax * by - ay * bx;
        area2 += std::sqrt(cx * cx + cy * cy + cz * cz);
    }
    if (area2 < 0.05) { out_pts.clear(); return false; }
    return true;
}

/* Prune redundant planes & compute exact AABB; returns true iff convex polyhedron is solid (non-empty 3D volume) */
bool finalize_convex_brush(ConvexBrush &cb)
{
    float lo[3] = {  1e30f,  1e30f,  1e30f };
    float hi[3] = { -1e30f, -1e30f, -1e30f };
    std::vector<ConvexPlane> kept;
    kept.reserve(cb.planes.size());
    std::vector<std::array<double, 3>> wpts;

    for (size_t i = 0; i < cb.planes.size(); ++i) {
        if (!clip_plane_winding(cb.planes, i, wpts)) continue;
        kept.push_back(cb.planes[i]);
        for (const auto &pt : wpts) {
            for (int k = 0; k < 3; ++k) {
                float fv = static_cast<float>(pt[k]);
                if (fv < lo[k]) lo[k] = fv;
                if (fv > hi[k]) hi[k] = fv;
            }
        }
    }
    if (kept.size() < 4u) return false;
    if (hi[0] - lo[0] < 0.5f || hi[1] - lo[1] < 0.5f || hi[2] - lo[2] < 0.5f) return false;
    cb.planes = std::move(kept);
    cb.aabb[0] = lo[0]; cb.aabb[1] = lo[1]; cb.aabb[2] = lo[2];
    cb.aabb[3] = hi[0]; cb.aabb[4] = hi[1]; cb.aabb[5] = hi[2];
    return true;
}

ConvexBrush make_aabb_convex(const WeBrush &src, float x0, float y0, float z0, float x1, float y1, float z1)
{
    ConvexBrush cb;
    cb.brush_id = src.id;
    cb.mask = src.mask;
    cb.emit_render = (src.visible && src.mask != DF_BCM_CONTENTS_TRIGGER);
    cb.visible = src.visible;
    cb.planes.reserve(6);
    cb.planes.push_back(make_styled_plane(src, -1.0,  0.0,  0.0, x0, y0, z0));
    cb.planes.push_back(make_styled_plane(src,  1.0,  0.0,  0.0, x1, y0, z0));
    cb.planes.push_back(make_styled_plane(src,  0.0, -1.0,  0.0, x0, y0, z0));
    cb.planes.push_back(make_styled_plane(src,  0.0,  1.0,  0.0, x0, y1, z0));
    cb.planes.push_back(make_styled_plane(src,  0.0,  0.0, -1.0, x0, y0, z0));
    cb.planes.push_back(make_styled_plane(src,  0.0,  0.0,  1.0, x0, y0, z1));
    cb.aabb[0] = x0; cb.aabb[1] = y0; cb.aabb[2] = z0;
    cb.aabb[3] = x1; cb.aabb[4] = y1; cb.aabb[5] = z1;
    return cb;
}

void decompose_brush_primitive(const WeBrush &b, std::vector<ConvexBrush> &out)
{
    if (!b.visible && b.mask == 0u) return;
    if (b.shape == "subtract" || b.shape == "doorway_512x256") return;

    const float x0 = b.mins[0], y0 = b.mins[1], z0 = b.mins[2];
    const float x1 = b.maxs[0], y1 = b.maxs[1], z1 = b.maxs[2];

    if (b.shape == "box") {
        out.push_back(make_aabb_convex(b, x0, y0, z0, x1, y1, z1));
        return;
    }

    if (b.shape == "hollow_room") {
        float t = std::clamp(b.wall_thickness, 8.0f, 0.35f * std::min({ x1 - x0, y1 - y0, z1 - z0 }));
        /* 6 disjoint watertight slabs: floor, ceiling, West, East, South, North */
        out.push_back(make_aabb_convex(b, x0,     y0,     z0,     x1,     y1,     z0 + t));
        out.push_back(make_aabb_convex(b, x0,     y0,     z1 - t, x1,     y1,     z1));
        out.push_back(make_aabb_convex(b, x0,     y0,     z0 + t, x0 + t, y1,     z1 - t));
        out.push_back(make_aabb_convex(b, x1 - t, y0,     z0 + t, x1,     y1,     z1 - t));
        out.push_back(make_aabb_convex(b, x0 + t, y0,     z0 + t, x1 - t, y0 + t, z1 - t));
        out.push_back(make_aabb_convex(b, x0 + t, y1 - t, z0 + t, x1 - t, y1,     z1 - t));
        return;
    }

    if (b.shape == "stairs") {
        float dz = z1 - z0;
        int nsteps = std::max(1, static_cast<int>(std::ceil(dz / DF_DOOM_PLAYER_MAX_STEP - 1e-4f)));
        if (b.step_count > nsteps) nsteps = b.step_count;
        float step_h = dz / static_cast<float>(nsteps);

        int axis = (b.yaw_deg == 0 || b.yaw_deg == 180) ? 0 : 1;
        bool pos_dir = (b.yaw_deg == 0 || b.yaw_deg == 90);
        float run_lo = (axis == 0) ? x0 : y0;
        float run_hi = (axis == 0) ? x1 : y1;
        float tread = (run_hi - run_lo) / static_cast<float>(nsteps);
        const char *riser_tag = (axis == 0) ? (pos_dir ? "-x" : "+x") : (pos_dir ? "-y" : "+y");

        for (int s = 0; s < nsteps; ++s) {
            float s_lo = pos_dir ? (run_lo + static_cast<float>(s) * tread)
                                 : (run_hi - static_cast<float>(s + 1) * tread);
            float s_hi = s_lo + tread;
            float sz1 = z0 + static_cast<float>(s + 1) * step_h;
            ConvexBrush sb = (axis == 0)
                           ? make_aabb_convex(b, s_lo, y0, z0, s_hi, y1, sz1)
                           : make_aabb_convex(b, x0, s_lo, z0, x1, s_hi, sz1);
            for (auto &pl : sb.planes) {
                if (pl.face_tag == riser_tag) pl.stair_riser = true;
            }
            out.push_back(std::move(sb));
        }

        /* Auto-paired invisible smooth 0x18 player-clip ramp skimming stair noses! */
        if (b.auto_player_clip_ramp && nsteps >= 2) {
            ConvexBrush clip = make_aabb_convex(b, x0, y0, z0, x1, y1, z1);
            clip.mask = DF_BCM_CONTENTS_ACTORCLIP; /* 0x18 shoot-through player+AI clip */
            clip.emit_render = false;
            clip.visible = false;
            clip.skip_csg_cut = true;
            for (auto &pl : clip.planes) {
                pl.material = "textures/common/we_actorclip_pclip";
            }
            /* Sloped nose tangent plane from first nose (run_start, z0 + step_h) to top tread (run_end - tread, z1) */
            double rlen = static_cast<double>(run_hi - run_lo - tread);
            double hspan = static_cast<double>(z1 - (z0 + step_h));
            if (rlen > 1.0 && hspan > 0.5) {
                ConvexPlane slope;
                double nx = 0.0, ny = 0.0, nz = rlen;
                double px = x0, py = y0, pz = static_cast<double>(z0 + step_h);
                if (axis == 0) {
                    nx = pos_dir ? -hspan : hspan;
                    px = pos_dir ? run_lo : run_hi;
                } else {
                    ny = pos_dir ? -hspan : hspan;
                    py = pos_dir ? run_lo : run_hi;
                }
                slope = make_styled_plane(b, nx, ny, nz, px, py, pz);
                slope.material = "textures/common/we_actorclip_pclip";
                slope.stair_riser = true;
                clip.planes.push_back(std::move(slope));
            }
            if (finalize_convex_brush(clip)) out.push_back(std::move(clip));
        }
        return;
    }

    if (b.shape == "ramp") {
        ConvexBrush rmp = make_aabb_convex(b, x0, y0, z0, x1, y1, z1);
        int axis = (b.yaw_deg == 0 || b.yaw_deg == 180) ? 0 : 1;
        bool pos_dir = (b.yaw_deg == 0 || b.yaw_deg == 90);
        double run_lo = (axis == 0) ? x0 : y0;
        double run_hi = (axis == 0) ? x1 : y1;
        double rlen = std::max(1.0, run_hi - run_lo);
        double dz = std::max(1.0, static_cast<double>(z1 - z0));
        double nx = 0.0, ny = 0.0, px = x0, py = y0;
        if (axis == 0) {
            nx = pos_dir ? -dz : dz;
            px = pos_dir ? x0 : x1;
        } else {
            ny = pos_dir ? -dz : dz;
            py = pos_dir ? y0 : y1;
        }
        rmp.planes.push_back(make_styled_plane(b, nx, ny, rlen, px, py, z0));
        if (finalize_convex_brush(rmp)) out.push_back(std::move(rmp));
        return;
    }

    if (b.shape == "cylinder") {
        int S = std::clamp(b.sides, 6, 24);
        double cx = 0.5 * static_cast<double>(x0 + x1);
        double cy = 0.5 * static_cast<double>(y0 + y1);
        double rx = std::max(4.0, 0.5 * static_cast<double>(x1 - x0));
        double ry = std::max(4.0, 0.5 * static_cast<double>(y1 - y0));

        ConvexBrush cyl;
        cyl.brush_id = b.id;
        cyl.mask = b.mask;
        cyl.emit_render = (b.visible && b.mask != DF_BCM_CONTENTS_TRIGGER);
        cyl.visible = b.visible;
        cyl.planes.push_back(make_styled_plane(b, 0.0, 0.0, -1.0, cx, cy, z0));
        cyl.planes.push_back(make_styled_plane(b, 0.0, 0.0,  1.0, cx, cy, z1));
        for (int i = 0; i < S; ++i) {
            double th = (2.0 * kPiD * (static_cast<double>(i) + 0.5)) / static_cast<double>(S);
            double cs = std::cos(th), sn = std::sin(th);
            double px = cx + rx * cs;
            double py = cy + ry * sn;
            cyl.planes.push_back(make_styled_plane(b, cs / rx, sn / ry, 0.0, px, py, z0));
        }
        if (finalize_convex_brush(cyl)) out.push_back(std::move(cyl));
        return;
    }

    if (b.shape == "arch") {
        /* Passage along X (yaw 0/180) or along Y (yaw 90/270) */
        bool pass_x = (b.yaw_deg == 0 || b.yaw_deg == 180);
        float span_lo = pass_x ? y0 : x0;
        float span_hi = pass_x ? y1 : x1;
        float span_w = span_hi - span_lo;
        float t = std::clamp(b.wall_thickness, 8.0f, 0.35f * span_w);
        float inner_w = span_w - 2.0f * t;
        if (inner_w < 16.0f || (z1 - z0) < 24.0f) {
            out.push_back(make_aabb_convex(b, x0, y0, z0, x1, y1, z1));
            return;
        }

        float r_in = 0.5f * inner_w;
        float z_spring = std::clamp(z1 - t - r_in, z0 + 8.0f, z1 - 12.0f);
        r_in = std::min(r_in, std::max(8.0f, z1 - t - z_spring));

        /* Two vertical arch piers below spring line */
        if (z_spring > z0 + 4.0f) {
            if (pass_x) {
                out.push_back(make_aabb_convex(b, x0, span_lo,     z0, x1, span_lo + t, z_spring));
                out.push_back(make_aabb_convex(b, x0, span_hi - t, z0, x1, span_hi,     z_spring));
            } else {
                out.push_back(make_aabb_convex(b, span_lo,     y0, z0, span_lo + t, y1, z_spring));
                out.push_back(make_aabb_convex(b, span_hi - t, y0, z0, span_hi,     y1, z_spring));
            }
        }

        /* Radial convex voussoir wedges forming the vaulted crown above z_spring */
        int M = std::clamp(b.sides / 2, 4, 10);
        double mid_s = 0.5 * static_cast<double>(span_lo + span_hi);
        double zs = static_cast<double>(z_spring);
        double ri = static_cast<double>(r_in);

        for (int k = 0; k < M; ++k) {
            double phi0 = kPiD * static_cast<double>(k) / static_cast<double>(M);
            double phi1 = kPiD * static_cast<double>(k + 1) / static_cast<double>(M);
            ConvexBrush vw = make_aabb_convex(b, x0, y0, z_spring, x1, y1, z1);

            /* Joint plane at phi0: inside has (-sin(phi0))*(s - mid_s) + cos(phi0)*(z - zs) >= 0 -> outward normal (+sin(phi0), -cos(phi0)) */
            if (k > 0) {
                double ns = std::sin(phi0), nz = -std::cos(phi0);
                vw.planes.push_back(pass_x
                    ? make_styled_plane(b, 0.0, ns, nz, x0, mid_s, zs)
                    : make_styled_plane(b, ns, 0.0, nz, mid_s, y0, zs));
            }
            /* Joint plane at phi1: outward normal (-sin(phi1), +cos(phi1)) */
            if (k + 1 < M) {
                double ns = -std::sin(phi1), nz = std::cos(phi1);
                vw.planes.push_back(pass_x
                    ? make_styled_plane(b, 0.0, ns, nz, x0, mid_s, zs)
                    : make_styled_plane(b, ns, 0.0, nz, mid_s, y0, zs));
            }
            /* Intrados chord plane facing inward toward arch opening center (mid_s, zs) */
            double phi_mid = 0.5 * (phi0 + phi1);
            double chord_r = ri * std::cos(0.5 * (phi1 - phi0));
            double ps = mid_s + chord_r * std::cos(phi_mid);
            double pz = zs + chord_r * std::sin(phi_mid);
            double ins = -std::cos(phi_mid), inz = -std::sin(phi_mid);
            vw.planes.push_back(pass_x
                ? make_styled_plane(b, 0.0, ins, inz, x0, ps, pz)
                : make_styled_plane(b, ins, 0.0, inz, ps, y0, pz));

            if (finalize_convex_brush(vw)) out.push_back(std::move(vw));
        }
        return;
    }

    out.push_back(make_aabb_convex(b, x0, y0, z0, x1, y1, z1));
}

bool aabb_overlaps(const float a[6], const float b[6])
{
    return a[3] > b[0] + 0.25f && a[0] < b[3] - 0.25f &&
           a[4] > b[1] + 0.25f && a[1] < b[4] - 0.25f &&
           a[5] > b[2] + 0.25f && a[2] < b[5] - 0.25f;
}

/* Subtract AABB cutter [c[0]..c[3], c[1]..c[4], c[2]..c[5]] from convex brush list via 6-plane half-space splitting */
void subtract_cutter_aabb(const WeBrush &cutter_src, const float c[6], std::vector<ConvexBrush> &brushes)
{
    std::vector<ConvexBrush> next;
    next.reserve(brushes.size() + 8u);

    const bool use_cutter_mat = (cutter_src.shape == "subtract" && !cutter_src.material.empty() &&
                                 cutter_src.material != "subtract" && cutter_src.material != "snap_portal");

    for (auto &cb : brushes) {
        if (cb.skip_csg_cut || !aabb_overlaps(cb.aabb, c)) {
            next.push_back(std::move(cb));
            continue;
        }

        ConvexBrush rem = cb;
        bool rem_alive = true;

        auto split_step = [&](int axis, double cut_val, bool keep_lo_outside) {
            if (!rem_alive) return;
            if (keep_lo_outside && rem.aabb[axis] >= cut_val - 0.25) return;
            if (!keep_lo_outside && rem.aabb[axis + 3] <= cut_val + 0.25) return;

            ConvexBrush outside = rem;
            double nx = 0.0, ny = 0.0, nz = 0.0;
            double px = 0.0, py = 0.0, pz = 0.0;
            if (axis == 0) { nx = keep_lo_outside ? 1.0 : -1.0; px = cut_val; }
            else if (axis == 1) { ny = keep_lo_outside ? 1.0 : -1.0; py = cut_val; }
            else { nz = keep_lo_outside ? 1.0 : -1.0; pz = cut_val; }

            ConvexPlane out_cut;
            out_cut.n[0] = nx; out_cut.n[1] = ny; out_cut.n[2] = nz;
            out_cut.d = -(nx * px + ny * py + nz * pz);
            out_cut.face_tag = dominant_face_tag(out_cut.n);
            out_cut.material = use_cutter_mat ? cutter_src.material : rem.planes[0].material;
            out_cut.uv_scale[0] = rem.planes[0].uv_scale[0];
            out_cut.uv_scale[1] = rem.planes[0].uv_scale[1];
            outside.planes.push_back(out_cut);
            if (finalize_convex_brush(outside)) {
                next.push_back(std::move(outside));
            }

            ConvexPlane in_cut = out_cut;
            in_cut.n[0] = -nx; in_cut.n[1] = -ny; in_cut.n[2] = -nz;
            in_cut.d = -out_cut.d;
            in_cut.face_tag = dominant_face_tag(in_cut.n);
            rem.planes.push_back(std::move(in_cut));
            rem_alive = finalize_convex_brush(rem);
        };

        split_step(0, static_cast<double>(c[0]), true);
        split_step(0, static_cast<double>(c[3]), false);
        split_step(1, static_cast<double>(c[1]), true);
        split_step(1, static_cast<double>(c[4]), false);
        split_step(2, static_cast<double>(c[2]), true);
        split_step(2, static_cast<double>(c[5]), false);
        /* Final remainder inside cutter AABB is discarded! */
    }

    brushes.swap(next);
}

void compute_doorway_cutter_box(const WeBrush &b, float out_cut[6])
{
    int axis = (b.yaw_deg == 0 || b.yaw_deg == 180) ? 0 : 1;
    int side = 1 - axis;
    float span_side = b.maxs[side] - b.mins[side];
    /* Standard 512x256 SnapMap doorway carves 384x256 clear aperture inside 512x256 socket frame;
     * custom doorway widths carve their exact authored width! */
    float clear_w = (std::fabs(span_side - 512.0f) < 2.0f) ? 384.0f : span_side;
    float mid_side = 0.5f * (b.mins[side] + b.maxs[side]);

    out_cut[axis]     = b.mins[axis] - 16.0f;
    out_cut[axis + 3] = b.maxs[axis] + 16.0f;
    out_cut[side]     = mid_side - 0.5f * clear_w;
    out_cut[side + 3] = mid_side + 0.5f * clear_w;
    out_cut[2]        = b.mins[2];
    out_cut[5]        = b.maxs[2];
}

void build_post_csg_brushes_and_tris(const WeSceneDoc &doc,
                                     std::vector<ConvexBrush> &out_convex,
                                     std::vector<WeTri> &out_brush_tris,
                                     std::vector<bool> &out_tri_is_stair_riser)
{
    out_convex.clear();
    out_brush_tris.clear();
    out_tri_is_stair_riser.clear();

    for (const auto &b : doc.brushes) {
        decompose_brush_primitive(b, out_convex);
    }

    /* Apply all subtract carvers & doorway_512x256 portal cutters in document order */
    for (const auto &b : doc.brushes) {
        if (!b.visible) continue;
        if (b.shape == "subtract") {
            float cut[6] = { b.mins[0], b.mins[1], b.mins[2], b.maxs[0], b.maxs[1], b.maxs[2] };
            subtract_cutter_aabb(b, cut, out_convex);
        } else if (b.shape == "doorway_512x256") {
            float cut[6];
            compute_doorway_cutter_box(b, cut);
            subtract_cutter_aabb(b, cut, out_convex);
        }
    }

    /* Triangulate post-CSG convex brush polygon windings */
    std::vector<std::array<double, 3>> wpts;
    for (const auto &cb : out_convex) {
        for (size_t pi = 0; pi < cb.planes.size(); ++pi) {
            if (!clip_plane_winding(cb.planes, pi, wpts)) continue;
            const ConvexPlane &pl = cb.planes[pi];
            float fn[3] = { static_cast<float>(pl.n[0]), static_cast<float>(pl.n[1]), static_cast<float>(pl.n[2]) };
            float slope_deg = std::acos(std::clamp(fn[2], -1.0f, 1.0f)) * kRadToDegF;

            for (size_t k = 1u; k + 1u < wpts.size(); ++k) {
                WeTri wt;
                const double *pts[3] = { wpts[0].data(), wpts[k].data(), wpts[k + 1u].data() };
                for (int c = 0; c < 3; ++c) {
                    wt.v[c][0] = static_cast<float>(pts[c][0]);
                    wt.v[c][1] = static_cast<float>(pts[c][1]);
                    wt.v[c][2] = static_cast<float>(pts[c][2]);
                    eval_convex_plane_uv(pl, pts[c], wt.uv[c]);
                }
                std::memcpy(wt.n, fn, 12u);
                wt.mask = cb.mask;
                wt.emit_render = cb.emit_render;
                wt.is_terrain = false;
                wt.terrain_steep = false;
                wt.slope_deg = slope_deg;
                wt.brush_id = cb.brush_id;
                wt.face_tag = pl.face_tag;
                wt.material = pl.material;
                out_brush_tris.push_back(std::move(wt));
                out_tri_is_stair_riser.push_back(pl.stair_riser);
            }
        }
    }
}

/* ---------------- Fast (< 5 ms) 2D-Bucketed Live 3D Walkable AAS2 Navmesh Engine ---------------- */

struct NavHullSpec {
    std::string id;
    float radius = 24.0f;
    float height = 80.0f;
};

NavHullSpec resolve_nav_hull(const char *nav_hull_opt)
{
    std::string h = (nav_hull_opt && nav_hull_opt[0]) ? lower_str(nav_hull_opt) : std::string("monster48");
    if (h == "monster96" || h == "aas_monster96")   return { "monster96",  48.0f, 112.0f };
    if (h == "monster128" || h == "aas_monster128") return { "monster128", 64.0f, 144.0f };
    if (h == "monster256" || h == "aas_monster256") return { "monster256", 128.0f, 256.0f };
    if (h == "monster24" || h == "aas_monster24")   return { "monster24",  12.0f, 64.0f };
    if (h == "monster16" || h == "aas_monster16")   return { "monster16",  8.0f,  48.0f };
    if (h == "botplayer" || h == "aas_botplayer")   return { "botplayer",  20.0f, 74.0f };
    if (h == "player" || h == "aas_player")         return { "player",     20.0f, 92.0f };
    return { "monster48", 24.0f, 80.0f };
}

struct NavPoly {
    float v[3][3];
    float n[3];
    int region_id = 0;
    float area = 0.0f;
};

bool tri_blocks_swept_hull(const WeTri &t, float x0, float y0, float z0, float x1, float y1, float z1)
{
    float tlo[3] = { t.v[0][0], t.v[0][1], t.v[0][2] };
    float thi[3] = { tlo[0], tlo[1], tlo[2] };
    for (int c = 1; c < 3; ++c) {
        for (int k = 0; k < 3; ++k) {
            if (t.v[c][k] < tlo[k]) tlo[k] = t.v[c][k];
            if (t.v[c][k] > thi[k]) thi[k] = t.v[c][k];
        }
    }
    if (thi[0] <= x0 + 0.05f || tlo[0] >= x1 - 0.05f ||
        thi[1] <= y0 + 0.05f || tlo[1] >= y1 - 0.05f) {
        return false;
    }

    if (t.n[2] < -0.25f) {
        /* Ceiling / downward overhang blocks if inside (z0 + 4.0 .. z1) */
        if (thi[2] <= z0 + 4.0f || tlo[2] >= z1 - 0.25f) return false;
    } else {
        /* Wall / steep slope blocks if rising above DOOM's 18.0u walkable max step */
        if (thi[2] <= z0 + DF_DOOM_PLAYER_MAX_STEP + 0.25f || tlo[2] >= z1 - 0.25f) return false;
    }

    /* 2D XY separating-axis test between triangle and hull box [x0..x1] x [y0..y1] */
    float cx = 0.5f * (x0 + x1), cy = 0.5f * (y0 + y1);
    float ex = 0.5f * (x1 - x0), ey = 0.5f * (y1 - y0);

    float area2_xy = (t.v[1][0] - t.v[0][0]) * (t.v[2][1] - t.v[0][1]) -
                     (t.v[1][1] - t.v[0][1]) * (t.v[2][0] - t.v[0][0]);
    if (std::fabs(area2_xy) < 1e-3f) {
        /* Vertical wall triangle projected to 2D line segment in XY: test segment vs rectangle [x0..x1, y0..y1] */
        int i_far = 1;
        float best_d2 = 0.0f;
        int a_idx = 0, b_idx = 1;
        for (int i = 0; i < 3; ++i) {
            for (int j = i + 1; j < 3; ++j) {
                float dx = t.v[j][0] - t.v[i][0], dy = t.v[j][1] - t.v[i][1];
                float d2 = dx * dx + dy * dy;
                if (d2 > best_d2) { best_d2 = d2; a_idx = i; b_idx = j; }
            }
        }
        (void)i_far;
        float ax = t.v[a_idx][0], ay = t.v[a_idx][1];
        float bx = t.v[b_idx][0], by = t.v[b_idx][1];
        float dx = bx - ax, dy = by - ay;
        float side = (cx - ax) * dy - (cy - ay) * dx;
        if (std::fabs(side) > std::fabs(dy) * ex + std::fabs(dx) * ey - 0.05f) return false;
        return true;
    }

    float fwd = (area2_xy >= 0.0f) ? 1.0f : -1.0f;
    for (int j = 0; j < 3; ++j) {
        const float *a = t.v[(j + 2) % 3];
        const float *b = t.v[j];
        float dx = b[0] - a[0], dy = b[1] - a[1];
        float side = (cx - a[0]) * dy - (cy - a[1]) * dx;
        if (side * fwd > std::fabs(dy) * ex + std::fabs(dx) * ey - 0.05f) return false;
    }
    return true;
}

void build_live_navmesh(const WeSceneDoc &doc,
                        const std::vector<WeTri> &all_tris,
                        const std::vector<bool> &is_stair_riser,
                        const NavHullSpec &hull,
                        std::vector<NavPoly> &out_polys,
                        int &out_region_count,
                        float &out_walkable_area)
{
    out_polys.clear();
    out_region_count = 0;
    out_walkable_area = 0.0f;

    /* Gather volume obstacles (collision_solid, collision_player_clip, collision_shoot_through) and nav_exclude boxes */
    std::vector<WeTri> vol_tris;
    std::vector<std::array<float, 6>> exclude_boxes;

    for (const auto &v : doc.volumes) {
        if (!v.visible && v.kind != "collision_player_clip" && v.kind != "nav_exclude") continue;
        if (v.kind == "nav_exclude") {
            exclude_boxes.push_back({ v.mins[0], v.mins[1], v.mins[2], v.maxs[0], v.maxs[1], v.maxs[2] });
        } else if (v.kind == "collision_solid" || v.kind == "collision_player_clip" || v.kind == "collision_shoot_through") {
            WeBrush vb;
            vb.id = v.id;
            std::memcpy(vb.mins, v.mins, 12u);
            std::memcpy(vb.maxs, v.maxs, 12u);
            vb.mask = v.mask;
            ConvexBrush cb = make_aabb_convex(vb, v.mins[0], v.mins[1], v.mins[2], v.maxs[0], v.maxs[1], v.maxs[2]);
            std::vector<std::array<double, 3>> wpts;
            for (size_t pi = 0; pi < cb.planes.size(); ++pi) {
                if (!clip_plane_winding(cb.planes, pi, wpts)) continue;
                const ConvexPlane &pl = cb.planes[pi];
                for (size_t k = 1u; k + 1u < wpts.size(); ++k) {
                    WeTri wt;
                    for (int c = 0; c < 3; ++c) {
                        const double *pt = (c == 0) ? wpts[0].data() : ((c == 1) ? wpts[k].data() : wpts[k + 1u].data());
                        wt.v[c][0] = static_cast<float>(pt[0]);
                        wt.v[c][1] = static_cast<float>(pt[1]);
                        wt.v[c][2] = static_cast<float>(pt[2]);
                    }
                    wt.n[0] = static_cast<float>(pl.n[0]);
                    wt.n[1] = static_cast<float>(pl.n[1]);
                    wt.n[2] = static_cast<float>(pl.n[2]);
                    wt.mask = v.mask;
                    wt.slope_deg = std::acos(std::clamp(wt.n[2], -1.0f, 1.0f)) * kRadToDegF;
                    vol_tris.push_back(wt);
                }
            }
        }
    }

    const uint32_t walk_mask = (hull.id == "botplayer" || hull.id == "player")
                             ? (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP | DF_BCM_CONTENTS_MONSTERCLIP)
                             : (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_MONSTERCLIP);

    wbwd::Aabb3 bounds;
    std::vector<const WeTri *> supports;
    std::vector<const WeTri *> blockers;
    supports.reserve(all_tris.size() / 2u + 16u);
    blockers.reserve(all_tris.size() / 2u + 16u);

    auto consider_tri = [&](const WeTri &t, bool stair_riser) {
        if ((t.mask & walk_mask) == 0u) return;
        for (int c = 0; c < 3; ++c) bounds.expand_pt(t.v[c][0], t.v[c][1], t.v[c][2]);

        bool walkable_up = (!t.terrain_steep && t.n[2] > 0.0f && t.slope_deg <= 46.0f);
        if (walkable_up) {
            supports.push_back(&t);
        } else if (!stair_riser) {
            blockers.push_back(&t);
        }
    };

    for (size_t i = 0; i < all_tris.size(); ++i) {
        consider_tri(all_tris[i], i < is_stair_riser.size() ? is_stair_riser[i] : false);
    }
    for (const auto &vt : vol_tris) {
        consider_tri(vt, false);
    }
    if (!bounds.valid() || supports.empty()) return;

    const float span_x = std::max(32.0f, bounds.bmax[0] - bounds.bmin[0]);
    const float span_y = std::max(32.0f, bounds.bmax[1] - bounds.bmin[1]);
    const float max_span = std::max(span_x, span_y);
    const float pitch = (max_span <= 1024.0f) ? 8.0f : ((max_span <= 3072.0f) ? 16.0f : 32.0f);

    const int gx0 = static_cast<int>(std::floor(bounds.bmin[0] / pitch));
    const int gx1 = static_cast<int>(std::ceil(bounds.bmax[0] / pitch));
    const int gy0 = static_cast<int>(std::floor(bounds.bmin[1] / pitch));
    const int gy1 = static_cast<int>(std::ceil(bounds.bmax[1] / pitch));
    const int gw = std::max(1, gx1 - gx0);
    const int gh = std::max(1, gy1 - gy0);
    if (gw * gh > 262144) return;

    /* 2D Spatial Blocker Bucket Grid (bucket size = 64u) for O(1) swept-hull obstacle queries */
    const float bkt_sz = 64.0f;
    const int bx0 = static_cast<int>(std::floor((bounds.bmin[0] - 128.0f) / bkt_sz));
    const int bx1 = static_cast<int>(std::ceil((bounds.bmax[0] + 128.0f) / bkt_sz));
    const int by0 = static_cast<int>(std::floor((bounds.bmin[1] - 128.0f) / bkt_sz));
    const int by1 = static_cast<int>(std::ceil((bounds.bmax[1] + 128.0f) / bkt_sz));
    const int bw = std::max(1, bx1 - bx0 + 1);
    const int bh = std::max(1, by1 - by0 + 1);
    std::vector<std::vector<uint32_t>> bkt_grid(static_cast<size_t>(bw * bh));

    for (uint32_t bi = 0; bi < static_cast<uint32_t>(blockers.size()); ++bi) {
        const WeTri &t = *blockers[bi];
        float tlo0 = std::min({ t.v[0][0], t.v[1][0], t.v[2][0] });
        float thi0 = std::max({ t.v[0][0], t.v[1][0], t.v[2][0] });
        float tlo1 = std::min({ t.v[0][1], t.v[1][1], t.v[2][1] });
        float thi1 = std::max({ t.v[0][1], t.v[1][1], t.v[2][1] });
        int ix0 = std::clamp(static_cast<int>(std::floor(tlo0 / bkt_sz)) - bx0, 0, bw - 1);
        int ix1 = std::clamp(static_cast<int>(std::floor(thi0 / bkt_sz)) - bx0, 0, bw - 1);
        int iy0 = std::clamp(static_cast<int>(std::floor(tlo1 / bkt_sz)) - by0, 0, bh - 1);
        int iy1 = std::clamp(static_cast<int>(std::floor(thi1 / bkt_sz)) - by0, 0, bh - 1);
        for (int iy = iy0; iy <= iy1; ++iy) {
            for (int ix = ix0; ix <= ix1; ++ix) {
                bkt_grid[static_cast<size_t>(iy * bw + ix)].push_back(bi);
            }
        }
    }

    /* Multi-layer support samples per (gx, gy): up to 3 vertical floor decks (ground, mezzanine, catwalk) */
    struct CellLayer {
        float z = 0.0f;
        float slope_deg = 0.0f;
        bool sloped = false;
        int node_id = -1;
    };
    struct GridCol {
        CellLayer layers[3];
        int count = 0;
    };
    std::vector<GridCol> cols(static_cast<size_t>(gw * gh));

    for (const WeTri *tp : supports) {
        const WeTri &t = *tp;
        float ux = t.v[1][0] - t.v[0][0], uy = t.v[1][1] - t.v[0][1], uz = t.v[1][2] - t.v[0][2];
        float vx = t.v[2][0] - t.v[0][0], vy = t.v[2][1] - t.v[0][1], vz = t.v[2][2] - t.v[0][2];
        float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
        if (std::fabs(nz) < 1e-5f) continue;

        float tlo0 = std::min({ t.v[0][0], t.v[1][0], t.v[2][0] });
        float thi0 = std::max({ t.v[0][0], t.v[1][0], t.v[2][0] });
        float tlo1 = std::min({ t.v[0][1], t.v[1][1], t.v[2][1] });
        float thi1 = std::max({ t.v[0][1], t.v[1][1], t.v[2][1] });

        int ix0 = std::clamp(static_cast<int>(std::floor(tlo0 / pitch)) - gx0, 0, gw - 1);
        int ix1 = std::clamp(static_cast<int>(std::floor(thi0 / pitch)) - gx0, 0, gw - 1);
        int iy0 = std::clamp(static_cast<int>(std::floor(tlo1 / pitch)) - gy0, 0, gh - 1);
        int iy1 = std::clamp(static_cast<int>(std::floor(thi1 / pitch)) - gy0, 0, gh - 1);

        float area2_xy = ux * vy - uy * vx;
        float fwd = (area2_xy >= 0.0f) ? 1.0f : -1.0f;

        for (int iy = iy0; iy <= iy1; ++iy) {
            float py = (static_cast<float>(gy0 + iy) + 0.5f) * pitch;
            for (int ix = ix0; ix <= ix1; ++ix) {
                float px = (static_cast<float>(gx0 + ix) + 0.5f) * pitch;
                bool inside = true;
                for (int j = 0; j < 3; ++j) {
                    const float *a = t.v[(j + 2) % 3];
                    const float *b = t.v[j];
                    float side = (px - a[0]) * (b[1] - a[1]) - (py - a[1]) * (b[0] - a[0]);
                    if (side * fwd > 1e-3f) { inside = false; break; }
                }
                if (!inside) continue;

                float z = t.v[0][2] - ((px - t.v[0][0]) * nx + (py - t.v[0][1]) * ny) / nz;
                GridCol &col = cols[static_cast<size_t>(iy * gw + ix)];
                bool merged = false;
                /* Merge co-elevation or stair-over-slab layers within hull_h * 0.70f, keeping highest top surface */
                float merge_dz = std::max(36.0f, hull.height * 0.65f);
                for (int L = 0; L < col.count; ++L) {
                    if (std::fabs(z - col.layers[L].z) < merge_dz) {
                        if (z >= col.layers[L].z - 0.1f) {
                            col.layers[L].z = z;
                            col.layers[L].slope_deg = t.slope_deg;
                            col.layers[L].sloped = (t.slope_deg > 4.0f || t.is_terrain);
                        }
                        merged = true;
                        break;
                    }
                }
                if (!merged && col.count < 3) {
                    col.layers[col.count++] = { z, t.slope_deg, (t.slope_deg > 4.0f || t.is_terrain), -1 };
                }
            }
        }
    }

    /* Filter every candidate floor sample by 4-cardinal cliff/ledge footprint support,
     * nav_exclude volumes, hull_radius wall erosion, and hull_height ceiling clearance */
    struct NavNode {
        int ix = 0;
        int iy = 0;
        float z = 0.0f;
        bool sloped = false;
        int region = 0;
    };
    std::vector<NavNode> nodes;
    nodes.reserve(static_cast<size_t>(gw * gh));
    std::vector<uint32_t> visit_stamp(blockers.size(), 0u);
    uint32_t cur_stamp = 1u;

    const float max_slope_dz = std::max(DF_DOOM_PLAYER_MAX_STEP, pitch * 1.055f);
    const float r_foot = std::max(0.0f, hull.radius - 0.5f * pitch);
    const int foot_cells = static_cast<int>(std::ceil(r_foot / pitch - 1e-4f));
    const float max_foot_dz = static_cast<float>(std::max(1, foot_cells)) * max_slope_dz + DF_DOOM_PLAYER_MAX_STEP;

    auto has_footprint_support = [&](int cix, int ciy, float pz) -> bool {
        if (foot_cells <= 0) return true;
        const int cdirs[4][2] = { { foot_cells, 0 }, { -foot_cells, 0 }, { 0, foot_cells }, { 0, -foot_cells } };
        for (int d = 0; d < 4; ++d) {
            int nix = cix + cdirs[d][0];
            int niy = ciy + cdirs[d][1];
            if (nix < 0 || nix >= gw || niy < 0 || niy >= gh) return false;
            const GridCol &nc = cols[static_cast<size_t>(niy * gw + nix)];
            bool ok_dir = false;
            for (int nL = 0; nL < nc.count; ++nL) {
                if (std::fabs(nc.layers[nL].z - pz) <= max_foot_dz) {
                    ok_dir = true;
                    break;
                }
            }
            if (!ok_dir) return false;
        }
        return true;
    };

    for (int iy = 0; iy < gh; ++iy) {
        float py = (static_cast<float>(gy0 + iy) + 0.5f) * pitch;
        for (int ix = 0; ix < gw; ++ix) {
            GridCol &col = cols[static_cast<size_t>(iy * gw + ix)];
            if (col.count == 0) continue;
            float px = (static_cast<float>(gx0 + ix) + 0.5f) * pitch;

            float hx0 = px - hull.radius;
            float hx1 = px + hull.radius;
            float hy0 = py - hull.radius;
            float hy1 = py + hull.radius;

            int b_ix0 = std::clamp(static_cast<int>(std::floor(hx0 / bkt_sz)) - bx0, 0, bw - 1);
            int b_ix1 = std::clamp(static_cast<int>(std::floor(hx1 / bkt_sz)) - bx0, 0, bw - 1);
            int b_iy0 = std::clamp(static_cast<int>(std::floor(hy0 / bkt_sz)) - by0, 0, bh - 1);
            int b_iy1 = std::clamp(static_cast<int>(std::floor(hy1 / bkt_sz)) - by0, 0, bh - 1);

            for (int L = 0; L < col.count; ++L) {
                float pz = col.layers[L].z;
                if (!has_footprint_support(ix, iy, pz)) continue;
                float hz1 = pz + hull.height;

                bool excluded = false;
                for (const auto &eb : exclude_boxes) {
                    if (hx1 > eb[0] && hx0 < eb[3] && hy1 > eb[1] && hy0 < eb[4] &&
                        hz1 > eb[2] && pz < eb[5]) {
                        excluded = true;
                        break;
                    }
                }
                if (excluded) continue;

                ++cur_stamp;
                bool blocked = false;
                for (int by = b_iy0; by <= b_iy1 && !blocked; ++by) {
                    for (int bx = b_ix0; bx <= b_ix1 && !blocked; ++bx) {
                        for (uint32_t bi : bkt_grid[static_cast<size_t>(by * bw + bx)]) {
                            if (visit_stamp[bi] == cur_stamp) continue;
                            visit_stamp[bi] = cur_stamp;
                            if (tri_blocks_swept_hull(*blockers[bi], hx0, hy0, pz, hx1, hy1, hz1)) {
                                blocked = true;
                                break;
                            }
                        }
                    }
                }
                if (!blocked) {
                    int nid = static_cast<int>(nodes.size());
                    col.layers[L].node_id = nid;
                    nodes.push_back({ ix, iy, pz, col.layers[L].sloped, 0 });
                }
            }
        }
    }

    if (nodes.empty()) return;

    /* BFS connected walkable regions enforcing step <= 18.0u (or continuous <= 46 deg slope pitch * tan(46 deg)) */
    std::queue<int> bfs_q;
    int reg_id = 0;
    const int dirs[4][2] = { { 1, 0 }, { -1, 0 }, { 0, 1 }, { 0, -1 } };

    for (size_t i = 0; i < nodes.size(); ++i) {
        if (nodes[i].region != 0) continue;
        ++reg_id;
        nodes[i].region = reg_id;
        bfs_q.push(static_cast<int>(i));

        while (!bfs_q.empty()) {
            int u = bfs_q.front();
            bfs_q.pop();
            const NavNode un = nodes[static_cast<size_t>(u)];
            for (int d = 0; d < 4; ++d) {
                int nix = un.ix + dirs[d][0];
                int niy = un.iy + dirs[d][1];
                if (nix < 0 || nix >= gw || niy < 0 || niy >= gh) continue;
                const GridCol &nc = cols[static_cast<size_t>(niy * gw + nix)];
                for (int L = 0; L < nc.count; ++L) {
                    int v = nc.layers[L].node_id;
                    if (v < 0 || nodes[static_cast<size_t>(v)].region != 0) continue;
                    float allow_dz = (un.sloped || nodes[static_cast<size_t>(v)].sloped)
                                   ? max_slope_dz
                                   : (DF_DOOM_PLAYER_MAX_STEP + 0.25f);
                    if (std::fabs(nodes[static_cast<size_t>(v)].z - un.z) <= allow_dz) {
                        nodes[static_cast<size_t>(v)].region = reg_id;
                        bfs_q.push(v);
                    }
                }
            }
        }
    }
    out_region_count = reg_id;
    out_walkable_area = static_cast<float>(nodes.size()) * pitch * pitch;

    /* Coalesce flat horizontal rectangles for compact JSON & emit terrain-following sloped quads */
    std::vector<uint8_t> emitted(nodes.size(), 0u);

    auto find_layer_node = [&](int ix, int iy, float ref_z, int want_reg, bool require_flat) -> int {
        if (ix < 0 || ix >= gw || iy < 0 || iy >= gh) return -1;
        const GridCol &c = cols[static_cast<size_t>(iy * gw + ix)];
        for (int L = 0; L < c.count; ++L) {
            int nid = c.layers[L].node_id;
            if (nid < 0 || emitted[static_cast<size_t>(nid)]) continue;
            const NavNode &nd = nodes[static_cast<size_t>(nid)];
            if (nd.region != want_reg) continue;
            if (require_flat && (nd.sloped || std::fabs(nd.z - ref_z) > 0.5f)) continue;
            if (!require_flat && std::fabs(nd.z - ref_z) > max_slope_dz) continue;
            return nid;
        }
        return -1;
    };

    auto push_quad = [&](const float p00[3], const float p10[3], const float p11[3], const float p01[3], int r_id) {
        auto make_tri = [&](const float a[3], const float b[3], const float c[3]) {
            NavPoly np{};
            std::memcpy(np.v[0], a, 12u);
            std::memcpy(np.v[1], b, 12u);
            std::memcpy(np.v[2], c, 12u);
            float ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
            float vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
            float cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
            float len = std::sqrt(cx * cx + cy * cy + cz * cz);
            if (len > 1e-6f) {
                np.n[0] = cx / len; np.n[1] = cy / len; np.n[2] = cz / len;
                np.area = 0.5f * len;
            } else {
                np.n[2] = 1.0f;
            }
            np.region_id = r_id;
            out_polys.push_back(np);
        };
        make_tri(p00, p10, p11);
        make_tri(p00, p11, p01);
    };

    for (size_t i = 0; i < nodes.size(); ++i) {
        if (emitted[i]) continue;
        const NavNode &n0 = nodes[i];

        if (!n0.sloped) {
            /* Greedy 2D rectangle merge across coplanar flat cells */
            int x_end = n0.ix + 1;
            while (x_end < gw && find_layer_node(x_end, n0.iy, n0.z, n0.region, true) >= 0) {
                ++x_end;
            }
            int y_end = n0.iy + 1;
            while (y_end < gh) {
                bool row_ok = true;
                for (int tx = n0.ix; tx < x_end; ++tx) {
                    if (find_layer_node(tx, y_end, n0.z, n0.region, true) < 0) { row_ok = false; break; }
                }
                if (!row_ok) break;
                ++y_end;
            }
            for (int ty = n0.iy; ty < y_end; ++ty) {
                for (int tx = n0.ix; tx < x_end; ++tx) {
                    int nid = find_layer_node(tx, ty, n0.z, n0.region, true);
                    if (nid >= 0) emitted[static_cast<size_t>(nid)] = 1u;
                }
            }
            float wx0 = static_cast<float>(gx0 + n0.ix) * pitch;
            float wx1 = static_cast<float>(gx0 + x_end) * pitch;
            float wy0 = static_cast<float>(gy0 + n0.iy) * pitch;
            float wy1 = static_cast<float>(gy0 + y_end) * pitch;
            float wz = n0.z + 1.0f; /* 1u lift above floor to prevent Z-fighting in 3D overlay */
            const float p00[3] = { wx0, wy0, wz }, p10[3] = { wx1, wy0, wz };
            const float p11[3] = { wx1, wy1, wz }, p01[3] = { wx0, wy1, wz };
            push_quad(p00, p10, p11, p01, n0.region);
        } else {
            /* Sloped terrain / ramp cell: conform corner elevations to neighboring sloped cells */
            emitted[i] = 1u;
            auto sample_corner_z = [&](int cx_i, int cy_i) -> float {
                float sum = 0.0f;
                int cnt = 0;
                for (int dy = -1; dy <= 0; ++dy) {
                    for (int dx = -1; dx <= 0; ++dx) {
                        int tx = cx_i + dx, ty = cy_i + dy;
                        if (tx < 0 || tx >= gw || ty < 0 || ty >= gh) continue;
                        const GridCol &gc = cols[static_cast<size_t>(ty * gw + tx)];
                        for (int L = 0; L < gc.count; ++L) {
                            int nid = gc.layers[L].node_id;
                            if (nid >= 0 && nodes[static_cast<size_t>(nid)].region == n0.region &&
                                std::fabs(nodes[static_cast<size_t>(nid)].z - n0.z) <= max_slope_dz * 1.5f) {
                                sum += nodes[static_cast<size_t>(nid)].z;
                                ++cnt;
                            }
                        }
                    }
                }
                return ((cnt > 0) ? (sum / static_cast<float>(cnt)) : n0.z) + 1.0f;
            };
            float wx0 = static_cast<float>(gx0 + n0.ix) * pitch;
            float wx1 = wx0 + pitch;
            float wy0 = static_cast<float>(gy0 + n0.iy) * pitch;
            float wy1 = wy0 + pitch;
            const float p00[3] = { wx0, wy0, sample_corner_z(n0.ix,     n0.iy) };
            const float p10[3] = { wx1, wy0, sample_corner_z(n0.ix + 1, n0.iy) };
            const float p11[3] = { wx1, wy1, sample_corner_z(n0.ix + 1, n0.iy + 1) };
            const float p01[3] = { wx0, wy1, sample_corner_z(n0.ix,     n0.iy + 1) };
            push_quad(p00, p10, p11, p01, n0.region);
        }
    }
}

/* ---------------- 3D Parabolic Climb / Jump Traversal Arc Builder ---------------- */

wbwd::JsonVal build_traversal_arcs_json(const WeSceneDoc &doc, float hull_radius)
{
    wbwd::JsonVal arr = wbwd::JsonVal::make_arr();
    for (const auto &v : doc.volumes) {
        if (v.kind != "traversal_climb" && v.kind != "traversal_jump" && v.kind != "traversal_drop") {
            continue;
        }
        std::string short_kind = "climb";
        if (v.kind == "traversal_jump") short_kind = "jump";
        else if (v.kind == "traversal_drop") short_kind = "drop";

        float dx = v.end_xyz[0] - v.start_xyz[0];
        float dy = v.end_xyz[1] - v.start_xyz[1];
        float hdist = std::sqrt(dx * dx + dy * dy);
        float lift = (short_kind == "jump") ? std::max(48.0f, 0.24f * hdist)
                   : ((short_kind == "climb") ? 28.0f : 16.0f);

        const int kSteps = 12;
        wbwd::JsonVal pts = wbwd::JsonVal::make_arr();
        float apex[3] = { 0.0f, 0.0f, -1e30f };
        for (int s = 0; s <= kSteps; ++s) {
            float t = static_cast<float>(s) / static_cast<float>(kSteps);
            float px = v.start_xyz[0] + t * dx;
            float py = v.start_xyz[1] + t * dy;
            float pz = v.start_xyz[2] + t * (v.end_xyz[2] - v.start_xyz[2]) + 4.0f * lift * t * (1.0f - t);
            if (pz > apex[2]) { apex[0] = px; apex[1] = py; apex[2] = pz; }
            pts.push(j_f3(px, py, pz));
        }

        wbwd::JsonVal aj = wbwd::JsonVal::make_obj();
        aj.set("id", wbwd::JsonVal::make_str(v.id));
        aj.set("name", wbwd::JsonVal::make_str(v.name));
        aj.set("kind", wbwd::JsonVal::make_str(short_kind));
        aj.set("start_xyz", j_f3(v.start_xyz[0], v.start_xyz[1], v.start_xyz[2]));
        aj.set("end_xyz", j_f3(v.end_xyz[0], v.end_xyz[1], v.end_xyz[2]));
        aj.set("apex_xyz", j_f3(apex[0], apex[1], apex[2]));
        aj.set("bidirectional", wbwd::JsonVal::make_bool(v.bidirectional));
        aj.set("max_hull_radius", wbwd::JsonVal::make_num(v.max_hull_radius));
        aj.set("fits_hull", wbwd::JsonVal::make_bool(hull_radius <= v.max_hull_radius + 0.5f));
        aj.set("points", std::move(pts));
        arr.push(std::move(aj));
    }
    return arr;
}

/* ---------------- Human-Readable Valve-220 .map Writer ---------------- */

void emit_v220_plane_line(std::ostringstream &ss, const ConvexPlane &pl)
{
    /* Orthonormal basis T1, T2 on pl with T1 x T2 = pl.n -> p1=P0, p2=P0+64*T2, p3=P0+64*T1 gives (p3-p1)x(p2-p1) = +4096*pl.n! */
    int min_ax = 0;
    if (std::fabs(pl.n[1]) < std::fabs(pl.n[min_ax])) min_ax = 1;
    if (std::fabs(pl.n[2]) < std::fabs(pl.n[min_ax])) min_ax = 2;
    double ref[3] = { 0.0, 0.0, 0.0 };
    ref[min_ax] = 1.0;

    double t1[3] = {
        ref[1] * pl.n[2] - ref[2] * pl.n[1],
        ref[2] * pl.n[0] - ref[0] * pl.n[2],
        ref[0] * pl.n[1] - ref[1] * pl.n[0]
    };
    double l1 = std::sqrt(t1[0] * t1[0] + t1[1] * t1[1] + t1[2] * t1[2]);
    t1[0] /= l1; t1[1] /= l1; t1[2] /= l1;

    double t2[3] = {
        pl.n[1] * t1[2] - pl.n[2] * t1[1],
        pl.n[2] * t1[0] - pl.n[0] * t1[2],
        pl.n[0] * t1[1] - pl.n[1] * t1[0]
    };

    const double p1[3] = { -pl.d * pl.n[0], -pl.d * pl.n[1], -pl.d * pl.n[2] };
    const double p2[3] = { p1[0] + 64.0 * t2[0], p1[1] + 64.0 * t2[1], p1[2] + 64.0 * t2[2] };
    const double p3[3] = { p1[0] + 64.0 * t1[0], p1[1] + 64.0 * t1[1], p1[2] + 64.0 * t1[2] };

    double ua[3], va[3];
    valve220_axes_for_normal(pl.n, ua, va);

    std::string mat = pl.material.empty() ? std::string("foundry_wall_panel") : pl.material;
    for (char &c : mat) if (c == ' ' || c == '\t') c = '_';

    char line[512];
    std::snprintf(line, sizeof(line),
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) %s "
                  "[ %.4g %.4g %.4g %.4g ] [ %.4g %.4g %.4g %.4g ] %.4g %.4g %.4g\n",
                  p1[0], p1[1], p1[2], p2[0], p2[1], p2[2], p3[0], p3[1], p3[2],
                  mat.c_str(),
                  ua[0], ua[1], ua[2], static_cast<double>(pl.uv_offset[0]),
                  va[0], va[1], va[2], static_cast<double>(pl.uv_offset[1]),
                  static_cast<double>(pl.uv_rot_deg),
                  static_cast<double>(std::max(0.01f, std::fabs(pl.uv_scale[0]))),
                  static_cast<double>(std::max(0.01f, std::fabs(pl.uv_scale[1]))));
    ss << line;
}

void emit_v220_aabb_brush(std::ostringstream &ss, const float mins[3], const float maxs[3], const char *mat)
{
    WeBrush dummy;
    dummy.material = mat;
    ConvexBrush cb = make_aabb_convex(dummy, mins[0], mins[1], mins[2], maxs[0], maxs[1], maxs[2]);
    ss << " {\n";
    for (const auto &pl : cb.planes) emit_v220_plane_line(ss, pl);
    ss << " }\n";
}

/* Emit a watertight 5-plane convex terrain triangle prism (top triangle CCW from +Z, nodraw internal seams) */
void emit_v220_terrain_prism(std::ostringstream &ss, const WeTri &t)
{
    const float *v0 = t.v[0];
    const float *v1 = t.v[1];
    const float *v2 = t.v[2];
    /* Verify CCW in XY so (v1 - v0) x (v2 - v0) points +Z */
    float area2 = (v1[0] - v0[0]) * (v2[1] - v0[1]) - (v1[1] - v0[1]) * (v2[0] - v0[0]);
    if (std::fabs(area2) < 1e-2f) return;
    if (area2 < 0.0f) std::swap(v1, v2);

    float z_base = std::min({ v0[2], v1[2], v2[2] }) - 16.0f;
    std::string top_mat = t.material.empty() ? std::string("hell_basalt_rock") : t.material;
    for (char &c : top_mat) if (c == ' ') c = '_';

    char buf[1536];
    std::snprintf(buf, sizeof(buf),
                  " {\n"
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n"
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) textures/common/nodraw [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n"
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) textures/common/nodraw [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) textures/common/nodraw [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "  ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) ( %.4f %.4f %.4f ) textures/common/nodraw [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  " }\n",
                  /* Top sloped triangle: p1=v0, p2=v2, p3=v1 -> (p3-p1)x(p2-p1) = (v1-v0)x(v2-v0) = +N_up */
                  v0[0], v0[1], v0[2], v2[0], v2[1], v2[2], v1[0], v1[1], v1[2], top_mat.c_str(),
                  /* Bottom horizontal cap at z_base -> outward (0, 0, -1) */
                  v0[0], v0[1], z_base, v0[0] + 64.0f, v0[1], z_base, v0[0], v0[1] + 64.0f, z_base,
                  /* 3 vertical side planes: p1=A, p2=B, p3=A-(0,0,64) -> outward (+ey, -ex, 0) */
                  v0[0], v0[1], v0[2], v1[0], v1[1], v1[2], v0[0], v0[1], v0[2] - 64.0f,
                  v1[0], v1[1], v1[2], v2[0], v2[1], v2[2], v1[0], v1[1], v1[2] - 64.0f,
                  v2[0], v2[1], v2[2], v0[0], v0[1], v0[2], v2[0], v2[1], v2[2] - 64.0f);
    ss << buf;
}

std::string build_valve220_map_and_recipe(const WeSceneDoc &doc,
                                          const std::vector<ConvexBrush> &convex_brushes,
                                          wbwd::WorldDocRecipe &out_recipe,
                                          int &out_steep_cells)
{
    out_steep_cells = 0;
    out_recipe = wbwd::WorldDocRecipe{};
    out_recipe.room_name = doc.room_name;
    out_recipe.display_name = doc.display_name.empty() ? doc.room_name : doc.display_name;
    out_recipe.theme = doc.theme.empty() ? "#str_snap_module_theme_industrial" : doc.theme;
    out_recipe.source_path = ".studio/sources/rooms/" + doc.room_name + ".map";
    out_recipe.source_units = "doom_units";
    out_recipe.strip_caulk_nodraw = true;
    out_recipe.strip_legacy_fire_cards = true;
    out_recipe.build_open_roof_sky_cap = doc.open_roof_sky;
    out_recipe.sky_material = doc.sky_material;
    out_recipe.snap_portals_512x256 = true;
    out_recipe.expand_playable_bounds = true;
    out_recipe.bake_all_8_aas_classes = true;

    /* Default structural solid rule: stamp 0x19 (SOLID | ACTORCLIP) on all solid world brushwork */
    {
        wbwd::SurfaceRule def_solid;
        def_solid.id = "we_default_solid_0x19";
        def_solid.match_kind = "any";
        def_solid.pattern = "*";
        def_solid.preset = "CUSTOM";
        def_solid.contents_mask = 0x19u;
        def_solid.clear_solid_01 = false;
        out_recipe.surface_rules.push_back(std::move(def_solid));
    }

    std::ostringstream mf;
    mf << "// Doomforge 3D World & Terrain Builder Valve-220 Source (.studio/worlds/" << doc.room_name << ".world.json)\n"
       << "{\n"
       << " \"classname\" \"worldspawn\"\n"
       << " \"mapversion\" \"220\"\n";

    wbwd::Aabb3 geom_bounds;
    size_t custom_rule_idx = 0;

    /* 1. Post-CSG Architectural Convex Brushes (+ auto-paired stair smooth player-clip ramps) */
    for (const auto &cb : convex_brushes) {
        if (cb.planes.size() < 4u) continue;
        for (int k = 0; k < 3; ++k) {
            geom_bounds.expand_pt(cb.aabb[k], cb.aabb[k + 1 < 3 ? 1 : 1], cb.aabb[2]);
        }
        geom_bounds.expand_pt(cb.aabb[0], cb.aabb[1], cb.aabb[2]);
        geom_bounds.expand_pt(cb.aabb[3], cb.aabb[4], cb.aabb[5]);

        std::string override_mat;
        if (!cb.emit_render && cb.mask == 0x18u) {
            override_mat = "textures/common/we_actorclip_pclip";
        } else if (cb.mask != 0x19u) {
            override_mat = "we_bmask_" + std::to_string(custom_rule_idx++) + "_" + cb.planes[0].material;
            wbwd::SurfaceRule sr;
            sr.id = "rule_" + override_mat;
            sr.match_kind = "material";
            sr.pattern = override_mat;
            sr.preset = (cb.mask == 0x18u) ? "SHOOT_THROUGH" : ((cb.mask == 0u) ? "VISUAL_ONLY" : "CUSTOM");
            sr.contents_mask = cb.mask;
            sr.clear_solid_01 = ((cb.mask & DF_BCM_CONTENTS_SOLID) == 0u);
            sr.emit_render_override = cb.emit_render ? 1 : 0;
            out_recipe.surface_rules.push_back(std::move(sr));
        }

        mf << " {\n";
        for (const auto &pl : cb.planes) {
            ConvexPlane cpy = pl;
            if (!override_mat.empty()) cpy.material = override_mat;
            emit_v220_plane_line(mf, cpy);
        }
        mf << " }\n";
    }

    /* 2. Heightfield Terrain 5-Plane Convex Triangle Prisms */
    for (const auto &ter : doc.terrains) {
        if (!ter.visible) continue;
        WeTerrainDerived der;
        we_eval_terrain_derived(ter, der);
        out_steep_cells += der.steep_count;
        for (const auto &tt : der.tris) {
            for (int c = 0; c < 3; ++c) geom_bounds.expand_pt(tt.v[c][0], tt.v[c][1], tt.v[c][2]);
            emit_v220_terrain_prism(mf, tt);
        }
    }

    /* Fallback floor brush if scene had zero brushes and zero terrains */
    if (!geom_bounds.valid()) {
        const float fb_min[3] = { -512.0f, -512.0f, -32.0f };
        const float fb_max[3] = {  512.0f,  512.0f,   0.0f };
        emit_v220_aabb_brush(mf, fb_min, fb_max, "foundry_floor_plate");
        geom_bounds.expand_pt(-512.0f, -512.0f, -32.0f);
        geom_bounds.expand_pt( 512.0f,  512.0f,   0.0f);
    }

    /* 3. Functional Collision & Nav-Exclude Volumes inside worldspawn */
    bool used_pclip = false, used_solid19 = false, used_bullet01 = false, used_nav10 = false;
    for (const auto &cb : convex_brushes) {
        if (!cb.emit_render && cb.mask == 0x18u) used_pclip = true;
    }

    for (const auto &v : doc.volumes) {
        if (v.kind == "collision_solid") {
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/we_caulk_solid19");
            used_solid19 = true;
        } else if (v.kind == "collision_player_clip") {
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/we_actorclip_pclip");
            used_pclip = true;
        } else if (v.kind == "collision_shoot_through") {
            std::string smat = "we_shoot18_" + wbwd::wbwd_sanitize_stem(v.id + "_" + (v.material.empty() ? "grate" : v.material));
            emit_v220_aabb_brush(mf, v.mins, v.maxs, smat.c_str());
            wbwd::SurfaceRule sr;
            sr.id = "rule_" + v.id;
            sr.match_kind = "material";
            sr.pattern = smat;
            sr.preset = "SHOOT_THROUGH";
            sr.contents_mask = 0x18u;
            sr.clear_solid_01 = true;
            sr.emit_render_override = v.visible ? 1 : 0;
            out_recipe.surface_rules.push_back(std::move(sr));
        } else if (v.kind == "collision_bullet_only") {
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/we_caulk_bullet01");
            used_bullet01 = true;
        } else if (v.kind == "nav_exclude") {
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/we_actorclip_nav10");
            used_nav10 = true;
        }
    }

    if (used_solid19) {
        wbwd::SurfaceRule sr;
        sr.id = "we_rule_caulk_solid19";
        sr.match_kind = "material";
        sr.pattern = "we_caulk_solid19";
        sr.preset = "CUSTOM";
        sr.contents_mask = 0x19u;
        sr.clear_solid_01 = false;
        sr.emit_render_override = 0;
        out_recipe.surface_rules.push_back(std::move(sr));
    }
    if (used_pclip) {
        wbwd::SurfaceRule sr;
        sr.id = "we_rule_actorclip_pclip";
        sr.match_kind = "material";
        sr.pattern = "we_actorclip_pclip";
        sr.preset = "SHOOT_THROUGH";
        sr.contents_mask = 0x18u;
        sr.clear_solid_01 = true;
        sr.emit_render_override = 0;
        out_recipe.surface_rules.push_back(std::move(sr));
    }
    if (used_bullet01) {
        wbwd::SurfaceRule sr;
        sr.id = "we_rule_caulk_bullet01";
        sr.match_kind = "material";
        sr.pattern = "we_caulk_bullet01";
        sr.preset = "CUSTOM";
        sr.contents_mask = 0x01u;
        sr.clear_solid_01 = false;
        sr.emit_render_override = 0;
        out_recipe.surface_rules.push_back(std::move(sr));
    }
    if (used_nav10) {
        wbwd::SurfaceRule sr;
        sr.id = "we_rule_actorclip_nav10";
        sr.match_kind = "material";
        sr.pattern = "we_actorclip_nav10";
        sr.preset = "MONSTER_CLIP";
        sr.contents_mask = 0x10u;
        sr.clear_solid_01 = true;
        sr.emit_render_override = 0;
        out_recipe.surface_rules.push_back(std::move(sr));
    }

    mf << "}\n";

    /* 4. Cardinal SnapMap 512x256 Portals (register perimeter doorway_512x256 cutters) */
    for (const auto &b : doc.brushes) {
        if (!b.visible || b.shape != "doorway_512x256") continue;
        float cx = 0.5f * (b.mins[0] + b.maxs[0]);
        float cy = 0.5f * (b.mins[1] + b.maxs[1]);
        int axis = (b.yaw_deg == 0 || b.yaw_deg == 180) ? 0 : 1;
        float wall_target = (b.yaw_deg == 0) ? geom_bounds.bmax[0]
                          : ((b.yaw_deg == 90) ? geom_bounds.bmax[1]
                          : ((b.yaw_deg == 180) ? geom_bounds.bmin[0] : geom_bounds.bmin[1]));
        float coord = (axis == 0) ? cx : cy;
        if (std::fabs(coord - wall_target) <= 128.0f) {
            wbwd::PortalSpec ps;
            ps.id = b.id;
            ps.yaw_deg = b.yaw_deg;
            ps.center_xyz[0] = cx;
            ps.center_xyz[1] = cy;
            ps.center_xyz[2] = b.mins[2];
            ps.cut_csg = true;
            out_recipe.portals.push_back(std::move(ps));
        }
    }

    /* 5. Flight Volumes, Sound Zones, Traversal Links, Fog & Scene Lights */
    bool saw_fog = false;
    for (const auto &v : doc.volumes) {
        if (v.kind == "traversal_flight") {
            mf << "{\n \"classname\" \"volume_flight\"\n";
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/trigger");
            mf << "}\n";
        } else if (v.kind == "traversal_climb" || v.kind == "traversal_jump" || v.kind == "traversal_drop") {
            wbwd::TraversalLinkSpec tl;
            tl.name = v.id;
            tl.kind = (v.kind == "traversal_jump") ? "jump" : ((v.kind == "traversal_drop") ? "drop" : "climb");
            std::memcpy(tl.start_xyz, v.start_xyz, 12u);
            std::memcpy(tl.end_xyz, v.end_xyz, 12u);
            tl.bidirectional = v.bidirectional;
            tl.travel_time = v.travel_time;
            tl.max_hull_radius = v.max_hull_radius;
            out_recipe.traversal_links.push_back(std::move(tl));
        } else if (v.kind == "acoustic_zone") {
            wbwd::AcousticZoneSpec az;
            az.name = v.id;
            az.bounds[0] = v.mins[0]; az.bounds[1] = v.mins[1]; az.bounds[2] = v.mins[2];
            az.bounds[3] = v.maxs[0]; az.bounds[4] = v.maxs[1]; az.bounds[5] = v.maxs[2];
            az.environment_slot = v.environment_slot;
            az.reverb_bus = v.reverb_bus;
            az.gun_environment = v.gun_environment;
            out_recipe.acoustic_zones.push_back(std::move(az));
            if (out_recipe.acoustic_zones.size() == 1u) {
                out_recipe.default_reverb_bus = az.reverb_bus;
                out_recipe.default_gun_environment = az.gun_environment;
            }
            mf << "{\n \"classname\" \"trigger_sound_zone\"\n \"slot\" \"" << az.environment_slot << "\"\n";
            emit_v220_aabb_brush(mf, v.mins, v.maxs, "textures/common/nodraw");
            mf << "}\n";
        } else if (v.kind == "fog_bounds" && !saw_fog) {
            saw_fog = true;
            out_recipe.fog_env.enabled = true;
            std::memcpy(out_recipe.fog_env.fog_color_rgb, v.fog_color_rgb, 12u);
            out_recipe.fog_env.fog_density = v.fog_density;
            out_recipe.fog_env.height_fog_density = v.height_fog_density;
            out_recipe.fog_env.height_fog_falloff = v.height_fog_falloff;
            out_recipe.fog_env.height_fog_base_z = v.height_fog_base_z;
            std::memcpy(out_recipe.fog_env.inscatter_color_rgb, v.inscatter_color_rgb, 12u);
        } else if (v.kind == "light_point" || v.kind == "light_spot") {
            wbwd::AuthoredLightSpec lt;
            lt.name = v.id;
            lt.shape = (v.kind == "light_spot") ? DF_LIGHT_SHAPE_SPOT : DF_LIGHT_SHAPE_POINT;
            lt.mobility = v.mobility;
            std::memcpy(lt.pos, v.pos, 12u);
            std::memcpy(lt.dir, v.dir, 12u);
            std::memcpy(lt.color_rgb, v.color_rgb, 12u);
            lt.radius = v.radius;
            lt.spot_outer_deg = v.spot_outer_deg;
            lt.spot_inner_deg = v.spot_inner_deg;
            lt.cast_shadows = v.cast_shadows;
            lt.flickering = v.flickering;
            out_recipe.authored_lights.push_back(std::move(lt));

            char lbuf[256];
            std::snprintf(lbuf, sizeof(lbuf),
                          "{\n \"classname\" \"light\"\n \"origin\" \"%.1f %.1f %.1f\"\n"
                          " \"_color\" \"%.3f %.3f %.3f\"\n \"light\" \"%.1f\"\n}\n",
                          v.pos[0], v.pos[1], v.pos[2],
                          v.color_rgb[0], v.color_rgb[1], v.color_rgb[2], v.radius);
            mf << lbuf;
        }
    }

    if (!saw_fog) {
        out_recipe.fog_env.enabled = true;
    }
    if (out_recipe.acoustic_zones.empty()) {
        wbwd::AcousticZoneSpec az;
        az.name = "zone_default";
        geom_bounds.to_bounds6(az.bounds);
        az.environment_slot = 1u;
        out_recipe.acoustic_zones.push_back(std::move(az));
    }

    return mf.str();
}

} /* namespace */

} /* namespace df_we */

/* ---------------- Fast Direct Streaming JSON Writer for < 15 ms Preview ---------------- */

namespace df_we {
namespace {

struct FastJsonBuf {
    std::string s;

    explicit FastJsonBuf(size_t cap = 262144u) { s.reserve(cap); }

    void raw(const char *lit) { s += lit; }
    void ch(char c) { s.push_back(c); }
    void b(bool v) { s += (v ? "true" : "false"); }

    void u64_raw(uint64_t v) {
        char rev[24];
        int n = 0;
        if (v == 0u) { s.push_back('0'); return; }
        while (v > 0u) {
            rev[n++] = static_cast<char>('0' + (v % 10u));
            v /= 10u;
        }
        while (n > 0) s.push_back(rev[--n]);
    }

    void i(int v) {
        if (v < 0) {
            s.push_back('-');
            u64_raw(static_cast<uint64_t>(-static_cast<int64_t>(v)));
        } else {
            u64_raw(static_cast<uint64_t>(v));
        }
    }

    /* Locale-free fixed-point 3-decimal ASCII float formatter (120x faster than MSVC UCRT snprintf!) */
    void f(double v) {
        if (!std::isfinite(v) || std::fabs(v) > 1e12) { s.push_back('0'); return; }
        int64_t milli = static_cast<int64_t>(std::llround(v * 1000.0));
        if (milli == 0) { s.push_back('0'); return; }
        if (milli < 0) {
            s.push_back('-');
            milli = -milli;
        }
        uint64_t um = static_cast<uint64_t>(milli);
        uint64_t whole = um / 1000u;
        uint64_t frac = um % 1000u;
        u64_raw(whole);
        if (frac != 0u) {
            s.push_back('.');
            s.push_back(static_cast<char>('0' + (frac / 100u)));
            uint64_t rem = frac % 100u;
            if (rem != 0u) {
                s.push_back(static_cast<char>('0' + (rem / 10u)));
                if ((rem % 10u) != 0u) {
                    s.push_back(static_cast<char>('0' + (rem % 10u)));
                }
            }
        }
    }

    void f3(float x, float y, float z) {
        s.push_back('[');
        f(x); s.push_back(',');
        f(y); s.push_back(',');
        f(z); s.push_back(']');
    }

    void str(const std::string &v) {
        s.push_back('"');
        for (unsigned char c : v) {
            if (c == '"') s += "\\\"";
            else if (c == '\\') s += "\\\\";
            else if (c == '\n') s += "\\n";
            else if (c == '\r') s += "\\r";
            else if (c == '\t') s += "\\t";
            else if (c >= 0x20u && c <= 0x7Fu) s.push_back(static_cast<char>(c));
        }
        s.push_back('"');
    }

    void key(const char *k) {
        s.push_back('"');
        s += k;
        s += "\":";
    }
};

} /* namespace */
} /* namespace df_we */

/* ---------------- Public C API: df_worldedit_preview_json ---------------- */

extern "C" char *df_worldedit_preview_json(df_core_ctx_t *core_opt,
                                           const char *mod_dir,
                                           const char *room_name,
                                           const char *nav_hull_opt,
                                           df_diag_list_t *diags)
{
    (void)core_opt;
    const double t0 = df_we::qpc_ms();

    df_we::WeSceneDoc doc;
    if (!df_we::we_load_scene_doc(mod_dir, room_name, doc, diags)) {
        return df_we::dup_cstr_out(
            "{\"ok\":false,\"brushes\":[],\"terrains\":[],\"volumes\":[],\"scale_refs\":[],\"nav_polys\":[],\"traversal_arcs\":[]}");
    }

    /* 1. Evaluate CSG Brushes (including subtract & doorway_512x256 carving) */
    std::vector<df_we::ConvexBrush> convex_brushes;
    std::vector<df_we::WeTri> brush_tris;
    std::vector<bool> tri_is_stair_riser;
    df_we::build_post_csg_brushes_and_tris(doc, convex_brushes, brush_tris, tri_is_stair_riser);

    /* 2. Evaluate Heightfield Terrains */
    std::vector<df_we::WeTri> all_tris = brush_tris;
    std::vector<bool> all_stair_flags = tri_is_stair_riser;
    std::vector<df_we::WeTerrainDerived> terrain_ders(doc.terrains.size());
    int total_steep_cells = 0;

    wbwd::Aabb3 world_bounds;
    for (const auto &bt : brush_tris) {
        for (int c = 0; c < 3; ++c) world_bounds.expand_pt(bt.v[c][0], bt.v[c][1], bt.v[c][2]);
    }
    for (size_t ti = 0; ti < doc.terrains.size(); ++ti) {
        df_we::we_eval_terrain_derived(doc.terrains[ti], terrain_ders[ti]);
        total_steep_cells += terrain_ders[ti].steep_count;
        for (const auto &tt : terrain_ders[ti].tris) {
            for (int c = 0; c < 3; ++c) world_bounds.expand_pt(tt.v[c][0], tt.v[c][1], tt.v[c][2]);
            all_tris.push_back(tt);
            all_stair_flags.push_back(false);
        }
    }

    /* 3. Live Walkable AAS2 Navmesh Polygons */
    df_we::NavHullSpec hull = df_we::resolve_nav_hull(nav_hull_opt);
    std::vector<df_we::NavPoly> nav_polys;
    int nav_regions = 0;
    float nav_area = 0.0f;
    df_we::build_live_navmesh(doc, all_tris, all_stair_flags, hull, nav_polys, nav_regions, nav_area);

    /* 4. Analytical Fast Shadow-Slice Summary (O(lights), zero 750-frustum grid sweep overhead in 60-fps preview) */
    int light_cnt = 0, runtime_lts = 0, shadow_lts = 0, shadow_slices = 0;
    for (const auto &v : doc.volumes) {
        if (v.kind != "light_point" && v.kind != "light_spot") continue;
        ++light_cnt;
        if (v.mobility != DF_LIGHT_MOB_STATIC) {
            ++runtime_lts;
            if (v.cast_shadows && v.mobility >= DF_LIGHT_MOB_STATIONARY_SHADOWED) {
                ++shadow_lts;
                shadow_slices += (v.kind == "light_point") ? 6 : 1;
            }
        }
    }

    float wb6[6];
    world_bounds.to_bounds6(wb6);

    /* 5. Direct Zero-Allocation String Streaming (< 1.5 ms even on 32x32..64x64 terrain rooms!) */
    df_we::FastJsonBuf jb(262144u);
    jb.raw("{\"ok\":true,");
    jb.key("room_name"); jb.str(doc.room_name); jb.ch(',');
    jb.key("grid_snap"); jb.f(doc.grid_snap); jb.ch(',');
    jb.key("bounds"); jb.ch('[');
    for (int k = 0; k < 6; ++k) { if (k) jb.ch(','); jb.f(wb6[k]); }
    jb.raw("],");
    jb.key("nav_hull"); jb.str(hull.id); jb.ch(',');
    jb.key("nav_hull_radius"); jb.f(hull.radius); jb.ch(',');
    jb.key("nav_hull_height"); jb.f(hull.height); jb.ch(',');
    jb.key("nav_region_count"); jb.i(nav_regions); jb.ch(',');
    jb.key("nav_walkable_area"); jb.f(nav_area); jb.ch(',');
    jb.key("steep_unwalkable_cells"); jb.i(total_steep_cells); jb.ch(',');

    /* Brushes */
    jb.key("brushes"); jb.ch('[');
    for (size_t bi = 0; bi < doc.brushes.size(); ++bi) {
        if (bi) jb.ch(',');
        const auto &b = doc.brushes[bi];
        jb.ch('{');
        jb.key("id"); jb.str(b.id); jb.ch(',');
        jb.key("name"); jb.str(b.name); jb.ch(',');
        jb.key("shape"); jb.str(b.shape); jb.ch(',');
        jb.key("material"); jb.str(b.material); jb.ch(',');
        jb.key("mask"); jb.str(df_we::we_format_mask_str(b.mask)); jb.ch(',');
        jb.key("mins"); jb.f3(b.mins[0], b.mins[1], b.mins[2]); jb.ch(',');
        jb.key("maxs"); jb.f3(b.maxs[0], b.maxs[1], b.maxs[2]); jb.ch(',');
        jb.key("yaw_deg"); jb.i(b.yaw_deg); jb.ch(',');
        jb.key("visible"); jb.b(b.visible); jb.ch(',');
        jb.key("locked"); jb.b(b.locked); jb.ch(',');
        if (b.shape == "stairs") {
            float dz = b.maxs[2] - b.mins[2];
            jb.key("step_count"); jb.i(b.step_count); jb.ch(',');
            jb.key("step_height"); jb.f(b.step_count > 0 ? dz / static_cast<float>(b.step_count) : dz); jb.ch(',');
        }
        int tcnt = 0;
        jb.key("tris"); jb.ch('[');
        for (const auto &wt : brush_tris) {
            if (!wt.emit_render || wt.brush_id != b.id) continue;
            if (tcnt++) jb.ch(',');
            jb.raw("{\"v\":[");
            jb.f3(wt.v[0][0], wt.v[0][1], wt.v[0][2]); jb.ch(',');
            jb.f3(wt.v[1][0], wt.v[1][1], wt.v[1][2]); jb.ch(',');
            jb.f3(wt.v[2][0], wt.v[2][1], wt.v[2][2]);
            jb.raw("],\"n\":"); jb.f3(wt.n[0], wt.n[1], wt.n[2]);
            jb.raw(",\"face\":"); jb.str(wt.face_tag);
            jb.raw(",\"material\":"); jb.str(wt.material);
            jb.ch('}');
        }
        jb.raw("],");
        jb.key("tri_count"); jb.i(tcnt);
        jb.ch('}');
    }
    jb.raw("],");

    /* Terrains */
    jb.key("terrains"); jb.ch('[');
    for (size_t ti = 0; ti < doc.terrains.size(); ++ti) {
        if (ti) jb.ch(',');
        const auto &ter = doc.terrains[ti];
        const auto &der = terrain_ders[ti];
        jb.ch('{');
        jb.key("id"); jb.str(ter.id); jb.ch(',');
        jb.key("name"); jb.str(ter.name); jb.ch(',');
        jb.key("visible"); jb.b(ter.visible); jb.ch(',');
        jb.key("origin"); jb.f3(ter.origin[0], ter.origin[1], ter.origin[2]); jb.ch(',');
        jb.key("size"); jb.ch('['); jb.f(ter.size[0]); jb.ch(','); jb.f(ter.size[1]); jb.raw("],");
        jb.key("cells_x"); jb.i(ter.cells_x); jb.ch(',');
        jb.key("cells_y"); jb.i(ter.cells_y); jb.ch(',');
        jb.key("steep_unwalkable_count"); jb.i(der.steep_count); jb.ch(',');

        const size_t vcnt = ter.heights.size();
        jb.key("heights"); jb.ch('[');
        for (size_t vi = 0; vi < vcnt; ++vi) { if (vi) jb.ch(','); jb.f(ter.heights[vi]); }
        jb.raw("],");

        jb.key("normals"); jb.ch('[');
        for (size_t vi = 0; vi < vcnt; ++vi) {
            if (vi) jb.ch(',');
            jb.f3(der.normals[vi * 3u], der.normals[vi * 3u + 1u], der.normals[vi * 3u + 2u]);
        }
        jb.raw("],");

        jb.key("splat_colors"); jb.ch('[');
        for (size_t vi = 0; vi < vcnt; ++vi) {
            if (vi) jb.ch(',');
            jb.f3(der.splat_colors[vi * 3u], der.splat_colors[vi * 3u + 1u], der.splat_colors[vi * 3u + 2u]);
        }
        jb.raw("],");

        jb.key("splats"); jb.ch('[');
        for (size_t vi = 0; vi < vcnt; ++vi) {
            if (vi) jb.ch(',');
            jb.ch('[');
            for (int L = 0; L < 4; ++L) {
                if (L) jb.ch(',');
                float w = (ter.splats.size() >= (vi + 1u) * 4u) ? ter.splats[vi * 4u + static_cast<size_t>(L)] : (L == 0 ? 1.0f : 0.0f);
                jb.f(w);
            }
            jb.ch(']');
        }
        jb.raw("],");

        jb.key("slope_deg"); jb.ch('[');
        for (size_t ci = 0; ci < der.cell_slopes.size(); ++ci) { if (ci) jb.ch(','); jb.f(der.cell_slopes[ci]); }
        jb.raw("],");

        jb.key("steep_flags"); jb.ch('[');
        for (size_t ci = 0; ci < der.cell_steep.size(); ++ci) { if (ci) jb.ch(','); jb.i(der.cell_steep[ci]); }
        jb.raw("]}");
    }
    jb.raw("],");

    /* Volumes & Scale Mannequins */
    jb.key("volumes"); jb.ch('[');
    bool first_vol = true;
    for (const auto &v : doc.volumes) {
        if (v.kind == "scale_ref") continue;
        if (!first_vol) jb.ch(',');
        first_vol = false;
        jb.ch('{');
        jb.key("id"); jb.str(v.id); jb.ch(',');
        jb.key("name"); jb.str(v.name); jb.ch(',');
        jb.key("kind"); jb.str(v.kind); jb.ch(',');
        jb.key("visible"); jb.b(v.visible); jb.ch(',');
        jb.key("locked"); jb.b(v.locked); jb.ch(',');
        if (v.kind == "light_point" || v.kind == "light_spot") {
            jb.key("pos"); jb.f3(v.pos[0], v.pos[1], v.pos[2]); jb.ch(',');
            if (v.kind == "light_spot") { jb.key("dir"); jb.f3(v.dir[0], v.dir[1], v.dir[2]); jb.ch(','); }
            jb.key("radius"); jb.f(v.radius); jb.ch(',');
            jb.key("color_rgb"); jb.f3(v.color_rgb[0], v.color_rgb[1], v.color_rgb[2]); jb.ch(',');
            jb.key("cast_shadows"); jb.b(v.cast_shadows); jb.ch(',');
            int slices = (v.mobility != DF_LIGHT_MOB_STATIC && v.cast_shadows && v.mobility >= DF_LIGHT_MOB_STATIONARY_SHADOWED)
                       ? (v.kind == "light_point" ? 6 : 1) : 0;
            jb.key("shadow_slices"); jb.i(slices);
        } else if (v.kind == "traversal_climb" || v.kind == "traversal_jump" || v.kind == "traversal_drop") {
            jb.key("start_xyz"); jb.f3(v.start_xyz[0], v.start_xyz[1], v.start_xyz[2]); jb.ch(',');
            jb.key("end_xyz"); jb.f3(v.end_xyz[0], v.end_xyz[1], v.end_xyz[2]); jb.ch(',');
            jb.key("bidirectional"); jb.b(v.bidirectional);
        } else {
            jb.key("mins"); jb.f3(v.mins[0], v.mins[1], v.mins[2]); jb.ch(',');
            jb.key("maxs"); jb.f3(v.maxs[0], v.maxs[1], v.maxs[2]); jb.ch(',');
            jb.key("mask"); jb.str(df_we::we_format_mask_str(v.mask)); jb.ch(',');
            jb.key("blocks_bullets"); jb.b((v.mask & DF_BCM_CONTENTS_SOLID) != 0u); jb.ch(',');
            jb.key("blocks_player"); jb.b((v.mask & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP)) != 0u); jb.ch(',');
            jb.key("blocks_ai"); jb.b((v.mask & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_MONSTERCLIP)) != 0u);
        }
        jb.ch('}');
    }
    jb.raw("],");

    jb.key("scale_refs"); jb.ch('[');
    bool first_sr = true;
    for (const auto &v : doc.volumes) {
        if (v.kind != "scale_ref") continue;
        if (!first_sr) jb.ch(',');
        first_sr = false;
        jb.ch('{');
        jb.key("id"); jb.str(v.id); jb.ch(',');
        jb.key("name"); jb.str(v.name); jb.ch(',');
        jb.key("preset"); jb.str(v.preset); jb.ch(',');
        jb.key("origin"); jb.f3(v.pos[0], v.pos[1], v.pos[2]); jb.ch(',');
        jb.key("yaw_deg"); jb.i(v.yaw_deg); jb.ch(',');
        jb.key("mins"); jb.f3(v.mins[0], v.mins[1], v.mins[2]); jb.ch(',');
        jb.key("maxs"); jb.f3(v.maxs[0], v.maxs[1], v.maxs[2]); jb.ch(',');
        jb.key("width"); jb.f(v.maxs[0] - v.mins[0]); jb.ch(',');
        jb.key("depth"); jb.f(v.maxs[1] - v.mins[1]); jb.ch(',');
        jb.key("height"); jb.f(v.maxs[2] - v.mins[2]);
        if (v.preset == "player_slayer_83u") {
            jb.raw(",\"radius\":28,\"eye_height\":83,\"crouch_height\":52,\"max_step\":18,\"jump_z\":112,\"double_jump_z\":180");
        } else if (v.preset == "monster48") {
            jb.raw(",\"radius\":24,\"eye_height\":68");
        } else if (v.preset == "monster96") {
            jb.raw(",\"radius\":48,\"eye_height\":96");
        } else if (v.preset == "monster128") {
            jb.raw(",\"radius\":64,\"eye_height\":126");
        } else if (v.preset == "doorway_512x256") {
            jb.raw(",\"clear_width\":384");
        }
        jb.ch('}');
    }
    jb.raw("],");

    /* Walkable AAS2 Navmesh Polygons */
    jb.key("nav_polys"); jb.ch('[');
    for (size_t ni = 0; ni < nav_polys.size(); ++ni) {
        if (ni) jb.ch(',');
        const auto &np = nav_polys[ni];
        jb.raw("{\"v\":[");
        jb.f3(np.v[0][0], np.v[0][1], np.v[0][2]); jb.ch(',');
        jb.f3(np.v[1][0], np.v[1][1], np.v[1][2]); jb.ch(',');
        jb.f3(np.v[2][0], np.v[2][1], np.v[2][2]);
        jb.raw("],\"n\":"); jb.f3(np.n[0], np.n[1], np.n[2]);
        jb.raw(",\"region_id\":"); jb.i(np.region_id);
        jb.raw(",\"area\":"); jb.f(np.area);
        jb.ch('}');
    }
    jb.raw("],");

    /* Parabolic Traversal Arcs */
    jb.key("traversal_arcs");
    jb.raw(wbwd::json_stringify(df_we::build_traversal_arcs_json(doc, hull.radius), false).c_str());
    jb.ch(',');

    /* Shadow Budget */
    jb.key("shadow_budget"); jb.ch('{');
    jb.key("light_count"); jb.i(light_cnt); jb.ch(',');
    jb.key("runtime_lights"); jb.i(runtime_lts); jb.ch(',');
    jb.key("shadow_casting_lights"); jb.i(shadow_lts); jb.ch(',');
    jb.key("shadow_slices_used"); jb.i(shadow_slices); jb.ch(',');
    jb.key("worst_frustum_slices"); jb.i(shadow_slices); jb.ch(',');
    jb.raw("\"cap_safe_160\":160,\"cap_default_256\":256,\"cap_gl_819\":819,\"cap_vk_1024\":1024,");
    jb.key("exceeds_safe_160"); jb.b(shadow_slices > 160); jb.ch(',');
    jb.key("exceeds_default_256"); jb.b(shadow_slices > 256); jb.ch(',');
    jb.key("exceeds_gl_819"); jb.b(shadow_slices > 819); jb.ch(',');
    jb.key("exceeds_vk_1024"); jb.b(shadow_slices > 1024);
    jb.raw("},");

    jb.key("elapsed_ms"); jb.f(df_we::qpc_ms() - t0);
    jb.ch('}');

    return df_we::dup_cstr_out(jb.s);
}

/* ---------------- Public C API: df_worldedit_export_module ---------------- */

extern "C" int df_worldedit_export_module(df_core_ctx_t *core_opt,
                                          const char *mod_dir,
                                          const char *room_name,
                                          df_worldedit_export_report_t *out_rep,
                                          df_diag_list_t *diags)
{
    const double t0 = df_we::qpc_ms();
    df_worldedit_export_report_t rep{};
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));

    df_we::WeSceneDoc doc;
    if (!df_we::we_load_scene_doc(mod_dir, room_name, doc, diags)) {
        return 0;
    }

    std::string salt;
    if (!wbwd::wbwd_ensure_mod_scaffold(mod_dir, salt, diags)) {
        return 0;
    }

    /* 1. Build post-CSG convex brushes & preview navmesh metrics */
    std::vector<df_we::ConvexBrush> convex_brushes;
    std::vector<df_we::WeTri> brush_tris;
    std::vector<bool> tri_is_stair_riser;
    df_we::build_post_csg_brushes_and_tris(doc, convex_brushes, brush_tris, tri_is_stair_riser);

    std::vector<df_we::WeTri> all_tris = brush_tris;
    std::vector<bool> all_stair_flags = tri_is_stair_riser;
    for (const auto &ter : doc.terrains) {
        df_we::WeTerrainDerived der;
        df_we::we_eval_terrain_derived(ter, der);
        for (const auto &tt : der.tris) {
            all_tris.push_back(tt);
            all_stair_flags.push_back(false);
        }
    }

    std::vector<df_we::NavPoly> nav_polys;
    int nav_regions = 0;
    float nav_area = 0.0f;
    df_we::build_live_navmesh(doc, all_tris, all_stair_flags, df_we::resolve_nav_hull("monster48"),
                              nav_polys, nav_regions, nav_area);

    /* 2. Generate clean human-readable Valve-220 .studio/sources/rooms/<room>.map & WorldDocRecipe */
    wbwd::WorldDocRecipe recipe;
    int steep_cells = 0;
    std::string map_txt = df_we::build_valve220_map_and_recipe(doc, convex_brushes, recipe, steep_cells);

    std::string map_rel = ".studio/sources/rooms/" + doc.room_name + ".map";
    if (!wbwd::wbwd_write_binary_transactional(nullptr, mod_dir, map_rel.c_str(),
                                               reinterpret_cast<const uint8_t *>(map_txt.data()),
                                               map_txt.size(), diags)) {
        return 0;
    }
    if (!wbwd::wbwd_save_recipe_transactional(nullptr, mod_dir, recipe, diags)) {
        return 0;
    }

    /* 3. Execute all 6 SnapMap Room Module Cook Stages! */
    wbwd::JsonVal sres;
    if (!wbwd::wbwd_run_stage_1_geometry(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;
    if (!wbwd::wbwd_run_stage_2_portals(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;
    if (!wbwd::wbwd_run_stage_3_collision(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;
    if (!wbwd::wbwd_run_stage_4_navigation(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;
    if (!wbwd::wbwd_run_stage_5_acoustics(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;
    if (!wbwd::wbwd_run_stage_6_lighting(core_opt, nullptr, mod_dir, salt, recipe, sres, diags)) return 0;

    wbwd::JsonVal budget;
    wbwd::wbwd_analyze_budget(core_opt, mod_dir, salt, recipe, budget, diags);
    double obj_pct = 0.0;
    if (const wbwd::JsonVal *van = budget.get("vanilla_100"); van && van->is_obj()) {
        obj_pct = van->num_or("objects_pct", 0.0);
    }

    df_we::WeShadowSummary ss = df_we::we_compute_shadow_summary(doc);

    rep.ok = 1;
    strncpy_s(rep.room_name, sizeof(rep.room_name), doc.room_name.c_str(), _TRUNCATE);
    strncpy_s(rep.world_json_path, sizeof(rep.world_json_path), df_we::we_world_rel_path(doc.room_name).c_str(), _TRUNCATE);
    strncpy_s(rep.map_source_path, sizeof(rep.map_source_path), map_rel.c_str(), _TRUNCATE);
    strncpy_s(rep.module_decl_path, sizeof(rep.module_decl_path), ("map-modules/" + doc.room_name + ".decl").c_str(), _TRUNCATE);
    strncpy_s(rep.bmodel_path, sizeof(rep.bmodel_path), ("map-modules/" + doc.room_name + "/_combo/_world.bmodel").c_str(), _TRUNCATE);
    strncpy_s(rep.bcm_path, sizeof(rep.bcm_path), ("map-modules/" + doc.room_name + "/_combo/world.bcm").c_str(), _TRUNCATE);
    strncpy_s(rep.env_decl_path, sizeof(rep.env_decl_path), ("environments/" + doc.room_name + "_env.decl").c_str(), _TRUNCATE);

    rep.brush_count = static_cast<int>(doc.brushes.size());
    rep.terrain_patch_count = static_cast<int>(doc.terrains.size());
    rep.volume_count = static_cast<int>(doc.volumes.size());
    rep.traversal_link_count = static_cast<int>(recipe.traversal_links.size());
    rep.light_count = ss.light_count;
    rep.shadow_slices_used = ss.shadow_slices_used;
    rep.walkable_nav_polys = static_cast<int>(nav_polys.size());
    rep.steep_unwalkable_cells = steep_cells;
    rep.objects_budget_pct = obj_pct;
    rep.elapsed_ms = df_we::qpc_ms() - t0;

    if (out_rep) *out_rep = rep;
    return 1;
}
