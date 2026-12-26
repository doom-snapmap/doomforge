/* audit_7layer_test.c -- End-to-end verification of the sidecar-free 7-Layer
 * Offline idTech 6 Build-Check across clean hybrid mods, synthetic fault fixtures
 * for all 7 layers, deterministic --fix auto-repair, and real-mod timing benchmarks.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/df_core.h"
#include "audit/df_audit.h"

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
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static void ensure_parent_dirs(const char *full_path)
{
    char tmp[1200];
    strncpy_s(tmp, sizeof(tmp), full_path, _TRUNCATE);
    for (char *p = tmp; *p; p++) {
        if (*p == '/' || *p == '\\') {
            char save = *p;
            *p = '\0';
            if (strlen(tmp) > 3) CreateDirectoryA(tmp, NULL);
            *p = save;
        }
    }
}

static void write_bytes(const char *base_dir, const char *rel, const void *data, size_t len)
{
    char full[1200];
    snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; p++) if (*p == '/') *p = '\\';
    ensure_parent_dirs(full);
    FILE *fp = NULL;
    if (fopen_s(&fp, full, "wb") == 0 && fp) {
        if (len > 0) fwrite(data, 1, len, fp);
        fclose(fp);
    }
}

static void write_str(const char *base_dir, const char *rel, const char *s)
{
    write_bytes(base_dir, rel, s, strlen(s));
}

static void delete_rel(const char *base_dir, const char *rel)
{
    char full[1200];
    snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; p++) if (*p == '/') *p = '\\';
    DeleteFileA(full);
}

static int has_code(const df_diag_list_t *list, const char *code)
{
    for (size_t i = 0; i < list->count; i++) {
        if (list->items[i].code && strcmp(list->items[i].code, code) == 0) return 1;
    }
    return 0;
}

static void put_be16(unsigned char *p, unsigned v)
{
    p[0] = (unsigned char)(v >> 8);
    p[1] = (unsigned char)(v & 0xffu);
}

static void put_le16(unsigned char *p, unsigned v)
{
    p[0] = (unsigned char)(v & 0xffu);
    p[1] = (unsigned char)(v >> 8);
}

static void put_be32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v >> 24);
    p[1] = (unsigned char)((v >> 16) & 0xffu);
    p[2] = (unsigned char)((v >> 8) & 0xffu);
    p[3] = (unsigned char)(v & 0xffu);
}

static void put_le32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v & 0xffu);
    p[1] = (unsigned char)((v >> 8) & 0xffu);
    p[2] = (unsigned char)((v >> 16) & 0xffu);
    p[3] = (unsigned char)(v >> 24);
}

static void put_bef(unsigned char *p, float f)
{
    uint32_t u = 0;
    memcpy(&u, &f, sizeof(u));
    put_be32(p, u);
}

/* ---------------- Binary Fixture Synthesizers ---------------- */

/* 1. .bmd6skl with configurable joint count nj (16 = valid, 12 = 8 < nj < 24 SIMD pad fault). */
static void emit_bmd6skl(const char *mod_dir, const char *rel, unsigned nj)
{
    unsigned pj = (nj + 7u) & ~7u;
    unsigned base = 32;
    unsigned ptbl = base + pj * 40;
    uint32_t data_sz = ptbl + nj * 2 + 16;

    unsigned char buf[4096];
    memset(buf, 0, sizeof(buf));
    memcpy(buf, "\x0e\x02\x53\x4d", 4);
    put_be32(buf + 4, 1);
    put_be32(buf + 8, data_sz);

    unsigned char *b = buf + 12;
    put_be16(b + 2, nj);
    put_be16(b + 4, 0);
    put_be16(b + 8, base);
    put_be16(b + 12, ptbl);

    for (unsigned j = 0; j < nj; j++) {
        put_bef(b + base + j * 16 + 12, 1.0f); /* identity quat w = 1 => local Y is (0, 1, 0) */
        put_bef(b + base + pj * 16 + j * 12 + 0, 1.0f);
        put_bef(b + base + pj * 16 + j * 12 + 4, 1.0f);
        put_bef(b + base + pj * 16 + j * 12 + 8, 1.0f);
        put_bef(b + base + pj * 28 + j * 12 + 2, (float)j * 8.0f);
        int16_t par = (j == 0) ? -1 : (int16_t)(j - 1);
        put_be16(b + ptbl + j * 2, (unsigned)(uint16_t)par);
    }

    size_t pos = 12 + data_sz;
    for (unsigned j = 0; j < nj; j++) {
        char jname[32];
        if (j == 0) strcpy_s(jname, sizeof(jname), "origin");
        else if (j == 1) strcpy_s(jname, sizeof(jname), "pelvis");
        else if (j == 2) strcpy_s(jname, sizeof(jname), "spine");
        else if (j == 3) strcpy_s(jname, sizeof(jname), "arm_r");
        else if (j == 4) strcpy_s(jname, sizeof(jname), "elbow_r");
        else snprintf(jname, sizeof(jname), "pad_%u", j);
        uint32_t sl = (uint32_t)strlen(jname);
        put_le32(buf + pos, sl);
        memcpy(buf + pos + 4, jname, sl);
        pos += 4 + sl;
    }
    write_bytes(mod_dir, rel, buf, pos);
}

/* 2. .bmd6anim with configurable numFrames */
static void emit_bmd6anim(const char *mod_dir, const char *rel, unsigned num_frames)
{
    const char *skl = "mods/audtst01/marauder.bmd6skl";
    uint32_t sl = (uint32_t)strlen(skl);
    size_t head = 44 + sl;
    unsigned char blob[512];
    memset(blob, 0, sizeof(blob));
    uint32_t blob_sz = 256;
    put_be32(blob + 8, blob_sz);
    put_be16(blob + 0x10, num_frames);
    put_be16(blob + 0x12, 30);
    put_be16(blob + 0x14, 1);
    put_be16(blob + 0x16, 0xC0);
    put_be16(blob + 0x18, 0xC0);
    put_be16(blob + 0x1A, 0xB8);
    put_be16(blob + 0x90, 1);
    for (int m = 0; m < 8; m++) put_be16(blob + 0x94 + (size_t)m * 2, 0x22);
    blob[0x90 + 0x22] = 0;
    put_be16(blob + 0xC0, 0x000D);
    put_be16(blob + 0xC2, 0x0010);
    unsigned char *set0 = blob + 0xD0;
    for (int k = 0; k < 4; k++) {
        put_be16(set0 + k * 2, 48);
        put_be16(set0 + 8 + k * 2, 48);
        put_be16(set0 + 16 + k * 2, 48);
    }
    put_be16(set0 + 32, 48);
    put_be16(set0 + 36, num_frames);

    unsigned char out[768];
    memset(out, 0, sizeof(out));
    memcpy(out, "\x26\x02\x41\x4d", 4);
    put_le32(out + 12, sl);
    memcpy(out + 16, skl, sl);
    put_be32(out + head - 4, blob_sz);
    memcpy(out + head, blob, blob_sz);
    write_bytes(mod_dir, rel, out, head + blob_sz);
}

