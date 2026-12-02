# Code review: ADS-B → GDL90 bridge

Review date: 2026-10-12.

**Scope:**
- [adsb2gdl90.py](adsb2gdl90.py)
- [pi/](pi/)
- [tests/](tests/)
- [README.md](README.md)

**Goal it was reviewed against:** the bridge is used in flight (SkyDemon on an iPad, Raspberry Pi 2 on a power bank). It must work without guesswork, which means:
- only data that was actually received,
- no simulated, extrapolated or assumed values,
- low power draw,
- safe to publish as a public Git repo.

**Status when reviewed:**
- All 34 tests pass (`python -I -m unittest discover -s tests`).
- The live Pi was inspected read-only over the iPhone hotspot, after 58 minutes of uptime. See [Live check of the Pi](#live-check-of-the-pi-2026-10-12).
- The deployed `adsb2gdl90.py` is identical to the repo copy (same MD5).

**Checked and correct:**
- Mode S CRC-24
- CPR global and local decoding math
- Q-bit and Gillham altitude decoding
- Airborne velocity decoding
- ADS-B → GDL90 emitter category mapping
- GDL90 framing, CRC and byte stuffing (tested against the spec's example)
- Traffic and ownship report layout
- The event-driven design (one report per received position; only the heartbeat is periodic)
- Handling of the GPS week-rollover date bug (only the time of day is used)
- systemd `Restart=always`

---

## Summary

| ID | Item | Type | Effort | Your decision needed |
|---|---|---|---|---|
| A0 | Compare tuner AGC with a fixed gain (outdoor measurement) | Tuning | S (test) | Pick a gain |
| A1 | GPS altitude is sent as pressure altitude. **Interim done 2026-11-23**; SkyDemon ground test open | Safety | M (sensor) / S (interim) | **Yes** |
| A2 | Dead receiver is invisible to the pilot | Safety | M | Pick (4) or (5) |
| A3 | `queue.Full` silently kills the reader or GPS thread | Safety | S | |
| A4 | Timing uses the system clock, which jumps on the Pi | Safety | M | |
| A5 | ~~Geometric altitude: wrong reference, invented accuracy~~ **Done 2026-11-23** | Safety | S | |
| A6 | Estimated, simulated and 2D GPS fixes are accepted | Safety | M | |
| A7 | GPS accuracy (NIC/NACp) is assumed from HDOP | Safety | S | **Yes** |
| A8 | A new aircraft's first position comes from one message, no range check | Safety | M | |
| A9 | Stale fields, airspeed sent as ground speed, optimistic NIC | Correctness | S | |
| B1–B6 | Script bugs, config and README drift | Bug | S | |
| C1–C7 | Battery | Battery | S–M | |
| D1–D6 | Before making the repo public | Public | S | |

Effort: S = under an hour, M = a few hours.

---

## Live check of the Pi (2026-10-12)

This was a read-only inspection over SSH, about 1 hour after boot, with the Pi indoors, at night, on the iPhone hotspot.

| What | Found | Relevant item |
|---|---|---|
| ADS-B messages | 614 of 621 five-second status lines show 0 msg/s, the rest 1–2 msg/s; 0 aircraft. Expected: the antenna is indoors and hears no traffic | A2 |
| Decoder gain | `--gain -10` = tuner AGC (the "0.00 dB" in the log is just how AGC mode reports) | A0 |
| Decoder reconnects | 58 "timed out" reconnects in one hour: the bridge can't tell a silent decoder from a dead one | A2 |
| NTP | `systemd-timesyncd` active and synchronised. At 90 s after boot it **stepped the clock ~45 s forward** (status line 00:18:11 followed 2 s later by 00:18:56) | A4 |
| Undervoltage | `throttled=0x50000`: undervoltage **and** throttling occurred this boot; the kernel logged "Undervoltage detected!" at boot | C7 |
| CPU | `dump1090-mutability` **58%** of one core; bridge 3% (but with almost no traffic) | C3 |
| Wi-Fi TX power | `txpower 20.00 dBm` on the iPhone hotspot: the 10 dBm limit applies only to the Pi's own hotspot | C5 |
| Unicast clients | 3 on the iPhone network, including the **iPhone itself** (the gateway, .1), which gets every GDL90 packet for nothing | C1 |
| Pi env | Has `--unicast-subnet` (the repo env doesn't); **no `--hide`** | B4 |
| config.txt | No LED block (B3); `dtoverlay=vc4-kms-v3d` (GPU/HDMI driver) still active on a headless Pi | C6 |
| Overlay root | Not enabled | A4 |

---

## A. Safety: fix before relying on it in flight

### A0. Tuning: compare tuner AGC with a fixed gain (not a fault)

**Background**
- The near-zero message rate during the live check is explained by the antenna being indoors, where it hears no traffic. It is **not** evidence of a receiver fault.
- dump1090's `Gain reported by device: 0.00 dB` means nothing either: in automatic-gain mode librtlsdr reports 0 dB because no manual gain is set. It is not the actual gain.

**Why it is still worth a test**
- The decoder runs with `DECODER_GAIN=-10`, which is the R820T tuner's own automatic gain control (AGC).
- For 1090 MHz, a fixed gain often gives more messages and longer range than tuner AGC. Whether that holds for this antenna, in this cockpit, is something only a measurement can tell.

**Where**
- `DECODER_GAIN` in [pi/adsb-gdl90.env](pi/adsb-gdl90.env) and in `~/.config/adsb-gdl90/env` on the Pi.
- [pi/run-decoder.sh](pi/run-decoder.sh).

**Solution**
1. With the antenna outdoors (or in the aircraft) and known traffic around, run 5 minutes each with:
   - `DECODER_GAIN=-10` (AGC),
   - `49.6` (maximum),
   - `40.2`,
   - `33.8`.
2. Compare the bridge's `ADS-B msg/s` and `aircraft heard` for each setting. Too much gain can overload the receiver next to other transmitters in the cockpit.
3. Keep whichever setting gives the most messages. If it's a fixed value, make it the default in the repo env and in `run-decoder.sh`.

**Test:** write the comparison down in the README, so the choice is based on a measurement.

### A1. GPS altitude is sent as pressure altitude (your decision)

**Interim solution done 2026-11-23.** There is no barometric sensor, so the ownship pressure
altitude is now "not available" (`0xFFF`). The GPS altitude goes in message 0x0B only. Still
open: the ground test of SkyDemon (see "Solution (interim)" below) and, if wanted, the sensor.

**Problem**
- The ownship report's altitude field is defined as *pressure altitude*. SkyDemon compares it with the pressure altitudes that the traffic sends.
- The bridge puts GPS MSL altitude there. The two differ by roughly 27 ft per hPa that QNH is away from 1013.25, plus a temperature error.
- At QNH 990 that is about 600 ft. Traffic at your level can be shown hundreds of feet above or below you.
- This is exactly the kind of substituted value the "no guesswork" rule forbids.

**Where**
- [adsb2gdl90.py:1109](adsb2gdl90.py:1109): `fix["alt"]` is passed as the altitude of message 10.
- The README says so too: "GPS-höjd används som tryckhöjd".

**Solution (recommended): add a real barometric sensor**
- Use a BMP280, BMP388 or MS5611 on I2C. They cost a few euros and draw current in the µA range.
- In [pi/setup-root.sh](pi/setup-root.sh), enable I2C with `dtparam=i2c_arm=on` in `config.txt`.
- Add a `Baro` class and a thread, standard library only:
  - Open `/dev/i2c-1` and select the chip with `fcntl.ioctl(fd, 0x0703, addr)` (`I2C_SLAVE`).
  - Read the calibration and raw registers, and apply the chip's compensation formula.
  - Convert to pressure altitude: `PA_ft = 145366.45 * (1 - (P_hPa / 1013.25) ** 0.190284)`.
- Add a new option `--baro /dev/i2c-1[:0x76]`.
- The ownship altitude is the PA from the latest reading. If no reading has arrived for 2 s, send `0xFFF` (invalid).
- Cockpit static pressure differs a little from the aircraft's static port, typically tens of feet. Stratux-type devices work the same way.

**Solution (interim, no hardware)**
- Send `0xFFF` (altitude unknown) in the ownship report.
- Send GPS MSL altitude only in the Ownship Geometric Altitude message (0x0B), see A5.
- Then check in SkyDemon how relative traffic altitudes are shown. I don't know how SkyDemon handles an invalid ownship pressure altitude, so test this on the ground first.

**Test**
- Unit test of the PA formula: 1013.25 hPa gives 0 ft, 900 hPa gives about 3240 ft.
- Ground test with the sensor: the PA shown should be about field elevation + (1013 − QNH) × 27 ft.

### A2. A dead receiver is invisible to the pilot

**Problem**
- If the RTL-SDR dongle drops out (the Pi has logged undervoltage) or the decoder hangs, the bridge keeps sending a heartbeat that says everything is fine.
- SkyDemon then shows an empty sky, and the pilot can't tell "no traffic" from "receiver dead".
- Seen on the live Pi: during an hour with almost no messages, the bridge reconnected to the decoder 58 times ("timed out"). Its status line kept saying "decoder connected", and the heartbeat kept saying all was well.

**Where**
- Heartbeat: [adsb2gdl90.py:1146](adsb2gdl90.py:1146).
- `Reader` has no liveness information except `connected`: [adsb2gdl90.py:568-608](adsb2gdl90.py:568).

**Solution**
1. In [pi/run-decoder.sh](pi/run-decoder.sh), add `--net-heartbeat 5` to both the readsb and dump1090-mutability command lines. The decoder then sends an empty Beast frame every 5 s even when nothing is received, so silence means "dead", not "quiet".
2. In `Reader._pump`, set `self.last_rx = time.monotonic()` every time `recv` returns data. Lower the socket timeout from 30 s to 15 s.
3. In the main loop: `receiver_ok = reader.connected and time.monotonic() - reader.last_rx < 15`.
4. When `receiver_ok` is false:
   - Add a `maint` parameter to `gdl_heartbeat` and set status byte 1 bit 6 ("Maintenance Required").
   - Log `ADS-B receiver DOWN` once, and `ADS-B receiver back after N s` on recovery.
   - Show it in the 5 s status line.
5. Optional flag `--quiet-when-receiver-down`: stop sending the heartbeat while the receiver is down. Most apps then show the GDL90 device as disconnected, which is impossible to miss. Ownship would also stop being trusted, which is the price.

Choose between (4) and (5) after testing what SkyDemon actually shows in each case.

**Test**
- Unit test: `gdl_heartbeat(..., maint=True)` sets bit 6 of byte 1.
- End-to-end, in the style of [tests/test_integration.py](tests/test_integration.py): a fake decoder sends frames and then goes silent. Within 15 s the heartbeats carry the maintenance bit, and the bit clears when frames resume.

### A3. `queue.Full` silently kills the reader or GPS thread (confirmed by test)

**Problem**
- The traffic and GPS callbacks call `reports.put_nowait(...)` on a queue limited to 5000 items.
- If the main loop stalls (for example `sendto` blocks while Wi-Fi is congested), `queue.Full` is raised inside the reader thread.
  - `Reader.run` only catches `OSError`, so the thread dies and traffic stops for good.
  - `GpsReader.run` only catches `OSError` and `ValueError`, so the same happens to the GPS thread.
- The process stays alive, systemd doesn't restart it, and the status line still says "decoder connected".

**Where**
- [adsb2gdl90.py:1068](adsb2gdl90.py:1068) and [adsb2gdl90.py:1071](adsb2gdl90.py:1071): `put_nowait`.
- [adsb2gdl90.py:578](adsb2gdl90.py:578): `Reader.run`.
- [adsb2gdl90.py:787](adsb2gdl90.py:787): `GpsReader.run`.

**Solution**
1. Add an `enqueue(item)` helper in `main` that catches `queue.Full`, drops the item and counts drops. The status line shows `N reports dropped` when N > 0.
2. Wrap the body of `Reader.run` and `GpsReader.run` in `try: ... except BaseException:`. Print the traceback, then call `os._exit(1)`. A thread dying unexpectedly then restarts the whole process through systemd (`Restart=always` is already set).
3. Add a systemd watchdog, standard library only:
   - In [pi/systemd/adsb-gdl90.service](pi/systemd/adsb-gdl90.service): `Type=notify` and `WatchdogSec=10`.
   - In the bridge: if `$NOTIFY_SOCKET` is set, send `READY=1` once at startup and `WATCHDOG=1` on every heartbeat tick. Use a `socket.AF_UNIX`, `SOCK_DGRAM` socket; a leading `@` in the path means an abstract socket (replace it with `\0`).
   - When the variable is not set (Windows, tests), do nothing.
   - If the main loop hangs, systemd kills and restarts the bridge within 10 s.

**Test**
- With `queue.Queue(maxsize=1)` and three successive positions, nothing raises and the drop count is 1.
- All existing tests still pass.

### A4. Timing uses the system clock, which jumps on the Pi

**Problem**
- The Pi has no battery clock. It boots with a stale time, from fake-hwclock or from whenever `lock.sh` froze the root filesystem, which can be months behind.
- When it gets internet through the iPhone hotspot, NTP steps the clock. **Confirmed on the Pi:** `systemd-timesyncd` stepped it about 45 s forward 90 s after boot, while the bridge was running.
  - This time the step was small because the Pi had been on recently.
  - After a long storage period, or with `lock.sh` active, it will be hours to months.
- Every age and interval in the bridge uses `time.time()`, so:
  - **Forward step:** `next_tick` is far in the past, and the loop sends every missed heartbeat back to back. A one-month step means minutes of 100% CPU and a flood of packets on Wi-Fi.
  - **Backward step:** `reports.get(timeout=next_tick - now)` waits for the size of the step, so the heartbeat stops. Aircraft never expire, and a CPR half stored before the step can pair with a new one (confirmed by test), which can give a wrong position.

**Where**
- [adsb2gdl90.py:1096-1124](adsb2gdl90.py:1096): the main loop.
- [adsb2gdl90.py:250](adsb2gdl90.py:250): `Tracker.handle`.
- [adsb2gdl90.py:334](adsb2gdl90.py:334): CPR pair window.
- [adsb2gdl90.py:693](adsb2gdl90.py:693) and [adsb2gdl90.py:740](adsb2gdl90.py:740): `Gps`.
- [adsb2gdl90.py:980](adsb2gdl90.py:980): `UdpOut`.

**Solution**
1. Use `time.monotonic()` for every age and interval:
   - the `Tracker.handle` default `now`,
   - `Gps.feed` and `Gps.snapshot`,
   - the main loop's `next_tick`, `last_own`, `last_status`, `last_refresh` and `gps_lost_at`,
   - `UdpOut._update_clients`.
2. GPS time of day: in `Gps.feed`, store `(gps_tod, mono_at_rx)` from the RMC time field. Heartbeat time of day = `(gps_tod + (mono_now - mono_at_rx)) % 86400`, valid for at most 60 s after the last fix.
   - This only counts elapsed time; it invents no data.
   - The heartbeat no longer depends on the system clock at all.
   - Without a GPS time, keep `utc_ok = False` as today.
3. Use wall-clock time only for the log timestamp.
4. Schedule the heartbeat with `next_tick = max(next_tick + 1.0, now)`, so a stall never causes a catch-up burst.

**Test**
- The existing tests pass explicit `now` values, so they keep working.
- New test: monkeypatch `time.time` to jump ±1 h between two `feed` calls. The heartbeat time of day and the fix timeout are unaffected.
- On the Pi: `sudo date -s '+1 hour'` and `sudo date -s '-1 hour'` while it runs. The heartbeat stays at exactly 1 Hz.

### A5. Geometric altitude: wrong reference, invented accuracy

**Done 2026-11-23**, with a different solution than proposed below. Message 0x0B still carries
height above the WGS-84 ellipsoid, and the ForeFlight ID message now declares the ellipsoid
(capability bit 0 = 0), as the GDL90 specification defines. Apps that do not read the ID message
therefore also read the value correctly. VFOM is `0x7FFF` (not available). See
[docs/conformance.md](docs/conformance.md), sections 4 and 10.

**Problem**
- The ForeFlight ID message sets capability bit 0 = 1, which declares that the geometric altitude in message 0x0B is above **MSL**.
- The bridge actually sends MSL + geoid separation, which is height above the **WGS-84 ellipsoid**. At the test position that is about 75 ft wrong in any app that honours the flag.
- The vertical accuracy (VFOM) is hard-coded to 10 m. That is an invented value.

**Where**
- [adsb2gdl90.py:448](adsb2gdl90.py:448): capability flag.
- [adsb2gdl90.py:750-751](adsb2gdl90.py:750): `geo_alt = alt + geoid`.
- [adsb2gdl90.py:1112-1113](adsb2gdl90.py:1112): sending 0x0B.
- [adsb2gdl90.py:484](adsb2gdl90.py:484): `0x00, 0x0A` (VFOM 10 m).

**Solution**
- Send `fix["alt"]` (MSL, straight from GGA) in message 0x0B. That matches the declared MSL datum.
- Remove `geo_alt`, `geoid_m` and the geoid arithmetic. They are no longer needed.
- Change the vertical metrics in `gdl_ownship_geo_alt` to `0x7F, 0xFF`: no vertical warning, VFOM not available.

**Test**
- Update the `geo_alt` expectations in [tests/test_gps.py](tests/test_gps.py).
- New test: decode a 0x0B frame and check that the altitude is the MSL value / 5 ft and bytes 3–4 are `7F FF`.

### A6. Estimated, simulated and 2D GPS fixes are accepted

**Problem**
- The RMC check accepts mode `E` (estimated, i.e. dead reckoning, which is extrapolation). It only rejects `N` and empty.
- GGA accepts any fix quality except 0: 6 (estimated), 7 (manual input) and 8 (simulation) all pass.
- GSA isn't read at all. With a **2D fix** the receiver doesn't measure altitude; it repeats a held or assumed value, and the bridge sends it as measured.
- Your receiver's RMC has no mode field (NMEA 2.2), so the GGA and GSA checks are what actually protect you.

**Where**
- [adsb2gdl90.py:700](adsb2gdl90.py:700): RMC mode.
- [adsb2gdl90.py:715](adsb2gdl90.py:715): GGA quality.
- `Gps.feed` has no GSA handling.

**Solution**
1. GGA: treat quality 1 (GPS), 2 (DGPS), 4 and 5 (RTK) as a fix; everything else is no fix. Store `gga_quality` and `gga_time`.
2. RMC: reject the position when
   - status is not `A`,
   - the mode field exists and is `E`, `M`, `S` or `N`, or
   - the latest GGA (under 1.5 s old) has a quality that is not accepted.
3. GSA: parse field 2 (1 = no fix, 2 = 2D, 3 = 3D) into `gsa_mode` and `gsa_time`.
4. Altitude: use the GGA altitude only if a GSA under 3 s old says 3D. With no GSA, altitude is `None`. Your receiver sends GSA every second, so nothing is lost.
5. GGA-only fallback ([adsb2gdl90.py:722](adsb2gdl90.py:722)): apply the same quality rule.

**Test** (sentences built with the `nmea()` helper in [tests/test_gps.py](tests/test_gps.py)):
- GGA quality 6 + RMC `A` gives no fix.
- RMC with mode `E` gives no fix.
- GSA mode 2 + GGA gives a fix with `alt is None`.
- GSA mode 3 + GGA gives a fix with altitude.
- No GSA at all gives `alt is None`.

### A7. GPS accuracy (NIC/NACp) is assumed from HDOP (your decision)

**Problem**
- The ownship NIC and NACp are calculated as HDOP × 5 m, which assumes a 5 m range error per satellite. That is the "assumed accuracy" you ruled out.
- NIC is an *integrity* bound, which can't honestly come from HDOP at all.
- The test `test_no_invented_values` says "unknown accuracy, not an assumed one", but `test_real_receiver_fix` asserts the HDOP-derived values.

**Where:** [adsb2gdl90.py:752-756](adsb2gdl90.py:752).

**Solution**
1. Always send NIC = 0. NMEA from this receiver has no integrity bound.
2. NACp:
   - If the receiver sends `$GxGST`, take σlat and σlon (in metres), calculate `EPU95 ≈ 2 * sqrt(σlat² + σlon²)` and map it with the existing `epu_to_nacp`.
   - Otherwise NACp = 0 (unknown).
3. **Check SkyDemon first.** Some apps ignore an ownship position whose NACp is 0. Test on the ground with NACp = 0. If SkyDemon rejects it, choose between:
   - keeping the HDOP estimate, clearly documented as an assumption, or
   - a receiver that outputs GST (most u-blox modules do).

**Test**
- Update `test_real_receiver_fix` and `test_no_invented_values` to expect NIC 0 and NACp 0 without GST.
- New test: a GST sentence with σ = 3 m gives NACp 10.

### A8. A new aircraft's first position comes from a single message, with no range check

**Problem**
- When there is no even/odd pair yet, the first airborne position is decoded locally against the ownship GPS position (or `--lat/--lon`).
- Local decoding is only unambiguous within half a CPR zone. At 60° latitude that is only about **150 NM east–west**, and from altitude a 1090 receiver can hear airliners beyond that.
- An aircraft out there is placed wrongly, about 300 NM off, and the first position is never sanity-checked.
- The speed filter only compares against the aircraft's previous position, so it can't catch a wrong first position. A frame repaired by the decoder's `--fix` can also produce a wrong first position.

**Where**
- [adsb2gdl90.py:339-342](adsb2gdl90.py:339): local fallback against the receiver reference.
- [adsb2gdl90.py:363-366](adsb2gdl90.py:363): `_reference`.
- [adsb2gdl90.py:368-383](adsb2gdl90.py:368): `_accept`.

**Solution**
1. Airborne: allow local decoding only against the aircraft's *own* recent position. The receiver reference is not used. The first position must come from a global even/odd pair.
2. Confirmation: add an `Aircraft.reliable` counter. It goes up when a position passes the speed check against the previous one, and resets to 0 on a rejection. Set `pos_new` (and so report) only when `reliable >= 2`. This is the same idea as readsb's position reliability.
3. Range check: if a reference is known (ownship GPS or `--lat/--lon`), reject any position more than `MAX_RANGE_NM = 250` from it.
4. Surface positions always need a reference. Accept them only if the result is within 40 NM of it; the unambiguous limit is 45 NM.

**Cost:** each new aircraft's first report comes about 0.5–1 s later. After that there is no delay.

**Test**
- Rewrite `test_local_decode_with_receiver_reference`: a single even frame with a receiver reference gives **no** position.
- Even + odd + one more frame gives exactly one report.
- A position 300 NM from the reference is rejected.
- Adjust the expected counts in [tests/test_event_driven.py](tests/test_event_driven.py).

### A9. Smaller decoding issues

**Stale fields in traffic reports**
- Altitude, speed, track and vertical rate are kept until the aircraft expires (60 s). They go out with every new position even when they are much older than it.
- Fix:
  - Altitude: take it only from the current airborne position message. If that message's altitude field is 0 (unavailable), send no altitude rather than the previous one ([adsb2gdl90.py:324-326](adsb2gdl90.py:324)).
  - Speed, track and vertical rate: store a `vel_time` when the velocity message is received. Include them in a report only if they are under 5 s old; otherwise send them as unknown ([adsb2gdl90.py:276](adsb2gdl90.py:276)).

**Airspeed sent as ground speed**
- Velocity subtypes 3 and 4 carry IAS or TAS, and the bridge puts it in the GDL90 horizontal velocity field, which is ground speed ([adsb2gdl90.py:315](adsb2gdl90.py:315)).
- Fix: don't set `speed` from subtypes 3 and 4. Keep the heading, with `track_type` 2 (magnetic heading).

**Optimistic NIC**
- Type code 11 means NIC 8 or 9 depending on a supplement bit that isn't decoded, and the table says 9 ([adsb2gdl90.py:182](adsb2gdl90.py:182)).
- Fix: use 8, the lower value.

**Test**
- A velocity message 10 s before a position gives a report with no speed, track or vertical rate.
- An airborne position with altitude field 0 gives altitude 0xFFF.

---

## B. Other bugs and inconsistencies

**B1. `pi/deploy.sh` doesn't run (reproduced)**
- `set -euo pipefail` plus an unset `$SSH_OPTS` stops the script with "unbound variable".
- Fix: add `SSH_OPTS=${SSH_OPTS:-}` right after `set -euo pipefail` in [pi/deploy.sh](pi/deploy.sh).

**B2. The setup scripts overwrite each other**
- [pi/setup-root.sh](pi/setup-root.sh) and [pi/setup-mobile.sh](pi/setup-mobile.sh) both write `/usr/local/sbin/adsb-wifi-fallback`, with different logic and wait times (45 s vs 25 s).
- `setup-root.sh` says it is "safe to run again", but doing so undoes setup-mobile.sh.
- Fix:
  - Move the setup-mobile version (wait up to 90 s for the adapter, 25 s for a known network, three attempts) into `setup-root.sh`, including its `ExecStart ... 25`.
  - Remove the fallback part from `setup-mobile.sh`, leaving only the faster-boot changes.

**B3. `leds-on.sh` undoes something no script does**
- [pi/leds-on.sh](pi/leds-on.sh) deletes a `# adsb-gdl90 leds` block from `config.txt`, but no script in the repo adds it.
- Fix: add the LED-off block to `setup-root.sh` (it saves a little power too):
  - the marker line `# adsb-gdl90 leds` followed by exactly two lines, so it matches `sed '/adsb-gdl90 leds/,+2d'`;
  - e.g. `dtparam=act_led_trigger=none` and `dtparam=pwr_led_trigger=none`.
- Check the exact parameter names for the Pi 2 on the device.

**B4. README and config drift**
- The README says vertical rate ("stig/sjunk") is calculated for ownship. It isn't, correctly. Remove the claim.
- The README says the bridge runs with `--unicast-subnet 10.42.0.0/24 --unicast-subnet 172.20.10.0/28`. The Pi's env has it, but the repo's [pi/adsb-gdl90.env](pi/adsb-gdl90.env) doesn't. Add it to `BRIDGE_ARGS` in the repo, so a reinstall gives the same result.
- `--hide` isn't set, neither in the repo nor on the Pi. Without it your own transponder appears as traffic right on top of you, often with constant alerts.
  - Add a commented example: `# add  --hide <your aircraft's ICAO hex>`.
  - Explain in the README why it matters.
- `deploy.sh` only copies the env file if the Pi has none, so the repo and the Pi drift apart. Make `deploy.sh` print a `diff` when they differ, without overwriting.

**B5. Optional: drop `--fix` from dump1090**
- `--fix` in [pi/run-decoder.sh](pi/run-decoder.sh) lets the decoder repair frames with a one-bit error.
- Without it, only frames that arrive intact are used (stricter), and the decoder uses less CPU.
- Possible cost: slightly fewer positions at long range.

**B6. Small cleanups**
- [tests/test_unicast.py](tests/test_unicast.py) has a duplicate `if __name__ == "__main__"` block at the end.
- ~~The comment in `test_gillham_altitude` mentions a Gillham case, but only a Q-bit value is tested. Add a real Gillham-coded vector.~~
  **Done 2026-11-23.** The test is renamed `test_q_bit_altitude`. The new class `GillhamAltitudeTest` in [tests/test_adsb2gdl90.py](tests/test_adsb2gdl90.py) decodes the 44 rows of the Gillham code table (Wikipedia) and the full range from −1200 ft to 126 700 ft.

---

## C. Battery

Most power goes to hardware: the RTL-SDR dongle, the Pi 2 and the Wi-Fi adapter. The items below are what software can save. Measure with a USB power meter between the power bank and the Pi before and after.

**C1. Every packet goes out twice**
- Each GDL90 message is sent as broadcast **and** as unicast to every known client ([adsb2gdl90.py:1007](adsb2gdl90.py:1007)).
- On the iPhone hotspot, the broadcast is relayed by the iPhone at the lowest rate and wakes the iPad as well.
- The iPhone itself (the hotspot gateway, `172.20.10.1`) is also counted as a client, so it receives a unicast copy of every packet. Seen on the live Pi: 3 clients, one of them the iPhone.
- Fix:
  - In `UdpOut.send`, skip broadcast on an interface whose network already has at least one known unicast client. Keep broadcast while no client is known.
  - Exclude the interface's default gateway from the clients. Read it from `/proc/net/route`, or simply exclude `.1` of the iPhone subnet.

**C2. Constant ARP probing**
- Every 5 s, all 13 other addresses of the iPhone subnet are probed ([adsb2gdl90.py:963](adsb2gdl90.py:963)). That keeps ARP broadcasts going for addresses nobody uses.
- Fix: probe a subnet every 5 s only while it has no known client; once one is known, every 60 s.

**C3. CPU: the decoder dominates; the bridge is small but grows with traffic**
- Measured on the Pi: `dump1090-mutability` used **58%** of one core and the bridge 3%. That bridge figure was with no traffic (indoor antenna), so it isn't representative.
- The decoder's demodulation is the biggest CPU (and thus power) user, and it can't be removed. The `--fix` repair (B5) adds to it.
- `parse_beast` and `Tracker.handle` cost about 19 µs per frame on the PC. The Pi 2 is roughly 15–20× slower, so busy airspace (several hundred frames/s) could cost an estimated 10–30% of one core. Measure again with the antenna outdoors, where traffic is received.
- Fix, in `parse_beast`:
  - Skip type 0x31 and 0x32 frames (Mode A/C and short Mode S, never ADS-B) by jumping over them without building a body.
  - For type 0x33, slice the 21 bytes directly when they contain no `0x1A`, and only fall back to the byte-by-byte loop when an escape is present.
- Measure: `top -p $(pgrep -f adsb2gdl90)` on the Pi, before and after.

**C4. The Wi-Fi watchdog polls often**
- `adsb-wifi-watch` ([pi/setup-network.sh](pi/setup-network.sh)) starts `nmcli` every 5 s, and `nmcli` is relatively heavy on a Pi 2.
- Fix: poll every 10 s. The 30 s limit stays.

**C5. Transmit power is only lowered on the Pi's own hotspot**
- The NetworkManager dispatcher in [pi/setup-root.sh](pi/setup-root.sh) sets 10 dBm only for `adsb-hotspot`. When the Pi is connected to the iPhone hotspot, it transmits at full power. **Confirmed:** `txpower 20.00 dBm` on the iPhone connection, which is 10× the power of 10 dBm.
- Fix: in the dispatcher, also match `iphone-hotspot` and `iphone-hotspot-curly`. The iPhone is in the same cockpit.

**C6. LEDs, GPU driver and Ethernet**
- Turn the LEDs off (see B3).
- `config.txt` still loads `dtoverlay=vc4-kms-v3d` (GPU and HDMI driver) on a headless Pi. Comment it out in `setup-root.sh` and measure the difference.
- Remove `arm_boost=1`, which only applies to the Pi 4.
- Measure whether `ip link set eth0 down` at boot saves anything on the Pi 2 (its USB/Ethernet chip is always powered). Keep it only if the meter shows a difference.

**C7. Undervoltage**
- **Confirmed again during this check:** `throttled=0x50000` (undervoltage and throttling occurred since boot), and the kernel logged "Undervoltage detected!" at boot.
- That isn't a battery drain, but it throttles the CPU, and the decoder can then drop samples (fewer traffic positions). It can also reset USB devices.
- Fix:
  - Use a short, thick USB cable and a source that delivers 5.1 V / at least 2.5 A.
  - Run `vcgencmd get_throttled` after each flight (`0x0` = clean).
  - Optionally, the bridge logs the throttled bits when they change, read from `/sys/devices/platform/soc/soc:firmware/get_throttled` if that file exists.

---

## D. Before making the repo public

**D1. Location in the test data**
- [tests/test_gps.py](tests/test_gps.py) contains NMEA sentences captured from the real receiver. They pinpoint where it sat to within a couple of metres, probably your home.
- Fix:
  - Build the sentences with the existing `nmea()` helper at a made-up position (for example an airfield).
  - Update the latitude assertion in `test_bridge_with_gps` and the expected values in `test_real_receiver_fix`.

**D2. Your name and home network**
- The README and the default SSID in [pi/setup-network.sh](pi/setup-network.sh) contain your first name (the iPhone hotspot name). The README also names your home Wi-Fi network.
- Fix:
  - Make the SSID a required argument of `setup-network.sh`, with no default.
  - In the README write "your iPhone hotspot" and "home network".

**D3. MAC addresses**
- The ARP sample in [tests/test_unicast.py](tests/test_unicast.py) has MAC addresses that look real; one has an ASUS router prefix.
- Fix: replace them with locally administered addresses such as `02:00:00:00:00:01`.

**D4. Add a `.gitignore`**
Create one containing:
```
__pycache__/
*.pyc
hotspot-wifi.txt
*.local.env
```
Delete the existing `__pycache__/` folders. They include a stale `test_approach` `.pyc` from the removed simulation tests, and `.pyc` files can contain local paths.

**D5. License and disclaimer**
- Add a `LICENSE` file, for example MIT.
- Add a disclaimer at the top of the README: *"Not certified. For situational awareness only; does not replace see-and-avoid or certified equipment."*

**D6. What is fine**
- No passwords or keys are in the repo:
  - The hotspot password is generated on the Pi and stored only there (`hotspot-wifi.txt`, mode 600).
  - The iPhone hotspot password is typed at a prompt and stored only in NetworkManager.
- The folder is not a git repository yet, so there is no history to clean. Do D1–D4 before the first commit.

---

## E. Suggested order of work

1. **A3, A4, A2:** keep the bridge alive, keep it ticking, and make failures visible.
2. **A5, A6, A8, A9:** only truthful data.
3. **B1–B6, D1–D5:** quick fixes, then publishing.
4. **C1–C5:** battery, measured before and after.
5. **A1, A7:** after you have decided and tested in SkyDemon on the ground.
6. **A0:** next time the antenna is outdoors or in the aircraft.

## F. Verification once the fixes are in

- **Tests:** `python -I -m unittest discover -s tests` passes, including the new tests listed under each item.
- **On the Pi:**
  - `systemctl --user status adsb-gdl90` shows the service active with the watchdog.
  - Unplug the dongle: within 15 s the log says `ADS-B receiver DOWN`, and it recovers after replugging.
  - `sudo date -s '+1 hour'` and then `sudo date -s '-1 hour'` while it runs: the heartbeat stays at 1 Hz, with no burst and no pause.
  - `vcgencmd get_throttled` after a power-bank run.
- **In SkyDemon, on the ground:**
  - Ownship is valid and traffic shows.
  - With the dongle unplugged, check what the pilot actually sees.
  - Check relative traffic altitude against a known aircraft (A1).
- **Battery:** compare the USB power meter reading and the bridge's `top` CPU before and after section C.
