# Conformance

This document records how the bridge (`../adsb2gdl90.py`) conforms to the external systems and
protocols in `specifications.md`. It also records the deviations, the open items and the
evidence. The operating instructions are in `../README.md`.

References in the form "S1.2" refer to sections of `specifications.md`.

## 1. Principles

**1.1 Send only received data.** The bridge sends only data that it received. It does not
simulate, extrapolate or repeat data. When a value is not known, the bridge sends the "not
available" code of the field. This rule comes from the project owner.

The bridge calculates some fields from received data. These are conversions, not estimates:

- Positions from the CPR fields of ADS-B messages.
- Ground speed and track from the velocity components of ADS-B type code 19.
- Ownship height above the WGS-84 ellipsoid: GPS altitude above MSL plus geoid separation,
  both from the same `GGA` sentence.
- The ownship airborne state from the GPS ground speed (section 4).

Some fields do not yet obey the principle. Section 9 lists them, for example the ownship NIC
and NACp (an assumption based on HDOP).

**1.2 Event-driven reports.** The bridge sends a traffic report once, when it decodes a new
position. It sends an ownship report once, when it receives a new GPS position. Only the
heartbeat and the ForeFlight ID message are periodic.

**1.3 Simple and resilient.** The bridge uses only the Python standard library. It reconnects
to the decoder and to the GPS when the connection is lost. It finds new network interfaces and
new clients without a restart.

**1.4 Continuous operation for at least 30 days.** All design choices must make sure that the
system runs continuously for at least 30 days. The battery time is the only exception. This
rule comes from the project owner (2026-11-28). Status:

| Resource | Design | Result |
|---|---|---|
| System log | In RAM only (`Storage=volatile`), limited to 16 MB. The oldest entries are deleted. About 3 to 4 MB per day. | Conforms. |
| Log files on the SD card | No `rsyslog`. `/var/log` was 208 KB. Only login records grow, a few hundred bytes per login. `logrotate` is active. | Conforms. |
| Files of the bridge and the decoder | No files are written. Messages go to the system log. | Conforms. |
| Memory of the bridge | Aircraft expire after 60 s, devices after 600 s. | Conforms by design. Not measured over a long run. |
| Clock | Runs freely after boot (section 9, item 7). The heartbeat time of day comes from the GPS. Intervals use a monotonic clock. | Conforms. |
| Failure without recovery | A full report queue can stop a thread (section 9, item 8). This occurred on 2026-11-29: no traffic and no GPS for about 11 hours. A hung Wi-Fi radio is not recovered: a power cycle is necessary (section 9, item 12). | **Does not conform.** Open. |
| Power | Undervoltage at start and when a USB device is connected (section 9, item 12). | **Does not conform.** Open. |
| Evidence | The longest recorded continuous run is 25 min (section 8). | **No test of 30 days.** Open. |

## 2. Messages and rates

| ID | Message | When the bridge sends it | Conformance |
|---|---|---|---|
| `0x00` | Heartbeat | Once per second, always. | S1.3, S2. See section 3. |
| `0x65` | ForeFlight ID | Once per second, with the heartbeat. | S2. Capability bit 0 = 0 (WGS-84 ellipsoid). All other capability bits are 0. |
| `0x0A` | Ownship report | Once per new GPS position: 1 per second with the old NMEA GPS, 10 per second with the Garmin GLO 2. Without a fix: a position-less report once per second. | S1.2, S2. See section 4. |
| `0x0B` | Ownship geometric altitude | With the ownship report, when `GGA` gives an altitude and a geoid separation. | S1.4, S2. See section 4. |
| `0x14` | Traffic report | Once per newly decoded position. Never repeated. | S1.2. See section 5. |

The send loop has a guard: a burst of incoming reports cannot delay the heartbeat past its
time.

## 3. Heartbeat

| Field | Content |
|---|---|
| GPS position valid (status byte 1, bit 7) | Set while the GPS has a fix (section 4). |
| UAT initialized (status byte 1, bit 0) | Always set. |
| UTC OK (status byte 2, bit 0) | Set only when the time comes from the GPS and the last fix is less than 60 s old. Without a GPS (for example on a PC), set; the system clock is then the reference. |
| Time stamp | Seconds since 00:00 UTC. From the GPS time of day when known, otherwise from the system clock. |
| Message count | Number of ADS-B messages received in the last second, limited to 1023. |

**Why the heartbeat is always sent.** Other messages do not replace it:

1. It is the only message with the GPS-valid bit, and that is the only status bit that apps
   read (S2). This bit controls the "Seeking GPS satellites" state of SkyDemon.
2. Only the heartbeat and the ownship report keep the device "Connected" (S2). Traffic reports
   do not.
3. With few aircraft and no GPS fix, the heartbeat is the only message on the network. If it
   stopped when other messages exist, the connection would depend on traffic density.

**Cost.** The heartbeat is about 11 bytes on the network, once per second. This is negligible.

**Clock.** The Raspberry Pi has no battery clock (S8). The bridge therefore uses the GPS time
of day. It does not use the GPS date, because the receiver in use reports a wrong date (S7).
Log lines also show the GPS time when it is known.

## 4. Ownship report and ownship geometric altitude

| Field | Content |
|---|---|
| Address type | 1 (self-assigned address). |
| Address | `F00000` by default. Option `--ownship-icao` changes it. |
| Latitude, longitude | From `RMC`. From `GGA` if the receiver sends no usable `RMC`. |
| Altitude (pressure altitude) | Not available (`0xFFF`). The system has no barometric sensor. The GPS altitude is sent in message 11. Option `--gps-as-pressure-altitude` sends the GPS altitude above MSL in this field, for ground tests only. **Deviation** while that option is set (section 9, item 14). |
| Ground speed, track | From `RMC`. No track below 2 kt, because the GPS track is noise at low speed. |
| Vertical velocity | Always not available (`0x800`). NMEA gives no vertical speed (S7). |
| Airborne bit | Set at a GPS ground speed of 30 kt or more. Option `--airborne-speed` changes the limit. SkyDemon does not use this bit (section 9, item 13). |
| NIC, NACp | From EPU = 5 × HDOP (metres), with the DO-260B limits. 0 (unknown) when there is no current HDOP. **Deviation**: an assumed range error of 5 m per satellite (section 9, item 3). |
| Call sign | Empty by default. Option `--callsign` sets it. |

