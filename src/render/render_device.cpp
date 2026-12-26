/* render_device.cpp -- Swapchainless D3D11 + automatic WARP device manager,
 * HLSL SM5 shader cache (calling df_shader_compile_sm5 with internal fallback
 * while rp_hlsl_compile.cpp is stubbed), GPU buffer/texture cache, multi-viewport
 * pass executor, and df_render_viewport_rgba implementation.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "render_internal.h"
#include "stb/stb_image_write.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace df_render {

/* --------------------------------------------------------------------------
 * Matrix & Projection Utilities (Row-Major Column-Vector: v' = M * v)
 * -------------------------------------------------------------------------- */

void mat4_identity(float out[16])
{
    std::memset(out, 0, 16 * sizeof(float));
    out[0] = out[5] = out[10] = out[15] = 1.0f;
}

void mat4_mul(const float a[16], const float b[16], float out[16])
{
    float r[16];
    for (int row = 0; row < 4; ++row) {
        for (int col = 0; col < 4; ++col) {
            r[row * 4 + col] =
                a[row * 4 + 0] * b[0 * 4 + col] +
                a[row * 4 + 1] * b[1 * 4 + col] +
                a[row * 4 + 2] * b[2 * 4 + col] +
                a[row * 4 + 3] * b[3 * 4 + col];
        }
    }
    std::memcpy(out, r, sizeof(r));
}

bool mat4_invert(const float m[16], float inv_out[16])
{
    double a[16], inv[16];
    for (int i = 0; i < 16; ++i) a[i] = static_cast<double>(m[i]);

    inv[0]  =  a[5]*a[10]*a[15] - a[5]*a[11]*a[14] - a[9]*a[6]*a[15] + a[9]*a[7]*a[14] + a[13]*a[6]*a[11] - a[13]*a[7]*a[10];
    inv[4]  = -a[4]*a[10]*a[15] + a[4]*a[11]*a[14] + a[8]*a[6]*a[15] - a[8]*a[7]*a[14] - a[12]*a[6]*a[11] + a[12]*a[7]*a[10];
    inv[8]  =  a[4]*a[9]*a[15]  - a[4]*a[11]*a[13] - a[8]*a[5]*a[15] + a[8]*a[7]*a[13] + a[12]*a[5]*a[11] - a[12]*a[7]*a[9];
    inv[12] = -a[4]*a[9]*a[14]  + a[4]*a[10]*a[13] + a[8]*a[5]*a[14] - a[8]*a[6]*a[13] - a[12]*a[5]*a[10] + a[12]*a[6]*a[9];

    inv[1]  = -a[1]*a[10]*a[15] + a[1]*a[11]*a[14] + a[9]*a[2]*a[15] - a[9]*a[3]*a[14] - a[13]*a[2]*a[11] + a[13]*a[3]*a[10];
    inv[5]  =  a[0]*a[10]*a[15] - a[0]*a[11]*a[14] - a[8]*a[2]*a[15] + a[8]*a[3]*a[14] + a[12]*a[2]*a[11] - a[12]*a[3]*a[10];
    inv[9]  = -a[0]*a[9]*a[15]  + a[0]*a[11]*a[13] + a[8]*a[1]*a[15] - a[8]*a[3]*a[13] - a[12]*a[1]*a[11] + a[12]*a[3]*a[9];
    inv[13] =  a[0]*a[9]*a[14]  - a[0]*a[10]*a[13] - a[8]*a[1]*a[14] + a[8]*a[2]*a[13] + a[12]*a[1]*a[10] - a[12]*a[2]*a[9];

    inv[2]  =  a[1]*a[6]*a[15]  - a[1]*a[7]*a[14]  - a[5]*a[2]*a[15] + a[5]*a[3]*a[14] + a[13]*a[2]*a[7]  - a[13]*a[3]*a[6];
    inv[6]  = -a[0]*a[6]*a[15]  + a[0]*a[7]*a[14]  + a[4]*a[2]*a[15] - a[4]*a[3]*a[14] - a[12]*a[2]*a[7]  + a[12]*a[3]*a[6];
    inv[10] =  a[0]*a[5]*a[15]  - a[0]*a[7]*a[13]  - a[4]*a[1]*a[15] + a[4]*a[3]*a[13] + a[12]*a[1]*a[7]  - a[12]*a[3]*a[5];
    inv[14] = -a[0]*a[5]*a[14]  + a[0]*a[6]*a[13]  + a[4]*a[1]*a[14] - a[4]*a[2]*a[13] - a[12]*a[1]*a[6]  + a[12]*a[2]*a[5];

    inv[3]  = -a[1]*a[6]*a[11]  + a[1]*a[7]*a[10]  + a[5]*a[2]*a[11] - a[5]*a[3]*a[10] - a[9]*a[2]*a[7]   + a[9]*a[3]*a[6];
    inv[7]  =  a[0]*a[6]*a[11]  - a[0]*a[7]*a[10]  - a[4]*a[2]*a[11] + a[4]*a[3]*a[10] + a[8]*a[2]*a[7]   - a[8]*a[3]*a[6];
    inv[11] = -a[0]*a[5]*a[11]  + a[0]*a[7]*a[9]   + a[4]*a[1]*a[11] - a[4]*a[3]*a[9]  - a[8]*a[1]*a[7]   + a[8]*a[3]*a[5];
    inv[15] =  a[0]*a[5]*a[10]  - a[0]*a[6]*a[9]   - a[4]*a[1]*a[10] + a[4]*a[2]*a[9]  + a[8]*a[1]*a[6]   - a[8]*a[2]*a[5];

    double det = a[0] * inv[0] + a[1] * inv[4] + a[2] * inv[8] + a[3] * inv[12];
    if (std::fabs(det) < 1e-18) {
        mat4_identity(inv_out);
        return false;
    }
    double inv_det = 1.0 / det;
    for (int i = 0; i < 16; ++i) inv_out[i] = static_cast<float>(inv[i] * inv_det);
    return true;
}

void mat4_from_trs(const float t[3], const float q_xyzw[4], const float s[3], float out[16])
{
    float x = q_xyzw[0], y = q_xyzw[1], z = q_xyzw[2], w = q_xyzw[3];
    float len = std::sqrt(x * x + y * y + z * z + w * w);
    if (len > 1e-8f) { x /= len; y /= len; z /= len; w /= len; }
    else { x = y = z = 0.0f; w = 1.0f; }

    float r00 = 1.0f - 2.0f * (y * y + z * z);
    float r01 = 2.0f * (x * y - z * w);
    float r02 = 2.0f * (x * z + y * w);
    float r10 = 2.0f * (x * y + z * w);
    float r11 = 1.0f - 2.0f * (x * x + z * z);
    float r12 = 2.0f * (y * z - x * w);
    float r20 = 2.0f * (x * z - y * w);
    float r21 = 2.0f * (y * z + x * w);
    float r22 = 1.0f - 2.0f * (x * x + y * y);

    out[0]  = r00 * s[0]; out[1]  = r01 * s[1]; out[2]  = r02 * s[2]; out[3]  = t[0];
    out[4]  = r10 * s[0]; out[5]  = r11 * s[1]; out[6]  = r12 * s[2]; out[7]  = t[1];
    out[8]  = r20 * s[0]; out[9]  = r21 * s[1]; out[10] = r22 * s[2]; out[11] = t[2];
    out[12] = 0.0f;       out[13] = 0.0f;       out[14] = 0.0f;       out[15] = 1.0f;
}

void mat4_look_at_zup(Vec3 eye, Vec3 target, float out_view[16])
{
    Vec3 fwd = v3_norm(v3_sub(target, eye), Vec3{-1.0f, 0.0f, 0.0f});
    Vec3 world_up = (std::fabs(fwd.z) > 0.992f) ? Vec3{0.0f, 1.0f, 0.0f} : Vec3{0.0f, 0.0f, 1.0f};
    Vec3 right = v3_norm(v3_cross(fwd, world_up), Vec3{0.0f, 1.0f, 0.0f});
    Vec3 up = v3_norm(v3_cross(right, fwd), Vec3{0.0f, 0.0f, 1.0f});

    out_view[0]  = right.x; out_view[1]  = right.y; out_view[2]  = right.z; out_view[3]  = -v3_dot(right, eye);
    out_view[4]  = up.x;    out_view[5]  = up.y;    out_view[6]  = up.z;    out_view[7]  = -v3_dot(up, eye);
    out_view[8]  = fwd.x;   out_view[9]  = fwd.y;   out_view[10] = fwd.z;   out_view[11] = -v3_dot(fwd, eye);
    out_view[12] = 0.0f;    out_view[13] = 0.0f;    out_view[14] = 0.0f;    out_view[15] = 1.0f;
}

void mat4_perspective_d3d(float fov_y_deg, float aspect, float z_near, float z_far, float out_proj[16])
{
    float fov = (fov_y_deg > 5.0f && fov_y_deg < 170.0f) ? fov_y_deg : 45.0f;
    float asp = (aspect > 0.05f) ? aspect : 1.0f;
    float zn = (z_near > 0.01f) ? z_near : 0.5f;
    float zf = (z_far > zn + 1.0f) ? z_far : (zn + 10000.0f);
    float f = 1.0f / std::tan(0.5f * fov * (kPi / 180.0f));

    std::memset(out_proj, 0, 16 * sizeof(float));
    out_proj[0]  = f / asp;
    out_proj[5]  = f;
    out_proj[10] = zf / (zf - zn);
    out_proj[11] = (-zn * zf) / (zf - zn);
    out_proj[14] = 1.0f;
}

void mat4_ortho_off_center_d3d(float left, float right, float bottom, float top,
                               float z_near, float z_far, float out_proj[16])
{
    float rl = (std::fabs(right - left) > 1e-5f) ? (right - left) : 1.0f;
    float tb = (std::fabs(top - bottom) > 1e-5f) ? (top - bottom) : 1.0f;
    float fn = (std::fabs(z_far - z_near) > 1e-5f) ? (z_far - z_near) : 1.0f;

    std::memset(out_proj, 0, 16 * sizeof(float));
    out_proj[0]  = 2.0f / rl;
    out_proj[3]  = -(right + left) / rl;
    out_proj[5]  = 2.0f / tb;
    out_proj[7]  = -(top + bottom) / tb;
    out_proj[10] = 1.0f / fn;
    out_proj[11] = -z_near / fn;
    out_proj[15] = 1.0f;
}

