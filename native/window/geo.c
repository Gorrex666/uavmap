#include "win.h"
#define RAD (PI / 180)
double metres_between(double lat1, double lon1, double lat2, double lon2) {   // as Leaflet's map.distance()
  double a = sin((lat2 - lat1) * RAD / 2), b = sin((lon2 - lon1) * RAD / 2), s = a * a + cos(lat1 * RAD) * cos(lat2 * RAD) * b * b;
  return EARTH_M * 2 * atan2(sqrt(s), sqrt(1 - s));
}
double bearing(double lat1, double lon1, double lat2, double lon2) {   // the short way of the page: flat, for the distances of a flight
  return fmod(atan2((lon2 - lon1) * cos(lat1 * RAD), lat2 - lat1) / RAD + 360, 360);
}
void world(double lat, double lon, double zoom, double *x, double *y) {
  double size = 256 * exp2(zoom), s = sin(clampd(lat, -85.0511287798, 85.0511287798) * RAD);
  *x = (lon + 180) / 360 * size; *y = (0.5 - log((1 + s) / (1 - s)) / (4 * PI)) * size;
}
void unworld(double x, double y, double zoom, double *lat, double *lon) {
  double size = 256 * exp2(zoom);
  *lon = x / size * 360 - 180; *lat = atan(sinh(PI * (1 - 2 * y / size))) / RAD;
}
