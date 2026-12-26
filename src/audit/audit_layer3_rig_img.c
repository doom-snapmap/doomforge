/* audit_layer3_rig_img.c -- Layer 3A: Rig/Animation/Model & Image/VT/Alpha-Card Closure.
 * Checks:
 * - .bmd6skl & .bmd6anim headers + 8 < numAnimatedJoints < 24 DecodeMD6Anim SIMD pad corruption;
 * - Per-rig md6Def -> .bmd6skl joint & _info socket tag closure across EVERY .md6 rig
 *   including *_snapeditor.md6 (catching editor-rig FX origin drops between legs!),
 *   null tag parent (with --fix), .bmd6anim numFrames bounds, and frame < numFrames - 1 last_row_frame;
 * - .bmodel (<= 65,535 verts/surface), .dmodel, and .pmodel binary integrity;
 * - BIM v7 .bimage + .mega2 (spk_board_open) closure, PLUS mip-0/mip-k bcn.h RGBA decode
 *   opaque_alpha_card_hazard detector (>= 5% alpha < 16 AND >= 10% alpha > 240 on opaque
 *   layered/skinvmtr/outside material lacking alphatest/translucent, with --fix).
 */
#define WIN32_LEAN_AND_MEAN
#include "audit_internal.h"

#include "bcn.h"
#include "snappack_pyramid.h"

#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t rd_be32(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static uint32_t rd_le32(const unsigned char *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static unsigned rd_be16(const unsigned char *p)
{
    return ((unsigned)p[0] << 8) | (unsigned)p[1];
}

static float rd_bef(const unsigned char *p)
{
    uint32_t u = rd_be32(p);
    float f = 0.0f;
    memcpy(&f, &u, sizeof(f));
    return f;
}

static void quat_scale_trans_to_mat3x4(const float q[4], const float s[3], const float t[3], float m[12])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float xx = x + x, yy = y + y, zz = z + z;
    float xy = x * yy, xz = x * zz, yz = y * zz;
    float wx = w * xx, wy = w * yy, wz = w * zz;
    float xx2 = x * xx, yy2 = y * yy, zz2 = z * zz;

    m[0]  = (1.0f - (yy2 + zz2)) * s[0];
    m[1]  = (xy - wz) * s[1];
    m[2]  = (xz + wy) * s[2];
    m[3]  = t[0];

    m[4]  = (xy + wz) * s[0];
    m[5]  = (1.0f - (xx2 + zz2)) * s[1];
    m[6]  = (yz - wx) * s[2];
    m[7]  = t[1];

    m[8]  = (xz - wy) * s[0];
    m[9]  = (yz + wx) * s[1];
    m[10] = (1.0f - (xx2 + yy2)) * s[2];
    m[11] = t[2];
}

static void mul_mat3x4(const float a[12], const float b[12], float out[12])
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
    memcpy(out, r, sizeof(r));
}

static int anim_rle_decode(const unsigned char *blob, size_t blob_sz, size_t pos,
                           unsigned char out_joints[256], unsigned *out_count)
{
    *out_count = 0;
    if (pos >= blob_sz) return 0;
    unsigned total = blob[pos++];
    if (!total) return 1;
    unsigned w = 0;
    while (w < total) {
        if (pos >= blob_sz) return 0;
        unsigned ctrl = blob[pos++];
        unsigned cnt = (ctrl & 0x7fu) + 1u;
        if (w + cnt > total || w + cnt > 256u) return 0;
        if (ctrl & 0x80u) {
            if (pos >= blob_sz) return 0;
            unsigned base = blob[pos++];
            for (unsigned k = 0; k < cnt; k++) out_joints[w++] = (unsigned char)(base + k);
        } else {
            if (pos + cnt > blob_sz) return 0;
            for (unsigned k = 0; k < cnt; k++) out_joints[w++] = blob[pos++];
        }
    }
    *out_count = w;
    return 1;
}

static void extract_stem_lower(const char *path, char *out, size_t cap)
{
    const char *base = path;
    for (const char *p = path; *p; p++) {
        if (*p == '/' || *p == '\\') base = p + 1;
    }
    strncpy_s(out, cap, base, _TRUNCATE);
    char *dot = strchr(out, '.');
    if (dot) *dot = '\0';
    df_audit_strtolower(out);
}

/* Pre-index .bmd6skl and .bmd6anim binaries so both Layer 2 (idDeclAF) and Layer 3 (md6Def)
 * have immediate access to joint tables, bind-pose matrices, numFrames, and SIMD pad counts.
 */
