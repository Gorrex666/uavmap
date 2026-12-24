// The flight panel: link, flight display (or the round horizon), heading, range, battery. Drawn as the page's
// (static/panel.js, panel.css). Every part is only drawn again when what it shows changes.
#include "ui.h"
#define VS_FULL 10.                    // the vertical speed bar is full at this many m/s
#define WIDTH 300.
Board HUD;
static Board PANEL;                    // the same panel in its own window

typedef plutovg_canvas_t G;
static void mv(G *g, double x, double y) { plutovg_canvas_move_to(g, (float)x, (float)y); }
static void ln(G *g, double x, double y) { plutovg_canvas_line_to(g, (float)x, (float)y); }
static void fill_box(G *g, double x, double y, double w, double h) { plutovg_canvas_new_path(g); plutovg_canvas_rect(g, (float)x, (float)y, (float)w, (float)h); plutovg_canvas_fill(g); }
static void poly(G *g, const double *p, int n) { plutovg_canvas_new_path(g); for (int i = 0; i < n; i++) if (i) ln(g, p[2 * i], p[2 * i + 1]); else mv(g, p[0], p[1]); plutovg_canvas_close_path(g); }
#define POLY(g, ...) do { const double p_[] = {__VA_ARGS__}; poly(g, p_, countof(p_) / 2); } while (0)
static const char *whole(char *b, size_t n, double v) { return known(v) ? say_to(b, n, "%.0f", floor(v + .5)) : "—"; }