**Loss of fix.** The fix is lost 2.5 s after the last valid position sentence. While there is
no fix, the bridge sends a position-less ownship report once per second (latitude and longitude
0, altitude not available, NIC and NACp 0) and clears the GPS-valid bit.

**Geometric altitude (message 11).** The value is height above the WGS-84 ellipsoid in 5 ft
steps, as the GDL90 specification defines (S1.4). The ForeFlight ID message declares the same
datum (capability bit 0 = 0). An app that does not read the ID message therefore also reads the
value correctly. The vertical warning bit is 0. The vertical figure of merit is "not available"
(`0x7FFF`), because NMEA gives no vertical accuracy (S2, S7).

**Position source in SkyDemon.** SkyDemon takes its position from the ownship report (S3.2).
The Raspberry Pi therefore has an NMEA GPS receiver. Without a fix, SkyDemon has no position.

## 5. Traffic report

| Field | Content |
|---|---|
| Address type | 0 for DF17 and for DF18 with CF 0. 1 for DF18 with CF 1. Other DF18 messages (TIS-B, ADS-R) are not used. |
| Latitude, longitude | The position decoded from the message that caused the report. |
| Altitude | Barometric altitude from the airborne position message. Both codings are decoded (25 ft steps and Gillham, S6). Not available for surface positions. **Deviation**: when the message has no altitude, the previous altitude is kept (section 9, item 5). |
| Speed, track, vertical velocity | The last values received in a velocity message (type code 19). Track type 1 = true track. Track type 2 = magnetic heading (airspeed subtypes 3 and 4). **Deviations**: the values are kept until the aircraft expires (60 s), and subtypes 3 and 4 put airspeed in the ground speed field (section 9, item 5). |
| Airborne bit | Cleared for surface position messages (type codes 5 to 8). |
| Extrapolated bit | Never set. |
| NIC | From the type code of the last position message. **Deviation**: type code 11 gives NIC 9, although it can mean NIC 8 (section 9, item 5). |
| NACp | From the last operational status message (type code 31). 0 until one is received. |
| Emitter category | From the identification message (type codes 1 to 4). 0 until one is received. |

A message without a new position (identification, velocity, status) does not cause a report.
When no new positions arrive for an aircraft, the reports stop. SkyDemon then removes the
aircraft after its own timeout.

## 6. Transport

The bridge sends to UDP port 4000 (S2). Without options it sends each message to the broadcast
address of each network interface. With option `--unicast-subnet` it also sends a copy to each
device in the given subnets, because Wi-Fi acknowledges and retries unicast frames but not
broadcast frames (S5). With option `--no-broadcast` it sends no broadcast.

**Pi settings since 2026-12-01: unicast only** (`--no-broadcast --unicast-subnet` for
`10.42.0.0/24`, `172.20.10.0/28` and `192.168.1.0/24`). Each device gets each message once,
as with Stratux (S4). This conforms with the GDL 90 Extended Specification of ForeFlight, which
requires unicast because iOS apps do not reliably receive broadcast (S4). It also removes the
double delivery of section 9, item 16. SkyDemon sends no discovery message (no datagram on UDP
port 63093 in 20 s, 2026-11-30), so the bridge must find the devices itself.

**Device discovery.** The bridge reads the ARP table every 5 s. To fill the table, it sends an
empty datagram to each address of a subnet: every 5 s for up to 32 addresses (iPhone hotspot,
where the Pi is a client), once per minute for up to 256 addresses (home network, Pi hotspot).
On the Pi hotspot, a device also appears in the table when it gets its address from the Pi.
A device stays on the list for 600 s after it was last seen. On the home network every device
in the table gets the data (7 devices on 2026-12-01, also the router). A device that does not
listen on port 4000 ignores the data.

**DHCP leases of the own hotspot** (since 2026-12-01, option `--dhcp-leases`). Each device with
a lease from the Pi gets the data, also while it sleeps and does not answer ARP. The lease file
of NetworkManager can be read only by root. A path unit (`../pi/setup-leases.sh`) copies it to
`/run/adsb-gdl90/dhcp.leases` at each change. The copy is in RAM (principle 1.4).

**Wi-Fi drop** (since 2026-12-01). While the network of a device is not connected, the device
stays on the list and its 600 s do not run. After a drop of any length it gets the data at once.
Nothing is sent to it while its network is down. Before this change, a drop removed all devices,
and a sleeping iPad was not found again for more than 5 min (section 8, 2026-12-01).

**Networks.** The Raspberry Pi selects a network at start, in this order:

| Order | Network | Subnet | Notes |
|---|---|---|---|
| 1 | iPhone Personal Hotspot | `172.20.10.0/28` | The iPad keeps internet access. "Maximise Compatibility" must be on (S4). Profiles exist for both spellings of the apostrophe. |
| 2 | Home network | `192.168.1.0/24` | For maintenance. Broadcast only, because the subnet is too large for device discovery. From 2026-11-23 to 2026-11-28 the Pi settings had `--target 192.168.1.183` (the iPad). It was removed, because the second copy probably made aircraft jump (section 9, item 16). |
| 3 | Own hotspot `ADSB-GDL90` | `10.42.0.0/24` | The Pi is the access point. WPA2 with AES (CCMP) only (S4). |

