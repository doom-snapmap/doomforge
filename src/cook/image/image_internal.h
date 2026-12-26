/* image_internal.h -- Internal block encoder and filesystem helpers for src/cook/image/. */
#ifndef DF_IMAGE_INTERNAL_H
#define DF_IMAGE_INTERNAL_H

#include "df_image_ext.h"

#ifdef __cplusplus
extern "C" {
#endif

int df_img_encode_bc1_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len);
int df_img_encode_bc3_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len);
int df_img_encode_bc4_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint32_t chan, uint8_t **out_buf, size_t *out_len);
int df_img_encode_bc5_mip(const uint8_t *rgba, uint32_t w, uint32_t h, uint32_t chan0, uint32_t chan1, uint8_t **out_buf, size_t *out_len);
int df_img_encode_bc7_mip(const uint8_t *rgba, uint32_t w, uint32_t h, int perceptual_srgb, uint8_t **out_buf, size_t *out_len);
int df_img_encode_bc6h_mip(const float *rgba_f32, uint32_t w, uint32_t h, uint8_t **out_buf, size_t *out_len);

int df_img_ensure_parent_dir(const char *file_path);
int df_img_read_whole_file(const char *path, uint8_t **out_buf, size_t *out_len);
int df_img_write_whole_file(const char *path, const uint8_t *buf, size_t len);

#ifdef __cplusplus
}
#endif

#endif /* DF_IMAGE_INTERNAL_H */
