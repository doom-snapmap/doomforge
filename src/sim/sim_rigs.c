/* sim_rigs.c -- Skeletal .bmd6skl + .bmd6anim pose/frame scanner and md6Def / weapon
 * equip-blend & frame-event timeline extractor for df_sim_mod.
 */
#define WIN32_LEAN_AND_MEAN
#include "sim_internal.h"

#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t sr_be32(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static uint32_t sr_le32(const unsigned char *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static unsigned sr_be16(const unsigned char *p)
{
    return ((unsigned)p[0] << 8) | (unsigned)p[1];
}

static float sr_bef(const unsigned char *p)
{
    uint32_t u = sr_be32(p);
    float f = 0.0f;
    memcpy(&f, &u, sizeof(f));
    return f;
}

static unsigned char *sr_read_file(const char *path, size_t max_bytes, size_t *out_len)
{
    if (out_len) *out_len = 0;
    HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || (uint64_t)sz.QuadPart > max_bytes) {
        CloseHandle(h);
        return NULL;
    }
    size_t n = (size_t)sz.QuadPart;
    unsigned char *buf = (unsigned char *)malloc(n + 1);
    if (!buf) {
        CloseHandle(h);
        return NULL;
    }
    DWORD got = 0;
    if (n > 0 && (!ReadFile(h, buf, (DWORD)n, &got, NULL) || got != (DWORD)n)) {
        free(buf);
        CloseHandle(h);
        return NULL;
    }
    buf[n] = '\0';
    CloseHandle(h);
    if (out_len) *out_len = n;
    return buf;
}

static void sr_stem(const char *path, char *out, size_t cap)
{
    const char *base = path;
    for (const char *p = path; *p; p++) {
        if (*p == '/' || *p == '\\') base = p + 1;
    }
    strncpy_s(out, cap, base, _TRUNCATE);
    char *dot = strchr(out, '.');
    if (dot) *dot = '\0';
}

/* Minimal R1 skeleton + animation sampler for muzzle/hand joint pitch at a frame. */
typedef struct sr_skel_s {
    unsigned nj;
    char names[256][64];
    int16_t parent[256];
    float q[256 * 4];
    float s[256 * 3];
    float t[256 * 3];
} sr_skel_t;

static int sr_parse_skel(const unsigned char *d, size_t n, sr_skel_t *k)
{
    memset(k, 0, sizeof(*k));
    if (n < 30 || memcmp(d, "\x0e\x02\x53\x4d", 4) != 0) return 0;
    uint32_t size = sr_be32(d + 8);
    if (size < 18 || size > n - 12) return 0;
    const unsigned char *b = d + 12;
    unsigned nj = sr_be16(b + 2), nc = sr_be16(b + 4);
    unsigned base = sr_be16(b + 8), ptbl = sr_be16(b + 12);
    unsigned pj = (nj + 7u) & ~7u;
    if (!nj || nj > 256u) return 0;
    if ((size_t)base + (size_t)pj * 40u > size || (size_t)ptbl + (size_t)nj * 2u > size) return 0;
    k->nj = nj;
    for (unsigned j = 0; j < nj; j++) {
        for (int c = 0; c < 4; c++) k->q[j * 4 + c] = sr_bef(b + base + j * 16u + c * 4u);
        for (int c = 0; c < 3; c++) {
            k->s[j * 3 + c] = sr_bef(b + base + pj * 16u + j * 12u + c * 4u);
            k->t[j * 3 + c] = sr_bef(b + base + pj * 28u + j * 12u + c * 4u);
        }
        int p = (int16_t)sr_be16(b + ptbl + j * 2u);
        k->parent[j] = (int16_t)((p >= 0 && (unsigned)p < j) ? p : -1);
    }
    size_t at = 12u + size;
    for (unsigned j = 0; j < nj + nc && at + 4 <= n; j++) {
        uint32_t sl = sr_le32(d + at);
        at += 4;
        if (sl > n - at) break;
        if (j < nj) {
            size_t cp = sl < 63 ? sl : 63;
            memcpy(k->names[j], d + at, cp);
            k->names[j][cp] = '\0';
        }
        at += sl;
    }
    return 1;
}