The network is selected once, at start (`adsb-wifi-fallback`, `../pi/setup-mobile.sh`). Nothing
changes the network while the Pi operates, so the Pi never disconnects a client. Decision of the
project owner, 2026-11-29 (section 9, item 12). Consequences: when the phone hotspot is lost, the
Pi tries to join the phone again and does not start its own hotspot. A hung radio needs a power
cycle.

## 7. Conformance with SkyDemon

| Item | Requirement or behaviour (specifications) | Bridge | Result |
|---|---|---|---|
| Device option | GDL90 Compatible Device (S3.1). | Generic GDL90 over UDP port 4000. | Conforms. |
| Position source | Ownship report from the device (S3.2). | Ownship from an NMEA GPS, once per fix. | Conforms. |
| Position timeout | 10 s without an ownship position (S3.3, project test). | 1 ownship report per second with a fix (10 per second with the GLO 2, longest measured gap 0.3 s). Longest measured gap 1.5 s. 1 heartbeat per second. | Conforms. |
| Relative altitude of traffic | SkyDemon shows traffic only when the ownship report has a pressure altitude (S3.4, tested 2026-11-24). | Ownship pressure altitude not available, except with the test option `--gps-as-pressure-altitude`. | **Does not conform.** Without the test option, SkyDemon shows no traffic (section 9, item 1). |
| Single source | Two GDL90 sources make the position move between them (S3.2). | — | Operate only one bridge on a network. |
| Height limit | Traffic above the limit is hidden (S3.4). | — | Set "Other Traffic" in SkyDemon high enough. |
| Traffic lifetime | About 7 s without a new report. SkyDemon extrapolates the target along its last track until then (S3.4, tested 2026-11-24). | Reports are not repeated (principle 1.1). Measured gaps per aircraft: mostly 3.1 s or less, one of 9.1 s (2026-11-24). | **Conforms for most aircraft.** An aircraft with gaps over 7 s disappears and comes back (section 9, item 10). |
| Locked screen | iOS stops the app (S4). | — | Set iPad Auto-Lock to "Never" and Low Power Mode to off. |

## 8. Evidence

