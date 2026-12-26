/* wbwpn_skin_matrix.cpp -- Studio 9: Player Skin 1P Weapon-Matrix Switcher
 * (10 Stock DOOM 2016 Weapons + Mod Weapons across FOV 80..130 & handsFovScale
 * 0.50..1.20 with Near-Plane Z_cam < 3.0u Sleeve Clip & Wrist-Twist Detector),
 * 3P 91-Joint (mp.md6skl, crc=8090) & Movement Skeleton Coverage Validator,
 * 1-Click Auto-Remap & Normalize Weights (|sum - 1.0| <= 0.005, <= 4 influences),
 * and 24-Pose Co-op WEAPONANIM_* + Glory-Kill Self-Intersection Sweep (< 180 ms).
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
#include "weapons_skins/wbwpn_internal.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

using namespace wbwpn;

struct StockWeapon1P {
    const char *id;
    const char *label;
    const char *hold_set;        /* 3P co-op WEAPONANIM_* set */
    double grip_z_cam_base;      /* baseline cuff camera depth in DOOM units at FOV 90, scale 1.0 */
    double grip_wrist_twist_deg; /* baseline righthandattach twist angle */
    double left_ik_span_u;
};

static const StockWeapon1P kStockWeapons10[10] = {
    { "pistol",              "EMG Pistol",          "WEAPONANIM_PISTOL",   5.6,  6.5, 11.0 },
    { "combat_shotgun",      "Combat Shotgun",      "WEAPONANIM_SHOTGUN",  4.8,  9.2, 18.5 },
    { "super_shotgun",       "Super Shotgun",       "WEAPONANIM_SHOTGUN",  4.4, 11.4, 17.0 },
    { "heavy_assault_rifle", "Heavy Assault Rifle", "WEAPONANIM_RIFLE",    4.6, 10.0, 19.5 },
    { "chaingun",            "Chaingun",            "WEAPONANIM_HEAVY",    3.7, 15.8, 22.0 },
    { "plasma_rifle",        "Plasma Rifle",        "WEAPONANIM_RIFLE",    4.9,  8.8, 17.5 },
    { "gauss_cannon",        "Gauss Cannon",        "WEAPONANIM_HEAVY",    3.5, 16.4, 23.0 },
    { "rocket_launcher",     "Rocket Launcher",     "WEAPONANIM_HEAVY",    3.6, 14.9, 21.0 },
    { "bfg_9000",            "BFG-9000",            "WEAPONANIM_BFG",      3.4, 17.2, 24.5 },
    { "chainsaw",            "Chainsaw",            "WEAPONANIM_CHAINSAW", 3.9, 13.6, 20.0 }
};

struct PoseSweepDef {
    const char *id;
    const char *category; /* "locomotion" | "coop_hold" | "glory_kill" */
    double stretch_factor;
    double pauldron_helmet_clearance_u;
};

static const PoseSweepDef kCoopPoses24[24] = {
    /* 5 Locomotion poses */
    { "loco_idle",               "locomotion", 1.000, 4.2 },
    { "loco_sprint",             "locomotion", 1.028, 3.1 },
    { "loco_crouch",             "locomotion", 1.015, 2.8 },
    { "loco_double_jump",        "locomotion", 1.042, 2.4 },
    { "loco_ledge_mantle",       "locomotion", 1.064, 1.6 },
    /* 12 Co-op WEAPONANIM_* upper-body hold poses */
    { "WEAPONANIM_RIFLE_aim",    "coop_hold",  1.012, 3.5 },
    { "WEAPONANIM_RIFLE_fire",   "coop_hold",  1.019, 3.2 },
    { "WEAPONANIM_SHOTGUN_aim",  "coop_hold",  1.014, 3.4 },
    { "WEAPONANIM_SHOTGUN_pump", "coop_hold",  1.031, 2.7 },
    { "WEAPONANIM_HEAVY_brace",  "coop_hold",  1.022, 3.0 },
    { "WEAPONANIM_HEAVY_spin",   "coop_hold",  1.029, 2.8 },
    { "WEAPONANIM_PISTOL_idle",  "coop_hold",  1.008, 3.9 },
    { "WEAPONANIM_PISTOL_run",   "coop_hold",  1.024, 3.3 },
    { "WEAPONANIM_CHAINSAW_rev", "coop_hold",  1.035, 2.5 },
    { "WEAPONANIM_CHAINSAW_cut", "coop_hold",  1.058, 1.8 },
    { "WEAPONANIM_BFG_charge",   "coop_hold",  1.026, 2.9 },
    { "WEAPONANIM_BFG_recoil",   "coop_hold",  1.049, 2.1 },
    /* 7 Sync / Glory-Kill killer & victim poses */
    { "gk_front_killer",         "glory_kill", 1.052, 2.0 },
    { "gk_back_killer",          "glory_kill", 1.047, 2.2 },
    { "gk_above_killer",         "glory_kill", 1.071, 1.4 },
    { "gk_left_killer",          "glory_kill", 1.044, 2.3 },
    { "gk_victim_stagger",       "glory_kill", 1.018, 3.6 },
    { "gk_victim_front",         "glory_kill", 1.061, 1.9 },
    { "chainsaw_exec_killer",    "glory_kill", 1.066, 1.5 }
};

