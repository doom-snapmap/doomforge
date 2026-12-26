/* rp_hlsl_builder.cpp -- Pure-ASCII HLSL SM5 generator for all 8 DOOM 2016 .rp
 * shader program families, GPU 4-bone skeletal skinning, 20-sphere + 3-ellipsoid
 * living-wound gore shading, skybox DeGamma, and all 6 diagnostic view passes.
 */
#include "rp_hlsl_internal.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace {

struct HlslBuf {
    char  *data;
    size_t len;
    size_t cap;
    int    oom;
};

static void hbuf_init(HlslBuf *b)
{
    b->data = NULL;
    b->len = 0;
    b->cap = 0;
    b->oom = 0;
}

static int hbuf_reserve(HlslBuf *b, size_t extra)
{
    if (b->oom) return 0;
    size_t need = b->len + extra + 1u;
    if (need <= b->cap) return 1;
    size_t new_cap = b->cap ? b->cap : 16384u;
    while (new_cap < need) {
        new_cap *= 2u;
    }
    char *next = (char *)realloc(b->data, new_cap);
    if (!next) {
        b->oom = 1;
        return 0;
    }
    b->data = next;
    b->cap = new_cap;
    return 1;
}

static void hbuf_puts(HlslBuf *b, const char *s)
{
    if (!s || b->oom) return;
    size_t n = strlen(s);
    if (!hbuf_reserve(b, n)) return;
    memcpy(b->data + b->len, s, n);
    b->len += n;
    b->data[b->len] = '\0';
}

static void hbuf_printf(HlslBuf *b, const char *fmt, ...)
{
    if (b->oom) return;
    char stack_buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(stack_buf, sizeof(stack_buf), fmt, ap);
    va_end(ap);
    if (n < 0) {
        b->oom = 1;
        return;
    }
    if ((size_t)n < sizeof(stack_buf)) {
        if (!hbuf_reserve(b, (size_t)n)) return;
        memcpy(b->data + b->len, stack_buf, (size_t)n);
        b->len += (size_t)n;
        b->data[b->len] = '\0';
        return;
    }
    if (!hbuf_reserve(b, (size_t)n)) return;
    va_start(ap, fmt);
    vsnprintf(b->data + b->len, (size_t)n + 1u, fmt, ap);
    va_end(ap);
    b->len += (size_t)n;
}

static const char *debug_mode_name(df_view_debug_mode_t mode)
{
    static const char *const k_modes[RP_DEBUG_MODE_COUNT] = {
        "lit_pbr",
        "alpha_backface_hazard",
        "emissive_hdr",
        "collision_bcm8",
        "nav_aas2",
        "wireframe_uv"
    };
    if ((int)mode < 0 || (int)mode >= RP_DEBUG_MODE_COUNT) return "unknown";
    return k_modes[(int)mode];
}

