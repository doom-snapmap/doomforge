/* image_codecs.cpp -- Unified LDR/HDR image loaders (stb_image + tinyexr)
 * and BC1/BC3/BC4/BC5/BC6H/BC7 block compressors (rgbcx + bc7enc_rdo + Mode 11 BC6H UF16).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable: 4018 4100 4127 4189 4244 4245 4267 4389 4456 4457 4505 4701 4702 4706 4996)
#endif

#include "tinyexr/miniz.h"
#define TINYEXR_USE_MINIZ 0
#define TINYEXR_IMPLEMENTATION
#include "tinyexr/tinyexr.h"

#include "stb/stb_image.h"
#include "stb/stb_image_write.h"
#include "bc7enc_rdo/bc7enc.h"
#include "bc7enc_rdo/rgbcx.h"

#ifdef _MSC_VER
#pragma warning(pop)
#endif

#include "image_internal.h"

namespace {

INIT_ONCE g_bcn_init_once = INIT_ONCE_STATIC_INIT;

BOOL CALLBACK init_bcn_encoders(PINIT_ONCE, PVOID, PVOID *)
{
    bc7enc_compress_block_init();
    rgbcx::init(rgbcx::bc1_approx_mode::cBC1Ideal);
    return TRUE;
}

void ensure_bcn_initialized()
{
    InitOnceExecuteOnce(&g_bcn_init_once, init_bcn_encoders, nullptr, nullptr);
}

bool has_ext_ci(const char *path, const char *ext)
{
    if (!path || !ext) return false;
    size_t n = std::strlen(path);
    size_t k = std::strlen(ext);
    return n >= k && _stricmp(path + n - k, ext) == 0;
}

uint8_t linear_to_srgb_u8(float v)
{
    if (!(v > 0.0f)) return 0;
    if (v >= 1.0f) return 255;
    float s = (v <= 0.0031308f) ? (12.92f * v) : (1.055f * std::pow(v, 1.0f / 2.4f) - 0.055f);
    int q = static_cast<int>(s * 255.0f + 0.5f);
    return static_cast<uint8_t>(q < 0 ? 0 : (q > 255 ? 255 : q));
}

float srgb_u8_to_linear(uint8_t c)
{
    float v = static_cast<float>(c) / 255.0f;
    return (v <= 0.04045f) ? (v / 12.92f) : std::pow((v + 0.055f) / 1.055f, 2.4f);
}

/* Convert nonnegative float32 to unsigned IEEE binary16 bits [0x0000..0x7BFF]. */
uint16_t float_to_uf16_bits(float f)
{
    if (!std::isfinite(f) || f <= 0.0f) return 0u;
    if (f >= 65504.0f) return 0x7BFFu;
    uint32_t x = 0;
    std::memcpy(&x, &f, sizeof(x));
    uint32_t e = (x >> 23) & 0xFFu;
    uint32_t m = x & 0x7FFFFFu;
    int ex = static_cast<int>(e) - 127 + 15;
    if (ex >= 31) return 0x7BFFu;
    if (ex <= 0) {
        if (ex < -10) return 0u;
        m |= 0x800000u;
        unsigned shift = static_cast<unsigned>(14 - ex);
        uint32_t half = m >> shift;
        uint32_t rem = m & ((1u << shift) - 1u);
        uint32_t mid = 1u << (shift - 1u);
        if (rem > mid || (rem == mid && (half & 1u))) half++;
        return static_cast<uint16_t>(half);
    }
    uint32_t half = (static_cast<uint32_t>(ex) << 10) | (m >> 13);
    uint32_t rem = m & 0x1FFFu;
    if (rem > 0x1000u || (rem == 0x1000u && (half & 1u))) half++;
    return static_cast<uint16_t>(half > 0x7BFFu ? 0x7BFFu : half);
}

int bc6h_unq_10(int q)
{
    if (q <= 0) return 0;
    if (q >= 1023) return 0xFFFF;
    return ((q << 16) + 0x8000) >> 10;
}

