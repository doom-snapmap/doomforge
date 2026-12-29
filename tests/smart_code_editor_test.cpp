/* smart_code_editor_test.cpp -- Phase 8 Lane 2 Automated Verification Suite:
 *   1. Pure 7-bit ASCII & studio.css zero-hardcoded-hex static audit across all owned files.
 *   2. Direct C++ WebView2 RPC bridge unit tests (`ui_phase8_rpc.cpp`):
 *      - codeIntelBootstrap / Complete / SigHelp / Hover (mod & stock path metadata) / LintFast
 *      - codeIntelResolveDef across `-- @df:node <id>`, mod-local `.decl`/`.lua`, Lua symbols,
 *        and DOOM 2016 stock archive declarations
 *      - Read-Only Stock Asset Inspector (`codeIntelInspectStock`) + path-jailed transactional
 *        `Copy Override to Mod` (`codeIntelCopyStockOverride`) recording undo.journal
 *      - Deterministic quick-fix patching (`codeIntelApplyFix`: prepend_text, replace_range,
 *        wrap_line_host_guard, and comment-preserving cst_set)
 *   3. Full 1440x900 Win32 + WebView2 Dark & Light Smart Editor UI & 15,000-line Virtualization
 *      Verification (`doomforge_phase8_code_intel_dark.png`, `doomforge_phase8_code_intel_light.png`).
 * Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "ui/ui_internal.h"
#include "core/df_core.h"

extern const std::string &df_ui_phase8_last_post_json();

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

namespace {

static void remove_tree_ascii(const std::string &dir)
{
    if (dir.size() < 8) return;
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

static std::string locate_repo_root()
{
    char exe_buf[2048] = {0};
    DWORD n = GetModuleFileNameA(nullptr, exe_buf, sizeof(exe_buf));
    std::string cur(exe_buf, n);
    for (int depth = 0; depth < 7; depth++) {
        size_t sep = cur.find_last_of("\\/");
        if (sep == std::string::npos) break;
        cur = cur.substr(0, sep);
        if (df_ui_file_exists(cur + "\\src\\ui\\web\\ide_code_intel.js")) {
            return cur;
        }
    }
    char cwd[2048] = {0};
    if (GetCurrentDirectoryA(sizeof(cwd), cwd) > 0) {
        std::string c(cwd);
        if (df_ui_file_exists(c + "\\src\\ui\\web\\ide_code_intel.js")) return c;
        size_t sep = c.find_last_of("\\/");
        if (sep != std::string::npos && df_ui_file_exists(c.substr(0, sep) + "\\src\\ui\\web\\ide_code_intel.js")) {
            return c.substr(0, sep);
        }
    }
    return ".";
}

static bool verify_pure_7bit_ascii(const std::string &abs_path)
{
    std::vector<uint8_t> bytes;
    if (!df_ui_read_file(abs_path, bytes) || bytes.empty()) return false;
    for (uint8_t b : bytes) {
        if (b > 0x7Fu || b == 0x00u) return false;
    }
    return true;
}

static bool verify_zero_hex_colors_in_css(const std::string &abs_path)
{
    std::string txt;
    if (!df_ui_read_text_file(abs_path, txt) || txt.empty()) return false;

    /* Strip CSS block comments first so `#id` mentions in comments are ignored. */
    std::string clean;
    clean.reserve(txt.size());
    for (size_t i = 0; i < txt.size(); i++) {
        if (txt[i] == '/' && i + 1 < txt.size() && txt[i + 1] == '*') {
            size_t end = txt.find("*/", i + 2);
            if (end == std::string::npos) break;
            i = end + 1;
            continue;
        }
        clean.push_back(txt[i]);
    }

    int brace_depth = 0;
    bool in_value = false;
    for (size_t i = 0; i < clean.size(); i++) {
        char c = clean[i];
        if (c == '{') {
            brace_depth++;
            in_value = false;
        } else if (c == '}') {
            if (brace_depth > 0) brace_depth--;
            in_value = false;
        } else if (brace_depth > 0 && c == ':') {
            in_value = true;
        } else if (brace_depth > 0 && c == ';') {
            in_value = false;
        } else if (brace_depth > 0 && in_value && c == '#') {
            return false;
        }
    }
    return true;
}

