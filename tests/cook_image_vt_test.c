/* cook_image_vt_test.c -- Hermetic binary round-trip verification suite for
 * DOOM 2016 BIM v7 (.bimage) 2D & 6-face cubemap codecs (BC1/BC3/BC4/BC5/BC6H/BC7
 * decoded back via bcn.h) and 12-level MEGA2 + VMTR virtual-texture pyramids
 * (hdp_encode -> hdp_decode round-trip across all 3 surface planes).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cook/df_cook.h"
#include "cook/image/df_image_ext.h"
#include "snappack.h"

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

static uint8_t *read_bytes_file(const char *path, size_t *out_len)
{
    *out_len = 0;
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0) { fclose(f); return NULL; }
    uint8_t *b = (uint8_t *)malloc((size_t)sz + 1u);
    if (!b) { fclose(f); return NULL; }
    if (sz > 0 && fread(b, 1, (size_t)sz, f) != (size_t)sz) {
        free(b);
        fclose(f);
        return NULL;
    }
    fclose(f);
    b[sz] = 0;
    *out_len = (size_t)sz;
    return b;
}

static int verify_snappack_module(const char *path, unsigned expected_mod)
{
    size_t len = 0;
    uint8_t *raw = read_bytes_file(path, &len);
    if (!raw) return 0;
    spk_span *spans = NULL;
    size_t nspans = spk_plan(raw, len, &spans);
    int ok = (nspans > 0 && spans != NULL && spans[0].module == expected_mod);
    if (ok && expected_mod == SPK_MOD_BIMAGE) {
        for (size_t i = 0; i < nspans; ++i) {
            size_t cap = spans[i].size * 2u + 4096u;
            uint8_t *enc = (uint8_t *)malloc(cap);
            uint8_t *dec = (uint8_t *)malloc(spans[i].size ? spans[i].size : 1u);
            size_t stored = spk_encode(raw, len, &spans[i], enc, cap);
            if (stored == 0 || !spk_decode(enc, stored, dec, spans[i].size) ||
                memcmp(dec, raw + spans[i].offset, spans[i].size) != 0) {
                ok = 0;
            }
            free(enc);
            free(dec);
        }
    }
    free(spans);
    free(raw);
    return ok;
}

/* 1. BIM v7 2D usages: Albedo BC7, Normal BC5, Specular BC7/BC1, Smoothness/Roughness BC4, Alpha-Coverage BC3 */
static void test_bimage_2d_codecs(const char *tmp_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    const int W = 32, H = 32;
    uint8_t *albedo = (uint8_t *)malloc((size_t)W * H * 4u);
    uint8_t *normal = (uint8_t *)malloc((size_t)W * H * 4u);
    uint8_t *rough  = (uint8_t *)malloc((size_t)W * H * 4u);
    uint8_t *cutout = (uint8_t *)malloc((size_t)W * H * 4u);

    for (int y = 0; y < H; ++y) {
        for (int x = 0; x < W; ++x) {
            size_t o = ((size_t)y * W + x) * 4u;
            /* Quadrant colors for BC7 / BC1 fidelity check */
            albedo[o + 0] = (x < 16) ? 220u : 40u;
            albedo[o + 1] = (y < 16) ? 180u : 50u;
            albedo[o + 2] = 90u;
            albedo[o + 3] = 255u;

            /* Tilted tangent-space normal (+0.6, -0.4, +0.6928) -> (204, 77, 216) */
            normal[o + 0] = 204u;
            normal[o + 1] = 77u;
            normal[o + 2] = 216u;
            normal[o + 3] = 255u;

            /* Left half roughness = 51 (0.20 -> smoothness 0.80 = 204); right half roughness = 204 (0.80 -> smoothness 0.20 = 51) */
            uint8_t rv = (x < 16) ? 51u : 204u;
            rough[o + 0] = rv; rough[o + 1] = rv; rough[o + 2] = rv; rough[o + 3] = 255u;

            /* Fine 1-pixel alpha grate: 50% of texels have alpha=220 (>= 128), 50% have alpha=0.
             * Plain box-averaged mips collapse every pixel to alpha=110 (< 128 => 0% coverage!),
             * whereas preserve_alpha_coverage=1 keeps >= 0.5 coverage intact!
             */
            cutout[o + 0] = 240u;
            cutout[o + 1] = 200u;
            cutout[o + 2] = 120u;
            cutout[o + 3] = ((x + y) & 1) ? 220u : 0u;
        }
    }

    char png_albedo[1200], tga_normal[1200], png_rough[1200], png_cutout[1200];
    snprintf(png_albedo, sizeof(png_albedo), "%s\\albedo.png", tmp_dir);
    snprintf(tga_normal, sizeof(tga_normal), "%s\\normal.tga", tmp_dir);
    snprintf(png_rough,  sizeof(png_rough),  "%s\\rough.png",  tmp_dir);
    snprintf(png_cutout, sizeof(png_cutout), "%s\\cutout.png", tmp_dir);

    CHECK(df_image_write_png(png_albedo, W, H, albedo) == 1, "wrote albedo.png");
    CHECK(df_image_write_tga(tga_normal, W, H, normal) == 1, "wrote normal.tga");
    CHECK(df_image_write_png(png_rough,  W, H, rough)  == 1, "wrote rough.png");
    CHECK(df_image_write_png(png_cutout, W, H, cutout) == 1, "wrote cutout.png");

    /* A. DF_IMG_ALBEDO_SRGB -> BC7 */
    char bim_albedo[1200];
    snprintf(bim_albedo, sizeof(bim_albedo), "%s\\albedo.bimage", tmp_dir);
    df_cook_image_req_t req_a = { DF_IMG_ALBEDO_SRGB, png_albedo, bim_albedo, 1, 0 };
    CHECK(df_cook_image(&req_a, &diags) == 1, "df_cook_image DF_IMG_ALBEDO_SRGB succeeded");
    CHECK(verify_snappack_module(bim_albedo, SPK_MOD_BIMAGE), "snappack SPK_MOD_BIMAGE round-trips BC7 .bimage");
    {
        df_bimage_file_t img;
        CHECK(df_bimage_read_file(bim_albedo, &img, &diags) == 1, "df_bimage_read_file BC7 albedo");
        CHECK(img.texture_type == DF_BIM_TT_2D && img.fmt_block[0] == DF_BIM_FMT_BC7, "albedo uses TT_2D FMT_BC7");
        CHECK(img.mip_level_count == 4u && img.mip_record_count == 4u, "32x32 BC7 generated 4 mip levels down to 4x4 block minimum (32..4)");

        uint8_t *dec = NULL; uint32_t dw = 0, dh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&img, 0u, &dec, &dw, &dh, &diags) == 1, "bcn.h decoded BC7 mip 0");
        if (dec) {
            size_t q0 = (4u * W + 4u) * 4u;
            size_t q3 = (24u * W + 24u) * 4u;
            CHECK(abs((int)dec[q0 + 0] - 220) <= 6 && abs((int)dec[q0 + 1] - 180) <= 6, "BC7 top-left color accurate");
            CHECK(abs((int)dec[q3 + 0] - 40)  <= 6 && abs((int)dec[q3 + 1] - 50)  <= 6, "BC7 bottom-right color accurate");
            free(dec);
        }
        df_bimage_free(&img);
    }

    /* B. DF_IMG_NORMAL_RG -> BC5 */
    char bim_normal[1200];
    snprintf(bim_normal, sizeof(bim_normal), "%s\\normal.bimage", tmp_dir);
    df_cook_image_req_t req_n = { DF_IMG_NORMAL_RG, tga_normal, bim_normal, 1, 0 };
    CHECK(df_cook_image(&req_n, &diags) == 1, "df_cook_image DF_IMG_NORMAL_RG (.tga) succeeded");
    {
        df_bimage_file_t img;
        CHECK(df_bimage_read_file(bim_normal, &img, &diags) == 1, "df_bimage_read_file BC5 normal");
        CHECK(img.fmt_block[0] == DF_BIM_FMT_BC5, "normal map uses FMT_BC5");
        uint8_t *dec = NULL; uint32_t dw = 0, dh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&img, 0u, &dec, &dw, &dh, &diags) == 1, "bcn.h decoded BC5 mip 0");
        if (dec) {
            /* bcn_decode_bc5 decodes 2-channel BC5 as ch0 -> RGB, ch1 -> A */
            CHECK(abs((int)dec[0] - 204) <= 4 && abs((int)dec[3] - 77) <= 4,
                  "BC5 RG normal decoded ch0 (X) and ch1 (Y) accurately via bcn.h");
            free(dec);
        }
        df_bimage_free(&img);
    }

    /* C. DF_IMG_SPECULAR_LINEAR -> BC1 via df_cook_image_ex */
    char bim_spec[1200];
    snprintf(bim_spec, sizeof(bim_spec), "%s\\spec_bc1.bimage", tmp_dir);
    df_cook_image_ext_req_t req_s;
    memset(&req_s, 0, sizeof(req_s));
    req_s.base.usage = DF_IMG_SPECULAR_LINEAR;
    req_s.base.input_path = png_albedo;
    req_s.base.output_path = bim_spec;
    req_s.base.generate_mips = 1;
    req_s.format_override = DF_BIM_FMT_BC1;
    CHECK(df_cook_image_ex(&req_s, &diags) == 1, "df_cook_image_ex DF_IMG_SPECULAR_LINEAR (FMT_BC1) succeeded");
    {
        df_bimage_file_t img;
        CHECK(df_bimage_read_file(bim_spec, &img, &diags) == 1 && img.fmt_block[0] == DF_BIM_FMT_BC1,
              "specular override produced FMT_BC1");
        uint8_t *dec = NULL; uint32_t dw = 0, dh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&img, 0u, &dec, &dw, &dh, &diags) == 1, "bcn.h decoded BC1 mip 0");
        free(dec);
        df_bimage_free(&img);
    }

    /* D. DF_IMG_ROUGHNESS_TO_SMOOTHNESS -> BC4 (smoothness = 1.0 - roughness) */
    char bim_smooth[1200];
    snprintf(bim_smooth, sizeof(bim_smooth), "%s\\smooth.bimage", tmp_dir);
    df_cook_image_req_t req_r = { DF_IMG_ROUGHNESS_TO_SMOOTHNESS, png_rough, bim_smooth, 1, 0 };
    CHECK(df_cook_image(&req_r, &diags) == 1, "df_cook_image DF_IMG_ROUGHNESS_TO_SMOOTHNESS succeeded");
    {
        df_bimage_file_t img;
        CHECK(df_bimage_read_file(bim_smooth, &img, &diags) == 1 && img.fmt_block[0] == DF_BIM_FMT_BC4,
              "roughness->smoothness produced FMT_BC4");
        uint8_t *dec = NULL; uint32_t dw = 0, dh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&img, 0u, &dec, &dw, &dh, &diags) == 1, "bcn.h decoded BC4 mip 0");
        if (dec) {
            uint8_t left_s  = dec[(8u * W + 4u) * 4u + 0];
            uint8_t right_s = dec[(8u * W + 24u) * 4u + 0];
            CHECK(abs((int)left_s - 204) <= 4 && abs((int)right_s - 51) <= 4,
                  "roughness [0.20, 0.80] inverted cleanly to smoothness [0.80, 0.20]");
            free(dec);
        }
        df_bimage_free(&img);
    }

    /* E. DF_IMG_MASK_ALPHA & DF_IMG_UI_DXT5 -> FMT_BC3 (DXT5) with mip-alpha coverage preservation */
    char bim_ui[1200];
    snprintf(bim_ui, sizeof(bim_ui), "%s\\ui_cutout.bimage", tmp_dir);
    df_cook_image_req_t req_u = { DF_IMG_UI_DXT5, png_cutout, bim_ui, 1, 1 /* preserve_alpha_coverage */ };
    CHECK(df_cook_image(&req_u, &diags) == 1, "df_cook_image DF_IMG_UI_DXT5 (preserve_alpha_coverage=1) succeeded");
    {
        df_bimage_file_t img;
        CHECK(df_bimage_read_file(bim_ui, &img, &diags) == 1 && img.fmt_block[0] == DF_BIM_FMT_BC3,
              "UI / mask image produced FMT_BC3 (DXT5)");
        uint8_t *dec_mip2 = NULL; uint32_t mw = 0, mh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&img, 2u, &dec_mip2, &mw, &mh, &diags) == 1, "decoded DXT5 8x8 mip 2");
        if (dec_mip2) {
            uint32_t pass = 0;
            for (uint32_t i = 0; i < mw * mh; ++i) {
                if (dec_mip2[i * 4u + 3u] >= 128u) pass++;
            }
            CHECK(pass > 0u, "preserve_alpha_coverage=1 prevented alpha-test collapse on coarse mip");
            free(dec_mip2);
        }
        df_bimage_free(&img);
    }

    /* F. DF_IMG_SMOOTHNESS_LINEAR -> FMT_BC4 & DF_IMG_MASK_ALPHA -> FMT_BC3 */
    char bim_smlin[1200], bim_mask[1200];
    snprintf(bim_smlin, sizeof(bim_smlin), "%s\\smooth_lin.bimage", tmp_dir);
    snprintf(bim_mask,  sizeof(bim_mask),  "%s\\mask_alpha.bimage", tmp_dir);
    df_cook_image_req_t req_sl = { DF_IMG_SMOOTHNESS_LINEAR, png_rough, bim_smlin, 1, 0 };
    df_cook_image_req_t req_ma = { DF_IMG_MASK_ALPHA, png_cutout, bim_mask, 1, 1 };
    CHECK(df_cook_image(&req_sl, &diags) == 1, "df_cook_image DF_IMG_SMOOTHNESS_LINEAR succeeded");
    CHECK(df_cook_image(&req_ma, &diags) == 1, "df_cook_image DF_IMG_MASK_ALPHA succeeded");
    {
        df_bimage_file_t isl, ima;
        CHECK(df_bimage_read_file(bim_smlin, &isl, &diags) == 1 && isl.fmt_block[0] == DF_BIM_FMT_BC4,
              "DF_IMG_SMOOTHNESS_LINEAR produced FMT_BC4");
        CHECK(df_bimage_read_file(bim_mask, &ima, &diags) == 1 && ima.fmt_block[0] == DF_BIM_FMT_BC3,
              "DF_IMG_MASK_ALPHA produced FMT_BC3");
        uint8_t *dec = NULL; uint32_t dw = 0, dh = 0;
        CHECK(df_bimage_decode_mip_rgba8(&isl, 0u, &dec, &dw, &dh, &diags) == 1 &&
              abs((int)dec[(8u * W + 4u) * 4u] - 51) <= 4 &&
              abs((int)dec[(8u * W + 24u) * 4u] - 204) <= 4,
              "DF_IMG_SMOOTHNESS_LINEAR preserved linear [0.20, 0.80] values without inversion");
        free(dec);
        df_bimage_free(&isl);
        df_bimage_free(&ima);
    }

    free(albedo); free(normal); free(rough); free(cutout);
    df_diag_list_free(&diags);
}

