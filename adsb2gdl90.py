#!/usr/bin/env python3
"""ADS-B (1090 MHz) -> GDL90 bridge.

Reads raw Mode S frames from an ADS-B decoder (RTL1090, dump1090, readsb ...)
over TCP, in Beast binary or AVR raw format, decodes the ADS-B extended
squitters (DF17/DF18) and broadcasts them as GDL90 (heartbeat, ownship and
traffic reports) over UDP, port 4000 by default.

Standard library only.
"""

import argparse
import ipaddress
import math
import os
import queue
import socket
import sys
import threading
import time
from datetime import datetime

# --------------------------------------------------------------------------
# Mode S CRC-24
# --------------------------------------------------------------------------

_MODES_POLY = 0xFFF409


def _make_modes_table():
    table = []
    for i in range(256):
        crc = i << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1000000 | _MODES_POLY
        table.append(crc & 0xFFFFFF)
    return table


_MODES_TABLE = _make_modes_table()


def modes_crc(data):
    """Remainder of the whole frame (parity included); 0 means a valid DF17/18."""
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFFFF) ^ _MODES_TABLE[(crc >> 16) ^ b]
    return crc


# --------------------------------------------------------------------------
# ADS-B decoding helpers
# --------------------------------------------------------------------------

_CHARSET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ#####_###############0123456789######"


def bits(value, first, last, width=56):
    """Bits first..last (1-based, MSB first) of a width-bit integer."""
    return (value >> (width - last)) & ((1 << (last - first + 1)) - 1)


def _gray_to_bin(n):
    out = 0
    while n:
        out ^= n
        n >>= 1
    return out


def decode_altitude(ac12):
    """12-bit ADS-B altitude field -> feet, or None."""
    if ac12 == 0:
        return None
    if ac12 & 0x10:  # Q bit: 25 ft steps
        n = ((ac12 & 0xFE0) >> 1) | (ac12 & 0xF)
        return n * 25 - 1000
    # Q = 0: Gillham code, 100 ft steps
    c1, a1, c2, a2 = (ac12 >> 11) & 1, (ac12 >> 10) & 1, (ac12 >> 9) & 1, (ac12 >> 8) & 1
    c4, a4, b1 = (ac12 >> 7) & 1, (ac12 >> 6) & 1, (ac12 >> 5) & 1
    b2, d2, b4, d4 = (ac12 >> 3) & 1, (ac12 >> 2) & 1, (ac12 >> 1) & 1, ac12 & 1
    n500 = _gray_to_bin(d2 << 7 | d4 << 6 | a1 << 5 | a2 << 4 | a4 << 3 | b1 << 2 | b2 << 1 | b4)
    n100 = _gray_to_bin(c1 << 2 | c2 << 1 | c4)
    if n100 in (0, 5, 6):
        return None
    if n100 == 7:
        n100 = 5
    if n500 & 1:
        n100 = 6 - n100
    return n500 * 500 + n100 * 100 - 1300


def cpr_nl(lat):
    lat = abs(lat)
    if lat == 0:
        return 59
    if lat == 87:
        return 2
    if lat > 87:
        return 1
    nz = 15
    a = 1 - math.cos(math.pi / (2 * nz))
    b = math.cos(math.pi / 180.0 * lat) ** 2
    return int(math.floor(2 * math.pi / math.acos(1 - a / b)))


def cpr_global(lat_e, lon_e, lat_o, lon_o, odd_is_newer):
    """Airborne CPR global decode. Inputs are 17-bit raw values."""
    lat_e, lon_e, lat_o, lon_o = (v / 131072.0 for v in (lat_e, lon_e, lat_o, lon_o))
    j = math.floor(59 * lat_e - 60 * lat_o + 0.5)
    rlat_e = (360.0 / 60) * (j % 60 + lat_e)
    rlat_o = (360.0 / 59) * (j % 59 + lat_o)
    if rlat_e >= 270:
        rlat_e -= 360
    if rlat_o >= 270:
        rlat_o -= 360
    if not (-90 <= rlat_e <= 90 and -90 <= rlat_o <= 90):
        return None
    if cpr_nl(rlat_e) != cpr_nl(rlat_o):
        return None
    if odd_is_newer:
        lat = rlat_o
        ni = max(cpr_nl(rlat_o) - 1, 1)
    else:
        lat = rlat_e
        ni = max(cpr_nl(rlat_e), 1)
    nl = cpr_nl(lat)
    m = math.floor(lon_e * (nl - 1) - lon_o * nl + 0.5)
    lon = (360.0 / ni) * (m % ni + (lon_o if odd_is_newer else lon_e))
    if lon >= 180:
        lon -= 360
    return lat, lon


def cpr_local(lat_cpr, lon_cpr, odd, ref_lat, ref_lon, span=360.0):
    """CPR local decode relative to a reference position (span 90 for surface)."""
    lat_cpr /= 131072.0
    lon_cpr /= 131072.0
    dlat = span / (59 if odd else 60)
    j = math.floor(ref_lat / dlat) + math.floor(0.5 + (ref_lat % dlat) / dlat - lat_cpr)
    lat = dlat * (j + lat_cpr)
    ni = max(cpr_nl(lat) - (1 if odd else 0), 1)
    dlon = span / ni
    m = math.floor(ref_lon / dlon) + math.floor(0.5 + (ref_lon % dlon) / dlon - lon_cpr)
    lon = dlon * (m + lon_cpr)
    if lon >= 180:
        lon -= 360
    return lat, lon


def surface_speed(mov):
    """Surface movement field -> knots, or None."""
    if mov == 0 or mov > 124:
        return None
    if mov == 1:
        return 0.0
    if mov <= 8:
        return 0.125 * (mov - 1)
    if mov <= 12:
        return 1.0 + 0.25 * (mov - 9)
    if mov <= 38:
        return 2.0 + 0.5 * (mov - 13)
    if mov <= 93:
        return 15.0 + (mov - 39)
    if mov <= 108:
        return 70.0 + 2 * (mov - 94)
    if mov <= 123:
        return 100.0 + 5 * (mov - 109)
    return 175.0


