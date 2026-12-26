/* composer_enemy_proj.cpp -- Doomforge Phase 7 From-Scratch Visual Enemy & Projectile Composer.
 *
 * Implements:
 *   - Enemy templates (.studio/actors/<name>.enemy.json):
 *       1. kitbash_shield_knight (Stock hellknight chassis kitbash, shield + breakable weakpoint -> phase 2)
 *       2. kitbash_cyber_imp     (Stock imp chassis kitbash, arm cannon + 3-shot burst-fan & arc grenade)
 *       3. custom_rig_boss       (Custom .glb/.fbx rig role mapping: origin, hips, spine, head, hand_l,
 *                                 hand_r, muzzle + auto-fitted 20 wound3PosA..T spheres + Zero-Havok idDeclAF)
 *       4. flying_artillery      (Stock cacodemon 3D flight chassis, twin mortar pods + gravity/homing arcs)
 *   - Real-time 3D preview (df_composer_preview_json):
 *       3D ballistic, gravity-mortar, homing-seeker, and burst-fan projectile trajectory arcs,
 *       impact splash spheres, bone-socketed prop/shield/weapon/weakpoint attachments,
 *       7 mapped bone roles, 20 wound3PosA..T spheres, and Zero-Havok ragdoll bodies.
 *   - Rule-46 compilation (df_composer_compile_doc):
 *       entities/<name>.decl, decls/projectile/<name>_proj.decl,
 *       decls/snapeditorentitydef/actors_<name>.decl, effects/<name>_kitbash.decl
 *       (all via 3-way CST merge preserving '//' comments!), custom-rig MD6 + 20-wound + idDeclAF
 *       assets when rig_mode == "custom_rig", and .studio/fsm/<name>.state.json ->
 *       scripts/<name>_fsm.lua via df_vscript_compile_file.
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
#include "../vscript/df_vscript.h"
#include "../workbenches/df_workbenches.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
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
bool file_exists_abs(const std::string &abs_path);
bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len);
bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool write_bytes_transactional(const char *mod_dir, const std::string &rel_path,
                               const void *data, size_t len, const char *actor_label,
                               df_diag_list_t *diags);
bool write_text_transactional(const char *mod_dir, const std::string &rel_path,
                              const std::string &text, const char *actor_label,
                              df_diag_list_t *diags);
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags);
void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults);
JVal make_double_arr(const double *src, size_t n);

namespace {

double enemy_now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

JVal make_attachment(const char *id, const char *kind, const char *role,
                     double ox, double oy, double oz, double radius,
                     bool weakpoint, int wp_hp, const char *phase_trigger)
{
    JVal a = JVal::make_obj();
    a.set("id", JVal::make_cstr(id));
    a.set("kind", JVal::make_cstr(kind)); /* "shield", "weapon", "prop", "weakpoint" */
    a.set("bone_role", JVal::make_cstr(role));
    double off[3] = { ox, oy, oz };
    a.set("offset_xyz", make_double_arr(off, 3));
    a.set("radius", JVal::make_num(radius));
    a.set("breakable_weakpoint", JVal::make_bool(weakpoint));
    if (weakpoint) {
        a.set("weakpoint_hp", JVal::make_int(wp_hp));
        a.set("triggers_phase", JVal::make_cstr(phase_trigger));
    }
    return a;
}

JVal make_attack_spec(const char *id, const char *mode, const char *socket_role,
                      double speed, double gravity, double splash_r, double dmg,
                      double target_dist, int fan_count = 1, double fan_deg = 0.0,
                      double homing_turn_deg_s = 0.0)
{
    JVal o = JVal::make_obj();
    o.set("id", JVal::make_cstr(id));
    o.set("mode", JVal::make_cstr(mode)); /* "ballistic", "gravity", "homing", "burst_fan" */
    o.set("socket_role", JVal::make_cstr(socket_role));
    o.set("speed", JVal::make_num(speed));
    o.set("gravity", JVal::make_num(gravity));
    o.set("splash_radius", JVal::make_num(splash_r));
    o.set("damage", JVal::make_num(dmg));
    o.set("target_distance", JVal::make_num(target_dist));
    o.set("fan_count", JVal::make_int(fan_count));
    o.set("fan_angle_deg", JVal::make_num(fan_deg));
    o.set("homing_turn_deg_s", JVal::make_num(homing_turn_deg_s));
    return o;
}

JVal make_default_bone_roles(bool custom_rig)
{
    JVal r = JVal::make_obj();
    if (custom_rig) {
        r.set("origin", JVal::make_cstr("origin"));
        r.set("hips",   JVal::make_cstr("pelvis"));
        r.set("spine",  JVal::make_cstr("chest"));
        r.set("head",   JVal::make_cstr("head"));
        r.set("hand_l", JVal::make_cstr("arm_l"));
        r.set("hand_r", JVal::make_cstr("arm_r"));
        r.set("muzzle", JVal::make_cstr("elbow_r"));
    } else {
        r.set("origin", JVal::make_cstr("origin"));
        r.set("hips",   JVal::make_cstr("hips"));
        r.set("spine",  JVal::make_cstr("spine_02"));
        r.set("head",   JVal::make_cstr("head"));
        r.set("hand_l", JVal::make_cstr("left_hand"));
        r.set("hand_r", JVal::make_cstr("right_hand"));
        r.set("muzzle", JVal::make_cstr("tag_muzzle"));
    }
    return r;
}

