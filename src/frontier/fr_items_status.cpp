/* fr_items_status.cpp -- Doomforge Phase 8 Frontier Studio 2 ("items"):
 *   - Subkinds & Templates:
 *       1. equipment: flame_shoulder_launcher (zero-holster shoulder launcher),
 *                     cluster_frag_throwable (parabolic bounce cluster grenade)
 *       2. powerup:   onslaught_overdrive_orb (idStatusEffect_BonusDamage 3.0x),
 *                     chrono_haste_orb (idStatusEffect_Haste 1.35x speed / 0.65x fire interval)
 *                     -- supporting all 18 RTTI idStatusEffect C++ classes from R-011 Section 2.2.2
 *       3. perk:      air_control_jumpboots_rune (triple-jump + 1.75x air control),
 *                     vampiric_glory_rune (glory-kill siphon heal + speed burst)
 *       4. loot:      burning_armor_pinata (weighted dynamic HP/armor/ammo pinata fountain)
 *   - Preview:
 *       * 60 Hz 3D 1P toss parabolic bounce trajectory (restitution, fuse markers, AoE blast sphere)
 *       * Complete 18x18 restrictedStatusEffects mutual-exclusion & conflict matrix (flagging unsafe
 *         weapon-strip/hand conflicts like idStatusEffect_Berzerk + idStatusEffect_SpecialWeapon)
 *       * runningOutLeadMs lifetime timeline
 *       * 1,000-trial deterministic seeded Monte Carlo Pinata Loot Fountain simulator (yield tables
 *         at 15% / 50% / 100% HP + 3D loot arc vectors)
 *   - Compile:
 *       * 3-way CST merged decls/throwable/, decls/projectile/, decls/damage/ (nonInventoryDamage = true),
 *         decls/statuseffect/, decls/propstatuseffect/ (with explicit restrictedStatusEffects),
 *         decls/perks/, decls/jumpboots/, decls/lootdrop/, decls/propitem/, Toybox sedef,
 *         placeable orb/pickup entities/<slug>.decl, and co-op safe scripts/<slug>_items.lua + .sourcemap.json.
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#include "fr_group_a_common.h"

namespace df_fr_a {

namespace {

static constexpr double kPi = 3.14159265358979323846;

struct StatusClassInfo {
    const char *name;
    const char *vk_vtable;
    const char *gl_vtable;
    const char *viability;
    const char *tuning_block;
    bool owns_weapon_hands;
    bool invis_family;
    bool global_timescale;
    bool internal_only;
};

/* All 18 RTTI idStatusEffect C++ classes verified in VK & GL build 13954591 (R-011 Section 2.2.2). */
static const StatusClassInfo kStatusClasses[18] = {
    { "idStatusEffect",                    "0x1417d5bf8", "0x141d675b8", "SAFE",         "baseData",            false, false, false, false },
    { "idStatusEffect_Haste",              "0x1417d5cb0", "0x141d67670", "SAFE",         "hasteData",           false, false, false, false },
    { "idStatusEffect_BonusDamage",        "0x1417d6338", "0x141d67cf8", "SAFE",         "bonusDamageData",     false, false, false, false },
    { "idStatusEffect_Regeneration",       "0x1417d6010", "0x141d679d0", "SAFE",         "regenerationData",    false, false, false, false },
    { "idStatusEffect_Invulnerability",    "0x1417d5ed0", "0x141d67890", "SAFE",         "invulnerabilityData", false, false, false, false },
    { "idStatusEffect_InvisibilityCoop",   "0x1417d5de0", "0x141d677a0", "SAFE",         "invisibilityData",    false, true,  false, false },
    { "idStatusEffect_InvisibilityMP",     "0x1417d5d48", "0x141d67708", "SAFE",         "invisibilityMPData",  false, true,  false, false },
    { "idStatusEffect_Invisibility",       "0x1417d5e80", "0x141d67840", "SAFE",         "invisibilityBaseData",false, true,  false, false },
    { "idStatusEffect_Berzerk",            "0x1417d62a0", "0x141d67c60", "CAUTION",      "berzerkData",         true,  false, false, false },
    { "idStatusEffect_Juggernaut",         "0x1417d5f70", "0x141d67930", "SAFE",         "juggernautData",      false, false, false, false },
    { "idStatusEffect_EnvironmentSuit",    "0x1417d6060", "0x141d67a20", "SAFE",         "environmentSuitData", false, false, false, false },
    { "idStatusEffect_MagneticShield",     "0x1417d6100", "0x141d67ac0", "SAFE",         "magneticShieldData",  false, false, false, false },
    { "idStatusEffect_SlowMotion",         "0x1417d60b0", "0x141d67a70", "SOLO_CAUTION", "slowMotionData",      false, false, true,  false },
    { "idStatusEffect_ChargeAttack",       "0x1417d63d0", "0x141d67d90", "SAFE",         "chargeAttackData",    false, false, false, false },
    { "idStatusEffect_GroundPound",        "0x1417d6468", "0x141d67e28", "SAFE",         "groundPoundData",     false, false, false, false },
    { "idStatusEffect_SpecialWeapon",      "0x1417d6200", "0x141d67bc0", "CAUTION",      "specialWeaponData",   true,  false, false, false },
    { "idStatusEffect_CarryingObject",     "0x1417d6150", "0x141d67b10", "CAUTION",      "carryingObjectData",  true,  false, false, false },
    { "idStatusEffect_GameChallengeEvent", "0x1417d6508", "0x141d67ec8", "INTERNAL",     "challengeEventData",  false, false, false, true  }
};

static int find_status_class_index(const std::string &raw)
{
    if (raw.empty()) return -1;
    if (_stricmp(raw.c_str(), "idStatusEffect_Berserk") == 0 || _stricmp(raw.c_str(), "Berserk") == 0 ||
        _stricmp(raw.c_str(), "Berzerk") == 0) {
        return 8;
    }
    for (int i = 0; i < 18; ++i) {
        if (_stricmp(raw.c_str(), kStatusClasses[i].name) == 0) return i;
        const char *short_n = std::strchr(kStatusClasses[i].name, '_');
        if (short_n && _stricmp(raw.c_str(), short_n + 1) == 0) return i;
    }
    return -1;
}

static const char *classify_status_pair(int a, int b)
{
    if (a < 0 || a >= 18 || b < 0 || b >= 18) return "unknown";
    if (a == b) return "self_refresh";
    const StatusClassInfo &ca = kStatusClasses[a];
    const StatusClassInfo &cb = kStatusClasses[b];
    if (ca.owns_weapon_hands && cb.owns_weapon_hands) {
        return "weapon_hand_conflict";
    }
    if (ca.invis_family && cb.invis_family) {
        return "invisibility_family_overlap";
    }
    if ((ca.global_timescale && (b == 1 || b == 8 || cb.owns_weapon_hands)) ||
        (cb.global_timescale && (a == 1 || a == 8 || ca.owns_weapon_hands))) {
        return "coop_timescale_caution";
    }
    if ((ca.internal_only && cb.owns_weapon_hands) || (cb.internal_only && ca.owns_weapon_hands)) {
        return "internal_challenge_caution";
    }
    return "compatible";
}

static std::string normalize_items_subkind(const std::string &sub_in, const std::string &tpl_in)
{
    std::string sub = to_lower_ascii(sub_in);
    std::string tpl = to_lower_ascii(tpl_in);
    if (sub == "equipment" || sub == "throwable" || tpl.find("launcher") != std::string::npos ||
        tpl.find("throwable") != std::string::npos || tpl.find("frag") != std::string::npos) {
        return "equipment";
    }
    if (sub == "perk" || sub == "rune" || sub == "jumpboots" ||
        tpl.find("rune") != std::string::npos || tpl.find("jumpboots") != std::string::npos) {
        return "perk";
    }
    if (sub == "loot" || sub == "pinata" || sub == "lootdrop" ||
        tpl.find("pinata") != std::string::npos || tpl.find("loot") != std::string::npos) {
        return "loot";
    }
    return "powerup";
}

