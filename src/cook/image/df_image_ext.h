/* df_image_ext.h -- Extended native DOOM 2016 BIM v7 (.bimage) and MEGA2/VMTR
 * readers, decoders, serializers, and HDR/LDR image helpers.
 */
#ifndef DF_IMAGE_EXT_H
#define DF_IMAGE_EXT_H

#include "../df_cook.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DF_BIMAGE_MAGIC 0x074D4942u

typedef enum df_bim_format_e {
    DF_BIM_FMT_RGBA16F = 2,
    DF_BIM_FMT_RGBA8   = 3,
    DF_BIM_FMT_ALPHA8  = 5,
    DF_BIM_FMT_L8A8    = 6,
    DF_BIM_FMT_BC1     = 10,
    DF_BIM_FMT_BC3     = 11,
    DF_BIM_FMT_BC6H    = 22,
    DF_BIM_FMT_BC7     = 23,
    DF_BIM_FMT_BC4     = 24,
    DF_BIM_FMT_BC5     = 25
} df_bim_format_t;

typedef enum df_bim_texture_type_e {
    DF_BIM_TT_2D    = 0,
    DF_BIM_TT_3D    = 1,
    DF_BIM_TT_CUBIC = 2
} df_bim_texture_type_t;

typedef struct df_bimage_mip_s {
    uint32_t level;
    uint32_t dest_z;
    uint32_t width;
    uint32_t height;
    uint32_t data_size;
    uint8_t *data;
} df_bimage_mip_t;

typedef struct df_bimage_file_s {
    uint32_t source_file_time;
    uint32_t texture_type;
    uint32_t width;
    uint32_t height;
    uint32_t unk14;
    uint32_t mip_level_count;
    uint32_t unk1c;
    uint8_t  fmt_block[10];
    df_bimage_mip_t *mips;
    size_t   mip_record_count;
} df_bimage_file_t;

int df_bimage_parse(const uint8_t *buf, size_t len, df_bimage_file_t *out_img, df_diag_list_t *diags);
int df_bimage_read_file(const char *path, df_bimage_file_t *out_img, df_diag_list_t *diags);
int df_bimage_serialize(const df_bimage_file_t *img, uint8_t **out_bytes, size_t *out_len, df_diag_list_t *diags);
int df_bimage_decode_mip_rgba8(const df_bimage_file_t *img, size_t mip_record_index,
                               uint8_t **out_rgba8, uint32_t *out_w, uint32_t *out_h,
                               df_diag_list_t *diags);
void df_bimage_free(df_bimage_file_t *img);

/* Unified image file loaders (.png, .tga, .bmp, .jpg, .hdr via stb_image; .exr via tinyexr). */
int df_image_load_rgba8(const char *path, uint8_t **out_rgba, int *out_w, int *out_h, df_diag_list_t *diags);
int df_image_load_hdr_rgba(const char *path, float **out_rgba_f32, int *out_w, int *out_h, df_diag_list_t *diags);

/* Image writers for render-sheet / icon output and hermetic test fixture generation. */
int df_image_write_png(const char *path, int w, int h, const uint8_t *rgba8);
int df_image_write_tga(const char *path, int w, int h, const uint8_t *rgba8);
int df_image_write_hdr(const char *path, int w, int h, const float *rgba_f32);
int df_image_write_exr(const char *path, int w, int h, const float *rgba_f32, df_diag_list_t *diags);

/* Extended .bimage cook options allowing explicit format override (0 = usage default) and normal Y flip. */
typedef struct df_cook_image_ext_req_s {
    df_cook_image_req_t base;
    uint32_t format_override; /* 0 = choose from usage, or df_bim_format_t */
    int flip_normal_green;    /* invert G channel on DF_IMG_NORMAL_RG */
} df_cook_image_ext_req_t;

int df_cook_image_ex(const df_cook_image_ext_req_t *req, df_diag_list_t *diags);

/* MEGA2 v2 virtual-texture inspection and HDP plane decoding helpers. */
#define DF_MEGA2_MAGIC        0xA63FBB21u
#define DF_MEGA2_VERSION      2u
#define DF_MEGA2_HEADER_SIZE  0x170u
#define DF_MEGA2_LEVELS       12u
#define DF_MEGA2_TEXELS       245760u
#define DF_MEGA2_PAGES0       2048u
#define DF_MEGA2_SQ_TEXELS    61440u
#define DF_MEGA2_SQ_PAGES     512u
#define DF_MEGA2_PAGE_PAYLOAD 120u
#define DF_MEGA2_PAGE_BORDER  4u
#define DF_MEGA2_PAGE_FULL    128u
#define DF_MEGA2_CELLS        349527u
#define DF_MEGA2_EMPTY_CELL   0xFFFFFFFFu

typedef struct df_mega2_level_s {
    uint32_t x;
    uint32_t y;
    uint32_t w;
    uint32_t h;
    uint32_t first_cell;
    uint32_t cell_count;
} df_mega2_level_t;

typedef struct df_vt_mega2_info_s {
    uint32_t square;
    uint32_t page_count;
    uint32_t cell_count;
    uint64_t table_offset;
    uint64_t index_offset;
    df_mega2_level_t levels[DF_MEGA2_LEVELS];
} df_vt_mega2_info_t;

int df_mega2_inspect_file(const char *path, df_vt_mega2_info_t *out_info, df_diag_list_t *diags);
int df_mega2_read_cell_page(const char *path, uint32_t level, uint32_t gx, uint32_t gy,
                            uint8_t **out_page, size_t *out_len, df_diag_list_t *diags);
int df_vt_page_decode_planes(const uint8_t *page_bytes, size_t page_len,
                             uint8_t out_plane0_rgba[128 * 128 * 4],
                             uint8_t out_plane1_rgba[128 * 128 * 4],
                             uint8_t out_plane2_rgba[128 * 128 * 4],
                             df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_IMAGE_EXT_H */