bool build_enemy_template_doc(const std::string &slug, const std::string &tpl_in, JVal &out, df_diag_list_t *diags)
{
    std::string tpl = to_lower_ascii(tpl_in.empty() ? "kitbash_shield_knight" : tpl_in);
    if (tpl != "kitbash_shield_knight" && tpl != "kitbash_cyber_imp" &&
        tpl != "custom_rig_boss" && tpl != "flying_artillery") {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_ENEMY_UNKNOWN_TEMPLATE", slug.c_str(), 0,
                    "Unknown enemy template (expected kitbash_shield_knight, kitbash_cyber_imp, custom_rig_boss, or flying_artillery).");
        return false;
    }

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.composer.enemy/1"));
    out.set("domain", JVal::make_cstr("enemy"));
    out.set("name", JVal::make_str(slug));
    out.set("template", JVal::make_str(tpl));

    JVal attaches = JVal::make_arr();
    JVal attacks  = JVal::make_arr();

    if (tpl == "kitbash_shield_knight") {
        out.set("title", JVal::make_cstr("Aegis Shield Knight"));
        out.set("description", JVal::make_cstr("Armored Hell Knight kitbash carrying a breakable energy shield and argent plasma lance."));
        out.set("rig_mode", JVal::make_cstr("kitbash"));
        out.set("base_standin", JVal::make_cstr("hellknight"));
        out.set("is_flying", JVal::make_bool(false));
        out.set("scale", JVal::make_num(1.18));
        out.set("health", JVal::make_int(1650));
        out.set("height", JVal::make_num(128.0));
        out.set("fov", JVal::make_num(130.0));
        out.set("chainsaw_fuel", JVal::make_int(3));
        out.set("stagger_threshold_pct", JVal::make_num(26.0));
        out.set("glory_kill_threshold_pct", JVal::make_num(22.0));
        double tint[4] = { 0.22, 1.45, 2.80, 1.0 };
        out.set("emissive_tint_rgba", make_double_arr(tint, 4));
        out.set("bone_roles", make_default_bone_roles(false));

        attaches.push(make_attachment("aegis_buckler", "shield", "hand_l", 8.0, 14.0, 0.0, 26.0, true, 420, "phase2_enrage"));
        attaches.push(make_attachment("argent_lance", "weapon", "hand_r", 12.0, -12.0, 4.0, 14.0, false, 0, ""));
        attaches.push(make_attachment("dorsal_pylon", "weakpoint", "spine", -10.0, 0.0, 14.0, 12.0, true, 280, "phase2_enrage"));

        attacks.push(make_attack_spec("lance_bolt", "ballistic", "muzzle", 1150.0, 0.0, 96.0, 34.0, 680.0));
        attacks.push(make_attack_spec("shield_arc_wave", "burst_fan", "hand_l", 860.0, 0.0, 72.0, 22.0, 560.0, 3, 28.0));
    } else if (tpl == "kitbash_cyber_imp") {
        out.set("title", JVal::make_cstr("Cybernetic Siege Imp"));
        out.set("description", JVal::make_cstr("Fast cyber-augmented Imp kitbash with wrist plasma scattergun and lobbed arc charges."));
        out.set("rig_mode", JVal::make_cstr("kitbash"));
        out.set("base_standin", JVal::make_cstr("imp"));
        out.set("is_flying", JVal::make_bool(false));
        out.set("scale", JVal::make_num(1.06));
        out.set("health", JVal::make_int(420));
        out.set("height", JVal::make_num(80.0));
        out.set("fov", JVal::make_num(135.0));
        out.set("chainsaw_fuel", JVal::make_int(1));
        out.set("stagger_threshold_pct", JVal::make_num(35.0));
        out.set("glory_kill_threshold_pct", JVal::make_num(30.0));
        double tint[4] = { 2.90, 0.42, 0.18, 1.0 };
        out.set("emissive_tint_rgba", make_double_arr(tint, 4));
        out.set("bone_roles", make_default_bone_roles(false));

        attaches.push(make_attachment("wrist_emitter", "weapon", "hand_r", 10.0, -8.0, 2.0, 10.0, false, 0, ""));
        attaches.push(make_attachment("spine_capacitor", "weakpoint", "spine", -8.0, 0.0, 8.0, 10.0, true, 140, "phase2_enrage"));

        attacks.push(make_attack_spec("cyber_tri_fan", "burst_fan", "muzzle", 980.0, 0.0, 56.0, 18.0, 620.0, 3, 22.0));
        attacks.push(make_attack_spec("slag_lob", "gravity", "hand_l", 720.0, 680.0, 128.0, 28.0, 580.0));
    } else if (tpl == "custom_rig_boss") {
        out.set("title", JVal::make_cstr("Harbinger Custom-Rig Overlord"));
        out.set("description", JVal::make_cstr("From-scratch custom .glb boss with 7 mapped bone roles, 20 wound3Pos spheres, and Zero-Havok ragdoll."));
        out.set("rig_mode", JVal::make_cstr("custom_rig"));
        out.set("rig_source_path", JVal::make_str(".studio/sources/actors/" + slug + ".glb"));
        out.set("base_standin", JVal::make_cstr("baron"));
        out.set("is_flying", JVal::make_bool(false));
        out.set("scale", JVal::make_num(1.32));
        out.set("health", JVal::make_int(4800));
        out.set("height", JVal::make_num(152.0));
        out.set("fov", JVal::make_num(140.0));
        out.set("chainsaw_fuel", JVal::make_int(5));
        out.set("stagger_threshold_pct", JVal::make_num(18.0));
        out.set("glory_kill_threshold_pct", JVal::make_num(15.0));
        out.set("ragdoll_total_mass", JVal::make_num(320.0));
        double tint[4] = { 3.60, 0.85, 0.20, 1.0 };
        out.set("emissive_tint_rgba", make_double_arr(tint, 4));
        out.set("bone_roles", make_default_bone_roles(true));

        attaches.push(make_attachment("crucible_canon", "weapon", "muzzle", 14.0, -14.0, 2.0, 16.0, false, 0, ""));
        attaches.push(make_attachment("chest_siphon_core", "weakpoint", "spine", 12.0, 0.0, 6.0, 15.0, true, 900, "phase2_enrage"));
        attaches.push(make_attachment("crown_resonator", "prop", "head", 0.0, 0.0, 10.0, 11.0, false, 0, ""));

        attacks.push(make_attack_spec("seeker_swarm", "homing", "muzzle", 780.0, 0.0, 110.0, 40.0, 740.0, 1, 0.0, 95.0));
        attacks.push(make_attack_spec("hell_mortar", "gravity", "hand_l", 820.0, 760.0, 180.0, 52.0, 700.0));
        attacks.push(make_attack_spec("overlord_nova", "burst_fan", "spine", 920.0, 0.0, 88.0, 30.0, 640.0, 5, 48.0));
    } else {
        /* flying_artillery */
        out.set("title", JVal::make_cstr("Bile Bombardier Cacodemon"));
        out.set("description", JVal::make_cstr("3D airborne artillery demon kitbash launching high-arc gravity shells and homing seekers."));
        out.set("rig_mode", JVal::make_cstr("kitbash"));
        out.set("base_standin", JVal::make_cstr("cacodemon"));
        out.set("is_flying", JVal::make_bool(true));
        out.set("flight_hover_z", JVal::make_num(160.0));
        out.set("scale", JVal::make_num(1.24));
        out.set("health", JVal::make_int(1250));
        out.set("height", JVal::make_num(108.0));
        out.set("fov", JVal::make_num(150.0));
        out.set("chainsaw_fuel", JVal::make_int(3));
        out.set("stagger_threshold_pct", JVal::make_num(28.0));
        out.set("glory_kill_threshold_pct", JVal::make_num(24.0));
        double tint[4] = { 0.35, 2.65, 0.72, 1.0 };
        out.set("emissive_tint_rgba", make_double_arr(tint, 4));
        out.set("bone_roles", make_default_bone_roles(false));

        attaches.push(make_attachment("port_mortar_pod", "weapon", "hand_l", 6.0, 22.0, 8.0, 16.0, false, 0, ""));
        attaches.push(make_attachment("starboard_mortar_pod", "weapon", "hand_r", 6.0, -22.0, 8.0, 16.0, false, 0, ""));
        attaches.push(make_attachment("ventral_bile_sac", "weakpoint", "hips", 4.0, 0.0, -14.0, 18.0, true, 340, "phase2_enrage"));

        attacks.push(make_attack_spec("artillery_arc_shell", "gravity", "muzzle", 790.0, 740.0, 196.0, 45.0, 760.0));
        attacks.push(make_attack_spec("bile_homing_orb", "homing", "muzzle", 680.0, 0.0, 120.0, 32.0, 720.0, 1, 0.0, 85.0));
    }

    out.set("attachments", std::move(attaches));
    out.set("attacks", std::move(attacks));
    return true;
}

struct RolePose {
    const char *role;
    double pos[3];
};

void compute_role_world_positions(const JVal &doc, RolePose out_roles[7])
{
    const double sc = std::clamp(doc.num_or("scale", 1.0), 0.25, 4.0);
    const double hover_z = doc.bool_or("is_flying", false) ? doc.num_or("flight_hover_z", 160.0) : 0.0;

    const RolePose base[7] = {
        { "origin", {  0.0,   0.0,  0.0 + hover_z } },
        { "hips",   {  0.0,   0.0, 38.0 * sc + hover_z } },
        { "spine",  {  2.0 * sc, 0.0, 58.0 * sc + hover_z } },
        { "head",   {  4.0 * sc, 0.0, 76.0 * sc + hover_z } },
        { "hand_l", {  8.0 * sc,  20.0 * sc, 54.0 * sc + hover_z } },
        { "hand_r", {  8.0 * sc, -20.0 * sc, 54.0 * sc + hover_z } },
        { "muzzle", { 18.0 * sc, -16.0 * sc, 56.0 * sc + hover_z } }
    };
    for (int i = 0; i < 7; ++i) out_roles[i] = base[i];
}

void lookup_role_pos(const RolePose roles[7], const std::string &role_name, double out_xyz[3])
{
    for (int i = 0; i < 7; ++i) {
        if (_stricmp(roles[i].role, role_name.c_str()) == 0) {
            out_xyz[0] = roles[i].pos[0];
            out_xyz[1] = roles[i].pos[1];
            out_xyz[2] = roles[i].pos[2];
            return;
        }
    }
    out_xyz[0] = roles[6].pos[0];
    out_xyz[1] = roles[6].pos[1];
    out_xyz[2] = roles[6].pos[2];
}

