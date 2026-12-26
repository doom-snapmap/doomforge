/* coedit_pipe.c -- 4-instance OVERLAPPED duplex message-mode named-pipe server pool
 * and non-hanging timeout-bounded client RPC transport.
 */
#include "coedit_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void slot_free_buffers(coedit_pipe_slot_t *slot)
{
    df_sb_free(&slot->rx_msg);
    free(slot->tx_buf);
    slot->tx_buf = NULL;
    slot->tx_len = 0;
    slot->tx_sent = 0;
}

static void slot_prepare_ov(coedit_pipe_slot_t *slot)
{
    memset(&slot->ov, 0, sizeof(slot->ov));
    slot->ov.hEvent = slot->hEvent;
    ResetEvent(slot->hEvent);
}

static int slot_begin_read(coedit_pipe_slot_t *slot);

static int slot_arm_connect(coedit_pipe_slot_t *slot, int disconnect_first)
{
    BOOL ok;
    DWORD err;

    slot_free_buffers(slot);
    if (disconnect_first) {
        CancelIoEx(slot->hPipe, NULL);
        DisconnectNamedPipe(slot->hPipe);
    }

    slot_prepare_ov(slot);
    ok = ConnectNamedPipe(slot->hPipe, &slot->ov);
    if (ok) {
        return slot_begin_read(slot);
    }
    err = GetLastError();
    if (err == ERROR_IO_PENDING) {
        slot->state = COEDIT_PIPE_CONNECTING;
        return 1;
    }
    if (err == ERROR_PIPE_CONNECTED) {
        return slot_begin_read(slot);
    }

    /* Unexpected state: force clean disconnect and re-arm once. */
    DisconnectNamedPipe(slot->hPipe);
    slot_prepare_ov(slot);
    ok = ConnectNamedPipe(slot->hPipe, &slot->ov);
    if (ok || GetLastError() == ERROR_PIPE_CONNECTED) {
        return slot_begin_read(slot);
    }
    if (GetLastError() == ERROR_IO_PENDING) {
        slot->state = COEDIT_PIPE_CONNECTING;
        return 1;
    }
    slot->state = COEDIT_PIPE_CONNECTING;
    return 0;
}

static int slot_begin_read(coedit_pipe_slot_t *slot)
{
    BOOL ok;
    DWORD err;

    slot_prepare_ov(slot);
    ok = ReadFile(slot->hPipe, slot->rx_chunk, (DWORD)sizeof(slot->rx_chunk), NULL, &slot->ov);
    if (ok) {
        /* Complete chunk arrived synchronously; coedit_pipe_server_poll will read `got`
         * via GetOverlappedResult and dispatch without double-appending. */
        slot->state = COEDIT_PIPE_READING;
        SetEvent(slot->hEvent);
        return 1;
    }

    err = GetLastError();
    if (err == ERROR_IO_PENDING) {
        slot->state = COEDIT_PIPE_READING;
        return 1;
    }
    if (err == ERROR_MORE_DATA) {
        slot->state = COEDIT_PIPE_READING;
        SetEvent(slot->hEvent);
        return 1;
    }

    /* Client closed handle or pipe broke. */
    return slot_arm_connect(slot, 1);
}

static int slot_begin_write(coedit_pipe_slot_t *slot, char *resp_json)
{
    DWORD chunk;
    BOOL ok;
    DWORD err;

    df_sb_free(&slot->rx_msg);
    free(slot->tx_buf);
    slot->tx_buf = resp_json;
    slot->tx_len = resp_json ? strlen(resp_json) : 0;
    slot->tx_sent = 0;

    chunk = (slot->tx_len > 0x40000000u) ? 0x40000000u : (DWORD)slot->tx_len;
    slot_prepare_ov(slot);
    ok = WriteFile(slot->hPipe, slot->tx_buf ? slot->tx_buf : "", chunk, NULL, &slot->ov);
    if (ok) {
        DWORD put = 0;
        if (!GetOverlappedResult(slot->hPipe, &slot->ov, &put, FALSE)) {
            return slot_arm_connect(slot, 1);
        }
        free(slot->tx_buf);
        slot->tx_buf = NULL;
        slot->tx_len = 0;
        /* Keep pipe connected in READING state until client reads response and closes or sends next msg. */
        return slot_begin_read(slot);
    }

    err = GetLastError();
    if (err == ERROR_IO_PENDING) {
        slot->state = COEDIT_PIPE_WRITING;
        return 1;
    }
    return slot_arm_connect(slot, 1);
}

