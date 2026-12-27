// What lies on the map and round it: the list of radio obstacles, legend, zoom bar, line of sight box, replay bar, the
// round buttons, the menus, and the height of the roof under the mouse. The left panel: side.c.
#include "ui.h"
Board LIST, LEGEND, ZOOMBAR, PILLBOX, REPLAY, TAG, MENU, LABEL, NOTES, AREAKEY, LAYERBOX, SHOWSIDE, CORNER[2];
int MENU_OPEN, CHOOSING; double PLACE_LAT, PLACE_LON;
static double wide(void) { return MAPBOX.w / K; }
static double high(void) { return MAPBOX.h / K; }
static void place(Board *b, bool on, double x, double y) { b->t.clip = MAPBOX; thing_put(&b->t, on, MAPBOX.x + x * K, MAPBOX.y + y * K); if (on) thing_new(&b->t); }
void shorten(Page *d, Font f, float size, char *t, size_t cap, double room) {   // … at its end when it is too long (cap: the bytes of t)
  if (pwide(d, f, size, t) <= room) return;
  size_t n = strlen(t);
  while (n > 1) {
    do n--; while (n && (t[n] & 0xc0) == 0x80);
    if (n + 4 > cap) continue;   // "…" is 3 bytes, and the end
    memcpy(t + n, "…", 4);
    if (pwide(d, f, size, t) <= room) return;
  }
}

