#!/usr/bin/env python3
"""Altitude test: send an ownship with two different altitudes to a GDL90 app.

This is a test tool. It runs on the PC. It sends only ownship data:

- heartbeat (ID 0), once per second, with the GPS-valid bit set,
- ForeFlight ID (ID 0x65), once per second,
- ownship report (ID 10) with the PRESSURE altitude of the test,
- ownship geometric altitude (ID 11) with the GPS altitude of the test.

The two altitudes are very different. The app then shows which value it uses for its
altitude display. All values are test values. They do not come from a sensor.

WARNING: all values are test values. Do not use this tool in flight.

Procedure:

1. Stop the bridge on the Raspberry Pi. Two GDL90 sources on one network make the app switch
   between them:
       ssh raspberry "systemctl --user stop adsb-gdl90"
2. Start the tool on a computer in the same network as the iPad:
       python -I altitude_test.py --lat 47.45 --lon -122.31 --target 192.168.1.183
3. Look at the ownship altitude in the app. About 2000 ft: the app shows the pressure
   altitude. About 6000 ft: the app shows the GPS altitude.
4. Stop the tool with Ctrl+C. Start the bridge again:
       ssh raspberry "systemctl --user start adsb-gdl90"

Options:
    --lat, --lon              ownship position in degrees (required)
    --pressure-altitude FT    pressure altitude in message 10 (default 2000)
    --gps-altitude FT         GPS altitude above MSL (default 6000). Message 11 carries it as
                              height above the ellipsoid
    --geoid-separation M      geoid separation in metres, added for message 11 (default 23.1)
    --no-gps-altitude         do not send message 11. Only the pressure altitude is sent
    --no-pressure-altitude    send "not available" (0xFFF) as pressure altitude in message 10.
                              Only the GPS altitude is sent
    --target IP[:PORT]        also send a unicast copy to this address, may be repeated
    --port PORT               UDP port (default 4000)

Test with pressure altitude only:
       python -I altitude_test.py --lat 47.45 --lon -122.31 --target 192.168.1.183 --no-gps-altitude
   Look at the ownship altitude and at the traffic in the app. The app has no GPS altitude.

Test with GPS altitude only:
       python -I altitude_test.py --lat 47.45 --lon -122.31 --target 192.168.1.183 --no-pressure-altitude
   Look at the ownship altitude in the app. The app has no pressure altitude.
"""
import argparse
import os
import sys
import time

# "python -I" does not put the folder of this script on the import path. The bridge is there.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adsb2gdl90 as bridge  # noqa: E402

METRES_PER_FOOT = 0.3048
OWNSHIP_ADDRESS = 0xF00000
SELF_ASSIGNED_ADDRESS_TYPE = 1
TEST_NIC = 8            # test value, so that the app accepts the position
TEST_NACP = 9           # test value, so that the app accepts the position
SEND_INTERVAL_S = 1.0


def build_messages(now, latitude, longitude, pressure_altitude_ft, gps_altitude_msl_ft,
                   geoid_separation_m, send_gps_altitude=True):
    """Return the GDL90 frames of one second. Without GPS altitude, message 11 is left out."""
    height_above_ellipsoid_ft = gps_altitude_msl_ft + geoid_separation_m / METRES_PER_FOOT
    heartbeat = bridge.gdl_heartbeat(now, gps_valid=True, msg_count=0, utc_ok=True)
    identification = bridge.gdl_foreflight_id("ALT-TEST", "Altitude test")
    ownship_report = bridge.gdl_traffic(
        10, OWNSHIP_ADDRESS, SELF_ASSIGNED_ADDRESS_TYPE, latitude, longitude,
        pressure_altitude_ft, 0, None, 1, None, False, TEST_NIC, TEST_NACP, 0, "ALTTEST")
    messages = [heartbeat, identification, ownship_report]
    if send_gps_altitude:
        messages.append(bridge.gdl_ownship_geo_alt(height_above_ellipsoid_ft))
    return messages


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Send an ownship with different pressure and GPS altitudes (test tool)")
    parser.add_argument("--lat", type=float, required=True, help="ownship latitude, degrees")
    parser.add_argument("--lon", type=float, required=True, help="ownship longitude, degrees")
    parser.add_argument("--pressure-altitude", type=float, default=2000.0, metavar="FT",
                        help="pressure altitude in message 10, feet (default 2000)")
    parser.add_argument("--gps-altitude", type=float, default=6000.0, metavar="FT",
                        help="GPS altitude above MSL, feet (default 6000). Message 11 carries "
                             "it as height above the ellipsoid")
    parser.add_argument("--geoid-separation", type=float, default=23.1, metavar="M",
                        help="geoid separation in metres, added to the GPS altitude for "
                             "message 11 (default 23.1)")
    parser.add_argument("--no-gps-altitude", action="store_true",
                        help="do not send message 11; only the pressure altitude is sent")
    parser.add_argument("--no-pressure-altitude", action="store_true",
                        help='send "not available" as pressure altitude in message 10; '
                             "only the GPS altitude is sent")
    parser.add_argument("--target", action="append", default=[], metavar="IP[:PORT]",
                        help="also send a unicast copy to this address, may be repeated")
    parser.add_argument("--port", type=int, default=4000, help="UDP port (default 4000)")
    args = parser.parse_args(argv)
    if args.no_gps_altitude and args.no_pressure_altitude:
        parser.error("--no-gps-altitude and --no-pressure-altitude cannot be used together")
    pressure_altitude_ft = None if args.no_pressure_altitude else args.pressure_altitude

    output = bridge.UdpOut(args.port, args.target, broadcast=True)
    height_above_ellipsoid_ft = args.gps_altitude + args.geoid_separation / METRES_PER_FOOT
    print("ALTITUDE TEST - test values only, not for flight.")
    print("Stop the bridge on the Raspberry Pi during this test.")
    print(f"Ownship {args.lat:.5f} {args.lon:.5f}, ground speed 0 kt, on ground")
    if pressure_altitude_ft is None:
        print("Message 10, pressure altitude:       not available (0xFFF)")
    else:
        print(f"Message 10, pressure altitude:       {pressure_altitude_ft:7.0f} ft")
    send_gps_altitude = not args.no_gps_altitude
    if send_gps_altitude:
        print(f"Message 11, GPS altitude above MSL:  {args.gps_altitude:7.0f} ft "
              f"(sent as {height_above_ellipsoid_ft:.0f} ft above the ellipsoid)")
    else:
        print("Message 11, GPS altitude:            not sent")
    print("Destinations: " + "; ".join(output.describe()) + f" (port {args.port})")
    print("Press Ctrl+C to stop.", flush=True)

    next_send = time.time()
    sent_seconds = 0
    try:
        while True:
            now = time.time()
            for frame in build_messages(now, args.lat, args.lon, pressure_altitude_ft,
                                        args.gps_altitude, args.geoid_separation,
                                        send_gps_altitude):
                output.send(frame)
            sent_seconds += 1
            if sent_seconds % 10 == 0:
                output.refresh()
                print(f"{sent_seconds} s sent", flush=True)
            next_send += SEND_INTERVAL_S
            time.sleep(max(0.0, next_send - time.time()))
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
