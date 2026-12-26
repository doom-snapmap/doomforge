/* model_dmodel_pmodel.c -- Retail DOOM 2016 discrete breakables (.dmodel,
 * DM v0x0202) and low-poly particle meshes (.pmodel, \x01LMP) compilers & readers.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "model_internal.h"

#include <stdio.h>

#define DF_DMODEL_STAMP         0x5F5E1000u
#define DF_DMODEL_HULL_SIZE     0x600u
#define DF_DMODEL_MAX_VERTS     32u
#define DF_DMODEL_MAX_EDGES     32u
#define DF_DMODEL_MAX_POLYS     16u
#define DF_DMODEL_MAX_POLY_EDG  16u
#define DF_DMODEL_TRM_CUSTOM    10u

#define DF_PMODEL_STAMP         0x11111111u

/* ---------------- TraceModel Convex Polytope & 0x600 Hull Builder ---------------- */

typedef struct hull_poly_s {
    double   n[3];
    double   d;
    uint32_t v[DF_DMODEL_MAX_POLY_EDG];
    uint32_t nv;
} hull_poly_t;

typedef struct hull_polytope_s {
    double      verts[DF_DMODEL_MAX_VERTS][3];
    uint32_t    nv;
    hull_poly_t polys[DF_DMODEL_MAX_POLYS];
    uint32_t    nf;
} hull_polytope_t;

typedef struct trace_model_s {
    uint32_t type;
    float    verts[DF_DMODEL_MAX_VERTS][3];
    uint32_t nv;
    float    edge_normals[DF_DMODEL_MAX_EDGES][3];
    uint16_t edges[DF_DMODEL_MAX_EDGES][2];
    uint32_t ne;
    float    planes[DF_DMODEL_MAX_POLYS][4];
    uint8_t  polys[DF_DMODEL_MAX_POLYS][DF_DMODEL_MAX_POLY_EDG];
    uint32_t poly_len[DF_DMODEL_MAX_POLYS];
    uint32_t nf;
    uint32_t max_poly_edges;
    float    offset[3];
    float    bounds[6];
    float    min_abs_bound;
    uint8_t  is_convex;
} trace_model_t;

static void v3_sub(const double a[3], const double b[3], double out[3])
{
    out[0] = a[0] - b[0]; out[1] = a[1] - b[1]; out[2] = a[2] - b[2];
}

