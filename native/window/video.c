// FPV video from the receiver behind uavmap (lib/video_feed.py, /video/stream): in the flight panel, or in a window of its
// own that stays on top. Started and stopped by hand only; one picture at a time: while its window is open the panel has none.
// The signal bar, the static without a lock and the stats box are the page's (static/panel.js: Video()).
#include "ui.h"
VideoState VIDEO;

// ---- the stream, on its own thread
typedef struct { u8 *dots; size_t room; int w, h, bytes; double came; } Shot;      // bytes a dot: 1 grey, 4 red green blue 0
static SDL_mutex *lock; static SDL_cond *go;
static bool want; static Stream *now_open;
static Shot newest; static bool fresh_shot, told; static char signal_[600];
static bool head_ok(const u8 *h, int *w, int *hh, int *bytes, u32 *n) {
  *w = h[4] | h[5] << 8; *hh = h[6] | h[7] << 8; *bytes = h[8]; *n = h[12] | h[13] << 8 | h[14] << 16 | (u32)h[15] << 24;
  return !memcmp(h, "UMV1", 4) ? *w > 0 && *hh > 0 && *w <= 4096 && *hh <= 4096 && (*bytes == 1 || *bytes == 4) : !memcmp(h, "UMS1", 4) && *n < 100000;
}
static int watching(void *unused) {
  (void)unused;
  Shot mine = {0};
  for (;;) {
    SDL_LockMutex(lock);
    while (!want) SDL_CondWait(go, lock);
    SDL_UnlockMutex(lock);
    Stream *s = stream_open("/video/stream");
    SDL_LockMutex(lock); now_open = s; bool stop = !want; SDL_UnlockMutex(lock);
    u8 h[16];
    while (s && !stop && stream_read(s, h, 16)) {
      int w, hh, b; u32 n;
      if (!head_ok(h, &w, &hh, &b, &n)) break;
      if (h[2] == 'S') {
        char *t = need(n + 1);
        if (!stream_read(s, t, n)) { free(t); break; }
        SDL_LockMutex(lock); snprintf(signal_, sizeof signal_, "%s", t); SDL_UnlockMutex(lock);
        free(t); tell(EV_VIDEO, 2, NULL);
        continue;
      }
      size_t size = (size_t)w * hh * b;
      if (mine.room < size) mine.dots = grow(mine.dots, mine.room = size);
      if (!stream_read(s, mine.dots, size)) break;
      mine.w = w; mine.h = hh; mine.bytes = b; mine.came = now_s();
      SDL_LockMutex(lock);
      Shot t = newest; newest = mine; mine = t; fresh_shot = true;     // a picture nobody drew yet is skipped
      bool say = !told; told = true; stop = !want;
      SDL_UnlockMutex(lock);
      if (say) tell(EV_VIDEO, 1, NULL);
    }
    SDL_LockMutex(lock); now_open = NULL; SDL_UnlockMutex(lock);
    stream_close(s);
    tell(EV_VIDEO, 3, NULL);           // stopped, or uavmap is away: look again in a second
    SDL_Delay(300);
  }
  return 0;
}

// ---- what is known of it here
static Shot shown;                     // the picture on the screen; w 0: none yet
static bool on, hidden_main;           // on: the stream is wanted
static double last_shot = -1e9, noise_at, asked;
static struct { bool any, locked, poor; double snr, fps, lat, cpu, drop[2]; } G;
static bool fresh;                     // only a new picture: what is round it in the window stays
static double took = NONE;             // from a picture's arrival here until the screen has it, in ms
static Own own = {.at = &S.video}; static bool over_button; static int NOISE_N;
static bool noisy(void) { return on && G.any && !G.locked && now_s() - last_shot > .3; }