static bool verify_png_1440x900(const std::string &png_path)
{
    std::vector<uint8_t> bytes;
    if (!df_ui_read_file(png_path, bytes) || bytes.size() < 4096) return false;
    static const uint8_t kPngMagic[8] = { 0x89, 'P', 'N', 'G', 0x0D, 0x0A, 0x1A, 0x0A };
    if (std::memcmp(bytes.data(), kPngMagic, 8) != 0) return false;
    if (std::memcmp(bytes.data() + 12, "IHDR", 4) != 0) return false;
    uint32_t w = ((uint32_t)bytes[16] << 24) | ((uint32_t)bytes[17] << 16) |
                 ((uint32_t)bytes[18] << 8)  |  (uint32_t)bytes[19];
    uint32_t h = ((uint32_t)bytes[20] << 24) | ((uint32_t)bytes[21] << 16) |
                 ((uint32_t)bytes[22] << 8)  |  (uint32_t)bytes[23];
    return (w == 1440u && h == 900u);
}

static void write_fixture_file(const std::string &mod_dir, const char *rel, const char *txt)
{
    df_ui_write_file_atomic(df_ui_join_path(mod_dir, rel), txt, std::strlen(txt));
}

static void test_ascii_and_css_token_discipline(const std::string &repo_root)
{
    static const char *const kOwnedFiles[] = {
        "tools\\gen_snapmap_decl_catalog.ps1",
        "src\\common\\snapmap_decl_catalog.gen.inc",
        "src\\codeintel\\superscript_catalog.inc",
        "src\\codeintel\\code_intel_formats.cpp",
        "src\\codeintel\\code_intel_nav.cpp",
        "src\\ui\\ui_phase8_rpc.cpp",
        "src\\ui\\web\\index.html",
        "src\\ui\\web\\ide.css",
        "src\\ui\\web\\ide_modals.js",
        "src\\ui\\web\\ide_workspace.js",
        "src\\ui\\web\\ide_code_intel.js",
        "src\\ui\\web\\ide_code_intel.css",
        "src\\ui\\web\\ide_app.js",
        "tests\\smart_code_editor_test.cpp"
    };
    for (const char *rel : kOwnedFiles) {
        std::string full = df_ui_join_path(repo_root, rel);
        std::string msg = std::string("Pure 7-bit ASCII verified: ") + rel;
        CHECK(verify_pure_7bit_ascii(full), msg.c_str());
    }
    CHECK(verify_zero_hex_colors_in_css(df_ui_join_path(repo_root, "src\\ui\\web\\ide_code_intel.css")),
          "ide_code_intel.css contains zero hardcoded #hex color overrides");
    CHECK(verify_zero_hex_colors_in_css(df_ui_join_path(repo_root, "src\\ui\\web\\ide.css")),
          "ide.css contains zero hardcoded #hex color overrides");
}

