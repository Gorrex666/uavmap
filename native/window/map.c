// The map: squares of pictures (streets, Open Buildings, outlines, city), the route and its marks, kept together in one
// picture larger than the map, so dragging it only moves that. The rules are the page's (static/app.js: BuildingTiles).
#include "ui.h"

View V = {-34.603722, -58.381592, 13};   // the Obelisco, as the page
bool STREETS;
int TILES_ON_THEIR_WAY;
#define EDGE 192                         // how much more than the map the picture holds, at each side
#define SQUARES 4096                     // places in the table
#define KEEP_BYTES (96 << 20)
#define TILE 256

static Pic *base; static int64_t BX, BY; // its corner, in pixels of the whole map at Z
static double Z;                         // the zoom in pixels: V.zoom, and more on a sharp screen
static Box stale[24]; static int stales; // parts of it to draw again

typedef struct { uint64_t key; int state, layer, z, x, y; Pic *p; double at; uint32_t used; } Square;
enum { FREE, WANTED, COMING, READY, NOTHING, FAILED };
static Square *table[SQUARES]; static int squares; static size_t bytes; static uint32_t now_used = 1;
static char path[LAYERS][400];
static const int deepest[LAYERS] = {19, 20, 22, 22};
static const double see[LAYERS] = {1, .85, 1, .9};
static bool on[LAYERS];
static bool dirty_wants;

// the threads that fetch: what is wanted, nearest to the middle first
typedef struct { int layer, z, x, y; double far; } Want;
typedef struct { int layer, z, x, y, gen; bool ok; Pic *p; } Got;
static SDL_mutex *lock; static SDL_cond *more; static bool ending;
static Want *wants; static int want_n, want_room;
static Got got[256]; static int got_n; static bool told;
typedef struct { int layer, z, x, y, gen; } Taken;
static Taken taken[256]; static int taken_n;   // taken from the list by a thread: COMING, not asked for again (coming())
static int gen[LAYERS]; static char path_now[LAYERS][400];
static SDL_Thread *thread[5];

// ---- which data wins where (config.ini [map] building_layers)
static char order[4][24]; static int orders; static bool all_layers;
static double cell; static int cell_x0, cell_y0, cell_w, cell_h; static u8 *cells;     // coverage squares: 1 = fully inside the city data, 2 = at its edge
static char city_key[200];

static int place_in_order(int layer) {
  const char *n = layer == L_CITY ? "city" : "openbuildings";
  for (int i = 0; i < orders; i++) if (!strcmp(order[i], n)) return i;
  return -1;
}
static bool city_above(int layer) {   // the city layer is shown and wins over this one
  if (all_layers || layer == L_CITY || layer == L_STREETS || !on[L_CITY] || !cells) return false;
  int c = place_in_order(L_CITY), i = place_in_order(layer);
  return c >= 0 && (i < 0 || c < i);
}
static bool roofs_above_city(void) { int c = place_in_order(L_CITY), o = place_in_order(L_ROOFS); return !all_layers && on[L_ROOFS] && o >= 0 && (c < 0 || o < c); }
static int cell_at(int x, int y) { x -= cell_x0; y -= cell_y0; return cells && x >= 0 && y >= 0 && x < cell_w && y < cell_h ? cells[y * cell_w + x] : 0; }
static bool has_cell(int x, int y) { return cell_at(x, y) == 1; }
bool map_in_city(double lat, double lon) { return has_cell((int)floor(lon / cell), (int)floor(lat / cell)); }
static void cells_of(int z, int x, int y, int *x0, int *y0, int *x1, int *y1) {
  double la, lo, lb, mo;
  unworld((double)x * TILE, (double)y * TILE, z, &la, &lo); unworld((x + 1.) * TILE, (y + 1.) * TILE, z, &lb, &mo);
  *x0 = (int)floor(lo / cell); *x1 = (int)floor(mo / cell); *y0 = (int)floor(lb / cell); *y1 = (int)floor(la / cell);
}
static bool hidden(int layer, int z, int x, int y) {   // nothing of it would show: not asked for
  if (layer == L_CITY && roofs_above_city()) return true;
  bool city = layer == L_CITY && cells;   // no square of the city where it has no buildings (the page's noCity())
  if (!city && !city_above(layer)) return false;
  int x0, y0, x1, y1;
  cells_of(z, x, y, &x0, &y0, &x1, &y1);
  if ((int64_t)(x1 - x0 + 1) * (y1 - y0 + 1) > 4096) return false;
  for (int a = x0; a <= x1; a++) for (int b = y0; b <= y1; b++) if (city ? cell_at(a, b) : !has_cell(a, b)) return false;
  return true;
}
static void cut_out(Pic *p, int layer, int z, int x, int y) {
  if (!city_above(layer)) return;
  int x0, y0, x1, y1;
  cells_of(z, x, y, &x0, &y0, &x1, &y1);
  x0 = maxi(x0, cell_x0); y0 = maxi(y0, cell_y0); x1 = mini(x1, cell_x0 + cell_w - 1); y1 = mini(y1, cell_y0 + cell_h - 1);
  for (int a = x0; a <= x1; a++) for (int b = y0; b <= y1; b++) {
    if (!has_cell(a, b)) continue;
    double ax, ay, bx, by;
    world((b + 1) * cell, a * cell, z, &ax, &ay); world(b * cell, (a + 1) * cell, z, &bx, &by);
    int px = (int)floor(ax - (double)x * TILE), py = (int)floor(ay - (double)y * TILE);   // whole pixels: no hairline gaps
    Box c = box(px, py, (int)ceil(bx - (double)x * TILE) - px, (int)ceil(by - (double)y * TILE) - py);
    pic_clear(p, &c, 0);
  }
}

