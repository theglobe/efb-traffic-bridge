# Specifications of external systems

This document records facts about the external systems and protocols that this project
integrates with. It does not describe the bridge. The conformance of the bridge to these facts
is in `conformance.md`.

Each fact has a source and a verification status. Section 9 lists all sources.

Status values:

- **Verified (document):** read in the stated source.
- **Verified (test):** shown in a test of this project.
- **Reported:** stated by a third party, for example on a forum. Not confirmed.
- **Not verified:** generally accepted, but not read in the primary source.

## 1. GDL90 protocol (Garmin)

Garmin defines GDL90 in the GDL 90 Data Interface Specification (560-1058-00 Rev A). The
primary document could not be read: the FAA copy returns HTTP 403. The facts in this section
come from the ForeFlight extended specification, from third-party references and from tests.

### 1.1 Framing

- Each message starts and ends with the flag byte `0x7E`.
- After the message ID and data comes a 16-bit CRC (CRC-CCITT, polynomial `0x1021`), least
  significant byte first.
- Byte stuffing: a `0x7D` or `0x7E` byte inside the message is sent as `0x7D` followed by the
  byte XOR `0x20`.
- A frequently quoted heartbeat example is `7E 00 81 41 DB D0 08 02 B3 8B 7E`.

Status: **Not verified** in the primary source. Section 1.5 has the test result.

### 1.2 Messages

| ID | Message | Content |
|---|---|---|
| `0x00` | Heartbeat | Status byte 1, status byte 2, time stamp (seconds since 00:00 UTC, 17 bits), message counts. |
| `0x0A` (10) | Ownship report | Same layout as the traffic report. |
| `0x0B` (11) | Ownship geometric altitude | Altitude in 5 ft steps, signed. Height above the WGS-84 ellipsoid. Vertical warning bit and vertical figure of merit. |
| `0x14` (20) | Traffic report | Address type, address, position, altitude, velocity, track, emitter category, call sign. |

Heartbeat bits used in this project:

- Status byte 1, bit 7: GPS position valid. Bit 0: UAT initialized.
- Status byte 2, bit 0: UTC OK. Bit 7: bit 16 of the time stamp.

Traffic and ownship report fields used in this project:

| Field | Coding |
|---|---|
| Address type | 0 = ADS-B with ICAO address. 1 = ADS-B with self-assigned address. |
| Latitude, longitude | 24-bit signed, resolution 180/2^23 degrees. |
| Pressure altitude | 12 bits, 25 ft steps, offset −1000 ft. `0xFFF` = not available. |
| Miscellaneous | Bit 3: airborne. Bit 2: report extrapolated. Bits 1–0: 0 = no track, 1 = true track, 2 = magnetic heading, 3 = true heading. |
| NIC, NACp | 4 bits each. 0 = unknown. |
| Horizontal velocity | 12 bits, knots. `0xFFF` = not available. |
| Vertical velocity | 12 bits signed, 64 ft/min steps. `0x800` = not available. |
| Track or heading | 8 bits, 360/256 degrees. |
| Call sign | 8 ASCII characters. |

### 1.3 Message rate

The heartbeat is sent once per second. Status: **Not verified.** Section 3.1 of the Garmin
document defines the rate. The ForeFlight document refers to that section and does not restate
the rate. The value of 1 Hz comes from third-party references and is used by all known
implementations, for example Stratux.

### 1.4 Altitude datum of message 11

