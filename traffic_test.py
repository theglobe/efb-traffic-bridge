#!/usr/bin/env python3
"""Traffic test: find how long a GDL90 app shows an aircraft after its last traffic report.

This is a test tool. It runs on the PC. It sends:

- heartbeat (ID 0), ForeFlight ID (ID 0x65), ownship report (ID 10) with a pressure altitude
  and ownship geometric altitude (ID 11), once per second. The app needs the pressure altitude
  to show traffic.
- one test aircraft (traffic report, ID 20) north of the ownship, at the interval of option
  --interval. The aircraft moves at --speed. With --turn-rate 0 it flies a straight line to the
  east from the reference point. With a turn rate it flies a circle around the reference point
  (positive = right turn). With --climb-rate the altitude changes at that rate (positive =
  climb). Each report has the position, track, altitude and vertical velocity at the time of
  the report.
  After --count reports, the tool stops the traffic reports and continues the ownship. It then
  prints the seconds since the last traffic report.

WARNING: all values are test values. They do not come from a sensor. Do not use this tool in
flight.

Procedure:

1. Stop the bridge on the Raspberry Pi and stop all other test programs. Two GDL90 sources on
   one network make the app switch between them:
       ssh raspberry "systemctl --user stop adsb-gdl90"
2. In SkyDemon: select the GDL90 device, press "Go Flying", set "Other Traffic" high.
3. Start the tool, for example 10 reports at 1 s:
       python -I traffic_test.py --lat -33.97 --lon 18.60 --target 192.168.1.183 --count 10
4. Look at the test aircraft (call sign TEST01, 2 NM north, 1000 ft above). When it disappears,
   read the seconds since the last report in the tool window.
5. Test of the display at long intervals (no stop): --interval 5 --count 0. The aircraft
   flickers if the app removes it between the reports.
6. Test of the extrapolation in a turn: a rate 1 turn (3 deg/s) at 250 kt, 20 reports:
       python -I traffic_test.py --lat -33.97 --lon 18.60 --target 192.168.1.183 --count 20 --speed 250 --turn-rate 3
   After the last report, look whether the app moves the aircraft in a straight line or
   continues the turn.
   Test of the extrapolation in a climb: a straight line at 2000 ft/min, 20 reports:
       python -I traffic_test.py --lat -33.97 --lon 18.60 --target 192.168.1.183 --count 20 --climb-rate 2000
   After the last report, look whether the relative altitude of the aircraft still increases.
7. Stop the tool with Ctrl+C. Start the bridge again:
       ssh raspberry "systemctl --user start adsb-gdl90"

Options:
    --lat, --lon              ownship position in degrees (required)
    --interval S              seconds between traffic reports (default 1)
    --count N                 number of traffic reports, then stop. 0 = no stop (default 10)
    --distance NM             distance of the reference point north of the ownship (default 2)
    --speed KT                ground speed of the test aircraft (default 100)
    --turn-rate DEG_PER_S     turn rate of the test aircraft, positive = right (default 0)
    --climb-rate FPM          vertical speed of the test aircraft in ft/min, positive = climb
                              (default 0)
    --relative-altitude FT    test aircraft altitude above the ownship (default 1000)
    --ownship-altitude FT     ownship altitude above MSL (default 115). The tool sends it as
                              pressure altitude in message 10 and, with the geoid separation,
                              in message 11
    --geoid-separation M      geoid separation in metres (default 23.1)
    --target IP[:PORT]        also send a unicast copy to this address, may be repeated
    --port PORT               UDP port (default 4000)
"""
import argparse
import math
import os
import sys
import time

# "python -I" does not put the folder of this script on the import path. The bridge is there.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adsb2gdl90 as bridge  # noqa: E402

METRES_PER_FOOT = 0.3048
NM_PER_DEGREE_LATITUDE = 60.0
OWNSHIP_ADDRESS = 0xF00000
SELF_ASSIGNED_ADDRESS_TYPE = 1
TEST_AIRCRAFT_ADDRESS = 0xA0B0C0
ICAO_ADDRESS_TYPE = 0
TEST_AIRCRAFT_CALLSIGN = "TEST01"
INITIAL_TRACK_DEG = 90.0
SECONDS_PER_HOUR = 3600.0
TRUE_TRACK = 1
LIGHT_AIRCRAFT_EMITTER = 1
TEST_NIC = 8            # test value, so that the app accepts the position
TEST_NACP = 9           # test value, so that the app accepts the position
OWNSHIP_INTERVAL_S = 1.0