static void sr_dequant3(unsigned v0, unsigned v1, unsigned v2, float q[4])
{
    const float QS = 2.0f * 0.70710678118f / 32767.0f;
    const float QO = 0.70710678118f;
    unsigned idx = (((v0 >> 1) | (v1 & 0x8000u)) >> 14) & 3u;
    float c[4];
    c[0] = (float)(v0 & 0x7fffu) * QS - QO;
    c[1] = (float)(v1 & 0x7fffu) * QS - QO;
    c[2] = (float)(v2 & 0x7fffu) * QS - QO;
    float sum = c[0] * c[0] + c[1] * c[1] + c[2] * c[2];
    c[3] = sqrtf(sum < 1.0f ? 1.0f - sum : 0.0f);
    for (int k = 0; k < 4; k++) q[k] = c[(idx + (unsigned)k) & 3u];
    float len = sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (len > 0.0f) {
        for (int k = 0; k < 4; k++) q[k] /= len;
    }
}

static int sr_anim_rle(const unsigned char *b, size_t n, size_t at, unsigned char out[256], unsigned *count)
{
    if (at >= n) return 0;
    unsigned total = b[at], got = 0;
    size_t p = at + 1;
    while (got < total) {
        if (p + 2 > n) return 0;
        unsigned c = b[p], s = b[p + 1];
        p += 2;
        if (!c || c > 127u || got + c > total || s + c > 256u) return 0;
        for (unsigned i = 0; i < c; i++) out[got++] = (unsigned char)(s + i);
    }
    *count = total;
    return 1;
}

static void sr_m34_from_trs(const float t[3], const float q[4], const float s[3], float o[12])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float len = sqrtf(x * x + y * y + z * z + w * w);
    if (!(len > 0.0f)) { x = y = z = 0.0f; w = 1.0f; len = 1.0f; }
    x /= len; y /= len; z /= len; w /= len;
    float r[9] = {
        1.0f - 2.0f * (y * y + z * z), 2.0f * (x * y - z * w), 2.0f * (x * z + y * w),
        2.0f * (x * y + z * w), 1.0f - 2.0f * (x * x + z * z), 2.0f * (y * z - x * w),
        2.0f * (x * z - y * w), 2.0f * (y * z + x * w), 1.0f - 2.0f * (x * x + y * y)
    };
    for (int i = 0; i < 3; i++) {
        for (int j = 0; j < 3; j++) o[i * 4 + j] = r[i * 3 + j] * s[j];
        o[i * 4 + 3] = t[i];
    }
}

static void sr_m34_mul(const float a[12], const float b[12], float o[12])
{
    float r[12];
    for (int i = 0; i < 3; i++) {
        for (int j = 0; j < 4; j++) {
            r[i * 4 + j] = a[i * 4 + 0] * b[0 + j] +
                           a[i * 4 + 1] * b[4 + j] +
                           a[i * 4 + 2] * b[8 + j] +
                           (j == 3 ? a[i * 4 + 3] : 0.0f);
        }
    }
    memcpy(o, r, sizeof(r));
}