The GDL90 specification defines message 11 as height above the WGS-84 ellipsoid. Status:
**Verified (document)**, as stated in the ForeFlight extended specification ("WGS-84 ellipsoid
(as the GDL90 spec states)").

### 1.5 Test result

The bridge produces the heartbeat example of section 1.1 byte for byte. This shows that the
CRC and the framing agree with the quoted example. It does not verify the example itself.

## 2. ForeFlight GDL 90 Extended Specification

ForeFlight publishes how electronic flight bag apps receive GDL90 from portable devices. Other
apps and devices follow this document. Status of this section: **Verified (document).**

- **Transport.** GDL90 is sent as UDP datagrams to port 4000.
- **Heartbeat status.** Of status byte 1, "Only GPS validity bit is checked at this time."
- **Connection.** "Devices should regularly send either or both of the Heartbeat or Ownship
  Report messages to ensure that the device is consistently reported as Connected." Traffic
  reports are not named.
- **ID message (`0x65`, sub-ID 0).** It carries a version, a serial number, a short name (8
  characters), a long name (16 characters) and a 32-bit capabilities mask.
  - Capability bit 0: geometric altitude datum of message 11. 0 = "WGS-84 ellipsoid (as the
    GDL90 spec states)". 1 = "MSL".
  - Capability bits 1–2: internet policy. 0 = unrestricted, 1 = expensive, 2 = disallowed.
  - Capability bits 3–31: reserved, set to 0.
  - The document does not state the datum when no ID message is received. It says the altitude
    is "interpreted as relative to the WGS84 ellipsoid unless Bit 0 … is set".
- **Message 11, vertical metrics.** The most significant bit is the vertical warning
  indicator. The other 15 bits are the vertical figure of merit (VFOM). `0x7FFF` = "VFOM not
  available". `0x7EEE` = VFOM greater than 32 766 m. The document does not define the vertical
  warning indicator.
- **Rate of message 11.** The document gives no rate and does not say that the message is
  necessary.

## 3. SkyDemon

SkyDemon publishes no technical description of its GDL90 interface. Its connectivity page
names SkyEcho, PilotAware and FLARM receivers, and says that they "also supply the GPS data used
for navigation".

### 3.1 Device selection

Of the device options in SkyDemon, **GDL90 Compatible Device** is the only one for a generic
GDL90 source. The FLARM family (Air Avionics AT-1, FLARM with Air Connect, PowerFLARM
Fusion/Flex) uses NMEA sentences over TCP. PilotAware and Levil use vendor protocols. SkyEcho 2
uses GDL90 but expects uAvionix device behaviour. Avidyne, Dynon and Flybox are panel avionics.
Flight Simulator is the X-Plane UDP format.

The device is selected when "Go Flying" starts, not in planning mode. Status: **Reported**.

### 3.2 Position source

When SkyDemon flies with a GDL90 device, it takes the ownship position from the GDL90 stream.

- Status: **Verified (test)**, 2026-10-11. Without ownship reports, SkyDemon on an iPad found
  the device and showed "Seeking GPS satellites". With ownship reports from an NMEA GPS, it
  showed the position and the traffic.
- Limit: the iPad model was not recorded. A Wi-Fi-only iPad has no GPS. The test does not show
  that SkyDemon ignores a working internal GPS.
- With two GDL90 sources at the same time, the displayed position moves between the two.
  Status: **Reported** (SkyDemon forum, 2024). The same effect occurred in a test of this
  project, when a second program sent a fixed position on the same network.

### 3.3 Timeouts and messages

**Applicable value.** SkyDemon shows a message when it receives no ownship position for 10 s.
Status: **Verified (test)** by the project owner, 2026-10-11. This project uses this value.

**Historical values.** In 2018 the SkyDemon developer gave other values. They are not used,
because they do not agree with the test and may be out of date:

| Condition | Result | Status |
|---|---|---|
| No heartbeat for 15 s | SkyDemon declares the connection lost. | **Reported** (forum, 2018). Superseded by the test. |
| No position data for 5 s | SkyDemon shows "Waiting for Device". | **Reported** (forum, 2018). Superseded by the test. |

**Message without a GPS.** On a Wi-Fi-only iPad, SkyDemon showed the banner "Waiting for location
data" with the text "This model of iPad does not have a GPS receiver". Status: **Observed**,
2026-11-23, home network. At that time the device option "GDL90 Compatible Device" was not
selected, so SkyDemon used the location service of iOS. The ALT value of SkyDemon then did not
follow the altitude in the GDL90 stream. The project owner thinks that the device setting was
lost when the SkyDemon subscription expired. Status of that cause: **Reported** (project owner).

