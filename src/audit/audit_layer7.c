/* audit_layer7.c -- Layer 7: Static 12-Counter SnapMap 5-Meter Budget & VK/GL Limits.
 * Projects SnapMap's 12-int snapLimitAdjustments_t counters (using budget_table.h sh_bt_*)
 * into Network %, Objects %, Memory %, Demons %, Decals %, plus 819 GL / 1,024 VK
 * shadow-atlas slices, 4,096 dynamic/static lights, and 16,384 render models.
 */
#include "audit_internal.h"

#include "budget_table.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* SnapMap 13954591 fixed denominator constants at editor + 0x23670:
 * [0] editorModels = 768
 * [1] entities     = 14284  (SH_BT_ENTITIES)
 * [2] renderModels = 10384  (SH_BT_RENDER_MODELS; engine hard pool = 16384)
 * [3] lights       = 2038   (engine hard pool = 4096)
 * [4] network      = 672    (SH_BT_NETWORK)
 * [5] thinks       = 1000
 * [6] worldAreas   = 8192
 * [7] decals       = 8192
 * [8] renderKB     \
 * [9] collisionKB   +-- summed against 500,000 KB generalMemoryKB denominator
 * [10] generalKB   /    (SH_BT_GENERAL_KB; SH_BT_BASE_GENERAL = 50)
 * [11] numAI       = 64
 */
#define DF_SNAP_LIM_ENTITIES       14284.0
#define DF_SNAP_LIM_RENDER_MODELS  10384.0
#define DF_SNAP_LIM_LIGHTS          2038.0
#define DF_SNAP_LIM_NETWORK          672.0
#define DF_SNAP_LIM_WORLD_AREAS     8192.0
#define DF_SNAP_LIM_DECALS          8192.0
#define DF_SNAP_LIM_MEMORY_KB     500000.0
#define DF_SNAP_LIM_AI                64.0

static double max2d(double a, double b) { return a > b ? a : b; }

static int count_substr_ci(const char *hay, const char *needle)
{
    if (!hay || !needle || !needle[0]) return 0;
    int count = 0;
    size_t nl = strlen(needle);
    for (const char *p = hay; *p; p++) {
        if (_strnicmp(p, needle, nl) == 0) {
            count++;
            p += nl - 1;
        }
    }
    return count;
}

static int parse_int_child(sh_dt_node *parent, const char *key, int def_val)
{
    if (!parent) return def_val;
    sh_dt_node *c = sh_dt_child(parent, key);
    if (!c || !c->val) return def_val;
    return (int)strtol(c->val, NULL, 10);
}

static void parse_sedef_limit_adjustments(sh_dt_node *root, int out_lim[SH_BT_FIELDS])
{
    memset(out_lim, 0, sizeof(int) * SH_BT_FIELDS);
    sh_dt_node *edit = sh_dt_child(root, "edit");
    sh_dt_node *la = edit ? sh_dt_child(edit, "limitAdjustments") : NULL;
    if (!la) la = sh_dt_child(root, "limitAdjustments");
    if (!la) return;

    out_lim[0]  = parse_int_child(la, "editorModels", 0);
    out_lim[1]  = parse_int_child(la, "entities", 0);
    out_lim[2]  = parse_int_child(la, "renderModels", 0);
    out_lim[3]  = parse_int_child(la, "lights", 0);
    out_lim[4]  = parse_int_child(la, "network", 0);
    out_lim[5]  = parse_int_child(la, "thinks", 0);
    out_lim[6]  = parse_int_child(la, "worldAreas", 0);
    out_lim[7]  = parse_int_child(la, "decals", 0);
    out_lim[8]  = parse_int_child(la, "renderKB", parse_int_child(la, "renderMemoryKB", 0));
    out_lim[9]  = parse_int_child(la, "collisionKB", parse_int_child(la, "collisionMemoryKB", 0));
    out_lim[10] = parse_int_child(la, "generalKB", parse_int_child(la, "generalMemoryKB", 0));
    out_lim[11] = parse_int_child(la, "numAI", 0);
}

