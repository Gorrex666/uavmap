// uavmap's window: starts everything, hands out the events, puts the stained parts of the picture together.
#include "ui.h"
#ifndef STAMP
#define STAMP "built-from-nothing"
#endif
u32 EVENT;
static SDL_Window *window; static bool running = true;
static Box dirty[24]; static int dirties;
static double drawn_at;
void answered(void *data);
int numbers_main(char **v);

void tell(int kind, int code, void *data) { SDL_Event e = {0}; e.type = EVENT + (u32)kind; e.user.code = code; e.user.data1 = data; SDL_PushEvent(&e); }
void stain(Box b) {
  if (!SCREEN) return;
  b = cut(b, box(0, 0, SCREEN->w, SCREEN->h));
  if (empty(b)) return;
  for (int i = 0; i < dirties;) {   // boxes that touch become one
    if (empty(cut(dirty[i], b))) { i++; continue; }
    b = both(dirty[i], b); dirty[i] = dirty[--dirties]; i = 0;
  }
  if (dirties == countof(dirty)) { dirty[0] = both(dirty[0], b); return; }
  dirty[dirties++] = b;
}
static Board *const boards[] = {&WPPOP, &NOTES, &LEGEND, &ZOOMBAR, &AREAKEY, &PILLBOX, &STATUS, &LIST, &CARD, &TAG, &LAYERBOX, &SHOWSIDE, &CORNER[0], &CORNER[1], &REPLAY, &HUD, &SIDE, &VIDPOP, &MENU, &DIALOG, &TIP, &LABEL};   // the last one on top
static void compose(Box c) {
  pic_clear(SCREEN, &c, 0xff000000 | T.chart);
  map_draw(c); areas_draw(c); edit_draw(c);
  thing_draw(&SEL_T, c); thing_draw(&HOVER_T, c);
  aircraft_draw(c);
  thing_draw(&TARGET_T, c); thing_draw(&UAV_T, c);
  graph_draw(c); thing_draw(&GRAPH_UAV, c);
  for (int i = 0; i < countof(boards); i++) thing_draw(&boards[i]->t, c);
}
static void frame(void) {
  static SDL_Rect r[24];
  SDL_Surface *to = SDL_GetWindowSurface(window);
  if (!to || to->w != SCREEN->w || to->h != SCREEN->h) { dirties = 0; return; }   // its size is changing: an event follows
  bool same = to->format->BytesPerPixel == 4 && to->format->Rmask == 0xff0000 && to->format->Bmask == 0xff;
  static SDL_Surface *mine; static u32 *of;
  if (!same && of != SCREEN->px) { SDL_FreeSurface(mine); of = SCREEN->px; mine = SDL_CreateRGBSurfaceFrom(of, SCREEN->w, SCREEN->h, 32, SCREEN->w * 4, 0xff0000, 0xff00, 0xff, 0); }
  int n = dirties;
  memcpy(r, dirty, n * sizeof *r); dirties = 0;   // what is stained while drawing is for the next picture
  for (int i = 0; i < n; i++) {
    Box b = r[i];
    compose(b);
    if (!same) SDL_BlitSurface(mine, &b, to, &(SDL_Rect){b.x, b.y, 0, 0});
    else for (int y = b.y; y < b.y + b.h; y++) memcpy((u8 *)to->pixels + (size_t)y * to->pitch + b.x * 4, SCREEN->px + (size_t)y * SCREEN->w + b.x, b.w * 4u);
  }
  if (n) SDL_UpdateWindowSurfaceRects(window, r, n);
}

