/* wbwd_internal.h -- Shared internal structures, JSON DOM, transactional CST/binary
 * I/O, non-destructive 6-stage WorldDoc room recipe schema, and cross-stage prototypes.
 * Pure 7-bit ASCII.
 */
#ifndef DF_WBWD_INTERNAL_H
#define DF_WBWD_INTERNAL_H

#include "../df_workbenches.h"
#include "../../cook/df_cook.h"
#include "../../cook/world/df_world_ext.h"
#include "../../cook/light/df_light_ext.h"

extern "C" {
#include "../../cook/world/world_internal.h"
}

#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace wbwd {

/* ---------------- Lightweight Self-Contained JSON DOM ---------------- */

enum class JType { Null = 0, Bool, Num, Str, Arr, Obj };

struct JsonVal {
    JType type = JType::Null;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JsonVal> arr;
    std::vector<std::pair<std::string, JsonVal>> obj;

    static JsonVal make_null() { return JsonVal{}; }
    static JsonVal make_bool(bool v) { JsonVal j; j.type = JType::Bool; j.b = v; return j; }
    static JsonVal make_num(double v) { JsonVal j; j.type = JType::Num; j.num = v; return j; }
    static JsonVal make_str(std::string v) { JsonVal j; j.type = JType::Str; j.str = std::move(v); return j; }
    static JsonVal make_arr() { JsonVal j; j.type = JType::Arr; return j; }
    static JsonVal make_obj() { JsonVal j; j.type = JType::Obj; return j; }

    bool is_obj() const { return type == JType::Obj; }
    bool is_arr() const { return type == JType::Arr; }
    bool is_str() const { return type == JType::Str; }
    bool is_num() const { return type == JType::Num; }
    bool is_bool() const { return type == JType::Bool; }

    const JsonVal *get(const char *key) const;
    JsonVal *get_mut(const char *key);
    std::string str_or(const char *key, const char *def_v = "") const;
    double num_or(const char *key, double def_v = 0.0) const;
    int int_or(const char *key, int def_v = 0) const;
    bool bool_or(const char *key, bool def_v = false) const;

    void set(const std::string &k, JsonVal v);
    void push(JsonVal v);
};

bool json_parse(const char *src, JsonVal &out);
std::string json_stringify(const JsonVal &v, bool pretty = false, int indent = 0);

/* ---------------- Math & Geometry Helpers ---------------- */

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

struct Aabb3 {
    float bmin[3] = {  1e30f,  1e30f,  1e30f };
    float bmax[3] = { -1e30f, -1e30f, -1e30f };

    bool valid() const { return bmin[0] <= bmax[0] && bmin[1] <= bmax[1] && bmin[2] <= bmax[2]; }
    void reset() {
        bmin[0] = bmin[1] = bmin[2] = 1e30f;
        bmax[0] = bmax[1] = bmax[2] = -1e30f;
    }
    void expand_pt(float x, float y, float z) {
        if (x < bmin[0]) bmin[0] = x;
        if (y < bmin[1]) bmin[1] = y;
        if (z < bmin[2]) bmin[2] = z;
        if (x > bmax[0]) bmax[0] = x;
        if (y > bmax[1]) bmax[1] = y;
        if (z > bmax[2]) bmax[2] = z;
    }
    void expand_aabb(const Aabb3 &o) {
        if (!o.valid()) return;
        expand_pt(o.bmin[0], o.bmin[1], o.bmin[2]);
        expand_pt(o.bmax[0], o.bmax[1], o.bmax[2]);
    }
    void to_bounds6(float out6[6]) const {
        if (!valid()) {
            out6[0] = -256.0f; out6[1] = -256.0f; out6[2] = 0.0f;
            out6[3] =  256.0f; out6[4] =  256.0f; out6[5] = 256.0f;
            return;
        }
        out6[0] = bmin[0]; out6[1] = bmin[1]; out6[2] = bmin[2];
        out6[3] = bmax[0]; out6[4] = bmax[1]; out6[5] = bmax[2];
    }
};

/* ---------------- 6-Stage Non-Destructive WorldDoc Recipe ---------------- */

struct MaterialRemapRule {
    std::string source_slot;
    std::string target_material;
    bool two_sided = false;
};

