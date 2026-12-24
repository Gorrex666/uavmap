// Which buildings ruin the radio link ("Worst for radio"): the same list as the page (radioObstacles() and blockers() in
// static/app.js, where it is explained). Only for showing: no check uses it.
#include "win.h"
#define MERGE_M 30.
#define STRIP_GAP_M 40.
#define BESIDE_M 15.
#define SLIVER_M 20.
#define LEAST_M 5.
#define IGNORE_M 10.
#define ASK 2000

typedef struct { double v[2]; } Pt;
typedef struct { int top; int *parts, nparts; double lat, lon; Pt *at; int *ring, rings; } Shape;   // at: outline, lat and lon; ring[i]: end of ring i
typedef struct { int64_t lat, lon; int h; bool used; int seed, shape; } Mark;    // shape -1: no building data there
static Mark *marks; static int mark_n, mark_room; static Shape *shapes; static int shape_n;
bool FAKE_SHAPES;

typedef struct { double lat, lon, H, db; int64_t klat, klon; int kh; } Spot;     // the main edge of a ray, as a place
typedef struct {
  Spot e; double first_lat, first_lon, lat, lon, high, len, lost, fix, left, db, worst_m;
  int shape, worst;
  int *mark, mark_n, mark_room;        // numbers in edge[]
  Pt *xy; int corners;
  struct On { int q; double db; } *on; int on_n;
  Run *weak, *gone; int weaks, gones;
} Group;
typedef struct { int k, st; double metres, ux, uy, len, D, A, B, enough; int by, main; double main_db; const Prof *p; } Bad;

