/* df_deep_tune.h -- Phase 8 Deep Engine Fine-Tuning Studios (Studios 7..9):
 *   7. "material_mixer" -- 4-Layer PBR Mixer & Recolourable 5-Channel Armor Mask Painter + .mega2 HDP Baker
 *   8. "choreographer"  -- 2-Actor 91-Joint Glory-Kill, Chainsaw-Cut & Scene Choreographer + Pose-Baked .bmodel Preview
 *   9. "skin_matrix"    -- Player Skin 1P Weapon-Matrix (FOV 80..130) & 3P 91-Joint (crc=8090) Pose Carousel
 * Pure 7-bit ASCII.
 */
#ifndef DF_DEEP_TUNE_H
#define DF_DEEP_TUNE_H

#include "../core/df_core.h"
#include "../core/ipc/df_coedit_bus.h"

#ifdef __cplusplus
extern "C" {
#endif

int df_deep_tune_dispatch_json(df_core_ctx_t *core_opt,
                               df_coedit_bus_t *bus_opt,
                               const char *mod_dir,
                               const char *domain,
                               const char *action,
                               const char *params_json,
                               char **out_result_json,
                               df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_DEEP_TUNE_H */
