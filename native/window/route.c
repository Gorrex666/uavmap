// The route and its marks on the map: the line that shows the radio link (whole = full signal, dashes = weak, dots =
// lost; the colour is the buildings': orange too close, red would hit), waypoints, home, radio obstacles. As the page draws
// them (static/app.js: SignalLine, drawObstacle()). The graph draws its flight line with the same code (signal_graph()).
#include "ui.h"
#define LOST 2.f
#define EVERY 100
#define ROUTE_W 2.
#define WARN_W 1.8                      // the thin line that goes on between the dashes of a warning
#define PEAK_CLEAR 13.
static const double DOT_R[3] = {DOT_R0, 1.8, 1.8};   // how thick the dots of a lost part are: white, orange, red
static const u32 COLOUR[3] = {0xf5f5f5, 0xffa726, 0xff5252};

typedef struct { double s, e, s0, s1; int st, dot; } Dash;   // s, e: the part it stands for; s0, s1: the dash; dot: how many dots, 0 = a dash
typedef struct {
  int n; float *weak; u8 *st;          // per sample
  int points; double (*ll)[2], *at; int *of;   // its line on the map, and the sample of each point (at: in the leg, of: in the route)
  double (*xy)[2], *len;               // in pixels at `zoom`
  Dash *mark; int marks;
  int a, b;                            // the waypoints at its ends
} Leg;
typedef struct { Leg *leg; int n; } Legs;
static Legs ROUTE; static int legs_of = -1; static double zoomed = -1;

