/* audit_layer3_world_media.c -- Layer 3B: World, Navigation, Acoustic, Wwise Audio, and BSW v23 SWF.
 * Checks:
 * - BCM8 (.bcm): 0x9400 forbidden surface bits, <= 928 B visited-bitset scratch budget,
 *   <= 16,384 edge cap, and 0x01 solid vs 0x18 shoot-through clip-mask diagnostic;
 * - AAS2 (.baas_* across all 8 native navigation suffixes): numNodes >= 2 crash gate;
 * - SBSP (.sbsp: SND\x0b v11) and .ambientsh (0x21155702) headers;
 * - Wwise v113 .bnk (BKHD v113, HIRC post-order topological sort check index(child) < index(parent),
 *   forbidding Play actions targeting type-7 CAkActorMixer, and media ID -> DIDX/.wem closure
 *   with cbSize=6 IMA ADPCM / WAVEFORMATEXTENSIBLE PCM16 format validation);
 * - BSW v23 .bswf (0x42535717, 26-byte header, and mandatory companion FMT_DXT5 .bimage).
 */
#include "audit_internal.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t wm_be32(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static uint32_t wm_le32(const unsigned char *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static unsigned wm_le16(const unsigned char *p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}

static unsigned wm_be16(const unsigned char *p)
{
    return ((unsigned)p[0] << 8) | (unsigned)p[1];
}

static float wm_bef(const unsigned char *p)
{
    uint32_t u = wm_be32(p);
    float f = 0.0f;
    memcpy(&f, &u, sizeof(f));
    return f;
}

/* ---------------- 1. BCM8 Collision Binary Checks ---------------- */

