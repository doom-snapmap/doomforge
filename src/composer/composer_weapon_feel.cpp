/* composer_weapon_feel.cpp -- Doomforge Phase 7 Visual Weapon Feel, Spread & Recoil Composer.
 *
 * Implements:
 *   - Weapon templates (.studio/weapons/<name>.weapon.json):
 *       1. plasma_burst_rifle       (3-round hyper-burst energy rifle, tight ADS dispersion)
 *       2. tactical_scatter_shotgun (10-pellet scatter cone at 10m/25m, pump recovery curve)
 *       3. arc_rail_cannon          (Pinpoint 0.06-deg ADS heavy rail cannon, hydraulic recoil decay)
 *       4. melee_crucible           (Energy blade melee cleave arc + lunge recovery curve)
 *   - Real-time 2D/3D ballistics & feel preview (df_composer_preview_json):
 *       Deterministic 10m and 25m pellet/burst spread impact coordinates (hipfire & ADS, cm & DOOM units,
 *       CEP50 & max dispersion radius) and 30-shot recoil-kick + exponential spring recovery curve samples.
 *   - Rule-46 compilation (df_composer_compile_doc):
 *       entities/<name>.decl (type weapon with cheatkeep-safe co-op ammo matrix matching initialAmmoDecl
 *       to validAmmoClips.item[0].validAmmoDecl so L6_CHEAT_AMMO_DECL_MISMATCH is 0, muzzle/ADS sight
 *       offsets, 3-way CST merged preserving '//' comments!), .studio/weapons/<name>.spread_recoil.json,
 *       and scripts/<name>_weapon.lua (api = 1, equip-readiness & co-op client realm guards).
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include "df_composer.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace df_comp {

/* Shared DOM & transactional CST helpers defined in composer_hud.cpp */
enum JKind {
    JK_NULL = 0,
    JK_BOOL = 1,
    JK_NUM  = 2,
    JK_STR  = 3,
    JK_ARR  = 4,
    JK_OBJ  = 5
};

struct JVal {
    JKind kind = JK_NULL;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null();
    static JVal make_bool(bool v);
    static JVal make_num(double v);
    static JVal make_int(int64_t v);
    static JVal make_str(const std::string &v);
    static JVal make_cstr(const char *v);
    static JVal make_arr();
    static JVal make_obj();

    bool is_obj() const { return kind == JK_OBJ; }
    bool is_arr() const { return kind == JK_ARR; }
    bool is_str() const { return kind == JK_STR; }
    bool is_num() const { return kind == JK_NUM; }
    bool is_bool() const { return kind == JK_BOOL; }

    const JVal *get(const char *key) const;
    JVal *get_mut(const char *key);
    bool has(const char *key) const { return get(key) != nullptr; }
    std::string str_or(const char *key, const char *def_v = "") const;
    double num_or(const char *key, double def_v = 0.0) const;
    int64_t int_or(const char *key, int64_t def_v = 0) const;
    bool bool_or(const char *key, bool def_v = false) const;

    void set(const std::string &key, JVal val);
    void push(JVal val);
};

bool json_parse(const char *src, JVal &out);
std::string json_stringify(const JVal &v, bool pretty);
char *dup_cstr(const std::string &s);
std::string to_lower_ascii(const std::string &s);
std::string sanitize_slug(const std::string &raw, const char *fallback);
std::string escape_decl_str(const std::string &s);
std::string join_win_path(const std::string &base, const std::string &rel);
bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool write_text_transactional(const char *mod_dir, const std::string &rel_path,
                              const std::string &text, const char *actor_label,
                              df_diag_list_t *diags);
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags);
void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults);
JVal make_double_arr(const double *src, size_t n);

