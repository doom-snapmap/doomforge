/* coedit_proposals.c -- Split-Viewport Before/After AI Proposal staging queue
 * (.studio/local/proposals/<proposal_id>.json) with human-readable unified diff
 * generation and single-step Ctrl+Z undoable resolution.
 */
#include "coedit_internal.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static volatile LONG g_proposal_seq = 0;

static int is_valid_proposal_id(const char *id)
{
    size_t i;
    if (!id || !id[0]) return 0;
    for (i = 0; id[i]; i++) {
        unsigned char c = (unsigned char)id[i];
        if (!(isalnum(c) || c == '_' || c == '-')) return 0;
    }
    return i < 128;
}

static int looks_text_payload(const char *norm_rel,
                              const unsigned char *a, size_t a_len,
                              const unsigned char *b, size_t b_len)
{
    size_t i;
    const char *dot = strrchr(norm_rel, '.');
    for (i = 0; i < a_len; i++) {
        if (a[i] == 0) return 0;
    }
    for (i = 0; i < b_len; i++) {
        if (b[i] == 0) return 0;
    }
    if (dot) {
        if (_stricmp(dot, ".decl") == 0 || _stricmp(dot, ".lua") == 0 ||
            _stricmp(dot, ".json") == 0 || _stricmp(dot, ".txt") == 0 ||
            _stricmp(dot, ".md") == 0 || _stricmp(dot, ".cfg") == 0 ||
            _stricmp(dot, ".fgd") == 0 || _stricmp(dot, ".map") == 0 ||
            _stricmp(dot, ".rp") == 0 || _stricmp(dot, ".hlsl") == 0) {
            return 1;
        }
    }
    return 1;
}

typedef struct diff_line_s {
    const char *ptr;
    size_t len;
} diff_line_t;

static diff_line_t *split_lines(const unsigned char *buf, size_t len, size_t *out_count)
{
    size_t cap = 32, cnt = 0, i = 0;
    diff_line_t *lines;
    *out_count = 0;
    if (!buf || len == 0) return NULL;
    lines = (diff_line_t *)malloc(cap * sizeof(diff_line_t));
    if (!lines) return NULL;

    while (i < len) {
        size_t start = i;
        size_t end;
        while (i < len && buf[i] != '\n') i++;
        end = i;
        if (end > start && buf[end - 1] == '\r') end--;
        if (cnt == cap) {
            size_t nc = cap * 2;
            diff_line_t *nl = (diff_line_t *)realloc(lines, nc * sizeof(diff_line_t));
            if (!nl) { free(lines); return NULL; }
            lines = nl;
            cap = nc;
        }
        lines[cnt].ptr = (const char *)(buf + start);
        lines[cnt].len = end - start;
        cnt++;
        if (i < len && buf[i] == '\n') i++;
    }
    *out_count = cnt;
    return lines;
}

static int line_eq(diff_line_t a, diff_line_t b)
{
    return a.len == b.len && (a.len == 0 || memcmp(a.ptr, b.ptr, a.len) == 0);
}