// ---- sizes
void name_seen(void) { char t[200]; snprintf(t, sizeof t, *NAME ? "%s · uavmap" : "uavmap", NAME); SDL_SetWindowTitle(window, t); }
static double wanted_size(void) {
  const char *e = SDL_getenv("UAVMAP_SCALE");
  double k = e ? atof(e) : S.size;
  if (k <= 0) {
#ifdef _WIN32
    float dpi = 96;
    SDL_GetDisplayDPI(maxi(0, SDL_GetWindowDisplayIndex(window)), &dpi, NULL, NULL);
    k = floor(dpi / 96 * 4 + .5) / 4;
#else
    e = SDL_getenv("GDK_SCALE");
    k = e ? atof(e) : 1;
#endif
  }
  return clampd(k, .75, 4);
}
void window_size(void) {   // the window has another size, or everything in it
  int w, h;
  SDL_GetWindowSize(window, &w, &h);
  SDL_Surface *s = SDL_GetWindowSurface(window);
  if (s) { w = s->w; h = s->h; }
  if (w < 1 || h < 1) return;
  K = wanted_size();
  pic_fit(&SCREEN, w, h);
  int side = S.side ? (int)(320 * K) : 0, chart = S.graph && h > 430 * K ? (int)(230 * K) : 0;
  SIDEBOX = box(0, 0, side, h); CHART = box(side, h - chart, maxi(1, w - side), chart); MAPBOX = box(side, 0, maxi(1, w - side), maxi(1, h - chart));
  dirties = 0; stain(box(0, 0, w, h));
  map_fitbox(); graph_stale(); ui_layout();
}
void window_full(void) { SDL_SetWindowFullscreen(window, S.full ? SDL_WINDOW_FULLSCREEN_DESKTOP : 0); }
void window_title(const char *t) { SDL_SetWindowTitle(window, t); }
static void icon_here(Reply r, J *j, void *with) {
  (void)j; (void)with;
  int w, h;
  u8 *b = r.status == 200 ? png_read(r.body, r.n, &w, &h) : NULL;
  if (!b) return;
  SDL_Surface *s = SDL_CreateRGBSurfaceWithFormatFrom(b, w, h, 32, w * 4, SDL_PIXELFORMAT_RGBA32);
  SDL_SetWindowIcon(window, s); SDL_FreeSurface(s); free(b);
}
void window_quit(void) { running = false; }
void map_seen(void) {   // the map shows another place: what lies on it moves along
  uav_moved(); target_moved(); edit_moved(); aircraft_moved(); ui_zoom(); graph_leave(); roof_leave();
  if (SELECTED >= 0 && SHOWN && SELECTED < M->n) { double x, y; map_xy(M->lat[SELECTED], M->lon[SELECTED], &x, &y); SEL_T.clip = MAPBOX; if (SEL_T.p) thing_put(&SEL_T, true, x - SEL_T.p->w / 2., y - SEL_T.p->h / 2.); }
  else thing_put(&SEL_T, false, 0, 0);
}

