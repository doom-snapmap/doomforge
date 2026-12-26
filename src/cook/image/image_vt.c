/* image_vt.c -- DOOM 2016 MEGA2 v2 (.mega2) + .vmtr virtual-texture page
 * pyramid compiler and HDP (JPEG XR) page reader/decoder.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "image_internal.h"

/* Declarations from third_party/idjxr/hdp.c (already linked into doomforge_lib.lib). */
typedef struct hdp_hdr {
    int subversion;
    int overlap;
    int rbswap;
    int alpha;
    int cf;
    int bd;
    int trimflex;
} hdp_hdr;

typedef struct hdp_enc {
    int qp_y;
    int qp_uv;
    int qp_a;
    int subband;
    int cf_internal;
} hdp_enc;

int hdp_decode(const unsigned char *stream, int len, const hdp_hdr *p, int w, int h, int bRGB, unsigned char *out);
int hdp_encode(const unsigned char *in, const hdp_hdr *p, const hdp_enc *e, int w, int h, int bRGB, unsigned char *outbuf, int cap);

static uint32_t rd_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t rd_le64(const uint8_t *p)
{
    return (uint64_t)rd_le32(p) | ((uint64_t)rd_le32(p + 4) << 32);
}

static void wr_le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static void wr_le64(uint8_t *p, uint64_t v)
{
    wr_le32(p, (uint32_t)v);
    wr_le32(p + 4, (uint32_t)(v >> 32));
}

static uint16_t rd_be16(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static void wr_be16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v >> 8);
    p[1] = (uint8_t)v;
}

static int hdp_chroma_qp(int q)
{
    if (q < 16) return 2 * q;
    if (q <= 48) return (q + 18 < 255) ? (q + 18) : 255;
    return (q + 20 < 255) ? (q + 20) : 255;
}

static void build_square_level_table(uint32_t square, df_mega2_level_t out_levels[DF_MEGA2_LEVELS])
{
    uint32_t col = (square - 1u) % 4u;
    uint32_t row = (square - 1u) / 4u;
    uint32_t first = 0u;
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) {
        uint32_t w = (DF_MEGA2_SQ_PAGES >> L);
        if (w < 1u) w = 1u;
        out_levels[L].x = (col * DF_MEGA2_SQ_PAGES) >> L;
        out_levels[L].y = (row * DF_MEGA2_SQ_PAGES) >> L;
        out_levels[L].w = w;
        out_levels[L].h = w;
        out_levels[L].first_cell = first;
        out_levels[L].cell_count = w * w;
        first += w * w;
    }
}

static uint8_t encode_srgb_byte(float linear)
{
    if (linear <= 0.0f) return 0;
    if (linear >= 1.0f) return 255;
    float v = (linear <= 0.0031308f) ? (12.92f * linear) : (1.055f * powf(linear, 1.0f / 2.4f) - 0.055f);
    int q = (int)(v * 255.0f + 0.5f);
    return (uint8_t)(q < 0 ? 0 : (q > 255 ? 255 : q));
}

static uint8_t *resize_rgba8_bilinear(const uint8_t *src, uint32_t sw, uint32_t sh, uint32_t dw, uint32_t dh)
{
    uint8_t *dst = (uint8_t *)malloc((size_t)dw * dh * 4u);
    if (!dst) return NULL;
    if (sw == dw && sh == dh) {
        memcpy(dst, src, (size_t)dw * dh * 4u);
        return dst;
    }
    for (uint32_t y = 0; y < dh; ++y) {
        float fy = (((float)y + 0.5f) * (float)sh / (float)dh) - 0.5f;
        int y0 = (int)floorf(fy);
        float ty = fy - (float)y0;
        int y1 = y0 + 1;
        if (y0 < 0) y0 = 0;
        if (y0 >= (int)sh) y0 = (int)sh - 1;
        if (y1 < 0) y1 = 0;
        if (y1 >= (int)sh) y1 = (int)sh - 1;
        for (uint32_t x = 0; x < dw; ++x) {
            float fx = (((float)x + 0.5f) * (float)sw / (float)dw) - 0.5f;
            int x0 = (int)floorf(fx);
            float tx = fx - (float)x0;
            int x1 = x0 + 1;
            if (x0 < 0) x0 = 0;
            if (x0 >= (int)sw) x0 = (int)sw - 1;
            if (x1 < 0) x1 = 0;
            if (x1 >= (int)sw) x1 = (int)sw - 1;
            const uint8_t *p00 = src + ((size_t)y0 * sw + (uint32_t)x0) * 4u;
            const uint8_t *p10 = src + ((size_t)y0 * sw + (uint32_t)x1) * 4u;
            const uint8_t *p01 = src + ((size_t)y1 * sw + (uint32_t)x0) * 4u;
            const uint8_t *p11 = src + ((size_t)y1 * sw + (uint32_t)x1) * 4u;
            uint8_t *o = dst + ((size_t)y * dw + x) * 4u;
            for (int c = 0; c < 4; ++c) {
                float top = (float)p00[c] * (1.0f - tx) + (float)p10[c] * tx;
                float bot = (float)p01[c] * (1.0f - tx) + (float)p11[c] * tx;
                int v = (int)(top * (1.0f - ty) + bot * ty + 0.5f);
                o[c] = (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v));
            }
        }
    }
    return dst;
}

