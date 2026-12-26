/* image_cook.c -- DOOM 2016 BIM v7 (.bimage) 2D & 6-face cubemap compiler,
 * parser, serializer, and bcn.h mip decoder.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "bcn.h"
#include "image_internal.h"

#define DF_PI 3.14159265358979323846f

static uint32_t rd_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static void wr_be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

int df_img_ensure_parent_dir(const char *file_path)
{
    if (!file_path || !file_path[0]) return 0;
    char tmp[1200];
    size_t n = strlen(file_path);
    if (n >= sizeof(tmp)) return 0;
    memcpy(tmp, file_path, n + 1);
    for (size_t i = 0; i < n; ++i) {
        if (tmp[i] == '/') tmp[i] = '\\';
    }
    for (size_t i = 1; i < n; ++i) {
        if (tmp[i] == '\\') {
            if (i == 2 && tmp[1] == ':') continue;
            tmp[i] = '\0';
            CreateDirectoryA(tmp, NULL);
            tmp[i] = '\\';
        }
    }
    return 1;
}

int df_img_read_whole_file(const char *path, uint8_t **out_buf, size_t *out_len)
{
    if (out_buf) *out_buf = NULL;
    if (out_len) *out_len = 0;
    if (!path || !out_buf || !out_len) return 0;
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    long sz = ftell(f);
    if (sz < 0) { fclose(f); return 0; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 0; }
    uint8_t *buf = (uint8_t *)malloc((size_t)sz + 1u);
    if (!buf) { fclose(f); return 0; }
    size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, f) : 0;
    fclose(f);
    if (got != (size_t)sz) { free(buf); return 0; }
    buf[got] = 0;
    *out_buf = buf;
    *out_len = got;
    return 1;
}

int df_img_write_whole_file(const char *path, const uint8_t *buf, size_t len)
{
    if (!path || (!buf && len > 0)) return 0;
    df_img_ensure_parent_dir(path);
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    size_t put = len > 0 ? fwrite(buf, 1, len, f) : 0;
    fclose(f);
    return put == len ? 1 : 0;
}

static size_t bim_expected_mip_bytes(uint32_t fmt, uint32_t w, uint32_t h)
{
    size_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    switch (fmt) {
    case DF_BIM_FMT_RGBA16F: return (size_t)w * h * 8u;
    case DF_BIM_FMT_RGBA8:   return (size_t)w * h * 4u;
    case DF_BIM_FMT_ALPHA8:  return (size_t)w * h;
    case DF_BIM_FMT_L8A8:    return (size_t)w * h * 2u;
    case DF_BIM_FMT_BC1:
    case DF_BIM_FMT_BC4:     return bw * bh * 8u;
    case DF_BIM_FMT_BC3:
    case DF_BIM_FMT_BC6H:
    case DF_BIM_FMT_BC7:
    case DF_BIM_FMT_BC5:     return bw * bh * 16u;
    default:                 return 0;
    }
}

void df_bimage_free(df_bimage_file_t *img)
{
    if (!img) return;
    if (img->mips) {
        for (size_t i = 0; i < img->mip_record_count; ++i) {
            free(img->mips[i].data);
        }
        free(img->mips);
    }
    memset(img, 0, sizeof(*img));
}

int df_bimage_parse(const uint8_t *buf, size_t len, df_bimage_file_t *out_img, df_diag_list_t *diags)
{
    if (!out_img) return 0;
    memset(out_img, 0, sizeof(*out_img));
    if (!buf || len < 0x2Au) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_TRUNCATED", "", 0, "BIM v7 header is truncated (< 42 bytes).");
        return 0;
    }
    uint32_t ts = rd_be32(buf + 0x00);
    uint32_t magic = rd_be32(buf + 0x04);
    if (magic != DF_BIMAGE_MAGIC) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_BAD_MAGIC", "", 0, "BIM v7 magic mismatch (expected 0x074D4942).");
        return 0;
    }
    out_img->source_file_time = ts;
    out_img->texture_type = rd_be32(buf + 0x08);
    out_img->width = rd_be32(buf + 0x0C);
    out_img->height = rd_be32(buf + 0x10);
    out_img->unk14 = rd_be32(buf + 0x14);
    out_img->mip_level_count = rd_be32(buf + 0x18);
    out_img->unk1c = rd_be32(buf + 0x1C);
    memcpy(out_img->fmt_block, buf + 0x20, 10);

    size_t faces = (out_img->texture_type == DF_BIM_TT_CUBIC) ? 6u : 1u;
    size_t total_records = (size_t)out_img->mip_level_count * faces;
    if (total_records == 0 || total_records > 256u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_BAD_MIP_COUNT", "", 0, "Invalid BIM v7 mip record count.");
        return 0;
    }
    out_img->mips = (df_bimage_mip_t *)calloc(total_records, sizeof(df_bimage_mip_t));
    if (!out_img->mips) return 0;
    out_img->mip_record_count = total_records;

    size_t pos = 0x2Au;
    uint32_t fmt = out_img->fmt_block[0];
    for (size_t i = 0; i < total_records; ++i) {
        if (pos + 20u > len) {
            df_bimage_free(out_img);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_MIP_TRUNCATED", "", 0, "BIM v7 mip header truncated.");
            return 0;
        }
        df_bimage_mip_t *m = &out_img->mips[i];
        m->level = rd_be32(buf + pos + 0);
        m->dest_z = rd_be32(buf + pos + 4);
        m->width = rd_be32(buf + pos + 8);
        m->height = rd_be32(buf + pos + 12);
        m->data_size = rd_be32(buf + pos + 16);
        pos += 20u;
        if (m->data_size > len - pos) {
            df_bimage_free(out_img);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_PAYLOAD_TRUNCATED", "", 0, "BIM v7 mip payload truncated.");
            return 0;
        }
        size_t expected = bim_expected_mip_bytes(fmt, m->width, m->height);
        if (expected && m->data_size != expected) {
            df_bimage_free(out_img);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_PAYLOAD_SIZE_MISMATCH", "", 0, "BIM v7 mip payload size does not match format block geometry.");
            return 0;
        }
        m->data = (uint8_t *)malloc(m->data_size ? m->data_size : 1u);
        if (!m->data) {
            df_bimage_free(out_img);
            return 0;
        }
        if (m->data_size) memcpy(m->data, buf + pos, m->data_size);
        pos += m->data_size;
    }

    if (pos != len) {
        df_bimage_free(out_img);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_TRAILING_BYTES", "", 0, "BIM v7 file has unexpected trailing bytes.");
        return 0;
    }

    if (faces == 6u) {
        if (out_img->width != out_img->height || (out_img->width & (out_img->width - 1u)) != 0 || out_img->width < 4u) {
            df_bimage_free(out_img);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_CUBE_DIMS", "", 0, "Cubemap BIM v7 must have power-of-two square faces >= 4px.");
            return 0;
        }
        for (size_t i = 0; i < total_records; ++i) {
            uint32_t lv = (uint32_t)(i / 6u);
            uint32_t fc = (uint32_t)(i % 6u);
            uint32_t side = out_img->width >> lv;
            if (side < 1u) side = 1u;
            const df_bimage_mip_t *m = &out_img->mips[i];
            if (m->level != lv || m->dest_z != fc || m->width != side || m->height != side) {
                df_bimage_free(out_img);
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_CUBE_ORDER", "", 0, "Cubemap BIM v7 mip record out of mip-major 6-face order.");
                return 0;
            }
        }
    }
    return 1;
}

int df_bimage_read_file(const char *path, df_bimage_file_t *out_img, df_diag_list_t *diags)
{
    uint8_t *buf = NULL;
    size_t len = 0;
    if (!df_img_read_whole_file(path, &buf, &len)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BIM_IO_READ", path ? path : "", 0, "Could not read .bimage file.");
        return 0;
    }
    int ok = df_bimage_parse(buf, len, out_img, diags);
    free(buf);
    return ok;
}

int df_bimage_serialize(const df_bimage_file_t *img, uint8_t **out_bytes, size_t *out_len, df_diag_list_t *diags)
{
    if (out_bytes) *out_bytes = NULL;
    if (out_len) *out_len = 0;
    if (!img || !img->mips || !img->mip_record_count || !out_bytes || !out_len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_INVALID_ARG", "", 0, "Invalid df_bimage_file_t for serialization.");
        return 0;
    }
    size_t faces = (img->texture_type == DF_BIM_TT_CUBIC) ? 6u : 1u;
    if (img->mip_record_count % faces != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_CUBE_COUNT", "", 0, "Cubemap record count must be a multiple of 6.");
        return 0;
    }
    uint32_t level_count = (uint32_t)(img->mip_record_count / faces);
    size_t total = 0x2Au;
    for (size_t i = 0; i < img->mip_record_count; ++i) {
        total += 20u + (size_t)img->mips[i].data_size;
    }
    uint8_t *buf = (uint8_t *)malloc(total);
    if (!buf) return 0;

    wr_be32(buf + 0x00, img->source_file_time);
    wr_be32(buf + 0x04, DF_BIMAGE_MAGIC);
    wr_be32(buf + 0x08, img->texture_type);
    wr_be32(buf + 0x0C, img->width);
    wr_be32(buf + 0x10, img->height);
    wr_be32(buf + 0x14, img->unk14);
    wr_be32(buf + 0x18, level_count);
    wr_be32(buf + 0x1C, img->unk1c);
    memcpy(buf + 0x20, img->fmt_block, 10);

    size_t pos = 0x2Au;
    for (size_t i = 0; i < img->mip_record_count; ++i) {
        const df_bimage_mip_t *m = &img->mips[i];
        wr_be32(buf + pos + 0, m->level);
        wr_be32(buf + pos + 4, m->dest_z);
        wr_be32(buf + pos + 8, m->width);
        wr_be32(buf + pos + 12, m->height);
        wr_be32(buf + pos + 16, m->data_size);
        pos += 20u;
        if (m->data_size && m->data) {
            memcpy(buf + pos, m->data, m->data_size);
        }
        pos += m->data_size;
    }

    *out_bytes = buf;
    *out_len = total;
    return 1;
}

int df_bimage_decode_mip_rgba8(const df_bimage_file_t *img, size_t mip_record_index,
                               uint8_t **out_rgba8, uint32_t *out_w, uint32_t *out_h,
                               df_diag_list_t *diags)
{
    if (out_rgba8) *out_rgba8 = NULL;
    if (out_w) *out_w = 0;
    if (out_h) *out_h = 0;
    if (!img || mip_record_index >= img->mip_record_count || !out_rgba8) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_DECODE_ARG", "", 0, "Invalid mip index for df_bimage_decode_mip_rgba8.");
        return 0;
    }
    const df_bimage_mip_t *m = &img->mips[mip_record_index];
    unsigned fmt = img->fmt_block[0];
    size_t padded_sz = bcn_rgba_size(m->width, m->height);
    unsigned pw = BCN_PAD(m->width);
    uint8_t *tmp = padded_sz ? (uint8_t *)malloc(padded_sz) : NULL;
    if (!tmp || !bcn_decode(fmt, m->data, m->data_size, m->width, m->height, tmp)) {
        free(tmp);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BIM_DECODE_FAILED", "", 0, "bcn_decode failed on BIM v7 mip record.");
        return 0;
    }
    uint8_t *rgba = (uint8_t *)malloc((size_t)m->width * m->height * 4u);
    if (!rgba) {
        free(tmp);
        return 0;
    }
    for (uint32_t y = 0; y < m->height; ++y) {
        memcpy(rgba + (size_t)y * m->width * 4u, tmp + (size_t)y * pw * 4u, (size_t)m->width * 4u);
    }
    free(tmp);
    *out_rgba8 = rgba;
    if (out_w) *out_w = m->width;
    if (out_h) *out_h = m->height;
    return 1;
}

static float srgb_to_lin(uint8_t u)
{
    float v = (float)u / 255.0f;
    return (v <= 0.04045f) ? (v / 12.92f) : powf((v + 0.055f) / 1.055f, 2.4f);
}

static uint8_t lin_to_srgb(float v)
{
    if (v <= 0.0f) return 0;
    if (v >= 1.0f) return 255;
    float s = (v <= 0.0031308f) ? (12.92f * v) : (1.055f * powf(v, 1.0f / 2.4f) - 0.055f);
    int q = (int)(s * 255.0f + 0.5f);
    return (uint8_t)(q < 0 ? 0 : (q > 255 ? 255 : q));
}

static float compute_alpha_coverage(const uint8_t *rgba, uint32_t w, uint32_t h, float scale, uint8_t ref_u8)
{
    size_t px = (size_t)w * h;
    size_t pass = 0;
    for (size_t i = 0; i < px; ++i) {
        float a = (float)rgba[i * 4 + 3] * scale;
        if (a >= (float)ref_u8) pass++;
    }
    return px ? ((float)pass / (float)px) : 0.0f;
}

static void preserve_mip_alpha_coverage(uint8_t *rgba, uint32_t w, uint32_t h, float target_cov, uint8_t ref_u8)
{
    if (target_cov <= 0.0f || target_cov >= 1.0f) return;
    float lo = 0.25f, hi = 4.0f;
    for (int iter = 0; iter < 14; ++iter) {
        float mid = 0.5f * (lo + hi);
        float cov = compute_alpha_coverage(rgba, w, h, mid, ref_u8);
        if (cov < target_cov) lo = mid;
        else hi = mid;
    }
    float k = 0.5f * (lo + hi);
    size_t px = (size_t)w * h;
    for (size_t i = 0; i < px; ++i) {
        int a = (int)((float)rgba[i * 4 + 3] * k + 0.5f);
        rgba[i * 4 + 3] = (uint8_t)(a < 0 ? 0 : (a > 255 ? 255 : a));
    }
}

static uint8_t *downsample_rgba8(const uint8_t *src, uint32_t w, uint32_t h,
                                 uint32_t *out_nw, uint32_t *out_nh,
                                 int is_srgb, int is_normal, int premult_alpha)
{
    uint32_t nw = (w > 1u) ? (w / 2u) : 1u;
    uint32_t nh = (h > 1u) ? (h / 2u) : 1u;
    uint8_t *dst = (uint8_t *)malloc((size_t)nw * nh * 4u);
    if (!dst) return NULL;

    for (uint32_t y = 0; y < nh; ++y) {
        uint32_t y0 = (2u * y < h) ? (2u * y) : (h - 1u);
        uint32_t y1 = (2u * y + 1u < h) ? (2u * y + 1u) : (h - 1u);
        for (uint32_t x = 0; x < nw; ++x) {
            uint32_t x0 = (2u * x < w) ? (2u * x) : (w - 1u);
            uint32_t x1 = (2u * x + 1u < w) ? (2u * x + 1u) : (w - 1u);
            const uint8_t *p[4] = {
                src + ((size_t)y0 * w + x0) * 4u,
                src + ((size_t)y0 * w + x1) * 4u,
                src + ((size_t)y1 * w + x0) * 4u,
                src + ((size_t)y1 * w + x1) * 4u
            };
            uint8_t *o = dst + ((size_t)y * nw + x) * 4u;
            if (is_normal) {
                float nx = 0.0f, ny = 0.0f, nz = 0.0f;
                for (int k = 0; k < 4; ++k) {
                    float tx = ((float)p[k][0] / 127.5f) - 1.0f;
                    float ty = ((float)p[k][1] / 127.5f) - 1.0f;
                    float tz2 = 1.0f - tx * tx - ty * ty;
                    float tz = tz2 > 0.0f ? sqrtf(tz2) : 0.0f;
                    nx += tx; ny += ty; nz += tz;
                }
                float len = sqrtf(nx * nx + ny * ny + nz * nz);
                if (len > 1e-6f) { nx /= len; ny /= len; nz /= len; }
                else { nx = 0.0f; ny = 0.0f; nz = 1.0f; }
                int qx = (int)((nx + 1.0f) * 127.5f + 0.5f);
                int qy = (int)((ny + 1.0f) * 127.5f + 0.5f);
                int qz = (int)((nz + 1.0f) * 127.5f + 0.5f);
                o[0] = (uint8_t)(qx < 0 ? 0 : (qx > 255 ? 255 : qx));
                o[1] = (uint8_t)(qy < 0 ? 0 : (qy > 255 ? 255 : qy));
                o[2] = (uint8_t)(qz < 0 ? 0 : (qz > 255 ? 255 : qz));
                o[3] = 255u;
            } else if (is_srgb) {
                float r = 0.0f, g = 0.0f, b = 0.0f, a = 0.0f, wsum = 0.0f;
                for (int k = 0; k < 4; ++k) {
                    float ak = (float)p[k][3] / 255.0f;
                    float wt = premult_alpha ? (ak > 1e-4f ? ak : 1e-4f) : 1.0f;
                    r += srgb_to_lin(p[k][0]) * wt;
                    g += srgb_to_lin(p[k][1]) * wt;
                    b += srgb_to_lin(p[k][2]) * wt;
                    a += ak;
                    wsum += wt;
                }
                o[0] = lin_to_srgb(r / wsum);
                o[1] = lin_to_srgb(g / wsum);
                o[2] = lin_to_srgb(b / wsum);
                int qa = (int)((a * 0.25f) * 255.0f + 0.5f);
                o[3] = (uint8_t)(qa < 0 ? 0 : (qa > 255 ? 255 : qa));
            } else {
                float r = 0.0f, g = 0.0f, b = 0.0f, a = 0.0f, wsum = 0.0f;
                for (int k = 0; k < 4; ++k) {
                    float ak = (float)p[k][3] / 255.0f;
                    float wt = premult_alpha ? (ak > 1e-4f ? ak : 1e-4f) : 1.0f;
                    r += (float)p[k][0] * wt;
                    g += (float)p[k][1] * wt;
                    b += (float)p[k][2] * wt;
                    a += (float)p[k][3];
                    wsum += wt;
                }
                int qr = (int)(r / wsum + 0.5f);
                int qg = (int)(g / wsum + 0.5f);
                int qb = (int)(b / wsum + 0.5f);
                int qa = (int)(a * 0.25f + 0.5f);
                o[0] = (uint8_t)(qr < 0 ? 0 : (qr > 255 ? 255 : qr));
                o[1] = (uint8_t)(qg < 0 ? 0 : (qg > 255 ? 255 : qg));
                o[2] = (uint8_t)(qb < 0 ? 0 : (qb > 255 ? 255 : qb));
                o[3] = (uint8_t)(qa < 0 ? 0 : (qa > 255 ? 255 : qa));
            }
        }
    }
    *out_nw = nw;
    *out_nh = nh;
    return dst;
}

static float *downsample_rgba_f32(const float *src, uint32_t w, uint32_t h, uint32_t *out_nw, uint32_t *out_nh)
{
    uint32_t nw = (w > 1u) ? (w / 2u) : 1u;
    uint32_t nh = (h > 1u) ? (h / 2u) : 1u;
    float *dst = (float *)malloc((size_t)nw * nh * 4u * sizeof(float));
    if (!dst) return NULL;
    for (uint32_t y = 0; y < nh; ++y) {
        uint32_t y0 = (2u * y < h) ? (2u * y) : (h - 1u);
        uint32_t y1 = (2u * y + 1u < h) ? (2u * y + 1u) : (h - 1u);
        for (uint32_t x = 0; x < nw; ++x) {
            uint32_t x0 = (2u * x < w) ? (2u * x) : (w - 1u);
            uint32_t x1 = (2u * x + 1u < w) ? (2u * x + 1u) : (w - 1u);
            const float *p0 = src + ((size_t)y0 * w + x0) * 4u;
            const float *p1 = src + ((size_t)y0 * w + x1) * 4u;
            const float *p2 = src + ((size_t)y1 * w + x0) * 4u;
            const float *p3 = src + ((size_t)y1 * w + x1) * 4u;
            float *o = dst + ((size_t)y * nw + x) * 4u;
            for (int c = 0; c < 4; ++c) {
                o[c] = 0.25f * (p0[c] + p1[c] + p2[c] + p3[c]);
            }
        }
    }
    *out_nw = nw;
    *out_nh = nh;
    return dst;
}

static uint32_t nearest_pow2_cube_side(uint32_t s)
{
    if (s <= 4u) return 4u;
    uint32_t p = 4u;
    while (p * 2u <= s && p < 2048u) p *= 2u;
    return p;
}

static void sample_equirect_bilinear(const float *hdr, int w, int h, float dx, float dy, float dz, float out_rgba[4])
{
    /* DOOM 2016 Z-up / world cube ray to equirectangular (u, v). */
    float len = sqrtf(dx * dx + dy * dy + dz * dz);
    if (len > 1e-8f) { dx /= len; dy /= len; dz /= len; }
    float phi = atan2f(dy, dx); /* [-pi, pi] */
    float cl_z = dz < -1.0f ? -1.0f : (dz > 1.0f ? 1.0f : dz);
    float theta = asinf(cl_z);  /* [-pi/2, pi/2] */
    float u = (phi / (2.0f * DF_PI)) + 0.5f;
    float v = 0.5f - (theta / DF_PI);
    if (u < 0.0f) u += 1.0f;
    if (u >= 1.0f) u -= 1.0f;
    if (v < 0.0f) v = 0.0f;
    if (v > 1.0f) v = 1.0f;

    float fx = u * (float)w - 0.5f;
    float fy = v * (float)(h - 1);
    int x0 = (int)floorf(fx);
    int y0 = (int)floorf(fy);
    float tx = fx - (float)x0;
    float ty = fy - (float)y0;
    int x1 = (x0 + 1) % w;
    if (x0 < 0) x0 += w;
    if (x1 < 0) x1 += w;
    int y1 = y0 + 1;
    if (y0 < 0) y0 = 0;
    if (y0 >= h) y0 = h - 1;
    if (y1 < 0) y1 = 0;
    if (y1 >= h) y1 = h - 1;

    const float *p00 = hdr + ((size_t)y0 * w + x0) * 4u;
    const float *p10 = hdr + ((size_t)y0 * w + x1) * 4u;
    const float *p01 = hdr + ((size_t)y1 * w + x0) * 4u;
    const float *p11 = hdr + ((size_t)y1 * w + x1) * 4u;
    for (int c = 0; c < 4; ++c) {
        float top = p00[c] * (1.0f - tx) + p10[c] * tx;
        float bot = p01[c] * (1.0f - tx) + p11[c] * tx;
        out_rgba[c] = top * (1.0f - ty) + bot * ty;
    }
}