Vec3 mat4_transform_point(const float m[16], Vec3 p)
{
    return Vec3{
        m[0] * p.x + m[1] * p.y + m[2]  * p.z + m[3],
        m[4] * p.x + m[5] * p.y + m[6]  * p.z + m[7],
        m[8] * p.x + m[9] * p.y + m[10] * p.z + m[11]
    };
}

Vec3 mat4_transform_dir(const float m[16], Vec3 d)
{
    return Vec3{
        m[0] * d.x + m[1] * d.y + m[2]  * d.z,
        m[4] * d.x + m[5] * d.y + m[6]  * d.z,
        m[8] * d.x + m[9] * d.y + m[10] * d.z
    };
}

bool project_world_to_tile_px(const float view_proj[16], Vec3 world_pt,
                              int tile_w, int tile_h, float &out_x, float &out_y)
{
    float cx = view_proj[0]  * world_pt.x + view_proj[1]  * world_pt.y + view_proj[2]  * world_pt.z + view_proj[3];
    float cy = view_proj[4]  * world_pt.x + view_proj[5]  * world_pt.y + view_proj[6]  * world_pt.z + view_proj[7];
    float cw = view_proj[12] * world_pt.x + view_proj[13] * world_pt.y + view_proj[14] * world_pt.z + view_proj[15];
    if (cw <= 1e-4f) return false;
    float ndc_x = cx / cw;
    float ndc_y = cy / cw;
    out_x = (ndc_x * 0.5f + 0.5f) * static_cast<float>(tile_w);
    out_y = (0.5f - ndc_y * 0.5f) * static_cast<float>(tile_h);
    return true;
}

bool write_png_fast(const char *path, int w, int h, const uint8_t *rgba8)
{
    if (!path || !path[0] || w <= 0 || h <= 0 || !rgba8) return false;
    /* Ensure parent directories exist */
    char tmp[1200];
    size_t n = std::strlen(path);
    if (n < sizeof(tmp)) {
        std::memcpy(tmp, path, n + 1);
        for (size_t i = 0; i < n; ++i) if (tmp[i] == '/') tmp[i] = '\\';
        for (size_t i = 1; i < n; ++i) {
            if (tmp[i] == '\\') {
                if (i == 2 && tmp[1] == ':') continue;
                tmp[i] = '\0';
                CreateDirectoryA(tmp, nullptr);
                tmp[i] = '\\';
            }
        }
    }

    static std::mutex s_png_mtx;
    std::lock_guard<std::mutex> lk(s_png_mtx);
    int prev_lvl = stbi_write_png_compression_level;
    int prev_flt = stbi_write_force_png_filter;
    stbi_write_png_compression_level = 2;
    stbi_write_force_png_filter = 1; /* Sub filter: fast single-pass scanline encode */
    int ok = stbi_write_png(path, w, h, 4, rgba8, w * 4);
    stbi_write_png_compression_level = prev_lvl;
    stbi_write_force_png_filter = prev_flt;
    return ok != 0;
}

/* --------------------------------------------------------------------------
 * Self-Contained Fallback HLSL SM5 Compiler (Used ONLY on DF_SHADER_STUB)
 * Exact same b0/b1/b2 + t0..t5 + s0 + 68-byte VSInput ABI as p2-rp-hlsl!
 * -------------------------------------------------------------------------- */

namespace {

const char *kFallbackHlslTemplate = R"HLSL(
cbuffer FrameCB : register(b0) {
    row_major float4x4 view_proj;
    row_major float4x4 view_mat;
    row_major float4x4 inv_view_proj;
    float4 camera_pos_time;
    float4 sun_dir_intensity;
    float4 sun_color_ambient;
    float4 debug_params;
};

cbuffer SurfaceCB : register(b1) {
    row_major float4x4 model_mat;
    float4 base_color_tint;
    float4 emissive_color2;
    float4 pbr_params;
    float4 surface_flags;
    float4 flipbook_refract;
    float4 wound_spheres[20];
    float4 wound_ellipsoids[3];
};

cbuffer SkinCB : register(b2) {
    row_major float4x4 joint_mats[256];
};

Texture2D tex_albedo     : register(t0);
Texture2D tex_normal     : register(t1);
Texture2D tex_specular   : register(t2);
Texture2D tex_smoothness : register(t3);
Texture2D tex_emissive   : register(t4);
TextureCube tex_env_cube : register(t5);
SamplerState samp_linear : register(s0);

struct VSInput {
    float3 pos     : POSITION0;
    float3 normal  : NORMAL0;
    float4 tangent : TANGENT0;
    float2 uv0     : TEXCOORD0;
    float2 uv1     : TEXCOORD1;
    float4 color   : COLOR0;
    uint4  joints  : BLENDINDICES0;
    float4 weights : BLENDWEIGHT0;
};

struct PSInput {
    float4 sv_pos    : SV_POSITION;
    float3 world_pos : TEXCOORD0;
    float3 local_pos : TEXCOORD1;
    float3 world_nrm : TEXCOORD2;
    float4 world_tan : TEXCOORD3;
    float2 uv0       : TEXCOORD4;
    float2 uv1       : TEXCOORD5;
    float4 color     : COLOR0;
};

PSInput VSMain(VSInput vin) {
    PSInput o;
    float3 lpos = vin.pos;
    float3 lnrm = vin.normal;
    float3 ltan = vin.tangent.xyz;

#if DF_SKINNED
    float wsum = vin.weights.x + vin.weights.y + vin.weights.z + vin.weights.w;
    float4 w = (wsum > 1e-4) ? (vin.weights / wsum) : float4(1.0, 0.0, 0.0, 0.0);
    row_major float4x4 skin =
        joint_mats[min(vin.joints.x, 255u)] * w.x +
        joint_mats[min(vin.joints.y, 255u)] * w.y +
        joint_mats[min(vin.joints.z, 255u)] * w.z +
        joint_mats[min(vin.joints.w, 255u)] * w.w;
    lpos = mul(skin, float4(lpos, 1.0)).xyz;
    lnrm = mul((float3x3)skin, lnrm);
    ltan = mul((float3x3)skin, ltan);
#endif

#if DF_FAMILY == 4
    float pulse = 0.015 * sin(camera_pos_time.w * 4.0 + lpos.z * 0.1);
    lpos += lnrm * pulse;
#endif

    float4 wpos = mul(model_mat, float4(lpos, 1.0));
    float3 wnrm = normalize(mul((float3x3)model_mat, lnrm) + float3(0.0, 0.0, 1e-6));
    float3 wtan = normalize(mul((float3x3)model_mat, ltan) + float3(1e-6, 0.0, 0.0));

    o.sv_pos = mul(view_proj, wpos);
#if DF_FAMILY == 7
    o.sv_pos.z = o.sv_pos.w * 0.9999;
#endif
    o.world_pos = wpos.xyz;
    o.local_pos = lpos;
    o.world_nrm = wnrm;
    o.world_tan = float4(wtan, (vin.tangent.w >= 0.0) ? 1.0 : -1.0);
    o.uv0 = vin.uv0;
    o.uv1 = vin.uv1;
    o.color = vin.color;
    return o;
}

float3 tone_map_srgb(float3 hdr, float exposure) {
    float3 x = max(hdr * max(exposure, 0.01), 0.0);
    float3 mapped = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14);
    return pow(saturate(mapped), 1.0 / 2.2);
}

