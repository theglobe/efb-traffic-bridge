import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import adsb2gdl90 as m  # noqa: E402


def unframe(frame):
    assert frame[0] == 0x7E and frame[-1] == 0x7E
    out, esc = bytearray(), False
    for b in frame[1:-1]:
        if esc:
            out.append(b ^ 0x20)
            esc = False
        elif b == 0x7D:
            esc = True
        else:
            out.append(b)
    payload, crc = bytes(out[:-2]), out[-2] | out[-1] << 8
    assert m.gdl_crc(payload) == crc, "bad GDL90 CRC"
    return payload


class Gdl90Test(unittest.TestCase):
    def test_spec_heartbeat_example(self):
        # Example heartbeat from the GDL90 specification
        payload = bytes.fromhex("0081 41 DBD0 0802".replace(" ", ""))
        self.assertEqual(m.gdl_frame(payload), bytes.fromhex("7E0081 41DBD0 0802 B38B 7E".replace(" ", "")))

    def test_byte_stuffing(self):
        f = m.gdl_frame(bytes((0x7E, 0x7D, 0x01)))
        self.assertEqual(f[1:5], bytes((0x7D, 0x5E, 0x7D, 0x5D)))
        self.assertEqual(unframe(f), bytes((0x7E, 0x7D, 0x01)))

    def test_heartbeat_timestamp(self):
        p = unframe(m.gdl_heartbeat(53467 + 86400 * 5, True))
        self.assertEqual(p[0], 0)
        self.assertEqual(p[1] & 0x80, 0x80)
        self.assertEqual(p[3] | p[4] << 8, 53467)

    def test_traffic_layout(self):
        p = unframe(m.gdl_traffic(20, 0x4840D6, 0, 52.25720, 3.91937, 38000, 159, 182.88, 1,
                                  -832, True, 8, 9, 3, "klm1023"))
        self.assertEqual(len(p), 28)
        self.assertEqual(p[0], 20)
        self.assertEqual(p[2:5], bytes.fromhex("4840D6"))
        lat = int.from_bytes(p[5:8], "big")
        lon = int.from_bytes(p[8:11], "big")
        self.assertAlmostEqual(lat * 180 / 2 ** 23, 52.25720, places=4)
        self.assertAlmostEqual(lon * 180 / 2 ** 23, 3.91937, places=4)
        alt = (p[11] << 4 | p[12] >> 4) * 25 - 1000
        self.assertEqual(alt, 38000)
        self.assertEqual(p[12] & 0xF, 0b1001)  # airborne + true track
        self.assertEqual(p[13], 0x89)
        self.assertEqual(p[14] << 4 | p[15] >> 4, 159)
        vv = (p[15] & 0xF) << 8 | p[16]
        self.assertEqual(vv - 4096 if vv & 0x800 else vv, -13)
        self.assertEqual(p[17], round(182.88 * 256 / 360))
        self.assertEqual(p[19:27], b"KLM1023 ")

    def test_foreflight_id_declares_wgs84_ellipsoid(self):
        payload = unframe(m.gdl_foreflight_id())
        self.assertEqual(payload[:2], bytes((0x65, 0x00)))
        capabilities = int.from_bytes(payload[35:39], "big")
        self.assertEqual(capabilities & 0x1, 0, "bit 0 = 0: geometric altitude is WGS-84 ellipsoid")

    def test_ownship_geometric_altitude(self):
        payload = unframe(m.gdl_ownship_geo_alt(397.97))     # 98.2 m MSL + 23.1 m geoid separation
        self.assertEqual(len(payload), 5)
        self.assertEqual(payload[0], 0x0B)
        self.assertEqual(int.from_bytes(payload[1:3], "big", signed=True), 80)   # 400 ft in 5 ft steps
        self.assertEqual(int.from_bytes(payload[3:5], "big"), 0x7FFF)          # VFOM not available
        below_ellipsoid = unframe(m.gdl_ownship_geo_alt(-100.0))
        self.assertEqual(int.from_bytes(below_ellipsoid[1:3], "big", signed=True), -20)

    def test_negative_coordinates(self):
        p = unframe(m.gdl_traffic(20, 1, 0, -33.9, -151.2, None, None, None, 0, None, False, 0, 0, 0, ""))
        lat = int.from_bytes(p[5:8], "big")
        lat -= 1 << 24 if lat & 0x800000 else 0
        self.assertAlmostEqual(lat * 180 / 2 ** 23, -33.9, places=4)
        self.assertEqual(p[11] << 4 | p[12] >> 4, 0xFFF)


