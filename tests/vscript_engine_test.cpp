/* vscript_engine_test.cpp -- End-to-end unit tests for Doomforge Phase 6 Lane 1:
 *   1. 784+ Engine API + 16 SDK Kit + Structural Visual Node Catalog & < 2 ms warm cache.
 *   2. Logic Graph port-type, exec-cycle, co-op realm, cheatkeep, and hand-authored guards.
 *   3. Logic Graph (+ Custom SnapMap Tile CST merge + auto_host_guard + Custom Lua),
 *      AI/Boss State Machine, and Multi-Track Timeline (numFrames - 2 clamp + comment preservation)
 *      producing a complete Rule-46 mod passing 7-layer df_audit_mod AND 2-peer df_sim_mod.
 *   4. Read-only Lua visual inspection on generated, hand-authored, and installed mods
 *      (eternal-demons / cod-waw-weapons when present).
 *   5. 3D Spatial Gizmo CST round-trip across all 5 gizmo kinds + undo.journal restoration.
 *
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "vscript/df_vscript.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "cli/cli_internal.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    if (!dir || !dir[0]) return;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            char child[1200];
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static std::string read_file_str(const std::string &p)
{
    unsigned char *b = nullptr;
    size_t n = 0;
    if (!df_cli_read_file(p.c_str(), &b, &n) || !b) return std::string();
    std::string s((const char *)b, n);
    free(b);
    return s;
}

static bool write_file_str(const std::string &p, const std::string &s)
{
    df_cli_ensure_parent_dir(p.c_str());
    return df_cli_write_bytes(p.c_str(), (const unsigned char *)s.data(), s.size()) != 0;
}

static bool diags_have_code(const df_diag_list_t *d, const char *code)
{
    if (!d || !code) return false;
    for (size_t i = 0; i < d->count; i++) {
        if (d->items[i].code && strcmp(d->items[i].code, code) == 0) return true;
    }
    return false;
}

static double perf_ms()
{
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER t;
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * 1000.0 / (double)freq.QuadPart;
}

/* ---------------- 1. Catalog Verification ---------------- */

