/* coedit_watcher.c -- Asynchronous OVERLAPPED ReadDirectoryChangesW subtree watcher
 * with scratch-path filtering and 64-entry expected-SHA self-write suppression.
 */
#include "coedit_internal.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int contains_icase(const char *hay, const char *needle)
{
    size_t hlen, nlen, i;
    if (!hay || !needle) return 0;
    hlen = strlen(hay);
    nlen = strlen(needle);
    if (nlen == 0 || nlen > hlen) return 0;
    for (i = 0; i + nlen <= hlen; i++) {
        if (_strnicmp(hay + i, needle, nlen) == 0) return 1;
    }
    return 0;
}

static int is_ignored_scratch_rel_path(const char *norm_rel)
{
    size_t len;
    if (!norm_rel || !norm_rel[0]) return 1;
    len = strlen(norm_rel);

    if (_stricmp(norm_rel, ".git") == 0 || _strnicmp(norm_rel, ".git/", 5) == 0) return 1;
    if (_stricmp(norm_rel, ".build") == 0 || _strnicmp(norm_rel, ".build/", 7) == 0) return 1;
    if (_stricmp(norm_rel, ".builds") == 0 || _strnicmp(norm_rel, ".builds/", 8) == 0) return 1;
    if (_stricmp(norm_rel, ".studio") == 0) return 1;
    if (_stricmp(norm_rel, ".studio/local") == 0 ||
        _strnicmp(norm_rel, ".studio/local/", 14) == 0) return 1;

    /* Ignore atomic sibling temporary files (*.tmp*, *.df_tmp_*, editor backup ~ / .swp). */
    if (contains_icase(norm_rel, ".tmp") || contains_icase(norm_rel, ".df_tmp_")) return 1;
    if (norm_rel[len - 1] == '~') return 1;
    if (len >= 4 && _stricmp(norm_rel + len - 4, ".swp") == 0) return 1;

    return 0;
}

static void clear_ext_dedup_locked(df_coedit_bus_t *bus, const char *norm_rel)
{
    size_t i;
    for (i = 0; i < DF_COEDIT_EXT_DEDUP_CAP; i++) {
        if (bus->ext_dedup[i].active && _stricmp(bus->ext_dedup[i].rel_path, norm_rel) == 0) {
            bus->ext_dedup[i].active = 0;
        }
    }
}

int coedit_watcher_expect_sha(df_coedit_bus_t *bus, const char *rel_path,
                              const char *expected_sha256)
{
    char norm_rel[512];
    uint64_t ttl_qpc;
    coedit_expect_entry_t *e;

    if (!rel_path || !expected_sha256 || !expected_sha256[0]) return 0;
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel))) return 0;
    if (!bus) return 1;

    ttl_qpc = coedit_qpc_now() + 5ULL * coedit_qpc_freq();

    EnterCriticalSection(&bus->lock);
    clear_ext_dedup_locked(bus, norm_rel);
    e = &bus->expect_ring[bus->expect_cursor];
    bus->expect_cursor = (bus->expect_cursor + 1u) % DF_COEDIT_EXPECT_RING_CAP;
    e->active = 1;
    strncpy_s(e->rel_path, sizeof(e->rel_path), norm_rel, _TRUNCATE);
    strncpy_s(e->expected_sha256, sizeof(e->expected_sha256), expected_sha256, _TRUNCATE);
    e->expire_qpc = ttl_qpc;
    LeaveCriticalSection(&bus->lock);
    return 1;
}

int df_coedit_expect_write(df_coedit_bus_t *bus, const char *rel_path,
                           const unsigned char *bytes, size_t len)
{
    char sha[65];
    if (!rel_path || (!bytes && len > 0)) return 0;
    df_core_sha256_hex(bytes, len, sha);
    return coedit_watcher_expect_sha(bus, rel_path, sha);
}