int coedit_pipe_server_init(df_coedit_bus_t *bus, df_diag_list_t *diags)
{
    int i;
    for (i = 0; i < DF_COEDIT_PIPE_INSTANCES; i++) {
        coedit_pipe_slot_t *slot = &bus->pipes[i];
        DWORD open_mode = PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED;
        if (i == 0) open_mode |= FILE_FLAG_FIRST_PIPE_INSTANCE;

        slot->hPipe = INVALID_HANDLE_VALUE;
        slot->hEvent = CreateEventA(NULL, TRUE, FALSE, NULL);
        if (!slot->hEvent) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_EVENT_FAILED", bus->pipe_path, 0,
                        "Failed to create Win32 OVERLAPPED event for named-pipe instance.");
            return 0;
        }

        slot->hPipe = CreateNamedPipeA(
            bus->pipe_path,
            open_mode,
            PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT,
            PIPE_UNLIMITED_INSTANCES,
            DF_COEDIT_PIPE_BUF_BYTES,
            DF_COEDIT_PIPE_BUF_BYTES,
            50,
            NULL);
        if (slot->hPipe == INVALID_HANDLE_VALUE) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_PIPE_CREATE_FAILED", bus->pipe_path, 0,
                        "Failed to create named-pipe server instance (another server may already own this mod_dir).");
            return 0;
        }

        df_sb_init(&slot->rx_msg);
        slot_arm_connect(slot, 0);
    }
    return 1;
}

int coedit_pipe_server_poll(df_coedit_bus_t *bus, int budget)
{
    int processed = 0;
    int i;

    for (i = 0; i < DF_COEDIT_PIPE_INSTANCES && processed < budget; i++) {
        coedit_pipe_slot_t *slot = &bus->pipes[i];
        int step;

        if (slot->state == COEDIT_PIPE_CLOSED || slot->hPipe == INVALID_HANDLE_VALUE) continue;

        for (step = 0; step < 256 && processed < budget; step++) {
            if (WaitForSingleObject(slot->hEvent, 0) != WAIT_OBJECT_0) break;

            if (slot->state == COEDIT_PIPE_CONNECTING) {
                DWORD dummy = 0;
                BOOL ok = GetOverlappedResult(slot->hPipe, &slot->ov, &dummy, FALSE);
                if (!ok && GetLastError() != ERROR_PIPE_CONNECTED) {
                    slot_arm_connect(slot, 1);
                    break;
                }
                slot_begin_read(slot);
                continue;
            }

            if (slot->state == COEDIT_PIPE_READING) {
                DWORD got = 0;
                BOOL ok = GetOverlappedResult(slot->hPipe, &slot->ov, &got, FALSE);
                DWORD err = ok ? ERROR_SUCCESS : GetLastError();

                if (!ok && err == ERROR_MORE_DATA) {
                    if (got > 0 && !df_sb_append_n(&slot->rx_msg, (const char *)slot->rx_chunk, (size_t)got)) {
                        slot_arm_connect(slot, 1);
                        break;
                    }
                    /* Issue next chunk read immediately */
                    slot_prepare_ov(slot);
                    if (!ReadFile(slot->hPipe, slot->rx_chunk, (DWORD)sizeof(slot->rx_chunk), NULL, &slot->ov)) {
                        DWORD rerr = GetLastError();
                        if (rerr == ERROR_IO_PENDING) break;
                        if (rerr != ERROR_MORE_DATA) {
                            slot_arm_connect(slot, 1);
                            break;
                        }
                        SetEvent(slot->hEvent);
                    } else {
                        SetEvent(slot->hEvent);
                    }
                    continue;
                }

                if (!ok) {
                    slot_arm_connect(slot, 1);
                    break;
                }

                if (got > 0 && !df_sb_append_n(&slot->rx_msg, (const char *)slot->rx_chunk, (size_t)got)) {
                    slot_arm_connect(slot, 1);
                    break;
                }

                {
                    size_t req_len = 0;
                    char *req_str = df_sb_detach(&slot->rx_msg, &req_len);
                    char *resp_str = coedit_bus_handle_request(bus, req_str ? req_str : "", req_len);
                    free(req_str);
                    processed++;
                    slot_begin_write(slot, resp_str);
                }
                continue;
            }

            if (slot->state == COEDIT_PIPE_WRITING) {
                DWORD put = 0;
                if (!GetOverlappedResult(slot->hPipe, &slot->ov, &put, FALSE)) {
                    slot_arm_connect(slot, 1);
                    break;
                }
                free(slot->tx_buf);
                slot->tx_buf = NULL;
                slot->tx_len = 0;
                slot_begin_read(slot);
                continue;
            }
            break;
        }
    }

    return processed;
}