struct FireEmitterAnchor {
    std::string name;
    float origin[3] = { 0.0f, 0.0f, 0.0f };
    std::string fx_decl;
    std::string source_material;
};

struct PortalSpec {
    std::string id;
    int yaw_deg = 0;                 /* 0 = East (+X), 90 = North (+Y), 180 = West (-X), 270 = South (-Y) */
    float center_xyz[3] = { 0.0f, 0.0f, 128.0f };
    float frame_width = 512.0f;
    float clear_width = 384.0f;
    float height = 256.0f;
    float approach_depth = 256.0f;
    bool cut_csg = true;
};

struct SurfaceRule {
    std::string id;
    std::string match_kind = "material"; /* "material" | "mesh" | "collection" | "any" */
    std::string pattern;
    std::string preset = "SOLID";        /* "SOLID" | "SHOOT_THROUGH" | "MONSTER_CLIP" | "FLIGHT_VOLUME" | "VISUAL_ONLY" | "CLIP_ONLY_SHOOT_THROUGH" */
    uint32_t contents_mask = DF_BCM_CONTENTS_SOLID;
    bool clear_solid_01 = false;
    int emit_render_override = -1;       /* -1 = keep source, 0 = hide visual, 1 = show visual */
    bool floor_support = false;
    uint32_t surface_type = 0;           /* 0..41 DOOM 2016 physics material surface index */
};

struct TraversalLinkSpec {
    std::string name;
    std::string kind = "climb";          /* "climb" | "jump" | "drop" | "barricade_vault" */
    float start_xyz[3] = { 0.0f, 0.0f, 0.0f };
    float end_xyz[3] = { 0.0f, 0.0f, 128.0f };
    bool bidirectional = false;
    uint16_t travel_time = 90;
    float max_hull_radius = 64.0f;
};

struct AcousticZoneSpec {
    std::string name;
    float bounds[6] = { -512.0f, -512.0f, 0.0f, 512.0f, 512.0f, 256.0f };
    uint16_t environment_slot = 1;
    std::string reverb_bus = "reverb_industrial_hall";
    std::string gun_environment = "gun_indoor_medium";
};

struct FogEnvSpec {
    bool enabled = true;
    float fog_color_rgb[3] = { 0.14f, 0.16f, 0.20f };
    float fog_density = 0.0018f;
    float fog_start = 64.0f;
    float fog_end = 3200.0f;
    float height_fog_density = 0.0045f;
    float height_fog_falloff = 0.0080f;
    float height_fog_base_z = 0.0f;
    float inscatter_color_rgb[3] = { 0.85f, 0.62f, 0.38f };
    float inscatter_exponent = 6.0f;
    float bloom_scale = 1.0f;
    float exposure_min = 1.5f;
    float exposure_max = 8.5f;
    bool skybox_linear_safe = true;
};

struct StaticDecalSpec {
    std::string name;
    std::string material;
    float center_xyz[3] = { 0.0f, 0.0f, 0.0f };
    float normal_xyz[3] = { 0.0f, 0.0f, 1.0f };
    float size_xy[2] = { 64.0f, 64.0f };
    float normal_offset_u = 0.2f;
    uint8_t alpha_u8 = 255u;
};

struct AuthoredLightSpec {
    std::string name;
    int shape = DF_LIGHT_SHAPE_POINT;
    int mobility = DF_LIGHT_MOB_STATIONARY_SHADOWED;
    float pos[3] = { 0.0f, 0.0f, 192.0f };
    float dir[3] = { 0.0f, 0.0f, -1.0f };
    float color_rgb[3] = { 1.0f, 0.92f, 0.82f };
    float radius = 512.0f;
    float spot_outer_deg = 75.0f;
    float spot_inner_deg = 45.0f;
    bool cast_shadows = true;
    bool flickering = false; /* true = scripted/animated dynamic light that must stay runtime */
};

struct LightProbeSpec {
    std::string stem;
    float origin[3] = { 0.0f, 0.0f, 96.0f };
    float influence_radius = 384.0f;
    bool active = true;
};

struct AmbientSpeakerSpec {
    std::string name;
    std::string event_name = "play_amb_foundry_hum";
    float origin[3] = { 0.0f, 0.0f, 96.0f };
    float radius = 384.0f;
    bool looping = true;
    bool active = true;
};

