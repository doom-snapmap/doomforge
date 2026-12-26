/* worldedit_scene.cpp -- Doomforge Phase 7 From-Scratch 3D World Blockout & Volume Scene Engine:
 *   - df_worldedit_init across all 4 starter templates (arena_starter, outdoor_canyon,
 *     two_floor_facility, empty_grid) writing clean human-readable .studio/worlds/<room>.world.json.
 *   - Architectural CSG / Brush Primitives: box, hollow_room (wall_thickness), stairs
 *     (enforcing step_height <= 18.0u DOOM walkable step rule + auto-paired smooth player-clip ramp),
 *     ramp, arch, cylinder, subtract CSG carver, and doorway_512x256 cardinal SnapMap portal cutters,
 *     with per-brush and per-face material & UV scale/offset/rotation.
 *   - 6-Face Push-Pull Extrusion (df_worldedit_mutate_json extrude_face): +x/-x/+y/-y/+z/-z snapped
 *     to grid (8u..128u), clamping minimum brush thickness >= 8u, plus add_brush, update_item,
 *     delete_item, add_terrain, add_volume, set_world -- all recording atomic df_undo_record entries.
 *   - Functional Volumes: Collision (0x19 solid, player_clip 0x18, shoot_through 0x18, bullet_only 0x01),
 *     Native AI Traversal (traversal_climb, traversal_jump, traversal_drop, traversal_flight, nav_exclude),
 *     fog_bounds, acoustic_zone (SBSP), shadow-budgeted light_point (6 slices) & light_spot (1 slice)
 *     against 256 / 819 GL / 1024 VK caps, and DOOM 2016 Scale Reference Mannequins (player_slayer_83u,
 *     monster48, monster96, monster128, doorway_512x256).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "df_composer.h"
#include "../workbenches/worlddoc/wbwd_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

/* ---------------- Shared Internal WorldEdit Scene & Terrain Model ---------------- */
namespace df_we {

struct WeFaceOverride {
    std::string face;     /* "-x", "+x", "-y", "+y", "-z", "+z" */
    std::string material;
    float uv_scale[2] = { 1.0f, 1.0f };
    float uv_offset[2] = { 0.0f, 0.0f };
    float uv_rot_deg = 0.0f;
};

struct WeBrush {
    std::string id;
    std::string name;
    std::string shape = "box"; /* box, hollow_room, stairs, ramp, arch, cylinder, subtract, doorway_512x256 */
    float mins[3] = { -128.0f, -128.0f, 0.0f };
    float maxs[3] = {  128.0f,  128.0f, 128.0f };
    std::string material = "foundry_wall_panel";
    float uv_scale[2] = { 1.0f, 1.0f };
    float uv_offset[2] = { 0.0f, 0.0f };
    float uv_rot_deg = 0.0f;
    std::vector<WeFaceOverride> face_overrides;
    float wall_thickness = 32.0f;
    int step_count = 8;
    bool auto_player_clip_ramp = true;
    int yaw_deg = 0;       /* 0=+X, 90=+Y, 180=-X, 270=-Y */
    int sides = 8;         /* cylinder / arch segments */
    uint32_t mask = 0x19u; /* 0x19 solid, 0x18 shoot-through, 0x01 bullet-only, 0x00 visual */
    bool visible = true;
    bool locked = false;
};

struct WeTerrain {
    std::string id;
    std::string name;
    float origin[3] = { -1024.0f, -1024.0f, 0.0f };
    float size[2] = { 2048.0f, 2048.0f };
    int cells_x = 32;
    int cells_y = 32;
    std::string layer_materials[4] = {
        "hell_basalt_rock",
        "hell_ash_dirt",
        "uac_tech_metal",
        "hell_molten_lava"
    };
    std::vector<float> heights; /* (cells_x + 1) * (cells_y + 1) world Z */
    std::vector<float> splats;  /* (cells_x + 1) * (cells_y + 1) * 4 normalized weights */
    bool visible = true;
    bool locked = false;
};

struct WeVolume {
    std::string id;
    std::string name;
    std::string kind = "collision_solid";
    std::string preset; /* player_slayer_83u, monster48, monster96, monster128, doorway_512x256 */
    float mins[3] = { -64.0f, -64.0f, 0.0f };
    float maxs[3] = {  64.0f,  64.0f, 128.0f };
    uint32_t mask = 0x19u;
    std::string material;
    float start_xyz[3] = { 0.0f, 0.0f, 0.0f };
    float end_xyz[3] = { 0.0f, 128.0f, 128.0f };
    bool bidirectional = true;
    float max_hull_radius = 64.0f;
    uint16_t travel_time = 85u;
    float fog_color_rgb[3] = { 0.14f, 0.15f, 0.18f };
    float fog_density = 0.0018f;
    float height_fog_density = 0.0045f;
    float height_fog_falloff = 0.0080f;
    float height_fog_base_z = 0.0f;
    float inscatter_color_rgb[3] = { 0.86f, 0.58f, 0.34f };
    uint16_t environment_slot = 1u;
    std::string reverb_bus = "reverb_industrial_hall";
    std::string gun_environment = "gun_indoor_large";
    float pos[3] = { 0.0f, 0.0f, 220.0f };
    float dir[3] = { 0.0f, 0.0f, -1.0f };
    float color_rgb[3] = { 1.0f, 0.90f, 0.78f };
    float radius = 640.0f;
    float spot_outer_deg = 75.0f;
    float spot_inner_deg = 45.0f;
    int mobility = 2; /* DF_LIGHT_MOB_STATIONARY_SHADOWED */
    bool cast_shadows = true;
    bool flickering = false;
    int yaw_deg = 0;
    bool visible = true;
    bool locked = false;
};

struct WeSceneDoc {
    std::string room_name = "arena_starter";
    std::string display_name = "Arena Starter";
    std::string template_id = "arena_starter";
    std::string theme = "#str_snap_module_theme_industrial";
    float grid_snap = 16.0f;
    bool open_roof_sky = false;
    std::string sky_material = "hell_canyon_sky";
    int next_id = 1;
    std::vector<WeBrush> brushes;
    std::vector<WeTerrain> terrains;
    std::vector<WeVolume> volumes;
};

struct WeTri {
    float v[3][3];
    float n[3];
    float uv[3][2];
    uint32_t mask = 0x19u;
    bool emit_render = true;
    bool is_terrain = false;
    bool terrain_steep = false;
    float slope_deg = 0.0f;
    std::string brush_id;
    std::string face_tag;
    std::string material;
};

struct WeTerrainDerived {
    std::vector<float> normals;      /* (cx+1)*(cy+1)*3 */
    std::vector<float> splat_colors; /* (cx+1)*(cy+1)*3 */
    std::vector<float> cell_slopes;  /* cx*cy */
    std::vector<uint8_t> cell_steep; /* cx*cy (1 if > 46.0 deg) */
    int steep_count = 0;
    std::vector<WeTri> tris;
};

struct WeShadowSummary {
    int light_count = 0;
    int runtime_lights = 0;
    int shadow_casting_lights = 0;
    int shadow_slices_used = 0;
    int worst_frustum_slices = 0;
    bool exceeds_safe_160 = false;
    bool exceeds_default_256 = false;
    bool exceeds_gl_819 = false;
    bool exceeds_vk_1024 = false;
};

std::string we_world_rel_path(const std::string &room_name);
uint32_t we_parse_mask_str(const std::string &s, uint32_t def_mask);
std::string we_format_mask_str(uint32_t mask);
bool we_load_scene_doc(const char *mod_dir, const char *room_name, WeSceneDoc &out_doc, df_diag_list_t *diags);
bool we_save_scene_doc(const char *mod_dir, const WeSceneDoc &doc, bool record_undo, const char *actor, df_diag_list_t *diags);
WeShadowSummary we_compute_shadow_summary(const WeSceneDoc &doc);
wbwd::JsonVal we_shadow_summary_to_json(const WeShadowSummary &ss);

void we_init_terrain_arrays(WeTerrain &t);
void we_seed_outdoor_canyon_terrain(WeTerrain &t);
void we_eval_terrain_derived(const WeTerrain &t, WeTerrainDerived &out_der);

} /* namespace df_we */

namespace df_we {

namespace {

std::string lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

char *dup_cstr(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1u));
    if (p) std::memcpy(p, s.c_str(), s.size() + 1u);
    return p;
}

wbwd::JsonVal make_f2(const float v[2])
{
    wbwd::JsonVal a = wbwd::JsonVal::make_arr();
    a.push(wbwd::JsonVal::make_num(v[0]));
    a.push(wbwd::JsonVal::make_num(v[1]));
    return a;
}

wbwd::JsonVal make_f3(const float v[3])
{
    wbwd::JsonVal a = wbwd::JsonVal::make_arr();
    a.push(wbwd::JsonVal::make_num(v[0]));
    a.push(wbwd::JsonVal::make_num(v[1]));
    a.push(wbwd::JsonVal::make_num(v[2]));
    return a;
}

void read_f2(const wbwd::JsonVal *a, float dst[2])
{
    if (!a || !a->is_arr() || a->arr.size() < 2u) return;
    if (a->arr[0].is_num()) dst[0] = static_cast<float>(a->arr[0].num);
    if (a->arr[1].is_num()) dst[1] = static_cast<float>(a->arr[1].num);
}

void read_f3(const wbwd::JsonVal *a, float dst[3])
{
    if (!a || !a->is_arr() || a->arr.size() < 3u) return;
    for (int k = 0; k < 3; ++k) {
        if (a->arr[k].is_num()) dst[k] = static_cast<float>(a->arr[k].num);
    }
}

float snap_to_grid(float val, float grid)
{
    float g = std::clamp(grid, 8.0f, 128.0f);
    return std::floor(val / g + 0.5f) * g;
}

int normalize_cardinal_yaw(int yaw)
{
    int m = ((yaw % 360) + 360) % 360;
    int card = ((m + 45) / 90) % 4;
    return card * 90;
}

void ensure_parent_dirs_win(const std::string &full_path)
{
    std::string tmp = full_path;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '/' || tmp[i] == '\\') {
            char save = tmp[i];
            tmp[i] = '\0';
            if (tmp.size() > 3u && std::strlen(tmp.c_str()) > 3u) {
                CreateDirectoryA(tmp.c_str(), NULL);
            }
            tmp[i] = save;
        }
    }
}

bool write_raw_file_win(const std::string &full_path, const uint8_t *bytes, size_t len)
{
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    ensure_parent_dirs_win(win);
    FILE *fp = std::fopen(win.c_str(), "wb");
    if (!fp) return false;
    bool ok = (len == 0u) || (std::fwrite(bytes, 1u, len, fp) == len);
    std::fclose(fp);
    return ok;
}

std::string sculpt_base_rel_path(const std::string &room_name)
{
    return ".studio/local/sculpt_base_" + wbwd::wbwd_sanitize_stem(room_name) + ".json";
}

