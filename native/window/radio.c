// The radio link along the rays, and the route's clearances: the same numbers as the page (static/app.js: linkMargins(),
// clearances(), exactProfile()); test/test_window.py compares them.
#include "win.h"

const Radio RADIOS[3] = {{"2.4G control", 2440, 20, 2, 2, -108}, {"915M control", 915, 24, 2, 2, -112}, {"5.8G video", 5800, 23, 2, 3, -90}};
#define IGNORE_M 10.
#define BLOCK 16

double knife(double v) { return v > -.78 ? 6.9 + 20 * log10(sqrt((v - .1) * (v - .1) + 1) + v - .1) : 0; }
int link_percent(double m) { return (int)floor(100 * exp(-pow(10, -m / 10)) + .5); }
static inline double bulge(double x, double D) { return x * (D - x) / 1.7e7; }   // 2 x 8,500 km: earth radius with refraction

// One ray while it is worked on: its heights (dm) with 32 bits, and the highest place of every BLOCK steps.
typedef struct { int32_t *h; double *top; int n, room; double step, end; bool incomplete; } Ray;
static void ray_free(Ray *r) { free(r->h); free(r->top); }
static void ray_set(Ray *r, const Prof *p) {
  int n = p->n, m = (n + BLOCK - 1) / BLOCK;
  if (r->room < n) { r->room = n + 256; r->h = grow(r->h, r->room * sizeof *r->h); r->top = grow(r->top, (r->room / BLOCK + 2) * sizeof *r->top); }
  r->n = n; r->step = p->step; r->end = p->end; r->incomplete = false;
  bool gap = false;
  if (p->h16) for (int i = 0; i < n; i++) r->h[i] = p->h16[i]; else for (int i = 0; i < n; i++) r->h[i] = p->h32[i] <= GAP_DM ? GAP_DM : p->h32[i];
  int32_t before = GAP_DM;
  for (int q = 0; q < m; q++) {
    int from = q * BLOCK, to = mini(from + BLOCK, n);
    int32_t high = before, low = 0;
    for (int i = from; i < to; i++) { if (r->h[i] > high) high = r->h[i]; if (r->h[i] < low) low = r->h[i]; }
    before = r->h[to - 1]; gap |= low <= GAP_DM;
    double x1 = from * r->step, x2 = x1 + BLOCK * r->step;
    r->top[q] = high / 10. + bulge(x2 < r->end / 2 ? x2 : x1 > r->end / 2 ? x1 : r->end / 2, r->end) + .001;
  }
  // missing terrain must never read as 0 m; only next to both ends it does not matter
  if (gap) for (int k = 0; k < n; k++) if (r->h[k] <= GAP_DM && fmin((k + 1) * r->step, r->end) > IGNORE_M && k * r->step < r->end - IGNORE_M) r->incomplete = true;
}
typedef struct { double v, x, height, H; int k; } Edge;
static bool too_low(double top, double x1, double x2, double dA, double hA, double dB, double slope, double lim) {   // tooLow() in app.js
  double a1 = x1 - dA, a2 = x2 - dA, over = top - hA - (slope > 0 ? slope * a1 : slope * a2);
  if (over <= 0 && lim > 0) return true;
  double p1 = a1 * (dB - x1), p2 = a2 * (dB - x2);
  if (over > 0) return lim > 0 && over * over < lim * (p1 < p2 ? p1 : p2) * (1 - 1e-9);
  double half = (dB - dA) / 2, p = a1 <= half && a2 >= half ? half * half : p1 > p2 ? p1 : p2;
  return -over * over < lim * p * (1 + 1e-9);
}
// Worst knife edge between two points of the path, as worstEdge() in app.js: at every boundary between two steps the
// higher of both; blocks of steps that cannot hold it are left out. first: where it was at another altitude.
static void worst_edge(Edge *o, const Ray *r, double D, double dA, double hA, double dB, double hB, double lam, double ignA, double ignB, int first) {
  *o = (Edge){-99, 0, 0, 0, -1};
  const int32_t *h = r->h;
  double step = r->step, left = dA + ignA, right = dB - ignB, slope = (hB - hA) / (dB - dA);
  int k0 = maxi(1, (int)fmin(floor(left / step), 1e9)), k1 = (int)fmin(r->n - 1, fmax(ceil(right / step), -1));
  while (k0 * step <= left) k0++;
  while (k1 * step >= right) k1--;
  int q0 = k0 / BLOCK, q1 = k1 < 0 ? -1 : k1 / BLOCK, start = first >= k0 && first <= k1 ? first / BLOCK : -1, bk = -1;
  double lim = 0;
  if (k1 >= k0) for (int i = start < 0 ? q0 : q0 - 1; i <= q1; i++) {
    int q = i < q0 ? start : i;
    if (i == start && i >= q0) continue;
    int a = q * BLOCK, from = maxi(a, k0), to = mini(a + BLOCK - 1, k1);
    if (bk >= 0 && too_low(r->top[q], from * step, to * step, dA, hA, dB, slope, lim)) continue;
    int32_t below = h[from - 1];
    for (int k = from; k <= to; k++) {
      int32_t v = h[k];
      double x = k * step, d1 = x - dA, p = d1 * (dB - x);
      double over = (v > below ? v : below) / 10. + x * (D - x) / 1.7e7 - hA - slope * d1, w = over < 0 ? -over * over : over * over;
      below = v;
      if (bk >= 0) {   // equal (within rounding): the one nearer to home
        double e = lim * p, same = 1e-12 * (e < 0 ? -e : e);
        if (w < e - same || (w <= e + same && k > bk)) continue;
      }
      bk = k; lim = w / p;
    }
  }
  if (bk >= 0) { o->x = bk * step; o->H = maxi(h[bk - 1], h[bk]) / 10.; }
  else {   // a whole short ray inside one step: its middle
    int k = (int)floor(left / step);
    if (dA != 0 || dB != D || !(left < right) || k >= r->n) return;
    o->x = (left + right) / 2; o->H = h[k] / 10.;
  }
  double d1 = o->x - dA, d2 = dB - o->x;
  o->k = bk; o->height = o->H + bulge(o->x, D);
  o->v = (o->height - hA - (hB - hA) * d1 / (dB - dA)) * sqrt(2 * (d1 + d2) / (lam * d1 * d2));
}
typedef struct { Edge main, near, far; double x, loss; } Seen;
static const Seen NEW = {{-99, 0, 0, 0, -1}, {-99, 0, 0, 0, -1}, {-99, 0, 0, 0, -1}, -1, 0};
static double margin_at(const Ray *r, double D, double A, const Radio *R, double B, Seen *s, double need_) {   // marginAt()
  double lam = 299.792458 / R->f, D3 = sqrt(D * D + (B - A) * (B - A));
  double free_ = D3 < 1 ? 0 : 20 * log10(D3 / 1000) + 20 * log10(R->f) + 32.44;
  worst_edge(&s->main, r, D, 0, A, D, B, lam, IGNORE_M, IGNORE_M, s->main.k);
  double loss = knife(s->main.v), top = R->tx + R->gt + R->gr - free_ - loss - R->sens;
  if (top < need_ - .001) return top;
  if (s->main.v > -.78) {
    if (s->x != s->main.x) {
      worst_edge(&s->near, r, D, 0, A, s->main.x, s->main.height, lam, IGNORE_M, 1, s->near.k);
      s->x = s->main.x; s->loss = knife(s->near.v);
    }
    worst_edge(&s->far, r, D, s->main.x, s->main.height, D, B, lam, 1, IGNORE_M, s->far.k);
    loss += s->loss + knife(s->far.v);
  }
  return R->tx + R->gt + R->gr - free_ - loss - R->sens;
}
static void link_one(Link *a, Ray *r, const Prof *p, double D, double home, double plan, const Radio *R) {
  *a = (Link){.D = D, .m = NONE, .edge = NONE, .H = NONE, .v = NONE, .lost = NONE, .full = NONE, .st = -1};
  if (p->n < 1) { r->n = 0; r->step = p->step > 0 ? p->step : 5; r->end = p->end; r->incomplete = false; } else ray_set(r, p);
  if (r->incomplete) return;
  Seen s = NEW;
  a->m = margin_at(r, D, home + HOME_AGL, R, plan, &s, -INFINITY);
  a->st = a->m < 0 ? 2 : a->m < WEAK_DB ? 1 : 0;
  if (s.main.v > -.78) { a->edge = s.main.x; a->H = s.main.H; a->v = s.main.v; }
}
#define TRIES 12
// The lowest altitude with a margin of `need_` dB, from 1 m above the ground to LINK_FLOOR_MAX (Link.floor()).
static double floor_of(Ray *r, const Link *a, double home, double plan, double ground, const Radio *R, double need_, Seen *s) {
  double lo = (known(ground) ? ground : 0) + 1, hi = LINK_FLOOR_MAX, A = home + HOME_AGL;
  if (a->m >= need_) {   // enough at the planned altitude: it is not above that
    if (plan <= lo || margin_at(r, a->D, A, R, lo, s, need_) >= need_) return lo;
    hi = plan;
  } else {               // not enough: it is above that
    lo = fmax(lo, plan);
    if (lo >= hi || margin_at(r, a->D, A, R, hi, s, need_) < need_) return INFINITY;
  }
  for (int i = 0; i < TRIES; i++) { double mid = (lo + hi) / 2; if (margin_at(r, a->D, A, R, mid, s, need_) >= need_) hi = mid; else lo = mid; }
  return hi;
}
void link_of(Link *a, const Prof *p, double D, double home, double plan, const Radio *R) { Ray r = {0}; link_one(a, &r, p, D, home, plan, R); ray_free(&r); }