static void sync(void) {               // start or stop the stream: nothing is read that nobody sees
  bool w = VIDEO.available && VIDEO.running && !VIDEO.sound && (own_seen(&own) || (!hidden_main && !S.hud_folded) || panel_window_seen());
  if (w == on) return;
  on = w;
  static bool made;
  if (!made) { made = true; lock = SDL_CreateMutex(); go = SDL_CreateCond(); SDL_DetachThread(SDL_CreateThread(watching, "video", NULL)); }
  SDL_LockMutex(lock);
  want = on;
  if (on) SDL_CondSignal(go); else if (now_open) stream_stop(now_open);
  SDL_UnlockMutex(lock);
  if (!on) { shown.w = 0; G.any = false; }
  own.again = true;
  hud_draw();
}
void video_status(const J *j) {
  bool was_a = VIDEO.available, was_r = VIDEO.running, was_s = VIDEO.stats, was_o = VIDEO.sound;
  VIDEO.available = jbool(j, "available", false); VIDEO.running = jbool(j, "running", false); VIDEO.sound = jbool(j, "sound_only", false); VIDEO.stats = jbool(jget(j, "settings"), "stats", false);
  snprintf(VIDEO.error, sizeof VIDEO.error, "%s", jstr(j, "error", ""));
  if (was_a != VIDEO.available || was_r != VIDEO.running || was_s != VIDEO.stats || was_o != VIDEO.sound) { own.again = true; hud_draw(); }
  sync();
}
static void got(Reply r, J *j, void *with) { (void)with; if (r.status == 200 && j) video_status(j); }
void video_button(void) {              // the only thing that starts and stops the receiver
  if (now_s() - asked < .5) return;
  asked = now_s();
  ask("POST", "/api/video", VIDEO.running ? "{\"on\":false}" : "{\"on\":true}", got, NULL);
}
bool video_in_panel(void) { return on && !own_seen(&own); }

// ---- the picture
static const u8 *noise(int *w, int *h) {   // no lock: made-up static, one grey tile at one of 8 places, 20 times a second
  static u8 tile[180][240], *out; static int at[8][2], ow, oh, last = -1; static u32 seed;
  *w = shown.w && shown.w < 720 ? shown.w : 360; *h = shown.w && shown.w < 720 ? shown.h : 288;
  #define RND(n) ((int)(((seed = seed * 1103515245u + 12345u) >> 8) % (n)))
  if (!seed) { seed = 1; for (int i = 0; i < 180 * 240; i++) tile[i / 240][i % 240] = (u8)(20 + RND(180)); for (int i = 0; i < 8; i++) { at[i][0] = RND(240); at[i][1] = RND(180); } }
  if (ow == *w && oh == *h && last == NOISE_N) return out;
  if (ow != *w || oh != *h) { ow = *w; oh = *h; out = grow(out, (size_t)ow * oh); }
  last = NOISE_N;
  double k = fmax(oh / 180., 1);
  for (int y = 0; y < oh; y++) { const u8 *t = tile[((int)(y / k) + 180 - at[last][1]) % 180]; for (int x = 0; x < ow; x++) out[(size_t)y * ow + x] = t[((int)(x / k) + 240 - at[last][0]) % 240]; }
  return out;
}
static Box picture(Pic *to, Box b, bool fill, int low) {   // fill: all of the box, what sticks out is cut; low: what is beside it is made black down to there. -> where it is
  Page d = {to, 1, 0, 0};
  int w = shown.w, h = shown.h; int bytes = shown.bytes; const u8 *dots = shown.dots;
  if (noisy()) { dots = noise(&w, &h); bytes = 1; }
  if (!w) { prect(&d, b.x, b.y, b.w, b.h, 0, 1); return b; }
  double k = fill ? fmax((double)b.w / w, (double)b.h / h) : fmin((double)b.w / w, (double)b.h / h), pw = w * k, ph = h * k, x = b.x + (b.w - pw) / 2, y = b.y + (b.h - ph) / 2;
  int x0 = (int)lround(x), y0 = (int)lround(y), x1 = (int)lround(x + pw), y1 = (int)lround(y + ph);
  if (x0 > b.x) prect(&d, b.x, b.y, x0 - b.x, mini(b.h, low), 0, 1);
  if (x1 < b.x + b.w) prect(&d, x1, b.y, b.x + b.w - x1, mini(b.h, low), 0, 1);
  if (y0 > b.y) prect(&d, b.x, b.y, b.w, y0 - b.y, 0, 1);
  if (y1 < b.y + b.h && y1 < b.y + low) prect(&d, b.x, y1, b.w, b.y + b.h - y1, 0, 1);
  film(to, x, y, pw, ph, dots, bytes, w, h, b);
  return cut(box(x0, y0, x1 - x0, y1 - y0), b);
}
static const char *message(void) { return on && !shown.w && !noisy() ? "Starting the video receiver…" : NULL; }
void video_draw_panel(Pic *to, Box at) {
  picture(to, at, !C.classic, at.h);
  if (!message()) return;
  Page d = {to, S.hud_scale * K, at.x, at.y};
  double w = pwide(&d, SANS, 11, message()) + 12, h = at.h / d.k;
  pround(&d, 8, h - 27, w, 19, 4, 0, .7, 0, 0); ptext(&d, SANS, 11, 14, h - 14, 0xffffff, LEFT, message());
}

