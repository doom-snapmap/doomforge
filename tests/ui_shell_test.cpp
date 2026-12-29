/* ui_shell_test.cpp -- Automated end-to-end verification of the Win32/C++20 + WebView2
 * Doomforge Desktop Studio Shell across both "dark" and "light" studio.css themes.
 * Exercises:
 *  1. Product-boundary enforcement (no duplicated Workshop publishing, publishing keys,
 *     or in-map entity timeline canvas; clean \\.\pipe\doomforge-studio workspace switch).
 *  2. Calm Snapmap+-style .menubar (File, Tools, View, Settings) & focused modals
 *     (Settings left-rail, Import Asset across DCC + 5 games, Budget & Engine Pools, New Mod).
 *  3. Creator-language tabs, flush docked split panes with draggable splitters, studio-grade
 *     3D viewport (camera presets, shading passes, gizmo overlays), Right-Pane Visual | Code |
 *     Properties sub-tabs with a two-column property grid, Ctrl+K command palette, and the
 *     flush Problems | Build Output | Lua Debugger bottom dock.
 *  4. 7-layer build-check -> Quick-Fix -> green re-audit, CST comment-preserving edit +
 *     File -> Undo round-trip, AI Proposal Review, and 6 full-window 1440x900 PNG captures.
 * Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#include "ui/df_ui.h"
#include "cli/df_cli.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"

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

static bool read_binary_file(const std::string &full_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = nullptr;
    if (fopen_s(&fp, full_path.c_str(), "rb") != 0 || !fp) return false;
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz <= 0) {
        fclose(fp);
        return false;
    }
    out.resize((size_t)sz);
    size_t got = fread(out.data(), 1, (size_t)sz, fp);
    fclose(fp);
    out.resize(got);
    return !out.empty();
}

static bool verify_png_1440x900(const std::string &png_path)
{
    std::vector<uint8_t> bytes;
    if (!read_binary_file(png_path, bytes) || bytes.size() < 4096) return false;
    static const uint8_t kPngMagic[8] = { 0x89, 'P', 'N', 'G', 0x0D, 0x0A, 0x1A, 0x0A };
    if (memcmp(bytes.data(), kPngMagic, 8) != 0) return false;
    if (memcmp(bytes.data() + 12, "IHDR", 4) != 0) return false;
    uint32_t w = ((uint32_t)bytes[16] << 24) | ((uint32_t)bytes[17] << 16) |
                 ((uint32_t)bytes[18] << 8)  |  (uint32_t)bytes[19];
    uint32_t h = ((uint32_t)bytes[20] << 24) | ((uint32_t)bytes[21] << 16) |
                 ((uint32_t)bytes[22] << 8)  |  (uint32_t)bytes[23];
    return (w == 1440u && h == 900u);
}

static bool has_substr_ci(const std::string &haystack, const char *needle)
{
    std::string h = haystack;
    std::string n = needle ? needle : "";
    for (char &c : h) if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    for (char &c : n) if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    return h.find(n) != std::string::npos;
}

static std::string escape_json_str(const std::string &s)
{
    std::string out;
    for (char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else out.push_back(c);
    }
    return out;
}

static void write_sentinel_relic_obj(const std::string &mod_dir)
{
    /* Real 3D UAC/Sentinel energy pylon + floating containment ring + beveled plinth with explicit normals & UVs */
    std::string obj = "# Sentinel Energy Relic 3D Asset\no sentinel_relic\n";
    int v_cnt = 0, vt_cnt = 0, vn_cnt = 0;
    const int N = 16;
    const float kPi = 3.1415926535f;

    auto emit_frustum = [&](float r0, float r1, float z0, float z1, const char *mtl) {
        obj += std::string("usemtl ") + mtl + "\n";
        char line[192];
        float dz = z1 - z0;
        float dr = r0 - r1;
        float sl = sqrtf(dz * dz + dr * dr);
        float nr = (sl > 1e-4f) ? (dz / sl) : 1.0f;
        float nz = (sl > 1e-4f) ? (dr / sl) : 0.0f;

        /* Side wall vertices with smooth radial normals */
        int side_v = v_cnt + 1, side_vt = vt_cnt + 1, side_vn = vn_cnt + 1;
        for (int i = 0; i <= N; i++) {
            float a = ((float)i / (float)N) * 2.0f * kPi;
            float ca = cosf(a), sa = sinf(a);
            float u = (float)i / (float)N;
            snprintf(line, sizeof(line),
                     "v %.3f %.3f %.3f\nv %.3f %.3f %.3f\nvt %.3f 0.000\nvt %.3f 1.000\nvn %.4f %.4f %.4f\n",
                     ca * r0, sa * r0, z0, ca * r1, sa * r1, z1, u, u, ca * nr, sa * nr, nz);
            obj += line;
            v_cnt += 2;
            vt_cnt += 2;
            vn_cnt += 1;
        }
        for (int i = 0; i < N; i++) {
            int b0 = side_v + 2 * i, t0 = b0 + 1;
            int b1 = side_v + 2 * (i + 1), t1 = b1 + 1;
            int tb0 = side_vt + 2 * i, tt0 = tb0 + 1;
            int tb1 = side_vt + 2 * (i + 1), tt1 = tb1 + 1;
            int n0 = side_vn + i, n1 = side_vn + i + 1;
            snprintf(line, sizeof(line),
                     "f %d/%d/%d %d/%d/%d %d/%d/%d\nf %d/%d/%d %d/%d/%d %d/%d/%d\n",
                     b0, tb0, n0, b1, tb1, n1, t1, tt1, n1,
                     b0, tb0, n0, t1, tt1, n1, t0, tt0, n0);
            obj += line;
        }

        /* Flat bottom & top caps with crisp vertical normals */
        snprintf(line, sizeof(line), "vn 0.0000 0.0000 -1.0000\nvn 0.0000 0.0000 1.0000\n");
        obj += line;
        int n_bot = vn_cnt + 1, n_top = vn_cnt + 2;
        vn_cnt += 2;

        snprintf(line, sizeof(line), "v 0.000 0.000 %.3f\nv 0.000 0.000 %.3f\nvt 0.500 0.500\n", z0, z1);
        obj += line;
        int c_bot = v_cnt + 1, c_top = v_cnt + 2, tc = vt_cnt + 1;
        v_cnt += 2;
        vt_cnt += 1;

        int rim_vt = vt_cnt + 1;
        for (int i = 0; i <= N; i++) {
            float a = ((float)i / (float)N) * 2.0f * kPi;
            snprintf(line, sizeof(line), "vt %.3f %.3f\n", 0.5f + 0.5f * cosf(a), 0.5f + 0.5f * sinf(a));
            obj += line;
            vt_cnt += 1;
        }
        for (int i = 0; i < N; i++) {
            int b0 = side_v + 2 * i, t0 = b0 + 1;
            int b1 = side_v + 2 * (i + 1), t1 = b1 + 1;
            int r0_uv = rim_vt + i, r1_uv = rim_vt + i + 1;
            snprintf(line, sizeof(line),
                     "f %d/%d/%d %d/%d/%d %d/%d/%d\nf %d/%d/%d %d/%d/%d %d/%d/%d\n",
                     c_bot, tc, n_bot, b1, r1_uv, n_bot, b0, r0_uv, n_bot,
                     c_top, tc, n_top, t0, r0_uv, n_top, t1, r1_uv, n_top);
            obj += line;
        }
    };
    emit_frustum(26.0f, 23.0f, 0.0f, 8.0f, "materials/sentinel_plinth");
    emit_frustum(23.0f, 15.0f, 8.0f, 16.0f, "materials/sentinel_plinth");
    emit_frustum(11.0f, 15.0f, 16.0f, 46.0f, "materials/sentinel_coil");
    emit_frustum(15.0f, 3.5f, 46.0f, 74.0f, "materials/sentinel_coil");
    emit_frustum(27.0f, 27.0f, 41.0f, 47.0f, "materials/sentinel_ring");

    write_str_file(mod_dir, ".studio/sources/models/sentinel_relic.obj", obj.c_str());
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

    write_str_file(mod_dir, "entities/sentinel_striker.decl",
        "// Author comment: keep this header across CST edits and Ctrl+Z undo\n"
        "{\n"
        "    type enemy\n"
        "    name \"Sentinel Striker\"\n"
        "    standin imp\n"
        "    toybox yes\n"
        "}\n");

    write_str_file(mod_dir, "scripts/sentinel_striker.lua",
        "api = 1\n"
        "on.spawn(\"sentinel_striker\", function(ent)\n"
        "    if net.is_host() then\n"
        "        net.set_var(\"striker_ready\", true)\n"
        "    end\n"
        "end)\n");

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

    write_str_file(mod_dir, ".studio/ledger/cook-state.json", "{}\n");
    write_sentinel_relic_obj(mod_dir);

    /* Stage real production AI Proposal via df_coedit_propose_change */
    const char *proposed_mat =
        "{\n"
        "    type layered\n"
        "    alphatest 0.5\n"
        "    twosided yes\n"
        "}\n";
    char prop_id[128] = {0};
    df_diag_list_t pdiags;
    df_diag_list_init(&pdiags);
    df_coedit_propose_change(mod_dir.c_str(), "materials/sentinel_coil.decl",
                             reinterpret_cast<const unsigned char *>(proposed_mat),
                             strlen(proposed_mat), "doomforge-mcp",
                             "Enable two-sided rendering on coil card",
                             prop_id, sizeof(prop_id), &pdiags);
    df_diag_list_free(&pdiags);
}