/* 2b. Minimal skinned .bmd6model header referencing mods/<salt>/marauder.bmd6skl */
static void emit_bmd6model(const char *mod_dir, const char *rel, const char *salt)
{
    char skl_ref[128];
    snprintf(skl_ref, sizeof(skl_ref), "mods/%s/marauder.bmd6skl", salt);
    uint32_t sl = (uint32_t)strlen(skl_ref);
    unsigned char buf[256];
    memset(buf, 0, sizeof(buf));
    put_be32(buf + 0, 0x2b024d4du);
    put_le32(buf + 12, sl);
    memcpy(buf + 16, skl_ref, sl);
    put_be32(buf + 252, 0x2b024d4du);
    write_bytes(mod_dir, rel, buf, sizeof(buf));
}

/* 3. BIM v7 .bimage in FMT_DXT5 (11) or FMT_RGBA8 (3) with controllable alpha card cutout pixels */
static void emit_bimage_dxt5(const char *mod_dir, const char *rel, unsigned fmt, int make_alpha_card)
{
    /* 8x8 image = 4 BC3 4x4 blocks (64 bytes) or 256 RGBA8 bytes */
    unsigned w = 8, h = 8;
    uint32_t payload_sz = (fmt == 11) ? 64u : 256u;
    unsigned char buf[512];
    memset(buf, 0, sizeof(buf));

    put_be32(buf + 0, 0);
    put_be32(buf + 4, 0x074d4942u); /* BIM v7 */
    put_be32(buf + 8, 0);           /* TEXTURE_TYPE_2D */
    put_be32(buf + 16, w);
    put_be32(buf + 20, h);
    put_be32(buf + 24, 1);          /* 1 mip level */
    buf[32] = (unsigned char)fmt;

    /* 20-byte mip-0 header at +42 */
    put_be32(buf + 42 + 0, 0);
    put_be32(buf + 42 + 4, 0);
    put_be32(buf + 42 + 8, w);
    put_be32(buf + 42 + 12, h);
    put_be32(buf + 42 + 16, payload_sz);

    unsigned char *pix = buf + 62;
    if (fmt == 11) {
        /* 4 BC3 blocks: each 16-byte block = [alpha0, alpha1, 6B alpha idx, 8B BC1 color] */
        for (int blk = 0; blk < 4; blk++) {
            unsigned char *b = pix + blk * 16;
            if (make_alpha_card && blk < 2) {
                /* 50% of image transparent (alpha0=0, alpha1=0 -> 32 pixels with alpha=0 < 16) */
                b[0] = 0;
                b[1] = 0;
            } else {
                /* Opaque pixels (alpha0=255, alpha1=255 -> pixels with alpha=255 > 240) */
                b[0] = 255;
                b[1] = 255;
            }
            put_le16(b + 8, 0xF800u);
            put_le16(b + 10, 0xF800u);
        }
    } else {
        for (unsigned i = 0; i < w * h; i++) {
            pix[i * 4 + 0] = 200;
            pix[i * 4 + 1] = 60;
            pix[i * 4 + 2] = 40;
            pix[i * 4 + 3] = (make_alpha_card && i < 32) ? 0 : 255;
        }
    }
    write_bytes(mod_dir, rel, buf, 62 + payload_sz);
}

/* 4. BCM8 collision binary (.bcm) */
static void emit_bcm8(const char *mod_dir, const char *rel, uint32_t mat_mask0, uint32_t mat_mask1, int overflow_bitset)
{
    /* 1 area (outer_nodes = 0 -> areas = 1) */
    uint32_t c0 = 1;                             /* 1 inner node (16B) */
    uint32_t c1 = 0;                             /* 0 refs */
    uint32_t c2 = mat_mask1 ? 2u : 1u;           /* 1 or 2 materials (16B each) */
    uint32_t c3 = overflow_bitset ? 7500u : 1u;  /* 7500 polygons => >938B bitset (>928B ceiling!) */
    uint32_t c4 = 0, c5 = 0, c6 = 0, c7 = 0, c8 = 0;

    static const uint32_t strides[9] = { 16, 2, 16, 16, 2, 4, 16, 16, 16 };
    uint32_t counts[9] = { c0, c1, c2, c3, c4, c5, c6, c7, c8 };
    uint32_t starts[9];
    uint32_t cur = 112;
    for (int t = 0; t < 9; t++) {
        while ((cur % strides[t]) != 0) cur++;
        starts[t] = cur;
        cur += counts[t] * strides[t];
    }
    uint32_t area_len = cur;
    uint32_t union_mask = mat_mask0 | mat_mask1;

    size_t total_sz = 57 + 4 + 4 + 32 + area_len + 4;
    unsigned char *buf = (unsigned char *)calloc(1, total_sz);
    if (!buf) return;

    memcpy(buf + 0, "BCM8", 4);
    put_bef(buf + 12, 1.0f);
    put_bef(buf + 16, 1.0f);
    put_bef(buf + 20, 1.0f);
    /* bounds [-64,-64,0] .. [64,64,128] at +25..+48 */
    put_bef(buf + 25, -64.0f); put_bef(buf + 29, -64.0f); put_bef(buf + 33, 0.0f);
    put_bef(buf + 37,  64.0f); put_bef(buf + 41,  64.0f); put_bef(buf + 45, 128.0f);
    put_be32(buf + 49, union_mask);

    put_be32(buf + 57, 0); /* 0 outer BSP nodes */
    put_be32(buf + 61, 1); /* 1 area */

    unsigned char *ahdr = buf + 65;
    put_be32(ahdr + 0, area_len);
    put_be32(ahdr + 4, 32);
    memcpy(ahdr + 8, buf + 25, 24);

    unsigned char *body = ahdr + 32;
    put_be32(body + 0, area_len);
    put_be32(body + 4, area_len);
    memcpy(body + 8, buf + 25, 24);
    for (int t = 0; t < 9; t++) {
        put_be32(body + 36 + t * 8, counts[t]);
        put_be32(body + 40 + t * 8, starts[t]);
    }
    put_be32(body + 108, union_mask);

    /* Inner node 0: terminal axis = -1 */
    put_be16(body + starts[0], 0xFFFFu);
    /* Material table rows */
    put_be32(body + starts[2] + 0, mat_mask0);
    if (mat_mask1) put_be32(body + starts[2] + 16, mat_mask1);

    memcpy(buf + total_sz - 4, "BCM8", 4);
    write_bytes(mod_dir, rel, buf, total_sz);
    free(buf);
}

