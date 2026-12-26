/* model_md6_mesh.c -- Retail DOOM 2016 .bmd6model (MM v0x022b) compiler & reader,
 * 4-bone normalized skin weight packer, blendshape/wound stream support,
 * and companion .md6 text declaration formatter.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "model_internal.h"

#include <stdio.h>

static const uint8_t k_md6mesh_magic[4] = { 0x2B, 0x02, 0x4D, 0x4D };
static const uint8_t k_md6mesh_stamp[4] = { 0x52, 0x44, 0xB4, 0x20 };

/* ---------------- R-004 Frame-Event Clamping & .md6 Decl Helper ---------------- */

int df_md6_last_row_frame(int num_frames)
{
    if (num_frames >= 3) return num_frames - 2;
    if (num_frames > 0) return num_frames - 1;
    return 0;
}

int df_md6_clamp_event_frame(int frame, int num_frames)
{
    if (frame < 0) frame = 0;
    if (num_frames > 0) {
        int lim = df_md6_last_row_frame(num_frames);
        if (frame > lim) frame = lim;
    }
    return frame;
}

int df_md6_format_decl(const char *mesh_ref,
                       const df_md6_decl_alias_t *aliases, size_t alias_count,
                       const df_md6_decl_event_t *events, size_t event_count,
                       char **out_text, df_diag_list_t *diags)
{
    if (out_text) *out_text = NULL;
    if (!mesh_ref || !mesh_ref[0] || !out_text) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6_DECL_INVALID", "", 0, "Invalid mesh_ref for df_md6_format_decl.");
        return 0;
    }

    df_bytebuf_t b;
    df_bb_init(&b);
    char line[1024];

    snprintf(line, sizeof(line),
             "{\n"
             "\tinit {\n"
             "\t\tmesh \"%s\"\n"
             "\t\toffset ( 0 0 0 )\n"
             "\t\tcalcRefBoundsFromJoints 0\n"
             "\t}\n"
             "\tuserProps {\n"
             "\t}\n"
             "\tjointGroups {\n"
             "\t}\n"
             "\tevents {\n",
             mesh_ref);
    df_bb_put(&b, line, strlen(line));

    for (size_t i = 0; i < event_count; ++i) {
        const df_md6_decl_event_t *ev = &events[i];
        if (!ev->anim_alias || !ev->command) continue;
        int nframes = 0;
        for (size_t a = 0; a < alias_count; ++a) {
            if (aliases[a].alias_name && strcmp(aliases[a].alias_name, ev->anim_alias) == 0) {
                nframes = aliases[a].num_frames;
                break;
            }
        }
        int safe_frame = df_md6_clamp_event_frame(ev->frame, nframes);
        if (ev->arg && ev->arg[0]) {
            snprintf(line, sizeof(line),
                     "\t\tevent {\n"
                     "\t\t\tanim \"%s\"\n"
                     "\t\t\tframe %d\n"
                     "\t\t\tcmd \"%s\" \"%s\"\n"
                     "\t\t}\n",
                     ev->anim_alias, safe_frame, ev->command, ev->arg);
        } else {
            snprintf(line, sizeof(line),
                     "\t\tevent {\n"
                     "\t\t\tanim \"%s\"\n"
                     "\t\t\tframe %d\n"
                     "\t\t\tcmd \"%s\"\n"
                     "\t\t}\n",
                     ev->anim_alias, safe_frame, ev->command);
        }
        df_bb_put(&b, line, strlen(line));
    }

    const char *mid = "\t}\n\taliases {\n";
    df_bb_put(&b, mid, strlen(mid));

    for (size_t a = 0; a < alias_count; ++a) {
        if (!aliases[a].alias_name || !aliases[a].anim_path) continue;
        snprintf(line, sizeof(line),
                 "\t\talias {\n"
                 "\t\t\tname \"%s\"\n"
                 "\t\t\tanim \"%s\"\n"
                 "\t\t}\n",
                 aliases[a].alias_name, aliases[a].anim_path);
        df_bb_put(&b, line, strlen(line));
    }

    const char *tail =
        "\t}\n"
        "\tprops {\n"
        "\t}\n"
        "\teyeInfoCollection 0 {\n"
        "\t}\n"
        "\tuserChannelWeightGroupOverride {\n"
        "\t\t\"MD6_WEIGHTGROUP_ALL\"\n"
        "\t}\n"
        "}\n";
    df_bb_put(&b, tail, strlen(tail));
    df_bb_put_u8(&b, 0u);

    if (b.failed) { df_bb_free(&b); return 0; }
    *out_text = (char *)b.data;
    return 1;
}