void df_audit_preindex_skels_and_anims(df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;

        if (df_audit_ends_with_ci(rel, ".bmd6skl")) {
            size_t n = 0;
            const unsigned char *d = df_audit_read_file(ctx, i, &n);
            if (!d || n < 30 || memcmp(d, "\x0e\x02\x53\x4d", 4) != 0) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6SKL_CORRUPT", rel, 0,
                            "Invalid or truncated .bmd6skl header (expected 0x0e02534d).");
                continue;
            }
            uint32_t size = rd_be32(d + 8);
            if (size < 18 || size > n - 12) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6SKL_CORRUPT", rel, 0,
                            "Truncated .bmd6skl idMD6SkelData block.");
                continue;
            }
            const unsigned char *b = d + 12;
            unsigned nj = rd_be16(b + 2), nc = rd_be16(b + 4);
            unsigned base = rd_be16(b + 8), ptbl = rd_be16(b + 12);
            unsigned pj = (nj + 7u) & ~7u;
            if (!nj || nj > 256u ||
                (size_t)base + (size_t)pj * 40u > size ||
                (size_t)ptbl + (size_t)nj * 2u > size) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6SKL_CORRUPT", rel, 0,
                            "Invalid joint/offset bounds in .bmd6skl.");
                continue;
            }

            /* DecodeMD6Anim SIMD pad corruption gate: 8 < nj < 24 && (nj % 8) != 0 */
            if (nj > 8u && nj < 24u && (nj % 8u) != 0u) {
                char msg[320];
                snprintf(msg, sizeof(msg),
                         "Skeleton has %u joints (8 < nj < 24 and nj %% 8 != 0): DecodeMD6Anim SIMD zero-padding [nj..%u) corrupts prev_origin_scale/trans on stack. Pad skeleton to 16 or 24 joints.",
                         nj, pj);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_SIMD_JOINT_PAD_HAZARD", rel, 0, msg);
            }

            if (ctx->skel_count == ctx->skel_cap) {
                size_t next = ctx->skel_cap ? ctx->skel_cap * 2 : 16;
                df_audit_skel_t *arr = (df_audit_skel_t *)realloc(ctx->skels, next * sizeof(*arr));
                if (!arr) continue;
                ctx->skels = arr;
                ctx->skel_cap = next;
            }
            df_audit_skel_t *sk = &ctx->skels[ctx->skel_count++];
            memset(sk, 0, sizeof(*sk));
            sk->file_idx = (int)i;
            sk->rel_path = df_audit_strdup(rel);
            char stem[128];
            extract_stem_lower(rel, stem, sizeof(stem));
            sk->logical_name = df_audit_strdup(stem);
            sk->nj = nj;
            sk->num_user_channels = nc;
            sk->joint_names = (char (*)[64])calloc(nj, sizeof(*sk->joint_names));
            sk->parent = (int16_t *)calloc(nj, sizeof(int16_t));
            sk->world_mat = (float (*)[12])calloc(nj, sizeof(*sk->world_mat));

            if (sk->joint_names && sk->parent && sk->world_mat) {
                for (unsigned j = 0; j < nj; j++) {
                    float q[4], s[3], t[3], local[12];
                    for (int c = 0; c < 4; c++) q[c] = rd_bef(b + base + j * 16u + (unsigned)c * 4u);
                    for (int c = 0; c < 3; c++) {
                        s[c] = rd_bef(b + base + pj * 16u + j * 12u + (unsigned)c * 4u);
                        t[c] = rd_bef(b + base + pj * 28u + j * 12u + (unsigned)c * 4u);
                    }
                    int p = (int16_t)rd_be16(b + ptbl + j * 2u);
                    sk->parent[j] = (int16_t)((p >= 0 && (unsigned)p < j) ? p : -1);
                    quat_scale_trans_to_mat3x4(q, s, t, local);
                    if (sk->parent[j] >= 0) {
                        mul_mat3x4(sk->world_mat[sk->parent[j]], local, sk->world_mat[j]);
                    } else {
                        memcpy(sk->world_mat[j], local, sizeof(local));
                    }
                }
                size_t at = 12u + (size_t)size;
                for (unsigned j = 0; j < nj + nc && at + 4 <= n; j++) {
                    uint32_t sl = rd_le32(d + at);
                    at += 4;
                    if (sl > n - at) break;
                    if (j < nj) {
                        size_t cp = sl < 63 ? sl : 63;
                        memcpy(sk->joint_names[j], d + at, cp);
                        sk->joint_names[j][cp] = '\0';
                    }
                    at += sl;
                }
            }
        } else if (df_audit_ends_with_ci(rel, ".bmd6anim")) {
            size_t n = 0;
            const unsigned char *d = df_audit_peek_prefix(ctx, i, 2048, &n);
            uint64_t full_file_sz = ctx->files[i].size;
            int valid = 0;
            unsigned frames = 0, fps = 30, num_anim_joints = 0;

            if (d && n >= 44 && (memcmp(d, "\x26\x02\x41\x4d", 4) == 0 || memcmp(d, "\x25\x02\x41\x4d", 4) == 0)) {
                uint32_t sl = rd_le32(d + 12);
                size_t head = 44ull + (size_t)sl;
                if (head <= n) {
                    uint32_t blob_sz = rd_be32(d + head - 4);
                    if (blob_sz >= 0xA4u && (uint64_t)head + (uint64_t)blob_sz <= full_file_sz) {
                        /* If R1 maps spill past the 2048-byte prefix, fall back to full file read */
                        if (head + 512 > n && full_file_sz > n) {
                            d = df_audit_read_file(ctx, i, &n);
                        }
                        size_t avail_blob = (d && n > head) ? (n - head) : 0;
                        if (avail_blob > blob_sz) avail_blob = blob_sz;
                        const unsigned char *blob = d ? (d + head) : NULL;
                        if (blob && avail_blob >= 0xA4u) {
                            uint32_t inner_sz = rd_be32(blob + 0x08);
                            frames = rd_be16(blob + 0x10);
                            fps = rd_be16(blob + 0x12);
                            unsigned sets = rd_be16(blob + 0x14);
                            unsigned table = rd_be16(blob + 0x16);
                            unsigned offsets = rd_be16(blob + 0x18);
                            unsigned remap_end = rd_be16(blob + 0x1a);
                            unsigned skel_checks = rd_be16(blob + 0x90);
                            unsigned end_off = offsets + 2u * (sets + 1u);
                            if (inner_sz == blob_sz && frames > 0 && sets > 0 && skel_checks > 0 &&
                                table <= offsets && end_off <= blob_sz &&
                                remap_end >= 0xA4u && remap_end <= table &&
                                0x92u + 2u * skel_checks + 16u <= avail_blob) {
                                size_t off_tbl = 0x92u + 2u * skel_checks;
                                int maps_in_bounds = 1;
                                for (int m = 0; m < 8; m++) {
                                    unsigned at = 0x90u + rd_be16(blob + off_tbl + (size_t)m * 2u);
                                    if (at >= remap_end || at >= avail_blob) {
                                        maps_in_bounds = 0;
                                        break;
                                    }
                                }
                                if (maps_in_bounds) {
                                    valid = 1;
                                    unsigned char maps[8][256];
                                    unsigned counts[8] = {0};
                                    unsigned max_j_plus1 = 0;
                                    int rle_ok = 1;
                                    for (int m = 0; m < 8; m++) {
                                        unsigned rel_off = rd_be16(blob + off_tbl + (size_t)m * 2u);
                                        if (!anim_rle_decode(blob, remap_end <= avail_blob ? remap_end : avail_blob,
                                                             0x90u + rel_off, maps[m], &counts[m])) {
                                            rle_ok = 0;
                                            break;
                                        }
                                        if (m != 3 && m != 7) {
                                            for (unsigned k = 0; k < counts[m]; k++) {
                                                if ((unsigned)maps[m][k] + 1u > max_j_plus1) {
                                                    max_j_plus1 = (unsigned)maps[m][k] + 1u;
                                                }
                                            }
                                        }
                                    }
                                    if (rle_ok) num_anim_joints = max_j_plus1;
                                }
                            }
                        }
                    }
                }
            }

            if (!valid) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6ANIM_CORRUPT", rel, 0,
                            "Invalid or truncated .bmd6anim binary header or R1 channel map.");
                continue;
            }

            if (num_anim_joints > 8u && num_anim_joints < 24u && (num_anim_joints % 8u) != 0u) {
                char msg[320];
                snprintf(msg, sizeof(msg),
                         "Animation addresses %u joints (8 < numAnimatedJoints < 24 and %% 8 != 0): triggers DecodeMD6Anim SIMD pad stack corruption unless padded to 16 or 24.",
                         num_anim_joints);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_SIMD_JOINT_PAD_HAZARD", rel, 0, msg);
            }

            if (ctx->anim_count == ctx->anim_cap) {
                size_t next = ctx->anim_cap ? ctx->anim_cap * 2 : 32;
                df_audit_anim_t *arr = (df_audit_anim_t *)realloc(ctx->anims, next * sizeof(*arr));
                if (!arr) continue;
                ctx->anims = arr;
                ctx->anim_cap = next;
            }
            df_audit_anim_t *an = &ctx->anims[ctx->anim_count++];
            memset(an, 0, sizeof(*an));
            an->file_idx = (int)i;
            an->rel_path = df_audit_strdup(rel);
            char stem[128];
            extract_stem_lower(rel, stem, sizeof(stem));
            an->logical_name = df_audit_strdup(stem);
            an->num_frames = (int)frames;
            an->fps = fps ? (int)fps : 30;
            an->num_anim_joints = (int)num_anim_joints;
            an->valid = 1;
            an->next_by_stem = -1;
        }
    }

    /* Build O(1) anim hash table by lowercase stem */
    if (ctx->anim_count > 0) {
        size_t cap = 64;
        while (cap < ctx->anim_count * 2) cap *= 2;
        ctx->anim_buckets = (int *)malloc(cap * sizeof(int));
        if (ctx->anim_buckets) {
            for (size_t i = 0; i < cap; i++) ctx->anim_buckets[i] = -1;
            ctx->anim_bucket_mask = cap - 1;
            for (size_t i = 0; i < ctx->anim_count; i++) {
                uint32_t h = df_audit_hash_ci(ctx->anims[i].logical_name) & (uint32_t)ctx->anim_bucket_mask;
                ctx->anims[i].next_by_stem = ctx->anim_buckets[h];
                ctx->anim_buckets[h] = (int)i;
            }
        }
    }
}

/* ---------------- Static .bmodel, .dmodel, .pmodel & .bmd6model Checks ---------------- */

static void normalize_asset_subpath(const char *raw, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = '\0';
    if (!raw || !raw[0]) return;
    char tmp[512];
    strncpy_s(tmp, sizeof(tmp), raw, _TRUNCATE);
    for (char *p = tmp; *p; p++) {
        if (*p == '\\') *p = '/';
    }
    df_audit_strtolower(tmp);
    const char *s = tmp;
    static const char *const k_prefixes[] = {
        "native/generated/skeleton/md6/",
        "assets/generated/skeleton/md6/",
        "generated/skeleton/md6/",
        "native/generated/model/md6/",
        "assets/generated/model/md6/",
        "generated/model/md6/",
        "native/cooked/anim/md6/",
        "native/generated/anim/md6/",
        "assets/generated/anim/md6/",
        "generated/anim/md6/",
        "md6/",
        "meshes/",
        "animations/"
    };
    int stripped = 1;
    while (stripped) {
        stripped = 0;
        for (size_t i = 0; i < sizeof(k_prefixes) / sizeof(k_prefixes[0]); i++) {
            size_t pl = strlen(k_prefixes[i]);
            if (strncmp(s, k_prefixes[i], pl) == 0) {
                s += pl;
                stripped = 1;
                break;
            }
        }
        if (strncmp(s, "mods/", 5) == 0) {
            const char *sl = strchr(s + 5, '/');
            if (sl) { s = sl + 1; stripped = 1; }
        }
    }
    strncpy_s(out, cap, s, _TRUNCATE);
    char *dot = strrchr(out, '.');
    if (dot) *dot = '\0';
}