static void v3_cross(const double a[3], const double b[3], double out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

static double v3_dot(const double a[3], const double b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static double v3_len(const double a[3])
{
    return sqrt(v3_dot(a, a));
}

/* Guaranteed-closed 6-face 8-vertex 12-edge enclosing AABB fallback polytope. */
static void build_box_polytope(const double (*pts)[3], uint32_t npts, hull_polytope_t *out)
{
    double mn[3] = { pts[0][0], pts[0][1], pts[0][2] };
    double mx[3] = { pts[0][0], pts[0][1], pts[0][2] };
    for (uint32_t i = 1; i < npts; ++i) {
        for (int k = 0; k < 3; ++k) {
            if (pts[i][k] < mn[k]) mn[k] = pts[i][k];
            if (pts[i][k] > mx[k]) mx[k] = pts[i][k];
        }
    }
    for (int k = 0; k < 3; ++k) {
        if (mx[k] - mn[k] < 0.25) {
            double mid = 0.5 * (mn[k] + mx[k]);
            mn[k] = mid - 0.125;
            mx[k] = mid + 0.125;
        }
    }

    memset(out, 0, sizeof(*out));
    out->nv = 8u;
    out->verts[0][0] = mn[0]; out->verts[0][1] = mn[1]; out->verts[0][2] = mn[2];
    out->verts[1][0] = mx[0]; out->verts[1][1] = mn[1]; out->verts[1][2] = mn[2];
    out->verts[2][0] = mx[0]; out->verts[2][1] = mx[1]; out->verts[2][2] = mn[2];
    out->verts[3][0] = mn[0]; out->verts[3][1] = mx[1]; out->verts[3][2] = mn[2];
    out->verts[4][0] = mn[0]; out->verts[4][1] = mn[1]; out->verts[4][2] = mx[2];
    out->verts[5][0] = mx[0]; out->verts[5][1] = mn[1]; out->verts[5][2] = mx[2];
    out->verts[6][0] = mx[0]; out->verts[6][1] = mx[1]; out->verts[6][2] = mx[2];
    out->verts[7][0] = mn[0]; out->verts[7][1] = mx[1]; out->verts[7][2] = mx[2];

    /* Outward CCW vertex loops (viewed from outside) matching right-hand outward normals */
    static const uint32_t k_quads[6][4] = {
        { 0, 3, 2, 1 }, /* -Z */
        { 4, 5, 6, 7 }, /* +Z */
        { 0, 1, 5, 4 }, /* -Y */
        { 2, 3, 7, 6 }, /* +Y */
        { 0, 4, 7, 3 }, /* -X */
        { 1, 2, 6, 5 }  /* +X */
    };
    static const double k_norms[6][3] = {
        {  0.0,  0.0, -1.0 },
        {  0.0,  0.0,  1.0 },
        {  0.0, -1.0,  0.0 },
        {  0.0,  1.0,  0.0 },
        { -1.0,  0.0,  0.0 },
        {  1.0,  0.0,  0.0 }
    };
    const double ds[6] = { -mn[2], mx[2], -mn[1], mx[1], -mn[0], mx[0] };

    out->nf = 6u;
    for (int f = 0; f < 6; ++f) {
        memcpy(out->polys[f].n, k_norms[f], sizeof(double) * 3);
        out->polys[f].d = ds[f];
        out->polys[f].nv = 4u;
        for (int j = 0; j < 4; ++j) out->polys[f].v[j] = k_quads[f][j];
    }
}

typedef struct ch_tri_s {
    uint32_t a, b, c;
    double   n[3];
    double   d;
    int      alive;
} ch_tri_t;

static ch_tri_t make_outward_tri(const double (*pts)[3], uint32_t a, uint32_t b, uint32_t c, const double centroid[3])
{
    ch_tri_t t;
    memset(&t, 0, sizeof(t));
    double e1[3], e2[3], nn[3], ac[3];
    v3_sub(pts[b], pts[a], e1);
    v3_sub(pts[c], pts[a], e2);
    v3_cross(e1, e2, nn);
    v3_sub(pts[a], centroid, ac);
    if (v3_dot(nn, ac) < 0.0) {
        uint32_t tmp = b; b = c; c = tmp;
        nn[0] = -nn[0]; nn[1] = -nn[1]; nn[2] = -nn[2];
    }
    double l = v3_len(nn);
    if (l > 1e-15) {
        nn[0] /= l; nn[1] /= l; nn[2] /= l;
    }
    t.a = a; t.b = b; t.c = c;
    t.n[0] = nn[0]; t.n[1] = nn[1]; t.n[2] = nn[2];
    t.d = v3_dot(t.n, pts[a]);
    t.alive = 1;
    return t;
}

static int try_exact_convex_hull(const double (*in_pts)[3], uint32_t n_in, double scale, hull_polytope_t *out)
{
    if (n_in < 4u) return 0;
    double eps = 1e-7 * scale;

    /* Deduplicate points */
    double (*pts)[3] = (double (*)[3])malloc((size_t)n_in * sizeof(*pts));
    uint32_t n = 0;
    for (uint32_t i = 0; i < n_in; ++i) {
        int dup = 0;
        for (uint32_t j = 0; j < n; ++j) {
            double dx = in_pts[i][0] - pts[j][0];
            double dy = in_pts[i][1] - pts[j][1];
            double dz = in_pts[i][2] - pts[j][2];
            if (dx * dx + dy * dy + dz * dz <= eps * eps) { dup = 1; break; }
        }
        if (!dup) {
            pts[n][0] = in_pts[i][0]; pts[n][1] = in_pts[i][1]; pts[n][2] = in_pts[i][2];
            n++;
        }
    }
    if (n < 4u) { free(pts); return 0; }

    /* Initial tetrahedron */
    uint32_t i0 = 0;
    for (uint32_t i = 1; i < n; ++i) if (pts[i][0] < pts[i0][0]) i0 = i;

    uint32_t i1 = i0;
    double best_d2 = -1.0;
    for (uint32_t i = 0; i < n; ++i) {
        double d[3]; v3_sub(pts[i], pts[i0], d);
        double d2 = v3_dot(d, d);
        if (d2 > best_d2) { best_d2 = d2; i1 = i; }
    }
    if (i1 == i0 || best_d2 <= eps * eps) { free(pts); return 0; }

    double d01[3]; v3_sub(pts[i1], pts[i0], d01);
    uint32_t i2 = i0;
    double best_c = -1.0;
    for (uint32_t i = 0; i < n; ++i) {
        double d[3], cr[3];
        v3_sub(pts[i], pts[i0], d);
        v3_cross(d, d01, cr);
        double cl = v3_len(cr);
        if (cl > best_c) { best_c = cl; i2 = i; }
    }
    if (best_c <= eps) { free(pts); return 0; }

    double d02[3], nrm[3];
    v3_sub(pts[i2], pts[i0], d02);
    v3_cross(d01, d02, nrm);
    double nrm_l = v3_len(nrm);
    uint32_t i3 = i0;
    double best_v = -1.0;
    for (uint32_t i = 0; i < n; ++i) {
        double d[3]; v3_sub(pts[i], pts[i0], d);
        double av = fabs(v3_dot(d, nrm));
        if (av > best_v) { best_v = av; i3 = i; }
    }
    if (best_v < eps * (nrm_l > 1.0 ? nrm_l : 1.0)) { free(pts); return 0; }

    double centroid[3] = {
        0.25 * (pts[i0][0] + pts[i1][0] + pts[i2][0] + pts[i3][0]),
        0.25 * (pts[i0][1] + pts[i1][1] + pts[i2][1] + pts[i3][1]),
        0.25 * (pts[i0][2] + pts[i1][2] + pts[i2][2] + pts[i3][2])
    };

    uint32_t fcap = 128u, fn = 0u;
    ch_tri_t *faces = (ch_tri_t *)malloc((size_t)fcap * sizeof(*faces));
    faces[fn++] = make_outward_tri(pts, i0, i1, i2, centroid);
    faces[fn++] = make_outward_tri(pts, i0, i1, i3, centroid);
    faces[fn++] = make_outward_tri(pts, i0, i2, i3, centroid);
    faces[fn++] = make_outward_tri(pts, i1, i2, i3, centroid);

    typedef struct dir_edge_s { uint32_t u, v; } dir_edge_t;
    dir_edge_t *horizon = NULL;
    uint32_t hcap = 0;

    for (uint32_t p = 0; p < n; ++p) {
        if (p == i0 || p == i1 || p == i2 || p == i3) continue;
        uint32_t vis_cnt = 0;
        for (uint32_t fi = 0; fi < fn; ++fi) {
            if (faces[fi].alive && (v3_dot(faces[fi].n, pts[p]) - faces[fi].d > eps)) vis_cnt++;
        }
        if (vis_cnt == 0u) continue;

        if (vis_cnt * 3u > hcap) {
            hcap = vis_cnt * 3u + 32u;
            horizon = (dir_edge_t *)realloc(horizon, (size_t)hcap * sizeof(*horizon));
        }
        uint32_t hn = 0;
        for (uint32_t fi = 0; fi < fn; ++fi) {
            if (!faces[fi].alive || !(v3_dot(faces[fi].n, pts[p]) - faces[fi].d > eps)) continue;
            faces[fi].alive = 0;
            uint32_t tri_e[3][2] = {
                { faces[fi].a, faces[fi].b },
                { faces[fi].b, faces[fi].c },
                { faces[fi].c, faces[fi].a }
            };
            for (int e = 0; e < 3; ++e) {
                uint32_t eu = tri_e[e][0], ev = tri_e[e][1];
                int cancelled = 0;
                for (uint32_t hi = 0; hi < hn; ++hi) {
                    if (horizon[hi].u == ev && horizon[hi].v == eu) {
                        horizon[hi] = horizon[--hn];
                        cancelled = 1;
                        break;
                    }
                }
                if (!cancelled) {
                    horizon[hn].u = eu;
                    horizon[hn].v = ev;
                    hn++;
                }
            }
        }

        uint32_t w = 0;
        for (uint32_t fi = 0; fi < fn; ++fi) {
            if (faces[fi].alive) faces[w++] = faces[fi];
        }
        fn = w;

        if (fn + hn > fcap) {
            while (fn + hn > fcap) fcap *= 2u;
            faces = (ch_tri_t *)realloc(faces, (size_t)fcap * sizeof(*faces));
        }
        for (uint32_t hi = 0; hi < hn; ++hi) {
            faces[fn++] = make_outward_tri(pts, horizon[hi].u, horizon[hi].v, p, centroid);
        }
        if (fn > 512u) {
            free(horizon); free(faces); free(pts);
            return 0;
        }
    }
    free(horizon);

    /* Merge coplanar adjacent triangles into convex polygons */
    int *uf = (int *)malloc((size_t)fn * sizeof(int));
    for (uint32_t i = 0; i < fn; ++i) uf[i] = (int)i;
    double d_eps = 1e-4 * scale;

    for (uint32_t i = 0; i < fn; ++i) {
        uint32_t ei[3][2] = { { faces[i].a, faces[i].b }, { faces[i].b, faces[i].c }, { faces[i].c, faces[i].a } };
        for (uint32_t j = i + 1u; j < fn; ++j) {
            uint32_t ej[3][2] = { { faces[j].a, faces[j].b }, { faces[j].b, faces[j].c }, { faces[j].c, faces[j].a } };
            int shared = 0;
            for (int a = 0; a < 3 && !shared; ++a) {
                for (int b = 0; b < 3; ++b) {
                    if (ei[a][0] == ej[b][1] && ei[a][1] == ej[b][0]) { shared = 1; break; }
                }
            }
            if (shared && v3_dot(faces[i].n, faces[j].n) > 1.0 - 1e-5 && fabs(faces[i].d - faces[j].d) < d_eps) {
                int ri = (int)i, rj = (int)j;
                while (uf[ri] != ri) ri = uf[ri];
                while (uf[rj] != rj) rj = uf[rj];
                if (ri != rj) uf[ri] = rj;
            }
        }
    }

    memset(out, 0, sizeof(*out));
    int *done_root = (int *)calloc(fn, sizeof(int));
    int ok = 1;

    for (uint32_t i = 0; i < fn && ok; ++i) {
        int r = (int)i;
        while (uf[r] != r) r = uf[r];
        if (done_root[r]) continue;
        done_root[r] = 1;

        if (out->nf >= DF_DMODEL_MAX_POLYS) { ok = 0; break; }

        dir_edge_t bedges[256];
        uint32_t bn = 0;
        double nn[3] = { 0.0, 0.0, 0.0 };

        for (uint32_t j = 0; j < fn; ++j) {
            int rj = (int)j;
            while (uf[rj] != rj) rj = uf[rj];
            if (rj != r) continue;

            double e1[3], e2[3], cr[3];
            v3_sub(pts[faces[j].b], pts[faces[j].a], e1);
            v3_sub(pts[faces[j].c], pts[faces[j].a], e2);
            v3_cross(e1, e2, cr);
            double area2 = v3_len(cr);
            nn[0] += faces[j].n[0] * area2;
            nn[1] += faces[j].n[1] * area2;
            nn[2] += faces[j].n[2] * area2;

            uint32_t te[3][2] = { { faces[j].a, faces[j].b }, { faces[j].b, faces[j].c }, { faces[j].c, faces[j].a } };
            for (int e = 0; e < 3; ++e) {
                uint32_t eu = te[e][0], ev = te[e][1];
                int canc = 0;
                for (uint32_t bi = 0; bi < bn; ++bi) {
                    if (bedges[bi].u == ev && bedges[bi].v == eu) {
                        bedges[bi] = bedges[--bn];
                        canc = 1;
                        break;
                    }
                }
                if (!canc) {
                    if (bn >= 256u) { ok = 0; break; }
                    bedges[bn].u = eu;
                    bedges[bn].v = ev;
                    bn++;
                }
            }
        }
        if (!ok || bn < 3u || bn > DF_DMODEL_MAX_POLY_EDG) { ok = 0; break; }

        uint32_t loop[DF_DMODEL_MAX_POLY_EDG];
        loop[0] = bedges[0].u;
        uint32_t cur = bedges[0].v;
        uint32_t ln = 1u;
        while (cur != loop[0] && ln < bn) {
            loop[ln++] = cur;
            int found = 0;
            for (uint32_t bi = 0; bi < bn; ++bi) {
                if (bedges[bi].u == cur) { cur = bedges[bi].v; found = 1; break; }
            }
            if (!found) { ok = 0; break; }
        }
        if (!ok || ln != bn || cur != loop[0]) { ok = 0; break; }

        double nl = v3_len(nn);
        if (nl <= 1e-12) { ok = 0; break; }
        nn[0] /= nl; nn[1] /= nl; nn[2] /= nl;
        double max_d = -1e300;
        for (uint32_t k = 0; k < ln; ++k) {
            double dp = v3_dot(nn, pts[loop[k]]);
            if (dp > max_d) max_d = dp;
        }

        hull_poly_t *hp = &out->polys[out->nf++];
        hp->n[0] = nn[0]; hp->n[1] = nn[1]; hp->n[2] = nn[2];
        hp->d = max_d;
        hp->nv = ln;
        for (uint32_t k = 0; k < ln; ++k) hp->v[k] = loop[k];
    }

    free(done_root);
    free(uf);
    free(faces);

    if (!ok || out->nf < 4u) {
        free(pts);
        return 0;
    }

    /* Compact referenced vertices and check vertex & edge budgets */
    int *vmap = (int *)malloc((size_t)n * sizeof(int));
    for (uint32_t i = 0; i < n; ++i) vmap[i] = -1;
    uint32_t total_half_edges = 0;

    for (uint32_t f = 0; f < out->nf; ++f) {
        total_half_edges += out->polys[f].nv;
        for (uint32_t k = 0; k < out->polys[f].nv; ++k) {
            uint32_t old_v = out->polys[f].v[k];
            if (vmap[old_v] < 0) {
                if (out->nv >= DF_DMODEL_MAX_VERTS) {
                    free(vmap); free(pts);
                    return 0;
                }
                vmap[old_v] = (int)out->nv;
                memcpy(out->verts[out->nv], pts[old_v], sizeof(double) * 3);
                out->nv++;
            }
            out->polys[f].v[k] = (uint32_t)vmap[old_v];
        }
    }
    free(vmap);
    free(pts);

    if (out->nv < 4u || (total_half_edges % 2u) != 0u || (total_half_edges / 2u) > DF_DMODEL_MAX_EDGES) {
        return 0;
    }
    return 1;
}

/* Engine float32 edge normal blender (dmodel.py engine_edge_normals). */
static void compute_engine_edge_normals(trace_model_t *tm)
{
    memset(tm->edge_normals, 0, sizeof(tm->edge_normals));
    for (uint32_t fi = 0; fi < tm->nf; ++fi) {
        float nx = tm->planes[fi][0];
        float ny = tm->planes[fi][1];
        float nz = tm->planes[fi][2];
        for (uint32_t j = 0; j < tm->poly_len[fi]; ++j) {
            uint8_t byte = tm->polys[fi][j];
            uint32_t e = (uint32_t)(byte & 0x7Fu);
            float cx = tm->edge_normals[e][0];
            float cy = tm->edge_normals[e][1];
            float cz = tm->edge_normals[e][2];
            if (cx == 0.0f && cy == 0.0f && cz == 0.0f) {
                tm->edge_normals[e][0] = nx;
                tm->edge_normals[e][1] = ny;
                tm->edge_normals[e][2] = nz;
                continue;
            }
            float dot = (ny * cy + nx * cx) + nz * cz;
            if (dot >= -0.7f) {
                float denom = dot + 1.0f;
                float s = (fabsf(denom) > 1e-12f) ? (1.0f / denom) : 1.0f;
                tm->edge_normals[e][0] = (nx + cx) * s;
                tm->edge_normals[e][1] = (ny + cy) * s;
                tm->edge_normals[e][2] = (nz + cz) * s;
            } else {
                uint32_t rev = (uint32_t)(byte >> 7);
                uint16_t a = tm->edges[e][rev];
                uint16_t b = tm->edges[e][1u - rev];
                float dx = tm->verts[b][0] - tm->verts[a][0];
                float dy = tm->verts[b][1] - tm->verts[a][1];
                float dz = tm->verts[b][2] - tm->verts[a][2];
                float rx = (dz * cy - dy * cz) + (-dz * ny - (-dy * nz));
                float ry = (dx * cz - dz * cx) + (-dx * nz - (-dz * nx));
                float rz = (dy * cx - dx * cy) + (-dy * nx - (-dx * ny));
                float l2 = (ry * ry + rx * rx) + rz * rz;
                float s = (l2 > 1e-12f) ? (3.3333333f / (l2 / sqrtf(l2))) : 0.0f;
                tm->edge_normals[e][0] = rx * s;
                tm->edge_normals[e][1] = ry * s;
                tm->edge_normals[e][2] = rz * s;
            }
        }
    }
}

static uint8_t compute_engine_convex(const trace_model_t *tm)
{
    for (uint32_t fi = 0; fi < tm->nf; ++fi) {
        float nx = tm->planes[fi][0], ny = tm->planes[fi][1], nz = tm->planes[fi][2], d = tm->planes[fi][3];
        for (uint32_t vi = 0; vi < tm->nv; ++vi) {
            float v = ((tm->verts[vi][1] * ny + tm->verts[vi][0] * nx) + tm->verts[vi][2] * nz) + d;
            if (v > 0.01f) return 0u;
        }
    }
    return 1u;
}

static int trace_model_from_polytope(const hull_polytope_t *hp, trace_model_t *tm)
{
    memset(tm, 0, sizeof(*tm));
    tm->type = DF_DMODEL_TRM_CUSTOM;
    tm->nv = hp->nv;
    tm->nf = hp->nf;

    for (uint32_t i = 0; i < hp->nv; ++i) {
        tm->verts[i][0] = (float)hp->verts[i][0];
        tm->verts[i][1] = (float)hp->verts[i][1];
        tm->verts[i][2] = (float)hp->verts[i][2];
    }

    uint32_t edge_uses[DF_DMODEL_MAX_EDGES];
    memset(edge_uses, 0, sizeof(edge_uses));

    for (uint32_t fi = 0; fi < hp->nf; ++fi) {
        const hull_poly_t *p = &hp->polys[fi];
        if (p->nv < 3u || p->nv > DF_DMODEL_MAX_POLY_EDG) return 0;
        tm->poly_len[fi] = p->nv;
        if (p->nv > tm->max_poly_edges) tm->max_poly_edges = p->nv;

        for (uint32_t k = 0; k < p->nv; ++k) {
            uint16_t a = (uint16_t)p->v[k];
            uint16_t b = (uint16_t)p->v[(k + 1u) % p->nv];
            int rev_match = -1;
            int fwd_match = -1;
            for (uint32_t ei = 0; ei < tm->ne; ++ei) {
                if (tm->edges[ei][0] == b && tm->edges[ei][1] == a) { rev_match = (int)ei; break; }
                if (tm->edges[ei][0] == a && tm->edges[ei][1] == b) { fwd_match = (int)ei; break; }
            }
            if (fwd_match >= 0) return 0; /* duplicate orientation -> non-manifold */
            if (rev_match >= 0) {
                tm->polys[fi][k] = (uint8_t)((uint32_t)rev_match | 0x80u);
                edge_uses[rev_match]++;
            } else {
                if (tm->ne >= DF_DMODEL_MAX_EDGES) return 0;
                uint32_t ei = tm->ne++;
                tm->edges[ei][0] = a;
                tm->edges[ei][1] = b;
                tm->polys[fi][k] = (uint8_t)ei;
                edge_uses[ei]++;
            }
        }
        tm->planes[fi][0] = (float)p->n[0];
        tm->planes[fi][1] = (float)p->n[1];
        tm->planes[fi][2] = (float)p->n[2];
        tm->planes[fi][3] = (float)(-p->d);
    }

    for (uint32_t ei = 0; ei < tm->ne; ++ei) {
        if (edge_uses[ei] != 2u) return 0;
    }

    for (int k = 0; k < 3; ++k) {
        float mn = tm->verts[0][k], mx = tm->verts[0][k];
        for (uint32_t i = 1; i < tm->nv; ++i) {
            if (tm->verts[i][k] < mn) mn = tm->verts[i][k];
            if (tm->verts[i][k] > mx) mx = tm->verts[i][k];
        }
        tm->bounds[k] = mn;
        tm->bounds[k + 3] = mx;
        tm->offset[k] = (mx + mn) * 0.5f;
    }
    float mab = fabsf(tm->bounds[0]);
    for (int k = 1; k < 6; ++k) {
        if (fabsf(tm->bounds[k]) < mab) mab = fabsf(tm->bounds[k]);
    }
    tm->min_abs_bound = mab;

    compute_engine_edge_normals(tm);
    tm->is_convex = compute_engine_convex(tm);
    return 1;
}

static void polytope_center_of_mass(const hull_polytope_t *hp, float out_com[3])
{
    double c0[3] = { 0.0, 0.0, 0.0 };
    for (uint32_t i = 0; i < hp->nv; ++i) {
        c0[0] += hp->verts[i][0];
        c0[1] += hp->verts[i][1];
        c0[2] += hp->verts[i][2];
    }
    c0[0] /= (double)hp->nv;
    c0[1] /= (double)hp->nv;
    c0[2] /= (double)hp->nv;

    double vol = 0.0, acc[3] = { 0.0, 0.0, 0.0 };
    for (uint32_t f = 0; f < hp->nf; ++f) {
        const hull_poly_t *p = &hp->polys[f];
        for (uint32_t i = 1u; i + 1u < p->nv; ++i) {
            const double *a = hp->verts[p->v[0]];
            const double *b = hp->verts[p->v[i]];
            const double *c = hp->verts[p->v[i + 1u]];
            double da[3], db[3], dc[3], cr[3];
            v3_sub(a, c0, da);
            v3_sub(b, c0, db);
            v3_sub(c, c0, dc);
            v3_cross(db, dc, cr);
            double v = fabs(v3_dot(da, cr)) / 6.0;
            vol += v;
            for (int k = 0; k < 3; ++k) {
                acc[k] += v * (a[k] + b[k] + c[k] + c0[k]) * 0.25;
            }
        }
    }
    if (vol > 1e-12) {
        out_com[0] = (float)(acc[0] / vol);
        out_com[1] = (float)(acc[1] / vol);
        out_com[2] = (float)(acc[2] / vol);
    } else {
        out_com[0] = (float)c0[0];
        out_com[1] = (float)c0[1];
        out_com[2] = (float)c0[2];
    }
}

static void translate_trace_model(trace_model_t *tm, float tx, float ty, float tz)
{
    for (uint32_t i = 0; i < tm->nv; ++i) {
        tm->verts[i][0] += tx;
        tm->verts[i][1] += ty;
        tm->verts[i][2] += tz;
    }
    for (uint32_t i = 0; i < tm->nf; ++i) {
        float shift = (tm->planes[i][0] * tx + tm->planes[i][1] * ty) + tm->planes[i][2] * tz;
        tm->planes[i][3] -= shift;
    }
    tm->offset[0] += tx;
    tm->offset[1] += ty;
    tm->offset[2] += tz;
    tm->bounds[0] += tx; tm->bounds[1] += ty; tm->bounds[2] += tz;
    tm->bounds[3] += tx; tm->bounds[4] += ty; tm->bounds[5] += tz;
}

static void pack_trace_model_bytes(const trace_model_t *tm, uint8_t out_b[DF_DMODEL_HULL_SIZE])
{
    memset(out_b, 0, DF_DMODEL_HULL_SIZE);
    for (uint32_t i = 0; i < tm->nv; ++i) {
        for (uint32_t k = 0; k < 3u; ++k) {
            df_wr_bef32(out_b + 0x80u * k + 4u * i, tm->verts[i][k]);
        }
    }
    for (uint32_t i = 0; i < tm->ne; ++i) {
        for (uint32_t k = 0; k < 3u; ++k) {
            df_wr_bef32(out_b + 0x180u + 0x80u * k + 4u * i, tm->edge_normals[i][k]);
        }
    }
    for (uint32_t i = 0; i < tm->nf; ++i) {
        for (uint32_t k = 0; k < 4u; ++k) {
            df_wr_bef32(out_b + 0x300u + 0x40u * k + 4u * i, tm->planes[i][k]);
        }
        uint32_t plen = tm->poly_len[i];
        for (uint32_t j = 0; j < 16u; ++j) {
            out_b[0x400u + 16u * i + j] = tm->polys[i][j % plen];
        }
        df_wr_be32(out_b + 0x500u + 4u * i, plen);
    }
    for (uint32_t i = 0; i < tm->ne; ++i) {
        df_wr_be16(out_b + 0x540u + 4u * i + 0u, tm->edges[i][0]);
        df_wr_be16(out_b + 0x540u + 4u * i + 2u, tm->edges[i][1]);
    }
    df_wr_be32(out_b + 0x5C0u, tm->type);
    df_wr_be32(out_b + 0x5C4u, tm->nv);
    df_wr_be32(out_b + 0x5C8u, tm->ne);
    df_wr_be32(out_b + 0x5CCu, tm->nf);
    df_wr_be32(out_b + 0x5D0u, tm->max_poly_edges);
    for (int k = 0; k < 3; ++k) df_wr_bef32(out_b + 0x5D4u + (size_t)k * 4u, tm->offset[k]);
    for (int k = 0; k < 6; ++k) df_wr_bef32(out_b + 0x5E0u + (size_t)k * 4u, tm->bounds[k]);
    df_wr_bef32(out_b + 0x5F8u, tm->min_abs_bound);
    out_b[0x5FCu] = tm->is_convex;
}

static float hull_bounds_radius(const float b[6])
{
    float s = 0.0f;
    for (int k = 0; k < 3; ++k) {
        float a0 = fabsf(b[k]), a1 = fabsf(b[k + 3]);
        float m = a0 > a1 ? a0 : a1;
        s += m * m;
    }
    return sqrtf(s);
}

/* ---------------- .dmodel Inspector & Compiler ---------------- */

int df_dmodel_inspect(const uint8_t *data, size_t len, df_dmodel_info_t *out_info, df_diag_list_t *diags)
{
    if (!out_info) return 0;
    memset(out_info, 0, sizeof(*out_info));
    if (!data || len < 40u || df_rd_be32(data) != DF_DMODEL_MAGIC_BE) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_BAD_MAGIC", "", 0,
                    "Invalid .dmodel magic (expected 02 02 4D 44).");
        return 0;
    }

    out_info->stamp  = df_rd_be32(data + 4u);
    out_info->radius = df_rd_bef32(data + 8u);
    for (int i = 0; i < 6; ++i) out_info->bounds[i] = df_rd_bef32(data + 12u + (size_t)i * 4u);

    size_t o = 36u;
    uint32_t nh = df_rd_be32(data + o);
    o += 4u;
    if (nh == 0u || nh > 1024u || (size_t)nh * DF_DMODEL_HULL_SIZE > len - o) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_HULL_COUNT", "", 0, ".dmodel hull count out of bounds.");
        return 0;
    }
    for (uint32_t h = 0; h < nh; ++h) {
        const uint8_t *hb = data + o + (size_t)h * DF_DMODEL_HULL_SIZE;
        uint32_t nv  = df_rd_be32(hb + 0x5C4u);
        uint32_t ne  = df_rd_be32(hb + 0x5C8u);
        uint32_t nf  = df_rd_be32(hb + 0x5CCu);
        uint32_t mpe = df_rd_be32(hb + 0x5D0u);
        if (nv < 4u || nv > DF_DMODEL_MAX_VERTS || ne > DF_DMODEL_MAX_EDGES ||
            nf > DF_DMODEL_MAX_POLYS || mpe > DF_DMODEL_MAX_POLY_EDG) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_HULL_LIMITS", "", 0,
                        ".dmodel TraceModel hull exceeds DOOM 2016 limits.");
            return 0;
        }
        for (uint32_t fi = 0; fi < nf; ++fi) {
            uint32_t plen = df_rd_be32(hb + 0x500u + (size_t)fi * 4u);
            if (plen < 3u || plen > DF_DMODEL_MAX_POLY_EDG) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_POLY_LEN", "", 0,
                            ".dmodel TraceModel polygon edge count invalid.");
                return 0;
            }
            for (uint32_t j = 0; j < 16u; ++j) {
                if (hb[0x400u + 16u * fi + j] != hb[0x400u + 16u * fi + (j % plen)]) {
                    df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_POLY_CYCLIC", "", 0,
                                ".dmodel TraceModel polygon row is not cyclic.");
                    return 0;
                }
            }
        }
    }
    o += (size_t)nh * DF_DMODEL_HULL_SIZE;

    if (o + 4u > len) return 0;
    uint32_t nm = df_rd_be32(data + o);
    o += 4u;
    if (nm != nh) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_MAT_MISMATCH", "", 0,
                    ".dmodel hull_materials count mismatches hull count.");
        return 0;
    }
    for (uint32_t i = 0; i < nm; ++i) {
        if (o + 4u > len) return 0;
        uint32_t sl = df_rd_le32(data + o);
        o += 4u;
        if (sl > 4096u || o + sl > len) return 0;
        o += sl;
    }

    if (o + 4u > len) return 0;
    uint32_t nx = df_rd_be32(data + o);
    o += 4u;
    if (nx != nh || (size_t)nx * 48u > len - o) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_XF_MISMATCH", "", 0,
                    ".dmodel transforms count mismatches hull count.");
        return 0;
    }
    o += (size_t)nx * 48u;

    if (o + 4u > len) return 0;
    uint32_t ns = df_rd_be32(data + o);
    o += 4u;
    uint32_t tot_v = 0, tot_i = 0;
    for (uint32_t s = 0; s < ns; ++s) {
        if (o + 4u > len) return 0;
        uint32_t sl = df_rd_le32(data + o);
        o += 4u;
        if (sl > 4096u || o + sl + 16u > len) return 0;
        o += sl;
        uint32_t nv = df_rd_be32(data + o + 8u);
        uint32_t ni = df_rd_be32(data + o + 12u);
        o += 16u;
        if ((size_t)nv * 48u + (size_t)ni * 2u > len - o) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_SURF_TRUNC", "", 0, ".dmodel surface geometry truncated.");
            return 0;
        }
        const uint8_t *ib = data + o + (size_t)nv * 48u;
        for (uint32_t k = 0; k < ni; ++k) {
            if (df_rd_be16(ib + (size_t)k * 2u) >= nv) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_INDEX_OOB", "", 0, ".dmodel triangle index >= vert_count.");
                return 0;
            }
        }
        o += (size_t)nv * 48u + (size_t)ni * 2u;
        tot_v += nv;
        tot_i += ni;
    }

    if (o + 4u > len) return 0;
    uint32_t nr = df_rd_be32(data + o);
    o += 4u;
    for (uint32_t r = 0; r < nr; ++r) {
        if (o + 4u > len) return 0;
        uint32_t sl = df_rd_le32(data + o);
        o += 4u;
        if (sl > 4096u || o + sl + 16u > len) return 0;
        o += sl + 16u;
    }

    if (o >= len) return 0;
    uint8_t base_flag = data[o++];
    if (base_flag) {
        if (o + 4u > len) return 0;
        uint32_t sl = df_rd_le32(data + o);
        o += 4u;
        if (sl > 4096u || o + sl > len) return 0;
        o += sl;
    }
    if (o != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_TRAILING", "", 0, ".dmodel has unexpected trailing bytes.");
        return 0;
    }

    out_info->piece_count   = nh;
    out_info->surface_count = ns;
    out_info->remap_count   = nr;
    out_info->total_verts   = tot_v;
    out_info->total_indices = tot_i;
    return 1;
}