// ---- the mouse
static enum { D_NONE, D_MAP, D_HUD, D_SIZE_X, D_SIZE_Y, D_SIZE, D_ZOOM, D_SEEK, D_TARGET, D_CHART, D_TEXT, D_SIDE, D_BOX, D_WP } drag;
static int from_x, from_y, last_x, last_y; static bool moved, on_map; static int grabbed; static double grab_x, grab_y, grab_s;
static Board *board_at(int x, int y) { for (int i = countof(boards) - 3; i >= 0; i--) if (boards[i] != &NOTES && board_hit(boards[i], x, y) >= 0) return boards[i]; return NULL; }
static void redraw_board(Board *b) {
  if (b == &SIDE) side_again(); else if (b == &VIDPOP) vid_again(); else if (b == &WPPOP) edit_again(); else if (b == &DIALOG) dialog_again(); else if (b == &LAYERBOX || b == &SHOWSIDE || b == &CORNER[0] || b == &CORNER[1]) ui_chrome(); else if (b == &LIST) ui_list(); else if (b == &CARD) card_draw(); else if (b == &HUD) hud_draw(); else if (b == &REPLAY) ui_replay();
  else if (b == &MENU) ui_menu_again(); else if (b == &STATUS) aircraft_tick();
}
static double tip_at; static char tip_text[1400]; static const char *tip_of; static int tip_x, tip_y;
static void hovering(Board *on, int x, int y) {
  static Board *was;
  const Zone *z = on ? board_zone_at(on, x, y) : NULL;
  int h = on ? board_hit(on, x, y) : -1;
  if (was && was != on) { was->hot = -1; redraw_board(was); }
  if (on && on->hot != h) { on->hot = h; redraw_board(on); }
  was = on;
  if (z && z->tip && *z->tip && (z->tip != tip_of || !*tip_text)) { snprintf(tip_text, sizeof tip_text, "%s", z->tip); tip_of = z->tip; tip_at = now_s() + .6; ui_label(NULL, 0, 0); }
  if (!z || !z->tip) { if (*tip_text) ui_label(NULL, 0, 0); *tip_text = 0; }
  tip_x = x; tip_y = y;
}
static bool target_there(int x, int y) { return S.have_target && TARGET_T.on && TARGET_T.p && hypot(x - TARGET_T.x - TARGET_T.p->w / 2., y - TARGET_T.y - TARGET_T.p->h / 2.) < 15 * K; }
static int peak_there(int x, int y) {
  if (!SHOWN) return -1;
  for (int k = 0; k < W->towers; k++) { double px, py; map_xy(W->tower[k].lat, W->tower[k].lon, &px, &py); if (fabs(px - x) < 11 * K && fabs(py - y) < 12 * K) return W->tower[k].peak; }
  return -1;
}
static bool in(Box b, int x, int y) { return x >= b.x && y >= b.y && x < b.x + b.w && y < b.y + b.h; }
static void zoom_drag(int x) { double z = ZOOM_BAR_MIN + clampd((x - ZOOMBAR.t.x - 56 * K) / (138 * K), 0, 1) * (ZOOM_MAX - ZOOM_BAR_MIN); map_zoom(z, MAPBOX.x + MAPBOX.w / 2., MAPBOX.y + MAPBOX.h / 2.); map_seen(); }
static void seek_drag(int x) { double a = REPLAY.t.p->w / K; SEEK = clampd((x - REPLAY.t.x - 111 * K) / ((a - 204) * K), 0, 1) * fmax(ST.rec.dur, 0); ui_replay(); }
static void press(const SDL_MouseButtonEvent *e) {
  int x = MOUSE_X = e->x, y = MOUSE_Y = e->y;
  side_flush(); vid_flush(); edit_flush();
  Board *b = board_at(x, y);
  bool twice = e->clicks == 2 && on_map; on_map = false;     // the second click of a double click that began on a line of the menu does not count
  if (DIALOG.t.on && b != &DIALOG) return;   // the question first
  Zone z_ = {0}; const Zone *z = b ? board_zone_at(b, x, y) : NULL;
  if (z) { z_ = *z; z = &z_; }         // what follows may draw the board again
  if (FOCUS && !(z && (z->act == A_FIELD ? z->arg : z->act == A_SPIN ? z->arg / 2 : 0) == FOCUS)) form_leave();
  if (MENU_OPEN && b != &MENU) { bool own = z && (z->act == A_SELECT ? MENU_OPEN == M_SELECT && z->arg == CHOOSING : z->act == A_LAYERS && MENU_OPEN == M_LAYERS); ui_menu(M_NONE, 0, 0); if (own || !b) return; }
  from_x = last_x = x; from_y = last_y = y; moved = false; drag = D_NONE;
  ui_label(NULL, 0, 0);
  if (b) {
    if (e->button != SDL_BUTTON_LEFT || !z) return;
    if (b == &MENU && MENU_OPEN == M_PLACE) ui_menu(M_NONE, 0, 0);
    switch (z->act) {
      case A_HUD_MOVE: drag = D_HUD; grab_x = S.hud_x; grab_y = S.hud_y; break;
      case A_HUD_SIZE_X: case A_HUD_SIZE_Y: case A_HUD_SIZE: drag = z->act == A_HUD_SIZE_X ? D_SIZE_X : z->act == A_HUD_SIZE_Y ? D_SIZE_Y : D_SIZE; grab_s = S.hud_scale; break;
      case A_ZOOM: if (!z->arg) { drag = D_ZOOM; zoom_drag(x); } break;
      case A_FIELD: form_press(b, z, x, y, e->clicks); drag = D_TEXT; break;
      case A_SPIN: form_spin(z->arg / 2, z->arg & 1 ? -1 : 1); break;
      case A_SELECT: ui_choices(z->arg, b, z->b); break;
      case A_SIDE_SCROLL: drag = D_SIDE; grab_y = side_scrolled(); break;
      case A_SEEK: drag = D_SEEK; seek_drag(x); break;
      default: act(z->act, z->arg);
    }
    return;
  }
  if (in(CHART, x, y)) { int i = graph_sample(x); if (e->button == SDL_BUTTON_LEFT && i >= 0) select_sample(i); return; }
  if (!in(MAPBOX, x, y)) return;
  double lat, lon;
  map_place(x, y, &lat, &lon);
  if (e->button == SDL_BUTTON_MIDDLE) { set_target(true, lat, lon); settings_changed(false); return; }
  if (e->button == SDL_BUTTON_RIGHT) {
    if (target_there(x, y)) { set_target(false, 0, 0); settings_changed(false); return; }
    PLACE_LAT = lat; PLACE_LON = lon; ui_menu(M_PLACE, x, y); return;
  }
  if (e->button != SDL_BUTTON_LEFT) return;
  if (BOXING) { drag = D_BOX; return; }
  if (PICKING) { PICKING = false; side_again(); app_new_home(lat, lon); return; }
  if (target_there(x, y)) { drag = D_TARGET; return; }
  grabbed = edit_wp_at(x, y);
  if (grabbed >= 0) { double wx, wy; int n; const Wp *w = edit_list(&n) + grabbed; map_xy(w->lat, w->lon, &wx, &wy); grab_x = wx - x; grab_y = wy - y; drag = D_WP; return; }
  on_map = true;
  if (twice && peak_there(x, y) < 0) { edit_close(); edit_add_here(lat, lon); on_map = false; return; }
  drag = D_MAP;
}
static void move(int x, int y, u32 buttons) {
  MOUSE_X = x; MOUSE_Y = y;
  int dx = x - last_x, dy = y - last_y;
  if (drag && !buttons) drag = D_NONE;
  if (!moved && drag && hypot(x - from_x, y - from_y) >= 3) moved = true;
  double lat, lon, la, lo;
  switch (drag) {
    case D_TEXT: if (moved) form_drag(x, y); break;
    case D_SIDE: side_scroll_to(grab_y + side_scroll_by(y - from_y)); break;
    case D_BOX: if (moved) { map_place(from_x, from_y, &la, &lo); map_place(x, y, &lat, &lon); box_drawn(la, lo, lat, lon, false); } break;
    case D_MAP: if (!moved) return; if (dx || dy) { map_drag(dx, dy); map_seen(); } break;
    case D_HUD: S.hud_x = grab_x + (x - from_x) / K; S.hud_y = grab_y + (y - from_y) / K; ui_hud_place(false); break;
    case D_SIZE_X: case D_SIZE_Y: case D_SIZE: {
      double w = 300 * grab_s, h = hud_height(grab_s) / K, a = (w + (x - from_x) / K) / w, b_ = (h + (y - from_y) / K) / h;
      S.hud_scale = clampd(grab_s * (drag == D_SIZE_X ? a : drag == D_SIZE_Y ? b_ : (a + b_) / 2), .6, 3); ui_hud_place(true); break; }
    case D_ZOOM: zoom_drag(x); break;
    case D_SEEK: seek_drag(x); break;
    case D_WP: if (moved) edit_drag(grabbed, x + grab_x, y + grab_y); break;
    case D_TARGET: if (moved) { map_place(x, y, &lat, &lon); set_target(true, lat, lon); } break;
    default: {
      Board *b = board_at(x, y);
      hovering(b, x, y);
      if (!b && graph_hover(x, y)) { roof_leave(); break; }
      graph_leave();
      static int over = -1; int wp = !b && !buttons && in(MAPBOX, x, y) ? edit_wp_at(x, y) : -1; char name[40];
      if (wp >= 0) { roof_leave(); ui_label(edit_wp_name(wp, name, sizeof name), x, y); over = wp; break; }
      if (over >= 0) { over = -1; ui_label(NULL, 0, 0); }
      if (!b && in(MAPBOX, x, y)) roof_at(x, y, buttons != 0); else roof_leave();
    }
  }
  last_x = x; last_y = y;
}
static void release(const SDL_MouseButtonEvent *e) {
  if (e->button != SDL_BUTTON_LEFT) return;
  int was = drag; drag = D_NONE;
  if (was == D_SEEK) act(A_SEEK, 0);
  if (was == D_BOX && moved) { double a, b, c, d; map_place(from_x, from_y, &a, &b); map_place(e->x, e->y, &c, &d); box_drawn(a, b, c, d, true); return; }
  if (was == D_HUD || was == D_SIZE || was == D_SIZE_X || was == D_SIZE_Y || was == D_TARGET || (was == D_MAP && moved)) settings_changed(false);
  if (was == D_WP) { if (moved) edit_drop(); else edit_click(grabbed); return; }
  if (was == D_MAP && !moved) { edit_close(); int k = peak_there(e->x, e->y), a = area_label(e->x, e->y); if (k >= 0) pick_peak(k); else if (a >= 0) act(A_AREA_FIT, a); else if (S.coords) { map_place(e->x, e->y, &PLACE_LAT, &PLACE_LON); act(A_COPY, 0); } }
}
static void wheel(const SDL_MouseWheelEvent *e) {
  int x, y; SDL_GetMouseState(&x, &y);
#if SDL_VERSION_ATLEAST(2, 26, 0)
  if (e->mouseX || e->mouseY) { x = e->mouseX; y = e->mouseY; }
#endif
  static double sum, at;   // half a zoom level a notch
  double by = e->preciseY ? e->preciseY : e->y;
  if (DIALOG.t.on || ui_wheel(x, y, by)) return;
  if (edit_wheel(x, y, by)) return;
  if (vid_wheel(x, y, by) || side_wheel(x, y, by)) { if (MENU_OPEN) ui_menu(M_NONE, 0, 0); return; }
  if (board_at(x, y) || !in(MAPBOX, x, y)) return;
  if (now_s() - at > .5 || sum * by < 0) sum = 0;
  at = now_s(); sum += by;
  int n = (int)sum;
  if (!n) return;
  sum -= n; map_zoom(V.zoom + n * .5, x, y); map_seen();
}
static void key(const SDL_KeyboardEvent *e) {
  int k = e->keysym.sym;
  double cx = MAPBOX.x + MAPBOX.w / 2., cy = MAPBOX.y + MAPBOX.h / 2.;
  if (DIALOG.t.on) { if (k == SDLK_ESCAPE) dialog_answer(false); if (k == SDLK_RETURN || k == SDLK_KP_ENTER) dialog_answer(true); return; }
  if (form_key(k, e->keysym.mod)) return;
  if (k == SDLK_ESCAPE) { if (edit_dragged() >= 0) { edit_drag_off(); drag = D_NONE; } else if (WPPOP.t.on && !MENU_OPEN) edit_close(); else if (BOXING) box_cancel(); else if (VIDPOP.t.on && !MENU_OPEN) vid_toggle(); else if (MENU_OPEN) ui_menu(M_NONE, 0, 0); else if (PICKING) { PICKING = false; side_again(); } else if (CHOSEN >= 0) pick_peak(CHOSEN); else if (S.full) act(A_FULL, 0); }
  if (k == SDLK_F11) act(A_FULL, 0);
  if (k == SDLK_PLUS || k == SDLK_KP_PLUS || k == SDLK_EQUALS) { map_zoom(V.zoom + .5, cx, cy); map_seen(); }
  if (k == SDLK_MINUS || k == SDLK_KP_MINUS) { map_zoom(V.zoom - .5, cx, cy); map_seen(); }
  if (k == SDLK_LEFT || k == SDLK_RIGHT || k == SDLK_UP || k == SDLK_DOWN) { int s = (int)(80 * K); map_drag(k == SDLK_LEFT ? s : k == SDLK_RIGHT ? -s : 0, k == SDLK_UP ? s : k == SDLK_DOWN ? -s : 0); map_seen(); }
  if (e->repeat) return;
  if (k == SDLK_s && e->keysym.mod & KMOD_CTRL) { act(A_SAVE, 0); return; }
  if (k == SDLK_f) act(A_FIT, 0);
  if (k == SDLK_c) act(A_CENTRE, 0);
  if (k == SDLK_SPACE && ST.rec.on) act(A_PLAY, 0);
}
static void event(const SDL_Event *e) {
  if (e->type >= EVENT && e->type < EVENT + EV_KINDS) {
    switch (e->type - EVENT) {
      case EV_FEED: feed_message(); break;
      case EV_TILES: map_tiles(); break;
      case EV_JOB: app_job(e->user.code, e->user.data1); break;
      case EV_VIDEO: video_event(e->user.code); break;
      case EV_REPLY: answered(e->user.data1); break;
    }
    return;
  }
  if (e->type == SDL_QUIT) { running = false; return; }
  if (video_window_event(e) || panel_window_event(e)) return;
  // a window that closed still says "hidden" when it is gone: not for the main window, whose panel would show no video any more
  if (e->type != SDL_DROPFILE && e->window.windowID && e->window.windowID != SDL_GetWindowID(window)) return;
  switch (e->type) {
    case SDL_WINDOWEVENT:
      video_main_window(e->window.event);
      if (e->window.event == SDL_WINDOWEVENT_CLOSE) running = false;
      if (e->window.event == SDL_WINDOWEVENT_SIZE_CHANGED || e->window.event == SDL_WINDOWEVENT_DISPLAY_CHANGED) { window_size(); map_seen(); }
      if (e->window.event == SDL_WINDOWEVENT_EXPOSED && SCREEN) stain(box(0, 0, SCREEN->w, SCREEN->h));
      if (e->window.event == SDL_WINDOWEVENT_LEAVE) { graph_leave(); roof_leave(); hovering(NULL, 0, 0); }
      break;
    case SDL_MOUSEBUTTONDOWN: press(&e->button); break;
    case SDL_MOUSEBUTTONUP: release(&e->button); break;
    case SDL_MOUSEMOTION: move(e->motion.x, e->motion.y, e->motion.state); break;
    case SDL_MOUSEWHEEL: wheel(&e->wheel); break;
    case SDL_KEYDOWN: key(&e->key); break;
    case SDL_TEXTINPUT: if (!DIALOG.t.on) form_text(e->text.text); break;
    case SDL_DROPFILE: app_open_file(e->drop.file); SDL_free(e->drop.file); break;
  }
}

