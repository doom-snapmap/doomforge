/* df_swf_ext.h -- Extended DOOM 2016 BSW v23 (0x42535717) .bswf + FMT_DXT5 .bimage
 * compiler, decompiler, ActionScript 2 assembler, and binary inspector contracts.
 */
#ifndef DF_SWF_EXT_H
#define DF_SWF_EXT_H

#include "../df_cook.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DF_BSW_MAGIC_V23          0x42535717u /* "BSW\x17" */
#define DF_BIM_MAGIC_V7           0x074D4942u /* "\x07MIB" (LE 'BIM\x07') */
#define DF_BIM_FMT_DXT5           11u         /* FMT_BC3 / FMT_DXT5 */

#define DF_SWF_DICT_NULL          0u
#define DF_SWF_DICT_IMAGE         1u
#define DF_SWF_DICT_SHAPE         2u
#define DF_SWF_DICT_MORPH         3u
#define DF_SWF_DICT_SPRITE        4u
#define DF_SWF_DICT_FONT          5u
#define DF_SWF_DICT_TEXT          6u
#define DF_SWF_DICT_EDITTEXT      7u

#define DF_SWF_TAG_DOACTION       12u
#define DF_SWF_TAG_PLACEOBJECT2   26u
#define DF_SWF_TAG_REMOVEOBJECT2  28u
#define DF_SWF_TAG_PLACEOBJECT3   70u

typedef struct df_bswf_info_s {
    uint32_t magic;
    uint32_t timestamp;
    float frame_width;
    float frame_height;
    uint16_t frame_rate_raw;
    uint32_t pack_image_width;
    uint32_t pack_image_height;
    uint16_t main_frame_count;
    uint32_t main_label_count;
    uint32_t main_command_count;
    uint32_t main_init_action_count;
    uint32_t dict_count;
    uint32_t count_images;
    uint32_t count_shapes;
    uint32_t count_morphs;
    uint32_t count_sprites;
    uint32_t count_fonts;
    uint32_t count_texts;
    uint32_t count_edittexts;
} df_bswf_info_t;

typedef struct df_swf_bimage_info_s {
    uint32_t magic;
    uint32_t texture_type;
    uint32_t width;
    uint32_t height;
    uint32_t mip_count;
    uint8_t format;
    uint8_t filter;
    uint32_t mip0_data_size;
} df_swf_bimage_info_t;

/* Validate and summarize a DOOM 2016 BSW v23 (.bswf) stream or file. */
int df_inspect_bswf_bytes(const uint8_t *bytes, size_t len, df_bswf_info_t *out_info, df_diag_list_t *diags);
int df_inspect_bswf_file(const char *bswf_path, df_bswf_info_t *out_info, df_diag_list_t *diags);

/* Validate and summarize a companion FMT_DXT5 (.bimage) atlas file; if out_texel0_rgba4 is non-NULL,
 * decodes block (0,0) and writes the top-left RGBA8 texel into out_texel0_rgba4[4]. */
int df_inspect_swf_bimage_file(const char *bimage_path, df_swf_bimage_info_t *out_info,
                               uint8_t *out_texel0_rgba4, df_diag_list_t *diags);

/* Decode an entire FMT_DXT5 (.bimage) mip 0 into width * height * 4 RGBA8 bytes (caller frees with free()). */
int df_decode_swf_bimage_rgba(const char *bimage_path, uint32_t *out_w, uint32_t *out_h,
                              uint8_t **out_rgba, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_SWF_EXT_H */