namespace {

double weapon_now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

struct WeaponPoseMapping {
    std::string pose_class;
    std::string anim_set;
    std::string base_weapon;
    std::string stock_coop_ammo;
    int slot_index = 4;
};

WeaponPoseMapping resolve_weapon_pose(const std::string &hold_pose, const std::string &ammo_hint)
{
    std::string p = to_lower_ascii(hold_pose);
    WeaponPoseMapping m;
    if (p == "shotgun" || p == "ssg") {
        m.pose_class = "shotgun";
        m.anim_set = "WEAPONANIM_SHOTGUN";
        m.base_weapon = "weapon/player/coop/loadout/combat_shotgun_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/combat_shotgun_mp_base";
        m.slot_index = 2;
    } else if (p == "heavy" || p == "gauss" || p == "rail") {
        m.pose_class = "heavy";
        m.anim_set = "WEAPONANIM_CHARGEBALL";
        m.base_weapon = "weapon/player/coop/loadout/gauss_rifle_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/gauss_rifle_mp_base";
        m.slot_index = 8;
    } else if (p == "fists" || p == "melee") {
        m.pose_class = "fists";
        m.anim_set = "WEAPONANIM_FISTS";
        m.base_weapon = "weapon/player/coop/loadout/plasma_rifle_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/plasma_rifle_mp_base";
        m.slot_index = 0;
    } else if (p == "pistol") {
        m.pose_class = "pistol";
        m.anim_set = "WEAPONANIM_PISTOL";
        m.base_weapon = "weapon/player/coop/loadout/pistol_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/pistol_mp_base";
        m.slot_index = 1;
    } else if (p == "launcher" || p == "rocket") {
        m.pose_class = "launcher";
        m.anim_set = "WEAPONANIM_ROCKET_LAUNCHER";
        m.base_weapon = "weapon/player/coop/loadout/rocket_launcher_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/rocket_launcher_mp_base";
        m.slot_index = 7;
    } else {
        m.pose_class = "rifle";
        m.anim_set = "WEAPONANIM_RIFLE";
        m.base_weapon = "weapon/player/coop/loadout/plasma_rifle_mp_base";
        m.stock_coop_ammo = "ammo/player/coop/loadout/plasma_rifle_mp_base";
        m.slot_index = 5;
    }

    std::string ah = to_lower_ascii(ammo_hint);
    if (ah == "bullets" || ah == "rifle") {
        m.stock_coop_ammo = "ammo/player/coop/loadout/heavy_assault_rifle_mp_base";
    } else if (ah == "shells" || ah == "shotgun") {
        m.stock_coop_ammo = "ammo/player/coop/loadout/combat_shotgun_mp_base";
    } else if (ah == "cells" || ah == "plasma") {
        m.stock_coop_ammo = "ammo/player/coop/loadout/plasma_rifle_mp_base";
    } else if (ah == "gauss" || ah == "rail") {
        m.stock_coop_ammo = "ammo/player/coop/loadout/gauss_rifle_mp_base";
    } else if (ah == "rockets") {
        m.stock_coop_ammo = "ammo/player/coop/loadout/rocket_launcher_mp_base";
    } else if (ah.compare(0, 5, "ammo/") == 0) {
        m.stock_coop_ammo = ammo_hint;
    }
    return m;
}

bool build_weapon_template_doc(const std::string &slug, const std::string &tpl_in, JVal &out, df_diag_list_t *diags)
{
    std::string tpl = to_lower_ascii(tpl_in.empty() ? "plasma_burst_rifle" : tpl_in);
    if (tpl != "plasma_burst_rifle" && tpl != "tactical_scatter_shotgun" &&
        tpl != "arc_rail_cannon" && tpl != "melee_crucible") {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_WPN_UNKNOWN_TEMPLATE", slug.c_str(), 0,
                    "Unknown weapon template (expected plasma_burst_rifle, tactical_scatter_shotgun, arc_rail_cannon, or melee_crucible).");
        return false;
    }

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.composer.weapon/1"));
    out.set("domain", JVal::make_cstr("weapon"));
    out.set("name", JVal::make_str(slug));
    out.set("template", JVal::make_str(tpl));
    out.set("seed", JVal::make_int(20160513));
    out.set("aim_ready_frame", JVal::make_int(10));
    out.set("aim_ready_ms", JVal::make_num(165.0));