/* Inspect .bmd6anim header and optionally sample frame 0 / fire_frame FK muzzle pitch against skel. */
static int sr_inspect_bmd6anim(const unsigned char *d, size_t n,
                               const sr_skel_t *opt_skel, int sample_frame,
                               int *out_frames, int *out_fps, int *out_anim_joints,
                               float *out_pitch_deg, int *out_has_pitch)
{
    if (out_has_pitch) *out_has_pitch = 0;
    if (n < 44 || (memcmp(d, "\x26\x02\x41\x4d", 4) != 0 && memcmp(d, "\x25\x02\x41\x4d", 4) != 0)) return 0;
    uint32_t sl = sr_le32(d + 12);
    size_t head = 44ull + (size_t)sl;
    if (head > n) return 0;
    uint32_t blob_sz = sr_be32(d + head - 4);
    if (blob_sz < 0xA4u || blob_sz > n - head) return 0;
    const unsigned char *blob = d + head;
    unsigned frames = sr_be16(blob + 0x10);
    unsigned fps = sr_be16(blob + 0x12);
    unsigned sets = sr_be16(blob + 0x14);
    unsigned skel_checks = sr_be16(blob + 0x90);
    if (!frames || !sets || !skel_checks) return 0;
    if (0x92u + 2u * skel_checks + 16u * skel_checks > blob_sz) return 0;

    unsigned char maps[8][256];
    unsigned counts[8] = {0};
    unsigned max_joint_plus1 = 0;
    size_t off_tbl = 0x92u + 2u * skel_checks;
    for (int m = 0; m < 8; m++) {
        unsigned rel_off = sr_be16(blob + off_tbl + (size_t)m * 2u);
        if (!sr_anim_rle(blob, blob_sz, 0x90u + rel_off, maps[m], &counts[m])) return 0;
        if (m != 3 && m != 7) {
            for (unsigned i = 0; i < counts[m]; i++) {
                if ((unsigned)maps[m][i] + 1u > max_joint_plus1) max_joint_plus1 = (unsigned)maps[m][i] + 1u;
            }
        }
    }
    if (out_frames) *out_frames = (int)frames;
    if (out_fps) *out_fps = fps ? (int)fps : 30;
    if (out_anim_joints) *out_anim_joints = (int)max_joint_plus1;

    /* If an optional skeleton and sample_frame are provided, evaluate FK forward pitch of muzzle/hand joint. */
    if (opt_skel && opt_skel->nj > 0 && sample_frame >= 0 && out_pitch_deg && out_has_pitch) {
        int muzzle_j = -1;
        for (unsigned j = 0; j < opt_skel->nj; j++) {
            if (_stricmp(opt_skel->names[j], "muzzle") == 0 ||
                _stricmp(opt_skel->names[j], "fx_muzzle") == 0 ||
                strstr(opt_skel->names[j], "muzzle") != NULL) {
                muzzle_j = (int)j;
                break;
            }
        }
        if (muzzle_j < 0) {
            for (unsigned j = 0; j < opt_skel->nj; j++) {
                if (strstr(opt_skel->names[j], "weapon") != NULL ||
                    strstr(opt_skel->names[j], "hand") != NULL) {
                    muzzle_j = (int)j;
                    break;
                }
            }
        }
        if (muzzle_j >= 0) {
            float q[256 * 4], s[256 * 3], t[256 * 3], world[256 * 12];
            memcpy(q, opt_skel->q, opt_skel->nj * 16u);
            memcpy(s, opt_skel->s, opt_skel->nj * 12u);
            memcpy(t, opt_skel->t, opt_skel->nj * 12u);
            unsigned const_r = sr_be16(blob + 0x1A);
            for (unsigned i = 0; i < counts[0]; i++) {
                unsigned j = maps[0][i];
                size_t at = (size_t)const_r + (size_t)i * 6u;
                if (j < opt_skel->nj && at + 6u <= blob_sz) {
                    sr_dequant3(sr_be16(blob + at), sr_be16(blob + at + 2), sr_be16(blob + at + 4), q + j * 4);
                }
            }
            /* Sample first frameset's firstR for animated rotations at frame 0 / early frame */
            unsigned fs_tbl = sr_be16(blob + 0x18);
            if ((size_t)fs_tbl + 2u <= blob_sz) {
                size_t fs_base = (size_t)sr_be16(blob + fs_tbl) * 16u;
                if (fs_base + 38u <= blob_sz) {
                    unsigned first_r = sr_be16(blob + fs_base + 0);
                    for (unsigned i = 0; i < counts[4]; i++) {
                        unsigned j = maps[4][i];
                        size_t at = fs_base + (size_t)first_r + (size_t)i * 6u;
                        if (j < opt_skel->nj && at + 6u <= blob_sz) {
                            sr_dequant3(sr_be16(blob + at), sr_be16(blob + at + 2), sr_be16(blob + at + 4), q + j * 4);
                        }
                    }
                }
            }
            for (unsigned j = 0; j < opt_skel->nj; j++) {
                float local[12];
                sr_m34_from_trs(t + j * 3, q + j * 4, s + j * 3, local);
                int p = opt_skel->parent[j];
                if (p >= 0 && (unsigned)p < j) sr_m34_mul(world + (size_t)p * 12u, local, world + (size_t)j * 12u);
                else memcpy(world + (size_t)j * 12u, local, sizeof(local));
            }
            /* Forward (+X) vector of muzzle_j in world space: column 0 of 3x4 matrix */
            float fx = world[muzzle_j * 12 + 0];
            float fy = world[muzzle_j * 12 + 4];
            float fz = world[muzzle_j * 12 + 8];
            float horiz = sqrtf(fx * fx + fy * fy);
            if (horiz > 1e-5f || fabsf(fz) > 1e-5f) {
                *out_pitch_deg = (float)(atan2((double)fz, (double)horiz) * (180.0 / 3.14159265358979323846));
                *out_has_pitch = 1;
            }
        }
    }
    return 1;
}

