// Aircraft round the airport (ADS-B, /api/adsb). The rules are the page's (static/adsb.js): between two reports an aircraft
// glides along its track at its speed; a new report is blended in. Information only, not for avoiding traffic.
#include "ui.h"
Board STATUS;

// The silhouettes of static/adsb_icons.js and adsb.js: P filled path, L line path, R box (x y w h corner), S the same as a
// line, D the same dark, C circle. In a square of 64 x 64, nose up. test/test_window.py compares them.
static const struct { const char *name, *parts; } SHAPES[] = {
  {"helicopter", "P M0,-15 C-5,-15 -6,-7 -4,1 L-1.5,8 L-1.5,14 L-7,14 L-7,17 L7,17 L7,14 L1.5,14 L1.5,8 L4,1 C6,-7 5,-15 0,-15 Z|L M-15,-12 L15,10 M15,-12 L-15,10|C 0 -1 2"},
  {"light", "P M0,-15 Q3,-15 3,-10 L3,-4 L16,-3 L16,1 L3,2 L2,11 L8,13 L8,16 L0,14 L-8,16 L-8,13 L-2,11 L-3,2 L-16,1 L-16,-3 L-3,-4 L-3,-10 Q-3,-15 0,-15 Z"},
  {"twin_prop", "P M0,-17 L3,-12 L3,-4 L7,-4 L7,-11 L10,-11 L11,-4 L18,-2 L18,2 L11,2 L10,7 L7,7 L7,2 L3,3 L2,12 L9,15 L9,18 L0,16 L-9,18 L-9,15 L-2,12 L-3,3 L-7,2 L-7,7 L-10,7 L-11,2 L-18,2 L-18,-2 L-11,-4 L-10,-11 L-7,-11 L-7,-4 L-3,-4 L-3,-12 Z"},
  {"small_jet", "P M0,-20 Q4,-20 4,-8 L4,-3 L15,8 L15,11 L4,6 L2,14 L8,18 L8,21 L0,18 L-8,21 L-8,18 L-2,14 L-4,6 L-15,11 L-15,8 L-4,-3 L-4,-8 Q-4,-20 0,-20 Z"},
  {"airliner", "P M0,-22 Q5,-22 5,-9 L5,-3 L19,9 L19,13 L5,7 L3,16 L10,21 L10,24 L0,21 L-10,24 L-10,21 L-3,16 L-5,7 L-19,13 L-19,9 L-5,-3 L-5,-9 Q-5,-22 0,-22 Z|R -11 1 4 8 2|R 7 1 4 8 2"},
  {"heavy", "P M0,-25 Q6,-25 6,-10 L6,-4 L24,10 L24,14 L6,8 L4,18 L13,25 L13,28 L0,25 L-13,28 L-13,25 L-4,18 L-6,8 L-24,14 L-24,10 L-6,-4 L-6,-10 Q-6,-25 0,-25 Z|R -13 1 5 10 2|R 8 1 5 10 2"},
  {"four_prop", "R -23 -6 46 6 1.5|R -18.5 -11 4 10 2|R -11 -11 4 10 2|R 7 -11 4 10 2|R 14.5 -11 4 10 2|P M0,-21 Q3.5,-21 3.5,-14 L3.5,13 L10,16 L10,19 L0,17.5 L-10,19 L-10,16 L-3.5,13 L-3.5,-14 Q-3.5,-21 0,-21 Z"},
  {"quad_jet", "P M0,-27 Q6,-27 6,-11 L6,-5 L26,10 L26,14 L6,8 L4,19 L13,26 L13,29 L0,26 L-13,29 L-13,26 L-4,19 L-6,8 L-26,14 L-26,10 L-6,-5 L-6,-11 Q-6,-27 0,-27 Z|R -14.5 0 4 8 2|R 10.5 0 4 8 2|R -21.5 5.5 4 8 2|R 17.5 5.5 4 8 2"},
  {"glider", "P M0,-14 Q1.6,-14 1.6,-9 L1.6,-3 L28,-2 L28,0.5 L1.6,1.5 L1,14 L6,15 L6,17 L0,16.5 L-6,17 L-6,15 L-1,14 L-1.6,1.5 L-28,0.5 L-28,-2 L-1.6,-3 L-1.6,-9 Q-1.6,-14 0,-14 Z"},
  {"balloon", "C 0 -3 11|L M-4,6 L-2.5,11 M4,6 L2.5,11|R -3.5 11 7 5 1"},
  {"drone", "L M-10,-10 L10,10 M10,-10 L-10,10|C -11 -11 4.5|C 11 -11 4.5|C -11 11 4.5|C 11 11 4.5|R -4.5 -5.5 9 11 2.5"},
  {"ground_vehicle", "R -5.5 -10 11 20 2.5|D -4 -6 8 3.5 1"},
  {"unknown", "P M-8,-11 L0,-3 L8,-11 L11,-8 L3,0 L11,8 L8,11 L0,3 L-8,11 L-11,8 L-3,0 L-11,-8 Z"},
  {"plane", "P M 0,-14 L 2,-11 L 2,-4 L 12,3 L 12,6 L 2,2 L 2,9 L 6,12 L 6,14 L 0,11 L -6,14 L -6,12 L -2,9 L -2,2 L -12,6 L -12,3 L -2,-4 L -2,-11 Z"},
  {"diamond", "P M0,-12 L9,0 L0,12 L-9,0 Z"},
  {"triangle", "P M0,-12 L10,10 L0,5 L-10,10 Z"},
  {"radar", "S -5 -5 10 10 0|C 0 0 2"},
  {"target", "L M-11,-5 V-11 H-5 M5,-11 H11 V-5 M11,5 V11 H5 M-5,11 H-11 V5|P M0,-7 L5,6 L0,3 L-5,6 Z"},
};
static void shape(plutovg_canvas_t *g, const char *type, u32 colour, u32 edge, double edge_wide) {
  const char *s = NULL;
  for (int i = 0; i < countof(SHAPES); i++) if (!strcmp(SHAPES[i].name, type) || (!s && !strcmp(SHAPES[i].name, "plane"))) s = SHAPES[i].parts;
  plutovg_canvas_set_line_join(g, PLUTOVG_LINE_JOIN_ROUND); plutovg_canvas_set_line_cap(g, PLUTOVG_LINE_CAP_ROUND);
  while (*s) {
    size_t n = strcspn(s, "|");
    bool thin = *s == 'L' || *s == 'S';
    plutovg_canvas_new_path(g);
    if (*s == 'P' || *s == 'L') { plutovg_path_t *p = plutovg_path_create(); plutovg_path_parse(p, s + 2, (int)n - 2); plutovg_canvas_add_path(g, p); plutovg_path_destroy(p); }
    else {
      float v[5] = {0};
      char *t = (char *)s + 1;
      for (int i = 0; i < (*s == 'C' ? 3 : 5); i++) v[i] = strtof(t, &t);
      if (*s == 'C') plutovg_canvas_circle(g, v[0], v[1], v[2]); else plutovg_canvas_round_rect(g, v[0], v[1], v[2], v[3], v[4], v[4]);
    }
    if (!thin) { ink(g, *s == 'D' ? 0x665414 : colour, 1); plutovg_canvas_fill_preserve(g); }
    if (thin || edge_wide > 0) { ink(g, thin ? colour : edge, 1); plutovg_canvas_set_line_width(g, thin ? 2.4f : (float)edge_wide); plutovg_canvas_stroke(g); }
    s += n + (s[n] == '|');
  }
}