static void check_bcm8(df_audit_ctx_t *ctx, size_t file_idx)
{
    const char *rel = ctx->files[file_idx].rel_path;
    size_t n = 0;
    const unsigned char *d = df_audit_read_file(ctx, file_idx, &n);
    if (!d || n < 69 || memcmp(d, "BCM8", 4) != 0 || memcmp(d + n - 4, "BCM8", 4) != 0) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0,
                    "Invalid or truncated BCM8 collision binary (missing leading/trailing 'BCM8' magic).");
        return;
    }

    float sx = wm_bef(d + 12), sy = wm_bef(d + 16), sz = wm_bef(d + 20);
    if (fabsf(sx - 1.0f) > 1e-4f || fabsf(sy - 1.0f) > 1e-4f || fabsf(sz - 1.0f) > 1e-4f) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_INVALID_SCALE", rel, 0,
                    "BCM8 header scale must be (1.0, 1.0, 1.0).");
    }

    uint32_t hdr_mask = wm_be32(d + 49);
    if ((hdr_mask & 0x9400u) != 0u) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "BCM8 header contents mask 0x%08x has forbidden surface bits 0x9400 set (triggers engine collision rejection).",
                 hdr_mask);
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_FORBIDDEN_SURFACE_BITS", rel, 0, msg);
    }

    size_t off = 57;
    if (off + 4 > n - 4) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0, "Truncated BCM8 outer BSP node count.");
        return;
    }
    uint32_t num_outer_nodes = wm_be32(d + off);
    off += 4;
    if ((uint64_t)num_outer_nodes * 16ull + 4ull > (uint64_t)(n - 4 - off)) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0, "Truncated BCM8 outer BSP tree.");
        return;
    }
    off += (size_t)num_outer_nodes * 16u;
    uint32_t num_areas = wm_be32(d + off);
    off += 4;
    if (num_areas != num_outer_nodes + 1u) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0,
                    "BCM8 area count must equal outer_bsp_nodes + 1.");
        return;
    }

    static const uint32_t k_strides[9] = { 16, 2, 16, 16, 2, 4, 16, 16, 16 };
    int saw_solid_01 = 0;
    int saw_shoot_through_18 = 0;

    for (uint32_t a = 0; a < num_areas; a++) {
        if (off + 32 > n - 4) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0, "Truncated BCM8 area header.");
            return;
        }
        uint32_t alen = wm_be32(d + off);
        uint32_t astart = wm_be32(d + off + 4);
        off += 32;
        if (astart != 32u || alen < 112u || alen > (n - 4 - off)) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0,
                        "Invalid BCM8 area body length or header offset.");
            return;
        }
        const unsigned char *body = d + off;
        off += alen;

        uint32_t counts[9] = {0};
        uint32_t starts[9] = {0};
        uint32_t prev_end = 112u;
        int tbl_ok = 1;
        for (int t = 0; t < 9; t++) {
            counts[t] = wm_be32(body + 36 + t * 8);
            starts[t] = wm_be32(body + 40 + t * 8);
            if (starts[t] < prev_end || starts[t] > alen || (starts[t] % k_strides[t]) != 0u ||
                (uint64_t)counts[t] * (uint64_t)k_strides[t] > (uint64_t)(alen - starts[t])) {
                tbl_ok = 0;
                break;
            }
            prev_end = starts[t] + counts[t] * k_strides[t];
        }
        if (!tbl_ok || prev_end != alen) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_CORRUPT", rel, 0,
                        "Invalid or misaligned BCM8 area primitive table directory.");
            return;
        }

        uint32_t bitset_raw = (counts[3] + 7u) / 8u +
                              (counts[5] + 7u) / 8u +
                              (counts[6] + 7u) / 8u +
                              (counts[7] + 7u) / 8u;
        uint32_t scratch = (bitset_raw + 15u) & ~15u;
        if (scratch > 928u) {
            char msg[320];
            snprintf(msg, sizeof(msg),
                     "BCM8 area %u requires %u bytes of visited-primitive bitset scratch (> 928 B / 0x3A0 stack ceiling; crashes entering Play). Partition collision geometry with outer BSP splits.",
                     a, scratch);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_BITSET_OVERFLOW", rel, 0, msg);
        }
        if (counts[5] > 0x4000u) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     "BCM8 area %u has %u edges (> 16384 / 0x4000 edge index ceiling).",
                     a, counts[5]);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_EDGE_OVERFLOW", rel, 0, msg);
        }

        uint32_t area_union = wm_be32(body + 108);
        if ((area_union & 0x9400u) != 0u) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     "BCM8 area %u union contents 0x%08x sets forbidden bits 0x9400.",
                     a, area_union);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_FORBIDDEN_SURFACE_BITS", rel, 0, msg);
        }

        const unsigned char *mat_tbl = body + starts[2];
        for (uint32_t m = 0; m < counts[2]; m++) {
            uint32_t mc = wm_be32(mat_tbl + m * 16u);
            if ((mc & 0x9400u) != 0u) {
                char msg[256];
                snprintf(msg, sizeof(msg),
                         "BCM8 area %u material %u contents 0x%08x sets forbidden bits 0x9400.",
                         a, m, mc);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BCM8_FORBIDDEN_SURFACE_BITS", rel, 0, msg);
            }
            if ((mc & 0x01u) != 0u) saw_solid_01 = 1;
            if ((mc & 0x18u) != 0u && (mc & 0x01u) == 0u) saw_shoot_through_18 = 1;
        }
    }

    /* 0x01 solid vs 0x18 shoot-through actor-clip diagnostic */
    if ((strstr(rel, "grate") != NULL || strstr(rel, "railing") != NULL || strstr(rel, "playerclip") != NULL) &&
        saw_solid_01 && !saw_shoot_through_18) {
        df_diag_add(ctx->diags, 3, DF_SEV_WARNING, "L3_BCM8_SOLID_BLOCKS_PROJECTILES", rel, 0,
                    "Clip/grate/railing BCM8 uses 0x01 CONTENTS_SOLID (blocks bullets) with no 0x18 (PLAYERCLIP|MONSTERCLIP) shoot-through mask.");
    } else if (saw_solid_01 && saw_shoot_through_18) {
        df_diag_add(ctx->diags, 3, DF_SEV_INFO, "L3_BCM8_MULTIMASK_VERIFIED", rel, 0,
                    "BCM8 separates 0x01 solid world surfaces from 0x18 shoot-through actor-clip surfaces.");
    }
}

/* ---------------- 2. AAS2 Navigation (All 8 .baas_* Classes) ---------------- */

static int is_aas_extension(const char *rel)
{
    static const char *const k_aas_exts[] = {
        ".baas_monster16",
        ".baas_monster24",
        ".baas_botplayer",
        ".baas_monster48",
        ".baas_monster96",
        ".baas_monster128",
        ".baas_monster256",
        ".baas_player"
    };
    for (size_t i = 0; i < sizeof(k_aas_exts) / sizeof(k_aas_exts[0]); i++) {
        if (df_audit_ends_with_ci(rel, k_aas_exts[i])) return 1;
    }
    return 0;
}

