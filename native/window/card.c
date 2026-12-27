// The next-waypoint card and its approach scope; the altitude marker of the flight panel. The rules are the page's
// (static/app.js: showNext(), goOn(), scopeFor(), trackTarget()).
#include "ui.h"
#define SCOPE_ON_M 50.
#define SCOPE_OFF_M 25.
#define SCOPE_PASS_M 15.
#define SCOPE_R 186.
#define SCOPE_EDGE_M 50.
Board CARD;
int NEXT;                              // -1 = home
static int pin = -1;                   // the waypoint the card is on, whatever the route says (chosen with the arrows); -1: none
static bool pin_near; static int pin_near_next;   // NEXT when the UAV was there last
static int pin_new = -1;               // its number in the file after waypoints were added or deleted, until the check of that file is in
static bool pin_moved;                 // moved close to the UAV in flight: the route matching would count it as passed at once
static int scope = -1, scope_done = -1; static double scope_min;
static bool target_scope;
static struct { bool on, stale, scope_on; char name[24], note[80], dist[24]; double sx, sy, turn, slat; } shown;

int wp_number(int i) { return (M && i >= 0 && i < M->wps ? M->wp[i].index : i) + 1; }
// the waypoints as they are now, in the order flown: while an edit is being checked again, the edited ones. With a
// JUMP the route (M->wp) visits waypoints of the file (M->edit) again.
static int lives(void) { int n; if (!M) return 0; edit_list(&n); return edit_on() && !M->edit ? n : M->wps; }
const Wp *wp_live(int i) {
  int n; const Wp *e = edit_list(&n);
  if (!M || i < 0) return NULL;
  if (edit_on() && !M->edit) return i < n ? e + i : NULL;
  return i >= M->wps ? NULL : edit_on() && n == M->edits ? e + M->wp[i].index : M->wp + i;
}
double wp_metres(int i) { const Wp *w = wp_live(i); return w ? metres_between(U.lat, U.lon, w->lat, w->lon) : INFINITY; }
static void unpin(void) { pin = pin_new = -1; pin_near = pin_moved = false; }
static void pin_wp(int i) { pin = i; pin_new = -1; pin_near = pin_moved = false; if (scope != i) scope = -1; if (scope_done == i) scope_done = -1; }
void card_mission(bool same_file, bool same_count) {   // syncProgress(): the same mission checked again keeps the UAV's place in it
  if (!M) { if (!edit_new()) { NEXT = 0; unpin(); scope = scope_done = -1; } return; }
  if (!(same_file && same_count)) {
    if (!same_file || S.auto_next || NEXT != -1) NEXT = 0;   // (manual, on Home: it stays there)
    scope = scope_done = -1;
    if (!same_file) unpin();
  }
  if (pin >= 0 && pin_new >= 0) {
    int at = M->edit ? -1 : pin_new;
    for (int i = 0; M->edit && i < M->wps && at < 0; i++) if (M->wp[i].index == pin_new) at = i;
    if (at < 0) unpin(); else pin = at;
  }
  pin_new = -1;
  if (pin >= M->wps) unpin();
  if (!S.auto_next && pin < 0 && NEXT != -1) pin_wp(0);      // manual: a new mission starts on WP1 and stays there
}
void card_renumbered(void) { scope = scope_done = -1; }
void card_shift(int by, int at, int n) {   // waypoints were added (1) or deleted (-1) at a place, or at the end (0); n are left: the chosen one stays, under its new number
  if (pin < 0) return;
  int was = pin_new >= 0 ? pin_new : M && pin < M->wps ? M->wp[pin].index : pin;
  if (S.auto_next && by < 0 && at == was) { unpin(); return; }
  pin_new = by > 0 && at <= was ? was + 1 : by < 0 && at < was ? was - 1 : mini(was, n - 1);
  if (!(M && M->edit)) pin = pin_new;  // with a JUMP the old route is shown until the check is in
}
void card_hold(int i, double lat, double lon) {   // waypoint i of the file was moved near the UAV in flight: the card and the scope stay on it
  char b[160]; int see = scope >= 0 ? scope : pin >= 0 ? pin : NEXT, k = i;
  if (!M || !U.any || problem(b, sizeof b) || S.have_target || !S.auto_next) return;
  if (M->edit) {                       // the visit the card shows, else the next one, else the last one
    if (see >= 0 && see < M->wps && M->wp[see].index == i) k = see;
    else { int from = NEXT == -1 ? M->wps : NEXT; k = -1; for (int q = 0; q < M->wps; q++) if (M->wp[q].index == i) { k = q; if (q >= from) break; } }
  }
  if (k < 0) return;
  if (k == see || metres_between(U.lat, U.lon, lat, lon) <= 2 * SCOPE_ON_M) { pin_wp(k); pin_moved = true; live_all(); }
}
static void go_on(int way) {   // on to the next one once the UAV has been at the one shown and left it. way: 1 forward, -1 backward, 0 off the route
  if (pin < 0) return;
  double d = wp_metres(pin);
  int last = M->wps - 1;
  if (d <= SCOPE_PASS_M) { pin_near = true; pin_near_next = NEXT; }
  if (!S.auto_next) return;
  bool passed = pin_moved ? false : NEXT == -1 ? pin == last : way > 0 ? pin < NEXT : way < 0 && pin > NEXT;
  if (!passed && !(pin_near && d > SCOPE_OFF_M)) return;
  if (!way && (!pin_near || pin_near_next == NEXT)) NEXT = pin < last ? pin + 1 : -1;
  unpin();
}
static int scope_for(void) {
  if (!S.scope) return -1;
  if (scope >= 0) {
    double d = wp_metres(scope);
    bool chosen = scope == pin;
    scope_min = fmin(scope_min, d);
    bool passed = !chosen && (scope_min <= SCOPE_PASS_M || d > scope_min + 5);
    if (d > (passed ? SCOPE_OFF_M : SCOPE_ON_M)) { scope_done = scope; scope = -1; }
  }
  int want = pin >= 0 ? pin : NEXT;
  if (scope >= 0 && pin >= 0 && scope != want) scope = -1;
  if (scope < 0 && want >= 0 && (want != scope_done || want == pin) && wp_metres(want) <= SCOPE_ON_M) { scope = want; scope_min = wp_metres(want); }
  return scope;
}
static const char *metres(char *b, size_t n, double d) { return d >= 1000 ? say_to(b, n, "%.2f km", d / 1000) : say_to(b, n, "%.0f m", floor(d + .5)); }
void next_waypoint(const Located *r) {
  static const char *points[] = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};
  if (!SHOWN || !U.any || !known(U.lat)) { shown.on = false; card_draw(); return; }
  int last = M->wps - 1;
  double dist = 0;
  bool direct = false, on = r->best && NEXT != -1;
  if (on) {
    int leg = r->leg, was = NEXT;
    // a mission that ends back at home: before it starts, the UAV is also at the end of the last leg
    if (was == 0 && leg == last - 1 && last > 0 && metres_between(U.lat, U.lon, M->home_lat, M->home_lon) < 30) on = false;
    else {
      NEXT = r->forward ? leg + 1 : leg;
      dist = fabs(W->wp_d[NEXT] - r->d);
      if (r->forward && NEXT == last && was == last && dist < 15) NEXT = -1;   // home next, only after flying towards the last one
    }
  }
  go_on(on && NEXT != -1 ? (r->forward ? 1 : -1) : 0);
  if (!on || NEXT == -1) { dist = NEXT == -1 ? metres_between(U.lat, U.lon, M->home_lat, M->home_lon) : metres_between(U.lat, U.lon, M->wp[NEXT].lat, M->wp[NEXT].lon); direct = true; }
  char wp[24];
  double slat = NONE, slon = 0;
  say_to(wp, sizeof wp, NEXT == -1 ? "Home" : "WP%d", wp_number(NEXT));
  snprintf(shown.note, sizeof shown.note, "%s", direct ? "direct (off the route)" : "");
  if (S.have_target) {
    dist = metres_between(U.lat, U.lon, S.target_lat, S.target_lon);
    target_scope = dist <= (target_scope ? SCOPE_ON_M + 10 : SCOPE_ON_M);
    snprintf(shown.name, sizeof shown.name, "Target");
    snprintf(shown.note, sizeof shown.note, "%s of the UAV · next %s", points[(int)floor(bearing(U.lat, U.lon, S.target_lat, S.target_lon) / 45 + .5) % 8], wp);
    if (target_scope) { slat = S.target_lat; slon = S.target_lon; }
  } else {
    int si = scope_for(), see = si >= 0 ? si : pin;
    if (see >= 0 && wp_live(see) && (see != NEXT || pin >= 0)) { dist = wp_metres(see); snprintf(shown.note, sizeof shown.note, "%s", pin >= 0 && S.auto_next ? "until it is reached" : ""); }
    if (!S.auto_next) snprintf(shown.note, sizeof shown.note, "manual");
    if (see >= 0 && wp_live(see)) say_to(wp, sizeof wp, "WP%d", wp_number(see));
    snprintf(shown.name, sizeof shown.name, "%s", wp);
    if (si >= 0 && wp_live(si)) { slat = wp_live(si)->lat; slon = wp_live(si)->lon; }
  }
  metres(shown.dist, sizeof shown.dist, dist);
  shown.on = true; shown.stale = r->bad; shown.scope_on = known(slat);
  if (shown.scope_on) {
    double s = SCOPE_R / SCOPE_EDGE_M;
    shown.sx = (U.lon - slon) * 111320 * cos(slat * PI / 180) * s; shown.sy = -(U.lat - slat) * 110574 * s;
    double far = hypot(shown.sx, shown.sy), lim = SCOPE_R + 6;
    if (far > lim) { shown.sx *= lim / far; shown.sy *= lim / far; }
    shown.sx = floor(shown.sx * 2 + .5) / 2; shown.sy = floor(shown.sy * 2 + .5) / 2;
    shown.turn = floor(COURSE * 2 + .5) / 2;
  }
  card_draw();
}
void card_act(int what) {
  if (what == A_FOLD_CARD) { S.card_open = !S.card_open; live_all(); return; }
  if (!M) return;
  int last = lives() - 1, see = scope >= 0 ? scope : pin >= 0 ? pin : NEXT == -1 ? last + 1 : NEXT;
  if (what == A_PREV) { S.auto_next = false; pin_wp(maxi(0, mini(last, see - 1))); }
  if (what == A_NEXT) { S.auto_next = false; pin_wp(mini(last, maxi(0, see + 1))); }
  if (what == A_AUTO) { S.auto_next = !S.auto_next; if (!S.auto_next && see <= last) pin_wp(see); }
  char b[160];
  if (what == A_TARGET_HERE && U.any && !problem(b, sizeof b)) { set_target(true, U.lat, U.lon); return; }
  if (what == A_TARGET_OFF) { set_target(false, 0, 0); return; }
  live_all();
}

