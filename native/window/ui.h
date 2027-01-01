// What the window's parts share. Everything here belongs to the main thread.
#pragma once
#include "win.h"

// ---- the screen (screen.c): a picture as big as the window; only stained boxes are put together again
extern Pic *SCREEN;
extern double K;                       // pixels of one page pixel (a sharp screen: 1.5, 2, ...)
extern Box SIDEBOX, MAPBOX, CHART;     // the parts of the window: the left panel (empty: hidden), the map, the graph
void stain(Box b);
typedef struct {                       // something that lies on the map or the graph
  Pic *p;
  double x, y;                         // its top left corner
  bool on, sub;                        // sub: moves by parts of a pixel
  int opacity;                         // 256 = full
  Box clip, was;                       // was: where it is on the screen now
} Thing;
void thing_put(Thing *t, bool on, double x, double y);     // shown there from the next picture on
void thing_new(Thing *t);              // its picture is another one now
void thing_draw(const Thing *t, Box c);
typedef struct { Box b; int act, arg; const char *tip; } Zone;   // a place that can be pressed, in the pixels of its picture
typedef struct { Thing t; Zone zone[220]; int zones; int hot; } Board;    // a box with buttons; hot: the zone under the mouse, -1
void board_start(Board *b, double w, double h, Page *d);   // its picture, w x h page pixels, empty
void board_zone(Board *b, double x, double y, double w, double h, int act, int arg, const char *tip);
int board_hit(const Board *b, int x, int y);               // -1: not on it, else 0 or more: zone number + 1
const Zone *board_zone_at(const Board *b, int x, int y);
bool hot(const Board *b, int act, int arg);                // the mouse is on this button

// ---- the map (map.c)
typedef struct { double lat, lon, zoom; } View;
extern View V;
#define ZOOM_MIN 3
#define ZOOM_MAX 22
#define ZOOM_BAR_MIN 10
void map_start(void);
void map_stop(void);
void map_fitbox(void);                 // MAPBOX or K changed
void map_look(double lat, double lon, double zoom);
void map_zoom(double zoom, double sx, double sy);          // the place at (sx, sy) of the screen stays there
void map_drag(int dx, int dy);
void map_fit(const double (*pt)[2], int n, double left, double top, double right, double foot, double most);   // page pixels free at each side
void map_xy(double lat, double lon, double *x, double *y); // on the screen
void map_place(double x, double y, double *lat, double *lon);
double map_pixel_m(double lat);
void map_stale(void);                  // what is drawn on the map changed (route, marks, colours)
void map_draw(Box c);
void map_tiles(void);                  // EV_TILES
double map_wake(void);                 // when it wants to be called again (map_idle), 0: not
void map_idle(void);
enum { L_STREETS, L_ROOFS, L_OUTLINES, L_CITY, LAYERS };
void map_layer(int layer, const char *path);               // "/city/%d/%d/%d.png?v=..", NULL: none
void map_order(const J *order);        // config.ini [map] building_layers
void map_cover(const J *cover);        // /api/city_cover
bool map_layer_shown(int layer);
bool map_layer_there(int layer);        // there is one to show
extern bool HIDDEN[LAYERS], ROUTE_HIDDEN;                  // switched off in the layers menu, until the next start
void map_hide(int layer, bool yes);    // LAYERS: the route
bool map_in_city(double lat, double lon);
void map_roof_sources(double lat, double lon, bool *city, bool *ob);     // which data the map shows there
extern bool STREETS;
void map_streets(bool on);
extern int TILES_ON_THEIR_WAY;

// ---- route on the map (route.c); all on the picture of the map, whose corner is at (ox, oy) of the world's pixels
void route_draw(Pic *p, double ox, double oy, double mapz, Box part);
#define DASH 14.                       // the signs of the radio link, in page pixels: a dash, the gap after it (weaker: wider),
#define GAP_MIN 6.
#define GAP_MAX 12.
#define DOT_EVERY 4.5                  // from dot to dot of a lost part, and how thick the white ones are
#define DOT_R0 1.1
void signal_graph(plutovg_canvas_t *g, const Work *w, double (*X)(double), double (*Y)(double), double wide, Box part);   // the flight line of the graph
void signal_sample(plutovg_canvas_t *g, double x, double y, double len, double wide, int link, int st);
void draw_home(plutovg_canvas_t *g, Pic *p, double x, double y);
void draw_triangle(Pic *p, double x, double y, double size, int number);
void draw_uav(plutovg_canvas_t *g, double k, double turn, double len);
void draw_target(plutovg_canvas_t *g, double k);
void draw_wp(plutovg_canvas_t *g, double x, double y);