static char *build_unified_diff(const char *norm_rel, int before_existed,
                                const unsigned char *before_bytes, size_t before_len,
                                const unsigned char *prop_bytes, size_t prop_len)
{
    df_strbuf_t sb;
    diff_line_t *al = NULL, *bl = NULL;
    size_t na = 0, nb = 0;
    size_t pfx = 0, sfx = 0;
    char hdr[256];

    df_sb_init(&sb);
    if (!looks_text_payload(norm_rel, before_bytes, before_len, prop_bytes, prop_len)) {
        snprintf(hdr, sizeof(hdr), "Binary files a/%s (%zu bytes) and b/%s (%zu bytes) differ\n",
                 norm_rel, before_len, norm_rel, prop_len);
        df_sb_append(&sb, hdr);
        return df_sb_detach(&sb, NULL);
    }

    al = split_lines(before_existed ? before_bytes : NULL, before_existed ? before_len : 0, &na);
    bl = split_lines(prop_bytes, prop_len, &nb);

    while (pfx < na && pfx < nb && line_eq(al[pfx], bl[pfx])) pfx++;
    while (sfx < (na - pfx) && sfx < (nb - pfx) &&
           line_eq(al[na - 1 - sfx], bl[nb - 1 - sfx])) {
        sfx++;
    }

    if (before_existed) {
        df_sb_append(&sb, "--- a/");
        df_sb_append(&sb, norm_rel);
        df_sb_append_char(&sb, '\n');
    } else {
        df_sb_append(&sb, "--- /dev/null\n");
    }
    df_sb_append(&sb, "+++ b/");
    df_sb_append(&sb, norm_rel);
    df_sb_append_char(&sb, '\n');

    if (pfx == na && pfx == nb) {
        free(al);
        free(bl);
        return df_sb_detach(&sb, NULL);
    }

    {
        size_t ma = na - pfx - sfx;
        size_t mb = nb - pfx - sfx;
        size_t ctx_before = (pfx > 3) ? 3 : pfx;
        size_t ctx_after = (sfx > 3) ? 3 : sfx;
        size_t hunk_a_start = pfx - ctx_before;
        size_t hunk_b_start = pfx - ctx_before;
        size_t hunk_a_len = ctx_before + ma + ctx_after;
        size_t hunk_b_len = ctx_before + mb + ctx_after;
        size_t i;

        snprintf(hdr, sizeof(hdr), "@@ -%zu,%zu +%zu,%zu @@\n",
                 hunk_a_len ? (hunk_a_start + 1) : 0, hunk_a_len,
                 hunk_b_len ? (hunk_b_start + 1) : 0, hunk_b_len);
        df_sb_append(&sb, hdr);

        for (i = 0; i < ctx_before; i++) {
            diff_line_t L = al[hunk_a_start + i];
            df_sb_append_char(&sb, ' ');
            df_sb_append_n(&sb, L.ptr, L.len);
            df_sb_append_char(&sb, '\n');
        }

        if (ma > 0 && mb > 0 && (ma + 1u) * (mb + 1u) <= 65536u) {
            /* Exact LCS unified diff over the changed interior block */
            size_t cols = mb + 1u;
            uint16_t *dp = (uint16_t *)calloc((ma + 1u) * cols, sizeof(uint16_t));
            if (dp) {
                size_t ia, ib;
                for (ia = ma; ia > 0; ia--) {
                    for (ib = mb; ib > 0; ib--) {
                        if (line_eq(al[pfx + ia - 1], bl[pfx + ib - 1])) {
                            dp[(ia - 1) * cols + (ib - 1)] = (uint16_t)(dp[ia * cols + ib] + 1u);
                        } else {
                            uint16_t d1 = dp[ia * cols + (ib - 1)];
                            uint16_t d2 = dp[(ia - 1) * cols + ib];
                            dp[(ia - 1) * cols + (ib - 1)] = (d1 >= d2) ? d1 : d2;
                        }
                    }
                }
                ia = 0;
                ib = 0;
                while (ia < ma || ib < mb) {
                    if (ia < ma && ib < mb && line_eq(al[pfx + ia], bl[pfx + ib])) {
                        df_sb_append_char(&sb, ' ');
                        df_sb_append_n(&sb, al[pfx + ia].ptr, al[pfx + ia].len);
                        df_sb_append_char(&sb, '\n');
                        ia++;
                        ib++;
                    } else if (ia < ma && (ib == mb || dp[(ia + 1) * cols + ib] >= dp[ia * cols + (ib + 1)])) {
                        df_sb_append_char(&sb, '-');
                        df_sb_append_n(&sb, al[pfx + ia].ptr, al[pfx + ia].len);
                        df_sb_append_char(&sb, '\n');
                        ia++;
                    } else {
                        df_sb_append_char(&sb, '+');
                        df_sb_append_n(&sb, bl[pfx + ib].ptr, bl[pfx + ib].len);
                        df_sb_append_char(&sb, '\n');
                        ib++;
                    }
                }
                free(dp);
            } else {
                for (i = 0; i < ma; i++) {
                    df_sb_append_char(&sb, '-');
                    df_sb_append_n(&sb, al[pfx + i].ptr, al[pfx + i].len);
                    df_sb_append_char(&sb, '\n');
                }
                for (i = 0; i < mb; i++) {
                    df_sb_append_char(&sb, '+');
                    df_sb_append_n(&sb, bl[pfx + i].ptr, bl[pfx + i].len);
                    df_sb_append_char(&sb, '\n');
                }
            }
        } else {
            for (i = 0; i < ma; i++) {
                df_sb_append_char(&sb, '-');
                df_sb_append_n(&sb, al[pfx + i].ptr, al[pfx + i].len);
                df_sb_append_char(&sb, '\n');
            }
            for (i = 0; i < mb; i++) {
                df_sb_append_char(&sb, '+');
                df_sb_append_n(&sb, bl[pfx + i].ptr, bl[pfx + i].len);
                df_sb_append_char(&sb, '\n');
            }
        }

        for (i = 0; i < ctx_after; i++) {
            diff_line_t L = al[na - sfx + i];
            df_sb_append_char(&sb, ' ');
            df_sb_append_n(&sb, L.ptr, L.len);
            df_sb_append_char(&sb, '\n');
        }
    }

    free(al);
    free(bl);
    return df_sb_detach(&sb, NULL);
}

