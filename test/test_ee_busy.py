"""Earth Engine "Too many concurrent aggregations" / HTTP 429: shared limit, retries, split chunks."""
import libpath  # noqa: F401  (lib/ on the path)
import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import analysis  # noqa: E402


class Busy(Exception):
    pass


BUSY = Busy("Too many concurrent aggregations.")


class EEBusyTest(unittest.TestCase):
    def setUp(self):
        self.limit = analysis.EELimit()
        patcher = patch.object(analysis, "EE_LIMIT", self.limit)
        patcher.start()
        self.addCleanup(patcher.stop)
        top = patch.object(analysis, "ee_parallel", return_value=4)
        top.start()
        self.addCleanup(top.stop)

    def test_busy_answers_are_tried_again_and_halve_the_limit(self):
        answers = [BUSY, BUSY, "done"]
        waits = []

        def fn():
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        with patch("builtins.print"):
            self.assertEqual(analysis.ee_call(fn, sleep=waits.append), "done")
        self.assertEqual(len(waits), 2)
        self.assertTrue(1.5 <= waits[0] <= 2.5 and 3 <= waits[1] <= 5, waits)   # 2 s, 4 s, +-25%
        self.assertEqual((self.limit.busy, self.limit.cap), (2, 1))               # 4 -> 2 -> 1

    def test_successes_let_it_grow_back(self):
        self.limit.cap = 1
        for _ in range(6):
            analysis.ee_call(lambda: 1)
        self.assertEqual(self.limit.cap, 3)
        for _ in range(30):
            analysis.ee_call(lambda: 1)
        self.assertEqual(self.limit.cap, 4)          # never above ee_parallel

    def test_other_errors_are_not_retried(self):
        calls = []

        def fn():
            calls.append(1)
            raise Busy("Image.reduceRegion: Too many pixels in the region.")
        with self.assertRaises(Busy):
            analysis.ee_call(fn, sleep=lambda s: self.fail("waited"))
        self.assertEqual((len(calls), self.limit.cap), (1, 4))

    def test_it_gives_up_after_the_last_wait(self):
        waits = []

        def fn():
            raise BUSY
        with patch("builtins.print"), self.assertRaises(Busy):
            analysis.ee_call(fn, sleep=waits.append)
        self.assertEqual(len(waits), len(analysis.EE_WAITS))

    def test_never_more_requests_at_once_than_the_limit(self):
        self.limit.cap = 2
        running, peak, lock = [0], [0], threading.Lock()

        def fn():
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.02)
            with lock:
                running[0] -= 1
        threads = [threading.Thread(target=analysis.ee_call, args=(fn,)) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertLessEqual(peak[0], 3)             # 2, growing by one after 3 successes
        self.assertGreaterEqual(peak[0], 2)

    def test_429_only_as_a_status(self):
        busy = ["Too many concurrent aggregations.",
                '<HttpError 429 when requesting https://x/value:compute returned "Too many concurrent aggregations.">',
                "HttpError 429 when requesting x returned \"Quota exceeded for quota metric\""]
        not_busy = ['<HttpError 403 when requesting https://x/projects/my-project-4291/value:compute returned "Permission denied">',
                    "Image.load: Asset projects/sat-io/open-datasets/FABDEM429 not found",
                    "Computation timed out.",
                    # a daily limit: waiting minutes does not help
                    "<HttpError 429 when requesting x returned \"Your usage exceeded the custom quota for "
                    "'earthengine.googleapis.com/daily_eecu_usage_time', which can be adjusted by your "
                    "administrator\">"]
        for text in busy:
            self.assertTrue(analysis.ee_busy(Exception(text)), text)
        for text in not_busy:
            self.assertFalse(analysis.ee_busy(Exception(text)), text)

        class HttpError(Exception):
            resp = type("R", (), {"status": 429})()
        self.assertTrue(analysis.ee_busy(HttpError("no words")))
        self.assertFalse(analysis.ee_busy(HttpError("Quota exceeded: EECU-time per day")))
        import ee_setup
        self.assertIn("daily Earth Engine limit", ee_setup.explain(Exception(not_busy[-1]), "p1"))

    def test_a_chunk_that_stays_busy_is_split(self):
        asked = []

        def ask(chunk):
            asked.append(len(chunk))
            if len(chunk) > 50:
                raise BUSY
            return {"j": [j for j, _ in chunk], "g": [None] * len(chunk)}

        def call(fn):   # ee_call without the waits: busy at once
            return fn()
        chunk = [(j, 100.0) for j in range(200)]
        out = analysis.ask_split(ask, chunk, call)
        self.assertEqual(out["j"], list(range(200)))   # every ray once, in order
        self.assertEqual(asked, [200, 100, 50, 50, 100, 50, 50])
        with self.assertRaises(Busy):                   # never below MIN_EE_CHUNK rays
            analysis.ask_split(lambda c: (_ for _ in ()).throw(BUSY), chunk[:40], call)


if __name__ == "__main__":
    unittest.main()