static void check_aas2(df_audit_ctx_t *ctx, size_t file_idx)
{
    const char *rel = ctx->files[file_idx].rel_path;
    size_t n = 0;
    const unsigned char *d = df_audit_read_file(ctx, file_idx, &n);
    if (!d || n < 16) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_CORRUPT", rel, 0,
                    "Truncated or unreadable .baas_* navigation file.");
        return;
    }

    /* Support both binary AAS2 ("2SAA" v3.29) and text ZIONAAS */
    if (memcmp(d, "ZIONAAS", 7) == 0) {
        const char *np = strstr((const char *)d, "nodes");
        long num_nodes = np ? strtol(np + 5, NULL, 10) : 0;
        if (num_nodes < 2) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     "ZIONAAS navigation file has numNodes = %ld (< 2; DOOM 2016 dereferences nodes[1] on spawn and crashes).",
                     num_nodes);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_NUM_NODES_LT_2", rel, 0, msg);
        }
        return;
    }

    if (n < 394 || memcmp(d, "2SAA", 4) != 0 || d[4] != 3 || d[5] != 29) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_CORRUPT", rel, 0,
                    "Invalid AAS2 binary header (expected '2SAA' version 3.29 and >= 394-byte header+settings).");
        return;
    }

    static const uint32_t k_lump_rec_sizes[22] = {
        16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
    };
    size_t pos = 394;
    uint32_t counts[22] = {0};
    for (int l = 0; l < 22; l++) {
        if (pos + 4 > n) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_CORRUPT", rel, 0,
                        "Truncated AAS2 lump header.");
            return;
        }
        counts[l] = wm_be32(d + pos);
        pos += 4;
        uint64_t bytes = (uint64_t)counts[l] * (uint64_t)k_lump_rec_sizes[l];
        if (bytes > (uint64_t)(n - pos)) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_CORRUPT", rel, 0,
                        "AAS2 lump payload exceeds file size.");
            return;
        }
        pos += (size_t)bytes;
    }

    /* Lump 6 is SH_AAS_L_NODES: numNodes >= 2 crash gate! */
    if (counts[6] < 2u) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "AAS2 navigation file has numNodes = %u (< 2; DOOM 2016 dereferences nodes[1] unconditionally and crashes entering Play).",
                 counts[6]);
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AAS2_NUM_NODES_LT_2", rel, 0, msg);
    }
}

/* ---------------- 3. SBSP (.sbsp) & AmbientSH (.ambientsh) ---------------- */

static void check_sbsp_and_ambientsh(df_audit_ctx_t *ctx, size_t file_idx)
{
    const char *rel = ctx->files[file_idx].rel_path;
    size_t got = 0;
    const unsigned char *hdr = df_audit_peek_prefix(ctx, file_idx, 32, &got);

    if (df_audit_ends_with_ci(rel, ".sbsp")) {
        if (!hdr || got < 32 || memcmp(hdr, "SND\x0b", 4) != 0) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_SBSP_CORRUPT", rel, 0,
                        "Invalid or truncated .sbsp acoustic BSP header (expected 'SND\\x0b' version 11).");
        }
    } else if (df_audit_ends_with_ci(rel, ".ambientsh")) {
        if (!hdr || got < 16 || (wm_be32(hdr) != 0x21155702u && wm_le32(hdr) != 0x21155702u)) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_AMBIENTSH_CORRUPT", rel, 0,
                        "Invalid or truncated .ambientsh spherical-harmonic probe binary (expected magic 0x21155702).");
        }
    }
}

/* ---------------- 4. Wwise v113 .bnk & .wem Audio Checks ---------------- */

