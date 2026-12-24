// What is open and where it comes from: asks uavmap for route checks and lines of sight, works the numbers out on a
// thread of its own, follows what the browser page opened, and keeps the settings. The rules are the page's
// (static/app.js: analyze(), followUavHome(), telShow()).
#include "ui.h"
#ifndef _WIN32
#include <sys/stat.h>
#else
#include <windows.h>
#include <commdlg.h>
#endif
void window_size(void);
void window_full(void);
void window_title(const char *t);
void map_seen(void);

Settings S = {.margin = 10, .home_alt = NONE, .src = SRC_CITY, .alt_mode = "auto", .preset = "AUTO", .los = true, .scope = true, .follow = true, .list_open = true, .card_open = true,
  .auto_next = true, .graph = true, .side = true, .open = 1 | 2 | 4 | 8 | 16, .hud_x = -1, .hud_y = 10, .hud_scale = 1};
Mission *M; Los *L; Work *W;
char BANNER[400]; u32 BANNER_COL = 0x37474f;
int CHOSEN = -1, SELECTED = -1, DOC;
Status ST;
Saved *SAVED, *RECORDS; int SAVEDS, RECORDSS;
int PILL; double PILL_PART, PILL_AT; char PILL_TEXT[160];
char LOS_SAYS[300], NAME[160], ESTIMATE[3][600], CLEAR_SAYS[200], CFG_SAYS[340], SAVED_OPEN[64];
Radio_ TS;
double SEEK = NONE; bool PICKING;

// ---- the numbers, on a thread of their own: always the newest question only
static struct { SDL_mutex *lock; SDL_cond *more; SDL_atomic_t seq; bool wanted; Mission *m; Los *l; Choice c; } job;
static bool old_work(int seq) { return seq != SDL_AtomicGet(&job.seq); }
static int working(void *unused) {
  (void)unused;
  for (;;) {
    SDL_LockMutex(job.lock);
    while (!job.wanted) SDL_CondWait(job.more, job.lock);
    job.wanted = false;
    int seq = SDL_AtomicGet(&job.seq); Mission *m = mission_keep(job.m); Los *l = los_keep(job.l); Choice c = job.c;
    SDL_UnlockMutex(job.lock);
    Work *w = m ? work_do(seq, m, l, &c, old_work) : NULL;
    mission_drop(m); los_drop(l);
    if (w) tell(EV_JOB, 0, w);
  }
  return 0;
}
static Mission *next_m; static Los *next_l;   // what the numbers are asked for: shown when they are there
static bool same_file, fit_it; static int checked_rev;    // edit_rev() of the mission that next_m is a check of
static void work(void) {
  SDL_LockMutex(job.lock);
  mission_drop(job.m); los_drop(job.l);
  job.m = mission_keep(next_m); job.l = los_keep(next_l);
  job.c = (Choice){.margin = S.margin, .home_alt = S.home_alt, .radio = S.radio, .src = S.src};
  snprintf(job.c.alt_mode, sizeof job.c.alt_mode, "%s", S.alt_mode);
  SDL_AtomicAdd(&job.seq, 1); job.wanted = next_m != NULL;
  SDL_CondSignal(job.more);
  SDL_UnlockMutex(job.lock);
}
static void banner(void); static char say_[400]; static u32 say_col;
static void work_here(Work *w) {
  if (old_work(w->seq)) { work_drop(w); return; }
  bool other = w->M != M, count = M && M->wps == w->M->wps;
  Work *was = W;
  W = w; M = w->M; L = w->L;
  if (other) { SELECTED = -1; CHOSEN = -1; }
  if (CHOSEN >= w->peaks) CHOSEN = -1;
  if (SELECTED >= M->n) SELECTED = -1;
  if (other && fit_it) { fit_it = false; act(A_FIT, 0); }
  if (M == next_m && checked_rev == edit_rev()) edit_checked();
  *say_ = 0; banner(); map_stale(); map_seen(); graph_stale(); ui_list();
  if (other) live_mission(same_file && was, count); else live_all();
  if (other) name_seen();
  side_again(); ui_notes(); edit_refresh();
  work_drop(was);
}

