// Making and changing missions: the waypoints on the map (add, drag, delete), the box of one (altitude, speed, type),
// a mission from nothing, Save. The rules and words are the page's (static/app.js: editOp(), wpPopup(), newMission()).
// Every edit is done by uavmap on the whole mission file (lib/mission_edit.py), one after the other; the route is
// checked again after it. What is open and its checks: app.c.
#include "ui.h"
#define WP_CLR_WINDOW_M 25.            // the clearance in the box: the lowest this near the waypoint
#define NEW_ALT_M 100.                 // WP1 of a new mission, above the ground there
#define TIP_H 11.
#define TIP_OFF 14.                    // the box's point, above the middle of the mark
#define GREY 0x37474f
#define RED 0xb71c1c
Board WPPOP;
bool UNSAVED;

static Wp *list; static int count_;    // the waypoints in the file's order, as uavmap last gave them
static bool edited; static int rev;    // edited: not the route that was checked last
static struct { bool on, sent, home_in, asked, at_in, relative; double lat, lon, home_lat, home_lon, ground, at_ground, due; int serial, adds; double add[16][2]; } FRESH;   // a mission started on the map
static struct { bool on, folded, over_home, dirty; int i, type, raw, serial; char alt[40], speed[40], hold[40], set[140]; double alt_at, set_at; } P;    // the open box
static int serial; static double check_at;
static int drag = -1; static double drag_x, drag_y; static Box drag_was;

bool edit_on(void) { return edited; }
bool edit_new(void) { return FRESH.on; }
int edit_rev(void) { return rev; }
int edit_dragged(void) { return drag; }
const Wp *edit_list(int *n) {
  if (count_) { *n = count_; return list; }
  *n = M ? M->edit ? M->edits : M->wps : 0;
  return M ? M->edit ? M->edit : M->wp : NULL;
}
static bool too_short(void) { return FRESH.on && count_ < 2; }   // one waypoint is no route yet
bool edit_too_short(void) { return too_short(); }
static double ground(void) { double g = M ? M->home : FRESH.on ? FRESH.ground : NONE; return known(g) ? g : S.home_alt; }
double edit_ground(void) { return FRESH.on && !M ? FRESH.ground : NONE; }
static bool absolute(const Wp *w) { return !strcmp(S.alt_mode, "asl") || (!strcmp(S.alt_mode, "auto") && (w->p3 & 1)); }
static double asl_of(const Wp *w) { return absolute(w) ? w->alt : ground() + w->alt; }
static double whole(double v) { return floor(v + .5); }
static bool number(const char *s, double *v) {
  char t[40], *e; snprintf(t, sizeof t, "%s", s);
  for (char *q = t; *q; q++) if (*q == ',') *q = '.';
  *v = strtod(t, &e); while (*e == ' ') e++;
  return e != t && !*e && isfinite(*v);
}

// ---- typed values that were refused: they stop Save, or the change of mission, once
static struct { bool set; int i; char why[300]; } bad[40]; static int bads;
static void bad_gone(bool set, int i) { for (int k = 0; k < bads; k++) if (bad[k].set == set && bad[k].i == i) { memmove(bad + k, bad + k + 1, (size_t)(--bads - k) * sizeof *bad); return; } }
static void bad_put(bool set, int i, const char *why) {
  bad_gone(set, i);
  if (bads == countof(bad)) bads--;
  bad[bads].set = set; bad[bads].i = i; snprintf(bad[bads].why, sizeof bad->why, "%s", *why ? why : "edit failed");
  size_t n = strlen(bad[bads].why);
  if (bad[bads].why[n - 1] != '.' && n + 1 < sizeof bad->why) memcpy(bad[bads].why + n, ".", 2);
  bads++;
}

