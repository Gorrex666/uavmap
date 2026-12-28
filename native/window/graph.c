// The height graph at the foot of the window: buildings, alert level, plan, radio lines, obstacles; the UAV and the
// mouse lie on top of it. Drawn as the page's (static/app.js: draw() and what it calls).
#include "ui.h"
#define GR 10.                         // the plot ends this far from the right
#define STEP_PX 3.                     // radio lines: one point every this many pixels (the worst of the route in it)
#define LABEL_PX 250.
#define LABEL_ROOM 100.                // between the middles of two labels
#define GAP_PX 60.
#define LINE_W 3.                      // the flight line
#define UNDER 16.                      // the obstacles' numbers: this far under it, it stays in view
Thing GRAPH_UAV = {.sub = true}, HOVER_T, SEL_T;
Board TIP;
static Pic *pic; static bool stale = true;
static double GX = 150, W_, H_, top, bottom, high, low_;
static bool compare;
static int hover = -1;

static double X(double d) { return GX + (W_ - GX - GR) * d / (M->total > 0 ? M->total : 1); }
static double Y(double v) { return H_ - 20 - (H_ - 30) * (v - bottom) / (top - bottom); }
static void scale_of(void) {   // the highest and lowest of what is always shown
  high = -INFINITY; low_ = INFINITY;
  #define SEE(v) do { double v_ = (v); if (known(v_)) { if (v_ > high) high = v_; if (v_ < low_) low_ = v_; } } while (0)
  for (int i = 0; i < M->n; i++) { SEE(W->plan[i]); SEE(W->obs[i] + W->c.margin); SEE(W->top[i]); if (compare) SEE(M->ob[i]); }
}
static bool ends(void) {   // the heights at the top and the foot; true: other ones than before
  double hi = high, lo = low_, t = top, b = bottom;
  if (ON_GRAPH) { hi = fmax(hi, ON_ASL); lo = fmin(lo, ON_ASL); }
  top = ceil((hi + 10) / 10) * 10; bottom = fmin(0, floor(lo / 10) * 10);
  return t != top || b != bottom;
}
static bool leg_end(int i) { return (M->leg[i] == 0 && M->t[i] == 0) || M->t[i] == 1; }
static void dash(plutovg_canvas_t *g, double on, double off) { float d[2] = {(float)(on * K), (float)(off * K)}; if (on > 0) plutovg_canvas_set_dash_array(g, d, 2); else plutovg_canvas_set_dash_array(g, NULL, 0); }