// ---- fetching (threads)
static Pic *picture(const char *data, size_t n, double alpha) {   // a PNG; NULL: nothing in it
  int w, h;
  u8 *b = png_read(data, n, &w, &h);
  if (!b) return NULL;
  Pic *p = pic_new(w, h);
  u32 any = 0, a256 = (u32)(alpha * 256 + .5);
  for (int i = 0; i < w * h; i++) {
    u32 a = b[4 * i + 3];
    if (!a) continue;
    if (a256 != 256) a = a * a256 >> 8;
    any |= p->px[i] = a << 24 | (b[4 * i] * a + 127) / 255 << 16 | (b[4 * i + 1] * a + 127) / 255 << 8 | (b[4 * i + 2] * a + 127) / 255;
  }
  free(b);
  if (!any) { pic_free(p); return NULL; }
  return p;
}
static int fetching(void *kind) {   // kind 0: the app draws them (3 at a time, as the page); 1: from the internet, through the app
  bool web = kind != NULL;
  SDL_LockMutex(lock);
  while (!ending) {
    int i = 0;
    while (i < want_n && (wants[i].layer <= L_ROOFS) != web) i++;
    if (i == want_n || got_n >= countof(got) - 8) { SDL_CondWaitTimeout(more, lock, 1000); continue; }
    Want w = wants[i];
    memmove(wants + i, wants + i + 1, (want_n - i - 1) * sizeof *wants); want_n--;
    if (taken_n < countof(taken)) taken[taken_n++] = (Taken){w.layer, w.z, w.x, w.y, gen[w.layer]};
    Got g = {w.layer, w.z, w.x, w.y, gen[w.layer], false, NULL};
    char ask_[500];
    snprintf(ask_, sizeof ask_, path_now[w.layer], w.z, w.x, w.y);
    SDL_UnlockMutex(lock);
    Reply r = http_get(ask_);
    g.ok = r.status == 200;
    if (g.ok) g.p = picture(r.body, r.n, see[w.layer]);
    free(r.body);
    SDL_LockMutex(lock);
    got[got_n++] = g;
    if (!told) { told = true; tell(EV_TILES, 0, NULL); }
  }
  SDL_UnlockMutex(lock);
  return 0;
}