// ---- the flight display, in its own 292 x 260 (panel.js pfd())
static void tape(Pic *p, bool left, double v, double ppu, int lab, int tick, double tgt) {
  G *g = p->g;
  double x = left ? 0 : 234, w = 46, H = 260, CY = 130;
  bool ok = known(v);
  char t[24];
  plutovg_canvas_save(g);
  plutovg_canvas_clip_rect(g, (float)x, 0, (float)w, (float)H);
  ink(g, 0, .45); fill_box(g, x, 0, w, H);
  if (ok) {
    double span = CY / ppu;
    plutovg_canvas_set_line_width(g, 1.2f);
    for (int i = (int)(floor((v - span) / tick) * tick); i <= v + span; i += tick) {
      if (left && i < 0) continue;
      double y = CY - (i - v) * ppu, ex = left ? x + w : x;
      int big = i % lab == 0, l = big ? 8 : 4;
      ink(g, 0xffffff, 1); line(g, ex, y, left ? ex - l : ex + l, y, 1.2);
      if (big) text_turned(p, MONO, 11, (float)(left ? x + w - 11 : x + 11), (float)(y + 4), 0xffffff, left ? RIGHT : LEFT, say_to(t, sizeof t, "%d", i));
    }
  }
  if (!left && ok && known(tgt)) {   // the waypoint's altitude; off the tape it stops at the edge
    double y = clampd(CY - (tgt - v) * ppu, 0, H);
    POLY(g, x, y, x + 7, y - 12, x + 45, y - 12, x + 45, y + 12, x + 7, y + 12);
    ink(g, 0xff4fd8, .18); plutovg_canvas_fill_preserve(g); ink(g, 0xff4fd8, 1); plutovg_canvas_set_line_width(g, 2); plutovg_canvas_stroke(g);
  }
  plutovg_canvas_restore(g);
  if (left) POLY(g, 1, 118, 40, 118, 47, 130, 40, 142, 1, 142); else POLY(g, 233, 130, 240, 118, 279, 118, 279, 142, 240, 142);
  ink(g, 0, 1); plutovg_canvas_fill_preserve(g); ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, 1.2f); plutovg_canvas_stroke(g);
  const char *s = whole(t, sizeof t, v);
  text_turned(p, MONOB, strlen(s) > 3 && ok ? 13 : 16, left ? 36 : 244, 136, 0xffffff, left ? RIGHT : LEFT, s);
}
static void vs_bar(G *g, double vs, double x) {
  if (!known(vs)) return;
  double h = clampd(vs / VS_FULL, -1, 1) * 120;
  ink(g, vs >= 0 ? 0x4caf50 : 0xe53935, 1); fill_box(g, x, h >= 0 ? 130 - h : 130, 8, fabs(h));
}
static void attitude(double *pitch, double *roll, bool *ok) {
  *ok = known(U.pitch) && known(U.roll);
  *pitch = *ok ? (C.invert_pitch ? -U.pitch : U.pitch) : 0; *roll = *ok ? (C.invert_roll ? -U.roll : U.roll) : 0;
}
static void pfd(Pic *p, double kmh, double alt, double vs, double tgt) {
  G *g = p->g;
  const double CX = 140, CY = 130, H = 260;
  double pitch, roll; bool ok;
  char t[16];
  attitude(&pitch, &roll, &ok);
  plutovg_canvas_save(g);
  plutovg_canvas_scale(g, p->w / 292.f, p->w / 292.f);
  plutovg_canvas_save(g);
  plutovg_canvas_translate(g, (float)CX, (float)CY); plutovg_canvas_rotate(g, (float)(-roll * PI / 180)); plutovg_canvas_translate(g, 0, (float)(pitch * 3));
  ink(g, ok ? 0x2f6fd0 : 0x555555, 1); fill_box(g, -400, -600, 800, 600);
  ink(g, ok ? 0x7b4a22 : 0x444444, 1); fill_box(g, -400, 0, 800, 600);
  ink(g, 0xffffff, 1); line(g, -400, 0, 400, 0, 1.5);
  for (int d = -30; d <= 30; d += 5) {
    if (!d) continue;
    double y = -d * 3, w = d % 10 ? 15 : 30;
    ink(g, 0xffffff, 1); line(g, -w, y, w, y, 1.2);
    if (d % 10 == 0) text_turned(p, MONO, 9, (float)(-w - 4), (float)(y + 3), 0xffffff, RIGHT, say_to(t, sizeof t, "%d", abs(d)));
  }
  plutovg_canvas_restore(g);
  // roll scale (fixed) and roll pointer (turns with the horizon)
  ink(g, 0xffffff, 1); plutovg_canvas_set_line_width(g, 1.2f);
  plutovg_canvas_new_path(g); plutovg_canvas_arc(g, (float)CX, (float)CY, 90, (float)(-PI * 5 / 6), (float)(-PI / 6), false); plutovg_canvas_stroke(g);
  static const int at[] = {-60, -45, -30, -20, -10, 10, 20, 30, 45, 60};
  for (int i = 0; i < countof(at); i++) { double r = at[i] * PI / 180, l = at[i] % 30 ? 4 : 7; line(g, CX + 90 * sin(r), CY - 90 * cos(r), CX + (90 + l) * sin(r), CY - (90 + l) * cos(r), 1.2); }
  POLY(g, CX, 39, CX - 5, 31, CX + 5, 31); plutovg_canvas_fill(g);
  plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)CX, (float)CY); plutovg_canvas_rotate(g, (float)(-roll * PI / 180));
  POLY(g, 0, -88, -5, -80, 5, -80); plutovg_canvas_fill(g);
  plutovg_canvas_restore(g);
  for (int i = 0; i < 2; i++) {   // aircraft symbol
    plutovg_canvas_new_path(g); plutovg_canvas_rect(g, (float)(i ? CX + 18 : CX - 52), 128, 34, 5);
    ink(g, 0xffd400, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, .8f); plutovg_canvas_stroke(g);
  }
  POLY(g, CX, 128, CX - 20, 142, CX - 14, 142, CX, 133, CX + 14, 142, CX + 20, 142);
  ink(g, 0xffd400, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_stroke(g);
  if (!ok) text_turned(p, SANS, 11, (float)CX, (float)(CY + 50), 0xffffff, MIDDLE, "no attitude data");
  tape(p, true, kmh, 3, 10, 5, NONE);
  tape(p, false, alt, 1.5, 20, 10, tgt);
  ink(g, 0, .6); fill_box(g, 280, 0, 12, H);
  ink(g, 0x999999, 1);
  static const double marks[] = {10, 70, 190, 250};
  for (int i = 0; i < 4; i++) line(g, 280, marks[i], 292, marks[i], 1);
  vs_bar(g, vs, 282);
  ink(g, 0xdddddd, 1); line(g, 280, CY, 292, CY, 2);
  plutovg_canvas_restore(g);
}
static void overlay(Pic *p, double kmh, double alt, double vs) {   // over the video: only the numbers and the vertical speed (the user's choice)
  G *g = p->g;
  char t[24];
  plutovg_canvas_save(g);
  plutovg_canvas_scale(g, p->w / 292.f, p->w / 292.f);
  for (int left = 1; left >= 0; left--) {
    double v = left ? kmh : alt;
    const char *s = whole(t, sizeof t, v);
    text_edge(p, MONOB, known(v) && strlen(s) > 3 ? 15 : 18, left ? 4 : 276, 136, 0xffffff, 0, 2, left ? LEFT : RIGHT, s);
  }
  vs_bar(g, vs, 283);
  ink(g, 0xffffff, 1); line(g, 280, 130, 292, 130, 2);
  plutovg_canvas_restore(g);
}
static void horizon(Pic *p) {   // the round one ([horizon] panel_style = classic)
  G *g = p->g;
  double W = p->w, c = W / 2, R = W * (.5 - 4. / 540), k = W / 300, ppd = R / 45, pitch, roll; bool ok;
  char t[16];
  attitude(&pitch, &roll, &ok);
  plutovg_canvas_save(g);
  plutovg_canvas_save(g);
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)c, (float)c, (float)R); plutovg_canvas_clip(g);
  plutovg_canvas_translate(g, (float)c, (float)c); plutovg_canvas_rotate(g, (float)(-roll * PI / 180)); plutovg_canvas_translate(g, 0, (float)(pitch * ppd));
  ink(g, ok ? 0x3d8fd6 : 0x555555, 1); fill_box(g, -2 * W, -2 * W, 4 * W, 2 * W);
  ink(g, ok ? 0x9c6b2c : 0x444444, 1); fill_box(g, -2 * W, 0, 4 * W, 2 * W);
  ink(g, 0xffffff, 1); line(g, -2 * W, 0, 2 * W, 0, 2 * k);
  for (int d = -30; d <= 30; d += 5) {
    if (!d) continue;
    double y = -d * ppd, w = d % 10 ? R * .15 : R * .35;
    ink(g, 0xffffff, 1); line(g, -w, y, w, y, 1.5 * k);
    if (d % 10) continue;
    say_to(t, sizeof t, "%d", abs(d));
    text_turned(p, SANS, (float)(11 * k), (float)(-w - 4 * k), (float)(y + 4 * k), 0xffffff, RIGHT, t); text_turned(p, SANS, (float)(11 * k), (float)(w + 4 * k), (float)(y + 4 * k), 0xffffff, LEFT, t);
  }
  plutovg_canvas_restore(g);
  plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)c, (float)c);
  ink(g, 0xffffff, 1);
  static const int at[] = {-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60};
  for (int i = 0; i < countof(at); i++) { double a = (at[i] - 90) * PI / 180, l = (at[i] % 30 ? 8 : 14) * k; line(g, cos(a) * R, sin(a) * R, cos(a) * (R - l), sin(a) * (R - l), 2 * k); }
  POLY(g, 0, -R + 2 * k, -8 * k, -R + 16 * k, 8 * k, -R + 16 * k); plutovg_canvas_fill(g);
  plutovg_canvas_rotate(g, (float)(-roll * PI / 180));
  POLY(g, 0, -R + 20 * k, -8 * k, -R + 34 * k, 8 * k, -R + 34 * k); ink(g, 0xffa000, 1); plutovg_canvas_set_line_width(g, (float)(2 * k)); plutovg_canvas_stroke(g);
  plutovg_canvas_restore(g);
  plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)c, (float)c); plutovg_canvas_scale(g, (float)k, (float)k);
  double r = R / k;
  POLY(g, -r * .55, -3, -r * .18, -3, 0, 14, r * .18, -3, r * .55, -3, r * .55, 3, r * .2, 3, 0, 22, -r * .2, 3, -r * .55, 3);
  ink(g, 0xffa000, 1); plutovg_canvas_fill_preserve(g); ink(g, 0, 1); plutovg_canvas_set_line_width(g, 1); plutovg_canvas_stroke(g);
  plutovg_canvas_restore(g);
  plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)c, (float)c, (float)R); ink(g, 0x111111, 1); plutovg_canvas_set_line_width(g, (float)(4 * k)); plutovg_canvas_stroke(g);
  if (!ok) text_turned(p, SANS, (float)(14 * k), (float)c, (float)(c + R / 2), 0xffffff, MIDDLE, "no attitude data");
  plutovg_canvas_restore(g);
}