float4 PSMain(PSInput pin, bool is_front : SV_IsFrontFace) : SV_TARGET {
    int dbg = (int)(debug_params.x + 0.5);

#if DF_FAMILY == 7
    float3 ray = normalize(pin.world_pos - camera_pos_time.xyz);
    float3 sky = tex_env_cube.Sample(samp_linear, ray).rgb * base_color_tint.rgb;
    if (surface_flags.w > 0.5) {
        sky = pow(max(sky, 0.0), 2.2);
    }
    if (dbg == 2) {
        return float4(tone_map_srgb(sky * emissive_color2.rgb * max(emissive_color2.w, 1.0), debug_params.y), 1.0);
    }
    return float4(tone_map_srgb(sky, debug_params.y), 1.0);
#endif

    float2 uv = pin.uv0;
#if DF_FAMILY == 1 || DF_FAMILY == 3
    float cols = max(flipbook_refract.x, 1.0);
    float rows = max(flipbook_refract.y, 1.0);
    float fidx = floor(flipbook_refract.z);
    float fx = fmod(fidx, cols);
    float fy = floor(fidx / cols);
    uv = (frac(uv) + float2(fx, fy)) / float2(cols, rows);
#endif

    float4 alb_tex = tex_albedo.Sample(samp_linear, uv);
    float4 alb = alb_tex * base_color_tint * pin.color;
    int alpha_mode = (int)(pbr_params.w + 0.5);

    if (dbg == 1) {
        if (alpha_mode == 0 && alb_tex.a < 0.06) {
            return float4(1.0, 0.0, 1.0, 1.0);
        }
        if (!is_front && surface_flags.x < 0.5) {
            float stripe = fmod(floor(pin.sv_pos.x * 0.25) + floor(pin.sv_pos.y * 0.25), 2.0);
            return float4(stripe > 0.5 ? float3(1.0, 0.65, 0.0) : float3(0.45, 0.25, 0.0), 1.0);
        }
        if (alpha_mode == 1) {
            clip(alb_tex.a - pbr_params.z);
            return float4(0.0, 0.85, 0.95, 1.0);
        }
        float3 n0 = normalize(pin.world_nrm);
        float ndl0 = saturate(dot(n0, normalize(sun_dir_intensity.xyz))) * 0.55 + 0.25;
        return float4(ndl0.xxx, 1.0);
    }

    if (alpha_mode == 1) {
        clip(alb.a - pbr_params.z);
    }

    if (dbg == 3) {
        uint mask = (uint)(surface_flags.z + 0.5);
        float3 N = normalize(pin.world_nrm);
        if (!is_front) N = -N;
        float shade = 0.55 + 0.45 * abs(N.z);
        float grid = (frac(pin.world_pos.x * 0.03125) < 0.08 || frac(pin.world_pos.y * 0.03125) < 0.08) ? 1.25 : 1.0;
        if ((mask & 0x4000u) != 0u) return float4(float3(0.20, 0.65, 1.00) * shade * grid, 0.65);
        if ((mask & 0x18u) == 0x18u && (mask & 0x01u) == 0u) return float4(float3(0.10, 0.92, 0.68) * shade * grid, 0.78);
        if ((mask & 0x10u) != 0u && (mask & 0x01u) == 0u) return float4(float3(0.70, 0.30, 0.95) * shade * grid, 0.78);
        return float4(float3(0.92, 0.30, 0.14) * shade * grid, 1.0);
    }

    if (dbg == 4) {
        float3 N = normalize(pin.world_nrm);
        if (!is_front) N = -N;
        float edge = (frac(pin.uv0.x) < 0.05 || frac(pin.uv0.x) > 0.95 ||
                      frac(pin.uv0.y) < 0.05 || frac(pin.uv0.y) > 0.95) ? 1.0 : 0.0;
        float3 base_c = lerp(float3(0.12, 0.58, 0.42) * (0.6 + 0.4 * saturate(N.z)), float3(0.35, 1.0, 0.75), edge);
        return float4(base_c, 0.9);
    }

    if (dbg == 5) {
        float cx = floor(uv.x * 8.0);
        float cy = floor(uv.y * 8.0);
        float chk = fmod(abs(cx + cy), 2.0);
        float3 nvis = normalize(pin.world_nrm) * 0.5 + 0.5;
        return float4(lerp(nvis * 0.45, nvis, chk), 1.0);
    }

    float3 emi_tex = tex_emissive.Sample(samp_linear, uv).rgb;
    float3 emi = emi_tex * emissive_color2.rgb * max(emissive_color2.w, 0.0);

    if (dbg == 2) {
        float emi_max = max(emi_tex.r, max(emi_tex.g, emi_tex.b));
        float c2_sum = emissive_color2.r + emissive_color2.g + emissive_color2.b;
        if (emi_max > 0.1 && c2_sum < 1e-4) {
            float chk = fmod(floor(pin.sv_pos.x * 0.125) + floor(pin.sv_pos.y * 0.125), 2.0);
            return float4(chk > 0.5 ? 0.35 : 0.12, 0.0, 0.0, 1.0);
        }
        return float4(tone_map_srgb(emi, debug_params.y), 1.0);
    }

    float3 N_geom = normalize(pin.world_nrm);
    float3 T_geom = normalize(pin.world_tan.xyz - N_geom * dot(pin.world_tan.xyz, N_geom) + float3(1e-6, 0.0, 0.0));
    float3 B_geom = cross(N_geom, T_geom) * pin.world_tan.w;
    float2 nxy = tex_normal.Sample(samp_linear, uv).rg * 2.0 - 1.0;
    float nz = sqrt(saturate(1.0 - dot(nxy, nxy)));
    float3 N = normalize(T_geom * nxy.x + B_geom * nxy.y + N_geom * nz);
    if (!is_front && surface_flags.x > 0.5) N = -N;

    float3 V = normalize(camera_pos_time.xyz - pin.world_pos);
    float3 L = normalize(sun_dir_intensity.xyz);
    float3 H = normalize(V + L);

    float3 lin_alb = pow(max(alb.rgb, 0.0), 2.2);
    /* Simulate DOOM 2016 opaque pass drawing black border where cutout alpha is 0 */
    if (alpha_mode == 0 && surface_flags.y > 0.5 && alb_tex.a < 0.06) {
        lin_alb = float3(0.0, 0.0, 0.0);
    }

    float3 spec_c = tex_specular.Sample(samp_linear, uv).rgb * pbr_params.y;
    float smoothness = saturate(tex_smoothness.Sample(samp_linear, uv).r * pbr_params.x);
    float rough = max(0.04, 1.0 - smoothness);

    float NdotL = saturate(dot(N, L));
    float NdotV = max(dot(N, V), 1e-4);
    float NdotH = saturate(dot(N, H));
    float VdotH = saturate(dot(V, H));

#if DF_FAMILY == 5
    float wrap = saturate((dot(N, L) + 0.45) / 1.45);
    float back = saturate(dot(-N, L)) * 0.35;
    NdotL = wrap;
    lin_alb += lin_alb * float3(1.0, 0.35, 0.2) * back;
#endif

    float a2 = rough * rough * rough * rough;
    float denom = NdotH * NdotH * (a2 - 1.0) + 1.0;
    float D = a2 / max(3.14159265 * denom * denom, 1e-5);
    float k = (rough + 1.0) * (rough + 1.0) * 0.125;
    float G = (NdotV / (NdotV * (1.0 - k) + k)) * (NdotL / (NdotL * (1.0 - k) + k));
    float3 F = spec_c + (1.0 - spec_c) * pow(1.0 - VdotH, 5.0);
    float3 spec_brdf = (D * G * F) / max(4.0 * NdotV * max(NdotL, 1e-4), 1e-4);

#if DF_FAMILY == 2
    float sinTH = sqrt(saturate(1.0 - dot(T_geom, H) * dot(T_geom, H)));
    spec_brdf += spec_c * pow(sinTH, 32.0) * 0.4;
#endif

    float3 sun_rad = sun_color_ambient.rgb * sun_dir_intensity.w;
    float3 direct = (lin_alb * (1.0 / 3.14159265) + spec_brdf) * sun_rad * NdotL;

    float hemi = N.z * 0.5 + 0.5;
    float3 amb_irr = lerp(float3(0.14, 0.15, 0.18), float3(0.38, 0.42, 0.50), hemi) * sun_color_ambient.w;
    float3 R = reflect(-V, N);
    float3 ibl = pow(max(tex_env_cube.SampleLevel(samp_linear, R, rough * 4.0).rgb, 0.0), 2.2) * F * sun_color_ambient.w * 0.45;

#if DF_FAMILY == 6
    float ior = max(flipbook_refract.w, 1.01);
    float3 refr_dir = refract(-V, N, 1.0 / ior);
    float3 refr_c = pow(max(tex_env_cube.SampleLevel(samp_linear, refr_dir, rough * 2.0).rgb, 0.0), 2.2);
    lin_alb = lerp(refr_c * base_color_tint.rgb, lin_alb, 0.35);
#endif

    float3 color_hdr = direct + lin_alb * amb_irr + ibl + emi;

    if (debug_params.z > 0.5) {
        float min_d = 1e9;
        [unroll]
        for (int wi = 0; wi < 20; ++wi) {
            float rad = wound_spheres[wi].w;
            if (rad > 0.0) {
                float d = (length(pin.local_pos - wound_spheres[wi].xyz) - rad) / max(rad, 0.1);
                min_d = min(min_d, d);
            }
        }
        [unroll]
        for (int ei = 0; ei < 3; ++ei) {
            if (wound_ellipsoids[ei].w > 0.5) {
                float d = length(pin.local_pos * wound_ellipsoids[ei].xyz) - 1.0;
                min_d = min(min_d, d);
            }
        }
        if (min_d < 0.0) {
            color_hdr = float3(0.24, 0.015, 0.015) * (0.5 + 0.5 * NdotL);
        } else if (min_d < 0.22) {
            float rim = 1.0 - (min_d / 0.22);
            color_hdr = lerp(color_hdr, float3(0.55, 0.03, 0.02), rim * 0.85);
        }
    }

    float out_a = (alpha_mode == 2) ? saturate(alb.a) : 1.0;
#if DF_FAMILY == 1 || DF_FAMILY == 3
    if (alpha_mode == 0) out_a = saturate(alb.a);
#endif
    return float4(tone_map_srgb(color_hdr, debug_params.y), out_a);
}
)HLSL";

struct CachedBytecode {
    bool ready = false;
    std::vector<uint8_t> vs;
    std::vector<uint8_t> ps;
};

std::mutex g_shader_cache_mtx;
CachedBytecode g_bytecode_cache[DF_PROG_FAMILY_COUNT][6][2];

