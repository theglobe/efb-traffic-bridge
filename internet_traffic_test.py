#!/usr/bin/env python3
"""Internet traffic test: show ADS-B traffic from an internet source in a GDL90 app.

This is a test tool. It runs on the PC. It does not use the RTL-SDR receiver or the GPS.

The tool reads aircraft from the public API of adsb.lol (a network of ADS-B receivers). It asks
for all aircraft within --radius of the ownship position, once every --poll seconds. The
source has a rate limit (see below). It sends:

- heartbeat (ID 0), ForeFlight ID (ID 0x65), ownship report (ID 10) with a pressure altitude
  and ownship geometric altitude (ID 11), once per second, at a fixed ownship position. The app
  needs the pressure altitude to show traffic. Option --no-ownship stops these messages, for
  example when the bridge on the Raspberry Pi gives the ownship (see the warning in step 1).
- one traffic report (ID 20) for each aircraft, when the internet source gives a new position.
  An aircraft with no new position gets no report, as in the bridge.

WARNING: this tool is for ground tests only. Do not use it in flight.
- The ownship values are test values. They do not come from a sensor.
- Internet data is late. The delay of the source and of the network is some seconds. The
  aircraft positions in the app are therefore behind the real positions.
- The source does not give data for all aircraft, and it can stop without a warning.

Rate limit of the source (adsb.lol, measured 2026-11-25):
- 500 requests per day for each internet address. At the default interval of 6 s this is
  about 50 minutes of test. The tool prints the number of requests that are left.
- A short-term limit of about 10 to 11 requests per minute. The limit is not published. At an
  interval of 2 s the source answered HTTP 429 (Too Many Requests) after about 15 requests. At
  an interval of 5 s it answered 429 about once per minute, after 10 or 11 good requests. The
  429 answer has a "Retry-After" header of 5 to 10 s, and the tool waits that time (see
  SourcePoller). The default interval of 6 s gives 10 requests per minute.
- Slow answers. Some answers took up to 9 s. An earlier version of the tool then sent the next
  request at once, and one 429 occurred at an interval of 5 s. The tool now skips a time slot
  instead (see SourcePoller.run). Each line shows the time of the request.
- SkyDemon removes an aircraft about 7 s after its last report. An interval of more than about
  6 s therefore makes the aircraft disappear and come back. A 429 or a slow answer gives a gap
  of 10 s or more, and then all traffic disappears at the same time ("flash", seen
  2026-11-25 at an interval of 5 s).
- airplanes.live has the same data format, but it refuses requests from programs that it does
  not know (HTTP 403). It asks the user to contact it first.

Data from the source (readsb JSON format, one object per aircraft):
    hex         ICAO address. A "~" in front means a non-ICAO address.
    type        source of the data: adsb_icao, adsr_icao, tisb_icao, tisb_trackfile, mlat, ...
    flight      call sign
    lat, lon    position, degrees
    seen_pos    age of the position in seconds, at the time "now" of the response
    alt_baro    barometric altitude in feet, or "ground"
    gs, track   ground speed (kt) and true track (degrees)
    baro_rate   barometric vertical rate (ft/min). geom_rate is used if baro_rate is missing
    category    emitter category, for example "A3"
    nic, nac_p  navigation integrity and accuracy categories
A missing field gives the "not available" code of the GDL90 field.

Procedure:

1. Stop the bridge on the Raspberry Pi and stop all other test programs. Two GDL90 sources on
   one network make the app switch between them:
       ssh raspberry "systemctl --user stop adsb-gdl90"
   With --no-ownship the bridge can continue to run. The behaviour of the app with two sources
   (ownship from the bridge, traffic from this tool) is not tested.
2. In SkyDemon: select the GDL90 device, press "Go Flying", set "Other Traffic" high.
3. Start the tool, for example with a radius of 50 NM:
       python -I internet_traffic_test.py --lat 35.55 --lon 139.78 --target 192.168.1.183
4. Compare the traffic in the app with the tool window. The tool prints each poll: the number
   of aircraft in the response and the number of new positions sent.
5. Stop the tool with Ctrl+C. Start the bridge again:
       ssh raspberry "systemctl --user start adsb-gdl90"

Options:
    --lat, --lon              ownship position and centre of the search, degrees (required)
    --radius NM               search radius (default 50, the source allows up to 250)
    --poll S                  seconds between requests to the source (default 6, minimum 2)
    --max-age S               do not send positions older than this (default 10)
    --repeat S                send the last report of an aircraft again when it had no report
                              for S seconds, until its position is older than --max-age.
                              0 = off (default). See "Repeat" below

    --api-url TEMPLATE        URL of the source, with {lat}, {lon} and {radius}
                              (default https://api.adsb.lol/v2/point/{lat}/{lon}/{radius})
    --ownship-altitude FT     ownship altitude above MSL (default 115). The tool sends it as
                              pressure altitude in message 10 and, with the geoid separation,
                              in message 11
    --geoid-separation M      geoid separation in metres (default 23.1)
    --no-ownship              do not send heartbeat, ID message and ownship
    --target IP[:PORT]        also send a unicast copy to this address, may be repeated
    --no-broadcast            send only to the --target addresses, not as broadcast
    --port PORT               UDP port (default 4000)

Repeat (option --repeat, off by default):
This option is against principle 1.1 of the bridge ("send only received data",
`docs/conformance.md`). It is for this test tool only. The bridge does not repeat reports.
SkyDemon removes an aircraft about 7 s after its last report. A 429 answer or a slow answer
of the source gives a gap of 10 s or more, and then all traffic disappears. With --repeat 3
the tool sends the last report of each aircraft again 3 s after its last report, without a
change: old position, old altitude, old speed. It stops when the position is older than
--max-age. Side effect: SkyDemon extrapolates an aircraft along its last track, so a
repeated report moves the aircraft back to the old position. A fast aircraft can jump back
some hundred metres at each repeat. Example: --repeat 3 --max-age 15 fills gaps up to about
15 s.

Observation 2026-11-25 (home network, broadcast and --target to the iPad, about 100 aircraft):
SkyDemon moved the ownship between the new and the previous position after a restart with a
new --lon. After Ctrl+C, traffic was removed after about 5 s and then came back for a time.
Only one copy of the tool ran at a time, and no other GDL90 sender was found. A possible cause
is delayed delivery: each message goes to the iPad twice, as broadcast and as unicast, and
each poll sends a burst of about 200 datagrams. Wi-Fi power saving of the iPad can delay
packets for some seconds (`docs/conformance.md` section 8). To test this, use --no-broadcast
and a smaller --radius.
"""
import argparse
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request