static int subpath_suffix_match(const char *cand_norm, const char *want_norm)
{
    if (!cand_norm || !want_norm || !want_norm[0]) return 0;
    size_t cl = strlen(cand_norm), wl = strlen(want_norm);
    if (cl == wl) return strcmp(cand_norm, want_norm) == 0;
    if (cl > wl && cand_norm[cl - wl - 1] == '/') {
        return strcmp(cand_norm + (cl - wl), want_norm) == 0;
    }
    return 0;
}

static int find_skel_by_ref(const df_audit_ctx_t *ctx, const char *skl_ref)
{
    if (!skl_ref || !skl_ref[0]) return -1;
    char want_sub[260];
    normalize_asset_subpath(skl_ref, want_sub, sizeof(want_sub));
    /* Pass 1: exact normalized subpath match */
    for (size_t i = 0; i < ctx->skel_count; i++) {
        char csub[260];
        normalize_asset_subpath(ctx->skels[i].rel_path, csub, sizeof(csub));
        if (strcmp(csub, want_sub) == 0) return (int)i;
    }
    /* Pass 2: suffix match where candidate path contains want_sub */
    for (size_t i = 0; i < ctx->skel_count; i++) {
        char csub[260];
        normalize_asset_subpath(ctx->skels[i].rel_path, csub, sizeof(csub));
        if (subpath_suffix_match(csub, want_sub)) return (int)i;
    }
    /* Only fall back to bare stem when unambiguous (single match in mod) */
    char stem[128];
    extract_stem_lower(skl_ref, stem, sizeof(stem));
    int hit = -1, hits = 0;
    for (size_t i = 0; i < ctx->skel_count; i++) {
        if (_stricmp(ctx->skels[i].logical_name, stem) == 0) {
            hit = (int)i;
            hits++;
        }
    }
    return hits == 1 ? hit : -1;
}

static const df_audit_anim_t *find_anim_by_ref(const df_audit_ctx_t *ctx, const char *anim_ref)
{
    if (!anim_ref || !anim_ref[0]) return NULL;
    char stem[128], want_sub[260];
    extract_stem_lower(anim_ref, stem, sizeof(stem));
    normalize_asset_subpath(anim_ref, want_sub, sizeof(want_sub));
    int has_dir = strchr(want_sub, '/') != NULL;
    if (ctx->anim_buckets && ctx->anim_bucket_mask > 0) {
        uint32_t h = df_audit_hash_ci(stem) & (uint32_t)ctx->anim_bucket_mask;
        const df_audit_anim_t *first_stem_hit = NULL;
        int stem_hits = 0;
        for (int idx = ctx->anim_buckets[h]; idx >= 0; idx = ctx->anims[idx].next_by_stem) {
            if (_stricmp(ctx->anims[idx].logical_name, stem) == 0) {
                if (!first_stem_hit) first_stem_hit = &ctx->anims[idx];
                stem_hits++;
                char csub[260];
                normalize_asset_subpath(ctx->anims[idx].rel_path, csub, sizeof(csub));
                if (subpath_suffix_match(csub, want_sub) || subpath_suffix_match(want_sub, csub)) {
                    return &ctx->anims[idx];
                }
            }
        }
        return (!has_dir || stem_hits == 1) ? first_stem_hit : NULL;
    }
    for (size_t i = 0; i < ctx->anim_count; i++) {
        if (_stricmp(ctx->anims[i].logical_name, stem) == 0) return &ctx->anims[i];
    }
    return NULL;
}

static void audit_model_binaries(df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;

        if (df_audit_ends_with_ci(rel, ".bmodel")) {
            size_t n = 0;
            const unsigned char *d = df_audit_read_file(ctx, i, &n);
            if (!d || n < 12 || rd_be32(d) != 0x1b4c4d42u) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_CORRUPT", rel, 0,
                            "Invalid or truncated .bmodel header (expected 0x1b4c4d42).");
                continue;
            }
            uint32_t nsurfs = rd_be32(d + 8);
            size_t at = 12;
            for (uint32_t s = 0; s < nsurfs; s++) {
                if (at + 4 > n) {
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_CORRUPT", rel, 0,
                                "Truncated .bmodel surface header.");
                    break;
                }
                uint32_t mlen = rd_le32(d + at);
                at += 4;
                if (mlen > n - at || at + mlen + 16 + 8 + 44 > n) {
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_CORRUPT", rel, 0,
                                "Truncated .bmodel surface material/counts.");
                    break;
                }
                char mat_name[256] = {0};
                size_t mcp = mlen < sizeof(mat_name) - 1 ? mlen : sizeof(mat_name) - 1;
                memcpy(mat_name, d + at, mcp);
                at += mlen + 12;
                uint32_t extra_names = rd_be32(d + at);
                at += 4;
                int extra_ok = 1;
                for (uint32_t en = 0; en < extra_names; en++) {
                    if (at + 4 > n) { extra_ok = 0; break; }
                    uint32_t elen = rd_le32(d + at);
                    at += 4;
                    if (elen > n - at) { extra_ok = 0; break; }
                    at += elen;
                }
                if (!extra_ok || at + 8 + 44 > n) {
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_CORRUPT", rel, 0,
                                "Truncated .bmodel surface extra-texture table or vertex/index counts.");
                    break;
                }
                uint32_t nv = rd_be32(d + at);
                uint32_t ni = rd_be32(d + at + 4);
                at += 8;
                if (nv > 65535u) {
                    char msg[320];
                    snprintf(msg, sizeof(msg),
                             "Surface %u ('%s') has %u vertices (> 65535 uint16 index ceiling; triggers Level-6 AllocStaticTriSurfVerts error on Vulkan).",
                             s, mat_name, nv);
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_VERTEX_LIMIT", rel, 0, msg);
                }
                at += 44;
                size_t payload = (size_t)nv * 48ull + (size_t)ni * 2ull + 32ull;
                if (payload > n - at) {
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMODEL_CORRUPT", rel, 0,
                                "Truncated .bmodel vertex/index buffer.");
                    break;
                }
                at += payload;
            }
        } else if (df_audit_ends_with_ci(rel, ".dmodel")) {
            size_t got = 0;
            const unsigned char *hdr = df_audit_peek_prefix(ctx, i, 40, &got);
            if (!hdr || got < 40 || rd_be32(hdr) != 0x02024d44u) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_DMODEL_CORRUPT", rel, 0,
                            "Invalid or truncated .dmodel header (expected 0x02024d44).");
            }
        } else if (df_audit_ends_with_ci(rel, ".pmodel")) {
            size_t got = 0;
            const unsigned char *hdr = df_audit_peek_prefix(ctx, i, 16, &got);
            if (!hdr || got < 16 || (memcmp(hdr, "PMD", 3) != 0 && memcmp(hdr + 1, "PM", 2) != 0 && rd_be32(hdr) == 0)) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_PMODEL_CORRUPT", rel, 0,
                            "Invalid or truncated .pmodel binary.");
            }
        } else if (df_audit_ends_with_ci(rel, ".bmd6model")) {
            size_t got = 0;
            const unsigned char *hdr = df_audit_peek_prefix(ctx, i, 512, &got);
            if (!hdr || got < 24 || rd_be32(hdr) != 0x2b024d4du) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6MODEL_CORRUPT", rel, 0,
                            "Invalid or truncated .bmd6model header (expected 0x2b024d4d).");
                continue;
            }
            uint32_t sl = rd_le32(hdr + 12);
            if (sl > 0 && 16ull + sl <= got) {
                char skl_ref[260] = {0};
                size_t cp = sl < sizeof(skl_ref) - 1 ? sl : sizeof(skl_ref) - 1;
                memcpy(skl_ref, hdr + 16, cp);
                if (df_audit_starts_with_ci(skl_ref, "mods/") && find_skel_by_ref(ctx, skl_ref) < 0) {
                    char msg[320];
                    snprintf(msg, sizeof(msg),
                             "Skinned .bmd6model references missing local skeleton '%s'.", skl_ref);
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BMD6MODEL_MISSING_SKEL", rel, 0, msg);
                }
            }
        }
    }
}

/* ---------------- Per-Rig md6Def Joint, Socket & Frame-Event Closure ---------------- */