typedef struct vt_planes_level_s {
    uint32_t w;
    uint32_t h;
    uint8_t *plane[3]; /* each w * h * 4 bytes */
} vt_planes_level_t;

static void free_planes_level(vt_planes_level_t *lv)
{
    for (int k = 0; k < 3; ++k) {
        free(lv->plane[k]);
        lv->plane[k] = NULL;
    }
    lv->w = lv->h = 0;
}

static int downsample_planes_box(const vt_planes_level_t *prev, vt_planes_level_t *next)
{
    memset(next, 0, sizeof(*next));
    uint32_t pw = prev->w, ph = prev->h;
    uint32_t nw = (pw + 1u) / 2u;
    uint32_t nh = (ph + 1u) / 2u;
    if (nw < 1u) nw = 1u;
    if (nh < 1u) nh = 1u;
    next->w = nw;
    next->h = nh;
    for (int k = 0; k < 3; ++k) {
        next->plane[k] = (uint8_t *)malloc((size_t)nw * nh * 4u);
        if (!next->plane[k]) {
            free_planes_level(next);
            return 0;
        }
        const uint8_t *src = prev->plane[k];
        uint8_t *dst = next->plane[k];
        for (uint32_t y = 0; y < nh; ++y) {
            uint32_t y0 = (2u * y < ph) ? (2u * y) : (ph - 1u);
            uint32_t y1 = (2u * y + 1u < ph) ? (2u * y + 1u) : (ph - 1u);
            for (uint32_t x = 0; x < nw; ++x) {
                uint32_t x0 = (2u * x < pw) ? (2u * x) : (pw - 1u);
                uint32_t x1 = (2u * x + 1u < pw) ? (2u * x + 1u) : (pw - 1u);
                const uint8_t *p0 = src + ((size_t)y0 * pw + x0) * 4u;
                const uint8_t *p1 = src + ((size_t)y0 * pw + x1) * 4u;
                const uint8_t *p2 = src + ((size_t)y1 * pw + x0) * 4u;
                const uint8_t *p3 = src + ((size_t)y1 * pw + x1) * 4u;
                uint8_t *o = dst + ((size_t)y * nw + x) * 4u;
                for (int c = 0; c < 4; ++c) {
                    o[c] = (uint8_t)(((uint32_t)p0[c] + p1[c] + p2[c] + p3[c] + 2u) >> 2u);
                }
            }
        }
    }
    return 1;
}

static void cut_tile_128_with_border(const vt_planes_level_t *lv, uint32_t L, uint32_t cx, uint32_t cy,
                                     uint8_t out_tile[3][128 * 128 * 4])
{
    int sq_size = (int)(DF_MEGA2_SQ_TEXELS >> L);
    if (sq_size < 1) sq_size = 1;
    int max_x = ((int)lv->w < sq_size ? (int)lv->w : sq_size) - 1;
    int max_y = ((int)lv->h < sq_size ? (int)lv->h : sq_size) - 1;

    for (int ty = 0; ty < 128; ++ty) {
        int uy = (int)cy * (int)DF_MEGA2_PAGE_PAYLOAD - (int)DF_MEGA2_PAGE_BORDER + ty;
        if (uy < 0) uy = 0;
        if (uy > max_y) uy = max_y;
        for (int tx = 0; tx < 128; ++tx) {
            int ux = (int)cx * (int)DF_MEGA2_PAGE_PAYLOAD - (int)DF_MEGA2_PAGE_BORDER + tx;
            if (ux < 0) ux = 0;
            if (ux > max_x) ux = max_x;
            size_t si = ((size_t)(uint32_t)uy * lv->w + (uint32_t)ux) * 4u;
            size_t di = ((size_t)ty * 128u + (uint32_t)tx) * 4u;
            for (int k = 0; k < 3; ++k) {
                memcpy(out_tile[k] + di, lv->plane[k] + si, 4u);
            }
        }
    }
}