static df_sim_clip_t *sr_ensure_clip(df_sim_rig_db_t *db, const char *name)
{
    for (int i = 0; i < db->clip_count; i++) {
        if (_stricmp(db->clips[i].name, name) == 0) return &db->clips[i];
    }
    if (db->clip_count >= DF_SIM_MAX_CLIPS) return NULL;
    df_sim_clip_t *c = &db->clips[db->clip_count++];
    memset(c, 0, sizeof(*c));
    strncpy_s(c->name, sizeof(c->name), name, _TRUNCATE);
    c->num_frames = 30;
    c->fps = 30;
    c->duration_s = 1.0f;
    c->pull_trigger_frame = -1;
    if (strstr(name, "bringup") || strstr(name, "equip") || strstr(name, "intro") || strstr(name, "draw")) {
        c->is_bringup = 1;
    }
    if (strstr(name, "fire") || strstr(name, "shoot") || strstr(name, "attack") || strstr(name, "quickdraw")) {
        c->is_fire = 1;
    }
    return c;
}

static void sr_parse_md6def_text(df_sim_rig_db_t *db, const char *txt)
{
    /* Scan tags: tag "<name>" { parent "<joint>" ... } */
    const char *p = txt;
    while ((p = strstr(p, "tag")) != NULL) {
        if (p > txt && (isalnum((unsigned char)p[-1]) || p[-1] == '_')) { p += 3; continue; }
        const char *q = p + 3;
        while (*q == ' ' || *q == '\t') q++;
        if (*q == '"') {
            q++;
            const char *qe = strchr(q, '"');
            if (qe && (size_t)(qe - q) < 64 && db->tag_count < DF_SIM_MAX_TAGS) {
                const char *brace = strchr(qe, '{');
                const char *cbrace = brace ? strchr(brace, '}') : NULL;
                if (brace && cbrace && brace - qe < 32) {
                    df_sim_tag_t *tg = &db->tags[db->tag_count++];
                    memset(tg, 0, sizeof(*tg));
                    memcpy(tg->name, q, (size_t)(qe - q));
                    const char *par = strstr(brace, "parent");
                    if (par && par < cbrace) {
                        const char *pq = strchr(par, '"');
                        const char *pqe = pq ? strchr(pq + 1, '"') : NULL;
                        if (pq && pqe && pqe < cbrace && (size_t)(pqe - pq - 1) < 64) {
                            memcpy(tg->parent_joint, pq + 1, (size_t)(pqe - pq - 1));
                        }
                    }
                }
            }
        }
        p += 3;
    }

    /* Scan events block for clip frame events: "<clipName>" { { frame <N> <cmd> "<arg>" } } */
    const char *ev_blk = strstr(txt, "events");
    if (ev_blk) {
        const char *cur = strchr(ev_blk, '{');
        if (cur) {
            cur++;
            int depth = 1;
            while (*cur && depth > 0) {
                if (*cur == '{') { depth++; cur++; continue; }
                if (*cur == '}') { depth--; cur++; continue; }
                if (depth == 1 && *cur == '"') {
                    const char *ce = strchr(cur + 1, '"');
                    if (!ce) break;
                    char clip_name[128] = {0};
                    size_t cn_len = (size_t)(ce - (cur + 1));
                    if (cn_len >= sizeof(clip_name)) cn_len = sizeof(clip_name) - 1;
                    memcpy(clip_name, cur + 1, cn_len);
                    df_sim_clip_t *clip = sr_ensure_clip(db, clip_name);
                    cur = ce + 1;
                    while (*cur && *cur != '{' && *cur != '}') cur++;
                    if (*cur == '{') {
                        cur++;
                        int cdepth = 1;
                        while (*cur && cdepth > 0) {
                            if (*cur == '{') {
                                cdepth++;
                                cur++;
                                /* Look for: frame <num> <cmd> ["<arg>"] */
                                while (*cur == ' ' || *cur == '\t' || *cur == '\r' || *cur == '\n') cur++;
                                if (strncmp(cur, "frame", 5) == 0 && isspace((unsigned char)cur[5])) {
                                    cur += 5;
                                    char *endp = NULL;
                                    double fval = strtod(cur, &endp);
                                    if (endp && endp != cur) {
                                        cur = endp;
                                        while (*cur == ' ' || *cur == '\t') cur++;
                                        const char *cmd_s = cur;
                                        while (*cur && !isspace((unsigned char)*cur) && *cur != '}' && *cur != '"') cur++;
                                        char cmd[64] = {0}, arg[128] = {0};
                                        size_t cl = (size_t)(cur - cmd_s);
                                        if (cl >= sizeof(cmd)) cl = sizeof(cmd) - 1;
                                        memcpy(cmd, cmd_s, cl);
                                        while (*cur == ' ' || *cur == '\t') cur++;
                                        if (*cur == '"') {
                                            const char *ae = strchr(cur + 1, '"');
                                            if (ae) {
                                                size_t al = (size_t)(ae - (cur + 1));
                                                if (al >= sizeof(arg)) al = sizeof(arg) - 1;
                                                memcpy(arg, cur + 1, al);
                                                cur = ae + 1;
                                            }
                                        }
                                        if (clip && clip->event_count < DF_SIM_MAX_CLIP_EVENTS && cmd[0]) {
                                            df_sim_frame_ev_t *fe = &clip->events[clip->event_count++];
                                            fe->frame = (int)fval;
                                            strncpy_s(fe->cmd, sizeof(fe->cmd), cmd, _TRUNCATE);
                                            strncpy_s(fe->arg, sizeof(fe->arg), arg, _TRUNCATE);
                                            if (_stricmp(cmd, "ae_fKPoseFrame") == 0 ||
                                                _stricmp(cmd, "ae_weaponReady") == 0 ||
                                                (_stricmp(cmd, "ae_notify") == 0 && _stricmp(arg, "equip_done") == 0)) {
                                                if ((int)ceil(fval) > clip->aim_ready_frame) {
                                                    clip->aim_ready_frame = (int)ceil(fval);
                                                }
                                            }
                                            if (_stricmp(cmd, "ae_aIPullTrigger") == 0 ||
                                                _stricmp(cmd, "ae_fireWeapon") == 0 ||
                                                (_stricmp(cmd, "ae_notify") == 0 &&
                                                 (_stricmp(arg, "pull_trigger") == 0 || _stricmp(arg, "fire") == 0))) {
                                                if (clip->pull_trigger_frame < 0 || (int)fval < clip->pull_trigger_frame) {
                                                    clip->pull_trigger_frame = (int)fval;
                                                }
                                            }
                                        }
                                    }
                                }
                                continue;
                            }
                            if (*cur == '}') { cdepth--; cur++; continue; }
                            cur++;
                        }
                    }
                    continue;
                }
                cur++;
            }
        }
    }

    /* Also scan inline `anim "<alias>" "<path>" { frame <N> <cmd> "<arg>" }` blocks */
    const char *lp = txt;
    df_sim_clip_t *cur_inline_clip = NULL;
    int idepth = 0, anim_idepth = -1;
    while (*lp) {
        const char *eol = strchr(lp, '\n');
        size_t llen = eol ? (size_t)(eol - lp) : strlen(lp);
        char line[512];
        size_t cp = llen < sizeof(line) - 1 ? llen : sizeof(line) - 1;
        memcpy(line, lp, cp);
        line[cp] = '\0';
        char *s = line;
        while (*s && isspace((unsigned char)*s)) s++;

        int opens = 0, closes = 0, in_q = 0;
        for (const char *c = s; *c; c++) {
            if (*c == '"') in_q = !in_q;
            else if (!in_q && *c == '{') opens++;
            else if (!in_q && *c == '}') closes++;
        }

        if (_strnicmp(s, "anim", 4) == 0 && (isspace((unsigned char)s[4]) || s[4] == '"') && opens > closes) {
            const char *q1 = strchr(s + 4, '"');
            const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
            if (q1 && q2 && (size_t)(q2 - (q1 + 1)) < 127) {
                char cname[128] = {0};
                memcpy(cname, q1 + 1, (size_t)(q2 - (q1 + 1)));
                cur_inline_clip = sr_ensure_clip(db, cname);
                anim_idepth = idepth + 1;
            }
        } else if (cur_inline_clip && _strnicmp(s, "frame", 5) == 0 && isspace((unsigned char)s[5])) {
            char *endp = NULL;
            double fval = strtod(s + 5, &endp);
            if (endp && endp != s + 5 && cur_inline_clip->event_count < DF_SIM_MAX_CLIP_EVENTS) {
                while (*endp && (isspace((unsigned char)*endp) || *endp == '{')) endp++;
                char cmd[64] = {0}, arg[128] = {0};
                size_t k = 0;
                while (endp[k] && !isspace((unsigned char)endp[k]) && endp[k] != '}' && endp[k] != '"' && k < sizeof(cmd) - 1) {
                    cmd[k] = endp[k];
                    k++;
                }
                const char *q1 = strchr(endp + k, '"');
                const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                if (q1 && q2) {
                    size_t an = (size_t)(q2 - (q1 + 1));
                    size_t acp = an < sizeof(arg) - 1 ? an : sizeof(arg) - 1;
                    memcpy(arg, q1 + 1, acp);
                }
                if (cmd[0]) {
                    df_sim_frame_ev_t *fe = &cur_inline_clip->events[cur_inline_clip->event_count++];
                    fe->frame = (int)fval;
                    strncpy_s(fe->cmd, sizeof(fe->cmd), cmd, _TRUNCATE);
                    strncpy_s(fe->arg, sizeof(fe->arg), arg, _TRUNCATE);
                }
            }
        }

        idepth += opens - closes;
        if (anim_idepth > 0 && idepth < anim_idepth) {
            cur_inline_clip = NULL;
            anim_idepth = -1;
        }
        if (!eol) break;
        lp = eol + 1;
    }
}

