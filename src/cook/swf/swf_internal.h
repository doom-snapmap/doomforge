/* swf_internal.h -- Internal C++20 DOM and binary serialization helpers for
 * DOOM 2016 BSW v23 (0x42535717) .bswf and WriteSWFBitmaps FMT_DXT5 .bimage.
 */
#ifndef DF_SWF_INTERNAL_H
#define DF_SWF_INTERNAL_H

#include "df_swf_ext.h"
#include "mp_json.h"

#include <cstdint>
#include <string>
#include <vector>

namespace df_swf {

struct Vec2 {
    float x = 0.0f;
    float y = 0.0f;
};

struct Rect {
    float x0 = 0.0f;
    float y0 = 0.0f;
    float x1 = 0.0f;
    float y1 = 0.0f;
};

/* Exact idSWFMatrix order in BSW v23: xx, yy (scale), xy, yx (skew), tx, ty (pixels). */
struct Matrix {
    float xx = 1.0f;
    float yy = 1.0f;
    float xy = 0.0f;
    float yx = 0.0f;
    float tx = 0.0f;
    float ty = 0.0f;
};

struct Rgba {
    uint8_t r = 255;
    uint8_t g = 255;
    uint8_t b = 255;
    uint8_t a = 255;
};

struct GradRecord {
    uint8_t start_ratio = 0;
    uint8_t end_ratio = 0;
    Rgba start_color;
    Rgba end_color;
};

struct FillDraw {
    uint8_t style_type = 0; /* 0 = solid, 1 = gradient, 4 = bitmap */
    uint8_t sub_type = 0;
    Rgba start_color;
    Rgba end_color;
    Matrix start_matrix;
    Matrix end_matrix;
    std::vector<GradRecord> gradients;
    float focal_point = 0.0f;
    uint16_t bitmap_id = 0xFFFFu;
    std::vector<Vec2> start_verts;
    std::vector<Vec2> end_verts;
    std::vector<uint16_t> indices;
};

struct LineDraw {
    uint16_t start_width = 20;
    uint16_t end_width = 20;
    Rgba start_color;
    Rgba end_color;
    std::vector<Vec2> start_verts;
    std::vector<Vec2> end_verts;
    std::vector<uint16_t> indices;
};

struct FontGlyph {
    uint16_t code = 0;
    int16_t advance = 0;
    std::vector<Vec2> verts;
    std::vector<uint16_t> indices;
};

struct TextRecord {
    uint16_t font_id = 0;
    Rgba color;
    int16_t x_offset = 0;
    int16_t y_offset = 0;
    uint16_t text_height = 240;
    uint16_t first_glyph = 0;
    uint8_t num_glyphs = 0;
};

struct TextGlyphEntry {
    uint32_t index = 0;
    int32_t advance = 0;
};

struct FrameLabel {
    uint32_t frame_num = 1; /* 1-based */
    std::string label;
};

struct SpriteCommand {
    uint32_t tag = DF_SWF_TAG_PLACEOBJECT2; /* 12, 26, 28, or 70 */
    std::vector<uint8_t> payload;
};

struct Sprite {
    uint16_t frame_count = 1;
    std::vector<uint32_t> frame_offsets; /* size == frame_count + 1 */
    std::vector<FrameLabel> labels;
    std::vector<SpriteCommand> commands;
    std::vector<std::vector<uint8_t>> do_init_actions;
};

struct DictEntry {
    uint32_t kind = DF_SWF_DICT_NULL; /* 0..7 */

    /* kind == 1 (IMAGE) */
    std::string material_name = ".";
    uint32_t img_width = 0;
    uint32_t atlas_offset_x = 0;
    uint32_t img_height = 0;
    uint32_t atlas_offset_y = 0;
    float channel_scale[4] = { 1.0f, 1.0f, 1.0f, 1.0f };
    std::vector<uint8_t> raw_rgba; /* straight-alpha RGBA8 when packing into .bimage */

    /* kind == 2 (SHAPE) or kind == 3 (MORPH) */
    Rect start_bounds;
    Rect end_bounds;
    std::vector<FillDraw> fills;
    std::vector<LineDraw> lines;

