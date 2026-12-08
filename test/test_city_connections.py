"""The building database: one connection per thread, closed when the thread ends."""
import gc
import sqlite3
import tempfile
import threading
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
        self.c.conn().execute("SELECT 1")   # a new one opens after close()


if __name__ == "__main__":
    unittest.main()
