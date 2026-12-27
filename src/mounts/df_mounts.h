/* df_mounts.h -- s&box-style Game Mount registry and host API for Doomforge.
 * Discovers mounts/<id>/mount.json descriptors (with compiled-in descriptors for
 * built-in games), resolves local user game installs and codec availability,
 * enumerates declarative packages/packs, routes native archive/UI imports, and
 * invokes full mount recipe builders gated by native 7-layer audit + co-op sim.
 */
#ifndef DF_MOUNTS_H
#define DF_MOUNTS_H

#include "../core/df_core.h"
#include "../importers/df_importers.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Locate the repository or distribution mounts/ directory (returns 1 if found). */
int df_mount_resolve_dir(char *out_dir, size_t cap);

/* Resolve a mount id or alias (e.g. "eternal" -> "doom_eternal") to its canonical id. */
int df_mount_canonical_id(const char *mounts_dir, const char *id_or_alias,
                          char *out_id, size_t cap);

/* Map a mount id or alias to the native C++ importer game_kind ("stock2016", "eternal", etc.). */
const char *df_mount_native_kind(const char *id_or_alias);

/* Return JSON listing all discovered game mounts, install roots, codec status, and package counts. */
int df_mount_list(df_core_ctx_t *core, const char *mounts_dir,
                  char **out_json, df_diag_list_t *diags);

/* Return JSON enumerating packages (packages/<cat>/<slug>/package.json) and packs (packs/*.json). */
int df_mount_list_packages(const char *mounts_dir, const char *mount_id_or_null,
                           char **out_json, df_diag_list_t *diags);

/* Browse a mount's native archive or UI catalog (accepts canonical mount id or alias). */
int df_mount_catalog(df_core_ctx_t *core, const char *mounts_dir,
                     const char *id_or_alias, const char *source_root,
                     int ui_only, const char *ui_category, const char *filter,
                     char **out_json, df_diag_list_t *diags);

/* Import an asset from a mounted local game install into a Rule-46 mod workspace. */
int df_mount_import(df_core_ctx_t *core, const char *mounts_dir,
                    const char *id_or_alias, const char *source_root,
                    const char *asset_spec, const char *into_mod_dir,
                    const char *as_name, df_import_report_t *out_report,
                    df_diag_list_t *diags);

/* Build a mount package or multi-member pack via `python -m mounts build`, then
 * optionally run native 7-layer df_audit_mod + 2-peer co-op df_sim_mod on the output. */
int df_mount_build_package(df_core_ctx_t *core, const char *mounts_dir,
                           const char *id_or_alias, const char *target,
                           const char *out_mod_dir, int editor_preview,
                           int run_audit, char **out_json, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_MOUNTS_H */