void put_bits_le(uint8_t blk[16], unsigned *bit_pos, uint32_t val, unsigned count)
{
    unsigned pos = *bit_pos;
    for (unsigned i = 0; i < count; ++i) {
        if ((val >> i) & 1u) {
            unsigned b = pos + i;
            blk[b >> 3] |= static_cast<uint8_t>(1u << (b & 7u));
        }
    }
    *bit_pos = pos + count;
}

/* Encode one 4x4 block of HDR float RGBA into BC6H UF16 Mode 11 (1-subset 10.10.10 + 10.10.10, 4-bit weights). */
void encode_bc6h_mode11_block(uint8_t dst[16], const float block_rgba[16 * 4])
{
    static const int W4[16] = {0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64};
    int h16[16][3];
    int mean[3] = {0, 0, 0};
    for (int i = 0; i < 16; ++i) {
        for (int c = 0; c < 3; ++c) {
            h16[i][c] = static_cast<int>(float_to_uf16_bits(block_rgba[i * 4 + c]));
            mean[c] += h16[i][c];
        }
    }
    mean[0] /= 16;
    mean[1] /= 16;
    mean[2] /= 16;

    /* Farthest-point endpoint selection in half-float bit space. */
    int i_low = 0;
    int64_t best_d = -1;
    for (int i = 0; i < 16; ++i) {
        int64_t dx = h16[i][0] - mean[0];
        int64_t dy = h16[i][1] - mean[1];
        int64_t dz = h16[i][2] - mean[2];
        int64_t d = dx * dx + dy * dy + dz * dz;
        if (d > best_d) { best_d = d; i_low = i; }
    }
    int i_high = i_low;
    best_d = -1;
    for (int i = 0; i < 16; ++i) {
        int64_t dx = h16[i][0] - h16[i_low][0];
        int64_t dy = h16[i][1] - h16[i_low][1];
        int64_t dz = h16[i][2] - h16[i_low][2];
        int64_t d = dx * dx + dy * dy + dz * dz;
        if (d > best_d) { best_d = d; i_high = i; }
    }

    int q0[3], q1[3], u0[3], u1[3];
    for (int c = 0; c < 3; ++c) {
        auto to_q10 = [](int h) -> int {
            if (h <= 0) return 0;
            if (h >= 0x7BFF) return 1023;
            int q = (h >= 15) ? ((h - 15 + 15) / 31) : 0;
            return q < 0 ? 0 : (q > 1023 ? 1023 : q);
        };
        q0[c] = to_q10(h16[i_low][c]);
        q1[c] = to_q10(h16[i_high][c]);
        u0[c] = bc6h_unq_10(q0[c]);
        u1[c] = bc6h_unq_10(q1[c]);
    }

    uint32_t indices[16];
    for (int i = 0; i < 16; ++i) {
        uint32_t best_idx = 0;
        int64_t min_err = INT64_MAX;
        for (uint32_t idx = 0; idx < 16; ++idx) {
            int w = W4[idx];
            int64_t err = 0;
            for (int c = 0; c < 3; ++c) {
                int val = (u0[c] * (64 - w) + u1[c] * w + 32) >> 6;
                int rec_h16 = (val * 31) >> 6;
                int64_t diff = rec_h16 - h16[i][c];
                err += diff * diff;
            }
            if (err < min_err) {
                min_err = err;
                best_idx = idx;
            }
        }
        indices[i] = best_idx;
    }

    /* Anchor texel 0 omits its high bit (must be < 8). Swap endpoints if needed. */
    if (indices[0] >= 8u) {
        for (int c = 0; c < 3; ++c) std::swap(q0[c], q1[c]);
        for (int i = 0; i < 16; ++i) indices[i] = 15u - indices[i];
    }

    std::memset(dst, 0, 16);
    unsigned bit = 0;
    put_bits_le(dst, &bit, 3u, 5); /* Mode 11 = 00011 */
    put_bits_le(dst, &bit, static_cast<uint32_t>(q0[0]), 10);
    put_bits_le(dst, &bit, static_cast<uint32_t>(q0[1]), 10);
    put_bits_le(dst, &bit, static_cast<uint32_t>(q0[2]), 10);
    put_bits_le(dst, &bit, static_cast<uint32_t>(q1[0]), 10);
    put_bits_le(dst, &bit, static_cast<uint32_t>(q1[1]), 10);
    put_bits_le(dst, &bit, static_cast<uint32_t>(q1[2]), 10);
    for (int i = 0; i < 16; ++i) {
        put_bits_le(dst, &bit, indices[i], i == 0 ? 3u : 4u);
    }
}

