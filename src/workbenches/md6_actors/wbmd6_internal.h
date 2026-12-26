/* wbmd6_internal.h -- Internal data structures and stage contracts for the
 * 9-Stage MD6Doc Skeletal Actor, 20-Sphere Gore Wounds + Frontal Headshot X-Ray,
 * Zero-Havok Plain-Text idDeclAF Custom Ragdoll, and 2-Actor Glory Kill Workbench.
 * Pure 7-bit ASCII.
 */
#ifndef WBMD6_INTERNAL_H
#define WBMD6_INTERNAL_H

#include "../df_workbenches.h"
#include "../../cook/df_cook.h"
#include "../../cook/model/df_model_ext.h"

#include <cmath>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace wbmd6 {

/* ---------------- Lightweight RFC 8259 JSON DOM ---------------- */

enum class JType {
    Null = 0,
    Bool,
    Num,
    Str,
    Arr,
    Obj
};

struct JsonVal {
    JType type = JType::Null;
    bool b = false;
    double n = 0.0;
    std::string s;
    std::vector<JsonVal> arr;
    std::vector<std::pair<std::string, JsonVal>> obj;

    static JsonVal make_null() { return JsonVal{}; }
    static JsonVal make_bool(bool v) { JsonVal j; j.type = JType::Bool; j.b = v; return j; }
    static JsonVal make_num(double v) { JsonVal j; j.type = JType::Num; j.n = std::isfinite(v) ? v : 0.0; return j; }
    static JsonVal make_str(const std::string &v) { JsonVal j; j.type = JType::Str; j.s = v; return j; }
    static JsonVal make_arr() { JsonVal j; j.type = JType::Arr; return j; }
    static JsonVal make_obj() { JsonVal j; j.type = JType::Obj; return j; }

    bool is_obj() const { return type == JType::Obj; }
    bool is_arr() const { return type == JType::Arr; }
    bool is_str() const { return type == JType::Str; }
    bool is_num() const { return type == JType::Num; }
    bool is_bool() const { return type == JType::Bool; }

    const JsonVal *get(const char *key) const;
    JsonVal *get_mut(const char *key);
    void set(const std::string &key, JsonVal val);
    void push(JsonVal val);

    std::string str_or(const char *key, const std::string &def = "") const;
    double num_or(const char *key, double def = 0.0) const;
    int int_or(const char *key, int def = 0) const;
    bool bool_or(const char *key, bool def = false) const;
    bool vec3_or(const char *key, float out[3], const float def[3] = nullptr) const;
};

bool json_parse(const char *text, JsonVal &out);
std::string json_stringify(const JsonVal &v, bool pretty = false);

/* ---------------- 3D Math & Rig Kinematics ---------------- */

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