// ---- the table of squares (main thread)
static uint64_t key_of(int layer, int z, int x, int y) { return (uint64_t)(layer + 1) << 58 | (uint64_t)z << 52 | (uint64_t)x << 26 | (uint64_t)y; }
static Square *find(int layer, int z, int x, int y, bool make) {
  uint64_t key = key_of(layer, z, x, y);
  u32 i = (u32)((key * 0x9e3779b97f4a7c15ull) >> 40) % SQUARES;
  for (int n = 0; n < SQUARES; n++, i = (i + 1) % SQUARES) {
    if (!table[i]) {
      if (!make) return NULL;
      squares++;
      Square *q = table[i] = need(sizeof *q);
      *q = (Square){.key = key, .layer = layer, .z = z, .x = x, .y = y};
      return q;
    }
    if (table[i]->key == key) return table[i];
  }
  return NULL;
}
static int oldest(const void *a, const void *b) { const Square *p = *(Square *const *)a, *q = *(Square *const *)b; return p->used < q->used ? -1 : p->used > q->used; }
static void tidy(int drop) {   // drop: a layer whose squares are other ones now, -1: only when there are too many
  if (drop < 0 && bytes < KEEP_BYTES && squares < SQUARES / 2) return;
  Square **all = need((squares + 1) * sizeof *all); int n = 0;
  for (int i = 0; i < SQUARES; i++) if (table[i]) all[n++] = table[i];
  memset(table, 0, sizeof table); squares = 0;
  qsort(all, n, sizeof *all, oldest);
  size_t want = KEEP_BYTES / 4 * 3; int left = n;
  for (int i = 0; i < n; i++) {
    Square *q = all[i];
    bool go = q->layer == drop || (drop < 0 && q->used != now_used && q->state != COMING && (bytes > want || left > SQUARES / 3));
    if (go) { left--; if (q->p) bytes -= (size_t)q->p->w * q->p->h * 4; pic_free(q->p); free(q); continue; }
    u32 k = (u32)((q->key * 0x9e3779b97f4a7c15ull) >> 40) % SQUARES;
    while (table[k]) k = (k + 1) % SQUARES;
    table[k] = q; squares++;
  }
  free(all);
}
static void again(Box b) {   // this part of the picture is to be drawn again
  b = cut(b, box(0, 0, base->w, base->h));
  if (empty(b)) return;
  for (int i = 0; i < stales; i++) if (!empty(cut(stale[i], b))) { stale[i] = both(stale[i], b); return; }
  if (stales == countof(stale)) { stale[0] = both(stale[0], b); return; }
  stale[stales++] = b;
}
static int zoom_of(int layer) { return (int)clampd(floor(Z + .5), 0, deepest[layer]); }   // 12.5 -> 13
static void extent(int layer, int z, Box part, int *x0, int *y0, int *x1, int *y1) {   // the squares under a part of the picture
  double s = TILE * exp2(Z - z);
  int last = (1 << z) - 1;
  *x0 = maxi(0, (int)floor((double)(BX + part.x) / s)); *y0 = maxi(0, (int)floor((double)(BY + part.y) / s));
  *x1 = mini(last, (int)floor((double)(BX + part.x + part.w - 1) / s)); *y1 = mini(last, (int)floor((double)(BY + part.y + part.h - 1) / s));
}
static int nearer(const void *a, const void *b) { double x = ((const Want *)a)->far, y = ((const Want *)b)->far; return x < y ? -1 : x > y; }
static void coming(void) {   // what the threads took since: on its way (a new list would send it to a second thread)
  static Taken mine[countof(taken)];
  SDL_LockMutex(lock);
  int n = taken_n;
  memcpy(mine, taken, n * sizeof *mine); taken_n = 0;
  SDL_UnlockMutex(lock);
  for (int i = 0; i < n; i++) {
    Taken *t = mine + i;
    Square *q = t->gen == gen[t->layer] ? find(t->layer, t->z, t->x, t->y, false) : NULL;
    if (q && q->state == WANTED) q->state = COMING;
  }
}
static void want(void) {   // what the picture needs and has not: asked for, nearest first; everything else is let go
  dirty_wants = false; now_used++;
  coming();
  static Want list[2048]; int n = 0;
  Box view = box((base->w - MAPBOX.w) / 2, (base->h - MAPBOX.h) / 2, MAPBOX.w, MAPBOX.h);
  double x, y;
  world(V.lat, V.lon, Z, &x, &y);
  x -= (double)BX; y -= (double)BY;
  TILES_ON_THEIR_WAY = 0;
  for (int l = 0; l < LAYERS; l++) {
    if (!on[l]) continue;
    int z = zoom_of(l), x0, y0, x1, y1;
    double s = TILE * exp2(Z - z);
    extent(l, z, box(0, 0, base->w, base->h), &x0, &y0, &x1, &y1);
    for (int a = x0; a <= x1; a++) for (int b = y0; b <= y1; b++) {
      Square *q = find(l, z, a, b, true);
      if (!q) continue;
      q->used = now_used;
      if (q->state == FAILED && now_s() - q->at > 20) q->state = WANTED;
      if (q->state == FREE) q->state = hidden(l, z, a, b) ? NOTHING : WANTED;
      double cx = (a + .5) * s - (double)BX, cy = (b + .5) * s - (double)BY;
      bool seen = !empty(cut(box((int)(cx - s / 2), (int)(cy - s / 2), (int)s, (int)s), view));
      if (q->state == COMING || (q->state == WANTED && seen)) TILES_ON_THEIR_WAY++;
      if (q->state == WANTED && n < countof(list)) list[n++] = (Want){l, z, a, b, hypot(cx - x, cy - y) + (seen ? 0 : 1e6)};
    }
  }
  if (n) qsort(list, n, sizeof *list, nearer);
  tidy(-1);
  SDL_LockMutex(lock);
  if (n > want_room) wants = grow(wants, (want_room = n + 256) * sizeof *wants);
  if (n) memcpy(wants, list, n * sizeof *wants);
  want_n = n;
  SDL_CondBroadcast(more);
  SDL_UnlockMutex(lock);
}
void map_tiles(void) {
  static Got mine[countof(got)];
  coming();   // first: a square that came is not made COMING again by what was taken before
  SDL_LockMutex(lock);
  int n = got_n;
  memcpy(mine, got, n * sizeof *mine); got_n = 0; told = false;
  SDL_CondBroadcast(more);
  SDL_UnlockMutex(lock);
  for (int i = 0; i < n; i++) {
    Got *g = mine + i;
    if (g->gen != gen[g->layer]) { pic_free(g->p); continue; }   // of the data before
    Square *q = find(g->layer, g->z, g->x, g->y, true);
    if (!q || q->state == READY) { pic_free(g->p); continue; }
    q->state = !g->ok ? FAILED : g->p ? READY : NOTHING; q->at = now_s(); q->used = now_used;
    if (g->p) { cut_out(g->p, g->layer, g->z, g->x, g->y); q->p = g->p; bytes += (size_t)g->p->w * g->p->h * 4; }
    double s = TILE * exp2(Z - g->z);
    if (s < 1 || s > 1 << 20) continue;
    double x = floor(g->x * s) - (double)BX, y = floor(g->y * s) - (double)BY;
    if (g->z == zoom_of(g->layer) && fabs(x) < 1e8 && fabs(y) < 1e8) { again(box((int)x - 1, (int)y - 1, (int)s + 3, (int)s + 3)); }
  }
  dirty_wants = true;
  stain(MAPBOX);
}