def distance_nm(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3440.065 * 2 * math.asin(math.sqrt(a))


# Position type code -> NIC (only the cases that do not depend on supplement bits)
_NIC_FROM_TC = {5: 11, 6: 10, 7: 8, 8: 0, 9: 11, 10: 10, 11: 9, 12: 7, 13: 6, 14: 5,
                15: 4, 16: 2, 17: 1, 18: 0, 20: 11, 21: 9, 22: 0}

# ADS-B (type code, category) -> GDL90 emitter category
_EMITTER = {
    (4, 1): 1, (4, 2): 2, (4, 3): 3, (4, 4): 4, (4, 5): 5, (4, 6): 6, (4, 7): 7,
    (3, 1): 9, (3, 2): 10, (3, 3): 11, (3, 4): 12, (3, 6): 14, (3, 7): 15,
    (2, 1): 17, (2, 2): 18, (2, 3): 19, (2, 4): 20, (2, 5): 21,
}


class Aircraft:
    __slots__ = ("icao", "addr_type", "callsign", "emitter", "lat", "lon", "alt",
                 "speed", "track", "track_type", "vrate", "on_ground", "nic", "nacp",
                 "last_seen", "last_pos", "last_update", "cpr", "rejects", "msgs", "pos_new")

    def __init__(self, icao, now):
        self.icao = icao
        self.addr_type = 0
        self.callsign = ""
        self.emitter = 0
        self.lat = self.lon = self.alt = None
        self.speed = self.track = self.vrate = None
        self.track_type = 0
        self.on_ground = False
        self.nic = 0
        self.nacp = 0
        self.last_seen = now
        self.last_pos = 0.0
        self.last_update = 0.0
        self.cpr = [None, None]  # (lat_cpr, lon_cpr, time) for even / odd
        self.rejects = 0
        self.msgs = 0
        self.pos_new = False


class Tracker:
    """Keeps the state of every aircraft heard and decodes DF17/DF18 frames."""

    CPR_PAIR_WINDOW = 10.0   # seconds between even and odd frame for a global decode
    LOCAL_REF_MAX_AGE = 120  # seconds a previous position remains a valid reference
    MAX_SPEED_KT = 2000.0

    def __init__(self, ref_lat=None, ref_lon=None, on_position=None):
        self.on_position = on_position   # called with a report tuple for each new position received
        self.aircraft = {}
        self.ref = (ref_lat, ref_lon) if ref_lat is not None and ref_lon is not None else None
        self.lock = threading.Lock()
        self.frames = 0       # valid extended squitters
        self.bad_crc = 0
        self.counter = 0

    def handle(self, frame, now=None):
        """Process one 14 byte Mode S frame. Returns the Aircraft updated or None."""
        if len(frame) != 14:
            return None
        df = frame[0] >> 3
        if df not in (17, 18):
            return None
        if modes_crc(frame) != 0:
            self.bad_crc += 1
            return None
        addr_type = 0
        if df == 18:
            cf = frame[0] & 7
            if cf not in (0, 1):  # only ADS-B from non-transponder devices
                return None
            addr_type = 0 if cf == 0 else 1
        now = time.time() if now is None else now
        icao = int.from_bytes(frame[1:4], "big")
        me = int.from_bytes(frame[4:11], "big")
        tc = bits(me, 1, 5)
        with self.lock:
            ac = self.aircraft.get(icao)
            if ac is None:
                ac = self.aircraft[icao] = Aircraft(icao, now)
            ac.addr_type = addr_type
            ac.last_seen = now
            ac.msgs += 1
            self.frames += 1
            self.counter += 1
            if 1 <= tc <= 4:
                self._identification(ac, me, tc)
            elif 5 <= tc <= 8:
                self._surface(ac, me, tc, now)
            elif 9 <= tc <= 18 or 20 <= tc <= 22:
                self._airborne(ac, me, tc, now)
            elif tc == 19:
                self._velocity(ac, me)
            elif tc == 31:
                self._operational(ac, me)
            report = None
            if ac.pos_new:
                ac.pos_new = False
                report = (ac.icao, ac.addr_type, ac.lat, ac.lon, ac.alt, ac.speed, ac.track,
                          ac.track_type, ac.vrate, ac.on_ground, ac.nic, ac.nacp,
                          ac.emitter, ac.callsign)
        if report is not None and self.on_position is not None:
            self.on_position(report)
        return ac

    # -- message types ------------------------------------------------------

    def _identification(self, ac, me, tc):
        cat = bits(me, 6, 8)
        name = "".join(_CHARSET[bits(me, 9 + 6 * i, 14 + 6 * i)] for i in range(8))
        ac.callsign = name.replace("#", "").replace("_", " ").strip()
        ac.emitter = _EMITTER.get((tc, cat), 0)

    def _operational(self, ac, me):
        if bits(me, 6, 8) != 0:  # airborne status subtype only
            return
        nacp = bits(me, 45, 48)
        if nacp:
            ac.nacp = nacp

    def _velocity(self, ac, me):
        st = bits(me, 6, 8)
        if st in (1, 2):
            mult = 1 if st == 1 else 4
            v_ew, v_ns = bits(me, 15, 24), bits(me, 26, 35)
            if v_ew and v_ns:
                v_ew = (v_ew - 1) * mult * (-1 if bits(me, 14, 14) else 1)
                v_ns = (v_ns - 1) * mult * (-1 if bits(me, 25, 25) else 1)
                ac.speed = math.hypot(v_ew, v_ns)
                ac.track = math.degrees(math.atan2(v_ew, v_ns)) % 360
                ac.track_type = 1  # true track angle
        elif st in (3, 4):
            if bits(me, 14, 14):
                ac.track = bits(me, 15, 24) * 360.0 / 1024
                ac.track_type = 2  # magnetic heading
            spd = bits(me, 26, 35)
            if spd:
                ac.speed = (spd - 1) * (1 if st == 3 else 4)
        else:
            return
        vr = bits(me, 38, 46)
        if vr:
            ac.vrate = (vr - 1) * 64 * (-1 if bits(me, 37, 37) else 1)

    def _airborne(self, ac, me, tc, now):
        if tc <= 18:
            alt = decode_altitude(bits(me, 9, 20))
            if alt is not None:
                ac.alt = alt
        ac.nic = _NIC_FROM_TC.get(tc, 0)
        ac.on_ground = False
        odd = bits(me, 22, 22)
        lat_cpr, lon_cpr = bits(me, 23, 39), bits(me, 40, 56)
        ac.cpr[odd] = (lat_cpr, lon_cpr, now)
        other = ac.cpr[odd ^ 1]
        pos = None
        if other is not None and now - other[2] <= self.CPR_PAIR_WINDOW:
            if odd:
                pos = cpr_global(other[0], other[1], lat_cpr, lon_cpr, True)
            else:
                pos = cpr_global(lat_cpr, lon_cpr, other[0], other[1], False)
        if pos is None:
            ref = self._reference(ac, now)
            if ref is not None:
                pos = cpr_local(lat_cpr, lon_cpr, odd, ref[0], ref[1])
        self._accept(ac, pos, now)

    def _surface(self, ac, me, tc, now):
        ac.on_ground = True
        ac.nic = _NIC_FROM_TC.get(tc, 0)
        spd = surface_speed(bits(me, 6, 12))
        if spd is not None:
            ac.speed = spd
        if bits(me, 13, 13):
            ac.track = bits(me, 14, 20) * 360.0 / 128
            ac.track_type = 1
        ac.alt = None
        ac.vrate = None
        ref = self._reference(ac, now)
        if ref is None:
            return
        odd = bits(me, 22, 22)
        pos = cpr_local(bits(me, 23, 39), bits(me, 40, 56), odd, ref[0], ref[1], span=90.0)
        self._accept(ac, pos, now)

    def _reference(self, ac, now):
        if ac.lat is not None and now - ac.last_pos <= self.LOCAL_REF_MAX_AGE:
            return ac.lat, ac.lon
        return self.ref

    def _accept(self, ac, pos, now):
        if pos is None:
            return
        lat, lon = pos
        if not (-90 <= lat <= 90 and -180 <= lon < 180):
            return
        if ac.lat is not None and now - ac.last_pos <= self.LOCAL_REF_MAX_AGE:
            dt = max(now - ac.last_pos, 1.0)
            kt = distance_nm(ac.lat, ac.lon, lat, lon) / dt * 3600
            if kt > self.MAX_SPEED_KT and ac.rejects < 3:
                ac.rejects += 1
                return
        ac.rejects = 0
        ac.lat, ac.lon = lat, lon
        ac.last_pos = now
        ac.pos_new = True

    def expire(self, now, max_age):
        with self.lock:
            for k in [k for k, a in self.aircraft.items() if now - a.last_seen > max_age]:
                del self.aircraft[k]

    def take_counter(self):
        with self.lock:
            n, self.counter = self.counter, 0
        return n


# --------------------------------------------------------------------------
# GDL90 encoding
# --------------------------------------------------------------------------

def _make_gdl_table():
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


_GDL_TABLE = _make_gdl_table()


def gdl_crc(data):
    crc = 0
    for b in data:
        crc = _GDL_TABLE[crc >> 8] ^ ((crc << 8) & 0xFFFF) ^ b
    return crc


def gdl_frame(payload):
    """Add CRC (LSB first), byte-stuff and wrap with 0x7E flags."""
    crc = gdl_crc(payload)
    raw = bytes(payload) + bytes((crc & 0xFF, crc >> 8))
    out = bytearray([0x7E])
    for b in raw:
        if b in (0x7D, 0x7E):
            out += bytes((0x7D, b ^ 0x20))
        else:
            out.append(b)
    out.append(0x7E)
    return bytes(out)


def gdl_heartbeat(now, gps_valid, msg_count=0, utc_ok=True):
    secs = int(now % 86400)
    s1 = 0x01 | (0x80 if gps_valid else 0)
    s2 = (0x01 if utc_ok else 0) | ((secs >> 16) << 7)
    count = min(msg_count, 1023)
    return gdl_frame(bytes((0x00, s1, s2, secs & 0xFF, (secs >> 8) & 0xFF,
                            (count >> 8) & 0x03, count & 0xFF)))


def gdl_foreflight_id(name="ADSB2GDL", long_name="ADS-B to GDL90"):
    msg = bytearray((0x65, 0x00, 0x01))
    msg += b"\xff" * 8
    msg += name.encode("ascii", "replace")[:8].ljust(8, b"\x00")
    msg += long_name.encode("ascii", "replace")[:16].ljust(16, b"\x00")
    # Capabilities, bit 0 = 0: the ownship geometric altitude (ID 11) is height above the WGS-84
    # ellipsoid, as the GDL90 specification defines it. Bits 1-2 = 0: internet use unrestricted.
    msg += bytes((0, 0, 0, 0x00))
    return gdl_frame(bytes(msg))


def _s24(deg):
    return int(round(deg / (180.0 / (1 << 23)))) & 0xFFFFFF


def gdl_traffic(msg_id, icao, addr_type, lat, lon, alt, speed, track, track_type, vrate,
                airborne, nic, nacp, emitter, callsign):
    """Traffic report (msg_id 20) or ownship report (msg_id 10)."""
    la, lo = _s24(lat), _s24(lon)
    if alt is None:
        a12 = 0xFFF
    else:
        a12 = max(0, min(0xFFE, int(round((alt + 1000) / 25.0))))
    misc = (0x8 if airborne else 0) | (track_type & 0x3 if track is not None else 0)
    hv = 0xFFF if speed is None else max(0, min(0xFFE, int(round(speed))))
    if vrate is None:
        vv = 0x800
    else:
        vv = max(-0x1FE, min(0x1FE, int(round(vrate / 64.0)))) & 0xFFF
    trk = 0 if track is None else int(round(track * 256.0 / 360.0)) & 0xFF
    call = callsign.upper().encode("ascii", "replace")[:8].ljust(8, b" ")
    msg = bytearray((msg_id, addr_type & 0xF))
    msg += icao.to_bytes(3, "big")
    msg += la.to_bytes(3, "big") + lo.to_bytes(3, "big")
    msg += bytes((a12 >> 4, ((a12 & 0xF) << 4) | misc, ((nic & 0xF) << 4) | (nacp & 0xF),
                  hv >> 4, ((hv & 0xF) << 4) | (vv >> 8), vv & 0xFF, trk, emitter & 0xFF))
    msg += call
    msg.append(0)  # priority / spare
    return gdl_frame(bytes(msg))


VFOM_NOT_AVAILABLE = 0x7FFF   # vertical figure of merit: the GPS does not report it


def gdl_ownship_geo_alt(height_above_ellipsoid_ft):
    """Ownship geometric altitude (ID 11): height above the WGS-84 ellipsoid in 5 ft steps.

    The vertical warning bit is 0 and the vertical figure of merit is "not available".
    """
    altitude_steps = int(round(height_above_ellipsoid_ft / 5.0)) & 0xFFFF
    vertical_metrics = VFOM_NOT_AVAILABLE
    return gdl_frame(bytes((0x0B, altitude_steps >> 8, altitude_steps & 0xFF,
                            vertical_metrics >> 8, vertical_metrics & 0xFF)))


# --------------------------------------------------------------------------
# Input: Beast / AVR frames from TCP
# --------------------------------------------------------------------------

_BEAST_LEN = {0x31: 2, 0x32: 7, 0x33: 14}


def parse_beast(buf):
    """Extract Mode S frames from a Beast byte buffer.

    Returns (frames, remaining_buffer); frames are bytes of 7 or 14 bytes.
    """
    frames = []
    i, n = 0, len(buf)
    while i < n:
        if buf[i] != 0x1A:
            i += 1
            continue
        if i + 1 >= n:
            break
        length = _BEAST_LEN.get(buf[i + 1])
        if length is None:
            i += 1 if buf[i + 1] != 0x1A else 2
            continue
        j = i + 2
        body = bytearray()
        need = 7 + length  # 6 byte timestamp + signal + message
        broken = False
        while len(body) < need and j < n:
            b = buf[j]
            if b == 0x1A:
                if j + 1 >= n:
                    break
                if buf[j + 1] != 0x1A:  # unescaped marker: frame was truncated
                    broken = True
                    break
                j += 1
            body.append(b)
            j += 1
        if broken:
            i = j
            continue
        if len(body) < need:
            break
        frames.append(bytes(body[7:]))
        i = j
    return frames, bytes(buf[i:])


def parse_avr(buf):
    """Extract frames from AVR raw text: '*8D...;' or '@<12 hex timestamp>8D...;'."""
    frames = []
    while True:
        end = buf.find(b";")
        if end < 0:
            break
        line, buf = buf[:end], buf[end + 1:]
        line = line.lstrip(b"\r\n \t")
        if line[:1] == b"*":
            hexstr = line[1:]
        elif line[:1] == b"@":
            hexstr = line[13:]
        else:
            continue
        try:
            frames.append(bytes.fromhex(hexstr.decode("ascii")))
        except ValueError:
            pass
    if len(buf) > 4096:
        buf = b""
    return frames, buf


class Reader(threading.Thread):
    def __init__(self, host, port, fmt, tracker, verbose=False):
        super().__init__(daemon=True)
        self.host, self.port, self.fmt = host, port, fmt
        self.tracker = tracker
        self.verbose = verbose
        self.connected = False

    def run(self):
        warned = False
        while True:
            try:
                with socket.create_connection((self.host, self.port), timeout=5) as s:
                    s.settimeout(30)
                    self.connected = True
                    warned = False
                    print(f"Connected to decoder at {self.host}:{self.port}", flush=True)
                    self._pump(s)
            except OSError as e:
                if not warned:
                    print(f"Cannot read from {self.host}:{self.port} ({e}); retrying ...", flush=True)
                    warned = True
            self.connected = False
            time.sleep(2)

    def _pump(self, s):
        fmt = self.fmt
        buf = b""
        while True:
            data = s.recv(65536)
            if not data:
                print("Decoder closed the connection", flush=True)
                return
            buf += data
            if fmt == "auto":
                first = buf.lstrip(b"\r\n \t")[:1]
                if first == b"\x1a":
                    fmt = "beast"
                elif first in (b"*", b"@"):
                    fmt = "avr"
                else:
                    buf = buf[-4096:]
                    continue
                print(f"Detected {fmt.upper()} input format", flush=True)
            frames, buf = (parse_beast if fmt == "beast" else parse_avr)(buf)
            for f in frames:
                if self.verbose and len(f) == 14 and (f[0] >> 3) in (17, 18):
                    print("RX", f.hex().upper(), flush=True)
                self.tracker.handle(f)


# --------------------------------------------------------------------------
# Input: GPS (NMEA 0183) for the ownship position
# --------------------------------------------------------------------------

def nmea_checksum_ok(line):
    """True for '$....*HH' with a correct XOR checksum."""
    if not line.startswith("$") or line[-3:-2] != "*":
        return False
    calc = 0
    for ch in line[1:-3]:
        calc ^= ord(ch)
    try:
        return calc == int(line[-2:], 16)
    except ValueError:
        return False


def _nmea_deg(value, hemi, deg_digits):
    if not value or not hemi:
        return None
    try:
        deg = int(value[:deg_digits]) + float(value[deg_digits:]) / 60.0
    except ValueError:
        return None
    return -deg if hemi in "SW" else deg


def _nmea_secs(field):
    """hhmmss(.sss) -> seconds since midnight UTC."""
    try:
        return int(field[0:2]) * 3600 + int(field[2:4]) * 60 + float(field[4:])
    except (ValueError, IndexError):
        return None


def _num(field):
    try:
        return float(field)
    except ValueError:
        return None


def epu_to_nacp(epu_m):
    for limit, nacp in ((3, 11), (10, 10), (30, 9), (93, 8), (185, 7), (556, 6), (926, 5),
                        (1852, 4), (3704, 3), (7408, 2), (18520, 1)):
        if epu_m < limit:
            return nacp
    return 0


def epu_to_nic(epu_m):
    for limit, nic in ((7.5, 11), (25, 10), (75, 9), (185, 8), (370, 7), (1111, 6)):
        if epu_m < limit:
            return nic
    return 0


class Gps:
    """Latest GPS state, fed with NMEA sentences (RMC and GGA)."""

    FIX_TIMEOUT = 2.5     # seconds without a valid sentence before the fix is reported lost
    GGA_TIMEOUT = 3.0     # seconds an altitude / HDOP stays valid without a new GGA sentence

    def __init__(self, on_fix=None):
        self.on_fix = on_fix               # called with snapshot() when a new position is received
        self.lock = threading.Lock()
        self.new_fix = False
        self.lat = self.lon = None
        self.speed = self.track = None     # knots, degrees true
        self.alt_msl_ft = self.geoid_m = None
        self.hdop = None
        self.sats = 0
        self.utc_offset = None             # GPS time of day minus system time of day
        self.last_valid = 0.0
        self.gga_time = 0.0                # when altitude, HDOP and satellites were last received
        self.sentences = 0

    def feed(self, line, now=None):
        """Process one NMEA sentence. Returns True if it was understood."""
        line = line.strip()
        if not nmea_checksum_ok(line):
            return False
        now = time.time() if now is None else now
        f = line[1:-3].split(",")
        kind = f[0][2:]
        with self.lock:
            self.sentences += 1
            self.new_fix = False
            if kind == "RMC" and len(f) >= 9:
                mode_ok = len(f) < 13 or f[12] not in ("N", "")  # NMEA 2.3 mode indicator
                if f[2] == "A" and mode_ok:
                    lat, lon = _nmea_deg(f[3], f[4], 2), _nmea_deg(f[5], f[6], 3)
                    secs = _nmea_secs(f[1])
                    if lat is None or lon is None:
                        return True
                    self.lat, self.lon = lat, lon
                    self.speed = _num(f[7])
                    self.track = _num(f[8])
                    self.last_valid = now
                    self.new_fix = True
                    if secs is not None:
                        off = (secs - now % 86400 + 43200) % 86400 - 43200
                        self.utc_offset = off
            elif kind == "GGA" and len(f) >= 12:
                if f[6] not in ("", "0"):
                    self.sats = int(_num(f[7]) or 0)
                    self.hdop = _num(f[8])
                    alt = _num(f[9])
                    self.geoid_m = _num(f[11])
                    self.alt_msl_ft = None if alt is None else alt / _FT
                    self.gga_time = now
                    if self.lat is None or now - self.last_valid > self.FIX_TIMEOUT:
                        # no usable RMC (GGA-only receiver): take the position from GGA
                        lat, lon = _nmea_deg(f[2], f[3], 2), _nmea_deg(f[4], f[5], 3)
                        if lat is not None and lon is not None:
                            self.lat, self.lon, self.last_valid = lat, lon, now
                            self.speed = self.track = None
                            self.new_fix = True
                else:  # GGA says no fix: no altitude, no HDOP
                    self.sats = int(_num(f[7]) or 0) if len(f) > 7 else 0
                    self.alt_msl_ft = self.hdop = None
            else:
                return False
        if self.new_fix and self.on_fix is not None:
            self.on_fix(self.snapshot(now))
        return True

    def snapshot(self, now=None):
        """Dict describing the current ownship state, or None without a valid fix."""
        now = time.time() if now is None else now
        with self.lock:
            if self.lat is None or now - self.last_valid > self.FIX_TIMEOUT:
                return None
            speed = self.speed
            track = self.track if (speed is not None and speed >= 2.0) else None
            fresh = now - self.gga_time <= self.GGA_TIMEOUT
            alt = self.alt_msl_ft if fresh else None
            hdop = self.hdop if fresh else None
            geo = None
            if alt is not None and self.geoid_m is not None:
                geo = alt + self.geoid_m / _FT
            epu = None if hdop is None else hdop * 5.0   # accuracy category from the reported HDOP
            return {"stamp": self.last_valid, "lat": self.lat, "lon": self.lon,
                    "speed": speed, "track": track, "alt": alt, "geo_alt": geo,
                    "nic": 0 if epu is None else epu_to_nic(epu),
                    "nacp": 0 if epu is None else epu_to_nacp(epu),
                    "sats": self.sats, "hdop": hdop}

    def time_offset(self, now=None):
        """Seconds to add to the system clock to get UTC time of day, or None if GPS time is unknown."""
        now = time.time() if now is None else now
        with self.lock:
            if self.utc_offset is None or now - self.last_valid > 60:
                return None
            return self.utc_offset


class GpsReader(threading.Thread):
    """Reads NMEA lines from a serial device (Linux) or 'tcp:host:port' into a Gps object."""

    def __init__(self, spec, baud, gps):
        super().__init__(daemon=True)
        self.spec, self.baud, self.gps = spec, baud, gps
        self.connected = False

    def run(self):
        warned = False
        while True:
            try:
                if self.spec.startswith("tcp:"):
                    host, _, port = self.spec[4:].rpartition(":")
                    with socket.create_connection((host or "127.0.0.1", int(port)), timeout=5) as s:
                        s.settimeout(10)
                        self._lines(lambda: s.recv(4096))
                else:
                    self._serial()
            except (OSError, ValueError) as e:
                if not warned:
                    print(f"GPS {self.spec}: {e}; retrying ...", flush=True)
                    warned = True
            else:
                warned = False
            self.connected = False
            time.sleep(2)

    def _serial(self):
        import termios
        speed = getattr(termios, f"B{self.baud}", None)
        if speed is None:
            raise ValueError(f"unsupported GPS baud rate {self.baud}")
        fd = os.open(self.spec, os.O_RDONLY | os.O_NOCTTY)
        try:
            attrs = termios.tcgetattr(fd)
            attrs[0] = attrs[1] = attrs[3] = 0                        # raw: no processing
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL   # 8N1
            attrs[4] = attrs[5] = speed
            attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 0, 20   # read times out after 2 s
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIFLUSH)
            print(f"Reading GPS from {self.spec} at {self.baud} baud", flush=True)
            self._lines(lambda: os.read(fd, 512), idle_ok=True)
        finally:
            os.close(fd)

    def _lines(self, read, idle_ok=False):
        buf = b""
        silent = 0
        while True:
            try:
                data = read()
            except socket.timeout:
                data = b""
            if not data:
                if not idle_ok:
                    return
                silent += 1
                if silent >= 15:   # 30 s without any byte: device gone or wrong baud rate
                    raise OSError("no data from GPS")
                continue
            silent = 0
            self.connected = True
            buf = (buf + data)[-4096:]
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                self.gps.feed(ln.decode("ascii", "ignore"))