// ---- how late it is, all of it (key D in its window): the page's /delay (static/delay.js). The upper part turns light and dark at
// uneven times, the drone's camera films it, and the delay at which the pictures' brightness follows it best is the whole delay
#define LATE_MOST 1500
#define LATE_STEP 2
#define LATE_SURE .7   // it follows the flashes, and this much better than at any other delay: some delay always fits best, by chance
#define LATE_CLEAR .2
#define LATE_NEAR 150
typedef struct { double at, v; } Seen;     // ms; 0 or 1 = the flash from then on, or how bright a picture was
static struct { bool on, light; double flip, look, bright, ms, fit, other; Seen flips[64], seen[1024]; int nf, ns; } late = {.fit = NONE};
static bool late_find(const Seen *f, int nf, const Seen *p, int np, double *ms, double *fit, double *other) {   // false: too little seen yet
  while (np && nf && p->at < f->at + LATE_MOST) { p++; np--; }
  if (np < 40 || nf < 6) return false;
  double mean = 0, vv = 0, best = -2, fits[LATE_MOST / LATE_STEP + 1];
  for (int i = 0; i < np; i++) mean += p[i].v / np;
  for (int i = 0; i < np; i++) vv += (p[i].v - mean) * (p[i].v - mean);
  *ms = *fit = *other = 0;
  if (vv / np < .05) return true;      // the pictures do not change at all
  for (int l = 0; l < countof(fits); l++) {
    int k = 0, n1 = 0; double sum = 0;
    for (int i = 0; i < np; i++) { while (k + 1 < nf && f[k + 1].at <= p[i].at - l * LATE_STEP) k++; if (f[k].v) { n1++; sum += p[i].v - mean; } }
    double spread = (double)n1 * (np - n1) / np;
    fits[l] = spread > 0 ? sum / sqrt(spread * vv) : 0;
    best = fmax(best, fits[l]);
  }
  int near = 0, at = 0;                // the middle of a flat top: pictures come 20 or 40 ms apart
  for (int l = 0; l < countof(fits); l++) near += fits[l] > best - .004;
  for (int l = 0, n = 0; l < countof(fits); l++) if (fits[l] > best - .004 && n++ == near / 2) at = l;
  *ms = at * LATE_STEP; *fit = best;
  for (int l = 0; l < countof(fits); l++) if (abs(l - at) * LATE_STEP > LATE_NEAR) *other = fmax(*other, fits[l]);
  return true;
}
int delay_main(void) {                 // tests: "f MS 0|1" and "p MS BRIGHTNESS" lines -> the delay and how well it fits
  static Seen f[200], p[4000]; int nf = 0, np = 0; char c; double at, v, ms, fit, other;
  while (scanf(" %c %lf %lf", &c, &at, &v) == 3) if (c == 'f' && nf < countof(f)) f[nf++] = (Seen){at, v}; else if (c == 'p' && np < countof(p)) p[np++] = (Seen){at, v};
  if (late_find(f, nf, p, np, &ms, &fit, &other)) printf("%.0f %.6f %.6f\n", ms, fit, other); else printf("none\n");
  return 0;
}
static void keep(Seen *s, int *n, int room, double at, double v) {
  if (*n == room) { memmove(s, s + room / 4, (room - room / 4) * sizeof *s); *n -= room / 4; }
  s[(*n)++] = (Seen){at, v};
}
static double brightness(void) {       // of the picture shown
  double sum = 0; int n = 0, b = shown.bytes, all = shown.w * shown.h;
  for (int i = 0; i < all; i += 97) { sum += shown.dots[i * b + (b == 4)]; n++; }
  return n ? sum / n : 0;
}
static void late_start(bool yes) { memset(&late, 0, sizeof late); late.on = yes; late.fit = NONE; late.flip = now_s(); late.bright = -1; own.again = true; }
static double late_wake(void) { return late.on && own_seen(&own) ? late.flip : 0; }
static void late_tick(void) {
  double now = now_s();
  if (!late_wake() || now < late.flip) return;
  late.light = !late.light; late.flip = now + .35 + .55 * (rand() / (RAND_MAX + 1.));   // at most 1.5 flashes a second: 3 and more are bad for some people
  own.again = true;
}
static void late_shown(void) {         // the window is on the screen: when
  double ms = now_s() * 1000;
  if (!late.nf || late.flips[late.nf - 1].v != late.light) keep(late.flips, &late.nf, countof(late.flips), ms, late.light);
  if (late.bright >= 0) keep(late.seen, &late.ns, countof(late.seen), ms, late.bright);
  late.bright = -1;
  if (ms < late.look) return;
  late.look = ms + 1000;
  int f = 0, p = 0;                    // of the last 15 seconds
  while (f < late.nf && late.flips[f].at < ms - 15000) f++;
  while (p < late.ns && late.seen[p].at < ms - 12000) p++;
  if (!late_find(late.flips + f, late.nf - f, late.seen + p, late.ns - p, &late.ms, &late.fit, &late.other)) late.fit = NONE;
}
static void late_draw(Pic *p, Page *d, double w, double h) {
  double low = fmin(150, h / 2), pw = fmin(low * 1.25, w / 2);
  prect(d, 0, 0, w, h - low, late.light ? 0xffffff : 0, 1); prect(d, 0, h - low, w, low, 0x111111, 1);
  picture(p, box((int)(8 * K), (int)((h - low + 8) * K), (int)((pw - 16) * K), (int)((low - 16) * K)), false, p->h);
  char t[40], b[60]; double x = pw + 8, y = h - low;
  bool sure = known(late.fit) && late.fit >= LATE_SURE && late.fit - late.other >= LATE_CLEAR;
  ptext(d, SANSB, 30, x, y + 38, 0xffffff, LEFT, sure ? say_to(t, sizeof t, "%.0f ms", late.ms) : "…");
  const char *say[3] = {"Point the drone's camera at", "the area above, close, and still.", "D = stop. It flashes slowly."};
  if (sure) { say[0] = "from the flash to its picture"; say[1] = G.lat > 0 ? say_to(b, sizeof b, known(took) ? "(receiver: %.0f ms, window: %.0f ms)" : "(receiver: %.0f ms)", G.lat, took) : ""; }
  else if (!on) say[0] = "The video is off.", say[1] = "";
  for (int i = 0; i < 3; i++) ptext(d, SANS, 13, x, y + 64 + 19 * i, 0xdddddd, LEFT, say[i]);
}

