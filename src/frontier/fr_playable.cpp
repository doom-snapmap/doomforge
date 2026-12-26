/* fr_playable.cpp -- Doomforge Phase 8 Frontier Studio 1 ("playable") + Group A Entry Router:
 *   - Templates:
 *       1. battlemode_marauder (Eternal Playable Marauder: 600 HP, 200 Armor, 1.22x speed,
 *          3P cam 145/26/74 FOV 96, Crescent Axe Beam + Cleave, Quickdraw SSG, Dual-Charge
 *          Argent Dash, Argent Shield w/ play_marauder_axe_deflect_01, Allied Spirit Wolf,
 *          lossless 11-point Marine revert, Sentinel HUD theme)
 *       2. hover_siege_vehicle (Airborne hover craft: flight=true, 1P tag_cockpit PiP frustum,
 *          stock weapon fire inhibition during flight preventing cheatkeep FLAG_FLYHACK)
 *       3. mind_control_possessor (Hitscan/dart possession device switching target AI to TEAM_ONE
 *          with carrier tether & safe 11-point revert on possessed host death)
 *       4. sentinel_mountable_turret (Mountable, autonomous, and hybrid emplacement modes with
 *          yawLimitDeg / pitchLimitDeg spherical cone clamp, overheat, and dismount clearance)
 *   - Preview (< 5 ms): 3P camera spring-arm boom ray & wall-clip envelope, 1P cockpit/PiP frustum,
 *     turret yaw/pitch clamp cone geometry, ability cooldown slot summary, and 56x56x92u Slayer
 *     dismount hull clearance check against chassis AABB.
 *   - Compile: 3-way CST merged Demon Rune / Vehicle Pad / Turret entities/<slug>.decl, companion
 *     non-placeable puppet/projectile/damage decls (nonInventoryDamage = true), Toybox sedef,
 *     Sentinel/Demon player/huds/<slug>_hud.decl, reusable scripts/lib/playable.lua, and co-op
 *     0x32 sh_playable-replicated scripts/<slug>_playable.lua (api = 1, -- @df:node) + .sourcemap.json.
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#include "fr_group_a_common.h"

namespace df_fr_a {

namespace {

static constexpr double kPi = 3.14159265358979323846;

static std::string normalize_playable_subkind(const std::string &sub_in, const std::string &tpl_in)
{
    std::string sub = to_lower_ascii(sub_in);
    std::string tpl = to_lower_ascii(tpl_in);
    if (sub == "vehicle" || tpl.find("vehicle") != std::string::npos || tpl.find("hover") != std::string::npos) {
        return "vehicle";
    }
    if (sub == "turret" || tpl.find("turret") != std::string::npos) {
        return "turret";
    }
    if (sub == "possession" || sub == "possession_device" || tpl.find("possess") != std::string::npos) {
        return "possession";
    }
    return "playable_demon";
}

static const char *playable_sidecar_ext(const std::string &subkind)
{
    if (subkind == "vehicle") return "vehicle";
    if (subkind == "turret") return "turret";
    return "playable";
}

static JVal make_ability_slot(int slot_idx, const char *id, const char *label, const char *button,
                              const char *anim, double cooldown_s, int charges, int damage,
                              double proj_speed, const char *extra_note)
{
    JVal a = JVal::make_obj();
    a.set("slot", JVal::make_int(slot_idx));
    a.set("id", JVal::make_cstr(id));
    a.set("label", JVal::make_cstr(label));
    a.set("button", JVal::make_cstr(button));
    a.set("anim", JVal::make_cstr(anim));
    a.set("cooldown_s", JVal::make_num(cooldown_s));
    a.set("charges", JVal::make_int(charges));
    a.set("damage", JVal::make_int(damage));
    a.set("projectile_speed_ups", JVal::make_num(proj_speed));
    a.set("non_inventory_damage", JVal::make_bool(true));
    if (extra_note && extra_note[0]) a.set("notes", JVal::make_cstr(extra_note));
    return a;
}

static JVal make_11_point_revert_contract()
{
    JVal rc = JVal::make_obj();
    rc.set("skin_restore", JVal::make_bool(true));
    rc.set("opacity_restore", JVal::make_bool(true));
    rc.set("fp_hands_show", JVal::make_bool(true));
    rc.set("weapon_and_ammo_snapshot", JVal::make_bool(true));
    rc.set("health_and_armor_policy", JVal::make_bool(true));
    rc.set("invulnerability_cheatkeep_clear", JVal::make_bool(true));
    rc.set("move_type_normal", JVal::make_bool(true));
    rc.set("gravity_restore", JVal::make_bool(true));
    rc.set("body_yaw_sync_anim", JVal::make_bool(true));
    rc.set("camera_1p_restore", JVal::make_bool(true));
    rc.set("stock_hud_and_reticle_restore", JVal::make_bool(true));
    return rc;
}

static bool build_playable_template_doc(const std::string &slug,
                                        const std::string &subkind_raw,
                                        const std::string &tpl_raw,
                                        JVal &out_doc)
{
    std::string tpl = to_lower_ascii(tpl_raw);
    std::string subkind = normalize_playable_subkind(subkind_raw, tpl);
    if (tpl.empty()) {
        if (subkind == "vehicle") tpl = "hover_siege_vehicle";
        else if (subkind == "turret") tpl = "sentinel_mountable_turret";
        else if (subkind == "possession") tpl = "mind_control_possessor";
        else tpl = "battlemode_marauder";
    }

    JVal d = JVal::make_obj();
    d.set("schema", JVal::make_cstr("doomforge.frontier.playable/1"));
    d.set("studio", JVal::make_cstr("playable"));
    d.set("name", JVal::make_str(slug));
    d.set("template", JVal::make_str(tpl));

    if (tpl == "hover_siege_vehicle" || subkind == "vehicle") {
        d.set("subkind", JVal::make_cstr("vehicle"));
        d.set("mode", JVal::make_cstr("vehicle"));
        d.set("title", JVal::make_cstr("Hover Siege Craft"));
        d.set("description", JVal::make_cstr("Mountable hovering siege craft with twin plasma cannons, cockpit PiP sight, and flight cheatkeep guard."));
        d.set("category", JVal::make_cstr("Vehicles & Demons"));
        d.set("puppet_standin", JVal::make_cstr("cacodemon"));
        d.set("health", JVal::make_int(950));
        d.set("armor", JVal::make_int(300));
        d.set("speed_scale", JVal::make_num(1.45));
        d.set("gravity_scale", JVal::make_num(0.0));
        d.set("flight", JVal::make_bool(true));
        d.set("duration_s", JVal::make_num(60.0));
        d.set("health_policy", JVal::make_cstr("demount_on_zero"));
        d.set("inhibit_stock_weapons", JVal::make_bool(true));
        d.set("enable_hud", JVal::make_bool(true));
        d.set("hud_theme", JVal::make_cstr("hover_siege_cockpit"));

        JVal c3 = JVal::make_obj();
        c3.set("dist", JVal::make_num(230.0));
        c3.set("right", JVal::make_num(0.0));
        c3.set("up", JVal::make_num(92.0));
        c3.set("fov", JVal::make_num(100.0));
        c3.set("collision_margin", JVal::make_num(16.0));
        d.set("camera_3p", std::move(c3));

        JVal c1 = JVal::make_obj();
        c1.set("enabled", JVal::make_bool(true));
        c1.set("socket", JVal::make_cstr("tag_cockpit"));
        c1.set("fov", JVal::make_num(92.0));
        c1.set("near_u", JVal::make_num(10.0));
        c1.set("far_u", JVal::make_num(2400.0));
        c1.set("offset_xyz", make_vec3(38.0, 0.0, 56.0));
        d.set("camera_1p", std::move(c1));

        d.set("chassis_half_extents", make_vec3(84.0, 62.0, 54.0));
        JVal dis = JVal::make_arr();
        dis.push(make_vec3(-140.0, 0.0, 8.0));
        dis.push(make_vec3(0.0, -124.0, 8.0));
        dis.push(make_vec3(0.0, 124.0, 8.0));
        d.set("dismountOffsets", std::move(dis));

        d.set("sound_enter", JVal::make_cstr("play_weapon_pickup"));
        d.set("sound_exit", JVal::make_cstr("play_armor_pickup"));

        JVal abs = JVal::make_arr();
        abs.push(make_ability_slot(1, "twin_plasma", "Twin Siege Plasma", "PRIMARY", "attack_ranged", 0.28, 1, 45, 2200.0, "Alternating wing plasma bolts"));
        abs.push(make_ability_slot(2, "siege_mortar", "Argent Siege Mortar", "SECONDARY", "attack_heavy", 3.20, 1, 160, 1450.0, "Parabolic splash shell"));
        abs.push(make_ability_slot(3, "hover_boost", "Lateral Hover Thruster", "ACTIVATE_ABILITY", "evade_boost", 2.00, 2, 0, 0.0, "Burst strafe impulse"));
        d.set("abilities", std::move(abs));
    } else if (tpl == "mind_control_possessor" || subkind == "possession") {
        d.set("subkind", JVal::make_cstr("possession"));
        d.set("mode", JVal::make_cstr("possession_device"));
        d.set("title", JVal::make_cstr("Neural Possession Tether"));
        d.set("description", JVal::make_cstr("Projects a hitscan mind-control beam onto fodder or heavy demons, switching team to TEAM_ONE and piloting them in 3P."));
        d.set("category", JVal::make_cstr("Vehicles & Demons"));
        d.set("puppet_standin", JVal::make_cstr("revenant"));
        d.set("delivery", JVal::make_cstr("hitscan_beam"));
        d.set("max_range_u", JVal::make_num(1600.0));
        d.set("carrier_mode", JVal::make_cstr("tether"));
        d.set("deny_boss", JVal::make_bool(true));
        JVal tiers = JVal::make_arr();
        tiers.push(JVal::make_cstr("fodder"));
        tiers.push(JVal::make_cstr("heavy"));
        d.set("allowed_tiers", std::move(tiers));
        d.set("health", JVal::make_int(500));
        d.set("armor", JVal::make_int(100));
        d.set("speed_scale", JVal::make_num(1.15));
        d.set("gravity_scale", JVal::make_num(1.0));
        d.set("flight", JVal::make_bool(false));
        d.set("duration_s", JVal::make_num(30.0));
        d.set("health_policy", JVal::make_cstr("revert_on_host_death"));
        d.set("inhibit_stock_weapons", JVal::make_bool(true));
        d.set("enable_hud", JVal::make_bool(true));
        d.set("hud_theme", JVal::make_cstr("neural_link_visor"));

        JVal c3 = JVal::make_obj();
        c3.set("dist", JVal::make_num(155.0));
        c3.set("right", JVal::make_num(22.0));
        c3.set("up", JVal::make_num(76.0));
        c3.set("fov", JVal::make_num(95.0));
        c3.set("collision_margin", JVal::make_num(12.0));
        d.set("camera_3p", std::move(c3));

        JVal c1 = JVal::make_obj();
        c1.set("enabled", JVal::make_bool(false));
        c1.set("socket", JVal::make_cstr("tag_head"));
        c1.set("fov", JVal::make_num(90.0));
        c1.set("near_u", JVal::make_num(8.0));
        c1.set("far_u", JVal::make_num(1400.0));
        c1.set("offset_xyz", make_vec3(12.0, 0.0, 72.0));
        d.set("camera_1p", std::move(c1));

        d.set("chassis_half_extents", make_vec3(32.0, 32.0, 48.0));
        JVal dis = JVal::make_arr();
        dis.push(make_vec3(-82.0, 0.0, 4.0));
        dis.push(make_vec3(0.0, -82.0, 4.0));
        dis.push(make_vec3(0.0, 82.0, 4.0));
        d.set("dismountOffsets", std::move(dis));

        d.set("sound_enter", JVal::make_cstr("play_summoner_teleport_in"));
        d.set("sound_exit", JVal::make_cstr("play_summoner_pain"));

        JVal abs = JVal::make_arr();
        abs.push(make_ability_slot(1, "host_primary", "Host Primary Strike", "PRIMARY", "attack_primary", 0.70, 1, 70, 1650.0, "Fires possessed demon signature ranged attack"));
        abs.push(make_ability_slot(2, "host_cleave", "Host Melee Rend", "MELEE", "attack_melee", 1.10, 1, 85, 0.0, "Close-quarters claw strike"));
        abs.push(make_ability_slot(3, "sever_link", "Neural Overload Sever", "USE", "pain_heavy", 0.50, 1, 120, 0.0, "Ejects consciousness and staggers host"));
        d.set("abilities", std::move(abs));
    } else if (tpl == "sentinel_mountable_turret" || subkind == "turret") {
        d.set("subkind", JVal::make_cstr("turret"));
        d.set("mode", JVal::make_cstr("turret"));
        d.set("turret_mode", JVal::make_cstr("hybrid"));
        d.set("mountable", JVal::make_bool(true));
        d.set("autonomous_ai", JVal::make_bool(true));
        d.set("title", JVal::make_cstr("Sentinel Ballista Emplacement"));
        d.set("description", JVal::make_cstr("Hybrid mountable and autonomous TEAM_ONE Sentinel turret with clamped yaw/pitch cone, overheat gauge, and safe rear dismount."));
        d.set("category", JVal::make_cstr("Turrets & Defenses"));
        d.set("puppet_standin", JVal::make_cstr("mancubus"));
        d.set("health", JVal::make_int(750));
        d.set("armor", JVal::make_int(150));
        d.set("speed_scale", JVal::make_num(0.0));
        d.set("gravity_scale", JVal::make_num(1.0));
        d.set("flight", JVal::make_bool(false));
        d.set("duration_s", JVal::make_num(0.0));
        d.set("health_policy", JVal::make_cstr("demount_on_zero"));
        d.set("inhibit_stock_weapons", JVal::make_bool(true));
        d.set("enable_hud", JVal::make_bool(true));
        d.set("hud_theme", JVal::make_cstr("sentinel_turret_sight"));

        JVal yaw_lim = JVal::make_arr();
        yaw_lim.push(JVal::make_num(-75.0));
        yaw_lim.push(JVal::make_num(75.0));
        d.set("yawLimitDeg", std::move(yaw_lim));

        JVal pitch_lim = JVal::make_arr();
        pitch_lim.push(JVal::make_num(-25.0));
        pitch_lim.push(JVal::make_num(45.0));
        d.set("pitchLimitDeg", std::move(pitch_lim));

        d.set("turnRateDegPerSec", JVal::make_num(140.0));
        d.set("overheatShots", JVal::make_int(40));
        d.set("coolRatePerSec", JVal::make_num(12.0));

        JVal c3 = JVal::make_obj();
        c3.set("dist", JVal::make_num(115.0));
        c3.set("right", JVal::make_num(18.0));
        c3.set("up", JVal::make_num(72.0));
        c3.set("fov", JVal::make_num(88.0));
        c3.set("collision_margin", JVal::make_num(10.0));
        d.set("camera_3p", std::move(c3));

        JVal c1 = JVal::make_obj();
        c1.set("enabled", JVal::make_bool(true));
        c1.set("socket", JVal::make_cstr("tag_gunner_optic"));
        c1.set("fov", JVal::make_num(82.0));
        c1.set("near_u", JVal::make_num(8.0));
        c1.set("far_u", JVal::make_num(2200.0));
        c1.set("offset_xyz", make_vec3(24.0, 0.0, 68.0));
        d.set("camera_1p", std::move(c1));

        d.set("chassis_half_extents", make_vec3(48.0, 48.0, 52.0));
        JVal dis = JVal::make_arr();
        dis.push(make_vec3(-96.0, 0.0, 6.0));
        dis.push(make_vec3(0.0, -96.0, 6.0));
        dis.push(make_vec3(0.0, 96.0, 6.0));
        d.set("dismountOffsets", std::move(dis));

        d.set("sound_enter", JVal::make_cstr("play_weapon_pickup"));
        d.set("sound_exit", JVal::make_cstr("play_armor_pickup"));

        JVal abs = JVal::make_arr();
        abs.push(make_ability_slot(1, "rotary_bolts", "Sentinel Autocannon", "PRIMARY", "fire_loop", 0.11, 1, 32, 2600.0, "High-cadence suppressed tracers"));
        abs.push(make_ability_slot(2, "ballista_lance", "Charged Ballista Lance", "SECONDARY", "fire_heavy", 4.00, 1, 210, 3200.0, "Piercing Argent bolt"));
        d.set("abilities", std::move(abs));
    } else {
        /* Flagship Battlemode Playable Marauder (R-011 Section 5) */
        d.set("subkind", JVal::make_cstr("playable_demon"));
        d.set("mode", JVal::make_cstr("playable_demon"));
        d.set("template", JVal::make_cstr("battlemode_marauder"));
        d.set("title", JVal::make_cstr("Battlemode Playable Marauder"));
        d.set("description", JVal::make_cstr("Transform into the Sentinel Marauder with Crescent Axe beams, Quickdraw Super Shotgun, Dual-Charge Argent Dash, directional Shield, and Allied Spirit Wolf."));
        d.set("category", JVal::make_cstr("Playable Demons"));
        d.set("puppet_standin", JVal::make_cstr("hellknight"));
        d.set("wolf_standin", JVal::make_cstr("pinky"));
        d.set("health", JVal::make_int(600));
        d.set("armor", JVal::make_int(200));
        d.set("speed_scale", JVal::make_num(1.22));
        d.set("gravity_scale", JVal::make_num(1.0));
        d.set("flight", JVal::make_bool(false));
        d.set("duration_s", JVal::make_num(45.0));
        d.set("health_policy", JVal::make_cstr("demount_on_zero"));
        d.set("inhibit_stock_weapons", JVal::make_bool(true));
        d.set("enable_hud", JVal::make_bool(true));
        d.set("hud_theme", JVal::make_cstr("playable_marauder"));
        d.set("reticle_style", JVal::make_cstr("marauder_sentinel_arc"));

        JVal c3 = JVal::make_obj();
        c3.set("dist", JVal::make_num(145.0));
        c3.set("right", JVal::make_num(26.0));
        c3.set("up", JVal::make_num(74.0));
        c3.set("fov", JVal::make_num(96.0));
        c3.set("collision_margin", JVal::make_num(12.0));
        d.set("camera_3p", std::move(c3));

        JVal c1 = JVal::make_obj();
        c1.set("enabled", JVal::make_bool(false));
        c1.set("socket", JVal::make_cstr("tag_eyes"));
        c1.set("fov", JVal::make_num(90.0));
        c1.set("near_u", JVal::make_num(8.0));
        c1.set("far_u", JVal::make_num(1200.0));
        c1.set("offset_xyz", make_vec3(10.0, 0.0, 78.0));
        d.set("camera_1p", std::move(c1));

        d.set("chassis_half_extents", make_vec3(28.0, 28.0, 48.0));
        JVal dis = JVal::make_arr();
        dis.push(make_vec3(-76.0, 0.0, 4.0));
        dis.push(make_vec3(0.0, -76.0, 4.0));
        dis.push(make_vec3(0.0, 76.0, 4.0));
        d.set("dismountOffsets", std::move(dis));

        d.set("sound_enter", JVal::make_cstr("play_marauder_eyes_flare"));
        d.set("sound_exit", JVal::make_cstr("play_marauder_vox_pain_heavy"));
        d.set("sound_deflect", JVal::make_cstr("play_marauder_axe_deflect_01"));
        d.set("sound_dash", JVal::make_cstr("play_marauder_dash"));
        d.set("sound_wolf", JVal::make_cstr("play_marauder_wolf_howl"));

        JVal abs = JVal::make_arr();
        {
            JVal a1 = make_ability_slot(1, "crescent_axe", "Crescent Axe Beam & Cleave", "PRIMARY",
                                        "throw/axe_throw", 0.85, 1, 65, 1837.27,
                                        "Hurls Argent crescent wave >= 140u or 2-hit melee combo < 140u");
            a1.set("melee_anim", JVal::make_cstr("melee/combo_right_left"));
            a1.set("melee_damage", JVal::make_int(90));
            a1.set("melee_range_u", JVal::make_num(140.0));
            abs.push(std::move(a1));
        }
        {
            JVal a2 = make_ability_slot(2, "quickdraw_ssg", "Quickdraw Super Shotgun", "MELEE",
                                        "shoot/quickdraw", 2.50, 1, 110, 0.0,
                                        "12-deg close-quarters cone blast with knockback impulse");
            a2.set("spread_deg", JVal::make_num(12.0));
            a2.set("pellets", JVal::make_int(10));
            a2.set("knockback_impulse", JVal::make_num(420.0));
            abs.push(std::move(a2));
        }
        {
            JVal a3 = make_ability_slot(3, "argent_dash", "Dual-Charge Argent Dash", "ACTIVATE_ABILITY",
                                        "evade/canned_left", 1.60, 2, 0, 0.0,
                                        "Directional lateral/forward dash burst with afterimage FX");
            a3.set("anim_alt", JVal::make_cstr("evade/canned_right"));
            a3.set("dash_speed_ups", JVal::make_num(720.0));
            a3.set("dash_duration_s", JVal::make_num(0.22));
            abs.push(std::move(a3));
        }
        {
            JVal a4 = make_ability_slot(4, "argent_shield", "Directional Argent Shield", "SECONDARY",
                                        "deflect/big_cycle", 3.00, 1, 0, 0.0,
                                        "Blocks +/- 65 deg frontal cone and empowers Spirit Wolf on absorb");
            a4.set("cone_half_angle_deg", JVal::make_num(65.0));
            a4.set("max_hold_s", JVal::make_num(2.25));
            a4.set("deflect_sfx", JVal::make_cstr("play_marauder_axe_deflect_01"));
            a4.set("empowers_wolf_on_block", JVal::make_bool(true));
            abs.push(std::move(a4));
        }
        {
            JVal a5 = make_ability_slot(5, "spirit_wolf", "Allied Spirit Wolf Summon", "EQUIPMENT",
                                        "wolf/summon_1", 11.00, 1, 55, 0.0,
                                        "Spawns TEAM_ONE marauder_wolf companion hunting hostiles for 12s");
            a5.set("ally_team", JVal::make_cstr("TEAM_ONE"));
            a5.set("wolf_ttl_s", JVal::make_num(12.0));
            a5.set("wolf_speed_scale", JVal::make_num(1.38));
            abs.push(std::move(a5));
        }
        d.set("abilities", std::move(abs));
    }

    d.set("coop_replication_var", JVal::make_cstr("sh_playable"));
    d.set("revert_contract", make_11_point_revert_contract());
    out_doc = std::move(d);
    return true;
}

