// Pictures, text and small shapes. Shapes come from PlutoVG (as an HTML canvas); copying, mixing and text are here,
// because they are what is done all the time.
#include "win.h"
#include <emmintrin.h>
#define STB_TRUETYPE_IMPLEMENTATION
#define STBTT_STATIC
#define STBTT_malloc(n, u) ((void)(u), malloc(n))
#define STBTT_free(p, u) ((void)(u), free(p))
#if defined(__GNUC__)
#pragma GCC diagnostic ignored "-Wunused-function"
#endif
#include "plutovg-stb-truetype.h"

Pic *pic_new(int w, int h) {
  Pic *p = need(sizeof *p);
  p->w = maxi(1, w); p->h = maxi(1, h);
  p->s = plutovg_surface_create(p->w, p->h);
  if (!p->s) { fprintf(stderr, "uavmap window: no memory for a picture of %d x %d\n", p->w, p->h); exit(3); }
  p->px = (u32 *)plutovg_surface_get_data(p->s);
  p->g = plutovg_canvas_create(p->s);
  return p;
}
void pic_free(Pic *p) { if (p) { plutovg_canvas_destroy(p->g); plutovg_surface_destroy(p->s); free(p); } }
bool pic_fit(Pic **p, int w, int h) {
  if (*p && (*p)->w == maxi(1, w) && (*p)->h == maxi(1, h)) return false;
  pic_free(*p); *p = pic_new(w, h);
  return true;
}
Box cut(Box a, Box b) {
  int x = maxi(a.x, b.x), y = maxi(a.y, b.y), r = mini(a.x + a.w, b.x + b.w), f = mini(a.y + a.h, b.y + b.h);
  return box(x, y, maxi(0, r - x), maxi(0, f - y));
}
Box both(Box a, Box b) {
  if (empty(a)) return b;
  if (empty(b)) return a;
  int x = mini(a.x, b.x), y = mini(a.y, b.y);
  return box(x, y, maxi(a.x + a.w, b.x + b.w) - x, maxi(a.y + a.h, b.y + b.h) - y);
}
void pic_clear(Pic *p, const Box *part, u32 c) {
  Box b = box(0, 0, p->w, p->h);
  if (part) b = cut(b, *part);
  for (int y = b.y; y < b.y + b.h; y++) {
    u32 *d = p->px + (size_t)y * p->w + b.x;
    if (c == 0) memset(d, 0, b.w * 4u); else for (int x = 0; x < b.w; x++) d[x] = c;
  }
}
void copy(Pic *to, int x, int y, const Pic *from, Box part) {
  Box c = cut(part, box(0, 0, from->w, from->h));
  x += c.x - part.x; y += c.y - part.y;
  Box t = cut(box(x, y, c.w, c.h), box(0, 0, to->w, to->h));
  for (int i = 0; i < t.h; i++)
    memcpy(to->px + (size_t)(t.y + i) * to->w + t.x, from->px + (size_t)(c.y + t.y - y + i) * from->w + c.x + t.x - x, t.w * 4u);
}
static inline u32 mix(u32 d, u32 s) {   // s over d
  u32 a = 255 - (s >> 24), rb = (d & 0xff00ff) * a + 0x800080, ag = (d >> 8 & 0xff00ff) * a + 0x800080;
  rb = (rb + (rb >> 8 & 0xff00ff)) >> 8 & 0xff00ff; ag = (ag + (ag >> 8 & 0xff00ff)) & 0xff00ff00;
  return s + (rb | ag);
}
static inline u32 fade(u32 s, int o) { return ((s & 0xff00ff) * o >> 8 & 0xff00ff) | ((s >> 8 & 0xff00ff) * o & 0xff00ff00); }
static void over(u32 *d, const u32 *s, int n, int o) {
  const __m128i z = _mm_setzero_si128(), full = _mm_set1_epi16(255), half = _mm_set1_epi16(128), op = _mm_set1_epi16(o);
  int i = 0;
  for (; i + 4 <= n; i += 4) {
    __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
    int none = _mm_movemask_epi8(_mm_cmpeq_epi32(v, z));
    if (none == 0xffff) continue;
    if (o == 256 && (_mm_movemask_epi8(_mm_cmpeq_epi8(v, _mm_set1_epi8(-1))) & 0x8888) == 0x8888) { _mm_storeu_si128((__m128i *)(d + i), v); continue; }
    __m128i lo = _mm_unpacklo_epi8(v, z), hi = _mm_unpackhi_epi8(v, z);
    if (o != 256) { lo = _mm_srli_epi16(_mm_mullo_epi16(lo, op), 8); hi = _mm_srli_epi16(_mm_mullo_epi16(hi, op), 8); }
    __m128i w = _mm_loadu_si128((const __m128i *)(d + i)), dl = _mm_unpacklo_epi8(w, z), dh = _mm_unpackhi_epi8(w, z);
    __m128i al = _mm_sub_epi16(full, _mm_shufflehi_epi16(_mm_shufflelo_epi16(lo, 0xff), 0xff)), ah = _mm_sub_epi16(full, _mm_shufflehi_epi16(_mm_shufflelo_epi16(hi, 0xff), 0xff));
    dl = _mm_add_epi16(_mm_mullo_epi16(dl, al), half); dh = _mm_add_epi16(_mm_mullo_epi16(dh, ah), half);
    dl = _mm_srli_epi16(_mm_add_epi16(dl, _mm_srli_epi16(dl, 8)), 8); dh = _mm_srli_epi16(_mm_add_epi16(dh, _mm_srli_epi16(dh, 8)), 8);
    _mm_storeu_si128((__m128i *)(d + i), _mm_packus_epi16(_mm_add_epi16(dl, lo), _mm_add_epi16(dh, hi)));
  }
  for (; i < n; i++) if (s[i]) d[i] = mix(d[i], o == 256 ? s[i] : fade(s[i], o));
}
void blit(Pic *to, int x, int y, const Pic *from, const Box *part, Box clip, int opacity) {
  Box s = cut(part ? *part : box(0, 0, from->w, from->h), box(0, 0, from->w, from->h));
  if (part) { x += s.x - part->x; y += s.y - part->y; }
  Box t = cut(cut(box(x, y, s.w, s.h), clip), box(0, 0, to->w, to->h));
  for (int i = 0; i < t.h; i++)
    over(to->px + (size_t)(t.y + i) * to->w + t.x, from->px + (size_t)(s.y + t.y - y + i) * from->w + s.x + t.x - x, t.w, opacity);
}
void blit_part(Pic *to, double fx, double fy, const Pic *from, Box clip, int opacity) {
  int x = (int)floor(fx), y = (int)floor(fy), u = (int)((fx - x) * 16), v = (int)((fy - y) * 16);
  if (!u && !v) { blit(to, x, y, from, NULL, clip, opacity); return; }
  Box t = cut(cut(box(x, y, from->w + 1, from->h + 1), clip), box(0, 0, to->w, to->h));
  int a = (16 - u) * (16 - v), b = u * (16 - v), c = (16 - u) * v, e = u * v;
  static u32 *row; static int room;
  if (room < t.w) row = grow(row, (room = t.w + 64) * 4u);
  for (int i = 0; i < t.h; i++) {
    int sy = t.y - y + i;
    const u32 *r1 = sy < from->h ? from->px + (size_t)sy * from->w : NULL, *r0 = sy > 0 ? from->px + (size_t)(sy - 1) * from->w : NULL;
    for (int k = 0; k < t.w; k++) {
      int sx = t.x - x + k;
      u32 p = r1 && sx < from->w ? r1[sx] : 0, q = r1 && sx > 0 ? r1[sx - 1] : 0, r = r0 && sx < from->w ? r0[sx] : 0, s = r0 && sx > 0 ? r0[sx - 1] : 0;
      if (!(p | q | r | s)) { row[k] = 0; continue; }
      u32 rb = ((p & 0xff00ff) * a + (q & 0xff00ff) * b + (r & 0xff00ff) * c + (s & 0xff00ff) * e) >> 8 & 0xff00ff;
      u32 ag = ((p >> 8 & 0xff00ff) * a + (q >> 8 & 0xff00ff) * b + (r >> 8 & 0xff00ff) * c + (s >> 8 & 0xff00ff) * e) & 0xff00ff00;
      row[k] = rb | ag;
    }
    over(to->px + (size_t)(t.y + i) * to->w + t.x, row, t.w, opacity);
  }
}
// A picture at another size, smooth. The places are worked out for the whole of it, so pieces drawn apart fit.
void stretch(Pic *to, double x, double y, double w, double h, const Pic *from, Box clip, int opacity, bool mixed) {
  int x0 = (int)lround(x), y0 = (int)lround(y), x1 = (int)lround(x + w), y1 = (int)lround(y + h);
  Box t = cut(cut(box(x0, y0, x1 - x0, y1 - y0), clip), box(0, 0, to->w, to->h));
  if (empty(t)) return;
  static int *sx; static u32 *row; static int room;
  if (room < t.w) { room = t.w + 64; sx = grow(sx, room * 4u); row = grow(row, room * 4u); }
  double kx = from->w / w, ky = from->h / h;
  for (int k = 0; k < t.w; k++) sx[k] = (int)(clampd((t.x + k + .5 - x) * kx - .5, 0, from->w - 1) * 256);
  for (int i = 0; i < t.h; i++) {
    int sy = (int)(clampd((t.y + i + .5 - y) * ky - .5, 0, from->h - 1) * 256), y2 = sy >> 8, fy = sy & 255;
    const u32 *a = from->px + (size_t)y2 * from->w, *b = y2 + 1 < from->h ? a + from->w : a;
    u32 *d = to->px + (size_t)(t.y + i) * to->w + t.x, *out = mixed ? row : d;
    for (int k = 0; k < t.w; k++) {
      int p = sx[k] >> 8, f = sx[k] & 255, q = p + 1 < from->w ? p + 1 : p;
      u32 A = a[p], B = a[q], C = b[p], E = b[q];
      if (A == B && A == C && A == E) { out[k] = A; continue; }
      u32 rb1 = ((A & 0xff00ff) * (256 - f) + (B & 0xff00ff) * f) >> 8 & 0xff00ff, rb2 = ((C & 0xff00ff) * (256 - f) + (E & 0xff00ff) * f) >> 8 & 0xff00ff;
      u32 ag1 = ((A >> 8 & 0xff00ff) * (256 - f) + (B >> 8 & 0xff00ff) * f) >> 8 & 0xff00ff, ag2 = ((C >> 8 & 0xff00ff) * (256 - f) + (E >> 8 & 0xff00ff) * f) >> 8 & 0xff00ff;
      out[k] = ((rb1 * (256 - fy) + rb2 * fy) >> 8 & 0xff00ff) | ((ag1 * (256 - fy) + ag2 * fy) & 0xff00ff00);
    }
    if (mixed) over(d, row, t.w, opacity);
  }
}
// A picture of the video (bytes a dot: 1 grey, 4 red green blue 0) at another size. Its rows are made as wide as needed once
// each and kept until the next one, 8 (colour 2) dots at a time; between two of them it goes 16 bytes at a time.
void film(Pic *to, double x, double y, double w, double h, const u8 *dots, int bytes, int gw, int gh, Box clip) {
  int x0 = (int)lround(x), y0 = (int)lround(y), x1 = (int)lround(x + w), y1 = (int)lround(y + h);
  Box t = cut(cut(box(x0, y0, x1 - x0, y1 - y0), clip), box(0, 0, to->w, to->h));
  if (empty(t)) return;
  static int *sx, room; static short *part; static u8 *wide[2], *edge;   // edge: a row, and its last dot once more
  if (room < t.w + gw) { room = t.w + gw + 64; sx = grow(sx, room * 4u); part = grow(part, room * 2u); edge = grow(edge, room * 4u); wide[0] = grow(wide[0], room * 4u); wide[1] = grow(wide[1], room * 4u); }
  for (int k = 0; k < t.w; k++) { int s = (int)(clampd((t.x + k + .5 - x) * gw / w - .5, 0, gw - 1) * 256); sx[k] = s >> 8; part[k] = (short)(s & 255); }
  int has[2] = {-1, -1};
  const __m128i zero = _mm_setzero_si128(), full = _mm_set1_epi8(-1), one = _mm_set1_epi16(256), low = _mm_set1_epi16(255);
  for (int i = 0; i < t.h; i++) {
    int sy = (int)(clampd((t.y + i + .5 - y) * gh / h - .5, 0, gh - 1) * 256), r = sy >> 8, f = sy & 255, need_[2] = {r, r + 1 < gh ? r + 1 : r};
    for (int j = 0; j < 2; j++) {
      int s = need_[j] & 1, k = 0;
      if (has[s] == need_[j]) continue;
      has[s] = need_[j];
      const u8 *g = dots + (size_t)need_[j] * gw * bytes; u8 *o = wide[s];
      if (bytes == 1) {
        memcpy(edge, g, gw); edge[gw] = g[gw - 1];
        for (; k + 8 <= t.w; k += 8) {
          __m128i v = zero, q = _mm_loadu_si128((const __m128i *)(part + k)); unsigned short p;
          #define TWO(n) memcpy(&p, edge + sx[k + n], 2); v = _mm_insert_epi16(v, p, n);
          TWO(0) TWO(1) TWO(2) TWO(3) TWO(4) TWO(5) TWO(6) TWO(7)
          v = _mm_srli_epi16(_mm_add_epi16(_mm_mullo_epi16(_mm_and_si128(v, low), _mm_sub_epi16(one, q)), _mm_mullo_epi16(_mm_srli_epi16(v, 8), q)), 8);
          _mm_storel_epi64((__m128i *)(o + k), _mm_packus_epi16(v, v));
        }
        for (; k < t.w; k++) o[k] = (u8)((edge[sx[k]] * (256 - part[k]) + edge[sx[k] + 1] * part[k]) >> 8);
      } else {
        u32 *e = (u32 *)edge;
        for (int n = 0; n < gw; n++) { const u8 *c = g + 4 * n; e[n] = 0xff000000 | (u32)c[0] << 16 | (u32)c[1] << 8 | c[2]; }
        e[gw] = e[gw - 1];
        for (; k < t.w; k++) {
          __m128i v = _mm_unpacklo_epi8(_mm_loadl_epi64((const __m128i *)(e + sx[k])), zero), q = _mm_set1_epi16(part[k]);
          q = _mm_unpacklo_epi64(_mm_sub_epi16(one, q), q);
          v = _mm_mullo_epi16(v, q); v = _mm_srli_epi16(_mm_add_epi16(v, _mm_srli_si128(v, 8)), 8);
          ((u32 *)o)[k] = (u32)_mm_cvtsi128_si32(_mm_packus_epi16(v, v));
        }
      }
    }
    const u8 *a = wide[r & 1], *b = wide[need_[1] & 1];
    u32 *d = to->px + (size_t)(t.y + i) * to->w + t.x;
    const __m128i fb = _mm_set1_epi16((short)(f >> 1));
    int k = 0, n = t.w * bytes; u8 *c = (u8 *)d;
    for (; k + 16 <= n; k += 16) {
      __m128i A = _mm_loadu_si128((const __m128i *)(a + k)), B = _mm_loadu_si128((const __m128i *)(b + k)), al = _mm_unpacklo_epi8(A, zero), ah = _mm_unpackhi_epi8(A, zero);
      __m128i lo = _mm_add_epi16(al, _mm_srai_epi16(_mm_mullo_epi16(_mm_sub_epi16(_mm_unpacklo_epi8(B, zero), al), fb), 7));
      __m128i hi = _mm_add_epi16(ah, _mm_srai_epi16(_mm_mullo_epi16(_mm_sub_epi16(_mm_unpackhi_epi8(B, zero), ah), fb), 7)), v = _mm_packus_epi16(lo, hi);
      if (bytes == 4) { _mm_storeu_si128((__m128i *)(c + k), v); continue; }
      __m128i vv = _mm_unpacklo_epi8(v, v), va = _mm_unpacklo_epi8(v, full);
      _mm_storeu_si128((__m128i *)(d + k), _mm_unpacklo_epi16(vv, va)); _mm_storeu_si128((__m128i *)(d + k + 4), _mm_unpackhi_epi16(vv, va));
      vv = _mm_unpackhi_epi8(v, v); va = _mm_unpackhi_epi8(v, full);
      _mm_storeu_si128((__m128i *)(d + k + 8), _mm_unpacklo_epi16(vv, va)); _mm_storeu_si128((__m128i *)(d + k + 12), _mm_unpackhi_epi16(vv, va));
    }
    for (; k < n; k++) { u8 v = (u8)(a[k] + ((b[k] - a[k]) * (f >> 1) >> 7)); if (bytes == 4) c[k] = v; else d[k] = 0xff000000 | (u32)v * 0x010101; }
  }
}
void grey_out(Pic *p) {   // an old position: grey and faint
  for (int i = 0; i < p->w * p->h; i++) {
    u32 c = p->px[i];
    if (!c) continue;
    u32 v = ((c >> 16 & 255) * 54 + (c >> 8 & 255) * 183 + (c & 255) * 19) >> 8;
    p->px[i] = fade((c & 0xff000000) | v << 16 | v << 8 | v, 115);
  }
}