class Decode1090Test(unittest.TestCase):
    EVEN = "8D40621D58C382D690C8AC2863A7"
    ODD = "8D40621D58C386435CC412692AD6"
    IDENT = "8D4840D6202CC371C32CE0576098"
    VELOCITY = "8D485020994409940838175B284F"

    def test_crc(self):
        for h in (self.EVEN, self.ODD, self.IDENT, self.VELOCITY):
            self.assertEqual(m.modes_crc(bytes.fromhex(h)), 0)
        bad = bytearray.fromhex(self.EVEN)
        bad[6] ^= 0x04
        self.assertNotEqual(m.modes_crc(bytes(bad)), 0)

    def test_position_altitude_callsign_velocity(self):
        t = m.Tracker()
        t.handle(bytes.fromhex(self.ODD), 100.0)
        ac = t.handle(bytes.fromhex(self.EVEN), 101.0)  # even is newest -> 52.25720
        self.assertAlmostEqual(ac.lat, 52.2572, places=3)
        self.assertAlmostEqual(ac.lon, 3.91937, places=3)
        self.assertEqual(ac.alt, 38000)

        t2 = m.Tracker()
        t2.handle(bytes.fromhex(self.EVEN), 100.0)
        ac2 = t2.handle(bytes.fromhex(self.ODD), 101.0)  # odd is newest -> 52.26578
        self.assertAlmostEqual(ac2.lat, 52.26578, places=3)
        self.assertAlmostEqual(ac2.lon, 3.93891, places=3)

        ac = t.handle(bytes.fromhex(self.IDENT), 102.0)
        self.assertEqual(ac.callsign, "KLM1023")

        ac = t.handle(bytes.fromhex(self.VELOCITY), 103.0)
        self.assertAlmostEqual(ac.speed, 159, delta=1)
        self.assertAlmostEqual(ac.track, 182.88, delta=0.1)
        self.assertEqual(ac.vrate, -832)

    def test_local_decode_with_receiver_reference(self):
        t = m.Tracker(52.0, 4.0)
        ac = t.handle(bytes.fromhex(self.EVEN), 100.0)
        self.assertAlmostEqual(ac.lat, 52.2572, places=3)
        self.assertAlmostEqual(ac.lon, 3.91937, places=3)

    def test_stale_pair_not_used(self):
        t = m.Tracker()
        t.handle(bytes.fromhex(self.EVEN), 100.0)
        ac = t.handle(bytes.fromhex(self.ODD), 130.0)
        self.assertIsNone(ac.lat)

    def test_ignores_non_adsb_and_garbage(self):
        t = m.Tracker()
        self.assertIsNone(t.handle(bytes.fromhex("5D4840D6202CC3"), 1.0))
        self.assertIsNone(t.handle(bytes(14), 1.0))
        self.assertEqual(t.aircraft, {})

    def test_q_bit_altitude(self):
        # Q = 1: 25 ft steps. 0xC38 is the altitude field of the reference message 8D40621D58C382...
        self.assertEqual(m.decode_altitude(0xC38), 38000)
        self.assertIsNone(m.decode_altitude(0))


