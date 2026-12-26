/* model_md6_skel.c -- Retail DOOM 2016 .bmd6skl (MD6S v0x020e) compiler & reader.
 * Enforces auto-"origin" root joint insertion, 8-joint block alignment,
 * WEIGHTGROUP_TORSO (slot 2) population, and R-004 8 < nj < 24 padding to 24 joints.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "model_internal.h"

#include <stdio.h>

static const uint8_t k_md6skl_magic[4] = { 0x0E, 0x02, 0x53, 0x4D };

/* ---------------- .bmd6skl Binary Parser ---------------- */

void df_md6skl_free(df_md6skl_parsed_t *skl)
{
    if (!skl) return;
    free(skl->joints);
    free(skl->torso_weights);
    memset(skl, 0, sizeof(*skl));
}

int df_md6skl_parse(const uint8_t *data, size_t len, df_md6skl_parsed_t *out_skl, df_diag_list_t *diags)
{
    if (!out_skl) return 0;
    memset(out_skl, 0, sizeof(*out_skl));
    if (!data || len < 16u || memcmp(data, k_md6skl_magic, 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_BAD_MAGIC", "", 0, "Invalid .bmd6skl magic (expected 0E 02 53 4D).");
        return 0;
    }

    uint32_t block_size = df_rd_be32(data + 8u);
    if (12u + block_size + 4u > len || block_size < 64u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_TRUNCATED", "", 0, ".bmd6skl data block truncated.");
        return 0;
    }

    const uint8_t *blk = data + 12u;
    uint16_t hdr_size = df_rd_be16(blk + 0);
    uint16_t nj       = df_rd_be16(blk + 2);
    uint16_t nc       = df_rd_be16(blk + 4);
    uint16_t crc      = df_rd_be16(blk + 6);
    uint16_t base     = df_rd_be16(blk + 8);
    uint16_t inv      = df_rd_be16(blk + 10);
    uint16_t ptbl     = df_rd_be16(blk + 12);
    uint16_t htbl     = df_rd_be16(blk + 14);
    uint16_t utbl     = df_rd_be16(blk + 16);

    uint16_t pj = (uint16_t)((nj + 7u) & ~7u);
    uint16_t pc = (uint16_t)((nc + 7u) & ~7u);

    if (nj == 0 || nj > 256u || hdr_size != block_size || base != 64u ||
        ptbl != base + pj * 0x28u + pc * 4u || utbl != htbl + pj * 2u ||
        (uint32_t)inv + (uint32_t)pj * 48u != block_size) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_LAYOUT", "", 0, ".bmd6skl table offsets are inconsistent.");
        return 0;
    }

    uint16_t jw[8], uw[8];
    for (int i = 0; i < 8; ++i) jw[i] = df_rd_be16(blk + 18u + i * 2u);
    for (int i = 0; i < 8; ++i) uw[i] = df_rd_be16(blk + 34u + i * 2u);

    out_skl->num_joints = nj;
    out_skl->padded_joints = pj;
    out_skl->num_user_channels = nc;
    out_skl->crc = crc;
    out_skl->joints = (df_md6skl_joint_t *)calloc(nj, sizeof(df_md6skl_joint_t));
    out_skl->torso_weights = (uint8_t *)calloc(nj, 1u);
    if (!out_skl->joints || !out_skl->torso_weights) {
        df_md6skl_free(out_skl);
        return 0;
    }

    if (jw[2] < uw[0] && (uint32_t)jw[2] + nj <= block_size) {
        memcpy(out_skl->torso_weights, blk + jw[2], nj);
    }

    for (uint16_t i = 0; i < nj; ++i) {
        df_md6skl_joint_t *j = &out_skl->joints[i];
        for (int k = 0; k < 4; ++k) j->local_quat[k] = df_rd_bef32(blk + base + (size_t)i * 16u + (size_t)k * 4u);
        for (int k = 0; k < 3; ++k) j->local_scale[k] = df_rd_bef32(blk + base + (size_t)pj * 16u + (size_t)i * 12u + (size_t)k * 4u);
        for (int k = 0; k < 3; ++k) j->local_trans[k] = df_rd_bef32(blk + base + (size_t)pj * 28u + (size_t)i * 12u + (size_t)k * 4u);
        j->parent = df_rd_bes16(blk + ptbl + (size_t)i * 2u);
        for (int k = 0; k < 12; ++k) j->inv_bind[k] = df_rd_bef32(blk + inv + (size_t)i * 48u + (size_t)k * 4u);
    }

    size_t at = 12u + block_size;
    for (uint16_t i = 0; i < pj + pc; ++i) {
        if (at + 4u > len) {
            df_md6skl_free(out_skl);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_NAMES_TRUNCATED", "", 0, ".bmd6skl joint name table truncated.");
            return 0;
        }
        uint32_t slen = df_rd_le32(data + at);
        at += 4u;
        if (slen > 4096u || at + slen > len) {
            df_md6skl_free(out_skl);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_NAME_LEN", "", 0, ".bmd6skl joint name exceeds bounds.");
            return 0;
        }
        if (i < nj) {
            size_t copy_n = slen < sizeof(out_skl->joints[i].name) - 1u ? slen : sizeof(out_skl->joints[i].name) - 1u;
            memcpy(out_skl->joints[i].name, data + at, copy_n);
            out_skl->joints[i].name[copy_n] = '\0';
        }
        at += slen;
    }

    if (at + (size_t)pc * 4u + 4u != len || memcmp(data + len - 4u, k_md6skl_magic, 4u) != 0) {
        df_md6skl_free(out_skl);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_FOOTER", "", 0, ".bmd6skl missing closing magic footer.");
        return 0;
    }
    return 1;
}

