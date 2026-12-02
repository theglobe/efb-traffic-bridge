#!/usr/bin/env python3
"""GDL90 monitor: receive GDL90 on UDP and print each message in plain text.

This is a debug tool. It does the same job as a navigation app, but it shows all the
messages and all the fields. It does not use the code of the bridge, so it also finds
encoding errors of the bridge.

Use:  python -I gdl90monitor.py [--port 4000] [--only traffic] [--exclude heartbeat]
                                [--raw] [--summary 10] [--quiet] [--pi-power raspberry]
"""
import argparse
import queue
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime

MESSAGE_NAMES = {
    0x00: "HEARTBEAT",
    0x07: "UPLINK",
    0x0A: "OWNSHIP",
    0x0B: "OWNSHIP-GEO-ALT",
    0x14: "TRAFFIC",
    0x65: "FOREFLIGHT",
}

TRACK_TYPE_NAMES = {0: "no track", 1: "true track", 2: "magnetic heading", 3: "true heading"}


# --------------------------------------------------------------------------
# Framing
# --------------------------------------------------------------------------

def _make_crc_table():
    table = []
    for index in range(256):
        crc = index << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


_CRC_TABLE = _make_crc_table()


def crc16(data):
    """CRC-CCITT of the GDL90 specification."""
    crc = 0
    for byte in data:
        crc = _CRC_TABLE[crc >> 8] ^ ((crc << 8) & 0xFFFF) ^ byte
    return crc


def split_frames(datagram):
    """Return a list of (payload, error_text) for each frame in a datagram.

    The payload is the message without flags, escapes and CRC. The error text is None
    when the frame is correct.
    """
    results = []
    for chunk in datagram.split(b"\x7e"):
        if not chunk:
            continue
        unescaped = bytearray()
        escape_next = False
        for byte in chunk:
            if escape_next:
                unescaped.append(byte ^ 0x20)
                escape_next = False
            elif byte == 0x7D:
                escape_next = True
            else:
                unescaped.append(byte)
        if len(unescaped) < 3:
            results.append((bytes(unescaped), "frame too short"))
            continue
        payload = bytes(unescaped[:-2])
        received_crc = unescaped[-2] | (unescaped[-1] << 8)
        calculated_crc = crc16(payload)
        error_text = None
        if received_crc != calculated_crc:
            error_text = f"CRC ERROR (received {received_crc:04X}, calculated {calculated_crc:04X})"
        results.append((payload, error_text))
    return results


# --------------------------------------------------------------------------
# Message decoding. Each function returns one line of text.
# --------------------------------------------------------------------------

def _signed(value, bit_count):
    if value & (1 << (bit_count - 1)):
        value -= 1 << bit_count
    return value


def _flags(byte, names):
    """names: dict bit number -> name. Return the names of the set bits."""
    set_names = [name for bit, name in names.items() if byte & (1 << bit)]
    return ",".join(set_names) if set_names else "-"


def decode_heartbeat(payload):
    if len(payload) != 7:
        return f"wrong length {len(payload)} (expected 7)"
    status_1, status_2 = payload[1], payload[2]
    seconds_since_midnight = ((status_2 >> 7) << 16) | (payload[4] << 8) | payload[3]
    hours, remainder = divmod(seconds_since_midnight, 3600)
    minutes, seconds = divmod(remainder, 60)
    uplink_count = payload[5] >> 3
    basic_and_long_count = ((payload[5] & 0x03) << 8) | payload[6]
    status_1_text = _flags(status_1, {7: "GPS-VALID", 6: "MAINT-REQ", 5: "IDENT",
                                      4: "ADDR-TALKBACK", 3: "GPS-BATT-LOW", 2: "RATCS",
                                      0: "UAT-INIT"})
    status_2_text = _flags(status_2 & 0x7F, {6: "CSA-REQ", 5: "CSA-NOT-AVAIL", 0: "UTC-OK"})
    gps_text = "GPS valid" if status_1 & 0x80 else "GPS NOT valid"
    return (f"{gps_text} | status1 {status_1_text} | status2 {status_2_text} | "
            f"time {hours:02d}:{minutes:02d}:{seconds:02d} UTC | "
            f"messages {basic_and_long_count} (uplink {uplink_count})")