void df_audit_run_layer7(df_audit_ctx_t *ctx)
{
    df_budget_projection_t *bp = &ctx->report->budget;
    memset(bp, 0, sizeof(*bp));

    sh_bt_table bt;
    sh_bt_table_init(&bt);

    int total_block[SH_BT_FIELDS];
    sh_bt_base(total_block); /* starts at generalKB = 50 (SH_BT_BASE_GENERAL) */

    uint32_t total_dynamic_lights = 0;
    uint32_t total_shadow_slices = 0;
    uint32_t extra_render_models = 0;

    /* 1. Sum binary payload footprints into renderKB (.bmodel/.bmd6model/.bimage) and collisionKB (.bcm/.baas_*) */
    uint64_t bmodel_bytes = 0;
    uint64_t bcm_bytes = 0;
    int has_modules = 0;

    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;
        if (df_audit_ends_with_ci(rel, ".bmodel") || df_audit_ends_with_ci(rel, ".bmd6model") ||
            df_audit_ends_with_ci(rel, ".dmodel")) {
            bmodel_bytes += ctx->files[i].size;
            extra_render_models++;
        } else if (df_audit_ends_with_ci(rel, ".bcm") || strstr(rel, ".baas_") != NULL) {
            bcm_bytes += ctx->files[i].size;
        }
    }

    total_block[8] += (int)((bmodel_bytes + 1023ull) / 1024ull);
    total_block[9] += (int)((bcm_bytes + 1023ull) / 1024ull);

    /* 2. Walk declarations: snapEditorEntityDef, entityDef, snapModule, snapModuleInfo */
    for (size_t i = 0; i < ctx->decl_count; i++) {
        const df_audit_decl_t *d = &ctx->decls[i];
        size_t len = 0;
        const char *txt = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
        if (!txt) continue;

        if (_stricmp(d->type, "snapEditorEntityDef") == 0 && d->tree) {
            int lim[SH_BT_FIELDS];
            parse_sedef_limit_adjustments(sh_dt_root(d->tree), lim);
            int any = 0;
            for (int k = 0; k < SH_BT_FIELDS; k++) if (lim[k] != 0) any = 1;
            if (!any) {
                lim[SH_BT_ENTITIES] = 1;
                lim[SH_BT_RENDER_MODELS] = 1;
                lim[SH_BT_NETWORK] = 1;
            }
            sh_bt_table_add_sedef(&bt, d->name, d->inherit, lim, 0, 0);
            sh_bt_add(total_block, lim);
        } else if (_stricmp(d->type, "entityDef") == 0) {
            int is_ai = (strstr(txt, "idAI2") != NULL ||
                         (d->inherit && (strstr(d->inherit, "ai/") != NULL || strstr(d->inherit, "monster") != NULL)) ||
                         strstr(txt, "type enemy") != NULL ||
                         strstr(txt, "aiBehavior") != NULL);
            int is_light = (strstr(txt, "idLight") != NULL || strstr(txt, "type light") != NULL);
            int is_decal = (strstr(txt, "idDecalEntity") != NULL || strstr(txt, "idProjector") != NULL ||
                            strstr(txt, "type decal") != NULL);

            int eblock[SH_BT_FIELDS];
            memset(eblock, 0, sizeof(eblock));
            eblock[SH_BT_ENTITIES] = 1;
            eblock[SH_BT_RENDER_MODELS] = 1;
            eblock[SH_BT_NETWORK] = 1;
            eblock[SH_BT_GENERAL_KB] = 8;
            if (is_ai) {
                eblock[11] = 1; /* numAI */
                eblock[5] = 1;  /* thinks */
                eblock[SH_BT_GENERAL_KB] = 64;
            }
            if (is_light) {
                eblock[3] = 1;
                total_dynamic_lights++;
                int casts_shadow = (strstr(txt, "noShadows = true") == NULL &&
                                    strstr(txt, "noShadows = 1") == NULL &&
                                    strstr(txt, "castsShadows = false") == NULL);
                if (casts_shadow) {
                    int is_spot = (strstr(txt, "SPOT") != NULL || strstr(txt, "spot") != NULL ||
                                   strstr(txt, "lightTarget") != NULL);
                    total_shadow_slices += is_spot ? 1u : 6u;
                }
            }
            if (is_decal) {
                eblock[7] = 1;
            }
            sh_bt_add(total_block, eblock);
        } else if (_stricmp(d->type, "snapModule") == 0) {
            has_modules = 1;
            int portals = count_substr_ci(txt, "snap_portal");
            if (portals == 0) portals = count_substr_ci(txt, "portal");
            int floors = count_substr_ci(txt, "floor");
            if (floors < 1) floors = 1;
            int walls = count_substr_ci(txt, "wall");
            if (walls < 1) walls = 1;

            /* Count embedded template entities, lights (including static DISCARD lights!), shadow slices, decals */
            int light_ents = count_substr_ci(txt, "light/light_") +
                             count_substr_ci(txt, "idLight") +
                             count_substr_ci(txt, "\"light\"");
            int no_shadow_lights = count_substr_ci(txt, "noShadows = true") +
                                   count_substr_ci(txt, "noShadows = 1");
            int spot_lights = count_substr_ci(txt, "light_spot") + count_substr_ci(txt, "SPOT");
            int shadow_lights = light_ents > no_shadow_lights ? (light_ents - no_shadow_lights) : 0;
            int omni_shadow = shadow_lights > spot_lights ? (shadow_lights - spot_lights) : 0;
            int spot_shadow = shadow_lights - omni_shadow;

            total_dynamic_lights += (uint32_t)light_ents;
            total_shadow_slices += (uint32_t)(omni_shadow * 6 + spot_shadow);

            int decal_ents = count_substr_ci(txt, "decal");
            int template_ents = count_substr_ci(txt, "entity {") + count_substr_ci(txt, "entityDef ");

            int own[SH_BT_FIELDS], templ[SH_BT_FIELDS], view[SH_BT_FIELDS];
            sh_bt_module_own(floors, walls, portals, 64, 32, 16, own);
            sh_bt_base(templ);
            templ[SH_BT_ENTITIES] += template_ents;
            templ[SH_BT_RENDER_MODELS] += template_ents;
            templ[3] += light_ents;
            templ[6] += 1; /* worldAreas */
            templ[7] += decal_ents;

            memset(view, 0, sizeof(view));
            sh_bt_table_add_module(&bt, d->name, own, templ, view, 0xffffffffu, NULL);
            sh_bt_add(total_block, own);
            sh_bt_add(total_block, templ);
        } else if (_stricmp(d->type, "snapModuleInfo") == 0 && d->tree) {
            sh_dt_node *edit = sh_dt_child(sh_dt_root(d->tree), "edit");
            if (edit) {
                int r_kb = parse_int_child(edit, "renderMemoryKB", 0);
                int c_kb = parse_int_child(edit, "collisionMemoryKB", 0);
                int g_kb = parse_int_child(edit, "generalMemoryKB", 0);
                total_block[8]  += r_kb;
                total_block[9]  += c_kb;
                total_block[10] += g_kb;
            }
        }
    }

    (void)has_modules;
    if ((uint32_t)total_block[SH_BT_RENDER_MODELS] < extra_render_models) {
        total_block[SH_BT_RENDER_MODELS] = (int)extra_render_models;
    }

    double mem_kb_total = (double)(total_block[8] + total_block[9] + total_block[10]);

    bp->network_pct = ((double)total_block[SH_BT_NETWORK] / DF_SNAP_LIM_NETWORK) * 100.0;
    bp->objects_pct = max2d((double)total_block[SH_BT_ENTITIES] / DF_SNAP_LIM_ENTITIES,
                            mem_kb_total / DF_SNAP_LIM_MEMORY_KB) * 100.0;

    double m_rm = (double)total_block[SH_BT_RENDER_MODELS] / DF_SNAP_LIM_RENDER_MODELS;
    double m_lt = (double)total_block[3] / DF_SNAP_LIM_LIGHTS;
    double m_wa = (double)total_block[6] / DF_SNAP_LIM_WORLD_AREAS;
    double m_dc = (double)total_block[7] / DF_SNAP_LIM_DECALS;
    bp->memory_pct = max2d(max2d(m_rm, m_lt), max2d(m_wa, m_dc)) * 100.0;
    bp->demons_pct = ((double)total_block[11] / DF_SNAP_LIM_AI) * 100.0;
    bp->decals_pct = m_dc * 100.0;

    bp->shadow_atlas_slices_used = total_shadow_slices;
    bp->dynamic_lights_used = total_dynamic_lights > (uint32_t)total_block[3]
                              ? total_dynamic_lights : (uint32_t)total_block[3];
    bp->render_models_used = (uint32_t)total_block[SH_BT_RENDER_MODELS];

    bp->exceeds_vanilla_100 = (bp->network_pct >= 100.0 ||
                               bp->objects_pct >= 100.0 ||
                               bp->memory_pct >= 100.0 ||
                               bp->demons_pct > 100.0 ||
                               bp->decals_pct >= 100.0) ? 1 : 0;
    bp->exceeds_gl_shadow_cap_819  = (bp->shadow_atlas_slices_used > 819u) ? 1 : 0;
    bp->exceeds_vk_shadow_cap_1024 = (bp->shadow_atlas_slices_used > 1024u) ? 1 : 0;

    if (bp->exceeds_vk_shadow_cap_1024) {
        char msg[320];
        snprintf(msg, sizeof(msg),
                 "Projected shadow-atlas slice usage (%u) exceeds both OpenGL (819) and Vulkan (1024) shadow-atlas ceilings.",
                 bp->shadow_atlas_slices_used);
        df_diag_add(ctx->diags, 7, DF_SEV_WARNING, "L7_SHADOW_ATLAS_VK_CAP", "mod.json", 0, msg);
    } else if (bp->exceeds_gl_shadow_cap_819) {
        char msg[320];
        snprintf(msg, sizeof(msg),
                 "Projected shadow-atlas slice usage (%u) exceeds OpenGL's 819-slice ceiling (fits Vulkan 1024 cap).",
                 bp->shadow_atlas_slices_used);
        df_diag_add(ctx->diags, 7, DF_SEV_WARNING, "L7_SHADOW_ATLAS_GL_CAP", "mod.json", 0, msg);
    }

    if (bp->dynamic_lights_used > 4096u) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "Total module/entity lights (%u) exceed DOOM 2016's hard 4,096 AddRenderLightAtIndex pool (triggers Level-6 'Max render lights allocated').",
                 bp->dynamic_lights_used);
        df_diag_add(ctx->diags, 7, DF_SEV_ERROR, "L7_MAX_RENDER_LIGHTS_EXCEEDED", "mod.json", 0, msg);
    }

    if (bp->render_models_used > 16384u) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "Total render models (%u) exceed DOOM 2016's hard 16,384 AddRenderModel pool (triggers Level-6 'Max render models allocated').",
                 bp->render_models_used);
        df_diag_add(ctx->diags, 7, DF_SEV_ERROR, "L7_MAX_RENDER_MODELS_EXCEEDED", "mod.json", 0, msg);
    }

    if (bp->exceeds_vanilla_100) {
        char msg[320];
        snprintf(msg, sizeof(msg),
                 "Static SnapMap 5-meter projection exceeds 100%% vanilla budget if all assets are placed simultaneously (Net %.1f%%, Obj %.1f%%, Mem %.1f%%, Demons %.1f%%, Decals %.1f%%).",
                 bp->network_pct, bp->objects_pct, bp->memory_pct, bp->demons_pct, bp->decals_pct);
        df_diag_add(ctx->diags, 7, DF_SEV_WARNING, "L7_VANILLA_BUDGET_100", "mod.json", 0, msg);
    }

    sh_bt_table_free(&bt);
}
