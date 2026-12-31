// The video receiver's settings (config.ini [video]): the window beside the left panel, opened with "Video receiver…".
// The page's: static/video_settings.js, the same fields in the same order. Saved with Save, used at the receiver's next
// start; only the Stats box changes at once.
#include "ui.h"
Board VIDPOP;
enum { HEAD, NUM, TICK, CHOICE, TEXT };
typedef struct { const char *key, *label; int kind; const char *const *value, *const *name; int n; double lo, hi; const char *tip; } Field;
#define LIST_(...) (const char *const[]){__VA_ARGS__}
static const Field FIELD[] = {
  {NULL, "Receiver", HEAD},
  {"channel_mhz", "Channel (MHz)", NUM, .lo = 4900, .hi = 6100, .tip = "The frequency of the drone's video transmitter: 5865 = band A channel 1"},
  {"quality", "Quality", CHOICE, LIST_("max", "full", "low", "lowest", "sound"), LIST_("40 MS/s (sharpest, USB 3)", "20 MS/s", "10 MS/s (half the CPU)", "5 MS/s (black and white, least CPU)", "Sound only (no picture)"), 5,
    .tip = "MS/s = million samples a second: how finely the card samples the signal. More = a sharper picture and more CPU. 40: only on USB 3, kp_live goes back to 20 if it cannot keep up. 5: black and white only, may give a black screen. Sound only: the sound of the drone's video transmitter and no picture at all, for about the CPU of 10 MS/s"},
  {"colour", "Colour", TICK, .tip = "Off = black and white: less CPU, a quarter of the data"},
  {"comb_filter", "Colour stripe filter", TICK, .tip = "Removes false colours on small text and crawling dots on edges (comb filter). In colour: a lot of CPU"},
  {"light_decoder", "Fast decoder", TICK, .tip = "Less CPU, but the picture breaks up sooner when the signal is weak (KP_LITE)"},
  {"dc_repair", "Level fix", TICK, .tip = "Keeps the picture brightness steady (DC repair). Off = less CPU, a slightly worse picture"},
  {"antennas", "Antennas", CHOICE, LIST_("1", "2"), LIST_("1", "2 combined"), 2, .tip = "Both antennas of the card combined: a steadier picture, more CPU"},
  {"sound", "Sound", TICK, .tip = "Plays the sound of the drone's video transmitter (one with a microphone) on this computer's speakers. Only at 20 or 40 MS/s (Quality), a little more CPU. The terminal says whether the transmitter sends any. Louder or quieter: the computer's own volume"},
  {NULL, "Picture", HEAD},
  {"picture_size", "Resolution", TEXT, .tip = "PAL 720x576, NTSC 720x484 (as the camera sends it)"},
  {"picture_every", "Receiver FPS", CHOICE, LIST_("1", "2", "3", "4", "5", "6", "7", "8", "9", "10"), NULL, 10,
    .tip = "Pictures a second kp_live sends to uavmap. kp_live still decodes them all; the ones left out are never copied, sent or drawn, so fewer = less CPU for uavmap. Shown for the camera (PAL 50, NTSC 60 a second)"},
  {"max_fps", "Panel FPS limit", NUM, .lo = 1, .hi = 60, .tip = "The most pictures a second uavmap passes on to the panel (a newer one replaces one not yet shown). Above the Receiver FPS it changes nothing"},
  {"page_size", "Size", CHOICE, LIST_("half", "full"), LIST_("half (less CPU)", "full (sharper)"), 2, .tip = "Size of the picture in the panel. half: a quarter of the data and of the work, enough for the panel. full: sharper in a big window"},
  {"stats", "Stats box", TICK, .tip = "In the video window, top left: FPS (pictures a second), LAT (delay in the receiver), CPU (how busy the demodulator is) and DROP (data thrown away since the start: USB / decoder)"},
  {NULL, "Program", HEAD},
  {"enabled", "Camera button", CHOICE, LIST_("auto", "yes", "no"), LIST_("when kp_live is found", "always", "never"), 3, .tip = "The camera button at the top of the flight panel"},
  {"kepyur_folder", "Kepyur folder", TEXT, .tip = "kp_live runs in this folder"},
  {"program", "Program", TEXT, .tip = "kp_live, inside the Kepyur folder or a full path. Windows: the kp_live that comes with uavmap is used when this one is not there"},
  {"extra_options", "Extra options", TEXT, .tip = "More kp_live options, as in a terminal (like --gain 15)"},
  {"switch_usb3", "Force USB 3", TICK, .tip = "Before starting, switch the card to USB 3 if it came up on USB 2 (Linux; on Windows kp_live does it)"},
  {"raw_io", "Fast USB reads", TICK, .tip = "Windows: kp_live.exe reads the card with WinUSB RAW_IO (may take less CPU; not yet tried with the card)"},
};
#define FIELDS countof(FIELD)
static const char *const PICTURE[] = {"colour", "comb_filter", "light_decoder", "dc_repair", "sound", "Picture", "picture_size", "picture_every", "max_fps", "page_size", "stats"};   // with Quality = Sound only these do not count: not shown
static char val[FIELDS][500], state[1000], msg[500]; static bool open_, stale, filled, running, windows, msg_bad; static int look;     // look: 0 plain, 1 runs, 2 wrong
static double scroll, content;
void vid_again(void) { stale = true; }
static int place_of(const char *key) { for (int i = 0; i < FIELDS; i++) if (FIELD[i].key && !strcmp(FIELD[i].key, key)) return i; return 0; }
static bool counts(const Field *f) {
  if (strcmp(val[place_of("quality")], "sound")) return true;
  for (int i = 0; i < countof(PICTURE); i++) if (!strcmp(f->key ? f->key : f->label, PICTURE[i])) return false;
  return true;
}
static int camera_fps(void) { const char *s = val[place_of("picture_size")]; return strstr(s, "x484") || strstr(s, "x480") ? 60 : 50; }