inline Vec3 v3(float x, float y, float z) { return Vec3{x, y, z}; }
inline Vec3 v3_add(Vec3 a, Vec3 b) { return Vec3{a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 v3_sub(Vec3 a, Vec3 b) { return Vec3{a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec3 v3_scale(Vec3 a, float s) { return Vec3{a.x * s, a.y * s, a.z * s}; }
inline float v3_dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline float v3_len(Vec3 a) { return std::sqrt(v3_dot(a, a)); }
inline Vec3 v3_norm(Vec3 a, Vec3 fallback = Vec3{0.0f, 1.0f, 0.0f}) {
    float l = v3_len(a);
    return (l > 1e-6f) ? v3_scale(a, 1.0f / l) : fallback;
}

struct ActorJointInfo {
    std::string name;
    int parent = -1;
    float local_quat[4] = {0.0f, 0.0f, 0.0f, 1.0f};
    float local_trans[3] = {0.0f, 0.0f, 0.0f};
    float world_mat[12] = {
        1.0f, 0.0f, 0.0f, 0.0f,
        0.0f, 1.0f, 0.0f, 0.0f,
        0.0f, 0.0f, 1.0f, 0.0f
    };
    Vec3 world_pos() const { return Vec3{world_mat[3], world_mat[7], world_mat[11]}; }
    Vec3 local_x_world() const { return v3_norm(Vec3{world_mat[0], world_mat[4], world_mat[8]}, Vec3{1.0f, 0.0f, 0.0f}); }
    Vec3 local_y_world() const { return v3_norm(Vec3{world_mat[1], world_mat[5], world_mat[9]}, Vec3{0.0f, 1.0f, 0.0f}); }
    Vec3 local_z_world() const { return v3_norm(Vec3{world_mat[2], world_mat[6], world_mat[10]}, Vec3{0.0f, 0.0f, 1.0f}); }
};

struct ActorSubmeshInfo {
    std::string name;
    std::string material;
    uint32_t num_verts = 0;
    uint32_t num_tris = 0;
    uint32_t num_blend_shapes = 0;
    float bmin[3] = {0.0f, 0.0f, 0.0f};
    float bmax[3] = {0.0f, 0.0f, 0.0f};
};

struct ActorAnimClipInfo {
    std::string alias;
    std::string rel_path;
    int num_frames = 0;
    int fps = 30;
};

struct LoadedActorRig {
    bool has_skl = false;
    bool has_mesh = false;
    uint16_t crc = 0;
    uint16_t padded_joints = 0;
    std::string skl_rel_path;
    std::string mesh_rel_path;
    std::string skeleton_logical;
    float aabb_min[3] = {-20.0f, -20.0f, 0.0f};
    float aabb_max[3] = { 20.0f,  20.0f, 80.0f};
    std::vector<ActorJointInfo> joints;
    std::vector<ActorSubmeshInfo> submeshes;
    std::vector<ActorAnimClipInfo> clips;

    int find_joint_ci(const std::string &jname) const;
    int find_joint_substr_ci(const char *needle) const;
};

/* ---------------- 9-Stage MD6Doc Recipe Schema ---------------- */

struct SocketDef {
    std::string name;
    std::string joint;
    float origin[3] = {0.0f, 0.0f, 0.0f};
    float angles[3] = {0.0f, 0.0f, 0.0f};
};

struct MeshKitDef {
    std::string name;
    std::vector<std::string> meshes;
    bool hide_in_snapeditor = false;
};

struct WoundSphereDef {
    char slot = 'A';              /* 'A'..'T' (16 general A..H/K..R + 4 dedicated I,J,S,T) */
    std::string name;
    std::string joint;
    float offset[3] = {0.0f, 0.0f, 0.0f};
    float radius = 8.0f;
    bool special_slot = false;    /* true for I, J, S, T */
};

struct WoundEllipsoidDef {
    char axis_slot = 'X';         /* 'X', 'Y', 'Z' */
    std::string name;
    std::string joint;
    float center[3] = {0.0f, 0.0f, 40.0f};
    float radii[3] = {12.0f, 10.0f, 18.0f};
};

struct HitGroupColliderDef {
    std::string name;             /* e.g. "head", "chest", "torso", "shoulder_l", "shoulder_r" */
    std::string joint;
    std::string surface_type = "SURFTYPE_FLESH";
    std::string blood_fx = "fx/gore/blood_spray_1";
    float damage_scale = 1.0f;
    float offset[3] = {0.0f, 0.0f, 0.0f};
    float radius = 10.0f;
    bool is_capsule = false;
    float capsule_end[3] = {0.0f, 0.0f, 0.0f};
    bool is_head_weakpoint = false;
};

struct HeadshotXRayReport {
    bool executed = false;
    bool passed = true;
    bool auto_tuned = false;
    bool center_ray_occluded = false;
    int total_rays = 0;
    int hit_head_rays = 0;
    int occluded_rays = 0;
    double occlusion_ratio = 0.0;
    double pre_tune_occlusion_ratio = 0.0;
    std::string head_group;
    std::string worst_occluder;
    float head_world_center[3] = {0.0f, 0.0f, 68.0f};
    float head_radius = 9.0f;
};

struct AfBodyDef {
    std::string name;
    std::string joint;
    std::string shape = "cylinder";   /* "box", "cylinder", "dodecahedron" */
    std::string mod = "orientation";  /* "orientation", "both", "position" */
    float origin[3] = {0.0f, 0.0f, 0.0f};
    float angles[3] = {0.0f, 0.0f, 0.0f};
    float size[3] = {8.0f, 8.0f, 14.0f};
    float density = 0.25f;
};

struct AfConstraintDef {
    std::string name;
    std::string kind = "hinge";       /* "hinge", "ballAndSocketJoint", "universalJoint" */
    std::string body1;                /* child body */
    std::string body2;                /* parent body */
    std::string anchor_joint;
    bool use_explicit_anchor = false;
    float anchor_pos[3] = {0.0f, 0.0f, 0.0f};
    float axis[3] = {0.0f, 1.0f, 0.0f};
    float limit_min_deg = -45.0f;
    float limit_max_deg = 65.0f;
    float axis_child_y_cos = 1.0f;
    float anchor_child_dist = 0.0f;
};

struct AfAttachmentDef {
    std::string name;
    std::string joint;
    std::string def_name;
    bool spawn_on_death_only = true;
    bool start_bound_to_anim_master = true;
    bool valid = true;
};

struct AnimWebStateDef {
    std::string name;
    std::string anim_alias;
    bool looping = true;
};

struct AnimWebEdgeDef {
    std::string from_state;
    std::string to_state;
    int blend_ms = 120;
};

struct SyncInteractionDef {
    std::string name;
    std::string approach = "front";   /* "front", "back", "left", "right" */
    std::string attacker_anim = "glory_kill_front_att";
    std::string victim_anim = "glory_kill_front_vic";
    float sync_distance = 72.0f;
    float attacker_offset[3] = {0.0f, 72.0f, 0.0f};
    float victim_yaw_deg = 180.0f;
    int window_start_frame = 4;
    int window_end_frame = 18;
    int kill_frame = 12;
    int num_frames = 30;
    bool valid = true;
    std::string validation_note;
};

struct AnimAliasDef {
    std::string name;
    std::string anim_path;
    int num_frames = 20;
};

struct AnimEventDef {
    std::string anim_alias;
    int requested_frame = 0;
    int clamped_frame = 0;
    std::string command;
    std::string arg;
};

struct Md6DocRecipe {
    std::string actor_name;
    /* Stage 1: Rig & Mesh Ingestion */
    std::string source_path;
    std::string default_material;
    float import_scale = 1.0f;
    bool import_z_up = true;

    /* Stage 2: Joint Budget & SIMD-24 Padding */
    int max_joints = 248;
    bool fold_leaf_helpers = true;
    bool enforce_simd_24 = true;
    int last_folded_joints = 0;
    int last_simd_padded_joints = 0;

    /* Stage 3: Bone Sockets + *_snapeditor.md6 Mirror + MeshKits */
    bool mirror_snapeditor_sockets = true;
    bool emit_eye_fx_decl = false;
    std::string eye_fx_socket = "tag_fx_eyes";
    std::vector<SocketDef> sockets;
    std::vector<MeshKitDef> mesh_kits;

    /* Stage 4: 20-Sphere Living Wounds & Frontal Headshot Occlusion X-Ray */
    bool wounds_configured = false;
    int use_wound_clip = 0; /* F-803 safe default: 0 + prezdrawwound */
    float max_headshot_occlusion = 0.05f;
    std::vector<WoundSphereDef> wound_spheres;
    std::vector<WoundEllipsoidDef> wound_ellipsoids;
    std::vector<HitGroupColliderDef> hit_groups;
    HeadshotXRayReport last_xray;

    /* Stage 5: Zero-Havok Plain-Text idDeclAF Custom Ragdoll */
    bool ragdoll_configured = false;
    float ragdoll_total_mass = 180.0f;
    int last_renamed_forbidden_bodies = 0;
    int last_realigned_hinges = 0;
    int last_clamped_anchors = 0;
    std::vector<AfBodyDef> af_bodies;
    std::vector<AfConstraintDef> af_constraints;
    std::vector<AfAttachmentDef> af_attachments;

    /* Stage 6: Tight Editor Bounds & Preview SFX */
    bool bounds_configured = false;
    float editor_bmin[3] = {-24.0f, -24.0f, 0.0f};
    float editor_bmax[3] = { 24.0f,  24.0f, 84.0f};
    float editor_size[3] = { 48.0f,  48.0f, 84.0f};
    float editor_offset[3] = {0.0f, 0.0f, 0.0f};
    float bounds_padding = 1.0f;
    std::string display_name;
    std::string editor_category = "Demons/Custom";
    std::string preview_sfx = "play_hellknight_alert";
    std::string inherit_entity;

    /* Stage 7: AnimWeb & Explicit Pain/Stagger Policy */
    bool animweb_configured = false;
    std::string default_state = "idle";
    std::string pain_policy = "PAIN_STAGGER_VULNERABLE";
    bool strip_eternal_dizzy_fx = true;
    int stripped_dizzy_count = 0;
    float sync_death_health_ratio = 0.28f;
    bool require_stagger_for_gk = true;
    std::vector<AnimWebStateDef> animweb_states;
    std::vector<AnimWebEdgeDef> animweb_edges;

    /* Stage 8: 2-Actor Glory Kill / Sync Interaction */
    bool sync_configured = false;
    std::vector<SyncInteractionDef> sync_interactions;

    /* Stage 9: Frame-Event Timeline (0 <= frame < numFrames - 1) */
    bool events_configured = false;
    int last_clamped_events = 0;
    std::vector<AnimAliasDef> anim_aliases;
    std::vector<AnimEventDef> anim_events;
};

/* ---------------- Shared Helpers Across wbmd6_*.cpp ---------------- */

std::string wbmd6_to_lower(const std::string &s);
int wbmd6_stricmp(const char *a, const char *b);
bool wbmd6_contains_ci(const std::string &hay, const char *needle);
std::string wbmd6_sanitize_stem(const std::string &raw);
std::string wbmd6_join_path(const std::string &base, const std::string &rel);

bool wbmd6_file_exists(const std::string &full_path);
bool wbmd6_read_file(const std::string &full_path, std::vector<uint8_t> &out);
bool wbmd6_read_text(const std::string &full_path, std::string &out);

bool wbmd6_ensure_mod_scaffold(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);

/* Non-destructive 3-way CST + cook-state ledger merge committed via df_coedit_write_transactional */
bool wbmd6_write_cooked_decl(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                             const std::string &cooked_text, int *out_conflicts, df_diag_list_t *diags);

bool wbmd6_write_binary_transactional(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                                      const uint8_t *bytes, size_t len, df_diag_list_t *diags);

std::string wbmd6_recipe_rel_path(const std::string &actor_name);
bool wbmd6_recipe_load(const char *mod_dir, const std::string &actor_name, Md6DocRecipe &out_recipe);
bool wbmd6_recipe_save(df_coedit_bus_t *bus, const char *mod_dir, const Md6DocRecipe &recipe, df_diag_list_t *diags);
JsonVal wbmd6_recipe_to_json(const Md6DocRecipe &r);

/* Rig loading, Stage 1 (ingest/inspect) & Stage 2 (fold_joint_budget + SIMD-24 pad) */
bool wbmd6_load_actor_rig(const char *mod_dir, const std::string &actor_name,
                          LoadedActorRig &out_rig, df_diag_list_t *diags);

bool wbmd6_stage_ingest_rig(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                            Md6DocRecipe &recipe, const JsonVal &params,
                            LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags);

bool wbmd6_stage_inspect_actor(const char *mod_dir, Md6DocRecipe &recipe,
                               LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags);

bool wbmd6_stage_fold_joint_budget(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                   Md6DocRecipe &recipe, const JsonVal &params,
                                   LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags);

/* Stage 4 (20-Sphere Wounds + Frontal Headshot X-Ray) & Stage 5 (Zero-Havok Plain-Text idDeclAF) */
void wbmd6_seed_default_wounds(Md6DocRecipe &recipe, const LoadedActorRig &rig);
HeadshotXRayReport wbmd6_run_headshot_xray(Md6DocRecipe &recipe, const LoadedActorRig &rig, bool auto_tune);

bool wbmd6_stage_author_wounds(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                               Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                               bool write_decls, JsonVal &out_stage_json, df_diag_list_t *diags);

bool wbmd6_stage_check_headshot_occlusion(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                          Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal &params,
                                          JsonVal &out_stage_json, df_diag_list_t *diags);

bool wbmd6_stage_build_ragdoll_af(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                  Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                  bool write_decls, JsonVal &out_stage_json, df_diag_list_t *diags);

/* Stages 3, 6, 7, 8, 9 in wb_md6_actors.cpp */
bool wbmd6_emit_md6_pair(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                         Md6DocRecipe &recipe, const LoadedActorRig &rig,
                         int *out_conflicts, df_diag_list_t *diags);

} /* namespace wbmd6 */

#endif /* WBMD6_INTERNAL_H */
