/* wbwpn_internal.h -- Internal C++20 declarations for the Doomforge 1P/3P Custom
 * Weapon Workbench (Analytical idQuat ADS Iron-Sight Solver, Equip-to-Fire
 * Barrel-Pitch Timeline Solver, cheatkeep-Safe Co-op Ammo Matrix) and 91-Joint
 * Multiplayer/Co-op Player Skin Workbench. Pure 7-bit ASCII.
 */
#ifndef DF_WBWPN_INTERNAL_H
#define DF_WBWPN_INTERNAL_H

#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "../df_workbenches.h"
#include "../../cook/model/df_model_ext.h"

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace wbwpn {

constexpr double kPi = 3.14159265358979323846;
constexpr double kRadToDeg = 180.0 / kPi;
constexpr double kDegToRad = kPi / 180.0;

/* -------------------------------------------------------------------------
 * Minimal RFC 8259 JSON DOM Value & Serializer
 * ------------------------------------------------------------------------- */
enum class JType {
    Null,
    Bool,
    Number,
    String,
    Array,
    Object
};

struct JVal {
    JType type = JType::Null;
    bool b = false;
    double num = 0.0;
    bool is_int = false;
    int64_t i64 = 0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null() { return JVal{}; }
    static JVal make_bool(bool v) { JVal j; j.type = JType::Bool; j.b = v; return j; }
    static JVal make_int(int64_t v) {
        JVal j;
        j.type = JType::Number;
        j.is_int = true;
        j.i64 = v;
        j.num = static_cast<double>(v);
        return j;
    }
    static JVal make_num(double v) {
        JVal j;
        j.type = JType::Number;
        j.is_int = false;
        j.num = std::isfinite(v) ? v : 0.0;
        j.i64 = static_cast<int64_t>(j.num);
        return j;
    }
    static JVal make_str(const std::string &s) { JVal j; j.type = JType::String; j.str = s; return j; }
    static JVal make_cstr(const char *s) { JVal j; j.type = JType::String; j.str = s ? s : ""; return j; }
    static JVal make_arr() { JVal j; j.type = JType::Array; return j; }
    static JVal make_obj() { JVal j; j.type = JType::Object; return j; }

    bool is_obj() const { return type == JType::Object; }
    bool is_arr() const { return type == JType::Array; }
    bool is_str() const { return type == JType::String; }
    bool is_num() const { return type == JType::Number; }
    bool is_bool() const { return type == JType::Bool; }

    const JVal *get(const char *key) const;
    JVal *get_mut(const char *key);
    bool has(const char *key) const { return get(key) != nullptr; }

    std::string str_or(const char *key, const char *def_val = "") const;
    std::string str_or(const char *key, const std::string &def_val) const;
    double num_or(const char *key, double def_val = 0.0) const;
    int64_t int_or(const char *key, int64_t def_val = 0) const;
    bool bool_or(const char *key, bool def_val = false) const;

    void set(const std::string &key, JVal val);
    void push(JVal val);
};

bool json_parse(const char *text, JVal &out_val, std::string *out_err = nullptr);
std::string json_dump(const JVal &val, bool pretty = false);
char *json_to_malloc(const JVal &val, bool pretty = false);

/* -------------------------------------------------------------------------
 * 3D Right-Handed Z-Up Vector, idQuat (x,y,z,w), and 3x3 / 4x4 Matrices
 * ------------------------------------------------------------------------- */
struct Vec3d {
    double x = 0.0;
    double y = 0.0;
    double z = 0.0;
};

struct Quatd {
    double x = 0.0;
    double y = 0.0;
    double z = 0.0;
    double w = 1.0;
};

/* Row-major 3x3 matrix: v' = M * v, columns are basis axes [forward(+X), left(+Y), up(+Z)] */
struct Mat3d {
    double m[9] = { 1, 0, 0, 0, 1, 0, 0, 0, 1 };
};

/* Row-major 4x4 matrix: v' = M * v, translation at m[3], m[7], m[11] */
struct Mat4d {
    double m[16] = { 1, 0, 0, 0,  0, 1, 0, 0,  0, 0, 1, 0,  0, 0, 0, 1 };
};

Vec3d v3_add(Vec3d a, Vec3d b);
Vec3d v3_sub(Vec3d a, Vec3d b);
Vec3d v3_scale(Vec3d a, double s);
double v3_dot(Vec3d a, Vec3d b);
Vec3d v3_cross(Vec3d a, Vec3d b);
double v3_len(Vec3d a);
Vec3d v3_norm(Vec3d a, Vec3d fallback = Vec3d{1.0, 0.0, 0.0});

Quatd quat_canonical_norm(Quatd q);
Quatd quat_conjugate(Quatd q);
Quatd quat_mul(Quatd a, Quatd b);
Mat3d quat_to_mat3(Quatd q);
Quatd mat3_to_quat(const Mat3d &r);
Vec3d mat3_mul_vec(const Mat3d &r, Vec3d v);
Mat3d mat3_transpose(const Mat3d &r);
Mat3d mat3_mul(const Mat3d &a, const Mat3d &b);

/* DOOM 2016 right-handed Z-up idAngles(pitch, yaw, roll) in degrees:
 * R = Rz(yaw) * Ry(pitch) * Rx(roll). */
Mat3d pyr_deg_to_mat3(double pitch_deg, double yaw_deg, double roll_deg);
Vec3d mat3_to_pyr_deg(const Mat3d &r);
Quatd pyr_deg_to_quat(double pitch_deg, double yaw_deg, double roll_deg);

Mat4d mat4_from_trs_d(Vec3d t, Quatd q, Vec3d s);
Mat4d mat4_mul_d(const Mat4d &a, const Mat4d &b);
Vec3d mat4_transform_point_d(const Mat4d &m, Vec3d p);

/* -------------------------------------------------------------------------
 * Filesystem, Salt, Recipe & Transactional CST/Ledger/CoEdit I/O Helpers
 * ------------------------------------------------------------------------- */
std::string to_lower_ascii(const std::string &s);
std::string sanitize_slug(const std::string &raw, const char *fallback = "custom_item");
std::string normalize_rel_path(const std::string &rel);
std::string join_win_path(const std::string &dir, const std::string &rel);
bool file_exists_abs(const std::string &abs_path);
bool file_exists_rel(const char *mod_dir, const std::string &rel);
bool read_file_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out);
bool read_file_text_rel(const char *mod_dir, const std::string &rel, std::string &out);
void list_dir_files_rel(const char *mod_dir, const char *rel_dir, const char *suffix_ci,
                        std::vector<std::string> &out_rels);