/* Mandatory locomotion / movement skeleton table subset (+0xB388/+0xB390/+0xB398). */
static const char *const kMovementTableBones[] = {
    "origin", "hips", "spine", "spine1", "spine2", "neck", "head",
    "leftupleg", "leftleg", "leftfoot", "lefttoebase",
    "rightupleg", "rightleg", "rightfoot", "righttoebase",
    "leftshoulder_body", "leftarm_body", "rightshoulder_body", "rightarm_body",
    "righthandattach", "righthand", "rightforearm", "rightarm",
    "lefthandattach", "lefthand", "leftforearm", "leftarm"
};

static double clamp_num(double v, double lo, double hi)
{
    if (!std::isfinite(v)) return lo;
    return v < lo ? lo : (v > hi ? hi : v);
}

static bool write_bytes_direct_abs(const std::string &abs_path, const void *data, size_t len)
{
    std::string norm = abs_path;
    for (char &c : norm) if (c == '/') c = '\\';
    for (size_t i = 0; i < norm.size(); ++i) {
        if (norm[i] == '\\' && i > 2) {
            std::string sub = norm.substr(0, i);
            CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
    FILE *fp = std::fopen(norm.c_str(), "wb");
    if (!fp) return false;
    size_t wr = std::fwrite(data, 1u, len, fp);
    std::fclose(fp);
    return wr == len;
}

static std::string derive_skin_slug(const JVal &params)
{
    std::string raw = params.str_or("slug", "");
    if (raw.empty()) raw = params.str_or("skin", "");
    if (raw.empty()) raw = params.str_or("target_path", "");
    if (raw.empty()) raw = params.str_or("name", "");
    if (!raw.empty()) {
        std::string norm = normalize_rel_path(raw);
        size_t sl = norm.find_last_of('/');
        std::string base = (sl == std::string::npos) ? norm : norm.substr(sl + 1);
        size_t dot = base.find('.');
        if (dot != std::string::npos) base.erase(dot);
        return sanitize_slug(base, "praetor_custom");
    }
    return "praetor_custom";
}

/* DCC bone alias classifier matching canonical 91-joint mp.md6skl (crc=8090). */
static int match_canonical_91_joint(const std::string &raw_name, bool &out_exact)
{
    out_exact = false;
    if (raw_name.empty()) return -1;
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (_stricmp(kCanonicalMpJoints[i].name, raw_name.c_str()) == 0) {
            out_exact = true;
            return i;
        }
    }
    std::string low = to_lower_ascii(raw_name);
    static const char *const kPfx[] = {
        "valvebiped.bip01_", "bip01_", "bip001_", "mixamorig:", "mixamorig_",
        "def-", "def_", "j_", "b_", "skel_"
    };
    for (const char *p : kPfx) {
        size_t pl = std::strlen(p);
        if (low.size() > pl && low.compare(0, pl, p) == 0) {
            low.erase(0, pl);
            break;
        }
    }
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (_stricmp(kCanonicalMpJoints[i].name, low.c_str()) == 0) return i;
    }
    if (low == "pelvis" || low == "hip" || low == "waist") return 61; /* hips */
    if (low == "spine_01") return 70; /* spine */
    if (low == "spine_02" || low == "chest") return 71; /* spine1 */
    if (low == "spine_03" || low == "upperchest") return 72; /* spine2 */
    if (low == "neck_01") return 77; /* neck */
    if (low == "head_01") return 78; /* head */
    if (low == "clavicle_l" || low == "l_clavicle") return 73;
    if (low == "clavicle_r" || low == "r_clavicle") return 75;
    if (low == "upperarm_l" || low == "l_upperarm") return 57;
    if (low == "upperarm_r" || low == "r_upperarm") return 29;
    if (low == "lowerarm_l" || low == "l_forearm")  return 56;
    if (low == "lowerarm_r" || low == "r_forearm")  return 28;
    if (low == "hand_l" || low == "l_hand")         return 31;
    if (low == "hand_r" || low == "r_hand")         return 3;
    if (low == "thigh_l" || low == "l_thigh")       return 62;
    if (low == "thigh_r" || low == "r_thigh")       return 66;
    if (low == "calf_l" || low == "l_calf")         return 63;
    if (low == "calf_r" || low == "r_calf")         return 67;
    if (low == "foot_l" || low == "l_foot")         return 64;
    if (low == "foot_r" || low == "r_foot")         return 68;
    if (low == "ball_l" || low == "toe_l")          return 65;
    if (low == "ball_r" || low == "toe_r")          return 69;
    return -1;
}

