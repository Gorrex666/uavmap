/* uavmap: the heavy loops of the line of sight and the route check, one ray at a time.
 *
 * The same arithmetic, in the same order, as the numpy code it stands in for (rays.py,
 * analysis.py, areas.py, city.py), so the results are the same numbers: test/test_fast.py
 * compares them. numpy walks every ray through a dozen big temporary arrays; here a ray's
 * numbers stay in the processor's cache. Python calls these functions in batches from several
 * threads (ctypes lets other threads run meanwhile). Loaded by fast.py; without this library
 * the app works as before, only slower.
 *
 * Plain C, no libraries. Only SSE2, which every 64-bit processor has (the app runs on
 * computers from 2006 on). No fused multiply-add and no -ffast-math: they change the results.
 * Build: python3 fast.py build
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if defined(__SSE2__) || defined(_M_X64) || defined(_M_IX86)
#include <emmintrin.h>
static double root(double v) { __m128d a = _mm_set_sd(v); return _mm_cvtsd_f64(_mm_sqrt_sd(a, a)); }
static int32_t near_int(double v) { return _mm_cvtsd_si32(_mm_set_sd(v)); }   /* half to even, as np.rint */
#else
#include <math.h>
static double root(double v) { return sqrt(v); }
static int32_t near_int(double v) { return (int32_t)rint(v); }
#endif

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif
#ifndef SOURCE_ID              /* a hash of this file, from fast.py */
#define SOURCE_ID none
#endif
#define TEXT_(x) #x
#define TEXT(x) TEXT_(x)

#define INF 1e300
#define MISSING INT32_MIN          /* no terrain data in this step */
#define NEAR_EDGE 1e-5             /* this close to a grid line the exact formula decides */
#define MAXD(a, b) ((a) > (b) ? (a) : (b))
#define MIND(a, b) ((a) < (b) ? (a) : (b))

API const char *uf_source(void) { return TEXT(SOURCE_ID); }

static int32_t floor_int(double v)
{
    int32_t i;
    if (!(v > -2e9 && v < 2e9)) return v > 0 ? 2000000000 : -2000000000;
    i = (int32_t)v;
    return i - (v < (double)i);
}
static double dabs(double v) { return v < 0 ? -v : v; }

/* ------------------------------------------------------------------ city outlines */
typedef struct {
    const double *X, *Y;           /* vertices, degrees */
    const double *h;               /* height per building */
    const double *box;             /* per building: x0, x1, y0, y1, degrees */
    const int32_t *nxt, *bstart;   /* next vertex of each edge; first vertex of each building */
    const int32_t *cell_start, *cell_b;   /* buildings per grid cell (their box touches the cell) */
    double cx, cy;                 /* cell size, degrees */
    int32_t i_min, j_min, ni, nj;
    int32_t n, max_vertices;
} City;

/* Cells of one row that the turned rectangle (q: 4 corners in cell units) can touch: [*a, *b]. */
static int row_cells(const double *q, int32_t row, int32_t ni, int32_t *a, int32_t *b)
{
    const double lo = row - 1e-6, hi = row + 1 + 1e-6;
    double x0 = INF, x1 = -INF;
    int i;
    for (i = 0; i < 4; i++) {
        const double ax = q[2 * i], ay = q[2 * i + 1], bx = q[(2 * i + 2) & 7], by = q[(2 * i + 3) & 7];
        if (ay >= lo && ay <= hi) { x0 = MIND(x0, ax); x1 = MAXD(x1, ax); }
        if ((ay < lo) != (by < lo)) { const double x = ax + (lo - ay) * (bx - ax) / (by - ay); x0 = MIND(x0, x); x1 = MAXD(x1, x); }
        if ((ay < hi) != (by < hi)) { const double x = ax + (hi - ay) * (bx - ax) / (by - ay); x0 = MIND(x0, x); x1 = MAXD(x1, x); }
    }
    if (x1 < x0) return 0;
    *a = floor_int(x0 - 1e-6); *b = floor_int(x1 + 1e-6);
    if (*a < 0) *a = 0;
    if (*b > ni - 1) *b = ni - 1;
    return *a <= *b;
}

/* One building against one ray's strip 0..D x -w..w, as rays._clip_part(): its start and end along
 * the ray. 0 when it does not overlap the strip. u, v: room for its vertices. lon0, lat0, kx, ky:
 * home, and metres per degree there. */
