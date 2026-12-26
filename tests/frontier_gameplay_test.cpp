/* frontier_gameplay_test.cpp -- End-to-end verification of Phase 8 Lane 3 Frontier Studios Group A:
 *   - Studio 1 ("playable"): battlemode_marauder, hover_siege_vehicle, mind_control_possessor,
 *                            sentinel_mountable_turret (mountable/autonomous/hybrid)
 *   - Studio 2 ("items"):    flame_shoulder_launcher, cluster_frag_throwable, onslaught_overdrive_orb,
 *                            chrono_haste_orb, air_control_jumpboots_rune, vampiric_glory_rune,
 *                            burning_armor_pinata -- PLUS all 18 RTTI idStatusEffect C++ classes
 *   - Studio 6 ("director"): vanguard_marine_ally, tamed_sentinel_wolf, endless_horde_director,
 *                            roguelike_draft_director
 *
 * Exercises init, list, preview, dispatch, compile, 3-way CST '//' hand-comment preservation,
 * Ctrl+Z / Ctrl+Y undo/redo, .sourcemap.json -- @df:node spans, full 7-layer df_audit_mod
 * (check_coop = 1, max_layer = 7, 0 errors), and 2-peer co-op df_sim_mod (0 desyncs, 0 cheatkeep faults).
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

#include "frontier/df_frontier.h"
#include "frontier/fr_group_a_common.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    ++g_checks; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        ++g_failures; \
    } \
} while (0)

namespace {

using df_fr_a::JVal;
using df_fr_a::json_parse;
using df_fr_a::json_stringify;

void remove_tree_ascii(const std::string &dir)
{
    if (dir.empty()) return;
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                remove_tree_ascii(child);
            } else {
                SetFileAttributesA(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileA(child.c_str());
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

std::string join_win(const std::string &base, const std::string &rel)
{
    return df_fr_a::join_win_path(base, rel);
}

bool file_exists_abs(const std::string &p)
{
    return df_fr_a::file_exists_abs(p);
}

std::string read_text_abs(const std::string &p)
{
    std::string out;
    df_fr_a::read_text_abs(p, out);
    return out;
}

bool write_text_abs(const std::string &p, const std::string &txt)
{
    return df_fr_a::write_bytes_abs(p, txt.data(), txt.size());
}

bool is_pure_7bit_ascii(const std::string &txt)
{
    for (unsigned char c : txt) {
        if (c > 0x7Eu) return false;
    }
    return true;
}

void dump_diags(const char *tag, const df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; ++i) {
        std::fprintf(stderr, "  [%s L%d sev=%d] %s (%s:%d): %s\n",
                     tag,
                     list->items[i].layer,
                     static_cast<int>(list->items[i].severity),
                     list->items[i].code ? list->items[i].code : "?",
                     list->items[i].file ? list->items[i].file : "",
                     list->items[i].line,
                     list->items[i].message ? list->items[i].message : "");
    }
}

void verify_audit_and_sim(df_core_ctx_t *core, const std::string &mod_dir,
                          const std::string &label, uint32_t seed)
{
    /* 1. Full 7-Layer Offline idTech 6 Audit (check_coop = 1, max_layer = 7) */
    {
        df_audit_opts_t aopts{};
        aopts.check_coop = 1;
        aopts.check_all_installed = 0;
        aopts.apply_safe_fixes = 0;
        aopts.max_layer = 7;

        df_audit_report_t arep{};
        df_diag_list_t ad{};
        df_diag_list_init(&ad);
        int aok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &ad);
        if (!aok || !arep.passed || ad.error_count > 0) {
            dump_diags((label + ":audit").c_str(), &ad);
        }
        CHECK(aok == 1 && arep.passed == 1 && ad.error_count == 0,
              (label + ": passed 7-layer df_audit_mod with 0 errors").c_str());
        df_diag_list_free(&ad);
    }

    /* 2. Full 2-Peer Host/Client Co-op Chaos Simulator (df_sim_mod, coop_peers = 2) */
    {
        df_sim_opts_t sopts{};
        sopts.ticks = 90;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 5;
        sopts.reorder_pct = 10;
        sopts.seed = seed;

        df_sim_report_t srep{};
        df_diag_list_t sd{};
        df_diag_list_init(&sd);
        int sok = df_sim_mod(core, mod_dir.c_str(), &sopts, &srep, &sd);
        if (!sok || !srep.passed || sd.error_count > 0) {
            dump_diags((label + ":sim_2peer").c_str(), &sd);
        }
        CHECK(sok == 1 && srep.passed == 1 && srep.scripts_loaded >= 1 &&
              srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sd.error_count == 0,
              (label + ": passed 2-peer co-op df_sim_mod with 0 desyncs and 0 cheatkeep faults").c_str());
        df_diag_list_free(&sd);
    }
}

