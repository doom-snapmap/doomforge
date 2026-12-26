/* ui_shell_test.cpp -- Automated end-to-end verification of the Win32/C++20 + WebView2
 * Desktop IDE Shell across both "dark" and "light" studio.css themes.
 * Exercises DOM pane geometry, studio.css computed custom property parity, shared
 * snapmap-plus JS components, 7-layer build-check -> 1-Click Quick-Fix -> warm green
 * re-audit flow, comment-preserving CST property edit + Undo round-trip, AI Proposal
 * Review staging/acceptance, and 3D viewport debug pass rendering.
 * Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "ui/df_ui.h"
#include "core/df_core.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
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
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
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

static void ensure_parent_dirs(const std::string &full_path)
{
    std::string tmp = full_path;
    for (size_t i = 0; i < tmp.size(); i++) {
        if (tmp[i] == '/' || tmp[i] == '\\') {
            tmp[i] = '\\';
            if (i > 3) {
                std::string sub = tmp.substr(0, i);
                CreateDirectoryA(sub.c_str(), nullptr);
            }
        }
    }
}

static void write_str_file(const std::string &base, const char *rel, const char *content)
{
    std::string full = base + "\\" + rel;
    for (char &c : full) if (c == '/') c = '\\';
    ensure_parent_dirs(full);
    FILE *fp = nullptr;
    if (fopen_s(&fp, full.c_str(), "wb") == 0 && fp) {
        size_t n = strlen(content);
        if (n > 0) fwrite(content, 1, n, fp);
        fclose(fp);
    }
}

static std::string read_str_file(const std::string &full_path)
{
    FILE *fp = nullptr;
    if (fopen_s(&fp, full_path.c_str(), "rb") != 0 || !fp) return std::string();
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz <= 0) {
        fclose(fp);
        return std::string();
    }
    std::string out((size_t)sz, '\0');
    size_t got = fread(&out[0], 1, (size_t)sz, fp);
    fclose(fp);
    out.resize(got);
    return out;
}

static bool has_substr_ci(const std::string &haystack, const char *needle)
{
    std::string h = haystack;
    std::string n = needle ? needle : "";
    for (char &c : h) if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    for (char &c : n) if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    return h.find(n) != std::string::npos;
}

static void populate_dark_fixture_mod(const std::string &mod_dir)
{
    remove_tree_ascii(mod_dir);
    write_str_file(mod_dir, "mod.json",
        "{\n"
        "  \"name\": \"Cyber Sentinel Arsenal\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"uishll01\"\n"
        "  }\n"
        "}\n");

    write_str_file(mod_dir, "entities/sentinel_demon.decl",
        "// Author comment: keep this header across CST edits and Ctrl+Z undo\n"
        "{\n"
        "    type enemy\n"
        "    name \"Sentinel Striker\"\n"
        "    standin imp\n"
        "    toybox yes\n"
        "}\n");

    write_str_file(mod_dir, "materials/sentinel_coil.decl",
        "{\n"
        "    type layered\n"
        "    alphatest 0.5\n"
        "}\n");

    /* Intentional Layer 1 fixable fault: missing `api = 1` header */
    write_str_file(mod_dir, "scripts/main.lua",
        "on.map_start(function()\n"
        "    if net.is_host() then\n"
        "        net.set_var(\"booted\", true)\n"
        "    end\n"
        "end)\n");

    /* .studio/sources/ should appear in tree; .studio/ledger/ and .studio/local/ stay internal */
    write_str_file(mod_dir, ".studio/sources/models/blade.obj",
        "v -10 -10 0\nv 10 -10 0\nv 0 10 30\nf 1 2 3\n");
    write_str_file(mod_dir, ".studio/ledger/cook-state.json", "{}\n");

    /* Staged AI Proposal to exercise Split Before/After Proposal Review + Accept */
    write_str_file(mod_dir, ".studio/local/proposals/prop_test_01.json",
        "{\n"
        "  \"proposal_id\": \"prop_test_01\",\n"
        "  \"rel_path\": \"materials/sentinel_coil.decl\",\n"
        "  \"author_agent\": \"doomforge-mcp\",\n"
        "  \"rationale\": \"Enable two-sided rendering on coil card\",\n"
        "  \"before_text\": \"{\\n    type layered\\n    alphatest 0.5\\n}\\n\",\n"
        "  \"after_text\": \"{\\n    type layered\\n    alphatest 0.5\\n    twosided yes\\n}\\n\"\n"
        "}\n");
}

