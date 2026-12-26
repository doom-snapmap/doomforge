/* model_md6_anim.c -- Retail DOOM 2016 R1 .bmd6anim (MA v0x0226) compiler,
 * container inspector, and frame pose evaluator.
 *
 * Strictly enforces both R-004 offline safety invariants:
 *   1. Pads animated joint maps out of the 8 < numAnimatedJoints < 24
 *      DecodeMD6Anim SIMD stack corruption window.
 *   2. Requires numFrames >= 2 and clamps any frame event index to
 *      frame < numFrames - 1 (last_row_frame).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "model_internal.h"
#include <stdio.h>

static const uint8_t k_md6anim_magic[4] = { 0x26, 0x02, 0x41, 0x4D };

#define DF_R1_QO            0.7071067811865475244
#define DF_R1_QS            ((2.0 * DF_R1_QO) / 32767.0)
#define DF_R1_MAX_FRAMES    62u
#define DF_R1_WINDOW_BYTES  16384u
#define DF_R1_DEFAULT_FLAGS 0x041Eu

static size_t align16_sz(size_t n)
{
    return (n + 15u) & ~(size_t)15u;
}

/* ---------------- Smallest-Three Quaternion Codec ---------------- */

static void quant3_quat(const float q_in[4], uint16_t out_w[3])
{
    double q[4] = { (double)q_in[0], (double)q_in[1], (double)q_in[2], (double)q_in[3] };
    double n = sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (n > 1e-12) {
        q[0] /= n; q[1] /= n; q[2] /= n; q[3] /= n;
    } else {
        q[0] = q[1] = q[2] = 0.0; q[3] = 1.0;
    }

    int drop = 0;
    double best = fabs(q[0]);
    for (int i = 1; i < 4; ++i) {
        double a = fabs(q[i]);
        if (a > best) { best = a; drop = i; }
    }
    if (q[drop] < 0.0) {
        q[0] = -q[0]; q[1] = -q[1]; q[2] = -q[2]; q[3] = -q[3];
    }

    uint32_t index = (uint32_t)((3 - drop) & 3);
    for (uint32_t k = 0; k < 3u; ++k) {
        double c = q[(k - index) & 3u];
        int v = (int)floor((c + DF_R1_QO) / DF_R1_QS + 0.5);
        if (v < 0) v = 0;
        if (v > 0x7FFF) v = 0x7FFF;
        out_w[k] = (uint16_t)v;
    }
    out_w[0] |= (uint16_t)((index & 1u) << 15);
    out_w[1] |= (uint16_t)((index >> 1u) << 15);
}

static void dequant3_quat(uint16_t v0, uint16_t v1, uint16_t v2, float out_q[4])
{
    uint32_t index = ((uint32_t)(v0 >> 15)) | (((uint32_t)(v1 >> 15)) << 1);
    double c0 = (double)(v0 & 0x7FFFu) * DF_R1_QS - DF_R1_QO;
    double c1 = (double)(v1 & 0x7FFFu) * DF_R1_QS - DF_R1_QO;
    double c2 = (double)(v2 & 0x7FFFu) * DF_R1_QS - DF_R1_QO;
    double sq = c0 * c0 + c1 * c1 + c2 * c2;
    double largest = (1.0 - sq > 0.0) ? sqrt(1.0 - sq) : 0.0;
    double src[4] = { c0, c1, c2, largest };
    double q[4];
    for (uint32_t off = 0; off < 4u; ++off) {
        q[off] = src[(index + off) & 3u];
    }
    double norm = sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (norm <= 1e-12) norm = 1.0;
    for (int i = 0; i < 4; ++i) {
        out_q[i] = (float)(q[i] / norm);
    }
}

/* ---------------- RLE Joint-Map Codec ---------------- */

static int parse_rle_map(const uint8_t *blob, size_t blob_len, size_t offset,
                         uint8_t out_joints[256], uint32_t *out_count)
{
    *out_count = 0;
    if (offset >= blob_len) return 0;
    uint32_t total = blob[offset];
    size_t cur = offset + 1u;
    uint8_t seen[256];
    memset(seen, 0, sizeof(seen));

    uint32_t n = 0;
    while (n < total) {
        if (cur + 2u > blob_len) return 0;
        uint32_t cnt = blob[cur];
        uint32_t start = blob[cur + 1u];
        cur += 2u;
        if (cnt == 0u || cnt > 127u || n + cnt > total || start + cnt > 256u) return 0;
        for (uint32_t k = 0; k < cnt; ++k) {
            uint8_t j = (uint8_t)(start + k);
            if (seen[j]) return 0;
            seen[j] = 1u;
            out_joints[n++] = j;
        }
    }
    *out_count = n;
    return 1;
}

static void emit_rle_map(df_bytebuf_t *b, const uint8_t *joints, uint32_t count)
{
    df_bb_put_u8(b, (uint8_t)count);
    uint32_t i = 0;
    while (i < count) {
        uint32_t j = i;
        while (j + 1u < count &&
               (uint32_t)joints[j + 1u] == (uint32_t)joints[j] + 1u &&
               (j - i + 1u) < 127u) {
            j++;
        }
        df_bb_put_u8(b, (uint8_t)(j - i + 1u));
        df_bb_put_u8(b, joints[i]);
        i = j + 1u;
    }
}

/* ---------------- Container & AnimData Reader ---------------- */

typedef struct parsed_md6anim_s {
    char     skel_name[256];
    int16_t  tb[6];
    int16_t  nb[6];
    const uint8_t *blob;
    size_t   blob_len;
    uint16_t hdr[13];
    uint16_t crc;
    uint8_t  maps[8][256];
    uint32_t map_counts[8];
} parsed_md6anim_t;

static int parse_md6anim_internal(const uint8_t *data, size_t len,
                                  parsed_md6anim_t *out, df_diag_list_t *diags)
{
    memset(out, 0, sizeof(*out));
    if (!data || len < 44u || memcmp(data, k_md6anim_magic, 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_BAD_MAGIC", "", 0,
                    "Invalid .bmd6anim magic (expected 26 02 41 4D).");
        return 0;
    }
    size_t off = 12u;
    uint32_t slen = df_rd_le32(data + off);
    off += 4u;
    if (slen > 4096u || off + slen + 28u > len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_TRUNCATED", "", 0,
                    ".bmd6anim container header truncated.");
        return 0;
    }
    size_t copy_s = slen < sizeof(out->skel_name) - 1u ? slen : sizeof(out->skel_name) - 1u;
    memcpy(out->skel_name, data + off, copy_s);
    out->skel_name[copy_s] = '\0';
    off += slen;

    for (int i = 0; i < 6; ++i) { out->tb[i] = df_rd_bes16(data + off); off += 2u; }
    for (int i = 0; i < 6; ++i) { out->nb[i] = df_rd_bes16(data + off); off += 2u; }
    uint32_t total = df_rd_be32(data + off);
    off += 4u;

    if (total < 0xA4u || off + total > len || (len - (off + total)) > 4u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_BLOB_SIZE", "", 0,
                    ".bmd6anim AnimData blob size invalid or truncated.");
        return 0;
    }

    const uint8_t *blob = data + off;
    out->blob = blob;
    out->blob_len = total;

    uint32_t embedded_total = df_rd_be32(blob + 0x08u);
    if (embedded_total != total) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_BLOB_LEN_MISMATCH", "", 0,
                    ".bmd6anim AnimData embedded length mismatches outer container.");
        return 0;
    }

    for (int i = 0; i < 13; ++i) {
        out->hdr[i] = df_rd_be16(blob + 0x0Cu + (size_t)i * 2u);
    }
    uint16_t remap_count = df_rd_be16(blob + 0x90u);
    if (remap_count != 1u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_REMAP_COUNT", "", 0,
                    ".bmd6anim unsupported remap_count (expected 1).");
        return 0;
    }
    out->crc = df_rd_be16(blob + 0x92u);
    for (int m = 0; m < 8; ++m) {
        uint16_t moff = df_rd_be16(blob + 0x94u + (size_t)m * 2u);
        if (!parse_rle_map(blob, total, 0x90u + (size_t)moff, out->maps[m], &out->map_counts[m])) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_RLE_INVALID", "", 0,
                        ".bmd6anim joint remap RLE table is malformed.");
            return 0;
        }
    }

    uint16_t num_frames = out->hdr[2];
    uint16_t num_fs     = out->hdr[4];
    uint16_t fs_off_tbl = out->hdr[6];
    uint16_t const_r    = out->hdr[7];
    uint16_t const_t    = out->hdr[9];

    if (num_frames < 2u || num_fs == 0u ||
        (size_t)const_r + (size_t)out->map_counts[0] * 6u > total ||
        (size_t)const_t + (size_t)out->map_counts[2] * 12u > total ||
        (size_t)fs_off_tbl + (size_t)(num_fs + 1u) * 2u > total) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_TABLES_OOB", "", 0,
                    ".bmd6anim constant or frameset offset tables out of bounds.");
        return 0;
    }

    int prev_start = -1;
    for (uint16_t fsi = 0; fsi < num_fs; ++fsi) {
        size_t base = (size_t)df_rd_be16(blob + fs_off_tbl + (size_t)fsi * 2u) * 16u;
        if (base + 48u > total || memcmp(blob + base + 38u, "_FRAMESET_", 10u) != 0) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_FRAMESET_TAG", "", 0,
                        ".bmd6anim frameset header missing _FRAMESET_ marker.");
            return 0;
        }
        uint16_t fs_total = df_rd_be16(blob + base + 32u);
        uint16_t fs_start = df_rd_be16(blob + base + 34u);
        if (base + fs_total > total || (fsi == 0u && fs_start != 0u) || (int)fs_start <= prev_start) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_FRAMESET_BOUNDS", "", 0,
                        ".bmd6anim frameset start frames or sizes are invalid.");
            return 0;
        }
        prev_start = (int)fs_start;
    }

    return 1;
}