// ---- the radio obstacles, and the point chosen on the graph
static int first_row, rows_seen;
static const char *link_words[] = {"good", "weak", "lost"};
void left_place(void) {   // the list and the card under it, at the left
  double y = PILL != PILL_IDLE || !S.side ? 46 : STATUS.t.on ? 44 : 10;
  if (LIST.t.p && LIST.t.on) { place(&LIST, true, 10, y); y += LIST.t.p->h / K + 6; }
  if (CARD.t.p && shown_card()) place(&CARD, true, 10, y);
}
void ui_list(void) {
  Page d;
  char t[200];
  if (!SHOWN) { place(&LIST, false, 0, 0); left_place(); return; }
  int n = W->peaks;
  if (!S.list_open) {
    int k = mini(4, n);
    double w = 34 + 19 * k + (n > 4 ? 26 : 0);
    board_start(&LIST, w, 26, &d);
    pround(&d, 0, 0, w, 26, 6, T.card, .95, T.card_line, 1);
    for (int i = 0; i < k; i++) draw_triangle(d.p, (6 + 9 + 19 * i) * K, 14 * K, 16 * K, i + 1);
    if (n > 4) ptext(&d, SANS, 11, 8 + 19 * k, 17, T.soft, LEFT, say_to(t, sizeof t, "+%d", n - 4));
    board_zone(&LIST, 0, 0, w, 26, A_FOLD_LIST, 0, "Show the radio obstacle list");
    button(&d, w - 27, 4, 22, 18, "+", 13, false, hot(&LIST, A_FOLD_LIST, 0));
    LIST.t.on = true; left_place(); return;
  }
  bool sel = SELECTED >= 0;
  double foot = high() - 160 - 67 - 6 - 46;   // room above the card
  rows_seen = maxi(1, mini(maxi(1, n), (int)((foot - 26 - (sel ? 38 : 0)) / 36)));
  first_row = maxi(0, mini(first_row, n - rows_seen));
  char say[8][200]; int says = 0; double more = 0;   // what is said when there is none: as many lines as it takes
  if (!n) {
    static Pic *ruler; pic_fit(&ruler, 4, 4); Page q = {ruler, K, 0, 0};
    says = wrap(&q, SANS, 11, !W->L ? (*LOS_SAYS ? LOS_SAYS : "waiting for line of sight") : W->unknown ? "terrain coverage incomplete" : "no building ruins the radio link here", 234, say, countof(say));
    more = 15 * maxi(0, says - 1);
  }
  double w = 250, h = 23 + 36 * rows_seen + 3 + more + (sel ? 37 : 0);
  board_start(&LIST, w, h, &d);
  pround(&d, 0, 0, w, h, 6, T.card, .95, T.card_line, 1);
  ptext(&d, SANS, 11, 7, 17, T.soft, LEFT, n ? say_to(t, sizeof t, "Worst for radio: %d", n) : "Worst for radio");
  button(&d, 221, 4, 22, 18, "–", 13, false, hot(&LIST, A_FOLD_LIST, 0));
  board_zone(&LIST, 221, 4, 22, 18, A_FOLD_LIST, 0, "Hide the radio obstacle list");
  for (int i = 0; i < says; i++) ptext(&d, SANS, 11, 9, 45 + 15 * i, T.soft, LEFT, say[i]);
  for (int r = 0; r < rows_seen && n; r++) {
    int k = first_row + r;
    const Peak *o = W->peak + k;
    double y = 23 + 36 * r;
    if (CHOSEN == k) pround(&d, 7, y, 236, 36, 0, LIGHT ? 0xf3e5f5 : 0x3a2a40, 1, PEAK, 1);
    else if (hot(&LIST, A_PEAK, k)) prect(&d, 7, y, 236, 36, LIGHT ? 0xf0f0f0 : 0x2a2a2a, 1);
    if (r) prect(&d, 7, y, 236, 1, T.row_line, 1);
    draw_triangle(d.p, 20 * K, (y + (o->towers > 1 ? 13 : 17)) * K, 22 * K, k + 1);
    if (o->towers > 1) ptext(&d, SANS, 10, 20, y + 32, T.soft, MIDDLE, say_to(t, sizeof t, "×%d", o->towers));   // its buildings
    ptext(&d, MONO, 16, 39, y + 19, T.ink, LEFT, say_to(t, sizeof t, "−%.0f dB", floor(o->db + .5)));
    double x = 39 + pwide(&d, MONO, 16, t) + 8;
    ptext(&d, MONO, 11, x, y + 19, T.ink, LEFT, say_to(t, sizeof t, "%.2f km", o->len / 1000)); x += pwide(&d, MONO, 11, t);
    ptext(&d, SANS, 11, x, y + 19, T.soft, LEFT, " · fly "); x += pwide(&d, SANS, 11, " · fly ");
    ptext(&d, SANS, 11, x, y + 19, T.ok, LEFT, o->fix == INFINITY ? "> 1000 m" : say_to(t, sizeof t, "≥ %.0f m", floor(o->fix + .5)));
    u32 track = LIGHT ? 0xdddddd : 0x333333;
    pround(&d, 39, y + 27, 202, 6, 2, track, 1, 0, 0);
    double all = M->d[M->n - 1] > 0 ? M->d[M->n - 1] : 1;
    for (int c = 0; c < 2; c++) for (int i = 0; i < (c ? o->gones : o->weaks); i++) {   // dashes and dots, as on the route; lost on top
      Run q = (c ? o->gone : o->weak)[i];
      double x0 = 39 + fmin(202 * q.from / all, 196), wide = fmin(fmax(6, 202 * (q.to - q.from) / all), 241 - x0);
      if (!c) { for (double at = 0; at < wide; at += 9) prect(&d, x0 + at, y + 28.5, fmin(6, wide - at), 3, T.line[0], 1); continue; }
      prect(&d, x0, y + 27, wide, 6, track, 1);
      int dots = maxi(1, (int)((wide + .01) / 3));
      for (int k = 0; k < dots; k++) { plutovg_canvas_new_path(d.p->g); plutovg_canvas_circle(d.p->g, (float)((x0 + 1.5 + (dots > 1 ? k * (wide - 3) / (dots - 1) : 0)) * K), (float)((y + 30) * K), (float)(.85 * K)); ink(d.p->g, T.line[0], 1); plutovg_canvas_fill(d.p->g); }
    }
    board_zone(&LIST, 7, y, 236, 36, A_PEAK, k, "Click: show the area it ruins on the map (click again or Esc to hide)");
  }
  if (n > rows_seen) { double all = 36 * rows_seen - 4, bar = fmax(14, all * rows_seen / n); pround(&d, 244, 25 + (all - bar) * first_row / (n - rows_seen), 3, bar, 1.5, 0x888888, 1, 0, 0); }
  if (sel) {
    double y = h - 38; int i = SELECTED;
    prect(&d, 7, y, 236, 1, LIGHT ? 0x999999 : 0x666666, 1);
    plutovg_canvas_t *g = d.p->g;
    plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)(20 * K), (float)((y + 18) * K), (float)(7.5 * K)); ink(g, LIGHT ? 0x424242 : 0xffffff, 1); plutovg_canvas_set_line_width(g, (float)(2.3 * K)); plutovg_canvas_stroke(g);
    ptext(&d, MONO, 15, 39, y + 17, T.ink, LEFT, say_to(t, sizeof t, "%.0f m", floor(W->plan[i] + .5)));
    if (known(W->clr[i])) say_to(t, sizeof t, "%s%.0f m", W->clr[i] >= 0 ? "+" : "", floor(W->clr[i] + .5)); else snprintf(t, sizeof t, "?");
    ptext(&d, MONO, 15, 241, y + 17, !known(W->clr[i]) ? T.caution : W->clr[i] < 0 ? T.bad : W->clr[i] < W->c.margin ? T.caution : T.ok, RIGHT, t);
    int c = snprintf(t, sizeof t, "%.2f km · WP%d→%d", M->d[i] / 1000, wp_number(M->leg[i]), wp_number(M->leg[i] + 1));
    if (known(W->obs[i])) c += snprintf(t + c, sizeof t - c, " · obst. %.0f m", floor(W->obs[i] + .5));
    if (W->L && W->link[i] >= 0 && known(W->links[W->link[i]].m)) snprintf(t + c, sizeof t - c, " · radio %d%% %s", link_percent(W->links[W->link[i]].m), link_words[W->lst[i]]);
    shorten(&d, SANS, 11, t, sizeof t, 204); ptext(&d, SANS, 11, 39, y + 31, T.soft, LEFT, t);
    board_zone(&LIST, 7, y, 236, 36, A_SEL, 0, NULL);
  }
  LIST.t.on = true; left_place();
}
void select_sample(int i) {
  if (!SHOWN || i < 0 || i >= M->n) return;
  if (SELECTED >= 0) stain(CHART);
  SELECTED = i; stain(CHART);
  if (!SEL_T.p) {
    int r = (int)ceil(14 * K);
    SEL_T.p = pic_new(2 * r, 2 * r);
    plutovg_canvas_t *g = SEL_T.p->g;
    plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)r, (float)r, (float)(12 * K)); ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, (float)(3 * K)); plutovg_canvas_stroke(g);
  }
  map_look(M->lat[i], M->lon[i], fmax(V.zoom, 18));
  map_seen(); ui_list();
}
void pick_peak(int k) {
  if (!SHOWN || k < 0 || k >= W->peaks) return;
  CHOSEN = CHOSEN == k ? -1 : k;
  map_stale(); ui_list();
  if (CHOSEN < 0) return;
  double (*p)[2] = need((M->n + W->towers) * sizeof *p); int n = 0;
  for (int i = 0; i < W->towers; i++) if (W->tower[i].peak == k) { p[n][0] = W->tower[i].lat; p[n++][1] = W->tower[i].lon; }
  for (int i = 0; i < M->n; i++) if (W->of[i] >= 0 && W->tower[W->of[i]].peak == k) { p[n][0] = M->lat[i]; p[n++][1] = M->lon[i]; }
  // beside the list and the flight panel, not under them, where the map is wide enough
  bool at_right = !S.hud_folded && HUD.t.on && HUD.t.x > MAPBOX.w / 2.;
  double left = 300, right = at_right ? wide() - (HUD.t.x - MAPBOX.x) / K + 40 : 60; bool room = wide() - left - right > 250;
  map_fit((const double (*)[2])p, n, room ? left : 60, 60, room ? right : 60, 60, 18);
  free(p); map_seen();
}

