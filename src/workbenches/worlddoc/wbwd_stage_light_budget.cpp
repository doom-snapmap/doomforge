/* wbwd_stage_light_budget.cpp -- WorldDoc Stage 6, Volumetric Fog Environment Emitter,
 * Un-Swapped 12-Counter Dual-Profile (Vanilla 100% vs Snapmap+ PC Expanded) SnapMap
 * 5-Meter Budget Profiler, 1-Click Auto-Optimizer, and Per-Stage Clear Handler.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbwd_internal.h"

extern "C" {
#define SH_BUDGET_TABLE_PURE 1
#include "budget_table.h"
}

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>

namespace wbwd {

namespace {

struct BudgetDenominators {
    const char *profile_id;
    const char *profile_label;
    int lim[SH_BT_FIELDS];
    double memory_kb_cap;
};

/* Exact retail 13954591 (editor + 0x23670) vs Snapmap+ PC Expanded denominators (R-010 Sec 2.1 - 2.3) */
static const BudgetDenominators kVanilla100Profile = {
    "vanilla_100",
    "Vanilla 100%",
    { 768, 14284, 10384, 2038, 672, 1000, 8192, 8192, 500000, 500000, 500000, 64 },
    500000.0
};

static const BudgetDenominators kSnapmapPlusPcProfile = {
    "snapmap_plus_pc",
    "Snapmap+ PC Expanded",
    { 2048, 14800, 13800, 3200, 2048, 4000, 8192, 16384, 2500000, 2500000, 2500000, 256 },
    2500000.0
};

void compute_analytical_shadow_audit(const float room_bounds[6],
                                     const std::vector<AuthoredLightSpec> &lights,
                                     df_shadow_audit_report_t &rep)
{
    std::memset(&rep, 0, sizeof(rep));
    rep.ok = 1;
    rep.recommended_max_slices = 160u;
    rep.offending_light_index = -1;
    rep.total_authored_lights = static_cast<uint32_t>(lights.size());

    uint32_t best_cost = 0u;
    for (size_t i = 0; i < lights.size(); ++i) {
        const auto &lt = lights[i];
        if (lt.mobility == DF_LIGHT_MOB_STATIC) continue;
        rep.runtime_entity_lights++;
        if (lt.cast_shadows && lt.mobility >= DF_LIGHT_MOB_STATIONARY_SHADOWED) {
            rep.shadow_casting_lights++;
            uint32_t slices = (lt.shape == DF_LIGHT_SHAPE_POINT) ? 6u : ((lt.shape == DF_LIGHT_SHAPE_SPOT) ? 1u : 4u);
            rep.total_shadow_slices += slices;
            if (slices > best_cost) {
                best_cost = slices;
                rep.offending_light_index = static_cast<int>(i);
            }
        }
    }

    /* Sample 9 interior camera viewpoints across room bounds to estimate worst frustum slice overlap */
    uint32_t worst_vis = 0u;
    const float cx = 0.5f * (room_bounds[0] + room_bounds[3]);
    const float cy = 0.5f * (room_bounds[1] + room_bounds[4]);
    const float cz = 0.5f * (room_bounds[2] + room_bounds[5]);
    const float vps[5][3] = {
        { cx, cy, cz },
        { room_bounds[0] + 64.0f, room_bounds[1] + 64.0f, cz },
        { room_bounds[3] - 64.0f, room_bounds[1] + 64.0f, cz },
        { room_bounds[0] + 64.0f, room_bounds[4] - 64.0f, cz },
        { room_bounds[3] - 64.0f, room_bounds[4] - 64.0f, cz }
    };
    for (int v = 0; v < 5; ++v) {
        uint32_t vis_slices = 0u;
        for (const auto &lt : lights) {
            if (lt.mobility == DF_LIGHT_MOB_STATIC || !lt.cast_shadows ||
                lt.mobility < DF_LIGHT_MOB_STATIONARY_SHADOWED) {
                continue;
            }
            float dx = lt.pos[0] - vps[v][0];
            float dy = lt.pos[1] - vps[v][1];
            float dz = lt.pos[2] - vps[v][2];
            float dist = std::sqrt(dx * dx + dy * dy + dz * dz);
            if (dist <= lt.radius + 1024.0f) {
                vis_slices += (lt.shape == DF_LIGHT_SHAPE_POINT) ? 6u : ((lt.shape == DF_LIGHT_SHAPE_SPOT) ? 1u : 4u);
            }
        }
        if (vis_slices > worst_vis) worst_vis = vis_slices;
    }
    rep.worst_frustum_slices = std::min(rep.total_shadow_slices, worst_vis);
    rep.exceeds_safe_160 = (rep.worst_frustum_slices > 160u) ? 1 : 0;
    rep.exceeds_default_256 = (rep.total_shadow_slices > 256u) ? 1 : 0;
    rep.exceeds_gl_819 = (rep.total_shadow_slices > 819u) ? 1 : 0;
    rep.exceeds_vk_1024 = (rep.total_shadow_slices > 1024u) ? 1 : 0;
}

