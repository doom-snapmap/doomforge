/* model_cook.c -- Top-level df_cook_model dispatcher across static .bmodel,
 * material rebinding, skeletal MD6 (.bmd6model + .bmd6skl), R1 .bmd6anim,
 * breakable .dmodel, and particle .pmodel compilers.
 */
#include "model_internal.h"

int df_cook_model(const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->input_path || !req->input_path[0] || !req->output_path || !req->output_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MODEL_INVALID_REQ",
                    (req && req->input_path) ? req->input_path : "", 0,
                    "df_cook_model requires non-empty input_path and output_path.");
        return 0;
    }

    if (req->kind == DF_MODEL_REBIND_MATERIALS) {
        return df_cook_rebind_bmodel(req, diags);
    }
    if (req->kind == DF_MODEL_ANIM_MD6) {
        return df_cook_anim_md6(req, diags);
    }

    df_scene_load_opts_t opts;
    memset(&opts, 0, sizeof(opts));
    opts.scale = (req->scale > 0.0f) ? req->scale : 1.0f;
    opts.z_up = 0;

    df_scene_t scene;
    if (!df_scene_load(req->input_path, &opts, &scene, diags)) {
        return 0;
    }
    if (scene.prim_count == 0u) {
        df_scene_free(&scene);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MODEL_NO_GEOMETRY", req->input_path, 0,
                    "Input scene contains no triangle mesh geometry.");
        return 0;
    }

    int ok = 0;
    switch (req->kind) {
        case DF_MODEL_STATIC_BMODEL:
            ok = df_cook_bmodel_from_scene(&scene, req, diags);
            break;
        case DF_MODEL_SKELETAL_MD6:
            ok = df_cook_skeletal_md6(&scene, req, diags);
            break;
        case DF_MODEL_DISCRETE_DMODEL:
            ok = df_cook_discrete_dmodel(&scene, req, diags);
            break;
        case DF_MODEL_PARTICLE_PMODEL:
            ok = df_cook_particle_pmodel(&scene, req, diags);
            break;
        default:
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MODEL_UNKNOWN_KIND", req->input_path, 0,
                        "Unknown df_model_kind_t requested.");
            ok = 0;
            break;
    }

    df_scene_free(&scene);
    return ok;
}