// ---- a route check and its line of sight (two questions at the same time)
static struct { char *text; bool home, mine, draft; double lat, lon; char src[40]; int no; } R = {.no = 1};
static int ticket; static bool busy, los_busy; static char error_[400]; static double last_lat = NONE, last_lon; static bool pending;    // where the UAV armed last
typedef struct { int kind, ticket; char *path, *body; Mission *m; Los *l; J *old; char *old_text; char why[400]; bool stopped; } Job;
enum { J_WORK, J_CHECK, J_LOS, J_SAVED, J_SAVED_LOS };
static void why_of(Job *q, Reply r) {
  snprintf(q->why, sizeof q->why, "%s", r.status ? "it could not be read" : "uavmap does not answer");
  if (r.n && r.body[0] == '{') { J *j = json_read(r.body, r.n); if (j) { const char *e = jstr(j, "error", NULL); if (e) snprintf(q->why, sizeof q->why, "%s", e); q->stopped = jbool(j, "stopped", false); json_free(j); } }
}
static int asking(void *data) {
  Job *q = data;
  Reply r = q->body ? http_post(q->path, q->body) : http_get(q->path);
  if (r.status != 200) { why_of(q, r); free(r.body); }
  else if (q->kind == J_LOS || q->kind == J_SAVED_LOS) q->l = los_read((u8 *)r.body, r.n, q->why, sizeof q->why);
  else if (q->kind == J_SAVED && r.n && r.body[0] == '{') { q->old_text = r.body; q->old = json_read(r.body, r.n); snprintf(q->why, sizeof q->why, "it could not be read"); }
  else q->m = mission_read((u8 *)r.body, r.n, q->why, sizeof q->why);
  tell(EV_JOB, q->kind, q);
  return 0;
}
static void start(int kind, const char *path, const char *body) {
  Job *q = need(sizeof *q);
  q->kind = kind; q->ticket = ticket; q->path = copy_text(path); q->body = body ? copy_text(body) : NULL;
  SDL_DetachThread(SDL_CreateThread(asking, "check", q));
}
static void add_number(Str *s, const char *key, double v, const char *format) { add(s, ",\"%s\":", key); if (known(v)) add(s, format, v); else add(s, "null"); }
static bool wp1_moved(void) {         // home is WP1, and an edit moved it: neither the ground nor the height typed for the old place count
  int n; const Wp *w = edit_list(&n);
  return M && !R.home && !strcmp(M->home_src, "WP1") && edit_on() && n && (fabs(w->lat - M->home_lat) > 1e-9 || fabs(w->lon - M->home_lon) > 1e-9);
}
static bool at_same_home(void) { return M && (R.home ? fabs(R.lat - M->home_lat) < 1e-9 && fabs(R.lon - M->home_lon) < 1e-9 : (!strcmp(M->home_src, "WP1") && !wp1_moved()) || !strcmp(M->home_src, "mission file")); }
static char *request(void) {   // what /api/analyze and /api/los get, and what is kept in view.json
  Str s = {0};
  add(&s, "{\"mission\":"); add_json(&s, R.text); add(&s, ",\"name\":"); add_json(&s, NAME); add(&s, ",\"preset\":\"%s\",\"home\":", S.preset);
  if (R.home) { add(&s, "{\"lat\":%.10f,\"lon\":%.10f,\"src\":", R.lat, R.lon); add_json(&s, R.src); add(&s, "}"); } else add(&s, "null");
  add(&s, ",\"mission_no\":%d,\"alt_mode\":\"%s\",\"mine\":%s,\"draft\":%s,\"page\":\"window\"", R.no, S.alt_mode, R.mine ? "true" : "false", R.draft ? "true" : "false");
  add_number(&s, "home_alt", wp1_moved() ? NONE : S.home_alt, "%.6g"); add_number(&s, "home_ground", at_same_home() && M->text && (edit_on() || !strcmp(M->text, R.text)) ? M->home : NONE, "%.10g");
  add(&s, "}");
  return s.s;
}
static void pill(int state, const char *t) {
  PILL = state; snprintf(PILL_TEXT, sizeof PILL_TEXT, "%s", t ? t : "");
  if (state == PILL_WAIT) { PILL_AT = now_s(); PILL_PART = -1; }
  ui_pill();
}
static void ask_los(void) {
  los_drop(next_l); next_l = NULL;
  los_busy = true; snprintf(LOS_SAYS, sizeof LOS_SAYS, "Calculating line of sight…");
  char *b = request(); start(J_LOS, "/api/los", b); free(b);
  pill(PILL_WAIT, NULL);
}
static void clear_view(void) {          // the old mission goes first, so it is never mistaken for the new one
  Work *was = W;
  SDL_AtomicAdd(&job.seq, 1);
  mission_drop(next_m); los_drop(next_l); next_m = NULL; next_l = NULL;
  M = NULL; L = NULL; W = NULL; SELECTED = CHOSEN = -1;
  if (SCREEN) { graph_leave(); map_stale(); map_seen(); graph_stale(); ui_list(); ui_notes(); live_mission(false, false); }
  work_drop(was); side_again();
}
static void check(bool keep) {   // keep: the same mission again (a new home): what is shown stays until it is in
  if (!R.text) return;
  if (U.any && U.connected && S.follow && !R.mine && known(U.home_lat)) { R.home = true; R.lat = U.home_lat; R.lon = U.home_lon; snprintf(R.src, sizeof R.src, "UAV arm point"); }   // first of all: no second run
  if (!keep) clear_view();
  *say_ = 0;
  ticket++; busy = true; *error_ = 0; same_file = keep; fit_it = !keep; estimate_ask();
  char *b = request(); start(J_CHECK, "/api/analyze", b); free(b);
  if (S.los) ask_los(); else { los_drop(next_l); next_l = NULL; los_busy = false; snprintf(LOS_SAYS, sizeof LOS_SAYS, "Line of sight: off (route check only)"); }
  banner();
}
static void new_text(char *text, int no) {   // takes it
  DOC++;
  free(R.text); R.text = text; R.no = no; R.draft = false; *SAVED_OPEN = 0;
  if (!R.mine) R.home = false;
  if (!R.mine) S.home_alt = NONE;
  snprintf(S.alt_mode, sizeof S.alt_mode, "auto");
  edit_opened();
}
static bool los_fits(const Los *l, const Mission *m) { return fabs(l->home_lat - m->home_lat) < 1e-7 && fabs(l->home_lon - m->home_lon) < 1e-7; }
static void share(void); static void lists_ask(void); static void home_changed(void); static char path_[2048];     // the file it came from or was saved to
static void job_here(Job *q) {
  bool mine = q->ticket == ticket;
  if (mine && q->kind == J_CHECK) {
    busy = false;
    if (q->m) { mission_drop(next_m); next_m = q->m; q->m = NULL; checked_rev = edit_rev(); if (next_l && !los_fits(next_l, next_m)) { los_drop(next_l); next_l = NULL; } work(); share(); lists_ask(); }
    else snprintf(error_, sizeof error_, "%s: %s", M && edit_on() ? "Edited, but the route could not be checked" : "The route could not be checked", q->why);
    banner();
  }
  if (mine && q->kind == J_LOS && !q->stopped) {
    los_busy = false;
    if (q->l && next_m && !busy && !los_fits(q->l, next_m)) snprintf(LOS_SAYS, sizeof LOS_SAYS, "The radio profile belongs to a different home. Calculate again.");
    else if (q->l) { los_drop(next_l); next_l = q->l; q->l = NULL; *LOS_SAYS = 0; if (!busy && next_m) work(); }
    else snprintf(LOS_SAYS, sizeof LOS_SAYS, "Line of sight failed: %s", q->why);
    char t[40]; pill(next_l ? PILL_DONE : PILL_FAIL, next_l ? say_to(t, sizeof t, "✓ %.0f s", now_s() - PILL_AT) : NULL);
    PILL_AT = now_s();
    ui_list(); ui_notes();
  }
  if (mine && q->kind == J_SAVED) {
    busy = false;
    if (q->m) {
      Mission *m = q->m; q->m = NULL;
      free(R.text); R.text = copy_text(m->text); R.no = m->mission; R.draft = false; DOC++; *path_ = 0;
      R.home = strcmp(m->home_src, "WP1") && strcmp(m->home_src, "mission file"); R.lat = m->home_lat; R.lon = m->home_lon; snprintf(R.src, sizeof R.src, "%s", m->home_src); R.mine = false;
      S.home_alt = m->home_alt; snprintf(S.alt_mode, sizeof S.alt_mode, "%s", m->alt_mode); snprintf(S.preset, sizeof S.preset, "%s", !strcmp(m->preset, "CUSTOM") ? "CUSTOM" : "AUTO");
      same_file = false; fit_it = true;
      mission_drop(next_m); next_m = m; los_drop(next_l); next_l = NULL;
      edit_opened(); checked_rev = edit_rev();
      bool wrong = false;              // 0.578 took a waypoint's altitude for the home height: too good a radio result
      for (int i = 0; i < m->wps; i++) wrong = wrong || (m->version == 6 && !strcmp(m->home_src, "WP1") && m->wp[i].alt == m->home_alt);
      if (wrong) { S.home_alt = NONE; snprintf(LOS_SAYS, sizeof LOS_SAYS, "Saved by 0.578 with a waypoint altitude as the home height. Calculate now works the line of sight out again."); }
      else if (jbool(m->j, "has_los", false)) { char p[120]; los_busy = true; start(J_SAVED_LOS, say_to(p, sizeof p, "/api/mission_los/%s", strrchr(q->path, '/') + 1), NULL); snprintf(LOS_SAYS, sizeof LOS_SAYS, "Opening the saved line of sight…"); }
      else snprintf(LOS_SAYS, sizeof LOS_SAYS, "No saved line of sight. Calculate now works it out.");
      work(); share(); estimate_ask();
    } else if (*jstr(q->old, "text", "")) {   // a check of before 0.587: its mission and home, checked again
      const J *h = jget(q->old, "home_pt"); const char *src = jstr(h, "src", "WP1");
      new_text(copy_text(jstr(q->old, "text", "")), (int)jnum(q->old, "mission", 1)); *path_ = 0;
      R.mine = false; R.home = h && strcmp(src, "WP1") && strcmp(src, "mission file"); R.lat = jnum(h, "lat", 0); R.lon = jnum(h, "lon", 0); snprintf(R.src, sizeof R.src, "%s", src);
      S.home_alt = jnum(q->old, "home_alt", NONE); snprintf(S.alt_mode, sizeof S.alt_mode, "%s", jstr(q->old, "alt_mode", "auto"));
      check(false); share();
    }
    else snprintf(error_, sizeof error_, "Cannot open the saved mission: %s", q->why);
    banner();
  }
  if (mine && q->kind == J_SAVED_LOS) {
    los_busy = false;
    if (q->l && next_m && los_fits(q->l, next_m)) {
      los_drop(next_l); next_l = q->l; q->l = NULL; *LOS_SAYS = 0;
      J *a = jget(jget(next_l->j, "info"), "alt");   // the heights it was worked out for
      if (a) { S.home_alt = jnum(a, "home_alt", NONE); snprintf(S.alt_mode, sizeof S.alt_mode, "%s", jstr(a, "alt_mode", "auto")); }
      work(); share();
    } else snprintf(LOS_SAYS, sizeof LOS_SAYS, "No saved line of sight. Calculate now works it out.");
    ui_list(); ui_notes(); side_again();
  }
  mission_drop(q->m); los_drop(q->l); json_free(q->old); free(q->old_text); free(q->path); free(q->body); free(q);
}
static void chosen(char *file);
void app_job(int code, void *data) { if (code == 50) { edit_save_to(data); free(data); } else if (code == 100) chosen(data); else if (code > 100) data_job(code, data); else if (code == J_WORK) work_here(data); else job_here(data); }

static void banner(void) {
  char was[400]; memcpy(was, BANNER, sizeof was); u32 col = BANNER_COL;
  #define SAY(c, ...) do { snprintf(BANNER, sizeof BANNER, __VA_ARGS__); BANNER_COL = c; } while (0)
  if (!ST.answered && !M) SAY(0x37474f, "Waiting for uavmap…");
  else if (*error_) SAY(0xb71c1c, "%s", error_);
  else if (*say_) SAY(say_col, "%s", say_);
  else if (M && edit_on()) SAY(0x37474f, "EDITED: checking the route…");
  else if (busy) SAY(0x37474f, same_file && M ? "Checking the route again…" : "Checking the route…");
  else if (!M || !W) *BANNER = 0;
  else if (!W->plan) SAY(0xb71c1c, "No home altitude: set Home m ASL");
  else if (W->unsafe_legs) SAY(0xb71c1c, "UNSAFE: below obstacles on %d leg(s)", W->unsafe_legs);
  else if (!M->version && !M->fake) SAY(0xe65100, "OLDER CHECK · Recheck this mission with the current version before relying on it.");
  else if (W->missing) SAY(0xe65100, "INCOMPLETE: no data at %d point(s)", W->missing);
  else if (W->worst_legs) SAY(0xe65100, "CAUTION: under %g m on %d leg(s)", W->c.margin, W->worst_legs);
  else SAY(0x1b5e20, "CLEAR: minimum %.0f m", floor(W->min + .5));
  if (M && M->fake && !ST.fake && *BANNER && strlen(BANNER) < 300) { char t[400]; memcpy(t, BANNER, sizeof t); snprintf(BANNER, sizeof BANNER, "%.300s · FAKE HEIGHTS: testing only", t); }
  if (strcmp(was, BANNER) || col != BANNER_COL) side_again();
}
bool calc_offered(void) {   // Calculate now: line of sight missing, or worked out for other heights
  if (!M || !R.text || los_busy || busy || edit_on()) return false;
  J *i = L ? jget(L->j, "info") : NULL, *a = i ? jget(i, "alt") : NULL;
  if (!i || !jget(i, "terrain_coverage")) return true;
  if (!jget(i, "alt_margin") || !a) return false;
  double h = jnum(a, "home_alt", NONE);
  return strcmp(jstr(a, "alt_mode", "auto"), S.alt_mode) || known(h) != known(S.home_alt) || (known(h) && fabs(h - S.home_alt) > 1e-6);
}
const char *home_says(char *b, size_t n) {
  if (!M && edit_new()) return say_to(b, n, "Home: %s", R.home ? R.src : "WP1");
  if (!M) return R.home ? say_to(b, n, "Home: %s (used when a mission is checked)", R.src) : "Home: from the mission file, else WP1";
  double d = metres_between(M->home_lat, M->home_lon, M->wp[0].lat, M->wp[0].lon);
  return !strcmp(M->home_src, "WP1") ? "Home: WP1" : say_to(b, n, "Home: %s, %.0f m from WP1", M->home_src, d);
}

