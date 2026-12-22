"""Shared synchronization and revision tracking for the app's config.ini."""
import functools
import hashlib
import os
import re
import threading


_lock = threading.RLock()


def synchronized(fn):
    """Serialize read-modify-write operations from all settings controls in this process."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapped


def read_text(path, errors="surrogateescape"):
    """The text of config.ini. UTF-8, also with the mark in front that some editors write (Notepad of Windows 7 and
    8: configparser would not take a single setting of it). Other bytes stay as they are, for writing it again;
    errors="replace" where the values are only read (they may be printed)."""
    return path.read_text(encoding="utf-8-sig", errors=errors)


def write_text(path, text):
    """In one step: a power cut leaves the old file or the new one."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", errors="surrogateescape")
    tmp.replace(path)


def with_option(text, section, key, value):
    """text with `key = value` in [section]; the other lines stay. An option is found as configparser finds it
    (`Key: value` too): a second line for the same one would make the whole file unreadable."""
    lines = text.rstrip("\n").split("\n") if text.strip() else []
    header = [re.match(r"\[(.+)\]", line.strip()) for line in lines]
    new = f"{key} = {value}".rstrip()
    start = next((i for i, m in enumerate(header) if m and m.group(1) == section), None)
    if start is None:
        return "\n".join([*lines, *([""] if lines else []), f"[{section}]", new]) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if header[i]), len(lines))
    at = next((i for i in range(start + 1, end) if re.match(rf"\s*{re.escape(key)}\s*[=:]", lines[i], re.I)), None)
    if at is None:
        lines.insert(start + 1, new)
    else:
        lines[at] = new
    return "\n".join(lines) + "\n"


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