void extract_block_rgba8(const uint8_t *rgba, uint32_t w, uint32_t h, uint32_t bx, uint32_t by, uint8_t out_blk[64])
{
    for (uint32_t py = 0; py < 4; ++py) {
        uint32_t sy = (by + py < h) ? (by + py) : (h - 1);
        for (uint32_t px = 0; px < 4; ++px) {
            uint32_t sx = (bx + px < w) ? (bx + px) : (w - 1);
            std::memcpy(out_blk + (py * 4 + px) * 4, rgba + (static_cast<size_t>(sy) * w + sx) * 4, 4);
        }
    }
}

void extract_block_rgba_f32(const float *rgba, uint32_t w, uint32_t h, uint32_t bx, uint32_t by, float out_blk[64])
{
    for (uint32_t py = 0; py < 4; ++py) {
        uint32_t sy = (by + py < h) ? (by + py) : (h - 1);
        for (uint32_t px = 0; px < 4; ++px) {
            uint32_t sx = (bx + px < w) ? (bx + px) : (w - 1);
            std::memcpy(out_blk + (py * 4 + px) * 4, rgba + (static_cast<size_t>(sy) * w + sx) * 4, 4 * sizeof(float));
        }
    }
}

} /* namespace */

extern "C" {

int df_image_load_rgba8(const char *path, uint8_t **out_rgba, int *out_w, int *out_h, df_diag_list_t *diags)
{
    if (out_rgba) *out_rgba = nullptr;
    if (out_w) *out_w = 0;
    if (out_h) *out_h = 0;
    if (!path || !path[0] || !out_rgba || !out_w || !out_h) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_INVALID_ARG", path ? path : "", 0, "Invalid arguments to df_image_load_rgba8.");
        return 0;
    }

    if (has_ext_ci(path, ".exr") || has_ext_ci(path, ".hdr")) {
        float *hdr = nullptr;
        int w = 0, h = 0;
        if (!df_image_load_hdr_rgba(path, &hdr, &w, &h, diags)) return 0;
        size_t px = static_cast<size_t>(w) * static_cast<size_t>(h);
        uint8_t *ldr = static_cast<uint8_t *>(std::malloc(px * 4));
        if (!ldr) {
            std::free(hdr);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_OOM", path, 0, "Out of memory converting HDR image to RGBA8.");
            return 0;
        }
        for (size_t i = 0; i < px; ++i) {
            for (int c = 0; c < 3; ++c) {
                float v = hdr[i * 4 + c];
                float mapped = (v > 0.0f) ? (v / (1.0f + v)) : 0.0f;
                ldr[i * 4 + c] = linear_to_srgb_u8(mapped);
            }
            float a = hdr[i * 4 + 3];
            if (!std::isfinite(a)) a = 1.0f;
            a = a < 0.0f ? 0.0f : (a > 1.0f ? 1.0f : a);
            ldr[i * 4 + 3] = static_cast<uint8_t>(a * 255.0f + 0.5f);
        }
        std::free(hdr);
        *out_rgba = ldr;
        *out_w = w;
        *out_h = h;
        return 1;
    }

    int w = 0, h = 0, comp = 0;
    stbi_uc *data = stbi_load(path, &w, &h, &comp, 4);
    if (!data || w <= 0 || h <= 0) {
        if (data) stbi_image_free(data);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_LOAD_FAILED", path, 0, "Failed to load image file via stb_image.");
        return 0;
    }
    *out_rgba = static_cast<uint8_t *>(data);
    *out_w = w;
    *out_h = h;
    return 1;
}

