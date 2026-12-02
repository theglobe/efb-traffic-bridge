"""End to end: fake Beast decoder -> bridge process -> UDP listener."""
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from test_adsb2gdl90 import unframe  # noqa: E402

FRAMES = ["8D40621D58C382D690C8AC2863A7", "8D40621D58C386435CC412692AD6",
          "8D4840D6202CC371C32CE0576098", "8D485020994409940838175B284F"]


def beast(hexframe):
    body = bytes(6) + b"\x40" + bytes.fromhex(hexframe)
    return b"\x1a\x33" + body.replace(b"\x1a", b"\x1a\x1a")


def split_gdl(data):
    return [unframe(b"\x7e" + p + b"\x7e") for p in data.split(b"\x7e") if p]


class EndToEnd(unittest.TestCase):
    def test_bridge(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(0.5)

        def feed():
            conn, _ = srv.accept()
            for _ in range(8):
                for f in FRAMES:
                    conn.sendall(beast(f))
                time.sleep(0.25)
            conn.close()

        threading.Thread(target=feed, daemon=True).start()
        proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(HERE, "..", "adsb2gdl90.py"),
             "--source", f"127.0.0.1:{srv.getsockname()[1]}", "--no-broadcast",
             "--target", f"127.0.0.1:{udp.getsockname()[1]}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        msgs = []
        try:
            end = time.time() + 5
            while time.time() < end:
                try:
                    msgs += split_gdl(udp.recv(4096))
                except socket.timeout:
                    pass
        finally:
            proc.kill()
            proc.wait()
        ids = {m[0] for m in msgs}
        self.assertIn(0x00, ids, "heartbeat")
        self.assertIn(0x65, ids, "ForeFlight ID")
        self.assertIn(10, ids, "ownship")
        traffic = [m for m in msgs if m[0] == 20]
        self.assertTrue(traffic, "no traffic report received")
        t = traffic[-1]
        self.assertEqual(t[2:5], bytes.fromhex("40621D"))
        self.assertAlmostEqual(int.from_bytes(t[5:8], "big") * 180 / 2 ** 23, 52.2572, delta=0.02)


if __name__ == "__main__":
    unittest.main()
