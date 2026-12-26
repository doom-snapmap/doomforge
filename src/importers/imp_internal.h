/* imp_internal.h -- Internal shared contracts for Doomforge clean-room local
 * cross-game archive importers (stock2016, eternal, darkages, doom3, codwaw).
 */
#ifndef DF_IMP_INTERNAL_H
#define DF_IMP_INTERNAL_H

#include "df_importers.h"
#include "../cook/df_cook.h"
#include "../cook/image/df_image_ext.h"
#include "../cook/model/df_model_ext.h"
#include "../cook/world/df_world_ext.h"

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

/* Growable UTF-8 / ASCII string builder */
struct imp_strbuf_t {
    std::string buf;
    void clear() { buf.clear(); }
    void puts_raw(const char *s);
    void putc_raw(char c) { buf.push_back(c); }
    void put_json_str(const char *s);
    void appendf(const char *fmt, ...);
    char *detach_malloc() const;
};

/* Virtual archive entry metadata across ZIP (.pk4/.iwd), IDCL (.resources), or loose folders */
struct imp_vfs_entry_t {
    std::string vpath;        /* normalized forward-slash relative path */
    std::string archive_name; /* archive filename or "loose" */
    std::string disk_path;    /* non-empty when backed directly by a loose disk file */
    uint64_t data_offset = 0;
    uint64_t comp_size = 0;
    uint64_t uncomp_size = 0;
    uint32_t comp_method = 0; /* 0 = store/raw, 1/2/8 = deflate/zlib */
    uint32_t crc32 = 0;
    size_t archive_index = 0;
};

/* Mounted ZIP (.pk4 / .iwd) + loose directory overlay */
struct imp_zip_vfs_t {
    std::string root_path;
    std::vector<std::string> archive_paths;
    std::vector<imp_vfs_entry_t> entries; /* deduplicated, highest precedence wins */
};

bool imp_zip_vfs_mount(const char *root_or_archive, const char *ext_filter,
                       const char *subdir_hint, imp_zip_vfs_t *out_vfs,
                       df_diag_list_t *diags);
const imp_vfs_entry_t *imp_zip_vfs_find(const imp_zip_vfs_t &vfs, const char *vpath);
bool imp_zip_vfs_read(const imp_zip_vfs_t &vfs, const imp_vfs_entry_t &ent,
                      std::vector<uint8_t> *out_bytes, df_diag_list_t *diags);
bool imp_zip_vfs_read_by_path(const imp_zip_vfs_t &vfs, const char *vpath,
                              std::vector<uint8_t> *out_bytes, df_diag_list_t *diags);

/* Skeletal rig + mesh + animation intermediate representation for .glb + MD6 cooking */
struct imp_rig_joint_t {
    std::string name;
    int parent = -1;
    float local_pos[3] = { 0.0f, 0.0f, 0.0f };
    float local_quat[4] = { 0.0f, 0.0f, 0.0f, 1.0f }; /* x, y, z, w */
    float world_mat[16] = { 0 }; /* row-major 4x4 in DOOM Z-up */
};

struct imp_rig_vert_t {
    float pos[3] = { 0.0f, 0.0f, 0.0f };
    float norm[3] = { 0.0f, 0.0f, 1.0f };
    float uv[2] = { 0.0f, 0.0f };
    uint16_t joints[4] = { 0, 0, 0, 0 };
    float weights[4] = { 1.0f, 0.0f, 0.0f, 0.0f };
};

struct imp_rig_surf_t {
    std::string name;
    std::string material; /* e.g. "mods/<salt>/<mat>" */
    std::vector<imp_rig_vert_t> verts;
    std::vector<uint32_t> indices;
};

struct imp_rig_anim_frame_t {
    std::vector<float> local_pos;  /* joint_count * 3 */
    std::vector<float> local_quat; /* joint_count * 4 (xyzw) */
};

struct imp_rig_anim_t {
    std::string name;
    float fps = 30.0f;
    std::vector<imp_rig_anim_frame_t> frames; /* >= 2 frames */
};

struct imp_rig_socket_t {
    std::string tag_name;
    std::string parent_joint;
};

struct imp_rig_scene_t {
    std::vector<imp_rig_joint_t> joints;
    std::vector<imp_rig_surf_t> surfs;
    std::vector<imp_rig_anim_t> anims;
    std::vector<imp_rig_socket_t> sockets;
};

/* Filesystem, string, and JSON utilities (imp_common.cpp) */
std::string imp_norm_slashes(const std::string &s);
std::string imp_win_slashes(const std::string &s);
std::string imp_to_lower(const std::string &s);
std::string imp_join_path(const std::string &a, const std::string &b);
std::string imp_filename_stem(const std::string &path);
std::string imp_filename_ext_lower(const std::string &path);
std::string imp_parent_dir(const std::string &path);
std::string imp_sanitize_ident(const char *raw, const char *fallback);
bool imp_ci_contains(const std::string &hay, const char *needle);
bool imp_ends_with_ci(const std::string &s, const char *suffix);
bool imp_starts_with_ci(const std::string &s, const char *prefix);

bool imp_file_exists(const std::string &path);
bool imp_dir_exists(const std::string &path);
bool imp_ensure_dir(const std::string &dir_path);
bool imp_ensure_parent_dir(const std::string &file_path);
bool imp_read_file_bytes(const std::string &path, std::vector<uint8_t> *out);
bool imp_read_file_text(const std::string &path, std::string *out);
bool imp_write_raw_bytes(const std::string &path, const void *data, size_t len);
void imp_walk_files_recursive(const std::string &root_dir, std::vector<std::string> *out_rel_paths);

