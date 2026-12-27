/* wbwpn_weapon_cook.cpp -- 1P fp_hands_mp Weapon Recipe Management, 3P Co-op
 * WEAPONANIM_* Hold-Pose Class Mapping, cheatkeep-Safe Co-op Ammo Matrix Compiler,
 * and Rule-46 entities/<name>.decl + Lua Fire-Guard Cooker.
 * Pure 7-bit ASCII.
 */
#include "wbwpn_internal.h"

#include <algorithm>
#include <cctype>

namespace wbwpn {

namespace {

struct AmmoClipRow {
    std::string ammo_decl;
    int clip_size = 30;
    int ammo_per_reload = 30;
    int ammo_per_shot = 1;
};

static std::string map_hold_pose_to_weapon_anim_set(const std::string &pose_in, std::string *out_norm_class = nullptr)
{
    std::string p = to_lower_ascii(pose_in);
    if (p == "pistol" || p == "handgun" || p == "weaponanim_pistol") {
        if (out_norm_class) *out_norm_class = "pistol";
        return "WEAPONANIM_PISTOL";
    }
    if (p == "shotgun" || p == "super_shotgun" || p == "ssg" || p == "weaponanim_shotgun") {
        if (out_norm_class) *out_norm_class = "shotgun";
        return "WEAPONANIM_SHOTGUN";
    }
    if (p == "heavy" || p == "gauss" || p == "chargeball" || p == "bfg" || p == "weaponanim_chargeball") {
        if (out_norm_class) *out_norm_class = "heavy";
        return "WEAPONANIM_CHARGEBALL";
    }
    if (p == "chaingun" || p == "minigun" || p == "gatling" || p == "weaponanim_chaingun") {
        if (out_norm_class) *out_norm_class = "chaingun";
        return "WEAPONANIM_CHAINGUN";
    }
    if (p == "launcher" || p == "rocket" || p == "rocket_launcher" || p == "weaponanim_rocket_launcher") {
        if (out_norm_class) *out_norm_class = "launcher";
        return "WEAPONANIM_ROCKET_LAUNCHER";
    }
    if (p == "chainsaw" || p == "weaponanim_chainsaw") {
        if (out_norm_class) *out_norm_class = "chainsaw";
        return "WEAPONANIM_CHAINSAW";
    }
    if (p == "fists" || p == "melee" || p == "weaponanim_fists") {
        if (out_norm_class) *out_norm_class = "fists";
        return "WEAPONANIM_FISTS";
    }
    if (pose_in.compare(0, 11, "WEAPONANIM_") == 0) {
        if (out_norm_class) *out_norm_class = "rifle";
        return pose_in;
    }
    if (out_norm_class) *out_norm_class = "rifle";
    return "WEAPONANIM_RIFLE";
}

static std::string default_base_weapon_for_pose(const std::string &pose_class)
{
    if (pose_class == "pistol")   return "weapon/player/coop/loadout/pistol_mp_base";
    if (pose_class == "shotgun")  return "weapon/player/coop/loadout/combat_shotgun_mp_base";
    if (pose_class == "heavy")    return "weapon/player/coop/loadout/gauss_rifle_mp_base";
    if (pose_class == "chaingun") return "weapon/player/coop/loadout/chaingun_mp_base";
    if (pose_class == "launcher") return "weapon/player/coop/loadout/rocket_launcher_mp_base";
    if (pose_class == "chainsaw") return "weapon/player/coop/loadout/chainsaw_mp_base";
    if (pose_class == "fists")    return "weapon/player/coop/loadout/fists";
    return "weapon/player/coop/loadout/heavy_assault_rifle_mp_base";
}

static std::string normalize_base_weapon_path(const std::string &raw, const std::string &pose_class)
{
    if (raw.empty()) return default_base_weapon_for_pose(pose_class);
    std::string low = to_lower_ascii(raw);
    if (low == "weapon/player/heavy_rifle" || low == "weapon/player/heavy_assault_rifle") {
        return "weapon/player/coop/loadout/heavy_assault_rifle_mp_base";
    }
    if (low == "weapon/player/pistol") {
        return "weapon/player/coop/loadout/pistol_mp_base";
    }
    if (low == "weapon/player/shotgun" || low == "weapon/player/combat_shotgun") {
        return "weapon/player/coop/loadout/combat_shotgun_mp_base";
    }
    if (low == "weapon/player/double_barrel" || low == "weapon/player/super_shotgun") {
        return "weapon/player/coop/loadout/super_shotgun_mp_base";
    }
    if (low == "weapon/player/plasma_rifle") {
        return "weapon/player/coop/loadout/plasma_rifle_mp_base";
    }
    if (low == "weapon/player/gauss_rifle" || low == "weapon/player/gauss_cannon") {
        return "weapon/player/coop/loadout/gauss_rifle_mp_base";
    }
    if (low == "weapon/player/chaingun") {
        return "weapon/player/coop/loadout/chaingun_mp_base";
    }
    if (low == "weapon/player/rocket_launcher") {
        return "weapon/player/coop/loadout/rocket_launcher_mp_base";
    }
    if (low == "weapon/player/bfg") {
        return "weapon/player/coop/loadout/bfg_mp_base";
    }
    return raw;
}

static std::string default_ammo_for_pose(const std::string &pose_class)
{
    if (pose_class == "pistol")   return "ammo/player/coop/loadout/pistol_mp_base";
    if (pose_class == "shotgun")  return "ammo/player/coop/loadout/combat_shotgun_mp_base";
    if (pose_class == "heavy")    return "ammo/player/coop/loadout/gauss_rifle_mp_base";
    if (pose_class == "chaingun") return "ammo/player/coop/loadout/chaingun_mp_base";
    if (pose_class == "launcher") return "ammo/player/coop/loadout/rocket_launcher_mp_base";
    if (pose_class == "chainsaw") return "ammo/player/coop/loadout/chainsaw_mp_base";
    if (pose_class == "fists")    return "ammo/player/coop/loadout/fists";
    return "ammo/player/coop/loadout/heavy_assault_rifle_mp_base";
}

/* Normalize shorthand / sharedammopool names to real SnapMap build-13954591 idDeclAmmo paths */
static std::string normalize_ammo_decl_path(const std::string &raw, const std::string &pose_class)
{
    if (raw.empty()) return default_ammo_for_pose(pose_class);
    std::string low = to_lower_ascii(raw);
    if (low == "bullets" || low == "bullet" || low == "ammo/sharedammopool/bullets" || low == "sharedammopool/bullets") {
        return "ammo/player/coop/loadout/heavy_assault_rifle_mp_base";
    }
    if (low == "shells" || low == "shell" || low == "ammo/sharedammopool/shells" || low == "sharedammopool/shells") {
        return "ammo/player/coop/loadout/combat_shotgun_mp_base";
    }
    if (low == "cells" || low == "cell" || low == "plasma" || low == "ammo/sharedammopool/cells" || low == "sharedammopool/cells") {
        return "ammo/player/coop/loadout/plasma_rifle_mp_base";
    }
    if (low == "rockets" || low == "rocket" || low == "ammo/sharedammopool/rockets" || low == "sharedammopool/rockets") {
        return "ammo/player/coop/loadout/rocket_launcher_mp_base";
    }
    if (low == "bfg" || low == "ammo/sharedammopool/bfg" || low == "sharedammopool/bfg") {
        return "ammo/player/coop/loadout/bfg_mp_base";
    }
    if (low == "gauss") {
        return "ammo/player/coop/loadout/gauss_rifle_mp_base";
    }
    if (low == "pistol") {
        return "ammo/player/coop/loadout/pistol_mp_base";
    }
    if (low == "chaingun") {
        return "ammo/player/coop/loadout/chaingun_mp_base";
    }
    return raw;
}

static int map_slot_to_index(const std::string &slot_in, const std::string &pose_class, std::string *out_slot_label = nullptr)
{
    std::string s = to_lower_ascii(slot_in);
    struct SlotRow { int idx; const char *name; };
    static const SlotRow kSlots[] = {
        { 0, "melee" }, { 0, "chainsaw" }, { 0, "fists" },
        { 1, "pistol" },
        { 2, "shotgun" },
        { 3, "double_barrel" }, { 3, "ssg" },
        { 4, "rifle" }, { 4, "heavy_rifle" },
        { 5, "plasma" },
        { 6, "chaingun" },
        { 7, "rocket" }, { 7, "launcher" },
        { 8, "gauss" }, { 8, "heavy" },
        { 9, "bfg" }, { 9, "special" }
    };
    if (!s.empty() && s.size() == 1 && s[0] >= '0' && s[0] <= '9') {
        int idx = s[0] - '0';
        for (const auto &r : kSlots) {
            if (r.idx == idx) {
                if (out_slot_label) *out_slot_label = r.name;
                return idx;
            }
        }
    }
    for (const auto &r : kSlots) {
        if (s == r.name) {
            if (out_slot_label) *out_slot_label = r.name;
            return r.idx;
        }
    }
    if (pose_class == "pistol")   { if (out_slot_label) *out_slot_label = "pistol";   return 1; }
    if (pose_class == "shotgun")  { if (out_slot_label) *out_slot_label = "shotgun";  return 2; }
    if (pose_class == "heavy")    { if (out_slot_label) *out_slot_label = "gauss";    return 8; }
    if (pose_class == "chaingun") { if (out_slot_label) *out_slot_label = "chaingun"; return 6; }
    if (pose_class == "launcher") { if (out_slot_label) *out_slot_label = "rocket";   return 7; }
    if (out_slot_label) *out_slot_label = "rifle";
    return 4;
}

static std::string normalize_slot_name(const std::string &slot_in, const std::string &pose_class)
{
    std::string label;
    (void)map_slot_to_index(slot_in, pose_class, &label);
    return label;
}

static std::string escape_decl_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 4);
    for (char c : s) {
        if (c == '"' || c == '\\') {
            out.push_back('\\');
            out.push_back(c);
        } else if (c != '\r' && c != '\n') {
            out.push_back(c);
        }
    }
    return out;
}