// ---- what is open (app.c)
typedef struct { int x, y, w, h; } Place;                 // of a window; w 0: never open
typedef struct {                       // the page's settings, kept in view.json by the app
  double margin, home_alt;             // home_alt NONE: the ground at home
  int radio; Source src; char alt_mode[8], preset[16];
  bool los, compare, coords, scope, follow, light, streets, list_open, card_open, auto_next, aircraft_box;
  double hud_x, hud_y, hud_scale, hud_in; bool hud_folded;         // hud_x: from the left, page pixels, -1: where it starts; hud_in: how wide the map was then
  bool have_target; double target_lat, target_lon;
  bool graph, full, side; int open; double size;       // side: the left panel; open: its unfolded sections, a bit each; size: of everything, 0 = as the screen wants it
  Place video, panel;                  // the windows of their own: where they were last
} Settings;
extern Settings S;
extern Mission *M; extern Los *L; extern Work *W;          // W: worked out from M and L; NULL before that
extern char BANNER[400]; extern u32 BANNER_COL;
extern int CHOSEN;                     // the radio obstacle whose area is shown, -1
extern int SELECTED;                   // the point chosen on the graph: its sample, -1

// ---- the UAV (live.c): the last message of the radio feed; NONE = not in it
typedef struct {
  bool any, connected, armed, has_armed, demo;
  char source[12], mode[40], note[200];
  double lat, lon, alt, speed, course, heading, pitch, roll, vario, sats, fix, volt, amp, mah, lq_up, lq_down, rssi_up, rssi_down, snr_up, snr_down, tx_mw, home_lat, home_lon;
  double pos_at, link_at;              // when the position and the link numbers came, now_s(); -INFINITY = never
  double pos_time, hz;
} Uav;
extern Uav U;
extern double COURSE;                  // of the UAV; kept while it stands still
typedef struct {                       // config.ini, for the panel and the live parts (/api/telemetry)
  bool invert_pitch, invert_roll, classic, marker, marker_early; int series, parallel; double mohm;
  char marker_mode[12]; double marker_away, marker_jitter, map_rate, uav_rate, next_rate;
} Config;
extern Config C;
void feed_start(void);
void feed_message(void);               // EV_FEED: a new message, or the app is gone
const char *problem(char *buf, size_t n);                  // why the live data cannot be used now, NULL: it can
double age_of(double at);
void live_all(void);                   // everything again: settings or mission changed
void live_tick(void);                  // once a second
void live_mission(bool same_file, bool same_count);        // another M
double target_alt(void);               // altitude marker of the flight panel, NONE
extern double ON_D, ON_ASL; extern bool ON_GRAPH, ON_FORWARD, ON_CORRIDOR;    // the UAV on the graph
extern char LIVE[300]; extern u32 LIVE_COL;
void set_target(bool on, double lat, double lon);
extern Thing UAV_T, TARGET_T;
double uav_line(double speed);

// ---- the flight panel (panel.c)
extern Board HUD;
double hud_height(double scale);       // on the screen, in pixels
void hud_draw(void);                   // what changed of it
void hud_again(void);                  // all of it: size, style, colours
void panel_window(bool open);          // the flight panel once more, in its own window
bool panel_window_open(void); bool panel_window_seen(void);
bool panel_window_event(const SDL_Event *e);               // true: it was for that window
void panel_window_tick(void); double panel_window_wake(void);
void panel_shot(const char *file); void panel_size(int w, int h);        // tests
void camera(Page *d, double x, double y, double size, u32 c);     // the picture of the video button
const char *hud_message(char *buf, size_t n, bool *replay);

