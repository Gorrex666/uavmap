// The parts of a form, as the browser draws them in the page's left panel: rows, buttons, menus, boxes to tick and
// fields to type in; and the question with two buttons. side.c, data.c and vidset.c are made of them.
#include "ui.h"
int FOCUS;                             // the field that has the keyboard, 0
Text CFG;                              // what is in the editor of config.ini
static Text one; static char before[600];   // the field that is typed in, and what it was
static Text *typed(void) { return FOCUS == F_CFG ? &CFG : &one; }
static bool thin(int id) { return id >= F_WP && id < F_DATA; }     // in the box of a waypoint: a line under it, at the right
static Font font_of(int id) { return id == F_CFG || thin(id) ? MONO : SANS; }
static float size_of(int id) { return id == F_CFG ? 11 : thin(id) ? 15 : 13; }
void forms_again(void) { side_again(); vid_again(); edit_again(); }
#define EDGE_ (LIGHT ? 0xb0b0b0 : 0x555555)
#define PAPER (LIGHT ? 0xffffff : 0x1e1e1e)

void text_set(Text *t, const char *s) {
  int n = (int)strlen(s);
  if (n + 1 > t->room) t->s = grow(t->s, (size_t)(t->room = n + 1024));
  memcpy(t->s, s, (size_t)n + 1); t->n = n; t->at = t->from = n; t->sx = 0; t->top = 0; t->follow = true;
}
static double wide_to(int id, const char *s, int n) {   // of its first n bytes, page pixels
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page d = {ruler, K, 0, 0}; char b[1600];
  n = mini(n, (int)sizeof b - 1); memcpy(b, s, (size_t)n); b[n] = 0;
  return pwide(&d, font_of(id), size_of(id), b);
}
static int after(const char *s, int i) { i++; while ((s[i] & 0xc0) == 0x80) i++; return i; }
static int before_(const char *s, int i) { if (i) i--; while (i && (s[i] & 0xc0) == 0x80) i--; return i; }
static int line_start(const Text *t, int i) { while (i && t->s[i - 1] != '\n') i--; return i; }
static int line_end(const Text *t, int i) { while (i < t->n && t->s[i] != '\n') i++; return i; }
static int place_in(int id, const Text *t, int from, double x) {   // the letter at x of the line that starts there
  int end = line_end(t, from), i = from;
  double w = 0;
  while (i < end) { int j = after(t->s, i); double v = wide_to(id, t->s + from, j - from); if (x < (w + v) / 2) break; w = v; i = j; }
  return i;
}
static void changed_text(void) { typed()->follow = true; forms_again(); if (FOCUS != F_CFG) field_typed(FOCUS, one.s ? one.s : "", false); }
static void put_text(const char *s, int n) {   // instead of what is chosen
  Text *t = typed();
  int a = mini(t->at, t->from), b = maxi(t->at, t->from);
  if (t->n - (b - a) + n > (FOCUS == F_CFG ? 190000 : 500)) return;
  if (t->n + n + 1 > t->room) t->s = grow(t->s, (size_t)(t->room = t->n + n + 4096));
  memmove(t->s + a + n, t->s + b, (size_t)(t->n - b) + 1);
  memcpy(t->s + a, s, (size_t)n);
  t->n += n - (b - a); t->at = t->from = a + n;
  changed_text();
}
void form_leave(void) {                // the field is done: what was typed counts
  if (!FOCUS) return;
  int id = FOCUS;
  FOCUS = 0; forms_again();
  if (id != F_CFG && strcmp(one.s, before)) { char v[600]; snprintf(v, sizeof v, "%s", one.s); field_typed(id, v, true); }
}
static void enter(int id) {
  if (FOCUS == id) return;
  form_leave();
  if (id != F_CFG) { char v[600] = ""; field_says(id, v, sizeof v); text_set(&one, v); snprintf(before, sizeof before, "%s", v); }
  FOCUS = id; SDL_StartTextInput(); forms_again();
}
static Box field_box; static Board *field_on;   // where the field with the keyboard is
static void reach(int x, int y, bool more) {
  Text *t = typed(); Box b = field_box;
  double px = (x - field_on->t.x - b.x) / K - 4 + t->sx; int from = 0;
  if (FOCUS == F_CFG) {
    int row = t->top + (int)floor(((y - field_on->t.y - b.y) / K - 3) / CFG_ROW);
    for (int i = 0; i < row; i++) { int e = line_end(t, from); if (e >= t->n) break; from = e + 1; }
  }
  t->at = place_in(FOCUS, t, from, px);
  if (!more) t->from = t->at;
  t->follow = true; forms_again();
}
void form_press(Board *on, const Zone *z, int x, int y, int clicks) {
  bool more = FOCUS == z->arg && (SDL_GetModState() & KMOD_SHIFT);
  enter(z->arg); field_on = on; field_box = z->b;
  if (clicks == 2 && FOCUS != F_CFG) { one.from = 0; one.at = one.n; forms_again(); return; }
  reach(x, y, more);
}
void form_drag(int x, int y) { if (FOCUS && field_on) reach(x, y, true); }
void form_text(const char *s) { if (FOCUS) put_text(s, (int)strlen(s)); }
bool form_key(int k, int mod) {        // true: it was for the field
  if (!FOCUS) return false;
  if (k == SDLK_F11) return false;
  Text *t = typed(); bool shift = mod & KMOD_SHIFT, ctrl = mod & KMOD_CTRL, many = FOCUS == F_CFG; int at = t->at, a = mini(t->at, t->from), b = maxi(t->at, t->from);
  if (k == SDLK_ESCAPE && thin(FOCUS)) { form_leave(); return false; }   // the box closes, what was typed counts
  if (k == SDLK_ESCAPE) { if (!many) text_set(&one, before); changed_text(); form_leave(); return true; }
  if (k == SDLK_RETURN || k == SDLK_KP_ENTER) { if (many) put_text("\n", 1); else form_leave(); return true; }
  if (k == SDLK_TAB) {                 // the next field of the same form
    Board *on = field_on; int id = FOCUS, first = 0, next = 0; bool seen = false;
    for (int i = 0; on && i < on->zones; i++) if (on->zone[i].act == A_FIELD) { int q = on->zone[i].arg; if (!first) first = q; if (seen && !next) next = q; if (q == id) seen = true; }
    if (!next) next = first;
    form_leave();
    if (next && next != id) { enter(next); one.from = 0; for (int i = 0; i < on->zones; i++) if (on->zone[i].act == A_FIELD && on->zone[i].arg == next) field_box = on->zone[i].b; }
    return true;
  }
  if (ctrl && k == SDLK_a) { t->from = 0; t->at = t->n; forms_again(); return true; }
  if (ctrl && (k == SDLK_c || k == SDLK_x)) {
    if (b > a) { char *s = need((size_t)(b - a) + 1); memcpy(s, t->s + a, (size_t)(b - a)); SDL_SetClipboardText(s); free(s); if (k == SDLK_x) put_text("", 0); }
    return true;
  }
  if (ctrl && k == SDLK_v) {
    char *s = SDL_GetClipboardText(), *o = s;
    for (char *q = s; *q; q++) if (*q != '\r' && (many || *q != '\n')) *o++ = *q;
    *o = 0; put_text(s, (int)(o - s)); SDL_free(s); return true;
  }
  switch (k) {
    case SDLK_BACKSPACE: if (a == b) t->from = before_(t->s, at); if (t->at != t->from) put_text("", 0); return true;
    case SDLK_DELETE: if (a == b && at < t->n) t->from = after(t->s, at); if (t->at != t->from) put_text("", 0); return true;
    case SDLK_LEFT: at = !shift && a < b ? a : before_(t->s, at); break;
    case SDLK_RIGHT: at = !shift && a < b ? b : at < t->n ? after(t->s, at) : at; break;
    case SDLK_HOME: at = ctrl ? 0 : line_start(t, at); break;
    case SDLK_END: at = ctrl ? t->n : line_end(t, at); break;
    case SDLK_UP: case SDLK_DOWN: case SDLK_PAGEUP: case SDLK_PAGEDOWN: {
      bool up = k == SDLK_UP || k == SDLK_PAGEUP;
      if (!many) { if (field_number(FOCUS)) form_spin(FOCUS, up ? 1 : -1); return true; }
      int from = line_start(t, at); double x = wide_to(FOCUS, t->s + from, at - from);
      for (int i = k == SDLK_PAGEUP || k == SDLK_PAGEDOWN ? CFG_ROWS - 1 : 1; i; i--) { if (up) { if (!from) break; from = line_start(t, from - 1); } else { int e = line_end(t, from); if (e >= t->n) break; from = e + 1; } }
      at = place_in(FOCUS, t, from, x); break; }
    default: return true;              // a letter: it comes as text
  }
  t->at = at; if (!shift) t->from = at;
  t->follow = true; forms_again();
  return true;
}
void form_spin(int id, int by) {       // the small arrows of a number
  char v[600] = ""; double lo, hi, step, other = field_range(id, &lo, &hi, &step);
  if (FOCUS == id) snprintf(v, sizeof v, "%s", one.s); else field_says(id, v, sizeof v);
  double now = *v ? atof(v) : other;
  snprintf(v, sizeof v, "%.7g", clampd(now + by * step, lo, hi));
  form_put(id, v);
  field_typed(id, v, !thin(id)); forms_again();
}
void form_put(int id, const char *v) { if (FOCUS == id) { text_set(&one, v); snprintf(before, sizeof before, "%s", v); } }