// ---- the edits, one after the other
enum { OP_READ, OP_NEW, OP_MOVE, OP_ALT, OP_SET, OP_INSERT, OP_ADD, OP_DELETE };
static const char *const OPS[] = {"read", "new", "move", "alt", "set", "insert", "add", "delete"};
typedef struct Op { struct Op *next; int kind, doc, i, open, box, was; char *more, set[140]; bool after, stopped; } Op;    // open: the waypoint whose box opens then, -1; box: the box that sent it; was, set: the value before
static Op *queue; static bool asking;
static void (*then_)(int); static int then_arg, then_doc; static char then_again[40];
static void next_op(void);
static void check_soon(void) { check_at = too_short() ? 0 : now_s() + ST.recheck; }
static Op *put_op(int kind, int i, const char *format, ...) {
  char b[500] = ""; va_list a; va_start(a, format); vsnprintf(b, sizeof b, format, a); va_end(a);
  Op *q = need(sizeof *q), **at = &queue;
  q->kind = kind; q->doc = DOC; q->i = i; q->open = -1; q->more = copy_text(b);
  if (kind != OP_READ) {
    rev++; check_at = 0; q->stopped = doc_stop();   // a route check still running is for the mission before this edit
    if (kind == OP_INSERT || kind == OP_DELETE || kind == OP_ADD) card_renumbered();
  }
  while (*at) at = &(*at)->next;
  *at = q;
  return q;
}
// INAV flies fly-by-home waypoints to home: the map shows them there
static void at_home(void) {
  double la, lo;
  if (M && strcmp(M->home_src, "WP1")) { la = M->home_lat; lo = M->home_lon; } else if (M && count_ && !list[0].at_home) { la = list[0].lat; lo = list[0].lon; } else return;
  for (int i = 0; i < count_; i++) if (list[i].at_home) { list[i].lat = la; list[i].lon = lo; }
}
static void take_list(const J *j) {
  const J *a = jget(j, "wps");
  count_ = 0; list = grow(list, (size_t)(jcount(a) + 1) * sizeof *list);
  for (const J *k = a ? a->kids : NULL; k; k = k->next) {
    const char *t = jstr(k, "action", "");
    list[count_] = (Wp){.lat = jnum(k, "lat", 0), .lon = jnum(k, "lon", 0), .alt = jnum(k, "alt", 0), .p3 = (int)jnum(k, "p3", 0), .index = count_, .at_home = jbool(k, "at_home", false),
      .act = !strcmp(t, "POSHOLD_TIME") ? 3 : !strcmp(t, "LAND") ? 8 : 1, .p1 = (int)jnum(k, "p1", 0), .p2 = (int)jnum(k, "p2", 0)};
    count_++;
  }
  at_home();
}
static void new_ground(void);
static void open_box(int i, bool jumped);
static void show_again(void) { map_stale(); side_again(); if (P.on) edit_refresh(); live_all(); }
static void done_op(const Op *q, const J *j) {
  if (q->kind == OP_READ) { if (!edited) { take_list(j); show_again(); } return; }
  if (q->kind == OP_ALT) bad_gone(false, q->i);
  if (q->kind == OP_SET) bad_gone(true, q->i);
  if (q->kind == OP_DELETE) { bad_gone(false, q->i); bad_gone(true, q->i); }
  doc_edited(jstr(j, "mission", "")); rev++; UNSAVED = true;
  int n = jcount(jget(j, "wps")); bool renumber = q->kind == OP_INSERT || q->kind == OP_DELETE || q->kind == OP_ADD;
  if (renumber && drag >= 0) edit_drag_off();        // its number may be another one now
  if (FRESH.on && M && n < 2) {                      // back to one waypoint: no route, so no check of it either
    double g = M->home, la = M->home_lat, lo = M->home_lon;
    doc_unroute(); FRESH.ground = g; FRESH.home_lat = la; FRESH.home_lon = lo;
  }
  if (renumber) card_shift(q->kind == OP_DELETE ? -1 : q->kind == OP_INSERT ? 1 : 0, q->i + q->after, n);
  take_list(j); edited = true;
  if (!M) say_now(GREY, n < 2 ? "New mission. Double-click the map to add WP2." : "New mission, %d waypoints. The route is checked in a moment…", n); else say_now(GREY, "EDITED: checking the route…");
  if (FRESH.on && !M) new_ground();
  show_again();
  if (q->open >= 0) open_box(q->open, false);
  check_soon();
}
static void refused_op(const Op *q, const char *why) {
  if (q->kind == OP_READ) return;                    // the route check says what is wrong with the file
  if (q->kind == OP_ALT || q->kind == OP_SET) bad_put(q->kind == OP_SET, q->i, why);
  bool mine = P.on && P.serial == q->box;            // still to be corrected
  if (q->kind == OP_ALT && mine && P.raw == (int)atof(q->set)) { P.raw = q->was; P.dirty = true; }
  if (q->kind == OP_SET && mine) snprintf(P.set, sizeof P.set, "%s", q->set);
  if (q->kind == OP_NEW) FRESH.on = false;
  say_now(RED, "Edit not applied: %s", why);
  show_again();
  if (edited || q->stopped) check_soon();            // earlier edits still need their check
}
static void op_here(Reply r, J *j, void *with) {
  Op *q = with;
  queue = q->next; asking = false;
  if (q->doc == DOC) { if (r.status == 200 && j) done_op(q, j); else refused_op(q, jstr(j, "error", "uavmap does not answer")); }
  free(q->more); free(q);
  next_op();
}
static void next_op(void) {
  while (!asking && queue && queue->doc != DOC) { Op *q = queue; queue = q->next; free(q->more); free(q); }
  if (asking) return;
  if (queue) {
    Str s = {0}; const char *t = doc_text();
    if (queue->kind == OP_NEW) add(&s, "{"); else { add(&s, "{\"mission\":"); add_json(&s, t ? t : ""); add(&s, ",\"mission_no\":%d,", doc_no()); }
    add(&s, "\"op\":\"%s\"%s%s}", OPS[queue->kind], *queue->more ? "," : "", queue->more);
    asking = true; ask("POST", "/api/mission_edit", s.s, op_here, queue); free(s.s);
    return;
  }
  if (!then_) return;                                // all of them are in: what was waiting for that
  void (*f)(int) = then_; int arg = then_arg;
  then_ = NULL;
  if (then_doc != DOC) return;
  if (*then_again && bads) {
    say_now(RED, "WP%d was not changed: %s Correct it, or %s again to go on without that change.", bad[0].i + 1, bad[0].why, then_again);
    bads = 0; side_again(); return;
  }
  f(arg);
}
static void flush(void);
void edit_finish(void (*then)(int), int arg, const char *again) {   // typed values and edits first
  if (FOCUS >= F_WP && FOCUS < F_DATA) form_leave();
  flush();
  then_ = then; then_arg = arg; then_doc = DOC; snprintf(then_again, sizeof then_again, "%s", again ? again : "");
  next_op();
}
static bool exporting;
bool edit_busy(void) { return queue || then_ || exporting || (FRESH.on && (!FRESH.sent || (!M && FRESH.asked))); }   // an answer is on its way (for the tests)
bool edit_waits(void) { return UNSAVED || queue != NULL; }   // there is something that is not saved

// ---- another mission is open, or none
void edit_opened(void) {
  edit_drag_off(); if (P.on) ui_label(NULL, 0, 0); P.on = false; thing_put(&WPPOP.t, false, 0, 0); if (FOCUS >= F_WP && FOCUS < F_DATA) FOCUS = 0;
  count_ = 0; edited = false; rev++; check_at = 0; bads = 0; then_ = NULL; UNSAVED = false; FRESH.on = false;
  if (doc_text()) put_op(OP_READ, 0, "");
  next_op();
}
void edit_checked(void) { edited = false; at_home(); }    // the check of the route as it is now is in