bool get_or_compile_bytecode(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                             int skinned, CachedBytecode &out_bc, df_diag_list_t *diags)
{
    int fam = (static_cast<int>(family) >= 0 && family < DF_PROG_FAMILY_COUNT) ? static_cast<int>(family) : 0;
    int dbg = (static_cast<int>(debug_mode) >= 0 && static_cast<int>(debug_mode) < 6) ? static_cast<int>(debug_mode) : 0;
    int skn = skinned ? 1 : 0;

    {
        std::lock_guard<std::mutex> lk(g_shader_cache_mtx);
        if (g_bytecode_cache[fam][dbg][skn].ready) {
            out_bc = g_bytecode_cache[fam][dbg][skn];
            return true;
        }
    }

    /* 1. Always call p2-rp-hlsl's df_shader_compile_sm5 first! */
    df_compiled_shader_t ext_sh{};
    df_diag_list_t probe_diags{};
    df_diag_list_init(&probe_diags);
    int ext_ok = df_shader_compile_sm5(static_cast<df_prog_family_t>(fam),
                                       static_cast<df_view_debug_mode_t>(dbg),
                                       skn, &ext_sh, &probe_diags);
    if (ext_ok && ext_sh.vs_bytecode && ext_sh.vs_len > 0 && ext_sh.ps_bytecode && ext_sh.ps_len > 0) {
        df_diag_list_free(&probe_diags);
        CachedBytecode built;
        built.ready = true;
        built.vs.assign(ext_sh.vs_bytecode, ext_sh.vs_bytecode + ext_sh.vs_len);
        built.ps.assign(ext_sh.ps_bytecode, ext_sh.ps_bytecode + ext_sh.ps_len);
        df_compiled_shader_free(&ext_sh);

        std::lock_guard<std::mutex> lk(g_shader_cache_mtx);
        g_bytecode_cache[fam][dbg][skn] = built;
        out_bc = std::move(built);
        return true;
    }
    df_compiled_shader_free(&ext_sh);

    bool is_stub = false;
    for (size_t i = 0; i < probe_diags.count; ++i) {
        if (probe_diags.items[i].code && std::strcmp(probe_diags.items[i].code, "DF_SHADER_STUB") == 0) {
            is_stub = true;
            break;
        }
    }
    if (!is_stub) {
        for (size_t i = 0; i < probe_diags.count; ++i) {
            const df_diag_t &d = probe_diags.items[i];
            df_diag_add(diags, d.layer, d.severity, d.code, d.file, d.line, d.message);
        }
        df_diag_list_free(&probe_diags);
        return false;
    }
    df_diag_list_free(&probe_diags);

    /* 2. Internal self-contained fallback compile ONLY when rp_hlsl_compile.cpp is DF_SHADER_STUB */
    char fam_val[8], skn_val[4];
    std::snprintf(fam_val, sizeof(fam_val), "%d", fam);
    std::snprintf(skn_val, sizeof(skn_val), "%d", skn);
    const D3D_SHADER_MACRO macros[] = {
        { "DF_FAMILY", fam_val },
        { "DF_SKINNED", skn_val },
        { nullptr, nullptr }
    };

    UINT flags = D3DCOMPILE_ENABLE_STRICTNESS | D3DCOMPILE_OPTIMIZATION_LEVEL3;
    ComPtr<ID3DBlob> vs_blob, ps_blob, err_blob;
    size_t src_len = std::strlen(kFallbackHlslTemplate);

    HRESULT hr = D3DCompile(kFallbackHlslTemplate, src_len, "df_fallback_sm5.hlsl",
                            macros, nullptr, "VSMain", "vs_5_0", flags, 0, &vs_blob, &err_blob);
    if (FAILED(hr) || !vs_blob) {
        const char *emsg = err_blob ? static_cast<const char *>(err_blob->GetBufferPointer()) : "D3DCompile VSMain failed";
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_HLSL_VS_COMPILE_ERROR", "", 0, emsg);
        return false;
    }
    err_blob.Reset();
    hr = D3DCompile(kFallbackHlslTemplate, src_len, "df_fallback_sm5.hlsl",
                    macros, nullptr, "PSMain", "ps_5_0", flags, 0, &ps_blob, &err_blob);
    if (FAILED(hr) || !ps_blob) {
        const char *emsg = err_blob ? static_cast<const char *>(err_blob->GetBufferPointer()) : "D3DCompile PSMain failed";
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_HLSL_PS_COMPILE_ERROR", "", 0, emsg);
        return false;
    }

    CachedBytecode built;
    built.ready = true;
    const uint8_t *vp = static_cast<const uint8_t *>(vs_blob->GetBufferPointer());
    const uint8_t *pp = static_cast<const uint8_t *>(ps_blob->GetBufferPointer());
    built.vs.assign(vp, vp + vs_blob->GetBufferSize());
    built.ps.assign(pp, pp + ps_blob->GetBufferSize());

    std::lock_guard<std::mutex> lk(g_shader_cache_mtx);
    g_bytecode_cache[fam][dbg][skn] = built;
    out_bc = std::move(built);
    return true;
}

} /* namespace */

/* --------------------------------------------------------------------------
 * D3D11 Device State, GPU Resource Cache & Pass Executor
 * -------------------------------------------------------------------------- */

struct GpuMeshBuffers {
    ComPtr<ID3D11Buffer> vb;
    ComPtr<ID3D11Buffer> ib;
    UINT index_count = 0;
};

struct GpuShaderProgram {
    bool ready = false;
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
};

struct RenderDeviceState {
    std::mutex mtx;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx;
    D3D_FEATURE_LEVEL feature_level = D3D_FEATURE_LEVEL_11_0;

    ComPtr<ID3D11InputLayout> input_layout;
    ComPtr<ID3D11Buffer> cb_frame;
    ComPtr<ID3D11Buffer> cb_surface;
    ComPtr<ID3D11Buffer> cb_skin;

    ComPtr<ID3D11SamplerState> samp_linear;
    ComPtr<ID3D11RasterizerState> rs_cull_back;
    ComPtr<ID3D11RasterizerState> rs_cull_none;
    ComPtr<ID3D11DepthStencilState> dss_opaque;
    ComPtr<ID3D11DepthStencilState> dss_trans;
    ComPtr<ID3D11DepthStencilState> dss_no_depth;
    ComPtr<ID3D11BlendState> bs_opaque;
    ComPtr<ID3D11BlendState> bs_alpha;

    /* Default fallback 2D & Cube SRVs */
    ComPtr<ID3D11ShaderResourceView> def_white_srv;
    ComPtr<ID3D11ShaderResourceView> def_normal_srv;
    ComPtr<ID3D11ShaderResourceView> def_spec_srv;
    ComPtr<ID3D11ShaderResourceView> def_smooth_srv;
    ComPtr<ID3D11ShaderResourceView> def_black_srv;
    ComPtr<ID3D11ShaderResourceView> def_cube_srv;

    /* Unit skybox cube mesh */
    GpuMeshBuffers skybox_cube;

    /* Cached render target + depth + staging readback */
    int rt_w = 0;
    int rt_h = 0;
    ComPtr<ID3D11Texture2D> rt_tex;
    ComPtr<ID3D11RenderTargetView> rtv;
    ComPtr<ID3D11Texture2D> ds_tex;
    ComPtr<ID3D11DepthStencilView> dsv;
    ComPtr<ID3D11Texture2D> staging_tex;

    GpuShaderProgram programs[DF_PROG_FAMILY_COUNT][6][2];

    /* Cached ScenePackage + uploaded GPU textures/meshes for 60 FPS viewport & warm sheet runs */
    bool has_cached_scene = false;
    ScenePackage cached_scene;
    uint64_t gpu_scene_stamp = 0;
    std::string gpu_scene_key;
    std::vector<ComPtr<ID3D11ShaderResourceView>> scene_tex_srvs;
    std::vector<GpuMeshBuffers> world_gpu_meshes;
    std::vector<GpuMeshBuffers> bcm_gpu_meshes;
    std::vector<GpuMeshBuffers> aas_gpu_meshes;
    std::vector<GpuMeshBuffers> hud_gpu_meshes;
};

namespace {

ComPtr<ID3D11ShaderResourceView> create_tex2d_srv(ID3D11Device *dev, uint32_t w, uint32_t h, const uint8_t *rgba)
{
    if (!dev || w == 0 || h == 0 || !rgba) return nullptr;
    D3D11_TEXTURE2D_DESC td{};
    td.Width = w;
    td.Height = h;
    td.MipLevels = 1;
    td.ArraySize = 1;
    td.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_IMMUTABLE;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE;

    D3D11_SUBRESOURCE_DATA sd{};
    sd.pSysMem = rgba;
    sd.SysMemPitch = w * 4u;

    ComPtr<ID3D11Texture2D> tex;
    if (FAILED(dev->CreateTexture2D(&td, &sd, &tex))) return nullptr;
    ComPtr<ID3D11ShaderResourceView> srv;
    if (FAILED(dev->CreateShaderResourceView(tex.Get(), nullptr, &srv))) return nullptr;
    return srv;
}

ComPtr<ID3D11ShaderResourceView> create_cubemap_srv(ID3D11Device *dev, uint32_t side, const uint8_t *faces_rgba)
{
    if (!dev || side == 0 || !faces_rgba) return nullptr;
    D3D11_TEXTURE2D_DESC td{};
    td.Width = side;
    td.Height = side;
    td.MipLevels = 1;
    td.ArraySize = 6;
    td.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_IMMUTABLE;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    td.MiscFlags = D3D11_RESOURCE_MISC_TEXTURECUBE;

    D3D11_SUBRESOURCE_DATA sds[6]{};
    size_t face_bytes = static_cast<size_t>(side) * side * 4u;
    for (int f = 0; f < 6; ++f) {
        sds[f].pSysMem = faces_rgba + static_cast<size_t>(f) * face_bytes;
        sds[f].SysMemPitch = side * 4u;
    }

    ComPtr<ID3D11Texture2D> tex;
    if (FAILED(dev->CreateTexture2D(&td, sds, &tex))) return nullptr;

    D3D11_SHADER_RESOURCE_VIEW_DESC svd{};
    svd.Format = td.Format;
    svd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURECUBE;
    svd.TextureCube.MipLevels = 1;
    svd.TextureCube.MostDetailedMip = 0;

    ComPtr<ID3D11ShaderResourceView> srv;
    if (FAILED(dev->CreateShaderResourceView(tex.Get(), &svd, &srv))) return nullptr;
    return srv;
}

bool upload_mesh_buffers(ID3D11Device *dev, const DrawMesh &m, GpuMeshBuffers &out_gpu)
{
    out_gpu = GpuMeshBuffers{};
    if (!dev || m.verts.empty() || m.indices.empty()) return false;

    D3D11_BUFFER_DESC vbd{};
    vbd.ByteWidth = static_cast<UINT>(m.verts.size() * sizeof(df_render_vertex_t));
    vbd.Usage = D3D11_USAGE_IMMUTABLE;
    vbd.BindFlags = D3D11_BIND_VERTEX_BUFFER;
    D3D11_SUBRESOURCE_DATA vsd{};
    vsd.pSysMem = m.verts.data();
    if (FAILED(dev->CreateBuffer(&vbd, &vsd, &out_gpu.vb))) return false;

    D3D11_BUFFER_DESC ibd{};
    ibd.ByteWidth = static_cast<UINT>(m.indices.size() * sizeof(uint32_t));
    ibd.Usage = D3D11_USAGE_IMMUTABLE;
    ibd.BindFlags = D3D11_BIND_INDEX_BUFFER;
    D3D11_SUBRESOURCE_DATA isd{};
    isd.pSysMem = m.indices.data();
    if (FAILED(dev->CreateBuffer(&ibd, &isd, &out_gpu.ib))) return false;

    out_gpu.index_count = static_cast<UINT>(m.indices.size());
    return true;
}

bool init_pipeline_objects(RenderDeviceState &st, df_diag_list_t *diags)
{
    ID3D11Device *dev = st.device.Get();

    /* Compile default layered shader first so we have VS bytecode for the universal 68-byte InputLayout */
    CachedBytecode bc0;
    if (!get_or_compile_bytecode(DF_PROG_LAYERED, DF_VIEW_LIT_PBR, 0, bc0, diags)) return false;

    const D3D11_INPUT_ELEMENT_DESC layout_desc[8] = {
        { "POSITION",     0, DXGI_FORMAT_R32G32B32_FLOAT,    0,  0, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "NORMAL",       0, DXGI_FORMAT_R32G32B32_FLOAT,    0, 12, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "TANGENT",      0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 24, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "TEXCOORD",     0, DXGI_FORMAT_R32G32_FLOAT,       0, 40, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "TEXCOORD",     1, DXGI_FORMAT_R32G32_FLOAT,       0, 48, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "COLOR",        0, DXGI_FORMAT_R8G8B8A8_UNORM,     0, 56, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "BLENDINDICES", 0, DXGI_FORMAT_R8G8B8A8_UINT,      0, 60, D3D11_INPUT_PER_VERTEX_DATA, 0 },
        { "BLENDWEIGHT",  0, DXGI_FORMAT_R8G8B8A8_UNORM,     0, 64, D3D11_INPUT_PER_VERTEX_DATA, 0 }
    };
    if (FAILED(dev->CreateInputLayout(layout_desc, 8, bc0.vs.data(), bc0.vs.size(), &st.input_layout))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_INPUT_LAYOUT", "", 0,
                    "Failed to create 68-byte df_render_vertex_t D3D11 input layout.");
        return false;
    }

