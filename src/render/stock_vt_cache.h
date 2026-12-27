/* stock_vt_cache.h -- cached offline DOOM 2016 .vmtr + _vmtr_sq1..16.mega2
 * albedo/emissive decoder shared by the interactive 3D viewport and headless
 * render-sheet / icon bakers. Pure 7-bit ASCII.
 */
#ifndef DOOMFORGE_STOCK_VT_CACHE_H
#define DOOMFORGE_STOCK_VT_CACHE_H

#include <stdint.h>
#include <vector>
#include <string>

namespace df_stock_vt {

/* Decode a stock virtual-textured material's [x, y, w, h] rectangle from
 * <doom_root>/virtualtextures/*.vmtr + _vmtr_sq1..16.mega2 into RGBA8 buffers
 * downscaled to at most max_dim pixels on the longest edge.
 * Returns true if the material key matched a .vmtr entry and at least one page
 * decoded cleanly into out_albedo_rgba. out_emissive_rgba is filled only when
 * request_emissive is true and plane2 contains non-zero emissive mask data. */
bool decode_material_rgba8(const std::string &doom_root,
                           const std::string &material_or_tex_key,
                           uint32_t max_dim,
                           bool request_emissive,
                           uint32_t &out_w,
                           uint32_t &out_h,
                           std::vector<uint8_t> &out_albedo_rgba,
                           std::vector<uint8_t> &out_emissive_rgba);

/* Returns true if a material decl path or body describes a 2D GUI / Toybox icon
 * surface that must never be bound to 3D geometry. */
bool is_gui_2d_material(const std::string &decl_path, const std::string &decl_text);

/* Normalize a DOOM 2016 decl/model/image reference into a lowercase slash-key. */
std::string norm_stock_key(const std::string &raw);

} /* namespace df_stock_vt */

#endif /* DOOMFORGE_STOCK_VT_CACHE_H */