JsonVal format_profile_meters(const BudgetDenominators &prof, const int block[SH_BT_FIELDS])
{
    const double total_kb = static_cast<double>(block[8] + block[9] + block[10]);
    const double r_ent    = static_cast<double>(block[SH_BT_ENTITIES])      / static_cast<double>(prof.lim[SH_BT_ENTITIES]);
    const double r_kb     = total_kb                                        / prof.memory_kb_cap;
    const double r_rm     = static_cast<double>(block[SH_BT_RENDER_MODELS]) / static_cast<double>(prof.lim[SH_BT_RENDER_MODELS]);
    const double r_lt     = static_cast<double>(block[3])                   / static_cast<double>(prof.lim[3]);
    const double r_net    = static_cast<double>(block[SH_BT_NETWORK])       / static_cast<double>(prof.lim[SH_BT_NETWORK]);
    const double r_wa     = static_cast<double>(block[6])                   / static_cast<double>(prof.lim[6]);
    const double r_dc     = static_cast<double>(block[7])                   / static_cast<double>(prof.lim[7]);
    const double r_ai     = static_cast<double>(block[11])                  / static_cast<double>(prof.lim[11]);

    /* Retail SnapMap HUD Swapped Meter Mapping (R-010 Section 2.1.2):
     *   HUD "OBJECTS" = max(entities / lim_entities, totalKB / lim_memoryKB)
     *   HUD "MEMORY"  = max(renderModels / lim_rm, lights / lim_lights, worldAreas / lim_wa, decals / lim_dc)
     */
    const double hud_objects_pct = std::max(r_ent, r_kb) * 100.0;
    const double hud_memory_pct  = std::max({ r_rm, r_lt, r_wa, r_dc }) * 100.0;
    const double hud_network_pct = r_net * 100.0;
    const double hud_demons_pct  = r_ai * 100.0;
    const double hud_decals_pct  = r_dc * 100.0;

    const double true_memory_kb_pct   = r_kb * 100.0;
    const double true_object_pool_pct = std::max({ r_ent, r_rm, r_lt, r_wa }) * 100.0;

    const bool exceeds_100 = (hud_objects_pct >= 100.0 || hud_memory_pct >= 100.0 ||
                              hud_network_pct >= 100.0 || hud_demons_pct > 100.0 ||
                              hud_decals_pct >= 100.0);

    JsonVal out = JsonVal::make_obj();
    out.set("profile_id", JsonVal::make_str(prof.profile_id));
    out.set("profile_label", JsonVal::make_str(prof.profile_label));
    out.set("memory_kb_cap", JsonVal::make_num(prof.memory_kb_cap));
    out.set("network_cap", JsonVal::make_num(prof.lim[SH_BT_NETWORK]));
    out.set("render_models_cap", JsonVal::make_num(prof.lim[SH_BT_RENDER_MODELS]));
    out.set("lights_cap", JsonVal::make_num(prof.lim[3]));
    out.set("ai_cap", JsonVal::make_num(prof.lim[11]));
    out.set("decals_cap", JsonVal::make_num(prof.lim[7]));

    /* Retail HUD 5-bar meters */
    out.set("objects_pct", JsonVal::make_num(hud_objects_pct));
    out.set("memory_pct", JsonVal::make_num(hud_memory_pct));
    out.set("network_pct", JsonVal::make_num(hud_network_pct));
    out.set("demons_pct", JsonVal::make_num(hud_demons_pct));
    out.set("decals_pct", JsonVal::make_num(hud_decals_pct));
    out.set("objects_swapped_driver", JsonVal::make_str(r_kb >= r_ent ? "total_memory_kb" : "entities"));
    out.set("exceeds_100_pct", JsonVal::make_bool(exceeds_100));

    /* Un-swapped true semantic percentages */
    out.set("true_memory_kb_pct", JsonVal::make_num(true_memory_kb_pct));
    out.set("true_object_pool_pct", JsonVal::make_num(true_object_pool_pct));
    return out;
}

std::string build_fog_env_decl_text(const FogEnvSpec &fg)
{
    char buf[1536];
    std::snprintf(buf, sizeof(buf),
                  "{\n"
                  "\tedit = {\n"
                  "\t\tfogEnable = %s;\n"
                  "\t\tfogColor = { x = %.4f; y = %.4f; z = %.4f; };\n"
                  "\t\tfogDensity = %.6f;\n"
                  "\t\tfogStart = %.2f;\n"
                  "\t\tfogEnd = %.2f;\n"
                  "\t\theightFogDensity = %.6f;\n"
                  "\t\theightFogFalloff = %.6f;\n"
                  "\t\theightFogBaseZ = %.2f;\n"
                  "\t\tinscatterColor = { x = %.4f; y = %.4f; z = %.4f; };\n"
                  "\t\tinscatterExponent = %.3f;\n"
                  "\t\tautoExposureMin = %.3f;\n"
                  "\t\tautoExposureMax = %.3f;\n"
                  "\t\tbloomWeight0 = %.3f;\n"
                  "\t\tskyboxDegammaSafe = %s;\n"
                  "\t};\n"
                  "}\n",
                  fg.enabled ? "true" : "false",
                  fg.fog_color_rgb[0], fg.fog_color_rgb[1], fg.fog_color_rgb[2],
                  fg.fog_density, fg.fog_start, fg.fog_end,
                  fg.height_fog_density, fg.height_fog_falloff, fg.height_fog_base_z,
                  fg.inscatter_color_rgb[0], fg.inscatter_color_rgb[1], fg.inscatter_color_rgb[2],
                  fg.inscatter_exponent,
                  fg.exposure_min, fg.exposure_max,
                  0.2f * fg.bloom_scale,
                  fg.skybox_linear_safe ? "true" : "false");
    return std::string(buf);
}

