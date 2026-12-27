/* dcc_bridges_test.cpp -- End-to-end verification suite for Phase 4 Lane 4:
 *   1. Blender 4.2-5.3+ blender_manifest.toml, TrenchBroom v8 GameConfig.cfg,
 *      and SnapmapPlus.fgd schema & pure 7-bit ASCII / zero-binary git invariants.
 *   2. Portable distribution packager (package.ps1 -> %TEMP%), verifying ZIP central
 *      directory forward-slash paths, zero .pyc entries, procedural PNG headers
 *      (Icon.png 64x64 + tools/clip_shoot_through.png 256x256), SHA256SUMS.txt,
 *      and clean git worktree status.
 *   3. TrenchBroom Valve 220 and Doom3 brushDef3 .map rooms with tools/caulk +
 *      tools/clip_shoot_through iron-bar clip brush -> df_cook_world_ex ->
 *      df_validate_bcm8_file proving solid 0x01 + shoot-through 0x18 actorclip_polygons > 0.
 *   4. Live Headless Blender 5.3.1 End-to-End Named-Pipe Sync Gate against
 *      df_coedit_server_start (\\.\pipe\doomforge-<hash16>), verifying BL_SKIN_4W
 *      detection + 1-click auto-fix, Blender 5.3 slotted Actions, socket_muzzle +
 *      wound_chest + SHOOT_THROUGH SNAPMAP_studio_metadata inside .glb, < 500 ms
 *      pipe round-trip, and native df_cook_model (.bmd6skl / .bmd6model / .bmd6anim).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/model/df_model_ext.h"
#include "cook/world/df_world_ext.h"

extern "C" {
#include "sha256.h"
}

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static bool file_exists_ascii(const std::string &path)
{
    DWORD attr = GetFileAttributesA(path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

static bool dir_exists_ascii(const std::string &path)
{
    DWORD attr = GetFileAttributesA(path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) != 0);
}

static void remove_tree_ascii(const std::string &dir)
{
    std::string pattern = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pattern.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) {
                continue;
            }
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

static bool read_file_bytes(const std::string &path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *f = std::fopen(path.c_str(), "rb");
    if (!f) return false;
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz < 0) {
        std::fclose(f);
        return false;
    }
    out.resize((size_t)sz);
    if (sz > 0 && std::fread(out.data(), 1, (size_t)sz, f) != (size_t)sz) {
        std::fclose(f);
        out.clear();
        return false;
    }
    std::fclose(f);
    return true;
}

static bool read_file_string(const std::string &path, std::string &out)
{
    std::vector<uint8_t> raw;
    if (!read_file_bytes(path, raw)) return false;
    out.assign((const char *)raw.data(), raw.size());
    return true;
}

static bool write_file_string(const std::string &path, const std::string &text)
{
    FILE *f = std::fopen(path.c_str(), "wb");
    if (!f) return false;
    size_t n = text.empty() ? 0 : std::fwrite(text.data(), 1, text.size(), f);
    std::fclose(f);
    return n == text.size();
}

static bool is_pure_7bit_ascii(const std::vector<uint8_t> &bytes)
{
    for (uint8_t b : bytes) {
        if (b > 0x7Fu) return false;
    }
    return true;
}

static void list_files_recursive(const std::string &dir, std::vector<std::string> &out_files)
{
    std::string pattern = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pattern.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        std::string child = dir + "\\" + fd.cFileName;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            list_files_recursive(child, out_files);
        } else {
            out_files.push_back(child);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static std::string find_repo_root()
{
    char cwd[1024] = "";
    GetCurrentDirectoryA((DWORD)sizeof(cwd), cwd);
    std::string cur = cwd;
    for (int depth = 0; depth < 5; depth++) {
        if (file_exists_ascii(cur + "\\build.ps1") &&
            file_exists_ascii(cur + "\\package.ps1")) {
            return cur;
        }
        size_t pos = cur.find_last_of("\\/");
        if (pos == std::string::npos) break;
        cur = cur.substr(0, pos);
    }
    return cwd;
}

static int run_process_sync(const std::string &cmdline, const std::string &workdir,
                            const std::vector<std::pair<std::string, std::string>> &extra_env,
                            std::string *out_output, DWORD timeout_ms = 120000)
{
    SECURITY_ATTRIBUTES sa = {};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    HANDLE hRead = NULL, hWrite = NULL;
    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return -1;
    SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

    std::vector<char> env_block;
    if (!extra_env.empty()) {
        LPCH cur_env = GetEnvironmentStringsA();
        if (cur_env) {
            const char *p = cur_env;
            while (*p) {
                size_t len = std::strlen(p);
                std::string entry(p, len);
                bool overridden = false;
                size_t eq = entry.find('=');
                if (eq != std::string::npos && eq > 0) {
                    std::string k = entry.substr(0, eq);
                    for (const auto &kv : extra_env) {
                        if (_stricmp(k.c_str(), kv.first.c_str()) == 0) {
                            overridden = true;
                            break;
                        }
                    }
                }
                if (!overridden) {
                    env_block.insert(env_block.end(), entry.begin(), entry.end());
                    env_block.push_back('\0');
                }
                p += len + 1;
            }
            FreeEnvironmentStringsA(cur_env);
        }
        for (const auto &kv : extra_env) {
            std::string line = kv.first + "=" + kv.second;
            env_block.insert(env_block.end(), line.begin(), line.end());
            env_block.push_back('\0');
        }
        env_block.push_back('\0');
    }

    STARTUPINFOA si = {};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    si.hStdOutput = hWrite;
    si.hStdError = hWrite;

    PROCESS_INFORMATION pi = {};
    std::vector<char> mutable_cmd(cmdline.begin(), cmdline.end());
    mutable_cmd.push_back('\0');

    BOOL started = CreateProcessA(
        NULL,
        mutable_cmd.data(),
        NULL,
        NULL,
        TRUE,
        CREATE_NO_WINDOW,
        env_block.empty() ? NULL : env_block.data(),
        workdir.empty() ? NULL : workdir.c_str(),
        &si,
        &pi);

    CloseHandle(hWrite);
    if (!started) {
        CloseHandle(hRead);
        return -1;
    }

    std::string captured;
    char buf[4096];
    for (;;) {
        DWORD got = 0;
        BOOL ok = ReadFile(hRead, buf, sizeof(buf), &got, NULL);
        if (!ok || got == 0) break;
        captured.append(buf, got);
    }
    CloseHandle(hRead);

    DWORD wait_rc = WaitForSingleObject(pi.hProcess, timeout_ms);
    DWORD exit_code = 999;
    if (wait_rc == WAIT_OBJECT_0) {
        GetExitCodeProcess(pi.hProcess, &exit_code);
    } else {
        TerminateProcess(pi.hProcess, 998);
        exit_code = 998;
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    if (out_output) *out_output = captured;
    return (int)exit_code;
}

/* -------------------------------------------------------------------------
 * Test 1: Static validation of blender_manifest.toml, GameConfig.cfg, and SnapmapPlus.fgd
 * ------------------------------------------------------------------------- */