// ---- the panel round it. All heights at scale 1; the top bar keeps its normal size (the user's choice)
static double msg_h(void) { char b[200]; bool r; return hud_message(b, sizeof b, &r) ? 26 : 0; }
#define HEAD_H 34.                     // its box, and the gap under it
static double body_h(void) { return C.classic ? 73 + 272 + 74 + 95 + 63 : 73 + 261 + 31 + 95 + 63; }
typedef struct { char key[400]; double y, h; } Part;           // y, h: page pixels at scale 1, under the top bar
enum { P_HEAD, P_MSG, P_LINK, P_DISPLAY, P_STRIP, P_NAV, P_BATT, PARTS };
typedef struct {                       // the panel is shown on the map and in its own window: each has its size and what is drawn of it
  Board *b; Part part[PARTS]; Pic *display; char said[200]; Box fresh;
  bool all, was_folded, was_classic; double scale, was_msg;    // all: every part again; fresh: what is new in it (its own window)
} Face;
static Face on_map = {.b = &HUD, .all = true}, in_window = {.b = &PANEL, .all = true};
static Face *F = &on_map;              // the one that is drawn now
void hud_again(void) { on_map.all = in_window.all = true; }
static bool folded(const Face *f) { return f == &on_map && S.hud_folded; }
static double tall(const Face *f, double s) { return K * (folded(f) ? HEAD_H + 4 + msg_h() * s : HEAD_H + 4 + (msg_h() + body_h() + 4) * s); }
double hud_height(double s) { return tall(&on_map, s); }
const char *hud_message(char *b, size_t n, bool *replay) {
  const char *from = !strcmp(U.source, "replay") ? "recording" : !strcmp(U.source, "usb") ? "radio (USB)" : !strcmp(U.source, "udp") ? "radio (WiFi)" : !strcmp(U.source, "demo") ? "simulator" : "radio";
  *replay = false;
  if (!U.any) return "uavmap does not answer";
  if (!U.connected) return say_to(b, n, "No telemetry from %s", from);
  if (strcmp(U.source, "replay")) return known(U.pos_time) && age_of(U.pos_at) > 10 ? say_to(b, n, "STALE: no new position for %.0f s", age_of(U.pos_at)) : NULL;
  *replay = true;
  return "REPLAY · not live";
}
typedef struct { u32 back, line_, label, small, bar, box, edge, ink, armed, idle; } Look;
static Look look(void) {
  return LIGHT ? (Look){0xe7eaec, 0xc8c8c8, 0x616161, 0x424242, 0xdddddd, 0xffffff, 0xbbbbbb, 0x212121, 0xd32f2f, 0x558b2f}
               : (Look){0x1e1e1e, 0x444444, 0xbbbbbb, 0xdddddd, 0x444444, 0x2b2b2b, 0x555555, 0xffffff, 0xff5252, 0x9ccc65};
}
static double cell_percent(double v) {   // Molicel P42A at rest: volts per cell -> % left
  static const double t[][2] = {{2.5, 0}, {2.84, 2}, {3.05, 5}, {3.27, 10}, {3.39, 15}, {3.44, 20}, {3.55, 30}, {3.62, 40}, {3.71, 50}, {3.8, 60}, {3.89, 70}, {4.01, 80}, {4.07, 90}, {4.09, 95}, {4.2, 100}};
  if (v <= t[0][0]) return 0;
  for (int i = 1; i < countof(t); i++) if (v <= t[i][0]) return t[i - 1][1] + (t[i][1] - t[i - 1][1]) * (v - t[i - 1][0]) / (t[i][0] - t[i - 1][0]);
  return 100;
}
static const char *thousands(char *b, size_t n, double v, int d) {   // 1,234.5
  char t[40];
  snprintf(t, sizeof t, "%.*f", d, v);
  char *dot = strchr(t, '.');
  int digits = (int)(dot ? dot - t : (int)strlen(t)), o = 0;
  for (int i = 0; t[i] && o + 2 < (int)n; i++) { if (i && i < digits && (digits - i) % 3 == 0 && t[i - 1] != '-') b[o++] = ','; b[o++] = t[i]; }
  b[o] = 0;
  return b;
}
static double max_cells = 1;

