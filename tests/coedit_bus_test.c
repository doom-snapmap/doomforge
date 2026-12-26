/* coedit_bus_test.c -- End-to-end verification of the Human + AI Named-Pipe
 * Co-Editing Bus (\\.\pipe\doomforge-<hash16>), ReadDirectoryChangesW expected-SHA
 * self-write suppression (< 100 ms external file change delivery), multi-level
 * Ctrl+Z / Ctrl+Y undo & redo journals, and Split-Viewport AI Proposal staging.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "sha256.h"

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

static char *read_file_text(const char *path, size_t *out_len)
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
    buf = (char *)malloc((size_t)sz + 1u);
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

static int write_external_file(const char *path, const void *data, size_t len)
{
    FILE *f = NULL;
    size_t w;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    w = len ? fwrite(data, 1, len, f) : 0;
    fflush(f);
    fclose(f);
    return w == len;
}

static double qpc_elapsed_ms(LARGE_INTEGER t0, LARGE_INTEGER t1)
{
    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    return (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

/* -------------------------------------------------------------------------
 * Event capture recorder for df_coedit_event_fn
 * ------------------------------------------------------------------------- */

typedef struct captured_ev_s {
    char kind[64];
    char rel_path[512];
    char payload[1024];
} captured_ev_t;

typedef struct ev_recorder_s {
    CRITICAL_SECTION lock;
    captured_ev_t items[256];
    size_t count;
    size_t external_count;
    size_t file_written_count;
    size_t undo_count;
    size_t redo_count;
    size_t prop_added_count;
    size_t prop_accepted_count;
    size_t prop_rejected_count;
    size_t cook_notified_count;
} ev_recorder_t;

static void ev_rec_init(ev_recorder_t *r)
{
    memset(r, 0, sizeof(*r));
    InitializeCriticalSection(&r->lock);
}

static void ev_rec_reset(ev_recorder_t *r)
{
    EnterCriticalSection(&r->lock);
    r->count = 0;
    r->external_count = 0;
    r->file_written_count = 0;
    r->undo_count = 0;
    r->redo_count = 0;
    r->prop_added_count = 0;
    r->prop_accepted_count = 0;
    r->prop_rejected_count = 0;
    r->cook_notified_count = 0;
    LeaveCriticalSection(&r->lock);
}

static void ev_rec_free(ev_recorder_t *r)
{
    DeleteCriticalSection(&r->lock);
}

static void on_bus_event(void *user_data, const char *event_kind,
                         const char *rel_path, const char *payload_json)
{
    ev_recorder_t *r = (ev_recorder_t *)user_data;
    EnterCriticalSection(&r->lock);
    if (r->count < 256) {
        captured_ev_t *e = &r->items[r->count++];
        strncpy_s(e->kind, sizeof(e->kind), event_kind ? event_kind : "", _TRUNCATE);
        strncpy_s(e->rel_path, sizeof(e->rel_path), rel_path ? rel_path : "", _TRUNCATE);
        strncpy_s(e->payload, sizeof(e->payload), payload_json ? payload_json : "", _TRUNCATE);
    }
    if (strcmp(event_kind, "external_file_changed") == 0) r->external_count++;
    else if (strcmp(event_kind, "file_written") == 0) r->file_written_count++;
    else if (strcmp(event_kind, "undo_applied") == 0) r->undo_count++;
    else if (strcmp(event_kind, "redo_applied") == 0) r->redo_count++;
    else if (strcmp(event_kind, "proposal_added") == 0) r->prop_added_count++;
    else if (strcmp(event_kind, "proposal_accepted") == 0) r->prop_accepted_count++;
    else if (strcmp(event_kind, "proposal_rejected") == 0) r->prop_rejected_count++;
    else if (strcmp(event_kind, "cook_notified") == 0) r->cook_notified_count++;
    LeaveCriticalSection(&r->lock);
}

/* -------------------------------------------------------------------------
 * 1. Canonical pipe name determinism across slash/case/trailing-slash variants
 * ------------------------------------------------------------------------- */