static void test_catalog()
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    char *raw = df_vscript_catalog_query_json(nullptr, nullptr, nullptr, nullptr, &diags);
    CHECK(raw != nullptr, "catalog query returned JSON");
    df_jval_t *doc = raw ? df_json_parse(raw, strlen(raw), nullptr, 0) : nullptr;
    CHECK(doc != nullptr && df_json_bool(doc, "ok", 0) == 1, "catalog JSON parsed with ok=true");

    CHECK(strcmp(df_json_str(doc, "source", ""), "third_party") == 0,
          "catalog loaded from third_party/snapmap_format");
    CHECK(df_json_i64(doc, "engine_api_files", 0) == 49, "parsed all 49 sdk/api JSON files");
    CHECK(df_json_i64(doc, "engine_api_nodes", 0) >= 784, "loaded >= 784 engine Lua API nodes");
    CHECK(df_json_i64(doc, "sdk_kits", 0) == 18, "loaded all 18 SDK kits from kit_types.json");
    CHECK(df_json_i64(doc, "total_nodes", 0) >= 950, "catalog includes API + 18 kits + structural nodes");

    const std::set<std::string> valid_tones = {
        "rust", "violet", "blue", "module", "teal", "green", "gold"
    };
    const std::set<std::string> valid_pin_types = {
        "exec", "entity", "player", "vec3", "number", "boolean", "string", "asset", "table", "any"
    };
    std::set<std::string> required_ids = {
        "event.map_start", "event.think", "event.weapon_fire", "event.weapon_reload",
        "event.projectile_hit", "event.actor_spawn", "event.actor_damaged", "event.actor_killed",
        "event.player_spawn", "event.player_use", "event.coop_sync", "event.snapmap_input",
        "flow.branch", "flow.compare", "flow.is_host", "flow.cooldown",
        "flow.chance", "flow.is_alive", "flow.for_each", "flow.sequence",
        "math.add", "math.clamp", "vec3.make", "vec3.distance",
        "net.get_var", "net.set_var", "snapmap.fire_output", "lua.inline",
        "api.entity.spawn", "api.entity:set_health", "kit.combat.damage_hit", "kit.enemy.bind"
    };

    const df_jval_t *nodes = df_json_get(doc, "nodes");
    CHECK(nodes && nodes->type == DF_JSON_ARRAY && nodes->count >= 950, "nodes array populated");
    bool tones_ok = true, icons_ok = true, pins_ok = true;
    if (nodes && nodes->type == DF_JSON_ARRAY) {
        for (size_t i = 0; i < nodes->count; i++) {
            const df_jval_t *n = nodes->items[i];
            std::string id = df_json_str(n, "id", "");
            required_ids.erase(id);
            if (!valid_tones.count(df_json_str(n, "tone", ""))) tones_ok = false;
            if (strlen(df_json_str(n, "icon", "")) == 0) icons_ok = false;
            const df_jval_t *ins = df_json_get(n, "inputs");
            const df_jval_t *outs = df_json_get(n, "outputs");
            if (ins && ins->type == DF_JSON_ARRAY) {
                for (size_t k = 0; k < ins->count; k++) {
                    if (!valid_pin_types.count(df_json_str(ins->items[k], "type", ""))) pins_ok = false;
                }
            }
            if (outs && outs->type == DF_JSON_ARRAY) {
                for (size_t k = 0; k < outs->count; k++) {
                    if (!valid_pin_types.count(df_json_str(outs->items[k], "type", ""))) pins_ok = false;
                }
            }
        }
    }
    CHECK(tones_ok, "every catalog node maps to one of the 7 Snapmap+ semantic tones");
    CHECK(icons_ok, "every catalog node carries a Lucide icon ID");
    CHECK(pins_ok, "every input/output pin uses one of the 10 strongly typed pin kinds");
    CHECK(required_ids.empty(), "all required structural, engine API, and kit nodes are present");

    df_json_free(doc);
    free(raw);

    /* Warm cached query benchmark (< 2 ms) */
    double t0 = perf_ms();
    char *filtered = df_vscript_catalog_query_json(nullptr, "spawn", "entity", "server", &diags);
    double dt = perf_ms() - t0;
    CHECK(filtered != nullptr, "filtered catalog query returned JSON");
    CHECK(dt < 10.0, "warm filtered catalog query completed well under latency budget");
    /* Average 5 warm queries to verify < 2 ms steady-state cache speed */
    double t_warm0 = perf_ms();
    for (int r = 0; r < 5; r++) {
        char *q = df_vscript_catalog_query_json(nullptr, "damage", "combat", "server", &diags);
        free(q);
    }
    double avg_warm_ms = (perf_ms() - t_warm0) / 5.0;
    CHECK(avg_warm_ms < 2.0, "repeated cached catalog queries average < 2 ms");

    df_jval_t *fdoc = filtered ? df_json_parse(filtered, strlen(filtered), nullptr, 0) : nullptr;
    CHECK(fdoc && df_json_i64(fdoc, "matched", 0) >= 1, "filtered query matched entity.spawn");
    df_json_free(fdoc);
    free(filtered);
    df_diag_list_free(&diags);
}

/* ---------------- 2. Graph Validation & Error Rejection ---------------- */