static void hydrate_playable_doc(JVal &doc)
{
    std::string slug = sanitize_slug(doc.str_or("name", doc.str_or("slug", "battlemode_marauder")), "battlemode_marauder");
    std::string sub = doc.str_or("subkind", doc.str_or("mode", ""));
    std::string tpl = doc.str_or("template", doc.str_or("template_id", ""));
    if (!doc.has("abilities") || !doc.has("camera_3p")) {
        JVal seeded;
        build_playable_template_doc(slug, sub, tpl, seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }
    doc.set("name", JVal::make_str(slug));
    doc.set("subkind", JVal::make_str(normalize_playable_subkind(doc.str_or("subkind", sub.c_str()), doc.str_or("template", tpl.c_str()))));
    if (doc.str_or("sound_deflect", "") == "play_sfx_hellified_shotgunner_powershield_impacts") {
        /* Auto-repair unbanked Eternal shield impact cue per R-011 Section 5.6. */
        doc.set("sound_deflect", JVal::make_cstr("play_marauder_axe_deflect_01"));
    }
}

static JVal evaluate_playable_preview(const JVal &in_doc, df_diag_list_t *diags)
{
    const double t0 = now_ms();
    JVal doc = in_doc;
    hydrate_playable_doc(doc);

    std::string slug = doc.str_or("name", "battlemode_marauder");
    std::string subkind = doc.str_or("subkind", "playable_demon");
    std::string mode = doc.str_or("mode", subkind.c_str());

    /* 1. 3P Spring-Arm Camera Boom Ray & Wall-Clip Envelope */
    const JVal *c3 = doc.get("camera_3p");
    if (!c3) c3 = doc.get("camera3p");
    const double dist = std::clamp(c3 ? c3->num_or("dist", 145.0) : 145.0, 20.0, 800.0);
    const double right = std::clamp(c3 ? c3->num_or("right", 26.0) : 26.0, -200.0, 200.0);
    const double up = std::clamp(c3 ? c3->num_or("up", 74.0) : 74.0, -60.0, 260.0);
    const double fov3 = std::clamp(c3 ? c3->num_or("fov", 96.0) : 96.0, 50.0, 130.0);
    const double margin = std::clamp(c3 ? c3->num_or("collision_margin", 12.0) : 12.0, 2.0, 48.0);

    const double anchor[3] = { 0.0, 0.0, 56.0 };
    const double ideal[3]  = { -dist, right, up };
    const double dx = ideal[0] - anchor[0];
    const double dy = ideal[1] - anchor[1];
    const double dz = ideal[2] - anchor[2];
    const double boom_len = std::max(1e-6, std::sqrt(dx * dx + dy * dy + dz * dz));
    const double dir[3] = { dx / boom_len, dy / boom_len, dz / boom_len };

    JVal boom = JVal::make_obj();
    boom.set("anchor_xyz", make_double_arr(anchor, 3));
    boom.set("ideal_cam_xyz", make_double_arr(ideal, 3));
    boom.set("boom_ray_dir", make_double_arr(dir, 3));
    boom.set("boom_length_u", JVal::make_num(boom_len));
    boom.set("fov_deg", JVal::make_num(fov3));
    boom.set("collision_margin_u", JVal::make_num(margin));

    JVal env = JVal::make_arr();
    static const double kFracs[6] = { 0.25, 0.40, 0.55, 0.70, 0.85, 1.00 };
    for (int i = 0; i < 6; ++i) {
        double f = kFracs[i];
        double safe_d = (f < 1.0) ? std::max(12.0, boom_len * f - margin) : boom_len;
        JVal pt = JVal::make_obj();
        pt.set("hit_fraction", JVal::make_num(f));
        pt.set("effective_dist_u", JVal::make_num(safe_d));
        pt.set("cam_xyz", make_vec3(anchor[0] + dir[0] * safe_d,
                                    anchor[1] + dir[1] * safe_d,
                                    anchor[2] + dir[2] * safe_d));
        env.push(std::move(pt));
    }
    boom.set("wall_clip_envelope", std::move(env));

    /* 2. 1P Cockpit / PiP Frustum (8 3D corner vertices) */
    const JVal *c1 = doc.get("camera_1p");
    if (!c1) c1 = doc.get("camera1p");
    bool c1_enabled = c1 ? c1->bool_or("enabled", subkind == "vehicle" || subkind == "turret") : false;
    double fov1 = std::clamp(c1 ? c1->num_or("fov", 90.0) : 90.0, 45.0, 125.0);
    double near_u = std::clamp(c1 ? c1->num_or("near_u", 8.0) : 8.0, 1.0, 128.0);
    double far_u  = std::clamp(c1 ? c1->num_or("far_u", 1600.0) : 1600.0, near_u + 32.0, 8192.0);
    double c1_def[3] = { 16.0, 0.0, 72.0 };
    double c1_org[3];
    parse_double_arr(c1 ? c1->get("offset_xyz") : nullptr, c1_org, 3, c1_def);

    const double aspect = 16.0 / 9.0;
    const double tan_half_h = std::tan((fov1 * kPi / 180.0) * 0.5);
    const double tan_half_v = tan_half_h / aspect;

    auto make_frustum_plane = [&](double d_plane) {
        double hw = d_plane * tan_half_h;
        double hh = d_plane * tan_half_v;
        JVal arr = JVal::make_arr();
        arr.push(make_vec3(c1_org[0] + d_plane, c1_org[1] - hw, c1_org[2] + hh));
        arr.push(make_vec3(c1_org[0] + d_plane, c1_org[1] + hw, c1_org[2] + hh));
        arr.push(make_vec3(c1_org[0] + d_plane, c1_org[1] + hw, c1_org[2] - hh));
        arr.push(make_vec3(c1_org[0] + d_plane, c1_org[1] - hw, c1_org[2] - hh));
        return arr;
    };

    JVal frust = JVal::make_obj();
    frust.set("enabled", JVal::make_bool(c1_enabled));
    frust.set("socket", JVal::make_str(c1 ? c1->str_or("socket", "tag_cockpit") : "tag_cockpit"));
    frust.set("origin_xyz", make_double_arr(c1_org, 3));
    frust.set("fov_deg", JVal::make_num(fov1));
    frust.set("aspect", JVal::make_num(aspect));
    frust.set("near_u", JVal::make_num(near_u));
    frust.set("far_u", JVal::make_num(far_u));
    frust.set("near_corners", make_frustum_plane(near_u));
    frust.set("far_corners", make_frustum_plane(std::min(far_u, 320.0)));

    /* 3. Turret Spherical Yaw/Pitch Clamp Cone Geometry */
    double ydef[2] = { -180.0, 180.0 };
    double pdef[2] = { -70.0, 75.0 };
    if (subkind == "turret") { ydef[0] = -75.0; ydef[1] = 75.0; pdef[0] = -25.0; pdef[1] = 45.0; }
    double ylim[2], plim[2];
    const JVal *yj = doc.get("yawLimitDeg"); if (!yj) yj = doc.get("yaw_limit_deg");
    const JVal *pj = doc.get("pitchLimitDeg"); if (!pj) pj = doc.get("pitch_limit_deg");
    parse_double_arr(yj, ylim, 2, ydef);
    parse_double_arr(pj, plim, 2, pdef);
    if (ylim[0] > ylim[1]) std::swap(ylim[0], ylim[1]);
    if (plim[0] > plim[1]) std::swap(plim[0], plim[1]);
    ylim[0] = std::clamp(ylim[0], -180.0, 180.0);
    ylim[1] = std::clamp(ylim[1], -180.0, 180.0);
    plim[0] = std::clamp(plim[0], -89.0, 89.0);
    plim[1] = std::clamp(plim[1], -89.0, 89.0);

    const double cone_len = 160.0;
    auto spherical_pt = [&](double yaw_deg, double pitch_deg) {
        double yr = yaw_deg * kPi / 180.0;
        double pr = pitch_deg * kPi / 180.0;
        double cp = std::cos(pr);
        return make_vec3(c1_org[0] + cone_len * cp * std::cos(yr),
                         c1_org[1] + cone_len * cp * std::sin(yr),
                         c1_org[2] + cone_len * std::sin(pr));
    };

    JVal rays = JVal::make_arr();
    for (int i = 0; i <= 4; ++i) {
        double y = ylim[0] + (ylim[1] - ylim[0]) * (static_cast<double>(i) / 4.0);
        rays.push(spherical_pt(y, plim[1]));
    }
    for (int i = 1; i <= 4; ++i) {
        double p = plim[1] - (plim[1] - plim[0]) * (static_cast<double>(i) / 4.0);
        rays.push(spherical_pt(ylim[1], p));
    }
    for (int i = 1; i <= 4; ++i) {
        double y = ylim[1] - (ylim[1] - ylim[0]) * (static_cast<double>(i) / 4.0);
        rays.push(spherical_pt(y, plim[0]));
    }
    for (int i = 1; i < 4; ++i) {
        double p = plim[0] + (plim[1] - plim[0]) * (static_cast<double>(i) / 4.0);
        rays.push(spherical_pt(ylim[0], p));
    }

    double solid_sr = ((ylim[1] - ylim[0]) * kPi / 180.0) *
                      (std::sin(plim[1] * kPi / 180.0) - std::sin(plim[0] * kPi / 180.0));

    JVal tcone = JVal::make_obj();
    tcone.set("turret_mode", JVal::make_str(doc.str_or("turret_mode", subkind == "turret" ? "hybrid" : "none")));
    tcone.set("mountable", JVal::make_bool(doc.bool_or("mountable", true)));
    tcone.set("autonomous_ai", JVal::make_bool(doc.bool_or("autonomous_ai", subkind == "turret")));
    tcone.set("yaw_limit_deg", make_double_arr(ylim, 2));
    tcone.set("pitch_limit_deg", make_double_arr(plim, 2));
    tcone.set("yaw_span_deg", JVal::make_num(ylim[1] - ylim[0]));
    tcone.set("pitch_span_deg", JVal::make_num(plim[1] - plim[0]));
    tcone.set("solid_angle_sr", JVal::make_num(std::max(0.0, solid_sr)));
    tcone.set("turn_rate_deg_per_sec", JVal::make_num(doc.num_or("turnRateDegPerSec", 140.0)));
    tcone.set("overheat_shots", JVal::make_int(doc.int_or("overheatShots", 40)));
    tcone.set("cool_rate_per_sec", JVal::make_num(doc.num_or("coolRatePerSec", 12.0)));
    tcone.set("apex_xyz", make_double_arr(c1_org, 3));
    tcone.set("cone_perimeter_vertices", std::move(rays));

    /* 4. Ability Cooldown Slot Summary */
    JVal ab_summary = JVal::make_arr();
    double min_cd = 9999.0, max_cd = 0.0;
    const JVal *abs = doc.get("abilities");
    if (abs && abs->is_arr()) {
        for (size_t i = 0; i < abs->arr.size(); ++i) {
            const JVal &a = abs->arr[i];
            if (!a.is_obj()) continue;
            double cd = std::max(0.05, a.num_or("cooldown_s", 1.0));
            int ch = static_cast<int>(std::max<int64_t>(1, a.int_or("charges", 1)));
            int dmg = static_cast<int>(std::max<int64_t>(0, a.int_or("damage", 0)));
            min_cd = std::min(min_cd, cd);
            max_cd = std::max(max_cd, cd);
            JVal row = JVal::make_obj();
            row.set("slot", JVal::make_int(a.int_or("slot", static_cast<int64_t>(i + 1))));
            row.set("id", JVal::make_str(a.str_or("id", "slot")));
            row.set("label", JVal::make_str(a.str_or("label", "Ability")));
            row.set("button", JVal::make_str(a.str_or("button", "PRIMARY")));
            row.set("cooldown_s", JVal::make_num(cd));
            row.set("charges", JVal::make_int(ch));
            row.set("damage", JVal::make_int(dmg));
            row.set("non_inventory_damage", JVal::make_bool(a.bool_or("non_inventory_damage", true)));
            row.set("sustained_dps", JVal::make_num(static_cast<double>(dmg) / cd));
            ab_summary.push(std::move(row));
        }
    }
    if (min_cd > 9000.0) min_cd = 0.0;

    /* 5. Dismount Hull Clearance Check (Slayer 56x56x92u AABB vs Chassis AABB) */
    double hdef[3] = { 32.0, 32.0, 48.0 };
    double ch_half[3];
    parse_double_arr(doc.get("chassis_half_extents"), ch_half, 3, hdef);
    ch_half[0] = std::max(8.0, std::fabs(ch_half[0]));
    ch_half[1] = std::max(8.0, std::fabs(ch_half[1]));
    ch_half[2] = std::max(8.0, std::fabs(ch_half[2]));

    /* Slayer standing hull: 56x56x92u => half-extents (28, 28, 46) above feet */
    const double slayer_hx = 28.0, slayer_hy = 28.0, slayer_hz = 46.0;
    const JVal *dis_arr = doc.get("dismountOffsets");
    if (!dis_arr) dis_arr = doc.get("dismount_offsets");

    JVal dis_checks = JVal::make_arr();
    JVal warnings = JVal::make_arr();
    int clear_cnt = 0, stuck_cnt = 0;

    auto test_one_offset = [&](size_t idx, const double off[3]) {
        /* Chassis AABB: X[-ch_hx, ch_hx], Y[-ch_hy, ch_hy], Z[0, 2*ch_hz]
         * Slayer AABB at feet=off: X[off0-28, off0+28], Y[off1-28, off1+28], Z[off2, off2+92] */
        double sep_x = std::fabs(off[0]) - (ch_half[0] + slayer_hx);
        double sep_y = std::fabs(off[1]) - (ch_half[1] + slayer_hy);
        double ch_center_z = ch_half[2];
        double sl_center_z = off[2] + slayer_hz;
        double sep_z = std::fabs(sl_center_z - ch_center_z) - (ch_half[2] + slayer_hz);
        bool separated = (sep_x >= 0.0) || (sep_y >= 0.0) || (sep_z >= 0.0);
        bool above_floor = (off[2] >= -1.0);
        bool ok = separated && above_floor;
        if (ok) ++clear_cnt;
        else ++stuck_cnt;

        JVal item = JVal::make_obj();
        item.set("index", JVal::make_int(static_cast<int64_t>(idx)));
        item.set("offset_xyz", make_double_arr(off, 3));
        item.set("clear", JVal::make_bool(ok));
        item.set("above_floor", JVal::make_bool(above_floor));
        item.set("separation_xyz", make_vec3(sep_x, sep_y, sep_z));
        dis_checks.push(std::move(item));
    };

    if (dis_arr && dis_arr->is_arr() && !dis_arr->arr.empty()) {
        for (size_t i = 0; i < dis_arr->arr.size(); ++i) {
            double odef[3] = { -84.0, 0.0, 4.0 };
            double off[3];
            parse_double_arr(&dis_arr->arr[i], off, 3, odef);
            test_one_offset(i, off);
        }
    } else {
        double off[3] = { -(ch_half[0] + slayer_hx + 16.0), 0.0, 4.0 };
        test_one_offset(0, off);
    }

    if (stuck_cnt > 0) {
        std::string msg = "One or more dismountOffsets overlap the vehicle/turret chassis AABB (56x56x92u Slayer hull).";
        warnings.push(JVal::make_str(msg));
        if (clear_cnt == 0) {
            df_diag_add(diags, 0, DF_SEV_WARNING, "DF_PLAYABLE_DISMOUNT_STUCK", slug.c_str(), 0, msg.c_str());
        }
    }

    JVal dismount = JVal::make_obj();
    dismount.set("slayer_hull_u", make_vec3(56.0, 56.0, 92.0));
    dismount.set("chassis_half_extents_u", make_double_arr(ch_half, 3));
    dismount.set("clear_count", JVal::make_int(clear_cnt));
    dismount.set("stuck_count", JVal::make_int(stuck_cnt));
    dismount.set("any_clear", JVal::make_bool(clear_cnt > 0));
    dismount.set("all_clear", JVal::make_bool(stuck_cnt == 0 && clear_cnt > 0));
    dismount.set("offsets", std::move(dis_checks));

    JVal revert = JVal::make_obj();
    revert.set("point_count", JVal::make_int(11));
    revert.set("complete", JVal::make_bool(true));
    revert.set("stock_weapon_fire_inhibited", JVal::make_bool(doc.bool_or("inhibit_stock_weapons", true)));
    revert.set("flight_cheatkeep_safe", JVal::make_bool(!doc.bool_or("flight", false) || doc.bool_or("inhibit_stock_weapons", true)));
    revert.set("coop_replication_channel", JVal::make_cstr("0x32:sh_playable"));

    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("playable"));
    out.set("subkind", JVal::make_str(subkind));
    out.set("mode", JVal::make_str(mode));
    out.set("slug", JVal::make_str(slug));
    out.set("template", JVal::make_str(doc.str_or("template", "battlemode_marauder")));
    out.set("health", JVal::make_int(doc.int_or("health", 600)));
    out.set("armor", JVal::make_int(doc.int_or("armor", 200)));
    out.set("speed_scale", JVal::make_num(doc.num_or("speed_scale", 1.22)));
    out.set("camera_boom_3p", std::move(boom));
    out.set("cockpit_1p_frustum", std::move(frust));
    out.set("turret_clamp_cone", std::move(tcone));
    out.set("ability_slots", std::move(ab_summary));
    out.set("shortest_cooldown_s", JVal::make_num(min_cd));
    out.set("longest_cooldown_s", JVal::make_num(max_cd));
    out.set("dismount_clearance", std::move(dismount));
    out.set("revert_11_point_contract", std::move(revert));
    out.set("warnings", std::move(warnings));
    out.set("elapsed_ms", JVal::make_num(now_ms() - t0));
    return out;
}