static void rig_add_tag(df_audit_rig_t *rig, const char *tag_name, const char *parent_joint, int line)
{
    if (rig->tag_count == rig->tag_cap) {
        int next = rig->tag_cap ? rig->tag_cap * 2 : 16;
        char (*nt)[64] = (char (*)[64])realloc(rig->tags, (size_t)next * sizeof(*nt));
        char (*np)[64] = (char (*)[64])realloc(rig->tag_parents, (size_t)next * sizeof(*np));
        int *nl = (int *)realloc(rig->tag_lines, (size_t)next * sizeof(int));
        if (!nt || !np || !nl) {
            if (nt) rig->tags = nt;
            if (np) rig->tag_parents = np;
            if (nl) rig->tag_lines = nl;
            return;
        }
        rig->tags = nt;
        rig->tag_parents = np;
        rig->tag_lines = nl;
        rig->tag_cap = next;
    }
    int idx = rig->tag_count++;
    strncpy_s(rig->tags[idx], 64, tag_name, _TRUNCATE);
    strncpy_s(rig->tag_parents[idx], 64, parent_joint ? parent_joint : "", _TRUNCATE);
    rig->tag_lines[idx] = line;
}

static void rig_add_event(df_audit_rig_t *rig, const char *anim_ref, int frame, int line,
                          const char *cmd, const char *arg)
{
    if (rig->event_count == rig->event_cap) {
        int next = rig->event_cap ? rig->event_cap * 2 : 16;
        df_audit_frame_ev_t *ne = (df_audit_frame_ev_t *)realloc(rig->events, (size_t)next * sizeof(*ne));
        if (!ne) return;
        rig->events = ne;
        rig->event_cap = next;
    }
    df_audit_frame_ev_t *ev = &rig->events[rig->event_count++];
    strncpy_s(ev->anim_ref, sizeof(ev->anim_ref), anim_ref ? anim_ref : "", _TRUNCATE);
    ev->frame = frame;
    ev->line = line;
    strncpy_s(ev->cmd, sizeof(ev->cmd), cmd ? cmd : "", _TRUNCATE);
    strncpy_s(ev->arg, sizeof(ev->arg), arg ? arg : "", _TRUNCATE);
}

static int rig_has_socket_or_joint(const df_audit_ctx_t *ctx, const df_audit_rig_t *rig, const char *socket_name)
{
    if (!rig || !socket_name || !socket_name[0]) return 1;
    for (int t = 0; t < rig->tag_count; t++) {
        if (_stricmp(rig->tags[t], socket_name) == 0) return 1;
    }
    if (rig->skel_idx >= 0 && (size_t)rig->skel_idx < ctx->skel_count) {
        const df_audit_skel_t *sk = &ctx->skels[rig->skel_idx];
        for (unsigned j = 0; j < sk->nj; j++) {
            if (_stricmp(sk->joint_names[j], socket_name) == 0) return 1;
        }
    }
    /* Check inherited parent md6Def if any */
    const df_audit_decl_t *d = &ctx->decls[rig->decl_idx];
    if (d->inherit && d->inherit[0]) {
        for (size_t r = 0; r < ctx->rig_count; r++) {
            if (_stricmp(ctx->rigs[r].name, d->inherit) == 0 && &ctx->rigs[r] != rig) {
                return rig_has_socket_or_joint(ctx, &ctx->rigs[r], socket_name);
            }
        }
        /* Stock parent md6Def owns stock sockets unless local */
        if (!df_audit_starts_with_ci(d->inherit, "mods/")) return 1;
    }
    return 0;
}

static int resolve_mesh_to_skel(df_audit_ctx_t *ctx, const char *mesh_ref)
{
    if (!mesh_ref || !mesh_ref[0]) return -1;
    char want_sub[260];
    normalize_asset_subpath(mesh_ref, want_sub, sizeof(want_sub));
    for (int pass = 0; pass < 2; pass++) {
        for (size_t i = 0; i < ctx->file_count; i++) {
            if (!df_audit_ends_with_ci(ctx->files[i].rel_path, ".bmd6model")) continue;
            char fsub[260];
            normalize_asset_subpath(ctx->files[i].rel_path, fsub, sizeof(fsub));
            int match = (pass == 0) ? (strcmp(fsub, want_sub) == 0) : subpath_suffix_match(fsub, want_sub);
            if (match) {
                size_t got = 0;
                const unsigned char *hdr = df_audit_peek_prefix(ctx, i, 512, &got);
                if (hdr && got >= 20 && rd_be32(hdr) == 0x2b024d4du) {
                    uint32_t sl = rd_le32(hdr + 12);
                    if (sl > 0 && 16ull + sl <= got) {
                        char skl_ref[260] = {0};
                        size_t cp = sl < sizeof(skl_ref) - 1 ? sl : sizeof(skl_ref) - 1;
                        memcpy(skl_ref, hdr + 16, cp);
                        int sidx = find_skel_by_ref(ctx, skl_ref);
                        if (sidx >= 0) return sidx;
                    }
                }
            }
        }
    }
    int sidx = find_skel_by_ref(ctx, want_sub);
    if (sidx >= 0) return sidx;
    char base_sub[260];
    strncpy_s(base_sub, sizeof(base_sub), want_sub, _TRUNCATE);
    char *se = strstr(base_sub, "_snapeditor");
    if (se) {
        *se = '\0';
        sidx = find_skel_by_ref(ctx, base_sub);
    }
    return sidx;
}