// ---- the open mission's text, for edit.c
const char *doc_text(void) { return R.text; }
int doc_no(void) { return R.no; }
void doc_edited(const char *text) { free(R.text); R.text = copy_text(text); R.draft = true; }
bool doc_stop(void) { bool ran = busy || los_busy; ticket++; busy = los_busy = false; if (*error_) { *error_ = 0; banner(); } return ran; }
void doc_begin(void) {
  DOC++; doc_stop(); free(R.text); R.text = NULL; R.no = 1; R.draft = false; *NAME = *SAVED_OPEN = *path_ = *say_ = *LOS_SAYS = 0;
  if (!R.mine) { R.home = false; S.home_alt = NONE; }
  last_lat = NONE; pending = false;
  if (!R.home && S.follow && U.any && U.connected && known(U.home_lat)) { R.home = true; R.lat = U.home_lat; R.lon = U.home_lon; snprintf(R.src, sizeof R.src, "UAV arm point"); }
  pill(PILL_IDLE, NULL); edit_opened(); clear_view(); name_seen(); banner(); estimate_ask();
}
void doc_unroute(void) { doc_stop(); pill(PILL_IDLE, NULL); clear_view(); }
void doc_check(void) { R.draft = true; check(true); }
bool doc_home(double *lat, double *lon) { if (R.home) { *lat = R.lat; *lon = R.lon; } return R.home; }
void doc_saved(const char *path, bool all) {
  if (all) R.draft = false;
  snprintf(path_, sizeof path_, "%s", path);
  const char *n = path; for (const char *c = path; *c; c++) if (*c == '/' || *c == '\\') n = c + 1;
  snprintf(NAME, sizeof NAME, "%s", n); name_seen(); share();
}
void say_now(u32 col, const char *format, ...) { va_list a; va_start(a, format); vsnprintf(say_, sizeof say_, format, a); va_end(a); say_col = col; *error_ = 0; banner(); }

// ---- home
static void home_changed(void) {       // the results from the new one; a mission started on the map may have none yet
  if (M && edit_on()) return;          // the check of the edit takes it along
  if (edit_new() && !M) { if (!edit_too_short()) doc_check(); map_stale(); side_again(); return; }
  check(M != NULL);
}
static void follow_home(void) {   // INAV sets home where the UAV arms
  if (S.follow && U.any && U.connected && known(U.home_lat) && known(U.home_lon) && !(known(last_lat) && metres_between(last_lat, last_lon, U.home_lat, U.home_lon) <= 1)) { last_lat = U.home_lat; last_lon = U.home_lon; pending = true; }
  if (!pending || !M || busy || !R.text) return;
  pending = false;
  if (R.mine || !S.follow) return;   // your choice wins
  if (metres_between(last_lat, last_lon, M->home_lat, M->home_lon) <= 15) return;   // the same place: the results still hold
  R.home = true; R.lat = last_lat; R.lon = last_lon; snprintf(R.src, sizeof R.src, "UAV arm point");
  check(true);
}
static void home_height(Reply r, J *j, void *with) {   // the ground station on that spot: the roof's height if it is a building
  (void)r;
  if ((intptr_t)with != ticket) return;
  double v = jnum(j, "asl", jnum(j, "ground", NONE));
  if (known(v)) S.home_alt = floor(v * 10 + .5) / 10;
  home_changed(); settings_changed(false); side_again();
}
void app_new_home(double lat, double lon) {
  char p[200];
  R.home = R.mine = true; R.lat = lat; R.lon = lon; snprintf(R.src, sizeof R.src, "set on map"); S.home_alt = NONE; map_stale();
  ask("GET", say_to(p, sizeof p, "/api/city_at?lat=%.7f&lon=%.7f&near=%.3f", lat, lon, map_pixel_m(lat)), NULL, home_height, (void *)(intptr_t)ticket);
}

// ---- kept and shared: view.json (lib/window_app.py). The page writes it too: what it opens is opened here
static double poll_at;
static int rev = -1; static bool taken, share_due; static double share_at; static bool sharing; static int shares, shares_then;   // how many were sent: now, and when uavmap was last asked (-1: one was on its way)
static void shared(Reply r, J *j, void *with) { (void)r; (void)with; sharing = false; int v = (int)jnum(j, "rev", rev); if (v == rev + 1) rev = v; }   // (more than one on: the page wrote too)
static char *view(void) {
  static const char *src[] = {"city", "ob", "max"};
  Str s = {0};
  add(&s, "{\"margin\":%g,\"radio\":%d,\"source\":\"%s\",\"alt_mode\":\"%s\"", S.margin, S.radio, src[S.src], S.alt_mode);
  add_number(&s, "home_alt", S.home_alt, "%.6g");
  if (S.have_target) add(&s, ",\"target\":{\"lat\":%.7f,\"lon\":%.7f}", S.target_lat, S.target_lon); else add(&s, ",\"target\":null");
  if (R.text && !edit_too_short()) { char *b = request(); add(&s, ",\"mission\":%s", b); free(b); }
  add(&s, ",\"window\":{\"light\":%d,\"streets\":%d,\"compare\":%d,\"coords\":%d,\"scope\":%d,\"follow\":%d,\"list\":%d,\"card\":%d,\"auto\":%d,\"graph\":%d,\"full\":%d,\"side\":%d,\"open\":%d,\"size\":%g,\"hud_x\":%.1f,\"hud_in\":%.1f,\"hud_y\":%.1f,\"hud_scale\":%.4f,\"hud_folded\":%d,\"lat\":%.6f,\"lon\":%.6f,\"zoom\":%.1f,\"vx\":%d,\"vy\":%d,\"vw\":%d,\"vh\":%d,\"px\":%d,\"py\":%d,\"pw\":%d,\"ph\":%d}}",
    S.light, S.streets, S.compare, S.coords, S.scope, S.follow, S.list_open, S.card_open, S.auto_next, S.graph, S.full, S.side, S.open, S.size, S.hud_x, S.hud_in, S.hud_y, S.hud_scale, S.hud_folded, V.lat, V.lon, V.zoom, S.video.x, S.video.y, S.video.w, S.video.h, S.panel.x, S.panel.y, S.panel.w, S.panel.h);
  return s.s;
}
static void share(void) { share_due = true; share_at = now_s() + .5; }
void settings_changed(bool numbers) { if (numbers && next_m) work(); if (numbers) edit_refresh(); share(); }
static bool own_stays;                 // the browser's mission was refused: what was changed here stays, until it is saved
static void take_page(int unused) { (void)unused; UNSAVED = own_stays = false; rev = -1; poll_at = 0; }
static void take_view(J *v) {
  J *w = jget(v, "window"), *m = jget(v, "mission"), *t = jget(v, "target");
  const char *page = m ? jstr(m, "mission", NULL) : NULL;
  if (!UNSAVED) own_stays = false;
  else if (taken && page && R.text && strcmp(page, R.text)) {
    if (!own_stays) { own_stays = true; dialog("The page in the browser shows another mission. Show that one here too? The changes made here are not saved.", "Show it", take_page, 0); }
    return;
  }
  bool numbers = false;
  if (!taken) {   // the first time: also its own things
    #define FLAG(f, k) S.f = jnum(w, k, S.f) != 0
    if (w) {
      FLAG(light, "light"); FLAG(streets, "streets"); FLAG(compare, "compare"); FLAG(coords, "coords"); FLAG(scope, "scope"); FLAG(follow, "follow"); FLAG(list_open, "list"); FLAG(card_open, "card");
      FLAG(auto_next, "auto"); FLAG(graph, "graph"); FLAG(full, "full"); FLAG(side, "side"); S.open = (int)jnum(w, "open", S.open); FLAG(hud_folded, "hud_folded");
      S.video = (Place){(int)jnum(w, "vx", 0), (int)jnum(w, "vy", 0), (int)jnum(w, "vw", 0), (int)jnum(w, "vh", 0)};
      S.panel = (Place){(int)jnum(w, "px", 0), (int)jnum(w, "py", 0), (int)jnum(w, "pw", 0), (int)jnum(w, "ph", 0)};
      S.size = clampd(jnum(w, "size", 0), 0, 4); S.hud_x = jnum(w, "hud_x", -1); S.hud_in = jnum(w, "hud_in", 0); S.hud_y = jnum(w, "hud_y", 10); S.hud_scale = clampd(jnum(w, "hud_scale", 1), .6, 3);
      map_look(jnum(w, "lat", V.lat), jnum(w, "lon", V.lon), jnum(w, "zoom", V.zoom));
    }
    theme_set(S.light); STREETS = S.streets;
    if (SCREEN) window_size();
  }
  double margin = clampd(jnum(v, "margin", S.margin), 0, 500), home_alt = jget(v, "home_alt") ? jnum(v, "home_alt", NONE) : S.home_alt;
  int radio = (int)clampd(jnum(v, "radio", S.radio), 0, countof(RADIOS) - 1); const char *mode = jstr(v, "alt_mode", S.alt_mode); Source src = jget(v, "source") ? source_of(jstr(v, "source", "city")) : S.src;
  if (margin != S.margin || radio != S.radio || src != S.src || strcmp(mode, S.alt_mode) || known(home_alt) != known(S.home_alt) || (known(home_alt) && home_alt != S.home_alt)) numbers = true;
  S.margin = margin; S.radio = radio; S.src = src; S.home_alt = home_alt; if (mode != S.alt_mode) snprintf(S.alt_mode, sizeof S.alt_mode, "%s", mode);
  if (jget(v, "target")) { bool on = t && t->type == '{'; if (on != S.have_target || (on && (jnum(t, "lat", 0) != S.target_lat || jnum(t, "lon", 0) != S.target_lon))) { if (SCREEN) set_target(on, jnum(t, "lat", 0), jnum(t, "lon", 0)); else { S.have_target = on; S.target_lat = jnum(t, "lat", 0); S.target_lon = jnum(t, "lon", 0); } } }
  bool again = taken; taken = true;
  const char *text = !again && edit_open() ? NULL : m ? jstr(m, "mission", NULL) : NULL;
  if (text) {
    J *h = jget(m, "home"); bool home = h && h->type == '{'; double lat = jnum(h, "lat", 0), lon = jnum(h, "lon", 0); int no = (int)jnum(m, "mission_no", 1);
    const char *preset = !strcmp(jstr(m, "preset", "AUTO"), "CUSTOM") ? "CUSTOM" : "AUTO";
    bool same = R.text && !strcmp(R.text, text) && R.no == no, all = same && R.home == home && (!home || (fabs(lat - R.lat) < 1e-9 && fabs(lon - R.lon) < 1e-9)) && !strcmp(preset, S.preset);
    if (!all) {
      bool draft = jbool(m, "draft", false), keep = M && (same || draft);
      if (!same) { DOC++; *path_ = 0; }
      free(R.text); R.text = copy_text(text); R.no = no; R.home = home; R.lat = lat; R.lon = lon; R.mine = jbool(m, "mine", false); R.draft = draft;
      snprintf(R.src, sizeof R.src, "%s", jstr(h, "src", "?")); snprintf(NAME, sizeof NAME, "%s", jstr(m, "name", "")); snprintf(S.preset, sizeof S.preset, "%s", preset);
      if (!same) { edit_opened(); UNSAVED = draft && !again; }     // (from the last time: it was not saved then)
      check(keep); numbers = false;
    }
  }
  if (numbers) settings_changed(true);
  side_again();
}

