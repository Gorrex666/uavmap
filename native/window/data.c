// Building data and downloaded areas in the left panel (side.c), and the areas on the map. The page's: static/app.js,
// bldRefresh() and areaRefresh().
#include "ui.h"
#include <time.h>
#define ORANGE 0xffa726
#define RED_ (LIGHT ? 0xc62828 : 0xff8a80)
typedef struct { char id[80], name[160]; double buildings; } Set;
typedef struct { char id[80], name[120], created[40], ground[24]; double box[4], km2, mb, outlines, outlines_mb; bool used; } Area;     // box: west, south, east, north; outlines NONE: not asked for
typedef struct { char id[80], name[120]; double box[4], km2; int done, total; } Part;     // a stopped download
typedef struct { char name[80], says[160]; } Column;
static Set *set; static int sets; static char info[300] = "…", said[700]; static bool have, building, said_bad; static double build_at;
static struct { bool on; char token[80], found[200], file[200]; Column *col; int cols, height, floors; bool below; char name[200]; double per_floor; } form;
static Area *area; static int areas_, lit = -1; static Part *part; static int parts;
static char sum[120], area_said[700], ground_now[24], job_was[12]; static bool area_bad, loading, made_up; static double area_at, job_box[4]; static bool job_on;
static struct { bool on, asked; double box[4]; char says[400], name[120]; } fresh;     // the box chosen now
bool BOXING; static bool pulling;
static SDL_atomic_t sent; static bool sending; static int sent_seen; static char sending_name[200];

static const char *commas(char *b, double v) {   // 26,255
  char t[40]; int n = snprintf(t, sizeof t, "%.0f", v), o = 0;
  for (int i = 0; i < n; i++) { if (i && (n - i) % 3 == 0 && t[i - 1] != '-') b[o++] = ','; b[o++] = t[i]; }
  b[o] = 0; return b;
}
static void say(bool bad, const char *format, ...) { va_list a; va_start(a, format); vsnprintf(said, sizeof said, format, a); va_end(a); said_bad = bad; side_again(); }
static void say_area(bool bad, const char *format, ...) { va_list a; va_start(a, format); vsnprintf(area_said, sizeof area_said, format, a); va_end(a); area_bad = bad; side_again(); }
static void box_of(const J *a, double *o) { int i = 0; for (const J *k = a ? a->kids : NULL; k && i < 4; k = k->next) o[i++] = k->num; }