// ---- tests: a list of steps (--steps FILE): wait S, move X Y, click X Y [button], drag X Y X2 Y2, wheel N, key NAME, type TEXT, open FILE, import FILE, save FILE (Save mission, to that file), twice X Y (a double click), wp N (click waypoint N, from 0), wpdrag N DX DY, wptwice N DX DY, told FILE (what it says, once all is worked out), shot FILE, video FILE (the video's own window), delay FILE (measure the video's delay; the second time: write it there), panel FILE (the flight panel's), panelsize W H, size W H, quit
static char **step; static int steps, step_at; static double step_due;
static void steps_read(const char *f) {
  size_t n; char *t = SDL_LoadFile(f, &n);
  if (!t) return;
  for (char *r = strtok(t, "\r\n"); r; r = strtok(NULL, "\r\n")) { step = grow(step, (steps + 1) * sizeof *step); step[steps++] = r; }
}
static int clicks = 1;
static void mouse(int type, int x, int y, int b) {
  SDL_Event e = {0}; e.type = (u32)type;
  if (type == SDL_MOUSEMOTION) { e.motion.x = x; e.motion.y = y; e.motion.state = (u32)b; } else { e.button.x = x; e.button.y = y; e.button.button = (u8)b; e.button.clicks = (u8)clicks; }
  e.motion.windowID = SDL_GetWindowID(window);
  event(&e);
}
static void press_on(int act_, int arg) {   // a click in the middle of a button, wherever it is now
  if (dirties) frame();
  for (int i = countof(boards) - 1; i >= 0; i--) for (int k = 0; boards[i]->t.on && k < boards[i]->zones; k++) {
    const Zone *z = &boards[i]->zone[k];
    if (z->act != act_ || z->arg != arg || z->b.w < 1 || z->b.h < 1) continue;
    int x = (int)boards[i]->t.x + z->b.x + z->b.w / 2, y = (int)boards[i]->t.y + z->b.y + z->b.h / 2;
    mouse(SDL_MOUSEMOTION, x, y, 0); mouse(SDL_MOUSEBUTTONDOWN, x, y, 1); mouse(SDL_MOUSEBUTTONUP, x, y, 1); return;
  }
  logf_("nothing to press: %d %d", act_, arg);
}
static double steps_do(void) {   // -> when to go on
  while (step_at < steps && now_s() >= step_due) {
    if ((edit_busy() || !app_ready() || (!strncmp(step[step_at], "told", 4) && app_busy())) && now_s() < step_due + 20) return now_s() + .02;   // the next step comes when the one before has worked, also on a slow computer
    side_flush(); vid_flush(); edit_flush();
    char what[20] = "", file[300] = ""; double a = 0, b = 0, c = 0, d = 0;
    const char *r = step[step_at++];
    sscanf(r, "%19s", what);
    int n = sscanf(r, "%*s %lf %lf %lf %lf", &a, &b, &c, &d);
    sscanf(r, "%*s %299[^\n]", file);
    if (!strcmp(what, "wait")) step_due = now_s() + a;
    if (!strcmp(what, "move")) mouse(SDL_MOUSEMOTION, (int)a, (int)b, 0);
    if (!strcmp(what, "click")) { int k = n > 2 ? (int)c : 1; mouse(SDL_MOUSEMOTION, (int)a, (int)b, 0); mouse(SDL_MOUSEBUTTONDOWN, (int)a, (int)b, k); mouse(SDL_MOUSEBUTTONUP, (int)a, (int)b, k); }
    if (!strcmp(what, "drag")) {
      mouse(SDL_MOUSEBUTTONDOWN, (int)a, (int)b, 1);
      for (int i = 1; i <= 20; i++) { mouse(SDL_MOUSEMOTION, (int)(a + (c - a) * i / 20), (int)(b + (d - b) * i / 20), 1); if (dirties) frame(); }
      mouse(SDL_MOUSEBUTTONUP, (int)c, (int)d, 1);
    }
    if (!strcmp(what, "wp") || !strcmp(what, "wpdrag") || !strcmp(what, "wptwice")) {   // the same at waypoint A, or from it
      int count; const Wp *w = edit_list(&count); double px, py; char line_[80];
      if ((int)a >= count) { logf_("no waypoint %d", (int)a); continue; }
      map_xy(w[(int)a].lat, w[(int)a].lon, &px, &py); px = lround(px); py = lround(py);
      if (what[2] == 0) say_to(line_, sizeof line_, "click %.0f %.0f", px, py); else if (what[2] == 'd') say_to(line_, sizeof line_, "drag %.0f %.0f %.0f %.0f", px, py, px + b, py + c); else say_to(line_, sizeof line_, "twice %.0f %.0f", px + b, py + c);
      step[--step_at] = copy_text(line_); continue;
    }
    if (!strcmp(what, "wheel")) { SDL_Event e = {0}; e.type = SDL_MOUSEWHEEL; e.wheel.y = (int)a; e.wheel.preciseY = (float)a;
#if SDL_VERSION_ATLEAST(2, 26, 0)
      e.wheel.mouseX = (int)b; e.wheel.mouseY = (int)c;
#endif
      event(&e); }
    if (!strcmp(what, "key")) { SDL_Event e = {0}; e.type = SDL_KEYDOWN; e.key.keysym.sym = SDL_GetKeyFromName(file); event(&e); }
    if (!strcmp(what, "type")) form_text(file);
    if (!strcmp(what, "size")) { SDL_SetWindowSize(window, (int)a, (int)b); step_due = now_s() + .3; }
    if (!strcmp(what, "open")) app_open_file(file);
    if (!strcmp(what, "import")) data_import(file);
    if (!strcmp(what, "save")) edit_save(file);
    if (!strcmp(what, "twice")) { mouse(SDL_MOUSEMOTION, (int)a, (int)b, 0); for (clicks = 1; clicks < 3; clicks++) { mouse(SDL_MOUSEBUTTONDOWN, (int)a, (int)b, 1); mouse(SDL_MOUSEBUTTONUP, (int)a, (int)b, 1); } clicks = 1; }
    if (!strcmp(what, "act")) act((int)a, (int)b);
    if (!strcmp(what, "press")) press_on((int)a, (int)b);
    if (!strcmp(what, "shot") && SCREEN) {
      if (dirties) frame();
      SDL_Surface *s = SDL_CreateRGBSurfaceFrom(SCREEN->px, SCREEN->w, SCREEN->h, 32, SCREEN->w * 4, 0xff0000, 0xff00, 0xff, 0);
      if (SDL_SaveBMP(s, file)) logf_("no picture written: %s", SDL_GetError());
      SDL_FreeSurface(s);
    }
    if (!strcmp(what, "told")) {       // what it says now: the banner, the line of sight and its rays
      SDL_RWops *f = SDL_RWFromFile(file, "wb"); Str s = {0};
      add(&s, "%s\n%s\n%d\n", BANNER, LOS_SAYS, W && W->L ? W->L->rays : -1);
      if (f) { SDL_RWwrite(f, s.s, 1, s.n); SDL_RWclose(f); }
      free(s.s);
    }
    if (!strcmp(what, "video")) video_shot(file);
    if (!strcmp(what, "delay")) video_late(file);
    if (!strcmp(what, "panel")) panel_shot(file);
    if (!strcmp(what, "panelsize")) { panel_size((int)a, (int)b); step_due = now_s() + .8; }
    if (!strcmp(what, "quit")) running = false;
  }
  return step_at < steps ? step_due : 0;
}