static void legs_free(Legs *s) {
  for (int i = 0; i < s->n; i++) { Leg *l = s->leg + i; free(l->of); free(l->weak); free(l->st); free(l->ll); free(l->at); free(l->xy); free(l->len); free(l->mark); }
  free(s->leg); *s = (Legs){0};
}
static float weakness(const Work *w, int i) {
  if (!w->L) return 0;
  int k = w->link[i];
  if (k < 0 || !known(w->links[k].m)) return 1;
  return w->links[k].st == 2 ? LOST : (float)clampd(1 - w->links[k].m / WEAK_DB, 0, 1);
}
static bool same_place(const Wp *a, const Wp *b) { return a->lat == b->lat && a->lon == b->lon; }
static void legs_make(Legs *s, const Work *w, bool merge) {   // merge: legs flown twice are one line, with the worse signal of the two
  const Mission *m = w->M;
  legs_free(s);
  Leg *leg = s->leg = need((m->wps + 1) * sizeof *leg);
  for (int i = 0, k; i < m->n; i = k) {
    for (k = i + 1; k < m->n && m->leg[k] == m->leg[i];) k++;
    int n = k - i, a = m->leg[i], b = mini(a + 1, m->wps - 1), o;
    bool same = false, back = false;
    for (o = merge ? 0 : s->n; o < s->n; o++) {
      same = same_place(m->wp + a, m->wp + leg[o].a) && same_place(m->wp + b, m->wp + leg[o].b);
      back = same_place(m->wp + a, m->wp + leg[o].b) && same_place(m->wp + b, m->wp + leg[o].a);
      if (same || back) break;
    }
    if (o < s->n) {
      Leg *l = leg + o;
      for (int j = 0; j < n; j++) {
        int q = n < 2 ? 0 : (int)floor((same ? j : n - 1 - j) * (double)(l->n - 1) / (n - 1) + .5);
        l->weak[q] = fmaxf(l->weak[q], weakness(w, i + j)); l->st[q] = (u8)maxi(l->st[q], w->st[i + j]);
      }
      continue;
    }
    if (s->n > m->wps) break;
    Leg *l = leg + s->n++;
    *l = (Leg){.n = n, .a = a, .b = b, .weak = need(n * sizeof(float)), .st = need(n)};
    for (int j = 0; j < n; j++) { l->weak[j] = weakness(w, i + j); l->st[j] = w->st[i + j]; }
    int from = i ? i - 1 : 0;   // from the waypoint (the last sample of the leg before)
    l->ll = need(((k - from) / EVERY + 3) * sizeof *l->ll); l->at = need(((k - from) / EVERY + 3) * sizeof(double)); l->of = need(((k - from) / EVERY + 3) * sizeof(int));
    for (int j = from; j < k; j++) if (j == from || j == k - 1 || (j - from) % EVERY == 0) {
      l->ll[l->points][0] = m->lat[j]; l->ll[l->points][1] = m->lon[j]; l->of[l->points] = j; l->at[l->points++] = j - i;
    }
  }
}
static void marks_make(Leg *l, double k) {   // signalMarks(); k: pixels of one page pixel
  int n = l->n, room = 0;
  double end = l->len[l->points - 1], *to = need(n * sizeof(double));
  free(l->mark); l->mark = NULL; l->marks = 0;
  for (int j = 0, v = 1; j < n; j++) {   // to: where sample j ends, halfway to the next one
    double x = fmin(j + .5, n - 1);
    while (v < l->points - 1 && l->at[v] < x) v++;
    to[j] = j == n - 1 || l->points < 2 ? end : l->len[v - 1] + (l->len[v] - l->len[v - 1]) * (x - l->at[v - 1]) / (l->at[v] - l->at[v - 1]);
  }
  #define PUSH(...) do { if (l->marks == room) l->mark = grow(l->mark, (room = room * 2 + 32) * sizeof *l->mark); l->mark[l->marks++] = (Dash){__VA_ARGS__}; } while (0)
  double s = 0; int left = 0;
  for (int j = 0; j < n;) {
    if (l->weak[j] == 0) {
      int q = j;
      while (q + 1 < n && l->weak[q + 1] == 0 && l->st[q + 1] == l->st[j]) q++;
      if (to[q] - s < 3 * k && q + 1 < n && l->weak[q + 1] > 0) { left = maxi(left, l->st[j]); j = q + 1; continue; }
      if (to[q] > s) PUSH(s, to[q], s, to[q], l->st[j], 0);
      s = fmax(s, to[q]); j = q + 1;
      continue;
    }
    int q = j, colour = maxi(l->st[j], left);
    float worst = l->weak[j];
    double e = s + DOT_EVERY * k;
    #define TAKE() do { worst = fmaxf(worst, l->weak[q]); colour = maxi(colour, l->st[q]); } while (0)
    while (q + 1 < n && to[q] < e) { q++; TAKE(); }
    bool lost = worst == LOST;
    if (lost) {   // all of a lost part is one row of dots
      if (l->weak[q] == LOST && l->st[q] == colour) { while (q + 1 < n && l->weak[q + 1] == LOST && l->st[q + 1] == colour) q++; e = fmax(e, to[q]); }
    } else {
      e = s + (DASH + GAP_MIN + (GAP_MAX - GAP_MIN) * worst) * k;
      while (q + 1 < n && to[q] < e) {   // the rest of the gap; a lost part in it starts with its dots
        if (l->weak[q + 1] == LOST) { e = to[q]; break; }
        q++; TAKE();
      }
    }
    e = fmin(e, end);
    double gap = lost ? 0 : fmax(0, e - s - DASH * k) / 2;   // half of it on each side: the first gap is where the signal gets weak
    PUSH(s, e, s + gap, e - gap, colour, lost ? maxi(1, (int)floor((e - s) / (DOT_EVERY * k) + .5)) : 0);
    s = e; left = 0;
    while (j < n && to[j] <= s) j++;
    if (s >= end) break;
  }
  free(to);
}
static void leg_place(Leg *l) {          // its points have new places in pixels
  for (int k = 0; k < l->points; k++) l->len[k] = k ? l->len[k - 1] + hypot(l->xy[k][0] - l->xy[k - 1][0], l->xy[k][1] - l->xy[k - 1][1]) : 0;
  marks_make(l, K);
}
static void leg_room(Leg *l) { if (!l->xy) { l->xy = need(l->points * sizeof *l->xy); l->len = need(l->points * sizeof(double)); } }
static void legs_zoom(double z) {
  zoomed = z;
  for (int i = 0; i < ROUTE.n; i++) {
    Leg *l = ROUTE.leg + i;
    leg_room(l);
    for (int k = 0; k < l->points; k++) world(l->ll[k][0], l->ll[k][1], z, l->xy[k], l->xy[k] + 1);
    leg_place(l);
  }
}
typedef struct { const Leg *l; int v; double ox, oy; } Walk;   // along a leg
static void walk_to(Walk *w, double s) { while (w->v < w->l->points - 1 && w->l->len[w->v] < s) w->v++; }
static void spot(const Walk *w, double s, float *x, float *y) {
  const Leg *l = w->l;
  int b = mini(w->v, l->points - 1), a = maxi(0, w->v - 1);
  double t = l->len[b] > l->len[a] ? (s - l->len[a]) / (l->len[b] - l->len[a]) : 0;
  *x = (float)(l->xy[a][0] + (l->xy[b][0] - l->xy[a][0]) * t - w->ox); *y = (float)(l->xy[a][1] + (l->xy[b][1] - l->xy[a][1]) * t - w->oy);
}
static void run(plutovg_canvas_t *g, Walk *w, double s0, double s1) {
  float x, y;
  walk_to(w, s0);
  int keep = w->v;
  spot(w, s0, &x, &y); plutovg_canvas_move_to(g, x, y);
  while (w->v < w->l->points - 1 && w->l->len[w->v] < s1) { plutovg_canvas_line_to(g, (float)(w->l->xy[w->v][0] - w->ox), (float)(w->l->xy[w->v][1] - w->oy)); w->v++; }
  spot(w, s1, &x, &y); plutovg_canvas_line_to(g, x, y);
  w->v = keep;
}
static bool near_box(Box b, float x, float y, double by) { return x > b.x - by && y > b.y - by && x < b.x + b.w + by && y < b.y + b.h + by; }
static bool crosses(Box b, double x0, double y0, double x1, double y1, double by) {   // the box round a line reaches b
  return fmax(x0, x1) > b.x - by && fmin(x0, x1) < b.x + b.w + by && fmax(y0, y1) > b.y - by && fmin(y0, y1) < b.y + b.h + by;
}
static void legs_draw(plutovg_canvas_t *g, const Legs *s, double ox, double oy, Box b, double alpha, double wide, const u32 *colour, u32 edge) {
  bool any = false;
  plutovg_canvas_set_line_join(g, PLUTOVG_LINE_JOIN_ROUND); plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_ROUND);
  plutovg_canvas_new_path(g);
  for (int i = 0; i < s->n; i++) {   // the edge first, all of it
    const Leg *l = s->leg + i;
    for (int k = 1; k < l->points; k++) {
      double x0 = l->xy[k - 1][0] - ox, y0 = l->xy[k - 1][1] - oy, x1 = l->xy[k][0] - ox, y1 = l->xy[k][1] - oy;
      if (!crosses(b, x0, y0, x1, y1, 8 * K)) continue;
      plutovg_canvas_move_to(g, (float)x0, (float)y0); plutovg_canvas_line_to(g, (float)x1, (float)y1); any = true;
    }
  }
  if (!any) return;
  ink(g, edge, alpha); plutovg_canvas_set_line_width(g, (float)((wide + 2) * K)); plutovg_canvas_stroke(g);
  plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_BUTT);
  for (int st = 0; st < 3; st++) for (int pass = 0; pass < 3; pass++) {   // warnings last: on top. Thin line, dashes, dots
    if (!pass && !st) continue;
    plutovg_canvas_new_path(g); any = false;
    for (int i = 0; i < s->n; i++) {
      const Leg *l = s->leg + i;
      Walk w = {l, 1, ox, oy};
      for (int k = 0; k < l->marks; k++) {
        const Dash *m = l->mark + k;
        if (m->st != st || (pass == 2) != (m->dot > 0)) continue;
        float x, y;
        walk_to(&w, m->s); spot(&w, m->s, &x, &y);
        if (m->e - m->s < 50 * K && !near_box(b, x, y, 60 * K)) continue;
        if (pass < 2) { run(g, &w, pass ? m->s0 : m->s, pass ? m->s1 : m->e); any = true; continue; }
        int keep = w.v; double step = (m->s1 - m->s0) / m->dot;
        for (int q = 0; q < m->dot; q++) {
          double at = m->s0 + (q + .5) * step;
          walk_to(&w, at); spot(&w, at, &x, &y);
          if (near_box(b, x, y, 4 * K)) { plutovg_canvas_circle(g, x, y, (float)(DOT_R[st] * K)); any = true; }
        }
        w.v = keep;
      }
    }
    if (!any) continue;
    ink(g, colour[st], alpha);
    if (pass == 2) plutovg_canvas_fill(g); else { plutovg_canvas_set_line_width(g, (float)((pass ? wide : WARN_W) * K)); plutovg_canvas_stroke(g); }
  }
}
void signal_graph(plutovg_canvas_t *g, const Work *w, double (*X)(double), double (*Y)(double), double wide, Box b) {   // drawPlan(): every leg by itself
  Legs s = {0};
  legs_make(&s, w, false);
  for (int i = 0; i < s.n; i++) {
    Leg *l = s.leg + i;
    leg_room(l);
    for (int k = 0; k < l->points; k++) { l->xy[k][0] = X(w->M->d[l->of[k]]) * K; l->xy[k][1] = Y(w->plan[l->of[k]]) * K; }
    leg_place(l);
  }
  legs_draw(g, &s, 0, 0, b, 1, wide, T.line, T.num_edge);
  legs_free(&s);
}
void signal_sample(plutovg_canvas_t *g, double x, double y, double len, double wide, int link, int st) {   // for the legend. link: 0 full, 1 weak, 2 lost
  float weak[2]; weak[0] = weak[1] = link == 2 ? LOST : link ? .01f : 0;
  Box all = box(0, 0, 1 << 20, 1 << 20);
  if (link == 1) {   // two dashes: the ends of both
    plutovg_canvas_save(g); plutovg_canvas_clip_rect(g, (float)(x * K), (float)((y - 8) * K), (float)(len * K), (float)(16 * K));
    x -= 6; len += 12;
  }
  u8 state[2] = {(u8)st, (u8)st}; double at[2] = {0, 1}, xy[2][2] = {{x * K, y * K}, {(x + len) * K, y * K}}, along[2];
  Leg l = {.n = 2, .weak = weak, .st = state, .points = 2, .at = at, .xy = xy, .len = along};
  leg_place(&l);
  Legs s = {&l, 1};
  legs_draw(g, &s, 0, 0, all, 1, wide, T.line, T.chart);
  if (link == 1) plutovg_canvas_restore(g);
  free(l.mark);
}
static void put(double lat, double lon, double z, double ox, double oy, float *x, float *y) { double a, b; world(lat, lon, z, &a, &b); *x = (float)(a - ox); *y = (float)(b - oy); }
static void outline(plutovg_canvas_t *g, const Tower *p, double z, double ox, double oy, double wide, double fill, u32 line_) {
  plutovg_canvas_new_path(g);
  for (int r = 0, i = 0; r < p->rings; r++) {
    for (bool first = true; i < p->ring[r]; i++, first = false) {
      float x, y;
      put(p->outline[i][0], p->outline[i][1], z, ox, oy, &x, &y);
      if (first) plutovg_canvas_move_to(g, x, y); else plutovg_canvas_line_to(g, x, y);
    }
    plutovg_canvas_close_path(g);
  }
  ink(g, PEAK, fill); plutovg_canvas_fill_preserve(g);
  ink(g, line_, 1); plutovg_canvas_set_line_width(g, (float)(wide * K)); plutovg_canvas_stroke(g);
}
void draw_triangle(Pic *p, double x, double y, double size, int number) {   // peakSvg()
  plutovg_canvas_t *g = p->g;
  double k = size / 24;
  char t[12];
  plutovg_canvas_new_path(g);
  plutovg_canvas_move_to(g, (float)x, (float)(y - 11 * k)); plutovg_canvas_line_to(g, (float)(x + 10.5 * k), (float)(y + 8 * k)); plutovg_canvas_line_to(g, (float)(x - 10.5 * k), (float)(y + 8 * k));
  plutovg_canvas_close_path(g); plutovg_canvas_set_line_join(g, PLUTOVG_LINE_JOIN_ROUND);
  ink(g, PEAK, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(1.8 * k)); plutovg_canvas_stroke(g);
  text(p, SANSB, (float)((number > 99 ? 7 : 10) * k), (float)x, (float)(y + 5.5 * k), 0xffffff, MIDDLE, say_to(t, sizeof t, "%d", number));
}
void draw_home(plutovg_canvas_t *g, Pic *p, double x, double y) {
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)x, (float)y, (float)(11 * K));
  ink(g, 0x111111, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(5 * K)); plutovg_canvas_stroke_preserve(g);
  ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, (float)(2.5 * K)); plutovg_canvas_stroke(g);
  text(p, SANSB, (float)(12 * K), (float)x, (float)(y + 4.5 * K), 0xffffff, MIDDLE, "H");
}
void draw_uav(plutovg_canvas_t *g, double k, double turn, double len) {   // round (0, 0): ring, speed line, the exact position in red
  plutovg_canvas_save(g); plutovg_canvas_rotate(g, (float)(turn * PI / 180));
  plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_ROUND);
  for (int i = 0; i < 2; i++) {
    ink(g, i ? 0xffffff : 0, 1); plutovg_canvas_set_line_width(g, (float)((i ? 2.5 : 5) * k));
    plutovg_canvas_new_path(g); plutovg_canvas_move_to(g, 0, (float)(-11 * k)); plutovg_canvas_line_to(g, 0, (float)(-(11 + len) * k)); plutovg_canvas_stroke(g);
    if (i) { ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(5 * k)); plutovg_canvas_new_path(g); plutovg_canvas_circle(g, 0, 0, (float)(11 * k)); plutovg_canvas_stroke_preserve(g);
      ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, (float)(2.5 * k)); plutovg_canvas_stroke(g); }
  }
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, 0, 0, (float)(1.33 * k)); ink(g, 0xe53935, 1); plutovg_canvas_fill_preserve(g);
  ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(.4 * k)); plutovg_canvas_stroke(g);
  plutovg_canvas_restore(g);
}
void draw_target(plutovg_canvas_t *g, double k) {   // round (0, 0), 30 x 30
  for (int i = 0; i < 2; i++) {
    ink(g, i ? 0xff9800 : 0, 1); plutovg_canvas_set_line_width(g, (float)((i ? 2 : 4) * k)); plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_BUTT);
    plutovg_canvas_new_path(g); plutovg_canvas_circle(g, 0, 0, (float)(10 * k)); plutovg_canvas_stroke(g);
    plutovg_canvas_new_path(g);
    for (int s = 0; s < 4; s++) { double a = s * PI / 2; plutovg_canvas_move_to(g, (float)(cos(a) * 5 * k), (float)(sin(a) * 5 * k)); plutovg_canvas_line_to(g, (float)(cos(a) * 14 * k), (float)(sin(a) * 14 * k)); }
    plutovg_canvas_stroke(g);
  }
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, 0, 0, (float)(1.5 * k)); ink(g, 0xff9800, 1); plutovg_canvas_fill(g);
}
// The area that the chosen obstacle ruins: a fan from each of its buildings to every stretch behind it. All fans are one shape, in pieces that turn the same way (fanOf() of the page): not darker where they lie
// on each other, no hole where a leg is flown back.
static void fan(plutovg_canvas_t *g, float bx, float by, float (*at)[2], int n) {
  int from = 0; double way = 0;
  for (int i = 1; i <= n; i++) {
    double turn = 0;
    if (i < n) {
      double ax = at[i - 1][0] - bx, ay = at[i - 1][1] - by, cx = at[i][0] - bx, cy = at[i][1] - by;
      turn = ax * cy - ay * cx;
      if (fabs(turn) <= 1e-5 * hypot(ax, ay) * hypot(cx, cy)) continue;   // straight away from it
    }
    if (i == n || (way != 0 && (turn > 0) != (way > 0))) {
      plutovg_canvas_move_to(g, bx, by);
      for (int k = 0; k < i - from; k++) { int q = way < 0 ? i - 1 - k : from + k; plutovg_canvas_line_to(g, at[q][0], at[q][1]); }
      plutovg_canvas_close_path(g);
      from = i - 1;
    }
    way = turn;
  }
}
static void shadow(plutovg_canvas_t *g, const Work *w, int c, double z, double ox, double oy) {   // under the route line, which shows how weak the signal is there
  const Mission *m = w->M;
  const Peak *o = w->peak + c;
  float (*at)[2] = need((m->n + 1) * sizeof *at), bx, by, x, y;
  plutovg_canvas_new_path(g);
  for (int t = o->first; t < o->first + o->towers; t++) {
    put(w->tower[t].lat, w->tower[t].lon, z, ox, oy, &bx, &by);
    for (int i = 0, last = -1; i < m->n; i++) {
      if (w->of[i] != t) continue;
      int from = i, n = 0;
      for (int k = i; k < m->n; k++) {   // one stretch: gaps up to 40 m are joined
        if (w->of[k] != t) { if (m->d[k] - m->d[last] > 40) break; continue; }
        last = k;
      }
      i = last;
      for (int q = from; q <= last; q++) {
        if (w->of[q] != t || (m->n > 2000 && q != from && q != last && (q - from) % 4)) continue;
        put(m->lat[q], m->lon[q], z, ox, oy, &x, &y);
        at[n][0] = x; at[n++][1] = y;
      }
      fan(g, bx, by, at, n);
    }
  }
  ink(g, PEAK, .35); plutovg_canvas_fill(g);
  free(at);
}
static void ruiners(plutovg_canvas_t *g, const Work *w, int c, double z, double ox, double oy) {   // its buildings
  const Peak *o = w->peak + c;
  float bx, by;
  for (int t = o->first; t < o->first + o->towers; t++) {
    const Tower *p = w->tower + t;
    if (p->rings) { outline(g, p, z, ox, oy, 3, .35, T.peak); continue; }
    put(p->lat, p->lon, z, ox, oy, &bx, &by);
    double r = 15 / (156543.034 * cos(p->lat * PI / 180) / exp2(z));
    plutovg_canvas_new_path(g); plutovg_canvas_circle(g, bx, by, (float)r);
    ink(g, PEAK, .15); plutovg_canvas_fill_preserve(g); ink(g, PEAK, 1); plutovg_canvas_set_line_width(g, (float)(2 * K)); plutovg_canvas_stroke(g);
  }
}
void draw_wp(plutovg_canvas_t *g, double x, double y) {
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)x, (float)y, (float)(6 * K)); ink(g, 0xffffff, 1); plutovg_canvas_fill_preserve(g);
  ink(g, 0, 1); plutovg_canvas_set_line_width(g, (float)(2 * K)); plutovg_canvas_stroke(g);
}
static void thin_route(plutovg_canvas_t *g, const Wp *wp, int n, double z, double ox, double oy, double wide, u32 c, double alpha) {   // a route that is not checked yet
  float x, y;
  if (n < 2) return;
  plutovg_canvas_new_path(g);
  for (int i = 0; i < n; i++) { put(wp[i].lat, wp[i].lon, z, ox, oy, &x, &y); if (i) plutovg_canvas_line_to(g, x, y); else plutovg_canvas_move_to(g, x, y); }
  ink(g, c, alpha); plutovg_canvas_set_line_width(g, (float)(wide * K)); plutovg_canvas_stroke(g);
}
static void home_mark(Pic *p, double lat, double lon, double z, double ox, double oy, Box b) {   // text() does not know the clip: drawn apart, whole
  float x, y; put(lat, lon, z, ox, oy, &x, &y);
  if (!near_box(b, x, y, 16 * K)) return;
  Pic *own = pic_new((int)(32 * K), (int)(32 * K)); draw_home(own->g, own, floor(x) - floor(x - 16 * K), floor(y) - floor(y - 16 * K)); blit(p, (int)floor(x - 16 * K), (int)floor(y - 16 * K), own, NULL, b, 256); pic_free(own);
}
static void waypoints(plutovg_canvas_t *g, double z, double ox, double oy, Box b) {
  int n; const Wp *wp = edit_list(&n); float x, y;
  for (int i = 0; i < n; i++) {
    put(wp[i].lat, wp[i].lon, z, ox, oy, &x, &y);
    if (i == edit_dragged() || !near_box(b, x, y, 20 * K)) continue;
    x = floorf(x + .5f); y = floorf(y + .5f);
    if (wp[i].act == 3) {              // loiter: a ring of dashes
      float d[2] = {(float)(4 * K), (float)(4 * K)};
      plutovg_canvas_new_path(g); plutovg_canvas_circle(g, x, y, (float)(16 * K)); ink(g, TEAL, 1); plutovg_canvas_set_line_width(g, (float)(1.5 * K)); plutovg_canvas_set_dash_array(g, d, 2); plutovg_canvas_stroke(g); plutovg_canvas_set_dash_array(g, NULL, 0);
    }
    draw_wp(g, x, y);
  }
}
// A number that would lie on a part of the route that is too close to a building or would hit one goes beside it: that
// warning is never covered. peakShift() of the page; in page pixels
static int (*shift)[2]; static int shift_of = -1; static double shift_z = -1, shift_k;
void peak_shift(const Work *w, int i, double z, int *to) {
  const Mission *m = w->M; const Tower *g = w->tower + i;
  double px = 156543.034 * cos(g->lat * PI / 180) / exp2(z) * K, kx = 111320 * cos(g->lat * PI / 180) / px, ky = 111320 / px;
  double (*them)[2] = NULL, best = -1; int n = 0, room = 0;
  #define NEAR(la, lo, by) do { double x_ = ((lo) - g->lon) * kx, y_ = (g->lat - (la)) * ky; if (fabs(x_) < (by) && fabs(y_) < (by)) { \
    if (n == room) them = grow(them, (room = room * 2 + 64) * sizeof *them); them[n][0] = x_; them[n++][1] = y_; } } while (0)
  to[0] = to[1] = 0;
  for (int j = 0; j < m->n; j++) if (w->st[j]) NEAR(m->lat[j], m->lon[j], 3 * PEAK_CLEAR);
  int route = n;
  if (!route) return;
  for (int t = 0; t < w->towers; t++) if (t != i) NEAR(w->tower[t].lat, w->tower[t].lon, 4 * PEAK_CLEAR);
  for (int f = 0; f <= 4; f++) for (int a = 0; a < (f ? 12 : 1); a++) {   // the nearest place that is free, else the freest
    double x = f * .5 * PEAK_CLEAR * cos(a * PI / 6), y = f * .5 * PEAK_CLEAR * sin(a * PI / 6), room_ = INFINITY;
    for (int k = 0; k < (f ? n : route); k++) room_ = fmin(room_, hypot(them[k][0] - x, them[k][1] - y) - (k < route ? 0 : 7));
    if (room_ > best + 1e-6) { best = room_; to[0] = (int)floor(x + 1e-6 + .5); to[1] = (int)floor(y + 1e-6 + .5); }
    if (room_ >= PEAK_CLEAR) { free(them); return; }
  }
  free(them);
}
static void shifts(const Work *w, double z) {
  if (shift_of == w->seq && shift_z == z && shift_k == K) return;
  shift_of = w->seq; shift_z = z; shift_k = K;
  shift = grow(shift, (w->towers + 1) * sizeof *shift);
  for (int i = 0; i < w->towers; i++) peak_shift(w, i, z, shift[i]);
}
void route_draw(Pic *p, double ox, double oy, double z, Box b) {
  plutovg_canvas_t *g = p->g;
  const Work *w = W;
  float x, y;
  plutovg_canvas_save(g);
  plutovg_canvas_clip_rect(g, (float)b.x, (float)b.y, (float)b.w, (float)b.h);
  if (w && w->plan) {
    const Mission *m = w->M;
    if (legs_of != w->seq) { legs_of = w->seq; legs_make(&ROUTE, w, true); zoomed = -1; }
    if (zoomed != z) legs_zoom(z);
    if (CHOSEN >= 0 && CHOSEN < w->peaks) shadow(g, w, CHOSEN, z, ox, oy);
    legs_draw(g, &ROUTE, ox, oy, b, edit_on() ? .3 : 1, ROUTE_W, COLOUR, 0);
    for (int i = 0; i < w->towers; i++) if (w->tower[i].rings) {
      put(w->tower[i].lat, w->tower[i].lon, z, ox, oy, &x, &y);
      if (near_box(b, x, y, 60 / (156543.034 * cos(w->tower[i].lat * PI / 180) / exp2(z)) + 10)) outline(g, w->tower + i, z, ox, oy, 2, .2, T.peak);
    }
    if (CHOSEN >= 0 && CHOSEN < w->peaks) ruiners(g, w, CHOSEN, z, ox, oy);
    // text() does not know the clip: marks that reach out of the part are drawn whole, over themselves
    Pic *own = NULL;
    #define MARKS(px, py, r) (near_box(b, (float)(px), (float)(py), r) && (own || true))
    shifts(w, z);
    for (int i = w->towers - 1; i >= 0; i--) {   // every building of an obstacle has its number
      put(w->tower[i].lat, w->tower[i].lon, z, ox, oy, &x, &y);
      x += (float)(shift[i][0] * K); y += (float)(shift[i][1] * K);
      if (MARKS(x, y, 14 * K)) { own = pic_new((int)(28 * K), (int)(28 * K)); draw_triangle(own, floor(x) - floor(x - 14 * K), floor(y) - floor(y - 14 * K), 22 * K, w->tower[i].peak + 1); blit(p, (int)floor(x - 14 * K), (int)floor(y - 14 * K), own, NULL, b, 256); pic_free(own); own = NULL; }
    }
    if (edit_on()) { int n; const Wp *wp = edit_list(&n); thin_route(g, wp, n, z, ox, oy, 1, 0xffffff, .9); }   // the old route pale, the new one thin
    home_mark(p, m->home_lat, m->home_lon, z, ox, oy, b);
    waypoints(g, z, ox, oy, b);
  } else if (!w) {                     // a mission started on the map, until its first check is in; a home that was set
    int n; const Wp *wp = edit_list(&n); double la, lo; bool home = doc_home(&la, &lo);
    if (edit_new() && n) {
      thin_route(g, wp, n, z, ox, oy, 4, 0, .6); thin_route(g, wp, n, z, ox, oy, 1, 0xffffff, .9);
      if (!home) { la = wp[0].lat; lo = wp[0].lon; }
      home_mark(p, la, lo, z, ox, oy, b); waypoints(g, z, ox, oy, b);
    } else if (home && !doc_text()) home_mark(p, la, lo, z, ox, oy, b);
  }
  plutovg_canvas_restore(g);
}
