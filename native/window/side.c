// The left panel: the page's (static/index.html), section by section, in the same order and with the same words. What
// is changed here goes there too, and the other way round. Building data: data.c; its parts: form.c.
#include "ui.h"
Board SIDE;
static int records_from; static bool stale; static double scroll, content;     // how far down it is, how long it is; page pixels
static double live_y; static int live_rows;           // where the box with the clearance is, for side_live()
static double vid_y;                                  // the Video receiver button, for its window
#define FOOT 51
#define LINE_ (LIGHT ? 0xcccccc : 0x333333)
#define PAPER_ (LIGHT ? 0xffffff : 0x181818)

void side_again(void) { stale = true; }
double side_vid_y(void) { return vid_y; }

// ---- fields and menus: what they show and what a choice does
static const char *const MODES[] = {"auto", "rel", "asl"}, *const FROM[] = {"usb", "udp", "replay"}, *const RULES[] = {"FIRST_ARM", "EACH_ARM"},
  *const SHOWS[] = {"city, openbuildings", "openbuildings", "city", "all"};
static const int SIZES[] = {0, 100, 125, 150, 175, 200, 250, 300};
static int which(const char *s, const char *const *of, int n) { for (int i = 0; i < n; i++) if (!strcmp(s, of[i])) return i; return -1; }
int select_of(int id, const char **name, int *n) {     // the names of a menu, and which one is chosen (-1: none)
  static char many[20][24];
  #define NAMES(...) do { static const char *const q[] = {__VA_ARGS__}; *n = countof(q); memcpy(name, q, sizeof q); } while (0)
  if (id >= F_VID) return vid_select_of(id, name, n);
  if (id >= F_DATA) return data_select_of(id, name, n);
  if (id >= F_WP) return edit_select_of(name, n);
  switch (id) {
    case F_MISSION: *n = M ? mini(M->missions, countof(many)) : 0; for (int i = 0; i < *n; i++) name[i] = say_to(many[i], sizeof *many, "Mission %d of %d", i + 1, M->missions); return M ? M->mission - 1 : -1;
    case F_SAVED: { int at = 0; name[0] = SAVEDS ? "choose…" : "none yet"; *n = 1; for (int i = 0; i < SAVEDS && *n < OPTIONS; i++) { if (!strcmp(SAVED[i].id, SAVED_OPEN)) at = *n; name[(*n)++] = SAVED[i].name; } return at; }
    case F_HEIGHTS: NAMES("Auto (as in the file)", "Relative to home", "Above sea level (ASL)"); return which(S.alt_mode, MODES, 3);
    case F_BUILDINGS: NAMES("City data (Open Buildings outside)", "Open Buildings only", "Highest of both"); return ST.has_city ? (int)S.src : 1;
    case F_RADIO: *n = countof(RADIOS); for (int i = 0; i < *n; i++) name[i] = RADIOS[i].name; return S.radio;
    case F_PRESET: NAMES("Automatic", "Custom"); return !strcmp(S.preset, "CUSTOM");
    case F_FROM: NAMES("Radio over USB", "Radio over WiFi (UDP)", "Replay a recording"); return which(ST.source, FROM, 3);
    case F_RULE: NAMES("first arm (INAV default)", "every arm"); return which(TS.rule, RULES, 2);
    case F_SHOWS: NAMES("city data, Open Buildings outside", "Open Buildings only", "city data only", "both, on top of each other"); return which(ST.layers, SHOWS, 4);
    case F_SIZE: NAMES("As the screen", "100 %", "125 %", "150 %", "175 %", "200 %", "250 %", "300 %"); for (int i = 0; i < countof(SIZES); i++) if (fabs(S.size * 100 - SIZES[i]) < 1) return i; return -1;
  }
  *n = 0; return -1;
}
void select_done(int id, int k) {
  if (id >= F_VID) { vid_select_done(id, k); return; }
  if (id >= F_DATA) { data_select_done(id, k); return; }
  if (id >= F_WP) { edit_select_done(k); return; }
  char t[80];
  switch (id) {
    case F_MISSION: act(A_SEGMENT, k + 1); break;
    case F_SAVED: if (k > 0) act(A_SAVED, k - 1); break;
    case F_HEIGHTS: snprintf(S.alt_mode, sizeof S.alt_mode, "%s", MODES[k]); settings_changed(true); estimate_ask(); ui_list(); break;
    case F_BUILDINGS: S.src = (Source)k; settings_changed(true); break;
    case F_RADIO: S.radio = k; settings_changed(true); break;
    case F_PRESET: act(A_PRESET, k); break;
    case F_FROM: act(A_SOURCE, k); break;
    case F_RULE: if (*TS.rule) { snprintf(TS.rule, sizeof TS.rule, "%s", RULES[k]); source_send(); } break;
    case F_SHOWS: snprintf(ST.layers, sizeof ST.layers, "%s", SHOWS[k]); ask("POST", "/api/map_layers", say_to(t, sizeof t, "{\"building_layers\":\"%s\"}", SHOWS[k]), app_soon, NULL); break;
    case F_SIZE: act(A_SIZE, SIZES[k]); break;
  }
  side_again();
}
bool field_number(int id) { return id == F_HOME || id == F_MARGIN || id == F_RECHECK || id == F_UDP || id == F_MWP || id == F_PERFLOOR || (id >= F_WP && id < F_DATA) || (id >= F_VID && vid_number(id)); }
double field_range(int id, double *lo, double *hi, double *step) {   // -> what an empty one starts from
  *lo = 0; *hi = 1e6; *step = 1;
  if (id >= F_VID) return vid_range(id, lo, hi);
  if (id >= F_WP && id < F_DATA) return edit_range(id, lo, hi, step);
  switch (id) {
    case F_HOME: *lo = -500; *hi = 9000; return M && known(M->home) ? floor(M->home + .5) : known(edit_ground()) ? floor(edit_ground() + .5) : 0;
    case F_MARGIN: *hi = 500; return 0;
    case F_RECHECK: *hi = 600; return 0;
    case F_UDP: case F_MWP: *lo = 1; *hi = 65535; return 0;
    case F_PERFLOOR: *lo = 1; *hi = 10; *step = .5; return 3;
  }
  return 0;
}
void field_says(int id, char *b, size_t n) {
  *b = 0;
  if (id >= F_VID) { vid_says(id, b, n); return; }
  if (id >= F_DATA) { data_says(id, b, n); return; }
  if (id >= F_WP) { edit_says(id, b, n); return; }
  switch (id) {
    case F_HOME: if (known(S.home_alt)) snprintf(b, n, "%.7g", S.home_alt); break;
    case F_MARGIN: snprintf(b, n, "%g", S.margin); break;
    case F_RECHECK: snprintf(b, n, "%g", ST.recheck); break;
    case F_USB: snprintf(b, n, "%s", TS.dev); break;
    case F_UDP: snprintf(b, n, "%d", TS.port); break;
    case F_MWP: snprintf(b, n, "%d", TS.mwp_port); break;
  }
}
static bool number_in(const char *s, double *v) { char t[60], *e; snprintf(t, sizeof t, "%s", s); for (char *q = t; *q; q++) if (*q == ',') *q = '.'; *v = strtod(t, &e); while (*e == ' ') e++; return e != t && !*e && isfinite(*v); }
void field_typed(int id, const char *s, bool done) {   // done: Enter, or the keyboard goes elsewhere
  double v, lo, hi, step; char t[80];
  if (id >= F_VID) { vid_typed(id, s, done); return; }
  if (id >= F_DATA) { data_typed(id, s, done); return; }
  if (id >= F_WP) { edit_typed(id, s, done); return; }
  bool ok = number_in(s, &v);
  field_range(id, &lo, &hi, &step);
  if (id == F_HOME) {                  // these two count while they are typed, as on the page
    double h = ok ? clampd(v, lo, hi) : NONE;
    if (!ok && *s && !done) return;
    if (known(h) != known(S.home_alt) || (known(h) && h != S.home_alt)) { S.home_alt = h; settings_changed(true); }
    if (done) estimate_ask();
    return;
  }
  if (id == F_MARGIN) { double m = ok ? clampd(v, 0, 500) : 0; if ((ok || done) && m != S.margin) { S.margin = m; settings_changed(true); } return; }
  if (!done) return;
  if (id == F_USB) { snprintf(TS.dev, sizeof TS.dev, "%s", s); source_send(); return; }
  if (!ok || v < lo || v > hi) return;   // refused: it shows the one before
  if (id == F_RECHECK) { ST.recheck = v; ask("POST", "/api/recheck_delay", say_to(t, sizeof t, "{\"seconds\":%g}", v), NULL, NULL); }
  if (id == F_UDP) { TS.port = (int)v; source_send(); }
  if (id == F_MWP) { TS.mwp_port = (int)v; source_send(); }
}

