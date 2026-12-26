/* fr_squad_director.cpp -- Doomforge Phase 8 Frontier Studio 6 ("director"):
 *   - Subkinds & Templates:
 *       1. squadmate:
 *            * vanguard_marine_ally (Universal TEAM_ONE allied idAI2 UAC Marine + optional botDef
 *              multiplayer fallback per R-011 Section 2.6.1, armor tint/wear, follow/hold/revive)
 *            * tamed_sentinel_wolf (TEAM_ONE allied spectral wolf companion, non-friendly-fire pounce)
 *       2. wave_director:
 *            * endless_horde_director (Escalating endless horde with <= 12 AI ceiling & arcadeScoring)
 *            * roguelike_draft_director (Multi-wave roguelike arena with 3-choice between-wave draft
 *              and elite idStatusEffect mutators)
 *   - Preview:
 *       * 3D type recolourable Marine armor 5-channel tint/wear mask + AAS2 botplayer leash ring preview
 *       * Deterministic Wave Pacing & 12-AI Concurrency Simulator Curve (plotting active AI count
 *         against SnapMap's hard <= 12 ceiling, heavy token pressure, wave duration, and dynamic
 *         enemy pack pool discovery)
 *   - Compile:
 *       * entities/<slug>.decl (type logic_node Wave Director Toybox tile with Start/Pause/NextWave/Reset
 *         inputs & OnWaveStart/OnWaveCleared/OnBossSpawned/OnVictory outputs, or TEAM_ONE placeable ally)
 *       * decls/botdef/<slug>.decl (3-way CST merged)
 *       * decls/arcadescoring/<slug>.decl (3-way CST merged)
 *       * scripts/<slug>_director.lua (api = 1, -- @df:node, co-op host authority) + .sourcemap.json
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#include "fr_group_a_common.h"

namespace df_fr_a {

namespace {

static constexpr double kPi = 3.14159265358979323846;
static constexpr int kSnapMapHardAICeiling = 12;

static std::string normalize_director_subkind(const std::string &sub_in, const std::string &tpl_in)
{
    std::string sub = to_lower_ascii(sub_in);
    std::string tpl = to_lower_ascii(tpl_in);
    if (sub == "squadmate" || sub == "ally" || sub == "bot" ||
        tpl.find("ally") != std::string::npos || tpl.find("marine") != std::string::npos ||
        tpl.find("wolf") != std::string::npos) {
        return "squadmate";
    }
    return "wave_director";
}

static JVal make_wave_def(int wave_num, int budget, int fodder_w, int heavy_w,
                          int super_w, bool boss_wave, const char *mutator)
{
    JVal w = JVal::make_obj();
    w.set("wave", JVal::make_int(wave_num));
    w.set("budget_tokens", JVal::make_int(budget));
    w.set("fodder_weight", JVal::make_int(fodder_w));
    w.set("heavy_weight", JVal::make_int(heavy_w));
    w.set("super_heavy_weight", JVal::make_int(super_w));
    w.set("boss_wave", JVal::make_bool(boss_wave));
    if (mutator && mutator[0]) w.set("elite_mutator", JVal::make_cstr(mutator));
    return w;
}

static bool build_director_template_doc(const std::string &slug,
                                        const std::string &subkind_raw,
                                        const std::string &tpl_raw,
                                        JVal &out_doc)
{
    std::string tpl = to_lower_ascii(tpl_raw);
    std::string subkind = normalize_director_subkind(subkind_raw, tpl);
    if (tpl.empty()) {
        if (subkind == "squadmate") tpl = "vanguard_marine_ally";
        else tpl = "endless_horde_director";
    }

    JVal d = JVal::make_obj();
    d.set("schema", JVal::make_cstr("doomforge.frontier.director/1"));
    d.set("studio", JVal::make_cstr("director"));
    d.set("name", JVal::make_str(slug));
    d.set("template", JVal::make_str(tpl));

    /* Shared armor + wave defaults so preview returns complete data across panels */
    {
        JVal arm = JVal::make_obj();
        arm.set("helmetSet", JVal::make_cstr("praetor_mk2"));
        arm.set("torsoSet", JVal::make_cstr("vanguard_heavy"));
        arm.set("legsSet", JVal::make_cstr("vanguard_greaves"));
        arm.set("primaryTintRgb", make_vec3(56.0, 118.0, 84.0));
        arm.set("secondaryTintRgb", make_vec3(214.0, 152.0, 54.0));
        arm.set("emissiveTintRgb", make_vec3(72.0, 224.0, 255.0));
        arm.set("wearAmount", JVal::make_num(0.28));
        arm.set("patternIndex", JVal::make_int(2));
        d.set("armorCustomization", std::move(arm));
    }
    {
        JVal sc = JVal::make_obj();
        sc.set("comboDecaySec", JVal::make_num(4.5));
        sc.set("maxMultiplier", JVal::make_int(32));
        sc.set("headShotBonus", JVal::make_int(150));
        sc.set("gloryKillBonus", JVal::make_int(250));
        sc.set("waveClearBonus", JVal::make_int(1000));
        sc.set("bronzeScore", JVal::make_int(15000));
        sc.set("silverScore", JVal::make_int(35000));
        sc.set("goldScore", JVal::make_int(65000));
        sc.set("slayerMedalScore", JVal::make_int(100000));
        d.set("arcadeScoring", std::move(sc));
    }

    d.set("maxConcurrentAI", JVal::make_int(11));
    d.set("maxHeavyTokens", JVal::make_int(6));
    d.set("dynamicPackDiscovery", JVal::make_bool(true));
    d.set("intermissionSec", JVal::make_num(6.0));
    d.set("leashDistUnits", JVal::make_num(640.0));
    d.set("followDistUnits", JVal::make_num(160.0));
    d.set("reviveRadiusUnits", JVal::make_num(140.0));

    if (tpl == "vanguard_marine_ally") {
        d.set("subkind", JVal::make_cstr("squadmate"));
        d.set("title", JVal::make_cstr("Vanguard UAC Marine Squadmate"));
        d.set("description", JVal::make_cstr("Universal TEAM_ONE allied combat Marine with custom recolourable armor, ping focus-fire, and downed-player revive cover."));
        d.set("category", JVal::make_cstr("Allies & Squadmates"));
        d.set("actorMode", JVal::make_cstr("team_one_idai2"));
        d.set("useBotFallback", JVal::make_bool(true));
        d.set("standin", JVal::make_cstr("zombie"));
        d.set("health", JVal::make_int(450));
        d.set("skillPreset", JVal::make_cstr("veteran"));
        d.set("accuracy", JVal::make_num(0.74));
        d.set("reactionMs", JVal::make_int(200));
        d.set("reviveDownedPlayer", JVal::make_bool(true));
        JVal orders = JVal::make_arr();
        orders.push(JVal::make_cstr("follow_slayer"));
        orders.push(JVal::make_cstr("hold_point"));
        orders.push(JVal::make_cstr("focus_pinged_target"));
        orders.push(JVal::make_cstr("revive_cover"));
        d.set("orders", std::move(orders));
    } else if (tpl == "tamed_sentinel_wolf" || subkind == "squadmate") {
        d.set("subkind", JVal::make_cstr("squadmate"));
        d.set("title", JVal::make_cstr("Tamed Sentinel Spirit Wolf"));
        d.set("description", JVal::make_cstr("Fast TEAM_ONE spectral Sentinel wolf companion with non-friendly-fire pounce stagger and tight Slayer leash."));
        d.set("category", JVal::make_cstr("Allies & Squadmates"));
        d.set("actorMode", JVal::make_cstr("team_one_idai2"));
        d.set("useBotFallback", JVal::make_bool(false));
        d.set("standin", JVal::make_cstr("pinky"));
        d.set("health", JVal::make_int(340));
        d.set("skillPreset", JVal::make_cstr("aggressive"));
        d.set("accuracy", JVal::make_num(0.88));
        d.set("reactionMs", JVal::make_int(135));
        d.set("leashDistUnits", JVal::make_num(520.0));
        d.set("followDistUnits", JVal::make_num(130.0));
        d.set("reviveDownedPlayer", JVal::make_bool(false));
        d.set("pounceDamage", JVal::make_int(75));
        if (JVal *arm = d.get_mut("armorCustomization")) {
            arm->set("primaryTintRgb", make_vec3(40.0, 235.0, 190.0));
            arm->set("secondaryTintRgb", make_vec3(18.0, 88.0, 76.0));
            arm->set("emissiveTintRgb", make_vec3(110.0, 255.0, 225.0));
            arm->set("wearAmount", JVal::make_num(0.10));
        }
    } else if (tpl == "roguelike_draft_director") {
        d.set("subkind", JVal::make_cstr("wave_director"));
        d.set("title", JVal::make_cstr("Roguelike Arena & Draft Director"));
        d.set("description", JVal::make_cstr("Logic-node wave director offering 3-choice between-wave perk drafts, elite demon mutators, and a boss finale under the 12-AI cap."));
        d.set("category", JVal::make_cstr("Directors"));
        d.set("maxConcurrentAI", JVal::make_int(12));
        d.set("maxHeavyTokens", JVal::make_int(8));
        d.set("endless", JVal::make_bool(false));
        d.set("simulatedWaves", JVal::make_int(6));
        d.set("intermissionSec", JVal::make_num(10.0));

        JVal draft = JVal::make_obj();
        draft.set("enabled", JVal::make_bool(true));
        draft.set("choicesPerDraft", JVal::make_int(3));
        JVal pool = JVal::make_arr();
        pool.push(JVal::make_cstr("chrono_haste_orb"));
        pool.push(JVal::make_cstr("onslaught_overdrive_orb"));
        pool.push(JVal::make_cstr("air_control_jumpboots_rune"));
        pool.push(JVal::make_cstr("vampiric_glory_rune"));
        pool.push(JVal::make_cstr("burning_armor_pinata"));
        pool.push(JVal::make_cstr("tamed_sentinel_wolf"));
        draft.set("rewardPool", std::move(pool));
        d.set("betweenWaveDraft", std::move(draft));

        JVal waves = JVal::make_arr();
        waves.push(make_wave_def(1, 10, 80, 20, 0,  false, ""));
        waves.push(make_wave_def(2, 14, 65, 35, 0,  false, "idStatusEffect_Haste"));
        waves.push(make_wave_def(3, 18, 55, 35, 10, false, ""));
        waves.push(make_wave_def(4, 24, 45, 40, 15, false, "idStatusEffect_BonusDamage"));
        waves.push(make_wave_def(5, 30, 35, 40, 25, false, "idStatusEffect_Haste"));
        waves.push(make_wave_def(6, 36, 30, 35, 35, true,  "idStatusEffect_BonusDamage"));
        d.set("waves", std::move(waves));
    } else {
        /* Default wave_director: endless_horde_director */
        d.set("subkind", JVal::make_cstr("wave_director"));
        d.set("template", JVal::make_cstr("endless_horde_director"));
        d.set("title", JVal::make_cstr("Endless Horde Wave Director"));
        d.set("description", JVal::make_cstr("Escalating horde director scheduling fodder, heavy, and boss waves within SnapMap's 12-AI cap with Arcade Scoring multipliers."));
        d.set("category", JVal::make_cstr("Directors"));
        d.set("maxConcurrentAI", JVal::make_int(11));
        d.set("maxHeavyTokens", JVal::make_int(6));
        d.set("endless", JVal::make_bool(true));
        d.set("simulatedWaves", JVal::make_int(8));

        JVal draft = JVal::make_obj();
        draft.set("enabled", JVal::make_bool(false));
        draft.set("choicesPerDraft", JVal::make_int(3));
        d.set("betweenWaveDraft", std::move(draft));

        JVal scw = JVal::make_obj();
        scw.set("budgetMult", JVal::make_num(1.22));
        scw.set("hpMult", JVal::make_num(1.06));
        d.set("scalingPerWave", std::move(scw));

        JVal waves = JVal::make_arr();
        waves.push(make_wave_def(1, 8,  85, 15, 0,  false, ""));
        waves.push(make_wave_def(2, 12, 70, 30, 0,  false, ""));
        waves.push(make_wave_def(3, 16, 60, 30, 10, false, ""));
        waves.push(make_wave_def(4, 22, 50, 35, 15, false, "idStatusEffect_Haste"));
        waves.push(make_wave_def(5, 28, 40, 35, 25, true,  "idStatusEffect_BonusDamage"));
        d.set("waves", std::move(waves));
    }

    out_doc = std::move(d);
    return true;
}