static void test_pipe_name_determinism(void)
{
    char p1[128], p2[128], p3[128], p4[128], p_other[128], small_buf[16];
    const char *canon_expected = "c:\\temp\\mod";
    sh_sha256 sha;
    char hex16[17];
    char expected_pipe[128];
    size_t i;

    sh_sha256_init(&sha);
    sh_sha256_update(&sha, canon_expected, strlen(canon_expected));
    sh_sha256_hex(&sha, hex16, 16);
    snprintf(expected_pipe, sizeof(expected_pipe), "\\\\.\\pipe\\doomforge-%s", hex16);

    CHECK(df_coedit_pipe_name("C:\\Temp\\Mod\\", p1, sizeof(p1)) == 1, "pipe_name C:\\Temp\\Mod\\");
    CHECK(df_coedit_pipe_name("c:/temp/mod", p2, sizeof(p2)) == 1, "pipe_name c:/temp/mod");
    CHECK(df_coedit_pipe_name("C:/TEMP/Sub/../Mod///", p3, sizeof(p3)) == 1, "pipe_name relative .. collapse");
    CHECK(df_coedit_pipe_name("c:\\TEMP\\mod\\", p4, sizeof(p4)) == 1, "pipe_name mixed case trailing backslash");
    CHECK(df_coedit_pipe_name("C:\\Temp\\OtherMod", p_other, sizeof(p_other)) == 1, "pipe_name distinct dir");

    CHECK(strcmp(p1, expected_pipe) == 0, "pipe_name matches exact SHA-256 of canonical c:\\temp\\mod");
    CHECK(strcmp(p1, p2) == 0, "C:\\Temp\\Mod\\ == c:/temp/mod");
    CHECK(strcmp(p1, p3) == 0, "C:\\Temp\\Mod\\ == C:/TEMP/Sub/../Mod///");
    CHECK(strcmp(p1, p4) == 0, "C:\\Temp\\Mod\\ == c:\\TEMP\\mod\\");
    CHECK(strcmp(p1, p_other) != 0, "distinct mod folders produce distinct pipe names");

    CHECK(strlen(p1) == 35 && strncmp(p1, "\\\\.\\pipe\\doomforge-", 19) == 0,
          "pipe format is \\\\.\\pipe\\doomforge-<16-hex>");
    for (i = 19; i < 35; i++) {
        char c = p1[i];
        CHECK((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'), "pipe hash char is lowercase hex");
    }

    CHECK(df_coedit_pipe_name(NULL, p1, sizeof(p1)) == 0, "NULL mod_dir rejected");
    CHECK(df_coedit_pipe_name("", p1, sizeof(p1)) == 0, "empty mod_dir rejected");
    CHECK(df_coedit_pipe_name("C:\\Temp\\Mod", small_buf, sizeof(small_buf)) == 0,
          "undersized output buffer rejected");
}

/* -------------------------------------------------------------------------
 * 2. Live server + concurrent multi-client RPC round-trips + offline 0 return
 * ------------------------------------------------------------------------- */

typedef struct poll_thread_ctx_s {
    df_coedit_bus_t *bus;
    volatile LONG stop_flag;
} poll_thread_ctx_t;

static DWORD WINAPI server_poll_thread_proc(LPVOID param)
{
    poll_thread_ctx_t *ctx = (poll_thread_ctx_t *)param;
    while (InterlockedCompareExchange(&ctx->stop_flag, 0, 0) == 0) {
        int n = df_coedit_server_poll(ctx->bus, 32);
        if (n == 0) Sleep(1);
    }
    return 0;
}

typedef struct client_worker_ctx_s {
    const char *mod_dir;
    int worker_id;
    int ok_count;
} client_worker_ctx_t;

static DWORD WINAPI concurrent_client_worker(LPVOID param)
{
    client_worker_ctx_t *w = (client_worker_ctx_t *)param;
    int iter;
    for (iter = 0; iter < 5; iter++) {
        char req[512];
        char *resp = NULL;
        int sent;
        if ((iter % 2) == 0) {
            snprintf(req, sizeof(req), "{\"cmd\":\"ping\",\"worker\":%d,\"iter\":%d}", w->worker_id, iter);
        } else {
            snprintf(req, sizeof(req),
                     "{\"cmd\":\"patch_write\",\"rel_path\":\"scripts/worker_%d.lua\","
                     "\"content\":\"api = 1\\n-- iter %d\\nreturn {}\\n\",\"actor\":\"worker_%d\"}",
                     w->worker_id, iter, w->worker_id);
        }
        sent = df_coedit_client_send(w->mod_dir, req, &resp, 2000);
        if (sent == 1 && resp && strstr(resp, "\"ok\":true") != NULL) {
            w->ok_count++;
        }
        free(resp);
    }
    return 0;
}

static void test_live_pipe_server_and_multi_client(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200];
    df_diag_list_t diags;
    ev_recorder_t rec;
    df_coedit_bus_t *bus = NULL;
    df_coedit_bus_t *dup_bus = NULL;
    char *resp = NULL;
    LARGE_INTEGER t0, t1;
    poll_thread_ctx_t pctx;
    HANDLE hPoll;
    enum { NUM_WORKERS = 6 };
    HANDLE hWorkers[NUM_WORKERS];
    client_worker_ctx_t wctx[NUM_WORKERS];
    int i;
    char *disk = NULL;

    snprintf(mod_dir, sizeof(mod_dir), "%s\\pipe_mod", root_tmp);
    df_diag_list_init(&diags);
    ev_rec_init(&rec);
    CHECK(df_studio_init_project(mod_dir, "pipe0001", "Pipe Test", "Tester", NULL, &diags) == 1,
          "init pipe_mod");

    /* Offline check BEFORE server start: must return 0 immediately without hanging. */
    QueryPerformanceCounter(&t0);
    CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"ping\"}", &resp, 1500) == 0 && resp == NULL,
          "df_coedit_client_send returns 0 when no IDE server is running");
    QueryPerformanceCounter(&t1);
    CHECK(qpc_elapsed_ms(t0, t1) < 100.0, "offline df_coedit_client_send returned immediately (< 100 ms)");

    /* Start server */
    bus = df_coedit_server_start(mod_dir, on_bus_event, &rec, &diags);
    CHECK(bus != NULL, "df_coedit_server_start succeeded");
    if (!bus) {
        ev_rec_free(&rec);
        df_diag_list_free(&diags);
        return;
    }

    /* Second server on same mod_dir must fail cleanly via FILE_FLAG_FIRST_PIPE_INSTANCE */
    {
        df_diag_list_t dup_diags;
        df_diag_list_init(&dup_diags);
        dup_bus = df_coedit_server_start(mod_dir, on_bus_event, &rec, &dup_diags);
        CHECK(dup_bus == NULL, "second server on same mod_dir rejected cleanly");
        df_diag_list_free(&dup_diags);
    }

    pctx.bus = bus;
    pctx.stop_flag = 0;
    hPoll = CreateThread(NULL, 0, server_poll_thread_proc, &pctx, 0, NULL);
    CHECK(hPoll != NULL, "spawned server poll loop thread");

    /* 6 concurrent client threads (exceeding 4-instance pool to test pool + WaitNamedPipeA seamless handoff) */
    for (i = 0; i < NUM_WORKERS; i++) {
        wctx[i].mod_dir = mod_dir;
        wctx[i].worker_id = i;
        wctx[i].ok_count = 0;
        hWorkers[i] = CreateThread(NULL, 0, concurrent_client_worker, &wctx[i], 0, NULL);
    }
    WaitForMultipleObjects(NUM_WORKERS, hWorkers, TRUE, 10000);
    for (i = 0; i < NUM_WORKERS; i++) {
        if (hWorkers[i]) CloseHandle(hWorkers[i]);
        CHECK(wctx[i].ok_count == 5, "concurrent client worker completed 5/5 RPC round-trips without ERROR_PIPE_BUSY");
    }

    /* Exercise structured commands over the pipe: patch_write, cst_patch, propose_change,
     * list_proposals, resolve_proposal, undo, redo, notify_cook */
    CHECK(df_coedit_client_send(
              mod_dir,
              "{\"cmd\":\"patch_write\",\"rel_path\":\"entities/axe.decl\","
              "\"content\":\"// Weapon comment\\n{\\n\\tdamage = 35;\\n\\trange = 120;\\n}\\n\","
              "\"actor\":\"mcp\"}",
              &resp, 1500) == 1 && resp && strstr(resp, "\"ok\":true") != NULL,
          "IPC patch_write created entities/axe.decl");
    free(resp);
    resp = NULL;

    CHECK(df_coedit_client_send(
              mod_dir,
              "{\"cmd\":\"cst_patch\",\"rel_path\":\"entities/axe.decl\","
              "\"key\":\"damage\",\"value\":50,\"actor\":\"claude\"}",
              &resp, 1500) == 1 && resp && strstr(resp, "\"ok\":true") != NULL,
          "IPC cst_patch updated damage to 50");
    free(resp);
    resp = NULL;

    snprintf(decl_full, sizeof(decl_full), "%s\\entities\\axe.decl", mod_dir);
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strstr(disk, "// Weapon comment") != NULL && strstr(disk, "50") != NULL,
          "IPC cst_patch preserved leading comment and updated damage = 50");
    free(disk);

    /* IPC undo -> damage back to 35, IPC redo -> damage back to 50 */
    CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"undo\"}", &resp, 1500) == 1 &&
          resp && strstr(resp, "\"entities/axe.decl\"") != NULL,
          "IPC undo reverted entities/axe.decl");
    free(resp);
    resp = NULL;
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strstr(disk, "35") != NULL, "disk shows damage = 35 after IPC undo");
    free(disk);

    CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"redo\"}", &resp, 1500) == 1 &&
          resp && strstr(resp, "\"entities/axe.decl\"") != NULL,
          "IPC redo restored entities/axe.decl");
    free(resp);
    resp = NULL;
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strstr(disk, "50") != NULL, "disk shows damage = 50 after IPC redo");
    free(disk);

    /* IPC propose_change + list_proposals + notify_cook */
    CHECK(df_coedit_client_send(
              mod_dir,
              "{\"cmd\":\"propose_change\",\"rel_path\":\"entities/axe.decl\","
              "\"content\":\"// Weapon comment\\n{\\n\\tdamage = 75;\\n\\trange = 120;\\n}\\n\","
              "\"author_agent\":\"blender-bridge\",\"rationale\":\"Heavy swing tuning\"}",
              &resp, 1500) == 1 && resp && strstr(resp, "\"proposal_id\":\"p_") != NULL,
          "IPC propose_change staged proposal without mutating live file");
    free(resp);
    resp = NULL;

    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strstr(disk, "50") != NULL, "live file untouched while IPC proposal pending");
    free(disk);

    CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"list_proposals\"}", &resp, 1500) == 1 &&
          resp && strstr(resp, "Heavy swing tuning") != NULL,
          "IPC list_proposals returned staged proposal");
    free(resp);
    resp = NULL;

    CHECK(df_coedit_client_send(
              mod_dir,
              "{\"cmd\":\"notify_cook\",\"domain\":\"model\",\"rel_path\":\"meshes/axe.bmd6model\"}",
              &resp, 1500) == 1 && resp && strstr(resp, "\"ok\":true") != NULL,
          "IPC notify_cook succeeded");
    free(resp);
    resp = NULL;

    /* Large >100 KB multi-chunk message over 64 KB message-mode named pipe (ERROR_MORE_DATA both ways) */
    {
        size_t big_lines = 3200;
        size_t k, pos = 0;
        char *big_req = (char *)malloc(220000);
        CHECK(big_req != NULL, "allocated >100 KB multi-chunk IPC buffer");
        if (big_req) {
            pos += (size_t)snprintf(big_req + pos, 220000 - pos,
                                    "{\"cmd\":\"propose_change\",\"rel_path\":\"scripts/large_ai.lua\","
                                    "\"author_agent\":\"bulk-agent\",\"rationale\":\"Large multi-chunk script\","
                                    "\"content\":\"api = 1\\n");
            for (k = 0; k < big_lines; k++) {
                pos += (size_t)snprintf(big_req + pos, 220000 - pos,
                                        "local row_%zu = %zu -- padding comment line\\n", k, k * 3u);
            }
            pos += (size_t)snprintf(big_req + pos, 220000 - pos, "return {}\\n\"}");
            CHECK(pos > 120000, "constructed >120 KB JSON request exceeding 64 KB pipe buffer");
            CHECK(df_coedit_client_send(mod_dir, big_req, &resp, 3000) == 1 &&
                  resp && strstr(resp, "\"ok\":true") != NULL,
                  "multi-chunk >120 KB IPC propose_change succeeded");
            free(resp);
            resp = NULL;

            CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"list_proposals\"}", &resp, 3000) == 1 &&
                  resp && strlen(resp) > 200000 && strstr(resp, "Large multi-chunk script") != NULL,
                  "multi-chunk >200 KB IPC list_proposals response received intact");
            free(resp);
            resp = NULL;
            free(big_req);
        }
    }

    InterlockedExchange(&pctx.stop_flag, 1);
    WaitForSingleObject(hPoll, 5000);
    CloseHandle(hPoll);

    CHECK(rec.cook_notified_count == 1, "on_event received cook_notified");
    CHECK(rec.prop_added_count == 2, "on_event received both proposal_added events");
    CHECK(rec.undo_count == 1 && rec.redo_count == 1, "on_event received undo_applied and redo_applied");
    CHECK(rec.external_count == 0, "zero false external_file_changed events during all IPC writes");

    df_coedit_server_stop(bus);

    /* Offline check AFTER server stop: must return 0 immediately without hanging. */
    QueryPerformanceCounter(&t0);
    CHECK(df_coedit_client_send(mod_dir, "{\"cmd\":\"ping\"}", &resp, 1500) == 0 && resp == NULL,
          "df_coedit_client_send returns 0 cleanly after server stopped");
    QueryPerformanceCounter(&t1);
    CHECK(qpc_elapsed_ms(t0, t1) < 100.0, "post-stop df_coedit_client_send returned in < 100 ms");

    ev_rec_free(&rec);
    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * 3. ReadDirectoryChangesW zero self-echo & < 100 ms external_file_changed
 * ------------------------------------------------------------------------- */