def parse_report(payload):
    """Ownship report (ID 10) or traffic report (ID 20) as a dict. None if the length is wrong.

    A value that the message marks as "not available" is None.
    """
    if len(payload) != 28:
        return None
    altitude_code = (payload[11] << 4) | (payload[12] >> 4)
    misc = payload[12] & 0x0F
    horizontal_velocity = (payload[14] << 4) | (payload[15] >> 4)
    vertical_velocity_code = ((payload[15] & 0x0F) << 8) | payload[16]
    track_type = misc & 0x03
    return {
        "alert_status": payload[1] >> 4,
        "address_type": payload[1] & 0x0F,
        "address": int.from_bytes(payload[2:5], "big"),
        "latitude": _signed(int.from_bytes(payload[5:8], "big"), 24) * 180.0 / (1 << 23),
        "longitude": _signed(int.from_bytes(payload[8:11], "big"), 24) * 180.0 / (1 << 23),
        "altitude_ft": None if altitude_code == 0xFFF else altitude_code * 25 - 1000,
        "airborne": bool(misc & 0x08),
        "extrapolated": bool(misc & 0x04),
        "track_type": track_type,
        "track_deg": None if track_type == 0 else payload[17] * 360.0 / 256.0,
        "nic": payload[13] >> 4,
        "nacp": payload[13] & 0x0F,
        "speed_kt": None if horizontal_velocity == 0xFFF else horizontal_velocity,
        "vertical_fpm": (None if vertical_velocity_code == 0x800
                         else _signed(vertical_velocity_code, 12) * 64),
        "emitter_category": payload[18],
        "callsign": payload[19:27].decode("ascii", "replace").rstrip(),
        "priority": payload[27] >> 4,
    }


def decode_report(payload):
    """Ownship report (ID 10) or traffic report (ID 20)."""
    report = parse_report(payload)
    if report is None:
        return f"wrong length {len(payload)} (expected 28)"

    def value_or_na(value, unit_format):
        return "n/a" if value is None else unit_format.format(value)

    if report["track_deg"] is None:
        track_text = "n/a"
    else:
        track_text = f"{report['track_deg']:.1f} deg ({TRACK_TYPE_NAMES[report['track_type']]})"
    state_text = "airborne" if report["airborne"] else "on ground"
    if report["extrapolated"]:
        state_text += ",EXTRAPOLATED"
    return (f"{report['address']:06X} type {report['address_type']} | "
            f"{report['latitude']:.5f} {report['longitude']:.5f} | "
            f"alt {value_or_na(report['altitude_ft'], '{} ft')} | "
            f"gs {value_or_na(report['speed_kt'], '{} kt')} | trk {track_text} | "
            f"vs {value_or_na(report['vertical_fpm'], '{:+d} fpm')} | "
            f"{state_text} | NIC {report['nic']} NACp {report['nacp']} | "
            f"emitter {report['emitter_category']} | call '{report['callsign']}' | "
            f"alert {report['alert_status']} priority {report['priority']}")


def decode_geometric_altitude(payload):
    if len(payload) != 5:
        return f"wrong length {len(payload)} (expected 5)"
    height_ft = _signed((payload[1] << 8) | payload[2], 16) * 5
    vertical_metrics = (payload[3] << 8) | payload[4]
    vertical_warning = "WARNING" if vertical_metrics & 0x8000 else "no warning"
    figure_of_merit = vertical_metrics & 0x7FFF
    if figure_of_merit == 0x7FFF:
        merit_text = "n/a"
    elif figure_of_merit == 0x7FFE:
        merit_text = "> 32766 m"
    else:
        merit_text = f"{figure_of_merit} m"
    return f"{height_ft} ft | VFOM {merit_text} | {vertical_warning}"


