/* phase6_coop_contract_test.cpp -- End-to-end verification for Doomforge Phases 3-6:
 *   1. Zero-drift Lua API catalog parity (794 explicit rows, 90 hooks, 18 SDK kits)
 *   2. Timeline real idDeclMD6 ae_* merge + blend-out clamp + fake edit.timeline refusal
 *   3. Code Intel C++ hover + local Lua symbol & require("enemy") alias completions
 *   4. Built-in Layer 6 static Co-op Contract (DF_L6_INVENTORY_WEAPON_MODEL + --fix
 *      on decl-only mods, plus inherited stock ai/heavy/cyberdemon check when DOOM present)
 *   5. Enemy Contract CST round-trip toggling Glory Kill outline while preserving comments
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "core/df_core.h"
#include "audit/df_audit.h"
#include "vscript/df_vscript.h"
#include "codeintel/df_code_intel.h"
#include "common/snapmap_lua_catalog.gen.inc"

static int g_pass = 0;
static int g_fail = 0;

static void check(bool cond, const char *name, const char *detail = nullptr)
{
    if (cond) {
        g_pass++;
        std::printf("  [ok] %s\n", name);
    } else {
        g_fail++;
        std::printf("  [FAIL] %s%s%s\n", name, detail ? ": " : "", detail ? detail : "");
    }
}

static bool write_text_file(const std::string &path, const std::string &text)
{
    size_t pos = 0;
    while ((pos = path.find_first_of("\\/", pos + 1)) != std::string::npos) {
        std::string dir = path.substr(0, pos);
        if (dir.size() > 2) CreateDirectoryA(dir.c_str(), nullptr);
    }
    FILE *f = nullptr;
    if (fopen_s(&f, path.c_str(), "wb") != 0 || !f) return false;
    fwrite(text.data(), 1, text.size(), f);
    fclose(f);
    return true;
}

static std::string read_text_file(const std::string &path)
{
    FILE *f = nullptr;
    if (fopen_s(&f, path.c_str(), "rb") != 0 || !f) return "";
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    std::string s;
    if (sz > 0) {
        s.resize((size_t)sz);
        fread(&s[0], 1, (size_t)sz, f);
    }
    fclose(f);
    return s;
}

static void remove_dir_rec(const std::string &dir)
{
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_dir_rec(child);
            else DeleteFileA(child.c_str());
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

static bool has_diag_code(const df_diag_list_t *dl, const char *code)
{
    for (size_t i = 0; i < dl->count; i++) {
        if (dl->items[i].code && strcmp(dl->items[i].code, code) == 0) return true;
    }
    return false;
}

int main(int argc, char **argv)
{
    const char *doom_root = nullptr;
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "--doom") == 0) doom_root = argv[i + 1];
    }

    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    std::string root = std::string(tmp_base) + "df_p6_contract_test_" + std::to_string((unsigned long)GetCurrentProcessId());
    remove_dir_rec(root);
    CreateDirectoryA(root.c_str(), nullptr);

    df_core_ctx_t core;
    std::memset(&core, 0, sizeof(core));
    df_core_init(&core, doom_root, nullptr, nullptr);

    /* 1. Catalog parity */
    check(DF_GEN_API_ROW_COUNT == 794, "generated API row count == 794");
    check(DF_GEN_API_HOOK_COUNT == 90, "generated hook count == 90");
    check(DF_GEN_SDK_KIT_COUNT == 18, "generated SDK kit count == 18");
    df_diag_list_t cdiags; df_diag_list_init(&cdiags);
    char *cat = df_vscript_catalog_query_json(&core, nullptr, nullptr, nullptr, &cdiags);
    check(cat && strstr(cat, "kit:enemy") != nullptr && strstr(cat, "move_to") != nullptr,
          "vscript catalog exposes enemy kit and ai.move_to");
    free(cat);
    df_diag_list_free(&cdiags);

    /* 2. Timeline real idDeclMD6 events merge + bare entityDef rejection */
    std::string md6_path = root + "\\meshes\\test_rig.md6.decl";
    std::string md6_seed =
        "{\n"
        "\tevents {\n"
        "\t\tanim \"animations/keep_me.bmd6anim\" {\n"
        "\t\t\tevent \"ae_sound\" {\n"
        "\t\t\t\tframe 3\n"
        "\t\t\t\tsound \"play_keep\"\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "}\n";
    write_text_file(md6_path, md6_seed);
    std::string tl_doc =
        "{\n"
        "  \"name\": \"slash\",\n"
        "  \"fps\": 30,\n"
        "  \"num_frames\": 20,\n"
        "  \"target_decl\": \"meshes/test_rig.md6.decl\",\n"
        "  \"anim\": \"slash\",\n"
        "  \"anim_path\": \"animations/slash.bmd6anim\",\n"
        "  \"tracks\": [\n"
        "    { \"kind\": \"sound\", \"events\": [ { \"frame\": 25, \"value\": \"play_slash\" } ] },\n"
        "    { \"kind\": \"fx\", \"events\": [ { \"frame\": 5, \"value\": \"fx/spark\", \"params\": { \"socket\": \"muzzle\" } } ] },\n"
        "    { \"kind\": \"hit_window\", \"events\": [ { \"frame\": 6, \"end_frame\": 10, \"value\": \"claw_r\" } ] }\n"
        "  ]\n"
        "}\n";
    std::string tl_path = root + "\\.studio\\timelines\\slash.timeline.json";
    write_text_file(tl_path, tl_doc);
    df_vscript_compile_report_t vrep; std::memset(&vrep, 0, sizeof(vrep));
    df_diag_list_t vdiags; df_diag_list_init(&vdiags);
    int v_ok = df_vscript_compile_file(&core, root.c_str(), tl_path.c_str(), &vrep, &vdiags);
    std::string md6_after = read_text_file(md6_path);
    check(v_ok == 1, "timeline compiles into md6.decl");
    check(vrep.clamped_frame_events >= 1 && has_diag_code(&vdiags, "VS_LAST_ROW_FRAME_CLAMPED"),
          "timeline clamps frame 25 to <= 18 with warning");
    check(md6_after.find("keep_me.bmd6anim") != std::string::npos &&
          md6_after.find("ae_startFX") != std::string::npos &&
          md6_after.find("ae_meleeAttack") != std::string::npos &&
          md6_after.find("frame 18") != std::string::npos,
          "timeline preserves sibling clip and emits real ae_* events");
    df_diag_list_free(&vdiags);

    std::string ent_path = root + "\\entities\\bare_actor.decl";
    write_text_file(ent_path, "// author comment\n{\n\tinherit = \"ai/heavy/cyberdemon\";\n}\n");
    std::string bad_tl =
        "{\n"
        "  \"name\": \"bad\",\n"
        "  \"fps\": 30,\n"
        "  \"num_frames\": 20,\n"
        "  \"target_decl\": \"entities/bare_actor.decl\",\n"
        "  \"anim\": \"idle\",\n"
        "  \"tracks\": [ { \"kind\": \"sound\", \"events\": [ { \"frame\": 2, \"value\": \"play_x\" } ] } ]\n"
        "}\n";
    std::string bad_tl_path = root + "\\.studio\\timelines\\bad.timeline.json";
    write_text_file(bad_tl_path, bad_tl);
    df_diag_list_t bdiags; df_diag_list_init(&bdiags);
    int bad_ok = df_vscript_compile_file(&core, root.c_str(), bad_tl_path.c_str(), &vrep, &bdiags);
    check(bad_ok == 0 && has_diag_code(&bdiags, "VS_TIMELINE_TARGET_NOT_MD6_OR_FX"),
          "timeline refuses to inject fake edit.timeline into bare entityDef");
    df_diag_list_free(&bdiags);

    /* 3. Code Intel Lua local symbol + require("enemy") + stdlib completions */
    df_code_intel_ctx_t *ci = nullptr;
    df_diag_list_t cidiags; df_diag_list_init(&cidiags);
    df_code_intel_init(&ci, &core, &cidiags);
    const char *lua_buf =
        "local my_enemy_kit = require(\"enemy\")\n"
        "local my_custom_flag = true\n"
        "local function handle_boss_phase()\n"
        "  return my_\n"
        "end\n";
    char *cj1 = df_code_intel_complete_json(ci, "scripts/main.lua", lua_buf, 4, 13, nullptr, 40);
    check(cj1 && strstr(cj1, "my_custom_flag") != nullptr, "code intel completes buffer-local variable");
    free(cj1);

    const char *lua_buf2 = "local k = require(\"enemy\")\nk.\n";
    char *cj2 = df_code_intel_complete_json(ci, "scripts/main.lua", lua_buf2, 2, 3, nullptr, 40);
    check(cj2 && (strstr(cj2, "\"register\"") != nullptr || strstr(cj2, "\"define\"") != nullptr || strstr(cj2, "\"spawn\"") != nullptr || strstr(cj2, "\"kit\"") != nullptr),
          "code intel completes require(\"enemy\") alias members");
    free(cj2);

    const char *lua_buf3 = "math.\n";
    char *cj3 = df_code_intel_complete_json(ci, "scripts/main.lua", lua_buf3, 1, 6, nullptr, 40);
    check(cj3 && strstr(cj3, "\"floor\"") != nullptr && strstr(cj3, "\"atan\"") != nullptr,
          "code intel completes Lua 5.4 math.* stdlib");
    free(cj3);
    df_code_intel_shutdown(ci);
    df_diag_list_free(&cidiags);

    /* 4. Layer 6 DF_L6_INVENTORY_WEAPON_MODEL detection + --fix on decl-only mod (ZERO .lua!) */
    std::string l6_mod = root + "\\l6_decl_only";
    write_text_file(l6_mod + "\\mod.json",
                    "{\n  \"name\": \"L6 Test\",\n  \"snapmap-plus\": { \"format\": 2, \"salt\": \"l6test01\" }\n}\n");
    write_text_file(l6_mod + "\\weapons\\bad_ai_gun.decl",
                    "{\n\tinherit = \"weapon/base\";\n\tedit = {\n\t\tthirdPersonMD6 = \"models/weapons/test_gun.md6\";\n\t}\n}\n");

    df_audit_opts_t aopts = { 1, 0, 0, 6 };
    df_audit_report_t arep; std::memset(&arep, 0, sizeof(arep));
    df_diag_list_t adiags; df_diag_list_init(&adiags);
    df_audit_mod(&core, l6_mod.c_str(), &aopts, &arep, &adiags);
    check(has_diag_code(&adiags, "DF_L6_INVENTORY_WEAPON_MODEL"),
          "Layer 6 catches missing weaponEntityDef on decl-only mod (0 Lua files)");
    df_diag_list_free(&adiags);

    df_audit_opts_t fopts = { 1, 0, 1, 6 };
    df_diag_list_t fdiags; df_diag_list_init(&fdiags);
    df_audit_mod(&core, l6_mod.c_str(), &fopts, &arep, &fdiags);
    std::string synth_ent = read_text_file(l6_mod + "\\entities\\weapons\\bad_ai_gun_weaponent.decl");
    std::string fixed_wpn = read_text_file(l6_mod + "\\weapons\\bad_ai_gun.decl");
    check(synth_ent.find("models/weapons/test_gun.md6") != std::string::npos &&
          fixed_wpn.find("entities/weapons/bad_ai_gun_weaponent") != std::string::npos,
          "Layer 6 --fix synthesizes Format-2 model-bearing weaponEntityDef and wires it");
    df_diag_list_free(&fdiags);

    /* Re-verify fixed mod passes Layer 6 cleanly */
    df_diag_list_t rdiags; df_diag_list_init(&rdiags);
    df_audit_mod(&core, l6_mod.c_str(), &aopts, &arep, &rdiags);
    check(!has_diag_code(&rdiags, "DF_L6_INVENTORY_WEAPON_MODEL"),
          "Layer 6 passes cleanly after --fix");
    df_diag_list_free(&rdiags);

    /* 4b. Salted Format-2 author-folder weaponEntityDef resolves without false positive */
    std::string l6_salted = root + "\\l6_salted_boss";
    write_text_file(l6_salted + "\\mod.json",
                    "{\n  \"name\": \"L6 Salted\",\n  \"snapmap-plus\": { \"format\": 2, \"salt\": \"hd7m7pe9\" }\n}\n");
    write_text_file(l6_salted + "\\entities\\weapons\\boss_ai\\test_wpn_ent.decl",
                    "{\n\tinherit = \"weapons/weaponent\";\n\tedit = {\n\t\trenderModelInfo = {\n\t\t\tmodel = \"models/weapons/test_gun.md6\";\n\t\t}\n\t}\n}\n");
    write_text_file(l6_salted + "\\decls\\weapon\\boss_ai\\test_wpn.decl",
                    "{\n\tinherit = \"weapon/base\";\n\tedit = {\n\t\tthirdPersonMD6 = \"models/weapons/test_gun.md6\";\n\t\tweaponEntityDef = \"entities/weapons/boss_ai/test_wpn_ent\";\n\t}\n}\n");
    df_diag_list_t sal_diags; df_diag_list_init(&sal_diags);
    df_audit_mod(&core, l6_salted.c_str(), &aopts, &arep, &sal_diags);
    check(!has_diag_code(&sal_diags, "DF_L6_INVENTORY_WEAPON_MODEL"),
          "Layer 6 resolves salted Format-2 author-folder weaponEntityDef");
    df_diag_list_free(&sal_diags);

    /* 5. Enemy Contract CST round-trip preserves comments and toggles Glory Kill outline */
    std::string actor_src =
        "// Hand-authored boss comment\n"
        "{\n"
        "\tinherit = \"ai/heavy/cyberdemon\";\n"
        "\tedit = {\n"
        "\t\toutlineModel = {\n"
        "\t\t\tdeclOutline = \"outlines/actoroutlines_coop\";\n"
        "\t\t}\n"
        "\t}\n"
        "}\n";
    df_cst_doc_t *cdoc = nullptr;
    df_diag_list_t cst_d; df_diag_list_init(&cst_d);
    bool cst_ok = df_cst_parse_as(actor_src.c_str(), DF_CST_FMT_DECL, &cdoc, &cst_d) != 0 && cdoc != nullptr;
    if (cst_ok) df_cst_set_value(cdoc, "edit.outlineModel.declOutline", "", &cst_d);
    size_t slen = 0;
    char *ser = cdoc ? df_cst_serialize(cdoc, &slen) : nullptr;
    check(ser && strstr(ser, "// Hand-authored boss comment") != nullptr &&
          strstr(ser, "declOutline = \"\"") != nullptr,
          "Enemy Contract CST toggle clears Glory Kill outline and preserves comments");
    free(ser);
    if (cdoc) df_cst_free(cdoc);
    df_diag_list_free(&cst_d);

    /* 6. Bonus: if retail DOOM 2016 install is present, verify actor inheriting stock ai/heavy/cyberdemon */
    if (core.has_doom_install) {
        std::string cyb_mod = root + "\\l6_stock_cyb";
        write_text_file(cyb_mod + "\\mod.json",
                        "{\n  \"name\": \"Stock Cyb\",\n  \"snapmap-plus\": { \"format\": 2, \"salt\": \"cybtst01\" }\n}\n");
        write_text_file(cyb_mod + "\\entities\\ai\\demon\\raw_cyber.decl",
                        "{\n\tinherit = \"ai/demon/cyberdemon\";\n\tedit = {\n\t\tdisplayName = \"Raw Cyber\";\n\t}\n}\n");
        df_diag_list_t sdiags; df_diag_list_init(&sdiags);
        df_audit_mod(&core, cyb_mod.c_str(), &aopts, &arep, &sdiags);
        check(has_diag_code(&sdiags, "DF_L6_INVENTORY_WEAPON_MODEL"),
              "Layer 6 catches unpatched actor inheriting stock ai/demon/cyberdemon weapons");
        df_diag_list_free(&sdiags);
    }

    df_core_shutdown(&core);
    remove_dir_rec(root);
    std::printf("[phase6_coop_contract_test] %d passed, %d failed\n", g_pass, g_fail);
    return g_fail == 0 ? 0 : 1;
}
