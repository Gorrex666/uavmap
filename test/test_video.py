"""FPV video for the telemetry panel (video_feed.py): config.ini [video] -> kp_live's options, and the
pictures from a made-up kp_live (test/fake_video.py) to the page."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config_layout   # noqa: E402
import los_settings   # noqa: E402
import video_feed   # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_video.py"
KP = str(Path("/k") / "build/desktop/kp_live")   # \\k\\build\\... on Windows


def values(**more):
    v, _ = los_settings.parse(config_layout.render())
    s = {k: v["video", k] for (sec, k) in los_settings.RANGES if sec == "video"}
    s.update(more)
    return s


def folder(test):
    """A folder for one test, removed when the threads that read kp_live are done: they have its log open a moment
    longer than kp_live runs, and Windows removes no open file (a release build stopped at it)."""
    tmp = tempfile.TemporaryDirectory()

    def remove():
        for t in threading.enumerate():
            if t.name.startswith("kp_live"):
                t.join(10)
        tmp.cleanup()
    test.addCleanup(remove)
    return tmp.name


class VideoSettingsTest(unittest.TestCase):
    def setUp(self):   # the same on every system (Windows adds .exe and KP_RAW_IO: test_windows_finds_the_exe)
        p = patch.object(video_feed, "WINDOWS", False)
        p.start()
        self.addCleanup(p.stop)

    def test_defaults_give_the_command_that_worked_by_hand(self):
        argv, env, folder = video_feed.command(values(kepyur_folder="/k"))
        self.assertEqual(argv, [KP, "--watch", "5865", "--kind", "analog", "--frames"])
        self.assertEqual(folder, Path("/k"))
        self.assertEqual(env["KP_FRAME_H"], "576")
        self.assertEqual((env["KP_EVERY"], env["KP_GREY"], env["KP_RATE"]), ("2", "1", "3"))
        for k in ("KP_LITE", "KP_COMB"):
            self.assertNotIn(k, env)
        self.assertNotIn("KP_RATE", video_feed.command(values(quality="full"))[1])
        self.assertNotIn("KP_GREY", video_feed.command(values(colour=True))[1])

    def test_each_setting_reaches_kp_live(self):
        argv, env, _ = video_feed.command(values(
            kepyur_folder="/k", colour=False, quality="low", comb_filter=True, light_decoder=True,
            dc_repair=False, antennas=2.0, picture_every=1.0, picture_size="720x484", channel_mhz=5740.0,
            extra_options="--gain 15"))
        self.assertEqual(argv, [KP, "--watch", "5740", "--kind", "analog",
                                "--antennas", "2", "--no-undc", "--gain", "15", "--frames"])
        self.assertEqual((env["KP_GREY"], env["KP_RATE"], env["KP_LITE"], env["KP_COMB"], env["KP_FRAME_H"]),
                         ("1", "3", "1", "1", "484"))
        self.assertNotIn("KP_EVERY", env)
        self.assertEqual(video_feed.command(values(quality="lowest"))[1]["KP_RATE"], "4")
        self.assertEqual(video_feed.command(values(quality="max"))[1]["KP_RATE"], "1")

    def test_sound_is_off_and_only_asked_for_where_it_can_be(self):
        self.assertNotIn("KP_SOUND", video_feed.command(values(quality="full"))[1])
        for quality, there in (("max", True), ("full", True), ("low", False), ("lowest", False)):
            env = video_feed.command(values(sound=True, quality=quality))[1]
            self.assertEqual("KP_SOUND" in env, there, quality)

    def test_only_the_sound(self):
        """Quality = Sound only: no pictures asked for, at 20 MS/s, whatever the other settings say."""
        argv, env, _ = video_feed.command(values(quality="sound"))
        self.assertNotIn("--frames", argv)
        self.assertEqual((env["KP_SOUND"], env["KP_SOUND_ONLY"]), ("1", "1"))
        self.assertNotIn("KP_USB_NAP", env)   # kp_live sets its own for it
        self.assertNotIn("KP_RATE", env)
        for quality in ("max", "full", "low", "lowest"):
            argv, env, _ = video_feed.command(values(sound=True, quality=quality))
            self.assertIn("--frames", argv)
            self.assertNotIn("KP_SOUND_ONLY", env)

    def test_what_is_said_of_the_sound(self):
        with tempfile.TemporaryDirectory() as d:
            new, old, none = Path(d) / "new", Path(d) / "old", Path(d) / "none"
            new.write_bytes(b"..KP_SOUND..")
            old.write_bytes(b"..KP_SMALL..")
            on = values(sound=True, quality="full")
            say = video_feed.sound_note
            self.assertIsNone(say(values(quality="full"), new, {"sound": {"mhz": [6.5]}, "speaker": ""}))
            self.assertIn("20 or 40", say(values(sound=True), new))   # the default quality is 10 MS/s
            self.assertIn("too old", say(on, old))
            self.assertIsNone(say(on, none))   # no kp_live at all: said elsewhere
            self.assertIsNone(say(on, new))
            self.assertIsNone(say(on, new, {"sound": None, "speaker": ""}))
            self.assertEqual(say(on, new, {"sound": {"mhz": [6.5]}, "speaker": ""}), "Sound: 6.5 MHz")
            self.assertEqual(say(on, new, {"sound": {"mhz": [6.5, 6]}, "speaker": ""}), "Sound: 6.5 + 6.0 MHz")
            self.assertIn("none", say(on, new, {"sound": {"mhz": []}, "speaker": ""}))
            self.assertEqual(say(on, new, {"sound": {"mhz": [6.5]}, "speaker": "no sound device"}), "Sound: no sound device")

    def test_too_slow_for_the_video(self):
        """kp_live leaves pictures out to stay on time: one line, not again for some minutes; now and then is no matter."""
        def lines(counts):
            slow = video_feed.SlowLine()
            return [now for now, n in enumerate(counts) if slow.next({"watch": {"left_out": n}}, now)]
        self.assertEqual(lines(n // 5 for n in range(60)), [])
        self.assertEqual(lines(range(0, 60, 2)), [5])
        self.assertEqual(lines(range(0, 2 * video_feed.SAME_S)), [10, 10 + video_feed.SAME_S])
        self.assertIsNone(video_feed.SlowLine().next({"watch": None}, 0))

    def test_the_sound_in_the_terminal(self):
        with tempfile.TemporaryDirectory() as d:
            prog = Path(d) / "kp_live"
            prog.write_bytes(b"KP_SOUND")

            def st(*mhz, locked=True, speaker="", ms=None):
                return {"watch": {"locked": locked}, "sound": {"mhz": list(mhz)}, "speaker": speaker, "speaker_ms": ms}

            def lines(statuses, **more):
                sound = video_feed.SoundLine(values(program=str(prog), **{"sound": True, "quality": "full", **more}))
                return [x for x in map(sound.next, statuses) if x]
            none, on = video_feed.NO_SOUND, "Sound: 6.5 MHz"
            self.assertEqual(lines([st()] * 3 + [st(6.5)] * 60), [on])   # once, and not "none" while it looks for it
            self.assertEqual(lines([st()] * 30), [none])
            self.assertEqual(lines([st(6.5)] * 5 + [st()] * 3 + [st(6.5)] * 5), [on])   # gone for a moment
            self.assertEqual(lines([st(6.5)] * 5 + [st()] * 30 + [st(6.5)] * 5), [on, none, on])
            self.assertEqual(lines([st(locked=False)] * 30), [])   # no picture: the transmitter is off or too far
            self.assertEqual(lines([st(locked=False, speaker="no sound device")] * 5), ["Sound: no sound device"])
            only = {"quality": "sound", "sound": False}   # nobody looks for a picture: said without one
            self.assertEqual(lines([st(locked=False)] * 3 + [st(6.5, locked=False)] * 9, **only), [on])
            self.assertEqual(lines([st(locked=False)] * 30, **only), [none])
            # how late it is, once that is known; not said again when it changes, nor with a picture
            self.assertEqual(lines([st(6.5, ms=-1)] * 3 + [st(6.5, ms=16)] * 3 + [st(6.5, ms=40)] * 9, **only), [on + ", 16 ms late"])
            self.assertEqual(lines([st(6.5, ms=-1)] * 30, **only), [on])
            self.assertEqual(lines([st(6.5, ms=100)] * 9), [on])
            self.assertEqual(lines([st()] * 5, quality="low"), ["Sound needs Quality 20 or 40 MS/s"])
            self.assertEqual(lines([{"sound": None}, {}, {"watch": None}] * 9), [])
            prog.write_bytes(b"KP_SMALL!")
            self.assertEqual(lines([{}] * 5), ["Sound: this kp_live is too old for it"])

            # the settings window: the same line, with how late the sound is now; nothing while there is no picture
            prog.write_bytes(b"KP_SOUND")

            def window(statuses, **more):
                sound, out = video_feed.SoundLine(values(program=str(prog), **{"sound": True, "quality": "full", **more})), []
                for x in statuses:
                    sound.next(x)
                    if out[-1:] != [sound.now]:
                        out.append(sound.now)
                return out
            self.assertEqual(window([st(6.5, ms=16)] * 3 + [st(6.5, ms=19)] * 3, **only), [None, on + ", 16 ms late", on + ", 19 ms late"])
            self.assertEqual(window([st(6.5, ms=95)] * 3 + [st(6.5, ms=95, locked=False)] * 3 + [st(6.5, ms=-1)] * 3), [None, on + ", 95 ms late", None, on])
            self.assertEqual(window([st(6.5, ms=16)] * 3 + [st(ms=16)] * 12 + [st(6.5, ms=16)], **only), [None, on + ", 16 ms late", on, none])
            self.assertEqual(window([st(6.5, ms=16, speaker="no sound device")] * 3, **only), [None, "Sound: no sound device"])
            self.assertEqual(window([st(6.5, ms=16)] * 3, sound=False), [None])
            self.assertIsNone(video_feed.Video().status()["sound"])

            # the card's stream begins again and again: that, not "the transmitter sends none"
            def lost(n, *mhz):
                return {**st(*mhz, ms=20), "restarts": n}
            fine, bad = [lost(1, 6.5)] * 5, [lost(n, *mhz) for n, mhz in enumerate([(6.5,), (), (), (6.5,), ()] * 3, 1)]
            self.assertEqual(lines(fine + bad + [lost(15, 6.5)] * 12, **only), [on + ", 20 ms late", video_feed.LOST, on + ", 20 ms late"])
            self.assertEqual(lines([lost(1, 6.5)] * 5 + [lost(2, 6.5)] * 20, **only), [on + ", 20 ms late"])   # once is no matter

    def test_kp_settings_of_the_app_terminal_are_not_passed_on(self):
        with patch.dict(os.environ, {"KP_LITE": "1"}):
            env = video_feed.command(values())[1]
        self.assertNotIn("KP_LITE", env)

    def test_bad_values_are_warned_about_and_defaulted(self):
        text = config_layout.render().replace("quality = low", "quality = best")
        v, warnings = los_settings.parse(text)
        self.assertEqual(v["video", "quality"], "low")
        self.assertTrue(any("[video] quality" in w for w in warnings))

    def test_size(self):
        self.assertEqual(video_feed.size_of("720x576"), (720, 576))
        self.assertEqual(video_feed.size_of(" 960 X 720 "), (960, 720))
        self.assertIsNone(video_feed.size_of("720"))

    def test_button_only_when_kp_live_is_there(self):
        self.assertFalse(video_feed.available(values(kepyur_folder="/nowhere")))
        self.assertTrue(video_feed.available(values(enabled="yes", kepyur_folder="/nowhere")))
        self.assertTrue(video_feed.available(values(program=str(FAKE))))
        self.assertFalse(video_feed.available(values(enabled="no", program=str(FAKE))))


class VideoSettingsSaveTest(unittest.TestCase):
    """The settings popup: values checked, then written into config.ini [video]."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "config.ini"
        self.file.write_text(config_layout.render(), encoding="utf-8")
        for p in (patch.object(los_settings, "CONFIG_FILE", self.file),
                  patch.dict(los_settings._cache, {"mtime": None})):
            p.start()
            self.addCleanup(p.stop)

    def test_saves_each_kind(self):
        video_feed.save_settings({"channel_mhz": 5740, "colour": True, "quality": "full", "antennas": 2,
                                  "picture_size": "720x484", "extra_options": "--gain 15"})
        text = self.file.read_text(encoding="utf-8")
        for line in ("channel_mhz = 5740", "colour = yes", "quality = full", "antennas = 2",
                     "picture_size = 720x484", "extra_options = --gain 15"):
            self.assertIn("\n" + line + "\n", text)
        s = video_feed.settings()
        self.assertEqual((s["channel_mhz"], s["colour"], s["quality"]), (5740, True, "full"))
        self.assertEqual(los_settings.get()[1], [])

    def test_a_wrong_value_writes_nothing(self):
        before = self.file.read_text(encoding="utf-8")
        for bad in ({"channel_mhz": 99999}, {"colour": "yes"}, {"quality": "best"}, {"picture_size": "720"},
                    {"program": "a\nb"}, {"kind": "x # y"}, {"extra_options": "'"}, {"nope": 1},
                    {"channel_mhz": 5740, "max_fps": 0}):
            with self.assertRaises(ValueError, msg=bad):
                video_feed.save_settings(bad)
        self.assertEqual(self.file.read_text(encoding="utf-8"), before)

    def test_windows_finds_the_exe(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "kp_live.exe").write_bytes(b"")
            with patch.object(video_feed, "WINDOWS", True):
                self.assertEqual(video_feed.program(values(kepyur_folder=d, program="kp_live")).name, "kp_live.exe")
                (Path(d) / "kp_live-avx2.exe").write_bytes(b"")
                self.assertEqual(video_feed.program(values(kepyur_folder=d, program="kp_live")).name, "kp_live-avx2.exe")
                with patch.object(video_feed, "NO_AVX2", True):   # it exited with code 3 once
                    self.assertEqual(video_feed.program(values(kepyur_folder=d, program="kp_live")).name, "kp_live.exe")
                    (Path(d) / "kp_live.exe").unlink()   # none: not the AVX2 one again (started again and again)
                    with patch.object(video_feed, "BUNDLED", Path(d) / "none"):
                        p = video_feed.program(values(kepyur_folder=d, program="kp_live-avx2.exe"))
                    self.assertEqual((p.name, p.is_file()), ("kp_live.exe", False))
                    (Path(d) / "kp_live.exe").write_bytes(b"")
                self.assertEqual(video_feed.command(values(raw_io=True))[1].get("KP_RAW_IO"), "1")
            with patch.object(video_feed, "WINDOWS", False):   # Windows only
                self.assertNotIn("KP_RAW_IO", video_feed.command(values(raw_io=True))[1])
            with patch.object(video_feed, "WINDOWS", False):
                self.assertEqual(video_feed.program(values(kepyur_folder=d, program="kp_live")).name, "kp_live")

    def test_the_cause_is_short_and_says_what_to_do(self):
        start = "uavmap: KP_FRAME_H=576 kp_live --watch 5865\n[kepyur I] radio: opening adapter (bus scan)\n"
        busy = start + "open failed: permission denied opening the adapter (udev rule missing?)"
        with patch.object(video_feed, "WINDOWS", True):
            self.assertIn("Zadig", video_feed.cause(busy, 1))
        with patch.object(video_feed, "WINDOWS", False):
            self.assertIn("2video_setup.sh", video_feed.cause(busy, 1))
            self.assertEqual(video_feed.cause(start + "open failed: adapter not found", 1), "Wi-Fi card not found. Is it plugged in?")
            self.assertEqual(video_feed.cause(start + "open failed: claim failed (adapter busy?)", 1), "another program has the card")
            self.assertEqual(video_feed.cause(start + "open failed: something new " + "x" * 300, 7),
                             "something new " + "x" * 86 + " (kp_live, exit code 7)")   # any other: its last words, cut
            self.assertIn("exit code 139", video_feed.cause("", 139))

    def test_the_installer_brings_kp_live(self):
        kp = Path(__file__).resolve().parent.parent / "packaging" / "windows" / "kepyur"
        for f in ("kp_live-avx2.exe", "kp_live.exe", "COPYING.kepyur.txt", "kepyur-windows.patch"):
            self.assertTrue((kp / f).is_file(), f)
        self.assertEqual((kp / "kp_live.exe").read_bytes()[:2], b"MZ")
        for f in ("kp_live-avx2.exe", "kp_live.exe"):
            for setting in (b"KP_SMALL", b"KP_SOUND"):
                self.assertTrue(video_feed.knows(kp / f, setting), f"{f}: {setting}")
        # built from the patches as they are (a patch changed, the programs not built again: the release would not
        # have the change on Windows). Lines with Windows' ends are the same file.
        built = dict(line.split(None, 1) for line in (kp / "built-from.txt").read_text().splitlines() if line.strip() and line[0] != "#")
        for f in ("kepyur-windows.patch", "libusb-raw-io.patch"):
            self.assertEqual(built.get(f), video_feed.cksum((kp / f).read_bytes().replace(b"\r\n", b"\n")),
                             f"{f} changed: build kp_live-avx2.exe and kp_live.exe again (README.txt there)")

    def test_windows_looks_in_the_usual_places(self):
        with tempfile.TemporaryDirectory() as home, patch.object(video_feed, "WINDOWS", True), \
                patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), \
                patch.object(video_feed, "BUNDLED", Path(home) / "app" / "kepyur"):
            got = lambda **v: video_feed.program(values(**v))
            app = Path(home) / "app" / "kepyur"
            self.assertEqual(got(), Path(home) / "kepyur" / "build" / "desktop" / "kp_live.exe")   # nothing anywhere
            dl = Path(home) / "Downloads" / "kepyur"   # not looked at (the user's choice)
            dl.mkdir(parents=True)
            (dl / "kp_live.exe").write_bytes(b"")
            self.assertEqual(got(), Path(home) / "kepyur" / "build" / "desktop" / "kp_live.exe")
            app.mkdir(parents=True)
            (app / "kp_live.exe").write_bytes(b"")
            self.assertEqual(got(), app / "kp_live.exe")   # the installer's, with the default settings
            (app / "kp_live-avx2.exe").write_bytes(b"")
            self.assertEqual(got(), app / "kp_live-avx2.exe")
            with patch.object(video_feed, "NO_AVX2", True):
                self.assertEqual(got(), app / "kp_live.exe")
                self.assertEqual(got(program=str(dl / "kp_live-avx2.exe")), dl / "kp_live.exe")   # chosen by hand
            self.assertEqual(got(program=str(dl / "kp_live.exe")), dl / "kp_live.exe")
            own = Path(home) / "mine"
            own.mkdir()
            (own / "kp_live.exe").write_bytes(b"")
            self.assertEqual(got(kepyur_folder=str(own)), own / "kp_live.exe")   # the Kepyur folder first
            self.assertEqual(got(kepyur_folder=str(own), program="kp_live.exe"), own / "kp_live.exe")


