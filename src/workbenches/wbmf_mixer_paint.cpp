/* wbmf_mixer_paint.cpp -- Studio 7: Procedural 4-Layer PBR Material Mixer,
 * Semantic 5-Channel Recolourable Armor Mask Painter, Hard 2-Aux-Slot &
 * 32-VK-Tex / 8-UBO Budget Guard, 1-Click BC7 .bimage + HDP .vmtr/.mega2 Baker,
 * and Top-Level df_deep_tune_dispatch_json Router.
 * Pure 7-bit ASCII.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "df_deep_tune.h"
#include "material_fx/wbmf_internal.h"
#include "../cook/model/df_model_ext.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

/* Forward declarations for Studio 8 (wbmd6_choreo.cpp) and Studio 9 (wbwpn_skin_matrix.cpp). */
int df_deep_tune_choreo_dispatch(df_core_ctx_t *core_opt,
                                 df_coedit_bus_t *bus_opt,
                                 const char *mod_dir,
                                 const char *action,
                                 const char *params_json,
                                 char **out_result_json,
                                 df_diag_list_t *diags);

int df_deep_tune_skin_matrix_dispatch(df_core_ctx_t *core_opt,
                                      df_coedit_bus_t *bus_opt,
                                      const char *mod_dir,
                                      const char *action,
                                      const char *params_json,
                                      char **out_result_json,
                                      df_diag_list_t *diags);

namespace {

using namespace wbmf;

constexpr int kMaxAuxSlots   = 2;
constexpr int kMaxVkTextures = 32;
constexpr int kMaxUboBuffers = 8;

struct PbrLayerCfg {
    bool enabled = true;
    std::string name;
    double albedo_rgb[3]   = { 0.36, 0.36, 0.38 };
    double specular_rgb[3] = { 0.06, 0.06, 0.06 };
    double glow_rgb[3]     = { 0.0, 0.0, 0.0 };
    double smoothness      = 0.52;
    double uv_tiling       = 1.0;
    double height_offset   = 0.0;
    double height_contrast = 0.35;
    double softness        = 0.25;
    double coverage        = 1.0;
    std::string albedo_source;
    std::string normal_source;
    std::string smoothness_source;
    std::string specular_source; /* loose aux slot if set */
    std::string glow_source;     /* loose aux slot if set */
};

struct MixerSidecar {
    std::string slug = "uac_armor_surface";
    std::string look_mode = "layered"; /* "layered" | "recolourable" */
    std::string surface_type = "surftype_metal";
    int resolution = 128;
    bool wounds_enabled = false;

    /* Procedural masks */
    double curvature_edge_wear = 0.35;
    double ao_cavity_grime     = 0.28;
    double world_z_dust        = 0.18;
    double wetness_threshold   = 0.15;

    /* Loose auxiliary maps (count against DOOM 2016's hard 2-aux-slot ceiling) */
    std::string burn_source;
    std::string burn_glow_source;
    std::string burn_blood_source;
    std::string base_height_source;
    std::string pattern_source;
    std::string detail_source;
    int extra_aux_slots   = 0;
    int extra_vk_textures = 0;
    int extra_ubo_buffers = 0;

    /* Recolourable 5-channel armor parameters */
    double primary_rgb[3]      = { 0.24, 0.35, 0.25 };
    double secondary_rgb[3]    = { 0.78, 0.52, 0.16 };
    double pattern_rgb0[3]     = { 0.16, 0.18, 0.16 };
    double pattern_rgb1[3]     = { 0.32, 0.34, 0.30 };
    double scratches_rgb[3]    = { 0.76, 0.78, 0.80 };
    double dirt_rgb[3]         = { 0.18, 0.13, 0.09 };
    double glow_rgb[3]         = { 0.96, 0.34, 0.08 };
    double shine               = 0.68;
    std::string mask_png_rel;
    std::string preview_mesh_rel;