int df_md6anim_inspect(const uint8_t *data, size_t len, df_md6anim_info_t *out_info, df_diag_list_t *diags)
{
    if (!out_info) return 0;
    memset(out_info, 0, sizeof(*out_info));

    parsed_md6anim_t p;
    if (!parse_md6anim_internal(data, len, &p, diags)) return 0;

    snprintf(out_info->skeleton_name, sizeof(out_info->skeleton_name), "%s", p.skel_name);
    out_info->crc            = p.crc;
    out_info->flags          = p.hdr[1];
    out_info->num_frames     = p.hdr[2];
    out_info->frame_rate     = p.hdr[3];
    out_info->num_frame_sets = p.hdr[4];
    out_info->const_r_count  = p.map_counts[0];
    out_info->const_t_count  = p.map_counts[2];
    out_info->anim_r_count   = p.map_counts[4];
    out_info->anim_t_count   = p.map_counts[6];
    memcpy(out_info->trans_bounds, p.tb, sizeof(p.tb));
    for (int k = 0; k < 3; ++k) {
        out_info->start_delta[k] = df_rd_bef32(p.blob + 0x48u + (size_t)k * 4u);
        out_info->end_delta[k]   = df_rd_bef32(p.blob + 0x78u + (size_t)k * 4u);
    }
    return 1;
}