JVal evaluate_enemy_preview_dom(const JVal &doc)
{
    std::string slug = sanitize_slug(doc.str_or("name", "custom_enemy"), "custom_enemy");
    std::string rig_mode = doc.str_or("rig_mode", "kitbash");
    double sc = std::clamp(doc.num_or("scale", 1.0), 0.25, 4.0);

    RolePose roles[7];
    compute_role_world_positions(doc, roles);

    const JVal *br_obj = doc.get("bone_roles");
    JVal bone_roles_out = JVal::make_arr();
    for (int i = 0; i < 7; ++i) {
        std::string jname = (br_obj && br_obj->is_obj())
            ? br_obj->str_or(roles[i].role, roles[i].role)
            : std::string(roles[i].role);
        JVal ro = JVal::make_obj();
        ro.set("role", JVal::make_cstr(roles[i].role));
        ro.set("joint", JVal::make_str(jname));
        ro.set("pos", make_double_arr(roles[i].pos, 3));
        bone_roles_out.push(std::move(ro));
    }

    /* Bone-socketed attachments & weakpoints */
    JVal attach_out = JVal::make_arr();
    const JVal *a_in = doc.get("attachments");
    if (a_in && a_in->is_arr()) {
        for (const auto &a : a_in->arr) {
            std::string role = a.str_or("bone_role", "spine");
            double base_p[3];
            lookup_role_pos(roles, role, base_p);
            double off_def[3] = { 0.0, 0.0, 0.0 };
            double off[3];
            parse_double_arr(a.get("offset_xyz"), off, 3, off_def);
            double wp[3] = { base_p[0] + off[0] * sc, base_p[1] + off[1] * sc, base_p[2] + off[2] * sc };

            JVal ao = JVal::make_obj();
            ao.set("id", JVal::make_str(a.str_or("id", "attach")));
            ao.set("kind", JVal::make_str(a.str_or("kind", "prop")));
            ao.set("bone_role", JVal::make_str(role));
            ao.set("pos", make_double_arr(wp, 3));
            ao.set("radius", JVal::make_num(a.num_or("radius", 12.0) * sc));
            bool is_wp = a.bool_or("breakable_weakpoint", false);
            ao.set("breakable_weakpoint", JVal::make_bool(is_wp));
            if (is_wp) {
                ao.set("weakpoint_hp", JVal::make_int(a.int_or("weakpoint_hp", 250)));
                ao.set("triggers_phase", JVal::make_str(a.str_or("triggers_phase", "phase2_enrage")));
            }
            attach_out.push(std::move(ao));
        }
    }

    /* Auto-fitted 20 wound3PosA..T spheres (16 general + 4 special I, J, S, T) */
    JVal wounds_out = JVal::make_arr();
    for (int wi = 0; wi < 20; ++wi) {
        char slot = static_cast<char>('A' + wi);
        bool is_special = (slot == 'I' || slot == 'J' || slot == 'S' || slot == 'T');
        const char *role = (wi < 3) ? "head" : (wi < 9) ? "spine" : (wi < 13) ? "hips" : (wi < 17) ? "hand_l" : "hand_r";
        double bp[3];
        lookup_role_pos(roles, role, bp);
        double ang = static_cast<double>(wi) * 1.15;
        double wp[3] = {
            bp[0] + std::cos(ang) * 4.0 * sc,
            bp[1] + std::sin(ang) * 6.0 * sc,
            bp[2] + ((wi % 3) - 1) * 3.5 * sc
        };
        double rad = ((wi < 3) ? 7.5 : 10.5) * sc;

        JVal wo = JVal::make_obj();
        std::string parm = std::string("wound3Pos") + slot;
        wo.set("parm", JVal::make_str(parm));
        wo.set("slot", JVal::make_str(std::string(1u, slot)));
        wo.set("pool", JVal::make_cstr(is_special ? "special_4" : "general_16"));
        wo.set("bone_role", JVal::make_cstr(role));
        wo.set("pos", make_double_arr(wp, 3));
        wo.set("radius", JVal::make_num(rad));
        wounds_out.push(std::move(wo));
    }

    /* Zero-Havok ragdoll body summary */
    JVal ragdoll_out = JVal::make_arr();
    {
        static const char *const kAfRoles[6] = { "hips", "spine", "head", "hand_l", "hand_r", "muzzle" };
        static const char *const kAfNames[6] = { "body_pelvis", "body_chest", "body_head", "body_arm_l", "body_arm_r", "body_forearm_r" };
        for (int bi = 0; bi < 6; ++bi) {
            double bp[3];
            lookup_role_pos(roles, kAfRoles[bi], bp);
            JVal bo = JVal::make_obj();
            bo.set("name", JVal::make_cstr(kAfNames[bi]));
            bo.set("bone_role", JVal::make_cstr(kAfRoles[bi]));
            bo.set("pos", make_double_arr(bp, 3));
            bo.set("hinge_child_local_y_cos", JVal::make_num(1.0));
            ragdoll_out.push(std::move(bo));
        }
    }

    /* 3D Projectile Trajectory Arcs & Splash Spheres */
    JVal trajs_out = JVal::make_arr();
    JVal splashes_out = JVal::make_arr();
    const JVal *atk_arr = doc.get("attacks");
    if (atk_arr && atk_arr->is_arr()) {
        for (size_t ai = 0; ai < atk_arr->arr.size(); ++ai) {
            const JVal &atk = atk_arr->arr[ai];
            std::string aid = atk.str_or("id", ("attack_" + std::to_string(ai)).c_str());
            std::string mode = to_lower_ascii(atk.str_or("mode", "ballistic"));
            std::string srole = atk.str_or("socket_role", "muzzle");
            double spd = std::max(120.0, atk.num_or("speed", 900.0));
            double grav = std::max(0.0, atk.num_or("gravity", (mode == "gravity") ? 720.0 : 0.0));
            double splash_r = std::max(0.0, atk.num_or("splash_radius", 96.0));
            double dist = std::max(120.0, atk.num_or("target_distance", 640.0));
            int fan_n = (mode == "burst_fan") ? std::clamp(static_cast<int>(atk.int_or("fan_count", 3)), 2, 9) : 1;
            double fan_deg = atk.num_or("fan_angle_deg", 26.0);

            double start_p[3];
            lookup_role_pos(roles, srole, start_p);

            for (int fi = 0; fi < fan_n; ++fi) {
                double yaw_deg = 0.0;
                if (fan_n > 1) {
                    double u = static_cast<double>(fi) / static_cast<double>(fan_n - 1) - 0.5;
                    yaw_deg = u * fan_deg;
                }
                double yaw_rad = yaw_deg * (3.14159265358979323846 / 180.0);
                double dir_x = std::cos(yaw_rad);
                double dir_y = std::sin(yaw_rad);

                const int kSteps = 24;
                JVal pts = JVal::make_arr();
                double impact_p[3] = { start_p[0] + dist * dir_x, start_p[1] + dist * dir_y, 0.0 };
                double apex_z = start_p[2];
                double flight_t = dist / spd;

                if (mode == "gravity") {
                    double g_eff = std::max(200.0, grav);
                    flight_t = std::max(0.35, dist / (spd * 0.78));
                    /* Solve initial vz so z(flight_t) == 0: start_z + vz*T - 0.5*g*T^2 = 0 */
                    double vz0 = (0.5 * g_eff * flight_t * flight_t - start_p[2]) / flight_t;
                    double vx = (dist * dir_x) / flight_t;
                    double vy = (dist * dir_y) / flight_t;
                    for (int s = 0; s <= kSteps; ++s) {
                        double t = flight_t * (static_cast<double>(s) / static_cast<double>(kSteps));
                        double p[3] = {
                            start_p[0] + vx * t,
                            start_p[1] + vy * t,
                            std::max(0.0, start_p[2] + vz0 * t - 0.5 * g_eff * t * t)
                        };
                        if (p[2] > apex_z) apex_z = p[2];
                        pts.push(make_double_arr(p, 3));
                        if (s == kSteps) { impact_p[0] = p[0]; impact_p[1] = p[1]; impact_p[2] = p[2]; }
                    }
                } else if (mode == "homing") {
                    double tgt[3] = { start_p[0] + dist, 96.0, 46.0 };
                    double pos[3] = { start_p[0], start_p[1], start_p[2] };
                    /* Launch with upward/sideways loft so homing curve is clearly visible in 3D */
                    double vel[3] = { spd * 0.82, -spd * 0.34, spd * 0.45 };
                    double dt = (dist / spd) * 1.15 / static_cast<double>(kSteps);
                    double turn_rate = std::max(45.0, atk.num_or("homing_turn_deg_s", 90.0)) * (3.14159265358979323846 / 180.0);
                    pts.push(make_double_arr(pos, 3));
                    for (int s = 1; s <= kSteps; ++s) {
                        double to_t[3] = { tgt[0] - pos[0], tgt[1] - pos[1], tgt[2] - pos[2] };
                        double tl = std::sqrt(to_t[0] * to_t[0] + to_t[1] * to_t[1] + to_t[2] * to_t[2]);
                        if (tl > 1e-4) {
                            to_t[0] /= tl; to_t[1] /= tl; to_t[2] /= tl;
                            double blend = std::min(1.0, turn_rate * dt * 2.2);
                            vel[0] = (1.0 - blend) * vel[0] + blend * (to_t[0] * spd);
                            vel[1] = (1.0 - blend) * vel[1] + blend * (to_t[1] * spd);
                            vel[2] = (1.0 - blend) * vel[2] + blend * (to_t[2] * spd);
                            double vl = std::sqrt(vel[0] * vel[0] + vel[1] * vel[1] + vel[2] * vel[2]);
                            if (vl > 1e-4) {
                                vel[0] = (vel[0] / vl) * spd;
                                vel[1] = (vel[1] / vl) * spd;
                                vel[2] = (vel[2] / vl) * spd;
                            }
                        }
                        pos[0] += vel[0] * dt;
                        pos[1] += vel[1] * dt;
                        pos[2] = std::max(4.0, pos[2] + vel[2] * dt);
                        if (pos[2] > apex_z) apex_z = pos[2];
                        pts.push(make_double_arr(pos, 3));
                    }
                    impact_p[0] = pos[0]; impact_p[1] = pos[1]; impact_p[2] = pos[2];
                    flight_t = dt * static_cast<double>(kSteps);
                } else {
                    /* ballistic or burst_fan ray aiming toward Slayer chest height (42u) at dist */
                    double end_z = 42.0;
                    for (int s = 0; s <= kSteps; ++s) {
                        double u = static_cast<double>(s) / static_cast<double>(kSteps);
                        double p[3] = {
                            start_p[0] + (dist * dir_x) * u,
                            start_p[1] + (dist * dir_y) * u,
                            start_p[2] * (1.0 - u) + end_z * u
                        };
                        if (p[2] > apex_z) apex_z = p[2];
                        pts.push(make_double_arr(p, 3));
                        if (s == kSteps) { impact_p[0] = p[0]; impact_p[1] = p[1]; impact_p[2] = p[2]; }
                    }
                }

                JVal tr = JVal::make_obj();
                tr.set("attack_id", JVal::make_str(fan_n > 1 ? (aid + "_" + std::to_string(fi)) : aid));
                tr.set("mode", JVal::make_str(mode));
                tr.set("socket_role", JVal::make_str(srole));
                tr.set("speed", JVal::make_num(spd));
                tr.set("flight_time_s", JVal::make_num(flight_t));
                tr.set("apex_z", JVal::make_num(apex_z));
                tr.set("splash_radius", JVal::make_num(splash_r));
                tr.set("impact_xyz", make_double_arr(impact_p, 3));
                tr.set("points", std::move(pts));
                trajs_out.push(std::move(tr));

                if (splash_r > 0.0) {
                    JVal sp = JVal::make_obj();
                    sp.set("attack_id", JVal::make_str(fan_n > 1 ? (aid + "_" + std::to_string(fi)) : aid));
                    sp.set("center", make_double_arr(impact_p, 3));
                    sp.set("radius", JVal::make_num(splash_r));
                    splashes_out.push(std::move(sp));
                }
            }
        }
    }

    JVal res = JVal::make_obj();
    res.set("ok", JVal::make_bool(true));
    res.set("domain", JVal::make_cstr("enemy"));
    res.set("name", JVal::make_str(slug));
    res.set("rig_mode", JVal::make_str(rig_mode));
    res.set("base_standin", JVal::make_str(doc.str_or("base_standin", "hellknight")));
    res.set("is_flying", JVal::make_bool(doc.bool_or("is_flying", false)));
    res.set("scale", JVal::make_num(sc));
    res.set("bone_roles", std::move(bone_roles_out));
    res.set("attachments", std::move(attach_out));
    res.set("wound_spheres", std::move(wounds_out));
    res.set("ragdoll_bodies", std::move(ragdoll_out));
    res.set("trajectories", std::move(trajs_out));
    res.set("splash_spheres", std::move(splashes_out));
    return res;
}

