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
 * Build: python3 lib/fast.py build
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if defined(__SSE2__) || defined(_M_X64) || defined(_M_IX86)
#include <emmintrin.h>
#define UF_SSE2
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
    const int32_t *xy;             /* vertices: lon, lat in 1e-7 degrees (rays.Edges) */
    const uint8_t *last;           /* 1 = the last vertex of its ring: the next one is the ring's first */
    const double *h;               /* height per building */
    const int32_t *box;            /* per building: x0, x1, y0, y1, 1e-7 degrees */
    const int32_t *bstart;         /* first vertex of each building */
    const int32_t *rank;           /* order of height: 0 = the tallest; equal heights, equal rank */
    const uint8_t *odd;            /* 1 = several rings, or an outline that crosses itself */
    const int32_t *cell_start, *cell_b;   /* buildings per grid cell (their box touches the cell) */
    double cx, cy;                 /* cell size, degrees */
    int32_t i_min, j_min, ni, nj;
    int32_t n, max_vertices;
} City;

#define DEG(v) ((double)(v) / 1e7)   /* exactly the database's number */

/* A building's vertices in metres from home (x east, y north). */
static void metres(const City *c, int32_t s, int32_t n, double lon0, double lat0, double kx, double ky, double *x, double *y)
{
    const int32_t *xy = c->xy + 2 * (int64_t)s;
    int32_t k = 0;
#ifdef UF_SSE2
    const __m128d unit = _mm_set1_pd(1e7), a0 = _mm_set1_pd(lon0), b0 = _mm_set1_pd(lat0), mx = _mm_set1_pd(kx), my = _mm_set1_pd(ky);
    for (; k + 1 < n; k += 2) {   /* two at a time, the same operations as below */
        const __m128i q = _mm_shuffle_epi32(_mm_loadu_si128((const __m128i *)(xy + 2 * k)), _MM_SHUFFLE(3, 1, 2, 0));
        _mm_storeu_pd(x + k, _mm_mul_pd(_mm_sub_pd(_mm_div_pd(_mm_cvtepi32_pd(q), unit), a0), mx));
        _mm_storeu_pd(y + k, _mm_mul_pd(_mm_sub_pd(_mm_div_pd(_mm_cvtepi32_pd(_mm_srli_si128(q, 8)), unit), b0), my));
    }
#endif
    for (; k < n; k++) { x[k] = (DEG(xy[2 * k]) - lon0) * kx; y[k] = (DEG(xy[2 * k + 1]) - lat0) * ky; }
}

/* Turned into a ray's frame: u along the ray, v to its side; lim: the limits of both. */
static void turn(const double *x, const double *y, int32_t n, double ux, double uy, double *u, double *v, double *lim)
{
    double umin = INF, umax = -INF, vmin = INF, vmax = -INF;
    int32_t k = 0;
#ifdef UF_SSE2
    const __m128d cx = _mm_set1_pd(ux), cy = _mm_set1_pd(uy);
    __m128d u0 = _mm_set1_pd(INF), u1 = _mm_set1_pd(-INF), v0 = u0, v1 = u1;
    double t[2];
    for (; k + 1 < n; k += 2) {
        const __m128d X = _mm_loadu_pd(x + k), Y = _mm_loadu_pd(y + k);
        const __m128d pu = _mm_add_pd(_mm_mul_pd(X, cx), _mm_mul_pd(Y, cy)), pv = _mm_sub_pd(_mm_mul_pd(Y, cx), _mm_mul_pd(X, cy));
        _mm_storeu_pd(u + k, pu); _mm_storeu_pd(v + k, pv);
        u0 = _mm_min_pd(u0, pu); u1 = _mm_max_pd(u1, pu); v0 = _mm_min_pd(v0, pv); v1 = _mm_max_pd(v1, pv);
    }
    _mm_storeu_pd(t, u0); umin = MIND(t[0], t[1]);
    _mm_storeu_pd(t, u1); umax = MAXD(t[0], t[1]);
    _mm_storeu_pd(t, v0); vmin = MIND(t[0], t[1]);
    _mm_storeu_pd(t, v1); vmax = MAXD(t[0], t[1]);
#endif
    for (; k < n; k++) {
        const double pu = x[k] * ux + y[k] * uy, pv = y[k] * ux - x[k] * uy;
        u[k] = pu; v[k] = pv;
        umin = MIND(umin, pu); umax = MAXD(umax, pu); vmin = MIND(vmin, pv); vmax = MAXD(vmax, pv);
    }
    lim[0] = umin; lim[1] = umax; lim[2] = vmin; lim[3] = vmax;
}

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
 * the ray. 0 when it does not overlap the strip. u, v: its vertices from turn(), lim: their limits. */