int df_cook_discrete_dmodel(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!scene || !req || !req->output_path) return 0;
    if (scene->prim_count == 0u || scene->prim_count > 255u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_PIECE_LIMIT", req->input_path ? req->input_path : "", 0,
                    ".dmodel requires between 1 and 255 discrete pieces.");
        return 0;
    }

    uint32_t np = scene->prim_count;
    uint8_t (*hull_blobs)[DF_DMODEL_HULL_SIZE] = (uint8_t (*)[DF_DMODEL_HULL_SIZE])calloc(np, DF_DMODEL_HULL_SIZE);
    float   (*coms)[3]      = (float (*)[3])calloc(np, sizeof(*coms));
    uint8_t **piece_vbytes  = (uint8_t **)calloc(np, sizeof(uint8_t *));
    char    (*piece_mats)[256] = (char (*)[256])calloc(np, sizeof(*piece_mats));

    float model_min[3] = {  1e30f,  1e30f,  1e30f };
    float model_max[3] = { -1e30f, -1e30f, -1e30f };
    float max_radius = 0.0f;

    for (uint32_t p = 0; p < np; ++p) {
        const df_scene_prim_t *pr = &scene->prims[p];
        if (pr->vert_count == 0u || pr->index_count < 3u || pr->vert_count > DF_BMODEL_MAX_SURF_VERTS) {
            for (uint32_t k = 0; k < p; ++k) free(piece_vbytes[k]);
            free(hull_blobs); free(coms); free(piece_vbytes); free(piece_mats);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_DMODEL_PIECE_VERTS", req->input_path ? req->input_path : "", 0,
                        "Breakable piece has invalid or > 65,535 vertex count.");
            return 0;
        }
        df_model_resolve_material(pr->material, req->material_path, piece_mats[p], sizeof(piece_mats[p]));

        double (*pts)[3] = (double (*)[3])malloc((size_t)pr->vert_count * sizeof(*pts));
        double pmin[3] = { 1e30, 1e30, 1e30 }, pmax[3] = { -1e30, -1e30, -1e30 };
        for (uint32_t v = 0; v < pr->vert_count; ++v) {
            for (int k = 0; k < 3; ++k) {
                double c = (double)pr->verts[v].pos[k];
                pts[v][k] = c;
                if (c < pmin[k]) pmin[k] = c;
                if (c > pmax[k]) pmax[k] = c;
                if ((float)c < model_min[k]) model_min[k] = (float)c;
                if ((float)c > model_max[k]) model_max[k] = (float)c;
            }
        }
        double span = pmax[0] - pmin[0];
        if (pmax[1] - pmin[1] > span) span = pmax[1] - pmin[1];
        if (pmax[2] - pmin[2] > span) span = pmax[2] - pmin[2];
        if (span < 1.0) span = 1.0;

        hull_polytope_t poly;
        trace_model_t tm;
        if (!try_exact_convex_hull(pts, pr->vert_count, span, &poly) ||
            !trace_model_from_polytope(&poly, &tm)) {
            build_box_polytope(pts, pr->vert_count, &poly);
            trace_model_from_polytope(&poly, &tm);
        }
        free(pts);

        polytope_center_of_mass(&poly, coms[p]);
        translate_trace_model(&tm, -coms[p][0], -coms[p][1], -coms[p][2]);

        for (uint32_t hv = 0; hv < tm.nv; ++hv) {
            for (int k = 0; k < 3; ++k) {
                float wc = tm.verts[hv][k] + coms[p][k];
                if (wc < model_min[k]) model_min[k] = wc;
                if (wc > model_max[k]) model_max[k] = wc;
            }
        }
        float rad = hull_bounds_radius(tm.bounds);
        if (rad > max_radius) max_radius = rad;
        pack_trace_model_bytes(&tm, hull_blobs[p]);

        /* Pack COM-relative 48-byte idDrawVerts */
        float (*pos_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*pos_arr));
        float (*uv_arr)[2]  = (float (*)[2])malloc((size_t)pr->vert_count * sizeof(*uv_arr));
        float (*nrm_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*nrm_arr));
        float (*tan_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*tan_arr));
        uint8_t *tsign      = (uint8_t *)malloc(pr->vert_count);

        for (uint32_t v = 0; v < pr->vert_count; ++v) {
            pos_arr[v][0] = pr->verts[v].pos[0] - coms[p][0];
            pos_arr[v][1] = pr->verts[v].pos[1] - coms[p][1];
            pos_arr[v][2] = pr->verts[v].pos[2] - coms[p][2];
            uv_arr[v][0]  = pr->verts[v].uv0[0];
            uv_arr[v][1]  = pr->verts[v].uv0[1];
            nrm_arr[v][0] = pr->verts[v].norm[0];
            nrm_arr[v][1] = pr->verts[v].norm[1];
            nrm_arr[v][2] = pr->verts[v].norm[2];
        }
        df_compute_tangents(pr->vert_count, pos_arr, uv_arr, nrm_arr, pr->indices, pr->index_count, tan_arr, tsign);

        uint8_t *vb = (uint8_t *)calloc(pr->vert_count, DF_DRAWVERT_SIZE);
        piece_vbytes[p] = vb;
        for (uint32_t v = 0; v < pr->vert_count; ++v) {
            uint8_t *dv = vb + (size_t)v * DF_DRAWVERT_SIZE;
            df_wr_bef32(dv + 0x00u, pos_arr[v][0]);
            df_wr_bef32(dv + 0x04u, pos_arr[v][1]);
            df_wr_bef32(dv + 0x08u, pos_arr[v][2]);
            df_wr_bef32(dv + 0x0Cu, uv_arr[v][0]);
            df_wr_bef32(dv + 0x10u, uv_arr[v][1]);
            dv[0x14u] = df_pack_unit_u8(nrm_arr[v][0]);
            dv[0x15u] = df_pack_unit_u8(nrm_arr[v][1]);
            dv[0x16u] = df_pack_unit_u8(nrm_arr[v][2]);
            dv[0x17u] = 0u;
            dv[0x18u] = df_pack_unit_u8(tan_arr[v][0]);
            dv[0x19u] = df_pack_unit_u8(tan_arr[v][1]);
            dv[0x1Au] = df_pack_unit_u8(tan_arr[v][2]);
            dv[0x1Bu] = tsign[v];
            dv[0x1Cu] = (uint8_t)p;
            dv[0x1Du] = (uint8_t)p;
            dv[0x1Eu] = (uint8_t)p;
            dv[0x1Fu] = (uint8_t)p;
            /* +0x20..+0x27 = 0; +0x28..+0x2F = FF FF 00 00 00 00 00 00 */
            dv[0x28u] = 0xFFu;
            dv[0x29u] = 0xFFu;
        }
        free(pos_arr); free(uv_arr); free(nrm_arr); free(tan_arr); free(tsign);
    }

    /* Group contiguous pieces sharing a material (and <= 65535 combined verts) into surfaces */
    typedef struct d_remap_s {
        const char *mat;
        uint32_t hash;
        uint32_t surf_idx;
        uint32_t first_vert;
        uint32_t last_vert;
    } d_remap_t;

    d_remap_t *remaps = (d_remap_t *)calloc(np, sizeof(d_remap_t));
    uint32_t surf_starts[256], surf_counts[256];
    uint32_t nsurf = 0, nremap = 0;

    uint32_t i = 0;
    while (i < np) {
        uint32_t j = i;
        uint32_t acc_v = scene->prims[i].vert_count;
        while (j + 1u < np &&
               strcmp(piece_mats[j + 1u], piece_mats[i]) == 0 &&
               acc_v + scene->prims[j + 1u].vert_count <= DF_BMODEL_MAX_SURF_VERTS) {
            j++;
            acc_v += scene->prims[j].vert_count;
        }
        uint32_t cur_v = 0;
        uint32_t mhash = df_model_crc32(piece_mats[i], strlen(piece_mats[i]));
        for (uint32_t k = i; k <= j; ++k) {
            uint32_t pv = scene->prims[k].vert_count;
            remaps[nremap].mat        = piece_mats[i];
            remaps[nremap].hash       = mhash;
            remaps[nremap].surf_idx   = nsurf;
            remaps[nremap].first_vert = cur_v;
            remaps[nremap].last_vert  = cur_v + pv - 1u;
            nremap++;
            cur_v += pv;
        }
        surf_starts[nsurf] = i;
        surf_counts[nsurf] = j - i + 1u;
        nsurf++;
        i = j + 1u;
    }

    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put_be32(&out, DF_DMODEL_MAGIC_BE);
    df_bb_put_be32(&out, DF_DMODEL_STAMP);
    df_bb_put_bef32(&out, max_radius);
    df_bb_put_bef32(&out, model_min[0]);
    df_bb_put_bef32(&out, model_min[1]);
    df_bb_put_bef32(&out, model_min[2]);
    df_bb_put_bef32(&out, model_max[0]);
    df_bb_put_bef32(&out, model_max[1]);
    df_bb_put_bef32(&out, model_max[2]);

    /* Hulls */
    df_bb_put_be32(&out, np);
    for (uint32_t p = 0; p < np; ++p) df_bb_put(&out, hull_blobs[p], DF_DMODEL_HULL_SIZE);

    /* Hull collision materials */
    df_bb_put_be32(&out, np);
    for (uint32_t p = 0; p < np; ++p) {
        df_bb_put_idstr(&out, "textures/common/collision/collision_metal");
    }

    /* Piece 3x4 COM transforms */
    df_bb_put_be32(&out, np);
    for (uint32_t p = 0; p < np; ++p) {
        const float xf[12] = {
            1.0f, 0.0f, 0.0f, coms[p][0],
            0.0f, 1.0f, 0.0f, coms[p][1],
            0.0f, 0.0f, 1.0f, coms[p][2]
        };
        for (int k = 0; k < 12; ++k) df_bb_put_bef32(&out, xf[k]);
    }

    /* Surfaces */
    df_bb_put_be32(&out, nsurf);
    for (uint32_t s = 0; s < nsurf; ++s) {
        uint32_t fp  = surf_starts[s];
        uint32_t npc = surf_counts[s];
        uint32_t sv  = 0, si = 0;
        for (uint32_t k = fp; k < fp + npc; ++k) {
            sv += scene->prims[k].vert_count;
            si += scene->prims[k].index_count;
        }
        df_bb_put_idstr(&out, piece_mats[fp]);
        df_bb_put_be32(&out, fp);
        df_bb_put_be32(&out, npc);
        df_bb_put_be32(&out, sv);
        df_bb_put_be32(&out, si);
        for (uint32_t k = fp; k < fp + npc; ++k) {
            df_bb_put(&out, piece_vbytes[k], (size_t)scene->prims[k].vert_count * DF_DRAWVERT_SIZE);
        }
        uint32_t vbase = 0;
        for (uint32_t k = fp; k < fp + npc; ++k) {
            const df_scene_prim_t *pr = &scene->prims[k];
            for (uint32_t idx = 0; idx < pr->index_count; ++idx) {
                df_bb_put_be16(&out, (uint16_t)(vbase + pr->indices[idx]));
            }
            vbase += pr->vert_count;
        }
    }

    /* Remaps */
    df_bb_put_be32(&out, nremap);
    for (uint32_t r = 0; r < nremap; ++r) {
        df_bb_put_idstr(&out, remaps[r].mat);
        df_bb_put_be32(&out, remaps[r].hash);
        df_bb_put_be32(&out, remaps[r].surf_idx);
        df_bb_put_be32(&out, remaps[r].first_vert);
        df_bb_put_be32(&out, remaps[r].last_vert);
    }

    /* base_collision = None */
    df_bb_put_u8(&out, 0u);

    for (uint32_t p = 0; p < np; ++p) free(piece_vbytes[p]);
    free(hull_blobs); free(coms); free(piece_vbytes); free(piece_mats); free(remaps);

    if (out.failed) {
        df_bb_free(&out);
        return 0;
    }

    df_dmodel_info_t check;
    if (!df_dmodel_inspect(out.data, out.len, &check, diags)) {
        df_bb_free(&out);
        return 0;
    }

    int ok = df_model_write_file(req->output_path, out.data, out.len);
    df_bb_free(&out);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DMODEL_IO_WRITE", req->output_path, 0,
                    "Failed to write cooked .dmodel file.");
        return 0;
    }
    return 1;
}