# --------------------------------------------------------------------------
# Output: UDP
# --------------------------------------------------------------------------

def _linux_interfaces():
    """[(ip, directed broadcast)] for every IPv4 interface that is up (Linux, via ioctl)."""
    import fcntl
    import struct
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            req = struct.pack("256s", name.encode()[:15])
            try:
                flags = struct.unpack("H", fcntl.ioctl(s, 0x8913, req)[16:18])[0]  # SIOCGIFFLAGS
                if not flags & 0x1 or flags & 0x8:  # IFF_UP, IFF_LOOPBACK
                    continue
                ip = socket.inet_ntoa(fcntl.ioctl(s, 0x8915, req)[20:24])  # SIOCGIFADDR
                mask = socket.inet_ntoa(fcntl.ioctl(s, 0x891B, req)[20:24])  # SIOCGIFNETMASK
            except OSError:
                continue
            if ip.startswith("169.254."):
                continue
            ipn, maskn = (int.from_bytes(socket.inet_aton(v), "big") for v in (ip, mask))
            bcast = socket.inet_ntoa(((ipn & maskn) | (~maskn & 0xFFFFFFFF)).to_bytes(4, "big"))
            found.append((ip, bcast))
    return found


def local_interfaces():
    """[(local ip, broadcast address)] of the usable IPv4 interfaces."""
    if sys.platform.startswith("linux"):
        try:
            return _linux_interfaces()
        except (ImportError, OSError):
            pass
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith(("127.", "169.254.")):
                addrs.add(ip)
    except OSError:
        pass
    try:  # address of the default route
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
            if not ip.startswith(("127.", "169.254.", "0.")):
                addrs.add(ip)
    except OSError:
        pass
    return [(ip, "255.255.255.255") for ip in sorted(addrs)]