// ---- legend, zoom, line of sight box, what the map shows (its makers)
static u32 height_colour(double x) {   // of the building map
  static const u32 p[] = {0x000000, 0x0000ff, 0x00ffff, 0xffff00, 0xff0000};
  double q = clampd(x, 0, 1) * 4; int k = mini((int)q, 3); u32 c = 0;
  for (int s = 0; s < 24; s += 8) c |= (u32)floor((p[k] >> s & 255) * (1 - (q - k)) + (p[k + 1] >> s & 255) * (q - k) + .5) << s;
  return c;
}
static void ui_legend(void) {
  Page d; char t[12];
  board_start(&LEGEND, 49, 114, &d);
  pround(&d, 0, 0, 49, 114, 0, LIGHT ? 0xffffff : 0x181818, .9, LIGHT ? 0xbbbbbb : 0x444444, 1);
  ptext(&d, MONOB, 11, 7, 15, T.ink, LEFT, "m ASL");
  for (int i = 6; i >= 0; i--) {
    double y = 18 + 13 * (6 - i);
    pround(&d, 7, y + 1, 12, 9, 0, height_colour(i / 6.), 1, 0x666666, 1);
    ptext(&d, MONOB, 11, 22, y + 10, T.ink, LEFT, say_to(t, sizeof t, "%d", 25 * i));
  }
  place(&LEGEND, high() > 260, wide() - 59, 70);
}
void ui_zoom(void) {
  static double z = NONE, k; static bool l; static int w, h, hot_;
  if (z == V.zoom && k == K && l == LIGHT && w == MAPBOX.w && h == MAPBOX.h && hot_ == ZOOMBAR.hot && ZOOMBAR.t.on) return;
  z = V.zoom; k = K; l = LIGHT; w = MAPBOX.w; h = MAPBOX.h; hot_ = ZOOMBAR.hot;
  Page d; char t[12];
  board_start(&ZOOMBAR, 249, 26, &d);
  pround(&d, 0, 0, 249, 26, 4, LIGHT ? 0xffffff : 0x232323, .92, LIGHT ? 0xcccccc : 0x444444, 1);
  ptext(&d, SANS, 12, 11, 17, T.soft, LEFT, "zoom");
  prect(&d, 50, 12, 150, 2, LIGHT ? 0xaaaaaa : 0x777777, 1);
  double x = 56 + 138 * clampd((V.zoom - ZOOM_BAR_MIN) / (ZOOM_MAX - ZOOM_BAR_MIN), 0, 1);
  pround(&d, x - 6, 7, 12, 12, 6, LIGHT ? 0x424242 : 0xe0e0e0, 1, 0, 0);
  ptext(&d, MONO, 12, 238, 17, T.ink, RIGHT, say_to(t, sizeof t, V.zoom == floor(V.zoom) ? "%.0f" : "%.1f", V.zoom));
  board_zone(&ZOOMBAR, 44, 0, 162, 26, A_ZOOM, 0, NULL);
  place(&ZOOMBAR, true, 10, high() - 36);
}
void ui_pill(void) {
  static int was = -1;
  Page d;
  if (PILL == PILL_IDLE) { if (was != PILL) { was = PILL; place(&PILLBOX, false, 0, 0); left_place(); } return; }
  board_start(&PILLBOX, 86, 30, &d);
  pround(&d, 0, 0, 86, 30, 4, LIGHT ? 0xffffff : 0x232323, .92, LIGHT ? 0xcccccc : 0x444444, 1);
  ptext(&d, SANS, 12, 9, 17, T.soft, LEFT, "LOS");
  ptext(&d, MONO, 12, 77, 17, PILL == PILL_FAIL ? T.bad : T.ink, RIGHT, PILL == PILL_FAIL ? "failed" : *PILL_TEXT ? PILL_TEXT : "…");
  prect(&d, 9, 23, 68, 2, LIGHT ? 0xcccccc : 0x555555, 1);
  double a = 0, b = 0, t = fmod(now_s(), 1.4) / 1.4 * 1.4 - .4;
  if (PILL == PILL_DONE) b = 1; else if (PILL == PILL_RUN) b = PILL_PART; else if (PILL == PILL_WAIT) { a = clampd(t, 0, 1); b = clampd(t + .4, 0, 1); }
  if (b > a) prect(&d, 9 + 68 * a, 23, 68 * (b - a), 2, LIGHT ? 0x424242 : 0xe0e0e0, 1);
  place(&PILLBOX, true, S.side ? 10 : 48, 10);
  if ((was == PILL_IDLE) != (PILL == PILL_IDLE) || was < 0) { was = PILL; left_place(); }
  was = PILL;
}
void ui_notes(void) {
  Page d; char t[400] = "";
  if (map_layer_shown(L_STREETS)) snprintf(t, sizeof t, "© OpenStreetMap contributors");
  if (*ST.city && map_layer_shown(L_CITY)) { size_t n = strlen(t); snprintf(t + n, sizeof t - n, "%s%s", n ? " | " : "", ST.city); }
  if (map_layer_shown(L_ROOFS) || map_layer_shown(L_OUTLINES)) { size_t n = strlen(t); snprintf(t + n, sizeof t - n, "%sOpen Buildings (Google)", n ? " | " : ""); }
  if (!*t) { place(&NOTES, false, 0, 0); return; }
  board_start(&NOTES, 10, 10, &d);
  shorten(&d, SANS, 11, t, sizeof t, wide() - 280);
  double w = pwide(&d, SANS, 11, t) + 10;
  board_start(&NOTES, w, 17, &d);
  prect(&d, 0, 0, w, 17, LIGHT ? 0xffffff : 0x181818, .8);
  ptext(&d, SANS, 11, 5, 12.5, LIGHT ? 0x555555 : 0xaaaaaa, LEFT, t);
  place(&NOTES, true, wide() - w, high() - 17);
}

