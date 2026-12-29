/* df_code_intel.h -- Schema-driven Decl (263 types + Rule-46 + Frontier),
 * Lua 5.4 (860 engine APIs + 17 SDK kits), Valve-220 .map, .fga, and JSON code intelligence.
 * Pure 7-bit ASCII.
 */
#ifndef DF_CODE_INTEL_H
#define DF_CODE_INTEL_H

#include <stddef.h>
#include <stdint.h>
#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_code_intel_ctx_s df_code_intel_ctx_t;

/* Lifecycle & warm asset/symbol trie indexing */
int  df_code_intel_init(df_code_intel_ctx_t **out_ctx, df_core_ctx_t *core_opt, df_diag_list_t *diags);
void df_code_intel_shutdown(df_code_intel_ctx_t *ctx);
int  df_code_intel_set_mod_dir(df_code_intel_ctx_t *ctx, const char *mod_dir, df_diag_list_t *diags);
int  df_code_intel_notify_file_changed(df_code_intel_ctx_t *ctx, const char *rel_path);

/* Export compact bootstrap metadata JSON for ide_code_intel.js (archetype list, Lua namespaces,
 * handle kind hierarchy, keyword sets, and schema version hash). Caller frees with free(). */
char *df_code_intel_bootstrap_json(df_code_intel_ctx_t *ctx);

/* Context-aware autocomplete at (line_1based, col_1based) in unsaved `buffer_text` for `rel_path`.
 * Covers all 263 decl types, 45+ Rule-46/Graphics/Frontier archetypes, live mod+stock asset paths,
 * active .md6 rig joints/tags/submeshes/clips, 860 Lua engine APIs, 27 handle kinds, 17+ SDK kits,
 * .map FGD entities/materials, and .json schemas. Caller frees returned JSON with free(). */
char *df_code_intel_complete_json(df_code_intel_ctx_t *ctx,
                                  const char *rel_path,
                                  const char *buffer_text,
                                  int line_1based,
                                  int col_1based,
                                  const char *active_rig_rel_opt,
                                  int max_items);

/* Parameter signature help (`(` / `,`) and hover documentation (`dwell`) at (line, col). */
char *df_code_intel_signature_json(df_code_intel_ctx_t *ctx,
                                   const char *rel_path,
                                   const char *buffer_text,
                                   int line_1based,
                                   int col_1based);

char *df_code_intel_hover_json(df_code_intel_ctx_t *ctx,
                               const char *rel_path,
                               const char *buffer_text,
                               int line_1based,
                               int col_1based);

/* Ctrl+Click / F12 definition & bidirectional visual-node target resolution.
 * Returns `{ ok, targetKind: "mod_file"|"stock_asset"|"lua_symbol"|"visual_node",
 *            relPath, stockPath, nodeId, vscriptKind, line, col, canOverride }`. */
char *df_code_intel_resolve_def_json(df_code_intel_ctx_t *ctx,
                                     const char *rel_path,
                                     const char *buffer_text,
                                     int line_1based,
                                     int col_1based);

/* Extract joints, authored tags/sockets, submeshes, and anim clip names for an .md6.decl,
 * .bmd6skl, or .bmd6model path (mod-local or stock). Caller frees with free(). */
char *df_code_intel_rig_symbols_json(df_code_intel_ctx_t *ctx,
                                     const char *rig_or_decl_rel_path);

/* Tier A (< 8 ms) unsaved buffer structural, 263-decl schema, enum, and Lua co-op realm linter,
 * emitting df_diag_list_t items with machine-applicable quick-fix JSON metadata. */
int df_code_intel_lint_fast(df_code_intel_ctx_t *ctx,
                            const char *rel_path,
                            const char *buffer_text,
                            df_diag_list_t *out_diags);

/* Apply a quick-fix payload JSON against `buffer_text`, returning newly allocated UTF-8 buffer
 * (caller frees with free()), or NULL on invalid fix. */
char *df_code_intel_apply_fix_json(df_code_intel_ctx_t *ctx,
                                   const char *rel_path,
                                   const char *buffer_text,
                                   const char *fix_json,
                                   df_diag_list_t *diags);

/* Decompile any DOOM 2016 cooked binary buffer (.bmd6skl, .bmd6model, .bmd6anim,
 * .bmodel, .dmodel, .pmodel, .bimage, .mega2, .bcm, .baas_*, .sbsp, .ambientsh,
 * .bswf, .bnk, .wem, .wav, .dat idf+ font) into structured human-readable DOOM 2016
 * inspection text + formatted hex+ASCII dump. Caller frees *out_decompiled and *out_hex with free(). */
int df_code_intel_decompile_binary(const char *rel_or_stock_path,
                                   const uint8_t *bytes,
                                   size_t len,
                                   char *out_format,
                                   size_t format_cap,
                                   char **out_decompiled,
                                   char **out_hex);

/* Fast (< 5 ms) document outline symbols across .decl (and 19 native DOOM 2016 decl extensions),
 * .lua, .json/.md6rig, .map, .fga, .vmtr, and .lang. Caller frees returned JSON with free(). */
char *df_code_intel_document_symbols_json(df_code_intel_ctx_t *ctx,
                                          const char *rel_path,
                                          const char *buffer_text);

/* Project-wide search and optional transactional undo-backed replace across editable mod files.
 * Caller frees returned JSON with free(). */
char *df_code_intel_search_mod_json(df_code_intel_ctx_t *ctx,
                                    const char *query,
                                    const char *replace_opt,
                                    int case_sensitive,
                                    int whole_word,
                                    int use_regex,
                                    const char *file_glob_opt,
                                    int apply_replace);

/* Find all definitions and references of the decl/asset ID, socket tag, clip alias, Toybox tile ID,
 * #str_ localization key, or Lua function/module symbol at (line_1based, col_1based).
 * Caller frees returned JSON with free(). */
char *df_code_intel_find_references_json(df_code_intel_ctx_t *ctx,
                                         const char *rel_path,
                                         const char *buffer_text,
                                         int line_1based,
                                         int col_1based);

/* Safely rename a Lua local/module function, .md6 socket tag / clip alias, or mod decl/entity slug
 * across buffer_text and all referencing .decl, .lua, and editor/toybox.json files in the mod.
 * Caller frees returned JSON with free(). */
char *df_code_intel_rename_symbol_json(df_code_intel_ctx_t *ctx,
                                       const char *rel_path,
                                       const char *buffer_text,
                                       int line_1based,
                                       int col_1based,
                                       const char *new_name,
                                       int preview_only);

/* Comment-preserving deterministic formatter for .decl (4-space indentation, clean key = val;
 * spacing, naturalized contiguous item[K] ordering), .lua (4-space block indentation), and
 * .json/.md6rig (2-space pretty JSON). Caller frees returned JSON with free(). */
char *df_code_intel_format_document_json(df_code_intel_ctx_t *ctx,
                                         const char *rel_path,
                                         const char *buffer_text);

#ifdef __cplusplus
}
#endif

#endif /* DF_CODE_INTEL_H */