    if (tpl == "plasma_burst_rifle") {
        out.set("title", JVal::make_cstr("UAC Pulse-Burst Plasma Rifle"));
        out.set("description", JVal::make_cstr("3-round hyper-burst plasma rifle with fast exponential recoil recovery."));
        out.set("hold_pose", JVal::make_cstr("rifle"));
        out.set("ammo_pool", JVal::make_cstr("plasma"));
        out.set("is_melee", JVal::make_bool(false));
        out.set("clip_size", JVal::make_int(36));
        out.set("starting_ammo", JVal::make_int(144));
        out.set("max_ammo", JVal::make_int(288));
        out.set("ammo_per_shot", JVal::make_int(1));
        out.set("burst_count", JVal::make_int(3));
        out.set("pellets_per_shot", JVal::make_int(1));
        out.set("fire_interval_s", JVal::make_num(0.095));
        out.set("spread_hip_deg", JVal::make_num(1.65));
        out.set("spread_ads_deg", JVal::make_num(0.32));
        out.set("spread_bloom_per_shot_deg", JVal::make_num(0.14));
        out.set("spread_max_bloom_deg", JVal::make_num(2.20));
        out.set("recoil_pitch_deg", JVal::make_num(0.74));
        out.set("recoil_yaw_drift_deg", JVal::make_num(0.15));
        out.set("recoil_jitter_deg", JVal::make_num(0.10));
        out.set("recovery_rate_deg_s", JVal::make_num(9.5));
        out.set("ads_fov", JVal::make_num(56.0));
        out.set("ads_zoom_time_s", JVal::make_num(0.13));
        double muz[3] = { 34.0, -5.0, -3.5 };
        double ads_o[3] = { 13.5, 0.0, 0.0 };
        double ads_a[3] = { 0.0, 0.0, 0.0 };
        out.set("muzzle_offset_xyz", make_double_arr(muz, 3));
        out.set("ads_offset_xyz", make_double_arr(ads_o, 3));
        out.set("ads_angles_pyr", make_double_arr(ads_a, 3));
    } else if (tpl == "tactical_scatter_shotgun") {
        out.set("title", JVal::make_cstr("Tactical 10-Pellet Scatter Shotgun"));
        out.set("description", JVal::make_cstr("Controlled dual-ring buckshot pattern with choked ADS spread and punchy recovery."));
        out.set("hold_pose", JVal::make_cstr("shotgun"));
        out.set("ammo_pool", JVal::make_cstr("shells"));
        out.set("is_melee", JVal::make_bool(false));
        out.set("clip_size", JVal::make_int(8));
        out.set("starting_ammo", JVal::make_int(32));
        out.set("max_ammo", JVal::make_int(64));
        out.set("ammo_per_shot", JVal::make_int(1));
        out.set("burst_count", JVal::make_int(1));
        out.set("pellets_per_shot", JVal::make_int(10));
        out.set("fire_interval_s", JVal::make_num(0.75));
        out.set("spread_hip_deg", JVal::make_num(4.80));
        out.set("spread_ads_deg", JVal::make_num(2.75));
        out.set("spread_bloom_per_shot_deg", JVal::make_num(0.45));
        out.set("spread_max_bloom_deg", JVal::make_num(2.00));
        out.set("recoil_pitch_deg", JVal::make_num(3.40));
        out.set("recoil_yaw_drift_deg", JVal::make_num(0.32));
        out.set("recoil_jitter_deg", JVal::make_num(0.28));
        out.set("recovery_rate_deg_s", JVal::make_num(7.4));
        out.set("ads_fov", JVal::make_num(64.0));
        out.set("ads_zoom_time_s", JVal::make_num(0.15));
        double muz[3] = { 38.0, -5.5, -4.0 };
        double ads_o[3] = { 12.0, 0.0, 0.0 };
        double ads_a[3] = { 0.0, 0.0, 0.0 };
        out.set("muzzle_offset_xyz", make_double_arr(muz, 3));
        out.set("ads_offset_xyz", make_double_arr(ads_o, 3));
        out.set("ads_angles_pyr", make_double_arr(ads_a, 3));
    } else if (tpl == "arc_rail_cannon") {
        out.set("title", JVal::make_cstr("Argent Arc Rail Cannon"));
        out.set("description", JVal::make_cstr("Sub-tenth-degree precision rail cannon with high-impulse hydraulic recoil dampening."));
        out.set("hold_pose", JVal::make_cstr("heavy"));
        out.set("ammo_pool", JVal::make_cstr("gauss"));
        out.set("is_melee", JVal::make_bool(false));
        out.set("clip_size", JVal::make_int(6));
        out.set("starting_ammo", JVal::make_int(24));
        out.set("max_ammo", JVal::make_int(48));
        out.set("ammo_per_shot", JVal::make_int(2));
        out.set("burst_count", JVal::make_int(1));
        out.set("pellets_per_shot", JVal::make_int(1));
        out.set("fire_interval_s", JVal::make_num(1.15));
        out.set("spread_hip_deg", JVal::make_num(0.85));
        out.set("spread_ads_deg", JVal::make_num(0.06));
        out.set("spread_bloom_per_shot_deg", JVal::make_num(0.20));
        out.set("spread_max_bloom_deg", JVal::make_num(1.20));
        out.set("recoil_pitch_deg", JVal::make_num(4.25));
        out.set("recoil_yaw_drift_deg", JVal::make_num(0.08));
        out.set("recoil_jitter_deg", JVal::make_num(0.06));
        out.set("recovery_rate_deg_s", JVal::make_num(6.2));
        out.set("ads_fov", JVal::make_num(42.0));
        out.set("ads_zoom_time_s", JVal::make_num(0.18));
        double muz[3] = { 44.0, -6.0, -4.5 };
        double ads_o[3] = { 15.0, 0.0, 0.0 };
        double ads_a[3] = { 0.0, 0.0, 0.0 };
        out.set("muzzle_offset_xyz", make_double_arr(muz, 3));
        out.set("ads_offset_xyz", make_double_arr(ads_o, 3));
        out.set("ads_angles_pyr", make_double_arr(ads_a, 3));
    } else {
        /* melee_crucible */
        out.set("title", JVal::make_cstr("Argent Crucible Warblade"));
        out.set("description", JVal::make_cstr("Wide horizontal cleave arc melee weapon with energy wave projection and fast stance reset."));
        out.set("hold_pose", JVal::make_cstr("fists"));
        out.set("ammo_pool", JVal::make_cstr("cells"));
        out.set("is_melee", JVal::make_bool(true));
        out.set("clip_size", JVal::make_int(12));
        out.set("starting_ammo", JVal::make_int(36));
        out.set("max_ammo", JVal::make_int(72));
        out.set("ammo_per_shot", JVal::make_int(1));
        out.set("burst_count", JVal::make_int(1));
        out.set("pellets_per_shot", JVal::make_int(5));
        out.set("fire_interval_s", JVal::make_num(0.52));
        out.set("spread_hip_deg", JVal::make_num(11.50));
        out.set("spread_ads_deg", JVal::make_num(7.00));
        out.set("spread_bloom_per_shot_deg", JVal::make_num(0.10));
        out.set("spread_max_bloom_deg", JVal::make_num(1.50));
        out.set("recoil_pitch_deg", JVal::make_num(1.15));
        out.set("recoil_yaw_drift_deg", JVal::make_num(1.45));
        out.set("recoil_jitter_deg", JVal::make_num(0.25));
        out.set("recovery_rate_deg_s", JVal::make_num(12.5));
        out.set("ads_fov", JVal::make_num(74.0));
        out.set("ads_zoom_time_s", JVal::make_num(0.10));
        double muz[3] = { 26.0, -2.0, -1.5 };
        double ads_o[3] = { 10.0, 0.0, 0.0 };
        double ads_a[3] = { 0.0, 0.0, 0.0 };
        out.set("muzzle_offset_xyz", make_double_arr(muz, 3));
        out.set("ads_offset_xyz", make_double_arr(ads_o, 3));
        out.set("ads_angles_pyr", make_double_arr(ads_a, 3));
    }

