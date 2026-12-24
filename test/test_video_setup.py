"""The Linux setup of the FPV video card (packaging/linux/2video_setup.sh), in scratch folders: nothing is
installed or downloaded, kp_live is a made-up file."""
import libpath
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import video_feed

SCRIPT = libpath.ROOT / "packaging" / "linux" / "2video_setup.sh"


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "Linux only")
class VideoSetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for d in ("etc", "sys", "net", "home", "data"):
            (self.dir / d).mkdir()
        self.rule = self.dir / "etc/udev/rules.d/70-uavmap-video.rules"
        self.nodriver = self.dir / "etc/modprobe.d/uavmap-video.conf"
        self.kp = self.dir / "home/kepyur/build/desktop/kp_live"

    def run_it(self, *args, **more):
        env = {**os.environ, "HOME": str(self.dir / "home"), "UAVMAP_ETC": str(self.dir / "etc"), "KEPYUR_URL": "/nowhere",
               "UAVMAP_SYS": str(self.dir / "sys"), "UAVMAP_NET": str(self.dir / "net"), "UAVMAP_DATA": str(self.dir / "data")}
        env.pop("KEPYUR_DIR", None)
        env.update(more)
        r = subprocess.run(["sh", str(SCRIPT), *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def kp_live(self, text="#!/bin/sh\n# KP_FRAME_H\n"):
        self.kp.parent.mkdir(parents=True, exist_ok=True)
        self.kp.write_text(text)
        self.kp.chmod(0o755)

    def plug(self, vid="2357", pid="0115", speed="5000"):
        d = self.dir / "sys" / "2-1"
        d.mkdir()
        for f, v in (("idVendor", vid), ("idProduct", pid), ("speed", speed), ("busnum", "2"), ("devnum", "7")):
            (d / f).write_text(v + "\n")
        return d

    def test_set_up_and_undo(self):
        self.kp_live()
        self.assertEqual(self.run_it("ready")[0], 1)
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("Ready.", out)
        rule = self.rule.read_text()
        for vid, pid in video_feed.CARDS:   # the script, its rule and the app know the same cards
            self.assertIn(f'ATTR{{idVendor}}=="{vid}", ATTR{{idProduct}}=="{pid}"', rule)
        self.assertEqual(rule.count("SUBSYSTEM=="), len(video_feed.CARDS))
        self.assertEqual(rule.count('TAG+="uaccess"'), len(video_feed.CARDS))
        self.assertIn("blacklist rtw88_8822bu\n", self.nodriver.read_text())
        self.assertEqual(self.run_it("ready")[0], 0)
        self.assertIn("Already set up.", self.run_it()[1])
        code, out = self.run_it("undo")
        self.assertEqual(code, 0, out)
        self.assertFalse(self.rule.exists() or self.nodriver.exists())
        self.assertTrue(self.kp.exists())

    def test_check_changes_nothing_and_says_what_is_missing(self):
        code, out = self.run_it("check")
        self.assertEqual(code, 1)
        self.assertIn("MISSING  kp_live", out)
        self.assertEqual([p for p in (self.dir / "etc").rglob("*")], [])
        self.plug(speed="480")
        self.kp_live("#!/bin/sh\n")
        out = self.run_it("check")[1]
        self.assertIn("without uavmap's settings", out)
        self.assertIn("card 2357:0115 is plugged in, but you may not use it", out)
        self.assertIn("USB 2 now", out)

    def test_the_wifi_driver_has_the_card(self):
        self.kp_live()
        card = self.plug(pid="012d")
        (card / "2-1:1.0").mkdir()
        (self.dir / "net" / "wlx1").mkdir()
        (self.dir / "net" / "wlx1" / "device").symlink_to(card / "2-1:1.0")
        (self.dir / "net" / "lo").mkdir()
        self.assertIn("in use by the Wi-Fi driver (wlx1)", self.run_it("check")[1])

    def test_only_known_cards(self):
        self.plug(vid="0bda", pid="0115")
        self.assertEqual(self.run_it("plugged")[0], 1)
        shutil.rmtree(self.dir / "sys" / "2-1")
        self.plug(vid="0bda", pid="b812")
        self.assertEqual(self.run_it("plugged")[0], 0)

    def test_a_kepyur_folder_of_yours_is_left_alone(self):
        mine = self.dir / "home/kepyur/notes.txt"
        mine.parent.mkdir()
        mine.write_text("mine")
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("left alone", out)
        self.assertEqual([p.name for p in mine.parent.iterdir()], ["notes.txt"])
        self.assertFalse(self.rule.exists())

    def made(self, text):
        mark = self.dir / "home/kepyur/.made-by-uavmap"
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(text + "\n")

    def test_an_older_kp_live_is_built_again(self):
        """An update brings a newer patch: kp_live made from the older one is not "ready" (1install.sh rebuilds it),
        and the app says so. The script and the app agree on the patch's checksum."""
        self.kp_live()
        self.made("aa1d4ef9c52c40589cb1e29ce98d954dcafedbb0 123 456")
        for f in (self.rule, self.nodriver):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("")
        self.assertEqual(self.run_it("ready")[0], 1)
        code, out = self.run_it("check")
        self.assertEqual(code, 1)
        self.assertIn("OLD      kp_live was built for an older uavmap", out)
        s = {"program": "build/desktop/kp_live", "kepyur_folder": str(self.dir / "home/kepyur")}
        self.assertTrue(video_feed.outdated(s))
        now = subprocess.run(["cksum"], stdin=open(video_feed.PATCH, "rb"), capture_output=True, text=True).stdout.split()
        self.assertEqual(video_feed.cksum(video_feed.PATCH.read_bytes()).split(), now)
        self.made("aa1d4ef9c52c40589cb1e29ce98d954dcafedbb0 " + " ".join(now))
        self.assertEqual(self.run_it("ready")[0], 0)
        self.assertIn("OK       kp_live", self.run_it("check")[1])
        self.assertFalse(video_feed.outdated(s))
        code, out = self.run_it("update")
        self.assertEqual((code, out), (0, ""))
        self.made("not finished")   # a stopped build
        self.assertTrue(video_feed.outdated(s))
        self.assertFalse(video_feed.outdated({**s, "program": "/elsewhere/kp_live"}))   # not the script's kp_live
        (self.dir / "home/kepyur/.made-by-uavmap").unlink()   # a Kepyur folder of yours: not judged
        self.assertFalse(video_feed.outdated(s))
        self.assertEqual(self.run_it("ready")[0], 0)

    def test_the_kepyur_folder_of_config_ini(self):
        """Set up in another folder (KEPYUR_DIR): config.ini says where, and check and update (1install.sh) look there."""
        other = self.dir / "home/other/build/desktop/kp_live"
        other.parent.mkdir(parents=True)
        other.write_text("#!/bin/sh\n# KP_FRAME_H\n")
        other.chmod(0o755)
        code, out = self.run_it("setup", KEPYUR_DIR=str(self.dir / "home/other"))
        self.assertEqual(code, 0, out)
        config = (self.dir / "data/config.ini").read_text(encoding="utf-8")
        self.assertIn(f"kepyur_folder = {self.dir / 'home/other'}", config)
        self.assertIn(f"OK       kp_live: {other}", self.run_it("check")[1])
        (other.parents[2] / ".made-by-uavmap").write_text("aa1d4ef9c52c40589cb1e29ce98d954dcafedbb0 123 456\n")   # made from an older patch
        self.assertIn("OLD      kp_live", self.run_it("check")[1])
        tools = self.dir / "tools"   # made-up ones: nothing is installed or fetched, git stops the build at once
        tools.mkdir()
        for name in ("git", "cmake", "ninja", "g++", "pkg-config", "xxd", "mipsel-linux-gnu-as", "apt-get", "sudo"):
            (tools / name).write_text("#!/bin/sh\n" + ("exit 1\n" if name == "git" else "exit 0\n"))
            (tools / name).chmod(0o755)
        code, out = self.run_it("update", PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
        self.assertEqual(code, 1)
        self.assertIn("building it again", out)
        self.assertIn(f"Downloading Kepyur into {self.dir / 'home/other'}", out)
        self.kp_live()
        code, out = self.run_it("setup", KEPYUR_DIR=str(self.dir / "home/kepyur"))   # back to the usual folder
        self.assertEqual(code, 0, out)
        self.assertIn(f"kepyur_folder = {self.dir / 'home/kepyur'}", (self.dir / "data/config.ini").read_text(encoding="utf-8"))

    def test_wrong_option_shows_the_help(self):
        code, out = self.run_it("--what")
        self.assertEqual(code, 2)
        self.assertIn("2video_setup.sh undo", out)


if __name__ == "__main__":
    unittest.main()