// ---- the route
Source source_of(const char *name) { return !strcmp(name, "city") ? SRC_CITY : !strcmp(name, "ob") ? SRC_OB : SRC_MAX; }
static double wrap180(double v) { return v + 180 - 360 * floor((v + 180) / 360) - 180; }
void halfway(const Mission *M, int i, double *lat, double *lon) {
  double to = M->lon[i + 1] - M->lon[i], l = M->lon[i] + (fabs(to) > 180 ? wrap180(to) : to) / 2;
  *lat = (M->lat[i] + M->lat[i + 1]) / 2; *lon = fabs(l) > 180 ? wrap180(l) : l;
}
static double higher(double a, double b) { return !known(a) ? b : !known(b) ? a : fmax(a, b); }
static double obstacle(const Mission *M, int i, Source src) {   // obsFor(): top (m ASL) from the chosen buildings
  double g = M->ground[i], ob = M->ob[i], c = known(M->city_h[i]) && known(g) ? g + M->city_h[i] : NONE;
  if (src == SRC_OB || !M->cov[i]) return known(ob) ? higher(ob, g) : NONE;
  if (src == SRC_CITY && M->cov[i] == 2) return known(c) ? fmax(g, c) : NONE;
  return higher(higher(ob, g), c);
}
static double height_of(const Wp *w, const char *mode, double ground) { return !strcmp(mode, "asl") || (!strcmp(mode, "auto") && (w->p3 & 1)) ? w->alt : ground + w->alt; }
static void bar(Work *w, int *room, double from, double to, double top) {
  if (w->bars_n == *room) w->bars = grow(w->bars, (*room = *room * 2 + 256) * 3 * sizeof(float));
  float *b = w->bars + 3 * w->bars_n++;
  b[0] = (float)from; b[1] = (float)to; b[2] = (float)top;
}
static void route(Work *w) {
  Mission *M = w->M;
  int n = M->n, last = n - 1, room = 0;
  Source src = w->c.src;
  double **all[] = {&w->plan, &w->obs, &w->clr, &w->top, &w->from, &w->to};
  for (int k = 0; k < countof(all); k++) *all[k] = need(n * sizeof(double));
  w->st = need(n); w->wp_asl = need(M->wps * sizeof(double)); w->edit_asl = need((M->edits + 1) * sizeof(double)); w->wp_d = need(M->wps * sizeof(double));
  for (int i = 0; i < M->wps; i++) w->wp_asl[i] = height_of(M->wp + i, w->c.alt_mode, w->ground);
  for (int i = 0; i < M->edits; i++) w->edit_asl[i] = height_of(M->edit + i, w->c.alt_mode, w->ground);
  int *worst = w->leg_worst = need(M->wps * sizeof(int));
  for (int i = 0; i < M->wps; i++) worst[i] = -1;
  w->min = INFINITY;
  for (int i = 0; i < n; i++) {
    int leg = M->leg[i], next = mini(leg + 1, M->wps - 1);
    double a = w->wp_asl[leg], obs = w->obs[i] = obstacle(M, i, src), plan = w->plan[i] = a + (w->wp_asl[next] - a) * M->t[i], clr = w->clr[i] = known(obs) ? plan - obs : NONE;
    w->st[i] = !known(clr) ? 1 : clr < 0 ? 2 : clr < w->c.margin ? 1 : 0;
    w->cov[M->cov[i]]++; w->wp_d[next] = fmax(w->wp_d[next], M->d[i]);
    if (M->cov[i] && M->suspect[i] > w->suspect) w->suspect = M->suspect[i];
    if (!known(clr)) { w->missing++; continue; }
    if (clr < w->min) w->min = clr;
    if (worst[leg] < 0 || clr < w->clr[worst[leg]]) worst[leg] = i;
  }
  for (int i = 0; i < M->wps; i++) if (worst[i] >= 0 && w->st[worst[i]]) { w->worst_legs++; w->unsafe_legs += w->st[worst[i]] == 2; }
  // what the route line itself crosses, for the graph (exactProfile())
  for (int i = 0; i < n; i++) {
    double a = w->from[i] = i ? w->to[i - 1] : M->d[i], b = w->to[i] = i < last ? (M->d[i] + M->d[i + 1]) / 2 : M->d[i];
    if (!M->exact) w->top[i] = w->obs[i];
    else {
      bool city = src != SRC_OB && M->cov[i] >= 1, ob = !city || M->cov[i] == 1 || src == SRC_MAX;
      w->top[i] = ob ? higher(known(M->ob_line[i]) ? M->ob_line[i] : M->ob[i], M->ground[i]) : M->ground[i];
    }
    if (known(w->top[i])) bar(w, &room, a, b, w->top[i]);
  }
  if (M->exact && src != SRC_OB) for (int c = 0, i = 0; c < M->crossings; c++) {
    double d0 = M->crossed[c][0], d1 = M->crossed[c][1], h = M->crossed[c][2];
    while (i < last && w->to[i] < d0) i++;
    for (int j = i; j <= last && w->from[j] <= d1; j++) {
      if (!M->cov[j] || !known(M->ground[j])) continue;
      double from = fmax(d0, w->from[j]), to = fmin(d1, w->to[j]), top = M->ground[j] + h;
      if (to < from) continue;
      bar(w, &room, from, to, top);
      if (!known(w->top[j]) || top > w->top[j]) w->top[j] = top;
    }
  }
}
typedef struct { Work *w; bool (*old)(int); SDL_atomic_t next; const Radio *R; bool floors; } Rays;
static int some_rays(void *data) {
  Rays *q = data;
  Work *w = q->w; Mission *M = w->M; Los *L = w->L;
  Ray r = {0};
  double kx = 111320 * cos(M->home_lat * PI / 180), ky = 110574;
  for (;;) {
    int from = SDL_AtomicAdd(&q->next, 64);
    if (from >= L->rays || q->old(w->seq)) break;
    for (int k = from; k < mini(from + 64, L->rays); k++) {
      int j = L->ray[k];
      Link *a = w->links + k;
      double dx = (M->lon[j] - M->home_lon) * kx, dy = (M->lat[j] - M->home_lat) * ky, D = fmax(hypot(dx, dy), 1);
      link_one(a, &r, &L->prof[w->c.src][k], D, w->home, w->plan[j], q->R);
      a->ray = j;
      if (r.incomplete) continue;
      Seen s = NEW;
      a->lost = floor_of(&r, a, w->home, w->plan[j], M->ground[j], q->R, 0, &s);
      s = NEW;
      a->full = floor_of(&r, a, w->home, w->plan[j], M->ground[j], q->R, WEAK_DB, &s);
    }
  }
  ray_free(&r);
  return 0;
}
static bool radio(Work *w, bool (*old)(int)) {
  Mission *M = w->M; Los *L = w->L;
  for (int k = 0; k < L->rays; k++) if (L->ray[k] < 0 || L->ray[k] >= M->n || (k && L->ray[k] <= L->ray[k - 1])) return false;   // of another check
  w->links = need((L->rays + 1) * sizeof(Link)); w->link = need(M->n * sizeof(int)); w->lst = need(M->n);
  Rays q = {.w = w, .old = old, .R = RADIOS + w->c.radio};
  SDL_Thread *t[7]; int threads = L->rays > 400 ? mini(SDL_GetCPUCount() - 1, countof(t)) : 0;   // and this one
  for (int i = 0; i < threads; i++) t[i] = SDL_CreateThread(some_rays, "rays", &q);
  some_rays(&q);
  for (int i = 0; i < threads; i++) if (t[i]) SDL_WaitThread(t[i], NULL);
  if (old(w->seq)) return false;
  w->low = INFINITY; w->lost_at = -1;
  for (int j = 0, k = 0; j < M->n; j++) {   // between two rays the worse one
    if (!L->rays) { w->link[j] = -1; w->unknown++; continue; }
    while (k < L->rays - 1 && L->ray[k + 1] <= j) k++;
    int b = L->ray[k] == j || k == L->rays - 1 ? k : k + 1;
    double x = w->links[k].m, y = w->links[b].m;
    int of = w->link[j] = !known(x) ? k : !known(y) ? b : x <= y ? k : b;
    double m = w->links[of].m;
    if (!known(m)) { w->unknown++; w->lst[j] = 1; continue; }
    w->lst[j] = (u8)w->links[of].st;
    if (m < w->low) w->low = m;
    if (w->lst[j]) w->weak++;
    if (w->lst[j] == 2 && w->lost_at < 0) w->lost_at = j;
  }
  return true;
}
Work *work_do(int seq, Mission *m, Los *l, const Choice *c, bool (*old)(int)) {
  Work *w = need(sizeof *w);
  w->seq = seq; w->M = mission_keep(m); w->L = los_keep(l); w->c = *c; w->lost_at = -1;
  w->home = known(c->home_alt) ? c->home_alt : m->home;
  w->ground = known(m->home) ? m->home : w->home;
  if (!known(w->home)) return w;   // no home altitude: the window says so
  route(w);
  w->floors = l && radio(w, old);
  if (!w->floors && w->L) { los_drop(w->L); w->L = NULL; }
  if (old(seq)) { work_drop(w); return NULL; }
  if (w->L) obstacles_do(w, old);
  if (old(seq)) { work_drop(w); return NULL; }
  return w;
}
void work_drop(Work *w) {
  if (!w) return;
  for (int i = 0; i < w->peaks; i++) { free(w->peak[i].weak); free(w->peak[i].gone); }
  for (int i = 0; i < w->towers; i++) { free(w->tower[i].outline); free(w->tower[i].ring); }
  free(w->peak); free(w->tower); free(w->of); free(w->plan); free(w->obs); free(w->clr); free(w->top); free(w->from); free(w->to); free(w->st); free(w->bars);
  free(w->wp_asl); free(w->edit_asl); free(w->wp_d); free(w->leg_worst); free(w->links); free(w->link); free(w->lst);
  mission_drop(w->M); los_drop(w->L); free(w);
}