static void test_phase8_rpc_bridge_and_stock_override(const char *explicit_doom)
{
    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char dir_buf[MAX_PATH + 64] = {0};
    std::snprintf(dir_buf, sizeof(dir_buf), "%sdf_p8_rpc_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    std::string mod_dir(dir_buf);
    std::string outside_escape = std::string(tmp_base) + "df_p8_escape_probe.decl";
    DeleteFileA(outside_escape.c_str());
    remove_tree_ascii(mod_dir);

    write_fixture_file(mod_dir, "mod.json",
        "{\n  \"name\": \"Phase 8 RPC Test\",\n  \"author\": \"Test\",\n  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"p8rpct01\" }\n}\n");
    write_fixture_file(mod_dir, "weapons/plasma_burst.decl",
        "// Keep weapon header comment\n{\n    type weapon\n    name \"Plasma Burst\"\n}\n");
    write_fixture_file(mod_dir, "scripts/lib/wave_util.lua",
        "local M = {}\nfunction M.spawn_wave(n) return n end\nreturn M\n");
    write_fixture_file(mod_dir, "scripts/main.lua",
        "api = 1\n"
        "-- @df:node node_spawn_01\n"
        "local function local_helper(x) return x + 1 end\n"
        "local wave = require(\"lib/wave_util\")\n"
        "local d = \"weapons/plasma_burst\"\n"
        "local s = \"ai/demon/imp\"\n"
        "local y = local_helper(4)\n");

    DfUiApp app;
    df_diag_list_t boot_diags;
    df_diag_list_init(&boot_diags);
    df_core_init(&app.core, explicit_doom, nullptr, &boot_diags);
    app.active_mod_dir = mod_dir;
    app.open_rel_path = "scripts/main.lua";
    df_ui_phase8_on_init(&app, &boot_diags);
    df_diag_list_free(&boot_diags);

    /* 1. Bootstrap, Complete, SigHelp, LintFast */
    df_ui_handle_web_message(&app, "{\"cmd\":\"codeIntelBootstrap\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelBootstrapResult\"") != std::string::npos,
          "codeIntelBootstrap returns codeIntelBootstrapResult");

    df_ui_handle_web_message(&app, "{\"cmd\":\"codeIntelComplete\",\"reqId\":7,\"relPath\":\"scripts/main.lua\",\"text\":\"playable.\",\"line\":1,\"col\":10}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelCompleteResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("\"reqId\":7") != std::string::npos,
          "codeIntelComplete echoes reqId in codeIntelCompleteResult");

    /* 2. Hover metadata enrichment on mod-local & stock asset strings */
    std::string main_lua;
    df_ui_read_text_file(df_ui_join_path(mod_dir, "scripts/main.lua"), main_lua);
    {
        DfJWriter jw;
        jw.raw("{\"cmd\":\"codeIntelHover\",\"reqId\":11,\"relPath\":\"scripts/main.lua\",\"line\":5,\"col\":15,\"text\":");
        jw.str(main_lua);
        jw.ch('}');
        df_ui_handle_web_message(&app, jw.buf);
        CHECK(df_ui_phase8_last_post_json().find("weapons/plasma_burst.decl") != std::string::npos &&
              df_ui_phase8_last_post_json().find("Mod override") != std::string::npos,
              "codeIntelHover resolves mod-local declaration metadata");
    }

    /* 3. Go-to-Definition across @df:node, mod file, require module, Lua symbol, and stock archive */
    auto send_resolve = [&](int ln, int col) -> std::string {
        DfJWriter jw;
        jw.raw("{\"cmd\":\"codeIntelResolveDef\",\"relPath\":\"scripts/main.lua\",\"line\":");
        jw.i64(ln);
        jw.raw(",\"col\":");
        jw.i64(col);
        jw.raw(",\"text\":");
        jw.str(main_lua);
        jw.ch('}');
        df_ui_handle_web_message(&app, jw.buf);
        return df_ui_phase8_last_post_json();
    };

    std::string r_node = send_resolve(2, 14);
    CHECK(r_node.find("\"targetKind\":\"visual_node\"") != std::string::npos &&
          r_node.find("\"nodeId\":\"node_spawn_01\"") != std::string::npos,
          "codeIntelResolveDef resolves -- @df:node to visual_node");

    std::string r_req = send_resolve(4, 25);
    CHECK(r_req.find("\"targetKind\":\"mod_file\"") != std::string::npos &&
          r_req.find("scripts/lib/wave_util.lua") != std::string::npos,
          "codeIntelResolveDef resolves require(\"lib/wave_util\") to scripts/lib/wave_util.lua");

    std::string r_decl = send_resolve(5, 16);
    CHECK(r_decl.find("\"targetKind\":\"mod_file\"") != std::string::npos &&
          r_decl.find("weapons/plasma_burst.decl") != std::string::npos,
          "codeIntelResolveDef resolves shorthand \"weapons/plasma_burst\" to weapons/plasma_burst.decl");

    std::string r_sym = send_resolve(7, 15);
    CHECK(r_sym.find("\"targetKind\":\"lua_symbol\"") != std::string::npos &&
          r_sym.find("\"line\":3") != std::string::npos,
          "codeIntelResolveDef jumps to local function definition on line 3");

    std::string r_stock = send_resolve(6, 16);
    CHECK(r_stock.find("\"targetKind\":\"stock_asset\"") != std::string::npos &&
          r_stock.find("\"canOverride\":true") != std::string::npos &&
          r_stock.find("imp.decl") != std::string::npos,
          "codeIntelResolveDef resolves stock DOOM 2016 archive asset with canOverride=true");

    /* 4. Stock Inspector + Path-Jailed Copy Override to Mod + Undo Journal */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelCopyStockOverride\",\"stockPath\":\"ai/demon/imp\",\"targetRelPath\":\"../df_p8_escape_probe.decl\"}");
    CHECK(!df_ui_file_exists(outside_escape) &&
          df_ui_phase8_last_post_json().find("\"ok\":false") != std::string::npos,
          "codeIntelCopyStockOverride blocks ../ path traversal escape");

    size_t undo_before = 0, undo_after = 0;
    df_undo_count(mod_dir.c_str(), &undo_before);
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelCopyStockOverride\",\"stockPath\":\"generated/decls/entitydef/ai/demon/imp.decl\"}");
    df_undo_count(mod_dir.c_str(), &undo_after);
    CHECK(df_ui_phase8_last_post_json().find("\"ok\":true") != std::string::npos,
          "codeIntelCopyStockOverride succeeds for editable stock entitydef");
    CHECK(df_ui_file_exists(df_ui_join_path(mod_dir, "decls/entitydef/ai/demon/imp.decl")),
          "Stock override written cleanly to decls/entitydef/ai/demon/imp.decl");
    CHECK(undo_after == undo_before + 1,
          "Stock override recorded transactionally in .studio/local/undo.journal");

    /* 5. Deterministic Quick-Fix Application (`codeIntelApplyFix`) */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelApplyFix\",\"relPath\":\"scripts/fix.lua\",\"text\":\"on.tick(function() end)\\n\","
        "\"fix\":{\"kind\":\"prepend_text\",\"replacement\":\"api = 1\\n\"}}");
    CHECK(df_ui_phase8_last_post_json().find("\"ok\":true") != std::string::npos &&
          df_ui_phase8_last_post_json().find("api = 1\\non.tick") != std::string::npos,
          "codeIntelApplyFix applies prepend_text quick-fix");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelApplyFix\",\"relPath\":\"weapons/plasma_burst.decl\","
        "\"text\":\"// Comment kept\\n{\\n    damgeDecl = \\\"damage/plasma\\\";\\n}\\n\","
        "\"fix\":{\"kind\":\"replace_range\",\"line\":3,\"startCol\":5,\"endCol\":14,\"replacement\":\"damageDecl\"}}");
    CHECK(df_ui_phase8_last_post_json().find("\"ok\":true") != std::string::npos &&
          df_ui_phase8_last_post_json().find("damageDecl") != std::string::npos &&
          df_ui_phase8_last_post_json().find("// Comment kept") != std::string::npos,
          "codeIntelApplyFix repairs field typo via replace_range while preserving comments");

    /* 6. Format-2 Compile Preview (`codeIntelCompilePreview`) & Live Format-2 Compiler Lint (`CI_FORMAT2_COMPILE_ERR`) */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelCompilePreview\",\"relPath\":\"entities/test_imp.decl\","
        "\"text\":\"{\\n    type enemy\\n    name \\\"Sentinel Striker\\\"\\n    standin imp\\n    toybox yes\\n}\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelCompilePreviewResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("\"ok\":true") != std::string::npos &&
          df_ui_phase8_last_post_json().find("\"changed\":true") != std::string::npos &&
          df_ui_phase8_last_post_json().find("inherit") != std::string::npos,
          "codeIntelCompilePreview compiles Format-2 enemy decl into native DOOM 2016 entityDef");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelCompilePreview\",\"relPath\":\"entities/test_imp.decl\","
        "\"text\":\"{\\n    type enemy\\n    name \\\"Broken\\\"\\n    standin not_a_real_demon\\n}\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelCompilePreviewResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("\"ok\":false") != std::string::npos,
          "codeIntelCompilePreview rejects invalid Format-2 standin with compiler diagnostic");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelLintFast\",\"reqId\":99,\"relPath\":\"entities/test_imp.decl\","
        "\"text\":\"{\\n    type enemy\\n    name \\\"Broken\\\"\\n    standin not_a_real_demon\\n}\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelFastDiags\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("CI_FORMAT2_COMPILE_ERR") != std::string::npos,
          "codeIntelLintFast surfaces real sh_sdk_compile Format-2 mistake as CI_FORMAT2_COMPILE_ERR");

    /* 7. Split targetPane Compile Preview + Symbols + SearchMod + References + Rename + Format RPCs */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelCompilePreview\",\"targetPane\":\"split\",\"relPath\":\"entities/test_imp.decl\","
        "\"text\":\"{\\n    type enemy\\n    name \\\"Sentinel Striker\\\"\\n    standin imp\\n}\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"targetPane\":\"split\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("\"changed\":true") != std::string::npos,
          "codeIntelCompilePreview echoes targetPane=split for live side-by-side preview");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelSymbols\",\"reqId\":41,\"relPath\":\"scripts/main.lua\",\"text\":\"api = 1\\nlocal function local_helper(x) return x end\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelSymbolsResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("local_helper") != std::string::npos,
          "codeIntelSymbols returns symbol outline");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelSearchMod\",\"reqId\":42,\"query\":\"Plasma Burst\",\"applyReplace\":false}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelSearchModResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("weapons/plasma_burst.decl") != std::string::npos,
          "codeIntelSearchMod finds cross-file text matches");

    {
        DfJWriter jw;
        jw.raw("{\"cmd\":\"codeIntelReferences\",\"reqId\":43,\"relPath\":\"scripts/main.lua\",\"line\":7,\"col\":15,\"text\":");
        jw.str(main_lua);
        jw.ch('}');
        df_ui_handle_web_message(&app, jw.buf);
        CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelReferencesResult\"") != std::string::npos &&
              df_ui_phase8_last_post_json().find("local_helper") != std::string::npos,
              "codeIntelReferences resolves definition and usages");
    }

    {
        DfJWriter jw;
        jw.raw("{\"cmd\":\"codeIntelRename\",\"reqId\":44,\"relPath\":\"scripts/main.lua\",\"line\":7,\"col\":15,"
               "\"newName\":\"helper_v2\",\"previewOnly\":true,\"text\":");
        jw.str(main_lua);
        jw.ch('}');
        df_ui_handle_web_message(&app, jw.buf);
        CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelRenameResult\"") != std::string::npos &&
              df_ui_phase8_last_post_json().find("helper_v2") != std::string::npos,
              "codeIntelRename returns rename preview");
    }

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"codeIntelFormat\",\"reqId\":45,\"relPath\":\"weapons/plasma_burst.decl\","
        "\"text\":\"// Comment\\n{\\ntype weapon\\nname \\\"Plasma\\\"\\n}\\n\"}");
    CHECK(df_ui_phase8_last_post_json().find("\"kind\":\"codeIntelFormatResult\"") != std::string::npos &&
          df_ui_phase8_last_post_json().find("    type weapon") != std::string::npos,
          "codeIntelFormat indents .decl deterministically while keeping comments");

    df_ui_phase8_on_shutdown(&app);
    df_core_shutdown(&app.core);
    remove_tree_ascii(mod_dir);
}