struct StaticPropSpec {
    std::string name;
    std::string material = "_default";
    float origin[3] = { 0.0f, 0.0f, 0.0f };
    float half_extents[3] = { 24.0f, 24.0f, 24.0f };
    uint32_t tri_count = 64u;
    uint32_t render_kb = 128u;
    bool interactive = false;
    bool fused_into_bmodel = false;
};

struct VistaMeshSpec {
    std::string name;
    std::string material = "_default";
    float distance_from_walk_u = 2048.0f;
    uint32_t tri_count = 120000u;
    uint32_t render_kb = 60000u;
    float decimation_ratio = 0.08f;
    bool decimated = false;
};

struct EmbeddedEntitySpec {
    std::string name;
    std::string entity_def;
    bool has_editor_template = false;
    bool network_static = false;
    bool spawn_in_view = false;
    uint32_t layer_mask = 1u;
    float origin[3] = { 0.0f, 0.0f, 0.0f };
};

struct WorldDocRecipe {
    std::string room_name = "custom_room";
    std::string display_name = "Custom Room Module";
    std::string theme = "#str_snap_module_theme_industrial";

    /* Stage 1: Geometry, Scale, Sky Dome & Material Remaps */
    std::string source_path;
    std::string source_units = "doom_units"; /* "doom_units" (1.0x) or "meters" (52.493438x) */
    float custom_scale = 1.0f;
    bool strip_caulk_nodraw = true;
    bool strip_legacy_fire_cards = true;
    bool build_open_roof_sky_cap = false;
    std::string sky_material;
    std::vector<MaterialRemapRule> material_remaps;
    std::vector<FireEmitterAnchor> fire_anchors;

    /* Stage 2: Blueprint Playable Bounds & 512x256 4-Yaw Doorway CSG */
    bool snap_portals_512x256 = true;
    bool expand_playable_bounds = true;
    float playable_bounds_padding = 16.0f;
    std::vector<PortalSpec> portals;

    /* Stage 3: Multi-Mask BCM8 Collision Overrides */
    std::vector<SurfaceRule> surface_rules;

    /* Stage 4: 8-Class AAS2 Navigation & Off-Mesh Traversal Links */
    bool bake_all_8_aas_classes = true;
    std::vector<TraversalLinkSpec> traversal_links;

    /* Stage 5: Multi-Zone Acoustic SND v11 .sbsp */
    std::string default_reverb_bus = "reverb_industrial_hall";
    std::string default_gun_environment = "gun_indoor_large";
    std::vector<AcousticZoneSpec> acoustic_zones;

    /* Stage 6: Lighting, Volumetric Fog, Static Decals & Budget Optimization */
    FogEnvSpec fog_env;
    std::vector<StaticDecalSpec> static_decals;
    std::vector<AuthoredLightSpec> authored_lights;
    std::vector<LightProbeSpec> light_probes;
    std::vector<AmbientSpeakerSpec> ambient_speakers;
    std::vector<StaticPropSpec> static_props;
    std::vector<VistaMeshSpec> vista_meshes;
    std::vector<EmbeddedEntitySpec> embedded_entities;

    /* Per-stage completion ledger (indices 0..5 -> Stages 1..6) */
    bool stages_completed[6] = { false, false, false, false, false, false };
};

/* ---------------- Tagged Intermediate World Triangle & Scene ---------------- */

struct WbTaggedTri {
    world_tri_t tri{};
    std::string raw_material;
    std::string mesh_name;
    std::string collection_name;
    bool floor_support = false;
    uint32_t surface_type = 0;
    uint8_t rgba[4] = { 255u, 255u, 255u, 255u };
};

struct PortalEvalResult {
    std::string id;
    int yaw_deg = 0;
    std::string dir_token;
    df_world_portal_t portal{};
    float approach_box[6] = { 0 };
    bool approach_clear = true;
    size_t cut_wall_tris = 0;
};

struct WbRoomScene {
    std::vector<WbTaggedTri> tris;
    std::vector<PortalEvalResult> portals;
    std::vector<Aabb3> flight_boxes;
    std::vector<FireEmitterAnchor> fire_anchors;
    Aabb3 raw_bounds;
    Aabb3 walk_bounds;
    Aabb3 playable_bounds;
    size_t stripped_caulk_count = 0;
    size_t stripped_fire_card_count = 0;
    size_t sky_cap_tris = 0;
    size_t fused_prop_tris = 0;
    size_t decal_tris = 0;
    size_t matched_rule_tris = 0;
};