void put_le16_u8(uint8_t *p, unsigned v) { p[0] = static_cast<uint8_t>(v & 0xFFu); p[1] = static_cast<uint8_t>(v >> 8); }
void put_le32_u8(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v & 0xFFu);
    p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[3] = static_cast<uint8_t>(v >> 24);
}
void put_be32_u8(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v >> 24);
    p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[3] = static_cast<uint8_t>(v & 0xFFu);
}

/* Emit opaque 8x8 BC3 (FMT_DXT5 = 11) BIM v7 texture for custom-rig actor skin */
bool emit_custom_rig_bimage(const char *mod_dir, const std::string &rel, df_diag_list_t *diags)
{
    const uint32_t w = 8u, h = 8u, payload_sz = 64u;
    uint8_t buf[62 + 64];
    std::memset(buf, 0, sizeof(buf));
    put_be32_u8(buf + 4, 0x074D4942u); /* BIM v7 */
    put_be32_u8(buf + 16, w);
    put_be32_u8(buf + 20, h);
    put_be32_u8(buf + 24, 1u);
    buf[32] = 11u; /* FMT_DXT5 */
    put_be32_u8(buf + 42 + 8, w);
    put_be32_u8(buf + 42 + 12, h);
    put_be32_u8(buf + 42 + 16, payload_sz);
    uint8_t *pix = buf + 62;
    for (int blk = 0; blk < 4; ++blk) {
        uint8_t *b = pix + blk * 16;
        b[0] = 255u;
        b[1] = 255u;
        put_le16_u8(b + 8, 0xA145u);
        put_le16_u8(b + 10, 0x50A2u);
    }
    return write_bytes_transactional(mod_dir, rel, buf, sizeof(buf), "composer.enemy.bimage", diags);
}

/* Synthesize a clean skinned multi-bone .glb matching the mapped bone_roles if the user has not
 * yet dropped an external .glb/.fbx at rig_source_path, so custom_rig_boss compiles end-to-end! */
