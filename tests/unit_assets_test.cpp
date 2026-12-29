/* unit_assets_test.cpp -- End-to-end verification of canonical modunit Unit-Slice
 * Asset cataloging, helper-entity folding, HUD/player catalog units, unreferenced-file
 * detection, cryptographic Format-2 SHA-256 unit hashes, broken-build draft fallback,
 * and `doomforge inspect <mod-dir> --json` CLI integration.
 * Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <io.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "core/df_core.h"
#include "cli/df_cli.h"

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

static bool has_64_hex_hash_after(const std::string &json, const char *anchor)
{
    size_t p = json.find(anchor);
    if (p == std::string::npos) return false;
    size_t hp = json.find("\"hash\":\"", p);
    if (hp == std::string::npos || hp - p > 600) return false;
    hp += 8;
    if (hp + 64 > json.size() || json[hp + 64] != '"') return false;
    for (size_t i = 0; i < 64; i++) {
        char c = json[hp + i];
        bool ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
        if (!ok) return false;
    }
    return true;
}

} /* namespace */

int main()
{
    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64] = {0};
    snprintf(root_buf, sizeof(root_buf), "%sdf_unit_assets_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    std::string work_root(root_buf);
    remove_tree_ascii(work_root);
    CreateDirectoryA(work_root.c_str(), nullptr);

    std::string mod_dir = work_root + "\\multi_slice_mod";
    CreateDirectoryA(mod_dir.c_str(), nullptr);

    write_str_file(mod_dir, "mod.json",
        "{\n"
        "  \"name\": \"Unit Slice Test Arsenal\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"uatest01\"\n"
        "  }\n"
        "}\n");

    write_str_file(mod_dir, "editor/strings.json",
        "{\n"
        "  \"demon_title\": \"Test Cyber Marauder\",\n"
        "  \"demon_desc\": \"Relentless corrupted sentinel warrior.\"\n"
        "}\n");

    write_str_file(mod_dir, "editor/toybox.json",
        "{\n"
        "  \"tiles\": {\n"
        "    \"demons/marauder_enc\": {\n"
        "      \"template\": \"editor/templates/demons/marauder_enc.decl\",\n"
        "      \"entity\": \"entities/ai/demon/test_marauder\",\n"
        "      \"title\": \"demon_title\",\n"
        "      \"description\": \"demon_desc\"\n"
        "    }\n"
        "  }\n"
        "}\n");

    write_str_file(mod_dir, "editor/templates/demons/marauder_enc.decl",
        "{\n"
        "    inherit = \"snap_ai/encounter_single_imp\";\n"
        "    edit = {\n"
        "        entityDef = \"mods/uatest01/ai/demon/test_marauder\";\n"
        "    }\n"
        "}\n");

    write_str_file(mod_dir, "entities/ai/demon/test_marauder.decl",
        "{\n"
        "    inherit = \"char/demonplayer_baron\";\n"
        "    edit = {\n"
        "        def_projectile = \"mods/uatest01/ai/demon/fragments/gib01\";\n"
        "        mtr_gore = \"mods/uatest01/marauder_armor\";\n"
        "    }\n"
        "}\n");

    write_str_file(mod_dir, "entities/ai/demon/fragments/gib01.decl",
        "{\n"
        "    inherit = \"func/movable_base\";\n"
        "    edit = {\n"
        "        clipModelInfo = { size = { x = 8; y = 8; z = 8; } }\n"
        "    }\n"
        "}\n");

    write_str_file(mod_dir, "materials/marauder_armor.decl",
        "{\n"
        "    type layered\n"
        "    alphatest 0.5\n"
        "}\n");

    write_str_file(mod_dir, "scripts/marauder_ai.lua",
        "api = 1\n"
        "on.spawn(\"ai/demon/test_marauder\", function(e)\n"
        "end)\n");

    write_str_file(mod_dir, "scripts/global_rules.lua",
        "api = 1\n"
        "on.map_start(function()\n"
        "end)\n");

    write_str_file(mod_dir, "player/huds/uac_visor.decl",
        "{\n"
        "    type hud\n"
        "    name \"UAC Tactical Visor\"\n"
        "    script \"scripts/huds/uac_visor.lua\"\n"
        "}\n");

    write_str_file(mod_dir, "scripts/huds/uac_visor.lua",
        "api = 1\n"
        "on.hud_draw(function(dt)\n"
        "end)\n");

    write_str_file(mod_dir, "decls/snapmoduleinfo/foundry_hall.decl",
        "{\n"
        "\tedit = {\n"
        "\t\tmoduleType = \"MODULE_TYPE_C\";\n"
        "\t\tpreviewImage = \"textures/guis/snapmaps/module_icons/hell/ind_totally_blank_room_4x\";\n"
        "\t\tdisplayName = \"Foundry Hall\";\n"
        "\t}\n"
        "}\n");

    write_str_file(mod_dir, "map-modules/foundry_hall.decl",
        "{\n"
        "\tedit = {\n"
        "\t\tmodule = {\n"
        "\t\t\tname = \"modules/mods/uatest01/foundry_hall.map\";\n"
        "\t\t\tbounds = {\n"
        "\t\t\t\tb = {\n"
        "\t\t\t\t\tb[0] = { x = -256; y = -256; z = 0; }\n"
        "\t\t\t\t\tb[1] = { x = 256; y = 256; z = 256; }\n"
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\tportals = { num = 0; }\n"
        "\t\t\tentities = {\n"
        "\t\t\t\tnum = 1;\n"
        "\t\t\t\titem[0] = {\n"
        "\t\t\t\t\tname = \"world\";\n"
        "\t\t\t\t\ttext = \"{\\n\\tinherit = \\\"worldspawn\\\";\\n\\tedit = {\\n\\t}\\n}\";\n"
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "}\n");

    write_str_file(mod_dir, ".studio/worlds/draft_arena.world.json",
        "{\n"
        "  \"name\": \"draft_arena\",\n"
        "  \"brushes\": []\n"
        "}\n");

    write_str_file(mod_dir, "materials/orphan_unused.decl",
        "{\n"
        "    type layered\n"
        "}\n");

    df_core_ctx_t core = {};
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    df_core_init(&core, nullptr, nullptr, &diags);
    df_diag_list_free(&diags);

    /* 1. Fast catalog pass (compute_hashes = 0) + Full SHA-256 hash pass (compute_hashes = 1) */
    df_diag_list_init(&diags);
    char *fast_raw = df_core_inspect_unit_assets_json(&core, mod_dir.c_str(), 0, &diags);
    CHECK(fast_raw != nullptr, "df_core_inspect_unit_assets_json(compute_hashes=0) returned JSON");
    std::string fast_json = fast_raw ? std::string(fast_raw) : std::string();
    free(fast_raw);
    df_diag_list_free(&diags);

    if (fast_json.find("\"buildOk\":true") == std::string::npos) {
        fprintf(stderr, "unit_assets_test fast_json: %s\n", fast_json.c_str());
    }
    CHECK(fast_json.find("\"ok\":true") != std::string::npos, "Fast unit catalog reports ok=true");
    CHECK(fast_json.find("\"buildOk\":true") != std::string::npos, "Fast unit catalog reports buildOk=true");
    CHECK(fast_json.find("\"title\":\"Test Cyber Marauder\"") != std::string::npos,
          "Resolved localized #str_demon_title from editor/strings.json");
    CHECK(fast_json.find("\"primaryFile\":\"entities/ai/demon/test_marauder.decl\"") != std::string::npos,
          "Scored entities/ai/demon/test_marauder.decl as primaryFile over template and gib helper");
    CHECK(fast_json.find("\"entities/ai/demon/fragments/gib01.decl\"") != std::string::npos,
          "Helper gib01.decl folded into parent demon members[]");
    CHECK(fast_json.find("\"root\":\"decls/entitydef/ai/demon/fragments/gib01.decl\"") == std::string::npos &&
          fast_json.find("\"root\":\"entities/ai/demon/fragments/gib01\"") == std::string::npos,
          "Helper gib01.decl is NOT emitted as a top-level unit asset");
    CHECK(fast_json.find("\"scripts/marauder_ai.lua\"") != std::string::npos,
          "Owned script marauder_ai.lua traced into demon unit slice");
    CHECK(fast_json.find("\"root\":\"asset/player_huds/uac_visor\"") != std::string::npos &&
          fast_json.find("\"primaryFile\":\"player/huds/uac_visor.decl\"") != std::string::npos &&
          fast_json.find("\"scripts/huds/uac_visor.lua\"") != std::string::npos,
          "Player HUD unit slice traced with player/huds/uac_visor.decl primaryFile and uac_visor.lua");
    CHECK(fast_json.find("\"root\":\"map-modules/foundry_hall\"") != std::string::npos &&
          fast_json.find("\"kind\":\"module\"") != std::string::npos,
          "Room module unit slice traced as kind=module");
    CHECK(fast_json.find("\"root\":\"support\"") != std::string::npos &&
          fast_json.find("\"title\":\"Shared Mod Support\"") != std::string::npos &&
          fast_json.find("\"scripts/global_rules.lua\"") != std::string::npos,
          "Unowned global_rules.lua traced into Shared Mod Support unit");
    CHECK(fast_json.find("\"kind\":\"draft\"") != std::string::npos &&
          fast_json.find(".studio/worlds/draft_arena.world.json") != std::string::npos,
          "Uncooked .studio/worlds/draft_arena.world.json surfaced as authoring draft unit");
    CHECK(fast_json.find("\"unreferencedFiles\":[\"materials/orphan_unused.decl\"]") != std::string::npos,
          "Orphan material caught in unreferencedFiles");

    df_diag_list_init(&diags);
    char *hash_raw = df_core_inspect_unit_assets_json(&core, mod_dir.c_str(), 1, &diags);
    CHECK(hash_raw != nullptr, "df_core_inspect_unit_assets_json(compute_hashes=1) returned JSON");
    std::string hash_json = hash_raw ? std::string(hash_raw) : std::string();
    free(hash_raw);
    df_diag_list_free(&diags);

    CHECK(has_64_hex_hash_after(hash_json, "\"title\":\"Test Cyber Marauder\""),
          "Demon unit slice computed 64-hex Format-2 SHA-256 unit hash");
    CHECK(has_64_hex_hash_after(hash_json, "\"root\":\"asset/player_huds/uac_visor\""),
          "Player HUD unit slice computed 64-hex Format-2 SHA-256 unit hash");
    CHECK(has_64_hex_hash_after(hash_json, "\"root\":\"map-modules/foundry_hall\""),
          "Room module unit slice computed 64-hex Format-2 SHA-256 unit hash");

    /* 2. CLI `doomforge inspect <mod-dir> --json` embeds `unit_assets` */
    std::string cli_out_path = work_root + "\\cli_inspect.json";
    {
        FILE *saved_out = nullptr;
        fflush(stdout);
        int saved_fd = _dup(_fileno(stdout));
        FILE *redir = nullptr;
        if (freopen_s(&redir, cli_out_path.c_str(), "wb", stdout) == 0) {
            char a0[] = "doomforge.exe";
            char a1[] = "inspect";
            std::string a2s = mod_dir;
            char a3[] = "--json";
            char *argv_cli[] = { a0, a1, &a2s[0], a3, nullptr };
            int rc = df_cli_run(4, argv_cli);
            fflush(stdout);
            _dup2(saved_fd, _fileno(stdout));
            _close(saved_fd);
            (void)saved_out;
            CHECK(rc == 0, "df_cli_run inspect <mod-dir> --json exited 0");
        } else if (saved_fd >= 0) {
            _close(saved_fd);
        }
    }
    std::string cli_json = read_str_file(cli_out_path);
    CHECK(cli_json.find("\"unit_assets\":{") != std::string::npos &&
          cli_json.find("\"Test Cyber Marauder\"") != std::string::npos,
          "CLI inspect --json embeds unit_assets catalog");

    /* 3. Broken-build resilience: mid-edit syntax error still returns draft units instead of blanking */
    std::string broken_dir = work_root + "\\broken_mod";
    CreateDirectoryA(broken_dir.c_str(), nullptr);
    write_str_file(broken_dir, "mod.json", "{ broken json");
    write_str_file(broken_dir, "entities/wip_demon.decl",
        "{\n"
        "    type enemy\n"
        "    name \"WIP Demon\"\n");
    df_diag_list_init(&diags);
    char *broken_raw = df_core_inspect_unit_assets_json(&core, broken_dir.c_str(), 0, &diags);
    std::string broken_json = broken_raw ? std::string(broken_raw) : std::string();
    free(broken_raw);
    df_diag_list_free(&diags);
    CHECK(broken_json.find("\"ok\":true") != std::string::npos &&
          broken_json.find("\"buildOk\":false") != std::string::npos &&
          broken_json.find("\"WIP Demon\"") != std::string::npos,
          "Broken-build mod falls back gracefully to disk draft units");

    df_core_shutdown(&core);
    remove_tree_ascii(work_root);

    printf("[unit_assets_test] %d checks executed, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