static int clip(const City *c, int32_t b, double lon0, double lat0, double kx, double ky, double ux, double uy,
                double D, double w, double *u, double *v, double *lo_out, double *hi_out)
{
    const int32_t s = c->bstart[b], e = c->bstart[b + 1];
    double lo = INF, hi = -INF, vmin = INF, vmax = -INF, umin = INF, umax = -INF;
    int hit = 0, in_near_low = 0, in_near_high = 0, in_far_low = 0, in_far_high = 0;
    int32_t k;
    for (k = s; k < e; k++) {
        const double X = (c->X[k] - lon0) * kx, Y = (c->Y[k] - lat0) * ky, pu = X * ux + Y * uy, pv = Y * ux - X * uy;
        u[k - s] = pu; v[k - s] = pv;
        if (pu < umin) umin = pu;
        if (pu > umax) umax = pu;
        if (pv < vmin) vmin = pv;
        if (pv > vmax) vmax = pv;
    }
    if (umax < -1e-6 || umin > D + 1e-6 || vmax < -w - 1e-6 || vmin > w + 1e-6) return 0;
    if (umin > 1e-6 && umax < D - 1e-6 && vmin > -w + 1e-6 && vmax < w - 1e-6) {   /* all of it inside */
        for (k = s; k < e; k++) {
            const double a = u[k - s], q = a + (u[c->nxt[k] - s] - a);   /* as ax + 1 * dx below */
            if (a < lo) lo = a;
            if (q < lo) lo = q;
            if (a > hi) hi = a;
            if (q > hi) hi = q;
        }
        *lo_out = lo; *hi_out = hi;
        return hi > lo;
    }
    if (umin > 1e-6 && umax < D - 1e-6) {   /* clear of both ends: only the strip's two sides can cut it */
        for (k = s; k < e; k++) {
            const int32_t k2 = c->nxt[k];
            const double ax = u[k - s], ay = v[k - s], dx = u[k2 - s] - ax, by = v[k2 - s], dy = by - ay;
            double t0 = 0, t1 = 1, ua, ub;
            if ((ay > w && by > w) || (ay < -w && by < -w)) continue;
            if (dy > 0) {
                if (ay < -w) t0 = (ay + w) / -dy;
                if (by > w) t1 = (w - ay) / dy;
            } else if (dy < 0) {
                if (ay > w) t0 = (w - ay) / dy;
                if (by < -w) t1 = (ay + w) / -dy;
            }
            if (!(t0 <= t1)) continue;
            ua = ax + t0 * dx; ub = ax + t1 * dx;
            if (ua < lo) lo = ua;
            if (ub < lo) lo = ub;
            if (ua > hi) hi = ua;
            if (ub > hi) hi = ub;
            if (dabs(ay + (t0 + t1) / 2 * dy) < w) hit = 1;
        }
        *lo_out = lo; *hi_out = hi;
        return hit && hi > lo;
    }
    for (k = s; k < e; k++) {
        const int32_t k2 = c->nxt[k];
        const double ax = u[k - s], ay = v[k - s], bx = u[k2 - s], by = v[k2 - s];
        const double dx = bx - ax, dy = by - ay;
        double t0 = 0, t1 = 1, ua, ub, mv, mu;
        if ((ay > w + 1e-9 && by > w + 1e-9) || (ay < -w - 1e-9 && by < -w - 1e-9)) continue;
        if ((ay > -w) != (by > -w)) {
            const double xi = ax + (-w - ay) * dx / dy;
            if (0.0 < xi) in_near_low ^= 1;
            if (D < xi) in_far_low ^= 1;
        }
        if ((ay > w) != (by > w)) {
            const double xi = ax + (w - ay) * dx / dy;
            if (0.0 < xi) in_near_high ^= 1;
            if (D < xi) in_far_high ^= 1;
        }
        if ((ax < -1e-9 && bx < -1e-9) || (ax > D + 1e-9 && bx > D + 1e-9)) continue;
        /* Liang-Barsky; a side both ends are well inside of cannot cut the edge */
        if (dx == 0) { if (ax < 0 || D - ax < 0) continue; }
        else if (!(ax > 1e-9 && bx > 1e-9 && ax < D - 1e-9 && bx < D - 1e-9)) {
            const double ra = ax / -dx, rb = (D - ax) / dx;
            if (dx > 0) { if (ra > t0) t0 = ra; if (rb < t1) t1 = rb; }
            else { if (rb > t0) t0 = rb; if (ra < t1) t1 = ra; }
        }
        if (dy == 0) { if (ay + w < 0 || w - ay < 0) continue; }
        else if (!(ay > -w + 1e-9 && by > -w + 1e-9 && ay < w - 1e-9 && by < w - 1e-9)) {
            const double ra = (ay + w) / -dy, rb = (w - ay) / dy;
            if (dy > 0) { if (ra > t0) t0 = ra; if (rb < t1) t1 = rb; }
            else { if (rb > t0) t0 = rb; if (ra < t1) t1 = ra; }
        }
        if (!(t0 <= t1)) continue;
        ua = ax + t0 * dx; ub = ax + t1 * dx;
        mv = ay + (t0 + t1) / 2 * dy; mu = (ua + ub) / 2;
        if (ua < lo) lo = ua;
        if (ub < lo) lo = ub;
        if (ua > hi) hi = ua;
        if (ub > hi) hi = ub;
        if (dabs(mv) < w && mu > 0 && mu < D) hit = 1;
    }
    if (in_near_low || in_near_high) { lo = MIND(lo, 0.0); hi = MAXD(hi, 0.0); hit = 1; }
    if (in_far_low || in_far_high) { lo = MIND(lo, D); hi = MAXD(hi, D); hit = 1; }
    *lo_out = lo; *hi_out = hi;
    return hit && hi > lo;
}