/* Ensures mod.json + .studio/ layout exist without overwriting an existing mod.json;
 * returns the mod's 8-char Rule-46 salt. */
std::string ensure_mod_and_studio(const char *mod_dir, df_diag_list_t *diags);

/* Writes a .studio/ recipe file transactionally via df_coedit_write_transactional. */
bool write_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &rel_path, const JVal &recipe_obj,
                                const char *actor, df_diag_list_t *diags);

/* Runs lossless 3-way CST merging via df_ledger_merge_or_write_cooked AND commits
 * the merged bytes via df_coedit_write_transactional so hand-edited stats & '//'
 * comments survive re-cooks AND 1-keystroke Ctrl+Z undo restores the pre-cook file. */
bool write_cooked_merged_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                       const std::string &rel_path,
                                       const std::string &cooked_text,
                                       const char *actor,
                                       int *out_conflicts,
                                       df_diag_list_t *diags);

/* -------------------------------------------------------------------------
 * Canonical 91-Joint DOOM 2016 MP Player Rig Definition (mp.md6skl, crc=8090)
 * ------------------------------------------------------------------------- */
struct CanonicalJoint {
    int index;
    const char *name;
    int parent;
    const char *region;       /* "root", "1p_right_arm", "1p_left_arm", "camera_util", "lower_body", "upper_body", "ik_rig" */
    bool core_humanoid;       /* true for essential 3P/1P locomotion & weapon attachment bones */
};

constexpr int kCanonicalMpJointCount = 91;
extern const CanonicalJoint kCanonicalMpJoints[kCanonicalMpJointCount];

/* -------------------------------------------------------------------------
 * Action Handlers
 * ------------------------------------------------------------------------- */
/* Solvers (wbwpn_solvers.cpp) */
int action_solve_ads_sight(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags);

int action_solve_barrel_pitch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const JVal &params, JVal &out_res, df_diag_list_t *diags);

/* Weapon pipeline (wbwpn_weapon_cook.cpp) */
int action_list_weapons(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_weapon(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_save_weapon_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                              const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_cook_weapon(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                       const JVal &params, JVal &out_res, df_diag_list_t *diags);

/* 91-Joint MP/Co-op Player Skin pipeline (wbwpn_skin_pipeline.cpp) */
int action_list_skins(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_skin(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_save_skin_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                            const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_remap_skin_joints(df_coedit_bus_t *bus, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_cook_skin(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                     const JVal &params, JVal &out_res, df_diag_list_t *diags);

} /* namespace wbwpn */

#endif /* DF_WBWPN_INTERNAL_H */
