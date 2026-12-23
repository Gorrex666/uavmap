// What the window's parts share. Everything here belongs to the main thread.
#pragma once
#include "win.h"

// ---- the screen (screen.c): a picture as big as the window; only stained boxes are put together again
extern Pic *SCREEN;
extern double K;                       // pixels of one page pixel (a sharp screen: 1.5, 2, ...)
extern Box BAR, MAPBOX, CHART;         // the parts of the window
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
typedef struct { Thing t; Zone zone[96]; int zones; int hot; } Board;    // a box with buttons; hot: the zone under the mouse, -1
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
bool map_in_city(double lat, double lon);
void map_roof_sources(double lat, double lon, bool *city, bool *ob);     // which data the map shows there
extern bool STREETS;
void map_streets(bool on);
extern int TILES_ON_THEIR_WAY;

// ---- route on the map (route.c); all on the picture of the map, whose corner is at (ox, oy) of the world's pixels
void route_draw(Pic *p, double ox, double oy, double mapz, Box part);
void draw_home(plutovg_canvas_t *g, Pic *p, double x, double y);
void draw_triangle(Pic *p, double x, double y, double size, int number);
void draw_uav(plutovg_canvas_t *g, double k, double turn, double len);
void draw_target(plutovg_canvas_t *g, double k);

// ---- what is open (app.c)
typedef struct {                       // the page's settings, kept in view.json by the app
  double margin, home_alt;             // home_alt NONE: the ground at home
  int radio; Source src; char alt_mode[8], preset[16];
  bool los, compare, coords, scope, follow, light, streets, list_open, card_open, auto_next, aircraft_box;
  double hud_x, hud_y, hud_scale, hud_in; bool hud_folded;         // hud_x: from the left, page pixels, -1: where it starts; hud_in: how wide the map was then
  bool have_target; double target_lat, target_lon;
  bool graph, full; double size;       // size: of everything, 0 = as the screen wants it
  int vx, vy, vw, vh;                  // the video's own window: where it was last, vw 0: never open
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
void camera(Page *d, double x, double y, double size, u32 c);     // the picture of the video button
const char *hud_message(char *buf, size_t n, bool *replay);

// ---- video (video.c)
typedef struct { bool available, running, stats, window; char error[300]; } VideoState;     // window: it has its own window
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
void video_shot(const char *file);

#define SHOWN (M && W && W->M == M && W->plan)             // a mission with its numbers is on the screen
double on_route(void);                 // how far along the route the UAV is, NONE
void uav_moved(void);                  // the map moved under it
void target_moved(void);
void banner_live(void);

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
enum { A_NONE, A_MENU, A_BROWSER, A_THEME, A_AIRCRAFT, A_STREETS, A_ZOOM, A_FOLD_LIST, A_PEAK, A_SEL, A_PREV, A_NEXT, A_AUTO, A_TARGET_HERE, A_TARGET_OFF, A_FOLD_CARD,
  A_HUD_FOLD, A_HUD_MOVE, A_HUD_SIZE_X, A_HUD_SIZE_Y, A_HUD_SIZE, A_VIDEO, A_VIDEO_WINDOW, A_PLAY, A_SPEED, A_SEEK, A_ADSB_FIT, A_ADSB_GLIDE,
  A_OPEN, A_SAVED, A_SEGMENT, A_CALC, A_DEMO, A_SOURCE, A_RECORDING, A_MARGIN, A_RADIO, A_DATA, A_HEIGHTS, A_HOME_ALT, A_HOME_PICK, A_HOME_RESET, A_FOLLOW, A_LOS, A_SCOPE,
  A_COORDS, A_COMPARE, A_GRAPH, A_SIZE, A_FULL, A_TARGET_AT, A_HOME_AT, A_COPY, A_FIT, A_CENTRE, A_CLOSE };
void act(int what, int arg);           // what a button, a row of a menu or a key does

// ---- the app's side of it (app.c)
typedef struct {                       // what uavmap last said (/api/window)
  bool answered, fake, los_on, adsb; char version[24], ee[400], city[200];
  char source[12], state[500], recording[120];
  struct { bool on, playing; char file[120]; double pos, dur, speed; int skipped, marks; struct { double at; bool arm; } mark[24]; } rec;
} Status;
extern Status ST;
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
void settings_changed(bool numbers);   // numbers: the results depend on it
bool calc_offered(void);
const char *home_says(char *b, size_t n);
bool area_here(double lat, double lon); // inside a downloaded area
extern bool PICKING;                   // the next click on the map sets home

// ---- what lies on the map and round it (ui.c)
enum { M_NONE, M_MISSION, M_TELEMETRY, M_SETTINGS, M_DETAILS, M_PLACE };
extern Board TOPBAR, LIST, LEGEND, ZOOMBAR, PILLBOX, REPLAY, TAG, MENU, LABEL, NOTES;
extern int MENU_OPEN; extern double PLACE_LAT, PLACE_LON;
void map_seen(void);                   // main.c: the map shows another place
void ui_layout(void);                  // everything at its place: the window's size, K, the theme
void ui_bar(void); void ui_list(void); void ui_zoom(void); void ui_pill(void); void ui_replay(void); void ui_notes(void); void ui_hud_place(bool whole);
void ui_menu(int which, int x, int y); // M_NONE closes it
void ui_menu_again(void);              // what it shows changed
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
