/* lgt_shadow_audit.cpp -- 4-class light mobility accounting, worst-case 90-degree
 * camera frustum shadow-slice auditor (160 safe / 256 retail / 819 GL / 1024 VK),
 * and DOOM 2016 world_irradiance RGBA8 HDR codec. Pure 7-bit ASCII.
 */
#include "lgt_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace {

using namespace df_lgt;

uint32_t light_runtime_shadow_slices(const df_authored_light_t &lt) {
    if (lt.mobility == DF_LIGHT_MOB_STATIC ||
        lt.mobility == DF_LIGHT_MOB_STATIONARY_UNSHADOWED) {
        return 0u;
    }
    if (lt.cast_shadows == 0) {
        return 0u;
    }
    switch (lt.shape) {
    case DF_LIGHT_SHAPE_POINT:
        return 6u;
    case DF_LIGHT_SHAPE_SPOT:
    case DF_LIGHT_SHAPE_SUN:
        return 1u;
    case DF_LIGHT_SHAPE_SKY:
    default:
        return 0u;
    }
}

struct Frustum90 {
    Vec3 eye;
    Vec3 fwd;
    Vec3 planes[4]; /* Inward unit normals for 90x90 deg FOV side planes */
};

Frustum90 make_frustum_90(const Vec3 &eye, const Vec3 &fwd_raw) {
    Frustum90 f;
    f.eye = eye;
    f.fwd = normalize3(fwd_raw, Vec3(1.0f, 0.0f, 0.0f));
    Vec3 world_up = (std::fabs(f.fwd.z) < 0.95f) ? Vec3(0.0f, 0.0f, 1.0f) : Vec3(0.0f, 1.0f, 0.0f);
    Vec3 right = normalize3(cross3(f.fwd, world_up), Vec3(0.0f, -1.0f, 0.0f));
    Vec3 up = normalize3(cross3(right, f.fwd), Vec3(0.0f, 0.0f, 1.0f));

    constexpr float kInvSqrt2 = 0.7071067811865475244f;
    f.planes[0] = (f.fwd + right) * kInvSqrt2; /* Left   */
    f.planes[1] = (f.fwd - right) * kInvSqrt2; /* Right  */
    f.planes[2] = (f.fwd + up) * kInvSqrt2;    /* Bottom */
    f.planes[3] = (f.fwd - up) * kInvSqrt2;    /* Top    */
    return f;
}

bool sphere_intersects_frustum90(const Frustum90 &f, const Vec3 &center, float radius) {
    Vec3 rel = center - f.eye;
    float d_fwd = dot3(rel, f.fwd);
    if (d_fwd < -radius) {
        return false;
    }
    for (int p = 0; p < 4; ++p) {
        if (dot3(rel, f.planes[p]) < -radius) {
            return false;
        }
    }
    return true;
}

} /* namespace */

extern "C" void df_encode_irradiance_rgba8(const float linear_rgb[3], uint8_t out_rgba[4]) {
    if (!out_rgba) return;
    if (!linear_rgb) {
        out_rgba[0] = out_rgba[1] = out_rgba[2] = out_rgba[3] = 0u;
        return;
    }
    float r = (std::isfinite(linear_rgb[0]) && linear_rgb[0] > 0.0f) ? linear_rgb[0] : 0.0f;
    float g = (std::isfinite(linear_rgb[1]) && linear_rgb[1] > 0.0f) ? linear_rgb[1] : 0.0f;
    float b = (std::isfinite(linear_rgb[2]) && linear_rgb[2] > 0.0f) ? linear_rgb[2] : 0.0f;
    float peak = r;
    if (g > peak) peak = g;
    if (b > peak) peak = b;
    if (peak <= 1e-7f) {
        out_rgba[0] = out_rgba[1] = out_rgba[2] = out_rgba[3] = 0u;
        return;
    }
    if (peak > 4.0f) peak = 4.0f;
    float amp = std::sqrt(peak) * 0.5f;
    if (amp < (1.0f / 255.0f)) amp = 1.0f / 255.0f;
    if (amp > 1.0f) amp = 1.0f;
    uint8_t a8 = static_cast<uint8_t>(std::lround(amp * 255.0f));
    if (a8 == 0u) a8 = 1u;
    float actual_scale = (static_cast<float>(a8) / 255.0f) * 2.0f;
    float inv_sq = 1.0f / (actual_scale * actual_scale);
    float c[3] = { r * inv_sq, g * inv_sq, b * inv_sq };
    for (int i = 0; i < 3; ++i) {
        float clamped = c[i] > 1.0f ? 1.0f : (c[i] < 0.0f ? 0.0f : c[i]);
        float s = std::sqrt(clamped);
        int q = static_cast<int>(std::lround(s * 255.0f));
        out_rgba[i] = static_cast<uint8_t>(q < 0 ? 0 : (q > 255 ? 255 : q));
    }
    out_rgba[3] = a8;
}