static int encode_vt_page(const uint8_t tile[3][128 * 128 * 4], uint8_t *scratch, int scratch_cap,
                          uint8_t **out_page, size_t *out_len)
{
    hdp_hdr hdr;
    hdr.subversion = 1;
    hdr.overlap = 1;
    hdr.rbswap = 0;
    hdr.alpha = 1;
    hdr.cf = 7;
    hdr.bd = 1;
    hdr.trimflex = 0;

    int q = 0x1E; /* stock page quality 30 */
    while (q < 0xFE) {
        hdp_enc enc;
        enc.qp_y = q;
        enc.qp_uv = hdp_chroma_qp(q);
        enc.qp_a = q;
        enc.subband = 1;     /* SB_NO_FLEXBITS */
        enc.cf_internal = 3; /* YUV_444 */

        int l0 = hdp_encode(tile[0], &hdr, &enc, 128, 128, 1, scratch, scratch_cap / 3);
        int l1 = hdp_encode(tile[1], &hdr, &enc, 128, 128, 1, scratch + (scratch_cap / 3), scratch_cap / 3);
        int l2 = hdp_encode(tile[2], &hdr, &enc, 128, 128, 1, scratch + 2 * (scratch_cap / 3), scratch_cap / 3);
        if (l0 < 0 || l1 < 0 || l2 < 0) return 0;

        if (l0 <= 0xFFFF && l1 <= 0xFFFF && l2 <= 0xFFFF) {
            size_t total = 16u + (size_t)l0 + (size_t)l1 + (size_t)l2;
            uint8_t *pg = (uint8_t *)malloc(total);
            if (!pg) return 0;
            pg[0] = (uint8_t)q;
            pg[1] = (uint8_t)q;
            pg[2] = (uint8_t)q;
            pg[3] = 0x04u; /* FLAG_P3_LZ4 */
            wr_be16(pg + 4, (uint16_t)l0);
            wr_be16(pg + 6, (uint16_t)l1);
            wr_be16(pg + 8, (uint16_t)l2);
            wr_be16(pg + 10, 0u);
            wr_be16(pg + 12, 0u);
            pg[14] = 0x60u; /* STOCK_ABSENT = ABSENT_COVER_CONST | ABSENT_P3 */
            pg[15] = 0xFFu;
            memcpy(pg + 16u, scratch, (size_t)l0);
            memcpy(pg + 16u + (size_t)l0, scratch + (scratch_cap / 3), (size_t)l1);
            memcpy(pg + 16u + (size_t)l0 + (size_t)l1, scratch + 2 * (scratch_cap / 3), (size_t)l2);
            *out_page = pg;
            *out_len = total;
            return 1;
        }
        q += 2;
    }
    return 0;
}

static void derive_family_logical_name(const char *out_mega2_path, const char *material_logical_path, char *out_fam, size_t cap)
{
    if (!cap) return;
    out_fam[0] = '\0';
    if (out_mega2_path && out_mega2_path[0]) {
        char norm[1024];
        size_t n = strlen(out_mega2_path);
        if (n >= sizeof(norm)) n = sizeof(norm) - 1u;
        for (size_t i = 0; i < n; ++i) {
            char c = out_mega2_path[i];
            if (c == '\\') c = '/';
            if (c >= 'A' && c <= 'Z') c = (char)(c + 32);
            norm[i] = c;
        }
        norm[n] = '\0';
        char *vt = strstr(norm, "virtualtextures/");
        if (!vt) vt = strstr(norm, "virtual-textures/");
        const char *start = NULL;
        if (vt) {
            start = strchr(vt, '/') + 1;
        } else {
            const char *slash = strrchr(norm, '/');
            start = slash ? (slash + 1) : norm;
        }
        snprintf(out_fam, cap, "%s", start);
        char *ext = strstr(out_fam, ".mega2");
        if (ext) *ext = '\0';
        size_t fl = strlen(out_fam);
        if (fl > 4 && strncmp(out_fam + fl - 4, "_sq1", 4) == 0) {
            out_fam[fl - 4] = '\0';
        } else if (fl > 5 && strncmp(out_fam + fl - 5, "_sq16", 5) == 0) {
            out_fam[fl - 5] = '\0';
        }
        if (out_fam[0]) return;
    }
    if (material_logical_path && material_logical_path[0]) {
        snprintf(out_fam, cap, "%s", material_logical_path);
        return;
    }
    snprintf(out_fam, cap, "mods/doomforg/vt_family");
}