int df_md6anim_decode_frame(const uint8_t *data, size_t len, uint32_t frame,
                            uint32_t max_joints,
                            float (*out_quats)[4], float (*out_trans)[3],
                            uint8_t *out_has_rot, uint8_t *out_has_trans,
                            df_diag_list_t *diags)
{
    parsed_md6anim_t p;
    if (!parse_md6anim_internal(data, len, &p, diags)) return 0;
    if (frame >= p.hdr[2]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_FRAME_OOB", "", 0,
                    "Requested animation frame is outside [0, num_frames - 1].");
        return 0;
    }

    for (uint32_t j = 0; j < max_joints; ++j) {
        if (out_quats) {
            out_quats[j][0] = 0.0f; out_quats[j][1] = 0.0f;
            out_quats[j][2] = 0.0f; out_quats[j][3] = 1.0f;
        }
        if (out_trans) {
            out_trans[j][0] = 0.0f; out_trans[j][1] = 0.0f; out_trans[j][2] = 0.0f;
        }
        if (out_has_rot)   out_has_rot[j] = 0u;
        if (out_has_trans) out_has_trans[j] = 0u;
    }

    const uint8_t *blob = p.blob;

    /* Constant rotation tracks */
    size_t cr_off = p.hdr[7];
    for (uint32_t i = 0; i < p.map_counts[0]; ++i) {
        uint8_t jid = p.maps[0][i];
        if (jid < max_joints) {
            if (out_quats) {
                uint16_t v0 = df_rd_be16(blob + cr_off + (size_t)i * 6u + 0u);
                uint16_t v1 = df_rd_be16(blob + cr_off + (size_t)i * 6u + 2u);
                uint16_t v2 = df_rd_be16(blob + cr_off + (size_t)i * 6u + 4u);
                dequant3_quat(v0, v1, v2, out_quats[jid]);
            }
            if (out_has_rot) out_has_rot[jid] = 1u;
        }
    }

    /* Constant translation tracks */
    size_t ct_off = p.hdr[9];
    for (uint32_t i = 0; i < p.map_counts[2]; ++i) {
        uint8_t jid = p.maps[2][i];
        if (jid < max_joints) {
            if (out_trans) {
                out_trans[jid][0] = df_rd_bef32(blob + ct_off + (size_t)i * 12u + 0u);
                out_trans[jid][1] = df_rd_bef32(blob + ct_off + (size_t)i * 12u + 4u);
                out_trans[jid][2] = df_rd_bef32(blob + ct_off + (size_t)i * 12u + 8u);
            }
            if (out_has_trans) out_has_trans[jid] = 1u;
        }
    }

    /* Locate active frameset */
    uint16_t num_fs = p.hdr[4];
    uint16_t fs_off_tbl = p.hdr[6];
    uint16_t fs_idx = 0;
    for (uint16_t i = 0; i < num_fs; ++i) {
        size_t b = (size_t)df_rd_be16(blob + fs_off_tbl + (size_t)i * 2u) * 16u;
        uint16_t fstart = df_rd_be16(blob + b + 34u);
        if (fstart <= frame) fs_idx = i;
    }

    size_t base = (size_t)df_rd_be16(blob + fs_off_tbl + (size_t)fs_idx * 2u) * 16u;
    uint16_t fs_u16[19];
    for (int i = 0; i < 19; ++i) fs_u16[i] = df_rd_be16(blob + base + (size_t)i * 2u);

    uint16_t firstR = fs_u16[0], firstT = fs_u16[2];
    uint16_t rangeR = fs_u16[4], rangeS = fs_u16[5], rangeT = fs_u16[6], rangeU = fs_u16[7];
    uint16_t RBits  = fs_u16[8], SBits  = fs_u16[9], TBits  = fs_u16[10], UBits = fs_u16[11];
    uint16_t frameStart = fs_u16[17];
    uint16_t frameRange = fs_u16[18];
    uint32_t rel_frame = frame - frameStart;
    size_t rec_bytes = ((size_t)frameRange + 7u) >> 3;

    int has_next = (fs_idx + 1u < num_fs);
    size_t next_base = has_next ? ((size_t)df_rd_be16(blob + fs_off_tbl + (size_t)(fs_idx + 1u) * 2u) * 16u) : 0u;
    uint16_t next_firstR = has_next ? df_rd_be16(blob + next_base + 0u) : 0u;
    uint16_t next_firstT = has_next ? df_rd_be16(blob + next_base + 4u) : 0u;

    /* Animated Rotations (animR) */
    uint32_t ar_count = p.map_counts[4];
    if (ar_count > 0u) {
        if ((size_t)(SBits - RBits) < rec_bytes * ar_count ||
            base + firstR + (size_t)ar_count * 6u > p.blob_len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_ANIMR_TRUNC", "", 0,
                        ".bmd6anim animR bitmask or pose array truncated.");
            return 0;
        }
        size_t range_cursor = 0;
        for (uint32_t jo = 0; jo < ar_count; ++jo) {
            const uint8_t *bits = blob + base + RBits + (size_t)jo * rec_bytes;
            uint32_t key_pos[66];
            int      key_tag[66]; /* -1 = firstR, -2 = next_firstR, >=0 = range index */
            uint32_t key_n = 0;

            key_pos[key_n] = 0u;
            key_tag[key_n] = -1;
            key_n++;

            for (uint32_t pos = 1u; pos < frameRange; ++pos) {
                if (bits[pos >> 3] & (uint8_t)(0x80u >> (pos & 7u))) {
                    if (base + rangeR + (range_cursor + 1u) * 6u > base + rangeS) {
                        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_RANGER_OOB", "", 0,
                                    ".bmd6anim rangeR entries overflow rangeS boundary.");
                        return 0;
                    }
                    key_pos[key_n] = pos;
                    key_tag[key_n] = (int)range_cursor++;
                    key_n++;
                }
            }
            if (has_next && key_pos[key_n - 1u] != frameRange) {
                key_pos[key_n] = frameRange;
                key_tag[key_n] = -2;
                key_n++;
            }

            uint8_t jid = p.maps[4][jo];
            if (jid < max_joints) {
                uint32_t lo_i = 0u;
                for (uint32_t k = 0; k < key_n; ++k) {
                    if (key_pos[k] <= rel_frame) lo_i = k;
                }
                uint32_t hi_i = lo_i;
                for (uint32_t k = 0; k < key_n; ++k) {
                    if (key_pos[k] >= rel_frame) { hi_i = k; break; }
                }

                if (out_quats) {
                    int tags[2] = { key_tag[lo_i], key_tag[hi_i] };
                    float qv[2][4];
                    for (int side = 0; side < 2; ++side) {
                        size_t src_off = 0;
                        if (tags[side] == -1) src_off = base + firstR + (size_t)jo * 6u;
                        else if (tags[side] == -2) src_off = next_base + next_firstR + (size_t)jo * 6u;
                        else src_off = base + rangeR + (size_t)tags[side] * 6u;
                        dequant3_quat(df_rd_be16(blob + src_off + 0u),
                                      df_rd_be16(blob + src_off + 2u),
                                      df_rd_be16(blob + src_off + 4u),
                                      qv[side]);
                    }
                    if (key_pos[hi_i] <= key_pos[lo_i]) {
                        memcpy(out_quats[jid], qv[0], 16u);
                    } else {
                        float ratio = (float)(rel_frame - key_pos[lo_i]) / (float)(key_pos[hi_i] - key_pos[lo_i]);
                        float dot = qv[0][0] * qv[1][0] + qv[0][1] * qv[1][1] +
                                    qv[0][2] * qv[1][2] + qv[0][3] * qv[1][3];
                        if (dot < 0.0f) {
                            for (int c = 0; c < 4; ++c) qv[1][c] = -qv[1][c];
                        }
                        for (int c = 0; c < 4; ++c) {
                            out_quats[jid][c] = qv[0][c] + (qv[1][c] - qv[0][c]) * ratio;
                        }
                        df_quat_normalize(out_quats[jid]);
                    }
                }
                if (out_has_rot) out_has_rot[jid] = 1u;
            }
        }
    }

    /* Animated Translations (animT) */
    uint32_t at_count = p.map_counts[6];
    if (at_count > 0u) {
        if ((size_t)(UBits - TBits) < rec_bytes * at_count ||
            base + firstT + (size_t)at_count * 12u > p.blob_len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_ANIMT_TRUNC", "", 0,
                        ".bmd6anim animT bitmask or pose array truncated.");
            return 0;
        }
        size_t range_cursor = 0;
        for (uint32_t jo = 0; jo < at_count; ++jo) {
            const uint8_t *bits = blob + base + TBits + (size_t)jo * rec_bytes;
            uint32_t key_pos[66];
            int      key_tag[66];
            uint32_t key_n = 0;

            key_pos[key_n] = 0u;
            key_tag[key_n] = -1;
            key_n++;

            for (uint32_t pos = 1u; pos < frameRange; ++pos) {
                if (bits[pos >> 3] & (uint8_t)(0x80u >> (pos & 7u))) {
                    if (base + rangeT + (range_cursor + 1u) * 12u > base + rangeU) {
                        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_RANGET_OOB", "", 0,
                                    ".bmd6anim rangeT entries overflow rangeU boundary.");
                        return 0;
                    }
                    key_pos[key_n] = pos;
                    key_tag[key_n] = (int)range_cursor++;
                    key_n++;
                }
            }
            if (has_next && key_pos[key_n - 1u] != frameRange) {
                key_pos[key_n] = frameRange;
                key_tag[key_n] = -2;
                key_n++;
            }

            uint8_t jid = p.maps[6][jo];
            if (jid < max_joints) {
                uint32_t lo_i = 0u;
                for (uint32_t k = 0; k < key_n; ++k) {
                    if (key_pos[k] <= rel_frame) lo_i = k;
                }
                uint32_t hi_i = lo_i;
                for (uint32_t k = 0; k < key_n; ++k) {
                    if (key_pos[k] >= rel_frame) { hi_i = k; break; }
                }

                if (out_trans) {
                    int tags[2] = { key_tag[lo_i], key_tag[hi_i] };
                    float tv[2][3];
                    for (int side = 0; side < 2; ++side) {
                        size_t src_off = 0;
                        if (tags[side] == -1) src_off = base + firstT + (size_t)jo * 12u;
                        else if (tags[side] == -2) src_off = next_base + next_firstT + (size_t)jo * 12u;
                        else src_off = base + rangeT + (size_t)tags[side] * 12u;
                        tv[side][0] = df_rd_bef32(blob + src_off + 0u);
                        tv[side][1] = df_rd_bef32(blob + src_off + 4u);
                        tv[side][2] = df_rd_bef32(blob + src_off + 8u);
                    }
                    if (key_pos[hi_i] <= key_pos[lo_i]) {
                        memcpy(out_trans[jid], tv[0], 12u);
                    } else {
                        float ratio = (float)(rel_frame - key_pos[lo_i]) / (float)(key_pos[hi_i] - key_pos[lo_i]);
                        for (int c = 0; c < 3; ++c) {
                            out_trans[jid][c] = tv[0][c] + (tv[1][c] - tv[0][c]) * ratio;
                        }
                    }
                }
                if (out_has_trans) out_has_trans[jid] = 1u;
            }
        }
    }

    return 1;
}

/* ---------------- R1 Track Partitioner & Compiler ---------------- */

typedef struct r1_track_s {
    uint32_t *times;
    uint8_t  *values; /* key_count * width bytes (6 for R, 12 for T) */
    uint32_t  key_count;
    uint32_t  width;
} r1_track_t;

static uint32_t lower_bound_u32(const uint32_t *arr, uint32_t n, uint32_t target)
{
    uint32_t lo = 0u, hi = n;
    while (lo < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        if (arr[mid] < target) lo = mid + 1u;
        else hi = mid;
    }
    return lo;
}

