// Reads PNG pictures (map squares, the icon) with stb_image, which comes with PlutoVG.
#include "win.h"
#define STBI_ONLY_PNG
#define STBI_NO_STDIO
#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#ifdef __clang__
#pragma clang diagnostic ignored "-Wunused-function"
#else
#pragma GCC diagnostic ignored "-Wunused-function"
#endif
#include "plutovg-stb-image.h"
u8 *png_read(const char *data, size_t n, int *w, int *h) { int c; return stbi_load_from_memory((const stbi_uc *)data, (int)n, w, h, &c, 4); }