static void test_watcher_suppression_and_external_latency(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200];
    char scratch_git[1200], scratch_build[1200], scratch_local[1200], scratch_tmp[1200];
    df_diag_list_t diags;
    ev_recorder_t rec;
    df_coedit_bus_t *bus;
    const char *v1 = "{\n\thealth = 120;\n}\n";
    const char *v2 = "{\n\thealth = 180;\n}\n";
    const char *v_expect = "{\n\thealth = 200;\n}\n";
    const char *v_ext = "{\n\thealth = 450; // edited in VS Code\n}\n";
    LARGE_INTEGER t0, t1, now;
    double elapsed_ms = 9999.0;
    int i;

    snprintf(mod_dir, sizeof(mod_dir), "%s\\watch_mod", root_tmp);
    df_diag_list_init(&diags);
    ev_rec_init(&rec);
    CHECK(df_studio_init_project(mod_dir, "wtch0001", "Watch Test", "Tester", NULL, &diags) == 1,
          "init watch_mod");

    bus = df_coedit_server_start(mod_dir, on_bus_event, &rec, &diags);
    CHECK(bus != NULL, "started watcher bus");
    if (!bus) {
        ev_rec_free(&rec);
        df_diag_list_free(&diags);
        return;
    }

    /* 3a. Transactional self-writes + df_coedit_expect_write + scratch paths */
    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/demon.decl",
                                        (const unsigned char *)v1, strlen(v1), "ui", &diags) == 1,
          "transactional write v1");
    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/demon.decl",
                                        (const unsigned char *)v2, strlen(v2), "ui", &diags) == 1,
          "transactional write v2");

    snprintf(decl_full, sizeof(decl_full), "%s\\entities\\demon.decl", mod_dir);
    CHECK(df_coedit_expect_write(bus, "entities/demon.decl",
                                 (const unsigned char *)v_expect, strlen(v_expect)) == 1,
          "df_coedit_expect_write registered v_expect");
    CHECK(write_external_file(decl_full, v_expect, strlen(v_expect)) == 1,
          "wrote expected bytes directly");

    /* Write ignored internal scratch files (.git\*, .build\*, .studio\local\*, *.tmp*) */
    snprintf(scratch_git, sizeof(scratch_git), "%s\\.git", mod_dir);
    CreateDirectoryA(scratch_git, NULL);
    snprintf(scratch_git, sizeof(scratch_git), "%s\\.git\\HEAD", mod_dir);
    write_external_file(scratch_git, "ref: refs/heads/main\n", 21);

    snprintf(scratch_build, sizeof(scratch_build), "%s\\.build", mod_dir);
    CreateDirectoryA(scratch_build, NULL);
    snprintf(scratch_build, sizeof(scratch_build), "%s\\.build\\manifest.json", mod_dir);
    write_external_file(scratch_build, "{}\n", 3);

    snprintf(scratch_local, sizeof(scratch_local), "%s\\.studio\\local\\workspace.json", mod_dir);
    write_external_file(scratch_local, "{\"tab\":1}\n", 10);

    snprintf(scratch_tmp, sizeof(scratch_tmp), "%s\\entities\\demon.decl.tmp99", mod_dir);
    write_external_file(scratch_tmp, "scratch", 7);
    DeleteFileA(scratch_tmp);

    for (i = 0; i < 15; i++) {
        df_coedit_server_poll(bus, 32);
        Sleep(4);
    }

    CHECK(rec.file_written_count == 2, "recorded exact 2 file_written events");
    CHECK(rec.external_count == 0,
          "ZERO self-echo or scratch external_file_changed events on transactional/expected writes");

    /* 3b. External fopen/fwrite modification must deliver external_file_changed in < 100 ms */
    CHECK(write_external_file(decl_full, v_ext, strlen(v_ext)) == 1,
          "external fopen/fwrite modified entities/demon.decl");
    QueryPerformanceCounter(&t0);

    for (;;) {
        df_coedit_server_poll(bus, 32);
        QueryPerformanceCounter(&now);
        if (rec.external_count > 0) {
            t1 = now;
            elapsed_ms = qpc_elapsed_ms(t0, t1);
            break;
        }
        if (qpc_elapsed_ms(t0, now) > 500.0) break;
        Sleep(1);
    }

    CHECK(rec.external_count == 1, "external modification delivered 1 external_file_changed event");
    CHECK(elapsed_ms < 100.0, "external_file_changed delivered in < 100 ms");
    if (rec.count > 0) {
        const captured_ev_t *last_ev = &rec.items[rec.count - 1];
        CHECK(strcmp(last_ev->kind, "external_file_changed") == 0 &&
              strcmp(last_ev->rel_path, "entities/demon.decl") == 0,
              "external_file_changed named exact normalized rel_path entities/demon.decl");
    }

    /* 3c. Reverting externally back to v_expect after external drift must NOT be masked by stale expect ring */
    CHECK(write_external_file(decl_full, v_expect, strlen(v_expect)) == 1,
          "external fopen/fwrite reverted entities/demon.decl back to v_expect");
    QueryPerformanceCounter(&t0);
    for (;;) {
        df_coedit_server_poll(bus, 32);
        QueryPerformanceCounter(&now);
        if (rec.external_count >= 2) {
            elapsed_ms = qpc_elapsed_ms(t0, now);
            break;
        }
        if (qpc_elapsed_ms(t0, now) > 500.0) break;
        Sleep(1);
    }
    CHECK(rec.external_count == 2 && elapsed_ms < 100.0,
          "external revert to previously expected SHA delivered external_file_changed in < 100 ms");

    df_coedit_server_stop(bus);
    ev_rec_free(&rec);
    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * 4. Multi-level Ctrl+Z (undo) -> Ctrl+Y (redo) -> undo + redo stack clear
 * ------------------------------------------------------------------------- */