static Box part_box(int i, double s) {   // in the panel's picture
  double top = i == P_HEAD ? 0 : HEAD_H * K + F->part[i].y * s * K, foot = i == P_HEAD ? HEAD_H * K : HEAD_H * K + (F->part[i].y + F->part[i].h) * s * K;
  int y = (int)floor(top + .5);
  return box(0, y, F->b->t.p->w, (int)floor(foot + .5) - y);
}
static bool changed(int i, const char *key) {   // draw this part again? Its place is empty then
  if (!F->all && !strcmp(F->part[i].key, key)) return false;
  snprintf(F->part[i].key, sizeof F->part[i].key, "%s", key);
  return true;
}
static void done(int i, double s) {
  Box b = part_box(i, s);
  if (F == &in_window) { F->fresh = empty(F->fresh) ? b : both(F->fresh, b); return; }
  b.x += (int)HUD.t.x; b.y += (int)HUD.t.y;
  stain(cut(b, HUD.t.was));
}
static void corners(Pic *p, Box b, int r, u32 c) {   // round corners for a picture that was copied there
  for (int y = 0; y < r; y++) for (int x = 0; x < r; x++) {
    double out = clampd(hypot(r - x - .5, r - y - .5) - r + .5, 0, 1);
    if (out <= 0) continue;
    const int px[2] = {b.x + x, b.x + b.w - 1 - x}, py[2] = {b.y + y, b.y + b.h - 1 - y};
    for (int i = 0; i < 4; i++) {
      if (px[i & 1] < 0 || py[i >> 1] < 0 || px[i & 1] >= p->w || py[i >> 1] >= p->h) continue;
      u32 *d = p->px + (size_t)py[i >> 1] * p->w + px[i & 1], v = 0xff000000;
      for (int s = 0; s < 24; s += 8) v |= (u32)((*d >> s & 255) * (1 - out) + (c >> s & 255) * out) << s;
      *d = v;
    }
  }
}
static void clear_part(int i, double s, const Look *l) { Box b = part_box(i, s); b.x = (int)(K * s); b.w -= 2 * b.x; pic_clear(F->b->t.p, &b, 0xff000000 | l->back); }
static void link_half(Page *d, const Look *l, bool up, double x, double w) {
  double lq = up ? U.lq_up : U.lq_down, rssi = up ? U.rssi_up : U.rssi_down, snr = up ? U.snr_up : U.snr_down;
  bool fresh = known(lq) && age_of(U.link_at) < 5;
  char a[40] = "—", b[24] = "—", t[120] = "";
  double y = F->part[P_LINK].y;
  ptext(d, SANS, 12, x, y + 17, l->label, LEFT, up ? "Uplink" : "Downlink");
  if (!C.classic) {
    if (fresh && known(rssi)) snprintf(a, sizeof a, "%.0f", rssi);
    ptext(d, MONO, 22, x, y + 38, l->ink, LEFT, a);
    if (fresh) {
      double q = x + pwide(d, MONO, 22, a) + 2;
      ptext(d, MONO, 11, q, y + 38, l->label, LEFT, "dBm");
      if (known(snr)) snprintf(b, sizeof b, "%.0f", snr);
      ptext(d, MONO, 12, q + 28, y + 38, l->small, LEFT, say_to(t, sizeof t, "SNR %s", b));
      snprintf(t, sizeof t, "LQ %.0f%%", lq);
      if (up && U.tx_mw > 0) snprintf(t + strlen(t), sizeof t - strlen(t), "  TX %.3g W", U.tx_mw / 1000);
    }
  } else {
    if (fresh) { snprintf(a, sizeof a, "LQ %.0f%%", lq); snprintf(t, sizeof t, "%.0f dBm SNR %.0f", rssi, snr); }
    ptext(d, MONO, 22, x, y + 38, l->ink, LEFT, a);
  }
  pround(d, x, y + 47, w, 5, 2.5, l->bar, 1, 0, 0);
  if (fresh && lq > 0) pround(d, x, y + 47, w * clampd(lq, 3, 100) / 100, 5, 2.5, lq >= 70 ? 0x3b7dd8 : lq >= 40 ? 0xff9800 : 0xe53935, 1, 0, 0);
  if (fresh) ptext(d, MONO, 12, x, y + 65, l->small, LEFT, t);
}
void camera(Page *d, double x, double y, double size, u32 c) {   // the video button's picture
  G *g = d->p->g; double k = d->k * size / 24, ox = d->x + x * d->k, oy = d->y + y * d->k;
  plutovg_canvas_save(g); plutovg_canvas_translate(g, (float)ox, (float)oy); plutovg_canvas_scale(g, (float)k, (float)k);
  ink(g, c, 1); plutovg_canvas_set_line_width(g, 2);
  plutovg_canvas_new_path(g); plutovg_canvas_round_rect(g, 2, 6, 14, 12, 2, 2); plutovg_canvas_stroke(g);
  POLY(g, 16, 10, 22, 7, 22, 17, 16, 14); plutovg_canvas_stroke(g);
  plutovg_canvas_restore(g);
}
static void head_button(Page *d, const Look *l, double x, double w, int a, const char *label, bool on, const char *tip) {
  pround(d, x, 8, w, 22, 4, on ? 0xe67e00 : hot(F->b, a, 0) ? (LIGHT ? 0xe0e0e0 : 0x505050) : LIGHT ? 0xf2f2f2 : 0x3a3a3a, 1, on ? 0xffa000 : l->edge, 1);
  if (a == A_VIDEO || a == A_VIDEO_WINDOW) camera(d, x + (a == A_VIDEO ? 5 : 3), 12, 14, on ? 0xffffff : LIGHT ? 0x333333 : 0xffffff);
  if (a == A_VIDEO_WINDOW) ptext(d, SANS, 11, x + 24, 23, on ? 0xffffff : LIGHT ? 0x333333 : 0xffffff, MIDDLE, "↗");
  if (label) ptext(d, SANS, 14, x + w / 2, 24, LIGHT ? 0x333333 : 0xffffff, MIDDLE, label);
  board_zone(F->b, x, 8, w, 22, a, 0, tip);
}
static void draw(double s) {           // what changed of F, at this scale
  static const char *notes[][2] = {{"!ERR", "can't arm"}, {"WAIT", "waiting for GPS"}, {"OK", "ready to arm"}};
  Look l = look();
  char key[400], t[120], b[40];
  bool replay;
  const char *msg = hud_message(t, sizeof t, &replay);
  int w = (int)ceil(WIDTH * s * K), h = (int)ceil(tall(F, s));
  bool small = folded(F);
  if (pic_fit(&F->b->t.p, w, h) || s != F->scale || F->was_folded != small || F->was_classic != C.classic || F->was_msg != msg_h()) { F->all = true; F->scale = s; F->was_folded = small; F->was_classic = C.classic; F->was_msg = msg_h(); }
  Pic *p = F->b->t.p;
  Page top = {p, K, 0, 0}, d = {p, K * s, 0, HEAD_H * K};
  double y = 0;
  F->part[P_MSG] = (Part){"", y, msg_h()}; y += F->part[P_MSG].h;
  #define PLACE(i, hh) do { F->part[i].y = y; F->part[i].h = hh; y += hh; } while (0)
  PLACE(P_LINK, 73); PLACE(P_DISPLAY, C.classic ? 272 : 261); PLACE(P_STRIP, C.classic ? 74 : 31); PLACE(P_NAV, 95); PLACE(P_BATT, 63);
  if (F->all) {
    pic_clear(p, NULL, F == &on_map ? 0 : 0xff000000 | l.back);
    double k = K * s;
    plutovg_canvas_new_path(p->g); plutovg_canvas_round_rect(p->g, 0, 0, (float)p->w, (float)p->h, (float)(8 * k), (float)(8 * k)); ink(p->g, l.back, 1); plutovg_canvas_fill(p->g);
    if (!small && F == &on_map) for (int i = 0; i < 2; i++) { double q = i ? 5.5 : 10; ink(p->g, 0x777777, 1); line(p->g, p->w - q * K - K, p->h - 2 * K, p->w - 2 * K, p->h - q * K - K, 1.6 * K); }   // the corner to pull
  }
  bool stale_ = msg && !replay;
  // the top bar
  char mode[48];
  snprintf(mode, sizeof mode, "%s", *U.mode ? U.mode : "—");
  size_t n = strlen(mode);
  if (n && mode[n - 1] == '*') mode[n - 1] = 0;
  const char *why = NULL;
  for (int i = 0; i < 3; i++) if (U.has_armed && !U.armed && !strcmp(mode, notes[i][0])) why = notes[i][1];
  snprintf(key, sizeof key, "%s|%s|%d%d|%d%d%d|%d|%d%d", mode, why ? why : "", U.has_armed, U.armed, VIDEO.available, VIDEO.running, VIDEO.window, F->b->hot > 0 && F->b->hot <= F->b->zones ? F->b->zone[F->b->hot - 1].act : 0, small, panel_window_open());
  if (changed(P_HEAD, key)) {
    F->b->zones = 0;
    double W = p->w / K, x = W - 9;
    pround(&top, 4, 4, W - 8, 30, 6, l.box, 1, l.line_, 1);
    if (!small && F == &on_map) {
      double hh = p->h / K;
      board_zone(F->b, W - 6, 34, 6, hh - 50, A_HUD_SIZE_X, 0, "Drag to resize"); board_zone(F->b, 0, hh - 6, W - 17, 6, A_HUD_SIZE_Y, 0, "Drag to resize"); board_zone(F->b, W - 17, hh - 17, 17, 17, A_HUD_SIZE, 0, "Drag to resize");
    }
    if (F == &on_map) {
      board_zone(F->b, 0, 0, W, HEAD_H, A_HUD_MOVE, 0, NULL);
      x -= 26; head_button(&top, &l, x, 24, A_HUD_FOLD, small ? "+" : "–", false, "Fold / unfold");
      x -= 30; head_button(&top, &l, x, 24, A_PANEL_WINDOW, "↗", panel_window_open(), panel_window_open() ? "Close the flight panel's own window" : "Open in its own window");
    } else x += 4;
    if (VIDEO.available) {
      x -= 38; head_button(&top, &l, x, 32, A_VIDEO_WINDOW, NULL, VIDEO.window, VIDEO.window ? "Close the video window (the video comes back here)" : "The FPV video in its own window, always on top");
      x -= 30; head_button(&top, &l, x, 24, A_VIDEO, NULL, VIDEO.running, VIDEO.running ? "Stop the video receiver" : "Start the video receiver");
    }
    const char *a = !U.has_armed ? "" : U.armed ? "ARMED" : "disarmed";
    double aw = *a ? pwide(&top, SANSB, 13, a) + 6 : 0, left = x - 6 - aw - 11;
    if (*a) ptext(&top, SANSB, 13, x - 6 - aw + 6, 24, U.armed ? l.armed : l.idle, LEFT, a);
    char m[100];
    snprintf(m, sizeof m, "%s%s%s", mode, why ? " · " : "", why ? why : "");
    float size = 15;
    while (size > 9 && pwide(&top, MONOB, size, m) > left) size -= .5f;
    while (strlen(m) > 2 && pwide(&top, MONOB, size, m) > left) m[strlen(m) - 1] = 0;
    ptext(&top, MONOB, size, 11, 24, l.ink, LEFT, m);
    done(P_HEAD, s);
  }
  if (msg && F->all) {
    pround(&d, 4, 0, 292, 22, 4, replay ? 0x4a2a00 : 0xb71c1c, 1, 0, 0);
    done(P_MSG, s);
  }
  if (msg && (F->all || strcmp(F->said, msg))) {
    snprintf(F->said, sizeof F->said, "%s", msg);
    pround(&d, 4, 0, 292, 22, 4, replay ? 0x4a2a00 : 0xb71c1c, 1, 0, 0);
    ptext(&d, SANSB, 13, 150, 16, replay ? 0xffcc80 : 0xffffff, MIDDLE, msg);
    done(P_MSG, s);
  }
  if (small) { F->all = false; return; }
  bool fresh = age_of(U.link_at) < 5;
  snprintf(key, sizeof key, "%d%d|%g|%g|%g|%g|%g|%g|%g", fresh, stale_, U.lq_up, U.lq_down, U.rssi_up, U.rssi_down, U.snr_up, U.snr_down, U.tx_mw);
  if (changed(P_LINK, key)) {
    clear_part(P_LINK, s, &l);
    pround(&d, 4, F->part[P_LINK].y, 292, 73, 6, l.box, 1, l.line_, 1);
    prect(&d, 145, F->part[P_LINK].y + 5, 1, 63, l.line_, 1);
    link_half(&d, &l, true, 13, 124); link_half(&d, &l, false, 154, 133);
    done(P_LINK, s);
  }
  double kmh = known(U.speed) ? U.speed * 3.6 : NONE, tgt = target_alt();
  bool video = video_in_panel();
  {
    double q = F->part[P_DISPLAY].y;
    snprintf(key, sizeof key, "%d%d|%.1f|%.1f|%.1f|%.1f|%.2f|%.1f", video, stale_, U.pitch, U.roll, kmh, U.alt, U.vario, tgt);
    bool redraw = changed(P_DISPLAY, key), round_ = C.classic && !video;
    Box at = round_ ? box((int)lround(d.x + 21 * d.k), (int)lround(d.y + (q + 7) * d.k), (int)lround(258 * d.k), (int)lround(258 * d.k))
                    : box((int)lround(d.x + 8 * d.k), (int)lround(d.y + (q + 4) * d.k), (int)lround(284 * d.k), (int)lround((C.classic ? 264 : 252.9) * d.k));
    if (redraw || video) {
      pic_fit(&F->display, at.w, at.h);
      Pic *disp = F->display;
      pic_clear(disp, NULL, 0);
      if (redraw) { clear_part(P_DISPLAY, s, &l); pround(&d, 4, q, 292, F->part[P_DISPLAY].h, 6, l.box, 1, l.line_, 1); }
      if (video) { video_draw_panel(p, at); overlay(disp, kmh, U.alt, U.vario); }
      else if (C.classic) horizon(disp);
      else pfd(disp, kmh, U.alt, U.vario, tgt);
      if (round_ && known(U.vario)) {   // its own vertical speed bar, at the left
        double f = clampd(fabs(U.vario) / VS_FULL, 0, 1) * 130;
        prect(&d, 8, U.vario >= 0 ? q + 136 - f : q + 136, 13, f, U.vario >= 0 ? 0x43a047 : 0xe53935, 1);
      }
      if (round_) for (int i = 0; i <= 4; i++) prect(&d, 8, q + 6 + 65 * i, 13, i == 2 ? 2 : 1, LIGHT ? 0x888888 : i == 2 ? 0xcccccc : 0x999999, 1);
      blit(p, at.x, at.y, disp, NULL, box(0, 0, p->w, p->h), stale_ ? 110 : 256);
      if (!round_) corners(p, at, (int)ceil(4 * d.k), l.box);
      done(P_DISPLAY, s);
    }
  }
  char vs[24] = "—";
  if (known(U.vario)) snprintf(vs, sizeof vs, "%s%.1f", U.vario > 0 ? "+" : "", U.vario);
  u32 vc = known(U.vario) && U.vario > .3 ? 0x4caf50 : known(U.vario) && U.vario < -.3 ? 0xe53935 : 0;
  snprintf(key, sizeof key, "%d|%s|%.0f|%.0f|%d", stale_, vs, C.classic ? kmh : 0, C.classic ? U.alt : 0, video);
  if (changed(P_STRIP, key)) {
    double q = F->part[P_STRIP].y;
    clear_part(P_STRIP, s, &l);
    if (!C.classic) {
      ptext(&d, SANS, 11, 8, q + 11, l.label, LEFT, "GS km/h"); ptext(&d, SANS, 11, 195.5, q + 11, l.label, LEFT, "ALT m ASL");
      ptext(&d, MONOB, 16.25f, 295, q + 15, vc ? vc : l.label, RIGHT, vs); ptext(&d, SANS, 11, 295, q + 29, l.label, RIGHT, "m/s");
    } else {
      static const char *names[3] = {"Speed", "Altitude", "Vert. speed"}, *units[3] = {"km/h", "m ASL", "m/s"};
      pround(&d, 4, q, 292, 74, 6, l.box, 1, l.line_, 1);
      for (int i = 0; i < 3; i++) {
        double x = 13 + 274. / 6 * (2 * i + 1);
        ptext(&d, SANS, 12, x, q + 17, l.label, MIDDLE, names[i]); ptext(&d, SANS, 11, x, q + 66, l.label, MIDDLE, units[i]);
        ptext(&d, MONO, i == 2 && strlen(vs) > 4 ? 25 : 31, x, q + 48, i == 2 && vc ? vc : l.ink, MIDDLE, i == 2 ? vs : whole(b, sizeof b, i ? U.alt : kmh));
      }
    }
    done(P_STRIP, s);
  }
  double range = NONE, brg = NONE;
  if (known(U.home_lat) && known(U.lat)) {
    range = metres_between(U.home_lat, U.home_lon, U.lat, U.lon);
    double r = PI / 180, dl = (U.lon - U.home_lon) * r;
    brg = fmod(atan2(sin(dl) * cos(U.lat * r), cos(U.home_lat * r) * sin(U.lat * r) - sin(U.home_lat * r) * cos(U.lat * r) * cos(dl)) / r + 360, 360);
  }
  snprintf(key, sizeof key, "%d|%.0f|%.0f|%.0f|%.6f|%.6f|%.0f|%d", stale_, U.heading, range, brg, U.lat, U.lon, U.sats, U.fix >= 3);
  if (changed(P_NAV, key)) {
    double q = F->part[P_NAV].y;
    clear_part(P_NAV, s, &l);
    pround(&d, 4, q, 292, 95, 6, l.box, 1, l.line_, 1);
    ptext(&d, SANS, 12, 13, q + 26, l.label, LEFT, "Heading");
    ptext(&d, MONO, 31, 150, q + 33, l.ink, MIDDLE, known(U.heading) ? say_to(b, sizeof b, "%03d°", ((int)lround(U.heading) % 360 + 360) % 360) : "—");
    ptext(&d, SANS, 12, 13, q + 51, l.label, LEFT, "Bearing");
    ptext(&d, SANS, 13, 13 + pwide(&d, SANS, 12, "Bearing") + 4, q + 51, l.ink, LEFT, known(brg) && range >= 2 ? say_to(b, sizeof b, "%03d°", (int)lround(brg) % 360) : "—");
    ptext(&d, SANS, 12, 154, q + 51, l.label, LEFT, "Range");
    ptext(&d, SANS, 13, 154 + pwide(&d, SANS, 12, "Range") + 4, q + 51, l.ink, LEFT, known(range) ? say_to(t, sizeof t, "%s m", thousands(b, sizeof b, floor(range + .5), 0)) : "—");
    ptext(&d, MONO, 13, 13, q + 68, l.ink, LEFT, known(U.lat) ? say_to(t, sizeof t, "%.6f, %.6f", U.lat, U.lon) : "—");
    ptext(&d, SANS, 12, 13, q + 86, l.label, LEFT, "Sats");
    ptext(&d, SANS, 13, 13 + pwide(&d, SANS, 12, "Sats") + 4, q + 86, l.ink, LEFT, known(U.sats) ? say_to(t, sizeof t, "%.0f%s", U.sats, U.fix >= 3 ? "" : " · no fix") : "—");
    done(P_NAV, s);
  }
  if (known(U.volt)) max_cells = fmax(max_cells, ceil(U.volt / 4.35));
  snprintf(key, sizeof key, "%d|%.2f|%.1f|%.0f|%d|%d|%g|%g", stale_, U.volt, U.amp, U.mah, C.series, C.parallel, C.mohm, max_cells);
  if (changed(P_BATT, key)) {
    double q = F->part[P_BATT].y, cells = C.series ? C.series : max_cells;
    clear_part(P_BATT, s, &l);
    if (!known(U.volt) || U.volt < 1) { pround(&d, 4, q, 292, 63, 6, l.box, 1, 0, 0); ptext(&d, MONO, 32, 150, q + 32, l.ink, MIDDLE, "—"); }
    else {
      double pc = U.volt / cells, pct = cell_percent(pc + (known(U.amp) ? fmax(0, U.amp) / maxi(1, C.parallel) : 0) * C.mohm / 1000);
      pround(&d, 4, q, 292, 63, 6, pct >= 66 ? 0x1b7a1b : pct >= 33 ? 0xe65100 : 0xb71c1c, 1, 0, 0);
      snprintf(b, sizeof b, "%.2f", pc);
      double ww = pwide(&d, MONO, 32, b) + pwide(&d, MONO, 14, " V"), x = 150 - ww / 2;
      ptext(&d, MONO, 32, x, q + 32, 0xffffff, LEFT, b); ptext(&d, MONO, 14, x + ww, q + 32, 0xffffff, RIGHT, " V");
      char amp[24] = "", mah[60] = "", num[24];
      if (known(U.amp)) snprintf(amp, sizeof amp, "%.1f", U.amp);
      if (known(U.mah)) snprintf(mah, sizeof mah, "%s%s mAh", *amp ? "  -  " : "", thousands(num, sizeof num, U.mah, 0));
      double aw = *amp ? pwide(&d, MONOB, 17.5f, amp) + pwide(&d, MONO, 14, " A") : 0, mw = pwide(&d, MONO, 14, mah);
      x = 150 - (aw + mw) / 2;
      if (*amp) { ptext(&d, MONOB, 17.5f, x, q + 54, 0xffffff, LEFT, amp); ptext(&d, MONO, 14, x + aw, q + 54, 0xffffff, RIGHT, " A"); }
      ptext(&d, MONO, 14, x + aw, q + 54, 0xffffff, LEFT, mah);
    }
    done(P_BATT, s);
  }
  F->all = false;
}