// ---- the sections
static void row_select(Form *f, const char *label, int id, bool off, const char *tip) { form_label(f, label); form_select(f, f->x + 108, f->w - 108, id, off, tip); f->y += f->tall + f->gap; }
static void row_field(Form *f, const char *label, int id, double w, const char *hint, const char *unit, bool off, const char *tip) {
  form_label(f, label); form_field(f, f->x + 108, w, id, hint, off, tip);
  if (unit) form_words(f, f->x + 108 + w + 4, T.ink, unit);
  f->y += f->tall + f->gap;
}
static void row_check(Form *f, int act, int arg, bool on, const char *label, const char *tip) { double t = f->tall; f->tall = 16; form_check(f, f->x, act, arg, on, false, label, tip); f->y += 16 + f->gap; f->tall = t; }
static void mission_body(Form *f) {
  if (!f->dry) {   // the browser's file chooser
    pround(&f->d, f->x, f->y, f->w, 27, 3, LIGHT ? 0xffffff : 0x1e1e1e, 1, LIGHT ? 0xb0b0b0 : 0x555555, 1);
    bool lit = f->ha == A_OPEN;
    pround(&f->d, f->x + 3, f->y + 3, 87, 21, 3, LIGHT ? (lit ? 0xe0e0e0 : 0xefefef) : lit ? 0x7a7a7a : 0x6b6b6b, 1, LIGHT ? 0x9e9e9e : 0x6b6b6b, 1);
    ptext(&f->d, SANS, 13, f->x + 46.5, f->y + 18, LIGHT ? 0x111111 : 0xffffff, MIDDLE, "Choose File");
    char t[200]; snprintf(t, sizeof t, "%s", *NAME ? NAME : "No file chosen"); shorten(&f->d, SANS, 13, t, sizeof t, f->w - 102); ptext(&f->d, SANS, 13, f->x + 95, f->y + 18, T.ink, LEFT, t);
    board_zone(f->b, f->x, f->y, f->w, 27, A_OPEN, 0, "Open a .mission file: it is checked by itself. You can also drop one on the window");
  }
  f->y += 27 + f->gap;
  if (M && M->missions > 1) row_select(f, "Which one", F_MISSION, false, "This file holds several missions (INAV: each ends with flag 165). One is checked at a time.");
  double b = pwide(&f->d, SANS, 13.3f, "Clear all") + 18;
  form_label(f, "Saved"); form_select(f, f->x + 108, f->w - 108 - b - 6, F_SAVED, false, "Missions checked before: they open offline");
  form_button_at(f, f->x + f->w - b, f->y + 1, b, 22, "Clear all", A_CLEAR, 0, false, "Remove all saved missions and their line of sight results from this computer");
  f->y += f->tall + f->gap;
  if (*CLEAR_SAYS) form_note(f, 11, T.ink, CLEAR_SAYS);
}
static void home_body(Form *f) {
  char t[300];
  form_note(f, 13, T.ink, home_says(t, sizeof t));
  form_button(f, PICKING ? "Click the map…" : "Set home on map", A_HOME_PICK, 0, false, NULL); form_button(f, "Reset", A_HOME_RESET, 0, false, "Back to the mission file home, or WP1"); form_buttons_end(f);
  row_check(f, A_FOLLOW, 0, S.follow, "Follow UAV home (arm point)", "Home moves to the place where the UAV arms");
  double g = M ? M->home : edit_ground();
  if (known(g)) snprintf(t, sizeof t, "%.0f", floor(g + .5)); else snprintf(t, sizeof t, M || edit_new() ? "?" : "");
  row_field(f, "Home m ASL", F_HOME, 70, t, NULL, false, "Height of the ground station above sea level. Empty = the ground at home");
  row_select(f, "WP heights", F_HEIGHTS, false, "How the waypoint heights in the mission file are read. Auto: as the file says (the P3 flag of each waypoint)");
}
static void check_body(Form *f) {
  row_field(f, "Margin", F_MARGIN, 70, NULL, "m", false, "Less than this above a building or the ground = CAUTION. It also has to cover the error of the GPS height (15 m in a real flight)");
  row_select(f, "Buildings", F_BUILDINGS, !ST.has_city, "Which building data the check uses");
  row_select(f, "Radio", F_RADIO, false, "Your radio, for the line of sight");
  row_select(f, "Precision", F_PRESET, false, "Automatic: a ray every 2 m on the whole route, whatever its length (fewer where nothing can get in the way: adaptive rays), and 5 m steps along each ray. Only a check too big for the work limit gets rays further apart, and the line below says so. Custom uses config.ini [custom_preset]. The time depends on this computer and on how many buildings are near the route: see the estimate below.");
  row_field(f, "Re-check", F_RECHECK, 58, NULL, "s after an edit", false, "After you move, add or change a waypoint, the route check and the line of sight run again this many seconds after your last change (0 = at once). Saved in config.ini [waypoints] recheck_delay_s");
  bool now = calc_offered(); double tall = now ? 22 : 16, was = f->tall;
  f->tall = tall;
  form_check(f, f->x, A_LOS, 0, S.los, false, "Line of sight", "Line of sight from home along the route (rays). Off = route check only, faster (config.ini [performance] line_of_sight)");
  if (now) { double b = pwide(&f->d, SANS, 13.3f, "Calculate now") + 18; form_button_at(f, f->x + f->w - b, f->y, b, 22, "Calculate now", A_CALC, 0, false, "Work out the line of sight for this mission now"); }
  f->tall = was; f->y += tall + f->gap;
  double gap = f->gap;
  for (int i = 0; i < countof(ESTIMATE); i++) if (*ESTIMATE[i]) { f->gap = i + 1 < countof(ESTIMATE) && *ESTIMATE[i + 1] ? 0 : gap; form_note(f, 12, i == 2 ? T.bad : i ? T.caution : T.soft, ESTIMATE[i]); }
  f->gap = gap;
  form_note(f, 12, T.soft, ST.ground_says);
}
static void records(Form *f) {         // the recorded flights: a list of four rows, the wheel moves it
  int n = maxi(1, RECORDSS), at = -1; records_from = maxi(0, mini(records_from, n - 4));
  double h = 4 * 18 + 6;
  if (!f->dry) {
    pround(&f->d, f->x, f->y, f->w, h, 3, LIGHT ? 0xffffff : 0x1e1e1e, 1, LIGHT ? 0xb0b0b0 : 0x555555, 1);
    for (int i = 0; i < RECORDSS; i++) if (!strcmp(RECORDS[i].id, ST.recording)) at = i;
    for (int i = records_from; i < n && i < records_from + 4; i++) {
      double y = f->y + 3 + 18 * (i - records_from); char t[200];
      if (i == at) prect(&f->d, f->x + 2, y, f->w - 4, 18, LIGHT ? 0x9fd8d1 : 0x1f6f67, 1); else if (f->ha == A_RECORDING && f->hg == i) prect(&f->d, f->x + 2, y, f->w - 4, 18, LIGHT ? 0xf0f0f0 : 0x2f2f2f, 1);
      snprintf(t, sizeof t, "%s", RECORDSS ? RECORDS[i].name : "no recorded flights yet"); shorten(&f->d, SANS, 13, t, sizeof t, f->w - 20); ptext(&f->d, SANS, 13, f->x + 6, y + 13.5, T.ink, LEFT, t);
      if (RECORDSS) board_zone(f->b, f->x + 2, y, f->w - 4, 18, A_RECORDING, i, NULL);
    }
    if (n > 4) { double all = h - 6, bar = fmax(14, all * 4 / n); pround(&f->d, f->x + f->w - 7, f->y + 3 + (all - bar) * records_from / (n - 4), 4, bar, 2, 0x888888, 1, 0, 0); }
  }
  f->y += h + f->gap;
}
static void telemetry_body(Form *f) {
  bool demo = !strcmp(U.source, "demo"), replay = !strcmp(ST.source, "replay"); char t[80];
  row_select(f, "From", F_FROM, demo, NULL);
  if (replay) records(f);
  if (!strcmp(ST.source, "usb")) row_field(f, "USB device", F_USB, f->w - 108, NULL, NULL, demo, NULL);
  if (!strcmp(ST.source, "udp")) row_field(f, "UDP port", F_UDP, 70, NULL, NULL, demo, NULL);
  row_select(f, "Home is set at", F_RULE, demo, "Which arming sets home, as INAV's inav_reset_home: the first one after power-on (the default), or every one");
  if (!replay) {
    double w = form_check(f, f->x, A_MWP, 0, TS.mwp, demo, "Also send to mwp, UDP port", NULL);
    form_field(f, f->x + w + 7, 58, F_MWP, NULL, demo, NULL);
    f->y += f->tall; form_note(f, 12, T.soft, say_to(t, sizeof t, "start mwp with: mwp -d udp://:%d -a --no-poll", TS.mwp_port));
  }
  form_note(f, 12, T.soft, ST.answered ? ST.state : "uavmap does not answer");
  form_button(f, "Flight panel window ↗", A_PANEL_WINDOW, 0, false, "The flight panel in its own window, for a second screen");
  form_button(f, "Video receiver…", A_VID, 0, false, "FPV video: channel, quality, colour and the other receiver settings (config.ini [video])");
  if (!f->dry) vid_y = f->y;
  form_button(f, "Load demo flight", A_DEMO, 0, false, "Replays a recorded flight of a demo mission over Palermo (Buenos Aires) through the telemetry panel. Telemetry switches to Replay; choose your radio again when done.");
  form_buttons_end(f);
}
static void map_body(Form *f) {
  row_select(f, "Map shows", F_SHOWS, false, "Saved in config.ini [map] building_layers");
  if (!f->dry) {                       // the switch
    double w = 41 + pwide(&f->d, SANS, 13.3f, "Downloaded areas on the map") + 13, y = f->y; bool on = ST.show_areas, lit = f->ha == A_SHOW_AREAS;
    pround(&f->d, f->x, y, w, 24, 12, on ? (LIGHT ? 0xe0f2f1 : 0x183b37) : LIGHT ? (lit ? 0xe0e0e0 : 0xeeeeee) : lit ? 0x3a3a3a : 0x2c2c2c, 1, on ? 0x26a69a : LIGHT ? 0xb0b0b0 : 0x555555, 1);
    pround(&f->d, f->x + 6, y + 4, 28, 16, 8, on ? 0x26a69a : LIGHT ? 0x9e9e9e : 0x555555, 1, 0, 0); pround(&f->d, f->x + (on ? 20 : 8), y + 6, 12, 12, 6, on ? 0xffffff : 0xbdbdbd, 1, 0, 0);
    ptext(&f->d, SANS, 13.3f, f->x + 42, y + 16.8, T.ink, LEFT, "Downloaded areas on the map");
    board_zone(f->b, f->x, y, w, 24, A_SHOW_AREAS, 0, "Draw the downloaded areas on the map (saved in config.ini [map] show_areas)");
  }
  f->y += 24 + f->gap;
  row_check(f, A_SCOPE, 0, S.scope, "Approach scope near waypoints", "The zoomed view in the next-waypoint card, within 50 m of the waypoint");
  row_check(f, A_COORDS, 0, S.coords, "GPS coordinates at the mouse", "A click on the map copies them");
  row_check(f, A_COMPARE, 0, S.compare, "Open Buildings on the graph", "Grey dashed line, for comparison");
  if (!f->dry) prect(&f->d, f->x, f->y, f->w, 1, LINE_, 1);   // this window's own: the browser has them in its menu
  f->y += 1 + f->gap;
  row_check(f, A_GRAPH, 0, S.graph, "Height graph", "The graph under the map"); row_check(f, A_FULL, 0, S.full, "Full screen (F11)", NULL);
  row_select(f, "Size", F_SIZE, false, "How big everything in this window is");
}
static void config_body(Form *f) {
  form_editor(f, CFG_ROW * CFG_ROWS + 6);
  form_button(f, "Save", A_CFG_SAVE, 0, !CFG.s, "Write config.ini: the app uses most settings at once"); form_button(f, "Reload", A_CFG_LOAD, 0, false, "Show config.ini as it is on disk now");
  form_buttons_end(f);
  if (!strncmp(CFG_SAYS, "not ", 4)) form_note(f, 11, T.bad, CFG_SAYS);   // the whole reason: beside the name there is no room for it
}
static void box_(Form *f, u32 fill, Font k, const char *s) {   // a coloured box with a result
  static char row[14][200];
  int n = wrap(&f->d, k, 13, s, f->w - 16, row, countof(row));
  pround(&f->d, f->x, f->y, f->w, 16 * n + 16, 4, fill, 1, 0, 0);
  for (int i = 0; i < n; i++) ptext(&f->d, k, 13, f->x + 8, f->y + 20.5 + 16 * i, 0xffffff, LEFT, row[i]);
  f->y += 16 * n + 16 + 6;
}
static void arrow(Form *f, double x, double y, bool open, double r, u32 c) {
  plutovg_canvas_t *g = f->d.p->g;
  plutovg_canvas_new_path(g);
  if (open) { plutovg_canvas_move_to(g, (float)((x - 1) * K), (float)((y - r * .7) * K)); plutovg_canvas_line_to(g, (float)((x - 1 + 2 * r) * K), (float)((y - r * .7) * K)); plutovg_canvas_line_to(g, (float)((x - 1 + r) * K), (float)((y + r * .8) * K)); }
  else { plutovg_canvas_move_to(g, (float)(x * K), (float)((y - r) * K)); plutovg_canvas_line_to(g, (float)((x + 1.5 * r) * K), (float)(y * K)); plutovg_canvas_line_to(g, (float)(x * K), (float)((y + r) * K)); }
  ink(g, c, 1); plutovg_canvas_fill(g);
}
static void section(Form *f, int bit, const char *title, const char *hint, bool always, void (*body)(Form *)) {
  bool open = S.open >> bit & 1; double high = 30, y = f->y;
  if (open) { Form g = *f; g.dry = true; g.x = f->x + 9; g.w = f->w - 18; g.y = g.bx = 0; body(&g); high += 2 + g.y - g.gap + 10; }
  pround(&f->d, f->x, y, f->w, high, 6, LIGHT ? 0xf3f5f6 : 0x202528, 1, LIGHT ? 0xd5dbde : 0x2f373b, 1);
  if (f->ha == A_SECTION && f->hg == bit) pround(&f->d, f->x + 1, y + 1, f->w - 2, 28, 5, LIGHT ? 0xe6ebed : 0x2a3135, 1, 0, 0);
  arrow(f, f->x + 9, y + 15, open, 4, LIGHT ? 0x607d8b : 0x90a4ae);
  ptext(&f->d, SANSB, 13, f->x + 22, y + 19.7, LIGHT ? 0x111111 : 0xffffff, LEFT, title);
  if (hint && *hint && (!open || always)) {
    char t[300]; double from = 22 + pwide(&f->d, SANSB, 13, title) + 7;
    snprintf(t, sizeof t, "%s", hint); t[strcspn(t, "\n")] = 0; shorten(&f->d, SANS, 12, t, sizeof t, f->w - from - 9); ptext(&f->d, SANS, 12, f->x + f->w - 9, y + 19.5, T.soft, RIGHT, t);
  }
  board_zone(f->b, f->x, y, f->w, 30, A_SECTION, bit, NULL);
  if (open) { Form g = *f; g.x = f->x + 9; g.w = f->w - 18; g.y = y + 32; g.bx = 0; body(&g); }
  f->y = y + high + 6;
}
static void live_box(Form *f) { live_y = f->y; box_(f, LIVE_COL, SANSB, LIVE); live_rows = (int)lround((f->y - live_y - 22) / 16); }
static void draw(void) {
  if (empty(SIDEBOX)) { SIDE.zones = 0; thing_put(&SIDE.t, false, 0, 0); return; }
  double w = SIDEBOX.w / K, h = SIDEBOX.h / K; char t[300];
  Form f = form_on(&SIDE, w, h, 24, 6);
  pic_clear(SIDE.t.p, NULL, 0xff000000 | PAPER_);
  f.x = 10; f.w = w - 21; f.y = 8 - scroll;
  // the top: name, version, hide
  ptext(&f.d, SANSB, 15, f.x, f.y + 20.5, LIGHT ? 0x111111 : 0xffffff, LEFT, "uavmap"); ptext(&f.d, SANS, 11, f.x + pwide(&f.d, SANSB, 15, "uavmap") + 8, f.y + 20, T.soft, LEFT, ST.version);
  double hx = f.x + f.w - 30;
  pround(&f.d, hx, f.y, 30, 30, 4, LIGHT ? (f.ha == A_SIDE ? 0xf0f0f0 : 0xffffff) : f.ha == A_SIDE ? 0x3a3a3a : 0x2c2c2c, 1, LIGHT ? 0x90a4ae : 0x555555, 1);
  plutovg_canvas_t *g = f.d.p->g; plutovg_canvas_new_path(g); plutovg_canvas_move_to(g, (float)((hx + 21) * K), (float)((f.y + 8) * K)); plutovg_canvas_line_to(g, (float)((hx + 21) * K), (float)((f.y + 22) * K)); plutovg_canvas_line_to(g, (float)((hx + 8.5) * K), (float)((f.y + 15) * K)); ink(g, T.ink, 1); plutovg_canvas_fill(g);
  board_zone(&SIDE, hx, f.y, 30, 30, A_SIDE, 0, "Hide panel");
  f.y += 36;
  if (ST.fake) box_(&f, 0x6a1b9a, SANSB, "FAKE OBSTACLE HEIGHTS: testing only");
  if (*ST.ee) box_(&f, 0x8d4b00, SANS, say_to(t, sizeof t, "New missions can't be analyzed. %s", ST.ee));
  section(&f, 0, "Mission", NULL, false, mission_body);
  if (*BANNER) box_(&f, BANNER_COL, SANSB, BANNER);
  live_box(&f);
  if (SHOWN) {
    bool open = S.open >> 1 & 1;
    arrow(&f, f.x + 3, f.y + 7, open, 3.6, T.soft); ptext(&f.d, SANS, 12, f.x + 14, f.y + 11.5, T.soft, LEFT, "Details of the check");
    board_zone(&SIDE, f.x, f.y - 2, f.w, 18, A_SECTION, 1, NULL);
    f.y += open ? 18 : 16;
    if (open) { Form q = f; q.x += 2; q.w -= 4; q.gap = 3; details(&q); f.y = q.y; }
    f.y += 6;
  }
  char home[300]; snprintf(home, sizeof home, "%s", home_says(t, sizeof t)); section(&f, 2, "Home and heights", strncmp(home, "Home: ", 6) ? home : home + 6, false, home_body);
  section(&f, 3, "Route check", say_to(t, sizeof t, "margin %g m · %s", S.margin, RADIOS[S.radio].name), false, check_body);
  section(&f, 4, "Telemetry", ST.answered ? ST.state : "uavmap does not answer", false, telemetry_body);
  section(&f, 5, "Map and graph", NULL, false, map_body);
  section(&f, 6, "Building data", data_hint(), false, data_body);
  section(&f, 7, "All settings (config.ini)", CFG_SAYS, true, config_body);
  ptext(&f.d, SANS, 11, f.x + 2, f.y + 11, T.soft, LEFT, "Planning aid only, not collision avoidance."); f.y += 16;
  content = f.y + scroll + 4;
  double y = h - FOOT; bool lit = f.ha == A_SAVE;    // always there, at the foot
  for (int i = 0; i < SIDE.zones; i++) { Box *z = &SIDE.zone[i].b; int foot = (int)(y * K); if (z->y + z->h > foot) z->h = maxi(0, foot - z->y); }
  prect(&f.d, 0, y, w, FOOT, PAPER_, 1); prect(&f.d, 0, y, w, 1, LINE_, 1);
  pround(&f.d, f.x, y + 9, f.w, 32, 4, lit ? 0x4dd0b6 : 0x26c6a6, 1, 0, 0); ptext(&f.d, SANSB, 13, w / 2, y + 29.7, 0x0b1f1b, MIDDLE, "Save mission");
  board_zone(&SIDE, f.x, y + 9, f.w, 32, A_SAVE, 0, "Save the mission as an INAV / mwp .mission file (altitudes: config.ini [waypoints])");
  double seen = h - FOOT;
  if (content > seen + 1) { double all = seen - 4, bar = fmax(30, all * seen / content), at = 2 + (all - bar) * clampd(scroll / (content - seen), 0, 1); pround(&f.d, w - 8, at, 6, bar, 3, f.ha == A_SIDE_SCROLL ? 0x9e9e9e : 0x6b6b6b, 1, 0, 0); board_zone(&SIDE, w - 10, 0, 10, seen, A_SIDE_SCROLL, 0, NULL); }
  prect(&f.d, w - 1, 0, 1, h, LINE_, 1);
}
void side_scroll_to(double y) { double most = fmax(0, content - (SIDEBOX.h / K - FOOT)), was = scroll; scroll = clampd(y, 0, most); if (scroll != was) side_again(); }
double side_scrolled(void) { return scroll; }
double side_scroll_by(double pixels) { double seen = SIDEBOX.h / K - FOOT, all = seen - 4, bar = fmax(30, all * seen / fmax(content, 1)); return pixels / K * (content - seen) / fmax(1, all - bar); }   // the bar was pulled
void side_flush(void) {
  if (!stale || !SCREEN) return;
  stale = false;
  draw();
  if (!empty(SIDEBOX)) {
    double most = fmax(0, content - (SIDEBOX.h / K - FOOT));
    if (scroll > most) { scroll = most; draw(); }   // it became shorter
    SIDE.t.x = SIDEBOX.x; SIDE.t.y = SIDEBOX.y;
    if (board_settle(&SIDE)) draw();
    thing_put(&SIDE.t, true, SIDEBOX.x, SIDEBOX.y); thing_new(&SIDE.t);
  }
  stale = false;
  if (MENU_OPEN) ui_menu_again();
}
void side_live(void) {                 // only the box with the clearance, several times a second in flight
  static char was[300]; static u32 col;
  if (!strcmp(was, LIVE) && col == LIVE_COL) return;
  memcpy(was, LIVE, sizeof was); col = LIVE_COL;
  if (stale || empty(SIDEBOX) || !SIDE.t.p) { side_again(); return; }
  Form f = {.b = &SIDE, .d = {SIDE.t.p, K, 0, 0}, .x = 10, .w = SIDEBOX.w / K - 21, .y = live_y};
  static char row[14][200];
  if (wrap(&f.d, SANSB, 13, LIVE, f.w - 16, row, countof(row)) != live_rows) { side_again(); return; }
  double h = 16 * live_rows + 16, foot = SIDEBOX.h / K - FOOT;
  if (live_y + h <= 0 || live_y >= foot) return;
  if (live_y + h > foot) { side_again(); return; }   // half under the button at the foot
  prect(&f.d, f.x, live_y, f.w, h, PAPER_, 1); live_box(&f);
  stain(box(SIDEBOX.x + (int)(f.x * K), (int)floor(live_y * K), (int)ceil(f.w * K) + 1, (int)ceil(h * K) + 2));
}
bool side_wheel(int x, int y, double by) {
  const Zone *z = board_zone_at(&SIDE, x, y);
  if (board_hit(&SIDE, x, y) < 0) return false;
  if (z && z->act == A_FIELD && z->arg == F_CFG) { CFG.top += by < 0 ? 3 : -3; side_again(); return true; }
  if (z && z->act == A_RECORDING && RECORDSS > 4) { records_from += by < 0 ? 1 : -1; side_again(); return true; }
  side_scroll_to(scroll - by * 60); SIDE.hot = -1;
  return true;
}