static void parse_and_audit_md6defs(df_audit_ctx_t *ctx)
{
    for (size_t di = 0; di < ctx->decl_count; di++) {
        const df_audit_decl_t *d = &ctx->decls[di];
        if (_stricmp(d->type, "md6Def") != 0) continue;

        const char *rel = ctx->files[d->file_idx].rel_path;
        size_t len = 0;
        const char *txt = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
        if (!txt) continue;

        if (ctx->rig_count == ctx->rig_cap) {
            size_t next = ctx->rig_cap ? ctx->rig_cap * 2 : 16;
            df_audit_rig_t *arr = (df_audit_rig_t *)realloc(ctx->rigs, next * sizeof(*arr));
            if (!arr) continue;
            ctx->rigs = arr;
            ctx->rig_cap = next;
        }
        df_audit_rig_t *rig = &ctx->rigs[ctx->rig_count++];
        memset(rig, 0, sizeof(*rig));
        rig->decl_idx = (int)di;
        rig->file_idx = d->file_idx;
        rig->name = df_audit_strdup(d->name);
        rig->skel_idx = -1;
        rig->is_snapeditor = (strstr(d->name, "_snapeditor") != NULL || strstr(rel, "_snapeditor") != NULL);

        /* Line scan for mesh, tag/_info parent, and anim frame events */
        int depth = 0;
        int tag_depth = -1;
        char cur_tag[64] = {0};
        int cur_tag_line = 1;
        int anim_depth = -1;
        char cur_anim_file[260] = {0};
        char cur_event_cmd[64] = {0};
        int event_depth = -1;
        int line_no = 1;

        const char *p = txt;
        while (*p) {
            const char *eol = strchr(p, '\n');
            size_t llen = eol ? (size_t)(eol - p) : strlen(p);
            char line[512];
            size_t cp = llen < sizeof(line) - 1 ? llen : sizeof(line) - 1;
            memcpy(line, p, cp);
            line[cp] = '\0';

            char *cmt = strstr(line, "//");
            if (cmt) *cmt = '\0';
            char *s = line;
            while (*s && isspace((unsigned char)*s)) s++;

            int opens = 0, closes = 0;
            int in_q = 0;
            for (const char *c = s; *c; c++) {
                if (*c == '"') in_q = !in_q;
                else if (!in_q && *c == '{') opens++;
                else if (!in_q && *c == '}') closes++;
            }

            if (*s) {
                if (_strnicmp(s, "mesh", 4) == 0 && (isspace((unsigned char)s[4]) || s[4] == '=' || s[4] == '"')) {
                    const char *q1 = strchr(s + 4, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2 && !rig->mesh_ref) {
                        rig->mesh_ref = df_audit_strndup(q1 + 1, (size_t)(q2 - (q1 + 1)));
                    }
                } else if (_strnicmp(s, "tag", 3) == 0 && (isspace((unsigned char)s[3]) || s[3] == '"') && opens > closes) {
                    const char *q1 = strchr(s + 3, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2) {
                        size_t tn = (size_t)(q2 - (q1 + 1));
                        size_t tcp = tn < sizeof(cur_tag) - 1 ? tn : sizeof(cur_tag) - 1;
                        memcpy(cur_tag, q1 + 1, tcp);
                        cur_tag[tcp] = '\0';
                        cur_tag_line = line_no;
                        tag_depth = depth + 1;
                    }
                } else if (tag_depth > 0 && _strnicmp(s, "parent", 6) == 0 &&
                           (isspace((unsigned char)s[6]) || s[6] == '=' || s[6] == '"')) {
                    const char *q1 = strchr(s + 6, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2) {
                        char pjoint[64] = {0};
                        size_t pn = (size_t)(q2 - (q1 + 1));
                        size_t pcp = pn < sizeof(pjoint) - 1 ? pn : sizeof(pjoint) - 1;
                        memcpy(pjoint, q1 + 1, pcp);
                        if (pjoint[0] == '\0' || _stricmp(pjoint, "(null)") == 0) {
                            df_diag_add_fix(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_NULL_TAG_PARENT", rel, line_no,
                                            "md6Def tag specifies empty or '(null)' parent joint (drops tag to world/legs; rewrite to 'origin').",
                                            _stricmp(pjoint, "(null)") == 0 ? "replace_substring" : NULL,
                                            rel, "\"(null)\"", "\"origin\"",
                                            "Rewrite '(null)' tag parent to 'origin'.");
                        }
                        rig_add_tag(rig, cur_tag, pjoint, cur_tag_line);
                        cur_tag[0] = '\0';
                    }
                } else if (_strnicmp(s, "anim", 4) == 0 && (isspace((unsigned char)s[4]) || s[4] == '"') && opens > closes) {
                    /* Format: anim "alias" "path/to/clip.bmd6anim" { */
                    const char *q1 = strchr(s + 4, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    const char *q3 = q2 ? strchr(q2 + 1, '"') : NULL;
                    const char *q4 = q3 ? strchr(q3 + 1, '"') : NULL;
                    cur_anim_file[0] = '\0';
                    if (q3 && q4) {
                        size_t an = (size_t)(q4 - (q3 + 1));
                        size_t acp = an < sizeof(cur_anim_file) - 1 ? an : sizeof(cur_anim_file) - 1;
                        memcpy(cur_anim_file, q3 + 1, acp);
                        cur_anim_file[acp] = '\0';
                    } else if (q1 && q2) {
                        size_t an = (size_t)(q2 - (q1 + 1));
                        size_t acp = an < sizeof(cur_anim_file) - 1 ? an : sizeof(cur_anim_file) - 1;
                        memcpy(cur_anim_file, q1 + 1, acp);
                        cur_anim_file[acp] = '\0';
                    }
                    anim_depth = depth + 1;
                } else if (anim_depth > 0 && _strnicmp(s, "animFile", 8) == 0) {
                    const char *q1 = strchr(s + 8, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2) {
                        size_t an = (size_t)(q2 - (q1 + 1));
                        size_t acp = an < sizeof(cur_anim_file) - 1 ? an : sizeof(cur_anim_file) - 1;
                        memcpy(cur_anim_file, q1 + 1, acp);
                        cur_anim_file[acp] = '\0';
                    }
                } else if (anim_depth > 0 && _strnicmp(s, "event", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"') && opens > closes) {
                    const char *q1 = strchr(s + 5, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2) {
                        size_t cn = (size_t)(q2 - (q1 + 1));
                        size_t ccp = cn < sizeof(cur_event_cmd) - 1 ? cn : sizeof(cur_event_cmd) - 1;
                        memcpy(cur_event_cmd, q1 + 1, ccp);
                        cur_event_cmd[ccp] = '\0';
                        event_depth = depth + 1;
                    }
                } else if (anim_depth > 0 && _strnicmp(s, "frame", 5) == 0 && isspace((unsigned char)s[5])) {
                    const char *fp = s + 5;
                    while (*fp && isspace((unsigned char)*fp)) fp++;
                    if (isdigit((unsigned char)*fp) || *fp == '-') {
                        char *endp = NULL;
                        long fn = strtol(fp, &endp, 10);
                        char cmd[64] = {0}, arg[128] = {0};
                        if (endp) {
                            while (*endp && (isspace((unsigned char)*endp) || *endp == '{')) endp++;
                            size_t k = 0;
                            while (endp[k] && !isspace((unsigned char)endp[k]) && endp[k] != ';' && endp[k] != '}' && k < sizeof(cmd) - 1) {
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
                        }
                        if (!cmd[0] && cur_event_cmd[0]) {
                            strncpy_s(cmd, sizeof(cmd), cur_event_cmd, _TRUNCATE);
                        }
                        rig_add_event(rig, cur_anim_file, (int)fn, line_no, cmd, arg);
                    }
                }
            }

            depth += opens - closes;
            if (tag_depth > 0 && depth < tag_depth) {
                if (cur_tag[0]) {
                    rig_add_tag(rig, cur_tag, "", cur_tag_line);
                    cur_tag[0] = '\0';
                }
                tag_depth = -1;
            }
            if (event_depth > 0 && depth < event_depth) {
                cur_event_cmd[0] = '\0';
                event_depth = -1;
            }
            if (anim_depth > 0 && depth < anim_depth) {
                cur_anim_file[0] = '\0';
                cur_event_cmd[0] = '\0';
                event_depth = -1;
                anim_depth = -1;
            }

            if (!eol) break;
            p = eol + 1;
            line_no++;
        }

        rig->skel_idx = resolve_mesh_to_skel(ctx, rig->mesh_ref);
        if (rig->skel_idx < 0 && ctx->skel_count == 1) {
            rig->skel_idx = 0;
        }

        /* Verify every _info tag parent joint exists in the resolved .bmd6skl! */
        if (rig->skel_idx >= 0) {
            const df_audit_skel_t *sk = &ctx->skels[rig->skel_idx];
            for (int t = 0; t < rig->tag_count; t++) {
                const char *pj = rig->tag_parents[t];
                if (!pj[0] || _stricmp(pj, "(null)") == 0) continue;
                int found = 0;
                for (unsigned j = 0; j < sk->nj; j++) {
                    if (_stricmp(sk->joint_names[j], pj) == 0) { found = 1; break; }
                }
                if (!found) {
                    char msg[320];
                    snprintf(msg, sizeof(msg),
                             "md6Def '%s' tag '%s' binds to missing skeleton joint '%s' in '%s'.",
                             rig->name, rig->tags[t], pj, sk->rel_path);
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_MISSING_TAG_JOINT", rel,
                                rig->tag_lines[t], msg);
                }
            }
        }

        /* Verify every frame event against .bmd6anim numFrames bounds AND frame < numFrames - 1 last_row_frame! */
        for (int e = 0; e < rig->event_count; e++) {
            const df_audit_frame_ev_t *ev = &rig->events[e];
            const df_audit_anim_t *an = find_anim_by_ref(ctx, ev->anim_ref);
            if (!an) continue;
            if (ev->frame < 0 || ev->frame >= an->num_frames) {
                char msg[320];
                snprintf(msg, sizeof(msg),
                         "md6Def '%s' frame event '%s' at frame %d is out of bounds for '%s' (numFrames = %d).",
                         rig->name, ev->cmd, ev->frame, an->rel_path, an->num_frames);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_FRAME_OUT_OF_BOUNDS", rel, ev->line, msg);
            } else if (an->num_frames >= 2 && ev->frame >= an->num_frames - 1) {
                char msg[320];
                snprintf(msg, sizeof(msg),
                         "md6Def '%s' places frame event '%s' on final frame %d of '%s' (numFrames = %d; DOOM 2016 blend-out skips last_row_frame >= numFrames - 1).",
                         rig->name, ev->cmd, ev->frame, an->rel_path, an->num_frames);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MD6_LAST_ROW_FRAME", rel, ev->line, msg);
            }
        }
    }

    /* Cross-check EVERY *_snapeditor.md6 rig against:
     * (1) its paired runtime <stem>.md6 _info sockets (catching editor-rig FX origin drops between legs!), and
     * (2) any FX tagNames referenced by entityDef / snapEditorEntityDef / weapon decls pointing at the rig!
     */
    for (size_t r = 0; r < ctx->rig_count; r++) {
        const df_audit_rig_t *se_rig = &ctx->rigs[r];
        if (!se_rig->is_snapeditor) continue;

        const char *se_rel = ctx->files[se_rig->file_idx].rel_path;
        char base_name[384];
        strncpy_s(base_name, sizeof(base_name), se_rig->name, _TRUNCATE);
        char *sub = strstr(base_name, "_snapeditor");
        if (sub) {
            memmove(sub, sub + strlen("_snapeditor"), strlen(sub + strlen("_snapeditor")) + 1);
            for (size_t pr = 0; pr < ctx->rig_count; pr++) {
                if (_stricmp(ctx->rigs[pr].name, base_name) == 0) {
                    const df_audit_rig_t *play_rig = &ctx->rigs[pr];
                    for (int t = 0; t < play_rig->tag_count; t++) {
                        if (!rig_has_socket_or_joint(ctx, se_rig, play_rig->tags[t])) {
                            char msg[320];
                            snprintf(msg, sizeof(msg),
                                     "Editor rig '%s' is missing socket tag '%s' present on gameplay rig '%s' (editor preview FX drops to origin between legs).",
                                     se_rig->name, play_rig->tags[t], play_rig->name);
                            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_SNAPEDITOR_MISSING_SOCKET",
                                        se_rel, 1, msg);
                        }
                    }
                    break;
                }
            }
        }
    }

    /* Also verify fxDecl / weaponFX tagName / tagNames closure against EVERY md6Def (gameplay & *_snapeditor.md6):
     * Pre-filter fx decls that actually declare tagName / tagNames so large mods avoid O(decls^2 * rigs) scans! */
    int *fx_with_tags = NULL;
    size_t fx_tag_count = 0;
    if (ctx->rig_count > 0 && ctx->decl_count > 0) {
        fx_with_tags = (int *)malloc(ctx->decl_count * sizeof(int));
        if (fx_with_tags) {
            for (size_t fi = 0; fi < ctx->decl_count; fi++) {
                if (_stricmp(ctx->decls[fi].type, "fx") != 0) continue;
                size_t flen = 0;
                const char *raw_fx = (const char *)df_audit_read_file(ctx, (size_t)ctx->decls[fi].file_idx, &flen);
                const char *ftxt = ctx->decls[fi].compiled_text ? ctx->decls[fi].compiled_text : raw_fx;
                if (ftxt && (strstr(ftxt, "tagName") != NULL || strstr(ftxt, "tagNames") != NULL)) {
                    fx_with_tags[fx_tag_count++] = (int)fi;
                }
            }
        }
    }

    if (fx_tag_count > 0) {
        for (size_t di = 0; di < ctx->decl_count; di++) {
            const df_audit_decl_t *ed = &ctx->decls[di];
            if (_stricmp(ed->type, "entityDef") != 0 &&
                _stricmp(ed->type, "snapEditorEntityDef") != 0 &&
                _stricmp(ed->type, "weapon") != 0) {
                continue;
            }
            size_t elen = 0;
            const char *etxt = (const char *)df_audit_read_file(ctx, (size_t)ed->file_idx, &elen);
            if (!etxt) continue;

            /* First collect which local tag-bearing FX decls this entity/weapon actually names */
            int matched_fx[64];
            int matched_fx_n = 0;
            for (size_t fk = 0; fk < fx_tag_count && matched_fx_n < 64; fk++) {
                int fi = fx_with_tags[fk];
                if (strstr(etxt, ctx->decls[fi].name) != NULL) {
                    matched_fx[matched_fx_n++] = fi;
                }
            }
            if (matched_fx_n == 0) continue;

            for (size_t r = 0; r < ctx->rig_count; r++) {
                const df_audit_rig_t *rig = &ctx->rigs[r];
                if (!strstr(etxt, rig->name)) continue;

                for (int mf = 0; mf < matched_fx_n; mf++) {
                    int fi = matched_fx[mf];
                    size_t flen = 0;
                    const char *raw_fx = (const char *)df_audit_read_file(ctx, (size_t)ctx->decls[fi].file_idx, &flen);
                    const char *ftxt = ctx->decls[fi].compiled_text ? ctx->decls[fi].compiled_text : raw_fx;
                    if (!ftxt) continue;

                    const char *scan = ftxt;
                    while ((scan = strstr(scan, "tag")) != NULL) {
                        if (_strnicmp(scan, "tagName", 7) == 0 && (isspace((unsigned char)scan[7]) || scan[7] == '=')) {
                            const char *q1 = strchr(scan + 7, '"');
                            const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                            if (q1 && q2 && (size_t)(q2 - q1) < 64) {
                                char tname[64] = {0};
                                memcpy(tname, q1 + 1, (size_t)(q2 - (q1 + 1)));
                                if (tname[0] && !rig_has_socket_or_joint(ctx, rig, tname)) {
                                    char msg[360];
                                    snprintf(msg, sizeof(msg),
                                             "FX '%s' binds to missing socket/joint '%s' on rig '%s' (referenced by '%s').",
                                             ctx->decls[fi].name, tname, rig->name, ed->name);
                                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR,
                                                rig->is_snapeditor ? "L3_SNAPEDITOR_MISSING_SOCKET" : "L3_FX_MISSING_RIG_SOCKET",
                                                ctx->files[rig->file_idx].rel_path, 1, msg);
                                }
                            }
                        } else if (_strnicmp(scan, "tagNames", 8) == 0) {
                            const char *ob = strchr(scan + 8, '{');
                            const char *cb = ob ? strchr(ob + 1, '}') : NULL;
                            if (ob && cb) {
                                const char *cur = ob + 1;
                                while (cur < cb) {
                                    const char *q1 = memchr(cur, '"', (size_t)(cb - cur));
                                    if (!q1) break;
                                    const char *q2 = memchr(q1 + 1, '"', (size_t)(cb - (q1 + 1)));
                                    if (!q2) break;
                                    if ((size_t)(q2 - (q1 + 1)) > 0 && (size_t)(q2 - (q1 + 1)) < 63) {
                                        char tname[64] = {0};
                                        memcpy(tname, q1 + 1, (size_t)(q2 - (q1 + 1)));
                                        if (!rig_has_socket_or_joint(ctx, rig, tname)) {
                                            char msg[360];
                                            snprintf(msg, sizeof(msg),
                                                     "FX '%s' tagNames entry '%s' is missing on rig '%s' (referenced by '%s').",
                                                     ctx->decls[fi].name, tname, rig->name, ed->name);
                                            df_diag_add(ctx->diags, 3, DF_SEV_ERROR,
                                                        rig->is_snapeditor ? "L3_SNAPEDITOR_MISSING_SOCKET" : "L3_FX_MISSING_RIG_SOCKET",
                                                        ctx->files[rig->file_idx].rel_path, 1, msg);
                                        }
                                    }
                                    cur = q2 + 1;
                                }
                            }
                        }
                        scan += 3;
                    }
                }
            }
        }
    }
    free(fx_with_tags);
}

