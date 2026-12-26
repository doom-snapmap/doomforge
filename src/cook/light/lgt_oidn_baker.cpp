/* lgt_oidn_baker.cpp -- Scaffold owned by Phase 4 p4-oidn-lighting. Pure 7-bit ASCII. */
#include "df_light_ext.h"
#include <cmath>
#include <cstring>

extern "C" void df_encode_irradiance_rgba8(const float linear_rgb[3], uint8_t out_rgba[4])
{
    if (!out_rgba) return;
    if (!linear_rgb) {
        out_rgba[0] = out_rgba[1] = out_rgba[2] = out_rgba[3] = 0u;
        return;
    }
    float r = linear_rgb[0] > 0.0f ? linear_rgb[0] : 0.0f;
    float g = linear_rgb[1] > 0.0f ? linear_rgb[1] : 0.0f;
    float b = linear_rgb[2] > 0.0f ? linear_rgb[2] : 0.0f;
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
    uint8_t a8 = (uint8_t)std::lround(amp * 255.0f);
    if (a8 == 0u) a8 = 1u;
    float actual_scale = ((float)a8 / 255.0f) * 2.0f;
    float inv_sq = 1.0f / (actual_scale * actual_scale);
    float c[3] = { r * inv_sq, g * inv_sq, b * inv_sq };
    for (int i = 0; i < 3; ++i) {
        float s = std::sqrt(c[i] > 1.0f ? 1.0f : (c[i] < 0.0f ? 0.0f : c[i]));
        int q = (int)std::lround(s * 255.0f);
        out_rgba[i] = (uint8_t)(q < 0 ? 0 : (q > 255 ? 255 : q));
    }
    out_rgba[3] = a8;
}

extern "C" void df_decode_irradiance_rgba8(const uint8_t rgba[4], float out_linear_rgb[3])
{
    if (!out_linear_rgb) return;
    if (!rgba || rgba[3] == 0u) {
        out_linear_rgb[0] = out_linear_rgb[1] = out_linear_rgb[2] = 0.0f;
        return;
    }
    float a = ((float)rgba[3] / 255.0f) * 2.0f;
    float scale = a * a;
    for (int i = 0; i < 3; ++i) {
        float c = (float)rgba[i] / 255.0f;
        out_linear_rgb[i] = c * c * scale;
    }
}

extern "C" int df_audit_shadow_frustums(const float room_bounds[6],
                                        const df_authored_light_t *lights, size_t light_count,
                                        df_shadow_audit_report_t *out_report, df_diag_list_t *diags)
{
    (void)room_bounds; (void)lights; (void)light_count; (void)diags;
    if (out_report) {
        std::memset(out_report, 0, sizeof(*out_report));
        out_report->ok = 1;
        out_report->recommended_max_slices = 160u;
        out_report->offending_light_index = -1;
    }
    return 1;
}

extern "C" int df_denoise_hdr_oidn_or_svgf(int width, int height,
                                           const float *noisy_hdr_rgb,
                                           const float *albedo_rgb,
                                           const float *world_norm_xyz,
                                           int prefer_oidn,
                                           float *out_denoised_rgb,
                                           int *out_used_oidn,
                                           df_diag_list_t *diags)
{
    (void)albedo_rgb; (void)world_norm_xyz; (void)prefer_oidn; (void)diags;
    if (out_used_oidn) *out_used_oidn = 0;
    if (width <= 0 || height <= 0 || !noisy_hdr_rgb || !out_denoised_rgb) return 0;
    std::memcpy(out_denoised_rgb, noisy_hdr_rgb, (size_t)width * (size_t)height * 3u * sizeof(float));
    return 1;
}

extern "C" int df_bake_world_lighting(const df_bake_world_light_req_t *req,
                                      df_bake_world_light_report_t *out_report,
                                      df_diag_list_t *diags)
{
    (void)req; (void)diags;
    if (out_report) {
        std::memset(out_report, 0, sizeof(*out_report));
        out_report->ok = 1;
        out_report->shadow_audit.ok = 1;
        out_report->shadow_audit.recommended_max_slices = 160u;
        out_report->shadow_audit.offending_light_index = -1;
    }
    return 1;
}