class VideoStreamTest(unittest.TestCase):
    def test_stop_kills_a_kp_live_that_does_not_end(self):
        tmp = folder(self)
        prog = Path(tmp) / "stubborn.py"   # ignores the polite stop, as a kp_live busy with the card may
        prog.write_text("import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                        "sys.stdout.write('x'); sys.stdout.flush()\nwhile True: time.sleep(0.1)\n")
        s = values(program=str(prog), kepyur_folder=tmp, picture_size="64x48", switch_usb3=False)
        with patch.object(video_feed, "settings", lambda: s), \
                patch.object(video_feed, "LOG", Path(tmp) / "kp_live.log"):
            v = video_feed.Video()
            v.start()
            time.sleep(0.8)
            proc = v.proc
            self.assertIsNotNone(proc)
            t = time.monotonic()
            v.stop(wait=True)
            self.assertIsNotNone(proc.poll())   # gone, not left running
            self.assertLess(time.monotonic() - t, 5)

    def run_fake(self, **more):
        tmp = folder(self)
        s = values(program=str(FAKE), kepyur_folder=tmp, picture_size="64x48", switch_usb3=False)
        s.update(page_size="full")
        s.update(more)
        for p in (patch.object(video_feed, "settings", lambda: s),
                  patch.object(video_feed, "LOG", Path(tmp) / "kp_live.log")):
            p.start()
            self.addCleanup(p.stop)
        v = video_feed.Video()
        self.addCleanup(v.stop)
        v.start()
        v.watch()   # a page reads the pictures
        self.assertIsNone(v.error)
        return v

    def frames(self, v, n=3):
        got, seen = [], 0
        end = time.monotonic() + 10
        while len(got) < n and time.monotonic() < end:
            f = v.next_frame(seen)
            if f:
                seen = f[0]
                got.append(f)
        self.assertEqual(len(got), n)
        return got

    def test_colour_pictures(self):
        v = self.run_fake(colour=True)
        for number, head, pixels in self.frames(v):
            magic, w, h, bpp, _, _, num = video_feed.HEADER.unpack(head)
            self.assertEqual(len(head), 16)
            self.assertEqual((magic, w, h, bpp, num), (b"UMV1", 64, 48, 4, number))
            self.assertEqual(len(pixels), 64 * 48 * 4)
            self.assertEqual(pixels[-4:], bytes((90, 80, 60, 0)))   # ground, bottom right
        self.assertTrue(v.status()["running"])

    def test_black_and_white_sends_one_byte_a_pixel(self):
        v = self.run_fake(colour=False)   # the default
        _, head, pixels = self.frames(v, 1)[0]
        self.assertEqual(struct.unpack_from("<B", head, 8)[0], 1)
        self.assertEqual(len(pixels), 64 * 48)
        self.assertEqual(pixels[-1], 80)

    def test_runs_until_stopped_by_hand(self):
        v = self.run_fake(colour=True)
        self.frames(v, 1)
        proc = v.proc
        v.unwatch()   # no page reading: it goes on, pictures are only taken off the pipe
        time.sleep(0.5)
        self.assertIs(v.proc, proc)
        v.start()   # a second start does nothing
        self.assertIs(v.proc, proc)
        v.stop()
        self.assertIsNone(v.proc)
        proc.wait(5)
        status = v.status()
        self.assertFalse(status["running"])
        self.assertIsNone(status["error"])   # stopped by hand: not an error
        self.assertIsNone(v.next_frame(0, timeout=0.2))

    def test_only_the_sound(self):
        with patch("sys.stdout", io.StringIO()) as out:
            v = self.run_fake(quality="sound")
            self.assertTrue(v.status()["sound_only"])   # at once: the page does not wait for pictures
            end = time.monotonic() + 10
            while "Sound:" not in out.getvalue() and time.monotonic() < end:
                time.sleep(0.05)
        s = v.status()
        self.assertEqual((s["running"], s["starting"], s["sound_only"]), (True, False, True))
        self.assertIsNone(v.next_frame(0, timeout=0.2))
        self.assertEqual(out.getvalue().splitlines(), ["Video receiver on, 5865 MHz, only the sound", "Sound: 6.5 MHz, 16 ms late"])
        self.assertEqual(s["sound"], "Sound: 6.5 MHz, 16 ms late")
        v.stop()
        self.assertFalse(v.status()["sound_only"])
        self.assertIsNone(v.status()["sound"])

    def test_only_the_sound_with_an_older_kp_live(self):
        """It would work out the pictures all the same, and nobody would read them."""
        old = Path(folder(self)) / "kp_live.py"
        old.write_text("KP_SOUND = KP_SMALL = 1")
        with patch("sys.stdout", io.StringIO()), patch.object(video_feed, "settings", lambda: values(program=str(old), quality="sound")):
            v = video_feed.Video()
            v.start()
            self.assertFalse(v.status()["running"])
        self.assertIn("too old", v.error)

    def test_half_size(self):
        v = self.run_fake(colour=False, page_size="half")
        _, head, pixels = self.frames(v, 1)[0]
        self.assertEqual(video_feed.HEADER.unpack(head)[1:4], (32, 24, 1))
        self.assertEqual(len(pixels), 32 * 24)

    def test_a_kp_live_that_sends_the_page_s_dots_only(self):
        # one built since 0.602 (KP_SMALL, KP_BYTES), one from before: the page gets the same pictures
        for colour, size in ((False, "half"), (True, "half"), (False, "full"), (True, "full")):
            got = []
            for small in (True, False):
                with patch.object(video_feed, "makes_small", lambda prog: small):
                    v = self.run_fake(colour=colour, page_size=size)
                    shape = {}
                    for _, head, pixels in self.frames(v, 4):
                        w, h, n = video_feed.HEADER.unpack(head)[1:4]
                        self.assertEqual(len(pixels), w * h * n)
                        shape = (w, h, n)
                        rows = {bytes(pixels[y * w * n:(y + 1) * w * n]) for y in range(h)}
                    got.append((shape, rows))   # the rows there are (the picture moves)
                    v.stop(wait=True)
            self.assertEqual(got[0][0], got[1][0], (colour, size))
            self.assertEqual(got[0][1], got[1][1], (colour, size))

    def test_what_an_older_kp_live_is_asked(self):
        with tempfile.TemporaryDirectory() as d:
            prog = Path(d) / "kp_live"
            for text, small in ((b"\x7fELF KP_FRAME_H", False), (b"\x7fELF KP_FRAME_H KP_SMALL KP_BYTES!", True)):
                prog.write_bytes(text)
                env = video_feed.command(values(program=str(prog)))[1]
                self.assertEqual(("KP_SMALL" in env, "KP_BYTES" in env), (small, small))
                self.assertEqual(env["KP_GROUP"], "4")
                self.assertEqual((env.get("KP_USB_NAP"), env.get("KP_USB_DIRECT")), (None, None) if video_feed.WINDOWS else ("1500", "1"))
                full = video_feed.command(values(program=str(prog), quality="full"))[1]   # (1500 lost data at 20 MS/s)
                self.assertEqual(full.get("KP_USB_NAP"), None if video_feed.WINDOWS else "500")
            env = video_feed.command(values(program=str(prog), colour=True, page_size="full"))[1]
            self.assertFalse("KP_SMALL" in env or "KP_BYTES" in env)
            env = video_feed.command(values(program=str(prog), colour=True))[1]
            self.assertTrue("KP_SMALL" in env and "KP_BYTES" not in env)

    def test_shrink(self):
        import numpy as np
        a = np.random.default_rng(1).integers(0, 255, (7, 5, 4), np.uint8)   # odd sizes too
        buf = bytearray(a.tobytes())
        self.assertEqual(video_feed.shrink(buf, 5, 7, True, False), a[:, :, 0].tobytes())
        self.assertEqual(video_feed.shrink(buf, 5, 7, False, False), a.tobytes())
        self.assertEqual(video_feed.shrink(buf, 5, 7, True, True), a[::2, ::2, 0].tobytes())
        self.assertEqual(video_feed.shrink(buf, 5, 7, False, True), a[::2, ::2].tobytes())

    def test_missing_program_says_so(self):
        s = values(kepyur_folder="/nowhere", enabled="yes")
        with patch.object(video_feed, "settings", lambda: s):
            v = video_feed.Video()
            v.start()
            self.assertIn("kp_live not found", v.status()["error"])


class PaceTest(unittest.TestCase):
    """Which pictures a page gets with a limit (max_fps): as many as it allows, and never one that waited."""
    def taken(self, camera, limit, seconds=60, uneven=0.004):
        pace, n = video_feed.Pace(limit), int(camera * seconds)
        return sum(pace.takes(100 + i / camera + uneven * (i * 7 % 5 - 2) / 2) for i in range(n)) / seconds

    def test_a_limit_at_or_over_the_camera_drops_none(self):
        for camera, limit in ((25, 25), (25, 60), (24.98, 25), (29.97, 30), (50, 50), (50, 60)):
            self.assertAlmostEqual(self.taken(camera, limit), camera, delta=0.05, msg=f"{camera} {limit}")

    def test_a_lower_limit_is_kept(self):
        for camera, limit in ((50, 25), (29.97, 25), (59.94, 25), (25, 10), (50, 30), (25, 1)):
            self.assertAlmostEqual(self.taken(camera, limit), limit, delta=limit * 0.03, msg=f"{camera} {limit}")

    def test_a_break_is_not_made_up_for(self):
        pace = video_feed.Pace(10)
        self.assertTrue(pace.takes(1))
        self.assertEqual(sum(pace.takes(50 + i * 0.02) for i in range(50)), 11)   # one second of 50 after 49 without (the first and ten more)


class FreshTest(unittest.TestCase):
    def test_a_picture_goes_the_moment_it_is_there(self):
        """25 pictures a second and the limit of 25 (the normal settings): they waited 20 ms on average, up to 40."""
        v, ages, limit = video_feed.Video(), [], {"max_fps": 25}
        v.on = object()

        class Out:
            def write(self, b):
                if len(b) == 8:
                    ages.append(time.monotonic() - struct.unpack("d", b)[0])

            def flush(self):
                pass
        handler = type("H", (), {"wfile": Out(), "send_response": lambda *a: None, "send_header": lambda *a: None,
                                 "end_headers": lambda *a: None})()
        with patch.object(video_feed, "VIDEO", v), patch.object(video_feed, "settings", lambda: limit):
            t = threading.Thread(target=video_feed.serve, args=(handler,), daemon=True)
            t.start()
            start = time.monotonic()
            for i in range(1, 76):
                time.sleep(max(0, start + i * 0.0399 - time.monotonic()))   # a camera a little quicker than the limit
                with v.lock:
                    v.number = i
                    v.frame = b"", struct.pack("d", time.monotonic())
                    v.lock.notify_all()
            with v.lock:
                v.on = v.frame = None
                v.lock.notify_all()
            t.join(5)
        self.assertGreater(len(ages), 65)
        self.assertLess(sorted(ages)[len(ages) // 2], 0.008)


class VideoSignalTest(unittest.TestCase):
    """kp_live's status (a line of JSON once a second on its standard error) to the page: the signal bar and stats."""
    LINE = ('{"open":true,"dsp_load":0.43,"dropped":0,"decode_dropped":211,"gain_db":15,"ant_active":0,'
            '"watch":{"mhz":5865,"name":"A1","locked":true,"fps":46.9,"latency_ms":17,"picture":"ok"},'
            '"ant_snr_db":[14.2,nan],"snr_db":17,"pilots":[]}')

    def test_what_the_page_gets(self):
        st = video_feed.radio_status(video_feed.parse_status(self.LINE.encode()))   # nan: C++ writes it as it is
        self.assertEqual(st, {"locked": True, "poor": False, "snr": [14.2, None], "active": 0, "fps": 46.9,
                              "lat": 17, "cpu": 0.43, "drop": [0, 211]})

    def test_one_antenna_and_no_lock(self):
        st = video_feed.radio_status({"snr_db": 3, "watch": {"locked": False, "fps": 0, "picture": "ok"}})
        self.assertEqual((st["locked"], st["snr"], st["fps"]), (False, [3], 0))
        self.assertEqual(video_feed.radio_status({})["snr"], [])   # not watching: no numbers, no error

    def test_a_cut_line_is_not_a_status(self):
        with self.assertRaises(ValueError):
            video_feed.parse_status(b'{"open":true,"wat')

    def test_the_stream_carries_the_signal_also_without_pictures(self):
        tmp = folder(self)
        s = values(program=str(FAKE), kepyur_folder=tmp, picture_size="64x48", switch_usb3=False)
        log = Path(tmp) / "kp_live.log"
        for p in (patch.object(video_feed, "settings", lambda: s), patch.object(video_feed, "LOG", log)):
            p.start()
            self.addCleanup(p.stop)
        v = video_feed.Video()
        self.addCleanup(v.stop)
        with patch.object(video_feed, "VIDEO", v):
            v.start()
            out = io.BytesIO()
            handler = type("H", (), {"wfile": out, "send_response": lambda *a: None, "send_header": lambda *a: None,
                                     "end_headers": lambda *a: None})()
            t = threading.Thread(target=video_feed.serve, args=(handler,), daemon=True)
            t.start()
            # the fake says its status once a second; a slow start (Windows CI) must not fail it: wait for two
            end = time.monotonic() + 15
            while out.getvalue().count(video_feed.MAGIC_STATUS) < 2 and time.monotonic() < end:
                time.sleep(0.1)
            v.stop()
            t.join(5)
        data, i, statuses, pictures = out.getvalue(), 0, [], 0
        while i < len(data):
            magic, w, h, bpp, _, _, n = video_feed.HEADER.unpack_from(data, i)
            if magic == video_feed.MAGIC_STATUS:
                statuses.append(__import__("json").loads(data[i + 16:i + 16 + n]))
                i += 16 + n
            else:
                self.assertEqual(magic, video_feed.MAGIC)
                pictures += 1
                i += 16 + w * h * bpp
        self.assertGreaterEqual(len(statuses), 2)
        self.assertGreater(pictures, 10)
        self.assertEqual(statuses[0]["snr"], [34])
        self.assertTrue(statuses[0]["locked"])
        self.assertIn('"watch"', log.read_text())   # the log still has what kp_live said

    def test_no_status_before_kp_live_says_one(self):
        v = video_feed.Video()
        self.assertEqual(v.radio_now(), (0, None))


class Messages(unittest.TestCase):
    """The terminal: one short line per failure, the same one again only in the log; the page gets no long text."""
    def setUp(self):
        tmp = folder(self)
        self.dir = Path(tmp)
        self.out, self.log = io.StringIO(), []
        for p in (patch.object(video_feed, "LOG", self.dir / "kp_live.log"), patch.object(video_feed, "leftovers", lambda log: None),
                  patch.object(video_feed.session_log, "error", self.log.append), patch("sys.stdout", self.out),
                  patch.object(video_feed, "AGAIN_S", 0)):   # a failure is the end (VideoAgainTest: started again)
            p.start()
            self.addCleanup(p.stop)

    def receiver(self, code):
        prog = self.dir / "fails.py"
        prog.write_text(code)
        s = values(program=str(prog), kepyur_folder=str(self.dir), picture_size="64x48", switch_usb3=False, colour=True)
        p = patch.object(video_feed, "settings", lambda: s)
        p.start()
        self.addCleanup(p.stop)
        v = video_feed.Video()
        v.watch()
        return v

    def fail(self, v):
        v.start()
        end = time.monotonic() + 10
        while v.status()["running"] and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(v.status()["running"])

    def lines(self):
        return self.out.getvalue().splitlines()


class VideoMessagesTest(Messages):
    def test_one_line_for_the_same_failure(self):
        v = self.receiver("import sys\nsys.exit('[kepyur I] radio: opening adapter (bus scan)\\nopen failed: adapter not found')\n")
        for _ in range(3):   # the button pressed three times
            self.fail(v)
        self.assertEqual(self.lines(), ["Video receiver did not start: Wi-Fi card not found. Is it plugged in?"])
        self.assertEqual(v.status()["error"], "Wi-Fi card not found. Is it plugged in?")
        self.assertEqual(sum("opening adapter" in x for x in self.log), 3)   # what kp_live said: in the log, each time
        with patch.object(video_feed, "SAME_S", 0):   # much later: said again
            self.fail(v)
        self.assertEqual(len(self.lines()), 2)

    def test_another_failure_is_said_and_so_is_one_after_it_worked(self):
        v = self.receiver("import sys\nsys.exit('open failed: adapter not found')\n")
        self.fail(v)
        (self.dir / "fails.py").write_text("import sys\nsys.exit('open failed: claim failed (adapter busy?)')\n")
        self.fail(v)
        (self.dir / "fails.py").write_text(   # two pictures, then it is unplugged
            "import sys\nsys.stdout.buffer.write(bytes(64 * 48 * 4 * 2)); sys.stdout.flush()\nsys.exit('libusb_error_no_device')\n")
        self.fail(v)
        self.fail(v)
        self.assertEqual(self.lines(), ["Video receiver did not start: Wi-Fi card not found. Is it plugged in?",
                                        "Video receiver did not start: another program has the card",
                                        "Video receiver on, 5865 MHz", "Video receiver stopped: the card was unplugged",
                                        "Video receiver on, 5865 MHz", "Video receiver stopped: the card was unplugged"])

    def test_options_typed_in_config_ini_with_a_quote_left_open(self):
        """The page refuses them, config.ini cannot: it must not stay 'Starting…' for ever."""
        v = self.receiver("import time\ntime.sleep(30)\n")
        s = video_feed.settings()
        s["extra_options"] = '--gain "15'
        self.fail(v)
        self.assertIn("extra_options", v.status()["error"])
        self.assertEqual(len(self.lines()), 1)

    def test_pictures_within_one_tick_of_the_clock(self):
        """Windows' clock moves in steps of 15.6 ms: three pictures after a pause can come within one. That was a
        division by nothing: the reading ended, and kp_live waited for ever with the pipe full."""
        v = self.receiver("import sys\nsys.stdout.buffer.write(bytes(64 * 48 * 4 * 5)); sys.stdout.flush()\nsys.exit(0)\n")
        clock = types.SimpleNamespace(monotonic=lambda: 1000.0, sleep=time.sleep, time=time.time)
        with patch.object(video_feed, "time", clock):
            self.fail(v)
        self.assertEqual(v.number, 5)
        self.assertEqual(self.lines()[0], "Video receiver on, 5865 MHz")
        self.assertNotIn("ZeroDivision", "".join(self.log))

    def test_a_mistake_while_reading_stops_kp_live(self):
        v = self.receiver("import sys, time\nsys.stdout.buffer.write(bytes(64 * 48 * 4 * 3)); sys.stdout.flush()\ntime.sleep(30)\n")
        with patch.object(video_feed, "shrink", side_effect=RuntimeError("made up")):
            v.watchers = 1
            t = time.monotonic()
            self.fail(v)
        self.assertLess(time.monotonic() - t, 5)
        self.assertIn("RuntimeError: made up", v.status()["error"])
        self.assertIsNone(v.proc)

    def test_the_avx2_build_on_a_processor_without_avx(self):
        """kp_live-avx2.exe built before 0.604 ended with an illegal instruction there, not with code 3."""
        for code in (3, 0xC000001D):
            v, mark, again = video_feed.Video(), object(), []
            v.on = mark
            proc = types.SimpleNamespace(args=[r"C:\uavmap\kepyur\kp_live-avx2.exe"], wait=lambda: code,
                                         stdout=types.SimpleNamespace(readinto=lambda b: 0, close=lambda: None))
            with patch.object(video_feed, "NO_AVX2", False), patch.object(v, "_start", lambda: again.append(1)):
                v._read(mark, proc, (64, 48), False, False, False, 5865, types.SimpleNamespace(join=lambda t: None))
                self.assertTrue(video_feed.NO_AVX2, hex(code))
            self.assertEqual(again, [1])

    def test_pages_are_answered_while_the_card_is_made_ready(self):
        v = self.receiver("import time\ntime.sleep(30)\n")
        with patch.object(video_feed, "leftovers", lambda log: time.sleep(1.5)):
            t = time.monotonic()
            v.start()
            s = v.status()
            self.assertLess(time.monotonic() - t, 0.5)
            self.assertTrue(s["running"] and s["starting"])
            v.stop()   # changed his mind: kp_live is never started
            time.sleep(2)
            self.assertIsNone(v.proc)
            self.assertFalse(v.status()["running"])
        self.assertEqual(self.lines(), [])


class VideoAgainTest(Messages):
    """kp_live ends by itself after it ran, in flight: started again without the button."""
    def setUp(self):
        super().setUp()
        for name, value in (("AGAIN_S", 20), ("AGAIN_WAITS", (0.05, 0.2))):
            p = patch.object(video_feed, name, value)
            p.start()
            self.addCleanup(p.stop)

    def until(self, ok, s=15):
        end = time.monotonic() + s
        while not ok() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(ok())

    # one picture; killed the first time, then the card is not found once, then it runs
    CODE = """import os, signal, sys, time
n = len(open('starts').read()) if os.path.exists('starts') else 0
open('starts', 'a').write('x')
if n == 1: sys.exit('open failed: adapter not found')
sys.stdout.buffer.write(bytes(64 * 48 * 4)); sys.stdout.flush()
if n == 0: time.sleep(0.3); os._exit(9)
time.sleep(30)
"""

    def test_it_runs_again(self):
        v = self.receiver(self.CODE)
        v.start()
        self.until(lambda: len(self.lines()) >= 3)
        self.assertEqual([x.split(":")[0] for x in self.lines()], ["Video receiver on, 5865 MHz", "Video receiver stopped", "Video receiver on, 5865 MHz"])
        self.assertIn("Starting it again", self.lines()[1])
        self.assertTrue(v.status()["running"])
        self.assertEqual(len((self.dir / "starts").read_text()), 3)
        v.stop(wait=True)
        self.assertFalse(v.status()["running"])

    def test_the_button_ends_it_while_it_waits(self):
        v = self.receiver(self.CODE)
        with patch.object(video_feed, "AGAIN_WAITS", (0.5, 0.5)):
            v.start()
            self.until(lambda: len(self.lines()) >= 2)
            self.assertTrue(v.status()["running"])
            v.stop()
            time.sleep(1)
        self.assertFalse(v.status()["running"])
        self.assertEqual(len((self.dir / "starts").read_text()), 1)

    def test_one_that_never_ran_is_not_started_again(self):
        v = self.receiver("import sys\nopen('starts', 'a').write('x')\nsys.exit('open failed: adapter not found')\n")
        self.fail(v)
        time.sleep(0.5)
        self.assertEqual((self.dir / "starts").read_text(), "x")

    def test_it_gives_up_after_a_while(self):
        v = self.receiver(self.CODE.replace("n == 1", "n >= 1"))
        with patch.object(video_feed, "AGAIN_S", 1.5):
            v.start()
            self.until(lambda: not v.status()["running"])
        self.assertIn("Wi-Fi card not found", v.status()["error"])
        self.assertGreater(len((self.dir / "starts").read_text()), 2)


class CardTest(unittest.TestCase):
    """Linux: the cards kp_live knows, found in /sys."""
    def test_every_supported_card(self):
        with tempfile.TemporaryDirectory() as d:
            def plug(name, vid, pid):
                (Path(d) / name).mkdir()
                for f, v in (("idVendor", vid), ("idProduct", pid), ("speed", "480")):
                    (Path(d) / name / f).write_text(v + "\n")
            plug("usb1", "1d6b", "0002")
            plug("1-1", "0bda", "0115")   # another maker's 0115
            self.assertIsNone(video_feed.card(d))
            for n, (vid, pid) in enumerate(sorted(video_feed.CARDS)):
                plug("2-1", vid, pid)
                self.assertEqual(video_feed.card(d).name, "2-1")
                self.assertEqual(video_feed.speed_of(video_feed.card(d)), "480")
                shutil.rmtree(Path(d) / "2-1")


if __name__ == "__main__":
    unittest.main()