    PbrLayerCfg layers[4];
};

struct BudgetReport {
    int aux_slots_used   = 0;
    int aux_slots_max    = kMaxAuxSlots;
    int vk_textures_used = 0;
    int vk_textures_max  = kMaxVkTextures;
    int ubo_buffers_used = 0;
    int ubo_buffers_max  = kMaxUboBuffers;
    bool aux_ok          = true;
    bool vk_tex_ok       = true;
    bool ubo_ok          = true;
    bool budget_ok       = true;
    std::vector<std::string> aux_consumers;
    std::string guidance;
};

struct MaskCoverageStats {
    uint32_t width  = 0;
    uint32_t height = 0;
    double primary_pct   = 0.0; /* R > 130 */
    double emissive_pct  = 0.0; /* R < 125 */
    double secondary_pct = 0.0; /* B > 130 */
    double pattern_pct   = 0.0; /* B < 125 */
    double neutral_pct   = 0.0; /* R in [125..130] && B in [125..130] && G == 0 */
    double scratches_avg = 0.0; /* mean(G) / 255.0 */
    uint8_t center_rgba[4] = { 128, 0, 128, 255 };
};

static double clampd(double v, double lo, double hi)
{
    if (!std::isfinite(v)) return lo;
    return v < lo ? lo : (v > hi ? hi : v);
}

static void read_rgb3(const JsonVal *v, double dst[3], double d0, double d1, double d2)
{
    dst[0] = d0; dst[1] = d1; dst[2] = d2;
    if (!v) return;
    if (v->kind == J_ARR) {
        if (v->arr.size() >= 1 && v->arr[0].kind == J_NUM) dst[0] = clampd(v->arr[0].nval, 0.0, 1.0);
        if (v->arr.size() >= 2 && v->arr[1].kind == J_NUM) dst[1] = clampd(v->arr[1].nval, 0.0, 1.0);
        if (v->arr.size() >= 3 && v->arr[2].kind == J_NUM) dst[2] = clampd(v->arr[2].nval, 0.0, 1.0);
    } else if (v->kind == J_OBJ) {
        dst[0] = clampd(v->num("r", d0), 0.0, 1.0);
        dst[1] = clampd(v->num("g", d1), 0.0, 1.0);
        dst[2] = clampd(v->num("b", d2), 0.0, 1.0);
    }
}

static JsonVal make_rgb3_json(const double rgb[3])
{
    JsonVal a = JsonVal::make_arr();
    a.push(JsonVal::make_num(rgb[0]));
    a.push(JsonVal::make_num(rgb[1]));
    a.push(JsonVal::make_num(rgb[2]));
    return a;
}

static void init_default_sidecar(MixerSidecar &sc, const std::string &slug)
{
    sc = MixerSidecar{};
    sc.slug = sanitize_stem(slug.empty() ? "uac_armor_surface" : slug);
    if (sc.slug.empty()) sc.slug = "uac_armor_surface";
    sc.mask_png_rel = ".studio/sources/textures/" + sc.slug + "_recolour_mask.png";

    static const char *const kNames[4] = {
        "Base Titanium Plate",
        "Brushed Edge Alloy",
        "Cavity Oil & Soot",
        "Mars Silica Dust"
    };
    static const double kAlbedo[4][3] = {
        { 0.25, 0.27, 0.29 },
        { 0.58, 0.60, 0.63 },
        { 0.11, 0.09, 0.08 },
        { 0.48, 0.28, 0.19 }
    };
    static const double kSpec[4][3] = {
        { 0.08, 0.08, 0.09 },
        { 0.22, 0.22, 0.24 },
        { 0.03, 0.03, 0.03 },
        { 0.04, 0.04, 0.04 }
    };
    static const double kSmooth[4] = { 0.58, 0.82, 0.24, 0.18 };
    static const double kTiling[4] = { 1.0, 2.0, 4.0, 3.0 };
    static const double kHOff[4]   = { 0.0, 0.18, -0.22, 0.25 };
    static const double kHCon[4]   = { 0.30, 0.45, 0.40, 0.35 };

    for (int i = 0; i < 4; ++i) {
        sc.layers[i].enabled = true;
        sc.layers[i].name = kNames[i];
        std::memcpy(sc.layers[i].albedo_rgb, kAlbedo[i], sizeof(double) * 3);
        std::memcpy(sc.layers[i].specular_rgb, kSpec[i], sizeof(double) * 3);
        sc.layers[i].smoothness = kSmooth[i];
        sc.layers[i].uv_tiling = kTiling[i];
        sc.layers[i].height_offset = kHOff[i];
        sc.layers[i].height_contrast = kHCon[i];
        sc.layers[i].softness = 0.25;
        sc.layers[i].coverage = (i == 0) ? 1.0 : 0.45;
    }
}

static std::string derive_slug_from_params(const JsonVal &params)
{
    std::string raw = trim_ascii(params.str("slug", ""));
    if (raw.empty()) raw = trim_ascii(params.str("name", ""));
    if (raw.empty()) raw = trim_ascii(params.str("material", ""));
    if (raw.empty()) {
        std::string tp = normalize_slashes(trim_ascii(params.str("sidecar", params.str("target_path", ""))));
        if (!tp.empty()) {
            size_t slash = tp.find_last_of('/');
            std::string base = (slash == std::string::npos) ? tp : tp.substr(slash + 1);
            size_t dot = base.find('.');
            if (dot != std::string::npos) base.erase(dot);
            raw = base;
        }
    }
    std::string clean = sanitize_stem(raw);
    return clean.empty() ? std::string("uac_armor_surface") : clean;
}

static std::string resolve_sidecar_rel(const JsonVal &params, const std::string &slug)
{
    std::string sc = normalize_slashes(trim_ascii(params.str("sidecar", "")));
    if (sc.empty()) {
        std::string tp = normalize_slashes(trim_ascii(params.str("target_path", "")));
        if (ends_with_ci(tp, ".json")) sc = tp;
    }
    if (sc.empty()) {
        sc = ".studio/deep_tune/materials/" + slug + ".mixer.json";
    }
    return sc;
}

static void merge_json_into_sidecar(const JsonVal &j, MixerSidecar &sc)
{
    if (j.kind != J_OBJ) return;
    if (j.has("slug") || j.has("name")) {
        std::string s = sanitize_stem(j.str("slug", j.str("name", sc.slug)));
        if (!s.empty()) sc.slug = s;
    }
    if (j.has("look_mode") || j.has("type")) {
        std::string lm = to_lower_ascii(trim_ascii(j.str("look_mode", j.str("type", sc.look_mode))));
        if (lm == "recolourable" || lm == "recolorable" || lm == "armor_mask") sc.look_mode = "recolourable";
        else sc.look_mode = "layered";
    }
    if (j.has("surface_type")) sc.surface_type = trim_ascii(j.str("surface_type", sc.surface_type));
    if (j.has("resolution")) sc.resolution = static_cast<int>(clampd(j.num("resolution", sc.resolution), 64.0, 1024.0));
    if (j.has("wounds_enabled")) sc.wounds_enabled = j.flag("wounds_enabled", sc.wounds_enabled);

    if (j.has("curvature_edge_wear")) sc.curvature_edge_wear = clampd(j.num("curvature_edge_wear", sc.curvature_edge_wear), 0.0, 1.0);
    if (j.has("ao_cavity_grime"))     sc.ao_cavity_grime     = clampd(j.num("ao_cavity_grime", sc.ao_cavity_grime), 0.0, 1.0);
    if (j.has("world_z_dust"))        sc.world_z_dust        = clampd(j.num("world_z_dust", sc.world_z_dust), 0.0, 1.0);
    if (j.has("wetness_threshold"))   sc.wetness_threshold   = clampd(j.num("wetness_threshold", sc.wetness_threshold), 0.0, 1.0);

    if (j.has("burn_source"))        sc.burn_source        = trim_ascii(j.str("burn_source", ""));
    if (j.has("burn_glow_source"))   sc.burn_glow_source   = trim_ascii(j.str("burn_glow_source", ""));
    if (j.has("burn_blood_source"))  sc.burn_blood_source  = trim_ascii(j.str("burn_blood_source", ""));
    if (j.has("base_height_source")) sc.base_height_source = trim_ascii(j.str("base_height_source", ""));
    if (j.has("pattern_source"))     sc.pattern_source     = trim_ascii(j.str("pattern_source", ""));
    if (j.has("detail_source"))      sc.detail_source      = trim_ascii(j.str("detail_source", ""));
    if (j.has("extra_aux_slots"))    sc.extra_aux_slots    = std::max(0, j.integer("extra_aux_slots", 0));
    if (j.has("extra_vk_textures"))  sc.extra_vk_textures  = std::max(0, j.integer("extra_vk_textures", 0));
    if (j.has("extra_ubo_buffers"))  sc.extra_ubo_buffers  = std::max(0, j.integer("extra_ubo_buffers", 0));

    if (const JsonVal * v = j.find("primary_rgb"))   read_rgb3(v, sc.primary_rgb, sc.primary_rgb[0], sc.primary_rgb[1], sc.primary_rgb[2]);
    if (const JsonVal * v = j.find("secondary_rgb")) read_rgb3(v, sc.secondary_rgb, sc.secondary_rgb[0], sc.secondary_rgb[1], sc.secondary_rgb[2]);
    if (const JsonVal * v = j.find("pattern_rgb0"))  read_rgb3(v, sc.pattern_rgb0, sc.pattern_rgb0[0], sc.pattern_rgb0[1], sc.pattern_rgb0[2]);
    if (const JsonVal * v = j.find("pattern_rgb1"))  read_rgb3(v, sc.pattern_rgb1, sc.pattern_rgb1[0], sc.pattern_rgb1[1], sc.pattern_rgb1[2]);
    if (const JsonVal * v = j.find("scratches_rgb")) read_rgb3(v, sc.scratches_rgb, sc.scratches_rgb[0], sc.scratches_rgb[1], sc.scratches_rgb[2]);
    if (const JsonVal * v = j.find("dirt_rgb"))      read_rgb3(v, sc.dirt_rgb, sc.dirt_rgb[0], sc.dirt_rgb[1], sc.dirt_rgb[2]);
    if (const JsonVal * v = j.find("glow_rgb"))      read_rgb3(v, sc.glow_rgb, sc.glow_rgb[0], sc.glow_rgb[1], sc.glow_rgb[2]);
    if (j.has("shine")) sc.shine = clampd(j.num("shine", sc.shine), 0.0, 1.0);
    if (j.has("mask_png_rel")) sc.mask_png_rel = normalize_slashes(trim_ascii(j.str("mask_png_rel", sc.mask_png_rel)));
    if (j.has("preview_mesh_rel")) sc.preview_mesh_rel = normalize_slashes(trim_ascii(j.str("preview_mesh_rel", "")));
    if (sc.mask_png_rel.empty()) sc.mask_png_rel = ".studio/sources/textures/" + sc.slug + "_recolour_mask.png";

    if (const JsonVal *la = j.find("layers"); la && la->kind == J_ARR) {
        size_t n = std::min<size_t>(4u, la->arr.size());
        for (size_t i = 0; i < n; ++i) {
            const JsonVal &lj = la->arr[i];
            if (lj.kind != J_OBJ) continue;
            PbrLayerCfg &dst = sc.layers[i];
            if (lj.has("enabled")) dst.enabled = lj.flag("enabled", dst.enabled);
            if (lj.has("name")) dst.name = trim_ascii(lj.str("name", dst.name));
            if (const JsonVal *c = lj.find("albedo_rgb"))   read_rgb3(c, dst.albedo_rgb, dst.albedo_rgb[0], dst.albedo_rgb[1], dst.albedo_rgb[2]);
            if (const JsonVal *c = lj.find("specular_rgb")) read_rgb3(c, dst.specular_rgb, dst.specular_rgb[0], dst.specular_rgb[1], dst.specular_rgb[2]);
            if (const JsonVal *c = lj.find("glow_rgb"))     read_rgb3(c, dst.glow_rgb, dst.glow_rgb[0], dst.glow_rgb[1], dst.glow_rgb[2]);
            if (lj.has("smoothness"))      dst.smoothness      = clampd(lj.num("smoothness", dst.smoothness), 0.0, 1.0);
            if (lj.has("uv_tiling"))       dst.uv_tiling       = clampd(lj.num("uv_tiling", dst.uv_tiling), 0.25, 32.0);
            if (lj.has("height_offset"))   dst.height_offset   = clampd(lj.num("height_offset", dst.height_offset), -1.0, 1.0);
            if (lj.has("height_contrast")) dst.height_contrast = clampd(lj.num("height_contrast", dst.height_contrast), 0.05, 1.0);
            if (lj.has("softness"))        dst.softness        = clampd(lj.num("softness", dst.softness), 0.01, 1.0);
            if (lj.has("coverage"))        dst.coverage        = clampd(lj.num("coverage", dst.coverage), 0.0, 1.0);
            if (lj.has("albedo_source"))     dst.albedo_source     = trim_ascii(lj.str("albedo_source", ""));
            if (lj.has("normal_source"))     dst.normal_source     = trim_ascii(lj.str("normal_source", ""));
            if (lj.has("smoothness_source")) dst.smoothness_source = trim_ascii(lj.str("smoothness_source", ""));
            if (lj.has("specular_source"))   dst.specular_source   = trim_ascii(lj.str("specular_source", ""));
            if (lj.has("glow_source"))       dst.glow_source       = trim_ascii(lj.str("glow_source", ""));
        }
    }

    if (const JsonVal *aux_arr = j.find("aux_overrides"); aux_arr && aux_arr->kind == J_ARR) {
        int extra = 0;
        for (const auto &it : aux_arr->arr) {
            if (it.kind == J_STR && !trim_ascii(it.sval).empty()) extra++;
            else if (it.kind == J_OBJ && it.flag("enabled", true)) extra++;
        }
        sc.extra_aux_slots = std::max(sc.extra_aux_slots, extra);
    }
}

static JsonVal sidecar_to_json(const MixerSidecar &sc)
{
    JsonVal o = JsonVal::make_obj();
    o.set("slug", JsonVal::make_str(sc.slug));
    o.set("look_mode", JsonVal::make_str(sc.look_mode));
    o.set("surface_type", JsonVal::make_str(sc.surface_type));
    o.set("resolution", JsonVal::make_num(sc.resolution));
    o.set("wounds_enabled", JsonVal::make_bool(sc.wounds_enabled));

    o.set("curvature_edge_wear", JsonVal::make_num(sc.curvature_edge_wear));
    o.set("ao_cavity_grime", JsonVal::make_num(sc.ao_cavity_grime));
    o.set("world_z_dust", JsonVal::make_num(sc.world_z_dust));
    o.set("wetness_threshold", JsonVal::make_num(sc.wetness_threshold));

    o.set("burn_source", JsonVal::make_str(sc.burn_source));
    o.set("burn_glow_source", JsonVal::make_str(sc.burn_glow_source));
    o.set("burn_blood_source", JsonVal::make_str(sc.burn_blood_source));
    o.set("base_height_source", JsonVal::make_str(sc.base_height_source));
    o.set("pattern_source", JsonVal::make_str(sc.pattern_source));
    o.set("detail_source", JsonVal::make_str(sc.detail_source));
    o.set("extra_aux_slots", JsonVal::make_num(sc.extra_aux_slots));
    o.set("extra_vk_textures", JsonVal::make_num(sc.extra_vk_textures));
    o.set("extra_ubo_buffers", JsonVal::make_num(sc.extra_ubo_buffers));

    o.set("primary_rgb", make_rgb3_json(sc.primary_rgb));
    o.set("secondary_rgb", make_rgb3_json(sc.secondary_rgb));
    o.set("pattern_rgb0", make_rgb3_json(sc.pattern_rgb0));
    o.set("pattern_rgb1", make_rgb3_json(sc.pattern_rgb1));
    o.set("scratches_rgb", make_rgb3_json(sc.scratches_rgb));
    o.set("dirt_rgb", make_rgb3_json(sc.dirt_rgb));
    o.set("glow_rgb", make_rgb3_json(sc.glow_rgb));
    o.set("shine", JsonVal::make_num(sc.shine));
    o.set("mask_png_rel", JsonVal::make_str(sc.mask_png_rel));
    o.set("preview_mesh_rel", JsonVal::make_str(sc.preview_mesh_rel));

    JsonVal la = JsonVal::make_arr();
    for (int i = 0; i < 4; ++i) {
        const PbrLayerCfg &l = sc.layers[i];
        JsonVal lj = JsonVal::make_obj();
        lj.set("index", JsonVal::make_num(i));
        lj.set("enabled", JsonVal::make_bool(l.enabled));
        lj.set("name", JsonVal::make_str(l.name));
        lj.set("albedo_rgb", make_rgb3_json(l.albedo_rgb));
        lj.set("specular_rgb", make_rgb3_json(l.specular_rgb));
        lj.set("glow_rgb", make_rgb3_json(l.glow_rgb));
        lj.set("smoothness", JsonVal::make_num(l.smoothness));
        lj.set("uv_tiling", JsonVal::make_num(l.uv_tiling));
        lj.set("height_offset", JsonVal::make_num(l.height_offset));
        lj.set("height_contrast", JsonVal::make_num(l.height_contrast));
        lj.set("softness", JsonVal::make_num(l.softness));
        lj.set("coverage", JsonVal::make_num(l.coverage));
        lj.set("albedo_source", JsonVal::make_str(l.albedo_source));
        lj.set("normal_source", JsonVal::make_str(l.normal_source));
        lj.set("smoothness_source", JsonVal::make_str(l.smoothness_source));
        lj.set("specular_source", JsonVal::make_str(l.specular_source));
        lj.set("glow_source", JsonVal::make_str(l.glow_source));
        la.push(std::move(lj));
    }
    o.set("layers", std::move(la));
    return o;
}

static BudgetReport evaluate_budget_guard(const MixerSidecar &sc, df_diag_list_t *diags, const std::string &file_ref)
{
    BudgetReport rep;
    auto add_aux = [&](const std::string &label, const std::string &val) {
        if (!val.empty()) {
            rep.aux_slots_used++;
            rep.aux_consumers.push_back(label);
        }
    };

    add_aux("burn", sc.burn_source);
    add_aux("burnglow", sc.burn_glow_source);
    add_aux("burnblood", sc.burn_blood_source);
    add_aux("baseheight", sc.base_height_source);
    if (sc.look_mode == "recolourable") {
        add_aux("pattern", sc.pattern_source);
        add_aux("detail", sc.detail_source);
    }
    for (int i = 0; i < 4; ++i) {
        if (!sc.layers[i].enabled) continue;
        std::string pfx = "layer" + std::to_string(i + 1);
        add_aux(pfx + "specular", sc.layers[i].specular_source);
        add_aux(pfx + "glow", sc.layers[i].glow_source);
    }
    for (int k = 0; k < sc.extra_aux_slots; ++k) {
        rep.aux_slots_used++;
        rep.aux_consumers.push_back("aux_override_" + std::to_string(k + 1));
    }

    /* Base renderProg bindings: 4 VT physical/page tables + 2 light/probe atlases + shadow + feedback = 8 */
    int active_layers = 0;
    for (int i = 0; i < 4; ++i) if (sc.layers[i].enabled) active_layers++;
    int layer_maps = (sc.look_mode == "layered") ? (active_layers * 4 + 2) : 5;
    rep.vk_textures_used = 8 + layer_maps + rep.aux_slots_used + sc.extra_vk_textures;
    rep.ubo_buffers_used = 3 + (sc.look_mode == "layered" ? 2 : 1) + (sc.wounds_enabled ? 1 : 0) + sc.extra_ubo_buffers;

    rep.aux_ok    = (rep.aux_slots_used <= rep.aux_slots_max);
    rep.vk_tex_ok = (rep.vk_textures_used <= rep.vk_textures_max);
    rep.ubo_ok    = (rep.ubo_buffers_used <= rep.ubo_buffers_max);
    rep.budget_ok = rep.aux_ok && rep.vk_tex_ok && rep.ubo_ok;

    if (!rep.aux_ok) {
        char msg[256];
        rep.guidance = "Bake loose maps into the virtual-texture board or disable extra burn/specular/glow loose overrides to stay within DOOM 2016's hard 2-aux-slot limit.";
        std::snprintf(msg, sizeof(msg),
                      "Material uses %d loose auxiliary texture slots (max %d allowed by modlook.c).",
                      rep.aux_slots_used, rep.aux_slots_max);
        df_diag_add(diags, 4, DF_SEV_ERROR, "L4_AUX_SLOT_BUDGET_EXCEEDED", file_ref.c_str(), 0, msg);
    }
    if (!rep.vk_tex_ok || !rep.ubo_ok) {
        char msg[256];
        if (rep.guidance.empty()) {
            rep.guidance = "Consolidate loose stage textures into a single .mega2 virtual-texture board to stay within Vulkan renderProg limits (<= 32 textures, <= 8 UBOs).";
        }
        std::snprintf(msg, sizeof(msg),
                      "Vulkan renderProg binding ceiling exceeded (textures=%d/%d, ubos=%d/%d).",
                      rep.vk_textures_used, rep.vk_textures_max, rep.ubo_buffers_used, rep.ubo_buffers_max);
        df_diag_add(diags, 4, DF_SEV_ERROR, "L4_VK_BINDING_BUDGET_EXCEEDED", file_ref.c_str(), 0, msg);
    }
    if (rep.budget_ok) {
        rep.guidance = "Within DOOM 2016 2-aux-slot and Vulkan 32-texture / 8-UBO renderProg budget.";
    }
    return rep;
}

static JsonVal budget_to_json(const BudgetReport &b)
{
    JsonVal o = JsonVal::make_obj();
    o.set("budget_ok", JsonVal::make_bool(b.budget_ok));
    o.set("aux_slots_used", JsonVal::make_num(b.aux_slots_used));
    o.set("aux_slots_max", JsonVal::make_num(b.aux_slots_max));
    o.set("aux_ok", JsonVal::make_bool(b.aux_ok));
    o.set("vk_textures_used", JsonVal::make_num(b.vk_textures_used));
    o.set("vk_textures_max", JsonVal::make_num(b.vk_textures_max));
    o.set("vk_tex_ok", JsonVal::make_bool(b.vk_tex_ok));
    o.set("ubo_buffers_used", JsonVal::make_num(b.ubo_buffers_used));
    o.set("ubo_buffers_max", JsonVal::make_num(b.ubo_buffers_max));
    o.set("ubo_ok", JsonVal::make_bool(b.ubo_ok));
    o.set("can_enable_additional_aux", JsonVal::make_bool(b.aux_slots_used < b.aux_slots_max));
    o.set("guidance", JsonVal::make_str(b.guidance));
    JsonVal ca = JsonVal::make_arr();
    for (const auto &s : b.aux_consumers) ca.push(JsonVal::make_str(s));
    o.set("aux_consumers", std::move(ca));
    return o;
}

static void ensure_mod_manifest_for_mixer(const std::string &mod_dir)
{
    std::string mj = join_path(mod_dir, "mod.json");
    if (file_exists(mj)) return;
    std::string salt = read_mod_salt(mod_dir);
    std::string txt =
        "{\n"
        "  \"id\": \"" + salt + "\",\n"
        "  \"name\": \"Doomforge Deep Tune Mod\",\n"
        "  \"version\": \"0.1.0\",\n"
        "  \"author\": \"Doomforge\"\n"
        "}\n";
    ensure_parent_dirs(mj);
    write_file_bytes_atomic(mj, txt.data(), txt.size());
}

static void load_or_create_mask_rgba(const std::string &mask_abs, int default_res,
                                     std::vector<uint8_t> &out_px, uint32_t &out_w, uint32_t &out_h)
{
    uint8_t *loaded = nullptr;
    int iw = 0, ih = 0;
    if (file_exists(mask_abs) && df_image_load_rgba8(mask_abs.c_str(), &loaded, &iw, &ih, nullptr) &&
        loaded && iw > 0 && ih > 0) {
        out_w = static_cast<uint32_t>(iw);
        out_h = static_cast<uint32_t>(ih);
        out_px.assign(loaded, loaded + static_cast<size_t>(out_w) * out_h * 4u);
        std::free(loaded);
        return;
    }
    if (loaded) std::free(loaded);
    out_w = static_cast<uint32_t>(std::clamp(default_res, 64, 1024));
    out_h = out_w;
    out_px.resize(static_cast<size_t>(out_w) * out_h * 4u);
    /* Neutral deadband: R=128 (in [125..130]), G=0 (zero scratches), B=128 (in [125..130]), A=255. */
    for (size_t i = 0; i < static_cast<size_t>(out_w) * out_h; ++i) {
        out_px[i * 4u + 0u] = 128u;
        out_px[i * 4u + 1u] = 0u;
        out_px[i * 4u + 2u] = 128u;
        out_px[i * 4u + 3u] = 255u;
    }
}

static void apply_semantic_brush_pixel(uint8_t px[4], const std::string &mode, double alpha, double strength)
{
    alpha = clampd(alpha, 0.0, 1.0);
    strength = clampd(strength, 0.0, 1.0);
    if (alpha <= 1e-5) return;

    auto blend_u8 = [&](uint8_t cur, int target) -> uint8_t {
        double v = static_cast<double>(cur) * (1.0 - alpha) + static_cast<double>(target) * alpha;
        int iv = static_cast<int>(std::lround(clampd(v, 0.0, 255.0)));
        return static_cast<uint8_t>(iv);
    };

    if (mode == "primary_tint" || mode == "primary") {
        /* R > 130 => Primary armor color tint region (132..255); neutralize R emissive conflict if needed. */
        int target_r = 132 + static_cast<int>(std::lround(123.0 * std::max(0.1, strength)));
        px[0] = blend_u8(px[0], target_r);
        if (alpha > 0.5 && px[0] <= 130u) px[0] = 180u;
    } else if (mode == "emissive_glow" || mode == "emissive" || mode == "glow") {
        /* R < 125 => Emissive glow mask (0 = strongest glow, 124 = subtle glow). */
        int target_r = 123 - static_cast<int>(std::lround(123.0 * std::max(0.1, strength)));
        px[0] = blend_u8(px[0], target_r);
        if (alpha > 0.5 && px[0] >= 125u) px[0] = 48u;
    } else if (mode == "secondary_tint" || mode == "secondary") {
        /* B > 130 => Secondary accent tint region (132..255). */
        int target_b = 132 + static_cast<int>(std::lround(123.0 * std::max(0.1, strength)));
        px[2] = blend_u8(px[2], target_b);
        if (alpha > 0.5 && px[2] <= 130u) px[2] = 180u;
    } else if (mode == "tiling_pattern" || mode == "pattern") {
        /* B < 125 => Tiling camo / carbon-fiber pattern mask (0..123). */
        int target_b = 123 - static_cast<int>(std::lround(123.0 * std::max(0.1, strength)));
        px[2] = blend_u8(px[2], target_b);
        if (alpha > 0.5 && px[2] >= 125u) px[2] = 48u;
    } else if (mode == "scratches_wear" || mode == "scratches" || mode == "wear") {
        /* G (0..255) => Scratches, edge metalness reveal & dirt/grime wear intensity. */
        int target_g = static_cast<int>(std::lround(255.0 * strength));
        px[1] = blend_u8(px[1], target_g);
    } else {
        /* neutral_eraser => Exact deadband R=128, G=0, B=128, A=255. */
        px[0] = blend_u8(px[0], 128);
        px[1] = blend_u8(px[1], 0);
        px[2] = blend_u8(px[2], 128);
    }
    px[3] = 255u;
}

static double dist_point_to_segment(double px, double py, double ax, double ay, double bx, double by)
{
    double vx = bx - ax;
    double vy = by - ay;
    double wx = px - ax;
    double wy = py - ay;
    double len2 = vx * vx + vy * vy;
    double t = (len2 > 1e-12) ? clampd((wx * vx + wy * vy) / len2, 0.0, 1.0) : 0.0;
    double dx = px - (ax + t * vx);
    double dy = py - (ay + t * vy);
    return std::sqrt(dx * dx + dy * dy);
}

static void paint_uv_segment(std::vector<uint8_t> &mask_px, uint32_t w, uint32_t h,
                             double u0, double v0, double u1, double v1,
                             double radius_uv, double hardness, double strength,
                             const std::string &brush_mode)
{
    u0 = clampd(u0, 0.0, 1.0); v0 = clampd(v0, 0.0, 1.0);
    u1 = clampd(u1, 0.0, 1.0); v1 = clampd(v1, 0.0, 1.0);
    radius_uv = clampd(radius_uv, 0.004, 0.5);
    hardness  = clampd(hardness, 0.0, 1.0);

    double min_u = std::max(0.0, std::min(u0, u1) - radius_uv);
    double max_u = std::min(1.0, std::max(u0, u1) + radius_uv);
    double min_v = std::max(0.0, std::min(v0, v1) - radius_uv);
    double max_v = std::min(1.0, std::max(v0, v1) + radius_uv);

    uint32_t x0 = static_cast<uint32_t>(std::floor(min_u * static_cast<double>(w - 1u)));
    uint32_t x1 = static_cast<uint32_t>(std::ceil(max_u * static_cast<double>(w - 1u)));
    uint32_t y0 = static_cast<uint32_t>(std::floor(min_v * static_cast<double>(h - 1u)));
    uint32_t y1 = static_cast<uint32_t>(std::ceil(max_v * static_cast<double>(h - 1u)));
    x1 = std::min(x1, w - 1u);
    y1 = std::min(y1, h - 1u);

    for (uint32_t y = y0; y <= y1; ++y) {
        double py = (static_cast<double>(y) + 0.5) / static_cast<double>(h);
        for (uint32_t x = x0; x <= x1; ++x) {
            double px = (static_cast<double>(x) + 0.5) / static_cast<double>(w);
            double d = dist_point_to_segment(px, py, u0, v0, u1, v1);
            if (d > radius_uv) continue;
            double norm_d = d / std::max(1e-6, radius_uv);
            double falloff = 1.0;
            if (norm_d > hardness) {
                double span = std::max(1e-5, 1.0 - hardness);
                double t = clampd((norm_d - hardness) / span, 0.0, 1.0);
                falloff = 1.0 - (t * t * (3.0 - 2.0 * t));
            }
            apply_semantic_brush_pixel(&mask_px[(static_cast<size_t>(y) * w + x) * 4u],
                                       brush_mode, falloff, strength);
        }
    }
}

/* Optional 3D ray-triangle Moller-Trumbore UV hit projection onto a source .obj/.glb/.gltf mesh. */
static bool project_ray_to_mesh_uv(const std::string &mesh_abs,
                                   const double ray_orig[3], const double ray_dir[3],
                                   double &out_u, double &out_v)
{
    if (mesh_abs.empty() || !file_exists(mesh_abs)) return false;
    df_scene_t scene{};
    df_scene_load_opts_t opts{};
    opts.scale = 1.0f;
    opts.z_up = 1;
    if (!df_scene_load(mesh_abs.c_str(), &opts, &scene, nullptr)) return false;

    bool hit = false;
    double best_t = 1e30;
    for (uint32_t p = 0; p < scene.prim_count; ++p) {
        const df_scene_prim_t &pr = scene.prims[p];
        for (uint32_t ti = 0; ti + 2u < pr.index_count; ti += 3u) {
            uint32_t i0 = pr.indices[ti], i1 = pr.indices[ti + 1u], i2 = pr.indices[ti + 2u];
            if (i0 >= pr.vert_count || i1 >= pr.vert_count || i2 >= pr.vert_count) continue;
            const float *p0 = pr.verts[i0].pos;
            const float *p1 = pr.verts[i1].pos;
            const float *p2 = pr.verts[i2].pos;
            double e1[3] = { p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2] };
            double e2[3] = { p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2] };
            double hvec[3] = {
                ray_dir[1] * e2[2] - ray_dir[2] * e2[1],
                ray_dir[2] * e2[0] - ray_dir[0] * e2[2],
                ray_dir[0] * e2[1] - ray_dir[1] * e2[0]
            };
            double det = e1[0] * hvec[0] + e1[1] * hvec[1] + e1[2] * hvec[2];
            if (std::fabs(det) < 1e-9) continue;
            double inv_det = 1.0 / det;
            double svec[3] = { ray_orig[0] - p0[0], ray_orig[1] - p0[1], ray_orig[2] - p0[2] };
            double bary_u = inv_det * (svec[0] * hvec[0] + svec[1] * hvec[1] + svec[2] * hvec[2]);
            if (bary_u < 0.0 || bary_u > 1.0) continue;
            double qvec[3] = {
                svec[1] * e1[2] - svec[2] * e1[1],
                svec[2] * e1[0] - svec[0] * e1[2],
                svec[0] * e1[1] - svec[1] * e1[0]
            };
            double bary_v = inv_det * (ray_dir[0] * qvec[0] + ray_dir[1] * qvec[1] + ray_dir[2] * qvec[2]);
            if (bary_v < 0.0 || bary_u + bary_v > 1.0) continue;
            double t = inv_det * (e2[0] * qvec[0] + e2[1] * qvec[1] + e2[2] * qvec[2]);
            if (t > 1e-5 && t < best_t) {
                best_t = t;
                double w0 = 1.0 - bary_u - bary_v;
                double u = w0 * pr.verts[i0].uv0[0] + bary_u * pr.verts[i1].uv0[0] + bary_v * pr.verts[i2].uv0[0];
                double v = w0 * pr.verts[i0].uv0[1] + bary_u * pr.verts[i1].uv0[1] + bary_v * pr.verts[i2].uv0[1];
                out_u = u - std::floor(u);
                out_v = v - std::floor(v);
                hit = true;
            }
        }
    }
    df_scene_free(&scene);
    return hit;
}