static void emit_common_preamble(HlslBuf *b, df_prog_family_t family,
                                 df_view_debug_mode_t debug_mode, int is_skinned)
{
    hbuf_printf(b,
        "/* DOOM 2016 .rp -> HLSL SM5 (%s | view=%s | skinned=%d)\n"
        " * Matrix convention: row_major float4x4 with column-vector mul(M, v),\n"
        " * matching C float[16] row-major arrays with translation at [3],[7],[11].\n"
        " */\n"
        "#define DF_PROG_FAMILY %d\n"
        "#define DF_COMPILED_DEBUG_MODE %d\n"
        "#define DF_SKINNED %d\n\n",
        df_shader_family_name(family),
        debug_mode_name(debug_mode),
        is_skinned,
        (int)family,
        (int)debug_mode,
        is_skinned);

    hbuf_puts(b,
        "cbuffer FrameCB : register(b0)\n"
        "{\n"
        "    row_major float4x4 view_proj;\n"
        "    row_major float4x4 view_mat;\n"
        "    row_major float4x4 inv_view_proj;\n"
        "    float4 camera_pos_time;   /* xyz = world eye, w = time_s */\n"
        "    float4 sun_dir_intensity; /* xyz = normalized sun dir, w = sun intensity */\n"
        "    float4 sun_color_ambient; /* rgb = sun color, w = ambient sky scale */\n"
        "    float4 debug_params;      /* x = debug_mode, y = exposure, z = show_wounds, w = pad */\n"
        "};\n\n"
        "cbuffer SurfaceCB : register(b1)\n"
        "{\n"
        "    row_major float4x4 model_mat;\n"
        "    float4 base_color_tint;      /* rgba albedo multiplier */\n"
        "    float4 emissive_color2;      /* rgb = color2 multiplier, w = emissive_power */\n"
        "    float4 pbr_params;           /* x = smoothness_scale, y = spec_scale, z = alphatest_ref, w = alpha_mode */\n"
        "    float4 surface_flags;        /* x = twosided, y = has_alpha_tex_hazard, z = bcm_contents_mask, w = skybox_degamma */\n"
        "    float4 flipbook_refract;     /* x = frame_cols, y = frame_rows, z = frame_idx, w = refract_ior */\n"
        "    float4 wound_spheres[20];    /* xyz = model-space wound center (A..T), w = radius (<=0 inactive) */\n"
        "    float4 wound_ellipsoids[3];  /* xyz = inv radii, w = active flag */\n"
        "};\n\n"
        "cbuffer SkinCB : register(b2)\n"
        "{\n"
        "    row_major float4x4 joint_mats[256];\n"
        "};\n\n"
        "Texture2D    tex_albedo     : register(t0);\n"
        "Texture2D    tex_normal     : register(t1);\n"
        "Texture2D    tex_specular   : register(t2);\n"
        "Texture2D    tex_smoothness : register(t3);\n"
        "Texture2D    tex_emissive   : register(t4);\n"
        "TextureCube  tex_env_cube   : register(t5);\n"
        "SamplerState samp_linear    : register(s0);\n\n"
        "struct VSInput\n"
        "{\n"
        "    float3 pos     : POSITION0;\n"
        "    float3 normal  : NORMAL0;\n"
        "    float4 tangent : TANGENT0;\n"
        "    float2 uv0     : TEXCOORD0;\n"
        "    float2 uv1     : TEXCOORD1;\n"
        "    float4 color   : COLOR0;\n"
        "    uint4  joints  : BLENDINDICES0;\n"
        "    float4 weights : BLENDWEIGHT0;\n"
        "};\n\n"
        "struct PSInput\n"
        "{\n"
        "    float4 sv_pos     : SV_POSITION;\n"
        "    float3 world_pos  : TEXCOORD0;\n"
        "    float3 model_pos  : TEXCOORD1;\n"
        "    float3 world_norm : TEXCOORD2;\n"
        "    float4 world_tan  : TEXCOORD3;\n"
        "    float2 uv0        : TEXCOORD4;\n"
        "    float2 uv1        : TEXCOORD5;\n"
        "    float4 color      : COLOR0;\n"
        "};\n\n");

    hbuf_puts(b,
        "static const float DF_PI = 3.14159265359f;\n\n"
        "float3 df_safe_norm3(float3 v, float3 fallback)\n"
        "{\n"
        "    float len2 = dot(v, v);\n"
        "    return (len2 > 1e-12f) ? (v * rsqrt(len2)) : fallback;\n"
        "}\n\n"
        "float4 df_vertex_color(float4 c)\n"
        "{\n"
        "    return (dot(c, c) > 1e-6f) ? c : float4(1.0f, 1.0f, 1.0f, 1.0f);\n"
        "}\n\n"
        "/* DOOM 2016 SRGBlinearApprox polynomial used by particles.rp / modelframes.rp */\n"
        "float3 df_srgb_approx_to_linear(float3 c)\n"
        "{\n"
        "    c = max(c, 0.0f);\n"
        "    return c * (c * (c * 0.305306011f + 0.682171111f) + 0.012522878f);\n"
        "}\n\n"
        "float df_linear_to_srgb1(float v)\n"
        "{\n"
        "    v = saturate(v);\n"
        "    return (v <= 0.0031308f) ? (v * 12.92f) : (1.055f * pow(abs(v), 1.0f / 2.4f) - 0.055f);\n"
        "}\n\n"
        "float3 df_linear_to_srgb(float3 c)\n"
        "{\n"
        "    return float3(df_linear_to_srgb1(c.r), df_linear_to_srgb1(c.g), df_linear_to_srgb1(c.b));\n"
        "}\n\n"
        "float3 df_aces_tonemap(float3 x)\n"
        "{\n"
        "    x = max(x, 0.0f);\n"
        "    return saturate((x * (2.51f * x + 0.03f)) / (x * (2.43f * x + 0.59f) + 0.14f));\n"
        "}\n\n"
        "void df_flipbook_uvs(float2 base_uv, float3 fb_parms,\n"
        "                     out float2 uv0_out, out float2 uv1_out, out float frame_lerp)\n"
        "{\n"
        "    float cols = max(floor(fb_parms.x + 0.5f), 1.0f);\n"
        "    float rows = max(floor(fb_parms.y + 0.5f), 1.0f);\n"
        "    float count = cols * rows;\n"
        "    if (count <= 1.0f) {\n"
        "        uv0_out = base_uv;\n"
        "        uv1_out = base_uv;\n"
        "        frame_lerp = 0.0f;\n"
        "        return;\n"
        "    }\n"
        "    float cell = max(fb_parms.z, 0.0f);\n"
        "    float f_floor = floor(cell);\n"
        "    float idx0 = f_floor - count * floor(f_floor / count);\n"
        "    float idx1 = idx0 + 1.0f;\n"
        "    if (idx1 >= count) idx1 = 0.0f;\n"
        "    float2 grid = float2(cols, rows);\n"
        "    float2 tile0 = float2(idx0 - cols * floor(idx0 / cols), floor(idx0 / cols));\n"
        "    float2 tile1 = float2(idx1 - cols * floor(idx1 / cols), floor(idx1 / cols));\n"
        "    float2 local_uv = clamp(frac(base_uv), 0.002f, 0.998f);\n"
        "    uv0_out = (tile0 + local_uv) / grid;\n"
        "    uv1_out = (tile1 + local_uv) / grid;\n"
        "    frame_lerp = frac(cell);\n"
        "}\n\n"
        "float3 df_reconstruct_world_normal(PSInput pin, float2 norm_rg_sample, bool is_front_face,\n"
        "                                   out float3 out_geom_n, out float3 out_tangent_w)\n"
        "{\n"
        "    float3 Ng = df_safe_norm3(pin.world_norm, float3(0.0f, 0.0f, 1.0f));\n"
        "    if (!is_front_face && abs(surface_flags.x) > 0.5f) {\n"
        "        Ng = -Ng;\n"
        "    }\n"
        "    float3 Tw = df_safe_norm3(pin.world_tan.xyz - Ng * dot(pin.world_tan.xyz, Ng),\n"
        "                              float3(1.0f, 0.0f, 0.0f));\n"
        "    float3 Bw = cross(Ng, Tw) * pin.world_tan.w;\n"
        "    if (!is_front_face && abs(surface_flags.x) > 0.5f) {\n"
        "        Bw = -Bw;\n"
        "    }\n"
        "    float2 n_xy = norm_rg_sample * 2.0f - 1.0f;\n"
        "    float  n_z  = sqrt(saturate(1.0f - dot(n_xy, n_xy)));\n"
        "    out_geom_n = Ng;\n"
        "    out_tangent_w = Tw;\n"
        "    return df_safe_norm3(Tw * n_xy.x + Bw * n_xy.y + Ng * n_z, Ng);\n"
        "}\n\n"
        "float3 df_eval_ggx_pbr(float3 N, float3 V, float3 albedo, float3 F0, float smoothness, float cavity_ao)\n"
        "{\n"
        "    float roughness = max(0.04f, 1.0f - smoothness);\n"
        "    float3 L = df_safe_norm3(sun_dir_intensity.xyz, float3(0.38f, -0.48f, 0.79f));\n"
        "    float sun_int = max(sun_dir_intensity.w, 0.0f);\n"
        "    float3 sun_col = max(sun_color_ambient.rgb, 0.0f) * sun_int;\n"
        "    float3 H = df_safe_norm3(V + L, N);\n"
        "    float NdotL = saturate(dot(N, L));\n"
        "    float NdotV = max(dot(N, V), 1e-4f);\n"
        "    float NdotH = saturate(dot(N, H));\n"
        "    float VdotH = saturate(dot(V, H));\n\n"
        "    float a = roughness * roughness;\n"
        "    float a2 = a * a;\n"
        "    float d_term = NdotH * NdotH * (a2 - 1.0f) + 1.0f;\n"
        "    float D = a2 / max(DF_PI * d_term * d_term, 1e-6f);\n\n"
        "    float k = roughness + 1.0f;\n"
        "    k = (k * k) * 0.125f;\n"
        "    float G_V = NdotV / (NdotV * (1.0f - k) + k);\n"
        "    float G_L = NdotL / (NdotL * (1.0f - k) + k);\n"
        "    float G = G_V * G_L;\n\n"
        "    float3 F = F0 + (1.0f - F0) * pow(saturate(1.0f - VdotH), 5.0f);\n"
        "    float3 spec_brdf = (D * G * F) / max(4.0f * NdotV * NdotL, 1e-4f);\n"
        "    float max_f0 = max(F0.r, max(F0.g, F0.b));\n"
        "    float3 kD = saturate(1.0f - F) * saturate(1.0f - max_f0 * 0.5f);\n"
        "    float3 direct_lit = (kD * (albedo / DF_PI) + spec_brdf) * sun_col * NdotL;\n\n"
        "    float amb_scale = max(sun_color_ambient.w, 0.0f);\n"
        "    float hemi = N.z * 0.5f + 0.5f;\n"
        "    float3 hemi_irr = lerp(float3(0.18f, 0.16f, 0.15f), float3(0.68f, 0.75f, 0.88f), hemi);\n"
        "    float3 env_diff = tex_env_cube.SampleLevel(samp_linear, N, 5.0f).rgb;\n"
        "    float3 ambient_diff = albedo * (hemi_irr * 0.55f + env_diff * 0.45f) * amb_scale * saturate(1.0f - max_f0 * 0.5f);\n\n"
        "    float3 R = reflect(-V, N);\n"
        "    float3 env_spec = tex_env_cube.SampleLevel(samp_linear, R, roughness * 6.0f).rgb;\n"
        "    float3 sm3 = float3(smoothness, smoothness, smoothness);\n"
        "    float3 F_ibl = F0 + (max(sm3, F0) - F0) * pow(saturate(1.0f - NdotV), 5.0f);\n"
        "    float3 ambient_spec = env_spec * F_ibl * max(amb_scale, 0.20f);\n\n"
        "    return direct_lit + (ambient_diff + ambient_spec) * cavity_ao;\n"
        "}\n\n");

    /* 20-sphere wound3PosA..T + 3-ellipsoid living-wound evaluator (F-803 + layered.rp ml_ember blood) */
    hbuf_puts(b,
        "void df_apply_living_wounds(float3 model_pos, inout float3 albedo, inout float3 F0,\n"
        "                            inout float smoothness, inout float3 N, out float cavity_ao)\n"
        "{\n"
        "    cavity_ao = 1.0f;\n"
        "    if (debug_params.z <= 0.5f) {\n"
        "        return;\n"
        "    }\n"
        "    float wound_blood = 0.0f;\n"
        "    float wound_cavity = 0.0f;\n"
        "    float3 wound_norm_acc = float3(0.0f, 0.0f, 0.0f);\n\n"
        "    /* 16 general slots (A..H = 0..7, K..R = 10..17) + 4 special slots (I,J = 8,9, S,T = 18,19).\n"
        "     * Inactive sentinel: w <= 0 or DOOM 2016 idGoreComponent clear (0, -999, 0, 1). */\n"
        "    [unroll]\n"
        "    for (int wi = 0; wi < 20; ++wi) {\n"
        "        float4 sp = wound_spheres[wi];\n"
        "        if (sp.w > 1e-4f && sp.y > -900.0f) {\n"
        "            float3 delta = model_pos - sp.xyz;\n"
        "            float ratio = length(delta) / sp.w;\n"
        "            float rim = saturate(1.0f - (ratio - 0.82f) / 0.63f);\n"
        "            float cav = saturate(1.0f - ratio);\n"
        "            wound_blood = max(wound_blood, rim);\n"
        "            wound_cavity = max(wound_cavity, cav);\n"
        "            if (cav > 0.0f) {\n"
        "                float3 local_rad = df_safe_norm3(delta, float3(0.0f, 0.0f, 1.0f));\n"
        "                float3 world_rad = df_safe_norm3(mul(model_mat, float4(local_rad, 0.0f)).xyz, N);\n"
        "                wound_norm_acc += (-world_rad) * cav;\n"
        "            }\n"
        "        }\n"
        "    }\n\n"
        "    /* 3 wound ellipsoids (xyz = inv radii, w = active flag) */\n"
        "    float3 el_anchor = (wound_spheres[8].w > 1e-4f && wound_spheres[8].y > -900.0f)\n"
        "                       ? wound_spheres[8].xyz : float3(0.0f, 0.0f, 0.0f);\n"
        "    [unroll]\n"
        "    for (int ei = 0; ei < 3; ++ei) {\n"
        "        float4 el = wound_ellipsoids[ei];\n"
        "        if (el.w > 0.5f && dot(el.xyz, el.xyz) > 1e-8f) {\n"
        "            float3 q0 = (model_pos - el_anchor) * el.xyz;\n"
        "            float3 q1 = model_pos * el.xyz;\n"
        "            float eratio = min(length(q0), length(q1));\n"
        "            float erim = saturate(1.0f - (eratio - 0.82f) / 0.63f);\n"
        "            float ecav = saturate(1.0f - eratio);\n"
        "            wound_blood = max(wound_blood, erim);\n"
        "            wound_cavity = max(wound_cavity, ecav);\n"
        "        }\n"
        "    }\n\n"
        "    if (wound_blood > 1e-4f) {\n"
        "        float wb2 = wound_blood * wound_blood;\n"
        "        float rim_band = saturate(wound_blood - wound_cavity) * 2.0f;\n"
        "        float3 flesh_rim = float3(0.58f, 0.035f, 0.025f);\n"
        "        float3 deep_gore = float3(0.16f, 0.005f, 0.005f);\n"
        "        float3 gore_col = lerp(float3(0.40f, 0.015f, 0.012f), deep_gore, wound_cavity);\n"
        "        gore_col = lerp(gore_col, flesh_rim, saturate(rim_band * 0.65f));\n"
        "        albedo = lerp(albedo, gore_col, saturate(wound_blood * 0.94f));\n"
        "        /* DOOM 2016 layered.rp ml_ember blood wetness constants: spec -> 0.02, smoothness -> 0.75 */\n"
        "        F0 = lerp(F0, float3(0.02f, 0.02f, 0.02f), wb2);\n"
        "        smoothness = lerp(smoothness, 0.75f, wb2);\n"
        "        cavity_ao = lerp(1.0f, 0.28f, wound_cavity * 0.85f);\n"
        "        if (dot(wound_norm_acc, wound_norm_acc) > 1e-8f) {\n"
        "            N = df_safe_norm3(lerp(N, df_safe_norm3(wound_norm_acc, N), wound_cavity * 0.60f), N);\n"
        "        }\n"
        "    }\n"
        "}\n\n");
}