/* ------------------------------------------------------------------ rays */
typedef struct {
    /* the batch */
    int32_t n;
    const double *ux, *uy, *D;     /* per ray: direction (metres east, north per metre) and length */
    const double *dlon, *dlat;     /* per ray: its end minus home, degrees */
    const int64_t *first;          /* per ray: its first step in gin, obin */
    double lon0, lat0, kx, ky, w, bm;
    double suspect;
    int32_t all_city;              /* whole rays inside full city coverage */
    /* ground and obstacle per step: given (Earth Engine, downloaded area), or from the city's ground grid */
    const double *gin, *obin;
    const float *grid;
    double glon0, glat1, gstep;
    int32_t rows, cols;
    /* coverage grid of the city data (0, 1, 2 per cell); NULL: no city data */
    const int8_t *cov;
    double cov_cell;
    int64_t cov_x0, cov_y0;
    int32_t cov_rows, cov_cols;
    int32_t has_city;
    City city;
    /* out: heights per step in decimetres, int16 (or int32: wide), per table: city every ray, all
     * rays in a row; ob and max only the rays where they differ from city (own: 1 = ob, 2 = max) */
    void *height[3];
    uint8_t *own;
    double *tallest;               /* per ray: tallest suspect building, 0 = none */
    int64_t total[3];              /* steps written per table */
    int32_t wide;
} Rays;

static double ground_exact(const Rays *q, double r, double s, double gx, double gy)
{
    const double x = r * gx - s * gy, y = r * gy + s * gx;
    const int32_t i = floor_int((q->glat1 - (q->lat0 + y / q->ky)) / q->gstep);
    const int32_t j = floor_int(((q->lon0 + x / q->kx) - q->glon0) / q->gstep);
    float v;
    if (i < 0 || j < 0 || i >= q->rows || j >= q->cols) return -INF;
    v = q->grid[(int64_t)i * q->cols + j];
    return v == v ? (double)v : -INF;
}

/* Ground per step, as analysis.local_ground_bins_many(): the highest of 5 points across the strip. */
static void ground_steps(const Rays *q, int32_t r, int32_t nb, double *g)
{
    const double D = q->D[r], gx = q->ux[r], gy = q->uy[r], bm = q->bm, step = MIND(bm, 10.0);
    const double want = (D + step) / step;
    const int whole = bm == (double)(int32_t)bm && bm <= 10.0;
    int32_t nr = floor_int(want), p, k;
    double c0[5], r0[5], off[5];
    const double dc = gx / q->kx / q->gstep, dr = -gy / q->ky / q->gstep;
    int o;
    if ((double)nr < want) nr++;
    for (k = 0; k < nb; k++) g[k] = -INF;
    for (o = 0; o < 5; o++) {
        off[o] = o == 4 ? q->w : -q->w + o * (2 * q->w / 4);
        c0[o] = ((q->lon0 - off[o] * gy / q->kx) - q->glon0) / q->gstep;
        r0[o] = (q->glat1 - (q->lat0 + off[o] * gx / q->ky)) / q->gstep;
    }
    for (p = 0; p < nr; p++) {
        double rr = p * step, best = -INF;
        int32_t a, b;
        if (p == nr - 1 && D < rr) rr = D;
        for (o = 0; o < 5; o++) {
            const double cf = c0[o] + rr * dc, rf = r0[o] + rr * dr;
            double v;
            if (cf > 0 && rf > 0 && cf < q->cols && rf < q->rows) {
                const int32_t j = (int32_t)cf, i = (int32_t)rf;
                const double fc = cf - j, fr = rf - i;
                if (fc > NEAR_EDGE && fc < 1 - NEAR_EDGE && fr > NEAR_EDGE && fr < 1 - NEAR_EDGE) {
                    const float t = q->grid[(int64_t)i * q->cols + j];
                    v = t == t ? (double)t : -INF;
                } else v = ground_exact(q, rr, off[o], gx, gy);
            } else v = ground_exact(q, rr, off[o], gx, gy);
            if (v > best) best = v;
        }
        /* a point on the line between two steps counts for both */
        if (whole && p < nr - 1) { a = p; b = p - 1; }
        else {
            const double f = rr / bm, e = f - 1e-9;
            a = (int32_t)f;
            b = floor_int(e);
            if ((double)b < e) b++;
            b--;
        }
        if (a > nb - 1) a = nb - 1;
        if (b < 0) b = 0;
        if (b > nb - 1) b = nb - 1;
        if (best > g[a]) g[a] = best;
        if (best > g[b]) g[b] = best;
    }
}

static int32_t cover_exact(const Rays *q, double lon, double lat)
{
    const int64_t cx = (int64_t)floor_int(lon / q->cov_cell) - q->cov_x0;
    const int64_t cy = (int64_t)floor_int(lat / q->cov_cell) - q->cov_y0;
    if (cx < 0 || cy < 0 || cx >= q->cov_cols || cy >= q->cov_rows) return 0;
    return q->cov[cy * q->cov_cols + cx];
}

/* One ray's heights into a table: 0 when one does not fit in int16. */
static int put(const int32_t *dm, int32_t nb, void *table, int64_t at, int wide)
{
    int32_t k;
    if (wide) { memcpy((int32_t *)table + at, dm, (size_t)nb * sizeof(int32_t)); return 1; }
    {
        int16_t *to = (int16_t *)table + at;
        int32_t over = 0;
        for (k = 0; k < nb; k++) {
            const int32_t h = dm[k] == MISSING ? -32768 : dm[k];
            over |= (h > 32767) | (h < -32767 && dm[k] != MISSING);
            to[k] = (int16_t)h;
        }
        return !over;
    }
}

/* Profiles of a batch of rays, as analysis.build_profiles_many(). 0 = done, 1 = out of memory,
 * 2 = a height does not fit in int16: ask again with wide. */