    auto make_cb = [&](UINT bytes, ComPtr<ID3D11Buffer> &out_b) -> bool {
        D3D11_BUFFER_DESC cbd{};
        cbd.ByteWidth = (bytes + 15u) & ~15u;
        cbd.Usage = D3D11_USAGE_DYNAMIC;
        cbd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        cbd.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        return SUCCEEDED(dev->CreateBuffer(&cbd, nullptr, &out_b));
    };
    if (!make_cb(sizeof(df_hlsl_frame_cb_t), st.cb_frame) ||
        !make_cb(sizeof(df_hlsl_surface_cb_t), st.cb_surface) ||
        !make_cb(sizeof(SkinCbData), st.cb_skin)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_CBUFFER", "", 0, "Failed to allocate D3D11 constant buffers.");
        return false;
    }

    D3D11_SAMPLER_DESC samp{};
    samp.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    samp.AddressU = D3D11_TEXTURE_ADDRESS_WRAP;
    samp.AddressV = D3D11_TEXTURE_ADDRESS_WRAP;
    samp.AddressW = D3D11_TEXTURE_ADDRESS_WRAP;
    samp.MaxLOD = D3D11_FLOAT32_MAX;
    if (FAILED(dev->CreateSamplerState(&samp, &st.samp_linear))) return false;

    D3D11_RASTERIZER_DESC rsd{};
    rsd.FillMode = D3D11_FILL_SOLID;
    rsd.CullMode = D3D11_CULL_BACK;
    rsd.FrontCounterClockwise = TRUE;
    rsd.DepthClipEnable = TRUE;
    rsd.ScissorEnable = TRUE;
    if (FAILED(dev->CreateRasterizerState(&rsd, &st.rs_cull_back))) return false;

    rsd.CullMode = D3D11_CULL_NONE;
    if (FAILED(dev->CreateRasterizerState(&rsd, &st.rs_cull_none))) return false;

    D3D11_DEPTH_STENCIL_DESC dsd{};
    dsd.DepthEnable = TRUE;
    dsd.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ALL;
    dsd.DepthFunc = D3D11_COMPARISON_LESS_EQUAL;
    if (FAILED(dev->CreateDepthStencilState(&dsd, &st.dss_opaque))) return false;

    dsd.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ZERO;
    if (FAILED(dev->CreateDepthStencilState(&dsd, &st.dss_trans))) return false;

    dsd.DepthEnable = FALSE;
    if (FAILED(dev->CreateDepthStencilState(&dsd, &st.dss_no_depth))) return false;

    D3D11_BLEND_DESC bsd{};
    bsd.RenderTarget[0].BlendEnable = FALSE;
    bsd.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
    if (FAILED(dev->CreateBlendState(&bsd, &st.bs_opaque))) return false;

    bsd.RenderTarget[0].BlendEnable = TRUE;
    bsd.RenderTarget[0].SrcBlend = D3D11_BLEND_SRC_ALPHA;
    bsd.RenderTarget[0].DestBlend = D3D11_BLEND_INV_SRC_ALPHA;
    bsd.RenderTarget[0].BlendOp = D3D11_BLEND_OP_ADD;
    bsd.RenderTarget[0].SrcBlendAlpha = D3D11_BLEND_ONE;
    bsd.RenderTarget[0].DestBlendAlpha = D3D11_BLEND_INV_SRC_ALPHA;
    bsd.RenderTarget[0].BlendOpAlpha = D3D11_BLEND_OP_ADD;
    if (FAILED(dev->CreateBlendState(&bsd, &st.bs_alpha))) return false;

    /* Default 2x2 textures */
    auto make_solid_2x2 = [&](uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
        uint8_t px[16];
        for (int i = 0; i < 4; ++i) {
            px[i * 4 + 0] = r; px[i * 4 + 1] = g; px[i * 4 + 2] = b; px[i * 4 + 3] = a;
        }
        return create_tex2d_srv(dev, 2, 2, px);
    };
    st.def_white_srv  = make_solid_2x2(255, 255, 255, 255);
    st.def_normal_srv = make_solid_2x2(128, 128, 255, 255);
    st.def_spec_srv   = make_solid_2x2( 58,  58,  58, 255);
    st.def_smooth_srv = make_solid_2x2(140, 140, 140, 255);
    st.def_black_srv  = make_solid_2x2(  0,   0,   0, 255);

    /* Default 16x16 studio horizon cubemap (D3D11 faces: +X, -X, +Y, -Y, +Z, -Z; DOOM Z-up) */
    const uint32_t cside = 16;
    std::vector<uint8_t> cube_px(6 * cside * cside * 4, 255);
    for (int f = 0; f < 6; ++f) {
        for (uint32_t y = 0; y < cside; ++y) {
            float v = (static_cast<float>(y) + 0.5f) * (2.0f / static_cast<float>(cside)) - 1.0f;
            for (uint32_t x = 0; x < cside; ++x) {
                float u = (static_cast<float>(x) + 0.5f) * (2.0f / static_cast<float>(cside)) - 1.0f;
                Vec3 dir{};
                switch (f) {
                case 0: dir = { 1.0f, -v, -u }; break;
                case 1: dir = {-1.0f, -v,  u }; break;
                case 2: dir = { u,  1.0f,  v }; break;
                case 3: dir = { u, -1.0f, -v }; break;
                case 4: dir = { u, -v,  1.0f }; break;
                default:dir = {-u, -v, -1.0f }; break;
                }
                dir = v3_norm(dir);
                float t = std::clamp(dir.z * 0.5f + 0.5f, 0.0f, 1.0f);
                uint8_t r = static_cast<uint8_t>(42.0f  + t * 130.0f);
                uint8_t g = static_cast<uint8_t>(46.0f  + t * 145.0f);
                uint8_t b = static_cast<uint8_t>(56.0f  + t * 175.0f);
                size_t idx = (static_cast<size_t>(f) * cside * cside + y * cside + x) * 4u;
                cube_px[idx + 0] = r;
                cube_px[idx + 1] = g;
                cube_px[idx + 2] = b;
                cube_px[idx + 3] = 255;
            }
        }
    }
    st.def_cube_srv = create_cubemap_srv(dev, cside, cube_px.data());

    /* Unit skybox cube [-500..+500]^3 */
    DrawMesh sky_m;
    mat4_identity(sky_m.model_mat);
    const float s = 500.0f;
    const float corners[8][3] = {
        {-s,-s,-s}, { s,-s,-s}, { s, s,-s}, {-s, s,-s},
        {-s,-s, s}, { s,-s, s}, { s, s, s}, {-s, s, s}
    };
    sky_m.verts.resize(8);
    for (int i = 0; i < 8; ++i) {
        df_render_vertex_t &v = sky_m.verts[i];
        std::memset(&v, 0, sizeof(v));
        v.pos[0] = corners[i][0]; v.pos[1] = corners[i][1]; v.pos[2] = corners[i][2];
        v.normal[2] = 1.0f;
        v.tangent[0] = 1.0f; v.tangent[3] = 1.0f;
        v.color[0] = v.color[1] = v.color[2] = v.color[3] = 255;
        v.weights[0] = 255;
    }
    const uint32_t sky_idx[36] = {
        0,1,2, 0,2,3, 4,6,5, 4,7,6,
        0,4,5, 0,5,1, 2,6,7, 2,7,3,
        0,3,7, 0,7,4, 1,5,6, 1,6,2
    };
    sky_m.indices.assign(sky_idx, sky_idx + 36);
    upload_mesh_buffers(dev, sky_m, st.skybox_cube);

    return st.def_white_srv && st.def_normal_srv && st.def_cube_srv;
}

bool ensure_render_targets(RenderDeviceState &st, int w, int h, df_diag_list_t *diags)
{
    if (st.rt_w == w && st.rt_h == h && st.rtv && st.dsv && st.staging_tex) return true;

    st.rt_tex.Reset();
    st.rtv.Reset();
    st.ds_tex.Reset();
    st.dsv.Reset();
    st.staging_tex.Reset();
    st.rt_w = st.rt_h = 0;

    ID3D11Device *dev = st.device.Get();
    D3D11_TEXTURE2D_DESC rtd{};
    rtd.Width = static_cast<UINT>(w);
    rtd.Height = static_cast<UINT>(h);
    rtd.MipLevels = 1;
    rtd.ArraySize = 1;
    rtd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    rtd.SampleDesc.Count = 1;
    rtd.Usage = D3D11_USAGE_DEFAULT;
    rtd.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;

    if (FAILED(dev->CreateTexture2D(&rtd, nullptr, &st.rt_tex)) ||
        FAILED(dev->CreateRenderTargetView(st.rt_tex.Get(), nullptr, &st.rtv))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_RTV_FAILED", "", 0, "Failed to allocate offscreen RGBA8 render target.");
        return false;
    }

    D3D11_TEXTURE2D_DESC dsd = rtd;
    dsd.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
    dsd.BindFlags = D3D11_BIND_DEPTH_STENCIL;
    if (FAILED(dev->CreateTexture2D(&dsd, nullptr, &st.ds_tex)) ||
        FAILED(dev->CreateDepthStencilView(st.ds_tex.Get(), nullptr, &st.dsv))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_DSV_FAILED", "", 0, "Failed to allocate offscreen D24S8 depth buffer.");
        return false;
    }

    D3D11_TEXTURE2D_DESC std_desc = rtd;
    std_desc.Usage = D3D11_USAGE_STAGING;
    std_desc.BindFlags = 0;
    std_desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (FAILED(dev->CreateTexture2D(&std_desc, nullptr, &st.staging_tex))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_STAGING_FAILED", "", 0, "Failed to allocate D3D11 staging readback texture.");
        return false;
    }

    st.rt_w = w;
    st.rt_h = h;
    return true;
}