// ---- what uavmap says every second (every half second while a recording plays)
static char preset_says[2][120];
static bool polling; static char city_key[200] = "?", replay_file[120]; static bool first = true;
static char replay_opened[120];   // the recording whose mission was opened last: not again (over changes) when the source comes back to it
static void cover_here(Reply r, J *j, void *with) { (void)with; if (r.status == 200) map_cover(j); }
static void flown_here(Reply r, J *j, void *with) {   // the mission flown in a recording
  (void)r;
  char *file = with;
  const char *t = jstr(j, "mission", NULL); int no = (int)jnum(j, "mission_no", 1);
  if (t && !strcmp(file, replay_file)) snprintf(replay_opened, sizeof replay_opened, "%s", file);
  if (t && !strcmp(file, replay_file) && !(R.text && !strcmp(R.text, t) && R.no == no)) { new_text(copy_text(t), no); snprintf(NAME, sizeof NAME, "%s", file); check(false); }
  free(file);
}
static void send_source(const char *source, const char *file, Then then) {
  Str s = {0};
  add(&s, "{\"source\":\"%s\",\"usb_dev\":", source); add_json(&s, TS.dev); add(&s, ",\"udp_port\":%d,\"to_mwp\":%s,\"mwp_port\":%d,\"home_rule\":\"%s\",\"replay_file\":", TS.port, TS.mwp ? "true" : "false", TS.mwp_port, TS.rule);
  add_json(&s, file ? file : TS.file); add(&s, "}");
  ask("POST", "/api/telemetry", s.s, then, NULL); free(s.s);
}
static void answered_telemetry(Reply r, J *j, void *with);
void source_send(void) { if (*TS.rule) send_source(ST.source, NULL, answered_telemetry); }
static double config(const J *c, const char *k, double other) { J *v = jget(c, k); return !v ? other : v->type == 't' ? 1 : v->type == 'f' ? 0 : v->type == 'n' ? v->num : other; }
static void telemetry(J *t) {
  J *s = jget(t, "settings"), *st = jget(t, "status"), *c = jget(t, "config"), *r = jget(t, "replay");
  Config was = C;
  C.invert_pitch = config(c, "invert_pitch", 1) != 0; C.invert_roll = config(c, "invert_roll", 0) != 0; C.classic = !strcmp(jstr(c, "panel_style", "pfd"), "classic");
  C.marker = config(c, "altitude_marker", 1) != 0; C.marker_early = config(c, "marker_switch_early", 1) != 0; snprintf(C.marker_mode, sizeof C.marker_mode, "%s", jstr(c, "marker_mode", "normal"));
  C.marker_away = config(c, "marker_switch_after_m", 150); C.marker_jitter = config(c, "marker_gps_jitter_m", 5); C.series = (int)config(c, "cells_series", 0); C.parallel = (int)config(c, "cells_parallel", 1); C.mohm = config(c, "cell_mohm", 0);
  C.map_rate = clampd(config(c, "map_max_rate", 10), 1, 60); C.uav_rate = clampd(config(c, "uav_icon_rate", 30), 1, 60); C.next_rate = clampd(config(c, "waypoint_max_rate", 30), 1, 60);
  if (memcmp(&was, &C, sizeof C)) { hud_again(); if (SCREEN) { ui_hud_place(false); live_all(); } }
  snprintf(ST.source, sizeof ST.source, "%s", jstr(s, "source", "usb")); snprintf(ST.recording, sizeof ST.recording, "%s", jstr(s, "replay_file", ""));
  snprintf(TS.dev, sizeof TS.dev, "%s", jstr(s, "usb_dev", "")); snprintf(TS.file, sizeof TS.file, "%s", jstr(s, "replay_file", "")); snprintf(TS.rule, sizeof TS.rule, "%s", jstr(s, "home_rule", "FIRST_ARM"));
  TS.port = (int)jnum(s, "udp_port", 14550); TS.mwp_port = (int)jnum(s, "mwp_port", 3000); TS.mwp = jbool(s, "to_mwp", false);
  ST.recheck = config(c, "recheck_delay_s", 3); ST.show_areas = config(c, "show_areas", 0) != 0;
  J *l = jget(c, "building_layers"); *ST.layers = 0;
  for (J *k = l ? l->kids : NULL; k; k = k->next) { size_t n = strlen(ST.layers); snprintf(ST.layers + n, sizeof ST.layers - n, "%s%s", n ? ", " : "", jstr(k, NULL, "")); }
  bool on = !strcmp(ST.source, "replay"); const char *err = jstr(st, "error", NULL), *from = jstr(st, "from", "");
  Str x = {0};
  if (!strcmp(U.source, "demo")) add(&x, "Simulated UAV (--demo)");
  else {
    if (err) add(&x, "Problem: %s", err); else if (on) add(&x, "Replaying %s", from); else if (!jbool(st, "open", false)) add(&x, "Opening…");
    else if (jnum(st, "frames", 0) > 0) add(&x, "Receiving: %.0f frames", jnum(st, "frames", 0)); else add(&x, "Open, waiting for data…");
    if (*from && !on) add(&x, "\nfrom %s", from);
    J *rec = jget(t, "recording"); if (rec && rec->type != '0' && rec->type != 'f') add(&x, "\n● recording this flight");
    if (TS.mwp) add(&x, "\ncopied to mwp: %.0f", jnum(st, "forwarded", 0));
    if (U.any && *U.mode) add(&x, "\nFlight mode %s (%s)", U.mode, U.armed ? "ARMED" : "disarmed");
    if (U.any && *U.note) add(&x, "\nHome: %s", U.note);
  }
  snprintf(ST.state, sizeof ST.state, "%s", x.s ? x.s : ""); free(x.s);
  const char *file = jstr(r, "file", "");
  ST.rec.on = on && *file; ST.rec.playing = jbool(r, "playing", false); ST.rec.pos = jnum(r, "pos", 0); ST.rec.dur = jnum(r, "dur", 0); ST.rec.speed = jnum(r, "speed", 1); ST.rec.skipped = (int)jnum(r, "skipped", 0);
  snprintf(ST.rec.file, sizeof ST.rec.file, "%s", file);
  ST.rec.marks = 0;
  for (J *m = jget(r, "marks") ? jget(r, "marks")->kids : NULL; m && ST.rec.marks < countof(ST.rec.mark); m = m->next) if (m->kids && m->kids->next) { ST.rec.mark[ST.rec.marks].at = m->kids->num; ST.rec.mark[ST.rec.marks++].arm = !strcmp(jstr(m->kids->next, NULL, ""), "arm"); }
  if (!on) *replay_file = 0;
  else if (ST.rec.on && ST.rec.dur > 0 && strcmp(file, replay_file)) {   // a new recording: the mission flown with it
    snprintf(replay_file, sizeof replay_file, "%s", file);
    if (first) snprintf(replay_opened, sizeof replay_opened, "%s", file);   // what the window opens with stays
    else if (jbool(r, "mission", false) && strcmp(file, replay_opened)) {
      Str p = {0}; add(&p, "/api/recording_mission?name=");
      for (const char *q = file; *q; q++) if (SDL_isalnum((unsigned char)*q) || strchr("-_.", *q)) add(&p, "%c", *q); else add(&p, "%%%02X", (unsigned char)*q);
      ask("GET", p.s, NULL, flown_here, copy_text(file)); free(p.s);
    }
  }
  if (SCREEN) ui_replay();
}
static double areas[64][4]; static int areas_n;     // the downloaded areas
bool area_here(double lat, double lon) {
  for (int i = 0; i < areas_n; i++) if (lon >= areas[i][0] && lat >= areas[i][1] && lon <= areas[i][2] && lat <= areas[i][3]) return true;
  return false;
}
static void info_here(Reply r, J *j, void *with) {   // for the line under the estimate
  (void)with;
  if (r.status != 200 || !j) return;
  ST.has_city = jstr(j, "city", NULL) != NULL;
  snprintf(ST.ground_says, sizeof ST.ground_says, "Ground %s · %s", jstr(j, "ground", "?"), ST.has_city ? "city data installed" : "no city data");
  for (int i = 0; i < 2; i++) snprintf(preset_says[i], sizeof preset_says[i], "%s", jstr(jget(jget(j, "preset_info"), i ? "CUSTOM" : "AUTO"), "label", ""));
  estimate_ask(); side_again();
}
static void polled(Reply r, J *j, void *with) {
  static char key_was[3000]; char now_[3000];
  (void)with;
  polling = false;
  bool was = ST.answered;
  if (r.status != 200 || !j) { ST.answered = false; if (was) { banner(); side_again(); } return; }
  ST.answered = true; ST.fake = jbool(j, "fake", false); S.los = ST.los_on = jbool(j, "los_on", true); ST.adsb = jbool(j, "adsb", false);
  snprintf(ST.version, sizeof ST.version, "%s", jstr(j, "version", "")); snprintf(ST.ee, sizeof ST.ee, "%s", jstr(j, "ee_problem", ""));
  char city[300], p[300];
  snprintf(city, sizeof city, "%s", jstr(j, "city_name", ""));
  if (strcmp(city, ST.city)) { snprintf(ST.city, sizeof ST.city, "%s", city); if (SCREEN) ui_notes(); }
  telemetry(jget(j, "telemetry"));
  J *v = jget(j, "video"); if (v) { video_status(v); vid_state(v); }
  map_order(jget(j, "order"));
  const char *key = jstr(j, "city", ""), *o = jstr(j, "outlines", NULL);
  if (strcmp(key, city_key)) { snprintf(city_key, sizeof city_key, "%s", key); map_layer(L_CITY, *key ? say_to(p, sizeof p, "/city/%%d/%%d/%%d.png?v=%s", key) : NULL); ask("GET", "/api/city_cover", NULL, cover_here, NULL); ask("GET", "/api/info", NULL, info_here, NULL); data_ask(); }
  map_layer(L_OUTLINES, o ? say_to(p, sizeof p, "/outlines/%%d/%%d/%%d.png?v=%s", o) : NULL);
  static int areas_were; areas_n = 0;
  for (const J *a = jget(j, "areas") ? jget(j, "areas")->kids : NULL; a && areas_n < countof(areas); a = a->next) {   // west, south, east, north
    int i = 0;
    for (const J *v = a->kids; v && i < 4; v = v->next) areas[areas_n][i++] = v->num;
    areas_n += i == 4;
  }
  if (areas_n != areas_were) { areas_were = areas_n; data_ask(); }
  map_layer(L_ROOFS, jbool(j, "roofs", false) ? "/roofs/%d/%d/%d.png" : NULL); map_layer(L_STREETS, "/basemap/%d/%d/%d.png");
  J *view_ = jget(j, "view");
  int now = (int)jnum(j, "rev", rev);
  if (shares != shares_then) poll_at = now_s() + .2;   // what this window sent since then: the answer may hold what it had before, not a change of the page
  else if (view_ && !(share_due || sharing)) { rev = now; take_view(view_); }
  if (first) { first = false; if (!R.text) *replay_file = *replay_opened = 0; }   // nothing was open: the mission of the recording, with the next answer
  if (!was) { banner(); lists_ask(); act(A_CFG_LOAD, 0); estimate_ask(); }
  snprintf(now_, sizeof now_, "%s|%s|%s|%s|%s|%s|%d %d %d %d %d %d|%g|%s|%s|%s", ST.state, ST.source, ST.recording, TS.dev, TS.rule, ST.layers, TS.port, TS.mwp, TS.mwp_port, ST.show_areas, ST.fake * 2 + ST.adsb, S.los, ST.recheck, ST.ee, ST.version, U.source);
  if (strcmp(key_was, now_)) {
    static bool adsb; static bool areas_on;
    if (adsb != ST.adsb || areas_on != ST.show_areas) { adsb = ST.adsb; if (areas_on != ST.show_areas) map_stale(); areas_on = ST.show_areas; ui_chrome(); }
    memcpy(key_was, now_, sizeof key_was); side_again();
  }
}
static void progress_here(Reply r, J *j, void *with) {
  (void)r; (void)with;
  if (PILL != PILL_WAIT && PILL != PILL_RUN) return;
  const char *stage = jstr(j, "stage", NULL); double all = jnum(j, "total", 0), done = jnum(j, "done", 0);
  if (!stage) return;
  bool counts = all > 0 && (!strcmp(stage, "rays") || !strcmp(stage, "profiles") || !strcmp(stage, "Earth Engine"));
  PILL = counts ? PILL_RUN : PILL_WAIT; PILL_PART = counts ? done / all : -1;
  if (counts) snprintf(PILL_TEXT, sizeof PILL_TEXT, "%.0f%%", floor(100 * done / all)); else *PILL_TEXT = 0;
  ui_pill();
}
static void saved_here(Reply r, J *j, void *with) {
  (void)with;
  if (r.status != 200) return;
  SAVEDS = 0; SAVED = grow(SAVED, (jcount(j) + 1) * sizeof *SAVED);
  for (J *k = j ? j->kids : NULL; k; k = k->next, SAVEDS++) { snprintf(SAVED[SAVEDS].id, sizeof SAVED->id, "%s", jstr(k, "id", "")); snprintf(SAVED[SAVEDS].name, sizeof SAVED->name, "%s", jstr(k, "label", "")); }
  side_again();
}
static void records_here(Reply r, J *j, void *with) {
  (void)with;
  if (r.status != 200) return;
  RECORDSS = 0; RECORDS = grow(RECORDS, (jcount(j) + 1) * sizeof *RECORDS);
  for (J *k = j ? j->kids : NULL; k; k = k->next, RECORDSS++) {
    const char *n = jstr(k, "name", ""), *at = jstr(k, "started", ""); double d = jnum(k, "dur", 0);
    snprintf(RECORDS[RECORDSS].id, sizeof RECORDS->id, "%s", n);
    snprintf(RECORDS[RECORDSS].name, sizeof RECORDS->name, "%.11s · %d:%02d%s", !strcmp(n, "flight_demo.jsonl") ? "Demo flight" : strlen(at) > 15 ? at + 5 : n, (int)d / 60, (int)d % 60, jbool(k, "mission", false) ? "" : " · no mission");
  }
  side_again();
}
static void lists_ask(void) { ask("GET", "/api/missions", NULL, saved_here, NULL); ask("GET", "/api/recordings", NULL, records_here, NULL); }