static void eval_track_value(const r1_track_t *tr, int is_rot, uint32_t frame, uint8_t out_val[12])
{
    uint32_t i = lower_bound_u32(tr->times, tr->key_count, frame);
    if (i >= tr->key_count) {
        memcpy(out_val, tr->values + (size_t)(tr->key_count - 1u) * tr->width, tr->width);
        return;
    }
    if (tr->times[i] == frame || i == 0u) {
        memcpy(out_val, tr->values + (size_t)i * tr->width, tr->width);
        return;
    }
    float t = (float)(frame - tr->times[i - 1u]) / (float)(tr->times[i] - tr->times[i - 1u]);
    const uint8_t *va = tr->values + (size_t)(i - 1u) * tr->width;
    const uint8_t *vb = tr->values + (size_t)i * tr->width;

    if (is_rot) {
        float qa[4], qb[4], qr[4];
        dequant3_quat(df_rd_be16(va + 0), df_rd_be16(va + 2), df_rd_be16(va + 4), qa);
        dequant3_quat(df_rd_be16(vb + 0), df_rd_be16(vb + 2), df_rd_be16(vb + 4), qb);
        if (qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3] < 0.0f) {
            for (int k = 0; k < 4; ++k) qb[k] = -qb[k];
        }
        for (int k = 0; k < 4; ++k) qr[k] = qa[k] + t * (qb[k] - qa[k]);
        uint16_t qw[3];
        quant3_quat(qr, qw);
        df_wr_be16(out_val + 0, qw[0]);
        df_wr_be16(out_val + 2, qw[1]);
        df_wr_be16(out_val + 4, qw[2]);
    } else {
        for (int k = 0; k < 3; ++k) {
            float a = df_rd_bef32(va + (size_t)k * 4u);
            float b = df_rd_bef32(vb + (size_t)k * 4u);
            df_wr_bef32(out_val + (size_t)k * 4u, a + t * (b - a));
        }
    }
}

static void interior_bounds(const r1_track_t *tr, uint32_t start, uint32_t end, int is_rot,
                            uint32_t *out_f0, uint32_t *out_f1,
                            uint32_t *out_left, uint32_t *out_right,
                            uint32_t *out_l0, uint32_t *out_l1)
{
    uint32_t left  = lower_bound_u32(tr->times, tr->key_count, start + 1u);
    uint32_t right = lower_bound_u32(tr->times, tr->key_count, end);
    uint32_t f0 = 0u, f1 = 0u, l0 = 0u, l1 = 0u;

    if (is_rot && left < tr->key_count && left > 0u && tr->times[left - 1u] < start) {
        f0 = start + 1u;
        f1 = tr->times[left] < end ? tr->times[left] : end;
        if (f1 < f0) f1 = f0;
    }
    if (is_rot && right < tr->key_count && right > 0u && tr->times[right] > end) {
        l0 = start + 1u;
        if (tr->times[right - 1u] + 1u > l0) l0 = tr->times[right - 1u] + 1u;
        if (f1 > l0) l0 = f1;
        l1 = end;
        if (l1 < l0) l1 = l0;
    }
    *out_f0 = f0; *out_f1 = f1;
    *out_left = left; *out_right = right;
    *out_l0 = l0; *out_l1 = l1;
}

static size_t estimate_frameset_window(const r1_track_t *r_tracks, uint32_t nr,
                                       const r1_track_t *t_tracks, uint32_t nt,
                                       uint32_t start, uint32_t span)
{
    uint32_t end = start + span;
    size_t r_keys = 0, t_keys = 0;
    for (uint32_t i = 0; i < nr; ++i) {
        uint32_t f0, f1, left, right, l0, l1;
        interior_bounds(&r_tracks[i], start, end, 1, &f0, &f1, &left, &right, &l0, &l1);
        r_keys += (size_t)(f1 - f0) + (size_t)(right - left) + (size_t)(l1 - l0);
    }
    for (uint32_t i = 0; i < nt; ++i) {
        uint32_t f0, f1, left, right, l0, l1;
        interior_bounds(&t_tracks[i], start, end, 0, &f0, &f1, &left, &right, &l0, &l1);
        t_keys += (size_t)(f1 - f0) + (size_t)(right - left) + (size_t)(l1 - l0);
    }
    size_t poses = align16_sz((size_t)nr * 6u) + align16_sz((size_t)nt * 12u);
    size_t keys  = align16_sz(r_keys * 6u) + align16_sz(t_keys * 12u);
    size_t rec   = ((size_t)span + 7u) >> 3;
    size_t masks = align16_sz((size_t)nr * rec) + align16_sz((size_t)nt * rec);
    return 112u + 2u * poses + keys + masks;
}

static int build_frameset_block(const r1_track_t *r_tracks, uint32_t nr,
                                const r1_track_t *t_tracks, uint32_t nt,
                                uint32_t start, uint32_t span,
                                df_bytebuf_t *out_blk)
{
    df_bytebuf_t parts[12];
    for (int i = 0; i < 12; ++i) df_bb_init(&parts[i]);

    size_t record = ((size_t)span + 7u) >> 3;
    uint8_t masks[16];
    uint8_t val_buf[12];

    for (int ch = 0; ch < 4; ++ch) {
        const r1_track_t *grp = (ch == 0) ? r_tracks : ((ch == 2) ? t_tracks : NULL);
        uint32_t gcount = (ch == 0) ? nr : ((ch == 2) ? nt : 0u);
        int is_rot = (ch == 0);

        for (uint32_t gi = 0; gi < gcount; ++gi) {
            const r1_track_t *tr = &grp[gi];
            eval_track_value(tr, is_rot, start, val_buf);
            df_bb_put(&parts[ch], val_buf, tr->width);

            memset(masks, 0, sizeof(masks));
            uint32_t f0, f1, left, right, l0, l1;
            interior_bounds(tr, start, start + span, is_rot, &f0, &f1, &left, &right, &l0, &l1);

            for (uint32_t f = f0; f < f1; ++f) {
                uint32_t rel = f - start;
                masks[rel >> 3] |= (uint8_t)(0x80u >> (rel & 7u));
                eval_track_value(tr, is_rot, f, val_buf);
                df_bb_put(&parts[4 + ch], val_buf, tr->width);
            }
            for (uint32_t k = left; k < right; ++k) {
                uint32_t rel = tr->times[k] - start;
                masks[rel >> 3] |= (uint8_t)(0x80u >> (rel & 7u));
                df_bb_put(&parts[4 + ch], tr->values + (size_t)k * tr->width, tr->width);
            }
            for (uint32_t f = l0; f < l1; ++f) {
                uint32_t rel = f - start;
                masks[rel >> 3] |= (uint8_t)(0x80u >> (rel & 7u));
                eval_track_value(tr, is_rot, f, val_buf);
                df_bb_put(&parts[4 + ch], val_buf, tr->width);
            }
            df_bb_put(&parts[8 + ch], masks, record);
        }
    }

    df_bb_init(out_blk);
    df_bb_put_zeros(out_blk, 48u);

    uint16_t positions[12];
    for (int i = 0; i < 12; ++i) {
        if (out_blk->len > 0xFFFFu) {
            for (int k = 0; k < 12; ++k) df_bb_free(&parts[k]);
            df_bb_free(out_blk);
            return 0;
        }
        positions[i] = (uint16_t)out_blk->len;
        df_bb_put(out_blk, parts[i].data, parts[i].len);
        if (i < 8) {
            size_t pad = align16_sz(out_blk->len) - out_blk->len;
            df_bb_put_zeros(out_blk, pad);
        }
        df_bb_free(&parts[i]);
    }

    size_t target_len = align16_sz(out_blk->len + 7u);
    df_bb_put_zeros(out_blk, target_len - out_blk->len);
    if (out_blk->failed || out_blk->len > 0xFFFFu) {
        df_bb_free(out_blk);
        return 0;
    }

    uint16_t hdr19[19];
    for (int i = 0; i < 12; ++i) hdr19[i] = positions[i];
    for (int i = 0; i < 4; ++i)  hdr19[12 + i] = positions[i];
    hdr19[16] = (uint16_t)out_blk->len;
    hdr19[17] = (uint16_t)start;
    hdr19[18] = (uint16_t)span;

    for (int i = 0; i < 19; ++i) {
        df_wr_be16(out_blk->data + (size_t)i * 2u, hdr19[i]);
    }
    memcpy(out_blk->data + 38u, "_FRAMESET_", 10u);
    return 1;
}