# "python -I" does not put the folder of this script on the import path. The bridge is there.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adsb2gdl90 as bridge  # noqa: E402

DEFAULT_API_URL = "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}"
USER_AGENT = "gdl90-internet-traffic-test/1.0"
HTTP_TIMEOUT_S = 10.0
HTTP_TOO_MANY_REQUESTS = 429
MAX_BACKOFF_S = 300.0
METRES_PER_FOOT = 0.3048
OWNSHIP_ADDRESS = 0xF00000
OWNSHIP_INTERVAL_S = 1.0
TEST_NIC = 8            # ownship test value, so that the app accepts the position
TEST_NACP = 9           # ownship test value, so that the app accepts the position
TRAFFIC_REPORT_ID = 20
OWNSHIP_REPORT_ID = 10
TRUE_TRACK = 1
TRUE_HEADING = 3
FORGET_AIRCRAFT_AFTER_S = 120.0
REPEAT_TOLERANCE_S = 0.2

# GDL90 address types
ADSB_ICAO_ADDRESS = 0
ADSB_SELF_ASSIGNED_ADDRESS = 1
TISB_ICAO_ADDRESS = 2
TISB_TRACK_FILE_ADDRESS = 3

ADDRESS_TYPE_FROM_SOURCE_TYPE = {
    "adsb_other": ADSB_SELF_ASSIGNED_ADDRESS,
    "adsr_other": ADSB_SELF_ASSIGNED_ADDRESS,
    "tisb_icao": TISB_ICAO_ADDRESS,
    "tisb_trackfile": TISB_TRACK_FILE_ADDRESS,
    "tisb_other": TISB_TRACK_FILE_ADDRESS,
}

# ADS-B emitter category sets A, B and C give GDL90 emitter codes 0-7, 8-15 and 16-23.
EMITTER_SET_OFFSET = {"A": 0, "B": 8, "C": 16}


def emitter_code(category):
    """Return the GDL90 emitter category for an ADS-B category such as "A3". 0 if unknown."""
    if not isinstance(category, str) or len(category) != 2:
        return 0
    set_offset = EMITTER_SET_OFFSET.get(category[0])
    if set_offset is None or not category[1].isdigit():
        return 0
    return set_offset + int(category[1])