// ---- text: every letter is drawn once per size and quarter of a pixel, and kept
extern const u8 font_sans[], font_sans_end[], font_sansb[], font_sansb_end[], font_mono[], font_mono_end[], font_monob[], font_monob_end[];
#ifdef __APPLE__
#error "the fonts are put in with ELF and PE directives"
#endif
#ifdef _WIN32
#define SECTION ".section .rdata\n"
#ifdef _WIN64
#define SYM(x) #x
#else
#define SYM(x) "_" #x
#endif
#else
#define SECTION ".section .rodata\n"
#define SYM(x) #x
#endif
#define FONT(name, file) __asm__(SECTION ".globl " SYM(name) "\n.globl " SYM(name) "_end\n.balign 16\n" SYM(name) ":\n.incbin \"" FONTS "/" file "\"\n" SYM(name) "_end:\n.byte 0\n.balign 16\n.text\n");
FONT(font_sans, "DejaVuSans.ttf")
FONT(font_sansb, "DejaVuSans-Bold.ttf")
FONT(font_mono, "DejaVuSansMono.ttf")
FONT(font_monob, "DejaVuSansMono-Bold.ttf")
static struct { stbtt_fontinfo f; plutovg_font_face_t *face; } fonts[4];
void fonts_start(void) {
  const u8 *at[4] = {font_sans, font_sansb, font_mono, font_monob}, *end[4] = {font_sans_end, font_sansb_end, font_mono_end, font_monob_end};
  for (int i = 0; i < 4; i++) {
    stbtt_InitFont(&fonts[i].f, at[i], 0);
    fonts[i].face = plutovg_font_face_load_from_data(at[i], (unsigned)(end[i] - at[i]), 0, NULL, NULL);
  }
}
static u32 letter(const char **t) {   // the next one of a UTF-8 text
  const u8 *s = (const u8 *)*t;
  u32 c = *s++;
  int more = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : c >= 0xc0 ? 1 : 0;
  if (more) c &= 0x3f >> more;
  while (more-- && (*s & 0xc0) == 0x80) c = c << 6 | (*s++ & 0x3f);
  *t = (const char *)s;
  return c;
}
typedef struct { uint64_t key; int w, h, x, y; float wide; u8 *dots; } Glyph;
static Glyph *glyphs; static int glyph_n;
#define GLYPHS 8192
static Glyph *glyph(Font f, int size4, u32 c, int part) {
  uint64_t key = (uint64_t)(f + 1) << 56 | (uint64_t)size4 << 32 | (uint64_t)part << 24 | c;
  if (!glyphs) glyphs = need(GLYPHS * sizeof *glyphs);
  if (glyph_n > GLYPHS / 2) {   // the window was pulled through many sizes: start again
    for (int i = 0; i < GLYPHS; i++) free(glyphs[i].dots);
    memset(glyphs, 0, GLYPHS * sizeof *glyphs); glyph_n = 0;
  }
  u32 i = (u32)((key * 0x9e3779b97f4a7c15ull) >> 51) % GLYPHS;
  while (glyphs[i].key && glyphs[i].key != key) i = (i + 1) % GLYPHS;
  Glyph *g = glyphs + i;
  if (g->key) return g;
  glyph_n++; g->key = key;
  stbtt_fontinfo *F = &fonts[f].f;
  float k = stbtt_ScaleForMappingEmToPixels(F, size4 / 4.f);
  int id = stbtt_FindGlyphIndex(F, c), wide, left, x0, y0, x1, y1;
  stbtt_GetGlyphHMetrics(F, id, &wide, &left);
  g->wide = wide * k;
  stbtt_GetGlyphBitmapBoxSubpixel(F, id, k, k, part / 4.f, 0, &x0, &y0, &x1, &y1);
  g->x = x0; g->y = y0; g->w = x1 - x0; g->h = y1 - y0;
  if (g->w > 0 && g->h > 0) { g->dots = need((size_t)g->w * g->h); stbtt_MakeGlyphBitmapSubpixel(F, g->dots, g->w, g->h, g->w, k, k, part / 4.f, 0, id); }
  return g;
}
float text_wide(Font f, float size, const char *t) {
  float w = 0;
  int s = (int)lroundf(size * 4);
  while (*t) w += glyph(f, s, letter(&t), 0)->wide;
  return w;
}
Box TEXT_CLIP;
void text(Pic *p, Font f, float size, float x, float y, u32 rgb, Align a, const char *t) {
  int s = (int)lroundf(size * 4), base = (int)lroundf(y);
  if (a) x -= text_wide(f, size, t) * (a == MIDDLE ? .5f : 1);
  u32 R = rgb >> 16 & 255, G = rgb >> 8 & 255, B = rgb & 255;
  Box in = empty(TEXT_CLIP) ? box(0, 0, p->w, p->h) : cut(TEXT_CLIP, box(0, 0, p->w, p->h));
  while (*t) {
    u32 c = letter(&t);
    int at = (int)floorf(x * 4 + .5f), px = at >> 2;
    Glyph *g = glyph(f, s, c, at & 3);
    x += g->wide;
    if (!g->dots) continue;
    int x0 = px + g->x, y0 = base + g->y;
    for (int i = maxi(0, in.y - y0); i < g->h && y0 + i < in.y + in.h; i++) {
      u32 *d = p->px + (size_t)(y0 + i) * p->w;
      const u8 *m = g->dots + (size_t)i * g->w;
      for (int k = maxi(0, in.x - x0); k < g->w && x0 + k < in.x + in.w; k++) {
        u32 v = m[k];
        if (v == 255) d[x0 + k] = 0xff000000 | rgb;
        else if (v) d[x0 + k] = mix(d[x0 + k], v << 24 | (R * v + 127) / 255 << 16 | (G * v + 127) / 255 << 8 | (B * v + 127) / 255);
      }
    }
  }
}
void ink(plutovg_canvas_t *g, u32 c, double a) { plutovg_canvas_set_rgba(g, (c >> 16 & 255) / 255.f, (c >> 8 & 255) / 255.f, (c & 255) / 255.f, (float)a); }
static float text_path(Pic *p, Font f, float size, float x, float y, Align a, const char *t) {
  if (a) x -= text_wide(f, size, t) * (a == MIDDLE ? .5f : 1);
  plutovg_canvas_new_path(p->g);
  while (*t) x += plutovg_font_face_get_glyph_path(fonts[f].face, size, x, y, letter(&t), plutovg_canvas_get_path(p->g));
  return x;
}
void text_edge(Pic *p, Font f, float size, float x, float y, u32 rgb, u32 edge, float wide, Align a, const char *t) {
  text_path(p, f, size, x, y, a, t);
  plutovg_canvas_set_line_join(p->g, PLUTOVG_LINE_JOIN_ROUND); plutovg_canvas_set_line_width(p->g, wide);
  ink(p->g, edge, 1); plutovg_canvas_stroke_preserve(p->g); ink(p->g, rgb, 1); plutovg_canvas_fill(p->g);
}
void text_turned(Pic *p, Font f, float size, float x, float y, u32 rgb, Align a, const char *t) {
  text_path(p, f, size, x, y, a, t); ink(p->g, rgb, 1); plutovg_canvas_fill(p->g);
}
void line(plutovg_canvas_t *g, double x1, double y1, double x2, double y2, double wide) {
  plutovg_canvas_new_path(g); plutovg_canvas_move_to(g, (float)x1, (float)y1); plutovg_canvas_line_to(g, (float)x2, (float)y2);
  plutovg_canvas_set_line_width(g, (float)wide); plutovg_canvas_stroke(g);
}