// ---- the lines under Precision (updateEstimate() in the page)
static double estimate_at; static int estimate_no;
void estimate_ask(void) { estimate_at = now_s() + .4; }
static void estimate_here(Reply r, J *e, void *with) {
  if ((intptr_t)with != estimate_no) return;
  for (int i = 0; i < 3; i++) *ESTIMATE[i] = 0;
  side_again();
  if (r.status != 200 || !e) return;
  Str s[3] = {{0}}; const char *p = !strcmp(jstr(e, "preset", ""), "CUSTOM") ? "Custom" : "Automatic"; double sec = jnum(e, "seconds", NONE), ee = jnum(e, "ee_rays", 0), area = jnum(e, "area_rays", 0);
  add(&s[0], "Route %g km, farthest point %g km from home. ", jnum(e, "route_km", 0), jnum(e, "far_km", 0));
  if (jbool(e, "grid_limited", false)) add(&s[0], "Using uniform rays to limit memory for widely separated locations. ");
  if (jbool(e, "adaptive", false)) add(&s[0], "%s: %.0f rays (adaptive; %.0f at %g m), %g m steps. ", p, jnum(e, "rays", 0), jnum(e, "uniform", 0), jnum(e, "ray_step_m", 2), jnum(e, "bin_m", 0));
  else add(&s[0], "%s: %.0f rays every %g m, %g m steps. ", p, jnum(e, "rays", 0), jnum(e, "step_m", 0), jnum(e, "bin_m", 0));
  if (!known(sec)) add(&s[0], "Time: known after the first check on this computer.");
  else {
    Str *t = &s[sec > 600 ? 2 : sec > 30 ? 1 : 0];
    add(t, "About %.0f s on this computer", fmax(1, floor(sec + .5)));
    if (ee > 0) { add(t, " plus Earth Engine (%.0f rays outside the city", ee); if (area > 0) add(t, "; %.0f more in downloaded areas", area); add(t, ")."); }
    else if (area > 0) add(t, " (%.0f rays in downloaded areas, no Earth Engine).", area); else add(t, ".");
    if (t != s) add(t, " ");
  }
  if (!jbool(e, "los_on", true)) add(&s[1], "Line of sight is off: route check only. ");
  if (jbool(e, "over_length", false)) add(&s[1], "Longer than %g km: rays every %g m.%s ", jnum(e, "full_km", 0), jnum(e, "step_m", 0), jnum(e, "route_km", 0) <= 100 ? " Automatic keeps 2 m." : "");
  else if (jbool(e, "below_5m", false)) add(&s[1], "Below 5 m (Custom settings). ");
  else if (jbool(e, "widened", false)) add(&s[1], "Very long check: rays every %g m (not 2 m) to stay within the work limit. ", jnum(e, "step_m", 0));
  if (jbool(e, "over_limit", false)) add(&s[2], "Too much work for one check: use larger steps in config.ini [custom_preset], or Automatic.");
  for (J *w = jget(e, "warnings") ? jget(e, "warnings")->kids : NULL; w; w = w->next) add(&s[1], "config.ini: %s ", jstr(w, NULL, ""));
  for (int i = 0; i < 3; i++) { snprintf(ESTIMATE[i], sizeof ESTIMATE[i], "%s", s[i].s ? s[i].s : ""); free(s[i].s); }
}
static void estimate_now(void) {
  estimate_at = 0; estimate_no++;
  if (R.text && !edit_too_short()) { char *b = request(); ask("POST", "/api/los_estimate", b, estimate_here, (void *)(intptr_t)estimate_no); free(b); return; }
  snprintf(ESTIMATE[0], sizeof ESTIMATE[0], "%s", preset_says[!strcmp(S.preset, "CUSTOM")]); *ESTIMATE[1] = *ESTIMATE[2] = 0; side_again();
}