/* 5. AAS2 navigation binary (.baas_*) with configurable lump-6 numNodes */
static void emit_aas2(const char *mod_dir, const char *rel, uint32_t num_nodes)
{
    static const uint32_t rec_sz[22] = {
        16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
    };
    size_t lump_bytes = 0;
    for (int l = 0; l < 22; l++) {
        uint32_t cnt = (l == 6) ? num_nodes : 2u;
        lump_bytes += 4ull + (size_t)cnt * (size_t)rec_sz[l];
    }
    size_t total = 394 + lump_bytes;
    unsigned char *buf = (unsigned char *)calloc(1, total);
    if (!buf) return;

    memcpy(buf, "2SAA", 4);
    buf[4] = 3;
    buf[5] = 29;

    size_t pos = 394;
    for (int l = 0; l < 22; l++) {
        uint32_t cnt = (l == 6) ? num_nodes : 2u;
        put_be32(buf + pos, cnt);
        pos += 4ull + (size_t)cnt * (size_t)rec_sz[l];
    }
    write_bytes(mod_dir, rel, buf, total);
    free(buf);
}

/* 6. Wwise v113 .wem (24-byte WAVEFORMATEXTENSIBLE PCM16 cbSize=6) + .bnk */
static size_t build_valid_pcm16_wem(unsigned char *out)
{
    /* RIFF(12) + fmt (8+24) + data(8+16) = 68 bytes */
    memset(out, 0, 68);
    memcpy(out + 0, "RIFF", 4);
    put_le32(out + 4, 60);
    memcpy(out + 8, "WAVE", 4);
    memcpy(out + 12, "fmt ", 4);
    put_le32(out + 16, 24);
    put_le16(out + 20, 0xFFFEu); /* WAVEFORMATEXTENSIBLE */
    put_le16(out + 22, 1);       /* 1 channel */
    put_le32(out + 24, 48000);   /* 48 kHz */
    put_le32(out + 28, 96000);   /* byte rate */
    put_le16(out + 32, 2);       /* blockAlign = 2*ch */
    put_le16(out + 34, 16);      /* 16-bit */
    put_le16(out + 36, 6);       /* cbSize = 6 (idModWavToWem) */
    put_le16(out + 38, 0);       /* uValidBitsPerSample = 0 */
    put_le32(out + 40, 4);       /* dwChannelMask */
    memcpy(out + 44, "data", 4);
    put_le32(out + 48, 16);
    return 68;
}

/* mode 0 = clean post-order, 1 = Play targets type-7 ActorMixer, 2 = forward-ref topological error, 3 = missing media */
static void emit_wwise_bnk(const char *mod_dir, const char *rel, int mode)
{
    unsigned char wem[68];
    size_t wem_len = build_valid_pcm16_wem(wem);

    unsigned char buf[1024];
    memset(buf, 0, sizeof(buf));
    size_t pos = 0;

    /* BKHD v113 */
    memcpy(buf + pos, "BKHD", 4);
    put_le32(buf + pos + 4, 16);
    put_le32(buf + pos + 8, 113);        /* version 113 */
    put_le32(buf + pos + 12, 0x11223344);/* bank id */
    pos += 24;

    if (mode != 3) {
        /* DIDX (1 entry: media_id = 777) */
        memcpy(buf + pos, "DIDX", 4);
        put_le32(buf + pos + 4, 12);
        put_le32(buf + pos + 8, 777);
        put_le32(buf + pos + 12, 0);
        put_le32(buf + pos + 16, (uint32_t)wem_len);
        pos += 20;

        /* DATA */
        memcpy(buf + pos, "DATA", 4);
        put_le32(buf + pos + 4, (uint32_t)wem_len);
        memcpy(buf + pos + 8, wem, wem_len);
        pos += 8 + wem_len;
    }

    /* HIRC objects:
     * Sound:      type=2, id=0x1001, plugin=0x00010001, stream=0, media=777, file=777 (size=4+13=17)
     * ActorMixer: type=7, id=0x1002, body=[u32 numChilds=1, u32 child=0x1001] (size=4+8=12)
     * Action:     type=3, id=0x1003, actType=0x0403 (Play), target=(mode==1 ? 0x1002 : 0x1001) (size=4+6=10)
     * Event:      type=4, id=0x1004, count=1, action=0x1003 (size=4+8=12)
     */
    unsigned char rec_snd[5 + 17];
    rec_snd[0] = 2;
    put_le32(rec_snd + 1, 17);
    put_le32(rec_snd + 5, 0x1001);
    put_le32(rec_snd + 9, 0x00010001u);
    rec_snd[13] = 0;
    put_le32(rec_snd + 14, 777);
    put_le32(rec_snd + 18, 777);

    unsigned char rec_mix[5 + 12];
    rec_mix[0] = 7;
    put_le32(rec_mix + 1, 12);
    put_le32(rec_mix + 5, 0x1002);
    put_le32(rec_mix + 9, 1);
    put_le32(rec_mix + 13, 0x1001);

    unsigned char rec_act[5 + 10];
    rec_act[0] = 3;
    put_le32(rec_act + 1, 10);
    put_le32(rec_act + 5, 0x1003);
    put_le16(rec_act + 9, 0x0403u); /* Play */
    put_le32(rec_act + 11, (mode == 1) ? 0x1002u : 0x1001u);

    unsigned char rec_evt[5 + 12];
    rec_evt[0] = 4;
    put_le32(rec_evt + 1, 12);
    put_le32(rec_evt + 5, 0x1004);
    put_le32(rec_evt + 9, 1);
    put_le32(rec_evt + 13, 0x1003);

    uint32_t hirc_len = 4 + (uint32_t)(sizeof(rec_snd) + sizeof(rec_mix) + sizeof(rec_act) + sizeof(rec_evt));
    memcpy(buf + pos, "HIRC", 4);
    put_le32(buf + pos + 4, hirc_len);
    put_le32(buf + pos + 8, 4);
    size_t hpos = pos + 12;

    if (mode == 2) {
        /* Topological fault: Event & ActorMixer placed BEFORE Action & Sound! */
        memcpy(buf + hpos, rec_evt, sizeof(rec_evt)); hpos += sizeof(rec_evt);
        memcpy(buf + hpos, rec_mix, sizeof(rec_mix)); hpos += sizeof(rec_mix);
        memcpy(buf + hpos, rec_act, sizeof(rec_act)); hpos += sizeof(rec_act);
        memcpy(buf + hpos, rec_snd, sizeof(rec_snd)); hpos += sizeof(rec_snd);
    } else {
        /* Valid post-order: Sound -> ActorMixer -> Action -> Event */
        memcpy(buf + hpos, rec_snd, sizeof(rec_snd)); hpos += sizeof(rec_snd);
        memcpy(buf + hpos, rec_mix, sizeof(rec_mix)); hpos += sizeof(rec_mix);
        memcpy(buf + hpos, rec_act, sizeof(rec_act)); hpos += sizeof(rec_act);
        memcpy(buf + hpos, rec_evt, sizeof(rec_evt)); hpos += sizeof(rec_evt);
    }

    write_bytes(mod_dir, rel, buf, hpos);
}