API int uf_rays(Rays *q)
{
    const City *c = &q->city;
    const double bm = q->bm, w = q->w;
    int32_t longest = 1, r, k, t, fits = 1;
    int32_t *seen = NULL, *dm = NULL;
    double *u = NULL, *cm = NULL, *gbuf = NULL;
    for (r = 0; r < q->n; r++) { const int32_t nb = (int32_t)(q->first[r + 1] - q->first[r]); if (nb > longest) longest = nb; }
    for (t = 0; t < 3; t++) q->total[t] = 0;
    dm = (int32_t *)malloc((size_t)longest * 3 * sizeof(int32_t));
    cm = (double *)malloc((size_t)longest * sizeof(double));
    gbuf = (double *)malloc((size_t)longest * sizeof(double));
    if (q->has_city) {
        seen = (int32_t *)calloc((size_t)c->n + 1, sizeof(int32_t));
        u = (double *)malloc((size_t)(c->max_vertices + 1) * 2 * sizeof(double));
    }
    if (!dm || !cm || !gbuf || (q->has_city && (!seen || !u))) { free(dm); free(cm); free(gbuf); free(seen); free(u); return 1; }
    for (r = 0; r < q->n; r++) {
        const int32_t nb = (int32_t)(q->first[r + 1] - q->first[r]), last = nb - 1;
        const double *g = gbuf, *ob = NULL;
        int32_t *city_dm = dm, *ob_dm = dm + longest, *max_dm = dm + 2 * (size_t)longest;
        int same_ob = 1, same_max = 1;
        for (k = 0; k < nb; k++) cm[k] = -INF;
        q->tallest[r] = 0;
        if (q->has_city) {
            const double ux = q->ux[r], uy = q->uy[r], D = q->D[r];
            double corner[8], *v = u + c->max_vertices + 1, ymin = INF, ymax = -INF;
            int32_t row, row1, i;
            for (i = 0; i < 4; i++) {   /* the strip's corners in grid cells */
                const double a = (i == 1 || i == 2) ? D : 0.0, s = i < 2 ? -w : w;
                corner[2 * i] = (q->lon0 + (a * ux - s * uy) / q->kx) / c->cx - c->i_min;
                corner[2 * i + 1] = (q->lat0 + (a * uy + s * ux) / q->ky) / c->cy - c->j_min;
                ymin = MIND(ymin, corner[2 * i + 1]); ymax = MAXD(ymax, corner[2 * i + 1]);
            }
            row = floor_int(ymin - 1e-6); row1 = floor_int(ymax + 1e-6);
            if (row < 0) row = 0;
            if (row1 > c->nj - 1) row1 = c->nj - 1;
            for (; row <= row1; row++) {
                int32_t a, b;
                if (!row_cells(corner, row, c->ni, &a, &b)) continue;
                {
                    const int32_t *p = c->cell_b + c->cell_start[(int64_t)row * c->ni + a];
                    const int32_t *end = c->cell_b + c->cell_start[(int64_t)row * c->ni + b + 1];
                    for (; p < end; p++) {
                        const int32_t bl = *p;
                        const double *bx = c->box + 4 * (int64_t)bl;
                        double mx, my, hx, hy, cu, cv, eu, ev, lo, hi;
                        int32_t k0, k1;
                        if (seen[bl] == r + 1) continue;
                        seen[bl] = r + 1;
                        mx = ((bx[0] + bx[1]) / 2 - q->lon0) * q->kx; hx = (bx[1] - bx[0]) / 2 * q->kx;
                        my = ((bx[2] + bx[3]) / 2 - q->lat0) * q->ky; hy = (bx[3] - bx[2]) / 2 * q->ky;
                        cu = mx * ux + my * uy; eu = hx * dabs(ux) + hy * dabs(uy) + 1e-3;
                        cv = my * ux - mx * uy; ev = hy * dabs(ux) + hx * dabs(uy) + 1e-3;
                        if (cv - ev > w || cv + ev < -w || cu + eu < 0 || cu - eu > D) continue;
                        if (!clip(c, bl, q->lon0, q->lat0, q->kx, q->ky, ux, uy, D, w, u, v, &lo, &hi)) continue;
                        if (c->h[bl] > q->suspect && c->h[bl] > q->tallest[r]) q->tallest[r] = c->h[bl];
                        lo = MAXD(lo, 0.0); hi = MIND(hi, D);
                        k0 = (int32_t)(lo / bm);
                        if (k0 > last) k0 = last;
                        { const double e = hi / bm - 1e-9; k1 = floor_int(e); if ((double)k1 < e) k1++; k1--; }
                        if (k1 < k0) k1 = k0;
                        if (k1 > last) k1 = last;
                        for (k = k0; k <= k1; k++) if (c->h[bl] > cm[k]) cm[k] = c->h[bl];
                    }
                }
            }
        }
        if (q->gin) { g = q->gin + q->first[r]; ob = q->obin + q->first[r]; }
        else ground_steps(q, r, nb, gbuf);
        if (!ob) {                 /* the city's own ground: no Open Buildings, whole ray in the city */
            for (k = 0; k < nb; k++) {
                const double gk = g[k];
                if (!(gk > -1e299)) { city_dm[k] = ob_dm[k] = MISSING; continue; }
                ob_dm[k] = near_int(gk * 10);
                if (cm[k] > -1e299) {
                    const double cg = gk + cm[k];
                    city_dm[k] = near_int((cg > gk ? cg : gk) * 10);
                    if (city_dm[k] != ob_dm[k]) same_ob = 0;
                } else city_dm[k] = ob_dm[k];
            }
        } else {
            const double D = q->D[r];
            const double cc = q->cov ? q->lon0 / q->cov_cell - q->cov_x0 : 0, rc = q->cov ? q->lat0 / q->cov_cell - q->cov_y0 : 0;
            const double dcc = q->cov ? q->dlon[r] / q->cov_cell : 0, drc = q->cov ? q->dlat[r] / q->cov_cell : 0;
            for (k = 0; k < nb; k++) {
                const double gk = g[k];
                double o, cg, mx, city;
                int cover = 0;
                if (!(gk > -1e299 && gk < 1e299)) { city_dm[k] = ob_dm[k] = max_dm[k] = MISSING; continue; }
                o = ob[k] == ob[k] ? ob[k] : gk;
                cg = cm[k] > -1e299 ? gk + cm[k] : gk;
                mx = MAXD(MAXD(o, gk), cg);
                if (q->all_city) cover = 2;
                else if (q->cov) {
                    const double s = k * bm, e = MIND(s + bm, D), at[3] = { s, (s + e) / 2, e };
                    int m, full = 0, none = 0;
                    for (m = 0; m < 3; m++) {
                        const double f = at[m] / D, x = cc + dcc * f, y = rc + drc * f;
                        const int32_t xi = floor_int(x), yi = floor_int(y);
                        const double fx = x - xi, fy = y - yi;
                        int32_t v;
                        if (fx > NEAR_EDGE && fx < 1 - NEAR_EDGE && fy > NEAR_EDGE && fy < 1 - NEAR_EDGE)
                            v = xi < 0 || yi < 0 || xi >= q->cov_cols || yi >= q->cov_rows ? 0 : q->cov[(int64_t)yi * q->cov_cols + xi];
                        else v = cover_exact(q, q->lon0 + q->dlon[r] * f, q->lat0 + q->dlat[r] * f);
                        full += v == 2; none += v == 0;
                    }
                    cover = full == 3 ? 2 : none == 3 ? 0 : 1;
                }
                city = cover == 2 ? MAXD(gk, cg) : cover == 1 ? mx : o;
                city_dm[k] = near_int(city * 10); ob_dm[k] = near_int(o * 10); max_dm[k] = near_int(mx * 10);
                if (ob_dm[k] != city_dm[k]) same_ob = 0;
                if (max_dm[k] != city_dm[k]) same_max = 0;
            }
        }
        q->own[r] = (uint8_t)((same_ob ? 0 : 1) | (same_max ? 0 : 2));
        for (t = 0; t < 3; t++) {
            if ((t == 1 && same_ob) || (t == 2 && same_max)) continue;
            fits &= put(dm + (size_t)t * longest, nb, q->height[t], q->total[t], q->wide);
            q->total[t] += nb;
        }
    }
    free(dm); free(cm); free(gbuf); free(seen); free(u);
    return fits ? 0 : 2;
}

