import os
import socket
import subprocess
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import adsb2gdl90 as m  # noqa: E402
from test_integration import split_gdl  # noqa: E402

# Sentences in the format of the real receiver (PL2303 USB GPS, 4800 baud), at an example position
GGA = "$GPGGA,140630.000,4712.3456,N,12245.6789,W,1,04,4.1,98.2,M,-19.6,M,,0000*5B"
GSA = "$GPGSA,A,3,15,23,10,24,,,,,,,,,6.1,4.1,4.5*33"
RMC = "$GPRMC,140630.000,A,4712.3456,N,12245.6789,W,0.12,293.90,250207,,*15"


def nmea(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return f"${body}*{c:02X}"


class NmeaTest(unittest.TestCase):
    def test_checksums(self):
        for s in (GGA, GSA, RMC):
            self.assertTrue(m.nmea_checksum_ok(s), s)
        self.assertFalse(m.nmea_checksum_ok(GGA.replace("98.2", "98.3")))
        self.assertFalse(m.nmea_checksum_ok("$GPGGA,no,checksum"))

    def test_real_receiver_fix(self):
        g = m.Gps()
        self.assertTrue(g.feed(GGA, 1000.0))
        self.assertTrue(g.feed(RMC, 1000.0))
        s = g.snapshot(1001.0)
        self.assertAlmostEqual(s["lat"], 47 + 12.3456 / 60, places=6)
        self.assertAlmostEqual(s["lon"], -(122 + 45.6789 / 60), places=6)
        self.assertAlmostEqual(s["alt"], 98.2 / 0.3048, places=2)
        self.assertAlmostEqual(s["geo_alt"], (98.2 - 19.6) / 0.3048, places=2)
        self.assertIsNone(s["track"])          # 0.12 kt: track is noise
        self.assertEqual((s["sats"], s["hdop"]), (4, 4.1))
        self.assertEqual(s["nacp"], 9)         # HDOP 4.1 -> about 20 m
        self.assertEqual(s["nic"], 10)

    def test_fix_times_out_and_void_status(self):
        g = m.Gps()
        g.feed(RMC, 1000.0)
        self.assertIsNotNone(g.snapshot(1002.0))
        self.assertIsNone(g.snapshot(1003.0))      # lost after 2.5 s, not later
        g2 = m.Gps()
        g2.feed(nmea("GPRMC,140630.000,V,,,,,,,250207,,"), 1000.0)
        self.assertIsNone(g2.snapshot(1000.5))

    def test_south_west_and_speed_track(self):
        g = m.Gps()
        g.feed(nmea("GNRMC,101500.00,A,3354.0000,S,15112.0000,W,85.5,182.5,010125,,,A"), 50.0)
        s = g.snapshot(50.0)
        self.assertAlmostEqual(s["lat"], -33.9, places=6)
        self.assertAlmostEqual(s["lon"], -151.2, places=6)
        self.assertEqual((s["speed"], s["track"]), (85.5, 182.5))

    def test_utc_time_of_day_offset_ignores_bad_date(self):
        g = m.Gps()
        now = 86400 * 10 + 14 * 3600 + 6 * 60 + 33.0   # system clock says 14:06:33
        g.feed(RMC, now - 3)                            # GPS says 14:06:30
        self.assertAlmostEqual(g.time_offset(now), 0.0, delta=0.01)
        g.feed(RMC, now - 3 + 7200)                     # system clock 2 h ahead
        self.assertAlmostEqual(g.time_offset(now + 7200 - 0), -7200 + 3 - 3, delta=0.01)


class GpsEndToEnd(unittest.TestCase):
    def test_bridge_with_gps(self):
        gps_srv = socket.socket()
        gps_srv.bind(("127.0.0.1", 0))
        gps_srv.listen(1)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(0.5)

        def feed():
            conn, _ = gps_srv.accept()
            for _ in range(8):
                conn.sendall((nmea("GPGGA,140630.000,3745.1230,S,14458.9870,E,1,08,1.0,120.0,M,4.5,M,,") + "\r\n"
                              + nmea("GPRMC,140630.000,A,3745.1230,S,14458.9870,E,95.0,270.0,250207,,") + "\r\n").encode())
                time.sleep(0.5)
            conn.close()

        threading.Thread(target=feed, daemon=True).start()
        proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(HERE, "..", "adsb2gdl90.py"),
             "--source", "127.0.0.1:1", "--no-broadcast", "--target", f"127.0.0.1:{udp.getsockname()[1]}",
             "--gps", f"tcp:127.0.0.1:{gps_srv.getsockname()[1]}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        msgs = []
        try:
            end = time.time() + 4.5
            while time.time() < end:
                try:
                    msgs += split_gdl(udp.recv(4096))
                except socket.timeout:
                    pass
        finally:
            proc.kill()
            proc.wait()
        hb = [p for p in msgs if p[0] == 0]
        own = [p for p in msgs if p[0] == 10]
        self.assertTrue(hb and own)
        valid = [p for p in own if int.from_bytes(p[5:8], "big")]
        self.assertTrue(valid, "no ownship with a position")
        self.assertTrue(hb[-1][1] & 0x80, "heartbeat must say GPS position valid")
        o = valid[-1]
        self.assertAlmostEqual(int.from_bytes(o[5:8], "big", signed=True) * 180 / 2 ** 23, -37.75205, places=3)
        self.assertEqual(o[12] & 0x8, 0x8)                       # airborne at 95 kt
        self.assertEqual(o[14] << 4 | o[15] >> 4, 95)            # ground speed
        pressure_altitude_code = o[11] << 4 | o[12] >> 4
        self.assertEqual(pressure_altitude_code, 0xFFF, "no barometer: pressure altitude not available")
        geometric = [p for p in msgs if p[0] == 11]
        self.assertTrue(geometric, "the GPS altitude must still go out in message 11")
        height_above_ellipsoid_ft = int.from_bytes(geometric[-1][1:3], "big", signed=True) * 5
        self.assertAlmostEqual(height_above_ellipsoid_ft, (120.0 + 4.5) / 0.3048, delta=5)
        self.assertAlmostEqual(o[17] * 360 / 256, 270.0, delta=1.5)
        secs = hb[-1][3] | hb[-1][4] << 8 | (hb[-1][2] >> 7) << 16
        self.assertAlmostEqual(secs, 14 * 3600 + 6 * 60 + 30, delta=40)  # time from GPS, not system clock

class OwnshipReportedOncePerFix(unittest.TestCase):
    def test_callback_per_new_position_only(self):
        got = []
        g = m.Gps(on_fix=got.append)
        g.feed(RMC, 1000.0)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0]["lat"], 47 + 12.3456 / 60, places=6)
        g.feed(GGA, 1000.1)                 # altitude/HDOP while the RMC is fresh: not a new position
        g.feed(GSA, 1000.5)                 # unrelated sentence: nothing
        self.assertEqual(len(got), 1)
        g.feed(RMC, 1001.0)
        self.assertEqual(len(got), 2)
        g.feed(nmea("GPRMC,140632.000,V,,,,,,,250207,,"), 1002.0)   # no fix: nothing reported
        self.assertEqual(len(got), 2)

    def test_no_invented_values(self):
        g = m.Gps()
        g.feed(RMC, 1000.0)                 # position but never an altitude/HDOP sentence
        s = g.snapshot(1000.5)
        self.assertIsNone(s["alt"])
        self.assertIsNone(s["geo_alt"])
        self.assertEqual((s["nic"], s["nacp"]), (0, 0))   # unknown accuracy, not an assumed one
        g.feed(GGA, 1000.5)
        self.assertIsNotNone(g.snapshot(1001.0)["alt"])
        g.feed(RMC, 1004.0)                 # fix continues, but the GGA is now older than 3 s
        self.assertIsNone(g.snapshot(1004.1)["alt"])
        self.assertNotIn("vrate", g.snapshot(1004.1))     # no vertical rate is derived

    def test_gps_time_unknown_without_fix(self):
        g = m.Gps()
        self.assertIsNone(g.time_offset(1000.0))
        g.feed(RMC, 1000.0)
        self.assertIsNotNone(g.time_offset(1030.0))
        self.assertIsNone(g.time_offset(1100.0))          # older than 60 s


if __name__ == "__main__":
    unittest.main()
