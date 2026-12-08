"""CRSF frames from the radio: framing, CRC, and frames too short for their type."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import feed  # noqa: E402
import radio_feed  # noqa: E402


def frame(kind, payload, sync=0xC8):
    body = bytes([kind]) + bytes(payload)
    return bytes([sync, len(body) + 1]) + body + bytes([radio_feed.crc8(body)])


class CrsfTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