/* ---------------- .bmd6model Skin Weight Packing ---------------- */

typedef struct skin_packed_s {
    uint16_t joints[4];
    uint8_t  w1_u8;  /* 0..127..254; stored in tangent_w & 0x7F (Wait: w1 <= 0.5 -> round(w1 * 254) <= 127!) */
    uint8_t  w23_u8; /* (round(w2 * 45) << 4) | round(w3 * 60) */
} skin_packed_t;

static void pack_4bone_weights(const uint16_t raw_joints[4], const float raw_weights[4],
                               uint16_t fallback_rigid_joint, skin_packed_t *out)
{
    uint16_t j[4] = { 0, 0, 0, 0 };
    float    w[4] = { 0.0f, 0.0f, 0.0f, 0.0f };
    int count = 0;

    for (int k = 0; k < 4; ++k) {
        if (isfinite(raw_weights[k]) && raw_weights[k] > 1e-6f) {
            /* Merge duplicate joint references on the same vertex. */
            int merged = 0;
            for (int m = 0; m < count; ++m) {
                if (j[m] == raw_joints[k]) {
                    w[m] += raw_weights[k];
                    merged = 1;
                    break;
                }
            }
            if (!merged) {
                j[count] = raw_joints[k];
                w[count] = raw_weights[k];
                count++;
            }
        }
    }

    if (count == 0) {
        j[0] = fallback_rigid_joint;
        w[0] = 1.0f;
        count = 1;
    }

    /* Sort descending by weight so w[0] >= w[1] >= w[2] >= w[3].
     * Because w[0] >= w[1] and sum == 1, w[1] <= 0.5, so round(w[1] * 254) <= 127 (fits 7 bits!),
     * w[2] <= 1/3 -> round(w[2] * 45) <= 15 (fits 4 bits!), w[3] <= 1/4 -> round(w[3] * 60) <= 15 (fits 4 bits!). */
    for (int a = 0; a < count; ++a) {
        for (int b = a + 1; b < count; ++b) {
            if (w[b] > w[a]) {
                float tw = w[a]; w[a] = w[b]; w[b] = tw;
                uint16_t tj = j[a]; j[a] = j[b]; j[b] = tj;
            }
        }
    }

    float sum = 0.0f;
    for (int k = 0; k < count; ++k) sum += w[k];
    if (sum > 1e-8f) {
        for (int k = 0; k < count; ++k) w[k] /= sum;
    } else {
        w[0] = 1.0f;
        count = 1;
    }

    /* Replicate j[0] into unused slots so tangent handedness byte 128 never bleeds into joint 0 (R-004). */
    for (int k = count; k < 4; ++k) {
        j[k] = j[0];
        w[k] = 0.0f;
    }

    int q1 = (int)floorf(w[1] * 254.0f + 0.5f);
    int q2 = (int)floorf(w[2] * 45.0f  + 0.5f);
    int q3 = (int)floorf(w[3] * 60.0f  + 0.5f);
    if (q1 < 0) q1 = 0; if (q1 > 127) q1 = 127;
    if (q2 < 0) q2 = 0; if (q2 > 15)  q2 = 15;
    if (q3 < 0) q3 = 0; if (q3 > 15)  q3 = 15;

    for (int k = 0; k < 4; ++k) out->joints[k] = j[k];
    out->w1_u8  = (uint8_t)q1;
    out->w23_u8 = (uint8_t)((q2 << 4) | q3);
}

/* ---------------- .bmd6model Parser ---------------- */

void df_md6mesh_free(df_md6mesh_parsed_t *mesh)
{
    if (!mesh) return;
    free(mesh->joint_remap);
    for (uint32_t i = 0; i < mesh->mesh_count; ++i) {
        free(mesh->meshes[i].verts_raw);
        free(mesh->meshes[i].indices);
    }
    free(mesh->meshes);
    memset(mesh, 0, sizeof(*mesh));
}