/* Merge incoming JSON params onto an existing or default weapon recipe */
static void populate_weapon_recipe(const std::string &slug, const JVal &existing, const JVal &params, JVal &out)
{
    out = existing.is_obj() ? existing : JVal::make_obj();
    out.set("name", JVal::make_str(slug));

    auto merge_str = [&](const char *key, const char *fallback) {
        if (params.has(key) && params.get(key)->is_str()) {
            out.set(key, JVal::make_str(params.str_or(key, fallback)));
        } else if (!out.has(key)) {
            out.set(key, JVal::make_cstr(fallback));
        }
    };
    auto merge_num = [&](const char *key, double fallback) {
        if (params.has(key)) {
            out.set(key, JVal::make_num(params.num_or(key, fallback)));
        } else if (!out.has(key)) {
            out.set(key, JVal::make_num(fallback));
        }
    };
    auto merge_int = [&](const char *key, int64_t fallback) {
        if (params.has(key)) {
            out.set(key, JVal::make_int(params.int_or(key, fallback)));
        } else if (!out.has(key)) {
            out.set(key, JVal::make_int(fallback));
        }
    };
    auto merge_bool = [&](const char *key, bool fallback) {
        if (params.has(key)) {
            out.set(key, JVal::make_bool(params.bool_or(key, fallback)));
        } else if (!out.has(key)) {
            out.set(key, JVal::make_bool(fallback));
        }
    };

    std::string pose_raw = params.has("hold_pose") ? params.str_or("hold_pose", "")
                         : (params.has("tp_hold_pose") ? params.str_or("tp_hold_pose", "")
                         : out.str_or("hold_pose", "rifle"));
    std::string pose_class;
    std::string wpn_anim_set = map_hold_pose_to_weapon_anim_set(pose_raw, &pose_class);
    out.set("hold_pose", JVal::make_str(pose_class));
    out.set("weapon_anim_set", JVal::make_str(wpn_anim_set));

    std::string def_label = slug;
    if (!def_label.empty() && def_label[0] >= 'a' && def_label[0] <= 'z') {
        def_label[0] = static_cast<char>(def_label[0] - 'a' + 'A');
    }
    for (char &c : def_label) if (c == '_' || c == '-') c = ' ';

    merge_str("label", def_label.c_str());
    merge_str("description", "Custom 1P/3P co-op weapon authored in Doomforge Studio.");
    std::string base_in = params.has("base") ? params.str_or("base", "") : out.str_or("base", "");
    out.set("base", JVal::make_str(normalize_base_weapon_path(base_in, pose_class)));
    out.set("slot", JVal::make_str(normalize_slot_name(params.str_or("slot", out.str_or("slot", "")), pose_class)));
    merge_str("fp_hands_model", "player/fp_hands.md6");
    merge_str("fp_hands_attach", "righthandattach");
    merge_str("tp_attach_tag", "right_hand");
    merge_str("viewmodel", "");
    merge_str("worldmodel", "");
    merge_str("pickup_model", "");
    merge_str("skl_path", "");
    merge_str("bringup_anim", "");
    merge_str("idle_anim", "");
    merge_str("ads_anim", "");
    merge_str("md6_decl_path", "");
    merge_str("sight_tag", "tag_sight");
    merge_str("muzzle_joint", "tag_flash");

    std::string ammo_in = params.has("ammo") ? params.str_or("ammo", "")
                        : (params.has("initial_ammo_decl") ? params.str_or("initial_ammo_decl", "")
                        : out.str_or("initial_ammo_decl", out.str_or("ammo", "")));
    ammo_in = normalize_ammo_decl_path(ammo_in, pose_class);
    out.set("ammo", JVal::make_str(ammo_in));
    out.set("initial_ammo_decl", JVal::make_str(ammo_in));

    merge_int("clip", 30);
    if (out.int_or("clip", 30) < 1) out.set("clip", JVal::make_int(1));
    int64_t clip_sz = out.int_or("clip", 30);

    merge_int("ammo_per_shot", 1);
    if (out.int_or("ammo_per_shot", 1) < 1) out.set("ammo_per_shot", JVal::make_int(1));

    merge_int("starting_ammo", std::min<int64_t>(300, clip_sz * 4));
    merge_int("max_ammo", 300);
    merge_num("fire_interval", 0.12);
    if (out.num_or("fire_interval", 0.12) <= 0.0) out.set("fire_interval", JVal::make_num(0.10));

    merge_num("ads_fov", 55.0);
    merge_num("ads_zoom_time_s", 0.14);
    merge_num("eye_relief_x", 12.0);
    merge_num("max_pitch_deg", 10.0);
    merge_int("aim_ready_frame", 0);
    merge_num("aim_ready_ms", 0.0);
    merge_bool("toybox", true);

    if (params.has("ads_offset_xyz") && params.get("ads_offset_xyz")->is_arr()) {
        out.set("ads_offset_xyz", *params.get("ads_offset_xyz"));
    } else if (!out.has("ads_offset_xyz")) {
        JVal z = JVal::make_arr();
        z.push(JVal::make_num(0.0)); z.push(JVal::make_num(0.0)); z.push(JVal::make_num(0.0));
        out.set("ads_offset_xyz", std::move(z));
    }

    if (params.has("ads_angles_pyr") && params.get("ads_angles_pyr")->is_arr()) {
        out.set("ads_angles_pyr", *params.get("ads_angles_pyr"));
    } else if (!out.has("ads_angles_pyr")) {
        JVal z = JVal::make_arr();
        z.push(JVal::make_num(0.0)); z.push(JVal::make_num(0.0)); z.push(JVal::make_num(0.0));
        out.set("ads_angles_pyr", std::move(z));
    }

    if (params.has("valid_ammo_clips") && params.get("valid_ammo_clips")->is_arr()) {
        out.set("valid_ammo_clips", *params.get("valid_ammo_clips"));
    }
}