/* ---------------- BIM v7 .bimage, .mega2 & Opaque Alpha-Card Hazard ---------------- */

static void mat_add_img_ref(df_audit_mat_usage_t *mu, const char *img_ref)
{
    if (!img_ref || !img_ref[0] || img_ref[0] == '_') return;
    /* Ignore normal/specular/power/smoothness maps for albedo alpha-card cutout checks;
     * caller only passes color/albedo/layer/diffuse/transmap refs here! */
    for (int i = 0; i < mu->image_ref_count; i++) {
        if (_stricmp(mu->image_refs[i], img_ref) == 0) return;
    }
    if (mu->image_ref_count == mu->image_ref_cap) {
        int next = mu->image_ref_cap ? mu->image_ref_cap * 2 : 8;
        char (*nr)[260] = (char (*)[260])realloc(mu->image_refs, (size_t)next * sizeof(*nr));
        if (!nr) return;
        mu->image_refs = nr;
        mu->image_ref_cap = next;
    }
    strncpy_s(mu->image_refs[mu->image_ref_count++], 260, img_ref, _TRUNCATE);
}

static int is_albedo_or_layer_key(const char *k, size_t kn)
{
    static const char *const k_color_keys[] = {
        "diffusemap", "transmap", "albedo", "colormap", "map", "image", "texture",
        "basecolor", "color", "layer1", "layer2", "layer3", "layer4"
    };
    for (size_t i = 0; i < sizeof(k_color_keys) / sizeof(k_color_keys[0]); i++) {
        if (strlen(k_color_keys[i]) == kn && _strnicmp(k, k_color_keys[i], kn) == 0) return 1;
    }
    return 0;
}