// ---- video (video.c)
typedef struct { bool available, running, sound, stats, window; char error[300]; } VideoState;     // sound: only the sound, no pictures come; window: it has its own window
extern VideoState VIDEO;
void video_status(const J *j);         // /api/video
void video_event(int code);            // EV_VIDEO
void video_button(void);               // starts and stops the receiver, by hand only
void video_window(bool open);
bool video_window_event(const SDL_Event *e);               // true: it was for the video's own window
bool video_in_panel(void);             // the panel shows the picture
void video_draw_panel(Pic *to, Box where);
void video_tick(void);
double video_wake(void);
void video_shot(const char *file); void video_late(const char *file); int delay_main(void);

void video_main_window(int event);     // the main window is minimised, or back

// ---- a second window (own.c)
typedef struct { SDL_Window *w; Place *at; bool hidden, again; } Own;     // w NULL: not open; again: its picture is another one
bool own_open(Own *o, const char *title, int w, int h, u32 flags, int least_w, int least_h);
void own_close(Own *o);
bool own_seen(const Own *o); bool own_whole(const Own *o); void own_full(Own *o, bool yes);     // whole: as big as the screen
bool own_event(Own *o, const SDL_Event *e);
void own_show(Own *o, Pic *p, int x, int y, Box part);
Pic *own_dots(Own *o);
void own_send(Own *o, const Box *b, int n);
void own_shot(const Own *o, const char *file);

#define SHOWN (M && W && W->M == M && W->plan)             // a mission with its numbers is on the screen
double on_route(void);                 // how far along the route the UAV is, NONE
void uav_moved(void);                  // the map moved under it
void target_moved(void);

// ---- next-waypoint card (card.c)
extern Board CARD;
extern int NEXT;                       // the waypoint on the way, -1 = home
bool shown_card(void);
void left_place(void);                 // the list and the card, one under the other (ui.c)
void card_draw(void);                  // from the last next_waypoint()
void card_act(int what);               // its buttons
typedef struct { bool bad; bool best, forward; int leg; double d, off, asl; } Located;
extern Located AT;                     // where the UAV is on the route
void next_waypoint(const Located *r);
double marker_alt(void);
void card_mission(bool same_file, bool same_count);
double wp_metres(int i);               // from the UAV to waypoint i of the route
int wp_number(int i);

// ---- height graph (graph.c)
void graph_draw(Box c);
void graph_stale(void);                // W, the mission's settings or the colours changed
void graph_uav(void);
bool graph_hover(int x, int y);        // the mouse is there; false: not on it
void graph_leave(void);
int graph_sample(int x);               // -1
extern Thing GRAPH_UAV, HOVER_T, SEL_T;
extern Board TIP;
void tip_put(int x, int y);            // beside the mouse, all of it on the screen

// ---- actions: what a zone, a key or a menu does (app.c)
enum { A_NONE, A_THEME, A_AIRCRAFT, A_STREETS, A_ZOOM, A_FOLD_LIST, A_PEAK, A_SEL, A_PREV, A_NEXT, A_AUTO, A_TARGET_HERE, A_TARGET_OFF, A_FOLD_CARD,
  A_HUD_FOLD, A_HUD_MOVE, A_HUD_SIZE_X, A_HUD_SIZE_Y, A_HUD_SIZE, A_VIDEO, A_VIDEO_WINDOW, A_PLAY, A_SPEED, A_SEEK, A_ADSB_FIT, A_ADSB_GLIDE,
  A_OPEN, A_SAVED, A_SEGMENT, A_CALC, A_DEMO, A_SOURCE, A_RECORDING, A_HOME_PICK, A_HOME_RESET, A_FOLLOW, A_LOS, A_SCOPE,
  A_COORDS, A_COMPARE, A_GRAPH, A_SIZE, A_FULL, A_TARGET_AT, A_HOME_AT, A_COPY, A_FIT, A_CENTRE,
  A_ADD_AT, A_NEW_AT, A_SAVE, A_WP_STEP, A_WP_FOLD, A_WP_DEL, A_WP_INS, A_WP_GO,
  A_SIDE, A_SECTION, A_LAYERS, A_LAYER, A_OPTION, A_FIELD, A_SELECT, A_SPIN, A_SIDE_SCROLL, A_YES, A_NO, A_CLEAR, A_PRESET, A_MWP, A_PANEL_WINDOW, A_SHOW_AREAS, A_CFG_SAVE, A_CFG_LOAD,
  A_DATA_FIRST, A_IMPORT = A_DATA_FIRST, A_BLD_REMOVE, A_BLD_ROW, A_BLD_UP, A_BLD_DOWN, A_BLD_DROP, A_BLD_GO, A_BLD_CANCEL,
  A_AREA_ROW, A_AREA_OUTLINES, A_AREA_FIT, A_AREA_DROP, A_PART_ROW, A_PART_GO, A_PART_FIT, A_PART_DROP, A_AREA_MISSION, A_AREA_DRAW, A_AREA_GO, A_AREA_CANCEL, A_AREA_STOP, A_DATA_LAST = A_AREA_STOP,
  A_VID, A_VID_TICK, A_VID_SAVE, A_VID_RESTART, A_VID_RUN, A_VID_SCROLL, A_VID_TIP };