def decode_foreflight(payload):
    if len(payload) < 2:
        return "no sub-ID"
    sub_id = payload[1]
    if sub_id != 0x00:
        return f"sub-ID {sub_id} | {payload[2:].hex(' ')}"
    if len(payload) != 39:
        return f"ID message, wrong length {len(payload)} (expected 39)"
    version = payload[2]
    serial_bytes = payload[3:11]
    serial_text = "n/a" if serial_bytes == b"\xff" * 8 else serial_bytes.hex()
    short_name = payload[11:19].rstrip(b"\x00").decode("ascii", "replace")
    long_name = payload[19:35].rstrip(b"\x00").decode("ascii", "replace")
    capabilities = int.from_bytes(payload[35:39], "big")
    datum_text = "MSL" if capabilities & 0x01 else "WGS-84 ellipsoid"
    return (f"ID | version {version} | serial {serial_text} | '{short_name}' '{long_name}' | "
            f"capabilities {capabilities:08X} (geo alt datum: {datum_text})")


DECODERS = {
    0x00: decode_heartbeat,
    0x0A: decode_report,
    0x0B: decode_geometric_altitude,
    0x14: decode_report,
    0x65: decode_foreflight,
}


def describe(payload):
    """Return (message_id, one line of text) for a payload."""
    message_id = payload[0]
    decoder = DECODERS.get(message_id)
    if decoder is None:
        return message_id, f"not decoded | {payload[1:].hex(' ')}"
    return message_id, decoder(payload)


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

class Statistics:
    """Count the messages and the longest gap for each sender and message ID."""

    def __init__(self):
        self.last_time = {}     # (sender, message_id) -> time of the last message
        self.count = {}         # (sender, message_id) -> count in this period
        self.longest_gap = {}   # (sender, message_id) -> longest gap in this period
        self.crc_errors = 0

    def add(self, sender, message_id, now):
        """Record one message. Return the gap since the previous one, or None."""
        key = (sender, message_id)
        previous_time = self.last_time.get(key)
        gap = None if previous_time is None else now - previous_time
        self.last_time[key] = now
        self.count[key] = self.count.get(key, 0) + 1
        if gap is not None and gap > self.longest_gap.get(key, 0.0):
            self.longest_gap[key] = gap
        return gap

    def report(self, period_seconds):
        lines = [f"--- summary of the last {period_seconds:.0f} s, CRC errors {self.crc_errors} ---"]
        for (sender, message_id) in sorted(self.count):
            key = (sender, message_id)
            name = MESSAGE_NAMES.get(message_id, f"ID {message_id}")
            rate = self.count[key] / period_seconds
            lines.append(f"    {sender:15s} {name:16s} {self.count[key]:5d} messages "
                         f"{rate:6.2f}/s  longest gap {self.longest_gap.get(key, 0.0):.1f} s")
        self.count.clear()
        self.longest_gap.clear()
        self.crc_errors = 0
        return "\n".join(lines)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

MESSAGE_IDS_BY_NAME = {name.lower(): message_id for message_id, name in MESSAGE_NAMES.items()}
MESSAGE_IDS_BY_NAME["geoalt"] = 0x0B


def parse_id_list(text):
    """'traffic,0,0x0B' -> {20, 0, 11}. Names and numbers (decimal or 0x..) can be mixed."""
    message_ids = set()
    for item in text.split(","):
        item = item.strip().lower()
        if not item:
            continue
        if item in MESSAGE_IDS_BY_NAME:
            message_ids.add(MESSAGE_IDS_BY_NAME[item])
            continue
        try:
            message_ids.add(int(item, 0))
        except ValueError:
            known_names = ", ".join(sorted(MESSAGE_IDS_BY_NAME))
            raise argparse.ArgumentTypeError(
                f"unknown message type '{item}'. Use a number or one of: {known_names}")
    return message_ids


def is_shown(message_id, only_ids, excluded_ids):
    """True when the filter options let this message be printed."""
    if only_ids is not None and message_id not in only_ids:
        return False
    return message_id not in excluded_ids


SILENCE_WARNING_SECONDS = 10.0   # the bridge sends a heartbeat each second


