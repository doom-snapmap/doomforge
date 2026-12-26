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

#include <algorithm>
#include <cctype>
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
    Mat4 proj = mat4_perspective_rh(sc.fov, (float)w / (float)(h > 0 ? h : 1), 1.0f, 4000.0f);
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
    SURF_UNDERSUIT = 7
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
    case SURF_ARMOR:      return {{0.255f, 0.290f, 0.335f}, 0.40f, 0.55f, {0.0f, 0.0f, 0.0f}};
    case SURF_METAL_TRIM: return {{0.135f, 0.140f, 0.150f}, 0.26f, 0.92f, {0.0f, 0.0f, 0.0f}};
    case SURF_EMISSIVE:   return {{0.950f, 0.330f, 0.070f}, 0.35f, 0.00f, {1.90f, 0.46f, 0.07f}};
    case SURF_ALPHA_CARD: return {{1.000f, 0.420f, 0.120f}, 0.50f, 0.00f, {1.30f, 0.34f, 0.06f}};
    case SURF_UNDERSUIT:  return {{0.210f, 0.070f, 0.055f}, 0.78f, 0.00f, {0.0f, 0.0f, 0.0f}};
    default:              return {{0.500f, 0.500f, 0.500f}, 0.60f, 0.00f, {0.0f, 0.0f, 0.0f}};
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