int df_cook_vt_family(const df_cook_vt_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->albedo_path || !req->albedo_path[0] ||
        !req->out_mega2_path || !req->out_mega2_path[0] ||
        !req->out_vmtr_path || !req->out_vmtr_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VT_INVALID_REQ", "", 0,
                    "df_cook_vt_family requires albedo_path, out_vmtr_path, and out_mega2_path.");
        return 0;
    }

    uint8_t *albedo_raw = NULL;
    int aw = 0, ah = 0;
    if (!df_image_load_rgba8(req->albedo_path, &albedo_raw, &aw, &ah, diags)) return 0;

    /* Clamp and align slot dimensions to whole 120x120 pages inside one 256-page (30,720-texel) node. */
    uint32_t rect_w = (uint32_t)aw;
    uint32_t rect_h = (uint32_t)ah;
    if (rect_w > 30720u) rect_w = 30720u;
    if (rect_h > 30720u) rect_h = 30720u;
    uint32_t slot_w = ((rect_w + DF_MEGA2_PAGE_PAYLOAD - 1u) / DF_MEGA2_PAGE_PAYLOAD) * DF_MEGA2_PAGE_PAYLOAD;
    uint32_t slot_h = ((rect_h + DF_MEGA2_PAGE_PAYLOAD - 1u) / DF_MEGA2_PAGE_PAYLOAD) * DF_MEGA2_PAGE_PAYLOAD;
    if (slot_w < DF_MEGA2_PAGE_PAYLOAD) slot_w = DF_MEGA2_PAGE_PAYLOAD;
    if (slot_h < DF_MEGA2_PAGE_PAYLOAD) slot_h = DF_MEGA2_PAGE_PAYLOAD;

    uint8_t *albedo = resize_rgba8_bilinear(albedo_raw, (uint32_t)aw, (uint32_t)ah, rect_w, rect_h);
    free(albedo_raw);
    if (!albedo) return 0;

    uint8_t *normal = NULL;
    if (req->normal_path && req->normal_path[0]) {
        uint8_t *nraw = NULL; int nw = 0, nh = 0;
        if (!df_image_load_rgba8(req->normal_path, &nraw, &nw, &nh, diags)) { free(albedo); return 0; }
        normal = resize_rgba8_bilinear(nraw, (uint32_t)nw, (uint32_t)nh, rect_w, rect_h);
        free(nraw);
        if (!normal) { free(albedo); return 0; }
    }

    uint8_t *specular = NULL;
    if (req->specular_path && req->specular_path[0]) {
        uint8_t *sraw = NULL; int sw = 0, sh = 0;
        if (!df_image_load_rgba8(req->specular_path, &sraw, &sw, &sh, diags)) {
            free(albedo); free(normal); return 0;
        }
        specular = resize_rgba8_bilinear(sraw, (uint32_t)sw, (uint32_t)sh, rect_w, rect_h);
        free(sraw);
        if (!specular) { free(albedo); free(normal); return 0; }
    }

    uint8_t *smoothness = NULL;
    if (req->smoothness_path && req->smoothness_path[0]) {
        uint8_t *graw = NULL; int gw = 0, gh = 0;
        if (!df_image_load_rgba8(req->smoothness_path, &graw, &gw, &gh, diags)) {
            free(albedo); free(normal); free(specular); return 0;
        }
        smoothness = resize_rgba8_bilinear(graw, (uint32_t)gw, (uint32_t)gh, rect_w, rect_h);
        free(graw);
        if (!smoothness) { free(albedo); free(normal); free(specular); return 0; }
    }

    vt_planes_level_t pyramid[DF_MEGA2_LEVELS];
    memset(pyramid, 0, sizeof(pyramid));
    pyramid[0].w = slot_w;
    pyramid[0].h = slot_h;
    for (int k = 0; k < 3; ++k) {
        pyramid[0].plane[k] = (uint8_t *)malloc((size_t)slot_w * slot_h * 4u);
        if (!pyramid[0].plane[k]) {
            free(albedo); free(normal); free(specular); free(smoothness);
            free_planes_level(&pyramid[0]);
            return 0;
        }
    }

    /* Populate L0 composite planes (edge-clamping rect_w x rect_h out to slot_w x slot_h). */
    for (uint32_t y = 0; y < slot_h; ++y) {
        uint32_t sy = (y < rect_h) ? y : (rect_h - 1u);
        for (uint32_t x = 0; x < slot_w; ++x) {
            uint32_t sx = (x < rect_w) ? x : (rect_w - 1u);
            size_t si = ((size_t)sy * rect_w + sx) * 4u;
            size_t di = ((size_t)y * slot_w + x) * 4u;

            uint8_t nx = normal ? normal[si + 0] : 128u;
            uint8_t ny = normal ? normal[si + 1] : 128u;
            uint8_t sr = specular ? specular[si + 0] : 10u;
            uint8_t sg = specular ? specular[si + 1] : 10u;
            uint8_t sb = specular ? specular[si + 2] : 10u;
            uint8_t sm = 0u;
            if (smoothness) {
                uint8_t raw_g = smoothness[si + 0];
                if (req->roughness_input) {
                    sm = encode_srgb_byte(1.0f - ((float)raw_g / 255.0f));
                } else {
                    sm = raw_g;
                }
            }

            /* Plane 0: albedo RGB | normal X */
            pyramid[0].plane[0][di + 0] = albedo[si + 0];
            pyramid[0].plane[0][di + 1] = albedo[si + 1];
            pyramid[0].plane[0][di + 2] = albedo[si + 2];
            pyramid[0].plane[0][di + 3] = nx;

            /* Plane 1: specular RGB | normal Y */
            pyramid[0].plane[1][di + 0] = sr;
            pyramid[0].plane[1][di + 1] = sg;
            pyramid[0].plane[1][di + 2] = sb;
            pyramid[0].plane[1][di + 3] = ny;

            /* Plane 2: emissive mask (0), 255, cover (255), smoothness power */
            pyramid[0].plane[2][di + 0] = 0u;
            pyramid[0].plane[2][di + 1] = 255u;
            pyramid[0].plane[2][di + 2] = 255u;
            pyramid[0].plane[2][di + 3] = sm;
        }
    }
    free(albedo);
    free(normal);
    free(specular);
    free(smoothness);

    for (uint32_t L = 1u; L < DF_MEGA2_LEVELS; ++L) {
        if (!downsample_planes_box(&pyramid[L - 1u], &pyramid[L])) {
            for (uint32_t i = 0; i < L; ++i) free_planes_level(&pyramid[i]);
            return 0;
        }
    }

    uint32_t square = 1u;
    df_mega2_level_t lt[DF_MEGA2_LEVELS];
    build_square_level_table(square, lt);

    uint32_t *cell_index = (uint32_t *)malloc((size_t)DF_MEGA2_CELLS * sizeof(uint32_t));
    if (!cell_index) {
        for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) free_planes_level(&pyramid[L]);
        return 0;
    }
    memset(cell_index, 0xFF, (size_t)DF_MEGA2_CELLS * sizeof(uint32_t));

    /* Count total pages across L = 0..11 for rectangle (0, 0, rect_w, rect_h). */
    size_t page_cap = 0;
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) {
        uint32_t cell_span = DF_MEGA2_PAGE_PAYLOAD << L;
        uint32_t nx_cells = (rect_w + cell_span - 1u) / cell_span;
        uint32_t ny_cells = (rect_h + cell_span - 1u) / cell_span;
        if (nx_cells < 1u) nx_cells = 1u;
        if (ny_cells < 1u) ny_cells = 1u;
        page_cap += (size_t)nx_cells * ny_cells;
    }

    uint8_t **pages = (uint8_t **)calloc(page_cap, sizeof(uint8_t *));
    size_t *page_lens = (size_t *)calloc(page_cap, sizeof(size_t));
    int scratch_cap = 3 * 262144;
    uint8_t *scratch = (uint8_t *)malloc((size_t)scratch_cap);
    if (!pages || !page_lens || !scratch) {
        free(pages); free(page_lens); free(scratch); free(cell_index);
        for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) free_planes_level(&pyramid[L]);
        return 0;
    }

    size_t page_count = 0;
    uint8_t tile[3][128 * 128 * 4];
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) {
        uint32_t cell_span = DF_MEGA2_PAGE_PAYLOAD << L;
        uint32_t nx_cells = (rect_w + cell_span - 1u) / cell_span;
        uint32_t ny_cells = (rect_h + cell_span - 1u) / cell_span;
        if (nx_cells < 1u) nx_cells = 1u;
        if (ny_cells < 1u) ny_cells = 1u;
        if (nx_cells > lt[L].w) nx_cells = lt[L].w;
        if (ny_cells > lt[L].h) ny_cells = lt[L].h;

        for (uint32_t cy = 0; cy < ny_cells; ++cy) {
            for (uint32_t cx = 0; cx < nx_cells; ++cx) {
                cut_tile_128_with_border(&pyramid[L], L, cx, cy, tile);
                uint8_t *pg = NULL;
                size_t pg_len = 0;
                if (!encode_vt_page(tile, scratch, scratch_cap, &pg, &pg_len)) {
                    for (size_t i = 0; i < page_count; ++i) free(pages[i]);
                    free(pages); free(page_lens); free(scratch); free(cell_index);
                    for (uint32_t i = 0; i < DF_MEGA2_LEVELS; ++i) free_planes_level(&pyramid[i]);
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VT_HDP_ENCODE_FAILED", req->out_mega2_path, 0,
                                "hdp_encode failed while encoding 128x128 VT page.");
                    return 0;
                }
                uint32_t cell_slot = lt[L].first_cell + cy * lt[L].w + cx;
                cell_index[cell_slot] = (uint32_t)page_count;
                pages[page_count] = pg;
                page_lens[page_count] = pg_len;
                page_count++;
            }
        }
    }
    free(scratch);
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) free_planes_level(&pyramid[L]);

    /* Write .mega2 v2 member file (0x170 header + pages + cell_index + page_table). */
    uint64_t pos = DF_MEGA2_HEADER_SIZE;
    for (size_t i = 0; i < page_count; ++i) pos += page_lens[i];
    uint64_t index_off = pos;
    uint64_t table_off = index_off + 4ull * DF_MEGA2_CELLS;

    uint8_t hdr[DF_MEGA2_HEADER_SIZE];
    memset(hdr, 0, sizeof(hdr));
    wr_le32(hdr + 0x00, DF_MEGA2_MAGIC);
    wr_le32(hdr + 0x04, DF_MEGA2_VERSION);
    wr_le32(hdr + 0x08, 16u);
    wr_le32(hdr + 0x0C, DF_MEGA2_LEVELS);
    wr_le32(hdr + 0x10, DF_MEGA2_TEXELS);
    wr_le32(hdr + 0x14, DF_MEGA2_TEXELS);
    wr_le32(hdr + 0x18, DF_MEGA2_PAGES0);
    wr_le32(hdr + 0x1C, DF_MEGA2_PAGES0);
    wr_le32(hdr + 0x20, DF_MEGA2_SQ_TEXELS);
    wr_le32(hdr + 0x24, DF_MEGA2_SQ_TEXELS);
    wr_le32(hdr + 0x28, DF_MEGA2_SQ_PAGES);
    wr_le32(hdr + 0x2C, DF_MEGA2_SQ_PAGES);
    wr_le32(hdr + 0x30, 2u);
    wr_le32(hdr + 0x34, 12u);
    wr_le64(hdr + 0x38, table_off);
    wr_le64(hdr + 0x40, index_off);
    wr_le32(hdr + 0x48, (uint32_t)page_count);
    wr_le32(hdr + 0x4C, DF_MEGA2_CELLS);
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) {
        uint8_t *e = hdr + 0x50u + 0x18u * L;
        wr_le32(e + 0x00, lt[L].x);
        wr_le32(e + 0x04, lt[L].y);
        wr_le32(e + 0x08, lt[L].w);
        wr_le32(e + 0x0C, lt[L].h);
        wr_le32(e + 0x10, lt[L].first_cell);
        wr_le32(e + 0x14, lt[L].cell_count);
    }

    df_img_ensure_parent_dir(req->out_mega2_path);
    FILE *mf = fopen(req->out_mega2_path, "wb");
    if (!mf) {
        for (size_t i = 0; i < page_count; ++i) free(pages[i]);
        free(pages); free(page_lens); free(cell_index);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VT_MEGA2_OPEN_FAILED", req->out_mega2_path, 0, "Could not open .mega2 output path.");
        return 0;
    }
    int write_ok = (fwrite(hdr, 1, sizeof(hdr), mf) == sizeof(hdr));
    for (size_t i = 0; i < page_count && write_ok; ++i) {
        if (fwrite(pages[i], 1, page_lens[i], mf) != page_lens[i]) write_ok = 0;
    }
    if (write_ok) {
        /* x64 Windows is little-endian; write cell_index directly as LE u32[349527]. */
        if (fwrite(cell_index, sizeof(uint32_t), DF_MEGA2_CELLS, mf) != DF_MEGA2_CELLS) write_ok = 0;
    }
    uint64_t cur_off = DF_MEGA2_HEADER_SIZE;
    for (size_t i = 0; i < page_count && write_ok; ++i) {
        uint8_t row[16];
        wr_le64(row + 0, cur_off);
        wr_le64(row + 8, (uint64_t)page_lens[i]);
        if (fwrite(row, 1, 16, mf) != 16) write_ok = 0;
        cur_off += page_lens[i];
    }
    fclose(mf);

    for (size_t i = 0; i < page_count; ++i) free(pages[i]);
    free(pages);
    free(page_lens);
    free(cell_index);

    if (!write_ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VT_MEGA2_WRITE_FAILED", req->out_mega2_path, 0, "Failed writing .mega2 stream.");
        return 0;
    }

    /* Emit companion .vmtr / virtual-mapped material declaration. */
    char family[512];
    derive_family_logical_name(req->out_mega2_path, req->material_logical_path, family, sizeof(family));
    const char *mat_stem = (req->material_logical_path && req->material_logical_path[0])
                           ? req->material_logical_path : family;
    double vm_w = (double)rect_w / (double)DF_MEGA2_TEXELS;
    double vm_h = (double)rect_h / (double)DF_MEGA2_TEXELS;
    char vmtr_text[4096];
    int vlen = snprintf(
        vmtr_text, sizeof(vmtr_text),
        "{\n"
        "surfacetype\tsurftype_metal\n"
        "diffusemap\t\"%s.tga\"\n"
        "bumpmap\t\"%s_n.tga\"\n"
        "specularmap\t\"%s_s.tga\"\n"
        "powermap\t\"%s_g.tga\"\n"
        "ambientprogram\toutside\n"
        "shadowprogram\tshadowvmtr\n"
        "zprepassprogram\tprezdraw\n"
        "pulsefreq\t{ 0.000000, 0.000000, 0.000000, 0.000000 }\n"
        "pulseinfo\t{ 0.000000, 0.000000, 0.000000, 0.000000 }\n"
        "pulseparms\t{ 0.000000, 1.000000, 5.000000, 0.000000 }\n"
        "bloommaskscale\t0.000000\n"
        "lightprojatlasscalebias\t0.000000\n"
        "lightfalloffatlasscalebias\t0.000000\n"
        "decalsatlasalbedoscalebias\t0.000000\n"
        "decalsatlasspecularscalebias\t0.000000\n"
        "decalsatlasnormalscalebias\t0.000000\n"
        "landpagefile\t\"%s\"\n"
        "usevirtualmapping\t1.000000\n"
        "virtualmapping\t{ %.10f, %.10f, %.10f, %.10f }\n"
        "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n"
        "}\n",
        mat_stem, mat_stem, mat_stem, mat_stem,
        family, vm_w, vm_h, 0.0, 0.0);

    if (vlen <= 0 || (size_t)vlen >= sizeof(vmtr_text) ||
        !df_img_write_whole_file(req->out_vmtr_path, (const uint8_t *)vmtr_text, (size_t)vlen)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_VT_VMTR_WRITE_FAILED", req->out_vmtr_path, 0, "Failed writing .vmtr declaration.");
        return 0;
    }
    return 1;
}