static u32 mix_key(int64_t a, int64_t b, int h) { uint64_t v = (uint64_t)a * 0x9e3779b97f4a7c15ull ^ (uint64_t)b * 0xc2b2ae3d27d4eb4full ^ (uint64_t)h * 0x165667b19e3779f9ull; return (u32)(v >> 32 ^ v); }
static Mark *mark_of(int64_t lat, int64_t lon, int h, bool make) {
  if (make && (mark_n + 1) * 2 > mark_room) {
    Mark *old = marks; int room = mark_room;
    marks = need((mark_room = mark_room * 2 + 4096) * sizeof *marks); mark_n = 0;
    for (int i = 0; i < room; i++) if (old[i].used) *mark_of(old[i].lat, old[i].lon, old[i].h, true) = old[i];
    free(old);
  }
  if (!mark_room) return NULL;
  u32 i = mix_key(lat, lon, h) % (u32)mark_room;
  for (; marks[i].used; i = (i + 1) % (u32)mark_room) if (marks[i].lat == lat && marks[i].lon == lon && marks[i].h == h) return marks + i;
  if (!make) return NULL;
  mark_n++; marks[i] = (Mark){lat, lon, h, true, 0, -1};
  return marks + i;
}
static void forget(void) {   // other building data, or a great many marks
  for (int i = 0; i < shape_n; i++) { free(shapes[i].parts); free(shapes[i].at); free(shapes[i].ring); }
  free(shapes); shapes = NULL; shape_n = 0;
  free(marks); marks = NULL; mark_n = mark_room = 0;
}
static void shape_in(const J *s) {
  shapes = grow(shapes, (shape_n + 1) * sizeof *shapes);
  Shape *o = shapes + shape_n++;
  *o = (Shape){.top = (int)jnum(s, "top", 0)};
  J *parts = jget(s, "parts"), *at = jget(s, "at"), *out = jget(s, "outline");
  o->parts = need(jcount(parts) * sizeof(int));
  for (J *k = parts ? parts->kids : NULL; k; k = k->next) o->parts[o->nparts++] = (int)k->num;
  if (jcount(at) == 2) { o->lat = at->kids->num; o->lon = at->kids->next->num; }
  int n = 0, r = 0;
  for (J *k = out ? out->kids : NULL; k; k = k->next) { n += jcount(k); r++; }
  o->at = need(n * sizeof(Pt)); o->ring = need(r * sizeof(int));
  n = 0;
  for (J *k = out ? out->kids : NULL; k; k = k->next) {
    for (J *p = k->kids; p; p = p->next) if (jcount(p) == 2) o->at[n++] = (Pt){{p->kids->num, p->kids->next->num}};
    o->ring[o->rings++] = n;
  }
}
static void ask_shapes(const Spot *e, int n, int seq, bool (*old)(int)) {   // which building each mark stands on
  static double stamp = -1;
  if (mark_n > 50000 || stamp < 0) { forget(); stamp = 1; }
  const Spot **want = need((n + 1) * sizeof *want);
  int w = 0;
  for (int i = 0; i < n; i++) if (!mark_of(e[i].klat, e[i].klon, e[i].kh, false)) { mark_of(e[i].klat, e[i].klon, e[i].kh, true); want[w++] = e + i; }
  for (int from = 0; from < w; from += ASK) {
    if (old(seq)) {   // not asked: asked again the next time
      forget(); break;
    }
    int m = mini(ASK, w - from), base = shape_n, k = 0;
    if (FAKE_SHAPES) continue;
    Str s = {0};
    add(&s, "{\"points\":[");
    for (int i = 0; i < m; i++) add(&s, "%s[%.6f,%.6f,%d]", i ? "," : "", want[from + i]->lat, want[from + i]->lon, want[from + i]->kh);
    add(&s, "]}");
    Reply r = http_post("/api/building_shapes", s.s);
    J *j = r.n ? json_read(r.body, r.n) : NULL, *points = jget(j, "points"), *list = jget(j, "shapes");
    for (J *x = list ? list->kids : NULL; x; x = x->next) shape_in(x);
    for (J *x = points ? points->kids : NULL; x && k < m; x = x->next, k++) {   // no answer: joined by distance
      if (jcount(x) != 2) continue;
      Mark *a = mark_of(want[from + k]->klat, want[from + k]->klon, want[from + k]->kh, false);
      int at = base + (int)x->kids->next->num;
      if (a && at < shape_n) { a->seed = (int)x->kids->num; a->shape = at; }
    }
    json_free(j); free(r.body); free(s.s);
  }
  free(want);
}
static int cmp_pt(const void *a, const void *b) { const Pt *p = a, *q = b; return p->v[0] != q->v[0] ? (p->v[0] < q->v[0] ? -1 : 1) : (p->v[1] > q->v[1]) - (p->v[1] < q->v[1]); }
static int hull(Pt *p, int n) {   // the corners that stick out
  if (n < 4) return n;
  qsort(p, n, sizeof *p, cmp_pt);
  Pt *o = need((2 * n + 2) * sizeof *o);
  int k = 0;
  for (int side = 0; side < 2; side++) {
    int start = k;
    for (int i = 0; i < n; i++) {
      Pt c = p[side ? n - 1 - i : i];
      while (k - start > 1) {
        Pt a = o[k - 2], b = o[k - 1];
        if ((b.v[0] - a.v[0]) * (c.v[1] - a.v[1]) - (b.v[1] - a.v[1]) * (c.v[0] - a.v[0]) > 0) break;
        k--;
      }
      o[k++] = c;
    }
    k--;   // the other side starts with it
  }
  if (!k) k = 1;
  memcpy(p, o, k * sizeof *p); free(o);
  return k;
}
static double alone_on(const Group *g, const Bad *q, const Radio *R) {   // the loss (dB) by this building alone (aloneOn())
  double a0 = INFINITY, a1 = -INFINITY, c0 = INFINITY, c1 = -INFINITY;
  for (int i = 0; i < g->corners; i++) {
    double x = g->xy[i].v[0], y = g->xy[i].v[1], a = x * q->ux + y * q->uy, c = x * q->uy - y * q->ux;
    a0 = fmin(a0, a); a1 = fmax(a1, a); c0 = fmin(c0, c); c1 = fmax(c1, c);
  }
  if (c0 > BESIDE_M || c1 < -BESIDE_M || a1 <= 0 || a0 >= q->len) return 0;
  a0 = fmax(0, a0) * q->D / q->len; a1 = fmin(q->len, a1) * q->D / q->len;
  double slope = (q->B - q->A) / q->D, lam = 299.792458 / R->f, worst = -99, D = q->D, step = q->p->step;
  for (int k = (int)floor(a0 / step); k <= mini(q->p->n - 1, (int)floor(a1 / step)); k++) {
    int v = q->p->h16 ? q->p->h16[k] : q->p->h32[k];
    if (v <= GAP_DM) continue;
    for (int e = 0; e < 2; e++) {
      double x = (k + e) * step;
      if (x <= IGNORE_M || x >= D - IGNORE_M) continue;
      worst = fmax(worst, (fmin(v / 10., g->high) + x * (D - x) / 1.7e7 - q->A - slope * x) * sqrt(2 * D / (lam * x * (D - x))));
    }
  }
  return knife(worst);
}
static Group *G;   // for the comparisons below (one worker thread)
static int by_left(const void *a, const void *b) {
  const Group *x = G + *(const int *)a, *y = G + *(const int *)b;
  return x->left != y->left ? (x->left > y->left ? -1 : 1) : x->db != y->db ? (x->db > y->db ? -1 : 1) : *(const int *)a - *(const int *)b;
}
static int by_least(const void *a, const void *b) { const Group *x = G + *(const int *)a, *y = G + *(const int *)b; return x->left != y->left ? (x->left < y->left ? -1 : 1) : *(const int *)a - *(const int *)b; }
static int by_len(const void *a, const void *b) {
  const Group *x = G + *(const int *)a, *y = G + *(const int *)b;
  return x->len != y->len ? (x->len > y->len ? -1 : 1) : x->db != y->db ? (x->db > y->db ? -1 : 1) : *(const int *)a - *(const int *)b;
}
// For every bad ray the building that stands for it: the one with the most route first, then only what is left.
static void blockers(Bad *bad, int n, int groups, const Spot *edge, Work *w, const Radio *R) {
  const Mission *M = w->M;
  double ky = 110574, kx = 111320 * cos(M->home_lat * PI / 180), A = w->home + HOME_AGL;
  for (int i = 0; i < n; i++) {
    Bad *q = bad + i;
    int j = w->links[q->k].ray;
    double x = (M->lon[j] - M->home_lon) * kx, y = (M->lat[j] - M->home_lat) * ky;
    q->len = fmax(hypot(x, y), 1); q->ux = x / q->len; q->uy = y / q->len; q->D = w->links[q->k].D; q->A = A; q->B = w->plan[j];
    double D3 = sqrt(q->D * q->D + (q->B - A) * (q->B - A));
    q->enough = R->tx + R->gt + R->gr - R->sens - (D3 < 1 ? 0 : 20 * log10(D3 / 1000) + 20 * log10(R->f) + 32.44) - (q->st == 2 ? 0 : WEAK_DB);
    q->by = -1; q->p = &w->L->prof[w->c.src][q->k];
  }
  int *times = need((n + 1) * sizeof(int)), *left = need((groups + 1) * sizeof(int)), *picked = need((groups + 1) * sizeof(int)), lefts = 0, picks = 0;
  for (int i = 0; i < groups; i++) {
    Group *g = G + i;
    const Shape *s = g->shape >= 0 ? shapes + g->shape : NULL;
    int c = s && s->rings ? s->ring[s->rings - 1] : 0;
    bool outline = c > 0;
    if (!outline) c = g->mark_n;
    g->xy = need((c + 1) * sizeof(Pt));
    double cx = 0, cy = 0, r = 0;
    for (int k = 0; k < c; k++) {
      double lat = outline ? s->at[k].v[0] : edge[g->mark[k]].lat, lon = outline ? s->at[k].v[1] : edge[g->mark[k]].lon;
      g->xy[k] = (Pt){{(lon - M->home_lon) * kx, (lat - M->home_lat) * ky}};
      cx += g->xy[k].v[0]; cy += g->xy[k].v[1];
    }
    cx /= c; cy /= c;
    for (int k = 0; k < c; k++) r = fmax(r, hypot(g->xy[k].v[0] - cx, g->xy[k].v[1] - cy));
    r += BESIDE_M;
    g->corners = hull(g->xy, c);
    int room = 0;
    for (int k = 0; k < n; k++) {
      Bad *q = bad + k;
      bool main = q->main == i;
      if (!main && (fabs(cx * q->uy - cy * q->ux) > r || cx * q->ux + cy * q->uy < -r)) continue;
      double db = alone_on(g, q, R);
      if (!main && !(db > q->enough)) continue;
      if (g->on_n == room) g->on = grow(g->on, (room = room * 2 + 16) * sizeof *g->on);
      g->on[g->on_n].q = k; g->on[g->on_n++].db = main ? fmax(db, q->main_db) : db;
      g->left += q->metres;
    }
    if (g->left > 0) left[lefts++] = i;
  }
  for (int from = 0; from < lefts;) {   // what a building still adds only gets less: look again until the best one stays the best
    qsort(left + from, lefts - from, sizeof *left, by_left);
    Group *g = G + left[from];
    double now = 0;
    for (int k = 0; k < g->on_n; k++) if (bad[g->on[k].q].by < 0) now += bad[g->on[k].q].metres;
    if (now < g->left - 1e-6) { g->left = now; if (now == 0) from++; continue; }
    picked[picks++] = left[from++];
    for (int k = 0; k < g->on_n; k++) if (bad[g->on[k].q].by < 0) bad[g->on[k].q].by = (int)(g - G);
  }
  // a building whose parts are all blocked by others taken after it is not needed; the smallest one first
  for (int i = 0; i < picks; i++) for (int k = 0; k < G[picked[i]].on_n; k++) times[G[picked[i]].on[k].q]++;
  int *spare = left, spares = 0;
  #define NEEDED(g) bool needed = false; for (int k_ = 0; k_ < (g)->on_n; k_++) needed |= times[(g)->on[k_].q] <= 1
  for (int i = 0; i < picks; i++) { NEEDED(G + picked[i]); if (!needed) spare[spares++] = picked[i]; }
  qsort(spare, spares, sizeof *spare, by_least);
  for (int i = 0; i < spares; i++) {
    Group *g = G + spare[i];
    NEEDED(g);
    if (needed) continue;
    for (int k = 0; k < g->on_n; k++) { Bad *q = bad + g->on[k].q; times[g->on[k].q]--; if (q->by == spare[i]) q->by = -1; }
    g->on_n = 0;
  }
  for (int i = 0; i < picks; i++) {
    Group *g = G + picked[i];
    g->db = 0;
    for (int k = 0; k < g->on_n; k++) { Bad *q = bad + g->on[k].q; if (q->by < 0) q->by = picked[i]; if (q->by == picked[i]) g->db = fmax(g->db, g->on[k].db); }
  }
  free(times); free(left); free(picked);
}
static void stretch_of(Run **r, int *n, double d) {   // pieces of the route: gaps up to STRIP_GAP_M are joined
  if (*n && d - (*r)[*n - 1].to <= STRIP_GAP_M) { (*r)[*n - 1].to = d; return; }
  if (!(*n & (*n - 1))) *r = grow(*r, (*n ? *n * 2 : 1) * sizeof **r);
  (*r)[(*n)++] = (Run){d, d};
}
static bool beside(Run r, const Group *o) { for (int i = 0; i < o->weaks; i++) if (r.from <= o->weak[i].to + STRIP_GAP_M && r.to >= o->weak[i].from - STRIP_GAP_M) return true; return false; }