/* DOOM 2016 cubemap face directions matching doom2016/world/lighting.py:
 * 0 px: (+1, -v, -u), 1 nx: (-1, -v, +u), 2 py: (+u, +1, +v),
 * 3 ny: (+u, -1, -v), 4 pz: (+u, -v, +1), 5 nz: (-u, -v, -1)
 */
static void cube_face_ray(int face, float u, float v, float out_dir[3])
{
    switch (face) {
    case 0: out_dir[0] =  1.0f; out_dir[1] = -v;    out_dir[2] = -u;    break;
    case 1: out_dir[0] = -1.0f; out_dir[1] = -v;    out_dir[2] =  u;    break;
    case 2: out_dir[0] =  u;    out_dir[1] =  1.0f; out_dir[2] =  v;    break;
    case 3: out_dir[0] =  u;    out_dir[1] = -1.0f; out_dir[2] = -v;    break;
    case 4: out_dir[0] =  u;    out_dir[1] = -v;    out_dir[2] =  1.0f; break;
    default:out_dir[0] = -u;    out_dir[1] = -v;    out_dir[2] = -1.0f; break;
    }
}

static int load_cubemap_faces_hdr(const char *input_path, float *faces_out[6], uint32_t *out_side, df_diag_list_t *diags)
{
    for (int i = 0; i < 6; ++i) faces_out[i] = NULL;
    *out_side = 0;

    DWORD attr = GetFileAttributesA(input_path);
    if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) {
        static const char *names[6] = { "px", "nx", "py", "ny", "pz", "nz" };
        static const char *exts[] = { ".exr", ".hdr", ".png", ".tga", ".bmp", ".jpg", ".jpeg" };
        uint32_t side = 0;
        for (int f = 0; f < 6; ++f) {
            char cand[1200];
            int found = 0;
            for (size_t e = 0; e < sizeof(exts) / sizeof(exts[0]); ++e) {
                snprintf(cand, sizeof(cand), "%s\\%s%s", input_path, names[f], exts[e]);
                if (GetFileAttributesA(cand) != INVALID_FILE_ATTRIBUTES) { found = 1; break; }
            }
            if (!found) {
                for (int i = 0; i < 6; ++i) free(faces_out[i]);
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_CUBE_MISSING_FACE", input_path, 0, "Cubemap directory must contain px, nx, py, ny, pz, nz images.");
                return 0;
            }
            int fw = 0, fh = 0;
            if (!df_image_load_hdr_rgba(cand, &faces_out[f], &fw, &fh, diags)) {
                for (int i = 0; i < 6; ++i) free(faces_out[i]);
                return 0;
            }
            if (fw != fh || fw < 4 || (fw & (fw - 1)) != 0 || (side && (uint32_t)fw != side)) {
                for (int i = 0; i < 6; ++i) free(faces_out[i]);
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_CUBE_FACE_SIZE", cand, 0, "Cubemap faces must be identical power-of-two squares >= 4px.");
                return 0;
            }
            side = (uint32_t)fw;
        }
        *out_side = side;
        return 1;
    }

    float *src = NULL;
    int w = 0, h = 0;
    if (!df_image_load_hdr_rgba(input_path, &src, &w, &h, diags)) return 0;

    /* 6x1 horizontal strip or 1x6 vertical strip */
    if ((w == 6 * h && h >= 4 && (h & (h - 1)) == 0) || (h == 6 * w && w >= 4 && (w & (w - 1)) == 0)) {
        int horiz = (w == 6 * h);
        uint32_t side = (uint32_t)(horiz ? h : w);
        for (int f = 0; f < 6; ++f) {
            faces_out[f] = (float *)malloc((size_t)side * side * 4u * sizeof(float));
            if (!faces_out[f]) {
                free(src);
                for (int i = 0; i < 6; ++i) free(faces_out[i]);
                return 0;
            }
            for (uint32_t y = 0; y < side; ++y) {
                uint32_t sy = horiz ? y : (uint32_t)f * side + y;
                uint32_t sx = horiz ? (uint32_t)f * side : 0u;
                memcpy(faces_out[f] + (size_t)y * side * 4u,
                       src + ((size_t)sy * (uint32_t)w + sx) * 4u,
                       (size_t)side * 4u * sizeof(float));
            }
        }
        free(src);
        *out_side = side;
        return 1;
    }

    /* Equirectangular (or arbitrary single panorama) -> project to 6 square power-of-two faces. */
    uint32_t target_side = nearest_pow2_cube_side((uint32_t)(h >= 8 ? (h / 2) : 4));
    if (w == h && w >= 4 && (w & (w - 1)) == 0) {
        target_side = (uint32_t)w;
    }
    for (int f = 0; f < 6; ++f) {
        faces_out[f] = (float *)malloc((size_t)target_side * target_side * 4u * sizeof(float));
        if (!faces_out[f]) {
            free(src);
            for (int i = 0; i < 6; ++i) free(faces_out[i]);
            return 0;
        }
        for (uint32_t y = 0; y < target_side; ++y) {
            float v = ((float)y + 0.5f) * (2.0f / (float)target_side) - 1.0f;
            for (uint32_t x = 0; x < target_side; ++x) {
                float u = ((float)x + 0.5f) * (2.0f / (float)target_side) - 1.0f;
                float dir[3];
                cube_face_ray(f, u, v, dir);
                sample_equirect_bilinear(src, w, h, dir[0], dir[1], dir[2],
                                         faces_out[f] + ((size_t)y * target_side + x) * 4u);
            }
        }
    }
    free(src);
    *out_side = target_side;
    return 1;
}

