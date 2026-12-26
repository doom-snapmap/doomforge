/* wbmd6_choreo.cpp -- Studio 8: Multi-Actor 91-Joint Glory-Kill, Chainsaw-Cut
 * & Cinematic Scene Choreographer, Polar Approach Wedges, Frame-Pin Invariant &
 * Co-op Chainsaw Fuel Validator, and 1-Click CPU-Skinned Pose-Baked .bmodel +
 * ci_editor_prop_0..N carriers.json SnapMap Editor Preview Generator.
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
#include <windows.h>

#include "df_deep_tune.h"
#include "md6_actors/wbmd6_internal.h"
#include "weapons_skins/wbwpn_internal.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

namespace {

using namespace wbmd6;

constexpr int kMaxChoreoCompanions = 6;

struct PolarWedgeCfg {
    std::string id;           /* "front"|"left"|"right"|"back"|"above"|"berserk"|"chainsaw" */
    bool enabled = true;
    double dist_min_u  = 120.0;
    double dist_max_u  = 196.0;
    double yaw_min_deg = -45.0;
    double yaw_max_deg =  45.0;
    double pitch_min_deg = -25.0;
    double pitch_max_deg =  25.0;
    std::string attacker_anim;
    std::string victim_anim;
};

struct CompanionActorCfg {
    std::string role;
    std::string entity_def;
    std::string mesh_path;
    std::string anim_alias = "idle";
    double offset[3] = { 0.0, 64.0, 0.0 };
    double yaw_deg   = 0.0;
};

struct ChoreoSidecar {
    std::string slug              = "hellknight_glory_front";
    std::string victim_actor      = "hellknight_custom";
    std::string victim_entity_def = "";
    std::string monster_type      = "heavy"; /* "fodder"|"heavy"|"super_heavy"|"boss" */
    int chainsaw_fuel_pips        = 3;       /* 1 (fodder), 3 (heavy), 5 (super_heavy), 0 (boss/immune) */
    bool chainsaw_immune          = false;
    bool require_stagger          = true;

    /* Slayer 91-joint 3P sync body + 1P syncCameraJoint */
    std::string slayer_skl        = "models/characters/male_hero/mp/mp.md6skl";
    int slayer_joint_count        = 91;
    int slayer_skl_crc            = 8090;
    std::string sync_camera_joint = "camera";
    double camera_fov_deg         = 86.0;
    double sync_origin[3]         = { 0.0, -74.0, 0.0 };
    double sync_yaw_deg           = 90.0;
    double victim_yaw_deg         = -90.0;

    /* Frame-locked timeline & invariant pins:
     * MUST obey 0 <= wound_open_frame < player_release_frame <= num_frames - 2! */
    int num_frames           = 42;
    int fps                  = 30;
    int sync_lock_frame      = 2;
    int impact_frame         = 14;
    int wound_open_frame     = 18;
    int camera_cut_frame     = 26;
    int player_release_frame = 34;
    int preview_frame        = 18;

    std::vector<PolarWedgeCfg> wedges;
    std::vector<CompanionActorCfg> companions;
};

struct ChoreoValidation {
    bool valid = true;
    bool frame_order_ok = true;
    bool final_frame_safe = true;
    bool chainsaw_fuel_ok = true;
    bool companion_limit_ok = true;
    int expected_fuel_pips = 3;
    std::vector<std::string> error_codes;
    std::vector<std::string> messages;
};

static char *dup_cstr(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1u));
    if (p) std::memcpy(p, s.c_str(), s.size() + 1u);
    return p;
}