# Gillham (Mode C) code table, copied from https://en.wikipedia.org/wiki/Gillham_code
# (fetched 2026-11-23). Columns: bits in the order D1 D2 D4 A1 A2 A4 B1 B2 B4 C1 C2 C4,
# the squawk (octal ABCD) of the same code, and the altitude in feet.
GILLHAM_TABLE = [
    ("000 000 000 001", "0040", -1200), ("000 000 000 011", "0060", -1100),
    ("000 000 000 010", "0020", -1000), ("000 000 000 110", "0030", -900),
    ("000 000 000 100", "0010", -800), ("000 000 001 100", "0410", -700),
    ("000 000 001 110", "0430", -600), ("000 000 001 010", "0420", -500),
    ("000 000 001 011", "0460", -400), ("000 000 001 001", "0440", -300),
    ("000 000 011 001", "0640", -200), ("000 000 011 011", "0660", -100),
    ("000 000 011 010", "0620", 0), ("000 000 011 110", "0630", 100),
    ("000 000 011 100", "0610", 200), ("000 000 010 100", "0210", 300),
    ("000 000 010 110", "0230", 400), ("000 000 010 010", "0220", 500),
    ("000 000 010 011", "0260", 600), ("000 000 010 001", "0240", 700),
    ("000 000 110 001", "0340", 800), ("000 000 110 011", "0360", 900),
    ("000 000 110 010", "0320", 1000), ("000 000 110 110", "0330", 1100),
    ("000 000 110 100", "0310", 1200), ("000 000 111 100", "0710", 1300),
    ("000 000 111 110", "0730", 1400), ("000 000 111 010", "0720", 1500),
    ("000 000 111 011", "0760", 1600), ("000 000 111 001", "0740", 1700),
    ("000 000 101 001", "0540", 1800), ("000 000 101 011", "0560", 1900),
    ("000 000 101 010", "0520", 2000), ("000 000 101 110", "0530", 2100),
    ("000 000 101 100", "0510", 2200), ("000 000 100 100", "0110", 2300),
    ("000 000 100 110", "0130", 2400), ("000 000 100 010", "0120", 2500),
    ("000 000 100 011", "0160", 2600), ("000 000 100 001", "0140", 2700),
    ("010 000 000 110", "0032", 126400), ("010 000 000 010", "0022", 126500),
    ("010 000 000 011", "0062", 126600), ("010 000 000 001", "0042", 126700),
]


def gillham_bits(table_bits):
    """Map the table's bit string to a dict of named bits (D1, D2, D4, A1, ... C4)."""
    bit_values = table_bits.replace(" ", "")
    bit_names = ["D1", "D2", "D4", "A1", "A2", "A4", "B1", "B2", "B4", "C1", "C2", "C4"]
    return {name: int(value) for name, value in zip(bit_names, bit_values)}


def adsb_altitude_field(named_bits):
    """Pack Gillham bits into the 12-bit ADS-B altitude field with Q = 0.

    Field order (most significant bit first): C1 A1 C2 A2 C4 A4 B1 Q B2 D2 B4 D4.
    This is the 13-bit Mode S altitude code without its M bit. D1 has no place in it.
    """
    field_order = ["C1", "A1", "C2", "A2", "C4", "A4", "B1", "Q", "B2", "D2", "B4", "D4"]
    named_bits = dict(named_bits, Q=0)
    altitude_field = 0
    for bit_name in field_order:
        altitude_field = (altitude_field << 1) | named_bits[bit_name]
    return altitude_field