int df_mega2_inspect_file(const char *path, df_vt_mega2_info_t *out_info, df_diag_list_t *diags)
{
    if (!out_info || !path) return 0;
    memset(out_info, 0, sizeof(*out_info));
    FILE *f = fopen(path, "rb");
    if (!f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_IO_OPEN", path, 0, "Could not open .mega2 file.");
        return 0;
    }
    uint8_t hdr[DF_MEGA2_HEADER_SIZE];
    if (fread(hdr, 1, sizeof(hdr), f) != sizeof(hdr)) {
        fclose(f);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_TRUNCATED", path, 0, ".mega2 header truncated.");
        return 0;
    }
    if (_fseeki64(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    int64_t file_sz = _ftelli64(f);
    fclose(f);

    if (rd_le32(hdr + 0x00) != DF_MEGA2_MAGIC || rd_le32(hdr + 0x04) != DF_MEGA2_VERSION ||
        rd_le32(hdr + 0x0C) != DF_MEGA2_LEVELS) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_BAD_MAGIC", path, 0, "Invalid .mega2 v2 magic or level count.");
        return 0;
    }
    out_info->table_offset = rd_le64(hdr + 0x38);
    out_info->index_offset = rd_le64(hdr + 0x40);
    out_info->page_count = rd_le32(hdr + 0x48);
    out_info->cell_count = rd_le32(hdr + 0x4C);
    for (uint32_t L = 0; L < DF_MEGA2_LEVELS; ++L) {
        const uint8_t *e = hdr + 0x50u + 0x18u * L;
        out_info->levels[L].x = rd_le32(e + 0x00);
        out_info->levels[L].y = rd_le32(e + 0x04);
        out_info->levels[L].w = rd_le32(e + 0x08);
        out_info->levels[L].h = rd_le32(e + 0x0C);
        out_info->levels[L].first_cell = rd_le32(e + 0x10);
        out_info->levels[L].cell_count = rd_le32(e + 0x14);
    }

    uint32_t col = out_info->levels[0].x / DF_MEGA2_SQ_PAGES;
    uint32_t row = out_info->levels[0].y / DF_MEGA2_SQ_PAGES;
    out_info->square = (col < 4u && row < 4u) ? (row * 4u + col + 1u) : 0u;

    uint64_t expected_sz = out_info->table_offset + 16ull * out_info->page_count;
    if (out_info->cell_count != DF_MEGA2_CELLS ||
        out_info->table_offset != out_info->index_offset + 4ull * DF_MEGA2_CELLS ||
        (uint64_t)file_sz != expected_sz) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_BAD_DIRECTORY", path, 0, ".mega2 directory offsets do not match file length.");
        return 0;
    }
    return 1;
}