def parse_arp(text):
    """Complete entries of /proc/net/arp as [(ip, mac)]."""
    out = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 4 and int(f[2], 16) & 0x2 and f[3] != "00:00:00:00:00:00":
            out.append((f[0], f[3]))
    return out


def parse_dhcp_leases(text):
    """IP addresses in a dnsmasq lease file ("expiry mac ip hostname client-id" per line)."""
    out = []
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 3:
            try:
                ipaddress.IPv4Address(f[2])
            except ValueError:
                continue
            out.append(f[2])
    return out


class UdpOut:
    """Sends GDL90 to the broadcast address of every interface and to optional unicast targets.

    The interface list is re-read by refresh(), so a hotspot that comes up after start is picked up.
    With client_subnet (one CIDR or a list, e.g. '10.42.0.0/24', Linux) every device seen in the ARP
    table inside such a subnet also gets its own unicast copy. The subnets are probed so that the
    devices show up in the ARP table: subnets of up to 32 addresses (an iPhone hotspot, where this
    device is only a client) at each refresh, subnets of up to 256 addresses once per minute.
    Wi-Fi acknowledges and retries unicast frames, but sends broadcast frames once, at the lowest
    rate and unacknowledged, so broadcast alone loses packets. iOS apps do not reliably receive
    broadcast at all. With broadcast=False the messages go only by unicast, as Stratux does:
    each device then gets each message once.
    """

    CLIENT_STICKY = 600.0   # seconds a client keeps receiving after it was last seen in ARP
    PROBE_MAX_ADDRESSES = 32            # probed at each refresh (every 5 s)
    PROBE_LARGE_MAX_ADDRESSES = 256     # probed at every PROBE_LARGE_EVERY-th refresh
    PROBE_LARGE_EVERY = 12              # 12 refreshes of 5 s: once per minute

    def __init__(self, port, targets, broadcast=True, client_subnet=None, dhcp_leases=None):
        self.port = port
        self.dhcp_leases = dhcp_leases   # copy of the lease file of the own hotspot, or None
        self.broadcast = broadcast
        if client_subnet is None:
            client_subnet = []
        elif isinstance(client_subnet, str):
            client_subnet = [client_subnet]
        self.client_nets = [ipaddress.ip_network(n) for n in client_subnet]
        self.clients = {}  # ip -> last time seen
        self.ifaces = {}  # local ip -> (socket, broadcast address)
        self.unicast = None
        self.fallback = None
        self.refresh_count = 0  # counts refreshes, for the probes of large subnets
        dests = []
        for t in targets:
            host, _, p = t.partition(":")
            dests.append((host, int(p) if p else port))
        if dests:
            self.unicast = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), dests)
        self.refresh()
        if broadcast and not self.ifaces and not dests:  # offline: at least reach local programs
            self.fallback = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), [("127.0.0.1", port)])

    def refresh(self):
        # Without broadcast and without client subnets, only the fixed targets are used.
        if not self.broadcast and not self.client_nets:
            return
        current = dict(local_interfaces())
        for ip, bcast in current.items():
            known = self.ifaces.get(ip)
            if known is not None and known[1] == bcast:
                continue
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                s.bind((ip, 0))
            except OSError:
                continue
            self.ifaces[ip] = (s, bcast)
            if self.broadcast:
                print(f"GDL90 UDP broadcast via {ip} to {bcast} port {self.port}", flush=True)
            else:
                print(f"GDL90 UDP unicast via {ip} to the devices found there, port {self.port}",
                      flush=True)
        for ip in [ip for ip in self.ifaces if ip not in current]:
            self.ifaces.pop(ip)[0].close()
            print(f"Interface {ip} went away", flush=True)
        self._update_clients()

    def _net_of(self, ip):
        addr = ipaddress.ip_address(ip)
        return next((n for n in self.client_nets if addr in n), None)

    def _probe(self, include_large=False):
        """Send an empty datagram to every address of the client subnets of our interfaces, so
        the kernel resolves them (ARP) and the devices there become known. Subnets larger than
        PROBE_MAX_ADDRESSES are probed only with include_large, and never above
        PROBE_LARGE_MAX_ADDRESSES."""
        limit = self.PROBE_LARGE_MAX_ADDRESSES if include_large else self.PROBE_MAX_ADDRESSES
        for ip, (sock, _) in self.ifaces.items():
            net = self._net_of(ip)
            if net is None or net.num_addresses > limit:
                continue
            for host in net.hosts():
                if str(host) != ip:
                    try:
                        sock.sendto(b"", (str(host), self.port))
                    except OSError:
                        pass

    def _update_clients(self, arp_text=None, now=None):
        if not self.client_nets:
            return
        now = time.time() if now is None else now
        if arp_text is None:
            self._probe(include_large=self.refresh_count % self.PROBE_LARGE_EVERY == 0)
            self.refresh_count += 1
            try:
                with open("/proc/net/arp") as fh:
                    arp_text = fh.read()
            except OSError:
                arp_text = ""
        seen = [ip for ip, _ in parse_arp(arp_text)]
        if self.dhcp_leases:
            # A device with an address from our DHCP server gets the data also while it sleeps
            # and does not answer ARP. dnsmasq removes a lease from the file when it expires.
            try:
                with open(self.dhcp_leases) as fh:
                    seen += parse_dhcp_leases(fh.read())
            except OSError:
                pass
        for ip in seen:
            if self._net_of(ip) is not None and ip not in self.ifaces:
                if ip not in self.clients:
                    print(f"GDL90 client {ip}", flush=True)
                self.clients[ip] = now
        # While the network of a client is not connected, the client is kept and its time does
        # not run: after a Wi-Fi drop of any length it gets the data again at once. Nothing is
        # sent to it while its network is down, because send() uses the interface of the network.
        up = {self._net_of(ip) for ip in self.ifaces}
        for ip in self.clients:
            if self._net_of(ip) not in up:
                self.clients[ip] = now
        for ip in [ip for ip, t in self.clients.items() if now - t > self.CLIENT_STICKY]:
            del self.clients[ip]
            print(f"GDL90 client {ip} not seen for {int(self.CLIENT_STICKY)} s, dropped", flush=True)

    def describe(self):
        out = []
        if self.broadcast:
            out = [f"broadcast via {ip} to {b}" for ip, (_, b) in self.ifaces.items()]
        for entry in (self.unicast, self.fallback):
            if entry:
                out.append("unicast " + ", ".join(f"{h}:{p}" for h, p in entry[1]))
        return out

    def send(self, data):
        targets = []
        if self.broadcast:
            targets = [(s, [(b, self.port)]) for s, b in self.ifaces.values()]
        if self.clients:
            for ip, (s, _) in self.ifaces.items():
                net = self._net_of(ip)
                mine = [(c, self.port) for c in self.clients if net is not None
                        and ipaddress.ip_address(c) in net]
                if mine:
                    targets.append((s, mine))
        targets += [e for e in (self.unicast, self.fallback) if e]
        for s, dests in targets:
            for d in dests:
                try:
                    s.sendto(data, d)
                except OSError:
                    pass


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------

