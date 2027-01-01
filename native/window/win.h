// uavmap's own window (0.602): what the page does, without a browser.
// What each file does: README.txt. All pictures are 32-bit ARGB, colours already multiplied by their alpha.
#pragma once
#include <SDL.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "plutovg.h"

typedef uint32_t u32;
typedef uint8_t u8;
typedef SDL_Rect Box;
#define PI 3.14159265358979323846
#define NONE NAN                       // a number that is not known
#define known(v) (!isnan(v))
#define countof(a) ((int)(sizeof(a) / sizeof *(a)))
static inline double clampd(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }
static inline int mini(int a, int b) { return a < b ? a : b; }
static inline int maxi(int a, int b) { return a > b ? a : b; }

// ---- util.c
double now_s(void);                    // seconds, a clock that never goes back
void *need(size_t bytes);              // zeroed memory; the program ends when there is none
void *grow(void *old, size_t bytes);
char *copy_text(const char *s);
char *say_to(char *buf, size_t n, const char *format, ...);      // snprintf that returns buf
void logf_(const char *format, ...);   // one line to the app's terminal and session log
typedef struct { char *s; size_t n, room; } Str;                 // a text that grows
void add(Str *s, const char *format, ...);
void add_json(Str *s, const char *text);                         // "text" with its quotes and escapes

// ---- gfx.c
typedef struct { int w, h; u32 *px; plutovg_surface_t *s; plutovg_canvas_t *g; } Pic;
Pic *pic_new(int w, int h);
void pic_free(Pic *p);
bool pic_fit(Pic **p, int w, int h);   // another size: a new empty picture, true
void pic_clear(Pic *p, const Box *part, u32 colour);
void copy(Pic *to, int x, int y, const Pic *from, Box part);     // as it is
void blit(Pic *to, int x, int y, const Pic *from, const Box *part, Box clip, int opacity);   // over what is there; 256 = full
void blit_part(Pic *to, double x, double y, const Pic *from, Box clip, int opacity);         // at a fraction of a pixel
void stretch(Pic *to, double x, double y, double w, double h, const Pic *from, Box clip, int opacity, bool over);
void film(Pic *to, double x, double y, double w, double h, const u8 *dots, int bytes, int gw, int gh, Box clip);   // a picture of the video
void grey_out(Pic *p);
u8 *png_read(const char *data, size_t n, int *w, int *h);   // png.c: red, green, blue, alpha; free() it; NULL: not a PNG
Box cut(Box a, Box b);                 // what both hold (w or h 0: nothing)
Box both(Box a, Box b);                // the box round both
static inline bool empty(Box b) { return b.w <= 0 || b.h <= 0; }
static inline Box box(int x, int y, int w, int h) { return (Box){x, y, w, h}; }

typedef enum { SANS, SANSB, MONO, MONOB } Font;
typedef enum { LEFT, MIDDLE, RIGHT } Align;
void fonts_start(void);
extern Box TEXT_CLIP;                  // text() draws only in it; empty: everywhere
float text_wide(Font f, float size, const char *text);
void text(Pic *p, Font f, float size, float x, float y, u32 rgb, Align a, const char *text);   // y: its base line
void text_edge(Pic *p, Font f, float size, float x, float y, u32 rgb, u32 edge, float wide, Align a, const char *text);
void text_turned(Pic *p, Font f, float size, float x, float y, u32 rgb, Align a, const char *text);   // under the canvas's turn
// a page's drawing: x, y and sizes in the page's pixels, k = how big one is here
typedef struct { Pic *p; double k, x, y; } Page;
void ptext(Page *d, Font f, float size, double x, double y, u32 rgb, Align a, const char *text);
double pwide(Page *d, Font f, float size, const char *text);
void prect(Page *d, double x, double y, double w, double h, u32 rgb, double alpha);
void pround(Page *d, double x, double y, double w, double h, double r, u32 fill, double alpha, u32 line, double line_alpha);
void ink(plutovg_canvas_t *g, u32 rgb, double alpha);
void line(plutovg_canvas_t *g, double x1, double y1, double x2, double y2, double wide);
void button(Page *d, double x, double y, double w, double h, const char *label, float size, bool on, bool over);