// ---- the box of a waypoint
static double clearance(int i, double v, bool *gap) {      // NONE: not known (gap: no data there), for this height above the sea
  const Wp *c = M ? M->edit ? M->edit : M->wp : NULL; const double *asl = W ? M->edit ? W->edit_asl : W->wp_asl : NULL;
  *gap = false;
  if (!SHOWN || !asl || (M->edit ? M->edits : M->wps) != count_ || !known(asl[i])) return NONE;
  for (int k = 0; k < count_; k++) if (fabs(c[k].lat - list[k].lat) >= 1e-6 || fabs(c[k].lon - list[k].lon) >= 1e-6) return NONE;
  double d = v - asl[i], worst = INFINITY, len = 0; int leg = -1;
  for (int k = 0; k < M->n; k++) {
    if (M->leg[k] + 1 >= M->wps) continue;
    const Wp *a = M->wp + M->leg[k], *b = a + 1; bool from = a->index == i, to = b->index == i; double t = M->t[k];
    if (!from && !to) continue;
    if (leg != M->leg[k]) { leg = M->leg[k]; len = metres_between(a->lat, a->lon, b->lat, b->lon); }
    if (!((from && t * len <= WP_CLR_WINDOW_M) || (to && (1 - t) * len <= WP_CLR_WINDOW_M))) continue;
    if (!known(W->clr[k])) { *gap = true; continue; }
    worst = fmin(worst, W->clr[k] + d * ((from ? 1 - t : 0) + (to ? t : 0)));
  }
  if (*gap || worst == INFINITY) { *gap = true; return NONE; }
  return worst;
}
static const char *const TYPES[] = {"WAYPOINT", "POSHOLD_TIME", "LAND"};
static bool stale;
void edit_again(void) { stale = true; }
static void set_of(char *b, size_t n) { snprintf(b, n, "%d|%s|%s", P.type, P.speed, P.type == 1 ? P.hold : ""); }
static void send_alt(void) {
  P.alt_at = 0;
  if (!P.on || !P.dirty || P.i >= count_) return;
  double v, g = ground(); const Wp *w = list + P.i; bool ab = absolute(w);
  if (!number(P.alt, &v) || (P.over_home ? ab : !ab && !known(g))) {
    bad_put(false, P.i, "enter a valid altitude and home elevation.");
    say_now(RED, "WP%d: enter a valid altitude and home elevation.", P.i + 1); return;
  }
  int raw = (int)whole(P.over_home || ab ? v : v - g), was = P.raw;
  P.dirty = false; bad_gone(false, P.i);             // this value is the one that counts now
  if (raw == was) return;
  P.raw = raw;
  Op *q = put_op(OP_ALT, P.i, "\"index\":%d,\"alt\":%d,\"alt_mode\":\"%s\"", P.i, raw, S.alt_mode);
  q->box = P.serial; q->was = was; snprintf(q->set, sizeof q->set, "%d", raw);
  next_op();
}
static void trimmed(char *b, size_t n, const char *s) { while (*s == ' ') s++; snprintf(b, n, "%s", s); for (char *q = b; *q; q++) if (*q == ',') *q = '.'; size_t k = strlen(b); while (k && b[k - 1] == ' ') b[--k] = 0; }
static void send_set(void) {
  char now[140], a[40], b[40]; Str s = {0};
  P.set_at = 0;
  if (!P.on || P.i >= count_) return;
  set_of(now, sizeof now);
  if (!strcmp(now, P.set)) return;
  bad_gone(true, P.i);
  trimmed(a, sizeof a, P.speed); trimmed(b, sizeof b, P.type == 1 ? P.hold : "");
  add(&s, "\"index\":%d,\"type\":\"%s\",\"speed\":", P.i, TYPES[P.type]); add_json(&s, a); add(&s, ",\"hold\":"); add_json(&s, b);
  Op *q = put_op(OP_SET, P.i, "%s", s.s); free(s.s);
  q->box = P.serial; snprintf(q->set, sizeof q->set, "%s", P.set); snprintf(P.set, sizeof P.set, "%s", now);
  next_op();
}
static void flush(void) { send_alt(); send_set(); }
void edit_close(void) {                // what was typed counts
  if (!P.on) return;
  if (FOCUS >= F_WP && FOCUS < F_DATA) form_leave();
  if (MENU_OPEN == M_SELECT && CHOOSING == F_WP_TYPE) ui_menu(M_NONE, 0, 0);
  flush(); P.on = false; thing_put(&WPPOP.t, false, 0, 0); ui_label(NULL, 0, 0);
}
static void place_box(void) {
  if (!P.on || P.i >= count_ || !WPPOP.t.p) return;
  double x, y; map_xy(list[P.i].lat, list[P.i].lon, &x, &y);
  WPPOP.t.clip = MAPBOX;
  thing_put(&WPPOP.t, true, x - WPPOP.t.p->w / 2., y - TIP_OFF * K - WPPOP.t.p->h);
}
void edit_moved(void) { place_box(); }
static void open_box(int i, bool jumped) {   // jumped: with ‹ › (the map slides instead)
  if (i < 0 || i >= count_) return;
  edit_close();
  const Wp *w = list + i; double g = ground(), a, cms = w->act == 3 ? w->p2 : w->p1;
  P.on = true; P.folded = P.dirty = false; P.i = i; P.serial = ++serial; P.alt_at = P.set_at = 0;
  P.over_home = !absolute(w) && !known(g);           // no ground height known at home: the number of the file, above home
  a = P.over_home ? w->alt : asl_of(w); P.raw = (int)w->alt;
  *P.alt = *P.speed = 0;
  if (known(a)) snprintf(P.alt, sizeof P.alt, "%.0f", whole(a));
  P.type = w->act == 3 ? 1 : w->act == 8 ? 2 : 0;
  if (cms >= 50) snprintf(P.speed, sizeof P.speed, "%g", cms / 100);
  snprintf(P.hold, sizeof P.hold, "%d", w->act == 3 ? w->p1 : 30);
  set_of(P.set, sizeof P.set);
  WPPOP.hot = -1; edit_again(); edit_flush();
  if (jumped) return;                                // all of it on the map, with some room round it
  double x = WPPOP.t.x, y = WPPOP.t.y, r = 20 * K, dx = 0, dy = 0; const Pic *p = WPPOP.t.p; Box m = MAPBOX;
  if (x + p->w + r > m.x + m.w) dx = m.x + m.w - r - x - p->w;
  if (x + dx < m.x + r) dx = m.x + r - x;
  if (y + p->h + r > m.y + m.h) dy = m.y + m.h - r - y - p->h;
  if (y + dy < m.y + r) dy = m.y + r - y;
  if (dx || dy) { map_drag((int)ceil(dx), (int)ceil(dy)); map_seen(); }
}
void edit_refresh(void) {              // the route check is in, or the height of home: the same box in the other unit, unless it is being used
  if (!P.on) return;
  if (P.i >= count_) { P.on = false; thing_put(&WPPOP.t, false, 0, 0); ui_label(NULL, 0, 0); return; }
  bool over = !absolute(list + P.i) && !known(ground());
  if (over == P.over_home || (FOCUS >= F_WP && FOCUS < F_DATA) || P.dirty) edit_again(); else { bool f = P.folded; open_box(P.i, true); P.folded = f; edit_again(); }
}
static double jump_x, jump_y;
static void jump(int n) {              // the map slides, so that the box stays at the same place on the screen
  if (n < 0 || n >= count_) return;
  double x, y; map_xy(list[n].lat, list[n].lon, &x, &y);
  int dx = (int)lround(jump_x - x), dy = (int)lround(jump_y - y);
  if (dx || dy) { map_drag(dx, dy); map_seen(); }
  open_box(n, true);
}
static double far(double la, double lo, const Wp *w) { return metres_between(la, lo, w->lat, w->lon); }
static void insert(bool after) {       // halfway along the leg; before the first: towards home; after the last: a bit further on
  int i = P.i; Wp w = list[i]; double la, lo, pla = NONE, plo = 0; bool there = false;
  if (i) { pla = list[i - 1].lat; plo = list[i - 1].lon; } else if (M) { pla = M->home_lat; plo = M->home_lon; } else if (doc_home(&la, &lo)) { pla = la; plo = lo; }
  bool prev = known(pla) && far(pla, plo, &w) > 5;
  if (!after) { if (prev) { la = (pla + w.lat) / 2; lo = (plo + w.lon) / 2; there = true; } }
  else if (i + 1 < count_) { la = (w.lat + list[i + 1].lat) / 2; lo = (w.lon + list[i + 1].lon) / 2; there = true; }
  else if (prev) { double k = fmin(.5, 300 / far(pla, plo, &w)); la = w.lat + (w.lat - pla) * k; lo = w.lon + (w.lon - plo) * k; there = true; }
  if (!there) { la = w.lat + (after ? .0005 : -.0005); lo = w.lon; }   // about 55 m
  edit_close();                        // typed values go in first
  Op *q = put_op(OP_INSERT, i, "\"index\":%d,\"where\":\"%s\",\"lat\":%.10f,\"lon\":%.10f", i, after ? "after" : "before", la, lo);
  q->after = after; q->open = i + after; next_op();
}
static void step_alt(double by) {
  char t[40]; double v;
  if (!number(P.alt, &v)) v = 0;
  form_put(F_WP_ALT, say_to(t, sizeof t, "%.7g", v + by)); edit_typed(F_WP_ALT, t, false);
}

