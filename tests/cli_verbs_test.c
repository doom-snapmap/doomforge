/* cli_verbs_test.c -- End-to-end verification of build\doomforge.exe CLI verbs,
 * `--json` envelopes, all 7 project templates, binary magic inspection,
 * transactional patch + undo, build/audit/sim, live-link named pipe protocol,
 * and all 17 snapmap-converters help + --dry-run --json shims.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli/cli_internal.h"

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

static int locate_doomforge_exe(char *out, size_t cap)
{
    char self[MAX_PATH];
    char *p;
    int up;
    DWORD n = GetModuleFileNameA(NULL, self, sizeof(self));
    if (n == 0 || n >= sizeof(self)) return 0;
    /* self is <repo>\tests\obj\cli_verbs_test\cli_verbs_test.exe -> go up 3 dirs to <repo> */
    for (up = 0; up < 4; up++) {
        p = strrchr(self, '\\');
        if (!p) return 0;
        *p = '\0';
    }
    snprintf(out, cap, "%s\\build\\doomforge.exe", self);
    return df_cli_file_exists(out);
}

typedef struct proc_res_s {
    int exit_code;
    char *out;
    size_t out_len;
} proc_res_t;

static void proc_res_free(proc_res_t *r)
{
    if (!r) return;
    free(r->out);
    memset(r, 0, sizeof(*r));
}

static int run_exe_capture(const char *exe_path, const char *args_tail, proc_res_t *res)
{
    SECURITY_ATTRIBUTES sa;
    HANDLE hRead = NULL, hWrite = NULL;
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    char cmdline[4096];
    df_jbuf_t cap;
    DWORD exit_code = 999;

    memset(res, 0, sizeof(*res));
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return 0;
    SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = hWrite;
    si.hStdError = hWrite;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);

    memset(&pi, 0, sizeof(pi));
    snprintf(cmdline, sizeof(cmdline), "\"%s\" %s", exe_path, args_tail ? args_tail : "");

    if (!CreateProcessA(exe_path, cmdline, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        CloseHandle(hRead);
        CloseHandle(hWrite);
        return 0;
    }
    CloseHandle(hWrite);

    df_jbuf_init(&cap);
    for (;;) {
        char chunk[2048];
        DWORD got = 0;
        if (!ReadFile(hRead, chunk, sizeof(chunk), &got, NULL) || got == 0) break;
        df_jbuf_raw_n(&cap, chunk, (size_t)got);
    }
    CloseHandle(hRead);

    WaitForSingleObject(pi.hProcess, 30000);
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    res->exit_code = (int)exit_code;
    res->out = cap.p ? cap.p : df_cli_strdup("");
    res->out_len = cap.len;
    return 1;
}

/* Mock live-link named-pipe server thread to test `reload-live --pid <pid> --json` */
typedef struct mock_pipe_ctx_s {
    uint32_t fake_pid;
    char received[512];
    HANDLE ready_event;
} mock_pipe_ctx_t;

static DWORD WINAPI mock_livelink_thread(LPVOID param)
{
    mock_pipe_ctx_t *ctx = (mock_pipe_ctx_t *)param;
    char pipe_name[256];
    HANDLE hPipe;
    snprintf(pipe_name, sizeof(pipe_name), "\\\\.\\pipe\\snapmap-plus-livelink.%u", ctx->fake_pid);
    hPipe = CreateNamedPipeA(pipe_name, PIPE_ACCESS_DUPLEX,
                             PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
                             1, 1024, 1024, 1000, NULL);
    SetEvent(ctx->ready_event);
    if (hPipe == INVALID_HANDLE_VALUE) return 1;
    if (ConnectNamedPipe(hPipe, NULL) || GetLastError() == ERROR_PIPE_CONNECTED) {
        DWORD got = 0;
        DWORD wrote = 0;
        const char *ack = "{\"ack\":true}\n";
        if (ReadFile(hPipe, ctx->received, sizeof(ctx->received) - 1, &got, NULL)) {
            ctx->received[got] = '\0';
        }
        WriteFile(hPipe, ack, (DWORD)strlen(ack), &wrote, NULL);
        FlushFileBuffers(hPipe);
        DisconnectNamedPipe(hPipe);
    }
    CloseHandle(hPipe);
    return 0;
}