bool has_editor_template_for_entity(const char *mod_dir, const EmbeddedEntitySpec &ee)
{
    if (ee.has_editor_template) return true;
    std::string stem = wbwd_sanitize_stem(ee.entity_def.empty() ? ee.name : ee.entity_def);
    if (stem.empty()) return false;
    std::string rel = "decls/snapeditorentitydef/" + stem + ".decl";
    return wbwd_file_exists(wbwd_join_path(mod_dir, rel));
}

} /* namespace */

/* ---------------- Stage 6: stage_lighting ---------------- */

bool wbwd_run_stage_6_lighting(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags)
{
    const std::string &stem = recipe.room_name;

    /* 1. Emit volumetric height/inscatter fog environment decl (environments/<room>_env.decl) */
    int cst_conflicts = 0;
    std::string env_rel = "environments/" + stem + "_env.decl";
    if (recipe.fog_env.enabled) {
        int c_env = 0;
        std::string env_txt = build_fog_env_decl_text(recipe.fog_env);
        if (!wbwd_write_cooked_decl(bus, mod_dir, env_rel.c_str(), env_txt, &c_env, diags)) {
            return false;
        }
        cst_conflicts += c_env;
    }

    /* 2. Build scene (stamping 0.2u normal-offset vertex.color.w=255 static decals & fused props) */
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, true, true, scene, diags)) {
        return false;
    }

    size_t bmodel_bytes = 0u;
    if (!wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bmodel_bytes, diags)) {
        return false;
    }

    float room_bounds[6];
    scene.playable_bounds.to_bounds6(room_bounds);

    /* 3. Prepare df_authored_light_t and df_light_probe_spec_t arrays for df_light_ext.h */
    std::vector<df_authored_light_t> clights;
    clights.reserve(recipe.authored_lights.size());
    for (const auto &lt : recipe.authored_lights) {
        df_authored_light_t cl{};
        strncpy_s(cl.name, sizeof(cl.name), lt.name.c_str(), _TRUNCATE);
        cl.shape = static_cast<df_light_shape_t>(lt.shape);
        cl.mobility = static_cast<df_light_mobility_t>(lt.mobility);
        std::memcpy(cl.pos, lt.pos, sizeof(cl.pos));
        std::memcpy(cl.dir, lt.dir, sizeof(cl.dir));
        std::memcpy(cl.color_rgb, lt.color_rgb, sizeof(cl.color_rgb));
        cl.radius = lt.radius;
        cl.spot_outer_deg = lt.spot_outer_deg;
        cl.spot_inner_deg = lt.spot_inner_deg;
        cl.cast_shadows = lt.cast_shadows ? 1 : 0;
        clights.push_back(cl);
    }

    std::vector<df_light_probe_spec_t> cprobes;
    for (const auto &pr : recipe.light_probes) {
        if (!pr.active) continue;
        df_light_probe_spec_t cp{};
        strncpy_s(cp.stem, sizeof(cp.stem), pr.stem.c_str(), _TRUNCATE);
        std::memcpy(cp.origin, pr.origin, sizeof(cp.origin));
        cp.influence_radius = pr.influence_radius;
        cprobes.push_back(cp);
    }

    df_shadow_audit_report_t shadow_rep{};
    df_audit_shadow_frustums(room_bounds,
                             clights.empty() ? nullptr : clights.data(),
                             clights.size(), &shadow_rep, diags);
    if (shadow_rep.total_authored_lights == 0u && !recipe.authored_lights.empty()) {
        compute_analytical_shadow_audit(room_bounds, recipe.authored_lights, shadow_rep);
    }

    std::string bmodel_full = wbwd_join_path(mod_dir, "map-modules/" + stem + "/_combo/_world.bmodel");
    std::string amb_rel = "map-modules/" + stem + "/" + stem + ".ambientsh";
    std::string amb_full = wbwd_join_path(mod_dir, amb_rel);

    df_bake_world_light_req_t breq{};
    breq.bmodel_in_path = bmodel_full.c_str();
    breq.bmodel_out_path = bmodel_full.c_str();
    breq.out_ambientsh_path = amb_full.c_str();
    breq.lights = clights.empty() ? nullptr : clights.data();
    breq.light_count = clights.size();
    breq.probes = cprobes.empty() ? nullptr : cprobes.data();
    breq.probe_count = cprobes.size();
    breq.ambient_sky_rgb[0] = recipe.fog_env.fog_color_rgb[0] * 0.5f + 0.04f;
    breq.ambient_sky_rgb[1] = recipe.fog_env.fog_color_rgb[1] * 0.5f + 0.04f;
    breq.ambient_sky_rgb[2] = recipe.fog_env.fog_color_rgb[2] * 0.5f + 0.05f;
    breq.samples_per_element = 16;
    breq.bounce_count = 2;
    breq.prefer_oidn = 1;

    df_bake_world_light_report_t bake_rep{};
    df_bake_world_lighting(&breq, &bake_rep, diags);

    /* Guarantee a valid 9-band 0x21155702 .ambientsh on disk even when lgt_oidn_baker is stubbed */
    df_ambientsh_info_t sh_info{};
    df_diag_list_t sh_ign{};
    df_diag_list_init(&sh_ign);
    bool have_valid_sh = wbwd_file_exists(amb_full) && df_validate_ambientsh_file(amb_full.c_str(), &sh_info, &sh_ign);
    df_diag_list_free(&sh_ign);

    if (!have_valid_sh) {
        std::vector<df_world_light_t> wlights;
        wlights.reserve(recipe.authored_lights.size());
        for (const auto &lt : recipe.authored_lights) {
            df_world_light_t wl{};
            wl.kind = (lt.shape == DF_LIGHT_SHAPE_SUN) ? 1 : ((lt.shape == DF_LIGHT_SHAPE_SKY) ? 2 : 0);
            if (wl.kind == 1) std::memcpy(wl.pos_or_dir, lt.dir, 12u);
            else std::memcpy(wl.pos_or_dir, lt.pos, 12u);
            std::memcpy(wl.color_rgb, lt.color_rgb, 12u);
            wl.radius = lt.radius;
            wlights.push_back(wl);
        }

        w_buf_t sh_buf;
        w_buf_init(&sh_buf);
        if (!light_bake_ambientsh_scene(room_bounds, 3, 3, 2, breq.ambient_sky_rgb,
                                        wlights.empty() ? nullptr : wlights.data(),
                                        wlights.size(), &sh_buf, diags) ||
            !df_validate_ambientsh_bytes(sh_buf.data, sh_buf.len, &sh_info, diags)) {
            w_buf_free(&sh_buf);
            return false;
        }
        bool sh_wrote = wbwd_write_binary_transactional(bus, mod_dir, amb_rel.c_str(), sh_buf.data, sh_buf.len, diags);
        w_buf_free(&sh_buf);
        if (!sh_wrote) return false;
    }

    /* 4. Re-emit module decls via 3-way CST merge (wiring environment = "mods/<salt>/<room>_env") */
    size_t bcm_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/_combo/world.bcm"));
    int c_mod = 0;
    if (!wbwd_emit_room_decls(bus, mod_dir, salt, recipe, scene, bmodel_bytes, bcm_bytes, &c_mod, diags)) {
        return false;
    }
    cst_conflicts += c_mod;

    recipe.stages_completed[5] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    JsonVal budget_res;
    wbwd_analyze_budget(core, mod_dir, salt, recipe, budget_res, diags);

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(6));
    out_res.set("stage_id", JsonVal::make_str("stage_lighting"));
    out_res.set("ambientsh_file", JsonVal::make_str(amb_rel));
    out_res.set("ambientsh_samples", JsonVal::make_num(sh_info.sample_count));
    out_res.set("environment_decl", JsonVal::make_str(recipe.fog_env.enabled ? env_rel : ""));
    out_res.set("static_decal_tris", JsonVal::make_num(static_cast<double>(scene.decal_tris)));
    out_res.set("used_oidn", JsonVal::make_bool(bake_rep.used_oidn != 0));
    out_res.set("runtime_entity_lights", JsonVal::make_num(shadow_rep.runtime_entity_lights));
    out_res.set("total_shadow_slices", JsonVal::make_num(shadow_rep.total_shadow_slices));
    out_res.set("worst_frustum_slices", JsonVal::make_num(shadow_rep.worst_frustum_slices));
    out_res.set("cst_conflicts", JsonVal::make_num(cst_conflicts));
    out_res.set("budget", std::move(budget_res));
    return true;
}