static MaskCoverageStats compute_mask_coverage(const std::vector<uint8_t> &px, uint32_t w, uint32_t h)
{
    MaskCoverageStats st;
    st.width = w;
    st.height = h;
    size_t total = static_cast<size_t>(w) * h;
    if (total == 0 || px.size() < total * 4u) return st;

    size_t prim = 0, emis = 0, sec = 0, pat = 0, neut = 0;
    double g_sum = 0.0;
    for (size_t i = 0; i < total; ++i) {
        uint8_t r = px[i * 4u + 0u];
        uint8_t g = px[i * 4u + 1u];
        uint8_t b = px[i * 4u + 2u];
        if (r > 130u) prim++;
        else if (r < 125u) emis++;
        if (b > 130u) sec++;
        else if (b < 125u) pat++;
        if (r >= 125u && r <= 130u && b >= 125u && b <= 130u && g == 0u) neut++;
        g_sum += static_cast<double>(g) / 255.0;
    }
    double inv = 100.0 / static_cast<double>(total);
    st.primary_pct   = static_cast<double>(prim) * inv;
    st.emissive_pct  = static_cast<double>(emis) * inv;
    st.secondary_pct = static_cast<double>(sec) * inv;
    st.pattern_pct   = static_cast<double>(pat) * inv;
    st.neutral_pct   = static_cast<double>(neut) * inv;
    st.scratches_avg = g_sum / static_cast<double>(total);

    size_t cx = w / 2u, cy = h / 2u;
    size_t cidx = (cy * w + cx) * 4u;
    std::memcpy(st.center_rgba, &px[cidx], 4u);
    return st;
}