// ---- the panel in its own window, for a second screen (the page's: static/panel.html). The panel fits the window, and the
// window takes the panel's shape once the mouse lets go
static Own own = {.at = &S.panel};
static struct { int w, h; double scale; } shaped; static double shape_at, ours; static bool folded_it;
bool panel_window_open(void) { return own.w != NULL; }
bool panel_window_seen(void) { return own_seen(&own); }
#define LEAST .6
#define MOST 4.
static double fits(double w, double h) { return clampd(fmin(w / (WIDTH * K), (h / K - HEAD_H - 4) / (msg_h() + body_h() + 4)), LEAST, MOST); }
static void window_draw(void) {
  SDL_Surface *to = SDL_GetWindowSurface(own.w);
  if (!to || to->w < 1 || to->h < 1) return;
  F = &in_window;
  if (own.again) F->all = true;
  bool whole = F->all;
  F->fresh = box(0, 0, 0, 0);
  draw(fits(to->w, to->h));
  F = &on_map;
  Pic *p = PANEL.t.p;
  int x = maxi(0, (to->w - p->w) / 2);
  if (whole || in_window.fresh.w > p->w) {
    u32 c = look().back;
    SDL_FillRect(to, NULL, SDL_MapRGB(to->format, c >> 16, c >> 8 & 255, c & 255));
    own_show(&own, p, x, 0, box(0, 0, p->w, p->h));
    SDL_UpdateWindowSurface(own.w);
  } else own_show(&own, p, x, 0, in_window.fresh);
  PANEL.t.x = x; PANEL.t.y = 0; PANEL.t.on = true;
  own.again = false;
  static char title[240], now[240];
  char m[200]; bool replay;
  const char *says = hud_message(m, sizeof m, &replay);
  snprintf(now, sizeof now, "UAV telemetry%s%s", says ? ": " : "", says ? says : "");
  if (strcmp(now, title) || whole) { SDL_SetWindowTitle(own.w, now); memcpy(title, now, sizeof title); }
}
static void shape(void) {
  shape_at = 0;
  if (own_whole(&own) || own.hidden) return;
  SDL_Rect r; int w, h, x, y, top = 0;
  SDL_GetWindowSize(own.w, &w, &h); SDL_GetWindowPosition(own.w, &x, &y); SDL_GetWindowBordersSize(own.w, &top, NULL, NULL, NULL);
  double s = fits(w, h);
  if (shaped.w) { double a = (double)w / shaped.w - 1, b = (double)h / shaped.h - 1; s = shaped.scale * (1 + (a * b > 0 ? (fabs(a) > fabs(b) ? a : b) : a + b)); }
  bool room = !SDL_GetDisplayUsableBounds(maxi(0, SDL_GetWindowDisplayIndex(own.w)), &r);
  if (room) s = fmin(s, fits(r.w, r.h - top));
  s = clampd(s, LEAST, MOST);
  shaped.scale = s; shaped.w = (int)ceil(WIDTH * s * K); shaped.h = (int)ceil(tall(&in_window, s));
  if (abs(w - shaped.w) < 2 && abs(h - shaped.h) < 2) return;
  ours = now_s() + .4;
  if (room && y + shaped.h > r.y + r.h) SDL_SetWindowPosition(own.w, x, maxi(r.y + top, r.y + r.h - shaped.h));
  SDL_SetWindowSize(own.w, shaped.w, shaped.h);
}
void panel_window(bool open) {
  if (open == panel_window_open()) return;
  if (open) {
    double s = clampd(S.hud_scale, LEAST, MOST);
    if (!own_open(&own, "UAV telemetry", (int)ceil(WIDTH * s * K), (int)ceil(tall(&in_window, s)), 0, (int)(WIDTH * LEAST * K), (int)tall(&in_window, LEAST))) return;
    shaped.w = 0; shape_at = now_s() + .05; PANEL.hot = -1;
  } else own_close(&own);
  bool fold = open ? !S.hud_folded : folded_it && S.hud_folded;     // the one on the map makes room, as the page's
  folded_it = open && fold;
  if (fold) act(A_HUD_FOLD, 0);
  hud_draw();
}
bool panel_window_event(const SDL_Event *e) {
  if (!own_event(&own, e)) return false;
  int was = PANEL.hot;
  if (e->type == SDL_WINDOWEVENT) {
    int w = e->window.event;
    if (w == SDL_WINDOWEVENT_CLOSE) { panel_window(false); return true; }
    if (w == SDL_WINDOWEVENT_LEAVE) PANEL.hot = -1;
    if (w == SDL_WINDOWEVENT_SIZE_CHANGED && now_s() > ours) shape_at = now_s() + .25;
  }
  if (e->type == SDL_MOUSEMOTION) PANEL.hot = board_hit(&PANEL, e->motion.x, e->motion.y);
  if (e->type == SDL_MOUSEBUTTONDOWN && e->button.button == SDL_BUTTON_LEFT) { const Zone *z = board_zone_at(&PANEL, e->button.x, e->button.y); if (z) act(z->act, z->arg); }
  if (own.w && PANEL.hot != was) hud_draw();
  return true;
}
void panel_window_tick(void) {
  if (!own.w) return;
  if (shape_at && now_s() >= shape_at) { if (SDL_GetGlobalMouseState(NULL, NULL) & SDL_BUTTON_LMASK) shape_at = now_s() + .1; else shape(); }
  if (own.again && !own.hidden) window_draw();
}
double panel_window_wake(void) { return !own.w ? 0 : own.again && !own.hidden ? now_s() : shape_at; }
void panel_shot(const char *file) { if (own.w) { window_draw(); own_shot(&own, file); } }
void panel_size(int w, int h) { if (own.w) SDL_SetWindowSize(own.w, w, h); }

void hud_draw(void) {
  F = &on_map;
  draw(S.hud_scale);
  if (own_seen(&own)) window_draw();
}