// ---- its own window
#define SIG_FULL_DB 40.
#define SIG_WEAK_DB 15.
static void window_send(Pic *p, bool straight, Box a, Box b) {
  if (straight) own_send(&own, (Box[]){a, b}, 2); else own_show(&own, p, 0, 0, both(a, b));
  static double of;
  if (shown.w && shown.came != of) { double ms = (now_s() - (of = shown.came)) * 1000; took = known(took) ? took + (ms - took) / 10 : ms; }
}
static void window_draw(void) {
  static Pic *mine;
  SDL_Surface *to = SDL_GetWindowSurface(own.w);
  if (!to || to->w < 1 || to->h < 1) return;
  Pic *p = own_dots(&own);
  bool straight = p, whole = own.again || !p || late.on || !shown.w;
  if (!p) { pic_fit(&mine, to->w, to->h); p = mine; }
  own.again = fresh = false;
  Page d = {p, K, 0, 0};
  double w = p->w / K, h = p->h / K;
  if (late.on) { late_draw(p, &d, w, h); window_send(p, straight, box(0, 0, p->w, p->h), box(0, 0, 0, 0)); late_shown(); return; }
  int top = mini(p->h, (int)ceil((VIDEO.stats ? 80 : 26) * K));   // the bar, the button and the stats lie over it
  Box at = box(0, 0, 0, 0);
  if (on) at = picture(p, box(0, 0, p->w, p->h), false, whole ? p->h : top);
  else {
    prect(&d, 0, 0, w, h, 0, 1);
    const char *say = VIDEO.available && VIDEO.running && VIDEO.sound ? "Only the sound, no picture. (Video receiver… > Quality)" : VIDEO.available ? "Video off. Press the camera button (top right) to start the receiver." : "No video receiver here (config.ini [video], see the manual: FPV video)", *cut_ = strchr(say, VIDEO.available ? '.' : '(');
    char one[100]; snprintf(one, sizeof one, "%.*s", (int)(cut_ - say) + (VIDEO.available ? 1 : 0), say);
    ptext(&d, SANS, 14, w / 2, h / 2 - 4, 0xdddddd, MIDDLE, one); ptext(&d, SANS, 14, w / 2, h / 2 + 16, 0xdddddd, MIDDLE, cut_ + (VIDEO.available ? 2 : 0));
  }
  if (on && G.any) {                   // the bar: [▬▬▬   ] as wide as it has room, ending before the button; no number
    double cw = 6.02; int n = maxi(3, (int)((w - 40) / cw)), k = n - 2, lit = 0; u32 tone = 0xf44336;
    if (G.locked) { lit = known(G.snr) ? (int)lround(k * clampd(G.snr / SIG_FULL_DB, 0, 1)) : 0; tone = !known(G.snr) || G.snr < SIG_WEAK_DB || G.poor ? 0xffc107 : 0x4caf50; }
    double x = 8 + (w - 40 - n * cw) / 2;
    for (int i = 0; i < 2; i++) {      // a thin dark edge, then the bar
      double e = i ? 0 : 1; u32 c = i ? tone : 0; double a = i ? 1 : .6;
      for (int s = 0; s < 2; s++) { double bx = round(s ? x + (n - 1) * cw + 1 : x + 2); prect(&d, bx - e, 4 - e, 3 + 2 * e, 1 + 2 * e, c, a); prect(&d, bx - e, 13 - e, 3 + 2 * e, 1 + 2 * e, c, a); prect(&d, (s ? bx + 2 : bx) - e, 4 - e, 1 + 2 * e, 10 + 2 * e, c, a); }
      for (int s = 0; s < lit; s++) prect(&d, x + (s + 1) * cw + .4 - e, 7.5 - e, cw - .8 + 2 * e, 3 + 2 * e, c, a);
    }
  }
  if (on && G.any && VIDEO.stats) {    // FPS and LAT only with a lock; DROP: thrown away since the start, USB / decoder
    char t[4][60], a[20], b[20];
    snprintf(t[0], 60, "FPS  %s", G.locked && known(G.fps) ? say_to(a, sizeof a, "%.1f", G.fps) : "—");
    snprintf(t[1], 60, "LAT  %s", G.locked && G.lat > 0 ? say_to(a, sizeof a, "%.0f ms", G.lat) : "—");
    snprintf(t[2], 60, "CPU  %s", known(G.cpu) ? say_to(a, sizeof a, "%.0f %%", G.cpu * 100) : "—");
    snprintf(t[3], 60, "DROP %s / %s", known(G.drop[0]) ? say_to(a, sizeof a, "%.0f", G.drop[0]) : "—", known(G.drop[1]) ? say_to(b, sizeof b, "%.0f", G.drop[1]) : "—");
    double wide = 0;
    for (int i = 0; i < 4; i++) wide = fmax(wide, pwide(&d, MONO, 9, t[i]));
    pround(&d, 5, 18, wide + 14, 59, 3, 0, .31, 0, 0);
    for (int i = 0; i < 4; i++) ptext(&d, MONO, 9, 12, 31 + 12.8 * i, i < 2 && !G.locked ? 0x999999 : 0xeeeeee, LEFT, t[i]);
  }
  if (message()) { double mw = pwide(&d, SANS, 12, message()) + 16; pround(&d, 10, h - 32, mw, 22, 4, 0, .7, 0, 0); ptext(&d, SANS, 12, 18, h - 17, 0xffffff, LEFT, message()); }
  if (VIDEO.available) {               // small: the user's choice
    bool r = VIDEO.running;
    pround(&d, w - 24, 8, 16, 14, 3, r ? 0xe67e00 : over_button ? 0x5a5a5a : 0x3a3a3a, r ? 1 : .8, r ? 0xffa000 : 0x555555, 1);
    camera(&d, w - 20, 11, 8, 0xffffff);
  }
  if (whole) window_send(p, straight, box(0, 0, p->w, p->h), box(0, 0, 0, 0));
  else window_send(p, straight, box(0, 0, p->w, top), cut(at, box(0, top, p->w, p->h)));
}
void video_window(bool open) {
  if (open == (own.w != NULL)) return;
  late_start(false);
  if (!open) own_close(&own);
  else if (!own_open(&own, "UAV video", (int)(640 * K), (int)(512 * K), SDL_WINDOW_ALWAYS_ON_TOP, 160, 128)) return;
  VIDEO.window = open;
  hud_draw(); sync();
}
static bool on_button(int x, int y) {
  int w, h;
  SDL_GetWindowSize(own.w, &w, &h);
  return VIDEO.available && x >= w - 30 * K && y <= 27 * K;   // a little around it too: it is small
}
void video_main_window(int event) {    // nobody sees the panel in it while it is minimised
  if (event == SDL_WINDOWEVENT_MINIMIZED || event == SDL_WINDOWEVENT_HIDDEN) hidden_main = true;
  if (event == SDL_WINDOWEVENT_RESTORED || event == SDL_WINDOWEVENT_SHOWN || event == SDL_WINDOWEVENT_EXPOSED || event == SDL_WINDOWEVENT_MAXIMIZED) hidden_main = false;
}
bool video_window_event(const SDL_Event *e) {
  if (!own_event(&own, e)) return false;
  if (e->type == SDL_WINDOWEVENT) {
    if (e->window.event == SDL_WINDOWEVENT_CLOSE) { video_window(false); return true; }
    if (e->window.event == SDL_WINDOWEVENT_LEAVE) over_button = false;
    hud_draw(); sync();                // hidden: then the panel has the video
  }
  if (e->type == SDL_MOUSEMOTION && on_button(e->motion.x, e->motion.y) != over_button) { over_button = !over_button; own.again = true; }
  if (e->type == SDL_MOUSEBUTTONDOWN && e->button.button == 1) {
    if (on_button(e->button.x, e->button.y)) video_button();
    else if (e->button.clicks == 2) own_full(&own, !(SDL_GetWindowFlags(own.w) & SDL_WINDOW_FULLSCREEN_DESKTOP));
  }
  if (e->type == SDL_KEYDOWN && e->key.keysym.sym == SDLK_d && !e->key.repeat) late_start(!late.on);
  return true;
}