/* 2. HDR .EXR & .HDR Equirectangular Panorama -> 6-face TT_CUBIC FMT_BC6H Cubemap */
static void test_cubemap_bc6h_exr_and_hdr(const char *tmp_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    const int EW = 64, EH = 32;
    float *pano = (float *)malloc((size_t)EW * EH * 4u * sizeof(float));
    const double pi = 3.14159265358979323846;

    /* Encode directional HDR sky: +Z zenith bright blue (4.0), +X horizon warm sun (6.0, 2.5, 0.5) */
    for (int y = 0; y < EH; ++y) {
        double phi = (0.5 - ((double)y + 0.5) / (double)EH) * pi;
        for (int x = 0; x < EW; ++x) {
            double theta = (((double)x + 0.5) / (double)EW - 0.5) * 2.0 * pi;
            float dx = (float)(cos(phi) * cos(theta));
            float dz = (float)(sin(phi));
            float sun = dx > 0.0f ? dx : 0.0f;
            float sky = dz > 0.0f ? dz : 0.0f;
            size_t o = ((size_t)y * EW + x) * 4u;
            pano[o + 0] = 0.2f + 5.0f * sun;
            pano[o + 1] = 0.2f + 2.0f * sun + 1.0f * sky;
            pano[o + 2] = 0.2f + 3.5f * sky;
            pano[o + 3] = 1.0f;
        }
    }

    char exr_path[1200], hdr_path[1200], bim_exr[1200], bim_hdr[1200];
    snprintf(exr_path, sizeof(exr_path), "%s\\env.exr", tmp_dir);
    snprintf(hdr_path, sizeof(hdr_path), "%s\\env.hdr", tmp_dir);
    snprintf(bim_exr,  sizeof(bim_exr),  "%s\\env_exr.bimage", tmp_dir);
    snprintf(bim_hdr,  sizeof(bim_hdr),  "%s\\env_hdr.bimage", tmp_dir);

    CHECK(df_image_write_exr(exr_path, EW, EH, pano, &diags) == 1, "wrote env.exr via tinyexr");
    CHECK(df_image_write_hdr(hdr_path, EW, EH, pano) == 1,         "wrote env.hdr via stb_image_write");
    free(pano);

    df_cook_image_req_t creq = { DF_IMG_CUBEMAP_BC6H, exr_path, bim_exr, 1, 0 };
    CHECK(df_cook_image(&creq, &diags) == 1, "df_cook_image DF_IMG_CUBEMAP_BC6H (.exr) succeeded");

    creq.input_path = hdr_path;
    creq.output_path = bim_hdr;
    CHECK(df_cook_image(&creq, &diags) == 1, "df_cook_image DF_IMG_CUBEMAP_BC6H (.hdr) succeeded");

    df_bimage_file_t cube;
    CHECK(df_bimage_read_file(bim_exr, &cube, &diags) == 1, "df_bimage_read_file TT_CUBIC BC6H");
    CHECK(cube.texture_type == DF_BIM_TT_CUBIC && cube.fmt_block[0] == DF_BIM_FMT_BC6H,
          "cubemap header has TT_CUBIC (2) and FMT_BC6H (22)");
    CHECK(cube.mip_record_count == (size_t)cube.mip_level_count * 6u,
          "cubemap contains 6 face records per mip level");

    /* Decode all 6 faces at mip 0 (mip-major order: records 0..5 are level 0 faces 0..5) via bcn.h BC6H UF16 decoder!
     * Face 0 (+X, sun) center should be strongly red-dominant; Face 4 (+Z, zenith) center should be blue-dominant.
     */
    uint8_t face_center[6][4];
    memset(face_center, 0, sizeof(face_center));
    int all_faces_ok = 1;
    for (size_t f = 0; f < 6u; ++f) {
        size_t rec_idx = f; /* mip-major order: level 0, face f */
        uint8_t *dec = NULL; uint32_t fw = 0, fh = 0;
        if (!df_bimage_decode_mip_rgba8(&cube, rec_idx, &dec, &fw, &fh, &diags) || !dec) {
            all_faces_ok = 0;
        } else {
            size_t mid = ((size_t)(fh / 2u) * fw + (fw / 2u)) * 4u;
            memcpy(face_center[f], dec + mid, 4u);
            free(dec);
        }
    }
    CHECK(all_faces_ok, "bcn.h decoded all 6 BC6H cubemap faces at mip 0");
    CHECK(face_center[0][0] > face_center[0][2] + 40, "+X BC6H cubemap face captured bright warm sun");
    CHECK(face_center[4][2] > face_center[4][0] + 40, "+Z BC6H cubemap face captured blue zenith sky");

    df_bimage_free(&cube);
    df_diag_list_free(&diags);
}

