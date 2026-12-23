// FPV video from the receiver behind uavmap (lib/video_feed.py, /video/stream): in the flight panel, or in a window of its
// own that stays on top. Started and stopped by hand only; one picture at a time: while its window is open the panel has none.
// The signal bar, the static without a lock and the stats box are the page's (static/panel.js: Video()).
#include "ui.h"
VideoState VIDEO;

// ---- the stream, on its own thread
typedef struct { u8 *dots; size_t room; int w, h, bytes; } Shot;       // bytes a dot: 1 grey, 4 red green blue 0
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
      mine.w = w; mine.h = hh; mine.bytes = b;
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
static SDL_Window *own; static bool own_hidden, own_new, over_button; static int NOISE_N;
static bool noisy(void) { return on && G.any && !G.locked && now_s() - last_shot > .3; }

static void sync(void) {               // start or stop the stream: nothing is read that nobody sees
  bool w = VIDEO.available && VIDEO.running && (VIDEO.window && !own_hidden ? true : !hidden_main && !S.hud_folded);
  if (w == on) return;
  on = w;
  static bool made;
  if (!made) { made = true; lock = SDL_CreateMutex(); go = SDL_CreateCond(); SDL_DetachThread(SDL_CreateThread(watching, "video", NULL)); }
  SDL_LockMutex(lock);
  want = on;
  if (on) SDL_CondSignal(go); else if (now_open) stream_stop(now_open);
  SDL_UnlockMutex(lock);
  if (!on) { shown.w = 0; G.any = false; }
  own_new = true;
  hud_draw();
}
void video_status(const J *j) {
  bool was_a = VIDEO.available, was_r = VIDEO.running, was_s = VIDEO.stats;
  VIDEO.available = jbool(j, "available", false); VIDEO.running = jbool(j, "running", false); VIDEO.stats = jbool(jget(j, "settings"), "stats", false);
  snprintf(VIDEO.error, sizeof VIDEO.error, "%s", jstr(j, "error", ""));
  if (was_a != VIDEO.available || was_r != VIDEO.running || was_s != VIDEO.stats) { own_new = true; hud_draw(); }
  sync();
}
static void got(Reply r, J *j, void *with) { (void)with; if (r.status == 200 && j) video_status(j); }
void video_button(void) {              // the only thing that starts and stops the receiver
  if (now_s() - asked < .5) return;
  asked = now_s();
  ask("POST", "/api/video", VIDEO.running ? "{\"on\":false}" : "{\"on\":true}", got, NULL);
}
bool video_in_panel(void) { return on && !(VIDEO.window && !own_hidden); }

// ---- the picture
static const u8 *noise(int *w, int *h) {   // no lock: made-up static, one grey tile at one of 8 places, 20 times a second
  static u8 tile[180][240], *out; static int at[8][2], ow, oh, last = -1; static u32 seed;
  *w = shown.w && shown.w < 720 ? shown.w : 360; *h = shown.w && shown.w < 720 ? shown.h : 288;
  #define RND(n) ((int)(((seed = seed * 1103515245u + 12345u) >> 8) % (n)))
  if (!seed) { seed = 1; for (int i = 0; i < 180 * 240; i++) tile[0][i] = (u8)(20 + RND(180)); for (int i = 0; i < 8; i++) { at[i][0] = RND(240); at[i][1] = RND(180); } }
  if (ow == *w && oh == *h && last == NOISE_N) return out;
  if (ow != *w || oh != *h) { ow = *w; oh = *h; out = grow(out, (size_t)ow * oh); }
  last = NOISE_N;
  double k = fmax(oh / 180., 1);
  for (int y = 0; y < oh; y++) { const u8 *t = tile[((int)(y / k) + 180 - at[last][1]) % 180]; for (int x = 0; x < ow; x++) out[(size_t)y * ow + x] = t[((int)(x / k) + 240 - at[last][0]) % 240]; }
  return out;
}
static void picture(Pic *to, Box b, bool fill) {   // fill: all of the box, what sticks out is cut
  Page d = {to, 1, 0, 0};
  int w = shown.w, h = shown.h; const u8 *grey = shown.bytes == 1 ? shown.dots : NULL;
  bool rain = noisy();
  if (rain) grey = noise(&w, &h);
  if (!w) { prect(&d, b.x, b.y, b.w, b.h, 0, 1); return; }
  double k = fill ? fmax((double)b.w / w, (double)b.h / h) : fmin((double)b.w / w, (double)b.h / h), pw = w * k, ph = h * k, x = b.x + (b.w - pw) / 2, y = b.y + (b.h - ph) / 2;
  int x0 = (int)lround(x), y0 = (int)lround(y), x1 = (int)lround(x + pw), y1 = (int)lround(y + ph);
  if (x0 > b.x) prect(&d, b.x, b.y, x0 - b.x, b.h, 0, 1);
  if (x1 < b.x + b.w) prect(&d, x1, b.y, b.x + b.w - x1, b.h, 0, 1);
  if (y0 > b.y) prect(&d, b.x, b.y, b.w, y0 - b.y, 0, 1);
  if (y1 < b.y + b.h) prect(&d, b.x, y1, b.w, b.y + b.h - y1, 0, 1);
  if (grey) { film(to, x, y, pw, ph, grey, w, h, b); return; }
  static Pic *colour;
  pic_fit(&colour, w, h);
  for (int i = 0; i < w * h; i++) { const u8 *p = shown.dots + 4 * i; colour->px[i] = 0xff000000 | p[0] << 16 | p[1] << 8 | p[2]; }
  stretch(to, x, y, pw, ph, colour, b, 256, false);
}
static const char *message(void) { return on && !shown.w && !noisy() ? "Starting the video receiver…" : NULL; }
void video_draw_panel(Pic *to, Box at) {
  picture(to, at, !C.classic);
  if (!message()) return;
  Page d = {to, S.hud_scale * K, at.x, at.y};
  double w = pwide(&d, SANS, 11, message()) + 12, h = at.h / d.k;
  pround(&d, 8, h - 27, w, 19, 4, 0, .7, 0, 0); ptext(&d, SANS, 11, 14, h - 14, 0xffffff, LEFT, message());
}