int coedit_propose_change_ex(df_coedit_bus_t *server_bus, int notify_pipe,
                             const char *mod_dir, const char *rel_path,
                             const unsigned char *proposed_bytes, size_t proposed_len,
                             const char *author_agent, const char *rationale,
                             char *out_proposal_id, size_t id_cap, df_diag_list_t *diags)
{
    char norm_rel[512];
    char target_full[1400];
    char prop_dir[1400];
    char prop_file[1500];
    char prop_id[64];
    uint64_t now_ms;
    LONG seq;
    unsigned char *before_bytes = NULL;
    size_t before_len = 0;
    int before_existed = 0;
    char before_sha[65] = "";
    char proposed_sha[65] = "";
    char *before_b64 = NULL;
    char *proposed_b64 = NULL;
    char *diff_text = NULL;
    const char *author = (author_agent && author_agent[0]) ? author_agent : "agent";
    const char *why = rationale ? rationale : "";
    df_strbuf_t sb;
    char num[128];
    char *json_bytes = NULL;
    size_t json_len = 0;

    if (out_proposal_id && id_cap > 0) out_proposal_id[0] = '\0';

    if (!mod_dir || !mod_dir[0] || !rel_path || (!proposed_bytes && proposed_len > 0)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_INVALID_ARGS", rel_path, 0,
                    "Invalid arguments passed to df_coedit_propose_change.");
        return 0;
    }
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel)) ||
        !df_core_join_mod_path(mod_dir, norm_rel, target_full, sizeof(target_full))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_BAD_PATH", rel_path, 0,
                    "Invalid or escaping mod-relative path for proposal.");
        return 0;
    }
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;

    snprintf(prop_dir, sizeof(prop_dir), "%s\\%s", mod_dir, DF_STUDIO_PROPOSALS_DIR);
    if (!df_core_ensure_dir_recursive(prop_dir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_DIR_FAILED", prop_dir, 0,
                    "Could not create .studio/local/proposals directory.");
        return 0;
    }

    if (df_core_file_exists(target_full)) {
        before_existed = 1;
        if (!df_core_read_file_bytes(target_full, &before_bytes, &before_len)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_READ_FAILED", target_full, 0,
                        "Could not read existing file for before/after proposal snapshot.");
            return 0;
        }
        df_core_sha256_hex(before_bytes, before_len, before_sha);
    }

    df_core_sha256_hex(proposed_bytes, proposed_len, proposed_sha);
    before_b64 = coedit_b64_encode(before_bytes, before_existed ? before_len : 0u);
    proposed_b64 = coedit_b64_encode(proposed_bytes, proposed_len);
    diff_text = build_unified_diff(norm_rel, before_existed, before_bytes, before_len,
                                   proposed_bytes, proposed_len);
    free(before_bytes);

    if (!before_b64 || !proposed_b64 || !diff_text) {
        free(before_b64);
        free(proposed_b64);
        free(diff_text);
        return 0;
    }

    now_ms = coedit_utc_ms();
    seq = InterlockedIncrement(&g_proposal_seq);
    snprintf(prop_id, sizeof(prop_id), "p_%013llu_%04x%04x",
             (unsigned long long)now_ms,
             (unsigned)(GetCurrentProcessId() & 0xFFFFu),
             (unsigned)(seq & 0xFFFF));

    df_sb_init(&sb);
    df_sb_append(&sb, "{\n  \"proposal_id\": ");
    df_sb_append_json_escaped(&sb, prop_id, strlen(prop_id));
    df_sb_append(&sb, ",\n  \"rel_path\": ");
    df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
    df_sb_append(&sb, ",\n  \"author_agent\": ");
    df_sb_append_json_escaped(&sb, author, strlen(author));
    df_sb_append(&sb, ",\n  \"rationale\": ");
    df_sb_append_json_escaped(&sb, why, strlen(why));
    snprintf(num, sizeof(num), ",\n  \"created_unix_ms\": %llu,\n  \"before_existed\": %s",
             (unsigned long long)now_ms, before_existed ? "true" : "false");
    df_sb_append(&sb, num);
    df_sb_append(&sb, ",\n  \"before_sha256\": ");
    df_sb_append_json_escaped(&sb, before_sha, strlen(before_sha));
    df_sb_append(&sb, ",\n  \"before_b64\": ");
    df_sb_append_json_escaped(&sb, before_b64, strlen(before_b64));
    df_sb_append(&sb, ",\n  \"proposed_sha256\": ");
    df_sb_append_json_escaped(&sb, proposed_sha, strlen(proposed_sha));
    df_sb_append(&sb, ",\n  \"proposed_b64\": ");
    df_sb_append_json_escaped(&sb, proposed_b64, strlen(proposed_b64));
    df_sb_append(&sb, ",\n  \"unified_diff\": ");
    df_sb_append_json_escaped(&sb, diff_text, strlen(diff_text));
    df_sb_append(&sb, "\n}\n");

    free(before_b64);
    free(proposed_b64);
    free(diff_text);

    json_bytes = df_sb_detach(&sb, &json_len);
    if (!json_bytes) return 0;

    snprintf(prop_file, sizeof(prop_file), "%s\\%s.json", prop_dir, prop_id);
    if (!df_core_atomic_write_bytes(prop_file, json_bytes, json_len)) {
        free(json_bytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_WRITE_FAILED", prop_file, 0,
                    "Failed to atomically write staged proposal JSON.");
        return 0;
    }
    free(json_bytes);

    if (out_proposal_id && id_cap > 0) {
        strncpy_s(out_proposal_id, id_cap, prop_id, _TRUNCATE);
    }

    /* Emit or forward "proposal_added" notification to running IDE server. */
    {
        df_strbuf_t ev;
        df_sb_init(&ev);
        df_sb_append(&ev, "{\"proposal_id\":");
        df_sb_append_json_escaped(&ev, prop_id, strlen(prop_id));
        df_sb_append(&ev, ",\"rel_path\":");
        df_sb_append_json_escaped(&ev, norm_rel, strlen(norm_rel));
        df_sb_append(&ev, ",\"author_agent\":");
        df_sb_append_json_escaped(&ev, author, strlen(author));
        df_sb_append(&ev, ",\"rationale\":");
        df_sb_append_json_escaped(&ev, why, strlen(why));
        df_sb_append_char(&ev, '}');

        if (server_bus) {
            coedit_bus_emit(server_bus, "proposal_added", norm_rel, ev.data ? ev.data : "{}");
        } else if (notify_pipe) {
            if (!coedit_bus_queue_if_same_thread(mod_dir, "proposal_added", norm_rel,
                                                 ev.data ? ev.data : "{}")) {
                df_strbuf_t rpc;
                df_sb_init(&rpc);
                df_sb_append(&rpc, "{\"cmd\":\"notify_proposal\",\"proposal_id\":");
                df_sb_append_json_escaped(&rpc, prop_id, strlen(prop_id));
                df_sb_append(&rpc, ",\"rel_path\":");
                df_sb_append_json_escaped(&rpc, norm_rel, strlen(norm_rel));
                df_sb_append(&rpc, ",\"author_agent\":");
                df_sb_append_json_escaped(&rpc, author, strlen(author));
                df_sb_append(&rpc, ",\"rationale\":");
                df_sb_append_json_escaped(&rpc, why, strlen(why));
                df_sb_append_char(&rpc, '}');
                if (rpc.data) {
                    (void)df_coedit_client_send(mod_dir, rpc.data, NULL, 150);
                }
                df_sb_free(&rpc);
            }
        }
        df_sb_free(&ev);
    }

    return 1;
}