// ---- what uavmap says
static void buildings_here(Reply r, J *j, void *with) {
  (void)with;
  if (r.status != 200 || !j) return;
  const J *d = jget(j, "data"), *k = jget(j, "job"); char n[40]; const char *state = jstr(k, "state", ""); bool was = building;
  have = d && d->type == '{'; building = !strcmp(state, "running"); build_at = building ? now_s() + 1 : 0;
  if (have) { const char *at = jstr(d, "built", ""); snprintf(info, sizeof info, "%s · %s buildings%s%s", jstr(d, "source", "?"), commas(n, jnum(d, "buildings", 0)), *at ? " · " : "", at); }
  else snprintf(info, sizeof info, "None: Open Buildings everywhere");
  sets = 0; const J *list = jget(j, "sources"); set = grow(set, (size_t)(jcount(list) + 1) * sizeof *set);
  for (const J *e = list ? list->kids : NULL; e; e = e->next) { Set *s = &set[sets++]; snprintf(s->id, sizeof s->id, "%s", jstr(e, "id", "")); snprintf(s->name, sizeof s->name, "%s", jstr(e, "source", "")); s->buildings = jnum(e, "buildings", 0); }
  Str t = {0};
  int lines = jcount(jget(k, "lines")), i = 0;
  for (const J *l = lines ? jget(k, "lines")->kids : NULL; l; l = l->next, i++) { const char *s = jstr(l, NULL, ""); if (building ? i >= lines - 3 : !strcmp(state, "done") && (!strncmp(s, "Done", 4) || !strncmp(s, "Warning", 7))) add(&t, "%s%s", t.n ? "\n" : "", s); }
  if (building) say(false, "%s", t.n ? t.s : "Starting…"); else if (!strcmp(state, "error")) say(true, "Not installed: %s", jstr(k, "error", "")); else if (was || t.n) { if (!form.on && !sending) say(false, "%s", t.n ? t.s : ""); }
  free(t.s);
  if (was && !building) app_soon(r, j, NULL);   // new data: on the map
  side_again();
}
static void areas_here(Reply r, J *j, void *with) {
  (void)with;
  if (r.status != 200 || !j) return;
  const J *k = jget(j, "job"), *list = jget(j, "areas"); const char *state = jstr(k, "state", ""), *name = jstr(k, "name", ""), *note = jstr(k, "note", ""), *gap = *note ? "\n" : ""; char a[40], b[40];
  double km2 = 0, mb = 0;
  loading = !strcmp(state, "running"); area_at = loading ? now_s() + 1 : 0; made_up = jbool(j, "fake", false); snprintf(ground_now, sizeof ground_now, "%s", jstr(j, "ground", ""));
  areas_ = 0; lit = -1; area = grow(area, (size_t)(jcount(list) + 1) * sizeof *area);
  for (const J *e = list ? list->kids : NULL; e; e = e->next) {
    Area *q = &area[areas_++]; *q = (Area){.km2 = jnum(e, "km2", 0), .mb = jnum(e, "mb", 0), .outlines = jnum(e, "outlines", NONE), .outlines_mb = jnum(e, "outlines_mb", 0), .used = jbool(e, "used", true)};
    snprintf(q->id, sizeof q->id, "%s", jstr(e, "id", "")); snprintf(q->name, sizeof q->name, "%s", jstr(e, "name", "")); snprintf(q->created, sizeof q->created, "%s", jstr(e, "created", "")); snprintf(q->ground, sizeof q->ground, "%s", jstr(e, "ground", ""));
    box_of(jget(e, "bbox"), q->box); km2 += q->km2; mb += q->mb + q->outlines_mb;
  }
  parts = 0; list = jget(j, "unfinished"); part = grow(part, (size_t)(jcount(list) + 1) * sizeof *part);
  for (const J *e = list ? list->kids : NULL; e; e = e->next) { Part *q = &part[parts++]; *q = (Part){.km2 = jnum(e, "km2", 0), .done = (int)jnum(e, "done", 0), .total = (int)jnum(e, "total", 1)}; snprintf(q->id, sizeof q->id, "%s", jstr(e, "id", "")); snprintf(q->name, sizeof q->name, "%s", jstr(e, "name", "")); box_of(jget(e, "bbox"), q->box); }
  if (areas_) snprintf(sum, sizeof sum, mb >= 1 ? "%d area%s · %s km² · %.0f MB on this computer" : mb >= .1 ? "%d area%s · %s km² · %.1f MB on this computer" : "%d area%s · %s km² · <0.1 MB on this computer", areas_, areas_ > 1 ? "s" : "", commas(a, km2), mb);
  else snprintf(sum, sizeof sum, "None on this computer yet.");
  bool was = !strcmp(job_was, "running");
  if (loading) {
    char head[200], left[60] = ""; double l = jnum(k, "left", NONE), done = jnum(k, "done", 0), all = jnum(k, "total", 0); const char *unit = jstr(k, "unit", "");
    snprintf(head, sizeof head, !strcmp(jstr(k, "what", ""), "outlines") ? "Building outlines of \"%s\"" : "Downloading \"%s\"", name);
    if (known(l) && l >= 2) snprintf(left, sizeof left, l < 90 ? ", about %.0f s left" : ", about %.0f min left", l < 90 ? l : floor(l / 60 + .5));
    if (!strcmp(unit, "save")) say_area(false, "%s: saving…", head); else if (!all) say_area(false, "%s…", head);
    else if (!strcmp(unit, "MB")) say_area(false, "%s: %s of %s MB%s…", head, commas(a, done), commas(b, all), left); else say_area(false, "%s: part %.0f of %.0f%s…", head, fmin(done + 1, all), all, left);
  } else if (was && !strcmp(state, "error")) say_area(true, "Not downloaded: %s%s%s", jstr(k, "error", ""), gap, note);
  else if (was && !strcmp(state, "idle")) say_area(false, *note ? "Stopped: %s" : "Stopped: nothing had come yet.", note);
  else if (was && !strcmp(state, "done")) { say_area(false, "Done: \"%s\".%s%s%s", name, jbool(k, "new", false) ? " Checks inside it no longer ask Earth Engine." : "", gap, note); estimate_ask(); app_soon(r, j, NULL); }
  snprintf(job_was, sizeof job_was, "%s", state);
  job_on = loading && jcount(jget(k, "bbox")) == 4; if (job_on) box_of(jget(k, "bbox"), job_box);
  data_areas_changed(); side_again();
}
void data_areas_changed(void) { map_stale(); ui_chrome(); stain(MAPBOX); }
static void ask_buildings(void) { build_at = 0; ask("GET", "/api/buildings", NULL, buildings_here, NULL); }
static void ask_areas(void) { area_at = 0; ask("GET", "/api/areas", NULL, areas_here, NULL); }
void data_ask(void) { ask_buildings(); ask_areas(); }
double data_wake(void) { double w = build_at; if (area_at > 0 && (w == 0 || area_at < w)) w = area_at; if (sending) w = w ? fmin(w, now_s() + .2) : now_s() + .2; return w; }
void data_timers(void) {
  double now = now_s();
  if (build_at > 0 && now >= build_at) ask_buildings();
  if (area_at > 0 && now >= area_at) ask_areas();
  if (sending && SDL_AtomicGet(&sent) != sent_seen) { sent_seen = SDL_AtomicGet(&sent); say(false, "Sending %s: %d %%", sending_name, sent_seen); }
}
static void changed(Reply r, J *j, void *with) {   // an install, a removal, another order; 1: more to follow
  if (r.status != 200) { say(true, "%s", jstr(j, "error", "uavmap does not answer")); return; }
  if (with) building = true;           // the map is new when it ends
  ask_buildings();
}
static void area_changed(Reply r, J *j, void *with) {
  if (r.status != 200) { say_area(true, "%s%s", with ? "Not downloaded: " : "", jstr(j, "error", "uavmap does not answer")); ask_areas(); return; }
  if (with) snprintf(job_was, sizeof job_was, "running");
  ask_areas(); estimate_ask(); app_soon(r, j, NULL);
}