static int validate_wem_bytes(const unsigned char *d, size_t n, char *out_why, size_t why_cap)
{
    if (out_why && why_cap) out_why[0] = '\0';
    if (!d || n < 36 || memcmp(d, "RIFF", 4) != 0 || memcmp(d + 8, "WAVE", 4) != 0) {
        snprintf(out_why, why_cap, "not a RIFF/WAVE .wem stream");
        return 0;
    }
    size_t pos = 12;
    int saw_fmt = 0, saw_data = 0;
    while (pos + 8 <= n) {
        uint32_t csz = wm_le32(d + pos + 4);
        const unsigned char *body = d + pos + 8;
        if (csz > n - (pos + 8)) {
            snprintf(out_why, why_cap, "truncated RIFF chunk in .wem");
            return 0;
        }
        if (memcmp(d + pos, "fmt ", 4) == 0) {
            if (csz < 16) {
                snprintf(out_why, why_cap, ".wem fmt chunk < 16 bytes");
                return 0;
            }
            unsigned codec = wm_le16(body + 0);
            unsigned ch = wm_le16(body + 2);
            uint32_t srate = wm_le32(body + 4);
            unsigned align = wm_le16(body + 12);
            unsigned bps = wm_le16(body + 14);
            unsigned cb_size = csz >= 18 ? wm_le16(body + 16) : 0;
            if (ch == 0 || ch > 8 || srate < 4000u || srate > 192000u) {
                snprintf(out_why, why_cap, "invalid channel count (%u) or sample rate (%u)", ch, srate);
                return 0;
            }
            if (codec == 0x0002u) {
                /* Wwise 4-bit IMA ADPCM: 36-byte blocks per channel, cbSize == 6 */
                if (bps != 4u || align != 36u * ch || (csz >= 18 && cb_size != 6u)) {
                    snprintf(out_why, why_cap,
                             "Wwise IMA ADPCM (0x0002) requires 4-bit, blockAlign=36*ch (%u != %u), cbSize=6 (got %u)",
                             align, 36u * ch, cb_size);
                    return 0;
                }
            } else if (codec == 0xFFFEu || codec == 0x0001u) {
                /* idModWavToWem 24-byte WAVEFORMATEXTENSIBLE PCM16 (cbSize=6) or standard PCM16 */
                if (bps != 16u || align != 2u * ch ||
                    (codec == 0xFFFEu && cb_size != 6u && cb_size != 22u)) {
                    snprintf(out_why, why_cap,
                             "Wwise PCM16 (0x%04x) requires 16-bit, blockAlign=2*ch, cbSize=6 (or 22), got bps=%u align=%u cbSize=%u",
                             codec, bps, align, cb_size);
                    return 0;
                }
            } else {
                snprintf(out_why, why_cap, "unsupported Wwise .wem codec 0x%04x (DOOM 2016 expects 0x0002 IMA ADPCM or 0xFFFE/0x0001 PCM16)", codec);
                return 0;
            }
            saw_fmt = 1;
        } else if (memcmp(d + pos, "data", 4) == 0) {
            if (csz > 0) saw_data = 1;
        }
        pos += 8ull + (size_t)csz + (size_t)(csz & 1u);
    }
    if (!saw_fmt || !saw_data) {
        snprintf(out_why, why_cap, ".wem missing fmt or non-empty data chunk");
        return 0;
    }
    return 1;
}

typedef struct hirc_obj_s {
    uint8_t type;
    uint32_t id;
    const unsigned char *body; /* starts right after id (size - 4 bytes) */
    uint32_t body_len;
} hirc_obj_t;

typedef struct didx_entry_s {
    uint32_t id;
    uint32_t offset;
    uint32_t size;
} didx_entry_t;

static int find_hirc_idx(const hirc_obj_t *objs, uint32_t count, uint32_t id)
{
    for (uint32_t i = 0; i < count; i++) {
        if (objs[i].id == id) return (int)i;
    }
    return -1;
}

static int find_wem_file_for_id(df_audit_ctx_t *ctx, uint32_t media_id)
{
    char dec_stem[32], hex_stem[32];
    snprintf(dec_stem, sizeof(dec_stem), "%u.wem", media_id);
    snprintf(hex_stem, sizeof(hex_stem), "%08x.wem", media_id);
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(rel, ".wem")) continue;
        const char *base = strrchr(rel, '/');
        base = base ? base + 1 : rel;
        if (_stricmp(base, dec_stem) == 0 || _stricmp(base, hex_stem) == 0) return (int)i;
    }
    return -1;
}

/* In Wwise v113 HIRC containers (CAkRanSeqCntr=5, CAkSwitchCntr=6, CAkActorMixer=7, CAkLayerCntr=9),
 * the Children struct is `{ uint32 uNumChilds; uint32 ulChildID[uNumChilds]; }` inside the record body.
 * Verify every ulChildID present in this bank's HIRC appears BEFORE the container (index(child) < index(parent))!
 */