void sanitize_brush_invariants(WeBrush &b)
{
    std::string sh = lower_ascii(b.shape);
    if (sh == "subtract_carver" || sh == "carver") sh = "subtract";
    if (sh == "doorway" || sh == "portal") sh = "doorway_512x256";
    if (sh != "box" && sh != "hollow_room" && sh != "stairs" && sh != "ramp" &&
        sh != "arch" && sh != "cylinder" && sh != "subtract" && sh != "doorway_512x256") {
        sh = "box";
    }
    b.shape = sh;
    b.yaw_deg = normalize_cardinal_yaw(b.yaw_deg);
    b.sides = std::clamp(b.sides, 6, 24);

    for (int k = 0; k < 3; ++k) {
        if (b.mins[k] > b.maxs[k]) std::swap(b.mins[k], b.maxs[k]);
        if (b.maxs[k] - b.mins[k] < 8.0f) {
            b.maxs[k] = b.mins[k] + 8.0f;
        }
    }

    if (b.shape == "doorway_512x256") {
        /* Ensure doorway_512x256 spans 512u wide x 256u tall along its cardinal wall plane */
        int axis = (b.yaw_deg == 0 || b.yaw_deg == 180) ? 0 : 1;
        int side = 1 - axis;
        float cx = 0.5f * (b.mins[axis] + b.maxs[axis]);
        float cy = 0.5f * (b.mins[side] + b.maxs[side]);
        float z0 = b.mins[2];
        float span_side = b.maxs[side] - b.mins[side];
        float span_z = b.maxs[2] - b.mins[2];
        if (span_side < 64.0f || std::fabs(span_side - 256.0f) < 1.0f) span_side = DF_DOOM_DOORWAY_WIDTH;
        if (span_z < 64.0f || std::fabs(span_z - 128.0f) < 1.0f) span_z = DF_DOOM_DOORWAY_HEIGHT;
        float thick = std::max(64.0f, b.maxs[axis] - b.mins[axis]);
        b.mins[axis] = cx - 0.5f * thick;
        b.maxs[axis] = cx + 0.5f * thick;
        b.mins[side] = cy - 0.5f * span_side;
        b.maxs[side] = cy + 0.5f * span_side;
        b.mins[2] = z0;
        b.maxs[2] = z0 + span_z;
    }

    if (b.shape == "hollow_room" || b.shape == "arch") {
        b.wall_thickness = std::max(8.0f, b.wall_thickness);
        float max_t = 0.35f * std::min({ b.maxs[0] - b.mins[0], b.maxs[1] - b.mins[1], b.maxs[2] - b.mins[2] });
        if (max_t >= 8.0f && b.wall_thickness > max_t) b.wall_thickness = max_t;
    }

    if (b.shape == "stairs") {
        float dz = std::max(8.0f, b.maxs[2] - b.mins[2]);
        int min_steps = std::max(1, static_cast<int>(std::ceil(dz / DF_DOOM_PLAYER_MAX_STEP - 1e-4f)));
        if (b.step_count < min_steps) b.step_count = min_steps;
        if (b.step_count > 128) b.step_count = 128;
    }

    if (std::fabs(b.uv_scale[0]) < 1e-4f) b.uv_scale[0] = 1.0f;
    if (std::fabs(b.uv_scale[1]) < 1e-4f) b.uv_scale[1] = 1.0f;
    if (b.material.empty()) b.material = "foundry_wall_panel";
    b.mask &= ~DF_BCM_FORBIDDEN_MASK;
}

void sanitize_volume_invariants(WeVolume &v)
{
    std::string k = lower_ascii(v.kind);
    if (k == "player_slayer_83u" || k == "monster48" || k == "monster96" ||
        k == "monster128" || k == "doorway_512x256") {
        v.preset = k;
        k = "scale_ref";
    }
    v.kind = k;

    for (int a = 0; a < 3; ++a) {
        if (v.mins[a] > v.maxs[a]) std::swap(v.mins[a], v.maxs[a]);
        if (v.maxs[a] - v.mins[a] < 8.0f) v.maxs[a] = v.mins[a] + 8.0f;
    }

    if (k == "collision_solid") {
        v.mask = 0x19u;
    } else if (k == "collision_player_clip") {
        v.mask = 0x18u;
    } else if (k == "collision_shoot_through") {
        v.mask = 0x18u;
        if (v.material.empty()) v.material = "iron_bar_grate";
    } else if (k == "collision_bullet_only") {
        v.mask = 0x01u;
    } else if (k == "traversal_flight") {
        v.mask = DF_BCM_CONTENTS_TRIGGER;
    } else if (k == "nav_exclude") {
        v.mask = DF_BCM_CONTENTS_MONSTERCLIP;
    } else if (k == "scale_ref") {
        std::string pr = lower_ascii(v.preset.empty() ? "player_slayer_83u" : v.preset);
        v.preset = pr;
        float hw = 28.0f, hd = 28.0f, h = 92.0f;
        if (pr == "monster48") { hw = 24.0f; hd = 24.0f; h = 80.0f; }
        else if (pr == "monster96") { hw = 48.0f; hd = 48.0f; h = 112.0f; }
        else if (pr == "monster128") { hw = 64.0f; hd = 64.0f; h = 144.0f; }
        else if (pr == "doorway_512x256") {
            v.yaw_deg = normalize_cardinal_yaw(v.yaw_deg);
            if (v.yaw_deg == 0 || v.yaw_deg == 180) { hw = 16.0f; hd = 256.0f; }
            else { hw = 256.0f; hd = 16.0f; }
            h = 256.0f;
        } else {
            v.preset = "player_slayer_83u";
            hw = 28.0f; hd = 28.0f; h = DF_DOOM_PLAYER_HEIGHT;
        }
        v.mins[0] = v.pos[0] - hw; v.maxs[0] = v.pos[0] + hw;
        v.mins[1] = v.pos[1] - hd; v.maxs[1] = v.pos[1] + hd;
        v.mins[2] = v.pos[2];      v.maxs[2] = v.pos[2] + h;
        v.mask = 0u;
    }
    v.mask &= ~DF_BCM_FORBIDDEN_MASK;
    if (v.radius < 16.0f) v.radius = 256.0f;
}

int parse_mobility_val(const wbwd::JsonVal &it, int def_mob)
{
    const wbwd::JsonVal *mv = it.get("mobility");
    if (!mv) return def_mob;
    if (mv->is_num()) return std::clamp(static_cast<int>(std::llround(mv->num)), 0, 3);
    if (mv->is_str()) {
        std::string s = lower_ascii(mv->str);
        if (s == "static") return DF_LIGHT_MOB_STATIC;
        if (s == "stationary_unshadowed") return DF_LIGHT_MOB_STATIONARY_UNSHADOWED;
        if (s == "stationary_shadowed") return DF_LIGHT_MOB_STATIONARY_SHADOWED;
        if (s == "dynamic") return DF_LIGHT_MOB_DYNAMIC;
    }
    return def_mob;
}

const char *mobility_to_str(int mob)
{
    switch (mob) {
        case DF_LIGHT_MOB_STATIC: return "static";
        case DF_LIGHT_MOB_STATIONARY_UNSHADOWED: return "stationary_unshadowed";
        case DF_LIGHT_MOB_DYNAMIC: return "dynamic";
        default: return "stationary_shadowed";
    }
}

wbwd::JsonVal brush_to_json(const WeBrush &b)
{
    wbwd::JsonVal j = wbwd::JsonVal::make_obj();
    j.set("id", wbwd::JsonVal::make_str(b.id));
    j.set("name", wbwd::JsonVal::make_str(b.name));
    j.set("shape", wbwd::JsonVal::make_str(b.shape));
    j.set("mins", make_f3(b.mins));
    j.set("maxs", make_f3(b.maxs));
    j.set("material", wbwd::JsonVal::make_str(b.material));
    j.set("uv_scale", make_f2(b.uv_scale));
    j.set("uv_offset", make_f2(b.uv_offset));
    j.set("uv_rot_deg", wbwd::JsonVal::make_num(b.uv_rot_deg));
    j.set("mask", wbwd::JsonVal::make_str(we_format_mask_str(b.mask)));
    j.set("yaw_deg", wbwd::JsonVal::make_num(b.yaw_deg));
    if (b.shape == "hollow_room" || b.shape == "arch") {
        j.set("wall_thickness", wbwd::JsonVal::make_num(b.wall_thickness));
    }
    if (b.shape == "stairs") {
        float dz = b.maxs[2] - b.mins[2];
        float sh = (b.step_count > 0) ? (dz / static_cast<float>(b.step_count)) : dz;
        j.set("step_count", wbwd::JsonVal::make_num(b.step_count));
        j.set("step_height", wbwd::JsonVal::make_num(sh));
        j.set("auto_player_clip_ramp", wbwd::JsonVal::make_bool(b.auto_player_clip_ramp));
    }
    if (b.shape == "cylinder" || b.shape == "arch") {
        j.set("sides", wbwd::JsonVal::make_num(b.sides));
    }
    if (!b.face_overrides.empty()) {
        wbwd::JsonVal fo = wbwd::JsonVal::make_obj();
        for (const auto &ov : b.face_overrides) {
            wbwd::JsonVal fj = wbwd::JsonVal::make_obj();
            if (!ov.material.empty()) fj.set("material", wbwd::JsonVal::make_str(ov.material));
            fj.set("uv_scale", make_f2(ov.uv_scale));
            fj.set("uv_offset", make_f2(ov.uv_offset));
            if (std::fabs(ov.uv_rot_deg) > 1e-4f) fj.set("uv_rot_deg", wbwd::JsonVal::make_num(ov.uv_rot_deg));
            fo.set(ov.face, std::move(fj));
        }
        j.set("faces", std::move(fo));
    }
    j.set("visible", wbwd::JsonVal::make_bool(b.visible));
    j.set("locked", wbwd::JsonVal::make_bool(b.locked));
    return j;
}

WeBrush brush_from_json(const wbwd::JsonVal &j, int fallback_idx)
{
    WeBrush b;
    b.id = j.str_or("id");
    if (b.id.empty()) b.id = "b" + std::to_string(fallback_idx);
    b.name = j.str_or("name", b.id.c_str());
    b.shape = j.str_or("shape", "box");
    read_f3(j.get("mins"), b.mins);
    read_f3(j.get("maxs"), b.maxs);
    if (const wbwd::JsonVal *ctr = j.get("center"); ctr && ctr->is_arr() && !j.get("mins")) {
        float c[3] = { 0.0f, 0.0f, 0.0f };
        read_f3(ctr, c);
        b.mins[0] = c[0] - 64.0f; b.maxs[0] = c[0] + 64.0f;
        b.mins[1] = c[1] - 64.0f; b.maxs[1] = c[1] + 64.0f;
        b.mins[2] = c[2];         b.maxs[2] = c[2] + 128.0f;
    }
    b.material = j.str_or("material", "foundry_wall_panel");
    read_f2(j.get("uv_scale"), b.uv_scale);
    read_f2(j.get("uv_offset"), b.uv_offset);
    b.uv_rot_deg = static_cast<float>(j.num_or("uv_rot_deg", 0.0));
    b.wall_thickness = static_cast<float>(j.num_or("wall_thickness", 32.0));
    b.step_count = j.int_or("step_count", 8);
    b.auto_player_clip_ramp = j.bool_or("auto_player_clip_ramp", true);
    b.yaw_deg = j.int_or("yaw_deg", 0);
    b.sides = j.int_or("sides", 8);
    if (const wbwd::JsonVal *mv = j.get("mask")) {
        if (mv->is_str()) b.mask = we_parse_mask_str(mv->str, 0x19u);
        else if (mv->is_num()) b.mask = static_cast<uint32_t>(mv->num);
    }
    b.visible = j.bool_or("visible", true);
    b.locked = j.bool_or("locked", false);

    auto parse_face_map = [&](const wbwd::JsonVal *fm) {
        if (!fm || !fm->is_obj()) return;
        for (const auto &kv : fm->obj) {
            WeFaceOverride ov;
            ov.face = lower_ascii(kv.first);
            if (kv.second.is_str()) {
                ov.material = kv.second.str;
                ov.uv_scale[0] = b.uv_scale[0]; ov.uv_scale[1] = b.uv_scale[1];
                ov.uv_offset[0] = b.uv_offset[0]; ov.uv_offset[1] = b.uv_offset[1];
            } else if (kv.second.is_obj()) {
                ov.material = kv.second.str_or("material");
                ov.uv_scale[0] = b.uv_scale[0]; ov.uv_scale[1] = b.uv_scale[1];
                ov.uv_offset[0] = b.uv_offset[0]; ov.uv_offset[1] = b.uv_offset[1];
                read_f2(kv.second.get("uv_scale"), ov.uv_scale);
                read_f2(kv.second.get("uv_offset"), ov.uv_offset);
                ov.uv_rot_deg = static_cast<float>(kv.second.num_or("uv_rot_deg", 0.0));
            }
            b.face_overrides.push_back(std::move(ov));
        }
    };
    parse_face_map(j.get("faces"));
    parse_face_map(j.get("face_materials"));

    sanitize_brush_invariants(b);
    return b;
}