static void sr_parse_weapon_decl(df_sim_rig_db_t *db, const char *rel_path, const char *txt)
{
    if (db->weapon_count >= 32) return;
    df_sim_weapon_spec_t *w = &db->weapons[db->weapon_count++];
    memset(w, 0, sizeof(*w));
    sr_stem(rel_path, w->name, sizeof(w->name));
    w->clip_size = 12;
    w->max_ammo = 200;
    w->bringup_duration_s = db->default_equip_blend_s > 0.0f ? db->default_equip_blend_s : 0.25f;
    w->valid_ammo_matched = 1;

    const char *p_ammo = strstr(txt, "initialAmmoDecl");
    if (p_ammo) {
        const char *q1 = strchr(p_ammo, '"');
        const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
        if (q1 && q2) {
            size_t al = (size_t)(q2 - (q1 + 1));
            if (al >= sizeof(w->ammo_decl)) al = sizeof(w->ammo_decl) - 1;
            memcpy(w->ammo_decl, q1 + 1, al);
            const char *vclips = strstr(txt, "validAmmoClips");
            if (vclips && w->ammo_decl[0]) {
                const char *vb = strchr(vclips, '{');
                const char *ve = vb ? strchr(vb, '}') : NULL;
                if (vb && ve) {
                    /* Check if initialAmmoDecl string appears inside validAmmoClips block */
                    const char *hit = strstr(vb, w->ammo_decl);
                    if (!hit || hit > ve) w->valid_ammo_matched = 0;
                }
            }
        }
    }
    const char *p_clip = strstr(txt, "ammoPerClip");
    if (!p_clip) p_clip = strstr(txt, "clipSize");
    if (p_clip) {
        while (*p_clip && !isdigit((unsigned char)*p_clip) && *p_clip != ';') p_clip++;
        if (isdigit((unsigned char)*p_clip)) w->clip_size = atoi(p_clip);
    }
    const char *p_max = strstr(txt, "maxAmmo");
    if (p_max) {
        while (*p_max && !isdigit((unsigned char)*p_max) && *p_max != ';') p_max++;
        if (isdigit((unsigned char)*p_max)) w->max_ammo = atoi(p_max);
    }
}

