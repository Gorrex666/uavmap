"""CRSF frames from the radio: framing, CRC, and frames too short for their type."""
import libpath  # noqa: F401  (lib/ on the path)
import itertools
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import feed  # noqa: E402
import radio_feed  # noqa: E402


def frame(kind, payload, sync=0xC8):
    body = bytes([kind]) + bytes(payload)
    return bytes([sync, len(body) + 1]) + body + bytes([radio_feed.crc8(body)])


def gps(lat, sats):
    return frame(0x02, struct.pack(">iiHHHB", int(lat * 1e7), -580000000, 0, 0, 1010, sats))


class CrsfTest(unittest.TestCase):
    def setUp(self):
        for state in (feed.state, feed.flight, radio_feed.status, radio_feed.replay, radio_feed.settings):
            saved = patch.dict(state)
            saved.start()
            self.addCleanup(saved.stop)
        feed.reset("usb")

    def test_frames_are_found_between_other_bytes(self):
        bat = frame(0x08, [0, 168, 0, 12, 0, 1, 44, 87])   # 16.8 V, 1.2 A, 300 mAh, 87 %
        buf = bytearray(b"\x01\x02\xc8\x05junk" + bat + bat[:5])
        self.assertEqual(radio_feed.frames(buf), [bat])
        self.assertEqual(bytes(buf), bat[:5])               # the start of the next frame is kept
        bad = bytearray(bat[:-1] + bytes([bat[-1] ^ 1]))     # wrong CRC
        self.assertEqual(radio_feed.frames(bad), [])

    def test_a_short_frame_is_ignored_and_the_next_one_read(self):
        dec = radio_feed.Decoder()
        dec.frame(frame(0x08, [0, 168, 0, 12, 0, 1, 44]), 100.0)   # one byte short: no battery %
        dec.frame(frame(0x02, [1, 2]), 100.1)                      # a GPS frame of 2 bytes
        dec.frame(frame(0x08, [0, 168, 0, 12, 0, 1, 44, 87]), 100.2)
        self.assertEqual((feed.state.get("volt_v"), feed.state.get("batt_pct")), (16.8, 87))

    def test_disarming_cancels_a_pending_home_and_next_arm_can_set_it(self):
        dec = radio_feed.Decoder("FIRST_ARM")
        fix = gps(-34, 8)
        lost = gps(-34, 2)
        dec.frame(frame(0x21, b"OK"), 10)
        dec.frame(fix, 10.1)
        dec.frame(lost, 10.2)
        dec.frame(frame(0x21, b"ACRO"), 10.3)
        self.assertIsNone(feed.state["home_lat"])
        dec.frame(frame(0x21, b"OK"), 10.4)
        dec.frame(fix, 10.5)
        self.assertIsNone(feed.state["home_lat"])
        dec.frame(frame(0x21, b"ACRO"), 10.6)
        self.assertEqual(feed.state["home_lat"], -34)

    def test_link_lost_in_flight_keeps_home_and_a_new_battery_takes_a_new_one(self):
        dec = radio_feed.Decoder("FIRST_ARM")
        gap = radio_feed.POWER_OFF_S + 1
        dec.frame(frame(0x21, b"OK"), 10)
        dec.frame(gps(-34, 8), 10.1)
        dec.frame(frame(0x21, b"ACRO"), 10.2)
        self.assertEqual(feed.state["home_lat"], -34)
        # no telemetry for longer than POWER_OFF_S, still armed when it comes back: same home,
        # and a later disarm and arm on the same battery keeps it (FIRST_ARM)
        dec.frame(gps(-34.5, 8), 10.2 + gap)
        dec.frame(frame(0x21, b"ACRO"), 10.3 + gap)
        self.assertEqual(feed.state["home_lat"], -34)
        self.assertEqual(feed.state["lat"], -34.5)
        dec.frame(frame(0x21, b"OK"), 11 + gap)
        dec.frame(gps(-34.6, 8), 11.1 + gap)
        dec.frame(frame(0x21, b"ACRO"), 11.2 + gap)
        self.assertEqual(feed.state["home_lat"], -34)
        # silence again, then disarmed: maybe a new battery, so the next arm is the first one
        dec.frame(frame(0x21, b"OK"), 12 + 2 * gap)
        dec.frame(gps(-34.7, 8), 12.1 + 2 * gap)
        dec.frame(frame(0x21, b"ACRO"), 12.2 + 2 * gap)
        self.assertEqual(feed.state["home_lat"], -34.7)

    def test_switching_devices_resets_session_and_unchanged_input_keeps_it(self):
        with patch.object(radio_feed, "info"), patch.object(radio_feed, "DEC", radio_feed.Decoder()), \
                patch.object(radio_feed, "gen", 0), patch.object(radio_feed, "settings", dict(radio_feed.DEFAULTS)):
            old = radio_feed.DEC
            old.armed_once = True
            feed.home(10, 20)
            feed.position(10, 20, 60, fix=3)
            radio_feed.apply({"udp_port": 18000}, save=False)
            self.assertIs(radio_feed.DEC, old)
            radio_feed.apply({"usb_dev": "COM8" if radio_feed.WINDOWS else "/dev/ttyACM8"}, save=False)
            self.assertIsNot(radio_feed.DEC, old)
            self.assertFalse(radio_feed.DEC.armed_once)
            self.assertFalse(feed.state["connected"])
            self.assertIsNone(feed.state["home_lat"])

    def test_recorded_segment_and_partial_recovery(self):
        selection = {"text": "<mission/>", "mission": 2}
        with tempfile.TemporaryDirectory() as folder, patch.object(radio_feed, "REC_DIR", Path(folder)), \
                patch.object(radio_feed, "mission_text", return_value=selection):
            r = radio_feed.Recorder("test")
            r.open(1000)
            name = radio_feed.recording_now["name"]
            r.write(gps(1, 8), 1000)
            r.fh.write('{"t":0.5,"x":"01"}\n')
            r.write(gps(2, 8), 1001)
            r.close()
            self.assertEqual(radio_feed.recording_selection(name), {"mission": "<mission/>", "mission_no": 2})
            radio_feed.load_replay(name)
            self.assertEqual(len(radio_feed.replay["frames"]), 2)
            self.assertEqual(radio_feed.replay["skipped"], 1)
            (Path(folder) / name).write_text('{}\n{"t":1,"x":"01"}\n')
            radio_feed.load_replay(name)
            self.assertIn("no valid", radio_feed.replay["error"])
            self.assertIsNone(radio_feed.recording_selection(name)["mission_no"])

    def test_replay_uses_recorded_home_rule_or_current_rule_for_older_recordings(self):
        radio_feed.settings.update(source="replay", replay_file="flight_test.jsonl", home_rule="FIRST_ARM")
        events = [(0, frame(0x21, b"OK")), (.1, gps(1, 8)), (.2, frame(0x21, b"ACRO")),
                  (.3, frame(0x21, b"OK")), (.4, gps(2, 8)), (.5, frame(0x21, b"ACRO"))]
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "flight_test.jsonl"
            for header, expected in (({"start": 1000, "home_rule": "EACH_ARM"}, 2), ({"start": 1000}, 1)):
                with self.subTest(header=header):
                    lines = [json.dumps(header)] + [json.dumps({"t": t, "x": f.hex()}) for t, f in events]
                    file.write_text("\n".join(lines))
                    with patch.object(radio_feed, "REC_DIR", Path(folder)), patch.object(radio_feed, "DEC"), \
                            patch.dict(radio_feed.replay, file=None), patch.object(radio_feed, "gen", 0), \
                            patch.object(radio_feed.time, "monotonic", side_effect=itertools.chain([0], itertools.repeat(1))), \
                            patch.object(radio_feed.time, "sleep", side_effect=lambda _: setattr(radio_feed, "gen", 1)):
                        radio_feed.run_replay(0)
                    self.assertEqual(feed.state["home_lat"], expected)


if __name__ == "__main__":
    unittest.main()