// ---- the pictures come
static void show_again(void) { if (own_seen(&own)) fresh = true; else if (video_in_panel()) hud_draw(); }
void video_event(int code) {
  if (code == 1) {
    SDL_LockMutex(lock);
    told = false;
    bool any = fresh_shot; fresh_shot = false;
    if (any) { Shot t = shown; shown = newest; newest = t; }
    SDL_UnlockMutex(lock);
    if (!any || !on) { if (!on) shown.w = 0; return; }
    last_shot = now_s();
    if (late.on) late.bright = brightness();
    show_again();
  }
  if (code == 2) {
    char t[600];
    SDL_LockMutex(lock); memcpy(t, signal_, sizeof t); SDL_UnlockMutex(lock);
    J *j = json_read(t, strlen(t));
    if (!j || !on) { json_free(j); return; }
    G.any = true; G.locked = jbool(j, "locked", false); G.poor = jbool(j, "poor", false); G.fps = jnum(j, "fps", NONE); G.lat = jnum(j, "lat", NONE); G.cpu = jnum(j, "cpu", NONE);
    G.snr = NONE; G.drop[0] = G.drop[1] = NONE;
    const J *a = jget(j, "snr"), *q = jget(j, "drop");
    for (a = a ? a->kids : NULL; a; a = a->next) if (a->type == 'n') G.snr = known(G.snr) ? fmax(G.snr, a->num) : a->num;   // the better antenna
    q = q ? q->kids : NULL;
    for (int i = 0; q && i < 2; i++, q = q->next) if (q->type == 'n') G.drop[i] = q->num;
    json_free(j);
    own.again = true;
  }
  if (code == 3 && !on) { shown.w = 0; G.any = false; own.again = true; }
}
void video_tick(void) {
  sync();
  late_tick();
  if (noisy() && now_s() >= noise_at) { noise_at = now_s() + .05; NOISE_N = (NOISE_N + 1) & 7; show_again(); }
  if ((own.again || fresh) && own_seen(&own)) window_draw();
}
static double pictures_wake(void) { return (own.again || fresh) && own_seen(&own) ? now_s() : noisy() ? noise_at : on && G.any && !G.locked ? last_shot + .31 : 0; }
double video_wake(void) { double f = late_wake(), w = pictures_wake(); return f && (!w || f < w) ? f : w; }
void video_late(const char *file) {    // tests: measure, or write what was measured
  if (!late.on) { late_start(true); return; }
  SDL_RWops *f = SDL_RWFromFile(file, "wb"); char t[60]; snprintf(t, sizeof t, "%.0f %.3f\n", late.ms, known(late.fit) ? late.fit : 0);
  if (f) { SDL_RWwrite(f, t, 1, strlen(t)); SDL_RWclose(f); }
}
void video_shot(const char *file) { own_shot(&own, file); }   // tests: its window as it is