/* Enforce cheatkeep-safe Co-op Ammo Matrix:
 * Guarantees item[0].validAmmoDecl ALWAYS equals initialAmmoDecl, deduplicates clips,
 * and clamps clip/shot/reserve bounds within cheatkeep multiplayer limits. */
static void build_cheatkeep_safe_ammo_matrix(JVal &recipe,
                                             std::vector<AmmoClipRow> &out_rows,
                                             bool &out_auto_healed)
{
    out_rows.clear();
    out_auto_healed = false;

    std::string pose_class = recipe.str_or("hold_pose", "rifle");
    std::string init_ammo = recipe.str_or("initial_ammo_decl", recipe.str_or("ammo", ""));
    if (init_ammo.empty()) {
        init_ammo = default_ammo_for_pose(pose_class);
        out_auto_healed = true;
    } else {
        init_ammo = normalize_ammo_decl_path(init_ammo, pose_class);
    }

    int base_clip = static_cast<int>(std::clamp<int64_t>(recipe.int_or("clip", 30), 1, 999));
    int base_shot = static_cast<int>(std::clamp<int64_t>(recipe.int_or("ammo_per_shot", 1), 1, base_clip));

    /* Parse any user-supplied valid_ammo_clips entries */
    std::vector<AmmoClipRow> incoming;
    const JVal *vc = recipe.get("valid_ammo_clips");
    if (vc && vc->is_arr()) {
        for (const auto &el : vc->arr) {
            AmmoClipRow r;
            if (el.is_str()) {
                r.ammo_decl = normalize_ammo_decl_path(el.str, pose_class);
                r.clip_size = base_clip;
                r.ammo_per_reload = base_clip;
                r.ammo_per_shot = base_shot;
            } else if (el.is_obj()) {
                r.ammo_decl = normalize_ammo_decl_path(
                    el.str_or("valid_ammo_decl", el.str_or("ammo_decl", el.str_or("ammo", ""))),
                    pose_class);
                r.clip_size = static_cast<int>(std::clamp<int64_t>(el.int_or("clip_size", base_clip), 1, 999));
                r.ammo_per_reload = static_cast<int>(std::clamp<int64_t>(el.int_or("ammo_per_reload", r.clip_size), 1, 999));
                r.ammo_per_shot = static_cast<int>(std::clamp<int64_t>(el.int_or("ammo_per_shot", base_shot), 1, r.clip_size));
            }
            if (!r.ammo_decl.empty()) incoming.push_back(r);
        }
    }

    /* Find whether initial_ammo_decl was present at index 0 */
    AmmoClipRow primary;
    primary.ammo_decl = init_ammo;
    primary.clip_size = base_clip;
    primary.ammo_per_reload = base_clip;
    primary.ammo_per_shot = base_shot;

    if (!incoming.empty()) {
        int hit_idx = -1;
        for (size_t i = 0; i < incoming.size(); ++i) {
            if (_stricmp(incoming[i].ammo_decl.c_str(), init_ammo.c_str()) == 0) {
                hit_idx = static_cast<int>(i);
                primary = incoming[i];
                break;
            }
        }
        if (hit_idx != 0) {
            /* Either missing entirely or not in slot 0: auto-heal so item[0] == initialAmmoDecl! */
            out_auto_healed = true;
        }
    }
    out_rows.push_back(primary);

    for (const auto &r : incoming) {
        bool dup = false;
        for (const auto &existing : out_rows) {
            if (_stricmp(existing.ammo_decl.c_str(), r.ammo_decl.c_str()) == 0) {
                dup = true;
                break;
            }
        }
        if (!dup) out_rows.push_back(r);
    }

    /* Clamp starting_ammo & max_ammo to non-negative cheatkeep-safe bounds [0, 300] */
    int64_t max_ammo = recipe.int_or("max_ammo", 300);
    if (max_ammo < primary.clip_size || max_ammo > 300) {
        max_ammo = std::clamp<int64_t>(max_ammo, primary.clip_size, 300);
        recipe.set("max_ammo", JVal::make_int(max_ammo));
        out_auto_healed = true;
    }
    int64_t start_ammo = recipe.int_or("starting_ammo", primary.clip_size * 3);
    if (start_ammo < 0 || start_ammo > max_ammo) {
        start_ammo = std::clamp<int64_t>(start_ammo, 0, max_ammo);
        recipe.set("starting_ammo", JVal::make_int(start_ammo));
        out_auto_healed = true;
    }

    recipe.set("ammo", JVal::make_str(init_ammo));
    recipe.set("initial_ammo_decl", JVal::make_str(init_ammo));
    recipe.set("clip", JVal::make_int(primary.clip_size));

    JVal norm_arr = JVal::make_arr();
    for (const auto &r : out_rows) {
        JVal o = JVal::make_obj();
        o.set("valid_ammo_decl", JVal::make_str(r.ammo_decl));
        o.set("clip_size", JVal::make_int(r.clip_size));
        o.set("ammo_per_reload", JVal::make_int(r.ammo_per_reload));
        o.set("ammo_per_shot", JVal::make_int(r.ammo_per_shot));
        norm_arr.push(std::move(o));
    }
    recipe.set("valid_ammo_clips", std::move(norm_arr));
}

