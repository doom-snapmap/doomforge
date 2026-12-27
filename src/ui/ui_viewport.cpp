/* ui_viewport.cpp -- Studio-grade 3D viewport frame provider for the Desktop IDE Shell.
 * Streams D3D11/WARP pixels from df_render_viewport_rgba whenever they carry real shaded
 * geometry (composited over the studio stage). Otherwise renders a supersampled software
 * studio stage: neutral slate backdrop, analytic anti-aliased perspective ground grid with
 * distance fade, colored world axes, soft contact shadow, a multi-surface articulated preview
 * actor or weapon lit by a 3-point key/fill/rim rig plus hemisphere ambient, Blinn-Phong
 * specular, Fresnel rim and ACES tone mapping, optional wireframe / bounds overlays, interactive
 * spatial gizmos (3-axis translate triads, 3-plane wound-sphere rings with a radius handle,
 * editorBounds mins/maxs corner handles) with deterministic screen-to-3D ray picking and
 * axis / plane / radius constrained dragging, timeline frame-scrub pose articulation,
 * a screen-space orientation gizmo, and 10 shading passes (Lit PBR, Base Color, Normals,
 * Roughness, Emissive, Alpha & Backface, UV Checker, Collision, AI Nav, Hit Zones).
 * Pure 7-bit ASCII.
 */
#include "ui_internal.h"
#include "../cook/model/df_model_ext.h"
#include "../cook/image/df_image_ext.h"
#include "../cook/world/world_internal.h"
#include "../render/stock_vt_cache.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>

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
static inline float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }
static inline float lerpf(float a, float b, float t) { return a + (b - a) * t; }
static inline float smooth01(float t) { t = clampf(t, 0.0f, 1.0f); return t * t * (3.0f - 2.0f * t); }

struct Mat4 {
    float m[16]; /* row-major, column-vector transform */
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

/* Studio stage camera resolved identically for rendering, projection and ray picking. */
struct StageCam {
    Vec3 eye;
    Vec3 tgt;
    float fov;
};

static StageCam resolve_stage_cam(const df_viewport_camera_t &cam)
{
    StageCam sc;
    sc.eye = {cam.eye[0], cam.eye[1], cam.eye[2]};
    sc.tgt = {cam.target[0], cam.target[1], cam.target[2]};
    if (v3_dot(v3_sub(sc.eye, sc.tgt), v3_sub(sc.eye, sc.tgt)) < 1.0f) {
        sc.eye = {115.0f, -95.0f, 72.0f};
        sc.tgt = {0.0f, 0.0f, 36.0f};
    }
    sc.fov = (cam.fov_y_deg >= 8.0f && cam.fov_y_deg <= 120.0f) ? cam.fov_y_deg : 50.0f;
    return sc;
}

/* Forward / right / up basis matching mat4_look_at_rh exactly. */
static void stage_basis(const StageCam &sc, Vec3 &f, Vec3 &r, Vec3 &u)
{
    f = v3_norm(v3_sub(sc.tgt, sc.eye));
    r = v3_cross(f, v3(0.0f, 0.0f, 1.0f));
    if (v3_dot(r, r) < 1e-6f) {
        r = v3_cross(f, v3(0.0f, 1.0f, 0.0f));
    }
    r = v3_norm(r);
    u = v3_cross(r, f);
}

static Mat4 stage_view_proj(const StageCam &sc, int w, int h)
{
    Mat4 view = mat4_look_at_rh(sc.eye, sc.tgt, v3(0.0f, 0.0f, 1.0f));
    Mat4 proj = mat4_perspective_rh(sc.fov, (float)w / (float)(h > 0 ? h : 1), 1.0f, 24000.0f);
    return mat4_mul(proj, view);
}

static inline Vec3 v3_from(const float p[3]) { return {p[0], p[1], p[2]}; }
static inline void v3_store(Vec3 v, float out[3]) { out[0] = v.x; out[1] = v.y; out[2] = v.z; }
static inline float v3_comp(Vec3 v, int axis) { return axis == 0 ? v.x : (axis == 1 ? v.y : v.z); }
static inline Vec3 axis_unit(int axis)
{
    return axis == 0 ? v3(1.0f, 0.0f, 0.0f) : (axis == 1 ? v3(0.0f, 1.0f, 0.0f) : v3(0.0f, 0.0f, 1.0f));
}

/* Display-space (sRGB 0..1) float color target with depth buffer, rendered at SSAA scale. */
struct Target {
    int w = 0, h = 0;
    std::vector<float> col;   /* 3 floats per pixel */
    std::vector<float> zbuf;

    void init(int ww, int hh) {
        w = ww; h = hh;
        col.assign((size_t)w * (size_t)h * 3u, 0.0f);
        zbuf.assign((size_t)w * (size_t)h, 1.0e9f);
    }
    inline void blend(int x, int y, float r, float g, float b, float a) {
        if ((unsigned)x >= (unsigned)w || (unsigned)y >= (unsigned)h || a <= 0.0f) return;
        float *d = &col[((size_t)y * (size_t)w + (size_t)x) * 3u];
        if (a >= 1.0f) { d[0] = r; d[1] = g; d[2] = b; return; }
        d[0] = d[0] + (r - d[0]) * a;
        d[1] = d[1] + (g - d[1]) * a;
        d[2] = d[2] + (b - d[2]) * a;
    }
};

static void draw_line_3d(Target &t, const Mat4 &vp, Vec3 a, Vec3 b,
                         float cr, float cg, float cb, float ca,
                         int thick, bool depth_test)
{
    float aw = vp.m[12] * a.x + vp.m[13] * a.y + vp.m[14] * a.z + vp.m[15];
    float bw = vp.m[12] * b.x + vp.m[13] * b.y + vp.m[14] * b.z + vp.m[15];
    const float near_w = 0.25f;
    if (aw < near_w && bw < near_w) return;
    if (aw < near_w) {
        float k = (near_w - aw) / (bw - aw);
        a = v3_add(a, v3_mul(v3_sub(b, a), k));
    } else if (bw < near_w) {
        float k = (near_w - bw) / (aw - bw);
        b = v3_add(b, v3_mul(v3_sub(a, b), k));
    }

    ClipVert pa = project_point(vp, a, t.w, t.h);
    ClipVert pb = project_point(vp, b, t.w, t.h);
    if (!pa.valid && !pb.valid) return;

    float dx = pb.sx - pa.sx;
    float dy = pb.sy - pa.sy;
    float steps_f = std::max(std::fabs(dx), std::fabs(dy));
    if (steps_f < 0.5f) return;
    if (steps_f > (float)(t.w + t.h) * 2.0f) steps_f = (float)(t.w + t.h) * 2.0f;
    int steps = (int)std::ceil(steps_f);
    float inv_s = 1.0f / (float)steps;
    int half = thick / 2;
    for (int i = 0; i <= steps; i++) {
        float k = (float)i * inv_s;
        int px = (int)(pa.sx + dx * k + 0.5f);
        int py = (int)(pa.sy + dy * k + 0.5f);
        float z = pa.ndc_z + (pb.ndc_z - pa.ndc_z) * k - 0.0009f;
        for (int oy = -half; oy < thick - half; oy++) {
            for (int ox = -half; ox < thick - half; ox++) {
                int qx = px + ox, qy = py + oy;
                if ((unsigned)qx >= (unsigned)t.w || (unsigned)qy >= (unsigned)t.h) continue;
                size_t idx = (size_t)qy * (size_t)t.w + (size_t)qx;
                if (!depth_test || z <= t.zbuf[idx]) {
                    t.blend(qx, qy, cr, cg, cb, ca);
                }
            }
        }
    }
}

static void fill_disc(Target &t, float cx, float cy, float rad, float r, float g, float b, float a)
{
    int x0 = (int)std::floor(cx - rad - 1.0f), x1 = (int)std::ceil(cx + rad + 1.0f);
    int y0 = (int)std::floor(cy - rad - 1.0f), y1 = (int)std::ceil(cy + rad + 1.0f);
    for (int y = y0; y <= y1; y++) {
        for (int x = x0; x <= x1; x++) {
            float ddx = (float)x + 0.5f - cx, ddy = (float)y + 0.5f - cy;
            float d = std::sqrt(ddx * ddx + ddy * ddy);
            float cov = clampf(rad - d + 0.5f, 0.0f, 1.0f);
            if (cov > 0.0f) t.blend(x, y, r, g, b, a * cov);
        }
    }
}

static void draw_line_2d(Target &t, float x0, float y0, float x1, float y1, float thick,
                         float r, float g, float b, float a)
{
    float dx = x1 - x0, dy = y1 - y0;
    float len = std::sqrt(dx * dx + dy * dy);
    if (len < 0.5f) return;
    int steps = (int)std::ceil(len * 1.5f);
    for (int i = 0; i <= steps; i++) {
        float k = (float)i / (float)steps;
        fill_disc(t, x0 + dx * k, y0 + dy * k, thick * 0.5f, r, g, b, a * 0.55f);
    }
}

enum SurfKind {
    SURF_ARMOR = 0,
    SURF_METAL_TRIM = 1,
    SURF_EMISSIVE = 2,
    SURF_ALPHA_CARD = 3,
    SURF_COLLISION_SOLID = 4,
    SURF_COLLISION_GRATE = 5,
    SURF_NAVMESH = 6,
    SURF_UNDERSUIT = 7,
    SURF_WORLD_FLOOR = 8,
    SURF_WORLD_WALL = 9,
    SURF_WORLD_STAIR = 10,
    SURF_WORLD_DOORFRAME = 11,
    SURF_SLAYER_PRAETOR = 12,
    SURF_SLAYER_VISOR = 13,
    SURF_HULL_M48 = 14,
    SURF_HULL_M96 = 15,
    SURF_HULL_M128 = 16,
    SURF_KIND_COUNT = 17
};

enum HitZone {
    ZONE_NONE = 0,
    ZONE_HEAD = 1,
    ZONE_TORSO = 2,
    ZONE_ARMS = 3,
    ZONE_LEGS = 4,
    ZONE_WEAPON = 5
};

struct Material {
    float albedo[3];   /* linear */
    float rough;
    float metal;
    float emissive[3]; /* linear HDR */
};

static Material material_for(SurfKind k)
{
    switch (k) {
    case SURF_ARMOR:           return {{0.255f, 0.290f, 0.335f}, 0.40f, 0.55f, {0.0f, 0.0f, 0.0f}};
    case SURF_METAL_TRIM:      return {{0.135f, 0.140f, 0.150f}, 0.26f, 0.92f, {0.0f, 0.0f, 0.0f}};
    case SURF_EMISSIVE:        return {{0.950f, 0.330f, 0.070f}, 0.35f, 0.00f, {1.90f, 0.46f, 0.07f}};
    case SURF_ALPHA_CARD:      return {{1.000f, 0.420f, 0.120f}, 0.50f, 0.00f, {1.30f, 0.34f, 0.06f}};
    case SURF_UNDERSUIT:       return {{0.210f, 0.070f, 0.055f}, 0.78f, 0.00f, {0.0f, 0.0f, 0.0f}};
    case SURF_WORLD_FLOOR:     return {{0.165f, 0.180f, 0.205f}, 0.62f, 0.14f, {0.0f, 0.0f, 0.0f}};
    case SURF_WORLD_WALL:      return {{0.240f, 0.258f, 0.292f}, 0.48f, 0.26f, {0.0f, 0.0f, 0.0f}};
    case SURF_WORLD_STAIR:     return {{0.310f, 0.332f, 0.365f}, 0.36f, 0.54f, {0.0f, 0.0f, 0.0f}};
    case SURF_WORLD_DOORFRAME: return {{0.620f, 0.420f, 0.135f}, 0.30f, 0.80f, {0.26f, 0.13f, 0.02f}};
    case SURF_SLAYER_PRAETOR:  return {{0.140f, 0.270f, 0.120f}, 0.42f, 0.35f, {0.0f, 0.0f, 0.0f}};
    case SURF_SLAYER_VISOR:    return {{0.200f, 0.960f, 0.580f}, 0.22f, 0.10f, {1.80f, 2.55f, 1.15f}};
    case SURF_HULL_M48:        return {{0.580f, 0.220f, 0.120f}, 0.55f, 0.12f, {0.10f, 0.02f, 0.01f}};
    case SURF_HULL_M96:        return {{0.620f, 0.440f, 0.130f}, 0.52f, 0.18f, {0.10f, 0.06f, 0.01f}};
    case SURF_HULL_M128:       return {{0.520f, 0.140f, 0.320f}, 0.48f, 0.22f, {0.14f, 0.02f, 0.06f}};
    default:                   return {{0.500f, 0.500f, 0.500f}, 0.60f, 0.00f, {0.0f, 0.0f, 0.0f}};
    }
}

struct SceneTri {
    Vec3 p0, p1, p2;
    float u0, v0, u1, v1, u2, v2;
    SurfKind kind;
    bool single_sided;
    unsigned char edge_mask; /* bit0: p0-p1, bit1: p1-p2, bit2: p2-p0 */
    unsigned char zone;
};

static unsigned char g_zone = ZONE_NONE;

static void push_quad(std::vector<SceneTri> &tris,
                      Vec3 p0, Vec3 p1, Vec3 p2, Vec3 p3,
                      SurfKind kind, bool single_sided = true, float uv_scale = 1.0f)
{
    tris.push_back({p0, p1, p2, 0.0f, 0.0f, uv_scale, 0.0f, uv_scale, uv_scale, kind, single_sided, 0x3, g_zone});
    tris.push_back({p0, p2, p3, 0.0f, 0.0f, uv_scale, uv_scale, 0.0f, uv_scale, kind, single_sided, 0x6, g_zone});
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
                                    0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, SURF_ARMOR, true,
                                    (unsigned char)(count == 4 ? 0x3 : 0x7), ZONE_NONE});
                if (count == 4) {
                    out_tris.push_back({verts[idx[0]], verts[idx[2]], verts[idx[3]],
                                        0.0f, 0.0f, 1.0f, 1.0f, 0.0f, 1.0f, SURF_ARMOR, true, 0x6, ZONE_NONE});
                }
            }
        }
    }
    return !out_tris.empty();
}

static void draw_wire_aabb(Target &t, const Mat4 &vp, Vec3 mn, Vec3 mx,
                           float r, float g, float b, float a, int thick)
{
    Vec3 c[8] = {
        {mn.x, mn.y, mn.z}, {mx.x, mn.y, mn.z}, {mx.x, mx.y, mn.z}, {mn.x, mx.y, mn.z},
        {mn.x, mn.y, mx.z}, {mx.x, mn.y, mx.z}, {mx.x, mx.y, mx.z}, {mn.x, mx.y, mx.z}
    };
    static const int edges[12][2] = {
        {0,1},{1,2},{2,3},{3,0}, {4,5},{5,6},{6,7},{7,4}, {0,4},{1,5},{2,6},{3,7}
    };
    for (int i = 0; i < 12; i++) {
        draw_line_3d(t, vp, c[edges[i][0]], c[edges[i][1]], r, g, b, a, thick, true);
    }
}


static inline float aces_tonemap(float x)
{
    x = std::max(0.0f, x);
    float v = (x * (2.51f * x + 0.03f)) / (x * (2.43f * x + 0.59f) + 0.14f);
    return clampf(v, 0.0f, 1.0f);
}

static inline float to_srgb(float lin)
{
    static const struct SrgbLut {
        float tbl[4097];
        SrgbLut() {
            for (int i = 0; i <= 4096; i++) {
                float x = (float)i * (1.0f / 4096.0f);
                tbl[i] = (x <= 0.0031308f) ? (x * 12.92f) : (1.055f * std::pow(x, 1.0f / 2.4f) - 0.055f);
            }
        }
    } lut;
    lin = clampf(lin, 0.0f, 1.0f);
    float f = lin * 4096.0f;
    int idx = (int)f;
    if (idx >= 4096) return lut.tbl[4096];
    return lut.tbl[idx] + (lut.tbl[idx + 1] - lut.tbl[idx]) * (f - (float)idx);
}

struct LightRig {
    Vec3 key_dir, fill_dir, rim_dir;
    float key_col[3], fill_col[3], rim_col[3];
    float sky[3], ground[3];
};

static LightRig studio_light_rig()
{
    LightRig rig;
    rig.key_dir = v3_norm(v3(0.55f, -0.50f, 0.68f));
    rig.fill_dir = v3_norm(v3(-0.62f, -0.70f, 0.22f));
    rig.rim_dir = v3_norm(v3(-0.40f, 0.82f, 0.42f));
    rig.key_col[0] = 2.70f; rig.key_col[1] = 2.52f; rig.key_col[2] = 2.30f;
    rig.fill_col[0] = 0.42f; rig.fill_col[1] = 0.52f; rig.fill_col[2] = 0.72f;
    rig.rim_col[0] = 1.55f; rig.rim_col[1] = 1.62f; rig.rim_col[2] = 1.80f;
    rig.sky[0] = 0.20f; rig.sky[1] = 0.23f; rig.sky[2] = 0.28f;
    rig.ground[0] = 0.070f; rig.ground[1] = 0.065f; rig.ground[2] = 0.060f;
    return rig;
}

/* Physically-inspired studio shading in linear HDR, returned in display sRGB. */
static void shade_lit(const Material &m, Vec3 n, Vec3 v, const LightRig &rig, float out[3])
{
    float hemi_t = n.z * 0.5f + 0.5f;
    float amb[3] = {
        lerpf(rig.ground[0], rig.sky[0], hemi_t),
        lerpf(rig.ground[1], rig.sky[1], hemi_t),
        lerpf(rig.ground[2], rig.sky[2], hemi_t)
    };
    float diff_scale = 1.0f - m.metal * 0.85f;
    float spec_col[3] = {
        lerpf(0.04f, m.albedo[0], m.metal),
        lerpf(0.04f, m.albedo[1], m.metal),
        lerpf(0.04f, m.albedo[2], m.metal)
    };
    float r4 = std::max(0.02f, m.rough * m.rough);
    float shin = clampf(2.0f / (r4 * r4) - 2.0f, 4.0f, 900.0f);
    float norm_k = (shin + 8.0f) / 25.13f;

    const Vec3 dirs[3] = {rig.key_dir, rig.fill_dir, rig.rim_dir};
    const float *cols[3] = {rig.key_col, rig.fill_col, rig.rim_col};
    float acc[3] = {0.0f, 0.0f, 0.0f};
    for (int c = 0; c < 3; c++) {
        acc[c] = amb[c] * m.albedo[c] * (diff_scale * 0.9f + 0.1f) + amb[c] * spec_col[c] * 0.6f;
    }
    for (int li = 0; li < 3; li++) {
        float ndl = v3_dot(n, dirs[li]);
        if (ndl <= 0.0f) continue;
        Vec3 hv = v3_norm(v3_add(dirs[li], v));
        float ndh = std::max(0.0f, v3_dot(n, hv));
        float spec = std::pow(ndh, shin) * norm_k * ndl;
        for (int c = 0; c < 3; c++) {
            acc[c] += cols[li][c] * (m.albedo[c] * diff_scale * ndl * 0.318f + spec_col[c] * spec);
        }
    }
    float ndv = clampf(v3_dot(n, v), 0.0f, 1.0f);
    float fres = std::pow(1.0f - ndv, 5.0f) * (1.0f - m.rough) * 0.55f;
    for (int c = 0; c < 3; c++) {
        acc[c] += fres * rig.sky[c] * 2.2f + m.emissive[c];
        out[c] = to_srgb(aces_tonemap(acc[c] * 1.05f));
    }
}

struct StageParams {
    bool is_dark = true;
    bool world_mode = false;
    bool has_subject = false;
    int shade = 0;
    unsigned overlays = DF_VP_OVERLAY_GRID;
    Vec3 eye{115.0f, -95.0f, 72.0f};
    Vec3 tgt{0.0f, 0.0f, 36.0f};
    float fov = 50.0f;
    float time_s = 0.0f;
    float emissive_gain = 1.0f;
    Vec3 shadow_center{2.0f, 0.0f, 0.0f};
    float shadow_rx = 22.0f, shadow_ry = 26.0f;
};

/* Backdrop + analytic ground plane (contact shadow, AA grid, world X/Y axes); writes ground depth. */
static void render_stage_background(Target &t, const Mat4 &vp, const StageParams &sp, float ss)
{
    Vec3 f = v3_norm(v3_sub(sp.tgt, sp.eye));
    Vec3 r = v3_norm(v3_cross(f, v3(0.0f, 0.0f, 1.0f)));
    if (v3_dot(r, r) < 1e-6f) r = v3(1.0f, 0.0f, 0.0f);
    Vec3 u = v3_cross(r, f);
    float tan_half = std::tan(sp.fov * (3.1415926535f / 180.0f) * 0.5f);
    float aspect = (float)t.w / (float)(t.h > 0 ? t.h : 1);
    float px_angle = 2.0f * tan_half / (float)(t.h > 0 ? t.h : 1);

    /* Neutral dark-slate or light-slate studio backdrop harmonized with studio.css theme */
    float top[3], bot[3], grid_col = 0.62f;
    if (sp.is_dark) {
        top[0] = 0.110f; top[1] = 0.122f; top[2] = 0.141f;   /* #1c1f24 */
        bot[0] = 0.078f; bot[1] = 0.086f; bot[2] = 0.102f;   /* #14161a */
        grid_col = 0.62f;
    } else {
        top[0] = 0.855f; top[1] = 0.875f; top[2] = 0.902f;   /* #dae0e6 */
        bot[0] = 0.765f; bot[1] = 0.792f; bot[2] = 0.831f;   /* #c3cad4 */
        grid_col = 0.36f;
    }
    if (sp.shade == 2) { /* Emissive pass: near-black stage to judge glow */
        top[0] = 0.035f; top[1] = 0.038f; top[2] = 0.045f;
        bot[0] = 0.020f; bot[1] = 0.022f; bot[2] = 0.026f;
        grid_col = 0.48f;
    }

    const bool grid_on = (sp.overlays & DF_VP_OVERLAY_GRID) != 0;
    const bool lit_floor = (sp.shade == 0 || sp.shade == 6 || sp.shade == 8 || sp.shade == 9 || sp.shade == 7 || sp.shade == 1 || sp.shade == 5);
    const float fade_r = sp.world_mode ? 6800.0f : 300.0f;
    const float minor_sp = sp.world_mode ? 64.0f : 16.0f;
    const float major_sp = sp.world_mode ? 256.0f : 64.0f;

    for (int y = 0; y < t.h; y++) {
        float ty = (float)y / (float)(t.h > 1 ? t.h - 1 : 1);
        float ndc_y = 1.0f - 2.0f * (((float)y + 0.5f) / (float)t.h);
        for (int x = 0; x < t.w; x++) {
            float ndc_x = 2.0f * (((float)x + 0.5f) / (float)t.w) - 1.0f;
            /* Backdrop gradient + soft center vignette lift */
            float vx = ndc_x * 0.75f, vy = ndc_y + 0.15f;
            float vig = clampf(1.0f - (vx * vx + vy * vy) * 0.45f, 0.0f, 1.0f);
            float c[3];
            for (int k = 0; k < 3; k++) c[k] = lerpf(top[k], bot[k], ty) + vig * (sp.is_dark ? 0.018f : 0.022f);

            Vec3 dir = v3_norm(v3_add(f, v3_add(v3_mul(r, ndc_x * tan_half * aspect), v3_mul(u, ndc_y * tan_half))));
            if (std::fabs(dir.z) > 1e-5f && sp.eye.z * dir.z < 0.0f) {
                float tt = -sp.eye.z / dir.z;
                Vec3 hit = v3_add(sp.eye, v3_mul(dir, tt));
                float rad = std::sqrt(hit.x * hit.x + hit.y * hit.y);
                if (rad < fade_r) {
                    float fade = std::pow(1.0f - rad / fade_r, 1.6f);
                    float graze = clampf(std::fabs(dir.z) * 3.5f, 0.0f, 1.0f);
                    float w_fade = fade * graze;

                    /* Subtle floor disc */
                    if (lit_floor) {
                        float lift = (sp.is_dark || sp.shade == 2) ? 0.030f : -0.022f;
                        for (int k = 0; k < 3; k++) c[k] = clampf(c[k] + lift * fade, 0.0f, 1.0f);
                    }

                    /* Soft contact shadow ONLY when real 3D geometry exists on stage */
                    if (sp.has_subject && !sp.world_mode && sp.shade != 3 && sp.shade != 4) {
                        float sx = (hit.x - sp.shadow_center.x) / sp.shadow_rx;
                        float sy = (hit.y - sp.shadow_center.y) / sp.shadow_ry;
                        float sd = sx * sx + sy * sy;
                        if (sd < 1.0f) {
                            float sh = (1.0f - sd);
                            sh = sh * sh * (sp.is_dark ? 0.55f : 0.28f);
                            for (int k = 0; k < 3; k++) c[k] *= (1.0f - sh);
                        }
                    }

                    if (grid_on && w_fade > 0.002f) {
                        float footprint = (tt * px_angle) / std::max(std::fabs(dir.z), 0.06f);
                        footprint = std::max(footprint, 1e-3f);
                        auto line_cov = [&](float coord, float spacing, float width_px) {
                            float m = std::fmod(std::fabs(coord), spacing);
                            float d = std::min(m, spacing - m);
                            return clampf(1.0f - (d / footprint - width_px * 0.5f), 0.0f, 1.0f);
                        };
                        float minor = std::max(line_cov(hit.x, minor_sp, 1.0f * ss), line_cov(hit.y, minor_sp, 1.0f * ss));
                        float major = std::max(line_cov(hit.x, major_sp, 1.3f * ss), line_cov(hit.y, major_sp, 1.3f * ss));
                        float density = clampf((minor_sp / footprint - 5.0f * ss) / (6.0f * ss), 0.0f, 1.0f);
                        float gl = std::max(minor * (sp.is_dark ? 0.10f : 0.16f) * density,
                                            major * (sp.is_dark ? 0.22f : 0.30f)) * w_fade;
                        if (sp.world_mode) {
                            float mod_grid = std::max(line_cov(hit.x, 1024.0f, 1.6f * ss), line_cov(hit.y, 1024.0f, 1.6f * ss));
                            gl = std::max(gl, mod_grid * 0.30f * w_fade);
                        }
                        for (int k = 0; k < 3; k++) c[k] = lerpf(c[k], grid_col, gl);

                        float ax = line_cov(hit.y, 1.0e6f, 1.6f * ss);
                        float ay = line_cov(hit.x, 1.0e6f, 1.6f * ss);
                        float axf = ax * 0.78f * fade;
                        float ayf = ay * 0.78f * fade;
                        if (axf > 0.0f) { c[0] = lerpf(c[0], 0.80f, axf); c[1] = lerpf(c[1], 0.25f, axf); c[2] = lerpf(c[2], 0.23f, axf); }
                        if (ayf > 0.0f) { c[0] = lerpf(c[0], 0.28f, ayf); c[1] = lerpf(c[1], 0.66f, ayf); c[2] = lerpf(c[2], 0.28f, ayf); }
                    }

                    /* In world_mode, real CSG floor / sculpted canyon terrain can dip below Z=0,
                     * so keep background ground grid depth-free to avoid z-clipping canyon valleys. */
                    if (!sp.world_mode) {
                        ClipVert gp = project_point(vp, hit, t.w, t.h);
                        if (gp.valid) t.zbuf[(size_t)y * (size_t)t.w + (size_t)x] = gp.ndc_z;
                    }
                }
            }

            float *d = &t.col[((size_t)y * (size_t)t.w + (size_t)x) * 3u];
            d[0] = c[0]; d[1] = c[1]; d[2] = c[2];
        }
    }
}

static void zone_color(unsigned char zone, float out[3])
{
    switch (zone) {
    case ZONE_HEAD:   out[0] = 0.92f; out[1] = 0.33f; out[2] = 0.30f; break;
    case ZONE_TORSO:  out[0] = 0.93f; out[1] = 0.63f; out[2] = 0.25f; break;
    case ZONE_ARMS:   out[0] = 0.35f; out[1] = 0.78f; out[2] = 0.72f; break;
    case ZONE_LEGS:   out[0] = 0.42f; out[1] = 0.58f; out[2] = 0.95f; break;
    case ZONE_WEAPON: out[0] = 0.76f; out[1] = 0.56f; out[2] = 0.93f; break;
    default:          out[0] = 0.40f; out[1] = 0.41f; out[2] = 0.44f; break;
    }
}

static inline float clip_w_at(const Mat4 &vp, Vec3 p)
{
    return vp.m[12] * p.x + vp.m[13] * p.y + vp.m[14] * p.z + vp.m[15];
}

/* Homogeneous near-plane (cw >= 0.25f) Sutherland-Hodgman triangle clipper so first-person
 * 83u Walk cameras never drop large floor, wall, or stair triangles behind the viewer. */
struct ClippedSceneVert {
    Vec3 p;
    float u, v;
};

static int clip_scene_tri_near(const Mat4 &vp, const SceneTri &tri, ClippedSceneVert out_poly[4])
{
    const float near_w = 0.25f;
    ClippedSceneVert in_v[3] = {
        {tri.p0, tri.u0, tri.v0},
        {tri.p1, tri.u1, tri.v1},
        {tri.p2, tri.u2, tri.v2}
    };
    float cw[3] = {clip_w_at(vp, tri.p0), clip_w_at(vp, tri.p1), clip_w_at(vp, tri.p2)};
    if (cw[0] >= near_w && cw[1] >= near_w && cw[2] >= near_w) {
        out_poly[0] = in_v[0]; out_poly[1] = in_v[1]; out_poly[2] = in_v[2];
        return 3;
    }
    if (cw[0] < near_w && cw[1] < near_w && cw[2] < near_w) return 0;

    int cnt = 0;
    for (int i = 0; i < 3; i++) {
        int j = (i + 1) % 3;
        bool in_i = (cw[i] >= near_w);
        bool in_j = (cw[j] >= near_w);
        if (in_i && cnt < 4) out_poly[cnt++] = in_v[i];
        if (in_i != in_j && cnt < 4) {
            float t = (near_w - cw[i]) / (cw[j] - cw[i]);
            out_poly[cnt++] = {
                v3_add(in_v[i].p, v3_mul(v3_sub(in_v[j].p, in_v[i].p), t)),
                lerpf(in_v[i].u, in_v[j].u, t),
                lerpf(in_v[i].v, in_v[j].v, t)
            };
        }
    }
    return cnt >= 3 ? cnt : 0;
}

static inline float world_brush_grid_factor(Vec3 wp, Vec3 wn, float dist_to_cam)
{
    float ax = std::fabs(wn.x), ay = std::fabs(wn.y), az = std::fabs(wn.z);
    float gu = 0.0f, gv = 0.0f;
    if (az >= ax && az >= ay) { gu = wp.x; gv = wp.y; }
    else if (ax >= ay)        { gu = wp.y; gv = wp.z; }
    else                      { gu = wp.x; gv = wp.z; }

    float fw = std::max(0.45f, dist_to_cam * 0.0028f);
    auto grid_line = [&](float coord, float sp, float thick) {
        float m = std::fmod(std::fabs(coord), sp);
        float d = std::min(m, sp - m);
        return clampf(1.0f - (d / fw - thick * 0.5f), 0.0f, 1.0f);
    };
    float fade = clampf(1.0f - dist_to_cam / 5200.0f, 0.0f, 1.0f);
    float minor_fade = clampf((64.0f / fw - 5.0f) / 8.0f, 0.0f, 1.0f) * fade;
    float g64 = std::max(grid_line(gu, 64.0f, 0.85f), grid_line(gv, 64.0f, 0.85f)) * minor_fade;
    float g256 = std::max(grid_line(gu, 256.0f, 1.15f), grid_line(gv, 256.0f, 1.15f)) * fade;
    return 1.0f - std::max(g64 * 0.13f, g256 * 0.24f);
}

static void render_scene_tris(Target &t, const Mat4 &vp, const StageParams &sp,
                              const std::vector<SceneTri> &tris)
{
    const int mode = sp.shade;
    const LightRig rig = studio_light_rig();

    for (const SceneTri &base_tri : tris) {
        bool is_helper = (base_tri.kind == SURF_COLLISION_SOLID || base_tri.kind == SURF_COLLISION_GRATE || base_tri.kind == SURF_NAVMESH);
        if (base_tri.kind == SURF_COLLISION_SOLID || base_tri.kind == SURF_COLLISION_GRATE) {
            if (mode != 3) continue;
        } else if (base_tri.kind == SURF_NAVMESH) {
            if (mode != 4) continue;
        }

        Vec3 raw_n = v3_norm(v3_cross(v3_sub(base_tri.p1, base_tri.p0), v3_sub(base_tri.p2, base_tri.p0)));
        ClippedSceneVert poly[4];
        int pcnt = clip_scene_tri_near(vp, base_tri, poly);
        if (pcnt < 3) continue;

        const bool is_world_arch = (base_tri.kind == SURF_WORLD_FLOOR || base_tri.kind == SURF_WORLD_WALL || base_tri.kind == SURF_WORLD_STAIR);
        const bool is_emissive_surf = (base_tri.kind == SURF_EMISSIVE || base_tri.kind == SURF_ALPHA_CARD ||
                                       base_tri.kind == SURF_SLAYER_VISOR || base_tri.kind == SURF_WORLD_DOORFRAME);

        for (int sub = 0; sub < pcnt - 2; sub++) {
            const ClippedSceneVert &v0 = poly[0];
            const ClippedSceneVert &v1 = poly[sub + 1];
            const ClippedSceneVert &v2 = poly[sub + 2];

            ClipVert c0 = project_point(vp, v0.p, t.w, t.h);
            ClipVert c1 = project_point(vp, v1.p, t.w, t.h);
            ClipVert c2 = project_point(vp, v2.p, t.w, t.h);
            if (!c0.valid || !c1.valid || !c2.valid) continue;

            float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
            if (std::fabs(area) < 0.25f) continue;
            bool is_backface = (area > 0.0f);
            if (is_backface && base_tri.single_sided && mode != 1 && mode != 5) {
                continue;
            }

            Vec3 wn = is_backface ? v3_mul(raw_n, -1.0f) : raw_n;
            Material mat = material_for(base_tri.kind);
            for (int k = 0; k < 3; k++) mat.emissive[k] *= sp.emissive_gain;

            int min_x = std::max(0, (int)std::floor(std::min({c0.sx, c1.sx, c2.sx})));
            int max_x = std::min(t.w - 1, (int)std::ceil(std::max({c0.sx, c1.sx, c2.sx})));
            int min_y = std::max(0, (int)std::floor(std::min({c0.sy, c1.sy, c2.sy})));
            int max_y = std::min(t.h - 1, (int)std::ceil(std::max({c0.sy, c1.sy, c2.sy})));
            if (min_x > max_x || min_y > max_y) continue;

            float inv_area = 1.0f / area;
            float ndotl_key = std::max(0.0f, v3_dot(wn, rig.key_dir));

            for (int py = min_y; py <= max_y; py++) {
                float fy = (float)py + 0.5f;
                for (int px = min_x; px <= max_x; px++) {
                    float fx = (float)px + 0.5f;
                    float w0 = ((c1.sx - fx) * (c2.sy - fy) - (c1.sy - fy) * (c2.sx - fx)) * inv_area;
                    float w1 = ((c2.sx - fx) * (c0.sy - fy) - (c2.sy - fy) * (c0.sx - fx)) * inv_area;
                    float w2 = 1.0f - w0 - w1;
                    if (w0 < -0.0001f || w1 < -0.0001f || w2 < -0.0001f) continue;

                    float z = c0.ndc_z * w0 + c1.ndc_z * w1 + c2.ndc_z * w2;
                    size_t pidx = (size_t)py * (size_t)t.w + (size_t)px;
                    if (z > t.zbuf[pidx]) continue;

                    float iw = c0.inv_w * w0 + c1.inv_w * w1 + c2.inv_w * w2;
                    float pw0 = w0, pw1 = w1, pw2 = w2;
                    if (iw > 1e-8f) {
                        pw0 = c0.inv_w * w0 / iw;
                        pw1 = c1.inv_w * w1 / iw;
                        pw2 = c2.inv_w * w2 / iw;
                    }
                    float u = v0.u * pw0 + v1.u * pw1 + v2.u * pw2;
                    float v = v0.v * pw0 + v1.v * pw1 + v2.v * pw2;

                    bool card_cut = false;
                    if (base_tri.kind == SURF_ALPHA_CARD) {
                        float cx = u - 0.5f, cy = v - 0.5f;
                        card_cut = (std::sqrt(cx * cx + cy * cy) > 0.36f);
                    }

                    float out[3] = {0.5f, 0.5f, 0.5f};
                    float alpha = 1.0f;

                    if (mode == 0) { /* Lit PBR */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        Vec3 wp = v3_add(v3_add(v3_mul(v0.p, pw0), v3_mul(v1.p, pw1)), v3_mul(v2.p, pw2));
                        Vec3 to_eye = v3_sub(sp.eye, wp);
                        float dist = std::sqrt(std::max(1e-6f, v3_dot(to_eye, to_eye)));
                        Vec3 view = v3_mul(to_eye, 1.0f / dist);
                        if (is_world_arch) {
                            Material gmat = mat;
                            float gf = world_brush_grid_factor(wp, wn, dist);
                            for (int k = 0; k < 3; k++) gmat.albedo[k] *= gf;
                            shade_lit(gmat, wn, view, rig, out);
                        } else {
                            shade_lit(mat, wn, view, rig, out);
                        }
                        if (base_tri.kind == SURF_ALPHA_CARD) {
                            float cx = u - 0.5f, cy = v - 0.5f;
                            alpha = clampf(1.0f - std::sqrt(cx * cx + cy * cy) / 0.36f, 0.0f, 1.0f) * 0.85f + 0.15f;
                        }
                    } else if (mode == 6) { /* Base Color */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        float gf = 1.0f;
                        if (is_world_arch) {
                            Vec3 wp = v3_add(v3_add(v3_mul(v0.p, pw0), v3_mul(v1.p, pw1)), v3_mul(v2.p, pw2));
                            Vec3 to_eye = v3_sub(sp.eye, wp);
                            gf = world_brush_grid_factor(wp, wn, std::sqrt(std::max(1e-6f, v3_dot(to_eye, to_eye))));
                        }
                        for (int k = 0; k < 3; k++) out[k] = to_srgb(mat.albedo[k] * gf);
                    } else if (mode == 7) { /* World Normals */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        out[0] = wn.x * 0.5f + 0.5f;
                        out[1] = wn.y * 0.5f + 0.5f;
                        out[2] = wn.z * 0.5f + 0.5f;
                    } else if (mode == 8) { /* Roughness */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        float rv = mat.rough * (0.85f + 0.15f * ndotl_key);
                        out[0] = out[1] = out[2] = rv;
                    } else if (mode == 9) { /* Hit Zones */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        float zc[3];
                        zone_color(base_tri.zone, zc);
                        float sh = 0.55f + 0.45f * ndotl_key;
                        for (int k = 0; k < 3; k++) out[k] = zc[k] * sh;
                    } else if (mode == 1) { /* Alpha & Backface */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) {
                            out[0] = 1.0f; out[1] = 0.16f; out[2] = 0.62f;
                        } else if (is_backface && base_tri.single_sided) {
                            int chk = (((px >> 2) ^ (py >> 2)) & 1);
                            out[0] = chk ? 0.13f : 0.07f;
                            out[1] = chk ? 0.84f : 0.47f;
                            out[2] = chk ? 1.00f : 0.61f;
                        } else {
                            float clay = 0.33f + ndotl_key * 0.30f;
                            out[0] = out[1] = out[2] = clay;
                        }
                    } else if (mode == 2) { /* Emissive HDR */
                        if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        if (is_emissive_surf) {
                            for (int k = 0; k < 3; k++) out[k] = to_srgb(aces_tonemap(mat.emissive[k] * 1.6f));
                        } else {
                            out[0] = 0.05f; out[1] = 0.055f; out[2] = 0.07f;
                        }
                    } else if (mode == 3) { /* Collision */
                        if (base_tri.kind == SURF_COLLISION_SOLID) {
                            out[0] = 0.88f; out[1] = 0.27f; out[2] = 0.24f; alpha = 0.40f;
                        } else if (base_tri.kind == SURF_COLLISION_GRATE) {
                            int stripe = ((px + py) >> 2) & 1;
                            out[0] = 0.18f; out[1] = stripe ? 0.85f : 0.59f; out[2] = 0.94f; alpha = 0.52f;
                        } else {
                            if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                            float ghost = 0.26f + ndotl_key * 0.22f;
                            out[0] = out[1] = out[2] = ghost;
                        }
                    } else if (mode == 4) { /* AI Nav */
                        if (base_tri.kind == SURF_NAVMESH) {
                            float edge = std::min({w0, w1, w2});
                            if (edge < 0.03f) { out[0] = 0.45f; out[1] = 0.97f; out[2] = 0.66f; alpha = 0.92f; }
                            else { out[0] = 0.19f; out[1] = 0.74f; out[2] = 0.42f; alpha = 0.50f; }
                        } else {
                            if (base_tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                            float lit = 0.30f + ndotl_key * 0.32f;
                            out[0] = 0.86f * lit; out[1] = 0.94f * lit; out[2] = 1.08f * lit;
                        }
                    } else { /* 5: UV Checker */
                        int cu = ((int)std::floor(u * 6.0f)) & 1;
                        int cv = ((int)std::floor(v * 6.0f)) & 1;
                        float shade = (cu ^ cv) ? 0.62f : 0.36f;
                        shade *= (0.6f + 0.4f * ndotl_key);
                        out[0] = shade * (0.78f + 0.22f * std::fmod(std::fabs(u), 1.0f));
                        out[1] = shade;
                        out[2] = shade * (0.78f + 0.22f * std::fmod(std::fabs(v), 1.0f));
                    }

                    if (!is_helper && alpha >= 0.99f) {
                        t.zbuf[pidx] = z;
                    }
                    t.blend(px, py, out[0], out[1], out[2], alpha);
                }
            }
        }
    }
}

static void render_wire_overlay(Target &t, const Mat4 &vp, const std::vector<SceneTri> &tris, int thick)
{
    for (const SceneTri &tri : tris) {
        if (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE || tri.kind == SURF_NAVMESH) continue;
        if (tri.edge_mask & 0x1) draw_line_3d(t, vp, tri.p0, tri.p1, 0.55f, 0.76f, 1.0f, 0.70f, thick, true);
        if (tri.edge_mask & 0x2) draw_line_3d(t, vp, tri.p1, tri.p2, 0.55f, 0.76f, 1.0f, 0.70f, thick, true);
        if (tri.edge_mask & 0x4) draw_line_3d(t, vp, tri.p2, tri.p0, 0.55f, 0.76f, 1.0f, 0.70f, thick, true);
    }
}

/* Screen-space orientation gizmo (bottom-left corner), Blender/Unreal style. */
static void render_orientation_gizmo(Target &t, const StageParams &sp, float ss)
{
    Vec3 f = v3_norm(v3_sub(sp.tgt, sp.eye));
    Vec3 r = v3_norm(v3_cross(f, v3(0.0f, 0.0f, 1.0f)));
    if (v3_dot(r, r) < 1e-6f) r = v3(1.0f, 0.0f, 0.0f);
    Vec3 u = v3_cross(r, f);
    float cx = 34.0f * ss, cy = (float)t.h - 34.0f * ss, R = 20.0f * ss;

    struct Ax { Vec3 d; float c[3]; float depth; };
    Ax axes[3] = {
        {v3(1.0f, 0.0f, 0.0f), {0.90f, 0.35f, 0.32f}, 0.0f},
        {v3(0.0f, 1.0f, 0.0f), {0.45f, 0.80f, 0.42f}, 0.0f},
        {v3(0.0f, 0.0f, 1.0f), {0.38f, 0.62f, 1.00f}, 0.0f}
    };
    for (Ax &a : axes) a.depth = v3_dot(a.d, f);
    std::sort(axes, axes + 3, [](const Ax &a, const Ax &b) { return a.depth > b.depth; });

    fill_disc(t, cx, cy, R + 8.0f * ss, 1.0f, 1.0f, 1.0f, 0.035f);
    for (const Ax &a : axes) {
        float ex = cx + v3_dot(a.d, r) * R;
        float ey = cy - v3_dot(a.d, u) * R;
        float nx = cx - v3_dot(a.d, r) * R * 0.8f;
        float ny = cy + v3_dot(a.d, u) * R * 0.8f;
        fill_disc(t, nx, ny, 2.5f * ss, a.c[0], a.c[1], a.c[2], 0.35f);
        draw_line_2d(t, cx, cy, ex, ey, 1.6f * ss, a.c[0], a.c[1], a.c[2], 0.95f);
        fill_disc(t, ex, ey, 3.6f * ss, a.c[0], a.c[1], a.c[2], 1.0f);
    }
}

/* -------------------------------------------------------------------------
 * Interactive spatial gizmo layer: 3-axis translate triads, 3-plane wound-sphere rings
 * with a radius handle, and editorBounds mins/maxs corner handles.
 * ------------------------------------------------------------------------- */

static const float kAxisCol[3][3] = {
    {0.878f, 0.353f, 0.306f},   /* X #e05a4e */
    {0.373f, 0.722f, 0.396f},   /* Y #5fb865 */
    {0.290f, 0.620f, 1.000f}    /* Z #4a9eff */
};
static const float kGold[3] = {0.941f, 0.776f, 0.329f};       /* #f0c654 hovered / active */
static const float kBoundsCol[3] = {0.910f, 0.750f, 0.290f};
static const float kHandleWhite[3] = {0.930f, 0.940f, 0.960f};
static const float kHandleGrey[3] = {0.620f, 0.640f, 0.680f};

static inline bool gizmo_is_point(const DfVpGizmo &g) { return g.kind != "editor_bounds"; }

static float screen_dist_seg(float px, float py, float ax, float ay, float bx, float by)
{
    float dx = bx - ax, dy = by - ay;
    float l2 = dx * dx + dy * dy;
    float k = (l2 > 1e-6f) ? clampf(((px - ax) * dx + (py - ay) * dy) / l2, 0.0f, 1.0f) : 0.0f;
    float qx = ax + dx * k - px, qy = ay + dy * k - py;
    return std::sqrt(qx * qx + qy * qy);
}

static bool handle_lit(const DfUiApp *app, int gizmo, int handle)
{
    if (!app) return false;
    if (app->vp_drag.active) return app->vp_drag.gizmo == gizmo && app->vp_drag.handle == handle;
    return app->vp_hover_gizmo == gizmo && app->vp_hover_handle == handle;
}

/* Radius handle sits on the sphere silhouette toward screen-right. */
static Vec3 radius_handle_point(const StageCam &sc, const DfVpGizmo &g)
{
    Vec3 f, r, u;
    stage_basis(sc, f, r, u);
    return v3_add(v3_from(g.pos), v3_mul(r, g.radius));
}

static void draw_ring(Target &t, const Mat4 &vp, Vec3 c, Vec3 a, Vec3 b, float rad,
                      const float col[3], float alpha, int thick)
{
    const int segs = 64;
    Vec3 prev = v3_add(c, v3_mul(a, rad));
    for (int i = 1; i <= segs; i++) {
        float ang = (float)i / (float)segs * 6.2831853f;
        Vec3 p = v3_add(c, v3_add(v3_mul(a, std::cos(ang) * rad), v3_mul(b, std::sin(ang) * rad)));
        draw_line_3d(t, vp, prev, p, col[0], col[1], col[2], alpha, thick, false);
        prev = p;
    }
}

static void draw_handle_dot(Target &t, const Mat4 &vp, Vec3 p, float rad_px, const float col[3], float ss)
{
    ClipVert c = project_point(vp, p, t.w, t.h);
    if (!c.valid) return;
    fill_disc(t, c.sx, c.sy, rad_px + 1.4f * ss, 0.06f, 0.07f, 0.08f, 0.55f);
    fill_disc(t, c.sx, c.sy, rad_px, col[0], col[1], col[2], 1.0f);
}

static void render_gizmo_layer(Target &t, const Mat4 &vp, const StageCam &sc, const df_viewport_camera_t &cam,
                               int base_h, float ss, const DfUiApp *app, unsigned overlays, int shade,
                               Vec3 scene_min, Vec3 scene_max)
{
    const int thin = std::max(1, (int)(ss + 0.5f));
    if (overlays & DF_VP_OVERLAY_BOUNDS) {
        Vec3 bmin = scene_min, bmax = scene_max;
        int bi = -1;
        if (app) {
            for (size_t i = 0; i < app->vp_gizmos.size(); i++) {
                if (app->vp_gizmos[i].kind == "editor_bounds") {
                    bi = (int)i;
                    bmin = v3_from(app->vp_gizmos[i].pos);
                    bmax = v3_from(app->vp_gizmos[i].ext);
                    break;
                }
            }
        }
        draw_wire_aabb(t, vp, bmin, bmax, kBoundsCol[0], kBoundsCol[1], kBoundsCol[2], 0.85f, thin);
        if (bi >= 0) {
            for (int c = 0; c < 2; c++) {
                int handle = (c == 0) ? DF_VP_HANDLE_BOUNDS_MIN : DF_VP_HANDLE_BOUNDS_MAX;
                bool lit = handle_lit(app, bi, handle);
                draw_handle_dot(t, vp, c == 0 ? bmin : bmax, (lit ? 5.2f : 3.8f) * ss, lit ? kGold : kBoundsCol, ss);
            }
        }
    }
    if (!app) return;

    for (size_t i = 0; i < app->vp_gizmos.size(); i++) {
        const DfVpGizmo &g = app->vp_gizmos[i];
        if (!gizmo_is_point(g) || !df_ui_viewport_gizmo_visible(g, overlays, shade)) continue;
        const int gi = (int)i;
        const bool sel = (app->vp_selected == gi);
        const Vec3 o = v3_from(g.pos);

        if (g.kind == "wound_sphere" && g.radius > 0.0f) {
            bool lit = handle_lit(app, gi, DF_VP_HANDLE_RADIUS);
            int thick = std::max(1, (int)(ss * (lit ? 1.7f : 1.0f) + 0.5f));
            float alpha = sel ? 0.95f : 0.80f;
            draw_ring(t, vp, o, axis_unit(0), axis_unit(1), g.radius, lit ? kGold : kAxisCol[2], alpha, thick);
            draw_ring(t, vp, o, axis_unit(0), axis_unit(2), g.radius, lit ? kGold : kAxisCol[1], alpha, thick);
            draw_ring(t, vp, o, axis_unit(1), axis_unit(2), g.radius, lit ? kGold : kAxisCol[0], alpha, thick);
            Vec3 hp = radius_handle_point(sc, g);
            draw_line_3d(t, vp, o, hp, 0.85f, 0.87f, 0.90f, 0.45f, thin, false);
            draw_handle_dot(t, vp, hp, (lit ? 5.0f : 3.6f) * ss, lit ? kGold : kHandleWhite, ss);
        }

        float len = df_ui_viewport_handle_len(cam, base_h, g.pos, sel);
        for (int a = 0; a < 3; a++) {
            bool lit = handle_lit(app, gi, DF_VP_HANDLE_AXIS_X + a);
            const float *col = lit ? kGold : kAxisCol[a];
            int thick = std::max(1, (int)(((sel ? 2.0f : 1.4f) + (lit ? 1.0f : 0.0f)) * ss + 0.5f));
            Vec3 tip = v3_add(o, v3_mul(axis_unit(a), len));
            draw_line_3d(t, vp, o, tip, col[0], col[1], col[2], sel ? 1.0f : 0.85f, thick, false);
            ClipVert ct = project_point(vp, tip, t.w, t.h);
            if (ct.valid) {
                fill_disc(t, ct.sx, ct.sy, ((sel ? 3.4f : 2.6f) + (lit ? 1.2f : 0.0f)) * ss, col[0], col[1], col[2], 1.0f);
            }
        }
        bool clit = handle_lit(app, gi, DF_VP_HANDLE_CENTER);
        draw_handle_dot(t, vp, o, (sel ? 3.4f : 2.6f) * ss, clit ? kGold : (sel ? kHandleWhite : kHandleGrey), ss);
    }
}

static DfVpPose resolve_pose(const DfUiApp *app, float time_s, bool weapon)
{
    if (app && app->vp_total_frames > 0) {
        return df_ui_viewport_pose_at(df_ui_viewport_frame_phase(app->vp_frame, app->vp_total_frames), weapon, true);
    }
    (void)time_s;
    return DfVpPose();
}

static void downsample_to_rgba(const Target &t, int ss, int w, int h, uint8_t *rgba)
{
    const float inv = 1.0f / (float)(ss * ss);
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            float acc[3] = {0.0f, 0.0f, 0.0f};
            for (int sy = 0; sy < ss; sy++) {
                const float *row = &t.col[((size_t)(y * ss + sy) * (size_t)t.w + (size_t)(x * ss)) * 3u];
                for (int sx = 0; sx < ss; sx++) {
                    acc[0] += row[sx * 3 + 0];
                    acc[1] += row[sx * 3 + 1];
                    acc[2] += row[sx * 3 + 2];
                }
            }
            uint8_t *d = rgba + ((size_t)y * (size_t)w + (size_t)x) * 4u;
            d[0] = (uint8_t)clampf(acc[0] * inv * 255.0f + 0.5f, 0.0f, 255.0f);
            d[1] = (uint8_t)clampf(acc[1] * inv * 255.0f + 0.5f, 0.0f, 255.0f);
            d[2] = (uint8_t)clampf(acc[2] * inv * 255.0f + 0.5f, 0.0f, 255.0f);
            d[3] = 255;
        }
    }
}

/* -------------------------------------------------------------------------
 * Phase 7: 3D World CSG, Heightfield Terrain, Volumes, AAS2 Navmesh,
 * Parabolic Traversal Arcs, Scale Mannequins, 6-Face Extrusion & Composer FX
 * ------------------------------------------------------------------------- */

static bool asset_is_world_doc(const std::string &asset)
{
    if (asset == "__world__") return true;
    std::string low = asset;
    for (char &c : low) c = (char)std::tolower((unsigned char)c);
    if (low.find(".world.json") != std::string::npos) return true;
    if (low.size() > 4 && low.compare(low.size() - 4, 4, ".map") == 0) return true;
    return false;
}

static bool is_world_stage_active(const DfUiApp *app, const std::string &target_asset)
{
    if (app && app->vp_world.active) return true;
    return asset_is_world_doc(target_asset);
}

/* Depth-tested translucent triangle (tests zbuf without writing zbuf). */
static void render_translucent_tri(Target &t, const Mat4 &vp, Vec3 p0, Vec3 p1, Vec3 p2,
                                   float cr, float cg, float cb, float ca)
{
    if (ca <= 0.005f) return;
    SceneTri dummy = {p0, p1, p2, 0, 0, 1, 0, 1, 1, SURF_NAVMESH, false, 0x7, ZONE_NONE};
    ClippedSceneVert poly[4];
    int pcnt = clip_scene_tri_near(vp, dummy, poly);
    if (pcnt < 3) return;

    for (int sub = 0; sub < pcnt - 2; sub++) {
        ClipVert c0 = project_point(vp, poly[0].p, t.w, t.h);
        ClipVert c1 = project_point(vp, poly[sub + 1].p, t.w, t.h);
        ClipVert c2 = project_point(vp, poly[sub + 2].p, t.w, t.h);
        if (!c0.valid || !c1.valid || !c2.valid) continue;

        float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
        if (std::fabs(area) < 0.25f) continue;
        float inv_area = 1.0f / area;

        int min_x = std::max(0, (int)std::floor(std::min({c0.sx, c1.sx, c2.sx})));
        int max_x = std::min(t.w - 1, (int)std::ceil(std::max({c0.sx, c1.sx, c2.sx})));
        int min_y = std::max(0, (int)std::floor(std::min({c0.sy, c1.sy, c2.sy})));
        int max_y = std::min(t.h - 1, (int)std::ceil(std::max({c0.sy, c1.sy, c2.sy})));
        for (int py = min_y; py <= max_y; py++) {
            float fy = (float)py + 0.5f;
            for (int px = min_x; px <= max_x; px++) {
                float fx = (float)px + 0.5f;
                float w0 = ((c1.sx - fx) * (c2.sy - fy) - (c1.sy - fy) * (c2.sx - fx)) * inv_area;
                float w1 = ((c2.sx - fx) * (c0.sy - fy) - (c2.sy - fy) * (c0.sx - fx)) * inv_area;
                float w2 = 1.0f - w0 - w1;
                if (w0 < -0.0001f || w1 < -0.0001f || w2 < -0.0001f) continue;
                float z = c0.ndc_z * w0 + c1.ndc_z * w1 + c2.ndc_z * w2 - 0.0004f;
                if (z <= t.zbuf[(size_t)py * (size_t)t.w + (size_t)px]) {
                    t.blend(px, py, cr, cg, cb, ca);
                }
            }
        }
    }
}

static void render_translucent_quad(Target &t, const Mat4 &vp, Vec3 a, Vec3 b, Vec3 c, Vec3 d,
                                    float cr, float cg, float cb, float ca)
{
    render_translucent_tri(t, vp, a, b, c, cr, cg, cb, ca);
    render_translucent_tri(t, vp, a, c, d, cr, cg, cb, ca);
}

static void render_translucent_aabb(Target &t, const Mat4 &vp, Vec3 mn, Vec3 mx,
                                    float cr, float cg, float cb, float fill_a, float wire_a, int thick)
{
    Vec3 c000 = {mn.x, mn.y, mn.z}, c100 = {mx.x, mn.y, mn.z};
    Vec3 c110 = {mx.x, mx.y, mn.z}, c010 = {mn.x, mx.y, mn.z};
    Vec3 c001 = {mn.x, mn.y, mx.z}, c101 = {mx.x, mn.y, mx.z};
    Vec3 c111 = {mx.x, mx.y, mx.z}, c011 = {mn.x, mx.y, mx.z};
    if (fill_a > 0.005f) {
        render_translucent_quad(t, vp, c100, c110, c111, c101, cr, cg, cb, fill_a);
        render_translucent_quad(t, vp, c010, c000, c001, c011, cr, cg, cb, fill_a);
        render_translucent_quad(t, vp, c110, c010, c011, c111, cr, cg, cb, fill_a);
        render_translucent_quad(t, vp, c000, c100, c101, c001, cr, cg, cb, fill_a);
        render_translucent_quad(t, vp, c001, c101, c111, c011, cr, cg, cb, fill_a * 1.15f);
        render_translucent_quad(t, vp, c010, c110, c100, c000, cr, cg, cb, fill_a * 0.85f);
    }
    draw_wire_aabb(t, vp, mn, mx, cr, cg, cb, wire_a, thick);
}

static void draw_arrow_3d(Target &t, const Mat4 &vp, Vec3 a, Vec3 b,
                          float cr, float cg, float cb, float ca,
                          int thick, float head_len, bool depth_test)
{
    draw_line_3d(t, vp, a, b, cr, cg, cb, ca, thick, depth_test);
    Vec3 ab = v3_sub(b, a);
    float len = std::sqrt(v3_dot(ab, ab));
    if (len < 1e-3f) return;
    Vec3 dir = v3_mul(ab, 1.0f / len);
    Vec3 up = (std::fabs(dir.z) < 0.92f) ? v3(0.0f, 0.0f, 1.0f) : v3(1.0f, 0.0f, 0.0f);
    Vec3 side1 = v3_norm(v3_cross(dir, up));
    Vec3 side2 = v3_cross(dir, side1);
    float hl = std::min(head_len, len * 0.48f);
    float hw = hl * 0.46f;
    Vec3 base = v3_sub(b, v3_mul(dir, hl));
    draw_line_3d(t, vp, b, v3_add(base, v3_mul(side1, hw)), cr, cg, cb, ca, thick, depth_test);
    draw_line_3d(t, vp, b, v3_sub(base, v3_mul(side1, hw)), cr, cg, cb, ca, thick, depth_test);
    draw_line_3d(t, vp, b, v3_add(base, v3_mul(side2, hw)), cr, cg, cb, ca, thick, depth_test);
    draw_line_3d(t, vp, b, v3_sub(base, v3_mul(side2, hw)), cr, cg, cb, ca, thick, depth_test);
}

static void draw_horiz_circle_3d(Target &t, const Mat4 &vp, Vec3 center, float radius,
                                 float cr, float cg, float cb, float ca, int thick,
                                 bool depth_test, int segs = 40)
{
    if (radius <= 0.25f) return;
    Vec3 prev = {center.x + radius, center.y, center.z};
    for (int i = 1; i <= segs; i++) {
        float ang = ((float)i / (float)segs) * 6.2831853f;
        Vec3 cur = {center.x + std::cos(ang) * radius, center.y + std::sin(ang) * radius, center.z};
        draw_line_3d(t, vp, prev, cur, cr, cg, cb, ca, thick, depth_test);
        prev = cur;
    }
}

struct Aabb3 {
    Vec3 mn, mx;
};

static bool aabb_overlaps(const Aabb3 &a, const Aabb3 &b)
{
    return a.mn.x < b.mx.x - 0.5f && a.mx.x > b.mn.x + 0.5f &&
           a.mn.y < b.mx.y - 0.5f && a.mx.y > b.mn.y + 0.5f &&
           a.mn.z < b.mx.z - 0.5f && a.mx.z > b.mn.z + 0.5f;
}

/* Push a solid box while optionally carving up to 1 doorway/subtract opening cleanly into 4 sub-boxes. */
static void push_carved_wall_box(std::vector<SceneTri> &tris, Aabb3 box,
                                 const std::vector<Aabb3> &carvers, size_t idx, SurfKind kind)
{
    if (box.mx.x - box.mn.x < 1.0f || box.mx.y - box.mn.y < 1.0f || box.mx.z - box.mn.z < 1.0f) return;
    for (size_t i = idx; i < carvers.size(); i++) {
        const Aabb3 &c = carvers[i];
        if (!aabb_overlaps(box, c)) continue;
        float ix0 = std::max(box.mn.x, c.mn.x), ix1 = std::min(box.mx.x, c.mx.x);
        float iy0 = std::max(box.mn.y, c.mn.y), iy1 = std::min(box.mx.y, c.mx.y);
        float iz0 = std::max(box.mn.z, c.mn.z), iz1 = std::min(box.mx.z, c.mx.z);
        if (ix0 > box.mn.x + 0.5f)
            push_carved_wall_box(tris, {box.mn, {ix0, box.mx.y, box.mx.z}}, carvers, i + 1, kind);
        if (ix1 < box.mx.x - 0.5f)
            push_carved_wall_box(tris, {{ix1, box.mn.y, box.mn.z}, box.mx}, carvers, i + 1, kind);
        if (iy0 > box.mn.y + 0.5f)
            push_carved_wall_box(tris, {{ix0, box.mn.y, box.mn.z}, {ix1, iy0, box.mx.z}}, carvers, i + 1, kind);
        if (iy1 < box.mx.y - 0.5f)
            push_carved_wall_box(tris, {{ix0, iy1, box.mn.z}, {ix1, box.mx.y, box.mx.z}}, carvers, i + 1, kind);
        if (iz0 > box.mn.z + 0.5f)
            push_carved_wall_box(tris, {{ix0, iy0, box.mn.z}, {ix1, iy1, iz0}}, carvers, i + 1, kind);
        if (iz1 < box.mx.z - 0.5f)
            push_carved_wall_box(tris, {{ix0, iy0, iz1}, {ix1, iy1, box.mx.z}}, carvers, i + 1, kind);
        return;
    }
    push_box(tris, box.mn, box.mx, kind, 1.0f);
}

static void push_doorway_frame(std::vector<SceneTri> &tris, Vec3 mn, Vec3 mx)
{
    float dx = mx.x - mn.x, dy = mx.y - mn.y;
    float post = 24.0f, lintel = 28.0f;
    if (dx >= dy) {
        push_box(tris, mn, {mn.x + post, mx.y, mx.z}, SURF_WORLD_DOORFRAME, 1.0f);
        push_box(tris, {mx.x - post, mn.y, mn.z}, mx, SURF_WORLD_DOORFRAME, 1.0f);
        push_box(tris, {mn.x, mn.y - 4.0f, mx.z - lintel}, {mx.x, mx.y + 4.0f, mx.z + 8.0f}, SURF_WORLD_DOORFRAME, 1.0f);
    } else {
        push_box(tris, mn, {mx.x, mn.y + post, mx.z}, SURF_WORLD_DOORFRAME, 1.0f);
        push_box(tris, {mn.x, mx.y - post, mn.z}, mx, SURF_WORLD_DOORFRAME, 1.0f);
        push_box(tris, {mn.x - 4.0f, mn.y, mx.z - lintel}, {mx.x + 4.0f, mx.y, mx.z + 8.0f}, SURF_WORLD_DOORFRAME, 1.0f);
    }
}

static void push_ramp_wedge(std::vector<SceneTri> &tris, Vec3 mn, Vec3 mx, const std::string &dir, SurfKind kind)
{
    /* Ramp rises from mn.z to mx.z along dir (+x, -x, +y, -y) */
    Vec3 b00 = {mn.x, mn.y, mn.z}, b10 = {mx.x, mn.y, mn.z};
    Vec3 b11 = {mx.x, mx.y, mn.z}, b01 = {mn.x, mx.y, mn.z};
    Vec3 t0, t1, lo0, lo1, hi_b0, hi_b1;
    if (dir == "-x") {
        t0 = {mn.x, mn.y, mx.z}; t1 = {mn.x, mx.y, mx.z};
        lo0 = b10; lo1 = b11; hi_b0 = b00; hi_b1 = b01;
    } else if (dir == "+y") {
        t0 = {mx.x, mx.y, mx.z}; t1 = {mn.x, mx.y, mx.z};
        lo0 = b10; lo1 = b00; hi_b0 = b11; hi_b1 = b01;
    } else if (dir == "-y") {
        t0 = {mn.x, mn.y, mx.z}; t1 = {mx.x, mn.y, mx.z};
        lo0 = b01; lo1 = b11; hi_b0 = b00; hi_b1 = b10;
    } else { /* +x */
        t0 = {mx.x, mx.y, mx.z}; t1 = {mx.x, mn.y, mx.z};
        lo0 = b01; lo1 = b00; hi_b0 = b11; hi_b1 = b10;
    }
    /* Sloped top deck, bottom, high vertical back, and 2 triangular side walls */
    push_quad(tris, lo1, hi_b1, t1, lo0, kind, false, 1.0f);
    push_quad(tris, lo1, t1, t0, lo0, kind, false, 1.0f);
    push_quad(tris, b01, b11, b10, b00, kind, false, 1.0f);
    push_quad(tris, hi_b0, hi_b1, t1, t0, kind, false, 1.0f);
    tris.push_back({lo0, hi_b0, t0, 0, 0, 1, 0, 1, 1, kind, false, 0x7, g_zone});
    tris.push_back({lo1, t1, hi_b1, 0, 0, 1, 1, 1, 0, kind, false, 0x7, g_zone});
}

static void push_cylinder_prism(std::vector<SceneTri> &tris, Vec3 mn, Vec3 mx, SurfKind kind, int sides = 12)
{
    float cx = (mn.x + mx.x) * 0.5f, cy = (mn.y + mx.y) * 0.5f;
    float rx = std::max(4.0f, (mx.x - mn.x) * 0.5f);
    float ry = std::max(4.0f, (mx.y - mn.y) * 0.5f);
    for (int i = 0; i < sides; i++) {
        float a0 = ((float)i / (float)sides) * 6.2831853f;
        float a1 = ((float)(i + 1) / (float)sides) * 6.2831853f;
        Vec3 p0b = {cx + std::cos(a0) * rx, cy + std::sin(a0) * ry, mn.z};
        Vec3 p1b = {cx + std::cos(a1) * rx, cy + std::sin(a1) * ry, mn.z};
        Vec3 p1t = {p1b.x, p1b.y, mx.z};
        Vec3 p0t = {p0b.x, p0b.y, mx.z};
        push_quad(tris, p0b, p1b, p1t, p0t, kind, true, 1.0f);
        tris.push_back({{cx, cy, mx.z}, p0t, p1t, 0.5f, 0.5f, 0.0f, 0.0f, 1.0f, 0.0f, kind, true, 0x2, g_zone});
        tris.push_back({{cx, cy, mn.z}, p1b, p0b, 0.5f, 0.5f, 1.0f, 0.0f, 0.0f, 0.0f, kind, true, 0x2, g_zone});
    }
}

/* DOOM Slayer 56x56x92u scale mannequin with glowing 83u eye-level visor bar */
static void push_slayer_mannequin(std::vector<SceneTri> &tris, Vec3 origin, float yaw_deg)
{
    const float rad = yaw_deg * (3.1415926535f / 180.0f);
    const float ca = std::cos(rad), sa = std::sin(rad);
    auto xform = [&](Vec3 p) -> Vec3 {
        return {
            origin.x + p.x * ca - p.y * sa,
            origin.y + p.x * sa + p.y * ca,
            origin.z + p.z
        };
    };
    auto push_rot_box = [&](Vec3 mn, Vec3 mx, SurfKind kind, unsigned char zone) {
        g_zone = zone;
        Vec3 c[8] = {
            xform({mn.x, mn.y, mn.z}), xform({mx.x, mn.y, mn.z}),
            xform({mx.x, mx.y, mn.z}), xform({mn.x, mx.y, mn.z}),
            xform({mn.x, mn.y, mx.z}), xform({mx.x, mn.y, mx.z}),
            xform({mx.x, mx.y, mx.z}), xform({mn.x, mx.y, mx.z})
        };
        push_quad(tris, c[1], c[2], c[6], c[5], kind, true, 1.0f);
        push_quad(tris, c[3], c[0], c[4], c[7], kind, true, 1.0f);
        push_quad(tris, c[2], c[3], c[7], c[6], kind, true, 1.0f);
        push_quad(tris, c[0], c[1], c[5], c[4], kind, true, 1.0f);
        push_quad(tris, c[4], c[5], c[6], c[7], kind, true, 1.0f);
        push_quad(tris, c[3], c[2], c[1], c[0], kind, true, 1.0f);
    };

    /* 56x56x92u Praetor armored Slayer proportions, eye visor centered at exact Z = 83.0u */
    push_rot_box({-9.0f, -15.0f, 0.0f},  {11.0f, -4.0f, 42.0f}, SURF_SLAYER_PRAETOR, ZONE_LEGS);
    push_rot_box({-9.0f,   4.0f, 0.0f},  {11.0f, 15.0f, 42.0f}, SURF_SLAYER_PRAETOR, ZONE_LEGS);
    push_rot_box({-12.0f, -18.0f, 42.0f}, {13.0f, 18.0f, 73.0f}, SURF_SLAYER_PRAETOR, ZONE_TORSO);
    push_rot_box({-10.0f, -26.0f, 44.0f}, {10.0f, -18.0f, 71.0f}, SURF_SLAYER_PRAETOR, ZONE_ARMS);
    push_rot_box({-10.0f,  18.0f, 44.0f}, {10.0f,  26.0f, 71.0f}, SURF_SLAYER_PRAETOR, ZONE_ARMS);
    push_rot_box({-9.0f,  -9.0f,  73.0f}, {10.0f,  9.0f,  92.0f}, SURF_SLAYER_PRAETOR, ZONE_HEAD);
    /* Bright 83u eye-level Praetor visor bar */
    push_rot_box({9.5f,   -7.5f,  80.5f}, {12.5f,  7.5f,  85.5f}, SURF_SLAYER_VISOR, ZONE_HEAD);
    g_zone = ZONE_NONE;
}

static void push_monster_hull_mannequin(std::vector<SceneTri> &tris, Vec3 origin,
                                        float radius, float height, SurfKind kind)
{
    g_zone = ZONE_TORSO;
    push_cylinder_prism(tris,
                        {origin.x - radius * 0.72f, origin.y - radius * 0.72f, origin.z},
                        {origin.x + radius * 0.72f, origin.y + radius * 0.72f, origin.z + height * 0.82f},
                        kind, 10);
    g_zone = ZONE_HEAD;
    push_cylinder_prism(tris,
                        {origin.x - radius * 0.38f, origin.y - radius * 0.38f, origin.z + height * 0.80f},
                        {origin.x + radius * 0.42f, origin.y + radius * 0.38f, origin.z + height},
                        kind, 8);
    g_zone = ZONE_NONE;
}

static void build_world_stage_scene(DfUiApp *app, std::vector<SceneTri> &tris,
                                    Vec3 &out_min, Vec3 &out_max)
{
    tris.clear();
    out_min = {-1024.0f, -1024.0f, 0.0f};
    out_max = {1024.0f, 1024.0f, 320.0f};
    if (!app) return;

    const DfVpWorldScene &ws = app->vp_world;
    tris.reserve(1024);

    /* Collect carver AABBs from subtract brushes and doorway_512x256 portals */
    std::vector<Aabb3> carvers;
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.hidden) continue;
        if (b.shape == "subtract" || b.shape == "subtract_carver" ||
            b.shape == "doorway_512x256" || b.shape == "doorway") {
            Vec3 mn = v3_from(b.mins), mx = v3_from(b.maxs);
            /* Expand slightly along thinner horizontal dimension so doorway cuts clean through walls */
            if ((mx.x - mn.x) < (mx.y - mn.y)) { mn.x -= 16.0f; mx.x += 16.0f; }
            else                               { mn.y -= 16.0f; mx.y += 16.0f; }
            carvers.push_back({mn, mx});
        }
    }
    std::vector<Aabb3> terrain_cutouts;
    for (const DfVpTerrainPatch &tp : ws.terrains) {
        terrain_cutouts.push_back({
            {tp.origin[0], tp.origin[1], -8192.0f},
            {tp.origin[0] + tp.size[0], tp.origin[1] + tp.size[1], 8192.0f}
        });
    }

    bool any_bounds = false;
    auto grow_bounds = [&](Vec3 p) {
        if (!any_bounds) { out_min = p; out_max = p; any_bounds = true; return; }
        out_min.x = std::min(out_min.x, p.x); out_max.x = std::max(out_max.x, p.x);
        out_min.y = std::min(out_min.y, p.y); out_max.y = std::max(out_max.y, p.y);
        out_min.z = std::min(out_min.z, p.z); out_max.z = std::max(out_max.z, p.z);
    };

    g_zone = ZONE_NONE;
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.hidden) continue;
        Vec3 mn = v3_from(b.mins), mx = v3_from(b.maxs);
        grow_bounds(mn);
        grow_bounds(mx);

        if (!b.custom_tris.empty()) {
            SurfKind sk = (b.shape == "stairs" || b.shape == "ramp") ? SURF_WORLD_STAIR
                        : (b.shape.find("doorway") != std::string::npos ? SURF_WORLD_DOORFRAME : SURF_WORLD_WALL);
            for (const DfVpRawTri &rt : b.custom_tris) {
                Vec3 p0 = v3_from(rt.p0), p1 = v3_from(rt.p1), p2 = v3_from(rt.p2);
                Vec3 n = v3_norm(v3_cross(v3_sub(p1, p0), v3_sub(p2, p0)));
                if (b.shape == "hollow_room") {
                    float min_tz = std::min({p0.z, p1.z, p2.z});
                    float max_tz = std::max({p0.z, p1.z, p2.z});
                    if (n.z > 0.7f && min_tz >= mx.z - 4.0f) continue; /* keep exterior orbit/top unobstructed */
                    if (!terrain_cutouts.empty() && std::fabs(n.z) > 0.7f && max_tz <= mn.z + 4.0f) {
                        Vec3 tc = v3_mul(v3_add(p0, v3_add(p1, p2)), 1.0f / 3.0f);
                        bool over_terrain = false;
                        for (const Aabb3 &cb : terrain_cutouts) {
                            if (tc.x > cb.mn.x && tc.x < cb.mx.x && tc.y > cb.mn.y && tc.y < cb.mx.y) {
                                over_terrain = true;
                                break;
                            }
                        }
                        if (over_terrain) continue;
                    }
                }
                SurfKind tk = (n.z > 0.7f && sk == SURF_WORLD_WALL) ? SURF_WORLD_FLOOR : sk;
                tris.push_back({p0, p1, p2, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, tk, true, 0x7, ZONE_NONE});
            }
            continue;
        }

        if (b.shape == "subtract" || b.shape == "subtract_carver") {
            continue;
        } else if (b.shape == "doorway_512x256" || b.shape == "doorway") {
            if (ws.scale_flags.doorways) push_doorway_frame(tris, mn, mx);
        } else if (b.shape == "hollow_room") {
            float t = std::clamp(b.wall_thickness, 8.0f, 256.0f);
            /* Floor slab (carved around sculpted terrain patches so lava trenches & valleys remain exposed) */
            push_carved_wall_box(tris, {{mn.x, mn.y, mn.z - t}, {mx.x, mx.y, mn.z}}, terrain_cutouts, 0, SURF_WORLD_FLOOR);
            /* 4 perimeter walls carved by doorways / subtract brushes */
            push_carved_wall_box(tris, {{mx.x - t, mn.y, mn.z}, {mx.x, mx.y, mx.z}}, carvers, 0, SURF_WORLD_WALL);
            push_carved_wall_box(tris, {{mn.x, mn.y, mn.z}, {mn.x + t, mx.y, mx.z}}, carvers, 0, SURF_WORLD_WALL);
            push_carved_wall_box(tris, {{mn.x + t, mx.y - t, mn.z}, {mx.x - t, mx.y, mx.z}}, carvers, 0, SURF_WORLD_WALL);
            push_carved_wall_box(tris, {{mn.x + t, mn.y, mn.z}, {mx.x - t, mn.y + t, mx.z}}, carvers, 0, SURF_WORLD_WALL);
            /* Single-sided inward-facing (-Z) ceiling: visible looking up in 83u Walk mode,
             * automatically culled from exterior perspective/top orbit cameras so interior is unobstructed! */
            push_quad(tris,
                      {mn.x + t, mx.y - t, mx.z},
                      {mx.x - t, mx.y - t, mx.z},
                      {mx.x - t, mn.y + t, mx.z},
                      {mn.x + t, mn.y + t, mx.z},
                      SURF_WORLD_WALL, true, 1.0f);
        } else if (b.shape == "stairs") {
            float total_h = std::max(8.0f, mx.z - mn.z);
            int min_steps = std::max(2, (int)std::ceil(total_h / DF_DOOM_PLAYER_MAX_STEP));
            int steps = std::max(b.step_count > 0 ? b.step_count : min_steps, min_steps);
            float sh = total_h / (float)steps;
            for (int s = 0; s < steps; s++) {
                float f0 = (float)s / (float)steps;
                float f1 = (float)(s + 1) / (float)steps;
                Vec3 smn = mn, smx = mx;
                smn.z = mn.z;
                smx.z = mn.z + sh * (float)(s + 1);
                if (b.dir == "-x")      { smn.x = lerpf(mx.x, mn.x, f1); smx.x = lerpf(mx.x, mn.x, f0); }
                else if (b.dir == "+y") { smn.y = lerpf(mn.y, mx.y, f0); smx.y = lerpf(mn.y, mx.y, f1); }
                else if (b.dir == "-y") { smn.y = lerpf(mx.y, mn.y, f1); smx.y = lerpf(mx.y, mn.y, f0); }
                else                    { smn.x = lerpf(mn.x, mx.x, f0); smx.x = lerpf(mn.x, mx.x, f1); }
                push_box(tris, smn, smx, SURF_WORLD_STAIR, 1.0f);
            }
        } else if (b.shape == "ramp") {
            push_ramp_wedge(tris, mn, mx, b.dir, SURF_WORLD_STAIR);
        } else if (b.shape == "cylinder" || b.shape == "arch") {
            if (b.shape == "arch") {
                float pw = std::min(48.0f, (mx.x - mn.x) * 0.25f);
                push_cylinder_prism(tris, mn, {mn.x + pw, mx.y, mx.z * 0.8f + mn.z * 0.2f}, SURF_WORLD_WALL, 10);
                push_cylinder_prism(tris, {mx.x - pw, mn.y, mn.z}, {mx.x, mx.y, mx.z * 0.8f + mn.z * 0.2f}, SURF_WORLD_WALL, 10);
                push_box(tris, {mn.x, mn.y, mx.z * 0.78f + mn.z * 0.22f}, mx, SURF_WORLD_STAIR, 1.0f);
            } else {
                push_cylinder_prism(tris, mn, mx, SURF_WORLD_WALL, 12);
            }
        } else {
            SurfKind bk = ((mx.z - mn.z) <= 36.0f && (mx.x - mn.x) >= 192.0f && (mx.y - mn.y) >= 192.0f)
                        ? SURF_WORLD_FLOOR : SURF_WORLD_WALL;
            push_carved_wall_box(tris, {mn, mx}, carvers, 0, bk);
        }
    }

    /* DOOM 2016 Scale Reference Mannequins (authored scale_refs + toolbar scale_flags) */
    bool drew_slayer = false, drew_m48 = false, drew_m96 = false, drew_m128 = false;
    for (const DfVpScaleRef &sr : ws.scale_refs) {
        Vec3 p = v3_from(sr.pos);
        if (sr.kind.find("slayer") != std::string::npos || sr.kind.find("player") != std::string::npos) {
            if (ws.scale_flags.slayer) { push_slayer_mannequin(tris, p, sr.yaw_deg); drew_slayer = true; }
        } else if (sr.kind == "monster48") {
            if (ws.scale_flags.monster48) { push_monster_hull_mannequin(tris, p, 24.0f, 80.0f, SURF_HULL_M48); drew_m48 = true; }
        } else if (sr.kind == "monster96") {
            if (ws.scale_flags.monster96) { push_monster_hull_mannequin(tris, p, 48.0f, 112.0f, SURF_HULL_M96); drew_m96 = true; }
        } else if (sr.kind == "monster128") {
            if (ws.scale_flags.monster128) { push_monster_hull_mannequin(tris, p, 64.0f, 144.0f, SURF_HULL_M128); drew_m128 = true; }
        }
    }
    if (ws.scale_flags.slayer && !drew_slayer) {
        float fz = df_ui_viewport_floor_height_at(app, -96.0f, -64.0f);
        push_slayer_mannequin(tris, {-96.0f, -64.0f, fz}, 25.0f);
    }
    if (ws.scale_flags.monster48 && !drew_m48) {
        float fz = df_ui_viewport_floor_height_at(app, -16.0f, -64.0f);
        push_monster_hull_mannequin(tris, {-16.0f, -64.0f, fz}, 24.0f, 80.0f, SURF_HULL_M48);
    }
    if (ws.scale_flags.monster96 && !drew_m96) {
        float fz = df_ui_viewport_floor_height_at(app, 84.0f, -64.0f);
        push_monster_hull_mannequin(tris, {84.0f, -64.0f, fz}, 48.0f, 112.0f, SURF_HULL_M96);
    }
    if (ws.scale_flags.monster128 && !drew_m128) {
        float fz = df_ui_viewport_floor_height_at(app, 212.0f, -64.0f);
        push_monster_hull_mannequin(tris, {212.0f, -64.0f, fz}, 64.0f, 144.0f, SURF_HULL_M128);
    }
}

/* 4-Layer Terrain Splat Palettes: 0=rock, 1=ash_dirt, 2=tech_metal, 3=hell_lava */
struct TerrainVert {
    Vec3 p;
    Vec3 n;
    float splat[4];
    float u, v;
};

static Material blend_terrain_splat(const float w[4], float emissive_gain)
{
    static const Material kPal[4] = {
        {{0.165f, 0.160f, 0.172f}, 0.80f, 0.04f, {0.0f, 0.0f, 0.0f}},   /* rock */
        {{0.280f, 0.150f, 0.092f}, 0.90f, 0.00f, {0.0f, 0.0f, 0.0f}},   /* ash_dirt */
        {{0.245f, 0.280f, 0.320f}, 0.34f, 0.84f, {0.0f, 0.0f, 0.0f}},   /* tech_metal */
        {{0.880f, 0.230f, 0.045f}, 0.40f, 0.00f, {2.35f, 0.56f, 0.08f}} /* hell_lava */
    };
    Material out = {{0, 0, 0}, 0, 0, {0, 0, 0}};
    float sum = w[0] + w[1] + w[2] + w[3];
    float inv = (sum > 1e-5f) ? (1.0f / sum) : 1.0f;
    float nw[4] = {
        (sum > 1e-5f) ? w[0] * inv : 1.0f,
        (sum > 1e-5f) ? w[1] * inv : 0.0f,
        (sum > 1e-5f) ? w[2] * inv : 0.0f,
        (sum > 1e-5f) ? w[3] * inv : 0.0f
    };
    for (int i = 0; i < 4; i++) {
        for (int c = 0; c < 3; c++) {
            out.albedo[c] += kPal[i].albedo[c] * nw[i];
            out.emissive[c] += kPal[i].emissive[c] * nw[i] * emissive_gain;
        }
        out.rough += kPal[i].rough * nw[i];
        out.metal += kPal[i].metal * nw[i];
    }
    return out;
}

static int clip_terrain_tri_near(const Mat4 &vp, const TerrainVert in_v[3], TerrainVert out_poly[4])
{
    const float near_w = 0.25f;
    float cw[3] = {clip_w_at(vp, in_v[0].p), clip_w_at(vp, in_v[1].p), clip_w_at(vp, in_v[2].p)};
    if (cw[0] >= near_w && cw[1] >= near_w && cw[2] >= near_w) {
        out_poly[0] = in_v[0]; out_poly[1] = in_v[1]; out_poly[2] = in_v[2];
        return 3;
    }
    if (cw[0] < near_w && cw[1] < near_w && cw[2] < near_w) return 0;

    int cnt = 0;
    for (int i = 0; i < 3; i++) {
        int j = (i + 1) % 3;
        bool in_i = (cw[i] >= near_w), in_j = (cw[j] >= near_w);
        if (in_i && cnt < 4) out_poly[cnt++] = in_v[i];
        if (in_i != in_j && cnt < 4) {
            float t = (near_w - cw[i]) / (cw[j] - cw[i]);
            TerrainVert tv;
            tv.p = v3_add(in_v[i].p, v3_mul(v3_sub(in_v[j].p, in_v[i].p), t));
            tv.n = v3_norm(v3_add(in_v[i].n, v3_mul(v3_sub(in_v[j].n, in_v[i].n), t)));
            for (int k = 0; k < 4; k++) tv.splat[k] = lerpf(in_v[i].splat[k], in_v[j].splat[k], t);
            tv.u = lerpf(in_v[i].u, in_v[j].u, t);
            tv.v = lerpf(in_v[i].v, in_v[j].v, t);
            out_poly[cnt++] = tv;
        }
    }
    return cnt >= 3 ? cnt : 0;
}

static void render_terrain_patches(Target &t, const Mat4 &vp, const StageParams &sp,
                                   const DfUiApp *app, int &io_tri_count)
{
    if (!app) return;
    const LightRig rig = studio_light_rig();
    const int mode = sp.shade;
    const bool show_steep = app->vp_world.scale_flags.steep_slopes;
    const bool show_wire = (sp.overlays & DF_VP_OVERLAY_WIRE) != 0;

    for (const DfVpTerrainPatch &tp : app->vp_world.terrains) {
        if (tp.cells_x < 1 || tp.cells_y < 1) continue;
        const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
        if (tp.heights.size() < (size_t)(vx * vy)) continue;

        const float dx = tp.size[0] / (float)tp.cells_x;
        const float dy = tp.size[1] / (float)tp.cells_y;
        const bool has_splats = (tp.splats.size() >= (size_t)(vx * vy * 4));
        const bool has_steep = (tp.steep_cells.size() >= (size_t)(tp.cells_x * tp.cells_y));

        std::vector<TerrainVert> grid((size_t)(vx * vy));
        for (int iy = 0; iy < vy; iy++) {
            for (int ix = 0; ix < vx; ix++) {
                size_t idx = (size_t)(iy * vx + ix);
                TerrainVert &gv = grid[idx];
                float h = tp.heights[idx];
                gv.p = {tp.origin[0] + (float)ix * dx, tp.origin[1] + (float)iy * dy, tp.origin[2] + h};
                float hl = tp.heights[(size_t)(iy * vx + std::max(0, ix - 1))];
                float hr = tp.heights[(size_t)(iy * vx + std::min(vx - 1, ix + 1))];
                float hd = tp.heights[(size_t)(std::max(0, iy - 1) * vx + ix)];
                float hu = tp.heights[(size_t)(std::min(vy - 1, iy + 1) * vx + ix)];
                float sx = (ix > 0 && ix < vx - 1) ? (2.0f * dx) : dx;
                float sy = (iy > 0 && iy < vy - 1) ? (2.0f * dy) : dy;
                gv.n = v3_norm({-(hr - hl) / std::max(1.0f, sx), -(hu - hd) / std::max(1.0f, sy), 1.0f});
                gv.u = (float)ix * 0.25f;
                gv.v = (float)iy * 0.25f;
                if (has_splats) {
                    for (int k = 0; k < 4; k++) gv.splat[k] = tp.splats[idx * 4u + (size_t)k];
                } else {
                    float lava = clampf((-24.0f - h) / 36.0f, 0.0f, 1.0f);
                    float rock = clampf((1.0f - gv.n.z) * 3.2f, 0.0f, 1.0f) * (1.0f - lava);
                    float ash = std::max(0.0f, 1.0f - lava - rock);
                    gv.splat[0] = rock; gv.splat[1] = ash; gv.splat[2] = 0.0f; gv.splat[3] = lava;
                }
            }
        }

        for (int cy = 0; cy < tp.cells_y; cy++) {
            for (int cx = 0; cx < tp.cells_x; cx++) {
                const TerrainVert &v00 = grid[(size_t)(cy * vx + cx)];
                const TerrainVert &v10 = grid[(size_t)(cy * vx + cx + 1)];
                const TerrainVert &v11 = grid[(size_t)((cy + 1) * vx + cx + 1)];
                const TerrainVert &v01 = grid[(size_t)((cy + 1) * vx + cx)];
                const bool cell_steep = has_steep && (tp.steep_cells[(size_t)(cy * tp.cells_x + cx)] != 0);

                const TerrainVert tris2[2][3] = {{v00, v10, v11}, {v00, v11, v01}};
                for (int ti = 0; ti < 2; ti++) {
                    io_tri_count++;
                    TerrainVert poly[4];
                    int pcnt = clip_terrain_tri_near(vp, tris2[ti], poly);
                    if (pcnt < 3) continue;

                    for (int sub = 0; sub < pcnt - 2; sub++) {
                        const TerrainVert &a = poly[0], &b = poly[sub + 1], &c = poly[sub + 2];
                        ClipVert c0 = project_point(vp, a.p, t.w, t.h);
                        ClipVert c1 = project_point(vp, b.p, t.w, t.h);
                        ClipVert c2 = project_point(vp, c.p, t.w, t.h);
                        if (!c0.valid || !c1.valid || !c2.valid) continue;

                        float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
                        if (std::fabs(area) < 0.25f) continue;
                        float inv_area = 1.0f / area;

                        int min_x = std::max(0, (int)std::floor(std::min({c0.sx, c1.sx, c2.sx})));
                        int max_x = std::min(t.w - 1, (int)std::ceil(std::max({c0.sx, c1.sx, c2.sx})));
                        int min_y = std::max(0, (int)std::floor(std::min({c0.sy, c1.sy, c2.sy})));
                        int max_y = std::min(t.h - 1, (int)std::ceil(std::max({c0.sy, c1.sy, c2.sy})));

                        for (int py = min_y; py <= max_y; py++) {
                            float fy = (float)py + 0.5f;
                            for (int px = min_x; px <= max_x; px++) {
                                float fx = (float)px + 0.5f;
                                float w0 = ((c1.sx - fx) * (c2.sy - fy) - (c1.sy - fy) * (c2.sx - fx)) * inv_area;
                                float w1 = ((c2.sx - fx) * (c0.sy - fy) - (c2.sy - fy) * (c0.sx - fx)) * inv_area;
                                float w2 = 1.0f - w0 - w1;
                                if (w0 < -0.0001f || w1 < -0.0001f || w2 < -0.0001f) continue;

                                float z = c0.ndc_z * w0 + c1.ndc_z * w1 + c2.ndc_z * w2;
                                size_t pidx = (size_t)py * (size_t)t.w + (size_t)px;
                                if (z > t.zbuf[pidx]) continue;

                                float iw = c0.inv_w * w0 + c1.inv_w * w1 + c2.inv_w * w2;
                                float pw0 = w0, pw1 = w1, pw2 = w2;
                                if (iw > 1e-8f) {
                                    pw0 = c0.inv_w * w0 / iw;
                                    pw1 = c1.inv_w * w1 / iw;
                                    pw2 = c2.inv_w * w2 / iw;
                                }

                                Vec3 wn = v3_norm(v3_add(v3_add(v3_mul(a.n, pw0), v3_mul(b.n, pw1)), v3_mul(c.n, pw2)));
                                float sw[4];
                                for (int k = 0; k < 4; k++) {
                                    sw[k] = a.splat[k] * pw0 + b.splat[k] * pw1 + c.splat[k] * pw2;
                                }
                                Material mat = blend_terrain_splat(sw, sp.emissive_gain);
                                float ndotl = std::max(0.0f, v3_dot(wn, rig.key_dir));
                                float out[3] = {0.3f, 0.3f, 0.3f};

                                if (mode == 0) {
                                    Vec3 wp = v3_add(v3_add(v3_mul(a.p, pw0), v3_mul(b.p, pw1)), v3_mul(c.p, pw2));
                                    shade_lit(mat, wn, v3_norm(v3_sub(sp.eye, wp)), rig, out);
                                } else if (mode == 6) {
                                    for (int k = 0; k < 3; k++) out[k] = to_srgb(mat.albedo[k]);
                                } else if (mode == 7) {
                                    out[0] = wn.x * 0.5f + 0.5f; out[1] = wn.y * 0.5f + 0.5f; out[2] = wn.z * 0.5f + 0.5f;
                                } else if (mode == 8) {
                                    out[0] = out[1] = out[2] = mat.rough * (0.85f + 0.15f * ndotl);
                                } else if (mode == 2) {
                                    for (int k = 0; k < 3; k++) out[k] = to_srgb(aces_tonemap(mat.emissive[k] * 1.6f));
                                } else if (mode == 3) {
                                    float sh = 0.45f + 0.35f * ndotl;
                                    out[0] = 0.78f * sh; out[1] = 0.32f * sh; out[2] = 0.28f * sh;
                                } else if (mode == 4) {
                                    if (cell_steep) { out[0] = 0.85f; out[1] = 0.20f; out[2] = 0.18f; }
                                    else { float sh = 0.45f + 0.40f * ndotl; out[0] = 0.18f * sh; out[1] = 0.78f * sh; out[2] = 0.52f * sh; }
                                } else if (mode == 5) {
                                    float uu = a.u * pw0 + b.u * pw1 + c.u * pw2;
                                    float vv = a.v * pw0 + b.v * pw1 + c.v * pw2;
                                    int chk = (((int)std::floor(uu * 4.0f)) ^ ((int)std::floor(vv * 4.0f))) & 1;
                                    float sh = (chk ? 0.58f : 0.34f) * (0.6f + 0.4f * ndotl);
                                    out[0] = sh; out[1] = sh * 0.95f; out[2] = sh;
                                } else {
                                    float sh = 0.40f + 0.45f * ndotl;
                                    out[0] = sh * 0.75f; out[1] = sh * 0.68f; out[2] = sh * 0.62f;
                                }

                                if (cell_steep && show_steep && mode != 7 && mode != 2) {
                                    int stripe = ((px + py) >> 2) & 1;
                                    float blend_a = stripe ? 0.54f : 0.32f;
                                    out[0] = lerpf(out[0], 0.94f, blend_a);
                                    out[1] = lerpf(out[1], 0.16f, blend_a);
                                    out[2] = lerpf(out[2], 0.14f, blend_a);
                                }

                                t.zbuf[pidx] = z;
                                t.blend(px, py, out[0], out[1], out[2], 1.0f);
                            }
                        }
                        if (show_wire) {
                            draw_line_3d(t, vp, a.p, b.p, 0.48f, 0.72f, 0.96f, 0.50f, 1, true);
                            draw_line_3d(t, vp, b.p, c.p, 0.48f, 0.72f, 0.96f, 0.50f, 1, true);
                        }
                    }
                }
            }
        }
    }
}

static float world_face_stem_len(const df_viewport_camera_t &cam, int base_h, const float center[3])
{
    return std::clamp(df_ui_viewport_handle_len(cam, base_h, center, true) * 0.72f, 18.0f, 220.0f);
}

static void render_6face_extrusion_handles(Target &t, const Mat4 &vp, const df_viewport_camera_t &cam,
                                           int base_h, float ss, const DfUiApp *app,
                                           const float mins[3], const float maxs[3],
                                           int item_idx, bool is_vol)
{
    const int thin = std::max(1, (int)(ss + 0.5f));
    const int thick = std::max(2, (int)(2.0f * ss + 0.5f));
    Vec3 mn = v3_from(mins), mx = v3_from(maxs);
    draw_wire_aabb(t, vp, mn, mx, 0.35f, 0.72f, 1.0f, 0.92f, thin);

    int active_face = DF_VP_FACE_NONE;
    if (app->vp_world.brush_drag.active &&
        app->vp_world.brush_drag.index == item_idx &&
        app->vp_world.brush_drag.is_volume == is_vol) {
        active_face = app->vp_world.brush_drag.face;
    } else if (app->vp_world.hover_index == item_idx &&
               app->vp_world.hover_is_volume == is_vol) {
        active_face = app->vp_world.hover_face;
    }

    /* Highlight hovered or dragged face quad in gold */
    if (active_face >= 0 && active_face < 6) {
        Vec3 q[4];
        switch (active_face) {
        case DF_VP_FACE_POS_X: q[0]={mx.x,mn.y,mn.z}; q[1]={mx.x,mx.y,mn.z}; q[2]={mx.x,mx.y,mx.z}; q[3]={mx.x,mn.y,mx.z}; break;
        case DF_VP_FACE_NEG_X: q[0]={mn.x,mx.y,mn.z}; q[1]={mn.x,mn.y,mn.z}; q[2]={mn.x,mn.y,mx.z}; q[3]={mn.x,mx.y,mx.z}; break;
        case DF_VP_FACE_POS_Y: q[0]={mx.x,mx.y,mn.z}; q[1]={mn.x,mx.y,mn.z}; q[2]={mn.x,mx.y,mx.z}; q[3]={mx.x,mx.y,mx.z}; break;
        case DF_VP_FACE_NEG_Y: q[0]={mn.x,mn.y,mn.z}; q[1]={mx.x,mn.y,mn.z}; q[2]={mx.x,mn.y,mx.z}; q[3]={mn.x,mn.y,mx.z}; break;
        case DF_VP_FACE_POS_Z: q[0]={mn.x,mn.y,mx.z}; q[1]={mx.x,mn.y,mx.z}; q[2]={mx.x,mx.y,mx.z}; q[3]={mn.x,mx.y,mx.z}; break;
        default:               q[0]={mn.x,mx.y,mn.z}; q[1]={mx.x,mx.y,mn.z}; q[2]={mx.x,mn.y,mn.z}; q[3]={mn.x,mn.y,mn.z}; break;
        }
        render_translucent_quad(t, vp, q[0], q[1], q[2], q[3], kGold[0], kGold[1], kGold[2], 0.24f);
        for (int e = 0; e < 4; e++) {
            draw_line_3d(t, vp, q[e], q[(e + 1) % 4], kGold[0], kGold[1], kGold[2], 1.0f, thick, false);
        }
    }

    for (int f = 0; f < 6; f++) {
        float fc[3], fn[3];
        df_ui_viewport_brush_face_center(mins, maxs, f, fc, fn);
        float slen = world_face_stem_len(cam, base_h, fc);
        Vec3 c = v3_from(fc);
        Vec3 tip = v3_add(c, v3_mul(v3_from(fn), slen));
        bool lit = (f == active_face);
        const float *col = lit ? kGold : kAxisCol[f / 2];
        draw_arrow_3d(t, vp, c, tip, col[0], col[1], col[2], lit ? 1.0f : 0.90f,
                      lit ? (thick + 1) : thick, slen * 0.30f, false);
        draw_handle_dot(t, vp, c, (lit ? 4.4f : 3.2f) * ss, col, ss);
        draw_handle_dot(t, vp, tip, (lit ? 5.8f : 4.4f) * ss, col, ss);
    }
}

static void render_world_overlays(Target &t, const Mat4 &vp, const df_viewport_camera_t &cam,
                                  int base_h, float ss, const DfUiApp *app, int shade)
{
    if (!app) return;
    const DfVpWorldScene &ws = app->vp_world;
    const int thin = std::max(1, (int)(ss + 0.5f));
    const int med = std::max(1, (int)(1.6f * ss + 0.5f));

    /* 1. Walkable AAS2 Navmesh Polygons (Teal translucent fill + bright teal boundary) */
    if ((ws.scale_flags.navmesh || shade == 4) && !ws.nav_polys.empty()) {
        for (const DfVpNavPoly &np : ws.nav_polys) {
            size_t nv = np.xyz.size() / 3u;
            if (nv < 3u) continue;
            Vec3 p0 = {np.xyz[0], np.xyz[1], np.xyz[2] + 1.5f};
            for (size_t k = 1; k + 1 < nv; k++) {
                Vec3 p1 = {np.xyz[k * 3u], np.xyz[k * 3u + 1u], np.xyz[k * 3u + 2u] + 1.5f};
                Vec3 p2 = {np.xyz[(k + 1u) * 3u], np.xyz[(k + 1u) * 3u + 1u], np.xyz[(k + 1u) * 3u + 2u] + 1.5f};
                render_translucent_tri(t, vp, p0, p1, p2, 0.12f, 0.78f, 0.64f, 0.34f);
            }
            for (size_t k = 0; k < nv; k++) {
                size_t nk = (k + 1u) % nv;
                Vec3 a = {np.xyz[k * 3u], np.xyz[k * 3u + 1u], np.xyz[k * 3u + 2u] + 1.8f};
                Vec3 b = {np.xyz[nk * 3u], np.xyz[nk * 3u + 1u], np.xyz[nk * 3u + 2u] + 1.8f};
                draw_line_3d(t, vp, a, b, 0.30f, 0.96f, 0.80f, 0.85f, thin, true);
            }
        }
    }

    /* 2. Translucent Functional Volumes (0x18 cyan shoot-through, amber player-clip, 3D flight wireframes, lights) */
    for (const DfVpVolume &vol : ws.volumes) {
        if (vol.hidden) continue;
        Vec3 mn = v3_from(vol.mins), mx = v3_from(vol.maxs);
        if (vol.kind == "collision_shoot_through" || vol.mask == "0x18") {
            render_translucent_aabb(t, vp, mn, mx, 0.14f, 0.84f, 0.96f, 0.28f, 0.90f, thin);
            /* Crisp grate bars across the longer horizontal span */
            int bars = 5;
            for (int b = 1; b < bars; b++) {
                float k = (float)b / (float)bars;
                if ((mx.x - mn.x) >= (mx.y - mn.y)) {
                    float bx = lerpf(mn.x, mx.x, k), by = (mn.y + mx.y) * 0.5f;
                    draw_line_3d(t, vp, {bx, by, mn.z}, {bx, by, mx.z}, 0.22f, 0.92f, 1.0f, 0.72f, thin, true);
                } else {
                    float bx = (mn.x + mx.x) * 0.5f, by = lerpf(mn.y, mx.y, k);
                    draw_line_3d(t, vp, {bx, by, mn.z}, {bx, by, mx.z}, 0.22f, 0.92f, 1.0f, 0.72f, thin, true);
                }
            }
        } else if (vol.kind == "collision_player_clip") {
            render_translucent_aabb(t, vp, mn, mx, 0.95f, 0.68f, 0.18f, 0.24f, 0.88f, thin);
        } else if (vol.kind == "collision_solid" || vol.mask == "0x19") {
            render_translucent_aabb(t, vp, mn, mx, 0.90f, 0.28f, 0.25f, 0.22f, 0.85f, thin);
        } else if (vol.kind == "collision_bullet_only" || vol.mask == "0x01") {
            render_translucent_aabb(t, vp, mn, mx, 0.74f, 0.42f, 0.96f, 0.22f, 0.85f, thin);
        } else if (vol.kind == "traversal_flight") {
            draw_wire_aabb(t, vp, mn, mx, 0.38f, 0.76f, 1.00f, 0.92f, med);
            Vec3 mid = {(mn.x + mx.x) * 0.5f, (mn.y + mx.y) * 0.5f, (mn.z + mx.z) * 0.5f};
            float r = std::min(mx.x - mn.x, mx.y - mn.y) * 0.28f;
            draw_horiz_circle_3d(t, vp, mid, r, 0.45f, 0.82f, 1.0f, 0.70f, thin, true, 24);
        } else if (vol.kind == "nav_exclude") {
            render_translucent_aabb(t, vp, mn, mx, 0.92f, 0.22f, 0.22f, 0.18f, 0.90f, thin);
            draw_line_3d(t, vp, {mn.x, mn.y, mn.z}, {mx.x, mx.y, mx.z}, 0.95f, 0.25f, 0.25f, 0.80f, thin, true);
            draw_line_3d(t, vp, {mx.x, mn.y, mn.z}, {mn.x, mx.y, mx.z}, 0.95f, 0.25f, 0.25f, 0.80f, thin, true);
        } else if (vol.kind == "light_point" || vol.kind == "light_spot") {
            Vec3 lc = {(mn.x + mx.x) * 0.5f, (mn.y + mx.y) * 0.5f, (mn.z + mx.z) * 0.5f};
            float lr = vol.radius > 8.0f ? std::min(vol.radius * 0.15f, 96.0f) : 32.0f;
            draw_horiz_circle_3d(t, vp, lc, lr, 1.0f, 0.86f, 0.38f, 0.75f, thin, true, 24);
            draw_handle_dot(t, vp, lc, 4.5f * ss, kGold, ss);
        } else if (vol.kind == "fog_bounds" || vol.kind == "acoustic_zone") {
            draw_wire_aabb(t, vp, mn, mx, 0.56f, 0.64f, 0.78f, 0.45f, thin);
        }
    }

    /* 3. Green Parabolic Climb / Jump Traversal Arcs with Arrowheads */
    for (const DfVpTraversalArc &arc : ws.traversal_arcs) {
        std::vector<Vec3> pts;
        if (arc.points_xyz.size() >= 6u) {
            for (size_t i = 0; i + 2 < arc.points_xyz.size(); i += 3u) {
                pts.push_back({arc.points_xyz[i], arc.points_xyz[i + 1u], arc.points_xyz[i + 2u]});
            }
        } else {
            Vec3 s = v3_from(arc.start), e = v3_from(arc.end);
            float top_z = std::max(s.z, e.z);
            float apex = (arc.apex_z > top_z + 8.0f) ? arc.apex_z : (top_z + 68.0f);
            const int segs = 20;
            for (int i = 0; i <= segs; i++) {
                float u = (float)i / (float)segs;
                float lin_z = lerpf(s.z, e.z, u);
                float lift = std::max(24.0f, apex - (s.z + e.z) * 0.5f) * 4.0f * u * (1.0f - u);
                pts.push_back({lerpf(s.x, e.x, u), lerpf(s.y, e.y, u), lin_z + lift * 0.65f});
            }
        }
        if (pts.size() < 2u) continue;
        draw_horiz_circle_3d(t, vp, pts.front(), 20.0f, 0.24f, 0.96f, 0.52f, 0.85f, thin, true, 20);
        draw_horiz_circle_3d(t, vp, pts.back(), 20.0f, 0.24f, 0.96f, 0.52f, 0.85f, thin, true, 20);
        for (size_t i = 0; i + 1 < pts.size(); i++) {
            if (i + 2 == pts.size()) {
                draw_arrow_3d(t, vp, pts[i], pts[i + 1], 0.24f, 0.96f, 0.52f, 0.96f, med + 1, 26.0f, true);
            } else if (i == 0 && arc.bidirectional) {
                draw_arrow_3d(t, vp, pts[1], pts[0], 0.24f, 0.96f, 0.52f, 0.96f, med + 1, 26.0f, true);
            } else {
                draw_line_3d(t, vp, pts[i], pts[i + 1], 0.24f, 0.96f, 0.52f, 0.94f, med, true);
            }
        }
    }

    /* 4. Scale Mannequin Cages, 83u Eye-Level Visor Line & 112u / 180u Jump Clearance Rings */
    auto draw_slayer_guides = [&](Vec3 p, float yaw_deg) {
        Vec3 mn = {p.x - DF_DOOM_PLAYER_WIDTH * 0.5f, p.y - DF_DOOM_PLAYER_WIDTH * 0.5f, p.z};
        Vec3 mx = {p.x + DF_DOOM_PLAYER_WIDTH * 0.5f, p.y + DF_DOOM_PLAYER_WIDTH * 0.5f, p.z + DF_DOOM_PLAYER_HEIGHT};
        draw_wire_aabb(t, vp, mn, mx, 0.32f, 0.88f, 0.50f, 0.65f, thin);
        /* Bright 83u eye-level ring + forward gaze arrow */
        Vec3 eye_c = {p.x, p.y, p.z + DF_DOOM_PLAYER_EYE_HEIGHT};
        draw_horiz_circle_3d(t, vp, eye_c, 32.0f, 0.25f, 1.0f, 0.72f, 0.95f, med, true, 28);
        float r = yaw_deg * (3.1415926535f / 180.0f);
        Vec3 gaze_tip = {eye_c.x + std::cos(r) * 68.0f, eye_c.y + std::sin(r) * 68.0f, eye_c.z};
        draw_arrow_3d(t, vp, eye_c, gaze_tip, 0.25f, 1.0f, 0.72f, 0.98f, med, 16.0f, true);
        if (ws.scale_flags.jump_rings) {
            draw_horiz_circle_3d(t, vp, {p.x, p.y, p.z + DF_DOOM_PLAYER_JUMP_Z}, 40.0f,
                                 0.26f, 0.84f, 0.98f, 0.78f, thin, true, 32);
            draw_horiz_circle_3d(t, vp, {p.x, p.y, p.z + DF_DOOM_PLAYER_DBL_JUMP_Z}, 48.0f,
                                 0.96f, 0.78f, 0.28f, 0.78f, thin, true, 32);
        }
    };
    auto draw_hull_rings = [&](Vec3 p, float rad, float h, float cr, float cg, float cb) {
        draw_horiz_circle_3d(t, vp, p, rad, cr, cg, cb, 0.88f, thin, true, 28);
        draw_horiz_circle_3d(t, vp, {p.x, p.y, p.z + h}, rad, cr, cg, cb, 0.88f, thin, true, 28);
        for (int k = 0; k < 4; k++) {
            float a = (float)k * 1.5707963f;
            Vec3 b0 = {p.x + std::cos(a) * rad, p.y + std::sin(a) * rad, p.z};
            Vec3 b1 = {b0.x, b0.y, p.z + h};
            draw_line_3d(t, vp, b0, b1, cr, cg, cb, 0.65f, thin, true);
        }
    };

    bool guided_slayer = false, guided_48 = false, guided_96 = false, guided_128 = false;
    for (const DfVpScaleRef &sr : ws.scale_refs) {
        Vec3 p = v3_from(sr.pos);
        if (sr.kind.find("slayer") != std::string::npos || sr.kind.find("player") != std::string::npos) {
            if (ws.scale_flags.slayer) { draw_slayer_guides(p, sr.yaw_deg); guided_slayer = true; }
        } else if (sr.kind == "monster48" && ws.scale_flags.monster48) {
            draw_hull_rings(p, 24.0f, 80.0f, 0.94f, 0.45f, 0.24f); guided_48 = true;
        } else if (sr.kind == "monster96" && ws.scale_flags.monster96) {
            draw_hull_rings(p, 48.0f, 112.0f, 0.95f, 0.75f, 0.24f); guided_96 = true;
        } else if (sr.kind == "monster128" && ws.scale_flags.monster128) {
            draw_hull_rings(p, 64.0f, 144.0f, 0.92f, 0.30f, 0.58f); guided_128 = true;
        }
    }
    if (ws.scale_flags.slayer && !guided_slayer) {
        draw_slayer_guides({-96.0f, -64.0f, df_ui_viewport_floor_height_at(app, -96.0f, -64.0f)}, 25.0f);
    }
    if (ws.scale_flags.monster48 && !guided_48) {
        draw_hull_rings({-16.0f, -64.0f, df_ui_viewport_floor_height_at(app, -16.0f, -64.0f)}, 24.0f, 80.0f, 0.94f, 0.45f, 0.24f);
    }
    if (ws.scale_flags.monster96 && !guided_96) {
        draw_hull_rings({84.0f, -64.0f, df_ui_viewport_floor_height_at(app, 84.0f, -64.0f)}, 48.0f, 112.0f, 0.95f, 0.75f, 0.24f);
    }
    if (ws.scale_flags.monster128 && !guided_128) {
        draw_hull_rings({212.0f, -64.0f, df_ui_viewport_floor_height_at(app, 212.0f, -64.0f)}, 64.0f, 144.0f, 0.92f, 0.30f, 0.58f);
    }

    /* 5. Projected 3D Circular Terrain Sculpt Brush Falloff Ring */
    if (ws.tool_mode == "terrainSculpt" && ws.sculpt_cursor.valid && !ws.terrains.empty()) {
        const DfVpTerrainPatch &tp = ws.terrains[0];
        const Vec3 cp = v3_from(ws.sculpt_cursor.pos);
        const float rad = std::max(16.0f, ws.sculpt_cursor.radius);
        float rc[3] = {0.96f, 0.78f, 0.30f};
        if (ws.sculpt_cursor.op == "paint_layer") { rc[0] = 0.98f; rc[1] = 0.42f; rc[2] = 0.20f; }
        else if (ws.sculpt_cursor.op == "smooth" || ws.sculpt_cursor.op == "flatten") { rc[0] = 0.28f; rc[1] = 0.86f; rc[2] = 0.98f; }
        else if (ws.sculpt_cursor.op == "ramp_grade") { rc[0] = 0.26f; rc[1] = 0.95f, rc[2] = 0.54f; }

        auto draw_draped_ring = [&](float ring_r, float alpha, int rthick, int segs) {
            Vec3 prev = {cp.x + ring_r, cp.y, df_ui_viewport_terrain_height_at(tp, cp.x + ring_r, cp.y) + 2.5f};
            for (int i = 1; i <= segs; i++) {
                float ang = ((float)i / (float)segs) * 6.2831853f;
                float wx = cp.x + std::cos(ang) * ring_r;
                float wy = cp.y + std::sin(ang) * ring_r;
                Vec3 cur = {wx, wy, df_ui_viewport_terrain_height_at(tp, wx, wy) + 2.5f};
                draw_line_3d(t, vp, prev, cur, rc[0], rc[1], rc[2], alpha, rthick, false);
                prev = cur;
            }
        };
        draw_draped_ring(rad, 0.95f, med + 1, 48);
        draw_draped_ring(rad * 0.5f, 0.55f, thin, 32);
        Vec3 ntip = v3_add(cp, v3_mul(v3_from(ws.sculpt_cursor.normal), std::min(64.0f, rad * 0.35f)));
        draw_arrow_3d(t, vp, cp, ntip, rc[0], rc[1], rc[2], 0.95f, med, 14.0f, false);
        if (ws.sculpt_cursor.op == "ramp_grade" && ws.sculpt_cursor.has_start) {
            float sx = ws.sculpt_cursor.start_xy[0], sy = ws.sculpt_cursor.start_xy[1];
            Vec3 sp0 = {sx, sy, df_ui_viewport_terrain_height_at(tp, sx, sy) + 3.0f};
            draw_arrow_3d(t, vp, sp0, {cp.x, cp.y, cp.z + 3.0f}, 0.26f, 0.96f, 0.54f, 0.95f, med + 1, 24.0f, false);
        }
    }

    /* 6. 6-Face Push-Pull Extrusion Handles on Selected Brush or Volume */
    if (ws.tool_mode != "terrainSculpt" && ws.tool_mode != "walk") {
        int sel_idx = -1;
        bool sel_vol = false;
        if (!ws.selected_id.empty()) {
            for (size_t i = 0; i < ws.brushes.size(); i++) {
                if (ws.brushes[i].id == ws.selected_id && !ws.brushes[i].hidden) {
                    sel_idx = (int)i; sel_vol = false; break;
                }
            }
            if (sel_idx < 0) {
                for (size_t i = 0; i < ws.volumes.size(); i++) {
                    if (ws.volumes[i].id == ws.selected_id && !ws.volumes[i].hidden) {
                        sel_idx = (int)i; sel_vol = true; break;
                    }
                }
            }
        }
        if (sel_idx < 0 && !ws.brushes.empty()) {
            for (size_t i = 0; i < ws.brushes.size(); i++) {
                if (!ws.brushes[i].hidden && ws.brushes[i].shape != "hollow_room" &&
                    ws.brushes[i].shape != "subtract") {
                    sel_idx = (int)i; break;
                }
            }
            if (sel_idx < 0) sel_idx = 0;
        }
        if (sel_idx >= 0) {
            const float *bmn = sel_vol ? ws.volumes[(size_t)sel_idx].mins : ws.brushes[(size_t)sel_idx].mins;
            const float *bmx = sel_vol ? ws.volumes[(size_t)sel_idx].maxs : ws.brushes[(size_t)sel_idx].maxs;
            render_6face_extrusion_handles(t, vp, cam, base_h, ss, app, bmn, bmx, sel_idx, sel_vol);
        }
    }
}

/* 3D Projectile Trajectories, Splash Spheres, Particle Clouds, Ribbons & .fga Vector-Field Arrows */
static void render_composer_overlays(Target &t, const Mat4 &vp, const DfUiApp *app, float ss)
{
    if (!app || app->vp_composer.domain.empty() || app->vp_world.active) return;
    const DfVpComposerOverlay &co = app->vp_composer;
    const int thin = std::max(1, (int)(ss + 0.5f));
    const int med = std::max(2, (int)(1.8f * ss + 0.5f));
    const int halo = std::max(3, (int)(3.4f * ss + 0.5f));

    /* 1. Glowing Ballistic / Homing / Burst-Fan Projectile Trajectory Arcs & Impact Blast Spheres */
    for (const DfVpTrajectoryArc &tr : co.trajectories) {
        size_t npts = tr.points_xyz.size() / 3u;
        if (npts >= 2u) {
            for (size_t i = 0; i + 1 < npts; i++) {
                Vec3 a = {tr.points_xyz[i * 3u], tr.points_xyz[i * 3u + 1u], tr.points_xyz[i * 3u + 2u]};
                Vec3 b = {tr.points_xyz[(i + 1u) * 3u], tr.points_xyz[(i + 1u) * 3u + 1u], tr.points_xyz[(i + 1u) * 3u + 2u]};
                draw_line_3d(t, vp, a, b, tr.color[0], tr.color[1], tr.color[2], 0.30f, halo, true);
                if (i + 2 == npts || (npts > 8 && i == npts / 2)) {
                    draw_arrow_3d(t, vp, a, b,
                                  clampf(tr.color[0] * 1.15f, 0.0f, 1.0f),
                                  clampf(tr.color[1] * 1.15f, 0.0f, 1.0f),
                                  clampf(tr.color[2] * 1.15f, 0.0f, 1.0f),
                                  0.96f, med, 8.0f, true);
                } else {
                    draw_line_3d(t, vp, a, b,
                                 clampf(tr.color[0] * 1.15f, 0.0f, 1.0f),
                                 clampf(tr.color[1] * 1.15f, 0.0f, 1.0f),
                                 clampf(tr.color[2] * 1.15f, 0.0f, 1.0f),
                                 0.96f, med, true);
                }
            }
        }
        if (tr.splash_radius > 0.5f && (tr.has_impact || npts >= 1u)) {
            Vec3 imp = tr.has_impact
                ? v3_from(tr.impact_pos)
                : v3(tr.points_xyz[(npts - 1u) * 3u], tr.points_xyz[(npts - 1u) * 3u + 1u], tr.points_xyz[(npts - 1u) * 3u + 2u]);
            draw_ring(t, vp, imp, axis_unit(0), axis_unit(1), tr.splash_radius, tr.color, 0.78f, thin);
            draw_ring(t, vp, imp, axis_unit(0), axis_unit(2), tr.splash_radius, tr.color, 0.65f, thin);
            draw_ring(t, vp, imp, axis_unit(1), axis_unit(2), tr.splash_radius, tr.color, 0.65f, thin);
            ClipVert ci = project_point(vp, imp, t.w, t.h);
            if (ci.valid) {
                fill_disc(t, ci.sx, ci.sy, 6.5f * ss, tr.color[0], tr.color[1], tr.color[2], 0.45f);
                fill_disc(t, ci.sx, ci.sy, 3.0f * ss, 1.0f, 0.96f, 0.85f, 0.95f);
            }
        }
    }

    /* 2. FX Ribbon Trails */
    for (const DfVpRibbonTrail &rb : co.ribbons) {
        size_t npts = rb.points_xyz.size() / 3u;
        for (size_t i = 0; i + 1 < npts; i++) {
            Vec3 a = {rb.points_xyz[i * 3u], rb.points_xyz[i * 3u + 1u], rb.points_xyz[i * 3u + 2u]};
            Vec3 b = {rb.points_xyz[(i + 1u) * 3u], rb.points_xyz[(i + 1u) * 3u + 1u], rb.points_xyz[(i + 1u) * 3u + 2u]};
            float fade = (float)(i + 1) / (float)npts;
            draw_line_3d(t, vp, a, b, rb.color[0], rb.color[1], rb.color[2], 0.28f * fade, halo, true);
            draw_line_3d(t, vp, a, b,
                         lerpf(rb.color[0], 1.0f, 0.35f),
                         lerpf(rb.color[1], 1.0f, 0.35f),
                         lerpf(rb.color[2], 1.0f, 0.35f),
                         0.88f * fade, med, true);
        }
    }

    /* 3. .fga 3D Vector-Field Velocity Arrows */
    for (const DfVpVectorArrow &va : co.vectors) {
        Vec3 p = v3_from(va.pos), v = v3_from(va.vel);
        float mag = std::sqrt(v3_dot(v, v));
        if (mag < 1e-4f) continue;
        Vec3 dir = v3_mul(v, 1.0f / mag);
        float vis_len = std::clamp(mag * 0.14f, 7.5f, 26.0f);
        float heat = clampf(mag / 180.0f, 0.0f, 1.0f);
        float cr = lerpf(0.24f, 1.00f, heat);
        float cg = lerpf(0.86f, 0.56f, heat * 0.8f);
        float cb = lerpf(0.98f, 0.16f, heat);
        draw_arrow_3d(t, vp, p, v3_add(p, v3_mul(dir, vis_len)), cr, cg, cb, 0.88f, thin, vis_len * 0.34f, true);
    }

    /* 4. 3D Glowing Particle Cloud */
    for (const DfVpParticleSample &pt : co.particles) {
        Vec3 p = v3_from(pt.pos);
        ClipVert cp = project_point(vp, p, t.w, t.h);
        if (!cp.valid) continue;
        int ix = (int)(cp.sx + 0.5f), iy = (int)(cp.sy + 0.5f);
        if ((unsigned)ix < (unsigned)t.w && (unsigned)iy < (unsigned)t.h) {
            if (cp.ndc_z > t.zbuf[(size_t)iy * (size_t)t.w + (size_t)ix] + 0.002f) continue;
        }
        float rad_px = std::clamp(pt.size * cp.inv_w * (float)t.h * 0.85f, 1.6f * ss, 16.0f * ss);
        fill_disc(t, cp.sx, cp.sy, rad_px * 1.85f, pt.color[0], pt.color[1], pt.color[2], pt.alpha * 0.24f);
        fill_disc(t, cp.sx, cp.sy, rad_px, pt.color[0], pt.color[1], pt.color[2], pt.alpha * 0.78f);
        fill_disc(t, cp.sx, cp.sy, rad_px * 0.42f, 1.0f, 0.96f, 0.86f, pt.alpha * 0.92f);
    }
}

/* -------------------------------------------------------------------------
 * Unified Zero-Robot Real-Asset Scene Loader & DFVS v1 WebGL2 Scene Exporter
 * ------------------------------------------------------------------------- */

enum VpSurfFlag : uint32_t {
    VP_F_EMISSIVE        = 1u,
    VP_F_STEEP           = 2u,
    VP_F_WORLD_GRID      = 4u,
    VP_F_COLLISION_SOLID = 8u,
    VP_F_COLLISION_GRATE = 16u,
    VP_F_NAVMESH         = 32u,
    VP_F_ALPHA_CARD      = 64u
};

struct VpTex {
    std::string key;
    uint32_t w = 0;
    uint32_t h = 0;
    std::vector<uint8_t> rgba;
};

struct VpMat {
    std::string name;
    float albedo[3] = {0.42f, 0.45f, 0.50f}; /* linear RGB */
    float rough = 0.46f;
    float metal = 0.22f;
    float emissive[3] = {0.0f, 0.0f, 0.0f}; /* linear HDR RGB */
    int alpha_mode = 0; /* 0 = opaque, 1 = cutout, 2 = translucent */
    float alpha_cutoff = 0.5f;
    bool twosided = false;
    bool is_emissive = false;
    bool is_gui_2d = false;
    int albedo_tex = -1;
    int emissive_tex = -1;
};

struct VpVert {
    float px, py, pz, metal;
    float nx, ny, nz, zone;
    float u, v, bary0, bary1;
    float ar, ag, ab, rough;
    float er, eg, eb, flags;
};
static_assert(sizeof(VpVert) == 80, "VpVert must be 80 bytes (20 floats)");

struct VpColVert {
    float x, y, z;
    float r, g, b, a;
};
static_assert(sizeof(VpColVert) == 28, "VpColVert must be 28 bytes (7 floats)");

struct VpPointVert {
    float x, y, z, size;
    float r, g, b, a;
};
static_assert(sizeof(VpPointVert) == 32, "VpPointVert must be 32 bytes (8 floats)");

struct VpBatch {
    int pass_role = 0; /* 0 = visual, 3 = collision helper, 4 = navmesh helper */
    int albedo_tex = -1;
    int emissive_tex = -1;
    int alpha_mode = 0;
    float alpha_cutoff = 0.5f;
    bool twosided = false;
    std::vector<VpVert> verts;
};

struct RealStageScene {
    std::string source_kind = "empty_stage";
    std::string status_label = "Empty stage";
    bool world_mode = false;
    bool has_subject = false;
    int visual_tris = 0;
    int surface_count = 0;
    Vec3 bounds_min{-24.0f, -24.0f, 0.0f};
    Vec3 bounds_max{24.0f, 24.0f, 64.0f};
    float shadow[4] = {0.0f, 0.0f, 22.0f, 22.0f};
    float emissive_gain = 1.0f;
    bool show_steep = true;

    std::vector<VpTex> textures;
    std::vector<VpBatch> batches;
    std::vector<VpColVert> translucent_tris;
    std::vector<VpColVert> depth_lines;
    std::vector<VpColVert> xray_lines;
    std::vector<VpColVert> wire_lines;
    std::vector<VpPointVert> points;
    std::map<std::string, Vec3> posed_joints;
    std::string active_anim_override;
};

static inline uint16_t vp_be16(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}
static inline int16_t vp_bes16(const uint8_t *p) { return (int16_t)vp_be16(p); }
static inline uint32_t vp_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}
static inline int32_t vp_bes32(const uint8_t *p) { return (int32_t)vp_be32(p); }
static inline uint32_t vp_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline float vp_bef32(const uint8_t *p)
{
    uint32_t u = vp_be32(p);
    float f = 0.0f;
    std::memcpy(&f, &u, 4u);
    return std::isfinite(f) ? f : 0.0f;
}
static inline float vp_snorm8(uint8_t b) { return ((float)b / 127.5f) - 1.0f; }

static std::string vp_lower_slash(std::string s)
{
    for (char &c : s) {
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        if (c == '\\') c = '/';
    }
    return s;
}

static bool vp_ends_ci(const std::string &s, const char *suf)
{
    size_t n = s.size(), k = std::strlen(suf);
    return n >= k && _stricmp(s.c_str() + (n - k), suf) == 0;
}

static bool vp_contains_ci(const std::string &hay, const char *needle)
{
    if (!needle || !needle[0]) return false;
    size_t nl = std::strlen(needle);
    if (hay.size() < nl) return false;
    for (size_t i = 0; i + nl <= hay.size(); i++) {
        if (_strnicmp(hay.c_str() + i, needle, nl) == 0) return true;
    }
    return false;
}

static std::string vp_stem(const std::string &path)
{
    std::string p = vp_lower_slash(path);
    size_t sl = p.find_last_of('/');
    if (sl != std::string::npos) p = p.substr(sl + 1);
    size_t dot = p.find('.');
    if (dot != std::string::npos) p = p.substr(0, dot);
    return p;
}

static std::string vp_norm_key(const std::string &raw)
{
    return df_stock_vt::norm_stock_key(raw);
}

struct VpModFile {
    std::string rel;
    std::string low_rel;
    std::string abs;
};

static void vp_scan_mod_dir(const std::string &root, const std::string &rel_dir, int depth, std::vector<VpModFile> &out)
{
    if (depth > 14 || out.size() > 4000) return;
    std::string pat = rel_dir.empty() ? (root + "\\*") : (root + "\\" + rel_dir + "\\*");
    for (char &c : pat) if (c == '/') c = '\\';
    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, nullptr, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.cFileName[0] == '.' && (_stricmp(fd.cFileName, ".git") == 0 ||
            _stricmp(fd.cFileName, ".build") == 0 || _stricmp(fd.cFileName, ".builds") == 0)) {
            continue;
        }
        std::string child_rel = rel_dir.empty() ? std::string(fd.cFileName) : (rel_dir + "/" + fd.cFileName);
        if (_stricmp(child_rel.c_str(), ".studio/local") == 0 || _stricmp(child_rel.c_str(), ".studio/ledger") == 0) {
            continue;
        }
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            vp_scan_mod_dir(root, child_rel, depth + 1, out);
        } else {
            std::string abs_p = root + "\\" + child_rel;
            for (char &c : abs_p) if (c == '/') c = '\\';
            out.push_back({child_rel, vp_lower_slash(child_rel), abs_p});
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void vp_downscale_max512(uint32_t &io_w, uint32_t &io_h, std::vector<uint8_t> &io_rgba)
{
    while ((io_w > 512u || io_h > 512u) && io_w >= 2u && io_h >= 2u) {
        uint32_t nw = std::max(1u, io_w >> 1);
        uint32_t nh = std::max(1u, io_h >> 1);
        std::vector<uint8_t> dst((size_t)nw * (size_t)nh * 4u);
        for (uint32_t y = 0; y < nh; y++) {
            uint32_t y0 = std::min(io_h - 1u, y * 2u);
            uint32_t y1 = std::min(io_h - 1u, y * 2u + 1u);
            for (uint32_t x = 0; x < nw; x++) {
                uint32_t x0 = std::min(io_w - 1u, x * 2u);
                uint32_t x1 = std::min(io_w - 1u, x * 2u + 1u);
                const uint8_t *p00 = &io_rgba[((size_t)y0 * io_w + x0) * 4u];
                const uint8_t *p10 = &io_rgba[((size_t)y0 * io_w + x1) * 4u];
                const uint8_t *p01 = &io_rgba[((size_t)y1 * io_w + x0) * 4u];
                const uint8_t *p11 = &io_rgba[((size_t)y1 * io_w + x1) * 4u];
                uint8_t *d = &dst[((size_t)y * nw + x) * 4u];
                for (int c = 0; c < 4; c++) {
                    d[c] = (uint8_t)(((unsigned)p00[c] + p10[c] + p01[c] + p11[c] + 2u) >> 2);
                }
            }
        }
        io_w = nw;
        io_h = nh;
        io_rgba.swap(dst);
    }
}

static bool vp_decode_bimage_bytes(const uint8_t *data, size_t len, VpTex &out_tex)
{
    if (!data || len <= 32u) return false;
    df_bimage_file_t bimg{};
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    bool ok = false;
    if (df_bimage_parse(data, len, &bimg, &ign) && bimg.mip_record_count > 0u) {
        size_t pick_mip = 0u;
        for (size_t mi = 0; mi < bimg.mip_record_count; mi++) {
            if (bimg.mips[mi].dest_z == 0u && bimg.mips[mi].width <= 512u && bimg.mips[mi].height <= 512u &&
                bimg.mips[mi].width >= 8u && bimg.mips[mi].height >= 8u) {
                pick_mip = mi;
                break;
            }
        }
        uint8_t *rgba = nullptr;
        uint32_t tw = 0, th = 0;
        if (df_bimage_decode_mip_rgba8(&bimg, pick_mip, &rgba, &tw, &th, &ign) && rgba && tw > 0 && th > 0) {
            out_tex.w = tw;
            out_tex.h = th;
            out_tex.rgba.assign(rgba, rgba + (size_t)tw * (size_t)th * 4u);
            std::free(rgba);
            vp_downscale_max512(out_tex.w, out_tex.h, out_tex.rgba);
            ok = true;
        }
        df_bimage_free(&bimg);
    }
    df_diag_list_free(&ign);
    return ok;
}

static int vp_parse_floats(const char *s, float *out, int max_n)
{
    if (!s) return 0;
    const char *p = s;
    while (*p && *p != '{' && *p != '(' && *p != '[' &&
           !std::isdigit((unsigned char)*p) && *p != '-' && *p != '+') {
        if (*p == '\n') break;
        ++p;
    }
    if (*p == '{' || *p == '(' || *p == '[') ++p;
    int cnt = 0;
    while (*p && cnt < max_n) {
        while (*p && (std::isspace((unsigned char)*p) || *p == ',' || *p == '=')) ++p;
        if (*p == '}' || *p == ')' || *p == ']' || *p == ';' || *p == '\0') break;
        if (std::isalpha((unsigned char)*p)) {
            while (*p && (std::isalnum((unsigned char)*p) || *p == '_')) ++p;
            while (*p && (std::isspace((unsigned char)*p) || *p == '=')) ++p;
        }
        char *endp = nullptr;
        float v = std::strtof(p, &endp);
        if (!endp || endp == p) break;
        out[cnt++] = v;
        p = endp;
        while (*p == ';') ++p;
    }
    return cnt;
}

static bool vp_extract_quoted(const char *s, std::string &out)
{
    const char *q1 = std::strchr(s, '"');
    if (!q1) return false;
    const char *q2 = std::strchr(q1 + 1, '"');
    if (!q2) return false;
    out.assign(q1 + 1, (size_t)(q2 - (q1 + 1)));
    return true;
}

static inline void vp_push_line(std::vector<VpColVert> &dst, Vec3 a, Vec3 b, float r, float g, float bl, float al)
{
    dst.push_back({a.x, a.y, a.z, r, g, bl, al});
    dst.push_back({b.x, b.y, b.z, r, g, bl, al});
}

static void vp_push_wire_aabb(std::vector<VpColVert> &dst, Vec3 mn, Vec3 mx, float r, float g, float b, float a)
{
    Vec3 c[8] = {
        {mn.x, mn.y, mn.z}, {mx.x, mn.y, mn.z}, {mx.x, mx.y, mn.z}, {mn.x, mx.y, mn.z},
        {mn.x, mn.y, mx.z}, {mx.x, mn.y, mx.z}, {mx.x, mx.y, mx.z}, {mn.x, mx.y, mx.z}
    };
    static const int edges[12][2] = {
        {0,1},{1,2},{2,3},{3,0}, {4,5},{5,6},{6,7},{7,4}, {0,4},{1,5},{2,6},{3,7}
    };
    for (int i = 0; i < 12; i++) vp_push_line(dst, c[edges[i][0]], c[edges[i][1]], r, g, b, a);
}

static void vp_push_circle(std::vector<VpColVert> &dst, Vec3 c, Vec3 ax, Vec3 ay, float rad,
                           float r, float g, float b, float a, int segs = 32)
{
    if (rad <= 0.25f) return;
    Vec3 prev = v3_add(c, v3_mul(ax, rad));
    for (int i = 1; i <= segs; i++) {
        float ang = ((float)i / (float)segs) * 6.2831853f;
        Vec3 cur = v3_add(c, v3_add(v3_mul(ax, std::cos(ang) * rad), v3_mul(ay, std::sin(ang) * rad)));
        vp_push_line(dst, prev, cur, r, g, b, a);
        prev = cur;
    }
}

static void vp_push_arrow(std::vector<VpColVert> &dst, Vec3 a, Vec3 b, float head_len,
                          float r, float g, float bl, float al)
{
    vp_push_line(dst, a, b, r, g, bl, al);
    Vec3 ab = v3_sub(b, a);
    float len = std::sqrt(v3_dot(ab, ab));
    if (len < 1e-3f) return;
    Vec3 dir = v3_mul(ab, 1.0f / len);
    Vec3 up = (std::fabs(dir.z) < 0.92f) ? v3(0.0f, 0.0f, 1.0f) : v3(1.0f, 0.0f, 0.0f);
    Vec3 s1 = v3_norm(v3_cross(dir, up));
    Vec3 s2 = v3_cross(dir, s1);
    float hl = std::min(head_len, len * 0.48f);
    float hw = hl * 0.46f;
    Vec3 base = v3_sub(b, v3_mul(dir, hl));
    vp_push_line(dst, b, v3_add(base, v3_mul(s1, hw)), r, g, bl, al);
    vp_push_line(dst, b, v3_sub(base, v3_mul(s1, hw)), r, g, bl, al);
    vp_push_line(dst, b, v3_add(base, v3_mul(s2, hw)), r, g, bl, al);
    vp_push_line(dst, b, v3_sub(base, v3_mul(s2, hw)), r, g, bl, al);
}

static void vp_push_trans_quad(std::vector<VpColVert> &dst, Vec3 a, Vec3 b, Vec3 c, Vec3 d,
                               float r, float g, float bl, float al)
{
    dst.push_back({a.x, a.y, a.z, r, g, bl, al});
    dst.push_back({b.x, b.y, b.z, r, g, bl, al});
    dst.push_back({c.x, c.y, c.z, r, g, bl, al});
    dst.push_back({a.x, a.y, a.z, r, g, bl, al});
    dst.push_back({c.x, c.y, c.z, r, g, bl, al});
    dst.push_back({d.x, d.y, d.z, r, g, bl, al});
}

static void vp_push_trans_aabb(std::vector<VpColVert> &tris, std::vector<VpColVert> &lines,
                               Vec3 mn, Vec3 mx, float r, float g, float b, float fill_a, float wire_a)
{
    Vec3 c000 = {mn.x, mn.y, mn.z}, c100 = {mx.x, mn.y, mn.z};
    Vec3 c110 = {mx.x, mx.y, mn.z}, c010 = {mn.x, mx.y, mn.z};
    Vec3 c001 = {mn.x, mn.y, mx.z}, c101 = {mx.x, mn.y, mx.z};
    Vec3 c111 = {mx.x, mx.y, mx.z}, c011 = {mn.x, mx.y, mx.z};
    if (fill_a > 0.005f) {
        vp_push_trans_quad(tris, c100, c110, c111, c101, r, g, b, fill_a);
        vp_push_trans_quad(tris, c010, c000, c001, c011, r, g, b, fill_a);
        vp_push_trans_quad(tris, c110, c010, c011, c111, r, g, b, fill_a);
        vp_push_trans_quad(tris, c000, c100, c101, c001, r, g, b, fill_a);
        vp_push_trans_quad(tris, c001, c101, c111, c011, r, g, b, fill_a * 1.15f);
        vp_push_trans_quad(tris, c010, c110, c100, c000, r, g, b, fill_a * 0.85f);
    }
    vp_push_wire_aabb(lines, mn, mx, r, g, b, wire_a);
}

static unsigned char vp_classify_joint_zone(const char *jname)
{
    if (!jname || !jname[0]) return ZONE_TORSO;
    std::string n = vp_lower_slash(jname);
    if (vp_contains_ci(n, "weapon") || vp_contains_ci(n, "gun") || vp_contains_ci(n, "muzzle") ||
        vp_contains_ci(n, "barrel") || vp_contains_ci(n, "blade") || vp_contains_ci(n, "shield")) {
        return ZONE_WEAPON;
    }
    if (vp_contains_ci(n, "head") || vp_contains_ci(n, "neck") || vp_contains_ci(n, "jaw") ||
        vp_contains_ci(n, "eye") || vp_contains_ci(n, "skull") || vp_contains_ci(n, "horn")) {
        return ZONE_HEAD;
    }
    if (vp_contains_ci(n, "arm") || vp_contains_ci(n, "hand") || vp_contains_ci(n, "wrist") ||
        vp_contains_ci(n, "elbow") || vp_contains_ci(n, "clav") || vp_contains_ci(n, "shoulder") ||
        vp_contains_ci(n, "finger") || vp_contains_ci(n, "thumb")) {
        return ZONE_ARMS;
    }
    if (vp_contains_ci(n, "leg") || vp_contains_ci(n, "thigh") || vp_contains_ci(n, "knee") ||
        vp_contains_ci(n, "calf") || vp_contains_ci(n, "shin") || vp_contains_ci(n, "ankle") ||
        vp_contains_ci(n, "foot") || vp_contains_ci(n, "toe")) {
        return ZONE_LEGS;
    }
    return ZONE_TORSO;
}

static void vp_mat4_from_trs(const float t[3], const float q[4], const float s[3], float out[16])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float xx = x * x, yy = y * y, zz = z * z;
    float xy = x * y, xz = x * z, yz = y * z;
    float wx = w * x, wy = w * y, wz = w * z;
    out[0] = (1.0f - 2.0f * (yy + zz)) * s[0];
    out[1] = (2.0f * (xy - wz)) * s[1];
    out[2] = (2.0f * (xz + wy)) * s[2];
    out[3] = t[0];
    out[4] = (2.0f * (xy + wz)) * s[0];
    out[5] = (1.0f - 2.0f * (xx + zz)) * s[1];
    out[6] = (2.0f * (yz - wx)) * s[2];
    out[7] = t[1];
    out[8] = (2.0f * (xz - wy)) * s[0];
    out[9] = (2.0f * (yz + wx)) * s[1];
    out[10] = (1.0f - 2.0f * (xx + yy)) * s[2];
    out[11] = t[2];
    out[12] = 0.0f; out[13] = 0.0f; out[14] = 0.0f; out[15] = 1.0f;
}

static void vp_mat4_mul16(const float a[16], const float b[16], float out[16])
{
    for (int r = 0; r < 4; r++) {
        for (int c = 0; c < 4; c++) {
            out[r * 4 + c] = a[r * 4 + 0] * b[0 * 4 + c] +
                             a[r * 4 + 1] * b[1 * 4 + c] +
                             a[r * 4 + 2] * b[2 * 4 + c] +
                             a[r * 4 + 3] * b[3 * 4 + c];
        }
    }
}

struct VpSceneBuilder {
    DfUiApp *app = nullptr;
    RealStageScene &out;
    std::vector<VpModFile> mod_files;
    std::vector<VpMat> materials;
    bool bounds_valid = false;

    explicit VpSceneBuilder(DfUiApp *a, RealStageScene &s) : app(a), out(s) {
        if (app && !app->active_mod_dir.empty() && df_ui_dir_exists(app->active_mod_dir)) {
            vp_scan_mod_dir(app->active_mod_dir, "", 0, mod_files);
            std::sort(mod_files.begin(), mod_files.end(), [](const VpModFile &x, const VpModFile &y) {
                return x.low_rel < y.low_rel;
            });
        }
    }

    void expand_pt(Vec3 p) {
        if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z)) return;
        if (!bounds_valid) {
            out.bounds_min = p;
            out.bounds_max = p;
            bounds_valid = true;
            return;
        }
        out.bounds_min.x = std::min(out.bounds_min.x, p.x);
        out.bounds_min.y = std::min(out.bounds_min.y, p.y);
        out.bounds_min.z = std::min(out.bounds_min.z, p.z);
        out.bounds_max.x = std::max(out.bounds_max.x, p.x);
        out.bounds_max.y = std::max(out.bounds_max.y, p.y);
        out.bounds_max.z = std::max(out.bounds_max.z, p.z);
    }

    bool find_mod_file(const std::string &ref, const char *const *exts, size_t ext_cnt, VpModFile &out_f) const {
        if (ref.empty() || mod_files.empty()) return false;
        std::string low = vp_lower_slash(ref);
        while (!low.empty() && low.front() == '/') low.erase(low.begin());
        auto has_ok_ext = [&](const std::string &p) -> bool {
            if (ext_cnt == 0) return true;
            for (size_t e = 0; e < ext_cnt; e++) {
                if (vp_ends_ci(p, exts[e])) return true;
            }
            return false;
        };
        for (const VpModFile &f : mod_files) {
            if (!has_ok_ext(f.low_rel)) continue;
            if (f.low_rel == low) { out_f = f; return true; }
            for (size_t e = 0; e < ext_cnt; e++) {
                if (f.low_rel == low + exts[e]) { out_f = f; return true; }
            }
        }
        std::string key = vp_norm_key(ref);
        for (const VpModFile &f : mod_files) {
            if (!has_ok_ext(f.low_rel)) continue;
            if (vp_norm_key(f.low_rel) == key) { out_f = f; return true; }
        }
        if (key.find('/') == std::string::npos) {
            std::string st = vp_stem(key);
            for (const VpModFile &f : mod_files) {
                if (!has_ok_ext(f.low_rel)) continue;
                if (!st.empty() && vp_stem(f.low_rel) == st) { out_f = f; return true; }
            }
        }
        return false;
    }

    bool read_stock_bytes(const std::string &ref, const std::vector<std::string> &candidates,
                          std::vector<uint8_t> &out_bytes) const {
        out_bytes.clear();
        if (!app || !app->core.has_doom_install) return false;
        auto try_one = [&](const std::string &p) -> bool {
            if (p.empty()) return false;
            unsigned char *sb = nullptr;
            size_t slen = 0;
            if (df_core_stock_read(&app->core, p.c_str(), &sb, &slen) && sb && slen > 0) {
                out_bytes.assign(sb, sb + slen);
                std::free(sb);
                return true;
            }
            if (sb) std::free(sb);
            return false;
        };
        if (try_one(vp_lower_slash(ref))) return true;
        for (const std::string &c : candidates) {
            if (try_one(c)) return true;
        }
        return false;
    }

    int load_texture(const std::string &ref) {
        if (ref.empty()) return -1;
        std::string key = vp_norm_key(ref);
        for (size_t i = 0; i < out.textures.size(); i++) {
            if (out.textures[i].key == key) return (int)i;
        }

        static const char *const kImgExts[] = {".bimage", ".png", ".tga", ".jpg", ".bmp", ".mega2"};
        VpModFile mf;
        if (find_mod_file(ref, kImgExts, 6, mf)) {
            if (vp_ends_ci(mf.low_rel, ".bimage")) {
                std::vector<uint8_t> raw;
                VpTex td;
                td.key = key;
                if (df_ui_read_file(mf.abs, raw) && vp_decode_bimage_bytes(raw.data(), raw.size(), td)) {
                    out.textures.push_back(std::move(td));
                    return (int)out.textures.size() - 1;
                }
            } else if (vp_ends_ci(mf.low_rel, ".mega2")) {
                df_mega2_info_t minfo{};
                df_diag_list_t ign{};
                df_diag_list_init(&ign);
                if (df_core_mega2_inspect(mf.abs.c_str(), &minfo, &ign) && minfo.num_levels > 0) {
                    for (uint32_t lv = 0; lv < minfo.num_levels; lv++) {
                        unsigned char *trgba = nullptr;
                        int tw = 0, th = 0;
                        if (df_core_mega2_decode_tile(mf.abs.c_str(), lv, 0, 0, DF_MEGA2_CH_ALBEDO, 1,
                                                      &trgba, &tw, &th, &ign) && trgba && tw > 0 && th > 0) {
                            VpTex td;
                            td.key = key;
                            td.w = (uint32_t)tw;
                            td.h = (uint32_t)th;
                            td.rgba.assign(trgba, trgba + (size_t)tw * (size_t)th * 4u);
                            std::free(trgba);
                            vp_downscale_max512(td.w, td.h, td.rgba);
                            df_diag_list_free(&ign);
                            out.textures.push_back(std::move(td));
                            return (int)out.textures.size() - 1;
                        }
                    }
                }
                df_diag_list_free(&ign);
            } else {
                uint8_t *rgba = nullptr;
                int tw = 0, th = 0;
                df_diag_list_t ign{};
                df_diag_list_init(&ign);
                if (df_image_load_rgba8(mf.abs.c_str(), &rgba, &tw, &th, &ign) && rgba && tw > 0 && th > 0) {
                    VpTex td;
                    td.key = key;
                    td.w = (uint32_t)tw;
                    td.h = (uint32_t)th;
                    td.rgba.assign(rgba, rgba + (size_t)tw * (size_t)th * 4u);
                    std::free(rgba);
                    vp_downscale_max512(td.w, td.h, td.rgba);
                    df_diag_list_free(&ign);
                    out.textures.push_back(std::move(td));
                    return (int)out.textures.size() - 1;
                }
                if (rgba) std::free(rgba);
                df_diag_list_free(&ign);
            }
        }

        /* Stock .bimage fallback */
        std::vector<uint8_t> sbytes;
        std::vector<std::string> scands = {
            "generated/image/" + key + ".bimage",
            key + ".bimage"
        };
        if (read_stock_bytes(ref, scands, sbytes)) {
            VpTex td;
            td.key = key;
            if (vp_decode_bimage_bytes(sbytes.data(), sbytes.size(), td)) {
                out.textures.push_back(std::move(td));
                return (int)out.textures.size() - 1;
            }
        }
        /* Offline stock .vmtr + _vmtr_sq1..16.mega2 virtual-texture crop fallback */
        if (app && app->core.has_doom_install && app->core.doom_root[0]) {
            uint32_t vw = 0, vh = 0;
            std::vector<uint8_t> va, ve;
            if (df_stock_vt::decode_material_rgba8(app->core.doom_root, key, 512u, false, vw, vh, va, ve) &&
                vw > 0 && vh > 0 && !va.empty()) {
                VpTex td;
                td.key = key;
                td.w = vw;
                td.h = vh;
                td.rgba = std::move(va);
                out.textures.push_back(std::move(td));
                return (int)out.textures.size() - 1;
            }
        }
        return -1;
    }

    VpMat parse_material_decl_text(const std::string &name_key, const std::string &txt) {
        VpMat m;
        m.name = name_key;
        m.is_gui_2d = df_stock_vt::is_gui_2d_material(name_key, txt);
        if (vp_contains_ci(txt, "twosided") || vp_contains_ci(txt, "two_sided") || vp_contains_ci(txt, "nosided")) {
            m.twosided = true;
        }
        if (vp_contains_ci(txt, "alphatest") || vp_contains_ci(txt, "alpha_test") ||
            vp_contains_ci(txt, "outsidetrans") || vp_contains_ci(txt, "covermap")) {
            m.alpha_mode = 1;
        } else if (vp_contains_ci(txt, "translucent") || vp_contains_ci(txt, "basicblend")) {
            m.alpha_mode = 2;
        }
        if (vp_contains_ci(txt, "basicemissive") || vp_contains_ci(txt, "rgb_emission")) {
            m.is_emissive = true;
        }

        bool saw_color2 = false;
        size_t pos = 0;
        while (pos < txt.size()) {
            size_t eol = txt.find('\n', pos);
            std::string line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
            pos = (eol == std::string::npos) ? txt.size() : (eol + 1);
            size_t cmt = line.find("//");
            if (cmt != std::string::npos) line.erase(cmt);

            const char *s = line.c_str();
            while (*s && std::isspace((unsigned char)*s)) ++s;
            if (!*s) continue;
            const char *ke = s;
            while (*ke && (std::isalnum((unsigned char)*ke) || *ke == '_')) ++ke;
            std::string key = vp_lower_slash(std::string(s, (size_t)(ke - s)));
            const char *rest = ke;
            while (*rest && (std::isspace((unsigned char)*rest) || *rest == '=')) ++rest;

            std::string qval;
            bool has_q = vp_extract_quoted(rest, qval);
            if (!has_q && *rest && *rest != '{' && *rest != '}' &&
                !std::isdigit((unsigned char)*rest) && *rest != '-' && *rest != '+') {
                const char *ve = rest;
                while (*ve && !std::isspace((unsigned char)*ve) && *ve != ';') ++ve;
                std::string tok(rest, (size_t)(ve - rest));
                if (tok.find('/') != std::string::npos) { qval = tok; has_q = true; }
            }

            if (key == "color" || key == "tint" || key == "albedotint" || key == "base_color") {
                float v[4]{};
                if (vp_parse_floats(rest, v, 4) >= 3) {
                    m.albedo[0] = clampf(v[0], 0.0f, 1.0f);
                    m.albedo[1] = clampf(v[1], 0.0f, 1.0f);
                    m.albedo[2] = clampf(v[2], 0.0f, 1.0f);
                }
            } else if (key == "color2") {
                float v[4]{};
                int nf = vp_parse_floats(rest, v, 4);
                if (nf >= 3) {
                    saw_color2 = true;
                    float gain = (nf >= 4 && v[3] > 0.0f) ? v[3] : 1.0f;
                    m.emissive[0] = std::max(0.0f, v[0] * gain);
                    m.emissive[1] = std::max(0.0f, v[1] * gain);
                    m.emissive[2] = std::max(0.0f, v[2] * gain);
                    if (m.emissive[0] + m.emissive[1] + m.emissive[2] > 0.01f) m.is_emissive = true;
                }
            } else if (key == "emissive_power" || key == "emissivescale" || key == "glow" || key == "baseglow") {
                float v = 0.0f;
                if (vp_parse_floats(rest, &v, 1) == 1 && v > 0.0f) {
                    m.is_emissive = true;
                    if (!saw_color2) {
                        m.emissive[0] = m.emissive[1] = m.emissive[2] = v;
                    }
                }
            } else if (key == "roughness") {
                float v = 0.5f;
                if (vp_parse_floats(rest, &v, 1) == 1) m.rough = clampf(v, 0.04f, 1.0f);
            } else if (key == "smoothness") {
                float v = 0.5f;
                if (vp_parse_floats(rest, &v, 1) == 1) m.rough = clampf(1.0f - v, 0.04f, 1.0f);
            } else if (key == "metallic" || key == "metalness") {
                float v = 0.0f;
                if (vp_parse_floats(rest, &v, 1) == 1) m.metal = clampf(v, 0.0f, 1.0f);
            } else if (key == "alphatest" || key == "alpha_test") {
                float v = 0.5f;
                if (vp_parse_floats(rest, &v, 1) == 1 && v > 0.0f && v < 1.0f) m.alpha_cutoff = v;
                m.alpha_mode = 1;
            } else if (has_q) {
                if (key == "albedo" || key == "diffusemap" || key == "colormap" || key == "basecolor" ||
                    key == "map" || key == "image" || key == "texture" || key == "layer1" || key == "transmap") {
                    int ti = load_texture(qval);
                    if (ti >= 0) {
                        m.albedo_tex = ti;
                        m.albedo[0] = m.albedo[1] = m.albedo[2] = 1.0f;
                    }
                } else if (key == "emissive" || key == "emissivemap" || key == "glowmap") {
                    int ti = load_texture(qval);
                    if (ti >= 0) {
                        m.emissive_tex = ti;
                        m.is_emissive = true;
                        if (!saw_color2) {
                            m.emissive[0] = m.emissive[1] = m.emissive[2] = 1.4f;
                        }
                    }
                }
            }
        }
        if (m.is_emissive && !saw_color2 && m.emissive[0] <= 0.0f && m.emissive[1] <= 0.0f && m.emissive[2] <= 0.0f) {
            m.emissive[0] = 1.2f; m.emissive[1] = 0.55f; m.emissive[2] = 0.16f;
        }
        if (m.albedo_tex < 0 && !m.is_gui_2d && app && app->core.has_doom_install && app->core.doom_root[0]) {
            bool want_em = m.is_emissive || vp_contains_ci(txt, "bloommaskscale");
            uint32_t vw = 0, vh = 0;
            std::vector<uint8_t> va, ve;
            if (df_stock_vt::decode_material_rgba8(app->core.doom_root, name_key, 512u, want_em, vw, vh, va, ve) &&
                vw > 0 && vh > 0 && !va.empty()) {
                VpTex td;
                td.key = name_key;
                td.w = vw;
                td.h = vh;
                td.rgba = std::move(va);
                m.albedo_tex = (int)out.textures.size();
                m.albedo[0] = m.albedo[1] = m.albedo[2] = 1.0f;
                out.textures.push_back(std::move(td));
                if (!ve.empty()) {
                    VpTex ed;
                    ed.key = name_key + "__em";
                    ed.w = vw;
                    ed.h = vh;
                    ed.rgba = std::move(ve);
                    m.emissive_tex = (int)out.textures.size();
                    m.is_emissive = true;
                    if (!saw_color2) { m.emissive[0] = m.emissive[1] = m.emissive[2] = 1.6f; }
                    out.textures.push_back(std::move(ed));
                }
            }
        }
        return m;
    }

    int resolve_material(const char *mat_ref, int surf_idx = 0) {
        std::string key = (mat_ref && mat_ref[0]) ? vp_norm_key(mat_ref) : ("__surf_" + std::to_string(surf_idx));
        for (size_t i = 0; i < materials.size(); i++) {
            if (materials[i].name == key) return (int)i;
        }

        /* Look for material .decl in mod or stock */
        std::string decl_txt;
        for (const VpModFile &f : mod_files) {
            if (!vp_ends_ci(f.low_rel, ".decl")) continue;
            if (f.low_rel.compare(0, 10, "materials/") != 0 && !vp_contains_ci(f.low_rel, "decls/material/")) continue;
            if (vp_norm_key(f.low_rel) == key || vp_stem(f.low_rel) == vp_stem(key)) {
                df_ui_read_text_file(f.abs, decl_txt);
                break;
            }
        }
        if (decl_txt.empty() && mat_ref && mat_ref[0]) {
            std::vector<uint8_t> sb;
            std::vector<std::string> cands = {
                "generated/decls/material/" + key + ".decl",
                "materials/" + key + ".decl"
            };
            if (read_stock_bytes(mat_ref, cands, sb)) {
                decl_txt.assign(reinterpret_cast<const char *>(sb.data()), sb.size());
            }
        }

        VpMat m;
        if (!decl_txt.empty()) {
            m = parse_material_decl_text(key, decl_txt);
        } else {
            m.name = key;
            int tidx = (mat_ref && mat_ref[0]) ? load_texture(mat_ref) : -1;
            if (tidx >= 0) {
                m.albedo_tex = tidx;
                m.albedo[0] = m.albedo[1] = m.albedo[2] = 1.0f;
            } else {
                static const float kPalette[4][3] = {
                    {0.34f, 0.38f, 0.43f},
                    {0.22f, 0.24f, 0.28f},
                    {0.46f, 0.42f, 0.36f},
                    {0.28f, 0.34f, 0.36f}
                };
                const float *pal = kPalette[(unsigned)surf_idx & 3u];
                m.albedo[0] = pal[0]; m.albedo[1] = pal[1]; m.albedo[2] = pal[2];
                m.rough = 0.44f;
                m.metal = 0.25f;
            }
        }
        materials.push_back(m);
        return (int)materials.size() - 1;
    }

    VpBatch &acquire_batch(int pass_role, const VpMat &mat) {
        for (VpBatch &b : out.batches) {
            if (b.pass_role == pass_role &&
                b.albedo_tex == mat.albedo_tex &&
                b.emissive_tex == mat.emissive_tex &&
                b.alpha_mode == mat.alpha_mode &&
                b.twosided == mat.twosided) {
                return b;
            }
        }
        VpBatch nb;
        nb.pass_role = pass_role;
        nb.albedo_tex = mat.albedo_tex;
        nb.emissive_tex = mat.emissive_tex;
        nb.alpha_mode = mat.alpha_mode;
        nb.alpha_cutoff = mat.alpha_cutoff;
        nb.twosided = mat.twosided;
        out.batches.push_back(std::move(nb));
        return out.batches.back();
    }

    void push_tri(VpBatch &b,
                  Vec3 p0, Vec3 p1, Vec3 p2,
                  Vec3 n0, Vec3 n1, Vec3 n2,
                  float u0, float v0, float u1, float v1, float u2, float v2,
                  const float col0[3], const float col1[3], const float col2[3],
                  const VpMat &mat, unsigned char zone, uint32_t extra_flags,
                  unsigned char wire_mask = 0x7u)
    {
        uint32_t fl = extra_flags | (mat.is_emissive ? VP_F_EMISSIVE : 0u);
        const Vec3 ps[3] = {p0, p1, p2};
        const Vec3 ns[3] = {n0, n1, n2};
        const float us[3] = {u0, u1, u2};
        const float vs[3] = {v0, v1, v2};
        const float *cs[3] = {col0, col1, col2};
        const float bx[3] = {1.0f, 0.0f, 0.0f};
        const float by[3] = {0.0f, 1.0f, 0.0f};

        for (int k = 0; k < 3; k++) {
            VpVert vv;
            vv.px = ps[k].x; vv.py = ps[k].y; vv.pz = ps[k].z; vv.metal = mat.metal;
            vv.nx = ns[k].x; vv.ny = ns[k].y; vv.nz = ns[k].z; vv.zone = (float)zone;
            vv.u = us[k];    vv.v = vs[k];    vv.bary0 = bx[k]; vv.bary1 = by[k];
            vv.ar = mat.albedo[0] * cs[k][0];
            vv.ag = mat.albedo[1] * cs[k][1];
            vv.ab = mat.albedo[2] * cs[k][2];
            vv.rough = mat.rough;
            vv.er = mat.emissive[0];
            vv.eg = mat.emissive[1];
            vv.eb = mat.emissive[2];
            vv.flags = (float)fl;
            b.verts.push_back(vv);
            if (b.pass_role == 0) expand_pt(ps[k]);
        }

        if (b.pass_role == 0) {
            out.visual_tris++;
            if (wire_mask & 0x1u) vp_push_line(out.wire_lines, p0, p1, 0.52f, 0.76f, 1.0f, 0.68f);
            if (wire_mask & 0x2u) vp_push_line(out.wire_lines, p1, p2, 0.52f, 0.76f, 1.0f, 0.68f);
            if (wire_mask & 0x4u) vp_push_line(out.wire_lines, p2, p0, 0.52f, 0.76f, 1.0f, 0.68f);
        }
    }

    bool load_bmodel_bytes(const uint8_t *data, size_t len) {
        df_bmodel_parsed_t bm{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        bool loaded = false;
        if (df_bmodel_parse(data, len, &bm, &ign)) {
            for (uint32_t s = 0; s < bm.surface_count; s++) {
                const df_bmodel_surface_t &sf = bm.surfaces[s];
                if (sf.vert_count == 0 || sf.index_count < 3u) continue;
                int midx = resolve_material(sf.material, (int)s);
                const VpMat mat = materials[(size_t)midx];
                VpBatch &batch = acquire_batch(0, mat);

                std::vector<Vec3> pos(sf.vert_count), nrm(sf.vert_count);
                std::vector<float> uvs((size_t)sf.vert_count * 2u), cols((size_t)sf.vert_count * 3u, 1.0f);
                for (uint32_t v = 0; v < sf.vert_count; v++) {
                    const uint8_t *dv = sf.verts_raw + (size_t)v * 48u;
                    pos[v] = {vp_bef32(dv + 0x00), vp_bef32(dv + 0x04), vp_bef32(dv + 0x08)};
                    uvs[(size_t)v * 2u + 0u] = vp_bef32(dv + 0x0C);
                    uvs[(size_t)v * 2u + 1u] = vp_bef32(dv + 0x10);
                    nrm[v] = v3_norm({vp_snorm8(dv[0x14]), vp_snorm8(dv[0x15]), vp_snorm8(dv[0x16])});
                    uint8_t c0 = dv[0x1C], c1 = dv[0x1D], c2 = dv[0x1E], c3 = dv[0x1F];
                    if (c0 || c1 || c2 || c3) {
                        cols[(size_t)v * 3u + 0u] = (float)c0 / 255.0f;
                        cols[(size_t)v * 3u + 1u] = (float)c1 / 255.0f;
                        cols[(size_t)v * 3u + 2u] = (float)c2 / 255.0f;
                    }
                }
                for (uint32_t i = 0; i + 2 < sf.index_count; i += 3u) {
                    /* DOOM 2016 .bmodel stores clockwise front faces; emit (i0, i2, i1) for GL_CCW */
                    uint16_t i0 = sf.indices[i], i1 = sf.indices[i + 2], i2 = sf.indices[i + 1];
                    if (i0 >= sf.vert_count || i1 >= sf.vert_count || i2 >= sf.vert_count) continue;
                    push_tri(batch, pos[i0], pos[i1], pos[i2], nrm[i0], nrm[i1], nrm[i2],
                             uvs[(size_t)i0 * 2u], uvs[(size_t)i0 * 2u + 1u],
                             uvs[(size_t)i1 * 2u], uvs[(size_t)i1 * 2u + 1u],
                             uvs[(size_t)i2 * 2u], uvs[(size_t)i2 * 2u + 1u],
                             &cols[(size_t)i0 * 3u], &cols[(size_t)i1 * 3u], &cols[(size_t)i2 * 3u],
                             mat, ZONE_NONE, 0u, 0x7u);
                    loaded = true;
                }
            }
            df_bmodel_free(&bm);
        }
        df_diag_list_free(&ign);
        return loaded;
    }

    bool load_bmd6model_bytes(const uint8_t *data, size_t len, bool &out_used_skeletal_anim) {
        out_used_skeletal_anim = false;
        df_md6mesh_parsed_t mm{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (!df_md6mesh_parse(data, len, &mm, &ign)) {
            df_diag_list_free(&ign);
            return false;
        }

        /* Locate matching .bmd6skl in mod or stock */
        df_md6skl_parsed_t skl{};
        bool has_skl = false;
        static const char *const kSklExts[] = {".bmd6skl"};
        VpModFile sklf;
        std::vector<uint8_t> skl_raw;
        if ((mm.skeleton_name[0] && find_mod_file(mm.skeleton_name, kSklExts, 1, sklf) && df_ui_read_file(sklf.abs, skl_raw)) ||
            (!mod_files.empty() && find_mod_file(".bmd6skl", kSklExts, 1, sklf) && df_ui_read_file(sklf.abs, skl_raw))) {
            has_skl = (df_md6skl_parse(skl_raw.data(), skl_raw.size(), &skl, &ign) != 0);
        } else if (mm.skeleton_name[0]) {
            std::string skey = vp_norm_key(mm.skeleton_name);
            std::vector<std::string> scands = {
                mm.skeleton_name,
                "generated/skeleton/md6/" + skey + ".bmd6skl",
                skey + ".bmd6skl"
            };
            if (read_stock_bytes(mm.skeleton_name, scands, skl_raw)) {
                has_skl = (df_md6skl_parse(skl_raw.data(), skl_raw.size(), &skl, &ign) != 0);
            }
        }

        float skin_mats[256][16];
        unsigned char joint_zones[256];
        for (int j = 0; j < 256; j++) {
            std::memset(skin_mats[j], 0, sizeof(skin_mats[j]));
            skin_mats[j][0] = skin_mats[j][5] = skin_mats[j][10] = skin_mats[j][15] = 1.0f;
            joint_zones[j] = ZONE_TORSO;
        }

        if (has_skl && skl.num_joints > 0) {
            uint32_t nj = std::min<uint32_t>(skl.num_joints, 256u);
            float anim_q[256][4]{};
            float anim_t[256][3]{};
            uint8_t has_r[256]{};
            uint8_t has_t[256]{};

            bool want_anim = (app && (app->vp_total_frames > 0 || !app->vp_anim_path.empty())) || !out.active_anim_override.empty();
            if (want_anim) {
                std::string req_anim = !out.active_anim_override.empty() ? out.active_anim_override : (app ? app->vp_anim_path : std::string());
                std::vector<uint8_t> araw;
                bool got_anim = false;
                if (!req_anim.empty()) {
                    static const char *const kAnimExts[] = {".bmd6anim"};
                    VpModFile af;
                    if (find_mod_file(req_anim, kAnimExts, 1, af) && df_ui_read_file(af.abs, araw)) {
                        got_anim = true;
                    } else if (df_ui_file_exists(req_anim) && df_ui_read_file(req_anim, araw)) {
                        got_anim = true;
                    } else {
                        std::string akey = vp_norm_key(req_anim);
                        std::vector<std::string> acands = {
                            req_anim,
                            "cooked/anim/md6/" + akey + ".bmd6anim",
                            "generated/anim/md6/" + akey + ".bmd6anim",
                            "md6/" + akey + ".bmd6anim",
                            akey + ".bmd6anim"
                        };
                        got_anim = read_stock_bytes(req_anim, acands, araw);
                    }
                }
                if (got_anim && !araw.empty()) {
                    df_md6anim_info_t ainfo{};
                    if (df_md6anim_inspect(araw.data(), araw.size(), &ainfo, &ign) && ainfo.num_frames > 0) {
                        uint32_t f = 0;
                        if (app && app->vp_total_frames > 0) {
                            float ph = df_ui_viewport_frame_phase(app->vp_frame, app->vp_total_frames);
                            f = std::min<uint32_t>((uint32_t)(ph * (float)ainfo.num_frames + 0.5f), ainfo.num_frames - 1u);
                        }
                        if (df_md6anim_decode_frame(araw.data(), araw.size(), f, nj, anim_q, anim_t, has_r, has_t, &ign)) {
                            out_used_skeletal_anim = true;
                        }
                    }
                } else if (req_anim.empty()) {
                    for (const VpModFile &af : mod_files) {
                        if (!vp_ends_ci(af.low_rel, ".bmd6anim")) continue;
                        std::vector<uint8_t> fraw;
                        df_md6anim_info_t ainfo{};
                        if (df_ui_read_file(af.abs, fraw) && df_md6anim_inspect(fraw.data(), fraw.size(), &ainfo, &ign) &&
                            ainfo.num_frames > 0) {
                            float ph = df_ui_viewport_frame_phase(app->vp_frame, app->vp_total_frames);
                            uint32_t f = std::min<uint32_t>((uint32_t)(ph * (float)ainfo.num_frames + 0.5f), ainfo.num_frames - 1u);
                            if (df_md6anim_decode_frame(fraw.data(), fraw.size(), f, nj, anim_q, anim_t, has_r, has_t, &ign)) {
                                out_used_skeletal_anim = true;
                            }
                            break;
                        }
                    }
                }
            }

            std::vector<float> world_m((size_t)nj * 16u, 0.0f);
            for (uint32_t j = 0; j < nj; j++) {
                const df_md6skl_joint_t &sj = skl.joints[j];
                joint_zones[j] = vp_classify_joint_zone(sj.name);
                const float *q = has_r[j] ? anim_q[j] : sj.local_quat;
                const float *t = has_t[j] ? anim_t[j] : sj.local_trans;
                float s[3] = {sj.local_scale[0], sj.local_scale[1], sj.local_scale[2]};
                if (std::fabs(s[0]) < 1e-5f && std::fabs(s[1]) < 1e-5f && std::fabs(s[2]) < 1e-5f) {
                    s[0] = s[1] = s[2] = 1.0f;
                }
                float loc[16];
                vp_mat4_from_trs(t, q, s, loc);
                float *wj = &world_m[(size_t)j * 16u];
                if (sj.parent >= 0 && (uint32_t)sj.parent < j) {
                    vp_mat4_mul16(&world_m[(size_t)sj.parent * 16u], loc, wj);
                } else {
                    std::memcpy(wj, loc, sizeof(loc));
                }
                if (sj.name[0]) {
                    std::string jlow = sj.name;
                    for (char &ch : jlow) ch = (char)tolower((unsigned char)ch);
                    out.posed_joints[jlow] = {wj[3], wj[7], wj[11]};
                }
                float inv_b[16];
                std::memcpy(inv_b, sj.inv_bind, 12 * sizeof(float));
                inv_b[12] = inv_b[13] = inv_b[14] = 0.0f; inv_b[15] = 1.0f;
                vp_mat4_mul16(wj, inv_b, skin_mats[j]);
            }
        }

        const float white[3] = {1.0f, 1.0f, 1.0f};
        bool loaded = false;
        for (uint32_t m = 0; m < mm.mesh_count; m++) {
            const df_md6mesh_surface_t &sf = mm.meshes[m];
            if (sf.num_verts == 0 || sf.num_tris == 0) continue;
            int midx = resolve_material(sf.material, (int)m);
            const VpMat mat = materials[(size_t)midx];
            VpBatch &batch = acquire_batch(0, mat);

            std::vector<Vec3> pos(sf.num_verts), nrm(sf.num_verts);
            std::vector<float> uvs((size_t)sf.num_verts * 2u);
            std::vector<unsigned char> zones(sf.num_verts, ZONE_TORSO);

            for (uint32_t v = 0; v < sf.num_verts; v++) {
                const uint8_t *dv = sf.verts_raw + (size_t)v * 48u;
                Vec3 bp = {vp_bef32(dv + 0x00), vp_bef32(dv + 0x04), vp_bef32(dv + 0x08)};
                uvs[(size_t)v * 2u + 0u] = vp_bef32(dv + 0x0C);
                uvs[(size_t)v * 2u + 1u] = vp_bef32(dv + 0x10);
                Vec3 bn = v3_norm({vp_snorm8(dv[0x14]), vp_snorm8(dv[0x15]), vp_snorm8(dv[0x16])});

                float w1 = (float)(dv[0x1B] & 0x7Fu) / 254.0f;
                float w2 = (float)((dv[0x17] >> 4) & 0x0Fu) / 45.0f;
                float w3 = (float)(dv[0x17] & 0x0Fu) / 60.0f;
                float w0 = std::max(0.0f, 1.0f - (w1 + w2 + w3));
                float ws[4] = {w0, w1, w2, w3};
                float wsum = w0 + w1 + w2 + w3;
                if (wsum > 1e-6f) { for (int k = 0; k < 4; k++) ws[k] /= wsum; }
                else { ws[0] = 1.0f; ws[1] = ws[2] = ws[3] = 0.0f; }

                uint8_t js[4];
                int dom_j = 0;
                float best_w = -1.0f;
                for (int k = 0; k < 4; k++) {
                    uint32_t j = sf.joint_offset + (uint32_t)dv[0x1C + k];
                    if (mm.joint_remap && j < mm.joint_remap_len) j = mm.joint_remap[j];
                    js[k] = (uint8_t)(j <= 255u ? j : 0u);
                    if (ws[k] > best_w) { best_w = ws[k]; dom_j = js[k]; }
                }
                zones[v] = has_skl ? joint_zones[dom_j] : ZONE_TORSO;

                if (has_skl) {
                    Vec3 sp = {0, 0, 0}, sn = {0, 0, 0};
                    for (int k = 0; k < 4; k++) {
                        if (ws[k] <= 1e-5f) continue;
                        const float *sm = skin_mats[js[k]];
                        sp.x += (sm[0] * bp.x + sm[1] * bp.y + sm[2] * bp.z + sm[3]) * ws[k];
                        sp.y += (sm[4] * bp.x + sm[5] * bp.y + sm[6] * bp.z + sm[7]) * ws[k];
                        sp.z += (sm[8] * bp.x + sm[9] * bp.y + sm[10] * bp.z + sm[11]) * ws[k];
                        sn.x += (sm[0] * bn.x + sm[1] * bn.y + sm[2] * bn.z) * ws[k];
                        sn.y += (sm[4] * bn.x + sm[5] * bn.y + sm[6] * bn.z) * ws[k];
                        sn.z += (sm[8] * bn.x + sm[9] * bn.y + sm[10] * bn.z) * ws[k];
                    }
                    pos[v] = sp;
                    nrm[v] = v3_norm(sn);
                } else {
                    pos[v] = bp;
                    nrm[v] = bn;
                }
            }

            for (uint32_t t = 0; t < sf.num_tris; t++) {
                /* DOOM 2016 .bmd6model stores clockwise front faces; emit (i0, i2, i1) for GL_CCW */
                uint16_t i0 = sf.indices[t * 3u], i1 = sf.indices[t * 3u + 2u], i2 = sf.indices[t * 3u + 1u];
                if (i0 >= sf.num_verts || i1 >= sf.num_verts || i2 >= sf.num_verts) continue;
                push_tri(batch, pos[i0], pos[i1], pos[i2], nrm[i0], nrm[i1], nrm[i2],
                         uvs[(size_t)i0 * 2u], uvs[(size_t)i0 * 2u + 1u],
                         uvs[(size_t)i1 * 2u], uvs[(size_t)i1 * 2u + 1u],
                         uvs[(size_t)i2 * 2u], uvs[(size_t)i2 * 2u + 1u],
                         white, white, white, mat, zones[i0], 0u, 0x7u);
                loaded = true;
            }
        }

        if (has_skl) df_md6skl_free(&skl);
        df_md6mesh_free(&mm);
        df_diag_list_free(&ign);
        return loaded;
    }

    bool load_dmodel_or_pmodel_bytes(const uint8_t *data, size_t len, bool is_pmodel) {
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        const float white[3] = {1.0f, 1.0f, 1.0f};
        bool loaded = false;

        if (is_pmodel) {
            df_pmodel_info_t pinfo{};
            if (df_pmodel_inspect(data, len, &pinfo, &ign) && pinfo.quad_count > 0 &&
                12u + (size_t)pinfo.vert_count * 48u <= len) {
                int midx = resolve_material("", 0);
                const VpMat mat = materials[(size_t)midx];
                VpBatch &batch = acquire_batch(0, mat);
                std::vector<Vec3> pos(pinfo.vert_count), nrm(pinfo.vert_count);
                std::vector<float> uvs((size_t)pinfo.vert_count * 2u);
                for (uint32_t v = 0; v < pinfo.vert_count; v++) {
                    const uint8_t *dv = data + 12u + (size_t)v * 48u;
                    pos[v] = {vp_bef32(dv), vp_bef32(dv + 4), vp_bef32(dv + 8)};
                    uvs[(size_t)v * 2u] = vp_bef32(dv + 12);
                    uvs[(size_t)v * 2u + 1u] = vp_bef32(dv + 16);
                    nrm[v] = v3_norm({vp_snorm8(dv[20]), vp_snorm8(dv[21]), vp_snorm8(dv[22])});
                }
                for (uint32_t q = 0; q < pinfo.quad_count; q++) {
                    uint32_t b = q * 4u;
                    if (b + 3u >= pinfo.vert_count) break;
                    push_tri(batch, pos[b], pos[b + 1], pos[b + 3], nrm[b], nrm[b + 1], nrm[b + 3],
                             uvs[b * 2u], uvs[b * 2u + 1u], uvs[(b + 1) * 2u], uvs[(b + 1) * 2u + 1u],
                             uvs[(b + 3) * 2u], uvs[(b + 3) * 2u + 1u], white, white, white, mat, ZONE_NONE, 0u, 0x3u);
                    push_tri(batch, pos[b], pos[b + 3], pos[b + 2], nrm[b], nrm[b + 3], nrm[b + 2],
                             uvs[b * 2u], uvs[b * 2u + 1u], uvs[(b + 3) * 2u], uvs[(b + 3) * 2u + 1u],
                             uvs[(b + 2) * 2u], uvs[(b + 2) * 2u + 1u], white, white, white, mat, ZONE_NONE, 0u, 0x6u);
                    loaded = true;
                }
            }
        } else {
            df_dmodel_info_t dinfo{};
            if (df_dmodel_inspect(data, len, &dinfo, &ign)) {
                size_t o = 36u;
                if (o + 4u <= len) {
                    uint32_t nh = vp_be32(data + o);
                    o += 4u + (size_t)nh * 0x600u;
                }
                if (o + 4u <= len) {
                    uint32_t nm = vp_be32(data + o);
                    o += 4u;
                    for (uint32_t i = 0; i < nm && o + 4u <= len; i++) {
                        uint32_t sl = vp_le32(data + o);
                        o += 4u + sl;
                    }
                }
                uint32_t nx = 0;
                std::vector<Vec3> coms;
                if (o + 4u <= len) {
                    nx = vp_be32(data + o);
                    o += 4u;
                    coms.resize(nx);
                    for (uint32_t i = 0; i < nx && o + 48u <= len; i++) {
                        const uint8_t *xf = data + o;
                        coms[i] = {vp_bef32(xf + 12u), vp_bef32(xf + 28u), vp_bef32(xf + 44u)};
                        o += 48u;
                    }
                }
                if (o + 4u <= len) {
                    uint32_t ns = vp_be32(data + o);
                    o += 4u;
                    for (uint32_t s = 0; s < ns && o + 4u <= len; s++) {
                        uint32_t sl = vp_le32(data + o);
                        o += 4u;
                        if (o + sl + 16u > len) break;
                        std::string mstr(reinterpret_cast<const char *>(data + o), sl);
                        o += sl;
                        uint32_t nv = vp_be32(data + o + 8u);
                        uint32_t ni = vp_be32(data + o + 12u);
                        o += 16u;
                        if (o + (size_t)nv * 48u + (size_t)ni * 2u > len) break;

                        int midx = resolve_material(mstr.c_str(), (int)s);
                        const VpMat mat = materials[(size_t)midx];
                        VpBatch &batch = acquire_batch(0, mat);
                        std::vector<Vec3> pos(nv), nrm(nv);
                        std::vector<float> uvs((size_t)nv * 2u);
                        for (uint32_t v = 0; v < nv; v++) {
                            const uint8_t *dv = data + o + (size_t)v * 48u;
                            Vec3 p = {vp_bef32(dv), vp_bef32(dv + 4), vp_bef32(dv + 8)};
                            uint32_t pidx = dv[0x1C];
                            if (pidx < nx) p = v3_add(p, coms[pidx]);
                            pos[v] = p;
                            uvs[(size_t)v * 2u] = vp_bef32(dv + 12);
                            uvs[(size_t)v * 2u + 1u] = vp_bef32(dv + 16);
                            nrm[v] = v3_norm({vp_snorm8(dv[20]), vp_snorm8(dv[21]), vp_snorm8(dv[22])});
                        }
                        const uint8_t *ib = data + o + (size_t)nv * 48u;
                        for (uint32_t k = 0; k + 2 < ni; k += 3u) {
                            uint16_t i0 = vp_be16(ib + k * 2u), i1 = vp_be16(ib + (k + 2) * 2u), i2 = vp_be16(ib + (k + 1) * 2u);
                            if (i0 >= nv || i1 >= nv || i2 >= nv) continue;
                            push_tri(batch, pos[i0], pos[i1], pos[i2], nrm[i0], nrm[i1], nrm[i2],
                                     uvs[i0 * 2u], uvs[i0 * 2u + 1u], uvs[i1 * 2u], uvs[i1 * 2u + 1u],
                                     uvs[i2 * 2u], uvs[i2 * 2u + 1u], white, white, white, mat, ZONE_NONE, 0u, 0x7u);
                            loaded = true;
                        }
                        o += (size_t)nv * 48u + (size_t)ni * 2u;
                    }
                }
            }
        }
        df_diag_list_free(&ign);
        return loaded;
    }

    bool load_dcc_mesh_file(const std::string &abs_path) {
        df_scene_t dsc{};
        df_scene_load_opts_t sopts{};
        sopts.scale = 1.0f;
        sopts.z_up = vp_ends_ci(abs_path, ".obj") ? 1 : 0;
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        bool loaded = false;

        if (df_scene_load(abs_path.c_str(), &sopts, &dsc, &ign)) {
            for (uint32_t p = 0; p < dsc.prim_count; p++) {
                const df_scene_prim_t &pr = dsc.prims[p];
                if (pr.vert_count == 0 || pr.index_count < 3u) continue;
                int midx = resolve_material(pr.material, (int)p);
                const VpMat mat = materials[(size_t)midx];
                VpBatch &batch = acquire_batch(0, mat);

                for (uint32_t i = 0; i + 2 < pr.index_count; i += 3u) {
                    /* df_scene_load outputs DOOM 2016 clockwise front faces; emit (i0, i2, i1) for GL_CCW */
                    uint32_t i0 = pr.indices[i], i1 = pr.indices[i + 2], i2 = pr.indices[i + 1];
                    if (i0 >= pr.vert_count || i1 >= pr.vert_count || i2 >= pr.vert_count) continue;
                    const df_scene_vertex_t &v0 = pr.verts[i0];
                    const df_scene_vertex_t &v1 = pr.verts[i1];
                    const df_scene_vertex_t &v2 = pr.verts[i2];
                    Vec3 p0 = v3_from(v0.pos), p1 = v3_from(v1.pos), p2 = v3_from(v2.pos);
                    Vec3 fn = v3_norm(v3_cross(v3_sub(p1, p0), v3_sub(p2, p0)));
                    auto pick_n = [&](const df_scene_vertex_t &sv) -> Vec3 {
                        Vec3 n = v3_from(sv.norm);
                        return (sv.has_norm && v3_dot(n, n) > 0.05f) ? v3_norm(n) : fn;
                    };
                    auto pick_c = [](const df_scene_vertex_t &sv, float c[3]) {
                        if (sv.color[0] || sv.color[1] || sv.color[2] || sv.color[3]) {
                            c[0] = (float)sv.color[0] / 255.0f;
                            c[1] = (float)sv.color[1] / 255.0f;
                            c[2] = (float)sv.color[2] / 255.0f;
                        } else {
                            c[0] = c[1] = c[2] = 1.0f;
                        }
                    };
                    float c0[3], c1[3], c2[3];
                    pick_c(v0, c0); pick_c(v1, c1); pick_c(v2, c2);
                    push_tri(batch, p0, p1, p2, pick_n(v0), pick_n(v1), pick_n(v2),
                             v0.uv0[0], v0.uv0[1], v1.uv0[0], v1.uv0[1], v2.uv0[0], v2.uv0[1],
                             c0, c1, c2, mat, ZONE_NONE, 0u, 0x7u);
                    loaded = true;
                }
            }
            df_scene_free(&dsc);
        }
        df_diag_list_free(&ign);

        if (!loaded && vp_ends_ci(abs_path, ".obj")) {
            std::vector<SceneTri> raw_tris;
            Vec3 omn, omx;
            if (try_load_obj_tris(abs_path, raw_tris, omn, omx)) {
                int midx = resolve_material("", 0);
                const VpMat mat = materials[(size_t)midx];
                VpBatch &batch = acquire_batch(0, mat);
                const float white[3] = {1.0f, 1.0f, 1.0f};
                for (const SceneTri &st : raw_tris) {
                    Vec3 fn = v3_norm(v3_cross(v3_sub(st.p1, st.p0), v3_sub(st.p2, st.p0)));
                    push_tri(batch, st.p0, st.p1, st.p2, fn, fn, fn,
                             st.u0, st.v0, st.u1, st.v1, st.u2, st.v2,
                             white, white, white, mat, ZONE_NONE, 0u, st.edge_mask);
                }
                loaded = !raw_tris.empty();
            }
        }
        return loaded;
    }

    void load_companion_bcm_and_aas(const std::string &stem_hint, bool direct_bcm = false, bool direct_aas = false,
                                    const std::string &direct_abs = std::string()) {
        const float white[3] = {1.0f, 1.0f, 1.0f};
        VpMat col_mat;
        col_mat.name = "__collision";
        col_mat.twosided = true;
        col_mat.alpha_mode = 2;

        auto parse_bcm_file = [&](const std::string &abs_p) {
            std::vector<uint8_t> raw;
            if (!df_ui_read_file(abs_p, raw)) return;
            df_bcm_info_t binfo{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_validate_bcm8_bytes(raw.data(), raw.size(), &binfo, &ign)) {
                VpBatch &cb = acquire_batch(direct_bcm ? 0 : 3, col_mat);
                size_t pos = 61u + (size_t)binfo.outer_node_count * 16u + 4u;
                for (uint32_t a = 0; a < binfo.area_count && pos + 32u <= raw.size(); a++) {
                    uint32_t body_sz = vp_be32(raw.data() + pos);
                    if (pos + 32u + body_sz > raw.size() || body_sz < 108u) break;
                    const uint8_t *body = raw.data() + pos + 32u;
                    uint32_t cnt[9]{}, off[9]{};
                    for (int t = 0; t < 9; t++) {
                        cnt[t] = vp_be32(body + 36u + (size_t)t * 8u);
                        off[t] = vp_be32(body + 40u + (size_t)t * 8u);
                    }
                    auto rd_v = [&](uint16_t vi) -> Vec3 {
                        if (vi >= cnt[6] || off[6] + (size_t)(vi + 1u) * 16u > body_sz) return {0, 0, 0};
                        const uint8_t *vp = body + off[6] + (size_t)vi * 16u;
                        return {vp_bef32(vp), vp_bef32(vp + 4u), vp_bef32(vp + 8u)};
                    };
                    for (uint32_t p = 0; p < cnt[3]; p++) {
                        if (off[3] + (size_t)(p + 1u) * 16u > body_sz) break;
                        const uint8_t *pr = body + off[3] + (size_t)p * 16u;
                        uint8_t midx = pr[12], ecnt = pr[13];
                        uint16_t fdir = vp_be16(pr + 14u);
                        if (midx >= cnt[2] || ecnt < 3u) continue;
                        uint32_t mcontents = vp_be32(body + off[2] + (size_t)midx * 16u);
                        bool grate = ((mcontents & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP &&
                                      (mcontents & DF_BCM_CONTENTS_SOLID) == 0u);
                        uint32_t fl = grate ? VP_F_COLLISION_GRATE : VP_F_COLLISION_SOLID;

                        std::vector<Vec3> ring;
                        ring.reserve(ecnt);
                        for (uint8_t e = 0; e < ecnt; e++) {
                            if (off[4] + (size_t)(fdir + e + 1u) * 2u > body_sz) break;
                            uint16_t de = vp_be16(body + off[4] + (size_t)(fdir + e) * 2u);
                            bool rev = (de & 0x8000u) != 0u;
                            uint16_t ei = de & 0x7FFFu;
                            if (ei >= cnt[5] || off[5] + (size_t)(ei + 1u) * 4u > body_sz) break;
                            const uint8_t *ep = body + off[5] + (size_t)ei * 4u;
                            ring.push_back(rd_v(rev ? vp_be16(ep + 2u) : vp_be16(ep)));
                        }
                        if (ring.size() < 3u) continue;
                        Vec3 fn = v3_norm(v3_cross(v3_sub(ring[1], ring[0]), v3_sub(ring[2], ring[0])));
                        for (size_t k = 1; k + 1 < ring.size(); k++) {
                            push_tri(cb, ring[0], ring[k], ring[k + 1], fn, fn, fn,
                                     0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, white, white, white, col_mat, ZONE_NONE, fl);
                        }
                    }
                    pos += 32u + body_sz;
                }
            }
            df_diag_list_free(&ign);
        };

        auto parse_aas_file = [&](const std::string &abs_p) {
            std::vector<uint8_t> raw;
            if (!df_ui_read_file(abs_p, raw)) return;
            df_aas_info_t ainfo{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_validate_aas2_bytes(raw.data(), raw.size(), &ainfo, &ign)) {
                VpMat nav_mat;
                nav_mat.name = "__navmesh";
                nav_mat.twosided = true;
                nav_mat.alpha_mode = 2;
                VpBatch &nb = acquire_batch(direct_aas ? 0 : 4, nav_mat);
                static const unsigned kLumpRec[22] = {
                    16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
                };
                size_t off[22]{};
                uint32_t cnt[22]{};
                size_t pos = 394u;
                for (int l = 0; l < 22 && pos + 4u <= raw.size(); l++) {
                    cnt[l] = vp_be32(raw.data() + pos);
                    pos += 4u;
                    off[l] = pos;
                    pos += (size_t)cnt[l] * kLumpRec[l];
                }
                auto rd_v = [&](uint32_t vi) -> Vec3 {
                    if (vi >= cnt[1] || off[1] + (size_t)(vi + 1u) * 12u > raw.size()) return {0, 0, 0};
                    const uint8_t *p = raw.data() + off[1] + (size_t)vi * 12u;
                    return {vp_bef32(p), vp_bef32(p + 4u), vp_bef32(p + 8u) + 0.6f};
                };
                for (uint32_t ai = 1; ai < cnt[5]; ai++) {
                    if (off[5] + (size_t)(ai + 1u) * 44u > raw.size()) break;
                    const uint8_t *ap = raw.data() + off[5] + (size_t)ai * 44u;
                    uint16_t num_edges = vp_be16(ap + 6u);
                    uint32_t first_edge = vp_be32(ap + 8u);
                    if (num_edges < 3u || first_edge + num_edges > cnt[3]) continue;
                    std::vector<Vec3> poly;
                    for (uint16_t e = 0; e < num_edges; e++) {
                        int32_t se = vp_bes32(raw.data() + off[3] + (size_t)(first_edge + e) * 4u);
                        uint32_t ei = (uint32_t)std::abs(se);
                        if (ei == 0 || ei >= cnt[2]) continue;
                        const uint8_t *ep = raw.data() + off[2] + (size_t)ei * 12u;
                        poly.push_back(rd_v(se < 0 ? vp_be32(ep + 4u) : vp_be32(ep)));
                    }
                    if (poly.size() < 3u) continue;
                    Vec3 up = {0.0f, 0.0f, 1.0f};
                    for (size_t k = 1; k + 1 < poly.size(); k++) {
                        push_tri(nb, poly[0], poly[k + 1], poly[k], up, up, up,
                                 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f, white, white, white, nav_mat, ZONE_NONE, VP_F_NAVMESH);
                    }
                }
            }
            df_diag_list_free(&ign);
        };

        if (direct_bcm && !direct_abs.empty()) { parse_bcm_file(direct_abs); return; }
        if (direct_aas && !direct_abs.empty()) { parse_aas_file(direct_abs); return; }

        for (const VpModFile &f : mod_files) {
            if (vp_ends_ci(f.low_rel, ".bcm") && (stem_hint.empty() || vp_stem(f.low_rel) == stem_hint)) {
                parse_bcm_file(f.abs);
            } else if (f.low_rel.find(".baas_") != std::string::npos &&
                       (stem_hint.empty() || vp_stem(f.low_rel) == stem_hint)) {
                parse_aas_file(f.abs);
                break;
            }
        }
    }

    bool load_any_model_ref(const std::string &model_ref, std::string &out_display_label, bool is_weapon_hint) {
        if (model_ref.empty()) return false;
        static const char *const kModelExts[] = {
            ".bmodel", ".bmd6model", ".md6mesh", ".dmodel", ".pmodel", ".obj", ".glb", ".gltf", ".fbx"
        };

        bool used_skeletal_anim = false;
        bool loaded = false;
        std::string used_rel;

        VpModFile mf;
        if (find_mod_file(model_ref, kModelExts, 9, mf)) {
            used_rel = mf.rel;
            if (vp_ends_ci(mf.low_rel, ".bmodel")) {
                std::vector<uint8_t> raw;
                loaded = df_ui_read_file(mf.abs, raw) && load_bmodel_bytes(raw.data(), raw.size());
                out.source_kind = "cooked_model";
            } else if (vp_ends_ci(mf.low_rel, ".bmd6model") || vp_ends_ci(mf.low_rel, ".md6mesh")) {
                std::vector<uint8_t> raw;
                if (df_ui_read_file(mf.abs, raw)) {
                    loaded = load_bmd6model_bytes(raw.data(), raw.size(), used_skeletal_anim);
                }
                out.source_kind = vp_ends_ci(mf.low_rel, ".bmd6model") ? "cooked_model" : "source_mesh";
            } else if (vp_ends_ci(mf.low_rel, ".dmodel") || vp_ends_ci(mf.low_rel, ".pmodel")) {
                std::vector<uint8_t> raw;
                loaded = df_ui_read_file(mf.abs, raw) &&
                         load_dmodel_or_pmodel_bytes(raw.data(), raw.size(), vp_ends_ci(mf.low_rel, ".pmodel"));
                out.source_kind = "cooked_model";
            } else {
                loaded = load_dcc_mesh_file(mf.abs);
                out.source_kind = "source_mesh";
            }
            if (loaded) load_companion_bcm_and_aas(vp_stem(mf.low_rel));
        } else if (df_ui_file_exists(model_ref)) {
            used_rel = model_ref;
            if (vp_ends_ci(model_ref, ".bmodel")) {
                std::vector<uint8_t> raw;
                loaded = df_ui_read_file(model_ref, raw) && load_bmodel_bytes(raw.data(), raw.size());
                out.source_kind = "cooked_model";
            } else if (vp_ends_ci(model_ref, ".bmd6model") || vp_ends_ci(model_ref, ".md6mesh")) {
                std::vector<uint8_t> raw;
                loaded = df_ui_read_file(model_ref, raw) && load_bmd6model_bytes(raw.data(), raw.size(), used_skeletal_anim);
                out.source_kind = "cooked_model";
            } else {
                loaded = load_dcc_mesh_file(model_ref);
                out.source_kind = "source_mesh";
            }
        } else {
            /* DOOM 2016 stock archive lookup */
            std::string key = vp_norm_key(model_ref);
            std::vector<uint8_t> sbytes;
            std::vector<std::string> bmd6_cands = {
                "generated/basemodel/md6/" + key + ".bmd6model",
                "generated/model/md6/" + key + ".bmd6model",
                key + ".bmd6model"
            };
            std::vector<std::string> bm_cands = {
                "cooked/model/models/" + key + ".bmodel",
                "cooked/model/" + key + ".bmodel",
                "generated/model/models/" + key + ".bmodel",
                "generated/model/" + key + ".bmodel",
                key + ".bmodel"
            };
            if (vp_ends_ci(model_ref, ".bmd6model") || read_stock_bytes(model_ref, bmd6_cands, sbytes)) {
                if (sbytes.empty()) read_stock_bytes(model_ref, bmd6_cands, sbytes);
                if (!sbytes.empty()) {
                    loaded = load_bmd6model_bytes(sbytes.data(), sbytes.size(), used_skeletal_anim);
                    used_rel = model_ref;
                    out.source_kind = "cooked_model";
                }
            }
            if (!loaded && read_stock_bytes(model_ref, bm_cands, sbytes)) {
                loaded = load_bmodel_bytes(sbytes.data(), sbytes.size());
                used_rel = model_ref;
                out.source_kind = "cooked_model";
            }
        }

        if (!loaded) return false;

        /* Only real skeletal .bmd6anim playback moves rigged meshes; never apply fake sine-wave bob. */
        (void)is_weapon_hint;

        out_display_label = used_rel;
        return true;
    }

    void build_material_sphere(const VpMat &mat, const std::string &label) {
        VpBatch &batch = acquire_batch(0, mat);
        const int seg_u = 36, seg_v = 24;
        const float rad = 24.0f, cz = 26.0f;
        const float white[3] = {1.0f, 1.0f, 1.0f};

        auto sph_pt = [&](int iu, int iv, Vec3 &p, Vec3 &n, float &u, float &v) {
            u = (float)iu / (float)seg_u;
            v = (float)iv / (float)seg_v;
            float phi = u * 6.2831853f;
            float theta = (1.0f - v) * 3.14159265f;
            float st = std::sin(theta), ct = std::cos(theta);
            n = {st * std::cos(phi), st * std::sin(phi), ct};
            p = {n.x * rad, n.y * rad, cz + n.z * rad};
        };

        for (int iv = 0; iv < seg_v; iv++) {
            for (int iu = 0; iu < seg_u; iu++) {
                Vec3 p00, p10, p11, p01, n00, n10, n11, n01;
                float u00, v00, u10, v10, u11, v11, u01, v01;
                sph_pt(iu, iv, p00, n00, u00, v00);
                sph_pt(iu + 1, iv, p10, n10, u10, v10);
                sph_pt(iu + 1, iv + 1, p11, n11, u11, v11);
                sph_pt(iu, iv + 1, p01, n01, u01, v01);
                push_tri(batch, p00, p10, p11, n00, n10, n11, u00, v00, u10, v10, u11, v11,
                         white, white, white, mat, ZONE_NONE, 0u, 0x3u);
                push_tri(batch, p00, p11, p01, n00, n11, n01, u00, v00, u11, v11, u01, v01,
                         white, white, white, mat, ZONE_NONE, 0u, 0x6u);
            }
        }
        out.source_kind = "material_sphere";
        out.status_label = label.empty() ? "Material shader sphere" : label;
    }

    void build_texture_swatch(int tex_idx, const std::string &label) {
        VpMat mat;
        mat.name = "__swatch";
        mat.albedo_tex = tex_idx;
        mat.albedo[0] = mat.albedo[1] = mat.albedo[2] = 1.0f;
        mat.rough = 0.65f;
        mat.metal = 0.0f;
        mat.twosided = true;
        const VpTex &tx = out.textures[(size_t)tex_idx];
        float aspect = (tx.h > 0) ? ((float)tx.w / (float)tx.h) : 1.0f;
        float h = 48.0f;
        float hw = clampf(h * aspect, 16.0f, 96.0f) * 0.5f;
        Vec3 p0 = {-hw, 0.0f, 6.0f}, p1 = {hw, 0.0f, 6.0f}, p2 = {hw, 0.0f, 6.0f + h}, p3 = {-hw, 0.0f, 6.0f + h};
        Vec3 n = {0.0f, -1.0f, 0.0f};
        const float white[3] = {1.0f, 1.0f, 1.0f};
        VpBatch &batch = acquire_batch(0, mat);
        push_tri(batch, p0, p1, p2, n, n, n, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f, 0.0f,
                 white, white, white, mat, ZONE_NONE, 0u, 0x3u);
        push_tri(batch, p0, p2, p3, n, n, n, 0.0f, 1.0f, 1.0f, 0.0f, 0.0f, 0.0f,
                 white, white, white, mat, ZONE_NONE, 0u, 0x6u);
        out.source_kind = "texture_swatch";
        out.status_label = label.empty() ? "Texture swatch" : label;
    }

    bool read_decl_text(const std::string &decl_ref, std::string &out_txt, std::string &out_low_rel) const {
        out_txt.clear();
        static const char *const kDeclExts[] = {".decl"};
        VpModFile mf;
        if (find_mod_file(decl_ref, kDeclExts, 1, mf) && df_ui_read_text_file(mf.abs, out_txt)) {
            out_low_rel = mf.low_rel;
            return true;
        }
        if (df_ui_file_exists(decl_ref) && df_ui_read_text_file(decl_ref, out_txt)) {
            out_low_rel = vp_lower_slash(decl_ref);
            return true;
        }
        std::string key = vp_norm_key(decl_ref);
        std::vector<uint8_t> sb;
        std::vector<std::string> cands = {
            "generated/decls/md6def/" + key + ".md6.decl",
            "generated/decls/md6def/" + key + ".decl",
            "generated/decls/entitydef/" + key + ".decl",
            "generated/decls/material/" + key + ".decl",
            "generated/decls/snapeditorentitydef/" + key + ".decl",
            "generated/decls/weapon/" + key + ".decl",
            key + ".md6.decl",
            key + ".decl"
        };
        if (read_stock_bytes(decl_ref, cands, sb)) {
            out_txt.assign(reinterpret_cast<const char *>(sb.data()), sb.size());
            out_low_rel = vp_lower_slash(decl_ref);
            return true;
        }
        return false;
    }

    static void extract_decl_model_refs(const std::string &txt, std::vector<std::string> &out_models,
                                        std::string &out_inherit) {
        size_t pos = 0;
        while (pos < txt.size()) {
            size_t eol = txt.find('\n', pos);
            std::string line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
            pos = (eol == std::string::npos) ? txt.size() : (eol + 1);
            size_t cmt = line.find("//");
            if (cmt != std::string::npos) line.erase(cmt);

            const char *s = line.c_str();
            while (*s && std::isspace((unsigned char)*s)) ++s;
            if (!*s) continue;
            const char *ke = s;
            while (*ke && (std::isalnum((unsigned char)*ke) || *ke == '_' || *ke == '.')) ++ke;
            std::string key = vp_lower_slash(std::string(s, (size_t)(ke - s)));
            const char *rest = ke;
            while (*rest && (std::isspace((unsigned char)*rest) || *rest == '=')) ++rest;
            if (*rest == '{') continue;

            std::string val;
            if (!vp_extract_quoted(rest, val)) {
                const char *ve = rest;
                while (*ve && !std::isspace((unsigned char)*ve) && *ve != ';' && *ve != '}') ++ve;
                val.assign(rest, (size_t)(ve - rest));
            }
            if (val.empty() || val == "NULL" || val == "null" || val == "none") continue;

            if (key == "inherit" && out_inherit.empty()) {
                out_inherit = val;
            } else if (key == "model" || key == "mesh" || key == "viewmodel" || key == "worldmodel" ||
                       key == "rendermodel" || key == "rendermodelname" || key == "fxmodel" ||
                       key == "thirdpersonmd6" || key == "handmodelmd6" ||
                       vp_ends_ci(key, ".model") || vp_ends_ci(key, ".mesh") ||
                       vp_ends_ci(key, ".rendermodelname") || vp_ends_ci(key, ".thirdpersonmd6") ||
                       vp_ends_ci(key, ".handmodelmd6")) {
                out_models.push_back(val);
            } else if (key == "entitydef" || vp_ends_ci(key, ".entitydef") ||
                       key.compare(0, 5, "item[") == 0) {
                if (val.find("entities/") != std::string::npos || val.find("ai/demon/") != std::string::npos) {
                    out_models.push_back(val);
                }
            }
        }
    }

    bool load_map_file_scene(const std::string &abs_map_path, const std::string &label) {
        world_scene_t ws;
        world_scene_init(&ws);
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        bool ok = (world_parse_map_file(abs_map_path.c_str(), &ws, &ign) != 0 && ws.tri_count > 0);
        df_diag_list_free(&ign);
        if (!ok) {
            world_scene_free(&ws);
            return false;
        }

        out.world_mode = true;
        out.source_kind = "world_stage";
        out.status_label = label;
        const float white[3] = {1.0f, 1.0f, 1.0f};

        VpMat col_mat;
        col_mat.name = "__map_col";
        col_mat.twosided = true;
        col_mat.alpha_mode = 2;

        for (size_t i = 0; i < ws.tri_count; i++) {
            const world_tri_t &wt = ws.tris[i];
            Vec3 p0 = v3_from(wt.v[0]), p1 = v3_from(wt.v[1]), p2 = v3_from(wt.v[2]);
            Vec3 n0 = v3_norm(v3_from(wt.n[0])), n1 = v3_norm(v3_from(wt.n[1])), n2 = v3_norm(v3_from(wt.n[2]));
            if (wt.emit_render) {
                int midx = resolve_material(wt.material, 0);
                VpMat mat = materials[(size_t)midx];
                uint32_t fl = (mat.albedo_tex < 0) ? VP_F_WORLD_GRID : 0u;
                VpBatch &vb = acquire_batch(0, mat);
                push_tri(vb, p0, p1, p2, n0, n1, n2,
                         wt.uv[0][0], wt.uv[0][1], wt.uv[1][0], wt.uv[1][1], wt.uv[2][0], wt.uv[2][1],
                         white, white, white, mat, ZONE_NONE, fl, 0x7u);
            }
            if (wt.contents != 0u) {
                bool grate = ((wt.contents & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP &&
                              (wt.contents & DF_BCM_CONTENTS_SOLID) == 0u);
                VpBatch &cb = acquire_batch(3, col_mat);
                push_tri(cb, p0, p1, p2, n0, n1, n2,
                         wt.uv[0][0], wt.uv[0][1], wt.uv[1][0], wt.uv[1][1], wt.uv[2][0], wt.uv[2][1],
                         white, white, white, col_mat, ZONE_NONE,
                         grate ? VP_F_COLLISION_GRATE : VP_F_COLLISION_SOLID);
            }
        }

        for (size_t i = 0; i < ws.portal_count; i++) {
            const float *b = ws.portals[i].bounds;
            vp_push_trans_aabb(out.translucent_tris, out.depth_lines,
                               {b[0], b[1], b[2]}, {b[3], b[4], b[5]}, 0.92f, 0.68f, 0.22f, 0.16f, 0.85f);
        }
        for (size_t i = 0; i < ws.flight_count; i++) {
            const float *b = ws.flight_boxes[i].b;
            vp_push_wire_aabb(out.depth_lines, {b[0], b[1], b[2]}, {b[3], b[4], b[5]}, 0.38f, 0.76f, 1.0f, 0.90f);
        }
        for (size_t i = 0; i < ws.light_count; i++) {
            const df_world_light_t &l = ws.lights[i];
            if (l.kind != 0) continue;
            out.points.push_back({l.pos_or_dir[0], l.pos_or_dir[1], l.pos_or_dir[2], 14.0f,
                                  clampf(l.color_rgb[0], 0.2f, 1.0f), clampf(l.color_rgb[1], 0.2f, 1.0f), clampf(l.color_rgb[2], 0.2f, 1.0f), 0.95f});
        }
        world_scene_free(&ws);
        return out.visual_tris > 0;
    }

    void build_active_world_scene() {
        out.world_mode = true;
        out.source_kind = "world_stage";
        out.status_label = "3D World Stage";
        if (!app) return;
        out.show_steep = app->vp_world.scale_flags.steep_slopes;

        std::vector<SceneTri> wtris;
        Vec3 wmin, wmax;
        build_world_stage_scene(app, wtris, wmin, wmax);

        const float white[3] = {1.0f, 1.0f, 1.0f};
        for (const SceneTri &st : wtris) {
            Material sm = material_for(st.kind);
            VpMat vm;
            vm.name = "__world_surf_" + std::to_string((int)st.kind);
            std::memcpy(vm.albedo, sm.albedo, sizeof(vm.albedo));
            vm.rough = sm.rough;
            vm.metal = sm.metal;
            std::memcpy(vm.emissive, sm.emissive, sizeof(vm.emissive));
            vm.is_emissive = (sm.emissive[0] + sm.emissive[1] + sm.emissive[2] > 0.01f);
            vm.twosided = !st.single_sided;

            bool is_arch = (st.kind == SURF_WORLD_FLOOR || st.kind == SURF_WORLD_WALL || st.kind == SURF_WORLD_STAIR);
            uint32_t fl = is_arch ? VP_F_WORLD_GRID : 0u;
            VpBatch &vb = acquire_batch(0, vm);
            Vec3 fn = v3_norm(v3_cross(v3_sub(st.p1, st.p0), v3_sub(st.p2, st.p0)));
            push_tri(vb, st.p0, st.p1, st.p2, fn, fn, fn,
                     st.u0, st.v0, st.u1, st.v1, st.u2, st.v2,
                     white, white, white, vm, st.zone, fl, st.edge_mask);
        }

        /* 4-layer splat terrain heightfield patches */
        VpMat tmat;
        tmat.name = "__terrain_splat";
        tmat.albedo[0] = tmat.albedo[1] = tmat.albedo[2] = 1.0f;
        tmat.twosided = false;
        for (const DfVpTerrainPatch &tp : app->vp_world.terrains) {
            if (tp.cells_x < 1 || tp.cells_y < 1) continue;
            const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
            if (tp.heights.size() < (size_t)(vx * vy)) continue;
            VpBatch &tb = acquire_batch(0, tmat);

            const float dx = tp.size[0] / (float)tp.cells_x;
            const float dy = tp.size[1] / (float)tp.cells_y;
            const bool has_splats = (tp.splats.size() >= (size_t)(vx * vy * 4));
            const bool has_steep = (tp.steep_cells.size() >= (size_t)(tp.cells_x * tp.cells_y));

            std::vector<TerrainVert> grid((size_t)(vx * vy));
            for (int iy = 0; iy < vy; iy++) {
                for (int ix = 0; ix < vx; ix++) {
                    size_t idx = (size_t)(iy * vx + ix);
                    TerrainVert &gv = grid[idx];
                    float h = tp.heights[idx];
                    gv.p = {tp.origin[0] + (float)ix * dx, tp.origin[1] + (float)iy * dy, tp.origin[2] + h};
                    float hl = tp.heights[(size_t)(iy * vx + std::max(0, ix - 1))];
                    float hr = tp.heights[(size_t)(iy * vx + std::min(vx - 1, ix + 1))];
                    float hd = tp.heights[(size_t)(std::max(0, iy - 1) * vx + ix)];
                    float hu = tp.heights[(size_t)(std::min(vy - 1, iy + 1) * vx + ix)];
                    float sx = (ix > 0 && ix < vx - 1) ? (2.0f * dx) : dx;
                    float sy = (iy > 0 && iy < vy - 1) ? (2.0f * dy) : dy;
                    gv.n = v3_norm({-(hr - hl) / std::max(1.0f, sx), -(hu - hd) / std::max(1.0f, sy), 1.0f});
                    gv.u = (float)ix * 0.25f;
                    gv.v = (float)iy * 0.25f;
                    if (has_splats) {
                        for (int k = 0; k < 4; k++) gv.splat[k] = tp.splats[idx * 4u + (size_t)k];
                    } else {
                        float lava = clampf((-24.0f - h) / 36.0f, 0.0f, 1.0f);
                        float rock = clampf((1.0f - gv.n.z) * 3.2f, 0.0f, 1.0f) * (1.0f - lava);
                        float ash = std::max(0.0f, 1.0f - lava - rock);
                        gv.splat[0] = rock; gv.splat[1] = ash; gv.splat[2] = 0.0f; gv.splat[3] = lava;
                    }
                }
            }

            auto push_tvert = [&](const TerrainVert &tv, float bx, float by, bool steep) {
                Material bm = blend_terrain_splat(tv.splat, 1.0f);
                uint32_t fl = (steep ? VP_F_STEEP : 0u) |
                              ((bm.emissive[0] + bm.emissive[1] + bm.emissive[2] > 0.02f) ? VP_F_EMISSIVE : 0u);
                VpVert vv;
                vv.px = tv.p.x; vv.py = tv.p.y; vv.pz = tv.p.z; vv.metal = bm.metal;
                vv.nx = tv.n.x; vv.ny = tv.n.y; vv.nz = tv.n.z; vv.zone = (float)ZONE_NONE;
                vv.u = tv.u;    vv.v = tv.v;    vv.bary0 = bx;  vv.bary1 = by;
                vv.ar = bm.albedo[0]; vv.ag = bm.albedo[1]; vv.ab = bm.albedo[2]; vv.rough = bm.rough;
                vv.er = bm.emissive[0]; vv.eg = bm.emissive[1]; vv.eb = bm.emissive[2]; vv.flags = (float)fl;
                tb.verts.push_back(vv);
                expand_pt(tv.p);
            };

            for (int cy = 0; cy < tp.cells_y; cy++) {
                for (int cx = 0; cx < tp.cells_x; cx++) {
                    const TerrainVert &v00 = grid[(size_t)(cy * vx + cx)];
                    const TerrainVert &v10 = grid[(size_t)(cy * vx + cx + 1)];
                    const TerrainVert &v11 = grid[(size_t)((cy + 1) * vx + cx + 1)];
                    const TerrainVert &v01 = grid[(size_t)((cy + 1) * vx + cx)];
                    bool steep = has_steep && (tp.steep_cells[(size_t)(cy * tp.cells_x + cx)] != 0);
                    push_tvert(v00, 1.0f, 0.0f, steep);
                    push_tvert(v10, 0.0f, 1.0f, steep);
                    push_tvert(v11, 0.0f, 0.0f, steep);
                    push_tvert(v00, 1.0f, 0.0f, steep);
                    push_tvert(v11, 0.0f, 1.0f, steep);
                    push_tvert(v01, 0.0f, 0.0f, steep);
                    out.visual_tris += 2;
                    vp_push_line(out.wire_lines, v00.p, v10.p, 0.48f, 0.72f, 0.96f, 0.45f);
                    vp_push_line(out.wire_lines, v00.p, v01.p, 0.48f, 0.72f, 0.96f, 0.45f);
                }
            }
        }

        /* Navmesh, functional volumes, traversal arcs, scale guides, and sculpt falloff ring */
        const DfVpWorldScene &ws = app->vp_world;
        VpMat nav_helper;
        nav_helper.name = "__world_nav";
        nav_helper.twosided = true;
        nav_helper.alpha_mode = 2;
        if (!ws.nav_polys.empty()) {
            VpBatch &nb = acquire_batch(4, nav_helper);
            Vec3 up = {0.0f, 0.0f, 1.0f};
            for (const DfVpNavPoly &np : ws.nav_polys) {
                size_t nv = np.xyz.size() / 3u;
                if (nv < 3u) continue;
                Vec3 p0 = {np.xyz[0], np.xyz[1], np.xyz[2] + 1.5f};
                for (size_t k = 1; k + 1 < nv; k++) {
                    Vec3 p1 = {np.xyz[k * 3u], np.xyz[k * 3u + 1u], np.xyz[k * 3u + 2u] + 1.5f};
                    Vec3 p2 = {np.xyz[(k + 1u) * 3u], np.xyz[(k + 1u) * 3u + 1u], np.xyz[(k + 1u) * 3u + 2u] + 1.5f};
                    push_tri(nb, p0, p1, p2, up, up, up, 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, 1.0f,
                             white, white, white, nav_helper, ZONE_NONE, VP_F_NAVMESH);
                    if (ws.scale_flags.navmesh) {
                        out.translucent_tris.push_back({p0.x, p0.y, p0.z, 0.12f, 0.78f, 0.64f, 0.34f});
                        out.translucent_tris.push_back({p1.x, p1.y, p1.z, 0.12f, 0.78f, 0.64f, 0.34f});
                        out.translucent_tris.push_back({p2.x, p2.y, p2.z, 0.12f, 0.78f, 0.64f, 0.34f});
                    }
                }
                if (ws.scale_flags.navmesh) {
                    for (size_t k = 0; k < nv; k++) {
                        size_t nk = (k + 1u) % nv;
                        Vec3 a = {np.xyz[k * 3u], np.xyz[k * 3u + 1u], np.xyz[k * 3u + 2u] + 1.8f};
                        Vec3 b = {np.xyz[nk * 3u], np.xyz[nk * 3u + 1u], np.xyz[nk * 3u + 2u] + 1.8f};
                        vp_push_line(out.depth_lines, a, b, 0.30f, 0.96f, 0.80f, 0.85f);
                    }
                }
            }
        }

        for (const DfVpVolume &vol : ws.volumes) {
            if (vol.hidden) continue;
            Vec3 mn = v3_from(vol.mins), mx = v3_from(vol.maxs);
            if (vol.kind == "collision_shoot_through" || vol.mask == "0x18") {
                vp_push_trans_aabb(out.translucent_tris, out.depth_lines, mn, mx, 0.14f, 0.84f, 0.96f, 0.28f, 0.90f);
                for (int b = 1; b < 5; b++) {
                    float k = (float)b / 5.0f;
                    if ((mx.x - mn.x) >= (mx.y - mn.y)) {
                        float bx = lerpf(mn.x, mx.x, k), by = (mn.y + mx.y) * 0.5f;
                        vp_push_line(out.depth_lines, {bx, by, mn.z}, {bx, by, mx.z}, 0.22f, 0.92f, 1.0f, 0.72f);
                    } else {
                        float bx = (mn.x + mx.x) * 0.5f, by = lerpf(mn.y, mx.y, k);
                        vp_push_line(out.depth_lines, {bx, by, mn.z}, {bx, by, mx.z}, 0.22f, 0.92f, 1.0f, 0.72f);
                    }
                }
            } else if (vol.kind == "collision_player_clip") {
                vp_push_trans_aabb(out.translucent_tris, out.depth_lines, mn, mx, 0.95f, 0.68f, 0.18f, 0.24f, 0.88f);
            } else if (vol.kind == "collision_solid" || vol.mask == "0x19") {
                vp_push_trans_aabb(out.translucent_tris, out.depth_lines, mn, mx, 0.90f, 0.28f, 0.25f, 0.22f, 0.85f);
            } else if (vol.kind == "collision_bullet_only" || vol.mask == "0x01") {
                vp_push_trans_aabb(out.translucent_tris, out.depth_lines, mn, mx, 0.74f, 0.42f, 0.96f, 0.22f, 0.85f);
            } else if (vol.kind == "traversal_flight") {
                vp_push_wire_aabb(out.depth_lines, mn, mx, 0.38f, 0.76f, 1.00f, 0.92f);
                Vec3 mid = {(mn.x + mx.x) * 0.5f, (mn.y + mx.y) * 0.5f, (mn.z + mx.z) * 0.5f};
                vp_push_circle(out.depth_lines, mid, axis_unit(0), axis_unit(1),
                               std::min(mx.x - mn.x, mx.y - mn.y) * 0.28f, 0.45f, 0.82f, 1.0f, 0.70f, 24);
            } else if (vol.kind == "nav_exclude") {
                vp_push_trans_aabb(out.translucent_tris, out.depth_lines, mn, mx, 0.92f, 0.22f, 0.22f, 0.18f, 0.90f);
                vp_push_line(out.depth_lines, {mn.x, mn.y, mn.z}, {mx.x, mx.y, mx.z}, 0.95f, 0.25f, 0.25f, 0.80f);
                vp_push_line(out.depth_lines, {mx.x, mn.y, mn.z}, {mn.x, mx.y, mx.z}, 0.95f, 0.25f, 0.25f, 0.80f);
            } else if (vol.kind == "light_point" || vol.kind == "light_spot") {
                Vec3 lc = {(mn.x + mx.x) * 0.5f, (mn.y + mx.y) * 0.5f, (mn.z + mx.z) * 0.5f};
                float lr = vol.radius > 8.0f ? std::min(vol.radius * 0.15f, 96.0f) : 32.0f;
                vp_push_circle(out.depth_lines, lc, axis_unit(0), axis_unit(1), lr, 1.0f, 0.86f, 0.38f, 0.75f, 24);
                out.points.push_back({lc.x, lc.y, lc.z, 10.0f, kGold[0], kGold[1], kGold[2], 1.0f});
            } else if (vol.kind == "fog_bounds" || vol.kind == "acoustic_zone") {
                vp_push_wire_aabb(out.depth_lines, mn, mx, 0.56f, 0.64f, 0.78f, 0.45f);
            }
        }

        for (const DfVpTraversalArc &arc : ws.traversal_arcs) {
            std::vector<Vec3> pts;
            if (arc.points_xyz.size() >= 6u) {
                for (size_t i = 0; i + 2 < arc.points_xyz.size(); i += 3u) {
                    pts.push_back({arc.points_xyz[i], arc.points_xyz[i + 1u], arc.points_xyz[i + 2u]});
                }
            } else {
                Vec3 s = v3_from(arc.start), e = v3_from(arc.end);
                float top_z = std::max(s.z, e.z);
                float apex = (arc.apex_z > top_z + 8.0f) ? arc.apex_z : (top_z + 68.0f);
                for (int i = 0; i <= 20; i++) {
                    float u = (float)i / 20.0f;
                    float lift = std::max(24.0f, apex - (s.z + e.z) * 0.5f) * 4.0f * u * (1.0f - u);
                    pts.push_back({lerpf(s.x, e.x, u), lerpf(s.y, e.y, u), lerpf(s.z, e.z, u) + lift * 0.65f});
                }
            }
            if (pts.size() < 2u) continue;
            vp_push_circle(out.depth_lines, pts.front(), axis_unit(0), axis_unit(1), 20.0f, 0.24f, 0.96f, 0.52f, 0.85f, 20);
            vp_push_circle(out.depth_lines, pts.back(), axis_unit(0), axis_unit(1), 20.0f, 0.24f, 0.96f, 0.52f, 0.85f, 20);
            for (size_t i = 0; i + 1 < pts.size(); i++) {
                if (i + 2 == pts.size()) {
                    vp_push_arrow(out.depth_lines, pts[i], pts[i + 1], 26.0f, 0.24f, 0.96f, 0.52f, 0.96f);
                } else if (i == 0 && arc.bidirectional) {
                    vp_push_arrow(out.depth_lines, pts[1], pts[0], 26.0f, 0.24f, 0.96f, 0.52f, 0.96f);
                } else {
                    vp_push_line(out.depth_lines, pts[i], pts[i + 1], 0.24f, 0.96f, 0.52f, 0.94f);
                }
            }
        }

        auto add_slayer_guides = [&](Vec3 p, float yaw_deg) {
            Vec3 mn = {p.x - DF_DOOM_PLAYER_WIDTH * 0.5f, p.y - DF_DOOM_PLAYER_WIDTH * 0.5f, p.z};
            Vec3 mx = {p.x + DF_DOOM_PLAYER_WIDTH * 0.5f, p.y + DF_DOOM_PLAYER_WIDTH * 0.5f, p.z + DF_DOOM_PLAYER_HEIGHT};
            vp_push_wire_aabb(out.depth_lines, mn, mx, 0.32f, 0.88f, 0.50f, 0.65f);
            Vec3 eye_c = {p.x, p.y, p.z + DF_DOOM_PLAYER_EYE_HEIGHT};
            vp_push_circle(out.depth_lines, eye_c, axis_unit(0), axis_unit(1), 32.0f, 0.25f, 1.0f, 0.72f, 0.95f, 28);
            float r = yaw_deg * (3.1415926535f / 180.0f);
            vp_push_arrow(out.depth_lines, eye_c, {eye_c.x + std::cos(r) * 68.0f, eye_c.y + std::sin(r) * 68.0f, eye_c.z},
                          16.0f, 0.25f, 1.0f, 0.72f, 0.98f);
            if (ws.scale_flags.jump_rings) {
                vp_push_circle(out.depth_lines, {p.x, p.y, p.z + DF_DOOM_PLAYER_JUMP_Z},
                               axis_unit(0), axis_unit(1), 40.0f, 0.26f, 0.84f, 0.98f, 0.78f, 32);
                vp_push_circle(out.depth_lines, {p.x, p.y, p.z + DF_DOOM_PLAYER_DBL_JUMP_Z},
                               axis_unit(0), axis_unit(1), 48.0f, 0.96f, 0.78f, 0.28f, 0.78f, 32);
            }
        };
        auto add_hull_rings = [&](Vec3 p, float rad, float h, float cr, float cg, float cb) {
            vp_push_circle(out.depth_lines, p, axis_unit(0), axis_unit(1), rad, cr, cg, cb, 0.88f, 28);
            vp_push_circle(out.depth_lines, {p.x, p.y, p.z + h}, axis_unit(0), axis_unit(1), rad, cr, cg, cb, 0.88f, 28);
            for (int k = 0; k < 4; k++) {
                float a = (float)k * 1.5707963f;
                Vec3 b0 = {p.x + std::cos(a) * rad, p.y + std::sin(a) * rad, p.z};
                vp_push_line(out.depth_lines, b0, {b0.x, b0.y, p.z + h}, cr, cg, cb, 0.65f);
            }
        };

        bool g_slayer = false, g_48 = false, g_96 = false, g_128 = false;
        for (const DfVpScaleRef &sr : ws.scale_refs) {
            Vec3 p = v3_from(sr.pos);
            if (sr.kind.find("slayer") != std::string::npos || sr.kind.find("player") != std::string::npos) {
                if (ws.scale_flags.slayer) { add_slayer_guides(p, sr.yaw_deg); g_slayer = true; }
            } else if (sr.kind == "monster48" && ws.scale_flags.monster48) {
                add_hull_rings(p, 24.0f, 80.0f, 0.94f, 0.45f, 0.24f); g_48 = true;
            } else if (sr.kind == "monster96" && ws.scale_flags.monster96) {
                add_hull_rings(p, 48.0f, 112.0f, 0.95f, 0.75f, 0.24f); g_96 = true;
            } else if (sr.kind == "monster128" && ws.scale_flags.monster128) {
                add_hull_rings(p, 64.0f, 144.0f, 0.92f, 0.30f, 0.58f); g_128 = true;
            }
        }
        if (ws.scale_flags.slayer && !g_slayer) {
            add_slayer_guides({-96.0f, -64.0f, df_ui_viewport_floor_height_at(app, -96.0f, -64.0f)}, 25.0f);
        }
        if (ws.scale_flags.monster48 && !g_48) {
            add_hull_rings({-16.0f, -64.0f, df_ui_viewport_floor_height_at(app, -16.0f, -64.0f)}, 24.0f, 80.0f, 0.94f, 0.45f, 0.24f);
        }
        if (ws.scale_flags.monster96 && !g_96) {
            add_hull_rings({84.0f, -64.0f, df_ui_viewport_floor_height_at(app, 84.0f, -64.0f)}, 48.0f, 112.0f, 0.95f, 0.75f, 0.24f);
        }
        if (ws.scale_flags.monster128 && !g_128) {
            add_hull_rings({212.0f, -64.0f, df_ui_viewport_floor_height_at(app, 212.0f, -64.0f)}, 64.0f, 144.0f, 0.92f, 0.30f, 0.58f);
        }

        if (ws.tool_mode == "terrainSculpt" && ws.sculpt_cursor.valid && !ws.terrains.empty()) {
            const DfVpTerrainPatch &tp = ws.terrains[0];
            Vec3 cp = v3_from(ws.sculpt_cursor.pos);
            float rad = std::max(16.0f, ws.sculpt_cursor.radius);
            float rc[3] = {0.96f, 0.78f, 0.30f};
            if (ws.sculpt_cursor.op == "paint_layer") { rc[0] = 0.98f; rc[1] = 0.42f; rc[2] = 0.20f; }
            else if (ws.sculpt_cursor.op == "smooth" || ws.sculpt_cursor.op == "flatten") { rc[0] = 0.28f; rc[1] = 0.86f; rc[2] = 0.98f; }
            else if (ws.sculpt_cursor.op == "ramp_grade") { rc[0] = 0.26f; rc[1] = 0.95f; rc[2] = 0.54f; }
            auto drape = [&](float rr, float al, int segs) {
                Vec3 prev = {cp.x + rr, cp.y, df_ui_viewport_terrain_height_at(tp, cp.x + rr, cp.y) + 2.5f};
                for (int i = 1; i <= segs; i++) {
                    float ang = ((float)i / (float)segs) * 6.2831853f;
                    float wx = cp.x + std::cos(ang) * rr, wy = cp.y + std::sin(ang) * rr;
                    Vec3 cur = {wx, wy, df_ui_viewport_terrain_height_at(tp, wx, wy) + 2.5f};
                    vp_push_line(out.xray_lines, prev, cur, rc[0], rc[1], rc[2], al);
                    prev = cur;
                }
            };
            drape(rad, 0.95f, 48);
            drape(rad * 0.5f, 0.55f, 32);
            Vec3 ntip = v3_add(cp, v3_mul(v3_from(ws.sculpt_cursor.normal), std::min(64.0f, rad * 0.35f)));
            vp_push_arrow(out.xray_lines, cp, ntip, 14.0f, rc[0], rc[1], rc[2], 0.95f);
            if (ws.sculpt_cursor.op == "ramp_grade" && ws.sculpt_cursor.has_start) {
                float sx = ws.sculpt_cursor.start_xy[0], sy = ws.sculpt_cursor.start_xy[1];
                Vec3 sp0 = {sx, sy, df_ui_viewport_terrain_height_at(tp, sx, sy) + 3.0f};
                vp_push_arrow(out.xray_lines, sp0, {cp.x, cp.y, cp.z + 3.0f}, 24.0f, 0.26f, 0.96f, 0.54f, 0.95f);
            }
        }
    }

    void append_composer_overlays() {
        if (!app || app->vp_composer.domain.empty() || out.world_mode) return;
        const DfVpComposerOverlay &co = app->vp_composer;

        for (const DfVpTrajectoryArc &tr : co.trajectories) {
            size_t npts = tr.points_xyz.size() / 3u;
            for (size_t i = 0; i + 1 < npts; i++) {
                Vec3 a = {tr.points_xyz[i * 3u], tr.points_xyz[i * 3u + 1u], tr.points_xyz[i * 3u + 2u]};
                Vec3 b = {tr.points_xyz[(i + 1u) * 3u], tr.points_xyz[(i + 1u) * 3u + 1u], tr.points_xyz[(i + 1u) * 3u + 2u]};
                float cr = clampf(tr.color[0] * 1.15f, 0.0f, 1.0f);
                float cg = clampf(tr.color[1] * 1.15f, 0.0f, 1.0f);
                float cb = clampf(tr.color[2] * 1.15f, 0.0f, 1.0f);
                if (i + 2 == npts || (npts > 8 && i == npts / 2)) {
                    vp_push_arrow(out.depth_lines, a, b, 8.0f, cr, cg, cb, 0.96f);
                } else {
                    vp_push_line(out.depth_lines, a, b, cr, cg, cb, 0.96f);
                }
            }
            if (tr.splash_radius > 0.5f && (tr.has_impact || npts >= 1u)) {
                Vec3 imp = tr.has_impact
                    ? v3_from(tr.impact_pos)
                    : v3(tr.points_xyz[(npts - 1u) * 3u], tr.points_xyz[(npts - 1u) * 3u + 1u], tr.points_xyz[(npts - 1u) * 3u + 2u]);
                vp_push_circle(out.depth_lines, imp, axis_unit(0), axis_unit(1), tr.splash_radius, tr.color[0], tr.color[1], tr.color[2], 0.78f, 36);
                vp_push_circle(out.depth_lines, imp, axis_unit(0), axis_unit(2), tr.splash_radius, tr.color[0], tr.color[1], tr.color[2], 0.65f, 36);
                vp_push_circle(out.depth_lines, imp, axis_unit(1), axis_unit(2), tr.splash_radius, tr.color[0], tr.color[1], tr.color[2], 0.65f, 36);
                out.points.push_back({imp.x, imp.y, imp.z, 5.5f, tr.color[0], tr.color[1], tr.color[2], 0.95f});
            }
        }
        for (const DfVpRibbonTrail &rb : co.ribbons) {
            size_t npts = rb.points_xyz.size() / 3u;
            for (size_t i = 0; i + 1 < npts; i++) {
                Vec3 a = {rb.points_xyz[i * 3u], rb.points_xyz[i * 3u + 1u], rb.points_xyz[i * 3u + 2u]};
                Vec3 b = {rb.points_xyz[(i + 1u) * 3u], rb.points_xyz[(i + 1u) * 3u + 1u], rb.points_xyz[(i + 1u) * 3u + 2u]};
                float fade = (float)(i + 1) / (float)npts;
                vp_push_line(out.depth_lines, a, b,
                             lerpf(rb.color[0], 1.0f, 0.3f),
                             lerpf(rb.color[1], 1.0f, 0.3f),
                             lerpf(rb.color[2], 1.0f, 0.3f), 0.88f * fade);
            }
        }
        for (const DfVpVectorArrow &va : co.vectors) {
            Vec3 p = v3_from(va.pos), v = v3_from(va.vel);
            float mag = std::sqrt(v3_dot(v, v));
            if (mag < 1e-4f) continue;
            Vec3 dir = v3_mul(v, 1.0f / mag);
            float vis_len = std::clamp(mag * 0.14f, 7.5f, 26.0f);
            float heat = clampf(mag / 180.0f, 0.0f, 1.0f);
            vp_push_arrow(out.depth_lines, p, v3_add(p, v3_mul(dir, vis_len)), vis_len * 0.34f,
                          lerpf(0.24f, 1.0f, heat), lerpf(0.86f, 0.56f, heat * 0.8f), lerpf(0.98f, 0.16f, heat), 0.88f);
        }
        for (const DfVpParticleSample &pt : co.particles) {
            out.points.push_back({pt.pos[0], pt.pos[1], pt.pos[2], pt.size, pt.color[0], pt.color[1], pt.color[2], pt.alpha});
        }
    }
};

static void load_real_stage_scene(DfUiApp *app, const std::string &target_asset, RealStageScene &out)
{
    out = RealStageScene();
    VpSceneBuilder bld(app, out);

    std::string raw_target = target_asset;
    while (!raw_target.empty() && (raw_target.front() == ' ' || raw_target.front() == '\t')) raw_target.erase(raw_target.begin());
    while (!raw_target.empty() && (raw_target.back() == ' ' || raw_target.back() == '\t')) raw_target.pop_back();
    std::string low = vp_lower_slash(raw_target);

    /* 1. Active Worlds Workbench or .world.json / .map world documents */
    if (raw_target == "__world__" || (app && app->vp_world.active && (raw_target.empty() || vp_ends_ci(low, ".world.json")))) {
        bld.build_active_world_scene();
    } else if (vp_ends_ci(low, ".map")) {
        static const char *const kMapExts[] = {".map"};
        VpModFile mf;
        std::string map_abs;
        if (bld.find_mod_file(raw_target, kMapExts, 1, mf)) map_abs = mf.abs;
        else if (df_ui_file_exists(raw_target)) map_abs = raw_target;
        if (!map_abs.empty() && bld.load_map_file_scene(map_abs, raw_target)) {
            /* loaded real .map CSG geometry */
        } else {
            out.source_kind = "empty_stage";
            out.status_label = "Empty stage";
        }
    } else if (vp_ends_ci(low, ".world.json")) {
        static const char *const kWorldExts[] = {".json"};
        VpModFile mf;
        std::string wtxt;
        if ((bld.find_mod_file(raw_target, kWorldExts, 1, mf) && df_ui_read_text_file(mf.abs, wtxt)) ||
            (df_ui_file_exists(raw_target) && df_ui_read_text_file(raw_target, wtxt))) {
            if (app) {
                bool saved_active = app->vp_world.active;
                df_ui_viewport_sync_world_scene(app, vp_stem(raw_target), wtxt, "");
                bld.build_active_world_scene();
                app->vp_world.active = saved_active;
                out.status_label = raw_target;
            }
        }
    } else if (raw_target.empty() || low == "mod.json" || low == ".gitignore" ||
               vp_ends_ci(low, ".lua") || vp_ends_ci(low, ".txt") || vp_ends_ci(low, ".md") ||
               vp_ends_ci(low, ".cfg") || vp_ends_ci(low, ".fgd") || vp_ends_ci(low, ".fga") ||
               vp_ends_ci(low, ".bnk") || vp_ends_ci(low, ".wem") || vp_ends_ci(low, ".wav") ||
               vp_ends_ci(low, ".bswf") || vp_ends_ci(low, ".json")) {
        /* Cold launch or non-3D text/script/audio/UI document -> clean empty 3D stage (0 tris) */
        out.source_kind = "empty_stage";
        out.status_label = "Empty stage";
    } else if (vp_ends_ci(low, ".bmd6anim")) {
        /* Direct .bmd6anim click: find matching mod .bmd6model (same folder prefix or first rig) and pose it */
        out.active_anim_override = raw_target;
        std::string best_mesh;
        std::string anim_dir = raw_target;
        size_t sl = anim_dir.find_last_of('/');
        anim_dir = (sl == std::string::npos) ? "" : anim_dir.substr(0, sl);
        for (const VpModFile &f : bld.mod_files) {
            if (!vp_ends_ci(f.low_rel, ".bmd6model")) continue;
            if (best_mesh.empty()) best_mesh = f.rel;
            if (!anim_dir.empty() && f.low_rel.find(vp_lower_slash(anim_dir)) != std::string::npos) {
                best_mesh = f.rel;
                break;
            }
        }
        std::string lbl;
        if (!best_mesh.empty() && bld.load_any_model_ref(best_mesh, lbl, false)) {
            out.status_label = raw_target + " (" + best_mesh + ")";
        } else {
            out.source_kind = "empty_stage";
            out.status_label = "No matching .bmd6model for animation";
        }
    } else if (vp_ends_ci(low, ".bmodel") || vp_ends_ci(low, ".bmd6model") || vp_ends_ci(low, ".md6mesh") ||
               vp_ends_ci(low, ".dmodel") || vp_ends_ci(low, ".pmodel") || vp_ends_ci(low, ".obj") ||
               vp_ends_ci(low, ".glb") || vp_ends_ci(low, ".gltf") || vp_ends_ci(low, ".fbx")) {
        std::string lbl;
        bool is_weap = vp_contains_ci(low, "weapon");
        if (bld.load_any_model_ref(raw_target, lbl, is_weap)) {
            out.status_label = lbl.empty() ? raw_target : lbl;
        } else {
            out.source_kind = "empty_stage";
            out.status_label = "Empty stage";
        }
    } else if (vp_ends_ci(low, ".bcm") || low.find(".baas_") != std::string::npos) {
        bool is_bcm = vp_ends_ci(low, ".bcm");
        VpModFile mf;
        std::string abs_p;
        if (bld.find_mod_file(raw_target, nullptr, 0, mf)) abs_p = mf.abs;
        else if (df_ui_file_exists(raw_target)) abs_p = raw_target;
        if (!abs_p.empty()) {
            bld.load_companion_bcm_and_aas("", is_bcm, !is_bcm, abs_p);
            if (out.visual_tris > 0) {
                out.source_kind = "cooked_model";
                out.status_label = raw_target;
            }
        }
    } else if (vp_ends_ci(low, ".bimage") || vp_ends_ci(low, ".png") || vp_ends_ci(low, ".tga") ||
               vp_ends_ci(low, ".jpg") || vp_ends_ci(low, ".bmp") || vp_ends_ci(low, ".mega2")) {
        int tidx = bld.load_texture(raw_target);
        if (tidx >= 0) {
            bld.build_texture_swatch(tidx, raw_target);
        } else {
            out.source_kind = "empty_stage";
            out.status_label = "Empty stage";
        }
    } else if (vp_ends_ci(low, ".decl")) {
        std::string dtxt, resolved_low;
        if (!bld.read_decl_text(raw_target, dtxt, resolved_low)) {
            bool is_ent = (low.compare(0, 9, "entities/") == 0 || low.compare(0, 8, "weapons/") == 0 ||
                           low.compare(0, 12, "map-modules/") == 0 || vp_contains_ci(low, "entitydef") ||
                           vp_contains_ci(low, "md6"));
            out.source_kind = is_ent ? "no_model" : "empty_stage";
            out.status_label = is_ent ? "No model assigned" : "Empty stage";
        } else {
            bool is_mat_decl = (resolved_low.compare(0, 10, "materials/") == 0 ||
                                vp_contains_ci(resolved_low, "decls/material/") ||
                                ((vp_contains_ci(dtxt, "stageprogram") || vp_contains_ci(dtxt, "type layered") ||
                                  vp_contains_ci(dtxt, "virtualtexture")) &&
                                 !vp_contains_ci(dtxt, "type enemy") && !vp_contains_ci(dtxt, "type weapon") &&
                                 !vp_contains_ci(dtxt, "type prop")));
            if (is_mat_decl) {
                VpMat m = bld.parse_material_decl_text(resolved_low.empty() ? vp_norm_key(raw_target) : resolved_low, dtxt);
                bld.materials.push_back(m);
                if (m.is_gui_2d && m.albedo_tex >= 0) {
                    bld.build_texture_swatch(m.albedo_tex, raw_target);
                } else {
                    bld.build_material_sphere(m, "Material shader sphere");
                }
            } else {
                bool is_weap = (resolved_low.compare(0, 8, "weapons/") == 0 || vp_contains_ci(resolved_low, "weapon") ||
                                vp_contains_ci(dtxt, "type weapon"));
                bool loaded_decl_model = false;

                /* Reverse-lookup editor/templates/ when viewing a placeablesnapaiencounter wrapper */
                std::string start_txt = dtxt;
                if (vp_contains_ci(resolved_low, "placeablesnapaiencounter/")) {
                    std::string needle = vp_norm_key(resolved_low);
                    for (const VpModFile &tf : bld.mod_files) {
                        if (tf.low_rel.compare(0, 17, "editor/templates/") != 0 || !vp_ends_ci(tf.low_rel, ".decl")) continue;
                        std::string ttxt;
                        if (df_ui_read_text_file(tf.abs, ttxt) && vp_contains_ci(ttxt, needle.c_str())) {
                            start_txt = ttxt;
                            break;
                        }
                    }
                }

                auto try_md6_chain = [&](const std::string &ref, int depth, auto &self) -> bool {
                    if (depth > 6) return false;
                    std::string lbl;
                    if (bld.load_any_model_ref(ref, lbl, is_weap)) {
                        out.status_label = lbl.empty() ? ref : lbl;
                        return true;
                    }
                    std::string md6_txt, md6_low;
                    if (!bld.read_decl_text(ref, md6_txt, md6_low)) return false;
                    std::vector<std::string> sub_refs;
                    std::string sub_inh;
                    VpSceneBuilder::extract_decl_model_refs(md6_txt, sub_refs, sub_inh);
                    for (const std::string &smr : sub_refs) {
                        if (bld.load_any_model_ref(smr, lbl, is_weap)) {
                            out.status_label = lbl.empty() ? smr : lbl;
                            return true;
                        }
                        if (smr != ref && self(smr, depth + 1, self)) return true;
                    }
                    if (!sub_inh.empty() && sub_inh != ref) {
                        return self(sub_inh, depth + 1, self);
                    }
                    return false;
                };

                std::set<std::string> visited_decls;
                std::string cur_txt = start_txt;
                for (int hop = 0; hop < 12 && !loaded_decl_model; hop++) {
                    std::vector<std::string> mrefs;
                    std::string inh;
                    VpSceneBuilder::extract_decl_model_refs(cur_txt, mrefs, inh);
                    for (const std::string &mr : mrefs) {
                        if (try_md6_chain(mr, 0, try_md6_chain)) {
                            loaded_decl_model = true;
                            break;
                        }
                    }
                    if (!loaded_decl_model && !inh.empty()) {
                        std::string inh_key = vp_norm_key(inh);
                        if (visited_decls.count(inh_key)) break;
                        visited_decls.insert(inh_key);
                        std::string next_low;
                        if (!bld.read_decl_text(inh, cur_txt, next_low)) break;
                    } else {
                        break;
                    }
                }

                /* For map-modules/*.decl, also check matching stem .bmodel / .map / .world.json in the mod */
                if (!loaded_decl_model && (resolved_low.compare(0, 12, "map-modules/") == 0 ||
                                           vp_contains_ci(resolved_low, "snapmodule"))) {
                    std::string st = vp_stem(resolved_low);
                    std::string lbl;
                    if (!st.empty() && bld.load_any_model_ref(st + ".bmodel", lbl, false)) {
                        out.status_label = lbl;
                        loaded_decl_model = true;
                    } else if (!st.empty()) {
                        static const char *const kMapExts[] = {".map"};
                        VpModFile mapf;
                        if (bld.find_mod_file(st + ".map", kMapExts, 1, mapf) &&
                            bld.load_map_file_scene(mapf.abs, mapf.rel)) {
                            loaded_decl_model = true;
                        }
                    }
                }

                if (!loaded_decl_model) {
                    out.source_kind = "no_model";
                    out.status_label = "No model assigned";
                }
            }
        }
    }

    if (out.visual_tris > 0 || (app && !app->vp_composer.domain.empty() && app->vp_composer.domain != "none")) {
        bld.append_composer_overlays();
    }

    int prim_batches = 0;
    for (const VpBatch &b : out.batches) {
        if (b.pass_role == 0 && !b.verts.empty()) prim_batches++;
    }
    out.surface_count = prim_batches;
    out.has_subject = (out.visual_tris > 0);
    if (out.has_subject && !out.world_mode) {
        out.shadow[0] = (out.bounds_min.x + out.bounds_max.x) * 0.5f + 2.0f;
        out.shadow[1] = (out.bounds_min.y + out.bounds_max.y) * 0.5f - 1.5f;
        out.shadow[2] = std::max(8.0f, (out.bounds_max.x - out.bounds_min.x) * 0.55f);
        out.shadow[3] = std::max(8.0f, (out.bounds_max.y - out.bounds_min.y) * 0.60f);
    }
    if (app && !out.world_mode) {
        df_ui_viewport_ensure_gizmos(app, target_asset);
    }
}

static void sample_vp_tex_srgb_to_lin(const VpTex &tx, float u, float v, float out_lin[3], float &out_a)
{
    if (tx.w == 0 || tx.h == 0 || tx.rgba.size() < (size_t)tx.w * (size_t)tx.h * 4u) {
        out_lin[0] = out_lin[1] = out_lin[2] = 1.0f; out_a = 1.0f;
        return;
    }
    float fu = u - std::floor(u);
    float fv = v - std::floor(v);
    uint32_t ix = std::min(tx.w - 1u, (uint32_t)(fu * (float)tx.w));
    uint32_t iy = std::min(tx.h - 1u, (uint32_t)(fv * (float)tx.h));
    const uint8_t *p = &tx.rgba[((size_t)iy * tx.w + ix) * 4u];
    for (int c = 0; c < 3; c++) {
        float s = (float)p[c] * (1.0f / 255.0f);
        out_lin[c] = s * s;
    }
    out_a = (float)p[3] * (1.0f / 255.0f);
}

struct ClippedVpVert {
    VpVert v;
};

static int clip_vp_tri_near(const Mat4 &vp, const VpVert in_v[3], ClippedVpVert out_poly[4])
{
    const float near_w = 0.25f;
    float cw[3] = {
        clip_w_at(vp, {in_v[0].px, in_v[0].py, in_v[0].pz}),
        clip_w_at(vp, {in_v[1].px, in_v[1].py, in_v[1].pz}),
        clip_w_at(vp, {in_v[2].px, in_v[2].py, in_v[2].pz})
    };
    if (cw[0] >= near_w && cw[1] >= near_w && cw[2] >= near_w) {
        out_poly[0].v = in_v[0]; out_poly[1].v = in_v[1]; out_poly[2].v = in_v[2];
        return 3;
    }
    if (cw[0] < near_w && cw[1] < near_w && cw[2] < near_w) return 0;

    int cnt = 0;
    for (int i = 0; i < 3; i++) {
        int j = (i + 1) % 3;
        bool in_i = (cw[i] >= near_w), in_j = (cw[j] >= near_w);
        if (in_i && cnt < 4) out_poly[cnt++].v = in_v[i];
        if (in_i != in_j && cnt < 4) {
            float t = (near_w - cw[i]) / (cw[j] - cw[i]);
            const float *fa = reinterpret_cast<const float *>(&in_v[i]);
            const float *fb = reinterpret_cast<const float *>(&in_v[j]);
            VpVert mv{};
            float *fm = reinterpret_cast<float *>(&mv);
            for (int k = 0; k < 20; k++) fm[k] = lerpf(fa[k], fb[k], t);
            mv.zone = in_v[i].zone;
            mv.flags = in_v[i].flags;
            out_poly[cnt++].v = mv;
        }
    }
    return cnt >= 3 ? cnt : 0;
}

static void render_real_scene_cpu(Target &t, const Mat4 &vp, const StageParams &sp,
                                  const RealStageScene &scene)
{
    const LightRig rig = studio_light_rig();
    const int mode = sp.shade;

    for (const VpBatch &batch : scene.batches) {
        if (batch.pass_role == 3 && mode != 3) continue;
        if (batch.pass_role == 4 && mode != 4) continue;
        const bool is_helper = (batch.pass_role == 3 || batch.pass_role == 4);
        const VpTex *alb_tx = (batch.albedo_tex >= 0 && (size_t)batch.albedo_tex < scene.textures.size())
                            ? &scene.textures[(size_t)batch.albedo_tex] : nullptr;
        const VpTex *emi_tx = (batch.emissive_tex >= 0 && (size_t)batch.emissive_tex < scene.textures.size())
                            ? &scene.textures[(size_t)batch.emissive_tex] : nullptr;

        for (size_t ti = 0; ti + 2 < batch.verts.size(); ti += 3u) {
            const VpVert tri_in[3] = {batch.verts[ti], batch.verts[ti + 1], batch.verts[ti + 2]};
            uint32_t fl = (uint32_t)(tri_in[0].flags + 0.5f);
            unsigned char zone = (unsigned char)(tri_in[0].zone + 0.5f);

            ClippedVpVert poly[4];
            int pcnt = clip_vp_tri_near(vp, tri_in, poly);
            if (pcnt < 3) continue;

            for (int sub = 0; sub < pcnt - 2; sub++) {
                const VpVert &v0 = poly[0].v;
                const VpVert &v1 = poly[sub + 1].v;
                const VpVert &v2 = poly[sub + 2].v;
                ClipVert c0 = project_point(vp, {v0.px, v0.py, v0.pz}, t.w, t.h);
                ClipVert c1 = project_point(vp, {v1.px, v1.py, v1.pz}, t.w, t.h);
                ClipVert c2 = project_point(vp, {v2.px, v2.py, v2.pz}, t.w, t.h);
                if (!c0.valid || !c1.valid || !c2.valid) continue;

                float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
                if (std::fabs(area) < 0.25f) continue;
                bool is_backface = (area > 0.0f);
                if (is_backface && !batch.twosided && !is_helper && mode != 1 && mode != 5) continue;

                int min_x = std::max(0, (int)std::floor(std::min({c0.sx, c1.sx, c2.sx})));
                int max_x = std::min(t.w - 1, (int)std::ceil(std::max({c0.sx, c1.sx, c2.sx})));
                int min_y = std::max(0, (int)std::floor(std::min({c0.sy, c1.sy, c2.sy})));
                int max_y = std::min(t.h - 1, (int)std::ceil(std::max({c0.sy, c1.sy, c2.sy})));
                float inv_area = 1.0f / area;

                for (int py = min_y; py <= max_y; py++) {
                    float fy = (float)py + 0.5f;
                    for (int px = min_x; px <= max_x; px++) {
                        float fx = (float)px + 0.5f;
                        float w0 = ((c1.sx - fx) * (c2.sy - fy) - (c1.sy - fy) * (c2.sx - fx)) * inv_area;
                        float w1 = ((c2.sx - fx) * (c0.sy - fy) - (c2.sy - fy) * (c0.sx - fx)) * inv_area;
                        float w2 = 1.0f - w0 - w1;
                        if (w0 < -0.0001f || w1 < -0.0001f || w2 < -0.0001f) continue;

                        float z = c0.ndc_z * w0 + c1.ndc_z * w1 + c2.ndc_z * w2;
                        size_t pidx = (size_t)py * (size_t)t.w + (size_t)px;
                        if (z > t.zbuf[pidx]) continue;

                        float iw = c0.inv_w * w0 + c1.inv_w * w1 + c2.inv_w * w2;
                        float pw0 = w0, pw1 = w1, pw2 = w2;
                        if (iw > 1e-8f) {
                            pw0 = c0.inv_w * w0 / iw;
                            pw1 = c1.inv_w * w1 / iw;
                            pw2 = c2.inv_w * w2 / iw;
                        }

                        float u = v0.u * pw0 + v1.u * pw1 + v2.u * pw2;
                        float v = v0.v * pw0 + v1.v * pw1 + v2.v * pw2;
                        Vec3 wn = v3_norm({
                            v0.nx * pw0 + v1.nx * pw1 + v2.nx * pw2,
                            v0.ny * pw0 + v1.ny * pw1 + v2.ny * pw2,
                            v0.nz * pw0 + v1.nz * pw1 + v2.nz * pw2
                        });
                        if (is_backface) wn = v3_mul(wn, -1.0f);

                        Material mat{};
                        mat.albedo[0] = v0.ar * pw0 + v1.ar * pw1 + v2.ar * pw2;
                        mat.albedo[1] = v0.ag * pw0 + v1.ag * pw1 + v2.ag * pw2;
                        mat.albedo[2] = v0.ab * pw0 + v1.ab * pw1 + v2.ab * pw2;
                        mat.rough = v0.rough * pw0 + v1.rough * pw1 + v2.rough * pw2;
                        mat.metal = v0.metal * pw0 + v1.metal * pw1 + v2.metal * pw2;
                        mat.emissive[0] = (v0.er * pw0 + v1.er * pw1 + v2.er * pw2) * sp.emissive_gain;
                        mat.emissive[1] = (v0.eg * pw0 + v1.eg * pw1 + v2.eg * pw2) * sp.emissive_gain;
                        mat.emissive[2] = (v0.eb * pw0 + v1.eb * pw1 + v2.eb * pw2) * sp.emissive_gain;

                        float tex_a = 1.0f;
                        if (alb_tx) {
                            float tl[3];
                            sample_vp_tex_srgb_to_lin(*alb_tx, u, v, tl, tex_a);
                            for (int k = 0; k < 3; k++) mat.albedo[k] *= tl[k];
                        }
                        if (emi_tx) {
                            float el[3], ea = 1.0f;
                            sample_vp_tex_srgb_to_lin(*emi_tx, u, v, el, ea);
                            for (int k = 0; k < 3; k++) mat.emissive[k] *= el[k];
                        }

                        bool alpha_cut = (batch.alpha_mode == 1 && tex_a < batch.alpha_cutoff);
                        float ndotl_key = std::max(0.0f, v3_dot(wn, rig.key_dir));
                        float out_c[3] = {0.5f, 0.5f, 0.5f};
                        float alpha = (batch.alpha_mode == 2) ? clampf(tex_a, 0.15f, 1.0f) : 1.0f;

                        Vec3 wp = {
                            v0.px * pw0 + v1.px * pw1 + v2.px * pw2,
                            v0.py * pw0 + v1.py * pw1 + v2.py * pw2,
                            v0.pz * pw0 + v1.pz * pw1 + v2.pz * pw2
                        };

                        if (mode == 0) {
                            if (alpha_cut) continue;
                            Vec3 to_eye = v3_sub(sp.eye, wp);
                            float dist = std::sqrt(std::max(1e-6f, v3_dot(to_eye, to_eye)));
                            if (fl & VP_F_WORLD_GRID) {
                                float gf = world_brush_grid_factor(wp, wn, dist);
                                for (int k = 0; k < 3; k++) mat.albedo[k] *= gf;
                            }
                            shade_lit(mat, wn, v3_mul(to_eye, 1.0f / dist), rig, out_c);
                        } else if (mode == 6) {
                            if (alpha_cut) continue;
                            float gf = (fl & VP_F_WORLD_GRID)
                                ? world_brush_grid_factor(wp, wn, std::sqrt(std::max(1e-6f, v3_dot(v3_sub(sp.eye, wp), v3_sub(sp.eye, wp)))))
                                : 1.0f;
                            for (int k = 0; k < 3; k++) out_c[k] = to_srgb(mat.albedo[k] * gf);
                        } else if (mode == 7) {
                            if (alpha_cut) continue;
                            out_c[0] = wn.x * 0.5f + 0.5f; out_c[1] = wn.y * 0.5f + 0.5f; out_c[2] = wn.z * 0.5f + 0.5f;
                        } else if (mode == 8) {
                            if (alpha_cut) continue;
                            out_c[0] = out_c[1] = out_c[2] = mat.rough * (0.85f + 0.15f * ndotl_key);
                        } else if (mode == 9) {
                            if (alpha_cut) continue;
                            float zc[3];
                            zone_color(zone, zc);
                            float sh = 0.55f + 0.45f * ndotl_key;
                            for (int k = 0; k < 3; k++) out_c[k] = zc[k] * sh;
                        } else if (mode == 1) {
                            if (alpha_cut) {
                                out_c[0] = 1.0f; out_c[1] = 0.16f; out_c[2] = 0.62f; alpha = 1.0f;
                            } else if (is_backface && !batch.twosided) {
                                int chk = (((px >> 2) ^ (py >> 2)) & 1);
                                out_c[0] = chk ? 0.13f : 0.07f;
                                out_c[1] = chk ? 0.84f : 0.47f;
                                out_c[2] = chk ? 1.00f : 0.61f;
                            } else {
                                out_c[0] = out_c[1] = out_c[2] = 0.33f + ndotl_key * 0.30f;
                            }
                        } else if (mode == 2) {
                            if (alpha_cut) continue;
                            if (fl & VP_F_EMISSIVE) {
                                for (int k = 0; k < 3; k++) out_c[k] = to_srgb(aces_tonemap(mat.emissive[k] * 1.6f));
                            } else {
                                out_c[0] = 0.05f; out_c[1] = 0.055f; out_c[2] = 0.07f;
                            }
                        } else if (mode == 3) {
                            if (fl & VP_F_COLLISION_SOLID) {
                                out_c[0] = 0.88f; out_c[1] = 0.27f; out_c[2] = 0.24f; alpha = 0.42f;
                            } else if (fl & VP_F_COLLISION_GRATE) {
                                int stripe = ((px + py) >> 2) & 1;
                                out_c[0] = 0.18f; out_c[1] = stripe ? 0.85f : 0.59f; out_c[2] = 0.94f; alpha = 0.54f;
                            } else {
                                if (alpha_cut) continue;
                                out_c[0] = out_c[1] = out_c[2] = 0.26f + ndotl_key * 0.22f;
                            }
                        } else if (mode == 4) {
                            if (fl & VP_F_NAVMESH) {
                                float b0 = v0.bary0 * pw0 + v1.bary0 * pw1 + v2.bary0 * pw2;
                                float b1 = v0.bary1 * pw0 + v1.bary1 * pw1 + v2.bary1 * pw2;
                                float edge = std::min({b0, b1, 1.0f - b0 - b1});
                                if (edge < 0.035f) { out_c[0] = 0.45f; out_c[1] = 0.97f; out_c[2] = 0.66f; alpha = 0.92f; }
                                else { out_c[0] = 0.19f; out_c[1] = 0.74f; out_c[2] = 0.42f; alpha = 0.50f; }
                            } else if (fl & VP_F_STEEP) {
                                out_c[0] = 0.85f; out_c[1] = 0.20f; out_c[2] = 0.18f;
                            } else {
                                if (alpha_cut) continue;
                                float lit = 0.30f + ndotl_key * 0.32f;
                                out_c[0] = 0.86f * lit; out_c[1] = 0.94f * lit; out_c[2] = 1.08f * lit;
                            }
                        } else { /* 5: UV Checker */
                            int cu = ((int)std::floor(u * 6.0f)) & 1;
                            int cv = ((int)std::floor(v * 6.0f)) & 1;
                            float sh = ((cu ^ cv) ? 0.62f : 0.36f) * (0.6f + 0.4f * ndotl_key);
                            out_c[0] = sh * (0.78f + 0.22f * std::fmod(std::fabs(u), 1.0f));
                            out_c[1] = sh;
                            out_c[2] = sh * (0.78f + 0.22f * std::fmod(std::fabs(v), 1.0f));
                        }

                        if ((fl & VP_F_STEEP) && scene.show_steep && mode != 7 && mode != 2) {
                            int stripe = ((px + py) >> 2) & 1;
                            float ba = stripe ? 0.54f : 0.32f;
                            out_c[0] = lerpf(out_c[0], 0.94f, ba);
                            out_c[1] = lerpf(out_c[1], 0.16f, ba);
                            out_c[2] = lerpf(out_c[2], 0.14f, ba);
                        }

                        if (!is_helper && alpha >= 0.99f) t.zbuf[pidx] = z;
                        t.blend(px, py, out_c[0], out_c[1], out_c[2], alpha);
                    }
                }
            }
        }
    }
}

static void append_aligned4(std::vector<uint8_t> &bin, const void *src, size_t nbytes, size_t &out_off, size_t &out_len)
{
    while ((bin.size() & 3u) != 0u) bin.push_back(0u);
    out_off = bin.size();
    out_len = nbytes;
    if (nbytes > 0 && src) {
        const uint8_t *p = static_cast<const uint8_t *>(src);
        bin.insert(bin.end(), p, p + nbytes);
    }
    while ((bin.size() & 3u) != 0u) bin.push_back(0u);
}

} /* namespace */

bool df_ui_export_viewport_scene(DfUiApp *app,
                                 const std::string &target_asset,
                                 std::vector<uint8_t> &out_packet,
                                 std::string &out_source,
                                 DfViewportStats *out_stats)
{
    RealStageScene scene;
    load_real_stage_scene(app, target_asset, scene);
    out_source = scene.source_kind;
    if (out_stats) {
        out_stats->tris = scene.visual_tris;
        out_stats->surfaces = scene.surface_count;
    }

    std::vector<uint8_t> bin;
    bin.reserve(65536);

    struct SliceRef { size_t off = 0, len = 0, count = 0; };
    std::vector<SliceRef> tex_refs(scene.textures.size());
    for (size_t i = 0; i < scene.textures.size(); i++) {
        const VpTex &tx = scene.textures[i];
        append_aligned4(bin, tx.rgba.data(), tx.rgba.size(), tex_refs[i].off, tex_refs[i].len);
    }

    std::vector<SliceRef> batch_refs(scene.batches.size());
    for (size_t i = 0; i < scene.batches.size(); i++) {
        const VpBatch &b = scene.batches[i];
        batch_refs[i].count = b.verts.size();
        append_aligned4(bin, b.verts.data(), b.verts.size() * sizeof(VpVert), batch_refs[i].off, batch_refs[i].len);
    }

    SliceRef trans_ref, dline_ref, xline_ref, wire_ref, pt_ref;
    trans_ref.count = scene.translucent_tris.size();
    append_aligned4(bin, scene.translucent_tris.data(), scene.translucent_tris.size() * sizeof(VpColVert), trans_ref.off, trans_ref.len);
    dline_ref.count = scene.depth_lines.size();
    append_aligned4(bin, scene.depth_lines.data(), scene.depth_lines.size() * sizeof(VpColVert), dline_ref.off, dline_ref.len);
    xline_ref.count = scene.xray_lines.size();
    append_aligned4(bin, scene.xray_lines.data(), scene.xray_lines.size() * sizeof(VpColVert), xline_ref.off, xline_ref.len);
    wire_ref.count = scene.wire_lines.size();
    append_aligned4(bin, scene.wire_lines.data(), scene.wire_lines.size() * sizeof(VpColVert), wire_ref.off, wire_ref.len);
    pt_ref.count = scene.points.size();
    append_aligned4(bin, scene.points.data(), scene.points.size() * sizeof(VpPointVert), pt_ref.off, pt_ref.len);

    auto write_slice = [](DfJWriter &jw, const char *key, const SliceRef &r) {
        jw.key(key);
        jw.raw("{\"vertCount\":"); jw.u64((unsigned long long)r.count);
        jw.raw(",\"byteOffset\":"); jw.u64((unsigned long long)r.off);
        jw.raw(",\"byteLength\":"); jw.u64((unsigned long long)r.len);
        jw.ch('}');
    };

    DfJWriter jw;
    jw.ch('{');
    jw.key("source"); jw.str(scene.source_kind); jw.ch(',');
    jw.key("statusLabel"); jw.str(scene.status_label); jw.ch(',');
    jw.key("worldMode"); jw.boolean(scene.world_mode); jw.ch(',');
    jw.key("hasSubject"); jw.boolean(scene.has_subject); jw.ch(',');
    jw.key("tris"); jw.i64(scene.visual_tris); jw.ch(',');
    jw.key("surfaces"); jw.i64(scene.surface_count); jw.ch(',');
    jw.key("emissiveGain"); jw.f64(scene.emissive_gain); jw.ch(',');
    jw.key("showSteep"); jw.boolean(scene.show_steep); jw.ch(',');
    jw.key("boundsMin"); jw.ch('[');
    jw.f64(scene.bounds_min.x); jw.ch(','); jw.f64(scene.bounds_min.y); jw.ch(','); jw.f64(scene.bounds_min.z);
    jw.raw("],");
    jw.key("boundsMax"); jw.ch('[');
    jw.f64(scene.bounds_max.x); jw.ch(','); jw.f64(scene.bounds_max.y); jw.ch(','); jw.f64(scene.bounds_max.z);
    jw.raw("],");
    jw.key("shadow"); jw.ch('[');
    jw.f64(scene.shadow[0]); jw.ch(','); jw.f64(scene.shadow[1]); jw.ch(',');
    jw.f64(scene.shadow[2]); jw.ch(','); jw.f64(scene.shadow[3]);
    jw.raw("],");

    jw.key("textures"); jw.ch('[');
    for (size_t i = 0; i < scene.textures.size(); i++) {
        if (i > 0) jw.ch(',');
        const VpTex &tx = scene.textures[i];
        jw.ch('{');
        jw.key("w"); jw.u64(tx.w); jw.ch(',');
        jw.key("h"); jw.u64(tx.h); jw.ch(',');
        jw.key("byteOffset"); jw.u64((unsigned long long)tex_refs[i].off); jw.ch(',');
        jw.key("byteLength"); jw.u64((unsigned long long)tex_refs[i].len);
        jw.ch('}');
    }
    jw.raw("],");

    jw.key("batches"); jw.ch('[');
    for (size_t i = 0; i < scene.batches.size(); i++) {
        if (i > 0) jw.ch(',');
        const VpBatch &b = scene.batches[i];
        jw.ch('{');
        jw.key("passRole"); jw.i64(b.pass_role); jw.ch(',');
        jw.key("albedoTex"); jw.i64(b.albedo_tex); jw.ch(',');
        jw.key("emissiveTex"); jw.i64(b.emissive_tex); jw.ch(',');
        jw.key("alphaMode"); jw.i64(b.alpha_mode); jw.ch(',');
        jw.key("alphaCutoff"); jw.f64(b.alpha_cutoff); jw.ch(',');
        jw.key("twosided"); jw.boolean(b.twosided); jw.ch(',');
        jw.key("vertCount"); jw.u64((unsigned long long)batch_refs[i].count); jw.ch(',');
        jw.key("byteOffset"); jw.u64((unsigned long long)batch_refs[i].off); jw.ch(',');
        jw.key("byteLength"); jw.u64((unsigned long long)batch_refs[i].len);
        jw.ch('}');
    }
    jw.raw("],");

    write_slice(jw, "translucentTris", trans_ref); jw.ch(',');
    write_slice(jw, "depthLines", dline_ref); jw.ch(',');
    write_slice(jw, "xrayLines", xline_ref); jw.ch(',');
    write_slice(jw, "wireLines", wire_ref); jw.ch(',');
    write_slice(jw, "points", pt_ref); jw.ch(',');

    /* Spatial gizmos & selected world brush 6-face extrusion metadata for GPU overlay */
    jw.key("gizmos"); jw.ch('[');
    if (app && !scene.world_mode) {
        for (size_t i = 0; i < app->vp_gizmos.size(); i++) {
            if (i > 0) jw.ch(',');
            const DfVpGizmo &g = app->vp_gizmos[i];
            float gx = g.pos[0], gy = g.pos[1], gz = g.pos[2];
            if ((g.kind == "socket" || g.kind == "wound_sphere") && !scene.posed_joints.empty()) {
                std::string klow = g.item_id;
                for (char &ch : klow) ch = (char)tolower((unsigned char)ch);
                auto it = scene.posed_joints.find(klow);
                if (it != scene.posed_joints.end()) {
                    gx = it->second.x;
                    gy = it->second.y;
                    gz = it->second.z;
                }
            }
            jw.ch('{');
            jw.key("kind"); jw.str(g.kind); jw.ch(',');
            jw.key("id"); jw.str(g.item_id); jw.ch(',');
            jw.key("pos"); jw.ch('[');
            jw.f64(gx); jw.ch(','); jw.f64(gy); jw.ch(','); jw.f64(gz);
            jw.raw("],");
            jw.key("ext"); jw.ch('[');
            jw.f64(g.ext[0]); jw.ch(','); jw.f64(g.ext[1]); jw.ch(','); jw.f64(g.ext[2]);
            jw.raw("],");
            jw.key("radius"); jw.f64(g.radius);
            jw.ch('}');
        }
    }
    jw.raw("],");
    jw.key("selectedGizmo"); jw.i64(app ? app->vp_selected : -1); jw.ch(',');
    jw.key("worldExtrude");
    bool wrote_extrude = false;
    if (app && scene.world_mode && app->vp_world.tool_mode != "terrainSculpt" && app->vp_world.tool_mode != "walk") {
        const DfVpWorldScene &ws = app->vp_world;
        int sel_idx = -1;
        bool sel_vol = false;
        if (!ws.selected_id.empty()) {
            for (size_t i = 0; i < ws.brushes.size(); i++) {
                if (ws.brushes[i].id == ws.selected_id && !ws.brushes[i].hidden) { sel_idx = (int)i; break; }
            }
            if (sel_idx < 0) {
                for (size_t i = 0; i < ws.volumes.size(); i++) {
                    if (ws.volumes[i].id == ws.selected_id && !ws.volumes[i].hidden) { sel_idx = (int)i; sel_vol = true; break; }
                }
            }
        }
        if (sel_idx < 0 && !ws.brushes.empty()) {
            for (size_t i = 0; i < ws.brushes.size(); i++) {
                if (!ws.brushes[i].hidden && ws.brushes[i].shape != "hollow_room" && ws.brushes[i].shape != "subtract") {
                    sel_idx = (int)i; break;
                }
            }
            if (sel_idx < 0) sel_idx = 0;
        }
        if (sel_idx >= 0) {
            const float *bmn = sel_vol ? ws.volumes[(size_t)sel_idx].mins : ws.brushes[(size_t)sel_idx].mins;
            const float *bmx = sel_vol ? ws.volumes[(size_t)sel_idx].maxs : ws.brushes[(size_t)sel_idx].maxs;
            int active_face = DF_VP_FACE_NONE;
            if (ws.brush_drag.active && ws.brush_drag.index == sel_idx && ws.brush_drag.is_volume == sel_vol) {
                active_face = ws.brush_drag.face;
            } else if (ws.hover_index == sel_idx && ws.hover_is_volume == sel_vol) {
                active_face = ws.hover_face;
            }
            jw.ch('{');
            jw.key("mins"); jw.ch('['); jw.f64(bmn[0]); jw.ch(','); jw.f64(bmn[1]); jw.ch(','); jw.f64(bmn[2]); jw.raw("],");
            jw.key("maxs"); jw.ch('['); jw.f64(bmx[0]); jw.ch(','); jw.f64(bmx[1]); jw.ch(','); jw.f64(bmx[2]); jw.raw("],");
            jw.key("activeFace"); jw.i64(active_face);
            jw.ch('}');
            wrote_extrude = true;
        }
    }
    if (!wrote_extrude) jw.raw("null");
    jw.ch('}');

    const uint32_t json_len = (uint32_t)jw.buf.size();
    const uint32_t padded_json = (json_len + 3u) & ~3u;
    const uint32_t bin_offset = 16u + padded_json;

    out_packet.resize((size_t)bin_offset + bin.size(), 0u);
    const uint32_t magic_le = 0x53564644u; /* "DFVS" */
    const uint32_t ver_le = 1u;
    std::memcpy(out_packet.data() + 0u, &magic_le, 4u);
    std::memcpy(out_packet.data() + 4u, &ver_le, 4u);
    std::memcpy(out_packet.data() + 8u, &json_len, 4u);
    std::memcpy(out_packet.data() + 12u, &bin_offset, 4u);
    if (json_len > 0) {
        std::memcpy(out_packet.data() + 16u, jw.buf.data(), json_len);
    }
    for (uint32_t p = json_len; p < padded_json; p++) {
        out_packet[16u + p] = (uint8_t)' ';
    }
    if (!bin.empty()) {
        std::memcpy(out_packet.data() + bin_offset, bin.data(), bin.size());
    }
    return true;
}

bool df_ui_render_viewport_frame(DfUiApp *app,
                                 const std::string &target_asset,
                                 const df_viewport_camera_t &cam,
                                 int shade_mode,
                                 unsigned overlay_flags,
                                 int width, int height,
                                 std::vector<uint8_t> &out_rgba,
                                 std::string &out_source,
                                 DfViewportStats *out_stats)
{
    if (width < 64) width = 64;
    if (width > 1920) width = 1920;
    if (height < 64) height = 64;
    if (height > 1200) height = 1200;
    if (shade_mode < 0 || shade_mode > 9) shade_mode = 0;

    RealStageScene scene;
    load_real_stage_scene(app, target_asset, scene);
    out_source = scene.source_kind;
    if (out_stats) {
        out_stats->tris = scene.visual_tris;
        out_stats->surfaces = scene.surface_count;
    }

    const StageCam sc = resolve_stage_cam(cam);
    StageParams sp;
    sp.is_dark = !(app && app->current_theme == "light");
    sp.world_mode = scene.world_mode;
    sp.has_subject = scene.has_subject;
    sp.shade = shade_mode;
    sp.overlays = overlay_flags;
    sp.eye = sc.eye;
    sp.tgt = sc.tgt;
    sp.fov = sc.fov;
    sp.time_s = cam.time_s;
    sp.emissive_gain = scene.emissive_gain;
    sp.shadow_center = {scene.shadow[0], scene.shadow[1], 0.0f};
    sp.shadow_rx = scene.shadow[2];
    sp.shadow_ry = scene.shadow[3];

    const size_t px_total = (size_t)width * (size_t)height;
    const int ss = (px_total <= 240000u) ? 2 : 1;
    Target t;
    t.init(width * ss, height * ss);
    Mat4 vp = stage_view_proj(sc, width, height);

    render_stage_background(t, vp, sp, (float)ss);
    render_real_scene_cpu(t, vp, sp, scene);

    for (size_t i = 0; i + 2 < scene.translucent_tris.size(); i += 3u) {
        const VpColVert &a = scene.translucent_tris[i];
        const VpColVert &b = scene.translucent_tris[i + 1];
        const VpColVert &c = scene.translucent_tris[i + 2];
        render_translucent_tri(t, vp, {a.x, a.y, a.z}, {b.x, b.y, b.z}, {c.x, c.y, c.z}, a.r, a.g, a.b, a.a);
    }

    if (overlay_flags & DF_VP_OVERLAY_GRID) {
        float z_top = scene.world_mode ? 128.0f : std::max(28.0f, scene.bounds_max.z * 0.4f);
        draw_line_3d(t, vp, v3(0.0f, 0.0f, 0.0f), v3(0.0f, 0.0f, z_top), 0.36f, 0.58f, 0.98f, 0.85f, ss + 1, true);
    }
    if (overlay_flags & DF_VP_OVERLAY_WIRE) {
        for (size_t i = 0; i + 1 < scene.wire_lines.size(); i += 2u) {
            const VpColVert &a = scene.wire_lines[i], &b = scene.wire_lines[i + 1];
            draw_line_3d(t, vp, {a.x, a.y, a.z}, {b.x, b.y, b.z}, a.r, a.g, a.b, a.a, ss, true);
        }
    }
    for (size_t i = 0; i + 1 < scene.depth_lines.size(); i += 2u) {
        const VpColVert &a = scene.depth_lines[i], &b = scene.depth_lines[i + 1];
        draw_line_3d(t, vp, {a.x, a.y, a.z}, {b.x, b.y, b.z}, a.r, a.g, a.b, a.a, ss, true);
    }
    for (size_t i = 0; i + 1 < scene.xray_lines.size(); i += 2u) {
        const VpColVert &a = scene.xray_lines[i], &b = scene.xray_lines[i + 1];
        draw_line_3d(t, vp, {a.x, a.y, a.z}, {b.x, b.y, b.z}, a.r, a.g, a.b, a.a, ss + 1, false);
    }

    if (scene.world_mode) {
        if (overlay_flags & DF_VP_OVERLAY_BOUNDS) {
            draw_wire_aabb(t, vp, scene.bounds_min, scene.bounds_max, kBoundsCol[0], kBoundsCol[1], kBoundsCol[2], 0.80f, ss);
        }
        if (app && app->vp_world.active && app->vp_world.tool_mode != "terrainSculpt" && app->vp_world.tool_mode != "walk") {
            const DfVpWorldScene &ws = app->vp_world;
            int sel_idx = -1;
            bool sel_vol = false;
            for (size_t i = 0; i < ws.brushes.size(); i++) {
                if (!ws.brushes[i].hidden && ws.brushes[i].id == ws.selected_id) { sel_idx = (int)i; break; }
            }
            if (sel_idx < 0) {
                for (size_t i = 0; i < ws.volumes.size(); i++) {
                    if (!ws.volumes[i].hidden && ws.volumes[i].id == ws.selected_id) { sel_idx = (int)i; sel_vol = true; break; }
                }
            }
            if (sel_idx >= 0) {
                const float *bmn = sel_vol ? ws.volumes[(size_t)sel_idx].mins : ws.brushes[(size_t)sel_idx].mins;
                const float *bmx = sel_vol ? ws.volumes[(size_t)sel_idx].maxs : ws.brushes[(size_t)sel_idx].maxs;
                render_6face_extrusion_handles(t, vp, cam, height, (float)ss, app, bmn, bmx, sel_idx, sel_vol);
            }
        }
    } else {
        render_gizmo_layer(t, vp, sc, cam, height, (float)ss, app, overlay_flags, shade_mode, scene.bounds_min, scene.bounds_max);
        render_composer_overlays(t, vp, app, (float)ss);
    }

    render_orientation_gizmo(t, sp, (float)ss);
    out_rgba.assign(px_total * 4u, 0u);
    downsample_to_rgba(t, ss, width, height, out_rgba.data());
    return true;
}

/* -------------------------------------------------------------------------
 * Public camera math, gizmo set management, deterministic ray picking,
 * axis / plane / radius constrained dragging, and timeline pose articulation.
 * ------------------------------------------------------------------------- */

namespace {

static bool ray_hit_axis_plane(const DfVpRay &ray, int axis, float value, Vec3 &hit)
{
    float dcomp = ray.dir[axis];
    if (std::fabs(dcomp) < 1e-4f) return false;
    float t = (value - ray.origin[axis]) / dcomp;
    if (!(t > 0.0f) || !std::isfinite(t)) return false;
    hit = v3_add(v3_from(ray.origin), v3_mul(v3_from(ray.dir), t));
    return true;
}

static bool ray_hit_plane(const DfVpRay &ray, Vec3 p0, Vec3 n, Vec3 &hit)
{
    Vec3 o = v3_from(ray.origin), d = v3_from(ray.dir);
    float den = v3_dot(d, n);
    if (std::fabs(den) < 1e-5f) return false;
    float t = v3_dot(v3_sub(p0, o), n) / den;
    if (!(t > 0.0f) || !std::isfinite(t)) return false;
    hit = v3_add(o, v3_mul(d, t));
    return true;
}

/* Parameter t of the point on line p0 + t*a (|a| = 1) closest to the cursor ray. */
static bool closest_axis_param(Vec3 p0, Vec3 a, const DfVpRay &ray, float &out_t)
{
    Vec3 o = v3_from(ray.origin), d = v3_from(ray.dir);
    Vec3 w0 = v3_sub(p0, o);
    float b = v3_dot(a, d);
    float dd = v3_dot(a, w0);
    float e = v3_dot(d, w0);
    float denom = 1.0f - b * b;
    if (denom < 1e-6f) return false; /* axis points straight at the camera */
    out_t = (b * e - dd) / denom;
    return std::isfinite(out_t) != 0;
}

static int dominant_axis(Vec3 v)
{
    float ax = std::fabs(v.x), ay = std::fabs(v.y), az = std::fabs(v.z);
    if (ax >= ay && ax >= az) return 0;
    return (ay >= az) ? 1 : 2;
}

static void push_gizmo(std::vector<DfVpGizmo> &out, const char *kind, const char *id,
                       float x, float y, float z, float radius = 0.0f,
                       float ex = 0.0f, float ey = 0.0f, float ez = 0.0f)
{
    DfVpGizmo g;
    g.kind = kind;
    g.item_id = id;
    g.pos[0] = x; g.pos[1] = y; g.pos[2] = z;
    g.ext[0] = ex; g.ext[1] = ey; g.ext[2] = ez;
    g.radius = radius;
    out.push_back(g);
}

static std::string first_str(const DfJVal &o, const char *const *keys, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        const DfJVal *v = o.get(keys[i]);
        if (v && v->type == DfJType::String && !v->sval.empty()) return v->sval;
    }
    return std::string();
}

static bool read_vec3(const DfJVal *v, float out[3])
{
    if (!v || v->type != DfJType::Array || v->arr.size() < 3) return false;
    for (int k = 0; k < 3; k++) {
        if (v->arr[(size_t)k].type != DfJType::Number) return false;
    }
    for (int k = 0; k < 3; k++) out[k] = (float)v->arr[(size_t)k].nval;
    return true;
}

static inline float tidy(float v) { return (std::fabs(v) < 0.05f) ? 0.0f : v; }

static bool asset_is_room(const std::string &asset)
{
    std::string low = asset;
    for (char &c : low) c = (char)std::tolower((unsigned char)c);
    if (low.find("map-modules/") != std::string::npos || low.find("/rooms/") != std::string::npos) return true;
    if (low.find("snapmoduleinfo") != std::string::npos || low.find("room") != std::string::npos) return true;
    return low.size() > 4 && low.compare(low.size() - 4, 4, ".map") == 0;
}

} /* namespace */

bool df_ui_viewport_unproject(const df_viewport_camera_t &cam, int width, int height,
                              float sx, float sy, DfVpRay &out_ray)
{
    if (width <= 0 || height <= 0) return false;
    const StageCam sc = resolve_stage_cam(cam);
    Vec3 f, r, u;
    stage_basis(sc, f, r, u);
    float tan_half = std::tan(sc.fov * (3.1415926535f / 180.0f) * 0.5f);
    float aspect = (float)width / (float)height;
    if (aspect <= 0.05f) aspect = 1.0f;
    float ndc_x = 2.0f * (sx / (float)width) - 1.0f;
    float ndc_y = 1.0f - 2.0f * (sy / (float)height);
    Vec3 d = v3_norm(v3_add(f, v3_add(v3_mul(r, ndc_x * tan_half * aspect), v3_mul(u, ndc_y * tan_half))));
    v3_store(sc.eye, out_ray.origin);
    v3_store(d, out_ray.dir);
    return true;
}

bool df_ui_viewport_project(const df_viewport_camera_t &cam, int width, int height,
                            const float p[3], float out_xy[2])
{
    if (width <= 0 || height <= 0 || !p || !out_xy) return false;
    const StageCam sc = resolve_stage_cam(cam);
    const Mat4 vp = stage_view_proj(sc, width, height);
    ClipVert c = project_point(vp, v3_from(p), width, height);
    if (!c.valid) return false;
    out_xy[0] = c.sx;
    out_xy[1] = c.sy;
    return true;
}

float df_ui_viewport_handle_len(const df_viewport_camera_t &cam, int height, const float origin[3], bool selected)
{
    const StageCam sc = resolve_stage_cam(cam);
    Vec3 f, r, u;
    stage_basis(sc, f, r, u);
    float depth = v3_dot(v3_sub(v3_from(origin), sc.eye), f);
    if (depth < 1.0f) depth = 1.0f;
    float tan_half = std::tan(sc.fov * (3.1415926535f / 180.0f) * 0.5f);
    float px = selected ? 64.0f : 44.0f;
    float hh = (float)(height > 0 ? height : 400);
    return std::max(0.5f, depth * 2.0f * tan_half * (px / hh));
}

void df_ui_viewport_default_gizmos(const std::string &target_asset, std::vector<DfVpGizmo> &out)
{
    out.clear();
    if (target_asset.empty()) return;
    std::string low = target_asset;
    for (char &c : low) c = (char)std::tolower((unsigned char)c);
    if (low == "mod.json" || low == ".gitignore" ||
        (low.size() > 4 && low.compare(low.size() - 4, 4, ".lua") == 0) ||
        (low.size() > 5 && low.compare(low.size() - 5, 5, ".json") == 0)) {
        return;
    }
    /* Only emit real authored / subject-derived gizmos; never fabricate humanoid boxes. */
}

bool df_ui_viewport_gizmo_visible(const DfVpGizmo &g, unsigned overlay_flags, int shade_mode)
{
    if (g.kind == "editor_bounds") return (overlay_flags & DF_VP_OVERLAY_BOUNDS) != 0u;
    if (g.kind == "wound_sphere") return (overlay_flags & DF_VP_OVERLAY_SOCKETS) != 0u || shade_mode == 9;
    return (overlay_flags & DF_VP_OVERLAY_SOCKETS) != 0u;
}

void df_ui_viewport_ensure_gizmos(DfUiApp *app, const std::string &target_asset)
{
    if (!app) return;
    if (app->vp_gizmos_ready && app->vp_gizmo_asset == target_asset) return;
    if (app->vp_gizmos_ready && app->vp_drag.active) return; /* never rebuild mid-drag */
    df_ui_viewport_default_gizmos(target_asset, app->vp_gizmos);
    app->vp_gizmo_asset = target_asset;
    app->vp_gizmos_ready = true;
    app->vp_selected = -1;
    app->vp_hover_gizmo = -1;
    app->vp_hover_handle = DF_VP_HANDLE_NONE;
    app->vp_drag = DfVpDrag();
}

int df_ui_viewport_find_gizmo(const std::vector<DfVpGizmo> &gizmos, const std::string &kind, const std::string &item_id)
{
    for (size_t i = 0; i < gizmos.size(); i++) {
        if (gizmos[i].kind == kind && gizmos[i].item_id == item_id) return (int)i;
    }
    if (kind == "editor_bounds") {
        for (size_t i = 0; i < gizmos.size(); i++) {
            if (gizmos[i].kind == kind) return (int)i;
        }
    }
    return -1;
}

int df_ui_viewport_merge_gizmos_json(DfUiApp *app, const std::string &target_asset, const std::string &list_json)
{
    if (!app) return 0;
    DfJVal root;
    if (!df_ui_json_parse(list_json, root)) return 0;
    const DfJVal *arr = (root.type == DfJType::Array) ? &root : root.get("gizmos");
    if (!arr || arr->type != DfJType::Array) return 0;
    if (app->vp_drag.active && app->vp_gizmo_asset == target_asset) return 0;

    std::string sel_kind, sel_id;
    if (app->vp_gizmo_asset == target_asset && app->vp_selected >= 0 &&
        (size_t)app->vp_selected < app->vp_gizmos.size()) {
        sel_kind = app->vp_gizmos[(size_t)app->vp_selected].kind;
        sel_id = app->vp_gizmos[(size_t)app->vp_selected].item_id;
    }

    static const char *const kKindKeys[] = {"gizmo_kind", "gizmoKind", "kind"};
    static const char *const kIdKeys[] = {"item_id", "itemId", "id"};
    static const char *const kTargetKeys[] = {"target_rel_path", "targetRelPath", "target"};

    std::vector<DfVpGizmo> merged;
    df_ui_viewport_default_gizmos(target_asset, merged);
    int authored = 0;
    for (const DfJVal &it : arr->arr) {
        if (it.type != DfJType::Object) continue;
        std::string kind = first_str(it, kKindKeys, 3);
        if (kind.empty()) continue;
        std::string id = first_str(it, kIdKeys, 3);
        if (id.empty()) id = (kind == "editor_bounds") ? "bounds" : kind;

        int idx = df_ui_viewport_find_gizmo(merged, kind, id);
        DfVpGizmo g = (idx >= 0) ? merged[(size_t)idx] : DfVpGizmo();
        g.kind = kind;
        g.item_id = id;
        g.target_rel_path = first_str(it, kTargetKeys, 3);
        if (!read_vec3(it.get("pos"), g.pos)) read_vec3(it.get("mins"), g.pos);
        if (!read_vec3(it.get("ext"), g.ext)) read_vec3(it.get("maxs"), g.ext);
        const DfJVal *rv = it.get("radius");
        if (rv && rv->type == DfJType::Number && rv->nval > 0.0) g.radius = (float)rv->nval;
        if (kind == "editor_bounds") {
            for (int k = 0; k < 3; k++) {
                if (g.pos[k] > g.ext[k]) std::swap(g.pos[k], g.ext[k]);
            }
        }
        if (kind == "wound_sphere" && g.radius <= 0.0f) g.radius = 8.0f;
        g.authored = true;
        if (idx >= 0) merged[(size_t)idx] = g;
        else merged.push_back(g);
        authored++;
    }

    app->vp_gizmos.swap(merged);
    app->vp_gizmo_asset = target_asset;
    app->vp_gizmos_ready = true;
    app->vp_selected = sel_kind.empty() ? -1 : df_ui_viewport_find_gizmo(app->vp_gizmos, sel_kind, sel_id);
    app->vp_hover_gizmo = -1;
    app->vp_hover_handle = DF_VP_HANDLE_NONE;
    app->vp_drag = DfVpDrag();
    return authored;
}

const char *df_ui_viewport_handle_name(int handle)
{
    switch (handle) {
    case DF_VP_HANDLE_AXIS_X: return "x";
    case DF_VP_HANDLE_AXIS_Y: return "y";
    case DF_VP_HANDLE_AXIS_Z: return "z";
    case DF_VP_HANDLE_RADIUS: return "radius";
    case DF_VP_HANDLE_BOUNDS_MIN: return "mins";
    case DF_VP_HANDLE_BOUNDS_MAX: return "maxs";
    case DF_VP_HANDLE_CENTER: return "center";
    default: return "none";
    }
}

std::string df_ui_viewport_gizmo_label(const DfVpGizmo &g, int handle)
{
    char buf[320];
    if (g.kind == "editor_bounds") {
        if (handle == DF_VP_HANDLE_BOUNDS_MIN) {
            snprintf(buf, sizeof(buf), "Bounds mins: (%.1f, %.1f, %.1f)", tidy(g.pos[0]), tidy(g.pos[1]), tidy(g.pos[2]));
        } else if (handle == DF_VP_HANDLE_BOUNDS_MAX) {
            snprintf(buf, sizeof(buf), "Bounds maxs: (%.1f, %.1f, %.1f)", tidy(g.ext[0]), tidy(g.ext[1]), tidy(g.ext[2]));
        } else {
            snprintf(buf, sizeof(buf), "Bounds: (%.1f, %.1f, %.1f) to (%.1f, %.1f, %.1f)",
                     tidy(g.pos[0]), tidy(g.pos[1]), tidy(g.pos[2]), tidy(g.ext[0]), tidy(g.ext[1]), tidy(g.ext[2]));
        }
        return buf;
    }
    if (g.kind == "wound_sphere") {
        snprintf(buf, sizeof(buf), "Wound sphere %s: (%.1f, %.1f, %.1f)  r %.1f", g.item_id.c_str(),
                 tidy(g.pos[0]), tidy(g.pos[1]), tidy(g.pos[2]), tidy(g.radius));
        return buf;
    }
    const char *kname = "Socket";
    if (g.kind == "weapon_sight") kname = "Sight";
    else if (g.kind == "room_anchor") kname = "Anchor";
    else if (g.kind != "socket") kname = "Gizmo";
    snprintf(buf, sizeof(buf), "%s %s: (%.1f, %.1f, %.1f)", kname, g.item_id.c_str(),
             tidy(g.pos[0]), tidy(g.pos[1]), tidy(g.pos[2]));
    return buf;
}

DfVpPick df_ui_viewport_pick_gizmo(const std::vector<DfVpGizmo> &gizmos, int selected,
                                   unsigned overlay_flags, int shade_mode,
                                   const df_viewport_camera_t &cam, int width, int height,
                                   float sx, float sy)
{
    DfVpPick best;
    if (width <= 0 || height <= 0) return best;
    const StageCam sc = resolve_stage_cam(cam);
    const Mat4 vp = stage_view_proj(sc, width, height);
    float best_score = 1.0e9f;

    auto consider = [&](int gi, int handle, float dist, float score) {
        if (score < best_score) {
            best_score = score;
            best.gizmo = gi;
            best.handle = handle;
            best.screen_dist = dist;
        }
    };

    for (size_t i = 0; i < gizmos.size(); i++) {
        const DfVpGizmo &g = gizmos[i];
        if (!df_ui_viewport_gizmo_visible(g, overlay_flags, shade_mode)) continue;
        const int gi = (int)i;
        const bool sel = (gi == selected);
        const float bias = sel ? -1.5f : 0.0f;

        if (!gizmo_is_point(g)) {
            for (int c = 0; c < 2; c++) {
                ClipVert cv = project_point(vp, v3_from(c == 0 ? g.pos : g.ext), width, height);
                if (!cv.valid) continue;
                float d = std::sqrt((sx - cv.sx) * (sx - cv.sx) + (sy - cv.sy) * (sy - cv.sy));
                if (d <= 9.0f) consider(gi, c == 0 ? DF_VP_HANDLE_BOUNDS_MIN : DF_VP_HANDLE_BOUNDS_MAX, d, d + bias);
            }
            continue;
        }

        ClipVert o = project_point(vp, v3_from(g.pos), width, height);
        if (!o.valid) continue;
        const float len = df_ui_viewport_handle_len(cam, height, g.pos, sel);
        for (int a = 0; a < 3; a++) {
            ClipVert tv = project_point(vp, v3_add(v3_from(g.pos), v3_mul(axis_unit(a), len)), width, height);
            if (!tv.valid) continue;
            float ax0 = o.sx + (tv.sx - o.sx) * 0.22f;
            float ay0 = o.sy + (tv.sy - o.sy) * 0.22f;
            float d = screen_dist_seg(sx, sy, ax0, ay0, tv.sx, tv.sy);
            if (d <= 7.0f) consider(gi, DF_VP_HANDLE_AXIS_X + a, d, d + bias);
        }
        float dc = std::sqrt((sx - o.sx) * (sx - o.sx) + (sy - o.sy) * (sy - o.sy));
        if (dc <= 6.5f) consider(gi, DF_VP_HANDLE_CENTER, dc, dc - 0.75f + bias);

        if (g.kind == "wound_sphere" && g.radius > 0.0f) {
            ClipVert hp = project_point(vp, radius_handle_point(sc, g), width, height);
            if (hp.valid) {
                float dh = std::sqrt((sx - hp.sx) * (sx - hp.sx) + (sy - hp.sy) * (sy - hp.sy));
                if (dh <= 8.0f) consider(gi, DF_VP_HANDLE_RADIUS, dh, dh - 0.5f + bias);
                float ring_r = std::sqrt((hp.sx - o.sx) * (hp.sx - o.sx) + (hp.sy - o.sy) * (hp.sy - o.sy));
                float dring = std::fabs(dc - ring_r);
                if (dring <= 5.0f) consider(gi, DF_VP_HANDLE_RADIUS, dring, dring + 0.5f + bias);
            }
        }
    }
    return best;
}

bool df_ui_viewport_begin_drag(DfVpDrag &drag, const std::vector<DfVpGizmo> &gizmos, const DfVpPick &pick,
                               const df_viewport_camera_t &cam, int width, int height, float sx, float sy)
{
    drag = DfVpDrag();
    if (pick.gizmo < 0 || (size_t)pick.gizmo >= gizmos.size() || pick.handle == DF_VP_HANDLE_NONE) return false;
    DfVpRay ray;
    if (!df_ui_viewport_unproject(cam, width, height, sx, sy, ray)) return false;

    const DfVpGizmo &g = gizmos[(size_t)pick.gizmo];
    for (int k = 0; k < 3; k++) {
        drag.start_pos[k] = g.pos[k];
        drag.start_ext[k] = g.ext[k];
    }
    drag.start_radius = g.radius;
    drag.gizmo = pick.gizmo;
    drag.handle = pick.handle;

    const StageCam sc = resolve_stage_cam(cam);
    Vec3 f, r, u;
    stage_basis(sc, f, r, u);

    switch (pick.handle) {
    case DF_VP_HANDLE_AXIS_X:
    case DF_VP_HANDLE_AXIS_Y:
    case DF_VP_HANDLE_AXIS_Z: {
        float t0 = 0.0f;
        if (!closest_axis_param(v3_from(g.pos), axis_unit(pick.handle - DF_VP_HANDLE_AXIS_X), ray, t0)) return false;
        drag.axis_t0 = t0;
        break;
    }
    case DF_VP_HANDLE_CENTER:
    case DF_VP_HANDLE_BOUNDS_MIN:
    case DF_VP_HANDLE_BOUNDS_MAX: {
        Vec3 anchor = v3_from(pick.handle == DF_VP_HANDLE_BOUNDS_MAX ? g.ext : g.pos);
        drag.plane_axis = dominant_axis(f);
        Vec3 hit;
        if (!ray_hit_axis_plane(ray, drag.plane_axis, v3_comp(anchor, drag.plane_axis), hit)) return false;
        v3_store(v3_sub(anchor, hit), drag.grab_offset);
        break;
    }
    case DF_VP_HANDLE_RADIUS: {
        Vec3 hit;
        Vec3 c = v3_from(g.pos);
        if (!ray_hit_plane(ray, c, f, hit)) return false;
        float d0 = std::sqrt(v3_dot(v3_sub(hit, c), v3_sub(hit, c)));
        drag.radius_offset = g.radius - d0;
        break;
    }
    default:
        return false;
    }
    drag.active = true;
    return true;
}

bool df_ui_viewport_drag_gizmo(DfVpDrag &drag, std::vector<DfVpGizmo> &gizmos,
                               const df_viewport_camera_t &cam, int width, int height, float sx, float sy)
{
    if (!drag.active || drag.gizmo < 0 || (size_t)drag.gizmo >= gizmos.size()) return false;
    DfVpRay ray;
    if (!df_ui_viewport_unproject(cam, width, height, sx, sy, ray)) return false;
    DfVpGizmo &g = gizmos[(size_t)drag.gizmo];
    const Vec3 start_pos = v3_from(drag.start_pos);

    switch (drag.handle) {
    case DF_VP_HANDLE_AXIS_X:
    case DF_VP_HANDLE_AXIS_Y:
    case DF_VP_HANDLE_AXIS_Z: {
        Vec3 a = axis_unit(drag.handle - DF_VP_HANDLE_AXIS_X);
        float t = 0.0f;
        if (!closest_axis_param(start_pos, a, ray, t)) return false;
        float delta = clampf(t - drag.axis_t0, -8192.0f, 8192.0f);
        v3_store(v3_add(start_pos, v3_mul(a, delta)), g.pos);
        break;
    }
    case DF_VP_HANDLE_CENTER:
    case DF_VP_HANDLE_BOUNDS_MIN:
    case DF_VP_HANDLE_BOUNDS_MAX: {
        const bool is_max = (drag.handle == DF_VP_HANDLE_BOUNDS_MAX);
        const float *start = is_max ? drag.start_ext : drag.start_pos;
        const int ax = drag.plane_axis;
        Vec3 hit;
        if (!ray_hit_axis_plane(ray, ax, start[ax], hit)) return false;
        float p[3];
        v3_store(v3_add(hit, v3_from(drag.grab_offset)), p);
        p[ax] = start[ax];
        for (int k = 0; k < 3; k++) {
            float lim = 8192.0f;
            p[k] = clampf(p[k], -lim, lim);
            if (drag.handle == DF_VP_HANDLE_BOUNDS_MIN) p[k] = std::min(p[k], g.ext[k] - 1.0f);
            if (is_max) p[k] = std::max(p[k], g.pos[k] + 1.0f);
        }
        float *dst = is_max ? g.ext : g.pos;
        for (int k = 0; k < 3; k++) dst[k] = p[k];
        break;
    }
    case DF_VP_HANDLE_RADIUS: {
        const StageCam sc = resolve_stage_cam(cam);
        Vec3 f, r, u;
        stage_basis(sc, f, r, u);
        Vec3 hit;
        if (!ray_hit_plane(ray, start_pos, f, hit)) return false;
        float d = std::sqrt(v3_dot(v3_sub(hit, start_pos), v3_sub(hit, start_pos)));
        g.radius = clampf(d + drag.radius_offset, 0.5f, 2048.0f);
        break;
    }
    default:
        return false;
    }
    drag.moved = true;
    return true;
}

void df_ui_viewport_cancel_drag(DfVpDrag &drag, std::vector<DfVpGizmo> &gizmos)
{
    if (drag.gizmo >= 0 && (size_t)drag.gizmo < gizmos.size()) {
        DfVpGizmo &g = gizmos[(size_t)drag.gizmo];
        for (int k = 0; k < 3; k++) {
            g.pos[k] = drag.start_pos[k];
            g.ext[k] = drag.start_ext[k];
        }
        g.radius = drag.start_radius;
    }
    drag.active = false;
    drag.moved = false;
}

float df_ui_viewport_frame_phase(int frame, int total_frames)
{
    if (total_frames <= 0) return 0.0f;
    int f = std::clamp(frame, 0, total_frames);
    return (float)f / (float)total_frames;
}

DfVpPose df_ui_viewport_pose_at(float phase, bool weapon, bool timeline_driven)
{
    const float tau = 6.2831853f;
    DfVpPose o;
    float p = clampf(phase, 0.0f, 1.0f);
    o.phase = p;
    float s = std::sin(tau * p);
    if (!timeline_driven) {
        /* Idle breathing bob identical to the pre-timeline preview */
        o.bob = s * 0.9f;
        return o;
    }
    o.bob = weapon ? s * 0.8f : s * 1.6f;
    o.arm_swing = weapon ? 0.0f : s * 5.0f;
    if (weapon) {
        float k = (p < 0.12f) ? (p / 0.12f) : std::exp(-(p - 0.12f) * 7.0f);
        o.recoil = k * 6.0f;
    }
    o.emissive_gain = 0.55f + 0.95f * (0.5f - 0.5f * std::cos(tau * p));
    return o;
}

void df_ui_viewport_set_frame(DfUiApp *app, int frame, int total_frames, const char *anim_path)
{
    if (!app) return;
    int total = std::clamp(total_frames, 0, 1000000);
    app->vp_total_frames = total;
    app->vp_frame = (total > 0) ? std::clamp(frame, 0, total) : 0;
    if (anim_path) {
        if (anim_path[0]) app->vp_anim_path = anim_path;
        else if (total <= 0) app->vp_anim_path.clear();
    } else if (total <= 0) {
        app->vp_anim_path.clear();
    }
}

/* -------------------------------------------------------------------------
 * Phase 7 Public API: 6-Face Push-Pull Extrusion, 3D Heightfield Terrain
 * Raycasting & Sculpting, 83u Walk Camera, and JSON Scene Synchronizers
 * ------------------------------------------------------------------------- */

const char *df_ui_viewport_face_name(int face)
{
    switch (face) {
    case DF_VP_FACE_POS_X: return "+x";
    case DF_VP_FACE_NEG_X: return "-x";
    case DF_VP_FACE_POS_Y: return "+y";
    case DF_VP_FACE_NEG_Y: return "-y";
    case DF_VP_FACE_POS_Z: return "+z";
    case DF_VP_FACE_NEG_Z: return "-z";
    default: return "none";
    }
}

int df_ui_viewport_face_from_name(const char *name)
{
    if (!name || !name[0]) return DF_VP_FACE_NONE;
    if (_stricmp(name, "+x") == 0 || _stricmp(name, "pos_x") == 0 || _stricmp(name, "east") == 0) return DF_VP_FACE_POS_X;
    if (_stricmp(name, "-x") == 0 || _stricmp(name, "neg_x") == 0 || _stricmp(name, "west") == 0) return DF_VP_FACE_NEG_X;
    if (_stricmp(name, "+y") == 0 || _stricmp(name, "pos_y") == 0 || _stricmp(name, "north") == 0) return DF_VP_FACE_POS_Y;
    if (_stricmp(name, "-y") == 0 || _stricmp(name, "neg_y") == 0 || _stricmp(name, "south") == 0) return DF_VP_FACE_NEG_Y;
    if (_stricmp(name, "+z") == 0 || _stricmp(name, "pos_z") == 0 || _stricmp(name, "top") == 0) return DF_VP_FACE_POS_Z;
    if (_stricmp(name, "-z") == 0 || _stricmp(name, "neg_z") == 0 || _stricmp(name, "bottom") == 0) return DF_VP_FACE_NEG_Z;
    return DF_VP_FACE_NONE;
}

void df_ui_viewport_brush_face_center(const float mins[3], const float maxs[3], int face,
                                      float out_center[3], float out_normal[3])
{
    out_center[0] = (mins[0] + maxs[0]) * 0.5f;
    out_center[1] = (mins[1] + maxs[1]) * 0.5f;
    out_center[2] = (mins[2] + maxs[2]) * 0.5f;
    out_normal[0] = out_normal[1] = out_normal[2] = 0.0f;
    switch (face) {
    case DF_VP_FACE_POS_X: out_center[0] = maxs[0]; out_normal[0] =  1.0f; break;
    case DF_VP_FACE_NEG_X: out_center[0] = mins[0]; out_normal[0] = -1.0f; break;
    case DF_VP_FACE_POS_Y: out_center[1] = maxs[1]; out_normal[1] =  1.0f; break;
    case DF_VP_FACE_NEG_Y: out_center[1] = mins[1]; out_normal[1] = -1.0f; break;
    case DF_VP_FACE_POS_Z: out_center[2] = maxs[2]; out_normal[2] =  1.0f; break;
    case DF_VP_FACE_NEG_Z: out_center[2] = mins[2]; out_normal[2] = -1.0f; break;
    default: out_normal[2] = 1.0f; break;
    }
}

void df_ui_viewport_recompute_terrain_slopes(DfVpTerrainPatch &tp)
{
    tp.cells_x = std::clamp(tp.cells_x, 2, 256);
    tp.cells_y = std::clamp(tp.cells_y, 2, 256);
    if (tp.size[0] < 16.0f) tp.size[0] = 1024.0f;
    if (tp.size[1] < 16.0f) tp.size[1] = 1024.0f;
    const size_t vcount = (size_t)(tp.cells_x + 1) * (size_t)(tp.cells_y + 1);
    if (tp.heights.size() < vcount) tp.heights.resize(vcount, 0.0f);
    if (tp.splats.size() < vcount * 4u) {
        size_t old_v = tp.splats.size() / 4u;
        tp.splats.resize(vcount * 4u, 0.0f);
        for (size_t i = old_v; i < vcount; i++) tp.splats[i * 4u] = 1.0f;
    }
    tp.steep_cells.assign((size_t)(tp.cells_x * tp.cells_y), 0u);

    const int vx = tp.cells_x + 1;
    const float dx = tp.size[0] / (float)tp.cells_x;
    const float dy = tp.size[1] / (float)tp.cells_y;
    const float cos_46 = std::cos(46.0f * (3.1415926535f / 180.0f));

    for (int cy = 0; cy < tp.cells_y; cy++) {
        for (int cx = 0; cx < tp.cells_x; cx++) {
            float z00 = tp.heights[(size_t)(cy * vx + cx)];
            float z10 = tp.heights[(size_t)(cy * vx + cx + 1)];
            float z11 = tp.heights[(size_t)((cy + 1) * vx + cx + 1)];
            float z01 = tp.heights[(size_t)((cy + 1) * vx + cx)];
            Vec3 p00 = {0.0f, 0.0f, z00}, p10 = {dx, 0.0f, z10};
            Vec3 p11 = {dx, dy, z11},     p01 = {0.0f, dy, z01};
            Vec3 n0 = v3_norm(v3_cross(v3_sub(p10, p00), v3_sub(p11, p00)));
            Vec3 n1 = v3_norm(v3_cross(v3_sub(p11, p00), v3_sub(p01, p00)));
            if (n0.z < cos_46 || n1.z < cos_46) {
                tp.steep_cells[(size_t)(cy * tp.cells_x + cx)] = 1u;
            }
        }
    }
}

float df_ui_viewport_terrain_height_at(const DfVpTerrainPatch &tp, float wx, float wy, bool *out_inside)
{
    if (tp.cells_x < 1 || tp.cells_y < 1 || tp.size[0] <= 1e-3f || tp.size[1] <= 1e-3f) {
        if (out_inside) *out_inside = false;
        return tp.origin[2];
    }
    const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
    if (tp.heights.size() < (size_t)(vx * vy)) {
        if (out_inside) *out_inside = false;
        return tp.origin[2];
    }
    float u = (wx - tp.origin[0]) / tp.size[0];
    float v = (wy - tp.origin[1]) / tp.size[1];
    bool inside = (u >= 0.0f && u <= 1.0f && v >= 0.0f && v <= 1.0f);
    if (out_inside) *out_inside = inside;
    u = clampf(u, 0.0f, 1.0f) * (float)tp.cells_x;
    v = clampf(v, 0.0f, 1.0f) * (float)tp.cells_y;

    int cx = std::min((int)std::floor(u), tp.cells_x - 1);
    int cy = std::min((int)std::floor(v), tp.cells_y - 1);
    float fx = u - (float)cx;
    float fy = v - (float)cy;

    float z00 = tp.heights[(size_t)(cy * vx + cx)];
    float z10 = tp.heights[(size_t)(cy * vx + cx + 1)];
    float z11 = tp.heights[(size_t)((cy + 1) * vx + cx + 1)];
    float z01 = tp.heights[(size_t)((cy + 1) * vx + cx)];

    /* Exact match to diagonal triangulation (v00, v10, v11) + (v00, v11, v01) */
    float h = 0.0f;
    if (fy <= fx) {
        h = z00 + (z10 - z00) * fx + (z11 - z10) * fy;
    } else {
        h = z00 + (z01 - z00) * fy + (z11 - z01) * fx;
    }
    return tp.origin[2] + h;
}

namespace {

static bool ray_triangle_mt(Vec3 orig, Vec3 dir, Vec3 v0, Vec3 v1, Vec3 v2, float &out_t, Vec3 &out_n)
{
    Vec3 e1 = v3_sub(v1, v0);
    Vec3 e2 = v3_sub(v2, v0);
    Vec3 pvec = v3_cross(dir, e2);
    float det = v3_dot(e1, pvec);
    if (std::fabs(det) < 1e-7f) return false;
    float inv_det = 1.0f / det;
    Vec3 tvec = v3_sub(orig, v0);
    float u = v3_dot(tvec, pvec) * inv_det;
    if (u < -1e-5f || u > 1.00001f) return false;
    Vec3 qvec = v3_cross(tvec, e1);
    float v = v3_dot(dir, qvec) * inv_det;
    if (v < -1e-5f || u + v > 1.00001f) return false;
    float t = v3_dot(e2, qvec) * inv_det;
    if (!(t > 0.05f) || !std::isfinite(t)) return false;
    out_t = t;
    out_n = v3_norm(v3_cross(e1, e2));
    if (out_n.z < 0.0f) out_n = v3_mul(out_n, -1.0f);
    return true;
}

static bool ray_aabb_slab(Vec3 orig, Vec3 dir, Vec3 mn, Vec3 mx, float &out_tmin, int &out_hit_face)
{
    float tmin = 0.0f, tmax = 1.0e9f;
    int face = DF_VP_FACE_NONE;
    for (int a = 0; a < 3; a++) {
        float o = v3_comp(orig, a), d = v3_comp(dir, a);
        float lo = v3_comp(mn, a), hi = v3_comp(mx, a);
        if (std::fabs(d) < 1e-6f) {
            if (o < lo || o > hi) return false;
        } else {
            float inv = 1.0f / d;
            float t1 = (lo - o) * inv;
            float t2 = (hi - o) * inv;
            int f_enter = (d > 0.0f) ? (a * 2 + 1) : (a * 2); /* entering -axis if d>0, +axis if d<0 */
            if (t1 > t2) std::swap(t1, t2);
            if (t1 > tmin) { tmin = t1; face = f_enter; }
            tmax = std::min(tmax, t2);
            if (tmin > tmax) return false;
        }
    }
    if (tmax < 0.05f) return false;
    out_tmin = (tmin > 0.05f) ? tmin : tmax;
    out_hit_face = face;
    return true;
}

static float hash_noise_2d(int ix, int iy, uint32_t seed)
{
    uint32_t h = (uint32_t)ix * 374761393u + (uint32_t)iy * 668265263u + seed * 2246822519u;
    h = (h ^ (h >> 13)) * 1274126177u;
    h ^= (h >> 16);
    return (float)(h & 0xFFFFu) * (2.0f / 65535.0f) - 1.0f;
}

static float value_noise_2d(float x, float y, uint32_t seed)
{
    int ix = (int)std::floor(x), iy = (int)std::floor(y);
    float fx = smooth01(x - (float)ix), fy = smooth01(y - (float)iy);
    float n00 = hash_noise_2d(ix, iy, seed);
    float n10 = hash_noise_2d(ix + 1, iy, seed);
    float n01 = hash_noise_2d(ix, iy + 1, seed);
    float n11 = hash_noise_2d(ix + 1, iy + 1, seed);
    return lerpf(lerpf(n00, n10, fx), lerpf(n01, n11, fx), fy);
}

static float ridged_fbm_2d(float x, float y, uint32_t seed)
{
    float sum = 0.0f, amp = 0.55f, freq = 1.0f;
    for (int o = 0; o < 4; o++) {
        float r = 1.0f - std::fabs(value_noise_2d(x * freq, y * freq, seed + (uint32_t)o * 97u));
        sum += (r * r) * amp;
        freq *= 2.05f;
        amp *= 0.5f;
    }
    return sum;
}

} /* namespace */

bool df_ui_viewport_raycast_terrain(const DfUiApp *app, const DfVpRay &ray, DfVpTerrainHit &out_hit)
{
    out_hit = DfVpTerrainHit();
    if (!app) return false;
    Vec3 ro = v3_from(ray.origin), rd = v3_norm(v3_from(ray.dir));

    for (size_t ti = 0; ti < app->vp_world.terrains.size(); ti++) {
        const DfVpTerrainPatch &tp = app->vp_world.terrains[ti];
        if (tp.cells_x < 1 || tp.cells_y < 1) continue;
        const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
        if (tp.heights.size() < (size_t)(vx * vy)) continue;

        float min_h = 1.0e9f, max_h = -1.0e9f;
        for (size_t i = 0; i < (size_t)(vx * vy); i++) {
            min_h = std::min(min_h, tp.heights[i]);
            max_h = std::max(max_h, tp.heights[i]);
        }
        Vec3 bmn = {tp.origin[0], tp.origin[1], tp.origin[2] + min_h - 8.0f};
        Vec3 bmx = {tp.origin[0] + tp.size[0], tp.origin[1] + tp.size[1], tp.origin[2] + max_h + 8.0f};
        float box_t = 0.0f;
        int box_face = -1;
        if (!ray_aabb_slab(ro, rd, bmn, bmx, box_t, box_face) || box_t > out_hit.ray_t) continue;

        const float dx = tp.size[0] / (float)tp.cells_x;
        const float dy = tp.size[1] / (float)tp.cells_y;
        for (int cy = 0; cy < tp.cells_y; cy++) {
            float y0 = tp.origin[1] + (float)cy * dy;
            float y1 = y0 + dy;
            for (int cx = 0; cx < tp.cells_x; cx++) {
                float x0 = tp.origin[0] + (float)cx * dx;
                float x1 = x0 + dx;
                Vec3 p00 = {x0, y0, tp.origin[2] + tp.heights[(size_t)(cy * vx + cx)]};
                Vec3 p10 = {x1, y0, tp.origin[2] + tp.heights[(size_t)(cy * vx + cx + 1)]};
                Vec3 p11 = {x1, y1, tp.origin[2] + tp.heights[(size_t)((cy + 1) * vx + cx + 1)]};
                Vec3 p01 = {x0, y1, tp.origin[2] + tp.heights[(size_t)((cy + 1) * vx + cx)]};

                float hit_t = 0.0f;
                Vec3 hit_n = {0, 0, 1};
                if (ray_triangle_mt(ro, rd, p00, p10, p11, hit_t, hit_n) && hit_t < out_hit.ray_t) {
                    out_hit.hit = true;
                    out_hit.terrain_index = (int)ti;
                    out_hit.terrain_id = tp.id;
                    out_hit.ray_t = hit_t;
                    v3_store(v3_add(ro, v3_mul(rd, hit_t)), out_hit.pos);
                    v3_store(hit_n, out_hit.normal);
                    out_hit.cell_x = cx;
                    out_hit.cell_y = cy;
                    out_hit.slope_deg = std::acos(clampf(hit_n.z, -1.0f, 1.0f)) * (180.0f / 3.1415926535f);
                }
                if (ray_triangle_mt(ro, rd, p00, p11, p01, hit_t, hit_n) && hit_t < out_hit.ray_t) {
                    out_hit.hit = true;
                    out_hit.terrain_index = (int)ti;
                    out_hit.terrain_id = tp.id;
                    out_hit.ray_t = hit_t;
                    v3_store(v3_add(ro, v3_mul(rd, hit_t)), out_hit.pos);
                    v3_store(hit_n, out_hit.normal);
                    out_hit.cell_x = cx;
                    out_hit.cell_y = cy;
                    out_hit.slope_deg = std::acos(clampf(hit_n.z, -1.0f, 1.0f)) * (180.0f / 3.1415926535f);
                }
            }
        }
    }
    return out_hit.hit;
}

bool df_ui_viewport_apply_terrain_stroke(DfUiApp *app, const df_worldedit_brush_req_t &stroke)
{
    if (!app || app->vp_world.terrains.empty()) return false;
    DfVpTerrainPatch *tp = &app->vp_world.terrains[0];
    if (stroke.terrain_id && stroke.terrain_id[0]) {
        for (DfVpTerrainPatch &cand : app->vp_world.terrains) {
            if (cand.id == stroke.terrain_id) { tp = &cand; break; }
        }
    }
    df_ui_viewport_recompute_terrain_slopes(*tp);

    const std::string op = (stroke.op && stroke.op[0]) ? stroke.op : "raise";
    const float radius = std::max(8.0f, stroke.radius);
    const float strength = stroke.strength;
    const int vx = tp->cells_x + 1, vy = tp->cells_y + 1;
    const float dx = tp->size[0] / (float)tp->cells_x;
    const float dy = tp->size[1] / (float)tp->cells_y;
    const std::vector<float> orig_h = tp->heights;

    /* Precompute ramp_grade endpoints clamped to <= 42 deg walkable incline */
    float ax = stroke.center_xy[0], ay = stroke.center_xy[1];
    float bx = stroke.end_xy[0],    by = stroke.end_xy[1];
    float ab_dx = bx - ax, ab_dy = by - ay;
    float ab_len = std::sqrt(ab_dx * ab_dx + ab_dy * ab_dy);
    float za = df_ui_viewport_terrain_height_at(*tp, ax, ay) - tp->origin[2];
    float zb = df_ui_viewport_terrain_height_at(*tp, bx, by) - tp->origin[2];
    if (op == "ramp_grade" && ab_len > 1.0f) {
        float max_dz = ab_len * std::tan(42.0f * (3.1415926535f / 180.0f));
        if (std::fabs(zb - za) > max_dz) {
            zb = za + ((zb >= za) ? max_dz : -max_dz);
        }
    }

    bool modified = false;
    for (int iy = 0; iy < vy; iy++) {
        float wy = tp->origin[1] + (float)iy * dy;
        for (int ix = 0; ix < vx; ix++) {
            float wx = tp->origin[0] + (float)ix * dx;
            size_t idx = (size_t)(iy * vx + ix);

            if (op == "ramp_grade" && ab_len > 1.0f) {
                float px = wx - ax, py = wy - ay;
                float proj = clampf((px * ab_dx + py * ab_dy) / (ab_len * ab_len), 0.0f, 1.0f);
                float qx = ax + ab_dx * proj, qy = ay + ab_dy * proj;
                float lat = std::sqrt((wx - qx) * (wx - qx) + (wy - qy) * (wy - qy));
                if (lat >= radius) continue;
                float w = 0.5f * (1.0f + std::cos(3.1415926535f * (lat / radius)));
                float blend = clampf(strength > 0.0f ? (strength <= 1.0f ? strength : 1.0f) : 1.0f, 0.1f, 1.0f) * w;
                float goal_z = lerpf(za, zb, proj);
                tp->heights[idx] = lerpf(orig_h[idx], goal_z, blend);
                modified = true;
                continue;
            }

            float dist = std::sqrt((wx - ax) * (wx - ax) + (wy - ay) * (wy - ay));
            if (dist >= radius) continue;
            /* Smooth C1 cosine radial falloff */
            float w = 0.5f * (1.0f + std::cos(3.1415926535f * (dist / radius)));

            if (op == "raise") {
                tp->heights[idx] = orig_h[idx] + strength * w;
                modified = true;
            } else if (op == "lower") {
                tp->heights[idx] = orig_h[idx] - std::fabs(strength) * w;
                modified = true;
            } else if (op == "flatten") {
                float k = clampf(std::fabs(strength) <= 1.0f ? std::fabs(strength) : 0.65f, 0.05f, 1.0f) * w;
                tp->heights[idx] = lerpf(orig_h[idx], stroke.target_z - tp->origin[2], k);
                modified = true;
            } else if (op == "smooth") {
                float sum = 0.0f;
                int cnt = 0;
                for (int oy = -1; oy <= 1; oy++) {
                    int ny = iy + oy;
                    if (ny < 0 || ny >= vy) continue;
                    for (int ox = -1; ox <= 1; ox++) {
                        int nx = ix + ox;
                        if (nx < 0 || nx >= vx) continue;
                        sum += orig_h[(size_t)(ny * vx + nx)];
                        cnt++;
                    }
                }
                if (cnt > 0) {
                    float k = clampf(std::fabs(strength) <= 1.0f ? std::fabs(strength) : 0.65f, 0.05f, 1.0f) * w;
                    tp->heights[idx] = lerpf(orig_h[idx], sum / (float)cnt, k);
                    modified = true;
                }
            } else if (op == "noise_crags") {
                float n = ridged_fbm_2d(wx * 0.0045f, wy * 0.0045f, stroke.seed ? stroke.seed : 1337u);
                tp->heights[idx] = orig_h[idx] + (n - 0.35f) * strength * w;
                modified = true;
            } else if (op == "paint_layer") {
                int layer = std::clamp(stroke.paint_layer, 0, 3);
                float k = clampf(std::fabs(strength) <= 1.0f ? std::fabs(strength) : 0.75f, 0.05f, 1.0f) * w;
                float *sp = &tp->splats[idx * 4u];
                for (int c = 0; c < 4; c++) {
                    sp[c] = lerpf(sp[c], (c == layer) ? 1.0f : 0.0f, k);
                }
                float ssum = sp[0] + sp[1] + sp[2] + sp[3];
                if (ssum > 1e-5f) {
                    for (int c = 0; c < 4; c++) sp[c] /= ssum;
                }
                modified = true;
            }
        }
    }

    if (modified) {
        df_ui_viewport_recompute_terrain_slopes(*tp);
        df_ui_viewport_rebuild_world_nav(app);
    }
    return modified;
}

void df_ui_viewport_rebuild_world_nav(DfUiApp *app)
{
    if (!app) return;
    DfVpWorldScene &ws = app->vp_world;
    ws.nav_polys.clear();

    float hull_r = 24.0f;
    if (ws.nav_hull == "monster96") hull_r = 48.0f;
    else if (ws.nav_hull == "monster128") hull_r = 64.0f;
    else if (ws.nav_hull == "botplayer") hull_r = 20.0f;

    auto excluded = [&](float x, float y, float z) -> bool {
        for (const DfVpVolume &v : ws.volumes) {
            if (v.kind != "nav_exclude" || v.hidden) continue;
            if (x >= v.mins[0] - hull_r && x <= v.maxs[0] + hull_r &&
                y >= v.mins[1] - hull_r && y <= v.maxs[1] + hull_r &&
                z >= v.mins[2] - 16.0f && z <= v.maxs[2] + 32.0f) {
                return true;
            }
        }
        return false;
    };

    auto push_nav_quad = [&](Vec3 a, Vec3 b, Vec3 c, Vec3 d) {
        float cx = (a.x + b.x + c.x + d.x) * 0.25f;
        float cy = (a.y + b.y + c.y + d.y) * 0.25f;
        float cz = (a.z + b.z + c.z + d.z) * 0.25f;
        if (excluded(cx, cy, cz)) return;
        DfVpNavPoly p;
        p.xyz = {a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z, d.x, d.y, d.z};
        ws.nav_polys.push_back(std::move(p));
    };

    /* 1. Walkable architectural brush surfaces eroded by hull_r */
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.hidden || b.shape == "subtract" || b.shape == "doorway_512x256" || b.shape == "doorway") continue;
        if (b.shape == "hollow_room") {
            float inset = b.wall_thickness + hull_r;
            float x0 = b.mins[0] + inset, x1 = b.maxs[0] - inset;
            float y0 = b.mins[1] + inset, y1 = b.maxs[1] - inset;
            if (x1 - x0 > 32.0f && y1 - y0 > 32.0f && (b.maxs[2] - b.mins[2]) >= DF_DOOM_PLAYER_HEIGHT) {
                int nx = std::clamp((int)((x1 - x0) / 256.0f), 1, 8);
                int ny = std::clamp((int)((y1 - y0) / 256.0f), 1, 8);
                for (int iy = 0; iy < ny; iy++) {
                    float py0 = lerpf(y0, y1, (float)iy / (float)ny);
                    float py1 = lerpf(y0, y1, (float)(iy + 1) / (float)ny);
                    for (int ix = 0; ix < nx; ix++) {
                        float px0 = lerpf(x0, x1, (float)ix / (float)nx);
                        float px1 = lerpf(x0, x1, (float)(ix + 1) / (float)nx);
                        push_nav_quad({px0, py0, b.mins[2]}, {px1, py0, b.mins[2]},
                                      {px1, py1, b.mins[2]}, {px0, py1, b.mins[2]});
                    }
                }
            }
        } else if (b.shape == "stairs" || b.shape == "ramp") {
            float x0 = b.mins[0] + hull_r * 0.35f, x1 = b.maxs[0] - hull_r * 0.35f;
            float y0 = b.mins[1] + hull_r * 0.35f, y1 = b.maxs[1] - hull_r * 0.35f;
            if (x1 - x0 > 16.0f && y1 - y0 > 16.0f) {
                if (b.dir == "-x") {
                    push_nav_quad({x0, y0, b.maxs[2]}, {x1, y0, b.mins[2]}, {x1, y1, b.mins[2]}, {x0, y1, b.maxs[2]});
                } else if (b.dir == "+y") {
                    push_nav_quad({x0, y0, b.mins[2]}, {x1, y0, b.mins[2]}, {x1, y1, b.maxs[2]}, {x0, y1, b.maxs[2]});
                } else if (b.dir == "-y") {
                    push_nav_quad({x0, y0, b.maxs[2]}, {x1, y0, b.maxs[2]}, {x1, y1, b.mins[2]}, {x0, y1, b.mins[2]});
                } else {
                    push_nav_quad({x0, y0, b.mins[2]}, {x1, y0, b.maxs[2]}, {x1, y1, b.maxs[2]}, {x0, y1, b.mins[2]});
                }
            }
        } else if ((b.maxs[0] - b.mins[0]) > hull_r * 2.0f + 16.0f &&
                   (b.maxs[1] - b.mins[1]) > hull_r * 2.0f + 16.0f &&
                   b.maxs[2] <= 240.0f) {
            float x0 = b.mins[0] + hull_r * 0.5f, x1 = b.maxs[0] - hull_r * 0.5f;
            float y0 = b.mins[1] + hull_r * 0.5f, y1 = b.maxs[1] - hull_r * 0.5f;
            push_nav_quad({x0, y0, b.maxs[2]}, {x1, y0, b.maxs[2]},
                          {x1, y1, b.maxs[2]}, {x0, y1, b.maxs[2]});
        }
    }

    /* 2. Walkable heightfield terrain cells (slope <= 46 deg) */
    for (const DfVpTerrainPatch &tp : ws.terrains) {
        if (tp.cells_x < 1 || tp.cells_y < 1) continue;
        const int vx = tp.cells_x + 1;
        if (tp.heights.size() < (size_t)(vx * (tp.cells_y + 1))) continue;
        const float dx = tp.size[0] / (float)tp.cells_x;
        const float dy = tp.size[1] / (float)tp.cells_y;
        const int step = (tp.cells_x >= 32) ? 2 : 1;
        for (int cy = 0; cy < tp.cells_y; cy += step) {
            for (int cx = 0; cx < tp.cells_x; cx += step) {
                int cx1 = std::min(tp.cells_x, cx + step);
                int cy1 = std::min(tp.cells_y, cy + step);
                bool any_steep = false;
                for (int sy = cy; sy < cy1 && !any_steep; sy++) {
                    for (int sx = cx; sx < cx1; sx++) {
                        if ((size_t)(sy * tp.cells_x + sx) < tp.steep_cells.size() &&
                            tp.steep_cells[(size_t)(sy * tp.cells_x + sx)] != 0) {
                            any_steep = true;
                            break;
                        }
                    }
                }
                if (any_steep) continue;
                float x0 = tp.origin[0] + (float)cx * dx,  x1 = tp.origin[0] + (float)cx1 * dx;
                float y0 = tp.origin[1] + (float)cy * dy,  y1 = tp.origin[1] + (float)cy1 * dy;
                if (x0 < tp.origin[0] + hull_r || x1 > tp.origin[0] + tp.size[0] - hull_r ||
                    y0 < tp.origin[1] + hull_r || y1 > tp.origin[1] + tp.size[1] - hull_r) {
                    continue;
                }
                Vec3 p00 = {x0, y0, tp.origin[2] + tp.heights[(size_t)(cy * vx + cx)]};
                Vec3 p10 = {x1, y0, tp.origin[2] + tp.heights[(size_t)(cy * vx + cx1)]};
                Vec3 p11 = {x1, y1, tp.origin[2] + tp.heights[(size_t)(cy1 * vx + cx1)]};
                Vec3 p01 = {x0, y1, tp.origin[2] + tp.heights[(size_t)(cy1 * vx + cx)]};
                push_nav_quad(p00, p10, p11, p01);
            }
        }
    }
}

void df_ui_viewport_build_fallback_world(DfUiApp *app, const std::string &template_or_room)
{
    if (!app) return;
    DfVpWorldScene &ws = app->vp_world;
    ws.brushes.clear();
    ws.terrains.clear();
    ws.volumes.clear();
    ws.scale_refs.clear();
    ws.nav_polys.clear();
    ws.traversal_arcs.clear();

    std::string tpl = template_or_room;
    for (char &c : tpl) c = (char)std::tolower((unsigned char)c);
    const bool empty_tpl = (tpl.find("empty") != std::string::npos);
    const bool canyon_tpl = (tpl.find("canyon") != std::string::npos || tpl.find("outdoor") != std::string::npos);

    if (empty_tpl) {
        DfVpWorldBrush floor_b;
        floor_b.id = "b_floor";
        floor_b.shape = "box";
        floor_b.material = "textures/uac/floor_grid";
        floor_b.mins[0] = -512.0f; floor_b.mins[1] = -512.0f; floor_b.mins[2] = -32.0f;
        floor_b.maxs[0] =  512.0f; floor_b.maxs[1] =  512.0f; floor_b.maxs[2] =   0.0f;
        ws.brushes.push_back(floor_b);
        ws.selected_id = "b_floor";
    } else {
        /* 1. Main UAC arena hollow_room + elevated mezzanine + walkable 10-step staircase + ramp + 512x256 doorways */
        DfVpWorldBrush room;
        room.id = "b_room";
        room.shape = "hollow_room";
        room.material = "textures/uac/facility_wall";
        room.wall_thickness = 32.0f;
        room.mins[0] = -768.0f; room.mins[1] = -768.0f; room.mins[2] = 0.0f;
        room.maxs[0] =  768.0f; room.maxs[1] =  768.0f; room.maxs[2] = 384.0f;
        if (!canyon_tpl) ws.brushes.push_back(room);

        DfVpWorldBrush mezz;
        mezz.id = "b_mezzanine";
        mezz.shape = "box";
        mezz.material = "textures/uac/catwalk_deck";
        mezz.mins[0] = 192.0f; mezz.mins[1] = -448.0f; mezz.mins[2] = 0.0f;
        mezz.maxs[0] = 736.0f; mezz.maxs[1] =  448.0f; mezz.maxs[2] = 160.0f;
        ws.brushes.push_back(mezz);

        DfVpWorldBrush stairs;
        stairs.id = "b_stairs";
        stairs.shape = "stairs";
        stairs.dir = "+x";
        stairs.step_count = 10; /* 160u / 10 = 16.0u <= 18.0u DOOM walkable step height */
        stairs.material = "textures/uac/stair_tread";
        stairs.mins[0] = -64.0f; stairs.mins[1] = 160.0f; stairs.mins[2] = 0.0f;
        stairs.maxs[0] = 192.0f; stairs.maxs[1] = 384.0f; stairs.maxs[2] = 160.0f;
        ws.brushes.push_back(stairs);

        DfVpWorldBrush ramp;
        ramp.id = "b_ramp";
        ramp.shape = "ramp";
        ramp.dir = "+x";
        ramp.material = "textures/uac/ramp_plate";
        ramp.mins[0] = -128.0f; ramp.mins[1] = -384.0f; ramp.mins[2] = 0.0f;
        ramp.maxs[0] =  192.0f; ramp.maxs[1] = -192.0f; ramp.maxs[2] = 160.0f;
        ws.brushes.push_back(ramp);

        DfVpWorldBrush door_n;
        door_n.id = "b_door_north";
        door_n.shape = "doorway_512x256";
        door_n.mins[0] = -256.0f; door_n.mins[1] = 728.0f; door_n.mins[2] = 0.0f;
        door_n.maxs[0] =  256.0f; door_n.maxs[1] = 776.0f; door_n.maxs[2] = 256.0f;
        ws.brushes.push_back(door_n);

        DfVpWorldBrush door_s = door_n;
        door_s.id = "b_door_south";
        door_s.mins[1] = -776.0f; door_s.maxs[1] = -728.0f;
        ws.brushes.push_back(door_s);

        if (ws.selected_id.empty()) ws.selected_id = "b_mezzanine";

        /* 2. Sculpted 24x24 Hell-canyon heightfield terrain patch with 4-layer splat blending & steep cliff */
        DfVpTerrainPatch tp;
        tp.id = "t1";
        tp.origin[0] = canyon_tpl ? -1024.0f : -736.0f;
        tp.origin[1] = canyon_tpl ? -1024.0f : -736.0f;
        tp.origin[2] = 0.0f;
        tp.size[0] = canyon_tpl ? 2048.0f : 544.0f;
        tp.size[1] = canyon_tpl ? 2048.0f : 1472.0f;
        tp.cells_x = 24;
        tp.cells_y = 24;
        const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
        tp.heights.resize((size_t)(vx * vy), 0.0f);
        tp.splats.resize((size_t)(vx * vy * 4), 0.0f);
        for (int iy = 0; iy < vy; iy++) {
            float ny = (float)iy / (float)tp.cells_y * 2.0f - 1.0f;
            for (int ix = 0; ix < vx; ix++) {
                float nx = (float)ix / (float)tp.cells_x * 2.0f - 1.0f;
                size_t idx = (size_t)(iy * vx + ix);
                float ridge = std::sin(nx * 2.6f) * std::cos(ny * 2.1f) * 44.0f;
                float cliff = (nx < -0.45f) ? (-0.45f - nx) * 240.0f : 0.0f;
                float trench = std::exp(-((ny + 0.35f) * (ny + 0.35f)) * 9.0f) * -36.0f;
                float h = ridge + cliff + trench;
                tp.heights[idx] = h;

                float w_lava = clampf((-14.0f - h) / 24.0f, 0.0f, 1.0f);
                float w_rock = clampf((h - 20.0f) / 70.0f, 0.0f, 1.0f) * (1.0f - w_lava);
                float w_metal = clampf((nx - 0.55f) * 2.5f, 0.0f, 1.0f) * (1.0f - w_lava - w_rock);
                float w_ash = std::max(0.0f, 1.0f - w_lava - w_rock - w_metal);
                tp.splats[idx * 4u + 0u] = w_rock;
                tp.splats[idx * 4u + 1u] = w_ash;
                tp.splats[idx * 4u + 2u] = w_metal;
                tp.splats[idx * 4u + 3u] = w_lava;
            }
        }
        df_ui_viewport_recompute_terrain_slopes(tp);
        ws.terrains.push_back(std::move(tp));

        /* 3. Translucent Functional Volumes (0x18 shoot-through railing, amber stair player-clip, 3D flight zone) */
        DfVpVolume grate;
        grate.id = "v_grate_0x18";
        grate.kind = "collision_shoot_through";
        grate.mask = "0x18";
        grate.mins[0] = 192.0f; grate.mins[1] = -180.0f; grate.mins[2] = 160.0f;
        grate.maxs[0] = 208.0f; grate.maxs[1] =  148.0f; grate.maxs[2] = 216.0f;
        ws.volumes.push_back(grate);

        DfVpVolume pclip;
        pclip.id = "v_stair_clip";
        pclip.kind = "collision_player_clip";
        pclip.mins[0] = -64.0f; pclip.mins[1] = 160.0f; pclip.mins[2] = 0.0f;
        pclip.maxs[0] = 192.0f; pclip.maxs[1] = 384.0f; pclip.maxs[2] = 164.0f;
        ws.volumes.push_back(pclip);

        DfVpVolume flight;
        flight.id = "v_flight_zone";
        flight.kind = "traversal_flight";
        flight.mins[0] = -320.0f; flight.mins[1] = -320.0f; flight.mins[2] = 192.0f;
        flight.maxs[0] =  320.0f; flight.maxs[1] =  320.0f; flight.maxs[2] = 336.0f;
        ws.volumes.push_back(flight);

        /* 4. Parabolic Climb / Jump Traversal Arcs */
        DfVpTraversalArc jump_arc;
        jump_arc.kind = "jump";
        jump_arc.start[0] = 48.0f;  jump_arc.start[1] = 0.0f; jump_arc.start[2] = 0.0f;
        jump_arc.end[0]   = 232.0f; jump_arc.end[1]   = 0.0f; jump_arc.end[2]   = 160.0f;
        jump_arc.apex_z = 236.0f;
        jump_arc.bidirectional = true;
        ws.traversal_arcs.push_back(jump_arc);
    }

    DfVpScaleRef slayer;
    slayer.id = "sr_slayer";
    slayer.kind = "player_slayer_83u";
    slayer.pos[0] = -80.0f; slayer.pos[1] = -32.0f; slayer.pos[2] = 0.0f;
    slayer.yaw_deg = 18.0f;
    ws.scale_refs.push_back(slayer);

    df_ui_viewport_rebuild_world_nav(app);
}

namespace {

static bool read_vec2_flex(const DfJVal *v, float out[2])
{
    if (!v) return false;
    if (v->type == DfJType::Array && v->arr.size() >= 2 &&
        v->arr[0].type == DfJType::Number && v->arr[1].type == DfJType::Number) {
        out[0] = (float)v->arr[0].nval;
        out[1] = (float)v->arr[1].nval;
        return true;
    }
    if (v->type == DfJType::Object) {
        out[0] = (float)v->number("x", 0.0);
        out[1] = (float)v->number("y", 0.0);
        return true;
    }
    return false;
}

static bool read_vec3_flex(const DfJVal *v, float out[3])
{
    if (!v) return false;
    if (read_vec3(v, out)) return true;
    if (v->type == DfJType::Object && (v->get("x") || v->get("z"))) {
        out[0] = (float)v->number("x", 0.0);
        out[1] = (float)v->number("y", 0.0);
        out[2] = (float)v->number("z", 0.0);
        return true;
    }
    return false;
}

static void parse_world_brushes_arr(const DfJVal *arr, std::vector<DfVpWorldBrush> &out)
{
    if (!arr || arr->type != DfJType::Array) return;
    for (size_t i = 0; i < arr->arr.size(); i++) {
        const DfJVal &it = arr->arr[i];
        if (it.type != DfJType::Object) continue;
        DfVpWorldBrush b;
        b.id = it.str("id", it.str("name", "").c_str());
        if (b.id.empty()) {
            char tmp[32];
            snprintf(tmp, sizeof(tmp), "b_%zu", i + 1);
            b.id = tmp;
        }
        b.shape = it.str("shape", it.str("kind", it.str("type", "box").c_str()).c_str());
        b.material = it.str("material", "textures/uac/wall_panel");
        b.dir = it.str("dir", it.str("direction", "").c_str());
        if (b.dir.empty()) {
            int yaw = ((it.integer("yaw_deg", 0) % 360) + 360) % 360;
            if (yaw >= 45 && yaw < 135) b.dir = "+y";
            else if (yaw >= 135 && yaw < 225) b.dir = "-x";
            else if (yaw >= 225 && yaw < 315) b.dir = "-y";
            else b.dir = "+x";
        }
        if (!read_vec3_flex(it.get("mins"), b.mins)) read_vec3_flex(it.get("min"), b.mins);
        if (!read_vec3_flex(it.get("maxs"), b.maxs)) read_vec3_flex(it.get("max"), b.maxs);
        for (int k = 0; k < 3; k++) {
            if (b.mins[k] > b.maxs[k]) std::swap(b.mins[k], b.maxs[k]);
        }
        b.step_count = it.integer("step_count", it.integer("stepCount", it.integer("steps", 8)));
        b.wall_thickness = (float)it.number("wall_thickness", it.number("wallThickness", 32.0));
        b.hidden = it.boolean("hidden", false) || !it.boolean("visible", true);
        b.locked = it.boolean("locked", false);

        const DfJVal *tris_v = it.get("tris");
        if (!tris_v) tris_v = it.get("triangles");
        if (tris_v && tris_v->type == DfJType::Array) {
            for (const DfJVal &tv : tris_v->arr) {
                DfVpRawTri rt;
                if (tv.type == DfJType::Object) {
                    const DfJVal *vv = tv.get("v") ? tv.get("v") : tv.get("verts");
                    if (vv && vv->type == DfJType::Array && vv->arr.size() >= 3 &&
                        read_vec3_flex(&vv->arr[0], rt.p0) &&
                        read_vec3_flex(&vv->arr[1], rt.p1) &&
                        read_vec3_flex(&vv->arr[2], rt.p2)) {
                        b.custom_tris.push_back(rt);
                    } else if (read_vec3_flex(tv.get("p0"), rt.p0) &&
                               read_vec3_flex(tv.get("p1"), rt.p1) &&
                               read_vec3_flex(tv.get("p2"), rt.p2)) {
                        b.custom_tris.push_back(rt);
                    }
                } else if (tv.type == DfJType::Array && tv.arr.size() >= 9 && tv.arr[0].type == DfJType::Number) {
                    for (int k = 0; k < 3; k++) {
                        rt.p0[k] = (float)tv.arr[(size_t)k].nval;
                        rt.p1[k] = (float)tv.arr[(size_t)(3 + k)].nval;
                        rt.p2[k] = (float)tv.arr[(size_t)(6 + k)].nval;
                    }
                    b.custom_tris.push_back(rt);
                } else if (tv.type == DfJType::Array && tv.arr.size() >= 3 &&
                           read_vec3_flex(&tv.arr[0], rt.p0) &&
                           read_vec3_flex(&tv.arr[1], rt.p1) &&
                           read_vec3_flex(&tv.arr[2], rt.p2)) {
                    b.custom_tris.push_back(rt);
                }
            }
        }
        const DfJVal *faces_v = it.get("faces");
        if (b.custom_tris.empty() && faces_v && faces_v->type == DfJType::Array) {
            for (const DfJVal &fv : faces_v->arr) {
                const DfJVal *va = (fv.type == DfJType::Object) ? (fv.get("verts") ? fv.get("verts") : fv.get("points")) : &fv;
                if (!va || va->type != DfJType::Array || va->arr.size() < 3) continue;
                float p0[3];
                if (!read_vec3_flex(&va->arr[0], p0)) continue;
                for (size_t k = 1; k + 1 < va->arr.size(); k++) {
                    DfVpRawTri rt;
                    std::memcpy(rt.p0, p0, sizeof(p0));
                    if (read_vec3_flex(&va->arr[k], rt.p1) && read_vec3_flex(&va->arr[k + 1], rt.p2)) {
                        b.custom_tris.push_back(rt);
                    }
                }
            }
        }
        out.push_back(std::move(b));
    }
}

static void parse_world_terrains_arr(const DfJVal *arr, std::vector<DfVpTerrainPatch> &out)
{
    if (!arr || arr->type != DfJType::Array) return;
    for (size_t i = 0; i < arr->arr.size(); i++) {
        const DfJVal &it = arr->arr[i];
        if (it.type != DfJType::Object) continue;
        if (it.boolean("hidden", false) || !it.boolean("visible", true)) continue;
        DfVpTerrainPatch tp;
        tp.id = it.str("id", "t1");
        if (!read_vec3_flex(it.get("origin"), tp.origin)) read_vec3_flex(it.get("mins"), tp.origin);
        if (!read_vec2_flex(it.get("size"), tp.size)) {
            float mx[3] = {0, 0, 0};
            if (read_vec3_flex(it.get("maxs"), mx)) {
                tp.size[0] = std::max(64.0f, mx[0] - tp.origin[0]);
                tp.size[1] = std::max(64.0f, mx[1] - tp.origin[1]);
            } else {
                double def_sz = it.number("size_u", 2048.0);
                tp.size[0] = (float)it.number("size_x", it.number("width", def_sz));
                tp.size[1] = (float)it.number("size_y", it.number("depth", def_sz));
            }
        }
        tp.cells_x = std::clamp(it.integer("cells_x", it.integer("cellsX", it.integer("cols", 24))), 2, 256);
        tp.cells_y = std::clamp(it.integer("cells_y", it.integer("cellsY", it.integer("rows", 24))), 2, 256);

        const DfJVal *hv = it.get("heights");
        if (!hv) hv = it.get("elevations");
        if (!hv) hv = it.get("z");
        if (hv && hv->type == DfJType::Array) {
            for (const DfJVal &e : hv->arr) {
                if (e.type == DfJType::Number) tp.heights.push_back((float)e.nval);
                else if (e.type == DfJType::Array) {
                    for (const DfJVal &sub : e.arr) {
                        if (sub.type == DfJType::Number) tp.heights.push_back((float)sub.nval);
                    }
                }
            }
        }
        /* Handle (cells_x * cells_y) vertex-grid convention vs ((cells_x+1)*(cells_y+1)) cell-grid convention */
        if (tp.heights.size() == (size_t)(tp.cells_x * tp.cells_y) && tp.cells_x >= 3 && tp.cells_y >= 3) {
            tp.cells_x -= 1;
            tp.cells_y -= 1;
        }

        const DfJVal *sv = it.get("splats");
        if (!sv) sv = it.get("splat_weights");
        if (!sv) sv = it.get("layers");
        if (!sv) sv = it.get("splat");
        if (sv && sv->type == DfJType::Array) {
            if (!tp.heights.empty() && sv->arr.size() == tp.heights.size() &&
                sv->arr[0].type == DfJType::Number) {
                for (const DfJVal &e : sv->arr) {
                    int lid = std::clamp((int)std::round(e.nval), 0, 3);
                    for (int c = 0; c < 4; c++) tp.splats.push_back(c == lid ? 1.0f : 0.0f);
                }
            } else {
                for (const DfJVal &e : sv->arr) {
                    if (e.type == DfJType::Number) tp.splats.push_back((float)e.nval);
                    else if (e.type == DfJType::Array) {
                        for (size_t c = 0; c < 4; c++) {
                            tp.splats.push_back((c < e.arr.size() && e.arr[c].type == DfJType::Number) ? (float)e.arr[c].nval : 0.0f);
                        }
                    }
                }
            }
        }

        df_ui_viewport_recompute_terrain_slopes(tp);

        const DfJVal *st_v = it.get("steep_cells");
        if (!st_v) st_v = it.get("steep_flags");
        if (!st_v) st_v = it.get("steep_unwalkable");
        if (st_v && st_v->type == DfJType::Array && st_v->arr.size() == tp.steep_cells.size()) {
            for (size_t k = 0; k < st_v->arr.size(); k++) {
                const DfJVal &f = st_v->arr[k];
                bool steep = (f.type == DfJType::Bool && f.bval) || (f.type == DfJType::Number && f.nval != 0.0);
                if (steep) tp.steep_cells[k] = 1u;
            }
        }
        out.push_back(std::move(tp));
    }
}

static void parse_world_volumes_and_refs(const DfJVal *vol_arr, const DfJVal *ref_arr,
                                         std::vector<DfVpVolume> &out_vols,
                                         std::vector<DfVpScaleRef> &out_refs,
                                         DfVpScaleFlags *io_flags)
{
    if (vol_arr && vol_arr->type == DfJType::Array) {
        for (size_t i = 0; i < vol_arr->arr.size(); i++) {
            const DfJVal &it = vol_arr->arr[i];
            if (it.type != DfJType::Object) continue;
            std::string kind = it.str("kind", it.str("type", "collision_solid").c_str());
            if (kind == "scale_ref" || kind.find("slayer") != std::string::npos || kind.find("monster") != std::string::npos) {
                if (it.boolean("hidden", false) || !it.boolean("visible", true)) continue;
                DfVpScaleRef sr;
                sr.id = it.str("id", "sr_1");
                sr.kind = it.str("preset", it.str("subtype", it.str("hull", kind.c_str()).c_str()).c_str());
                if (sr.kind == "scale_ref") sr.kind = "player_slayer_83u";
                if (!read_vec3_flex(it.get("pos"), sr.pos) && !read_vec3_flex(it.get("origin"), sr.pos)) {
                    float mn[3] = {0, 0, 0}, mx[3] = {0, 0, 0};
                    if (read_vec3_flex(it.get("mins"), mn) && read_vec3_flex(it.get("maxs"), mx)) {
                        sr.pos[0] = (mn[0] + mx[0]) * 0.5f;
                        sr.pos[1] = (mn[1] + mx[1]) * 0.5f;
                        sr.pos[2] = std::min(mn[2], mx[2]);
                    }
                }
                sr.yaw_deg = (float)it.number("yaw_deg", it.number("yaw", 0.0));
                out_refs.push_back(std::move(sr));
                continue;
            }
            DfVpVolume v;
            v.id = it.str("id", "");
            if (v.id.empty()) {
                char tmp[32];
                snprintf(tmp, sizeof(tmp), "v_%zu", i + 1);
                v.id = tmp;
            }
            v.kind = kind;
            v.mask = it.str("mask", "");
            v.radius = (float)it.number("radius", it.number("light_radius", 0.0));
            float s_xyz[3] = {0, 0, 0};
            bool has_start_xyz = read_vec3_flex(it.get("start_xyz"), s_xyz);
            if (!read_vec3_flex(it.get("mins"), v.mins) || !read_vec3_flex(it.get("maxs"), v.maxs)) {
                float c[3] = {0, 0, 64.0f};
                if (has_start_xyz) {
                    std::memcpy(c, s_xyz, sizeof(c));
                } else {
                    read_vec3_flex(it.get("pos") ? it.get("pos") : it.get("origin"), c);
                }
                float r = has_start_xyz ? 24.0f : (v.radius > 1.0f ? std::min(v.radius, 64.0f) : 32.0f);
                for (int k = 0; k < 3; k++) { v.mins[k] = c[k] - r; v.maxs[k] = c[k] + r; }
                if (has_start_xyz) { v.mins[2] = s_xyz[2]; v.maxs[2] = s_xyz[2] + 48.0f; }
            }
            for (int k = 0; k < 3; k++) if (v.mins[k] > v.maxs[k]) std::swap(v.mins[k], v.maxs[k]);
            const DfJVal *tv = it.get("target") ? it.get("target")
                             : (it.get("target_xyz") ? it.get("target_xyz")
                             : (it.get("end_xyz") ? it.get("end_xyz") : it.get("end")));
            v.has_target = read_vec3_flex(tv, v.target);
            v.hidden = it.boolean("hidden", false) || !it.boolean("visible", true);
            out_vols.push_back(std::move(v));
        }
    }
    if (ref_arr && ref_arr->type == DfJType::Array) {
        bool saw_str_ref = false;
        bool str_slayer = false, str_m48 = false, str_m96 = false, str_m128 = false;
        for (const DfJVal &it : ref_arr->arr) {
            if (it.type == DfJType::String) {
                saw_str_ref = true;
                if (it.sval.find("slayer") != std::string::npos || it.sval.find("player") != std::string::npos) str_slayer = true;
                else if (it.sval == "monster48") str_m48 = true;
                else if (it.sval == "monster96") str_m96 = true;
                else if (it.sval == "monster128") str_m128 = true;
                continue;
            }
            if (it.type != DfJType::Object) continue;
            if (it.boolean("hidden", false) || !it.boolean("visible", true)) continue;
            DfVpScaleRef sr;
            sr.id = it.str("id", "sr");
            sr.kind = it.str("preset", it.str("kind", it.str("hull", it.str("type", "player_slayer_83u").c_str()).c_str()).c_str());
            if (!read_vec3_flex(it.get("pos"), sr.pos)) read_vec3_flex(it.get("origin"), sr.pos);
            sr.yaw_deg = (float)it.number("yaw_deg", it.number("yaw", 0.0));
            out_refs.push_back(std::move(sr));
        }
        if (saw_str_ref && io_flags) {
            io_flags->slayer = str_slayer;
            io_flags->monster48 = str_m48;
            io_flags->monster96 = str_m96;
            io_flags->monster128 = str_m128;
        }
    }
}

static void parse_world_nav_and_arcs(const DfJVal &root,
                                     std::vector<DfVpNavPoly> &out_nav,
                                     std::vector<DfVpTraversalArc> &out_arcs)
{
    const DfJVal *nav_arr = root.get("nav_polys");
    if (!nav_arr) nav_arr = root.get("navmesh");
    if (nav_arr && nav_arr->type == DfJType::Array) {
        for (const DfJVal &it : nav_arr->arr) {
            DfVpNavPoly np;
            const DfJVal *va = nullptr;
            if (it.type == DfJType::Object) {
                va = it.get("v");
                if (!va) va = it.get("verts");
                if (!va) va = it.get("points");
                if (!va) {
                    float p0[3], p1[3], p2[3];
                    if (read_vec3_flex(it.get("p0"), p0) && read_vec3_flex(it.get("p1"), p1) && read_vec3_flex(it.get("p2"), p2)) {
                        np.xyz = {p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]};
                        out_nav.push_back(std::move(np));
                    }
                    continue;
                }
            } else if (it.type == DfJType::Array) {
                va = &it;
            }
            if (!va || va->type != DfJType::Array) continue;
            if (va->arr.size() >= 9 && va->arr[0].type == DfJType::Number) {
                for (const DfJVal &n : va->arr) if (n.type == DfJType::Number) np.xyz.push_back((float)n.nval);
            } else {
                for (const DfJVal &pt : va->arr) {
                    float p[3];
                    if (read_vec3_flex(&pt, p)) {
                        np.xyz.push_back(p[0]); np.xyz.push_back(p[1]); np.xyz.push_back(p[2]);
                    }
                }
            }
            if (np.xyz.size() >= 9u) out_nav.push_back(std::move(np));
        }
    }

    const DfJVal *arc_arr = root.get("traversal_arcs");
    if (!arc_arr) arc_arr = root.get("traversal_links");
    if (arc_arr && arc_arr->type == DfJType::Array) {
        for (const DfJVal &it : arc_arr->arr) {
            if (it.type != DfJType::Object) continue;
            DfVpTraversalArc arc;
            arc.kind = it.str("kind", it.str("type", "jump").c_str());
            if (!read_vec3_flex(it.get("start"), arc.start) && !read_vec3_flex(it.get("start_xyz"), arc.start)) {
                read_vec3_flex(it.get("from"), arc.start);
            }
            if (!read_vec3_flex(it.get("end"), arc.end) && !read_vec3_flex(it.get("end_xyz"), arc.end)) {
                read_vec3_flex(it.get("to"), arc.end);
            }
            arc.apex_z = (float)it.number("apex_z", it.number("apex", 0.0));
            arc.bidirectional = it.boolean("bidirectional", false);
            const DfJVal *pts = it.get("points") ? it.get("points") : it.get("samples");
            if (pts && pts->type == DfJType::Array) {
                for (const DfJVal &pt : pts->arr) {
                    float p[3];
                    if (read_vec3_flex(&pt, p)) {
                        arc.points_xyz.push_back(p[0]); arc.points_xyz.push_back(p[1]); arc.points_xyz.push_back(p[2]);
                    }
                }
            }
            out_arcs.push_back(std::move(arc));
        }
    }
}

} /* namespace */

void df_ui_viewport_sync_world_scene(DfUiApp *app,
                                     const std::string &room_name,
                                     const std::string &doc_json,
                                     const std::string &preview_json)
{
    if (!app) return;
    DfVpWorldScene &ws = app->vp_world;
    ws.active = true;
    if (!room_name.empty()) ws.room_name = room_name;
    ws.brush_drag = DfVpBrushDrag();

    DfJVal prev_root, doc_root;
    bool has_prev = !preview_json.empty() && df_ui_json_parse(preview_json, prev_root) && prev_root.type == DfJType::Object;
    bool has_doc = !doc_json.empty() && df_ui_json_parse(doc_json, doc_root) && doc_root.type == DfJType::Object;

    if (has_doc) {
        std::string tpl = doc_root.str("template", doc_root.str("template_id", "").c_str());
        if (!tpl.empty()) ws.template_id = tpl;
    }

    std::vector<DfVpWorldBrush> brushes;
    std::vector<DfVpTerrainPatch> terrains;
    std::vector<DfVpVolume> volumes;
    std::vector<DfVpScaleRef> refs;
    std::vector<DfVpNavPoly> nav_polys;
    std::vector<DfVpTraversalArc> arcs;

    if (has_prev) {
        if (prev_root.get("gridSnap") || prev_root.get("grid_snap")) {
            ws.grid_snap = std::clamp((float)prev_root.number("gridSnap", prev_root.number("grid_snap", ws.grid_snap)), 1.0f, 512.0f);
        }
        if (prev_root.get("navHull") || prev_root.get("nav_hull")) {
            ws.nav_hull = prev_root.str("navHull", prev_root.str("nav_hull", ws.nav_hull.c_str()).c_str());
        }
        if (prev_root.get("slopeOverlay")) {
            ws.scale_flags.steep_slopes = prev_root.boolean("slopeOverlay", ws.scale_flags.steep_slopes);
        }
        parse_world_brushes_arr(prev_root.get("brushes"), brushes);
        parse_world_terrains_arr(prev_root.get("terrains") ? prev_root.get("terrains") : prev_root.get("terrain_patches"), terrains);
        parse_world_volumes_and_refs(prev_root.get("volumes"), prev_root.get("scale_refs"), volumes, refs, &ws.scale_flags);
        parse_world_nav_and_arcs(prev_root, nav_polys, arcs);
    }
    if (has_doc) {
        if (brushes.empty()) parse_world_brushes_arr(doc_root.get("brushes"), brushes);
        if (terrains.empty()) parse_world_terrains_arr(doc_root.get("terrains"), terrains);
        if (volumes.empty() && refs.empty()) {
            parse_world_volumes_and_refs(doc_root.get("volumes"), doc_root.get("scale_refs"), volumes, refs, &ws.scale_flags);
        }
        if (arcs.empty()) parse_world_nav_and_arcs(doc_root, nav_polys, arcs);
    }

    bool explicit_empty = (has_doc && (doc_root.str("template", "") == "empty_grid" ||
                                       doc_root.boolean("explicit_empty", false) ||
                                       doc_root.get("brushes") != nullptr ||
                                       doc_root.get("terrains") != nullptr ||
                                       doc_root.get("volumes") != nullptr)) ||
                          (has_prev && (prev_root.get("brushes") != nullptr ||
                                        prev_root.get("terrains") != nullptr ||
                                        prev_root.get("terrain_patches") != nullptr ||
                                        prev_root.get("volumes") != nullptr));
    if (brushes.empty() && terrains.empty() && volumes.empty() && !explicit_empty) {
        df_ui_viewport_build_fallback_world(app, ws.template_id.empty() ? ws.room_name : ws.template_id);
        return;
    }

    ws.brushes.swap(brushes);
    ws.terrains.swap(terrains);
    ws.volumes.swap(volumes);
    ws.scale_refs.swap(refs);
    ws.nav_polys.swap(nav_polys);
    ws.traversal_arcs.swap(arcs);

    if (ws.traversal_arcs.empty()) {
        for (const DfVpVolume &v : ws.volumes) {
            if ((v.kind == "traversal_jump" || v.kind == "traversal_climb") && v.has_target) {
                DfVpTraversalArc arc;
                arc.kind = (v.kind == "traversal_climb") ? "climb" : "jump";
                arc.start[0] = (v.mins[0] + v.maxs[0]) * 0.5f;
                arc.start[1] = (v.mins[1] + v.maxs[1]) * 0.5f;
                arc.start[2] = v.mins[2];
                std::memcpy(arc.end, v.target, sizeof(arc.end));
                ws.traversal_arcs.push_back(arc);
            }
        }
    }
    if (ws.nav_polys.empty()) {
        df_ui_viewport_rebuild_world_nav(app);
    }
    if (ws.selected_id.empty() && !ws.brushes.empty()) {
        ws.selected_id = ws.brushes[0].id;
    }
}

void df_ui_viewport_sync_composer_overlay(DfUiApp *app,
                                          const std::string &domain,
                                          const std::string &doc_json,
                                          const std::string &preview_json)
{
    if (!app) return;
    DfVpComposerOverlay &co = app->vp_composer;
    co = DfVpComposerOverlay();
    std::string dom = domain;
    for (char &c : dom) c = (char)std::tolower((unsigned char)c);
    if (dom.empty() || dom == "none" || dom == "hud") return;
    co.domain = dom;

    DfJVal prev, doc;
    bool has_prev = !preview_json.empty() && df_ui_json_parse(preview_json, prev) && prev.type == DfJType::Object;
    bool has_doc = !doc_json.empty() && df_ui_json_parse(doc_json, doc) && doc.type == DfJType::Object;

    if (has_prev) {
        const DfJVal *tr_arr = prev.get("trajectories") ? prev.get("trajectories") : prev.get("arcs");
        if (tr_arr && tr_arr->type == DfJType::Array) {
            for (const DfJVal &it : tr_arr->arr) {
                if (it.type != DfJType::Object) continue;
                DfVpTrajectoryArc tr;
                tr.splash_radius = (float)it.number("splash_radius", it.number("splashRadius", 0.0));
                const DfJVal *tcol = it.get("color") ? it.get("color") : it.get("rgba");
                if (!read_vec3_flex(tcol, tr.color)) {
                    std::string kind = it.str("kind", "");
                    if (kind == "homing") { tr.color[0] = 0.98f; tr.color[1] = 0.36f; tr.color[2] = 0.72f; }
                    else if (dom == "enemy") { tr.color[0] = 1.0f; tr.color[1] = 0.45f; tr.color[2] = 0.16f; }
                }
                const DfJVal *pts = it.get("points") ? it.get("points") : it.get("samples");
                if (pts && pts->type == DfJType::Array) {
                    for (const DfJVal &pt : pts->arr) {
                        float p[3];
                        if (read_vec3_flex(&pt, p)) {
                            tr.points_xyz.push_back(p[0]); tr.points_xyz.push_back(p[1]); tr.points_xyz.push_back(p[2]);
                        }
                    }
                }
                tr.has_impact = read_vec3_flex(it.get("impact") ? it.get("impact") : it.get("impact_pos"), tr.impact_pos);
                if (tr.points_xyz.size() >= 6u) co.trajectories.push_back(std::move(tr));
            }
        }

        const DfJVal *ss_arr = prev.get("splash_spheres");
        if (ss_arr && ss_arr->type == DfJType::Array) {
            for (const DfJVal &it : ss_arr->arr) {
                if (it.type != DfJType::Object) continue;
                float c[3] = {0, 0, 0};
                if (!read_vec3_flex(it.get("center") ? it.get("center") : it.get("pos"), c)) continue;
                float rad = (float)it.number("radius", it.number("splash_radius", 0.0));
                if (rad <= 0.5f) continue;
                bool attached = false;
                for (DfVpTrajectoryArc &tr : co.trajectories) {
                    Vec3 ref = {0, 0, 0};
                    bool has_ref = false;
                    if (tr.has_impact) {
                        ref = v3_from(tr.impact_pos);
                        has_ref = true;
                    } else if (tr.points_xyz.size() >= 3u) {
                        size_t n = tr.points_xyz.size();
                        ref = {tr.points_xyz[n - 3u], tr.points_xyz[n - 2u], tr.points_xyz[n - 1u]};
                        has_ref = true;
                    }
                    Vec3 diff = v3_sub(ref, v3_from(c));
                    if (has_ref && v3_dot(diff, diff) <= 36.0f) {
                        tr.has_impact = true;
                        std::memcpy(tr.impact_pos, c, sizeof(c));
                        if (tr.splash_radius < rad) tr.splash_radius = rad;
                        attached = true;
                        break;
                    }
                }
                if (!attached) {
                    DfVpTrajectoryArc sp;
                    if (dom == "enemy") { sp.color[0] = 1.0f; sp.color[1] = 0.45f; sp.color[2] = 0.16f; }
                    else                { sp.color[0] = 0.28f; sp.color[1] = 0.88f; sp.color[2] = 1.0f; }
                    read_vec3_flex(it.get("color") ? it.get("color") : it.get("rgba"), sp.color);
                    sp.has_impact = true;
                    std::memcpy(sp.impact_pos, c, sizeof(c));
                    sp.splash_radius = rad;
                    co.trajectories.push_back(std::move(sp));
                }
            }
        }

        const DfJVal *sp_arr = prev.get("spread") ? prev.get("spread") : prev.get("spread_10m");
        if (sp_arr && sp_arr->type == DfJType::Array && dom == "weapon") {
            for (const DfJVal &pt : sp_arr->arr) {
                float p3[3] = {0, 0, 0}, p2[2] = {0, 0};
                Vec3 end_p = {120.0f, 0.0f, 30.5f};
                if (read_vec3_flex(&pt, p3)) {
                    end_p = {44.0f + std::clamp(p3[0] * 0.15f, 40.0f, 140.0f), p3[1] * 0.35f, 30.5f + p3[2] * 0.35f};
                } else if (read_vec2_flex(&pt, p2)) {
                    end_p = {118.0f, p2[0] * 0.45f, 30.5f + p2[1] * 0.45f};
                } else {
                    continue;
                }
                DfVpTrajectoryArc ray;
                ray.color[0] = 0.32f; ray.color[1] = 0.88f; ray.color[2] = 1.0f;
                ray.points_xyz = {44.0f, 0.0f, 30.5f, end_p.x, end_p.y, end_p.z};
                ray.has_impact = true;
                v3_store(end_p, ray.impact_pos);
                ray.splash_radius = 1.8f;
                co.trajectories.push_back(std::move(ray));
            }
        }

        const DfJVal *pt_arr = prev.get("particles");
        if (pt_arr && pt_arr->type == DfJType::Array) {
            for (const DfJVal &it : pt_arr->arr) {
                DfVpParticleSample ps;
                if (it.type == DfJType::Object) {
                    if (!read_vec3_flex(it.get("pos"), ps.pos)) continue;
                    read_vec3_flex(it.get("vel"), ps.vel);
                    ps.size = (float)it.number("size", 3.5);
                    ps.alpha = (float)it.number("alpha", 0.85);
                    const DfJVal *pcol = it.get("color") ? it.get("color") : it.get("rgba");
                    read_vec3_flex(pcol, ps.color);
                    if (!it.get("alpha") && pcol && pcol->type == DfJType::Array &&
                        pcol->arr.size() >= 4u && pcol->arr[3].type == DfJType::Number) {
                        ps.alpha = clampf((float)pcol->arr[3].nval, 0.0f, 1.0f);
                    }
                    co.particles.push_back(ps);
                } else if (read_vec3_flex(&it, ps.pos)) {
                    co.particles.push_back(ps);
                }
            }
        }

        const DfJVal *rb_arr = prev.get("ribbons") ? prev.get("ribbons") : prev.get("ribbon_points");
        if (rb_arr && rb_arr->type == DfJType::Array) {
            if (!rb_arr->arr.empty() && rb_arr->arr[0].type == DfJType::Array) {
                DfVpRibbonTrail rb;
                for (const DfJVal &pt : rb_arr->arr) {
                    float p[3];
                    if (read_vec3_flex(&pt, p)) {
                        rb.points_xyz.push_back(p[0]); rb.points_xyz.push_back(p[1]); rb.points_xyz.push_back(p[2]);
                    }
                }
                if (rb.points_xyz.size() >= 6u) co.ribbons.push_back(std::move(rb));
            } else {
                for (const DfJVal &it : rb_arr->arr) {
                    if (it.type != DfJType::Object) continue;
                    DfVpRibbonTrail rb;
                    read_vec3_flex(it.get("color") ? it.get("color") : it.get("rgba"), rb.color);
                    rb.width = (float)it.number("width", 2.0);
                    const DfJVal *pts = it.get("points");
                    if (pts && pts->type == DfJType::Array) {
                        for (const DfJVal &pt : pts->arr) {
                            float p[3];
                            if (read_vec3_flex(&pt, p)) {
                                rb.points_xyz.push_back(p[0]); rb.points_xyz.push_back(p[1]); rb.points_xyz.push_back(p[2]);
                            }
                        }
                    }
                    if (rb.points_xyz.size() >= 6u) co.ribbons.push_back(std::move(rb));
                }
            }
        }

        const DfJVal *vf_arr = prev.get("vectors") ? prev.get("vectors") : prev.get("vector_field");
        if (vf_arr && vf_arr->type == DfJType::Array) {
            for (const DfJVal &it : vf_arr->arr) {
                DfVpVectorArrow va;
                if (it.type == DfJType::Object) {
                    if (!read_vec3_flex(it.get("pos") ? it.get("pos") : it.get("origin"), va.pos)) continue;
                    const DfJVal *vel_v = it.get("vel");
                    if (!read_vec3_flex(vel_v ? vel_v : it.get("dir"), va.vel)) continue;
                    if (!vel_v) {
                        float mag = (float)it.number("mag", 60.0);
                        va.vel[0] *= mag;
                        va.vel[1] *= mag;
                        va.vel[2] *= mag;
                    }
                    co.vectors.push_back(va);
                } else if (it.type == DfJType::Array && it.arr.size() >= 6 && it.arr[0].type == DfJType::Number) {
                    for (int k = 0; k < 3; k++) {
                        va.pos[k] = (float)it.arr[(size_t)k].nval;
                        va.vel[k] = (float)it.arr[(size_t)(3 + k)].nval;
                    }
                    co.vectors.push_back(va);
                }
            }
        }
    }

    /* Procedural preview overlays ONLY when an authored composer document is actually loaded */
    const bool has_authored_doc = (has_doc && !doc.obj.empty());
    if (has_authored_doc && (dom == "enemy" || dom == "weapon") && co.trajectories.empty()) {
        float speed = 900.0f, grav = 220.0f, splash = (dom == "enemy") ? 22.0f : 12.0f;
        int burst_fan = (dom == "enemy") ? 3 : 5;
        float fan_deg = (dom == "enemy") ? 24.0f : 10.0f;
        const DfJVal *pj = doc.get("projectile") ? doc.get("projectile") : &doc;
        speed = (float)pj->number("speed", speed);
        grav = (float)pj->number("gravity", grav);
        splash = (float)pj->number("splash_radius", pj->number("splashRadius", splash));
        burst_fan = std::clamp(pj->integer("burst_count", pj->integer("fanCount", burst_fan)), 1, 9);
        fan_deg = (float)pj->number("fan_angle", pj->number("spreadDeg", fan_deg));
        Vec3 muz = (dom == "weapon") ? v3(44.0f, 0.0f, 30.5f) : v3(36.0f, -18.5f, 38.0f);
        for (int b = 0; b < burst_fan; b++) {
            float frac = (burst_fan > 1) ? ((float)b / (float)(burst_fan - 1) - 0.5f) : 0.0f;
            float ang = frac * fan_deg * (3.1415926535f / 180.0f);
            DfVpTrajectoryArc tr;
            if (dom == "enemy") { tr.color[0] = 1.0f; tr.color[1] = 0.44f; tr.color[2] = 0.14f; }
            else                { tr.color[0] = 0.26f; tr.color[1] = 0.88f; tr.color[2] = 1.0f; }
            const int steps = 18;
            Vec3 last = muz;
            for (int s = 0; s <= steps; s++) {
                float tm = (float)s / (float)steps * 0.16f;
                float d = std::max(320.0f, speed) * tm;
                Vec3 pt = {
                    muz.x + std::cos(ang) * d,
                    muz.y + std::sin(ang) * d,
                    std::max(0.5f, muz.z + 18.0f * tm - 0.5f * grav * tm * tm * 6.0f)
                };
                tr.points_xyz.push_back(pt.x); tr.points_xyz.push_back(pt.y); tr.points_xyz.push_back(pt.z);
                last = pt;
            }
            tr.has_impact = true;
            v3_store(last, tr.impact_pos);
            tr.splash_radius = (b == burst_fan / 2) ? std::clamp(splash * 0.35f, 6.0f, 36.0f) : 3.0f;
            co.trajectories.push_back(std::move(tr));
        }
    }

    if (has_authored_doc && dom == "fx" && co.particles.empty() && co.vectors.empty()) {
        std::string preset = doc.str("field_preset", doc.str("template", "vortex").c_str());
        /* 4x4x3 .fga 3D velocity vector-field grid around studio stage */
        for (int iz = 0; iz < 3; iz++) {
            float pz = 14.0f + (float)iz * 24.0f;
            for (int iy = 0; iy < 4; iy++) {
                float py = -42.0f + (float)iy * 28.0f;
                for (int ix = 0; ix < 4; ix++) {
                    float px = -42.0f + (float)ix * 28.0f;
                    DfVpVectorArrow va;
                    va.pos[0] = px; va.pos[1] = py; va.pos[2] = pz;
                    if (preset.find("updraft") != std::string::npos) {
                        va.vel[0] = -px * 0.4f; va.vel[1] = -py * 0.4f; va.vel[2] = 135.0f;
                    } else if (preset.find("radial") != std::string::npos) {
                        va.vel[0] = px * 2.4f; va.vel[1] = py * 2.4f; va.vel[2] = (pz - 36.0f) * 2.0f;
                    } else { /* vortex swirl */
                        va.vel[0] = -py * 2.2f - px * 0.35f;
                        va.vel[1] =  px * 2.2f - py * 0.35f;
                        va.vel[2] = 48.0f;
                    }
                    co.vectors.push_back(va);
                }
            }
        }
        /* Helical glowing particle cloud + ribbon trail */
        DfVpRibbonTrail rb;
        rb.color[0] = 0.32f; rb.color[1] = 0.86f; rb.color[2] = 1.0f;
        for (int i = 0; i < 48; i++) {
            float u = (float)i / 47.0f;
            float ang = u * 12.56637f;
            float rad = lerpf(34.0f, 8.0f, u * 0.65f);
            DfVpParticleSample ps;
            ps.pos[0] = std::cos(ang) * rad;
            ps.pos[1] = std::sin(ang) * rad;
            ps.pos[2] = 6.0f + u * 68.0f;
            ps.size = lerpf(4.8f, 2.2f, u);
            ps.color[0] = lerpf(1.0f, 0.28f, u);
            ps.color[1] = lerpf(0.42f, 0.88f, u);
            ps.color[2] = lerpf(0.12f, 1.0f, u);
            ps.alpha = 0.88f;
            co.particles.push_back(ps);
            rb.points_xyz.push_back(ps.pos[0]);
            rb.points_xyz.push_back(ps.pos[1]);
            rb.points_xyz.push_back(ps.pos[2]);
        }
        co.ribbons.push_back(std::move(rb));
    }
}

DfVpBrushPick df_ui_viewport_pick_world_brush(const DfUiApp *app,
                                              const df_viewport_camera_t &cam,
                                              int width, int height,
                                              float sx, float sy)
{
    DfVpBrushPick best;
    if (!app || width <= 0 || height <= 0) return best;
    const DfVpWorldScene &ws = app->vp_world;
    const StageCam sc = resolve_stage_cam(cam);
    const Mat4 vp = stage_view_proj(sc, width, height);

    /* 1. Check 6-face normal push-pull extrusion handles on the selected brush/volume first */
    int sel_idx = -1;
    bool sel_vol = false;
    std::string sel_id = ws.selected_id;
    for (size_t i = 0; i < ws.brushes.size(); i++) {
        if (!ws.brushes[i].hidden && ws.brushes[i].id == sel_id) { sel_idx = (int)i; sel_vol = false; break; }
    }
    if (sel_idx < 0) {
        for (size_t i = 0; i < ws.volumes.size(); i++) {
            if (!ws.volumes[i].hidden && ws.volumes[i].id == sel_id) { sel_idx = (int)i; sel_vol = true; break; }
        }
    }
    if (sel_idx < 0 && !ws.brushes.empty()) {
        for (size_t i = 0; i < ws.brushes.size(); i++) {
            if (!ws.brushes[i].hidden && ws.brushes[i].shape != "hollow_room" && ws.brushes[i].shape != "subtract") {
                sel_idx = (int)i; sel_id = ws.brushes[i].id; break;
            }
        }
        if (sel_idx < 0) { sel_idx = 0; sel_id = ws.brushes[0].id; }
    }

    if (sel_idx >= 0) {
        const float *bmn = sel_vol ? ws.volumes[(size_t)sel_idx].mins : ws.brushes[(size_t)sel_idx].mins;
        const float *bmx = sel_vol ? ws.volumes[(size_t)sel_idx].maxs : ws.brushes[(size_t)sel_idx].maxs;
        float best_grip = 12.0f;
        for (int f = 0; f < 6; f++) {
            float fc[3], fn[3];
            df_ui_viewport_brush_face_center(bmn, bmx, f, fc, fn);
            float slen = world_face_stem_len(cam, height, fc);
            Vec3 c = v3_from(fc);
            Vec3 tip = v3_add(c, v3_mul(v3_from(fn), slen));
            ClipVert pc = project_point(vp, c, width, height);
            ClipVert pt = project_point(vp, tip, width, height);
            if (!pt.valid) continue;
            float d_tip = std::sqrt((sx - pt.sx) * (sx - pt.sx) + (sy - pt.sy) * (sy - pt.sy));
            float d_seg = pc.valid ? screen_dist_seg(sx, sy, pc.sx, pc.sy, pt.sx, pt.sy) : d_tip;
            float score = std::min(d_tip, d_seg + 1.0f);
            if (score < best_grip) {
                best_grip = score;
                best.index = sel_idx;
                best.is_volume = sel_vol;
                best.item_id = sel_id;
                best.face = f;
                best.screen_dist = score;
            }
        }
        if (best.face != DF_VP_FACE_NONE) return best;
    }

    /* 2. Otherwise raycast all visible brushes & volumes for click-to-select */
    DfVpRay ray;
    if (!df_ui_viewport_unproject(cam, width, height, sx, sy, ray)) return best;
    Vec3 ro = v3_from(ray.origin), rd = v3_norm(v3_from(ray.dir));
    float best_t = 1.0e9f;

    for (size_t i = 0; i < ws.brushes.size(); i++) {
        const DfVpWorldBrush &b = ws.brushes[i];
        if (b.hidden || b.shape == "hollow_room") continue;
        float t = 0.0f;
        int hface = DF_VP_FACE_NONE;
        if (ray_aabb_slab(ro, rd, v3_from(b.mins), v3_from(b.maxs), t, hface) && t < best_t) {
            best_t = t;
            best.index = (int)i;
            best.is_volume = false;
            best.item_id = b.id;
            best.face = DF_VP_FACE_NONE;
            best.ray_t = t;
        }
    }
    for (size_t i = 0; i < ws.volumes.size(); i++) {
        const DfVpVolume &v = ws.volumes[i];
        if (v.hidden) continue;
        float t = 0.0f;
        int hface = DF_VP_FACE_NONE;
        if (ray_aabb_slab(ro, rd, v3_from(v.mins), v3_from(v.maxs), t, hface) && t < best_t) {
            best_t = t;
            best.index = (int)i;
            best.is_volume = true;
            best.item_id = v.id;
            best.face = DF_VP_FACE_NONE;
            best.ray_t = t;
        }
    }
    return best;
}

bool df_ui_viewport_begin_brush_drag(DfUiApp *app, const DfVpBrushPick &pick, float grid_snap,
                                     const df_viewport_camera_t &cam, int width, int height,
                                     float sx, float sy)
{
    if (!app) return false;
    DfVpWorldScene &ws = app->vp_world;
    ws.brush_drag = DfVpBrushDrag();
    if (pick.index < 0 || pick.face < 0 || pick.face >= 6) return false;
    if (!pick.is_volume && (size_t)pick.index >= ws.brushes.size()) return false;
    if (pick.is_volume && (size_t)pick.index >= ws.volumes.size()) return false;
    if (!pick.is_volume && ws.brushes[(size_t)pick.index].locked) return false;

    DfVpRay ray;
    if (!df_ui_viewport_unproject(cam, width, height, sx, sy, ray)) return false;

    const float *bmn = pick.is_volume ? ws.volumes[(size_t)pick.index].mins : ws.brushes[(size_t)pick.index].mins;
    const float *bmx = pick.is_volume ? ws.volumes[(size_t)pick.index].maxs : ws.brushes[(size_t)pick.index].maxs;
    float fc[3], fn[3];
    df_ui_viewport_brush_face_center(bmn, bmx, pick.face, fc, fn);

    float t0 = 0.0f;
    if (!closest_axis_param(v3_from(fc), v3_from(fn), ray, t0)) return false;

    DfVpBrushDrag &d = ws.brush_drag;
    d.active = true;
    d.index = pick.index;
    d.is_volume = pick.is_volume;
    d.item_id = pick.item_id;
    d.face = pick.face;
    d.grid_snap = std::clamp(grid_snap, 1.0f, 512.0f);
    for (int k = 0; k < 3; k++) {
        d.start_mins[k] = bmn[k];
        d.start_maxs[k] = bmx[k];
    }
    d.axis_t0 = t0;
    d.snapped_delta = 0.0f;
    d.moved = false;
    ws.selected_id = pick.item_id;
    return true;
}

bool df_ui_viewport_update_brush_drag(DfUiApp *app, const df_viewport_camera_t &cam,
                                      int width, int height, float sx, float sy)
{
    if (!app) return false;
    DfVpWorldScene &ws = app->vp_world;
    DfVpBrushDrag &d = ws.brush_drag;
    if (!d.active || d.index < 0 || d.face < 0 || d.face >= 6) return false;
    if (!d.is_volume && (size_t)d.index >= ws.brushes.size()) return false;
    if (d.is_volume && (size_t)d.index >= ws.volumes.size()) return false;

    DfVpRay ray;
    if (!df_ui_viewport_unproject(cam, width, height, sx, sy, ray)) return false;

    float fc[3], fn[3];
    df_ui_viewport_brush_face_center(d.start_mins, d.start_maxs, d.face, fc, fn);
    float t = 0.0f;
    if (!closest_axis_param(v3_from(fc), v3_from(fn), ray, t)) return false;

    float raw_delta = clampf(t - d.axis_t0, -8192.0f, 8192.0f);
    float snapped = std::round(raw_delta / d.grid_snap) * d.grid_snap;
    int axis = d.face / 2;
    float orig_thick = d.start_maxs[axis] - d.start_mins[axis];
    float min_delta = 8.0f - orig_thick; /* enforces thickness >= 8.0u */
    if (snapped < min_delta) {
        snapped = std::ceil(min_delta / d.grid_snap) * d.grid_snap;
        if (orig_thick + snapped < 8.0f) snapped = min_delta;
    }

    float *dst_mn = d.is_volume ? ws.volumes[(size_t)d.index].mins : ws.brushes[(size_t)d.index].mins;
    float *dst_mx = d.is_volume ? ws.volumes[(size_t)d.index].maxs : ws.brushes[(size_t)d.index].maxs;
    for (int k = 0; k < 3; k++) {
        dst_mn[k] = d.start_mins[k];
        dst_mx[k] = d.start_maxs[k];
    }
    if ((d.face & 1) == 0) {
        dst_mx[axis] = d.start_maxs[axis] + snapped;
    } else {
        dst_mn[axis] = d.start_mins[axis] - snapped;
    }
    if (!d.is_volume) {
        ws.brushes[(size_t)d.index].custom_tris.clear();
    }
    if (std::fabs(snapped - d.snapped_delta) > 1e-3f) {
        d.snapped_delta = snapped;
        d.moved = (std::fabs(snapped) > 1e-3f);
        df_ui_viewport_rebuild_world_nav(app);
    }
    return true;
}

void df_ui_viewport_cancel_brush_drag(DfUiApp *app)
{
    if (!app) return;
    DfVpWorldScene &ws = app->vp_world;
    DfVpBrushDrag &d = ws.brush_drag;
    if (d.index >= 0) {
        float *dst_mn = nullptr, *dst_mx = nullptr;
        if (d.is_volume && (size_t)d.index < ws.volumes.size()) {
            dst_mn = ws.volumes[(size_t)d.index].mins;
            dst_mx = ws.volumes[(size_t)d.index].maxs;
        } else if (!d.is_volume && (size_t)d.index < ws.brushes.size()) {
            dst_mn = ws.brushes[(size_t)d.index].mins;
            dst_mx = ws.brushes[(size_t)d.index].maxs;
        }
        if (dst_mn && dst_mx) {
            for (int k = 0; k < 3; k++) {
                dst_mn[k] = d.start_mins[k];
                dst_mx[k] = d.start_maxs[k];
            }
            df_ui_viewport_rebuild_world_nav(app);
        }
    }
    d.active = false;
    d.moved = false;
    d.snapped_delta = 0.0f;
}

std::string df_ui_viewport_world_selection_label(const DfUiApp *app)
{
    if (!app || !app->vp_world.active) return std::string();
    const DfVpWorldScene &ws = app->vp_world;
    if (ws.brush_drag.active) {
        char buf[256];
        snprintf(buf, sizeof(buf), "Extrude %s [%s]: %+.0f u (grid %.0fu)",
                 ws.brush_drag.item_id.c_str(),
                 df_ui_viewport_face_name(ws.brush_drag.face),
                 ws.brush_drag.snapped_delta,
                 ws.brush_drag.grid_snap);
        return buf;
    }
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.id == ws.selected_id) {
            float sx = b.maxs[0] - b.mins[0], sy = b.maxs[1] - b.mins[1], sz = b.maxs[2] - b.mins[2];
            char buf[256];
            snprintf(buf, sizeof(buf), "%s (%s): %.0f x %.0f x %.0f u (%.1f x %.1f x %.1f m)",
                     b.id.c_str(), b.shape.c_str(), sx, sy, sz,
                     sx / DF_DOOM_UNITS_PER_METER, sy / DF_DOOM_UNITS_PER_METER, sz / DF_DOOM_UNITS_PER_METER);
            return buf;
        }
    }
    return std::string();
}

float df_ui_viewport_floor_height_at(const DfUiApp *app, float wx, float wy, float current_feet_z)
{
    if (!app) return 0.0f;
    const DfVpWorldScene &ws = app->vp_world;
    const bool step_constrained = (current_feet_z > -1.0e5f);
    const float max_step_up = step_constrained ? (current_feet_z + DF_DOOM_PLAYER_MAX_STEP + 6.0f) : 1.0e8f;

    /* Determine ceiling roof bounds of enclosing hollow_rooms so players stay inside the room */
    float ceiling_z = 1.0e8f;
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.hidden || b.shape != "hollow_room") continue;
        if (wx >= b.mins[0] && wx <= b.maxs[0] && wy >= b.mins[1] && wy <= b.maxs[1]) {
            ceiling_z = std::min(ceiling_z, b.maxs[2]);
        }
    }

    float best_z = 0.0f;
    bool have_z = false;
    auto consider_z = [&](float z) {
        if (z + DF_DOOM_PLAYER_HEIGHT > ceiling_z + 1.0f) return;
        if (z > max_step_up) return;
        if (!have_z || z > best_z) {
            best_z = z;
            have_z = true;
        }
    };

    /* 1. Heightfield terrain patches */
    bool inside_any_terrain = false;
    for (const DfVpTerrainPatch &tp : ws.terrains) {
        bool inside = false;
        float tz = df_ui_viewport_terrain_height_at(tp, wx, wy, &inside);
        if (inside) {
            inside_any_terrain = true;
            /* Terrain slopes are continuous; allow slightly larger continuous sample delta when stepping */
            if (!step_constrained || tz <= current_feet_z + 36.0f) {
                if (!have_z || tz > best_z) { best_z = tz; have_z = true; }
            }
        }
    }

    /* 2. CSG brushes (hollow_room floors, walkable stairs, ramps, and solid boxes) */
    for (const DfVpWorldBrush &b : ws.brushes) {
        if (b.hidden || b.shape == "subtract" || b.shape == "doorway_512x256" || b.shape == "doorway") continue;
        if (wx < b.mins[0] || wx > b.maxs[0] || wy < b.mins[1] || wy > b.maxs[1]) continue;

        if (b.shape == "hollow_room") {
            if (!inside_any_terrain) consider_z(b.mins[2]);
        } else if (b.shape == "stairs") {
            float total_h = std::max(8.0f, b.maxs[2] - b.mins[2]);
            int min_steps = std::max(2, (int)std::ceil(total_h / DF_DOOM_PLAYER_MAX_STEP));
            int steps = std::max(b.step_count > 0 ? b.step_count : min_steps, min_steps);
            float frac = 0.0f;
            if (b.dir == "-x")      frac = (b.maxs[0] - wx) / std::max(1.0f, b.maxs[0] - b.mins[0]);
            else if (b.dir == "+y") frac = (wy - b.mins[1]) / std::max(1.0f, b.maxs[1] - b.mins[1]);
            else if (b.dir == "-y") frac = (b.maxs[1] - wy) / std::max(1.0f, b.maxs[1] - b.mins[1]);
            else                    frac = (wx - b.mins[0]) / std::max(1.0f, b.maxs[0] - b.mins[0]);
            int sidx = std::clamp((int)std::floor(clampf(frac, 0.0f, 0.9999f) * (float)steps), 0, steps - 1);
            consider_z(b.mins[2] + (total_h / (float)steps) * (float)(sidx + 1));
        } else if (b.shape == "ramp") {
            float frac = 0.0f;
            if (b.dir == "-x")      frac = (b.maxs[0] - wx) / std::max(1.0f, b.maxs[0] - b.mins[0]);
            else if (b.dir == "+y") frac = (wy - b.mins[1]) / std::max(1.0f, b.maxs[1] - b.mins[1]);
            else if (b.dir == "-y") frac = (b.maxs[1] - wy) / std::max(1.0f, b.maxs[1] - b.mins[1]);
            else                    frac = (wx - b.mins[0]) / std::max(1.0f, b.maxs[0] - b.mins[0]);
            float rz = lerpf(b.mins[2], b.maxs[2], clampf(frac, 0.0f, 1.0f));
            if (!step_constrained || rz <= current_feet_z + 28.0f) consider_z(rz);
        } else {
            consider_z(b.maxs[2]);
        }
    }

    return have_z ? best_z : 0.0f;
}

void df_ui_viewport_step_walk_camera(const DfUiApp *app,
                                     float &io_eye_x, float &io_eye_y, float &io_eye_z,
                                     float yaw_deg, float pitch_deg,
                                     float move_forward, float move_right,
                                     float out_target[3])
{
    const float yaw_r = yaw_deg * (3.1415926535f / 180.0f);
    const float pitch_r = clampf(pitch_deg, -85.0f, 85.0f) * (3.1415926535f / 180.0f);
    const float cy = std::cos(yaw_r), sy = std::sin(yaw_r);
    const float cp = std::cos(pitch_r), sp = std::sin(pitch_r);

    /* Sub-step horizontal motion so climbing 16u stair treads or sliding along walls stays exact */
    float cur_feet_z = df_ui_viewport_floor_height_at(app, io_eye_x, io_eye_y);
    float total_dx = cy * move_forward + sy * move_right;
    float total_dy = sy * move_forward - cy * move_right;
    float move_len = std::sqrt(total_dx * total_dx + total_dy * total_dy);
    int substeps = std::max(1, (int)std::ceil(move_len / 16.0f));
    float sdx = total_dx / (float)substeps;
    float sdy = total_dy / (float)substeps;

    auto blocked_by_wall = [&](float nx, float ny, float feet_z) -> bool {
        if (!app) return false;
        const float r = 16.0f;
        const float body_lo = feet_z + DF_DOOM_PLAYER_MAX_STEP + 2.0f;
        const float body_hi = feet_z + DF_DOOM_PLAYER_HEIGHT - 2.0f;
        /* Check doorway exemptions first */
        for (const DfVpWorldBrush &d : app->vp_world.brushes) {
            if (d.hidden) continue;
            if (d.shape == "doorway_512x256" || d.shape == "doorway" || d.shape == "subtract") {
                if (nx >= d.mins[0] - 8.0f && nx <= d.maxs[0] + 8.0f &&
                    ny >= d.mins[1] - 8.0f && ny <= d.maxs[1] + 8.0f &&
                    feet_z >= d.mins[2] - 4.0f && body_hi <= d.maxs[2] + 4.0f) {
                    return false;
                }
            }
        }
        for (const DfVpWorldBrush &b : app->vp_world.brushes) {
            if (b.hidden || b.shape == "stairs" || b.shape == "ramp" ||
                b.shape == "subtract" || b.shape == "doorway_512x256" || b.shape == "doorway") {
                continue;
            }
            if (b.shape == "hollow_room") {
                float t = b.wall_thickness;
                if (nx + r > b.mins[0] && nx - r < b.maxs[0] && ny + r > b.mins[1] && ny - r < b.maxs[1]) {
                    if (nx - r < b.mins[0] + t || nx + r > b.maxs[0] - t ||
                        ny - r < b.mins[1] + t || ny + r > b.maxs[1] - t) {
                        if (body_hi > b.mins[2] && body_lo < b.maxs[2]) return true;
                    }
                }
                continue;
            }
            if (nx + r > b.mins[0] && nx - r < b.maxs[0] &&
                ny + r > b.mins[1] && ny - r < b.maxs[1] &&
                body_hi > b.mins[2] && body_lo < b.maxs[2]) {
                return true;
            }
        }
        return false;
    };

    for (int s = 0; s < substeps && move_len > 1e-4f; s++) {
        float nx = io_eye_x + sdx;
        float ny = io_eye_y + sdy;
        if (!blocked_by_wall(nx, ny, cur_feet_z)) {
            io_eye_x = nx;
            io_eye_y = ny;
        } else if (!blocked_by_wall(nx, io_eye_y, cur_feet_z)) {
            io_eye_x = nx;
        } else if (!blocked_by_wall(io_eye_x, ny, cur_feet_z)) {
            io_eye_y = ny;
        }
        cur_feet_z = df_ui_viewport_floor_height_at(app, io_eye_x, io_eye_y, cur_feet_z);
    }

    io_eye_z = cur_feet_z + DF_DOOM_PLAYER_EYE_HEIGHT;
    if (out_target) {
        out_target[0] = io_eye_x + cp * cy * 160.0f;
        out_target[1] = io_eye_y + cp * sy * 160.0f;
        out_target[2] = io_eye_z + sp * 160.0f;
    }
}