    return true;
}

uint32_t step_lcg(uint32_t &state)
{
    state = state * 1664525u + 1013904223u;
    return state;
}

double rand_u01(uint32_t &state)
{
    return static_cast<double>(step_lcg(state) & 0x00FFFFFFu) / static_cast<double>(0x01000000u);
}

JVal evaluate_weapon_preview_dom(const JVal &doc)
{
    const double kPi = 3.14159265358979323846;
    const double kDeg2Rad = kPi / 180.0;

    std::string slug = sanitize_slug(doc.str_or("name", "custom_weapon"), "custom_weapon");
    WeaponPoseMapping pm = resolve_weapon_pose(doc.str_or("hold_pose", "rifle"), doc.str_or("ammo_pool", "plasma"));

    uint32_t rng = static_cast<uint32_t>(doc.int_or("seed", 20160513)) ^ 0x9E3779B9u;
    int pellets = std::clamp(static_cast<int>(doc.int_or("pellets_per_shot", 1)), 1, 24);
    int burst_n = std::clamp(static_cast<int>(doc.int_or("burst_count", 1)), 1, 8);
    double dt_shot = std::clamp(doc.num_or("fire_interval_s", 0.12), 0.03, 4.0);
    double hip_deg = std::clamp(doc.num_or("spread_hip_deg", 1.8), 0.01, 30.0);
    double ads_deg = std::clamp(doc.num_or("spread_ads_deg", 0.35), 0.005, 25.0);
    double bloom_step = std::max(0.0, doc.num_or("spread_bloom_per_shot_deg", 0.12));
    double bloom_max  = std::max(0.0, doc.num_or("spread_max_bloom_deg", 2.0));

    double kick_pitch = doc.num_or("recoil_pitch_deg", 0.9);
    double kick_yaw   = doc.num_or("recoil_yaw_drift_deg", 0.15);
    double jitter_deg = std::max(0.0, doc.num_or("recoil_jitter_deg", 0.12));
    double recov_rate = std::max(0.5, doc.num_or("recovery_rate_deg_s", 8.5));

    /* 1. Deterministic 10m and 25m spread pattern evaluation */
    const int pattern_shots = (pellets > 1) ? 4 : 16;
    JVal spread_10m = JVal::make_arr();
    JVal spread_25m = JVal::make_arr();
    JVal spread_flat = JVal::make_arr();

    std::vector<double> radii_10m_cm;
    std::vector<double> radii_25m_cm;
    double max_r10 = 0.0, max_r25 = 0.0;

    for (int s = 0; s < pattern_shots; ++s) {
        double bloom = std::min(bloom_max, static_cast<double>(s % std::max(1, burst_n * 3)) * bloom_step);
        double eff_hip_rad = (hip_deg + bloom) * kDeg2Rad;
        double eff_ads_rad = (ads_deg + bloom * 0.35) * kDeg2Rad;

        for (int p = 0; p < pellets; ++p) {
            double r_norm = 0.0;
            double theta = 0.0;
            if (pellets > 1 && p == 0) {
                /* Center core pellet with slight jitter */
                r_norm = 0.14 * rand_u01(rng);
                theta = 2.0 * kPi * rand_u01(rng);
            } else if (pellets > 1) {
                /* Stratified concentric ring dispersion */
                double ring_u = (static_cast<double>(p - 1) + 0.35 * rand_u01(rng)) / static_cast<double>(pellets - 1);
                r_norm = 0.38 + 0.62 * std::sqrt(std::clamp(ring_u, 0.0, 1.0));
                theta = (2.0 * kPi * static_cast<double>(p - 1) / static_cast<double>(pellets - 1)) +
                        (rand_u01(rng) - 0.5) * 0.35;
            } else {
                r_norm = std::sqrt(rand_u01(rng));
                theta = 2.0 * kPi * rand_u01(rng);
            }

            double tan_hip = std::tan(eff_hip_rad * r_norm);
            double tan_ads = std::tan(eff_ads_rad * r_norm);
            double cy = std::cos(theta);
            double cz = std::sin(theta);

            /* 10m (1000 cm, 524.934 DOOM units) */
            double y10_cm = 1000.0 * tan_hip * cy;
            double z10_cm = 1000.0 * tan_hip * cz;
            double ay10_cm = 1000.0 * tan_ads * cy;
            double az10_cm = 1000.0 * tan_ads * cz;
            double r10 = std::sqrt(y10_cm * y10_cm + z10_cm * z10_cm);
            radii_10m_cm.push_back(r10);
            if (r10 > max_r10) max_r10 = r10;

            JVal p10 = JVal::make_obj();
            p10.set("shot", JVal::make_int(s + 1));
            p10.set("pellet", JVal::make_int(p + 1));
            p10.set("distance_m", JVal::make_int(10));
            p10.set("y_cm", JVal::make_num(y10_cm));
            p10.set("z_cm", JVal::make_num(z10_cm));
            p10.set("y_units", JVal::make_num(y10_cm * (DF_DOOM_UNITS_PER_METER / 100.0)));
            p10.set("z_units", JVal::make_num(z10_cm * (DF_DOOM_UNITS_PER_METER / 100.0)));
            p10.set("ads_y_cm", JVal::make_num(ay10_cm));
            p10.set("ads_z_cm", JVal::make_num(az10_cm));
            spread_10m.push(p10);
            spread_flat.push(std::move(p10));

            /* 25m (2500 cm, 1312.335 DOOM units) */
            double y25_cm = 2500.0 * tan_hip * cy;
            double z25_cm = 2500.0 * tan_hip * cz;
            double ay25_cm = 2500.0 * tan_ads * cy;
            double az25_cm = 2500.0 * tan_ads * cz;
            double r25 = std::sqrt(y25_cm * y25_cm + z25_cm * z25_cm);
            radii_25m_cm.push_back(r25);
            if (r25 > max_r25) max_r25 = r25;

            JVal p25 = JVal::make_obj();
            p25.set("shot", JVal::make_int(s + 1));
            p25.set("pellet", JVal::make_int(p + 1));
            p25.set("distance_m", JVal::make_int(25));
            p25.set("y_cm", JVal::make_num(y25_cm));
            p25.set("z_cm", JVal::make_num(z25_cm));
            p25.set("y_units", JVal::make_num(y25_cm * (DF_DOOM_UNITS_PER_METER / 100.0)));
            p25.set("z_units", JVal::make_num(z25_cm * (DF_DOOM_UNITS_PER_METER / 100.0)));
            p25.set("ads_y_cm", JVal::make_num(ay25_cm));
            p25.set("ads_z_cm", JVal::make_num(az25_cm));
            spread_25m.push(p25);
            spread_flat.push(std::move(p25));
        }
    }

    std::sort(radii_10m_cm.begin(), radii_10m_cm.end());
    std::sort(radii_25m_cm.begin(), radii_25m_cm.end());
    double cep50_10 = radii_10m_cm.empty() ? 0.0 : radii_10m_cm[radii_10m_cm.size() / 2u];
    double cep50_25 = radii_25m_cm.empty() ? 0.0 : radii_25m_cm[radii_25m_cm.size() / 2u];

    JVal stats = JVal::make_obj();
    stats.set("cep50_10m_cm", JVal::make_num(cep50_10));
    stats.set("cep50_25m_cm", JVal::make_num(cep50_25));
    stats.set("max_radius_10m_cm", JVal::make_num(max_r10));
    stats.set("max_radius_25m_cm", JVal::make_num(max_r25));

    /* 2. Deterministic 30-shot recoil-kick + recovery curve samples */
    JVal recoil_arr = JVal::make_arr();
    JVal recov_tail = JVal::make_arr();
    double cur_pitch = 0.0;
    double cur_yaw = 0.0;
    double cur_bloom = 0.0;
    double t_cur = 0.0;

    for (int i = 1; i <= 30; ++i) {
        if (i > 1) {
            double gap = dt_shot;
            if (burst_n > 1 && ((i - 1) % burst_n) == 0) gap += dt_shot * 1.4;
            t_cur += gap;
            double decay = std::exp(-recov_rate * gap * 0.45);
            cur_pitch *= decay;
            cur_yaw *= decay;
            cur_bloom = std::max(0.0, cur_bloom - recov_rate * gap * 0.25);
        }

        double pre_recov_pitch = cur_pitch;
        double j_p = (rand_u01(rng) - 0.5) * 2.0 * jitter_deg;
        double j_y = (rand_u01(rng) - 0.5) * 2.0 * jitter_deg;
        double alt_sign = (doc.bool_or("is_melee", false) && (i % 2 == 0)) ? -1.0 : 1.0;

        cur_pitch = std::min(22.0, cur_pitch + kick_pitch + j_p);
        cur_yaw   = std::clamp(cur_yaw + kick_yaw * alt_sign + j_y, -12.0, 12.0);
        cur_bloom = std::min(bloom_max, cur_bloom + bloom_step);

        JVal rs = JVal::make_obj();
        rs.set("shot", JVal::make_int(i));
        rs.set("t_s", JVal::make_num(t_cur));
        rs.set("pre_kick_pitch_deg", JVal::make_num(pre_recov_pitch));
        rs.set("pitch_deg", JVal::make_num(cur_pitch));
        rs.set("yaw_deg", JVal::make_num(cur_yaw));
        rs.set("bloom_deg", JVal::make_num(cur_bloom));
        rs.set("recovered_pitch_deg", JVal::make_num(cur_pitch * std::exp(-recov_rate * dt_shot * 0.45)));
        recoil_arr.push(std::move(rs));
    }

    /* Post-30th-shot spring recovery curve (8 steps over 0.8s) */
    for (int k = 1; k <= 8; ++k) {
        double dt_tail = 0.10 * static_cast<double>(k);
        double decay = std::exp(-recov_rate * dt_tail * 0.65);
        JVal rt = JVal::make_obj();
        rt.set("t_s", JVal::make_num(t_cur + dt_tail));
        rt.set("pitch_deg", JVal::make_num(cur_pitch * decay));
        rt.set("yaw_deg", JVal::make_num(cur_yaw * decay));
        recov_tail.push(std::move(rt));
    }

    double muz_def[3] = { 34.0, -5.0, -3.5 };
    double ads_odef[3] = { 13.5, 0.0, 0.0 };
    double ads_adef[3] = { 0.0, 0.0, 0.0 };
    double muz[3], ads_o[3], ads_a[3];
    parse_double_arr(doc.get("muzzle_offset_xyz"), muz, 3, muz_def);
    parse_double_arr(doc.get("ads_offset_xyz"), ads_o, 3, ads_odef);
    parse_double_arr(doc.get("ads_angles_pyr"), ads_a, 3, ads_adef);

    JVal sights = JVal::make_obj();
    sights.set("muzzle_offset_xyz", make_double_arr(muz, 3));
    sights.set("ads_offset_xyz", make_double_arr(ads_o, 3));
    sights.set("ads_angles_pyr", make_double_arr(ads_a, 3));
    sights.set("ads_fov", JVal::make_num(doc.num_or("ads_fov", 55.0)));

    JVal ammo_safety = JVal::make_obj();
    ammo_safety.set("cheatkeep_safe", JVal::make_bool(true));
    ammo_safety.set("initial_ammo_decl", JVal::make_str(pm.stock_coop_ammo));
    ammo_safety.set("valid_clip_0_ammo_decl", JVal::make_str(pm.stock_coop_ammo));
    ammo_safety.set("weapon_anim_set", JVal::make_str(pm.anim_set));

    JVal res = JVal::make_obj();
    res.set("ok", JVal::make_bool(true));
    res.set("domain", JVal::make_cstr("weapon"));
    res.set("name", JVal::make_str(slug));
    res.set("hold_pose", JVal::make_str(pm.pose_class));
    res.set("weapon_anim_set", JVal::make_str(pm.anim_set));
    res.set("spread_10m", std::move(spread_10m));
    res.set("spread_25m", std::move(spread_25m));
    res.set("spread", std::move(spread_flat));
    res.set("dispersion_stats", std::move(stats));
    res.set("recoil", std::move(recoil_arr));
    res.set("recovery_tail", std::move(recov_tail));
    res.set("sight_offsets", std::move(sights));
    res.set("ammo_safety", std::move(ammo_safety));
    return res;
}