// ---- replay
void ui_replay(void) {
  static char was[500]; char key[500];
  double W_ = wide(), w = HUD.t.p ? HUD.t.p->w / K : 0, hx = (HUD.t.x - MAPBOX.x) / K, hy = (HUD.t.y - MAPBOX.y) / K, hh = HUD.t.p ? HUD.t.p->h / K : 0;
  // beside the flight panel, not over it, and above the zoom bar where it reaches it
  bool in_way = hy + hh > high() - 80;
  double right = W_ - hx - w, from = 0, to = W_;
  if (in_way) { if (hx >= right) to = hx; else from = hx + w; }
  if (to - from < 300) { from = 0; to = W_; }
  double wide_ = fmin(560, fmin(.8 * W_, to - from - 20)), mid = (from + to) / 2, foot = mid - wide_ / 2 < 270 ? 48 : 14;
  snprintf(key, sizeof key, "%d%d|%.1f|%.1f|%g|%d|%.0f %.0f %.0f|%g|%d|%d|%d|%s", ST.rec.on, ST.rec.playing, ST.rec.pos, ST.rec.dur, ST.rec.speed, ST.rec.skipped, wide_, mid, foot, known(SEEK) ? SEEK : -1, REPLAY.hot, LIGHT, MAPBOX.h, ST.rec.file);
  if (!strcmp(key, was) && REPLAY.t.on == ST.rec.on) return;
  memcpy(was, key, sizeof was);
  Page d; char t[100];
  if (!ST.rec.on) { place(&REPLAY, false, 0, 0); place(&TAG, false, 0, 0); return; }
  board_start(&REPLAY, wide_, 49, &d);
  pround(&d, 0, 0, wide_, 49, 8, T.card, .96, T.card_line, 1);
  bool over = hot(&REPLAY, A_PLAY, 0); u32 fill = LIGHT ? (over ? 0xe0e0e0 : 0xeeeeee) : over ? 0x3a3a3a : 0x2c2c2c, edge = LIGHT ? 0xb0b0b0 : 0x555555;
  pround(&d, 13, 9.5, 34, 30, 15, fill, 1, edge, 1); ptext(&d, SANS, 14, 30, 30, T.ink, MIDDLE, ST.rec.playing ? "❚❚" : "▶");
  board_zone(&REPLAY, 13, 9, 34, 31, A_PLAY, 0, "Play / pause (space)");
  button(&d, 57, 9.5, 36, 30, say_to(t, sizeof t, "%g×", ST.rec.speed), 15, false, hot(&REPLAY, A_SPEED, 0)); board_zone(&REPLAY, 57, 9, 36, 31, A_SPEED, 0, "Replay speed");
  double x0 = 111, len = wide_ - 204, dur = ST.rec.dur > 0 ? ST.rec.dur : 1, pos = known(SEEK) ? SEEK : ST.rec.pos;
  pround(&d, 104, 19, len + 14, 8, 4, LIGHT ? 0xdddddd : 0x3b3b3b, 1, LIGHT ? 0xb0b0b0 : 0x858585, 1);
  double x = x0 + len * clampd(pos / dur, 0, 1);
  pround(&d, 104, 19, x - 104, 8, 4, TEAL, 1, 0, 0);
  for (int i = 0; i < ST.rec.marks; i++) {
    bool arm = ST.rec.mark[i].arm; double q = x0 + len * ST.rec.mark[i].at / dur;
    prect(&d, q - 1, 11, 2, 20, arm ? 0xff5252 : 0x9ccc65, 1);
    ptext(&d, SANS, 10, q, 39, arm ? (LIGHT ? 0xd32f2f : 0xff8a80) : LIGHT ? 0x558b2f : 0xc5e1a5, MIDDLE, arm ? "arm" : "disarm");
  }
  pround(&d, x - 7.5, 15.5, 15, 15, 7.5, TEAL, 1, 0, 0);
  board_zone(&REPLAY, 100, 6, len + 22, 36, A_SEEK, 0, NULL);
  ptext(&d, MONOB, 15, wide_ - 13, 24, T.ink, RIGHT, say_to(t, sizeof t, "%d:%02d", (int)pos / 60, (int)pos % 60));
  ptext(&d, MONO, 11, wide_ - 13, 37, T.soft, RIGHT, say_to(t, sizeof t, "/ %d:%02d", (int)ST.rec.dur / 60, (int)ST.rec.dur % 60));
  place(&REPLAY, true, mid - wide_ / 2, high() - 49 - foot);
  if (ST.rec.skipped) snprintf(t, sizeof t, "REPLAY · not live · %d damaged frames skipped", ST.rec.skipped); else snprintf(t, sizeof t, "REPLAY · not live");
  double tw = pwide(&d, SANSB, 12, t) + 26;
  board_start(&TAG, tw, 25, &d);
  pround(&d, 0, 0, tw, 25, 4, 0x4a2a00, 1, 0x8d5a00, 1); ptext(&d, SANSB, 12, tw / 2, 17, 0xffcc80, MIDDLE, t);
  place(&TAG, true, W_ / 2 - tw / 2, 10);
}