// ---- drawing
static bool over(Form *f, int act, int arg) { return f->ha == act && f->hg == arg && act; }
Form form_on(Board *b, double w, double h, double tall, double gap) {
  Form f = {.b = b, .tall = tall, .gap = gap};
  if (b->hot > 0 && b->hot <= countof(b->zone)) { f.ha = b->zone[b->hot - 1].act; f.hg = b->zone[b->hot - 1].arg; }
  board_start(b, w, h, &f.d);
  return f;
}
static u32 soft(bool off) { return off ? (LIGHT ? 0x999999 : 0x777777) : T.ink; }
static void words(Form *f, Font k, float size, double x, double y, u32 c, double room, const char *s) {
  char t[600]; snprintf(t, sizeof t, "%s", s); shorten(&f->d, k, size, t, sizeof t, room); ptext(&f->d, k, size, x, y, c, LEFT, t);
}
void form_words(Form *f, double x, u32 c, const char *s) { if (!f->dry) ptext(&f->d, SANS, 13, x, f->y + f->tall / 2 + 4.7, c, LEFT, s); }
void form_label(Form *f, const char *s) { form_words(f, f->x, LIGHT ? 0x455a64 : 0xb0bec5, s); }
void form_note(Form *f, float size, u32 c, const char *s) {   // as many lines as it takes
  static char row[24][200];
  if (!s || !*s) return;
  int n = wrap(&f->d, SANS, size, s, f->w, row, countof(row)); double high = size > 12 ? 16 : 16.2;
  if (!f->dry) for (int i = 0; i < n; i++) ptext(&f->d, SANS, size, f->x, f->y + high * i + 12, c, LEFT, row[i]);
  f->y += high * n + f->gap;
}
void form_select(Form *f, double x, double w, int id, bool off, const char *tip) {
  if (f->dry) return;
  const char *name[OPTIONS]; int n = 0, at = select_of(id, name, &n);
  bool open = MENU_OPEN == M_SELECT && CHOOSING == id;
  pround(&f->d, x, f->y, w, f->tall, thin(id) ? 12 : 3, off ? (LIGHT ? 0xf5f5f5 : 0x1a1a1a) : over(f, A_SELECT, id) ? (LIGHT ? 0xf5f5f5 : 0x262626) : PAPER, 1, open ? 0x26a69a : EDGE_, 1);
  if (at >= 0 && at < n) words(f, SANS, thin(id) ? 12 : 13, x + (thin(id) ? 10 : 6), f->y + f->tall / 2 + 4.7, soft(off), w - 26, name[at]);
  plutovg_canvas_t *g = f->d.p->g; double cx = x + w - 11, cy = f->y + f->tall / 2;
  ink(g, soft(off), 1); line(g, (cx - 3.5) * K, (cy - 2) * K, cx * K, (cy + 1.8) * K, 1.7 * K); line(g, cx * K, (cy + 1.8) * K, (cx + 3.5) * K, (cy - 2) * K, 1.7 * K);
  if (!off) board_zone(f->b, x, f->y, w, f->tall, A_SELECT, id, tip);
}
void form_field(Form *f, double x, double w, int id, const char *hint, bool off, const char *tip) {
  if (f->dry) return;
  char v[600] = ""; bool mine = FOCUS == id && !off, line_ = thin(id), number = field_number(id) && !line_;
  if (!mine) field_says(id, v, sizeof v);
  const char *s = mine ? one.s : v; double y = f->y, h = f->tall, room = w - (number ? 24 : 9), base = y + h / 2 + 4.7, sx = 0;
  if (line_) prect(&f->d, x, y + h - 1, w, 1, TEAL, 1); else pround(&f->d, x, y, w, h, 3, off ? (LIGHT ? 0xf5f5f5 : 0x1a1a1a) : PAPER, 1, mine ? 0x26a69a : EDGE_, 1);
  if (line_) sx = fmin(0, wide_to(id, s, (int)strlen(s)) - room + 2);
  TEXT_CLIP = box((int)((x + 3) * K), (int)(y * K), (int)((room + 3) * K), (int)ceil(h * K));
  if (mine) {
    double at = wide_to(id, s, one.at);
    if (one.follow) { if (at - one.sx > room - 2) one.sx = at - room + 2; if (at < one.sx) one.sx = at; one.follow = false; }
    if (line_ && sx < 0) one.sx = sx; else if (line_ && one.sx < 0) one.sx = 0;
    sx = one.sx; field_on = f->b; field_box = box((int)(x * K), (int)(y * K), (int)ceil(w * K), (int)ceil(h * K));
    int a = mini(one.at, one.from), b = maxi(one.at, one.from);
    if (b > a) { double p = clampd(wide_to(id, s, a) - sx, 0, room), q = clampd(wide_to(id, s, b) - sx, 0, room); prect(&f->d, x + 5 + p, y + 4, q - p, h - 8, LIGHT ? 0x9fd8d1 : 0x1f6f67, 1); }
    prect(&f->d, x + 4.5 + clampd(at - sx, 0, room), y + 4, 1, h - 8, T.ink, 1);
  }
  if (*s) ptext(&f->d, font_of(id), size_of(id), x + 5 - sx, base, line_ ? (LIGHT ? 0x212121 : 0xe0e0e0) : soft(off), LEFT, s); else if (hint && line_) ptext(&f->d, SANS, 12, x + w - 3, base, 0x777777, RIGHT, hint); else if (hint) ptext(&f->d, SANS, 13, x + 5, base, 0x777777, LEFT, hint);
  TEXT_CLIP = box(0, 0, 0, 0);
  if (off) return;
  board_zone(f->b, x, y, w - (number ? 16 : 0), h, A_FIELD, id, tip);
  if (number) for (int up = 0; up < 2; up++) {   // its small arrows
    double q = up ? y + 1 : y + h / 2, cx = x + w - 9, cy = q + h / 4 - .5; int k = up ? -1 : 1;
    if (over(f, A_SPIN, id * 2 + up)) prect(&f->d, x + w - 16, q, 15, h / 2 - 1, LIGHT ? 0xdddddd : 0x3a3a3a, 1);
    plutovg_canvas_t *g = f->d.p->g;
    plutovg_canvas_new_path(g); plutovg_canvas_move_to(g, (float)((cx - 3.3) * K), (float)((cy - 1.7 * k) * K)); plutovg_canvas_line_to(g, (float)((cx + 3.3) * K), (float)((cy - 1.7 * k) * K)); plutovg_canvas_line_to(g, (float)(cx * K), (float)((cy + 2 * k) * K));
    ink(g, T.soft, 1); plutovg_canvas_fill(g);
    board_zone(f->b, x + w - 16, q, 16, h / 2, A_SPIN, id * 2 + up, NULL);
  }
}
void form_editor(Form *f, double h) {  // config.ini
  if (f->dry) { f->y += h + f->gap; return; }
  double x = f->x, y = f->y, w = f->w; bool mine = FOCUS == F_CFG; Text *t = &CFG;
  pround(&f->d, x, y, w, h, 3, PAPER, 1, mine ? 0x26a69a : EDGE_, 1);
  board_zone(f->b, x, y, w, h, A_FIELD, F_CFG, "Your settings. Comments in the file explain each one.");
  f->y += h + f->gap;
  if (!t->s) return;
  int rows = 1, row = 0;
  for (int i = 0; i < t->n; i++) if (t->s[i] == '\n') { rows++; if (i < t->at) row++; }
  double room = w - 16;
  if (mine) {
    field_on = f->b; field_box = box((int)(x * K), (int)(y * K), (int)ceil(w * K), (int)ceil(h * K));
    if (t->follow) {
      int from = line_start(t, t->at); double at = wide_to(F_CFG, t->s + from, t->at - from);
      if (at - t->sx > room - 4) t->sx = at - room + 24;
      if (at < t->sx) t->sx = fmax(0, at - 24);
      if (row < t->top) t->top = row;
      if (row >= t->top + CFG_ROWS) t->top = row - CFG_ROWS + 1;
    }
  }
  t->follow = false; t->top = maxi(0, mini(t->top, rows - CFG_ROWS));
  int from = 0, a = mini(t->at, t->from), b = maxi(t->at, t->from);
  for (int i = 0; i < t->top; i++) from = line_end(t, from) + 1;
  TEXT_CLIP = box((int)((x + 3) * K), (int)((y + 1) * K), (int)((room + 5) * K), (int)((h - 2) * K));
  for (int i = 0; i < CFG_ROWS && from <= t->n; i++) {
    int end = line_end(t, from); double top = y + 3 + CFG_ROW * i; char q[1600]; int n = mini(end - from, (int)sizeof q - 1);
    memcpy(q, t->s + from, (size_t)n); q[n] = 0;
    if (mine && b > a && a <= end && b > from) {
      double p0 = clampd(wide_to(F_CFG, q, maxi(a, from) - from) - t->sx, 0, room), p1 = clampd(wide_to(F_CFG, q, mini(b, end) - from) - t->sx + (b > end ? 5 : 0), 0, room);
      prect(&f->d, x + 4 + p0, top, p1 - p0, CFG_ROW, LIGHT ? 0x9fd8d1 : 0x1f6f67, 1);
    }
    ptext(&f->d, MONO, 11, x + 4 - t->sx, top + 11.5, T.ink, LEFT, q);
    if (mine && t->at >= from && t->at <= end) { double c = wide_to(F_CFG, q, t->at - from) - t->sx; if (c >= 0 && c <= room + 2) prect(&f->d, x + 4 + c, top + 1, 1, CFG_ROW - 2, T.ink, 1); }
    from = end + 1;
  }
  TEXT_CLIP = box(0, 0, 0, 0);
  if (rows > CFG_ROWS) { double all = h - 6, bar = fmax(20, all * CFG_ROWS / rows); pround(&f->d, x + w - 7, y + 3 + (all - bar) * t->top / (rows - CFG_ROWS), 4, bar, 2, 0x888888, 1, 0, 0); }
}
static void tick(Form *f, double x, double y, bool on, bool off, bool lit) {
  pround(&f->d, x, y, 13, 13, 2.5, on ? (off ? 0x777777 : 0x26a69a) : lit ? (LIGHT ? 0xf0f0f0 : 0x3a3a3a) : LIGHT ? 0xffffff : 0x3b3b3b, 1, on ? (off ? 0x777777 : 0x26a69a) : LIGHT ? 0x767676 : 0x858585, 1);
  if (!on) return;
  plutovg_canvas_t *g = f->d.p->g; ink(g, LIGHT ? 0xffffff : 0x10201e, 1);
  line(g, (x + 3) * K, (y + 6.6) * K, (x + 5.5) * K, (y + 9.4) * K, 2 * K); line(g, (x + 5.3) * K, (y + 9.4) * K, (x + 10.2) * K, (y + 3.7) * K, 2 * K);
}
double form_check(Form *f, double x, int act, int arg, bool on, bool off, const char *label, const char *tip) {   // -> its width
  double w = 13 + (label ? 7 + pwide(&f->d, SANS, 13, label) : 0);
  if (f->dry) return w;
  double mid = f->y + f->tall / 2;
  tick(f, x, floor(mid - 6.5 + .5), on, off, over(f, act, arg));
  if (label) ptext(&f->d, SANS, 13, x + 20, mid + 4.7, soft(off), LEFT, label);
  if (!off) board_zone(f->b, x, mid - 9, w, 18, act, arg, tip);
  return w;
}
double form_button_at(Form *f, double x, double y, double w, double h, const char *label, int act, int arg, bool off, const char *tip) {
  if (w <= 0) w = pwide(&f->d, SANS, 13.3f, label) + 18;
  if (f->dry) return w;
  bool lit = !off && over(f, act, arg);
  pround(&f->d, x, y, w, h, 3, off ? (LIGHT ? 0xf5f5f5 : 0x1a1a1a) : LIGHT ? (lit ? 0xe0e0e0 : 0xeeeeee) : lit ? 0x3a3a3a : 0x2c2c2c, 1, EDGE_, 1);
  ptext(&f->d, SANS, 13.3f, x + w / 2, y + h / 2 + 4.8, soft(off), MIDDLE, label);
  if (!off) board_zone(f->b, x, y, w, h, act, arg, tip);
  return w;
}
void form_button(Form *f, const char *label, int act, int arg, bool off, const char *tip) {   // one after the other, on more rows when they do not fit
  double w = pwide(&f->d, SANS, 13.3f, label) + 18;
  if (f->bx > 0 && f->bx + w > f->w + .5) { f->bx = 0; f->y += 22 + 6; }
  form_button_at(f, f->x + f->bx, f->y, w, 22, label, act, arg, off, tip);
  f->bx += w + 6;
}
void form_buttons_end(Form *f) { if (f->bx > 0) f->y += 22 + f->gap; f->bx = 0; }

