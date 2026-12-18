"""The log of this session: logs/uavmap.log, for looking up errors.

One file, written again from the start each time the app starts. It gets everything the app prints in its
terminal (with the time; what goes to the error output is marked ERROR, like a bug's traceback) and more that the
terminal does not show: requests that failed, errors of the page, what kp_live said before it stopped.
A line that repeats is written once, with how many times. At most MAX_BYTES.

On Linux the folder is logs/ in the app folder; installed on Windows, %LOCALAPPDATA%\\uavmap\\logs.
"""
import faulthandler
import os
import platform
import re
import sys
import threading
import time

from paths import DATA
from version import VERSION

FILE = DATA / "logs" / "uavmap.log"
MAX_BYTES = 5_000_000
COLOUR = re.compile(r"\x1b\[[0-9;]*m")

_lock = threading.Lock()
_file = None
_size = 0
_last, _times = None, 0   # the line written last, and how many times it came again since


def _out(text):
    global _file, _size
    data = text.encode("utf-8", "replace")
    _size += len(data)
    if _size > MAX_BYTES:
        data += b"The log is full: nothing more is written in this session.\n"
    try:
        _file.write(data)
        _file.flush()
    except (OSError, ValueError):
        _file = None   # disk full: the app goes on without it
        return
    if _size > MAX_BYTES:
        _file = None


def _repeats():
    global _times
    if _times:
        n, _times = _times, 0
        _out(f"{'':12} (the line above {n} more time{'s' if n > 1 else ''})\n")


def note(text, mark=""):
    """Into the log only, not the terminal."""
    global _last, _times
    if _file is None:
        return
    now = time.time()
    clock = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
    with _lock:
        for line in COLOUR.sub("", str(text)).splitlines():
            line = (f"{mark} {line}" if mark else line).rstrip()
            if _file is None or not line:
                continue
            if line == _last:
                _times += 1
                continue
            _repeats()
            if _file is None:
                return
            _last = line
            _out(f"{clock} {line}\n")


def error(text):
    note(text, "ERROR")


class _Both:
    """sys.stdout / sys.stderr: to the terminal as before, and whole lines to the log."""

    def __init__(self, stream, mark):
        self._stream, self._mark, self._part = stream, mark, threading.local()

    def write(self, text):
        try:
            if self._stream is not None:
                self._stream.write(text)
        except (OSError, ValueError):
            pass   # the terminal was closed: that must not stop the work that printed
        part = getattr(self._part, "text", "") + text
        lines, _, self._part.text = part.rpartition("\n")
        if lines:
            note(lines, self._mark)
        return len(text)

    def flush(self):
        try:
            if self._stream is not None:
                self._stream.flush()
        except (OSError, ValueError):
            pass

    def isatty(self):
        return self._stream is not None and self._stream.isatty()

    def __getattr__(self, name):   # encoding, fileno...
        return getattr(self._stream, name)


def start(argv=()):
    """A new log. Called once, when it is sure that this is the only uavmap running."""
    global _file, _size, _last, _times
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        _file = open(FILE, "wb", buffering=0)
    except OSError as e:
        print(f"No log ({FILE}): {e.strerror or e}")
        return
    _size, _last, _times = 0, None, 0
    _out(f"uavmap {VERSION}, started {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
         f"{platform.platform()}, {platform.machine()}, {os.cpu_count()} processor threads, "
         f"Python {platform.python_version()} ({'64' if sys.maxsize > 2 ** 32 else '32'} bit)\n"
         f"options: {' '.join(argv) or 'none'}\ndata: {DATA}\n\n")
    if not isinstance(sys.stdout, _Both):
        sys.stdout, sys.stderr = _Both(sys.stdout, ""), _Both(sys.stderr, "ERROR")
    try:   # a crash of Python itself (a library): where every thread was
        faulthandler.enable(_file, all_threads=True)
    except (OSError, RuntimeError, ValueError, AttributeError):
        pass


def stop():
    """The last line: the app was closed as it should (a log without it ended in a crash or a switched-off PC)."""
    note("uavmap closed")
    with _lock:
        if _file is not None:
            _repeats()