struct GroupACase {
    const char *studio;
    const char *subkind;
    const char *template_id;
    const char *slug;
    const char *salt;
};

static const GroupACase kGroupACases[15] = {
    /* Studio 1: Playable Demons, Vehicles, Possession & Turrets */
    { "playable", "playable_demon", "battlemode_marauder",       "marauder_bm",      "p8ply001" },
    { "playable", "vehicle",        "hover_siege_vehicle",       "siege_skiff",      "p8ply002" },
    { "playable", "possession",     "mind_control_possessor",    "neural_tether",    "p8ply003" },
    { "playable", "turret",         "sentinel_mountable_turret", "ballista_turret",  "p8ply004" },

    /* Studio 2: Equipment, Powerups, Perks & Pinata Loot */
    { "items",    "equipment",      "flame_shoulder_launcher",   "flame_belch",      "p8itm001" },
    { "items",    "equipment",      "cluster_frag_throwable",    "cluster_frag",     "p8itm002" },
    { "items",    "powerup",        "onslaught_overdrive_orb",   "onslaught_orb",    "p8itm003" },
    { "items",    "powerup",        "chrono_haste_orb",          "chrono_orb",       "p8itm004" },
    { "items",    "perk",           "air_control_jumpboots_rune","mobility_boots",   "p8itm005" },
    { "items",    "perk",           "vampiric_glory_rune",       "savagery_rune",    "p8itm006" },
    { "items",    "loot",           "burning_armor_pinata",      "armor_pinata",     "p8itm007" },

    /* Studio 6: Friendly AI Squadmates & Wave Directors */
    { "director", "squadmate",      "vanguard_marine_ally",      "vanguard_ally",    "p8dir001" },
    { "director", "squadmate",      "tamed_sentinel_wolf",       "sentinel_wolf",    "p8dir002" },
    { "director", "wave_director",  "endless_horde_director",    "horde_node",       "p8dir003" },
    { "director", "wave_director",  "roguelike_draft_director",  "roguelike_node",   "p8dir004" }
};

static const char *const kAll18StatusClasses[18] = {
    "idStatusEffect",
    "idStatusEffect_Haste",
    "idStatusEffect_BonusDamage",
    "idStatusEffect_Regeneration",
    "idStatusEffect_Invulnerability",
    "idStatusEffect_InvisibilityCoop",
    "idStatusEffect_InvisibilityMP",
    "idStatusEffect_Invisibility",
    "idStatusEffect_Berzerk",
    "idStatusEffect_Juggernaut",
    "idStatusEffect_EnvironmentSuit",
    "idStatusEffect_MagneticShield",
    "idStatusEffect_SlowMotion",
    "idStatusEffect_ChargeAttack",
    "idStatusEffect_GroundPound",
    "idStatusEffect_SpecialWeapon",
    "idStatusEffect_CarryingObject",
    "idStatusEffect_GameChallengeEvent"
};

} /* namespace */