void vid_state(const J *j) {           // /api/video: also comes every second
  char was[1000]; memcpy(was, state, sizeof was); int look_was = look; bool run_was = running;
  const J *s = jget(j, "settings"), *w = jget(j, "warnings"); const char *err = jstr(j, "error", ""), *old = jstr(j, "old", ""), *setup = jstr(j, "setup", "");
  bool found = jbool(j, "found", false);
  if (!open_) return;
  running = jbool(j, "running", false); windows = jbool(j, "windows", false);
  if (!filled && s) {                  // only when it opens: typing is never written over
    filled = true;
    for (int i = 0; i < FIELDS; i++) if (FIELD[i].key) { const J *v = jget(s, FIELD[i].key); if (!v) continue; if (v->type == 'n') snprintf(val[i], sizeof val[i], "%.7g", v->num); else snprintf(val[i], sizeof val[i], "%s", v->type == 't' ? "yes" : v->type == 'f' ? "no" : v->str ? v->str : ""); }
    vid_again();
  }
  const char *sound = jstr(j, "sound", "");   // what is heard and how late it is
  if (jbool(j, "starting", false)) snprintf(state, sizeof state, "Starting…");
  else if (running && jbool(j, "sound_only", false)) snprintf(state, sizeof state, *sound ? "Running · %s" : "Running: only the sound", sound);
  else if (running) snprintf(state, sizeof state, "Running: %g FPS%s%s%s", jnum(j, "fps", 0), *sound ? " · " : "", sound, jnum(j, "watchers", 0) > 0 ? "" : " (no panel showing it)");
  else if (*err) snprintf(state, sizeof state, "%s", err); else if (found) snprintf(state, sizeof state, "Stopped");
  else snprintf(state, sizeof state, "kp_live not found: %s%s%s", jstr(j, "program", ""), *setup ? "\nTo set it up, in the app folder: " : "", setup);
  if (*old && found) snprintf(state + strlen(state), sizeof state - strlen(state), "\n%s", old);
  look = running && !*old ? 1 : *err || !found || *old ? 2 : 0;
  if (jcount(w)) { Str t = {0}; for (const J *k = w->kids; k; k = k->next) add(&t, "%s%s", t.n ? "\n" : "", jstr(k, NULL, "")); if (strcmp(msg, t.s)) { snprintf(msg, sizeof msg, "%s", t.s); msg_bad = true; vid_again(); } free(t.s); }
  if (strcmp(was, state) || look != look_was || running != run_was) vid_again();
}
static void says(bool bad, const char *t) { snprintf(msg, sizeof msg, "%s", t); msg_bad = bad; vid_again(); }
static void here(Reply r, J *j, void *with) {
  if (j && jget(j, "available")) { video_status(j); vid_state(j); }
  if (r.status != 200) { says(true, jstr(j, "error", "uavmap does not answer")); return; }
  int what = (int)(intptr_t)with;
  if (what == A_VID_RESTART && running) { ask("POST", "/api/video", "{\"on\":false}", here, (void *)-1); return; }
  if (what == -1) { ask("POST", "/api/video", "{\"on\":true}", here, (void *)-2); return; }
  if (what == -2) says(false, "Saved, receiver started again");
  if (what == A_VID_SAVE || what == A_VID_RESTART) says(false, running ? "Saved: used at the next start" : "Saved");
  if (what == A_VID_TICK) says(false, VIDEO.stats ? "Stats box on" : "Stats box off");
  app_soon(r, j, NULL);
}
static void save(int what) {
  Str s = {0}; bool first = true;
  add(&s, "{\"settings\":{");
  for (int i = 0; i < FIELDS; i++) {
    const Field *f = FIELD + i;
    if (!f->key || (what == A_VID_TICK && strcmp(f->key, "stats"))) continue;
    add(&s, "%s\"%s\":", first ? "" : ",", f->key); first = false;
    if (f->kind == TICK) add(&s, "%s", !strcmp(val[i], "yes") ? "true" : "false");
    else if (f->kind == NUM || !strcmp(f->key, "antennas") || !strcmp(f->key, "picture_every")) add(&s, "%.7g", atof(val[i]));
    else add_json(&s, val[i]);
  }
  add(&s, "}}"); says(false, ""); ask("POST", "/api/video", s.s, here, (void *)(intptr_t)what); free(s.s);
}
static void shut(void) { open_ = false; if (FOCUS >= F_VID) form_leave(); thing_put(&VIDPOP.t, false, 0, 0); VIDPOP.hot = -1; }
void vid_toggle(void) {
  if (open_) { shut(); return; }
  open_ = true; filled = false; *msg = *state = 0; scroll = 0; VIDPOP.hot = -1;
  ask("GET", "/api/video", NULL, here, NULL); vid_again();
}
void vid_act(int a, int i) {
  switch (a) {
    case A_VID: vid_toggle(); break;
    case A_VID_TICK: snprintf(val[i], sizeof val[i], "%s", !strcmp(val[i], "yes") ? "no" : "yes"); if (!strcmp(FIELD[i].key, "stats")) save(A_VID_TICK); break;
    case A_VID_SAVE: case A_VID_RESTART: save(a); break;
    case A_VID_RUN: says(false, ""); ask("POST", "/api/video", running ? "{\"on\":false}" : "{\"on\":true}", here, NULL); break;
  }
  vid_again();
}
int vid_select_of(int id, const char **name, int *n) {
  static char rate[10][30]; const Field *f = FIELD + (id - F_VID); int at = -1;
  for (int i = 0; i < f->n; i++) {
    if (f->name) name[i] = f->name[i]; else { double c = camera_fps(); if (!i) snprintf(rate[0], sizeof *rate, "%g (every frame)", c); else snprintf(rate[i], sizeof *rate, "%g (1 of %d)", floor(c / (i + 1) * 10 + .5) / 10, i + 1); name[i] = rate[i]; }
    if (!strcmp(f->value[i], val[id - F_VID])) at = i;
  }
  *n = f->n; return at;
}
void vid_select_done(int id, int k) { snprintf(val[id - F_VID], sizeof *val, "%s", FIELD[id - F_VID].value[k]); vid_again(); }
bool vid_number(int id) { return id - F_VID < FIELDS && FIELD[id - F_VID].kind == NUM; }
double vid_range(int id, double *lo, double *hi) { *lo = FIELD[id - F_VID].lo; *hi = FIELD[id - F_VID].hi; return *lo; }
void vid_says(int id, char *b, size_t n) { snprintf(b, n, "%s", val[id - F_VID]); }
void vid_typed(int id, const char *s, bool done) { (void)done; snprintf(val[id - F_VID], sizeof *val, "%s", s); vid_again(); }