/* ---------------- Dual-Profile Un-Swapped 12-Counter Budget Profiler ---------------- */

bool wbwd_analyze_budget(df_core_ctx_t *core, const char *mod_dir, const std::string &salt,
                         const WorldDocRecipe &recipe, JsonVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    (void)salt;
    (void)diags;

    const std::string &stem = recipe.room_name;
    size_t bmodel_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/_combo/_world.bmodel"));
    if (bmodel_bytes == 0u) bmodel_bytes = 32u * 1024u;

    size_t coll_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/_combo/world.bcm")) +
                        wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/" + stem + "_floor_collision.bcm")) +
                        wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/" + stem + ".sbsp"));
    for (int cls = 0; cls < DF_AAS_CLASS_COUNT; ++cls) {
        coll_bytes += wbwd_file_size_or_zero(
            wbwd_join_path(mod_dir, "map-modules/" + stem + "/" + stem + df_aas_class_extension(cls)));
    }
    if (coll_bytes == 0u) coll_bytes = 24u * 1024u;

    int render_kb = static_cast<int>((bmodel_bytes + 1023u) / 1024u);
    int collision_kb = static_cast<int>((coll_bytes + 1023u) / 1024u);

    uint32_t vista_kb_total = 0u;
    uint32_t vista_tris_total = 0u;
    for (const auto &vm : recipe.vista_meshes) {
        uint32_t vkb = vm.decimated
                     ? static_cast<uint32_t>(std::max(1.0f, std::round(static_cast<float>(vm.render_kb) * vm.decimation_ratio)))
                     : vm.render_kb;
        uint32_t vtr = vm.decimated
                     ? static_cast<uint32_t>(std::max(1.0f, std::round(static_cast<float>(vm.tri_count) * vm.decimation_ratio)))
                     : vm.tri_count;
        vista_kb_total += vkb;
        vista_tris_total += vtr;
    }
    render_kb += static_cast<int>(vista_kb_total);

    uint32_t unfused_props = 0u;
    uint32_t fused_props = 0u;
    for (const auto &pp : recipe.static_props) {
        if (pp.fused_into_bmodel) {
            fused_props++;
            render_kb += static_cast<int>(pp.render_kb / 2u + 1u);
        } else {
            unfused_props++;
            render_kb += static_cast<int>(pp.render_kb);
        }
    }

    const int floors = 1 + (recipe.traversal_links.empty() ? 0 : 1);
    const int walls = 4;
    const int portals = static_cast<int>(recipe.portals.size());
    const int general_own_kb = 16 + 4 * portals;

    sh_bt_table bt;
    sh_bt_table_init(&bt);

    int own[SH_BT_FIELDS];
    int templ[SH_BT_FIELDS];
    int view[SH_BT_FIELDS];
    std::memset(own, 0, sizeof(own));
    std::memset(view, 0, sizeof(view));
    sh_bt_module_own(floors, walls, portals, render_kb, collision_kb, general_own_kb, own);
    sh_bt_base(templ); /* starts at generalKB = 50 (SH_BT_BASE_GENERAL) */

    /* World areas: exterior + room zones + doorway portals */
    templ[6] += 1 + static_cast<int>(std::max<size_t>(1u, recipe.acoustic_zones.size())) + portals;

    /* 1. Authored lights (DF_LIGHT_MOB_STATIC = 0 runtime entities / 0 renderLights / 0 slices!) */
    float dummy_bounds[6] = { -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f };
    df_shadow_audit_report_t shadow_rep{};
    compute_analytical_shadow_audit(dummy_bounds, recipe.authored_lights, shadow_rep);

    for (const auto &lt : recipe.authored_lights) {
        if (lt.mobility == DF_LIGHT_MOB_STATIC) continue;
        templ[SH_BT_ENTITIES] += 1;
        templ[3] += 1; /* lights */
        templ[SH_BT_GENERAL_KB] += 4;
    }

    /* 2. Unfused static dressing props (fused props cost 0 entities / 0 renderModels / 0 network) */
    for (const auto &pp : recipe.static_props) {
        if (pp.fused_into_bmodel) continue;
        templ[SH_BT_ENTITIES] += 1;
        templ[SH_BT_RENDER_MODELS] += 1;
        templ[SH_BT_GENERAL_KB] += 8;
        if (pp.interactive) templ[SH_BT_NETWORK] += 1;
    }

    /* 3. Active light probes & ambient speakers */
    uint32_t active_probes = 0u;
    for (const auto &pr : recipe.light_probes) {
        if (!pr.active) continue;
        active_probes++;
        templ[SH_BT_ENTITIES] += 1;
        templ[SH_BT_GENERAL_KB] += 4;
    }
    uint32_t active_speakers = 0u;
    for (const auto &sp : recipe.ambient_speakers) {
        if (!sp.active) continue;
        active_speakers++;
        templ[SH_BT_ENTITIES] += 1;
        if (sp.looping) templ[5] += 1; /* thinks */
        templ[SH_BT_GENERAL_KB] += 4;
    }

    /* 4. Stripped legacy fire FX emitter anchors (lightweight client FX, 0 network) */
    for (size_t fi = 0; fi < recipe.fire_anchors.size(); ++fi) {
        view[SH_BT_ENTITIES] += 1;
        view[SH_BT_GENERAL_KB] += 2;
    }

    /* 5. Embedded entities & SH_BT_MISS detection (+1 entity, +1 renderModel, +1 network penalty!) */
    JsonVal miss_list = JsonVal::make_arr();
    uint32_t miss_count = 0u;
    for (const auto &ee : recipe.embedded_entities) {
        bool has_tpl = has_editor_template_for_entity(mod_dir, ee);
        if (!has_tpl) {
            miss_count++;
            sh_bt_add_miss(templ);
            templ[SH_BT_GENERAL_KB] += 8;

            JsonVal mj = JsonVal::make_obj();
            mj.set("name", JsonVal::make_str(ee.name));
            mj.set("entity_def", JsonVal::make_str(ee.entity_def));
            mj.set("network_leak", JsonVal::make_num(1));
            mj.set("reason", JsonVal::make_str("SH_BT_MISS: embedded entity lacks snapEditorEntityDef palette row"));
            miss_list.push(std::move(mj));
        } else {
            int eb[SH_BT_FIELDS];
            std::memset(eb, 0, sizeof(eb));
            eb[SH_BT_ENTITIES] = 1;
            eb[SH_BT_RENDER_MODELS] = 1;
            eb[SH_BT_NETWORK] = ee.network_static ? 0 : 1;
            eb[SH_BT_GENERAL_KB] = 8;
            std::string tstem = wbwd_sanitize_stem(ee.entity_def.empty() ? ee.name : ee.entity_def);
            sh_bt_table_add_sedef(&bt, tstem.c_str(), ee.entity_def.c_str(), eb, 0, ee.network_static ? 1 : 0);
            if (ee.spawn_in_view) sh_bt_add(view, eb);
            else sh_bt_add(templ, eb);
        }
    }

    sh_bt_table_add_module(&bt, stem.c_str(), own, templ, view, 0xFFFFFFFFu, nullptr);

    int total[SH_BT_FIELDS];
    std::memset(total, 0, sizeof(total));
    sh_bt_add(total, own);
    sh_bt_add(total, templ);
    sh_bt_add(total, view);
    sh_bt_table_free(&bt);

    /* 12-counter breakdown */
    static const char *const kCounterNames[SH_BT_FIELDS] = {
        "editorModels", "entities", "renderModels", "lights",
        "network", "thinks", "worldAreas", "decals",
        "renderKB", "collisionKB", "generalKB", "numAI"
    };
    JsonVal counters_arr = JsonVal::make_arr();
    JsonVal counters_obj = JsonVal::make_obj();
    for (int k = 0; k < SH_BT_FIELDS; ++k) {
        counters_arr.push(JsonVal::make_num(total[k]));
        counters_obj.set(kCounterNames[k], JsonVal::make_num(total[k]));
    }
    const int total_kb = total[8] + total[9] + total[10];
    counters_obj.set("totalMemoryKB", JsonVal::make_num(total_kb));

    /* True physical engine hard-pool margins (R-010 Section 2.2) */
    auto make_pool = [](int used, int hard_cap) -> JsonVal {
        JsonVal p = JsonVal::make_obj();
        p.set("used", JsonVal::make_num(used));
        p.set("hard_cap", JsonVal::make_num(hard_cap));
        p.set("margin", JsonVal::make_num(hard_cap - used));
        p.set("pct", JsonVal::make_num(hard_cap > 0 ? (static_cast<double>(used) * 100.0 / static_cast<double>(hard_cap)) : 0.0));
        return p;
    };
    JsonVal pools = JsonVal::make_obj();
    pools.set("entities_16382", make_pool(total[SH_BT_ENTITIES], 16382));
    pools.set("render_models_16384", make_pool(total[SH_BT_RENDER_MODELS], 16384));
    pools.set("render_lights_4096", make_pool(total[3], 4096));
    pools.set("immutable_decals_8192", make_pool(total[7], 8192));
    JsonVal sp = JsonVal::make_obj();
    sp.set("used", JsonVal::make_num(shadow_rep.total_shadow_slices));
    sp.set("worst_frustum", JsonVal::make_num(shadow_rep.worst_frustum_slices));
    sp.set("default_cap_256", JsonVal::make_num(256));
    sp.set("gl_cap_819", JsonVal::make_num(819));
    sp.set("vk_cap_1024", JsonVal::make_num(1024));
    sp.set("margin_default_256", JsonVal::make_num(256 - static_cast<int>(shadow_rep.total_shadow_slices)));
    pools.set("shadow_slices", std::move(sp));

    JsonVal vanilla_j = format_profile_meters(kVanilla100Profile, total);
    JsonVal snapplus_j = format_profile_meters(kSnapmapPlusPcProfile, total);

    out_res = JsonVal::make_obj();
    out_res.set("room_name", JsonVal::make_str(stem));
    out_res.set("counters_12_array", std::move(counters_arr));
    out_res.set("counters_12", std::move(counters_obj));
    out_res.set("vanilla_100", std::move(vanilla_j));
    out_res.set("snapmap_plus_pc", std::move(snapplus_j));
    out_res.set("physical_pools", std::move(pools));
    out_res.set("sh_bt_miss_count", JsonVal::make_num(miss_count));
    out_res.set("sh_bt_miss_entities", std::move(miss_list));
    out_res.set("active_probes", JsonVal::make_num(active_probes));
    out_res.set("active_speakers", JsonVal::make_num(active_speakers));
    out_res.set("unfused_props", JsonVal::make_num(unfused_props));
    out_res.set("fused_props", JsonVal::make_num(fused_props));
    out_res.set("vista_kb_total", JsonVal::make_num(vista_kb_total));
    out_res.set("vista_tris_total", JsonVal::make_num(vista_tris_total));
    return true;
}