static JVal make_loot_entry(const char *category, const char *label, double base_weight,
                            int yield_min, int yield_max, double low_hp_boost)
{
    JVal e = JVal::make_obj();
    e.set("category", JVal::make_cstr(category));
    e.set("label", JVal::make_cstr(label));
    e.set("weight", JVal::make_num(base_weight));
    e.set("yield_min", JVal::make_int(yield_min));
    e.set("yield_max", JVal::make_int(yield_max));
    e.set("low_hp_boost", JVal::make_num(low_hp_boost));
    return e;
}

static bool build_items_template_doc(const std::string &slug,
                                     const std::string &subkind_raw,
                                     const std::string &tpl_raw,
                                     JVal &out_doc)
{
    std::string tpl = to_lower_ascii(tpl_raw);
    std::string subkind = normalize_items_subkind(subkind_raw, tpl);
    if (tpl.empty()) {
        if (subkind == "equipment") tpl = "flame_shoulder_launcher";
        else if (subkind == "perk") tpl = "air_control_jumpboots_rune";
        else if (subkind == "loot") tpl = "burning_armor_pinata";
        else tpl = "onslaught_overdrive_orb";
    }

    JVal d = JVal::make_obj();
    d.set("schema", JVal::make_cstr("doomforge.frontier.items/1"));
    d.set("studio", JVal::make_cstr("items"));
    d.set("name", JVal::make_str(slug));
    d.set("template", JVal::make_str(tpl));

    /* Shared defaults so cross-panel previews always evaluate deterministic curves */
    d.set("cppClass", JVal::make_cstr("idStatusEffect_BonusDamage"));
    d.set("durationMs", JVal::make_int(15000));
    d.set("runningOutLeadMs", JVal::make_int(3500));
    d.set("throwSpeed", JVal::make_num(1020.0));
    d.set("upwardBias", JVal::make_num(145.0));
    d.set("gravityScale", JVal::make_num(1.0));
    d.set("restitution", JVal::make_num(0.42));
    d.set("maxBounces", JVal::make_int(2));
    d.set("fuseMs", JVal::make_int(2200));
    d.set("aoeRadius", JVal::make_num(240.0));
    d.set("damage", JVal::make_int(120));
    d.set("nonInventoryDamage", JVal::make_bool(true));
    d.set("dropCountMin", JVal::make_int(4));
    d.set("dropCountMax", JVal::make_int(9));
    d.set("ejectionConeDeg", JVal::make_num(38.0));
    d.set("ejectionSpeedMin", JVal::make_num(260.0));
    d.set("ejectionSpeedMax", JVal::make_num(480.0));
    d.set("monteCarloSeed", JVal::make_int(1337));

    JVal default_loot = JVal::make_arr();
    default_loot.push(make_loot_entry("armor", "Argent Armor Shard", 45.0, 10, 20, 1.0));
    default_loot.push(make_loot_entry("health", "Vitality Siphon Vial", 35.0, 15, 25, 3.2));
    default_loot.push(make_loot_entry("ammo", "Universal Combat Cells", 20.0, 8, 16, 1.1));
    d.set("lootEntries", std::move(default_loot));

    if (tpl == "flame_shoulder_launcher") {
        d.set("subkind", JVal::make_cstr("equipment"));
        d.set("slot", JVal::make_cstr("shoulder"));
        d.set("title", JVal::make_cstr("Shoulder Flame Belch Launcher"));
        d.set("description", JVal::make_cstr("Shoulder-mounted incendiary stream that ignites demons without holstering the active weapon, showering armor shards."));
        d.set("category", JVal::make_cstr("Equipment & Throwables"));
        d.set("throwSpeed", JVal::make_num(920.0));
        d.set("upwardBias", JVal::make_num(55.0));
        d.set("gravityScale", JVal::make_num(0.25));
        d.set("restitution", JVal::make_num(0.10));
        d.set("maxBounces", JVal::make_int(0));
        d.set("fuseMs", JVal::make_int(600));
        d.set("aoeRadius", JVal::make_num(210.0));
        d.set("damage", JVal::make_int(65));
        d.set("cooldownMs", JVal::make_int(11000));
        d.set("charges", JVal::make_int(1));
        d.set("ignitesPinataArmor", JVal::make_bool(true));
    } else if (tpl == "cluster_frag_throwable" || subkind == "equipment") {
        d.set("subkind", JVal::make_cstr("equipment"));
        d.set("slot", JVal::make_cstr("throwable"));
        d.set("title", JVal::make_cstr("Cluster Frag Grenade"));
        d.set("description", JVal::make_cstr("Parabolic bounce fragmentation grenade splitting into 5 sub-munitions on fuse detonation."));
        d.set("category", JVal::make_cstr("Equipment & Throwables"));
        d.set("throwSpeed", JVal::make_num(1080.0));
        d.set("upwardBias", JVal::make_num(165.0));
        d.set("gravityScale", JVal::make_num(1.0));
        d.set("restitution", JVal::make_num(0.42));
        d.set("maxBounces", JVal::make_int(2));
        d.set("fuseMs", JVal::make_int(2200));
        d.set("aoeRadius", JVal::make_num(260.0));
        d.set("submunitions", JVal::make_int(5));
        d.set("damage", JVal::make_int(165));
        d.set("cooldownMs", JVal::make_int(9500));
        d.set("charges", JVal::make_int(2));
    } else if (tpl == "chrono_haste_orb") {
        d.set("subkind", JVal::make_cstr("powerup"));
        d.set("title", JVal::make_cstr("Chrono Haste Overclock Orb"));
        d.set("description", JVal::make_cstr("Grants 1.35x movement speed, 0.65x weapon fire interval, and instant reload cadence for 18 seconds."));
        d.set("category", JVal::make_cstr("Powerups & Orbs"));
        d.set("cppClass", JVal::make_cstr("idStatusEffect_Haste"));
        d.set("durationMs", JVal::make_int(18000));
        d.set("runningOutLeadMs", JVal::make_int(3500));
        d.set("movementSpeedScale", JVal::make_num(1.35));
        d.set("weaponFireIntervalScale", JVal::make_num(0.65));
        d.set("reloadSpeedScale", JVal::make_num(1.40));
        JVal rest = JVal::make_arr();
        rest.push(JVal::make_cstr("idStatusEffect_Haste"));
        rest.push(JVal::make_cstr("idStatusEffect_SlowMotion"));
        d.set("restrictedClasses", std::move(rest));
    } else if (tpl == "air_control_jumpboots_rune") {
        d.set("subkind", JVal::make_cstr("perk"));
        d.set("slotCategory", JVal::make_cstr("jumpboots"));
        d.set("title", JVal::make_cstr("In-Flight Mobility Thruster Rune"));
        d.set("description", JVal::make_cstr("Upgrades Praetor jump-boots with 1.75x air-control strafe authority, triple-jump thrust, and zero fall shock."));
        d.set("category", JVal::make_cstr("Runes & Perks"));
        d.set("doubleJumpZ", JVal::make_num(195.0));
        d.set("airControlScale", JVal::make_num(1.75));
        d.set("maxJumps", JVal::make_int(3));
        d.set("thrustDelayMs", JVal::make_int(110));
        d.set("fallDamageScale", JVal::make_num(0.0));
    } else if (tpl == "vampiric_glory_rune" || subkind == "perk") {
        d.set("subkind", JVal::make_cstr("perk"));
        d.set("slotCategory", JVal::make_cstr("rune"));
        d.set("title", JVal::make_cstr("Savagery & Blood Fueled Rune"));
        d.set("description", JVal::make_cstr("Siphons vitality on close-range strikes and triggers a 3.5s speed surge + armor burst on glory kills."));
        d.set("category", JVal::make_cstr("Runes & Perks"));
        d.set("siphonHealPerHit", JVal::make_int(12));
        d.set("gloryKillBonusArmor", JVal::make_int(25));
        d.set("gloryKillSpeedScale", JVal::make_num(1.30));
        d.set("gloryKillSpeedMs", JVal::make_int(3500));
    } else if (tpl == "burning_armor_pinata" || subkind == "loot") {
        d.set("subkind", JVal::make_cstr("loot"));
        d.set("title", JVal::make_cstr("Flame Belch Armor Pinata Fountain"));
        d.set("description", JVal::make_cstr("Ejects dynamic weighted showers of armor shards, low-HP boosted health vials, and combat ammo from ignited or staggered foes."));
        d.set("category", JVal::make_cstr("Loot & Pinata"));
        d.set("trigger", JVal::make_cstr("burning_or_glory_kill"));
        d.set("dropCountMin", JVal::make_int(5));
        d.set("dropCountMax", JVal::make_int(9));
        d.set("ejectionConeDeg", JVal::make_num(38.0));
        d.set("ejectionSpeedMin", JVal::make_num(280.0));
        d.set("ejectionSpeedMax", JVal::make_num(490.0));
    } else {
        /* Default powerup: onslaught_overdrive_orb */
        d.set("subkind", JVal::make_cstr("powerup"));
        d.set("template", JVal::make_cstr("onslaught_overdrive_orb"));
        d.set("title", JVal::make_cstr("Onslaught Quad-Overdrive Orb"));
        d.set("description", JVal::make_cstr("Multiplies outgoing weapon and melee lethality by 3.0x with warning pulse audio lead before expiry."));
        d.set("category", JVal::make_cstr("Powerups & Orbs"));
        d.set("cppClass", JVal::make_cstr("idStatusEffect_BonusDamage"));
        d.set("durationMs", JVal::make_int(15000));
        d.set("runningOutLeadMs", JVal::make_int(3500));
        d.set("outgoingDamageScale", JVal::make_num(3.0));
        d.set("incomingDamageScale", JVal::make_num(0.85));
        JVal rest = JVal::make_arr();
        rest.push(JVal::make_cstr("idStatusEffect_BonusDamage"));
        rest.push(JVal::make_cstr("idStatusEffect_Berzerk"));
        d.set("restrictedClasses", std::move(rest));
    }

    out_doc = std::move(d);
    return true;
}