static int watcher_check_and_suppress(df_coedit_bus_t *bus, const char *norm_rel,
                                      const char *observed_sha)
{
    uint64_t now = coedit_qpc_now();
    uint64_t freq = coedit_qpc_freq();
    size_t i;
    int matched_expected = 0;
    int duplicate_ext = 0;

    EnterCriticalSection(&bus->lock);

    for (i = 0; i < DF_COEDIT_EXPECT_RING_CAP; i++) {
        coedit_expect_entry_t *e = &bus->expect_ring[i];
        if (!e->active) continue;
        if (now > e->expire_qpc) {
            e->active = 0;
            continue;
        }
        if (_stricmp(e->rel_path, norm_rel) == 0 &&
            _stricmp(e->expected_sha256, observed_sha) == 0) {
            /* Keep active briefly (250 ms) to absorb multi-action NTFS burst notifications
             * (ADDED + RENAMED_NEW_NAME + MODIFIED) for the exact same write. */
            uint64_t burst_exp = now + (freq / 4ULL);
            if (e->expire_qpc > burst_exp) e->expire_qpc = burst_exp;
            matched_expected = 1;
        }
    }

    if (!matched_expected) {
        /* External modification transitioned file away from expected SHA: invalidate
         * any older expected entries for this path so reverting externally is never masked. */
        for (i = 0; i < DF_COEDIT_EXPECT_RING_CAP; i++) {
            coedit_expect_entry_t *e = &bus->expect_ring[i];
            if (e->active && _stricmp(e->rel_path, norm_rel) == 0) {
                e->active = 0;
            }
        }

        /* Coalesce identical consecutive NTFS records (e.g. truncate + write within 50 ms)
         * that observe the exact same external SHA-256. */
        for (i = 0; i < DF_COEDIT_EXT_DEDUP_CAP; i++) {
            coedit_ext_dedup_t *d = &bus->ext_dedup[i];
            if (d->active && _stricmp(d->rel_path, norm_rel) == 0) {
                if (_stricmp(d->last_sha256, observed_sha) == 0 &&
                    now <= d->seen_qpc + (freq / 4ULL)) {
                    duplicate_ext = 1;
                } else {
                    strncpy_s(d->last_sha256, sizeof(d->last_sha256), observed_sha, _TRUNCATE);
                    d->seen_qpc = now;
                }
                LeaveCriticalSection(&bus->lock);
                return duplicate_ext ? 1 : 0;
            }
        }

        {
            coedit_ext_dedup_t *d = &bus->ext_dedup[bus->ext_dedup_cursor];
            bus->ext_dedup_cursor = (bus->ext_dedup_cursor + 1u) % DF_COEDIT_EXT_DEDUP_CAP;
            d->active = 1;
            strncpy_s(d->rel_path, sizeof(d->rel_path), norm_rel, _TRUNCATE);
            strncpy_s(d->last_sha256, sizeof(d->last_sha256), observed_sha, _TRUNCATE);
            d->seen_qpc = now;
        }
    }

    LeaveCriticalSection(&bus->lock);
    return matched_expected;
}

static int watcher_arm(coedit_watcher_t *w)
{
    BOOL ok;
    memset(&w->ov, 0, sizeof(w->ov));
    w->ov.hEvent = w->hEvent;
    ResetEvent(w->hEvent);

    ok = ReadDirectoryChangesW(
        w->hDir,
        w->raw_buf[w->active_buf],
        (DWORD)sizeof(w->raw_buf[0]),
        TRUE,
        FILE_NOTIFY_CHANGE_FILE_NAME | FILE_NOTIFY_CHANGE_LAST_WRITE | FILE_NOTIFY_CHANGE_SIZE,
        NULL,
        &w->ov,
        NULL);
    if (!ok && GetLastError() != ERROR_IO_PENDING) {
        w->armed = 0;
        return 0;
    }
    w->armed = 1;
    return 1;
}

int coedit_watcher_init(df_coedit_bus_t *bus, df_diag_list_t *diags)
{
    WCHAR w_dir[1024];
    coedit_watcher_t *w = &bus->watcher;

    w->hDir = INVALID_HANDLE_VALUE;
    w->hEvent = NULL;
    w->armed = 0;
    w->active_buf = 0;

    if (MultiByteToWideChar(CP_UTF8, 0, bus->mod_dir, -1, w_dir, 1024) <= 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_WATCH_PATH", bus->mod_dir, 0,
                    "Could not convert mod_dir to UTF-16 for ReadDirectoryChangesW.");
        return 0;
    }

    w->hEvent = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!w->hEvent) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_WATCH_EVENT", bus->mod_dir, 0,
                    "Failed to create ReadDirectoryChangesW OVERLAPPED event.");
        return 0;
    }

    w->hDir = CreateFileW(
        w_dir,
        FILE_LIST_DIRECTORY,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        NULL,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED,
        NULL);
    if (w->hDir == INVALID_HANDLE_VALUE) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_WATCH_OPEN", bus->mod_dir, 0,
                    "Failed to open mod_dir with FILE_LIST_DIRECTORY for watcher.");
        return 0;
    }

    if (!watcher_arm(w)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_WATCH_ARM", bus->mod_dir, 0,
                    "ReadDirectoryChangesW failed to arm directory watcher.");
        return 0;
    }
    return 1;
}

/* Wait up to a few milliseconds if an external writer (e.g. fopen/fwrite) still holds
 * an open write handle before fclose(), then read the settled file bytes cleanly. */
