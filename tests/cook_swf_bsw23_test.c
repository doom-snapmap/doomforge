/* cook_swf_bsw23_test.c -- End-to-end verification of DOOM 2016 BSW v23 (0x42535717)
 * .bswf + mandatory companion FMT_DXT5 (.bimage) compiler & lossless .ui.json decompiler:
 *   1. Vector-only .ui.json -> BSW v23 .bswf + mandatory 128x4 (255,0,0,255) FMT_DXT5 .bimage
 *   2. Full HUD/terminal .ui.json (bitmaps, vector polygons/rects, Font, EditText, nested
 *      Sprite with tags {12, 26, 28, 70}, DoInitAction _z 3D visor depth + idGuiEntity
 *      ShowGui_AcceptCallback) -> 128-aligned FMT_DXT5 atlas .bimage + .bswf ->
 *      df_decompile_swf -> re-cook byte-exact .bswf round-trip!
 *   3. Raw uncompressed FWS .swf v15 ingestion -> BSW v23 .bswf + 128x4 FMT_DXT5 .bimage.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cook/df_cook.h"
#include "cook/swf/df_swf_ext.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_dir_recursive(const char *dir)
{
    char pattern[MAX_PATH + 32];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[MAX_PATH + 64];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_dir_recursive(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static int write_text_file(const char *path, const char *s)
{
    FILE *f = NULL;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    size_t n = strlen(s);
    int ok = fwrite(s, 1, n, f) == n;
    fclose(f);
    return ok;
}

static uint8_t *read_bytes(const char *path, size_t *out_len)
{
    FILE *f = NULL;
    if (fopen_s(&f, path, "rb") != 0 || !f) return NULL;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz + 1u);
    if (buf && sz > 0) fread(buf, 1, (size_t)sz, f);
    if (buf) buf[sz] = 0;
    fclose(f);
    *out_len = (size_t)sz;
    return buf;
}

static int write_minimal_fws_swf(const char *path)
{
    /* Minimal valid FWS v15 (1280x720 = 25600x14400 twips), 60 FPS, 1 frame:
     * RECT: Nbits=16 -> 5 + 4*16 = 69 bits = 9 bytes:
     *   10000 0_00 | 00000000 | 0_0110010 | 00000000 | 0_0000000 | 00000000 | 0_0011100 | 00100000 | 0_0000000
     * Plus u16le fps=0x3C00, u16le frames=1, ShowFrame (0x0040), End (0x0000). */
    uint8_t swf[8 + 9 + 4 + 4];
    memset(swf, 0, sizeof(swf));
    swf[0] = 'F'; swf[1] = 'W'; swf[2] = 'S';
    swf[3] = 15u;
    uint32_t flen = (uint32_t)sizeof(swf);
    swf[4] = (uint8_t)(flen & 0xFFu);
    swf[5] = (uint8_t)((flen >> 8) & 0xFFu);
    /* Pack RECT (0, 25600, 0, 14400) with Nbits=16 */
    uint8_t *b = swf + 8;
    int bit_pos = 0;
    auto_pack:
    (void)0;
    {
        uint32_t fields[5] = { 16u, 0u, 25600u, 0u, 14400u };
        int widths[5] = { 5, 16, 16, 16, 16 };
        for (int f = 0; f < 5; f++) {
            for (int k = widths[f] - 1; k >= 0; k--) {
                if ((fields[f] >> k) & 1u) {
                    b[bit_pos >> 3] |= (uint8_t)(0x80u >> (bit_pos & 7));
                }
                bit_pos++;
            }
        }
    }
    /* frameRate = 0x3C00 LE, frameCount = 1 LE */
    swf[17] = 0x00u; swf[18] = 0x3Cu;
    swf[19] = 0x01u; swf[20] = 0x00u;
    /* Tag 1 ShowFrame (1 << 6 = 0x0040 LE), Tag 0 End (0x0000) */
    swf[21] = 0x40u; swf[22] = 0x00u;
    swf[23] = 0x00u; swf[24] = 0x00u;
    goto done_pack;
    goto auto_pack;