/* ---------------- .pmodel Inspector & Compiler ---------------- */

int df_pmodel_inspect(const uint8_t *data, size_t len, df_pmodel_info_t *out_info, df_diag_list_t *diags)
{
    if (!out_info) return 0;
    memset(out_info, 0, sizeof(*out_info));
    if (!data || len < 12u || df_rd_be32(data) != DF_PMODEL_MAGIC_BE) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_PMODEL_BAD_MAGIC", "", 0,
                    "Invalid .pmodel magic (expected 01 4C 4D 50).");
        return 0;
    }

    uint32_t stamp = df_rd_be32(data + 4u);
    uint32_t count = df_rd_be32(data + 8u);
    if (count < 4u || (count % 4u) != 0u || count > DF_PMODEL_MAX_VERTS ||
        len != 12u + (size_t)count * DF_DRAWVERT_SIZE) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_PMODEL_COUNT", "", 0,
                    ".pmodel vertex count must be a non-zero multiple of 4 <= 136 matching file size.");
        return 0;
    }

    static const uint8_t k_zero8[8] = { 0, 0, 0, 0, 0, 0, 0, 0 };
    static const uint8_t k_tail8[8] = { 0xFFu, 0xFFu, 0, 0, 0, 0, 0, 0 };

    float lo[3] = {  1e30f,  1e30f,  1e30f };
    float hi[3] = { -1e30f, -1e30f, -1e30f };

    for (uint32_t i = 0; i < count; ++i) {
        const uint8_t *v = data + 12u + (size_t)i * DF_DRAWVERT_SIZE;
        if (memcmp(v + 0x20u, k_zero8, 8u) != 0 || memcmp(v + 0x28u, k_tail8, 8u) != 0) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_PMODEL_VERT_TAIL", "", 0,
                        ".pmodel vertex tail words violate stock particle stream layout.");
            return 0;
        }
        for (int k = 0; k < 3; ++k) {
            float c = df_rd_bef32(v + (size_t)k * 4u);
            if (c < lo[k]) lo[k] = c;
            if (c > hi[k]) hi[k] = c;
        }
    }

    out_info->stamp      = stamp;
    out_info->vert_count = count;
    out_info->quad_count = count / 4u;
    memcpy(out_info->bmin, lo, sizeof(lo));
    memcpy(out_info->bmax, hi, sizeof(hi));
    return 1;
}