static int encode_mip_by_format(uint32_t fmt, const uint8_t *rgba, uint32_t w, uint32_t h,
                                int perceptual_srgb, uint8_t **out_data, size_t *out_len)
{
    switch (fmt) {
    case DF_BIM_FMT_RGBA8: {
        size_t sz = (size_t)w * h * 4u;
        uint8_t *p = (uint8_t *)malloc(sz);
        if (!p) return 0;
        memcpy(p, rgba, sz);
        *out_data = p;
        *out_len = sz;
        return 1;
    }
    case DF_BIM_FMT_BC1: return df_img_encode_bc1_mip(rgba, w, h, out_data, out_len);
    case DF_BIM_FMT_BC3: return df_img_encode_bc3_mip(rgba, w, h, out_data, out_len);
    case DF_BIM_FMT_BC4: return df_img_encode_bc4_mip(rgba, w, h, 0u, out_data, out_len);
    case DF_BIM_FMT_BC5: return df_img_encode_bc5_mip(rgba, w, h, 0u, 1u, out_data, out_len);
    case DF_BIM_FMT_BC7: return df_img_encode_bc7_mip(rgba, w, h, perceptual_srgb, out_data, out_len);
    default: return 0;
    }
}

int df_cook_image_ex(const df_cook_image_ext_req_t *ext_req, df_diag_list_t *diags)
{
    if (!ext_req || !ext_req->base.input_path || !ext_req->base.input_path[0] ||
        !ext_req->base.output_path || !ext_req->base.output_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_INVALID_REQ", "", 0, "df_cook_image requires non-empty input_path and output_path.");
        return 0;
    }
    const df_cook_image_req_t *req = &ext_req->base;

    if (req->usage == DF_IMG_CUBEMAP_BC6H) {
        float *faces[6] = { NULL, NULL, NULL, NULL, NULL, NULL };
        uint32_t side = 0;
        if (!load_cubemap_faces_hdr(req->input_path, faces, &side, diags)) return 0;

        uint32_t max_levels = 1u;
        if (req->generate_mips) {
            uint32_t s = side;
            while (s > 2u && max_levels < 16u) {
                s >>= 1u;
                max_levels++;
            }
        }

        df_bimage_file_t bimg;
        memset(&bimg, 0, sizeof(bimg));
        bimg.source_file_time = 0xFFFFFFFFu;
        bimg.texture_type = DF_BIM_TT_CUBIC;
        bimg.width = side;
        bimg.height = side;
        bimg.mip_level_count = max_levels;
        bimg.fmt_block[0] = (uint8_t)DF_BIM_FMT_BC6H;
        bimg.fmt_block[4] = 5u;
        bimg.fmt_block[8] = 0u;
        bimg.mip_record_count = (size_t)max_levels * 6u;
        bimg.mips = (df_bimage_mip_t *)calloc(bimg.mip_record_count, sizeof(df_bimage_mip_t));
        if (!bimg.mips) {
            for (int i = 0; i < 6; ++i) free(faces[i]);
            return 0;
        }

        uint32_t cur_side = side;
        for (uint32_t lv = 0; lv < max_levels; ++lv) {
            for (uint32_t f = 0; f < 6u; ++f) {
                uint8_t *payload = NULL;
                size_t payload_len = 0;
                if (!df_img_encode_bc6h_mip(faces[f], cur_side, cur_side, &payload, &payload_len)) {
                    for (int i = 0; i < 6; ++i) free(faces[i]);
                    df_bimage_free(&bimg);
                    return 0;
                }
                df_bimage_mip_t *m = &bimg.mips[(size_t)lv * 6u + f];
                m->level = lv;
                m->dest_z = f;
                m->width = cur_side;
                m->height = cur_side;
                m->data_size = (uint32_t)payload_len;
                m->data = payload;
            }
            if (lv + 1u < max_levels) {
                uint32_t nw = 0, nh = 0;
                for (int f = 0; f < 6; ++f) {
                    float *next_f = downsample_rgba_f32(faces[f], cur_side, cur_side, &nw, &nh);
                    free(faces[f]);
                    faces[f] = next_f;
                }
                cur_side = nw;
            }
        }
        for (int i = 0; i < 6; ++i) free(faces[i]);

        uint8_t *raw = NULL;
        size_t raw_len = 0;
        int ok = df_bimage_serialize(&bimg, &raw, &raw_len, diags);
        df_bimage_free(&bimg);
        if (!ok) return 0;

        /* Self-check parse before writing disk. */
        df_bimage_file_t check;
        if (!df_bimage_parse(raw, raw_len, &check, diags)) {
            free(raw);
            return 0;
        }
        df_bimage_free(&check);

        ok = df_img_write_whole_file(req->output_path, raw, raw_len);
        free(raw);
        if (!ok) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_WRITE_FAILED", req->output_path, 0, "Failed to write cubemap .bimage to disk.");
        }
        return ok;
    }

    uint8_t *rgba = NULL;
    int iw = 0, ih = 0;
    if (!df_image_load_rgba8(req->input_path, &rgba, &iw, &ih, diags)) return 0;
    uint32_t w = (uint32_t)iw, h = (uint32_t)ih;
    size_t px = (size_t)w * h;

    uint32_t fmt = ext_req->format_override;
    int is_srgb = 0;
    int is_normal = 0;
    int has_alpha = 0;

    switch (req->usage) {
    case DF_IMG_ALBEDO_SRGB:
        if (!fmt) fmt = DF_BIM_FMT_BC7;
        is_srgb = 1;
        has_alpha = 1;
        break;
    case DF_IMG_NORMAL_RG:
        if (!fmt) fmt = DF_BIM_FMT_BC5;
        is_normal = 1;
        for (size_t i = 0; i < px; ++i) {
            float nx = ((float)rgba[i * 4 + 0] / 127.5f) - 1.0f;
            float ny = ((float)rgba[i * 4 + 1] / 127.5f) - 1.0f;
            if (ext_req->flip_normal_green) ny = -ny;
            float nz = ((float)rgba[i * 4 + 2] / 127.5f) - 1.0f;
            float len = sqrtf(nx * nx + ny * ny + nz * nz);
            if (len > 1e-6f) { nx /= len; ny /= len; nz /= len; }
            else { nx = 0.0f; ny = 0.0f; nz = 1.0f; }
            int qx = (int)((nx + 1.0f) * 127.5f + 0.5f);
            int qy = (int)((ny + 1.0f) * 127.5f + 0.5f);
            int qz = (int)((nz + 1.0f) * 127.5f + 0.5f);
            rgba[i * 4 + 0] = (uint8_t)(qx < 0 ? 0 : (qx > 255 ? 255 : qx));
            rgba[i * 4 + 1] = (uint8_t)(qy < 0 ? 0 : (qy > 255 ? 255 : qy));
            rgba[i * 4 + 2] = (uint8_t)(qz < 0 ? 0 : (qz > 255 ? 255 : qz));
            rgba[i * 4 + 3] = 255u;
        }
        break;
    case DF_IMG_SPECULAR_LINEAR:
        if (!fmt) fmt = DF_BIM_FMT_BC7;
        for (size_t i = 0; i < px; ++i) rgba[i * 4 + 3] = 255u;
        break;
    case DF_IMG_SMOOTHNESS_LINEAR:
        if (!fmt) fmt = DF_BIM_FMT_BC4;
        for (size_t i = 0; i < px; ++i) {
            uint8_t s = rgba[i * 4 + 0];
            rgba[i * 4 + 0] = rgba[i * 4 + 1] = rgba[i * 4 + 2] = s;
            rgba[i * 4 + 3] = 255u;
        }
        break;
    case DF_IMG_ROUGHNESS_TO_SMOOTHNESS:
        if (!fmt) fmt = DF_BIM_FMT_BC4;
        for (size_t i = 0; i < px; ++i) {
            uint8_t rough = rgba[i * 4 + 0];
            uint8_t smooth = (uint8_t)(255u - rough);
            rgba[i * 4 + 0] = rgba[i * 4 + 1] = rgba[i * 4 + 2] = smooth;
            rgba[i * 4 + 3] = 255u;
        }
        break;
    case DF_IMG_MASK_ALPHA:
    case DF_IMG_UI_DXT5:
        if (!fmt) fmt = DF_BIM_FMT_BC3;
        is_srgb = (req->usage == DF_IMG_UI_DXT5);
        has_alpha = 1;
        break;
    default:
        free(rgba);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_UNSUPPORTED_USAGE", req->input_path, 0, "Unsupported df_bimage_usage_t.");
        return 0;
    }

    uint8_t alpha_ref = 128u;
    float base_coverage = 0.0f;
    if (req->generate_mips && req->preserve_alpha_coverage && has_alpha) {
        base_coverage = compute_alpha_coverage(rgba, w, h, 1.0f, alpha_ref);
    }

    df_bimage_mip_t mips[20];
    memset(mips, 0, sizeof(mips));
    size_t mip_count = 0;
    uint32_t min_dim = (fmt >= 10u) ? 4u : 1u;
    uint8_t *cur = rgba;
    uint32_t cw = w, ch = h;

    while (mip_count < 20u) {
        uint8_t *payload = NULL;
        size_t payload_len = 0;
        if (!encode_mip_by_format(fmt, cur, cw, ch, is_srgb, &payload, &payload_len)) {
            if (cur != rgba) free(cur);
            free(rgba);
            for (size_t i = 0; i < mip_count; ++i) free(mips[i].data);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_ENCODE_FAILED", req->input_path, 0, "Failed to block-compress mip level.");
            return 0;
        }
        mips[mip_count].level = (uint32_t)mip_count;
        mips[mip_count].dest_z = 0u;
        mips[mip_count].width = cw;
        mips[mip_count].height = ch;
        mips[mip_count].data_size = (uint32_t)payload_len;
        mips[mip_count].data = payload;
        mip_count++;

        if (!req->generate_mips || (cw <= min_dim && ch <= min_dim)) break;

        uint32_t nw = 0, nh = 0;
        uint8_t *next = downsample_rgba8(cur, cw, ch, &nw, &nh, is_srgb, is_normal, has_alpha && req->preserve_alpha_coverage);
        if (cur != rgba) free(cur);
        if (!next) {
            free(rgba);
            for (size_t i = 0; i < mip_count; ++i) free(mips[i].data);
            return 0;
        }
        if (req->preserve_alpha_coverage && has_alpha) {
            preserve_mip_alpha_coverage(next, nw, nh, base_coverage, alpha_ref);
        }
        cur = next;
        cw = nw;
        ch = nh;
    }
    if (cur != rgba) free(cur);
    free(rgba);

    df_bimage_file_t bimg;
    memset(&bimg, 0, sizeof(bimg));
    bimg.source_file_time = 0u;
    bimg.texture_type = DF_BIM_TT_2D;
    bimg.width = w;
    bimg.height = h;
    bimg.mip_level_count = (uint32_t)mip_count;
    bimg.fmt_block[0] = (uint8_t)fmt;
    bimg.fmt_block[4] = 5u;
    bimg.fmt_block[8] = 0u;
    bimg.mips = mips;
    bimg.mip_record_count = mip_count;

    uint8_t *raw = NULL;
    size_t raw_len = 0;
    int ok = df_bimage_serialize(&bimg, &raw, &raw_len, diags);
    for (size_t i = 0; i < mip_count; ++i) free(mips[i].data);
    if (!ok) return 0;

    df_bimage_file_t check;
    if (!df_bimage_parse(raw, raw_len, &check, diags)) {
        free(raw);
        return 0;
    }
    df_bimage_free(&check);

    ok = df_img_write_whole_file(req->output_path, raw, raw_len);
    free(raw);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_WRITE_FAILED", req->output_path, 0, "Failed to write .bimage to disk.");
    }
    return ok;
}

int df_cook_image(const df_cook_image_req_t *req, df_diag_list_t *diags)
{
    if (!req) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_INVALID_REQ", "", 0, "Null request passed to df_cook_image.");
        return 0;
    }
    df_cook_image_ext_req_t ext;
    memset(&ext, 0, sizeof(ext));
    ext.base = *req;
    return df_cook_image_ex(&ext, diags);
}