static int compile_r1_md6anim(const char *skel_logical_path,
                              uint16_t skel_crc,
                              uint32_t joint_count,
                              uint32_t num_frames,
                              uint32_t fps,
                              float (*rot_samples)[4],   /* joint_count * num_frames */
                              float (*trans_samples)[3], /* joint_count * num_frames */
                              const uint8_t *joint_active,
                              uint8_t **out_bytes,
                              size_t *out_len,
                              df_diag_list_t *diags)
{
    if (num_frames < 2u || num_frames > 4096u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_NUM_FRAMES", "", 0,
                    "DOOM 2016 R1 .bmd6anim requires 2 <= num_frames <= 4096.");
        return 0;
    }
    if (joint_count == 0u || joint_count > DF_MD6_MAX_PLAYBACK_JOINTS) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_JOINT_COUNT", "", 0,
                    "Rig joint count outside valid DOOM 2016 R1 range (1..248).");
        return 0;
    }
    if (joint_count > 8u && joint_count < 24u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_R004_SKEL_WINDOW", "", 0,
                    "Target skeleton joint count lies in R-004 DecodeMD6Anim SIMD crash window (8 < nj < 24).");
        return 0;
    }
    if (fps < 1u) fps = 30u;
    if (fps > 240u) fps = 240u;

    /* Pre-quantize rotations across all joints * frames */
    uint16_t (*qwords)[3] = (uint16_t (*)[3])calloc((size_t)joint_count * num_frames, sizeof(*qwords));
    uint8_t *r_mode = (uint8_t *)calloc(joint_count, 1u); /* 0=none, 1=const, 2=anim */
    uint8_t *t_mode = (uint8_t *)calloc(joint_count, 1u);

    for (uint32_t j = 0; j < joint_count; ++j) {
        if (!joint_active[j] && j != 0u) continue;
        int r_varies = 0;
        int t_varies = 0;
        for (uint32_t f = 0; f < num_frames; ++f) {
            size_t idx = (size_t)j * num_frames + f;
            quant3_quat(rot_samples[idx], qwords[idx]);
            if (f > 0u) {
                size_t idx0 = (size_t)j * num_frames;
                if (qwords[idx][0] != qwords[idx0][0] ||
                    qwords[idx][1] != qwords[idx0][1] ||
                    qwords[idx][2] != qwords[idx0][2]) {
                    r_varies = 1;
                }
                if (fabsf(trans_samples[idx][0] - trans_samples[idx0][0]) > 1e-5f ||
                    fabsf(trans_samples[idx][1] - trans_samples[idx0][1]) > 1e-5f ||
                    fabsf(trans_samples[idx][2] - trans_samples[idx0][2]) > 1e-5f) {
                    t_varies = 1;
                }
            }
        }
        r_mode[j] = r_varies ? 2u : 1u;
        t_mode[j] = t_varies ? 2u : 1u;
    }

    /* R-004 Invariant: Never emit 8 < numAnimatedJoints < 24 in animR or animT!
     * Promote stationary skeleton joints from const -> anim up to 24 joints.
     */
    uint32_t anim_r_cnt = 0, anim_t_cnt = 0;
    for (uint32_t j = 0; j < joint_count; ++j) {
        if (r_mode[j] == 2u) anim_r_cnt++;
        if (t_mode[j] == 2u) anim_t_cnt++;
    }
    if (anim_r_cnt > 8u && anim_r_cnt < 24u) {
        for (uint32_t j = 0; j < joint_count && anim_r_cnt < 24u; ++j) {
            if (r_mode[j] != 2u) {
                if (r_mode[j] == 0u) {
                    const float id_q[4] = { 0.0f, 0.0f, 0.0f, 1.0f };
                    for (uint32_t f = 0; f < num_frames; ++f) {
                        quant3_quat(id_q, qwords[(size_t)j * num_frames + f]);
                    }
                }
                r_mode[j] = 2u;
                anim_r_cnt++;
            }
        }
    }
    if (anim_t_cnt > 8u && anim_t_cnt < 24u) {
        for (uint32_t j = 0; j < joint_count && anim_t_cnt < 24u; ++j) {
            if (t_mode[j] != 2u) {
                t_mode[j] = 2u;
                anim_t_cnt++;
            }
        }
    }

    uint8_t const_r_j[256], const_t_j[256], anim_r_j[256], anim_t_j[256];
    uint32_t n_cr = 0, n_ct = 0, n_ar = 0, n_at = 0;
    for (uint32_t j = 0; j < joint_count; ++j) {
        if (r_mode[j] == 1u) const_r_j[n_cr++] = (uint8_t)j;
        else if (r_mode[j] == 2u) anim_r_j[n_ar++] = (uint8_t)j;
        if (t_mode[j] == 1u) const_t_j[n_ct++] = (uint8_t)j;
        else if (t_mode[j] == 2u) anim_t_j[n_at++] = (uint8_t)j;
    }

    /* Root motion startDelta & endDelta from joint 0 translation */
    float sx = trans_samples[0][0], sy = trans_samples[0][1], sz = trans_samples[0][2];
    float ex = trans_samples[num_frames - 1u][0];
    float ey = trans_samples[num_frames - 1u][1];
    float ez = trans_samples[num_frames - 1u][2];

    /* Build remap RLE block starting at 0x90 */
    const uint8_t *map_ptrs[8] = {
        const_r_j, NULL, const_t_j, NULL,
        anim_r_j,  NULL, anim_t_j,  NULL
    };
    uint32_t map_lens[8] = { n_cr, 0u, n_ct, 0u, n_ar, 0u, n_at, 0u };

    df_bytebuf_t rle_tables;
    df_bb_init(&rle_tables);
    uint16_t rle_offs[8];
    for (int m = 0; m < 8; ++m) {
        rle_offs[m] = (uint16_t)(20u + rle_tables.len);
        emit_rle_map(&rle_tables, map_ptrs[m], map_lens[m]);
    }

    df_bytebuf_t remap_blk;
    df_bb_init(&remap_blk);
    df_bb_put_be16(&remap_blk, 1u);
    df_bb_put_be16(&remap_blk, skel_crc);
    for (int m = 0; m < 8; ++m) df_bb_put_be16(&remap_blk, rle_offs[m]);
    df_bb_put(&remap_blk, rle_tables.data, rle_tables.len);
    df_bb_free(&rle_tables);
    size_t remap_pad = align16_sz(0x90u + remap_blk.len) - (0x90u + remap_blk.len);
    df_bb_put_zeros(&remap_blk, remap_pad);

    /* Constant R and T value arrays (16-byte aligned) */
    df_bytebuf_t cr_bytes, ct_bytes;
    df_bb_init(&cr_bytes);
    df_bb_init(&ct_bytes);
    for (uint32_t i = 0; i < n_cr; ++i) {
        uint32_t j = const_r_j[i];
        df_bb_put_be16(&cr_bytes, qwords[(size_t)j * num_frames][0]);
        df_bb_put_be16(&cr_bytes, qwords[(size_t)j * num_frames][1]);
        df_bb_put_be16(&cr_bytes, qwords[(size_t)j * num_frames][2]);
    }
    df_bb_put_zeros(&cr_bytes, align16_sz(cr_bytes.len) - cr_bytes.len);

    for (uint32_t i = 0; i < n_ct; ++i) {
        uint32_t j = const_t_j[i];
        df_bb_put_bef32(&ct_bytes, trans_samples[(size_t)j * num_frames][0]);
        df_bb_put_bef32(&ct_bytes, trans_samples[(size_t)j * num_frames][1]);
        df_bb_put_bef32(&ct_bytes, trans_samples[(size_t)j * num_frames][2]);
    }
    df_bb_put_zeros(&ct_bytes, align16_sz(ct_bytes.len) - ct_bytes.len);

    /* Build sparse keyframe tracks for animR and animT */
    r1_track_t *r_tracks = (r1_track_t *)calloc(n_ar ? n_ar : 1u, sizeof(r1_track_t));
    r1_track_t *t_tracks = (r1_track_t *)calloc(n_at ? n_at : 1u, sizeof(r1_track_t));

    for (uint32_t i = 0; i < n_ar; ++i) {
        uint32_t j = anim_r_j[i];
        r_tracks[i].times  = (uint32_t *)malloc((size_t)num_frames * sizeof(uint32_t));
        r_tracks[i].values = (uint8_t *)malloc((size_t)num_frames * 6u);
        r_tracks[i].width  = 6u;
        uint32_t kc = 0;
        for (uint32_t f = 0; f < num_frames; ++f) {
            int keep = (f == 0u);
            if (!keep) {
                const uint16_t *here   = qwords[(size_t)j * num_frames + f];
                const uint16_t *before = qwords[(size_t)j * num_frames + f - 1u];
                const uint16_t *after  = (f + 1u < num_frames) ? qwords[(size_t)j * num_frames + f + 1u] : here;
                if (memcmp(here, before, 6u) != 0 || memcmp(here, after, 6u) != 0) keep = 1;
            }
            if (keep) {
                r_tracks[i].times[kc] = f;
                df_wr_be16(r_tracks[i].values + (size_t)kc * 6u + 0u, qwords[(size_t)j * num_frames + f][0]);
                df_wr_be16(r_tracks[i].values + (size_t)kc * 6u + 2u, qwords[(size_t)j * num_frames + f][1]);
                df_wr_be16(r_tracks[i].values + (size_t)kc * 6u + 4u, qwords[(size_t)j * num_frames + f][2]);
                kc++;
            }
        }
        r_tracks[i].key_count = kc;
    }

    for (uint32_t i = 0; i < n_at; ++i) {
        uint32_t j = anim_t_j[i];
        t_tracks[i].times  = (uint32_t *)malloc((size_t)num_frames * sizeof(uint32_t));
        t_tracks[i].values = (uint8_t *)malloc((size_t)num_frames * 12u);
        t_tracks[i].width  = 12u;
        uint32_t kc = 0;
        for (uint32_t f = 0; f < num_frames; ++f) {
            int keep = (f == 0u);
            if (!keep) {
                const float *here   = trans_samples[(size_t)j * num_frames + f];
                const float *before = trans_samples[(size_t)j * num_frames + f - 1u];
                const float *after  = (f + 1u < num_frames) ? trans_samples[(size_t)j * num_frames + f + 1u] : here;
                if (memcmp(here, before, 12u) != 0 || memcmp(here, after, 12u) != 0) keep = 1;
            }
            if (keep) {
                t_tracks[i].times[kc] = f;
                df_wr_bef32(t_tracks[i].values + (size_t)kc * 12u + 0u, trans_samples[(size_t)j * num_frames + f][0]);
                df_wr_bef32(t_tracks[i].values + (size_t)kc * 12u + 4u, trans_samples[(size_t)j * num_frames + f][1]);
                df_wr_bef32(t_tracks[i].values + (size_t)kc * 12u + 8u, trans_samples[(size_t)j * num_frames + f][2]);
                kc++;
            }
        }
        t_tracks[i].key_count = kc;
    }

    /* Partition into <= 16 KiB frameset windows */
    uint32_t edge_starts[256], edge_spans[256];
    df_bytebuf_t blocks[256];
    uint32_t block_count = 0;
    int part_ok = 1;

    uint32_t start = 0;
    while (start < num_frames) {
        if (block_count >= 256u) { part_ok = 0; break; }
        uint32_t maximum = (start < num_frames - 1u)
            ? ((num_frames - 1u - start < DF_R1_MAX_FRAMES) ? (num_frames - 1u - start) : DF_R1_MAX_FRAMES)
            : 1u;
        uint32_t lo = 1u, hi = maximum;
        while (lo < hi) {
            uint32_t mid = (lo + hi + 1u) >> 1;
            if (estimate_frameset_window(r_tracks, n_ar, t_tracks, n_at, start, mid) <= DF_R1_WINDOW_BYTES) lo = mid;
            else hi = mid - 1u;
        }
        if (estimate_frameset_window(r_tracks, n_ar, t_tracks, n_at, start, lo) > DF_R1_WINDOW_BYTES) {
            part_ok = 0;
            break;
        }
        if (!build_frameset_block(r_tracks, n_ar, t_tracks, n_at, start, lo, &blocks[block_count])) {
            part_ok = 0;
            break;
        }
        edge_starts[block_count] = start;
        edge_spans[block_count] = lo;
        block_count++;
        start += lo;
    }

    for (uint32_t i = 0; i < n_ar; ++i) { free(r_tracks[i].times); free(r_tracks[i].values); }
    for (uint32_t i = 0; i < n_at; ++i) { free(t_tracks[i].times); free(t_tracks[i].values); }
    free(r_tracks);
    free(t_tracks);
    free(qwords);
    free(r_mode);
    free(t_mode);

    if (!part_ok || block_count == 0u) {
        for (uint32_t i = 0; i < block_count; ++i) df_bb_free(&blocks[i]);
        df_bb_free(&remap_blk);
        df_bb_free(&cr_bytes);
        df_bb_free(&ct_bytes);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_WINDOW_OVERFLOW", "", 0,
                    "Animation exceeds DOOM 2016 R1 16 KiB interpolation window or 256 framesets.");
        return 0;
    }

    /* Frame-to-frameset lookup table */
    df_bytebuf_t fs_tbl;
    df_bb_init(&fs_tbl);
    for (uint32_t i = 0; i < block_count; ++i) {
        for (uint32_t s = 0; s < edge_spans[i]; ++s) df_bb_put_u8(&fs_tbl, (uint8_t)i);
    }
    df_bb_put_zeros(&fs_tbl, align16_sz(fs_tbl.len) - fs_tbl.len);

    size_t const_r_off = 0x90u + remap_blk.len;
    size_t const_s_off = const_r_off + cr_bytes.len;
    size_t const_t_off = const_s_off;
    size_t const_u_off = const_t_off + ct_bytes.len;
    size_t set_tbl_off = const_u_off;
    size_t off_tbl_off = set_tbl_off + fs_tbl.len;
    size_t tbl_end     = off_tbl_off + 2u * ((size_t)block_count + 1u);
    size_t first_block = align16_sz(tbl_end);

    uint32_t entries[257];
    entries[0] = (uint32_t)(first_block / 16u);
    for (uint32_t i = 0; i < block_count; ++i) {
        if (i + 1u < block_count) {
            for (int c = 0; c < 4; ++c) {
                uint16_t nf = df_rd_be16(blocks[i + 1u].data + (size_t)c * 2u);
                df_wr_be16(blocks[i].data + 24u + (size_t)c * 2u, (uint16_t)(blocks[i].len + nf));
            }
        }
        entries[i + 1u] = entries[i] + (uint32_t)(blocks[i].len / 16u);
    }

    if (entries[block_count] > 0xFFFFu || first_block > 0xFFFFu) {
        for (uint32_t i = 0; i < block_count; ++i) df_bb_free(&blocks[i]);
        df_bb_free(&remap_blk);
        df_bb_free(&cr_bytes);
        df_bb_free(&ct_bytes);
        df_bb_free(&fs_tbl);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_OFFSET_OVERFLOW", "", 0,
                    "Animation exceeds R1 16-bit frameset address range.");
        return 0;
    }

    uint16_t next_size = df_rd_be16(blocks[0].data + 8u);

    df_bytebuf_t blob;
    df_bb_init(&blob);
    df_bb_put_zeros(&blob, 8u);
    df_bb_put_be32(&blob, 0u); /* patched with blob.len below */
    df_bb_put_be16(&blob, (uint16_t)first_block);
    df_bb_put_be16(&blob, DF_R1_DEFAULT_FLAGS);
    df_bb_put_be16(&blob, (uint16_t)num_frames);
    df_bb_put_be16(&blob, (uint16_t)fps);
    df_bb_put_be16(&blob, (uint16_t)block_count);
    df_bb_put_be16(&blob, (uint16_t)set_tbl_off);
    df_bb_put_be16(&blob, (uint16_t)off_tbl_off);
    df_bb_put_be16(&blob, (uint16_t)const_r_off);
    df_bb_put_be16(&blob, (uint16_t)const_s_off);
    df_bb_put_be16(&blob, (uint16_t)const_t_off);
    df_bb_put_be16(&blob, (uint16_t)const_u_off);
    df_bb_put_be16(&blob, next_size);
    df_bb_put_be16(&blob, 0u);
    df_bb_put_zeros(&blob, 2u);

    /* startDelta (12 BE floats) & endDelta (12 BE floats) */
    const float sd[12] = { 0.0f, 0.0f, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, sx, sy, sz, 0.0f };
    const float ed[12] = { 0.0f, 0.0f, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, ex - sx, ey - sy, ez - sz, 0.0f };
    for (int i = 0; i < 12; ++i) df_bb_put_bef32(&blob, sd[i]);
    for (int i = 0; i < 12; ++i) df_bb_put_bef32(&blob, ed[i]);
    df_bb_put_zeros(&blob, 8u);

    df_bb_put(&blob, remap_blk.data, remap_blk.len);
    df_bb_put(&blob, cr_bytes.data, cr_bytes.len);
    df_bb_put(&blob, ct_bytes.data, ct_bytes.len);
    df_bb_put(&blob, fs_tbl.data, fs_tbl.len);
    for (uint32_t i = 0; i <= block_count; ++i) df_bb_put_be16(&blob, (uint16_t)entries[i]);
    if (blob.len < first_block) df_bb_put_zeros(&blob, first_block - blob.len);
    for (uint32_t i = 0; i < block_count; ++i) {
        df_bb_put(&blob, blocks[i].data, blocks[i].len);
        df_bb_free(&blocks[i]);
    }
    df_bb_free(&remap_blk);
    df_bb_free(&cr_bytes);
    df_bb_free(&ct_bytes);
    df_bb_free(&fs_tbl);

    if (blob.failed) {
        df_bb_free(&blob);
        return 0;
    }
    df_wr_be32(blob.data + 8u, (uint32_t)blob.len);

    /* Outer MA v0x0226 container */
    int min_x = (int)floorf((sx < ex ? sx : ex) - 32.0f);
    int max_x = (int)ceilf((sx > ex ? sx : ex) + 32.0f);
    int min_y = (int)floorf((sy < ey ? sy : ey) - 32.0f);
    int max_y = (int)ceilf((sy > ey ? sy : ey) + 32.0f);
    int min_z = (int)floorf((sz < ez ? sz : ez) - 2.0f);
    int max_z = (int)ceilf((sz > ez ? sz : ez) + 92.0f);
    int b6[6] = { min_x, min_y, min_z, max_x, max_y, max_z };
    int16_t bounds16[6];
    for (int i = 0; i < 6; ++i) {
        int v = b6[i];
        if (v < -32767) v = -32767;
        if (v >  32767) v =  32767;
        bounds16[i] = (int16_t)v;
    }

    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put(&out, k_md6anim_magic, 4u);
    df_bb_put_be32(&out, 0u);
    df_bb_put_be32(&out, 0u);
    df_bb_put_idstr(&out, skel_logical_path);
    for (int i = 0; i < 6; ++i) df_bb_put_be16(&out, (uint16_t)bounds16[i]);
    for (int i = 0; i < 6; ++i) df_bb_put_be16(&out, (uint16_t)bounds16[i]);
    df_bb_put_be32(&out, (uint32_t)blob.len);
    df_bb_put(&out, blob.data, blob.len);
    df_bb_free(&blob);

    if (out.failed) {
        df_bb_free(&out);
        return 0;
    }

    /* Self-verification: inspect header + decode first and last frame */
    df_md6anim_info_t info;
    if (!df_md6anim_inspect(out.data, out.len, &info, diags) ||
        (info.anim_r_count > 8u && info.anim_r_count < 24u) ||
        (info.anim_t_count > 8u && info.anim_t_count < 24u) ||
        !df_md6anim_decode_frame(out.data, out.len, 0u, 256u, NULL, NULL, NULL, NULL, diags) ||
        !df_md6anim_decode_frame(out.data, out.len, num_frames - 1u, 256u, NULL, NULL, NULL, NULL, diags)) {
        df_bb_free(&out);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6ANIM_VERIFY_FAILED", "", 0,
                    "Cooked .bmd6anim failed readback verification.");
        return 0;
    }

    *out_bytes = out.data;
    *out_len = out.len;
    return 1;
}