bool emit_starter_custom_rig_glb(const char *mod_dir, const std::string &rel_glb,
                                 const JVal &doc, df_diag_list_t *diags)
{
    const JVal *br = doc.get("bone_roles");
    std::string j_hips   = (br && br->is_obj()) ? br->str_or("hips", "pelvis")    : "pelvis";
    std::string j_spine  = (br && br->is_obj()) ? br->str_or("spine", "chest")    : "chest";
    std::string j_head   = (br && br->is_obj()) ? br->str_or("head", "head")      : "head";
    std::string j_hand_l = (br && br->is_obj()) ? br->str_or("hand_l", "arm_l")   : "arm_l";
    std::string j_hand_r = (br && br->is_obj()) ? br->str_or("hand_r", "arm_r")   : "arm_r";
    std::string j_muzzle = (br && br->is_obj()) ? br->str_or("muzzle", "elbow_r") : "elbow_r";

    struct Vtx {
        float pos[3];
        float nrm[3];
        float uv[2];
        uint16_t j[4];
        float w[4];
    };

    const float sc = static_cast<float>(std::clamp(doc.num_or("scale", 1.25), 0.5, 2.5));
    const float x0 = -20.0f * sc, x1 = 20.0f * sc;
    const float y0 = 0.0f,        y1 = 88.0f * sc;
    const float z0 = -16.0f * sc, z1 = 16.0f * sc;

    struct FaceDef { float n[3]; float c[4][3]; };
    const FaceDef faces[6] = {
        {{ 0, 0, 1}, {{x0,y0,z1}, {x1,y0,z1}, {x1,y1,z1}, {x0,y1,z1}}},
        {{ 0, 0,-1}, {{x1,y0,z0}, {x0,y0,z0}, {x0,y1,z0}, {x1,y1,z0}}},
        {{ 1, 0, 0}, {{x1,y0,z1}, {x1,y0,z0}, {x1,y1,z0}, {x1,y1,z1}}},
        {{-1, 0, 0}, {{x0,y0,z0}, {x0,y0,z1}, {x0,y1,z1}, {x0,y1,z0}}},
        {{ 0, 1, 0}, {{x0,y1,z1}, {x1,y1,z1}, {x1,y1,z0}, {x0,y1,z0}}},
        {{ 0,-1, 0}, {{x0,y0,z0}, {x1,y0,z0}, {x1,y0,z1}, {x0,y0,z1}}}
    };

    std::vector<Vtx> verts;
    std::vector<uint16_t> indices;
    for (int f = 0; f < 6; ++f) {
        uint16_t base = static_cast<uint16_t>(verts.size());
        const float uvs[4][2] = {{0.1f,0.1f}, {0.9f,0.1f}, {0.9f,0.9f}, {0.1f,0.9f}};
        for (int k = 0; k < 4; ++k) {
            Vtx v{};
            std::memcpy(v.pos, faces[f].c[k], 12);
            std::memcpy(v.nrm, faces[f].n, 12);
            v.uv[0] = uvs[k][0];
            v.uv[1] = uvs[k][1];
            if (v.pos[1] > 44.0f * sc) {
                v.j[0] = 1; v.j[1] = 2; v.j[2] = 4; v.j[3] = 0;
                v.w[0] = 0.60f; v.w[1] = 0.30f; v.w[2] = 0.10f; v.w[3] = 0.0f;
            } else {
                v.j[0] = 0; v.j[1] = 1; v.j[2] = 0; v.j[3] = 0;
                v.w[0] = 0.75f; v.w[1] = 0.25f; v.w[2] = 0.0f; v.w[3] = 0.0f;
            }
            verts.push_back(v);
        }
        indices.push_back(base + 0); indices.push_back(base + 1); indices.push_back(base + 2);
        indices.push_back(base + 0); indices.push_back(base + 2); indices.push_back(base + 3);
    }

    const int num_skin_joints = 7;
    std::vector<float> ibms(num_skin_joints * 16, 0.0f);
    for (int j = 0; j < num_skin_joints; ++j) {
        ibms[j * 16 + 0]  = 1.0f;
        ibms[j * 16 + 5]  = 1.0f;
        ibms[j * 16 + 10] = 1.0f;
        ibms[j * 16 + 15] = 1.0f;
    }

    std::vector<uint8_t> bin;
    auto append_aligned = [&](const void *ptr, size_t sz) -> std::pair<size_t, size_t> {
        while (bin.size() % 4u != 0u) bin.push_back(0u);
        size_t off = bin.size();
        const uint8_t *b = static_cast<const uint8_t *>(ptr);
        bin.insert(bin.end(), b, b + sz);
        return { off, sz };
    };

    std::vector<float> pos_buf, nrm_buf, uv_buf, wgt_buf;
    std::vector<uint16_t> jnt_buf;
    for (const auto &v : verts) {
        pos_buf.insert(pos_buf.end(), { v.pos[0], v.pos[1], v.pos[2] });
        nrm_buf.insert(nrm_buf.end(), { v.nrm[0], v.nrm[1], v.nrm[2] });
        uv_buf.insert(uv_buf.end(),   { v.uv[0],  v.uv[1] });
        jnt_buf.insert(jnt_buf.end(), { v.j[0], v.j[1], v.j[2], v.j[3] });
        wgt_buf.insert(wgt_buf.end(), { v.w[0], v.w[1], v.w[2], v.w[3] });
    }

    auto bv_pos = append_aligned(pos_buf.data(), pos_buf.size() * 4u);
    auto bv_nrm = append_aligned(nrm_buf.data(), nrm_buf.size() * 4u);
    auto bv_uv  = append_aligned(uv_buf.data(),  uv_buf.size()  * 4u);
    auto bv_jnt = append_aligned(jnt_buf.data(), jnt_buf.size() * 2u);
    auto bv_wgt = append_aligned(wgt_buf.data(), wgt_buf.size() * 4u);
    auto bv_idx = append_aligned(indices.data(), indices.size() * 2u);
    auto bv_ibm = append_aligned(ibms.data(),    ibms.size()    * 4u);
    while (bin.size() % 4u != 0u) bin.push_back(0u);

    std::ostringstream js;
    js << "{"
       << "\"asset\":{\"version\":\"2.0\"},"
       << "\"scene\":0,"
       << "\"scenes\":[{\"nodes\":[0,7]}],"
       << "\"nodes\":["
       << "{\"name\":\"" << escape_decl_str(j_hips)   << "\",\"translation\":[0,38,0],\"children\":[1,6]},"
       << "{\"name\":\"" << escape_decl_str(j_spine)  << "\",\"translation\":[0,18,0],\"children\":[2,3,4]},"
       << "{\"name\":\"" << escape_decl_str(j_head)   << "\",\"translation\":[0,18,1]},"
       << "{\"name\":\"" << escape_decl_str(j_hand_l) << "\",\"translation\":[-16,2,0]},"
       << "{\"name\":\"" << escape_decl_str(j_hand_r) << "\",\"translation\":[16,2,0],\"children\":[5]},"
       << "{\"name\":\"" << escape_decl_str(j_muzzle) << "\",\"translation\":[10,0,2]},"
       << "{\"name\":\"leg_anchor\",\"translation\":[0,-18,0]},"
       << "{\"name\":\"boss_skinned_mesh\",\"mesh\":0,\"skin\":0}"
       << "],"
       << "\"skins\":[{\"joints\":[0,1,2,3,4,5,6],\"inverseBindMatrices\":6,\"skeleton\":0}],"
       << "\"meshes\":[{\"name\":\"boss_body\",\"primitives\":[{"
       << "\"attributes\":{\"POSITION\":0,\"NORMAL\":1,\"TEXCOORD_0\":2,\"JOINTS_0\":3,\"WEIGHTS_0\":4},"
       << "\"indices\":5}]}],"
       << "\"buffers\":[{\"byteLength\":" << bin.size() << "}],"
       << "\"bufferViews\":["
       << "{\"buffer\":0,\"byteOffset\":" << bv_pos.first << ",\"byteLength\":" << bv_pos.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_nrm.first << ",\"byteLength\":" << bv_nrm.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_uv.first  << ",\"byteLength\":" << bv_uv.second  << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_jnt.first << ",\"byteLength\":" << bv_jnt.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_wgt.first << ",\"byteLength\":" << bv_wgt.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_idx.first << ",\"byteLength\":" << bv_idx.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_ibm.first << ",\"byteLength\":" << bv_ibm.second << "}"
       << "],"
       << "\"accessors\":["
       << "{\"bufferView\":0,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC3\","
       << "\"min\":[" << x0 << "," << y0 << "," << z0 << "],\"max\":[" << x1 << "," << y1 << "," << z1 << "]},"
       << "{\"bufferView\":1,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC3\"},"
       << "{\"bufferView\":2,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC2\"},"
       << "{\"bufferView\":3,\"componentType\":5123,\"count\":" << verts.size() << ",\"type\":\"VEC4\"},"
       << "{\"bufferView\":4,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC4\"},"
       << "{\"bufferView\":5,\"componentType\":5123,\"count\":" << indices.size() << ",\"type\":\"SCALAR\"},"
       << "{\"bufferView\":6,\"componentType\":5126,\"count\":" << num_skin_joints << ",\"type\":\"MAT4\"}"
       << "]}";

    std::string json_str = js.str();
    while (json_str.size() % 4u != 0u) json_str.push_back(' ');

    uint32_t total_len = 12u + 8u + static_cast<uint32_t>(json_str.size()) + 8u + static_cast<uint32_t>(bin.size());
    std::vector<uint8_t> glb(total_len);
    put_le32_u8(glb.data() + 0,  0x46546C67u); /* "glTF" */
    put_le32_u8(glb.data() + 4,  2u);
    put_le32_u8(glb.data() + 8,  total_len);
    put_le32_u8(glb.data() + 12, static_cast<uint32_t>(json_str.size()));
    put_le32_u8(glb.data() + 16, 0x4E4F534Au); /* "JSON" */
    std::memcpy(glb.data() + 20, json_str.data(), json_str.size());
    size_t bin_hdr = 20u + json_str.size();
    put_le32_u8(glb.data() + bin_hdr + 0, static_cast<uint32_t>(bin.size()));
    put_le32_u8(glb.data() + bin_hdr + 4, 0x004E4942u); /* "BIN\0" */
    std::memcpy(glb.data() + bin_hdr + 8, bin.data(), bin.size());

    return write_bytes_transactional(mod_dir, rel_glb, glb.data(), glb.size(), "composer.enemy.glb", diags);
}