_FT = 0.3048   # metres per foot


def main(argv=None):
    ap = argparse.ArgumentParser(description="ADS-B (1090 MHz) to GDL90 UDP bridge")
    ap.add_argument("--source", default="127.0.0.1:31001",
                    help="decoder TCP host:port (RTL1090 Beast 31001; dump1090/readsb Beast 30005 "
                         "or raw 30002). Default %(default)s")
    ap.add_argument("--format", choices=("auto", "beast", "avr"), default="auto")
    ap.add_argument("--port", type=int, default=4000, help="UDP port for GDL90 (default 4000)")
    ap.add_argument("--target", action="append", default=[], metavar="IP[:PORT]",
                    help="extra unicast destination, may be repeated")
    ap.add_argument("--no-broadcast", action="store_true",
                    help="send no broadcast: only unicast to --target and to the devices found "
                         "with --unicast-subnet (recommended for iPads, as Stratux does)")
    ap.add_argument("--unicast-subnet", action="append", metavar="CIDR",
                    help="also send a unicast copy to every device seen in this subnet (Linux), "
                         "e.g. 10.42.0.0/24 for the Pi hotspot or 172.20.10.0/28 for an iPhone "
                         "hotspot; may be repeated; far more reliable than broadcast. Subnets of "
                         "up to 256 addresses are probed once per minute to find the devices")
    ap.add_argument("--dhcp-leases", metavar="FILE",
                    help="dnsmasq lease file of the own hotspot (Linux); each device with a lease "
                         "in a --unicast-subnet gets the data, also while it sleeps")
    ap.add_argument("--lat", type=float, help="receiver latitude (reference for position decoding)")
    ap.add_argument("--lon", type=float, help="receiver longitude")
    ap.add_argument("--gps", metavar="DEVICE|tcp:HOST:PORT",
                    help="NMEA GPS for the ownship position, e.g. /dev/ttyUSB0 (Linux) or "
                         "tcp:127.0.0.1:2947")
    ap.add_argument("--gps-baud", type=int, default=4800, help="serial GPS baud rate (default 4800)")
    ap.add_argument("--airborne-speed", type=float, default=30.0, metavar="KT",
                    help="GPS ground speed from which ownship is reported airborne (default 30)")
    ap.add_argument("--gps-as-pressure-altitude", action="store_true",
                    help="TEST ONLY: send the GPS altitude (MSL) as ownship pressure altitude, for "
                         "ground tests of apps that need it to show traffic. Relative altitudes "
                         "of traffic are then wrong by about 27 ft per hPa of QNH from 1013.25")
    ap.add_argument("--callsign", default="", help="callsign/registration shown for the ownship")
    ap.add_argument("--ownship-icao", default="F00000", help="hex address used for ownship")
    ap.add_argument("--hide", action="append", default=[], metavar="HEX",
                    help="ICAO address to leave out of traffic (e.g. your own transponder)")
    ap.add_argument("--verbose", action="store_true", help="print each received ADS-B frame")
    args = ap.parse_args(argv)

    if (args.lat is None) != (args.lon is None):
        ap.error("--lat and --lon go together")
    host, _, port = args.source.rpartition(":")
    host = host or "127.0.0.1"
    hidden = {int(h, 16) for h in args.hide}

    reports = queue.Queue(maxsize=5000)
    tracker = Tracker(args.lat, args.lon, on_position=lambda r: reports.put_nowait(("traffic", r)))
    gps = None
    if args.gps:
        gps = Gps(on_fix=lambda f: reports.put_nowait(("ownship", f)))
        GpsReader(args.gps, args.gps_baud, gps).start()
    reader = Reader(host, int(port), args.format, tracker, args.verbose)
    out = UdpOut(args.port, args.target, not args.no_broadcast, args.unicast_subnet,
                 args.dhcp_leases)
    if args.no_broadcast and not args.target and not args.unicast_subnet:
        ap.error("--no-broadcast needs --target or --unicast-subnet")
    if out.unicast or out.fallback:
        print("GDL90 UDP " + "; ".join(d for d in out.describe() if d.startswith("unicast"))
              + f" (port {args.port})", flush=True)
    reader.start()

    # Nothing is repeated: a traffic report goes out once, when a new position is received, and an
    # ownship report goes out once per GPS fix. Only the heartbeat is periodic (1 Hz, required).
    def stamp():
        """Time of day for log lines: GPS time when known (the Pi has no battery clock)."""
        offset = gps.time_offset() if gps else None
        return datetime.fromtimestamp(time.time() + (offset or 0.0)).strftime("%H:%M:%S")

    # The schedule and the intervals of this loop use time.monotonic(), which does not jump.
    # The system clock of the Pi jumps when NTP sets it (no battery clock). A forward jump then
    # gave a burst of heartbeats, and a backward jump stopped the heartbeat (REVIEW.md A4).
    # The values given to the GPS and the tracker stay on time.time(), because their threads
    # store their times with time.time().
    own_icao = int(args.ownship_icao, 16)
    sent = 0
    gps_ok = None                        # None until the first tick, then whether a fix is held
    gps_lost_at = None                   # monotonic time of the loss of fix
    last_own = time.monotonic()          # when the last ownship position report was sent
    gap_logged = False
    last_status = last_refresh = time.monotonic()
    next_tick = time.monotonic()
    try:
        while True:
            try:
                kind, item = reports.get(timeout=max(0.0, next_tick - time.monotonic()))
            except queue.Empty:
                pass
            else:
                if kind == "ownship":      # a new GPS position, reported once
                    fix = item
                    last_own, gap_logged = time.monotonic(), False
                    speed = fix["speed"]
                    airborne = speed is not None and speed >= args.airborne_speed
                    # The altitude of message 10 is pressure altitude. There is no barometric
                    # sensor, so it is "not available". The GPS altitude goes in message 11 only.
                    # The test option replaces it with the GPS altitude above MSL.
                    pressure_altitude_ft = None
                    if args.gps_as_pressure_altitude:
                        pressure_altitude_ft = fix["alt"]
                    out.send(gdl_traffic(10, own_icao, 1, fix["lat"], fix["lon"], pressure_altitude_ft,
                                         speed, fix["track"], 1, None, airborne, fix["nic"],
                                         fix["nacp"], 0, args.callsign))
                    if fix["geo_alt"] is not None:
                        out.send(gdl_ownship_geo_alt(fix["geo_alt"]))
                else:                      # a new traffic position, reported once
                    (icao, at, lat, lon, alt, spd, trk, tt, vr, gnd, nic, nacp, em, cs) = item
                    if icao not in hidden:
                        out.send(gdl_traffic(20, icao, at, lat, lon, alt, spd, trk, tt, vr,
                                             not gnd, nic, nacp, em, cs))
                        sent += 1
                if time.monotonic() < next_tick:   # never let a flood of reports starve the heartbeat
                    continue

            now = time.time()                  # system clock, for the GPS and the tracker only
            monotonic_now = time.monotonic()   # for the schedule and the intervals of this loop
            next_tick += 1.0
            if next_tick < monotonic_now:      # the loop was late (for example, a stalled CPU):
                next_tick = monotonic_now + 1.0   # continue at 1 Hz, do not catch up
            rate = tracker.take_counter()
            tracker.expire(now, 60)
            if monotonic_now - last_refresh >= 5:
                last_refresh = monotonic_now
                out.refresh()
            fix = gps.snapshot(now) if gps else None
            if gps:
                if gps_ok and fix is None:
                    gps_lost_at = monotonic_now
                    print(f"[{stamp()}] GPS fix LOST", flush=True)
                elif gps_ok is False and fix is not None and gps_lost_at is not None:
                    print(f"[{stamp()}] GPS fix regained after "
                          f"{monotonic_now - gps_lost_at:.0f} s", flush=True)
                gps_ok = fix is not None
                if fix and monotonic_now - last_own > 2.0 and not gap_logged:
                    gap_logged = True
                    print(f"[{stamp()}] no new GPS position for "
                          f"{monotonic_now - last_own:.1f} s", flush=True)
            if fix:
                tracker.ref = (fix["lat"], fix["lon"])  # reference for local CPR decoding
            offset = gps.time_offset(now) if gps else 0.0   # UTC from the GPS when one is used
            out.send(gdl_heartbeat(now + (offset or 0.0), fix is not None, rate,
                                   utc_ok=offset is not None))
            out.send(gdl_foreflight_id())
            if fix is None:  # no GPS fix: say so, once per second (the ownship has no position)
                out.send(gdl_traffic(10, own_icao, 1, 0.0, 0.0, None, None, None, 0, None,
                                     False, 0, 0, 0, ""))
            if monotonic_now - last_status >= 5:
                with tracker.lock:
                    total = len(tracker.aircraft)
                src = "connected" if reader.connected else "NOT connected"
                gps_txt = ""
                if gps:
                    gps_txt = (f" | GPS {fix['sats']} sats, HDOP {fix['hdop']}" if fix
                               else " | GPS no fix")
                print(f"[{stamp()}] decoder {src} | "
                      f"{rate} ADS-B msg/s | {total} aircraft heard | "
                      f"{sent / (monotonic_now - last_status):.1f} position reports/s sent"
                      f"{gps_txt}" + (f" | {len(out.clients)} Wi-Fi clients" if args.unicast_subnet else ""),
                      flush=True)
                last_status, sent = monotonic_now, 0
    except KeyboardInterrupt:
        print("Stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