static void populate_light_fixture_mod(const std::string &mod_dir)
{
    remove_tree_ascii(mod_dir);
    write_str_file(mod_dir, "mod.json",
        "{\n"
        "  \"name\": \"Light Theme Verification Mod\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"uishll02\"\n"
        "  }\n"
        "}\n");

    write_str_file(mod_dir, "entities/sentinel_weapon.decl",
        "// Weapon declaration comment preserved by CST\n"
        "{\n"
        "    type weapon\n"
        "    name \"Plasma Repeater\"\n"
        "}\n");

    /* Intentional Layer 2 fixable fault: zeroed color2 on basicemissive material */
    write_str_file(mod_dir, "materials/dead_emissive.decl",
        "{\n"
        "\tstageprogram\t\"basicemissive\"\n"
        "\tcolor2\t{ 0, 0, 0, 1 }\n"
        "}\n");

    write_str_file(mod_dir, "scripts/main.lua",
        "api = 1\n"
        "on.map_start(function() end)\n");
}

} /* namespace */

int main(int argc, char **argv)
{
    const char *explicit_doom = nullptr;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--doom") == 0 && i + 1 < argc) {
            explicit_doom = argv[++i];
        }
    }

    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64] = {0};
    snprintf(root_buf, sizeof(root_buf), "%sdf_ui_shell_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    std::string work_root(root_buf);
    remove_tree_ascii(work_root);
    CreateDirectoryA(work_root.c_str(), nullptr);

    /* -------------------------------------------------------------------------
     * PASS 1: Dark Theme ("dark") End-to-End Headless WebView2 IDE Verification
     * ------------------------------------------------------------------------- */
    std::string dark_mod = work_root + "\\mod_dark";
    std::string dark_dump = work_root + "\\receipt_dark.json";
    populate_dark_fixture_mod(dark_mod);

    {
        df_ui_opts_t opts = {};
        opts.mod_dir = dark_mod.c_str();
        opts.doom_root = explicit_doom;
        opts.theme = "dark";
        opts.prefer_warp = 1;
        opts.headless_smoke = 1;
        opts.headless_dump_json_path = dark_dump.c_str();
        opts.width = 1440;
        opts.height = 900;

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_ui_run(&opts, &diags);
        if (!ok) {
            for (size_t i = 0; i < diags.count; i++) {
                fprintf(stderr, "dark ui diag [%s]: %s\n",
                        diags.items[i].code ? diags.items[i].code : "",
                        diags.items[i].message ? diags.items[i].message : "");
            }
        }
        CHECK(ok == 1, "df_ui_run headless_smoke succeeded in dark theme");
        CHECK(diags.error_count == 0, "Zero fatal diagnostics in dark theme run");
        df_diag_list_free(&diags);

        std::string receipt = read_str_file(dark_dump);
        CHECK(!receipt.empty(), "Dark theme JSON verification receipt written to disk");
        CHECK(receipt.find("\"ok\":true") != std::string::npos, "Dark receipt reports ok=true");
        CHECK(receipt.find("\"theme\":\"dark\"") != std::string::npos, "Dark receipt reports theme=dark");
        CHECK(receipt.find("\"htmlHasDarkClass\":true") != std::string::npos, "HTML root has .dark class");

        /* Assert exact studio.css :root.dark custom property tokens */
        CHECK(has_substr_ci(receipt, "\"bg\":\"#191a1d\""), "Dark studio.css --bg == #191a1d");
        CHECK(has_substr_ci(receipt, "\"chrome\":\"#232428\""), "Dark studio.css --chrome == #232428");
        CHECK(has_substr_ci(receipt, "\"panel\":\"#26272b\""), "Dark studio.css --panel == #26272b");
        CHECK(has_substr_ci(receipt, "\"panel2\":\"#2b2d31\""), "Dark studio.css --panel2 == #2b2d31");
        CHECK(has_substr_ci(receipt, "\"border\":\"#33353b\""), "Dark studio.css --border == #33353b");
        CHECK(has_substr_ci(receipt, "\"text\":\"#e7e8ea\""), "Dark studio.css --text == #e7e8ea");
        CHECK(has_substr_ci(receipt, "\"accent\":\"#4a9eff\""), "Dark studio.css --accent == #4a9eff");
        CHECK(has_substr_ci(receipt, "\"danger\":\"#c9483d\""), "Dark studio.css --danger == #c9483d");
        CHECK(has_substr_ci(receipt, "\"ok\":\"#6aa84f\""), "Dark studio.css --ok == #6aa84f");

        /* Assert shared snapmap-plus JS modules & all DOM panes */
        CHECK(receipt.find("\"declSchema\":true") != std::string::npos, "Shared schema_slice.js loaded");
        CHECK(receipt.find("\"snapmapDecl\":true") != std::string::npos, "Shared decl_language.js loaded");
        CHECK(receipt.find("\"typedInspector\":true") != std::string::npos, "Shared typed_inspector.js loaded");
        CHECK(receipt.find("\"timelineCanvas\":true") != std::string::npos, "Shared timeline_canvas.js loaded");
        CHECK(receipt.find("\"pageKeys\":true") != std::string::npos, "Shared page_keys.js loaded");
        CHECK(receipt.find("\"publishingKey\":true") != std::string::npos, "Shared publishing_key.js loaded");
        CHECK(receipt.find("\"modalsChecked\":true") != std::string::npos, "New Mod Wizard 7 templates verified");

        /* Assert 7-layer audit -> 1-Click Quick-Fix -> green re-audit */
        CHECK(receipt.find("\"clicked\":true") != std::string::npos, "1-Click Quick-Fix button clicked in Problems drawer");
        CHECK(receipt.find("\"passedAfter\":true") != std::string::npos, "Mod passed 7-layer re-audit after Quick-Fix");

        /* Assert CST edit + comment preservation + Ctrl+Z Undo round-trip */
        CHECK(receipt.find("\"valApplied\":true") != std::string::npos, "CST property edit applied value");
        CHECK(receipt.find("\"commentsPreserved\":true") != std::string::npos, "CST property edit preserved // comments");
        CHECK(receipt.find("\"undoRestoredExact\":true") != std::string::npos, "Ctrl+Z Undo restored exact pre-edit bytes");

        /* Assert AI Proposal Review banner & acceptance */
        CHECK(receipt.find("\"bannerVisible\":true") != std::string::npos, "AI Proposal Review banner rendered");
        CHECK(receipt.find("\"acceptedOk\":true") != std::string::npos, "AI Proposal accepted cleanly");

        /* Verify on-disk mutations persisted cleanly */
        std::string fixed_lua = read_str_file(dark_mod + "\\scripts\\main.lua");
        CHECK(fixed_lua.find("api = 1") == 0, "1-Click Quick-Fix persisted 'api = 1' to scripts/main.lua");

        std::string ent_after = read_str_file(dark_mod + "\\entities\\sentinel_demon.decl");
        CHECK(ent_after.find("// Author comment:") != std::string::npos, "Decl comment intact on disk after CST edit + Undo");
        CHECK(ent_after.find("Sentinel Striker") != std::string::npos, "Original decl name restored on disk by Undo");
    }

    /* -------------------------------------------------------------------------
     * PASS 2: Light Theme ("light") End-to-End Headless WebView2 IDE Verification
     * ------------------------------------------------------------------------- */
    std::string light_mod = work_root + "\\mod_light";
    std::string light_dump = work_root + "\\receipt_light.json";
    populate_light_fixture_mod(light_mod);

    {
        df_ui_opts_t opts = {};
        opts.mod_dir = light_mod.c_str();
        opts.doom_root = explicit_doom;
        opts.theme = "light";
        opts.prefer_warp = 1;
        opts.headless_smoke = 1;
        opts.headless_dump_json_path = light_dump.c_str();
        opts.width = 1440;
        opts.height = 900;

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_ui_run(&opts, &diags);
        if (!ok) {
            for (size_t i = 0; i < diags.count; i++) {
                fprintf(stderr, "light ui diag [%s]: %s\n",
                        diags.items[i].code ? diags.items[i].code : "",
                        diags.items[i].message ? diags.items[i].message : "");
            }
        }
        CHECK(ok == 1, "df_ui_run headless_smoke succeeded in light theme");
        CHECK(diags.error_count == 0, "Zero fatal diagnostics in light theme run");
        df_diag_list_free(&diags);

        std::string receipt = read_str_file(light_dump);
        CHECK(!receipt.empty(), "Light theme JSON verification receipt written to disk");
        CHECK(receipt.find("\"ok\":true") != std::string::npos, "Light receipt reports ok=true");
        CHECK(receipt.find("\"theme\":\"light\"") != std::string::npos, "Light receipt reports theme=light");
        CHECK(receipt.find("\"htmlHasDarkClass\":false") != std::string::npos, "HTML root omits .dark class in light theme");

        /* Assert exact studio.css :root (light) custom property tokens */
        CHECK(has_substr_ci(receipt, "\"bg\":\"#eef0f3\""), "Light studio.css --bg == #eef0f3");
        CHECK(has_substr_ci(receipt, "\"chrome\":\"#f7f8fa\""), "Light studio.css --chrome == #f7f8fa");
        CHECK(has_substr_ci(receipt, "\"panel\":\"#ffffff\""), "Light studio.css --panel == #ffffff");
        CHECK(has_substr_ci(receipt, "\"panel2\":\"#fbfbfc\""), "Light studio.css --panel2 == #fbfbfc");
        CHECK(has_substr_ci(receipt, "\"border\":\"#e4e6ea\""), "Light studio.css --border == #e4e6ea");
        CHECK(has_substr_ci(receipt, "\"text\":\"#1b1d21\""), "Light studio.css --text == #1b1d21");
        CHECK(has_substr_ci(receipt, "\"accent\":\"#2f7ad6\""), "Light studio.css --accent == #2f7ad6");
        CHECK(has_substr_ci(receipt, "\"danger\":\"#a3352f\""), "Light studio.css --danger == #a3352f");
        CHECK(has_substr_ci(receipt, "\"ok\":\"#3f8a35\""), "Light studio.css --ok == #3f8a35");

        /* Assert Layer 2 zero_color2 Quick-Fix -> green re-audit + CST edit/undo */
        CHECK(receipt.find("\"clicked\":true") != std::string::npos, "Light run clicked 1-Click Quick-Fix on L2_ZERO_COLOR2");
        CHECK(receipt.find("\"passedAfter\":true") != std::string::npos, "Light run passed 7-layer re-audit after Quick-Fix");
        CHECK(receipt.find("\"undoRestoredExact\":true") != std::string::npos, "Light run CST edit + Undo round-trip passed");

        std::string fixed_mat = read_str_file(light_mod + "\\materials\\dead_emissive.decl");
        CHECK(fixed_mat.find("0, 0, 0") == std::string::npos, "L2_ZERO_COLOR2 repaired on disk by 1-Click Quick-Fix");
    }

    remove_tree_ascii(work_root);

    printf("[ui_shell_test] %d checks executed, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
