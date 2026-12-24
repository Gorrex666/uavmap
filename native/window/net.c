// Questions to uavmap on this computer (127.0.0.1), one connection each, as its page asks them. Nothing else is asked:
// map squares and aircraft from the internet come through the app too.
#include "win.h"
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#define CLOSE(s) closesocket((SOCKET)(s))
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <signal.h>
#define CLOSE(s) close((int)(s))
#endif
int PORT = 8766;

void net_start(void) {
#ifdef _WIN32
  WSADATA d; WSAStartup(MAKEWORD(2, 2), &d);
#else
  signal(SIGPIPE, SIG_IGN);
#endif
}
static intptr_t dial(int wait_s) {
  struct sockaddr_in a = {0};
  a.sin_family = AF_INET; a.sin_port = htons((unsigned short)PORT); a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  intptr_t s = (intptr_t)socket(AF_INET, SOCK_STREAM, 0);
  if (s < 0) return -1;
#ifdef _WIN32
  DWORD w = (DWORD)wait_s * 1000;
#else
  struct timeval w = {wait_s, 0};
#endif
  if (wait_s) setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, (const char *)&w, sizeof w);
  if (connect(s, (struct sockaddr *)&a, sizeof a)) { CLOSE(s); return -1; }
  int one = 1;
  setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof one);
  return s;
}
static bool send_all(intptr_t s, const char *b, size_t n) {
  while (n) { int k = (int)send(s, b, n > 1 << 20 ? 1 << 20 : (int)n, 0); if (k <= 0) return false; b += k; n -= (size_t)k; }
  return true;
}
static bool fill(Stream *s) { s->at = 0; s->n = (int)recv(s->sock, s->buf, sizeof s->buf, 0); if (s->n < 0) s->n = 0; return s->n > 0; }
bool stream_read(Stream *s, void *to, size_t n) {
  char *o = to;
  while (n) {
    if (s->at == s->n) {
      if (n >= sizeof s->buf) {   // large: straight to where it goes
        int k = (int)recv(s->sock, o, n > 1 << 20 ? 1 << 20 : (int)n, 0);
        if (k <= 0) return false;
        o += k; n -= (size_t)k; continue;
      }
      if (!fill(s)) return false;
    }
    size_t k = (size_t)(s->n - s->at); if (k > n) k = n;
    memcpy(o, s->buf + s->at, k); s->at += (int)k; o += k; n -= k;
  }
  return true;
}
bool stream_line(Stream *s, char *to, size_t room) {   // without its end; what is too long is cut
  size_t n = 0;
  for (;;) {
    if (s->at == s->n && !fill(s)) return false;
    char c = s->buf[s->at++];
    if (c == '\n') break;
    if (c != '\r' && n + 1 < room) to[n++] = c;
  }
  to[n] = 0;
  return true;
}
static bool answer(Stream *s, int *status, long long *length) {   // the head of what comes back; none: closed
  char row[1024];
  if (!stream_line(s, row, sizeof row) || sscanf(row, "HTTP/%*s %d", status) != 1) { stream_close(s); return false; }
  while (stream_line(s, row, sizeof row) && *row) if (!SDL_strncasecmp(row, "content-length:", 15)) *length = atoll(row + 15);
  return true;
}
static Stream *start(const char *method, const char *path, const char *kind, const void *body, size_t n, int wait_s, int *status, long long *length) {
  Stream *s = need(sizeof *s);
  char head[2048];
  s->sock = dial(wait_s);
  if (s->sock < 0) { free(s); return NULL; }
  int k = snprintf(head, sizeof head, "%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n", method, path, PORT);
  if (body) k += snprintf(head + k, sizeof head - (size_t)k, "Content-Type: %s\r\nContent-Length: %llu\r\n", kind, (unsigned long long)n);
  k += snprintf(head + k, sizeof head - (size_t)k, "\r\n");
  *status = 0; *length = -1;
  if (!send_all(s->sock, head, (size_t)k) || (body && !send_all(s->sock, body, n))) { stream_close(s); return NULL; }
  return answer(s, status, length) ? s : NULL;
}
Stream *stream_open(const char *path) {
  int status; long long n;
  Stream *s = start("GET", path, NULL, NULL, 0, 0, &status, &n);
  if (s && status != 200) { stream_close(s); s = NULL; }
  return s;
}
void stream_stop(Stream *s) {
#ifdef _WIN32
  shutdown((SOCKET)s->sock, SD_BOTH);
#else
  shutdown((int)s->sock, SHUT_RDWR);
#endif
}
void stream_close(Stream *s) { if (s) { CLOSE(s->sock); free(s); } }
static Reply whole(Stream *s, int status, long long len) {   // the answer, and the end
  Reply r = {.status = status};
  if (len >= 0 && len < 1ll << 31) {
    r.body = need((size_t)len + 1); r.n = (size_t)len;
    if (!stream_read(s, r.body, r.n)) { free(r.body); r = (Reply){0}; }
  } else {
    size_t room = 65536;
    r.body = need(room);
    for (;;) {
      if (s->at == s->n && !fill(s)) break;
      size_t k = (size_t)(s->n - s->at);
      if (r.n + k + 1 > room) r.body = grow(r.body, room = (r.n + k + 1) * 2);
      memcpy(r.body + r.n, s->buf + s->at, k); r.n += k; s->at = s->n;
    }
    r.body[r.n] = 0;
  }
  stream_close(s);
  return r;
}
Reply http_send(const char *method, const char *path, const char *kind, const void *body, size_t n, int wait_s) {
  int status; long long len;
  Stream *s = start(method, path, kind, body, n, wait_s, &status, &len);
  return s ? whole(s, status, len) : (Reply){.status = status};
}
Reply http_upload(const char *path, SDL_RWops *file, long long n, SDL_atomic_t *per_cent) {
  static char piece[1 << 18];          // one at a time
  char head[2048];
  Stream *s = need(sizeof *s);
  s->sock = dial(0);
  if (s->sock < 0) { free(s); return (Reply){0}; }
  int k = snprintf(head, sizeof head, "POST %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\nContent-Type: application/octet-stream\r\nContent-Length: %lld\r\n\r\n", path, PORT, n);
  bool ok = send_all(s->sock, head, (size_t)k);
  for (long long sent = 0; ok && sent < n;) {
    size_t got = SDL_RWread(file, piece, 1, (size_t)(n - sent < (long long)sizeof piece ? n - sent : (long long)sizeof piece));
    ok = got && send_all(s->sock, piece, got);
    sent += (long long)got; SDL_AtomicSet(per_cent, (int)(100 * sent / n));
  }
  int status = 0; long long len = -1;
  if (!answer(s, &status, &len)) return (Reply){0};   // (refused half way: the answer says why)
  return whole(s, status, len);
}
Reply http_get(const char *path) { return http_send("GET", path, NULL, NULL, 0, 60); }
Reply http_post(const char *path, const char *json) { return http_send("POST", path, "application/json", json, strlen(json), 0); }

// ---- a question on a thread of its own; its answer comes back on the main one
typedef struct { char *method, *path, *json; Then then; void *with; Reply r; J *j; } Question;
static int asking(void *data) {
  Question *q = data;
  q->r = q->json ? http_send(q->method, q->path, "application/json", q->json, strlen(q->json), 0) : http_send(q->method, q->path, NULL, NULL, 0, 60);
  if (q->r.n && (q->r.body[0] == '{' || q->r.body[0] == '[')) q->j = json_read(q->r.body, q->r.n);
  tell(EV_REPLY, 0, q);
  return 0;
}
void ask(const char *method, const char *path, const char *json, Then then, void *with) {
  Question *q = need(sizeof *q);
  q->method = copy_text(method); q->path = copy_text(path); q->json = json ? copy_text(json) : NULL; q->then = then; q->with = with;
  SDL_Thread *t = SDL_CreateThread(asking, "ask", q);
  if (t) SDL_DetachThread(t); else asking(q);
}
void answered(void *data) {   // main.c, for EV_REPLY
  Question *q = data;
  if (q->then) q->then(q->r, q->j, q->with);
  json_free(q->j); free(q->r.body); free(q->method); free(q->path); free(q->json); free(q);
}