// ---- where the flight panel is: inside the map, it may go down over the graph
void ui_hud_place(bool whole) {
  double w = ceil(300 * S.hud_scale), H = (SCREEN->h - MAPBOX.y) / K, h = hud_height(S.hud_scale) / K;
  if (whole && h > H - 20) { S.hud_scale = clampd(S.hud_scale * (H - 20) / h, .6, 3); w = ceil(300 * S.hud_scale); h = hud_height(S.hud_scale) / K; }
  if (S.hud_x < 0) S.hud_x = wide() - w - 70;   // the first time: at the right, beside the legend
  else if (S.hud_in > 0 && S.hud_in != wide() && S.hud_x + w / 2 > S.hud_in / 2) S.hud_x += wide() - S.hud_in;   // another width: as far from the right as it was
  S.hud_in = wide();
  double x = clampd(S.hud_x, 0, fmax(0, wide() - w)), y = clampd(S.hud_y, 0, fmax(0, whole ? H - 10 - h : H - 40));
  if (whole || S.hud_x > wide() - w) S.hud_x = x;
  if (whole) S.hud_y = y;
  HUD.t.clip = box(MAPBOX.x, 0, SCREEN->w - MAPBOX.x, SCREEN->h);
  HUD.t.opacity = 256;
  if (!HUD.t.p || HUD.t.p->w != (int)ceil(300 * S.hud_scale * K) || HUD.t.p->h != (int)ceil(hud_height(S.hud_scale))) { pic_fit(&HUD.t.p, (int)ceil(300 * S.hud_scale * K), (int)ceil(hud_height(S.hud_scale))); hud_again(); }
  double sx = MAPBOX.x + x * K, sy = MAPBOX.y + y * K;
  if (HUD.t.on && HUD.t.x == floor(sx + .5) && HUD.t.y == floor(sy + .5)) thing_new(&HUD.t); else thing_put(&HUD.t, true, sx, sy);
  hud_draw(); ui_replay(); aircraft_moved();
}
void ui_layout(void) {
  if (SCREEN == NULL) return;
  if (MENU_OPEN) ui_menu(M_NONE, 0, 0);
  side_again(); vid_again(); dialog_again(); ui_chrome(); ui_legend(); ui_zoom(); ui_notes(); ui_hud_place(false); ui_pill(); ui_list(); card_draw(); ui_replay();
}
static void round_button(Board *b, double foot, const char *sign, int act, bool lit, double alpha, const char *tip) {
  Page d;
  bool over = b->hot > 0;
  board_start(b, 34, 34, &d);
  u32 c = lit ? (LIGHT ? 0x9a7400 : 0xffcf00) : T.ink;
  pround(&d, 0, 0, 34, 34, 17, LIGHT ? (over ? 0xe0e0e0 : 0xeeeeee) : over ? 0x3a3a3a : 0x2c2c2c, 1, lit ? c : LIGHT ? 0xb0b0b0 : 0x555555, 1);
  ptext(&d, SANS, 18, 17, 23.5, c, MIDDLE, sign);
  board_zone(b, 0, 0, 34, 34, act, 0, tip);
  b->t.opacity = (int)(256 * (over ? 1 : alpha));
  thing_put(&b->t, true, SCREEN->w - 46 * K, SCREEN->h - (foot + 34) * K); thing_new(&b->t);
}
void ui_chrome(void) {
  if (!SCREEN) return;
  Page d;
  round_button(&CORNER[0], 12, LIGHT ? "☾" : "☀", A_THEME, false, 1, LIGHT ? "Dark theme" : "Light theme");
  if (ST.adsb) round_button(&CORNER[1], 54, "✈", A_AIRCRAFT, aircraft_on(), aircraft_on() ? 1 : .55, "Aircraft (ADS-B) on the map"); else thing_put(&CORNER[1].t, false, 0, 0);
  // the map's layers: three sheets, as on the page
  bool over = LAYERBOX.hot > 0 || MENU_OPEN == M_LAYERS;
  board_start(&LAYERBOX, 44, 44, &d);
  pround(&d, 0, 0, 44, 44, 5, LIGHT ? 0xffffff : 0x232323, 1, LIGHT ? 0xcccccc : 0x444444, 1);
  plutovg_canvas_t *g = d.p->g;
  for (int i = 2; i >= 0; i--) {
    double y = 17 + 5 * i;
    plutovg_canvas_new_path(g);
    plutovg_canvas_move_to(g, (float)(22 * K), (float)((y - 7) * K)); plutovg_canvas_line_to(g, (float)(35 * K), (float)(y * K)); plutovg_canvas_line_to(g, (float)(22 * K), (float)((y + 7) * K)); plutovg_canvas_line_to(g, (float)(9 * K), (float)(y * K)); plutovg_canvas_close_path(g);
    ink(g, LIGHT ? (over ? 0x333333 : 0x616161) : over ? 0xd5d5d5 : 0x8c8c8c, 1); plutovg_canvas_fill_preserve(g); ink(g, LIGHT ? 0xffffff : 0x232323, 1); plutovg_canvas_set_line_width(g, (float)(1.4 * K)); plutovg_canvas_stroke(g);
  }
  board_zone(&LAYERBOX, 0, 0, 44, 44, A_LAYERS, 0, "Layers: what the map shows");
  place(&LAYERBOX, true, wide() - 54, 12);
  if (!S.side) {
    over = SHOWSIDE.hot > 0;
    board_start(&SHOWSIDE, 30, 30, &d);
    pround(&d, 0, 0, 30, 30, 4, LIGHT ? (over ? 0xf0f0f0 : 0xffffff) : over ? 0x3a3a3a : 0x2c2c2c, 1, LIGHT ? 0x90a4ae : 0x555555, 1);
    for (int i = 0; i < 3; i++) prect(&d, 8, 9 + 5 * i, 14, 2, T.ink, 1);
    board_zone(&SHOWSIDE, 0, 0, 30, 30, A_SIDE, 0, "Show panel");
  }
  place(&SHOWSIDE, !S.side, 10, 10);
  if (areas_shown()) {                 // what the boxes on the map mean
    static const char *const say[] = {"downloaded: checks here are local", "other ground model: not used"};
    int n = areas_unused() ? 2 : 1; double w = 10; d = (Page){SCREEN, K, 0, 0};
    for (int i = 0; i < n; i++) w += 19 + pwide(&d, SANS, 12, say[i]) + (i ? 12 : 0);
    board_start(&AREAKEY, w + 6, 25, &d);
    pround(&d, 0, 0, w + 6, 25, 4, LIGHT ? 0xffffff : 0x181818, .92, LIGHT ? 0xcccccc : 0x333333, 1);
    double x = 8;
    for (int i = 0; i < n; i++) { pround(&d, x, 8, 14, 9, 0, 0x26a69a, i ? 0 : .3, i ? 0x9e9e9e : 0x26a69a, 1); ptext(&d, SANS, 12, x + 19, 16.8, LIGHT ? 0x424242 : 0xbdbdbd, LEFT, say[i]); x += 31 + pwide(&d, SANS, 12, say[i]); }
  }
  place(&AREAKEY, areas_shown(), 10, high() - 36 - 31);
}