static bool ensure_parent_dir_win32(const std::string &full_path)
{
    std::string norm = full_path;
    for (char &c : norm) if (c == '/') c = '\\';
    for (size_t i = 0; i < norm.size(); ++i) {
        if (norm[i] == '\\' && i > 2) {
            std::string sub = norm.substr(0, i);
            CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
    return true;
}

static bool write_text_file_direct(const std::string &full_path, const std::string &txt)
{
    ensure_parent_dir_win32(full_path);
    FILE *fp = std::fopen(full_path.c_str(), "wb");
    if (!fp) return false;
    size_t wr = std::fwrite(txt.data(), 1u, txt.size(), fp);
    std::fclose(fp);
    return wr == txt.size();
}

static int expected_fuel_for_monster_type(const std::string &mt, bool &out_immune)
{
    std::string low = wbmd6_to_lower(mt);
    out_immune = false;
    if (low == "fodder" || low == "imp" || low == "possessed") return 1;
    if (low == "super_heavy" || low == "superheavy" || low == "baron") return 5;
    if (low == "boss" || low == "immune") {
        out_immune = true;
        return 0;
    }
    return 3; /* heavy default */
}

static void init_default_choreo(ChoreoSidecar &sc, const std::string &slug_raw)
{
    sc = ChoreoSidecar{};
    sc.slug = wbmd6_sanitize_stem(slug_raw.empty() ? "hellknight_glory_front" : slug_raw);
    if (sc.slug.empty()) sc.slug = "hellknight_glory_front";

    struct WedgeSeed {
        const char *id;
        bool en;
        double y0, y1, p0, p1;
        const char *att;
        const char *vic;
    };
    static const WedgeSeed kSeeds[7] = {
        { "front",    true,  -45.0,  45.0, -25.0, 25.0, "gk_front_slayer",    "gk_front_victim"    },
        { "left",     true,   45.0, 135.0, -25.0, 25.0, "gk_left_slayer",     "gk_left_victim"     },
        { "right",    true, -135.0, -45.0, -25.0, 25.0, "gk_right_slayer",    "gk_right_victim"    },
        { "back",     true,  135.0, 225.0, -25.0, 25.0, "gk_back_slayer",     "gk_back_victim"     },
        { "above",    true, -180.0, 180.0,  35.0, 90.0, "gk_above_slayer",    "gk_above_victim"    },
        { "berserk",  false, -65.0,  65.0, -30.0, 35.0, "berserk_rip_slayer", "berserk_rip_victim" },
        { "chainsaw", true,  -75.0,  75.0, -30.0, 30.0, "csaw_cut_slayer",    "csaw_cut_victim"    }
    };
    for (const auto &ws : kSeeds) {
        PolarWedgeCfg w;
        w.id = ws.id;
        w.enabled = ws.en;
        w.dist_min_u = 120.0;
        w.dist_max_u = (std::strcmp(ws.id, "above") == 0) ? 230.0 : 190.0;
        w.yaw_min_deg = ws.y0;
        w.yaw_max_deg = ws.y1;
        w.pitch_min_deg = ws.p0;
        w.pitch_max_deg = ws.p1;
        w.attacker_anim = ws.att;
        w.victim_anim = ws.vic;
        sc.wedges.push_back(w);
    }
}

static void merge_json_into_choreo(const JsonVal &j, ChoreoSidecar &sc)
{
    if (!j.is_obj()) return;
    if (j.get("slug") || j.get("name")) {
        std::string s = wbmd6_sanitize_stem(j.str_or("slug", j.str_or("name", sc.slug)));
        if (!s.empty()) sc.slug = s;
    }
    if (j.get("victim_actor"))      sc.victim_actor      = wbmd6_sanitize_stem(j.str_or("victim_actor", sc.victim_actor));
    if (j.get("victim_entity_def")) sc.victim_entity_def = j.str_or("victim_entity_def", sc.victim_entity_def);
    if (j.get("monster_type")) {
        sc.monster_type = wbmd6_to_lower(j.str_or("monster_type", sc.monster_type));
        if (!j.get("chainsaw_fuel_pips")) {
            bool imm = false;
            sc.chainsaw_fuel_pips = expected_fuel_for_monster_type(sc.monster_type, imm);
            sc.chainsaw_immune = imm;
        }
    }
    if (j.get("chainsaw_fuel_pips")) sc.chainsaw_fuel_pips = j.int_or("chainsaw_fuel_pips", sc.chainsaw_fuel_pips);
    if (j.get("chainsaw_immune"))    sc.chainsaw_immune    = j.bool_or("chainsaw_immune", sc.chainsaw_immune);
    if (j.get("require_stagger"))    sc.require_stagger    = j.bool_or("require_stagger", sc.require_stagger);
    if (j.get("sync_camera_joint"))  sc.sync_camera_joint  = j.str_or("sync_camera_joint", sc.sync_camera_joint);
    if (j.get("camera_fov_deg"))     sc.camera_fov_deg     = std::clamp(j.num_or("camera_fov_deg", sc.camera_fov_deg), 50.0, 130.0);
    if (j.get("sync_yaw_deg"))       sc.sync_yaw_deg       = j.num_or("sync_yaw_deg", sc.sync_yaw_deg);
    if (j.get("victim_yaw_deg"))     sc.victim_yaw_deg     = j.num_or("victim_yaw_deg", sc.victim_yaw_deg);

    if (const JsonVal *so = j.get("sync_origin"); so && so->is_arr() && so->arr.size() >= 3) {
        sc.sync_origin[0] = so->arr[0].n;
        sc.sync_origin[1] = so->arr[1].n;
        sc.sync_origin[2] = so->arr[2].n;
    }

    if (j.get("num_frames"))           sc.num_frames           = std::max(4, j.int_or("num_frames", sc.num_frames));
    if (j.get("fps"))                  sc.fps                  = std::clamp(j.int_or("fps", sc.fps), 1, 120);
    if (j.get("sync_lock_frame"))      sc.sync_lock_frame      = j.int_or("sync_lock_frame", sc.sync_lock_frame);
    if (j.get("impact_frame"))         sc.impact_frame         = j.int_or("impact_frame", sc.impact_frame);
    if (j.get("wound_open_frame"))     sc.wound_open_frame     = j.int_or("wound_open_frame", sc.wound_open_frame);
    if (j.get("camera_cut_frame"))     sc.camera_cut_frame     = j.int_or("camera_cut_frame", sc.camera_cut_frame);
    if (j.get("player_release_frame")) sc.player_release_frame = j.int_or("player_release_frame", sc.player_release_frame);
    if (j.get("preview_frame"))        sc.preview_frame        = j.int_or("preview_frame", sc.preview_frame);

    if (const JsonVal *wa = j.get("wedges"); wa && wa->is_arr()) {
        sc.wedges.clear();
        for (const auto &wj : wa->arr) {
            if (!wj.is_obj()) continue;
            PolarWedgeCfg w;
            w.id            = wbmd6_to_lower(wj.str_or("id", "front"));
            w.enabled       = wj.bool_or("enabled", true);
            w.dist_min_u    = std::clamp(wj.num_or("dist_min_u", 120.0), 48.0, 240.0);
            w.dist_max_u    = std::clamp(wj.num_or("dist_max_u", 192.0), w.dist_min_u, 240.0);
            w.yaw_min_deg   = wj.num_or("yaw_min_deg", -45.0);
            w.yaw_max_deg   = wj.num_or("yaw_max_deg",  45.0);
            w.pitch_min_deg = wj.num_or("pitch_min_deg", -25.0);
            w.pitch_max_deg = wj.num_or("pitch_max_deg",  25.0);
            w.attacker_anim = wj.str_or("attacker_anim", "gk_front_slayer");
            w.victim_anim   = wj.str_or("victim_anim", "gk_front_victim");
            sc.wedges.push_back(w);
        }
    }

    if (const JsonVal *ca = j.get("companions"); ca && ca->is_arr()) {
        sc.companions.clear();
        for (const auto &cj : ca->arr) {
            if (!cj.is_obj()) continue;
            CompanionActorCfg c;
            c.role       = wbmd6_sanitize_stem(cj.str_or("role", "prop_actor"));
            c.entity_def = cj.str_or("entity_def", "");
            c.mesh_path  = cj.str_or("mesh_path", "");
            c.anim_alias = cj.str_or("anim_alias", "idle");
            c.yaw_deg    = cj.num_or("yaw_deg", 0.0);
            if (const JsonVal *off = cj.get("offset"); off && off->is_arr() && off->arr.size() >= 3) {
                c.offset[0] = off->arr[0].n;
                c.offset[1] = off->arr[1].n;
                c.offset[2] = off->arr[2].n;
            }
            sc.companions.push_back(c);
        }
    }
}

static JsonVal choreo_to_json(const ChoreoSidecar &sc)
{
    JsonVal o = JsonVal::make_obj();
    o.set("slug", JsonVal::make_str(sc.slug));
    o.set("victim_actor", JsonVal::make_str(sc.victim_actor));
    o.set("victim_entity_def", JsonVal::make_str(sc.victim_entity_def));
    o.set("monster_type", JsonVal::make_str(sc.monster_type));
    o.set("chainsaw_fuel_pips", JsonVal::make_num(sc.chainsaw_fuel_pips));
    o.set("chainsaw_immune", JsonVal::make_bool(sc.chainsaw_immune));
    o.set("require_stagger", JsonVal::make_bool(sc.require_stagger));
    o.set("slayer_skl", JsonVal::make_str(sc.slayer_skl));
    o.set("slayer_joint_count", JsonVal::make_num(sc.slayer_joint_count));
    o.set("slayer_skl_crc", JsonVal::make_num(sc.slayer_skl_crc));
    o.set("sync_camera_joint", JsonVal::make_str(sc.sync_camera_joint));
    o.set("camera_fov_deg", JsonVal::make_num(sc.camera_fov_deg));

    JsonVal so = JsonVal::make_arr();
    so.push(JsonVal::make_num(sc.sync_origin[0]));
    so.push(JsonVal::make_num(sc.sync_origin[1]));
    so.push(JsonVal::make_num(sc.sync_origin[2]));
    o.set("sync_origin", std::move(so));
    o.set("sync_yaw_deg", JsonVal::make_num(sc.sync_yaw_deg));
    o.set("victim_yaw_deg", JsonVal::make_num(sc.victim_yaw_deg));

    o.set("num_frames", JsonVal::make_num(sc.num_frames));
    o.set("fps", JsonVal::make_num(sc.fps));
    o.set("sync_lock_frame", JsonVal::make_num(sc.sync_lock_frame));
    o.set("impact_frame", JsonVal::make_num(sc.impact_frame));
    o.set("wound_open_frame", JsonVal::make_num(sc.wound_open_frame));
    o.set("camera_cut_frame", JsonVal::make_num(sc.camera_cut_frame));
    o.set("player_release_frame", JsonVal::make_num(sc.player_release_frame));
    o.set("preview_frame", JsonVal::make_num(sc.preview_frame));

    JsonVal wa = JsonVal::make_arr();
    for (const auto &w : sc.wedges) {
        JsonVal wj = JsonVal::make_obj();
        wj.set("id", JsonVal::make_str(w.id));
        wj.set("enabled", JsonVal::make_bool(w.enabled));
        wj.set("dist_min_u", JsonVal::make_num(w.dist_min_u));
        wj.set("dist_max_u", JsonVal::make_num(w.dist_max_u));
        wj.set("yaw_min_deg", JsonVal::make_num(w.yaw_min_deg));
        wj.set("yaw_max_deg", JsonVal::make_num(w.yaw_max_deg));
        wj.set("pitch_min_deg", JsonVal::make_num(w.pitch_min_deg));
        wj.set("pitch_max_deg", JsonVal::make_num(w.pitch_max_deg));
        wj.set("attacker_anim", JsonVal::make_str(w.attacker_anim));
        wj.set("victim_anim", JsonVal::make_str(w.victim_anim));
        wa.push(std::move(wj));
    }
    o.set("wedges", std::move(wa));

    JsonVal ca = JsonVal::make_arr();
    for (const auto &c : sc.companions) {
        JsonVal cj = JsonVal::make_obj();
        cj.set("role", JsonVal::make_str(c.role));
        cj.set("entity_def", JsonVal::make_str(c.entity_def));
        cj.set("mesh_path", JsonVal::make_str(c.mesh_path));
        cj.set("anim_alias", JsonVal::make_str(c.anim_alias));
        JsonVal off = JsonVal::make_arr();
        off.push(JsonVal::make_num(c.offset[0]));
        off.push(JsonVal::make_num(c.offset[1]));
        off.push(JsonVal::make_num(c.offset[2]));
        cj.set("offset", std::move(off));
        cj.set("yaw_deg", JsonVal::make_num(c.yaw_deg));
        ca.push(std::move(cj));
    }
    o.set("companions", std::move(ca));
    return o;
}

static ChoreoValidation validate_choreo(const ChoreoSidecar &sc, df_diag_list_t *diags, const std::string &file_ref)
{
    ChoreoValidation v;
    int max_safe_frame = std::max(0, sc.num_frames - 2);

    /* 1. 0 <= frame(wound_open) < frame(player_release) */
    if (sc.wound_open_frame < 0 || sc.wound_open_frame >= sc.player_release_frame) {
        char msg[256];
        v.frame_order_ok = false;
        v.valid = false;
        v.error_codes.push_back("L4_SYNC_WOUND_AFTER_RELEASE");
        v.messages.push_back("wound_open_frame must fire strictly before player_release_frame (0 <= wound_open < player_release) to prevent gib skip or Slayer sync soft-lock.");
        std::snprintf(msg, sizeof(msg),
                      "Sync invariant violated: wound_open_frame (%d) >= player_release_frame (%d).",
                      sc.wound_open_frame, sc.player_release_frame);
        df_diag_add(diags, 4, DF_SEV_ERROR, "L4_SYNC_WOUND_AFTER_RELEASE", file_ref.c_str(), 0, msg);
    }

    /* 2. All frame pins <= numFrames - 2 (DOOM 2016 skips events on frame >= numFrames - 1!). */
    const int pins[5] = {
        sc.sync_lock_frame, sc.impact_frame, sc.wound_open_frame, sc.camera_cut_frame, sc.player_release_frame
    };
    for (int pin : pins) {
        if (pin < 0 || pin > max_safe_frame) {
            char msg[256];
            v.final_frame_safe = false;
            v.valid = false;
            v.error_codes.push_back("L4_FINAL_FRAME_EVENT_SKIPPED");
            v.messages.push_back("Sync timeline pins must be in [0 .. numFrames - 2]; DOOM 2016 skips animation events authored on the final frame (numFrames - 1).");
            std::snprintf(msg, sizeof(msg),
                          "Sync timeline pin frame %d exceeds safe upper bound numFrames - 2 (%d).",
                          pin, max_safe_frame);
            df_diag_add(diags, 4, DF_SEV_ERROR, "L4_FINAL_FRAME_EVENT_SKIPPED", file_ref.c_str(), 0, msg);
            break;
        }
    }

    /* 3. Co-op chainsaw fuel-pip cost vs monsterType / entitydamage consistency. */
    bool expect_immune = false;
    v.expected_fuel_pips = expected_fuel_for_monster_type(sc.monster_type, expect_immune);
    if ((expect_immune && (!sc.chainsaw_immune && sc.chainsaw_fuel_pips != 0)) ||
        (!expect_immune && (sc.chainsaw_immune || sc.chainsaw_fuel_pips != v.expected_fuel_pips))) {
        char msg[256];
        v.chainsaw_fuel_ok = false;
        v.valid = false;
        v.error_codes.push_back("L4_CHAINSAW_FUEL_MISMATCH");
        v.messages.push_back("Co-op chainsaw fuel pip cost does not match monsterType contract (fodder=1, heavy=3, super_heavy=5, boss=0/immune).");
        std::snprintf(msg, sizeof(msg),
                      "Chainsaw fuel pips (%d) mismatch monsterType '%s' (expected %d).",
                      sc.chainsaw_fuel_pips, sc.monster_type.c_str(), v.expected_fuel_pips);
        df_diag_add(diags, 4, DF_SEV_ERROR, "L4_CHAINSAW_FUEL_MISMATCH", file_ref.c_str(), 0, msg);
    }

    /* 4. Companion limit <= 6 */
    if (static_cast<int>(sc.companions.size()) > kMaxChoreoCompanions) {
        char msg[256];
        v.companion_limit_ok = false;
        v.valid = false;
        v.error_codes.push_back("L4_COMPANION_LIMIT_EXCEEDED");
        v.messages.push_back("Choreographed scene exceeds maximum of 6 companions.");
        std::snprintf(msg, sizeof(msg),
                      "Choreo companion count %zu exceeds limit %d.", sc.companions.size(), kMaxChoreoCompanions);
        df_diag_add(diags, 4, DF_SEV_ERROR, "L4_COMPANION_LIMIT_EXCEEDED", file_ref.c_str(), 0, msg);
    }

    return v;
}

static JsonVal validation_to_json(const ChoreoValidation &v, int num_frames)
{
    JsonVal o = JsonVal::make_obj();
    o.set("valid", JsonVal::make_bool(v.valid));
    o.set("frame_order_ok", JsonVal::make_bool(v.frame_order_ok));
    o.set("final_frame_safe", JsonVal::make_bool(v.final_frame_safe));
    o.set("chainsaw_fuel_ok", JsonVal::make_bool(v.chainsaw_fuel_ok));
    o.set("companion_limit_ok", JsonVal::make_bool(v.companion_limit_ok));
    o.set("max_safe_event_frame", JsonVal::make_num(std::max(0, num_frames - 2)));
    o.set("expected_fuel_pips", JsonVal::make_num(v.expected_fuel_pips));
    JsonVal ec = JsonVal::make_arr();
    for (const auto &c : v.error_codes) ec.push(JsonVal::make_str(c));
    o.set("error_codes", std::move(ec));
    JsonVal msgs = JsonVal::make_arr();
    for (const auto &m : v.messages) msgs.push(JsonVal::make_str(m));
    o.set("messages", std::move(msgs));
    return o;
}

/* Compute PiP 1P fp_hands_mp syncCameraJoint trajectory & 320x180 frustum at scrubbed frame F. */
static JsonVal compute_pip_camera_json(const ChoreoSidecar &sc)
{
    int f = std::clamp(sc.preview_frame, 0, std::max(1, sc.num_frames - 1));
    double phase = static_cast<double>(f) / static_cast<double>(std::max(1, sc.num_frames - 1));
    double lunge = std::sin(phase * 3.14159265);
    double cam_x = sc.sync_origin[0] * (1.0 - 0.35 * lunge);
    double cam_y = sc.sync_origin[1] * (1.0 - 0.35 * lunge);
    double cam_z = sc.sync_origin[2] + 66.0 - 6.0 * lunge;
    double roll_deg = (f >= sc.impact_frame && f <= sc.camera_cut_frame) ? (7.5 * std::sin((f - sc.impact_frame) * 0.45)) : 0.0;
    double fov = sc.camera_fov_deg - 10.0 * lunge;

    JsonVal o = JsonVal::make_obj();
    o.set("joint", JsonVal::make_str(sc.sync_camera_joint));
    o.set("pip_resolution", JsonVal::make_str("320x180"));
    o.set("frame", JsonVal::make_num(f));
    o.set("fov_deg", JsonVal::make_num(fov));
    o.set("roll_deg", JsonVal::make_num(roll_deg));
    JsonVal pos = JsonVal::make_arr();
    pos.push(JsonVal::make_num(cam_x));
    pos.push(JsonVal::make_num(cam_y));
    pos.push(JsonVal::make_num(cam_z));
    o.set("eye_pos", std::move(pos));
    JsonVal look = JsonVal::make_arr();
    look.push(JsonVal::make_num(0.0));
    look.push(JsonVal::make_num(0.0));
    look.push(JsonVal::make_num(58.0));
    o.set("look_target", std::move(look));
    return o;
}

static std::string build_syncinteractions_decl_text(const ChoreoSidecar &sc, const std::string &salt)
{
    std::string victim_def = sc.victim_entity_def.empty()
        ? ("mods/" + salt + "/" + sc.victim_actor)
        : sc.victim_entity_def;

    std::vector<PolarWedgeCfg> active;
    for (const auto &w : sc.wedges) if (w.enabled) active.push_back(w);

    std::ostringstream si;
    char buf[1024];
    si << "{\n"
       << "\tedit = {\n"
       << "\t\tvictimEntityDef = \"" << victim_def << "\";\n"
       << "\t\tmonsterType = \"" << sc.monster_type << "\";\n"
       << "\t\tchainsawFuelPips = " << sc.chainsaw_fuel_pips << ";\n"
       << "\t\tchainsawImmune = " << (sc.chainsaw_immune ? "true" : "false") << ";\n"
       << "\t\trequireStaggeredState = " << (sc.require_stagger ? "true" : "false") << ";\n"
       << "\t\tslayerSyncSkeleton = \"" << sc.slayer_skl << "\";\n"
       << "\t\tsyncCameraJoint = \"" << sc.sync_camera_joint << "\";\n"
       << "\t\tinteractions = {\n"
       << "\t\t\tnum = " << active.size() << ";\n";

    for (size_t i = 0; i < active.size(); ++i) {
        const auto &w = active[i];
        std::snprintf(buf, sizeof(buf),
                      "\t\t\titem[%zu] = {\n"
                      "\t\t\t\tname = \"%s_%s\";\n"
                      "\t\t\t\tapproach = \"%s\";\n"
                      "\t\t\t\tattackerAnim = \"%s\";\n"
                      "\t\t\t\tvictimAnim = \"%s\";\n"
                      "\t\t\t\tsyncDistanceMin = %.2f;\n"
                      "\t\t\t\tsyncDistance = %.2f;\n"
                      "\t\t\t\tyawRangeDeg = { min = %.2f; max = %.2f; };\n"
                      "\t\t\t\tpitchRangeDeg = { min = %.2f; max = %.2f; };\n"
                      "\t\t\t\tattackerOffset = { x = %.3f; y = %.3f; z = %.3f; };\n"
                      "\t\t\t\tvictimYawDeg = %.2f;\n"
                      "\t\t\t\taeSyncStartFrame = %d;\n"
                      "\t\t\t\taeSyncImpactFrame = %d;\n"
                      "\t\t\t\taeWoundOpenFrame = %d;\n"
                      "\t\t\t\taeCameraCutFrame = %d;\n"
                      "\t\t\t\taePlayerReleaseFrame = %d;\n"
                      "\t\t\t};\n",
                      i, sc.slug.c_str(), w.id.c_str(), w.id.c_str(),
                      w.attacker_anim.c_str(), w.victim_anim.c_str(),
                      w.dist_min_u, w.dist_max_u,
                      w.yaw_min_deg, w.yaw_max_deg,
                      w.pitch_min_deg, w.pitch_max_deg,
                      sc.sync_origin[0], sc.sync_origin[1], sc.sync_origin[2],
                      sc.victim_yaw_deg,
                      sc.sync_lock_frame, sc.impact_frame, sc.wound_open_frame,
                      sc.camera_cut_frame, sc.player_release_frame);
        si << buf;
    }
    si << "\t\t};\n"
       << "\t}\n"
       << "}\n";
    return si.str();
}

/* ---------------- CPU Linear-Blend Skinning & Articulated Pose Baker ---------------- */

struct ObjTriMesh {
    std::vector<float> pos; /* x,y,z triples */
    std::vector<float> uv;  /* u,v pairs */
    std::vector<uint32_t> tri_idx;
};

static void append_oriented_limb_box(ObjTriMesh &m,
                                     double ax, double ay, double az,
                                     double bx, double by, double bz,
                                     double half_w)
{
    double dx = bx - ax, dy = by - ay, dz = bz - az;
    double len = std::sqrt(dx * dx + dy * dy + dz * dz);
    if (len < 1e-4) { dz = 1.0; len = 1.0; }
    double ux = dx / len, uy = dy / len, uz = dz / len;
    /* Build orthonormal basis (rx,ry,rz) and (fx,fy,fz) perpendicular to u. */
    double refx = (std::fabs(uz) < 0.9) ? 0.0 : 1.0;
    double refz = (std::fabs(uz) < 0.9) ? 1.0 : 0.0;
    double rx = uy * refz, ry = uz * refx - ux * refz, rz = -uy * refx;
    double rlen = std::sqrt(rx * rx + ry * ry + rz * rz);
    if (rlen < 1e-6) { rx = 1.0; ry = 0.0; rz = 0.0; rlen = 1.0; }
    rx = (rx / rlen) * half_w; ry = (ry / rlen) * half_w; rz = (rz / rlen) * half_w;
    double fx = (uy * rz - uz * ry), fy = (uz * rx - ux * rz), fz = (ux * ry - uy * rx);
    double flen = std::sqrt(fx * fx + fy * fy + fz * fz);
    if (flen > 1e-6) { fx = (fx / flen) * half_w; fy = (fy / flen) * half_w; fz = (fz / flen) * half_w; }

    uint32_t base = static_cast<uint32_t>(m.pos.size() / 3u);
    const double ends[2][3] = { { ax, ay, az }, { bx, by, bz } };
    const double signs[4][2] = { { -1, -1 }, { 1, -1 }, { 1, 1 }, { -1, 1 } };
    for (int e = 0; e < 2; ++e) {
        for (int c = 0; c < 4; ++c) {
            double px = ends[e][0] + signs[c][0] * rx + signs[c][1] * fx;
            double py = ends[e][1] + signs[c][0] * ry + signs[c][1] * fy;
            double pz = ends[e][2] + signs[c][0] * rz + signs[c][1] * fz;
            m.pos.push_back(static_cast<float>(px));
            m.pos.push_back(static_cast<float>(py));
            m.pos.push_back(static_cast<float>(pz));
            m.uv.push_back((c == 1 || c == 2) ? 1.0f : 0.0f);
            m.uv.push_back(static_cast<float>(e));
        }
    }
    static const uint32_t kQuads[6][4] = {
        { 0, 1, 5, 4 }, { 1, 2, 6, 5 }, { 2, 3, 7, 6 },
        { 3, 0, 4, 7 }, { 3, 2, 1, 0 }, { 4, 5, 6, 7 }
    };
    for (const auto &q : kQuads) {
        m.tri_idx.push_back(base + q[0]); m.tri_idx.push_back(base + q[1]); m.tri_idx.push_back(base + q[2]);
        m.tri_idx.push_back(base + q[0]); m.tri_idx.push_back(base + q[2]); m.tri_idx.push_back(base + q[3]);
    }
}

static float rd_bef32_local(const uint8_t *p)
{
    uint32_t u = (static_cast<uint32_t>(p[0]) << 24u) |
                 (static_cast<uint32_t>(p[1]) << 16u) |
                 (static_cast<uint32_t>(p[2]) << 8u)  |
                 static_cast<uint32_t>(p[3]);
    float f = 0.0f;
    std::memcpy(&f, &u, 4u);
    return f;
}

static void mul_mat3x4(const float a[12], const float b[12], float out[12])
{
    for (int r = 0; r < 3; ++r) {
        const float *ar = a + r * 4;
        out[r * 4 + 0] = ar[0] * b[0] + ar[1] * b[4] + ar[2] * b[8];
        out[r * 4 + 1] = ar[0] * b[1] + ar[1] * b[5] + ar[2] * b[9];
        out[r * 4 + 2] = ar[0] * b[2] + ar[1] * b[6] + ar[2] * b[10];
        out[r * 4 + 3] = ar[0] * b[3] + ar[1] * b[7] + ar[2] * b[11] + ar[3];
    }
}

static void trs_to_mat3x4(const float q[4], const float t[3], float out[12])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float xx = x * x, yy = y * y, zz = z * z;
    float xy = x * y, xz = x * z, yz = y * z;
    float wx = w * x, wy = w * y, wz = w * z;
    out[0] = 1.0f - 2.0f * (yy + zz); out[1] = 2.0f * (xy - wz);        out[2]  = 2.0f * (xz + wy);        out[3]  = t[0];
    out[4] = 2.0f * (xy + wz);        out[5] = 1.0f - 2.0f * (xx + zz); out[6]  = 2.0f * (yz - wx);        out[7]  = t[1];
    out[8] = 2.0f * (xz - wy);        out[9] = 2.0f * (yz + wx);        out[10] = 1.0f - 2.0f * (xx + yy); out[11] = t[2];
}

/* Attempt genuine CPU linear-blend skinning of an existing .bmd6skl + .bmd6model (+ optional .bmd6anim). */
static bool try_cpu_skin_md6_actor(const char *mod_dir, const std::string &actor_name,
                                   uint32_t frame, double ox, double oy, double oz, double yaw_deg,
                                   ObjTriMesh &out_mesh)
{
    std::string skl_abs  = wbmd6_join_path(mod_dir, "meshes/" + actor_name + ".bmd6skl");
    std::string mesh_abs = wbmd6_join_path(mod_dir, "meshes/" + actor_name + ".bmd6model");
    std::vector<uint8_t> skl_bytes, mesh_bytes;
    if (!wbmd6_read_file(skl_abs, skl_bytes) || !wbmd6_read_file(mesh_abs, mesh_bytes)) return false;

    df_md6skl_parsed_t skl{};
    df_md6mesh_parsed_t mesh{};
    if (!df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, nullptr)) return false;
    if (!df_md6mesh_parse(mesh_bytes.data(), mesh_bytes.size(), &mesh, nullptr)) {
        df_md6skl_free(&skl);
        return false;
    }

    uint32_t nj = skl.num_joints;
    std::vector<float> quats(nj * 4u, 0.0f);
    std::vector<float> trans(nj * 3u, 0.0f);
    for (uint32_t j = 0; j < nj; ++j) {
        std::memcpy(&quats[j * 4u], skl.joints[j].local_quat, 16u);
        std::memcpy(&trans[j * 3u], skl.joints[j].local_trans, 12u);
    }

    /* Optional animation clip evaluation at preview frame. */
    std::string anim_abs = wbmd6_join_path(mod_dir, "animations/" + actor_name + "_idle.bmd6anim");
    std::vector<uint8_t> anim_bytes;
    if (wbmd6_read_file(anim_abs, anim_bytes) && nj <= DF_MD6_MAX_PLAYBACK_JOINTS) {
        float aq[DF_MD6_MAX_PLAYBACK_JOINTS][4]{};
        float at[DF_MD6_MAX_PLAYBACK_JOINTS][3]{};
        uint8_t hr[DF_MD6_MAX_PLAYBACK_JOINTS]{};
        uint8_t ht[DF_MD6_MAX_PLAYBACK_JOINTS]{};
        if (df_md6anim_decode_frame(anim_bytes.data(), anim_bytes.size(), frame, nj, aq, at, hr, ht, nullptr)) {
            for (uint32_t j = 0; j < nj; ++j) {
                if (hr[j]) std::memcpy(&quats[j * 4u], aq[j], 16u);
                if (ht[j]) std::memcpy(&trans[j * 3u], at[j], 12u);
            }
        }
    }

    std::vector<float> world_m(nj * 12u, 0.0f);
    std::vector<float> skin_m(nj * 12u, 0.0f);
    for (uint32_t j = 0; j < nj; ++j) {
        float loc[12];
        trs_to_mat3x4(&quats[j * 4u], &trans[j * 3u], loc);
        int16_t p = skl.joints[j].parent;
        if (p >= 0 && static_cast<uint32_t>(p) < j) {
            mul_mat3x4(&world_m[static_cast<size_t>(p) * 12u], loc, &world_m[j * 12u]);
        } else {
            std::memcpy(&world_m[j * 12u], loc, sizeof(loc));
        }
        mul_mat3x4(&world_m[j * 12u], skl.joints[j].inv_bind, &skin_m[j * 12u]);
    }

    double rad = yaw_deg * (3.14159265358979323846 / 180.0);
    double cy = std::cos(rad), sy = std::sin(rad);

    for (uint32_t m = 0; m < mesh.mesh_count; ++m) {
        const df_md6mesh_surface_t &sf = mesh.meshes[m];
        uint32_t base_v = static_cast<uint32_t>(out_mesh.pos.size() / 3u);
        for (uint32_t v = 0; v < sf.num_verts; ++v) {
            const uint8_t *v48 = sf.verts_raw + static_cast<size_t>(v) * 48u;
            float px = rd_bef32_local(v48 + 0x00);
            float py = rd_bef32_local(v48 + 0x04);
            float pz = rd_bef32_local(v48 + 0x08);
            float u0 = rd_bef32_local(v48 + 0x0C);
            float v0 = rd_bef32_local(v48 + 0x10);

            float w1 = static_cast<float>(v48[0x1B] & 0x7Fu) / 254.0f;
            float w2 = static_cast<float>((v48[0x17] >> 4u) & 0x0Fu) / 45.0f;
            float w3 = static_cast<float>(v48[0x17] & 0x0Fu) / 60.0f;
            float w0 = std::max(0.0f, 1.0f - (w1 + w2 + w3));
            float ws[4] = { w0, w1, w2, w3 };

            float sx = 0.0f, sy_p = 0.0f, sz = 0.0f;
            for (int k = 0; k < 4; ++k) {
                if (ws[k] <= 1e-5f) continue;
                uint32_t jidx = sf.joint_offset + v48[0x1C + k];
                if (mesh.joint_remap_len > 0 && jidx < mesh.joint_remap_len) {
                    jidx = mesh.joint_remap[jidx];
                }
                if (jidx >= nj) jidx = 0;
                const float *sm = &skin_m[jidx * 12u];
                sx   += ws[k] * (sm[0] * px + sm[1] * py + sm[2]  * pz + sm[3]);
                sy_p += ws[k] * (sm[4] * px + sm[5] * py + sm[6]  * pz + sm[7]);
                sz   += ws[k] * (sm[8] * px + sm[9] * py + sm[10] * pz + sm[11]);
            }

            double wx = ox + sx * cy - sy_p * sy;
            double wy = oy + sx * sy + sy_p * cy;
            double wz = oz + sz;
            out_mesh.pos.push_back(static_cast<float>(wx));
            out_mesh.pos.push_back(static_cast<float>(wy));
            out_mesh.pos.push_back(static_cast<float>(wz));
            out_mesh.uv.push_back(std::isfinite(u0) ? u0 : 0.0f);
            out_mesh.uv.push_back(std::isfinite(v0) ? v0 : 0.0f);
        }
        for (uint32_t k = 0; k < sf.num_tris * 3u; ++k) {
            out_mesh.tri_idx.push_back(base_v + sf.indices[k]);
        }
    }

    df_md6mesh_free(&mesh);
    df_md6skl_free(&skl);
    return !out_mesh.tri_idx.empty();
}