def number_or_none(value):
    """Return the value as float, or None if it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def traffic_report(aircraft):
    """Return the GDL90 traffic report of one aircraft object of the source, or None."""
    hex_text = str(aircraft.get("hex", "")).lstrip("~")
    try:
        address = int(hex_text, 16)
    except ValueError:
        return None
    latitude = number_or_none(aircraft.get("lat"))
    longitude = number_or_none(aircraft.get("lon"))
    if latitude is None or longitude is None or not 0 <= address <= 0xFFFFFF:
        return None
    address_type = ADDRESS_TYPE_FROM_SOURCE_TYPE.get(aircraft.get("type"), ADSB_ICAO_ADDRESS)
    barometric_altitude = aircraft.get("alt_baro")
    on_ground = barometric_altitude == "ground"
    pressure_altitude_ft = None if on_ground else number_or_none(barometric_altitude)
    track_deg = number_or_none(aircraft.get("track"))
    track_type = TRUE_TRACK
    if track_deg is None:
        track_deg = number_or_none(aircraft.get("true_heading"))
        track_type = TRUE_HEADING
    vertical_rate_fpm = number_or_none(aircraft.get("baro_rate"))
    if vertical_rate_fpm is None:
        vertical_rate_fpm = number_or_none(aircraft.get("geom_rate"))
    nic = number_or_none(aircraft.get("nic"))
    nacp = number_or_none(aircraft.get("nac_p"))
    callsign = str(aircraft.get("flight", "")).strip()
    return bridge.gdl_traffic(TRAFFIC_REPORT_ID, address, address_type, latitude, longitude,
                              pressure_altitude_ft, number_or_none(aircraft.get("gs")),
                              track_deg, track_type, vertical_rate_fpm, not on_ground,
                              int(nic or 0), int(nacp or 0),
                              emitter_code(aircraft.get("category")), callsign)


def ownship_messages(now, latitude, longitude, altitude_msl_ft, geoid_separation_m):
    """Return the ownship frames of one second."""
    height_above_ellipsoid_ft = altitude_msl_ft + geoid_separation_m / METRES_PER_FOOT
    return [
        bridge.gdl_heartbeat(now, gps_valid=True, msg_count=0, utc_ok=True),
        bridge.gdl_foreflight_id("NET-TEST", "Internet traffic"),
        bridge.gdl_traffic(OWNSHIP_REPORT_ID, OWNSHIP_ADDRESS, ADSB_SELF_ASSIGNED_ADDRESS,
                           latitude, longitude, altitude_msl_ft, 0, None, TRUE_TRACK, None,
                           False, TEST_NIC, TEST_NACP, 0, "OWNTEST"),
        bridge.gdl_ownship_geo_alt(height_above_ellipsoid_ft),
    ]


class SourcePoller(threading.Thread):
    """Read the internet source at a fixed interval and put each response in a queue.

    The requests run in this thread, so that a slow network does not delay the heartbeat.
    Each queue item is (response time in seconds, list of aircraft, quota text) or
    (None, None, error text).

    Rate limit: adsb.lol allows 500 requests per day for each address (header
    "x-ratelimit-limit: 500;w=86400"), and it also has a short-term limit. When the source
    answers HTTP 429 (Too Many Requests), the poller waits for the time in the "Retry-After"
    header. If there is no such header, it doubles the wait after each 429, up to
    MAX_BACKOFF_S. After a successful request it uses the normal interval again.
    """

    def __init__(self, url, poll_interval_s, responses):
        super().__init__(daemon=True)
        self.url = url
        self.poll_interval_s = poll_interval_s
        self.responses = responses

    def run(self):
        """Send one request at each time slot of the schedule.

        The slots are --poll seconds apart. Two requests never start closer together than
        --poll seconds. When an answer comes after the start of the next slot, that slot is
        skipped, and the next request starts at the slot after it. The tool does not send a
        catch-up request, because two quick requests can trigger the short-term rate limit.
        """
        backoff_s = self.poll_interval_s
        next_request_start = time.time()
        while True:
            time.sleep(max(0.0, next_request_start - time.time()))
            request_start = time.time()
            request_text = "requested " + time.strftime("%H:%M:%S", time.localtime(request_start))
            wait_s = self.poll_interval_s
            try:
                request = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
                    content = json.loads(response.read().decode("utf-8"))
                    request_duration_s = time.time() - request_start
                    status_text = (f"{request_text}, answer in {request_duration_s:.1f} s, "
                                   + rate_limit_text(response.headers))
                # "now" is the time of the response in milliseconds.
                response_time_s = number_or_none(content.get("now"))
                response_time_s = time.time() if response_time_s is None else response_time_s / 1000.0
                aircraft_list = content.get("ac") or []
                self.responses.put((response_time_s, aircraft_list, status_text))
                backoff_s = self.poll_interval_s
            except urllib.error.HTTPError as error:
                if error.code == HTTP_TOO_MANY_REQUESTS:
                    retry_after_s = _parse_float(error.headers.get("Retry-After"))
                    if retry_after_s is None:
                        backoff_s = min(backoff_s * 2.0, MAX_BACKOFF_S)
                        wait_s = backoff_s
                    else:
                        wait_s = max(self.poll_interval_s, retry_after_s)
                    self.responses.put((None, None, f"{request_text}: HTTP 429 Too Many "
                                                    f"Requests, {rate_limit_text(error.headers)}, "
                                                    f"wait {wait_s:.0f} s"))
                else:
                    self.responses.put((None, None, f"{request_text}: HTTP {error.code} "
                                                    f"{error.reason}"))
            except Exception as error:  # noqa: BLE001 - a test tool continues after any error
                self.responses.put((None, None, f"{request_text}: {type(error).__name__}: "
                                                f"{error} after "
                                                f"{time.time() - request_start:.1f} s"))
            next_request_start = request_start + wait_s
            while next_request_start < time.time():
                next_request_start += self.poll_interval_s


def _parse_float(text):
    """Return the text as float, or None."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def rate_limit_text(headers):
    """Return the remaining request quota from the rate limit headers, as text."""
    remaining = headers.get("x-ratelimit-remaining")
    reset_s = _parse_float(headers.get("x-ratelimit-reset"))
    if remaining is None:
        return "quota not known"
    reset_text = "" if reset_s is None else f", reset in {reset_s / 60.0:.0f} min"
    return f"{remaining} requests left{reset_text}"