extern "C" void df_decode_irradiance_rgba8(const uint8_t rgba[4], float out_linear_rgb[3]) {
    if (!out_linear_rgb) return;
    if (!rgba || rgba[3] == 0u) {
        out_linear_rgb[0] = out_linear_rgb[1] = out_linear_rgb[2] = 0.0f;
        return;
    }
    float a = (static_cast<float>(rgba[3]) / 255.0f) * 2.0f;
    float scale = a * a;
    for (int i = 0; i < 3; ++i) {
        float c = static_cast<float>(rgba[i]) / 255.0f;
        out_linear_rgb[i] = c * c * scale;
    }
}

extern "C" int df_audit_shadow_frustums(const float room_bounds[6],
                                        const df_authored_light_t *lights, size_t light_count,
                                        df_shadow_audit_report_t *out_report, df_diag_list_t *diags) {
    df_shadow_audit_report_t rep;
    std::memset(&rep, 0, sizeof(rep));
    rep.ok = 1;
    rep.recommended_max_slices = 160u;
    rep.offending_light_index = -1;

    if (light_count > 0u && !lights) {
        df_diag_add(diags, 5, DF_SEV_ERROR, "LGT_SHADOW_AUDIT_NULL", "", 0,
                    "df_audit_shadow_frustums received NULL lights array with non-zero light_count.");
        rep.ok = 0;
        if (out_report) *out_report = rep;
        return 0;
    }

    rep.total_authored_lights = static_cast<uint32_t>(light_count);

    struct ShadowEntry {
        size_t orig_index;
        Vec3 pos;
        float radius;
        uint32_t slices;
        float priority_score;
        bool infinite_reach;
    };
    std::vector<ShadowEntry> shadow_lights;
    shadow_lights.reserve(light_count);

    for (size_t i = 0; i < light_count; ++i) {
        const df_authored_light_t &lt = lights[i];
        if (lt.mobility != DF_LIGHT_MOB_STATIC) {
            rep.runtime_entity_lights++;
        }
        uint32_t slices = light_runtime_shadow_slices(lt);
        if (slices > 0u) {
            rep.shadow_casting_lights++;
            rep.total_shadow_slices += slices;

            ShadowEntry se;
            se.orig_index = i;
            se.pos = Vec3::from_arr(lt.pos);
            se.radius = (std::isfinite(lt.radius) && lt.radius > 1.0f) ? lt.radius : 512.0f;
            se.slices = slices;
            se.infinite_reach = (lt.shape == DF_LIGHT_SHAPE_SUN);
            float lum = std::max(0.01f, luminance(sanitize_hdr(Vec3::from_arr(lt.color_rgb))));
            /* Prefer 6-slice point lights with wide radius for 1-click static/spot auto-fix. */
            se.priority_score = static_cast<float>(slices * 10000u) + se.radius + lum;
            shadow_lights.push_back(se);
        }
    }

    if (shadow_lights.empty()) {
        if (out_report) *out_report = rep;
        return 1;
    }

    float b[6] = { -512.0f, -512.0f, 0.0f, 512.0f, 512.0f, 256.0f };
    if (room_bounds &&
        std::isfinite(room_bounds[0]) && std::isfinite(room_bounds[3]) &&
        room_bounds[3] > room_bounds[0] &&
        room_bounds[4] > room_bounds[1] &&
        room_bounds[5] >= room_bounds[2]) {
        std::memcpy(b, room_bounds, sizeof(b));
        if (b[5] - b[2] < 16.0f) b[5] = b[2] + 128.0f;
    } else {
        b[0] = b[1] = b[2] = 1e30f;
        b[3] = b[4] = b[5] = -1e30f;
        for (const ShadowEntry &se : shadow_lights) {
            for (int a = 0; a < 3; ++a) {
                if (se.pos[a] - se.radius < b[a]) b[a] = se.pos[a] - se.radius;
                if (se.pos[a] + se.radius > b[a + 3]) b[a + 3] = se.pos[a] + se.radius;
            }
        }
    }

    /* 8 horizontal/vertical 90-degree camera frustum directions (+ 2 diagonal pair completions = 10
     * covering all 8 horizontal 45-deg yaw sectors AND +Z/-Z vertical shafts). */
    static const Vec3 kViewDirs[10] = {
        Vec3( 1.0f,  0.0f,  0.0f),
        Vec3(-1.0f,  0.0f,  0.0f),
        Vec3( 0.0f,  1.0f,  0.0f),
        Vec3( 0.0f, -1.0f,  0.0f),
        Vec3( 0.70710678f,  0.70710678f, 0.0f),
        Vec3(-0.70710678f,  0.70710678f, 0.0f),
        Vec3(-0.70710678f, -0.70710678f, 0.0f),
        Vec3( 0.70710678f, -0.70710678f, 0.0f),
        Vec3( 0.0f,  0.0f,  1.0f),
        Vec3( 0.0f,  0.0f, -1.0f)
    };

    static const float kGridT5[5] = { 0.02f, 0.25f, 0.50f, 0.75f, 0.98f };
    static const float kGridTz[3] = { 0.15f, 0.50f, 0.85f };

    uint32_t worst_slices = 0u;
    int worst_offender = -1;
    float worst_offender_score = -1.0f;

    for (int iz = 0; iz < 3; ++iz) {
        float pz = b[2] + kGridTz[iz] * (b[5] - b[2]);
        for (int iy = 0; iy < 5; ++iy) {
            float py = b[1] + kGridT5[iy] * (b[4] - b[1]);
            for (int ix = 0; ix < 5; ++ix) {
                float px = b[0] + kGridT5[ix] * (b[3] - b[0]);
                Vec3 eye(px, py, pz);

                for (int d = 0; d < 10; ++d) {
                    Frustum90 fr = make_frustum_90(eye, kViewDirs[d]);
                    uint32_t cur_slices = 0u;
                    int cur_best_idx = -1;
                    float cur_best_score = -1.0f;

                    for (const ShadowEntry &se : shadow_lights) {
                        if (se.infinite_reach || sphere_intersects_frustum90(fr, se.pos, se.radius)) {
                            cur_slices += se.slices;
                            if (se.priority_score > cur_best_score) {
                                cur_best_score = se.priority_score;
                                cur_best_idx = static_cast<int>(se.orig_index);
                            }
                        }
                    }

                    if (cur_slices > worst_slices ||
                        (cur_slices == worst_slices && cur_best_score > worst_offender_score)) {
                        worst_slices = cur_slices;
                        worst_offender = cur_best_idx;
                        worst_offender_score = cur_best_score;
                    }
                }
            }
        }
    }

    rep.worst_frustum_slices = worst_slices;
    rep.exceeds_safe_160 = (worst_slices > 160u) ? 1 : 0;
    rep.exceeds_default_256 = (worst_slices > 256u) ? 1 : 0;
    rep.exceeds_gl_819 = (worst_slices > 819u) ? 1 : 0;
    rep.exceeds_vk_1024 = (worst_slices > 1024u) ? 1 : 0;

    if (rep.exceeds_safe_160) {
        rep.ok = 0;
        rep.offending_light_index = worst_offender;

        const char *off_name = (worst_offender >= 0 && lights[worst_offender].name[0])
                             ? lights[worst_offender].name
                             : "light";
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "Worst-case camera frustum sees %u shadow slices (safe target <= 160, retail default 256, OpenGL ext 819, Vulkan ext 1024); highest-cost visible light is [%d] '%s'.",
                      rep.worst_frustum_slices,
                      rep.offending_light_index,
                      off_name);
        df_diag_add_fix(diags,
                        5,
                        DF_SEV_WARNING,
                        "LGT_SHADOW_SLICE_BUDGET",
                        off_name,
                        rep.offending_light_index >= 0 ? rep.offending_light_index : 0,
                        msg,
                        "convert_light_mobility",
                        off_name,
                        "mobility",
                        "static",
                        "Convert 6-slice shadow-casting point fill lights to static baked GI or 1-slice spotLights so worst-case frustum stays <= 160 slices.");
    }

    if (out_report) *out_report = rep;
    return 1;
}