int df_image_load_hdr_rgba(const char *path, float **out_rgba_f32, int *out_w, int *out_h, df_diag_list_t *diags)
{
    if (out_rgba_f32) *out_rgba_f32 = nullptr;
    if (out_w) *out_w = 0;
    if (out_h) *out_h = 0;
    if (!path || !path[0] || !out_rgba_f32 || !out_w || !out_h) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_INVALID_ARG", path ? path : "", 0, "Invalid arguments to df_image_load_hdr_rgba.");
        return 0;
    }

    if (has_ext_ci(path, ".exr")) {
        float *exr_rgba = nullptr;
        int w = 0, h = 0;
        const char *err = nullptr;
        int rc = LoadEXR(&exr_rgba, &w, &h, path, &err);
        if (rc != TINYEXR_SUCCESS || !exr_rgba || w <= 0 || h <= 0) {
            char msg[512];
            std::snprintf(msg, sizeof(msg), "Failed to load OpenEXR image: %s", err ? err : "unknown error");
            if (err) FreeEXRErrorMessage(err);
            if (exr_rgba) std::free(exr_rgba);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_EXR_LOAD_FAILED", path, 0, msg);
            return 0;
        }
        *out_rgba_f32 = exr_rgba;
        *out_w = w;
        *out_h = h;
        return 1;
    }

    if (stbi_is_hdr(path) || has_ext_ci(path, ".hdr")) {
        int w = 0, h = 0, comp = 0;
        float *hdr = stbi_loadf(path, &w, &h, &comp, 4);
        if (!hdr || w <= 0 || h <= 0) {
            if (hdr) stbi_image_free(hdr);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_HDR_LOAD_FAILED", path, 0, "Failed to load Radiance .hdr image.");
            return 0;
        }
        *out_rgba_f32 = hdr;
        *out_w = w;
        *out_h = h;
        return 1;
    }

    uint8_t *ldr = nullptr;
    int w = 0, h = 0;
    if (!df_image_load_rgba8(path, &ldr, &w, &h, diags)) return 0;
    size_t px = static_cast<size_t>(w) * static_cast<size_t>(h);
    float *fbuf = static_cast<float *>(std::malloc(px * 4 * sizeof(float)));
    if (!fbuf) {
        std::free(ldr);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_OOM", path, 0, "Out of memory promoting LDR image to float32.");
        return 0;
    }
    for (size_t i = 0; i < px; ++i) {
        fbuf[i * 4 + 0] = srgb_u8_to_linear(ldr[i * 4 + 0]);
        fbuf[i * 4 + 1] = srgb_u8_to_linear(ldr[i * 4 + 1]);
        fbuf[i * 4 + 2] = srgb_u8_to_linear(ldr[i * 4 + 2]);
        fbuf[i * 4 + 3] = static_cast<float>(ldr[i * 4 + 3]) / 255.0f;
    }
    std::free(ldr);
    *out_rgba_f32 = fbuf;
    *out_w = w;
    *out_h = h;
    return 1;
}

int df_image_write_png(const char *path, int w, int h, const uint8_t *rgba8)
{
    if (!path || w <= 0 || h <= 0 || !rgba8) return 0;
    df_img_ensure_parent_dir(path);
    return stbi_write_png(path, w, h, 4, rgba8, w * 4) != 0 ? 1 : 0;
}

int df_image_write_tga(const char *path, int w, int h, const uint8_t *rgba8)
{
    if (!path || w <= 0 || h <= 0 || !rgba8) return 0;
    df_img_ensure_parent_dir(path);
    return stbi_write_tga(path, w, h, 4, rgba8) != 0 ? 1 : 0;
}

int df_image_write_hdr(const char *path, int w, int h, const float *rgba_f32)
{
    if (!path || w <= 0 || h <= 0 || !rgba_f32) return 0;
    df_img_ensure_parent_dir(path);
    return stbi_write_hdr(path, w, h, 4, rgba_f32) != 0 ? 1 : 0;
}