wbwd::JsonVal terrain_to_json(const WeTerrain &t)
{
    wbwd::JsonVal j = wbwd::JsonVal::make_obj();
    j.set("id", wbwd::JsonVal::make_str(t.id));
    j.set("name", wbwd::JsonVal::make_str(t.name));
    j.set("origin", make_f3(t.origin));
    j.set("size", make_f2(t.size));
    j.set("cells_x", wbwd::JsonVal::make_num(t.cells_x));
    j.set("cells_y", wbwd::JsonVal::make_num(t.cells_y));

    wbwd::JsonVal mats = wbwd::JsonVal::make_arr();
    for (int i = 0; i < 4; ++i) mats.push(wbwd::JsonVal::make_str(t.layer_materials[i]));
    j.set("layer_materials", std::move(mats));

    wbwd::JsonVal h = wbwd::JsonVal::make_arr();
    h.arr.reserve(t.heights.size());
    for (float z : t.heights) h.push(wbwd::JsonVal::make_num(std::round(static_cast<double>(z) * 100.0) / 100.0));
    j.set("heights", std::move(h));

    wbwd::JsonVal sp = wbwd::JsonVal::make_arr();
    sp.arr.reserve(t.splats.size());
    for (float w : t.splats) sp.push(wbwd::JsonVal::make_num(std::round(static_cast<double>(w) * 1000.0) / 1000.0));
    j.set("splats", std::move(sp));

    j.set("visible", wbwd::JsonVal::make_bool(t.visible));
    j.set("locked", wbwd::JsonVal::make_bool(t.locked));
    return j;
}

WeTerrain terrain_from_json(const wbwd::JsonVal &j, int fallback_idx)
{
    WeTerrain t;
    t.id = j.str_or("id");
    if (t.id.empty()) t.id = "t" + std::to_string(fallback_idx);
    t.name = j.str_or("name", t.id.c_str());
    read_f3(j.get("origin"), t.origin);
    read_f2(j.get("size"), t.size);
    t.size[0] = std::clamp(t.size[0], 128.0f, 16384.0f);
    t.size[1] = std::clamp(t.size[1], 128.0f, 16384.0f);
    t.cells_x = std::clamp(j.int_or("cells_x", 32), 4, 64);
    t.cells_y = std::clamp(j.int_or("cells_y", 32), 4, 64);

    if (const wbwd::JsonVal *lm = j.get("layer_materials"); lm && lm->is_arr()) {
        for (size_t i = 0; i < std::min<size_t>(4u, lm->arr.size()); ++i) {
            if (lm->arr[i].is_str() && !lm->arr[i].str.empty()) t.layer_materials[i] = lm->arr[i].str;
        }
    }

    we_init_terrain_arrays(t);
    const size_t vcnt = static_cast<size_t>(t.cells_x + 1) * static_cast<size_t>(t.cells_y + 1);

    if (const wbwd::JsonVal *ha = j.get("heights"); ha && ha->is_arr() && ha->arr.size() == vcnt) {
        for (size_t i = 0; i < vcnt; ++i) t.heights[i] = static_cast<float>(ha->arr[i].num);
    }
    if (const wbwd::JsonVal *sa = j.get("splats"); sa && sa->is_arr() && sa->arr.size() == vcnt * 4u) {
        for (size_t i = 0; i < vcnt * 4u; ++i) t.splats[i] = static_cast<float>(sa->arr[i].num);
    }
    t.visible = j.bool_or("visible", true);
    t.locked = j.bool_or("locked", false);
    return t;
}

wbwd::JsonVal volume_to_json(const WeVolume &v)
{
    wbwd::JsonVal j = wbwd::JsonVal::make_obj();
    j.set("id", wbwd::JsonVal::make_str(v.id));
    j.set("name", wbwd::JsonVal::make_str(v.name));
    j.set("kind", wbwd::JsonVal::make_str(v.kind));

    if (v.kind == "traversal_climb" || v.kind == "traversal_jump" || v.kind == "traversal_drop") {
        j.set("start_xyz", make_f3(v.start_xyz));
        j.set("end_xyz", make_f3(v.end_xyz));
        j.set("bidirectional", wbwd::JsonVal::make_bool(v.bidirectional));
        j.set("max_hull_radius", wbwd::JsonVal::make_num(v.max_hull_radius));
        j.set("travel_time", wbwd::JsonVal::make_num(v.travel_time));
    } else if (v.kind == "light_point" || v.kind == "light_spot") {
        j.set("pos", make_f3(v.pos));
        if (v.kind == "light_spot") {
            j.set("dir", make_f3(v.dir));
            j.set("spot_outer_deg", wbwd::JsonVal::make_num(v.spot_outer_deg));
            j.set("spot_inner_deg", wbwd::JsonVal::make_num(v.spot_inner_deg));
        }
        j.set("color_rgb", make_f3(v.color_rgb));
        j.set("radius", wbwd::JsonVal::make_num(v.radius));
        j.set("mobility", wbwd::JsonVal::make_str(mobility_to_str(v.mobility)));
        j.set("cast_shadows", wbwd::JsonVal::make_bool(v.cast_shadows));
        j.set("flickering", wbwd::JsonVal::make_bool(v.flickering));
        int slices = (v.mobility != DF_LIGHT_MOB_STATIC && v.cast_shadows && v.mobility >= DF_LIGHT_MOB_STATIONARY_SHADOWED)
                   ? (v.kind == "light_point" ? 6 : 1) : 0;
        j.set("shadow_slices", wbwd::JsonVal::make_num(slices));
    } else if (v.kind == "scale_ref") {
        j.set("preset", wbwd::JsonVal::make_str(v.preset));
        j.set("pos", make_f3(v.pos));
        j.set("yaw_deg", wbwd::JsonVal::make_num(v.yaw_deg));
        j.set("mins", make_f3(v.mins));
        j.set("maxs", make_f3(v.maxs));
        if (v.preset == "player_slayer_83u") {
            j.set("eye_height", wbwd::JsonVal::make_num(DF_DOOM_PLAYER_EYE_HEIGHT));
            j.set("crouch_height", wbwd::JsonVal::make_num(DF_DOOM_PLAYER_CROUCH_HEIGHT));
            j.set("max_step", wbwd::JsonVal::make_num(DF_DOOM_PLAYER_MAX_STEP));
            j.set("jump_z", wbwd::JsonVal::make_num(DF_DOOM_PLAYER_JUMP_Z));
            j.set("double_jump_z", wbwd::JsonVal::make_num(DF_DOOM_PLAYER_DBL_JUMP_Z));
        }
    } else {
        j.set("mins", make_f3(v.mins));
        j.set("maxs", make_f3(v.maxs));
        j.set("mask", wbwd::JsonVal::make_str(we_format_mask_str(v.mask)));
        if (!v.material.empty()) j.set("material", wbwd::JsonVal::make_str(v.material));
        if (v.kind == "fog_bounds") {
            j.set("fog_color_rgb", make_f3(v.fog_color_rgb));
            j.set("fog_density", wbwd::JsonVal::make_num(v.fog_density));
            j.set("height_fog_density", wbwd::JsonVal::make_num(v.height_fog_density));
            j.set("height_fog_falloff", wbwd::JsonVal::make_num(v.height_fog_falloff));
            j.set("height_fog_base_z", wbwd::JsonVal::make_num(v.height_fog_base_z));
            j.set("inscatter_color_rgb", make_f3(v.inscatter_color_rgb));
        } else if (v.kind == "acoustic_zone") {
            j.set("environment_slot", wbwd::JsonVal::make_num(v.environment_slot));
            j.set("reverb_bus", wbwd::JsonVal::make_str(v.reverb_bus));
            j.set("gun_environment", wbwd::JsonVal::make_str(v.gun_environment));
        }
    }
    j.set("visible", wbwd::JsonVal::make_bool(v.visible));
    j.set("locked", wbwd::JsonVal::make_bool(v.locked));
    return j;
}

WeVolume volume_from_json(const wbwd::JsonVal &j, int fallback_idx)
{
    WeVolume v;
    v.id = j.str_or("id");
    if (v.id.empty()) v.id = "v" + std::to_string(fallback_idx);
    v.name = j.str_or("name", v.id.c_str());
    v.kind = j.str_or("kind", "collision_solid");
    v.preset = j.str_or("preset");
    read_f3(j.get("mins"), v.mins);
    read_f3(j.get("maxs"), v.maxs);
    read_f3(j.get("pos"), v.pos);
    read_f3(j.get("origin"), v.pos);
    read_f3(j.get("dir"), v.dir);
    read_f3(j.get("color_rgb"), v.color_rgb);
    read_f3(j.get("start_xyz"), v.start_xyz);
    read_f3(j.get("end_xyz"), v.end_xyz);
    v.material = j.str_or("material");
    v.bidirectional = j.bool_or("bidirectional", true);
    v.max_hull_radius = static_cast<float>(j.num_or("max_hull_radius", 64.0));
    v.travel_time = static_cast<uint16_t>(std::clamp(j.int_or("travel_time", 85), 5, 5000));
    read_f3(j.get("fog_color_rgb"), v.fog_color_rgb);
    v.fog_density = static_cast<float>(j.num_or("fog_density", v.fog_density));
    v.height_fog_density = static_cast<float>(j.num_or("height_fog_density", v.height_fog_density));
    v.height_fog_falloff = static_cast<float>(j.num_or("height_fog_falloff", v.height_fog_falloff));
    v.height_fog_base_z = static_cast<float>(j.num_or("height_fog_base_z", v.height_fog_base_z));
    read_f3(j.get("inscatter_color_rgb"), v.inscatter_color_rgb);
    v.environment_slot = static_cast<uint16_t>(std::clamp(j.int_or("environment_slot", 1), 1, 65535));
    v.reverb_bus = j.str_or("reverb_bus", v.reverb_bus.c_str());
    v.gun_environment = j.str_or("gun_environment", v.gun_environment.c_str());
    v.radius = static_cast<float>(j.num_or("radius", 640.0));
    v.spot_outer_deg = static_cast<float>(j.num_or("spot_outer_deg", 75.0));
    v.spot_inner_deg = static_cast<float>(j.num_or("spot_inner_deg", 45.0));
    v.mobility = parse_mobility_val(j, DF_LIGHT_MOB_STATIONARY_SHADOWED);
    v.cast_shadows = j.bool_or("cast_shadows", true);
    v.flickering = j.bool_or("flickering", false);
    v.yaw_deg = j.int_or("yaw_deg", 0);
    v.visible = j.bool_or("visible", true);
    v.locked = j.bool_or("locked", false);

    sanitize_volume_invariants(v);
    if (const wbwd::JsonVal *mv = j.get("mask")) {
        if (mv->is_str()) v.mask = we_parse_mask_str(mv->str, v.mask) & ~DF_BCM_FORBIDDEN_MASK;
        else if (mv->is_num()) v.mask = static_cast<uint32_t>(mv->num) & ~DF_BCM_FORBIDDEN_MASK;
    }
    return v;
}