static void test_multilevel_undo_redo(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200];
    char path_buf[512];
    df_diag_list_t diags;
    ev_recorder_t rec;
    df_coedit_bus_t *bus;
    const char *s1 = "{\n\tclip_size = 10;\n}\n";
    const char *s2 = "{\n\tclip_size = 20;\n}\n";
    const char *s3 = "{\n\tclip_size = 30;\n}\n";
    const char *s_new = "{\n\tclip_size = 99;\n}\n";
    char *disk = NULL;
    int i;

    snprintf(mod_dir, sizeof(mod_dir), "%s\\undoredo_mod", root_tmp);
    snprintf(decl_full, sizeof(decl_full), "%s\\entities\\rifle.decl", mod_dir);
    df_diag_list_init(&diags);
    ev_rec_init(&rec);
    CHECK(df_studio_init_project(mod_dir, "unrd0001", "Undo Redo Test", "Tester", NULL, &diags) == 1,
          "init undoredo_mod");

    bus = df_coedit_server_start(mod_dir, on_bus_event, &rec, &diags);
    CHECK(bus != NULL, "started bus for undo/redo test");

    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/rifle.decl",
                                        (const unsigned char *)s1, strlen(s1), "human", &diags) == 1, "write s1");
    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/rifle.decl",
                                        (const unsigned char *)s2, strlen(s2), "agent", &diags) == 1, "write s2");
    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/rifle.decl",
                                        (const unsigned char *)s3, strlen(s3), "human", &diags) == 1, "write s3");

    /* Undo 3 -> 2 -> 1 -> deleted */
    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1 &&
          strcmp(path_buf, "entities/rifle.decl") == 0, "undo #1 (s3 -> s2)");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s2) == 0, "disk == s2 after undo #1");
    free(disk);

    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "undo #2 (s2 -> s1)");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s1) == 0, "disk == s1 after undo #2");
    free(disk);

    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "undo #3 (s1 -> deleted)");
    CHECK(GetFileAttributesA(decl_full) == INVALID_FILE_ATTRIBUTES, "rifle.decl deleted after undo #3");
    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 0, "undo #4 on empty stack returns 0");

    /* Redo deleted -> s1 -> s2 -> s3 */
    CHECK(df_coedit_redo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1 &&
          strcmp(path_buf, "entities/rifle.decl") == 0, "redo #1 (deleted -> s1)");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s1) == 0, "disk == s1 after redo #1");
    free(disk);

    CHECK(df_coedit_redo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "redo #2 (s1 -> s2)");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s2) == 0, "disk == s2 after redo #2");
    free(disk);

    CHECK(df_coedit_redo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "redo #3 (s2 -> s3)");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s3) == 0, "disk == s3 after redo #3");
    free(disk);

    CHECK(df_coedit_redo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 0, "redo #4 on empty stack returns 0");

    /* Undo twice (s3 -> s2 -> s1), then write new forward edit s_new -> must clear remaining redo stack! */
    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "undo (s3 -> s2)");
    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1, "undo (s2 -> s1)");

    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/rifle.decl",
                                        (const unsigned char *)s_new, strlen(s_new), "human", &diags) == 1,
          "new forward write s_new");
    CHECK(df_coedit_redo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 0,
          "redo stack cleared on new forward write");

    CHECK(df_coedit_undo(bus, mod_dir, path_buf, sizeof(path_buf), &diags) == 1,
          "undo after branch write reverts s_new -> s1");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, s1) == 0, "disk == s1 after undoing branch write");
    free(disk);

    for (i = 0; i < 10; i++) {
        df_coedit_server_poll(bus, 32);
        Sleep(3);
    }
    CHECK(rec.external_count == 0, "zero self-echo events across full multi-level undo/redo lifecycle");
    CHECK(rec.undo_count == 6 && rec.redo_count == 3, "exact undo_applied (6) and redo_applied (3) counts");

    df_coedit_server_stop(bus);
    ev_rec_free(&rec);
    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * 5. Split-Viewport Before/After AI Proposal Review lifecycle + single Ctrl+Z
 * ------------------------------------------------------------------------- */