### 3.4 Traffic display

- Traffic shows only in flying mode.
- Traffic shows only when the ownship report has a pressure altitude. Status: **Tested**
  (2026-11-24, on the ground). With pressure altitude "not available" (`0xFFF`), SkyDemon
  showed no traffic. With a pressure altitude, SkyDemon showed traffic. The airborne state of
  the ownship is not necessary: SkyDemon showed "on the ground" (ground speed 0 kt) and showed
  traffic. The airborne bit of the ownship report did not change the "on the ground" state.
- The ownship altitude display (ALT) shows the GPS altitude from message 11, also when message
  10 has a pressure altitude. Status: **Tested** (2026-11-24, on the ground). Message 10 had
  2000 ft pressure altitude, message 11 had 6000 ft MSL (sent as height above the ellipsoid).
  SkyDemon showed 6000 ft.
- Without message 11, SkyDemon shows no ownship altitude (ALT) and no height (HGT), also when
  message 10 has a pressure altitude. SkyDemon does not use the pressure altitude for these
  displays. Status: **Tested** (2026-11-24, on the ground, message 10 with 2000 ft).
- With pressure altitude only (no message 11), SkyDemon shows "on the ground", also at a high
  pressure altitude. When SkyDemon was airborne from a GPS height and message 11 then stopped,
  SkyDemon changed to "on the ground". Status: **Tested** (2026-11-24). SkyDemon therefore does
  not use the pressure altitude for this state. Without a GPS height it shows "on the ground".
  An earlier test of 2026-11-24 without "on the ground" is not valid: a second test program
  sent message 11 at the same time.
- With message 11 only (6000 ft MSL, pressure altitude "not available", ground speed 0 kt,
  airborne bit 0), SkyDemon showed ALT 6000 ft and did not show "on the ground". Status:
  **Tested** (2026-11-24). At 0 kt the state follows the GPS height (350 ft at the true
  position: "on the ground"; 6000 ft: not "on the ground").
- With message 11 only and 115 ft MSL (about the terrain elevation at the test position,
  on land), ground speed 0 kt and airborne bit 0, SkyDemon showed "on the ground".
  Status: **Tested** (2026-11-24). Therefore SkyDemon sets "on the ground" from the GPS height
  in message 11, probably compared with the terrain. It does not use the airborne bit. The
  height limit and a possible ground speed condition are not known.
- Limit of "on the ground" at the test position (on land, 0 kt, message 11 only).
  Status: **Tested** (2026-11-24).
  - Message 11 at 570 ft above the ellipsoid or lower: "on the ground".
  - Message 11 at 575 ft: mostly not "on the ground", but in some tests "on the ground", with
    identical data. The state therefore also depends on the history or on time, not only on
    the data.
  The limit is about ALT 500 ft. At ALT 500 ft SkyDemon showed HGT 300 ft, so the terrain
  elevation of SkyDemon at the test position is about 200 ft. The limit is therefore about
  500 ft above MSL or about 300 ft above the terrain.
- Test over the sea (terrain 0 ft, message 11 only, 0 kt): ALT 410 ft and
  HGT 410 ft gave not "on the ground". ALT 260 ft and HGT 260 ft gave "on the ground".
  Status: **Tested** (2026-11-24). The limit is therefore a height above the terrain (HGT) of
  about 300 ft, not a height above MSL. With the result over land (HGT 300 ft at the limit),
  the limit is about **HGT 300 ft**. SkyDemon does not use the airborne bit or the ground
  speed for this state.
- At the sea position SkyDemon showed ALT about 10 ft higher than the MSL value of the test
  (400 ft gave 410 ft, 250 ft gave 260 ft). The test sent the geoid separation of the land test position
  (23.1 m). SkyDemon uses its own, slightly smaller, geoid separation at that position. A test at a different terrain elevation can
  decide this.