static void emit_vertex_shader(HlslBuf *b, df_prog_family_t family)
{
    hbuf_puts(b,
        "PSInput VSMain(VSInput vin)\n"
        "{\n"
        "    PSInput vout;\n"
        "    float3 m_pos  = vin.pos;\n"
        "    float3 m_norm = vin.normal;\n"
        "    float3 m_tan  = vin.tangent.xyz;\n\n"
        "#if DF_SKINNED\n"
        "    float w_sum = vin.weights.x + vin.weights.y + vin.weights.z + vin.weights.w;\n"
        "    float4 bw = (w_sum > 1e-6f) ? (vin.weights / w_sum) : float4(1.0f, 0.0f, 0.0f, 0.0f);\n"
        "    uint4 bj = min(vin.joints, uint4(255u, 255u, 255u, 255u));\n"
        "    float4 p4 = float4(vin.pos, 1.0f);\n"
        "    float4 n4 = float4(vin.normal, 0.0f);\n"
        "    float4 t4 = float4(vin.tangent.xyz, 0.0f);\n"
        "    m_pos  = (mul(joint_mats[bj.x], p4) * bw.x +\n"
        "              mul(joint_mats[bj.y], p4) * bw.y +\n"
        "              mul(joint_mats[bj.z], p4) * bw.z +\n"
        "              mul(joint_mats[bj.w], p4) * bw.w).xyz;\n"
        "    m_norm = (mul(joint_mats[bj.x], n4) * bw.x +\n"
        "              mul(joint_mats[bj.y], n4) * bw.y +\n"
        "              mul(joint_mats[bj.z], n4) * bw.z +\n"
        "              mul(joint_mats[bj.w], n4) * bw.w).xyz;\n"
        "    m_tan  = (mul(joint_mats[bj.x], t4) * bw.x +\n"
        "              mul(joint_mats[bj.y], t4) * bw.y +\n"
        "              mul(joint_mats[bj.z], t4) * bw.z +\n"
        "              mul(joint_mats[bj.w], t4) * bw.w).xyz;\n"
        "#endif\n\n");

    if (family == DF_PROG_SKYBOX_DEGAMMA) {
        hbuf_puts(b,
            "    float3 ray_dir = mul(model_mat, float4(m_pos, 0.0f)).xyz;\n"
            "    if (dot(ray_dir, ray_dir) < 1e-12f) {\n"
            "        ray_dir = float3(0.0f, 0.0f, 1.0f);\n"
            "    }\n"
            "    float4 sky_clip = mul(view_proj, float4(camera_pos_time.xyz + ray_dir, 1.0f));\n"
            "    vout.sv_pos     = float4(sky_clip.xy, sky_clip.w * 0.99999f, sky_clip.w);\n"
            "    vout.world_pos  = ray_dir;\n"
            "    vout.model_pos  = m_pos;\n"
            "    vout.world_norm = df_safe_norm3(-ray_dir, float3(0.0f, 0.0f, 1.0f));\n"
            "    vout.world_tan  = float4(1.0f, 0.0f, 0.0f, 1.0f);\n"
            "    vout.uv0        = vin.uv0;\n"
            "    vout.uv1        = vin.uv1;\n"
            "    vout.color      = vin.color;\n"
            "    return vout;\n"
            "}\n\n");
    } else {
        hbuf_puts(b,
            "    float4 w_pos4   = mul(model_mat, float4(m_pos, 1.0f));\n"
            "    vout.sv_pos     = mul(view_proj, w_pos4);\n"
            "    vout.world_pos  = w_pos4.xyz;\n"
            "    vout.model_pos  = m_pos;\n"
            "    vout.world_norm = df_safe_norm3(mul(model_mat, float4(m_norm, 0.0f)).xyz, float3(0.0f, 0.0f, 1.0f));\n"
            "    float3 w_tan    = df_safe_norm3(mul(model_mat, float4(m_tan, 0.0f)).xyz, float3(1.0f, 0.0f, 0.0f));\n"
            "    float  tan_sign = (abs(vin.tangent.w) > 0.01f) ? ((vin.tangent.w < 0.0f) ? -1.0f : 1.0f) : 1.0f;\n"
            "    vout.world_tan  = float4(w_tan, tan_sign);\n"
            "    vout.uv0        = vin.uv0;\n"
            "    vout.uv1        = vin.uv1;\n"
            "    vout.color      = vin.color;\n"
            "    return vout;\n"
            "}\n\n");
    }
}