/* ---------------- 1-Click Non-Destructive Room Budget Auto-Optimizer ---------------- */

bool wbwd_auto_optimize_budget(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags)
{
    JsonVal before_budget;
    if (!wbwd_analyze_budget(core, mod_dir, salt, recipe, before_budget, diags)) {
        return false;
    }

    uint32_t lights_promoted = 0u;
    uint32_t props_fused = 0u;
    uint32_t probes_clustered = 0u;
    uint32_t speakers_clustered = 0u;
    uint32_t sh_bt_templates_generated = 0u;
    uint32_t vista_meshes_decimated = 0u;

    /* (a) Promote non-flickering fill lights to DF_LIGHT_MOB_STATIC (0 runtime entities/lights/slices) */
    for (auto &lt : recipe.authored_lights) {
        if (!lt.flickering && lt.mobility != DF_LIGHT_MOB_STATIC) {
            lt.mobility = DF_LIGHT_MOB_STATIC;
            lt.cast_shadows = false;
            lights_promoted++;
        }
    }

    /* (b) Fuse static non-interactive dressing props into the room .bmodel (0 extra renderModels/network) */
    for (auto &pp : recipe.static_props) {
        if (!pp.interactive && !pp.fused_into_bmodel) {
            pp.fused_into_bmodel = true;
            props_fused++;
        }
    }

    /* (c.1) Cluster light/probes within 340u XY and 120u Z */
    for (size_t i = 0; i < recipe.light_probes.size(); ++i) {
        if (!recipe.light_probes[i].active) continue;
        for (size_t j = i + 1u; j < recipe.light_probes.size(); ++j) {
            if (!recipe.light_probes[j].active) continue;
            float dx = recipe.light_probes[i].origin[0] - recipe.light_probes[j].origin[0];
            float dy = recipe.light_probes[i].origin[1] - recipe.light_probes[j].origin[1];
            float dz = std::fabs(recipe.light_probes[i].origin[2] - recipe.light_probes[j].origin[2]);
            float dxy = std::sqrt(dx * dx + dy * dy);
            if (dxy <= 340.0f && dz <= 120.0f) {
                recipe.light_probes[i].origin[0] = 0.5f * (recipe.light_probes[i].origin[0] + recipe.light_probes[j].origin[0]);
                recipe.light_probes[i].origin[1] = 0.5f * (recipe.light_probes[i].origin[1] + recipe.light_probes[j].origin[1]);
                recipe.light_probes[i].origin[2] = 0.5f * (recipe.light_probes[i].origin[2] + recipe.light_probes[j].origin[2]);
                recipe.light_probes[i].influence_radius = std::max(recipe.light_probes[i].influence_radius,
                                                                   recipe.light_probes[j].influence_radius + 0.5f * dxy);
                recipe.light_probes[j].active = false;
                probes_clustered++;
            }
        }
    }

    /* (c.2) Cluster looping ambient speakers sharing the same event within 260u */
    for (size_t i = 0; i < recipe.ambient_speakers.size(); ++i) {
        if (!recipe.ambient_speakers[i].active || !recipe.ambient_speakers[i].looping) continue;
        for (size_t j = i + 1u; j < recipe.ambient_speakers.size(); ++j) {
            if (!recipe.ambient_speakers[j].active || !recipe.ambient_speakers[j].looping) continue;
            if (_stricmp(recipe.ambient_speakers[i].event_name.c_str(),
                         recipe.ambient_speakers[j].event_name.c_str()) != 0) {
                continue;
            }
            float dx = recipe.ambient_speakers[i].origin[0] - recipe.ambient_speakers[j].origin[0];
            float dy = recipe.ambient_speakers[i].origin[1] - recipe.ambient_speakers[j].origin[1];
            float dz = recipe.ambient_speakers[i].origin[2] - recipe.ambient_speakers[j].origin[2];
            float dist = std::sqrt(dx * dx + dy * dy + dz * dz);
            if (dist <= 260.0f) {
                recipe.ambient_speakers[i].origin[0] = 0.5f * (recipe.ambient_speakers[i].origin[0] + recipe.ambient_speakers[j].origin[0]);
                recipe.ambient_speakers[i].origin[1] = 0.5f * (recipe.ambient_speakers[i].origin[1] + recipe.ambient_speakers[j].origin[1]);
                recipe.ambient_speakers[i].origin[2] = 0.5f * (recipe.ambient_speakers[i].origin[2] + recipe.ambient_speakers[j].origin[2]);
                recipe.ambient_speakers[i].radius = std::max(recipe.ambient_speakers[i].radius,
                                                             recipe.ambient_speakers[j].radius + 0.5f * dist);
                recipe.ambient_speakers[j].active = false;
                speakers_clustered++;
            }
        }
    }

    /* (d) Auto-generate networkStatic = true SnapMap editor template decls for SH_BT_MISS entities */
    for (auto &ee : recipe.embedded_entities) {
        bool already = has_editor_template_for_entity(mod_dir, ee) && ee.network_static;
        if (already) continue;

        std::string tstem = wbwd_sanitize_stem(ee.entity_def.empty() ? ee.name : ee.entity_def);
        if (tstem.empty()) tstem = "static_prop_tpl";

        /* Ensure matching entityDef exists in entities/<tstem>.decl for Rule-46 closure */
        std::string ent_rel = "entities/" + tstem + ".decl";
        if (!wbwd_file_exists(wbwd_join_path(mod_dir, ent_rel))) {
            std::ostringstream ent_ss;
            ent_ss << "{\n"
                   << "\tedit = {\n"
                   << "\t\tspawnPosition = { x = 0; y = 0; z = 0; };\n"
                   << "\t};\n"
                   << "}\n";
            if (!wbwd_write_cooked_decl(bus, mod_dir, ent_rel.c_str(), ent_ss.str(), nullptr, diags)) {
                return false;
            }
        }

        std::string sed_rel = "decls/snapeditorentitydef/" + tstem + ".decl";
        std::ostringstream sed_ss;
        sed_ss << "{\n"
               << "\tedit = {\n"
               << "\t\tdisplayName = \"" << (ee.name.empty() ? tstem : ee.name) << "\";\n"
               << "\t\tnetworkStatic = true;\n"
               << "\t\tspawnInView = " << (ee.spawn_in_view ? "true" : "false") << ";\n"
               << "\t\tentityDef = \"mods/" << salt << "/" << tstem << "\";\n"
               << "\t\tlimitAdjustments = {\n"
               << "\t\t\tentities = 1;\n"
               << "\t\t\trenderModels = 1;\n"
               << "\t\t\tnetwork = 0;\n"
               << "\t\t};\n"
               << "\t};\n"
               << "}\n";
        if (!wbwd_write_cooked_decl(bus, mod_dir, sed_rel.c_str(), sed_ss.str(), nullptr, diags)) {
            return false;
        }

        ee.entity_def = "mods/" + salt + "/" + tstem;
        ee.has_editor_template = true;
        ee.network_static = true;
        sh_bt_templates_generated++;
    }

    /* (e) Decimate distant exterior vista meshes (> 1024u outside playable AAS walk bounds) */
    for (auto &vm : recipe.vista_meshes) {
        if (vm.distance_from_walk_u > 1024.0f && !vm.decimated) {
            vm.decimated = true;
            vista_meshes_decimated++;
        }
    }

    /* Persist optimized recipe and refresh cooked .bmodel + snapmoduleinfo memoryLimitsInfo if source exists */
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    if (!recipe.source_path.empty()) {
        std::string full_src = wbwd_join_path(mod_dir, recipe.source_path);
        if (wbwd_file_exists(full_src) || wbwd_file_exists(recipe.source_path)) {
            WbRoomScene scene;
            if (wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, true, true, scene, diags)) {
                size_t bm_bytes = 0u;
                if (wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bm_bytes, diags)) {
                    size_t bcm_bytes = wbwd_file_size_or_zero(
                        wbwd_join_path(mod_dir, "map-modules/" + recipe.room_name + "/_combo/world.bcm"));
                    wbwd_emit_room_decls(bus, mod_dir, salt, recipe, scene, bm_bytes, bcm_bytes, nullptr, diags);
                }
            }
        }
    }

    JsonVal after_budget;
    if (!wbwd_analyze_budget(core, mod_dir, salt, recipe, after_budget, diags)) {
        return false;
    }

    JsonVal ops = JsonVal::make_obj();
    ops.set("lights_promoted_to_static", JsonVal::make_num(lights_promoted));
    ops.set("props_fused_into_bmodel", JsonVal::make_num(props_fused));
    ops.set("light_probes_clustered", JsonVal::make_num(probes_clustered));
    ops.set("ambient_speakers_clustered", JsonVal::make_num(speakers_clustered));
    ops.set("sh_bt_miss_templates_generated", JsonVal::make_num(sh_bt_templates_generated));
    ops.set("distant_vista_meshes_decimated", JsonVal::make_num(vista_meshes_decimated));

    out_res = JsonVal::make_obj();
    out_res.set("room_name", JsonVal::make_str(recipe.room_name));
    out_res.set("optimizations_applied", std::move(ops));
    out_res.set("before", std::move(before_budget));
    out_res.set("after", std::move(after_budget));
    return true;
}