// ---- lines of text
int wrap(Page *d, Font f, float size, const char *t, double room, char out[][200], int most) {
  int n = 0; char now[200] = "";
  while (*t && n < most) {
    size_t w = strcspn(t, " \n");
    char word[160], next[400];
    snprintf(word, sizeof word, "%.*s", (int)mini((int)w, 150), t);
    if (w > 12 && pwide(d, f, size, word) > room) {   // a path: cut where the line ends
      size_t k = strlen(word);
      snprintf(next, sizeof next, "%s%s%s", now, *now ? " " : "", word);
      while (k > 1 && pwide(d, f, size, next) > room) { do k--; while (k > 1 && (word[k] & 0xc0) == 0x80); snprintf(next, sizeof next, "%s%s%.*s", now, *now ? " " : "", (int)k, word); }
      if (k <= 3 && *now) { snprintf(out[n++], 200, "%s", now); *now = 0; continue; }
      snprintf(out[n++], 200, "%.199s", next); *now = 0; t += k; continue;
    }
    snprintf(next, sizeof next, "%s%s%s", now, *now ? " " : "", word);
    if (*now && pwide(d, f, size, next) > room) { snprintf(out[n++], 200, "%s", now); snprintf(now, sizeof now, "%s", word); } else snprintf(now, sizeof now, "%.199s", next);
    t += w;
    if (*t == '\n') { if (n < most) snprintf(out[n++], 200, "%s", now); *now = 0; }
    if (*t) t++;
  }
  if (*now && n < most) snprintf(out[n++], 200, "%s", now);
  return n;
}
void details(Form *f) {   // what the page says under "Details of the check"
  u32 ink_ = LIGHT ? 0x37474f : 0xcfd8dc; char line_[700];
  #define SAY(...) do { snprintf(line_, sizeof line_, __VA_ARGS__); form_note(f, 13, ink_, line_); } while (0)
  #define N0(v) floor((v) + .5)
  char t[80] = "";
  if (N0(W->home) != N0(W->ground)) snprintf(t, sizeof t, ", ground station %.0f m ASL", N0(W->home));
  SAY("%d WPs, %.2f km, ground at home %.0f m ASL%s, preset %s", M->wps, M->total / 1000, N0(W->ground), t, *M->preset ? M->preset : "AUTO");
  if (!M->city) SAY("City data not installed: Open Buildings only");
  else if (W->c.src != SRC_OB) SAY("Buildings: city data %.0f%%, city edge (highest of both) %.0f%%, Open Buildings %.0f%% of route", N0(100. * W->cov[2] / M->n), N0(100. * W->cov[1] / M->n), N0(100. * W->cov[0] / M->n));
  double sus = W->c.src == SRC_OB ? 0 : fmax(W->suspect, W->L ? jnum(W->L->j, "suspect", 0) : 0);
  if (sus > 0) SAY("Check: city data has a %.0f m structure near the route (probably a data error, kept to be safe)", N0(sus));
  if (M->edits) SAY("JUMP route shown in execution order. Repeated visits use the same waypoint number. Infinite loops show one repeated cycle.");
  for (int i = 0; i < (M->edits ? M->edits : M->wps); i++) if ((M->edits ? M->edit : M->wp)[i].at_home) SAY("WP%d: fly-by-home, checked at home (INAV ignores the position in the file)", i + 1);
  if (M->rth) SAY("RTH: the flight home is not checked. INAV flies it at its own RTH altitude.");
  bool *said = need((size_t)M->wps + 1);
  for (;;) {                           // the legs under the margin, the worst first
    int k = -1;
    for (int l = 0; l < M->wps; l++) { int i = W->leg_worst[l]; if (i >= 0 && !said[l] && W->st[i] && known(W->clr[i]) && (k < 0 || W->clr[i] < W->clr[W->leg_worst[k]])) k = l; }
    if (k < 0) break;
    said[k] = true; int i = W->leg_worst[k];
    SAY("WP%d→%d: %.0f m at %.2f km (obstacle %.0f, plan %.0f)", wp_number(k), wp_number(k + 1), N0(W->clr[i]), M->d[i] / 1000, N0(W->obs[i]), N0(W->plan[i]));
  }
  free(said);
  const char *name = RADIOS[W->c.radio].name;
  if (!W->L) { SAY("%s", *LOS_SAYS ? LOS_SAYS : "Line of sight not calculated"); return; }
  if (W->unknown) SAY("%s: link unknown at %d of %d route samples (missing terrain).", name, W->unknown, M->n);
  int seen = M->n - W->unknown;
  if (seen) {
    double pc = N0(100. * W->weak / seen); int low = link_percent(W->low);
    if (W->lost_at >= 0) SAY("%s: link LOST from %.2f km (weak or lost on %.0f%% of checked samples, lowest %d%%)", name, M->d[W->lost_at] / 1000, pc, low);
    else if (W->weak) SAY("%s: weak on %.0f%% of checked samples (lowest %d%%)", name, pc, low); else SAY("%s: link OK on %s (lowest %d%%)", name, W->unknown ? "the checked samples" : "the whole route", low);
  }
  const J *i = jget(W->L->j, "info");
  if (!i || !jget(i, "terrain_coverage")) SAY("This saved check predates terrain gap reporting. Calculate now to verify coverage.");
  if (!i) return;
  if (jbool(i, "below_5m", false)) SAY("Line of sight below 5 m: rays every %g m, steps of %g m (route longer than the precision's %g km, or Custom).", jnum(i, "step_m", 0), jnum(i, "bin_m", 0), jnum(i, "full_km", 0));
  else if (jbool(i, "widened", false)) SAY("Very long check: rays every %g m (not 2 m), so it stays within the work limit.", jnum(i, "step_m", 0));
  if (known(jnum(i, "alt_margin", NONE))) {
    SAY("Radio lines (\"lost below\", \"weak below\") are exact down to %g m below the planned altitude; approximate lower down.", jnum(i, "alt_margin", 0));
    if (calc_offered()) SAY("Altitudes changed since the line of sight was worked out: Calculate now places the rays for them.");
  }
  if (jbool(i, "local_rays", false) && W->c.src == SRC_OB) SAY("Open Buildings is not checked inside the city data (config.ini [earthengine] inside_city = local): the line of sight here uses the city data.");
  if (jbool(i, "grid_limited", false)) SAY("Home and route span a large area: evenly spaced rays are used, to limit memory.");
  for (J *k = jget(i, "warnings") ? jget(i, "warnings")->kids : NULL; k; k = k->next) SAY("config.ini: %s", jstr(k, NULL, ""));
}