static JsonVal mask_stats_to_json(const MaskCoverageStats &st, const std::string &mask_rel)
{
    JsonVal o = JsonVal::make_obj();
    o.set("mask_png_rel", JsonVal::make_str(mask_rel));
    o.set("width", JsonVal::make_num(st.width));
    o.set("height", JsonVal::make_num(st.height));
    o.set("primary_pct", JsonVal::make_num(st.primary_pct));
    o.set("emissive_pct", JsonVal::make_num(st.emissive_pct));
    o.set("secondary_pct", JsonVal::make_num(st.secondary_pct));
    o.set("pattern_pct", JsonVal::make_num(st.pattern_pct));
    o.set("neutral_pct", JsonVal::make_num(st.neutral_pct));
    o.set("scratches_avg", JsonVal::make_num(st.scratches_avg));
    JsonVal cr = JsonVal::make_arr();
    for (int i = 0; i < 4; ++i) cr.push(JsonVal::make_num(st.center_rgba[i]));
    o.set("center_rgba", std::move(cr));
    return o;
}

/* Deterministic procedural hash & value noise for height-blended PBR baking. */
static double hash2d(int ix, int iy, uint32_t seed)
{
    uint32_t h = static_cast<uint32_t>(ix) * 374761393u + static_cast<uint32_t>(iy) * 668265263u + seed * 2246822519u;
    h = (h ^ (h >> 13u)) * 1274126177u;
    h ^= (h >> 16u);
    return static_cast<double>(h & 0xFFFFu) / 65535.0;
}