/* ------------------------------------------------------------------ choosing rays */
/* Per ray: is every point of it (every 50 m or less) inside full city coverage? analysis.ray_full_city() */
API void uf_full_city(int32_t n, const double *dlon, const double *dlat, const double *D, double lon0, double lat0,
                      const int8_t *cov, double cell, int64_t x0, int64_t y0, int32_t rows, int32_t cols, uint8_t *out)
{
    int32_t r, k;
    for (r = 0; r < n; r++) {
        int32_t m = (int32_t)(D[r] / 50) + 2;
        double step;
        if (m < 2) m = 2;
        step = 1.0 / (m - 1);
        out[r] = 1;
        for (k = 0; k < m; k++) {
            const double f = k == m - 1 ? 1.0 : k * step;
            const int64_t cx = (int64_t)floor_int((lon0 + dlon[r] * f) / cell) - x0, cy = (int64_t)floor_int((lat0 + dlat[r] * f) / cell) - y0;
            if (cx < 0 || cy < 0 || cx >= cols || cy >= rows || cov[cy * cols + cx] != 2) { out[r] = 0; break; }
        }
    }
}

/* analysis.danger_reach(): per route sample the farthest distance from home where a roof + Fresnel
 * zone + 2 m can reach the line from home (A) to the aircraft (B). From the far end back: the first
 * one found is the farthest. */
API void uf_reach(int32_t n, const double *x, const double *y, const double *B, double A, double lam,
                  const double *roof, int32_t rows, int32_t cols, double x0, double y0, double cell,
                  const double *D, double *out)
{
    int32_t s, k;
    for (s = 0; s < n; s++) {
        const double d = D[s], dd = MAXD(d, 1e-9);
        out[s] = 0;
        for (k = (int32_t)(d / 10) + 1; k >= 0; k--) {
            const double r = MIND(k * 10.0, d), rest = MAXD(dd - r, 0);
            int32_t i = floor_int((y[s] * r / dd - y0) / cell), j = floor_int((x[s] * r / dd - x0) / cell);
            double z, top;
            if (i < 0) i = 0;
            if (i > rows - 1) i = rows - 1;
            if (j < 0) j = 0;
            if (j > cols - 1) j = cols - 1;
            z = A + (B[s] - A) * r / dd; top = roof[(int64_t)i * cols + j];
            if (top + root(lam * r * rest / dd) + 2.0 >= z) { out[s] = MIND(r + 10.0, d); break; }
        }
    }
}