// ---- config.ini in the panel, and Clear all
static char cfg_mtime[200], *cfg_was, *cfg_sent;   // cfg_was: the text as loaded or saved
static double clear_at;
static void cfg_here(Reply r, J *j, void *saved) {
  const char *t = jstr(j, "text", NULL);
  if (r.status != 200) snprintf(CFG_SAYS, sizeof CFG_SAYS, "%s: %s", saved ? "not saved" : "not loaded", jstr(j, "error", "uavmap does not answer"));
  else {
    snprintf(cfg_mtime, sizeof cfg_mtime, "%s", jstr(j, "mtime", ""));
    if (saved || t) { SDL_free(cfg_was); cfg_was = SDL_strdup(saved ? cfg_sent : t); }
    if (saved) { snprintf(CFG_SAYS, sizeof CFG_SAYS, "saved"); poll_at = 0; estimate_ask(); }
    else if (t) { text_set(&CFG, t); CFG.at = CFG.from = 0; *CFG_SAYS = 0; }
  }
  side_again();
}
static void cfg_look(void) {   // its section is opened: the file as it is now, unless something typed is not saved yet
  if (CFG.s && cfg_was && !strcmp(CFG.s, cfg_was)) act(A_CFG_LOAD, 0);
}
static void cfg_save(void) {
  if (!CFG.s) return;
  SDL_free(cfg_sent); cfg_sent = SDL_strdup(CFG.s);
  Str s = {0}; add(&s, "{\"text\":"); add_json(&s, CFG.s); add(&s, ",\"mtime\":"); if (*cfg_mtime) add_json(&s, cfg_mtime); else add(&s, "null"); add(&s, "}");
  snprintf(CFG_SAYS, sizeof CFG_SAYS, "saving…"); side_again();
  ask("POST", "/api/config", s.s, cfg_here, (void *)1); free(s.s);
}
static void clear_says(const char *format, ...) { va_list a; va_start(a, format); vsnprintf(CLEAR_SAYS, sizeof CLEAR_SAYS, format, a); va_end(a); clear_at = now_s() + 10; side_again(); }
static const char *megabytes(char *b, size_t n, double v) { return say_to(b, n, v >= 1e7 ? "%.0f MB" : "%.1f MB", v / 1e6); }
static void cleared(Reply r, J *j, void *with) {
  (void)with; char t[40];
  if (r.status != 200) { clear_says("Not removed: %s", jstr(j, "error", "uavmap does not answer")); return; }
  *SAVED_OPEN = 0; lists_ask();
  if (jnum(j, "kept", 0) > 0) clear_says("%.0f files were in use. Press Clear all again.", jnum(j, "kept", 0)); else clear_says("Removed: %s free again.", megabytes(t, sizeof t, jnum(j, "bytes", 0)));
}
static void clear_yes(int unused) { (void)unused; ask("POST", "/api/missions/clear", "{}", cleared, NULL); }
static void clear_ask(Reply r, J *j, void *with) {
  (void)with; char q[600], t[40]; double n = jnum(j, "missions", 0), size = jnum(j, "bytes", 0);
  if (r.status != 200) { clear_says("Not removed: %s", jstr(j, "error", "uavmap does not answer")); return; }
  if (!n && !size) { clear_says("Nothing is saved."); return; }
  snprintf(q, sizeof q, "Remove all saved missions (%.0f) and their line of sight results, %s? This cannot be undone.\n\nA mission that you never saved as a file is lost. Your mission files, flight recordings, building data and downloaded areas stay.", n, megabytes(t, sizeof t, size));
  dialog(q, "Remove", clear_yes, 0);
}