GpuShaderProgram *get_gpu_program(RenderDeviceState &st, df_prog_family_t family,
                                  df_view_debug_mode_t debug_mode, int skinned,
                                  df_diag_list_t *diags)
{
    int fam = (static_cast<int>(family) >= 0 && family < DF_PROG_FAMILY_COUNT) ? static_cast<int>(family) : 0;
    int dbg = (static_cast<int>(debug_mode) >= 0 && static_cast<int>(debug_mode) < 6) ? static_cast<int>(debug_mode) : 0;
    int skn = skinned ? 1 : 0;

    GpuShaderProgram &prog = st.programs[fam][dbg][skn];
    if (prog.ready) return &prog;

    CachedBytecode bc;
    if (!get_or_compile_bytecode(static_cast<df_prog_family_t>(fam),
                                 static_cast<df_view_debug_mode_t>(dbg),
                                 skn, bc, diags)) {
        return nullptr;
    }

    if (FAILED(st.device->CreateVertexShader(bc.vs.data(), bc.vs.size(), nullptr, &prog.vs)) ||
        FAILED(st.device->CreatePixelShader(bc.ps.data(), bc.ps.size(), nullptr, &prog.ps))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_CREATE_SHADER", "", 0,
                    "ID3D11Device::CreateVertexShader/CreatePixelShader failed.");
        return nullptr;
    }
    prog.ready = true;
    return &prog;
}

void sync_gpu_scene_resources(RenderDeviceState &st, const ScenePackage &scene)
{
    std::string key = scene.mod_dir + "|" + scene.target_name;
    if (st.gpu_scene_stamp != 0 && st.gpu_scene_stamp == scene.tree_stamp && st.gpu_scene_key == key &&
        st.world_gpu_meshes.size() == scene.world_meshes.size() &&
        st.bcm_gpu_meshes.size() == scene.bcm_meshes.size() &&
        st.aas_gpu_meshes.size() == scene.aas_meshes.size() &&
        st.hud_gpu_meshes.size() == scene.hud_meshes.size()) {
        return;
    }

    ID3D11Device *dev = st.device.Get();
    st.scene_tex_srvs.clear();
    st.scene_tex_srvs.resize(scene.textures.size());
    for (size_t i = 0; i < scene.textures.size(); ++i) {
        const TextureData &td = scene.textures[i];
        if (td.width == 0 || td.height == 0 || td.rgba.empty()) continue;
        if (td.is_cubemap && td.width == td.height &&
            td.rgba.size() >= static_cast<size_t>(td.width) * td.height * 24u) {
            st.scene_tex_srvs[i] = create_cubemap_srv(dev, td.width, td.rgba.data());
        } else if (!td.is_cubemap && td.rgba.size() >= static_cast<size_t>(td.width) * td.height * 4u) {
            st.scene_tex_srvs[i] = create_tex2d_srv(dev, td.width, td.height, td.rgba.data());
        }
    }

    auto upload_vec = [&](const std::vector<DrawMesh> &src, std::vector<GpuMeshBuffers> &dst) {
        dst.clear();
        dst.resize(src.size());
        for (size_t i = 0; i < src.size(); ++i) {
            upload_mesh_buffers(dev, src[i], dst[i]);
        }
    };
    upload_vec(scene.world_meshes, st.world_gpu_meshes);
    upload_vec(scene.bcm_meshes, st.bcm_gpu_meshes);
    upload_vec(scene.aas_meshes, st.aas_gpu_meshes);
    upload_vec(scene.hud_meshes, st.hud_gpu_meshes);

    st.gpu_scene_stamp = scene.tree_stamp;
    st.gpu_scene_key = std::move(key);
}

void update_dynamic_cb(ID3D11DeviceContext *ctx, ID3D11Buffer *buf, const void *src, size_t len)
{
    D3D11_MAPPED_SUBRESOURCE ms{};
    if (SUCCEEDED(ctx->Map(buf, 0, D3D11_MAP_WRITE_DISCARD, 0, &ms))) {
        std::memcpy(ms.pData, src, len);
        ctx->Unmap(buf, 0);
    }
}

/* Warm shared headless render contexts (index 0 = default GPU/fallback, index 1 = forced WARP) */
std::mutex g_warm_pool_mtx;
df_render_ctx_t g_warm_ctx[2]{};

} /* namespace */

df_render_ctx_t *acquire_warm_render_ctx(int prefer_warp, df_diag_list_t *diags)
{
    int slot = prefer_warp ? 1 : 0;
    std::lock_guard<std::mutex> lk(g_warm_pool_mtx);
    if (!g_warm_ctx[slot].initialized || !g_warm_ctx[slot].internal_state) {
        if (!df_render_init(&g_warm_ctx[slot], slot, diags)) {
            return nullptr;
        }
    }
    return &g_warm_ctx[slot];
}

const ScenePackage *get_or_load_cached_scene(df_render_ctx_t *rctx, df_core_ctx_t *core,
                                             const char *mod_dir, const char *target_name,
                                             df_diag_list_t *diags)
{
    if (!rctx || !rctx->initialized || !rctx->internal_state) return nullptr;
    auto *st = static_cast<RenderDeviceState *>(rctx->internal_state);
    std::lock_guard<std::mutex> lk(st->mtx);

    std::string mdir = mod_dir ? mod_dir : "";
    std::string targ = target_name ? target_name : "";
    uint64_t stamp = compute_mod_tree_stamp(mdir.c_str());

    if (st->has_cached_scene &&
        st->cached_scene.mod_dir == mdir &&
        st->cached_scene.target_name == targ &&
        st->cached_scene.tree_stamp == stamp &&
        stamp != 0) {
        return &st->cached_scene;
    }

    ScenePackage fresh;
    if (!load_scene_package(core, mdir.c_str(), targ.c_str(), fresh, diags)) {
        return nullptr;
    }
    fresh.tree_stamp = stamp ? stamp : 1ull;
    st->cached_scene = std::move(fresh);
    st->has_cached_scene = true;
    return &st->cached_scene;
}

