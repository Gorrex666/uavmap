// A second window (the video, the flight panel): opened where it was last, hidden or not, and its picture put on the screen.
#include "ui.h"
#define WHOLE (SDL_WINDOW_MAXIMIZED | SDL_WINDOW_FULLSCREEN_DESKTOP)

bool own_whole(const Own *o) { return SDL_GetWindowFlags(o->w) & WHOLE; }
bool own_seen(const Own *o) { return o->w && !o->hidden; }
bool own_open(Own *o, const char *title, int w, int h, u32 flags, int least_w, int least_h) {
  Place *at = o->at;
  if (at->w) { w = at->w; h = at->h; }
  int x = SDL_WINDOWPOS_CENTERED, y = SDL_WINDOWPOS_CENTERED;
  SDL_Rect r;
  for (int i = 0; at->w && i < SDL_GetNumVideoDisplays(); i++)       // where it was, when that is still on a screen
    if (!SDL_GetDisplayUsableBounds(i, &r) && at->x > r.x - w + 80 && at->x < r.x + r.w - 80 && at->y >= r.y - 20 && at->y < r.y + r.h - 60) { x = at->x; y = at->y; }
  o->w = SDL_CreateWindow(title, x, y, w, h, SDL_WINDOW_RESIZABLE | SDL_WINDOW_ALLOW_HIGHDPI | flags);
  if (!o->w) { logf_("no second window: %s", SDL_GetError()); return false; }
  SDL_SetWindowMinimumSize(o->w, least_w, least_h);
  o->hidden = false; o->again = true;
  return true;
}
static void kept(Own *o) {
  if (!o->w || SDL_GetWindowFlags(o->w) & (WHOLE | SDL_WINDOW_MINIMIZED)) return;
  Place p;
  SDL_GetWindowPosition(o->w, &p.x, &p.y); SDL_GetWindowSize(o->w, &p.w, &p.h);
  if (memcmp(&p, o->at, sizeof p)) { *o->at = p; settings_changed(false); }
}
void own_close(Own *o) { kept(o); SDL_DestroyWindow(o->w); o->w = NULL; }
void own_full(Own *o, bool yes) { SDL_SetWindowFullscreen(o->w, yes ? SDL_WINDOW_FULLSCREEN_DESKTOP : 0); }
bool own_event(Own *o, const SDL_Event *e) {   // true: it was for this window; what it means for its place is done here
  if (!o->w || e->window.windowID != SDL_GetWindowID(o->w)) return false;      // all these events hold the window at the same place
  if (e->type == SDL_WINDOWEVENT) {
    int w = e->window.event;
    if (w == SDL_WINDOWEVENT_MINIMIZED || w == SDL_WINDOWEVENT_HIDDEN) o->hidden = true;
    if (w == SDL_WINDOWEVENT_RESTORED || w == SDL_WINDOWEVENT_SHOWN || w == SDL_WINDOWEVENT_EXPOSED || w == SDL_WINDOWEVENT_MAXIMIZED) o->hidden = false;
    if (w == SDL_WINDOWEVENT_MOVED || w == SDL_WINDOWEVENT_SIZE_CHANGED) kept(o);
    o->again = true;
    return true;
  }
  bool full = SDL_GetWindowFlags(o->w) & SDL_WINDOW_FULLSCREEN_DESKTOP;
  if (e->type == SDL_KEYDOWN && !e->key.repeat && e->key.keysym.sym == SDLK_F11) own_full(o, !full);
  if (e->type == SDL_KEYDOWN && e->key.keysym.sym == SDLK_ESCAPE && full) own_full(o, false);
  return e->type == SDL_KEYDOWN || e->type == SDL_KEYUP || e->type == SDL_TEXTINPUT || e->type == SDL_MOUSEMOTION || e->type == SDL_MOUSEBUTTONDOWN || e->type == SDL_MOUSEBUTTONUP || e->type == SDL_MOUSEWHEEL;
}
// Its picture itself, to draw in without a copy; NULL: its dots are of another kind, draw elsewhere and own_show()
Pic *own_dots(Own *o) {
  static Pic p;                        // (of one window: the video's)
  SDL_Surface *to = SDL_GetWindowSurface(o->w);
  if (!to || to->format->BytesPerPixel != 4 || to->format->Rmask != 0xff0000 || to->format->Bmask != 0xff || to->pitch != to->w * 4) return NULL;
  if (p.px != to->pixels || p.w != to->w || p.h != to->h) {
    if (p.s) { plutovg_canvas_destroy(p.g); plutovg_surface_destroy(p.s); }
    p.w = to->w; p.h = to->h; p.px = to->pixels;
    p.s = plutovg_surface_create_for_data(to->pixels, p.w, p.h, to->pitch); p.g = plutovg_canvas_create(p.s);
    o->again = true;                   // nothing is in it yet
  }
  return &p;
}
void own_send(Own *o, const Box *b, int n) {
  SDL_Rect r[4]; int k = 0;
  for (int i = 0; i < n && k < 4; i++) if (!empty(b[i])) r[k++] = (SDL_Rect){b[i].x, b[i].y, b[i].w, b[i].h};
  if (k) SDL_UpdateWindowSurfaceRects(o->w, r, k);
}
void own_show(Own *o, Pic *p, int x, int y, Box part) {   // that part of p; p's corner lies at x, y of the window
  SDL_Surface *to = SDL_GetWindowSurface(o->w);
  if (!to) return;
  part = cut(cut(part, box(0, 0, p->w, p->h)), box(-x, -y, to->w, to->h));
  if (empty(part)) return;
  SDL_Rect at = {part.x + x, part.y + y, part.w, part.h};
  if (to->format->BytesPerPixel == 4 && to->format->Rmask == 0xff0000 && to->format->Bmask == 0xff)
    for (int i = 0; i < part.h; i++) memcpy((u8 *)to->pixels + (size_t)(at.y + i) * to->pitch + at.x * 4, p->px + (size_t)(part.y + i) * p->w + part.x, part.w * 4u);
  else { SDL_Surface *s = SDL_CreateRGBSurfaceFrom(p->px, p->w, p->h, 32, p->w * 4, 0xff0000, 0xff00, 0xff, 0); SDL_Rect to_ = at; SDL_BlitSurface(s, &part, to, &to_); SDL_FreeSurface(s); }
  SDL_UpdateWindowSurfaceRects(o->w, &at, 1);
}
void own_shot(const Own *o, const char *file) {   // tests: the window as it is
  SDL_Surface *s = o->w ? SDL_GetWindowSurface(o->w) : NULL;
  if (s) SDL_SaveBMP(s, file);
}