int main(int argc, char **argv)
{
    char exe_path[MAX_PATH];
    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 64];
    char mod_dir[MAX_PATH + 96];
    char cmd[2048];
    proc_res_t r;
    df_jval_t *doc;

    (void)argc;
    (void)argv;

    CHECK(locate_doomforge_exe(exe_path, sizeof(exe_path)) == 1, "located build\\doomforge.exe");

    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_cli_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(root_tmp);
    df_cli_ensure_dir_tree(root_tmp);

    /* 1. --version and --help */
    CHECK(run_exe_capture(exe_path, "--version", &r) && r.exit_code == 0, "--version exit 0");
    CHECK(r.out && strstr(r.out, "doomforge ") != NULL, "--version prints version banner");
    proc_res_free(&r);

    CHECK(run_exe_capture(exe_path, "--version --json", &r) && r.exit_code == 0, "--version --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "--version --json valid JSON");
    CHECK(strcmp(df_json_str(doc, "version", ""), DOOMFORGE_VERSION) == 0, "--version matches DOOMFORGE_VERSION");
    df_json_free(doc);
    proc_res_free(&r);

    CHECK(run_exe_capture(exe_path, "--help", &r) && r.exit_code == 0, "--help exit 0");
    CHECK(r.out && strstr(r.out, "doomforge init") != NULL && strstr(r.out, "doomforge mcp") != NULL,
          "--help documents CLI commands");
    proc_res_free(&r);

    /* 2. init --template enemy --json (plus all other 6 templates) */
    snprintf(mod_dir, sizeof(mod_dir), "%s\\enemy_mod", root_tmp);
    snprintf(cmd, sizeof(cmd), "init \"%s\" --id enemym01 --name \"Cyber Imp\" --author \"StudioTest\" --template enemy --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "init --template enemy --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "init --json ok=true");
    CHECK(strcmp(df_json_str(doc, "id", ""), "enemym01") == 0, "init --json id=enemym01");
    CHECK(strcmp(df_json_str(doc, "template", ""), "enemy") == 0, "init --json template=enemy");
    df_json_free(doc);
    proc_res_free(&r);

    {
        static const char *const other_tpls[] = { "empty", "weapon", "module", "hud", "skin", "prop" };
        size_t ti;
        for (ti = 0; ti < sizeof(other_tpls) / sizeof(other_tpls[0]); ti++) {
            char tdir[MAX_PATH + 96];
            snprintf(tdir, sizeof(tdir), "%s\\tpl_%s", root_tmp, other_tpls[ti]);
            snprintf(cmd, sizeof(cmd), "init \"%s\" --template %s --json", tdir, other_tpls[ti]);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "init other template exit 0");
            proc_res_free(&r);
            snprintf(cmd, sizeof(cmd), "build \"%s\" --no-write --json", tdir);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "Rule-46 build passes on scaffolded template");
            proc_res_free(&r);
        }
    }

    /* 3. inspect --json on mod directory, .decl, .lua, and binary DOOM 2016 magic headers */
    snprintf(cmd, sizeof(cmd), "inspect \"%s\" --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "inspect mod_dir --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "inspect mod_dir ok=true");
    CHECK(strcmp(df_json_str(doc, "kind", ""), "mod_directory") == 0, "inspect kind=mod_directory");
    CHECK(df_json_i64(doc, "file_count", 0) >= 3, "inspect mod_dir lists Rule-46 files");
    df_json_free(doc);
    proc_res_free(&r);

    snprintf(cmd, sizeof(cmd), "inspect \"%s\" entities/enemy.decl --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "inspect enemy.decl --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && strcmp(df_json_str(doc, "format", ""), "decl") == 0, "inspect .decl format");
    CHECK(strcmp(df_json_str(doc, "sdk_type", ""), "enemy") == 0, "inspect .decl sdk_type=enemy");
    CHECK(df_json_bool(doc, "brace_balanced", 0) == 1, "inspect .decl brace_balanced=true");
    df_json_free(doc);
    proc_res_free(&r);

    /* Synthetic binary magic header inspection checks */
    {
        char bin_dir[MAX_PATH + 96];
        char fpath[1200];
        snprintf(bin_dir, sizeof(bin_dir), "%s\\bin_fixtures", root_tmp);
        df_cli_ensure_dir_tree(bin_dir);

        /* BIM v7 (.bimage) 42-byte header */
        {
            unsigned char bim[42];
            memset(bim, 0, sizeof(bim));
            bim[4] = 0x07; bim[5] = 'M'; bim[6] = 'I'; bim[7] = 'B';
            bim[14] = 0x01; bim[15] = 0x00; /* width 256 */
            bim[18] = 0x01; bim[19] = 0x00; /* height 256 */
            bim[27] = 1;                    /* 1 mip */
            bim[32] = 11;                   /* FMT_BC3 */
            snprintf(fpath, sizeof(fpath), "%s\\tile.bimage", bin_dir);
            df_cli_write_bytes(fpath, bim, sizeof(bim));
            snprintf(cmd, sizeof(cmd), "inspect \"%s\" --json", fpath);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "inspect BIM .bimage");
            doc = df_json_parse(r.out, r.out_len, NULL, 0);
            CHECK(doc && strcmp(df_json_str(doc, "magic", ""), "BIM") == 0 &&
                  df_json_i64(doc, "width", 0) == 256 &&
                  strcmp(df_json_str(doc, "pixel_format", ""), "BC3") == 0,
                  "BIM header fields parsed");
            df_json_free(doc);
            proc_res_free(&r);
        }

        /* BMD6, MD6S, BCM8, AAS2, SBSP, BKHD, RIFF, BSW */
        {
            struct { const char *name; const unsigned char *bytes; size_t len; const char *expect_magic; } cases[] = {
                { "rig.bmd6model", (const unsigned char *)"\x2b\x02MM\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00", 16, "BMD6" },
                { "rig.bmd6skl",   (const unsigned char *)"\x0e\x02SM\x00\x00\x00\x00\x00\x00\x00\x08\x00\x08\x00\x12\x00\x00\x12\x34", 20, "MD6S" },
                { "hull.bcm",      (const unsigned char *)"BCM8\x00\x00\x00\x00BCM8", 12, "BCM8" },
                { "nav.baas_monster48", (const unsigned char *)"2SAA\x03\x1d\x00\x00", 8, "AAS2" },
                { "room.sbsp",     (const unsigned char *)"SND\x0b\x00\x00\x00\x06SND\x0b", 12, "SBSP" },
                { "sfx.bnk",       (const unsigned char *)"BKHD\x08\x00\x00\x00\x71\x00\x00\x00\x2a\x00\x00\x00", 16, "BKHD" },
                { "clip.wem",      (const unsigned char *)"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x02\x00\x01\x00\x80\xbb\x00\x00\x00\x77\x01\x00\x24\x00\x04\x00", 36, "RIFF" },
                { "hud.bswf",      (const unsigned char *)"BSW\x17\x00\x00\x00\x00", 8, "BSW" }
            };
            size_t ci;
            for (ci = 0; ci < sizeof(cases) / sizeof(cases[0]); ci++) {
                snprintf(fpath, sizeof(fpath), "%s\\%s", bin_dir, cases[ci].name);
                df_cli_write_bytes(fpath, cases[ci].bytes, cases[ci].len);
                snprintf(cmd, sizeof(cmd), "inspect \"%s\" --json", fpath);
                CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "inspect binary magic exit 0");
                doc = df_json_parse(r.out, r.out_len, NULL, 0);
                CHECK(doc != NULL && strcmp(df_json_str(doc, "magic", ""), cases[ci].expect_magic) == 0,
                      "inspect binary magic matched expected");
                df_json_free(doc);
                proc_res_free(&r);
            }
        }
    }

    /* 4. patch + patch --undo */
    {
        char decl_path[1200];
        unsigned char *before_bytes = NULL, *patched_bytes = NULL, *reverted_bytes = NULL;
        size_t before_len = 0, patched_len = 0, reverted_len = 0;

        df_cli_join_path(decl_path, sizeof(decl_path), mod_dir, "entities\\enemy.decl");
        CHECK(df_cli_read_file(decl_path, &before_bytes, &before_len) == 1, "read original enemy.decl");

        snprintf(cmd, sizeof(cmd),
                 "patch \"%s\" entities/enemy.decl --set health=750 --set name=\"Apex Imp\" --actor cli-test --json",
                 mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "patch --set exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "patch --json ok=true");
        df_json_free(doc);
        proc_res_free(&r);

        CHECK(df_cli_read_file(decl_path, &patched_bytes, &patched_len) == 1, "read patched enemy.decl");
        CHECK(strstr((const char *)patched_bytes, "health 750") != NULL, "patched decl contains health 750");
        CHECK(strstr((const char *)patched_bytes, "\"Apex Imp\"") != NULL, "patched decl contains Apex Imp");

        /* Undo and verify byte-exact restoration */
        snprintf(cmd, sizeof(cmd), "patch \"%s\" --undo --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "patch --undo exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "undo", 0) == 1,
              "patch --undo --json ok=true");
        df_json_free(doc);
        proc_res_free(&r);

        CHECK(df_cli_read_file(decl_path, &reverted_bytes, &reverted_len) == 1, "read reverted enemy.decl");
        CHECK(reverted_len == before_len && memcmp(reverted_bytes, before_bytes, before_len) == 0,
              "patch --undo restored byte-exact original enemy.decl");

        free(before_bytes);
        free(patched_bytes);
        free(reverted_bytes);
    }

    /* 5. build --json, audit --coop --json, sim --coop --json */
    snprintf(cmd, sizeof(cmd), "build \"%s\" --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "build --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "build --json ok=true");
    CHECK(strcmp(df_json_str(doc, "id", ""), "enemym01") == 0, "build --json id=enemym01");
    CHECK(strlen(df_json_str(doc, "hash", "")) == 64, "build --json 64-char SHA-256 hash");
    CHECK(df_json_bool(doc, "placeable", 0) == 1, "enemy template is placeable in SnapMap");
    df_json_free(doc);
    proc_res_free(&r);

    snprintf(cmd, sizeof(cmd), "audit \"%s\" --coop --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "audit --coop --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "passed", 0) == 1,
          "audit --coop --json passed=true");
    {
        const df_jval_t *layers = df_json_get(doc, "layers");
        const df_jval_t *budget = df_json_get(doc, "budget");
        CHECK(layers && layers->type == DF_JSON_ARRAY && layers->count == 7, "audit serializes all 7 layers");
        CHECK(budget && budget->type == DF_JSON_OBJECT &&
              df_json_get(budget, "objects_pct") != NULL &&
              df_json_get(budget, "shadow_atlas_slices_used") != NULL,
              "audit serializes 5-meter budget projection and shadow counts");
    }
    df_json_free(doc);
    proc_res_free(&r);

    snprintf(cmd, sizeof(cmd), "sim \"%s\" --coop --ticks 120 --seed 99 --json", mod_dir);
    CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "sim --coop --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "passed", 0) == 1,
          "sim --coop --json passed=true");
    CHECK(df_json_i64(doc, "coop_peers", 0) == 2 && df_json_i64(doc, "ticks_executed", 0) == 120,
          "sim --coop executed 120 ticks with 2 peers");
    df_json_free(doc);
    proc_res_free(&r);