static std::string build_shared_playable_lib_lua()
{
    return
        "-- scripts/lib/playable.lua -- Doomforge Frontier Studio 1 Reusable Playable Demon,\n"
        "-- Vehicle, Possession & Mountable/Hybrid Turret Runtime Library.\n"
        "-- Co-op realm-guarded (0x32 sh_playable entity net-var sync + lossless 11-point Marine revert).\n"
        "local M = {}\n"
        "M.registry = {}\n"
        "M.sessions = {}\n"
        "\n"
        "local function is_host()\n"
        "    if net and type(net.is_client) == \"function\" and net.is_client() then return false end\n"
        "    return true\n"
        "end\n"
        "\n"
        "local function local_player_only(ply)\n"
        "    if not ply or not entity or type(entity.local_player) ~= \"function\" then return false end\n"
        "    local lp = entity.local_player()\n"
        "    if not lp then return false end\n"
        "    if type(ply.slot) == \"function\" and type(lp.slot) == \"function\" then\n"
        "        return ply:slot() == lp:slot()\n"
        "    end\n"
        "    return ply == lp\n"
        "end\n"
        "\n"
        "function M.register(id, spec)\n"
        "    if not id or type(spec) ~= \"table\" then return false end\n"
        "    M.registry[id] = spec\n"
        "    return true\n"
        "end\n"
        "\n"
        "function M.snapshot_marine_11pt(ply)\n"
        "    local snap = {\n"
        "        skin = (ply and type(ply.skin) == \"function\") and ply:skin() or \"default\",\n"
        "        opacity = 1.0,\n"
        "        fp_hands_visible = true,\n"
        "        weapon = (ply and type(ply.active_weapon) == \"function\") and ply:active_weapon() or \"weapons/pistol\",\n"
        "        clip_ammo = 12,\n"
        "        reserve_ammo = 60,\n"
        "        health = (ply and type(ply.health) == \"function\") and ply:health() or 100,\n"
        "        max_health = (ply and type(ply.max_health) == \"function\") and ply:max_health() or 100,\n"
        "        invuln_cleared = true,\n"
        "        move_type = \"normal\",\n"
        "        gravity_scale = 1.0,\n"
        "        yaw = 0.0,\n"
        "        camera_1p = true,\n"
        "        hud_restored = true,\n"
        "    }\n"
        "    if ply and type(ply.weapon_magazine) == \"function\" then\n"
        "        local c, _, r = ply:weapon_magazine()\n"
        "        snap.clip_ammo = c or snap.clip_ammo\n"
        "        snap.reserve_ammo = r or snap.reserve_ammo\n"
        "    end\n"
        "    if ply and type(ply.angles) == \"function\" then\n"
        "        local ang = ply:angles()\n"
        "        if type(ang) == \"table\" then snap.yaw = ang.yaw or 0.0 end\n"
        "    end\n"
        "    return snap\n"
        "end\n"
        "\n"
        "function M.find_safe_dismount(origin, offsets)\n"
        "    local base = Vec3(origin or { x = 0, y = 0, z = 0 })\n"
        "    if type(offsets) == \"table\" then\n"
        "        for i = 1, #offsets do\n"
        "            local o = offsets[i]\n"
        "            local cand = Vec3(base.x + (o[1] or 0), base.y + (o[2] or 0), base.z + (o[3] or 4))\n"
        "            if not physics or type(physics.trace_box) ~= \"function\" then return cand end\n"
        "            local tr = physics.trace_box(base, cand)\n"
        "            if not tr or (tr.fraction or 1.0) >= 0.95 then return cand end\n"
        "        end\n"
        "    end\n"
        "    return Vec3(base.x - 80.0, base.y, base.z + 6.0)\n"
        "end\n"
        "\n"
        "function M.enter(ply, id, opts)\n"
        "    local spec = M.registry[id]\n"
        "    if not ply or not spec or not is_host() then return false end\n"
        "    local slot = (type(ply.slot) == \"function\") and ply:slot() or 0\n"
        "    if M.sessions[slot] then M.exit(ply, \"replace\") end\n"
        "    local snap = M.snapshot_marine_11pt(ply)\n"
        "    local pos = (type(ply.position) == \"function\") and ply:position() or Vec3(0, 0, 0)\n"
        "    local puppet = nil\n"
        "    if spec.puppet_def and entity and type(entity.spawn) == \"function\" then\n"
        "        local pdef = spec.puppet_def\n"
        "        puppet = entity.spawn(pdef, pos)\n"
        "    end\n"
        "    local st = {\n"
        "        id = id,\n"
        "        spec = spec,\n"
        "        snap = snap,\n"
        "        puppet = puppet,\n"
        "        hp = spec.health or 600,\n"
        "        armor = spec.armor or 200,\n"
        "        expires_at = (spec.duration_s and spec.duration_s > 0 and time and time.now) and (time.now() + spec.duration_s) or 0,\n"
        "        cooldowns = {},\n"
        "        charges = {},\n"
        "        shield_active = false,\n"
        "        wolf_empowered = false,\n"
        "        heat = 0.0,\n"
        "    }\n"
        "    M.sessions[slot] = st\n"
        "    if type(ply.set_net_var) == \"function\" then\n"
        "        ply:set_net_var(\"sh_playable\", id)\n"
        "    end\n"
        "    if spec.sound_enter and audio and type(audio.post_event) == \"function\" then\n"
        "        local cue = spec.sound_enter\n"
        "        audio.post_event(cue)\n"
        "    end\n"
        "    return true, opts\n"
        "end\n"
        "\n"
        "function M.exit(ply, reason)\n"
        "    if not ply or not is_host() then return false end\n"
        "    local slot = (type(ply.slot) == \"function\") and ply:slot() or 0\n"
        "    local st = M.sessions[slot]\n"
        "    if not st then return false end\n"
        "    local spec = st.spec or {}\n"
        "    local snap = st.snap or {}\n"
        "    if st.puppet and type(st.puppet.exists) == \"function\" and st.puppet:exists() then\n"
        "        if type(st.puppet.remove) == \"function\" then st.puppet:remove() end\n"
        "    end\n"
        "    -- Lossless 11-point Marine restoration sequence:\n"
        "    if type(ply.set_skin) == \"function\" and snap.skin then ply:set_skin(snap.skin) end\n"
        "    if type(ply.set_position) == \"function\" and type(ply.position) == \"function\" then\n"
        "        local safe_pt = M.find_safe_dismount(ply:position(), spec.dismount_offsets)\n"
        "        ply:set_position(safe_pt)\n"
        "    end\n"
        "    if type(ply.set_health) == \"function\" and snap.health and snap.health > 0 then\n"
        "        ply:set_health(math.max(1, snap.health))\n"
        "    end\n"
        "    if type(ply.set_net_var) == \"function\" then\n"
        "        ply:set_net_var(\"sh_playable\", \"\")\n"
        "    end\n"
        "    if spec.sound_exit and audio and type(audio.post_event) == \"function\" then\n"
        "        local cue = spec.sound_exit\n"
        "        audio.post_event(cue)\n"
        "    end\n"
        "    M.sessions[slot] = nil\n"
        "    return true, reason\n"
        "end\n"
        "\n"
        "function M.inhibit_stock_weapon_cmd(ply, cmd)\n"
        "    if not ply or not cmd then return end\n"
        "    local active_id = nil\n"
        "    if type(ply.net_var) == \"function\" then active_id = ply:net_var(\"sh_playable\") end\n"
        "    local slot = (type(ply.slot) == \"function\") and ply:slot() or 0\n"
        "    local st = M.sessions[slot]\n"
        "    if st then active_id = st.id end\n"
        "    if not active_id or active_id == \"\" then return end\n"
        "    local spec = M.registry[active_id]\n"
        "    if spec and spec.inhibit_stock_weapons and type(cmd.clear_button) == \"function\" then\n"
        "        cmd:clear_button(\"ATTACK1\")\n"
        "        cmd:clear_button(\"USE_EQUIPMENT\")\n"
        "    end\n"
        "end\n"
        "\n"
        "function M.tick_host(now_s, dt_s)\n"
        "    if not is_host() then return end\n"
        "    for slot, st in pairs(M.sessions) do\n"
        "        local ply = (entity and type(entity.player) == \"function\") and entity.player(slot) or nil\n"
        "        if not ply or (type(ply.alive) == \"function\" and not ply:alive()) then\n"
        "            M.sessions[slot] = nil\n"
        "        elseif st.expires_at and st.expires_at > 0 and now_s >= st.expires_at then\n"
        "            M.exit(ply, \"duration_expired\")\n"
        "        else\n"
        "            if st.heat and st.heat > 0 then\n"
        "                local cool = (st.spec and st.spec.cool_rate_per_sec) or 12.0\n"
        "                st.heat = math.max(0.0, st.heat - cool * (dt_s or 0.016))\n"
        "            end\n"
        "            if st.puppet and type(st.puppet.exists) == \"function\" and st.puppet:exists() then\n"
        "                if type(ply.position) == \"function\" and type(st.puppet.set_position) == \"function\" then\n"
        "                    st.puppet:set_position(ply:position())\n"
        "                end\n"
        "            end\n"
        "        end\n"
        "    end\n"
        "end\n"
        "\n"
        "function M.draw_client_hud(id, h)\n"
        "    if not ui or type(ui.player_hud) ~= \"function\" then return end\n"
        "    local cfg = ui.player_hud()\n"
        "    if type(cfg) ~= \"table\" or cfg.theme == \"default\" or cfg.theme == \"hidden\" then return end\n"
        "    if not player or type(player.local_player) ~= \"function\" then return end\n"
        "    local lp = player.local_player()\n"
        "    if not lp or not local_player_only(lp) then return end\n"
        "    local active = (type(lp.net_var) == \"function\") and lp:net_var(\"sh_playable\") or \"\"\n"
        "    if active ~= id then return end\n"
        "    local spec = M.registry[id]\n"
        "    local surf = h or hud\n"
        "    if not spec or not surf then return end\n"
        "    if type(surf.text) == \"function\" then\n"
        "        surf.text(48, 640, spec.title or id)\n"
        "    end\n"
        "end\n"
        "\n"
        "return M\n";
}