static void test_graph_error_rejection(const std::string &root_tmp)
{
    std::string mod_dir = root_tmp + "\\err_mod";
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    CHECK(df_cli_do_init(mod_dir.c_str(), "vserrm01", "Err Mod", "Tester", "enemy", nullptr, &diags) == 1,
          "initialized err_mod");
    df_diag_list_free(&diags);

    auto expect_fail_code = [&](const char *fname, const std::string &json, const char *code, const char *label) {
        std::string p = mod_dir + "\\.studio\\logic\\" + fname;
        write_file_str(p, json);
        df_diag_list_t d;
        df_vscript_compile_report_t rep;
        df_diag_list_init(&d);
        int ok = df_vscript_compile_file(nullptr, mod_dir.c_str(), p.c_str(), &rep, &d);
        CHECK(ok == 0 && diags_have_code(&d, code), label);
        df_diag_list_free(&d);
        DeleteFileA(p.c_str());
    };

    /* 2a. Unknown node ID */
    expect_fail_code(
        "bad_node.graph.json",
        "{\"kind\":\"logic\",\"name\":\"bad_node\",\"nodes\":[{\"id\":\"n1\",\"type\":\"api.bogus.missing\"}],\"wires\":[]}",
        "VS_UNKNOWN_NODE",
        "rejects unknown node type with VS_UNKNOWN_NODE");

    /* 2b. Port type mismatch (string -> vec3) */
    expect_fail_code(
        "bad_port.graph.json",
        "{\"kind\":\"logic\",\"name\":\"bad_port\",\"nodes\":["
        "{\"id\":\"ev\",\"type\":\"event.map_start\"},"
        "{\"id\":\"s\",\"type\":\"math.string\",\"params\":{\"value\":\"hello\"}},"
        "{\"id\":\"sp\",\"type\":\"api.entity.spawn\",\"params\":{\"definition\":\"enemy\"}}"
        "],\"wires\":["
        "{\"from\":{\"node\":\"ev\",\"pin\":\"exec_out\"},\"to\":{\"node\":\"sp\",\"pin\":\"exec_in\"}},"
        "{\"from\":{\"node\":\"s\",\"pin\":\"out\"},\"to\":{\"node\":\"sp\",\"pin\":\"position\"}}"
        "]}",
        "VS_PORT_TYPE_MISMATCH",
        "rejects string -> vec3 port mismatch with VS_PORT_TYPE_MISMATCH");

    /* 2c. Execution wire cycle */
    expect_fail_code(
        "bad_cycle.graph.json",
        "{\"kind\":\"logic\",\"name\":\"bad_cycle\",\"nodes\":["
        "{\"id\":\"ev\",\"type\":\"event.map_start\"},"
        "{\"id\":\"a\",\"type\":\"flow.sequence\"},"
        "{\"id\":\"b\",\"type\":\"flow.sequence\"}"
        "],\"wires\":["
        "{\"from\":{\"node\":\"ev\",\"pin\":\"exec_out\"},\"to\":{\"node\":\"a\",\"pin\":\"exec_in\"}},"
        "{\"from\":{\"node\":\"a\",\"pin\":\"then_0\"},\"to\":{\"node\":\"b\",\"pin\":\"exec_in\"}},"
        "{\"from\":{\"node\":\"b\",\"pin\":\"then_0\"},\"to\":{\"node\":\"a\",\"pin\":\"exec_in\"}}"
        "]}",
        "VS_EXEC_CYCLE",
        "rejects execution cycle with VS_EXEC_CYCLE");

    /* 2d. Co-op realm safety: server-only API inside client-only on.hud_paint */
    expect_fail_code(
        "bad_realm.graph.json",
        "{\"kind\":\"logic\",\"name\":\"bad_realm\",\"auto_host_guard\":true,\"nodes\":["
        "{\"id\":\"ev\",\"type\":\"on.hud_paint\"},"
        "{\"id\":\"sv\",\"type\":\"net.set_var\",\"params\":{\"key\":\"illegal\",\"value\":1}}"
        "],\"wires\":["
        "{\"from\":{\"node\":\"ev\",\"pin\":\"exec_out\"},\"to\":{\"node\":\"sv\",\"pin\":\"exec_in\"}}"
        "]}",
        "VS_REALM_SERVER_IN_CLIENT_HOOK",
        "rejects server-only API inside client-only hook with VS_REALM_SERVER_IN_CLIENT_HOOK");

    /* 2e. Cheatkeep weapon ammo safety (negative ammo) */
    expect_fail_code(
        "bad_ammo.graph.json",
        "{\"kind\":\"logic\",\"name\":\"bad_ammo\",\"nodes\":["
        "{\"id\":\"ev\",\"type\":\"event.player_spawn\"},"
        "{\"id\":\"am\",\"type\":\"api.player:set_weapon_ammo\",\"params\":{\"amount\":-10}}"
        "],\"wires\":["
        "{\"from\":{\"node\":\"ev\",\"pin\":\"exec_out\"},\"to\":{\"node\":\"am\",\"pin\":\"exec_in\"}},"
        "{\"from\":{\"node\":\"ev\",\"pin\":\"player\"},\"to\":{\"node\":\"am\",\"pin\":\"self\"}}"
        "]}",
        "VS_CHEATKEEP_AMMO_UNSAFE",
        "rejects negative ammo mutation with VS_CHEATKEEP_AMMO_UNSAFE");

    /* 2f. Hand-authored Lua clobber guard */
    write_file_str(mod_dir + "\\scripts\\main.lua", "api = 1\n-- hand-authored!\nlocal M = {}\nreturn M\n");
    expect_fail_code(
        "clobber.graph.json",
        "{\"kind\":\"logic\",\"name\":\"main\",\"output\":\"scripts/main.lua\",\"nodes\":["
        "{\"id\":\"ev\",\"type\":\"event.map_start\"}"
        "],\"wires\":[]}",
        "VS_OUTPUT_HAND_AUTHORED",
        "refuses to overwrite hand-authored scripts/main.lua");
}