void act(int what, int arg);           // what a button, a row of a menu or a key does

// ---- the app's side of it (app.c)
typedef struct {                       // what uavmap last said (/api/window)
  bool answered, fake, los_on, adsb, show_areas, has_city; char version[24], ee[400], city[200], ground_says[80], layers[60];
  char source[12], state[700], recording[120]; double recheck;
  struct { bool on, playing; char file[120]; double pos, dur, speed; int skipped, marks; struct { double at; bool arm; } mark[24]; } rec;
} Status;
extern Status ST;
typedef struct { char dev[200], file[200], rule[20]; int port, mwp_port; bool mwp; } Radio_;    // the settings of the radio: sent back whole
extern Radio_ TS;
void source_send(void);                // TS and ST.source changed
void app_soon(Reply r, J *j, void *with);                  // asks uavmap what is new at once
void estimate_ask(void);               // the lines under Precision again
extern char ESTIMATE[3][600], CLEAR_SAYS[200], CFG_SAYS[340], SAVED_OPEN[64];      // ESTIMATE: plain, orange, red
typedef struct { char id[64], name[160]; } Saved;
extern Saved *SAVED; extern int SAVEDS; extern Saved *RECORDS; extern int RECORDSS;
enum { PILL_IDLE, PILL_WAIT, PILL_RUN, PILL_DONE, PILL_FAIL };
extern int PILL; extern double PILL_PART, PILL_AT; extern char PILL_TEXT[160];
extern char LOS_SAYS[300], NAME[160];   // NAME: of the mission file
void name_seen(void);                  // main.c: into the window's title
void app_start(void);
void app_job(int code, void *data);    // EV_JOB
void app_timers(void);
double app_wake(void);
void app_open_file(const char *path);
void app_stop(void);                   // what is open is kept for the next start
void app_new_home(double lat, double lon);
void choose_file(int what);            // the system's window for it: 0 a mission, 1 building data
void choose_save(void);                // and for the place of Save mission
void settings_changed(bool numbers);   // numbers: the results depend on it
bool calc_offered(void);
const char *home_says(char *b, size_t n);
bool area_here(double lat, double lon); // inside a downloaded area
// the open mission's text, for edit.c
extern int DOC;                        // another number for every mission that is opened
const char *doc_text(void); int doc_no(void);
void doc_edited(const char *text);     // the file after an edit
bool doc_stop(void);                   // the check that runs does not count any more; false: there was none
void doc_begin(void);                  // nothing is open
void doc_unroute(void);                // its route goes from the map, the mission stays open
void doc_check(void);                  // the route again, after an edit
bool doc_home(double *lat, double *lon);     // home, when it was chosen or the UAV armed there
void doc_saved(const char *path, bool all);   // all: nothing was changed since
void say_now(u32 col, const char *format, ...);    // in the box at the top, until there is a new result
extern bool PICKING;                   // the next click on the map sets home