static void test_manifests_and_schemas(const std::string &repo_root)
{
    std::string blender_dir = repo_root + "\\integrations\\blender\\io_snapmap_studio";
    std::string tb_dir = repo_root + "\\integrations\\trenchbroom\\SnapmapPlus";

    /* 1a. Pure 7-bit ASCII & zero binary artifacts under integrations/ */
    std::vector<std::string> bl_files;
    list_files_recursive(blender_dir, bl_files);
    CHECK(bl_files.size() >= 9u, "io_snapmap_studio contains manifest and Python modules");
    for (const std::string &fp : bl_files) {
        std::vector<uint8_t> raw;
        CHECK(read_file_bytes(fp, raw) && !raw.empty(), "read io_snapmap_studio file");
        CHECK(is_pure_7bit_ascii(raw), "io_snapmap_studio source file is pure 7-bit ASCII");
        CHECK(fp.find(".pyc") == std::string::npos &&
              fp.find(".pyd") == std::string::npos &&
              fp.find(".dll") == std::string::npos &&
              fp.find(".zip") == std::string::npos,
              "zero compiled .pyc/.pyd/.dll/.zip inside integrations/blender/io_snapmap_studio");
    }

    std::vector<std::string> tb_files;
    list_files_recursive(tb_dir, tb_files);
    CHECK(tb_files.size() >= 4u, "SnapmapPlus TrenchBroom integration contains config, FGD, and proxy generators");
    for (const std::string &fp : tb_files) {
        std::vector<uint8_t> raw;
        CHECK(read_file_bytes(fp, raw) && !raw.empty(), "read TrenchBroom integration file");
        CHECK(is_pure_7bit_ascii(raw), "TrenchBroom integration file is pure 7-bit ASCII");
        CHECK(fp.find(".png") == std::string::npos,
              "zero committed .png binary files inside integrations/trenchbroom/SnapmapPlus");
    }

    /* 1b. blender_manifest.toml required keys */
    std::string manifest;
    CHECK(read_file_string(blender_dir + "\\blender_manifest.toml", manifest),
          "read blender_manifest.toml");
    CHECK(manifest.find("schema_version = \"1.0.0\"") != std::string::npos,
          "blender_manifest.toml has schema_version = 1.0.0");
    CHECK(manifest.find("id = \"io_snapmap_studio\"") != std::string::npos,
          "blender_manifest.toml has id = io_snapmap_studio");
    CHECK(manifest.find("version = \"1.0.0\"") != std::string::npos,
          "blender_manifest.toml has version = 1.0.0");
    CHECK(manifest.find("name = \"Doomforge & Snapmap+ Bridge for DOOM 2016\"") != std::string::npos,
          "blender_manifest.toml has expected extension name");
    CHECK(manifest.find("type = \"add-on\"") != std::string::npos,
          "blender_manifest.toml has type = add-on");
    CHECK(manifest.find("blender_version_min = \"4.2.0\"") != std::string::npos,
          "blender_manifest.toml sets blender_version_min = 4.2.0");
    CHECK(manifest.find("blender_version_max") == std::string::npos,
          "blender_manifest.toml omits blender_version_max for forward 5.3+ compatibility");
    CHECK(manifest.find("SPDX:MIT") != std::string::npos ||
          manifest.find("SPDX:GPL-3.0-or-later") != std::string::npos,
          "blender_manifest.toml declares SPDX license");
    CHECK(manifest.find("[permissions]") != std::string::npos &&
          manifest.find("files = \"Export GLB sources and sync over local Doomforge named pipe\"") != std::string::npos,
          "blender_manifest.toml declares files permission");

    /* 1c. GameConfig.cfg TrenchBroom v8 JSON validation */
    std::string game_cfg;
    CHECK(read_file_string(tb_dir + "\\GameConfig.cfg", game_cfg), "read GameConfig.cfg");
    CHECK(game_cfg.find("\"version\": 8") != std::string::npos, "GameConfig.cfg is TrenchBroom version 8");
    CHECK(game_cfg.find("\"format\": \"Valve\"") != std::string::npos &&
          game_cfg.find("\"format\": \"Doom3\"") != std::string::npos,
          "GameConfig.cfg supports both Valve 220 and Doom3 brushDef3 formats");
    CHECK(game_cfg.find("\"tools/clip_shoot_through*\"") != std::string::npos &&
          game_cfg.find("\"tools/caulk*\"") != std::string::npos &&
          game_cfg.find("\"tools/sky*\"") != std::string::npos,
          "GameConfig.cfg defines shoot-through, caulk, and sky brush tags");
    CHECK(game_cfg.find("\"name\": \"shoot_through\"") != std::string::npos &&
          game_cfg.find("\"name\": \"monster_clip\"") != std::string::npos &&
          game_cfg.find("\"name\": \"no_collision\"") != std::string::npos &&
          game_cfg.find("\"name\": \"floor_support\"") != std::string::npos,
          "GameConfig.cfg defines all 4 DOOM 2016 surfaceflags");
    CHECK(game_cfg.find("\"-16384 -16384 -16384 16384 16384 16384\"") != std::string::npos,
          "GameConfig.cfg enforces [-16384, +16384] softMapBounds inside BCM8 int16 range");

    /* 1d. SnapmapPlus.fgd entity schema validation */
    std::string fgd;
    CHECK(read_file_string(tb_dir + "\\SnapmapPlus.fgd", fgd), "read SnapmapPlus.fgd");
    const char *required_fgd_tokens[] = {
        "= worldspawn",
        "= snap_portal",
        "= light :",
        "= light_spot",
        "\"static\"",
        "\"stationary_unshadowed\"",
        "\"stationary_shadowed\"",
        "\"dynamic\"",
        "= light_probe",
        "= snap_traversal",
        "= snd_zone",
        "= env_fog_area",
        "= prop_static_mod",
        "= info_episode_spawn",
    };
    for (const char *tok : required_fgd_tokens) {
        CHECK(fgd.find(tok) != std::string::npos, tok);
    }
}

/* -------------------------------------------------------------------------
 * Test 2: Portable distribution packager (package.ps1 -OutDir %TEMP%\...)
 * ------------------------------------------------------------------------- */