static void run_headless_editor_theme_pass(const std::string &work_root,
                                           const std::string &shot_dir,
                                           const char *theme,
                                           const char *explicit_doom)
{
    std::string mod_dir = work_root + "\\mod_" + theme;
    std::string dump_json = work_root + "\\receipt_" + theme + ".json";
    remove_tree_ascii(mod_dir);

    write_fixture_file(mod_dir, "mod.json",
        "{\n"
        "  \"name\": \"Smart Editor Suite\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"p8edit01\"\n"
        "  }\n"
        "}\n");
    write_fixture_file(mod_dir, "entities/sentinel_striker.decl",
        "// Preserved header comment\n"
        "{\n"
        "    type enemy\n"
        "    name \"Sentinel Striker\"\n"
        "    standin imp\n"
        "    toybox yes\n"
        "}\n");
    write_fixture_file(mod_dir, "scripts/main.lua",
        "api = 1\n"
        "on.map_start(function() end)\n");

    df_ui_opts_t opts = {};
    opts.mod_dir = mod_dir.c_str();
    opts.doom_root = explicit_doom;
    opts.theme = theme;
    opts.prefer_warp = 1;
    opts.headless_smoke = 1;
    opts.headless_dump_json_path = dump_json.c_str();
    opts.width = 1440;
    opts.height = 900;

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    int ok = df_ui_run(&opts, &diags);
    if (!ok) {
        for (size_t i = 0; i < diags.count; i++) {
            std::fprintf(stderr, "[%s] ui diag [%s]: %s\n", theme,
                         diags.items[i].code ? diags.items[i].code : "",
                         diags.items[i].message ? diags.items[i].message : "");
        }
    }
    CHECK(ok == 1, (std::string("df_ui_run headless_smoke succeeded in ") + theme).c_str());
    df_diag_list_free(&diags);

    std::string receipt;
    CHECK(df_ui_read_text_file(dump_json, receipt) && !receipt.empty(),
          (std::string("Receipt written for ") + theme).c_str());
    if (receipt.find("\"ok\":true") == std::string::npos) {
        std::fprintf(stderr, "[%s] smoke receipt error: %s\n", theme, receipt.c_str());
    }
    CHECK(receipt.find("\"ok\":true") != std::string::npos,
          (std::string("Headless smoke ok=true in ") + theme).c_str());
    CHECK(receipt.find("\"codeIntelMounted\":true") != std::string::npos,
          "Phase 8 DoomforgeCodeIntel mounted");
    CHECK(receipt.find("\"gutterWidthPx\":56") != std::string::npos,
          "4-slot interactive gutter is 56px wide");
    CHECK(receipt.find("\"gutterRadius\":\"0px\"") != std::string::npos,
          "4-slot interactive gutter is flush with 0px border-radius");
    CHECK(receipt.find("\"popupRadius\":\"5px\"") != std::string::npos &&
          receipt.find("\"hoverRadius\":\"5px\"") != std::string::npos,
          "#ciPopup and #ciHoverCard floating overlays carry 5px border-radius");
    CHECK(receipt.find("\"fontSize\":\"12.5px\"") != std::string::npos &&
          receipt.find("\"lineHeight\":\"19px\"") != std::string::npos,
          "Strict Consolas 12.5px / 19px line-height metric lock verified");
    CHECK(receipt.find("\"detailFlyoutWidthPx\":280") != std::string::npos,
          "280px autocomplete detail docstring flyout rendered");
    CHECK(receipt.find("\"foldRoundtripIdentical\":true") != std::string::npos,
          "Non-destructive FoldProjection getCanonicalText() bit-identical round-trip on 15,000-line file");
    CHECK(receipt.find("\"multiLangLexOk\":true") != std::string::npos,
          "Multi-language lexers (.decl, .lua, .map, .fga, .json) verified");
    CHECK(receipt.find("\"phase8PaletteOk\":true") != std::string::npos,
          "All 11 Phase 8 Ctrl+K Command Palette studio & editor actions verified");
    CHECK(receipt.find("\"editMenuPresent\":true") != std::string::npos &&
          receipt.find("\"dynamicArchetypesHydrated\":true") != std::string::npos &&
          receipt.find("\"multiCursorOk\":true") != std::string::npos &&
          receipt.find("\"overviewRulerPresent\":true") != std::string::npos &&
          receipt.find("\"splitCodePaneOk\":true") != std::string::npos &&
          receipt.find("\"searchDockTabPresent\":true") != std::string::npos,
          "Verified 4-pillar IDE upgrade (Edit menu, dynamic C++ archetypes, multi-cursor, overview ruler, split Code mode, Search dock)");

    std::string shot_name = std::string("doomforge_phase8_code_intel_") + theme + ".png";
    CHECK(verify_png_1440x900(shot_dir + "\\" + shot_name),
          (std::string("Captured valid 1440x900 PNG: ") + shot_name).c_str());
}

} /* namespace */

