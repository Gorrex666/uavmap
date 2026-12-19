"""uavmap installed as an app (lib/app_window.py): Chromium's app id, what the page says, the launcher's command."""
import libpath  # noqa: F401  (lib/ on the path)
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_window


class AppWindowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(app_window, "FILE", Path(tmp.name) / "installed_app.json")
        p.start()
        self.addCleanup(p.stop)

    def test_app_id_is_chromiums(self):
        aid = app_window.app_id("http://127.0.0.1:8766")
        self.assertEqual(len(aid), 32)
        self.assertTrue(set(aid) <= set("abcdefghijklmnop"))
        self.assertEqual(aid, app_window.app_id("http://127.0.0.1:8766/"))   # the manifest's id: origin + "/"
        self.assertNotEqual(aid, app_window.app_id("http://127.0.0.1:8767"))
        # sha256("http://127.0.0.1:8766/") begins with these 32 hex digits, written with a-p for 0-f
        import hashlib
        hexa = hashlib.sha256(b"http://127.0.0.1:8766/").hexdigest()[:32]
        self.assertEqual(aid, hexa.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop")))

    def test_installed_then_not(self):
        info = app_window.save(True, "edge", "http://127.0.0.1:8766")
        self.assertEqual(info["browser"], "edge")
        self.assertEqual(app_window.read()["id"], app_window.app_id("http://127.0.0.1:8766"))
        app_window.save(False, "chrome", "http://127.0.0.1:8766")   # Chrome offers it: says nothing about Edge
        self.assertIsNotNone(app_window.read())
        app_window.save(False, "edge", "http://127.0.0.1:8766")
        self.assertIsNone(app_window.read())

    def test_the_browser_from_the_page(self):
        self.assertEqual(app_window.browser_of("Mozilla/5.0 ... Chrome/131.0 Safari/537.36 Edg/131.0"), "edge")
        self.assertEqual(app_window.browser_of("Mozilla/5.0 ... Chrome/131.0 Safari/537.36"), "chrome")

    def test_the_browsers_own_shortcut_is_what_the_launcher_runs(self):
        info = app_window.save(True, "chrome", "http://127.0.0.1:8766")
        exe = Path(app_window.FILE).parent / "chrome_proxy.exe"
        exe.write_text("")
        info.update(exe=str(exe), args=f'--profile-directory="Profile 1" --app-id={info["id"]}')
        app_window.FILE.write_text(json.dumps(info))
        with patch.object(app_window, "WINDOWS", True):
            self.assertEqual(app_window.command(), [str(exe), "--profile-directory=Profile 1", f"--app-id={info['id']}"])

    def test_not_installed_opens_the_browser(self):
        opened = []
        with patch.object(app_window.webbrowser, "open", opened.append):
            self.assertEqual(app_window.show("http://127.0.0.1:8766"), "browser")
        self.assertEqual(opened, ["http://127.0.0.1:8766"])
        self.assertEqual(app_window.fix_shortcuts("http://127.0.0.1:8766"), 0)   # not uavmap.exe: nothing to do


if __name__ == "__main__":
    unittest.main()