/* ---------------- Scene Animation Sampler ---------------- */

static void sample_vec3_keys(const df_scene_key_vec3_t *keys, uint32_t count, double t, float out_v[3])
{
    if (count == 1u || t <= keys[0].time) {
        memcpy(out_v, keys[0].v, 12u);
        return;
    }
    if (t >= keys[count - 1u].time) {
        memcpy(out_v, keys[count - 1u].v, 12u);
        return;
    }
    uint32_t lo = 0u, hi = count - 1u;
    while (lo + 1u < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        if (keys[mid].time <= t) lo = mid;
        else hi = mid;
    }
    double span = keys[hi].time - keys[lo].time;
    float alpha = (span > 1e-12) ? (float)((t - keys[lo].time) / span) : 0.0f;
    for (int k = 0; k < 3; ++k) {
        out_v[k] = keys[lo].v[k] + (keys[hi].v[k] - keys[lo].v[k]) * alpha;
    }
}

static void sample_quat_keys(const df_scene_key_quat_t *keys, uint32_t count, double t, float out_q[4])
{
    if (count == 1u || t <= keys[0].time) {
        memcpy(out_q, keys[0].q, 16u);
        return;
    }
    if (t >= keys[count - 1u].time) {
        memcpy(out_q, keys[count - 1u].q, 16u);
        return;
    }
    uint32_t lo = 0u, hi = count - 1u;
    while (lo + 1u < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        if (keys[mid].time <= t) lo = mid;
        else hi = mid;
    }
    double span = keys[hi].time - keys[lo].time;
    float alpha = (span > 1e-12) ? (float)((t - keys[lo].time) / span) : 0.0f;
    df_quat_slerp(keys[lo].q, keys[hi].q, alpha, out_q);
}