static void hydrate_items_doc(JVal &doc)
{
    std::string slug = sanitize_slug(doc.str_or("name", doc.str_or("slug", "onslaught_overdrive_orb")), "onslaught_overdrive_orb");
    std::string sub = doc.str_or("subkind", "");
    std::string tpl = doc.str_or("template", doc.str_or("template_id", ""));
    if (!doc.has("lootEntries") || !doc.has("durationMs")) {
        JVal seeded;
        build_items_template_doc(slug, sub, tpl, seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }
    doc.set("name", JVal::make_str(slug));
    doc.set("subkind", JVal::make_str(normalize_items_subkind(doc.str_or("subkind", sub.c_str()), doc.str_or("template", tpl.c_str()))));

    std::string cls_in = doc.str_or("cppClass", doc.str_or("effectClass", "idStatusEffect_BonusDamage"));
    int idx = find_status_class_index(cls_in);
    if (idx >= 0) {
        doc.set("cppClass", JVal::make_cstr(kStatusClasses[idx].name));
    }
}

/* Deterministic SplitMix64 / XorShift64* PRNG for 1,000-trial Monte Carlo Pinata simulator */
struct DetRng {
    uint64_t state;
    explicit DetRng(uint64_t seed) : state(seed ? seed : 0x9E3779B97F4A7C15ULL) {}

    uint64_t next_u64()
    {
        uint64_t x = state;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        state = x;
        return x * 0x2545F4914F6CDD1DULL;
    }

    double next_unit()
    {
        return static_cast<double>(next_u64() >> 11) * (1.0 / 9007199254740992.0);
    }

    int next_range(int lo, int hi)
    {
        if (hi <= lo) return lo;
        uint64_t span = static_cast<uint64_t>(hi - lo + 1);
        return lo + static_cast<int>(next_u64() % span);
    }
};

static JVal evaluate_items_preview(const JVal &in_doc, df_diag_list_t *diags)
{
    const double t0 = now_ms();
    JVal doc = in_doc;
    hydrate_items_doc(doc);

    const std::string slug = doc.str_or("name", "onslaught_overdrive_orb");
    const std::string subkind = doc.str_or("subkind", "powerup");

    /* 1. 60 Hz 3D 1P Toss Parabolic Bounce Trajectory */
    const double throw_spd = std::clamp(doc.num_or("throwSpeed", 1020.0), 80.0, 4800.0);
    const double up_bias   = std::clamp(doc.num_or("upwardBias", 145.0), -400.0, 1200.0);
    const double grav_sc   = std::clamp(doc.num_or("gravityScale", 1.0), 0.0, 4.0);
    const double restit    = std::clamp(doc.num_or("restitution", 0.42), 0.0, 0.98);
    const int max_bounces  = static_cast<int>(std::clamp<int64_t>(doc.int_or("maxBounces", 2), 0, 10));
    const int fuse_ms      = static_cast<int>(std::clamp<int64_t>(doc.int_or("fuseMs", 2200), 100, 10000));
    const double aoe_rad   = std::clamp(doc.num_or("aoeRadius", 240.0), 16.0, 1200.0);

    const double dt = 1.0 / 60.0;
    const double grav = 800.0 * grav_sc;
    double px = 18.0, py = -10.0, pz = 62.0; /* 1P righthandattach release */
    double vx = throw_spd, vy = 0.0, vz = up_bias;
    int bounces_done = 0;
    bool stopped = false;

    const int total_steps = std::min(600, std::max(6, static_cast<int>(std::ceil((fuse_ms / 1000.0) * 60.0))));
    int next_marker_ms = 500;

    JVal samples = JVal::make_arr();
    JVal bounces = JVal::make_arr();
    JVal markers = JVal::make_arr();

    {
        JVal s0 = JVal::make_obj();
        s0.set("step", JVal::make_int(0));
        s0.set("t_ms", JVal::make_num(0.0));
        s0.set("pos_xyz", make_vec3(px, py, pz));
        samples.push(std::move(s0));
    }

    for (int step = 1; step <= total_steps; ++step) {
        double t_ms = step * dt * 1000.0;
        if (!stopped) {
            vz -= grav * dt;
            px += vx * dt;
            py += vy * dt;
            pz += vz * dt;
            if (pz <= 0.0) {
                double impact_spd = std::sqrt(vx * vx + vy * vy + vz * vz);
                pz = 0.0;
                if (bounces_done < max_bounces && restit > 0.02 && std::fabs(vz) > 20.0) {
                    ++bounces_done;
                    vz = -vz * restit;
                    double planar_damp = 0.72 + 0.22 * restit;
                    vx *= planar_damp;
                    vy *= planar_damp;

                    JVal b = JVal::make_obj();
                    b.set("bounce_index", JVal::make_int(bounces_done));
                    b.set("t_ms", JVal::make_num(t_ms));
                    b.set("pos_xyz", make_vec3(px, py, pz));
                    b.set("impact_speed_ups", JVal::make_num(impact_spd));
                    bounces.push(std::move(b));
                } else {
                    vz = 0.0;
                    vx = 0.0;
                    vy = 0.0;
                    stopped = true;
                }
            }
        }

        if ((step % 2) == 0 || step == total_steps) {
            JVal s = JVal::make_obj();
            s.set("step", JVal::make_int(step));
            s.set("t_ms", JVal::make_num(t_ms));
            s.set("pos_xyz", make_vec3(px, py, pz));
            samples.push(std::move(s));
        }

        while (next_marker_ms < fuse_ms && t_ms >= static_cast<double>(next_marker_ms)) {
            JVal m = JVal::make_obj();
            m.set("kind", JVal::make_cstr("fuse_tick"));
            m.set("t_ms", JVal::make_int(next_marker_ms));
            m.set("pos_xyz", make_vec3(px, py, pz));
            markers.push(std::move(m));
            next_marker_ms += 500;
        }
    }

    {
        JVal det = JVal::make_obj();
        det.set("kind", JVal::make_cstr("detonation"));
        det.set("t_ms", JVal::make_int(fuse_ms));
        det.set("pos_xyz", make_vec3(px, py, pz));
        markers.push(std::move(det));
    }

    JVal blast = JVal::make_obj();
    blast.set("center_xyz", make_vec3(px, py, pz));
    blast.set("radius_u", JVal::make_num(aoe_rad));

    JVal traj = JVal::make_obj();
    traj.set("sample_rate_hz", JVal::make_int(60));
    traj.set("release_origin_xyz", make_vec3(18.0, -10.0, 62.0));
    traj.set("restitution", JVal::make_num(restit));
    traj.set("max_bounces", JVal::make_int(max_bounces));
    traj.set("fuse_ms", JVal::make_int(fuse_ms));
    traj.set("samples", std::move(samples));
    traj.set("bounces", std::move(bounces));
    traj.set("fuse_markers", std::move(markers));
    traj.set("aoe_blast_sphere", std::move(blast));

    /* 2. Complete 18x18 restrictedStatusEffects Mutual-Exclusion & Conflict Matrix */
    std::string sel_raw = doc.str_or("cppClass", "idStatusEffect_BonusDamage");
    int sel_idx = find_status_class_index(sel_raw);
    bool sel_valid = (sel_idx >= 0);
    if (!sel_valid) {
        df_diag_add(diags, 0, DF_SEV_WARNING, "DF_ITEMS_UNKNOWN_STATUS_CLASS", sel_raw.c_str(), 0,
                    "Unknown idStatusEffect C++ class; falling back to idStatusEffect_BonusDamage.");
        sel_idx = 2;
    }

    JVal cls_list = JVal::make_arr();
    JVal mat_rows = JVal::make_arr();
    for (int i = 0; i < 18; ++i) {
        JVal ci = JVal::make_obj();
        ci.set("index", JVal::make_int(i));
        ci.set("name", JVal::make_cstr(kStatusClasses[i].name));
        ci.set("vk_vtable", JVal::make_cstr(kStatusClasses[i].vk_vtable));
        ci.set("gl_vtable", JVal::make_cstr(kStatusClasses[i].gl_vtable));
        ci.set("viability", JVal::make_cstr(kStatusClasses[i].viability));
        ci.set("tuning_block", JVal::make_cstr(kStatusClasses[i].tuning_block));
        ci.set("owns_weapon_hands", JVal::make_bool(kStatusClasses[i].owns_weapon_hands));
        ci.set("global_timescale", JVal::make_bool(kStatusClasses[i].global_timescale));
        cls_list.push(std::move(ci));

        JVal row = JVal::make_arr();
        for (int j = 0; j < 18; ++j) {
            row.push(JVal::make_cstr(classify_status_pair(i, j)));
        }
        mat_rows.push(std::move(row));
    }

    bool restricted_mask[18] = {};
    if (const JVal *rc = doc.get("restrictedClasses"); rc && rc->is_arr()) {
        for (const auto &it : rc->arr) {
            if (it.is_str()) {
                int r_idx = find_status_class_index(it.str);
                if (r_idx >= 0) restricted_mask[r_idx] = true;
            }
        }
    }

    JVal rec_rest = JVal::make_arr();
    JVal unsafe_conflicts = JVal::make_arr();
    rec_rest.push(JVal::make_cstr(kStatusClasses[sel_idx].name));

    for (int j = 0; j < 18; ++j) {
        if (j == sel_idx) continue;
        const char *rel = classify_status_pair(sel_idx, j);
        if (std::strcmp(rel, "compatible") != 0) {
            rec_rest.push(JVal::make_cstr(kStatusClasses[j].name));
            if (std::strcmp(rel, "weapon_hand_conflict") == 0 && !restricted_mask[j]) {
                JVal cf = JVal::make_obj();
                cf.set("class_a", JVal::make_cstr(kStatusClasses[sel_idx].name));
                cf.set("class_b", JVal::make_cstr(kStatusClasses[j].name));
                cf.set("severity", JVal::make_cstr("error"));
                cf.set("reason", JVal::make_cstr("Unsafe weapon-strip/hand ownership conflict without restrictedStatusEffects guard."));
                unsafe_conflicts.push(std::move(cf));
            }
        }
    }

    /* Also check explicit concurrent_classes test combinations (e.g. Berzerk + SpecialWeapon) */
    if (const JVal *conc = doc.get("concurrentClasses"); conc && conc->is_arr()) {
        std::vector<int> cidxs;
        cidxs.push_back(sel_idx);
        for (const auto &it : conc->arr) {
            if (it.is_str()) {
                int ci = find_status_class_index(it.str);
                if (ci >= 0) cidxs.push_back(ci);
            }
        }
        for (size_t a = 0; a < cidxs.size(); ++a) {
            for (size_t b = a + 1; b < cidxs.size(); ++b) {
                const char *rel = classify_status_pair(cidxs[a], cidxs[b]);
                if (std::strcmp(rel, "weapon_hand_conflict") == 0 ||
                    std::strcmp(rel, "coop_timescale_caution") == 0) {
                    JVal cf = JVal::make_obj();
                    cf.set("class_a", JVal::make_cstr(kStatusClasses[cidxs[a]].name));
                    cf.set("class_b", JVal::make_cstr(kStatusClasses[cidxs[b]].name));
                    cf.set("relation", JVal::make_cstr(rel));
                    cf.set("severity", JVal::make_cstr(std::strcmp(rel, "weapon_hand_conflict") == 0 ? "error" : "warning"));
                    unsafe_conflicts.push(std::move(cf));
                }
            }
        }
    }

    JVal smat = JVal::make_obj();
    smat.set("class_count", JVal::make_int(18));
    smat.set("selected_class", JVal::make_cstr(kStatusClasses[sel_idx].name));
    smat.set("selected_class_index", JVal::make_int(sel_idx));
    smat.set("selected_class_valid", JVal::make_bool(sel_valid));
    smat.set("selected_viability", JVal::make_cstr(kStatusClasses[sel_idx].viability));
    smat.set("classes", std::move(cls_list));
    smat.set("matrix_18x18", std::move(mat_rows));
    smat.set("recommended_restricted_classes", std::move(rec_rest));
    smat.set("unsafe_conflicts", std::move(unsafe_conflicts));

    /* 3. runningOutLeadMs Lifetime Timeline */
    int64_t dur_ms  = std::max<int64_t>(250, doc.int_or("durationMs", 15000));
    int64_t lead_ms = std::max<int64_t>(0, doc.int_or("runningOutLeadMs", 3500));
    bool lead_valid = (lead_ms > 0 && lead_ms < dur_ms);
    if (!lead_valid && lead_ms >= dur_ms) {
        df_diag_add(diags, 0, DF_SEV_WARNING, "DF_ITEMS_LEAD_EXCEEDS_DURATION", slug.c_str(), 0,
                    "runningOutLeadMs >= durationMs; clamping warning lead inside effect lifetime.");
    }
    int64_t eff_lead = std::min<int64_t>(lead_ms, std::max<int64_t>(0, dur_ms - 100));
    int64_t warn_start = dur_ms - eff_lead;

    JVal timeline = JVal::make_obj();
    timeline.set("duration_ms", JVal::make_int(dur_ms));
    timeline.set("running_out_lead_ms", JVal::make_int(lead_ms));
    timeline.set("effective_lead_ms", JVal::make_int(eff_lead));
    timeline.set("warning_start_ms", JVal::make_int(warn_start));
    timeline.set("lead_valid", JVal::make_bool(lead_valid));
    JVal miles = JVal::make_arr();
    {
        auto push_m = [&](const char *phase, int64_t t) {
            JVal m = JVal::make_obj();
            m.set("phase", JVal::make_cstr(phase));
            m.set("t_ms", JVal::make_int(t));
            miles.push(std::move(m));
        };
        push_m("activate", 0);
        push_m("running_out_warning", warn_start);
        push_m("final_pulse", std::max<int64_t>(warn_start, dur_ms - 1000));
        push_m("expire", dur_ms);
    }
    timeline.set("milestones", std::move(miles));

    /* 4. 1,000-Trial Deterministic Seeded Monte Carlo Pinata Loot Fountain Simulator */
    const int drop_min = static_cast<int>(std::clamp<int64_t>(doc.int_or("dropCountMin", 4), 1, 32));
    const int drop_max = static_cast<int>(std::clamp<int64_t>(doc.int_or("dropCountMax", 9), drop_min, 40));
    const double cone_deg = std::clamp(doc.num_or("ejectionConeDeg", 38.0), 5.0, 85.0);
    const double ej_min = std::clamp(doc.num_or("ejectionSpeedMin", 260.0), 40.0, 1500.0);
    const double ej_max = std::clamp(doc.num_or("ejectionSpeedMax", 480.0), ej_min, 1800.0);
    const uint64_t base_seed = static_cast<uint64_t>(std::max<int64_t>(1, doc.int_or("monteCarloSeed", 1337)));

    struct EntrySpec {
        std::string cat;
        double weight;
        int ymin;
        int ymax;
        double low_hp_boost;
    };
    std::vector<EntrySpec> entries;
    if (const JVal *le = doc.get("lootEntries"); le && le->is_arr() && !le->arr.empty()) {
        for (const auto &it : le->arr) {
            if (!it.is_obj()) continue;
            EntrySpec es;
            es.cat = to_lower_ascii(it.str_or("category", "armor"));
            es.weight = std::max(0.01, it.num_or("weight", 25.0));
            es.ymin = static_cast<int>(std::max<int64_t>(1, it.int_or("yield_min", 10)));
            es.ymax = static_cast<int>(std::max<int64_t>(es.ymin, it.int_or("yield_max", 20)));
            es.low_hp_boost = std::max(1.0, it.num_or("low_hp_boost", es.cat == "health" ? 3.0 : 1.0));
            entries.push_back(std::move(es));
        }
    }
    if (entries.empty()) {
        entries.push_back({ "armor", 45.0, 10, 20, 1.0 });
        entries.push_back({ "health", 35.0, 15, 25, 3.2 });
        entries.push_back({ "ammo", 20.0, 8, 16, 1.1 });
    }

    static const int kHpBrackets[3] = { 15, 50, 100 };
    static const char *const kBracketKeys[3] = { "hp_15_pct", "hp_50_pct", "hp_100_pct" };
    JVal yield_tables = JVal::make_obj();

    for (int bi = 0; bi < 3; ++bi) {
        const double hp_frac = kHpBrackets[bi] / 100.0;
        const double deficit = 1.0 - hp_frac; /* 0.85 at 15% HP, 0.50 at 50% HP, 0.0 at 100% HP */

        std::vector<double> eff_w(entries.size(), 0.0);
        double w_sum = 0.0;
        for (size_t k = 0; k < entries.size(); ++k) {
            double boost = 1.0 + (entries[k].low_hp_boost - 1.0) * deficit;
            eff_w[k] = entries[k].weight * boost;
            w_sum += eff_w[k];
        }

        DetRng rng(base_seed ^ (static_cast<uint64_t>(kHpBrackets[bi]) * 0x9E3779B185EBCA87ULL));
        const int kTrials = 1000;
        int64_t sum_drops = 0, sum_hp = 0, sum_armor = 0, sum_ammo = 0;
        int64_t min_tot = 999999999LL, max_tot = 0;

        for (int tr = 0; tr < kTrials; ++tr) {
            int nd = rng.next_range(drop_min, drop_max);
            sum_drops += nd;
            int64_t trial_tot = 0;
            for (int d_i = 0; d_i < nd; ++d_i) {
                double pick = rng.next_unit() * w_sum;
                size_t chosen = 0;
                double acc = 0.0;
                for (size_t k = 0; k < entries.size(); ++k) {
                    acc += eff_w[k];
                    if (pick <= acc) { chosen = k; break; }
                }
                int val = rng.next_range(entries[chosen].ymin, entries[chosen].ymax);
                trial_tot += val;
                if (entries[chosen].cat == "health") sum_hp += val;
                else if (entries[chosen].cat == "ammo") sum_ammo += val;
                else sum_armor += val;
            }
            min_tot = std::min(min_tot, trial_tot);
            max_tot = std::max(max_tot, trial_tot);
        }

        JVal row = JVal::make_obj();
        row.set("player_hp_pct", JVal::make_int(kHpBrackets[bi]));
        row.set("trials", JVal::make_int(kTrials));
        row.set("mean_drop_count", JVal::make_num(static_cast<double>(sum_drops) / kTrials));
        row.set("mean_health_yield", JVal::make_num(static_cast<double>(sum_hp) / kTrials));
        row.set("mean_armor_yield", JVal::make_num(static_cast<double>(sum_armor) / kTrials));
        row.set("mean_ammo_yield", JVal::make_num(static_cast<double>(sum_ammo) / kTrials));
        row.set("min_total_yield", JVal::make_int(min_tot));
        row.set("max_total_yield", JVal::make_int(max_tot));
        yield_tables.set(kBracketKeys[bi], std::move(row));
    }

    /* 8 deterministic 3D loot fountain ejection arc vectors */
    JVal arcs = JVal::make_arr();
    DetRng arc_rng(base_seed ^ 0xA5A5F0F0ULL);
    for (int a = 0; a < 8; ++a) {
        double az = (2.0 * kPi * a) / 8.0 + (arc_rng.next_unit() - 0.5) * 0.25;
        double tilt = (0.35 + 0.65 * arc_rng.next_unit()) * (cone_deg * kPi / 180.0);
        double spd = ej_min + (ej_max - ej_min) * arc_rng.next_unit();
        double v_xy = spd * std::sin(tilt);
        double avx = v_xy * std::cos(az);
        double avy = v_xy * std::sin(az);
        double avz = spd * std::cos(tilt);

        JVal pts = JVal::make_arr();
        for (int s = 0; s <= 12; ++s) {
            double ts = s * 0.06;
            double ax = avx * ts;
            double ay = avy * ts;
            double az_z = std::max(0.0, 48.0 + avz * ts - 0.5 * 800.0 * ts * ts);
            pts.push(make_vec3(ax, ay, az_z));
        }
        JVal arc = JVal::make_obj();
        arc.set("arc_index", JVal::make_int(a));
        arc.set("initial_vel_xyz", make_vec3(avx, avy, avz));
        arc.set("points_xyz", std::move(pts));
        arcs.push(std::move(arc));
    }

    const double drop_range[2] = { static_cast<double>(drop_min), static_cast<double>(drop_max) };
    JVal pinata = JVal::make_obj();
    pinata.set("trials_per_bracket", JVal::make_int(1000));
    pinata.set("seed", JVal::make_int(static_cast<int64_t>(base_seed)));
    pinata.set("drop_count_range", make_double_arr(drop_range, 2));
    pinata.set("ejection_cone_deg", JVal::make_num(cone_deg));
    pinata.set("yield_tables", std::move(yield_tables));
    pinata.set("loot_arcs_3d", std::move(arcs));

    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("items"));
    out.set("subkind", JVal::make_str(subkind));
    out.set("slug", JVal::make_str(slug));
    out.set("template", JVal::make_str(doc.str_or("template", "onslaught_overdrive_orb")));
    out.set("toss_trajectory_60hz", std::move(traj));
    out.set("status_effect_matrix", std::move(smat));
    out.set("lifetime_timeline", std::move(timeline));
    out.set("pinata_monte_carlo", std::move(pinata));
    out.set("elapsed_ms", JVal::make_num(now_ms() - t0));
    return out;
}

