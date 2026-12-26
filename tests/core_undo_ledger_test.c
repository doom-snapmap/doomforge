/* core_undo_ledger_test.c -- Verifies .studio/ledger/cook-state.json multi-recook
 * persistence, multi-level transactional undo.journal rollback, Steam VDF/ACF
 * DOOM 2016 discovery, warm stock archive queries + unit slicing, and standalone
 * offline .mega2 page table + idjxr HDP virtual-texture tile decoding.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;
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

static char *read_text_file(const char *path, size_t *out_len)
{
    FILE *f = NULL;
    long sz;
    char *buf;
    if (out_len) *out_len = 0;
    if (fopen_s(&f, path, "rb") != 0 || !f) return NULL;
    fseek(f, 0, SEEK_END);
    sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0) { fclose(f); return NULL; }
    buf = (char *)malloc((size_t)sz + 1);
    if (!buf) { fclose(f); return NULL; }
    if (sz > 0 && fread(buf, 1, (size_t)sz, f) != (size_t)sz) {
        free(buf);
        fclose(f);
        return NULL;
    }
    fclose(f);
    buf[sz] = '\0';
    if (out_len) *out_len = (size_t)sz;
    return buf;
}

static int write_raw_file(const char *path, const void *data, size_t len)
{
    FILE *f = NULL;
    size_t w;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    w = len ? fwrite(data, 1, len, f) : 0;
    fclose(f);
    return w == len;
}

/* -------------------------------------------------------------------------
 * 1. .studio/ledger/cook-state.json persistence & multi-recook non-clobbering
 * ------------------------------------------------------------------------- */

static void test_cook_state_ledger(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200];
    df_diag_list_t diags;
    int conflicts = -1;
    char *base_text = NULL;
    char sha[65] = {0};
    char *disk = NULL;

    const char *cook_v1 =
        "{\n"
        "\tmesh = \"meshes/axe_v1.bmd6model\";\n"
        "\tskeleton = \"meshes/axe.bmd6skl\";\n"
        "\tscale = 1.0;\n"
        "}\n";

    const char *hand_edited =
        "// Hand-authored socket & custom scale\n"
        "{\n"
        "\tmesh = \"meshes/axe_v1.bmd6model\"; // managed\n"
        "\tskeleton = \"meshes/axe.bmd6skl\";\n"
        "\tscale = 1.35; // big heavy axe\n"
        "\ttag \"fx_tip\" {\n"
        "\t\tjoint = \"blade_end\";\n"
        "\t\torigin = \"22 0 0\";\n"
        "\t}\n"
        "}\n";

    const char *cook_v2 =
        "{\n"
        "\tmesh = \"meshes/axe_v2.bmd6model\";\n"
        "\tskeleton = \"meshes/axe.bmd6skl\";\n"
        "\tscale = 1.0;\n"
        "\tanim \"swing\" {\n"
        "\t\tclip = \"animations/axe/swing.bmd6anim\";\n"
        "\t}\n"
        "}\n";

    const char *cook_v3 =
        "{\n"
        "\tmesh = \"meshes/axe_v3.bmd6model\";\n"
        "\tskeleton = \"meshes/axe.bmd6skl\";\n"
        "\tscale = 1.0;\n"
        "\tanim \"swing\" {\n"
        "\t\tclip = \"animations/axe/swing.bmd6anim\";\n"
        "\t}\n"
        "}\n";

    snprintf(mod_dir, sizeof(mod_dir), "%s\\ledger_mod", root_tmp);
    df_diag_list_init(&diags);
    CHECK(df_studio_init_project(mod_dir, "ledg0001", "Ledger Test", "Tester", NULL, &diags) == 1,
          "init ledger_mod");

    /* Cook #1: initial write + ledger record */
    CHECK(df_ledger_merge_or_write_cooked(mod_dir, "meshes/axe.md6.decl", cook_v1, &conflicts, &diags) == 1,
          "initial cook_v1 written");
    CHECK(conflicts == 0, "initial cook has 0 conflicts");
    CHECK(df_ledger_get_base_text(mod_dir, "meshes\\axe.md6.decl", &base_text, sha, &diags) == 1,
          "get_base_text normalized backslash path");
    CHECK(base_text != NULL && strcmp(base_text, cook_v1) == 0, "stored base_text matches cook_v1");
    CHECK(strlen(sha) == 64, "stored 64-hex cooked_sha256");
    free(base_text);

    /* User edits file on disk in VS Code / Workbench */
    snprintf(decl_full, sizeof(decl_full), "%s\\meshes\\axe.md6.decl", mod_dir);
    CHECK(write_raw_file(decl_full, hand_edited, strlen(hand_edited)) == 1, "wrote hand_edited to disk");

    /* Cook #2: re-cook updates mesh -> v2 and adds anim "swing", keeps scale=1.0 default */
    CHECK(df_ledger_merge_or_write_cooked(mod_dir, "meshes/axe.md6.decl", cook_v2, &conflicts, &diags) == 1,
          "re-cook #1 (cook_v2) merged");
    CHECK(conflicts == 0 && diags.warning_count == 0, "re-cook #1 produced 0 conflicts");

    disk = read_text_file(decl_full, NULL);
    CHECK(disk != NULL, "read merged decl after re-cook #1");
    if (disk) {
        CHECK(strstr(disk, "mesh = \"meshes/axe_v2.bmd6model\"; // managed") != NULL,
              "re-cook #1 updated mesh to v2 and kept inline comment");
        CHECK(strstr(disk, "scale = 1.35; // big heavy axe") != NULL,
              "re-cook #1 preserved author scale=1.35 and comment");
        CHECK(strstr(disk, "origin = \"22 0 0\";") != NULL,
              "re-cook #1 preserved author tag fx_tip");
        CHECK(strstr(disk, "animations/axe/swing.bmd6anim") != NULL,
              "re-cook #1 inserted new cooked anim swing");
        free(disk);
    }

    /* Cook #3: consecutive re-cook must STILL preserve scale=1.35 without clobbering or false conflict! */
    CHECK(df_ledger_merge_or_write_cooked(mod_dir, "meshes/axe.md6.decl", cook_v3, &conflicts, &diags) == 1,
          "re-cook #2 (cook_v3) merged");
    CHECK(conflicts == 0 && diags.warning_count == 0,
          "re-cook #2 kept cooker baseline in cook-state.json (0 false conflicts)");
    disk = read_text_file(decl_full, NULL);
    if (disk) {
        CHECK(strstr(disk, "mesh = \"meshes/axe_v3.bmd6model\"; // managed") != NULL,
              "re-cook #2 updated mesh to v3");
        CHECK(strstr(disk, "scale = 1.35; // big heavy axe") != NULL,
              "re-cook #2 still preserved author scale=1.35");
        free(disk);
    }

    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * 2. Transactional multi-step undo.journal (text + binary + new file delete)
 * ------------------------------------------------------------------------- */