static uint16_t rd_u16_le(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_u32_le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint32_t rd_u32_be(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static bool inspect_zip_central_directory(const std::vector<uint8_t> &zip_bytes,
                                          std::vector<std::string> &out_entries)
{
    out_entries.clear();
    if (zip_bytes.size() < 22u) return false;

    /* Locate End of Central Directory (0x06054B50) scanning backward from EOF */
    size_t min_pos = zip_bytes.size() > 65557u ? (zip_bytes.size() - 65557u) : 0u;
    size_t eocd = std::string::npos;
    for (size_t pos = zip_bytes.size() - 22u;; pos--) {
        if (rd_u32_le(zip_bytes.data() + pos) == 0x06054B50u) {
            eocd = pos;
            break;
        }
        if (pos <= min_pos) break;
    }
    if (eocd == std::string::npos) return false;

    uint16_t cd_count = rd_u16_le(zip_bytes.data() + eocd + 10u);
    uint32_t cd_size = rd_u32_le(zip_bytes.data() + eocd + 12u);
    uint32_t cd_offset = rd_u32_le(zip_bytes.data() + eocd + 16u);
    if ((size_t)cd_offset + (size_t)cd_size > zip_bytes.size()) return false;

    size_t cursor = (size_t)cd_offset;
    for (uint16_t i = 0; i < cd_count; i++) {
        if (cursor + 46u > zip_bytes.size()) return false;
        if (rd_u32_le(zip_bytes.data() + cursor) != 0x02014B50u) return false;
        uint16_t name_len = rd_u16_le(zip_bytes.data() + cursor + 28u);
        uint16_t extra_len = rd_u16_le(zip_bytes.data() + cursor + 30u);
        uint16_t comment_len = rd_u16_le(zip_bytes.data() + cursor + 32u);
        if (cursor + 46u + name_len + extra_len + comment_len > zip_bytes.size()) return false;
        out_entries.emplace_back((const char *)(zip_bytes.data() + cursor + 46u), name_len);
        cursor += 46u + (size_t)name_len + (size_t)extra_len + (size_t)comment_len;
    }
    return true;
}

static bool verify_png_header(const std::string &path, uint32_t expected_w, uint32_t expected_h)
{
    std::vector<uint8_t> raw;
    if (!read_file_bytes(path, raw) || raw.size() < 33u) return false;
    const uint8_t k_png_sig[8] = { 0x89u, 0x50u, 0x4Eu, 0x47u, 0x0Du, 0x0Au, 0x1Au, 0x0Au };
    if (std::memcmp(raw.data(), k_png_sig, 8u) != 0) return false;
    if (rd_u32_be(raw.data() + 8u) != 13u) return false;
    if (std::memcmp(raw.data() + 12u, "IHDR", 4u) != 0) return false;
    uint32_t w = rd_u32_be(raw.data() + 16u);
    uint32_t h = rd_u32_be(raw.data() + 20u);
    return (w == expected_w && h == expected_h);
}

static void test_portable_packager(const std::string &repo_root, const std::string &work_tmp)
{
    std::string dist_out = work_tmp + "\\dist_pkg";
    std::string ps_cmd =
        "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"" +
        repo_root + "\\package.ps1\" -OutDir \"" + dist_out + "\"";
    std::string pkg_log;
    int rc = run_process_sync(ps_cmd, repo_root, {}, &pkg_log, 120000);
    if (rc != 0) {
        std::fprintf(stderr, "package.ps1 output:\n%s\n", pkg_log.c_str());
    }
    CHECK(rc == 0, "package.ps1 -OutDir %TEMP% succeeded");
    CHECK(!dir_exists_ascii(repo_root + "\\dist"),
          "package.ps1 -OutDir %TEMP% left zero untracked dist\\ directory in git worktree");

    CHECK(file_exists_ascii(dist_out + "\\doomforge.exe"), "packaged doomforge.exe exists");
    CHECK(file_exists_ascii(dist_out + "\\WebView2Loader.dll"), "packaged WebView2Loader.dll exists");
    CHECK(file_exists_ascii(dist_out + "\\LICENSE"), "packaged LICENSE exists");
    CHECK(file_exists_ascii(dist_out + "\\README.md"), "packaged README.md exists");
    CHECK(file_exists_ascii(dist_out + "\\ui\\web\\index.html"), "packaged ui\\web\\index.html exists");
    CHECK(file_exists_ascii(dist_out + "\\ui\\shared\\studio.css"), "packaged ui\\shared\\studio.css exists");

    /* Inspect io_snapmap_studio.zip central directory */
    std::string zip_path = dist_out + "\\integrations\\blender\\io_snapmap_studio.zip";
    std::vector<uint8_t> zip_bytes;
    CHECK(read_file_bytes(zip_path, zip_bytes) && zip_bytes.size() > 512u,
          "read packaged io_snapmap_studio.zip");
    std::vector<std::string> zip_entries;
    CHECK(inspect_zip_central_directory(zip_bytes, zip_entries) && zip_entries.size() >= 9u,
          "parsed io_snapmap_studio.zip central directory");

    bool has_manifest = false;
    bool has_init = false;
    bool has_live_sync = false;
    bool all_forward_slashes = true;
    bool zero_pyc = true;
    for (const std::string &e : zip_entries) {
        if (e.find('\\') != std::string::npos || e.find('/') == std::string::npos) {
            all_forward_slashes = false;
        }
        if (e.find(".pyc") != std::string::npos || e.find("__pycache__") != std::string::npos) {
            zero_pyc = false;
        }
        if (e == "io_snapmap_studio/blender_manifest.toml") has_manifest = true;
        if (e == "io_snapmap_studio/__init__.py") has_init = true;
        if (e == "io_snapmap_studio/live_sync.py") has_live_sync = true;
    }
    CHECK(all_forward_slashes, "every ZIP central directory path uses forward slashes");
    CHECK(zero_pyc, "ZIP central directory contains zero .pyc or __pycache__ entries");
    CHECK(has_manifest && has_init && has_live_sync,
          "ZIP contains io_snapmap_studio/blender_manifest.toml, __init__.py, and live_sync.py");

    /* Verify TrenchBroom staged files & procedural PNG magic + IHDR dimensions */
    std::string tb_out = dist_out + "\\integrations\\trenchbroom\\DOOM2016_SnapmapPlus";
    CHECK(file_exists_ascii(tb_out + "\\GameConfig.cfg"), "staged GameConfig.cfg exists");
    CHECK(file_exists_ascii(tb_out + "\\SnapmapPlus.fgd"), "staged SnapmapPlus.fgd exists");
    CHECK(verify_png_header(tb_out + "\\Icon.png", 64u, 64u),
          "procedural Icon.png has valid PNG magic and 64x64 IHDR");

    const char *tool_pngs[] = {
        "caulk", "nodraw", "clip_solid", "clip_shoot_through", "clip_monster",
        "floor_support", "sky", "trigger_flight", "sound_zone"
    };
    for (const char *tp : tool_pngs) {
        CHECK(verify_png_header(tb_out + "\\tools\\" + tp + ".png", 256u, 256u),
              "procedural tools/*.png has valid PNG magic and 256x256 IHDR");
        CHECK(verify_png_header(tb_out + "\\textures\\tools\\" + tp + ".png", 256u, 256u),
              "procedural textures/tools/*.png has valid PNG magic and 256x256 IHDR");
    }

    std::string sums;
    CHECK(read_file_string(dist_out + "\\SHA256SUMS.txt", sums) && !sums.empty(),
          "read packaged SHA256SUMS.txt");
    char zip_sha[65] = "";
    sh_sha256 s256;
    sh_sha256_init(&s256);
    sh_sha256_update(&s256, zip_bytes.data(), zip_bytes.size());
    sh_sha256_hex(&s256, zip_sha, 64u);
    std::string expected_zip_line = std::string(zip_sha) + "  integrations/blender/io_snapmap_studio.zip";
    CHECK(sums.find(expected_zip_line) != std::string::npos,
          "SHA256SUMS.txt records exact SHA-256 for integrations/blender/io_snapmap_studio.zip");
    CHECK(sums.find("  doomforge.exe\n") != std::string::npos &&
          sums.find("  integrations/trenchbroom/DOOM2016_SnapmapPlus/tools/clip_shoot_through.png\n") != std::string::npos,
          "SHA256SUMS.txt lists doomforge.exe and procedural tools/clip_shoot_through.png");
}

/* -------------------------------------------------------------------------
 * Test 3: Compile TrenchBroom Valve 220 & Doom3 brushDef3 .map rooms with
 *         tools/caulk + tools/clip_shoot_through iron-bar brush -> BCM8 0x18
 * ------------------------------------------------------------------------- */

static void emit_v220_box(FILE *f, float x0, float y0, float z0,
                          float x1, float y1, float z1, const char *mats[6])
{
    std::fprintf(f, "{\n");
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
                 x0, y0, z0, x0, y1, z0, x0, y0, z1, mats[0]);
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
                 x1, y0, z0, x1, y0, z1, x1, y1, z0, mats[1]);
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
                 x0, y0, z0, x0, y0, z1, x1, y0, z0, mats[2]);
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n",
                 x0, y1, z0, x1, y1, z0, x0, y1, z1, mats[3]);
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n",
                 x0, y0, z0, x1, y0, z0, x0, y1, z0, mats[4]);
    std::fprintf(f, "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n",
                 x0, y0, z1, x0, y1, z1, x1, y0, z1, mats[5]);
    std::fprintf(f, "}\n");
}