static double value_noise_2d(double u, double v, uint32_t seed)
{
    double fx = std::floor(u);
    double fy = std::floor(v);
    int ix = static_cast<int>(fx);
    int iy = static_cast<int>(fy);
    double tx = u - fx;
    double ty = v - fy;
    tx = tx * tx * (3.0 - 2.0 * tx);
    ty = ty * ty * (3.0 - 2.0 * ty);
    double c00 = hash2d(ix, iy, seed);
    double c10 = hash2d(ix + 1, iy, seed);
    double c01 = hash2d(ix, iy + 1, seed);
    double c11 = hash2d(ix + 1, iy + 1, seed);
    double nx0 = c00 * (1.0 - tx) + c10 * tx;
    double nx1 = c01 * (1.0 - tx) + c11 * tx;
    return nx0 * (1.0 - ty) + nx1 * ty;
}

static uint8_t to_u8(double x)
{
    int v = static_cast<int>(std::lround(clampd(x, 0.0, 1.0) * 255.0));
    return static_cast<uint8_t>(std::clamp(v, 0, 255));
}

static bool cook_mixer_bimage(df_coedit_bus_t *bus, const std::string &mod_dir,
                              const std::string &png_abs, const std::string &out_rel,
                              df_bimage_usage_t usage, JsonVal &cooked_arr, df_diag_list_t *diags)
{
    std::string out_abs = join_path(mod_dir, out_rel);
    ensure_parent_dirs(out_abs);
    df_cook_image_ext_req_t req{};
    req.base.input_path = png_abs.c_str();
    req.base.output_path = out_abs.c_str();
    req.base.usage = usage;
    req.base.generate_mips = 1;
    req.base.preserve_alpha_coverage = 0;
    req.format_override = 0;
    req.flip_normal_green = 0;
    if (!df_cook_image_ex(&req, diags)) return false;
    if (bus) {
        std::vector<uint8_t> bytes;
        if (read_file_bytes(out_abs, bytes)) {
            (void)df_coedit_expect_write(bus, normalize_slashes(out_rel).c_str(), bytes.data(), bytes.size());
        }
    }
    cooked_arr.push(JsonVal::make_str(normalize_slashes(out_rel)));
    return true;
}

static std::string sanitize_vt_stem_for_mixer(const std::string &raw)
{
    std::string flat = flatten_stem_id(to_lower_ascii(raw));
    for (;;) {
        size_t p = flat.find("_vmtr");
        if (p == std::string::npos) break;
        flat.erase(p, 5);
    }
    for (;;) {
        size_t p = flat.find("vmtr");
        if (p == std::string::npos) break;
        flat.replace(p, 4, "vt");
    }
    while (!flat.empty() && flat.front() == '_') flat.erase(flat.begin());
    while (!flat.empty() && flat.back() == '_') flat.pop_back();
    if (flat.size() < 2) flat = "vt_" + (flat.empty() ? std::string("mixer") : flat);
    return flat;
}

static std::string build_preview_decl_text(const MixerSidecar &sc, const std::string &salt,
                                           const std::string &vt_stem, uint32_t res)
{
    std::ostringstream d;
    d << "{\n";
    if (sc.look_mode == "recolourable") {
        d << "type\trecolourable\n";
        d << "surfacetype\t" << (sc.surface_type.empty() ? "surftype_metal" : sc.surface_type) << "\n";
        d << "regions\t\"mods/" << salt << "/" << sc.slug << "_recolour_mask.tga\"\n";
        d << "primary\t{ " << format_float(sc.primary_rgb[0], 4) << ", "
          << format_float(sc.primary_rgb[1], 4) << ", " << format_float(sc.primary_rgb[2], 4) << " }\n";
        d << "secondary\t{ " << format_float(sc.secondary_rgb[0], 4) << ", "
          << format_float(sc.secondary_rgb[1], 4) << ", " << format_float(sc.secondary_rgb[2], 4) << " }\n";
        d << "patterncolours\t{ "
          << format_float(sc.pattern_rgb0[0], 4) << ", " << format_float(sc.pattern_rgb0[1], 4) << ", " << format_float(sc.pattern_rgb0[2], 4) << ", "
          << format_float(sc.pattern_rgb1[0], 4) << ", " << format_float(sc.pattern_rgb1[1], 4) << ", " << format_float(sc.pattern_rgb1[2], 4) << " }\n";
        d << "scratches\t{ " << format_float(sc.scratches_rgb[0], 4) << ", "
          << format_float(sc.scratches_rgb[1], 4) << ", " << format_float(sc.scratches_rgb[2], 4) << " }\n";
        d << "dirt\t{ " << format_float(sc.dirt_rgb[0], 4) << ", "
          << format_float(sc.dirt_rgb[1], 4) << ", " << format_float(sc.dirt_rgb[2], 4) << " }\n";
        d << "glow\t{ " << format_float(sc.glow_rgb[0], 4) << ", "
          << format_float(sc.glow_rgb[1], 4) << ", " << format_float(sc.glow_rgb[2], 4) << " }\n";
        d << "shine\t" << format_float(sc.shine, 4) << "\n";
    } else {
        d << "type\tlayered\n";
        d << "surfacetype\t" << (sc.surface_type.empty() ? "surftype_metal" : sc.surface_type) << "\n";
        if (sc.wounds_enabled) d << "wounds\tyes\n";
        d << "layermask\t\"mods/" << salt << "/" << sc.slug << "_lmask.tga\"\n";
        for (int i = 0; i < 4; ++i) {
            const PbrLayerCfg &l = sc.layers[i];
            if (!l.enabled) continue;
            std::string pfx = "layer" + std::to_string(i + 1);
            d << pfx << "\t{ " << format_float(l.albedo_rgb[0], 4) << ", "
              << format_float(l.albedo_rgb[1], 4) << ", " << format_float(l.albedo_rgb[2], 4) << " }\n";
            d << pfx << "smoothness\t" << format_float(l.smoothness, 4) << "\n";
            d << pfx << "specular\t{ " << format_float(l.specular_rgb[0], 4) << ", "
              << format_float(l.specular_rgb[1], 4) << ", " << format_float(l.specular_rgb[2], 4) << " }\n";
            d << pfx << "tiling\t{ " << format_float(l.uv_tiling, 4) << ", " << format_float(l.uv_tiling, 4) << " }\n";
            d << pfx << "coverage\t" << format_float(l.coverage, 4) << "\n";
            d << pfx << "heightblend\t" << format_float(l.height_contrast, 4) << "\n";
            d << pfx << "softness\t" << format_float(l.softness, 4) << "\n";
        }
    }
    d << "diffusemap\t\"mods/" << salt << "/" << sc.slug << "_d.tga\"\n";
    d << "bumpmap\t\"mods/" << salt << "/" << sc.slug << "_n.tga\"\n";
    d << "specularmap\t\"mods/" << salt << "/" << sc.slug << "_s.tga\"\n";
    d << "powermap\t\"mods/" << salt << "/" << sc.slug << "_g.tga\"\n";
    if (!vt_stem.empty()) {
        double vm = static_cast<double>(std::max<uint32_t>(res, 1u)) / static_cast<double>(DF_MEGA2_TEXELS);
        d << "landpagefile\t\"mods/" << salt << "/" << vt_stem << "\"\n";
        d << "usevirtualmapping\t1.000000\n";
        d << "virtualmapping\t{ " << format_float(vm, 10) << ", " << format_float(vm, 10)
          << ", 0.0000000000, 0.0000000000 }\n";
        d << "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n";
    }
    d << "}\n";
    return d.str();
}