void coedit_pipe_server_shutdown(df_coedit_bus_t *bus)
{
    int i;
    for (i = 0; i < DF_COEDIT_PIPE_INSTANCES; i++) {
        coedit_pipe_slot_t *slot = &bus->pipes[i];
        if (slot->hPipe && slot->hPipe != INVALID_HANDLE_VALUE) {
            CancelIoEx(slot->hPipe, NULL);
            DisconnectNamedPipe(slot->hPipe);
            CloseHandle(slot->hPipe);
            slot->hPipe = INVALID_HANDLE_VALUE;
        }
        if (slot->hEvent) {
            CloseHandle(slot->hEvent);
            slot->hEvent = NULL;
        }
        slot_free_buffers(slot);
        slot->state = COEDIT_PIPE_CLOSED;
    }
}

int df_coedit_client_send(const char *mod_dir, const char *request_json,
                          char **out_response_json, uint32_t timeout_ms)
{
    char pipe_path[128];
    uint64_t start_ms, deadline_ms, io_deadline_ms;
    HANDLE hPipe = INVALID_HANDLE_VALUE;
    HANDLE hEvent = NULL;
    OVERLAPPED ov;
    DWORD mode = PIPE_READMODE_MESSAGE;
    size_t req_len;
    DWORD xfer = 0;
    df_strbuf_t resp_sb;

    if (out_response_json) *out_response_json = NULL;
    if (!mod_dir || !request_json) return 0;
    if (!df_coedit_pipe_name(mod_dir, pipe_path, sizeof(pipe_path))) return 0;

    start_ms = GetTickCount64();
    deadline_ms = start_ms + (uint64_t)timeout_ms;

    for (;;) {
        DWORD err;
        uint64_t now_ms;
        DWORD slice_ms;

        hPipe = CreateFileA(pipe_path,
                            GENERIC_READ | GENERIC_WRITE,
                            0,
                            NULL,
                            OPEN_EXISTING,
                            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED,
                            NULL);
        if (hPipe != INVALID_HANDLE_VALUE) break;

        err = GetLastError();
        if (err != ERROR_PIPE_BUSY) {
            /* ERROR_FILE_NOT_FOUND / ERROR_PATH_NOT_FOUND when no server is running: return 0 immediately. */
            return 0;
        }

        now_ms = GetTickCount64();
        if (now_ms >= deadline_ms) return 0;
        slice_ms = (DWORD)(deadline_ms - now_ms);
        if (slice_ms > 25u) slice_ms = 25u;
        if (!WaitNamedPipeA(pipe_path, slice_ms)) {
            DWORD werr = GetLastError();
            if (werr == ERROR_FILE_NOT_FOUND || werr == ERROR_PATH_NOT_FOUND) {
                return 0;
            }
            if (GetTickCount64() >= deadline_ms) return 0;
            Sleep(1);
        }
    }

    if (!SetNamedPipeHandleState(hPipe, &mode, NULL, NULL)) {
        CloseHandle(hPipe);
        return 0;
    }

    hEvent = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!hEvent) {
        CloseHandle(hPipe);
        return 0;
    }

    io_deadline_ms = GetTickCount64() + (uint64_t)(timeout_ms > 250u ? timeout_ms : 250u);
    req_len = strlen(request_json);

    /* 1. Overlapped WriteFile of request JSON message */
    memset(&ov, 0, sizeof(ov));
    ov.hEvent = hEvent;
    if (!WriteFile(hPipe, request_json, (DWORD)req_len, NULL, &ov)) {
        uint64_t now_ms;
        DWORD wait_ms;
        if (GetLastError() != ERROR_IO_PENDING) {
            CloseHandle(hEvent);
            CloseHandle(hPipe);
            return 0;
        }
        now_ms = GetTickCount64();
        wait_ms = (now_ms < io_deadline_ms) ? (DWORD)(io_deadline_ms - now_ms) : 0u;
        if (WaitForSingleObject(hEvent, wait_ms) != WAIT_OBJECT_0) {
            CancelIoEx(hPipe, &ov);
            GetOverlappedResult(hPipe, &ov, &xfer, TRUE);
            CloseHandle(hEvent);
            CloseHandle(hPipe);
            return 0;
        }
    }
    if (!GetOverlappedResult(hPipe, &ov, &xfer, FALSE) || (size_t)xfer != req_len) {
        CloseHandle(hEvent);
        CloseHandle(hPipe);
        return 0;
    }

    /* 2. Overlapped ReadFile loop for message-framed JSON response */
    df_sb_init(&resp_sb);
    for (;;) {
        char chunk[16384];
        DWORD got = 0;
        BOOL rok;
        DWORD rerr;

        memset(&ov, 0, sizeof(ov));
        ov.hEvent = hEvent;
        ResetEvent(hEvent);

        rok = ReadFile(hPipe, chunk, (DWORD)sizeof(chunk), NULL, &ov);
        rerr = rok ? ERROR_SUCCESS : GetLastError();

        if (!rok && rerr == ERROR_IO_PENDING) {
            uint64_t now_ms = GetTickCount64();
            DWORD wait_ms = (now_ms < io_deadline_ms) ? (DWORD)(io_deadline_ms - now_ms) : 0u;
            if (WaitForSingleObject(hEvent, wait_ms) != WAIT_OBJECT_0) {
                CancelIoEx(hPipe, &ov);
                GetOverlappedResult(hPipe, &ov, &got, TRUE);
                df_sb_free(&resp_sb);
                CloseHandle(hEvent);
                CloseHandle(hPipe);
                return 0;
            }
            rok = GetOverlappedResult(hPipe, &ov, &got, FALSE);
            rerr = rok ? ERROR_SUCCESS : GetLastError();
        } else if (rok || rerr == ERROR_MORE_DATA) {
            rok = GetOverlappedResult(hPipe, &ov, &got, FALSE);
            rerr = rok ? ERROR_SUCCESS : GetLastError();
        }

        if (rok) {
            if (got > 0 && !df_sb_append_n(&resp_sb, chunk, (size_t)got)) {
                df_sb_free(&resp_sb);
                CloseHandle(hEvent);
                CloseHandle(hPipe);
                return 0;
            }
            break;
        }
        if (rerr == ERROR_MORE_DATA) {
            if (got > 0 && !df_sb_append_n(&resp_sb, chunk, (size_t)got)) {
                df_sb_free(&resp_sb);
                CloseHandle(hEvent);
                CloseHandle(hPipe);
                return 0;
            }
            continue;
        }

        df_sb_free(&resp_sb);
        CloseHandle(hEvent);
        CloseHandle(hPipe);
        return 0;
    }

    CloseHandle(hEvent);
    CloseHandle(hPipe);

    if (out_response_json) {
        *out_response_json = df_sb_detach(&resp_sb, NULL);
        return *out_response_json != NULL;
    }
    df_sb_free(&resp_sb);
    return 1;
}