class SentReport:
    """The last traffic report that the tool sent for one aircraft."""

    def __init__(self, source_position_time_s, local_position_time_s, frame, local_send_time_s):
        # Position time in the clock of the source. Used to find a new position.
        self.source_position_time_s = source_position_time_s
        # Position time in the clock of this PC. Used for the age of the position.
        self.local_position_time_s = local_position_time_s
        self.frame = frame
        self.local_send_time_s = local_send_time_s


def send_new_positions(output, response_time_s, aircraft_list, sent_reports, max_age_s):
    """Send a traffic report for each aircraft with a new position. Return (sent, old).

    sent_reports maps the address text to the SentReport of the aircraft.
    """
    now = time.time()
    sent_count = 0
    old_count = 0
    for aircraft in aircraft_list:
        position_age_s = number_or_none(aircraft.get("seen_pos"))
        if position_age_s is None:
            continue
        if position_age_s > max_age_s:
            old_count += 1
            continue
        hex_text = str(aircraft.get("hex", ""))
        source_position_time_s = response_time_s - position_age_s
        # The source gives the same position again until the aircraft sends a new one.
        previous_report = sent_reports.get(hex_text)
        if (previous_report is not None
                and source_position_time_s <= previous_report.source_position_time_s + 0.05):
            continue
        frame = traffic_report(aircraft)
        if frame is None:
            continue
        output.send(frame)
        sent_reports[hex_text] = SentReport(source_position_time_s, now - position_age_s,
                                            frame, now)
        sent_count += 1
    forget_before_s = now - FORGET_AIRCRAFT_AFTER_S
    for hex_text in [key for key, report in sent_reports.items()
                     if report.local_position_time_s < forget_before_s]:
        del sent_reports[hex_text]
    return sent_count, old_count


