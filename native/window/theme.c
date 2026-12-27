#include "win.h"
Theme T;
bool LIGHT;
void theme_set(bool light) {   // THEMES in static/app.js and body.light in index.html
  LIGHT = light;
  T = light
    ? (Theme){.grid_text = 0x555555, .num_edge = 0xffffff, .legend = 0x222222, .sel = 0x455a64, .cross = 0x263238, .line = {0x212121, 0xe65100, 0xc62828}, .tick = 0x808080,
              .ok = 0x2e7d32, .caution = 0xe65100, .bad = 0xc62828, .here = 0x0277bd, .peak = 0x8e24aa, .floor = 0x808080, .grid = 0, .grid_alpha = .14,
              .card = 0xffffff, .card_line = 0xbbbbbb, .ink = 0x212121, .soft = 0x616161, .row_line = 0xdddddd, .chart = 0xffffff, .chart_line = 0xcccccc}
    : (Theme){.grid_text = 0x9e9e9e, .num_edge = 0x161616, .legend = 0xbdbdbd, .sel = 0xb0bec5, .cross = 0xcfd8dc, .line = {0xf5f5f5, 0xffa726, 0xff5252}, .tick = 0x9e9e9e,
              .ok = 0x66bb6a, .caution = 0xffa726, .bad = 0xef5350, .here = 0x4fc3f7, .peak = 0xce93d8, .floor = 0x9e9e9e, .grid = 0xeceff1, .grid_alpha = .28,
              .card = 0x1e1e1e, .card_line = 0x444444, .ink = 0xe0e0e0, .soft = 0x9e9e9e, .row_line = 0x333333, .chart = 0x161616, .chart_line = 0x333333};
}