wbwd::JsonVal scene_doc_to_json(const WeSceneDoc &doc)
{
    wbwd::JsonVal root = wbwd::JsonVal::make_obj();
    root.set("schema", wbwd::JsonVal::make_str("doomforge.world.v1"));
    root.set("room_name", wbwd::JsonVal::make_str(doc.room_name));
    root.set("display_name", wbwd::JsonVal::make_str(doc.display_name));
    root.set("template_id", wbwd::JsonVal::make_str(doc.template_id));
    root.set("theme", wbwd::JsonVal::make_str(doc.theme));
    root.set("grid_snap", wbwd::JsonVal::make_num(doc.grid_snap));
    root.set("open_roof_sky", wbwd::JsonVal::make_bool(doc.open_roof_sky));
    root.set("sky_material", wbwd::JsonVal::make_str(doc.sky_material));
    root.set("next_id", wbwd::JsonVal::make_num(doc.next_id));

    wbwd::JsonVal barr = wbwd::JsonVal::make_arr();
    for (const auto &b : doc.brushes) barr.push(brush_to_json(b));
    root.set("brushes", std::move(barr));

    wbwd::JsonVal tarr = wbwd::JsonVal::make_arr();
    for (const auto &t : doc.terrains) tarr.push(terrain_to_json(t));
    root.set("terrains", std::move(tarr));

    wbwd::JsonVal varr = wbwd::JsonVal::make_arr();
    for (const auto &v : doc.volumes) varr.push(volume_to_json(v));
    root.set("volumes", std::move(varr));

    root.set("shadow_budget", we_shadow_summary_to_json(we_compute_shadow_summary(doc)));
    return root;
}

void scene_doc_from_json(const wbwd::JsonVal &root, WeSceneDoc &doc)
{
    doc = WeSceneDoc{};
    doc.room_name = wbwd::wbwd_sanitize_stem(root.str_or("room_name", "arena_starter"));
    doc.display_name = root.str_or("display_name", doc.room_name.c_str());
    doc.template_id = root.str_or("template_id", "arena_starter");
    doc.theme = root.str_or("theme", "#str_snap_module_theme_industrial");
    doc.grid_snap = std::clamp(static_cast<float>(root.num_or("grid_snap", 16.0)), 8.0f, 128.0f);
    doc.open_roof_sky = root.bool_or("open_roof_sky", false);
    doc.sky_material = root.str_or("sky_material", "hell_canyon_sky");
    doc.next_id = std::max(1, root.int_or("next_id", 1));

    if (const wbwd::JsonVal *barr = root.get("brushes"); barr && barr->is_arr()) {
        for (size_t i = 0; i < barr->arr.size(); ++i) {
            if (barr->arr[i].is_obj()) doc.brushes.push_back(brush_from_json(barr->arr[i], static_cast<int>(i + 1u)));
        }
    }
    if (const wbwd::JsonVal *tarr = root.get("terrains"); tarr && tarr->is_arr()) {
        for (size_t i = 0; i < tarr->arr.size(); ++i) {
            if (tarr->arr[i].is_obj()) doc.terrains.push_back(terrain_from_json(tarr->arr[i], static_cast<int>(i + 1u)));
        }
    }
    if (const wbwd::JsonVal *varr = root.get("volumes"); varr && varr->is_arr()) {
        for (size_t i = 0; i < varr->arr.size(); ++i) {
            if (varr->arr[i].is_obj()) doc.volumes.push_back(volume_from_json(varr->arr[i], static_cast<int>(i + 1u)));
        }
    }
    int min_next = static_cast<int>(doc.brushes.size() + doc.terrains.size() + doc.volumes.size()) + 1;
    if (doc.next_id < min_next) doc.next_id = min_next;
}

void apply_box_vals(float mins[3], float maxs[3], float x0, float y0, float z0, float x1, float y1, float z1)
{
    mins[0] = x0; mins[1] = y0; mins[2] = z0;
    maxs[0] = x1; maxs[1] = y1; maxs[2] = z1;
}

void add_scale_mannequin(WeSceneDoc &doc, const char *id, const char *name, const char *preset,
                         float x, float y, float z, int yaw_deg = 0)
{
    WeVolume sr;
    sr.id = id;
    sr.name = name;
    sr.kind = "scale_ref";
    sr.preset = preset;
    sr.pos[0] = x; sr.pos[1] = y; sr.pos[2] = z;
    sr.yaw_deg = yaw_deg;
    sanitize_volume_invariants(sr);
    doc.volumes.push_back(std::move(sr));
}

void build_template_arena_starter(WeSceneDoc &doc)
{
    doc.display_name = "UAC Combat Arena Starter";
    doc.template_id = "arena_starter";
    doc.theme = "#str_snap_module_theme_industrial";
    doc.open_roof_sky = false;

    {
        WeBrush room;
        room.id = "b_arena_shell";
        room.name = "Main Arena Shell";
        room.shape = "hollow_room";
        apply_box_vals(room.mins, room.maxs, -1024.0f, -1024.0f, -32.0f, 1024.0f, 1024.0f, 512.0f);
        room.wall_thickness = 32.0f;
        room.material = "foundry_wall_panel";
        WeFaceOverride flr;
        flr.face = "+z";
        flr.material = "foundry_floor_plate";
        room.face_overrides.push_back(std::move(flr));
        sanitize_brush_invariants(room);
        doc.brushes.push_back(std::move(room));
    }
    {
        WeBrush dais;
        dais.id = "b_center_dais";
        dais.name = "Central Combat Dais";
        dais.shape = "box";
        apply_box_vals(dais.mins, dais.maxs, -256.0f, -256.0f, 0.0f, 256.0f, 256.0f, 96.0f);
        dais.material = "foundry_floor_plate";
        sanitize_brush_invariants(dais);
        doc.brushes.push_back(std::move(dais));
    }
    {
        WeBrush st_w;
        st_w.id = "b_stairs_west";
        st_w.name = "West Dais Stairs";
        st_w.shape = "stairs";
        apply_box_vals(st_w.mins, st_w.maxs, -512.0f, -160.0f, 0.0f, -256.0f, 160.0f, 96.0f);
        st_w.step_count = 6; /* 96 / 6 = 16.0u <= 18.0u */
        st_w.yaw_deg = 0;
        st_w.material = "foundry_concrete_step";
        sanitize_brush_invariants(st_w);
        doc.brushes.push_back(std::move(st_w));
    }
    {
        WeBrush st_e;
        st_e.id = "b_stairs_east";
        st_e.name = "East Dais Stairs";
        st_e.shape = "stairs";
        apply_box_vals(st_e.mins, st_e.maxs, 256.0f, -160.0f, 0.0f, 512.0f, 160.0f, 96.0f);
        st_e.step_count = 6;
        st_e.yaw_deg = 180;
        st_e.material = "foundry_concrete_step";
        sanitize_brush_invariants(st_e);
        doc.brushes.push_back(std::move(st_e));
    }
    {
        WeBrush arch;
        arch.id = "b_center_arch";
        arch.name = "Dais Overhead Arch";
        arch.shape = "arch";
        apply_box_vals(arch.mins, arch.maxs, -64.0f, -256.0f, 96.0f, 64.0f, 256.0f, 352.0f);
        arch.wall_thickness = 48.0f;
        arch.yaw_deg = 0;
        arch.sides = 8;
        arch.material = "foundry_trim_steel";
        sanitize_brush_invariants(arch);
        doc.brushes.push_back(std::move(arch));
    }
    {
        WeBrush pil_nw;
        pil_nw.id = "b_pillar_nw";
        pil_nw.name = "NW Cover Pillar";
        pil_nw.shape = "cylinder";
        apply_box_vals(pil_nw.mins, pil_nw.maxs, -704.0f, 512.0f, 0.0f, -576.0f, 640.0f, 480.0f);
        pil_nw.sides = 8;
        pil_nw.material = "foundry_trim_steel";
        sanitize_brush_invariants(pil_nw);
        doc.brushes.push_back(std::move(pil_nw));

        WeBrush pil_se = pil_nw;
        pil_se.id = "b_pillar_se";
        pil_se.name = "SE Cover Pillar";
        apply_box_vals(pil_se.mins, pil_se.maxs, 576.0f, -640.0f, 0.0f, 704.0f, -512.0f, 480.0f);
        doc.brushes.push_back(std::move(pil_se));
    }
    {
        WeBrush door_e;
        door_e.id = "b_door_east";
        door_e.name = "East SnapMap Doorway 512x256";
        door_e.shape = "doorway_512x256";
        door_e.yaw_deg = 0;
        apply_box_vals(door_e.mins, door_e.maxs, 976.0f, -256.0f, 0.0f, 1040.0f, 256.0f, 256.0f);
        door_e.material = "snap_portal";
        sanitize_brush_invariants(door_e);
        doc.brushes.push_back(std::move(door_e));

        WeBrush door_w = door_e;
        door_w.id = "b_door_west";
        door_w.name = "West SnapMap Doorway 512x256";
        door_w.yaw_deg = 180;
        apply_box_vals(door_w.mins, door_w.maxs, -1040.0f, -256.0f, 0.0f, -976.0f, 256.0f, 256.0f);
        sanitize_brush_invariants(door_w);
        doc.brushes.push_back(std::move(door_w));
    }

    {
        WeVolume fog;
        fog.id = "v_fog";
        fog.name = "Arena Playable & Fog Bounds";
        fog.kind = "fog_bounds";
        apply_box_vals(fog.mins, fog.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f);
        sanitize_volume_invariants(fog);
        doc.volumes.push_back(std::move(fog));

        WeVolume ac;
        ac.id = "v_acoustic_main";
        ac.name = "Main Hall Reverb";
        ac.kind = "acoustic_zone";
        apply_box_vals(ac.mins, ac.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f);
        ac.environment_slot = 1u;
        ac.reverb_bus = "reverb_industrial_hall";
        ac.gun_environment = "gun_indoor_large";
        sanitize_volume_invariants(ac);
        doc.volumes.push_back(std::move(ac));

        WeVolume lp0;
        lp0.id = "l_key_north";
        lp0.name = "North Key Point Light";
        lp0.kind = "light_point";
        lp0.pos[0] = 0.0f; lp0.pos[1] = 512.0f; lp0.pos[2] = 340.0f;
        lp0.radius = 768.0f;
        lp0.color_rgb[0] = 1.0f; lp0.color_rgb[1] = 0.88f; lp0.color_rgb[2] = 0.74f;
        lp0.cast_shadows = true;
        doc.volumes.push_back(std::move(lp0));

        WeVolume lp1;
        lp1.id = "l_key_south";
        lp1.name = "South Key Point Light";
        lp1.kind = "light_point";
        lp1.pos[0] = 0.0f; lp1.pos[1] = -512.0f; lp1.pos[2] = 340.0f;
        lp1.radius = 768.0f;
        lp1.color_rgb[0] = 0.76f; lp1.color_rgb[1] = 0.88f; lp1.color_rgb[2] = 1.0f;
        lp1.cast_shadows = true;
        doc.volumes.push_back(std::move(lp1));

        WeVolume sp0;
        sp0.id = "l_dais_spot";
        sp0.name = "Center Dais Spotlight";
        sp0.kind = "light_spot";
        sp0.pos[0] = 0.0f; sp0.pos[1] = 0.0f; sp0.pos[2] = 440.0f;
        sp0.dir[0] = 0.0f; sp0.dir[1] = 0.0f; sp0.dir[2] = -1.0f;
        sp0.radius = 640.0f;
        sp0.color_rgb[0] = 1.0f; sp0.color_rgb[1] = 0.65f; sp0.color_rgb[2] = 0.35f;
        sp0.cast_shadows = true;
        doc.volumes.push_back(std::move(sp0));
    }

    add_scale_mannequin(doc, "ref_slayer", "DOOM Slayer (83u Eye)", "player_slayer_83u", -640.0f, 0.0f, 0.0f, 0);
    add_scale_mannequin(doc, "ref_imp", "Imp Hull (monster48)", "monster48", 0.0f, 0.0f, 96.0f, 180);
}