bool execute_d3d11_passes(df_render_ctx_t *rctx,
                          const ScenePackage &scene,
                          int atlas_w, int atlas_h,
                          const float clear_rgba[4],
                          const ViewportPassDesc *passes, size_t pass_count,
                          uint8_t *out_rgba8,
                          df_diag_list_t *diags)
{
    if (!rctx || !rctx->initialized || !rctx->internal_state ||
        atlas_w <= 0 || atlas_h <= 0 || !out_rgba8) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_RENDER_INVALID_ARGS", "", 0, "Invalid arguments to execute_d3d11_passes.");
        return false;
    }

    auto *st = static_cast<RenderDeviceState *>(rctx->internal_state);
    std::lock_guard<std::mutex> lk(st->mtx);

    if (!ensure_render_targets(*st, atlas_w, atlas_h, diags)) return false;
    sync_gpu_scene_resources(*st, scene);

    ID3D11DeviceContext *ctx = st->ctx.Get();
    ID3D11RenderTargetView *rtv_ptr = st->rtv.Get();
    ctx->OMSetRenderTargets(1, &rtv_ptr, st->dsv.Get());
    ctx->ClearRenderTargetView(rtv_ptr, clear_rgba);
    ctx->ClearDepthStencilView(st->dsv.Get(), D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 1.0f, 0);

    ctx->IASetInputLayout(st->input_layout.Get());
    ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);

    ID3D11Buffer *cbs[3] = { st->cb_frame.Get(), st->cb_surface.Get(), st->cb_skin.Get() };
    ctx->VSSetConstantBuffers(0, 3, cbs);
    ctx->PSSetConstantBuffers(0, 2, cbs);
    ID3D11SamplerState *samp = st->samp_linear.Get();
    ctx->PSSetSamplers(0, 1, &samp);

    ID3D11ShaderResourceView *env_cube_srv = st->def_cube_srv.Get();
    if (scene.env_cubemap_tex >= 0 &&
        static_cast<size_t>(scene.env_cubemap_tex) < st->scene_tex_srvs.size() &&
        st->scene_tex_srvs[scene.env_cubemap_tex]) {
        env_cube_srv = st->scene_tex_srvs[scene.env_cubemap_tex].Get();
    }

    for (size_t pi = 0; pi < pass_count; ++pi) {
        const ViewportPassDesc &vp = passes[pi];
        if (vp.vp_w <= 0 || vp.vp_h <= 0) continue;

        D3D11_VIEWPORT d3d_vp{};
        d3d_vp.TopLeftX = static_cast<FLOAT>(vp.vp_x);
        d3d_vp.TopLeftY = static_cast<FLOAT>(vp.vp_y);
        d3d_vp.Width    = static_cast<FLOAT>(vp.vp_w);
        d3d_vp.Height   = static_cast<FLOAT>(vp.vp_h);
        d3d_vp.MinDepth = 0.0f;
        d3d_vp.MaxDepth = 1.0f;
        ctx->RSSetViewports(1, &d3d_vp);

        D3D11_RECT sc_rect{};
        sc_rect.left   = vp.vp_x;
        sc_rect.top    = vp.vp_y;
        sc_rect.right  = vp.vp_x + vp.vp_w;
        sc_rect.bottom = vp.vp_y + vp.vp_h;
        ctx->RSSetScissorRects(1, &sc_rect);

        df_hlsl_frame_cb_t fcb{};
        mat4_mul(vp.proj_mat, vp.view_mat, fcb.view_proj);
        std::memcpy(fcb.view_mat, vp.view_mat, sizeof(fcb.view_mat));
        mat4_invert(fcb.view_proj, fcb.inv_view_proj);
        fcb.camera_pos_time[0] = vp.eye.x;
        fcb.camera_pos_time[1] = vp.eye.y;
        fcb.camera_pos_time[2] = vp.eye.z;
        fcb.camera_pos_time[3] = vp.time_s;

        Vec3 sun_dir = v3_norm(Vec3{0.58f, -0.46f, 0.67f});
        fcb.sun_dir_intensity[0] = sun_dir.x;
        fcb.sun_dir_intensity[1] = sun_dir.y;
        fcb.sun_dir_intensity[2] = sun_dir.z;
        fcb.sun_dir_intensity[3] = vp.matte_lighting ? 2.4f : 2.8f;

        fcb.sun_color_ambient[0] = 1.00f;
        fcb.sun_color_ambient[1] = 0.97f;
        fcb.sun_color_ambient[2] = 0.92f;
        fcb.sun_color_ambient[3] = vp.matte_lighting ? 1.15f : 1.0f;

        fcb.debug_params[0] = static_cast<float>(vp.debug_mode);
        fcb.debug_params[1] = vp.exposure > 0.0f ? vp.exposure : 1.0f;
        fcb.debug_params[2] = (vp.show_wounds && scene.active_wound_count > 0) ? 1.0f : 0.0f;
        fcb.debug_params[3] = 0.0f;
        update_dynamic_cb(ctx, st->cb_frame.Get(), &fcb, sizeof(fcb));

        /* Upload skeletal pose matrices if any rigs exist */
        int uploaded_rig = -1;
        auto ensure_rig_skin = [&](int rig_idx) {
            if (rig_idx < 0 || static_cast<size_t>(rig_idx) >= scene.rigs.size()) return;
            if (uploaded_rig == rig_idx) return;
            SkinCbData skin_cb{};
            evaluate_rig_pose(scene.rigs[rig_idx], vp.anim_clip_idx, vp.anim_frame, skin_cb, nullptr);
            update_dynamic_cb(ctx, st->cb_skin.Get(), &skin_cb, sizeof(skin_cb));
            uploaded_rig = rig_idx;
        };

        /* Optional skybox dome pass first (DepthWrite = ZERO) */
        if (vp.draw_skybox && st->skybox_cube.index_count > 0 && vp.debug_mode == DF_VIEW_LIT_PBR) {
            GpuShaderProgram *sky_prog = get_gpu_program(*st, DF_PROG_SKYBOX_DEGAMMA, DF_VIEW_LIT_PBR, 0, diags);
            if (sky_prog) {
                df_hlsl_surface_cb_t scb{};
                mat4_identity(scb.model_mat);
                scb.model_mat[3]  = vp.eye.x;
                scb.model_mat[7]  = vp.eye.y;
                scb.model_mat[11] = vp.eye.z;
                scb.base_color_tint[0] = scb.base_color_tint[1] = scb.base_color_tint[2] = scb.base_color_tint[3] = 1.0f;
                scb.surface_flags[3] = 1.0f; /* DeGamma */
                update_dynamic_cb(ctx, st->cb_surface.Get(), &scb, sizeof(scb));

                ID3D11ShaderResourceView *srvs[6] = {
                    st->def_white_srv.Get(), st->def_normal_srv.Get(), st->def_spec_srv.Get(),
                    st->def_smooth_srv.Get(), st->def_black_srv.Get(), env_cube_srv
                };
                ctx->PSSetShaderResources(0, 6, srvs);
                ctx->RSSetState(st->rs_cull_none.Get());
                ctx->OMSetDepthStencilState(st->dss_trans.Get(), 0);
                const float bf[4] = {0, 0, 0, 0};
                ctx->OMSetBlendState(st->bs_opaque.Get(), bf, 0xFFFFFFFFu);
                ctx->VSSetShader(sky_prog->vs.Get(), nullptr, 0);
                ctx->PSSetShader(sky_prog->ps.Get(), nullptr, 0);

                UINT stride = sizeof(df_render_vertex_t), offset = 0;
                ID3D11Buffer *vb = st->skybox_cube.vb.Get();
                ctx->IASetVertexBuffers(0, 1, &vb, &stride, &offset);
                ctx->IASetIndexBuffer(st->skybox_cube.ib.Get(), DXGI_FORMAT_R32_UINT, 0);
                ctx->DrawIndexed(st->skybox_cube.index_count, 0, 0);
            }
        }

        const std::vector<DrawMesh> *meshes = &scene.world_meshes;
        const std::vector<GpuMeshBuffers> *gpu_meshes = &st->world_gpu_meshes;
        if (vp.content == PassContentKind::CollisionBcm8) {
            meshes = &scene.bcm_meshes;
            gpu_meshes = &st->bcm_gpu_meshes;
        } else if (vp.content == PassContentKind::NavAas2) {
            meshes = &scene.aas_meshes;
            gpu_meshes = &st->aas_gpu_meshes;
        } else if (vp.content == PassContentKind::Hud2D) {
            meshes = &scene.hud_meshes;
            gpu_meshes = &st->hud_gpu_meshes;
        }

        /* Two-subpass ordering: subpass 0 = opaque/cutout, subpass 1 = translucent (or single painter pass for HUD) */
        int max_subpass = (vp.content == PassContentKind::Hud2D) ? 1 : 2;
        for (int subpass = 0; subpass < max_subpass; ++subpass) {
            for (size_t mi = 0; mi < meshes->size(); ++mi) {
                const DrawMesh &dm = (*meshes)[mi];
                const GpuMeshBuffers &gm = (*gpu_meshes)[mi];
                if (gm.index_count == 0 || !gm.vb || !gm.ib) continue;

                MaterialDesc default_mat;
                const MaterialDesc &mat = (dm.material_idx >= 0 &&
                                           static_cast<size_t>(dm.material_idx) < scene.materials.size())
                                          ? scene.materials[dm.material_idx]
                                          : default_mat;

                bool is_trans_draw = (mat.alpha_mode == 2) ||
                                     (vp.content == PassContentKind::CollisionBcm8 && (dm.bcm_contents_mask & 0x01u) == 0u);
                if (vp.content != PassContentKind::Hud2D) {
                    if (subpass == 0 && is_trans_draw) continue;
                    if (subpass == 1 && !is_trans_draw) continue;
                }

                df_prog_family_t fam = dm.is_skybox ? DF_PROG_SKYBOX_DEGAMMA : mat.family;
                int skn = (dm.skinned && dm.rig_idx >= 0) ? 1 : 0;
                if (skn) ensure_rig_skin(dm.rig_idx);

                GpuShaderProgram *prog = get_gpu_program(*st, fam, vp.debug_mode, skn, diags);
                if (!prog) return false;

                df_hlsl_surface_cb_t scb{};
                std::memcpy(scb.model_mat, dm.model_mat, sizeof(scb.model_mat));
                std::memcpy(scb.base_color_tint, mat.base_color_tint, sizeof(scb.base_color_tint));
                std::memcpy(scb.emissive_color2, mat.emissive_color2, sizeof(scb.emissive_color2));
                scb.pbr_params[0] = mat.smoothness_scale;
                scb.pbr_params[1] = mat.spec_scale;
                scb.pbr_params[2] = mat.alphatest_ref;
                scb.pbr_params[3] = static_cast<float>(mat.alpha_mode);

                bool has_alpha_hazard = false;
                if (mat.alpha_mode == 0 && mat.albedo_tex >= 0 &&
                    static_cast<size_t>(mat.albedo_tex) < scene.textures.size()) {
                    has_alpha_hazard = scene.textures[mat.albedo_tex].is_binary_alpha_cutout();
                }
                scb.surface_flags[0] = (mat.twosided || dm.is_hud_2d || dm.is_aas_nav || dm.bcm_contents_mask != 0) ? 1.0f : 0.0f;
                scb.surface_flags[1] = has_alpha_hazard ? 1.0f : 0.0f;
                scb.surface_flags[2] = static_cast<float>(dm.bcm_contents_mask);
                scb.surface_flags[3] = mat.skybox_degamma ? 1.0f : 0.0f;
                std::memcpy(scb.flipbook_refract, mat.flipbook_refract, sizeof(scb.flipbook_refract));
                std::memcpy(scb.wound_spheres, scene.wound_spheres, sizeof(scb.wound_spheres));
                std::memcpy(scb.wound_ellipsoids, scene.wound_ellipsoids, sizeof(scb.wound_ellipsoids));
                update_dynamic_cb(ctx, st->cb_surface.Get(), &scb, sizeof(scb));

                auto pick_srv = [&](int tidx, ID3D11ShaderResourceView *fallback) -> ID3D11ShaderResourceView * {
                    if (tidx >= 0 && static_cast<size_t>(tidx) < st->scene_tex_srvs.size() && st->scene_tex_srvs[tidx]) {
                        return st->scene_tex_srvs[tidx].Get();
                    }
                    return fallback;
                };
                ID3D11ShaderResourceView *emi_fallback =
                    (mat.is_emissive && mat.emissive_tex < 0) ? st->def_white_srv.Get() : st->def_black_srv.Get();
                ID3D11ShaderResourceView *cube_srv = pick_srv(mat.cube_tex, env_cube_srv);

                ID3D11ShaderResourceView *srvs[6] = {
                    pick_srv(mat.albedo_tex, st->def_white_srv.Get()),
                    pick_srv(mat.normal_tex, st->def_normal_srv.Get()),
                    pick_srv(mat.spec_tex, st->def_spec_srv.Get()),
                    pick_srv(mat.smooth_tex, st->def_smooth_srv.Get()),
                    pick_srv(mat.emissive_tex, emi_fallback),
                    cube_srv
                };
                ctx->PSSetShaderResources(0, 6, srvs);

                bool disable_cull = mat.twosided ||
                                    vp.debug_mode == DF_VIEW_ALPHA_BACKFACE_HAZARD ||
                                    vp.content != PassContentKind::WorldMeshes;
                ctx->RSSetState(disable_cull ? st->rs_cull_none.Get() : st->rs_cull_back.Get());

                const float bf[4] = {0, 0, 0, 0};
                if (vp.content == PassContentKind::Hud2D) {
                    ctx->OMSetDepthStencilState(st->dss_no_depth.Get(), 0);
                    ctx->OMSetBlendState(st->bs_alpha.Get(), bf, 0xFFFFFFFFu);
                } else if (is_trans_draw && vp.debug_mode != DF_VIEW_ALPHA_BACKFACE_HAZARD &&
                           vp.debug_mode != DF_VIEW_EMISSIVE_HDR) {
                    ctx->OMSetDepthStencilState(st->dss_trans.Get(), 0);
                    ctx->OMSetBlendState(st->bs_alpha.Get(), bf, 0xFFFFFFFFu);
                } else {
                    ctx->OMSetDepthStencilState(st->dss_opaque.Get(), 0);
                    ctx->OMSetBlendState(st->bs_opaque.Get(), bf, 0xFFFFFFFFu);
                }

                ctx->VSSetShader(prog->vs.Get(), nullptr, 0);
                ctx->PSSetShader(prog->ps.Get(), nullptr, 0);

                UINT stride = sizeof(df_render_vertex_t), offset = 0;
                ID3D11Buffer *vb = gm.vb.Get();
                ctx->IASetVertexBuffers(0, 1, &vb, &stride, &offset);
                ctx->IASetIndexBuffer(gm.ib.Get(), DXGI_FORMAT_R32_UINT, 0);
                ctx->DrawIndexed(gm.index_count, 0, 0);
            }
        }
    }

    /* Single staging copy & readback across all viewports */
    ctx->CopyResource(st->staging_tex.Get(), st->rt_tex.Get());
    D3D11_MAPPED_SUBRESOURCE mapped{};
    HRESULT hr = ctx->Map(st->staging_tex.Get(), 0, D3D11_MAP_READ, 0, &mapped);
    if (FAILED(hr) || !mapped.pData) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_READBACK_FAILED", "", 0,
                    "Failed to map offscreen D3D11 staging texture for CPU readback.");
        return false;
    }
    const uint8_t *src_rows = static_cast<const uint8_t *>(mapped.pData);
    size_t dst_pitch = static_cast<size_t>(atlas_w) * 4u;
    for (int y = 0; y < atlas_h; ++y) {
        std::memcpy(out_rgba8 + static_cast<size_t>(y) * dst_pitch,
                    src_rows + static_cast<size_t>(y) * mapped.RowPitch,
                    dst_pitch);
    }
    ctx->Unmap(st->staging_tex.Get(), 0);
    return true;
}

} /* namespace df_render */