| Test | Date | Result |
|---|---|---|
| Unit and integration tests | 2026-11-23 | 41 tests pass. |
| Unit and integration tests, with the tests of the GDL90 monitor | 2026-11-24 | 49 tests pass. The monitor decodes each message type of the bridge (round trip). |
| GDL90 monitor on the PC, Pi hotspot `ADSB-GDL90` (second Wi-Fi adapter, address `10.42.0.114`), 10 s | 2026-11-29 | Messages of the Pi (`10.42.0.1`) received by broadcast: heartbeat, ForeFlight ID and position-less ownship report, each 10 in 10 s, longest gap 1.0 s. No CRC error. No GPS fix and no traffic at that time, because the threads of the bridge had stopped (next row). Before the test, the adapter had DHCP off, and Windows had set the network to Public, where a firewall rule blocks incoming UDP for Python. Both were corrected (`../README.md` section 2.4). |
| No traffic and no GPS on the Pi hotspot, while aircraft were in the area and the antenna was outside | 2026-11-29 | The decoder worked: 53 DF17 frames and 157 other Mode S frames in 10 s on port 30005, signal up to 104. The bridge process had one thread only, and no connection to port 30005. Log: no status line for 854 s after 10:40:14 (GPS time), then `queue.Full` in the decoder thread and the GPS thread. After `systemctl --user restart adsb-gdl90`: 3 threads, 4 aircraft, GPS 5 satellites. GDL90 monitor, 9 s: 21 traffic reports, 10 ownship reports with geometric altitude, 9 heartbeats. `throttled=0x50005` (undervoltage at that time). See section 9, item 8. |
| GDL90 monitor with `--pi-power raspberry`, home network, 25 s, and all tests | 2026-11-29 | 78 tests pass. The monitor read the power state of the Pi over SSH every 5 s. It showed 4 changes in 25 s: undervoltage now (`throttled=0x50005`), power OK (`0x50000`), undervoltage again, and the kernel count from 8 to 9 events since boot. A wrong SSH host gave one error line, and the reception of GDL90 continued. The power supply in use was not recorded (section 9, item 12). |
| GDL90 monitor on the PC, home network, 5 s | 2026-11-24 | Messages of the Pi received by broadcast: heartbeat 1.00/s with GPS-valid bit, ownship with geometric altitude, traffic. No CRC error. |
| Option `--always-airborne` on the Pi, home network, GDL90 monitor on the PC, 5 s | 2026-11-24 | 54 tests pass. Ownship reports at 0 kt have the airborne bit set. SkyDemon still showed "on the ground" and no traffic. The option was removed on 2026-11-24. |
| Option `--gps-as-pressure-altitude` on the Pi, GDL90 monitor on the PC | 2026-11-24 | 54 tests pass. Ownship reports have altitude 350 ft (GPS, MSL). SkyDemon on the iPad showed traffic, with the ownship "on the ground". Without the option, no traffic. |
| Ownship only, from the PC: message 10 with 2000 ft pressure altitude, message 11 with 6000 ft MSL | 2026-11-24 | SkyDemon on the iPad showed ALT 6000 ft. The display uses message 11. |
| Ownship only, from the PC: message 10 with 2000 ft pressure altitude, no message 11 | 2026-11-24 | SkyDemon showed no ALT and no HGT. The result "not on the ground" of this test is not valid: a second test program sent message 11 at the same time. |
| Ownship only, from the PC: message 10 with 100 ft and 3000 ft pressure altitude, no message 11 | 2026-11-24 | SkyDemon showed "on the ground", also directly after an airborne state from message 11. The pressure altitude does not control this state. |
| Ownship only, from the PC: message 10 with pressure altitude not available, message 11 with 6000 ft MSL | 2026-11-24 | SkyDemon showed ALT 6000 ft and did not show "on the ground". |
| Ownship only, from the PC: message 10 with pressure altitude not available, message 11 with 115 ft MSL | 2026-11-24 | SkyDemon showed "on the ground". The state follows the GPS height. |
| Same, with message 11 from 200 ft to 1000 ft MSL | 2026-11-24 | "On the ground" up to 570 ft above the ellipsoid (ALT 490). At 575 ft (ALT 500) mostly not "on the ground", but not always with identical data. A first series was not valid, because two test programs ran at the same time. |
| Same, over the sea, message 11 with 250 ft and 400 ft MSL | 2026-11-24 | HGT 260 ft: "on the ground". HGT 410 ft: not "on the ground". With the result over land: SkyDemon shows "on the ground" below about HGT 300 ft (`specifications.md` section 3.4). |
| One test aircraft from the PC (100 kt, 2 NM, 1000 ft above), 10 reports at 1 s, then none | 2026-11-24 | SkyDemon removed the aircraft about 7 s after the last report. Until then it moved the aircraft along its last track. |
| Same, 250 kt in a right turn of 3 deg/s, 20 reports at 1 s | 2026-11-24 | After the last report SkyDemon moved the aircraft in a straight line on its last track. It does not continue the turn. |
| Same, straight line, climb at 2000 ft/min (20 reports) and 6000 ft/min (10 reports) | 2026-11-25 | After the last report SkyDemon kept the last relative altitude (+1.6 and +1.9) and the climb arrow until it removed the aircraft. It does not extrapolate the altitude. |
| Heartbeat after a clock jump of 1 day forward and 1 hour back (new test), and all tests | 2026-11-28 | Before the correction: 77 679 heartbeats in 8 s (forward) and 3 in 8 s (back). After: about 1 per second in both cases. 56 tests pass. On the Pi: 20 heartbeats and 20 ownship reports in 20 s. |
| Traffic positions on the home network, broadcast plus `--target` unicast to the iPad | 2026-11-28 | SkyDemon showed many aircraft jump between two positions. The bridge sent no jump: 149 reports of 3 aircraft in 40 s, each within 600 kt of the previous report. Only one GDL90 sender. |
| Same, without `--target` (broadcast only), 11 min, up to 7 aircraft | 2026-11-28 | No jumps seen in SkyDemon. Probable cause: two copies of each report (broadcast and unicast) arrived at the iPad in a different order. Not proven, because the jumps had also stopped shortly before the change (section 9, item 16). |
| Wi-Fi watchdog with simulated system commands (`../tests/test_wifi_watch.py`), and all tests | 2026-11-29 | 9 cases of the watchdog pass: no action with a client or a gateway reply, hotspot after 30 s without Wi-Fi, step 1 after 3 min without a client and again after 10 min, step 1 after 60 s without a gateway reply, driver reload but no restart when the scan finds no network, one restart only when the scan fails, a new restart allowed after 30 min of good operation. 83 tests pass. Installed on the Pi the same day (checksum identical to the repository). The watchdog and its test were removed later that day (section 9, item 12). |
| Heartbeat example of S1.1 | 2026-10-11 | Reproduced byte for byte. |
| ADS-B reference messages ("The 1090 MHz Riddle") | 2026-10-11 | Position, altitude, call sign and velocity decoded correctly. |
| Gillham code table (44 rows) and full range −1200 ft to 126 700 ft | 2026-11-23 | All decoded correctly. |
| Send rates on the Pi, 90 s | 2026-10-11 | Heartbeat 1.00/s. Ownship 1.00/s, longest gap 1.5 s. Traffic 9.2/s, longest gap 0.9 s. |
| Wi-Fi link, Pi hotspot to a PC client, unicast | 2026-10-11 | 1800 of 1800 packets (90 s). 14 998 of 15 000 packets (25 min), no gap over 0.7 s. |
| SkyDemon on iPad, Pi hotspot | 2026-10-11 | Device, GPS and traffic shown. |
| SkyDemon on iPad, iPhone hotspot | 2026-10-12 | Device and GPS fix shown. Traffic not confirmed: the receiver heard no aircraft at that time. |
| Bridge of 2026-11-23 on the Pi, home network, 8 s capture on the PC | 2026-11-23 | Services run. ForeFlight ID capability bits 0. Ownship pressure altitude `0xFFF`. Heartbeat, ID message and ownship report about 1/s. No GPS fix and no traffic (indoors). |
| GPS unplugged and plugged in again, receiver outdoors | 2026-11-23 | The bridge opened the GPS again without a restart, 6 s after "no data". 3D fix, 4 satellites, HDOP 5.4. In 10 s: 10 ownship reports, 10 geometric altitude messages, GPS-valid bit set in all 11 heartbeats. |
| Ownship gaps on the home network (broadcast only), 90 s, recorded on the Pi and on a PC Wi-Fi client at the same time | 2026-11-23 | Pi: 90 ownship reports, no gap. PC: 89 reports, one gap of 3.1 s. In an earlier 90 s run the PC had gaps of 2.1 s to 5.0 s. GPS fix not lost. The losses are on the Wi-Fi broadcast path. SkyDemon on the iPad often showed "Waiting for location data", but that message had a different cause (see the next row). |
| Home network with `--target` to the iPad: PC capture 60 s, and ping from the Pi to the iPad 60 s | 2026-11-23 | PC: no ownship gap over 1.8 s, only one GDL90 sender (the Pi). iPad: 60 of 60 replies, but delays up to 3.0 s (Wi-Fi power saving of the iPad). SkyDemon still showed "Waiting for location data". **Cause:** the device option "GDL90 Compatible Device" was not selected in SkyDemon, so SkyDemon used the location service of the iPad. The project owner thinks that the setting was lost when the SkyDemon subscription expired (`specifications.md` section 3.3). |
| Pi stopped (red LED on, green dark) after it was lifted, then restarted | 2026-11-28 | At the restart the kernel cleaned up orphan files of the root file system (unclean stop). No SD card read error. Undervoltage again 17 s after start, on the wall supply. A loose power or SD card contact is suspected (section 9, item 12). |
| Pi unreachable on all networks after a start on the second power supply | 2026-11-28 | Undervoltage at the start (`0x50000`). NetworkManager showed the hotspot as active, but no client could see it, and a scan found only the own hotspot. The home network could not be found. After `sudo reboot`: the Pi joined the home network, no undervoltage (`0x0`), GPS not connected. Probable cause: the Wi-Fi radio hung at a voltage dip during the start (section 9, item 12). |
| Pi on no network again (green LED active), restart by power off and on | 2026-11-29 | Not on the home network, own hotspot not visible. After the restart: on the home network, undervoltage 21.5 s after boot for 2 s (`0x50000`), Wi-Fi started normally. The log of the hang is lost (volatile system log). Probable cause: the Wi-Fi radio hung again (section 9, item 12). The new watchdog was installed after this restart. |
| Pi on the second power supply overnight, 11 h, home network | 2026-11-29 | About 610 undervoltage events, up to 162 per hour, and undervoltage at the time of the check (`throttled=0x50005`). During undervoltage the Wi-Fi driver lost the router twice ("AP off", Pi time 12:33 and 14:55). Each time the watchdog started the hotspot. The first time, step 1 returned to the home network after 16 min. The second time the Pi stayed on its hotspot for more than 6 h: after each reset NetworkManager joined the home network by itself, and 6 s later the `nmcli device connect` command of the watchdog stopped that connection. Corrected the same day (section 9, item 12). The Pi did not stop, and the hotspot worked for a PC client. |
| Garmin GLO 2 on USB, switched on: 10 s read through the driver `garmin_gps`, then direct USB read with the commands Start Session, Product Request and Start PVT | 2026-11-30 | No data and no answer. The USB port gives power only. |
| Garmin GLO 2 over Bluetooth (CSR adapter, `/dev/rfcomm0`), Pi indoors behind metallized windows, home network | 2026-11-30 | Pairing without a PIN. NMEA capture 60 s: 592 `RMC` and 592 `GGA`, all with a fix, no checksum error. The parser of the bridge gave a geometric altitude for each position except the first. GDL90 monitor on the PC, 30 s: ownship 9.84/s (longest gap 0.3 s), message 11 7.05/s with one gap of 8.5 s. Second run, 60 s: ownship 9.93/s (longest gap 0.3 s), message 11 9.73/s (longest gap 0.5 s), heartbeat 1.00/s, no CRC error. The gap of 8.5 s was not seen again. Cause not known, possibly poor reception indoors (section 9, item 17). |
| SkyDemon on the iPad, home network, bridge with the GLO 2 (10 ownship reports per second, broadcast only) | 2026-11-30 | SkyDemon connected to the device and showed "Seeking GPS satellites". Later it showed a position without ALT, which probably came from the location service of the iPad. The PC received all messages correctly (GPS-valid bit, ownship, message 11). Same result from the PC, with the bridge stopped: ownship at 1 per second, stationary and at 100 kt airborne. A restart of SkyDemon did not change it. |
| `../altitude_test.py` (ownship, message 11 with 6000 ft MSL), bridge stopped, broadcast only, then with a unicast copy to the iPad (`--target 192.168.1.183`) | 2026-11-30 | Broadcast only: SkyDemon changed between "on the ground" and "in the air", no ALT. With the unicast copy: "in the air" all the time, no ALT. **Not valid as a comparison:** the stop command on the PC ended only the wrapper, so earlier test programs continued to send (up to 4 min). During these tests and during the earlier tests of this day, two GDL90 sources were on the network at times. After the iPad joined the Wi-Fi network again, SkyDemon showed ALT 6000 (test program) and traffic (bridge) with broadcast. The GLO 2 lost its fix indoors several times (GPS-valid bit clear). A replay of 60 s of GLO 2 data through the bridge on the PC gave 540 ownship reports and 537 message 11. See section 9, item 17. |
| SkyDemon, broadcast only against unicast only, GLO 2 with a clear view of the sky (11 to 14 satellites, HDOP 0.7 to 0.8), bridge the only GDL90 source (no test program running), home network | 2026-11-30 | The Pi sent about 20 datagrams per second (10 ownship, about 10 message 11). Broadcast only: SkyDemon showed ALT with a red X (no altitude). Unicast only to the iPad (`--no-broadcast --target 192.168.1.183`), after a restart of navigation in SkyDemon: ALT 270 ft (GGA: 73 m to 80 m above MSL). Broadcast only again: red X directly after the change, and also after a restart of navigation. SkyDemon uses the ownship with unicast and does not use it with broadcast. No traffic in the test: almost no aircraft were received (late evening, antenna indoors). |
| Unicast only (`--no-broadcast` with `--unicast-subnet`), new tests, and the bridge on the Pi, home network | 2026-12-01 | 82 tests pass (new: no copy to the broadcast address, exactly one copy to each device, a subnet of 256 addresses probed once per minute only). On the Pi: 7 devices found at start, the iPad among them. GDL90 monitor on the PC, 30 s: heartbeat 0.99/s, ownship 6.96/s (longest gap 0.3 s), message 11 6.93/s, traffic 1.79/s, no CRC error, one sender. The Pi sent 126 datagrams per second, no send buffer error, no dropped frame. The bridge used 8 % CPU. SkyDemon on the iPad showed ALT as a number, and it stayed. |
| Loss of Wi-Fi and Bluetooth at the same time, home network, unicast only, GLO 2 on its own power source | 2026-12-01 | From 00:04 UTC four gaps of 3.2 s in the GLO 2 positions. 00:13:30 UTC fix lost. 7 s later the Wi-Fi driver lost the router ("AP off") and did not find the network for about 6 min ("ssid-not-found"). In the same time the GLO 2 link gave no data. GPS fix back after 318 s, Wi-Fi about 50 s later. The 1090 MHz receiver (USB) worked the whole time. No new undervoltage. The Pi did not restart. The bridge found the devices again within 5 s, without a restart. SkyDemon showed "Device connection lost". Probable cause: interference in the 2.4 GHz band near the Pi, for example between the Bluetooth adapter and the Wi-Fi adapter in neighbouring USB ports. Not proven. Log saved on the Pi in `~/hang-1795869001.log`. |
| iPad not found again after the Wi-Fi drop (row above) | 2026-12-01 | After the Wi-Fi returned, the bridge found 6 of 7 devices within 5 s, but not the iPad: it did not answer ARP while it slept. SkyDemon showed "Device connection lost" for more than 5 min. A ping from the Pi woke the iPad, and the bridge found it 5 s later. Corrected the same day (section 6: devices kept through a Wi-Fi drop, DHCP leases of the own hotspot). |
| Devices kept through a Wi-Fi drop, DHCP leases, new tests, and the bridge on the Pi | 2026-12-01 | 86 tests pass (new: devices kept through a drop of 2 h and served at once after it, nothing sent while the network is down, a lease alone makes a device a client, a missing lease file is ignored). On the Pi: lease copy service active, `/run/adsb-gdl90/dhcp.leases` readable. The bridge found 7 devices on the home network and 2 leases of the Pi hotspot. **Not yet tested:** a real Wi-Fi drop, and the Pi hotspot with the iPad. |
| Walk with power bank, 30 min | 2026-10-11 | No GPS loss. iPad stayed connected. Continuous undervoltage warnings. |