static bool model_ref_usable_in_mod(const char *mod_dir, const std::string &ref)
{
    if (ref.empty()) return false;
    std::string norm = normalize_rel_path(ref);
    /* If it references a local meshes/ asset, only emit if meshes/<path>.decl exists on disk */
    if (norm.compare(0, 7, "meshes/") == 0) {
        std::string decl_rel = norm + ".decl";
        return file_exists_rel(mod_dir, decl_rel);
    }
    /* Stock DOOM 2016 path (e.g. weapons/pistol/pistol_view.md6) */
    return true;
}

static std::string build_weapon_decl_text(const char *mod_dir, const JVal &recipe,
                                          const std::vector<AmmoClipRow> &ammo_rows)
{
    std::string label = escape_decl_str(recipe.str_or("label", recipe.str_or("name", "Custom Weapon")));
    std::string desc = escape_decl_str(recipe.str_or("description", "Custom weapon."));
    std::string pose_class;
    std::string anim_set = map_hold_pose_to_weapon_anim_set(
        recipe.str_or("hold_pose", recipe.str_or("weapon_anim_set", "rifle")), &pose_class);
    std::string base = escape_decl_str(normalize_base_weapon_path(recipe.str_or("base", ""), pose_class));
    int slot_idx = map_slot_to_index(recipe.str_or("slot", "rifle"), pose_class);
    std::string init_ammo = escape_decl_str(ammo_rows[0].ammo_decl);
    int clip_sz = ammo_rows[0].clip_size;
    int start_ammo = static_cast<int>(recipe.int_or("starting_ammo", clip_sz * 3));
    int max_ammo = static_cast<int>(recipe.int_or("max_ammo", 300));
    double fire_int_s = recipe.num_or("fire_interval", 0.12);
    double fire_int_ms = (fire_int_s <= 10.0) ? (fire_int_s * 1000.0) : fire_int_s;
    bool toybox = recipe.bool_or("toybox", true);

    std::string vm = recipe.str_or("viewmodel", "");
    std::string wm = recipe.str_or("worldmodel", "");
    std::string pm = recipe.str_or("pickup_model", "");
    std::string slug = sanitize_slug(recipe.str_or("name", "weapon"), "weapon");
    bool has_wm = model_ref_usable_in_mod(mod_dir, wm);

    double ads_off[3] = {0.0, 0.0, 0.0};
    const JVal *ao = recipe.get("ads_offset_xyz");
    if (ao && ao->is_arr() && ao->arr.size() >= 3) {
        ads_off[0] = ao->arr[0].num; ads_off[1] = ao->arr[1].num; ads_off[2] = ao->arr[2].num;
    }
    double ads_pyr[3] = {0.0, 0.0, 0.0};
    const JVal *ap = recipe.get("ads_angles_pyr");
    if (ap && ap->is_arr() && ap->arr.size() >= 3) {
        ads_pyr[0] = ap->arr[0].num; ads_pyr[1] = ap->arr[1].num; ads_pyr[2] = ap->arr[2].num;
    }

    double ads_fov = recipe.num_or("ads_fov", 55.0);
    double ads_zoom_s = recipe.num_or("ads_zoom_time_s", 0.14);
    int aim_ready_frame = static_cast<int>(std::max<int64_t>(0, recipe.int_or("aim_ready_frame", 0)));
    int aim_ready_ms = static_cast<int>(std::llround(std::max(0.0, recipe.num_or("aim_ready_ms", 0.0))));
    std::string tp_tag = escape_decl_str(recipe.str_or("tp_attach_tag", "right_hand"));

    std::string out;
    out.reserve(2048);
    out += "{\n";
    out += "\ttype weapon\n";
    out += "\tname \"" + label + "\"\n";
    out += "\tdescription \"" + desc + "\"\n";
    out += "\tbase \"" + base + "\"\n";
    char line[256];
    std::snprintf(line, sizeof(line), "\tslot %d\n", slot_idx);
    out += line;
    out += "\tammo \"" + init_ammo + "\"\n";
    std::snprintf(line, sizeof(line), "\tclip %d\n", clip_sz);
    out += line;
    std::snprintf(line, sizeof(line), "\tstarting_ammo %d\n", start_ammo);
    out += line;
    std::snprintf(line, sizeof(line), "\tfire_interval %.1f\n", fire_int_ms);
    out += line;
    out += std::string("\ttoybox ") + (toybox ? "yes\n" : "no\n");

    if (model_ref_usable_in_mod(mod_dir, vm)) {
        out += "\tviewmodel \"" + escape_decl_str(normalize_rel_path(vm)) + "\"\n";
    }
    if (model_ref_usable_in_mod(mod_dir, wm)) {
        out += "\tworldmodel \"" + escape_decl_str(normalize_rel_path(wm)) + "\"\n";
    }
    if (model_ref_usable_in_mod(mod_dir, pm)) {
        out += "\tpickup_model \"" + escape_decl_str(normalize_rel_path(pm)) + "\"\n";
    }

    out += "\tedit {\n";
    out += "\t\tweaponAnimSet = \"" + anim_set + "\";\n";
    out += "\t\tthirdPersonAttachTag = \"" + tp_tag + "\";\n";
    out += "\t\tinitialAmmoDecl = \"" + init_ammo + "\";\n";
    std::snprintf(line, sizeof(line), "\t\tmaxAmmo = %d;\n", max_ammo);
    out += line;

    std::snprintf(line, sizeof(line), "\t\tvalidAmmoClips = {\n\t\t\tnum = %zu;\n", ammo_rows.size());
    out += line;
    for (size_t i = 0; i < ammo_rows.size(); ++i) {
        std::snprintf(line, sizeof(line),
                      "\t\t\titem[%zu] = {\n"
                      "\t\t\t\tvalidAmmoDecl = \"%s\";\n"
                      "\t\t\t\tclipSize = %d;\n"
                      "\t\t\t\tammoPerReload = %d;\n"
                      "\t\t\t\tammoPerShot = %d;\n"
                      "\t\t\t};\n",
                      i,
                      escape_decl_str(ammo_rows[i].ammo_decl).c_str(),
                      ammo_rows[i].clip_size,
                      ammo_rows[i].ammo_per_reload,
                      ammo_rows[i].ammo_per_shot);
        out += line;
    }
    out += "\t\t};\n";

    std::snprintf(line, sizeof(line),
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
                  "\t\t};\n",
                  ads_fov, ads_zoom_s,
                  ads_off[0], ads_off[1], ads_off[2],
                  ads_pyr[0], ads_pyr[1], ads_pyr[2]);
    out += line;

    std::snprintf(line, sizeof(line),
                  "\t\tequipAimReadyFrame = %d;\n"
                  "\t\tequipAimReadyMs = %d;\n",
                  aim_ready_frame, aim_ready_ms);
    out += line;

    if (has_wm) {
        out += "\t\tweaponEntityDef = \"entities/weapons/" + slug + "_weaponent\";\n";
    }
    out += "\t}\n";
    out += "}\n";
    return out;
}