int df_mega2_read_cell_page(const char *path, uint32_t level, uint32_t gx, uint32_t gy,
                            uint8_t **out_page, size_t *out_len, df_diag_list_t *diags)
{
    if (out_page) *out_page = NULL;
    if (out_len) *out_len = 0;
    df_vt_mega2_info_t info;
    if (!df_mega2_inspect_file(path, &info, diags)) return 0;
    if (level >= DF_MEGA2_LEVELS || !out_page || !out_len) return 0;

    const df_mega2_level_t *lv = &info.levels[level];
    if (gx < lv->x || gx >= lv->x + lv->w || gy < lv->y || gy >= lv->y + lv->h) return 0;
    uint32_t cell = lv->first_cell + (gy - lv->y) * lv->w + (gx - lv->x);

    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    uint8_t idx_bytes[4];
    if (_fseeki64(f, (int64_t)(info.index_offset + 4ull * cell), SEEK_SET) != 0 ||
        fread(idx_bytes, 1, 4, f) != 4) {
        fclose(f);
        return 0;
    }
    uint32_t pid = rd_le32(idx_bytes);
    if (pid == DF_MEGA2_EMPTY_CELL || pid >= info.page_count) {
        fclose(f);
        return 0;
    }
    uint8_t tbl_row[16];
    if (_fseeki64(f, (int64_t)(info.table_offset + 16ull * pid), SEEK_SET) != 0 ||
        fread(tbl_row, 1, 16, f) != 16) {
        fclose(f);
        return 0;
    }
    uint64_t pg_off = rd_le64(tbl_row + 0);
    uint64_t pg_sz = rd_le64(tbl_row + 8);
    if (pg_sz < 16u || pg_sz > (1u << 22)) {
        fclose(f);
        return 0;
    }
    uint8_t *buf = (uint8_t *)malloc((size_t)pg_sz);
    if (!buf) { fclose(f); return 0; }
    if (_fseeki64(f, (int64_t)pg_off, SEEK_SET) != 0 ||
        fread(buf, 1, (size_t)pg_sz, f) != (size_t)pg_sz) {
        free(buf);
        fclose(f);
        return 0;
    }
    fclose(f);
    *out_page = buf;
    *out_len = (size_t)pg_sz;
    return 1;
}