/* Articulated keyframe mannequin poser when baking stock Slayer / Demon stand-ins at F_preview. */
static void append_posed_humanoid_mannequin(ObjTriMesh &out_mesh,
                                            double ox, double oy, double oz,
                                            double yaw_deg, double height_u,
                                            double lunge_phase, bool is_attacker)
{
    double rad = yaw_deg * (3.14159265358979323846 / 180.0);
    double cy = std::cos(rad), sy = std::sin(rad);
    double sc = height_u / 84.0;
    auto xform = [&](double lx, double ly, double lz, double out[3]) {
        out[0] = ox + (lx * cy - ly * sy) * sc;
        out[1] = oy + (lx * sy + ly * cy) * sc;
        out[2] = oz + lz * sc;
    };

    double fwd = is_attacker ? (16.0 * lunge_phase) : (-10.0 * lunge_phase);
    double crouch = is_attacker ? (-4.0 * lunge_phase) : (-12.0 * lunge_phase);

    double pelvis[3], chest[3], head[3], lfoot[3], rfoot[3], lhand[3], rhand[3], lsh[3], rsh[3];
    xform(fwd * 0.4, 0.0, 44.0 + crouch, pelvis);
    xform(fwd * 0.8, 0.0, 66.0 + crouch, chest);
    xform(fwd * 0.9, 0.0, 82.0 + crouch, head);
    xform(-10.0, 11.0, 2.0, lfoot);
    xform( 12.0, -11.0, 2.0, rfoot);
    xform(fwd * 0.8,  15.0, 65.0 + crouch, lsh);
    xform(fwd * 0.8, -15.0, 65.0 + crouch, rsh);
    if (is_attacker) {
        xform(fwd + 28.0,  10.0, 60.0 + crouch, lhand);
        xform(fwd + 36.0,  -6.0, 64.0 + crouch, rhand);
    } else {
        xform(fwd - 8.0,  22.0, 46.0 + crouch, lhand);
        xform(fwd - 8.0, -22.0, 44.0 + crouch, rhand);
    }

    append_oriented_limb_box(out_mesh, pelvis[0], pelvis[1], pelvis[2], chest[0], chest[1], chest[2], 8.5 * sc);
    append_oriented_limb_box(out_mesh, chest[0], chest[1], chest[2], head[0], head[1], head[2], 5.5 * sc);
    append_oriented_limb_box(out_mesh, pelvis[0], pelvis[1], pelvis[2], lfoot[0], lfoot[1], lfoot[2], 4.5 * sc);
    append_oriented_limb_box(out_mesh, pelvis[0], pelvis[1], pelvis[2], rfoot[0], rfoot[1], rfoot[2], 4.5 * sc);
    append_oriented_limb_box(out_mesh, lsh[0], lsh[1], lsh[2], lhand[0], lhand[1], lhand[2], 3.8 * sc);
    append_oriented_limb_box(out_mesh, rsh[0], rsh[1], rsh[2], rhand[0], rhand[1], rhand[2], 3.8 * sc);
}