int df_cook_particle_pmodel(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!scene || !req || !req->output_path) return 0;

    df_bytebuf_t vstream;
    df_bb_init(&vstream);
    uint32_t total_verts = 0;

    for (uint32_t p = 0; p < scene->prim_count; ++p) {
        const df_scene_prim_t *pr = &scene->prims[p];
        uint32_t ntris = pr->index_count / 3u;
        if (ntris == 0u || pr->vert_count == 0u) continue;

        float (*pos_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*pos_arr));
        float (*uv_arr)[2]  = (float (*)[2])malloc((size_t)pr->vert_count * sizeof(*uv_arr));
        float (*nrm_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*nrm_arr));
        float (*tan_arr)[3] = (float (*)[3])malloc((size_t)pr->vert_count * sizeof(*tan_arr));
        uint8_t *tsign      = (uint8_t *)malloc(pr->vert_count);

        for (uint32_t v = 0; v < pr->vert_count; ++v) {
            memcpy(pos_arr[v], pr->verts[v].pos, 12u);
            memcpy(uv_arr[v],  pr->verts[v].uv0, 8u);
            memcpy(nrm_arr[v], pr->verts[v].norm, 12u);
        }
        df_compute_tangents(pr->vert_count, pos_arr, uv_arr, nrm_arr, pr->indices, ntris * 3u, tan_arr, tsign);

        /* Pair triangles sharing an opposite directed edge into native particle quads (u, v, d, w).
         * Native quad draws (0, 1, 3) = (u, v, w) and (0, 3, 2) = (u, w, d).
         */
        uint8_t *used = (uint8_t *)calloc(ntris, 1u);
        for (uint32_t i = 0; i < ntris; ++i) {
            if (used[i]) continue;
            used[i] = 1u;
            uint32_t a = pr->indices[i * 3u + 0u];
            uint32_t b = pr->indices[i * 3u + 1u];
            uint32_t c = pr->indices[i * 3u + 2u];

            uint32_t cyc[3][3] = { { a, b, c }, { b, c, a }, { c, a, b } };
            uint32_t q[4] = { a, b, c, c };
            int paired = 0;

            for (int e = 0; e < 3 && !paired; ++e) {
                uint32_t u = cyc[e][0], v = cyc[e][1], w = cyc[e][2];
                for (uint32_t j = i + 1u; j < ntris; ++j) {
                    if (used[j]) continue;
                    uint32_t ja = pr->indices[j * 3u + 0u];
                    uint32_t jb = pr->indices[j * 3u + 1u];
                    uint32_t jc = pr->indices[j * 3u + 2u];
                    uint32_t jcyc[3][3] = { { ja, jb, jc }, { jb, jc, ja }, { jc, ja, jb } };
                    for (int je = 0; je < 3; ++je) {
                        if (jcyc[je][0] == u && jcyc[je][1] == w) {
                            uint32_t d = jcyc[je][2];
                            used[j] = 1u;
                            q[0] = u; q[1] = v; q[2] = d; q[3] = w;
                            paired = 1;
                            break;
                        }
                    }
                    if (paired) break;
                }
            }

            for (int k = 0; k < 4; ++k) {
                uint32_t vi = q[k];
                uint8_t dv[DF_DRAWVERT_SIZE];
                memset(dv, 0, sizeof(dv));
                df_wr_bef32(dv + 0x00u, pos_arr[vi][0]);
                df_wr_bef32(dv + 0x04u, pos_arr[vi][1]);
                df_wr_bef32(dv + 0x08u, pos_arr[vi][2]);
                df_wr_bef32(dv + 0x0Cu, uv_arr[vi][0]);
                df_wr_bef32(dv + 0x10u, uv_arr[vi][1]);
                dv[0x14u] = df_pack_unit_u8(nrm_arr[vi][0]);
                dv[0x15u] = df_pack_unit_u8(nrm_arr[vi][1]);
                dv[0x16u] = df_pack_unit_u8(nrm_arr[vi][2]);
                dv[0x17u] = 0u;
                dv[0x18u] = df_pack_unit_u8(tan_arr[vi][0]);
                dv[0x19u] = df_pack_unit_u8(tan_arr[vi][1]);
                dv[0x1Au] = df_pack_unit_u8(tan_arr[vi][2]);
                dv[0x1Bu] = tsign[vi];
                memcpy(dv + 0x1Cu, pr->verts[vi].color, 4u);
                dv[0x28u] = 0xFFu;
                dv[0x29u] = 0xFFu;
                df_bb_put(&vstream, dv, sizeof(dv));
            }
            total_verts += 4u;
        }
        free(used);
        free(pos_arr); free(uv_arr); free(nrm_arr); free(tan_arr); free(tsign);
    }

    if (total_verts < 4u || total_verts > DF_PMODEL_MAX_VERTS) {
        df_bb_free(&vstream);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_PMODEL_VERT_LIMIT", req->input_path ? req->input_path : "", 0,
                    "Particle mesh must emit between 4 and 136 quad vertices (<= 34 quads).");
        return 0;
    }

    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put_be32(&out, DF_PMODEL_MAGIC_BE);
    df_bb_put_be32(&out, DF_PMODEL_STAMP);
    df_bb_put_be32(&out, total_verts);
    df_bb_put(&out, vstream.data, vstream.len);
    df_bb_free(&vstream);

    if (out.failed) {
        df_bb_free(&out);
        return 0;
    }

    df_pmodel_info_t check;
    if (!df_pmodel_inspect(out.data, out.len, &check, diags)) {
        df_bb_free(&out);
        return 0;
    }

    int ok = df_model_write_file(req->output_path, out.data, out.len);
    df_bb_free(&out);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PMODEL_IO_WRITE", req->output_path, 0,
                    "Failed to write cooked .pmodel file.");
        return 0;
    }
    return 1;
}