// ---- what lies on the map and round it (ui.c)
enum { M_NONE, M_PLACE, M_SELECT, M_LAYERS };              // the menus: right click on the map, of a field with a choice, the map's layers
extern Board LIST, LEGEND, ZOOMBAR, PILLBOX, REPLAY, TAG, MENU, LABEL, NOTES, AREAKEY, LAYERBOX, SHOWSIDE, CORNER[2];
extern int MENU_OPEN, CHOOSING; extern double PLACE_LAT, PLACE_LON;     // CHOOSING: the field whose choices are open
void map_seen(void);                   // main.c: the map shows another place
void ui_layout(void);                  // everything at its place: the window's size, K, the theme
void ui_list(void); void ui_zoom(void); void ui_pill(void); void ui_replay(void); void ui_notes(void); void ui_hud_place(bool whole);
void ui_chrome(void);                  // the round buttons, the layers button, the one that shows the panel, the areas' key
void ui_menu(int which, int x, int y); // M_NONE closes it
void ui_menu_again(void);              // what it shows changed
void ui_choices(int field, const Board *on, Box at);       // the menu of a field
bool ui_wheel(int x, int y, double by);
void ui_label(const char *text, int x, int y);             // beside the mouse; NULL: none
bool seeking(double *at);
extern double SEEK;                    // replay: where the knob is while it is dragged, NONE
void roof_at(int x, int y, bool buttons);                  // the mouse is there on the map; the height of the roof under it
void roof_answer_wait(void);
void roof_leave(void);
double roof_wake(void);
void pick_peak(int k);
void select_sample(int i);
void shorten(Page *d, Font f, float size, char *t, size_t cap, double room);       // … at its end when it is too long
int wrap(Page *d, Font f, float size, const char *t, double room, char out[][200], int most);     // the lines of a note

// ---- the parts of a form (form.c)
typedef struct { char *s; int n, room, at, from; double sx; int top; bool follow; } Text;     // typed text: at the keyboard's place, from: the other end of what is chosen
typedef struct { Board *b; Page d; bool dry; double x, w, y, bx, tall, gap; int ha, hg; } Form;    // dry: only how high it gets; ha, hg: what the mouse is on
#define CFG_ROW 15.
#define CFG_ROWS 17
#define OPTIONS 400                    // the most choices of one field
enum { F_NONE, F_CFG, F_HOME, F_MARGIN, F_RECHECK, F_USB, F_UDP, F_MWP, F_MISSION, F_SAVED, F_HEIGHTS, F_BUILDINGS, F_RADIO, F_PRESET, F_FROM, F_RULE, F_SHOWS, F_SIZE,
  F_WP, F_WP_ALT = F_WP, F_WP_SPEED, F_WP_TYPE, F_WP_HOLD,     // the box of a waypoint (edit.c)
  F_DATA, F_BLD_HEIGHT = F_DATA, F_BLD_FLOORS, F_BLD_MODE, F_BLD_NAME, F_AREA_NAME, F_PERFLOOR, F_VID };       // what can be typed or chosen; F_VID + i: vidset.c
extern int FOCUS; extern Text CFG;
void text_set(Text *t, const char *s);
void form_press(Board *on, const Zone *z, int x, int y, int clicks);
void form_drag(int x, int y);
void form_text(const char *s);
bool form_key(int key, int mod);
void form_spin(int id, int by);
void form_put(int id, const char *v);  // another value in a field, also while it is typed in
void forms_again(void);
void form_leave(void);
Form form_on(Board *b, double w, double h, double tall, double gap);
void form_words(Form *f, double x, u32 c, const char *s);
void form_label(Form *f, const char *s);
void form_note(Form *f, float size, u32 c, const char *s);
void form_select(Form *f, double x, double w, int id, bool off, const char *tip);
void form_field(Form *f, double x, double w, int id, const char *hint, bool off, const char *tip);
void form_editor(Form *f, double h);
double form_check(Form *f, double x, int act, int arg, bool on, bool off, const char *label, const char *tip);
double form_button_at(Form *f, double x, double y, double w, double h, const char *label, int act, int arg, bool off, const char *tip);
void form_button(Form *f, const char *label, int act, int arg, bool off, const char *tip);
void form_buttons_end(Form *f);
extern Board DIALOG;
void dialog(const char *text, const char *yes_name, void (*then)(int), int arg);
void dialog_again(void);
void dialog_answer(bool yes);

// ---- the left panel (side.c); what a field shows and what typing or choosing does
extern Board SIDE;
void side_again(void);                 // what it shows changed: drawn once, before the next picture
void side_flush(void);
void side_live(void);                  // only the clearance changed
bool side_wheel(int x, int y, double by);
void side_scroll_to(double y);
double side_scrolled(void);
double side_scroll_by(double pixels);
double side_vid_y(void);
extern int MOUSE_X, MOUSE_Y;
bool board_settle(Board *b);           // after its zones moved: true = the mouse is on another one now
void details(Form *f);                 // "Details of the check" (ui.c)
int select_of(int id, const char **name, int *n);
void select_done(int id, int k);
bool field_number(int id);
double field_range(int id, double *lo, double *hi, double *step);
void field_says(int id, char *b, size_t n);
void field_typed(int id, const char *s, bool done);

