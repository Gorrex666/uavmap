#include "win.h"

double now_s(void) { return (double)SDL_GetPerformanceCounter() / (double)SDL_GetPerformanceFrequency(); }
static void none(void) { fprintf(stderr, "uavmap window: out of memory\n"); exit(3); }
void *need(size_t bytes) { void *p = calloc(1, bytes ? bytes : 1); if (!p) none(); return p; }
void *grow(void *old, size_t bytes) { void *p = realloc(old, bytes ? bytes : 1); if (!p) none(); return p; }
char *copy_text(const char *s) { size_t n = strlen(s) + 1; return memcpy(need(n), s, n); }
char *say_to(char *buf, size_t n, const char *format, ...) { va_list a; va_start(a, format); vsnprintf(buf, n, format, a); va_end(a); return buf; }
void logf_(const char *format, ...) {
  char t[1200];
  va_list a; va_start(a, format); vsnprintf(t, sizeof t, format, a); va_end(a);
  printf("window: %s\n", t); fflush(stdout);
}
void add(Str *s, const char *format, ...) {
  va_list a, b;
  va_start(a, format); va_copy(b, a);
  int n = vsnprintf(NULL, 0, format, a);
  va_end(a);
  if (s->n + n + 1 > s->room) s->s = grow(s->s, s->room = (s->n + n + 1) * 2);
  vsnprintf(s->s + s->n, n + 1, format, b); s->n += n;
  va_end(b);
}
void add_json(Str *s, const char *t) {
  add(s, "\"");
  for (const char *from = t;; t++) {
    unsigned char c = *t;
    if (c && c != '"' && c != '\\' && c >= 32) continue;
    if (t > from) add(s, "%.*s", (int)(t - from), from);
    if (!c) break;
    if (c == '"' || c == '\\') add(s, "\\%c", c); else add(s, "\\u%04x", c);
    from = t + 1;
  }
  add(s, "\"");
}
