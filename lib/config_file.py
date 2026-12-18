"""Shared synchronization and revision tracking for the app's config.ini."""
import functools
import hashlib
import os
import threading


_lock = threading.RLock()


def synchronized(fn):
    """Serialize read-modify-write operations from all settings controls in this process."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapped


def snapshot(path):
    """Read the bytes and timestamp from the same opened file, including on atomic replacement."""
    with path.open("rb") as handle:
        data = handle.read()
        mtime = os.fstat(handle.fileno()).st_mtime_ns
    return data, f"{mtime}:{hashlib.sha256(data).hexdigest()}"


def cache_stamp(path):
    """Cheap identity for frequent settings reads, including same-timestamp replacements."""
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_ino, stat.st_size