static void check_container_children_postorder(df_audit_ctx_t *ctx, const char *rel,
                                               const hirc_obj_t *objs, uint32_t obj_count,
                                               uint32_t parent_idx)
{
    const hirc_obj_t *parent = &objs[parent_idx];
    if (parent->body_len < 8) return;

    /* Scan aligned/unaligned candidate Children lists matching known HIRC object IDs in this bank */
    for (uint32_t off = 0; off + 8 <= parent->body_len; off++) {
        uint32_t k = wm_le32(parent->body + off);
        if (k == 0 || k > 512u || off + 4u + k * 4u > parent->body_len) continue;

        uint32_t matched_in_bank = 0;
        int all_plausible = 1;
        for (uint32_t c = 0; c < k; c++) {
            uint32_t cid = wm_le32(parent->body + off + 4u + c * 4u);
            if (cid == 0 || cid == parent->id) { all_plausible = 0; break; }
            int cidx = find_hirc_idx(objs, obj_count, cid);
            if (cidx >= 0) matched_in_bank++;
            else { all_plausible = 0; break; }
        }
        if (all_plausible && matched_in_bank == k) {
            for (uint32_t c = 0; c < k; c++) {
                uint32_t cid = wm_le32(parent->body + off + 4u + c * 4u);
                int cidx = find_hirc_idx(objs, obj_count, cid);
                if (cidx >= (int)parent_idx) {
                    char msg[320];
                    snprintf(msg, sizeof(msg),
                             "Wwise HIRC container 0x%08x (type %u, index %u) precedes its child 0x%08x (index %d): Wwise v113 requires strict post-order topological sort (children before parents).",
                             parent->id, (unsigned)parent->type, parent_idx, cid, cidx);
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_HIRC_TOPOLOGY_ORDER", rel, 0, msg);
                }
            }
            break;
        }
    }
}