static int ci_has_word(const char *txt, const char *word)
{
    if (!txt || !word) return 0;
    size_t wl = strlen(word);
    for (const char *p = txt; *p; p++) {
        if (_strnicmp(p, word, wl) == 0) {
            int left_ok = (p == txt) || (!isalnum((unsigned char)p[-1]) && p[-1] != '_');
            int right_ok = (!isalnum((unsigned char)p[wl]) && p[wl] != '_');
            if (left_ok && right_ok) return 1;
        }
    }
    return 0;
}

static void index_materials_for_alpha_hazard(df_audit_ctx_t *ctx)
{
    for (size_t di = 0; di < ctx->decl_count; di++) {
        const df_audit_decl_t *d = &ctx->decls[di];
        if (_stricmp(d->type, "material") != 0) continue;

        size_t rlen = 0;
        const char *raw = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &rlen);
        const char *comp = d->compiled_text ? d->compiled_text : raw;
        if (!raw) continue;

        if (ctx->mat_count == ctx->mat_cap) {
            size_t next = ctx->mat_cap ? ctx->mat_cap * 2 : 32;
            df_audit_mat_usage_t *arr = (df_audit_mat_usage_t *)realloc(ctx->mats, next * sizeof(*arr));
            if (!arr) continue;
            ctx->mats = arr;
            ctx->mat_cap = next;
        }
        df_audit_mat_usage_t *mu = &ctx->mats[ctx->mat_count++];
        memset(mu, 0, sizeof(*mu));
        mu->decl_idx = (int)di;
        mu->file_idx = d->file_idx;
        mu->name = df_audit_strdup(d->name);

        mu->has_alphatest = ci_has_word(raw, "alphatest") || ci_has_word(comp, "alphatest") ||
                            ci_has_word(raw, "alpha_test") || ci_has_word(comp, "outsidetrans") ||
                            ci_has_word(comp, "covermap");
        mu->is_translucent = ci_has_word(raw, "translucent") || ci_has_word(comp, "translucent") ||
                             ci_has_word(raw, "blend") || ci_has_word(comp, "basicblend") ||
                             ci_has_word(comp, "distortedclouds") || ci_has_word(raw, "particle") ||
                             ci_has_word(raw, "ribbon") || ci_has_word(raw, "softsurface") ||
                             ci_has_word(raw, "distortion") || ci_has_word(comp, "hair");
        mu->is_sky = ci_has_word(raw, "sky") || ci_has_word(comp, "snapskyboxportal");

        int is_opaque_family = ci_has_word(raw, "layered") ||
                               ci_has_word(comp, "skinvmtr") ||
                               ci_has_word(comp, "skinvmtrwounds") ||
                               ci_has_word(comp, "outside") ||
                               ci_has_word(comp, "layered");
        mu->is_opaque_pass = is_opaque_family && !mu->has_alphatest && !mu->is_translucent && !mu->is_sky;

        /* Scan raw (and compiled) lines for albedo/layer image references */
        for (int pass = 0; pass < 2; pass++) {
            const char *src_txt = (pass == 0) ? raw : d->compiled_text;
            if (!src_txt) continue;
            const char *p = src_txt;
            while (*p) {
                const char *eol = strchr(p, '\n');
                size_t llen = eol ? (size_t)(eol - p) : strlen(p);
                const char *s = p;
                const char *end = p + llen;
                while (s < end && isspace((unsigned char)*s)) s++;
                const char *ks = s;
                while (s < end && (isalnum((unsigned char)*s) || *s == '_')) s++;
                size_t kn = (size_t)(s - ks);
                if (kn > 0 && is_albedo_or_layer_key(ks, kn)) {
                    while (s < end && (isspace((unsigned char)*s) || *s == '=')) s++;
                    if (s < end && *s == '"') {
                        const char *q2 = memchr(s + 1, '"', (size_t)(end - (s + 1)));
                        if (q2 && (size_t)(q2 - (s + 1)) < 255) {
                            char ref[260] = {0};
                            memcpy(ref, s + 1, (size_t)(q2 - (s + 1)));
                            mat_add_img_ref(mu, ref);
                        }
                    } else if (s < end && *s != '{' && *s != '}') {
                        /* Unquoted path token in look/material */
                        const char *vs = s;
                        while (s < end && !isspace((unsigned char)*s) && *s != ';') s++;
                        size_t vn = (size_t)(s - vs);
                        if (vn > 0 && vn < 255 && (memchr(vs, '/', vn) != NULL || memchr(vs, '.', vn) != NULL)) {
                            char ref[260] = {0};
                            memcpy(ref, vs, vn);
                            mat_add_img_ref(mu, ref);
                        }
                    }
                }
                if (!eol) break;
                p = eol + 1;
            }
        }
    }
}

static void normalize_img_key(const char *raw_path, char *out_key, size_t cap)
{
    char tmp[260];
    strncpy_s(tmp, sizeof(tmp), raw_path ? raw_path : "", _TRUNCATE);
    for (char *p = tmp; *p; p++) if (*p == '\\') *p = '/';
    df_audit_strtolower(tmp);
    char *dot = strrchr(tmp, '.');
    if (dot && (strcmp(dot, ".bimage") == 0 || strcmp(dot, ".tga") == 0 || strcmp(dot, ".png") == 0)) {
        *dot = '\0';
    }
    const char *sub = tmp;
    if (strncmp(sub, "assets/generated/image/", 23) == 0) sub += 23;
    else if (strncmp(sub, "generated/image/", 16) == 0) sub += 16;
    if (strncmp(sub, "images/", 7) == 0) sub += 7;
    if (strncmp(sub, "mods/", 5) == 0) {
        const char *s2 = strchr(sub + 5, '/');
        if (s2) sub = s2 + 1;
    }
    strncpy_s(out_key, cap, sub, _TRUNCATE);
}

static int match_bimage_to_ref(const char *bimage_rel, const char *mat_img_ref, const char *salt)
{
    char bk[260], mk[260];
    (void)salt;
    normalize_img_key(bimage_rel, bk, sizeof(bk));
    normalize_img_key(mat_img_ref, mk, sizeof(mk));
    return strcmp(bk, mk) == 0;
}

typedef struct opq_img_entry_s {
    char key[260];
    int mat_idx;
    int next;
} opq_img_entry_t;