// ---- a mission from nothing: WP1 where the empty map is double-clicked (or New mission here), NEW_ALT_M above the ground there
static void fresh_step(void);
static void home_ground_here(Reply r, J *j, void *with) {
  if ((intptr_t)with != FRESH.serial || !FRESH.on) return;
  FRESH.ground = r.status == 200 ? jnum(j, "ground", NONE) : NONE; FRESH.home_in = true; FRESH.asked = false;
  side_again(); if (P.on) edit_refresh();
  fresh_step();
}
static void at_ground_here(Reply r, J *j, void *with) {
  if ((intptr_t)with != DOC || !FRESH.on) return;
  FRESH.at_ground = r.status == 200 ? jnum(j, "ground", NONE) : NONE; FRESH.at_in = true;
  fresh_step();
}
static void ask_ground(double lat, double lon, Then then, int with) { char p[120]; ask("GET", say_to(p, sizeof p, "/api/ground_at?lat=%.10f&lon=%.10f", lat, lon), NULL, then, (void *)(intptr_t)with); }
static void new_ground(void) {         // the ground at home of a mission not checked yet
  double la, lo;
  if (!doc_home(&la, &lo)) { if (count_) { la = list[0].lat; lo = list[0].lon; } else { la = FRESH.lat; lo = FRESH.lon; } }
  if (FRESH.serial && fabs(la - FRESH.home_lat) < 5e-8 && fabs(lo - FRESH.home_lon) < 5e-8) return;
  FRESH.home_lat = la; FRESH.home_lon = lo; FRESH.ground = NONE; FRESH.home_in = false; FRESH.asked = true; FRESH.serial = ++serial;
  ask_ground(la, lo, home_ground_here, FRESH.serial);
}
static void add_at(double lat, double lon) { put_op(OP_ADD, 0, "\"lat\":%.10f,\"lon\":%.10f", lat, lon); }
static void fresh_step(void) {         // WP1, once the heights it needs are known
  if (!FRESH.on || FRESH.sent) return;
  bool asl = !strcmp(S.alt_mode, "asl"); double alt = NEW_ALT_M;
  if (!FRESH.relative) {               // the number in the file depends on the ground: wait for it
    if (!FRESH.home_in || !FRESH.at_in) return;
    if (asl && !known(FRESH.at_ground)) { doc_begin(); say_now(RED, "The ground height here is not known, so WP1 cannot get an altitude above sea level. Choose \"Relative to home\" in the panel and try again."); return; }
    if (asl) alt += FRESH.at_ground; else if (known(FRESH.at_ground) && known(FRESH.ground)) alt += FRESH.at_ground - FRESH.ground;
  } else if (!FRESH.home_in && now_s() < FRESH.due) return;   // known at once where the data is on this computer
  FRESH.sent = true;
  put_op(OP_NEW, 0, "\"lat\":%.10f,\"lon\":%.10f,\"alt\":%.0f,\"alt_mode\":\"%s\"", FRESH.lat, FRESH.lon, whole(alt), asl ? "asl" : "rel")->open = FRESH.adds ? -1 : 0;
  for (int i = 0; i < FRESH.adds; i++) add_at(FRESH.add[i][0], FRESH.add[i][1]);
  next_op();
}
static void new_mission(double lat, double lon) {
  double la, lo;
  doc_begin();
  memset(&FRESH, 0, sizeof FRESH);
  FRESH.on = true; FRESH.lat = lat; FRESH.lon = lon; FRESH.ground = FRESH.at_ground = NONE; FRESH.due = now_s() + .3;
  bool away = doc_home(&la, &lo) && metres_between(lat, lon, la, lo) > 1;
  FRESH.relative = !away && strcmp(S.alt_mode, "asl");
  say_now(GREY, "New mission…"); estimate_ask();
  new_ground();
  if (!FRESH.relative) ask_ground(lat, lon, at_ground_here, DOC);
}
bool edit_open(void) { return M || edited || FRESH.on; }     // there is a mission on the map
void edit_add_here(double lat, double lon) {   // the next waypoint goes here; on the empty map: the first one of a new mission
  lon = fmod(fmod(lon + 180, 360) + 360, 360) - 180;
  if (!doc_text() && !FRESH.on) { new_mission(lat, lon); return; }
  if (FRESH.on && !FRESH.sent) { if (FRESH.adds < countof(FRESH.add)) { FRESH.add[FRESH.adds][0] = lat; FRESH.add[FRESH.adds++][1] = lon; } return; }   // WP1 is still on its way
  if (!edit_open()) return;
  add_at(lat, lon); next_op();
}
static double new_at[2];
static void new_yes(int unused) { (void)unused; new_mission(new_at[0], new_at[1]); }