// ---- menus
typedef enum { ROW, CHECK, PICK, LINE } Kind;
typedef struct { Kind kind; char text[600], value[60]; int act, arg; bool on; } Row;
static Row *row; static int rows, rows_room, menu_from; static double menu_x, menu_y, menu_w, menu_top; static bool menu_new;
static Row *put(Kind k, int act, int arg, bool on, const char *format, ...) {
  if (rows == rows_room) row = grow(row, (rows_room = rows_room * 2 + 64) * sizeof *row);
  Row *r = row + rows++;
  *r = (Row){.kind = k, .act = act, .arg = arg, .on = on};
  va_list a; va_start(a, format); vsnprintf(r->text, sizeof r->text, format, a); va_end(a);
  return r;
}
#define KEY_(s) snprintf(row[rows - 1].value, sizeof row->value, "%s", s)
static void fill(void) {
  rows = 0;
  if (MENU_OPEN == M_PLACE) {
    bool open = edit_open(); int n; edit_list(&n);     // the page's own lines first, in its order
    if (open) { put(ROW, A_ADD_AT, 0, false, "Add waypoint %d here", n + 1); KEY_("double click"); } else put(ROW, A_NEW_AT, 0, false, "New mission here");
    put(ROW, A_HOME_AT, 0, false, "Home here"); put(ROW, A_TARGET_AT, 0, false, "Target here"); KEY_("middle click");
    if (S.have_target) put(ROW, A_TARGET_OFF, 0, false, "Remove the target");
    if (open) { put(LINE, 0, 0, false, ""); put(ROW, A_NEW_AT, 0, false, "New mission here"); }
    put(LINE, 0, 0, false, ""); put(ROW, A_COPY, 0, false, "Copy %.6f, %.6f", PLACE_LAT, PLACE_LON);
    if (SHOWN) { put(ROW, A_FIT, 0, false, "Show the whole mission"); KEY_("F"); }
    if (U.any && known(U.lat)) { put(ROW, A_CENTRE, 0, false, "Go to the UAV"); KEY_("C"); }
  } else if (MENU_OPEN == M_SELECT) {
    const char *name[OPTIONS]; int n = 0, at = select_of(CHOOSING, name, &n);
    for (int i = 0; i < n; i++) put(ROW, A_OPTION, i, i == at, "%s", name[i]);
  } else if (MENU_OPEN == M_LAYERS) {
    put(PICK, A_STREETS, 0, !S.streets, "Black background"); put(PICK, A_STREETS, 1, S.streets, "Streets (OpenStreetMap)"); put(LINE, 0, 0, false, "");
    put(CHECK, A_LAYER, LAYERS, !ROUTE_HIDDEN, "Route");
    static const char *const name[LAYERS] = {[L_CITY] = "City buildings (m ASL)", [L_OUTLINES] = "Building outlines (downloaded areas)", [L_ROOFS] = "Open Buildings roof height (m ASL)"};
    for (int l = L_CITY; l > L_STREETS; l--) if (map_layer_there(l)) put(CHECK, A_LAYER, l, !HIDDEN[l], "%s", name[l]);
  }
}
void ui_menu_again(void) {
  if (!MENU_OPEN || !SCREEN) return;
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page d = {ruler, K, 0, 0};
  fill();
  bool choice = MENU_OPEN == M_SELECT;
  if (!rows) { ui_menu(M_NONE, 0, 0); return; }
  double each = choice ? 22 : 25, w = menu_w, H = SCREEN->h / K, y0 = menu_y, total = 8;
  if (choice) { for (int i = 0; i < rows; i++) w = fmax(w, pwide(&d, SANS, 13, row[i].text) + 26); w = fmin(w, fmin(520, SCREEN->w / K - 8)); }
  for (int i = 0; i < rows; i++) total += row[i].kind == LINE ? 9 : each;
  double most = H - y0 - 6;
  if (MENU_OPEN == M_PLACE && total > most) { y0 = fmax(4, H - 6 - total); most = H - y0 - 6; }
  if (choice && total > most && menu_top - 6 > most) { most = menu_top - 6; y0 = menu_top - fmin(total, 8 + each * floor((most - 8) / each)); }   // above the field
  int shown = total > most ? maxi(1, (int)((most - 8) / each)) : rows;    // too long (a field's choices): it scrolls
  if (menu_new) { menu_new = false; for (int i = 0; choice && i < rows; i++) if (row[i].on) menu_from = i - shown / 2; }
  menu_from = maxi(0, mini(menu_from, rows - shown));
  double h = shown < rows ? 8 + each * shown : total;
  int hot_ = MENU.hot; const Zone *z = hot_ > 0 && hot_ <= MENU.zones ? MENU.zone + hot_ - 1 : NULL; int ha = z ? z->act : 0, hg = z ? z->arg : 0;
  board_start(&MENU, w, h, &d);
  pround(&d, 0, 0, w, h, choice ? 3 : 6, T.card, choice ? 1 : .98, LIGHT ? 0x90a4ae : 0x546e7a, 1);
  double y = 4;
  for (int i = menu_from; i < menu_from + shown; i++) {
    Row *r = row + i;
    if (r->kind == LINE) { prect(&d, 8, y + 4, w - 16, 1, T.row_line, 1); y += 9; continue; }
    bool over = ha && r->act == ha && r->arg == hg; double x = 12, base = y + each / 2 + 4.6;
    if (over || (choice && r->on)) prect(&d, 4, y, w - 8, each, over ? (LIGHT ? 0xd7f3ee : 0x1f4d47) : LIGHT ? 0xe3eef0 : 0x2f3a3e, 1);
    if (r->kind != ROW) {
      bool round_ = r->kind == PICK;
      pround(&d, 12, y + 6, 13, 13, round_ ? 6.5 : 2.5, r->on ? 0x26a69a : LIGHT ? 0xffffff : 0x3b3b3b, 1, r->on ? 0x26a69a : 0x858585, 1);
      if (r->on && round_) pround(&d, 16, y + 10, 5, 5, 2.5, 0xffffff, 1, 0, 0); else if (r->on) ptext(&d, SANSB, 12, 18.5, y + 17, LIGHT ? 0xffffff : 0x10201e, MIDDLE, "✓");
      x = 33;
    }
    char t[600]; snprintf(t, sizeof t, "%s", r->text);
    double vw = *r->value ? pwide(&d, SANS, 12, r->value) : 0;
    shorten(&d, SANS, 13, t, sizeof t, w - x - 12 - (vw ? vw + 8 : 0)); ptext(&d, SANS, 13, x, base, T.ink, LEFT, t);
    if (vw) ptext(&d, SANS, 12, w - 12, base, T.soft, RIGHT, r->value);
    board_zone(&MENU, 4, y, w - 8, each, r->act, r->arg, NULL);
    y += each;
  }
  if (shown < rows) { double all = h - 12, bar = fmax(20, all * shown / rows); pround(&d, w - 6, 6 + (all - bar) * menu_from / (rows - shown), 3, bar, 1.5, 0x888888, 1, 0, 0); }
  double x = MENU_OPEN == M_LAYERS ? menu_x - w : clampd(menu_x, 4, fmax(4, SCREEN->w / K - w - 4));
  thing_put(&MENU.t, true, x * K, y0 * K); thing_new(&MENU.t);
}
void ui_menu(int which, int x, int y) {
  int was = MENU_OPEN;
  MENU_OPEN = which; menu_from = 0; MENU.hot = -1; menu_new = true;
  if (was == M_SELECT) forms_again();
  if (was == M_LAYERS || which == M_LAYERS) ui_chrome();
  if (!which) { thing_put(&MENU.t, false, 0, 0); return; }
  menu_w = which == M_PLACE ? 260 : 290; menu_x = x / K; menu_y = y / K;
  if (which == M_LAYERS) { menu_x = SCREEN->w / K - 10; menu_y = 12 + 44 + 4; }
  if (which != M_SELECT) ui_menu_again();
}
void ui_choices(int field, const Board *on, Box at) {
  ui_menu(M_SELECT, (int)on->t.x + at.x, (int)on->t.y + at.y + at.h);
  CHOOSING = field; menu_w = at.w / K; menu_top = (on->t.y + at.y) / K;
  forms_again(); ui_menu_again();
}
bool ui_wheel(int x, int y, double by) {
  if (board_hit(&MENU, x, y) >= 0) { menu_from = maxi(0, menu_from + (by < 0 ? 2 : -2)); ui_menu_again(); return true; }
  if (board_hit(&LIST, x, y) >= 0) { first_row = maxi(0, first_row + (by < 0 ? 1 : -1)); ui_list(); return true; }
  return false;
}

// ---- beside the mouse
void ui_label(const char *text, int x, int y) {
  if (!text || !*text) { thing_put(&LABEL.t, false, 0, 0); return; }
  static char lines[16][200];
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page d = {ruler, K, 0, 0};
  int n = wrap(&d, SANS, 12, text, 300, lines, 16);
  double w = 0;
  for (int i = 0; i < n; i++) w = fmax(w, pwide(&d, SANS, 12, lines[i]));
  board_start(&LABEL, w + 14, 16 * n + 8, &d);
  pround(&d, 0, 0, w + 14, 16 * n + 8, 3, LIGHT ? 0xffffff : 0x232323, .97, LIGHT ? 0xbbbbbb : 0x555555, 1);
  for (int i = 0; i < n; i++) ptext(&d, SANS, 12, 7, 16 + 16 * i, LIGHT ? 0x222222 : 0xe0e0e0, LEFT, lines[i]);
  thing_put(&LABEL.t, true, mini(x + (int)(12 * K), SCREEN->w - LABEL.t.p->w - 4), y + (int)(20 * K) + LABEL.t.p->h > SCREEN->h ? y - LABEL.t.p->h - 6 : y + (int)(20 * K));
  thing_new(&LABEL.t);
}