// ---- drawing the picture
static void square_at(const Square *q, Box part) {   // where it belongs, also when it is of another zoom
  if (!q->p) return;
  double s = TILE * exp2(Z - q->z), x = q->x * s - (double)BX, y = q->y * s - (double)BY;
  if (s == q->p->w) blit(base, (int)x, (int)y, q->p, NULL, part, 256);
  else stretch(base, x, y, s, s, q->p, part, 256, true);
}
static void square(int l, int z, int x, int y, Box part) {
  Square *q = find(l, z, x, y, false);
  if (q && (q->state == READY || q->state == NOTHING)) { square_at(q, part); return; }
  double s = TILE * exp2(Z - z);
  int px = (int)lround(x * s - (double)BX), py = (int)lround(y * s - (double)BY);
  Box me = cut(part, box(px, py, (int)lround((x + 1) * s - (double)BX) - px, (int)lround((y + 1) * s - (double)BY) - py));
  if (empty(me)) return;
  // not here yet: what there is of the zooms around it
  bool some = false;
  if (z < deepest[l]) for (int i = 0; i < 4; i++) { Square *c = find(l, z + 1, 2 * x + (i & 1), 2 * y + (i >> 1), false); some |= c && c->state == READY; }
  if (some) for (int i = 0; i < 4; i++) { Square *c = find(l, z + 1, 2 * x + (i & 1), 2 * y + (i >> 1), false); if (c) square_at(c, me); }
  if (some) return;
  for (int up = 1; up <= 6 && z - up >= 0; up++) {
    Square *c = find(l, z - up, x >> up, y >> up, false);
    if (c && (c->state == READY || c->state == NOTHING)) { square_at(c, me); return; }
  }
}
static void paint(Box b) {
  pic_clear(base, &b, STREETS ? 0xff2a2a2a : 0xff000000);
  for (int l = 0; l < LAYERS; l++) {
    if (!on[l]) continue;
    int z = zoom_of(l), x0, y0, x1, y1;
    extent(l, z, b, &x0, &y0, &x1, &y1);
    for (int x = x0; x <= x1; x++) for (int y = y0; y <= y1; y++) square(l, z, x, y, b);
  }
  areas_paint(base, (double)BX, (double)BY, Z, b);
  if (!ROUTE_HIDDEN) route_draw(base, (double)BX, (double)BY, Z, b);
}
static void corner(int64_t *x, int64_t *y) {   // the map's corner on the screen, in pixels of the whole map
  double wx, wy;
  world(V.lat, V.lon, Z, &wx, &wy);
  *x = (int64_t)floor(wx - MAPBOX.w / 2. + .5); *y = (int64_t)floor(wy - MAPBOX.h / 2. + .5);
}
static void place_base(bool fresh) {   // the picture under the view: moved when the view leaves it, new for another zoom
  int64_t x, y;
  corner(&x, &y);
  if (!fresh && x >= BX && y >= BY && x + MAPBOX.w <= BX + base->w && y + MAPBOX.h <= BY + base->h) return;
  int64_t nx = x - (base->w - MAPBOX.w) / 2, ny = y - (base->h - MAPBOX.h) / 2, dx = nx - BX, dy = ny - BY;
  int w = base->w, h = base->h;
  BX = nx; BY = ny; dirty_wants = true;
  if (fresh || llabs(dx) >= w || llabs(dy) >= h) { stales = 0; again(box(0, 0, w, h)); return; }
  int ax = (int)dx, ay = (int)dy, keep_w = w - abs(ax), keep_h = h - abs(ay);
  for (int i = 0; i < keep_h; i++) {   // what stays is moved, row by row in the order that spoils nothing
    int to = ay > 0 ? i : h - 1 - i;
    memmove(base->px + (size_t)to * w + maxi(0, -ax), base->px + (size_t)(to + ay) * w + maxi(0, ax), keep_w * 4u);
  }
  for (int i = 0; i < stales; i++) { stale[i].x -= ax; stale[i].y -= ay; stale[i] = cut(stale[i], box(0, 0, w, h)); }
  if (ax) again(box(ax > 0 ? w - ax : 0, 0, abs(ax), h));
  if (ay) again(box(0, ay > 0 ? h - ay : 0, w, abs(ay)));
}
void map_draw(Box c) {
  c = cut(c, MAPBOX);
  if (empty(c) || !base) return;
  int64_t x, y;
  corner(&x, &y);
  int ox = (int)(x - BX), oy = (int)(y - BY);
  // all of it now: what lies beside the map comes in while dragging, and is not worked out then
  for (int i = 0; i < stales; i++) if (!empty(stale[i])) paint(stale[i]);
  stales = 0;
  copy(SCREEN, c.x, c.y, base, box(ox + c.x - MAPBOX.x, oy + c.y - MAPBOX.y, c.w, c.h));
}
void map_stale(void) { if (base) { stales = 0; again(box(0, 0, base->w, base->h)); stain(MAPBOX); } }

