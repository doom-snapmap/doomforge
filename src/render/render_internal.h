/* render_internal.h -- Internal C++20 interfaces for swapchainless D3D11/WARP
 * offscreen rendering, scene/asset loading, 6-fault assertions, and bake-icon.
 */
#ifndef DF_RENDER_INTERNAL_H
#define DF_RENDER_INTERNAL_H

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <d3dcompiler.h>
#include <wrl/client.h>

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include "df_render.h"
#include "df_shaders.h"
#include "../cook/df_cook.h"
#include "../cook/image/df_image_ext.h"
#include "../cook/model/df_model_ext.h"
#include "../cook/swf/df_swf_ext.h"
#include "../cook/world/df_world_ext.h"

static_assert(sizeof(df_render_vertex_t) == 68, "df_render_vertex_t ABI must be 68 bytes");
static_assert(sizeof(df_hlsl_frame_cb_t) == 256, "df_hlsl_frame_cb_t ABI must be 256 bytes");
static_assert(sizeof(df_hlsl_surface_cb_t) == 512, "df_hlsl_surface_cb_t ABI must be 512 bytes");

namespace df_render {

using Microsoft::WRL::ComPtr;

constexpr float kPi = 3.14159265358979323846f;

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

inline Vec3 v3_make(float x, float y, float z) { return Vec3{x, y, z}; }
inline Vec3 v3_add(Vec3 a, Vec3 b) { return Vec3{a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 v3_sub(Vec3 a, Vec3 b) { return Vec3{a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec3 v3_scale(Vec3 a, float s) { return Vec3{a.x * s, a.y * s, a.z * s}; }
inline float v3_dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline Vec3 v3_cross(Vec3 a, Vec3 b) {
    return Vec3{
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x
    };
}
inline float v3_len(Vec3 a) { return std::sqrt(v3_dot(a, a)); }
inline Vec3 v3_norm(Vec3 a, Vec3 fallback = {0.0f, 0.0f, 1.0f}) {
    float l = v3_len(a);
    return (l > 1e-7f) ? v3_scale(a, 1.0f / l) : fallback;
}

struct Aabb3 {
    float bmin[3] = { 1e30f,  1e30f,  1e30f};
    float bmax[3] = {-1e30f, -1e30f, -1e30f};

    bool valid() const {
        return bmin[0] <= bmax[0] && bmin[1] <= bmax[1] && bmin[2] <= bmax[2];
    }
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
    Vec3 center() const {
        if (!valid()) return Vec3{0.0f, 0.0f, 0.0f};
        return Vec3{
            0.5f * (bmin[0] + bmax[0]),
            0.5f * (bmin[1] + bmax[1]),
            0.5f * (bmin[2] + bmax[2])
        };
    }
    Vec3 size() const {
        if (!valid()) return Vec3{0.0f, 0.0f, 0.0f};
        return Vec3{bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2]};
    }
    float radius() const {
        Vec3 s = size();
        return 0.5f * v3_len(s);
    }
};

/* Row-major 4x4 column-vector matrix utilities (v' = M * v, translation at m[3], m[7], m[11]). */
void mat4_identity(float out[16]);
void mat4_mul(const float a[16], const float b[16], float out[16]);
bool mat4_invert(const float m[16], float inv_out[16]);
void mat4_from_trs(const float t[3], const float q_xyzw[4], const float s[3], float out[16]);
void mat4_look_at_zup(Vec3 eye, Vec3 target, float out_view[16]);
void mat4_perspective_d3d(float fov_y_deg, float aspect, float z_near, float z_far, float out_proj[16]);
void mat4_ortho_off_center_d3d(float left, float right, float bottom, float top,
                               float z_near, float z_far, float out_proj[16]);
Vec3 mat4_transform_point(const float m[16], Vec3 p);
Vec3 mat4_transform_dir(const float m[16], Vec3 d);
bool project_world_to_tile_px(const float view_proj[16], Vec3 world_pt,
                              int tile_w, int tile_h, float &out_x, float &out_y);

struct SkinCbData {
    float joint_mats[256][16];
};

struct TextureData {
    std::string key;
    uint32_t width = 0;
    uint32_t height = 0;
    bool is_cubemap = false;
    std::vector<uint8_t> rgba; /* width * height * 4 (x6 if cubemap) */
    double zero_alpha_pct = 0.0;
    double opaque_alpha_pct = 100.0;
    double max_luminance = 0.0;

    bool is_binary_alpha_cutout() const {
        return !is_cubemap && zero_alpha_pct >= 5.0 && opaque_alpha_pct >= 10.0;
    }
};

struct MaterialDesc {
    std::string name;
    std::string rel_path;
    df_prog_family_t family = DF_PROG_LAYERED;
    int alpha_mode = 0; /* 0 = opaque, 1 = cutout, 2 = translucent */
    float alphatest_ref = 0.5f;
    bool twosided = false;
    bool is_emissive = false;
    bool is_sky = false;
    bool skybox_degamma = true;
    bool has_explicit_color2 = false;
    bool color2_dynamically_driven = false;
    bool is_grate_or_railing = false;
    float base_color_tint[4] = {1.0f, 1.0f, 1.0f, 1.0f};
    float emissive_color2[4] = {0.0f, 0.0f, 0.0f, 1.0f};
    float smoothness_scale = 0.55f;
    float spec_scale = 0.50f;
    float flipbook_refract[4] = {1.0f, 1.0f, 0.0f, 1.33f};
    int albedo_tex = -1;
    int normal_tex = -1;
    int spec_tex = -1;
    int smooth_tex = -1;
    int emissive_tex = -1;
    int cube_tex = -1;
};

struct DrawMesh {
    std::string name;
    std::string source_file;
    int material_idx = -1;
    bool skinned = false;
    int rig_idx = -1;
    uint32_t bcm_contents_mask = 0;
    bool is_aas_nav = false;
    bool is_hud_2d = false;
    bool is_skybox = false;
    int hud_sort_depth = 0;
    float model_mat[16];
    Aabb3 local_bounds;
    std::vector<df_render_vertex_t> verts;
    std::vector<uint32_t> indices;
};

struct SocketTag {
    std::string name;
    std::string parent_joint;
    std::string decl_file;
    float local_offset[3] = {0.0f, 0.0f, 0.0f};
    bool is_snapeditor_rig = false;
    bool parent_missing_or_null = false;
    bool referenced_by_fx = false;
};

struct AnimClipData {
    std::string name;
    std::string rel_path;
    uint32_t num_frames = 0;
    uint32_t fps = 30;
    bool is_bringup = false;
    bool is_fire = false;
    bool is_idle = false;
    int pull_trigger_frame = -1;
    int aim_ready_frame = -1;
    std::vector<uint8_t> raw_bytes;
};

struct RigData {
    std::string name;
    std::string md6_decl_file;
    std::string skl_rel_path;
    df_md6skl_parsed_t skl{};
    bool has_skl = false;
    bool has_snapeditor_md6 = false;
    std::string snapeditor_md6_file;
    std::vector<SocketTag> gameplay_tags;
    std::vector<SocketTag> snapeditor_tags;
    std::vector<std::string> required_fx_tags;
    std::vector<AnimClipData> clips;

    ~RigData() {
        if (has_skl) {
            df_md6skl_free(&skl);
            has_skl = false;
        }
    }
    RigData() = default;
    RigData(const RigData &) = delete;
    RigData &operator=(const RigData &) = delete;
    RigData(RigData &&o) noexcept { *this = std::move(o); }
    RigData &operator=(RigData &&o) noexcept {
        if (this != &o) {
            if (has_skl) df_md6skl_free(&skl);
            name = std::move(o.name);
            md6_decl_file = std::move(o.md6_decl_file);
            skl_rel_path = std::move(o.skl_rel_path);
            skl = o.skl;
            has_skl = o.has_skl;
            o.has_skl = false;
            std::memset(&o.skl, 0, sizeof(o.skl));
            has_snapeditor_md6 = o.has_snapeditor_md6;
            snapeditor_md6_file = std::move(o.snapeditor_md6_file);
            gameplay_tags = std::move(o.gameplay_tags);
            snapeditor_tags = std::move(o.snapeditor_tags);
            required_fx_tags = std::move(o.required_fx_tags);
            clips = std::move(o.clips);
        }
        return *this;
    }
};

struct BcmTri {
    float v[3][3];
    uint32_t mask = 0;
    std::string source_file;
};

struct BallisticProbeResult {
    Vec3 origin{};
    Vec3 end_pt{};
    Vec3 hit_pt{};
    bool blocked_by_solid_01 = false;
    uint32_t hit_mask = 0;
    std::string grate_source;
    std::string bcm_file;
};

struct ResolvedSocket {
    std::string name;
    Vec3 world_pos{};
    Vec3 world_fwd{1.0f, 0.0f, 0.0f};
    bool dropped_to_origin_feet = false;
    std::string source_file;
};

struct ScenePackage {
    std::string mod_dir;
    std::string target_name;
    std::string salt = "dfrend01";
    uint64_t tree_stamp = 0;
    df_sheet_preset_t detected_preset = DF_SHEET_PROP;

    std::vector<TextureData> textures;
    std::vector<MaterialDesc> materials;
    std::vector<RigData> rigs;

    std::vector<DrawMesh> world_meshes;
    std::vector<DrawMesh> bcm_meshes;
    std::vector<DrawMesh> aas_meshes;
    std::vector<DrawMesh> hud_meshes;

    float hud_frame_w = 1280.0f;
    float hud_frame_h = 720.0f;
    int env_cubemap_tex = -1;

    std::vector<Aabb3> portals_512x256;
    std::vector<Aabb3> ragdoll_bodies;
    std::vector<std::pair<Vec3, Vec3>> aas_reach_lines;

    float wound_spheres[20][4]{};
    float wound_ellipsoids[3][4]{};
    int active_wound_count = 0;

    Aabb3 visual_bounds;
    bool has_explicit_editor_aabb = false;
    std::string editor_aabb_file;
    Aabb3 editor_aabb;

    std::vector<BcmTri> bcm_tris;
    std::vector<BallisticProbeResult> ballistic_probes;
    std::vector<ResolvedSocket> resolved_sockets;

    /* Skeletal weapon / actor animation timeline telemetry */
    bool has_weapon_timeline = false;
    int primary_rig_idx = -1;
    int equip_clip_idx = -1;
    int fire_clip_idx = -1;
    int idle_clip_idx = -1;
    uint32_t equip_frame = 0;
    uint32_t ready_frame = 0;
    uint32_t first_fire_frame = 0;
    double first_fire_muzzle_pitch_deg = 0.0;
    Vec3 muzzle_pos_equip{};
    Vec3 muzzle_dir_equip{1.0f, 0.0f, 0.0f};
    Vec3 muzzle_pos_ready{};
    Vec3 muzzle_dir_ready{1.0f, 0.0f, 0.0f};
    Vec3 muzzle_pos_fire{};
    Vec3 muzzle_dir_fire{1.0f, 0.0f, 0.0f};
    std::string weapon_fault_file;

    /* FX origin-at-feet telemetry */
    bool fx_at_feet_detected = false;
    std::string fx_fault_file;
    std::string fx_fault_detail;
};

/* Evaluate a rig's SkinCB joint matrices and optional world joint transforms at (clip_idx, frame). */
void evaluate_rig_pose(const RigData &rig, int clip_idx, uint32_t frame,
                       SkinCbData &out_skin_cb,
                       std::vector<float> *out_world_mats16 = nullptr);

/* Compute fast directory modification stamp for warm scene caching. */
uint64_t compute_mod_tree_stamp(const char *mod_dir);

/* Load or build a complete ScenePackage from mod_dir (+ warm stock fallback via core). */
bool load_scene_package(df_core_ctx_t *core, const char *mod_dir, const char *target_name,
                        ScenePackage &out_scene, df_diag_list_t *diags);

enum class PassContentKind {
    WorldMeshes = 0,
    CollisionBcm8 = 1,
    NavAas2 = 2,
    Hud2D = 3
};

struct ViewportPassDesc {
    int vp_x = 0;
    int vp_y = 0;
    int vp_w = 320;
    int vp_h = 240;
    PassContentKind content = PassContentKind::WorldMeshes;
    df_view_debug_mode_t debug_mode = DF_VIEW_LIT_PBR;
    float view_mat[16];
    float proj_mat[16];
    Vec3 eye{0.0f, 0.0f, 0.0f};
    float time_s = 0.0f;
    float exposure = 1.0f;
    bool show_wounds = false;
    bool draw_skybox = false;
    bool matte_lighting = false; /* unperturbed neutral lighting for dual-backdrop bake-icon */
    int anim_clip_idx = -1;
    uint32_t anim_frame = 0;
    float hud_canvas_aspect = 16.0f / 9.0f; /* 16:9 or 21:9 for Hud2D */
};

/* Opaque D3D11 device & GPU resource cache wrapper stored in df_render_ctx_t::internal_state. */
struct RenderDeviceState;

/* Acquire a shared warm D3D11/WARP context for headless render-sheet and bake-icon calls. */
df_render_ctx_t *acquire_warm_render_ctx(int prefer_warp, df_diag_list_t *diags);

/* Obtain cached ScenePackage on the device state (reloading automatically if mod_dir changed). */
const ScenePackage *get_or_load_cached_scene(df_render_ctx_t *rctx, df_core_ctx_t *core,
                                             const char *mod_dir, const char *target_name,
                                             df_diag_list_t *diags);

/* Render 1 or more viewports into an atlas_w x atlas_h RGBA8 framebuffer in a single D3D11 submission. */
bool execute_d3d11_passes(df_render_ctx_t *rctx,
                          const ScenePackage &scene,
                          int atlas_w, int atlas_h,
                          const float clear_rgba[4],
                          const ViewportPassDesc *passes, size_t pass_count,
                          uint8_t *out_rgba8,
                          df_diag_list_t *diags);

/* Fast PNG writer helper configuring fast lossless DEFLATE compression. */
bool write_png_fast(const char *path, int w, int h, const uint8_t *rgba8);

/* Tile telemetry & 6-fault assertion evaluation (render_assertions.cpp). */
struct TileMetrics {
    std::string label;
    df_view_debug_mode_t debug_mode = DF_VIEW_LIT_PBR;
    int x = 0;
    int y = 0;
    int w = 0;
    int h = 0;
    double non_bg_coverage_pct = 0.0;
    double hazard_magenta_pct = 0.0;
    double backface_amber_pct = 0.0;
    double max_luminance = 0.0;
    double mean_luminance = 0.0;
};

struct AssertionInputs {
    df_sheet_preset_t preset = DF_SHEET_PROP;
    const uint8_t *atlas_rgba = nullptr;
    int atlas_w = 0;
    int atlas_h = 0;
    const uint8_t *bg_rgba_u8 = nullptr; /* 4 bytes clear color */
    const ViewportPassDesc *passes = nullptr;
    size_t pass_count = 0;
    int front_lit_tile = -1;
    int hazard_tile = -1;
    int emissive_tile = -1;
    int gizmo_aabb_tile = -1;
};

void measure_and_assert_sheet(const ScenePackage &scene,
                              const AssertionInputs &in,
                              bool run_assertions,
                              std::vector<TileMetrics> &out_tiles,
                              df_render_sheet_report_t &io_report,
                              df_diag_list_t *diags);

} /* namespace df_render */

#endif /* DF_RENDER_INTERNAL_H */