static void audit_bimage_and_mega2(df_audit_ctx_t *ctx)
{
    index_materials_for_alpha_hazard(ctx);

    /* Build O(1) hash table of all normalized image keys referenced by opaque materials! */
    enum { OPQ_BUCKETS = 1024 };
    int *opq_buckets = (int *)malloc(OPQ_BUCKETS * sizeof(int));
    opq_img_entry_t *opq_entries = NULL;
    int opq_count = 0, opq_cap = 0;
    if (opq_buckets) {
        for (int b = 0; b < OPQ_BUCKETS; b++) opq_buckets[b] = -1;
        for (size_t m = 0; m < ctx->mat_count; m++) {
            const df_audit_mat_usage_t *mu = &ctx->mats[m];
            if (!mu->is_opaque_pass) continue;
            for (int r = 0; r < mu->image_ref_count; r++) {
                if (opq_count == opq_cap) {
                    int ncap = opq_cap ? opq_cap * 2 : 64;
                    opq_img_entry_t *ne = (opq_img_entry_t *)realloc(opq_entries, (size_t)ncap * sizeof(*ne));
                    if (!ne) break;
                    opq_entries = ne;
                    opq_cap = ncap;
                }
                opq_img_entry_t *e = &opq_entries[opq_count];
                normalize_img_key(mu->image_refs[r], e->key, sizeof(e->key));
                e->mat_idx = (int)m;
                uint32_t h = df_audit_hash_ci(e->key) & (OPQ_BUCKETS - 1);
                e->next = opq_buckets[h];
                opq_buckets[h] = opq_count++;
            }
        }
    }

    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;

        if (df_audit_ends_with_ci(rel, ".mega2")) {
            /* Memory-map .mega2 so spk_board_open validates header + tail page directory zero-copy! */
            HANDLE hf = CreateFileA(ctx->files[i].abs_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
            if (hf == INVALID_HANDLE_VALUE) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MEGA2_UNREADABLE", rel, 0,
                            "Could not open .mega2 virtual texture file.");
                continue;
            }
            LARGE_INTEGER fsz;
            if (!GetFileSizeEx(hf, &fsz) || fsz.QuadPart < (LONGLONG)SPK_HEADER_BYTES) {
                CloseHandle(hf);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MEGA2_CORRUPT", rel, 0,
                            "Truncated .mega2 virtual texture file (< 368-byte SPK header).");
                continue;
            }
            HANDLE hm = CreateFileMappingA(hf, NULL, PAGE_READONLY, 0, 0, NULL);
            const uint8_t *view = hm ? (const uint8_t *)MapViewOfFile(hm, FILE_MAP_READ, 0, 0, 0) : NULL;
            spk_board board;
            int ok = view ? spk_board_open(&board, view, (size_t)fsz.QuadPart) : 0;
            if (view) UnmapViewOfFile(view);
            if (hm) CloseHandle(hm);
            CloseHandle(hf);
            if (!ok) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_MEGA2_CORRUPT", rel, 0,
                            "Invalid .mega2 virtual texture pyramid header, cell bijection, or page table.");
            }
            continue;
        }

        if (!df_audit_ends_with_ci(rel, ".bimage")) continue;

        /* Read 62-byte BIM v7 header + mip0 header prefix via zero-syscall prefetched cache */
        size_t got = 0;
        const unsigned char *hdr = df_audit_peek_prefix(ctx, i, 62, &got);
        if (!hdr || got < 62 || rd_be32(hdr + 4) != 0x074d4942u) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BIMAGE_CORRUPT", rel, 0,
                        "Invalid or truncated BIM v7 .bimage header (expected magic 0x074d4942 at +4).");
            continue;
        }

        uint32_t tex_type = rd_be32(hdr + 8);   /* 0 = 2D, 2 = CUBIC */
        uint32_t num_levels = rd_be32(hdr + 24);
        unsigned fmt = hdr[32];
        uint32_t mip0_w = rd_be32(hdr + 42 + 8);
        uint32_t mip0_h = rd_be32(hdr + 42 + 12);
        uint32_t mip0_bytes = rd_be32(hdr + 42 + 16);

        if (num_levels == 0 || mip0_w == 0 || mip0_h == 0 || mip0_w > 16384u || mip0_h > 16384u ||
            62ull + (uint64_t)mip0_bytes > ctx->files[i].size) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BIMAGE_CORRUPT", rel, 0,
                        "BIM v7 .bimage mip-0 dimensions or byte size exceed file bounds.");
            continue;
        }

        /* O(1) lookup to check if any opaque material binds this .bimage as an albedo/layer texture */
        int bound_to_opaque_mats = 0;
        char bkey[260];
        normalize_img_key(rel, bkey, sizeof(bkey));
        if (opq_buckets) {
            uint32_t h = df_audit_hash_ci(bkey) & (OPQ_BUCKETS - 1);
            for (int ei = opq_buckets[h]; ei >= 0; ei = opq_entries[ei].next) {
                if (strcmp(opq_entries[ei].key, bkey) == 0) {
                    bound_to_opaque_mats = 1;
                    break;
                }
            }
        } else {
            for (size_t m = 0; m < ctx->mat_count && !bound_to_opaque_mats; m++) {
                const df_audit_mat_usage_t *mu = &ctx->mats[m];
                if (!mu->is_opaque_pass) continue;
                for (int r = 0; r < mu->image_ref_count; r++) {
                    if (match_bimage_to_ref(rel, mu->image_refs[r], ctx->salt)) {
                        bound_to_opaque_mats = 1;
                        break;
                    }
                }
            }
        }

        /* Only decode alpha-capable formats (2 RGBA16F, 3 RGBA8, 5 Alpha8, 6 L8A8, 10 BC1, 11 BC3, 23 BC7)
         * when bound to at least one opaque material! (BC4=24 and BC6H=22 have opaque alpha=255). */
        if (bound_to_opaque_mats && tex_type == 0 &&
            (fmt == 2 || fmt == 3 || fmt == 5 || fmt == 6 || fmt == 10 || fmt == 11 || fmt == 23)) {
            size_t flen = 0;
            const unsigned char *fbytes = df_audit_read_file(ctx, i, &flen);
            if (fbytes && flen >= 62ull + (size_t)mip0_bytes) {
                /* Decode mip-0 directly via bcn_decode (or walk to a mip <= 256x256 when huge 4K multi-mip) */
                uint32_t dec_w = mip0_w, dec_h = mip0_h, dec_bytes = mip0_bytes;
                const unsigned char *dec_src = fbytes + 62;

                if ((uint64_t)mip0_w * (uint64_t)mip0_h > 512ull * 512ull && num_levels > 1) {
                    size_t off = 42;
                    for (uint32_t lv = 0; lv < num_levels && off + 20 <= flen; lv++) {
                        uint32_t lw = rd_be32(fbytes + off + 8);
                        uint32_t lh = rd_be32(fbytes + off + 12);
                        uint32_t lb = rd_be32(fbytes + off + 16);
                        if (off + 20ull + (size_t)lb > flen || lw == 0 || lh == 0) break;
                        dec_w = lw; dec_h = lh; dec_bytes = lb;
                        dec_src = fbytes + off + 20;
                        if (lw <= 256u && lh <= 256u && lw >= 8u && lh >= 8u) break;
                        off += 20ull + (size_t)lb;
                    }
                }

                size_t rgba_sz = bcn_rgba_size(dec_w, dec_h);
                unsigned char *rgba = rgba_sz ? (unsigned char *)malloc(rgba_sz) : NULL;
                if (rgba) {
                    if (bcn_decode(fmt, dec_src, dec_bytes, dec_w, dec_h, rgba)) {
                        unsigned stride = BCN_PAD(dec_w);
                        uint64_t total_px = (uint64_t)dec_w * (uint64_t)dec_h;
                        uint64_t near_zero = 0;
                        uint64_t opaque_px = 0;
                        for (unsigned y = 0; y < dec_h; y++) {
                            const unsigned char *row = rgba + (size_t)y * (size_t)stride * 4u;
                            for (unsigned x = 0; x < dec_w; x++) {
                                unsigned a = row[x * 4u + 3u];
                                if (a < 16u) near_zero++;
                                else if (a > 240u) opaque_px++;
                            }
                        }
                        /* Opaque Alpha-Card Hazard rule:
                         * >= 5% near-zero (< 16) pixels AND >= 10% opaque (> 240) pixels! */
                        if (total_px > 0 &&
                            near_zero * 100ull >= total_px * 5ull &&
                            opaque_px * 100ull >= total_px * 10ull) {
                            double zero_pct = (double)near_zero * 100.0 / (double)total_px;
                            double opq_pct  = (double)opaque_px * 100.0 / (double)total_px;

                            for (size_t m = 0; m < ctx->mat_count; m++) {
                                const df_audit_mat_usage_t *mu = &ctx->mats[m];
                                if (!mu->is_opaque_pass) continue;
                                int uses_this = 0;
                                for (int r = 0; r < mu->image_ref_count; r++) {
                                    if (match_bimage_to_ref(rel, mu->image_refs[r], ctx->salt)) {
                                        uses_this = 1;
                                        break;
                                    }
                                }
                                if (uses_this) {
                                    const char *mat_rel = ctx->files[mu->file_idx].rel_path;
                                    char msg[384];
                                    snprintf(msg, sizeof(msg),
                                             "opaque_alpha_card_hazard: texture '%s' has %.1f%% transparent (<16) and %.1f%% opaque (>240) alpha pixels, but material '%s' renders on an opaque pass without alphatest or translucent (draws solid black cutout card borders).",
                                             rel, zero_pct, opq_pct, mu->name);
                                    df_diag_add_fix(ctx->diags, 3, DF_SEV_ERROR, "L3_OPAQUE_ALPHA_CARD_HAZARD",
                                                    mat_rel, 1, msg,
                                                    "insert_before_closing_brace", mat_rel,
                                                    "", "\talphatest 0.5\n",
                                                    "Add 'alphatest 0.5' cutout to material declaration.");
                                }
                            }
                        }
                    }
                    free(rgba);
                }
            }
        }
    }
    free(opq_entries);
    free(opq_buckets);
}

void df_audit_run_layer3_rig_img(df_audit_ctx_t *ctx)
{
    audit_model_binaries(ctx);
    parse_and_audit_md6defs(ctx);
    audit_bimage_and_mega2(ctx);
}