static std::string build_weapon_lua_text(const std::string &slug, const JVal &recipe,
                                         const std::vector<AmmoClipRow> &ammo_rows)
{
    double fire_int = recipe.num_or("fire_interval", 0.12);
    int aim_ready_frame = static_cast<int>(std::max<int64_t>(0, recipe.int_or("aim_ready_frame", 0)));
    double aim_ready_ms = std::max(0.0, recipe.num_or("aim_ready_ms", 0.0));
    int clip_sz = ammo_rows[0].clip_size;
    int max_ammo = static_cast<int>(recipe.int_or("max_ammo", 300));
    std::string init_ammo = escape_decl_str(ammo_rows[0].ammo_decl);
    std::string fp_hands = escape_decl_str(recipe.str_or("fp_hands_model", "player/fp_hands.md6"));
    std::string fp_attach = escape_decl_str(recipe.str_or("fp_hands_attach", "righthandattach"));
    std::string anim_set = escape_decl_str(recipe.str_or("weapon_anim_set", "WEAPONANIM_RIFLE"));

    char buf[4096];
    std::snprintf(buf, sizeof(buf),
        "api = 1\n"
        "-- Cooked by Doomforge Weapons Workbench for entities/%s.decl\n"
        "-- 1P Hands: %s (%s) | 3P Co-op Posture: %s\n"
        "local wpn_kit = require(\"weapon\")\n"
        "\n"
        "local AIM_READY_FRAME = %d\n"
        "local AIM_READY_MS = %.3f\n"
        "local CLIP_SIZE = %d\n"
        "local MAX_RESERVE_AMMO = %d\n"
        "local INITIAL_AMMO_DECL = \"%s\"\n"
        "\n"
        "local deploy_clock = {}\n"
        "\n"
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
        "end\n"
        "\n"
        "wpn_kit.register(\"entities/%s\", {\n"
        "    cooldown = %.4f,\n"
        "    aim_ready_frame = AIM_READY_FRAME,\n"
        "    aim_ready_ms = AIM_READY_MS,\n"
        "    clip_size = CLIP_SIZE,\n"
        "    max_reserve_ammo = MAX_RESERVE_AMMO,\n"
        "    ammo_decl = INITIAL_AMMO_DECL,\n"
        "    on_deploy = function(ply)\n"
        "        if ply then deploy_clock[ply] = now() end\n"
        "    end,\n"
        "    on_holster = function(ply)\n"
        "        if ply then deploy_clock[ply] = nil end\n"
        "    end,\n"
        "    primary_fire = function(ply)\n"
        "        -- Barrel-pitch equip readiness guard: block floor shots while bringup pitch > threshold\n"
        "        if not is_barrel_aim_ready(ply) then\n"
        "            return true\n"
        "        end\n"
        "        -- Co-op client realm guard: never issue authoritative world/ammo mutations on client\n"
        "        if net and type(net.is_client) == \"function\" and net.is_client() then\n"
        "            return false\n"
        "        end\n"
        "        return false\n"
        "    end,\n"
        "})\n",
        slug.c_str(),
        fp_hands.c_str(), fp_attach.c_str(), anim_set.c_str(),
        aim_ready_frame, aim_ready_ms, clip_sz, max_ammo, init_ammo.c_str(),
        slug.c_str(), fire_int);
    return std::string(buf);
}

} /* namespace */