// ---- json.c
typedef struct J { char type; double num; const char *str, *key; struct J *kids, *next; } J;   // type: n s [ { t f 0
J *json_read(char *text, size_t n);    // the text is changed and must stay; NULL: not JSON
void json_free(J *root);
J *jget(const J *o, const char *key);
double jnum(const J *o, const char *key, double other);
const char *jstr(const J *o, const char *key, const char *other);
bool jbool(const J *o, const char *key, bool other);
int jcount(const J *a);

// ---- net.c: everything comes from uavmap on this computer
typedef struct { int status; char *body; size_t n; } Reply;      // status 0: no answer
extern int PORT;
void net_start(void);
Reply http_get(const char *path);
Reply http_post(const char *path, const char *json);
Reply http_send(const char *method, const char *path, const char *kind, const void *body, size_t n, int wait_s);
Reply http_upload(const char *path, SDL_RWops *file, long long n, SDL_atomic_t *per_cent);      // a file of any size
typedef struct { intptr_t sock; char buf[65536]; int at, n; } Stream;
Stream *stream_open(const char *path); // NULL: no answer
bool stream_read(Stream *s, void *to, size_t n);                 // false: closed
bool stream_line(Stream *s, char *to, size_t room);
void stream_stop(Stream *s);           // from another thread: its next read ends
void stream_close(Stream *s);

// ---- messages from the other threads (main.c)
enum { EV_FEED = 0, EV_TILES, EV_JOB, EV_VIDEO, EV_REPLY, EV_KINDS };
extern u32 EVENT;                      // SDL_USEREVENT + kind
void tell(int kind, int code, void *data);
typedef void (*Then)(Reply r, J *j, void *with);                 // on the main thread; r and j are freed after it
void ask(const char *method, const char *path, const char *json, Then then, void *with);      // on a thread of its own

// ---- geometry on the map (geo.c)
#define EARTH_M 6371000.0
double metres_between(double lat1, double lon1, double lat2, double lon2);
double bearing(double lat1, double lon1, double lat2, double lon2);
void world(double lat, double lon, double zoom, double *x, double *y);    // pixels of the whole map at a zoom
void unworld(double x, double y, double zoom, double *lat, double *lon);

// ---- look (theme.c)
typedef struct { u32 grid_text, num_edge, legend, sel, cross, line[3], tick, ok, caution, bad, here, peak, floor, grid; double grid_alpha;
  u32 card, card_line, ink, soft, row_line, chart, chart_line; } Theme;
extern Theme T;
extern bool LIGHT;
void theme_set(bool light);
#define PEAK 0xab47bc
#define TEAL 0x26c6a6

// ---- the mission and what is worked out from it (mission.c, radio.c, obstacles.c)
typedef struct { double lat, lon, alt; int p3, index; bool at_home; int act, p1, p2; } Wp;    // index: its place in the file; act: 1 waypoint, 3 loiter, 8 land and its two numbers, only in edit.c
typedef struct {
  SDL_atomic_t users;
  char *head;                          // the JSON text `j` points into
  J *j;
  u8 *bytes;                           // the file: the columns below point into it (or are copies of it)
  int n;                               // samples
  int32_t *leg; u8 *cov;
  double *t, *d, *lat, *lon, *ob, *ground, *ob_line, *city_h, *suspect;
  int wps, edits; Wp *wp, *edit;       // the route as flown; the file's own list (JUMP) or NULL
  double home_lat, home_lon, home, home_alt, total, corridor;     // home: the ground there (m ASL), home_alt: typed in the page
  char home_src[40], alt_mode[8], preset[16], name[120];
  bool fake, exact, rth, city; int missions, mission, version;
  double (*crossed)[3]; int crossings; // exact: the buildings the line crosses: from, to, height above ground
  char *text;                          // the mission file
  double max_step;
} Mission;
Mission *mission_read(u8 *bytes, size_t n, char *why, size_t room);     // takes the bytes; NULL and why
Mission *mission_keep(Mission *m);
void mission_drop(Mission *m);