static void decompose_node_local(const float m[16], float out_t[3], float out_q[4], float out_s[3])
{
    out_t[0] = m[3];
    out_t[1] = m[7];
    out_t[2] = m[11];

    float r[16];
    memcpy(r, m, sizeof(r));
    for (int col = 0; col < 3; ++col) {
        float cx = r[0 * 4 + col], cy = r[1 * 4 + col], cz = r[2 * 4 + col];
        float cl = sqrtf(cx * cx + cy * cy + cz * cz);
        out_s[col] = (cl > 1e-8f) ? cl : 1.0f;
        if (cl > 1e-8f) {
            r[0 * 4 + col] /= cl;
            r[1 * 4 + col] /= cl;
            r[2 * 4 + col] /= cl;
        }
    }
    df_quat_from_mat4(r, out_q);
}

static void eval_scene_node_world_recursive(const df_scene_t *scene,
                                            uint32_t ni,
                                            const int *node_to_chan,
                                            const df_scene_anim_clip_t *clip,
                                            double t_sec,
                                            float (*world_out)[16],
                                            uint8_t *done)
{
    if (done[ni]) return;
    done[ni] = 1u;

    if (ni == 0u || scene->nodes[ni].parent < 0) {
        memcpy(world_out[ni], scene->nodes[ni].world_mat, sizeof(world_out[ni]));
        return;
    }

    uint32_t par = (uint32_t)scene->nodes[ni].parent;
    eval_scene_node_world_recursive(scene, par, node_to_chan, clip, t_sec, world_out, done);

    float loc[16];
    int ci = node_to_chan[ni];
    if (ci >= 0) {
        const df_scene_anim_channel_t *ch = &clip->channels[ci];
        float tr[3], qr[4], sc[3];
        decompose_node_local(scene->nodes[ni].local_mat, tr, qr, sc);
        if (ch->pos_count > 0u)   sample_vec3_keys(ch->pos_keys, ch->pos_count, t_sec, tr);
        if (ch->rot_count > 0u)   sample_quat_keys(ch->rot_keys, ch->rot_count, t_sec, qr);
        if (ch->scale_count > 0u) sample_vec3_keys(ch->scale_keys, ch->scale_count, t_sec, sc);
        df_mat4_from_trs(tr, qr, sc, loc);
    } else {
        memcpy(loc, scene->nodes[ni].local_mat, sizeof(loc));
    }

    df_mat4_mul(world_out[par], loc, world_out[ni]);
}