/* 3. 12-Level .vmtr + .mega2 HDP Virtual-Texture Pyramid Round-Trip */
static void test_vt_family_mega2_hdp_roundtrip(const char *tmp_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    const int TW = 128, TH = 128;
    uint8_t *alb = (uint8_t *)malloc((size_t)TW * TH * 4u);
    uint8_t *nrm = (uint8_t *)malloc((size_t)TW * TH * 4u);
    uint8_t *spc = (uint8_t *)malloc((size_t)TW * TH * 4u);
    uint8_t *rgh = (uint8_t *)malloc((size_t)TW * TH * 4u);

    for (size_t i = 0; i < (size_t)TW * TH; ++i) {
        alb[i * 4u + 0] = 200u; alb[i * 4u + 1] = 110u; alb[i * 4u + 2] = 60u;  alb[i * 4u + 3] = 255u;
        nrm[i * 4u + 0] = 180u; nrm[i * 4u + 1] = 90u;  nrm[i * 4u + 2] = 220u; nrm[i * 4u + 3] = 255u;
        spc[i * 4u + 0] = 56u;  spc[i * 4u + 1] = 64u;  spc[i * 4u + 2] = 72u;  spc[i * 4u + 3] = 255u;
        /* Roughness = 64 (~0.25) -> Smoothness = 255 - 64 = 191 (~0.75) */
        rgh[i * 4u + 0] = 64u;  rgh[i * 4u + 1] = 64u;  rgh[i * 4u + 2] = 64u;  rgh[i * 4u + 3] = 255u;
    }

    char p_alb[1200], p_nrm[1200], p_spc[1200], p_rgh[1200], out_vmtr[1200], out_mega2[1200];
    snprintf(p_alb,     sizeof(p_alb),     "%s\\vt_albedo.png", tmp_dir);
    snprintf(p_nrm,     sizeof(p_nrm),     "%s\\vt_normal.png", tmp_dir);
    snprintf(p_spc,     sizeof(p_spc),     "%s\\vt_spec.png",   tmp_dir);
    snprintf(p_rgh,     sizeof(p_rgh),     "%s\\vt_rough.png",  tmp_dir);
    snprintf(out_vmtr,  sizeof(out_vmtr),  "%s\\test_tile.vmtr", tmp_dir);
    snprintf(out_mega2, sizeof(out_mega2), "%s\\test_tile.mega2", tmp_dir);

    CHECK(df_image_write_png(p_alb, TW, TH, alb) == 1, "wrote vt_albedo.png");
    CHECK(df_image_write_png(p_nrm, TW, TH, nrm) == 1, "wrote vt_normal.png");
    CHECK(df_image_write_png(p_spc, TW, TH, spc) == 1, "wrote vt_spec.png");
    CHECK(df_image_write_png(p_rgh, TW, TH, rgh) == 1, "wrote vt_rough.png");
    free(alb); free(nrm); free(spc); free(rgh);

    df_cook_vt_req_t vreq;
    memset(&vreq, 0, sizeof(vreq));
    vreq.albedo_path           = p_alb;
    vreq.normal_path           = p_nrm;
    vreq.specular_path         = p_spc;
    vreq.smoothness_path       = p_rgh;
    vreq.roughness_input       = 1;
    vreq.material_logical_path = "materials/custom/test_tile";
    vreq.out_vmtr_path         = out_vmtr;
    vreq.out_mega2_path        = out_mega2;

    CHECK(df_cook_vt_family(&vreq, &diags) == 1, "df_cook_vt_family (.vmtr + .mega2) succeeded");
    CHECK(verify_snappack_module(out_mega2, SPK_MOD_MEGA2), "snappack SPK_MOD_MEGA2 recognizes cooked 12-level .mega2");

    /* Verify .vmtr declaration contents */
    size_t vmtr_len = 0;
    uint8_t *vmtr_txt = read_bytes_file(out_vmtr, &vmtr_len);
    CHECK(vmtr_txt != NULL && strstr((const char *)vmtr_txt, "virtualmapping") != NULL &&
          strstr((const char *)vmtr_txt, "materials/custom/test_tile") != NULL,
          ".vmtr contains virtualmapping block and logical path");
    free(vmtr_txt);

    /* Inspect .mega2 12-level pyramid header & cell index */
    df_vt_mega2_info_t minfo;
    CHECK(df_mega2_inspect_file(out_mega2, &minfo, &diags) == 1, "df_mega2_inspect_file accepted cooked .mega2");
    CHECK(minfo.cell_count == DF_MEGA2_CELLS && minfo.page_count >= 12u,
          ".mega2 has 349,527 pyramid cells and populated all 12 pyramid levels");
    CHECK(minfo.levels[0].w == 512u && minfo.levels[11].w == 1u, ".mega2 square 512..1 level dimensions valid");

    /* Read L0 page (0,0) and L11 root page (0,0) and decode all 3 HDP planes via hdp_decode! */
    uint8_t *p0 = NULL, *p11 = NULL;
    size_t p0_len = 0, p11_len = 0;
    CHECK(df_mega2_read_cell_page(out_mega2, 0u,  0u, 0u, &p0,  &p0_len,  &diags) == 1, "read L0 (0,0) HDP page");
    CHECK(df_mega2_read_cell_page(out_mega2, 11u, 0u, 0u, &p11, &p11_len, &diags) == 1, "read L11 (0,0) HDP page");

    if (p0) {
        uint8_t *pl0 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl1 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl2 = (uint8_t *)malloc(128u * 128u * 4u);
        CHECK(df_vt_page_decode_planes(p0, p0_len, pl0, pl1, pl2, &diags) == 1,
              "hdp_decode decoded all 3 planes of L0 page");

        /* Sample payload center texel (64, 64) across Plane 0, Plane 1, Plane 2 */
        size_t c = (64u * 128u + 64u) * 4u;
        CHECK(abs((int)pl0[c + 0] - 200) <= 6 && abs((int)pl0[c + 1] - 110) <= 6 && abs((int)pl0[c + 2] - 60) <= 6,
              "HDP Plane 0 RGB reconstructed Albedo RGB");
        CHECK(abs((int)pl0[c + 3] - 180) <= 6 && abs((int)pl1[c + 3] - 90) <= 6,
              "HDP Plane 0 A / Plane 1 A reconstructed Normal XY");
        CHECK(abs((int)pl1[c + 0] - 56) <= 6 && abs((int)pl1[c + 1] - 64) <= 6 && abs((int)pl1[c + 2] - 72) <= 6,
              "HDP Plane 1 RGB reconstructed Specular RGB");
        /* VT Plane 2 A encodes sRGB(1.0 - roughness) = sRGB(1.0 - 64/255) ~= 225 (DeGamma'd in lit VT shader) */
        CHECK(abs((int)pl2[c + 3] - 225) <= 6,
              "HDP Plane 2 A reconstructed sRGB-encoded Roughness->Smoothness (~225)");

        /* Verify 4px outer corner border is populated (jxrlib subversion=0 corner overlap gain differs slightly from interior) */
        size_t b = (1u * 128u + 1u) * 4u;
        CHECK(pl0[b + 0] > 150u && pl2[b + 3] > 170u,
              "128x128 VT page 4px outer border populated");

        free(pl0); free(pl1); free(pl2);
        free(p0);
    }

    /* Read L0 neighbor page (1, 1) covering ux=116..243 (clamped from 128x128 source out to 240x240 slot) */
    uint8_t *p0_11 = NULL;
    size_t p0_11_len = 0;
    CHECK(df_mega2_read_cell_page(out_mega2, 0u, 1u, 1u, &p0_11, &p0_11_len, &diags) == 1,
          "read L0 (1,1) neighbor HDP page for 128->240 slot clamping");
    if (p0_11) {
        uint8_t *pl0 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl1 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl2 = (uint8_t *)malloc(128u * 128u * 4u);
        CHECK(df_vt_page_decode_planes(p0_11, p0_11_len, pl0, pl1, pl2, &diags) == 1,
              "hdp_decode decoded all 3 planes of clamped L0 (1,1) page");
        size_t c = (64u * 128u + 64u) * 4u;
        CHECK(abs((int)pl0[c + 0] - 200) <= 6 && abs((int)pl2[c + 3] - 225) <= 6,
              "clamped L0 (1,1) VT page payload matches edge-clamped source within <= 6 LSB");
        free(pl0); free(pl1); free(pl2);
        free(p0_11);
    }
    if (p11) {
        uint8_t *pl0 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl1 = (uint8_t *)malloc(128u * 128u * 4u);
        uint8_t *pl2 = (uint8_t *)malloc(128u * 128u * 4u);
        CHECK(df_vt_page_decode_planes(p11, p11_len, pl0, pl1, pl2, &diags) == 1,
              "hdp_decode decoded all 3 planes of L11 apex page");
        free(pl0); free(pl1); free(pl2);
        free(p11);
    }

    df_diag_list_free(&diags);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char tmp_dir[MAX_PATH + 64];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(tmp_dir, sizeof(tmp_dir), "%sdf_cook_img_vt_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(tmp_dir);
    CreateDirectoryA(tmp_dir, NULL);

    test_bimage_2d_codecs(tmp_dir);
    test_cubemap_bc6h_exr_and_hdr(tmp_dir);
    test_vt_family_mega2_hdp_roundtrip(tmp_dir);

    remove_tree_ascii(tmp_dir);
    printf("cook_image_vt_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