int df_coedit_propose_change(const char *mod_dir, const char *rel_path,
                             const unsigned char *proposed_bytes, size_t proposed_len,
                             const char *author_agent, const char *rationale,
                             char *out_proposal_id, size_t id_cap, df_diag_list_t *diags)
{
    return coedit_propose_change_ex(NULL, 1, mod_dir, rel_path, proposed_bytes, proposed_len,
                                    author_agent, rationale, out_proposal_id, id_cap, diags);
}

static int cmp_cstr_ptr(const void *a, const void *b)
{
    const char *sa = *(const char *const *)a;
    const char *sb = *(const char *const *)b;
    return strcmp(sa, sb);
}

int df_coedit_list_proposals_json(const char *mod_dir, char **out_json, df_diag_list_t *diags)
{
    char prop_dir[1400];
    char pattern[1450];
    WIN32_FIND_DATAA fd;
    HANDLE hFind;
    char **names = NULL;
    size_t count = 0, cap = 0, i;
    df_strbuf_t sb;
    size_t emitted = 0;

    if (!out_json) return 0;
    *out_json = NULL;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_INVALID_DIR", "", 0,
                    "df_coedit_list_proposals_json requires a valid mod_dir.");
        return 0;
    }

    snprintf(prop_dir, sizeof(prop_dir), "%s\\%s", mod_dir, DF_STUDIO_PROPOSALS_DIR);
    if (!df_core_dir_exists(prop_dir)) {
        *out_json = df_core_strdup("[]");
        return *out_json != NULL;
    }

    snprintf(pattern, sizeof(pattern), "%s\\*.json", prop_dir);
    hFind = FindFirstFileA(pattern, &fd);
    if (hFind != INVALID_HANDLE_VALUE) {
        do {
            size_t fn_len;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
            fn_len = strlen(fd.cFileName);
            if (fn_len <= 5 || _stricmp(fd.cFileName + fn_len - 5, ".json") != 0) continue;
            if (strstr(fd.cFileName, ".df_tmp_") != NULL || strstr(fd.cFileName, ".tmp") != NULL) continue;

            if (count == cap) {
                size_t nc = cap ? cap * 2 : 16;
                char **nn = (char **)realloc(names, nc * sizeof(char *));
                if (!nn) break;
                names = nn;
                cap = nc;
            }
            names[count] = df_core_strdup(fd.cFileName);
            if (names[count]) count++;
        } while (FindNextFileA(hFind, &fd));
        FindClose(hFind);
    }

    if (count > 1) {
        qsort(names, count, sizeof(char *), cmp_cstr_ptr);
    }

    df_sb_init(&sb);
    df_sb_append_char(&sb, '[');
    for (i = 0; i < count; i++) {
        char fpath[1550];
        unsigned char *fbytes = NULL;
        size_t flen = 0;
        snprintf(fpath, sizeof(fpath), "%s\\%s", prop_dir, names[i]);
        if (df_core_read_file_bytes(fpath, &fbytes, &flen) && fbytes && flen > 0) {
            coedit_jval_t *check = coedit_json_parse((const char *)fbytes, flen);
            if (check && check->type == COEDIT_JOBJ) {
                size_t trim = flen;
                while (trim > 0 && (unsigned char)fbytes[trim - 1] <= 0x20) trim--;
                if (emitted > 0) df_sb_append_char(&sb, ',');
                df_sb_append_n(&sb, (const char *)fbytes, trim);
                emitted++;
            }
            coedit_json_free(check);
        }
        free(fbytes);
        free(names[i]);
    }
    free(names);

    df_sb_append_char(&sb, ']');
    *out_json = df_sb_detach(&sb, NULL);
    return *out_json != NULL;
}