/* --------------------------------------------------------------------------
 * Public C API: df_render_init, df_render_shutdown, df_render_viewport_rgba
 * -------------------------------------------------------------------------- */

extern "C" int df_render_init(df_render_ctx_t *rctx, int prefer_warp, df_diag_list_t *diags)
{
    if (!rctx) return 0;
    if (rctx->initialized && rctx->internal_state) {
        df_render_shutdown(rctx);
    }
    std::memset(rctx, 0, sizeof(*rctx));

    auto st = std::make_unique<df_render::RenderDeviceState>();
    const D3D_FEATURE_LEVEL levels[] = {
        D3D_FEATURE_LEVEL_11_1,
        D3D_FEATURE_LEVEL_11_0
    };
    UINT create_flags = D3D11_CREATE_DEVICE_BGRA_SUPPORT;
    HRESULT hr = E_FAIL;
    bool used_warp = false;

    if (!prefer_warp) {
        hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, create_flags,
                               levels, 2, D3D11_SDK_VERSION,
                               &st->device, &st->feature_level, &st->ctx);
        if (FAILED(hr)) {
            /* Retry with FL 11_0 only before falling back to WARP */
            hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, create_flags,
                                   &levels[1], 1, D3D11_SDK_VERSION,
                                   &st->device, &st->feature_level, &st->ctx);
        }
    }

    if (prefer_warp || FAILED(hr) || !st->device) {
        used_warp = true;
        hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, create_flags,
                               levels, 2, D3D11_SDK_VERSION,
                               &st->device, &st->feature_level, &st->ctx);
        if (FAILED(hr)) {
            hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, create_flags,
                                   &levels[1], 1, D3D11_SDK_VERSION,
                                   &st->device, &st->feature_level, &st->ctx);
        }
    }

    if (FAILED(hr) || !st->device || !st->ctx) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_D3D11_DEVICE_FAILED", "", 0,
                    "Failed to initialize swapchainless D3D11 hardware or WARP device.");
        return 0;
    }

    /* Query IDXGIAdapter::GetDesc to record pure-ASCII adapter_name and detect Basic Render Driver */
    std::snprintf(rctx->adapter_name, sizeof(rctx->adapter_name), "%s",
                  used_warp ? "Microsoft Basic Render Driver (WARP)" : "D3D11 Hardware Adapter");
    df_render::ComPtr<IDXGIDevice> dxgi_dev;
    if (SUCCEEDED(st->device.As(&dxgi_dev)) && dxgi_dev) {
        df_render::ComPtr<IDXGIAdapter> adapter;
        if (SUCCEEDED(dxgi_dev->GetAdapter(&adapter)) && adapter) {
            DXGI_ADAPTER_DESC adesc{};
            if (SUCCEEDED(adapter->GetDesc(&adesc))) {
                size_t pos = 0;
                for (size_t i = 0; i < 128 && adesc.Description[i] != L'\0' && pos + 1 < sizeof(rctx->adapter_name); ++i) {
                    wchar_t wc = adesc.Description[i];
                    rctx->adapter_name[pos++] = (wc >= 32 && wc <= 126) ? static_cast<char>(wc) : '?';
                }
                rctx->adapter_name[pos] = '\0';
                if (adesc.VendorId == 0x1414 && adesc.DeviceId == 0x008C) {
                    used_warp = true;
                }
            }
        }
    }

    if (!df_render::init_pipeline_objects(*st, diags)) {
        return 0;
    }

    rctx->initialized = 1;
    rctx->using_warp = used_warp ? 1 : 0;
    rctx->internal_state = st.release();
    return 1;
}

extern "C" void df_render_shutdown(df_render_ctx_t *rctx)
{
    if (!rctx) return;
    if (rctx->internal_state) {
        auto *st = static_cast<df_render::RenderDeviceState *>(rctx->internal_state);
        delete st;
    }
    std::memset(rctx, 0, sizeof(*rctx));
}

extern "C" int df_render_viewport_rgba(df_render_ctx_t *rctx, df_core_ctx_t *core,
                                       const char *mod_dir, const char *target_asset,
                                       const df_viewport_camera_t *cam,
                                       int width, int height, uint8_t *out_rgba, df_diag_list_t *diags)
{
    if (!rctx || !rctx->initialized || !rctx->internal_state ||
        width <= 0 || height <= 0 || !out_rgba) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VIEWPORT_INVALID_ARGS", mod_dir ? mod_dir : "", 0,
                    "Invalid render context or dimensions for df_render_viewport_rgba.");
        return 0;
    }

    const df_render::ScenePackage *scene =
        df_render::get_or_load_cached_scene(rctx, core, mod_dir ? mod_dir : "", target_asset ? target_asset : "", diags);
    if (!scene) return 0;

    df_render::ViewportPassDesc pass{};
    pass.vp_x = 0;
    pass.vp_y = 0;
    pass.vp_w = width;
    pass.vp_h = height;
    pass.debug_mode = cam ? cam->debug_mode : DF_VIEW_LIT_PBR;
    pass.time_s = cam ? cam->time_s : 0.0f;
    pass.exposure = 1.0f;
    pass.show_wounds = (scene->active_wound_count > 0);

    if (pass.debug_mode == DF_VIEW_COLLISION_BCM8 && !scene->bcm_meshes.empty()) {
        pass.content = df_render::PassContentKind::CollisionBcm8;
    } else if (pass.debug_mode == DF_VIEW_NAV_AAS2 && !scene->aas_meshes.empty()) {
        pass.content = df_render::PassContentKind::NavAas2;
    } else if (scene->detected_preset == DF_SHEET_HUD && scene->world_meshes.empty() && !scene->hud_meshes.empty()) {
        pass.content = df_render::PassContentKind::Hud2D;
    } else {
        pass.content = df_render::PassContentKind::WorldMeshes;
        pass.draw_skybox = (scene->detected_preset == DF_SHEET_MODULE);
    }

    if (pass.content == df_render::PassContentKind::Hud2D) {
        df_render::mat4_identity(pass.view_mat);
        df_render::mat4_ortho_off_center_d3d(0.0f, scene->hud_frame_w, scene->hud_frame_h, 0.0f,
                                             -100.0f, 100.0f, pass.proj_mat);
    } else {
        df_render::Vec3 center = scene->visual_bounds.valid() ? scene->visual_bounds.center() : df_render::Vec3{0, 0, 32.0f};
        float rad = scene->visual_bounds.valid() ? std::max(scene->visual_bounds.radius(), 16.0f) : 48.0f;
        df_render::Vec3 eye = { center.x + rad * 2.1f, center.y - rad * 1.4f, center.z + rad * 0.75f };
        df_render::Vec3 target = center;
        float fov_y = 45.0f;

        if (cam) {
            df_render::Vec3 ce{cam->eye[0], cam->eye[1], cam->eye[2]};
            df_render::Vec3 ct{cam->target[0], cam->target[1], cam->target[2]};
            if (df_render::v3_len(df_render::v3_sub(ce, ct)) > 1e-3f) {
                eye = ce;
                target = ct;
            }
            if (cam->fov_y_deg > 5.0f && cam->fov_y_deg < 170.0f) {
                fov_y = cam->fov_y_deg;
            }
        }
        pass.eye = eye;
        float dist = df_render::v3_len(df_render::v3_sub(eye, target));
        float zn = std::max(0.25f, std::min(2.0f, dist * 0.01f));
        float zf = std::max(4000.0f, dist + rad * 12.0f);
        df_render::mat4_look_at_zup(eye, target, pass.view_mat);
        df_render::mat4_perspective_d3d(fov_y, static_cast<float>(width) / static_cast<float>(height),
                                        zn, zf, pass.proj_mat);
    }

    if (scene->idle_clip_idx >= 0) {
        pass.anim_clip_idx = scene->idle_clip_idx;
        pass.anim_frame = 0;
    }

    const float clear_c[4] = { 0.075f, 0.082f, 0.098f, 1.0f };
    return df_render::execute_d3d11_passes(rctx, *scene, width, height, clear_c, &pass, 1, out_rgba, diags) ? 1 : 0;
}
