"""The log of the session (lib/session_log.py): written again at each start, terminal text and errors in it."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import session_log


class SessionLogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "logs" / "uavmap.log"
        self.terminal = io.StringIO()
        for p in (patch.object(session_log, "FILE", self.file), patch("sys.stdout", self.terminal), patch("sys.stderr", self.terminal),
                  patch.object(session_log.faulthandler, "enable", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.close)
        session_log.start(["--demo"])

    def close(self):
        if session_log._file:
            session_log._file.close()
        session_log._file = None

    def body(self):   # the lines after the head, without their time
        return [x[13:] for x in self.file.read_text(encoding="utf-8").split("\n\n", 1)[1].splitlines()]

    def test_terminal_text_goes_to_both(self):
        print("\033[1;92mopen http://127.0.0.1:8766\033[0m")
        print("one", "two")
        print("a bug", file=sys.stderr)
        self.assertEqual(self.body(), ["open http://127.0.0.1:8766", "one two", "ERROR a bug"])
        self.assertIn("\033[1;92mopen", self.terminal.getvalue())   # the terminal keeps its colour
        self.assertIn("options: --demo", self.file.read_text())

    def test_log_only(self):
        session_log.note("quiet")
        session_log.error("two\nlines")
        self.assertEqual(self.body(), ["quiet", "ERROR two", "ERROR lines"])
        self.assertEqual(self.terminal.getvalue(), "")

    def test_repeated_lines_are_counted(self):
        for _ in range(5):
            session_log.note("again")
        session_log.note("other")
        session_log.note("other")
        session_log.stop()
        self.assertEqual(self.body(), ["again", "(the line above 4 more times)", "other", "(the line above 1 more time)", "uavmap closed"])

    def test_a_new_session_starts_a_new_file(self):
        print("first session")
        self.close()
        session_log.start()
        print("second session")
        self.assertEqual(self.body(), ["second session"])

    def test_it_stops_growing(self):
        with patch.object(session_log, "MAX_BYTES", 2000):
            for n in range(200):
                print("line", n)
        self.assertLess(self.file.stat().st_size, 2300)
        self.assertIn("The log is full", self.file.read_text())
        self.assertIn("line 199", self.terminal.getvalue())

    def test_threads_do_not_mix_their_lines(self):
        def work(k):
            for n in range(200):
                print("thread", k, "line", n)
        threads = [threading.Thread(target=work, args=(k,)) for k in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(self.body()), sorted(f"thread {k} line {n}" for k in range(4) for n in range(200)))

    def test_a_closed_terminal_stops_nothing(self):
        self.terminal.close()
        print("still here")
        self.assertEqual(self.body(), ["still here"])


class SecondStartTest(unittest.TestCase):
    def test_a_second_uavmap_leaves_the_log_alone(self):
        import os
        import socket
        with tempfile.TemporaryDirectory() as d, socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            log = Path(d) / "logs" / "uavmap.log"
            log.parent.mkdir()
            log.write_text("the first one's")
            r = subprocess.run([sys.executable, str(libpath.ROOT / "app.py"), "--demo", "--fake-obstacles", "--port", str(busy.getsockname()[1])],
                               env={**os.environ, "UAVMAP_DATA": d}, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 1)
            self.assertIn("already", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertEqual(log.read_text(), "the first one's")


if __name__ == "__main__":
    unittest.main()