void build_template_outdoor_canyon(WeSceneDoc &doc)
{
    doc.display_name = "Outdoor Hell Canyon";
    doc.template_id = "outdoor_canyon";
    doc.theme = "#str_snap_module_theme_hell";
    doc.open_roof_sky = true;
    doc.sky_material = "hell_canyon_sky";

    /* Perimeter cliff walls + East/West stone portal thresholds */
    const struct { const char *id; const char *nm; float b[6]; } walls[6] = {
        { "b_cliff_west",  "West Basalt Rim",   { -1024.0f, -1024.0f, -64.0f, -992.0f,  1024.0f, 512.0f } },
        { "b_cliff_east",  "East Basalt Rim",   {   992.0f, -1024.0f, -64.0f, 1024.0f,  1024.0f, 512.0f } },
        { "b_cliff_south", "South Basalt Rim",  {  -992.0f, -1024.0f, -64.0f,  992.0f,  -992.0f, 512.0f } },
        { "b_cliff_north", "North Basalt Rim",  {  -992.0f,   992.0f, -64.0f,  992.0f,  1024.0f, 512.0f } },
        { "b_pad_west",    "West Portal Pad",   {  -992.0f,  -256.0f, -32.0f, -736.0f,   256.0f,   0.0f } },
        { "b_pad_east",    "East Portal Pad",   {   736.0f,  -256.0f, -32.0f,  992.0f,   256.0f,   0.0f } }
    };
    for (const auto &w : walls) {
        WeBrush wb;
        wb.id = w.id;
        wb.name = w.nm;
        wb.shape = "box";
        apply_box_vals(wb.mins, wb.maxs, w.b[0], w.b[1], w.b[2], w.b[3], w.b[4], w.b[5]);
        wb.material = "hell_basalt_rock";
        sanitize_brush_invariants(wb);
        doc.brushes.push_back(std::move(wb));
    }

    {
        WeBrush arch;
        arch.id = "b_stone_arch";
        arch.name = "Hell Stone Arch Bridge";
        arch.shape = "arch";
        apply_box_vals(arch.mins, arch.maxs, -96.0f, -320.0f, 0.0f, 96.0f, 320.0f, 288.0f);
        arch.wall_thickness = 64.0f;
        arch.yaw_deg = 0;
        arch.sides = 8;
        arch.material = "hell_basalt_rock";
        sanitize_brush_invariants(arch);
        doc.brushes.push_back(std::move(arch));
    }
    {
        WeBrush door_e;
        door_e.id = "b_door_east";
        door_e.name = "East Canyon Portal 512x256";
        door_e.shape = "doorway_512x256";
        door_e.yaw_deg = 0;
        apply_box_vals(door_e.mins, door_e.maxs, 976.0f, -256.0f, 0.0f, 1040.0f, 256.0f, 256.0f);
        door_e.material = "snap_portal";
        sanitize_brush_invariants(door_e);
        doc.brushes.push_back(std::move(door_e));

        WeBrush door_w = door_e;
        door_w.id = "b_door_west";
        door_w.name = "West Canyon Portal 512x256";
        door_w.yaw_deg = 180;
        apply_box_vals(door_w.mins, door_w.maxs, -1040.0f, -256.0f, 0.0f, -976.0f, 256.0f, 256.0f);
        sanitize_brush_invariants(door_w);
        doc.brushes.push_back(std::move(door_w));
    }

    /* 32x32 Pre-sculpted Hell Canyon heightfield terrain patch */
    {
        WeTerrain ter;
        ter.id = "t_canyon";
        ter.name = "Canyon Floor Terrain (32x32)";
        ter.origin[0] = -992.0f; ter.origin[1] = -992.0f; ter.origin[2] = 0.0f;
        ter.size[0] = 1984.0f; ter.size[1] = 1984.0f;
        ter.cells_x = 32;
        ter.cells_y = 32;
        we_seed_outdoor_canyon_terrain(ter);
        doc.terrains.push_back(std::move(ter));
    }

    {
        WeVolume jmp;
        jmp.id = "v_jump_chasm";
        jmp.name = "Lava Trench Jump Link";
        jmp.kind = "traversal_jump";
        jmp.start_xyz[0] = -192.0f; jmp.start_xyz[1] = -448.0f; jmp.start_xyz[2] = 16.0f;
        jmp.end_xyz[0]   =  192.0f; jmp.end_xyz[1]   = -448.0f; jmp.end_xyz[2]   = 16.0f;
        jmp.bidirectional = true;
        jmp.max_hull_radius = 48.0f;
        doc.volumes.push_back(std::move(jmp));

        WeVolume flt;
        flt.id = "v_caco_flight";
        flt.name = "Cacodemon Airspace Volume";
        flt.kind = "traversal_flight";
        apply_box_vals(flt.mins, flt.maxs, -896.0f, -896.0f, 160.0f, 896.0f, 896.0f, 480.0f);
        sanitize_volume_invariants(flt);
        doc.volumes.push_back(std::move(flt));

        WeVolume nex;
        nex.id = "v_lava_exclude";
        nex.name = "Molten Lava Nav Exclude";
        nex.kind = "nav_exclude";
        apply_box_vals(nex.mins, nex.maxs, -96.0f, -640.0f, -64.0f, 96.0f, -320.0f, 48.0f);
        sanitize_volume_invariants(nex);
        doc.volumes.push_back(std::move(nex));

        WeVolume fog;
        fog.id = "v_fog_hell";
        fog.name = "Hell Canyon Volumetric Fog";
        fog.kind = "fog_bounds";
        apply_box_vals(fog.mins, fog.maxs, -1024.0f, -1024.0f, -64.0f, 1024.0f, 1024.0f, 512.0f);
        fog.fog_color_rgb[0] = 0.24f; fog.fog_color_rgb[1] = 0.11f; fog.fog_color_rgb[2] = 0.07f;
        fog.inscatter_color_rgb[0] = 0.96f; fog.inscatter_color_rgb[1] = 0.45f; fog.inscatter_color_rgb[2] = 0.18f;
        fog.height_fog_density = 0.0065f;
        sanitize_volume_invariants(fog);
        doc.volumes.push_back(std::move(fog));

        WeVolume ac;
        ac.id = "v_acoustic_canyon";
        ac.name = "Outdoor Canyon Acoustics";
        ac.kind = "acoustic_zone";
        apply_box_vals(ac.mins, ac.maxs, -1024.0f, -1024.0f, -64.0f, 1024.0f, 1024.0f, 512.0f);
        ac.environment_slot = 1u;
        ac.reverb_bus = "reverb_hell_canyon";
        ac.gun_environment = "gun_outdoor_open";
        sanitize_volume_invariants(ac);
        doc.volumes.push_back(std::move(ac));

        WeVolume lp;
        lp.id = "l_lava_glow";
        lp.name = "Lava Basin Point Light";
        lp.kind = "light_point";
        lp.pos[0] = 0.0f; lp.pos[1] = -480.0f; lp.pos[2] = 140.0f;
        lp.radius = 840.0f;
        lp.color_rgb[0] = 1.0f; lp.color_rgb[1] = 0.38f; lp.color_rgb[2] = 0.12f;
        lp.cast_shadows = true;
        doc.volumes.push_back(std::move(lp));
    }

    add_scale_mannequin(doc, "ref_slayer", "DOOM Slayer (83u Eye)", "player_slayer_83u", -832.0f, 0.0f, 0.0f, 0);
    add_scale_mannequin(doc, "ref_mancubus", "Mancubus Hull (monster96)", "monster96", 320.0f, 128.0f, 0.0f, 180);
}