int df_coedit_resolve_proposal(df_coedit_bus_t *bus, const char *mod_dir,
                               const char *proposal_id, int accept, df_diag_list_t *diags)
{
    char prop_file[1500];
    unsigned char *pbytes = NULL;
    size_t plen = 0;
    coedit_jval_t *doc = NULL;
    char norm_rel[512];
    char author[64];
    const char *prop_b64;
    const char *prop_sha;

    if (!mod_dir || !mod_dir[0] || !is_valid_proposal_id(proposal_id)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_INVALID_ID", proposal_id, 0,
                    "Invalid mod_dir or unsafe proposal_id.");
        return 0;
    }

    snprintf(prop_file, sizeof(prop_file), "%s\\%s\\%s.json",
             mod_dir, DF_STUDIO_PROPOSALS_DIR, proposal_id);
    if (!df_core_file_exists(prop_file)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_NOT_FOUND", proposal_id, 0,
                    "Pending proposal file does not exist.");
        return 0;
    }
    if (!df_core_read_file_bytes(prop_file, &pbytes, &plen) || !pbytes) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_READ_FAILED", prop_file, 0,
                    "Could not read pending proposal JSON.");
        return 0;
    }

    doc = coedit_json_parse((const char *)pbytes, plen);
    free(pbytes);
    if (!doc || doc->type != COEDIT_JOBJ ||
        !df_core_normalize_rel_path(coedit_json_str(doc, "rel_path", ""), norm_rel, sizeof(norm_rel))) {
        coedit_json_free(doc);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_CORRUPT", prop_file, 0,
                    "Malformed pending proposal JSON.");
        return 0;
    }

    strncpy_s(author, sizeof(author), coedit_json_str(doc, "author_agent", "agent"), _TRUNCATE);
    prop_b64 = coedit_json_str(doc, "proposed_b64", "");
    prop_sha = coedit_json_str(doc, "proposed_sha256", "");

    if (accept != 0) {
        unsigned char *dec_bytes = NULL;
        size_t dec_len = 0;
        char check_sha[65];

        if (!coedit_b64_decode(prop_b64, strlen(prop_b64), &dec_bytes, &dec_len)) {
            coedit_json_free(doc);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_DECODE_FAILED", prop_file, 0,
                        "Could not decode proposed_b64 payload.");
            return 0;
        }
        df_core_sha256_hex(dec_bytes, dec_len, check_sha);
        if (prop_sha[0] && _stricmp(check_sha, prop_sha) != 0) {
            free(dec_bytes);
            coedit_json_free(doc);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_SHA_MISMATCH", prop_file, 0,
                        "Decoded proposal bytes do not match recorded proposed_sha256.");
            return 0;
        }
        coedit_json_free(doc);

        if (!df_coedit_write_transactional(bus, mod_dir, norm_rel, dec_bytes, dec_len,
                                           author[0] ? author : "agent", diags)) {
            free(dec_bytes);
            return 0;
        }
        free(dec_bytes);

        if (!DeleteFileA(prop_file) && df_core_file_exists(prop_file)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_DELETE_FAILED", prop_file, 0,
                        "Applied proposal but could not remove pending proposal file.");
            return 0;
        }

        if (bus) {
            df_strbuf_t ev;
            df_sb_init(&ev);
            df_sb_append(&ev, "{\"proposal_id\":");
            df_sb_append_json_escaped(&ev, proposal_id, strlen(proposal_id));
            df_sb_append(&ev, ",\"rel_path\":");
            df_sb_append_json_escaped(&ev, norm_rel, strlen(norm_rel));
            df_sb_append(&ev, ",\"author_agent\":");
            df_sb_append_json_escaped(&ev, author, strlen(author));
            df_sb_append_char(&ev, '}');
            coedit_bus_emit(bus, "proposal_accepted", norm_rel, ev.data ? ev.data : "{}");
            df_sb_free(&ev);
        }
    } else {
        coedit_json_free(doc);

        if (!DeleteFileA(prop_file) && df_core_file_exists(prop_file)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PROPOSAL_DELETE_FAILED", prop_file, 0,
                        "Could not remove rejected proposal file.");
            return 0;
        }

        if (bus) {
            df_strbuf_t ev;
            df_sb_init(&ev);
            df_sb_append(&ev, "{\"proposal_id\":");
            df_sb_append_json_escaped(&ev, proposal_id, strlen(proposal_id));
            df_sb_append(&ev, ",\"rel_path\":");
            df_sb_append_json_escaped(&ev, norm_rel, strlen(norm_rel));
            df_sb_append(&ev, ",\"author_agent\":");
            df_sb_append_json_escaped(&ev, author, strlen(author));
            df_sb_append_char(&ev, '}');
            coedit_bus_emit(bus, "proposal_rejected", norm_rel, ev.data ? ev.data : "{}");
            df_sb_free(&ev);
        }
    }

    return 1;
}