static int clip(const City *c, int32_t b, double D, double w, const double *u, const double *v, const double *lim,
                double *lo_out, double *hi_out)
{
    const int32_t n = c->bstart[b + 1] - c->bstart[b];
    const uint8_t *last = c->last + c->bstart[b];
    const double umin = lim[0], umax = lim[1], vmin = lim[2], vmax = lim[3];
    double lo = INF, hi = -INF;
    int hit = 0, in_near_low = 0, in_near_high = 0, in_far_low = 0, in_far_high = 0;
    int32_t k, ring = 0;           /* ring: the first vertex of the ring k is in */
#define NEXT(k2) const int32_t k2 = last[k] ? ring : k + 1; if (last[k]) ring = k + 1
    if (umax < -1e-6 || umin > D + 1e-6 || vmax < -w - 1e-6 || vmin > w + 1e-6) return 0;
    if (umin > 1e-6 && umax < D - 1e-6 && vmin > -w + 1e-6 && vmax < w - 1e-6) {   /* all of it inside */
        for (k = 0; k < n; k++) {
            NEXT(k2);
            const double a = u[k], q = a + (u[k2] - a);   /* as ax + 1 * dx below */
            if (a < lo) lo = a;
            if (q < lo) lo = q;
            if (a > hi) hi = a;
            if (q > hi) hi = q;
        }
        *lo_out = lo; *hi_out = hi;
        return hi > lo;
    }
    if (umin > 1e-6 && umax < D - 1e-6) {   /* clear of both ends: only the strip's two sides can cut it */
        for (k = 0; k < n; k++) {
            NEXT(k2);
            const double ax = u[k], ay = v[k], dx = u[k2] - ax, by = v[k2], dy = by - ay;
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
    for (k = 0; k < n; k++) {
        NEXT(k2);
        const double ax = u[k], ay = v[k], bx = u[k2], by = v[k2];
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

/* Grid cells (column, row) of four points at once: first + 0..3 steps of (dc, dr) from (c0, r0), in short numbers.
 * Bit k of the answer: point k is inside the grid and not near the edge of its cell, where rounding
 * could tell (edge); the others are for the exact way. */
#ifdef UF_SSE2
static int four_cells(float c0, float r0, float dc, float dr, int32_t first, float cols, float rows, float edge, int32_t *col, int32_t *row)
{
    const __m128 n = _mm_cvtepi32_ps(_mm_set_epi32(first + 3, first + 2, first + 1, first));
    const __m128 cf = _mm_add_ps(_mm_set1_ps(c0), _mm_mul_ps(n, _mm_set1_ps(dc))), rf = _mm_add_ps(_mm_set1_ps(r0), _mm_mul_ps(n, _mm_set1_ps(dr)));
    const __m128i j = _mm_cvttps_epi32(cf), i = _mm_cvttps_epi32(rf);
    const __m128 fc = _mm_sub_ps(cf, _mm_cvtepi32_ps(j)), fr = _mm_sub_ps(rf, _mm_cvtepi32_ps(i));
    const __m128 e0 = _mm_set1_ps(edge), e1 = _mm_set1_ps(1 - edge), one = _mm_set1_ps(1);
    const __m128 in = _mm_and_ps(_mm_and_ps(_mm_cmpgt_ps(cf, one), _mm_cmplt_ps(cf, _mm_set1_ps(cols - 1))),
                                 _mm_and_ps(_mm_cmpgt_ps(rf, one), _mm_cmplt_ps(rf, _mm_set1_ps(rows - 1))));
    const __m128 ok = _mm_and_ps(_mm_and_ps(_mm_cmpgt_ps(fc, e0), _mm_cmplt_ps(fc, e1)), _mm_and_ps(_mm_cmpgt_ps(fr, e0), _mm_cmplt_ps(fr, e1)));
    _mm_storeu_si128((__m128i *)col, j); _mm_storeu_si128((__m128i *)row, i);
    return _mm_movemask_ps(_mm_and_ps(in, ok));
}
#endif
static float cell_edge(int32_t cols, int32_t rows) { return (float)(1e-3 + 7e-7 * ((double)cols + rows)); }

/* Ground at one point of a ray's strip, rr metres along it; cf, rf: its column and row in the grid. */
static float ground_point(const Rays *q, double rr, double off, double gx, double gy, double cf, double rf)
{
    if (cf > 0 && rf > 0 && cf < q->cols && rf < q->rows) {
        const int32_t j = (int32_t)cf, i = (int32_t)rf;
        const double fc = cf - j, fr = rf - i;
        if (fc > NEAR_EDGE && fc < 1 - NEAR_EDGE && fr > NEAR_EDGE && fr < 1 - NEAR_EDGE) {
            const float t = q->grid[(int64_t)i * q->cols + j];
            return t == t ? t : -1e30f;
        }
    }
    { const double t = ground_exact(q, rr, off, gx, gy); return t > -1e299 ? (float)t : -1e30f; }
}

/* Ground per step, as analysis.local_ground_bins_many(): the highest of 5 points across the strip.
 * best: room for nb + 2 points. */
static void ground_steps(const Rays *q, int32_t r, int32_t nb, double *g, float *best)
{
    const double D = q->D[r], gx = q->ux[r], gy = q->uy[r], bm = q->bm, step = MIND(bm, 10.0);
    const double want = (D + step) / step;
    const int whole = bm == (double)(int32_t)bm && bm <= 10.0;
    const double dc = gx / q->kx / q->gstep, dr = -gy / q->ky / q->gstep;
    const float edge = cell_edge(q->cols, q->rows);
    int32_t nr = floor_int(want), p, k;
    int o;
    (void)edge;
    if ((double)nr < want) nr++;
    for (k = 0; k < nb; k++) g[k] = -INF;
    for (p = 0; p < nr; p++) best[p] = -1e30f;
    for (o = 0; o < 5; o++) {
        const double off = o == 4 ? q->w : -q->w + o * (2 * q->w / 4);
        const double c0 = ((q->lon0 - off * gy / q->kx) - q->glon0) / q->gstep;
        const double r0 = (q->glat1 - (q->lat0 + off * gx / q->ky)) / q->gstep;
        p = 0;
#ifdef UF_SSE2
        for (; p + 4 < nr; p += 4) {   /* four points at a time; the last one is at the ray's end: below */
            int32_t col[4], row[4], m;
            const int sure = four_cells((float)c0, (float)r0, (float)(dc * step), (float)(dr * step), p, (float)q->cols, (float)q->rows, edge, col, row);
            for (m = 0; m < 4; m++) {
                const int32_t k2 = p + m;
                const float t = sure >> m & 1 ? q->grid[(int64_t)row[m] * q->cols + col[m]]
                                              : ground_point(q, k2 * step, off, gx, gy, c0 + k2 * step * dc, r0 + k2 * step * dr);
                if (t > best[k2]) best[k2] = t;   /* not for NaN: no terrain data */
            }
        }
#endif
        for (; p < nr; p++) {
            const double rr = p == nr - 1 && D < p * step ? D : p * step;
            const float t = ground_point(q, rr, off, gx, gy, c0 + rr * dc, r0 + rr * dr);
            if (t > best[p]) best[p] = t;
        }
    }
    for (p = 0; p < nr; p++) {
        const double rr = p == nr - 1 && D < p * step ? D : p * step, t = best[p];
        int32_t a, b;
        if (best[p] == -1e30f) continue;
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
        if (t > g[a]) g[a] = t;
        if (t > g[b]) g[b] = t;
    }
}

static int32_t cover_exact(const Rays *q, double lon, double lat)
{
    const int64_t cx = (int64_t)floor_int(lon / q->cov_cell) - q->cov_x0;
    const int64_t cy = (int64_t)floor_int(lat / q->cov_cell) - q->cov_y0;
    if (cx < 0 || cy < 0 || cx >= q->cov_cols || cy >= q->cov_rows) return 0;
    return q->cov[cy * q->cov_cols + cx];
}

/* Neighbouring rays, their buildings found together: those near any of them, the tallest first. A building
 * then changes nothing where the steps it covers already have one (taller, as it came before): one look
 * at a row of bits. Most buildings a ray passes end there, uncut. */
typedef struct {
    int32_t n, room, giants;       /* giants: the first ones, over the suspect height */
    int32_t *b, *order, *at;       /* building; scratch; its vertices in x, y (-1: not worked out yet) */
    float *cx, *cy, *hx, *hy;      /* middle and half size of its box, metres from home */
    double *x, *y;                 /* vertices, metres from home */
    int64_t used, vroom;
} Bundle;

static int bundle_room(Bundle *g, int32_t n)
{
    const int32_t room = n + n / 2 + 1024;
    void *p;
    if (n <= g->room) return 1;
#define GROW(f, type) if (!(p = realloc(g->f, (size_t)room * sizeof(type)))) return 0; g->f = (type *)p
    GROW(b, int32_t); GROW(order, int32_t); GROW(at, int32_t);
    GROW(cx, float); GROW(cy, float); GROW(hx, float); GROW(hy, float);
#undef GROW
    g->room = room;
    return 1;
}
static void bundle_free(Bundle *g)
{
    free(g->b); free(g->order); free(g->at); free(g->cx); free(g->cy); free(g->hx); free(g->hy); free(g->x); free(g->y);
}

/* The buildings that can be within w metres of any ray up to far metres long whose direction differs
 * from (ux, uy) by at most turn radians (0.2 or less). 0 = out of memory. */
static int bundle_fill(Bundle *g, const Rays *q, double ux, double uy, double far_m, double w, double angle, int32_t *seen, int32_t mark)
{
    const City *c = &q->city;
    /* a point u along, v beside such a ray is at most angle * (1.03 u + 1.3 w) further to the side of this one */
    const double back = w * angle + 0.1, side0 = w + angle * 1.3 * w + 0.1, slope = 1.03 * angle;
    const double ends[2] = { -back, far_m + back };
    double corner[8], ymin = INF, ymax = -INF;
    int32_t row, row1, i, n = 0, shift, top = 0;
    for (i = 0; i < 4; i++) {
        const double a = ends[i == 1 || i == 2], s = (i < 2 ? -1 : 1) * (side0 + slope * MAXD(a, 0));
        corner[2 * i] = (q->lon0 + (a * ux - s * uy) / q->kx) / c->cx - c->i_min;
        corner[2 * i + 1] = (q->lat0 + (a * uy + s * ux) / q->ky) / c->cy - c->j_min;
        ymin = MIND(ymin, corner[2 * i + 1]); ymax = MAXD(ymax, corner[2 * i + 1]);
    }
    row = floor_int(ymin - 1e-6); row1 = floor_int(ymax + 1e-6);
    if (row < 0) row = 0;
    if (row1 > c->nj - 1) row1 = c->nj - 1;
    for (; row <= row1; row++) {
        const int32_t *p, *end;
        int32_t a, b;
        if (!row_cells(corner, row, c->ni, &a, &b)) continue;
        p = c->cell_b + c->cell_start[(int64_t)row * c->ni + a]; end = c->cell_b + c->cell_start[(int64_t)row * c->ni + b + 1];
        if (!bundle_room(g, n + (int32_t)(end - p))) return 0;
        for (; p < end; p++) {
            const int32_t bl = *p, *bx = c->box + 4 * (int64_t)bl;
            double mx, my, hx, hy, cu, cv, eu, ev;
            if (seen[bl] == mark) continue;
            seen[bl] = mark;
            mx = (((double)bx[0] + bx[1]) * 0.5e-7 - q->lon0) * q->kx; hx = ((double)bx[1] - bx[0]) * 0.5e-7 * q->kx;
            my = (((double)bx[2] + bx[3]) * 0.5e-7 - q->lat0) * q->ky; hy = ((double)bx[3] - bx[2]) * 0.5e-7 * q->ky;
            cu = mx * ux + my * uy; eu = hx * dabs(ux) + hy * dabs(uy);
            cv = dabs(my * ux - mx * uy); ev = hy * dabs(ux) + hx * dabs(uy);
            if (cu + eu < -back || cu - eu > far_m + back || cv - ev > side0 + slope * MAXD(cu + eu, 0)) continue;
            g->b[n] = bl; top |= c->rank[bl];
            n++;
        }
    }
    for (shift = 0; shift == 0 || top >> shift; shift += 8) {   /* sorted by rank, 8 bits at a time */
        int32_t count[257] = { 0 }, *t;
        if (shift >= 32) break;
        for (i = 0; i < n; i++) count[((c->rank[g->b[i]] >> shift) & 255) + 1]++;
        for (i = 0; i < 256; i++) count[i + 1] += count[i];
        for (i = 0; i < n; i++) g->order[count[(c->rank[g->b[i]] >> shift) & 255]++] = g->b[i];
        t = g->b; g->b = g->order; g->order = t;
    }
    for (i = 0; i < n; i++) {
        const int32_t *bx = c->box + 4 * (int64_t)g->b[i];
        g->cx[i] = (float)((((double)bx[0] + bx[1]) * 0.5e-7 - q->lon0) * q->kx); g->hx[i] = (float)(((double)bx[1] - bx[0]) * 0.5e-7 * q->kx);
        g->cy[i] = (float)((((double)bx[2] + bx[3]) * 0.5e-7 - q->lat0) * q->ky); g->hy[i] = (float)(((double)bx[3] - bx[2]) * 0.5e-7 * q->ky);
        g->at[i] = -1;
    }
    for (g->giants = 0; g->giants < n && c->h[g->b[g->giants]] > q->suspect; ) g->giants++;
    g->n = n; g->used = 0;
    return 1;
}

/* Steps k0..k1 of the bits: are all of them set? (8 more bytes than the steps need may be read.) */
static int all_set(const uint8_t *bits, int32_t k0, int32_t k1)
{
    for (;;) {
        const int32_t n = k1 - k0 + 1;
        uint64_t v;
        memcpy(&v, bits + (k0 >> 3), 8);
        v = ~(v >> (k0 & 7));
        if (n <= 56) return (v & (((uint64_t)1 << n) - 1)) == 0;
        if (v & (((uint64_t)1 << 56) - 1)) return 0;
        k0 += 56;
    }
}

/* One ray of the bundle: the tallest building per step in cm (-INF: none). u, v: room for a building's
 * vertices; bits: for the steps. 0 = out of memory. */
static int bundle_ray(Bundle *g, const Rays *q, int32_t r, int32_t nb, double *cm, uint8_t *bits, double *u, double *v)
{
    const City *c = &q->city;
    const double ux = q->ux[r], uy = q->uy[r], D = q->D[r], w = q->w, bm = q->bm;
    const float fx = (float)ux, fy = (float)uy, ax = fx < 0 ? -fx : fx, ay = fy < 0 ? -fy : fy, fD = (float)D + 0.1f;
    const float fw = (float)w + 0.1f;       /* 10 cm more: these are rounded, up to 4 mm in 50 km */
    const double per = 1 / bm;
    const float fper = (float)per, flast = (float)(nb - 1);
    const int32_t last = nb - 1;
    int32_t i, j, k;
    memset(bits, 0, (size_t)(last >> 3) + 9);
    for (i = 0; i < g->n; i += 4) {
        int32_t from[4], to[4];        /* the steps each can cover, 10 cm more on both sides */
        int pass = 0;
#ifdef UF_SSE2
        if (i + 4 <= g->n) {
            const __m128 X = _mm_loadu_ps(g->cx + i), Y = _mm_loadu_ps(g->cy + i), HX = _mm_loadu_ps(g->hx + i), HY = _mm_loadu_ps(g->hy + i);
            const __m128 ux4 = _mm_set1_ps(fx), uy4 = _mm_set1_ps(fy), ax4 = _mm_set1_ps(ax), ay4 = _mm_set1_ps(ay);
            const __m128 U = _mm_add_ps(_mm_mul_ps(X, ux4), _mm_mul_ps(Y, uy4));
            const __m128 V = _mm_sub_ps(_mm_mul_ps(Y, ux4), _mm_mul_ps(X, uy4));
            const __m128 EV = _mm_add_ps(_mm_add_ps(_mm_mul_ps(HY, ax4), _mm_mul_ps(HX, ay4)), _mm_set1_ps(fw));
            __m128 EU = _mm_add_ps(_mm_mul_ps(HX, ax4), _mm_mul_ps(HY, ay4)), ok = _mm_and_ps(_mm_cmple_ps(V, EV), _mm_cmpge_ps(_mm_add_ps(V, EV), _mm_setzero_ps()));
            ok = _mm_and_ps(ok, _mm_and_ps(_mm_cmpge_ps(_mm_add_ps(U, EU), _mm_set1_ps(-0.1f)), _mm_cmple_ps(_mm_sub_ps(U, EU), _mm_set1_ps(fD))));
            pass = _mm_movemask_ps(ok);
            if (!pass) continue;
            EU = _mm_add_ps(EU, _mm_set1_ps(0.1f));
            _mm_storeu_si128((__m128i *)from, _mm_cvttps_epi32(_mm_min_ps(_mm_mul_ps(_mm_max_ps(_mm_sub_ps(U, EU), _mm_setzero_ps()), _mm_set1_ps(fper)), _mm_set1_ps(flast))));
            _mm_storeu_si128((__m128i *)to, _mm_cvttps_epi32(_mm_min_ps(_mm_mul_ps(_mm_max_ps(_mm_add_ps(U, EU), _mm_setzero_ps()), _mm_set1_ps(fper)), _mm_set1_ps(flast))));
        } else
#endif
        for (j = 0; j < 4 && i + j < g->n; j++) {
            const float X = g->cx[i + j], Y = g->cy[i + j], HX = g->hx[i + j], HY = g->hy[i + j];
            const float V = Y * fx - X * fy, EV = HY * ax + HX * ay + fw, U = X * fx + Y * fy, EU = HX * ax + HY * ay + 0.1f;
            const float a = MAXD(U - EU, 0) * fper, b = MAXD(U + EU, 0) * fper;
            from[j] = (int32_t)MIND(a, flast); to[j] = (int32_t)MIND(b, flast);
            if (V <= EV && V >= -EV && U + EU >= 0 && U - EU <= fD) pass |= 1 << j;
        }
        for (j = 0; pass; j++, pass >>= 1) {
            const int32_t e = i + j;
            double lo, hi, lim[4], h;
            int32_t k0, k1, bl, s, m;
            int tall;
            if (!(pass & 1) || (e >= g->giants && all_set(bits, from[j], to[j]))) continue;
            bl = g->b[e]; s = c->bstart[bl]; m = c->bstart[bl + 1] - s; h = c->h[bl];
            tall = e < g->giants && h > q->tallest[r];
            if (e < g->giants && !tall && all_set(bits, from[j], to[j])) continue;
            if (g->at[e] < 0) {
                if (g->used + m > g->vroom) {
                    const int64_t room = (g->used + m) * 2 + 4096;
                    void *p;
                    if (!(p = realloc(g->x, (size_t)room * sizeof(double)))) return 0;
                    g->x = (double *)p;
                    if (!(p = realloc(g->y, (size_t)room * sizeof(double)))) return 0;
                    g->y = (double *)p;
                    g->vroom = room;
                }
                metres(c, s, m, q->lon0, q->lat0, q->kx, q->ky, g->x + g->used, g->y + g->used);
                g->at[e] = (int32_t)g->used;
                g->used += m;
            }
            turn(g->x + g->at[e], g->y + g->at[e], m, ux, uy, u, v, lim);
            if (!tall) {   /* the same with its real limits (1 mm more) */
                k0 = lim[0] > 2e-3 ? (int32_t)((lim[0] - 1e-3) * per) : 0; k1 = lim[1] > 0 ? (int32_t)((lim[1] + 1e-3) * per) : 0;
                if (k0 > last) k0 = last;
                if (k1 > last) k1 = last;
                if (all_set(bits, k0, k1)) continue;
            }
            lo = lim[0] / bm; hi = lim[1] / bm;
            if (!c->odd[bl] && lim[2] > -w + 1e-6 && lim[3] < w - 1e-6 && lim[0] > 1e-6 && lim[1] < D - 1e-6
                && lo - (k0 = (int32_t)lo) > 1e-6 && lo - k0 < 1 - 1e-6 && hi - (k1 = (int32_t)hi) > 1e-6 && hi - k1 < 1 - 1e-6) {
                /* all of it inside the strip, its ends not on the line between two steps: nothing to cut */
            } else {
                if (!clip(c, bl, D, w, u, v, lim, &lo, &hi)) continue;
                lo = MAXD(lo, 0.0); hi = MIND(hi, D);
                k0 = (int32_t)(lo / bm);
                { const double f = hi / bm - 1e-9; k1 = floor_int(f); if ((double)k1 < f) k1++; k1--; }
            }
            if (tall) q->tallest[r] = h;
            if (k0 > last) k0 = last;
            if (k1 < k0) k1 = k0;
            if (k1 > last) k1 = last;
            for (k = k0; k <= k1; k++)
                if (!(bits[k >> 3] >> (k & 7) & 1)) { cm[k] = h; bits[k >> 3] |= (uint8_t)(1 << (k & 7)); }
        }
    }
    return 1;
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
    int32_t *seen = NULL, *dm = NULL, next = 0;
    int answer = 0;
    double *u = NULL, *cm = NULL, *gbuf = NULL;
    float *points = NULL;
    uint8_t *bits = NULL;
    Bundle near_rays;
    memset(&near_rays, 0, sizeof near_rays);
    for (r = 0; r < q->n; r++) { const int32_t nb = (int32_t)(q->first[r + 1] - q->first[r]); if (nb > longest) longest = nb; }
    for (t = 0; t < 3; t++) q->total[t] = 0;
    dm = (int32_t *)malloc((size_t)longest * 3 * sizeof(int32_t));
    cm = (double *)malloc((size_t)longest * sizeof(double));
    gbuf = (double *)malloc((size_t)longest * sizeof(double));
    for (r = 0, t = 0; r < q->n; r++) t = MAXD(t, (int32_t)(q->D[r] / MIND(q->bm, 10.0)));
    points = (float *)malloc(((size_t)t + 4) * sizeof(float));
    if (q->has_city) {
        seen = (int32_t *)calloc((size_t)c->n + 1, sizeof(int32_t));
        u = (double *)malloc((size_t)(c->max_vertices + 1) * 2 * sizeof(double));
        bits = (uint8_t *)malloc((size_t)(longest >> 3) + 24);
    }
    if (!dm || !cm || !gbuf || !points || (q->has_city && (!seen || !u || !bits))) { free(points); free(dm); free(cm); free(gbuf); free(seen); free(u); free(bits); return 1; }
    for (r = 0; r < q->n; r++) {
        const int32_t nb = (int32_t)(q->first[r + 1] - q->first[r]);
        const double *g = gbuf, *ob = NULL;
        int32_t *city_dm = dm, *ob_dm = dm + longest, *max_dm = dm + 2 * (size_t)longest;
        int same_ob = 1, same_max = 1;
        for (k = 0; k < nb; k++) cm[k] = -INF;
        q->tallest[r] = 0;
        if (q->has_city) {
            if (r == next) {       /* the next bundle: rays in nearly the same direction (20 m apart at the end, at most) */
                double ux = q->ux[r], uy = q->uy[r], far_m = q->D[r], angle = 0;
                for (next = r + 1; next < q->n && next - r < 64; next++) {
                    const double dx = q->ux[next] - ux, dy = q->uy[next] - uy, a = root(dx * dx + dy * dy) * 1.01;
                    const double f = MAXD(far_m, q->D[next]), widest = MAXD(angle, a);
                    if (widest > 0.15 || widest * f > 20) break;
                    angle = widest; far_m = f;
                }
                if (!bundle_fill(&near_rays, q, ux, uy, far_m, w, angle + 1e-6, seen, r + 1)) { answer = 1; break; }
            }
            if (!bundle_ray(&near_rays, q, r, nb, cm, bits, u, u + c->max_vertices + 1)) { answer = 1; break; }
        }
        if (q->gin) { g = q->gin + q->first[r]; ob = q->obin + q->first[r]; }
        else ground_steps(q, r, nb, gbuf, points);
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
    free(points); free(dm); free(cm); free(gbuf); free(seen); free(u); free(bits);
    bundle_free(&near_rays);
    return answer ? answer : fits ? 0 : 2;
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
    const int32_t *xy = c->xy;
    double d2 = INF;
    int ring = 0;
    int32_t e, k, first = c->bstart[bl];
    for (e = c->bstart[bl]; e < c->bstart[bl + 1] && d2 > enough; e++) {
        const int32_t e2 = c->last[e] ? first : e + 1;
        const double ax = (DEG(xy[2 * (int64_t)e]) - lon0) * kx, ay = (DEG(xy[2 * (int64_t)e + 1]) - lat0) * ky;
        const double ex = (DEG(xy[2 * (int64_t)e2]) - lon0) * kx, ey = (DEG(xy[2 * (int64_t)e2 + 1]) - lat0) * ky;
        if (m == 1) d2 = MIND(d2, seg_point2(lx[0], ly[0], ax, ay, ex, ey));
        for (k = 0; k + 1 < m; k++) { const double t = seg_seg2(ax, ay, ex, ey, lx[k], ly[k], lx[k + 1], ly[k + 1]); if (t < d2) d2 = t; }
        if ((ay > ly[0]) != (ey > ly[0]) && ax + (ly[0] - ay) * (ex - ax) / (ey - ay) > lx[0]) ring ^= 1;
        if (c->last[e]) { if (ring) return 0; ring = 0; first = e + 1; }   /* this ring is complete */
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
                const int32_t *bx = c->box + 4 * (int64_t)bl;
                const double h = c->h[bl], sure2 = sure_w * sure_w, far2 = far_w * far_w;
                double d2;
                if (seen[bl] == i + 1) continue;
                seen[bl] = i + 1;
                if (h <= best[i] && !(h > suspect && h > big[i])) continue;
                if (DEG(bx[0]) > x1 || DEG(bx[1]) < x0 || DEG(bx[2]) > y1 || DEG(bx[3]) < y0) continue;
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
    int32_t base;                  /* added to every obstacle (high mountains in int16), 0 = none */
} Area;

static int32_t ob_value(const Area *a, int64_t k)
{
    const int32_t v = a->wide ? ((const int32_t *)a->ob)[k] : ((const int16_t *)a->ob)[k];
    return v == a->nodata ? v : v + a->base;
}

/* A clipped height of an area downloaded before 0.578 (they had no base). */
static int old_clip(const Area *a, int32_t v) { return v == 32767 && !a->wide && !a->base; }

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
            const float edge = cell_edge(a->cols, a->rows), gedge = cell_edge(a->gcols, a->grows);
            for (p = 0; p < nr; ) {   /* obstacles */
                int32_t col[4], row[4], m = 1, sure = 0, q;
#ifdef UF_SSE2
                if (p + 4 < nr) {     /* the last sample is at the ray's end */
                    sure = four_cells((float)c0, (float)r0, (float)(dc * sample), (float)(dr * sample), p, (float)a->cols, (float)a->rows, edge, col, row);
                    m = 4;
                }
#endif
                for (q = 0; q < m; q++) {
                    const int32_t at = step[p + q];
                    int32_t v;
                    if (!(sure >> q & 1)) {
                        const double rr = along[p + q];
                        row[q] = floor_int((a->lat1 - (lat0 + (rr * uy[r] + s * ux[r]) / ky)) / a->dlat);
                        col[q] = floor_int(((lon0 + (rr * ux[r] - s * uy[r]) / kx) - a->lon0) / a->dlon);
                        if (row[q] < 0 || col[q] < 0 || row[q] >= a->rows || col[q] >= a->cols) continue;
                    }
                    v = ob_value(a, (int64_t)row[q] * a->cols + col[q]);
                    if (v <= ob[at] || v == a->nodata) continue;
                    if (old_clip(a, v)) clipped = 1;
                    ob[at] = v;
                }
                p += m;
            }
            for (p = 0; p < nr; ) {   /* ground */
                int32_t col[4], row[4], m = 1, sure = 0, q;
#ifdef UF_SSE2
                if (p + 4 < nr) {
                    sure = four_cells((float)gc0, (float)gr0, (float)(gc * sample), (float)(gr * sample), p, (float)a->gcols, (float)a->grows, gedge, col, row);
                    m = 4;
                }
#endif
                for (q = 0; q < m; q++) {
                    const int32_t at = step[p + q];
                    float t;
                    if (!(sure >> q & 1)) {
                        const double rr = along[p + q];
                        row[q] = floor_int((a->glat1 - (lat0 + (rr * uy[r] + s * ux[r]) / ky)) / a->gstep);
                        col[q] = floor_int(((lon0 + (rr * ux[r] - s * uy[r]) / kx) - a->glon0) / a->gstep);
                        if (row[q] < 0 || col[q] < 0 || row[q] >= a->grows || col[q] >= a->gcols) continue;
                    }
                    t = a->g[(int64_t)row[q] * a->gcols + col[q]];
                    if (t > g[at]) g[at] = t;   /* not for NaN */
                }
                p += m;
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

/* areas.route() for the route samples in one area: the highest obstacle and ground within a circle moved
 * along each sample's strip (n_wide offsets, degrees), and the highest obstacle in a small one (n_line).
 * strip, first: as uf_strips(). Out: -1e300 where nothing was read. 1 = a clipped height of an old area. */
API int uf_area_route(const Area *a, int32_t n, const double *strip, const int32_t *first, double kx, double ky, double sample,
                      int32_t n_wide, const double *wide_x, const double *wide_y, int32_t n_line, const double *line_x, const double *line_y,
                      double *ob_out, double *g_out, double *line_out)
{
    int32_t i, s, k, o;
    int clipped = 0;
    for (i = 0; i < n; i++) {
        const double *p = strip + 2 * (int64_t)first[i];
        const int32_t m = first[i + 1] - first[i];
        int32_t ob = INT32_MIN, line = INT32_MIN;
        float g = -1e30f;
        for (s = 0; s < (m > 1 ? m - 1 : 1); s++) {   /* pieces of the strip, points along each every sample metres or less */
            const double ax = p[2 * s], ay = p[2 * s + 1], dx = m > 1 ? p[2 * s + 2] - ax : 0, dy = m > 1 ? p[2 * s + 3] - ay : 0;
            const double want = root((dx * kx) * (dx * kx) + (dy * ky) * (dy * ky)) / sample;
            int32_t count = m > 1 ? floor_int(want) : 0;
            if (m > 1) { if ((double)count < want) count++; count++; if (count < 2) count = 2; } else count = 1;
            for (k = 0; k < count; k++) {
                const double t = k && k == count - 1 ? 1.0 : k * (count > 1 ? 1.0 / (count - 1) : 0), x = ax + dx * t, y = ay + dy * t;
                for (o = 0; o < n_wide; o++) {
                    const double lon = x + wide_x[o], lat = y + wide_y[o];
                    const int32_t i1 = floor_int((a->lat1 - lat) / a->dlat), j1 = floor_int((lon - a->lon0) / a->dlon);
                    const int32_t i2 = floor_int((a->glat1 - lat) / a->gstep), j2 = floor_int((lon - a->glon0) / a->gstep);
                    if (i1 >= 0 && j1 >= 0 && i1 < a->rows && j1 < a->cols) {
                        const int32_t v = ob_value(a, (int64_t)i1 * a->cols + j1);
                        if (old_clip(a, v)) clipped = 1;
                        if (v > ob && v != a->nodata) ob = v;
                    }
                    if (i2 >= 0 && j2 >= 0 && i2 < a->grows && j2 < a->gcols) {
                        const float v = a->g[(int64_t)i2 * a->gcols + j2];
                        if (v > g) g = v;
                    }
                }
                for (o = 0; o < n_line; o++) {
                    const int32_t i1 = floor_int((a->lat1 - (y + line_y[o])) / a->dlat), j1 = floor_int(((x + line_x[o]) - a->lon0) / a->dlon);
                    if (i1 >= 0 && j1 >= 0 && i1 < a->rows && j1 < a->cols) {
                        const int32_t v = ob_value(a, (int64_t)i1 * a->cols + j1);
                        if (v > line && v != a->nodata) line = v;
                    }
                }
            }
        }
        ob_out[i] = ob == INT32_MIN ? -INF : ob / 10.0; line_out[i] = line == INT32_MIN ? -INF : line / 10.0;
        g_out[i] = g == -1e30f ? -INF : (double)g;
    }
    return clipped;
}

/* ------------------------------------------------------------------ building outlines (outlines.py) */
/* A decimal number at *at, as Python's float() reads it (or one unit in its last place beside). 0: none there. */
static int number(const char **at, const char *end, double *out)
{
    static const double ten[] = {1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16,
                                 1e17, 1e18, 1e19, 1e20, 1e21, 1e22};
    const char *p = *at;
    int64_t m = 0;
    int32_t digits = 0, scale = 0, any = 0, neg = 0;
    double v;
    if (p < end && (*p == '-' || *p == '+')) neg = *p++ == '-';
    for (; p < end && *p >= '0' && *p <= '9'; p++) {
        any = 1;
        if (digits < 18) { m = m * 10 + (*p - '0'); digits += m > 0; } else scale--;
    }
    if (p < end && *p == '.')
        for (p++; p < end && *p >= '0' && *p <= '9'; p++) {
            any = 1;
            if (digits < 18) { m = m * 10 + (*p - '0'); digits += m > 0; scale++; }
        }
    if (!any) return 0;
    if (p < end && (*p == 'e' || *p == 'E')) {   /* 5.1e-05: places next to the equator or Greenwich */
        const char *q = p + 1;
        int32_t x = 0, down = 0;
        if (q < end && (*q == '-' || *q == '+')) down = *q++ == '-';
        if (q < end && *q >= '0' && *q <= '9') {
            for (; q < end && *q >= '0' && *q <= '9'; q++) if (x < 1000) x = x * 10 + (*q - '0');
            scale += down ? x : -x;
            p = q;
        }
    }
    v = (double)m;
    for (; scale > 22 && v > 0; scale -= 22) v /= 1e22;
    if (scale > 0 && scale <= 22) v /= ten[scale];
    else if (scale < 0) v *= scale >= -22 ? ten[-scale] : INF;
    *out = neg ? -v : v;
    *at = p;
    return 1;
}

/* The rings of "POLYGON((x y, x y, ...), (hole))" or "MULTIPOLYGON(((...)), ((...)))" between p and end: the
 * outer ones, at least 3 points each. How many (0: none, or not readable); *points grows. */
static int32_t wkt(const char *p, const char *end, int32_t *xy, int64_t *points, int32_t *ring)
{
    int32_t base = 0, depth = 0, nth = 0, found = 0;
    const char *q;
    p = (const char *)memchr(p, '(', (size_t)(end - p));
    if (!p) return 0;
    for (q = p; q < end && (*q == '(' || *q == ' '); q++) base += *q == '(';   /* 2, or 3 with several parts */
    if (base < 2 || base > 3) return 0;
    while (p < end) {
        if (*p == ')') { p++; if (--depth <= 0) return found; continue; }
        if (*p != '(') { p++; continue; }
        p++;
        if (++depth == base - 1) nth = 0;        /* a part: its first ring is the outline, the others are holes */
        if (depth == base) {
            const int64_t first = *points;
            for (;;) {
                double x, y, z;
                while (p < end && *p == ' ') p++;
                if (!number(&p, end, &x)) return 0;
                while (p < end && *p == ' ') p++;
                if (!number(&p, end, &y)) return 0;
                while (p < end && *p == ' ') p++;
                while (number(&p, end, &z)) while (p < end && *p == ' ') p++;
                if (!(x >= -180 && x <= 180 && y >= -90 && y <= 90)) return 0;
                xy[2 * *points] = near_int(x * 1e7); xy[2 * *points + 1] = near_int(y * 1e7);
                ++*points;
                if (p < end && *p == ',') { p++; continue; }
                if (p < end && *p == ')') break;
                return 0;
            }
            if (nth++ == 0 && *points - first >= 3) ring[found++] = (int32_t)(*points - first);
            else *points = first;
        } else if (depth > base) return 0;
    }
    return 0;
}

/* Whole lines of Google's Open Buildings files (latitude,longitude,area,confidence,"POLYGON((...))",code): the
 * outlines whose centre is in the box w..e, s..n. xy: their points, 1e-7 degrees (room: a pair per 4 bytes of
 * text), ring: points per ring, rings: rings per outline (room for both: one per 8 bytes).
 * count: lines, outlines, rings, points, lines that could not be read. */
API void uf_outline_rows(const char *text, int64_t len, double w, double s, double e, double n,
                         int32_t *xy, int32_t *ring, int32_t *rings, int64_t *count)
{
    const char *p = text, *const stop = text + len;
    int64_t lines = 0, found = 0, nr = 0, points = 0, bad = 0;
    while (p < stop) {
        const char *q = p, *end = (const char *)memchr(p, '\n', (size_t)(stop - p));
        double lat, lon;
        if (!end) end = stop;
        p = end + 1;
        if (q == end || *q == '\r') continue;   /* an empty line */
        lines++;
        if (!number(&q, end, &lat) || q == end || *q++ != ',' || !number(&q, end, &lon)) { bad++; continue; }
        if (lon >= w && lon <= e && lat >= s && lat <= n) {
            const int64_t before = points;
            const int32_t got = wkt(q, end, xy, &points, ring + nr);
            if (got) { rings[found++] = got; nr += got; } else { points = before; bad++; }
        }
    }
    count[0] = lines; count[1] = found; count[2] = nr; count[3] = points; count[4] = bad;
}

static int by_value(const void *a, const void *b)
{
    const double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* The points of the half-size grid that one ring covers, its edge too, marked in mask (cols wide, its first
 * point at c0, r0). v: the ring's corners (column, row); xs: room for 2 numbers per corner. The rule of Pillow's
 * polygon(), as outlines.covered(): along each row from crossing to crossing, rounded inwards. */
static void mark(const int32_t *v, int32_t n, uint8_t *mask, int32_t cols, int32_t c0, int32_t r0, double *xs)
{
    int32_t i, top = v[1], low = v[1], y;
    for (i = 1; i < n; i++) { if (v[2 * i + 1] < top) top = v[2 * i + 1]; if (v[2 * i + 1] > low) low = v[2 * i + 1]; }
    for (y = top; y <= low; y++) {
        uint8_t *row = mask + (int64_t)(y - r0) * cols;   /* its first point is column c0 */
        int32_t m = 0, k;
        for (i = 0; i < n; i++) {
            const int32_t *a = v + 2 * i, *b = i + 1 < n ? a + 2 : v;
            const int32_t y0 = MIND(a[1], b[1]), y1 = MAXD(a[1], b[1]);
            if (y < y0 || y > y1) continue;
            if (y0 == y1) {
                const int32_t x0 = MIND(a[0], b[0]), x1 = MAXD(a[0], b[0]);
                memset(row + (x0 - c0), 1, (size_t)(x1 - x0) + 1);
                continue;
            }
            xs[m++] = a[0] + (y - a[1]) * ((double)(b[0] - a[0]) / (b[1] - a[1]));
            if (y == y1 && y < low) { xs[m] = xs[m - 1]; m++; }
        }
        if (m == 2) { if (xs[0] > xs[1]) { const double t = xs[0]; xs[0] = xs[1]; xs[1] = t; } }
        else if (m > 2) qsort(xs, (size_t)m, sizeof(double), by_value);
        for (k = 0; k + 1 < m; k += 2) {
            const int32_t x0 = floor_int(xs[k] + 0.5), x1 = -floor_int(0.5 - xs[k + 1]);
            if (x1 >= x0) memset(row + (x0 - c0), 1, (size_t)(x1 - x0) + 1);
        }
    }
}

static int by_int(const void *a, const void *b)
{
    const int32_t x = *(const int32_t *)a, y = *(const int32_t *)b;
    return (x > y) - (x < y);
}

/* The 4 bytes at the end of a zlib stream (RFC 1950). */
static uint32_t adler(const uint8_t *p, int64_t n)
{
    uint32_t a = 1, b = 0;
    while (n > 0) {
        int64_t k = n < 5552 ? n : 5552;
        n -= k;
        while (k--) { a += *p++; b += a; }
        a %= 65521; b %= 65521;
    }
    return b << 16 | a;
}

/* What table b keeps of an outline: rings, where each starts, points (pairs of 4 bytes), as a zlib stream of blocks that
 * are not compressed (packing them saves a tenth and takes longer than all the rest). data: scratch.
 * Returns its bytes, 0 = out of memory. Room: 32, 4 per ring, 9 per point. */
static int32_t blob(uint8_t *out, int32_t nr, const int32_t *sizes, const int32_t *xy, int64_t points, uint8_t **data, int64_t *room)
{
    const int64_t body = 4 * (1 + (int64_t)nr) + 8 * points;
    uint8_t *o = out;
    int32_t start = 0, r;
    int64_t left = body, done = 0;
    uint32_t sum;
    if (body > *room) {
        free(*data);
        *room = 2 * body;
        *data = (uint8_t *)malloc((size_t)*room);
        if (!*data) return 0;
    }
    memcpy(*data, &nr, 4);
    for (r = 0; r < nr; start += sizes[r++]) memcpy(*data + 4 + 4 * r, &start, 4);
    memcpy(*data + 4 + 4 * nr, xy, (size_t)(8 * points));
    sum = adler(*data, body);
    *o++ = 0x78; *o++ = 0x01;
    do {
        const uint32_t some = left > 65535 ? 65535 : (uint32_t)left;
        left -= some;
        *o++ = left == 0;
        *o++ = (uint8_t)some; *o++ = (uint8_t)(some >> 8); *o++ = (uint8_t)~some; *o++ = (uint8_t)(~some >> 8);
        memcpy(o, *data + done, some);
        o += some; done += some;
    } while (left);
    *o++ = (uint8_t)(sum >> 24); *o++ = (uint8_t)(sum >> 16); *o++ = (uint8_t)(sum >> 8); *o++ = (uint8_t)sum;
    return (int32_t)(o - out);
}

/* Outlines as uf_outline_rows() gives them, made ready for the area's file (outlines.make()): height: the roof of
 * each in decimetres above sea level, the value that `part` of the area's pixels inside it do not exceed; box:
 * min and max lon, min and max lat; size, out: what table b keeps (a zlib stream, not compressed). Size 0 = left
 * out: its middle is not in w..e, s..n (east and north not included), or the area has no height there.
 * Returns the bytes in out (room: 32 per outline, 4 per ring, 9 per point), -1 = out of memory, -2 = a clipped height
 * of an old area. */
API int64_t uf_outline_make(const Area *a, double w, double s, double e, double n, double part, int32_t count,
                            const int32_t *rings, const int32_t *ring, const int32_t *xy,
                            int32_t *height, int32_t *box, int32_t *size, uint8_t *out)
{
    const double d2 = a->dlon / 2, e2 = a->dlat / 2;
    int64_t used = 0, mask_room = 4096, v_room = 256, body_room = 4096, answer = -1;
    uint8_t *mask = (uint8_t *)malloc((size_t)mask_room);
    int32_t *values = (int32_t *)malloc((size_t)mask_room * sizeof(int32_t)), *v = (int32_t *)malloc((size_t)v_room * 2 * sizeof(int32_t));
    double *xs = (double *)malloc((size_t)v_room * 2 * sizeof(double));
    uint8_t *data = (uint8_t *)malloc((size_t)body_room);
    int32_t i, r, k, row, col;
    if (!mask || !values || !v || !xs || !data) goto end;
    for (i = 0; i < count; i++) {
        const int32_t nr = rings[i], *mine = xy, *sizes = ring;   /* this outline's points, and points per ring */
        int32_t *bx = box + 4 * (int64_t)i, c0, c1, r0, r1, m = 0;
        int64_t points = 0, at, cells;
        double lon, lat;
        size[i] = 0;
        height[i] = 0;
        for (r = 0; r < nr; r++) points += ring[r];
        bx[0] = bx[2] = INT32_MAX; bx[1] = bx[3] = INT32_MIN;
        for (at = 0; at < points; at++) {
            const int32_t x = xy[2 * at], y = xy[2 * at + 1];
            if (x < bx[0]) bx[0] = x;
            if (x > bx[1]) bx[1] = x;
            if (y < bx[2]) bx[2] = y;
            if (y > bx[3]) bx[3] = y;
        }
        xy += 2 * points; ring += nr;
        lon = ((double)bx[0] + bx[1]) / 2e7; lat = ((double)bx[2] + bx[3]) / 2e7;
        if (!points || !(lon >= w && lon < e && lat >= s && lat < n)) continue;
        if (points > v_room) {
            free(v); free(xs);
            v_room = 2 * points;
            v = (int32_t *)malloc((size_t)v_room * 2 * sizeof(int32_t)); xs = (double *)malloc((size_t)v_room * 2 * sizeof(double));
            if (!v || !xs) goto end;
        }
        for (at = 0; at < points; at++) {        /* corners on the half-size grid */
            v[2 * at] = floor_int((mine[2 * at] / 1e7 - a->lon0) / d2 - 0.5);
            v[2 * at + 1] = floor_int((a->lat1 - mine[2 * at + 1] / 1e7) / e2 - 0.5);
        }
        c0 = c1 = v[0]; r0 = r1 = v[1];
        for (at = 1; at < points; at++) {
            if (v[2 * at] < c0) c0 = v[2 * at];
            if (v[2 * at] > c1) c1 = v[2 * at];
            if (v[2 * at + 1] < r0) r0 = v[2 * at + 1];
            if (v[2 * at + 1] > r1) r1 = v[2 * at + 1];
        }
        cells = ((int64_t)c1 - c0 + 1) * ((int64_t)r1 - r0 + 1);
        if (cells > mask_room) {
            free(mask); free(values);
            mask_room = 2 * cells;
            mask = (uint8_t *)malloc((size_t)mask_room); values = (int32_t *)malloc((size_t)mask_room * sizeof(int32_t));
            if (!mask || !values) goto end;
        }
        memset(mask, 0, (size_t)cells);
        for (r = 0, at = 0; r < nr; at += sizes[r++]) mark(v + 2 * at, sizes[r], mask, c1 - c0 + 1, c0, r0, xs);
        for (row = r0; row <= r1; row++) {
            const uint8_t *line = mask + (int64_t)(row - r0) * (c1 - c0 + 1);
            const int32_t big = floor_int(row / 2.0);
            if (big < 0 || big >= a->rows) continue;
            for (col = c0 < 0 ? 0 : c0; col <= c1 && col < 2 * a->cols; col++)
                if (line[col - c0]) {
                    const int32_t h = ob_value(a, (int64_t)big * a->cols + col / 2);
                    if (h == a->nodata) continue;
                    if (old_clip(a, h)) { answer = -2; goto end; }
                    values[m++] = h;
                }
        }
        if (!m) continue;
        if (m < 64)                              /* most houses: sorted in place */
            for (k = 1; k < m; k++) {
                const int32_t h = values[k];
                int32_t j = k;
                for (; j > 0 && values[j - 1] > h; j--) values[j] = values[j - 1];
                values[j] = h;
            }
        else qsort(values, (size_t)m, sizeof(int32_t), by_int);
        height[i] = values[near_int(part * (m - 1))];
        size[i] = blob(out + used, nr, sizes, mine, points, &data, &body_room);
        if (!size[i]) goto end;
        used += size[i];
    }
    answer = used;
end:
    free(mask); free(values); free(v); free(xs); free(data);
    return answer;
}

/* analysis.roof_grid(): the tallest roof per cell of a map around the flight (rows x cols cells of `cell`
 * metres from x0, y0, metres from home), each building also w metres around its box. ground: per cell;
 * top: at first the ground. */
API void uf_roof_grid(const City *c, double lon0, double lat0, double kx, double ky, double w, double x0, double y0,
                      double x1, double y1, double cell, int32_t rows, int32_t cols, const double *ground, double *top)
{
    int32_t a = floor_int((lon0 + x0 / kx) / c->cx - 1e-6) - c->i_min, b = floor_int((lon0 + x1 / kx) / c->cx + 1e-6) - c->i_min;
    int32_t row = floor_int((lat0 + y0 / ky) / c->cy - 1e-6) - c->j_min, row1 = floor_int((lat0 + y1 / ky) / c->cy + 1e-6) - c->j_min, p;
    if (a < 0) a = 0;
    if (b > c->ni - 1) b = c->ni - 1;
    if (row < 0) row = 0;
    if (row1 > c->nj - 1) row1 = c->nj - 1;
    if (a > b) return;
    for (; row <= row1; row++) {
        const int32_t end = c->cell_start[(int64_t)row * c->ni + b + 1];
        for (p = c->cell_start[(int64_t)row * c->ni + a]; p < end; p++) {   /* a building in two cells comes twice: no harm */
            const int32_t *bx = c->box + 4 * (int64_t)c->cell_b[p];
            const double h = c->h[c->cell_b[p]];
            const double bx0 = (DEG(bx[0]) - lon0) * kx, bx1 = (DEG(bx[1]) - lon0) * kx;
            const double by0 = (DEG(bx[2]) - lat0) * ky, by1 = (DEG(bx[3]) - lat0) * ky;
            int32_t i0, i1, j0, j1, i, j;
            if (!(bx1 >= x0 && bx0 <= x1 && by1 >= y0 && by0 <= y1)) continue;
            j0 = floor_int((bx0 - w - x0) / cell); j1 = floor_int((bx1 + w - x0) / cell);
            i0 = floor_int((by0 - w - y0) / cell); i1 = floor_int((by1 + w - y0) / cell);
            if (j0 < 0) j0 = 0;
            if (i0 < 0) i0 = 0;
            if (j0 > cols - 1) j0 = cols - 1;
            if (i0 > rows - 1) i0 = rows - 1;
            if (j1 < 0) j1 = 0;
            if (i1 < 0) i1 = 0;
            if (j1 > cols - 1) j1 = cols - 1;
            if (i1 > rows - 1) i1 = rows - 1;
            for (i = i0; i <= i1; i++)
                for (j = j0; j <= j1; j++) {
                    const int64_t k = (int64_t)i * cols + j;
                    const double z = ground[k] + h;
                    if (z > top[k]) top[k] = z;
                }
        }
    }
}

/* City.line_profile(): where the straight line from a to b (half_w metres to each side, round ends)
 * runs over buildings: start, end (metres from a) and height of each in out (room for 3 numbers per
 * building), how many: the answer (-1 = out of memory). Only the plain cases, a building the line
 * crosses in one piece and not at its ends; the others are for shapely: their numbers in ask. */
API int32_t uf_line_cuts(double alon, double alat, double blon, double blat, double kx, double ky, double w,
                         const City *c, double *out, int32_t *ask, int32_t *asked)
{
    const double bx = (blon - alon) * kx, by = (blat - alat) * ky, D = root(bx * bx + by * by), ux = bx / D, uy = by / D;
    const double wide = w + 0.5;
    uint8_t *seen = (uint8_t *)calloc((size_t)c->n + 1, 1);
    double *u = (double *)malloc((size_t)(c->max_vertices + 1) * 4 * sizeof(double)), *v = u + c->max_vertices + 1;
    double *x = v + c->max_vertices + 1, *y = x + c->max_vertices + 1;
    double corner[8], ymin = INF, ymax = -INF;
    int32_t row, row1, i, n = 0;
    *asked = 0;
    if (!seen || !u) { free(seen); free(u); return -1; }
    for (i = 0; i < 4; i++) {
        const double e = (i == 1 || i == 2) ? D + wide : -wide, s = i < 2 ? -wide : wide;
        corner[2 * i] = (alon + (e * ux - s * uy) / kx) / c->cx - c->i_min;
        corner[2 * i + 1] = (alat + (e * uy + s * ux) / ky) / c->cy - c->j_min;
        ymin = MIND(ymin, corner[2 * i + 1]); ymax = MAXD(ymax, corner[2 * i + 1]);
    }
    row = floor_int(ymin - 1e-6); row1 = floor_int(ymax + 1e-6);
    if (row < 0) row = 0;
    if (row1 > c->nj - 1) row1 = c->nj - 1;
    for (; row <= row1; row++) {
        int32_t a, b, p;
        if (!row_cells(corner, row, c->ni, &a, &b)) continue;
        for (p = c->cell_start[(int64_t)row * c->ni + a]; p < c->cell_start[(int64_t)row * c->ni + b + 1]; p++) {
            const int32_t bl = c->cell_b[p], s = c->bstart[bl], m = c->bstart[bl + 1] - s;
            double lim[4], lo, hi;
            int32_t k, up = 0, down = 0, sure;
            if (seen[bl]) continue;
            seen[bl] = 1;
            metres(c, s, m, alon, alat, kx, ky, x, y);
            turn(x, y, m, ux, uy, u, v, lim);
            if (lim[1] < -w || lim[0] > D + w || lim[2] > w || lim[3] < -w) continue;
            sure = !c->odd[bl] && lim[0] > 1e-3 && lim[1] < D - 1e-3;   /* away from the round ends */
            for (k = 0; k < m && sure; k++) {
                const double y0 = v[k], y1 = v[k + 1 < m ? k + 1 : 0];
                up += (y0 > w) != (y1 > w); down += (y0 > -w) != (y1 > -w);
                if (dabs(dabs(y0) - w) < 1e-7) sure = 0;                /* a corner on the edge of the line */
            }
            if (!sure || up > 2 || down > 2) { ask[(*asked)++] = bl; continue; }
            if (!clip(c, bl, D, w, u, v, lim, &lo, &hi)) continue;
            out[3 * (int64_t)n] = MAXD(lo, 0.0); out[3 * (int64_t)n + 1] = MIND(hi, D); out[3 * (int64_t)n + 2] = c->h[bl];
            n++;
        }
    }
    free(seen); free(u);
    return n;
}

/* The outlines of the buildings b (n of them), each ring with its first point again at the end, for city.tile_png():
 * xy: their points; end: per ring, where the next one starts; owner: its place in b.
 * Returns the number of rings. Room: a third more points than the buildings have, and as many rings. */
API int32_t uf_rings(const City *c, int32_t n, const int32_t *b, int32_t *xy, int32_t *end, int32_t *owner)
{
    int32_t i, k, rings = 0, used = 0;
    for (i = 0; i < n; i++) {
        int32_t first = c->bstart[b[i]];
        for (k = first; k < c->bstart[b[i] + 1]; k++) {
            if (!c->last[k]) continue;
            memcpy(xy + 2 * (int64_t)used, c->xy + 2 * (int64_t)first, (size_t)(k + 1 - first) * 8);
            used += k + 1 - first;
            memcpy(xy + 2 * (int64_t)used, c->xy + 2 * (int64_t)first, 8);
            end[rings] = ++used;
            owner[rings++] = i;
            first = k + 1;
        }
    }
    return rings;
}

/* One side of an outline, in pixels: its box, where it starts, columns per row. */
typedef struct { int32_t x0, x1, y0, y1; float x, dx; int32_t y; } Side;

/* The nearest whole number, halves away from zero (C's roundf). */
static float whole(float v)
{
    float t, rest;
    if (v >= 8388608.0f || v <= -8388608.0f) return v;
    t = (float)(int32_t)v; rest = v - t;
    return rest >= 0.5f ? t + 1.0f : rest <= -0.5f ? t - 1.0f : t;
}

static float at_row(const Side *s, int32_t y) { return (float)(y - s->y) * s->dx + s->x; }

static void paint(uint32_t *row, int32_t width, int32_t x0, int32_t x1, uint32_t colour)
{
    if (x0 < 0) x0 = 0;
    if (x1 >= width) x1 = width - 1;
    for (; x0 <= x1; x0++) row[x0] = colour;
}

/* Fill rings with their colours, one after the other, in a picture of width x height pixels of 4 bytes: ring k has the points
 * start[k]..end[k] of xy (column, row; the last joined to the first). The same pixels as Pillow's
 * ImageDraw.polygon(ring, fill), which city.tile_png() uses without this library: along each row from crossing to
 * crossing, rounded inwards, in single precision, and a corner that would stand alone is joined to the row next to it.
 * A map square of a whole town has 40,000 of them. Returns 1 = out of memory. */
API int uf_fill(uint32_t *picture, int32_t width, int32_t height, int32_t rings, const int32_t *start, const int32_t *end,
                const int32_t *xy, const uint32_t *colour)
{
    int32_t k, i, j, y, room = 256;
    Side *side = (Side *)malloc((size_t)room * sizeof(Side));
    float *cross = (float *)malloc((size_t)room * 2 * sizeof(float));
    for (k = 0; k < rings && side && cross; k++) {
        const int32_t *v = xy + 2 * (int64_t)start[k], n = end[k] - start[k];
        int32_t sides = 0, top, low, left, right;
        if (n < 1) continue;
        top = low = v[1]; left = right = v[0];
        for (i = 1; i < n; i++) {
            const int32_t a = v[2 * i], b = v[2 * i + 1];
            if (a < left) left = a;
            if (a > right) right = a;
            if (b < top) top = b;
            if (b > low) low = b;
        }
        if (low < 0 || top >= height || right < 0 || left >= width) continue;
        if (left == right && top == low) { picture[(int64_t)top * width + left] = colour[k]; continue; }
        if (n > room) {
            free(side); free(cross);
            room = 2 * n;
            side = (Side *)malloc((size_t)room * sizeof(Side)); cross = (float *)malloc((size_t)room * 2 * sizeof(float));
            if (!side || !cross) break;
        }
        for (i = 0; i < n; i++) {
            const int32_t *a = v + 2 * i, *b = i + 1 < n ? a + 2 : v;
            Side *s = side + sides;
            if (i + 1 == n && a[0] == b[0] && a[1] == b[1]) break;    /* the ring says its first point again */
            if (a[1] == b[1]) {                                       /* level: drawn here, no crossings */
                if (a[1] >= 0 && a[1] < height)
                    paint(picture + (int64_t)a[1] * width, width, MIND(a[0], b[0]), MAXD(a[0], b[0]), colour[k]);
                continue;
            }
            s->x0 = MIND(a[0], b[0]); s->x1 = MAXD(a[0], b[0]);
            s->y0 = MIND(a[1], b[1]); s->y1 = MAXD(a[1], b[1]);
            s->x = (float)a[0]; s->y = a[1];
            s->dx = (float)(b[0] - a[0]) / (float)(b[1] - a[1]);
            sides++;
        }
        for (y = top < 0 ? 0 : top; y <= low && y < height; y++) {
            int32_t m = 0;
            for (i = 0; i < sides; i++) {
                const Side *s = side + i;
                float x;
                if (y < s->y0 || y > s->y1) continue;
                x = at_row(s, y);
                if (y == s->y1 && y < low) { cross[m++] = x; cross[m++] = x; continue; }   /* a side ends: the next begins, or a tip */
                if ((y == s->y0 || y == s->y1) && s->dx != 0.0f)
                    for (j = 0; j < i; j++) {                         /* the other side of this corner */
                        const Side *o = side + j;
                        const int32_t beside = y == s->y1 ? y - 1 : y + 1;
                        float p, q;
                        if ((y != o->y0 && y != o->y1) || o->dx == 0.0f || whole(x) != whole(at_row(o, y))) continue;
                        if (beside < o->y0 || beside > o->y1) continue;
                        p = at_row(s, beside); q = at_row(o, beside);
                        if (x > p + 1.0f && x > q + 1.0f) x = whole(MAXD(p, q)) + 1.0f;
                        else if (x < p - 1.0f && x < q - 1.0f) x = whole(MIND(p, q)) - 1.0f;
                        break;
                    }
                cross[m++] = x;
            }
            for (i = 1; i < m; i++) {                                 /* in order; there are only a few */
                const float x = cross[i];
                for (j = i; j > 0 && cross[j - 1] > x; j--) cross[j] = cross[j - 1];
                cross[j] = x;
            }
            for (i = 1; i < m; i += 2) {
                const float a = cross[i - 1], b = cross[i];
                paint(picture + (int64_t)y * width, width,
                      a >= 0.0f ? floor_int((float)(a + 0.5f)) : -floor_int(0.5 - (double)a),
                      b >= 0.0f ? -floor_int(-(double)(float)(b - 0.5f)) : floor_int(-(-(double)b - 0.5)), colour[k]);
            }
        }
    }
    k = !side || !cross;
    free(side); free(cross);
    return k;
}

/* A picture of n pixels of 4 bytes, width in a row, as a PNG with a list of colours has it: out: per row a 0 (no filter) and a
 * byte per pixel, its place in colours (room for 256). Returns how many colours, 0: more than 256, nothing useful written. */
API int32_t uf_colours(const uint32_t *picture, int32_t width, int32_t height, uint8_t *out, uint32_t *colours)
{
    int16_t place[1024];
    int32_t x, y, n = 0, k = 0;
    uint32_t last = 0;
    memset(place, -1, sizeof place);
    for (y = 0; y < height; y++) {
        *out++ = 0;
        for (x = 0; x < width; x++) {
            const uint32_t c = *picture++;
            if (!n || c != last) {
                uint32_t at = (c * 2654435761u) >> 22;
                while (place[at] >= 0 && colours[place[at]] != c) at = (at + 1) & 1023;
                if (place[at] < 0) {
                    if (n == 256) return 0;
                    colours[n] = c; place[at] = (int16_t)n++;
                }
                k = place[at]; last = c;
            }
            *out++ = (uint8_t)k;
        }
    }
    return n;
}

/* ------------------------------------------------------------------ reading building files (build_city.py) */
/* A decimal number from *at on, exactly as Python's float() reads it. 1 = read (then *at is behind it), 0 = none there,
 * -1 = one this does not read exactly: Python has to. Digits, a point or (comma = 1) a comma, and an exponent if
 * power = 1. */
static int decimal(const char **at, const char *end, int comma, int power, double *out)
{
    static const double ten[] = {1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16,
                                 1e17, 1e18, 1e19, 1e20, 1e21, 1e22};
    const char *p = *at;
    uint64_t m = 0;
    int32_t digits = 0, scale = 0, zeros = 0, point = 0, neg = 0;   /* zeros: at the end so far, not yet in m */
    double v;
    if (p < end && (*p == '-' || *p == '+')) neg = *p++ == '-';
    if (p >= end || *p < '0' || *p > '9') return 0;
    for (; p < end; p++) {
        if (*p >= '0' && *p <= '9') {
            scale += point;
            if (*p == '0') { zeros += digits > 0; continue; }
            for (; zeros; zeros--) { if (++digits > 19) return -1; m *= 10; }
            if (++digits > 19) return -1;
            m = m * 10 + (uint64_t)(*p - '0');
        } else if (!point && (*p == '.' || (comma && *p == ',')) && p + 1 < end && p[1] >= '0' && p[1] <= '9') point = 1;
        else break;
    }
    scale -= zeros;
    if (power && p < end && (*p == 'e' || *p == 'E')) {
        const char *q = p + 1;
        int32_t x = 0, down = 0;
        if (q < end && (*q == '-' || *q == '+')) down = *q++ == '-';
        if (q >= end || *q < '0' || *q > '9') return -1;
        for (; q < end && *q >= '0' && *q <= '9'; q++) if (x < 1000) x = x * 10 + (*q - '0');
        scale += down ? x : -x;
        p = q;
    }
    if (!m) v = 0.0;
    else if (m <= (uint64_t)1 << 53 && scale >= -22 && scale <= 22)   /* both exact: one rounding */
        v = scale < 0 ? (double)(int64_t)m * ten[-scale] : (double)(int64_t)m / ten[scale];
    else if (scale > 0 && scale <= 18) {   /* 16 to 19 digits: divided bit by bit, 54 of them, and rounded to 53 */
        uint64_t d = 1, n, r;
        int32_t k;
        double half = 1.0;
        for (k = 0; k < scale; k++) d *= 10;
        n = m / d; r = m % d;
        if (n >> 53) return -1;
        for (; !(n >> 53); half *= 0.5) { r <<= 1; n = n << 1 | (r >= d); if (r >= d) r -= d; }
        if ((n & 1) && (r || (n & 2))) n++;
        v = (double)(int64_t)(n >> 1) * half * 2.0;
    } else return -1;
    *out = neg ? -v : v;
    *at = p;
    return 1;
}

typedef struct { const char *p, *end; } Json;
/* What the readers below answer: 1 = fine, SHORT = the text ends in the middle, WRONG = not JSON */
#define SHORT -1
#define WRONG -2

static int space(Json *j)
{
    while (j->p < j->end && (*j->p == ' ' || *j->p == '\n' || *j->p == '\r' || *j->p == '\t')) j->p++;
    return j->p < j->end;
}

/* A string, *at on its first quote. s, n: what is in it; plain: only ASCII, no backslash. */
static int text(Json *j, const char **s, int32_t *n, int *plain)
{
    const char *p = j->p + 1;
    *plain = 1;
    for (*s = p; p < j->end; p++) {
        const unsigned char c = (unsigned char)*p;
        if (c == '"') { *n = (int32_t)(p - *s); j->p = p + 1; return 1; }
        if (c == '\\') { *plain = 0; p++; }
        else if (c < 0x20) return WRONG;
        else if (c >= 0x80) *plain = 0;
    }
    return SHORT;
}

static int word(Json *j, const char *w)
{
    for (; *w; w++, j->p++) {
        if (j->p >= j->end) return SHORT;
        if (*j->p != *w) return WRONG;
    }
    return 1;
}

/* Over one JSON value, whatever it is. */
static int skip(Json *j, int32_t depth)
{
    const char *s;
    int32_t n;
    int plain, got;
    char c;
    if (!space(j)) return SHORT;
    c = *j->p;
    if (c == '"') return text(j, &s, &n, &plain);
    if (c == '{' || c == '[') {
        const char close = c == '{' ? '}' : ']';
        if (depth > 60) return WRONG;
        j->p++;
        if (!space(j)) return SHORT;
        if (*j->p == close) { j->p++; return 1; }
        for (;;) {
            if (c == '{') {
                if (!space(j)) return SHORT;
                if (*j->p != '"') return WRONG;
                if ((got = text(j, &s, &n, &plain)) != 1) return got;
                if (!space(j)) return SHORT;
                if (*j->p++ != ':') return WRONG;
            }
            if ((got = skip(j, depth + 1)) != 1) return got;
            if (!space(j)) return SHORT;
            if (*j->p == ',') { j->p++; continue; }
            if (*j->p++ == close) return 1;
            return WRONG;
        }
    }
    if (c == 't') return word(j, "true");
    if (c == 'f') return word(j, "false");
    if (c == 'n') return word(j, "null");
    if (c == 'N') return word(j, "NaN");               /* Python writes and reads these too */
    if (c == '-') { if (++j->p >= j->end) return SHORT; c = *j->p; }
    if (c == 'I') return word(j, "Infinity");
    if (c < '0' || c > '9') return WRONG;
    while (j->p < j->end && ((*j->p >= '0' && *j->p <= '9') || *j->p == '.' || *j->p == 'e' || *j->p == 'E' || *j->p == '+' || *j->p == '-')) j->p++;
    return j->p < j->end ? 1 : SHORT;
}

/* The start of the next thing of a list or object: 1 = there is one, 0 = that was the last (behind it now). */
static int next(Json *j, int *first, char close)
{
    if (!space(j)) return SHORT;
    if (*j->p == close) { j->p++; return 0; }
    if (!*first) { if (*j->p++ != ',') return WRONG; if (!space(j)) return SHORT; }
    *first = 0;
    return 1;
}

/* A number, exactly as Python reads it: 1 = in *v, 0 = none that decimal() reads (then *at is where it was). */
static int plain_number(Json *j, double *v)
{
    const char *at = j->p;
    if (decimal(&j->p, j->end, 0, 1, v) == 1 && j->p < j->end && !strchr(".eE+-0123456789", *j->p)) return 1;
    j->p = at;     /* "12." or "1e" with the rest in the next piece of text: skip() finds out */
    return 0;
}

typedef struct {
    double *xy;
    int32_t *ring;
    int64_t points, rings;     /* so far */
    int ask;                   /* something in this feature is for Python */
} Shape;

/* One ring, [[x, y], [x, y, z], ...]: kept if it has 3 points. */
static int one_ring(Json *j, Shape *g, int keep)
{
    const int64_t before = g->points;
    int first = 1, got;
    if (*j->p != '[') { g->ask = 1; return skip(j, 3); }
    j->p++;
    while ((got = next(j, &first, ']')) == 1) {
        int k = 0, inner = 1;
        double v[2] = {0, 0};
        if (*j->p != '[') { g->ask = 1; if ((got = skip(j, 4)) != 1) return got; continue; }
        j->p++;
        while ((got = next(j, &inner, ']')) == 1) {
            if (k > 1 || !plain_number(j, v + k)) { if (k < 2) g->ask = 1; if ((got = skip(j, 5)) != 1) return got; }
            k++;
        }
        if (got != 0) return got;
        if (k < 2) g->ask = 1;
        else if (keep) { g->xy[2 * g->points] = v[0]; g->xy[2 * g->points + 1] = v[1]; g->points++; }
    }
    if (got != 0) return got;
    if (g->points - before >= 3) g->ring[g->rings++] = (int32_t)(g->points - before);
    else g->points = before;
    return 1;
}

/* The outer ring of each polygon: [ring, hole, ...], or a list of those (several). */
static int coordinates(Json *j, Shape *g, int several)
{
    int first = 1, got, k = 0;
    if (!space(j)) return SHORT;
    if (*j->p != '[') { g->ask = 1; return skip(j, 1); }
    j->p++;
    while ((got = next(j, &first, ']')) == 1)
        if ((got = several ? coordinates(j, g, 0) : one_ring(j, g, k++ == 0)) != 1) return got;
    return got == 0 ? 1 : got;
}

static int geometry(Json *j, Shape *g)
{
    const char *s, *points = NULL;
    int32_t n;
    int first = 1, got, plain, kind = 0, done = 0;   /* kind: 1 Polygon, 2 MultiPolygon, 3 something else */
    if (!space(j)) return SHORT;
    if (*j->p == 'n') return skip(j, 1);
    if (*j->p != '{') { g->ask = 1; return skip(j, 1); }
    j->p++;
    while ((got = next(j, &first, '}')) == 1) {
        const char *key;
        int32_t kn;
        if (*j->p != '"') return WRONG;
        if ((got = text(j, &key, &kn, &plain)) != 1) return got;
        if (!plain) g->ask = 1;
        if (!space(j)) return SHORT;
        if (*j->p++ != ':') return WRONG;
        if (!space(j)) return SHORT;
        if (kn == 4 && !memcmp(key, "type", 4) && *j->p == '"') {
            if (kind) g->ask = 1;
            if ((got = text(j, &s, &n, &plain)) != 1) return got;
            if (!plain) g->ask = 1;
            kind = n == 7 && !memcmp(s, "Polygon", 7) ? 1 : n == 12 && !memcmp(s, "MultiPolygon", 12) ? 2 : 3;
        } else if (kn == 11 && !memcmp(key, "coordinates", 11)) {
            if (points || done) g->ask = 1;
            points = j->p;
            if (kind == 1 || kind == 2) { done = 1; got = coordinates(j, g, kind == 2); } else got = skip(j, 1);
            if (got != 1) return got;
        } else if ((got = skip(j, 1)) != 1) return got;
    }
    if (got != 0) return got;
    if (points && !done && (kind == 1 || kind == 2)) {   /* its type came after its points */
        Json again;
        again.p = points; again.end = j->end;
        return coordinates(&again, g, kind == 2);
    }
    return 1;
}

/* The number in a property (build_city.number()): *is = 0 none, 1 = *v. */
static int property(Json *j, double *v, int *is, int *ask)
{
    const char *s;
    int32_t n, k;
    int got, plain;
    *is = 0;
    if ((*j->p >= '0' && *j->p <= '9') || *j->p == '-') {
        if (plain_number(j, v)) { *is = 1; return 1; }
        *ask = 1;
        return skip(j, 1);
    }
    if (*j->p != '"') {
        if (*j->p == '{' || *j->p == '[') *ask = 1;
        return skip(j, 1);
    }
    if ((got = text(j, &s, &n, &plain)) != 1) return got;
    if (!plain) { *ask = 1; return 1; }
    for (k = 0; k < n; k++)
        if (s[k] >= '0' && s[k] <= '9') {
            const char *p = s + k - (k > 0 && (s[k - 1] == '-' || s[k - 1] == '+'));
            if (decimal(&p, s + n, 1, 0, v) == 1) *is = 1; else *ask = 1;
            break;
        }
    return 1;
}

/* GeoJSON features one after the other (in a list: commas between them, ] behind the last; else a line each), with
 * their height out of the property hf, or floors times per_floor out of ff (hn, fn: their length; -1: not used).
 * last: no more text comes. At most `most` features. kind: 0 = not a polygon, 1 = a building, 2 = no height,
 * 3 = for Python (at: where it is). Buildings: h, rings per building, points per ring, points; room: a point per 5
 * bytes, a ring per 16. count: text used, points, rings, 1 = the end of the list was there.
 * Returns the features, or -1 = this is not readable. */
API int32_t uf_geojson(const char *start, int64_t len, int32_t list, int32_t last, const char *hf, int32_t hn, const char *ff,
                       int32_t fn, double per_floor, int32_t most, int64_t *count, int64_t *at, uint8_t *kind, double *h,
                       int32_t *rings, int32_t *ring, double *xy)
{
    Json j;
    Shape g;
    int32_t n = 0;
    j.p = start; j.end = start + len;
    g.xy = xy; g.ring = ring; g.points = g.rings = 0;
    count[3] = 0;
    while (n < most) {
        const char *from = j.p;
        const int64_t points = g.points, before = g.rings;
        int first = 1, got = 1, shape = 0, props = 0, has_h = 0, has_f = 0, plain;
        double hv = 0, fv = 0;
        while (j.p < j.end && (*j.p == ' ' || *j.p == '\n' || *j.p == '\r' || *j.p == '\t' || *j.p == (list ? ',' : '\x1e'))) j.p++;
        if (j.p < j.end && list && *j.p == ']') { j.p++; count[3] = 1; break; }
        if (j.p >= j.end) { if (last && list) return -1; break; }
        from = j.p;
        if (*j.p != '{') return -1;
        g.ask = 0;
        j.p++;
        while ((got = next(&j, &first, '}')) == 1) {
            const char *key;
            int32_t kn;
            if (*j.p != '"') { got = WRONG; break; }
            if ((got = text(&j, &key, &kn, &plain)) != 1) break;
            if (memchr(key, '\\', (size_t)kn)) g.ask = 1;
            if (!space(&j)) { got = SHORT; break; }
            if (*j.p++ != ':') { got = WRONG; break; }
            if (!space(&j)) { got = SHORT; break; }
            if (kn == 8 && !memcmp(key, "geometry", 8)) {
                if (shape++) g.ask = 1;
                got = geometry(&j, &g);
            } else if (kn == 10 && !memcmp(key, "properties", 10)) {
                int inner = 1;
                if (props++) g.ask = 1;
                if (*j.p != '{') { if (*j.p != 'n') g.ask = 1; got = skip(&j, 1); }
                else {
                    j.p++;
                    while ((got = next(&j, &inner, '}')) == 1) {
                        if (*j.p != '"') { got = WRONG; break; }
                        if ((got = text(&j, &key, &kn, &plain)) != 1) break;
                        if (memchr(key, '\\', (size_t)kn)) g.ask = 1;
                        if (!space(&j)) { got = SHORT; break; }
                        if (*j.p++ != ':') { got = WRONG; break; }
                        if (!space(&j)) { got = SHORT; break; }
                        if (kn == hn && !memcmp(key, hf, (size_t)kn)) got = property(&j, &hv, &has_h, &g.ask);
                        else if (kn == fn && !memcmp(key, ff, (size_t)kn)) got = property(&j, &fv, &has_f, &g.ask);
                        else got = skip(&j, 1);
                        if (got != 1) break;
                    }
                    if (got == 0) got = 1;
                }
            } else got = skip(&j, 1);
            if (got != 1) break;
        }
        if (got == SHORT && !last) { g.points = points; g.rings = before; j.p = from; break; }
        if (got != 0) return -1;
        at[2 * (int64_t)n] = from - start; at[2 * (int64_t)n + 1] = j.p - start;
        h[n] = has_h && hv > 0 ? hv : has_f && fv > 0 ? fv * per_floor : 0;
        kind[n] = g.ask ? 3 : g.rings == before ? 0 : h[n] > 0 ? 1 : 2;
        if (kind[n] != 1) { g.points = points; g.rings = before; }
        rings[n++] = (int32_t)(g.rings - before);
    }
    count[0] = j.p - start; count[1] = g.points; count[2] = g.rings;
    return n;
}

static int32_t le32(const uint8_t *p) { return (int32_t)((uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24); }

/* Records of a .shp file (all of it in memory, or mapped), the next `most` from *at on. type: the file's.
 * rings: per record its rings of 3 points or more (0: not a polygon). With xy: the rings' points of the records that
 * use says, no more than room (then it stops before that record), and ring, points per ring.
 * count: points, rings. Returns the records, -1 = damaged. */
API int32_t uf_shp(const uint8_t *file, int64_t size, int32_t type, int64_t *at, int32_t most, const uint8_t *use, int64_t room,
                   int32_t *rings, int32_t *ring, double *xy, int64_t *count)
{
    int32_t n;
    int64_t points = 0, nr = 0;
    for (n = 0; n < most && *at < size; n++) {
        const uint8_t *r = file + *at, *c = r + 8;
        int64_t len;
        int32_t parts, all, k, found = 0;
        if (*at + 12 > size) return -1;
        len = 2 * (int64_t)(int32_t)((uint32_t)r[4] << 24 | (uint32_t)r[5] << 16 | (uint32_t)r[6] << 8 | (uint32_t)r[7]);
        if (len < 4 || *at + 8 + len > size) return -1;
        if (le32(c) && le32(c) != type) return -1;
        if (le32(c) && (type == 5 || type == 15 || type == 25)) {
            if (len < 44) return -1;
            parts = le32(c + 36); all = le32(c + 40);
            if (parts < 0 || all < 0 || 44 + 4 * (int64_t)parts + 16 * (int64_t)all > len) return -1;
            if (xy && use[n] && points + all > room) break;
            for (k = 0; k < parts; k++) {
                const int32_t a = le32(c + 44 + 4 * (int64_t)k), b = k + 1 < parts ? le32(c + 48 + 4 * (int64_t)k) : all;
                if (a < 0 || b < a || b > all) return -1;
                if (b - a < 3) continue;
                found++;
                if (!xy || !use[n]) continue;
                memcpy(xy + 2 * points, c + 44 + 4 * (int64_t)parts + 16 * (int64_t)a, (size_t)(b - a) * 16);
                points += b - a;
                ring[nr++] = b - a;
            }
        }
        rings[n] = found;
        *at += 8 + len;
    }
    count[0] = points; count[1] = nr;
    return n;
}

/* A number column of a .dbf file: n records of `stride` bytes, the field at `data`, width bytes. whole: a field
 * without decimals; words: a text field. kind: 0 = empty, 1 = a number, 2 = for Python (pyshp). */
API void uf_column(const uint8_t *data, int32_t n, int32_t stride, int32_t width, int32_t whole_, int32_t words, double *v, uint8_t *kind)
{
    int32_t i;
    for (i = 0; i < n; i++, data += stride) {
        const char *p = (const char *)data, *end = p + width, *q;
        while (p < end && *p == ' ') p++;
        while (end > p && end[-1] == ' ') end--;
        v[i] = 0;
        kind[i] = 0;
        if (p == end) continue;
        for (q = p; q < end && *q == '*'; q++) ;
        if (q == end && !words) continue;                     /* empty, as QGIS writes it */
        q = p;
        kind[i] = 2;
        if (whole_) { for (; q < end && (*q >= '0' && *q <= '9'); q++) ; if (q < end) continue; q = p; }
        if (decimal(&q, end, 0, !words, v + i) == 1 && q == end) kind[i] = 1;
    }
}

/* Buildings as the readers give them, made ready for city_buildings.sqlite (build_city.py): box: min and max lon, min and
 * max lat, degrees; cell: the coverage squares (size `square` degrees) it touches, first and last column, first and last
 * row; size, out: what table b keeps (blob()). Returns the bytes in out (room: 32 per building, 4 per ring, 9
 * per point), -1 = out of memory, -2 - i: building i is not in GPS coordinates. */
API int64_t uf_buildings(int32_t count, const int32_t *rings, const int32_t *ring, const double *xy, double square,
                         double *box, int32_t *cell, int32_t *size, uint8_t *out)
{
    int64_t used = 0, v_room = 256, body_room = 4096, points, k;
    int32_t *v = (int32_t *)malloc((size_t)v_room * 8), i, r;
    uint8_t *data = (uint8_t *)malloc((size_t)body_room);
    for (i = 0; i < count && v && data; i++) {
        double *b = box + 4 * (int64_t)i;
        for (r = 0, points = 0; r < rings[i]; r++) points += ring[r];
        if (points > v_room) {
            free(v);
            v_room = 2 * points;
            v = (int32_t *)malloc((size_t)v_room * 8);
            if (!v) break;
        }
        b[0] = b[2] = INF; b[1] = b[3] = -INF;
        for (k = 0; k < points; k++) {
            const double x = xy[2 * k], y = xy[2 * k + 1];
            if (!(x >= -180 && x <= 180 && y >= -90 && y <= 90)) { free(v); free(data); return -2 - (int64_t)i; }
            if (x < b[0]) b[0] = x;
            if (x > b[1]) b[1] = x;
            if (y < b[2]) b[2] = y;
            if (y > b[3]) b[3] = y;
            v[2 * k] = near_int(x * 1e7); v[2 * k + 1] = near_int(y * 1e7);
        }
        for (r = 0; r < 4; r++) cell[4 * (int64_t)i + r] = floor_int(b[r] / square);
        size[i] = blob(out + used, rings[i], ring, v, points, &data, &body_room);
        if (!size[i]) break;
        used += size[i];
        xy += 2 * points; ring += rings[i];
    }
    free(v); free(data);
    return i < count ? -1 : used;
}

/* The highest of every 16 heights along rays (one after the other, steps each) and the one before them: the page leaves out
 * blocks of steps that cannot matter (prepare() in app.js), and this way it need not look at all of them.
 * h, high: 2 or 4 bytes (wide); gap: 1 = the ray has a step without terrain data. */
API void uf_highs(const void *heights, int32_t wide, int32_t rays, const int32_t *steps, void *out, uint8_t *gap)
{
    int32_t r, k, i;
    if (wide) {
        const int32_t *h = (const int32_t *)heights;
        int32_t *high = (int32_t *)out;
        for (r = 0; r < rays; h += steps[r++]) {
            gap[r] = 0;
            for (k = 0; k < steps[r]; k += 16) {
                int32_t top = k ? h[k - 1] : MISSING;
                for (i = k; i < k + 16 && i < steps[r]; i++) { if (h[i] > top) top = h[i]; gap[r] |= h[i] == MISSING; }
                *high++ = top;
            }
        }
        return;
    }
    {
        const int16_t *h = (const int16_t *)heights;
        int16_t *high = (int16_t *)out;
        for (r = 0; r < rays; h += steps[r++]) {
            gap[r] = 0;
            k = 0;
#ifdef UF_SSE2
            for (; k + 16 <= steps[r]; k += 16) {
                const __m128i none = _mm_set1_epi16(-32768), a = _mm_loadu_si128((const __m128i *)(h + k)), b = _mm_loadu_si128((const __m128i *)(h + k + 8));
                __m128i top = _mm_max_epi16(a, b);
                int16_t t;
                gap[r] |= _mm_movemask_epi8(_mm_cmpeq_epi16(_mm_min_epi16(a, b), none)) != 0;
                top = _mm_max_epi16(top, _mm_srli_si128(top, 8));
                top = _mm_max_epi16(top, _mm_srli_si128(top, 4));
                top = _mm_max_epi16(top, _mm_srli_si128(top, 2));
                t = (int16_t)_mm_extract_epi16(top, 0);
                *high++ = k && h[k - 1] > t ? h[k - 1] : t;
            }
#endif
            for (; k < steps[r]; k += 16) {
                int16_t top = k ? h[k - 1] : -32768;
                for (i = k; i < k + 16 && i < steps[r]; i++) { if (h[i] > top) top = h[i]; gap[r] |= h[i] == -32768; }
                *high++ = top;
            }
        }
    }
}

/* Sizes of City, Rays and Area: fast.py checks them against its own before the first call. */
API int32_t uf_size(int32_t which)
{
    return (int32_t)(which == 0 ? sizeof(City) : which == 1 ? sizeof(Rays) : sizeof(Area));
}