// ---- a question before something is removed
Board DIALOG;
static char question[700], yes_name[40]; static void (*yes)(int); static int yes_arg;
static void dialog_draw(void) {
  static char row[14][200];
  static Pic *ruler; pic_fit(&ruler, 4, 4);
  Page r = {ruler, K, 0, 0}; int n = wrap(&r, SANS, 13, question, 368, row, countof(row));
  double w = 400, h = 16 + 18 * n + 14 + 26 + 14;
  Form f = form_on(&DIALOG, w, h, 24, 6);
  pround(&f.d, 0, 0, w, h, 6, LIGHT ? 0xffffff : 0x232a2e, 1, LIGHT ? 0x90a4ae : 0x546e7a, 1);
  for (int i = 0; i < n; i++) ptext(&f.d, SANS, 13, 16, 28 + 18 * i, T.ink, LEFT, row[i]);
  double b = fmax(80, pwide(&f.d, SANS, 13.3f, yes_name) + 24);
  form_button_at(&f, w - 16 - b, h - 40, b, 26, yes_name, A_YES, 0, false, NULL); form_button_at(&f, w - 24 - b - 80, h - 40, 80, 26, "Cancel", A_NO, 0, false, NULL);
  thing_put(&DIALOG.t, true, (SCREEN->w - w * K) / 2, (SCREEN->h - h * K) / 3); thing_new(&DIALOG.t);
}
void dialog(const char *text, const char *name, void (*then)(int), int arg) { snprintf(question, sizeof question, "%s", text); snprintf(yes_name, sizeof yes_name, "%s", name); yes = then; yes_arg = arg; DIALOG.hot = -1; dialog_draw(); }
void dialog_again(void) { if (DIALOG.t.on) dialog_draw(); }
void dialog_answer(bool ok) { if (!DIALOG.t.on) return; thing_put(&DIALOG.t, false, 0, 0); if (ok && yes) yes(yes_arg); }