// Buildings whose parts of the route follow each other without a break are one obstacle (oneStretch() of the page).
typedef struct { Run r; int k; } Part;
static int by_from(const void *a, const void *b) { const Part *p = a, *q = b; return p->r.from != q->r.from ? (p->r.from < q->r.from ? -1 : 1) : p->k - q->k; }
static const Peak *P_;   // for the comparison below
static int by_peak(const void *a, const void *b) {
  const Peak *x = P_ + *(const int *)a, *y = P_ + *(const int *)b;
  return x->len != y->len ? (x->len > y->len ? -1 : 1) : x->db != y->db ? (x->db > y->db ? -1 : 1) : *(const int *)a - *(const int *)b;
}
static void join_runs(Run **r, int *n, const Part *p, int parts, const int *of, int one) {   // the parts of obstacle one, in order
  for (int i = 0; i < parts; i++) {
    if (of[p[i].k] != one) continue;
    Run q = p[i].r;
    if (*n && q.from - (*r)[*n - 1].to <= STRIP_GAP_M) { (*r)[*n - 1].to = fmax((*r)[*n - 1].to, q.to); continue; }
    if (!(*n & (*n - 1))) *r = grow(*r, (*n ? *n * 2 : 1) * sizeof **r);
    (*r)[(*n)++] = q;
  }
}
static void one_stretch(Work *w, const int *list, int n, int *rank) {   // list: the buildings, most route first; rank: group -> its place in tower[]
  int weaks = 0, gones = 0, np = 0;
  for (int k = 0; k < n; k++) { weaks += G[list[k]].weaks; gones += G[list[k]].gones; }
  Part *weak = need((weaks + 1) * sizeof *weak), *gone = need((gones + 1) * sizeof *gone);
  int *of = need((n + 1) * sizeof(int)), *order = need((n + 1) * sizeof(int)), a = 0, b = 0;   // of: building -> the first one of its obstacle
  for (int k = 0; k < n; k++) {
    const Group *g = G + list[k];
    of[k] = k;
    for (int i = 0; i < g->weaks; i++) weak[a++] = (Part){g->weak[i], k};
    for (int i = 0; i < g->gones; i++) gone[b++] = (Part){g->gone[i], k};
  }
  qsort(weak, weaks, sizeof *weak, by_from); qsort(gone, gones, sizeof *gone, by_from);
  double end = 0;
  for (int i = 0; i < weaks; i++) {
    if (i && weak[i].r.from - end <= STRIP_GAP_M) {
      int x = of[weak[i - 1].k], y = of[weak[i].k], to = mini(x, y);
      if (x != y) for (int k = 0; k < n; k++) if (of[k] == x || of[k] == y) of[k] = to;
    }
    end = fmax(end, weak[i].r.to);
  }
  Peak *peak = need((n + 1) * sizeof *peak);   // by its first building; the others stay empty
  for (int k = 0; k < n; k++) {
    const Group *g = G + list[k];
    Peak *p = peak + of[k];
    if (of[k] == k) { order[np++] = k; *p = (Peak){.db = g->db, .fix = g->fix, .worst = g->worst, .worst_link = g->worst_m}; }
    p->towers++; p->len += g->len; p->lost += g->lost; p->db = fmax(p->db, g->db); p->fix = fmax(p->fix, g->fix);
    if (g->worst_m < p->worst_link) { p->worst = g->worst; p->worst_link = g->worst_m; }
  }
  P_ = peak; qsort(order, np, sizeof *order, by_peak);
  w->peak = need((np + 1) * sizeof *w->peak); w->peaks = np;
  w->tower = need((n + 1) * sizeof *w->tower);
  for (int i = 0; i < np; i++) {
    Peak *p = w->peak + i;
    *p = peak[order[i]]; p->first = w->towers;
    join_runs(&p->weak, &p->weaks, weak, weaks, of, order[i]); join_runs(&p->gone, &p->gones, gone, gones, of, order[i]);
    for (int k = 0; k < n; k++) {
      if (of[k] != order[i]) continue;
      const Group *g = G + list[k];
      rank[list[k]] = w->towers;
      Tower *t = w->tower + w->towers++;
      *t = (Tower){.lat = g->lat, .lon = g->lon, .H = g->e.H, .db = g->db, .len = g->len, .peak = i};
      if (g->shape < 0) continue;
      const Shape *s = shapes + g->shape;
      int c = s->rings ? s->ring[s->rings - 1] : 0;
      t->rings = s->rings;
      t->outline = memcpy(need((c + 1) * sizeof *t->outline), s->at, c * sizeof(Pt)); t->ring = memcpy(need((s->rings + 1) * sizeof(int)), s->ring, s->rings * sizeof(int));
    }
  }
  free(weak); free(gone); free(of); free(order); free(peak);
}