void build_template_two_floor_facility(WeSceneDoc &doc)
{
    doc.display_name = "Two-Floor Foundry Facility";
    doc.template_id = "two_floor_facility";
    doc.theme = "#str_snap_module_theme_industrial";
    doc.open_roof_sky = false;

    {
        WeBrush shell;
        shell.id = "b_facility_shell";
        shell.name = "Two-Story Facility Shell";
        shell.shape = "hollow_room";
        apply_box_vals(shell.mins, shell.maxs, -1024.0f, -1024.0f, -32.0f, 1024.0f, 1024.0f, 640.0f);
        shell.wall_thickness = 32.0f;
        shell.material = "foundry_wall_panel";
        WeFaceOverride flr;
        flr.face = "+z";
        flr.material = "foundry_floor_plate";
        shell.face_overrides.push_back(std::move(flr));
        sanitize_brush_invariants(shell);
        doc.brushes.push_back(std::move(shell));
    }
    {
        WeBrush mezz;
        mezz.id = "b_mezzanine";
        mezz.name = "Second-Floor Mezzanine Slab";
        mezz.shape = "box";
        apply_box_vals(mezz.mins, mezz.maxs, -992.0f, -992.0f, 144.0f, -128.0f, 992.0f, 160.0f);
        mezz.material = "foundry_mezzanine_deck";
        sanitize_brush_invariants(mezz);
        doc.brushes.push_back(std::move(mezz));
    }
    {
        WeBrush sub;
        sub.id = "b_sub_hatch";
        sub.name = "Mezzanine Drop Hatch Subtract";
        sub.shape = "subtract";
        apply_box_vals(sub.mins, sub.maxs, -640.0f, -192.0f, 136.0f, -448.0f, 192.0f, 168.0f);
        sub.material = "subtract";
        sanitize_brush_invariants(sub);
        doc.brushes.push_back(std::move(sub));
    }
    {
        WeBrush st;
        st.id = "b_main_stairs";
        st.name = "Main Mezzanine Stairs";
        st.shape = "stairs";
        apply_box_vals(st.mins, st.maxs, -128.0f, -800.0f, 0.0f, 384.0f, -480.0f, 160.0f);
        st.step_count = 10; /* 160 / 10 = 16.0u <= 18.0u */
        st.yaw_deg = 180;
        st.material = "foundry_concrete_step";
        sanitize_brush_invariants(st);
        doc.brushes.push_back(std::move(st));
    }
    {
        WeBrush rmp;
        rmp.id = "b_cargo_ramp";
        rmp.name = "North Cargo Ramp";
        rmp.shape = "ramp";
        apply_box_vals(rmp.mins, rmp.maxs, -128.0f, 480.0f, 0.0f, 256.0f, 800.0f, 160.0f);
        rmp.yaw_deg = 180;
        rmp.material = "foundry_floor_plate";
        sanitize_brush_invariants(rmp);
        doc.brushes.push_back(std::move(rmp));
    }
    {
        WeBrush cat;
        cat.id = "b_sniper_catwalk";
        cat.name = "Elevated Sniper Catwalk";
        cat.shape = "box";
        apply_box_vals(cat.mins, cat.maxs, -992.0f, 448.0f, 240.0f, -576.0f, 992.0f, 256.0f);
        cat.material = "foundry_mezzanine_deck";
        sanitize_brush_invariants(cat);
        doc.brushes.push_back(std::move(cat));
    }
    {
        WeBrush door_e;
        door_e.id = "b_door_east";
        door_e.name = "East Ground Doorway 512x256";
        door_e.shape = "doorway_512x256";
        door_e.yaw_deg = 0;
        apply_box_vals(door_e.mins, door_e.maxs, 976.0f, -256.0f, 0.0f, 1040.0f, 256.0f, 256.0f);
        door_e.material = "snap_portal";
        sanitize_brush_invariants(door_e);
        doc.brushes.push_back(std::move(door_e));

        WeBrush door_s = door_e;
        door_s.id = "b_door_south";
        door_s.name = "South Ground Doorway 512x256";
        door_s.yaw_deg = 270;
        apply_box_vals(door_s.mins, door_s.maxs, 128.0f, -1040.0f, 0.0f, 640.0f, -976.0f, 256.0f);
        sanitize_brush_invariants(door_s);
        doc.brushes.push_back(std::move(door_s));
    }

    {
        WeVolume rail;
        rail.id = "v_mezz_railing";
        rail.name = "Mezzanine Shoot-Through Railing (0x18)";
        rail.kind = "collision_shoot_through";
        apply_box_vals(rail.mins, rail.maxs, -136.0f, -448.0f, 160.0f, -128.0f, 448.0f, 212.0f);
        rail.material = "iron_bar_railing";
        sanitize_volume_invariants(rail);
        doc.volumes.push_back(std::move(rail));

        WeVolume clm;
        clm.id = "v_climb_catwalk";
        clm.name = "Mezzanine to Catwalk Ledge Climb";
        clm.kind = "traversal_climb";
        clm.start_xyz[0] = -512.0f; clm.start_xyz[1] = 640.0f; clm.start_xyz[2] = 160.0f;
        clm.end_xyz[0]   = -640.0f; clm.end_xyz[1]   = 640.0f; clm.end_xyz[2]   = 256.0f;
        clm.bidirectional = true;
        clm.max_hull_radius = 64.0f;
        doc.volumes.push_back(std::move(clm));

        WeVolume ac1;
        ac1.id = "v_zone_lower";
        ac1.name = "Lower Foundry Acoustic Zone";
        ac1.kind = "acoustic_zone";
        apply_box_vals(ac1.mins, ac1.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 160.0f);
        ac1.environment_slot = 1u;
        ac1.reverb_bus = "reverb_foundry_hall";
        ac1.gun_environment = "gun_indoor_large";
        doc.volumes.push_back(std::move(ac1));

        WeVolume ac2;
        ac2.id = "v_zone_upper";
        ac2.name = "Upper Atrium Acoustic Zone";
        ac2.kind = "acoustic_zone";
        apply_box_vals(ac2.mins, ac2.maxs, -1024.0f, -1024.0f, 160.0f, 1024.0f, 1024.0f, 640.0f);
        ac2.environment_slot = 2u;
        ac2.reverb_bus = "reverb_foundry_catwalk";
        ac2.gun_environment = "gun_indoor_high";
        doc.volumes.push_back(std::move(ac2));

        WeVolume fog;
        fog.id = "v_fog_facility";
        fog.name = "Facility Playable & Fog Bounds";
        fog.kind = "fog_bounds";
        apply_box_vals(fog.mins, fog.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 640.0f);
        doc.volumes.push_back(std::move(fog));

        WeVolume lp0;
        lp0.id = "l_lower_hall";
        lp0.name = "Lower Hall Omni Light";
        lp0.kind = "light_point";
        lp0.pos[0] = 448.0f; lp0.pos[1] = 0.0f; lp0.pos[2] = 280.0f;
        lp0.radius = 768.0f;
        lp0.cast_shadows = true;
        doc.volumes.push_back(std::move(lp0));

        WeVolume lp1;
        lp1.id = "l_upper_mezz";
        lp1.name = "Mezzanine Omni Light";
        lp1.kind = "light_point";
        lp1.pos[0] = -512.0f; lp1.pos[1] = -256.0f; lp1.pos[2] = 420.0f;
        lp1.radius = 768.0f;
        lp1.color_rgb[0] = 0.80f; lp1.color_rgb[1] = 0.90f; lp1.color_rgb[2] = 1.0f;
        lp1.cast_shadows = true;
        doc.volumes.push_back(std::move(lp1));
    }

    add_scale_mannequin(doc, "ref_slayer", "DOOM Slayer (83u Eye)", "player_slayer_83u", 512.0f, 0.0f, 0.0f, 180);
    add_scale_mannequin(doc, "ref_imp", "Imp Hull (monster48)", "monster48", -320.0f, -320.0f, 160.0f, 0);
    add_scale_mannequin(doc, "ref_baron", "Baron Hull (monster128)", "monster128", 512.0f, 256.0f, 0.0f, 180);
}

void build_template_empty_grid(WeSceneDoc &doc)
{
    doc.display_name = "Empty Grid Blockout";
    doc.template_id = "empty_grid";
    doc.theme = "#str_snap_module_theme_industrial";
    doc.open_roof_sky = false;

    {
        WeBrush flr;
        flr.id = "b_grid_floor";
        flr.name = "Starter Grid Floor Slab";
        flr.shape = "box";
        apply_box_vals(flr.mins, flr.maxs, -1024.0f, -1024.0f, -32.0f, 1024.0f, 1024.0f, 0.0f);
        flr.material = "foundry_floor_plate";
        sanitize_brush_invariants(flr);
        doc.brushes.push_back(std::move(flr));
    }
    {
        WeVolume fog;
        fog.id = "v_fog_grid";
        fog.name = "Playable Bounds";
        fog.kind = "fog_bounds";
        apply_box_vals(fog.mins, fog.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f);
        doc.volumes.push_back(std::move(fog));

        WeVolume ac;
        ac.id = "v_zone_grid";
        ac.name = "Default Room Acoustics";
        ac.kind = "acoustic_zone";
        apply_box_vals(ac.mins, ac.maxs, -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f);
        doc.volumes.push_back(std::move(ac));

        WeVolume lp;
        lp.id = "l_work_light";
        lp.name = "Starter Work Light";
        lp.kind = "light_point";
        lp.pos[0] = 0.0f; lp.pos[1] = 0.0f; lp.pos[2] = 320.0f;
        lp.radius = 1024.0f;
        lp.cast_shadows = true;
        doc.volumes.push_back(std::move(lp));
    }

    add_scale_mannequin(doc, "ref_slayer", "DOOM Slayer (83u Eye)", "player_slayer_83u", 0.0f, 0.0f, 0.0f, 0);
    add_scale_mannequin(doc, "ref_door_east", "SnapMap Doorway Guide 512x256", "doorway_512x256", 1024.0f, 0.0f, 0.0f, 0);
}

bool apply_extrude_face_aabb(float mins[3], float maxs[3], const std::string &face_raw, float delta, float grid)
{
    std::string f = lower_ascii(face_raw);
    float g = std::clamp(grid, 8.0f, 128.0f);
    int axis = -1;
    bool pos_side = true;
    if (f == "+x" || f == "px" || f == "east")       { axis = 0; pos_side = true; }
    else if (f == "-x" || f == "nx" || f == "west")  { axis = 0; pos_side = false; }
    else if (f == "+y" || f == "py" || f == "north") { axis = 1; pos_side = true; }
    else if (f == "-y" || f == "ny" || f == "south") { axis = 1; pos_side = false; }
    else if (f == "+z" || f == "pz" || f == "top")   { axis = 2; pos_side = true; }
    else if (f == "-z" || f == "nz" || f == "bottom"){ axis = 2; pos_side = false; }
    if (axis < 0) return false;

    /* +delta pulls outward along the face's outward normal; -delta pushes inward (clamped >= 8u thick). */
    if (pos_side) {
        float target = snap_to_grid(maxs[axis] + delta, g);
        maxs[axis] = std::max(mins[axis] + 8.0f, target);
    } else {
        float target = snap_to_grid(mins[axis] - delta, g);
        mins[axis] = std::min(maxs[axis] - 8.0f, target);
    }
    return true;
}

} /* namespace */

/* ---------------- Cross-TU Public Helpers in namespace df_we ---------------- */

std::string we_world_rel_path(const std::string &room_name)
{
    return ".studio/worlds/" + wbwd::wbwd_sanitize_stem(room_name) + ".world.json";
}

uint32_t we_parse_mask_str(const std::string &s, uint32_t def_mask)
{
    if (s.empty()) return def_mask;
    std::string low = lower_ascii(s);
    if (low == "solid" || low == "collision_solid") return 0x19u;
    if (low == "shoot_through" || low == "player_clip" || low == "actorclip") return 0x18u;
    if (low == "bullet_only") return 0x01u;
    if (low == "monster_clip" || low == "nav_exclude") return 0x10u;
    if (low == "flight" || low == "trigger") return 0x4000u;
    if (low == "visual" || low == "none") return 0x00u;
    char *endp = nullptr;
    unsigned long v = std::strtoul(low.c_str(), &endp, 0);
    if (endp && endp != low.c_str()) return static_cast<uint32_t>(v) & ~DF_BCM_FORBIDDEN_MASK;
    return def_mask;
}

std::string we_format_mask_str(uint32_t mask)
{
    char buf[24];
    std::snprintf(buf, sizeof(buf), "0x%02X", static_cast<unsigned>(mask & ~DF_BCM_FORBIDDEN_MASK));
    return std::string(buf);
}

WeShadowSummary we_compute_shadow_summary(const WeSceneDoc &doc)
{
    WeShadowSummary ss;
    float bounds[6] = { -1024.0f, -1024.0f, 0.0f, 1024.0f, 1024.0f, 512.0f };
    for (const auto &v : doc.volumes) {
        if (v.kind == "fog_bounds") {
            bounds[0] = v.mins[0]; bounds[1] = v.mins[1]; bounds[2] = v.mins[2];
            bounds[3] = v.maxs[0]; bounds[4] = v.maxs[1]; bounds[5] = v.maxs[2];
            break;
        }
    }

    std::vector<df_authored_light_t> clights;
    for (const auto &v : doc.volumes) {
        if (v.kind != "light_point" && v.kind != "light_spot") continue;
        ss.light_count++;
        if (v.mobility != DF_LIGHT_MOB_STATIC) {
            ss.runtime_lights++;
            if (v.cast_shadows && v.mobility >= DF_LIGHT_MOB_STATIONARY_SHADOWED) {
                ss.shadow_casting_lights++;
                ss.shadow_slices_used += (v.kind == "light_point") ? 6 : 1;
            }
        }
        df_authored_light_t cl{};
        strncpy_s(cl.name, sizeof(cl.name), v.name.c_str(), _TRUNCATE);
        cl.shape = (v.kind == "light_point") ? DF_LIGHT_SHAPE_POINT : DF_LIGHT_SHAPE_SPOT;
        cl.mobility = static_cast<df_light_mobility_t>(v.mobility);
        std::memcpy(cl.pos, v.pos, sizeof(cl.pos));
        std::memcpy(cl.dir, v.dir, sizeof(cl.dir));
        std::memcpy(cl.color_rgb, v.color_rgb, sizeof(cl.color_rgb));
        cl.radius = v.radius;
        cl.spot_outer_deg = v.spot_outer_deg;
        cl.spot_inner_deg = v.spot_inner_deg;
        cl.cast_shadows = v.cast_shadows ? 1 : 0;
        clights.push_back(cl);
    }

    df_shadow_audit_report_t rep{};
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    if (!clights.empty() && df_audit_shadow_frustums(bounds, clights.data(), clights.size(), &rep, &ign) &&
        rep.total_authored_lights > 0u) {
        ss.worst_frustum_slices = static_cast<int>(rep.worst_frustum_slices);
    } else {
        ss.worst_frustum_slices = ss.shadow_slices_used;
    }
    df_diag_list_free(&ign);

    ss.exceeds_safe_160 = (ss.worst_frustum_slices > 160);
    ss.exceeds_default_256 = (ss.shadow_slices_used > 256);
    ss.exceeds_gl_819 = (ss.shadow_slices_used > 819);
    ss.exceeds_vk_1024 = (ss.shadow_slices_used > 1024);
    return ss;
}