static void emit_debug_view_tail(HlslBuf *b)
{
    hbuf_puts(b,
        "    int active_dbg = (DF_COMPILED_DEBUG_MODE != 0)\n"
        "        ? DF_COMPILED_DEBUG_MODE\n"
        "        : (int)floor(max(debug_params.x, 0.0f) + 0.5f);\n"
        "    bool is_opaque_pass = (abs(pbr_params.w) < 0.25f);\n"
        "    bool is_cutout_pass = (abs(pbr_params.w - 1.0f) < 0.25f);\n"
        "    if (is_cutout_pass && active_dbg != 1) {\n"
        "        clip(out_alpha - pbr_params.z);\n"
        "    }\n"
        "    float exposure = (debug_params.y > 1e-4f) ? debug_params.y : 1.0f;\n\n"
        "    if (active_dbg == 1) {\n"
        "        /* DF_VIEW_ALPHA_BACKFACE_HAZARD:\n"
        "         * - Bright hazard magenta (1, 0, 1, 1) where raw_albedo_a < 0.06 on opaque pass\n"
        "         * - Bright cyan (0, 1, 1, 1) on cutout pass low-alpha region\n"
        "         * - Amber stripe on unflagged backfaces (!is_front_face && surface_flags.x == 0) */\n"
        "        if (is_opaque_pass && (raw_albedo_a < 0.06f || (surface_flags.y > 0.5f && raw_albedo_a < 0.12f))) {\n"
        "            return float4(1.0f, 0.0f, 1.0f, 1.0f);\n"
        "        }\n"
        "        if (is_cutout_pass && raw_albedo_a < max(pbr_params.z, 0.06f)) {\n"
        "            return float4(0.0f, 1.0f, 1.0f, 1.0f);\n"
        "        }\n"
        "        if (!is_front_face && abs(surface_flags.x) < 0.5f) {\n"
        "            float stripe = frac((pin.sv_pos.x + pin.sv_pos.y) * 0.125f);\n"
        "            float3 amber = (stripe < 0.5f) ? float3(1.0f, 0.65f, 0.0f) : float3(0.45f, 0.25f, 0.0f);\n"
        "            return float4(amber, 1.0f);\n"
        "        }\n"
        "        float3 lit_srgb = df_linear_to_srgb(df_aces_tonemap(lit_hdr * exposure));\n"
        "        float luma = dot(lit_srgb, float3(0.2126f, 0.7152f, 0.0722f));\n"
        "        return float4(luma * 0.55f, luma * 0.58f, luma * 0.62f, 1.0f);\n"
        "    }\n\n"
        "    if (active_dbg == 2) {\n"
        "        /* DF_VIEW_EMISSIVE_HDR:\n"
        "         * Isolates raw emissive * color2 luminance; highlights dead 0 0 0 color2 surfaces\n"
        "         * in warning dark-red checkerboard when emissive_tex > 0.1 && dot(color2.rgb, 1) < 1e-4. */\n"
        "        float em_tex_peak = max(raw_emissive_tex.r, max(raw_emissive_tex.g, raw_emissive_tex.b));\n"
        "        float color2_l1 = dot(max(emissive_color2.rgb, 0.0f), float3(1.0f, 1.0f, 1.0f));\n"
        "        if (em_tex_peak > 0.1f && (color2_l1 < 1e-4f || emissive_color2.w < 1e-4f)) {\n"
        "            float2 chk_xy = floor(pin.sv_pos.xy * 0.125f);\n"
        "            float chk = fmod(abs(chk_xy.x + chk_xy.y), 2.0f);\n"
        "            float3 dark_red = (chk < 0.5f) ? float3(0.58f, 0.04f, 0.04f) : float3(0.22f, 0.01f, 0.01f);\n"
        "            return float4(dark_red, 1.0f);\n"
        "        }\n"
        "        float3 em_vis = df_linear_to_srgb(df_aces_tonemap(emissive_hdr * exposure));\n"
        "        return float4(em_vis, 1.0f);\n"
        "    }\n\n"
        "    if (active_dbg == 3) {\n"
        "        /* DF_VIEW_COLLISION_BCM8: surface_flags.z (bcm_contents_mask)\n"
        "         * 0x01 solid = brick red/orange, 0x18 shoot-through player+monster clip = emerald/cyan grid,\n"
        "         * 0x4000 flight volume = sky blue. */\n"
        "        uint mask = (uint)floor(max(surface_flags.z, 0.0f) + 0.5f);\n"
        "        float shade = 0.55f + 0.45f * abs(N_geom.z);\n"
        "        if ((mask & 0x4000u) != 0u) {\n"
        "            return float4(float3(0.25f, 0.72f, 1.0f) * shade, 0.60f);\n"
        "        }\n"
        "        if ((mask & 0x01u) != 0u) {\n"
        "            float3 brick = lerp(float3(0.82f, 0.22f, 0.08f), float3(0.96f, 0.42f, 0.14f), nav_edge_grid * 0.5f);\n"
        "            return float4(brick * shade, 1.0f);\n"
        "        }\n"
        "        if ((mask & 0x18u) == 0x18u) {\n"
        "            float2 g2 = abs(frac(pin.world_pos.xy * 0.0625f) - 0.5f);\n"
        "            float grid_hit = (min(g2.x, g2.y) < 0.09f) ? 1.0f : 0.0f;\n"
        "            float3 em_cyan = lerp(float3(0.05f, 0.72f, 0.55f), float3(0.20f, 1.0f, 0.90f), grid_hit);\n"
        "            return float4(em_cyan * shade, lerp(0.48f, 0.88f, grid_hit));\n"
        "        }\n"
        "        if ((mask & 0x10u) != 0u) {\n"
        "            return float4(float3(0.68f, 0.28f, 0.92f) * shade, 0.70f);\n"
        "        }\n"
        "        if ((mask & 0x08u) != 0u) {\n"
        "            return float4(float3(0.12f, 0.78f, 0.76f) * shade, 0.70f);\n"
        "        }\n"
        "        return float4(float3(0.30f, 0.32f, 0.36f) * shade, 0.40f);\n"
        "    }\n\n"
        "    if (active_dbg == 4) {\n"
        "        /* DF_VIEW_NAV_AAS2: walkable area normal + elevation/cell edge contours */\n"
        "        float walk = N_geom.z;\n"
        "        float3 nav_base = (walk >= 0.70f)\n"
        "            ? lerp(float3(0.10f, 0.74f, 0.44f), float3(0.24f, 0.96f, 0.68f), saturate((walk - 0.70f) / 0.30f))\n"
        "            : ((walk >= 0.35f) ? float3(0.95f, 0.70f, 0.15f) : float3(0.18f, 0.20f, 0.34f));\n"
        "        float edge_mix = max(nav_edge_grid * 0.65f, nav_z_contour * 0.85f);\n"
        "        float3 nav_col = lerp(nav_base * (0.58f + 0.42f * abs(walk)), float3(0.95f, 1.0f, 0.98f), edge_mix);\n"
        "        return float4(nav_col, 0.92f);\n"
        "    }\n\n"
        "    if (active_dbg == 5) {\n"
        "        /* DF_VIEW_WIREFRAME_UV: UV0 checker pattern + tangent/normal tint */\n"
        "        float2 uv_cell = floor(pin.uv0 * 16.0f);\n"
        "        float checker = fmod(abs(uv_cell.x + uv_cell.y), 2.0f);\n"
        "        float3 norm_tint = N_shaded * 0.5f + 0.5f;\n"
        "        float3 tan_tint  = T_world * 0.5f + 0.5f;\n"
        "        float3 base_tint = lerp(norm_tint, tan_tint, 0.35f);\n"
        "        float chk_gain = (checker < 0.5f) ? 0.55f : 0.95f;\n"
        "        float3 wire_col = lerp(base_tint * chk_gain, float3(1.0f, 1.0f, 1.0f), uv_wire_line * 0.78f);\n"
        "        return float4(wire_col, 1.0f);\n"
        "    }\n\n"
        "    /* DF_VIEW_LIT_PBR (0): Full lit material + ACES tone-mapped sRGB output */\n"
        "    float3 final_srgb = df_linear_to_srgb(df_aces_tonemap(lit_hdr * exposure));\n"
        "    return float4(final_srgb, out_alpha);\n"
        "}\n");
}