static int dispatch_material_mixer(df_core_ctx_t *core_opt,
                                   df_coedit_bus_t *bus_opt,
                                   const char *mod_dir_cstr,
                                   const char *action_cstr,
                                   const JsonVal &params,
                                   char **out_result_json,
                                   df_diag_list_t *diags)
{
    (void)core_opt;
    auto t0 = std::chrono::steady_clock::now();
    std::string mod_dir = mod_dir_cstr ? trim_ascii(mod_dir_cstr) : "";
    std::string action = to_lower_ascii(trim_ascii(action_cstr ? action_cstr : "inspect"));
    if (action.empty()) action = "inspect";

    if (mod_dir.empty()) {
        return fail_response(diags, "DF_MIXER_NO_MOD_DIR", "",
                             "mod_dir is required for material_mixer.", out_result_json);
    }

    if (action == "list") {
        std::vector<std::string> sidecars;
        list_files_recursive(join_path(mod_dir, ".studio/deep_tune/materials"),
                             ".studio/deep_tune/materials", ".json", sidecars);
        JsonVal res = JsonVal::make_obj();
        res.set("ok", JsonVal::make_bool(true));
        res.set("domain", JsonVal::make_str("material_mixer"));
        JsonVal items = JsonVal::make_arr();
        for (const auto &s : sidecars) items.push(JsonVal::make_str(s));
        res.set("sidecars", std::move(items));
        return write_json_response(res, out_result_json);
    }

    ensure_mod_manifest_for_mixer(mod_dir);
    std::string slug = derive_slug_from_params(params);
    std::string sidecar_rel = resolve_sidecar_rel(params, slug);
    std::string sidecar_abs = join_path(mod_dir, sidecar_rel);

    MixerSidecar sc;
    init_default_sidecar(sc, slug);

    std::string existing_txt;
    JsonVal existing_json;
    if (file_exists(sidecar_abs) && read_file_text(sidecar_abs, existing_txt) && parse_json(existing_txt, existing_json, nullptr)) {
        merge_json_into_sidecar(existing_json, sc);
    }
    if (const JsonVal *sub = params.find("sidecar_doc"); sub && sub->kind == J_OBJ) {
        merge_json_into_sidecar(*sub, sc);
    }
    if (const JsonVal *sub = params.find("params"); sub && sub->kind == J_OBJ) {
        merge_json_into_sidecar(*sub, sc);
    }
    merge_json_into_sidecar(params, sc);

    std::string mask_abs = join_path(mod_dir, sc.mask_png_rel);
    std::vector<uint8_t> mask_px;
    uint32_t mask_w = 0, mask_h = 0;
    load_or_create_mask_rgba(mask_abs, sc.resolution, mask_px, mask_w, mask_h);

    /* Action: paint_stroke or fill_region on the 5-channel recolourable mask. */
    bool mask_modified = false;
    int strokes_applied = 0;
    if (action == "paint_stroke" || params.has("stroke") || params.has("strokes")) {
        auto apply_one_stroke = [&](const JsonVal &st_obj) {
            if (st_obj.kind != J_OBJ) return;
            std::string bmode = to_lower_ascii(trim_ascii(st_obj.str("brush_mode", st_obj.str("channel", "primary_tint"))));
            double radius   = st_obj.num("radius", 0.06);
            double hardness = st_obj.num("hardness", 0.65);
            double strength = st_obj.num("strength", 1.0);

            std::vector<std::pair<double, double>> pts;
            if (const JsonVal *pa = st_obj.find("points"); pa && pa->kind == J_ARR) {
                for (const auto &pt : pa->arr) {
                    if (pt.kind == J_ARR && pt.arr.size() >= 2) {
                        pts.emplace_back(pt.arr[0].nval, pt.arr[1].nval);
                    } else if (pt.kind == J_OBJ) {
                        pts.emplace_back(pt.num("u", pt.num("x", 0.5)), pt.num("v", pt.num("y", 0.5)));
                    }
                }
            }
            if (pts.empty() && st_obj.has("u") && st_obj.has("v")) {
                pts.emplace_back(st_obj.num("u", 0.5), st_obj.num("v", 0.5));
            }
            if (pts.empty() && st_obj.has("ray_origin") && st_obj.has("ray_dir")) {
                const JsonVal *ro = st_obj.find("ray_origin");
                const JsonVal *rd = st_obj.find("ray_dir");
                if (ro && rd && ro->kind == J_ARR && rd->kind == J_ARR && ro->arr.size() >= 3 && rd->arr.size() >= 3) {
                    double orig[3] = { ro->arr[0].nval, ro->arr[1].nval, ro->arr[2].nval };
                    double dir[3]  = { rd->arr[0].nval, rd->arr[1].nval, rd->arr[2].nval };
                    std::string mrel = trim_ascii(st_obj.str("mesh_path", sc.preview_mesh_rel));
                    double hu = 0.5, hv = 0.5;
                    if (!mrel.empty() && project_ray_to_mesh_uv(resolve_source_path(mod_dir, mrel), orig, dir, hu, hv)) {
                        pts.emplace_back(hu, hv);
                    } else {
                        pts.emplace_back(0.5, 0.5);
                    }
                }
            }
            if (pts.empty()) pts.emplace_back(0.5, 0.5);

            if (pts.size() == 1u) {
                paint_uv_segment(mask_px, mask_w, mask_h, pts[0].first, pts[0].second,
                                 pts[0].first, pts[0].second, radius, hardness, strength, bmode);
            } else {
                for (size_t i = 0; i + 1u < pts.size(); ++i) {
                    paint_uv_segment(mask_px, mask_w, mask_h, pts[i].first, pts[i].second,
                                     pts[i + 1u].first, pts[i + 1u].second, radius, hardness, strength, bmode);
                }
            }
            strokes_applied++;
            mask_modified = true;
        };

        if (const JsonVal *sa = params.find("strokes"); sa && sa->kind == J_ARR) {
            for (const auto &s : sa->arr) apply_one_stroke(s);
        } else if (const JsonVal *so = params.find("stroke"); so) {
            if (so->kind == J_OBJ) {
                apply_one_stroke(*so);
            } else if (so->kind == J_STR) {
                JsonVal parsed_stroke;
                if (parse_json(so->sval, parsed_stroke, nullptr)) apply_one_stroke(parsed_stroke);
            }
        } else if (action == "paint_stroke") {
            apply_one_stroke(params);
        }
    }

    if (action == "fill_region") {
        std::string bmode = to_lower_ascii(trim_ascii(params.str("brush_mode", params.str("channel", "primary_tint"))));
        double strength = params.num("strength", 1.0);
        double u0 = 0.0, v0 = 0.0, u1 = 1.0, v1 = 1.0;
        if (const JsonVal *r = params.find("uv_rect"); r && r->kind == J_ARR && r->arr.size() >= 4) {
            u0 = clampd(r->arr[0].nval, 0.0, 1.0);
            v0 = clampd(r->arr[1].nval, 0.0, 1.0);
            u1 = clampd(r->arr[2].nval, 0.0, 1.0);
            v1 = clampd(r->arr[3].nval, 0.0, 1.0);
        }
        uint32_t x0 = static_cast<uint32_t>(std::floor(std::min(u0, u1) * (mask_w - 1u)));
        uint32_t x1 = static_cast<uint32_t>(std::ceil(std::max(u0, u1) * (mask_w - 1u)));
        uint32_t y0 = static_cast<uint32_t>(std::floor(std::min(v0, v1) * (mask_h - 1u)));
        uint32_t y1 = static_cast<uint32_t>(std::ceil(std::max(v0, v1) * (mask_h - 1u)));
        x1 = std::min(x1, mask_w - 1u);
        y1 = std::min(y1, mask_h - 1u);
        for (uint32_t y = y0; y <= y1; ++y) {
            for (uint32_t x = x0; x <= x1; ++x) {
                apply_semantic_brush_pixel(&mask_px[(static_cast<size_t>(y) * mask_w + x) * 4u],
                                           bmode, 1.0, strength);
            }
        }
        mask_modified = true;
    }

    if (mask_modified || !file_exists(mask_abs)) {
        ensure_parent_dirs(mask_abs);
        df_image_write_png(mask_abs.c_str(), static_cast<int>(mask_w), static_cast<int>(mask_h), mask_px.data());
    }

    BudgetReport budget = evaluate_budget_guard(sc, (action == "bake_mega2") ? diags : nullptr, sidecar_rel);
    MaskCoverageStats mask_stats = compute_mask_coverage(mask_px, mask_w, mask_h);
    std::string salt = read_mod_salt(mod_dir);
    std::string vt_stem = sanitize_vt_stem_for_mixer(sc.slug);

    /* Persist sidecar on mutation actions. */
    if (action == "save_sidecar" || action == "paint_stroke" || action == "fill_region" || action == "bake_mega2") {
        std::string sc_txt = serialize_json(sidecar_to_json(sc), true, 0);
        write_sidecar_quiet(bus_opt, mod_dir, sidecar_rel, sc_txt.data(), sc_txt.size());
    }

    if (action != "bake_mega2") {
        auto t1 = std::chrono::steady_clock::now();
        double ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        JsonVal res = JsonVal::make_obj();
        res.set("ok", JsonVal::make_bool(true));
        res.set("domain", JsonVal::make_str("material_mixer"));
        res.set("action", JsonVal::make_str(action));
        res.set("slug", JsonVal::make_str(sc.slug));
        res.set("sidecar_path", JsonVal::make_str(sidecar_rel));
        res.set("decl_rel_path", JsonVal::make_str("materials/" + sc.slug + ".decl"));
        res.set("strokes_applied", JsonVal::make_num(strokes_applied));
        res.set("sidecar", sidecar_to_json(sc));
        res.set("budget", budget_to_json(budget));
        res.set("mask_coverage", mask_stats_to_json(mask_stats, sc.mask_png_rel));
        res.set("preview_decl_text", JsonVal::make_str(build_preview_decl_text(sc, salt, vt_stem, mask_w)));
        res.set("elapsed_ms", JsonVal::make_num(ms));
        return write_json_response(res, out_result_json);
    }

    /* Hard Budget Gate before baking .bimage + .mega2 + materials/<slug>.decl! */
    if (!budget.budget_ok) {
        JsonVal res = JsonVal::make_obj();
        res.set("ok", JsonVal::make_bool(false));
        res.set("domain", JsonVal::make_str("material_mixer"));
        res.set("action", JsonVal::make_str("bake_mega2"));
        res.set("error_code", JsonVal::make_str(!budget.aux_ok ? "L4_AUX_SLOT_BUDGET_EXCEEDED" : "L4_VK_BINDING_BUDGET_EXCEEDED"));
        res.set("error", JsonVal::make_str(budget.guidance));
        res.set("budget", budget_to_json(budget));
        write_json_response(res, out_result_json);
        return 0;
    }

    /* Composite 4-layer height-blended PBR + procedural Curvature/AO/World-Z/Wetness planes. */
    uint32_t w = mask_w, h = mask_h;
    size_t npx = static_cast<size_t>(w) * h;
    std::vector<uint8_t> alb_px(npx * 4u, 255u);
    std::vector<uint8_t> nrm_px(npx * 4u, 255u);
    std::vector<uint8_t> spc_px(npx * 4u, 255u);
    std::vector<uint8_t> smt_px(npx * 4u, 255u);
    std::vector<uint8_t> lmk_px(npx * 4u, 255u);

    for (uint32_t y = 0; y < h; ++y) {
        double v = static_cast<double>(y) / static_cast<double>(std::max<uint32_t>(1u, h - 1u));
        for (uint32_t x = 0; x < w; ++x) {
            double u = static_cast<double>(x) / static_cast<double>(std::max<uint32_t>(1u, w - 1u));
            size_t idx = (static_cast<size_t>(y) * w + x) * 4u;

            double r_acc = sc.layers[0].albedo_rgb[0];
            double g_acc = sc.layers[0].albedo_rgb[1];
            double b_acc = sc.layers[0].albedo_rgb[2];
            double sr_acc = sc.layers[0].specular_rgb[0];
            double sg_acc = sc.layers[0].specular_rgb[1];
            double sb_acc = sc.layers[0].specular_rgb[2];
            double sm_acc = sc.layers[0].smoothness;
            double h_prev = 0.5 + sc.layers[0].height_offset * 0.5;
            double lw_out[3] = { 0.0, 0.0, 0.0 };

            /* Procedural geometric feature fields across UV tile. */
            double edge_curv = std::sin(u * 3.14159265 * 4.0) * std::sin(v * 3.14159265 * 4.0);
            edge_curv = std::pow(std::fabs(edge_curv), 1.6) * sc.curvature_edge_wear;
            double ao_cav = value_noise_2d(u * 10.0, v * 10.0, 17u) * sc.ao_cavity_grime;
            double z_dust = clampd((1.0 - v) * 1.2, 0.0, 1.0) * sc.world_z_dust;

            for (int li = 1; li < 4; ++li) {
                const PbrLayerCfg &ly = sc.layers[li];
                if (!ly.enabled) continue;
                double nval = value_noise_2d(u * ly.uv_tiling * 6.0, v * ly.uv_tiling * 6.0, static_cast<uint32_t>(li * 31 + 7));
                double proc_boost = (li == 1) ? edge_curv : ((li == 2) ? ao_cav : z_dust);
                double h_cur = nval + ly.height_offset + proc_boost;
                double blend = clampd(((h_cur - h_prev) / std::max(0.05, ly.height_contrast)) * 0.5 + 0.5, 0.0, 1.0);
                blend *= ly.coverage;
                lw_out[li - 1] = blend;

                r_acc = r_acc * (1.0 - blend) + ly.albedo_rgb[0] * blend;
                g_acc = g_acc * (1.0 - blend) + ly.albedo_rgb[1] * blend;
                b_acc = b_acc * (1.0 - blend) + ly.albedo_rgb[2] * blend;
                sr_acc = sr_acc * (1.0 - blend) + ly.specular_rgb[0] * blend;
                sg_acc = sg_acc * (1.0 - blend) + ly.specular_rgb[1] * blend;
                sb_acc = sb_acc * (1.0 - blend) + ly.specular_rgb[2] * blend;
                sm_acc = sm_acc * (1.0 - blend) + ly.smoothness * blend;
                h_prev = h_prev * (1.0 - blend) + h_cur * blend;
            }

            /* Wetness puddle darkening & smoothness boost in low-height cavities. */
            if (h_prev < sc.wetness_threshold) {
                r_acc *= 0.72; g_acc *= 0.72; b_acc *= 0.72;
                sm_acc = std::max(sm_acc, 0.92);
            }

            double nx = (value_noise_2d(u * 12.0 + 0.05, v * 12.0, 91u) - value_noise_2d(u * 12.0 - 0.05, v * 12.0, 91u)) * 0.35;
            double ny = (value_noise_2d(u * 12.0, v * 12.0 + 0.05, 91u) - value_noise_2d(u * 12.0, v * 12.0 - 0.05, 91u)) * 0.35;
            double nz = std::sqrt(std::max(0.01, 1.0 - nx * nx - ny * ny));

            alb_px[idx + 0u] = to_u8(r_acc);
            alb_px[idx + 1u] = to_u8(g_acc);
            alb_px[idx + 2u] = to_u8(b_acc);
            alb_px[idx + 3u] = 255u;

            nrm_px[idx + 0u] = to_u8(nx * 0.5 + 0.5);
            nrm_px[idx + 1u] = to_u8(ny * 0.5 + 0.5);
            nrm_px[idx + 2u] = to_u8(nz * 0.5 + 0.5);
            nrm_px[idx + 3u] = 255u;

            spc_px[idx + 0u] = to_u8(sr_acc);
            spc_px[idx + 1u] = to_u8(sg_acc);
            spc_px[idx + 2u] = to_u8(sb_acc);
            spc_px[idx + 3u] = 255u;

            uint8_t sm_u8 = to_u8(sm_acc);
            smt_px[idx + 0u] = sm_u8;
            smt_px[idx + 1u] = sm_u8;
            smt_px[idx + 2u] = sm_u8;
            smt_px[idx + 3u] = 255u;

            lmk_px[idx + 0u] = to_u8(lw_out[0]);
            lmk_px[idx + 1u] = to_u8(lw_out[1]);
            lmk_px[idx + 2u] = to_u8(lw_out[2]);
            lmk_px[idx + 3u] = 255u;
        }
    }

    std::string stg_dir = join_path(mod_dir, ".studio/local/staging/mixer_" + sc.slug);
    std::string stg_alb = join_path(stg_dir, "albedo.png");
    std::string stg_nrm = join_path(stg_dir, "normal.png");
    std::string stg_spc = join_path(stg_dir, "specular.png");
    std::string stg_smt = join_path(stg_dir, "smoothness.png");
    std::string stg_lmk = join_path(stg_dir, "layermask.png");
    ensure_parent_dirs(stg_alb);

    if (!df_image_write_png(stg_alb.c_str(), static_cast<int>(w), static_cast<int>(h), alb_px.data()) ||
        !df_image_write_png(stg_nrm.c_str(), static_cast<int>(w), static_cast<int>(h), nrm_px.data()) ||
        !df_image_write_png(stg_spc.c_str(), static_cast<int>(w), static_cast<int>(h), spc_px.data()) ||
        !df_image_write_png(stg_smt.c_str(), static_cast<int>(w), static_cast<int>(h), smt_px.data()) ||
        !df_image_write_png(stg_lmk.c_str(), static_cast<int>(w), static_cast<int>(h), lmk_px.data())) {
        return fail_response(diags, "DF_MIXER_STAGING_WRITE_FAILED", stg_dir.c_str(),
                             "Failed writing composited PBR staging planes.", out_result_json);
    }

    /* Cook mipmapped BC7 / RG / Smoothness .bimage maps. */
    JsonVal cooked_bimages = JsonVal::make_arr();
    if (!cook_mixer_bimage(bus_opt, mod_dir, stg_alb, "images/" + sc.slug + "_d.bimage", DF_IMG_ALBEDO_SRGB, cooked_bimages, diags) ||
        !cook_mixer_bimage(bus_opt, mod_dir, stg_nrm, "images/" + sc.slug + "_n.bimage", DF_IMG_NORMAL_RG, cooked_bimages, diags) ||
        !cook_mixer_bimage(bus_opt, mod_dir, stg_spc, "images/" + sc.slug + "_s.bimage", DF_IMG_SPECULAR_LINEAR, cooked_bimages, diags) ||
        !cook_mixer_bimage(bus_opt, mod_dir, stg_smt, "images/" + sc.slug + "_g.bimage", DF_IMG_SMOOTHNESS_LINEAR, cooked_bimages, diags)) {
        return fail_response(diags, "DF_MIXER_BIMAGE_COOK_FAILED", sc.slug.c_str(),
                             "Failed cooking composited PBR .bimage maps.", out_result_json);
    }

    if (sc.look_mode == "recolourable") {
        if (!cook_mixer_bimage(bus_opt, mod_dir, mask_abs, "images/" + sc.slug + "_recolour_mask.bimage",
                               DF_IMG_ALBEDO_SRGB, cooked_bimages, diags)) {
            return fail_response(diags, "DF_MIXER_MASK_COOK_FAILED", mask_abs.c_str(),
                                 "Failed cooking 5-channel recolourable mask .bimage.", out_result_json);
        }
    } else {
        if (!cook_mixer_bimage(bus_opt, mod_dir, stg_lmk, "images/" + sc.slug + "_lmask.bimage",
                               DF_IMG_MASK_ALPHA, cooked_bimages, diags)) {
            return fail_response(diags, "DF_MIXER_LMASK_COOK_FAILED", stg_lmk.c_str(),
                                 "Failed cooking 4-layer blend mask .bimage.", out_result_json);
        }
    }

    /* Bake HDP .vmtr + virtual-textures/<vt_stem>_sq1.mega2 board via df_cook_vt_family. */
    std::string vt_mega2_rel = "virtual-textures/" + vt_stem + "_sq1.mega2";
    std::string vt_vmtr_rel  = ".studio/sources/vt/" + vt_stem + ".vmtr";
    std::string vt_mega2_abs = join_path(mod_dir, vt_mega2_rel);
    std::string vt_vmtr_abs  = join_path(mod_dir, vt_vmtr_rel);
    ensure_parent_dirs(vt_mega2_abs);
    ensure_parent_dirs(vt_vmtr_abs);

    std::string mat_logical = "mods/" + salt + "/" + sc.slug;
    df_cook_vt_req_t vt_req{};
    vt_req.albedo_path           = stg_alb.c_str();
    vt_req.normal_path           = stg_nrm.c_str();
    vt_req.specular_path         = stg_spc.c_str();
    vt_req.smoothness_path       = stg_smt.c_str();
    vt_req.roughness_input       = 0;
    vt_req.material_logical_path = mat_logical.c_str();
    vt_req.out_vmtr_path         = vt_vmtr_abs.c_str();
    vt_req.out_mega2_path        = vt_mega2_abs.c_str();

    if (!df_cook_vt_family(&vt_req, diags)) {
        return fail_response(diags, "DF_MIXER_MEGA2_BAKE_FAILED", vt_mega2_rel.c_str(),
                             "df_cook_vt_family failed baking HDP .vmtr + .mega2 virtual-texture family.", out_result_json);
    }

    df_vt_mega2_info_t minfo{};
    uint32_t vt_pages = 0;
    if (df_mega2_inspect_file(vt_mega2_abs.c_str(), &minfo, nullptr)) {
        vt_pages = minfo.page_count;
    }

    /* Emit 3-way CST comment-preserving Rule-46 materials/<slug>.decl. */
    std::string decl_rel  = "materials/" + sc.slug + ".decl";
    std::string decl_text = build_preview_decl_text(sc, salt, vt_stem, w);
    size_t cst_conflicts  = 0;
    if (!write_cooked_decl_transactional(bus_opt, mod_dir, decl_rel, decl_text,
                                         "tune.material_mixer", &cst_conflicts, diags)) {
        return fail_response(diags, "DF_MIXER_DECL_WRITE_FAILED", decl_rel.c_str(),
                             "Failed writing 3-way CST merged material decl.", out_result_json);
    }

    auto t1 = std::chrono::steady_clock::now();
    double ms = std::chrono::duration<double, std::milli>(t1 - t0).count();

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("domain", JsonVal::make_str("material_mixer"));
    res.set("action", JsonVal::make_str("bake_mega2"));
    res.set("slug", JsonVal::make_str(sc.slug));
    res.set("look_mode", JsonVal::make_str(sc.look_mode));
    res.set("sidecar_path", JsonVal::make_str(sidecar_rel));
    res.set("decl_rel_path", JsonVal::make_str(decl_rel));
    res.set("vt_mega2_rel_path", JsonVal::make_str(vt_mega2_rel));
    res.set("vt_vmtr_rel_path", JsonVal::make_str(vt_vmtr_rel));
    res.set("vt_page_count", JsonVal::make_num(vt_pages));
    res.set("cooked_bimages", std::move(cooked_bimages));
    res.set("cst_conflicts", JsonVal::make_num(static_cast<double>(cst_conflicts)));
    res.set("budget", budget_to_json(budget));
    res.set("mask_coverage", mask_stats_to_json(mask_stats, sc.mask_png_rel));
    res.set("preview_decl_text", JsonVal::make_str(decl_text));
    res.set("elapsed_ms", JsonVal::make_num(ms));
    return write_json_response(res, out_result_json);
}

} /* namespace */