def local_addresses():
    """Return the IPv4 addresses of this computer, or an empty list if they are not known."""
    try:
        address_records = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return sorted({record[4][0] for record in address_records})


def silence_warning(silent_seconds):
    addresses = ", ".join(local_addresses()) or "not known"
    return (f"WARNING: no GDL90 received for {silent_seconds:.0f} s. Addresses of this "
            f"computer: {addresses}. Make sure that this computer is on the same network as "
            f"the bridge (Pi hotspot: 10.42.0.x). On Windows, a network of the type 'Public' "
            f"can block the messages (see README section 2.4).")


# --------------------------------------------------------------------------
# Power state of the Raspberry Pi, read over SSH
# --------------------------------------------------------------------------

PI_POWER_COMMAND = "vcgencmd get_throttled; dmesg | grep -c 'Undervoltage detected'"
SSH_TIMEOUT_SECONDS = 15

# Bits of the 'vcgencmd get_throttled' value.
THROTTLED_FLAGS = {
    0: "UNDERVOLTAGE-NOW",
    1: "FREQ-CAPPED-NOW",
    2: "THROTTLED-NOW",
    3: "TEMP-LIMIT-NOW",
    16: "undervoltage-since-boot",
    17: "freq-capped-since-boot",
    18: "throttled-since-boot",
    19: "temp-limit-since-boot",
}


def parse_pi_power(command_output):
    """Return (throttled_value, undervoltage_count) from the output of PI_POWER_COMMAND.

    Raise ValueError when the output does not have the expected form.
    """
    lines = command_output.split()
    if len(lines) != 2 or not lines[0].startswith("throttled="):
        raise ValueError(f"unexpected output: {command_output.strip()!r}")
    throttled_value = int(lines[0].split("=", 1)[1], 16)
    undervoltage_count = int(lines[1])
    return throttled_value, undervoltage_count


def describe_pi_power(throttled_value, undervoltage_count):
    set_names = [name for bit, name in THROTTLED_FLAGS.items() if throttled_value & (1 << bit)]
    state_text = "power OK" if throttled_value & 0x1 == 0 else "UNDERVOLTAGE NOW"
    return (f"{state_text} | throttled=0x{throttled_value:X} ({','.join(set_names) or '-'}) | "
            f"{undervoltage_count} undervoltage events in the kernel log since boot")