static void hydrate_director_doc(JVal &doc)
{
    std::string slug = sanitize_slug(doc.str_or("name", doc.str_or("slug", "endless_horde_director")), "endless_horde_director");
    std::string sub = doc.str_or("subkind", "");
    std::string tpl = doc.str_or("template", doc.str_or("template_id", ""));
    if (!doc.has("armorCustomization") || !doc.has("arcadeScoring")) {
        JVal seeded;
        build_director_template_doc(slug, sub, tpl, seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }
    doc.set("name", JVal::make_str(slug));
    doc.set("subkind", JVal::make_str(normalize_director_subkind(doc.str_or("subkind", sub.c_str()), doc.str_or("template", tpl.c_str()))));
}

static void discover_enemy_packs(const char *mod_dir_opt, JVal &out_pool)
{
    static const struct { const char *id; const char *tier; int cost; } kStock[] = {
        { "ai/demon/imp_coop",           "fodder",      1 },
        { "ai/demon/zombie_coop",        "fodder",      1 },
        { "ai/demon/hellknight_coop",    "heavy",       2 },
        { "ai/demon/revenant_coop",      "heavy",       2 },
        { "ai/demon/cacodemon_coop",     "heavy",       2 },
        { "ai/demon/pinky_coop",         "heavy",       2 },
        { "ai/demon/mancubus_coop",      "super_heavy", 4 },
        { "ai/demon/baron_coop",         "super_heavy", 4 },
        { "ai/demon/cybermancubus_coop", "boss",        6 }
    };
    for (size_t i = 0; i < sizeof(kStock) / sizeof(kStock[0]); ++i) {
        JVal row = JVal::make_obj();
        row.set("def", JVal::make_cstr(kStock[i].id));
        row.set("tier", JVal::make_cstr(kStock[i].tier));
        row.set("token_cost", JVal::make_int(kStock[i].cost));
        row.set("source", JVal::make_cstr("stock"));
        out_pool.push(std::move(row));
    }

    if (!mod_dir_opt || !mod_dir_opt[0]) return;
    std::string salt = "dffront1";
    std::string mj_txt;
    if (read_text_abs(join_win_path(mod_dir_opt, "mod.json"), mj_txt)) {
        JVal mj;
        if (json_parse(mj_txt.c_str(), mj)) {
            const JVal *sp = mj.get("snapmap-plus");
            std::string s = sp ? sp->str_or("salt", "") : mj.str_or("salt", "");
            if (s.size() == 8u) salt = s;
        }
    }

    std::string pat = join_win_path(mod_dir_opt, "entities\\*.decl");
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) continue;
        std::string fn = fd.cFileName;
        if (fn.size() <= 5u) continue;
        std::string stem = fn.substr(0, fn.size() - 5u);
        if (stem.find("_puppet") != std::string::npos || stem.find("_wolf") != std::string::npos) continue;
        std::string txt;
        if (read_text_abs(join_win_path(mod_dir_opt, "entities\\" + fn), txt)) {
            if (txt.find("type enemy") != std::string::npos && txt.find("toybox no") == std::string::npos) {
                JVal row = JVal::make_obj();
                row.set("def", JVal::make_str("mods/" + salt + "/" + stem));
                row.set("tier", JVal::make_cstr("heavy"));
                row.set("token_cost", JVal::make_int(2));
                row.set("source", JVal::make_cstr("mod_pack"));
                out_pool.push(std::move(row));
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static std::string rgb_to_hex(const double rgb[3])
{
    int r = std::clamp(static_cast<int>(std::lround(rgb[0])), 0, 255);
    int g = std::clamp(static_cast<int>(std::lround(rgb[1])), 0, 255);
    int b = std::clamp(static_cast<int>(std::lround(rgb[2])), 0, 255);
    char hex[16];
    std::snprintf(hex, sizeof(hex), "#%02X%02X%02X", r, g, b);
    return hex;
}

static JVal make_circle_ring_xy(double radius_u, int segments)
{
    JVal pts = JVal::make_arr();
    for (int i = 0; i <= segments; ++i) {
        double a = (2.0 * kPi * i) / segments;
        pts.push(make_vec3(radius_u * std::cos(a), radius_u * std::sin(a), 2.0));
    }
    return pts;
}

static JVal evaluate_director_preview(const char *mod_dir_opt, const JVal &in_doc, df_diag_list_t *diags)
{
    const double t0 = now_ms();
    JVal doc = in_doc;
    hydrate_director_doc(doc);

    const std::string slug = doc.str_or("name", "endless_horde_director");
    const std::string subkind = doc.str_or("subkind", "wave_director");

    /* 1. 3D type recolourable Marine Armor Tint/Wear & botplayer Leash Ring Preview */
    const JVal *arm = doc.get("armorCustomization");
    double p_def[3] = { 56.0, 118.0, 84.0 };
    double s_def[3] = { 214.0, 152.0, 54.0 };
    double e_def[3] = { 72.0, 224.0, 255.0 };
    double prim[3], sec[3], emis[3];
    parse_double_arr(arm ? arm->get("primaryTintRgb") : nullptr, prim, 3, p_def);
    parse_double_arr(arm ? arm->get("secondaryTintRgb") : nullptr, sec, 3, s_def);
    parse_double_arr(arm ? arm->get("emissiveTintRgb") : nullptr, emis, 3, e_def);
    double wear = std::clamp(arm ? arm->num_or("wearAmount", 0.28) : 0.28, 0.0, 1.0);
    int pat_idx = static_cast<int>(std::clamp<int64_t>(arm ? arm->int_or("patternIndex", 2) : 2, 0, 120));

    double leash_u  = std::clamp(doc.num_or("leashDistUnits", 640.0), 120.0, 2400.0);
    double follow_u = std::clamp(doc.num_or("followDistUnits", 160.0), 64.0, leash_u);
    double revive_u = std::clamp(doc.num_or("reviveRadiusUnits", 140.0), 48.0, 512.0);

    JVal mask5 = JVal::make_obj();
    mask5.set("primary_mask_r_gt_130_hex", JVal::make_str(rgb_to_hex(prim)));
    mask5.set("emissive_mask_r_lt_125_hex", JVal::make_str(rgb_to_hex(emis)));
    mask5.set("wear_grime_g_byte", JVal::make_int(static_cast<int64_t>(std::lround(wear * 255.0))));
    mask5.set("secondary_mask_b_gt_130_hex", JVal::make_str(rgb_to_hex(sec)));
    mask5.set("pattern_id_b_lt_125", JVal::make_int(pat_idx));

    JVal squad_prev = JVal::make_obj();
    squad_prev.set("universal_team_one_idai2", JVal::make_bool(true));
    squad_prev.set("solo_editor_compatible", JVal::make_bool(true));
    squad_prev.set("botdef_mp_fallback", JVal::make_bool(doc.bool_or("useBotFallback", true)));
    squad_prev.set("navmesh_layer", JVal::make_cstr("AAS2_botplayer"));
    squad_prev.set("helmet_set", JVal::make_str(arm ? arm->str_or("helmetSet", "praetor_mk2") : "praetor_mk2"));
    squad_prev.set("torso_set", JVal::make_str(arm ? arm->str_or("torsoSet", "vanguard_heavy") : "vanguard_heavy"));
    squad_prev.set("legs_set", JVal::make_str(arm ? arm->str_or("legsSet", "vanguard_greaves") : "vanguard_greaves"));
    squad_prev.set("recolourable_5ch_mask", std::move(mask5));
    squad_prev.set("leash_dist_u", JVal::make_num(leash_u));
    squad_prev.set("follow_dist_u", JVal::make_num(follow_u));
    squad_prev.set("leash_ring_vertices", make_circle_ring_xy(leash_u, 16));
    squad_prev.set("follow_ring_vertices", make_circle_ring_xy(follow_u, 16));
    squad_prev.set("revive_ring_vertices", make_circle_ring_xy(revive_u, 12));

    /* 2. Deterministic Wave Pacing & 12-AI Concurrency Simulator Curve */
    int req_cap = static_cast<int>(doc.int_or("maxConcurrentAI", 11));
    bool clamped_12 = (req_cap > kSnapMapHardAICeiling);
    if (clamped_12) {
        df_diag_add(diags, 0, DF_SEV_WARNING, "DF_DIRECTOR_AI_CAP_CLAMPED_12", slug.c_str(), 0,
                    "maxConcurrentAI exceeds SnapMap's hard 12-AI limit; clamping concurrency curve to 12.");
    }
    const int eff_cap = std::clamp(req_cap, 1, kSnapMapHardAICeiling);
    const int max_heavy_tok = static_cast<int>(std::clamp<int64_t>(doc.int_or("maxHeavyTokens", 6), 1, 24));
    const int sim_waves = static_cast<int>(std::clamp<int64_t>(doc.int_or("simulatedWaves", 6), 1, 20));
    const double intermission_s = std::clamp(doc.num_or("intermissionSec", 6.0), 1.0, 30.0);
    const JVal *scw = doc.get("scalingPerWave");
    const double budget_mult = std::clamp(scw ? scw->num_or("budgetMult", 1.22) : 1.22, 1.0, 2.5);
    const JVal *draft_cfg = doc.get("betweenWaveDraft");
    const bool draft_on = draft_cfg ? draft_cfg->bool_or("enabled", false) : false;

    JVal pool = JVal::make_arr();
    if (doc.bool_or("dynamicPackDiscovery", true)) {
        discover_enemy_packs(mod_dir_opt, pool);
    }

    const JVal *authored_waves = doc.get("waves");
    const size_t n_authored = (authored_waves && authored_waves->is_arr()) ? authored_waves->arr.size() : 0u;

    JVal wave_rows = JVal::make_arr();
    JVal curve_pts = JVal::make_arr();
    double sim_t = 0.0;
    int global_peak_ai = 0;

    for (int wi = 0; wi < sim_waves; ++wi) {
        int budget = 10 + wi * 4;
        int w_fod = 60, w_hvy = 30, w_sup = 10;
        bool is_boss = ((wi + 1) % 5 == 0);
        std::string mutator;

        if (n_authored > 0u) {
            const JVal &src = authored_waves->arr[std::min<size_t>(static_cast<size_t>(wi), n_authored - 1u)];
            int base_b = static_cast<int>(std::max<int64_t>(4, src.int_or("budget_tokens", 10)));
            if (static_cast<size_t>(wi) < n_authored) {
                budget = base_b;
            } else {
                int extra = wi - static_cast<int>(n_authored) + 1;
                budget = static_cast<int>(std::lround(base_b * std::pow(budget_mult, extra)));
            }
            w_fod = static_cast<int>(std::max<int64_t>(0, src.int_or("fodder_weight", 60)));
            w_hvy = static_cast<int>(std::max<int64_t>(0, src.int_or("heavy_weight", 30)));
            w_sup = static_cast<int>(std::max<int64_t>(0, src.int_or("super_heavy_weight", 10)));
            is_boss = src.bool_or("boss_wave", is_boss);
            mutator = src.str_or("elite_mutator", "");
        }

        /* Deterministic token decomposition into enemies: boss(6), super(4), heavy(2), fodder(1) */
        int rem = budget;
        int n_boss = 0, n_sup = 0, n_hvy = 0, n_fod = 0;
        if (is_boss && rem >= 6) { n_boss = 1; rem -= 6; }
        int w_tot = std::max(1, w_fod + w_hvy + w_sup);
        int target_sup_tok = (rem * w_sup) / w_tot;
        n_sup = target_sup_tok / 4;
        rem -= n_sup * 4;
        int target_hvy_tok = (rem * w_hvy) / std::max(1, w_fod + w_hvy);
        n_hvy = target_hvy_tok / 2;
        rem -= n_hvy * 2;
        n_fod = std::max(1, rem);

        const int total_enemies = n_boss + n_sup + n_hvy + n_fod;
        int queue_fod = n_fod, queue_hvy = n_hvy, queue_sup = n_sup, queue_boss = n_boss;
        int active_fod = 0, active_hvy = 0, active_sup = 0, active_boss = 0;
        int wave_peak_ai = 0, wave_peak_heavy_tok = 0, wave_peak_backlog = 0;
        int wave_secs = 0;

        /* Step 1.0s deterministic wave simulation strictly respecting <= eff_cap (<= 12) */
        for (int step_s = 0; step_s < 180; ++step_s) {
            /* Kills per second based on Slayer combat cadence */
            if (step_s > 0) {
                if (active_fod > 0) active_fod = std::max(0, active_fod - 2);
                else if (active_hvy > 0 && (step_s % 2 == 0)) --active_hvy;
                else if (active_sup > 0 && (step_s % 4 == 0)) --active_sup;
                else if (active_boss > 0 && (step_s % 7 == 0)) --active_boss;
            }

            /* Fill available AI slots up to eff_cap (never > 12) and heavy token cap */
            int cur_ai = active_fod + active_hvy + active_sup + active_boss;
            int cur_htok = active_hvy * 2 + active_sup * 4 + active_boss * 6;

            while (cur_ai < eff_cap) {
                if (queue_boss > 0 && (cur_htok + 6 <= max_heavy_tok || cur_htok == 0)) {
                    --queue_boss; ++active_boss; cur_ai++; cur_htok += 6;
                } else if (queue_sup > 0 && (cur_htok + 4 <= max_heavy_tok || cur_htok == 0)) {
                    --queue_sup; ++active_sup; cur_ai++; cur_htok += 4;
                } else if (queue_hvy > 0 && (cur_htok + 2 <= max_heavy_tok)) {
                    --queue_hvy; ++active_hvy; cur_ai++; cur_htok += 2;
                } else if (queue_fod > 0) {
                    --queue_fod; ++active_fod; cur_ai++;
                } else if (queue_hvy > 0) {
                    /* Heavy token cap reached; wait until active heavies drop */
                    break;
                } else {
                    break;
                }
            }

            int backlog = queue_fod + queue_hvy + queue_sup + queue_boss;
            wave_peak_ai = std::max(wave_peak_ai, cur_ai);
            global_peak_ai = std::max(global_peak_ai, cur_ai);
            wave_peak_heavy_tok = std::max(wave_peak_heavy_tok, cur_htok);
            wave_peak_backlog = std::max(wave_peak_backlog, backlog);

            if ((step_s % 2 == 0) || (cur_ai == 0 && backlog == 0)) {
                JVal pt = JVal::make_obj();
                pt.set("t_s", JVal::make_num(sim_t));
                pt.set("wave", JVal::make_int(wi + 1));
                pt.set("active_ai", JVal::make_int(cur_ai));
                pt.set("hard_ceiling_12", JVal::make_int(kSnapMapHardAICeiling));
                pt.set("heavy_tokens_active", JVal::make_int(cur_htok));
                pt.set("queued_backlog", JVal::make_int(backlog));
                curve_pts.push(std::move(pt));
            }

            sim_t += 1.0;
            ++wave_secs;
            if (cur_ai == 0 && backlog == 0) break;
        }

        sim_t += intermission_s;

        JVal wrow = JVal::make_obj();
        wrow.set("wave", JVal::make_int(wi + 1));
        wrow.set("budget_tokens", JVal::make_int(budget));
        wrow.set("total_enemies", JVal::make_int(total_enemies));
        wrow.set("fodder_count", JVal::make_int(n_fod));
        wrow.set("heavy_count", JVal::make_int(n_hvy));
        wrow.set("super_heavy_count", JVal::make_int(n_sup));
        wrow.set("boss_count", JVal::make_int(n_boss));
        wrow.set("peak_active_ai", JVal::make_int(wave_peak_ai));
        wrow.set("peak_heavy_tokens", JVal::make_int(wave_peak_heavy_tok));
        wrow.set("peak_backlog_ai", JVal::make_int(wave_peak_backlog));
        wrow.set("estimated_duration_s", JVal::make_num(static_cast<double>(wave_secs)));
        wrow.set("boss_wave", JVal::make_bool(is_boss));
        wrow.set("draft_intermission", JVal::make_bool(draft_on && (wi + 1 < sim_waves)));
        if (!mutator.empty()) wrow.set("elite_mutator", JVal::make_str(mutator));
        wave_rows.push(std::move(wrow));
    }

    JVal pacing = JVal::make_obj();
    pacing.set("hard_ai_ceiling", JVal::make_int(kSnapMapHardAICeiling));
    pacing.set("requested_concurrent_ai", JVal::make_int(req_cap));
    pacing.set("effective_concurrent_ai", JVal::make_int(eff_cap));
    pacing.set("clamped_to_12", JVal::make_bool(clamped_12));
    pacing.set("global_peak_active_ai", JVal::make_int(global_peak_ai));
    pacing.set("max_heavy_tokens", JVal::make_int(max_heavy_tok));
    pacing.set("roguelike_draft_enabled", JVal::make_bool(draft_on));
    pacing.set("total_estimated_run_s", JVal::make_num(sim_t));
    pacing.set("discovered_enemy_pool", std::move(pool));
    pacing.set("waves", std::move(wave_rows));
    pacing.set("concurrency_curve", std::move(curve_pts));

    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("director"));
    out.set("subkind", JVal::make_str(subkind));
    out.set("slug", JVal::make_str(slug));
    out.set("template", JVal::make_str(doc.str_or("template", "endless_horde_director")));
    out.set("squadmate_preview", std::move(squad_prev));
    out.set("wave_pacing_curve", std::move(pacing));
    out.set("elapsed_ms", JVal::make_num(now_ms() - t0));
    return out;
}

static std::string build_director_lua(const std::string &slug,
                                      const std::string &salt,
                                      const std::string &sidecar_rel,
                                      const JVal &doc,
                                      LuaSourceMapBuilder &sb)
{
    const std::string subkind = doc.str_or("subkind", "wave_director");
    const int eff_cap = std::clamp<int>(static_cast<int>(doc.int_or("maxConcurrentAI", 11)), 1, kSnapMapHardAICeiling);
    const JVal *draft = doc.get("betweenWaveDraft");
    const bool draft_on = draft ? draft->bool_or("enabled", false) : false;

    sb.line("api = 1");
    sb.line("-- @df:generated doomforge.frontier/1 " + normalize_rel_slashes(sidecar_rel));
    sb.blank();

    sb.begin_node("director_config", "Squadmate TEAM_ONE & 12-AI Wave Director Spec", "frontier.director.spec");
    char buf[1536];
    std::snprintf(buf, sizeof(buf),
        "local DIRECTOR_ID = \"%s\"\n"
        "local DIRECTOR_SPEC = {\n"
        "    id = DIRECTOR_ID,\n"
        "    subkind = \"%s\",\n"
        "    primary_def = \"mods/%s/%s\",\n"
        "    hard_ai_ceiling = 12,\n"
        "    max_concurrent_ai = %d,\n"
        "    max_heavy_tokens = %lld,\n"
        "    leash_dist_u = %.1f,\n"
        "    follow_dist_u = %.1f,\n"
        "    revive_downed = %s,\n"
        "    use_bot_fallback = %s,\n"
        "    roguelike_draft = %s,\n"
        "}",
        slug.c_str(), subkind.c_str(),
        salt.c_str(), slug.c_str(),
        eff_cap,
        static_cast<long long>(doc.int_or("maxHeavyTokens", 6)),
        doc.num_or("leashDistUnits", 640.0),
        doc.num_or("followDistUnits", 160.0),
        doc.bool_or("reviveDownedPlayer", true) ? "true" : "false",
        doc.bool_or("useBotFallback", true) ? "true" : "false",
        draft_on ? "true" : "false");
    sb.line(buf);
    sb.end_node();
    sb.blank();

    sb.begin_node("squadmate_team_one_controller", "Universal TEAM_ONE Allied idAI2 + Bot Fallback", "frontier.director.squadmate");
    sb.line("local state = { running = false, paused = false, wave = 1, active_ai = 0, allies = {} }");
    sb.line("local function is_host()");
    sb.line("    if net and type(net.is_client) == \"function\" and net.is_client() then return false end");
    sb.line("    return true");
    sb.line("end");
    sb.line("on.spawn(function(ent)");
    sb.line("    if not is_host() or not ent then return end");
    sb.line("    local def = (type(ent.definition) == \"function\") and ent:definition() or \"\"");
    sb.line("    if DIRECTOR_SPEC.subkind == \"squadmate\" and def == DIRECTOR_SPEC.primary_def then");
    sb.line("        if type(ent.set_team) == \"function\" then ent:set_team(\"TEAM_ONE\") end");
    sb.line("        if type(ent.set_ignore_players) == \"function\" then ent:set_ignore_players(true) end");
    sb.line("        state.allies[#state.allies + 1] = ent");
    sb.line("    end");
    sb.line("end)");
    sb.end_node();
    sb.blank();

    sb.begin_node("wave_logic_node_pins", "Wave Director Logic Node Inputs & Output Signals", "frontier.director.pins");
    sb.line("local node_handle = (snapmap and type(snapmap.node) == \"function\") and snapmap.node(DIRECTOR_SPEC.primary_def) or nil");
    sb.line("local function fire_output(pin_name)");
    sb.line("    if not is_host() then return end");
    sb.line("    if node_handle and type(node_handle.fire) == \"function\" then node_handle:fire(pin_name) end");
    sb.line("end");
    sb.line("local function start_wave(w)");
    sb.line("    if not is_host() then return end");
    sb.line("    state.wave = w");
    sb.line("    state.running = true");
    sb.line("    state.paused = false");
    sb.line("    if net and type(net.set_var) == \"function\" then net.set_var(\"sh_wave_\" .. DIRECTOR_ID, state.wave) end");
    sb.line("    fire_output(\"OnWaveStart\")");
    sb.line("    if (state.wave % 5) == 0 then fire_output(\"OnBossSpawned\") end");
    sb.line("end");
    sb.line("on.map_start(function()");
    sb.line("    if store and store.map then store.map:set(\"director_ready_\" .. DIRECTOR_ID, true) end");
    sb.line("end)");
    sb.line("if on and type(on.signal) == \"function\" then");
    sb.line("    on.signal(function(pin)");
    sb.line("        if not is_host() then return end");
    sb.line("        if pin == \"Start\" then start_wave(state.wave)");
    sb.line("        elseif pin == \"Pause\" then state.paused = true");
    sb.line("        elseif pin == \"NextWave\" then fire_output(\"OnWaveCleared\"); start_wave(state.wave + 1)");
    sb.line("        elseif pin == \"Reset\" then state.running = false; state.wave = 1 end");
    sb.line("    end)");
    sb.line("end");
    sb.end_node();
    sb.blank();

    sb.begin_node("concurrency_12_ai_scheduler", "12-AI Concurrency Cap & Squad Leash Tick", "frontier.director.tick");
    sb.line("on.tick(function()");
    sb.line("    if not is_host() then return end");
    sb.line("    local cap = math.min(DIRECTOR_SPEC.hard_ai_ceiling, DIRECTOR_SPEC.max_concurrent_ai)");
    sb.line("    if state.active_ai > cap then state.active_ai = cap end");
    sb.line("    if DIRECTOR_SPEC.subkind == \"squadmate\" and entity and type(entity.player) == \"function\" then");
    sb.line("        local leader = entity.player(0)");
    sb.line("        if leader and type(leader.position) == \"function\" then");
    sb.line("            local lpos = leader:position()");
    sb.line("            for i = #state.allies, 1, -1 do");
    sb.line("                local ally = state.allies[i]");
    sb.line("                if not ally or (type(ally.exists) == \"function\" and not ally:exists()) then");
    sb.line("                    table.remove(state.allies, i)");
    sb.line("                elseif type(ally.distance) == \"function\" and ally:distance(leader) > DIRECTOR_SPEC.leash_dist_u then");
    sb.line("                    if type(ally.move_to) == \"function\" then ally:move_to(lpos) end");
    sb.line("                end");
    sb.line("            end");
    sb.line("        end");
    sb.line("    end");
    sb.line("end)");
    sb.end_node();

    return sb.text;
}

} /* namespace */

int director_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                  const char *slug_in, const char *template_id, char *out_sidecar_rel,
                  size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string slug = sanitize_slug(slug_in ? slug_in : "", "endless_horde_director");
    JVal doc;
    build_director_template_doc(slug, subkind ? subkind : "", template_id ? template_id : "", doc);

    std::string eff_sub = doc.str_or("subkind", "wave_director");
    std::string rel = std::string(".studio/frontier/director/") + slug + "." + eff_sub + ".json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "frontier.director.init", diags)) {
        return 0;
    }
    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *director_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                       const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    JVal doc;
    if (!parse_preview_doc_or_sidecar(mod_dir_opt, doc_json_text, doc, diags)) {
        return dup_cstr("{\"ok\":false,\"error\":\"Invalid director preview JSON.\"}");
    }
    JVal prev = evaluate_director_preview(mod_dir_opt, doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int director_compile(df_core_ctx_t *core_opt, const char *mod_dir,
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
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DIRECTOR_SIDECAR_MISSING", sidecar_rel.c_str(), 0,
                    "Could not read director frontier sidecar JSON.");
        return 0;
    }

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DIRECTOR_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse director frontier sidecar JSON.");
        return 0;
    }
    hydrate_director_doc(doc);

    const std::string slug = doc.str_or("name", "endless_horde_director");
    const std::string subkind = doc.str_or("subkind", "wave_director");
    const std::string title_esc = escape_decl_str(doc.str_or("title", slug.c_str()));
    const std::string desc_esc  = escape_decl_str(doc.str_or("description", "Frontier AI Squadmate & Wave Director."));
    const std::string cat_esc   = escape_decl_str(doc.str_or("category", subkind == "squadmate" ? "Allies & Squadmates" : "Directors"));

    int files_written = 0;

    /* 1. Bot Squadmate Fallback Tuning Decl: decls/botdef/<slug>.decl (3-way CST merged) */
    std::string bot_rel = "decls/botdef/" + slug + ".decl";
    {
        const JVal *arm = doc.get("armorCustomization");
        double wear = std::clamp(arm ? arm->num_or("wearAmount", 0.28) : 0.28, 0.0, 1.0);
        char bbuf[1024];
        std::snprintf(bbuf, sizeof(bbuf),
            "{\n"
            "\t// Allied botDef fallback & AAS2 botplayer navigation tuning for '%s'\n"
            "\tedit = {\n"
            "\t\taccuracy = %.3f;\n"
            "\t\treactionTimeMS = %lld;\n"
            "\t\tleashDistance = %.1f;\n"
            "\t\tfollowDistance = %.1f;\n"
            "\t\treviveDownedAllies = %s;\n"
            "\t\tarmorWear = %.3f;\n"
            "\t}\n"
            "}\n",
            slug.c_str(),
            doc.num_or("accuracy", 0.74),
            static_cast<long long>(doc.int_or("reactionMs", 200)),
            doc.num_or("leashDistUnits", 640.0),
            doc.num_or("followDistUnits", 160.0),
            doc.bool_or("reviveDownedPlayer", true) ? "true" : "false",
            wear);
        if (!write_cooked_decl_merged(mod_dir, bot_rel, bbuf,
                                      "frontier.director.botdef_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 2. Arcade Scoring Multiplier & Medal Thresholds: decls/arcadescoring/<slug>.decl (3-way CST merged) */
    std::string score_rel = "decls/arcadescoring/" + slug + ".decl";
    {
        const JVal *sc = doc.get("arcadeScoring");
        char sbuf[1024];
        std::snprintf(sbuf, sizeof(sbuf),
            "{\n"
            "\t// Arcade horde scoring & medal thresholds for '%s'\n"
            "\tedit = {\n"
            "\t\tcomboDecayTimeSec = %.2f;\n"
            "\t\tmaxMultiplier = %lld;\n"
            "\t\theadShotBonus = %lld;\n"
            "\t\tgloryKillBonus = %lld;\n"
            "\t\twaveClearBonus = %lld;\n"
            "\t\tbronzeThreshold = %lld;\n"
            "\t\tsilverThreshold = %lld;\n"
            "\t\tgoldThreshold = %lld;\n"
            "\t\tslayerMedalThreshold = %lld;\n"
            "\t}\n"
            "}\n",
            slug.c_str(),
            sc ? sc->num_or("comboDecaySec", 4.5) : 4.5,
            static_cast<long long>(sc ? sc->int_or("maxMultiplier", 32) : 32),
            static_cast<long long>(sc ? sc->int_or("headShotBonus", 150) : 150),
            static_cast<long long>(sc ? sc->int_or("gloryKillBonus", 250) : 250),
            static_cast<long long>(sc ? sc->int_or("waveClearBonus", 1000) : 1000),
            static_cast<long long>(sc ? sc->int_or("bronzeScore", 15000) : 15000),
            static_cast<long long>(sc ? sc->int_or("silverScore", 35000) : 35000),
            static_cast<long long>(sc ? sc->int_or("goldScore", 65000) : 65000),
            static_cast<long long>(sc ? sc->int_or("slayerMedalScore", 100000) : 100000));
        if (!write_cooked_decl_merged(mod_dir, score_rel, sbuf,
                                      "frontier.director.arcadescoring_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 3. For squadmate placeable actors, emit explicit Toybox sedef */
    if (subkind == "squadmate") {
        char sed_buf[1024];
        std::snprintf(sed_buf, sizeof(sed_buf),
            "{\n"
            "\tedit = {\n"
            "\t\tdisplayName = \"%s\";\n"
            "\t\tcategory = \"%s\";\n"
            "\t\tspawnEntityDef = \"mods/%s/%s\";\n"
            "\t\trenderInfo = {\n"
            "\t\t\tsize = { x = 44.000; y = 44.000; z = 88.000; };\n"
            "\t\t\toffset = { x = 0.000; y = 0.000; z = 0.000; };\n"
            "\t\t};\n"
            "\t}\n"
            "}\n",
            title_esc.c_str(), cat_esc.c_str(), salt.c_str(), slug.c_str());
        if (!write_cooked_decl_merged(mod_dir, "decls/snapeditorentitydef/frontier_" + slug + ".decl",
                                      sed_buf, "frontier.director.sedef", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 4. Co-op safe scripts/<slug>_director.lua + .sourcemap.json */
    std::string lua_rel = "scripts/" + slug + "_director.lua";
    std::string sm_rel  = std::string(".studio/frontier/director/") + slug + "." + subkind + ".sourcemap.json";
    {
        LuaSourceMapBuilder sb;
        std::string lua_txt = build_director_lua(slug, salt, sidecar_rel, doc, sb);
        JVal sm_doc = sb.build_sourcemap_json(sidecar_rel, lua_rel, "director");
        if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "frontier.director.lua", diags)) {
            return 0;
        }
        ++files_written;
        if (!write_text_transactional(mod_dir, sm_rel, json_stringify(sm_doc, true),
                                      "frontier.director.sourcemap", diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 5. Primary placeable entityDef (type logic_node Wave Director OR TEAM_ONE squadmate actor) */
    std::string primary_rel = "entities/" + slug + ".decl";
    if (subkind == "squadmate") {
        std::string standin = normalize_enemy_standin(doc.str_or("standin", "zombie"));
        int64_t hp = std::max<int64_t>(50, doc.int_or("health", 450));
        char ebuf[1200];
        std::snprintf(ebuf, sizeof(ebuf),
            "{\n"
            "\ttype enemy\n"
            "\t// @df:frontier director subkind=squadmate team=TEAM_ONE slug=%s\n"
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
        if (!write_cooked_decl_merged(mod_dir, primary_rel, ebuf,
                                      "frontier.director.primary_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    } else {
        int eff_cap = std::clamp<int>(static_cast<int>(doc.int_or("maxConcurrentAI", 11)), 1, kSnapMapHardAICeiling);
        const JVal *draft = doc.get("betweenWaveDraft");
        bool draft_on = draft ? draft->bool_or("enabled", false) : false;

        char lbuf[2048];
        std::snprintf(lbuf, sizeof(lbuf),
            "{\n"
            "\ttype logic_node\n"
            "\t// @df:frontier director subkind=wave_director ceiling=12 slug=%s\n"
            "\tlabel \"%s\"\n"
            "\tdescription \"%s\"\n"
            "\tcategory \"%s\"\n"
            "\tinputs {\n"
            "\t\tStart \"Start Director\"\n"
            "\t\tPause \"Pause Waves\"\n"
            "\t\tNextWave \"Force Next Wave\"\n"
            "\t\tReset \"Reset Run\"\n"
            "\t}\n"
            "\toutputs {\n"
            "\t\tOnWaveStart \"On Wave Start\"\n"
            "\t\tOnWaveCleared \"On Wave Cleared\"\n"
            "\t\tOnBossSpawned \"On Boss Spawned\"\n"
            "\t\tOnVictory \"On Victory\"\n"
            "\t}\n"
            "\tproperties {\n"
            "\t\tstarting_wave {\n"
            "\t\t\ttype int\n"
            "\t\t\tdefault 1\n"
            "\t\t\tmin 1\n"
            "\t\t\tmax 100\n"
            "\t\t\tlabel \"Starting Wave\"\n"
            "\t\t}\n"
            "\t\tmax_concurrent_ai {\n"
            "\t\t\ttype int\n"
            "\t\t\tdefault %d\n"
            "\t\t\tmin 1\n"
            "\t\t\tmax 12\n"
            "\t\t\tlabel \"Max Concurrent AI\"\n"
            "\t\t}\n"
            "\t\troguelike_draft {\n"
            "\t\t\ttype bool\n"
            "\t\t\tdefault %s\n"
            "\t\t\tlabel \"Enable Between-Wave Draft\"\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            slug.c_str(), title_esc.c_str(), desc_esc.c_str(), cat_esc.c_str(),
            eff_cap, draft_on ? "true" : "false");
        if (!write_cooked_decl_merged(mod_dir, primary_rel, lbuf,
                                      "frontier.director.primary_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "director", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), subkind.c_str(), _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), primary_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path),
                  (subkind == "squadmate" ? bot_rel : score_rel).c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_a */