static void test_transactional_undo_journal(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200], bin_full[1200];
    char reverted[512];
    df_diag_list_t diags;
    df_undo_entry_info_t peek;
    size_t count = 99;
    const char *v1 = "{\n\thealth = 100;\n}\n";
    const char *v2 = "{\n\thealth = 250;\n}\n";
    const unsigned char bin_v1[10] = { 0x42, 0x49, 0x4D, 0x00, 0xFF, 0x0D, 0x0A, 0x00, 0x7F, 0x80 };
    const unsigned char bin_v2[6]  = { 0xDE, 0xAD, 0x00, 0xBE, 0xEF, 0x01 };
    size_t got_len = 0;
    char *got = NULL;

    snprintf(mod_dir, sizeof(mod_dir), "%s\\undo_mod", root_tmp);
    snprintf(decl_full, sizeof(decl_full), "%s\\entities\\guard.decl", mod_dir);
    snprintf(bin_full, sizeof(bin_full), "%s\\images\\test.bin", mod_dir);

    df_diag_list_init(&diags);
    CHECK(df_studio_init_project(mod_dir, "undo0001", "Undo Test", "Tester", NULL, &diags) == 1, "init undo_mod");

    /* Reject path traversal */
    CHECK(df_undo_record_write(mod_dir, "..\\escape.txt", (const unsigned char *)"x", 1, "cli", &diags) == 0,
          "df_undo_record_write rejects '..' path traversal");
    df_diag_list_free(&diags);
    df_diag_list_init(&diags);

    /* 4 multi-step transactions across 2 files */
    CHECK(df_undo_record_write(mod_dir, "entities/guard.decl",
                               (const unsigned char *)v1, strlen(v1), "ui", &diags) == 1,
          "tx 1: create entities/guard.decl (v1)");
    CHECK(df_undo_record_write(mod_dir, "entities/guard.decl",
                               (const unsigned char *)v2, strlen(v2), "cli", &diags) == 1,
          "tx 2: update entities/guard.decl (v2)");
    CHECK(df_undo_record_write(mod_dir, "images/test.bin", bin_v1, sizeof(bin_v1), "mcp", &diags) == 1,
          "tx 3: create binary images/test.bin (bin_v1)");
    CHECK(df_undo_record_write(mod_dir, "images/test.bin", bin_v2, sizeof(bin_v2), "mcp", &diags) == 1,
          "tx 4: update binary images/test.bin (bin_v2)");

    CHECK(df_undo_count(mod_dir, &count) == 1 && count == 4, "undo journal holds 4 transactions");
    CHECK(df_undo_peek_last(mod_dir, &peek) == 1, "peek_last succeeded");
    CHECK(strcmp(peek.actor, "mcp") == 0 && strcmp(peek.rel_path, "images/test.bin") == 0 &&
          peek.existed_before == 1 && peek.prior_size == sizeof(bin_v1) && strlen(peek.post_sha256) == 64,
          "peek_last metadata matches tx 4");

    /* Revert #1 -> restores bin_v1 exact bytes including NUL/CRLF/0xFF */
    CHECK(df_undo_revert_last(mod_dir, reverted, sizeof(reverted), &diags) == 1 &&
          strcmp(reverted, "images/test.bin") == 0, "revert #1 popped tx 4");
    got = read_text_file(bin_full, &got_len);
    CHECK(got != NULL && got_len == sizeof(bin_v1) && memcmp(got, bin_v1, sizeof(bin_v1)) == 0,
          "revert #1 restored exact binary v1 bytes");
    free(got);

    /* Revert #2 -> deletes newly created images/test.bin */
    CHECK(df_undo_revert_last(mod_dir, reverted, sizeof(reverted), &diags) == 1 &&
          strcmp(reverted, "images/test.bin") == 0, "revert #2 popped tx 3");
    CHECK(GetFileAttributesA(bin_full) == INVALID_FILE_ATTRIBUTES,
          "revert #2 removed newly created images/test.bin");

    /* Revert #3 -> restores entities/guard.decl to v1 */
    CHECK(df_undo_revert_last(mod_dir, reverted, sizeof(reverted), &diags) == 1 &&
          strcmp(reverted, "entities/guard.decl") == 0, "revert #3 popped tx 2");
    got = read_text_file(decl_full, &got_len);
    CHECK(got != NULL && strcmp(got, v1) == 0, "revert #3 restored entities/guard.decl v1");
    free(got);

    /* Revert #4 -> deletes newly created entities/guard.decl */
    CHECK(df_undo_revert_last(mod_dir, reverted, sizeof(reverted), &diags) == 1 &&
          strcmp(reverted, "entities/guard.decl") == 0, "revert #4 popped tx 1");
    CHECK(GetFileAttributesA(decl_full) == INVALID_FILE_ATTRIBUTES,
          "revert #4 removed newly created entities/guard.decl");

    /* Revert #5 -> empty journal returns 0 cleanly */
    CHECK(df_undo_count(mod_dir, &count) == 1 && count == 0, "undo journal count == 0");
    CHECK(df_undo_revert_last(mod_dir, reverted, sizeof(reverted), &diags) == 0,
          "revert on empty journal returns 0");

    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * 3. Steam VDF discovery + clean-room synthetic stock archive & unit slicing
 * ------------------------------------------------------------------------- */