// ---- drawing
static void ring(plutovg_canvas_t *g, double x, double y, double r, u32 c, double wide, float on, float off) {
  float d[2] = {on, off};
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)x, (float)y, (float)r); ink(g, c, 1); plutovg_canvas_set_line_width(g, (float)wide);
  if (on > 0) plutovg_canvas_set_dash_array(g, d, 2);
  plutovg_canvas_stroke(g);
  if (on > 0) plutovg_canvas_set_dash_array(g, NULL, 0);
}
static void tool(Page *d, double *x, double w, int a, const char *label, bool on, const char *tip) {
  button(d, *x, 0, w, 18, label, 12, false, hot(&CARD, a, 0));
  double y = 0;
  if (on) { pround(d, *x, y, w, 18, 3, 0xff9800, 1, 0xff9800, 1); ptext(d, SANSB, 12, *x + w / 2, 13, 0x111111, MIDDLE, label); }
  if (a == A_TARGET_HERE) {   // ⌖
    plutovg_canvas_t *g = d->p->g; double k = d->k, cx = d->x + (*x + w / 2) * k, cy = d->y + 9 * k; u32 c = T.ink;
    ring(g, cx, cy, 3 * k, c, 1.2 * k, 0, 0);
    ink(g, c, 1);
    line(g, cx - 5.5 * k, cy, cx - 1.5 * k, cy, 1.2 * k); line(g, cx + 1.5 * k, cy, cx + 5.5 * k, cy, 1.2 * k); line(g, cx, cy - 5.5 * k, cx, cy - 1.5 * k, 1.2 * k); line(g, cx, cy + 1.5 * k, cx, cy + 5.5 * k, 1.2 * k);
  }
  board_zone(&CARD, *x, d->y / d->k, w, 18, a, 0, tip);
  *x += w + 3;
}
bool shown_card(void) { return shown.on; }
void card_draw(void) {
  static char was[300];
  char key[300];
  bool open = S.card_open;
  snprintf(key, sizeof key, "%d%d%d%d%d%d|%s|%s|%s|%.1f %.1f %.1f|%g|%d", shown.on, open, shown.stale, shown.scope_on, S.have_target, S.auto_next, open ? shown.name : "", open ? shown.note : "", open ? shown.dist : "",
    shown.scope_on && open ? shown.sx : 0, shown.scope_on && open ? shown.sy : 0, shown.scope_on && open ? shown.turn : 0, K, LIGHT * 100 + CARD.hot);
  if (!strcmp(key, was)) return;
  memcpy(was, key, sizeof was);
  if (!shown.on) { CARD.t.on = false; stain(CARD.t.was); CARD.t.was = box(0, 0, 0, 0); left_place(); return; }
  Page d;
  bool wide = open && shown.scope_on;
  double w = !open ? 58 : wide ? 412 : 250, h = !open ? 26 : wide ? 67 + 4 + 392 + 2 : 67;
  board_start(&CARD, w, h, &d);
  pround(&d, 0, 0, w, h, 6, T.card, .96, T.card_line, 1);
  u32 name = S.have_target ? (LIGHT ? 0xe65100 : 0xff9800) : LIGHT ? 0x00897b : TEAL;
  if (!open) {
    ptext(&d, MONOB, 16, 9, 19, name, LEFT, "→");
    board_zone(&CARD, 0, 0, w, h, A_FOLD_CARD, 0, "Show the distance to the next waypoint");
    button(&d, 31, 4, 22, 18, "+", 13, false, hot(&CARD, A_FOLD_CARD, 0));
  } else {
    char t[40];
    ptext(&d, MONOB, S.have_target ? 18 : 22, 11, 34, name, LEFT, say_to(t, sizeof t, "→ %s", shown.name));
    ptext(&d, MONO, strlen(shown.dist) > 6 ? 24 : 31, 213, 34, T.ink, RIGHT, shown.dist);
    button(&d, 223, 5, 22, 18, "–", 13, false, hot(&CARD, A_FOLD_CARD, 0));
    board_zone(&CARD, 223, 5, 22, 18, A_FOLD_CARD, 0, "Hide");
    ptext(&d, SANS, 11, 11, 56, T.soft, LEFT, shown.note);
    Page q = {d.p, d.k, 0, 43 * d.k};
    double x = 239 - (S.have_target ? 43 : 95.7);
    if (S.have_target) { tool(&q, &x, 20, A_TARGET_HERE, NULL, false, "Move the target to where the UAV is now"); tool(&q, &x, 20, A_TARGET_OFF, "✕", false, "Remove the target: back to the waypoints"); }
    else {
      tool(&q, &x, 23, A_PREV, "◀", false, "Waypoint before (manual: the card stays on it)"); tool(&q, &x, 23, A_NEXT, "▶", false, "Waypoint after (manual: the card stays on it)");
      tool(&q, &x, 20.7, A_AUTO, "A", S.auto_next, S.auto_next ? "Automatic is on: goes to the next waypoint once this one is reached. Click for manual: stay on this one" : "Manual: stays on this waypoint. Click for automatic: go to the next one once this one is reached");
      tool(&q, &x, 20, A_TARGET_HERE, NULL, false, "Target here: place a target where the UAV is now (or middle-click the map)");
    }
    if (wide) {
      plutovg_canvas_t *g = d.p->g; double k = d.k, s = SCOPE_R / SCOPE_EDGE_M, cx = 206 * k, cy = (71 + 196) * k;
      ring(g, cx, cy, 20 * s * k, 0x777777, k, (float)(2 * k), (float)(3 * k)); ring(g, cx, cy, 10 * s * k, 0x66bb6a, 1.5 * k, 0, 0);
      Page c = {d.p, k, cx, cy};
      ptext(&c, MONO, 11, 20 * s + 3, 4, 0x9e9e9e, LEFT, "20 m"); ptext(&c, MONO, 11, 10 * s + 3, 4, 0x66bb6a, LEFT, "10 m");
      ink(g, LIGHT ? 0x222222 : 0xffffff, 1); line(g, cx, cy - 4 * k, cx, cy + 4 * k, 1.2 * k); line(g, cx - 4 * k, cy, cx + 4 * k, cy, 1.2 * k);
      plutovg_canvas_save(g);
      plutovg_canvas_translate(g, (float)(cx + shown.sx * k), (float)(cy + shown.sy * k)); plutovg_canvas_scale(g, (float)(k * 8 / 11), (float)(k * 8 / 11));
      draw_uav(g, 1, shown.turn, 11);
      plutovg_canvas_restore(g);
    }
  }
  CARD.t.opacity = shown.stale ? 115 : 256;
  CARD.t.on = true; left_place();
}

