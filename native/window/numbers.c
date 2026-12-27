// --numbers CHECK LOS SOURCE RADIO MARGIN HOME_ALT MODE [PORT]: what the window works out from two saved files, as JSON,
// for test/test_window.py, which compares it with the page's own numbers.
#include "win.h"
static u8 *file(const char *name, size_t *n) {
  SDL_RWops *f = SDL_RWFromFile(name, "rb");
  if (!f) return NULL;
  *n = (size_t)SDL_RWsize(f);
  u8 *b = need(*n + 1);
  *n = SDL_RWread(f, b, 1, *n); SDL_RWclose(f);
  return b;
}
static bool never(int seq) { return false; }
static void row(const char *name, const double *v, int n) {
  printf("\"%s\":[", name);
  for (int i = 0; i < n; i++) { if (i) putchar(','); if (!known(v[i])) printf("null"); else if (isinf(v[i])) printf("\"inf\""); else printf("%.10g", v[i]); }
  printf("],\n");
}
#define COLUMN(name, list, n, field) do { double *v_ = need((n + 1) * sizeof(double)); for (int i_ = 0; i_ < n; i_++) v_[i_] = list[i_] field; row(name, v_, n); free(v_); } while (0)
int numbers_main(char **a) {
  size_t n, k;
  char why[200] = "no such file";
  u8 *b = file(a[0], &n);
  Mission *m = b ? mission_read(b, n, why, sizeof why) : NULL;
  if (!m) { fprintf(stderr, "%s: %s\n", a[0], why); return 1; }
  Los *l = NULL;
  if (strcmp(a[1], "-") && (!(b = file(a[1], &k)) || !(l = los_read(b, k, why, sizeof why)))) { fprintf(stderr, "%s: %s\n", a[1], why); return 1; }
  Choice c = {.src = source_of(a[2]), .radio = atoi(a[3]), .margin = atof(a[4]), .home_alt = strcmp(a[5], "-") ? atof(a[5]) : NONE};
  snprintf(c.alt_mode, sizeof c.alt_mode, "%s", a[6]);
  double t = now_s();
  Work *w = work_do(1, m, l, &c, never);
  t = now_s() - t;
  printf("{\"ms\":%.1f,", t * 1000);
  row("plan", w->plan, m->n); row("obs", w->obs, m->n); row("clr", w->clr, m->n); row("top", w->top, m->n);
  COLUMN("st", w->st, m->n, ); COLUMN("bars", w->bars, w->bars_n * 3, );
  if (w->L) {
    COLUMN("m", w->links, l->rays, .m); COLUMN("edge", w->links, l->rays, .edge); COLUMN("H", w->links, l->rays, .H);
    COLUMN("lost", w->links, l->rays, .lost); COLUMN("full", w->links, l->rays, .full); COLUMN("link", w->link, m->n, ); COLUMN("of", w->of, m->n, );
    COLUMN("tower_lat", w->tower, w->towers, .lat); COLUMN("tower_lon", w->tower, w->towers, .lon); COLUMN("tower_db", w->tower, w->towers, .db); COLUMN("tower_len", w->tower, w->towers, .len); COLUMN("tower_peak", w->tower, w->towers, .peak);
    COLUMN("peak_db", w->peak, w->peaks, .db); COLUMN("peak_len", w->peak, w->peaks, .len);
    COLUMN("peak_lost", w->peak, w->peaks, .lost); COLUMN("peak_fix", w->peak, w->peaks, .fix); COLUMN("peak_weak", w->peak, w->peaks, .weaks); COLUMN("peak_gone", w->peak, w->peaks, .gones); COLUMN("peak_worst", w->peak, w->peaks, .worst);
    int (*to)[2] = need((3 * w->towers + 1) * sizeof *to);
    for (int i = 0; i < 3 * w->towers; i++) peak_shift(w, i / 3, 12 + 1.5 * (i % 3), to[i]);
    COLUMN("shift_x", to, 3 * w->towers, [0]); COLUMN("shift_y", to, 3 * w->towers, [1]);
    free(to);
  }
  printf("\"min\":%.10g,\"missing\":%d,\"unsafe\":%d,\"worst\":%d,\"weak\":%d,\"unknown\":%d,\"lost_at\":%d}\n", isinf(w->min) ? -1 : w->min, w->missing, w->unsafe_legs, w->worst_legs, w->weak, w->unknown, w->lost_at);
  work_drop(w); mission_drop(m); los_drop(l);
  return 0;
}