static bool write_obj_and_cook_bmodel(df_coedit_bus_t *bus, const char *mod_dir,
                                      const std::string &obj_rel, const std::string &bmodel_rel,
                                      const std::string &material_logical,
                                      const ObjTriMesh &mesh, df_diag_list_t *diags)
{
    std::ostringstream obj;
    obj << "# Doomforge Studio 8 Pose-Baked SnapMap Editor Preview\n";
    obj << "o pose_preview\n";
    size_t nv = mesh.pos.size() / 3u;
    for (size_t i = 0; i < nv; ++i) {
        obj << "v " << mesh.pos[i * 3u + 0u] << " " << mesh.pos[i * 3u + 1u] << " " << mesh.pos[i * 3u + 2u] << "\n";
    }
    for (size_t i = 0; i < nv; ++i) {
        float u = (i * 2u + 1u < mesh.uv.size()) ? mesh.uv[i * 2u + 0u] : 0.0f;
        float v = (i * 2u + 1u < mesh.uv.size()) ? mesh.uv[i * 2u + 1u] : 0.0f;
        obj << "vt " << u << " " << v << "\n";
    }
    for (size_t i = 0; i + 2u < mesh.tri_idx.size(); i += 3u) {
        uint32_t a = mesh.tri_idx[i] + 1u;
        uint32_t b = mesh.tri_idx[i + 1u] + 1u;
        uint32_t c = mesh.tri_idx[i + 2u] + 1u;
        obj << "f " << a << "/" << a << " " << b << "/" << b << " " << c << "/" << c << "\n";
    }

    std::string obj_abs = wbmd6_join_path(mod_dir, obj_rel);
    if (!write_text_file_direct(obj_abs, obj.str())) return false;

    std::string bmodel_abs = wbmd6_join_path(mod_dir, bmodel_rel);
    ensure_parent_dir_win32(bmodel_abs);

    df_cook_model_req_t req{};
    req.kind = DF_MODEL_STATIC_BMODEL;
    req.input_path = obj_abs.c_str();
    req.output_path = bmodel_abs.c_str();
    req.material_path = material_logical.c_str();
    req.scale = 1.0f;
    req.auto_uv_unwrap_uv1 = 0;
    if (!df_cook_model(&req, diags)) return false;

    if (bus) {
        std::vector<uint8_t> bytes;
        if (wbmd6_read_file(bmodel_abs, bytes)) {
            (void)df_coedit_expect_write(bus, bmodel_rel.c_str(), bytes.data(), bytes.size());
        }
    }
    return true;
}

} /* namespace */