// ---- a file with buildings: sent, its fields shown, then built
static int upload(void *data) {
  char *path = data, q[700]; Reply *r = need(sizeof *r); const char *n = path;
  for (const char *c = path; *c; c++) if (*c == '/' || *c == '\\') n = c + 1;
  int k = snprintf(q, sizeof q, "/api/buildings/import?name=");
  for (; *n && k < (int)sizeof q - 4; n++) if (SDL_isalnum((unsigned char)*n) || strchr("-_.", *n)) q[k++] = *n; else k += snprintf(q + k, 4, "%%%02X", (unsigned char)*n);
  q[k] = 0;
  SDL_RWops *f = SDL_RWFromFile(path, "rb"); long long size = f ? SDL_RWsize(f) : -1;
  if (size > 0) *r = http_upload(q, f, size, &sent); else r->status = -1;
  if (f) SDL_RWclose(f);
  free(path); tell(EV_JOB, 101, r);
  return 0;
}
void data_import(const char *path) {
  if (sending || building || !*path) return;
  const char *n = path; for (const char *c = path; *c; c++) if (*c == '/' || *c == '\\') n = c + 1;
  snprintf(sending_name, sizeof sending_name, "%s", n); sending = true; form.on = false; SDL_AtomicSet(&sent, 0); sent_seen = -1;
  SDL_DetachThread(SDL_CreateThread(upload, "upload", copy_text(path))); side_again();
}
void data_job(int code, void *data) {
  if (code == 102) {
    char *f = data;
    if (!strcmp(f, "?")) say(true, "To choose a file here: sudo apt install zenity"); else data_import(f);
    free(f); return;
  }
  Reply *r = data; sending = false;
  J *j = r->n && r->body[0] == '{' ? json_read(r->body, r->n) : NULL;
  if (r->status != 200 || !j) say(true, "Not imported: %s", r->status < 0 ? "the file could not be read" : jstr(j, "error", "the app did not answer"));
  else {
    const J *list = jget(j, "fields"); const char *h = jstr(j, "height", ""), *f = jstr(j, "floors", ""); char n[40];
    form.cols = 0; form.col = grow(form.col, (size_t)(jcount(list) + 1) * sizeof *form.col); form.height = form.floors = 0; form.below = false; form.on = true; form.per_floor = jnum(j, "per_floor", 3);
    for (const J *k = list ? list->kids : NULL; k && form.cols < OPTIONS - 1; k = k->next) {
      Column *c = &form.col[form.cols++]; const J *s = jget(k, "sample"); char eg[60] = "";
      if (s && s->type == 'n') snprintf(eg, sizeof eg, "%g", s->num); else if (s && s->str) snprintf(eg, sizeof eg, "%s", s->str);
      snprintf(c->name, sizeof c->name, "%s", jstr(k, "name", "")); snprintf(c->says, sizeof c->says, "%s  (%g %%, e.g. %s)", c->name, jnum(k, "filled", 0), eg);
      if (!strcmp(c->name, h)) form.height = form.cols;
      if (!strcmp(c->name, f)) form.floors = form.cols;
    }
    snprintf(form.token, sizeof form.token, "%s", jstr(j, "token", "")); snprintf(form.name, sizeof form.name, "%s", jstr(j, "source", ""));
    snprintf(form.found, sizeof form.found, "%s: %d number field(s) in the first %s buildings", jstr(j, "file", ""), jcount(list), commas(n, jnum(j, "sampled", 0)));
    say(false, "Check the fields, then Import.");
  }
  json_free(j); free(r->body); free(r);
}
static void send_order(int a, int b, int drop) {   // a and b change places; drop: one that goes
  Str s = {0}; bool first = true;
  if (maxi(maxi(a, b), drop) >= sets || (drop < 0 && mini(a, b) < 0)) return;
  add(&s, "{\"order\":[");
  for (int i = 0; i < sets; i++) { int k = i == a ? b : i == b ? a : i; if (k == drop) continue; if (!first) add(&s, ","); first = false; add_json(&s, set[k].id); }
  add(&s, "]}"); ask("POST", "/api/buildings/order", s.s, changed, (void *)1); free(s.s);
}
static void build(void) {
  if (!form.height && !form.floors) { say(false, "Choose a height or a floors field."); return; }
  Str s = {0};
  add(&s, "{\"token\":"); add_json(&s, form.token); add(&s, ",\"height\":"); add_json(&s, form.height ? form.col[form.height - 1].name : ""); add(&s, ",\"floors\":"); add_json(&s, form.floors ? form.col[form.floors - 1].name : "");
  add(&s, ",\"per_floor\":%g,\"source\":", form.per_floor); add_json(&s, form.name); add(&s, ",\"mode\":\"%s\"}", form.below ? "add" : "replace");
  form.on = false; ask("POST", "/api/buildings/build", s.s, changed, (void *)1); free(s.s);
}