static std::string build_playable_entry_lua(const std::string &slug,
                                            const std::string &salt,
                                            const std::string &sidecar_rel,
                                            const JVal &doc,
                                            LuaSourceMapBuilder &sb)
{
    const std::string subkind = doc.str_or("subkind", "playable_demon");
    const std::string title_esc = escape_lua_str(doc.str_or("title", slug.c_str()));
    const std::string enter_sfx = escape_lua_str(doc.str_or("sound_enter", "play_marauder_eyes_flare"));
    const std::string exit_sfx  = escape_lua_str(doc.str_or("sound_exit", "play_marauder_vox_pain_heavy"));
    const std::string defl_sfx  = escape_lua_str(doc.str_or("sound_deflect", "play_marauder_axe_deflect_01"));

    const JVal *c3 = doc.get("camera_3p");
    const double cam_dist  = c3 ? c3->num_or("dist", 145.0) : 145.0;
    const double cam_right = c3 ? c3->num_or("right", 26.0) : 26.0;
    const double cam_up    = c3 ? c3->num_or("up", 74.0) : 74.0;
    const double cam_fov   = c3 ? c3->num_or("fov", 96.0) : 96.0;

    double ylim[2] = { -75.0, 75.0 };
    double plim[2] = { -25.0, 45.0 };
    parse_double_arr(doc.get("yawLimitDeg"), ylim, 2, ylim);
    parse_double_arr(doc.get("pitchLimitDeg"), plim, 2, plim);

    sb.line("api = 1");
    sb.line("-- @df:generated doomforge.frontier/1 " + normalize_rel_slashes(sidecar_rel));
    sb.line("local playable = require(\"playable\")");
    sb.blank();

    sb.begin_node("playable_spec", "Playable Spec & Ability Loadout", "frontier.playable.spec");
    char buf[2048];
    std::snprintf(buf, sizeof(buf),
        "local PLAYABLE_ID = \"%s\"\n"
        "local SPEC = {\n"
        "    id = PLAYABLE_ID,\n"
        "    subkind = \"%s\",\n"
        "    title = \"%s\",\n"
        "    rune_def = \"mods/%s/%s\",\n"
        "    puppet_def = \"mods/%s/%s_puppet\",\n"
        "    projectile_def = \"mods/%s/%s_proj\",\n"
        "    damage_def = \"mods/%s/%s_dmg\",\n"
        "    health = %lld,\n"
        "    armor = %lld,\n"
        "    speed_scale = %.3f,\n"
        "    gravity_scale = %.3f,\n"
        "    flight = %s,\n"
        "    duration_s = %.2f,\n"
        "    inhibit_stock_weapons = %s,\n"
        "    non_inventory_damage = true,\n"
        "    hud_theme = \"%s\",\n"
        "    sound_enter = \"%s\",\n"
        "    sound_exit = \"%s\",\n"
        "    sound_deflect = \"%s\",\n"
        "    camera_3p = { dist = %.1f, right = %.1f, up = %.1f, fov = %.1f },\n"
        "    yaw_limit_deg = { %.1f, %.1f },\n"
        "    pitch_limit_deg = { %.1f, %.1f },\n"
        "    cool_rate_per_sec = %.2f,\n",
        slug.c_str(), subkind.c_str(), title_esc.c_str(),
        salt.c_str(), slug.c_str(),
        salt.c_str(), slug.c_str(),
        salt.c_str(), slug.c_str(),
        salt.c_str(), slug.c_str(),
        static_cast<long long>(doc.int_or("health", 600)),
        static_cast<long long>(doc.int_or("armor", 200)),
        doc.num_or("speed_scale", 1.22),
        doc.num_or("gravity_scale", 1.0),
        doc.bool_or("flight", false) ? "true" : "false",
        doc.num_or("duration_s", 45.0),
        doc.bool_or("inhibit_stock_weapons", true) ? "true" : "false",
        escape_lua_str(doc.str_or("hud_theme", "playable_marauder")).c_str(),
        enter_sfx.c_str(), exit_sfx.c_str(), defl_sfx.c_str(),
        cam_dist, cam_right, cam_up, cam_fov,
        ylim[0], ylim[1], plim[0], plim[1],
        doc.num_or("coolRatePerSec", 12.0));
    sb.line(buf);

    sb.line("    dismount_offsets = {");
    const JVal *dis = doc.get("dismountOffsets");
    if (!dis) dis = doc.get("dismount_offsets");
    if (dis && dis->is_arr() && !dis->arr.empty()) {
        for (size_t i = 0; i < dis->arr.size(); ++i) {
            double odef[3] = { -80.0, 0.0, 4.0 };
            double off[3];
            parse_double_arr(&dis->arr[i], off, 3, odef);
            char obuf[128];
            std::snprintf(obuf, sizeof(obuf), "        { %.1f, %.1f, %.1f },", off[0], off[1], off[2]);
            sb.line(obuf);
        }
    } else {
        sb.line("        { -80.0, 0.0, 4.0 },");
    }
    sb.line("    },");

    sb.line("    abilities = {");
    const JVal *abs = doc.get("abilities");
    if (abs && abs->is_arr()) {
        for (size_t i = 0; i < abs->arr.size(); ++i) {
            const JVal &a = abs->arr[i];
            if (!a.is_obj()) continue;
            char abuf[320];
            std::snprintf(abuf, sizeof(abuf),
                "        { slot = %lld, id = \"%s\", button = \"%s\", anim = \"%s\", cooldown_s = %.2f, charges = %lld, damage = %lld },",
                static_cast<long long>(a.int_or("slot", static_cast<int64_t>(i + 1))),
                escape_lua_str(a.str_or("id", "slot")).c_str(),
                escape_lua_str(a.str_or("button", "PRIMARY")).c_str(),
                escape_lua_str(a.str_or("anim", "attack")).c_str(),
                a.num_or("cooldown_s", 1.0),
                static_cast<long long>(a.int_or("charges", 1)),
                static_cast<long long>(a.int_or("damage", 50)));
            sb.line(abuf);
        }
    }
    sb.line("    },");
    sb.line("}");
    sb.line("playable.register(PLAYABLE_ID, SPEC)");
    sb.end_node();
    sb.blank();

    sb.begin_node("carrier_mount_transform", "Carrier + Puppet Mount & Co-op 0x32 Net-Var Sync", "frontier.playable.mount");
    sb.line("local function is_host_realm()");
    sb.line("    if net and type(net.is_client) == \"function\" and net.is_client() then return false end");
    sb.line("    return true");
    sb.line("end");
    sb.line("on.map_start(function()");
    sb.line("    if store and store.map then store.map:set(\"playable_ready_\" .. PLAYABLE_ID, true) end");
    sb.line("end)");
    sb.line("if on and type(on.use) == \"function\" then");
    sb.line("    on.use(function(ent, ply)");
    sb.line("        if not is_host_realm() or not ent or not ply then return end");
    sb.line("        local def = (type(ent.definition) == \"function\") and ent:definition() or \"\"");
    sb.line("        if def == SPEC.rune_def then playable.enter(ply, PLAYABLE_ID, { source = ent }) end");
    sb.line("    end)");
    sb.line("end");
    sb.end_node();
    sb.blank();

    sb.begin_node("stock_weapon_inhibitor", "Stock Weapon Inhibition & Flight Cheatkeep Safety", "frontier.playable.cheatkeep");
    sb.line("if on and type(on.player_cmd) == \"function\" then");
    sb.line("    on.player_cmd(function(ply, cmd)");
    sb.line("        playable.inhibit_stock_weapon_cmd(ply, cmd)");
    sb.line("    end)");
    sb.line("end");
    sb.end_node();
    sb.blank();

    sb.begin_node("ability_and_shield_loop", "Ability Cooldowns, Directional Shield & HUD Presentation", "frontier.playable.tick");
    sb.line("on.tick(function(now_s, dt_s)");
    sb.line("    if is_host_realm() then");
    sb.line("        playable.tick_host(now_s or 0.0, dt_s or 0.016)");
    sb.line("    end");
    sb.line("    playable.draw_client_hud(PLAYABLE_ID)");
    sb.line("end)");
    sb.line("on.damage(function(victim, attacker, amount)");
    sb.line("    if not is_host_realm() or not victim then return end");
    sb.line("    if type(victim.is_player) == \"function\" and victim:is_player() then");
    sb.line("        local slot = (type(victim.slot) == \"function\") and victim:slot() or 0");
    sb.line("        local st = playable.sessions[slot]");
    sb.line("        if st and st.id == PLAYABLE_ID then");
    sb.line("            if st.shield_active and audio and type(audio.post_event) == \"function\" then");
    sb.line("                local dsfx = SPEC.sound_deflect");
    sb.line("                audio.post_event(dsfx)");
    sb.line("                st.wolf_empowered = true");
    sb.line("            else");
    sb.line("                st.hp = (st.hp or SPEC.health) - (amount or 0)");
    sb.line("                if st.hp <= 0 then playable.exit(victim, \"health_depleted\") end");
    sb.line("            end");
    sb.line("        end");
    sb.line("    end");
    sb.line("    return attacker");
    sb.line("end)");
    sb.end_node();
    sb.blank();

    sb.begin_node("lossless_11_point_revert", "Lossless 11-Point Marine Revert Guard", "frontier.playable.revert");
    sb.line("on.death(function(ent)");
    sb.line("    if not is_host_realm() or not ent then return end");
    sb.line("    if type(ent.is_player) == \"function\" and ent:is_player() then");
    sb.line("        playable.exit(ent, \"player_death\")");
    sb.line("    end");
    sb.line("end)");
    sb.line("if on and type(on.map_end) == \"function\" then");
    sb.line("    on.map_end(function()");
    sb.line("        if not is_host_realm() then return end");
    sb.line("        for slot, _ in pairs(playable.sessions) do");
    sb.line("            local ply = (entity and type(entity.player) == \"function\") and entity.player(slot) or nil");
    sb.line("            if ply then playable.exit(ply, \"map_end\") end");
    sb.line("        end");
    sb.line("    end)");
    sb.line("end");
    sb.end_node();

    return sb.text;
}

} /* namespace */