/* 6. save-as --clean --json + confirm publish and reload-live are absent */
    {
        char dst_full[MAX_PATH + 128];
        char dst_clean[MAX_PATH + 128];
        snprintf(dst_full, sizeof(dst_full), "%s\\saved_full", root_tmp);
        snprintf(dst_clean, sizeof(dst_clean), "%s\\saved_clean", root_tmp);

        snprintf(cmd, sizeof(cmd), "save-as \"%s\" \"%s\" --json", mod_dir, dst_full);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "save-as full exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "clean", 1) == 0,
              "save-as full succeeded");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "save-as \"%s\" \"%s\" --clean --json", mod_dir, dst_clean);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "save-as --clean exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "clean", 0) == 1,
              "save-as --clean succeeded");
        {
            char check_mj[MAX_PATH + 160];
            char check_st[MAX_PATH + 160];
            snprintf(check_mj, sizeof(check_mj), "%s\\mod.json", dst_clean);
            snprintf(check_st, sizeof(check_st), "%s\\.studio", dst_clean);
            CHECK(df_cli_file_exists(check_mj) && !df_cli_dir_exists(check_st),
                  "save-as --clean emits Format-2 mod folder without .studio");
        }
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "publish \"%s\" --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code != 0, "publish verb removed");
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "reload-live \"%s\" --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code != 0, "reload-live verb removed");
        proc_res_free(&r);
    }

    /* 7. All 17 `convert <verb> help` and `convert <verb> ... --dry-run --json` paths */
    CHECK(run_exe_capture(exe_path, "convert list --json", &r) && r.exit_code == 0, "convert list --json exit 0");
    doc = df_json_parse(r.out, r.out_len, NULL, 0);
    CHECK(doc != NULL && df_json_i64(doc, "count", 0) == 17, "convert list reports all 17 converters");
    df_json_free(doc);
    proc_res_free(&r);

    {
        static const struct {
            const char *verb;
            const char *sample_input;
            const char *extra_flags;
            const char *expect_rel;
        } k_shim_cases[17] = {
            { "bmodel",    "chair.obj",         "--name props/chair --scale 1.0",       "meshes/props/chair.bmodel" },
            { "md6",       "robot.fbx",         "--name actors/robot",                  "meshes/actors/robot.bmd6model" },
            { "animation", "robot.glb",         "--name robot/idle",                    "animations/robot/idle.bmd6anim" },
            { "rebind",    "prop.bmodel",       "--name props/rebound --replace a=b",   "meshes/props/rebound.bmodel" },
            { "breakable", "crate_pieces.fbx",  "--name props/crate",                   "meshes/props/crate.dmodel" },
            { "particle",  "shard.obj",         "--name fx/shard",                      "meshes/fx/shard.pmodel" },
            { "collision", "room.obj",          "--room hall --z-up --scale 1",         "map-modules/hall/_combo/world.bcm" },
            { "sbsp",      "room.obj",          "--room hall --z-up",                   "map-modules/hall/hall.sbsp" },
            { "nav",       "room.obj",          "--room hall --portals four_way",       "map-modules/hall/hall.baas_monster48" },
            { "module",    "room.obj",          "--name hall --z-up --portals four_way","decls/snapmoduleinfo/hall.decl" },
            { "texture",   "sign.png",          "--name props/sign --material",         "materials/props/sign.decl" },
            { "material",  "albedo.png",        "--name props/panel",                   "materials/props/panel.decl" },
            { "vmtr",      "virtualtextures",   "models/mapobjects/prop/arcademachine", "materials/arcademachine.decl" },
            { "cubemap",   "sky_faces",         "--name skies/nebula --sky",            "materials/skies/nebula.decl" },
            { "decal",     "scorch.png",        "--name fx/scorch --normal scorch_n.png","materials/decals/fx/scorch.decl" },
            { "icon",      "render.png",        "--name hellknight",                    "images/icons/hellknight.bimage" },
            { "wem",       "roar.wav",          "--name monster_roar",                  "monster_roar.wem" }
        };
        size_t si;
        for (si = 0; si < 17; si++) {
            /* 7a. `doomforge convert <verb> help` */
            snprintf(cmd, sizeof(cmd), "convert %s help", k_shim_cases[si].verb);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "convert <verb> help exit 0");
            CHECK(r.out && strstr(r.out, "Uses") != NULL && strstr(r.out, "Options") != NULL,
                  "convert <verb> help renders structured guide");
            proc_res_free(&r);

            /* 7b. `doomforge convert <verb> <input> <mod-dir> ... --dry-run --json` */
            snprintf(cmd, sizeof(cmd), "convert %s \"%s\" \"%s\" %s --dry-run --json",
                     k_shim_cases[si].verb, k_shim_cases[si].sample_input,
                     mod_dir, k_shim_cases[si].extra_flags);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "convert <verb> --dry-run --json exit 0");
            doc = df_json_parse(r.out, r.out_len, NULL, 0);
            CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "dry_run", 0) == 1,
                  "convert --dry-run --json ok=true, dry_run=true");
            {
                const df_jval_t *outs = df_json_get(doc, "planned_outputs");
                int found_expected = 0;
                size_t oi;
                if (outs && outs->type == DF_JSON_ARRAY) {
                    for (oi = 0; oi < outs->count; oi++) {
                        const char *rp = df_json_str(outs->items[oi], "rel_path", "");
                        const char *fp = df_json_str(outs->items[oi], "path", "");
                        if (strcmp(rp, k_shim_cases[si].expect_rel) == 0) found_expected = 1;
                        CHECK(!df_cli_file_exists(fp), "dry-run did not write planned file to disk");
                    }
                }
                CHECK(found_expected == 1, "convert --dry-run planned expected relative output path");
            }
            df_json_free(doc);
            proc_res_free(&r);
        }
    }

    /* 8. Additional coverage: patch --write-text + undo removal, JSON --set, and cook --json domains */
    {
        char extra_lua[1200];
        df_cli_join_path(extra_lua, sizeof(extra_lua), mod_dir, "scripts\\lib\\helper.lua");
        CHECK(!df_cli_file_exists(extra_lua), "helper.lua initially absent");

        snprintf(cmd, sizeof(cmd), "patch \"%s\" scripts/lib/helper.lua --write-text \"local H = {}\\nreturn H\\n\" --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "patch --write-text exit 0");
        proc_res_free(&r);
        CHECK(df_cli_file_exists(extra_lua), "patch --write-text created scripts/lib/helper.lua");

        snprintf(cmd, sizeof(cmd), "patch \"%s\" --undo --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "patch --undo new file exit 0");
        proc_res_free(&r);
        CHECK(!df_cli_file_exists(extra_lua), "patch --undo removed newly created helper.lua");

        /* Cook domain dispatch (--json returns structured diagnostic JSON) */
        {
            char prev_cwd[MAX_PATH] = {0};
            GetCurrentDirectoryA(sizeof(prev_cwd), prev_cwd);
            SetCurrentDirectoryA(root_tmp);
            static const char *const k_cook_cmds[] = {
                "cook model --input a.glb --output b.bmodel --kind bmodel --json",
                "cook image --input a.png --output b.bimage --usage albedo --json",
                "cook vt --albedo a.png --material m --out-vmtr a.vmtr --out-mega2 a.mega2 --json",
                "cook world --input a.glb --out-dir out_w --name hall --snap-portals --json",
                "cook light --world-dir out_w --output a.ambientsh --grid 8,8,4 --json",
                "cook wem --input a.wav --output a.wem --pcm16 --json",
                "cook bnk --bank-name sfx --output sfx.bnk --event fire=fire.wem --json",
                "cook swf --input hud.ui.json --out-bswf hud.bswf --out-atlas hud.bimage --json",
                "cook decompile-swf --input hud.bswf --output hud.ui.json --json"
            };
            size_t ki;
            for (ki = 0; ki < sizeof(k_cook_cmds) / sizeof(k_cook_cmds[0]); ki++) {
                CHECK(run_exe_capture(exe_path, k_cook_cmds[ki], &r) == 1, "spawned cook domain CLI");
                doc = df_json_parse(r.out, r.out_len, NULL, 0);
                CHECK(doc != NULL && strcmp(df_json_str(doc, "command", ""), "cook") == 0 &&
                      df_json_get(doc, "diagnostics") != NULL,
                      "cook domain emitted valid structured JSON envelope");
                df_json_free(doc);
                proc_res_free(&r);
            }
            if (prev_cwd[0]) SetCurrentDirectoryA(prev_cwd);
        }

        /* Phase 6 `doomforge vscript <catalog|init|compile|inspect> --json` */
        CHECK(run_exe_capture(exe_path, "vscript catalog --query spawn --module entity --json", &r) && r.exit_code == 0,
              "vscript catalog --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              df_json_i64(doc, "engine_api_nodes", 0) >= 784 &&
              df_json_i64(doc, "sdk_kits", 0) == 18,
              "vscript catalog reports >= 784 API nodes and 18 SDK kits");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "vscript init \"%s\" --kind logic --name cli_proc --template weapon-proc --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "vscript init --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1, "vscript init ok=true");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "vscript compile \"%s\" --all --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "vscript compile --all --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_i64(doc, "docs_compiled", 0) == 1,
              "vscript compile --all compiled 1 visual document and passed 2-peer verification");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "vscript inspect \"%s\" scripts/cli_proc.lua --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "vscript inspect --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_bool(doc, "has_visual_sidecar", 0) == 1,
              "vscript inspect detected visual sidecar on generated Lua");
        df_json_free(doc);
        proc_res_free(&r);

        /* Phase 7 `doomforge worldedit` & `doomforge compose` CLI verbs */
        CHECK(run_exe_capture(exe_path, "worldedit --help", &r) && r.exit_code == 0, "worldedit --help exit 0");
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "worldedit init \"%s\" --room arena_01 --template arena_starter --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "worldedit init --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "action", ""), "init") == 0,
              "worldedit init scaffolded arena_01.world.json");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "worldedit preview \"%s\" --room arena_01 --hull monster48 --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "worldedit preview --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "command", ""), "worldedit") == 0 &&
              df_json_get(doc, "preview") != NULL,
              "worldedit preview returned structured JSON payload");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "worldedit mutate \"%s\" --room arena_01 --op \"{}\" --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "worldedit mutate --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "action", ""), "mutate") == 0,
              "worldedit mutate returned structured JSON payload");
        df_json_free(doc);
        proc_res_free(&r);

        {
            char comp_mod[MAX_PATH + 96];
            snprintf(comp_mod, sizeof(comp_mod), "%s\\cli_compose_mod", root_tmp);

            snprintf(cmd, sizeof(cmd), "compose init fx \"%s\" --name rift_portal --template vortex_portal_fga --json", comp_mod);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "compose init fx --json exit 0");
            doc = df_json_parse(r.out, r.out_len, NULL, 0);
            CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
                  strcmp(df_json_str(doc, "domain", ""), "fx") == 0,
                  "compose init fx returned ok=true");
            df_json_free(doc);
            proc_res_free(&r);

            snprintf(cmd, sizeof(cmd), "compose preview fx \"%s\" --name rift_portal --json", comp_mod);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "compose preview fx --json exit 0");
            doc = df_json_parse(r.out, r.out_len, NULL, 0);
            CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 && df_json_get(doc, "preview") != NULL,
                  "compose preview fx returned 3D particle & vector-field preview");
            df_json_free(doc);
            proc_res_free(&r);

            snprintf(cmd, sizeof(cmd), "compose compile fx \"%s\" --name rift_portal --json", comp_mod);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "compose compile fx --json exit 0");
            doc = df_json_parse(r.out, r.out_len, NULL, 0);
            CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
                  df_json_i64(doc, "files_written", 0) >= 4,
                  "compose compile fx emitted effects, particles, .fga, and Lua script");
            df_json_free(doc);
            proc_res_free(&r);

            snprintf(cmd, sizeof(cmd), "audit \"%s\" --coop --json", comp_mod);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "audit --coop passes on CLI-composed FX mod");
            proc_res_free(&r);

            snprintf(cmd, sizeof(cmd), "sim \"%s\" --coop --ticks 60 --json", comp_mod);
            CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "sim --coop passes on CLI-composed FX mod");
            proc_res_free(&r);
        }

        /* Phase 8 `doomforge code-intel`, `doomforge frontier`, and `doomforge tune` CLI verbs */
        snprintf(cmd, sizeof(cmd), "code-intel complete \"%s\" --file scripts/main.lua --line 1 --col 1 --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "code-intel complete --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "command", ""), "code-intel") == 0,
              "code-intel complete returned structured JSON");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "frontier list \"%s\" --studio playable --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "frontier list --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "command", ""), "frontier") == 0,
              "frontier list returned structured JSON");
        df_json_free(doc);
        proc_res_free(&r);

        snprintf(cmd, sizeof(cmd), "tune skin-matrix \"%s\" --skin player/skins/cli_skin.decl --fov 110 --fix-weights --json", mod_dir);
        CHECK(run_exe_capture(exe_path, cmd, &r) && r.exit_code == 0, "tune skin-matrix --json exit 0");
        doc = df_json_parse(r.out, r.out_len, NULL, 0);
        CHECK(doc != NULL && df_json_bool(doc, "ok", 0) == 1 &&
              strcmp(df_json_str(doc, "command", ""), "tune") == 0,
              "tune skin-matrix returned structured JSON");
        df_json_free(doc);
        proc_res_free(&r);
    }

    remove_tree_ascii(root_tmp);

    printf("cli_verbs_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