static std::string build_status_effect_decl_text(const std::string &slug,
                                                 int cls_idx,
                                                 const JVal &doc)
{
    const StatusClassInfo &ci = kStatusClasses[cls_idx];
    const int64_t dur_ms = std::max<int64_t>(250, doc.int_or("durationMs", 15000));
    const int64_t lead_ms = std::clamp<int64_t>(doc.int_or("runningOutLeadMs", 3500), 0, std::max<int64_t>(0, dur_ms - 50));

    std::string body;
    char hdr[512];
    std::snprintf(hdr, sizeof(hdr),
        "{\n"
        "\t// Verified idStatusEffect C++ class '%s' (VK %s / GL %s)\n"
        "\tedit = {\n"
        "\t\teffectClass = \"%s\";\n"
        "\t\tlifeTimeMS = %lld;\n"
        "\t\trunningOutLeadMS = %lld;\n",
        ci.name, ci.vk_vtable, ci.gl_vtable, ci.name,
        static_cast<long long>(dur_ms), static_cast<long long>(lead_ms));
    body += hdr;

    char tune[512];
    if (cls_idx == 1) { /* Haste */
        std::snprintf(tune, sizeof(tune),
            "\t\thasteData = {\n"
            "\t\t\tmovementSpeedScale = %.3f;\n"
            "\t\t\tweaponFireIntervalScale = %.3f;\n"
            "\t\t\treloadSpeedScale = %.3f;\n"
            "\t\t};\n",
            doc.num_or("movementSpeedScale", 1.35),
            doc.num_or("weaponFireIntervalScale", 0.65),
            doc.num_or("reloadSpeedScale", 1.40));
    } else if (cls_idx == 2) { /* BonusDamage */
        std::snprintf(tune, sizeof(tune),
            "\t\tbonusDamageData = {\n"
            "\t\t\toutgoingDamageScale = %.3f;\n"
            "\t\t\tincomingDamageScale = %.3f;\n"
            "\t\t};\n",
            doc.num_or("outgoingDamageScale", 3.00),
            doc.num_or("incomingDamageScale", 0.85));
    } else if (cls_idx == 3) { /* Regeneration */
        std::snprintf(tune, sizeof(tune),
            "\t\tregenerationData = {\n"
            "\t\t\thealthPerSecond = %.3f;\n"
            "\t\t\tarmorPerSecond = %.3f;\n"
            "\t\t};\n",
            doc.num_or("healthPerSecond", 25.0),
            doc.num_or("armorPerSecond", 15.0));
    } else {
        std::snprintf(tune, sizeof(tune),
            "\t\t%s = {\n"
            "\t\t\tmagnitudeScale = %.3f;\n"
            "\t\t};\n",
            ci.tuning_block,
            doc.num_or("outgoingDamageScale", doc.num_or("movementSpeedScale", 1.25)));
    }
    body += tune;
    body += "\t}\n}\n";
    (void)slug;
    return body;
}