typedef struct { double a, b, max; } Part;
typedef struct { Part part[64]; int parts; double run[1024][2]; int runs; } Over;   // part: the labels, run: the bars at the top edge
static void radio_pen(plutovg_canvas_t *g, bool full) {   // the signs of the flight line below them
  ink(g, T.floor, 1); plutovg_canvas_set_line_width(g, (float)((full ? 1.4 : 2 * DOT_R0) * K));
  plutovg_canvas_set_line_cap(g, full ? PLUTOVG_LINE_CAP_BUTT : PLUTOVG_LINE_CAP_ROUND); plutovg_canvas_set_line_join(g, PLUTOVG_LINE_JOIN_ROUND);
  if (full) dash(g, DASH, GAP_MIN); else dash(g, .01, DOT_EVERY - .01);
}
static void radio_line(plutovg_canvas_t *g, bool full, Over *o) {
  // the highest in each stretch (you need to be above the worst of it) of the rays that decide its samples, nothing smoothed:
  // where it crosses the flight line, that one's own signs change too. Above the top it is cut and marked there
  int bins = (int)((W_ - GX) / STEP_PX) + 2;
  double *v = need(bins * sizeof *v);
  for (int k = 0; k < bins; k++) v[k] = -INFINITY;
  o->parts = o->runs = 0;
  for (int j = 0; j < M->n; j++) {
    int k = mini(bins - 1, maxi(0, (int)((X(M->d[j]) - GX) / STEP_PX)));
    const Link *a = W->link[j] < 0 ? NULL : W->links + W->link[j];
    if (!a || !known(a->m) || !known(v[k])) v[k] = NONE; else v[k] = fmax(v[k], full ? a->full : a->lost);   // terrain missing: the line is broken there
  }
  plutovg_canvas_save(g); radio_pen(g, full); plutovg_canvas_new_path(g);
  bool pen = false, was_up = false; int k0 = -1, k1 = -1;
  for (int k = 0; k <= bins; k++) {
    bool end = k == bins, none = !end && v[k] == -INFINITY, up = !end && !none && v[k] > top;
    if (none) continue;
    if (k0 >= 0 && (end || !known(v[k]) || (k - k1) * STEP_PX > GAP_PX)) {   // no more above the graph near here: labels, one per LABEL_PX
      double a = GX + k0 * STEP_PX, b = GX + (k1 + 1) * STEP_PX; int n = maxi(1, (int)floor((b - a) / LABEL_PX + .5));
      for (int i = 0; i < n && o->parts < countof(o->part); i++) {
        double pa = a + i * (b - a) / n, pb = pa + (b - a) / n, m = -INFINITY;
        for (int q = k0; q <= k1; q++) { double x = GX + (q + .5) * STEP_PX; if (v[q] > top && x >= pa - .01 && x <= pb + .01) m = fmax(m, v[q]); }
        if (m > -INFINITY) o->part[o->parts++] = (Part){pa, pb, m};
      }
      k0 = -1;
    }
    if (end) break;
    if (!known(v[k])) { pen = was_up = false; continue; }
    double x = GX + (k + .5) * STEP_PX, y = Y(fmin(v[k], top));
    if (pen && !(up && was_up)) plutovg_canvas_line_to(g, (float)(x * K), (float)(y * K)); else plutovg_canvas_move_to(g, (float)(x * K), (float)(y * K));   // up to the top edge, and down from it
    if (up) {
      if (was_up && o->runs) o->run[o->runs - 1][1] = x + STEP_PX / 2;
      else if (o->runs < countof(o->run)) { o->run[o->runs][0] = x - STEP_PX / 2; o->run[o->runs++][1] = x + STEP_PX / 2; }
      if (k0 < 0) k0 = k;
      k1 = k;
    }
    pen = true; was_up = up;
  }
  plutovg_canvas_stroke(g); plutovg_canvas_restore(g);
  free(v);
}
static void triangle(Page *d, double x, double y, int number) {
  plutovg_canvas_t *g = d->p->g; char t[12];
  plutovg_canvas_new_path(g);
  plutovg_canvas_move_to(g, (float)(x * K), (float)((y - 9) * K)); plutovg_canvas_line_to(g, (float)((x + 8.5) * K), (float)((y + 6) * K)); plutovg_canvas_line_to(g, (float)((x - 8.5) * K), (float)((y + 6) * K));
  plutovg_canvas_close_path(g); ink(g, PEAK, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(1.5 * K)); plutovg_canvas_stroke(g);
  if (number) ptext(d, SANSB, 9, x, y + 4.5, 0xffffff, MIDDLE, say_to(t, sizeof t, "%d", number));
}
static void radio_sample(plutovg_canvas_t *g, double y, bool full) {
  plutovg_canvas_save(g); plutovg_canvas_clip_rect(g, (float)(8 * K), (float)((y - 8) * K), (float)(22 * K), (float)(16 * K));
  radio_pen(g, full); plutovg_canvas_new_path(g);   // dashes: the ends of two
  plutovg_canvas_move_to(g, (float)((full ? 2 : 10) * K), (float)(y * K)); plutovg_canvas_line_to(g, (float)(36 * K), (float)(y * K));
  plutovg_canvas_stroke(g); plutovg_canvas_restore(g);
}
static void legend(Page *d) {
  plutovg_canvas_t *g = d->p->g;
  double y = 14;
  #define ITEM(name, ...) do { if (y <= H_ - 26) { __VA_ARGS__; ptext(d, SANS, 11, 36, y + 4, T.legend, LEFT, name); } y += 16; } while (0)
  #define STROKE(c, a, w, x0, x1) do { ink(g, c, a); line(g, (x0) * K, y * K, (x1) * K, y * K, (w) * K); } while (0)
  ITEM(W->L ? "full signal" : "plan", signal_sample(g, 8, y, 22, LINE_W, 0, 0));
  if (W->L) { ITEM("weak signal", signal_sample(g, 8, y, 22, LINE_W, 1, 0)); ITEM("lost signal", signal_sample(g, 8, y, 22, LINE_W, 2, 0)); }
  ITEM("too close", signal_sample(g, 8, y, 22, LINE_W, 0, 1)); ITEM("would hit", signal_sample(g, 8, y, 22, LINE_W, 0, 2));
  ITEM("building", prect(d, 15, y - 6, 8, 12, 0xe53935, .75));
  ITEM("alert level", prect(d, 8, y - 1, 22, 2, 0xfb8c00, 1));
  if (W->L) {
    ITEM("weak below", radio_sample(g, y, true));
    ITEM("lost below", radio_sample(g, y, false));
  }
  if (compare) ITEM("Open Bldgs", dash(g, 3, 3); STROKE(0x607d8b, .9, 1, 8, 30); dash(g, 0, 0));
  if (W->peaks) ITEM("radio obstacle", triangle(d, 19, y + 3, 0));
  ITEM("UAV", plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)(19 * K), (float)(y * K), (float)(5 * K)); ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(4 * K)); plutovg_canvas_stroke_preserve(g);
    ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, (float)(2 * K)); plutovg_canvas_stroke(g));
  ptext(d, SANS, 11, GX - 40, H_ - 6, T.grid_text, LEFT, "m ASL");
}
static void paint(void) {
  Page d = {pic, K, 0, 0};
  plutovg_canvas_t *g = pic->g;
  char t[40];
  pic_clear(pic, NULL, 0xff000000 | T.chart);
  prect(&d, 0, 0, W_, 1, T.chart_line, 1);
  if (!SHOWN) return;
  for (int i = 0; i <= 4; i++) {
    double v = bottom + (top - bottom) * i / 4, at = M->total * i / 4;
    prect(&d, GX, Y(v) - .5, W_ - GR - GX, 1, T.grid, T.grid_alpha);
    ptext(&d, SANS, 11, GX - 5, Y(v) + 4, T.grid_text, RIGHT, say_to(t, sizeof t, "%.0f", floor(v + .5)));
    ptext(&d, SANS, 11, fmax(GX + 2, fmin(X(at) - 12, W_ - 42)), H_ - 6, T.grid_text, LEFT, say_to(t, sizeof t, "%.1f km", at / 1000));
  }
  // what the route line crosses: thousands of bars, a column of dots each. The highest of a dot column, as they lie on each other
  int foot = (int)(Y(bottom) * K), w = pic->w;
  float *tall = need(w * sizeof *tall);
  for (int x = 0; x < w; x++) tall[x] = -INFINITY;
  for (int i = 0; i < W->bars_n; i++) {
    const float *b = W->bars + 3 * i;
    int x0 = maxi(0, (int)(X(b[0]) * K)), x1 = maxi(x0 + 1, (int)(X(b[1]) * K));
    for (int x = x0; x < x1 && x < w; x++) if (b[2] > tall[x]) tall[x] = b[2];
  }
  u32 back = T.chart, col = 0xff000000;
  for (int s = 0; s < 24; s += 8) col |= (u32)((back >> s & 255) * .4 + (0xe53935 >> s & 255) * .6) << s;
  for (int x = 0; x < w; x++) if (tall[x] > bottom) for (int y = maxi(0, (int)(Y(tall[x]) * K)); y < foot; y++) pic->px[(size_t)y * w + x] = col;
  free(tall);
  // alert level: the tallest within the corridor, and the margin (what UNSAFE and CAUTION use)
  for (int i = 0, n = M->n; i < n;) {
    int k = i;
    while (k + 1 < n && W->obs[k + 1] == W->obs[i]) k++;
    if (known(W->obs[i])) { double x = X(W->from[i]); prect(&d, x, floor(Y(W->obs[i] + W->c.margin)), fmax(X(W->to[k]) - x, .6), 2, 0xfb8c00, 1); }
    i = k + 1;
  }
  if (compare) {
    ink(g, 0x607d8b, .9); plutovg_canvas_set_line_width(g, (float)K); dash(g, 3, 3); plutovg_canvas_new_path(g);
    bool pen = false; double last = -9;
    for (int i = 0; i < M->n; i++) {
      if (!known(M->ob[i])) { pen = false; continue; }
      double x = X(M->d[i]);
      if (pen && x - last < .5 && i < M->n - 1) continue;
      last = x;
      if (pen) plutovg_canvas_line_to(g, (float)(x * K), (float)(Y(M->ob[i]) * K)); else plutovg_canvas_move_to(g, (float)(x * K), (float)(Y(M->ob[i]) * K));
      pen = true;
    }
    plutovg_canvas_stroke(g); dash(g, 0, 0);
  }
  if (W->L) {   // radio: below the dotted line it is lost (dots), below the dashed one weak (dashes)
    static Over lost, full;
    radio_line(g, false, &lost); radio_line(g, true, &full);
    double y = Y(top);
    for (int i = 0; i < lost.runs; i++) { double a = fmax(lost.run[i][0], GX), b = fmin(lost.run[i][1], W_ - GR); prect(&d, a, y, fmax(2, b - a), 3, T.floor, 1); }
    for (int i = 0; i < full.runs; i++) { double a = fmax(full.run[i][0], GX), b = fmin(full.run[i][1], W_ - GR); prect(&d, a, y, fmax(2, b - a), 2, T.floor, .6); }
    for (int f = 0; f < 2; f++) for (int i = 0; i < (f ? &full : &lost)->parts; i++) {
      Part *p = (f ? &full : &lost)->part + i;
      bool there = false;
      for (int k = 0; f && k < lost.parts; k++) there |= fabs(lost.part[k].a + lost.part[k].b - p->a - p->b) < 2 * LABEL_ROOM;
      if (there) continue;
      say_to(t, sizeof t, p->max == INFINITY ? "%s ↑>1000 m" : "%s ↑%.0f m", f ? "full" : "lost", floor(p->max + .5));
      double wide = pwide(&d, SANS, 11, t), a = fmax(p->a, GX), b = fmin(p->b, W_ - GR);
      double x = fmin(fmax((a + b) / 2, GX + wide / 2 + 2), W_ - GR - wide / 2 - 2);
      prect(&d, x - wide / 2 - 2, y + 4, wide + 4, 13, T.chart, 1);   // the lines pass behind it
      ptext(&d, SANS, 11, x, y + 14, T.legend, MIDDLE, t);
    }
  }
  signal_graph(g, W, X, Y, LINE_W, box(0, 0, pic->w, pic->h));
  for (int i = 0; i < M->n; i++) if (leg_end(i)) { ink(g, T.tick, 1); line(g, X(M->d[i]) * K, (Y(W->plan[i]) - 6) * K, X(M->d[i]) * K, (Y(W->plan[i]) + 6) * K, 1.2 * K); }
  for (int i = 0; i < M->n; i++) if (leg_end(i))
    text_edge(pic, SANSB, (float)(15 * K), (float)(fmax(GX + 8, fmin(X(M->d[i]), W_ - 18)) * K), (float)((fmax(18, Y(W->plan[i]) - 6) - 3) * K), T.line[0], T.num_edge, (float)(4 * K), MIDDLE, say_to(t, sizeof t, "%d", wp_number(M->t[i] == 0 ? 0 : M->leg[i] + 1)));
  // numbered triangles where the link is worst behind each obstacle, under the flight line; one that would lie on a worse one is left out
  double *taken = need((W->peaks + 1) * sizeof *taken); int n = 0;
  for (int k = 0; k < W->peaks; k++) {
    double x = X(M->d[W->peak[k].worst]); bool there = false;
    for (int i = 0; i < n; i++) there |= fabs(taken[i] - x) < 14;
    if (there) continue;
    taken[n++] = x; triangle(&d, x, fmin(Y(W->plan[W->peak[k].worst]) + UNDER, H_ - 27), k + 1);
  }
  free(taken);
  legend(&d);
}
static void fresh(void) {   // the picture as it has to be now
  if (empty(CHART)) return;
  bool size = pic_fit(&pic, CHART.w, CHART.h);
  if (!stale && !size) return;
  W_ = CHART.w / K; H_ = CHART.h / K;
  if (SHOWN) {
    compare = S.compare && W->c.src != SRC_OB;
    Page d = {pic, K, 0, 0};
    GX = ceil(36 + pwide(&d, SANS, 11, "radio obstacle") + 8 + pwide(&d, SANS, 11, "8888") + 6);
    scale_of(); ends();
  }
  paint(); stale = false;
}
void graph_stale(void) {
  stale = true; stain(CHART);
  if (hover >= 0 && (!SHOWN || hover >= M->n)) graph_leave();
  graph_uav();
}
static void at_line(int i, double *x) { *x = CHART.x + floor(X(M->d[i]) * K); }
void graph_draw(Box c) {
  c = cut(c, CHART);
  if (empty(c)) return;
  fresh();
  copy(SCREEN, c.x, c.y, pic, box(c.x - CHART.x, c.y - CHART.y, c.w, c.h));
  if (!SHOWN) return;
  double x;
  int y0 = CHART.y + (int)(10 * K), y1 = CHART.y + (int)((H_ - 20) * K);
  if (SELECTED >= 0 && SELECTED < M->n) { at_line(SELECTED, &x); Box b = cut(c, box((int)x, y0, maxi(1, (int)K), y1 - y0)); if (!empty(b)) pic_clear(SCREEN, &b, 0xff000000 | T.sel); }
  if (hover >= 0 && hover < M->n) {
    at_line(hover, &x);
    for (int y = y0; y < y1; y += (int)(7 * K)) { Box b = cut(c, box((int)x, y, maxi(1, (int)K), (int)(4 * K))); if (!empty(b)) pic_clear(SCREEN, &b, 0xff000000 | T.cross); }
    for (int k = 0; k < 2; k++) {
      double v = k ? W->plan[hover] : W->obs[hover];
      if (!known(v)) continue;
      plutovg_canvas_t *g = SCREEN->g;
      plutovg_canvas_save(g); plutovg_canvas_clip_rect(g, (float)c.x, (float)c.y, (float)c.w, (float)c.h);
      plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)(x + .5), (float)(CHART.y + Y(v) * K), (float)(4 * K)); ink(g, k ? T.line[0] : 0xe53935, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)K); plutovg_canvas_stroke(g);
      plutovg_canvas_restore(g);
    }
  }
}
void graph_uav(void) {   // the UAV's ring, pointing right when it flies forward along the route
  static double len; static bool fwd, in; static double k;
  if (!SHOWN || !ON_GRAPH || empty(CHART)) { thing_put(&GRAPH_UAV, false, 0, 0); return; }
  if (!stale && ends()) { stale = true; stain(CHART); }
  fresh();
  double l = floor(2 * uav_line(U.speed) + .5) / 2;
  int r = (int)ceil(97 * K);
  if (!GRAPH_UAV.p || l != len || fwd != ON_FORWARD || in != ON_CORRIDOR || k != K) {
    if (!pic_fit(&GRAPH_UAV.p, 2 * r, (int)ceil(30 * K))) pic_clear(GRAPH_UAV.p, NULL, 0);
    plutovg_canvas_t *g = GRAPH_UAV.p->g;
    plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)r, (float)(15 * K)); draw_uav(g, K, ON_FORWARD ? 90 : -90, l); plutovg_canvas_restore(g);
    len = l; fwd = ON_FORWARD; in = ON_CORRIDOR; k = K; GRAPH_UAV.opacity = in ? 256 : 128;
    if (GRAPH_UAV.on) thing_new(&GRAPH_UAV);
  }
  GRAPH_UAV.clip = CHART;
  thing_put(&GRAPH_UAV, true, CHART.x + X(ON_D) * K - r, CHART.y + Y(ON_ASL) * K - 15 * K);
}