typedef struct { const int16_t *h16; const int32_t *h32; int n; double step, end; } Prof;    // heights in dm along a ray
#define GAP_DM (-32768)
typedef struct {
  SDL_atomic_t users;
  char *head; J *j; u8 *bytes;
  int rays; int32_t *ray;              // the sample each ray goes to
  Prof *prof[3];                       // city, ob, max
  double home_lat, home_lon;
  bool wide;
} Los;
Los *los_read(u8 *bytes, size_t n, char *why, size_t room);
Los *los_keep(Los *l);
void los_drop(Los *l);

typedef struct { const char *name; double f, tx, gt, gr, sens; } Radio;
extern const Radio RADIOS[3];
#define WEAK_DB 10.0
#define HOME_AGL 2.0
#define LINK_FLOOR_MAX 1000.0
typedef struct { double D, m, edge, H, v, lost, full; int ray, st; } Link;     // m: margin dB (NONE: terrain missing); lost, full: m ASL, INFINITY
void link_of(Link *a, const Prof *p, double D, double home_ele, double plan, const Radio *R);
double knife(double v);                // the loss (dB) of an edge
int link_percent(double m);

typedef struct { double from, to; } Run;
typedef struct {                       // a building that ruins the radio link
  double lat, lon, H, db, len;
  int peak;                            // the obstacle it belongs to
  double (*outline)[2]; int *ring; int rings;    // the whole building: lat, lon; ring[i] = end of ring i; rings 0: not known
} Tower;
typedef struct {                       // an obstacle of the list: buildings that ruin the route one after the other
  double db, len, lost, fix;
  int worst; double worst_link;        // the sample where it is worst
  Run *weak, *gone; int weaks, gones;
  int first, towers;                   // its buildings: tower[first ...], the one with the most route first
} Peak;
typedef enum { SRC_CITY, SRC_OB, SRC_MAX } Source;
typedef struct {                       // what the results depend on
  double margin, home_alt;             // home_alt: height of the ground station, NONE = the ground at home
  int radio; Source src; char alt_mode[8];
} Choice;
typedef struct {                       // everything the map and the graph show of a mission
  int seq;
  Mission *M; Los *L; Choice c;
  double home, ground;                 // ground station and ground at home, m ASL
  double *wp_asl, *edit_asl, *wp_d;    // per waypoint: height (m ASL), place along the route
  double *plan, *obs, *clr, *top, *from, *to;    // per sample (NONE = no data); top: of what the line itself crosses
  u8 *st;                              // 0 clear, 1 caution or no data, 2 unsafe
  float *bars; int bars_n;             // from, to, top: 3 numbers each
  Link *links; int *link; u8 *lst;     // per ray; per sample: its link (index, -1), 0 good 1 weak 2 lost
  bool floors;                         // lost / full of the links are ready
  Peak *peak; int peaks; Tower *tower; int towers; int16_t *of;  // of: the building (tower) that blocks each sample, -1
  double min; int missing, worst_legs, unsafe_legs; double suspect; int cov[3];
  int *leg_worst;                      // per leg: the sample with the least clearance, -1
  int unknown, weak, lost_at; double low;   // radio: samples not known, weak or lost; the first lost one, -1; the worst margin
} Work;
void halfway(const Mission *M, int i, double *lat, double *lon);   // between sample i and the next one
Source source_of(const char *name);
void peak_shift(const Work *w, int tower, double zoom, int *to);   // route.c: how far its number is beside it on the map, page pixels
Work *work_do(int seq, Mission *m, Los *l, const Choice *c, bool (*old)(int seq));     // old(): a newer one was asked: stop, NULL
void work_drop(Work *w);
void obstacles_do(Work *w, bool (*old)(int seq));
extern bool FAKE_SHAPES;               // tests: no questions to the app