## 9. Open items and deviations

Items 1 to 8 are deviations from the protocols or from principle 1.1. `../REVIEW.md` gives the
details and the proposed corrections. The item numbers of the review are in brackets.

1. **SkyDemon with no ownship pressure altitude is not tested** (A1). Since 2026-11-23 the
   ownship pressure altitude is "not available" (section 10). It is not known how SkyDemon then
   shows the relative altitude of traffic. Test this on the ground before flight. A barometric
   sensor would give a real pressure altitude.
   **Observation 2026-11-23, on the ground (not valid for this item):** SkyDemon showed ALT 90,
   then 80, and HGT −50. These values did not follow message 11. At that time the device option
   "GDL90 Compatible Device" was not selected, so SkyDemon used the location service of the
   iPad. The observation therefore does not show how SkyDemon uses the GDL90 data. Repeat the
   test with the device selected.
   **Test 2026-11-23, on the ground, device selected:** SkyDemon showed ALT 310 ft and HGT
   170 ft. At the same time `GGA` gave 94.4 m (310 ft) above MSL and a geoid separation of
   23.1 m. Message 11 gave 385 ft above the ellipsoid. Therefore SkyDemon shows the GPS
   altitude above MSL. It reads message 11 as height above the ellipsoid and converts it to MSL.
   The relative altitude of traffic is still not tested, because no aircraft was received.
   **Result 2026-11-24, on the ground:** SkyDemon shows **no traffic** when the ownship pressure
   altitude is "not available". With the GPS altitude in the pressure altitude field (item 14),
   SkyDemon shows traffic. A pressure altitude is therefore necessary to show traffic. Options
   for flight: a barometric sensor (correct), or the GPS altitude as pressure altitude (an error
   of about 27 ft per hPa of QNH difference from 1013.25 hPa). The project owner must decide.
   **Test 2026-11-24, ownship altitude display:** message 10 had 2000 ft pressure altitude and
   message 11 had 6000 ft MSL. SkyDemon showed ALT 6000 ft. The display therefore uses the GPS
   altitude from message 11, also when a pressure altitude exists. A pressure altitude does not
   change the displayed ownship altitude. It is necessary for traffic only. The relative
   altitude of traffic with two different values is not yet tested.
   **Test 2026-11-24, pressure altitude only (no message 11):** SkyDemon showed no ALT and no
   HGT. Message 11 is therefore necessary for the altitude display, and message 10 with a
   pressure altitude is necessary for traffic. The bridge must send both.