/* ---------------- Shared I/O, CST & Asset Provisioning ---------------- */

std::string wbwd_sanitize_stem(const std::string &raw);
std::string wbwd_join_path(const std::string &a, const std::string &b);
std::string wbwd_norm_slashes(const std::string &p);
bool wbwd_file_exists(const std::string &full_path);
bool wbwd_read_file(const std::string &full_path, std::vector<uint8_t> &out);
bool wbwd_read_text(const std::string &full_path, std::string &out);
size_t wbwd_file_size_or_zero(const std::string &full_path);

bool wbwd_ensure_mod_scaffold(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool wbwd_write_cooked_decl(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                            const std::string &cooked_text, int *out_conflicts, df_diag_list_t *diags);
bool wbwd_write_binary_transactional(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                                     const uint8_t *bytes, size_t len, df_diag_list_t *diags);
bool wbwd_delete_cooked_rel(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path, df_diag_list_t *diags);

/* Ensure a custom material logical path ("mods/<salt>/<stem>") has a valid Graphics-SDK
 * materials/<stem>.decl + opaque/linear BC3 images/<stem>.bimage on disk so sh_mb_build & render_sheet pass. */
bool wbwd_ensure_mod_material(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                              const std::string &mat_stem, const uint8_t rgba_tint[4],
                              bool two_sided, df_diag_list_t *diags);

std::string wbwd_recipe_rel_path(const std::string &room_name);
JsonVal wbwd_recipe_to_json(const WorldDocRecipe &r);
void wbwd_recipe_from_json(const JsonVal &root, WorldDocRecipe &r);
bool wbwd_load_or_init_recipe(const char *mod_dir, const std::string &room_name,
                              const JsonVal *params, WorldDocRecipe &out_recipe, df_diag_list_t *diags);
bool wbwd_save_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                    const WorldDocRecipe &recipe, df_diag_list_t *diags);
void wbwd_apply_params_to_recipe(const JsonVal *params, WorldDocRecipe &r);
JsonVal wbwd_list_rooms_json(const char *mod_dir);
int wbwd_parse_stage_index(const JsonVal *params, const char *action_fallback);

/* ---------------- Stage Builders & Solvers ---------------- */

bool wbwd_build_tagged_scene(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                             const std::string &salt, WorldDocRecipe &recipe,
                             bool apply_stage2_portals, bool apply_stage3_rules,
                             bool provision_materials, WbRoomScene &out_scene, df_diag_list_t *diags);

bool wbwd_emit_room_bmodels(df_coedit_bus_t *bus, const char *mod_dir, const WorldDocRecipe &recipe,
                            const WbRoomScene &scene, size_t *out_world_bmodel_bytes, df_diag_list_t *diags);

bool wbwd_emit_room_decls(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                          const WorldDocRecipe &recipe, const WbRoomScene &scene,
                          size_t world_bmodel_bytes, size_t world_bcm_bytes,
                          int *out_cst_conflicts, df_diag_list_t *diags);

bool wbwd_run_stage_1_geometry(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_run_stage_2_portals(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const std::string &salt, WorldDocRecipe &recipe,
                              JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_run_stage_3_collision(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &salt, WorldDocRecipe &recipe,
                                JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_probe_raycast(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                        const std::string &salt, WorldDocRecipe &recipe,
                        const float start_xyz[3], const float end_xyz[3],
                        JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_run_stage_4_navigation(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                 const std::string &salt, WorldDocRecipe &recipe,
                                 JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_run_stage_5_acoustics(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &salt, WorldDocRecipe &recipe,
                                JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_run_stage_6_lighting(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_analyze_budget(df_core_ctx_t *core, const char *mod_dir, const std::string &salt,
                         const WorldDocRecipe &recipe, JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_auto_optimize_budget(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags);

bool wbwd_clear_stage(df_coedit_bus_t *bus, const char *mod_dir, WorldDocRecipe &recipe,
                      int stage_num, JsonVal &out_res, df_diag_list_t *diags);

} /* namespace wbwd */

#endif /* DF_WBWD_INTERNAL_H */