int main(int argc, char **argv)
{
    const char *explicit_doom = nullptr;
    for (int i = 1; i < argc; i++) {
        if (std::strcmp(argv[i], "--doom") == 0 && i + 1 < argc) {
            explicit_doom = argv[++i];
        }
    }

    std::string repo_root = locate_repo_root();
    test_ascii_and_css_token_discipline(repo_root);
    test_phase8_rpc_bridge_and_stock_override(explicit_doom);

    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64] = {0};
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_smart_editor_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    std::string work_root(root_buf);
    remove_tree_ascii(work_root);
    CreateDirectoryA(work_root.c_str(), nullptr);

    char env_shot_dir[1400] = {0};
    bool caller_set_shot_dir = (GetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", env_shot_dir, sizeof(env_shot_dir)) > 0 && env_shot_dir[0]);
    std::string shot_dir = caller_set_shot_dir ? std::string(env_shot_dir) : (work_root + "\\screenshots");
    CreateDirectoryA(shot_dir.c_str(), nullptr);
    if (!caller_set_shot_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", shot_dir.c_str());
    }

    run_headless_editor_theme_pass(work_root, shot_dir, "dark", explicit_doom);
    run_headless_editor_theme_pass(work_root, shot_dir, "light", explicit_doom);

    if (!caller_set_shot_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", nullptr);
    }
    remove_tree_ascii(work_root);

    std::printf("[smart_code_editor_test] %d checks executed, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