2. **A failed receiver is not reported** (A2). When the dongle or the decoder fails, the
   heartbeat continues unchanged. The pilot cannot see the difference between "no traffic" and
   "receiver failed". Proposed correction: set the "maintenance required" bit of the heartbeat
   (status byte 1, bit 6), or stop the heartbeat.
3. **Ownship NIC and NACp are assumed** (A7). They come from HDOP with an assumed range error of
   5 m per satellite. NIC is an integrity bound, which HDOP cannot give. Proposed correction:
   NIC 0, and NACp from the `GST` sentence if the receiver sends it, otherwise 0. First test
   whether SkyDemon accepts an ownship position with NACp 0.
4. **Estimated, simulated and 2D GPS fixes are accepted** (A6). `RMC` mode `E` and `GGA`
   qualities 6, 7 and 8 are accepted. With a 2D fix the altitude is not measured.
5. **Stale and wrong traffic fields** (A9). Altitude, speed, track and vertical velocity are kept
   up to 60 s and sent with each new position. Velocity subtypes 3 and 4 put airspeed in the
   ground speed field. Type code 11 gives NIC 9 instead of the lower value 8.
6. **First position from one message, without a range check** (A8). The first position of a
   new aircraft can come from one message, decoded locally against the ownship position. At
   60° latitude this is unambiguous only within about 150 NM east–west. An aircraft further away can be
   placed about 300 NM wrong.