// ---- a page's pixels
// The fonts that come with the window are wide ones: the plain letters are drawn a little smaller than the page's.
static float fitted(Font f, double size) { return (float)(f <= SANSB ? size * .93 : size); }
void ptext(Page *d, Font f, float size, double x, double y, u32 rgb, Align a, const char *t) {
  text(d->p, f, fitted(f, size * d->k), (float)(d->x + x * d->k), (float)(d->y + y * d->k), rgb, a, t);
}
double pwide(Page *d, Font f, float size, const char *t) { return text_wide(f, fitted(f, size * d->k), t) / d->k; }
void prect(Page *d, double x, double y, double w, double h, u32 rgb, double alpha) {   // whole pixels: sharp edges
  int x0 = (int)lround(d->x + x * d->k), y0 = (int)lround(d->y + y * d->k), x1 = (int)lround(d->x + (x + w) * d->k), y1 = (int)lround(d->y + (y + h) * d->k);
  if (w > 0 && x1 == x0) x1++;
  if (h > 0 && y1 == y0) y1++;
  Box b = cut(box(x0, y0, x1 - x0, y1 - y0), box(0, 0, d->p->w, d->p->h));
  u32 A = (u32)lround(alpha * 255), c = A << 24 | ((rgb >> 16 & 255) * A + 127) / 255 << 16 | ((rgb >> 8 & 255) * A + 127) / 255 << 8 | ((rgb & 255) * A + 127) / 255;
  for (int i = b.y; i < b.y + b.h; i++) for (int k = b.x; k < b.x + b.w; k++) { u32 *q = d->p->px + (size_t)i * d->p->w + k; *q = A == 255 ? c : mix(*q, c); }
}
void pround(Page *d, double x, double y, double w, double h, double r, u32 fill, double alpha, u32 edge, double edge_alpha) {
  plutovg_canvas_t *g = d->p->g;
  double k = d->k, x0 = round(d->x + x * k), y0 = round(d->y + y * k), x1 = round(d->x + (x + w) * k), y1 = round(d->y + (y + h) * k), t = edge_alpha > 0 ? fmax(1, round(k)) : 0;
  plutovg_canvas_new_path(g);
  if (t) {
    plutovg_canvas_round_rect(g, (float)(x0 + t / 2), (float)(y0 + t / 2), (float)(x1 - x0 - t), (float)(y1 - y0 - t), (float)(r * k), (float)(r * k));
    if (alpha > 0) { ink(g, fill, alpha); plutovg_canvas_fill_preserve(g); }
    ink(g, edge, edge_alpha); plutovg_canvas_set_line_width(g, (float)t); plutovg_canvas_stroke(g);
  } else {
    plutovg_canvas_round_rect(g, (float)x0, (float)y0, (float)(x1 - x0), (float)(y1 - y0), (float)(r * k), (float)(r * k));
    ink(g, fill, alpha); plutovg_canvas_fill(g);
  }
}
void button(Page *d, double x, double y, double w, double h, const char *label, float size, bool on, bool over) {
  u32 fill = on ? 0xff9800 : LIGHT ? (over ? 0xe0e0e0 : 0xeeeeee) : over ? 0x3a3a3a : 0x2c2c2c;
  pround(d, x, y, w, h, 3, fill, 1, on ? 0xff9800 : LIGHT ? 0xb0b0b0 : 0x555555, 1);
  if (label) ptext(d, on ? SANSB : SANS, size, x + w / 2, y + h / 2 + size * .36, on ? 0x111111 : T.ink, MIDDLE, label);
}
