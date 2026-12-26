/* ui_viewport.cpp -- Interactive 3D viewport frame provider for the Desktop IDE Shell.
 * Calls df_render_viewport_rgba across all 6 df_view_debug_mode_t passes; when the
 * D3D11 renderer returns a non-blank frame (post Phase 2 merge), streams those exact
 * GPU pixels directly. When df_render_viewport_rgba returns a blank stub frame prior
 * to merge, rasterizes a crisp Z-buffered 3D perspective scene (reading .studio/sources/
 * OBJ meshes or synthesizing an articulated DOOM 2016 showcase asset, ground grid,
 * SnapMap editor selection AABB, socket triads, BCM8 collision hulls, and AAS2 navmesh).
 * Pure 7-bit ASCII.
 */
#include "ui_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace {

struct Vec3 {
    float x, y, z;
};

static inline Vec3 v3(float x, float y, float z) { return {x, y, z}; }
static inline Vec3 v3_add(Vec3 a, Vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static inline Vec3 v3_sub(Vec3 a, Vec3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
static inline Vec3 v3_mul(Vec3 a, float s) { return {a.x * s, a.y * s, a.z * s}; }
static inline float v3_dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static inline Vec3 v3_cross(Vec3 a, Vec3 b) {
    return {
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x
    };
}
static inline Vec3 v3_norm(Vec3 a) {
    float len2 = v3_dot(a, a);
    if (len2 <= 1e-12f) return {0.0f, 0.0f, 1.0f};
    float inv = 1.0f / std::sqrt(len2);
    return {a.x * inv, a.y * inv, a.z * inv};
}

struct Mat4 {
    float m[16]; /* column-major or row-vector transform */
};

static Mat4 mat4_look_at_rh(Vec3 eye, Vec3 target, Vec3 up_hint)
{
    Vec3 f = v3_norm(v3_sub(target, eye));
    Vec3 r = v3_cross(f, up_hint);
    if (v3_dot(r, r) < 1e-6f) {
        r = v3_cross(f, v3(0.0f, 1.0f, 0.0f));
    }
    r = v3_norm(r);
    Vec3 u = v3_cross(r, f);

    Mat4 out = {};
    out.m[0] = r.x;  out.m[1] = r.y;  out.m[2] = r.z;  out.m[3] = -v3_dot(r, eye);
    out.m[4] = u.x;  out.m[5] = u.y;  out.m[6] = u.z;  out.m[7] = -v3_dot(u, eye);
    out.m[8] = -f.x; out.m[9] = -f.y; out.m[10] = -f.z; out.m[11] = v3_dot(f, eye);
    out.m[12] = 0.0f; out.m[13] = 0.0f; out.m[14] = 0.0f; out.m[15] = 1.0f;
    return out;
}

static Mat4 mat4_perspective_rh(float fov_y_deg, float aspect, float zn, float zf)
{
    float rad = fov_y_deg * (3.1415926535f / 180.0f);
    float f = 1.0f / std::tan(rad * 0.5f);
    Mat4 out = {};
    out.m[0] = f / (aspect > 0.05f ? aspect : 1.0f);
    out.m[5] = f;
    out.m[10] = (zf + zn) / (zn - zf);
    out.m[11] = (2.0f * zf * zn) / (zn - zf);
    out.m[14] = -1.0f;
    return out;
}

static Mat4 mat4_mul(const Mat4 &a, const Mat4 &b)
{
    Mat4 c = {};
    for (int row = 0; row < 4; row++) {
        for (int col = 0; col < 4; col++) {
            float sum = 0.0f;
            for (int k = 0; k < 4; k++) {
                sum += a.m[row * 4 + k] * b.m[k * 4 + col];
            }
            c.m[row * 4 + col] = sum;
        }
    }
    return c;
}

struct ClipVert {
    float sx, sy, ndc_z, inv_w;
    bool valid;
};

static ClipVert project_point(const Mat4 &vp, Vec3 p, int w, int h)
{
    float cx = vp.m[0] * p.x + vp.m[1] * p.y + vp.m[2] * p.z + vp.m[3];
    float cy = vp.m[4] * p.x + vp.m[5] * p.y + vp.m[6] * p.z + vp.m[7];
    float cz = vp.m[8] * p.x + vp.m[9] * p.y + vp.m[10] * p.z + vp.m[11];
    float cw = vp.m[12] * p.x + vp.m[13] * p.y + vp.m[14] * p.z + vp.m[15];
    if (cw <= 0.15f) {
        return {0.0f, 0.0f, 0.0f, 0.0f, false};
    }
    float inv_w = 1.0f / cw;
    float nx = cx * inv_w;
    float ny = cy * inv_w;
    float nz = cz * inv_w;
    float sx = (nx * 0.5f + 0.5f) * (float)w;
    float sy = (0.5f - ny * 0.5f) * (float)h;
    return {sx, sy, nz, inv_w, nz >= -1.05f && nz <= 1.05f};
}

static inline uint8_t clamp_u8(int v)
{
    return (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v));
}

static void blend_pixel(uint8_t *rgba, int w, int h, int x, int y,
                        uint8_t r, uint8_t g, uint8_t b, uint8_t a)
{
    if ((unsigned)x >= (unsigned)w || (unsigned)y >= (unsigned)h || a == 0) return;
    uint8_t *dst = rgba + ((size_t)y * (size_t)w + (size_t)x) * 4u;
    if (a == 255) {
        dst[0] = r; dst[1] = g; dst[2] = b; dst[3] = 255;
    } else {
        int ia = 255 - (int)a;
        dst[0] = (uint8_t)(((int)r * (int)a + (int)dst[0] * ia) / 255);
        dst[1] = (uint8_t)(((int)g * (int)a + (int)dst[1] * ia) / 255);
        dst[2] = (uint8_t)(((int)b * (int)a + (int)dst[2] * ia) / 255);
        dst[3] = 255;
    }
}

static void draw_line_3d(uint8_t *rgba, float *zbuf, int w, int h,
                         const Mat4 &vp, Vec3 a, Vec3 b,
                         uint8_t cr, uint8_t cg, uint8_t cb, uint8_t ca,
                         bool depth_test = true)
{
    /* Clip segment against near plane w >= 0.25 */
    float aw = vp.m[12] * a.x + vp.m[13] * a.y + vp.m[14] * a.z + vp.m[15];
    float bw = vp.m[12] * b.x + vp.m[13] * b.y + vp.m[14] * b.z + vp.m[15];
    const float near_w = 0.25f;
    if (aw < near_w && bw < near_w) return;
    if (aw < near_w) {
        float t = (near_w - aw) / (bw - aw);
        a = v3_add(a, v3_mul(v3_sub(b, a), t));
    } else if (bw < near_w) {
        float t = (near_w - bw) / (aw - bw);
        b = v3_add(b, v3_mul(v3_sub(a, b), t));
    }

    ClipVert pa = project_point(vp, a, w, h);
    ClipVert pb = project_point(vp, b, w, h);
    if (!pa.valid && !pb.valid) return;

    float dx = pb.sx - pa.sx;
    float dy = pb.sy - pa.sy;
    float steps_f = std::max(std::fabs(dx), std::fabs(dy));
    if (steps_f < 0.5f) return;
    if (steps_f > (float)(w + h) * 2.0f) steps_f = (float)(w + h) * 2.0f;
    int steps = (int)std::ceil(steps_f);
    float inv_s = 1.0f / (float)steps;
    for (int i = 0; i <= steps; i++) {
        float t = (float)i * inv_s;
        int px = (int)(pa.sx + dx * t + 0.5f);
        int py = (int)(pa.sy + dy * t + 0.5f);
        if ((unsigned)px >= (unsigned)w || (unsigned)py >= (unsigned)h) continue;
        float z = pa.ndc_z + (pb.ndc_z - pa.ndc_z) * t - 0.0008f;
        size_t idx = (size_t)py * (size_t)w + (size_t)px;
        if (!depth_test || z <= zbuf[idx]) {
            blend_pixel(rgba, w, h, px, py, cr, cg, cb, ca);
        }
    }
}

enum SurfKind {
    SURF_ARMOR = 0,
    SURF_METAL_TRIM = 1,
    SURF_EMISSIVE = 2,
    SURF_ALPHA_CARD = 3,
    SURF_COLLISION_SOLID = 4,
    SURF_COLLISION_GRATE = 5,
    SURF_NAVMESH = 6
};

struct SceneTri {
    Vec3 p0, p1, p2;
    float u0, v0, u1, v1, u2, v2;
    SurfKind kind;
    bool single_sided;
};

static void push_quad(std::vector<SceneTri> &tris,
                      Vec3 p0, Vec3 p1, Vec3 p2, Vec3 p3,
                      SurfKind kind, bool single_sided = true, float uv_scale = 1.0f)
{
    tris.push_back({p0, p1, p2, 0.0f, 0.0f, uv_scale, 0.0f, uv_scale, uv_scale, kind, single_sided});
    tris.push_back({p0, p2, p3, 0.0f, 0.0f, uv_scale, uv_scale, 0.0f, uv_scale, kind, single_sided});
}

static void push_box(std::vector<SceneTri> &tris, Vec3 mn, Vec3 mx, SurfKind kind, float uv_scale = 1.0f)
{
    Vec3 c000 = {mn.x, mn.y, mn.z};
    Vec3 c100 = {mx.x, mn.y, mn.z};
    Vec3 c110 = {mx.x, mx.y, mn.z};
    Vec3 c010 = {mn.x, mx.y, mn.z};
    Vec3 c001 = {mn.x, mn.y, mx.z};
    Vec3 c101 = {mx.x, mn.y, mx.z};
    Vec3 c111 = {mx.x, mx.y, mx.z};
    Vec3 c011 = {mn.x, mx.y, mx.z};

    /* +X, -X, +Y, -Y, +Z, -Z */
    push_quad(tris, c100, c110, c111, c101, kind, true, uv_scale);
    push_quad(tris, c010, c000, c001, c011, kind, true, uv_scale);
    push_quad(tris, c110, c010, c011, c111, kind, true, uv_scale);
    push_quad(tris, c000, c100, c101, c001, kind, true, uv_scale);
    push_quad(tris, c001, c101, c111, c011, kind, true, uv_scale);
    push_quad(tris, c010, c110, c100, c000, kind, true, uv_scale);
}

/* Attempt to load a simple .obj source mesh if one exists in the mod folder */
static bool try_load_obj_tris(const std::string &obj_path, std::vector<SceneTri> &out_tris, Vec3 &out_min, Vec3 &out_max)
{
    std::string txt;
    if (!df_ui_read_text_file(obj_path, txt) || txt.empty()) return false;
    std::vector<Vec3> verts;
    out_min = {1e9f, 1e9f, 1e9f};
    out_max = {-1e9f, -1e9f, -1e9f};

    size_t pos = 0;
    while (pos < txt.size()) {
        size_t eol = txt.find('\n', pos);
        if (eol == std::string::npos) eol = txt.size();
        const char *line = txt.c_str() + pos;
        size_t len = eol - pos;
        pos = eol + 1;
        if (len < 3) continue;
        if (line[0] == 'v' && line[1] == ' ') {
            float x = 0.0f, y = 0.0f, z = 0.0f;
            if (sscanf_s(line + 2, "%f %f %f", &x, &y, &z) == 3) {
                verts.push_back({x, y, z});
                out_min.x = std::min(out_min.x, x); out_max.x = std::max(out_max.x, x);
                out_min.y = std::min(out_min.y, y); out_max.y = std::max(out_max.y, y);
                out_min.z = std::min(out_min.z, z); out_max.z = std::max(out_max.z, z);
            }
        } else if (line[0] == 'f' && line[1] == ' ' && out_tris.size() < 6000) {
            int idx[4] = {0, 0, 0, 0};
            int count = 0;
            const char *p = line + 2;
            const char *end = line + len;
            while (p < end && count < 4) {
                while (p < end && (*p == ' ' || *p == '\t' || *p == '\r')) p++;
                if (p >= end) break;
                int vi = atoi(p);
                if (vi < 0) vi = (int)verts.size() + 1 + vi;
                if (vi >= 1 && vi <= (int)verts.size()) idx[count++] = vi - 1;
                while (p < end && *p != ' ' && *p != '\t') p++;
            }
            if (count >= 3) {
                out_tris.push_back({verts[idx[0]], verts[idx[1]], verts[idx[2]],
                                    0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, SURF_ARMOR, true});
                if (count == 4) {
                    out_tris.push_back({verts[idx[0]], verts[idx[2]], verts[idx[3]],
                                        0.0f, 0.0f, 1.0f, 1.0f, 0.0f, 1.0f, SURF_ARMOR, true});
                }
            }
        }
    }
    return !out_tris.empty();
}

static void build_showcase_rig(std::vector<SceneTri> &tris, float time_s, bool is_weapon_hint)
{
    float bob = std::sin(time_s * 2.2f) * 0.9f;
    if (is_weapon_hint) {
        /* Articulated DOOM 2016 Plasma/Sentinel Weapon Receiver + Barrel + Emissive Coils + Optic Alpha Card */
        push_box(tris, v3(-26.0f, -5.5f, 24.0f + bob), v3(18.0f, 5.5f, 36.0f + bob), SURF_ARMOR, 2.0f);
        push_box(tris, v3(18.0f, -3.2f, 27.5f + bob), v3(44.0f, 3.2f, 33.5f + bob), SURF_METAL_TRIM, 2.0f);
        push_box(tris, v3(-16.0f, -3.0f, 12.0f + bob), v3(-6.0f, 3.0f, 24.0f + bob), SURF_METAL_TRIM, 1.0f);
        /* Glowing plasma rail coils */
        push_box(tris, v3(-4.0f, -6.2f, 29.0f + bob), v3(16.0f, 6.2f, 32.5f + bob), SURF_EMISSIVE, 1.0f);
        push_box(tris, v3(24.0f, -3.8f, 29.5f + bob), v3(38.0f, 3.8f, 31.8f + bob), SURF_EMISSIVE, 1.0f);
        /* Single-sided holographic sight / energy fin card */
        push_quad(tris,
                  v3(-8.0f, 0.0f, 36.5f + bob),
                  v3(6.0f, 0.0f, 36.5f + bob),
                  v3(6.0f, 0.0f, 46.5f + bob),
                  v3(-8.0f, 0.0f, 46.5f + bob),
                  SURF_ALPHA_CARD, true, 1.0f);
    } else {
        /* Articulated DOOM 2016 Armored Sentinel / Demon Actor Rig (Z = 0..76 units) */
        /* Boots & Shins */
        push_box(tris, v3(-6.0f, -13.0f, 0.0f), v3(7.0f, -4.5f, 20.0f), SURF_METAL_TRIM, 1.5f);
        push_box(tris, v3(-6.0f,  4.5f, 0.0f), v3(7.0f, 13.0f, 20.0f), SURF_METAL_TRIM, 1.5f);
        /* Thighs & Pelvis */
        push_box(tris, v3(-5.5f, -12.0f, 20.0f), v3(5.5f, -4.0f, 36.0f), SURF_ARMOR, 1.5f);
        push_box(tris, v3(-5.5f,  4.0f, 20.0f), v3(5.5f, 12.0f, 36.0f), SURF_ARMOR, 1.5f);
        push_box(tris, v3(-7.0f, -11.5f, 34.0f), v3(7.0f, 11.5f, 42.0f), SURF_METAL_TRIM, 1.5f);
        /* Armored Chest & Pauldrons */
        push_box(tris, v3(-9.5f, -14.5f, 42.0f + bob * 0.4f), v3(10.5f, 14.5f, 61.0f + bob * 0.4f), SURF_ARMOR, 2.0f);
        push_box(tris, v3(-8.5f, -23.0f, 50.0f + bob * 0.5f), v3(8.5f, -14.0f, 63.0f + bob * 0.5f), SURF_ARMOR, 1.5f);
        push_box(tris, v3(-8.5f,  14.0f, 50.0f + bob * 0.5f), v3(8.5f,  23.0f, 63.0f + bob * 0.5f), SURF_ARMOR, 1.5f);
        /* Forearms */
        push_box(tris, v3(-4.0f, -22.0f, 34.0f + bob * 0.5f), v3(12.0f, -15.5f, 50.0f + bob * 0.5f), SURF_METAL_TRIM, 1.5f);
        push_box(tris, v3(-4.0f,  15.5f, 34.0f + bob * 0.5f), v3(8.0f,  22.0f, 50.0f + bob * 0.5f), SURF_METAL_TRIM, 1.5f);
        /* Helmet & Emissive Visor + Chest Core */
        push_box(tris, v3(-6.5f, -6.5f, 61.5f + bob * 0.5f), v3(7.5f, 6.5f, 74.0f + bob * 0.5f), SURF_ARMOR, 1.0f);
        push_box(tris, v3(7.0f, -5.0f, 66.0f + bob * 0.5f), v3(8.4f, 5.0f, 70.0f + bob * 0.5f), SURF_EMISSIVE, 1.0f);
        push_box(tris, v3(10.0f, -4.5f, 48.5f + bob * 0.4f), v3(11.4f, 4.5f, 55.5f + bob * 0.4f), SURF_EMISSIVE, 1.0f);
        /* Argent Energy Blade attached to right hand (emissive core + single-sided alpha-card aura) */
        push_box(tris, v3(11.0f, -19.5f, 36.0f + bob * 0.5f), v3(36.0f, -17.5f, 40.0f + bob * 0.5f), SURF_EMISSIVE, 1.0f);
        push_quad(tris,
                  v3(13.0f, -18.5f, 31.0f + bob * 0.5f),
                  v3(40.0f, -18.5f, 31.0f + bob * 0.5f),
                  v3(40.0f, -18.5f, 46.0f + bob * 0.5f),
                  v3(13.0f, -18.5f, 46.0f + bob * 0.5f),
                  SURF_ALPHA_CARD, true, 1.0f);
    }

    /* Companion BCM8 collision & AAS2 navmesh overlays for debug modes 3 & 4 */
    push_box(tris, v3(-18.0f, -24.0f, 0.0f), v3(22.0f, 24.0f, 76.0f), SURF_COLLISION_SOLID, 1.0f);
    push_quad(tris,
              v3(28.0f, -28.0f, 0.0f), v3(28.0f, 28.0f, 0.0f),
              v3(28.0f, 28.0f, 54.0f), v3(28.0f, -28.0f, 54.0f),
              SURF_COLLISION_GRATE, false, 2.0f);

    /* Walkable AAS2 monster48 floor sector cells */
    const float nav_z = 0.8f;
    push_quad(tris, v3(-64.0f, -64.0f, nav_z), v3(0.0f, -64.0f, nav_z), v3(0.0f, 0.0f, nav_z), v3(-64.0f, 0.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(0.0f, -64.0f, nav_z), v3(64.0f, -64.0f, nav_z), v3(64.0f, 0.0f, nav_z), v3(0.0f, 0.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(-64.0f, 0.0f, nav_z), v3(0.0f, 0.0f, nav_z), v3(0.0f, 64.0f, nav_z), v3(-64.0f, 64.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(0.0f, 0.0f, nav_z), v3(64.0f, 0.0f, nav_z), v3(64.0f, 64.0f, nav_z), v3(0.0f, 64.0f, nav_z), SURF_NAVMESH, false, 1.0f);
}

static void draw_wire_aabb(uint8_t *rgba, float *zbuf, int w, int h, const Mat4 &vp,
                           Vec3 mn, Vec3 mx, uint8_t r, uint8_t g, uint8_t b, uint8_t a)
{
    Vec3 c[8] = {
        {mn.x, mn.y, mn.z}, {mx.x, mn.y, mn.z}, {mx.x, mx.y, mn.z}, {mn.x, mx.y, mn.z},
        {mn.x, mn.y, mx.z}, {mx.x, mn.y, mx.z}, {mx.x, mx.y, mx.z}, {mn.x, mx.y, mx.z}
    };
    static const int edges[12][2] = {
        {0,1},{1,2},{2,3},{3,0}, {4,5},{5,6},{6,7},{7,4}, {0,4},{1,5},{2,6},{3,7}
    };
    for (int i = 0; i < 12; i++) {
        draw_line_3d(rgba, zbuf, w, h, vp, c[edges[i][0]], c[edges[i][1]], r, g, b, a, true);
    }
}

static void draw_socket_triad(uint8_t *rgba, float *zbuf, int w, int h, const Mat4 &vp,
                              Vec3 origin, float len)
{
    draw_line_3d(rgba, zbuf, w, h, vp, origin, v3_add(origin, v3(len, 0.0f, 0.0f)), 245, 88, 78, 255, false);
    draw_line_3d(rgba, zbuf, w, h, vp, origin, v3_add(origin, v3(0.0f, len, 0.0f)), 95, 214, 108, 255, false);
    draw_line_3d(rgba, zbuf, w, h, vp, origin, v3_add(origin, v3(0.0f, 0.0f, len)), 82, 162, 255, 255, false);
}

static void rasterize_fallback_scene(DfUiApp *app, const std::string &target_asset,
                                     const df_viewport_camera_t &cam,
                                     int w, int h, uint8_t *rgba)
{
    const bool is_dark = (app && app->current_theme != "light");
    const df_view_debug_mode_t mode = cam.debug_mode;

    /* 1. Clear gradient backdrop & Z-buffer */
    std::vector<float> zbuf((size_t)w * (size_t)h, 1.0e9f);
    for (int y = 0; y < h; y++) {
        float t = (float)y / (float)(h > 1 ? h - 1 : 1);
        uint8_t br, bg, bb;
        if (mode == DF_VIEW_EMISSIVE_HDR) {
            br = (uint8_t)(6 + (int)(t * 8.0f));
            bg = (uint8_t)(7 + (int)(t * 9.0f));
            bb = (uint8_t)(10 + (int)(t * 12.0f));
        } else if (is_dark) {
            br = (uint8_t)(21 + (int)(t * 12.0f));
            bg = (uint8_t)(23 + (int)(t * 13.0f));
            bb = (uint8_t)(28 + (int)(t * 16.0f));
        } else {
            br = (uint8_t)(224 + (int)(t * 16.0f));
            bg = (uint8_t)(228 + (int)(t * 15.0f));
            bb = (uint8_t)(234 + (int)(t * 14.0f));
        }
        uint8_t *row = rgba + (size_t)y * (size_t)w * 4u;
        for (int x = 0; x < w; x++) {
            row[x * 4 + 0] = br;
            row[x * 4 + 1] = bg;
            row[x * 4 + 2] = bb;
            row[x * 4 + 3] = 255;
        }
    }

    Vec3 eye = {cam.eye[0], cam.eye[1], cam.eye[2]};
    Vec3 tgt = {cam.target[0], cam.target[1], cam.target[2]};
    if (v3_dot(v3_sub(eye, tgt), v3_sub(eye, tgt)) < 1.0f) {
        eye = {115.0f, -95.0f, 72.0f};
        tgt = {0.0f, 0.0f, 36.0f};
    }
    float fov = (cam.fov_y_deg >= 15.0f && cam.fov_y_deg <= 120.0f) ? cam.fov_y_deg : 50.0f;
    Mat4 view = mat4_look_at_rh(eye, tgt, v3(0.0f, 0.0f, 1.0f));
    Mat4 proj = mat4_perspective_rh(fov, (float)w / (float)h, 1.0f, 2000.0f);
    Mat4 vp = mat4_mul(proj, view);

    /* 2. Build scene triangles (preferring any .obj in mod_dir if selected, else articulated rig) */
    std::vector<SceneTri> tris;
    tris.reserve(128);
    Vec3 bounds_min = {-20.0f, -24.0f, 0.0f};
    Vec3 bounds_max = {24.0f, 24.0f, 76.0f};
    bool loaded_custom = false;
    if (app && !app->active_mod_dir.empty() && !target_asset.empty() &&
        target_asset.size() > 4 && _stricmp(target_asset.c_str() + target_asset.size() - 4, ".obj") == 0) {
        loaded_custom = try_load_obj_tris(df_ui_join_path(app->active_mod_dir, target_asset), tris, bounds_min, bounds_max);
    }
    bool weapon_hint = (target_asset.find("weapon") != std::string::npos);
    if (!loaded_custom) {
        build_showcase_rig(tris, cam.time_s, weapon_hint);
        if (weapon_hint) {
            bounds_min = {-28.0f, -8.0f, 12.0f};
            bounds_max = {45.0f, 8.0f, 47.0f};
        }
    }

    /* 3. Rasterize Z-buffered triangles according to active debug_mode */
    const Vec3 key_light = v3_norm(v3(0.62f, -0.48f, 0.62f));
    const Vec3 rim_light = v3_norm(v3(-0.70f, 0.55f, 0.45f));

    for (const SceneTri &tri : tris) {
        if (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE) {
            if (mode != DF_VIEW_COLLISION_BCM8) continue;
        } else if (tri.kind == SURF_NAVMESH) {
            if (mode != DF_VIEW_NAV_AAS2) continue;
        } else {
            if (mode == DF_VIEW_COLLISION_BCM8) {
                /* Still render faint ghost silhouette inside collision hull */
            }
        }

        ClipVert c0 = project_point(vp, tri.p0, w, h);
        ClipVert c1 = project_point(vp, tri.p1, w, h);
        ClipVert c2 = project_point(vp, tri.p2, w, h);
        if (!c0.valid || !c1.valid || !c2.valid) continue;

        float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
        if (std::fabs(area) < 0.5f) continue;
        bool is_backface = (area > 0.0f); /* screen Y points down, so CCW world -> area < 0 frontface */
        if (is_backface && tri.single_sided && mode != DF_VIEW_ALPHA_BACKFACE_HAZARD && mode != DF_VIEW_WIREFRAME_UV) {
            continue;
        }

        Vec3 wn = v3_norm(v3_cross(v3_sub(tri.p1, tri.p0), v3_sub(tri.p2, tri.p0)));
        if (is_backface) wn = v3_mul(wn, -1.0f);

        int min_x = std::max(0, (int)std::floor(std::min({c0.sx, c1.sx, c2.sx})));
        int max_x = std::min(w - 1, (int)std::ceil(std::max({c0.sx, c1.sx, c2.sx})));
        int min_y = std::max(0, (int)std::floor(std::min({c0.sy, c1.sy, c2.sy})));
        int max_y = std::min(h - 1, (int)std::ceil(std::max({c0.sy, c1.sy, c2.sy})));
        if (min_x > max_x || min_y > max_y) continue;

        float inv_area = 1.0f / area;
        float ndotl = std::max(0.0f, v3_dot(wn, key_light));
        float rim = std::max(0.0f, v3_dot(wn, rim_light));
        float hemi = 0.32f + 0.18f * (wn.z * 0.5f + 0.5f);

        for (int py = min_y; py <= max_y; py++) {
            float fy = (float)py + 0.5f;
            for (int px = min_x; px <= max_x; px++) {
                float fx = (float)px + 0.5f;
                float w0 = ((c1.sx - fx) * (c2.sy - fy) - (c1.sy - fy) * (c2.sx - fx)) * inv_area;
                float w1 = ((c2.sx - fx) * (c0.sy - fy) - (c2.sy - fy) * (c0.sx - fx)) * inv_area;
                float w2 = 1.0f - w0 - w1;
                if (w0 < -0.0001f || w1 < -0.0001f || w2 < -0.0001f) continue;

                float z = c0.ndc_z * w0 + c1.ndc_z * w1 + c2.ndc_z * w2;
                size_t pidx = (size_t)py * (size_t)w + (size_t)px;
                bool translucent = (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE || tri.kind == SURF_NAVMESH);
                if (z > zbuf[pidx]) continue;

                /* Perspective-correct UV */
                float iw = c0.inv_w * w0 + c1.inv_w * w1 + c2.inv_w * w2;
                float u = 0.0f, v = 0.0f;
                if (iw > 1e-8f) {
                    u = (tri.u0 * c0.inv_w * w0 + tri.u1 * c1.inv_w * w1 + tri.u2 * c2.inv_w * w2) / iw;
                    v = (tri.v0 * c0.inv_w * w0 + tri.v1 * c1.inv_w * w1 + tri.v2 * c2.inv_w * w2) / iw;
                }

                bool card_transparent_border = false;
                if (tri.kind == SURF_ALPHA_CARD) {
                    float cx = u - 0.5f, cy = v - 0.5f;
                    float dist = std::sqrt(cx * cx + cy * cy);
                    card_transparent_border = (dist > 0.36f);
                }

                uint8_t out_r = 128, out_g = 128, out_b = 128, out_a = 255;

                if (mode == DF_VIEW_LIT_PBR) {
                    if (tri.kind == SURF_ALPHA_CARD && card_transparent_border) {
                        continue; /* Clean alpha cutout */
                    }
                    if (tri.kind == SURF_EMISSIVE || tri.kind == SURF_ALPHA_CARD) {
                        out_r = 255; out_g = (tri.kind == SURF_ALPHA_CARD) ? 115 : 148; out_b = 56;
                    } else {
                        float base_r = (tri.kind == SURF_ARMOR) ? 108.0f : 68.0f;
                        float base_g = (tri.kind == SURF_ARMOR) ? 120.0f : 74.0f;
                        float base_b = (tri.kind == SURF_ARMOR) ? 136.0f : 84.0f;
                        float lit = hemi + ndotl * 0.78f + rim * 0.25f;
                        float spec = std::pow(ndotl, 16.0f) * 55.0f;
                        out_r = clamp_u8((int)(base_r * lit + spec));
                        out_g = clamp_u8((int)(base_g * lit + spec));
                        out_b = clamp_u8((int)(base_b * lit + spec * 1.1f));
                    }
                } else if (mode == DF_VIEW_ALPHA_BACKFACE_HAZARD) {
                    if (tri.kind == SURF_ALPHA_CARD && card_transparent_border) {
                        /* Hot magenta alpha-card hazard highlight */
                        out_r = 255; out_g = 42; out_b = 157;
                    } else if (is_backface && tri.single_sided) {
                        /* Cyan checkerboard culled-backface hazard */
                        int chk = (((px >> 2) ^ (py >> 2)) & 1);
                        out_r = chk ? 32 : 18;
                        out_g = chk ? 215 : 120;
                        out_b = chk ? 255 : 155;
                    } else {
                        float clay = 85.0f + ndotl * 75.0f;
                        out_r = out_g = out_b = clamp_u8((int)clay);
                    }
                } else if (mode == DF_VIEW_EMISSIVE_HDR) {
                    if (tri.kind == SURF_ALPHA_CARD && card_transparent_border) continue;
                    if (tri.kind == SURF_EMISSIVE) {
                        out_r = 255; out_g = 162; out_b = 64;
                    } else if (tri.kind == SURF_ALPHA_CARD) {
                        out_r = 255; out_g = 96; out_b = 44;
                    } else {
                        out_r = 12; out_g = 14; out_b = 18;
                    }
                } else if (mode == DF_VIEW_COLLISION_BCM8) {
                    if (tri.kind == SURF_COLLISION_SOLID) {
                        out_r = 224; out_g = 68; out_b = 62; out_a = 110;
                    } else if (tri.kind == SURF_COLLISION_GRATE) {
                        int stripe = ((px + py) >> 2) & 1;
                        out_r = 46; out_g = stripe ? 216 : 150; out_b = 240; out_a = 135;
                    } else {
                        float ghost = 65.0f + ndotl * 55.0f;
                        out_r = out_g = out_b = clamp_u8((int)ghost);
                        out_a = 255;
                    }
                } else if (mode == DF_VIEW_NAV_AAS2) {
                    if (tri.kind == SURF_NAVMESH) {
                        float edge = std::min({w0, w1, w2});
                        if (edge < 0.035f) {
                            out_r = 115; out_g = 248; out_b = 168; out_a = 235;
                        } else {
                            out_r = 48; out_g = 188; out_b = 108; out_a = 135;
                        }
                    } else {
                        if (tri.kind == SURF_ALPHA_CARD && card_transparent_border) continue;
                        float lit = hemi + ndotl * 0.65f;
                        out_r = clamp_u8((int)(88.0f * lit));
                        out_g = clamp_u8((int)(96.0f * lit));
                        out_b = clamp_u8((int)(110.0f * lit));
                    }
                } else { /* DF_VIEW_WIREFRAME_UV */
                    int cu = ((int)std::floor(u * 6.0f)) & 1;
                    int cv = ((int)std::floor(v * 6.0f)) & 1;
                    int chk = cu ^ cv;
                    float min_bary = std::min({w0, w1, w2});
                    if (min_bary < 0.045f) {
                        out_r = 74; out_g = 158; out_b = 255;
                    } else {
                        float shade = (chk ? 128.0f : 82.0f) * (0.55f + ndotl * 0.45f);
                        out_r = clamp_u8((int)(shade * (0.75f + 0.25f * std::fmod(std::fabs(u), 1.0f))));
                        out_g = clamp_u8((int)shade);
                        out_b = clamp_u8((int)(shade * (0.75f + 0.25f * std::fmod(std::fabs(v), 1.0f))));
                    }
                }

                if (!translucent) {
                    zbuf[pidx] = z;
                }
                blend_pixel(rgba, w, h, px, py, out_r, out_g, out_b, out_a);
            }
        }
    }

    /* 4. Draw Z=0 ground grid + world axes + SnapMap selection AABB + socket triads */
    uint8_t minor_c = is_dark ? 48 : 196;
    uint8_t major_c = is_dark ? 72 : 168;
    if (mode != DF_VIEW_EMISSIVE_HDR) {
        for (int g = -128; g <= 128; g += 16) {
            if (g == 0) continue;
            bool major = (g % 64) == 0;
            uint8_t c = major ? major_c : minor_c;
            uint8_t a = major ? 190 : 120;
            draw_line_3d(rgba, zbuf.data(), w, h, vp, v3((float)g, -128.0f, 0.0f), v3((float)g, 128.0f, 0.0f), c, c, (uint8_t)(c + 6), a, true);
            draw_line_3d(rgba, zbuf.data(), w, h, vp, v3(-128.0f, (float)g, 0.0f), v3(128.0f, (float)g, 0.0f), c, c, (uint8_t)(c + 6), a, true);
        }
        /* World X (red) and Y (green) center axes */
        draw_line_3d(rgba, zbuf.data(), w, h, vp, v3(-128.0f, 0.0f, 0.05f), v3(128.0f, 0.0f, 0.05f), 205, 76, 68, 210, true);
        draw_line_3d(rgba, zbuf.data(), w, h, vp, v3(0.0f, -128.0f, 0.05f), v3(0.0f, 128.0f, 0.05f), 82, 176, 92, 210, true);
    }

    /* Yellow SnapMap editor highlight AABB */
    draw_wire_aabb(rgba, zbuf.data(), w, h, vp, bounds_min, bounds_max, 232, 192, 74, 185);

    /* Attachment socket triads (origin + muzzle/blade tag) */
    draw_socket_triad(rgba, zbuf.data(), w, h, vp, v3(0.0f, 0.0f, 0.2f), 11.0f);
    draw_socket_triad(rgba, zbuf.data(), w, h, vp,
                      weapon_hint ? v3(44.0f, 0.0f, 30.5f) : v3(24.0f, -18.5f, 38.0f), 8.5f);
}

} /* namespace */

bool df_ui_render_viewport_frame(DfUiApp *app,
                                 const std::string &target_asset,
                                 const df_viewport_camera_t &cam,
                                 int width, int height,
                                 std::vector<uint8_t> &out_rgba,
                                 std::string &out_source)
{
    if (width < 64) width = 64;
    if (width > 1920) width = 1920;
    if (height < 64) height = 64;
    if (height > 1200) height = 1200;

    const size_t byte_len = (size_t)width * (size_t)height * 4u;
    out_rgba.assign(byte_len, 0u);

    df_diag_list_t vdiags;
    df_diag_list_init(&vdiags);
    const char *mod_dir = (app && !app->active_mod_dir.empty()) ? app->active_mod_dir.c_str() : "";
    const char *asset_c = target_asset.empty() ? nullptr : target_asset.c_str();

    int ok = df_render_viewport_rgba(app ? &app->render_ctx : nullptr,
                                     app ? &app->core : nullptr,
                                     mod_dir, asset_c, &cam,
                                     width, height, out_rgba.data(), &vdiags);
    df_diag_list_free(&vdiags);

    /* Use D3D11/WARP output whenever it rendered actual shaded geometry (not a flat clear on an uncooked mod) */
    bool has_d3d11_pixels = false;
    if (ok != 0 && byte_len >= 16u) {
        const size_t px_count = (size_t)width * (size_t)height;
        size_t varied = 0;
        for (size_t p = 1; p < px_count; p++) {
            if (std::memcmp(&out_rgba[p * 4u], &out_rgba[0], 3u) != 0) {
                if (++varied > 32u) {
                    has_d3d11_pixels = true;
                    break;
                }
            }
        }
    }

    if (has_d3d11_pixels) {
        out_source = "d3d11";
        return true;
    }

    rasterize_fallback_scene(app, target_asset, cam, width, height, out_rgba.data());
    out_source = "procedural_fallback";
    return true;
}