static void sr_walk_dir(const char *root_dir, const char *rel_prefix,
                        df_sim_rig_db_t *db, sr_skel_t *first_skel, int *has_first_skel)
{
    char pattern[1200];
    if (rel_prefix[0]) snprintf(pattern, sizeof(pattern), "%s\\%s\\*", root_dir, rel_prefix);
    else snprintf(pattern, sizeof(pattern), "%s\\*", root_dir);

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (fd.cFileName[0] == '.') {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0 ||
                _stricmp(fd.cFileName, ".studio") == 0 || _stricmp(fd.cFileName, ".build") == 0 ||
                _stricmp(fd.cFileName, ".git") == 0) {
                continue;
            }
        }
        char rel[1024], full[1200];
        if (rel_prefix[0]) snprintf(rel, sizeof(rel), "%s/%s", rel_prefix, fd.cFileName);
        else strncpy_s(rel, sizeof(rel), fd.cFileName, _TRUNCATE);
        snprintf(full, sizeof(full), "%s\\%s", root_dir, rel);
        for (char *s = full; *s; s++) if (*s == '/') *s = '\\';

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            sr_walk_dir(root_dir, rel, db, first_skel, has_first_skel);
            continue;
        }

        size_t rlen = strlen(rel);
        if (!*has_first_skel && rlen > 8 && _stricmp(rel + rlen - 8, ".bmd6skl") == 0) {
            size_t len = 0;
            unsigned char *bytes = sr_read_file(full, 16u * 1024u * 1024u, &len);
            if (bytes) {
                if (sr_parse_skel(bytes, len, first_skel)) *has_first_skel = 1;
                free(bytes);
            }
        } else if (rlen > 9 && _stricmp(rel + rlen - 9, ".md6.decl") == 0) {
            size_t len = 0;
            unsigned char *bytes = sr_read_file(full, 4u * 1024u * 1024u, &len);
            if (bytes) {
                sr_parse_md6def_text(db, (const char *)bytes);
                free(bytes);
            }
        } else if (rlen > 5 && _stricmp(rel + rlen - 5, ".decl") == 0) {
            if (_strnicmp(rel, "entities/", 9) == 0 && db->actor_count < 64) {
                char def_name[128] = {0};
                size_t dl = rlen - 9 - 5;
                if (dl < sizeof(def_name)) {
                    memcpy(def_name, rel + 9, dl);
                    strncpy_s(db->actor_defs[db->actor_count++], 128, def_name, _TRUNCATE);
                }
            } else if (_strnicmp(rel, "map-modules/", 12) == 0 && db->module_count < 32) {
                char mod_name[128] = {0};
                size_t ml = rlen - 12 - 5;
                if (ml < sizeof(mod_name)) {
                    memcpy(mod_name, rel + 12, ml);
                    strncpy_s(db->module_defs[db->module_count++], 128, mod_name, _TRUNCATE);
                }
            } else if (_strnicmp(rel, "decls/weapon/", 13) == 0 || _strnicmp(rel, "weapons/", 8) == 0) {
                size_t len = 0;
                unsigned char *bytes = sr_read_file(full, 2u * 1024u * 1024u, &len);
                if (bytes) {
                    sr_parse_weapon_decl(db, rel, (const char *)bytes);
                    free(bytes);
                }
            } else if (_strnicmp(rel, "decls/md6def/", 13) == 0) {
                size_t len = 0;
                unsigned char *bytes = sr_read_file(full, 4u * 1024u * 1024u, &len);
                if (bytes) {
                    sr_parse_md6def_text(db, (const char *)bytes);
                    free(bytes);
                }
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void sr_walk_anims(const char *root_dir, const char *rel_prefix,
                          df_sim_rig_db_t *db, const sr_skel_t *opt_skel)
{
    char pattern[1200];
    if (rel_prefix[0]) snprintf(pattern, sizeof(pattern), "%s\\%s\\*", root_dir, rel_prefix);
    else snprintf(pattern, sizeof(pattern), "%s\\*", root_dir);

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (fd.cFileName[0] == '.') {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0 ||
                _stricmp(fd.cFileName, ".studio") == 0 || _stricmp(fd.cFileName, ".build") == 0 ||
                _stricmp(fd.cFileName, ".git") == 0) {
                continue;
            }
        }
        char rel[1024], full[1200];
        if (rel_prefix[0]) snprintf(rel, sizeof(rel), "%s/%s", rel_prefix, fd.cFileName);
        else strncpy_s(rel, sizeof(rel), fd.cFileName, _TRUNCATE);
        snprintf(full, sizeof(full), "%s\\%s", root_dir, rel);
        for (char *s = full; *s; s++) if (*s == '/') *s = '\\';

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            sr_walk_anims(root_dir, rel, db, opt_skel);
            continue;
        }
        size_t rlen = strlen(rel);
        if (rlen > 9 && _stricmp(rel + rlen - 9, ".bmd6anim") == 0) {
            size_t len = 0;
            unsigned char *bytes = sr_read_file(full, 16u * 1024u * 1024u, &len);
            if (bytes) {
                char stem[128] = {0};
                sr_stem(rel, stem, sizeof(stem));
                df_sim_clip_t *clip = sr_ensure_clip(db, stem);
                if (clip) {
                    strncpy_s(clip->anim_path, sizeof(clip->anim_path), rel, _TRUNCATE);
                    int frames = 30, fps = 30, nj = 0, has_pitch = 0;
                    float pitch = 0.0f;
                    int sample_f = clip->pull_trigger_frame >= 0 ? clip->pull_trigger_frame : 0;
                    if (sr_inspect_bmd6anim(bytes, len, opt_skel, sample_f,
                                            &frames, &fps, &nj, &pitch, &has_pitch)) {
                        clip->num_frames = frames;
                        clip->fps = fps > 0 ? fps : 30;
                        clip->num_anim_joints = nj;
                        clip->duration_s = (float)frames / (float)clip->fps;
                        clip->muzzle_pitch_at_fire_deg = pitch;
                        clip->has_muzzle_pitch = has_pitch;
                        if (clip->is_bringup && clip->duration_s > 0.05f) {
                            db->default_equip_blend_s = clip->duration_s;
                        }
                    }
                }
                free(bytes);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

void df_sim_rigs_scan(const char *mod_dir, df_sim_rig_db_t *out_db)
{
    memset(out_db, 0, sizeof(*out_db));
    strcpy_s(out_db->salt, sizeof(out_db->salt), "dfsim001");
    out_db->default_equip_blend_s = 0.25f;
    if (!mod_dir || !mod_dir[0]) return;

    /* Read salt from mod.json if available. */
    char mj_path[1200];
    snprintf(mj_path, sizeof(mj_path), "%s\\mod.json", mod_dir);
    size_t mj_len = 0;
    unsigned char *mj = sr_read_file(mj_path, 1024u * 1024u, &mj_len);
    if (mj) {
        const char *sp = strstr((const char *)mj, "\"salt\"");
        if (sp) {
            const char *colon = strchr(sp, ':');
            const char *q1 = colon ? strchr(colon, '"') : NULL;
            const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
            if (q1 && q2 && (size_t)(q2 - (q1 + 1)) < sizeof(out_db->salt)) {
                size_t sl = (size_t)(q2 - (q1 + 1));
                memcpy(out_db->salt, q1 + 1, sl);
                out_db->salt[sl] = '\0';
            }
        }
        free(mj);
    }

    sr_skel_t *first_skel = (sr_skel_t *)calloc(1, sizeof(sr_skel_t));
    int has_skel = 0;
    sr_walk_dir(mod_dir, "", out_db, first_skel, &has_skel);
    sr_walk_anims(mod_dir, "", out_db, has_skel ? first_skel : NULL);
    for (int i = 0; i < out_db->weapon_count; i++) {
        if (out_db->default_equip_blend_s > 0.05f) {
            out_db->weapons[i].bringup_duration_s = out_db->default_equip_blend_s;
        }
    }
    free(first_skel);
}

const df_sim_clip_t *df_sim_rigs_find_clip(const df_sim_rig_db_t *db, const char *name)
{
    if (!db || !name || !name[0]) return NULL;
    for (int i = 0; i < db->clip_count; i++) {
        if (_stricmp(db->clips[i].name, name) == 0) return &db->clips[i];
    }
    char stem[128] = {0};
    sr_stem(name, stem, sizeof(stem));
    for (int i = 0; i < db->clip_count; i++) {
        if (_stricmp(db->clips[i].name, stem) == 0) return &db->clips[i];
    }
    return NULL;
}

const df_sim_weapon_spec_t *df_sim_rigs_find_weapon(const df_sim_rig_db_t *db, const char *name)
{
    if (!db || !name || !name[0]) return NULL;
    char stem[128] = {0};
    sr_stem(name, stem, sizeof(stem));
    for (int i = 0; i < db->weapon_count; i++) {
        if (_stricmp(db->weapons[i].name, name) == 0 || _stricmp(db->weapons[i].name, stem) == 0) {
            return &db->weapons[i];
        }
    }
    return NULL;
}
