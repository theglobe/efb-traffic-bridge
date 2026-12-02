"""The monitor decodes the messages that the bridge encodes."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import adsb2gdl90 as bridge  # noqa: E402
import gdl90monitor as monitor  # noqa: E402


def decode_one(frame):
    frames = monitor.split_frames(frame)
    assert len(frames) == 1
    payload, error_text = frames[0]
    assert error_text is None, error_text
    return monitor.describe(payload)


class MonitorDecoding(unittest.TestCase):
    def test_heartbeat(self):
        seconds = 13 * 3600 + 5 * 60 + 9 + 86400 * 3
        message_id, text = decode_one(bridge.gdl_heartbeat(seconds, True, 42, utc_ok=True))
        self.assertEqual(message_id, 0)
        self.assertIn("GPS valid", text)
        self.assertIn("UTC-OK", text)
        self.assertIn("13:05:09 UTC", text)
        self.assertIn("messages 42", text)

    def test_heartbeat_time_above_65535_seconds(self):
        _, text = decode_one(bridge.gdl_heartbeat(23 * 3600, False, 0, utc_ok=False))
        self.assertIn("23:00:00 UTC", text)
        self.assertIn("GPS NOT valid", text)
        self.assertNotIn("UTC-OK", text)

    def test_traffic(self):
        frame = bridge.gdl_traffic(20, 0x4840D6, 0, 59.5, -22.5, 3500, 120, 90.0, 1, -640,
                                   True, 8, 9, 1, "SAS123")
        message_id, text = decode_one(frame)
        self.assertEqual(message_id, 0x14)
        for expected in ("4840D6 type 0", "59.50000 -22.50000", "alt 3500 ft", "gs 120 kt",
                         "90.0 deg (true track)", "vs -640 fpm", "airborne", "NIC 8 NACp 9",
                         "emitter 1", "'SAS123'"):
            self.assertIn(expected, text)

    def test_ownship_without_values(self):
        frame = bridge.gdl_traffic(10, 0xF00000, 1, 0.0, 0.0, None, None, None, 0, None,
                                   False, 0, 0, 0, "")
        message_id, text = decode_one(frame)
        self.assertEqual(message_id, 0x0A)
        for expected in ("alt n/a", "gs n/a", "trk n/a", "vs n/a", "on ground"):
            self.assertIn(expected, text)

    def test_geometric_altitude(self):
        _, text = decode_one(bridge.gdl_ownship_geo_alt(385))
        self.assertIn("385 ft", text)
        self.assertIn("VFOM n/a", text)

    def test_foreflight_id(self):
        _, text = decode_one(bridge.gdl_foreflight_id())
        self.assertIn("'ADSB2GDL'", text)
        self.assertIn("WGS-84 ellipsoid", text)

    def test_crc_error(self):
        frame = bytearray(bridge.gdl_heartbeat(0, True))
        frame[2] ^= 0x01
        (_, error_text), = monitor.split_frames(bytes(frame))
        self.assertIn("CRC ERROR", error_text)

    def test_two_frames_in_one_datagram(self):
        datagram = bridge.gdl_heartbeat(0, True) + bridge.gdl_foreflight_id()
        frames = monitor.split_frames(datagram)
        self.assertEqual([payload[0] for payload, _ in frames], [0x00, 0x65])


class MonitorFilter(unittest.TestCase):
    def test_names_and_numbers(self):
        self.assertEqual(monitor.parse_id_list("traffic, Ownship,0,0x0B"), {20, 10, 0, 11})
        self.assertEqual(monitor.parse_id_list("geoalt"), {11})

    def test_unknown_name(self):
        with self.assertRaises(Exception):
            monitor.parse_id_list("aircraft")

    def test_only(self):
        self.assertTrue(monitor.is_shown(20, {20}, set()))
        self.assertFalse(monitor.is_shown(0, {20}, set()))

    def test_exclude(self):
        self.assertFalse(monitor.is_shown(0, None, {0, 10}))
        self.assertTrue(monitor.is_shown(20, None, {0, 10}))

    def test_no_filter(self):
        self.assertTrue(monitor.is_shown(0x65, None, set()))


class PiPower(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(monitor.parse_pi_power("throttled=0x50005\n7\n"), (0x50005, 7))
        self.assertEqual(monitor.parse_pi_power("throttled=0x0\n0\n"), (0, 0))

    def test_parse_wrong_output(self):
        for output in ("", "VCHI initialization failed\n0\n", "throttled=0x0\n"):
            with self.assertRaises(ValueError):
                monitor.parse_pi_power(output)

    def test_describe(self):
        text = monitor.describe_pi_power(0x50005, 7)
        self.assertIn("UNDERVOLTAGE NOW", text)
        self.assertIn("THROTTLED-NOW", text)
        self.assertIn("undervoltage-since-boot", text)
        self.assertIn("7 undervoltage events", text)
        self.assertIn("power OK", monitor.describe_pi_power(0x50000, 7))

    def test_poller_reports_only_changes_and_ssh_errors(self):
        import queue
        readings = [(0x0, 0), (0x0, 0), (0x50005, 1), OSError("timeout"), OSError("timeout"),
                    (0x50005, 1), (0x50000, 1)]
        output_lines = queue.Queue()
        poller = monitor.PiPowerPoller("pi", 0, output_lines)

        def fake_read_once():
            if not readings:
                raise SystemExit   # stops the loop of run()
            reading = readings.pop(0)
            if isinstance(reading, Exception):
                raise reading
            return reading

        poller.read_once = fake_read_once
        with self.assertRaises(SystemExit):
            poller.run()
        lines = [output_lines.get() for _ in range(output_lines.qsize())]
        self.assertEqual(len(lines), 5, lines)
        self.assertIn("power OK", lines[0])
        self.assertIn("UNDERVOLTAGE NOW", lines[1])
        self.assertIn("cannot read", lines[2])
        self.assertIn("readable again", lines[3])
        self.assertIn("throttled=0x50000", lines[4])


if __name__ == "__main__":
    unittest.main()