// ---- a box to download
static void estimated(Reply r, J *e, void *with) {
  (void)with; char n[40];
  if (!fresh.on) return;
  if (r.status != 200) { say_area(true, "This box: %s", jstr(e, "error", "uavmap does not answer")); return; }
  box_of(jget(e, "bbox"), fresh.box); fresh.asked = true;
  snprintf(fresh.says, sizeof fresh.says, "%g km²: Open Buildings every %g m and ground heights, about %g MB on this computer, %s Earth Engine requests. Then the building outlines, from Google's files or Earth Engine, whichever is faster.", jnum(e, "km2", 0), jnum(e, "step_m", 4), jnum(e, "mb", 0), commas(n, jnum(e, "requests", 0)));
  say_area(false, "Check the orange box on the map, then Download."); stain(MAPBOX);
}
static void send_box(const char *op, const char *name, Then then, void *with) {
  Str s = {0}; add(&s, "{\"op\":\"%s\",\"bbox\":[%.7f,%.7f,%.7f,%.7f]", op, fresh.box[0], fresh.box[1], fresh.box[2], fresh.box[3]);
  if (name) { add(&s, ",\"name\":"); add_json(&s, name); }
  add(&s, "}"); ask("POST", "/api/areas", s.s, then, with); free(s.s);
}
static void choose(double w, double s, double e, double n, const char *name) { fresh.on = true; fresh.asked = false; fresh.box[0] = w; fresh.box[1] = s; fresh.box[2] = e; fresh.box[3] = n; snprintf(fresh.name, sizeof fresh.name, "%.60s", name); data_areas_changed(); send_box("estimate", NULL, estimated, NULL); }
static void box_away(void) { bool was = fresh.on || BOXING; fresh.on = fresh.asked = false; BOXING = pulling = false; if (was) data_areas_changed(); side_again(); }
void box_cancel(void) { if (BOXING) { box_away(); *area_said = 0; } }
void box_drawn(double lat1, double lon1, double lat2, double lon2, bool done) {
  double w = fmin(lon1, lon2), e = fmax(lon1, lon2), s = fmin(lat1, lat2), n = fmax(lat1, lat2); char t[60];
  pulling = true; fresh.on = true; fresh.asked = false; fresh.box[0] = w; fresh.box[1] = s; fresh.box[2] = e; fresh.box[3] = n; stain(MAPBOX);
  if (!done) return;
  BOXING = pulling = false;
  time_t now = time(NULL); strftime(t, sizeof t, "Area %Y-%m-%d", localtime(&now));
  choose(w, s, e, n, t);
}
static void mission_box(void) {
  if (!M || !M->wps) { say_area(false, "Open a mission first."); return; }
  double w = M->home_lon, e = w, s = M->home_lat, n = s; char t[160];
  for (int i = 0; i < M->wps; i++) { const Wp *p = &M->wp[i]; w = fmin(w, p->lon); e = fmax(e, p->lon); s = fmin(s, p->lat); n = fmax(n, p->lat); }
  double dy = 500 / 110574., dx = 500 / (111320 * cos((s + n) / 2 * PI / 180));   // 500 m more on every side
  const double p[2][2] = {{s - dy, w - dx}, {n + dy, e + dx}};
  map_fit(p, 2, 20, 20, 20, 20, ZOOM_MAX); map_seen();
  snprintf(t, sizeof t, "%s", *NAME ? NAME : "Mission area"); char *dot = strrchr(t, '.'); if (dot && !SDL_strcasecmp(dot, ".mission")) *dot = 0;
  choose(w - dx, s - dy, e + dx, n + dy, t);
}
static void show(const double *b) { const double p[2][2] = {{b[1], b[0]}, {b[3], b[2]}}; map_fit(p, 2, 20, 20, 20, 20, ZOOM_MAX); map_seen(); }
static void area_op(const char *op, const char *id, bool runs) { Str s = {0}; add(&s, "{\"op\":\"%s\"", op); if (id) { add(&s, ",\"id\":"); add_json(&s, id); } add(&s, "}"); ask("POST", "/api/areas", s.s, area_changed, runs ? (void *)1 : NULL); free(s.s); }
static void remove_buildings(int i) { (void)i; ask("POST", "/api/buildings/remove", "{}", changed, (void *)1); }
static char dropping[80];   // what the question is about, by its id: the lists may change while it is open
static void drop_it(int unused) { (void)unused; if (*dropping) area_op("remove", dropping, false); *dropping = 0; }
void data_act(int a, int i) {
  char q[400];
  switch (a) {
    case A_IMPORT: choose_file(1); break;
    case A_BLD_REMOVE: dialog("Remove the building data? Open Buildings is then used everywhere. The file is kept as city_buildings.sqlite.bak in the data folder.", "Remove", remove_buildings, 0); break;
    case A_BLD_UP: send_order(i, i - 1, -1); break;
    case A_BLD_DOWN: send_order(i, i + 1, -1); break;
    case A_BLD_DROP: send_order(-1, -1, i); break;
    case A_BLD_GO: build(); break;
    case A_BLD_CANCEL: { Str s = {0}; add(&s, "{\"token\":"); add_json(&s, form.token); add(&s, "}"); ask("POST", "/api/buildings/cancel", s.s, NULL, NULL); free(s.s); form.on = false; say(false, "%s", ""); break; }
    case A_AREA_OUTLINES: if (i < areas_) area_op("outlines", area[i].id, true); break;
    case A_AREA_FIT: if (i < areas_) show(area[i].box); break;
    case A_AREA_DROP: if (i < areas_) { snprintf(dropping, sizeof dropping, "%s", area[i].id); dialog(say_to(q, sizeof q, "Remove the downloaded area \"%s\"? Checks there ask Earth Engine again.", area[i].name), "Remove", drop_it, 0); } break;
    case A_PART_GO: if (i < parts) area_op("resume", part[i].id, true); break;
    case A_PART_FIT: if (i < parts) show(part[i].box); break;
    case A_PART_DROP: if (i < parts) { snprintf(dropping, sizeof dropping, "%s", part[i].id); dialog(say_to(q, sizeof q, "Remove the unfinished download \"%s\"?", part[i].name), "Remove", drop_it, 0); } break;
    case A_AREA_MISSION: box_away(); mission_box(); break;
    case A_AREA_DRAW: if (BOXING) { box_cancel(); break; } box_away(); PICKING = false; BOXING = true; say_area(false, "Drag a box on the map (Esc: cancel)."); data_areas_changed(); break;
    case A_AREA_GO: if (fresh.asked) { send_box("download", fresh.name, area_changed, (void *)1); box_away(); } break;
    case A_AREA_CANCEL: box_away(); say_area(false, "%s", ""); break;
    case A_AREA_STOP: area_op("cancel", NULL, false); break;
  }
  side_again();
}