static int read_settled_file_bytes(const char *full_path,
                                   unsigned char **out_bytes, size_t *out_len)
{
    int attempt;
    for (attempt = 0; attempt < 6; attempt++) {
        HANDLE hProbe = CreateFileA(full_path, GENERIC_READ, FILE_SHARE_READ,
                                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (hProbe != INVALID_HANDLE_VALUE) {
            CloseHandle(hProbe);
            return df_core_read_file_bytes(full_path, out_bytes, out_len);
        }
        if (GetLastError() != ERROR_SHARING_VIOLATION) break;
        Sleep(1);
    }
    return df_core_read_file_bytes(full_path, out_bytes, out_len);
}

int coedit_watcher_poll(df_coedit_bus_t *bus, int budget)
{
    coedit_watcher_t *w = &bus->watcher;
    int emitted = 0;

    if (!w->armed || w->hDir == INVALID_HANDLE_VALUE) return 0;

    while (emitted < budget && WaitForSingleObject(w->hEvent, 0) == WAIT_OBJECT_0) {
        DWORD bytes_ret = 0;
        int snap_idx = w->active_buf;
        const unsigned char *base = (const unsigned char *)w->raw_buf[snap_idx];
        BOOL ok = GetOverlappedResult(w->hDir, &w->ov, &bytes_ret, FALSE);

        /* Swap buffer and immediately re-arm ReadDirectoryChangesW so zero events slip past. */
        w->active_buf = 1 - snap_idx;
        if (!watcher_arm(w)) break;

        if (!ok || bytes_ret == 0) continue;

        {
            char batch_paths[64][512];
            size_t batch_count = 0;
            size_t off = 0;
            size_t k;

            while (off + offsetof(FILE_NOTIFY_INFORMATION, FileName) <= (size_t)bytes_ret) {
                const FILE_NOTIFY_INFORMATION *fni = (const FILE_NOTIFY_INFORMATION *)(base + off);
                size_t wchars = (size_t)fni->FileNameLength / sizeof(WCHAR);
                char utf8_rel[1024];
                char norm_rel[512];

                if (off + offsetof(FILE_NOTIFY_INFORMATION, FileName) + fni->FileNameLength <= (size_t)bytes_ret &&
                    wchars > 0) {
                    int n8 = WideCharToMultiByte(CP_UTF8, 0, fni->FileName, (int)wchars,
                                                 utf8_rel, (int)sizeof(utf8_rel) - 1, NULL, NULL);
                    if (n8 > 0) {
                        utf8_rel[n8] = '\0';
                        if (fni->Action != FILE_ACTION_RENAMED_OLD_NAME &&
                            df_core_normalize_rel_path(utf8_rel, norm_rel, sizeof(norm_rel)) &&
                            !is_ignored_scratch_rel_path(norm_rel)) {
                            int seen = 0;
                            size_t j;
                            for (j = 0; j < batch_count; j++) {
                                if (_stricmp(batch_paths[j], norm_rel) == 0) {
                                    seen = 1;
                                    break;
                                }
                            }
                            if (!seen && batch_count < 64) {
                                strncpy_s(batch_paths[batch_count++], sizeof(batch_paths[0]), norm_rel, _TRUNCATE);
                            }
                        }
                    }
                }

                if (fni->NextEntryOffset == 0) break;
                off += (size_t)fni->NextEntryOffset;
            }

            for (k = 0; k < batch_count && emitted < budget; k++) {
                const char *rel = batch_paths[k];
                char full_path[1400];
                if (!df_core_join_mod_path(bus->mod_dir, rel, full_path, sizeof(full_path))) continue;

                /* Skip directory mtime updates when child files are created/deleted. */
                if (df_core_dir_exists(full_path)) continue;

                if (df_core_file_exists(full_path)) {
                    unsigned char *fbytes = NULL;
                    size_t flen = 0;
                    char cur_sha[65];
                    df_strbuf_t sb;
                    char num[64];

                    if (!read_settled_file_bytes(full_path, &fbytes, &flen) || !fbytes) {
                        free(fbytes);
                        continue;
                    }
                    df_core_sha256_hex(fbytes, flen, cur_sha);
                    free(fbytes);

                    if (watcher_check_and_suppress(bus, rel, cur_sha)) {
                        continue;
                    }

                    df_sb_init(&sb);
                    df_sb_append(&sb, "{\"rel_path\":");
                    df_sb_append_json_escaped(&sb, rel, strlen(rel));
                    df_sb_append(&sb, ",\"exists\":true,\"sha256\":\"");
                    df_sb_append(&sb, cur_sha);
                    snprintf(num, sizeof(num), "\",\"bytes\":%zu}", flen);
                    df_sb_append(&sb, num);
                    coedit_bus_emit(bus, "external_file_changed", rel, sb.data ? sb.data : "{}");
                    df_sb_free(&sb);
                    emitted++;
                } else {
                    df_strbuf_t sb;
                    if (watcher_check_and_suppress(bus, rel, DF_COEDIT_TOMBSTONE_SHA)) {
                        continue;
                    }
                    df_sb_init(&sb);
                    df_sb_append(&sb, "{\"rel_path\":");
                    df_sb_append_json_escaped(&sb, rel, strlen(rel));
                    df_sb_append(&sb, ",\"exists\":false}");
                    coedit_bus_emit(bus, "external_file_changed", rel, sb.data ? sb.data : "{}");
                    df_sb_free(&sb);
                    emitted++;
                }
            }
        }
    }

    return emitted;
}

void coedit_watcher_shutdown(df_coedit_bus_t *bus)
{
    coedit_watcher_t *w = &bus->watcher;
    w->armed = 0;
    if (w->hDir && w->hDir != INVALID_HANDLE_VALUE) {
        CancelIoEx(w->hDir, NULL);
        CloseHandle(w->hDir);
        w->hDir = INVALID_HANDLE_VALUE;
    }
    if (w->hEvent) {
        CloseHandle(w->hEvent);
        w->hEvent = NULL;
    }
}