static void emit_pixel_shader(HlslBuf *b, df_prog_family_t family)
{
    hbuf_puts(b,
        "float4 PSMain(PSInput pin, bool is_front_face : SV_IsFrontFace) : SV_TARGET\n"
        "{\n"
        "    /* Precompute screen-space derivatives in uniform control flow (zero X4121 divergence). */\n"
        "    float2 nav_cell_f  = abs(frac(pin.world_pos.xy / 64.0f) - 0.5f);\n"
        "    float2 nav_cell_fw = max(fwidth(pin.world_pos.xy / 64.0f), 1e-4f);\n"
        "    float  nav_edge_grid = 1.0f - saturate(min(nav_cell_f.x / nav_cell_fw.x, nav_cell_f.y / nav_cell_fw.y) * 0.5f);\n"
        "    float  nav_z_f  = abs(frac(pin.world_pos.z / 32.0f) - 0.5f);\n"
        "    float  nav_z_fw = max(fwidth(pin.world_pos.z / 32.0f), 1e-4f);\n"
        "    float  nav_z_contour = 1.0f - saturate((nav_z_f / nav_z_fw) * 0.5f);\n"
        "    float2 uv_scaled = pin.uv0 * 16.0f;\n"
        "    float2 uv_frac   = abs(frac(uv_scaled) - 0.5f);\n"
        "    float2 uv_fw     = max(fwidth(uv_scaled), 1e-4f);\n"
        "    float  uv_wire_line = 1.0f - saturate(min(uv_frac.x / uv_fw.x, uv_frac.y / uv_fw.y) * 0.6f);\n\n"
        "    float3 V = df_safe_norm3(camera_pos_time.xyz - pin.world_pos, float3(0.0f, -1.0f, 0.0f));\n"
        "    float3 N_geom = float3(0.0f, 0.0f, 1.0f);\n"
        "    float3 T_world = float3(1.0f, 0.0f, 0.0f);\n"
        "    float3 N_shaded = float3(0.0f, 0.0f, 1.0f);\n"
        "    float  raw_albedo_a = 1.0f;\n"
        "    float3 raw_emissive_tex = float3(0.0f, 0.0f, 0.0f);\n"
        "    float3 emissive_hdr = float3(0.0f, 0.0f, 0.0f);\n"
        "    float3 lit_hdr = float3(0.0f, 0.0f, 0.0f);\n"
        "    float  out_alpha = 1.0f;\n\n");

    switch (family) {
    case DF_PROG_LAYERED:
        hbuf_puts(b,
            "    /* DF_PROG_LAYERED: DOOM 2016 GGX PBR + RG TBN normal + 20-sphere/3-ellipsoid living wounds */\n"
            "    float4 alb_tex = tex_albedo.Sample(samp_linear, pin.uv0);\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, pin.uv0).rg;\n"
            "    float3 spc_tex = tex_specular.Sample(samp_linear, pin.uv0).rgb;\n"
            "    float  smt_tex = tex_smoothness.Sample(samp_linear, pin.uv0).r;\n"
            "    raw_emissive_tex = tex_emissive.Sample(samp_linear, pin.uv0).rgb;\n"
            "    raw_albedo_a = alb_tex.a;\n\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n"
            "    float3 albedo = alb_tex.rgb * base_color_tint.rgb;\n"
            "    float3 F0 = saturate(spc_tex * pbr_params.y);\n"
            "    float  smoothness = saturate(smt_tex * pbr_params.x);\n"
            "    float  cavity_ao = 1.0f;\n"
            "    df_apply_living_wounds(pin.model_pos, albedo, F0, smoothness, N_shaded, cavity_ao);\n\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = df_eval_ggx_pbr(N_shaded, V, albedo, F0, smoothness, cavity_ao) + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f) ? 1.0f : saturate(alb_tex.a * base_color_tint.a);\n\n");
        break;

    case DF_PROG_PARTICLE:
        hbuf_puts(b,
            "    /* DF_PROG_PARTICLE: Flipbook UV atlas sub-frame + vertex color + soft alpha + HDR emissive */\n"
            "    float2 fb_uv0, fb_uv1;\n"
            "    float  fb_lerp;\n"
            "    df_flipbook_uvs(pin.uv0, flipbook_refract.xyz, fb_uv0, fb_uv1, fb_lerp);\n"
            "    float4 alb0 = tex_albedo.Sample(samp_linear, fb_uv0);\n"
            "    float4 alb1 = tex_albedo.Sample(samp_linear, fb_uv1);\n"
            "    float4 alb_tex = lerp(alb0, alb1, fb_lerp);\n"
            "    float2 nrm_rg = tex_normal.Sample(samp_linear, fb_uv0).rg;\n"
            "    float3 em0 = tex_emissive.Sample(samp_linear, fb_uv0).rgb;\n"
            "    float3 em1 = tex_emissive.Sample(samp_linear, fb_uv1).rgb;\n"
            "    raw_emissive_tex = lerp(em0, em1, fb_lerp);\n"
            "    raw_albedo_a = alb_tex.a;\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n\n"
            "    float4 vcol = df_vertex_color(pin.color);\n"
            "    float3 part_rgb = alb_tex.rgb * base_color_tint.rgb * vcol.rgb;\n"
            "    /* DOOM 2016 particles.rp soft-opacity curve: lerp(sqrt(a), a, 0.5) */\n"
            "    float  cov = saturate(alb_tex.a * base_color_tint.a);\n"
            "    float  soft_alpha = saturate(lerp(sqrt(cov), cov, 0.5f) * vcol.a);\n"
            "    float3 em_carrier = max(raw_emissive_tex, part_rgb);\n"
            "    emissive_hdr = em_carrier * emissive_color2.rgb * emissive_color2.w;\n"
            "    float  amb = max(sun_color_ambient.w, 0.35f);\n"
            "    lit_hdr = part_rgb * amb + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f) ? 1.0f : soft_alpha;\n\n");
        break;

    case DF_PROG_HAIR:
        hbuf_puts(b,
            "    /* DF_PROG_HAIR: Kajiya-Kay dual-lobe shifted tangent hair specular + alpha coverage */\n"
            "    float4 alb_tex = tex_albedo.Sample(samp_linear, pin.uv0);\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, pin.uv0).rg;\n"
            "    float3 spc_tex = tex_specular.Sample(samp_linear, pin.uv0).rgb;\n"
            "    float  smt_tex = tex_smoothness.Sample(samp_linear, pin.uv0).r;\n"
            "    raw_emissive_tex = tex_emissive.Sample(samp_linear, pin.uv0).rgb;\n"
            "    raw_albedo_a = alb_tex.a;\n\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n"
            "    float3 albedo = alb_tex.rgb * base_color_tint.rgb;\n"
            "    float3 F0 = saturate(spc_tex * pbr_params.y);\n"
            "    float  smoothness = saturate(smt_tex * pbr_params.x);\n\n"
            "    float3 L = df_safe_norm3(sun_dir_intensity.xyz, float3(0.38f, -0.48f, 0.79f));\n"
            "    float3 sun_col = max(sun_color_ambient.rgb, 0.0f) * max(sun_dir_intensity.w, 0.0f);\n"
            "    float3 H = df_safe_norm3(V + L, N_shaded);\n"
            "    float  shift_jitter = (smt_tex - 0.5f) * 0.30f;\n"
            "    float3 T_primary   = df_safe_norm3(T_world + N_shaded * (-0.12f + shift_jitter), T_world);\n"
            "    float3 T_secondary = df_safe_norm3(T_world + N_shaded * ( 0.22f + shift_jitter), T_world);\n"
            "    float  th1 = dot(T_primary, H);\n"
            "    float  th2 = dot(T_secondary, H);\n"
            "    float  sin_th1 = sqrt(saturate(1.0f - th1 * th1));\n"
            "    float  sin_th2 = sqrt(saturate(1.0f - th2 * th2));\n"
            "    float  atten1  = smoothstep(-1.0f, 0.0f, th1);\n"
            "    float  atten2  = smoothstep(-1.0f, 0.0f, th2);\n"
            "    float  exp1    = lerp(24.0f, 160.0f, smoothness);\n"
            "    float  exp2    = lerp(12.0f, 64.0f, smoothness);\n"
            "    float3 kk_lobe1 = max(F0, float3(0.04f, 0.04f, 0.04f)) * atten1 * pow(abs(max(sin_th1, 1e-4f)), exp1);\n"
            "    float3 kk_lobe2 = (albedo * 0.75f + F0 * 0.40f) * atten2 * pow(abs(max(sin_th2, 1e-4f)), exp2) * 0.65f;\n"
            "    float  tl = dot(T_world, L);\n"
            "    float  sin_tl = sqrt(saturate(1.0f - tl * tl));\n"
            "    float  hair_diff = lerp(saturate(dot(N_shaded, L)), sin_tl, 0.55f);\n"
            "    float  amb_scale = max(sun_color_ambient.w, 0.25f);\n"
            "    float3 env_amb = tex_env_cube.SampleLevel(samp_linear, N_shaded, 5.0f).rgb;\n\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = (albedo * hair_diff + kk_lobe1 + kk_lobe2) * sun_col\n"
            "            + albedo * (0.35f + env_amb * 0.65f) * amb_scale + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f) ? 1.0f : saturate(alb_tex.a * base_color_tint.a);\n\n");
        break;

    case DF_PROG_RIBBON:
        hbuf_puts(b,
            "    /* DF_PROG_RIBBON: Beam/trail strip UV scroll + lateral edge falloff + flipbook + HDR emission */\n"
            "    float2 scrolled_uv = float2(pin.uv0.x - camera_pos_time.w * 0.75f, pin.uv0.y);\n"
            "    float2 rb_uv0, rb_uv1;\n"
            "    float  rb_lerp;\n"
            "    df_flipbook_uvs(scrolled_uv, flipbook_refract.xyz, rb_uv0, rb_uv1, rb_lerp);\n"
            "    float4 alb0 = tex_albedo.Sample(samp_linear, rb_uv0);\n"
            "    float4 alb1 = tex_albedo.Sample(samp_linear, rb_uv1);\n"
            "    float4 alb_tex = lerp(alb0, alb1, rb_lerp);\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, rb_uv0).rg;\n"
            "    float3 em0 = tex_emissive.Sample(samp_linear, rb_uv0).rgb;\n"
            "    float3 em1 = tex_emissive.Sample(samp_linear, rb_uv1).rgb;\n"
            "    raw_emissive_tex = lerp(em0, em1, rb_lerp);\n"
            "    raw_albedo_a = alb_tex.a;\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n\n"
            "    float4 vcol = df_vertex_color(pin.color);\n"
            "    float  edge_d = abs(frac(pin.uv0.y) * 2.0f - 1.0f);\n"
            "    float  edge_falloff = pow(saturate(1.0f - edge_d * 0.85f), 0.75f);\n"
            "    float3 beam_rgb = alb_tex.rgb * base_color_tint.rgb * vcol.rgb;\n"
            "    float3 em_src = max(raw_emissive_tex, beam_rgb) * edge_falloff;\n"
            "    emissive_hdr = em_src * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = beam_rgb * edge_falloff * max(sun_color_ambient.w, 0.35f) + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f)\n"
            "        ? 1.0f\n"
            "        : saturate(alb_tex.a * base_color_tint.a * vcol.a * edge_falloff);\n\n");
        break;

    case DF_PROG_MODELFRAMES:
        hbuf_puts(b,
            "    /* DF_PROG_MODELFRAMES: Continuous atlas/UV frame interpolation + emissive_color2 pulse */\n"
            "    float  cols = max(floor(flipbook_refract.x + 0.5f), 1.0f);\n"
            "    float  rows = max(floor(flipbook_refract.y + 0.5f), 1.0f);\n"
            "    float2 mf_base_uv = (cols * rows <= 1.0f && dot(pin.uv1, pin.uv1) > 1e-6f)\n"
            "        ? lerp(pin.uv0, pin.uv1, frac(max(flipbook_refract.z, 0.0f)))\n"
            "        : pin.uv0;\n"
            "    float2 mf_uv0, mf_uv1;\n"
            "    float  mf_lerp;\n"
            "    df_flipbook_uvs(mf_base_uv, flipbook_refract.xyz, mf_uv0, mf_uv1, mf_lerp);\n"
            "    float4 alb0 = tex_albedo.Sample(samp_linear, mf_uv0);\n"
            "    float4 alb1 = tex_albedo.Sample(samp_linear, mf_uv1);\n"
            "    float4 alb_tex = lerp(alb0, alb1, mf_lerp);\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, mf_uv0).rg;\n"
            "    float3 spc_tex = tex_specular.Sample(samp_linear, mf_uv0).rgb;\n"
            "    float  smt_tex = tex_smoothness.Sample(samp_linear, mf_uv0).r;\n"
            "    float3 em0 = tex_emissive.Sample(samp_linear, mf_uv0).rgb;\n"
            "    float3 em1 = tex_emissive.Sample(samp_linear, mf_uv1).rgb;\n"
            "    raw_emissive_tex = lerp(em0, em1, mf_lerp);\n"
            "    raw_albedo_a = alb_tex.a;\n\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n"
            "    float3 albedo = alb_tex.rgb * base_color_tint.rgb;\n"
            "    float3 F0 = saturate(spc_tex * pbr_params.y);\n"
            "    float  smoothness = saturate(smt_tex * pbr_params.x);\n"
            "    float  pulse = 1.0f + 0.25f * sin(camera_pos_time.w * (2.0f * DF_PI));\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * (emissive_color2.w * pulse);\n"
            "    lit_hdr = df_eval_ggx_pbr(N_shaded, V, albedo, F0, smoothness, 1.0f) + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f) ? 1.0f : saturate(alb_tex.a * base_color_tint.a);\n\n");
        break;

    case DF_PROG_SOFTSURFACE:
        hbuf_puts(b,
            "    /* DF_PROG_SOFTSURFACE: Subsurface wrap diffuse + warm back-scatter transmission + Fresnel rim */\n"
            "    float4 alb_tex = tex_albedo.Sample(samp_linear, pin.uv0);\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, pin.uv0).rg;\n"
            "    float3 spc_tex = tex_specular.Sample(samp_linear, pin.uv0).rgb;\n"
            "    float4 smt_all = tex_smoothness.Sample(samp_linear, pin.uv0);\n"
            "    raw_emissive_tex = tex_emissive.Sample(samp_linear, pin.uv0).rgb;\n"
            "    raw_albedo_a = alb_tex.a;\n\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n"
            "    float3 albedo = alb_tex.rgb * base_color_tint.rgb;\n"
            "    float3 F0 = saturate(spc_tex * pbr_params.y);\n"
            "    float  smoothness = saturate(smt_all.r * pbr_params.x);\n"
            "    float  thickness  = (smt_all.g > 0.001f) ? saturate(smt_all.g) : 0.65f;\n\n"
            "    float3 L = df_safe_norm3(sun_dir_intensity.xyz, float3(0.38f, -0.48f, 0.79f));\n"
            "    float  sun_int = max(sun_dir_intensity.w, 0.0f);\n"
            "    float3 sun_col = max(sun_color_ambient.rgb, 0.0f) * sun_int;\n"
            "    float  raw_ndl = dot(N_shaded, L);\n"
            "    float  wrap_diff = saturate((raw_ndl + 0.45f) / 1.45f);\n"
            "    float3 trans_dir = df_safe_norm3(L + N_shaded * 0.35f, L);\n"
            "    float  back_scatter = pow(saturate(dot(V, -trans_dir)), 3.0f) * thickness;\n"
            "    float3 warm_sss = albedo * float3(1.15f, 0.42f, 0.22f)\n"
            "                    * (back_scatter * 0.85f + saturate(-raw_ndl) * 0.25f) * sun_col;\n"
            "    float  ndotv = saturate(dot(N_shaded, V));\n"
            "    float  fresnel_rim = pow(saturate(1.0f - ndotv), 3.5f);\n"
            "    float3 rim_col = lerp(float3(1.0f, 0.82f, 0.72f), max(sun_color_ambient.rgb, 0.0f), 0.5f)\n"
            "                   * fresnel_rim * 0.35f * max(sun_int, 0.5f);\n\n"
            "    float3 base_pbr = df_eval_ggx_pbr(N_shaded, V, albedo, F0, smoothness, 1.0f);\n"
            "    float3 wrap_fill = (albedo / DF_PI) * sun_col * max(wrap_diff - saturate(raw_ndl), 0.0f);\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = base_pbr + wrap_fill + warm_sss + rim_col + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f) ? 1.0f : saturate(alb_tex.a * base_color_tint.a);\n\n");
        break;

    case DF_PROG_REFRACTION:
        hbuf_puts(b,
            "    /* DF_PROG_REFRACTION: Tangent-normal perturbed env/screen refraction (IOR) + Fresnel blend */\n"
            "    float2 nrm_rg  = tex_normal.Sample(samp_linear, pin.uv0).rg;\n"
            "    N_shaded = df_reconstruct_world_normal(pin, nrm_rg, is_front_face, N_geom, T_world);\n"
            "    float  ior = (flipbook_refract.w > 1.001f) ? flipbook_refract.w : 1.50f;\n"
            "    float  eta = 1.0f / ior;\n"
            "    float2 refr_uv = pin.uv0 + (nrm_rg * 2.0f - 1.0f) * (1.0f - eta) * 0.15f;\n"
            "    float4 alb_orig = tex_albedo.Sample(samp_linear, pin.uv0);\n"
            "    float4 alb_refr = tex_albedo.Sample(samp_linear, refr_uv);\n"
            "    float3 spc_tex  = tex_specular.Sample(samp_linear, pin.uv0).rgb;\n"
            "    float  smt_tex  = tex_smoothness.Sample(samp_linear, pin.uv0).r;\n"
            "    raw_emissive_tex = tex_emissive.Sample(samp_linear, pin.uv0).rgb;\n"
            "    raw_albedo_a = alb_orig.a;\n\n"
            "    float  smoothness = saturate(smt_tex * pbr_params.x);\n"
            "    float  roughness  = max(0.04f, 1.0f - smoothness);\n"
            "    float  f0_ior = (1.0f - ior) / (1.0f + ior);\n"
            "    f0_ior = f0_ior * f0_ior;\n"
            "    float3 F0 = max(saturate(spc_tex * pbr_params.y), float3(f0_ior, f0_ior, f0_ior));\n"
            "    float3 R_vec = reflect(-V, N_shaded);\n"
            "    float3 T_vec = refract(-V, N_shaded, eta);\n"
            "    if (dot(T_vec, T_vec) < 1e-6f) {\n"
            "        T_vec = R_vec;\n"
            "    }\n"
            "    float3 env_refr = tex_env_cube.SampleLevel(samp_linear, T_vec, roughness * 3.0f).rgb;\n"
            "    float3 env_refl = tex_env_cube.SampleLevel(samp_linear, R_vec, roughness * 4.0f).rgb;\n"
            "    float  ndotv = saturate(dot(N_shaded, V));\n"
            "    float  fresnel = saturate(f0_ior + (1.0f - f0_ior) * pow(saturate(1.0f - ndotv), 5.0f));\n"
            "    float3 transmitted = (env_refr * 0.75f + alb_refr.rgb * 0.35f) * base_color_tint.rgb;\n"
            "    float3 spec_sun = df_eval_ggx_pbr(N_shaded, V, float3(0.0f, 0.0f, 0.0f), F0, smoothness, 1.0f);\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = lerp(transmitted, env_refl, fresnel) + spec_sun + emissive_hdr;\n"
            "    out_alpha = (abs(pbr_params.w) < 0.25f)\n"
            "        ? 1.0f\n"
            "        : saturate(lerp(alb_orig.a * base_color_tint.a, 1.0f, fresnel));\n\n");
        break;

    case DF_PROG_SKYBOX_DEGAMMA:
    default:
        hbuf_puts(b,
            "    /* DF_PROG_SKYBOX_DEGAMMA: Infinity-depth cubemap dome + DOOM 2016 DeGamma (pow 2.2) */\n"
            "    float4 alb_tex = tex_albedo.Sample(samp_linear, pin.uv0);\n"
            "    raw_emissive_tex = tex_emissive.Sample(samp_linear, pin.uv0).rgb;\n"
            "    raw_albedo_a = alb_tex.a;\n"
            "    float3 ray = df_safe_norm3(pin.world_pos, float3(0.0f, 0.0f, 1.0f));\n"
            "    N_geom = -ray;\n"
            "    N_shaded = N_geom;\n"
            "    T_world = df_safe_norm3(cross(float3(0.0f, 0.0f, 1.0f), ray), float3(1.0f, 0.0f, 0.0f));\n"
            "    float3 sky_c = tex_env_cube.Sample(samp_linear, ray).rgb * base_color_tint.rgb;\n"
            "    if (surface_flags.w > 0.5f) {\n"
            "        sky_c = pow(abs(max(sky_c, 0.0f)), 2.2f);\n"
            "    }\n"
            "    emissive_hdr = raw_emissive_tex * emissive_color2.rgb * emissive_color2.w;\n"
            "    lit_hdr = sky_c;\n"
            "    out_alpha = 1.0f;\n\n");
        break;
    }

    emit_debug_view_tail(b);
}

} /* namespace */