std::string normalize_enemy_standin(const std::string &raw)
{
    std::string s = to_lower_ascii(raw);
    static const char *const kAllowed[] = {
        "imp", "zombie", "hellknight", "pinky", "revenant", "cacodemon",
        "lostsoul", "mancubus", "baron", "cybermancubus", "spectre", "summoner"
    };
    for (const char *a : kAllowed) {
        if (s == a) return s;
    }
    return "hellknight";
}

int normalize_chainsaw_fuel(int64_t f)
{
    if (f == 1 || f == 3 || f == 5 || f == 10) return static_cast<int>(f);
    if (f <= 2) return 1;
    if (f <= 4) return 3;
    if (f <= 7) return 5;
    return 10;
}

JVal build_enemy_fsm_doc(const std::string &slug, const JVal &doc)
{
    double tint_def[4] = { 0.4, 1.5, 2.6, 1.0 };
    double tint[4];
    parse_double_arr(doc.get("emissive_tint_rgba"), tint, 4, tint_def);
    int stagger_hp = std::clamp(static_cast<int>(std::llround(doc.num_or("stagger_threshold_pct", 25.0))), 5, 60);
    int phase_hp = 55;

    JVal root = JVal::make_obj();
    root.set("format", JVal::make_cstr("doomforge.fsm/1"));
    root.set("schema", JVal::make_cstr("doomforge.vscript/1"));
    root.set("kind", JVal::make_cstr("fsm"));
    root.set("name", JVal::make_str(slug));
    root.set("template", JVal::make_str(doc.str_or("template", "enemy-boss")));
    root.set("output", JVal::make_str("scripts/" + slug + "_fsm.lua"));
    root.set("target_decl", JVal::make_str("entities/" + slug + ".decl"));
    root.set("entity_def", JVal::make_str(slug));
    root.set("initial", JVal::make_cstr("idle"));

    auto make_call = [](const char *fn, JVal args) {
        JVal c = JVal::make_obj();
        c.set("call", JVal::make_cstr(fn));
        c.set("args", std::move(args));
        return c;
    };

    JVal states = JVal::make_arr();
    /* 1. idle */
    {
        JVal s = JVal::make_obj();
        s.set("id", JVal::make_cstr("idle"));
        s.set("name", JVal::make_cstr("Spawn & Guard"));
        s.set("x", JVal::make_int(80));
        s.set("y", JVal::make_int(160));
        s.set("anim", JVal::make_cstr("idle"));
        s.set("cooldown_ms", JVal::make_int(0));
        s.set("phase_hp_pct", JVal::make_int(100));
        JVal ea = JVal::make_arr();
        JVal gargs = JVal::make_obj();
        gargs.set("r", JVal::make_num(tint[0]));
        gargs.set("g", JVal::make_num(tint[1]));
        gargs.set("b", JVal::make_num(tint[2]));
        gargs.set("seconds", JVal::make_num(0.35));
        ea.push(make_call("glow", std::move(gargs)));
        s.set("entry_actions", std::move(ea));
        s.set("tick_actions", JVal::make_arr());
        s.set("exit_actions", JVal::make_arr());
        states.push(std::move(s));
    }
    /* 2. engage */
    {
        JVal s = JVal::make_obj();
        s.set("id", JVal::make_cstr("engage"));
        s.set("name", JVal::make_cstr("Engage & Pursue"));
        s.set("x", JVal::make_int(340));
        s.set("y", JVal::make_int(160));
        s.set("anim", JVal::make_cstr("walk"));
        s.set("cooldown_ms", JVal::make_int(0));
        s.set("phase_hp_pct", JVal::make_int(100));
        s.set("entry_actions", JVal::make_arr());
        JVal ta = JVal::make_arr();
        ta.push(make_call("pursue_target", JVal::make_obj()));
        s.set("tick_actions", std::move(ta));
        s.set("exit_actions", JVal::make_arr());
        states.push(std::move(s));
    }
    /* 3. ranged_barrage */
    {
        JVal s = JVal::make_obj();
        s.set("id", JVal::make_cstr("ranged_barrage"));
        s.set("name", JVal::make_cstr("Projectile Barrage"));
        s.set("x", JVal::make_int(620));
        s.set("y", JVal::make_int(80));
        s.set("anim", JVal::make_cstr("attack_ranged"));
        s.set("cooldown_ms", JVal::make_int(1300));
        s.set("phase_hp_pct", JVal::make_int(100));
        JVal ea = JVal::make_arr();
        ea.push(make_call("face_target", JVal::make_obj()));
        s.set("entry_actions", std::move(ea));
        JVal ta = JVal::make_arr();
        ta.push(make_call("face_target", JVal::make_obj()));
        s.set("tick_actions", std::move(ta));
        s.set("exit_actions", JVal::make_arr());
        states.push(std::move(s));
    }
    /* 4. phase2_enrage (triggered on weakpoint break / HP threshold) */
    {
        JVal s = JVal::make_obj();
        s.set("id", JVal::make_cstr("phase2_enrage"));
        s.set("name", JVal::make_cstr("Weakpoint Broken // Phase 2 Enrage"));
        s.set("x", JVal::make_int(620));
        s.set("y", JVal::make_int(260));
        s.set("anim", JVal::make_cstr("taunt_roar"));
        s.set("cooldown_ms", JVal::make_int(45000));
        s.set("phase_hp_pct", JVal::make_int(phase_hp));
        JVal ea = JVal::make_arr();
        JVal vargs = JVal::make_obj();
        vargs.set("key", JVal::make_str(slug + "_phase"));
        vargs.set("value", JVal::make_int(2));
        ea.push(make_call("set_var", std::move(vargs)));
        JVal gargs = JVal::make_obj();
        gargs.set("r", JVal::make_num(3.2));
        gargs.set("g", JVal::make_num(0.35));
        gargs.set("b", JVal::make_num(0.12));
        gargs.set("seconds", JVal::make_num(0.75));
        ea.push(make_call("glow", std::move(gargs)));
        s.set("entry_actions", std::move(ea));
        s.set("tick_actions", JVal::make_arr());
        s.set("exit_actions", JVal::make_arr());
        states.push(std::move(s));
    }
    /* 5. stagger_window */
    {
        JVal s = JVal::make_obj();
        s.set("id", JVal::make_cstr("stagger_window"));
        s.set("name", JVal::make_cstr("Stagger & Glory-Kill Window"));
        s.set("x", JVal::make_int(900));
        s.set("y", JVal::make_int(160));
        s.set("anim", JVal::make_cstr("pain_stagger"));
        s.set("cooldown_ms", JVal::make_int(6000));
        s.set("phase_hp_pct", JVal::make_int(stagger_hp));
        JVal ea = JVal::make_arr();
        ea.push(make_call("stop", JVal::make_obj()));
        s.set("entry_actions", std::move(ea));
        s.set("tick_actions", JVal::make_arr());
        s.set("exit_actions", JVal::make_arr());
        states.push(std::move(s));
    }
    root.set("states", std::move(states));

    auto add_tr = [](JVal &arr, const char *id, const char *from, const char *to,
                     int prio, const char *ctype, JVal cval) {
        JVal t = JVal::make_obj();
        t.set("id", JVal::make_cstr(id));
        t.set("from", JVal::make_cstr(from));
        t.set("to", JVal::make_cstr(to));
        t.set("priority", JVal::make_int(prio));
        JVal cond = JVal::make_obj();
        cond.set("type", JVal::make_cstr(ctype));
        cond.set("value", std::move(cval));
        t.set("condition", std::move(cond));
        arr.push(std::move(t));
    };

    JVal trans = JVal::make_arr();
    add_tr(trans, "t1", "idle", "engage", 10, "has_los", JVal::make_bool(true));
    add_tr(trans, "t2", "engage", "stagger_window", 100, "hp_pct_le", JVal::make_int(stagger_hp));
    add_tr(trans, "t3", "engage", "phase2_enrage", 80, "hp_pct_le", JVal::make_int(phase_hp));
    add_tr(trans, "t4", "engage", "ranged_barrage", 40, "distance_lt", JVal::make_int(820));
    add_tr(trans, "t5", "ranged_barrage", "engage", 20, "timer_ms", JVal::make_int(950));
    add_tr(trans, "t6", "phase2_enrage", "engage", 20, "timer_ms", JVal::make_int(1100));
    add_tr(trans, "t7", "stagger_window", "engage", 20, "timer_ms", JVal::make_int(1400));
    root.set("transitions", std::move(trans));
    return root;
}

} /* namespace */