// ---- Save
static int save_rev, save_doc; static char save_mode[8], save_how[300]; static char *save_text; static u32 save_col; static char *save_to;
static void exported(Reply r, J *j, void *with) {
  (void)with; exporting = false;
  if (save_doc != DOC) return;
  const char *t = jstr(j, "mission", NULL), *mode = jstr(j, "mode", "");
  if (r.status != 200 || !t) { say_now(RED, "Not saved: %s%s", jstr(j, "error", "uavmap does not answer"), FRESH.on && !M && !known(ground()) ? ". Type it in \"Home m ASL\" and save again." : ""); return; }
  if (save_rev != rev || strcmp(save_mode, S.alt_mode)) { say_now(RED, "Mission changed during export. Save again."); return; }
  Str s = {0};
  add(&s, "altitudes %s", !strcmp(mode, "asl") ? "m ASL" : !strcmp(mode, "relative") ? "relative to home" : !strcmp(mode, "keep") ? "as in the file" : mode);
  int n = 0; for (const J *k = jget(j, "problems") ? jget(j, "problems")->kids : NULL; k; k = k->next) add(&s, "%s%s", n++ ? "; " : " · check: ", jstr(k, NULL, ""));
  snprintf(save_how, sizeof save_how, "%s", s.s); free(s.s); save_col = n ? 0xe65100 : 0x1b5e20;
  free(save_text); save_text = copy_text(t);
  if (save_to) { char *f = save_to; save_to = NULL; edit_save_to(f); free(f); } else choose_save();
}
void edit_save_to(const char *path) {  // the place that was chosen; "": none
  char *t = save_text; save_text = NULL;
  if (!t || !*path) { free(t); return; }
  SDL_RWops *f = SDL_RWFromFile(path, "wb"); size_t n = strlen(t); bool ok = f && SDL_RWwrite(f, t, 1, n) == n;
  if (f && SDL_RWclose(f)) ok = false;
  free(t);
  if (!ok) { say_now(RED, "Not saved: this file cannot be written: %s", path); return; }
  if (save_doc == DOC) { if (save_rev == rev) UNSAVED = false; doc_saved(path, save_rev == rev); }
  const char *name = path; for (const char *c = path; *c; c++) if (*c == '/' || *c == '\\') name = c + 1;
  say_now(save_col, "Saved %s · %s", name, save_how); side_again();
}
static void export_now(int unused) {
  Str s = {0}; double la, lo; const char *src = "set on map"; bool home = M != NULL;
  (void)unused;
  if (M) { la = M->home_lat; lo = M->home_lon; src = M->home_src; } else if (FRESH.on) home = doc_home(&la, &lo);
  save_doc = DOC; save_rev = rev; snprintf(save_mode, sizeof save_mode, "%s", S.alt_mode);
  add(&s, "{\"mission\":"); add_json(&s, doc_text()); add(&s, ",\"mission_no\":%d,\"alt_mode\":\"%s\",\"home_ground\":", doc_no(), S.alt_mode);
  if ((M || FRESH.on) && known(ground())) add(&s, "%.10g", ground()); else add(&s, "null");
  add(&s, ",\"home\":");
  if (home) { add(&s, "{\"lat\":%.10f,\"lon\":%.10f,\"src\":", la, lo); add_json(&s, src); add(&s, "}"); } else add(&s, "null");
  add(&s, "}");
  exporting = true; ask("POST", "/api/mission_export", s.s, exported, NULL); free(s.s);
}
void edit_save(const char *path) {     // path: no question for the place (tests)
  free(save_to); save_to = path ? copy_text(path) : NULL;
  if (!doc_text()) { say_now(RED, "Nothing to save: load a mission first"); return; }
  if (too_short()) { say_now(RED, "Not saved: a route needs at least 2 waypoints. Double-click the map to add WP2."); return; }
  edit_finish(export_now, 0, "press Save");
}