// ---- the altitude marker of the flight panel ([horizon] altitude_marker, marker_mode, ...)
double marker_alt(void) {
  static struct { double key; int i; double min; } at = {NONE, 0, INFINITY};
  char b[160];
  if (!C.marker || !SHOWN || problem(b, sizeof b)) return NONE;
  if (strcmp(C.marker_mode, "strg")) {   // normal: the waypoint the card shows, in WP mode only
    const char *m = U.mode;
    while (*m == ' ') m++;
    if (SDL_strncasecmp(m, "WP", 2)) return NONE;
    int i = pin >= 0 ? pin : NEXT;
    return i >= 0 && i < M->wps ? W->wp_asl[i] : NONE;
  }
  int last = M->wps - 1;
  double key = 0;
  for (int i = 0; i <= last; i++) key = key * 1.0000001 + M->wp[i].lat * (i + 1) + M->wp[i].lon * (i + 7);
  if (at.key != key) {   // a new mission: the closest waypoint, WP1 while the UAV is still at home
    int i = 0;
    for (int k = 1; k <= last; k++) if (wp_metres(k) < wp_metres(i)) i = k;
    if (i == last && last > 0 && metres_between(U.lat, U.lon, M->home_lat, M->home_lon) < 30) i = 0;
    at.key = key; at.i = i; at.min = wp_metres(i);
  }
  while (at.i <= last) {
    double d = wp_metres(at.i);
    at.min = fmin(at.min, d);
    double away = d - at.min;
    bool closer = C.marker_early && at.i < last && away > C.marker_jitter && wp_metres(at.i + 1) < d;
    if (away <= fmax(C.marker_away, C.marker_jitter) && !closer) break;
    at.i++; at.min = INFINITY;
  }
  return at.i <= last ? W->wp_asl[at.i] : NONE;
}