int df_cook_anim_md6(const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->input_path || !req->output_path) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6ANIM_BAD_REQ", "", 0,
                    "df_cook_anim_md6 requires input_path and output_path.");
        return 0;
    }

    float scale = (req->scale > 0.0f) ? req->scale : 1.0f;
    df_scene_load_opts_t lopts;
    memset(&lopts, 0, sizeof(lopts));
    lopts.scale = scale;
    lopts.z_up = 0;

    df_scene_t scene;
    if (!df_scene_load(req->input_path, &lopts, &scene, diags)) {
        return 0;
    }
    if (scene.clip_count == 0u) {
        df_scene_free(&scene);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6ANIM_NO_CLIPS", req->input_path, 0,
                    "Input scene contains no animation clips.");
        return 0;
    }

    /* Optional target .bmd6skl file on disk */
    df_md6skl_parsed_t target_skl;
    memset(&target_skl, 0, sizeof(target_skl));
    int has_target_skl = 0;
    if (req->skeleton_path && req->skeleton_path[0]) {
        uint8_t *skl_raw = NULL;
        size_t skl_len = 0;
        if (df_model_read_file(req->skeleton_path, &skl_raw, &skl_len)) {
            if (!df_md6skl_parse(skl_raw, skl_len, &target_skl, diags)) {
                free(skl_raw);
                df_scene_free(&scene);
                return 0;
            }
            free(skl_raw);
            has_target_skl = 1;
        }
    }

    df_built_rig_t rig;
    if (!df_md6_build_rig_from_scene(&scene, scale, has_target_skl ? &target_skl : NULL, &rig, diags)) {
        if (has_target_skl) df_md6skl_free(&target_skl);
        df_scene_free(&scene);
        return 0;
    }
    if (has_target_skl) df_md6skl_free(&target_skl);

    char skel_logical[256];
    if (req->skeleton_path && req->skeleton_path[0]) {
        if (!has_target_skl && strstr(req->skeleton_path, ".md6skl") != NULL) {
            snprintf(skel_logical, sizeof(skel_logical), "%s", req->skeleton_path);
        } else {
            df_model_derive_skel_logical_path(req->skeleton_path, skel_logical, sizeof(skel_logical));
        }
    } else {
        df_model_derive_skel_logical_path(req->output_path, skel_logical, sizeof(skel_logical));
    }

    const df_scene_anim_clip_t *clip = &scene.clips[0];
    double fps_d = (clip->fps_hint > 0.5 && clip->fps_hint <= 240.0) ? clip->fps_hint : 30.0;
    uint32_t fps = (uint32_t)(fps_d + 0.5);
    double duration = clip->time_end - clip->time_begin;
    uint32_t num_frames = (duration > 1e-6) ? ((uint32_t)floor(duration * (double)fps + 0.5) + 1u) : 2u;
    if (num_frames < 2u) num_frames = 2u;
    if (num_frames > 4096u) num_frames = 4096u;

    int *node_to_chan = (int *)malloc((size_t)(scene.node_count ? scene.node_count : 1u) * sizeof(int));
    for (uint32_t i = 0; i < scene.node_count; ++i) node_to_chan[i] = -1;
    for (uint32_t c = 0; c < clip->channel_count; ++c) {
        int ni = clip->channels[c].node_index;
        if (ni >= 0 && (uint32_t)ni < scene.node_count) node_to_chan[ni] = (int)c;
    }

    uint32_t nj = rig.joint_count;
    float (*rot_samples)[4]   = (float (*)[4])calloc((size_t)nj * num_frames, sizeof(*rot_samples));
    float (*trans_samples)[3] = (float (*)[3])calloc((size_t)nj * num_frames, sizeof(*trans_samples));
    uint8_t *joint_active     = (uint8_t *)calloc(nj, 1u);
    for (uint32_t j = 0; j < nj; ++j) joint_active[j] = 1u;

    float (*node_world)[16] = (float (*)[16])calloc(scene.node_count ? scene.node_count : 1u, sizeof(*node_world));
    uint8_t *node_done      = (uint8_t *)calloc(scene.node_count ? scene.node_count : 1u, 1u);
    float (*joint_world)[16]= (float (*)[16])calloc(nj, sizeof(*joint_world));

    for (uint32_t f = 0; f < num_frames; ++f) {
        double t_sec = clip->time_begin;
        if (duration > 1e-6 && num_frames > 1u) {
            t_sec = clip->time_begin + duration * ((double)f / (double)(num_frames - 1u));
        }
        memset(node_done, 0, scene.node_count);
        for (uint32_t ni = 0; ni < scene.node_count; ++ni) {
            eval_scene_node_world_recursive(&scene, ni, node_to_chan, clip, t_sec, node_world, node_done);
        }

        for (uint32_t j = 0; j < nj; ++j) {
            int sn = rig.scene_nodes[j];
            int16_t par = rig.parents[j];
            if (sn >= 0 && (uint32_t)sn < scene.node_count) {
                float raw[16];
                memcpy(raw, node_world[sn], sizeof(raw));
                for (int col = 0; col < 3; ++col) {
                    float cx = raw[0 * 4 + col], cy = raw[1 * 4 + col], cz = raw[2 * 4 + col];
                    float cl = sqrtf(cx * cx + cy * cy + cz * cz);
                    if (cl > 1e-8f) {
                        raw[0 * 4 + col] /= cl;
                        raw[1 * 4 + col] /= cl;
                        raw[2 * 4 + col] /= cl;
                    }
                }
                raw[3]  *= scale;
                raw[7]  *= scale;
                raw[11] *= scale;
                memcpy(joint_world[j], raw, sizeof(raw));

                float loc[16];
                if (par >= 0 && (uint32_t)par < j) {
                    float inv_p[16];
                    df_mat4_invert(joint_world[par], inv_p);
                    df_mat4_mul(inv_p, raw, loc);
                } else {
                    memcpy(loc, raw, sizeof(loc));
                }
                size_t sidx = (size_t)j * num_frames + f;
                df_quat_from_mat4(loc, rot_samples[sidx]);
                trans_samples[sidx][0] = loc[3];
                trans_samples[sidx][1] = loc[7];
                trans_samples[sidx][2] = loc[11];
            } else {
                size_t sidx = (size_t)j * num_frames + f;
                memcpy(rot_samples[sidx], rig.local_quat[j], 16u);
                memcpy(trans_samples[sidx], rig.local_trans[j], 12u);
                float loc[16];
                const float one_s[3] = { 1.0f, 1.0f, 1.0f };
                df_mat4_from_trs(rig.local_trans[j], rig.local_quat[j], one_s, loc);
                if (par >= 0 && (uint32_t)par < j) {
                    df_mat4_mul(joint_world[par], loc, joint_world[j]);
                } else {
                    memcpy(joint_world[j], loc, sizeof(loc));
                }
            }
        }
    }

    free(node_world);
    free(node_done);
    free(joint_world);
    free(node_to_chan);

    uint8_t *anim_bytes = NULL;
    size_t anim_len = 0;
    int ok = compile_r1_md6anim(skel_logical, rig.crc, nj, num_frames, fps,
                                rot_samples, trans_samples, joint_active,
                                &anim_bytes, &anim_len, diags);

    free(rot_samples);
    free(trans_samples);
    free(joint_active);
    df_md6_free_built_rig(&rig);
    df_scene_free(&scene);

    if (!ok) return 0;

    if (!df_model_write_file(req->output_path, anim_bytes, anim_len)) {
        free(anim_bytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6ANIM_IO_WRITE", req->output_path, 0,
                    "Failed to write cooked .bmd6anim file.");
        return 0;
    }
    free(anim_bytes);
    return 1;
}