// ---- actions, fields, time
void edit_act(int a, int arg) {
  switch (a) {
    case A_ADD_AT: edit_add_here(PLACE_LAT, PLACE_LON); break;
    case A_NEW_AT:
      if (P.on) edit_close();          // a value still being typed is a change too
      new_at[0] = PLACE_LAT; new_at[1] = PLACE_LON;
      if (edit_waits()) dialog("Start a new mission here? The open one has changes that are not saved.", "New mission", new_yes, 0); else new_yes(0);
      break;
    case A_SAVE: edit_save(NULL); break;
    case A_WP_STEP: if (P.on) step_alt(arg); break;
    case A_WP_FOLD: P.folded = !P.folded; edit_again(); break;
    case A_WP_DEL: {
      if (!P.on) break;
      int i = P.i; edit_close();
      if (FRESH.on && count_ < 2) { doc_begin(); break; }      // its only waypoint
      put_op(OP_DELETE, i, "\"index\":%d,\"to_one\":%s", i, FRESH.on ? "true" : "false"); next_op(); break; }
    case A_WP_INS: if (P.on) insert(arg); break;
    case A_WP_GO: if (P.on && arg >= 0 && arg < count_) { map_xy(list[P.i].lat, list[P.i].lon, &jump_x, &jump_y); edit_close(); edit_finish(jump, arg, NULL); } break;
  }
}
int edit_select_of(const char **name, int *n) { static const char *const q[] = {"Waypoint", "Loiter", "Land"}; memcpy(name, q, sizeof q); *n = 3; return P.type; }
void edit_select_done(int k) { if (!P.on) return; P.type = k; send_set(); edit_again(); }
double edit_range(int id, double *lo, double *hi, double *step) { *lo = id == F_WP_ALT ? -1000 : id == F_WP_HOLD; *hi = id == F_WP_ALT ? 20000 : id == F_WP_HOLD ? 32767 : 300; *step = id == F_WP_SPEED ? .5 : 1; return 0; }
void edit_says(int id, char *b, size_t n) { snprintf(b, n, "%s", id == F_WP_ALT ? P.alt : id == F_WP_SPEED ? P.speed : P.hold); }
void edit_typed(int id, const char *s, bool done) {   // sent a moment later, or at once when it is done
  if (!P.on) return;
  char *to = id == F_WP_ALT ? P.alt : id == F_WP_SPEED ? P.speed : P.hold;
  if (strcmp(to, s)) { snprintf(to, sizeof P.alt, "%s", s); if (id == F_WP_ALT) P.dirty = true; edit_again(); }
  if (id == F_WP_ALT) { if (done) send_alt(); else P.alt_at = now_s() + .7; }
  else if (done) send_set(); else P.set_at = now_s() + .7;
}
bool edit_wheel(int x, int y, double by) {
  if (board_hit(&WPPOP, x, y) < 0) return false;
  const Zone *z = board_zone_at(&WPPOP, x, y); double v; char t[40]; int up = by > 0 ? 1 : -1;
  if (!z || z->act != A_FIELD) return true;
  if (z->arg == F_WP_ALT) { step_alt(up); return true; }
  if (!number(z->arg == F_WP_SPEED ? P.speed : P.hold, &v)) v = 0;
  if (z->arg == F_WP_SPEED) { v = fmax(0, v + up); say_to(t, sizeof t, v ? "%.7g" : "", v); } else say_to(t, sizeof t, "%.0f", fmax(1, v + 5 * up));
  form_put(z->arg, t); edit_typed(z->arg, t, false);
  return true;
}
double edit_wake(void) {
  double w = INFINITY, q[] = {P.on ? P.alt_at : 0, P.on ? P.set_at : 0, check_at, FRESH.on && !FRESH.sent ? FRESH.due : 0};
  for (int i = 0; i < countof(q); i++) if (q[i] > 0) w = fmin(w, q[i]);
  return w == INFINITY ? 0 : w;
}
void edit_timers(void) {
  double now = now_s();
  if (P.on && P.alt_at > 0 && now >= P.alt_at) send_alt();
  if (P.on && P.set_at > 0 && now >= P.set_at) send_set();
  if (check_at > 0 && now >= check_at) { check_at = 0; if (drag < 0) doc_check(); else check_at = now + .5; }
  if (FRESH.on && !FRESH.sent && now >= FRESH.due) { FRESH.due = now + 1; if (FRESH.relative) FRESH.home_in |= true; fresh_step(); }
}

