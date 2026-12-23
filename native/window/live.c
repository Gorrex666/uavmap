// The UAV: the radio feed (/stream), where it is on the route, the clearance there, its marks on the map and the graph.
// The rules are the page's (static/app.js: problem(), locate(), liveMap()).
#include "ui.h"
#define STALE_S 10
#define GRAPH_NEAR_M 30.
#define NEAR_M 120.
Uav U = {.source = "usb", .pos_at = -INFINITY, .link_at = -INFINITY};
Config C = {.invert_pitch = true, .marker = true, .marker_early = true, .parallel = 1, .marker_mode = "normal", .marker_away = 150, .marker_jitter = 5, .map_rate = 10, .uav_rate = 30, .next_rate = 30};
double COURSE, ON_D, ON_ASL;
bool ON_GRAPH, ON_FORWARD, ON_CORRIDOR;
char LIVE[300] = "No live data"; u32 LIVE_COL = 0x37474f;
Located AT;
Thing UAV_T = {.sub = true}, TARGET_T;

// ---- the feed, on its own thread: only the newest message is kept
static SDL_mutex *lock; static char *newest; static bool told, broken;
static int feeding(void *unused) {
  (void)unused;
  char *row = need(65536);
  for (;;) {
    Stream *s = stream_open("/stream?window");
    while (s && stream_line(s, row, 65536)) {
      if (strncmp(row, "data: ", 6)) continue;
      SDL_LockMutex(lock);
      free(newest); newest = copy_text(row + 6); broken = false;
      bool say = !told; told = true;
      SDL_UnlockMutex(lock);
      if (say) tell(EV_FEED, 0, NULL);
    }
    stream_close(s);
    SDL_LockMutex(lock); broken = true; bool say = !told; told = true; SDL_UnlockMutex(lock);
    if (say) tell(EV_FEED, 0, NULL);
    SDL_Delay(1000);
  }
  return 0;
}
void feed_start(void) { lock = SDL_CreateMutex(); SDL_DetachThread(SDL_CreateThread(feeding, "feed", NULL)); }

double age_of(double at) { return now_s() - at; }
static bool asked_map, asked_uav, asked_next; static double due_map, due_uav, due_next;
static void parts(bool all);
void feed_message(void) {
  SDL_LockMutex(lock);
  char *t = newest; newest = NULL; told = false;
  bool gone = broken;
  SDL_UnlockMutex(lock);
  Uav was = U;
  if (t) {
    J *j = json_read(t, strlen(t));
    if (j) {
      double now = now_s();
      Uav u = {.any = true, .connected = jbool(j, "connected", false), .armed = jbool(j, "armed", false), .demo = jbool(j, "demo", false)};
      J *a = jget(j, "armed"); u.has_armed = a && a->type != '0';
      snprintf(u.source, sizeof u.source, "%s", jstr(j, "source", "usb")); snprintf(u.mode, sizeof u.mode, "%s", jstr(j, "flight_mode", "")); snprintf(u.note, sizeof u.note, "%s", jstr(j, "home_note", ""));
      #define GET(f, k) u.f = jnum(j, k, NONE)
      GET(lat, "lat"); GET(lon, "lon"); GET(alt, "alt_asl_m"); GET(speed, "speed_ms"); GET(course, "course_deg"); GET(heading, "heading_deg"); GET(pitch, "pitch_deg"); GET(roll, "roll_deg");
      GET(vario, "vario_ms"); GET(sats, "sats"); GET(fix, "fix"); GET(volt, "volt_v"); GET(amp, "amp_a"); GET(mah, "mah"); GET(lq_up, "lq_up"); GET(lq_down, "lq_down"); GET(rssi_up, "rssi_up_dbm");
      GET(rssi_down, "rssi_down_dbm"); GET(snr_up, "snr_up"); GET(snr_down, "snr_down"); GET(tx_mw, "tx_mw"); GET(home_lat, "home_lat"); GET(home_lon, "home_lon"); GET(pos_time, "pos_time"); GET(hz, "stream_hz");
      u.pos_at = now - jnum(j, "pos_age", INFINITY); u.link_at = now - jnum(j, "link_age", INFINITY);
      if (!known(u.lat) || !known(u.lon)) u.lat = u.lon = NONE;
      U = u;
      json_free(j);
    }
    free(t);
  } else if (gone) { char s[12]; memcpy(s, U.source, sizeof s); U = (Uav){.pos_at = -INFINITY, .link_at = -INFINITY, .lat = NONE, .lon = NONE, .alt = NONE, .speed = NONE, .volt = NONE, .home_lat = NONE, .home_lon = NONE, .pos_time = NONE,
      .lq_up = NONE, .lq_down = NONE, .pitch = NONE, .roll = NONE, .vario = NONE, .heading = NONE, .sats = NONE, .fix = NONE, .amp = NONE, .mah = NONE, .rssi_up = NONE, .rssi_down = NONE, .snr_up = NONE, .snr_down = NONE, .tx_mw = NONE, .course = NONE};
      memcpy(U.source, s, sizeof s); }
  // the map only needs a new position (or the link coming and going): not battery or link numbers
  if (was.any != U.any || (known(U.pos_time) != known(was.pos_time)) || U.pos_time > was.pos_time || U.pos_time < was.pos_time || U.connected != was.connected || strcmp(U.source, was.source)) asked_map = asked_uav = asked_next = true;
  if (was.any != U.any) { parts(true); return; }
  parts(false);
}