def repeat_old_reports(output, sent_reports, repeat_after_s, max_age_s):
    """Send the last report again for each aircraft without a report for repeat_after_s.

    TEST FUNCTION, against principle 1.1 of the bridge ("send only received data"). The report
    is not changed: it has the old position and the old time of the data. The repeat stops when
    the position is older than max_age_s. Return the number of reports sent.
    """
    now = time.time()
    repeated_count = 0
    for report in sent_reports.values():
        if now - report.local_position_time_s > max_age_s:
            continue
        # The check runs at the 1 s tick of the ownship. The tolerance prevents that a send
        # time a few milliseconds after the tick moves the repeat to the next tick.
        if now - report.local_send_time_s < repeat_after_s - REPEAT_TOLERANCE_S:
            continue
        output.send(report.frame)
        report.local_send_time_s = now
        repeated_count += 1
    return repeated_count


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Send ADS-B traffic from an internet source as GDL90 (test tool)")
    parser.add_argument("--lat", type=float, required=True, help="ownship latitude, degrees")
    parser.add_argument("--lon", type=float, required=True, help="ownship longitude, degrees")
    parser.add_argument("--radius", type=float, default=50.0, metavar="NM",
                        help="search radius in NM (default 50, maximum 250)")
    parser.add_argument("--poll", type=float, default=6.0, metavar="S",
                        help="seconds between requests to the source (default 6, minimum 2)")
    parser.add_argument("--max-age", type=float, default=10.0, metavar="S",
                        help="do not send positions older than this (default 10)")
    parser.add_argument("--repeat", type=float, default=0.0, metavar="S",
                        help="send the last report of an aircraft again when it had no report "
                             "for S seconds, until the position is older than --max-age; "
                             "0 = off (default 0). Against principle 1.1, test only")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, metavar="TEMPLATE",
                        help="URL of the source with {lat}, {lon} and {radius}")
    parser.add_argument("--ownship-altitude", type=float, default=115.0, metavar="FT",
                        help="ownship altitude above MSL, sent as pressure altitude and as "
                             "GPS altitude (default 115)")
    parser.add_argument("--geoid-separation", type=float, default=23.1, metavar="M",
                        help="geoid separation in metres (default 23.1)")
    parser.add_argument("--no-ownship", action="store_true",
                        help="do not send heartbeat, ID message and ownship")
    parser.add_argument("--target", action="append", default=[], metavar="IP[:PORT]",
                        help="also send a unicast copy to this address, may be repeated")
    parser.add_argument("--no-broadcast", action="store_true",
                        help="send only to the --target addresses, not as broadcast")
    parser.add_argument("--port", type=int, default=4000, help="UDP port (default 4000)")
    args = parser.parse_args(argv)
    if args.no_broadcast and not args.target:
        parser.error("--no-broadcast needs at least one --target")
    if args.poll < 2.0:
        parser.error("--poll must be 2 or more (do not overload the free source)")
    if not 0 < args.radius <= 250:
        parser.error("--radius must be more than 0 and not more than 250")
    if args.repeat < 0 or 0 < args.repeat < 1.0:
        parser.error("--repeat must be 0 (off) or 1 or more")

    url = args.api_url.format(lat=f"{args.lat:.4f}", lon=f"{args.lon:.4f}",
                              radius=f"{args.radius:g}")
    output = bridge.UdpOut(args.port, args.target, broadcast=not args.no_broadcast)
    print("INTERNET TRAFFIC TEST - ground tests only, not for flight.")
    print("Internet data is some seconds late.")
    if args.no_ownship:
        print("No heartbeat and no ownship: another source must give them.")
    else:
        print("Stop the bridge on the Raspberry Pi and all other test programs during this test.")
        print(f"Ownship {args.lat:.5f} {args.lon:.5f}, {args.ownship_altitude:.0f} ft, 0 kt")
    print(f"Source: {url}, every {args.poll:g} s")
    if args.repeat > 0:
        print(f"REPEAT ON: the last report of an aircraft is sent again after {args.repeat:g} s "
              f"without a new position, up to a position age of {args.max_age:g} s.")
    print("Destinations: " + "; ".join(output.describe()) + f" (port {args.port})")
    print("Press Ctrl+C to stop.", flush=True)

    responses = queue.Queue()
    SourcePoller(url, args.poll, responses).start()
    sent_reports = {}
    repeated_since_last_line = 0
    next_ownship = time.time()
    ownship_seconds = 0
    try:
        while True:
            now = time.time()
            if now >= next_ownship:
                if not args.no_ownship:
                    for frame in ownship_messages(now, args.lat, args.lon,
                                                  args.ownship_altitude, args.geoid_separation):
                        output.send(frame)
                if args.repeat > 0:
                    repeated_since_last_line += repeat_old_reports(
                        output, sent_reports, args.repeat, args.max_age)
                ownship_seconds += 1
                if ownship_seconds % 10 == 0:
                    output.refresh()
                next_ownship += OWNSHIP_INTERVAL_S
                if next_ownship < now:  # the clock jumped: start again from now
                    next_ownship = now + OWNSHIP_INTERVAL_S
            try:
                response_time_s, aircraft_list, status_text = responses.get(
                    timeout=max(0.0, next_ownship - time.time()))
            except queue.Empty:
                continue
            clock_text = time.strftime("%H:%M:%S")
            if response_time_s is None:
                print(f"{clock_text} source error: {status_text}", flush=True)
                continue
            sent_count, old_count = send_new_positions(output, response_time_s, aircraft_list,
                                                       sent_reports, args.max_age)
            repeat_text = (f", {repeated_since_last_line:3d} repeated" if args.repeat > 0
                           else "")
            repeated_since_last_line = 0
            print(f"{clock_text} {len(aircraft_list):3d} aircraft, {sent_count:3d} new "
                  f"positions sent{repeat_text}, {old_count:3d} too old ({status_text})",
                  flush=True)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