// ---- the view
void map_fitbox(void) {
  double z = V.zoom + log2(K);
  bool fresh = pic_fit(&base, MAPBOX.w + 2 * EDGE, MAPBOX.h + 2 * EDGE) || z != Z;
  Z = z;
  place_base(fresh); stain(MAPBOX);
}
void map_look(double lat, double lon, double zoom) {
  zoom = clampd(floor(zoom * 2 + .5) / 2, ZOOM_MIN, ZOOM_MAX);
  bool fresh = zoom != V.zoom;
  V = (View){clampd(lat, -85, 85), clampd(lon, -180, 180), zoom};
  Z = V.zoom + log2(K);
  if (!base) return;
  place_base(fresh); stain(MAPBOX);
}
void map_xy(double lat, double lon, double *x, double *y) {
  int64_t cx, cy;
  corner(&cx, &cy); world(lat, lon, Z, x, y);
  *x += MAPBOX.x - (double)cx; *y += MAPBOX.y - (double)cy;
}
void map_place(double x, double y, double *lat, double *lon) {
  int64_t cx, cy;
  corner(&cx, &cy); unworld(x - MAPBOX.x + (double)cx, y - MAPBOX.y + (double)cy, Z, lat, lon);
}
double map_pixel_m(double lat) { return 156543.034 * cos(lat * PI / 180) / exp2(V.zoom); }
void map_zoom(double zoom, double sx, double sy) {
  zoom = clampd(floor(zoom * 2 + .5) / 2, ZOOM_MIN, ZOOM_MAX);
  if (zoom == V.zoom) return;
  double lat, lon, x, y;
  map_place(sx, sy, &lat, &lon); world(lat, lon, zoom + log2(K), &x, &y);
  unworld(x - (sx - MAPBOX.x - MAPBOX.w / 2.), y - (sy - MAPBOX.y - MAPBOX.h / 2.), zoom + log2(K), &lat, &lon);
  map_look(lat, lon, zoom);
}
void map_drag(int dx, int dy) {
  double x, y;
  world(V.lat, V.lon, Z, &x, &y); unworld(x - dx, y - dy, Z, &V.lat, &V.lon);
  V.lat = clampd(V.lat, -85, 85); V.lon = clampd(V.lon, -180, 180);
  place_base(false); stain(MAPBOX);
}
void map_fit(const double (*pt)[2], int n, double left, double top, double right, double foot, double most) {
  if (!n) return;
  double x0 = 1e18, y0 = 1e18, x1 = -1e18, y1 = -1e18, x, y;
  for (int i = 0; i < n; i++) { world(pt[i][0], pt[i][1], 0, &x, &y); x0 = fmin(x0, x); x1 = fmax(x1, x); y0 = fmin(y0, y); y1 = fmax(y1, y); }
  double w = fmax(40, MAPBOX.w / K - left - right), h = fmax(40, MAPBOX.h / K - top - foot);
  double z = fmin(log2(w / fmax(x1 - x0, 1e-9)), log2(h / fmax(y1 - y0, 1e-9)));
  z = clampd(floor(z * 2) / 2, ZOOM_MIN, most);
  double s = exp2(z), lat, lon;
  unworld((x0 + x1) / 2 - (left - right) / 2 / s, (y0 + y1) / 2 - (top - foot) / 2 / s, 0, &lat, &lon);
  map_look(lat, lon, z);
}