static std::string build_items_lua(const std::string &slug,
                                   const std::string &salt,
                                   const std::string &sidecar_rel,
                                   const JVal &doc,
                                   int sel_cls_idx,
                                   LuaSourceMapBuilder &sb)
{
    const std::string subkind = doc.str_or("subkind", "powerup");
    const std::string cls_name = kStatusClasses[sel_cls_idx].name;

    sb.line("api = 1");
    sb.line("-- @df:generated doomforge.frontier/1 " + normalize_rel_slashes(sidecar_rel));
    sb.blank();

    sb.begin_node("item_spec", "Frontier Item, StatusEffect & Pinata Configuration", "frontier.items.spec");
    char buf[1536];
    std::snprintf(buf, sizeof(buf),
        "local ITEM_ID = \"%s\"\n"
        "local ITEM_SPEC = {\n"
        "    id = ITEM_ID,\n"
        "    subkind = \"%s\",\n"
        "    pickup_def = \"mods/%s/%s\",\n"
        "    damage_def = \"mods/%s/%s_dmg\",\n"
        "    cpp_class = \"%s\",\n"
        "    duration_ms = %lld,\n"
        "    running_out_lead_ms = %lld,\n"
        "    non_inventory_damage = true,\n"
        "    drop_min = %lld,\n"
        "    drop_max = %lld,\n"
        "    air_control_scale = %.3f,\n"
        "    siphon_heal = %lld,\n"
        "}",
        slug.c_str(), subkind.c_str(),
        salt.c_str(), slug.c_str(),
        salt.c_str(), slug.c_str(),
        cls_name.c_str(),
        static_cast<long long>(doc.int_or("durationMs", 15000)),
        static_cast<long long>(doc.int_or("runningOutLeadMs", 3500)),
        static_cast<long long>(doc.int_or("dropCountMin", 4)),
        static_cast<long long>(doc.int_or("dropCountMax", 9)),
        doc.num_or("airControlScale", 1.75),
        static_cast<long long>(doc.int_or("siphonHealPerHit", 12)));
    sb.line(buf);
    sb.end_node();
    sb.blank();

    sb.begin_node("host_pickup_and_status", "Host-Authoritative Pickup, Status Grant & Perk State", "frontier.items.grant");
    sb.line("local active_grants = {}");
    sb.line("local function is_host()");
    sb.line("    if net and type(net.is_client) == \"function\" and net.is_client() then return false end");
    sb.line("    return true");
    sb.line("end");
    sb.line("on.map_start(function()");
    sb.line("    if store and store.map then store.map:set(\"item_ready_\" .. ITEM_ID, true) end");
    sb.line("end)");
    sb.line("if on and type(on.use) == \"function\" then");
    sb.line("    on.use(function(ent, ply)");
    sb.line("        if not is_host() or not ent or not ply then return end");
    sb.line("        local def = (type(ent.definition) == \"function\") and ent:definition() or \"\"");
    sb.line("        if def == ITEM_SPEC.pickup_def then");
    sb.line("            local slot = (type(ply.slot) == \"function\") and ply:slot() or 0");
    sb.line("            local now_ms = ((time and time.now) and time.now() or 0.0) * 1000.0");
    sb.line("            active_grants[slot] = { expires_ms = now_ms + ITEM_SPEC.duration_ms, warned = false }");
    sb.line("            if type(ply.set_net_var) == \"function\" then");
    sb.line("                ply:set_net_var(\"sh_item_\" .. ITEM_ID, 1)");
    sb.line("            end");
    sb.line("        end");
    sb.line("    end)");
    sb.line("end");
    sb.end_node();
    sb.blank();

    sb.begin_node("pinata_and_siphon_hooks", "Cheatkeep-Safe Pinata Fountain & Siphon Hooks", "frontier.items.pinata");
    sb.line("on.damage(function(victim, attacker, amount)");
    sb.line("    if not is_host() then return attacker end");
    sb.line("    if ITEM_SPEC.subkind == \"perk\" and attacker and type(attacker.is_player) == \"function\" and attacker:is_player() then");
    sb.line("        if ITEM_SPEC.siphon_heal > 0 and type(attacker.health) == \"function\" and type(attacker.max_health) == \"function\" then");
    sb.line("            local cur = attacker:health()");
    sb.line("            local cap = attacker:max_health()");
    sb.line("            if cur > 0 and cur < cap and type(attacker.set_health) == \"function\" then");
    sb.line("                attacker:set_health(math.min(cap, cur + ITEM_SPEC.siphon_heal))");
    sb.line("            end");
    sb.line("        end");
    sb.line("    end");
    sb.line("    return attacker, amount");
    sb.line("end)");
    sb.line("on.tick(function(now_s)");
    sb.line("    if not is_host() then return end");
    sb.line("    local now_ms = (now_s or 0.0) * 1000.0");
    sb.line("    for slot, g in pairs(active_grants) do");
    sb.line("        if now_ms >= g.expires_ms then");
    sb.line("            local ply = (entity and type(entity.player) == \"function\") and entity.player(slot) or nil");
    sb.line("            if ply and type(ply.set_net_var) == \"function\" then");
    sb.line("                ply:set_net_var(\"sh_item_\" .. ITEM_ID, 0)");
    sb.line("            end");
    sb.line("            active_grants[slot] = nil");
    sb.line("        end");
    sb.line("    end");
    sb.line("end)");
    sb.end_node();

    return sb.text;
}

} /* namespace */