bool imp_json_extract_str(const std::string &json, const char *key, std::string *out_val);
bool imp_json_extract_int(const std::string &json, const char *key, int *out_val);

/* Rule-46 workspace + 3-way CST + undo.journal managed writers */
bool imp_prepare_mod_workspace(const char *mod_dir, const char *target_name,
                               const char *title_hint, const char *template_kind,
                               std::string *out_salt, df_import_report_t *report,
                               df_diag_list_t *diags);

bool imp_write_cst_file(const char *mod_dir, const char *rel_path,
                        const std::string &new_cooked_text,
                        df_import_report_t *report, df_diag_list_t *diags);

bool imp_write_binary_with_undo(const char *mod_dir, const char *rel_path,
                                const void *bytes, size_t len,
                                df_import_report_t *report, df_diag_list_t *diags);

bool imp_stage_source_bytes(const char *mod_dir, const std::string &rel_stage_path,
                            const void *bytes, size_t len,
                            df_import_report_t *report);

/* Texture, Audio, Rig/GLB/MD6, and Ragdoll AF cooking helpers */
bool imp_rgba_is_alpha_cutout(const uint8_t *rgba, int w, int h);

bool imp_cook_rgba_to_bimage(const char *mod_dir, const std::string &stage_png_rel,
                             const std::string &out_bimage_rel,
                             const uint8_t *rgba, int w, int h,
                             df_bimage_usage_t usage, bool *out_is_cutout,
                             df_import_report_t *report, df_diag_list_t *diags);

bool imp_cook_image_file_to_bimage(const char *mod_dir, const std::string &src_img_abs,
                                   const std::string &out_bimage_rel,
                                   df_bimage_usage_t usage, bool *out_is_cutout,
                                   df_import_report_t *report, df_diag_list_t *diags);

struct imp_audio_clip_in_t {
    std::string event_name;
    std::string stage_wav_abs;
};

bool imp_cook_wavs_to_bnk(const char *mod_dir, const char *bank_name,
                          const std::string &out_bnk_rel,
                          const std::vector<imp_audio_clip_in_t> &clips,
                          df_import_report_t *report, df_diag_list_t *diags);

void imp_rig_compute_world_mats(imp_rig_scene_t *rig);

bool imp_write_skinned_glb(const std::string &glb_abs_path, const imp_rig_scene_t &rig, int clip_index);

bool imp_cook_rig_to_md6(const char *mod_dir, const char *game_kind,
                         const char *actor_name, const std::string &salt,
                         const imp_rig_scene_t &rig,
                         df_import_report_t *report, df_diag_list_t *diags);

bool imp_cook_glb_file_to_md6(const char *mod_dir, const char *actor_name,
                              const std::string &salt,
                              const std::string &staged_glb_abs,
                              const char *material_override_opt,
                              const std::vector<imp_rig_socket_t> &sockets,
                              df_import_report_t *report, df_diag_list_t *diags);

bool imp_emit_af_decl_from_cooked_skl(const char *mod_dir, const char *actor_name,
                                      const std::string &salt,
                                      const std::string &skl_rel_path,
                                      const std::string &af_rel_path,
                                      df_import_report_t *report, df_diag_list_t *diags);

bool imp_emit_coop_main_lua(const char *mod_dir, const char *helper_req_name,
                            df_import_report_t *report, df_diag_list_t *diags);

/* Per-game list & import adapters */
int imp_list_stock2016(df_core_ctx_t *core, const char *source_root, const char *filter,
                       char **out_json, df_diag_list_t *diags);
int imp_import_stock2016(df_core_ctx_t *core, const df_import_req_t *req,
                         const char *resolved_root, df_import_report_t *report,
                         df_diag_list_t *diags);

int imp_list_eternal(const char *resolved_root, const char *filter,
                     char **out_json, df_diag_list_t *diags);
int imp_import_eternal(const df_import_req_t *req, const char *resolved_root,
                       df_import_report_t *report, df_diag_list_t *diags);

int imp_list_darkages(const char *resolved_root, const char *filter,
                      char **out_json, df_diag_list_t *diags);
int imp_import_darkages(const df_import_req_t *req, const char *resolved_root,
                        df_import_report_t *report, df_diag_list_t *diags);

int imp_list_doom3(const char *resolved_root, const char *filter,
                   char **out_json, df_diag_list_t *diags);
int imp_import_doom3(const df_import_req_t *req, const char *resolved_root,
                     df_import_report_t *report, df_diag_list_t *diags);

int imp_list_codwaw(const char *resolved_root, const char *filter,
                    char **out_json, df_diag_list_t *diags);
int imp_import_codwaw(const df_import_req_t *req, const char *resolved_root,
                      df_import_report_t *report, df_diag_list_t *diags);

/* UI / HUD catalog & extractor across Eternal, DOOM 3, Dark Ages, and raw SWF (imp_eternal_ui.cpp) */
const char *imp_classify_idcl_ui_category(const std::string &res_type, const std::string &name);
int imp_list_ui_catalog_impl(df_core_ctx_t *core, const char *game_kind, const char *resolved_root,
                             const char *ui_category, const char *filter,
                             char **out_json, df_diag_list_t *diags);
int imp_import_ui_element_impl(df_core_ctx_t *core, const df_import_ui_req_t *req,
                               const char *resolved_root,
                               df_import_ui_report_t *out_rep,
                               df_import_report_t *base_rep_opt,
                               df_diag_list_t *diags);

#endif /* DF_IMP_INTERNAL_H */