static void put_be32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)((v >> 24) & 0xFFu);
    p[1] = (unsigned char)((v >> 16) & 0xFFu);
    p[2] = (unsigned char)((v >> 8) & 0xFFu);
    p[3] = (unsigned char)(v & 0xFFu);
}

static void put_le32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v & 0xFFu);
    p[1] = (unsigned char)((v >> 8) & 0xFFu);
    p[2] = (unsigned char)((v >> 16) & 0xFFu);
    p[3] = (unsigned char)((v >> 24) & 0xFFu);
}

static void put_le64(unsigned char *p, uint64_t v)
{
    put_le32(p, (uint32_t)(v & 0xFFFFFFFFULL));
    put_le32(p + 4, (uint32_t)(v >> 32));
}

static int build_synthetic_doom_install(const char *doom_dir)
{
    char base_dir[1100], idx_path[1200], res_path[1200];
    const char *p0 = "{\n\tinherit = \"entity/base\";\n}\n";
    const char *p1 = "{\n\tsurfaceFlags = \"solid\";\n}\n";
    unsigned char res_buf[256];
    unsigned char idx_buf[1024];
    size_t off0 = 0, len0 = strlen(p0);
    size_t off1 = len0, len1 = strlen(p1);
    size_t pos = 0;

    CreateDirectoryA(doom_dir, NULL);
    snprintf(base_dir, sizeof(base_dir), "%s\\base", doom_dir);
    CreateDirectoryA(base_dir, NULL);

    memcpy(res_buf + off0, p0, len0);
    memcpy(res_buf + off1, p1, len1);
    snprintf(res_path, sizeof(res_path), "%s\\gameresources.resources", base_dir);
    if (!write_raw_file(res_path, res_buf, len0 + len1)) return 0;

    memset(idx_buf, 0, sizeof(idx_buf));
    idx_buf[0] = 0x05;
    memcpy(idx_buf + 1, "SER", 3);
    put_be32(idx_buf + 0x20, 2u); /* 2 archive rows */
    pos = 0x24u;

    /* Row 0 */
    {
        const char *t = "entityDef";
        const char *n = "ai/test_imp";
        const char *p = "generated/decls/entitydef/ai/test_imp.decl";
        size_t lt = strlen(t), ln = strlen(n), lp = strlen(p);
        pos += 4;
        put_le32(idx_buf + pos, (uint32_t)lt); pos += 4; memcpy(idx_buf + pos, t, lt); pos += lt;
        put_le32(idx_buf + pos, (uint32_t)ln); pos += 4; memcpy(idx_buf + pos, n, ln); pos += ln;
        put_le32(idx_buf + pos, (uint32_t)lp); pos += 4; memcpy(idx_buf + pos, p, lp); pos += lp;
        put_be32(idx_buf + pos + 0, 0);
        put_be32(idx_buf + pos + 4, (uint32_t)off0);
        put_be32(idx_buf + pos + 8, (uint32_t)len0);
        put_be32(idx_buf + pos + 12, (uint32_t)len0);
        idx_buf[pos + 20] = 0;
        pos += 21;
    }
    /* Row 1 */
    {
        const char *t = "material";
        const char *n = "textures/test_metal";
        const char *p = "generated/decls/material/textures/test_metal.decl";
        size_t lt = strlen(t), ln = strlen(n), lp = strlen(p);
        pos += 4;
        put_le32(idx_buf + pos, (uint32_t)lt); pos += 4; memcpy(idx_buf + pos, t, lt); pos += lt;
        put_le32(idx_buf + pos, (uint32_t)ln); pos += 4; memcpy(idx_buf + pos, n, ln); pos += ln;
        put_le32(idx_buf + pos, (uint32_t)lp); pos += 4; memcpy(idx_buf + pos, p, lp); pos += lp;
        put_be32(idx_buf + pos + 0, 0);
        put_be32(idx_buf + pos + 4, (uint32_t)off1);
        put_be32(idx_buf + pos + 8, (uint32_t)len1);
        put_be32(idx_buf + pos + 12, (uint32_t)len1);
        idx_buf[pos + 20] = 0;
        pos += 21;
    }
    put_be32(idx_buf + 4, (uint32_t)(pos - 0x20u));
    snprintf(idx_path, sizeof(idx_path), "%s\\gameresources.index", base_dir);
    return write_raw_file(idx_path, idx_buf, pos);
}