// ---- the section
const char *data_hint(void) { return info; }
int data_select_of(int id, const char **name, int *n) {
  if (id == F_BLD_MODE) { static const char *const m[] = {"instead of the data you have", "added below the data you have"}; name[0] = m[0]; name[1] = m[1]; *n = 2; return form.below; }
  name[0] = "none"; for (int i = 0; i < form.cols; i++) name[i + 1] = form.col[i].says;
  *n = form.cols + 1; return id == F_BLD_HEIGHT ? form.height : form.floors;
}
void data_select_done(int id, int k) { if (id == F_BLD_MODE) form.below = k; else if (id == F_BLD_HEIGHT) form.height = k; else form.floors = k; }
void data_says(int id, char *b, size_t n) { if (id == F_PERFLOOR) snprintf(b, n, "%g", form.per_floor); else snprintf(b, n, "%s", id == F_BLD_NAME ? form.name : fresh.name); }
void data_typed(int id, const char *s, bool done) {
  if (id == F_BLD_NAME) snprintf(form.name, sizeof form.name, "%s", s);
  if (id == F_AREA_NAME) snprintf(fresh.name, sizeof fresh.name, "%.60s", s);
  if (id == F_PERFLOOR && done) { double v = atof(s); if (v >= 1 && v <= 10) form.per_floor = v; }
}
static void small_label(Form *f, const char *s) { form_words(f, f->x, LIGHT ? 0x616161 : 0x9e9e9e, s); }
typedef struct { const char *sign; int act; bool off; const char *tip; } Small;
static void entry(Form *f, const char *name, int act, int i, const char *tip, bool on, const Small *b, int n) {   // a name and its small buttons
  double right = f->x + f->w;
  if (!f->dry) {
    char t[300]; bool over = f->ha == act && f->hg == i;
    for (int k = n - 1; k >= 0; k--) { 
      bool cross = !strcmp(b[k].sign, "⌖"); double w = cross ? 21 : pwide(&f->d, SANS, 13.3f, b[k].sign) + 12;     // (not in the fonts here: drawn)
      right -= w; form_button_at(f, right, f->y, w, 19, cross ? "" : b[k].sign, b[k].act, i, b[k].off, b[k].tip);
      if (cross) { plutovg_canvas_t *g = f->d.p->g; double x = (right + w / 2) * K, y = (f->y + 9.5) * K; ink(g, T.ink, 1); plutovg_canvas_new_path(g); plutovg_canvas_circle(g, (float)x, (float)y, (float)(3.6 * K)); plutovg_canvas_set_line_width(g, (float)(1.2 * K)); plutovg_canvas_stroke(g);
        line(g, x - 6 * K, y, x - 1.6 * K, y, 1.2 * K); line(g, x + 1.6 * K, y, x + 6 * K, y, 1.2 * K); line(g, x, y - 6 * K, x, y - 1.6 * K, 1.2 * K); line(g, x, y + 1.6 * K, x, y + 6 * K, 1.2 * K); }
      right -= 4;
    }
    snprintf(t, sizeof t, "%s", name); shorten(&f->d, SANS, 12, t, sizeof t, right - f->x);
    ptext(&f->d, SANS, 12, f->x, f->y + 14, on || (over && act == A_AREA_ROW) ? 0x26a69a : T.soft, LEFT, t);
    board_zone(f->b, f->x, f->y, right - f->x, 19, act, i, tip);
  }
  f->y += 19 + 4;
}
void data_body(Form *f) {
  static char tip[64][500]; char t[600], n[40]; int tips = 0; bool busy = building || sending;
  form_note(f, 12, T.soft, info);
  for (int i = 0; sets > 1 && i < sets; i++)
    entry(f, say_to(t, sizeof t, "%d. %s · %s", i + 1, set[i].name, commas(n, set[i].buildings)), A_BLD_ROW, i, "Several datasets: where they overlap, the higher one in this list is used (manuals/BUILDING_DATA.md)", false,
      (Small[]){{"↑", A_BLD_UP, busy || !i, "Higher priority"}, {"↓", A_BLD_DOWN, busy || i == sets - 1, "Lower priority"}, {"✕", A_BLD_DROP, busy, "Remove this dataset (the others are merged again)"}}, 3);
  form_button(f, "Import file…", A_IMPORT, 0, busy, "A .zip with a shapefile or GeoJSON, or a .geojson / .geojsonl file, in GPS coordinates, with a height or floors field. Then you choose: instead of the data you have, or added below it (the data before is kept as city_buildings.sqlite.bak). See manuals/BUILDING_DATA.md for where to get one.");
  if (have) form_button(f, "Remove", A_BLD_REMOVE, 0, busy, "Back to Open Buildings everywhere (the file is kept as city_buildings.sqlite.bak)");
  form_buttons_end(f);
  double x = f->x + 60, w = f->w - 60, gap = f->gap;
  if (form.on) {
    f->gap = 4; form_note(f, 12, T.soft, form.found);
    #define LINE_OF(label, what) do { small_label(f, label); what; f->y += f->tall + f->gap; } while (0)
    LINE_OF("Height", form_select(f, x, w, F_BLD_HEIGHT, false, "Height in metres above the ground"));
    LINE_OF("Floors", form_select(f, x, w, F_BLD_FLOORS, false, "Used where there is no height: floors × metres per floor"));
    LINE_OF("m/floor", form_field(f, x, w, F_PERFLOOR, NULL, false, NULL));
    LINE_OF("Name", form_field(f, x, w, F_BLD_NAME, NULL, false, "Name and licence shown on the map"));
    LINE_OF("Use", form_select(f, x, w, F_BLD_MODE, false, "Add: keep the data you have; where both cover a place, the higher one in the list wins (change the order with the arrows)"));
    form_button(f, "Import", A_BLD_GO, 0, false, NULL); form_button(f, "Cancel", A_BLD_CANCEL, 0, false, NULL); f->gap = gap; form_buttons_end(f);
  }
  form_note(f, 12, said_bad ? RED_ : T.soft, said);
  if (!f->dry) prect(&f->d, f->x, f->y + 2, f->w, 1, LIGHT ? 0xcfd8dc : 0x333333, 1);
  f->y += 9; double top = f->y;
  if (!f->dry) ptext(&f->d, SANS, 13, f->x, f->y + 12, T.ink, LEFT, "Downloaded areas");
  f->y += 16 + 5; form_note(f, 12, T.soft, sum);
  if (!f->dry) board_zone(f->b, f->x, top, f->w, f->y - top - 4, A_AREA_ROW, -1, "Open Buildings and ground heights for a box, downloaded once from Earth Engine and kept on this computer. Route checks and line of sight inside a downloaded area need no Earth Engine: much faster on long flights, and they work offline.");
  for (int i = 0; i < parts; i++) {
    const Part *p = &part[i]; char *q = tip[mini(tips++, 63)];
    snprintf(q, sizeof *tip, "%s: the download was stopped, %d of %d parts are here. Not used yet. ▶ goes on.", p->name, p->done, p->total);
    entry(f, say_to(t, sizeof t, "%d %% here: %s · %g km²", 100 * p->done / maxi(1, p->total), p->name, p->km2), A_PART_ROW, i, q, false,
      (Small[]){{"▶", A_PART_GO, loading || made_up, "Go on with this download"}, {"⌖", A_PART_FIT, false, "Show it on the map"}, {"✕", A_PART_DROP, false, "Remove what came of it"}}, 3);
  }
  for (int i = 0; i < areas_; i++) {
    const Area *p = &area[i]; char *q = tip[mini(tips++, 63)], mb[24]; int k = snprintf(q, sizeof *tip, "%s: downloaded %s, %g km², %g MB on disk, ground from %s", p->name, p->created, p->km2, p->mb, p->ground);
    if (known(p->outlines)) k += p->outlines > 0 ? snprintf(q + k, sizeof *tip - (size_t)k, ", %s building outlines (%g MB)", commas(n, p->outlines), p->outlines_mb) : snprintf(q + k, sizeof *tip - (size_t)k, ", no building outlines there (outside Google's data)");
    if (!p->used) snprintf(q + k, sizeof *tip - (size_t)k, ". The app now uses %s ground, so this area is not used (start it with --ground %s).", ground_now, p->ground);
    if (p->mb >= .1) snprintf(mb, sizeof mb, "%g", p->mb); else snprintf(mb, sizeof mb, "<0.1");
    snprintf(t, sizeof t, "%s · %g km² · %s MB", p->name, p->km2, mb);
    if (!p->used) snprintf(t + strlen(t), sizeof t - strlen(t), " · not used (%s ground)", p->ground);
    const Small b[] = {{"+ outlines", A_AREA_OUTLINES, loading || made_up, "Download the building outlines of this area: sharp shapes on the map (Google, from 50 cm pictures). The checks do not change."},
      {"⌖", A_AREA_FIT, false, "Show it on the map"}, {"✕", A_AREA_DROP, false, "Remove this area from this computer"}};
    entry(f, t, A_AREA_ROW, i, q, false, known(p->outlines) ? b + 1 : b, known(p->outlines) ? 2 : 3);
  }
  if (!f->dry) { int now = f->ha == A_AREA_ROW ? f->hg : -1; if (now != lit) { lit = now; map_stale(); } }
  form_button(f, "This mission's area", A_AREA_MISSION, 0, loading || made_up, "A box around home and the mission's route, 500 m more on every side"); form_button(f, "Draw a box", A_AREA_DRAW, 0, loading || made_up, "Drag a box on the map (Esc: cancel)"); form_buttons_end(f);
  if (fresh.on && fresh.asked) {
    f->gap = 4; form_note(f, 12, T.soft, fresh.says); LINE_OF("Name", form_field(f, x, w, F_AREA_NAME, NULL, false, NULL));
    form_button(f, "Download", A_AREA_GO, 0, loading, NULL); form_button(f, "Cancel", A_AREA_CANCEL, 0, false, NULL); f->gap = gap; form_buttons_end(f);
  }
  form_note(f, 12, area_bad ? RED_ : T.soft, area_said);
  if (loading) { form_button(f, "Stop", A_AREA_STOP, 0, false, "Stop the download. What came is kept: it can go on later"); form_buttons_end(f); }
}