// ---- settings: config.ini [adsb], sent with every answer
static struct {
  bool glide, rotate, bearing, altitude, bold, outline, edge; char style[24], label[8];
  double size, scale, opacity, stale_opacity, font, lead, smoothing, rate, high, edge_wide, refresh, radius;
  u32 colour, label_colour, label_edge, edge_colour;
} A;
static bool yes(const J *s, const char *k, const char *other) {
  const char *v = jstr(s, k, other);
  return !SDL_strcasecmp(v, "yes") || !SDL_strcasecmp(v, "true") || !SDL_strcasecmp(v, "on") || !strcmp(v, "1");
}
static double number(const J *s, const char *k, double other) {
  const char *v = jstr(s, k, ""); char *end;
  double n = strtod(v, &end);
  return end == v || !isfinite(n) ? jnum(s, k, other) : n;
}
static u32 colour(const J *s, const char *k, u32 other) {
  const char *v = jstr(s, k, ""); char *end;
  if (*v != '#' || strlen(v) != 7) return other;
  u32 c = (u32)strtoul(v + 1, &end, 16);
  return *end ? other : c;
}

// ---- the aircraft
typedef struct {
  char id[24], type[24]; double lat, lon, track, speed, alt, age, stale_in, expire_in; bool ground, baro, fresh;
  double at;                           // when that was asked: the ages count from there
  double fix_lat, fix_lon, fix_at;     // what is left of the last correction; fix_at NONE: nothing
  bool moving; double px, py;
  char key[200]; Thing t, lead;
} Plane;
static Plane *planes[512]; static int n;
static bool active, live, here;        // here: this uavmap has aircraft at all
static double due, moved_at, next_move, centre[2] = {NONE, NONE};
static bool waiting, again; static char state = 'b', place_name[24], TELL[1400];