static void test_vdf_stock_and_unit_slicing(const char *root_tmp)
{
    char steam_lib[1024], steamapps[1100], common[1150], doom_dir[1200], acf_path[1200];
    char vdf_escaped_lib[1200], vdf_text[2048], resolved[1024];
    size_t i, w = 0;
    df_diag_list_t diags;
    df_core_ctx_t ctx, ctx2;
    df_stock_list_t slist;
    df_stock_info_t sinfo;
    unsigned char *sbytes = NULL;
    size_t slen = 0;

    snprintf(steam_lib, sizeof(steam_lib), "%s\\steam_lib", root_tmp);
    snprintf(steamapps, sizeof(steamapps), "%s\\steamapps", steam_lib);
    snprintf(common, sizeof(common), "%s\\common", steamapps);
    snprintf(doom_dir, sizeof(doom_dir), "%s\\DOOM_2016_Custom", common);
    CreateDirectoryA(steam_lib, NULL);
    CreateDirectoryA(steamapps, NULL);
    CreateDirectoryA(common, NULL);

    CHECK(build_synthetic_doom_install(doom_dir) == 1, "created synthetic clean-room gameresources.index");

    snprintf(acf_path, sizeof(acf_path), "%s\\appmanifest_379720.acf", steamapps);
    {
        const char *acf =
            "\"AppState\"\n{\n\t\"appid\"\t\"379720\"\n\t\"name\"\t\"DOOM\"\n\t\"installdir\"\t\"DOOM_2016_Custom\"\n}\n";
        CHECK(write_raw_file(acf_path, acf, strlen(acf)) == 1, "wrote appmanifest_379720.acf");
    }

    for (i = 0; steam_lib[i] && w + 3 < sizeof(vdf_escaped_lib); i++) {
        if (steam_lib[i] == '\\') {
            vdf_escaped_lib[w++] = '\\';
            vdf_escaped_lib[w++] = '\\';
        } else {
            vdf_escaped_lib[w++] = steam_lib[i];
        }
    }
    vdf_escaped_lib[w] = '\0';
    snprintf(vdf_text, sizeof(vdf_text),
             "\"libraryfolders\"\n{\n"
             "\t\"0\"\n\t{\n\t\t\"path\"\t\"C:\\\\NonExistentSteam\"\n\t}\n"
             "\t\"1\"\n\t{\n\t\t\"path\"\t\"%s\"\n\t\t\"apps\"\n\t\t{\n\t\t\t\"379720\"\t\"62345678901\"\n\t\t}\n\t}\n"
             "}\n",
             vdf_escaped_lib);

    CHECK(df_core_resolve_doom_from_vdf(vdf_text, resolved, sizeof(resolved)) == 1,
          "df_core_resolve_doom_from_vdf resolved DOOM 2016 via VDF + appmanifest_379720.acf");
    CHECK(_stricmp(resolved, doom_dir) == 0, "resolved path matches custom installdir");

    df_diag_list_init(&diags);
    CHECK(df_core_init(&ctx, doom_dir, NULL, &diags) == 1 && ctx.has_doom_install == 1,
          "df_core_init initialized warm stock archive");
    /* Open nested second context on same doom_root to test warm refcounting */
    CHECK(df_core_init(&ctx2, doom_dir, NULL, &diags) == 1 && ctx2.has_doom_install == 1,
          "nested df_core_init kept archive warm");
    df_core_shutdown(&ctx2);

    /* DOOM_ROOT env var override check in df_core_auto_detect_doom */
    {
        char old_env[1024] = {0};
        DWORD had_old = GetEnvironmentVariableA("DOOM_ROOT", old_env, (DWORD)sizeof(old_env));
        char auto_root[1024] = {0};
        SetEnvironmentVariableA("DOOM_ROOT", doom_dir);
        CHECK(df_core_auto_detect_doom(auto_root, sizeof(auto_root)) == 1 &&
              _stricmp(auto_root, doom_dir) == 0,
              "df_core_auto_detect_doom honored DOOM_ROOT override");
        SetEnvironmentVariableA("DOOM_ROOT", had_old ? old_env : NULL);
    }

    /* Prefix enumeration (includes archive rows + built-in snapmapplus derived decls) */
    CHECK(df_core_stock_list(&ctx, "generated/decls/entitydef/", &slist) == 1 && slist.count == 1,
          "df_core_stock_list entitydef prefix returned exact synthetic row");
    df_stock_list_free(&slist);

    CHECK(df_core_stock_list(&ctx, "generated/decls/", &slist) == 1 && slist.count >= 2,
          "df_core_stock_list generated/decls/ prefix returned archive + product decls");
    df_stock_list_free(&slist);

    /* Glob enumeration */
    CHECK(df_core_stock_list(&ctx, "generated/decls/*/*metal*.decl", &slist) == 1 && slist.count == 1,
          "df_core_stock_list glob matched *metal*.decl");
    if (slist.count == 1) {
        CHECK(strcmp(slist.paths[0], "generated/decls/material/textures/test_metal.decl") == 0,
              "glob matched exact material path");
    }
    df_stock_list_free(&slist);

    /* Identify container + SHA-256 + size */
    CHECK(df_core_stock_identify(&ctx, "generated/decls/entitydef/ai/test_imp.decl", &sinfo) == 1,
          "df_core_stock_identify succeeded");
    CHECK(strcmp(sinfo.container, "gameresources") == 0 && strlen(sinfo.sha256) == 64 && sinfo.size > 10,
          "df_core_stock_identify returned gameresources container and 64-hex SHA-256");

    /* Read stock bytes and safely free() with CRT free() */
    CHECK(df_core_stock_read(&ctx, "generated/decls/entitydef/ai/test_imp.decl", &sbytes, &slen) == 1 && sbytes != NULL,
          "df_core_stock_read succeeded");
    CHECK(sbytes != NULL && strstr((const char *)sbytes, "entity/base") != NULL,
          "df_core_stock_read payload matches expected decl text");
    free(sbytes);

    /* Offline unit slicing on a valid mod project */
    {
        char mod_dir[1100], scripts_dir[1150], lua_file[1200], units_out[1150];
        df_unit_slice_list_t slices;
        const char *lua_src = "api = 1\nlocal M = {}\nreturn M\n";

        snprintf(mod_dir, sizeof(mod_dir), "%s\\slice_mod", root_tmp);
        snprintf(units_out, sizeof(units_out), "%s\\sliced_units", root_tmp);
        CHECK(df_studio_init_project(mod_dir, "slic0001", "Slice Mod", "Tester", NULL, &diags) == 1,
              "init slice_mod");
        snprintf(scripts_dir, sizeof(scripts_dir), "%s\\scripts", mod_dir);
        CreateDirectoryA(scripts_dir, NULL);
        snprintf(lua_file, sizeof(lua_file), "%s\\main.lua", scripts_dir);
        CHECK(write_raw_file(lua_file, lua_src, strlen(lua_src)) == 1, "wrote scripts/main.lua");

        CHECK(df_core_slice_units(&ctx, mod_dir, NULL, 0, units_out, &slices, &diags) == 1,
              "df_core_slice_units succeeded");
        CHECK(slices.count >= 1 && strlen(slices.items[0].hash) == 64 &&
              slices.items[0].manifest_json != NULL && strstr(slices.items[0].manifest_json, "main.lua") != NULL,
              "sliced unit manifest contains main.lua and 64-hex unit hash");
        if (slices.count >= 1) {
            char unit_disk[1300];
            snprintf(unit_disk, sizeof(unit_disk), "%s\\%s.json", units_out, slices.items[0].hash);
            CHECK(GetFileAttributesA(unit_disk) != INVALID_FILE_ATTRIBUTES,
                  "unit manifest JSON written to out_units_dir");
        }
        df_unit_slice_list_free(&slices);
    }

    df_core_shutdown(&ctx);
    df_diag_list_free(&diags);

    /* Optional host smoke check: if DOOM 2016 is installed on this machine, verify real VDF auto-detection */
    {
        char host_doom[1024] = {0};
        if (df_core_auto_detect_doom(host_doom, sizeof(host_doom))) {
            df_diag_list_t hdiags;
            df_core_ctx_t hctx;
            df_stock_list_t hlist;
            df_diag_list_init(&hdiags);
            CHECK(df_core_init(&hctx, host_doom, NULL, &hdiags) == 1 && hctx.has_doom_install == 1,
                  "real host DOOM 2016 auto-detected via Steam VDF/Registry and initialized warm");
            CHECK(df_core_stock_list(&hctx, "generated/decls/entitydef/player*", &hlist) == 1 && hlist.count > 0,
                  "enumerated real DOOM 2016 player entityDef decls via glob");
            if (hlist.count > 0) {
                df_stock_info_t hinfo;
                CHECK(df_core_stock_identify(&hctx, hlist.paths[0], &hinfo) == 1 && strlen(hinfo.sha256) == 64,
                      "identified real DOOM 2016 stock decl container and SHA-256");
            }
            {
                char host_mega2[1200];
                snprintf(host_mega2, sizeof(host_mega2), "%s\\virtualtextures\\_vmtr_sq1.mega2", host_doom);
                if (GetFileAttributesA(host_mega2) != INVALID_FILE_ATTRIBUTES) {
                    df_mega2_info_t minfo;
                    unsigned char *mrgba = NULL;
                    int mw = 0, mh = 0;
                    CHECK(df_core_mega2_inspect(host_mega2, &minfo, &hdiags) == 1 &&
                          minfo.version == 2 && minfo.page_count > 0,
                          "inspected retail _vmtr_sq1.mega2 header offline");
                    if (minfo.num_levels > 0 &&
                        df_core_mega2_decode_tile(host_mega2, minfo.num_levels - 1u, 0, 0,
                                                  DF_MEGA2_CH_ALBEDO, 1, &mrgba, &mw, &mh, &hdiags) == 1) {
                        CHECK(mrgba != NULL && mw == 120 && mh == 120,
                              "decoded retail _vmtr_sq1.mega2 coarsest mip tile offline via idjxr HDP");
                        free(mrgba);
                    }
                }
            }
            df_stock_list_free(&hlist);
            df_core_shutdown(&hctx);
            df_diag_list_free(&hdiags);
        }
    }
}