    /* kind == 4 (SPRITE) */
    Sprite sprite;

    /* kind == 5 (FONT) */
    std::string font_name;
    int16_t ascent = 0;
    int16_t descent = 0;
    int16_t leading = 0;
    std::vector<FontGlyph> font_glyphs;

    /* kind == 6 (TEXT) */
    Rect text_bounds;
    Matrix text_matrix;
    std::vector<TextRecord> text_records;
    std::vector<TextGlyphEntry> text_glyphs;

    /* kind == 7 (EDITTEXT) */
    Rect edit_bounds;
    uint32_t edit_flags = 0;
    uint16_t edit_font_id = 0;
    uint16_t edit_font_height = 240;
    Rgba edit_color;
    uint16_t edit_max_length = 0xFFFFu;
    uint32_t edit_align = 0;
    uint16_t edit_left_margin = 0;
    uint16_t edit_right_margin = 0;
    uint16_t edit_indent = 0;
    uint16_t edit_leading = 0;
    std::string edit_variable;
    std::string edit_initial_text;
};

struct Movie {
    uint32_t timestamp = 1u;
    float frame_width = 1280.0f;
    float frame_height = 720.0f;
    uint16_t frame_rate = 0x3C00u; /* 60.0 FPS in 8.8 fixed-point */
    uint32_t pack_image_width = 128u;
    uint32_t pack_image_height = 4u;
    Sprite main_sprite;
    std::vector<DictEntry> dict;
};

/* Ear-clipping simple polygon triangulator (in swf_raw_import.cpp). */
void triangulate_polygon(const std::vector<Vec2> &poly,
                         std::vector<Vec2> &out_verts,
                         std::vector<uint16_t> &out_indices);

/* ActionScript 2 bytecode assembler & disassembler (in swf_as2_bimage.cpp). */
bool assemble_as2_json(const mpj *node, std::vector<uint8_t> &out_bytecode,
                       const char *src_path, df_diag_list_t *diags);
mpj *disassemble_as2_to_json(const std::vector<uint8_t> &bytecode);

/* SWF tag 26/70 PlaceObject2/3 & tag 28 RemoveObject2 binary builders/decoders (in swf_as2_bimage.cpp). */
bool encode_command_from_json(const mpj *cmd_obj, SpriteCommand &out_cmd,
                              const char *src_path, df_diag_list_t *diags);
mpj *decode_command_to_json(const SpriteCommand &cmd);

/* Image loader + WriteSWFBitmaps 4x4 block border packer & FMT_DXT5 BIM v7 writer (in swf_as2_bimage.cpp). */
bool load_rgba_image_file(const char *path, uint32_t &out_w, uint32_t &out_h,
                          std::vector<uint8_t> &out_rgba);
bool load_rgba_image_memory(const uint8_t *bytes, size_t len, uint32_t &out_w, uint32_t &out_h,
                            std::vector<uint8_t> &out_rgba);
bool pack_and_write_swf_bimage(Movie &movie, const char *out_bimage_path, df_diag_list_t *diags);

/* Raw FWS/CWS .swf importer (in swf_raw_import.cpp). */
bool parse_raw_swf_bytes(const uint8_t *bytes, size_t len, const char *src_path,
                         Movie &out_movie, df_diag_list_t *diags);

/* BSW v23 binary serializer & reader + .ui.json frontend (in swf_bsw23.cpp). */
bool serialize_bsw23(const Movie &movie, std::vector<uint8_t> &out_bytes, df_diag_list_t *diags);
bool parse_bsw23(const uint8_t *bytes, size_t len, Movie &out_movie,
                 df_bswf_info_t *out_info, df_diag_list_t *diags);

} /* namespace df_swf */

#ifdef __cplusplus
extern "C" {
#endif
int swf_bsw23_cook_impl(const df_cook_swf_req_t *req, df_diag_list_t *diags);
int swf_bsw23_decompile_impl(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags);
#ifdef __cplusplus
}
#endif

#endif /* DF_SWF_INTERNAL_H */