static const char *explain(int i) {    // the pictures' way, with the values of now
  static char t[2][600]; const Field *f = FIELD + i;
  if (!f->key || (strcmp(f->key, "picture_every") && strcmp(f->key, "max_fps"))) return f->tip;
  double cam = camera_fps(), kept = cam / fmax(1, atof(val[place_of("picture_every")])), most = atof(val[place_of("max_fps")]); int k = f->kind == NUM;
  if (most <= 0) most = kept;
  snprintf(t[k], sizeof *t, "%s\n\nNow: camera %g, kp_live sends %g, the panel shows %g frames a second.", f->tip, cam, floor(kept * 10 + .5) / 10, floor(fmin(kept, most) * 10 + .5) / 10);
  return t[k];
}
static double body(Form *f) {          // -> its height
  static char row[12][200]; double x0 = f->x, w0 = f->w, top = f->y;
  if (!f->dry) ptext(&f->d, SANSB, 13, x0, f->y + 14, T.ink, LEFT, "Video receiver");
  form_button_at(f, x0 + w0 - 25, f->y, 25, 20, "✕", A_VID, 0, false, "Close (Esc)");
  f->y += 24;
  int n = wrap(&f->d, SANS, 13, *state ? state : "…", w0 - 12, row, countof(row));
  if (!f->dry) {
    pround(&f->d, x0, f->y, w0, 15 * n + 7, 3, look == 1 ? (LIGHT ? 0xa5d6a7 : 0x1b5e20) : look == 2 ? (LIGHT ? 0xffcc80 : 0x8d4b00) : LIGHT ? 0xcfd8dc : 0x37474f, 1, 0, 0);
    for (int i = 0; i < n; i++) ptext(&f->d, SANS, 13, x0 + 6, f->y + 14.5 + 15 * i, T.ink, LEFT, row[i]);
  }
  f->y += 15 * n + 7 + 4;
  double lw = 118, x = x0 + lw + 8, w = w0 - lw - 8;
  for (int i = 0; i < FIELDS; i++) {
    const Field *q = FIELD + i; int id = F_VID + i;
    if (!counts(q)) continue;
    if (q->key && !strcmp(q->key, windows ? "switch_usb3" : "raw_io")) continue;
    if (q->kind == HEAD) { f->y += 5; if (!f->dry) { ptext(&f->d, SANSB, 13, x0, f->y + 13, T.ink, LEFT, q->label); prect(&f->d, x0, f->y + 17, w0, 1, 0x455a64, 1); } f->y += 21; continue; }
    const char *tip = explain(i);
    form_words(f, x0, LIGHT ? 0x455a64 : 0xb0bec5, q->label);
    if (!f->dry) board_zone(f->b, x0, f->y, lw, f->tall, A_VID_TIP, i, tip);
    if (q->kind == TICK) form_check(f, x, A_VID_TICK, i, !strcmp(val[i], "yes"), false, NULL, tip);
    else if (q->kind == CHOICE) form_select(f, x, w, id, false, tip); else form_field(f, x, w, id, NULL, false, tip);
    f->y += f->tall + f->gap;
  }
  f->y += 6;
  if (*msg) form_note(f, 13, msg_bad ? (LIGHT ? 0xbf360c : 0xffab91) : T.ink, msg); else f->y += 18;
  f->bx = 0;
  form_button(f, "Save", A_VID_SAVE, 0, !filled, NULL); if (running) form_button(f, "Save and restart", A_VID_RESTART, 0, !filled, NULL); form_button(f, running ? "Stop" : "Start", A_VID_RUN, 0, false, NULL); form_buttons_end(f);
  form_note(f, 12, LIGHT ? 0x607d8b : 0x90a4ae, "Saved in config.ini [video]. The receiver uses them at its next start; the Stats box changes at once.");
  return f->y - top;
}
static void draw(void) {
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  double w = 330, H = SCREEN->h / K - 16;
  Form dry = {.d = {ruler, K, 0, 0}, .dry = true, .x = 11, .w = w - 22, .tall = 19, .gap = 4};
  content = body(&dry) + 14;
  double h = fmin(content, H);
  scroll = clampd(scroll, 0, fmax(0, content - h));
  Form f = form_on(&VIDPOP, w, h, 19, 4);
  pround(&f.d, 0, 0, w, h, 6, LIGHT ? 0xeceff1 : 0x232a2e, 1, LIGHT ? 0x90a4ae : 0x546e7a, 1);
  f.x = 11; f.w = w - 22; f.y = 8 - scroll; body(&f);
  if (content > h + 1) { double bar = fmax(30, (h - 8) * h / content); pround(&f.d, w - 7, 4 + (h - 8 - bar) * scroll / (content - h), 4, bar, 2, 0x888888, 1, 0, 0); }
  if (scroll > 0 || content > h) pround(&f.d, 0, 0, w, h, 6, 0, 0, LIGHT ? 0x90a4ae : 0x546e7a, 1);
  double x = clampd(SIDEBOX.x / K + SIDEBOX.w / K + 6, 8, fmax(8, SCREEN->w / K - w - 8)), y = clampd(side_vid_y() - 40, 8, fmax(8, SCREEN->h / K - h - 8));
  thing_put(&VIDPOP.t, true, x * K, y * K); thing_new(&VIDPOP.t);
}
void vid_flush(void) {
  if (!stale || !SCREEN) return;
  stale = false;
  if (!open_) return;
  draw(); if (board_settle(&VIDPOP)) draw();
  stale = false;
}
bool vid_wheel(int x, int y, double by) { if (board_hit(&VIDPOP, x, y) < 0) return false; scroll -= by * 60; vid_again(); return true; }