wbwd::JsonVal we_shadow_summary_to_json(const WeShadowSummary &ss)
{
    wbwd::JsonVal j = wbwd::JsonVal::make_obj();
    j.set("light_count", wbwd::JsonVal::make_num(ss.light_count));
    j.set("runtime_lights", wbwd::JsonVal::make_num(ss.runtime_lights));
    j.set("shadow_casting_lights", wbwd::JsonVal::make_num(ss.shadow_casting_lights));
    j.set("shadow_slices_used", wbwd::JsonVal::make_num(ss.shadow_slices_used));
    j.set("worst_frustum_slices", wbwd::JsonVal::make_num(ss.worst_frustum_slices));
    j.set("cap_safe_160", wbwd::JsonVal::make_num(160));
    j.set("cap_default_256", wbwd::JsonVal::make_num(256));
    j.set("cap_gl_819", wbwd::JsonVal::make_num(819));
    j.set("cap_vk_1024", wbwd::JsonVal::make_num(1024));
    j.set("exceeds_safe_160", wbwd::JsonVal::make_bool(ss.exceeds_safe_160));
    j.set("exceeds_default_256", wbwd::JsonVal::make_bool(ss.exceeds_default_256));
    j.set("exceeds_gl_819", wbwd::JsonVal::make_bool(ss.exceeds_gl_819));
    j.set("exceeds_vk_1024", wbwd::JsonVal::make_bool(ss.exceeds_vk_1024));
    return j;
}

namespace {

struct CachedSceneSlot {
    std::string full_path;
    uint64_t mtime_ticks = 0;
    uint64_t file_size = 0;
    WeSceneDoc doc;
    bool valid = false;
};

CachedSceneSlot &scene_cache_slot()
{
    static CachedSceneSlot s_slot;
    return s_slot;
}

bool query_file_stamp_win(const std::string &full_path, uint64_t &out_mtime, uint64_t &out_size)
{
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(win.c_str(), GetFileExInfoStandard, &fad)) return false;
    if (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) return false;
    out_mtime = (static_cast<uint64_t>(fad.ftLastWriteTime.dwHighDateTime) << 32) | fad.ftLastWriteTime.dwLowDateTime;
    out_size = (static_cast<uint64_t>(fad.nFileSizeHigh) << 32) | fad.nFileSizeLow;
    return true;
}

} /* namespace */

bool we_load_scene_doc(const char *mod_dir, const char *room_name, WeSceneDoc &out_doc, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || !room_name || !room_name[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_LOAD_BAD_ARGS", "", 0,
                    "WorldEdit requires non-empty mod_dir and room_name.");
        return false;
    }
    std::string rel = we_world_rel_path(room_name);
    std::string full = wbwd::wbwd_join_path(mod_dir, rel);

    uint64_t mtime = 0, fsize = 0;
    if (query_file_stamp_win(full, mtime, fsize)) {
        CachedSceneSlot &cs = scene_cache_slot();
        if (cs.valid && cs.mtime_ticks == mtime && cs.file_size == fsize &&
            _stricmp(cs.full_path.c_str(), full.c_str()) == 0) {
            out_doc = cs.doc;
            return true;
        }
    }

    std::string txt;
    if (!wbwd::wbwd_read_text(full, txt)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_WORLD_NOT_FOUND", rel.c_str(), 0,
                    "World scene sidecar .studio/worlds/<room>.world.json does not exist.");
        return false;
    }
    wbwd::JsonVal root;
    if (!wbwd::json_parse(txt.c_str(), root) || !root.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_WORLD_BAD_JSON", rel.c_str(), 1,
                    "Malformed JSON in .studio/worlds/<room>.world.json.");
        return false;
    }
    scene_doc_from_json(root, out_doc);

    if (query_file_stamp_win(full, mtime, fsize)) {
        CachedSceneSlot &cs = scene_cache_slot();
        cs.full_path = full;
        cs.mtime_ticks = mtime;
        cs.file_size = fsize;
        cs.doc = out_doc;
        cs.valid = true;
    }
    return true;
}

bool we_save_scene_doc(const char *mod_dir, const WeSceneDoc &doc, bool record_undo, const char *actor, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) return false;
    std::string rel = we_world_rel_path(doc.room_name);
    std::string full = wbwd::wbwd_join_path(mod_dir, rel);
    std::string base_rel = sculpt_base_rel_path(doc.room_name);
    std::string base_full = wbwd::wbwd_join_path(mod_dir, base_rel);

    wbwd::JsonVal root = scene_doc_to_json(doc);
    std::string serialized = wbwd::json_stringify(root, true);
    const auto *bytes = reinterpret_cast<const uint8_t *>(serialized.data());
    const size_t len = serialized.size();

    bool ok = false;
    if (!record_undo) {
        /* Snapshot pre-drag state once so subsequent record_undo=1 commits a single atomic Ctrl+Z transaction! */
        if (!wbwd::wbwd_file_exists(base_full) && wbwd::wbwd_file_exists(full)) {
            std::vector<uint8_t> pre;
            if (wbwd::wbwd_read_file(full, pre)) {
                write_raw_file_win(base_full, pre.data(), pre.size());
            }
        }
        ok = write_raw_file_win(full, bytes, len);
    } else {
        if (wbwd::wbwd_file_exists(base_full)) {
            std::vector<uint8_t> pre;
            if (wbwd::wbwd_read_file(base_full, pre)) {
                write_raw_file_win(full, pre.data(), pre.size());
            }
            DeleteFileA(base_full.c_str());
        }
        ok = df_coedit_write_transactional(nullptr, mod_dir, rel.c_str(), bytes, len,
                                           (actor && actor[0]) ? actor : "worldedit", diags) != 0;
    }

    if (ok) {
        uint64_t mtime = 0, fsize = 0;
        if (query_file_stamp_win(full, mtime, fsize)) {
            CachedSceneSlot &cs = scene_cache_slot();
            cs.full_path = full;
            cs.mtime_ticks = mtime;
            cs.file_size = fsize;
            cs.doc = doc;
            cs.valid = true;
        }
    }
    return ok;
}

} /* namespace df_we */

/* ---------------- Public C API: df_worldedit_init & df_worldedit_mutate_json ---------------- */

extern "C" int df_worldedit_init(df_core_ctx_t *core_opt,
                                 const char *mod_dir,
                                 const char *room_name,
                                 const char *template_id,
                                 char *out_world_json_path,
                                 size_t out_cap,
                                 df_diag_list_t *diags)
{
    (void)core_opt;
    if (out_world_json_path && out_cap > 0u) out_world_json_path[0] = '\0';

    if (!mod_dir || !mod_dir[0] || !room_name || !room_name[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_INIT_INVALID_ARGS", "", 0,
                    "df_worldedit_init requires non-empty mod_dir and room_name.");
        return 0;
    }

    std::string salt;
    if (!wbwd::wbwd_ensure_mod_scaffold(mod_dir, salt, diags)) {
        return 0;
    }

    df_we::WeSceneDoc doc;
    doc.room_name = wbwd::wbwd_sanitize_stem(room_name);
    std::string tpl = (template_id && template_id[0]) ? df_we::lower_ascii(template_id) : std::string("arena_starter");

    if (tpl == "arena_starter") {
        df_we::build_template_arena_starter(doc);
    } else if (tpl == "outdoor_canyon") {
        df_we::build_template_outdoor_canyon(doc);
    } else if (tpl == "two_floor_facility") {
        df_we::build_template_two_floor_facility(doc);
    } else if (tpl == "empty_grid") {
        df_we::build_template_empty_grid(doc);
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WE_INIT_UNKNOWN_TEMPLATE", template_id, 0,
                    "Unknown world template (expected arena_starter, outdoor_canyon, two_floor_facility, or empty_grid).");
        return 0;
    }
    doc.next_id = static_cast<int>(doc.brushes.size() + doc.terrains.size() + doc.volumes.size()) + 1;

    /* Clean any stale interactive sculpt drag cache before recording clean init transaction */
    std::string base_full = wbwd::wbwd_join_path(mod_dir, df_we::sculpt_base_rel_path(doc.room_name));
    if (wbwd::wbwd_file_exists(base_full)) DeleteFileA(base_full.c_str());

    if (!df_we::we_save_scene_doc(mod_dir, doc, true, "worldedit-init", diags)) {
        return 0;
    }

    std::string full = wbwd::wbwd_join_path(mod_dir, df_we::we_world_rel_path(doc.room_name));
    if (out_world_json_path && out_cap > 0u) {
        strncpy_s(out_world_json_path, out_cap, full.c_str(), _TRUNCATE);
    }
    return 1;
}

