"""Earth Engine at start: IPv4 first (a broken IPv6 route hung uavmap, Dec 2026), and a start that
does not answer gives up after a time limit, so the app starts anyway."""
import socket
import sys
import threading
import time
import types
import unittest

import libpath  # noqa: F401
import ee_setup


class FakeEE(types.ModuleType):
    """The ee module: Initialize waits until `go` is set (or fails with `error`)."""

    def __init__(self):
        super().__init__("ee")
        self.go = threading.Event()
        self.error = None
        self.started = 0

    def Initialize(self, project=None):
        self.started += 1
        self.go.wait()
        if self.error:
            raise self.error

    class Number:
        def __init__(self, n):
            pass

        def getInfo(self):
            return 1


class TestStart(unittest.TestCase):
    def setUp(self):
        self.real_ee = sys.modules.get("ee")
        self.ee = sys.modules["ee"] = FakeEE()
        ee_setup._waiting = None

    def tearDown(self):
        self.ee.go.set()   # let a waiting fake start end
        if ee_setup._waiting is not None:
            ee_setup._waiting.join(2)
        ee_setup._waiting = None
        if self.real_ee is None:
            sys.modules.pop("ee", None)
        else:
            sys.modules["ee"] = self.real_ee

    def test_no_answer_gives_up_in_time(self):
        t0 = time.monotonic()
        with self.assertRaises(ee_setup.Problem) as c:
            ee_setup.init("my-real-project-1", timeout=0.3)
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual(c.exception.code, 6)
        self.assertIn("did not answer", str(c.exception))
        self.assertIn("starts anyway", str(c.exception))

    def test_a_hung_start_is_not_started_twice(self):
        with self.assertRaises(ee_setup.Problem):
            ee_setup.init("my-real-project-1", timeout=0.2)
        with self.assertRaises(ee_setup.Problem):   # still hangs: waits for the same one
            ee_setup.init("my-real-project-1", timeout=0.2)
        self.assertEqual(self.ee.started, 1)
        self.ee.go.set()   # the network is back: the next one works
        ee_setup.init("my-real-project-1", timeout=2)
        self.assertEqual(self.ee.started, 2)

    def test_quick_answer_and_errors_as_before(self):
        self.ee.go.set()
        ee_setup.init("my-real-project-1", timeout=2)
        self.ee.error = Exception("Please authorize access to your Earth Engine account")
        with self.assertRaises(ee_setup.Problem) as c:
            ee_setup.init("my-real-project-1", timeout=2)
        self.assertEqual(c.exception.code, 3)
        self.assertIn("Not signed in", str(c.exception))


class TestIPv4First(unittest.TestCase):
    def setUp(self):
        self.real = socket.getaddrinfo

    def tearDown(self):
        socket.getaddrinfo = self.real

    def test_order(self):
        v6a = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0))
        v6b = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::2", 443, 0, 0))
        v4a = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443))
        v4b = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.2", 443))
        answers = {"both": [v6a, v4a, v6b, v4b], "six": [v6b, v6a]}
        socket.getaddrinfo = lambda host, *a, **k: list(answers[host])
        ee_setup.prefer_ipv4()
        ee_setup.prefer_ipv4()   # twice: patched once
        self.assertEqual(socket.getaddrinfo("both", 443), [v4a, v4b, v6a, v6b])
        self.assertEqual(socket.getaddrinfo("six", 443), [v6b, v6a])   # IPv6 only still works
        self.assertEqual(socket.getaddrinfo.__name__, "getaddrinfo")


if __name__ == "__main__":
    unittest.main()