static void ahead(double lat, double lon, double track, double m, double *la, double *lo) {   // m metres on along the track
  double d = m / EARTH_M, t = track * PI / 180, a = lat * PI / 180;
  double b = asin(sin(a) * cos(d) + cos(a) * sin(d) * cos(t));
  *lo = fmod((lon * PI / 180 + atan2(sin(t) * sin(d) * cos(a), cos(d) - sin(a) * sin(b))) * 180 / PI + 540, 360) - 180;
  *la = b * 180 / PI;
}
static bool predict(const Plane *p, double now, double *la, double *lo) {   // false: it stays where it was reported
  double age = p->age / 1000 + now - p->at;
  *la = p->lat; *lo = p->lon;
  if (!live || !A.glide || !(p->speed > 0) || !known(p->track) || !isfinite(age)) return false;
  ahead(p->lat, p->lon, p->track, p->speed * fmax(0, age), la, lo);
  return true;
}
static bool position(Plane *p, double now, double *la, double *lo) {   // where it is drawn: the glide and what is left of the correction
  bool m = predict(p, now, la, lo);
  if (!m || !known(p->fix_at)) return m;
  double s = (now - p->fix_at) * 1000 / A.smoothing;
  if (!(A.smoothing > 0) || s >= 1) { p->fix_at = NONE; return m; }
  double w = 1 - s * s * (3 - 2 * s);
  *la += p->fix_lat * w; *lo += p->fix_lon * w;
  return m;
}
static void drop(int i) {
  Plane *p = planes[i];
  thing_put(&p->t, false, 0, 0); thing_put(&p->lead, false, 0, 0);
  if (p->t.p) pic_free(p->t.p);
  if (p->lead.p) pic_free(p->lead.p);
  free(p); planes[i] = planes[--n];
}