int df_vt_page_decode_planes(const uint8_t *page_bytes, size_t page_len,
                             uint8_t out_plane0_rgba[128 * 128 * 4],
                             uint8_t out_plane1_rgba[128 * 128 * 4],
                             uint8_t out_plane2_rgba[128 * 128 * 4],
                             df_diag_list_t *diags)
{
    if (!page_bytes || page_len < 16u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VT_PAGE_TRUNCATED", "", 0, "VT page shorter than 16-byte header.");
        return 0;
    }
    uint8_t flags = page_bytes[3];
    uint16_t l0 = rd_be16(page_bytes + 4);
    uint16_t l1 = rd_be16(page_bytes + 6);
    uint16_t l2 = rd_be16(page_bytes + 8);
    uint16_t l3 = rd_be16(page_bytes + 10);
    uint16_t lx = rd_be16(page_bytes + 12);
    uint8_t absent = page_bytes[14];
    uint8_t cover_const = page_bytes[15];

    size_t cover_len = ((flags & 0x08u) && !(absent & 0x20u)) ? 0x800u : 0u;
    size_t expected = 16u + (size_t)l0 + l1 + l2 + lx + l3 + cover_len;
    if (expected != page_len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VT_PAGE_SIZE", "", 0, "VT page stream lengths do not match stored page size.");
        return 0;
    }

    const uint8_t *s0 = page_bytes + 16u;
    const uint8_t *s1 = s0 + l0;
    const uint8_t *s2 = s1 + l1;
    const uint8_t *cover_bits = s2 + l2 + lx + l3;

    hdp_hdr hdr;
    hdr.subversion = 0;
    hdr.overlap = 1;
    hdr.rbswap = 0;
    hdr.alpha = 1;
    hdr.cf = 7;
    hdr.bd = 1;
    hdr.trimflex = 0;

    uint8_t *outs[3] = { out_plane0_rgba, out_plane1_rgba, out_plane2_rgba };
    const uint8_t *streams[3] = { s0, s1, s2 };
    const uint16_t lens[3] = { l0, l1, l2 };

    for (int k = 0; k < 3; ++k) {
        if (!outs[k]) continue;
        memset(outs[k], 0, 128u * 128u * 4u);
        if (!((absent >> k) & 1u) && lens[k] > 0) {
            if (hdp_decode(streams[k], (int)lens[k], &hdr, 128, 128, 1, outs[k]) != 0) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VT_HDP_DECODE_FAILED", "", 0, "hdp_decode failed on VT plane stream.");
                return 0;
            }
        }
    }

    if (out_plane2_rgba) {
        if (!(flags & 0x08u)) {
            for (size_t i = 0; i < 128u * 128u; ++i) out_plane2_rgba[i * 4u + 2u] = 255u;
        } else if (absent & 0x20u) {
            for (size_t i = 0; i < 128u * 128u; ++i) {
                uint8_t bit = (cover_const >> (i & 7u)) & 1u;
                out_plane2_rgba[i * 4u + 2u] = bit ? 255u : 0u;
            }
        } else {
            for (size_t i = 0; i < 128u * 128u; ++i) {
                uint8_t bit = (cover_bits[i >> 3u] >> (i & 7u)) & 1u;
                out_plane2_rgba[i * 4u + 2u] = bit ? 255u : 0u;
            }
        }
    }
    return 1;
}