const char *problem(char *b, size_t n) {
  const char *from = !strcmp(U.source, "replay") ? "recording" : !strcmp(U.source, "usb") ? "radio (USB)" : !strcmp(U.source, "udp") ? "radio (WiFi)" : !strcmp(U.source, "demo") ? "simulator" : "radio";
  if (!U.any) return "No live data";
  if (!U.connected) return say_to(b, n, "No telemetry from the %s", from);
  if (!known(U.lat) || !known(U.alt)) return say_to(b, n, "No position from the %s yet", from);
  if (age_of(U.pos_at) > STALE_S && strcmp(U.source, "replay")) return say_to(b, n, "STALE: no new position for %.0f s", age_of(U.pos_at));
  if (!known(U.fix) || U.fix < 3) return "No 3D GPS fix";
  return NULL;
}
static void note_course(void) { if (known(U.course) && !(U.speed < 1)) COURSE = U.course; }   // not while standing still: the last one stays

// ---- where the UAV is on the route
static void project(int i, double *off, double *d) {   // to the part of the route of sample i, and how far along that is
  double kx = 111320 * cos(U.lat * PI / 180), ky = 110574, q[3][2], la, lo;
  int n = 0, own;
  #define XY(a, b) do { q[n][0] = ((b) - U.lon) * kx; q[n][1] = ((a) - U.lat) * ky; n++; } while (0)
  if (i > 0) { halfway(M, i - 1, &la, &lo); XY(la, lo); }
  own = n; XY(M->lat[i], M->lon[i]);
  if (i < M->n - 1) { halfway(M, i, &la, &lo); XY(la, lo); }
  *off = hypot(q[0][0], q[0][1]); *d = M->d[i];
  for (int k = 1; k < n; k++) {
    double ax = q[k - 1][0], ay = q[k - 1][1], bx = q[k][0], by = q[k][1], dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy;
    double t = clampd(-(ax * dx + ay * dy) / (l ? l : 1), 0, 1), x = ax + t * dx, y = ay + t * dy, o = hypot(x, y);
    if (o <= *off) {
      bool before = hypot(ax - q[own][0], ay - q[own][1]) > hypot(bx - q[own][0], by - q[own][1]);
      *off = o; *d = M->d[i] + (before ? -1 : 1) * hypot(x - q[own][0], y - q[own][1]);
    }
  }
}
static bool forward(int i) {
  const Wp *a = M->wp + M->leg[i], *b = a + 1;
  return fabs(fmod(COURSE - bearing(a->lat, a->lon, b->lat, b->lon) + 540, 360) - 180) <= 90;
}
static double ON_ROUTE = NONE;
double on_route(void) { return ON_ROUTE; }
static void locate(void) {
  char why[160];
  note_course();
  AT = (Located){.d = NONE};
  ON_GRAPH = false; ON_ROUTE = NONE;
  const char *bad = problem(why, sizeof why);
  LIVE_COL = 0x37474f;
  if (bad) { AT.bad = true; snprintf(LIVE, sizeof LIVE, "%s", bad); return; }
  char tag[120], lq[40] = "";
  if (known(U.lq_up) && age_of(U.link_at) < 5) snprintf(lq, sizeof lq, "Radio LQ %.0f%%. ", U.lq_up);
  snprintf(tag, sizeof tag, "%sFix %.0f s old. %s", U.demo ? "SIMULATED. " : "", fmax(0, floor(age_of(U.pos_at) + .5)), lq);
  double asl = U.alt;   // straight from the GPS: it drifts, the margin has to cover that
  if (!SHOWN) { snprintf(LIVE, sizeof LIVE, "%sUAV %.0f m ASL. No mission loaded", tag, asl); return; }
  double kx = 111320 * cos(U.lat * PI / 180), step = M->max_step > 0 ? M->max_step : 1;
  double best = INFINITY, best_d = 0, near = INFINITY, near_d = 0, high = -INFINITY;
  int best_i = -1; bool best_fwd = false, gap = false;
  for (int i = 0; i < M->n;) {
    double far = fmax(fabs(M->lat[i] - U.lat) * 110574, fabs(M->lon[i] - U.lon) * kx);
    if (far >= NEAR_M) { i += fabs(M->lon[i] - U.lon) > 180 ? 1 : maxi(1, (int)fmin(1e8, (far - NEAR_M) * .7 / step)); continue; }   // as many as it takes to fly here
    double off, d;
    project(i, &off, &d);
    if (off <= GRAPH_NEAR_M) {   // the nearest part flown in the UAV's direction (out-and-back routes lie on each other)
      bool f = forward(i);
      if ((f && !best_fwd) || (f == best_fwd && off < best)) { best = off; best_d = d; best_i = i; best_fwd = f; }
    }
    if (off <= M->corridor) {    // every strip within the corridor counts for the clearance
      if (off < near) { near = off; near_d = d; }
      if (!known(W->obs[i])) gap = true; else high = fmax(high, W->obs[i]);
    }
    i++;
  }
  AT.asl = asl;
  if (best_i >= 0) {
    AT.best = true; AT.forward = best_fwd; AT.leg = M->leg[best_i]; AT.d = best_d; AT.off = best;
    ON_GRAPH = true; ON_D = best_d; ON_ASL = asl; ON_FORWARD = best_fwd; ON_CORRIDOR = best <= M->corridor;
  }
  if (near == INFINITY) { snprintf(LIVE, sizeof LIVE, "%sOFF ROUTE: no obstacle data here", tag); LIVE_COL = 0xe65100; return; }
  ON_ROUTE = best_i >= 0 && best <= M->corridor ? best_d : near_d;
  if (gap) { snprintf(LIVE, sizeof LIVE, "%sNo obstacle data here", tag); LIVE_COL = 0xe65100; return; }
  double clr = asl - high;
  snprintf(LIVE, sizeof LIVE, "%sClearance %.0f m (UAV about %.0f m ASL)", tag, floor(clr + .5), asl);
  LIVE_COL = clr < 0 ? 0xb71c1c : clr < S.margin ? 0xe65100 : 0x1b5e20;
}