static void picture(Plane *p, double turn, const char *bearing_, const char *alt) {
  char key[200];
  snprintf(key, sizeof key, "%s|%g|%s|%s|%g|%g|%g|%x %x %x %x|%g|%s|%d%d%d", p->type, turn, bearing_, alt, K, A.size, A.font, A.colour, A.label_colour, A.label_edge, A.edge_colour, A.edge_wide, A.label, A.bold, A.outline, A.edge);
  if (!strcmp(key, p->key)) return;
  memcpy(p->key, key, sizeof key);
  const char *lines[2]; int k = 0;
  if (*bearing_) lines[k++] = bearing_;
  if (*alt) lines[k++] = alt;
  bool atc = !strcmp(A.label, "atc"), glass = !strcmp(A.label, "glass"), boxed = !strcmp(A.label, "boxed");
  Font f = atc ? A.bold ? MONOB : MONO : A.bold ? SANSB : SANS;
  double size = p->px, tall = A.font * 1.15, pad_x = glass ? 6 : boxed ? 6 : 1, pad_y = glass || boxed ? 4 : 1, wide = 0;
  Page d = {NULL, K, 0, 0};
  for (int i = 0; i < k; i++) wide = fmax(wide, pwide(&d, f, (float)A.font, lines[i]));
  double r = size * .75 + 1, w = fmax(2 * r, wide + 2 * pad_x + 2), foot = k ? size / 2 + 3 + k * tall + 2 * pad_y : r;   // the wings may turn out of their square
  int W_ = 2 * (int)ceil(w * K / 2), H = (int)ceil((r + fmax(r, foot)) * K);
  if (!pic_fit(&p->t.p, W_, H)) pic_clear(p->t.p, NULL, 0);
  d.p = p->t.p;
  plutovg_canvas_t *g = d.p->g;
  plutovg_canvas_save(g); plutovg_canvas_translate(g, W_ / 2.f, (float)(r * K)); plutovg_canvas_rotate(g, (float)(turn * PI / 180));
  plutovg_canvas_scale(g, (float)(size / 64 * K), (float)(size / 64 * K));
  shape(g, p->type, A.colour, A.edge_colour, A.edge ? A.edge_wide : 0);
  plutovg_canvas_restore(g);
  double mid = W_ / 2. / K, top = r + size / 2 + 3;
  if (k && (glass || boxed)) pround(&d, mid - wide / 2 - pad_x, top, wide + 2 * pad_x, k * tall + 2 * pad_y, glass ? 5 : 3, glass ? 0x14191e : 0x0f1419, glass ? .65 : .85, 0xffffff, boxed ? .18 : 0);
  for (int i = 0; i < k; i++) {
    double x = atc ? mid - wide / 2 : mid, y = top + (glass || boxed ? pad_y : 0) + tall * i + A.font * .93;
    if (A.outline) for (int e = 0; e < 4; e++) ptext(&d, f, (float)A.font, x + (e & 1 ? 1 : -1), y + (e & 2 ? 1 : -1), A.label_edge, atc ? LEFT : MIDDLE, lines[i]);
    ptext(&d, f, (float)A.font, x, y, A.label_colour, atc ? LEFT : MIDDLE, lines[i]);
  }
  p->py = r;
  thing_new(&p->t);
}
static void lead_picture(Plane *p) {   // a small diamond: where it is about now, ahead of the reports
  int r = (int)ceil(8 * K);
  if (p->lead.p && p->lead.p->w == 2 * r) return;
  pic_fit(&p->lead.p, 2 * r, 2 * r);
  plutovg_canvas_t *g = p->lead.p->g;
  plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)r, (float)r); plutovg_canvas_rotate(g, (float)(PI / 4)); plutovg_canvas_scale(g, (float)K, (float)K);
  plutovg_canvas_new_path(g); plutovg_canvas_rect(g, -4.5f, -4.5f, 9, 9); ink(g, 0x15222a, 1); plutovg_canvas_set_line_width(g, 1); plutovg_canvas_stroke(g);
  plutovg_canvas_new_path(g); plutovg_canvas_rect(g, -3, -3, 6, 6); ink(g, 0x63e7ff, 1); plutovg_canvas_set_line_width(g, 2); plutovg_canvas_stroke(g);
  plutovg_canvas_restore(g);
}
static void put_all(double now) {      // every aircraft at its place now
  double fastest = 0, dt = now - moved_at;
  for (int i = 0; i < n; i++) {
    Plane *p = planes[i];
    double el = (now - p->at) * 1000, la, lo, x, y;
    bool fresh = p->fresh;
    if (live) { if (el >= p->expire_in) { drop(i--); continue; } if (el >= p->stale_in) fresh = false; }
    p->moving = position(p, now, &la, &lo);
    map_xy(la, lo, &x, &y);
    double see = A.opacity * (fresh ? 1 : A.stale_opacity);
    if (see <= 0 || x < MAPBOX.x - 100 * K || x > MAPBOX.x + MAPBOX.w + 100 * K || y < MAPBOX.y - 150 * K || y > MAPBOX.y + MAPBOX.h + 100 * K) { thing_put(&p->t, false, 0, 0); thing_put(&p->lead, false, 0, 0); continue; }
    char b[16] = "", alt[24] = "";
    if (A.bearing && U.any && known(U.lat)) snprintf(b, sizeof b, "%03d°", (int)floor(bearing(U.lat, U.lon, la, lo) + .5) % 360);
    if (A.altitude) { if (p->ground) snprintf(alt, sizeof alt, "GND"); else snprintf(alt, sizeof alt, "%s%.0f", p->baro ? "~" : "", floor((known(p->alt) ? p->alt : 0) + .5)); }
    picture(p, A.rotate && known(p->track) ? p->track : 0, b, alt);
    p->t.sub = true; p->t.clip = MAPBOX;
    int o = maxi(1, (int)lround(256 * see));
    if (p->t.opacity != o) { p->t.opacity = p->lead.opacity = o; stain(p->t.was); }
    double ox = p->t.x, oy = p->t.y; bool on = p->t.on;
    thing_put(&p->t, true, x - p->t.p->w / 2., y - p->py * K);
    if (on && dt > 0 && dt < 2 && p->moving) fastest = fmax(fastest, hypot(p->t.x - ox, p->t.y - oy) / dt);
    if (V.zoom >= 17 && live && fresh && !p->ground && A.lead > 0 && p->speed > 0 && known(p->track)) {
      ahead(la, lo, p->track, p->speed * A.lead / 1000, &la, &lo);
      map_xy(la, lo, &x, &y); lead_picture(p);
      p->lead.sub = true; p->lead.clip = MAPBOX;
      thing_put(&p->lead, true, x - p->lead.p->w / 2., y - p->lead.p->h / 2.);
    } else thing_put(&p->lead, false, 0, 0);
    // again when the fastest one has moved an eighth of a pixel: no eye sees less, and most of the time that is not every picture
    if (p->moving && !fastest) fastest = p->speed * K / map_pixel_m(la);
  }
  moved_at = now;
  double least = 1 / (A.rate > 0 ? clampd(A.rate, 1, 240) : 60);
  next_move = fastest > 0 ? now + clampd(.125 / fastest, least, .5) : 0;
}