int df_image_write_exr(const char *path, int w, int h, const float *rgba_f32, df_diag_list_t *diags)
{
    if (!path || w <= 0 || h <= 0 || !rgba_f32) return 0;
    df_img_ensure_parent_dir(path);
    const char *err = nullptr;
    int rc = SaveEXR(rgba_f32, w, h, 4, 0, path, &err);
    if (rc != TINYEXR_SUCCESS) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMG_EXR_WRITE_FAILED", path, 0, err ? err : "SaveEXR failed.");
        if (err) FreeEXRErrorMessage(err);
        return 0;
    }
    return 1;
}

int df_img_encode_bc1_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba || !w || !h || !out_buf || !out_len) return 0;
    ensure_bcn_initialized();
    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 8u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    uint8_t blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba8(rgba, w, h, bx * 4u, by * 4u, blk);
            rgbcx::encode_bc1(10u, dst + (static_cast<size_t>(by) * bw + bx) * 8u, blk, false, false);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

int df_img_encode_bc3_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba || !w || !h || !out_buf || !out_len) return 0;
    ensure_bcn_initialized();
    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 16u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    uint8_t blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba8(rgba, w, h, bx * 4u, by * 4u, blk);
            rgbcx::encode_bc3_hq(10u, dst + (static_cast<size_t>(by) * bw + bx) * 16u, blk);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

int df_img_encode_bc4_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint32_t chan, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba || !w || !h || chan >= 4u || !out_buf || !out_len) return 0;
    ensure_bcn_initialized();
    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 8u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    uint8_t blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba8(rgba, w, h, bx * 4u, by * 4u, blk);
            rgbcx::encode_bc4_hq(dst + (static_cast<size_t>(by) * bw + bx) * 8u, blk + chan, 4u);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

int df_img_encode_bc5_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint32_t chan0, uint32_t chan1, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba || !w || !h || chan0 >= 4u || chan1 >= 4u || !out_buf || !out_len) return 0;
    ensure_bcn_initialized();
    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 16u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    uint8_t blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba8(rgba, w, h, bx * 4u, by * 4u, blk);
            rgbcx::encode_bc5_hq(dst + (static_cast<size_t>(by) * bw + bx) * 16u, blk, chan0, chan1, 4u);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

int df_img_encode_bc7_mip(const uint8_t *rgba, uint32_t w, uint32_t h, int perceptual_srgb, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba || !w || !h || !out_buf || !out_len) return 0;
    ensure_bcn_initialized();
    bc7enc_compress_block_params params;
    bc7enc_compress_block_params_init(&params);
    if (perceptual_srgb) {
        bc7enc_compress_block_params_init_perceptual_weights(&params);
    } else {
        bc7enc_compress_block_params_init_linear_weights(&params);
    }
    params.m_max_partitions = 64u;
    params.m_uber_level = 1u;

    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 16u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    uint8_t blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba8(rgba, w, h, bx * 4u, by * 4u, blk);
            bc7enc_compress_block(dst + (static_cast<size_t>(by) * bw + bx) * 16u, blk, &params);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

int df_img_encode_bc6h_mip(const float *rgba_f32, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len)
{
    if (!rgba_f32 || !w || !h || !out_buf || !out_len) return 0;
    uint32_t bw = (w + 3u) / 4u, bh = (h + 3u) / 4u;
    size_t sz = static_cast<size_t>(bw) * bh * 16u;
    uint8_t *dst = static_cast<uint8_t *>(std::malloc(sz));
    if (!dst) return 0;
    float blk[64];
    for (uint32_t by = 0; by < bh; ++by) {
        for (uint32_t bx = 0; bx < bw; ++bx) {
            extract_block_rgba_f32(rgba_f32, w, h, bx * 4u, by * 4u, blk);
            encode_bc6h_mode11_block(dst + (static_cast<size_t>(by) * bw + bx) * 16u, blk);
        }
    }
    *out_buf = dst;
    *out_len = sz;
    return 1;
}

} /* extern "C" */