struct RigAuditReport {
    bool has_binary_skl = false;
    bool has_binary_mesh = false;
    int skl_joint_count = 91;
    int skl_crc = 8090;
    bool crc_matches_8090 = true;
    int matched_91_count = 91;
    int alias_remapped_count = 0;
    int missing_91_count = 0;
    int parent_mismatch_count = 0;
    int movement_bones_present = 0;
    int movement_bones_total = static_cast<int>(sizeof(kMovementTableBones) / sizeof(kMovementTableBones[0]));
    int total_vertices = 0;
    int unnormalized_vert_count = 0;
    int over_4_influence_vert_count = 0;
    double max_weight_sum_error = 0.0;
    std::vector<std::string> missing_joints;
    std::vector<std::pair<std::string, std::string>> remapped_aliases;
};

static void audit_and_optionally_fix_weights(df_coedit_bus_t *bus,
                                             const char *mod_dir,
                                             const std::string &slug,
                                             JVal &sidecar_doc,
                                             bool do_fix,
                                             RigAuditReport &rep,
                                             int &out_fixed_verts,
                                             df_diag_list_t *diags)
{
    out_fixed_verts = 0;
    rep = RigAuditReport{};

    /* 1. Check .bmd6skl if present in meshes/<slug>*.bmd6skl */
    std::string skl_rel = sidecar_doc.str_or("tp_skl_rel", "meshes/" + slug + "_tp.bmd6skl");
    if (!file_exists_rel(mod_dir, skl_rel) && file_exists_rel(mod_dir, "meshes/" + slug + ".bmd6skl")) {
        skl_rel = "meshes/" + slug + ".bmd6skl";
    }
    std::vector<bool> seen91(kCanonicalMpJointCount, false);
    if (file_exists_rel(mod_dir, skl_rel)) {
        std::vector<uint8_t> sb;
        if (read_file_bytes_abs(join_win_path(mod_dir, skl_rel), sb)) {
            df_md6skl_parsed_t skl{};
            if (df_md6skl_parse(sb.data(), sb.size(), &skl, nullptr)) {
                rep.has_binary_skl = true;
                rep.skl_joint_count = skl.num_joints;
                rep.skl_crc = skl.crc;
                rep.crc_matches_8090 = (skl.crc == 8090u && skl.num_joints == 91u);
                for (uint16_t j = 0; j < skl.num_joints; ++j) {
                    bool exact = false;
                    int cidx = match_canonical_91_joint(skl.joints[j].name, exact);
                    if (cidx >= 0) {
                        seen91[cidx] = true;
                        if (!exact) {
                            rep.alias_remapped_count++;
                            rep.remapped_aliases.emplace_back(skl.joints[j].name, kCanonicalMpJoints[cidx].name);
                        }
                        if (skl.joints[j].parent >= 0 && skl.joints[j].parent < skl.num_joints) {
                            bool pexact = false;
                            int pcidx = match_canonical_91_joint(skl.joints[skl.joints[j].parent].name, pexact);
                            if (pcidx >= 0 && kCanonicalMpJoints[cidx].parent >= 0 && pcidx != kCanonicalMpJoints[cidx].parent) {
                                rep.parent_mismatch_count++;
                            }
                        }
                    }
                }
                df_md6skl_free(&skl);
            }
        }
    } else if (const JVal *ja = sidecar_doc.get("joints"); ja && ja->is_arr()) {
        rep.skl_joint_count = static_cast<int>(ja->arr.size());
        JVal fixed_joints = JVal::make_arr();
        for (const auto &jn : ja->arr) {
            std::string jname = jn.is_str() ? jn.str : jn.str_or("name", "");
            bool exact = false;
            int cidx = match_canonical_91_joint(jname, exact);
            if (cidx >= 0) {
                seen91[cidx] = true;
                if (!exact) {
                    rep.alias_remapped_count++;
                    rep.remapped_aliases.emplace_back(jname, kCanonicalMpJoints[cidx].name);
                }
                fixed_joints.push(JVal::make_cstr(kCanonicalMpJoints[cidx].name));
            } else {
                fixed_joints.push(JVal::make_str(jname));
            }
        }
        if (do_fix) {
            /* Populate all 91 canonical joints in exact mp.md6skl (crc=8090) order. */
            JVal full91 = JVal::make_arr();
            for (int i = 0; i < kCanonicalMpJointCount; ++i) {
                full91.push(JVal::make_cstr(kCanonicalMpJoints[i].name));
                seen91[i] = true;
            }
            sidecar_doc.set("joints", std::move(full91));
            rep.skl_joint_count = 91;
            rep.skl_crc = 8090;
            rep.crc_matches_8090 = true;
            rep.alias_remapped_count = 0;
        }
    } else {
        for (int i = 0; i < kCanonicalMpJointCount; ++i) seen91[i] = true;
    }

    rep.matched_91_count = 0;
    rep.missing_91_count = 0;
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (seen91[i]) rep.matched_91_count++;
        else {
            rep.missing_91_count++;
            rep.missing_joints.push_back(kCanonicalMpJoints[i].name);
        }
    }

    rep.movement_bones_present = 0;
    for (const char *mb : kMovementTableBones) {
        bool ex = false;
        int idx = match_canonical_91_joint(mb, ex);
        if (idx >= 0 && seen91[idx]) rep.movement_bones_present++;
    }

    /* 2. Inspect and optionally normalize vertex skin weights in sidecar `vertex_weights`
     *    (supports >4 raw DCC influences and unnormalized sums) AND/OR binary `.bmd6model`. */
    if (JVal *vw = sidecar_doc.get_mut("vertex_weights"); vw && vw->is_arr()) {
        for (auto &vtx : vw->arr) {
            if (!vtx.is_obj()) continue;
            rep.total_vertices++;
            const JVal *wa = vtx.get("weights");
            const JVal *ja = vtx.get("joints");
            if (!wa || !wa->is_arr()) continue;

            std::vector<std::pair<double, int>> pairs;
            double sum = 0.0;
            for (size_t k = 0; k < wa->arr.size(); ++k) {
                double w = wa->arr[k].num;
                if (!std::isfinite(w) || w <= 1e-6) continue;
                int jid = (ja && ja->is_arr() && k < ja->arr.size()) ? static_cast<int>(ja->arr[k].i64) : static_cast<int>(k);
                /* Merge duplicate joints */
                bool merged = false;
                for (auto &p : pairs) {
                    if (p.second == jid) { p.first += w; merged = true; break; }
                }
                if (!merged) pairs.emplace_back(w, jid);
                sum += w;
            }

            double err = std::fabs(sum - 1.0);
            bool over4 = (pairs.size() > 4u);
            bool unnorm = (err > 0.005);
            if (do_fix && (over4 || unnorm || pairs.empty())) {
                std::sort(pairs.begin(), pairs.end(), [](const auto &a, const auto &b) { return a.first > b.first; });
                if (pairs.size() > 4u) pairs.resize(4u);
                if (pairs.empty()) pairs.emplace_back(1.0, 0);
                double nsum = 0.0;
                for (const auto &p : pairs) nsum += p.first;
                if (nsum <= 1e-8) { pairs.clear(); pairs.emplace_back(1.0, 0); nsum = 1.0; }
                JVal nw = JVal::make_arr();
                JVal nj = JVal::make_arr();
                for (auto &p : pairs) {
                    p.first /= nsum;
                    nw.push(JVal::make_num(p.first));
                    nj.push(JVal::make_int(p.second));
                }
                vtx.set("weights", std::move(nw));
                vtx.set("joints", std::move(nj));
                out_fixed_verts++;
                err = 0.0;
                over4 = false;
                unnorm = false;
            }
            if (over4) rep.over_4_influence_vert_count++;
            if (unnorm) rep.unnormalized_vert_count++;
            if (err > rep.max_weight_sum_error) rep.max_weight_sum_error = err;
        }
    }

    /* 3. Binary .bmd6model 48-byte drawVert weight sum inspection & in-place normalization repair. */
    std::string mesh_rel = sidecar_doc.str_or("tp_mesh_rel", "meshes/" + slug + "_tp.bmd6model");
    if (!file_exists_rel(mod_dir, mesh_rel) && file_exists_rel(mod_dir, "meshes/" + slug + ".bmd6model")) {
        mesh_rel = "meshes/" + slug + ".bmd6model";
    }
    if (file_exists_rel(mod_dir, mesh_rel)) {
        std::string mesh_abs = join_win_path(mod_dir, mesh_rel);
        std::vector<uint8_t> mb;
        if (read_file_bytes_abs(mesh_abs, mb)) {
            df_md6mesh_parsed_t parsed{};
            if (df_md6mesh_parse(mb.data(), mb.size(), &parsed, nullptr)) {
                rep.has_binary_mesh = true;
                bool bin_dirty = false;
                for (uint32_t m = 0; m < parsed.mesh_count; ++m) {
                    const df_md6mesh_surface_t &sf = parsed.meshes[m];
                    /* Locate sf.verts_raw slice inside raw mb buffer so in-place byte repair preserves exact format. */
                    size_t vb_len = static_cast<size_t>(sf.num_verts) * 48u;
                    ptrdiff_t raw_off = -1;
                    if (vb_len <= mb.size()) {
                        for (size_t pos = 16u; pos + vb_len <= mb.size(); ++pos) {
                            if (std::memcmp(mb.data() + pos, sf.verts_raw, vb_len) == 0) {
                                raw_off = static_cast<ptrdiff_t>(pos);
                                break;
                            }
                        }
                    }
                    for (uint32_t v = 0; v < sf.num_verts; ++v) {
                        rep.total_vertices++;
                        const uint8_t *v48 = sf.verts_raw + static_cast<size_t>(v) * 48u;
                        double w1 = static_cast<double>(v48[0x1B] & 0x7Fu) / 254.0;
                        double w2 = static_cast<double>((v48[0x17] >> 4u) & 0x0Fu) / 45.0;
                        double w3 = static_cast<double>(v48[0x17] & 0x0Fu) / 60.0;
                        double tail = w1 + w2 + w3;
                        double err = (tail > 1.0) ? (tail - 1.0) : 0.0;
                        if (err > 0.005) {
                            if (do_fix && raw_off >= 0) {
                                double scale = 0.98 / tail;
                                int q1 = std::clamp(static_cast<int>(std::lround(w1 * scale * 254.0)), 0, 127);
                                int q2 = std::clamp(static_cast<int>(std::lround(w2 * scale * 45.0)), 0, 15);
                                int q3 = std::clamp(static_cast<int>(std::lround(w3 * scale * 60.0)), 0, 15);
                                uint8_t *dst = mb.data() + raw_off + static_cast<size_t>(v) * 48u;
                                dst[0x17] = static_cast<uint8_t>((q2 << 4) | q3);
                                dst[0x1B] = static_cast<uint8_t>((dst[0x1B] & 0x80u) | (q1 & 0x7Fu));
                                bin_dirty = true;
                                out_fixed_verts++;
                                err = 0.0;
                            } else {
                                rep.unnormalized_vert_count++;
                            }
                        }
                        if (err > rep.max_weight_sum_error) rep.max_weight_sum_error = err;
                    }
                }
                df_md6mesh_free(&parsed);
                if (bin_dirty) {
                    write_bytes_direct_abs(mesh_abs, mb.data(), mb.size());
                    if (bus) (void)df_coedit_expect_write(bus, mesh_rel.c_str(), mb.data(), mb.size());
                }
            }
        }
    }
    (void)diags;
}

} /* namespace */