// ---- the small box: status, airport, radius, A
static void status_draw(void) {
  static char was[1600]; char key[1600];
  snprintf(key, sizeof key, "%d%d%d%d%c%d|%s|%g|%d|%d|%g|%s", S.side, active, live, A.glide, state, PILL == PILL_IDLE, place_name, A.radius, n, STATUS.hot, K, TELL);
  bool on = active && here;
  if (!strcmp(key, was) && STATUS.t.on == on) return;
  memcpy(was, key, sizeof was);
  bool new_ = STATUS.t.on != on;
  if (!on) { thing_put(&STATUS.t, false, 0, 0); left_place(); return; }
  Page d = {NULL, K, 0, 0}; char r[40];
  if (live) snprintf(r, sizeof r, "· %g k", A.radius); else snprintf(r, sizeof r, "· %d", n);
  double a = pwide(&d, SANS, 11, place_name), b = pwide(&d, SANS, 11, r), w = 20 + a + 5 + b + 5 + (live ? 22 : 3);
  bool over = hot(&STATUS, A_ADSB_FIT, 0), over_a = hot(&STATUS, A_ADSB_GLIDE, 0);
  board_start(&STATUS, w, 26, &d);
  pround(&d, 0, 0, w, 26, 4, LIGHT ? 0xffffff : 0x14191e, .92, LIGHT ? 0xcccccc : 0x444444, 1);
  pround(&d, 7, 9, 8, 8, 4, state == 'o' ? 0x4caf50 : state == 'w' ? 0xffcf00 : 0xef5350, 1, 0, 0);
  ptext(&d, SANS, 11, 20, 17, T.ink, LEFT, place_name);
  if (over && known(centre[0])) prect(&d, 20, 19, a, 1, T.ink, 1);
  ptext(&d, SANS, 11, 25 + a, 17, T.ink, LEFT, r);
  board_zone(&STATUS, 0, 0, w, 26, A_ADSB_FIT, 0, TELL);
  if (live) {
    u32 c = A.glide ? LIGHT ? 0xb26a00 : 0xffcf00 : LIGHT ? 0x9e9e9e : 0x8a8a8a;
    pround(&d, w - 22, 4, 18, 18, 3, LIGHT ? 0xeeeeee : over_a ? 0x3a3a3a : 0x2c2c2c, 1, c, 1);
    ptext(&d, SANSB, 11, w - 13, 17, c, MIDDLE, "A");
    board_zone(&STATUS, w - 22, 4, 18, 18, A_ADSB_GLIDE, 0, TELL);
  }
  double x = MAPBOX.x + ((PILL == PILL_IDLE ? 10 : 102) + (S.side ? 0 : 38)) * K, y = MAPBOX.y + 12 * K;
  STATUS.t.clip = MAPBOX;
  if (STATUS.t.on && STATUS.t.x == floor(x + .5) && STATUS.t.y == floor(y + .5)) thing_new(&STATUS.t); else thing_put(&STATUS.t, true, x, y);
  if (new_) left_place();
}
static void tell_state(const J *j) {   // what the box says when the mouse is on it
  Str o = {0};
  const J *air = jget(j, "airport"), *h = jget(j, "hidden"); const char *code = jstr(air, "code", ""), *st = jstr(j, "status", "");
  if (!live) { state = !strcmp(st, "fresh") ? 'o' : !strcmp(st, "stale") ? 'w' : 'b'; snprintf(place_name, sizeof place_name, "DEMO"); snprintf(TELL, sizeof TELL, "Fictional aircraft: %d shown.\nInformation only, not for avoiding traffic.", n); return; }
  state = !strcmp(st, "connected") ? 'o' : !strcmp(st, "waiting") || !strcmp(st, "rate_limited") ? 'w' : 'b';
  if (*code) snprintf(place_name, sizeof place_name, "%s", code); else if (known(centre[0])) snprintf(place_name, sizeof place_name, "%.2f, %.2f", centre[0], centre[1]); else snprintf(place_name, sizeof place_name, "?");
  if (!strcmp(st, "unknown_airport")) add(&o, "Unknown airport code %s: set config.ini [adsb] airport.\n", code);
  else for (const J *k = jget(j, "sources") ? jget(j, "sources")->kids : NULL; k; k = k->next) {   // a line per network
    const char *v = k->str ? k->str : "";
    add(&o, "%s: %s", k->key, !strcmp(v, "connected") ? "connected" : !strcmp(v, "rate_limited") ? "limiting requests" : !strcmp(v, "unavailable") ? "no data" : !strcmp(v, "refused") ? "refused (403)" : "waiting");
    double ms = jnum(jget(j, "answer_ms"), k->key, -1); const J *c = jget(jget(j, "source_counts"), k->key); const char *note = jstr(jget(j, "source_notes"), k->key, ""), *gap = " (";
    #define SAY(...) do { add(&o, "%s", gap); add(&o, __VA_ARGS__); gap = ", "; } while (0)
    if (!strcmp(v, "connected") && ms >= 0) SAY("answer %.1f s", ms / 1000);
    if (c && c->type == '{') { SAY("%.0f aircraft", jnum(c, "shown", 0)); if (jnum(c, "only", 0) > 0) SAY("%.0f only here", jnum(c, "only", 0)); }
    if (*note) SAY("%s", note);
    add(&o, "%s\n", *gap == ',' ? ")" : "");
  }
  const char *name = jstr(air, "name", "");
  add(&o, "%s%s%s%s, within %g km.\n%d aircraft shown", place_name, *name ? " (" : "", name, *name ? ")" : "", A.radius, n);
  static const char *const why[4][2] = {{"ground", "on the ground"}, {"altitude", "too high"}, {"distance", "too far"}, {"old", "with an old position"}};
  const char *gap = " · hidden: ";
  for (int i = 0; i < 4; i++) if (jnum(h, why[i][0], 0) > 0) { add(&o, "%s%.0f %s", gap, jnum(h, why[i][0], 0), why[i][1]); gap = ", "; }
  add(&o, ".\nInformation only, not for avoiding traffic.\nClick the airport to fit the area. A: aircraft glide between updates (%s).", A.glide ? "on" : "off");
  snprintf(TELL, sizeof TELL, "%s", o.s ? o.s : ""); free(o.s);
}