/* -------------------------------------------------------------------------
 * 4. Standalone .mega2 page table + idjxr HDP virtual texture tile decoder
 * ------------------------------------------------------------------------- */

static void test_offline_mega2_hdp_tile_decode(const char *root_tmp)
{
    enum { W = 128, H = 128, LEVELS = 12, CELLS = 349527 };
    unsigned char *p0_in = (unsigned char *)malloc(W * H * 4);
    unsigned char *p1_in = (unsigned char *)malloc(W * H * 4);
    unsigned char *p2_in = (unsigned char *)malloc(W * H * 4);
    unsigned char *s0 = (unsigned char *)malloc(262144);
    unsigned char *s1 = (unsigned char *)malloc(262144);
    unsigned char *s2 = (unsigned char *)malloc(262144);
    int n0, n1, n2;
    size_t i, page_len;
    unsigned char *page_blob = NULL;
    uint32_t *cell_index = NULL;
    unsigned char hdr[0x170];
    unsigned char pt[16];
    char mega2_path[1200];
    FILE *f = NULL;
    df_diag_list_t diags;
    df_mega2_info_t info;
    unsigned char *rgba = NULL;
    int out_w = 0, out_h = 0;

    CHECK(p0_in && p1_in && p2_in && s0 && s1 && s2, "allocated HDP test buffers");
    if (!p0_in || !p1_in || !p2_in || !s0 || !s1 || !s2) goto cleanup;

    /* Fill uniform interior color + normal + specular + smoothness so JPEG XR loss is minimal */
    for (i = 0; i < (size_t)W * H; i++) {
        /* Plane 0: Albedo RGB = (200, 90, 40), Normal X = 128 (0.0) */
        p0_in[i * 4 + 0] = 200;
        p0_in[i * 4 + 1] = 90;
        p0_in[i * 4 + 2] = 40;
        p0_in[i * 4 + 3] = 128;
        /* Plane 1: Specular RGB = (60, 140, 210), Normal Y = 128 (0.0 -> reconstructed Z ~ 255) */
        p1_in[i * 4 + 0] = 60;
        p1_in[i * 4 + 1] = 140;
        p1_in[i * 4 + 2] = 210;
        p1_in[i * 4 + 3] = 128;
        /* Plane 2: Emissive=0, 255, Cover=255, Smoothness=180 */
        p2_in[i * 4 + 0] = 0;
        p2_in[i * 4 + 1] = 255;
        p2_in[i * 4 + 2] = 255;
        p2_in[i * 4 + 3] = 180;
    }

    n0 = df_core_hdp_encode_plane(p0_in, W, H, 0x1E, 1, s0, 262144);
    n1 = df_core_hdp_encode_plane(p1_in, W, H, 0x1E, 1, s1, 262144);
    n2 = df_core_hdp_encode_plane(p2_in, W, H, 0x1E, 1, s2, 262144);
    CHECK(n0 > 0 && n1 > 0 && n2 > 0, "df_core_hdp_encode_plane encoded all 3 VT planes offline");

    /* Assemble DOOM 2016 16-byte stored page header + 3 HDP streams */
    page_len = 16u + (size_t)n0 + (size_t)n1 + (size_t)n2;
    page_blob = (unsigned char *)calloc(page_len, 1);
    cell_index = (uint32_t *)malloc((size_t)CELLS * sizeof(uint32_t));
    CHECK(page_blob != NULL && cell_index != NULL, "allocated .mega2 page & cell index");
    if (!page_blob || !cell_index) goto cleanup;

    page_blob[0] = 0x1E; page_blob[1] = 0x1E; page_blob[2] = 0x1E;
    page_blob[3] = 0x04; /* FLAG_P3_LZ4 */
    page_blob[4] = (unsigned char)((n0 >> 8) & 0xFF); page_blob[5] = (unsigned char)(n0 & 0xFF);
    page_blob[6] = (unsigned char)((n1 >> 8) & 0xFF); page_blob[7] = (unsigned char)(n1 & 0xFF);
    page_blob[8] = (unsigned char)((n2 >> 8) & 0xFF); page_blob[9] = (unsigned char)(n2 & 0xFF);
    page_blob[14] = 0x60; /* STOCK_ABSENT */
    page_blob[15] = 0xFF;
    memcpy(page_blob + 16, s0, (size_t)n0);
    memcpy(page_blob + 16 + n0, s1, (size_t)n1);
    memcpy(page_blob + 16 + n0 + n1, s2, (size_t)n2);

    /* Build square-1 .mega2 v2 header + 1 page at L0 tile (2, 1) -> cell 1*512 + 2 = 514 */
    memset(cell_index, 0xFF, (size_t)CELLS * sizeof(uint32_t));
    cell_index[1u * 512u + 2u] = 0u;

    memset(hdr, 0, sizeof(hdr));
    {
        uint64_t index_off = 0x170ULL + (uint64_t)page_len;
        uint64_t table_off = index_off + (uint64_t)CELLS * 4ULL;
        uint32_t first = 0;
        int L;
        put_le32(hdr + 0x00, 0xA63FBB21u);
        put_le32(hdr + 0x04, 2u);
        put_le32(hdr + 0x08, 16u);
        put_le32(hdr + 0x0C, LEVELS);
        put_le32(hdr + 0x10, 245760u);
        put_le32(hdr + 0x14, 245760u);
        put_le32(hdr + 0x18, 2048u);
        put_le32(hdr + 0x1C, 2048u);
        put_le32(hdr + 0x20, 61440u);
        put_le32(hdr + 0x24, 61440u);
        put_le32(hdr + 0x28, 512u);
        put_le32(hdr + 0x2C, 512u);
        put_le32(hdr + 0x30, 2u);
        put_le32(hdr + 0x34, 12u);
        put_le64(hdr + 0x38, table_off);
        put_le64(hdr + 0x40, index_off);
        put_le32(hdr + 0x48, 1u);
        put_le32(hdr + 0x4C, CELLS);
        for (L = 0; L < LEVELS; L++) {
            uint32_t w = (512u >> L) ? (512u >> L) : 1u;
            unsigned char *lv = hdr + 0x50 + (size_t)L * 0x18u;
            put_le32(lv + 0x00, 0u);
            put_le32(lv + 0x04, 0u);
            put_le32(lv + 0x08, w);
            put_le32(lv + 0x0C, w);
            put_le32(lv + 0x10, first);
            put_le32(lv + 0x14, w * w);
            first += w * w;
        }
        put_le64(pt + 0, 0x170ULL);
        put_le64(pt + 8, (uint64_t)page_len);
    }

    snprintf(mega2_path, sizeof(mega2_path), "%s\\test_sq1.mega2", root_tmp);
    CHECK(fopen_s(&f, mega2_path, "wb") == 0 && f != NULL, "created test_sq1.mega2");
    if (!f) goto cleanup;
    fwrite(hdr, 1, sizeof(hdr), f);
    fwrite(page_blob, 1, page_len, f);
    fwrite(cell_index, sizeof(uint32_t), CELLS, f);
    fwrite(pt, 1, sizeof(pt), f);
    fclose(f);

    df_diag_list_init(&diags);
    CHECK(df_core_mega2_inspect(mega2_path, &info, &diags) == 1, "df_core_mega2_inspect succeeded");
    CHECK(info.version == 2 && info.num_levels == 12 && info.page_count == 1 && info.cell_count == CELLS,
          "df_core_mega2_inspect metadata matches v2 .mega2 container");

    /* Empty tile returns 0 cleanly */
    CHECK(df_core_mega2_decode_tile(mega2_path, 0, 0, 0, DF_MEGA2_CH_ALBEDO, 0,
                                    &rgba, &out_w, &out_h, &diags) == 0,
          "empty 0xFFFFFFFF cell returns 0");

    /* Decode Albedo full 128x128 */
    CHECK(df_core_mega2_decode_tile(mega2_path, 0, 2, 1, DF_MEGA2_CH_ALBEDO, 0,
                                    &rgba, &out_w, &out_h, &diags) == 1 && rgba != NULL,
          "decoded L0 tile (2,1) Albedo 128x128");
    CHECK(out_w == 128 && out_h == 128, "decoded dimensions 128x128");
    if (rgba) {
        const unsigned char *px = rgba + (64 * 128 + 64) * 4;
        CHECK(abs((int)px[0] - 200) <= 25 && abs((int)px[1] - 90) <= 25 &&
              abs((int)px[2] - 40) <= 25 && px[3] == 255,
              "decoded Albedo center pixel matches encoded RGB within HDP tolerance");
        free(rgba);
        rgba = NULL;
    }

    /* Decode Normal cropped 120x120 */
    CHECK(df_core_mega2_decode_tile(mega2_path, 0, 2, 1, DF_MEGA2_CH_NORMAL, 1,
                                    &rgba, &out_w, &out_h, &diags) == 1 && rgba != NULL,
          "decoded L0 tile (2,1) Normal 120x120 border-cropped");
    CHECK(out_w == 120 && out_h == 120, "cropped dimensions 120x120");
    if (rgba) {
        const unsigned char *px = rgba + (60 * 120 + 60) * 4;
        CHECK(abs((int)px[0] - 128) <= 20 && abs((int)px[1] - 128) <= 20 && px[2] >= 230 && px[3] == 255,
              "reconstructed tangent-space Normal Z >= 230 for flat normal");
        free(rgba);
        rgba = NULL;
    }

    /* Decode Smoothness 120x120 */
    CHECK(df_core_mega2_decode_tile(mega2_path, 0, 2, 1, DF_MEGA2_CH_SMOOTHNESS, 1,
                                    &rgba, &out_w, &out_h, &diags) == 1 && rgba != NULL,
          "decoded L0 tile (2,1) Smoothness 120x120");
    if (rgba) {
        const unsigned char *px = rgba + (60 * 120 + 60) * 4;
        CHECK(abs((int)px[0] - 180) <= 25 && px[0] == px[1] && px[1] == px[2] && px[3] == 255,
              "decoded Smoothness grayscale pixel matches encoded smoothness");
        free(rgba);
        rgba = NULL;
    }

    df_diag_list_free(&diags);

cleanup:
    free(cell_index);
    free(page_blob);
    free(s2);
    free(s1);
    free(s0);
    free(p2_in);
    free(p1_in);
    free(p0_in);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 64];

    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_core_p1_test_%lu",
             tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(root_tmp);
    CreateDirectoryA(root_tmp, NULL);

    test_cook_state_ledger(root_tmp);
    test_transactional_undo_journal(root_tmp);
    test_vdf_stock_and_unit_slicing(root_tmp);
    test_offline_mega2_hdp_tile_decode(root_tmp);

    remove_tree_ascii(root_tmp);

    printf("core_undo_ledger_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