// ---- on the map
static bool marks(void) { return count_ && !ROUTE_HIDDEN && (SHOWN || FRESH.on); }
int edit_wp_at(int x, int y) {         // the mark that is there, -1; the last one is on top
  if (!marks()) return -1;
  for (int i = count_ - 1; i >= 0; i--) { double a, b; map_xy(list[i].lat, list[i].lon, &a, &b); if (hypot(a - x, b - y) <= 8 * K) return i; }
  return -1;
}
const char *edit_wp_name(int i, char *b, size_t n) { return say_to(b, n, "WP%d%s", i + 1, i < count_ && list[i].at_home ? " (flown to home)" : ""); }
void edit_click(int i) { if (P.on && P.i == i) edit_close(); else open_box(i, false); }
static void drag_box(Box *b) {         // what the line and the mark take of the screen
  double x0 = drag_x, x1 = drag_x, y0 = drag_y, y1 = drag_y, x, y;
  for (int k = drag - 1; k <= drag + 1; k += 2) if (k >= 0 && k < count_) { map_xy(list[k].lat, list[k].lon, &x, &y); x0 = fmin(x0, x); x1 = fmax(x1, x); y0 = fmin(y0, y); y1 = fmax(y1, y); }
  double r = 9 * K; *b = cut(MAPBOX, box((int)clampd(x0 - r, -1e6, 1e6), (int)clampd(y0 - r, -1e6, 1e6), (int)clampd(x1 - x0 + 2 * r, 0, 2e6), (int)clampd(y1 - y0 + 2 * r, 0, 2e6)));
}
void edit_drag_off(void) { if (drag < 0) return; drag = -1; stain(drag_was); map_stale(); }
void edit_drag(int i, double x, double y) {   // the waypoint is on the way: a thin line to its neighbours
  if (i >= count_) return;
  if (drag != i) { edit_close(); drag = i; drag_was = box(0, 0, 0, 0); map_stale(); }
  drag_x = x; drag_y = y;
  stain(drag_was); drag_box(&drag_was); stain(drag_was);
}
void edit_drop(void) {
  if (drag < 0) return;
  int i = drag; double lat, lon;
  map_place(drag_x, drag_y, &lat, &lon); lon = fmod(fmod(lon + 180, 360) + 360, 360) - 180;
  edit_drag_off();
  list[i].lat = lat; list[i].lon = lon;              // it stays where it was let go until uavmap has it
  card_hold(i, lat, lon);
  put_op(OP_MOVE, i, "\"index\":%d,\"lat\":%.10f,\"lon\":%.10f", i, lat, lon); next_op();
}
void edit_draw(Box c) {
  if (drag < 0 || drag >= count_ || empty(c = cut(c, MAPBOX))) return;
  plutovg_canvas_t *g = SCREEN->g; double x, y;
  plutovg_canvas_save(g); plutovg_canvas_clip_rect(g, (float)c.x, (float)c.y, (float)c.w, (float)c.h);
  ink(g, 0xffffff, .9);
  for (int k = drag - 1; k <= drag + 1; k += 2) if (k >= 0 && k < count_) { map_xy(list[k].lat, list[k].lon, &x, &y); line(g, x, y, drag_x, drag_y, K); }
  draw_wp(g, drag_x, drag_y);
  plutovg_canvas_restore(g);
}