extern "C" int df_shader_build_hlsl(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                                    int skinned, char **out_hlsl_source, df_diag_list_t *diags)
{
    if (out_hlsl_source) {
        *out_hlsl_source = NULL;
    }
    if ((int)family < 0 || (int)family >= DF_PROG_FAMILY_COUNT) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_FAMILY", "", 0,
                    "Requested shader program family is out of range (expected 0..7).");
        return 0;
    }
    if ((int)debug_mode < 0 || (int)debug_mode >= RP_DEBUG_MODE_COUNT) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_DEBUG_MODE", "", 0,
                    "Requested shader debug view mode is out of range (expected 0..5).");
        return 0;
    }
    if (!out_hlsl_source) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_ARG", "", 0,
                    "df_shader_build_hlsl requires a non-NULL out_hlsl_source pointer.");
        return 0;
    }

    int is_skinned = (skinned != 0) ? 1 : 0;
    HlslBuf buf;
    hbuf_init(&buf);

    emit_common_preamble(&buf, family, debug_mode, is_skinned);
    emit_vertex_shader(&buf, family);
    emit_pixel_shader(&buf, family);

    if (buf.oom || !buf.data) {
        free(buf.data);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_OOM", "", 0,
                    "Out of memory generating HLSL SM5 shader source.");
        return 0;
    }

    *out_hlsl_source = buf.data;
    return 1;
}
