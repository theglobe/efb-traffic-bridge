"""The heartbeat stays at 1 Hz when the system clock jumps (NTP step on a Pi without a battery clock)."""
import os
import socket
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(HERE, "..", "adsb2gdl90.py")

# Starts the bridge with time.time() replaced: after 1.5 s the clock jumps by JUMP_SECONDS.
LAUNCHER = """
import runpy, sys, time
real_time = time.time
start_time = real_time()
jump_seconds = float(sys.argv[1])
time.time = lambda: real_time() + (jump_seconds if real_time() - start_time > 1.5 else 0.0)
sys.argv = [sys.argv[2]] + sys.argv[3:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def count_heartbeats(jump_seconds, listen_seconds=5.0):
    decoder = socket.socket()          # a silent decoder: the bridge connects and waits
    decoder.bind(("127.0.0.1", 0))
    decoder.listen(1)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(0.2)
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", LAUNCHER, str(jump_seconds), BRIDGE,
         "--source", f"127.0.0.1:{decoder.getsockname()[1]}", "--no-broadcast",
         "--target", f"127.0.0.1:{receiver.getsockname()[1]}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    heartbeats = 0
    try:
        end_time = time.monotonic() + listen_seconds
        while time.monotonic() < end_time:
            try:
                data = receiver.recv(4096)
            except socket.timeout:
                continue
            heartbeats += sum(1 for frame in data.split(b"\x7e") if frame[:1] == b"\x00")
    finally:
        process.kill()
        process.wait()
        decoder.close()
        receiver.close()
    return heartbeats


class ClockJump(unittest.TestCase):
    # In 8 s at 1 Hz the receiver gets 7 to 9 heartbeats (start-up of the process included).
    # The jump occurs after 1.5 s, so a stopped heartbeat gives about 2 or 3.
    def test_forward_jump_gives_no_burst(self):
        heartbeats = count_heartbeats(86400.0, 8.0)
        self.assertGreaterEqual(heartbeats, 6)
        self.assertLessEqual(heartbeats, 10, "burst of heartbeats after a forward clock jump")

    def test_backward_jump_does_not_stop_the_heartbeat(self):
        heartbeats = count_heartbeats(-3600.0, 8.0)
        self.assertGreaterEqual(heartbeats, 6, "heartbeat stopped after a backward clock jump")
        self.assertLessEqual(heartbeats, 10)


if __name__ == "__main__":
    unittest.main()