/* 7. BSW v23 .bswf (26-byte header, magic 0x42535717) */
static void emit_bswf(const char *mod_dir, const char *rel)
{
    unsigned char buf[32];
    memset(buf, 0, sizeof(buf));
    put_be32(buf + 0x00, 0x42535717u); /* BSW v23 */
    put_be32(buf + 0x04, 1);
    put_bef(buf + 0x08, 1920.0f);
    put_bef(buf + 0x0C, 1080.0f);
    put_be16(buf + 0x10, 60);
    put_be32(buf + 0x12, 128);
    put_be32(buf + 0x16, 4);
    write_bytes(mod_dir, rel, buf, 30);
}

/* Populate a complete clean hybrid mod where map-modules/ coexists with entities/,
 * materials/, meshes/, images/, sounds/, movies/, ragdolls, wounds, and scripts!
 */
static void populate_clean_hybrid_mod(const char *mod_dir, const char *salt)
{
    remove_tree_ascii(mod_dir);

    char mj[512];
    snprintf(mj, sizeof(mj),
             "{\n"
             "  \"name\": \"Hybrid 7-Layer Verification Mod\",\n"
             "  \"author\": \"Doomforge\",\n"
             "  \"version\": \"1.0.0\",\n"
             "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"%s\" }\n"
             "}\n", salt);
    write_str(mod_dir, "mod.json", mj);

    /* Coexisting map-modules/ + snapModuleInfo + world binaries */
    write_str(mod_dir, "map-modules/arena_hub.decl",
              "{\n"
              "\tedit = {\n"
              "\t\tportals = {\n"
              "\t\t\tnum = 1;\n"
              "\t\t\titem[0] = { name = \"snap_portal_0\"; };\n"
              "\t\t};\n"
              "\t}\n"
              "}\n");
    write_str(mod_dir, "decls/snapmoduleinfo/arena_hub.decl",
              "{\n"
              "\tedit = {\n"
              "\t\trenderMemoryKB = 120;\n"
              "\t\tcollisionMemoryKB = 40;\n"
              "\t}\n"
              "}\n");
    emit_bcm8(mod_dir, "map-modules/arena_hub.bcm", 0x01u, 0x18u, 0);
    emit_aas2(mod_dir, "map-modules/arena_hub.baas_monster48", 3);
    emit_aas2(mod_dir, "map-modules/arena_hub.baas_botplayer", 3);

    /* Skeleton (16 joints), mesh, animation (20 frames), gameplay md6Def + *_snapeditor.md6 */
    emit_bmd6skl(mod_dir, "meshes/marauder.bmd6skl", 16);
    emit_bmd6model(mod_dir, "meshes/marauder.bmd6model", salt);
    emit_bmd6anim(mod_dir, "animations/marauder_idle.bmd6anim", 20);

    char md6_play[640], md6_ed[640];
    snprintf(md6_play, sizeof(md6_play),
             "{\n"
             "\tinit {\n"
             "\t\tmesh \"meshes/marauder.md6mesh\"\n"
             "\t}\n"
             "\tprops {\n"
             "\t\tprop \"_info\" {\n"
             "\t\t\ttag \"axe_fx\" {\n"
             "\t\t\t\tparent \"arm_r\"\n"
             "\t\t\t}\n"
             "\t\t}\n"
             "\t}\n"
             "\tevents {\n"
             "\t\tanim \"animations/marauder_idle.md6anim\" {\n"
             "\t\t\tevent \"ae_sound\" {\n"
             "\t\t\t\tframe 5\n"
             "\t\t\t\trow 0\n"
             "\t\t\t}\n"
             "\t\t}\n"
             "\t}\n"
             "}\n");
    snprintf(md6_ed, sizeof(md6_ed),
             "{\n"
             "\tinit {\n"
             "\t\tmesh \"meshes/marauder.md6mesh\"\n"
             "\t}\n"
             "\tprops {\n"
             "\t\tprop \"_info\" {\n"
             "\t\t\ttag \"axe_fx\" {\n"
             "\t\t\t\tparent \"arm_r\"\n"
             "\t\t\t}\n"
             "\t\t}\n"
             "\t}\n"
             "}\n");
    write_str(mod_dir, "meshes/marauder.md6.decl", md6_play);
    write_str(mod_dir, "meshes/marauder_snapeditor.md6.decl", md6_ed);

    /* Clean Rule-46 Graphics SDK layered material + opaque BC3 texture */
    emit_bimage_dxt5(mod_dir, "images/axe_albedo.bimage", 11, 0);
    char mat_axe[320];
    snprintf(mat_axe, sizeof(mat_axe),
             "{\n"
             "\ttype layered\n"
             "\tlayer1 \"mods/%s/axe_albedo.tga\"\n"
             "}\n", salt);
    write_str(mod_dir, "materials/axe_mat.decl", mat_axe);

    /* Clean articulatedFigure ragdoll (child-local-Y = (0,1,0), anchor distance = 0 <= 25.1 u) */
    char af_txt[768];
    snprintf(af_txt, sizeof(af_txt),
             "{\n"
             "settings {\n"
             "\tmodel \"mods/%s/marauder.md6\"\n"
             "}\n"
             "body \"body_arm\" {\n"
             "\tjoint \"arm_r\"\n"
             "\torigin ( 0, 0, 24 )\n"
             "}\n"
             "body \"body_elbow\" {\n"
             "\tjoint \"elbow_r\"\n"
             "\torigin ( 0, 0, 32 )\n"
             "}\n"
             "hinge \"elbow_hinge\" {\n"
             "\tbody1 \"body_elbow\"\n"
             "\tbody2 \"body_arm\"\n"
             "\tanchor joint( \"elbow_r\" )\n"
             "\taxis ( 0, 1, 0 )\n"
             "}\n"
             "}\n", salt);
    write_str(mod_dir, "decls/articulatedfigure/marauder_af.decl", af_txt);

    /* Clean local parent + derived entityDef */
    write_str(mod_dir, "entities/marauder_base.decl",
              "{\n"
              "\tedit = {\n"
              "\t}\n"
              "}\n");
    char ent_ctrl[256];
    snprintf(ent_ctrl, sizeof(ent_ctrl),
             "{\n"
             "\tinherit = \"mods/%s/marauder_base\";\n"
             "\tedit = {\n"
             "\t}\n"
             "}\n", salt);
    write_str(mod_dir, "entities/marauder_ctrl.decl", ent_ctrl);

    /* Clean Wwise v113 .bnk */
    emit_wwise_bnk(mod_dir, "sounds/marauder_sfx.bnk", 0);

    /* Clean BSW v23 .bswf + companion FMT_DXT5 .bimage in Rule-46 movies/ folder */
    emit_bswf(mod_dir, "movies/visor.bswf");
    emit_bimage_dxt5(mod_dir, "images/visor.bimage", 11, 0);

    /* Clean Co-op safe Lua script */
    write_str(mod_dir, "scripts/main.lua",
              "api = 1\n"
              "on.map_start(function()\n"
              "    if net.is_host() then\n"
              "        net.set_var(\"ready\", true)\n"
              "    end\n"
              "end)\n");
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char work_root[MAX_PATH + 64];
    char mod_dir[MAX_PATH + 96];
    GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    snprintf(work_root, sizeof(work_root), "%sdf_audit7_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    snprintf(mod_dir, sizeof(mod_dir), "%s\\mod_a", work_root);
    remove_tree_ascii(work_root);

    df_core_ctx_t core;
    df_diag_list_t init_diags;
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, NULL, NULL, &init_diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&init_diags);

    df_audit_opts_t full_opts = { 1, 0, 0, 7 };

    /* -------------------------------------------------------------------------
     * TEST 1: Clean Hybrid Mod (map-modules/ coexisting with all asset folders!)
     * ------------------------------------------------------------------------- */
    populate_clean_hybrid_mod(mod_dir, "audtst01");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        int ok = df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags);
        if (!ok) {
            for (size_t i = 0; i < diags.count; i++) {
                fprintf(stderr, "unexpected hybrid diag [%s] %s: %s\n",
                        diags.items[i].code, diags.items[i].file, diags.items[i].message);
            }
        }
        CHECK(ok == 1, "Clean hybrid mod passed all 7 layers");
        CHECK(rep.layers_executed == 7, "Executed all 7 layers");
        CHECK(rep.budget.render_models_used > 0, "Layer 7 projected render models > 0");

        /* Verify sidecar-free: df_audit_mod must NOT have created .studio/ on a raw mod folder! */
        char studio_probe[1200];
        snprintf(studio_probe, sizeof(studio_probe), "%s\\.studio", mod_dir);
        CHECK(GetFileAttributesA(studio_probe) == INVALID_FILE_ATTRIBUTES,
              "Sidecar-free audit did NOT create .studio directory on raw mod folder");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 2: Layer 1 Faults (Bad Salt & Missing api = 1) + --fix Auto-Repair
     * ------------------------------------------------------------------------- */
    write_str(mod_dir, "mod.json",
              "{\n"
              "  \"name\": \"Bad Salt Mod\",\n"
              "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"BAD_SALT!\" }\n"
              "}\n");
    write_str(mod_dir, "scripts/main.lua",
              "on.map_start(function() end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        CHECK(df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags) == 0, "L1 faults fail audit");
        CHECK(has_code(&diags, "L1_INVALID_MOD_SALT"), "Caught L1_INVALID_MOD_SALT");
        CHECK(has_code(&diags, "L1_LUA_MISSING_API_1"), "Caught L1_LUA_MISSING_API_1");
        df_diag_list_free(&diags);

        /* Now test --fix on missing api = 1 with restored salt audtst01 */
        write_str(mod_dir, "mod.json",
                  "{\n"
                  "  \"name\": \"Repairable Mod\",\n"
                  "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"audtst01\" }\n"
                  "}\n");
        df_diag_list_init(&diags);
        df_audit_opts_t fix_opts = { 1, 0, 1, 7 };
        int fixed_ok = df_audit_mod(&core, mod_dir, &fix_opts, &rep, &diags);
        CHECK(fixed_ok == 1, "--fix repaired missing api = 1 and passed re-audit");
        CHECK(rep.fixes_applied >= 1, "fixes_applied >= 1");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 3: Layer 2 Faults (inherit, zero_color2 + FX_RENDERPARM exemption,
     *         idDeclAF ragdoll rules, 20-sphere wound3PosA..T rules)
     *         WITH map-modules/ PRESENT (proving zero mutual-exclusion skip!)
     * ------------------------------------------------------------------------- */
    populate_clean_hybrid_mod(mod_dir, "audtst01");
    /* 3a. Missing inherit parent + dead zero_color2 basicemissive */
    write_str(mod_dir, "entities/broken_inh.decl",
              "{\n"
              "\tinherit = \"mods/audtst01/nonexistent_parent_def\";\n"
              "\tedit = {}\n"
              "}\n");
    write_str(mod_dir, "materials/dead_glow.decl",
              "{\n"
              "\tstageprogram\t\"basicemissive\"\n"
              "\tcolor2\t{ 0, 0, 0, 1 }\n"
              "}\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        CHECK(df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags) == 0,
              "L2 faults caught even while map-modules/ coexists in mod");
        CHECK(has_code(&diags, "L2_MISSING_INHERIT_PARENT"), "Caught L2_MISSING_INHERIT_PARENT");
        CHECK(has_code(&diags, "L2_ZERO_COLOR2"), "Caught dead basicemissive L2_ZERO_COLOR2");
        df_diag_list_free(&diags);

        /* Verify FX_RENDERPARM exemption (Wolf/Marauder dynamic emissive pattern!) */
        delete_rel(mod_dir, "entities/broken_inh.decl");
        write_str(mod_dir, "effects/wolf_emissive_driver.decl",
                  "{\n"
                  "\tedit = {\n"
                  "\t\teditEvents = {\n"
                  "\t\t\tnum = 1;\n"
                  "\t\t\titem[0] = {\n"
                  "\t\t\t\ttype = \"FX_RENDERPARM\";\n"
                  "\t\t\t\trenderParm = \"color2\";\n"
                  "\t\t\t};\n"
                  "\t\t};\n"
                  "\t}\n"
                  "}\n");
        df_diag_list_init(&diags);
        int exempt_ok = df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags);
        CHECK(!has_code(&diags, "L2_ZERO_COLOR2"),
              "FX_RENDERPARM color2 driver exempted basicemissive zero_color2 without false positive");
        CHECK(exempt_ok == 1, "Wolf/Marauder FX_RENDERPARM emissive passed");
        df_diag_list_free(&diags);
        delete_rel(mod_dir, "effects/wolf_emissive_driver.decl");

        /* Without FX_RENDERPARM, --fix repairs zero_color2 automatically! */
        df_diag_list_init(&diags);
        df_audit_opts_t fix_opts = { 1, 0, 1, 7 };
        CHECK(df_audit_mod(&core, mod_dir, &fix_opts, &rep, &diags) == 1,
              "--fix repaired dead zero_color2 material");
        df_diag_list_free(&diags);
    }

    /* 3b. idDeclAF ragdoll faults + 20-sphere wound3Pos faults */
    populate_clean_hybrid_mod(mod_dir, "audtst01");
    write_str(mod_dir, "decls/articulatedfigure/marauder_af.decl",
              "{\n"
              "settings {\n"
              "\tmodel \"mods/audtst01/marauder.md6\"\n"
              "}\n"
              "body \"origin\" {\n"
              "\tjoint \"origin\"\n"
              "\torigin ( 0, 0, 0 )\n"
              "}\n"
              "body \"world\" {\n"
              "\tjoint \"pelvis\"\n"
              "\torigin ( 0, 0, 8 )\n"
              "}\n"
              "body \"body_elbow\" {\n"
              "\tjoint \"elbow_r\"\n"
              "\torigin ( 0, 0, 32 )\n"
              "}\n"
              "hinge \"bad_hinge\" {\n"
              "\tbody1 \"body_elbow\"\n"
              "\tbody2 \"world\"\n"
              "\tanchor ( 100, 0, 32 )\n"
              "\taxis ( 1, 0, 0 )\n"
              "}\n"
              "}\n");
    write_str(mod_dir, "materials/bad_wound_cap.decl",
              "{\n"
              "\tusewoundclip 0\n"
              "\twound3PosZ { 0, 0, 0, 1 }\n"
              "}\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        df_audit_opts_t l2_opts = { 0, 0, 0, 2 };
        CHECK(df_audit_mod(&core, mod_dir, &l2_opts, &rep, &diags) == 0, "L2 AF & wound faults fail audit");
        CHECK(has_code(&diags, "L2_AF_FORBIDDEN_BODY_NAME"), "Caught forbidden 'origin'/'world' AF body names");
        CHECK(has_code(&diags, "L2_AF_HINGE_AXIS_MISALIGNED"), "Caught child-local-Y hinge axis |cos| < 0.99");
        CHECK(has_code(&diags, "L2_AF_ANCHOR_DISTANCE_EXCEEDED"), "Caught > 25.1 u AF constraint anchor stretch");
        CHECK(has_code(&diags, "L2_WOUND_PARM_INVALID"), "Caught invalid wound3PosZ outside wound3PosA..T");
        CHECK(has_code(&diags, "L2_WOUND_MISSING_PREPASS"), "Caught usewoundclip 0 without prezdrawwound");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 4: Layer 3 Rig, Alpha-Card Hazard (--fix), World, Audio & SWF Faults
     * ------------------------------------------------------------------------- */
    populate_clean_hybrid_mod(mod_dir, "audtst01");

    /* 4a. Opaque alpha-card hazard on BC3 texture + --fix alphatest auto-repair! */
    emit_bimage_dxt5(mod_dir, "images/axe_albedo.bimage", 11, 1); /* 50% alpha=0, 50% alpha=255 */
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        CHECK(df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags) == 0,
              "Marauder-style opaque alpha-card hazard caught via bcn_decode");
        CHECK(has_code(&diags, "L3_OPAQUE_ALPHA_CARD_HAZARD"), "Caught L3_OPAQUE_ALPHA_CARD_HAZARD");
        df_diag_list_free(&diags);

        df_diag_list_init(&diags);
        df_audit_opts_t fix_opts = { 1, 0, 1, 7 };
        int fixed_ok = df_audit_mod(&core, mod_dir, &fix_opts, &rep, &diags);
        CHECK(fixed_ok == 1, "--fix added alphatest 0.5 to look layered material and cleared alpha-card hazard");
        df_diag_list_free(&diags);
    }

    /* 4b. Missing *_snapeditor.md6 socket, last_row_frame, 8 < nj < 24 SIMD pad,
     *     BCM8 0x9400 & >928B, AAS2 numNodes < 2, Wwise ActorMixer Play + HIRC order, BSWF missing .bimage */
    populate_clean_hybrid_mod(mod_dir, "audtst01");
    emit_bmd6skl(mod_dir, "meshes/marauder.bmd6skl", 12); /* 8 < 12 < 24 SIMD pad corruption! */
    write_str(mod_dir, "meshes/marauder.md6.decl",
              "{\n"
              "\tinit {\n"
              "\t\tmesh \"meshes/marauder.md6mesh\"\n"
              "\t}\n"
              "\tprops {\n"
              "\t\tprop \"_info\" {\n"
              "\t\t\ttag \"axe_fx\" {\n"
              "\t\t\t\tparent \"arm_r\"\n"
              "\t\t\t}\n"
              "\t\t}\n"
              "\t}\n"
              "\tevents {\n"
              "\t\tanim \"animations/marauder_idle.md6anim\" {\n"
              "\t\t\tevent \"ae_sound\" {\n"
              "\t\t\t\tframe 19\n"
              "\t\t\t}\n"
              "\t\t}\n"
              "\t}\n"
              "}\n");
    write_str(mod_dir, "meshes/marauder_snapeditor.md6.decl",
              "{\n"
              "\tinit {\n"
              "\t\tmesh \"meshes/marauder.md6mesh\"\n"
              "\t}\n"
              "}\n"); /* missing axe_fx socket on *_snapeditor.md6! */
    unsigned char bad_sbsp[32] = { 'B', 'A', 'D', 0x00 };
    write_bytes(mod_dir, "map-modules/bad_room.sbsp", bad_sbsp, sizeof(bad_sbsp));
    emit_bcm8(mod_dir, "map-modules/bad_bits.bcm", 0x9401u, 0, 1); /* 0x9400 bit + >928B bitset! */
    emit_aas2(mod_dir, "map-modules/arena_hub.baas_monster48", 1); /* numNodes = 1 < 2! */
    emit_wwise_bnk(mod_dir, "sounds/bad_mixer.bnk", 1);       /* Play -> type-7 CAkActorMixer */
    emit_wwise_bnk(mod_dir, "sounds/bad_topo.bnk", 2);        /* forward-ref HIRC topological fault */
    emit_wwise_bnk(mod_dir, "sounds/bad_media.bnk", 3);       /* missing DIDX/.wem media */
    delete_rel(mod_dir, "images/visor.bimage");               /* missing companion .bswf .bimage */

    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        df_audit_opts_t l3_opts = { 0, 0, 0, 3 };
        CHECK(df_audit_mod(&core, mod_dir, &l3_opts, &rep, &diags) == 0, "L3 binary faults fail audit");
        CHECK(has_code(&diags, "L3_MD6_SIMD_JOINT_PAD_HAZARD"), "Caught 8 < nj < 24 DecodeMD6Anim SIMD pad corruption");
        CHECK(has_code(&diags, "L3_MD6_LAST_ROW_FRAME"), "Caught frame == numFrames - 1 last_row_frame");
        CHECK(has_code(&diags, "L3_SNAPEDITOR_MISSING_SOCKET"), "Caught missing socket tag on *_snapeditor.md6");
        CHECK(has_code(&diags, "L3_BCM8_FORBIDDEN_SURFACE_BITS"), "Caught BCM8 0x9400 forbidden surface bits");
        CHECK(has_code(&diags, "L3_BCM8_BITSET_OVERFLOW"), "Caught BCM8 > 928 B visited-bitset overflow");
        CHECK(has_code(&diags, "L3_AAS2_NUM_NODES_LT_2"), "Caught AAS2 numNodes < 2 crash gate");
        CHECK(has_code(&diags, "L3_SBSP_CORRUPT"), "Caught invalid SBSP acoustic BSP header");
        CHECK(has_code(&diags, "L3_BNK_PLAY_TARGETS_ACTOR_MIXER"), "Caught Wwise Play targeting type-7 CAkActorMixer");
        CHECK(has_code(&diags, "L3_BNK_HIRC_TOPOLOGY_ORDER"), "Caught Wwise HIRC forward-ref topological fault");
        CHECK(has_code(&diags, "L3_BNK_MISSING_MEDIA"), "Caught Wwise missing DIDX/.wem media");
        CHECK(has_code(&diags, "L3_BSWF_MISSING_ATLAS_BIMAGE"), "Caught missing companion .bswf .bimage");
        df_diag_list_free(&diags);

        /* Verify non-DXT5 companion .bimage is also caught */
        emit_bimage_dxt5(mod_dir, "images/visor.bimage", 3, 0); /* FMT_RGBA8 = 3 instead of FMT_DXT5 = 11 */
        df_diag_list_init(&diags);
        df_audit_mod(&core, mod_dir, &l3_opts, &rep, &diags);
        CHECK(has_code(&diags, "L3_BSWF_ATLAS_NOT_DXT5"), "Caught non-DXT5 companion .bswf .bimage");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 5: Layer 4 Multi-Mod Collision Detection Across mods_root
     * ------------------------------------------------------------------------- */
    {
        char mods_root_sim[MAX_PATH + 96];
        char m1[MAX_PATH + 112], m2[MAX_PATH + 112];
        snprintf(mods_root_sim, sizeof(mods_root_sim), "%s\\sim_mods_root", work_root);
        snprintf(m1, sizeof(m1), "%s\\mod_one", mods_root_sim);
        snprintf(m2, sizeof(m2), "%s\\mod_two", mods_root_sim);

        populate_clean_hybrid_mod(m1, "audcol01");
        populate_clean_hybrid_mod(m2, "audcol01"); /* Colliding salt in sibling installed mod! */

        df_core_ctx_t col_core = core;
        strncpy_s(col_core.mods_root, sizeof(col_core.mods_root), mods_root_sim, _TRUNCATE);
        df_diag_list_t diags;
        df_diag_list_init(&diags);

        df_audit_opts_t l4_opts = { 0, 1, 0, 4 };
        df_audit_report_t rep;
        CHECK(df_audit_mod(&col_core, m1, &l4_opts, &rep, &diags) == 0,
              "Layer 4 check_all_installed fails on colliding sibling mod in mods_root");
        CHECK(has_code(&diags, "L4_CROSS_MOD_SALT_COLLISION"), "Caught L4_CROSS_MOD_SALT_COLLISION");

        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 6: Layer 6 Audit Integration + Layer 7 Shadow-Atlas & 5-Meter Budget
     * ------------------------------------------------------------------------- */
    populate_clean_hybrid_mod(mod_dir, "audtst01");
    /* Build a snapModule with 150 omni shadow lights = 900 shadow-atlas slices (> 819 GL, <= 1024 VK) */
    {
        char *big_mod = (char *)malloc(32768);
        if (big_mod) {
            size_t off = (size_t)snprintf(big_mod, 32768,
                                          "{\n\tedit = {\n\t\tlights = {\n\t\t\tnum = 150;\n");
            for (int l = 0; l < 150; l++) {
                off += (size_t)snprintf(big_mod + off, 32768 - off,
                                        "\t\t\titem[%d] = { className = \"idLight\"; };\n", l);
            }
            snprintf(big_mod + off, 32768 - off, "\t\t};\n\t}\n}\n");
            write_str(mod_dir, "map-modules/arena_hub.decl", big_mod);
            free(big_mod);
        }

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_report_t rep;
        int ok6 = df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags);
        if (!ok6) {
            for (size_t i = 0; i < diags.count; i++) {
                if (diags.items[i].severity == DF_SEV_ERROR) {
                    fprintf(stderr, "test6 err [%s] %s: %s\n",
                            diags.items[i].code, diags.items[i].file, diags.items[i].message);
                }
            }
        }
        CHECK(ok6 == 1,
              "Layer 7 shadow-atlas warning stays warning while reporting exact GL/VK flags");
        CHECK(rep.budget.shadow_atlas_slices_used >= 900u, "Computed >= 900 shadow-atlas slices");
        CHECK(rep.budget.exceeds_gl_shadow_cap_819 == 1, "Flagged exceeds_gl_shadow_cap_819 == 1");
        CHECK(rep.budget.exceeds_vk_shadow_cap_1024 == 0, "exceeds_vk_shadow_cap_1024 == 0 at 900 slices");
        CHECK(has_code(&diags, "L7_SHADOW_ATLAS_GL_CAP"), "Emitted L7_SHADOW_ATLAS_GL_CAP warning");
        df_diag_list_free(&diags);

        /* Also verify Layer 6 co-op fault integration through df_audit_mod */
        write_str(mod_dir, "scripts/main.lua",
                  "api = 1\n"
                  "on.map_start(function()\n"
                  "    if net.is_client() then entity.spawn(\"ai/imp\") end\n"
                  "end)\n");
        df_diag_list_init(&diags);
        CHECK(df_audit_mod(&core, mod_dir, &full_opts, &rep, &diags) == 0,
              "df_audit_mod check_coop=1 caught Layer 6 client authority fault");
        CHECK(has_code(&diags, "L6_CLIENT_AUTHORITY_FAULT"), "Caught L6_CLIENT_AUTHORITY_FAULT via df_audit_mod");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 7: Read-Only Timing Benchmark on %LOCALAPPDATA%\snapmap-plus\mods
     *         (< 600 ms cold / < 150 ms warm)
     * ------------------------------------------------------------------------- */
    if (core.mods_root[0]) {
        char pat[1300];
        snprintf(pat, sizeof(pat), "%s\\*", core.mods_root);
        WIN32_FIND_DATAA fd;
        HANDLE h = FindFirstFileA(pat, &fd);
        char real_mod[1300] = {0};
        if (h != INVALID_HANDLE_VALUE) {
            do {
                if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
                if (fd.cFileName[0] == '.') continue;
                char cand_mj[1350];
                snprintf(cand_mj, sizeof(cand_mj), "%s\\%s\\mod.json", core.mods_root, fd.cFileName);
                if (GetFileAttributesA(cand_mj) != INVALID_FILE_ATTRIBUTES) {
                    snprintf(real_mod, sizeof(real_mod), "%s\\%s", core.mods_root, fd.cFileName);
                    /* Prefer a rich Rule-46 built demon/weapon pack when available */
                    if (_stricmp(fd.cFileName, "dark-ages-demons") == 0 ||
                        _stricmp(fd.cFileName, "eternal-weapons") == 0 ||
                        _stricmp(fd.cFileName, "doom3-weapons") == 0) {
                        break;
                    }
                }
            } while (FindNextFileA(h, &fd));
            FindClose(h);
        }

        if (real_mod[0]) {
            df_audit_opts_t bench_opts = { 0, 0, 0, 7 }; /* strictly read-only */
            df_audit_report_t cold_rep, warm_rep;
            df_diag_list_t cdiags, wdiags;
            df_diag_list_init(&cdiags);
            df_diag_list_init(&wdiags);

            df_audit_mod(&core, real_mod, &bench_opts, &cold_rep, &cdiags);
            df_audit_mod(&core, real_mod, &bench_opts, &warm_rep, &wdiags);

            printf("benchmark [%s]: cold = %.2f ms, warm = %.2f ms (files = %zu)\n",
                   real_mod, cold_rep.elapsed_ms, warm_rep.elapsed_ms, cold_rep.build.file_count);

            CHECK(cold_rep.elapsed_ms < 600.0, "Real installed mod cold 7-layer audit < 600 ms");
            CHECK(warm_rep.elapsed_ms < 150.0, "Real installed mod warm 7-layer audit < 150 ms");

            char studio_probe[1350];
            snprintf(studio_probe, sizeof(studio_probe), "%s\\.studio", real_mod);
            CHECK(GetFileAttributesA(studio_probe) == INVALID_FILE_ATTRIBUTES,
                  "Read-only benchmark left installed mod folder 100% untouched");

            df_diag_list_free(&cdiags);
            df_diag_list_free(&wdiags);
        }
    }

    df_core_shutdown(&core);
    remove_tree_ascii(work_root);

    printf("audit_7layer_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