int action_list_weapons(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_weapons"));

    std::map<std::string, JVal> items;
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> rec_files;
        list_dir_files_rel(mod_dir, ".studio/recipes/weapons", ".weapon.json", rec_files);
        for (const auto &rf : rec_files) {
            std::string txt;
            JVal rec;
            if (read_file_text_rel(mod_dir, rf, txt) && json_parse(txt.c_str(), rec)) {
                std::string nm = sanitize_slug(rec.str_or("name", ""), "weapon");
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("label", JVal::make_str(rec.str_or("label", nm.c_str())));
                row.set("slot", JVal::make_str(rec.str_or("slot", "rifle")));
                row.set("hold_pose", JVal::make_str(rec.str_or("hold_pose", "rifle")));
                row.set("ammo", JVal::make_str(rec.str_or("initial_ammo_decl", "ammo/sharedammopool/bullets")));
                row.set("clip", JVal::make_int(rec.int_or("clip", 30)));
                row.set("aim_ready_frame", JVal::make_int(rec.int_or("aim_ready_frame", 0)));
                row.set("recipe_path", JVal::make_str(rf));
                row.set("has_decl", JVal::make_bool(file_exists_rel(mod_dir, "entities/" + nm + ".decl")));
                row.set("has_script", JVal::make_bool(file_exists_rel(mod_dir, "scripts/weapon_" + nm + ".lua")));
                items[nm] = std::move(row);
            }
        }

        std::vector<std::string> ent_files;
        list_dir_files_rel(mod_dir, "entities", ".decl", ent_files);
        for (const auto &ef : ent_files) {
            std::string txt;
            if (!read_file_text_rel(mod_dir, ef, txt)) continue;
            if (txt.find("type weapon") == std::string::npos && txt.find("type\tweapon") == std::string::npos) continue;
            size_t sl = ef.find_last_of('/');
            std::string base = (sl == std::string::npos) ? ef : ef.substr(sl + 1);
            std::string nm = base.substr(0, base.size() - 5);
            if (items.find(nm) == items.end()) {
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("label", JVal::make_str(nm));
                row.set("slot", JVal::make_cstr("rifle"));
                row.set("hold_pose", JVal::make_cstr("rifle"));
                row.set("has_decl", JVal::make_bool(true));
                row.set("has_script", JVal::make_bool(file_exists_rel(mod_dir, "scripts/weapon_" + nm + ".lua")));
                items[nm] = std::move(row);
            }
        }
    }

    JVal arr = JVal::make_arr();
    for (auto &kv : items) arr.push(std::move(kv.second));
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("weapons", std::move(arr));
    return 1;
}