// ---- layers
static void renew(int l) {   // other squares from now on
  SDL_LockMutex(lock);
  gen[l]++; snprintf(path_now[l], sizeof path_now[l], "%s", path[l]);
  if (l == L_OUTLINES && city_above(l) && *path[l]) {   // the app leaves out those the city data stands for
    size_t n = strlen(path_now[l]);
    snprintf(path_now[l] + n, sizeof path_now[l] - n, "%scity=%s", strchr(path_now[l], '?') ? "&" : "?", city_key);
  }
  want_n = 0;
  SDL_UnlockMutex(lock);
  tidy(l);
}
static void show_layers(void) {   // showBuildingLayers(): a layer after one that covers everywhere would never show
  int c = place_in_order(L_CITY), o = place_in_order(L_ROOFS);
  on[L_STREETS] = STREETS && *path[L_STREETS];
  on[L_ROOFS] = *path[L_ROOFS] && !HIDDEN[L_ROOFS] && (all_layers || o >= 0);
  on[L_CITY] = *path[L_CITY] && !HIDDEN[L_CITY] && (all_layers || (c >= 0 && !(on[L_ROOFS] && o >= 0 && o < c)));
  on[L_OUTLINES] = *path[L_OUTLINES] && !HIDDEN[L_OUTLINES] && (all_layers || o >= 0);
  for (int l = 0; l < LAYERS; l++) renew(l);
  dirty_wants = true;
  map_stale();
}
void map_layer(int l, const char *p) {
  if (!p) p = "";
  if (!strcmp(path[l], p)) return;
  snprintf(path[l], sizeof path[l], "%s", p);
  if (l == L_CITY) { const char *v = strstr(p, "?v="); snprintf(city_key, sizeof city_key, "%s", v ? v + 3 : ""); }
  show_layers();
}
void map_order(const J *list) {
  char was[sizeof order]; memcpy(was, order, sizeof was);
  int n = 0;
  memset(order, 0, sizeof order);
  for (J *k = list ? list->kids : NULL; k && n < countof(order); k = k->next) snprintf(order[n++], sizeof *order, "%s", jstr(k, NULL, ""));
  if (!n) { snprintf(order[0], sizeof *order, "city"); snprintf(order[1], sizeof *order, "openbuildings"); n = 2; }
  orders = n; all_layers = !strcmp(order[0], "all");
  if (memcmp(was, order, sizeof was)) show_layers();
}
void map_cover(const J *c) {
  free(cells); cells = NULL;
  J *lists[2] = {jget(c, "cells"), jget(c, "edge")};
  cell = jnum(c, "cell", 0);
  if (cell > 0 && jcount(lists[0])) {
    int x0 = 1 << 30, y0 = 1 << 30, x1 = -(1 << 30), y1 = -(1 << 30);
    for (int l = 0; l < 2; l++) for (J *k = lists[l] ? lists[l]->kids : NULL; k; k = k->next) if (jcount(k) == 2) {
      int x = (int)k->kids->num, y = (int)k->kids->next->num;
      x0 = mini(x0, x); x1 = maxi(x1, x); y0 = mini(y0, y); y1 = maxi(y1, y);
    }
    if ((int64_t)(x1 - x0 + 1) * (y1 - y0 + 1) < 64 << 20) {
      cell_x0 = x0; cell_y0 = y0; cell_w = x1 - x0 + 1; cell_h = y1 - y0 + 1;
      cells = need((size_t)cell_w * cell_h);
      for (int l = 0; l < 2; l++) for (J *k = lists[l] ? lists[l]->kids : NULL; k; k = k->next) if (jcount(k) == 2) cells[((int)k->kids->next->num - y0) * cell_w + (int)k->kids->num - x0] = (u8)(l + 1);
    }
  }
  show_layers();
}
bool map_layer_shown(int l) { return on[l]; }
bool map_layer_there(int l) { return *path[l]; }
bool HIDDEN[LAYERS], ROUTE_HIDDEN;
void map_hide(int l, bool yes) { if (l == LAYERS) { ROUTE_HIDDEN = yes; map_stale(); } else { HIDDEN[l] = yes; show_layers(); } }
void map_streets(bool yes) { if (STREETS != yes) { STREETS = yes; show_layers(); } }
void map_roof_sources(double lat, double lon, bool *city, bool *ob) {   // roofSources(); ob: the map shows Open Buildings there
  bool obs = on[L_ROOFS] || on[L_OUTLINES];
  *city = false; *ob = obs && V.zoom >= 15;
  if (!on[L_CITY] || V.zoom < 15) return;
  bool in = !cells || map_in_city(lat, lon);
  *city = in || all_layers;
  *ob = *ob && (all_layers || !in || roofs_above_city());
}
void map_start(void) {
  lock = SDL_CreateMutex(); more = SDL_CreateCond();
  snprintf(order[0], sizeof *order, "city"); snprintf(order[1], sizeof *order, "openbuildings"); orders = 2;
  for (int i = 0; i < countof(thread); i++) thread[i] = SDL_CreateThread(fetching, "squares", i >= 3 ? (void *)1 : NULL);
}
void map_stop(void) {
  SDL_LockMutex(lock); ending = true; SDL_CondBroadcast(more); SDL_UnlockMutex(lock);
}
double map_wake(void) { return dirty_wants ? now_s() : TILES_ON_THEIR_WAY ? 0 : now_s() + 20; }
void map_idle(void) {
  static double last;
  if (!base) return;
  if (!dirty_wants && now_s() - last < 20) return;
  last = now_s(); want();
}