// ---- the box, drawn as the page's (.wppop)
static u32 edge_(void) { return LIGHT ? 0xbbbbbb : 0x555555; }
static void round_(Form *f, double x, double y, double w, double h, double r, int act_, int arg, bool on, bool off, const char *tip) {
  bool lit = !off && f->ha == act_ && f->hg == arg && act_;
  pround(&f->d, x, y, w, h, r, on ? 0x26c6a6 : LIGHT ? (lit ? 0xe0e0e0 : 0xeeeeee) : lit ? 0x3a3a3a : 0x2c2c2c, off ? 0 : 1, on ? 0x26c6a6 : edge_(), off ? .35 : 1);
  board_zone(f->b, x, y, w, h, off ? A_NONE : act_, arg, tip);
}
static void shape(Form *f, double x, double y, const double *p, int n, u32 c, double a) {   // a filled shape round (x, y)
  plutovg_canvas_t *g = f->d.p->g; plutovg_canvas_new_path(g);
  for (int i = 0; i < n; i++) { float px = (float)((x + p[2 * i]) * K), py = (float)((y + p[2 * i + 1]) * K); if (i) plutovg_canvas_line_to(g, px, py); else plutovg_canvas_move_to(g, px, py); }
  plutovg_canvas_close_path(g); ink(g, c, a); plutovg_canvas_fill(g);
}
static void trashcan(Form *f, double x, double y, u32 c) {   // round (x, y): the page's, 24 units drawn 15 wide
  static const struct { int n; float p[8]; } part[] = {{2, {4.5f, 5.5f, 19.5f, 5.5f}}, {4, {9.3f, 5.5f, 9.3f, 3, 14.7f, 3, 14.7f, 5.5f}}, {4, {6.2f, 5.5f, 7.2f, 21, 16.8f, 21, 17.8f, 5.5f}}};
  plutovg_canvas_t *g = f->d.p->g; double u = 15. / 24;
  plutovg_canvas_save(g); plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_ROUND); plutovg_canvas_set_line_join(g, PLUTOVG_LINE_JOIN_ROUND);
  ink(g, c, 1); plutovg_canvas_set_line_width(g, (float)(2 * u * K)); plutovg_canvas_new_path(g);
  for (int i = 0; i < 3; i++) for (int k = 0; k < part[i].n; k++) {
    float px = (float)((x + (part[i].p[2 * k] - 12) * u) * K), py = (float)((y + (part[i].p[2 * k + 1] - 12) * u) * K);
    if (k) plutovg_canvas_line_to(g, px, py); else plutovg_canvas_move_to(g, px, py);
  }
  plutovg_canvas_stroke(g); plutovg_canvas_restore(g);
}
static void draw(void) {
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page r = {ruler, K, 0, 0}; char num[12], rel[24], tip[2][60], *unit = P.over_home ? "m above home" : "m ASL";
  double v, c = NONE; bool gap = false, loiter = P.type == 1;
  snprintf(num, sizeof num, "%d", P.i + 1);
  if (!P.over_home && number(P.alt, &v)) c = clearance(P.i, v, &gap);
  if (known(c)) snprintf(rel, sizeof rel, "%s%.0f", whole(c) >= 0 ? "+" : "", whole(c)); else snprintf(rel, sizeof rel, "%s", gap ? "?" : "…");
  double nw = pwide(&r, MONOB, 13, num), uw = pwide(&r, SANS, 12, unit), rw = fmax(28, pwide(&r, MONO, 12, rel));
  double w = 13 + nw + 6 + 52 + 6 + 18 + 6 + uw + 6 + rw + 6 + 24 + 6 + 24 + 5, h = P.folded ? 33 : 108;
  Form f = form_on(&WPPOP, w, h + TIP_H, 19, 0);
  u32 back = LIGHT ? 0xffffff : 0x1e1e1e, inkc = LIGHT ? 0x212121 : 0xe0e0e0, soft = LIGHT ? 0x616161 : 0x9e9e9e;
  static const double point[] = {-11.5, -1.5, 11.5, -1.5, 0, TIP_H}, inner[] = {-10, -2.2, 10, -2.2, 0, TIP_H - 1.6};
  shape(&f, w / 2, h, point, 3, edge_(), 1);
  pround(&f.d, .5, .5, w - 1, h - 1, 16, back, 1, edge_(), 1);
  shape(&f, w / 2, h, inner, 3, back, 1);
  double x = 13, mid = 16.5;
  ptext(&f.d, MONOB, 13, x, mid + 4.5, LIGHT ? 0x00897b : 0x26c6a6, LEFT, num); x += nw + 6;
  f.y = mid - 10; form_field(&f, x, 52, F_WP_ALT, NULL, false, P.over_home ? "Altitude, m above home" : "Altitude, m above sea level"); x += 58;
  for (int up = 1; up >= 0; up--) {
    double y = up ? mid - 12.5 : mid + .5; static const double tri[2][6] = {{-3.2, -1.8, 3.2, -1.8, 0, 2.6}, {-3.2, 1.8, 3.2, 1.8, 0, -2.6}};
    round_(&f, x, y, 18, 12, 3, A_WP_STEP, up ? 5 : -5, false, false, up ? "Up 5 m" : "Down 5 m"); shape(&f, x + 9, y + 6, tri[up], 3, inkc, 1);
  }
  x += 24;
  ptext(&f.d, SANS, 12, x, mid + 4.2, soft, LEFT, unit); x += uw + 6;
  ptext(&f.d, MONO, 12, x, mid + 4.2, !known(c) ? soft : c < 0 ? T.bad : c < S.margin ? T.caution : T.ok, LEFT, rel);
  board_zone(&WPPOP, x, mid - 12, rw, 24, A_NONE, 1, "Building clearance: lowest within ±25 m of this waypoint along the route (updates as you type)"); x += rw + 6;
  round_(&f, x, mid - 12, 24, 24, 12, A_WP_FOLD, 0, !P.folded, false, P.folded ? "Settings" : "Settings (click to close)");
  static const double down[] = {-4, -2, 4, -2, 0, 3}; shape(&f, x + 12, mid, down, 3, P.folded ? inkc : 0x0b1f1b, 1); x += 30;
  round_(&f, x, mid - 12, 24, 24, 12, A_WP_DEL, 0, false, false, "Delete this waypoint"); trashcan(&f, x + 12, mid, LIGHT ? 0xc62828 : 0xef9a9a);
  if (P.folded) return;
  prect(&f.d, 5, 35, w - 10, 1, LIGHT ? 0xdddddd : 0x333333, 1);
  double y = 42, m = y + 14; x = 15;
  f.y = m - 10; form_field(&f, x, 42, F_WP_SPEED, "auto", false, "Speed to this waypoint, m/s (INAV: multirotors only). Empty = flight controller default speed"); x += 48;
  ptext(&f.d, SANS, 12, x, m + 4.2, soft, LEFT, "m/s");
  x = w - 5 - (loiter ? 4 + pwide(&f.d, SANS, 12, "s") + 6 + 38 + 6 : 0) - 86;
  f.y = m - 12; f.tall = 24; form_select(&f, x, 86, F_WP_TYPE, false, "Waypoint type"); f.tall = 19; x += 92;
  if (loiter) { f.y = m - 10; form_field(&f, x, 38, F_WP_HOLD, NULL, false, "Loiter time, seconds"); ptext(&f.d, SANS, 12, x + 44, m + 4.2, soft, LEFT, "s"); }
  y = 76; double room = (w - 13 - 5 - 26 * 2 - 44 * 2) / 3; x = 13;
  plutovg_canvas_t *g = f.d.p->g;
  for (int k = 0; k < 4; k++) {        // ‹ add before, add after ›
    bool arrow = k == 0 || k == 3, after = k > 1; int to = P.i + (after ? 1 : -1); bool off = arrow && (to < 0 || to >= count_); double bw = arrow ? 26 : 44, cx = x + bw / 2, cy = y + 13;
    char *t = tip[after];
    if (arrow) snprintf(t, sizeof *tip, off ? after ? "This is the last waypoint" : "This is the first waypoint" : "Go to waypoint %d", to + 1);
    static char add_tip[2][60]; if (!arrow) snprintf(add_tip[after], sizeof *add_tip, "Add a waypoint %s %d", after ? "after" : "before", P.i + 1);
    static char go_tip[2][60]; if (arrow) memcpy(go_tip[after], t, sizeof *go_tip);
    round_(&f, x, y, bw, 26, 13, arrow ? A_WP_GO : A_WP_INS, arrow ? to : after, false, off, arrow ? go_tip[after] : add_tip[after]);
    int s = after ? 1 : -1; ink(g, inkc, off ? .35 : 1);
    if (arrow) { plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_ROUND); line(g, (cx - 1.7 * s) * K, (cy - 3.8) * K, (cx + 2.1 * s) * K, cy * K, 1.6 * K); line(g, (cx + 2.1 * s) * K, cy * K, (cx - 1.7 * s) * K, (cy + 3.8) * K, 1.6 * K); }
    else {
      plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)((cx - 10 * s) * K), (float)(cy * K), (float)(3.2 * K)); plutovg_canvas_fill(g);
      plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_BUTT);
      for (int q = 0; q < 3; q++) { double a = -7 + 4 * q; line(g, (cx + a * s) * K, cy * K, (cx + (a + 2) * s) * K, cy * K, 1.8 * K); }
      line(g, (cx + 7 * s) * K, cy * K, (cx + 13 * s) * K, cy * K, 1.8 * K); line(g, (cx + 10 * s) * K, (cy - 3) * K, (cx + 10 * s) * K, (cy + 3) * K, 1.8 * K);
    }
    x += bw + room;
  }
}
void edit_flush(void) {
  if (!stale || !SCREEN) return;
  stale = false;
  if (!P.on || P.i >= count_) return;
  draw(); if (board_settle(&WPPOP)) draw();
  stale = false;
  thing_new(&WPPOP.t); place_box();
}