/* ---------------- 3. Full Mod: Logic + FSM + Timeline -> 7-Layer Audit + 2-Peer Sim ---------------- */

static void test_compilers_audit_and_coop_sim(const std::string &root_tmp)
{
    std::string mod_dir = root_tmp + "\\full_vscript_mod";
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    CHECK(df_cli_do_init(mod_dir.c_str(), "vsfull01", "Sentinel Boss", "Doomforge", "enemy", nullptr, &diags) == 1,
          "initialized full_vscript_mod");

    /* Exercise all 5 logic templates, all 4 FSM templates, and all 4 timeline templates */
    const char *logic_tpls[] = { "weapon-proc", "enemy-hooks", "custom-tile", "coop-event", "hud-reactive" };
    for (size_t i = 0; i < 5; i++) {
        char out_p[1024] = "";
        char nm[64];
        snprintf(nm, sizeof(nm), "lg_%zu", i);
        CHECK(df_vscript_init_doc(nullptr, mod_dir.c_str(), "logic", nm, logic_tpls[i], nullptr, out_p, sizeof(out_p), &diags) == 1,
              "scaffolded logic template");
        df_vscript_compile_report_t rep;
        CHECK(df_vscript_compile_file(nullptr, mod_dir.c_str(), out_p, &rep, &diags) == 1 && rep.ok == 1,
              "compiled logic template cleanly");
    }

    /* Verify custom-tile emitted decls/snapeditorentitydef/lg_2.decl and preserves author comments on re-compile! */
    {
        std::string tile_decl = mod_dir + "\\decls\\snapeditorentitydef\\lg_2.decl";
        CHECK(df_cli_file_exists(tile_decl.c_str()) == 1, "custom-tile emitted decls/snapeditorentitydef/lg_2.decl");
        std::string orig_tile = read_file_str(tile_decl);
        std::string commented_tile = "// AUTHOR TILE HEADER COMMENT\n" + orig_tile;
        write_file_str(tile_decl, commented_tile);

        df_vscript_compile_report_t rep;
        std::string lg2_doc = mod_dir + "\\.studio\\logic\\lg_2.graph.json";
        CHECK(df_vscript_compile_file(nullptr, mod_dir.c_str(), lg2_doc.c_str(), &rep, &diags) == 1,
              "re-compiled custom-tile logic graph");
        std::string merged_tile = read_file_str(tile_decl);
        CHECK(merged_tile.find("// AUTHOR TILE HEADER COMMENT") != std::string::npos,
              "3-way CST merge preserved author comment in custom SnapMap tile decl");
    }

    /* Also compile a graph exercising auto_host_guard on shared hook + require("combat") + math/vec3 + lua.inline */
    {
        std::string adv_doc = mod_dir + "\\.studio\\logic\\adv_coop.graph.json";
        std::string adv_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": \"adv_coop\",\n"
            "  \"output\": \"scripts/adv_coop.lua\",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_shared\", \"type\": \"event.map_start\", \"params\": {} },\n"
            "    { \"id\": \"clamp_val\", \"type\": \"math.clamp\", \"params\": { \"value\": 140, \"min\": 0, \"max\": 100 } },\n"
            "    { \"id\": \"sv_stage\", \"type\": \"net.set_var\", \"params\": { \"key\": \"clamped_power\" } },\n"
            "    { \"id\": \"inl_note\", \"type\": \"lua.inline\", \"params\": {\n"
            "        \"mode\": \"statement\",\n"
            "        \"code\": \"local _chk = {pwr} + 1\",\n"
            "        \"inputs\": [{ \"name\": \"pwr\", \"type\": \"number\" }]\n"
            "    } },\n"
            "    { \"id\": \"ev_hit\", \"type\": \"event.actor_damaged\", \"params\": { \"def\": \"enemy\" } },\n"
            "    { \"id\": \"kit_arc\", \"type\": \"kit.combat.resolve_archetype\", \"params\": { \"name\": \"plasma\" } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"from\": { \"node\": \"ev_shared\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"sv_stage\", \"pin\": \"exec_in\" } },\n"
            "    { \"from\": { \"node\": \"clamp_val\", \"pin\": \"out\" }, \"to\": { \"node\": \"sv_stage\", \"pin\": \"value\" } },\n"
            "    { \"from\": { \"node\": \"sv_stage\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"inl_note\", \"pin\": \"exec_in\" } },\n"
            "    { \"from\": { \"node\": \"clamp_val\", \"pin\": \"out\" }, \"to\": { \"node\": \"inl_note\", \"pin\": \"pwr\" } },\n"
            "    { \"from\": { \"node\": \"ev_hit\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"kit_arc\", \"pin\": \"exec_in\" } }\n"
            "  ]\n"
            "}\n";
        write_file_str(adv_doc, adv_json);
        df_vscript_compile_report_t rep;
        CHECK(df_vscript_compile_file(nullptr, mod_dir.c_str(), adv_doc.c_str(), &rep, &diags) == 1,
              "compiled adv_coop logic graph");
        std::string lua_txt = read_file_str(mod_dir + "\\scripts\\adv_coop.lua");
        CHECK(lua_txt.find("api = 1") == 0, "emitted Lua begins with api = 1");
        CHECK(lua_txt.find("local combat = require(\"combat\")") != std::string::npos,
              "emitted minimal require(\"combat\") import");
        CHECK(lua_txt.find("if net.is_host() then") != std::string::npos,
              "auto_host_guard automatically wrapped server-only net.set_var inside shared map_start");
        CHECK(lua_txt.find("-- @df:node sv_stage") != std::string::npos,
              "emitted -- @df:node annotation before node statement");
        std::string sm_txt = read_file_str(mod_dir + "\\.studio\\logic\\adv_coop.sourcemap.json");
        CHECK(sm_txt.find("\"sv_stage\"") != std::string::npos && sm_txt.find("\"lines\"") != std::string::npos,
              "emitted bidirectional .sourcemap.json");
    }

    /* Compile all 4 FSM starter templates */
    const char *fsm_tpls[] = { "enemy-boss", "enemy-ranged", "companion", "dynamic-music" };
    for (size_t i = 0; i < 4; i++) {
        char out_p[1024] = "";
        char nm[64];
        snprintf(nm, sizeof(nm), "fsm_%zu", i);
        CHECK(df_vscript_init_doc(nullptr, mod_dir.c_str(), "fsm", nm, fsm_tpls[i], nullptr, out_p, sizeof(out_p), &diags) == 1,
              "scaffolded fsm template");
        df_vscript_compile_report_t rep;
        CHECK(df_vscript_compile_file(nullptr, mod_dir.c_str(), out_p, &rep, &diags) == 1 &&
              rep.state_count >= 3 && rep.transition_count >= 3,
              "compiled fsm template into host-authoritative Lua");
    }

    /* Compile Timeline with out-of-bounds frame >= numFrames - 1 & author comments on BOTH md6Def and idDeclFX */
    {
        std::string fx_decl = mod_dir + "\\effects\\claw_arc.decl";
        write_file_str(fx_decl,
                       "// AUTHOR FX HEADER -- DO NOT CLOBBER\n"
                       "{\n"
                       "\tedit = {\n"
                       "\t\t// Author hand-tuned size\n"
                       "\t\tsize = 1.5;\n"
                       "\t}\n"
                       "}\n");

        std::string tl_doc = mod_dir + "\\.studio\\timelines\\claw_fx.timeline.json";
        write_file_str(tl_doc,
                       "{\n"
                       "  \"format\": \"doomforge.timeline/1\",\n"
                       "  \"kind\": \"timeline\",\n"
                       "  \"name\": \"claw_fx\",\n"
                       "  \"fps\": 30,\n"
                       "  \"num_frames\": 30,\n"
                       "  \"target_decl\": \"effects/claw_arc.decl\",\n"
                       "  \"anim\": \"slash\",\n"
                       "  \"tracks\": [\n"
                       "    { \"id\": \"t1\", \"kind\": \"sound\", \"events\": [{ \"frame\": 4, \"value\": \"snd_swipe\" }] },\n"
                       "    { \"id\": \"t2\", \"kind\": \"fx\", \"events\": [{ \"frame\": 29, \"value\": \"fx_last_row\" }] },\n"
                       "    { \"id\": \"t3\", \"kind\": \"hit_window\", \"events\": [{ \"frame\": 10, \"end_frame\": 34, \"value\": \"claw_r\" }] },\n"
                       "    { \"id\": \"t4\", \"kind\": \"gore_vis\", \"events\": [{ \"frame\": 18, \"value\": \"gore_chest\" }] },\n"
                       "    { \"id\": \"t5\", \"kind\": \"weapon_sync\", \"events\": [{ \"frame\": 20, \"value\": \"sync_recover\" }] },\n"
                       "    { \"id\": \"t6\", \"kind\": \"renderparm_curve\", \"parm\": \"emissiveScale\", \"keys\": [{ \"frame\": 0, \"value\": 0.2 }, { \"frame\": 29, \"value\": 1.5 }] }\n"
                       "  ]\n"
                       "}\n");

        df_diag_list_t tl_diags;
        df_vscript_compile_report_t tl_rep;
        df_diag_list_init(&tl_diags);
        CHECK(df_vscript_compile_file(nullptr, mod_dir.c_str(), tl_doc.c_str(), &tl_rep, &tl_diags) == 1,
              "compiled multi-track timeline into effects/claw_arc.decl");
        CHECK(tl_rep.clamped_frame_events == 3,
              "clamped all 3 events at frame >= numFrames - 1 (29, 34, 29) to frame 28");
        CHECK(diags_have_code(&tl_diags, "VS_LAST_ROW_FRAME_CLAMPED"),
              "emitted VS_LAST_ROW_FRAME_CLAMPED warning");
        df_diag_list_free(&tl_diags);

        std::string merged_fx = read_file_str(fx_decl);
        CHECK(merged_fx.find("// AUTHOR FX HEADER -- DO NOT CLOBBER") != std::string::npos &&
              merged_fx.find("// Author hand-tuned size") != std::string::npos &&
              merged_fx.find("size = 1.5;") != std::string::npos,
              "3-way CST merge preserved all author comments and hand-tuned fields in effects/claw_arc.decl");
        CHECK(merged_fx.find("startFrame = 28") != std::string::npos &&
              merged_fx.find("startFrame = 29") == std::string::npos &&
              merged_fx.find("startFrame = 34") == std::string::npos,
              "no timeline event landed on last_row_frame >= 29");
    }

    /* Full mod batch compile + 7-Layer Offline Audit + 2-Peer Host/Client Co-op Simulator! */
    {
        int docs_compiled = 0;
        df_diag_list_t mod_diags;
        df_diag_list_init(&mod_diags);
        CHECK(df_vscript_compile_mod(nullptr, mod_dir.c_str(), &docs_compiled, &mod_diags) == 1,
              "df_vscript_compile_mod compiled all logic, fsm, and timeline documents");
        CHECK(docs_compiled == 11, "compiled 6 logic + 4 fsm + 1 timeline = 11 visual documents");
        df_diag_list_free(&mod_diags);

        df_audit_opts_t aopts = { 1, 0, 0, 7 };
        df_audit_report_t arep;
        df_diag_list_t adiags;
        df_diag_list_init(&adiags);
        CHECK(df_audit_mod(nullptr, mod_dir.c_str(), &aopts, &arep, &adiags) == 1 &&
              arep.passed == 1 && arep.layers_executed == 7 && adiags.error_count == 0,
              "complete visual-authored mod passed all 7 layers of df_audit_mod with 0 errors");
        df_diag_list_free(&adiags);

        df_sim_opts_t sopts = { 150, 2, 10, 15, 0xDF600201u };
        df_sim_report_t srep;
        df_diag_list_t sdiags;
        df_diag_list_init(&sdiags);
        CHECK(df_sim_mod(nullptr, mod_dir.c_str(), &sopts, &srep, &sdiags) == 1 &&
              srep.passed == 1 && srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 &&
              srep.scripts_loaded >= 10,
              "complete visual-authored mod passed 2-peer Host/Client Lua 5.4.9 co-op chaos simulation");
        df_diag_list_free(&sdiags);
    }

    /* ---------------- 4. Read-Only Lua Inspector (Generated, Hand-Authored & Installed Mods) ---------------- */
    {
        char *gen_ins = df_vscript_inspect_lua_json(nullptr, mod_dir.c_str(), "scripts/adv_coop.lua", &diags);
        df_jval_t *gdoc = gen_ins ? df_json_parse(gen_ins, strlen(gen_ins), nullptr, 0) : nullptr;
        CHECK(gdoc && df_json_bool(gdoc, "ok", 0) == 1 &&
              df_json_bool(gdoc, "has_visual_sidecar", 0) == 1 &&
              df_json_get(gdoc, "node_line_map") != nullptr,
              "inspector linked generated scripts/adv_coop.lua back to its .graph.json sidecar & node_line_map");
        df_json_free(gdoc);
        free(gen_ins);

        std::string hand_path = mod_dir + "\\scripts\\hand_craft.lua";
        std::string hand_lua =
            "api = 1\n"
            "local enemy = require(\"enemy\")\n"
            "local weapon = require(\"weapon\")\n"
            "enemy.bind(\"cyber_baron\", { health = 2000 })\n"
            "weapon.register(\"plasma_caster\", { clip = 40 })\n"
            "local function helper_fn(x) return x + 1 end\n"
            "on.map_start(function()\n"
            "    if net.is_host() then net.set_var(\"ready\", true) end\n"
            "end)\n";
        write_file_str(hand_path, hand_lua);

        char *h_ins = df_vscript_inspect_lua_json(nullptr, mod_dir.c_str(), hand_path.c_str(), &diags);
        df_jval_t *hdoc = h_ins ? df_json_parse(h_ins, strlen(h_ins), nullptr, 0) : nullptr;
        CHECK(hdoc && df_json_bool(hdoc, "ok", 0) == 1 &&
              df_json_bool(hdoc, "has_visual_sidecar", 1) == 0 &&
              df_json_i64(hdoc, "api_version", 0) == 1,
              "inspector reported has_visual_sidecar=false on hand-authored Lua");
        {
            const df_jval_t *rq = df_json_get(hdoc, "requires");
            const df_jval_t *en = df_json_get(hdoc, "enemies");
            const df_jval_t *wp = df_json_get(hdoc, "weapons");
            const df_jval_t *fn = df_json_get(hdoc, "functions");
            CHECK(rq && rq->count == 2 && en && en->count == 1 && wp && wp->count == 1 && fn && fn->count == 1,
                  "inspector extracted requires, enemies, weapons, and local functions accurately");
        }
        CHECK(read_file_str(hand_path) == hand_lua, "read-only inspector left hand-authored file byte-identical");
        df_json_free(hdoc);
        free(h_ins);

        /* Inspect real installed mods (eternal-demons / cod-waw-weapons) when present on this machine */
        char mods_root[1024] = "";
        if (df_core_default_mods_root(mods_root, sizeof(mods_root)) && df_cli_dir_exists(mods_root)) {
            const char *real_mods[] = { "eternal-demons", "cod-waw-weapons" };
            for (const char *rm : real_mods) {
                std::string rmdir = std::string(mods_root) + "\\" + rm;
                std::string scripts_dir = rmdir + "\\scripts";
                if (!df_cli_dir_exists(scripts_dir.c_str())) continue;
                WIN32_FIND_DATAA fd;
                HANDLE h = FindFirstFileA((scripts_dir + "\\*.lua").c_str(), &fd);
                if (h != INVALID_HANDLE_VALUE) {
                    int inspected = 0;
                    do {
                        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
                        std::string lp = scripts_dir + "\\" + fd.cFileName;
                        std::string before = read_file_str(lp);
                        char *ri = df_vscript_inspect_lua_json(nullptr, rmdir.c_str(), lp.c_str(), &diags);
                        df_jval_t *rdoc = ri ? df_json_parse(ri, strlen(ri), nullptr, 0) : nullptr;
                        CHECK(rdoc && df_json_bool(rdoc, "ok", 0) == 1,
                              "read-only inspector succeeded on installed real-world mod script");
                        CHECK(read_file_str(lp) == before,
                              "installed mod Lua file remained byte-for-byte untouched");
                        df_json_free(rdoc);
                        free(ri);
                        if (++inspected >= 3) break;
                    } while (FindNextFileA(h, &fd));
                    FindClose(h);
                }
            }
        }
    }

    df_diag_list_free(&diags);
}