static void check_bnk(df_audit_ctx_t *ctx, size_t file_idx)
{
    const char *rel = ctx->files[file_idx].rel_path;
    size_t n = 0;
    const unsigned char *d = df_audit_read_file(ctx, file_idx, &n);
    if (!d || n < 16 || memcmp(d, "BKHD", 4) != 0) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_CORRUPT", rel, 0,
                    "Wwise .bnk must begin with a BKHD chunk.");
        return;
    }

    size_t pos = 0;
    int bkhd_ok = 0;
    didx_entry_t *didx = NULL;
    size_t didx_count = 0;
    const unsigned char *data_chunk = NULL;
    uint32_t data_chunk_len = 0;
    const unsigned char *hirc_chunk = NULL;
    uint32_t hirc_chunk_len = 0;

    while (pos + 8 <= n) {
        const unsigned char *tag = d + pos;
        uint32_t csz = wm_le32(d + pos + 4);
        if (csz > n - (pos + 8)) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_CORRUPT", rel, 0,
                        "Truncated chunk in Wwise .bnk.");
            free(didx);
            return;
        }
        const unsigned char *body = d + pos + 8;
        if (memcmp(tag, "BKHD", 4) == 0) {
            if (csz < 8) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_CORRUPT", rel, 0, "BKHD chunk < 8 bytes.");
            } else {
                uint32_t ver = wm_le32(body);
                if (ver != 113u) {
                    char msg[256];
                    snprintf(msg, sizeof(msg),
                             "Wwise BKHD version is %u (DOOM 2016 requires Wwise v113 / 0x71).", ver);
                    df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_WRONG_VERSION", rel, 0, msg);
                } else {
                    bkhd_ok = 1;
                }
            }
        } else if (memcmp(tag, "DIDX", 4) == 0) {
            if ((csz % 12u) != 0u) {
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_CORRUPT", rel, 0,
                            "DIDX chunk byte size is not a multiple of 12.");
            } else {
                didx_count = csz / 12u;
                free(didx);
                didx = didx_count ? (didx_entry_t *)malloc(didx_count * sizeof(*didx)) : NULL;
                if (didx) {
                    for (size_t k = 0; k < didx_count; k++) {
                        didx[k].id = wm_le32(body + k * 12u);
                        didx[k].offset = wm_le32(body + k * 12u + 4u);
                        didx[k].size = wm_le32(body + k * 12u + 8u);
                    }
                }
            }
        } else if (memcmp(tag, "DATA", 4) == 0) {
            data_chunk = body;
            data_chunk_len = csz;
        } else if (memcmp(tag, "HIRC", 4) == 0) {
            hirc_chunk = body;
            hirc_chunk_len = csz;
        }
        pos += 8ull + (size_t)csz;
    }

    if (!bkhd_ok) {
        free(didx);
        return;
    }

    /* Validate every DIDX embedded .wem stream inside DATA */
    for (size_t k = 0; k < didx_count; k++) {
        if (!data_chunk || (uint64_t)didx[k].offset + (uint64_t)didx[k].size > (uint64_t)data_chunk_len) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     "DIDX media %u offset/size (%u + %u) exceeds DATA chunk (%u bytes).",
                     didx[k].id, didx[k].offset, didx[k].size, data_chunk_len);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_DIDX_OUT_OF_BOUNDS", rel, 0, msg);
        } else {
            char why[256];
            if (!validate_wem_bytes(data_chunk + didx[k].offset, didx[k].size, why, sizeof(why))) {
                char msg[320];
                snprintf(msg, sizeof(msg), "Embedded DIDX media %u is invalid: %s.", didx[k].id, why);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_WEM_INVALID_FORMAT", rel, 0, msg);
            }
        }
    }

    /* Parse & topologically audit HIRC */
    if (hirc_chunk && hirc_chunk_len >= 4) {
        uint32_t count = wm_le32(hirc_chunk);
        hirc_obj_t *objs = count ? (hirc_obj_t *)calloc(count, sizeof(*objs)) : NULL;
        size_t hpos = 4;
        uint32_t parsed = 0;
        int hirc_ok = 1;

        for (uint32_t i = 0; i < count; i++) {
            if (hpos + 9 > hirc_chunk_len) { hirc_ok = 0; break; }
            uint8_t otype = hirc_chunk[hpos];
            uint32_t osize = wm_le32(hirc_chunk + hpos + 1);
            if (osize < 4 || osize > hirc_chunk_len - (hpos + 5)) { hirc_ok = 0; break; }
            uint32_t oid = wm_le32(hirc_chunk + hpos + 5);
            if (objs) {
                objs[i].type = otype;
                objs[i].id = oid;
                objs[i].body = hirc_chunk + hpos + 9;
                objs[i].body_len = osize - 4u;
            }
            hpos += 5ull + (size_t)osize;
            parsed++;
        }

        if (!hirc_ok || parsed != count) {
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_HIRC_CORRUPT", rel, 0,
                        "Truncated or malformed HIRC object table in Wwise .bnk.");
        } else if (objs) {
            for (uint32_t i = 0; i < count; i++) {
                const hirc_obj_t *o = &objs[i];

                if (o->type == 2u) {
                    /* CAkSound (v113): u32 pluginId (+0), u8 streamType (+4), u32 sourceId (+5), u32 fileId (+9) */
                    if (o->body_len >= 9) {
                        uint32_t plugin = wm_le32(o->body);
                        uint8_t stream_type = o->body[4];
                        uint32_t media_id = wm_le32(o->body + 5);
                        /* Skip synthesizer/silence plugins (low 16-bit type == 2 && company == 0, e.g. 0x00650002) */
                        int is_vorbis_adpcm_pcm = ((plugin & 0xFFFFu) == 1u);
                        if (is_vorbis_adpcm_pcm && media_id != 0u) {
                            int in_didx = 0;
                            for (size_t k = 0; k < didx_count; k++) {
                                if (didx[k].id == media_id) { in_didx = 1; break; }
                            }
                            if (!in_didx) {
                                int wem_idx = find_wem_file_for_id(ctx, media_id);
                                if (wem_idx < 0) {
                                    /* Embedded streamType == 0 MUST exist in DIDX or mod .wem */
                                    if (stream_type == 0 || !ctx->core || !ctx->core->has_doom_install) {
                                        char msg[320];
                                        snprintf(msg, sizeof(msg),
                                                 "HIRC CAkSound 0x%08x references missing media ID %u (not in DIDX or mod .wem files).",
                                                 o->id, media_id);
                                        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_MISSING_MEDIA", rel, 0, msg);
                                    }
                                } else {
                                    size_t wlen = 0;
                                    const unsigned char *wbytes = df_audit_read_file(ctx, (size_t)wem_idx, &wlen);
                                    char why[256];
                                    if (!validate_wem_bytes(wbytes, wlen, why, sizeof(why))) {
                                        char msg[320];
                                        snprintf(msg, sizeof(msg), "Referenced .wem '%s' is invalid: %s.",
                                                 ctx->files[wem_idx].rel_path, why);
                                        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_WEM_INVALID_FORMAT",
                                                    ctx->files[wem_idx].rel_path, 0, msg);
                                    }
                                }
                            }
                        }
                    }
                } else if (o->type == 3u) {
                    /* CAkAction (v113): u16 ulActionType (+0), u32 idExt (+2) */
                    if (o->body_len >= 6) {
                        unsigned act_type = wm_le16(o->body);
                        uint32_t target_id = wm_le32(o->body + 2);
                        int tidx = find_hirc_idx(objs, count, target_id);
                        if (tidx >= 0) {
                            if (tidx >= (int)i) {
                                char msg[320];
                                snprintf(msg, sizeof(msg),
                                         "Wwise HIRC CAkAction 0x%08x (index %u) precedes its target 0x%08x (index %d): violates post-order HIRC topological sort.",
                                         o->id, i, target_id, tidx);
                                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_HIRC_TOPOLOGY_ORDER", rel, 0, msg);
                            }
                            /* Play action is 0x04xx (e.g. 0x0403): MUST NOT target type 7 CAkActorMixer! */
                            if ((act_type & 0xFF00u) == 0x0400u && objs[tidx].type == 7u) {
                                char msg[320];
                                snprintf(msg, sizeof(msg),
                                         "Wwise HIRC Play CAkAction 0x%08x (type 0x%04x) targets type-7 CAkActorMixer 0x%08x directly (plays complete silence in Wwise v113; target a CAkSound or CAkRanSeqCntr/CAkSwitchCntr).",
                                         o->id, act_type, target_id);
                                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_PLAY_TARGETS_ACTOR_MIXER", rel, 0, msg);
                            }
                        }
                    }
                } else if (o->type == 4u) {
                    /* CAkEvent (v113): u32/u8 actionCount followed by u32 actionIds[] */
                    if (o->body_len >= 5) {
                        uint32_t acount = 0;
                        size_t aoff = 0;
                        /* Wwise v113 serializes CAkEvent action list count as u32le (or u8 in v120+); support u32le v113! */
                        uint32_t c32 = wm_le32(o->body);
                        if (c32 > 0 && 4ull + (uint64_t)c32 * 4ull == (uint64_t)o->body_len) {
                            acount = c32;
                            aoff = 4;
                        } else if (o->body[0] > 0 && 1ull + (uint64_t)o->body[0] * 4ull == (uint64_t)o->body_len) {
                            acount = o->body[0];
                            aoff = 1;
                        }
                        for (uint32_t a = 0; a < acount; a++) {
                            uint32_t aid = wm_le32(o->body + aoff + a * 4u);
                            int aidx = find_hirc_idx(objs, count, aid);
                            if (aidx < 0) {
                                char msg[256];
                                snprintf(msg, sizeof(msg),
                                         "Wwise HIRC CAkEvent 0x%08x references missing CAkAction 0x%08x.",
                                         o->id, aid);
                                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_MISSING_ACTION", rel, 0, msg);
                            } else if (aidx >= (int)i) {
                                char msg[320];
                                snprintf(msg, sizeof(msg),
                                         "Wwise HIRC CAkEvent 0x%08x (index %u) precedes its CAkAction 0x%08x (index %d): violates post-order HIRC topological sort.",
                                         o->id, i, aid, aidx);
                                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BNK_HIRC_TOPOLOGY_ORDER", rel, 0, msg);
                            }
                        }
                    }
                } else if (o->type == 5u || o->type == 6u || o->type == 7u || o->type == 9u) {
                    check_container_children_postorder(ctx, rel, objs, count, i);
                }
            }
        }
        free(objs);
    }

    free(didx);
}