void app_start(void) {
  job.lock = SDL_CreateMutex(); job.more = SDL_CreateCond();
  SDL_DetachThread(SDL_CreateThread(working, "numbers", NULL));
  Reply r = http_get("/api/window?rev=-1");   // the settings, before the window is made
  if (r.status == 200) { J *j = json_read(r.body, r.n), *v = jget(j, "view"); if (v) { J *w = jget(v, "window"); if (w) { S.full = jnum(w, "full", 0) != 0; S.light = jnum(w, "light", 0) != 0; S.size = clampd(jnum(w, "size", 0), 0, 4); S.graph = jnum(w, "graph", 1) != 0; S.side = jnum(w, "side", 1) != 0; S.open = (int)jnum(w, "open", S.open); theme_set(S.light); } } json_free(j); }
  free(r.body);
}
bool app_ready(void) { return taken; }  // it knows what was open
bool app_busy(void) { return busy || los_busy || edit_on() || M != next_m || L != next_l; }   // checking, or working it out (for the tests)
double app_wake(void) {
  double w = polling ? 0 : poll_at;
  if (share_due && !sharing && (w == 0 || share_at < w)) w = share_at;
  if (PILL == PILL_WAIT || PILL == PILL_RUN) w = fmin(w ? w : INFINITY, now_s() + .1);
  if (estimate_at > 0) w = fmin(w ? w : INFINITY, estimate_at);
  if (clear_at > 0) w = fmin(w ? w : INFINITY, clear_at);
  if (PILL == PILL_DONE && PILL_AT + 5 < (w ? w : INFINITY)) w = PILL_AT + 5;
  return w;
}
void app_timers(void) {
  static double tick, asked;
  double now = now_s();
  if (!polling && now >= poll_at) {
    char p[80];
    polling = true; shares_then = sharing ? -1 : shares; poll_at = now + (ST.rec.on ? .4 : 1);
    ask("GET", say_to(p, sizeof p, "/api/window?rev=%d", rev), NULL, polled, NULL);
  }
  if (estimate_at > 0 && now >= estimate_at && ST.answered) estimate_now();
  if (clear_at > 0 && now >= clear_at) { clear_at = 0; *CLEAR_SAYS = 0; side_again(); }
  if (now - tick >= 1) { tick = now; live_tick(); follow_home(); }
  if (PILL == PILL_DONE && now - PILL_AT > 5) pill(PILL_IDLE, NULL);
  if ((PILL == PILL_WAIT || PILL == PILL_RUN) && now - asked > 1) { asked = now; ask("GET", "/api/los_progress?page=window", NULL, progress_here, NULL); }
  if (PILL == PILL_WAIT) ui_pill();
  if (share_due && taken && !sharing && now >= share_at) { share_due = false; sharing = true; shares++; char *b = view(); ask("POST", "/api/view", b, shared, NULL); free(b); }
}
void app_stop(void) { if (!taken) return; char *b = view(); Reply r = http_send("POST", "/api/view", "application/json", b, strlen(b), 3); free(b); free(r.body); }

// ---- files
static void opened(char *text, const char *path) {
  const char *n = path;
  for (const char *c = path; *c; c++) if (*c == '/' || *c == '\\') n = c + 1;
  snprintf(NAME, sizeof NAME, "%s", n); snprintf(path_, sizeof path_, "%s", path);
  new_text(text, 1); check(false);
}
void app_open_file(const char *path) {
  size_t n = 0;
  char *t = SDL_LoadFile(path, &n);
  if (!t || n > 1000000 || !SDL_strcasestr(t, "<mission")) { snprintf(error_, sizeof error_, "This is not a .mission file"); SDL_free(t); banner(); return; }
  opened(copy_text(t), path); SDL_free(t);
}
static int choosing(void *data) {   // the system's own window for it, on a thread: it may stay open for long
  char *f = need(4096); bool buildings = data != NULL;
#ifdef _WIN32
  wchar_t name[2048] = L"";
  OPENFILENAMEW o = {0};
  o.lStructSize = sizeof o; o.lpstrFilter = buildings ? L"Building data\0*.zip;*.geojson;*.json;*.geojsonl;*.geojsonseq;*.geojsons;*.ndjson;*.jsonl\0All files\0*.*\0" : L"INAV mission\0*.mission;*.xml\0All files\0*.*\0";
  o.lpstrFile = name; o.nMaxFile = countof(name); o.Flags = OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY;
  if (GetOpenFileNameW(&o)) WideCharToMultiByte(CP_UTF8, 0, name, -1, f, 4096, NULL, NULL);
#else
  static const char *const ways[2][3] = {{
    "zenity --file-selection --title='Open a mission' --file-filter='INAV mission | *.mission *.xml' --file-filter='All files | *' 2>/dev/null",
    "kdialog --getopenfilename \"$HOME\" 'INAV mission (*.mission *.xml)' 2>/dev/null",
    "yad --file --title='Open a mission' 2>/dev/null"}, {
    "zenity --file-selection --title='Building data' --file-filter='Building data | *.zip *.geojson *.json *.geojsonl *.geojsonseq *.geojsons *.ndjson *.jsonl' --file-filter='All files | *' 2>/dev/null",
    "kdialog --getopenfilename \"$HOME\" 'Building data (*.zip *.geojson *.json *.geojsonl *.geojsonseq *.geojsons *.ndjson *.jsonl)' 2>/dev/null",
    "yad --file --title='Building data' 2>/dev/null"}};
  bool any = false;
  for (int i = 0; i < 3 && !any; i++) {
    FILE *p = popen(ways[buildings][i], "r");
    if (!p) continue;
    if (fgets(f, 4096, p)) f[strcspn(f, "\r\n")] = 0;
    int code = pclose(p);
    any = code != 127 << 8;   // 127: not installed
  }
  if (!any) snprintf(f, 4096, "?");
#endif
  tell(EV_JOB, buildings ? 102 : 100, f);
  return 0;
}
static int saving(void *data) {         // where to put it: the system's own window for it. What comes back: the path, or "" (none)
  char *from = data, *f = need(4096);
#ifdef _WIN32
  wchar_t name[2048] = L"";
  MultiByteToWideChar(CP_UTF8, 0, from, -1, name, countof(name) - 16);
  OPENFILENAMEW o = {0};
  o.lStructSize = sizeof o; o.lpstrFilter = L"INAV mission\0*.mission\0All files\0*.*\0"; o.lpstrDefExt = L"mission";
  o.lpstrFile = name; o.nMaxFile = countof(name); o.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY;
  if (GetSaveFileNameW(&o)) WideCharToMultiByte(CP_UTF8, 0, name, -1, f, 4096, NULL, NULL);
#else
  static const char *const ways[3][2] = {{"zenity --file-selection --save --confirm-overwrite --title='Save mission' --filename=", " --file-filter='INAV mission | *.mission' --file-filter='All files | *' 2>/dev/null"},
    {"kdialog --getsavefilename ", " 'INAV mission (*.mission)' 2>/dev/null"}, {"yad --file --save --confirm-overwrite --title='Save mission' --filename=", " 2>/dev/null"}};
  bool any = false;
  for (int i = 0; i < 3 && !any; i++) {
    Str s = {0}; add(&s, "%s'", ways[i][0]);
    for (const char *c = from; *c; c++) if (*c == '\'') add(&s, "'\\''"); else add(&s, "%c", *c);
    add(&s, "'%s", ways[i][1]);
    FILE *p = popen(s.s, "r"); free(s.s);
    if (!p) continue;
    if (fgets(f, 4096, p)) f[strcspn(f, "\r\n")] = 0;
    any = pclose(p) != 127 << 8;       // 127: not installed
  }
  if (!any) snprintf(f, 4096, "%s", from);     // no such window on this system: to the folder of downloads, as a browser
  const char *end = SDL_strrchr(f, '.');
  if (*f && (!any || !end || SDL_strcasecmp(end, ".mission"))) {   // another name than the one that was asked about: never over a file
    size_t n = strlen(f); char base[4096];
    if (n > 8 && !SDL_strcasecmp(f + n - 8, ".mission")) f[n - 8] = 0;
    snprintf(base, sizeof base, "%s", f); snprintf(f, 4096, "%.4000s.mission", base);
    for (int i = 1; i < 1000; i++) { SDL_RWops *there = SDL_RWFromFile(f, "rb"); if (!there) break; SDL_RWclose(there); snprintf(f, 4096, "%.4000s (%d).mission", base, i); }
  }
#endif
  free(from); tell(EV_JOB, 50, f);
  return 0;
}
void choose_save(void) {               // the same name and folder as the file that was opened
  char name[400], *f = need(4096); const char *home = SDL_getenv("HOME");
  snprintf(name, sizeof name, "%s", *NAME ? NAME : "mission");
  for (char *c = name; *c; c++) if (strchr("/\\:*?\"<>|", *c)) *c = '-';
  static const char *const ends[] = {".mission", ".xml", ".txt"};
  for (int i = 0; i < 3; i++) { size_t n = strlen(name), k = strlen(ends[i]); if (n > k && !SDL_strcasecmp(name + n - k, ends[i])) { name[n - k] = 0; break; } }
  int dir = 0; for (int i = 0; path_[i]; i++) if (path_[i] == '/' || path_[i] == '\\') dir = i + 1;
  if (dir) snprintf(f, 4096, "%.*s%s.mission", dir, path_, name);
#ifdef _WIN32
  else snprintf(f, 4096, "%s.mission", name);
  (void)home;
#else
  else {
    char d[1000]; struct stat st;
    snprintf(d, sizeof d, "%s/Downloads", home ? home : ".");
    snprintf(f, 4096, "%s/%s.mission", !stat(d, &st) && S_ISDIR(st.st_mode) ? d : home ? home : ".", name);
  }
#endif
  SDL_DetachThread(SDL_CreateThread(saving, "save", f));
}
void choose_file(int what) { SDL_DetachThread(SDL_CreateThread(choosing, "file", what ? (void *)1 : NULL)); }
static void chosen(char *f) {
  if (!strcmp(f, "?")) { snprintf(error_, sizeof error_, "Drop a .mission file on this window to open it (for Choose File: sudo apt install zenity)"); banner(); }
  else if (*f) app_open_file(f);
  free(f);
}