int items_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
               const char *slug_in, const char *template_id, char *out_sidecar_rel,
               size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string slug = sanitize_slug(slug_in ? slug_in : "", "onslaught_overdrive_orb");
    JVal doc;
    build_items_template_doc(slug, subkind ? subkind : "", template_id ? template_id : "", doc);

    std::string eff_sub = doc.str_or("subkind", "powerup");
    std::string rel = std::string(".studio/frontier/items/") + slug + "." + eff_sub + ".json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "frontier.items.init", diags)) {
        return 0;
    }
    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *items_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                    const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    JVal doc;
    if (!parse_preview_doc_or_sidecar(mod_dir_opt, doc_json_text, doc, diags)) {
        return dup_cstr("{\"ok\":false,\"error\":\"Invalid items preview JSON.\"}");
    }
    JVal prev = evaluate_items_preview(doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int items_compile(df_core_ctx_t *core_opt, const char *mod_dir,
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
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_ITEMS_SIDECAR_MISSING", sidecar_rel.c_str(), 0,
                    "Could not read items frontier sidecar JSON.");
        return 0;
    }

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_ITEMS_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse items frontier sidecar JSON.");
        return 0;
    }
    hydrate_items_doc(doc);

    const std::string slug = doc.str_or("name", "onslaught_overdrive_orb");
    const std::string subkind = doc.str_or("subkind", "powerup");
    const std::string title_esc = escape_decl_str(doc.str_or("title", slug.c_str()));
    const std::string desc_esc  = escape_decl_str(doc.str_or("description", "Custom frontier item."));
    const std::string cat_esc   = escape_decl_str(doc.str_or("category", "Powerups & Orbs"));

    int sel_cls_idx = find_status_class_index(doc.str_or("cppClass", "idStatusEffect_BonusDamage"));
    if (sel_cls_idx < 0) sel_cls_idx = 2;

    int files_written = 0;

    /* 1. Cheatkeep-safe damage decl: decls/damage/<slug>_dmg.decl (nonInventoryDamage = true) */
    {
        int dmg = static_cast<int>(std::max<int64_t>(1, doc.int_or("damage", 110)));
        double rad = std::clamp(doc.num_or("aoeRadius", 220.0), 16.0, 1200.0);
        char dbuf[1024];
        std::snprintf(dbuf, sizeof(dbuf),
            "{\n"
            "\t// Cheatkeep-safe damage for '%s' (nonInventoryDamage = true)\n"
            "\tedit = {\n"
            "\t\tdamageParms = {\n"
            "\t\t\tminDamage = %d.000;\n"
            "\t\t\tmaxDamage = %d.000;\n"
            "\t\t\tdamageRadius = %.3f;\n"
            "\t\t\tnonInventoryDamage = true;\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            slug.c_str(), dmg, dmg, rad);
        if (!write_cooked_decl_merged(mod_dir, "decls/damage/" + slug + "_dmg.decl", dbuf,
                                      "frontier.items.dmg_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    std::string artifact_rel;

    /* 2. Subkind-specific idTech 6 decl closure */
    if (subkind == "equipment") {
        char pbuf[1024];
        std::snprintf(pbuf, sizeof(pbuf),
            "{\n"
            "\tedit = {\n"
            "\t\tdamageDecl = \"mods/%s/%s_dmg\";\n"
            "\t\tspeed = %.2f;\n"
            "\t\tgravityScale = %.3f;\n"
            "\t\tlifeTimeMS = %lld;\n"
            "\t}\n"
            "}\n",
            salt.c_str(), slug.c_str(),
            doc.num_or("throwSpeed", 1020.0),
            doc.num_or("gravityScale", 1.0),
            static_cast<long long>(doc.int_or("fuseMs", 2200)));
        if (!write_cooked_decl_merged(mod_dir, "decls/projectile/" + slug + "_proj.decl", pbuf,
                                      "frontier.items.proj_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        artifact_rel = "decls/throwable/" + slug + ".decl";
        char tbuf[1024];
        std::snprintf(tbuf, sizeof(tbuf),
            "{\n"
            "\t// 1P toss & shoulder equipment tuning for '%s'\n"
            "\tedit = {\n"
            "\t\tprojectileDecl = \"mods/%s/%s_proj\";\n"
            "\t\tthrowSpeed = %.2f;\n"
            "\t\tupwardVelocity = %.2f;\n"
            "\t\trestitution = %.3f;\n"
            "\t\tmaxBounces = %lld;\n"
            "\t\tfuseTimeMS = %lld;\n"
            "\t}\n"
            "}\n",
            slug.c_str(), salt.c_str(), slug.c_str(),
            doc.num_or("throwSpeed", 1020.0),
            doc.num_or("upwardBias", 145.0),
            doc.num_or("restitution", 0.42),
            static_cast<long long>(doc.int_or("maxBounces", 2)),
            static_cast<long long>(doc.int_or("fuseMs", 2200)));
        if (!write_cooked_decl_merged(mod_dir, artifact_rel, tbuf,
                                      "frontier.items.throwable_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        char ibuf[768];
        std::snprintf(ibuf, sizeof(ibuf),
            "{\n"
            "\tedit = {\n"
            "\t\tcooldownMS = %lld;\n"
            "\t\tmaxCharges = %lld;\n"
            "\t}\n"
            "}\n",
            static_cast<long long>(doc.int_or("cooldownMs", 10000)),
            static_cast<long long>(doc.int_or("charges", 1)));
        if (!write_cooked_decl_merged(mod_dir, "decls/propitem/" + slug + "_item.decl", ibuf,
                                      "frontier.items.propitem_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    } else if (subkind == "powerup") {
        std::string se_rel = "decls/statuseffect/" + slug + ".decl";
        std::string se_txt = build_status_effect_decl_text(slug, sel_cls_idx, doc);
        if (!write_cooked_decl_merged(mod_dir, se_rel, se_txt,
                                      "frontier.items.statuseffect_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        /* Collect restricted classes (always self + any weapon-hand or authored exclusions) */
        std::vector<int> excl_classes;
        excl_classes.push_back(sel_cls_idx);
        auto add_excl = [&](int idx) {
            if (idx < 0 || idx >= 18) return;
            for (int e : excl_classes) if (e == idx) return;
            excl_classes.push_back(idx);
        };
        if (const JVal *rc = doc.get("restrictedClasses"); rc && rc->is_arr()) {
            for (const auto &it : rc->arr) {
                if (it.is_str()) add_excl(find_status_class_index(it.str));
            }
        }
        for (int j = 0; j < 18; ++j) {
            if (std::strcmp(classify_status_pair(sel_cls_idx, j), "weapon_hand_conflict") == 0) {
                add_excl(j);
            }
        }

        std::vector<std::string> restricted_decl_names;
        restricted_decl_names.push_back("mods/" + salt + "/" + slug);
        for (size_t k = 1; k < excl_classes.size(); ++k) {
            int cidx = excl_classes[k];
            std::string cslug = slug + "_excl_" + std::to_string(k);
            std::string ctxt = build_status_effect_decl_text(cslug, cidx, doc);
            if (!write_cooked_decl_merged(mod_dir, "decls/statuseffect/" + cslug + ".decl", ctxt,
                                          "frontier.items.excl_statuseffect", nullptr, diags)) {
                return 0;
            }
            ++files_written;
            restricted_decl_names.push_back("mods/" + salt + "/" + cslug);
        }

        artifact_rel = "decls/propstatuseffect/" + slug + ".decl";
        std::string pse =
            "{\n"
            "\t// Authored mutual-exclusion restriction list for '" + slug + "' (" +
            std::string(kStatusClasses[sel_cls_idx].name) + ")\n"
            "\tedit = {\n"
            "\t\tstatusEffect = \"mods/" + salt + "/" + slug + "\";\n"
            "\t\trestrictedStatusEffects = {\n"
            "\t\t\tnum = " + std::to_string(restricted_decl_names.size()) + ";\n";
        for (size_t k = 0; k < restricted_decl_names.size(); ++k) {
            pse += "\t\t\titem[" + std::to_string(k) + "] = \"" + restricted_decl_names[k] + "\";\n";
        }
        pse +=
            "\t\t}\n"
            "\t}\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, artifact_rel, pse,
                                      "frontier.items.propstatuseffect_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    } else if (subkind == "perk") {
        artifact_rel = "decls/perks/" + slug + ".decl";
        char kbuf[1024];
        std::snprintf(kbuf, sizeof(kbuf),
            "{\n"
            "\t// Rune / Suit Perk tuning for '%s'\n"
            "\tedit = {\n"
            "\t\tairControlScale = %.3f;\n"
            "\t\tsiphonHealPerHit = %lld;\n"
            "\t\tgloryKillBonusArmor = %lld;\n"
            "\t\tgloryKillSpeedScale = %.3f;\n"
            "\t\tgloryKillSpeedMS = %lld;\n"
            "\t}\n"
            "}\n",
            slug.c_str(),
            doc.num_or("airControlScale", 1.75),
            static_cast<long long>(doc.int_or("siphonHealPerHit", 12)),
            static_cast<long long>(doc.int_or("gloryKillBonusArmor", 25)),
            doc.num_or("gloryKillSpeedScale", 1.30),
            static_cast<long long>(doc.int_or("gloryKillSpeedMs", 3500)));
        if (!write_cooked_decl_merged(mod_dir, artifact_rel, kbuf,
                                      "frontier.items.perks_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        if (to_lower_ascii(doc.str_or("slotCategory", "rune")) == "jumpboots" || doc.has("doubleJumpZ")) {
            char jbuf[768];
            std::snprintf(jbuf, sizeof(jbuf),
                "{\n"
                "\tedit = {\n"
                "\t\tdoubleJumpVelocityZ = %.2f;\n"
                "\t\tairControlScale = %.3f;\n"
                "\t\tmaxJumps = %lld;\n"
                "\t\tthrustDelayMS = %lld;\n"
                "\t}\n"
                "}\n",
                doc.num_or("doubleJumpZ", 195.0),
                doc.num_or("airControlScale", 1.75),
                static_cast<long long>(doc.int_or("maxJumps", 3)),
                static_cast<long long>(doc.int_or("thrustDelayMs", 110)));
            if (!write_cooked_decl_merged(mod_dir, "decls/jumpboots/" + slug + ".decl", jbuf,
                                          "frontier.items.jumpboots_decl", nullptr, diags)) {
                return 0;
            }
            ++files_written;
        }
    } else { /* loot */
        std::string shard_rel = "entities/" + slug + "_shard.decl";
        std::string shard_txt =
            "{\n"
            "\ttype prop\n"
            "\tname \"" + title_esc + " Drop\"\n"
            "\tdescription \"Pinata fountain shard pickup.\"\n"
            "\tcollision no\n"
            "\ttoybox no\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, shard_rel, shard_txt,
                                      "frontier.items.shard_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        artifact_rel = "decls/lootdrop/" + slug + ".decl";
        char lbuf[1200];
        std::snprintf(lbuf, sizeof(lbuf),
            "{\n"
            "\t// Pinata Loot Fountain table for '%s'\n"
            "\tedit = {\n"
            "\t\tminDrops = %lld;\n"
            "\t\tmaxDrops = %lld;\n"
            "\t\tconeAngle = %.2f;\n"
            "\t\tminSpeed = %.2f;\n"
            "\t\tmaxSpeed = %.2f;\n"
            "\t\titems = {\n"
            "\t\t\tnum = 1;\n"
            "\t\t\titem[0] = {\n"
            "\t\t\t\tentityDef = \"mods/%s/%s_shard\";\n"
            "\t\t\t\tweight = 100.000;\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            slug.c_str(),
            static_cast<long long>(doc.int_or("dropCountMin", 4)),
            static_cast<long long>(doc.int_or("dropCountMax", 9)),
            doc.num_or("ejectionConeDeg", 38.0),
            doc.num_or("ejectionSpeedMin", 260.0),
            doc.num_or("ejectionSpeedMax", 480.0),
            salt.c_str(), slug.c_str());
        if (!write_cooked_decl_merged(mod_dir, artifact_rel, lbuf,
                                      "frontier.items.lootdrop_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 3. SnapMap Toybox row: decls/snapeditorentitydef/frontier_<slug>.decl */
    {
        char sed_buf[1024];
        std::snprintf(sed_buf, sizeof(sed_buf),
            "{\n"
            "\tedit = {\n"
            "\t\tdisplayName = \"%s\";\n"
            "\t\tcategory = \"%s\";\n"
            "\t\tspawnEntityDef = \"mods/%s/%s\";\n"
            "\t\trenderInfo = {\n"
            "\t\t\tsize = { x = 48.000; y = 48.000; z = 64.000; };\n"
            "\t\t\toffset = { x = 0.000; y = 0.000; z = 0.000; };\n"
            "\t\t};\n"
            "\t}\n"
            "}\n",
            title_esc.c_str(), cat_esc.c_str(), salt.c_str(), slug.c_str());
        if (!write_cooked_decl_merged(mod_dir, "decls/snapeditorentitydef/frontier_" + slug + ".decl",
                                      sed_buf, "frontier.items.sedef", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 4. Co-op safe scripts/<slug>_items.lua + .sourcemap.json */
    std::string lua_rel = "scripts/" + slug + "_items.lua";
    std::string sm_rel  = std::string(".studio/frontier/items/") + slug + "." + subkind + ".sourcemap.json";
    {
        LuaSourceMapBuilder sb;
        std::string lua_txt = build_items_lua(slug, salt, sidecar_rel, doc, sel_cls_idx, sb);
        JVal sm_doc = sb.build_sourcemap_json(sidecar_rel, lua_rel, "items");
        if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "frontier.items.lua", diags)) {
            return 0;
        }
        ++files_written;
        if (!write_text_transactional(mod_dir, sm_rel, json_stringify(sm_doc, true),
                                      "frontier.items.sourcemap", diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 5. Primary placeable Orb / Pickup / Shrine entities/<slug>.decl (3-way CST merged LAST!) */
    std::string primary_rel = "entities/" + slug + ".decl";
    {
        char ebuf[1200];
        std::snprintf(ebuf, sizeof(ebuf),
            "{\n"
            "\ttype prop\n"
            "\t// @df:frontier items subkind=%s slug=%s class=%s\n"
            "\tname \"%s\"\n"
            "\tdescription \"%s\"\n"
            "\tcategory \"%s\"\n"
            "\tcollision yes\n"
            "\thealth 150\n"
            "\ttoybox yes\n"
            "}\n",
            subkind.c_str(), slug.c_str(), kStatusClasses[sel_cls_idx].name,
            title_esc.c_str(), desc_esc.c_str(), cat_esc.c_str());
        if (!write_cooked_decl_merged(mod_dir, primary_rel, ebuf,
                                      "frontier.items.primary_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "items", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), subkind.c_str(), _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), primary_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        if (!artifact_rel.empty()) {
            strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), artifact_rel.c_str(), _TRUNCATE);
        }
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_a */
