"""Nothing is repeated: reports go out only when new data is received."""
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
from test_integration import beast, split_gdl  # noqa: E402

EVEN = bytes.fromhex("8D40621D58C382D690C8AC2863A7")
ODD = bytes.fromhex("8D40621D58C386435CC412692AD6")
IDENT = bytes.fromhex("8D4840D6202CC371C32CE0576098")
VELOCITY = bytes.fromhex("8D485020994409940838175B284F")


class ReportPerPositionTest(unittest.TestCase):
    def test_one_report_per_new_position_only(self):
        got = []
        t = m.Tracker(on_position=got.append)
        t.handle(EVEN, 100.0)                  # first half of a CPR pair: no position yet
        self.assertEqual(got, [])
        t.handle(ODD, 101.0)                   # pair complete: one report
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0][2], 52.26578, places=3)
        t.handle(VELOCITY, 102.0)              # velocity only: no new position, nothing sent
        t.handle(IDENT, 103.0)                 # identification only: nothing sent
        self.assertEqual(len(got), 1)
        t.handle(EVEN, 104.0)                  # a new position message: one more report
        self.assertEqual(len(got), 2)

    def test_report_carries_latest_received_fields(self):
        got = []
        t = m.Tracker(on_position=got.append)
        t.handle(IDENT, 99.0)
        t.handle(EVEN, 100.0)
        t.handle(ODD, 101.0)
        t.handle(VELOCITY, 102.0)
        t.handle(EVEN, 103.0)
        icao, _, lat, lon, alt, spd, trk, tt, vr, gnd, nic, nacp, em, cs = got[-1]
        self.assertEqual(icao, 0x40621D)       # EVEN/ODD belong to 40621D; IDENT/VELOCITY to others
        self.assertEqual(alt, 38000)

    def test_no_report_for_rejected_or_missing_position(self):
        got = []
        t = m.Tracker(on_position=got.append)
        t.handle(bytes(14), 1.0)
        t.handle(bytes.fromhex("5D4840D6202CC3"), 1.0)
        self.assertEqual(got, [])


class NothingRepeatedEndToEnd(unittest.TestCase):
    def test_traffic_stops_when_input_stops(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(0.3)

        def feed():
            conn, _ = srv.accept()
            time.sleep(0.5)
            for f in (EVEN, ODD):              # exactly one position results from this
                conn.sendall(beast(f.hex()))
            time.sleep(10)
            conn.close()

        threading.Thread(target=feed, daemon=True).start()
        proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(HERE, "..", "adsb2gdl90.py"),
             "--source", f"127.0.0.1:{srv.getsockname()[1]}", "--no-broadcast",
             "--target", f"127.0.0.1:{udp.getsockname()[1]}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        msgs = []
        try:
            end = time.time() + 6
            while time.time() < end:
                try:
                    msgs += split_gdl(udp.recv(4096))
                except socket.timeout:
                    pass
        finally:
            proc.kill()
            proc.wait()
        traffic = [p for p in msgs if p[0] == 20]
        heartbeats = [p for p in msgs if p[0] == 0]
        self.assertEqual(len(traffic), 1, "a position must be reported exactly once")
        self.assertGreaterEqual(len(heartbeats), 4, "heartbeat keeps running")


if __name__ == "__main__":
    unittest.main()
