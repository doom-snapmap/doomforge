/* mounts_registry_test.cpp -- Offline regression tests for s&box-style Game Mounts
 * (df_mount_resolve_dir, df_mount_canonical_id, df_mount_list, df_mount_list_packages,
 * community mount.json auto-discovery, and native alias mapping). Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "../src/mounts/df_mounts.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

static int g_failures = 0;

static void check(int cond, const char *label)
{
    if (!cond) {
        fprintf(stderr, "FAIL: %s\n", label);
        g_failures++;
    } else {
        printf("PASS: %s\n", label);
    }
}

static bool write_text_file(const std::string &path, const char *text)
{
    FILE *f = fopen(path.c_str(), "wb");
    if (!f) return false;
    size_t n = strlen(text);
    bool ok = (fwrite(text, 1, n, f) == n);
    fclose(f);
    return ok;
}

static void rm_tree_shallow(const std::string &dir)
{
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) rm_tree_shallow(child);
            else DeleteFileA(child.c_str());
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

int main(void)
{
    char tmp_base[512];
    DWORD n = GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    if (n == 0 || n >= sizeof(tmp_base)) return 1;
    std::string root = std::string(tmp_base) + "df_mounts_test_" + std::to_string(GetCurrentProcessId());
    std::string custom = root + "\\custom_test_game";
    std::string pkg_dir = custom + "\\packages\\props\\sample_box";
    std::string packs_dir = custom + "\\packs";
    std::string fake_game = root + "\\fake_game_install";

    rm_tree_shallow(root);
    CreateDirectoryA(root.c_str(), NULL);
    CreateDirectoryA(custom.c_str(), NULL);
    CreateDirectoryA((custom + "\\packages").c_str(), NULL);
    CreateDirectoryA((custom + "\\packages\\props").c_str(), NULL);
    CreateDirectoryA(pkg_dir.c_str(), NULL);
    CreateDirectoryA(packs_dir.c_str(), NULL);
    CreateDirectoryA(fake_game.c_str(), NULL);
    write_text_file(fake_game + "\\marker.bin", "ok");

    std::string env_path = fake_game;
    SetEnvironmentVariableA("DF_TEST_CUSTOM_GAME_DIR", env_path.c_str());

    const char *manifest =
        "{\n"
        "  \"id\": \"custom_test_game\",\n"
        "  \"title\": \"Custom Test Game\",\n"
        "  \"engine\": \"TestEngine 1\",\n"
        "  \"native_kind\": \"stock2016\",\n"
        "  \"description\": \"Synthetic mount for unit tests.\",\n"
        "  \"aliases\": [\"ctg\", \"custom-test\"],\n"
        "  \"env_vars\": [\"DF_TEST_CUSTOM_GAME_DIR\"],\n"
        "  \"signatures\": [\"marker.bin\"],\n"
        "  \"supports_ui_catalog\": false\n"
        "}\n";
    check(write_text_file(custom + "\\mount.json", manifest), "write synthetic mount.json");
    check(write_text_file(pkg_dir + "\\package.json",
                          "{\"id\":\"sample_box\",\"name\":\"Sample Box\",\"kind\":\"prop\"}\n"),
          "write synthetic package.json");
    check(write_text_file(packs_dir + "\\sample-pack.mod.json",
                          "{\"id\":\"sample-pack\",\"name\":\"Sample Pack\"}\n"),
          "write synthetic pack manifest");

    char canon[128] = { 0 };
    check(df_mount_canonical_id(root.c_str(), "eternal", canon, sizeof(canon)) &&
              strcmp(canon, "doom_eternal") == 0,
          "alias eternal -> doom_eternal");
    check(df_mount_canonical_id(root.c_str(), "darkages", canon, sizeof(canon)) &&
              strcmp(canon, "doom_dark_ages") == 0,
          "alias darkages -> doom_dark_ages");
    check(df_mount_canonical_id(root.c_str(), "codwaw", canon, sizeof(canon)) &&
              strcmp(canon, "cod_waw") == 0,
          "alias codwaw -> cod_waw");
    check(df_mount_canonical_id(root.c_str(), "ctg", canon, sizeof(canon)) &&
              strcmp(canon, "custom_test_game") == 0,
          "community mount alias ctg -> custom_test_game");
    check(strcmp(df_mount_native_kind("doom_eternal"), "eternal") == 0 &&
              strcmp(df_mount_native_kind("doom_dark_ages"), "darkages") == 0 &&
              strcmp(df_mount_native_kind("cod_waw"), "codwaw") == 0,
          "native kind mapping for canonical mount ids");

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    char *list_json = NULL;
    check(df_mount_list(NULL, root.c_str(), &list_json, &diags) && list_json != NULL,
          "df_mount_list returns JSON");
    if (list_json) {
        check(strstr(list_json, "\"custom_test_game\"") != NULL, "list includes custom_test_game");
        check(strstr(list_json, "\"doom_eternal\"") != NULL, "list includes built-in doom_eternal");
        check(strstr(list_json, "\"env:DF_TEST_CUSTOM_GAME_DIR\"") != NULL, "env_vars resolution works");
        check(strstr(list_json, "\"package_count\":1") != NULL, "counts 1 synthetic package");
        check(strstr(list_json, "\"pack_count\":1") != NULL, "counts 1 synthetic pack");
        free(list_json);
    }

    char *pkg_json = NULL;
    check(df_mount_list_packages(root.c_str(), "ctg", &pkg_json, &diags) && pkg_json != NULL,
          "df_mount_list_packages accepts alias");
    if (pkg_json) {
        check(strstr(pkg_json, "\"sample_box\"") != NULL, "enumerates sample_box package");
        check(strstr(pkg_json, "\"sample-pack\"") != NULL, "enumerates sample-pack pack");
        check(strstr(pkg_json, "\"count\":2") != NULL, "reports count=2");
        free(pkg_json);
    }

    df_diag_list_free(&diags);
    SetEnvironmentVariableA("DF_TEST_CUSTOM_GAME_DIR", NULL);
    rm_tree_shallow(root);
    return g_failures ? 1 : 0;
}