- SkyDemon shows ALT as the height in message 11 minus about 71 ft to 75 ft (its geoid
  separation at the test position), rounded down to 10 ft. Status: **Tested** (2026-11-24):
  560 ft gave ALT 480, 565 ft and 570 ft gave ALT 490.
- Traffic above a height limit is not shown. The limit is set in Setup → Nav options → "Other
  Traffic". Status: **Reported.**
- A traffic target is removed about 7 s after its last report. Status: **Tested** (2026-11-24,
  one test aircraft at 100 kt, 10 reports at 1 s intervals). A forum report of a Stratux
  developer (2018) gave about 1 s. The test does not confirm that value.
- Between reports, and after the last report until it is removed, SkyDemon moves the target
  along its last track at its last ground speed (extrapolation). Status: **Observed**
  (2026-11-24).
- The extrapolation is a straight line. SkyDemon does not continue a turn. Status: **Tested**
  (2026-11-24, test aircraft at 250 kt in a rate 1 turn, 3 deg/s, 20 reports at 1 s). After the
  last report the aircraft moved in a straight line on its last track. In this case the
  calculated error after 7 s is about 0.09 NM (160 m), mostly to the outside of the turn.
- SkyDemon does not extrapolate the altitude of a target. After the last report it keeps the
  last altitude and shows the climb or descent arrow from the last vertical velocity. Status:
  **Tested** (2026-11-25). Test aircraft in a straight line at 2000 ft/min (20 reports) and at
  6000 ft/min (10 reports). The relative altitude stayed at the value of the last report
  (+1.6 and +1.9, in thousands of feet) until the target was removed. At 6000 ft/min a
  continued climb would have shown about +2.6.
- The relative altitude label of a target is in thousands of feet with one decimal (steps of
  100 ft). Status: **Observed** (2026-11-25).
- GDL90 is supported over UDP only, not over Bluetooth. Status: **Reported** by the SkyDemon
  developer (forum, 2018).

## 4. iPad and iPhone (iOS)

| Fact | Status |
|---|---|
| iOS stops an app while the screen is locked. When the screen is unlocked, SkyDemon at once reports that the GPS was lost for the time of the lock. | Observed by the project owner. |
| An iPhone Personal Hotspot uses the subnet `172.20.10.0/28`. | Verified (test). |
| With "Maximise Compatibility" on, the iPhone hotspot uses 2.4 GHz. It was seen on channel 2. | Verified (test). |
| The default hotspot name uses the typographic apostrophe U+2019 ("NAME’s iPhone"). | Verified (test). |
| iOS reported "wrong password" for a Wi-Fi network with the mixed WPA/WPA2 default of NetworkManager. With WPA2 and AES (CCMP) only, the connection was accepted. | Verified (test). |
| iOS apps cannot reliably receive UDP broadcast. The GDL 90 Extended Specification of ForeFlight therefore tells devices to send GDL90 by UDP unicast to port 4000 of the iOS device. ForeFlight finds the device by a discovery broadcast on UDP port 63093 every 5 s. | Documented (ForeFlight GDL 90 Extended Specification). SkyDemon: tested 2026-11-30, see below. |
| Stratux sends all GDL90 messages by unicast to UDP port 4000 of each DHCP client of its network. It sends ICMP echo every 5 s and treats a client with no reply for 10 s as sleeping. | Documented (Stratux app vendor integration notes, Stratux Europe wiki). |
| SkyDemon on the iPad of the project did not use the ownship with broadcast only (ALT with a red X, later "Device connection lost"). With unicast to the iPad it used the ownship (ALT 270 ft). | Verified (test), 2026-11-30 (`conformance.md` section 8). |

## 5. Wi-Fi (IEEE 802.11)

- A unicast frame is acknowledged by the receiver and sent again if no acknowledgement comes.
- A broadcast frame is sent once, without acknowledgement, normally at a basic (low) data rate.
  An access point holds broadcast frames for clients in power-save mode until the next DTIM
  beacon.

Status: **Not verified** in the primary source (IEEE 802.11). Generally accepted.

## 6. ADS-B on 1090 MHz (Mode S extended squitter)