typedef struct { int next, g; int64_t a, b; } Cell;   // groups by square of MERGE_M
void obstacles_do(Work *w, bool (*old)(int)) {
  const Mission *M = w->M;
  const Radio *R = RADIOS + w->c.radio;
  int n = M->n, rays = w->L->rays, nb = 0, ne = 0, ng = 0;
  double ky = 110574, kx = 111320 * cos(M->home_lat * PI / 180);
  w->of = need(n * sizeof *w->of);
  for (int j = 0; j < n; j++) w->of[j] = -1;
  int *at = need((rays + 1) * sizeof(int));   // ray -> its place in bad[], + 1
  Bad *bad = need((rays + 1) * sizeof *bad);
  #define STEP(j) ((M->d[mini((j) + 1, n - 1)] - M->d[maxi((j) - 1, 0)]) / 2)
  #define RUINED(j) (w->link[j] >= 0 && w->links[w->link[j]].st >= 1)
  for (int j = 0; j < n; j++) {   // only the rays that decide a weak or lost sample
    if (!RUINED(j)) continue;
    int k = w->link[j];
    if (!at[k]) { at[k] = ++nb; bad[nb - 1] = (Bad){.k = k, .st = w->links[k].st, .main = -1}; }
    bad[at[k] - 1].metres += STEP(j);
  }
  Spot *edge = need((nb + 1) * sizeof *edge);
  int *of = need((nb + 1) * sizeof(int)), *order = need((nb + 1) * sizeof(int));
  for (int i = 0; i < nb; i++) {
    const Link *a = w->links + bad[i].k;
    if (!known(a->edge)) continue;
    double f = a->edge / a->D;
    Spot e = {M->home_lat + (M->lat[a->ray] - M->home_lat) * f, M->home_lon + (M->lon[a->ray] - M->home_lon) * f, a->H, knife(a->v), 0, 0, (int)floor(a->H + .5)};
    e.klat = llround(e.lat * 1e6); e.klon = llround(e.lon * 1e6);
    int p = ne++;   // strongest edge first; equal: as they come
    edge[p] = e; of[p] = i; order[p] = p;
  }
  for (int gap = 1; gap < ne; gap *= 2) {   // merge sort: keeps the order of equal ones
    int *o = need(ne * sizeof(int));
    for (int a = 0; a < ne; a += 2 * gap) for (int i = a, m = mini(a + gap, ne), k = m, e = mini(a + 2 * gap, ne), q = a; q < e; q++)
      o[q] = k >= e || (i < m && edge[order[i]].db >= edge[order[k]].db) ? order[i++] : order[k++];
    free(order); order = o;
  }
  ask_shapes(edge, ne, w->seq, old);
  if (old(w->seq)) { free(at); free(bad); free(edge); free(of); free(order); return; }
  int buckets = 4096, *head = need(buckets * sizeof(int));
  Cell *cell = need((ne + 1) * sizeof *cell); int cells = 0;
  G = need((ne + 1) * sizeof *G);
  #define SQUARE(a, b) (int)((u32)((a) * 73856093 ^ (b) * 19349663) % (u32)buckets)
  for (int o = 0; o < ne; o++) {
    int i = order[o], g = -1;
    const Spot *e = edge + i;
    int64_t cx = (int64_t)floor(e->lon * kx / MERGE_M), cy = (int64_t)floor(e->lat * ky / MERGE_M);
    Mark *m = mark_of(e->klat, e->klon, e->kh, false);
    int on = m ? m->shape : -1;
    if (on >= 0) for (int k = 0; k < ng && g < 0; k++) {
      if (G[k].shape < 0) continue;
      const Shape *s = shapes + G[k].shape;
      bool same = s->top == shapes[on].top;
      for (int p = 0; p < s->nparts && !same; p++) same = s->parts[p] == m->seed;
      if (same) g = k;
    }
    if (g < 0) {   // where the building is not known: the oldest group within MERGE_M. A known building never joins another one
      for (int64_t a = cx - 1; a <= cx + 1; a++) for (int64_t b = cy - 1; b <= cy + 1; b++) for (int c = head[SQUARE(a, b)]; c; c = cell[c - 1].next) {
        Cell *q = cell + c - 1;
        if (q->a != a || q->b != b || (on >= 0 && G[q->g].shape >= 0) || (g >= 0 && q->g >= g)) continue;
        if (metres_between(G[q->g].first_lat, G[q->g].first_lon, e->lat, e->lon) <= MERGE_M) g = q->g;
      }
      if (g >= 0 && on >= 0) { G[g].shape = on; G[g].lat = shapes[on].lat; G[g].lon = shapes[on].lon; }
    }
    if (g < 0) {
      g = ng++;
      G[g] = (Group){.e = *e, .first_lat = e->lat, .first_lon = e->lon, .lat = on >= 0 ? shapes[on].lat : e->lat, .lon = on >= 0 ? shapes[on].lon : e->lon,
                     .high = -INFINITY, .fix = -INFINITY, .db = e->db, .shape = on, .worst = -1};
      cell[cells++] = (Cell){head[SQUARE(cx, cy)], g, cx, cy}; head[SQUARE(cx, cy)] = cells;
    }
    Group *q = G + g;
    bad[of[i]].main = g; bad[of[i]].main_db = e->db;
    if (q->mark_n == q->mark_room) q->mark = grow(q->mark, (q->mark_room = q->mark_room * 2 + 8) * sizeof(int));
    q->mark[q->mark_n++] = i; q->high = fmax(q->high, e->H);
  }
  blockers(bad, nb, ng, edge, w, R);
  for (int j = 0; j < n; j++) {
    if (!RUINED(j)) continue;
    int b = bad[at[w->link[j]] - 1].by;
    if (b < 0) continue;   // weak only from distance, no building in the way
    const Link *a = w->links + w->link[j];
    Group *g = G + b;
    double step = STEP(j);
    g->len += step; if (a->st == 2) g->lost += step;
    g->fix = fmax(g->fix, a->full);
    if (g->worst < 0 || a->m < g->worst_m) { g->worst = j; g->worst_m = a->m; }
    stretch_of(&g->weak, &g->weaks, M->d[j]);
    if (a->st == 2) stretch_of(&g->gone, &g->gones, M->d[j]);
  }
  int *peak = need((ng + 1) * sizeof(int)), np = 0, *rank = need((ng + 1) * sizeof(int));
  for (int i = 0; i < ng; i++) { rank[i] = -1; if (G[i].len > LEAST_M) peak[np++] = i; }
  qsort(peak, np, sizeof *peak, by_len);
  for (int k = np - 1; k > 0; k--) {   // a few metres beside a part that a bigger one blocks: the same part
    const Group *g = G + peak[k];
    if (g->len >= SLIVER_M) continue;
    bool all = true;
    for (int i = 0; i < g->weaks && all; i++) { bool some = false; for (int o = 0; o < np && !some; o++) some = o != k && beside(g->weak[i], G + peak[o]); all = some; }
    if (all) { memmove(peak + k, peak + k + 1, (np - k - 1) * sizeof *peak); np--; }
  }
  one_stretch(w, peak, np, rank);
  for (int j = 0; j < n; j++) if (RUINED(j)) { int b = bad[at[w->link[j]] - 1].by; if (b >= 0) w->of[j] = (int16_t)rank[b]; }
  for (int i = 0; i < ng; i++) { free(G[i].mark); free(G[i].xy); free(G[i].on); free(G[i].weak); free(G[i].gone); }
  free(G); G = NULL; free(peak); free(rank); free(head); free(cell); free(at); free(bad); free(edge); free(of); free(order);
}