extern "C" int df_deep_tune_dispatch_json(df_core_ctx_t *core_opt,
                                          df_coedit_bus_t *bus_opt,
                                          const char *mod_dir,
                                          const char *domain,
                                          const char *action,
                                          const char *params_json,
                                          char **out_result_json,
                                          df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;

    wbmf::JsonVal params = wbmf::JsonVal::make_obj();
    if (params_json && params_json[0]) {
        std::string err;
        if (!wbmf::parse_json(params_json, params, &err) || params.kind != wbmf::J_OBJ) {
            return wbmf::fail_response(diags, "DF_DEEP_TUNE_BAD_JSON", "",
                                       "Invalid JSON payload for df_deep_tune_dispatch_json: " + err,
                                       out_result_json);
        }
    }

    std::string dom = wbmf::to_lower_ascii(wbmf::trim_ascii(domain ? domain : ""));
    if (dom.empty() || dom == "deep_tune" || dom == "tune") {
        dom = wbmf::to_lower_ascii(wbmf::trim_ascii(params.str("domain", "material_mixer")));
    }

    std::string act = wbmf::to_lower_ascii(wbmf::trim_ascii(action ? action : ""));
    if (act.empty()) {
        act = wbmf::to_lower_ascii(wbmf::trim_ascii(params.str("action", "inspect")));
    }

    if (dom == "material_mixer" || dom == "material-paint" || dom == "material_paint" || dom == "mixer") {
        return dispatch_material_mixer(core_opt, bus_opt, mod_dir, act.c_str(), params, out_result_json, diags);
    }
    if (dom == "choreographer" || dom == "choreo" || dom == "sync") {
        return df_deep_tune_choreo_dispatch(core_opt, bus_opt, mod_dir, act.c_str(), params_json, out_result_json, diags);
    }
    if (dom == "skin_matrix" || dom == "skin-matrix" || dom == "skin") {
        return df_deep_tune_skin_matrix_dispatch(core_opt, bus_opt, mod_dir, act.c_str(), params_json, out_result_json, diags);
    }

    return wbmf::fail_response(diags, "DF_DEEP_TUNE_UNKNOWN_DOMAIN", "",
                               "Unknown deep-tuning domain '" + dom + "' (expected material_mixer, choreographer, or skin_matrix).",
                               out_result_json);
}