/* ---------------- 5. 3D Spatial Gizmo CST Round-Trip & Undo ---------------- */

static void test_gizmos_cst_and_undo(const std::string &root_tmp)
{
    std::string mod_dir = root_tmp + "\\gizmo_mod";
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    CHECK(df_cli_do_init(mod_dir.c_str(), "vsgizm01", "Gizmo Demon", "Tester", "enemy", nullptr, &diags) == 1,
          "initialized gizmo_mod");

    std::string decl_rel = "entities/sentinel_rig.decl";
    std::string decl_full = mod_dir + "\\entities\\sentinel_rig.decl";
    std::string initial_decl =
        "// PRESERVE RIG COMMENT TOP\n"
        "{\n"
        "\tedit = {\n"
        "\t\t// PRESERVE INNER EDIT COMMENT\n"
        "\t\thealth = 650;\n"
        "\t}\n"
        "}\n";
    write_file_str(decl_full, initial_decl);

    /* Apply all 5 gizmo kinds: socket, wound_sphere, editor_bounds, weapon_sight, room_anchor */
    df_vscript_gizmo_req_t req;
    df_vscript_gizmo_report_t rep;

    memset(&req, 0, sizeof(req));
    req.mod_dir = mod_dir.c_str();
    req.target_rel_path = decl_rel.c_str();
    req.gizmo_kind = "socket";
    req.item_id = "fx_hand_r";
    req.pos[0] = 18.5f; req.pos[1] = -4.0f; req.pos[2] = 52.0f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1 && rep.ok == 1 && rep.undo_tx_id >= 1,
          "applied socket gizmo to .decl");

    req.gizmo_kind = "wound_sphere";
    req.item_id = "wound3PosA";
    req.pos[0] = 0.0f; req.pos[1] = 2.0f; req.pos[2] = 64.0f;
    req.radius = 14.5f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1, "applied wound_sphere gizmo");

    req.gizmo_kind = "editor_bounds";
    req.item_id = "bounds";
    req.pos[0] = -32.0f; req.pos[1] = -32.0f; req.pos[2] = 0.0f;
    req.ext[0] = 32.0f;  req.ext[1] = 32.0f;  req.ext[2] = 96.0f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1, "applied editor_bounds gizmo");

    req.gizmo_kind = "weapon_sight";
    req.item_id = "ads_offset";
    req.pos[0] = -3.25f; req.pos[1] = 11.0f; req.pos[2] = 1.75f;
    req.ext[0] = 0.0f; req.ext[1] = 0.0f; req.ext[2] = 0.0f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1, "applied weapon_sight gizmo");

    req.gizmo_kind = "room_anchor";
    req.item_id = "door_north";
    req.pos[0] = 0.0f; req.pos[1] = 512.0f; req.pos[2] = 0.0f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1, "applied room_anchor gizmo");

    std::string patched = read_file_str(decl_full);
    CHECK(patched.find("// PRESERVE RIG COMMENT TOP") != std::string::npos &&
          patched.find("// PRESERVE INNER EDIT COMMENT") != std::string::npos &&
          patched.find("health = 650;") != std::string::npos,
          "all 5 gizmo CST patches preserved author comments and hand-authored fields");

    /* Also test JSON recipe gizmo patching */
    req.target_rel_path = ".studio/recipes/actors/sentinel.json";
    req.gizmo_kind = "socket";
    req.item_id = "muzzle";
    req.pos[0] = 24.0f; req.pos[1] = 0.0f; req.pos[2] = 48.0f;
    CHECK(df_vscript_apply_gizmo(nullptr, &req, &rep, &diags) == 1, "applied socket gizmo to .studio/recipes JSON");

    char *glist = df_vscript_list_gizmos_json(nullptr, mod_dir.c_str(), nullptr, &diags);
    df_jval_t *gdoc = glist ? df_json_parse(glist, strlen(glist), nullptr, 0) : nullptr;
    CHECK(gdoc && df_json_bool(gdoc, "ok", 0) == 1 && df_json_i64(gdoc, "count", 0) == 6,
          "df_vscript_list_gizmos_json enumerated all 6 spatial gizmos across .decl and .studio/recipes");
    df_json_free(gdoc);
    free(glist);

    /* Undo all 6 gizmo writes (1 JSON + 5 .decl) and verify byte-exact restoration of sentinel_rig.decl! */
    char reverted[512] = "";
    for (int u = 0; u < 6; u++) {
        CHECK(df_undo_revert_last(mod_dir.c_str(), reverted, sizeof(reverted), &diags) == 1,
              "reverted gizmo transaction via undo.journal");
    }
    CHECK(read_file_str(decl_full) == initial_decl,
          "undo.journal restored byte-exact original sentinel_rig.decl");

    df_diag_list_free(&diags);
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;

    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 64];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_vscript_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(root_tmp);
    df_cli_ensure_dir_tree(root_tmp);

    test_catalog();
    test_graph_error_rejection(root_tmp);
    test_compilers_audit_and_coop_sim(root_tmp);
    test_gizmos_cst_and_undo(root_tmp);

    remove_tree_ascii(root_tmp);

    printf("vscript_engine_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