// ---- the drone on the map
double uav_line(double ms) { return fmin(80, 6 + 1.5 * fmax(0, known(ms) ? ms : 0)); }
static void uav_mark(void) {
  static double turn = NONE, len; static bool grey, light; static double k;
  char b[160];
  if (!U.any || !known(U.lat)) { thing_put(&UAV_T, false, 0, 0); return; }
  note_course();
  bool g = problem(b, sizeof b) != NULL;
  double t = floor(2 * COURSE + .5) / 2, l = floor(2 * uav_line(U.speed) + .5) / 2;
  int r = (int)ceil((11 + 80 + 6) * K);
  if (t != turn || l != len || g != grey || k != K || light != LIGHT || !UAV_T.p) {
    if (!pic_fit(&UAV_T.p, 2 * r, 2 * r)) pic_clear(UAV_T.p, NULL, 0);
    plutovg_canvas_save(UAV_T.p->g); plutovg_canvas_translate(UAV_T.p->g, (float)r, (float)r);
    draw_uav(UAV_T.p->g, K, t, l);
    plutovg_canvas_restore(UAV_T.p->g);
    if (g) grey_out(UAV_T.p);
    turn = t; len = l; grey = g; k = K; light = LIGHT;
    if (UAV_T.on) thing_new(&UAV_T);
  }
  double x, y;
  map_xy(U.lat, U.lon, &x, &y);
  UAV_T.clip = MAPBOX;
  thing_put(&UAV_T, true, x - r, y - r);
}
void uav_moved(void) { uav_mark(); }

static void parts(bool all) {   // each at its own rate (config.ini); one that comes too soon waits for the next message
  double now = now_s();
  bool lo = false;
  #define PART(name, rate) (asked_##name || all) && (all || now >= due_##name - .5 / (rate))
  if (PART(uav, C.uav_rate)) { asked_uav = false; due_uav = fmax(due_uav, now) + 1 / C.uav_rate; uav_mark(); aircraft_origin(); }
  if (PART(map, C.map_rate)) { asked_map = false; due_map = fmax(due_map, now) + 1 / C.map_rate; locate(); lo = true; graph_uav(); banner_live(); }
  if (PART(next, C.next_rate)) { asked_next = false; due_next = fmax(due_next, now) + 1 / C.next_rate; if (!lo) locate(); next_waypoint(&AT); }
  hud_draw();
}
void live_all(void) { parts(true); }
void live_tick(void) { parts(true); }
void live_mission(bool same_file, bool same_count) { card_mission(same_file, same_count); parts(true); }
double target_alt(void) { return marker_alt(); }

// ---- the target: a point placed by hand
void target_moved(void) {
  static double k;
  int r = (int)ceil(15 * K);
  if (!TARGET_T.p || k != K) {
    k = K;
    if (!pic_fit(&TARGET_T.p, 2 * r, 2 * r)) pic_clear(TARGET_T.p, NULL, 0);
    plutovg_canvas_save(TARGET_T.p->g); plutovg_canvas_translate(TARGET_T.p->g, (float)r, (float)r); draw_target(TARGET_T.p->g, K); plutovg_canvas_restore(TARGET_T.p->g);
  }
  if (!S.have_target) { thing_put(&TARGET_T, false, 0, 0); return; }
  double x, y;
  map_xy(S.target_lat, S.target_lon, &x, &y);
  TARGET_T.clip = MAPBOX;
  thing_put(&TARGET_T, true, x - r, y - r);
}
void set_target(bool on, double lat, double lon) {
  S.have_target = on; S.target_lat = lat; S.target_lon = lon;
  target_moved(); parts(true);
}