/* ---------------- 5. BSW v23 .bswf & Mandatory Companion FMT_DXT5 .bimage ---------------- */

static int find_companion_bswf_bimage(const df_audit_ctx_t *ctx, const char *bswf_rel)
{
    /* Match same stem .bimage anywhere in the mod (e.g. movies/foo.bimage, images/swf/foo.bimage,
     * assets/generated/image/.../foo.bimage) */
    const char *base = strrchr(bswf_rel, '/');
    base = base ? base + 1 : bswf_rel;
    size_t stem_len = strlen(base);
    if (stem_len > 5 && df_audit_ends_with_ci(base, ".bswf")) stem_len -= 5;

    char want_leaf[260];
    snprintf(want_leaf, sizeof(want_leaf), "%.*s.bimage", (int)stem_len, base);

    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *r = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(r, ".bimage")) continue;
        const char *rb = strrchr(r, '/');
        rb = rb ? rb + 1 : r;
        if (_stricmp(rb, want_leaf) == 0) return (int)i;
    }
    return -1;
}

static void check_bswf(df_audit_ctx_t *ctx, size_t file_idx)
{
    const char *rel = ctx->files[file_idx].rel_path;
    size_t n = 0;
    const unsigned char *d = df_audit_read_file(ctx, file_idx, &n);
    if (!d || n < 26 || wm_be32(d) != 0x42535717u) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BSWF_INVALID_HEADER", rel, 0,
                    "Invalid .bswf binary: DOOM 2016 requires 26-byte BSW v23 header starting with big-endian magic 0x42535717 ('BSW\\x17').");
        return;
    }

    float fw = wm_bef(d + 0x08);
    float fh = wm_bef(d + 0x0C);
    unsigned fps = wm_be16(d + 0x10);
    uint32_t atlas_w = wm_be32(d + 0x12);
    uint32_t atlas_h = wm_be32(d + 0x16);

    if (!(fw > 0.0f && fh > 0.0f) || fps == 0 || atlas_w == 0 || atlas_h == 0) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BSWF_INVALID_HEADER", rel, 0,
                    "BSW v23 header has zero/invalid frame dimensions, frameRate, or packImage dimensions.");
    }

    int bimg_idx = find_companion_bswf_bimage(ctx, rel);
    if (bimg_idx < 0) {
        df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BSWF_MISSING_ATLAS_BIMAGE", rel, 0,
                    "BSW v23 .bswf is missing its mandatory companion FMT_DXT5 .bimage atlas (idSWF::LoadImage requires a companion .bimage even for vector-only movies).");
    } else {
        size_t got = 0;
        const unsigned char *hdr = df_audit_peek_prefix(ctx, (size_t)bimg_idx, 42, &got);
        unsigned fmt = (hdr && got >= 33) ? (unsigned)hdr[32] : 0u;
        if (!hdr || got < 42 || wm_be32(hdr + 4) != 0x074d4942u ||
            (fmt != 11u && fmt != 23u)) {
            char msg[320];
            snprintf(msg, sizeof(msg),
                     "Companion SWF atlas '%s' must be a 4x4 block-compressed BIM v7 .bimage in FMT_DXT5/BC3 (11) or FMT_BC7 (23) format (got %u).",
                     ctx->files[bimg_idx].rel_path, fmt);
            df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_BSWF_ATLAS_NOT_DXT5",
                        ctx->files[bimg_idx].rel_path, 0, msg);
        }
    }
}

void df_audit_run_layer3_world_media(df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;
        if (df_audit_ends_with_ci(rel, ".bcm")) {
            check_bcm8(ctx, i);
        } else if (is_aas_extension(rel)) {
            check_aas2(ctx, i);
        } else if (df_audit_ends_with_ci(rel, ".sbsp") || df_audit_ends_with_ci(rel, ".ambientsh")) {
            check_sbsp_and_ambientsh(ctx, i);
        } else if (df_audit_ends_with_ci(rel, ".bnk")) {
            check_bnk(ctx, i);
        } else if (df_audit_ends_with_ci(rel, ".wem")) {
            size_t wlen = 0;
            const unsigned char *wbytes = df_audit_read_file(ctx, i, &wlen);
            char why[256];
            if (!validate_wem_bytes(wbytes, wlen, why, sizeof(why))) {
                char msg[320];
                snprintf(msg, sizeof(msg), "Standalone .wem audio stream is invalid: %s.", why);
                df_diag_add(ctx->diags, 3, DF_SEV_ERROR, "L3_WEM_INVALID_FORMAT", rel, 0, msg);
            }
        } else if (df_audit_ends_with_ci(rel, ".bswf")) {
            check_bswf(ctx, i);
        }
    }
}