/* The adaptive choice of rays (analysis.make_rays(), select()): how many, their samples in out. */
API int32_t uf_select(int32_t n, const double *th, const double *reach, const double *D, const double *slope,
                      const double *d, const uint8_t *must, double gl, double gv, double smax, double wide, int32_t *out)
{
    const double PI = 3.141592653589793, TWO = 2 * 3.141592653589793;
    int32_t j, last = 0, m = 0;
    out[m++] = 0;
    for (j = 1; j < n; j++) {
        double a = th[j] - th[last] + PI, dth, rd, gap;
        int near;
        if (a < 0) a += TWO;
        else if (a >= TWO) a -= TWO;
        dth = dabs(a - PI);
        rd = MAXD(reach[j], reach[last]);
        near = reach[j] >= D[j] - 30 || reach[last] >= D[last] - 30;
        gap = d[j] - d[last];
        if ((near && gap > gl) || rd * dth > gl || rd * dabs(slope[j] - slope[last]) > gv
            || MAXD(D[j], D[last]) * dth > wide || gap > smax) {
            const int32_t k = j - 1 > last ? j - 1 : j;
            out[m++] = k;
            last = k;
            if (k != j && must[j]) { out[m++] = j; }   /* every waypoint (added afterwards in Python) */
        } else if (must[j]) { out[m++] = j; last = j; }
    }
    return m;
}

/* ------------------------------------------------------------------ route check */
/* Distance between two segments, squared (0 when they cross). */
static double seg_point2(double px, double py, double ax, double ay, double bx, double by)
{
    const double dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy;
    double t = l > 0 ? ((px - ax) * dx + (py - ay) * dy) / l : 0, ex, ey;
    if (t < 0) t = 0;
    if (t > 1) t = 1;
    ex = ax + t * dx - px; ey = ay + t * dy - py;
    return ex * ex + ey * ey;
}
static double seg_seg2(double ax, double ay, double bx, double by, double cx, double cy, double dx, double dy)
{
    const double o1 = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax), o2 = (bx - ax) * (dy - ay) - (by - ay) * (dx - ax);
    const double o3 = (dx - cx) * (ay - cy) - (dy - cy) * (ax - cx), o4 = (dx - cx) * (by - cy) - (dy - cy) * (bx - cx);
    double m, q;
    if (((o1 > 0) != (o2 > 0)) && ((o3 > 0) != (o4 > 0))) return 0;
    m = seg_point2(ax, ay, cx, cy, dx, dy);
    q = seg_point2(bx, by, cx, cy, dx, dy); if (q < m) m = q;
    q = seg_point2(cx, cy, ax, ay, bx, by); if (q < m) m = q;
    q = seg_point2(dx, dy, ax, ay, bx, by); if (q < m) m = q;
    return m;
}

/* Distance (squared) from building bl to the line lx, ly (m points, metres from lon0, lat0): 0 when
 * its first point is inside the building. Stops early at anything up to enough. */
static double building_dist2(const City *c, int32_t bl, const double *lx, const double *ly, int32_t m,
                             double lon0, double lat0, double kx, double ky, double enough)
{
    double d2 = INF;
    int ring = 0;
    int32_t e, k;
    for (e = c->bstart[bl]; e < c->bstart[bl + 1] && d2 > enough; e++) {
        const int32_t e2 = c->nxt[e];
        const double ax = (c->X[e] - lon0) * kx, ay = (c->Y[e] - lat0) * ky;
        const double ex = (c->X[e2] - lon0) * kx, ey = (c->Y[e2] - lat0) * ky;
        if (m == 1) d2 = MIND(d2, seg_point2(lx[0], ly[0], ax, ay, ex, ey));
        for (k = 0; k + 1 < m; k++) { const double t = seg_seg2(ax, ay, ex, ey, lx[k], ly[k], lx[k + 1], ly[k + 1]); if (t < d2) d2 = t; }
        if ((ay > ly[0]) != (ey > ly[0]) && ax + (ly[0] - ay) * (ex - ax) / (ey - ay) > lx[0]) ring ^= 1;
        if (e2 <= e) { if (ring) return 0; ring = 0; }   /* this ring is complete */
    }
    return d2;
}

/* Buildings within far_w metres of the line from a to b (lon, lat): their numbers in out (room for
 * every building). Returns how many, -1 = out of memory. */