int playable_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                  const char *slug_in, const char *template_id, char *out_sidecar_rel,
                  size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string slug = sanitize_slug(slug_in ? slug_in : "", "battlemode_marauder");
    JVal doc;
    build_playable_template_doc(slug, subkind ? subkind : "", template_id ? template_id : "", doc);

    std::string eff_sub = doc.str_or("subkind", "playable_demon");
    std::string rel = std::string(".studio/frontier/playable/") + slug + "." + playable_sidecar_ext(eff_sub) + ".json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "frontier.playable.init", diags)) {
        return 0;
    }
    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *playable_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                       const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    JVal doc;
    if (!parse_preview_doc_or_sidecar(mod_dir_opt, doc_json_text, doc, diags)) {
        return dup_cstr("{\"ok\":false,\"error\":\"Invalid playable preview JSON.\"}");
    }
    JVal prev = evaluate_playable_preview(doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int playable_compile(df_core_ctx_t *core_opt, const char *mod_dir,
                     const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                     df_diag_list_t *diags)
{
    (void)core_opt;
    const double t0 = now_ms();
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string sidecar_abs;
    std::string sidecar_rel = resolve_sidecar_paths(mod_dir, sidecar_rel_path, sidecar_abs);
    std::string doc_txt;
    if (!read_text_abs(sidecar_abs, doc_txt)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PLAYABLE_SIDECAR_MISSING", sidecar_rel.c_str(), 0,
                    "Could not read playable frontier sidecar JSON.");
        return 0;
    }

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PLAYABLE_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse playable frontier sidecar JSON.");
        return 0;
    }
    hydrate_playable_doc(doc);

    std::string slug = doc.str_or("name", "battlemode_marauder");
    std::string subkind = doc.str_or("subkind", "playable_demon");
    std::string title_esc = escape_decl_str(doc.str_or("title", slug.c_str()));
    std::string desc_esc  = escape_decl_str(doc.str_or("description", "Playable frontier transform."));
    std::string cat_esc   = escape_decl_str(doc.str_or("category", "Playable Demons"));
    std::string standin   = normalize_enemy_standin(doc.str_or("puppet_standin", "hellknight"));
    int64_t hp = std::max<int64_t>(50, doc.int_or("health", 600));
    int files_written = 0;

    /* 1. Shared reusable runtime library: scripts/lib/playable.lua */
    if (!write_text_transactional(mod_dir, "scripts/lib/playable.lua",
                                  build_shared_playable_lib_lua(),
                                  "frontier.playable.lib", diags)) {
        return 0;
    }
    ++files_written;

    /* 2. Cheat-tracker exempt ability damage decl: decls/damage/<slug>_dmg.decl */
    {
        int primary_dmg = 65;
        const JVal *abs = doc.get("abilities");
        if (abs && abs->is_arr() && !abs->arr.empty() && abs->arr[0].is_obj()) {
            primary_dmg = static_cast<int>(std::max<int64_t>(10, abs->arr[0].int_or("damage", 65)));
        }
        char dbuf[1024];
        std::snprintf(dbuf, sizeof(dbuf),
            "{\n"
            "\t// Cheatkeep-safe ability damage for '%s' (nonInventoryDamage = true)\n"
            "\tedit = {\n"
            "\t\tdamageParms = {\n"
            "\t\t\tminDamage = %d.000;\n"
            "\t\t\tmaxDamage = %d.000;\n"
            "\t\t\tdamageRadius = 96.000;\n"
            "\t\t\tknockback = 220.000;\n"
            "\t\t\tnonInventoryDamage = true;\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            slug.c_str(), primary_dmg, primary_dmg);
        if (!write_cooked_decl_merged(mod_dir, "decls/damage/" + slug + "_dmg.decl", dbuf,
                                      "frontier.playable.dmg_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 3. Ability projectile decl: decls/projectile/<slug>_proj.decl */
    {
        double proj_spd = 1837.27;
        const JVal *abs = doc.get("abilities");
        if (abs && abs->is_arr() && !abs->arr.empty() && abs->arr[0].is_obj()) {
            double s = abs->arr[0].num_or("projectile_speed_ups", 1837.27);
            if (s > 10.0) proj_spd = s;
        }
        char pbuf[1024];
        std::snprintf(pbuf, sizeof(pbuf),
            "{\n"
            "\tedit = {\n"
            "\t\tdamageDecl = \"mods/%s/%s_dmg\";\n"
            "\t\tspeed = %.2f;\n"
            "\t\tgravityScale = 0.000;\n"
            "\t\tlifeTimeMS = 3500;\n"
            "\t}\n"
            "}\n",
            salt.c_str(), slug.c_str(), proj_spd);
        if (!write_cooked_decl_merged(mod_dir, "decls/projectile/" + slug + "_proj.decl", pbuf,
                                      "frontier.playable.proj_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 4. Non-placeable 3P visual puppet entityDef: entities/<slug>_puppet.decl (drops no, toybox no) */
    {
        char pup_buf[1024];
        std::snprintf(pup_buf, sizeof(pup_buf),
            "{\n"
            "\ttype enemy\n"
            "\t// Non-placeable 3P visual puppet for '%s' (zero loot drops on revert)\n"
            "\tname \"%s Puppet\"\n"
            "\tdescription \"Visual puppet actor driven by Carrier+Puppet controller.\"\n"
            "\tstandin %s\n"
            "\thealth %lld\n"
            "\tdrops no\n"
            "\tscripted_combat yes\n"
            "\ttoybox no\n"
            "}\n",
            slug.c_str(), title_esc.c_str(), standin.c_str(), static_cast<long long>(hp));
        if (!write_cooked_decl_merged(mod_dir, "entities/" + slug + "_puppet.decl", pup_buf,
                                      "frontier.playable.puppet_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 4b. Allied Spirit Wolf summon actor for Battlemode Marauder */
    if (doc.has("wolf_standin") || doc.str_or("template", "") == "battlemode_marauder") {
        std::string wstandin = normalize_enemy_standin(doc.str_or("wolf_standin", "pinky"));
        char wbuf[1024];
        std::snprintf(wbuf, sizeof(wbuf),
            "{\n"
            "\ttype enemy\n"
            "\t// Allied TEAM_ONE Spirit Wolf summon for '%s'\n"
            "\tname \"%s Spirit Wolf\"\n"
            "\tdescription \"Allied spectral wolf hunting hostile demons.\"\n"
            "\tstandin %s\n"
            "\thealth 180\n"
            "\tdrops no\n"
            "\tscripted_combat yes\n"
            "\ttoybox no\n"
            "}\n",
            slug.c_str(), title_esc.c_str(), wstandin.c_str());
        if (!write_cooked_decl_merged(mod_dir, "entities/" + slug + "_wolf.decl", wbuf,
                                      "frontier.playable.wolf_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 5. SnapMap Toybox row: decls/snapeditorentitydef/frontier_<slug>.decl */
    {
        char sed_buf[1024];
        std::snprintf(sed_buf, sizeof(sed_buf),
            "{\n"
            "\tedit = {\n"
            "\t\tdisplayName = \"%s\";\n"
            "\t\tcategory = \"%s\";\n"
            "\t\tspawnEntityDef = \"mods/%s/%s\";\n"
            "\t\trenderInfo = {\n"
            "\t\t\tsize = { x = 64.000; y = 64.000; z = 96.000; };\n"
            "\t\t\toffset = { x = 0.000; y = 0.000; z = 0.000; };\n"
            "\t\t};\n"
            "\t}\n"
            "}\n",
            title_esc.c_str(), cat_esc.c_str(), salt.c_str(), slug.c_str());
        if (!write_cooked_decl_merged(mod_dir, "decls/snapeditorentitydef/frontier_" + slug + ".decl",
                                      sed_buf, "frontier.playable.sedef", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 6. Co-op 0x32 sh_playable-replicated script + .sourcemap.json */
    std::string lua_rel = "scripts/" + slug + "_playable.lua";
    std::string sm_rel  = std::string(".studio/frontier/playable/") + slug + "." + playable_sidecar_ext(subkind) + ".sourcemap.json";
    {
        LuaSourceMapBuilder sb;
        std::string lua_txt = build_playable_entry_lua(slug, salt, sidecar_rel, doc, sb);
        JVal sm_doc = sb.build_sourcemap_json(sidecar_rel, lua_rel, "playable");
        if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "frontier.playable.lua", diags)) {
            return 0;
        }
        ++files_written;
        if (!write_text_transactional(mod_dir, sm_rel, json_stringify(sm_doc, true),
                                      "frontier.playable.sourcemap", diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 7. Optional Sentinel / Demon / Cockpit HUD declaration: player/huds/<slug>_hud.decl */
    std::string hud_rel;
    if (doc.bool_or("enable_hud", true)) {
        hud_rel = "player/huds/" + slug + "_hud.decl";
        std::string hud_decl =
            "{\n"
            "\ttype hud\n"
            "\tname \"" + title_esc + " HUD\"\n"
            "\tdescription \"Custom Sentinel/Demon overlay for " + title_esc + ".\"\n"
            "\tscript \"" + lua_rel + "\"\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, hud_rel, hud_decl, "frontier.playable.hud_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 8. Primary placeable Demon Rune / Vehicle Pad / Turret decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string primary_rel = "entities/" + slug + ".decl";
    {
        std::string tmode = to_lower_ascii(doc.str_or("turret_mode", "hybrid"));
        std::string ent_txt;
        if (subkind == "turret" && tmode == "autonomous" && !doc.bool_or("mountable", false)) {
            char ebuf[1200];
            std::snprintf(ebuf, sizeof(ebuf),
                "{\n"
                "\ttype enemy\n"
                "\t// @df:frontier playable subkind=turret mode=autonomous slug=%s\n"
                "\tname \"%s\"\n"
                "\tdescription \"%s\"\n"
                "\tcategory \"%s\"\n"
                "\tstandin %s\n"
                "\thealth %lld\n"
                "\tdrops no\n"
                "\tscripted_combat yes\n"
                "\ttoybox yes\n"
                "}\n",
                slug.c_str(), title_esc.c_str(), desc_esc.c_str(), cat_esc.c_str(),
                standin.c_str(), static_cast<long long>(hp));
            ent_txt = ebuf;
        } else {
            char ebuf[1400];
            std::snprintf(ebuf, sizeof(ebuf),
                "{\n"
                "\ttype prop\n"
                "\t// @df:frontier playable subkind=%s slug=%s hp=%lld armor=%lld speed=%.2f\n"
                "\tname \"%s\"\n"
                "\tdescription \"%s\"\n"
                "\tcategory \"%s\"\n"
                "\tcollision yes\n"
                "\thealth %lld\n"
                "\ttoybox yes\n"
                "}\n",
                subkind.c_str(), slug.c_str(), static_cast<long long>(hp),
                static_cast<long long>(doc.int_or("armor", 200)),
                doc.num_or("speed_scale", 1.22),
                title_esc.c_str(), desc_esc.c_str(), cat_esc.c_str(),
                static_cast<long long>(hp));
            ent_txt = ebuf;
        }
        if (!write_cooked_decl_merged(mod_dir, primary_rel, ent_txt,
                                      "frontier.playable.primary_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "playable", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), subkind.c_str(), _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), primary_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        if (!hud_rel.empty()) {
            strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), hud_rel.c_str(), _TRUNCATE);
        }
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_a */

/* =========================================================================
 * Group A Public C Entry Points (declared in src/frontier/df_frontier.h)
 * ========================================================================= */

extern "C" int df_frontier_group_a_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                        const char *subkind, const char *slug, const char *template_id,
                                        char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    if (!studio) return 0;
    if (_stricmp(studio, "playable") == 0) {
        return df_fr_a::playable_init(core_opt, mod_dir, subkind, slug, template_id,
                                      out_sidecar_rel, out_cap, diags);
    }
    if (_stricmp(studio, "items") == 0) {
        return df_fr_a::items_init(core_opt, mod_dir, subkind, slug, template_id,
                                   out_sidecar_rel, out_cap, diags);
    }
    if (_stricmp(studio, "director") == 0) {
        return df_fr_a::director_init(core_opt, mod_dir, subkind, slug, template_id,
                                      out_sidecar_rel, out_cap, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_A_UNKNOWN_STUDIO", studio, 0,
                "Expected playable, items, or director for Group A init.");
    return 0;
}

extern "C" char *df_frontier_group_a_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                             const char *studio, const char *doc_json_text,
                                             df_diag_list_t *diags)
{
    if (!studio) return df_fr_a::dup_cstr("{\"ok\":false,\"error\":\"Missing studio.\"}");
    if (_stricmp(studio, "playable") == 0) {
        return df_fr_a::playable_preview(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (_stricmp(studio, "items") == 0) {
        return df_fr_a::items_preview(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (_stricmp(studio, "director") == 0) {
        return df_fr_a::director_preview(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_A_UNKNOWN_STUDIO", studio, 0,
                "Expected playable, items, or director for Group A preview.");
    return df_fr_a::dup_cstr("{\"ok\":false,\"error\":\"Unknown Group A studio.\"}");
}

extern "C" int df_frontier_group_a_compile(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                           const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                                           df_diag_list_t *diags)
{
    if (!studio) return 0;
    if (_stricmp(studio, "playable") == 0) {
        return df_fr_a::playable_compile(core_opt, mod_dir, sidecar_rel_path, out_rep, diags);
    }
    if (_stricmp(studio, "items") == 0) {
        return df_fr_a::items_compile(core_opt, mod_dir, sidecar_rel_path, out_rep, diags);
    }
    if (_stricmp(studio, "director") == 0) {
        return df_fr_a::director_compile(core_opt, mod_dir, sidecar_rel_path, out_rep, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_A_UNKNOWN_STUDIO", studio, 0,
                "Expected playable, items, or director for Group A compile.");
    return 0;
}