done_pack:
    {
        FILE *fp = NULL;
        if (fopen_s(&fp, path, "wb") != 0 || !fp) return 0;
        int ok = fwrite(swf, 1, sizeof(swf), fp) == sizeof(swf);
        fclose(fp);
        return ok;
    }
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char work_dir[MAX_PATH + 48];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(work_dir, sizeof(work_dir), "%sdf_swf_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_dir_recursive(work_dir);
    CreateDirectoryA(work_dir, NULL);

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* 1. Vector-only .ui.json -> BSW v23 .bswf + mandatory 128x4 RGBA(255,0,0,255) FMT_DXT5 .bimage. */
    char vec_json[MAX_PATH + 64], vec_bswf[MAX_PATH + 64], vec_bim[MAX_PATH + 64];
    snprintf(vec_json, sizeof(vec_json), "%s\\reticle_vec.ui.json", work_dir);
    snprintf(vec_bswf, sizeof(vec_bswf), "%s\\reticle_vec.bswf", work_dir);
    snprintf(vec_bim, sizeof(vec_bim), "%s\\reticle_vec.bimage", work_dir);

    const char *vec_src =
        "{\n"
        "  \"frame_width\": 1920,\n"
        "  \"frame_height\": 1080,\n"
        "  \"frame_rate\": 60,\n"
        "  \"shapes\": [\n"
        "    {\n"
        "      \"id\": 1,\n"
        "      \"polygons\": [\n"
        "        { \"points\": [[950, 540], [960, 530], [970, 540], [960, 550]], \"color\": [64, 255, 192, 220] }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        "  \"main_sprite\": {\n"
        "    \"frame_count\": 1,\n"
        "    \"commands\": [\n"
        "      { \"tag\": 26, \"depth\": 1, \"character_id\": 1, \"name\": \"reticle_diamond\", \"x\": 0, \"y\": 0 }\n"
        "    ]\n"
        "  }\n"
        "}\n";
    CHECK(write_text_file(vec_json, vec_src) == 1, "Wrote vector-only .ui.json");

    df_cook_swf_req_t vec_req = { vec_json, vec_bswf, vec_bim };
    CHECK(df_cook_swf(&vec_req, &diags) == 1, "df_cook_swf vector-only succeeded");

    df_bswf_info_t vinfo;
    CHECK(df_inspect_bswf_file(vec_bswf, &vinfo, &diags) == 1, "Inspected vector-only .bswf");
    CHECK(vinfo.magic == 0x42535717u, "BSW v23 magic == 0x42535717 ('BSW\\x17')");
    CHECK(vinfo.pack_image_width == 128u && vinfo.pack_image_height == 4u,
          "Vector-only BSW v23 header records 128 x 4 companion pack image");
    CHECK(vinfo.count_shapes == 1u && vinfo.count_images == 0u, "1 shape, 0 images in vector-only dictionary");

    df_swf_bimage_info_t vbim;
    uint8_t red_px[4] = {0};
    CHECK(df_inspect_swf_bimage_file(vec_bim, &vbim, red_px, &diags) == 1, "Inspected mandatory 128x4 .bimage");
    CHECK(vbim.width == 128u && vbim.height == 4u && vbim.format == 11u, "Companion .bimage is 128x4 FMT_DXT5 (11)");
    CHECK(red_px[0] >= 248u && red_px[1] <= 8u && red_px[2] <= 8u && red_px[3] == 255u,
          "Mandatory 128x4 vector-only .bimage is filled with RGBA (255, 0, 0, 255)");

    /* 2. Full HUD + Interactive 3D Terminal .ui.json (atlas bitmap with channelScale, Font, EditText,
     *    nested Sprite with tags {12, 26, 28, 70}, DoInitAction _z 3D visor depth + idGuiEntity callback)
     *    -> df_decompile_swf -> re-cook byte-identical .bswf round-trip! */
    char full_json[MAX_PATH + 64], full_bswf[MAX_PATH + 64], full_bim[MAX_PATH + 64];
    char decomp_json[MAX_PATH + 64], recook_bswf[MAX_PATH + 64], recook_bim[MAX_PATH + 64];
    snprintf(full_json, sizeof(full_json), "%s\\visor_terminal.ui.json", work_dir);
    snprintf(full_bswf, sizeof(full_bswf), "%s\\visor_terminal.bswf", work_dir);
    snprintf(full_bim, sizeof(full_bim), "%s\\visor_terminal.bimage", work_dir);
    snprintf(decomp_json, sizeof(decomp_json), "%s\\visor_terminal_decomp.ui.json", work_dir);
    snprintf(recook_bswf, sizeof(recook_bswf), "%s\\visor_terminal_recook.bswf", work_dir);
    snprintf(recook_bim, sizeof(recook_bim), "%s\\visor_terminal_recook.bimage", work_dir);

    const char *full_src =
        "{\n"
        "  \"frame_width\": 1280,\n"
        "  \"frame_height\": 720,\n"
        "  \"frame_rate\": 60,\n"
        "  \"images\": [\n"
        "    { \"id\": 1, \"material\": \".\", \"width\": 16, \"height\": 12, \"solid_rgba\": [100, 200, 50, 255] }\n"
        "  ],\n"
        "  \"fonts\": [\n"
        "    { \"id\": 2, \"name\": \"Eurostileconreg\", \"ascent\": 800, \"descent\": 200, \"leading\": 100 }\n"
        "  ],\n"
        "  \"shapes\": [\n"
        "    {\n"
        "      \"id\": 3,\n"
        "      \"rects\": [ { \"x\": 0, \"y\": 0, \"w\": 300, \"h\": 80, \"color\": [20, 40, 60, 200] } ],\n"
        "      \"bitmap_quads\": [ { \"x\": 8, \"y\": 8, \"w\": 64, \"h\": 48, \"bitmap_id\": 1 } ]\n"
        "    }\n"
        "  ],\n"
        "  \"edit_texts\": [\n"
        "    {\n"
        "      \"id\": 4,\n"
        "      \"bounds\": [80, 16, 290, 64],\n"
        "      \"word_wrap\": true,\n"
        "      \"readonly\": true,\n"
        "      \"font_id\": 2,\n"
        "      \"font_height\": 360,\n"
        "      \"color\": [255, 220, 128, 255],\n"
        "      \"align\": \"center\",\n"
        "      \"variable\": \"hudAmmoText\",\n"
        "      \"initial_text\": \"UAC SECURITY READY\"\n"
        "    }\n"
        "  ],\n"
        "  \"sprites\": [\n"
        "    {\n"
        "      \"id\": 5,\n"
        "      \"frames\": [\n"
        "        {\n"
        "          \"label\": \"idle\",\n"
        "          \"commands\": [\n"
        "            { \"tag\": 26, \"depth\": 1, \"character_id\": 3, \"name\": \"bg_card\", \"x\": 0, \"y\": 0 },\n"
        "            { \"tag\": 70, \"depth\": 2, \"character_id\": 4, \"name\": \"status_lbl\", \"blend_mode\": 1 },\n"
        "            { \"tag\": 12, \"actions\": [ { \"op\": \"stop\" } ] }\n"
        "          ]\n"
        "        },\n"
        "        {\n"
        "          \"label\": \"accept\",\n"
        "          \"commands\": [\n"
        "            { \"tag\": 28, \"depth\": 2 },\n"
        "            { \"tag\": 12, \"actions\": [\n"
        "                { \"op\": \"play_sound\", \"event\": \"play_ui_confirm\" },\n"
        "                { \"op\": \"gui_callback\", \"callback\": \"ShowGui_AcceptCallback\" },\n"
        "                { \"op\": \"stop\" }\n"
        "              ]\n"
        "            }\n"
        "          ]\n"
        "        }\n"
        "      ],\n"
        "      \"do_init_actions\": [\n"
        "        {\n"
        "          \"actions\": [\n"
        "            { \"op\": \"set_z\", \"target\": \"_root\", \"z\": -28.5 },\n"
        "            { \"op\": \"tween\", \"target\": \"bg_card\", \"prop\": \"_alpha\", \"to\": 100.0, \"duration\": 0.2 }\n"
        "          ]\n"
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        "  \"main_sprite\": {\n"
        "    \"frame_count\": 1,\n"
        "    \"commands\": [\n"
        "      { \"tag\": 26, \"depth\": 1, \"character_id\": 5, \"name\": \"visor_panel\", \"x\": 64, \"y\": 48 },\n"
        "      { \"tag\": 12, \"actions\": [ { \"op\": \"set_z\", \"target\": \"visor_panel\", \"z\": -24.0 } ] }\n"
        "    ]\n"
        "  }\n"
        "}\n";
    CHECK(write_text_file(full_json, full_src) == 1, "Wrote full visor/terminal .ui.json");

    df_cook_swf_req_t full_req = { full_json, full_bswf, full_bim };
    CHECK(df_cook_swf(&full_req, &diags) == 1, "df_cook_swf full UI succeeded");

    df_bswf_info_t finfo;
    CHECK(df_inspect_bswf_file(full_bswf, &finfo, &diags) == 1, "Inspected full .bswf");
    CHECK(finfo.pack_image_width == 128u && finfo.pack_image_height == 16u,
          "16x12 bitmap + 1px border (18x14 -> 5x4 blocks -> 20x16) aligned to 128 x 16 atlas");
    CHECK(finfo.count_images == 1u && finfo.count_fonts == 1u && finfo.count_shapes == 1u &&
          finfo.count_edittexts == 1u && finfo.count_sprites == 1u,
          "Dictionary holds Image, Font, Shape, EditText, and nested Sprite");

    /* Verify normalized BC3 texel at atlasOffset = (1, 1): input RGB (100, 200, 50) -> normalized to (255, 255, 255)! */
    uint32_t dec_w = 0, dec_h = 0;
    uint8_t *dec_rgba = NULL;
    CHECK(df_decode_swf_bimage_rgba(full_bim, &dec_w, &dec_h, &dec_rgba, &diags) == 1, "Decoded atlas .bimage BC3");
    CHECK(dec_w == 128u && dec_h == 16u, "Decoded atlas dimensions 128x16");
    const uint8_t *norm_px = dec_rgba + (1u * 128u + 1u) * 4u;
    CHECK(norm_px[0] >= 245u && norm_px[1] >= 245u && norm_px[2] >= 245u && norm_px[3] == 255u,
          "WriteSWFBitmaps normalized per-channel maxima to 255 inside 1px clamped border");
    free(dec_rgba);

    /* Decompile .bswf -> .ui.json and verify lossless byte-identical .bswf re-compilation! */
    CHECK(df_decompile_swf(full_bswf, decomp_json, &diags) == 1, "df_decompile_swf succeeded");

    size_t decomp_txt_len = 0;
    uint8_t *decomp_txt = read_bytes(decomp_json, &decomp_txt_len);
    CHECK(decomp_txt != NULL && strstr((const char *)decomp_txt, "\"_z\"") != NULL,
          "Decompiled .ui.json disassembles DOOM 2016 _z 3D visor depth property");
    CHECK(decomp_txt != NULL && strstr((const char *)decomp_txt, "ShowGui_AcceptCallback") != NULL,
          "Decompiled .ui.json disassembles idGuiEntity ShowGui_AcceptCallback");
    CHECK(decomp_txt != NULL && strstr((const char *)decomp_txt, "UAC SECURITY READY") != NULL,
          "Decompiled .ui.json preserves EditText initial_text");
    free(decomp_txt);

    df_cook_swf_req_t recook_req = { decomp_json, recook_bswf, recook_bim };
    CHECK(df_cook_swf(&recook_req, &diags) == 1, "Re-cooked decompiled .ui.json -> .bswf");

    size_t b1_len = 0, b2_len = 0;
    uint8_t *b1 = read_bytes(full_bswf, &b1_len);
    uint8_t *b2 = read_bytes(recook_bswf, &b2_len);
    CHECK(b1 != NULL && b2 != NULL && b1_len == b2_len && memcmp(b1, b2, b1_len) == 0,
          "BSW v23 .bswf -> df_decompile_swf -> df_cook_swf round-trip is 100% byte-identical");
    free(b1);
    free(b2);

    /* 3. Raw FWS .swf v15 ingestion -> BSW v23 .bswf + 128x4 FMT_DXT5 .bimage. */
    char raw_swf[MAX_PATH + 64], raw_bswf[MAX_PATH + 64], raw_bim[MAX_PATH + 64];
    snprintf(raw_swf, sizeof(raw_swf), "%s\\legacy_v15.swf", work_dir);
    snprintf(raw_bswf, sizeof(raw_bswf), "%s\\legacy_v15.bswf", work_dir);
    snprintf(raw_bim, sizeof(raw_bim), "%s\\legacy_v15.bimage", work_dir);
    CHECK(write_minimal_fws_swf(raw_swf) == 1, "Synthesized FWS v15 .swf");

    df_cook_swf_req_t raw_req = { raw_swf, raw_bswf, raw_bim };
    CHECK(df_cook_swf(&raw_req, &diags) == 1, "df_cook_swf raw FWS v15 .swf ingestion succeeded");
    df_bswf_info_t rinfo;
    CHECK(df_inspect_bswf_file(raw_bswf, &rinfo, &diags) == 1, "Inspected BSW v23 from raw FWS .swf");
    CHECK(fabsf(rinfo.frame_width - 1280.0f) < 0.01f && fabsf(rinfo.frame_height - 720.0f) < 0.01f,
          "Raw FWS twips (25600x14400) scaled by 0.05f to 1280x720 stage pixels");

    df_diag_list_free(&diags);
    remove_dir_recursive(work_dir);
    printf("cook_swf_bsw23_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
