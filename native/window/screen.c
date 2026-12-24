#include "ui.h"
Pic *SCREEN;
double K = 1;
Box SIDEBOX, MAPBOX, CHART;

static Box where(const Thing *t) {
  if (!t->on || !t->p) return box(0, 0, 0, 0);
  Box b = box((int)floor(t->x), (int)floor(t->y), t->p->w + t->sub, t->p->h + t->sub);
  return empty(t->clip) ? b : cut(b, t->clip);
}
void thing_put(Thing *t, bool on, double x, double y) {
  if (!t->sub) { x = floor(x + .5); y = floor(y + .5); } else { x = floor(x * 16 + .5) / 16; y = floor(y * 16 + .5) / 16; }
  if (t->on == on && (!on || (t->x == x && t->y == y))) return;
  stain(t->was);
  t->on = on; t->x = x; t->y = y;
  stain(t->was = where(t));
}
void thing_new(Thing *t) { stain(t->was); stain(t->was = where(t)); }
void thing_draw(const Thing *t, Box c) {
  if (!t->on || !t->p) return;
  if (!empty(t->clip)) c = cut(c, t->clip);
  if (empty(cut(c, where(t)))) return;
  int o = t->opacity ? t->opacity : 256;
  if (t->sub) blit_part(SCREEN, t->x, t->y, t->p, c, o); else blit(SCREEN, (int)t->x, (int)t->y, t->p, NULL, c, o);
}
void board_start(Board *b, double w, double h, Page *d) {
  if (!pic_fit(&b->t.p, (int)ceil(w * K), (int)ceil(h * K))) pic_clear(b->t.p, NULL, 0);
  b->zones = 0;
  *d = (Page){b->t.p, K, 0, 0};
}
void board_zone(Board *b, double x, double y, double w, double h, int act, int arg, const char *tip) {
  if ((y + h) * K <= 0 || y * K >= b->t.p->h) return;   // scrolled out of it
  if (b->zones < countof(b->zone)) b->zone[b->zones++] = (Zone){box((int)(x * K), (int)(y * K), (int)ceil(w * K), (int)ceil(h * K)), act, arg, tip};
}
int board_hit(const Board *b, int x, int y) {
  if (!b->t.on || !b->t.p) return -1;
  x -= (int)b->t.x; y -= (int)b->t.y;
  if (x < 0 || y < 0 || x >= b->t.p->w || y >= b->t.p->h) return -1;
  for (int i = b->zones - 1; i >= 0; i--) { Box z = b->zone[i].b; if (x >= z.x && y >= z.y && x < z.x + z.w && y < z.y + z.h) return i + 1; }
  return 0;
}
const Zone *board_zone_at(const Board *b, int x, int y) { int i = board_hit(b, x, y); return i > 0 ? b->zone + i - 1 : NULL; }
bool hot(const Board *b, int act, int arg) { return b->hot > 0 && b->hot <= countof(b->zone) && b->zone[b->hot - 1].act == act && b->zone[b->hot - 1].arg == arg; }
int MOUSE_X = -1, MOUSE_Y = -1;
bool board_settle(Board *b) {
  if (b->hot < 0) return false;
  Zone was = b->hot > 0 && b->hot <= countof(b->zone) ? b->zone[b->hot - 1] : (Zone){0};
  int h = board_hit(b, MOUSE_X, MOUSE_Y);
  if (h < 0) h = 0;
  Zone now = h > 0 ? b->zone[h - 1] : (Zone){0};
  b->hot = h;
  return was.act != now.act || was.arg != now.arg;
}