// ---- building data and downloaded areas (data.c)
void data_ask(void);                   // what there is, again
void data_areas_changed(void);
void data_timers(void);
double data_wake(void);
void data_job(int code, void *data);   // EV_JOB from 100 on, not 100
void data_act(int what, int arg);
void data_import(const char *path);
const char *data_hint(void);
void data_body(Form *f);
int data_select_of(int id, const char **name, int *n);
void data_select_done(int id, int k);
void data_says(int id, char *b, size_t n);
void data_typed(int id, const char *s, bool done);
void areas_paint(Pic *p, double ox, double oy, double zoom, Box part);      // into the map's picture
void areas_draw(Box c);                // the orange box, on the screen
int area_label(int x, int y);          // the name on the map that is there, -1
bool areas_shown(void); bool areas_unused(void);
extern bool BOXING;                    // a box is drawn with the mouse
void box_drawn(double lat1, double lon1, double lat2, double lon2, bool done);
void box_cancel(void);

// ---- making and changing missions (edit.c)
extern Board WPPOP;                    // the box of a waypoint
extern bool UNSAVED;                   // the open mission was changed and not saved since
const Wp *edit_list(int *n);           // the waypoints as they are now, in the file's order
bool edit_on(void);                    // changed, and the check of the new route is not in yet
bool edit_new(void);                   // started on the map
bool edit_open(void);                  // there is a mission on the map
bool edit_too_short(void);             // one waypoint: no route yet
int edit_rev(void);                    // another number after every edit
int edit_dragged(void);                // the waypoint on the way, -1
double edit_ground(void);              // the ground at home of a mission not checked yet, NONE
void edit_opened(void); void edit_checked(void); void edit_refresh(void);
bool edit_waits(void); bool edit_busy(void); bool app_ready(void); bool app_busy(void);
void edit_finish(void (*then)(int), int arg, const char *again);
void edit_add_here(double lat, double lon);
void edit_save(const char *path); void edit_save_to(const char *path);
void edit_act(int what, int arg);
int edit_wp_at(int x, int y); const char *edit_wp_name(int i, char *b, size_t n);
void edit_click(int i); void edit_close(void);
void edit_drag(int i, double x, double y); void edit_drop(void); void edit_drag_off(void);
void edit_draw(Box c); void edit_moved(void); void edit_again(void); void edit_flush(void);
double edit_wake(void); void edit_timers(void);
bool edit_wheel(int x, int y, double by);
int edit_select_of(const char **name, int *n); void edit_select_done(int k);
double edit_range(int id, double *lo, double *hi, double *step);
void edit_says(int id, char *b, size_t n); void edit_typed(int id, const char *s, bool done);
// what it needs of the next-waypoint card (card.c)
void card_renumbered(void); void card_shift(int by, int at, int n); void card_hold(int i, double lat, double lon);
const Wp *wp_live(int i);              // waypoint i of the route where it is now

// ---- the video receiver's settings (vidset.c)
extern Board VIDPOP;
void vid_toggle(void);
void vid_again(void);
void vid_flush(void);
void vid_state(const J *j);            // /api/video
void vid_act(int what, int arg);
bool vid_wheel(int x, int y, double by);
int vid_select_of(int id, const char **name, int *n);
void vid_select_done(int id, int k);
bool vid_number(int id);
double vid_range(int id, double *lo, double *hi);
void vid_says(int id, char *b, size_t n);
void vid_typed(int id, const char *s, bool done);

// ---- aircraft (aircraft.c)
extern Board STATUS;
void aircraft_start(void);
void aircraft_draw(Box c);
void aircraft_moved(void);             // the map moved or the theme changed
void aircraft_tick(void);
double aircraft_wake(void);
void aircraft_origin(void);
void aircraft_fit(void);
void aircraft_glide(void);
bool aircraft_on(void);
void aircraft_ask(void);