// ---- the mouse on it
int graph_sample(int x) {
  if (!SHOWN || empty(CHART) || !pic) return -1;
  double d = clampd(((x - CHART.x) / K - GX) / (W_ - GX - GR), 0, 1) * M->total;
  int lo = 0, hi = M->n;
  while (lo < hi) { int mid = (lo + hi) / 2; if (M->d[mid] < d) lo = mid + 1; else hi = mid; }
  if (lo >= M->n || (lo && M->d[lo] - d >= d - M->d[lo - 1])) lo--;
  while (lo && M->d[lo - 1] == M->d[lo]) lo--;   // the first of those at one place
  return maxi(0, lo);
}
static void strip(int i) { if (i < 0 || !SHOWN || i >= M->n) return; double x; at_line(i, &x); stain(cut(box((int)(x - 6 * K), CHART.y, (int)(13 * K), CHART.h), CHART)); }
void graph_leave(void) {
  if (hover < 0) return;
  strip(hover); hover = -1;
  thing_put(&HOVER_T, false, 0, 0);
  if (TIP.t.on) { thing_put(&TIP.t, false, 0, 0); }
}
static u32 clr_col(double c) { return !known(c) ? T.caution : c < 0 ? T.bad : c < W->c.margin ? T.caution : T.ok; }
static void tip_draw(int i) {
  char head[80], a[8][20], b[8][80]; u32 col[8]; int n = 0;
  #define ROW(name, c, ...) do { snprintf(a[n], sizeof *a, name); snprintf(b[n], sizeof *b, __VA_ARGS__); col[n++] = c; } while (0)
  snprintf(head, sizeof head, "%.2f km · WP%d→%d", M->d[i] / 1000, wp_number(M->leg[i]), wp_number(M->leg[i] + 1));
  #define R(v) floor((v) + .5)
  ROW("Flight", T.ink, "%.0f m", R(W->plan[i]));
  if (M->cov[i] && known(M->city_h[i]) && known(M->ground[i])) ROW("Building", T.ink, "%.0f m", R(M->ground[i] + M->city_h[i])); else ROW("Building", T.ink, "none");
  if (known(W->clr[i])) ROW("Clearance", clr_col(W->clr[i]), "%s%.0f m", W->clr[i] >= 0 ? "+" : "", R(W->clr[i])); else ROW("Clearance", T.caution, "no data");
  if (W->L && W->link[i] >= 0 && known(W->links[W->link[i]].m)) {
    const Link *l = W->links + W->link[i];
    char ok[40];
    if (l->lost == INFINITY) snprintf(ok, sizeof ok, " · ok >1000 m"); else snprintf(ok, sizeof ok, " · ok ≥%.0f m", R(l->lost));
    ROW("Radio", T.ink, "%d%%%s%s", link_percent(l->m), W->lst[i] == 2 ? " LOST" : W->lst[i] ? " WEAK" : "", ok);   // no colour: orange and red are the buildings'
  } else ROW("Radio", T.ink, "%s", W->L ? "unknown (missing terrain)" : "not calculated");
  ROW("Home", T.ink, "%.2f km", metres_between(M->home_lat, M->home_lon, M->lat[i], M->lon[i]) / 1000);
  if (W->of && W->of[i] >= 0 && W->of[i] < W->towers) ROW("Blocked by", T.peak, "%d (−%.0f dB)", W->tower[W->of[i]].peak + 1, R(W->tower[W->of[i]].db));
  if (known(on_route()) && fabs(on_route() - M->d[i]) < 60) ROW("UAV now", T.here, "%.0f m", R(U.alt));
  if (M->suspect[i] > 0) ROW("Check", T.caution, "%.0f m structure?", R(M->suspect[i]));
  Page d = {pic, K, 0, 0};
  double wa = 0, wb = 0;
  for (int k = 0; k < n; k++) { wa = fmax(wa, pwide(&d, SANS, 12, a[k])); wb = fmax(wb, pwide(&d, MONO, 12, b[k])); }
  double w = fmax(wa + 16 + wb, pwide(&d, SANSB, 12, head)) + 18, h = 14 + 18 + 16 * n;
  board_start(&TIP, w, h, &d);
  pround(&d, 0, 0, w, h, 4, T.card, .97, LIGHT ? 0x90a4ae : 0x546e7a, 1);
  ptext(&d, SANSB, 12, 9, 18, T.ink, LEFT, head);
  for (int k = 0; k < n; k++) { ptext(&d, SANS, 12, 9, 36 + 16 * k, T.soft, LEFT, a[k]); ptext(&d, MONO, 12, w - 9, 36 + 16 * k, col[k], RIGHT, b[k]); }
  thing_new(&TIP.t);
}
void tip_put(int x, int y) {
  if (!TIP.t.p) return;
  thing_put(&TIP.t, true, mini(x + (int)(14 * K), SCREEN->w - TIP.t.p->w - (int)(6 * K)), maxi((int)(6 * K), y - TIP.t.p->h - (int)(12 * K)));
}
bool graph_hover(int x, int y) {
  if (x < CHART.x || y < CHART.y || y >= CHART.y + CHART.h || !SHOWN) { graph_leave(); return false; }
  int i = graph_sample(x);
  if (i != hover) {
    strip(hover); hover = i; strip(hover); tip_draw(i);
    if (!HOVER_T.p) {
      int r = (int)ceil(9 * K);
      HOVER_T.p = pic_new(2 * r, 2 * r);
      Page d = {HOVER_T.p, K, 0, 0};
      pround(&d, 1, 1, 16, 16, 8, 0x263238, .8, 0xffffff, 1);
    }
    double mx, my;
    map_xy(M->lat[i], M->lon[i], &mx, &my);
    HOVER_T.clip = MAPBOX;
    thing_put(&HOVER_T, true, mx - HOVER_T.p->w / 2., my - HOVER_T.p->h / 2.);
  }
  tip_put(x, y);
  return true;
}