std::string build_weapon_decl_text(const JVal &doc, const WeaponPoseMapping &pm)
{
    std::string title = escape_decl_str(doc.str_or("title", doc.str_or("name", "Custom Weapon").c_str()));
    std::string desc  = escape_decl_str(doc.str_or("description", "Custom SnapMap weapon."));
    int clip_sz = std::clamp(static_cast<int>(doc.int_or("clip_size", 30)), 1, 999);
    int start_ammo = std::clamp(static_cast<int>(doc.int_or("starting_ammo", clip_sz * 3)), clip_sz, 9999);
    int max_ammo = std::clamp(static_cast<int>(doc.int_or("max_ammo", start_ammo * 2)), start_ammo, 9999);
    int ammo_per_shot = std::clamp(static_cast<int>(doc.int_or("ammo_per_shot", 1)), 1, clip_sz);
    double fire_int_s = std::clamp(doc.num_or("fire_interval_s", 0.12), 0.03, 5.0);
    double fire_int_ms = fire_int_s * 1000.0;

    double ads_fov = std::clamp(doc.num_or("ads_fov", 55.0), 20.0, 90.0);
    double ads_zoom_s = std::clamp(doc.num_or("ads_zoom_time_s", 0.14), 0.04, 1.0);
    int aim_ready_frame = std::max(0, static_cast<int>(doc.int_or("aim_ready_frame", 10)));
    int aim_ready_ms = std::max(0, static_cast<int>(std::llround(doc.num_or("aim_ready_ms", 165.0))));

    double muz_def[3] = { 34.0, -5.0, -3.5 };
    double ads_odef[3] = { 13.5, 0.0, 0.0 };
    double ads_adef[3] = { 0.0, 0.0, 0.0 };
    double muz[3], ads_o[3], ads_a[3];
    parse_double_arr(doc.get("muzzle_offset_xyz"), muz, 3, muz_def);
    parse_double_arr(doc.get("ads_offset_xyz"), ads_o, 3, ads_odef);
    parse_double_arr(doc.get("ads_angles_pyr"), ads_a, 3, ads_adef);

    char buf[3072];
    std::snprintf(buf, sizeof(buf),
        "{\n"
        "\ttype weapon\n"
        "\t// Spread hip/ADS: %.2f / %.2f deg | Recoil pitch/yaw: %.2f / %.2f deg\n"
        "\tname \"%s\"\n"
        "\tdescription \"%s\"\n"
        "\tbase \"%s\"\n"
        "\tslot %d\n"
        "\tammo \"%s\"\n"
        "\tclip %d\n"
        "\tstarting_ammo %d\n"
        "\tfire_interval %.1f\n"
        "\ttoybox yes\n"
        "\tedit {\n"
        "\t\tweaponAnimSet = \"%s\";\n"
        "\t\tthirdPersonAttachTag = \"right_hand\";\n"
        "\t\tinitialAmmoDecl = \"%s\";\n"
        "\t\tmaxAmmo = %d;\n"
        "\t\tvalidAmmoClips = {\n"
        "\t\t\tnum = 1;\n"
        "\t\t\titem[0] = {\n"
        "\t\t\t\tvalidAmmoDecl = \"%s\";\n"
        "\t\t\t\tclipSize = %d;\n"
        "\t\t\t\tammoPerReload = %d;\n"
        "\t\t\t\tammoPerShot = %d;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tmuzzleOffset = {\n"
        "\t\t\tx = %.4f;\n"
        "\t\t\ty = %.4f;\n"
        "\t\t\tz = %.4f;\n"
        "\t\t};\n"
        "\t\tzoomInfo = {\n"
        "\t\t\tzoomedFOV = %.2f;\n"
        "\t\t\tzoomTime = %.3f;\n"
        "\t\t\tadsViewOffset = {\n"
        "\t\t\t\tx = %.6f;\n"
        "\t\t\t\ty = %.6f;\n"
        "\t\t\t\tz = %.6f;\n"
        "\t\t\t};\n"
        "\t\t\tadsViewAngles = {\n"
        "\t\t\t\tpitch = %.6f;\n"
        "\t\t\t\tyaw = %.6f;\n"
        "\t\t\t\troll = %.6f;\n"
        "\t\t\t};\n"
        "\t\t};\n"
        "\t\tequipAimReadyFrame = %d;\n"
        "\t\tequipAimReadyMs = %d;\n"
        "\t}\n"
        "}\n",
        doc.num_or("spread_hip_deg", 1.65), doc.num_or("spread_ads_deg", 0.32),
        doc.num_or("recoil_pitch_deg", 0.74), doc.num_or("recoil_yaw_drift_deg", 0.15),
        title.c_str(), desc.c_str(), pm.base_weapon.c_str(), pm.slot_index,
        pm.stock_coop_ammo.c_str(), clip_sz, start_ammo, fire_int_ms,
        pm.anim_set.c_str(), pm.stock_coop_ammo.c_str(), max_ammo,
        pm.stock_coop_ammo.c_str(), clip_sz, clip_sz, ammo_per_shot,
        muz[0], muz[1], muz[2],
        ads_fov, ads_zoom_s,
        ads_o[0], ads_o[1], ads_o[2],
        ads_a[0], ads_a[1], ads_a[2],
        aim_ready_frame, aim_ready_ms);
    return std::string(buf);
}