/* ---------------- Per-Stage Clear Handler (SceneCompileWindow style) ---------------- */

bool wbwd_clear_stage(df_coedit_bus_t *bus, const char *mod_dir, WorldDocRecipe &recipe,
                      int stage_num, JsonVal &out_res, df_diag_list_t *diags)
{
    if (stage_num < 1 || stage_num > 6) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_BAD_STAGE", "", 0, "clear_stage expects stage 1..6.");
        return false;
    }

    const std::string &stem = recipe.room_name;
    std::vector<std::string> targets;

    if (stage_num == 1) {
        targets.push_back("map-modules/" + stem + "/_combo/_world.bmodel");
        targets.push_back("map-modules/palettes/mega_blessed/" + stem + ".bmodel");
        targets.push_back("map-modules/" + stem + "/" + stem + "_walls_floor.bmodel");
        targets.push_back("map-modules/" + stem + "/" + stem + "_single_surface_walls.bmodel");
        for (int w = 0; w < 4; ++w) {
            targets.push_back("map-modules/" + stem + "/" + stem + "_wall_" + std::to_string(w) + ".bmodel");
        }
    } else if (stage_num == 2) {
        targets.push_back("map-modules/" + stem + ".decl");
        targets.push_back("decls/snapmoduleinfo/" + stem + ".decl");
    } else if (stage_num == 3) {
        targets.push_back("map-modules/" + stem + "/_combo/world.bcm");
        targets.push_back("map-modules/" + stem + "/" + stem + "_floor_collision.bcm");
        for (int f = 0; f < 8; ++f) {
            targets.push_back("map-modules/" + stem + "/volume_flight_" + std::to_string(f) + ".bcm");
        }
    } else if (stage_num == 4) {
        for (int cls = 0; cls < DF_AAS_CLASS_COUNT; ++cls) {
            targets.push_back("map-modules/" + stem + "/" + stem + df_aas_class_extension(cls));
        }
    } else if (stage_num == 5) {
        targets.push_back("map-modules/" + stem + "/" + stem + ".sbsp");
    } else if (stage_num == 6) {
        targets.push_back("map-modules/" + stem + "/" + stem + ".ambientsh");
        targets.push_back("environments/" + stem + "_env.decl");
    }

    JsonVal removed = JsonVal::make_arr();
    for (const auto &rel : targets) {
        if (wbwd_delete_cooked_rel(bus, mod_dir, rel.c_str(), diags)) {
            removed.push(JsonVal::make_str(rel));
        }
    }

    recipe.stages_completed[stage_num - 1] = false;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    out_res = JsonVal::make_obj();
    out_res.set("cleared_stage", JsonVal::make_num(stage_num));
    out_res.set("removed_files", std::move(removed));
    return true;
}

} /* namespace wbwd */
