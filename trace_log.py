"""Freeze / bug tracing (config.ini [debug] trace).

Writes logs/trace_<date>.jsonl, one JSON object per line:
  src=page    events the page sent (edits, route checks, slow redraws, errors) + its state
  k=request   how long each editing / analysis request to the app took
  k=page_silent   the page stopped reporting for SILENT_S s: frozen tab (or closed without
                  notice). Has the page's last state and what every app thread was doing.
  k=page_back     the page answers again (how long it was gone)
  k=slow_request  a request still running after SLOW_REQ_S s, with where it is stuck
Also: `pkill -USR1 -f app.py` writes every thread's stack to logs/stacks.txt at any moment.
"""
import faulthandler
import json
import signal
import sys
import threading
import time
import traceback
from pathlib import Path

import radio_feed
from paths import DATA

LOG_DIR = DATA / "logs"
MAX_BYTES = 20_000_000      # per day; writing stops above this
SILENT_S = 8                # the page reports every 2 s
SLOW_REQ_S = 15
TIMED = ("/api/mission_edit", "/api/mission_export", "/api/analyze", "/api/los")

_lock = threading.Lock()
_pages = {}                  # page id -> {last, state, silent_since, bye}
_active = {}                 # token -> [path, start, thread id, reported]
_seq = 0
_stack_file = None


def enabled():
    return radio_feed.config().get("trace", False)


def write(rec):
    if not enabled():
        return
    rec.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    line = json.dumps(rec, default=str)
    with _lock:
        try:
            LOG_DIR.mkdir(exist_ok=True)
            f = LOG_DIR / time.strftime("trace_%Y-%m-%d.jsonl")
            if f.exists() and f.stat().st_size > MAX_BYTES:
                return
            with f.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def _stacks(only=None):
    names = {t.ident: t.name for t in threading.enumerate()}
    out = {}
    for tid, frame in sys._current_frames().items():
        if only is not None and tid != only:
            continue
        stack = traceback.format_stack(frame)
        if only is None and not any("uavmap" in s or "/app.py" in s or "analysis" in s
                                    or "mission_" in s or "city" in s for s in stack[-6:]):
            continue          # idle library threads: skip, keeps the log short
        out[names.get(tid, str(tid))] = "".join(stack[-12:])
    return out


def page(body):
    """POST /api/trace from the page: events + its state (also its 'I am alive' beat)."""
    pid = str(body.get("page", ""))[:40]
    events = body.get("events") or []
    state = body.get("state")
    now = time.time()
    with _lock:
        p = _pages.setdefault(pid, {"silent_since": None})
        back = p["silent_since"]
        p.update(last=now, state=state, silent_since=None, bye=bool(body.get("bye")))
    if back:
        write({"src": "server", "k": "page_back", "page": pid, "gone_s": round(now - back + SILENT_S, 1)})
    with _lock:   # a changed state is logged even with no events (a stuck page shows up)
        key = json.dumps({k: v for k, v in (state or {}).items() if k != "uptime_s"}, sort_keys=True)
        changed = key != p.get("logged_state")
        p["logged_state"] = key
    if events or body.get("bye") or changed:
        write({"src": "page", "page": pid, "bye": bool(body.get("bye")), "events": events[:600], "state": state})
    return {"trace": enabled()}


def begin(path):
    global _seq
    if path.split("?")[0] not in TIMED:
        return None
    with _lock:
        _seq += 1
        _active[_seq] = [path, time.time(), threading.get_ident(), False]
        return _seq


def end(tok, note=None):
    if tok is None:
        return
    with _lock:
        path, t0, _, _ = _active.pop(tok, [None, time.time(), 0, 0])
    if path:
        rec = {"src": "server", "k": "request", "path": path, "ms": round(1000 * (time.time() - t0))}
        if note:
            rec["error"] = str(note)[:300]
        write(rec)


def _watch():
    while True:
        time.sleep(2)
        if not enabled():
            continue
        now = time.time()
        silent, slow = [], []
        with _lock:
            for pid, p in _pages.items():
                if p.get("silent_since") is None and not p.get("bye") and now - p.get("last", now) > SILENT_S:
                    p["silent_since"] = now
                    silent.append((pid, p.get("state"), now - p["last"]))
            for tok, a in _active.items():
                if not a[3] and now - a[1] > SLOW_REQ_S:
                    a[3] = True
                    slow.append((a[0], now - a[1], a[2]))
            running = [{"path": a[0], "running_s": round(now - a[1], 1)} for a in _active.values()]
        for pid, state, gap in silent:
            write({"src": "server", "k": "page_silent", "page": pid, "silent_s": round(gap, 1),
                   "page_last_state": state, "app_requests_running": running, "app_threads": _stacks()})
        for path, secs, tid in slow:
            write({"src": "server", "k": "slow_request", "path": path, "running_s": round(secs, 1),
                   "stuck_at": _stacks(only=tid)})


def start():
    global _stack_file
    try:
        LOG_DIR.mkdir(exist_ok=True)
        _stack_file = open(LOG_DIR / "stacks.txt", "a")
        if hasattr(signal, "SIGUSR1"):   # not on Windows
            faulthandler.register(signal.SIGUSR1, file=_stack_file, all_threads=True)
    except (OSError, AttributeError, ValueError):
        pass
    threading.Thread(target=_watch, daemon=True, name="trace-watch").start()
    write({"src": "server", "k": "app_start", "argv": sys.argv[1:]})