static void emit_bd3_box(FILE *f, float x0, float y0, float z0,
                         float x1, float y1, float z1, const char *mats[6])
{
    std::fprintf(f, "{\nbrushDef3\n{\n");
    std::fprintf(f, " ( -1 0 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  x0, mats[0]);
    std::fprintf(f, " (  1 0 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -x1, mats[1]);
    std::fprintf(f, " ( 0 -1 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  y0, mats[2]);
    std::fprintf(f, " ( 0  1 0 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -y1, mats[3]);
    std::fprintf(f, " ( 0 0 -1 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n",  z0, mats[4]);
    std::fprintf(f, " ( 0 0  1 %.4f ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"%s\" 0 0 0\n", -z1, mats[5]);
    std::fprintf(f, "}\n}\n");
}

static void test_trenchbroom_maps_cook(const std::string &work_tmp)
{
    const char *floor_mats[6] = {
        "tools/caulk", "tools/caulk", "tools/caulk",
        "tools/caulk", "tools/caulk", "industrial/uac_floor_plate"
    };
    const char *clip_mats[6] = {
        "tools/clip_shoot_through", "tools/clip_shoot_through", "tools/clip_shoot_through",
        "tools/clip_shoot_through", "tools/clip_shoot_through", "tools/clip_shoot_through"
    };

    /* 3a. TrenchBroom Valve 220 .map */
    {
        std::string map_v220 = work_tmp + "\\tb_ironbar_v220.map";
        std::string out_v220 = work_tmp + "\\out_tb_v220";
        FILE *f = std::fopen(map_v220.c_str(), "wb");
        CHECK(f != NULL, "create TrenchBroom Valve 220 .map");
        if (f) {
            std::fprintf(f, "// Game: DOOM 2016 (Doomforge & Snapmap+)\n// Format: Valve\n");
            std::fprintf(f, "{\n\"classname\" \"worldspawn\"\n\"mapversion\" \"220\"\n");
            emit_v220_box(f, -384.0f, -384.0f, -16.0f, 384.0f, 384.0f, 0.0f, floor_mats);
            std::fprintf(f, "}\n");
            /* Iron-bar shoot-through barrier brush using func_clip + tools/clip_shoot_through */
            std::fprintf(f, "{\n\"classname\" \"func_clip\"\n");
            emit_v220_box(f, -16.0f, -192.0f, 0.0f, 16.0f, 192.0f, 128.0f, clip_mats);
            std::fprintf(f, "}\n");
            std::fprintf(f, "{\n\"classname\" \"snap_portal\"\n\"origin\" \"384 0 0\"\n\"facing\" \"east\"\n}\n");
            std::fclose(f);
        }

        df_diag_list_t diags = {};
        df_cook_world_ext_req_t ext = {};
        ext.base.input_path = map_v220.c_str();
        ext.base.out_dir = out_v220.c_str();
        ext.base.module_name = "tb_v220_ironbar";
        ext.base.snap_portals_512x256 = 1;
        ext.base.bake_all_8_aas_classes = 0;
        ext.salt = "tbv22001";

        CHECK(df_cook_world_ex(&ext, &diags) == 1 && diags.error_count == 0u,
              "df_cook_world_ex compiled TrenchBroom Valve 220 .map cleanly");

        df_bcm_info_t bcm = {};
        std::string bcm_path = out_v220 + "\\_combo\\world.bcm";
        CHECK(df_validate_bcm8_file(bcm_path.c_str(), &bcm, &diags) == 1,
              "df_validate_bcm8_file accepted Valve 220 _combo/world.bcm");
        CHECK(bcm.solid_polygons > 0u, "Valve 220 BCM8 contains 0x01 solid polygons");
        CHECK(bcm.actorclip_polygons > 0u,
              "Valve 220 BCM8 contains 0x18 shoot-through actorclip_polygons > 0");
        CHECK((bcm.model_mask & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP &&
              (bcm.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u,
              "Valve 220 BCM8 model_mask sets 0x18 shoot-through and clears forbidden 0x9400");

        std::string bmodel_raw;
        CHECK(read_file_string(out_v220 + "\\_combo\\_world.bmodel", bmodel_raw),
              "read Valve 220 _combo/_world.bmodel");
        CHECK(bmodel_raw.find("uac_floor_plate") != std::string::npos &&
              bmodel_raw.find("caulk") == std::string::npos &&
              bmodel_raw.find("clip_shoot_through") == std::string::npos,
              "Valve 220 render .bmodel keeps floor material and strips tools/caulk & tools/clip_shoot_through");
        df_diag_list_free(&diags);
    }

    /* 3b. TrenchBroom Doom3 brushDef3 .map */
    {
        std::string map_bd3 = work_tmp + "\\tb_ironbar_bd3.map";
        std::string out_bd3 = work_tmp + "\\out_tb_bd3";
        FILE *f = std::fopen(map_bd3.c_str(), "wb");
        CHECK(f != NULL, "create TrenchBroom Doom3 brushDef3 .map");
        if (f) {
            std::fprintf(f, "Version 2\n// Game: DOOM 2016 (Doomforge & Snapmap+)\n// Format: Doom3\n");
            std::fprintf(f, "{\n\"classname\" \"worldspawn\"\n");
            emit_bd3_box(f, -384.0f, -384.0f, -16.0f, 384.0f, 384.0f, 0.0f, floor_mats);
            std::fprintf(f, "}\n");
            std::fprintf(f, "{\n\"classname\" \"func_clip\"\n");
            emit_bd3_box(f, -16.0f, -192.0f, 0.0f, 16.0f, 192.0f, 128.0f, clip_mats);
            std::fprintf(f, "}\n");
            std::fclose(f);
        }

        df_diag_list_t diags = {};
        df_cook_world_ext_req_t ext = {};
        ext.base.input_path = map_bd3.c_str();
        ext.base.out_dir = out_bd3.c_str();
        ext.base.module_name = "tb_bd3_ironbar";
        ext.base.snap_portals_512x256 = 0;
        ext.base.bake_all_8_aas_classes = 0;
        ext.salt = "tbbd3001";

        CHECK(df_cook_world_ex(&ext, &diags) == 1 && diags.error_count == 0u,
              "df_cook_world_ex compiled TrenchBroom Doom3 brushDef3 .map cleanly");

        df_bcm_info_t bcm = {};
        std::string bcm_path = out_bd3 + "\\_combo\\world.bcm";
        CHECK(df_validate_bcm8_file(bcm_path.c_str(), &bcm, &diags) == 1,
              "df_validate_bcm8_file accepted brushDef3 _combo/world.bcm");
        CHECK(bcm.solid_polygons > 0u, "brushDef3 BCM8 contains 0x01 solid polygons");
        CHECK(bcm.actorclip_polygons > 0u,
              "brushDef3 BCM8 contains 0x18 shoot-through actorclip_polygons > 0");
        CHECK((bcm.model_mask & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP &&
              (bcm.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u,
              "brushDef3 BCM8 model_mask sets 0x18 shoot-through and clears forbidden 0x9400");
        df_diag_list_free(&diags);
    }
}

/* -------------------------------------------------------------------------
 * Test 4: Live Headless Blender 5.3.1 End-to-End Named-Pipe Sync Gate
 * ------------------------------------------------------------------------- */

static std::string detect_blender_exe()
{
    char env_buf[1024] = "";
    DWORD env_len = GetEnvironmentVariableA("BLENDER_EXE", env_buf, (DWORD)sizeof(env_buf));
    if (env_len > 0 && env_len < sizeof(env_buf) && file_exists_ascii(env_buf)) {
        return env_buf;
    }

    const char *steam_blender = "D:\\SteamLibrary\\steamapps\\common\\Blender\\blender.exe";
    if (file_exists_ascii(steam_blender)) {
        return steam_blender;
    }

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA("C:\\Program Files\\Blender Foundation\\*", &fd);
    std::string best_pf;
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string cand = std::string("C:\\Program Files\\Blender Foundation\\") + fd.cFileName + "\\blender.exe";
            if (file_exists_ascii(cand) && cand > best_pf) {
                best_pf = cand;
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    if (!best_pf.empty()) return best_pf;

    char path_hit[1024] = "";
    if (SearchPathA(NULL, "blender.exe", NULL, (DWORD)sizeof(path_hit), path_hit, NULL) > 0 &&
        file_exists_ascii(path_hit)) {
        return path_hit;
    }
    return "";
}

struct coedit_test_events_t {
    CRITICAL_SECTION lock;
    int cook_notified;
    int file_written;
    int external_changed;
    std::string last_cook_rel;
    std::string last_written_rel;
};

static void on_blender_pipe_event(void *user_data, const char *event_kind,
                                  const char *rel_path, const char *payload_json)
{
    (void)payload_json;
    coedit_test_events_t *st = (coedit_test_events_t *)user_data;
    EnterCriticalSection(&st->lock);
    if (std::strcmp(event_kind, "cook_notified") == 0) {
        st->cook_notified++;
        st->last_cook_rel = rel_path ? rel_path : "";
    } else if (std::strcmp(event_kind, "file_written") == 0) {
        st->file_written++;
        st->last_written_rel = rel_path ? rel_path : "";
    } else if (std::strcmp(event_kind, "external_file_changed") == 0) {
        st->external_changed++;
    }
    LeaveCriticalSection(&st->lock);
}

struct pipe_poll_ctx_t {
    df_coedit_bus_t *bus;
    std::atomic<int> stop;
};

static DWORD WINAPI pipe_poll_thread(LPVOID param)
{
    pipe_poll_ctx_t *ctx = (pipe_poll_ctx_t *)param;
    while (ctx->stop.load() == 0) {
        int n = df_coedit_server_poll(ctx->bus, 32);
        if (n == 0) Sleep(1);
    }
    df_coedit_server_poll(ctx->bus, 64);
    return 0;
}

static bool extract_glb_json_chunk(const std::string &glb_path, std::string &out_json)
{
    out_json.clear();
    std::vector<uint8_t> raw;
    if (!read_file_bytes(glb_path, raw) || raw.size() < 20u) return false;
    uint32_t magic = rd_u32_le(raw.data());
    uint32_t version = rd_u32_le(raw.data() + 4u);
    uint32_t total_len = rd_u32_le(raw.data() + 8u);
    uint32_t c0_len = rd_u32_le(raw.data() + 12u);
    uint32_t c0_type = rd_u32_le(raw.data() + 16u);
    if (magic != 0x46546C67u || version != 2u || c0_type != 0x4E4F534Au) return false;
    if (total_len > raw.size() || 20u + (size_t)c0_len > raw.size()) return false;
    out_json.assign((const char *)(raw.data() + 20u), (size_t)c0_len);
    return true;
}

static void test_live_headless_blender_pipe_sync(const std::string &repo_root, const std::string &work_tmp)
{
    std::string blender_exe = detect_blender_exe();
    if (blender_exe.empty()) {
        std::printf("[SKIP] blender.exe not installed on CI runner\n");
        return;
    }
    std::printf("[dcc_bridges] Found Blender executable: %s\n", blender_exe.c_str());

    std::string mod_dir = work_tmp + "\\live_pipe_mod";
    std::string offline_mod_dir = work_tmp + "\\offline_cli_mod";
    std::string user_res = work_tmp + "\\blender_user_res";
    std::string driver_py = work_tmp + "\\blender_driver.py";
    std::string report_json_path = work_tmp + "\\blender_report.json";
    std::string doomforge_exe_path = repo_root + "\\build\\doomforge.exe";
    CreateDirectoryA(user_res.c_str(), NULL);

    df_diag_list_t diags = {};

    /* Validate and install packaged io_snapmap_studio.zip into isolated BLENDER_USER_RESOURCES */
    std::string pkg_zip = work_tmp + "\\dist_pkg\\integrations\\blender\\io_snapmap_studio.zip";
    CHECK(file_exists_ascii(pkg_zip), "packaged io_snapmap_studio.zip ready for Blender extension install");
    if (file_exists_ascii(pkg_zip)) {
        std::string val_out;
        std::string val_cmd = "\"" + blender_exe + "\" --command extension validate \"" + pkg_zip + "\"";
        int val_rc = run_process_sync(
            val_cmd,
            work_tmp,
            { { "PYTHONDONTWRITEBYTECODE", "1" }, { "BLENDER_USER_RESOURCES", user_res } },
            &val_out,
            60000);
        if (val_rc != 0) {
            std::fprintf(stderr, "blender extension validate output:\n%s\n", val_out.c_str());
        }
        CHECK(val_rc == 0, "blender --command extension validate accepted packaged io_snapmap_studio.zip");

        std::string inst_out;
        std::string inst_cmd =
            "\"" + blender_exe + "\" --factory-startup --command extension install-file \"" +
            pkg_zip + "\" --repo user_default --enable";
        int inst_rc = run_process_sync(
            inst_cmd,
            work_tmp,
            { { "PYTHONDONTWRITEBYTECODE", "1" }, { "BLENDER_USER_RESOURCES", user_res } },
            &inst_out,
            60000);
        if (inst_rc != 0) {
            std::fprintf(stderr, "blender extension install-file output:\n%s\n", inst_out.c_str());
        }
        CHECK(inst_rc == 0 && inst_out.find("io_snapmap_studio") != std::string::npos,
              "blender --command extension install-file installed and enabled io_snapmap_studio");
    }

    CHECK(df_studio_init_project(offline_mod_dir.c_str(), "blnd0002", "Blender Offline Fallback Mod", "Tester", "enemy", &diags) == 1,
          "initialized second Rule-46 mod workspace for headless CLI cook fallback check");
    CHECK(df_studio_init_project(mod_dir.c_str(), "blnd0001", "Blender Pipe Mod", "Tester", "enemy", &diags) == 1,
          "initialized Rule-46 mod project for Blender live-sync gate");

    char expected_pipe[128] = "";
    CHECK(df_coedit_pipe_name(mod_dir.c_str(), expected_pipe, sizeof(expected_pipe)) == 1,
          "computed expected \\\\.\\pipe\\doomforge-<hash16> pipe path");

    coedit_test_events_t ev_state = {};
    InitializeCriticalSection(&ev_state.lock);

    df_coedit_bus_t *bus = df_coedit_server_start(mod_dir.c_str(), on_blender_pipe_event, &ev_state, &diags);
    CHECK(bus != NULL, "started live df_coedit_server_start named-pipe server");
    if (!bus) {
        DeleteCriticalSection(&ev_state.lock);
        df_diag_list_free(&diags);
        return;
    }

    pipe_poll_ctx_t poll_ctx = { bus, 0 };
    HANDLE hPoll = CreateThread(NULL, 0, pipe_poll_thread, &poll_ctx, 0, NULL);
    CHECK(hPoll != NULL, "spawned C++ df_coedit_server_poll thread");

    auto escape_py = [](const std::string &s) {
        std::string r;
        for (char c : s) {
            if (c == '\\') r += "\\\\";
            else if (c == '"') r += "\\\"";
            else r += c;
        }
        return r;
    };

    std::string raw_hook_glb = work_tmp + "\\raw_hook_check.glb";
    std::string py_src =
        "import json, os, sys, bpy, addon_utils\n"
        "sys.dont_write_bytecode = True\n"
        "# Verify installed extension bl_ext.user_default.io_snapmap_studio loads cleanly\n"
        "ext_mod_name = 'bl_ext.user_default.io_snapmap_studio'\n"
        "if ext_mod_name not in bpy.context.preferences.addons:\n"
        "    addon_utils.enable(ext_mod_name, default_set=True, persistent=False)\n"
        "assert ext_mod_name in bpy.context.preferences.addons, 'Extension not enabled in preferences.addons'\n"
        "io_snapmap_studio = sys.modules[ext_mod_name]\n"
        "\n"
        "mod_dir = \"" + escape_py(mod_dir) + "\"\n"
        "offline_mod_dir = \"" + escape_py(offline_mod_dir) + "\"\n"
        "doomforge_exe = \"" + escape_py(doomforge_exe_path) + "\"\n"
        "raw_hook_glb = \"" + escape_py(raw_hook_glb) + "\"\n"
        "expected_pipe = \"" + escape_py(expected_pipe) + "\"\n"
        "report_path = \"" + escape_py(report_json_path) + "\"\n"
        "\n"
        "# Verify canonical pipe hash parity across slash/casing variants\n"
        "py_pipe = io_snapmap_studio.compute_coedit_pipe_name(mod_dir.replace('\\\\', '/') + '/')\n"
        "assert py_pipe == expected_pipe, f'Pipe mismatch: {py_pipe} != {expected_pipe}'\n"
        "\n"
        "# Clear factory scene objects\n"
        "for obj in list(bpy.data.objects):\n"
        "    bpy.data.objects.remove(obj, do_unlink=True)\n"
        "\n"
        "# 1. Build 8-bone Armature\n"
        "arm_data = bpy.data.armatures.new('demon_arm_data')\n"
        "arm_obj = bpy.data.objects.new('demon_arm', arm_data)\n"
        "bpy.context.scene.collection.objects.link(arm_obj)\n"
        "bpy.context.view_layer.objects.active = arm_obj\n"
        "bpy.ops.object.mode_set(mode='EDIT')\n"
        "prev_eb = None\n"
        "for j in range(8):\n"
        "    eb = arm_data.edit_bones.new(f'spine_{j}')\n"
        "    eb.head = (0.0, 0.0, 0.25 * j)\n"
        "    eb.tail = (0.0, 0.0, 0.25 * (j + 1))\n"
        "    if prev_eb is not None:\n"
        "        eb.parent = prev_eb\n"
        "    prev_eb = eb\n"
        "bpy.ops.object.mode_set(mode='OBJECT')\n"
        "\n"
        "# 2. Build skinned Cube mesh (with negative X scale + 6 weights on vertex 0)\n"
        "bpy.ops.mesh.primitive_cube_add(size=0.6, location=(0.0, 0.0, 0.5))\n"
        "cube = bpy.context.active_object\n"
        "cube.name = 'demon_mesh'\n"
        "cube.scale = (-1.0, 1.0, 1.0)\n"
        "mat = bpy.data.materials.new('materials/monsters/cyber_imp')\n"
        "cube.data.materials.append(mat)\n"
        "arm_mod = cube.modifiers.new(name='Armature', type='ARMATURE')\n"
        "arm_mod.object = arm_obj\n"
        "cube.parent = arm_obj\n"
        "vgs = [cube.vertex_groups.new(name=f'spine_{j}') for j in range(6)]\n"
        "for v in cube.data.vertices:\n"
        "    if v.index == 0:\n"
        "        weights6 = [0.30, 0.24, 0.18, 0.13, 0.09, 0.06]\n"
        "        for j, w in enumerate(weights6):\n"
        "            vgs[j].add([0], w, 'REPLACE')\n"
        "    else:\n"
        "        vgs[0].add([v.index], 0.7, 'REPLACE')\n"
        "        vgs[1].add([v.index], 0.3, 'REPLACE')\n"
        "\n"
        "# 3. Author Blender 5.3 slotted Action initially starting at negative frame -4\n"
        "bpy.context.scene.frame_start = 1\n"
        "bpy.context.scene.frame_end = 15\n"
        "arm_obj.animation_data_create()\n"
        "act = bpy.data.actions.new(name='idle_pose')\n"
        "arm_obj.animation_data.action = act\n"
        "if hasattr(act, 'slots') and hasattr(arm_obj.animation_data, 'action_slot'):\n"
        "    if len(act.slots) == 0:\n"
        "        slot = act.slots.new(id_type='OBJECT', name='demon_arm')\n"
        "    else:\n"
        "        slot = act.slots[0]\n"
        "    arm_obj.animation_data.action_slot = slot\n"
        "pb0 = arm_obj.pose.bones['spine_0']\n"
        "pb1 = arm_obj.pose.bones['spine_1']\n"
        "pb0.rotation_mode = 'QUATERNION'\n"
        "pb1.rotation_mode = 'QUATERNION'\n"
        "bpy.context.scene.frame_set(-4)\n"
        "pb0.location = (0.0, 0.0, 0.0)\n"
        "pb1.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)\n"
        "pb0.keyframe_insert(data_path='location', frame=-4)\n"
        "pb1.keyframe_insert(data_path='rotation_quaternion', frame=-4)\n"
        "bpy.context.scene.frame_set(10)\n"
        "pb0.location = (0.15, 0.0, 0.0)\n"
        "pb1.rotation_quaternion = (0.9800666, 0.0, 0.1986693, 0.0)\n"
        "pb0.keyframe_insert(data_path='location', frame=10)\n"
        "pb1.keyframe_insert(data_path='rotation_quaternion', frame=10)\n"
        "fcurves_5x = list(io_snapmap_studio.iter_action_fcurves(act))\n"
        "assert len(fcurves_5x) >= 7, f'Expected >= 7 fcurves from slotted Action, got {len(fcurves_5x)}'\n"
        "\n"
        "# Preflight MUST catch BL_SKIN_4W, BL_SCALE_UNITS, and BL_ANIM_5X, and 1-click operators fix all three!\n"
        "pf_before = io_snapmap_studio.run_preflight_audit(bpy.context, bpy.context.scene.collection)\n"
        "assert pf_before.has_code('BL_SKIN_4W'), f'Missing BL_SKIN_4W: {pf_before.to_dict()}'\n"
        "assert pf_before.has_code('BL_SCALE_UNITS'), f'Missing BL_SCALE_UNITS: {pf_before.to_dict()}'\n"
        "assert pf_before.has_code('BL_ANIM_5X'), f'Missing BL_ANIM_5X: {pf_before.to_dict()}'\n"
        "assert 'FINISHED' in bpy.ops.snapmap.fix_skin_4w()\n"
        "assert 'FINISHED' in bpy.ops.snapmap.fix_scale_units()\n"
        "assert 'FINISHED' in bpy.ops.snapmap.fix_anim_5x()\n"
        "v0_weights = [g.weight for g in cube.data.vertices[0].groups if g.weight > 1e-6]\n"
        "assert len(v0_weights) == 4 and abs(sum(v0_weights) - 1.0) < 1e-4, f'Bad fixed weights: {v0_weights}'\n"
        "\n"
        "# Also verify legacy Blender 4.x action.fcurves fallback path via mock object\n"
        "class _MockLegacyAction:\n"
        "    def __init__(self, fcs):\n"
        "        self.fcurves = fcs\n"
        "assert len(list(io_snapmap_studio.iter_action_fcurves(_MockLegacyAction(['fc0', 'fc1'])))) == 2\n"
        "\n"
        "# 4. Add socket_muzzle bone-parented Empty + wound_chest sphere Empty + SHOOT_THROUGH sub-collection\n"
        "sock = bpy.data.objects.new('socket_muzzle', None)\n"
        "sock.empty_display_type = 'ARROWS'\n"
        "sock.parent = arm_obj\n"
        "sock.parent_type = 'BONE'\n"
        "sock.parent_bone = 'spine_7'\n"
        "sock.location = (0.0, 0.25, 0.05)\n"
        "sock.snapmap.preview_fx = 'fx/weapons/plasma_muzzle'\n"
        "bpy.context.scene.collection.objects.link(sock)\n"
        "\n"
        "wound = bpy.data.objects.new('wound_chest', None)\n"
        "wound.empty_display_type = 'SPHERE'\n"
        "wound.empty_display_size = 0.22\n"
        "wound.parent = arm_obj\n"
        "wound.parent_type = 'BONE'\n"
        "wound.parent_bone = 'spine_2'\n"
        "wound.snapmap.wound_kind = 'big'\n"
        "wound.snapmap.parts = 'chest'\n"
        "wound.snapmap.opens_damage = 225\n"
        "bpy.context.scene.collection.objects.link(wound)\n"
        "\n"
        "sub_col = bpy.data.collections.new('Collision_ShootThrough')\n"
        "sub_col.snapmap.bcm_preset = 'SHOOT_THROUGH'\n"
        "sub_col.snapmap.surface_type = 3\n"
        "bpy.context.scene.collection.children.link(sub_col)\n"
        "\n"
        "pf_after = io_snapmap_studio.run_preflight_audit(bpy.context, bpy.context.scene.collection)\n"
        "assert pf_after.ok and pf_after.error_count == 0, f'Expected 0 preflight errors: {pf_after.to_dict()}'\n"
        "\n"
        "# 5. Verify raw bpy.ops.export_scene.gltf triggers glTF2ExportUserExtension natively!\n"
        "bpy.context.scene.collection.snapmap.asset_role = 'ACTOR_MD6'\n"
        "bpy.context.scene.collection.snapmap.asset_slug = 'cyber_imp'\n"
        "bpy.ops.export_scene.gltf(filepath=raw_hook_glb, check_existing=False, export_format='GLB')\n"
        "hook_meta = io_snapmap_studio.read_glb_snapmap_metadata(raw_hook_glb)\n"
        "assert hook_meta is not None and len(hook_meta.get('sockets', [])) == 1, f'glTF2ExportUserExtension hook missing: {hook_meta}'\n"
        "\n"
        "# 6. Run live_sync over \\\\.\\pipe\\doomforge-<hash16>\n"
        "bpy.context.scene.snapmap.mod_dir = mod_dir\n"
        "sync_res = io_snapmap_studio.live_sync_to_doomforge(context=bpy.context, root_collection=bpy.context.scene.collection)\n"
        "assert sync_res['ok'] and sync_res['transport'] == 'pipe', f'Live sync failed: {sync_res}'\n"
        "\n"
        "# 7. Verify seamless headless doomforge.exe cook CLI fallback when no pipe server is running\n"
        "cli_sync = io_snapmap_studio.live_sync_to_doomforge(\n"
        "    context=bpy.context,\n"
        "    root_collection=bpy.context.scene.collection,\n"
        "    mod_dir=offline_mod_dir,\n"
        "    doomforge_exe=doomforge_exe,\n"
        ")\n"
        "assert cli_sync['ok'] and cli_sync['transport'] == 'cli', f'CLI fallback failed: {cli_sync}'\n"
        "\n"
        "out_report = {\n"
        "    'blender_version': bpy.app.version_string,\n"
        "    'slotted_5x': io_snapmap_studio.is_slotted_action_5x(act),\n"
        "    'fcurve_count': len(fcurves_5x),\n"
        "    'preflight_before_errors': pf_before.error_count,\n"
        "    'preflight_after_errors': pf_after.error_count,\n"
        "    'sync': sync_res,\n"
        "    'cli_fallback': cli_sync,\n"
        "}\n"
        "with open(report_path, 'w', encoding='utf-8') as f:\n"
        "    json.dump(out_report, f, indent=2)\n";

    CHECK(write_file_string(driver_py, py_src), "wrote headless Blender 5.3.1 driver script");

    std::string bl_cmd =
        "\"" + blender_exe + "\" --background --factory-startup --python-exit-code 1 --python \"" +
        driver_py + "\"";
    std::string bl_out;
    int bl_rc = run_process_sync(
        bl_cmd,
        work_tmp,
        {
            { "PYTHONDONTWRITEBYTECODE", "1" },
            { "BLENDER_USER_RESOURCES", user_res },
        },
        &bl_out,
        120000);

    poll_ctx.stop.store(1);
    WaitForSingleObject(hPoll, 5000);
    CloseHandle(hPoll);

    if (bl_rc != 0) {
        std::fprintf(stderr, "Blender headless output:\n%s\n", bl_out.c_str());
    }
    CHECK(bl_rc == 0, "headless Blender 5.3.1 driver exited cleanly with code 0");

    /* Verify C++ server bus received live pipe notifications with zero false watcher echoes */
    CHECK(ev_state.cook_notified == 1 &&
          ev_state.last_cook_rel == ".studio/sources/models/cyber_imp.glb",
          "df_coedit_server_poll received cook_notified for .studio/sources/models/cyber_imp.glb");
    CHECK(ev_state.file_written == 1 &&
          ev_state.last_written_rel == ".studio/recipes/cyber_imp.model.json",
          "df_coedit_server_poll wrote .studio/recipes/cyber_imp.model.json transactionally");
    CHECK(ev_state.external_changed == 0,
          "zero false external_file_changed watcher echoes during atomic Blender GLB live sync");

    df_coedit_server_stop(bus);
    DeleteCriticalSection(&ev_state.lock);

    /* Verify Blender report JSON & < 500 ms pipe round-trip */
    std::string rep_json;
    CHECK(read_file_string(report_json_path, rep_json), "read headless Blender report JSON");
    CHECK(rep_json.find("\"transport\": \"pipe\"") != std::string::npos,
          "live_sync_to_doomforge used Win32 named-pipe transport");
    CHECK(rep_json.find("\"preflight_before_errors\": 3") != std::string::npos &&
          rep_json.find("\"preflight_after_errors\": 0") != std::string::npos,
          "Preflight detected BL_SKIN_4W + BL_SCALE_UNITS + BL_ANIM_5X and 1-click operators cleared all 3 to 0");
    CHECK(file_exists_ascii(offline_mod_dir + "\\meshes\\cyber_imp.bmd6model") &&
          file_exists_ascii(offline_mod_dir + "\\meshes\\cyber_imp.bmd6skl"),
          "headless doomforge.exe cook CLI fallback cooked .bmd6model and .bmd6skl when pipe server was offline");

    double pipe_ms = 9999.0;
    size_t ppos = rep_json.find("\"pipe_roundtrip_ms\":");
    if (ppos != std::string::npos) {
        pipe_ms = std::atof(rep_json.c_str() + ppos + 20);
    }
    CHECK(pipe_ms > 0.0 && pipe_ms < 500.0,
          "named-pipe round-trip completed in < 500 ms");

    /* Inspect exported .glb JSON chunk directly in C++ for SNAPMAP_studio_metadata */
    std::string glb_path = mod_dir + "\\.studio\\sources\\models\\cyber_imp.glb";
    std::string glb_json;
    CHECK(extract_glb_json_chunk(glb_path, glb_json), "parsed exported cyber_imp.glb v2 JSON chunk");
    CHECK(glb_json.find("\"SNAPMAP_studio_metadata\"") != std::string::npos &&
          glb_json.find("\"socket_muzzle\"") != std::string::npos &&
          glb_json.find("\"wound_chest\"") != std::string::npos &&
          glb_json.find("\"SHOOT_THROUGH\"") != std::string::npos &&
          glb_json.find("\"0x18\"") != std::string::npos,
          "cyber_imp.glb embeds SNAPMAP_studio_metadata with socket_muzzle, wound_chest, and 0x18 SHOOT_THROUGH");

    /* Cook .bmd6skl + .bmd6model + .bmd6anim natively from Blender 5.3.1's exported .glb! */
    std::string skl_out = mod_dir + "\\meshes\\cyber_imp.bmd6skl";
    std::string mesh_out = mod_dir + "\\meshes\\cyber_imp.bmd6model";
    std::string anim_out = mod_dir + "\\animations\\cyber_imp_idle.bmd6anim";
    CreateDirectoryA((mod_dir + "\\meshes").c_str(), NULL);
    CreateDirectoryA((mod_dir + "\\animations").c_str(), NULL);

    df_diag_list_t cook_diags = {};
    df_cook_model_req_t mreq = {};
    mreq.kind = DF_MODEL_SKELETAL_MD6;
    mreq.input_path = glb_path.c_str();
    mreq.output_path = mesh_out.c_str();
    mreq.skeleton_path = skl_out.c_str();
    mreq.scale = 52.493438f;
    int mok = df_cook_model(&mreq, &cook_diags);
    if (!mok) {
        for (size_t i = 0; i < cook_diags.count; i++) {
            std::fprintf(stderr, "md6 cook diag[%zu]: %s: %s\n",
                         i, cook_diags.items[i].code, cook_diags.items[i].message);
        }
    }
    CHECK(mok == 1 && cook_diags.error_count == 0u,
          "df_cook_model cooked Blender 5.3.1 .glb into .bmd6skl and .bmd6model with 0 errors");

    df_cook_model_req_t areq = {};
    areq.kind = DF_MODEL_ANIM_MD6;
    areq.input_path = glb_path.c_str();
    areq.output_path = anim_out.c_str();
    areq.skeleton_path = skl_out.c_str();
    areq.scale = 52.493438f;
    int aok = df_cook_model(&areq, &cook_diags);
    if (!aok) {
        for (size_t i = 0; i < cook_diags.count; i++) {
            std::fprintf(stderr, "anim cook diag[%zu]: %s: %s\n",
                         i, cook_diags.items[i].code, cook_diags.items[i].message);
        }
    }
    CHECK(aok == 1 && cook_diags.error_count == 0u,
          "df_cook_model cooked Blender 5.3.1 slotted Action .glb into .bmd6anim with 0 errors");

    std::vector<uint8_t> skl_bytes, mesh_bytes, anim_bytes;
    CHECK(read_file_bytes(skl_out, skl_bytes) && !skl_bytes.empty(), "read cooked .bmd6skl");
    CHECK(read_file_bytes(mesh_out, mesh_bytes) && !mesh_bytes.empty(), "read cooked .bmd6model");
    CHECK(read_file_bytes(anim_out, anim_bytes) && !anim_bytes.empty(), "read cooked .bmd6anim");

    if (!skl_bytes.empty() && !mesh_bytes.empty() && !anim_bytes.empty()) {
        df_md6skl_parsed_t skl = {};
        df_md6mesh_parsed_t mesh = {};
        df_md6anim_info_t ainfo = {};
        CHECK(df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, &cook_diags) == 1 &&
              !(skl.num_joints > 8u && skl.num_joints < 24u),
              "df_md6skl_parse validated cooked Blender 5.3.1 .bmd6skl R-004 invariant");
        CHECK(df_md6mesh_parse(mesh_bytes.data(), mesh_bytes.size(), &mesh, &cook_diags) == 1 &&
              mesh.mesh_count >= 1u && mesh.meshes[0].num_tris == 12u,
              "df_md6mesh_parse validated cooked 12-triangle skinned Cube .bmd6model");
        CHECK(df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ainfo, &cook_diags) == 1 &&
              ainfo.crc == skl.crc && ainfo.num_frames >= 2u &&
              !(ainfo.anim_r_count > 8u && ainfo.anim_r_count < 24u),
              "df_md6anim_inspect validated cooked Blender 5.3.1 slotted Action .bmd6anim");
        df_md6mesh_free(&mesh);
        df_md6skl_free(&skl);
    }

    df_diag_list_free(&cook_diags);
    df_diag_list_free(&diags);
}

int main()
{
    std::string repo_root = find_repo_root();

    char tmp_base[MAX_PATH] = "";
    DWORD tlen = GetTempPathA(MAX_PATH, tmp_base);
    char work_buf[MAX_PATH] = "";
    std::snprintf(work_buf, sizeof(work_buf), "%sdf_dcc_bridges_%lu",
                  (tlen > 0 && tlen < MAX_PATH) ? tmp_base : ".\\",
                  (unsigned long)GetCurrentProcessId());
    std::string work_tmp = work_buf;
    remove_tree_ascii(work_tmp);
    CreateDirectoryA(work_tmp.c_str(), NULL);

    test_manifests_and_schemas(repo_root);
    test_portable_packager(repo_root, work_tmp);
    test_trenchbroom_maps_cook(work_tmp);
    test_live_headless_blender_pipe_sync(repo_root, work_tmp);

    remove_tree_ascii(work_tmp);

    std::printf("dcc_bridges_test: %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