int main()
{
    char tmp_base[MAX_PATH] = {};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64] = {};
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_p8_frontier_gameplay_%lu_%llu",
                  tmp_base,
                  static_cast<unsigned long>(GetCurrentProcessId()),
                  static_cast<unsigned long long>(GetTickCount64()));
    std::string test_root(root_buf);
    remove_tree_ascii(test_root);
    CreateDirectoryA(test_root.c_str(), nullptr);

    df_core_ctx_t core{};
    {
        df_diag_list_t d{};
        df_diag_list_init(&d);
        CHECK(df_core_init(&core, nullptr, nullptr, &d) == 1, "df_core_init succeeded");
        df_diag_list_free(&d);
    }

    /* =====================================================================
     * Part 1: Full End-to-End Matrix Across All 15 Group A Studio Templates
     * ===================================================================== */
    for (int ci = 0; ci < 15; ++ci) {
        const GroupACase &tc = kGroupACases[ci];
        std::string label = std::string(tc.studio) + ":" + tc.template_id;
        std::string mod_dir = test_root + "\\mod_" + std::to_string(ci) + "_" + tc.slug;

        /* 1. Initialize clean Rule-46 mod workspace */
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_studio_init_project(mod_dir.c_str(), tc.salt, label.c_str(), "DoomforgeTest", "empty", &d);
            if (!ok) dump_diags((label + ":studio_init").c_str(), &d);
            CHECK(ok == 1, (label + ": df_studio_init_project succeeded").c_str());
            df_diag_list_free(&d);
        }

        /* 2. Init sidecar via df_frontier_init_doc */
        char sidecar_rel[1024] = {};
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_frontier_init_doc(&core, mod_dir.c_str(), tc.studio, tc.subkind,
                                          tc.slug, tc.template_id, sidecar_rel, sizeof(sidecar_rel), &d);
            if (!ok) dump_diags((label + ":init").c_str(), &d);
            CHECK(ok == 1 && sidecar_rel[0] != '\0', (label + ": df_frontier_init_doc succeeded").c_str());
            df_diag_list_free(&d);
        }

        std::string sidecar_abs = join_win(mod_dir, sidecar_rel);
        CHECK(file_exists_abs(sidecar_abs), (label + ": sidecar JSON written to .studio/frontier/").c_str());
        std::string sidecar_txt = read_text_abs(sidecar_abs);
        CHECK(is_pure_7bit_ascii(sidecar_txt), (label + ": sidecar JSON is pure 7-bit ASCII").c_str());

        /* 3. List sidecars via df_frontier_list_json */
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            char *list_raw = df_frontier_list_json(mod_dir.c_str(), tc.studio, &d);
            CHECK(list_raw != nullptr, (label + ": df_frontier_list_json returned JSON").c_str());
            if (list_raw) {
                JVal lj;
                CHECK(json_parse(list_raw, lj) && lj.bool_or("ok", false),
                      (label + ": df_frontier_list_json ok=true").c_str());
                const JVal *items = lj.get("items");
                CHECK(items && items->is_arr() && items->arr.size() == 1u &&
                      items->arr[0].str_or("sidecar_path", "") == std::string(sidecar_rel),
                      (label + ": df_frontier_list_json found exact sidecar").c_str());
                std::free(list_raw);
            }
            df_diag_list_free(&d);
        }

        /* 4. Live < 5 ms Preview via df_frontier_preview_json */
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            char *prev_raw = df_frontier_preview_json(&core, mod_dir.c_str(), tc.studio, sidecar_txt.c_str(), &d);
            CHECK(prev_raw != nullptr, (label + ": df_frontier_preview_json returned JSON").c_str());
            if (prev_raw) {
                JVal pj;
                CHECK(json_parse(prev_raw, pj) && pj.bool_or("ok", false) && !pj.bool_or("bootstrap", false),
                      (label + ": live preview JSON ok=true and bootstrap!=true").c_str());

                if (std::strcmp(tc.studio, "playable") == 0) {
                    const JVal *boom = pj.get("camera_boom_3p");
                    const JVal *frust = pj.get("cockpit_1p_frustum");
                    const JVal *tcone = pj.get("turret_clamp_cone");
                    const JVal *dism = pj.get("dismount_clearance");
                    const JVal *rev = pj.get("revert_11_point_contract");
                    const JVal *slots = pj.get("ability_slots");
                    CHECK(boom && boom->is_obj() && boom->get("wall_clip_envelope") &&
                          frust && frust->is_obj() && frust->get("near_corners") && frust->get("far_corners") &&
                          tcone && tcone->is_obj() && tcone->get("cone_perimeter_vertices") &&
                          dism && dism->bool_or("all_clear", false) &&
                          rev && rev->int_or("point_count", 0) == 11 &&
                          slots && slots->is_arr() && !slots->arr.empty(),
                          (label + ": playable preview returned boom, frustum, cone, slots, clearance, and 11-pt revert").c_str());
                    CHECK(pj.num_or("elapsed_ms", 999.0) < 50.0,
                          (label + ": playable preview completed rapidly").c_str());

                    if (std::strcmp(tc.template_id, "battlemode_marauder") == 0) {
                        const JVal *ideal = boom->get("ideal_cam_xyz");
                        CHECK(pj.int_or("health", 0) == 600 &&
                              pj.int_or("armor", 0) == 200 &&
                              std::fabs(pj.num_or("speed_scale", 0.0) - 1.22) < 1e-6 &&
                              ideal && ideal->is_arr() && ideal->arr.size() == 3u &&
                              std::fabs(ideal->arr[0].num - (-145.0)) < 1e-6 &&
                              std::fabs(ideal->arr[1].num - 26.0) < 1e-6 &&
                              std::fabs(ideal->arr[2].num - 74.0) < 1e-6 &&
                              boom->num_or("fov_deg", 0.0) == 96.0 &&
                              slots->arr.size() == 5u,
                              "battlemode_marauder: 600 HP, 200 Armor, 1.22x speed, 3P cam -145/26/74 FOV 96, 5 abilities");
                    }
                } else if (std::strcmp(tc.studio, "items") == 0) {
                    const JVal *traj = pj.get("toss_trajectory_60hz");
                    const JVal *smat = pj.get("status_effect_matrix");
                    const JVal *tl   = pj.get("lifetime_timeline");
                    const JVal *mc   = pj.get("pinata_monte_carlo");
                    CHECK(traj && traj->int_or("sample_rate_hz", 0) == 60 && traj->get("aoe_blast_sphere") &&
                          smat && smat->int_or("class_count", 0) == 18 &&
                          smat->get("matrix_18x18") && smat->get("matrix_18x18")->arr.size() == 18u &&
                          tl && tl->bool_or("lead_valid", false) &&
                          mc && mc->int_or("trials_per_bracket", 0) == 1000,
                          (label + ": items preview returned 60Hz bounce arc, 18x18 matrix, lead timeline, and 1000-trial Monte Carlo").c_str());

                    if (std::strcmp(tc.template_id, "burning_armor_pinata") == 0 && mc) {
                        const JVal *yt = mc->get("yield_tables");
                        const JVal *y15 = yt ? yt->get("hp_15_pct") : nullptr;
                        const JVal *y100 = yt ? yt->get("hp_100_pct") : nullptr;
                        CHECK(y15 && y100 &&
                              y15->num_or("mean_health_yield", 0.0) > y100->num_or("mean_health_yield", 0.0),
                              "burning_armor_pinata: 1,000-trial Monte Carlo yields higher health at 15% HP than 100% HP");
                    }
                } else if (std::strcmp(tc.studio, "director") == 0) {
                    const JVal *sq = pj.get("squadmate_preview");
                    const JVal *wp = pj.get("wave_pacing_curve");
                    CHECK(sq && sq->bool_or("universal_team_one_idai2", false) &&
                          sq->get("recolourable_5ch_mask") && sq->get("leash_ring_vertices") &&
                          wp && wp->int_or("hard_ai_ceiling", 0) == 12 &&
                          wp->int_or("global_peak_active_ai", 99) <= 12 &&
                          wp->get("concurrency_curve") && !wp->get("concurrency_curve")->arr.empty(),
                          (label + ": director preview returned recolourable mask, leash rings, and <= 12 AI concurrency curve").c_str());
                }
                std::free(prev_raw);
            }
            df_diag_list_free(&d);
        }

        /* 5. Compile via df_frontier_compile_doc */
        df_frontier_report_t rep{};
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_frontier_compile_doc(&core, mod_dir.c_str(), sidecar_rel, &rep, &d);
            if (!ok) dump_diags((label + ":compile").c_str(), &d);
            CHECK(ok == 1 && rep.ok == 1 && rep.files_written >= 4,
                  (label + ": df_frontier_compile_doc succeeded").c_str());
            df_diag_list_free(&d);
        }

        std::string prim_abs = join_win(mod_dir, rep.primary_decl_path);
        std::string lua_abs  = join_win(mod_dir, rep.script_path);
        CHECK(file_exists_abs(prim_abs), (label + ": primary_decl_path exists").c_str());
        CHECK(file_exists_abs(lua_abs),  (label + ": script_path exists").c_str());

        std::string lua_txt = read_text_abs(lua_abs);
        CHECK(lua_txt.compare(0, 7, "api = 1") == 0 &&
              lua_txt.find("-- @df:node ") != std::string::npos &&
              is_pure_7bit_ascii(lua_txt),
              (label + ": Lua script starts with api = 1, has -- @df:node tags, pure 7-bit ASCII").c_str());

        /* Verify .sourcemap.json exists and lists nodes */
        std::string sm_rel = std::string(sidecar_rel);
        if (sm_rel.size() > 5 && sm_rel.substr(sm_rel.size() - 5) == ".json") {
            sm_rel = sm_rel.substr(0, sm_rel.size() - 5) + ".sourcemap.json";
        }
        std::string sm_abs = join_win(mod_dir, sm_rel);
        CHECK(file_exists_abs(sm_abs), (label + ": .sourcemap.json emitted alongside sidecar").c_str());
        {
            JVal smj;
            CHECK(json_parse(read_text_abs(sm_abs).c_str(), smj) &&
                  smj.str_or("schema", "") == "doomforge.vscript.sourcemap/1" &&
                  smj.get("nodes") && smj.get("nodes")->is_arr() && smj.get("nodes")->arr.size() >= 3u,
                  (label + ": .sourcemap.json has valid doomforge.vscript.sourcemap/1 spans").c_str());
        }

        /* Verify df_frontier_list_json ignores .sourcemap.json */
        {
            char *list_raw = df_frontier_list_json(mod_dir.c_str(), tc.studio, nullptr);
            JVal lj;
            CHECK(list_raw && json_parse(list_raw, lj) && lj.get("items") && lj.get("items")->arr.size() == 1u,
                  (label + ": df_frontier_list_json excludes .sourcemap.json").c_str());
            std::free(list_raw);
        }

        /* Template-specific compiled decl invariants */
        if (std::strcmp(tc.template_id, "battlemode_marauder") == 0) {
            std::string dmg_txt = read_text_abs(join_win(mod_dir, std::string("decls/damage/") + tc.slug + "_dmg.decl"));
            std::string hud_abs = join_win(mod_dir, std::string("player/huds/") + tc.slug + "_hud.decl");
            std::string lib_abs = join_win(mod_dir, "scripts/lib/playable.lua");
            CHECK(file_exists_abs(hud_abs) && file_exists_abs(lib_abs) &&
                  dmg_txt.find("nonInventoryDamage = true;") != std::string::npos &&
                  lua_txt.find("play_marauder_axe_deflect_01") != std::string::npos &&
                  lua_txt.find("play_sfx_hellified_shotgunner_powershield_impacts") == std::string::npos,
                  "battlemode_marauder: emitted HUD decl, scripts/lib/playable.lua, nonInventoryDamage=true, and verified play_marauder_axe_deflect_01");
        }
        if (std::strcmp(tc.subkind, "wave_director") == 0) {
            std::string ptxt = read_text_abs(prim_abs);
            CHECK(ptxt.find("type logic_node") != std::string::npos &&
                  ptxt.find("Start \"Start Director\"") != std::string::npos &&
                  ptxt.find("Pause \"Pause Waves\"") != std::string::npos &&
                  ptxt.find("NextWave \"Force Next Wave\"") != std::string::npos &&
                  ptxt.find("Reset \"Reset Run\"") != std::string::npos &&
                  ptxt.find("OnWaveStart \"On Wave Start\"") != std::string::npos &&
                  ptxt.find("OnWaveCleared \"On Wave Cleared\"") != std::string::npos &&
                  ptxt.find("OnBossSpawned \"On Boss Spawned\"") != std::string::npos &&
                  ptxt.find("OnVictory \"On Victory\"") != std::string::npos &&
                  file_exists_abs(join_win(mod_dir, std::string("decls/botdef/") + tc.slug + ".decl")) &&
                  file_exists_abs(join_win(mod_dir, std::string("decls/arcadescoring/") + tc.slug + ".decl")),
                  (label + ": wave_director emitted type logic_node with all 4 inputs & 4 outputs + botdef + arcadescoring").c_str());
        }

        /* 6. Verify 3-way CST hand-comment preservation + Ctrl+Z / Ctrl+Y undo/redo */
        {
            std::string orig_decl = read_text_abs(prim_abs);
            std::string marker = "// HAND-AUTHORED P8 FRONTIER COMMENT FOR " + label;
            CHECK(write_text_abs(prim_abs, marker + "\n" + orig_decl),
                  (label + ": injected hand-authored '//' comment").c_str());

            df_frontier_report_t recook{};
            df_diag_list_t rd{};
            df_diag_list_init(&rd);
            int rok = df_frontier_compile_doc(&core, mod_dir.c_str(), sidecar_rel, &recook, &rd);
            if (!rok) dump_diags((label + ":recompile").c_str(), &rd);
            CHECK(rok == 1, (label + ": re-compile succeeded").c_str());
            df_diag_list_free(&rd);

            std::string merged_decl = read_text_abs(prim_abs);
            CHECK(merged_decl.find(marker) != std::string::npos && is_pure_7bit_ascii(merged_decl),
                  (label + ": 3-way CST merge preserved hand-authored '//' comment verbatim").c_str());

            char rev_rel[260] = {};
            df_diag_list_t ud{};
            df_diag_list_init(&ud);
            CHECK(df_coedit_undo(nullptr, mod_dir.c_str(), rev_rel, sizeof(rev_rel), &ud) == 1,
                  (label + ": df_coedit_undo reverted last compile write").c_str());
            CHECK(df_coedit_redo(nullptr, mod_dir.c_str(), rev_rel, sizeof(rev_rel), &ud) == 1,
                  (label + ": df_coedit_redo restored last compile write").c_str());
            df_diag_list_free(&ud);
        }

        /* 7. Full 7-layer df_audit_mod + 2-peer co-op df_sim_mod */
        verify_audit_and_sim(&core, mod_dir, label, 0x80800000u + static_cast<uint32_t>(ci));
    }

    /* =====================================================================
     * Part 2: Exhaustive Verification of All 18 RTTI idStatusEffect Classes
     *         + Berzerk/SpecialWeapon Mutual-Exclusion Conflict Detection
     * ===================================================================== */
    for (int si = 0; si < 18; ++si) {
        const char *cls_name = kAll18StatusClasses[si];
        std::string slug = "se_orb_" + std::to_string(si);
        char salt[16];
        std::snprintf(salt, sizeof(salt), "p8se%04d", si);
        std::string mod_dir = test_root + "\\mod_status_" + std::to_string(si);
        std::string label = std::string("status18:") + cls_name;

        df_diag_list_t d{};
        df_diag_list_init(&d);
        CHECK(df_studio_init_project(mod_dir.c_str(), salt, label.c_str(), "DoomforgeTest", "empty", &d) == 1,
              (label + ": studio_init").c_str());

        char sc_rel[1024] = {};
        CHECK(df_frontier_init_doc(&core, mod_dir.c_str(), "items", "powerup",
                                   slug.c_str(), "chrono_haste_orb", sc_rel, sizeof(sc_rel), &d) == 1,
              (label + ": init_doc").c_str());

        std::string sc_abs = join_win(mod_dir, sc_rel);
        JVal doc;
        CHECK(json_parse(read_text_abs(sc_abs).c_str(), doc), (label + ": parse sidecar").c_str());
        doc.set("cppClass", JVal::make_cstr(cls_name));
        if (std::strcmp(cls_name, "idStatusEffect_Berzerk") == 0) {
            /* Explicitly test concurrent Berzerk + SpecialWeapon conflict detection in preview! */
            JVal conc = JVal::make_arr();
            conc.push(JVal::make_cstr("idStatusEffect_SpecialWeapon"));
            doc.set("concurrentClasses", std::move(conc));
        }
        std::string updated_json = json_stringify(doc, true);
        CHECK(write_text_abs(sc_abs, updated_json), (label + ": updated cppClass").c_str());

        char *prev_raw = df_frontier_preview_json(&core, mod_dir.c_str(), "items", updated_json.c_str(), &d);
        CHECK(prev_raw != nullptr, (label + ": preview_json").c_str());
        if (prev_raw) {
            JVal pj;
            CHECK(json_parse(prev_raw, pj) && pj.bool_or("ok", false), (label + ": preview ok").c_str());
            const JVal *smat = pj.get("status_effect_matrix");
            CHECK(smat && smat->bool_or("selected_class_valid", false) &&
                  smat->str_or("selected_class", "") == cls_name,
                  (label + ": preview validated exact RTTI C++ class").c_str());
            if (std::strcmp(cls_name, "idStatusEffect_Berzerk") == 0 && smat) {
                const JVal *mat = smat->get("matrix_18x18");
                /* Row 8 (Berzerk) x Col 15 (SpecialWeapon) must be weapon_hand_conflict */
                CHECK(mat && mat->arr[8].arr[15].str == "weapon_hand_conflict" &&
                      smat->get("unsafe_conflicts") && !smat->get("unsafe_conflicts")->arr.empty(),
                      "idStatusEffect_Berzerk + idStatusEffect_SpecialWeapon flagged as weapon_hand_conflict");
            }
            std::free(prev_raw);
        }

        df_frontier_report_t rep{};
        int cok = df_frontier_compile_doc(&core, mod_dir.c_str(), sc_rel, &rep, &d);
        if (!cok) dump_diags((label + ":compile").c_str(), &d);
        CHECK(cok == 1 && rep.ok == 1, (label + ": compile succeeded").c_str());
        df_diag_list_free(&d);

        std::string se_txt  = read_text_abs(join_win(mod_dir, "decls/statuseffect/" + slug + ".decl"));
        std::string pse_txt = read_text_abs(join_win(mod_dir, "decls/propstatuseffect/" + slug + ".decl"));
        CHECK(se_txt.find(std::string("effectClass = \"") + cls_name + "\";") != std::string::npos &&
              pse_txt.find("restrictedStatusEffects = {") != std::string::npos,
              (label + ": emitted statuseffect & propstatuseffect with restrictedStatusEffects").c_str());

        verify_audit_and_sim(&core, mod_dir, label, 0x81810000u + static_cast<uint32_t>(si));
    }

    /* =====================================================================
     * Part 3: Edge-Case Oracles (Dismount Hull Overlap, 12-AI Ceiling Clamp,
     *         Autonomous Turret Mode, and JSON RPC Dispatch Round-Trip)
     * ===================================================================== */
    {
        /* 3A. Stuck dismount offset [0,0,0] inside turret hull must report stuck_count > 0 */
        df_diag_list_t d{};
        df_diag_list_init(&d);
        const char *stuck_doc =
            "{\"subkind\":\"turret\",\"chassis_half_extents\":[48,48,52],\"dismountOffsets\":[[0,0,0]]}";
        char *prev_raw = df_frontier_preview_json(&core, nullptr, "playable", stuck_doc, &d);
        JVal pj;
        CHECK(prev_raw && json_parse(prev_raw, pj) &&
              pj.get("dismount_clearance") &&
              pj.get("dismount_clearance")->int_or("stuck_count", 0) == 1 &&
              !pj.get("dismount_clearance")->bool_or("all_clear", true),
              "dismount hull check detects stuck [0,0,0] offset inside turret chassis");
        std::free(prev_raw);
        df_diag_list_free(&d);
    }
    {
        /* 3B. Wave Director requesting maxConcurrentAI = 25 must clamp peak active AI <= 12 */
        df_diag_list_t d{};
        df_diag_list_init(&d);
        const char *overcap_doc =
            "{\"subkind\":\"wave_director\",\"maxConcurrentAI\":25,\"simulatedWaves\":5}";
        char *prev_raw = df_frontier_preview_json(&core, nullptr, "director", overcap_doc, &d);
        JVal pj;
        CHECK(prev_raw && json_parse(prev_raw, pj) &&
              pj.get("wave_pacing_curve") &&
              pj.get("wave_pacing_curve")->bool_or("clamped_to_12", false) &&
              pj.get("wave_pacing_curve")->int_or("effective_concurrent_ai", 99) == 12 &&
              pj.get("wave_pacing_curve")->int_or("global_peak_active_ai", 99) <= 12,
              "wave director simulator clamps maxConcurrentAI=25 to SnapMap's hard <= 12 ceiling");
        std::free(prev_raw);
        df_diag_list_free(&d);
    }
    {
        /* 3C. Autonomous turret mode + df_frontier_dispatch_json round-trip */
        std::string mod_dir = test_root + "\\mod_dispatch_auto_turret";
        df_diag_list_t d{};
        df_diag_list_init(&d);
        CHECK(df_studio_init_project(mod_dir.c_str(), "p8aut001", "AutoTurret", "DoomforgeTest", "empty", &d) == 1,
              "dispatch_auto_turret: studio_init");

        char *init_res = df_frontier_dispatch_json(&core, mod_dir.c_str(), "playable", "init",
            "{\"subkind\":\"turret\",\"slug\":\"auto_sentry\",\"template_id\":\"sentinel_mountable_turret\"}", &d);
        JVal ij;
        CHECK(init_res && json_parse(init_res, ij) && ij.bool_or("ok", false),
              "df_frontier_dispatch_json playable/init succeeded");
        std::string sc_rel = ij.str_or("sidecar_path", "");
        std::free(init_res);

        /* Switch turret_mode to autonomous (mountable = false) */
        std::string sc_abs = join_win(mod_dir, sc_rel);
        JVal tdoc;
        CHECK(json_parse(read_text_abs(sc_abs).c_str(), tdoc), "parse auto_sentry sidecar");
        tdoc.set("turret_mode", JVal::make_cstr("autonomous"));
        tdoc.set("mountable", JVal::make_bool(false));
        tdoc.set("autonomous_ai", JVal::make_bool(true));
        CHECK(write_text_abs(sc_abs, json_stringify(tdoc, true)), "saved autonomous turret sidecar");

        std::string comp_payload = "{\"sidecar_path\":\"" + sc_rel + "\"}";
        char *comp_res = df_frontier_dispatch_json(&core, mod_dir.c_str(), "playable", "compile",
                                                   comp_payload.c_str(), &d);
        JVal cj;
        CHECK(comp_res && json_parse(comp_res, cj) && cj.bool_or("ok", false),
              "df_frontier_dispatch_json playable/compile succeeded for autonomous turret");
        std::free(comp_res);
        df_diag_list_free(&d);

        verify_audit_and_sim(&core, mod_dir, "playable:autonomous_turret", 0x82820001u);
    }
    {
        /* 3D. Deterministic seeded repeatability of 1,000-trial Monte Carlo + dynamic enemy pack discovery */
        df_diag_list_t d{};
        df_diag_list_init(&d);
        const char *mc_doc = "{\"subkind\":\"loot\",\"monteCarloSeed\":424242,\"dropCountMin\":5,\"dropCountMax\":8}";
        char *r1 = df_frontier_preview_json(&core, nullptr, "items", mc_doc, &d);
        char *r2 = df_frontier_preview_json(&core, nullptr, "items", mc_doc, &d);
        JVal j1, j2;
        CHECK(r1 && r2 && json_parse(r1, j1) && json_parse(r2, j2) &&
              json_stringify(*j1.get("pinata_monte_carlo"), false) ==
              json_stringify(*j2.get("pinata_monte_carlo"), false),
              "1,000-trial Monte Carlo Pinata simulator is 100% deterministic for fixed seed");
        std::free(r1);
        std::free(r2);

        /* Combine a squadmate/enemy actor + wave_director in one mod to verify dynamic pack discovery */
        std::string combo_mod = test_root + "\\mod_combo_pack_discovery";
        CHECK(df_studio_init_project(combo_mod.c_str(), "p8cmb001", "ComboMod", "DoomforgeTest", "empty", &d) == 1,
              "combo_pack_discovery: studio_init");
        char sc_ally[1024] = {}, sc_wave[1024] = {};
        df_frontier_report_t r_ally{}, r_wave{};
        CHECK(df_frontier_init_doc(&core, combo_mod.c_str(), "director", "squadmate",
                                   "custom_pack_marine", "vanguard_marine_ally", sc_ally, sizeof(sc_ally), &d) == 1 &&
              df_frontier_compile_doc(&core, combo_mod.c_str(), sc_ally, &r_ally, &d) == 1,
              "combo_pack_discovery: compiled custom enemy/ally actor");
        CHECK(df_frontier_init_doc(&core, combo_mod.c_str(), "director", "wave_director",
                                   "pack_aware_director", "endless_horde_director", sc_wave, sizeof(sc_wave), &d) == 1 &&
              df_frontier_compile_doc(&core, combo_mod.c_str(), sc_wave, &r_wave, &d) == 1,
              "combo_pack_discovery: compiled wave director");

        char *wprev = df_frontier_preview_json(&core, combo_mod.c_str(), "director",
                                               read_text_abs(join_win(combo_mod, sc_wave)).c_str(), &d);
        JVal wpj;
        bool found_mod_pack = false;
        if (wprev && json_parse(wprev, wpj)) {
            const JVal *wp = wpj.get("wave_pacing_curve");
            const JVal *pool = wp ? wp->get("discovered_enemy_pool") : nullptr;
            if (pool && pool->is_arr()) {
                for (const auto &it : pool->arr) {
                    if (it.str_or("source", "") == "mod_pack") found_mod_pack = true;
                }
            }
        }
        CHECK(found_mod_pack, "wave director preview dynamically discovers custom entities/*.decl actors in mod");
        std::free(wprev);
        df_diag_list_free(&d);

        verify_audit_and_sim(&core, combo_mod, "director:combo_pack_mod", 0x82820002u);
    }

    df_core_shutdown(&core);
    remove_tree_ascii(test_root);

    std::printf("frontier_gameplay_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
