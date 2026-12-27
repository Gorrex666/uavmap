"""The building database: one connection per thread, closed when the thread ends."""
import libpath  # noqa: F401  (lib/ on the path)
import gc
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import city


def tiny_city(path):
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
        CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
        INSERT INTO meta VALUES ('source', 'test'), ('cell_deg', '0.0025'), ('built', 'today'), ('count', '0');""")
    db.commit()
    db.close()


class ConnectionTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "city.sqlite"
        tiny_city(self.path)
        self.c = city.City(self.path)
        self.addCleanup(self.c.close)

    def ask_from_threads(self, n):
        for _ in range(n):   # one thread each, like the web server's requests
            t = threading.Thread(target=lambda: self.c.conn().execute("SELECT count(*) FROM b").fetchone())
            t.start()
            t.join()
        gc.collect()

    def test_a_finished_thread_leaves_no_open_connection(self):
        self.ask_from_threads(200)
        self.assertLessEqual(self.c.open_connections(), 1)   # only this test's own thread

    def test_a_thread_keeps_its_connection_while_it_runs(self):
        self.assertIs(self.c.conn(), self.c.conn())

    def test_close_releases_every_connection(self):
        held, go = [], threading.Event()

        def worker():
            held.append(self.c.conn())
            go.wait()
        t = threading.Thread(target=worker, daemon=True)
        self.addCleanup(go.set)
        t.start()
        while not held:
            pass
        self.c.conn()
        self.assertEqual(self.c.open_connections(), 2)
        self.c.close()
        self.assertEqual(self.c.open_connections(), 0)
        with self.assertRaises(sqlite3.ProgrammingError):   # closed
            held[0].execute("SELECT 1")
        go.set()
        t.join()
        with self.assertRaises(sqlite3.ProgrammingError):   # its file is being replaced: never opened again
            self.c.conn()
        city.City(self.path).close()   # the app opens a new City on the new file

    def test_closing_while_others_read(self):
        """New building data installed, or an area removed, while the map is drawing: Python itself
        crashed (0.585 and before, about 1 s of this was enough)."""
        db = sqlite3.connect(self.path)
        db.executemany("INSERT INTO b VALUES (?, 1, ?)", ((i, b"x" * 200) for i in range(1, 4001)))
        db.commit()
        db.close()
        now, odd, read, stop = [self.c], [], [0], threading.Event()

        def reader():
            while not stop.is_set():
                try:
                    rows = list(now[0].conn().execute("SELECT id, h, geom FROM b"))
                    read[0] += 1
                    if len(rows) != 4000:
                        odd.append(len(rows))   # never a part of the answer
                except sqlite3.ProgrammingError:
                    pass
        self.addCleanup(stop.set)
        threads = [threading.Thread(target=reader) for _ in range(6)]
        for t in threads:
            t.start()
        start, pause = time.monotonic(), 0.005
        while (took := time.monotonic() - start) < 2 or (not read[0] and took < 30):
            if took >= 2:   # a slow computer: not one whole read fitted between two closings
                pause = min(pause * 2, 1)
            old, now[0] = now[0], city.City(self.path)
            old.close()
            time.sleep(pause)
        stop.set()
        for t in threads:
            t.join()
        now[0].close()
        self.assertEqual(odd, [])
        self.assertGreater(read[0], 0)


if __name__ == "__main__":
    unittest.main()