def gillham_encode(altitude_ft):
    """Encode an altitude with the rule text of the same page, independent of the decoder.

    D2 (most significant) to B4 is an 8-bit reflected Gray code of the 500 ft step, with step 0
    at -1000 ft. C1 C2 C4 give the offset from that step: for an even step the codes 001, 011,
    010, 110 and 100 are -200, -100, 0, +100 and +200 ft; for an odd step the order is reversed.
    """
    step_500_ft, offset_ft = divmod(altitude_ft + 1000 + 200, 500)
    offset_ft -= 200
    gray_code = step_500_ft ^ (step_500_ft >> 1)
    named_bits = {"D1": 0}
    for position, bit_name in enumerate(["D2", "D4", "A1", "A2", "A4", "B1", "B2", "B4"]):
        named_bits[bit_name] = (gray_code >> (7 - position)) & 1
    c_codes = ["001", "011", "010", "110", "100"]
    if step_500_ft % 2:
        c_codes.reverse()
    c_code = c_codes[offset_ft // 100 + 2]
    named_bits.update(C1=int(c_code[0]), C2=int(c_code[1]), C4=int(c_code[2]))
    return named_bits


class GillhamAltitudeTest(unittest.TestCase):
    def test_table_bits_agree_with_table_squawk(self):
        # A second check on the copied rows: each octal digit is X4 X2 X1 of its letter.
        for table_bits, table_squawk, altitude_ft in GILLHAM_TABLE:
            named_bits = gillham_bits(table_bits)
            squawk = "".join(str(4 * named_bits[letter + "4"] + 2 * named_bits[letter + "2"]
                                 + named_bits[letter + "1"]) for letter in "ABCD")
            self.assertEqual(squawk, table_squawk, f"row {altitude_ft} ft")

    def test_every_table_row_decodes(self):
        for table_bits, _, altitude_ft in GILLHAM_TABLE:
            named_bits = gillham_bits(table_bits)
            self.assertEqual(named_bits["D1"], 0, "D1 is never used")
            altitude_field = adsb_altitude_field(named_bits)
            self.assertEqual(m.decode_altitude(altitude_field), altitude_ft,
                             f"{table_bits} -> field {altitude_field:03X}")

    def test_rule_encoder_matches_table(self):
        for table_bits, _, altitude_ft in GILLHAM_TABLE:
            self.assertEqual(gillham_encode(altitude_ft), gillham_bits(table_bits), f"{altitude_ft} ft")

    def test_full_range_decodes(self):
        # The table has no rows with A bits set. The rule encoder covers the full range.
        for altitude_ft in range(-1200, 126800, 100):
            altitude_field = adsb_altitude_field(gillham_encode(altitude_ft))
            self.assertEqual(m.decode_altitude(altitude_field), altitude_ft, f"{altitude_ft} ft")

    def test_unused_c_codes_give_no_altitude(self):
        # The C bits 000, 101 and 111 are not used. B4 = 1 so that the field is not all zero.
        for c_bits in ("000", "101", "111"):
            named_bits = gillham_bits("000 000 001 " + c_bits)
            self.assertIsNone(m.decode_altitude(adsb_altitude_field(named_bits)), c_bits)


class InputParsingTest(unittest.TestCase):
    def beast(self, frame, sig=0x40):
        typ = {7: 0x32, 14: 0x33}[len(frame)]
        body = bytes(6) + bytes((sig,)) + frame
        return b"\x1a" + bytes((typ,)) + body.replace(b"\x1a", b"\x1a\x1a")

    def test_beast_stream_split_anywhere(self):
        f1, f2 = bytes.fromhex(Decode1090Test.EVEN), bytes.fromhex(Decode1090Test.IDENT)
        stream = self.beast(f1) + self.beast(f2, sig=0x1A) + self.beast(f1)
        for cut in range(len(stream)):
            frames, rest = m.parse_beast(stream[:cut])
            more, rest = m.parse_beast(rest + stream[cut:])
            self.assertEqual(frames + more, [f1, f2, f1], f"cut at {cut}")
            self.assertEqual(rest, b"")

    def test_beast_resync_after_garbage(self):
        f = bytes.fromhex(Decode1090Test.EVEN)
        frames, _ = m.parse_beast(b"\x00\x55\x1a\x33\x01\x02" + self.beast(f))
        self.assertEqual(frames[-1], f)

    def test_avr(self):
        frames, rest = m.parse_avr(b"*8D40621D58C382D690C8AC2863A7;\n@0000000000008D4840D6202CC371C32CE0576098;\n*8D40")
        self.assertEqual([f.hex().upper() for f in frames],
                         ["8D40621D58C382D690C8AC2863A7", "8D4840D6202CC371C32CE0576098"])
        self.assertEqual(rest, b"\n*8D40")


if __name__ == "__main__":
    unittest.main()