static int read_idstr_slice(const uint8_t *buf, size_t len, size_t *pos, char *out_str, size_t cap)
{
    if (*pos + 4u > len) return 0;
    uint32_t sl = df_rd_le32(buf + *pos);
    *pos += 4u;
    if (sl > 65536u || *pos + sl > len) return 0;
    if (out_str && cap > 0) {
        size_t cp = sl < cap - 1u ? sl : cap - 1u;
        memcpy(out_str, buf + *pos, cp);
        out_str[cp] = '\0';
    }
    *pos += sl;
    return 1;
}

int df_md6mesh_parse(const uint8_t *data, size_t len, df_md6mesh_parsed_t *out_mesh, df_diag_list_t *diags)
{
    if (!out_mesh) return 0;
    memset(out_mesh, 0, sizeof(*out_mesh));
    if (!data || len < 32u || memcmp(data, k_md6mesh_magic, 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6MESH_BAD_MAGIC", "", 0, "Invalid .bmd6model magic (expected 2B 02 4D 4D).");
        return 0;
    }

    size_t pos = 12u; /* magic + ts_model + ts_skel */
    if (!read_idstr_slice(data, len, &pos, out_mesh->skeleton_name, sizeof(out_mesh->skeleton_name))) return 0;
    if (pos + 25u > len) return 0;
    for (int k = 0; k < 6; ++k) out_mesh->bounds_a[k] = df_rd_bef32(data + pos + (size_t)k * 4u);
    pos += 24u;
    pos += 1u; /* remap_flag */
    if (!read_idstr_slice(data, len, &pos, NULL, 0)) return 0; /* aux_name */
    if (pos + 2u > len) return 0;
    uint16_t n_remap = df_rd_be16(data + pos);
    pos += 2u;
    if (pos + n_remap + 24u + 4u > len) return 0;
    out_mesh->joint_remap_len = n_remap;
    out_mesh->joint_remap = (uint8_t *)malloc(n_remap ? n_remap : 1u);
    if (!out_mesh->joint_remap) return 0;
    if (n_remap) memcpy(out_mesh->joint_remap, data + pos, n_remap);
    pos += n_remap;
    for (int k = 0; k < 6; ++k) out_mesh->bounds_b[k] = df_rd_bef32(data + pos + (size_t)k * 4u);
    pos += 24u;

    /* Mid block: count + count * idStr + 36-byte trailer */
    uint32_t mid_shapes = df_rd_be32(data + pos);
    pos += 4u;
    if (mid_shapes > 256u) { df_md6mesh_free(out_mesh); return 0; }
    for (uint32_t i = 0; i < mid_shapes; ++i) {
        if (!read_idstr_slice(data, len, &pos, NULL, 0)) { df_md6mesh_free(out_mesh); return 0; }
    }
    if (pos + 36u + 4u > len) { df_md6mesh_free(out_mesh); return 0; }
    pos += 36u;

    uint32_t n_meshes = df_rd_be32(data + pos);
    pos += 4u;
    if (n_meshes == 0 || n_meshes > 4096u) {
        df_md6mesh_free(out_mesh);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6MESH_COUNT", "", 0, "Invalid .bmd6model surface count.");
        return 0;
    }
    out_mesh->meshes = (df_md6mesh_surface_t *)calloc(n_meshes, sizeof(df_md6mesh_surface_t));
    out_mesh->mesh_count = n_meshes;

    for (uint32_t m = 0; m < n_meshes; ++m) {
        df_md6mesh_surface_t *sf = &out_mesh->meshes[m];
        if (!read_idstr_slice(data, len, &pos, sf->name, sizeof(sf->name)) ||
            !read_idstr_slice(data, len, &pos, sf->material, sizeof(sf->material))) {
            df_md6mesh_free(out_mesh);
            return 0;
        }
        if (pos + 1u + 12u + 24u > len) { df_md6mesh_free(out_mesh); return 0; }
        pos += 1u; /* flag */
        pos += 4u; /* num_texcoord_sets */
        sf->num_verts = df_rd_be32(data + pos);
        sf->num_tris  = df_rd_be32(data + pos + 4u);
        pos += 8u;
        for (int a = 0; a < 3; ++a) sf->bmin[a] = df_rd_bef32(data + pos + (size_t)a * 4u);
        for (int a = 0; a < 3; ++a) sf->bmax[a] = df_rd_bef32(data + pos + 12u + (size_t)a * 4u);
        pos += 24u;

        size_t vb = (size_t)sf->num_verts * 48u;
        size_t ib = (size_t)sf->num_tris * 6u;
        if (sf->num_verts == 0 || sf->num_verts > 65535u || pos + vb + ib + 13u > len) {
            df_md6mesh_free(out_mesh);
            return 0;
        }
        sf->verts_raw = (uint8_t *)malloc(vb);
        sf->indices   = (uint16_t *)malloc(ib ? ib : 2u);
        memcpy(sf->verts_raw, data + pos, vb);
        pos += vb;
        for (uint32_t k = 0; k < sf->num_tris * 3u; ++k) {
            uint16_t idx = df_rd_be16(data + pos + (size_t)k * 2u);
            if (idx >= sf->num_verts) { df_md6mesh_free(out_mesh); return 0; }
            sf->indices[k] = idx;
        }
        pos += ib;

        sf->joint_offset = df_rd_be32(data + pos);
        sf->num_joints   = df_rd_be32(data + pos + 4u);
        pos += 12u; /* joint_offset, num_joints, checksum */

        uint8_t has_morph_normals = data[pos++];
        if (has_morph_normals) {
            if (pos + 1u > len) { df_md6mesh_free(out_mesh); return 0; }
            uint8_t wide = data[pos++];
            size_t msz = (size_t)(wide ? 8u : 4u) * sf->num_verts;
            if (pos + msz > len) { df_md6mesh_free(out_mesh); return 0; }
            pos += msz;
        }
        if (pos + 4u > len) { df_md6mesh_free(out_mesh); return 0; }
        sf->num_blend_shapes = df_rd_be32(data + pos);
        pos += 4u;
        if (sf->num_blend_shapes && !has_morph_normals) {
            size_t bsz = (size_t)sf->num_blend_shapes * sf->num_verts * 8u;
            if (pos + bsz > len) { df_md6mesh_free(out_mesh); return 0; }
            pos += bsz;
        }
    }

    if (pos + 4u > len) { df_md6mesh_free(out_mesh); return 0; }
    uint32_t n_mat = df_rd_be32(data + pos);
    pos += 4u;
    if (n_mat > 4096u) { df_md6mesh_free(out_mesh); return 0; }
    for (uint32_t i = 0; i < n_mat; ++i) {
        if (!read_idstr_slice(data, len, &pos, NULL, 0) || pos + 12u > len) {
            df_md6mesh_free(out_mesh);
            return 0;
        }
        pos += 12u;
    }

    if (pos + 4u != len || memcmp(data + pos, k_md6mesh_magic, 4u) != 0) {
        df_md6mesh_free(out_mesh);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6MESH_FOOTER", "", 0, "Missing .bmd6model closing magic footer.");
        return 0;
    }
    return 1;
}

/* ---------------- .bmd6model + .bmd6skl + .md6.decl Compiler ---------------- */

static uint16_t float_to_half_be_word(float f)
{
    uint32_t x = 0;
    memcpy(&x, &f, 4u);
    uint32_t sign = (x >> 16) & 0x8000u;
    uint32_t e = (x >> 23) & 0xFFu;
    uint32_t m = x & 0x7FFFFFu;
    if (e == 0xFFu) return (uint16_t)(sign | 0x7C00u | (m ? 0x200u : 0u));
    int ex = (int)e - 127 + 15;
    if (ex >= 31) return (uint16_t)(sign | 0x7C00u);
    if (ex <= 0) {
        if (ex < -10) return (uint16_t)sign;
        m |= 0x800000u;
        unsigned shift = (unsigned)(14 - ex);
        return (uint16_t)(sign | (m >> shift));
    }
    return (uint16_t)(sign | ((uint32_t)ex << 10) | (m >> 13));
}

int df_cook_skeletal_md6(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!scene || scene->prim_count == 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6_EMPTY_SCENE", req->input_path, 0, "Scene has no mesh primitives for DF_MODEL_SKELETAL_MD6.");
        return 0;
    }

    float scale = (req->scale > 0.0f) ? req->scale : 1.0f;
    df_built_rig_t rig;
    if (!df_md6_build_rig_from_scene(scene, scale, NULL, &rig, diags)) return 0;

    /* Determine output paths for .bmd6model, .bmd6skl, and companion .md6.decl. */
    char skl_disk_path[1200];
    if (req->skeleton_path && req->skeleton_path[0]) {
        snprintf(skl_disk_path, sizeof(skl_disk_path), "%s", req->skeleton_path);
    } else {
        snprintf(skl_disk_path, sizeof(skl_disk_path), "%s", req->output_path);
        char *dot = strrchr(skl_disk_path, '.');
        if (dot) *dot = '\0';
        strncat(skl_disk_path, ".bmd6skl", sizeof(skl_disk_path) - strlen(skl_disk_path) - 1u);
    }

    char decl_disk_path[1200];
    snprintf(decl_disk_path, sizeof(decl_disk_path), "%s", req->output_path);
    {
        char *dot = strrchr(decl_disk_path, '.');
        if (dot) *dot = '\0';
        strncat(decl_disk_path, ".md6.decl", sizeof(decl_disk_path) - strlen(decl_disk_path) - 1u);
    }

    char skel_logical[256];
    df_model_derive_skel_logical_path(skl_disk_path, skel_logical, sizeof(skel_logical));

    /* Map scene node index -> cooked rig joint index. */
    int *scene_to_rig = (int *)malloc((size_t)(scene->node_count + 1u) * sizeof(int));
    for (uint32_t i = 0; i <= scene->node_count; ++i) scene_to_rig[i] = -1;
    for (uint32_t j = 0; j < rig.joint_count; ++j) {
        if (rig.scene_nodes[j] >= 0 && (uint32_t)rig.scene_nodes[j] < scene->node_count) {
            scene_to_rig[rig.scene_nodes[j]] = (int)j;
        }
    }

    uint32_t padded_joints = (rig.joint_count + 7u) & ~7u;

    /* First pass: compute global bounds across all primitives. */
    float gmin[3] = { 1e30f, 1e30f, 1e30f };
    float gmax[3] = { -1e30f, -1e30f, -1e30f };
    uint32_t valid_prims = 0;
    for (uint32_t p = 0; p < scene->prim_count; ++p) {
        const df_scene_prim_t *pr = &scene->prims[p];
        if (pr->vert_count == 0 || pr->index_count < 3u) continue;
        valid_prims++;
        for (uint32_t v = 0; v < pr->vert_count; ++v) {
            for (int a = 0; a < 3; ++a) {
                if (pr->verts[v].pos[a] < gmin[a]) gmin[a] = pr->verts[v].pos[a];
                if (pr->verts[v].pos[a] > gmax[a]) gmax[a] = pr->verts[v].pos[a];
            }
        }
    }

    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put(&out, k_md6mesh_magic, 4u);
    df_bb_put(&out, k_md6mesh_stamp, 4u);
    df_bb_put(&out, k_md6mesh_stamp, 4u);
    df_bb_put_idstr(&out, skel_logical);
    for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, gmin[a]);
    for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, gmax[a]);
    df_bb_put_u8(&out, 1u); /* remap_flag */
    df_bb_put_idstr(&out, ""); /* aux_name */
    df_bb_put_be16(&out, (uint16_t)padded_joints);
    for (uint32_t j = 0; j < padded_joints; ++j) df_bb_put_u8(&out, (uint8_t)j);
    for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, gmin[a]);
    for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, gmax[a]);

    /* Mid block: 0 named shapes + 36 zero trailer bytes == 40 zero bytes */
    df_bb_put_zeros(&out, 40u);
    df_bb_put_be32(&out, valid_prims);

    typedef struct mat_rec_s { char mat[256]; uint32_t idx; uint32_t nv; } mat_rec_t;
    mat_rec_t *mat_recs = (mat_rec_t *)calloc(valid_prims ? valid_prims : 1u, sizeof(mat_rec_t));
    uint32_t surf_out_idx = 0;

    for (uint32_t p = 0; p < scene->prim_count; ++p) {
        const df_scene_prim_t *pr = &scene->prims[p];
        if (pr->vert_count == 0 || pr->index_count < 3u) continue;
        if (pr->vert_count > 65535u) {
            free(mat_recs); free(scene_to_rig); df_bb_free(&out); df_md6_free_built_rig(&rig);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MD6MESH_VERT_LIMIT", req->input_path, 0,
                        "MD6 surface exceeds 65,535 vertices; split submesh before cooking.");
            return 0;
        }

        uint32_t vc = pr->vert_count;
        uint32_t ic = (pr->index_count / 3u) * 3u;
        float (*pos_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*pos_arr));
        float (*uv0_arr)[2] = (float (*)[2])malloc((size_t)vc * sizeof(*uv0_arr));
        float (*nrm_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*nrm_arr));
        float (*tan_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*tan_arr));
        uint8_t *sgn_arr    = (uint8_t *)malloc((size_t)vc);
        skin_packed_t *skins = (skin_packed_t *)calloc(vc, sizeof(skin_packed_t));

        /* Closest ancestor joint for rigid (unskinned) primitives. */
        uint16_t rigid_joint = 0u;
        int cur_n = pr->node_index;
        while (cur_n >= 0 && cur_n < (int)scene->node_count) {
            if (scene_to_rig[cur_n] >= 0) { rigid_joint = (uint16_t)scene_to_rig[cur_n]; break; }
            cur_n = scene->nodes[cur_n].parent;
        }

        uint16_t min_j = 0xFFFFu, max_j = 0u;
        float lmin[3] = { 1e30f, 1e30f, 1e30f };
        float lmax[3] = { -1e30f, -1e30f, -1e30f };

        for (uint32_t v = 0; v < vc; ++v) {
            memcpy(pos_arr[v], pr->verts[v].pos, 12u);
            memcpy(uv0_arr[v], pr->verts[v].uv0, 8u);
            memcpy(nrm_arr[v], pr->verts[v].norm, 12u);
            for (int a = 0; a < 3; ++a) {
                if (pos_arr[v][a] < lmin[a]) lmin[a] = pos_arr[v][a];
                if (pos_arr[v][a] > lmax[a]) lmax[a] = pos_arr[v][a];
            }

            uint16_t rj[4] = { 0, 0, 0, 0 };
            float    rw[4] = { 0.0f, 0.0f, 0.0f, 0.0f };
            if (pr->verts[v].has_skin) {
                for (int k = 0; k < 4; ++k) {
                    uint16_t sn = pr->verts[v].joints[k];
                    int mapped = (sn < scene->node_count) ? scene_to_rig[sn] : -1;
                    rj[k] = (mapped >= 0) ? (uint16_t)mapped : 0u;
                    rw[k] = pr->verts[v].weights[k];
                }
            }
            pack_4bone_weights(rj, rw, rigid_joint, &skins[v]);
            for (int k = 0; k < 4; ++k) {
                if (skins[v].joints[k] < min_j) min_j = skins[v].joints[k];
                if (skins[v].joints[k] > max_j) max_j = skins[v].joints[k];
            }
        }

        df_compute_tangents(vc,
                            (const float (*)[3])pos_arr,
                            (const float (*)[2])uv0_arr,
                            (const float (*)[3])nrm_arr,
                            pr->indices, ic, tan_arr, sgn_arr);

        uint32_t j_offset = (uint32_t)(min_j & ~15u);
        uint32_t j_span = (uint32_t)max_j - j_offset + 1u;

        char surf_name[128];
        if (pr->name[0]) snprintf(surf_name, sizeof(surf_name), "%s", pr->name);
        else snprintf(surf_name, sizeof(surf_name), "surface_%u", surf_out_idx);

        char mat_resolved[256];
        df_model_resolve_material(pr->material, req->material_path, mat_resolved, sizeof(mat_resolved));

        df_bb_put_idstr(&out, surf_name);
        df_bb_put_idstr(&out, mat_resolved);
        df_bb_put_u8(&out, 1u);   /* flag */
        df_bb_put_be32(&out, 1u); /* num_texcoord_sets */
        df_bb_put_be32(&out, vc);
        df_bb_put_be32(&out, ic / 3u);
        for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, lmin[a]);
        for (int a = 0; a < 3; ++a) df_bb_put_bef32(&out, lmax[a]);

        for (uint32_t v = 0; v < vc; ++v) {
            uint8_t v48[48];
            memset(v48, 0, sizeof(v48));
            df_wr_bef32(v48 + 0x00, pos_arr[v][0]);
            df_wr_bef32(v48 + 0x04, pos_arr[v][1]);
            df_wr_bef32(v48 + 0x08, pos_arr[v][2]);
            df_wr_bef32(v48 + 0x0C, uv0_arr[v][0]);
            df_wr_bef32(v48 + 0x10, uv0_arr[v][1]);
            v48[0x14] = df_pack_unit_u8(nrm_arr[v][0]);
            v48[0x15] = df_pack_unit_u8(nrm_arr[v][1]);
            v48[0x16] = df_pack_unit_u8(nrm_arr[v][2]);
            v48[0x17] = skins[v].w23_u8;
            v48[0x18] = df_pack_unit_u8(tan_arr[v][0]);
            v48[0x19] = df_pack_unit_u8(tan_arr[v][1]);
            v48[0x1A] = df_pack_unit_u8(tan_arr[v][2]);
            v48[0x1B] = (uint8_t)(sgn_arr[v] | (skins[v].w1_u8 & 0x7Fu));
            for (int k = 0; k < 4; ++k) {
                uint32_t rel = (uint32_t)skins[v].joints[k] - j_offset;
                v48[0x1C + k] = (uint8_t)(rel <= 255u ? rel : 0u);
            }
            df_bb_put(&out, v48, 48u);
        }

        for (uint32_t i = 0; i < ic; ++i) {
            df_bb_put_be16(&out, (uint16_t)pr->indices[i]);
        }

        df_bb_put_be32(&out, j_offset);
        df_bb_put_be32(&out, j_span);
        df_bb_put_be32(&out, 0u); /* checksum */
        df_bb_put_u8(&out, 0u);   /* has_morph_normals */
        df_bb_put_be32(&out, pr->blendshape_count);
        if (pr->blendshape_count > 0) {
            /* 8 bytes per vertex per blendshape (4 BE half-floats: dx, dy, dz, 0). */
            for (uint32_t bi = 0; bi < pr->blendshape_count; ++bi) {
                for (uint32_t v = 0; v < vc; ++v) {
                    const float *dp = pr->blendshapes[bi].deltas[v].dpos;
                    df_bb_put_be16(&out, float_to_half_be_word(dp[0]));
                    df_bb_put_be16(&out, float_to_half_be_word(dp[1]));
                    df_bb_put_be16(&out, float_to_half_be_word(dp[2]));
                    df_bb_put_be16(&out, 0u);
                }
            }
        }

        snprintf(mat_recs[surf_out_idx].mat, sizeof(mat_recs[surf_out_idx].mat), "%s", mat_resolved);
        mat_recs[surf_out_idx].idx = surf_out_idx;
        mat_recs[surf_out_idx].nv  = vc;
        surf_out_idx++;

        free(pos_arr); free(uv0_arr); free(nrm_arr); free(tan_arr); free(sgn_arr); free(skins);
    }

    df_bb_put_be32(&out, surf_out_idx);
    for (uint32_t i = 0; i < surf_out_idx; ++i) {
        df_bb_put_idstr(&out, mat_recs[i].mat);
        df_bb_put_be32(&out, mat_recs[i].idx);
        df_bb_put_be32(&out, 0u);
        df_bb_put_be32(&out, mat_recs[i].nv - 1u);
    }
    df_bb_put(&out, k_md6mesh_magic, 4u);

    free(mat_recs);
    free(scene_to_rig);

    if (out.failed) {
        df_bb_free(&out);
        df_md6_free_built_rig(&rig);
        return 0;
    }

    /* Self-verify .bmd6model binary readback */
    df_md6mesh_parsed_t check_mesh;
    if (!df_md6mesh_parse(out.data, out.len, &check_mesh, diags)) {
        df_bb_free(&out);
        df_md6_free_built_rig(&rig);
        return 0;
    }
    df_md6mesh_free(&check_mesh);

    if (!df_model_write_file(req->output_path, out.data, out.len)) {
        df_bb_free(&out);
        df_md6_free_built_rig(&rig);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6MESH_WRITE_FAILED", req->output_path, 0, "Failed to write .bmd6model.");
        return 0;
    }
    df_bb_free(&out);

    if (!df_model_write_file(skl_disk_path, rig.skl_bytes, rig.skl_len)) {
        df_md6_free_built_rig(&rig);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MD6SKL_WRITE_FAILED", skl_disk_path, 0, "Failed to write .bmd6skl.");
        return 0;
    }
    df_md6_free_built_rig(&rig);

    /* Write companion .md6.decl */
    char mesh_ref[512];
    snprintf(mesh_ref, sizeof(mesh_ref), "%s", skel_logical);
    char *ext = strstr(mesh_ref, ".md6skl");
    if (ext) snprintf(ext, sizeof(mesh_ref) - (size_t)(ext - mesh_ref), ".md6mesh");

    char *decl_text = NULL;
    if (df_md6_format_decl(mesh_ref, NULL, 0, NULL, 0, &decl_text, diags) && decl_text) {
        df_model_write_file(decl_disk_path, (const uint8_t *)decl_text, strlen(decl_text));
        free(decl_text);
    }
    return 1;
}