def ownship_messages(now, latitude, longitude, altitude_msl_ft, geoid_separation_m):
    """Return the ownship frames of one second."""
    height_above_ellipsoid_ft = altitude_msl_ft + geoid_separation_m / METRES_PER_FOOT
    return [
        bridge.gdl_heartbeat(now, gps_valid=True, msg_count=0, utc_ok=True),
        bridge.gdl_foreflight_id("TRF-TEST", "Traffic test"),
        bridge.gdl_traffic(10, OWNSHIP_ADDRESS, SELF_ASSIGNED_ADDRESS_TYPE, latitude, longitude,
                           altitude_msl_ft, 0, None, TRUE_TRACK, None, False, TEST_NIC,
                           TEST_NACP, 0, "OWNTEST"),
        bridge.gdl_ownship_geo_alt(height_above_ellipsoid_ft),
    ]


def test_aircraft_state(elapsed_s, reference_latitude, reference_longitude, speed_kt,
                        turn_rate_deg_per_s):
    """Return (latitude, longitude, track in degrees) of the test aircraft at a time.

    Without a turn, the aircraft starts at the reference point and flies on the initial track.
    With a turn, it flies a circle around the reference point. The track changes at the turn
    rate, and the radius is speed / turn rate.
    """
    distance_flown_nm = speed_kt * elapsed_s / SECONDS_PER_HOUR
    track_deg = (INITIAL_TRACK_DEG + turn_rate_deg_per_s * elapsed_s) % 360.0
    if turn_rate_deg_per_s == 0:
        east_nm = distance_flown_nm * math.sin(math.radians(track_deg))
        north_nm = distance_flown_nm * math.cos(math.radians(track_deg))
    else:
        turn_rate_rad_per_hour = math.radians(abs(turn_rate_deg_per_s)) * SECONDS_PER_HOUR
        radius_nm = speed_kt / turn_rate_rad_per_hour
        # The centre of the circle is 90 degrees to the turn side of the track.
        turn_side = 1.0 if turn_rate_deg_per_s > 0 else -1.0
        bearing_from_centre = math.radians(track_deg - turn_side * 90.0)
        east_nm = radius_nm * math.sin(bearing_from_centre)
        north_nm = radius_nm * math.cos(bearing_from_centre)
    latitude = reference_latitude + north_nm / NM_PER_DEGREE_LATITUDE
    nm_per_degree_longitude = NM_PER_DEGREE_LATITUDE * math.cos(math.radians(reference_latitude))
    longitude = reference_longitude + east_nm / nm_per_degree_longitude
    return latitude, longitude, track_deg


