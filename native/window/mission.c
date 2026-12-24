// A route check (lib/route_file.py) and a line of sight (lib/los_profiles.py) as the app keeps and sends them.
#include "win.h"

static bool room_for(char *why, size_t n, const char *text) { snprintf(why, n, "%s", text); return false; }
static u32 u32_at(const u8 *b) { return b[0] | b[1] << 8 | b[2] << 16 | (u32)b[3] << 24; }

static Wp *waypoints(const J *list, int *n) {
  *n = jcount(list);
  if (!*n) return NULL;
  Wp *w = need(*n * sizeof *w), *o = w;
  for (J *k = list->kids; k; k = k->next, o++)
    *o = (Wp){jnum(k, "lat", 0), jnum(k, "lon", 0), jnum(k, "alt", 0), (int)jnum(k, "p3", 0), (int)jnum(k, "wp_index", (double)(o - w)), jbool(k, "at_home", false)};
  return w;
}
static int by_start(const void *a, const void *b) { double x = ((const double *)a)[0], y = ((const double *)b)[0]; return x < y ? -1 : x > y; }

static bool check_in(Mission *m, size_t n, char *why, size_t room) {
  u8 *b = m->bytes;
  if (n < 4 || u32_at(b) > n - 4) return room_for(why, room, "the route check file is damaged");
  size_t head = u32_at(b), at = 4 + head;
  m->head = need(head + 1); memcpy(m->head, b + 4, head);
  if (!(m->j = json_read(m->head, head))) return room_for(why, room, "the route check file is damaged");
  J *j = m->j;
  m->n = (int)jnum(j, "points", -1);
  if (m->n < 1 || n != at + (size_t)m->n * 77 || at % 8) return room_for(why, room, "the route check file is damaged");
  double **col[] = {&m->t, &m->d, &m->lat, &m->lon, &m->ob, &m->ground, &m->ob_line, &m->city_h, &m->suspect};
  for (int k = 0; k < 9; k++) *col[k] = (double *)(void *)(b + at) + (size_t)k * m->n;   // at a multiple of 8, as malloc
  m->leg = (int32_t *)(void *)(b + at + 72 * (size_t)m->n); m->cov = b + at + 76 * (size_t)m->n;
  m->wp = waypoints(jget(j, "wps"), &m->wps); m->edit = waypoints(jget(j, "edit_wps"), &m->edits);
  if (m->wps < 1) return room_for(why, room, "no waypoints in this check");
  for (int i = 0; i < m->n; i++) if (m->leg[i] < 0 || m->leg[i] >= maxi(1, m->wps - 1) || m->cov[i] > 2) return room_for(why, room, "the route check file is damaged");
  J *h = jget(j, "home_pt");
  m->home_lat = h ? jnum(h, "lat", 0) : m->wp[0].lat; m->home_lon = h ? jnum(h, "lon", 0) : m->wp[0].lon;
  snprintf(m->home_src, sizeof m->home_src, "%s", h ? jstr(h, "src", "?") : "WP1");
  m->home = jnum(j, "home", NONE); m->home_alt = jnum(j, "home_alt", NONE);
  snprintf(m->alt_mode, sizeof m->alt_mode, "%s", jstr(j, "alt_mode", "auto")); snprintf(m->preset, sizeof m->preset, "%s", jstr(j, "preset", "AUTO"));
  m->total = jnum(j, "total", 0); m->corridor = jnum(j, "corridor", 10);
  m->fake = jbool(j, "fake", false); m->rth = jbool(j, "rth", false); m->city = jstr(j, "city", NULL) != NULL;
  m->missions = (int)jnum(j, "missions", 1); m->mission = (int)jnum(j, "mission", 1); m->version = (int)jnum(j, "result_version", 0);
  m->text = copy_text(jstr(j, "text", ""));
  J *line_ = jget(j, "city_line");
  if ((m->exact = line_ && line_->type == '[')) {
    m->crossed = need((m->crossings = jcount(line_)) * sizeof *m->crossed);
    int k = 0;
    for (J *r = line_->kids; r; r = r->next, k++) { J *v = r->kids; for (int c = 0; c < 3 && v; c++, v = v->next) m->crossed[k][c] = v->num; }
    qsort(m->crossed, m->crossings, sizeof *m->crossed, by_start);
  }
  m->max_step = .1;
  for (int i = 1; i < m->n; i++) m->max_step = fmax(m->max_step, m->d[i] - m->d[i - 1]);
  return true;
}
Mission *mission_read(u8 *bytes, size_t n, char *why, size_t room) {
  Mission *m = need(sizeof *m);
  SDL_AtomicSet(&m->users, 1); m->bytes = bytes;
  if (n && bytes[0] == '{') { room_for(why, room, "old"); mission_drop(m); return NULL; }   // a check of before 0.587: made again
  if (check_in(m, n, why, room)) return m;
  mission_drop(m);
  return NULL;
}
Mission *mission_keep(Mission *m) { if (m) SDL_AtomicAdd(&m->users, 1); return m; }
void mission_drop(Mission *m) {
  if (!m || SDL_AtomicAdd(&m->users, -1) > 1) return;
  json_free(m->j); free(m->head); free(m->bytes); free(m->wp); free(m->edit); free(m->crossed); free(m->text); free(m);
}