// ---- the roof under the mouse: from the data the map shows there; the city's and downloaded areas' are on this
// computer and asked while the mouse moves, Earth Engine once it pauses (static/app.js: askRoof())
static struct { bool on, city, ob, asking, waits, dots; double lat, lon, at, asked_at; int x, y, seq, asked_seq, parts; char text[300], got[2][200]; double asked_lat, asked_lon; } P;
static void roof_show(void) {
  char t[400];
  snprintf(t, sizeof t, "%s", P.dots ? "…" : P.text);
  if (S.coords) { size_t n = strlen(t); snprintf(t + n, sizeof t - n, "%s%.7f, %.7f", n ? " · " : "", P.lat, P.lon); }
  if (!*t) { ui_label(NULL, 0, 0); return; }
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page d = {ruler, K, 0, 0};
  double w = pwide(&d, MONOB, 12, t) + 14;
  board_start(&LABEL, w, 22, &d);
  pround(&d, 0, 0, w, 22, 3, 0, .85, 0x00ff00, 1); ptext(&d, MONOB, 12, 7, 15, 0xffffff, LEFT, t);
  LABEL.t.clip = box(0, 0, 0, 0);
  thing_put(&LABEL.t, true, mini(P.x + (int)(14 * K), SCREEN->w - LABEL.t.p->w - 6), P.y + (int)(16 * K)); thing_new(&LABEL.t);
}
static void roof_ask(void);
static void roof_done(void) {
  if (--P.parts) return;
  P.asking = P.dots = false;
  if (P.asked_seq == P.seq && P.on) { snprintf(P.text, sizeof P.text, "%s%s%s", P.got[0], *P.got[0] && *P.got[1] ? " · " : "", P.got[1]); roof_show(); }
  if (P.on && (P.asked_lat != P.lat || P.asked_lon != P.lon)) P.waits = true;
}
static void city_says(Reply r, J *j, void *with) {
  char *o = P.got[0]; *o = 0;
  double h = jnum(j, "h", NONE), a = jnum(j, "asl", NONE);
  if (r.status == 200) { if (!known(h)) snprintf(o, 200, "no building"); else if (!known(a)) snprintf(o, 200, "building %.1f m tall (no ground data)", h); else snprintf(o, 200, "roof %.1f m ASL", a); if (with) snprintf(o + strlen(o), 200 - strlen(o), " (city data)"); }
  roof_done();
}
static void ob_says(Reply r, J *j, void *with) {
  (void)with;
  char *o = P.got[1], tall[60] = ""; *o = 0;
  const char *src = jstr(j, "src", NULL); double a = jnum(j, "asl", NONE), g = jnum(j, "ground", NONE), roof = jnum(j, "roof", NONE);
  if (r.status != 200) snprintf(o, 200, "Open Buildings: %.120s", jstr(j, "error", "no answer"));
  else if (src) {
    if (known(g)) snprintf(tall, sizeof tall, ", %.0f m above ground", fmax(0, (known(roof) ? roof : a) - g));
    if (known(roof)) snprintf(o, 200, "roof %.1f m ASL%s (Open Buildings)", roof, tall); else if (!known(a)) snprintf(o, 200, "Open Buildings: no building");
    else snprintf(o, 200, "%s %.1f m ASL%s (Open Buildings%s)", !strcmp(src, "area") ? "top" : "roof", a, tall, !strcmp(src, "area") ? ", downloaded area" : "");
  }
  roof_done();
}
static bool local_(void) { return (P.city || P.ob) && (!P.ob || area_here(P.lat, P.lon)); }
static void roof_ask(void) {
  char q[300]; double near = map_pixel_m(P.lat); bool shapes = area_here(P.lat, P.lon) && map_layer_shown(L_OUTLINES);
  P.waits = false;
  if (P.asking || !P.on) return;
  P.asking = true; P.asked_at = now_s(); P.asked_seq = P.seq; P.asked_lat = P.lat; P.asked_lon = P.lon; P.parts = P.city + P.ob; *P.got[0] = *P.got[1] = 0;
  if (P.city) ask("GET", say_to(q, sizeof q, "/api/city_at?lat=%.7f&lon=%.7f&near=%.3f", P.lat, P.lon, near), NULL, city_says, P.ob ? (void *)1 : NULL);
  if (P.ob) {
    int n = snprintf(q, sizeof q, "/api/ob_at?lat=%.7f&lon=%.7f", P.lat, P.lon);
    if (shapes) snprintf(q + n, sizeof q - n, "&outlines=%.3f%s", near, map_layer_shown(L_CITY) ? "&city=1" : "");
    ask("GET", q, NULL, ob_says, NULL);
  }
}
void roof_at(int x, int y, bool buttons) {
  double lat, lon; bool city, ob;
  map_place(x, y, &lat, &lon); map_roof_sources(lat, lon, &city, &ob);
  bool was = P.on && local_();
  P.on = true; P.x = x; P.y = y; P.lat = lat; P.lon = lon; P.city = city; P.ob = ob; P.at = now_s();
  if (!city && !ob) { P.seq++; *P.text = 0; P.waits = P.dots = false; roof_show(); return; }
  if (local_() && !buttons) { if (!was) { P.seq++; *P.text = 0; } P.waits = true; roof_show(); return; }
  if (fabs(P.asked_lat - lat) < 5e-6 && fabs(P.asked_lon - lon) < 5e-6 && P.asked_seq == P.seq) { roof_show(); return; }
  P.seq++; *P.text = 0; P.dots = !buttons; P.waits = true; roof_show();
}
void roof_leave(void) { if (!P.on) return; P.on = P.waits = P.dots = false; P.seq++; *P.text = 0; ui_label(NULL, 0, 0); }
double roof_wake(void) {
  if (!P.on) return 0;
  if (P.asking) return local_() && !P.dots ? P.asked_at + .25 : 0;
  return P.waits ? (local_() ? P.asked_at + .04 : P.at + .3) : 0;
}
void roof_answer_wait(void) {
  double w = roof_wake();
  if (!w || now_s() < w) return;
  if (P.asking) { P.dots = true; roof_show(); } else roof_ask();
}