/* ---------------- .bmd6skl Serializer ---------------- */

static int serialize_md6skl(uint32_t nj,
                            char (*names)[128],
                            const int16_t *parents,
                            const float (*quats)[4],
                            const float (*trans)[3],
                            const float (*inv_bind)[12],
                            const uint8_t *torso_mask,
                            uint16_t crc,
                            uint8_t **out_bytes,
                            size_t *out_len)
{
    uint32_t pj = (nj + 7u) & ~7u;
    uint32_t nc = 0u, pc = 0u;
    uint32_t base = 64u;
    uint32_t ptbl = base + pj * 0x28u + pc * 4u;
    uint32_t htbl = ptbl + pj * 2u;
    uint32_t utbl = htbl + pj * 2u;
    uint32_t user_start = utbl + pc * 2u;

    /* Two joint weight tables: group 0 (WEIGHTGROUP_ALL) and group 2 (WEIGHTGROUP_TORSO). */
    uint32_t w0_off = user_start;
    uint32_t w2_off = w0_off + pj;
    uint32_t users_at = w2_off + pj;
    uint16_t jw[8] = {
        (uint16_t)w0_off,
        (uint16_t)w2_off,
        (uint16_t)w2_off,
        (uint16_t)users_at,
        (uint16_t)users_at,
        (uint16_t)users_at,
        (uint16_t)users_at,
        (uint16_t)users_at
    };
    uint16_t uw[8];
    for (int i = 0; i < 8; ++i) uw[i] = (uint16_t)(users_at + (uint32_t)i * pc);

    uint32_t inv_off = (users_at + 15u) & ~15u;
    uint32_t blk_size = inv_off + pj * 48u;
    if (blk_size > 0xFFFFu) return 0;

    df_bytebuf_t data;
    df_bb_init(&data);
    df_bb_put_be16(&data, (uint16_t)blk_size);
    df_bb_put_be16(&data, (uint16_t)nj);
    df_bb_put_be16(&data, (uint16_t)nc);
    df_bb_put_be16(&data, crc);
    df_bb_put_be16(&data, (uint16_t)base);
    df_bb_put_be16(&data, (uint16_t)inv_off);
    df_bb_put_be16(&data, (uint16_t)ptbl);
    df_bb_put_be16(&data, (uint16_t)htbl);
    df_bb_put_be16(&data, (uint16_t)utbl);
    for (int i = 0; i < 8; ++i) df_bb_put_be16(&data, jw[i]);
    for (int i = 0; i < 8; ++i) df_bb_put_be16(&data, uw[i]);
    df_bb_put_zeros(&data, 14u); /* header_tail to offset 64 */

    /* Base pose: quats[pj], scales[pj], trans[pj] */
    for (uint32_t i = 0; i < pj; ++i) {
        if (i < nj) {
            for (int k = 0; k < 4; ++k) df_bb_put_bef32(&data, quats[i][k]);
        } else {
            df_bb_put_bef32(&data, 0.0f); df_bb_put_bef32(&data, 0.0f);
            df_bb_put_bef32(&data, 0.0f); df_bb_put_bef32(&data, 1.0f);
        }
    }
    for (uint32_t i = 0; i < pj; ++i) {
        df_bb_put_bef32(&data, 1.0f); df_bb_put_bef32(&data, 1.0f); df_bb_put_bef32(&data, 1.0f);
    }
    for (uint32_t i = 0; i < pj; ++i) {
        if (i < nj) {
            for (int k = 0; k < 3; ++k) df_bb_put_bef32(&data, trans[i][k]);
        } else {
            df_bb_put_bef32(&data, 0.0f); df_bb_put_bef32(&data, 0.0f); df_bb_put_bef32(&data, 0.0f);
        }
    }

    /* Parents[pj] and handles[pj] */
    for (uint32_t i = 0; i < pj; ++i) {
        int16_t p = (i < nj) ? parents[i] : -1;
        df_bb_put_be16(&data, (uint16_t)p);
    }
    for (uint32_t i = 0; i < pj; ++i) {
        df_bb_put_be16(&data, 0xFFFFu);
    }

    /* Weight table 0 (all active joints = 255) and weight table 2 (torso_mask) */
    for (uint32_t i = 0; i < pj; ++i) {
        df_bb_put_u8(&data, (i < nj) ? 255u : 0u);
    }
    for (uint32_t i = 0; i < pj; ++i) {
        df_bb_put_u8(&data, (i < nj && torso_mask) ? torso_mask[i] : 0u);
    }

    if (data.len < inv_off) {
        df_bb_put_zeros(&data, inv_off - data.len);
    }

    /* Inverse bind matrices: 3x4 (12 BE floats) per padded joint */
    static const float k_ident_3x4[12] = {
        1.0f, 0.0f, 0.0f, 0.0f,
        0.0f, 1.0f, 0.0f, 0.0f,
        0.0f, 0.0f, 1.0f, 0.0f
    };
    for (uint32_t i = 0; i < pj; ++i) {
        const float *m = (i < nj) ? inv_bind[i] : k_ident_3x4;
        for (int k = 0; k < 12; ++k) df_bb_put_bef32(&data, m[k]);
    }

    if (data.failed || data.len != blk_size) {
        df_bb_free(&data);
        return 0;
    }

    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put(&out, k_md6skl_magic, 4u);
    df_bb_put_be32(&out, 0x5244B420u);
    df_bb_put_be32(&out, blk_size);
    df_bb_put(&out, data.data, data.len);
    df_bb_free(&data);

    for (uint32_t i = 0; i < pj; ++i) {
        df_bb_put_idstr(&out, (i < nj) ? names[i] : "");
    }
    df_bb_put(&out, k_md6skl_magic, 4u);

    if (out.failed) {
        df_bb_free(&out);
        return 0;
    }
    *out_bytes = out.data;
    *out_len = out.len;
    return 1;
}