class PiPowerPoller(threading.Thread):
    """Read the power state of the Pi over SSH at an interval.

    The thread puts a line of text in the queue for the first reading, for each change and for
    each change of the SSH result (failed or working again). The main loop prints the lines.
    The SSH key must be loaded: BatchMode prevents a password prompt.
    """

    def __init__(self, ssh_host, interval_seconds, output_lines):
        super().__init__(daemon=True)
        self.ssh_host = ssh_host
        self.interval_seconds = interval_seconds
        self.output_lines = output_lines

    def read_once(self):
        """Return (throttled_value, undervoltage_count). Raise OSError or ValueError on failure."""
        command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", self.ssh_host,
                   PI_POWER_COMMAND]
        try:
            result = subprocess.run(command, capture_output=True, text=True,
                                    timeout=SSH_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            raise OSError(f"no answer in {SSH_TIMEOUT_SECONDS} s")
        if result.returncode == 255:   # ssh itself failed
            raise OSError(result.stderr.strip() or "ssh failed")
        return parse_pi_power(result.stdout)

    def run(self):
        last_reading = None
        last_error = None
        while True:
            try:
                reading = self.read_once()
            except (OSError, ValueError) as error:
                if str(error) != last_error:
                    self.output_lines.put(f"cannot read the power state of "
                                          f"'{self.ssh_host}': {error}")
                    last_error = str(error)
            else:
                if last_error is not None:
                    self.output_lines.put(f"power state of '{self.ssh_host}' readable again")
                    last_error = None
                if reading != last_reading:
                    self.output_lines.put(describe_pi_power(*reading))
                    last_reading = reading
            time.sleep(self.interval_seconds)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print all GDL90 messages received on UDP")
    parser.add_argument("--port", type=int, default=4000, help="UDP port (default 4000)")
    parser.add_argument("--only", type=parse_id_list, metavar="TYPES",
                        help="print only these message types, e.g. traffic or 0,10,11. "
                             "Names: heartbeat, ownship, geoalt, traffic, foreflight, uplink")
    parser.add_argument("--exclude", type=parse_id_list, default=set(), metavar="TYPES",
                        help="do not print these message types, e.g. heartbeat,foreflight")
    parser.add_argument("--raw", action="store_true", help="also print each payload in hex")
    parser.add_argument("--summary", type=float, default=0, metavar="SECONDS",
                        help="print the rate and the longest gap of each message type at "
                             "this interval (default: off)")
    parser.add_argument("--quiet", action="store_true",
                        help="do not print the messages (use with --summary)")
    parser.add_argument("--pi-power", metavar="SSH_HOST",
                        help="also read the power state (undervoltage) of the Raspberry Pi "
                             "over SSH, e.g. raspberry. Prints a line at start and at each change")
    parser.add_argument("--pi-power-interval", type=float, default=10.0, metavar="SECONDS",
                        help="interval of the power state reading (default 10)")
    args = parser.parse_args(argv)

    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Let other programs (for example SkyDemon Plan) use the same port.
    receiver.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    receiver.bind(("", args.port))
    receiver.settimeout(1.0)
    addresses = ", ".join(local_addresses()) or "not known"
    print(f"Listening for GDL90 on UDP port {args.port}, on all networks of this computer "
          f"({addresses}). Press Ctrl+C to stop.", flush=True)

    power_lines = queue.Queue()
    if args.pi_power:
        PiPowerPoller(args.pi_power, args.pi_power_interval, power_lines).start()
        print(f"Reading the power state of '{args.pi_power}' over SSH every "
              f"{args.pi_power_interval:.0f} s.", flush=True)

    statistics = Statistics()
    period_start = time.time()
    last_receive_time = time.monotonic()
    silence_reported = False
    try:
        while True:
            try:
                datagram, (sender, _sender_port) = receiver.recvfrom(4096)
            except socket.timeout:
                datagram = None
            now = time.time()
            while not power_lines.empty():   # the power lines are printed even with --quiet
                stamp = datetime.fromtimestamp(now).strftime("%H:%M:%S.%f")[:-3]
                print(f"{stamp} {args.pi_power:15s} {'PI-POWER':16s}        | "
                      f"{power_lines.get()}", flush=True)
            silent_seconds = time.monotonic() - last_receive_time
            if datagram is None and not silence_reported and silent_seconds >= SILENCE_WARNING_SECONDS:
                print(silence_warning(silent_seconds), flush=True)
                silence_reported = True
            if datagram is not None:
                last_receive_time = time.monotonic()
                if silence_reported:
                    print(f"Receiving again, after {silent_seconds:.0f} s without data.", flush=True)
                    silence_reported = False
                for payload, error_text in split_frames(datagram):
                    stamp = datetime.fromtimestamp(now).strftime("%H:%M:%S.%f")[:-3]
                    if error_text is not None:
                        statistics.crc_errors += 1
                        if not args.quiet:
                            print(f"{stamp} {sender:15s} {error_text} | "
                                  f"{payload.hex(' ')}", flush=True)
                        continue
                    if not payload:
                        continue
                    message_id, text = describe(payload)
                    gap = statistics.add(sender, message_id, now)
                    if args.quiet or not is_shown(message_id, args.only, args.exclude):
                        continue
                    name = MESSAGE_NAMES.get(message_id, f"ID {message_id}")
                    gap_text = "  new " if gap is None else f"{gap:5.2f}s"
                    print(f"{stamp} {sender:15s} {name:16s} +{gap_text} | {text}", flush=True)
                    if args.raw:
                        print(f"{'':37s}raw {payload.hex(' ')}", flush=True)
            if args.summary and now - period_start >= args.summary:
                print(statistics.report(now - period_start), flush=True)
                period_start = now
    except KeyboardInterrupt:
        print("Stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