extern "C" char *df_worldedit_mutate_json(df_core_ctx_t *core_opt,
                                          const char *mod_dir,
                                          const char *room_name,
                                          const char *op_json,
                                          df_diag_list_t *diags)
{
    (void)core_opt;
    auto make_err = [&](const char *code, const char *msg) -> char * {
        df_diag_add(diags, 0, DF_SEV_ERROR, code, room_name ? room_name : "", 0, msg);
        wbwd::JsonVal err = wbwd::JsonVal::make_obj();
        err.set("ok", wbwd::JsonVal::make_bool(false));
        err.set("error", wbwd::JsonVal::make_str(msg));
        return df_we::dup_cstr(wbwd::json_stringify(err, false));
    };

    df_we::WeSceneDoc doc;
    if (!df_we::we_load_scene_doc(mod_dir, room_name, doc, diags)) {
        return make_err("WE_MUTATE_LOAD_FAILED", "Failed to load .studio/worlds/<room>.world.json.");
    }

    wbwd::JsonVal op;
    if (!op_json || !op_json[0] || !wbwd::json_parse(op_json, op) || !op.is_obj()) {
        return make_err("WE_MUTATE_BAD_OP_JSON", "Malformed op_json passed to df_worldedit_mutate_json.");
    }

    std::string kind = df_we::lower_ascii(op.str_or("op"));
    std::string mutated_id;

    if (kind == "add_brush") {
        int idx = doc.next_id++;
        if (!op.get("id")) {
            wbwd::JsonVal patched = op;
            patched.set("id", wbwd::JsonVal::make_str("b" + std::to_string(idx)));
            df_we::WeBrush nb = df_we::brush_from_json(patched, idx);
            mutated_id = nb.id;
            doc.brushes.push_back(std::move(nb));
        } else {
            df_we::WeBrush nb = df_we::brush_from_json(op, idx);
            mutated_id = nb.id;
            doc.brushes.push_back(std::move(nb));
        }
    } else if (kind == "extrude_face") {
        std::string id = op.str_or("id");
        std::string face = op.str_or("face", "+z");
        float delta = static_cast<float>(op.num_or("delta", 0.0));
        float grid = static_cast<float>(op.num_or("grid", doc.grid_snap));
        bool found = false;

        for (auto &b : doc.brushes) {
            if (b.id == id) {
                if (b.locked) return make_err("WE_ITEM_LOCKED", "Cannot extrude a locked brush.");
                if (!df_we::apply_extrude_face_aabb(b.mins, b.maxs, face, delta, grid)) {
                    return make_err("WE_BAD_FACE", "extrude_face expects face in +x|-x|+y|-y|+z|-z.");
                }
                df_we::sanitize_brush_invariants(b);
                mutated_id = b.id;
                found = true;
                break;
            }
        }
        if (!found) {
            for (auto &v : doc.volumes) {
                if (v.id == id) {
                    if (v.locked) return make_err("WE_ITEM_LOCKED", "Cannot extrude a locked volume.");
                    if (!df_we::apply_extrude_face_aabb(v.mins, v.maxs, face, delta, grid)) {
                        return make_err("WE_BAD_FACE", "extrude_face expects face in +x|-x|+y|-y|+z|-z.");
                    }
                    df_we::sanitize_volume_invariants(v);
                    mutated_id = v.id;
                    found = true;
                    break;
                }
            }
        }
        if (!found) return make_err("WE_ITEM_NOT_FOUND", "Target item id for extrude_face was not found.");
    } else if (kind == "update_item") {
        std::string id = op.str_or("id");
        bool found = false;

        for (auto &b : doc.brushes) {
            if (b.id != id) continue;
            if (op.get("name")) b.name = op.str_or("name", b.name.c_str());
            if (op.get("shape")) b.shape = op.str_or("shape", b.shape.c_str());
            df_we::read_f3(op.get("mins"), b.mins);
            df_we::read_f3(op.get("maxs"), b.maxs);
            if (op.get("material")) b.material = op.str_or("material", b.material.c_str());
            df_we::read_f2(op.get("uv_scale"), b.uv_scale);
            df_we::read_f2(op.get("uv_offset"), b.uv_offset);
            if (op.get("uv_rot_deg")) b.uv_rot_deg = static_cast<float>(op.num_or("uv_rot_deg", b.uv_rot_deg));
            if (op.get("wall_thickness")) b.wall_thickness = static_cast<float>(op.num_or("wall_thickness", b.wall_thickness));
            if (op.get("step_count")) b.step_count = op.int_or("step_count", b.step_count);
            if (op.get("auto_player_clip_ramp")) b.auto_player_clip_ramp = op.bool_or("auto_player_clip_ramp", b.auto_player_clip_ramp);
            if (op.get("yaw_deg")) b.yaw_deg = op.int_or("yaw_deg", b.yaw_deg);
            if (op.get("sides")) b.sides = op.int_or("sides", b.sides);
            if (const wbwd::JsonVal *mv = op.get("mask")) {
                if (mv->is_str()) b.mask = df_we::we_parse_mask_str(mv->str, b.mask);
                else if (mv->is_num()) b.mask = static_cast<uint32_t>(mv->num);
            }
            if (op.get("visible")) b.visible = op.bool_or("visible", b.visible);
            if (op.get("locked")) b.locked = op.bool_or("locked", b.locked);
            if (const wbwd::JsonVal *fm = op.get("faces"); fm && fm->is_obj()) {
                b.face_overrides.clear();
                for (const auto &kv : fm->obj) {
                    df_we::WeFaceOverride ov;
                    ov.face = df_we::lower_ascii(kv.first);
                    if (kv.second.is_str()) ov.material = kv.second.str;
                    else if (kv.second.is_obj()) {
                        ov.material = kv.second.str_or("material");
                        df_we::read_f2(kv.second.get("uv_scale"), ov.uv_scale);
                        df_we::read_f2(kv.second.get("uv_offset"), ov.uv_offset);
                        ov.uv_rot_deg = static_cast<float>(kv.second.num_or("uv_rot_deg", 0.0));
                    }
                    b.face_overrides.push_back(std::move(ov));
                }
            }
            df_we::sanitize_brush_invariants(b);
            mutated_id = b.id;
            found = true;
            break;
        }
        if (!found) {
            for (auto &v : doc.volumes) {
                if (v.id != id) continue;
                if (op.get("name")) v.name = op.str_or("name", v.name.c_str());
                if (op.get("kind")) v.kind = op.str_or("kind", v.kind.c_str());
                if (op.get("preset")) v.preset = op.str_or("preset", v.preset.c_str());
                df_we::read_f3(op.get("mins"), v.mins);
                df_we::read_f3(op.get("maxs"), v.maxs);
                df_we::read_f3(op.get("pos"), v.pos);
                df_we::read_f3(op.get("origin"), v.pos);
                df_we::read_f3(op.get("dir"), v.dir);
                df_we::read_f3(op.get("color_rgb"), v.color_rgb);
                df_we::read_f3(op.get("start_xyz"), v.start_xyz);
                df_we::read_f3(op.get("end_xyz"), v.end_xyz);
                if (op.get("material")) v.material = op.str_or("material", v.material.c_str());
                if (op.get("bidirectional")) v.bidirectional = op.bool_or("bidirectional", v.bidirectional);
                if (op.get("max_hull_radius")) v.max_hull_radius = static_cast<float>(op.num_or("max_hull_radius", v.max_hull_radius));
                if (op.get("radius")) v.radius = static_cast<float>(op.num_or("radius", v.radius));
                if (op.get("spot_outer_deg")) v.spot_outer_deg = static_cast<float>(op.num_or("spot_outer_deg", v.spot_outer_deg));
                if (op.get("spot_inner_deg")) v.spot_inner_deg = static_cast<float>(op.num_or("spot_inner_deg", v.spot_inner_deg));
                if (op.get("mobility")) v.mobility = df_we::parse_mobility_val(op, v.mobility);
                if (op.get("cast_shadows")) v.cast_shadows = op.bool_or("cast_shadows", v.cast_shadows);
                if (op.get("flickering")) v.flickering = op.bool_or("flickering", v.flickering);
                if (op.get("yaw_deg")) v.yaw_deg = op.int_or("yaw_deg", v.yaw_deg);
                if (op.get("fog_density")) v.fog_density = static_cast<float>(op.num_or("fog_density", v.fog_density));
                if (op.get("height_fog_density")) v.height_fog_density = static_cast<float>(op.num_or("height_fog_density", v.height_fog_density));
                df_we::read_f3(op.get("fog_color_rgb"), v.fog_color_rgb);
                df_we::read_f3(op.get("inscatter_color_rgb"), v.inscatter_color_rgb);
                if (op.get("environment_slot")) v.environment_slot = static_cast<uint16_t>(std::clamp(op.int_or("environment_slot", v.environment_slot), 1, 65535));
                if (op.get("reverb_bus")) v.reverb_bus = op.str_or("reverb_bus", v.reverb_bus.c_str());
                if (op.get("gun_environment")) v.gun_environment = op.str_or("gun_environment", v.gun_environment.c_str());
                if (op.get("visible")) v.visible = op.bool_or("visible", v.visible);
                if (op.get("locked")) v.locked = op.bool_or("locked", v.locked);
                df_we::sanitize_volume_invariants(v);
                if (const wbwd::JsonVal *mv = op.get("mask")) {
                    if (mv->is_str()) v.mask = df_we::we_parse_mask_str(mv->str, v.mask);
                    else if (mv->is_num()) v.mask = static_cast<uint32_t>(mv->num) & ~DF_BCM_FORBIDDEN_MASK;
                }
                mutated_id = v.id;
                found = true;
                break;
            }
        }
        if (!found) {
            for (auto &t : doc.terrains) {
                if (t.id != id) continue;
                if (op.get("name")) t.name = op.str_or("name", t.name.c_str());
                df_we::read_f3(op.get("origin"), t.origin);
                df_we::read_f2(op.get("size"), t.size);
                if (op.get("visible")) t.visible = op.bool_or("visible", t.visible);
                if (op.get("locked")) t.locked = op.bool_or("locked", t.locked);
                mutated_id = t.id;
                found = true;
                break;
            }
        }
        if (!found) return make_err("WE_UPDATE_NOT_FOUND", "Target item id for update_item was not found.");
    } else if (kind == "delete_item") {
        std::string id = op.str_or("id");
        bool erased = false;
        for (size_t i = 0; i < doc.brushes.size(); ++i) {
            if (doc.brushes[i].id == id) {
                doc.brushes.erase(doc.brushes.begin() + static_cast<ptrdiff_t>(i));
                erased = true;
                break;
            }
        }
        if (!erased) {
            for (size_t i = 0; i < doc.volumes.size(); ++i) {
                if (doc.volumes[i].id == id) {
                    doc.volumes.erase(doc.volumes.begin() + static_cast<ptrdiff_t>(i));
                    erased = true;
                    break;
                }
            }
        }
        if (!erased) {
            for (size_t i = 0; i < doc.terrains.size(); ++i) {
                if (doc.terrains[i].id == id) {
                    doc.terrains.erase(doc.terrains.begin() + static_cast<ptrdiff_t>(i));
                    erased = true;
                    break;
                }
            }
        }
        if (!erased) return make_err("WE_DELETE_NOT_FOUND", "Target item id for delete_item was not found.");
        mutated_id = id;
    } else if (kind == "add_terrain") {
        int idx = doc.next_id++;
        wbwd::JsonVal patched = op;
        if (!patched.get("id")) patched.set("id", wbwd::JsonVal::make_str("t" + std::to_string(idx)));
        df_we::WeTerrain nt = df_we::terrain_from_json(patched, idx);
        nt.cells_x = std::clamp(nt.cells_x, 16, 64);
        nt.cells_y = std::clamp(nt.cells_y, 16, 64);
        df_we::we_init_terrain_arrays(nt);
        mutated_id = nt.id;
        doc.terrains.push_back(std::move(nt));
    } else if (kind == "add_volume") {
        int idx = doc.next_id++;
        wbwd::JsonVal patched = op;
        if (!patched.get("id")) patched.set("id", wbwd::JsonVal::make_str("v" + std::to_string(idx)));
        df_we::WeVolume nv = df_we::volume_from_json(patched, idx);
        mutated_id = nv.id;
        doc.volumes.push_back(std::move(nv));
    } else if (kind == "set_world" || kind == "set_grid" || kind.empty() || kind == "noop") {
        if (op.get("display_name")) doc.display_name = op.str_or("display_name", doc.display_name.c_str());
        if (op.get("theme")) doc.theme = op.str_or("theme", doc.theme.c_str());
        if (op.get("grid_snap")) doc.grid_snap = std::clamp(static_cast<float>(op.num_or("grid_snap", doc.grid_snap)), 8.0f, 128.0f);
        if (op.get("grid")) doc.grid_snap = std::clamp(static_cast<float>(op.num_or("grid", doc.grid_snap)), 8.0f, 128.0f);
        if (op.get("open_roof_sky")) doc.open_roof_sky = op.bool_or("open_roof_sky", doc.open_roof_sky);
        if (op.get("sky_material")) doc.sky_material = op.str_or("sky_material", doc.sky_material.c_str());
        mutated_id = doc.room_name;
    } else {
        return make_err("WE_UNKNOWN_MUTATE_OP", "Unsupported op in df_worldedit_mutate_json.");
    }

    if (!df_we::we_save_scene_doc(mod_dir, doc, true, "worldedit-mutate", diags)) {
        return make_err("WE_MUTATE_SAVE_FAILED", "Failed to save updated .world.json scene.");
    }

    wbwd::JsonVal res = df_we::scene_doc_to_json(doc);
    res.set("ok", wbwd::JsonVal::make_bool(true));
    res.set("op", wbwd::JsonVal::make_str(kind));
    res.set("mutated_id", wbwd::JsonVal::make_str(mutated_id));
    res.set("brush_count", wbwd::JsonVal::make_num(static_cast<double>(doc.brushes.size())));
    res.set("terrain_count", wbwd::JsonVal::make_num(static_cast<double>(doc.terrains.size())));
    res.set("volume_count", wbwd::JsonVal::make_num(static_cast<double>(doc.volumes.size())));
    return df_we::dup_cstr(wbwd::json_stringify(res, false));
}