API int32_t uf_near(double alon, double alat, double blon, double blat, double kx, double ky, double far_w,
                    const City *c, int32_t *out)
{
    const double lx[2] = { 0, (blon - alon) * kx }, ly[2] = { 0, (blat - alat) * ky }, D = root(lx[1] * lx[1] + ly[1] * ly[1]);
    const double ux = D > 0 ? lx[1] / D : 1, uy = D > 0 ? ly[1] / D : 0, w = far_w + 0.5;
    uint8_t *seen = (uint8_t *)calloc((size_t)c->n + 1, 1);
    double corner[8], ymin = INF, ymax = -INF;
    int32_t row, row1, i, n = 0;
    if (!seen) return -1;
    for (i = 0; i < 4; i++) {
        const double a = (i == 1 || i == 2) ? D + w : -w, s = i < 2 ? -w : w;
        corner[2 * i] = (alon + (a * ux - s * uy) / kx) / c->cx - c->i_min;
        corner[2 * i + 1] = (alat + (a * uy + s * ux) / ky) / c->cy - c->j_min;
        ymin = MIND(ymin, corner[2 * i + 1]); ymax = MAXD(ymax, corner[2 * i + 1]);
    }
    row = floor_int(ymin - 1e-6); row1 = floor_int(ymax + 1e-6);
    if (row < 0) row = 0;
    if (row1 > c->nj - 1) row1 = c->nj - 1;
    for (; row <= row1; row++) {
        int32_t a, b, p;
        if (!row_cells(corner, row, c->ni, &a, &b)) continue;
        for (p = c->cell_start[(int64_t)row * c->ni + a]; p < c->cell_start[(int64_t)row * c->ni + b + 1]; p++) {
            const int32_t bl = c->cell_b[p];
            if (seen[bl]) continue;
            seen[bl] = 1;
            if (building_dist2(c, bl, lx, ly, 2, alon, alat, kx, ky, far_w * far_w) <= far_w * far_w) out[n++] = bl;
        }
    }
    free(seen);
    return n;
}

/* Tallest building within half_w metres of each route strip (City.strip_max()). strip: the points of
 * all strips in a row (lon, lat), first[i]..first[i + 1] of strip i (1 to 3 points); kx per strip.
 * City.strip_max() tests a polygon with 64 corners instead of a circle, up to 2.4 cm smaller:
 * buildings between sure_w and half_w + a little go to maybe / maybe_big, for that method to decide. */
API int uf_strips(int32_t n, const double *strip, const int32_t *first, const double *kxs, double ky, double sure_w,
                  double far_w, double suspect, const City *c, double *best, double *big, double *maybe, double *maybe_big)
{
    int32_t *seen = (int32_t *)calloc((size_t)c->n + 1, sizeof(int32_t));
    int32_t i;
    if (!seen) return 1;
    for (i = 0; i < n; i++) {
        const double *p = strip + 2 * (int64_t)first[i];
        const int32_t m = first[i + 1] - first[i];
        const double lon0 = p[0], lat0 = p[1], kx = kxs[i], px = (far_w + 0.5) / kx, py = (far_w + 0.5) / ky;
        double lx[8], ly[8], x0 = p[0], x1 = p[0], y0 = p[1], y1 = p[1];
        int32_t k, row, row1, a, b;
        best[i] = big[i] = maybe[i] = maybe_big[i] = 0;
        for (k = 0; k < m; k++) {
            x0 = MIND(x0, p[2 * k]); x1 = MAXD(x1, p[2 * k]); y0 = MIND(y0, p[2 * k + 1]); y1 = MAXD(y1, p[2 * k + 1]);
            lx[k] = (p[2 * k] - lon0) * kx; ly[k] = (p[2 * k + 1] - lat0) * ky;
        }
        x0 -= px; x1 += px; y0 -= py; y1 += py;
        a = floor_int(x0 / c->cx) - c->i_min; b = floor_int(x1 / c->cx) - c->i_min;
        row = floor_int(y0 / c->cy) - c->j_min; row1 = floor_int(y1 / c->cy) - c->j_min;
        if (a < 0) a = 0;
        if (b > c->ni - 1) b = c->ni - 1;
        if (row < 0) row = 0;
        if (row1 > c->nj - 1) row1 = c->nj - 1;
        if (a > b) continue;
        for (; row <= row1; row++) {
            const int32_t *q = c->cell_b + c->cell_start[(int64_t)row * c->ni + a];
            const int32_t *end = c->cell_b + c->cell_start[(int64_t)row * c->ni + b + 1];
            for (; q < end; q++) {
                const int32_t bl = *q;
                const double *bx = c->box + 4 * (int64_t)bl, h = c->h[bl], sure2 = sure_w * sure_w, far2 = far_w * far_w;
                double d2;
                if (seen[bl] == i + 1) continue;
                seen[bl] = i + 1;
                if (h <= best[i] && !(h > suspect && h > big[i])) continue;
                if (bx[0] > x1 || bx[1] < x0 || bx[2] > y1 || bx[3] < y0) continue;
                d2 = building_dist2(c, bl, lx, ly, m, lon0, lat0, kx, ky, sure2);
                if (d2 <= sure2) {
                    if (h > best[i]) best[i] = h;
                    if (h > suspect && h > big[i]) big[i] = h;
                } else if (d2 <= far2) {
                    if (h > maybe[i]) maybe[i] = h;
                    if (h > suspect && h > maybe_big[i]) maybe_big[i] = h;
                }
            }
        }
    }
    free(seen);
    return 0;
}

/* ------------------------------------------------------------------ downloaded areas */
typedef struct {
    const void *ob;                /* obstacle, decimetres: int16 or int32 (wide) */
    const float *g;                /* ground, metres */
    double lon0, lat1, dlon, dlat; /* obstacle grid */
    double glon0, glat1, gstep;    /* ground grid */
    int32_t rows, cols, grows, gcols, wide, nodata;
} Area;

static int32_t ob_value(const Area *a, int64_t k) { return a->wide ? ((const int32_t *)a->ob)[k] : ((const int16_t *)a->ob)[k]; }