// ---- its own window
#define SIG_FULL_DB 40.
#define SIG_WEAK_DB 15.
static void window_draw(void) {
  static Pic *p;
  SDL_Surface *to = SDL_GetWindowSurface(own);
  if (!to || to->w < 1 || to->h < 1) return;
  own_new = false;
  pic_fit(&p, to->w, to->h);
  Page d = {p, K, 0, 0};
  double w = p->w / K, h = p->h / K;
  if (on) picture(p, box(0, 0, p->w, p->h), false);
  else {
    prect(&d, 0, 0, w, h, 0, 1);
    const char *say = VIDEO.available ? "Video off. Press the camera button (top right) to start the receiver." : "No video receiver here (config.ini [video], see the manual: FPV video)", *cut_ = strchr(say, VIDEO.available ? '.' : '(');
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
  bool same = to->format->BytesPerPixel == 4 && to->format->Rmask == 0xff0000 && to->format->Bmask == 0xff;
  if (same) for (int y = 0; y < p->h; y++) memcpy((u8 *)to->pixels + (size_t)y * to->pitch, p->px + (size_t)y * p->w, p->w * 4u);
  else { SDL_Surface *s = SDL_CreateRGBSurfaceFrom(p->px, p->w, p->h, 32, p->w * 4, 0xff0000, 0xff00, 0xff, 0); SDL_BlitSurface(s, NULL, to, NULL); SDL_FreeSurface(s); }
  SDL_UpdateWindowSurface(own);
}
static void place_kept(void) {
  if (!own || SDL_GetWindowFlags(own) & (SDL_WINDOW_MAXIMIZED | SDL_WINDOW_FULLSCREEN_DESKTOP | SDL_WINDOW_MINIMIZED)) return;
  int x, y, w, h;
  SDL_GetWindowPosition(own, &x, &y); SDL_GetWindowSize(own, &w, &h);
  if (x != S.vx || y != S.vy || w != S.vw || h != S.vh) { S.vx = x; S.vy = y; S.vw = w; S.vh = h; settings_changed(false); }
}
void video_window(bool open) {
  if (open == (own != NULL)) return;
  if (open) {
    int w = S.vw ? S.vw : (int)(640 * K), h = S.vw ? S.vh : (int)(512 * K), x = SDL_WINDOWPOS_CENTERED, y = SDL_WINDOWPOS_CENTERED;
    SDL_Rect r;
    for (int i = 0; S.vw && i < SDL_GetNumVideoDisplays(); i++)       // where it was, when that is still on a screen
      if (!SDL_GetDisplayUsableBounds(i, &r) && S.vx > r.x - w + 80 && S.vx < r.x + r.w - 80 && S.vy >= r.y - 20 && S.vy < r.y + r.h - 60) { x = S.vx; y = S.vy; }
    own = SDL_CreateWindow("UAV video", x, y, w, h, SDL_WINDOW_RESIZABLE | SDL_WINDOW_ALLOW_HIGHDPI | SDL_WINDOW_ALWAYS_ON_TOP);
    if (!own) { logf_("no video window: %s", SDL_GetError()); return; }
    SDL_SetWindowMinimumSize(own, 160, 128);
    own_hidden = false; own_new = true;
  } else { place_kept(); SDL_DestroyWindow(own); own = NULL; }
  VIDEO.window = open;
  hud_draw(); sync();
}
static bool on_button(int x, int y) {
  int w, h;
  SDL_GetWindowSize(own, &w, &h);
  return VIDEO.available && x >= w - 30 * K && y <= 27 * K;   // a little around it too: it is small
}
bool video_window_event(const SDL_Event *e) {
  if (e->type == SDL_WINDOWEVENT && (!own || e->window.windowID != SDL_GetWindowID(own))) {   // the main window: nobody sees the panel while it is minimised
    int w = e->window.event;
    if (w == SDL_WINDOWEVENT_MINIMIZED || w == SDL_WINDOWEVENT_HIDDEN) hidden_main = true;
    if (w == SDL_WINDOWEVENT_RESTORED || w == SDL_WINDOWEVENT_SHOWN || w == SDL_WINDOWEVENT_EXPOSED || w == SDL_WINDOWEVENT_MAXIMIZED) hidden_main = false;
    return false;
  }
  if (!own) return false;
  u32 id = SDL_GetWindowID(own);
  switch (e->type) {
    case SDL_WINDOWEVENT: {
      int w = e->window.event;
      if (w == SDL_WINDOWEVENT_CLOSE) { video_window(false); return true; }
      if (w == SDL_WINDOWEVENT_MINIMIZED || w == SDL_WINDOWEVENT_HIDDEN) own_hidden = true;   // then the panel has the video
      if (w == SDL_WINDOWEVENT_RESTORED || w == SDL_WINDOWEVENT_SHOWN || w == SDL_WINDOWEVENT_EXPOSED || w == SDL_WINDOWEVENT_MAXIMIZED) own_hidden = false;
      if (w == SDL_WINDOWEVENT_LEAVE) over_button = false;
      if (w == SDL_WINDOWEVENT_MOVED || w == SDL_WINDOWEVENT_SIZE_CHANGED) place_kept();
      own_new = true; hud_draw(); sync();
      return true;
    }
    case SDL_MOUSEMOTION:
      if (e->motion.windowID != id) return false;
      if (on_button(e->motion.x, e->motion.y) != over_button) { over_button = !over_button; own_new = true; }
      return true;
    case SDL_MOUSEBUTTONDOWN:
      if (e->button.windowID != id) return false;
      if (e->button.button == 1 && on_button(e->button.x, e->button.y)) video_button();
      else if (e->button.button == 1 && e->button.clicks == 2) SDL_SetWindowFullscreen(own, SDL_GetWindowFlags(own) & SDL_WINDOW_FULLSCREEN_DESKTOP ? 0 : SDL_WINDOW_FULLSCREEN_DESKTOP);
      return true;
    case SDL_MOUSEBUTTONUP: return e->button.windowID == id;
    case SDL_MOUSEWHEEL: return e->wheel.windowID == id;
    case SDL_KEYDOWN:
      if (e->key.windowID != id) return false;
      if (e->key.keysym.sym == SDLK_F11) SDL_SetWindowFullscreen(own, SDL_GetWindowFlags(own) & SDL_WINDOW_FULLSCREEN_DESKTOP ? 0 : SDL_WINDOW_FULLSCREEN_DESKTOP);
      if (e->key.keysym.sym == SDLK_ESCAPE) SDL_SetWindowFullscreen(own, 0);
      return true;
  }
  return false;
}

// ---- the pictures come
static void show_again(void) { if (own && !own_hidden) own_new = true; else if (video_in_panel()) hud_draw(); }
void video_event(int code) {
  if (code == 1) {
    SDL_LockMutex(lock);
    told = false;
    bool any = fresh_shot; fresh_shot = false;
    if (any) { Shot t = shown; shown = newest; newest = t; }
    SDL_UnlockMutex(lock);
    if (!any || !on) { if (!on) shown.w = 0; return; }
    last_shot = now_s();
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
    if (own) own_new = true;
  }
  if (code == 3 && !on) { shown.w = 0; G.any = false; own_new = true; }
}
void video_tick(void) {
  sync();
  if (noisy() && now_s() >= noise_at) { noise_at = now_s() + .05; NOISE_N = (NOISE_N + 1) & 7; show_again(); }
  if (own && own_new && !own_hidden) window_draw();
}
double video_wake(void) { return own && own_new && !own_hidden ? now_s() : noisy() ? noise_at : on && G.any && !G.locked ? last_shot + .31 : 0; }
void video_shot(const char *file) {    // tests: its window as it is
  SDL_Surface *s = own ? SDL_GetWindowSurface(own) : NULL;
  if (s) SDL_SaveBMP(s, file);
}