def test_aircraft_report(latitude, longitude, pressure_altitude_ft, speed_kt, track_deg,
                         vertical_speed_fpm):
    """Return one traffic report of the test aircraft."""
    return bridge.gdl_traffic(20, TEST_AIRCRAFT_ADDRESS, ICAO_ADDRESS_TYPE, latitude, longitude,
                              pressure_altitude_ft, speed_kt, track_deg, TRUE_TRACK,
                              vertical_speed_fpm, True,
                              TEST_NIC, TEST_NACP, LIGHT_AIRCRAFT_EMITTER, TEST_AIRCRAFT_CALLSIGN)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Send one test aircraft at a set interval, then stop (test tool)")
    parser.add_argument("--lat", type=float, required=True, help="ownship latitude, degrees")
    parser.add_argument("--lon", type=float, required=True, help="ownship longitude, degrees")
    parser.add_argument("--interval", type=float, default=1.0, metavar="S",
                        help="seconds between traffic reports (default 1)")
    parser.add_argument("--count", type=int, default=10, metavar="N",
                        help="number of traffic reports, then stop; 0 = no stop (default 10)")
    parser.add_argument("--distance", type=float, default=2.0, metavar="NM",
                        help="distance of the reference point north of the ownship (default 2)")
    parser.add_argument("--speed", type=float, default=100.0, metavar="KT",
                        help="ground speed of the test aircraft (default 100)")
    parser.add_argument("--turn-rate", type=float, default=0.0, metavar="DEG_PER_S",
                        help="turn rate of the test aircraft, positive = right (default 0)")
    parser.add_argument("--climb-rate", type=float, default=0.0, metavar="FPM",
                        help="vertical speed of the test aircraft in ft/min, positive = climb "
                             "(default 0)")
    parser.add_argument("--relative-altitude", type=float, default=1000.0, metavar="FT",
                        help="test aircraft altitude above the ownship (default 1000)")
    parser.add_argument("--ownship-altitude", type=float, default=115.0, metavar="FT",
                        help="ownship altitude above MSL, sent as pressure altitude and as "
                             "GPS altitude (default 115)")
    parser.add_argument("--geoid-separation", type=float, default=23.1, metavar="M",
                        help="geoid separation in metres (default 23.1)")
    parser.add_argument("--target", action="append", default=[], metavar="IP[:PORT]",
                        help="also send a unicast copy to this address, may be repeated")
    parser.add_argument("--port", type=int, default=4000, help="UDP port (default 4000)")
    args = parser.parse_args(argv)
    if args.interval <= 0:
        parser.error("--interval must be more than 0")
    if args.count < 0:
        parser.error("--count must be 0 or more")

    if args.speed <= 0:
        parser.error("--speed must be more than 0")

    reference_latitude = args.lat + args.distance / NM_PER_DEGREE_LATITUDE
    aircraft_altitude_ft = args.ownship_altitude + args.relative_altitude
    output = bridge.UdpOut(args.port, args.target, broadcast=True)
    print("TRAFFIC TEST - test values only, not for flight.")
    print("Stop the bridge on the Raspberry Pi and all other test programs during this test.")
    print(f"Ownship {args.lat:.5f} {args.lon:.5f}, {args.ownship_altitude:.0f} ft, 0 kt")
    if args.turn_rate == 0:
        path_text = "straight line"
    else:
        radius_nm = args.speed / (math.radians(abs(args.turn_rate)) * SECONDS_PER_HOUR)
        side_text = "right" if args.turn_rate > 0 else "left"
        path_text = f"{side_text} turn {abs(args.turn_rate):g} deg/s, radius {radius_nm:.2f} NM"
    print(f"Test aircraft {TEST_AIRCRAFT_CALLSIGN}: reference point {args.distance:g} NM north, "
          f"{aircraft_altitude_ft:.0f} ft, {args.speed:g} kt, {path_text}, "
          f"vertical speed {args.climb_rate:+.0f} ft/min")
    print(f"One report every {args.interval:g} s, "
          + ("no stop" if args.count == 0 else f"{args.count} reports"))
    print("Destinations: " + "; ".join(output.describe()) + f" (port {args.port})")
    print("Press Ctrl+C to stop.", flush=True)

    start = time.time()
    next_ownship = start
    next_traffic = start
    reports_sent = 0
    last_report_time = None
    ownship_seconds = 0
    try:
        while True:
            now = time.time()
            traffic_active = args.count == 0 or reports_sent < args.count
            if traffic_active and now >= next_traffic:
                latitude, longitude, track_deg = test_aircraft_state(
                    now - start, reference_latitude, args.lon, args.speed, args.turn_rate)
                altitude_ft = aircraft_altitude_ft + args.climb_rate * (now - start) / 60.0
                output.send(test_aircraft_report(latitude, longitude, altitude_ft,
                                                 args.speed, track_deg, args.climb_rate))
                reports_sent += 1
                last_report_time = now
                next_traffic += args.interval
                last_text = " (LAST)" if reports_sent == args.count else ""
                print(f"{time.strftime('%H:%M:%S')} traffic report {reports_sent}{last_text}: "
                      f"{latitude:.5f} {longitude:.5f}, track {track_deg:5.1f} deg, "
                      f"{altitude_ft:.0f} ft", flush=True)
            if now >= next_ownship:
                for frame in ownship_messages(now, args.lat, args.lon, args.ownship_altitude,
                                              args.geoid_separation):
                    output.send(frame)
                ownship_seconds += 1
                if ownship_seconds % 10 == 0:
                    output.refresh()
                if not traffic_active:
                    seconds_since_last = now - last_report_time
                    print(f"{time.strftime('%H:%M:%S')} {seconds_since_last:5.0f} s since the "
                          "last traffic report", flush=True)
                next_ownship += OWNSHIP_INTERVAL_S
            wake_time = next_ownship if not traffic_active else min(next_ownship, next_traffic)
            time.sleep(max(0.0, wake_time - time.time()))
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