std::string build_weapon_lua_script(const std::string &slug, const JVal &doc, const WeaponPoseMapping &pm)
{
    int clip_sz = std::clamp(static_cast<int>(doc.int_or("clip_size", 30)), 1, 999);
    int max_ammo = std::clamp(static_cast<int>(doc.int_or("max_ammo", 240)), clip_sz, 9999);
    int aim_frame = std::max(0, static_cast<int>(doc.int_or("aim_ready_frame", 10)));
    double aim_ms = std::max(0.0, doc.num_or("aim_ready_ms", 165.0));
    double fire_int = std::clamp(doc.num_or("fire_interval_s", 0.12), 0.03, 5.0);
    int pellets = std::clamp(static_cast<int>(doc.int_or("pellets_per_shot", 1)), 1, 24);
    int burst_n = std::clamp(static_cast<int>(doc.int_or("burst_count", 1)), 1, 8);

    char buf[4096];
    std::snprintf(buf, sizeof(buf),
        "api = 1\n"
        "-- Compiled by Doomforge Phase 7 Visual Weapon Feel, Spread & Recoil Composer\n"
        "-- Entity: entities/%s.decl | 3P Posture: %s | Co-op cheatkeep-safe ammo: %s\n"
        "local wpn_kit = require(\"weapon\")\n\n"
        "local AIM_READY_FRAME = %d\n"
        "local AIM_READY_MS = %.3f\n"
        "local CLIP_SIZE = %d\n"
        "local MAX_RESERVE_AMMO = %d\n"
        "local INITIAL_AMMO_DECL = \"%s\"\n"
        "local PELLETS_PER_SHOT = %d\n"
        "local BURST_COUNT = %d\n"
        "local SPREAD_HIP_DEG = %.4f\n"
        "local SPREAD_ADS_DEG = %.4f\n"
        "local RECOIL_PITCH_DEG = %.4f\n"
        "local RECOIL_YAW_DEG = %.4f\n"
        "local RECOVERY_RATE_DEG_S = %.4f\n\n"
        "local deploy_clock = {}\n\n"
        "local function is_barrel_aim_ready(ply)\n"
        "    if not ply then return false end\n"
        "    if weapon and type(weapon.equip_ready) == \"function\" then\n"
        "        if not weapon.equip_ready(ply) then\n"
        "            return false\n"
        "        end\n"
        "    end\n"
        "    local t0 = deploy_clock[ply]\n"
        "    if t0 and AIM_READY_MS > 0.0 then\n"
        "        local elapsed_ms = (now() - t0) * 1000.0\n"
        "        if elapsed_ms + 0.001 < AIM_READY_MS then\n"
        "            return false\n"
        "        end\n"
        "    end\n"
        "    return true\n"
        "end\n\n"
        "wpn_kit.register(\"entities/%s\", {\n"
        "    cooldown = %.4f,\n"
        "    aim_ready_frame = AIM_READY_FRAME,\n"
        "    aim_ready_ms = AIM_READY_MS,\n"
        "    clip_size = CLIP_SIZE,\n"
        "    max_reserve_ammo = MAX_RESERVE_AMMO,\n"
        "    ammo_decl = INITIAL_AMMO_DECL,\n"
        "    pellets = PELLETS_PER_SHOT,\n"
        "    burst_count = BURST_COUNT,\n"
        "    spread_hip_deg = SPREAD_HIP_DEG,\n"
        "    spread_ads_deg = SPREAD_ADS_DEG,\n"
        "    recoil_pitch_deg = RECOIL_PITCH_DEG,\n"
        "    recoil_yaw_deg = RECOIL_YAW_DEG,\n"
        "    recovery_rate_deg_s = RECOVERY_RATE_DEG_S,\n"
        "    on_deploy = function(ply)\n"
        "        if ply then deploy_clock[ply] = now() end\n"
        "    end,\n"
        "    on_holster = function(ply)\n"
        "        if ply then deploy_clock[ply] = nil end\n"
        "    end,\n"
        "    primary_fire = function(ply)\n"
        "        if not is_barrel_aim_ready(ply) then\n"
        "            return true\n"
        "        end\n"
        "        if net and type(net.is_client) == \"function\" and net.is_client() then\n"
        "            return false\n"
        "        end\n"
        "        return false\n"
        "    end,\n"
        "})\n",
        slug.c_str(), pm.anim_set.c_str(), pm.stock_coop_ammo.c_str(),
        aim_frame, aim_ms, clip_sz, max_ammo, pm.stock_coop_ammo.c_str(),
        pellets, burst_n,
        doc.num_or("spread_hip_deg", 1.65), doc.num_or("spread_ads_deg", 0.32),
        doc.num_or("recoil_pitch_deg", 0.74), doc.num_or("recoil_yaw_drift_deg", 0.15),
        doc.num_or("recovery_rate_deg_s", 9.5),
        slug.c_str(), fire_int);
    return std::string(buf);
}

} /* namespace */