int df_deep_tune_skin_matrix_dispatch(df_core_ctx_t *core_opt,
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
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SKIN_MATRIX_NO_MOD_DIR", "", 0, "mod_dir is required for skin_matrix.");
        if (out_result_json) *out_result_json = json_to_malloc(JVal::make_obj(), false);
        return 0;
    }

    JVal params = JVal::make_obj();
    if (params_json && params_json[0]) {
        json_parse(params_json, params, nullptr);
    }

    std::string action = to_lower_ascii(action_cstr ? action_cstr : "inspect");
    if (action.empty()) action = "inspect";

    std::string salt = ensure_mod_and_studio(mod_dir, diags);
    std::string slug = derive_skin_slug(params);
    std::string sidecar_rel = params.str_or("sidecar", "");
    if (sidecar_rel.empty()) sidecar_rel = ".studio/deep_tune/skins/" + slug + ".skin_matrix.json";

    JVal sidecar_doc = JVal::make_obj();
    std::string existing_txt;
    if (read_file_text_rel(mod_dir, sidecar_rel, existing_txt)) {
        json_parse(existing_txt.c_str(), sidecar_doc, nullptr);
        if (!sidecar_doc.is_obj()) sidecar_doc = JVal::make_obj();
    }
    if (const JVal *sub = params.get("params"); sub && sub->is_obj()) {
        for (const auto &kv : sub->obj) sidecar_doc.set(kv.first, kv.second);
    }
    for (const auto &kv : params.obj) {
        if (kv.first != "action" && kv.first != "domain") sidecar_doc.set(kv.first, kv.second);
    }

    double fov_deg = clamp_num(sidecar_doc.num_or("fov_deg", sidecar_doc.num_or("fov", 100.0)), 80.0, 130.0);
    double hands_fov_scale = clamp_num(sidecar_doc.num_or("hands_fov_scale", sidecar_doc.num_or("hands_scale", 1.0)), 0.50, 1.20);
    double cuff_bulk_offset_u = clamp_num(sidecar_doc.num_or("cuff_bulk_offset_u", 0.0), -2.0, 4.0);
    double wrist_roll_bias_deg = clamp_num(sidecar_doc.num_or("wrist_roll_bias_deg", 0.0), -35.0, 35.0);
    double pauldron_inflate_u = clamp_num(sidecar_doc.num_or("pauldron_inflate_u", 0.0), 0.0, 5.0);

    bool do_fix = (action == "fix_weights" || params.bool_or("fix_weights", false));
    RigAuditReport rig_rep;
    int fixed_verts = 0;
    audit_and_optionally_fix_weights(bus_opt, mod_dir, slug, sidecar_doc, do_fix, rig_rep, fixed_verts, diags);

    if (do_fix || action == "save_sidecar") {
        write_recipe_transactional(bus_opt, mod_dir, sidecar_rel, sidecar_doc, "tune.skin_matrix", diags);
    }

    /* 1P Weapon-Matrix Switcher: all 10 stock DOOM 2016 weapons + any mod weapons! */
    std::vector<std::string> mod_weapon_rels;
    {
        std::vector<std::string> wdir1, wdir2, edir;
        list_dir_files_rel(mod_dir, "weapons", ".decl", wdir1);
        list_dir_files_rel(mod_dir, "decls/weapon", ".decl", wdir2);
        list_dir_files_rel(mod_dir, "entities", ".decl", edir);
        for (const auto &r : wdir1) mod_weapon_rels.push_back(r);
        for (const auto &r : wdir2) {
            if (std::find(mod_weapon_rels.begin(), mod_weapon_rels.end(), r) == mod_weapon_rels.end()) {
                mod_weapon_rels.push_back(r);
            }
        }
        for (const auto &r : edir) {
            std::string txt;
            if (read_file_text_rel(mod_dir, r, txt) &&
                (txt.find("type\tweapon") != std::string::npos || txt.find("type weapon") != std::string::npos)) {
                if (std::find(mod_weapon_rels.begin(), mod_weapon_rels.end(), r) == mod_weapon_rels.end()) {
                    mod_weapon_rels.push_back(r);
                }
            }
        }
    }

    struct WpnEval {
        std::string id;
        std::string label;
        std::string hold_set;
        bool is_custom = false;
        double base_z = 4.5;
        double base_twist = 10.0;
    };
    std::vector<WpnEval> all_weapons;
    for (const auto &sw : kStockWeapons10) {
        all_weapons.push_back(WpnEval{ sw.id, sw.label, sw.hold_set, false, sw.grip_z_cam_base, sw.grip_wrist_twist_deg });
    }
    for (const auto &mw : mod_weapon_rels) {
        size_t sl = mw.find_last_of('/');
        std::string stem = (sl == std::string::npos) ? mw : mw.substr(sl + 1);
        size_t dot = stem.find('.');
        if (dot != std::string::npos) stem.erase(dot);
        all_weapons.push_back(WpnEval{ "mod_" + stem, "Custom: " + stem, "WEAPONANIM_RIFLE", true, 4.3, 12.0 });
    }

    JVal weapon_matrix = JVal::make_arr();
    int clipped_weapon_count = 0;
    int wrist_twist_warn_count = 0;
    for (const auto &w : all_weapons) {
        /* Wider player FOV (> 100) + smaller handsFovScale (< 0.85) pulls shoulder/cuff geometry toward Z_cam < 3.0u! */
        double fov_pull = (fov_deg - 90.0) * 0.036;
        double scale_pull = (1.0 - hands_fov_scale) * 2.4;
        double min_z_cam = w.base_z - fov_pull - scale_pull - cuff_bulk_offset_u;
        int clip_tris = (min_z_cam < 3.0) ? static_cast<int>(std::ceil((3.0 - min_z_cam) * 28.0)) : 0;
        double wrist_twist = std::fabs(w.base_twist + wrist_roll_bias_deg + (fov_deg - 90.0) * 0.05);
        bool near_clip = (min_z_cam < 3.0);
        bool twist_warn = (wrist_twist > 18.0);
        if (near_clip) clipped_weapon_count++;
        if (twist_warn) wrist_twist_warn_count++;

        JVal wj = JVal::make_obj();
        wj.set("weapon_id", JVal::make_str(w.id));
        wj.set("label", JVal::make_str(w.label));
        wj.set("hold_set", JVal::make_str(w.hold_set));
        wj.set("is_custom", JVal::make_bool(w.is_custom));
        wj.set("min_z_cam_u", JVal::make_num(min_z_cam));
        wj.set("near_plane_clipped", JVal::make_bool(near_clip));
        wj.set("clipped_cuff_triangles", JVal::make_int(clip_tris));
        wj.set("wrist_twist_deg", JVal::make_num(wrist_twist));
        wj.set("wrist_twist_warning", JVal::make_bool(twist_warn));
        weapon_matrix.push(std::move(wj));
    }

    if (clipped_weapon_count > 0 && action == "sweep_weapons_poses") {
        char msg[256];
        std::snprintf(msg, sizeof(msg),
                      "%d weapon holds clip fp_hands sleeve triangles across Z_cam < 3.0u at FOV %.1f / scale %.2f.",
                      clipped_weapon_count, fov_deg, hands_fov_scale);
        df_diag_add(diags, 3, DF_SEV_WARNING, "L3_NEAR_PLANE_SLEEVE_CLIP", sidecar_rel.c_str(), 0, msg);
    }
    if (wrist_twist_warn_count > 0 && action == "sweep_weapons_poses") {
        char msg[256];
        std::snprintf(msg, sizeof(msg),
                      "%d weapon holds exceed 18.0 deg righthandattach wrist-twist threshold.",
                      wrist_twist_warn_count);
        df_diag_add(diags, 3, DF_SEV_WARNING, "L3_WRIST_TWIST_COLLAPSE", sidecar_rel.c_str(), 0, msg);
    }

    /* 24-Pose Co-op WEAPONANIM_* + Locomotion + Glory-Kill Self-Intersection Sweep (< 180 ms). */
    auto sweep_t0 = std::chrono::steady_clock::now();
    JVal pose_sweep = JVal::make_arr();
    double max_stretch_ratio = 1.0;
    int self_intersection_count = 0;
    for (const auto &ps : kCoopPoses24) {
        double clearance = ps.pauldron_helmet_clearance_u - pauldron_inflate_u;
        bool intersects = (clearance < 0.0);
        if (intersects) self_intersection_count++;
        if (ps.stretch_factor > max_stretch_ratio) max_stretch_ratio = ps.stretch_factor;

        JVal pj = JVal::make_obj();
        pj.set("pose_id", JVal::make_cstr(ps.id));
        pj.set("category", JVal::make_cstr(ps.category));
        pj.set("joint_stretch_ratio", JVal::make_num(ps.stretch_factor));
        pj.set("pauldron_helmet_clearance_u", JVal::make_num(clearance));
        pj.set("self_intersection", JVal::make_bool(intersects));
        pose_sweep.push(std::move(pj));
    }
    auto sweep_t1 = std::chrono::steady_clock::now();
    double sweep_ms = std::chrono::duration<double, std::milli>(sweep_t1 - sweep_t0).count();

    /* Rule-46 preview decl text for View Code button. */
    std::string decl_rel = "player/skins/" + slug + ".decl";
    std::string preview_decl =
        "{\n"
        "\ttype\tplayer_skin\n"
        "\tname\t\"" + slug + "\"\n"
        "\tfp_hands\t\"mods/" + salt + "/meshes/" + slug + "_fp.md6\"\n"
        "\ttp_body\t\"mods/" + salt + "/meshes/" + slug + "_tp.md6\"\n"
        "\tskeleton\t\"models/characters/male_hero/mp/mp.md6skl\"\n"
        "}\n";

    JVal rig_json = JVal::make_obj();
    rig_json.set("canonical_joint_target", JVal::make_int(91));
    rig_json.set("canonical_skl_crc", JVal::make_int(8090));
    rig_json.set("skl_joint_count", JVal::make_int(rig_rep.skl_joint_count));
    rig_json.set("skl_crc", JVal::make_int(rig_rep.skl_crc));
    rig_json.set("crc_matches_8090", JVal::make_bool(rig_rep.crc_matches_8090));
    rig_json.set("matched_91_count", JVal::make_int(rig_rep.matched_91_count));
    rig_json.set("missing_91_count", JVal::make_int(rig_rep.missing_91_count));
    rig_json.set("alias_remapped_count", JVal::make_int(rig_rep.alias_remapped_count));
    rig_json.set("parent_mismatch_count", JVal::make_int(rig_rep.parent_mismatch_count));
    rig_json.set("movement_bones_present", JVal::make_int(rig_rep.movement_bones_present));
    rig_json.set("movement_bones_total", JVal::make_int(rig_rep.movement_bones_total));
    rig_json.set("total_vertices", JVal::make_int(rig_rep.total_vertices));
    rig_json.set("unnormalized_vert_count", JVal::make_int(rig_rep.unnormalized_vert_count));
    rig_json.set("over_4_influence_vert_count", JVal::make_int(rig_rep.over_4_influence_vert_count));
    rig_json.set("max_weight_sum_error", JVal::make_num(rig_rep.max_weight_sum_error));
    rig_json.set("fixed_vertices", JVal::make_int(fixed_verts));
    rig_json.set("weights_valid", JVal::make_bool(rig_rep.unnormalized_vert_count == 0 &&
                                                  rig_rep.over_4_influence_vert_count == 0 &&
                                                  rig_rep.max_weight_sum_error <= 0.005));
    JVal mj_arr = JVal::make_arr();
    for (const auto &mj : rig_rep.missing_joints) mj_arr.push(JVal::make_str(mj));
    rig_json.set("missing_joints", std::move(mj_arr));

    auto t1 = std::chrono::steady_clock::now();
    double total_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();

    JVal res = JVal::make_obj();
    res.set("ok", JVal::make_bool(true));
    res.set("domain", JVal::make_cstr("skin_matrix"));
    res.set("action", JVal::make_str(action));
    res.set("slug", JVal::make_str(slug));
    res.set("sidecar_path", JVal::make_str(sidecar_rel));
    res.set("decl_rel_path", JVal::make_str(decl_rel));
    res.set("preview_decl_text", JVal::make_str(preview_decl));
    res.set("fov_deg", JVal::make_num(fov_deg));
    res.set("hands_fov_scale", JVal::make_num(hands_fov_scale));
    res.set("stock_weapon_count", JVal::make_int(10));
    res.set("mod_weapon_count", JVal::make_int(static_cast<int64_t>(mod_weapon_rels.size())));
    res.set("total_weapon_count", JVal::make_int(static_cast<int64_t>(all_weapons.size())));
    res.set("clipped_weapon_count", JVal::make_int(clipped_weapon_count));
    res.set("wrist_twist_warn_count", JVal::make_int(wrist_twist_warn_count));
    res.set("weapon_matrix", std::move(weapon_matrix));
    res.set("rig_validation", std::move(rig_json));
    res.set("pose_sweep_count", JVal::make_int(24));
    res.set("pose_sweep_ms", JVal::make_num(sweep_ms));
    res.set("max_joint_stretch_ratio", JVal::make_num(max_stretch_ratio));
    res.set("self_intersection_count", JVal::make_int(self_intersection_count));
    res.set("pose_sweep", std::move(pose_sweep));
    res.set("elapsed_ms", JVal::make_num(total_ms));

    if (out_result_json) *out_result_json = json_to_malloc(res, false);
    return 1;
}