int enemy_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                   const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!build_enemy_template_doc(slug, template_id ? template_id : "kitbash_shield_knight", doc, diags)) {
        return 0;
    }

    std::string rel = ".studio/actors/" + slug + ".enemy.json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "composer.enemy.init", diags)) {
        return 0;
    }
    std::string abs = join_win_path(mod_dir, rel);
    if (out_sidecar_path && out_cap > 0) {
        strncpy_s(out_sidecar_path, out_cap, abs.c_str(), _TRUNCATE);
    }
    return 1;
}

char *enemy_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                         const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)mod_dir_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0]) {
        build_enemy_template_doc("shield_knight", "kitbash_shield_knight", doc, diags);
    } else if (!json_parse(doc_json_text, doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_ENEMY_BAD_JSON", "", 0,
                    "Invalid JSON passed to enemy df_composer_preview_json.");
        return nullptr;
    }
    if (!doc.has("attacks")) {
        std::string slug = sanitize_slug(doc.str_or("name", "shield_knight"), "shield_knight");
        JVal seeded;
        if (build_enemy_template_doc(slug, doc.str_or("template", "kitbash_shield_knight"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    JVal prev = evaluate_enemy_preview_dom(doc);
    return dup_cstr(json_stringify(prev, false));
}

int enemy_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                      const std::string &sidecar_rel, const std::string &doc_txt,
                      df_composer_report_t *out_rep, df_diag_list_t *diags)
{
    (void)sidecar_abs;
    const double t0 = enemy_now_ms();

    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_ENEMY_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse .enemy.json sidecar document.");
        return 0;
    }

    std::string slug = sanitize_slug(doc.str_or("name", "shield_knight"), "shield_knight");
    if (!doc.has("attacks")) {
        JVal seeded;
        if (build_enemy_template_doc(slug, doc.str_or("template", "kitbash_shield_knight"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    std::string rig_mode = to_lower_ascii(doc.str_or("rig_mode", "kitbash"));
    std::string title_esc = escape_decl_str(doc.str_or("title", slug.c_str()));
    std::string desc_esc  = escape_decl_str(doc.str_or("description", "Custom SnapMap demon."));
    double sc = std::clamp(doc.num_or("scale", 1.15), 0.25, 4.0);
    int files_written = 0;

    /* 1. Emissive Tint & Kitbash Aura FX: effects/<name>_kitbash.decl */
    {
        double tdef[4] = { 0.45, 1.65, 2.80, 1.0 };
        double tint[4];
        parse_double_arr(doc.get("emissive_tint_rgba"), tint, 4, tdef);
        double peak = std::max({ std::fabs(tint[0]), std::fabs(tint[1]), std::fabs(tint[2]) });
        if (peak < 0.05) { tint[0] = 1.6; tint[1] = 0.6; tint[2] = 0.2; }

        char fx_buf[2048];
        std::snprintf(fx_buf, sizeof(fx_buf),
            "{\n"
            "\tedit = {\n"
            "\t\teditEvents = {\n"
            "\t\t\tnum = 2;\n"
            "\t\t\titem[0] = {\n"
            "\t\t\t\tname = \"kitbash_emissive_color2\";\n"
            "\t\t\t\ttype = \"FX_RENDERPARM\";\n"
            "\t\t\t\tduration = 1.2000;\n"
            "\t\t\t\tfadeInTime = 0.1500;\n"
            "\t\t\t\tfadeOutTime = 0.3500;\n"
            "\t\t\t\tcolor = {\n"
            "\t\t\t\t\tx = %.6f;\n"
            "\t\t\t\t\ty = %.6f;\n"
            "\t\t\t\t\tz = %.6f;\n"
            "\t\t\t\t\tw = 1.000000;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tstartCondition = {\n"
            "\t\t\t\t\tnum = 1;\n"
            "\t\t\t\t\titem[0] = \"FX_NONE\";\n"
            "\t\t\t\t}\n"
            "\t\t\t\tstopCondition = {\n"
            "\t\t\t\t\tnum = 1;\n"
            "\t\t\t\t\titem[0] = \"FX_NONE\";\n"
            "\t\t\t\t}\n"
            "\t\t\t\trenderParmParms = {\n"
            "\t\t\t\t\tdeclRenderParm = \"color2\";\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t\titem[1] = {\n"
            "\t\t\t\tname = \"kitbash_core_light\";\n"
            "\t\t\t\ttype = \"FX_LIGHT\";\n"
            "\t\t\t\tduration = 0.9000;\n"
            "\t\t\t\tcolor = {\n"
            "\t\t\t\t\tx = %.6f;\n"
            "\t\t\t\t\ty = %.6f;\n"
            "\t\t\t\t\tz = %.6f;\n"
            "\t\t\t\t\tw = 1.000000;\n"
            "\t\t\t\t}\n"
            "\t\t\t\tstartCondition = {\n"
            "\t\t\t\t\tnum = 1;\n"
            "\t\t\t\t\titem[0] = \"FX_NONE\";\n"
            "\t\t\t\t}\n"
            "\t\t\t\tstopCondition = {\n"
            "\t\t\t\t\tnum = 1;\n"
            "\t\t\t\t\titem[0] = \"FX_NONE\";\n"
            "\t\t\t\t}\n"
            "\t\t\t\tlightParms = {\n"
            "\t\t\t\t\tintensity = 3.5000;\n"
            "\t\t\t\t\tradius = {\n"
            "\t\t\t\t\t\tx = 160.0000;\n"
            "\t\t\t\t\t\ty = 160.0000;\n"
            "\t\t\t\t\t\tz = 160.0000;\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            tint[0], tint[1], tint[2],
            std::min(1.0, tint[0]), std::min(1.0, tint[1]), std::min(1.0, tint[2]));

        if (!write_cooked_decl_merged(mod_dir, "effects/" + slug + "_kitbash.decl",
                                      fx_buf, "composer.enemy.kitbash_fx", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 2. Projectile declaration: decls/projectile/<name>_proj.decl (3-way CST merged) */
    std::string proj_rel = "decls/projectile/" + slug + "_proj.decl";
    {
        double spd = 950.0, grav = 0.0, splash_r = 96.0, dmg = 30.0, homing_rate = 0.0;
        std::string mode = "ballistic";
        const JVal *atks = doc.get("attacks");
        if (atks && atks->is_arr() && !atks->arr.empty()) {
            const JVal &a0 = atks->arr[0];
            mode = a0.str_or("mode", "ballistic");
            spd = std::max(100.0, a0.num_or("speed", 950.0));
            grav = std::max(0.0, a0.num_or("gravity", 0.0));
            splash_r = std::max(0.0, a0.num_or("splash_radius", 96.0));
            dmg = std::max(1.0, a0.num_or("damage", 30.0));
            homing_rate = std::max(0.0, a0.num_or("homing_turn_deg_s", 0.0));
        }

        char pbuf[1536];
        std::snprintf(pbuf, sizeof(pbuf),
            "{\n"
            "\t// Ballistic mode: %s (compiled by Doomforge Enemy & Projectile Composer)\n"
            "\tedit = {\n"
            "\t\tspeed = %.2f;\n"
            "\t\tgravity = %.2f;\n"
            "\t\tsplashDamageRadius = %.2f;\n"
            "\t\tdirectDamage = %.2f;\n"
            "\t\thomingTurnRate = %.2f;\n"
            "\t\tlifetimeSec = 6.00;\n"
            "\t\tdetonateOnImpact = true;\n"
            "\t\tdetonateOnActor = true;\n"
            "\t}\n"
            "}\n",
            escape_decl_str(mode).c_str(), spd, grav, splash_r, dmg, homing_rate);

        if (!write_cooked_decl_merged(mod_dir, proj_rel, pbuf, "composer.enemy.projectile_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 3. Visual AI & Boss State/Phase Machine: .studio/fsm/<name>.state.json -> scripts/<name>_fsm.lua */
    std::string lua_rel = "scripts/" + slug + "_fsm.lua";
    {
        std::string fsm_rel = ".studio/fsm/" + slug + ".state.json";
        JVal fsm_doc = build_enemy_fsm_doc(slug, doc);
        if (!write_text_transactional(mod_dir, fsm_rel, json_stringify(fsm_doc, true),
                                      "composer.enemy.fsm_json", diags)) {
            return 0;
        }
        ++files_written;

        std::string fsm_abs = join_win_path(mod_dir, fsm_rel);
        df_vscript_compile_report_t vs_rep{};
        if (!df_vscript_compile_file(core_opt, mod_dir, fsm_abs.c_str(), &vs_rep, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 4. Actor Entity & Custom Rig / Stock Chassis Kitbash Pipeline */
    std::string ent_rel = "entities/" + slug + ".decl";
    std::string sed_rel = "decls/snapeditorentitydef/actors_" + slug + ".decl";

    if (rig_mode == "custom_rig") {
        std::string glb_rel = doc.str_or("rig_source_path", (".studio/sources/actors/" + slug + ".glb").c_str());
        std::string glb_abs = join_win_path(mod_dir, glb_rel);
        if (!file_exists_abs(glb_abs)) {
            if (!emit_starter_custom_rig_glb(mod_dir, glb_rel, doc, diags)) return 0;
            ++files_written;
        }

        std::string bim_rel = "images/" + slug + "_albedo.bimage";
        if (!emit_custom_rig_bimage(mod_dir, bim_rel, diags)) return 0;
        ++files_written;

        std::string mat_rel = "materials/" + slug + "_skin.decl";
        std::string mat_txt =
            "{\n"
            "\ttype layered\n"
            "\tlayer1 \"mods/" + salt + "/" + slug + "_albedo.tga\"\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, mat_rel, mat_txt, "composer.enemy.skin_mat", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        const JVal *br = doc.get("bone_roles");
        std::string j_head   = (br && br->is_obj()) ? br->str_or("head", "head")      : "head";
        std::string j_hand_l = (br && br->is_obj()) ? br->str_or("hand_l", "arm_l")   : "arm_l";
        std::string j_hand_r = (br && br->is_obj()) ? br->str_or("hand_r", "arm_r")   : "arm_r";
        std::string j_muzzle = (br && br->is_obj()) ? br->str_or("muzzle", "elbow_r") : "elbow_r";

        JVal cook_req = JVal::make_obj();
        cook_req.set("actor_name", JVal::make_str(slug));
        cook_req.set("input_path", JVal::make_str(glb_rel));
        cook_req.set("material_path", JVal::make_str("mods/" + salt + "/" + slug + "_skin"));

        JVal socks = JVal::make_obj();
        socks.set("mirror_snapeditor", JVal::make_bool(true));
        JVal sitems = JVal::make_arr();
        auto push_sock = [&](const char *sname, const std::string &jname) {
            JVal sk = JVal::make_obj();
            sk.set("name", JVal::make_cstr(sname));
            sk.set("joint", JVal::make_str(jname));
            sitems.push(std::move(sk));
        };
        push_sock("tag_head", j_head);
        push_sock("tag_hand_l", j_hand_l);
        push_sock("tag_hand_r", j_hand_r);
        push_sock("tag_muzzle", j_muzzle);
        socks.set("sockets", std::move(sitems));
        cook_req.set("sockets", std::move(socks));

        JVal af_cfg = JVal::make_obj();
        af_cfg.set("total_mass", JVal::make_num(doc.num_or("ragdoll_total_mass", 320.0)));
        cook_req.set("ragdoll_af", std::move(af_cfg));

        JVal eb_cfg = JVal::make_obj();
        eb_cfg.set("display_name", JVal::make_str(doc.str_or("title", slug.c_str())));
        eb_cfg.set("editor_category", JVal::make_cstr("Demons/Custom"));
        eb_cfg.set("preview_sfx", JVal::make_cstr("play_hellknight_alert"));
        cook_req.set("editor_bounds", std::move(eb_cfg));

        std::string req_str = json_stringify(cook_req, false);
        char *wb_res = nullptr;
        int wb_ok = df_wb_dispatch(core_opt, nullptr, mod_dir, "md6", "cook_actor",
                                   req_str.c_str(), &wb_res, diags);
        std::free(wb_res);
        if (!wb_ok) return 0;
        files_written += 6;

        /* Also emit explicit decls/snapeditorentitydef/actors_<name>.decl via 3-way CST merge */
        char sed_buf[1024];
        std::snprintf(sed_buf, sizeof(sed_buf),
            "{\n"
            "\tedit = {\n"
            "\t\tdisplayName = \"%s\";\n"
            "\t\tcategory = \"Demons/Custom\";\n"
            "\t\tspawnEntityDef = \"mods/%s/%s\";\n"
            "\t\tpreviewSound = \"play_hellknight_alert\";\n"
            "\t\trenderInfo = {\n"
            "\t\t\tmodel = \"mods/%s/%s_snapeditor.md6\";\n"
            "\t\t\tsize = { x = %.3f; y = %.3f; z = %.3f; };\n"
            "\t\t\toffset = { x = 0.000; y = 0.000; z = 0.000; };\n"
            "\t\t};\n"
            "\t}\n"
            "}\n",
            title_esc.c_str(), salt.c_str(), slug.c_str(), salt.c_str(), slug.c_str(),
            42.0 * sc, 36.0 * sc, 92.0 * sc);
        if (!write_cooked_decl_merged(mod_dir, sed_rel, sed_buf, "composer.enemy.sedef", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    } else {
        /* Stock Chassis Kitbash: emit decls/snapeditorentitydef/actors_<name>.decl + entities/<name>.decl */
        std::string standin = normalize_enemy_standin(doc.str_or("base_standin", "hellknight"));
        int64_t hp = std::max<int64_t>(25, doc.int_or("health", 1200));
        double height = std::clamp(doc.num_or("height", 112.0) * sc, 24.0, 420.0);
        double fov = std::clamp(doc.num_or("fov", 125.0), 45.0, 360.0);
        int fuel = normalize_chainsaw_fuel(doc.int_or("chainsaw_fuel", 3));

        char sed_buf[1024];
        std::snprintf(sed_buf, sizeof(sed_buf),
            "{\n"
            "\t// SnapMap Toybox tile for kitbashed '%s' (%s chassis, scale %.2f)\n"
            "\tedit = {\n"
            "\t\tdisplayName = \"%s\";\n"
            "\t\tcategory = \"Demons/Custom\";\n"
            "\t\tspawnEntityDef = \"mods/%s/%s\";\n"
            "\t\tpreviewSound = \"play_hellknight_alert\";\n"
            "\t\trenderInfo = {\n"
            "\t\t\tsize = { x = %.3f; y = %.3f; z = %.3f; };\n"
            "\t\t\toffset = { x = 0.000; y = 0.000; z = 0.000; };\n"
            "\t\t};\n"
            "\t}\n"
            "}\n",
            slug.c_str(), standin.c_str(), sc,
            title_esc.c_str(), salt.c_str(), slug.c_str(),
            44.0 * sc, 44.0 * sc, height);
        if (!write_cooked_decl_merged(mod_dir, sed_rel, sed_buf, "composer.enemy.sedef", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        char ent_buf[1536];
        std::snprintf(ent_buf, sizeof(ent_buf),
            "{\n"
            "\ttype enemy\n"
            "\t// Kitbash chassis: %s | scale: %.2f | stagger_pct: %.1f | gk_pct: %.1f\n"
            "\tname \"%s\"\n"
            "\tdescription \"%s\"\n"
            "\tcategory \"Custom Demons\"\n"
            "\tstandin %s\n"
            "\thealth %lld\n"
            "\theight %.1f\n"
            "\tfov %.1f\n"
            "\tchainsaw_fuel %d\n"
            "\tstagger yes\n"
            "\tscripted_combat yes\n"
            "\ttoybox yes\n"
            "}\n",
            standin.c_str(), sc,
            doc.num_or("stagger_threshold_pct", 26.0),
            doc.num_or("glory_kill_threshold_pct", 22.0),
            title_esc.c_str(), desc_esc.c_str(), standin.c_str(),
            static_cast<long long>(hp), height, fov, fuel);
        if (!write_cooked_decl_merged(mod_dir, ent_rel, ent_buf, "composer.enemy.entity_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->domain, sizeof(out_rep->domain), "enemy", _TRUNCATE);
        strncpy_s(out_rep->name, sizeof(out_rep->name), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_out_path, sizeof(out_rep->primary_out_path), ent_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_out_path, sizeof(out_rep->script_out_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->extra_out_path, sizeof(out_rep->extra_out_path), proj_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = enemy_now_ms() - t0;
    }
    return 1;
}

} /* namespace df_comp */