int action_inspect_weapon(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)diags;
    std::string raw_name = params.str_or("name", params.str_or("weapon_name", "custom_rifle").c_str());
    std::string slug = sanitize_slug(raw_name, "custom_rifle");
    std::string recipe_rel = ".studio/recipes/weapons/" + slug + ".weapon.json";
    std::string decl_rel = "entities/" + slug + ".decl";
    std::string lua_rel = "scripts/weapon_" + slug + ".lua";

    JVal existing = JVal::make_obj();
    bool has_recipe = false;
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt) && json_parse(rtxt.c_str(), existing)) {
            has_recipe = true;
        }
    }

    JVal recipe;
    JVal empty_p = JVal::make_obj();
    populate_weapon_recipe(slug, existing, empty_p, recipe);

    std::vector<AmmoClipRow> ammo_rows;
    bool auto_healed = false;
    build_cheatkeep_safe_ammo_matrix(recipe, ammo_rows, auto_healed);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_weapon"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("has_recipe", JVal::make_bool(has_recipe));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("decl_path", JVal::make_str(decl_rel));
    out_res.set("lua_path", JVal::make_str(lua_rel));
    out_res.set("has_decl", JVal::make_bool(file_exists_rel(mod_dir, decl_rel)));
    out_res.set("has_script", JVal::make_bool(file_exists_rel(mod_dir, lua_rel)));
    out_res.set("cheatkeep_ammo_valid", JVal::make_bool(!auto_healed));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_save_weapon_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                              const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWPN_NO_MOD_DIR", "", 0,
                    "save_weapon_recipe requires a valid mod_dir.");
        return 0;
    }
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string raw_name = src.str_or("name", params.str_or("name", params.str_or("weapon_name", "custom_rifle").c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "custom_rifle");
    std::string recipe_rel = ".studio/recipes/weapons/" + slug + ".weapon.json";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal merged;
    populate_weapon_recipe(slug, existing, src, merged);
    std::vector<AmmoClipRow> ammo_rows;
    bool auto_healed = false;
    build_cheatkeep_safe_ammo_matrix(merged, ammo_rows, auto_healed);

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, merged, "wb_weapons:save_weapon_recipe", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("save_weapon_recipe"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("ammo_matrix_auto_healed", JVal::make_bool(auto_healed));
    out_res.set("recipe", std::move(merged));
    return 1;
}

int action_cook_weapon(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                       const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWPN_NO_MOD_DIR", "", 0,
                    "cook_weapon requires a valid mod_dir.");
        return 0;
    }

    std::string salt = ensure_mod_and_studio(mod_dir, diags);

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string raw_name = src.str_or("name", params.str_or("name", params.str_or("weapon_name", "custom_rifle").c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "custom_rifle");

    std::string recipe_rel = ".studio/recipes/weapons/" + slug + ".weapon.json";
    std::string decl_rel = "entities/" + slug + ".decl";
    std::string lua_rel = "scripts/weapon_" + slug + ".lua";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_weapon_recipe(slug, existing, src, recipe);

    std::vector<AmmoClipRow> ammo_rows;
    bool ammo_auto_healed = false;
    build_cheatkeep_safe_ammo_matrix(recipe, ammo_rows, ammo_auto_healed);

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_weapons:cook_weapon_recipe", diags)) {
        return 0;
    }

    std::string decl_text = build_weapon_decl_text(mod_dir, recipe, ammo_rows);
    int decl_conflicts = 0;
    if (!write_cooked_merged_transactional(bus, mod_dir, decl_rel, decl_text,
                                           "wb_weapons:cook_weapon_decl", &decl_conflicts, diags)) {
        return 0;
    }

    std::string wm_rel = recipe.str_or("worldmodel", "");
    std::string weapon_ent_rel;
    if (model_ref_usable_in_mod(mod_dir, wm_rel)) {
        weapon_ent_rel = "entities/weapons/" + slug + "_weaponent.decl";
        std::string we_text =
            "{\n"
            "\tinherit = \"weapons/weaponent\";\n"
            "\tedit = {\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tmodel = \"" + escape_decl_str(normalize_rel_path(wm_rel)) + "\";\n"
            "\t\t};\n"
            "\t};\n"
            "}\n";
        int we_conflicts = 0;
        if (!write_cooked_merged_transactional(bus, mod_dir, weapon_ent_rel, we_text,
                                               "wb_weapons:cook_weapon_entitydef", &we_conflicts, diags)) {
            return 0;
        }
    }

    std::string lua_text = build_weapon_lua_text(slug, recipe, ammo_rows);
    int lua_conflicts = 0;
    if (!write_cooked_merged_transactional(bus, mod_dir, lua_rel, lua_text,
                                           "wb_weapons:cook_weapon_lua", &lua_conflicts, diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("cook_weapon"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("salt", JVal::make_str(salt));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("decl_path", JVal::make_str(decl_rel));
    if (!weapon_ent_rel.empty()) {
        out_res.set("weapon_entity_def_path", JVal::make_str(weapon_ent_rel));
    }
    out_res.set("lua_path", JVal::make_str(lua_rel));
    out_res.set("hold_pose", JVal::make_str(recipe.str_or("hold_pose", "rifle")));
    out_res.set("weapon_anim_set", JVal::make_str(recipe.str_or("weapon_anim_set", "WEAPONANIM_RIFLE")));
    out_res.set("initial_ammo_decl", JVal::make_str(ammo_rows[0].ammo_decl));
    out_res.set("valid_ammo_clip_count", JVal::make_int(static_cast<int64_t>(ammo_rows.size())));
    out_res.set("ammo_matrix_auto_healed", JVal::make_bool(ammo_auto_healed));
    out_res.set("decl_merge_conflicts", JVal::make_int(decl_conflicts));
    out_res.set("lua_merge_conflicts", JVal::make_int(lua_conflicts));
    out_res.set("aim_ready_frame", JVal::make_int(recipe.int_or("aim_ready_frame", 0)));
    out_res.set("aim_ready_ms", JVal::make_num(recipe.num_or("aim_ready_ms", 0.0)));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

} /* namespace wbwpn */