// ---- on the map
bool areas_shown(void) { return areas_ && (ST.show_areas || BOXING || fresh.on || loading); }
bool areas_unused(void) { for (int i = 0; i < areas_; i++) if (!area[i].used) return true; return false; }
static void block(Pic *p, Box b, u32 rgb, double alpha, Box in) {
  b = cut(cut(b, in), box(0, 0, p->w, p->h));
  if (empty(b)) return;
  Page d = {p, 1, 0, 0}; prect(&d, b.x, b.y, b.w, b.h, rgb, alpha);
}
static void dashes(Pic *p, double x0, double y0, double x1, double y1, u32 rgb, double wide, double dash, double gap, Box in) {
  int w = maxi(1, (int)lround(wide * K)), l = maxi(1, (int)lround(dash * K)), every = l + maxi(1, (int)lround(gap * K));
  for (int side = 0; side < 4; side++) {
    bool flat = side < 2; double at = side == 0 ? y0 : side == 1 ? y1 : side == 2 ? x0 : x1, from = flat ? x0 : y0, to = flat ? x1 : y1; int lo = flat ? in.x : in.y, hi = lo + (flat ? in.w : in.h);
    if (at < (flat ? in.y : in.x) - w || at > (flat ? in.y + in.h : in.x + in.w) + w) continue;
    long long k = lo > from ? (long long)((lo - from) / every) : 0;
    for (double q = from + (double)k * every; q < to && q < hi; q += every) { double e = fmin(q + l, to); block(p, flat ? box((int)floor(q), (int)floor(at) - w / 2, (int)ceil(e - q), w) : box((int)floor(at) - w / 2, (int)floor(q), w, (int)ceil(e - q)), rgb, 1, in); }
  }
}
static void corners(const double *b, double zoom, double ox, double oy, double *x0, double *y0, double *x1, double *y1) { world(b[3], b[0], zoom, x0, y0); world(b[1], b[2], zoom, x1, y1); *x0 -= ox; *x1 -= ox; *y0 -= oy; *y1 -= oy; }
static double label_says(const Area *a, char *t, size_t n) { Page d = {SCREEN, K, 0, 0}; if (a->used) snprintf(t, n, "%s · %g km²", a->name, a->km2); else snprintf(t, n, "%s · not used", a->name); return pwide(&d, SANS, 12, t) + 12; }
void areas_paint(Pic *p, double ox, double oy, double zoom, Box in) {
  if (!areas_shown() || !SCREEN) return;
  double x0, y0, x1, y1; char t[200];
  for (int i = 0; i < areas_; i++) {
    const Area *a = &area[i]; u32 c = a->used ? 0x26a69a : 0x9e9e9e;
    corners(a->box, zoom, ox, oy, &x0, &y0, &x1, &y1);
    if (x1 < in.x || y1 < in.y || x0 > in.x + in.w || y0 > in.y + in.h) continue;
    double l = fmax(x0, in.x - 9), r = fmin(x1, in.x + in.w + 9), o = fmax(y0, in.y - 9), u = fmin(y1, in.y + in.h + 9);
    block(p, box((int)floor(l), (int)floor(o), (int)floor(r) - (int)floor(l), (int)floor(u) - (int)floor(o)), c, a->used ? .13 : .08, in);
    dashes(p, x0, y0, x1, y1, c, lit == i ? 3.5 : 2, a->used ? 8 : 3, a->used ? 5 : 4, in);
  }
  Box was = TEXT_CLIP; TEXT_CLIP = in;
  for (int i = 0; i < areas_; i++) {   // their names, on top of all boxes
    const Area *a = &area[i]; corners(a->box, zoom, ox, oy, &x0, &y0, &x1, &y1);
    double w = label_says(a, t, sizeof t), x = floor(x0) + 4 * K, y = floor(y0) + 4 * K;
    if (x > in.x + in.w || y > in.y + in.h || x + w * K < in.x || y + 18 * K < in.y) continue;
    block(p, box((int)x, (int)y, (int)(w * K), (int)(18 * K)), 0, .72, in);
    Page d = {p, K, x, y}; ptext(&d, SANS, 12, 6, 13.2, a->used ? 0x26a69a : 0xbdbdbd, LEFT, t);
  }
  TEXT_CLIP = was;
}
int area_label(int x, int y) {
  if (!areas_shown()) return -1;
  for (int i = areas_ - 1; i >= 0; i--) { char t[200]; double px, py, w = label_says(&area[i], t, sizeof t); map_xy(area[i].box[3], area[i].box[0], &px, &py); px += 4 * K; py += 4 * K; if (x >= px && y >= py && x < px + w * K && y < py + 18 * K) return i; }
  return -1;
}
void areas_draw(Box c) {
  c = cut(c, MAPBOX);
  if (empty(c)) return;
  for (int i = 0; i < 2; i++) {
    const double *b = i ? job_box : fresh.box; double x0, y0, x1, y1;
    if (!(i ? job_on : fresh.on)) continue;
    map_xy(b[3], b[0], &x0, &y0); map_xy(b[1], b[2], &x1, &y1);
    dashes(SCREEN, x0, y0, x1, y1, ORANGE, 2, pulling && !i ? 1e5 : 6, pulling && !i ? 0 : 4, c);
  }
}