static bool los_in(Los *l, size_t n, char *why, size_t room) {
  const char *bad = "the line of sight file is damaged";
  u8 *b = l->bytes;
  if (n < 4 || u32_at(b) > n - 4) return room_for(why, room, bad);
  size_t head = u32_at(b), at = 4 + head;
  l->head = need(head + 1); memcpy(l->head, b + 4, head);
  if (!(l->j = json_read(l->head, head)) || at % 8) return room_for(why, room, bad);
  J *s = jget(l->j, "steps"), *h = jget(l->j, "home_pt"), *total = jget(s, "total"), *rays = jget(l->j, "rays");
  int k = (int)jnum(s, "rays", -1);
  double step = jnum(s, "bin_m", 5);
  l->rays = jcount(rays);
  l->wide = jbool(s, "wide", false) || jnum(s, "wide", 0) != 0;
  if (k < 0 || jcount(total) != 3 || !(step > 0) || at + (size_t)k * 13 > n) return room_for(why, room, bad);
  l->home_lat = jnum(h, "lat", 0); l->home_lon = jnum(h, "lon", 0);
  const int32_t *ids = (const int32_t *)(const void *)(b + at), *steps = ids + k, *end = steps + k;
  const u8 *own = (const u8 *)(end + k);
  at += (size_t)k * 13 + (-k & 3);
  size_t size = l->wide ? 4 : 2, first[3], count[3], used[3] = {0};
  J *t = total->kids;
  for (int i = 0; i < 3; i++, t = t->next) { count[i] = (size_t)t->num; first[i] = at; at += count[i] * size; }
  if (at > n) return room_for(why, room, bad);
  l->ray = need((l->rays + 1) * sizeof *l->ray);
  for (int i = 0; i < 3; i++) l->prof[i] = need((l->rays + 1) * sizeof(Prof));
  int r = 0, most = -1;
  for (J *q = rays ? rays->kids : NULL; q; q = q->next, r++) {   // a ray too short for a step has no heights
    l->ray[r] = (int32_t)q->num;
    if (l->ray[r] < 0 || l->ray[r] > 1 << 26) return room_for(why, room, bad);
    if (l->ray[r] > most) most = l->ray[r];
    for (int c = 0; c < 3; c++) l->prof[c][r] = (Prof){.step = step};
  }
  // the heights are in the order in which they were worked out, not along the route: after an edit, the rays of the check
  // before come first; on a route that leaves the city, those inside it
  int *row = need(((size_t)most + 1) * sizeof *row), i = 0;
  for (r = 0; r < l->rays; r++) row[l->ray[r]] = r + 1;
  for (; i < k; i++) {
    if (ids[i] < 0 || ids[i] > most || !(r = row[ids[i]]) || steps[i] < 0) break;
    row[ids[i]] = 0; r--;
    int c = 0;
    for (; c < 3; c++) {
      if (c && !(own[i] & c)) { l->prof[c][r] = l->prof[0][r]; continue; }   // the other two only where they differ
      if (used[c] + (size_t)steps[i] > count[c]) break;
      const u8 *p = b + first[c] + used[c] * size;
      l->prof[c][r] = (Prof){l->wide ? NULL : (const int16_t *)(const void *)p, l->wide ? (const int32_t *)(const void *)p : NULL, steps[i], step, end[i] / 10.};
      used[c] += (size_t)steps[i];
    }
    if (c < 3) break;
  }
  free(row);
  return i == k ? true : room_for(why, room, bad);
}
Los *los_read(u8 *bytes, size_t n, char *why, size_t room) {
  Los *l = need(sizeof *l);
  SDL_AtomicSet(&l->users, 1); l->bytes = bytes;
  if (n && bytes[0] == '{') { room_for(why, room, "old"); los_drop(l); return NULL; }
  if (los_in(l, n, why, room)) return l;
  los_drop(l);
  return NULL;
}
Los *los_keep(Los *l) { if (l) SDL_AtomicAdd(&l->users, 1); return l; }
void los_drop(Los *l) {
  if (!l || SDL_AtomicAdd(&l->users, -1) > 1) return;
  for (int i = 0; i < 3; i++) free(l->prof[i]);
  free(l->ray);
  json_free(l->j); free(l->head); free(l->bytes); free(l);
}