/* ---------------- Rig Extraction & R-004 Padding ---------------- */

void df_md6_free_built_rig(df_built_rig_t *rig)
{
    if (!rig) return;
    free(rig->names);
    free(rig->parents);
    free(rig->scene_nodes);
    free(rig->world_bind);
    free(rig->local_quat);
    free(rig->local_trans);
    free(rig->inv_bind);
    free(rig->skl_bytes);
    memset(rig, 0, sizeof(*rig));
}

int df_md6_build_rig_from_scene(const df_scene_t *scene, float scale,
                                const df_md6skl_parsed_t *target_skl,
                                df_built_rig_t *out_rig, df_diag_list_t *diags)
{
    if (!out_rig || !scene) return 0;
    memset(out_rig, 0, sizeof(*out_rig));
    if (scale <= 0.0f) scale = 1.0f;

    /* If an explicit target .bmd6skl was supplied (e.g. for DF_MODEL_ANIM_MD6), match its exact joint order! */
    if (target_skl && target_skl->num_joints > 0) {
        uint32_t nj = target_skl->num_joints;
        out_rig->joint_count = nj;
        out_rig->names       = (char (*)[128])calloc(nj, sizeof(*out_rig->names));
        out_rig->parents     = (int16_t *)calloc(nj, sizeof(int16_t));
        out_rig->scene_nodes = (int *)malloc((size_t)nj * sizeof(int));
        out_rig->world_bind  = (float (*)[16])calloc(nj, sizeof(*out_rig->world_bind));
        out_rig->local_quat  = (float (*)[4])calloc(nj, sizeof(*out_rig->local_quat));
        out_rig->local_trans = (float (*)[3])calloc(nj, sizeof(*out_rig->local_trans));
        out_rig->inv_bind    = (float (*)[12])calloc(nj, sizeof(*out_rig->inv_bind));
        out_rig->crc         = target_skl->crc;

        for (uint32_t j = 0; j < nj; ++j) {
            snprintf(out_rig->names[j], 128, "%s", target_skl->joints[j].name);
            out_rig->parents[j] = target_skl->joints[j].parent;
            memcpy(out_rig->local_quat[j], target_skl->joints[j].local_quat, 16u);
            memcpy(out_rig->local_trans[j], target_skl->joints[j].local_trans, 12u);
            memcpy(out_rig->inv_bind[j], target_skl->joints[j].inv_bind, 48u);

            int matched = -1;
            for (uint32_t sn = 1u; sn < scene->node_count; ++sn) {
                if (_stricmp(scene->nodes[sn].name, target_skl->joints[j].name) == 0) {
                    matched = (int)sn;
                    break;
                }
            }
            out_rig->scene_nodes[j] = matched;

            float loc[16];
            const float one_s[3] = { 1.0f, 1.0f, 1.0f };
            df_mat4_from_trs(out_rig->local_trans[j], out_rig->local_quat[j], one_s, loc);
            if (out_rig->parents[j] >= 0 && (uint32_t)out_rig->parents[j] < j) {
                df_mat4_mul(out_rig->world_bind[out_rig->parents[j]], loc, out_rig->world_bind[j]);
            } else {
                memcpy(out_rig->world_bind[j], loc, sizeof(loc));
            }
        }
        return 1;
    }

    /* Identify all joint nodes in scene (skin joints, or animated non-root nodes if motion-only). */
    uint8_t *want = (uint8_t *)calloc(scene->node_count ? scene->node_count : 1u, 1u);
    int any_joint = 0;
    for (uint32_t i = 1u; i < scene->node_count; ++i) {
        if (scene->nodes[i].is_joint) { want[i] = 1u; any_joint = 1; }
    }
    if (!any_joint && scene->clip_count > 0) {
        for (uint32_t c = 0; c < scene->clips[0].channel_count; ++c) {
            int ni = scene->clips[0].channels[c].node_index;
            if (ni > 0 && (uint32_t)ni < scene->node_count) { want[ni] = 1u; any_joint = 1; }
        }
    }
    /* Include intermediate parent nodes between selected joints so hierarchy stays intact. */
    for (uint32_t i = 1u; i < scene->node_count; ++i) {
        if (!want[i]) continue;
        int cur = scene->nodes[i].parent;
        while (cur > 0 && !want[cur]) {
            cur = scene->nodes[cur].parent;
        }
        if (cur > 0 && want[cur]) {
            int p = scene->nodes[i].parent;
            while (p > 0 && p != cur) {
                if (strstr(scene->nodes[p].name, "$AssimpFbx$") == NULL) want[p] = 1u;
                p = scene->nodes[p].parent;
            }
        }
    }

    /* Topological order: parents precede children (scene->nodes is already root-down; BFS/order check guarantees it). */
    int *ordered = (int *)malloc(((size_t)scene->node_count + 32u) * sizeof(int));
    uint32_t ord_n = 0;
    uint8_t *placed = (uint8_t *)calloc(scene->node_count ? scene->node_count : 1u, 1u);
    for (uint32_t pass = 0; pass < scene->node_count; ++pass) {
        int progress = 0;
        for (uint32_t i = 1u; i < scene->node_count; ++i) {
            if (!want[i] || placed[i]) continue;
            int p = scene->nodes[i].parent;
            while (p > 0 && !want[p]) p = scene->nodes[p].parent;
            if (p <= 0 || placed[p]) {
                ordered[ord_n++] = (int)i;
                placed[i] = 1u;
                progress = 1;
            }
        }
        if (!progress) break;
    }
    free(want);
    free(placed);

    /* Auto-insert "origin" root joint at index 0 when absent (or if explicit "origin" has non-identity rotation). */
    int has_explicit_origin = (ord_n > 0 && _stricmp(scene->nodes[ordered[0]].name, "origin") == 0);
    if (!has_explicit_origin) {
        for (uint32_t k = ord_n; k > 0; --k) ordered[k] = ordered[k - 1u];
        ordered[0] = -1;
        ord_n++;
    }

    /* R-004 Invariant: Pad 8 < nj < 24 skeletons out to 24 joints (both 8-aligned AND outside (8, 24)!). */
    uint32_t target_nj = ord_n;
    if (target_nj > 8u && target_nj < 24u) {
        target_nj = 24u;
    }
    if (target_nj > DF_MD6_MAX_PLAYBACK_JOINTS) {
        free(ordered);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_JOINT_LIMIT", "", 0,
                    "Rig exceeds DOOM 2016 R1 playback limit of 248 joints.");
        return 0;
    }

    out_rig->joint_count = target_nj;
    out_rig->names       = (char (*)[128])calloc(target_nj, sizeof(*out_rig->names));
    out_rig->parents     = (int16_t *)calloc(target_nj, sizeof(int16_t));
    out_rig->scene_nodes = (int *)malloc((size_t)target_nj * sizeof(int));
    out_rig->world_bind  = (float (*)[16])calloc(target_nj, sizeof(*out_rig->world_bind));
    out_rig->local_quat  = (float (*)[4])calloc(target_nj, sizeof(*out_rig->local_quat));
    out_rig->local_trans = (float (*)[3])calloc(target_nj, sizeof(*out_rig->local_trans));
    out_rig->inv_bind    = (float (*)[12])calloc(target_nj, sizeof(*out_rig->inv_bind));
    uint8_t *torso_mask  = (uint8_t *)calloc(target_nj, 1u);

    int *node_to_joint = (int *)malloc((size_t)(scene->node_count + 1u) * sizeof(int));
    for (uint32_t i = 0; i <= scene->node_count; ++i) node_to_joint[i] = -1;

    for (uint32_t j = 0; j < ord_n; ++j) {
        int sn = ordered[j];
        out_rig->scene_nodes[j] = sn;
        if (sn < 0) {
            snprintf(out_rig->names[j], 128, "origin");
            out_rig->parents[j] = -1;
        } else {
            snprintf(out_rig->names[j], 128, "%s", scene->nodes[sn].name);
            node_to_joint[sn] = (int)j;
            if (j == 0) {
                out_rig->parents[j] = -1;
            } else {
                int p = scene->nodes[sn].parent;
                while (p > 0 && node_to_joint[p] < 0) p = scene->nodes[p].parent;
                out_rig->parents[j] = (p > 0 && node_to_joint[p] >= 0) ? (int16_t)node_to_joint[p] : 0;
            }
            torso_mask[j] = 255u;
        }
    }
    if (ord_n == 1u) torso_mask[0] = 255u;

    /* Fill R1 pad joints [ord_n .. target_nj - 1] parented to joint 0 ("origin") with identity local pose. */
    uint32_t pad_id = 0;
    for (uint32_t j = ord_n; j < target_nj; ++j) {
        out_rig->scene_nodes[j] = -1;
        out_rig->parents[j] = 0;
        for (;;) {
            char cand[64];
            snprintf(cand, sizeof(cand), "df_r1pad%u", pad_id++);
            int clash = 0;
            for (uint32_t k = 0; k < j; ++k) {
                if (_stricmp(out_rig->names[k], cand) == 0) { clash = 1; break; }
            }
            if (!clash) {
                snprintf(out_rig->names[j], 128, "%s", cand);
                break;
            }
        }
    }
    free(node_to_joint);
    free(ordered);

    /* Compute orthonormal scaled world bind matrices, local poses, and 3x4 model-space inverse bind matrices. */
    for (uint32_t j = 0; j < target_nj; ++j) {
        int sn = out_rig->scene_nodes[j];
        float raw[16];
        if (sn < 0 || j == 0) {
            df_mat4_identity(raw);
            if (sn >= 0 && j == 0) {
                /* Keep root translation if explicit origin had translation, but force identity root rotation (R-004). */
                const float *src_m = scene->nodes[sn].has_bind ? scene->nodes[sn].bind_world_mat : scene->nodes[sn].world_mat;
                raw[3]  = src_m[3]  * scale;
                raw[7]  = src_m[7]  * scale;
                raw[11] = src_m[11] * scale;
            }
        } else {
            const float *src_m = scene->nodes[sn].has_bind ? scene->nodes[sn].bind_world_mat : scene->nodes[sn].world_mat;
            memcpy(raw, src_m, sizeof(raw));
            /* Normalize column vectors of 3x3 rotation basis to strip uniform scale, and scale translation. */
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
        }
        memcpy(out_rig->world_bind[j], raw, sizeof(raw));

        float local[16];
        int16_t par = out_rig->parents[j];
        if (par >= 0) {
            float inv_par[16];
            df_mat4_invert(out_rig->world_bind[par], inv_par);
            df_mat4_mul(inv_par, raw, local);
        } else {
            memcpy(local, raw, sizeof(local));
        }
        df_quat_from_mat4(local, out_rig->local_quat[j]);
        out_rig->local_trans[j][0] = local[3];
        out_rig->local_trans[j][1] = local[7];
        out_rig->local_trans[j][2] = local[11];

        float inv_w[16];
        df_mat4_invert(raw, inv_w);
        memcpy(out_rig->inv_bind[j], inv_w, 12 * sizeof(float));
    }

    /* Compatibility word: CRC-16-CCITT (crc_hqx) over big-endian int16 parent indices. */
    uint8_t *par_be = (uint8_t *)malloc((size_t)target_nj * 2u);
    for (uint32_t j = 0; j < target_nj; ++j) {
        df_wr_be16(par_be + (size_t)j * 2u, (uint16_t)out_rig->parents[j]);
    }
    out_rig->crc = df_model_crc16_hqx(par_be, (size_t)target_nj * 2u);
    free(par_be);

    if (!serialize_md6skl(target_nj, out_rig->names, out_rig->parents,
                          (const float (*)[4])out_rig->local_quat,
                          (const float (*)[3])out_rig->local_trans,
                          (const float (*)[12])out_rig->inv_bind,
                          torso_mask, out_rig->crc,
                          &out_rig->skl_bytes, &out_rig->skl_len)) {
        free(torso_mask);
        df_md6_free_built_rig(out_rig);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_SERIALIZE_FAILED", "", 0, "Failed to serialize .bmd6skl.");
        return 0;
    }
    free(torso_mask);

    /* Readback self-verification */
    df_md6skl_parsed_t check;
    if (!df_md6skl_parse(out_rig->skl_bytes, out_rig->skl_len, &check, diags)) {
        df_md6_free_built_rig(out_rig);
        return 0;
    }
    int match = (check.num_joints == target_nj && check.crc == out_rig->crc);
    df_md6skl_free(&check);
    if (!match) {
        df_md6_free_built_rig(out_rig);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6SKL_READBACK", "", 0, ".bmd6skl readback verification mismatch.");
        return 0;
    }
    return 1;
}