static void test_ai_proposal_lifecycle(const char *root_tmp)
{
    char mod_dir[1024];
    char decl_full[1200];
    char id_reject[64] = "";
    char id_accept[64] = "";
    char undo_path[512] = "";
    char *list_json = NULL;
    char *disk = NULL;
    df_diag_list_t diags;
    ev_recorder_t rec;
    df_coedit_bus_t *bus;
    int i;

    const char *orig_decl =
        "{\n"
        "\ttype enemy\n"
        "\thealth = 100;\n"
        "\tspeed = 1.0;\n"
        "}\n";
    const char *bad_proposal =
        "{\n"
        "\ttype enemy\n"
        "\thealth = 99999;\n"
        "\tspeed = 10.0;\n"
        "}\n";
    const char *good_proposal =
        "{\n"
        "\ttype enemy\n"
        "\thealth = 220;\n"
        "\tspeed = 1.15;\n"
        "}\n";

    snprintf(mod_dir, sizeof(mod_dir), "%s\\proposal_mod", root_tmp);
    snprintf(decl_full, sizeof(decl_full), "%s\\entities\\prowler.decl", mod_dir);
    df_diag_list_init(&diags);
    ev_rec_init(&rec);
    CHECK(df_studio_init_project(mod_dir, "prop0001", "Proposal Test", "Tester", NULL, &diags) == 1,
          "init proposal_mod");

    bus = df_coedit_server_start(mod_dir, on_bus_event, &rec, &diags);
    CHECK(bus != NULL, "started bus for AI proposal lifecycle");

    CHECK(df_coedit_write_transactional(bus, mod_dir, "entities/prowler.decl",
                                        (const unsigned char *)orig_decl, strlen(orig_decl),
                                        "human", &diags) == 1,
          "wrote initial entities/prowler.decl");
    ev_rec_reset(&rec);

    /* Step A: Stage first proposal -> live file untouched -> list -> reject (accept=0) */
    CHECK(df_coedit_propose_change(mod_dir, "entities/prowler.decl",
                                   (const unsigned char *)bad_proposal, strlen(bad_proposal),
                                   "agent-alpha", "Experimental overpowered stats",
                                   id_reject, sizeof(id_reject), &diags) == 1 && id_reject[0] != '\0',
          "staged first AI proposal");
    df_coedit_server_poll(bus, 16);
    CHECK(rec.prop_added_count == 1, "server received proposal_added event");

    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, orig_decl) == 0,
          "live entities/prowler.decl completely untouched while proposal #1 staged");
    free(disk);

    CHECK(df_coedit_list_proposals_json(mod_dir, &list_json, &diags) == 1 && list_json != NULL,
          "df_coedit_list_proposals_json succeeded");
    if (list_json) {
        CHECK(strstr(list_json, id_reject) != NULL &&
              strstr(list_json, "agent-alpha") != NULL &&
              strstr(list_json, "\"before_existed\": true") != NULL &&
              strstr(list_json, "-\\thealth = 100;") != NULL &&
              strstr(list_json, "+\\thealth = 99999;") != NULL,
              "proposal JSON carries metadata, hashes, Base64 snapshots, and unified diff preview");
        free(list_json);
        list_json = NULL;
    }

    CHECK(df_coedit_resolve_proposal(bus, mod_dir, id_reject, 0, &diags) == 1,
          "rejected proposal #1 (accept=0)");
    CHECK(rec.prop_rejected_count == 1, "emitted proposal_rejected event");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, orig_decl) == 0,
          "live file remains untouched after proposal rejection");
    free(disk);

    CHECK(df_coedit_list_proposals_json(mod_dir, &list_json, &diags) == 1 &&
          list_json != NULL && strcmp(list_json, "[]") == 0,
          "pending proposals queue empty after reject");
    free(list_json);
    list_json = NULL;

    /* Step B: Stage second proposal -> accept (accept=1) -> verify live bytes -> Ctrl+Z undo restores original! */
    CHECK(df_coedit_propose_change(mod_dir, "entities/prowler.decl",
                                   (const unsigned char *)good_proposal, strlen(good_proposal),
                                   "agent-beta", "Balanced prowler health and speed",
                                   id_accept, sizeof(id_accept), &diags) == 1 && id_accept[0] != '\0',
          "staged second AI proposal");
    df_coedit_server_poll(bus, 16);
    CHECK(rec.prop_added_count == 2, "server received second proposal_added event");

    CHECK(df_coedit_resolve_proposal(bus, mod_dir, id_accept, 1, &diags) == 1,
          "accepted proposal #2 (accept=1)");
    CHECK(rec.prop_accepted_count == 1, "emitted proposal_accepted event");

    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, good_proposal) == 0,
          "accepted proposal atomically applied proposed bytes to entities/prowler.decl");
    free(disk);

    CHECK(df_coedit_list_proposals_json(mod_dir, &list_json, &diags) == 1 &&
          list_json != NULL && strcmp(list_json, "[]") == 0,
          "pending proposals queue empty after accept");
    free(list_json);
    list_json = NULL;

    /* Single Ctrl+Z undo reverts the accepted AI proposal cleanly back to orig_decl! */
    CHECK(df_coedit_undo(bus, mod_dir, undo_path, sizeof(undo_path), &diags) == 1 &&
          strcmp(undo_path, "entities/prowler.decl") == 0,
          "single df_coedit_undo reverted accepted AI proposal");
    disk = read_file_text(decl_full, NULL);
    CHECK(disk != NULL && strcmp(disk, orig_decl) == 0,
          "entities/prowler.decl restored byte-for-byte to original pre-proposal content");
    free(disk);

    for (i = 0; i < 10; i++) {
        df_coedit_server_poll(bus, 32);
        Sleep(3);
    }
    CHECK(rec.external_count == 0, "zero watcher self-echo events across full AI proposal lifecycle");

    df_coedit_server_stop(bus);
    ev_rec_free(&rec);
    df_diag_list_free(&diags);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 64];

    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_coedit_bus_test_%lu",
             tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(root_tmp);
    CreateDirectoryA(root_tmp, NULL);

    test_pipe_name_determinism();
    test_live_pipe_server_and_multi_client(root_tmp);
    test_watcher_suppression_and_external_latency(root_tmp);
    test_multilevel_undo_redo(root_tmp);
    test_ai_proposal_lifecycle(root_tmp);

    remove_tree_ascii(root_tmp);

    printf("coedit_bus_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