// ---- what uavmap says
static double asked_at;
static void aircraft_seen(const J *j) {
  const J *s = jget(j, "settings");
  bool demo = !strcmp(jstr(j, "source", ""), "simulation") && jbool(j, "demo", false), was = active, had = here;
  live = jbool(j, "live", false) || !strcmp(jstr(j, "source", ""), "adsb.fi");
  here = live || demo; active = here && jbool(j, "active", false);
  A.glide = yes(s, "animate_aircraft", "yes"); A.rotate = yes(s, "rotate_icons", "yes"); A.bearing = yes(s, "show_bearing", "yes"); A.altitude = yes(s, "show_altitude", "yes");
  A.bold = yes(s, "label_bold", "yes"); A.outline = yes(s, "label_outline", "yes"); A.edge = yes(s, "icon_outline", "yes");
  snprintf(A.style, sizeof A.style, "%s", jstr(s, "icon_style", "auto")); snprintf(A.label, sizeof A.label, "%.7s", jstr(s, "label_style", "plain"));
  A.size = number(s, "icon_size_px", 24); A.scale = number(s, "icon_scale", 1); A.font = clampd(number(s, "label_font_size_px", 12), 8, 24);
  A.opacity = clampd(number(s, "icon_opacity", 1), 0, 1); A.stale_opacity = clampd(number(s, "stale_icon_opacity", .35), 0, 1);
  A.lead = fmax(0, number(s, "aircraft_position_lead_ms", 330)); A.smoothing = clampd(number(s, "smoothing_ms", 1000), 0, 5000); A.rate = number(s, "aircraft_icon_rate", 0);
  A.high = number(s, "max_altitude_m", 3000); A.edge_wide = clampd(number(s, "icon_outline_width", 1.3), 0, 4); A.refresh = number(s, "refresh_ms", 1000); A.radius = number(s, "display_radius_km", 10);
  A.colour = colour(s, "icon_color", 0xffcf68); A.label_colour = colour(s, "label_color", 0xffcf68); A.label_edge = colour(s, "label_outline_color", 0); A.edge_colour = colour(s, "icon_outline_color", 0x665414);
  const J *c = jget(j, "center"), *list = jget(j, "aircraft"); const char *st = jstr(j, "status", "");
  centre[0] = centre[1] = NONE;
  if (c && c->kids && c->kids->next) { centre[0] = c->kids->num; centre[1] = c->kids->next->num; }
  bool stay[512] = {0}; double now = now_s();
  if (active && (live || !strcmp(st, "fresh") || !strcmp(st, "stale"))) for (const J *a = list ? list->kids : NULL; a; a = a->next) {
    Plane p = {.lat = jnum(a, "lat", NONE), .lon = jnum(a, "lon", NONE), .track = jnum(a, "track", NONE), .speed = jnum(a, "speed_mps", NONE), .alt = jnum(a, "altitude_m", NONE), .age = jnum(a, "age_ms", NONE),
      .stale_in = jnum(a, "stale_in_ms", INFINITY), .expire_in = jnum(a, "expire_in_ms", INFINITY), .ground = jbool(a, "on_ground", false), .baro = !strcmp(jstr(a, "altitude_source", ""), "baro"), .at = asked_at, .fix_at = NONE};
    const char *q = live ? jstr(a, "quality", "") : st;
    p.fresh = !strcmp(q, "fresh");
    if ((!p.fresh && strcmp(q, "stale")) || !known(p.lat) || !known(p.lon) || p.alt > A.high) continue;
    snprintf(p.id, sizeof p.id, "%s", jstr(a, "id", ""));
    snprintf(p.type, sizeof p.type, "%s", !strcmp(A.style, "auto") ? jstr(a, "icon_type", "unknown") : A.style);
    char k[40]; snprintf(k, sizeof k, "%s_size_px", p.type);
    p.px = clampd(number(s, k, A.size) * A.scale, 8, 128);
    int i = 0;
    while (i < n && strcmp(planes[i]->id, p.id)) i++;
    if (i == countof(planes)) continue;
    if (i == n) { planes[n] = need(sizeof p); planes[n++][0] = p; }
    else {
      Plane *o = planes[i];
      bool same = o->lat == p.lat && o->lon == p.lon && (o->track == p.track || (!known(o->track) && !known(p.track))) && (o->speed == p.speed || (!known(o->speed) && !known(p.speed)));
      double la, lo, ta, to;
      if (same) { p.stale_in += (o->at - p.at) * -1000; p.expire_in += (o->at - p.at) * -1000; p.at = o->at; p.age = o->age; p.fix_at = o->fix_at; p.fix_lat = o->fix_lat; p.fix_lon = o->fix_lon; }   // the same report keeps its first time
      else if (position(o, now, &la, &lo) && predict(&p, now, &ta, &to) && A.smoothing > 0) {   // a new one: from where it is drawn now
        double off = metres_between(la, lo, ta, to);
        if (off > .01 && off < 1000) { p.fix_lat = la - ta; p.fix_lon = fmod(lo - to + 540, 360) - 180; p.fix_at = now; }   // farther: a real jump
      }
      p.t = o->t; p.lead = o->lead; p.py = o->py; memcpy(p.key, o->key, sizeof p.key);
      *o = p;
    }
    stay[i] = true;
  }
  for (int i = n - 1; i >= 0; i--) if (!stay[i]) drop(i);   // from the end: the one that takes its place was looked at
  tell_state(j);
  put_all(now); status_draw();
  if (was != active || had != here) ui_chrome();
}
static void answered(Reply r, J *j, void *with) {
  (void)with;
  waiting = false;
  double now = now_s();
  if (r.status == 200 && j) { aircraft_seen(j); due = asked_at + fmax(active ? .25 : 2, fmin(60, A.refresh / 1000)); if (!here) due = now + 30; }
  else { while (n) drop(n - 1); due = now + 1; status_draw(); }
}
static void switched(Reply r, J *j, void *with) {
  (void)with;
  if (r.status != 200) { say_to(BANNER, sizeof BANNER, "Aircraft on/off not saved: %s", jstr(j, "error", "uavmap does not answer")); BANNER_COL = 0xb71c1c; side_again(); }
  due = 0;
}
void aircraft_start(void) { due = now_s() + .3; }
void aircraft_tick(void) {
  double now = now_s();
  if (!waiting && now >= due) { waiting = true; asked_at = now; ask("GET", "/api/adsb", NULL, answered, NULL); }
  if (n && (again || (next_move && now >= next_move))) { again = false; put_all(now); }
  status_draw();
}
double aircraft_wake(void) { return !waiting && (!next_move || due < next_move || !n) ? due : n ? next_move : 0; }
void aircraft_draw(Box c) { for (int i = 0; i < n; i++) thing_draw(&planes[i]->t, c); for (int i = 0; i < n; i++) thing_draw(&planes[i]->lead, c); }
void aircraft_moved(void) { put_all(now_s()); status_draw(); }
void aircraft_origin(void) { if (A.bearing && n && !next_move) again = true; }   // while one moves the labels are looked at anyway
bool aircraft_on(void) { return active; }
void aircraft_fit(void) {              // the airport: its area on the map
  if (!live || !known(centre[0])) return;
  double up = fmax(1, A.radius * 1000) / 111320, side = up / cos(centre[0] * PI / 180), pt[2][2] = {{centre[0] - up, centre[1] - side}, {centre[0] + up, centre[1] + side}};
  map_fit(pt, 2, 24, 24, 24, 24, 16); map_seen();
}
void aircraft_glide(void) {            // glide or jump: config.ini [adsb] animate_aircraft
  A.glide = !A.glide;
  ask("POST", "/api/adsb", A.glide ? "{\"animate\":true}" : "{\"animate\":false}", switched, NULL);
  put_all(now_s()); status_draw();
}
void aircraft_ask(void) {              // on and off, for every page and window; off = uavmap asks nobody
  if (here) ask("POST", "/api/adsb", active ? "{\"enabled\":false}" : "{\"enabled\":true}", switched, NULL);
}
