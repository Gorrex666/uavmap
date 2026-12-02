"""Optional CSV timing for the ADS-B overlay."""
import csv
import logging
import math
import threading
import time
from datetime import datetime, timezone

from paths import DATA

DEFAULTS = {
    "diagnostic_logging": "off",
    "diagnostic_directory": "logs/adsb",
    "diagnostic_flush_ms": "1000",
    "diagnostic_max_size_mb": "20",
    "diagnostic_keep_files": "10",
}

def config_number(value, fallback, minimum):
    try:
        value = float(value)
        if math.isfinite(value):
            return max(minimum, value)
    except (TypeError, ValueError):
        pass
    return max(minimum, float(fallback))


class Diagnostics:
    FIELDS = (
        "utc_time", "unix_time_ms", "monotonic_ms", "event", "source",
        "duration_ms", "position_age_ms", "status",
    )

    def __init__(self):
        self.lock = threading.Lock()
        self.file = None
        self.directory = None
        self.writer = None
        self.last_flush = 0
        self.failed = False

    def _open(self, directory, keep):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        self.file = (directory / f"adsb_diagnostics_{stamp}.csv").open(
            "x", newline="", encoding="utf-8"
        )
        self.directory = directory
        self.writer = csv.writer(self.file)
        self.writer.writerow(self.FIELDS)
        self.file.flush()
        self.last_flush = time.monotonic()
        for old in sorted(directory.glob("adsb_diagnostics_*.csv"), reverse=True)[keep:]:
            old.unlink(missing_ok=True)

    def record(self, settings, event, *, source="simulation", duration_ms=None, position_age_ms=None,
               status="", active=True):
        def limit(key, minimum):
            return config_number(settings.get(key), DEFAULTS[key], minimum)

        with self.lock:
            try:
                if not active or settings.get("diagnostic_logging", "off").lower() not in (
                    "yes", "on", "true", "1"
                ):
                    self._close()
                    return
                directory = DATA / settings.get("diagnostic_directory", DEFAULTS["diagnostic_directory"])
                maximum_mb = limit("diagnostic_max_size_mb", 1)
                if self.directory != directory or self.file.tell() >= maximum_mb * 1024**2:
                    self._close()
                    self._open(directory, int(limit("diagnostic_keep_files", 1)))
                now = time.monotonic()
                self.writer.writerow((
                    datetime.now(timezone.utc).isoformat(), time.time_ns() // 1_000_000,
                    round(now * 1000, 3), event, source, duration_ms,
                    position_age_ms, status,
                ))
                if (now - self.last_flush) * 1000 >= limit("diagnostic_flush_ms", 0):
                    self.file.flush()
                    self.last_flush = now
                self.failed = False
            except (OSError, ValueError) as error:
                if not self.failed:
                    logging.getLogger(__name__).warning("ADS-B diagnostic write failed: %s", error)
                self.failed = True
                self._close()

    def _close(self):
        if self.file is not None:
            try:
                self.file.close()
            except OSError as error:
                logging.getLogger(__name__).warning("ADS-B diagnostic close failed: %s", error)
        self.file = self.writer = self.directory = None

    def close(self):
        with self.lock:
            self._close()


diagnostics = Diagnostics()