7. **Timing uses the system clock** (A4). The Pi clock can jump when network time becomes
   available (a jump of 45 s was seen, and a jump of 3.5 days on 2026-11-28). A forward jump
   caused a burst of heartbeats: on 2026-11-28 about 300 per second for many minutes, which
   delayed the ownship reports and SkyDemon showed "GPS fix lost". A backward jump stopped the
   heartbeat for the size of the jump.
   **Since 2026-11-28 the Pi does not set its clock from the network** (`../pi/setup-clock.sh`,
   `systemd-timesyncd` disabled). The clock runs freely after boot and does not jump while the
   bridge runs. The code correction below is still necessary if the clock is set again.
   **Partly corrected 2026-11-28:** the schedule and the intervals of the main loop use
   `time.monotonic()`. The heartbeat stays at 1 Hz after a jump in each direction
   (`../tests/test_clock_jump.py`). **Still open:** the GPS fix age, the aircraft expiry and the
   CPR pair window use the system clock. After a forward jump the fix can be shown as lost for
   up to 1 s, and aircraft expire early. After a backward jump aircraft do not expire, and an old
   CPR half can pair with a new one, which can give a wrong position.
8. **A full report queue stops a thread** (A3). If the send loop stalls, the reader or GPS
   thread can stop without a restart of the process.
   **Occurred on the Pi on 2026-11-29** (section 8). The main loop stalled for 854 s. The
   queue of 5000 reports became full, and the decoder thread and the GPS thread stopped with
   `queue.Full`. The process continued to run. For about 11 hours it sent only heartbeats and
   position-less ownship reports, with the GPS-valid bit clear. The log continued to show
   "decoder connected", because the flag is not cleared when the thread stops. The service
   did not restart, because the process did not stop. The cause of the stall is not known.
   The system log of the stall (34 227 s to about 35 060 s after boot) shows: undervoltage
   from 34 110 s to 34 138 s, just before the stall. One client on the
   own hotspot from 33 230 s to 36 930 s, which answered the polls of the access point. No
   action of the Wi-Fi watchdog (its actions were at 30 590 s and 37 128 s) and no change of
   network or interface. The network changes in the log of the bridge came after the stall.
   Thus the watchdog did not cause the stall. A UDP send that blocked in the Wi-Fi driver,
   for example after the undervoltage, is a possible cause, not proven. This failure prevents
   continuous operation (principle 1.4). The correction is still open.
9. **Heartbeat rate.** 1 Hz is not verified in the Garmin document (S1.3). All known
   implementations use 1 Hz.
10. **Traffic lifetime in SkyDemon** (section 7). SkyDemon removes a target about 7 s after
    its last report and extrapolates it until then (tested 2026-11-24). Most aircraft had
    report gaps of 3.1 s or less. A distant aircraft with gaps over 7 s (one gap of 9.1 s was
    measured) disappears and comes back. Repeating old reports is against principle 1.1, and
    SkyDemon already extrapolates. No change is proposed. Observe distant aircraft in the next
    flight test.
11. **Reception.** In the last test (2026-10-12) the receiver heard no Mode S message in 30 s,
    while aircraft were 15 to 27 NM away. A fault of the antenna connection is suspected. Not
    yet resolved.
12. **Power supply.** A power bank gave continuous undervoltage warnings. Use a short, thick
    cable and a 5 V / 2.4 A output. On 2026-11-28 two wall supplies (2 A and 2.3 A) also gave
    undervoltage at start. Two failures on that day are probably related: the Pi stopped after
    it was lifted (loose contact suspected), and the Wi-Fi radio hung after a start, so that
    the Pi was on no network. Use a supply made for the Pi (5.1 V, 2.5 A, fixed cable). A hung
    radio is not detected by NetworkManager: it shows the hotspot as active.
    **Correction 2026-11-29, installed on the Pi on 2026-11-29, a real hang not yet tested:** the watchdog
    (`../pi/adsb-wifi-watch.sh`) resets the connection when the hotspot has no client for 3 min
    (then every 10 min), or when the gateway of another network does not reply for 60 s. Without
    a client, a reset disturbs nobody. If the scan fails or finds no network, it reloads the
    Wi-Fi driver. If the scan or the connection still fails, it restarts the Pi, once until the
    radio has worked for 30 min. Limits: with the iPad connected, the station list can keep the
    iPad for some minutes after a hang, so the recovery can take some minutes. In an area without
    other networks, a scan with no result causes a driver reload that is not necessary (about
    20 s without Wi-Fi, no client affected). The logic is tested with simulated system commands
    (`../tests/test_wifi_watch.py`). A real hang cannot be caused on purpose. On the Pi the watchdog found the Wi-Fi device, the connection, the gateway (it answered) and the driver `rtl8192cu` correctly, and it took no action on a working connection.
    **Fault found 2026-11-29 and corrected:** after a reset, the watchdog sent a connect command while NetworkManager joined the home network by itself. The command stopped that connection, so the Pi stayed on its hotspot for a night (section 8). Now the watchdog waits up to 20 s (60 s while a connection is made) for NetworkManager. If no network is joined, it connects the previous client network again, else it starts the hotspot. Test added. In a test on the same day, the corrected watchdog did not return to the home network within 5.5 min after the last client left.
    **Watchdog removed 2026-11-29, decision of the project owner:** each correction added a new fault, and a fault of the watchdog disconnects the iPad in flight. The 30 s hotspot rule was also removed. The network is selected once at start (section 6). A hung radio needs a power cycle by the pilot, on the ground. The supply made for the Pi is the remaining correction.