static void populate_light_fixture_mod(const std::string &mod_dir)
{
    remove_tree_ascii(mod_dir);
    write_str_file(mod_dir, "mod.json",
        "{\n"
        "  \"name\": \"Foundry Bastion Arena\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"uishll02\"\n"
        "  }\n"
        "}\n");

    write_str_file(mod_dir, "entities/foundry_guardian.decl",
        "// Arena guardian comment preserved by CST\n"
        "{\n"
        "    type enemy\n"
        "    name \"Foundry Guardian\"\n"
        "    standin hellknight\n"
        "    toybox yes\n"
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
    write_sentinel_relic_obj(mod_dir);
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

    /* Determine target screenshot directory (caller env var or ephemeral folder under work_root) */
    char env_shot_dir[1400] = {0};
    bool caller_set_shot_dir = (GetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", env_shot_dir, sizeof(env_shot_dir)) > 0 && env_shot_dir[0]);
    std::string shot_dir = caller_set_shot_dir ? std::string(env_shot_dir) : (work_root + "\\screenshots");
    CreateDirectoryA(shot_dir.c_str(), nullptr);
    if (!caller_set_shot_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", shot_dir.c_str());
    }

    /* -------------------------------------------------------------------------
     * PASS 1: Dark Theme ("dark") End-to-End Headless WebView2 + Studio Pipe +
     *         Screenshots 1, 2, 4 (Files/Code, Actors Visual, Settings Modal)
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

        /* Assert shared snapmap-plus JS modules & strict product-boundary removals */
        CHECK(receipt.find("\"declSchema\":true") != std::string::npos, "Shared schema_slice.js loaded");
        CHECK(receipt.find("\"snapmapDecl\":true") != std::string::npos, "Shared decl_language.js loaded");
        CHECK(receipt.find("\"typedInspector\":true") != std::string::npos, "Shared typed_inspector.js loaded");
        CHECK(receipt.find("\"pageKeys\":true") != std::string::npos, "Shared page_keys.js loaded");
        CHECK(receipt.find("\"noPublishBtn\":true") != std::string::npos, "Removed duplicated Workshop #btnPublish");
        CHECK(receipt.find("\"noReloadInDoomBtn\":true") != std::string::npos, "Removed cross-product Reload in DOOM buttons");
        CHECK(receipt.find("\"noLivelinkStatus\":true") != std::string::npos, "Removed live-link status indicator");
        CHECK(receipt.find("\"hasSaveModAsModal\":true") != std::string::npos, "Added standalone Save Mod As modal");
        CHECK(receipt.find("\"hasAddToModModal\":true") != std::string::npos, "Added unified Add to Mod modal");
        CHECK(receipt.find("\"noExplorerMountsTab\":true") != std::string::npos, "Removed Mounts tab from Explorer UI");
        CHECK(receipt.find("\"noLegacyDomainTabstrip\":true") != std::string::npos, "Removed legacy 8-category #domainTabstrip");
        CHECK(receipt.find("\"noBottomDockCoopSim\":true") != std::string::npos, "Removed 2D 3-dot bottom-dock Co-op Simulator");
        CHECK(receipt.find("\"noPublishModal\":true") != std::string::npos, "Removed duplicated #publishModal");
        CHECK(receipt.find("\"noPubKeyModal\":true") != std::string::npos, "Removed duplicated #pubKeyModal");
        CHECK(receipt.find("\"noPublishingKeyGlobal\":true") != std::string::npos, "Removed /shared/publishing_key.js");
        CHECK(receipt.find("\"noTimelineCanvasMount\":true") != std::string::npos, "Removed misplaced #fxTimelineMount");
        CHECK(receipt.find("\"noTabstripBudgetCramBar\":true") != std::string::npos, "Removed squished #budgetStrip from tabstrip");

        /* Assert menus, modals, sub-tabs, Quick-Fix, CST edit+undo, AI Proposal, and pipe switch */
        CHECK(receipt.find("\"menusChecked\":true") != std::string::npos, "File, Tools, and View menus verified");
        CHECK(receipt.find("\"modalsChecked\":true") != std::string::npos, "Settings, Import Asset, Budget, and New Mod modals verified");
        CHECK(receipt.find("\"subTabsChecked\":true") != std::string::npos, "Visual | Code | Properties sub-tabs & unobstructed 3D viewport verified");
        CHECK(receipt.find("\"clicked\":true") != std::string::npos, "Quick-Fix button clicked in Problems drawer");
        CHECK(receipt.find("\"passedAfter\":true") != std::string::npos, "Mod passed 7-layer re-audit after Quick-Fix");
        CHECK(receipt.find("\"collapsedAfterClean\":true") != std::string::npos, "Problems drawer collapsed to 28px bar at 0 diagnostics");
        CHECK(receipt.find("\"valApplied\":true") != std::string::npos, "CST property edit applied value");
        CHECK(receipt.find("\"commentsPreserved\":true") != std::string::npos, "CST property edit preserved // comments");
        CHECK(receipt.find("\"undoRestoredExact\":true") != std::string::npos, "Undo restored exact pre-edit bytes");
        CHECK(receipt.find("\"bannerVisible\":true") != std::string::npos, "AI Proposal Review banner rendered");
        CHECK(receipt.find("\"acceptedOk\":true") != std::string::npos, "AI Proposal accepted cleanly");

        /* Phase 5.1 flush IDE shell, splitters, property grid, palette, dock, viewport */
        CHECK(receipt.find("\"noFloatingViewportPill\":true") != std::string::npos, "Removed floating viewport caption pill");
        CHECK(receipt.find("\"flushRadiiOk\":true") != std::string::npos, "Explorer, Viewport, Inspector and Bottom Dock are flush with 0px radius");
        CHECK(receipt.find("\"splitterDragOk\":true") != std::string::npos, "Explorer splitter drag resized pane by 60px");
        CHECK(receipt.find("\"splitterResetOk\":true") != std::string::npos, "Splitter double-click restored default width");
        CHECK(receipt.find("\"explorerToggleOk\":true") != std::string::npos, "Ctrl+B collapsed and restored the Explorer");
        CHECK(receipt.find("\"bottomToggleOk\":true") != std::string::npos, "Ctrl+J expanded and collapsed the bottom dock");
        CHECK(receipt.find("\"docTabsOk\":true") != std::string::npos, "Multi-tab #docTabstrip, mod.json Overview, full-width Code IDE, and Peek Compiled verified");
        CHECK(receipt.find("\"unitAssetsOk\":true") != std::string::npos, "Dark Unit-Slice Assets explorer, multi-file composite Asset Tab, member switch, and 64-hex Slice Closure verified");
        CHECK(receipt.find("\"dockTabsOk\":true") != std::string::npos, "Build Output bottom dock and Play Sandbox center stage verified");
        CHECK(receipt.find("\"propGridOk\":true") != std::string::npos, "Two-column property grid: enums, toggles, 38% labels, filter, reset");
        CHECK(receipt.find("\"viewportExtrasOk\":true") != std::string::npos, "Camera presets and wireframe/socket overlays rendered");
        CHECK(receipt.find("\"paletteOpenOk\":true") != std::string::npos, "Ctrl+K command palette opened with results");
        CHECK(receipt.find("\"paletteNavOk\":true") != std::string::npos, "Command palette fuzzy-navigated to Worlds");
        CHECK(receipt.find("\"paletteFileOk\":true") != std::string::npos, "Command palette quick-opened the entity declaration");

        /* Frameless Snapmap+ window chrome, zero-robot stage, & 60-144 FPS WebGL2 perf gates */
        CHECK(receipt.find("\"winControlsFlushRight\":true") != std::string::npos, "Dark frameless .win-controls flush at top-right of #topCommandBar");
        CHECK(receipt.find("\"maximizeToggleOk\":true") != std::string::npos, "Dark #winMax toggles windowState & hides 8 .rz resize strips");
        CHECK(receipt.find("\"zeroRobotOk\":true") != std::string::npos, "Dark zero-robot gate: 0 tris on mod.json/unlinked decl, >0 tris on real .obj");
        CHECK(receipt.find("\"worldsViewportOk\":true") != std::string::npos, "Dark Worlds tab renders active 3D world geometry (tris > 0)");
        CHECK(receipt.find("\"webglPerfOk\":true") != std::string::npos, "Dark WebGL2 30-step orbit < 8 ms/frame with 0 /api/viewport.rgba fetches");

        CHECK(receipt.find("\"standaloneSaveAs\":{\"tested\":true,\"ok\":true,\"clean\":true") != std::string::npos,
              "Standalone Save Mod As clean export verified without cross-product pipes");
        remove_tree_ascii(dark_mod + "_clean_export");

        /* Verify on-disk mutations persisted cleanly */
        std::string fixed_lua = read_str_file(dark_mod + "\\scripts\\main.lua");
        CHECK(fixed_lua.find("api = 1") == 0, "Quick-Fix persisted 'api = 1' to scripts/main.lua");

        std::string ent_after = read_str_file(dark_mod + "\\entities\\sentinel_striker.decl");
        CHECK(ent_after.find("// Author comment:") != std::string::npos, "Decl comment intact on disk after CST edit + Undo");
        CHECK(ent_after.find("Sentinel Striker") != std::string::npos, "Original decl name restored on disk by Undo");
    }

    /* -------------------------------------------------------------------------
     * PASS 2: Light Theme ("light") End-to-End Headless WebView2 +
     *         Screenshot 3 (Worlds Visual + Full-Height 3D Viewport in Light Theme)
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
        CHECK(receipt.find("\"clicked\":true") != std::string::npos, "Light run clicked Quick-Fix on L2_ZERO_COLOR2");
        CHECK(receipt.find("\"passedAfter\":true") != std::string::npos, "Light run passed 7-layer re-audit after Quick-Fix");
        CHECK(receipt.find("\"undoRestoredExact\":true") != std::string::npos, "Light run CST edit + Undo round-trip passed");
        CHECK(receipt.find("\"flushRadiiOk\":true") != std::string::npos, "Light run flush 0px-radius docked panes");
        CHECK(receipt.find("\"splitterDragOk\":true") != std::string::npos, "Light run splitter drag");
        CHECK(receipt.find("\"propGridOk\":true") != std::string::npos, "Light run two-column property grid");
        CHECK(receipt.find("\"paletteNavOk\":true") != std::string::npos, "Light run command palette navigation");
        CHECK(receipt.find("\"noLegacyDomainTabstrip\":true") != std::string::npos, "Light run removed legacy #domainTabstrip");
        CHECK(receipt.find("\"noBottomDockCoopSim\":true") != std::string::npos, "Light run removed bottom-dock Co-op Simulator");
        CHECK(receipt.find("\"docTabsOk\":true") != std::string::npos, "Light run multi-tab #docTabstrip & Peek Compiled");
        CHECK(receipt.find("\"unitAssetsOk\":true") != std::string::npos, "Light run Unit-Slice Assets explorer & 64-hex Slice Closure verified");
        CHECK(receipt.find("\"dockTabsOk\":true") != std::string::npos, "Light run bottom dock & Play Sandbox tab");
        CHECK(receipt.find("\"winControlsFlushRight\":true") != std::string::npos, "Light frameless .win-controls flush at top-right");
        CHECK(receipt.find("\"zeroRobotOk\":true") != std::string::npos, "Light zero-robot gate passed");
        CHECK(receipt.find("\"worldsViewportOk\":true") != std::string::npos, "Light Worlds tab renders active 3D world geometry (tris > 0)");
        CHECK(receipt.find("\"webglPerfOk\":true") != std::string::npos, "Light WebGL2 30-step orbit < 8 ms/frame with 0 HTTP fetches");

        std::string fixed_mat = read_str_file(light_mod + "\\materials\\dead_emissive.decl");
        CHECK(fixed_mat.find("0, 0, 0") == std::string::npos, "L2_ZERO_COLOR2 repaired on disk by Quick-Fix");
    }

    /* -------------------------------------------------------------------------
     * PASS 3 & 4: True Cold Launch (No Mod Open) in Dark & Light Themes
     * ------------------------------------------------------------------------- */
    SetEnvironmentVariableA("DOOMFORGE_SMOKE_EMPTY_LAUNCH", "1");
    for (int t = 0; t < 2; t++) {
        const char *th = (t == 0) ? "dark" : "light";
        std::string empty_dump = work_root + (t == 0 ? "\\receipt_empty_dark.json" : "\\receipt_empty_light.json");
        df_ui_opts_t eopts = {};
        eopts.mod_dir = nullptr;
        eopts.doom_root = explicit_doom;
        eopts.theme = th;
        eopts.prefer_warp = 1;
        eopts.headless_smoke = 1;
        eopts.headless_dump_json_path = empty_dump.c_str();
        eopts.width = 1440;
        eopts.height = 900;

        df_diag_list_t ediags;
        df_diag_list_init(&ediags);
        int eok = df_ui_run(&eopts, &ediags);
        df_diag_list_free(&ediags);
        CHECK(eok == 1, "df_ui_run cold-launch (No Mod Open) succeeded");

        std::string ereceipt = read_str_file(empty_dump);
        CHECK(ereceipt.find("\"ok\":true") != std::string::npos &&
              ereceipt.find("\"emptyLaunch\":true") != std::string::npos &&
              ereceipt.find("\"activeModLabel\":\"No Mod Open\"") != std::string::npos &&
              ereceipt.find("\"emptyWorkspaceVisible\":true") != std::string::npos &&
              ereceipt.find("\"docTabstripHidden\":true") != std::string::npos &&
              ereceipt.find("\"viewportHidden\":true") != std::string::npos &&
              ereceipt.find("\"inspectorHidden\":true") != std::string::npos,
              "Cold-launch No Mod Open verified Option B empty workspace, hidden 3D/inspector panes, and .win-controls");
    }
    SetEnvironmentVariableA("DOOMFORGE_SMOKE_EMPTY_LAUNCH", nullptr);

    /* -------------------------------------------------------------------------
     * PASS 5: Explorer Zero-Arg & Drag-and-Drop CLI Entry (df_cli_run)
     * ------------------------------------------------------------------------- */
    SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", nullptr);
    SetEnvironmentVariableA("DOOMFORGE_HEADLESS_SMOKE", "1");
    {
        char exe_arg[] = "doomforge.exe";
        std::string zero_dump = work_root + "\\receipt_zero_arg.json";
        SetEnvironmentVariableA("DOOMFORGE_SMOKE_EMPTY_LAUNCH", "1");
        SetEnvironmentVariableA("DOOMFORGE_HEADLESS_DUMP", zero_dump.c_str());
        char *zero_argv[] = { exe_arg, nullptr };
        int rc0 = df_cli_run(1, zero_argv);
        CHECK(rc0 == 0, "df_cli_run(0 args) launched desktop IDE cleanly");
        std::string r0 = read_str_file(zero_dump);
        CHECK(r0.find("\"ok\":true") != std::string::npos &&
              r0.find("\"emptyLaunch\":true") != std::string::npos,
              "df_cli_run(0 args) verified empty launch receipt");
        SetEnvironmentVariableA("DOOMFORGE_SMOKE_EMPTY_LAUNCH", nullptr);

        std::string drop_dir_mod = work_root + "\\mod_drop_dir";
        populate_light_fixture_mod(drop_dir_mod);
        std::string dir_dump = work_root + "\\receipt_drop_dir.json";
        SetEnvironmentVariableA("DOOMFORGE_HEADLESS_DUMP", dir_dump.c_str());
        std::vector<char> dir_buf(drop_dir_mod.begin(), drop_dir_mod.end());
        dir_buf.push_back('\0');
        char *dir_argv[] = { exe_arg, dir_buf.data(), nullptr };
        int rc_dir = df_cli_run(2, dir_argv);
        CHECK(rc_dir == 0, "df_cli_run(<mod-dir>) launched desktop IDE cleanly");
        std::string r_dir = read_str_file(dir_dump);
        CHECK(r_dir.find("\"ok\":true") != std::string::npos &&
              has_substr_ci(r_dir, "mod_drop_dir") &&
              r_dir.find("entities/foundry_guardian.decl") != std::string::npos,
              "df_cli_run(<mod-dir>) opened Foundry Bastion Arena");

        std::string drop_json_mod = work_root + "\\mod_drop_json";
        populate_light_fixture_mod(drop_json_mod);
        std::string json_dump = work_root + "\\receipt_drop_modjson.json";
        SetEnvironmentVariableA("DOOMFORGE_HEADLESS_DUMP", json_dump.c_str());
        std::string drop_json_arg = drop_json_mod + "\\mod.json";
        std::vector<char> json_buf(drop_json_arg.begin(), drop_json_arg.end());
        json_buf.push_back('\0');
        char *json_argv[] = { exe_arg, json_buf.data(), nullptr };
        int rc_json = df_cli_run(2, json_argv);
        CHECK(rc_json == 0, "df_cli_run(<mod.json>) launched desktop IDE cleanly");
        std::string r_json = read_str_file(json_dump);
        CHECK(r_json.find("\"ok\":true") != std::string::npos &&
              has_substr_ci(r_json, "mod_drop_json") &&
              r_json.find("entities/foundry_guardian.decl") != std::string::npos,
              "df_cli_run(<mod.json>) opened Foundry Bastion Arena");
    }
    SetEnvironmentVariableA("DOOMFORGE_HEADLESS_SMOKE", nullptr);
    SetEnvironmentVariableA("DOOMFORGE_HEADLESS_DUMP", nullptr);
    SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", shot_dir.c_str());

    /* Verify all full-window 1440x900 PNG screenshots were captured cleanly */
    static const char *const kShots[] = {
        "doomforge_clean_files_dark.png",
        "doomforge_unit_assets_dark.png",
        "doomforge_unit_closure_light.png",
        "doomforge_mod_overview_dark.png",
        "doomforge_code_ide_dark.png",
        "doomforge_sandbox_dark.png",
        "doomforge_add_to_mod_dark.png",
        "doomforge_clean_properties_dark.png",
        "doomforge_clean_actors_dark.png",
        "doomforge_clean_cmdpalette_dark.png",
        "doomforge_clean_settings_dark.png",
        "doomforge_clean_worlds_light.png",
        "doomforge_empty_stage_dark.png",
        "doomforge_empty_stage_light.png",
        "doomforge_webgl_asset_dark.png",
        "doomforge_webgl_asset_light.png",
        "doomforge_webgl_normals_wire_dark.png"
    };
    for (const char *shot : kShots) {
        std::string label = std::string("Captured 1440x900 PNG: ") + shot;
        CHECK(verify_png_1440x900(shot_dir + "\\" + shot), label.c_str());
    }

    if (!caller_set_shot_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", nullptr);
    }
    remove_tree_ascii(work_root);

    printf("[ui_shell_test] %d checks executed, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