/* areas.los_bins(): the highest obstacle (decimetres) and ground per step of each ray.
 * Returns 1 when a clipped height of an old area was read (int16 32767), 2 = out of memory. */
API int uf_area_rays(const Area *a, int32_t n, const double *ux, const double *uy, const double *D, const int64_t *first,
                     double lon0, double lat0, double kx, double ky, double bm, const double *off, int32_t noff, double sample,
                     double *ob_out, double *g_out)
{
    int32_t r, o, longest = 2, *step, *ob;
    int clipped = 0;
    double *along;
    float *g;
    for (r = 0; r < n; r++) {
        const double want = D[r] / sample + 3 + (double)(first[r + 1] - first[r]);
        if (want > longest) longest = (int32_t)want;
    }
    along = (double *)malloc((size_t)longest * sizeof(double));   /* samples along one ray: distance, its step */
    step = (int32_t *)malloc((size_t)longest * sizeof(int32_t));
    ob = (int32_t *)malloc((size_t)longest * sizeof(int32_t));    /* highest per step */
    g = (float *)malloc((size_t)longest * sizeof(float));
    if (!along || !step || !ob || !g) { free(along); free(step); free(ob); free(g); return 2; }
    for (r = 0; r < n; r++) {
        const int32_t nb = (int32_t)(first[r + 1] - first[r]);
        const double want = D[r] / sample;
        const double dc = ux[r] / kx / a->dlon, dr = -uy[r] / ky / a->dlat, gc = ux[r] / kx / a->gstep, gr = -uy[r] / ky / a->gstep;
        int32_t nr = floor_int(want), p, k;
        if ((double)nr < want) nr++;
        nr++;
        for (p = 0; p < nr; p++) {
            along[p] = MIND(p * sample, D[r]);
            step[p] = (int32_t)(along[p] / bm);
            if (step[p] > nb - 1) step[p] = nb - 1;
        }
        for (k = 0; k < nb; k++) { ob[k] = INT32_MIN; g[k] = -1e30f; }
        for (o = 0; o < noff; o++) {
            const double s = off[o], lo = lon0 - s * uy[r] / kx, la = lat0 + s * ux[r] / ky;
            const double c0 = (lo - a->lon0) / a->dlon, r0 = (a->lat1 - la) / a->dlat;
            const double gc0 = (lo - a->glon0) / a->gstep, gr0 = (a->glat1 - la) / a->gstep;
            for (p = 0; p < nr; p++) {   /* obstacles */
                const double rr = along[p], cf = c0 + rr * dc, rf = r0 + rr * dr;
                int32_t i, j, v;
                if (cf > 0 && rf > 0 && cf < a->cols && rf < a->rows) {
                    i = (int32_t)rf; j = (int32_t)cf;
                    if (cf - j > NEAR_EDGE && cf - j < 1 - NEAR_EDGE && rf - i > NEAR_EDGE && rf - i < 1 - NEAR_EDGE) goto inside;
                }
                i = floor_int((a->lat1 - (lat0 + (rr * uy[r] + s * ux[r]) / ky)) / a->dlat);
                j = floor_int(((lon0 + (rr * ux[r] - s * uy[r]) / kx) - a->lon0) / a->dlon);
                if (i < 0 || j < 0 || i >= a->rows || j >= a->cols) continue;
            inside:
                v = ob_value(a, (int64_t)i * a->cols + j);
                if (v == a->nodata) continue;
                if (!a->wide && v == 32767) clipped = 1;
                if (v > ob[step[p]]) ob[step[p]] = v;
            }
            for (p = 0; p < nr; p++) {   /* ground */
                const double rr = along[p], cf = gc0 + rr * gc, rf = gr0 + rr * gr;
                int32_t i, j;
                float t;
                if (cf > 0 && rf > 0 && cf < a->gcols && rf < a->grows) {
                    i = (int32_t)rf; j = (int32_t)cf;
                    if (cf - j > NEAR_EDGE && cf - j < 1 - NEAR_EDGE && rf - i > NEAR_EDGE && rf - i < 1 - NEAR_EDGE) goto inside_g;
                }
                i = floor_int((a->glat1 - (lat0 + (rr * uy[r] + s * ux[r]) / ky)) / a->gstep);
                j = floor_int(((lon0 + (rr * ux[r] - s * uy[r]) / kx) - a->glon0) / a->gstep);
                if (i < 0 || j < 0 || i >= a->grows || j >= a->gcols) continue;
            inside_g:
                t = a->g[(int64_t)i * a->gcols + j];
                if (t > g[step[p]]) g[step[p]] = t;   /* not for NaN */
            }
        }
        for (k = 0; k < nb; k++) {   /* nothing read: not a number, as numpy */
            const uint64_t nan_bits = 0x7ff8000000000000ULL;
            if (ob[k] == INT32_MIN) memcpy(ob_out + first[r] + k, &nan_bits, 8); else ob_out[first[r] + k] = ob[k] / 10.0;
            if (g[k] == -1e30f) memcpy(g_out + first[r] + k, &nan_bits, 8); else g_out[first[r] + k] = g[k];
        }
    }
    free(along); free(step); free(ob); free(g);
    return clipped;
}

/* Sizes of City, Rays and Area: fast.py checks them against its own before the first call. */
API int32_t uf_size(int32_t which)
{
    return (int32_t)(which == 0 ? sizeof(City) : which == 1 ? sizeof(Rays) : sizeof(Area));
}