int weapon_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                    const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!build_weapon_template_doc(slug, template_id ? template_id : "plasma_burst_rifle", doc, diags)) {
        return 0;
    }

    std::string rel = ".studio/weapons/" + slug + ".weapon.json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "composer.weapon.init", diags)) {
        return 0;
    }
    std::string abs = join_win_path(mod_dir, rel);
    if (out_sidecar_path && out_cap > 0) {
        strncpy_s(out_sidecar_path, out_cap, abs.c_str(), _TRUNCATE);
    }
    return 1;
}

char *weapon_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                          const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)mod_dir_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0]) {
        build_weapon_template_doc("plasma_rifle", "plasma_burst_rifle", doc, diags);
    } else if (!json_parse(doc_json_text, doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_WPN_BAD_JSON", "", 0,
                    "Invalid JSON passed to weapon df_composer_preview_json.");
        return nullptr;
    }
    if (!doc.has("spread_hip_deg") && !doc.has("recoil_pitch_deg")) {
        std::string slug = sanitize_slug(doc.str_or("name", "plasma_rifle"), "plasma_rifle");
        JVal seeded;
        if (build_weapon_template_doc(slug, doc.str_or("template", "plasma_burst_rifle"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    JVal prev = evaluate_weapon_preview_dom(doc);
    return dup_cstr(json_stringify(prev, false));
}

int weapon_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                       const std::string &sidecar_rel, const std::string &doc_txt,
                       df_composer_report_t *out_rep, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)sidecar_abs;
    const double t0 = weapon_now_ms();

    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_WPN_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse .weapon.json sidecar document.");
        return 0;
    }

    std::string slug = sanitize_slug(doc.str_or("name", "plasma_rifle"), "plasma_rifle");
    if (!doc.has("spread_hip_deg") && !doc.has("recoil_pitch_deg")) {
        JVal seeded;
        if (build_weapon_template_doc(slug, doc.str_or("template", "plasma_burst_rifle"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    WeaponPoseMapping pm = resolve_weapon_pose(doc.str_or("hold_pose", "rifle"), doc.str_or("ammo_pool", "plasma"));
    JVal preview = evaluate_weapon_preview_dom(doc);
    int files_written = 0;

    /* 1. Baked ballistic spread & 30-shot recoil table sidecar */
    std::string table_rel = ".studio/weapons/" + slug + ".spread_recoil.json";
    if (!write_text_transactional(mod_dir, table_rel, json_stringify(preview, true),
                                  "composer.weapon.feel_table", diags)) {
        return 0;
    }
    ++files_written;

    /* 2. Co-op & equip-readiness safe weapon Lua controller: scripts/<name>_weapon.lua */
    std::string lua_rel = "scripts/" + slug + "_weapon.lua";
    std::string lua_txt = build_weapon_lua_script(slug, doc, pm);
    if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "composer.weapon.lua", diags)) {
        return 0;
    }
    ++files_written;

    /* 3. Primary Rule-46 weapon declaration: entities/<name>.decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string decl_rel = "entities/" + slug + ".decl";
    std::string decl_txt = build_weapon_decl_text(doc, pm);
    if (!write_cooked_decl_merged(mod_dir, decl_rel, decl_txt, "composer.weapon.decl", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->domain, sizeof(out_rep->domain), "weapon", _TRUNCATE);
        strncpy_s(out_rep->name, sizeof(out_rep->name), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_out_path, sizeof(out_rep->primary_out_path), decl_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_out_path, sizeof(out_rep->script_out_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->extra_out_path, sizeof(out_rep->extra_out_path), table_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = weapon_now_ms() - t0;
    }
    return 1;
}

} /* namespace df_comp */