int main(int argc, char **argv) {
  const char *stamp = STAMP;
  bool look = false;
  if (argc > 1 && !strcmp(argv[1], "--numbers")) { if (argc > 9) PORT = atoi(argv[9]); net_start(); return argc < 9 ? 2 : numbers_main(argv + 2); }
  if (argc > 1 && !strcmp(argv[1], "--delay")) return delay_main();
  for (int i = 1; i < argc; i++) {
    if (!strcmp(argv[i], "--port") && i + 1 < argc) PORT = atoi(argv[++i]);
    else if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps_read(argv[++i]);
    else if (!strcmp(argv[i], "--version")) look = true;
  }
  if (look) { printf("%s\n", stamp); return 0; }
  SDL_SetHint(SDL_HINT_FRAMEBUFFER_ACCELERATION, "0");   // no graphics card needed: the picture is made here
  SDL_SetHint(SDL_HINT_WINDOWS_DPI_AWARENESS, "permonitorv2");
  SDL_SetHint(SDL_HINT_MOUSE_FOCUS_CLICKTHROUGH, "1");
  SDL_setenv("SDL_VIDEO_X11_WMCLASS", "uavmap-window", 0); SDL_SetHint(SDL_HINT_APP_NAME, "uavmap");
  if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS)) { logf_("no screen: %s", SDL_GetError()); return 2; }
  EVENT = SDL_RegisterEvents(EV_KINDS);
  net_start(); fonts_start(); theme_set(false);
  app_start();                         // asks what is open; the window comes with it
  SDL_Rect room = {0, 0, 1280, 800};
  SDL_GetDisplayUsableBounds(0, &room);
  window = SDL_CreateWindow("uavmap", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED, mini(1440, room.w - 40), mini(880, room.h - 60), SDL_WINDOW_RESIZABLE | SDL_WINDOW_ALLOW_HIGHDPI);
  if (!window) { logf_("no window: %s", SDL_GetError()); return 2; }
  SDL_SetWindowMinimumSize(window, 640, 400);
  ask("GET", "/icon-window.png", NULL, icon_here, NULL);
  if (S.full) window_full();
  map_start(); window_size(); aircraft_start(); feed_start();
  SDL_EventState(SDL_DROPFILE, SDL_ENABLE);
  while (running) {
    double now = now_s(), next = now + 1, w;
    #define WAKE(f) if ((w = f) > 0 && w < next) next = w
    WAKE(app_wake()); WAKE(edit_wake()); WAKE(data_wake()); WAKE(map_wake()); WAKE(roof_wake()); WAKE(aircraft_wake()); WAKE(video_wake()); WAKE(panel_window_wake()); WAKE(steps_do());
    if (*tip_text && tip_at) WAKE(tip_at);
    if (dirties) WAKE(fmax(now, drawn_at + 1. / 62));   // not more pictures than a screen shows
    SDL_Event e;
    int ms = (int)ceil(clampd(next - now, 0, 1) * 1000);
    if (ms ? SDL_WaitEventTimeout(&e, ms) : SDL_PollEvent(&e)) { int many = 0; do event(&e); while (running && ++many < 500 && SDL_PollEvent(&e)); }
    app_timers(); edit_timers(); data_timers(); map_idle(); aircraft_tick(); video_tick(); panel_window_tick(); roof_answer_wait(); side_flush(); vid_flush(); edit_flush();
    if (*tip_text && tip_at && now_s() >= tip_at) { tip_at = 0; ui_label(tip_text, tip_x, tip_y); }
    if (dirties && now_s() >= drawn_at + 1. / 62 - .001) { drawn_at = now_s(); frame(); }
  }
  panel_window(false); SDL_HideWindow(window);
  app_stop(); map_stop();
  fflush(stdout);
  _Exit(0);                            // threads may still wait for an answer
}