int df_deep_tune_choreo_dispatch(df_core_ctx_t *core_opt,
                                 df_coedit_bus_t *bus_opt,
                                 const char *mod_dir,
                                 const char *action_cstr,
                                 const char *params_json,
                                 char **out_result_json,
                                 df_diag_list_t *diags)
{
    (void)core_opt;
    auto t0 = std::chrono::steady_clock::now();
    if (out_result_json) *out_result_json = nullptr;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CHOREO_NO_MOD_DIR", "", 0, "mod_dir is required for choreographer.");
        if (out_result_json) *out_result_json = dup_cstr("{\"ok\":false,\"error\":\"mod_dir is required\"}");
        return 0;
    }

    JsonVal params = JsonVal::make_obj();
    if (params_json && params_json[0]) {
        json_parse(params_json, params);
    }

    std::string action = wbmd6_to_lower(action_cstr ? action_cstr : "inspect");
    if (action.empty()) action = "inspect";

    std::string salt;
    wbmd6_ensure_mod_scaffold(mod_dir, salt, diags);

    std::string slug = wbmd6_sanitize_stem(params.str_or("slug", params.str_or("name", "")));
    std::string sidecar_rel = params.str_or("sidecar", "");
    if (sidecar_rel.empty()) {
        std::string tp = params.str_or("target_path", "");
        if (tp.size() > 5 && tp.substr(tp.size() - 5) == ".json") sidecar_rel = tp;
    }
    if (slug.empty() && !sidecar_rel.empty()) {
        size_t sl = sidecar_rel.find_last_of("/\\");
        std::string base = (sl == std::string::npos) ? sidecar_rel : sidecar_rel.substr(sl + 1);
        size_t dot = base.find('.');
        if (dot != std::string::npos) base.erase(dot);
        slug = wbmd6_sanitize_stem(base);
    }
    if (slug.empty()) slug = "hellknight_glory_front";
    if (sidecar_rel.empty()) sidecar_rel = ".studio/deep_tune/choreo/" + slug + ".choreo.json";

    ChoreoSidecar sc;
    init_default_choreo(sc, slug);

    std::string sidecar_abs = wbmd6_join_path(mod_dir, sidecar_rel);
    std::string existing_txt;
    JsonVal existing_j;
    if (wbmd6_file_exists(sidecar_abs) && wbmd6_read_text(sidecar_abs, existing_txt) && json_parse(existing_txt.c_str(), existing_j)) {
        merge_json_into_choreo(existing_j, sc);
    }
    if (const JsonVal *sub = params.get("sidecar_doc"); sub && sub->is_obj()) merge_json_into_choreo(*sub, sc);
    if (const JsonVal *sub = params.get("params"); sub && sub->is_obj()) merge_json_into_choreo(*sub, sc);
    merge_json_into_choreo(params, sc);

    bool enforce_gate = (action == "validate_sync" || action == "compile" || action == "bake_pose_preview");
    ChoreoValidation val = validate_choreo(sc, enforce_gate ? diags : nullptr, sidecar_rel);
    std::string decl_rel = "decls/syncinteractions/" + sc.slug + ".decl";
    std::string decl_txt = build_syncinteractions_decl_text(sc, salt);

    if (action == "save_sidecar" || action == "compile" || action == "bake_pose_preview") {
        write_text_file_direct(sidecar_abs, json_stringify(choreo_to_json(sc), true));
    }

    if (action == "validate_sync" && !val.valid) {
        JsonVal res = JsonVal::make_obj();
        res.set("ok", JsonVal::make_bool(false));
        res.set("domain", JsonVal::make_str("choreographer"));
        res.set("action", JsonVal::make_str(action));
        res.set("slug", JsonVal::make_str(sc.slug));
        res.set("validation", validation_to_json(val, sc.num_frames));
        if (out_result_json) *out_result_json = dup_cstr(json_stringify(res, false));
        return 0;
    }

    int cst_conflicts = 0;
    if (action == "compile" || action == "bake_pose_preview") {
        if (!val.valid) {
            JsonVal res = JsonVal::make_obj();
            res.set("ok", JsonVal::make_bool(false));
            res.set("domain", JsonVal::make_str("choreographer"));
            res.set("action", JsonVal::make_str(action));
            res.set("error_code", JsonVal::make_str(val.error_codes.empty() ? "L4_SYNC_INVALID" : val.error_codes[0]));
            res.set("validation", validation_to_json(val, sc.num_frames));
            if (out_result_json) *out_result_json = dup_cstr(json_stringify(res, false));
            return 0;
        }
        if (!wbmd6_write_cooked_decl(bus_opt, mod_dir, decl_rel.c_str(), decl_txt, &cst_conflicts, diags)) {
            if (out_result_json) *out_result_json = dup_cstr("{\"ok\":false,\"error\":\"failed writing syncinteractions decl\"}");
            return 0;
        }
    }

    std::string baked_bmodel_rel;
    std::string carriers_rel;
    JsonVal editor_props = JsonVal::make_arr();
    uint32_t baked_verts = 0, baked_tris = 0;

    if (action == "bake_pose_preview") {
        int f_prev = std::clamp(sc.preview_frame, 0, std::max(1, sc.num_frames - 1));
        double lunge = std::sin((static_cast<double>(f_prev) / std::max(1, sc.num_frames - 1)) * 3.14159265);

        ObjTriMesh combined_scene;
        /* 1. Victim Demon at origin */
        if (!try_cpu_skin_md6_actor(mod_dir, sc.victim_actor, static_cast<uint32_t>(f_prev),
                                    0.0, 0.0, 0.0, sc.victim_yaw_deg, combined_scene)) {
            append_posed_humanoid_mannequin(combined_scene, 0.0, 0.0, 0.0, sc.victim_yaw_deg, 102.0, lunge, false);
        }
        /* 2. 91-joint Slayer 3P sync body at sync_origin */
        append_posed_humanoid_mannequin(combined_scene, sc.sync_origin[0], sc.sync_origin[1], sc.sync_origin[2],
                                        sc.sync_yaw_deg, 83.0, lunge, true);

        /* 3. Up to 6 choreographed companions + individual ci_editor_prop_0..N tags */
        std::string mat_logical = "mods/" + salt + "/pose_preview";
        {
            JsonVal p0 = JsonVal::make_obj();
            p0.set("tag", JsonVal::make_str("ci_editor_prop_0"));
            p0.set("role", JsonVal::make_str("slayer_tp_body_mp"));
            p0.set("model", JsonVal::make_str("meshes/" + sc.slug + "_pose_preview.bmodel"));
            JsonVal o0 = JsonVal::make_arr();
            o0.push(JsonVal::make_num(sc.sync_origin[0]));
            o0.push(JsonVal::make_num(sc.sync_origin[1]));
            o0.push(JsonVal::make_num(sc.sync_origin[2]));
            p0.set("origin", std::move(o0));
            p0.set("yaw_deg", JsonVal::make_num(sc.sync_yaw_deg));
            editor_props.push(std::move(p0));
        }

        for (size_t ci = 0; ci < sc.companions.size(); ++ci) {
            const auto &comp = sc.companions[ci];
            if (!try_cpu_skin_md6_actor(mod_dir, comp.role, static_cast<uint32_t>(f_prev),
                                        comp.offset[0], comp.offset[1], comp.offset[2], comp.yaw_deg, combined_scene)) {
                append_posed_humanoid_mannequin(combined_scene, comp.offset[0], comp.offset[1], comp.offset[2],
                                                comp.yaw_deg, 80.0, lunge * 0.5, false);
            }
            std::string prop_tag = "ci_editor_prop_" + std::to_string(ci + 1u);
            JsonVal pj = JsonVal::make_obj();
            pj.set("tag", JsonVal::make_str(prop_tag));
            pj.set("role", JsonVal::make_str(comp.role));
            pj.set("entity_def", JsonVal::make_str(comp.entity_def.empty() ? ("mods/" + salt + "/" + comp.role) : comp.entity_def));
            pj.set("model", JsonVal::make_str("meshes/" + sc.slug + "_pose_preview.bmodel"));
            JsonVal off = JsonVal::make_arr();
            off.push(JsonVal::make_num(comp.offset[0]));
            off.push(JsonVal::make_num(comp.offset[1]));
            off.push(JsonVal::make_num(comp.offset[2]));
            pj.set("origin", std::move(off));
            pj.set("yaw_deg", JsonVal::make_num(comp.yaw_deg));
            editor_props.push(std::move(pj));
        }

        std::string obj_rel = ".studio/sources/models/" + sc.slug + "_pose_preview.obj";
        baked_bmodel_rel    = "meshes/" + sc.slug + "_pose_preview.bmodel";
        if (!write_obj_and_cook_bmodel(bus_opt, mod_dir, obj_rel, baked_bmodel_rel, mat_logical, combined_scene, diags)) {
            if (out_result_json) *out_result_json = dup_cstr("{\"ok\":false,\"error\":\"failed cooking pose-baked .bmodel\"}");
            return 0;
        }
        baked_verts = static_cast<uint32_t>(combined_scene.pos.size() / 3u);
        baked_tris  = static_cast<uint32_t>(combined_scene.tri_idx.size() / 3u);

        /* Write / merge carriers.json with ci_editor_prop_0..N and companion bindings. */
        carriers_rel = "carriers.json";
        std::string carriers_abs = wbmd6_join_path(mod_dir, carriers_rel);
        JsonVal carriers_doc = JsonVal::make_obj();
        std::string ctxt;
        if (wbmd6_file_exists(carriers_abs) && wbmd6_read_text(carriers_abs, ctxt)) {
            json_parse(ctxt.c_str(), carriers_doc);
            if (!carriers_doc.is_obj()) carriers_doc = JsonVal::make_obj();
        }
        JsonVal scenes_obj = JsonVal::make_obj();
        if (const JsonVal *ex_s = carriers_doc.get("scenes"); ex_s && ex_s->is_obj()) scenes_obj = *ex_s;

        JsonVal scene_entry = JsonVal::make_obj();
        scene_entry.set("owner_entity_def", JsonVal::make_str("mods/" + salt + "/" + sc.slug + "_scene"));
        scene_entry.set("preview_bmodel", JsonVal::make_str(baked_bmodel_rel));
        scene_entry.set("preview_frame", JsonVal::make_num(f_prev));
        scene_entry.set("editor_props", editor_props);

        JsonVal comp_list = JsonVal::make_arr();
        for (size_t ci = 0; ci < sc.companions.size(); ++ci) {
            const auto &comp = sc.companions[ci];
            JsonVal ce = JsonVal::make_obj();
            ce.set("entityDef", JsonVal::make_str(comp.entity_def.empty() ? ("mods/" + salt + "/" + comp.role) : comp.entity_def));
            JsonVal o3 = JsonVal::make_arr();
            o3.push(JsonVal::make_num(comp.offset[0]));
            o3.push(JsonVal::make_num(comp.offset[1]));
            o3.push(JsonVal::make_num(comp.offset[2]));
            ce.set("origin", std::move(o3));
            ce.set("activate", JsonVal::make_bool(true));
            ce.set("bind", JsonVal::make_bool(true));
            comp_list.push(std::move(ce));
        }
        scene_entry.set("companions", std::move(comp_list));
        scenes_obj.set(sc.slug, std::move(scene_entry));
        carriers_doc.set("format", JsonVal::make_num(1));
        carriers_doc.set("scenes", std::move(scenes_obj));

        std::string carriers_serialized = json_stringify(carriers_doc, true);
        wbmd6_write_binary_transactional(bus_opt, mod_dir, carriers_rel.c_str(),
                                         reinterpret_cast<const uint8_t *>(carriers_serialized.data()),
                                         carriers_serialized.size(), diags);
    }

    auto t1 = std::chrono::steady_clock::now();
    double ms = std::chrono::duration<double, std::milli>(t1 - t0).count();

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("domain", JsonVal::make_str("choreographer"));
    res.set("action", JsonVal::make_str(action));
    res.set("slug", JsonVal::make_str(sc.slug));
    res.set("sidecar_path", JsonVal::make_str(sidecar_rel));
    res.set("decl_rel_path", JsonVal::make_str(decl_rel));
    res.set("preview_decl_text", JsonVal::make_str(decl_txt));
    res.set("cst_conflicts", JsonVal::make_num(cst_conflicts));
    res.set("sidecar", choreo_to_json(sc));
    res.set("validation", validation_to_json(val, sc.num_frames));
    res.set("pip_camera", compute_pip_camera_json(sc));
    if (!baked_bmodel_rel.empty()) {
        res.set("pose_baked_bmodel_rel", JsonVal::make_str(baked_bmodel_rel));
        res.set("carriers_rel_path", JsonVal::make_str(carriers_rel));
        res.set("baked_vertex_count", JsonVal::make_num(baked_verts));
        res.set("baked_triangle_count", JsonVal::make_num(baked_tris));
        res.set("editor_props", std::move(editor_props));
    }
    res.set("elapsed_ms", JsonVal::make_num(ms));

    if (out_result_json) *out_result_json = dup_cstr(json_stringify(res, false));
    return 1;
}