/* Beveled box: core box plus thin inset trim plates on +X/-X faces for visible panel breakup. */
static void push_plated_box(std::vector<SceneTri> &tris, Vec3 mn, Vec3 mx, SurfKind body, SurfKind plate, float uv_scale)
{
    push_box(tris, mn, mx, body, uv_scale);
    float inset_y = (mx.y - mn.y) * 0.18f;
    float inset_z = (mx.z - mn.z) * 0.18f;
    push_box(tris, v3(mx.x - 0.2f, mn.y + inset_y, mn.z + inset_z), v3(mx.x + 0.7f, mx.y - inset_y, mx.z - inset_z), plate, uv_scale);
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

static void build_showcase_rig(std::vector<SceneTri> &tris, const DfVpPose &pose, bool is_weapon_hint)
{
    const float bob = pose.bob;
    if (is_weapon_hint) {
        g_zone = ZONE_WEAPON;
        /* Plasma receiver, barrel shroud, polymer grip, emissive coils and optic card; the
         * whole weapon kicks back along -X by the timeline recoil curve. */
        const float k = -pose.recoil;
        push_plated_box(tris, v3(-26.0f + k, -5.5f, 24.0f + bob), v3(18.0f + k, 5.5f, 36.0f + bob), SURF_ARMOR, SURF_METAL_TRIM, 2.0f);
        push_box(tris, v3(18.0f + k, -3.2f, 27.5f + bob), v3(44.0f + k, 3.2f, 33.5f + bob), SURF_METAL_TRIM, 2.0f);
        push_box(tris, v3(-16.0f + k, -3.0f, 12.0f + bob), v3(-6.0f + k, 3.0f, 24.0f + bob), SURF_UNDERSUIT, 1.0f);
        push_box(tris, v3(-30.0f + k, -4.0f, 26.0f + bob), v3(-26.0f + k, 4.0f, 34.0f + bob), SURF_METAL_TRIM, 1.0f);
        push_box(tris, v3(-4.0f + k, -6.2f, 29.0f + bob), v3(16.0f + k, 6.2f, 32.5f + bob), SURF_EMISSIVE, 1.0f);
        push_box(tris, v3(24.0f + k, -3.8f, 29.5f + bob), v3(38.0f + k, 3.8f, 31.8f + bob), SURF_EMISSIVE, 1.0f);
        push_quad(tris,
                  v3(-8.0f + k, 0.0f, 36.5f + bob),
                  v3(6.0f + k, 0.0f, 36.5f + bob),
                  v3(6.0f + k, 0.0f, 46.5f + bob),
                  v3(-8.0f + k, 0.0f, 46.5f + bob),
                  SURF_ALPHA_CARD, true, 1.0f);
    } else {
        /* Articulated armored sentinel actor rig (Z = 0..76 units) */
        g_zone = ZONE_LEGS;
        push_plated_box(tris, v3(-6.0f, -13.0f, 0.0f), v3(7.0f, -4.5f, 20.0f), SURF_METAL_TRIM, SURF_ARMOR, 1.5f);
        push_plated_box(tris, v3(-6.0f,  4.5f, 0.0f), v3(7.0f, 13.0f, 20.0f), SURF_METAL_TRIM, SURF_ARMOR, 1.5f);
        push_box(tris, v3(-5.0f, -12.0f, 20.0f), v3(5.0f, -4.0f, 36.0f), SURF_UNDERSUIT, 1.5f);
        push_box(tris, v3(-5.0f,  4.0f, 20.0f), v3(5.0f, 12.0f, 36.0f), SURF_UNDERSUIT, 1.5f);
        push_plated_box(tris, v3(-4.5f, -12.5f, 24.0f), v3(6.2f, -3.5f, 31.0f), SURF_ARMOR, SURF_METAL_TRIM, 1.0f);
        push_plated_box(tris, v3(-4.5f,  3.5f, 24.0f), v3(6.2f, 12.5f, 31.0f), SURF_ARMOR, SURF_METAL_TRIM, 1.0f);

        g_zone = ZONE_TORSO;
        push_box(tris, v3(-7.0f, -11.5f, 34.0f), v3(7.0f, 11.5f, 42.0f), SURF_METAL_TRIM, 1.5f);
        push_plated_box(tris, v3(-9.5f, -14.5f, 42.0f + bob * 0.4f), v3(10.5f, 14.5f, 61.0f + bob * 0.4f), SURF_ARMOR, SURF_METAL_TRIM, 2.0f);
        push_box(tris, v3(10.0f, -4.5f, 48.5f + bob * 0.4f), v3(11.6f, 4.5f, 55.5f + bob * 0.4f), SURF_EMISSIVE, 1.0f);

        /* Right arm (-Y, weapon hand) swings forward/back with the timeline; left arm mirrors.
         * Shoulder plates swing at 35% so the articulation reads as a pivot at the shoulder. */
        const float sr = pose.arm_swing;
        const float sl = -pose.arm_swing;
        g_zone = ZONE_ARMS;
        push_plated_box(tris, v3(-8.5f + sr * 0.35f, -23.0f, 50.0f + bob * 0.5f), v3(8.5f + sr * 0.35f, -14.0f, 63.0f + bob * 0.5f), SURF_ARMOR, SURF_METAL_TRIM, 1.5f);
        push_plated_box(tris, v3(-8.5f + sl * 0.35f,  14.0f, 50.0f + bob * 0.5f), v3(8.5f + sl * 0.35f,  23.0f, 63.0f + bob * 0.5f), SURF_ARMOR, SURF_METAL_TRIM, 1.5f);
        push_box(tris, v3(-3.0f + sr * 0.7f, -21.0f, 40.0f + bob * 0.5f), v3(4.0f + sr * 0.7f, -16.0f, 50.0f + bob * 0.5f), SURF_UNDERSUIT, 1.0f);
        push_box(tris, v3(-3.0f + sl * 0.7f,  16.0f, 40.0f + bob * 0.5f), v3(4.0f + sl * 0.7f,  21.0f, 50.0f + bob * 0.5f), SURF_UNDERSUIT, 1.0f);
        push_box(tris, v3(-4.0f + sr, -22.0f, 34.0f + bob * 0.5f), v3(12.0f + sr, -15.5f, 41.0f + bob * 0.5f), SURF_METAL_TRIM, 1.5f);
        push_box(tris, v3(-4.0f + sl,  15.5f, 34.0f + bob * 0.5f), v3(8.0f + sl,  22.0f, 41.0f + bob * 0.5f), SURF_METAL_TRIM, 1.5f);

        g_zone = ZONE_HEAD;
        push_box(tris, v3(-3.0f, -4.0f, 61.0f + bob * 0.5f), v3(4.0f, 4.0f, 63.5f + bob * 0.5f), SURF_UNDERSUIT, 1.0f);
        push_plated_box(tris, v3(-6.5f, -6.5f, 63.0f + bob * 0.5f), v3(7.5f, 6.5f, 74.0f + bob * 0.5f), SURF_ARMOR, SURF_METAL_TRIM, 1.0f);
        push_box(tris, v3(7.4f, -5.0f, 66.0f + bob * 0.5f), v3(8.8f, 5.0f, 69.5f + bob * 0.5f), SURF_EMISSIVE, 1.0f);

        g_zone = ZONE_WEAPON;
        push_box(tris, v3(11.0f + sr, -19.5f, 36.0f + bob * 0.5f), v3(36.0f + sr, -17.5f, 40.0f + bob * 0.5f), SURF_EMISSIVE, 1.0f);
        push_quad(tris,
                  v3(13.0f + sr, -18.5f, 31.0f + bob * 0.5f),
                  v3(40.0f + sr, -18.5f, 31.0f + bob * 0.5f),
                  v3(40.0f + sr, -18.5f, 46.0f + bob * 0.5f),
                  v3(13.0f + sr, -18.5f, 46.0f + bob * 0.5f),
                  SURF_ALPHA_CARD, true, 1.0f);
    }

    g_zone = ZONE_NONE;
    /* Companion collision hull and walkable nav cells for the Collision and AI Nav passes */
    push_box(tris, v3(-18.0f, -24.0f, 0.0f), v3(22.0f, 24.0f, 76.0f), SURF_COLLISION_SOLID, 1.0f);
    push_quad(tris,
              v3(28.0f, -28.0f, 0.0f), v3(28.0f, 28.0f, 0.0f),
              v3(28.0f, 28.0f, 54.0f), v3(28.0f, -28.0f, 54.0f),
              SURF_COLLISION_GRATE, false, 2.0f);

    const float nav_z = 0.8f;
    push_quad(tris, v3(-64.0f, -64.0f, nav_z), v3(0.0f, -64.0f, nav_z), v3(0.0f, 0.0f, nav_z), v3(-64.0f, 0.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(0.0f, -64.0f, nav_z), v3(64.0f, -64.0f, nav_z), v3(64.0f, 0.0f, nav_z), v3(0.0f, 0.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(-64.0f, 0.0f, nav_z), v3(0.0f, 0.0f, nav_z), v3(0.0f, 64.0f, nav_z), v3(-64.0f, 64.0f, nav_z), SURF_NAVMESH, false, 1.0f);
    push_quad(tris, v3(0.0f, 0.0f, nav_z), v3(64.0f, 0.0f, nav_z), v3(64.0f, 64.0f, nav_z), v3(0.0f, 64.0f, nav_z), SURF_NAVMESH, false, 1.0f);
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
    lin = clampf(lin, 0.0f, 1.0f);
    return lin <= 0.0031308f ? lin * 12.92f : 1.055f * std::pow(lin, 1.0f / 2.4f) - 0.055f;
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

    /* Neutral dark-slate studio backdrop (lifted slightly in light theme for harmony) */
    float top[3], bot[3];
    if (sp.is_dark) {
        top[0] = 0.110f; top[1] = 0.122f; top[2] = 0.141f;   /* #1c1f24 */
        bot[0] = 0.078f; bot[1] = 0.086f; bot[2] = 0.102f;   /* #14161a */
    } else {
        top[0] = 0.165f; top[1] = 0.180f; top[2] = 0.204f;
        bot[0] = 0.110f; bot[1] = 0.122f; bot[2] = 0.141f;
    }
    if (sp.shade == 2) { /* Emissive pass: near-black stage to judge glow */
        top[0] = 0.035f; top[1] = 0.038f; top[2] = 0.045f;
        bot[0] = 0.020f; bot[1] = 0.022f; bot[2] = 0.026f;
    }

    const bool grid_on = (sp.overlays & DF_VP_OVERLAY_GRID) != 0;
    const bool lit_floor = (sp.shade == 0 || sp.shade == 6 || sp.shade == 8 || sp.shade == 9 || sp.shade == 7 || sp.shade == 1 || sp.shade == 5);
    const float fade_r = 300.0f;

    for (int y = 0; y < t.h; y++) {
        float ty = (float)y / (float)(t.h > 1 ? t.h - 1 : 1);
        float ndc_y = 1.0f - 2.0f * (((float)y + 0.5f) / (float)t.h);
        for (int x = 0; x < t.w; x++) {
            float ndc_x = 2.0f * (((float)x + 0.5f) / (float)t.w) - 1.0f;
            /* Backdrop gradient + soft center vignette lift */
            float vx = ndc_x * 0.75f, vy = ndc_y + 0.15f;
            float vig = clampf(1.0f - (vx * vx + vy * vy) * 0.45f, 0.0f, 1.0f);
            float c[3];
            for (int k = 0; k < 3; k++) c[k] = lerpf(top[k], bot[k], ty) + vig * 0.018f;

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
                        for (int k = 0; k < 3; k++) c[k] += 0.030f * fade;
                    }

                    /* Soft contact shadow under the subject */
                    float sx = (hit.x - sp.shadow_center.x) / sp.shadow_rx;
                    float sy = (hit.y - sp.shadow_center.y) / sp.shadow_ry;
                    float sd = sx * sx + sy * sy;
                    if (sd < 1.0f && sp.shade != 3 && sp.shade != 4) {
                        float sh = (1.0f - sd);
                        sh = sh * sh * 0.55f;
                        for (int k = 0; k < 3; k++) c[k] *= (1.0f - sh);
                    }

                    if (grid_on && w_fade > 0.002f) {
                        float footprint = (tt * px_angle) / std::max(std::fabs(dir.z), 0.06f);
                        footprint = std::max(footprint, 1e-3f);
                        auto line_cov = [&](float coord, float spacing, float width_px) {
                            float m = std::fmod(std::fabs(coord), spacing);
                            float d = std::min(m, spacing - m);
                            return clampf(1.0f - (d / footprint - width_px * 0.5f), 0.0f, 1.0f);
                        };
                        float minor = std::max(line_cov(hit.x, 16.0f, 1.0f * ss), line_cov(hit.y, 16.0f, 1.0f * ss));
                        float major = std::max(line_cov(hit.x, 64.0f, 1.3f * ss), line_cov(hit.y, 64.0f, 1.3f * ss));
                        /* Fade minor lines out when they get denser than ~5 px apart */
                        float density = clampf((16.0f / footprint - 5.0f * ss) / (6.0f * ss), 0.0f, 1.0f);
                        float gl = std::max(minor * 0.10f * density, major * 0.20f) * w_fade;
                        for (int k = 0; k < 3; k++) c[k] = lerpf(c[k], 0.62f, gl);

                        float ax = line_cov(hit.y, 1.0e6f, 1.6f * ss);
                        float ay = line_cov(hit.x, 1.0e6f, 1.6f * ss);
                        float axf = ax * 0.75f * fade;
                        float ayf = ay * 0.75f * fade;
                        if (axf > 0.0f) { c[0] = lerpf(c[0], 0.78f, axf); c[1] = lerpf(c[1], 0.26f, axf); c[2] = lerpf(c[2], 0.24f, axf); }
                        if (ayf > 0.0f) { c[0] = lerpf(c[0], 0.36f, ayf); c[1] = lerpf(c[1], 0.70f, ayf); c[2] = lerpf(c[2], 0.30f, ayf); }
                    }

                    ClipVert gp = project_point(vp, hit, t.w, t.h);
                    if (gp.valid) t.zbuf[(size_t)y * (size_t)t.w + (size_t)x] = gp.ndc_z;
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

static void render_scene_tris(Target &t, const Mat4 &vp, const StageParams &sp,
                              const std::vector<SceneTri> &tris)
{
    const int mode = sp.shade;
    const LightRig rig = studio_light_rig();

    for (const SceneTri &tri : tris) {
        bool is_helper = (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE || tri.kind == SURF_NAVMESH);
        if (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE) {
            if (mode != 3) continue;
        } else if (tri.kind == SURF_NAVMESH) {
            if (mode != 4) continue;
        }

        ClipVert c0 = project_point(vp, tri.p0, t.w, t.h);
        ClipVert c1 = project_point(vp, tri.p1, t.w, t.h);
        ClipVert c2 = project_point(vp, tri.p2, t.w, t.h);
        if (!c0.valid || !c1.valid || !c2.valid) continue;

        float area = (c1.sx - c0.sx) * (c2.sy - c0.sy) - (c1.sy - c0.sy) * (c2.sx - c0.sx);
        if (std::fabs(area) < 0.25f) continue;
        bool is_backface = (area > 0.0f);
        if (is_backface && tri.single_sided && mode != 1 && mode != 5) {
            continue;
        }

        Vec3 wn = v3_norm(v3_cross(v3_sub(tri.p1, tri.p0), v3_sub(tri.p2, tri.p0)));
        if (is_backface) wn = v3_mul(wn, -1.0f);
        Material mat = material_for(tri.kind);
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
                float u = tri.u0 * pw0 + tri.u1 * pw1 + tri.u2 * pw2;
                float v = tri.v0 * pw0 + tri.v1 * pw1 + tri.v2 * pw2;

                bool card_cut = false;
                if (tri.kind == SURF_ALPHA_CARD) {
                    float cx = u - 0.5f, cy = v - 0.5f;
                    card_cut = (std::sqrt(cx * cx + cy * cy) > 0.36f);
                }

                float out[3] = {0.5f, 0.5f, 0.5f};
                float alpha = 1.0f;

                if (mode == 0) { /* Lit PBR */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    Vec3 wp = v3_add(v3_add(v3_mul(tri.p0, pw0), v3_mul(tri.p1, pw1)), v3_mul(tri.p2, pw2));
                    Vec3 view = v3_norm(v3_sub(sp.eye, wp));
                    shade_lit(mat, wn, view, rig, out);
                    if (tri.kind == SURF_ALPHA_CARD) {
                        float cx = u - 0.5f, cy = v - 0.5f;
                        alpha = clampf(1.0f - std::sqrt(cx * cx + cy * cy) / 0.36f, 0.0f, 1.0f) * 0.85f + 0.15f;
                    }
                } else if (mode == 6) { /* Base Color */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    for (int k = 0; k < 3; k++) out[k] = to_srgb(mat.albedo[k]);
                } else if (mode == 7) { /* World Normals */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    out[0] = wn.x * 0.5f + 0.5f;
                    out[1] = wn.y * 0.5f + 0.5f;
                    out[2] = wn.z * 0.5f + 0.5f;
                } else if (mode == 8) { /* Roughness */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    float rv = mat.rough * (0.85f + 0.15f * ndotl_key);
                    out[0] = out[1] = out[2] = rv;
                } else if (mode == 9) { /* Hit Zones */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    float zc[3];
                    zone_color(tri.zone, zc);
                    float sh = 0.55f + 0.45f * ndotl_key;
                    for (int k = 0; k < 3; k++) out[k] = zc[k] * sh;
                } else if (mode == 1) { /* Alpha & Backface */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) {
                        out[0] = 1.0f; out[1] = 0.16f; out[2] = 0.62f;
                    } else if (is_backface && tri.single_sided) {
                        int chk = (((px >> 2) ^ (py >> 2)) & 1);
                        out[0] = chk ? 0.13f : 0.07f;
                        out[1] = chk ? 0.84f : 0.47f;
                        out[2] = chk ? 1.00f : 0.61f;
                    } else {
                        float clay = 0.33f + ndotl_key * 0.30f;
                        out[0] = out[1] = out[2] = clay;
                    }
                } else if (mode == 2) { /* Emissive HDR */
                    if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                    if (tri.kind == SURF_EMISSIVE || tri.kind == SURF_ALPHA_CARD) {
                        for (int k = 0; k < 3; k++) out[k] = to_srgb(aces_tonemap(mat.emissive[k] * 1.6f));
                    } else {
                        out[0] = 0.05f; out[1] = 0.055f; out[2] = 0.07f;
                    }
                } else if (mode == 3) { /* Collision */
                    if (tri.kind == SURF_COLLISION_SOLID) {
                        out[0] = 0.88f; out[1] = 0.27f; out[2] = 0.24f; alpha = 0.40f;
                    } else if (tri.kind == SURF_COLLISION_GRATE) {
                        int stripe = ((px + py) >> 2) & 1;
                        out[0] = 0.18f; out[1] = stripe ? 0.85f : 0.59f; out[2] = 0.94f; alpha = 0.52f;
                    } else {
                        if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
                        float ghost = 0.26f + ndotl_key * 0.22f;
                        out[0] = out[1] = out[2] = ghost;
                    }
                } else if (mode == 4) { /* AI Nav */
                    if (tri.kind == SURF_NAVMESH) {
                        float edge = std::min({w0, w1, w2});
                        if (edge < 0.03f) { out[0] = 0.45f; out[1] = 0.97f; out[2] = 0.66f; alpha = 0.92f; }
                        else { out[0] = 0.19f; out[1] = 0.74f; out[2] = 0.42f; alpha = 0.50f; }
                    } else {
                        if (tri.kind == SURF_ALPHA_CARD && card_cut) continue;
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
    float p = std::fmod(time_s * 2.2f / 6.2831853f, 1.0f);
    if (p < 0.0f) p += 1.0f;
    return df_ui_viewport_pose_at(p, weapon, false);
}

static int build_scene(DfUiApp *app, const std::string &target_asset, float time_s,
                       std::vector<SceneTri> &tris, Vec3 &bounds_min, Vec3 &bounds_max,
                       bool &weapon_hint, DfVpPose &out_pose)
{
    tris.clear();
    tris.reserve(512);
    bounds_min = {-23.0f, -23.0f, 0.0f};
    bounds_max = {40.0f, 23.0f, 74.0f};
    bool loaded_custom = false;
    if (app && !app->active_mod_dir.empty() && target_asset.size() > 4 &&
        _stricmp(target_asset.c_str() + target_asset.size() - 4, ".obj") == 0) {
        loaded_custom = try_load_obj_tris(df_ui_join_path(app->active_mod_dir, target_asset), tris, bounds_min, bounds_max);
    }
    weapon_hint = (target_asset.find("weapon") != std::string::npos);
    out_pose = resolve_pose(app, time_s, weapon_hint);
    if (!loaded_custom) {
        build_showcase_rig(tris, out_pose, weapon_hint);
        if (weapon_hint) {
            bounds_min = {-30.0f, -6.5f, 12.0f};
            bounds_max = {44.0f, 6.5f, 47.0f};
        }
    }
    return (int)tris.size();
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

static void render_studio_stage(DfUiApp *app, const std::string &target_asset,
                                const df_viewport_camera_t &cam, int shade, unsigned overlays,
                                bool include_scene, int w, int h, uint8_t *rgba,
                                DfViewportStats *out_stats)
{
    StageParams sp;
    sp.is_dark = !(app && app->current_theme == "light");
    sp.shade = shade;
    sp.overlays = overlays;
    const StageCam sc = resolve_stage_cam(cam);
    sp.eye = sc.eye;
    sp.tgt = sc.tgt;
    sp.fov = sc.fov;
    sp.time_s = cam.time_s;

    std::vector<SceneTri> tris;
    Vec3 bmin, bmax;
    bool weapon_hint = false;
    DfVpPose pose;
    build_scene(app, target_asset, cam.time_s, tris, bmin, bmax, weapon_hint, pose);
    sp.emissive_gain = pose.emissive_gain;
    if (app) df_ui_viewport_ensure_gizmos(app, target_asset);
    sp.shadow_center = {(bmin.x + bmax.x) * 0.5f + 2.0f, (bmin.y + bmax.y) * 0.5f - 1.5f, 0.0f};
    sp.shadow_rx = std::max(8.0f, (bmax.x - bmin.x) * 0.55f);
    sp.shadow_ry = std::max(8.0f, (bmax.y - bmin.y) * 0.60f);
    if (weapon_hint) {
        sp.shadow_rx *= 0.9f;
        sp.shadow_ry = std::max(6.0f, sp.shadow_ry * 1.4f);
    }

    const int ss = ((size_t)w * (size_t)h <= 1100000u) ? 2 : 1;
    Target t;
    t.init(w * ss, h * ss);

    Mat4 vp = stage_view_proj(sc, w, h);

    render_stage_background(t, vp, sp, (float)ss);

    if (include_scene) {
        render_scene_tris(t, vp, sp, tris);

        if (overlays & DF_VP_OVERLAY_GRID) {
            draw_line_3d(t, vp, v3(0.0f, 0.0f, 0.0f), v3(0.0f, 0.0f, std::max(24.0f, bmax.z * 0.35f)),
                         0.36f, 0.58f, 0.98f, 0.85f, ss + 1, true);
        }
        if (overlays & DF_VP_OVERLAY_WIRE) {
            render_wire_overlay(t, vp, tris, ss);
        }
        render_gizmo_layer(t, vp, sc, cam, h, (float)ss, app, overlays, shade, bmin, bmax);
    }

    render_orientation_gizmo(t, sp, (float)ss);
    downsample_to_rgba(t, ss, w, h, rgba);

    if (out_stats) {
        int mesh_tris = 0;
        bool kinds[8] = {false, false, false, false, false, false, false, false};
        for (const SceneTri &tri : tris) {
            if (tri.kind == SURF_COLLISION_SOLID || tri.kind == SURF_COLLISION_GRATE || tri.kind == SURF_NAVMESH) continue;
            mesh_tris++;
            if ((int)tri.kind >= 0 && (int)tri.kind < 8) kinds[(int)tri.kind] = true;
        }
        int surfaces = 0;
        for (bool k : kinds) if (k) surfaces++;
        out_stats->tris = include_scene ? mesh_tris : 0;
        out_stats->surfaces = include_scene ? surfaces : 0;
    }
}

/* Draws the gizmo layer over an already composited RGBA8 frame (cooked D3D11 path). */
static void composite_gizmos_over_rgba(DfUiApp *app, const std::string &target_asset,
                                       const df_viewport_camera_t &cam, int shade, unsigned overlays,
                                       int w, int h, std::vector<uint8_t> &rgba)
{
    const size_t px_count = (size_t)w * (size_t)h;
    if (rgba.size() < px_count * 4u) return;
    Target t;
    t.init(w, h);
    const float inv = 1.0f / 255.0f;
    for (size_t p = 0; p < px_count; p++) {
        t.col[p * 3u + 0u] = (float)rgba[p * 4u + 0u] * inv;
        t.col[p * 3u + 1u] = (float)rgba[p * 4u + 1u] * inv;
        t.col[p * 3u + 2u] = (float)rgba[p * 4u + 2u] * inv;
    }
    const bool weapon = (target_asset.find("weapon") != std::string::npos);
    Vec3 bmin = weapon ? v3(-30.0f, -6.5f, 12.0f) : v3(-23.0f, -23.0f, 0.0f);
    Vec3 bmax = weapon ? v3(44.0f, 6.5f, 47.0f) : v3(40.0f, 23.0f, 74.0f);
    const StageCam sc = resolve_stage_cam(cam);
    const Mat4 vp = stage_view_proj(sc, w, h);
    render_gizmo_layer(t, vp, sc, cam, h, 1.0f, app, overlays, shade, bmin, bmax);
    for (size_t p = 0; p < px_count; p++) {
        for (int k = 0; k < 3; k++) {
            rgba[p * 4u + (size_t)k] = (uint8_t)clampf(t.col[p * 3u + (size_t)k] * 255.0f + 0.5f, 0.0f, 255.0f);
        }
        rgba[p * 4u + 3u] = 255;
    }
}

/* True when the GPU frame carries real shaded content rather than a flat unlit placeholder. */
static bool gpu_frame_is_meaningful(const std::vector<uint8_t> &rgba, int w, int h)
{
    const size_t px_count = (size_t)w * (size_t)h;
    if (px_count < 16u || rgba.size() < px_count * 4u) return false;
    std::vector<unsigned char> seen(4096u, 0u);
    int distinct = 0;
    size_t step = std::max<size_t>(1u, px_count / 20000u);
    for (size_t p = 0; p < px_count; p += step) {
        const uint8_t *c = &rgba[p * 4u];
        int key = ((c[0] >> 4) << 8) | ((c[1] >> 4) << 4) | (c[2] >> 4);
        if (!seen[key]) {
            seen[key] = true;
            if (++distinct >= 40) return true;
        }
    }
    return false;
}

} /* namespace */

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
    if (out_stats) { out_stats->tris = 0; out_stats->surfaces = 0; }

    const size_t byte_len = (size_t)width * (size_t)height * 4u;
    out_rgba.assign(byte_len, 0u);

    /* Extended passes (Base Color, Normals, Roughness, Hit Zones) are studio-stage only. */
    if (shade_mode <= 5) {
        df_diag_list_t vdiags;
        df_diag_list_init(&vdiags);
        const char *mod_dir = (app && !app->active_mod_dir.empty()) ? app->active_mod_dir.c_str() : "";
        const char *asset_c = target_asset.empty() ? nullptr : target_asset.c_str();
        df_viewport_camera_t gcam = cam;
        gcam.debug_mode = (df_view_debug_mode_t)shade_mode;

        int ok = df_render_viewport_rgba(app ? &app->render_ctx : nullptr,
                                         app ? &app->core : nullptr,
                                         mod_dir, asset_c, &gcam,
                                         width, height, out_rgba.data(), &vdiags);
        df_diag_list_free(&vdiags);

        if (ok != 0 && gpu_frame_is_meaningful(out_rgba, width, height)) {
            /* Composite the studio stage behind the GPU subject wherever the GPU cleared. */
            std::vector<uint8_t> stage(byte_len, 0u);
            render_studio_stage(app, target_asset, cam, shade_mode, overlay_flags, false,
                                width, height, stage.data(), nullptr);
            const uint8_t *clear = out_rgba.data();
            uint8_t cr = clear[0], cg = clear[1], cb = clear[2];
            for (size_t p = 0; p < (size_t)width * (size_t)height; p++) {
                uint8_t *d = &out_rgba[p * 4u];
                if (std::abs((int)d[0] - (int)cr) <= 2 && std::abs((int)d[1] - (int)cg) <= 2 &&
                    std::abs((int)d[2] - (int)cb) <= 2) {
                    std::memcpy(d, &stage[p * 4u], 4u);
                }
                d[3] = 255;
            }
            /* Spatial gizmos stay interactive over cooked GPU frames too. */
            if (app && (overlay_flags & (DF_VP_OVERLAY_BOUNDS | DF_VP_OVERLAY_SOCKETS)) != 0u) {
                df_ui_viewport_ensure_gizmos(app, target_asset);
                composite_gizmos_over_rgba(app, target_asset, cam, shade_mode, overlay_flags, width, height, out_rgba);
            }
            out_source = "d3d11";
            return true;
        }
    }

    render_studio_stage(app, target_asset, cam, shade_mode, overlay_flags, true,
                        width, height, out_rgba.data(), out_stats);
    out_source = "studio_preview";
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
    if (target_asset.find("weapon") != std::string::npos) {
        push_gizmo(out, "socket", "muzzle", 44.0f, 0.0f, 30.5f);
        push_gizmo(out, "socket", "fx_hand_r", -11.0f, 0.0f, 16.0f);
        push_gizmo(out, "weapon_sight", "ads_offset", -1.0f, 0.0f, 41.5f);
        push_gizmo(out, "editor_bounds", "bounds", -30.0f, -6.5f, 12.0f, 0.0f, 44.0f, 6.5f, 47.0f);
        return;
    }
    if (asset_is_room(target_asset)) {
        push_gizmo(out, "room_anchor", "door_north", 0.0f, 64.0f, 0.0f);
        push_gizmo(out, "room_anchor", "door_south", 0.0f, -64.0f, 0.0f);
        push_gizmo(out, "editor_bounds", "bounds", -64.0f, -64.0f, 0.0f, 0.0f, 64.0f, 64.0f, 96.0f);
        return;
    }
    push_gizmo(out, "socket", "fx_hand_r", 12.0f, -18.5f, 37.5f);
    push_gizmo(out, "socket", "muzzle", 36.0f, -18.5f, 38.0f);
    push_gizmo(out, "wound_sphere", "head_weakpoint", 0.5f, 0.0f, 68.5f, 8.0f);
    push_gizmo(out, "editor_bounds", "bounds", -23.0f, -23.0f, 0.0f, 0.0f, 40.0f, 23.0f, 74.0f);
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

void df_ui_viewport_set_frame(DfUiApp *app, int frame, int total_frames)
{
    if (!app) return;
    int total = std::clamp(total_frames, 0, 1000000);
    app->vp_total_frames = total;
    app->vp_frame = (total > 0) ? std::clamp(frame, 0, total) : 0;
}