- **Formats.** DF17 is ADS-B from a transponder. DF18 is ADS-B from other equipment. In DF18,
  CF 0 is ADS-B with an ICAO address and CF 1 is ADS-B with another address. Other CF values
  are TIS-B and ADS-R.
- **CRC.** A valid DF17 or DF18 frame gives a CRC remainder of 0 with the generator polynomial
  `0xFFF409`.
- **Altitude field.** 12 bits, in the order C1 A1 C2 A2 C4 A4 B1 Q B2 D2 B4 D4. With Q = 1 the
  other bits give the altitude in 25 ft steps, offset −1000 ft. With Q = 0 the bits are Gillham
  code (Mode C) in 100 ft steps.
- **Gillham code.** Bits D2 to B4 are an 8-bit reflected Gray code of 500 ft steps. C1, C2 and
  C4 give the offset of −200 to +200 ft in 100 ft steps, in reverse order for odd 500 ft steps.
  The C codes 000, 101 and 111 are not used. Bit D1 is never used. Status: **Verified
  (document)**, Wikipedia "Gillham code", table and encoding rule.
- **Position.** Airborne and surface positions use Compact Position Reporting (CPR). A global
  decode needs an even and an odd frame within 10 s. A local decode needs a reference position.

Status (except the Gillham code): **Not verified** in the primary source (DO-260B). The decoding
is tested against reference messages from "The 1090 MHz Riddle".

## 7. GPS receiver (NMEA 0183)

- `RMC` gives time, status (A = valid), latitude, longitude, ground speed in knots, true track
  and date.
- `GGA` gives time, fix quality (0 = no fix), number of satellites, HDOP, altitude above MSL
  and geoid separation.
- Each sentence ends with `*` and a checksum: the XOR of all characters between `$` and `*`.
- NMEA 0183 does not give a vertical speed or a vertical accuracy.
- Older receivers can report a wrong date after a GPS week roll-over (1024 weeks). The
  receiver in use reports the year 2007. The time of day is correct.

Status: **Verified (test)** with the receiver in use (PL2303 serial adapter, 4800 baud).

## 8. Raspberry Pi

The Raspberry Pi has no battery-backed real-time clock. Without network time, the clock
starts from the last saved time. A difference of 1 h 32 min was measured after operation from a
power bank. Status: **Verified (test).**

## 9. Sources

- ForeFlight GDL 90 Extended Specification: https://foreflight.com/connect/spec/
- Garmin GDL 90 Public ICD Rev A (FAA copy, returned HTTP 403):
  https://www.faa.gov/sites/faa.gov/files/air_traffic/technology/adsb/archival/GDL90_Public_ICD_RevA.PDF
- ForeFlight, GDL 90 Extended Specification: https://foreflight.com/connect/spec/
- Stratux, app vendor integration notes: https://github.com/cyoung/stratux/blob/master/notes/app-vendor-integration.md
- Stratux Europe, EFB configuration: https://github.com/b3nn0/stratux/wiki/EFB-Configuration
- SkyDemon connectivity page: https://skydemon.aero/inflight/traffic.aspx
- SkyDemon forum, "GDL90 implementation/Stratux Bugs" (answer by Tim Dawson, SkyDemon,
  2018-09-10): http://forums.skydemon.aero/Topic26899.aspx
- SkyDemon forum, "GDL 90 support" (2018): http://forums.skydemon.aero/Topic27229.aspx
- SkyDemon forum, "GPS / SafeSky / Sky Demon interconnectivity" (2024):
  http://forums.skydemon.aero/Topic37187.aspx
- SafeSky forum, GPS reception with SkyDemon:
  https://forum.safesky.app/t/gps-reception-safesky-and-skydemon/1718
- Wikipedia, "Gillham code": https://en.wikipedia.org/wiki/Gillham_code
- Junzi Sun, "The 1090 MHz Riddle": https://mode-s.org/decode/

The SkyDemon forum has an invalid TLS certificate. The pages open over HTTP in a browser.