// ---- actions
static void answered_telemetry(Reply r, J *j, void *with) { (void)r; (void)with; if (j && jget(j, "settings")) telemetry(j); poll_at = 0; side_again(); }
void app_soon(Reply r, J *j, void *with) { (void)r; (void)j; (void)with; poll_at = 0; }
static void post(const char *path, Then then, const char *format, ...) {
  char b[900]; va_list a; va_start(a, format); vsnprintf(b, sizeof b, format, a); va_end(a);
  ask("POST", path, b, then, NULL);
}
static void other_segment(int no) { bool was = UNSAVED; DOC++; R.no = no; edit_opened(); UNSAVED = was; check(false); side_again(); }
void act(int a, int arg) {
  static const char *const sources[] = {"usb", "udp", "replay"};
  if (a >= A_DATA_FIRST && a <= A_DATA_LAST) { data_act(a, arg); return; }
  if (a >= A_VID) { vid_act(a, arg); return; }
  if (a >= A_ADD_AT && a <= A_WP_GO) { edit_act(a, arg); return; }
  switch (a) {
    case A_SIDE: S.side = !S.side; form_leave(); window_size(); map_seen(); settings_changed(false); break;
    case A_SECTION: S.open ^= 1 << arg; if (arg == 0 || arg == 4) lists_ask(); if (arg == 6) data_ask(); if (arg == 7) cfg_look(); side_again(); settings_changed(false); break;
    case A_LAYERS: ui_menu(M_LAYERS, 0, 0); break;
    case A_LAYER: map_hide(arg, arg == LAYERS ? !ROUTE_HIDDEN : !HIDDEN[arg]); ui_notes(); ui_menu_again(); break;
    case A_OPTION: { int f = CHOOSING; ui_menu(M_NONE, 0, 0); select_done(f, arg); break; }
    case A_YES: case A_NO: dialog_answer(a == A_YES); break;
    case A_CLEAR: ask("POST", "/api/missions/clear", "{\"ask\":true}", clear_ask, NULL); break;
    case A_CFG_SAVE: cfg_save(); break;
    case A_CFG_LOAD: ask("GET", "/api/config", NULL, cfg_here, NULL); break;
    case A_MWP: TS.mwp = !TS.mwp; source_send(); side_again(); break;
    case A_PANEL_WINDOW: panel_window(!panel_window_open()); side_again(); break;
    case A_SHOW_AREAS: ST.show_areas = !ST.show_areas; post("/api/map_layers", app_soon, "{\"show_areas\":%s}", ST.show_areas ? "true" : "false"); data_areas_changed(); side_again(); break;
    case A_PRESET: snprintf(S.preset, sizeof S.preset, "%s", arg ? "CUSTOM" : "AUTO"); if (R.text) home_changed(); estimate_ask(); settings_changed(false); break;
    case A_THEME: S.light = !S.light; theme_set(S.light); hud_again(); map_stale(); graph_stale(); ui_layout(); aircraft_moved(); live_all(); settings_changed(false); break;
    case A_STREETS: S.streets = arg < 0 ? !S.streets : arg; map_streets(S.streets); ui_menu_again(); ui_notes(); aircraft_moved(); settings_changed(false); break;
    case A_AIRCRAFT: aircraft_ask(); break;
    case A_ZOOM: map_zoom(V.zoom + arg * .5, MAPBOX.x + MAPBOX.w / 2., MAPBOX.y + MAPBOX.h / 2.); map_seen(); break;
    case A_FOLD_LIST: S.list_open = !S.list_open; ui_list(); settings_changed(false); break;
    case A_PEAK: pick_peak(arg); break;
    case A_SEL: if (SELECTED >= 0) select_sample(SELECTED); break;
    case A_PREV: case A_NEXT: case A_AUTO: case A_TARGET_HERE: case A_TARGET_OFF: case A_FOLD_CARD: card_act(a); settings_changed(false); break;
    case A_HUD_FOLD: S.hud_folded = !S.hud_folded; hud_again(); ui_hud_place(false); settings_changed(false); break;
    case A_VIDEO: video_button(); break;
    case A_VIDEO_WINDOW: video_window(!VIDEO.window); break;
    case A_PLAY: post("/api/replay", answered_telemetry, "{\"action\":\"%s\"}", ST.rec.playing ? "pause" : "play"); break;
    case A_SPEED: { static const int order[] = {1, 2, 4, 8, 16}; int i = 0; while (i < 4 && order[i] != (int)ST.rec.speed) i++; post("/api/replay", answered_telemetry, "{\"action\":\"speed\",\"value\":%d}", order[(i + 1) % 5]); break; }
    case A_SEEK: if (known(SEEK)) { post("/api/replay", answered_telemetry, "{\"action\":\"seek\",\"value\":%.2f}", SEEK); ST.rec.pos = SEEK; SEEK = NONE; ui_replay(); } break;
    case A_ADSB_FIT: aircraft_fit(); break;
    case A_ADSB_GLIDE: aircraft_glide(); break;
    case A_OPEN: choose_file(0); break;
    case A_SAVED: if (arg < SAVEDS) { char p[120]; ticket++; busy = true; los_busy = false; *error_ = 0; pill(PILL_IDLE, NULL); same_file = false; snprintf(NAME, sizeof NAME, "%s", SAVED[arg].name); snprintf(SAVED_OPEN, sizeof SAVED_OPEN, "%s", SAVED[arg].id); DOC++; free(R.text); R.text = NULL; edit_opened(); clear_view(); start(J_SAVED, say_to(p, sizeof p, "/api/mission/%s", SAVED[arg].id), NULL); banner(); } break;
    case A_SEGMENT: if (R.text && arg != R.no) edit_finish(other_segment, arg, "choose the mission"); break;
    case A_CALC: if (R.text) { ticket = ticket + (busy ? 0 : 1); ask_los(); work(); side_again(); ui_list(); } break;
    case A_DEMO: post("/api/demo_flight", answered_telemetry, "{}"); break;
    case A_SOURCE: if (arg >= 0 && arg < 3 && *TS.rule) send_source(sources[arg], NULL, answered_telemetry); break;
    case A_RECORDING: if (arg < RECORDSS && *TS.rule) send_source("replay", RECORDS[arg].id, answered_telemetry); break;
    case A_HOME_PICK: PICKING = !PICKING; box_cancel(); side_again(); break;
    case A_HOME_AT: app_new_home(PLACE_LAT, PLACE_LON); break;
    case A_HOME_RESET: R.home = R.mine = false; S.home_alt = NONE; last_lat = NONE; if (R.text) home_changed(); map_stale(); estimate_ask(); settings_changed(false); side_again(); break;
    case A_FOLLOW: S.follow = !S.follow; last_lat = NONE; settings_changed(false); side_again(); break;
    case A_LOS: post("/api/los_switch", app_soon, "{\"on\":%s}", S.los ? "false" : "true"); S.los = !S.los; estimate_ask(); side_again(); break;
    case A_SCOPE: S.scope = !S.scope; live_all(); settings_changed(false); side_again(); break;
    case A_COORDS: S.coords = !S.coords; settings_changed(false); side_again(); break;
    case A_COMPARE: S.compare = !S.compare; graph_stale(); settings_changed(false); side_again(); break;
    case A_GRAPH: S.graph = !S.graph; window_size(); map_seen(); settings_changed(false); break;
    case A_SIZE: S.size = arg / 100.; if (HOVER_T.p) { pic_free(HOVER_T.p); HOVER_T.p = NULL; } if (SEL_T.p) { pic_free(SEL_T.p); SEL_T.p = NULL; } hud_again(); window_size(); map_seen(); live_all(); settings_changed(false); break;
    case A_FULL: S.full = !S.full; window_full(); settings_changed(false); side_again(); break;
    case A_TARGET_AT: set_target(true, PLACE_LAT, PLACE_LON); settings_changed(false); break;
    case A_COPY: { char t[80]; SDL_SetClipboardText(say_to(t, sizeof t, "%.7f, %.7f", PLACE_LAT, PLACE_LON)); break; }
    case A_FIT: if (!M) { int n; const Wp *w = edit_list(&n); if (edit_new() && n) { double (*p)[2] = need(n * sizeof *p); for (int i = 0; i < n; i++) { p[i][0] = w[i].lat; p[i][1] = w[i].lon; } map_fit((const double (*)[2])p, n, 30, 30, 30, 30, 16); free(p); map_seen(); } }
    else {
      double (*p)[2] = need((M->wps + 1) * sizeof *p);
      for (int i = 0; i < M->wps; i++) { p[i][0] = M->wp[i].lat; p[i][1] = M->wp[i].lon; }
      p[M->wps][0] = M->home_lat; p[M->wps][1] = M->home_lon;
      map_fit((const double (*)[2])p, M->wps + 1, 30, 30, 30, 30, ZOOM_MAX); free(p); map_seen();
    } break;
    case A_CENTRE: if (U.any && known(U.lat)) { map_look(U.lat, U.lon, V.zoom); map_seen(); } break;
  }
}