13. **SkyDemon does not use the airborne bit** (closed 2026-11-24). A test option set the
    airborne bit of the ownship at all speeds. SkyDemon still showed "on the ground" and no
    traffic. SkyDemon sets "on the ground" below about HGT 300 ft, from the GPS height in
    message 11 (`specifications.md` section 3.4). Traffic needs the ownship pressure altitude
    (item 1). The option was not necessary and was removed from the bridge on 2026-11-24. The
    bridge sets the airborne bit from the GPS ground speed, as before.
14. **GPS altitude as ownship pressure altitude, for ground tests** (related to item 1). Option
    `--gps-as-pressure-altitude` puts the GPS altitude above MSL in the pressure altitude field
    of the ownship report. This is the deviation that was corrected on 2026-11-23 (section 10).
    Purpose: find out if SkyDemon needs an ownship pressure altitude to show traffic. On
    2026-10-11 SkyDemon showed traffic on the ground while this field had the GPS altitude.
    Since 2026-11-24 the option is set in the Pi settings. Remove it before flight.
15. **The hotspot can replace a slow known network at start** (found 2026-11-28). The fallback
    service waits 25 s for the state "connected". In a start on the home network, the router
    took 26 s to give an address (DHCP). The fallback started the hotspot 1 s after the
    address arrived, and the iPad on the home network lost the device. Correction in
    `../pi/setup-mobile.sh`: when the 25 s are over and the Wi-Fi is still connecting to a
    known network, wait up to 50 s more for the result. Installed on the Pi on 2026-11-28 (the
    installed script is identical to the repository version). **Not yet tested** in a start
    with a slow DHCP server.
16. **Two copies of each message to a unicast client** (found 2026-11-28). The bridge sends
    each message by broadcast and, to each known device, also by unicast. The two copies take
    different paths and can arrive in a different order. GDL90 has no sequence number, so an
    app cannot find the older copy. SkyDemon then shows an aircraft jump back to its previous
    position. Seen on the home network with `--target`. The same double delivery occurs on the
    two hotspots (`--unicast-subnet`). `--target 192.168.1.183` was removed from the Pi settings
    on 2026-11-28. **Decision of the project owner, 2026-11-28: broadcast only.** The
    `--unicast-subnet` options were removed from the Pi settings. Each device gets each message
    once. Consequence: broadcast frames are not confirmed or repeated, so messages can be lost
    (gaps of 2 s to 5 s were measured on the home network, section 8). Observe the gaps on the
    Pi hotspot and on the iPhone hotspot in the next test.
    **Replaced on 2026-12-01 by unicast only** (item 17, section 6). Each device still gets each
    message once, and Wi-Fi confirms and repeats it.
17. **Garmin GLO 2 as the GPS** (2026-11-30). The bridge reads the GLO 2 over Bluetooth
    (`../README.md` section 3.7.1). Open points:
    - The GLO 2 gives 10 positions per second, so the bridge sends 10 ownship reports per
      second (principle 1.2). SkyDemon with this rate is not yet tested. The project owner must
      decide if the rate stays at 10 per second.
    - In one 30 s run, message 11 stopped for 8.5 s while the ownship reports continued. This
      occurs when no `GGA` with a fix arrives for more than 3 s. It was not seen again in 60 s of
      NMEA and 60 s of GDL90. The GPS was indoors behind metallized windows.
    - A Bluetooth link loss and the reconnection are not yet tested (switch the GLO 2 off and
      on while the bridge runs). A restart of the Pi with the GLO 2 is not yet tested.
    - The GLO 2 runs on its battery unless it has USB power.
    - **SkyDemon does not use the ownship with broadcast only** (clean test 2026-11-30,
      section 8). With unicast only to the iPad, it used the ownship (ALT 270 ft). The earlier
      tests of that day are not conclusive (two sources at times, fix lost indoors). On
      2026-11-28 SkyDemon showed traffic with broadcast only, so the behaviour is not always the
      same. The cause on the iPad side is not known (probably power saving of the iPad Wi-Fi,
      not proven). ForeFlight's specification and Stratux also use unicast (S4).
      **Decision of the project owner, 2026-12-01: unicast only, as Stratux.** `--no-broadcast`
      now also works with `--unicast-subnet` (section 6). Installed on the Pi on 2026-12-01.
      The PC received each message once (30 s, no CRC error, longest ownship gap 0.3 s). The
      Pi sent 126 datagrams per second to 7 devices, with no send error. SkyDemon showed ALT,
      and it stayed (home network). Not yet tested: SkyDemon over a long time (for example a
      flight), and the Pi hotspot and the iPhone hotspot in unicast-only mode.
    - With 18 satellites the GLO 2 gave about 7 positions per second, with 7 satellites 9.8.
      The cause is not known.

## 10. Corrected deviations

| Date | Deviation | Correction |
|---|---|---|
| 2026-11-23 | The ownship report sent GPS altitude in the pressure altitude field. The difference is about 27 ft per hPa of QNH difference from 1013.25 hPa, plus a temperature error (about 600 ft at QNH 990 hPa). (Review item A1.) | Not available (`0xFFF`). There is no barometric sensor. |
| 2026-11-23 | The ForeFlight ID message declared MSL (capability bit 0 = 1), but message 11 carried height above the WGS-84 ellipsoid. At the test position the difference was about 23 m (75 ft). (Review item A5.) | Capability bit 0 = 0 (WGS-84 ellipsoid). |
| 2026-11-23 | Message 11 always sent a vertical figure of merit of 10 m, which the GPS does not supply. | The field is "not available" (`0x7FFF`). |
| 2026-11-23 | The Gillham decoding had no test vector. | 44 table rows and the full altitude range are tested. |
| 2026-10-11 | The heartbeat set UTC OK without a known time. | UTC OK only with GPS time. |
| 2026-10-11 | Ownship vertical velocity was calculated from altitude changes. | Not available (`0x800`). |
