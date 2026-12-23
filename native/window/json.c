// JSON as the app sends it, read in place: texts stay where they are, only their escapes are undone.
#include "win.h"
typedef struct Slab { struct Slab *next; int used; J j[256]; } Slab;
typedef struct { J root; Slab *slabs; } Doc;     // root first: json_free() gets it
typedef struct { char *s, *end; Doc *doc; int deep; } In;

static J *fresh(In *in) {
  if (!in->doc->slabs || in->doc->slabs->used == countof(in->doc->slabs->j)) { Slab *n = need(sizeof *n); n->next = in->doc->slabs; in->doc->slabs = n; }
  return in->doc->slabs->j + in->doc->slabs->used++;
}
static void blank(In *in) { while (in->s < in->end && (*in->s == ' ' || *in->s == '\n' || *in->s == '\r' || *in->s == '\t')) in->s++; }
static u32 hex4(const char *s) { u32 v = 0; for (int i = 0; i < 4; i++) { char c = s[i]; v = v << 4 | (u32)(c <= '9' ? c - '0' : (c | 32) - 'a' + 10); } return v; }
static char *put_utf8(char *o, u32 c) {
  if (c < 0x80) *o++ = (char)c;
  else if (c < 0x800) { *o++ = (char)(0xc0 | c >> 6); *o++ = (char)(0x80 | (c & 63)); }
  else if (c < 0x10000) { *o++ = (char)(0xe0 | c >> 12); *o++ = (char)(0x80 | (c >> 6 & 63)); *o++ = (char)(0x80 | (c & 63)); }
  else { *o++ = (char)(0xf0 | c >> 18); *o++ = (char)(0x80 | (c >> 12 & 63)); *o++ = (char)(0x80 | (c >> 6 & 63)); *o++ = (char)(0x80 | (c & 63)); }
  return o;
}
static char *text_in(In *in) {   // at the opening quote
  char *from = ++in->s, *o = from;
  while (in->s < in->end && *in->s != '"') {
    if (*in->s != '\\') { *o++ = *in->s++; continue; }
    if (in->end - in->s < 2) return NULL;
    char c = in->s[1]; in->s += 2;
    if (c == 'u') {
      if (in->end - in->s < 4) return NULL;
      u32 v = hex4(in->s); in->s += 4;
      if (v >= 0xd800 && v < 0xdc00 && in->end - in->s >= 6 && in->s[0] == '\\' && in->s[1] == 'u') { v = 0x10000 + ((v - 0xd800) << 10) + (hex4(in->s + 2) - 0xdc00); in->s += 6; }
      o = put_utf8(o, v ? v : ' ');
    } else *o++ = c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c == 'b' ? '\b' : c == 'f' ? '\f' : c;
  }
  if (in->s >= in->end) return NULL;
  in->s++; *o = 0;
  return from;
}
static bool value(In *in, J *j) {
  blank(in);
  if (in->s >= in->end || in->deep > 60) return false;
  char c = *in->s;
  if (c == '"') { j->type = 's'; return (j->str = text_in(in)) != NULL; }
  if (c == '{' || c == '[') {
    J **last = &j->kids;
    j->type = c; in->s++; in->deep++;
    for (;;) {
      blank(in);
      if (in->s >= in->end) return false;
      if (*in->s == (c == '{' ? '}' : ']')) { in->s++; in->deep--; return true; }
      if (*in->s == ',') { in->s++; continue; }
      J *k = fresh(in);
      if (c == '{') {
        if (*in->s != '"' || !(k->key = text_in(in))) return false;
        blank(in);
        if (in->s >= in->end || *in->s++ != ':') return false;
      }
      if (!value(in, k)) return false;
      *last = k; last = &k->next;
    }
  }
  if (!strncmp(in->s, "true", 4)) { j->type = 't'; in->s += 4; return true; }
  if (!strncmp(in->s, "false", 5)) { j->type = 'f'; in->s += 5; return true; }
  if (!strncmp(in->s, "null", 4)) { j->type = '0'; in->s += 4; return true; }
  if (!strncmp(in->s, "NaN", 3)) { j->type = '0'; in->s += 3; return true; }
  char *stop;
  j->type = 'n'; j->num = strtod(in->s, &stop);
  if (stop == in->s) return false;
  in->s = stop;
  return true;
}
J *json_read(char *t, size_t n) {   // t[n] must be there and 0
  In in = {t, t + n, need(sizeof(Doc)), 0};
  if (value(&in, &in.doc->root)) return &in.doc->root;
  json_free(&in.doc->root);
  return NULL;
}
void json_free(J *root) {
  if (!root) return;
  Doc *d = (Doc *)root;
  for (Slab *s = d->slabs, *n; s; s = n) { n = s->next; free(s); }
  free(d);
}
J *jget(const J *o, const char *key) {
  if (o && o->type == '{') for (J *k = o->kids; k; k = k->next) if (!strcmp(k->key, key)) return k;
  return NULL;
}
double jnum(const J *o, const char *key, double other) { J *k = key ? jget(o, key) : (J *)o; return k && k->type == 'n' ? k->num : other; }
const char *jstr(const J *o, const char *key, const char *other) { J *k = key ? jget(o, key) : (J *)o; return k && k->type == 's' ? k->str : other; }
bool jbool(const J *o, const char *key, bool other) { J *k = jget(o, key); return k && (k->type == 't' || k->type == 'f') ? k->type == 't' : other; }
int jcount(const J *a) { int n = 0; if (a) for (J *k = a->kids; k; k = k->next) n++; return n; }
