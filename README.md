# EFB Traffic Bridge

This system receives ADS-B traffic on 1090 MHz and sends it as GDL90 data. Navigation apps, such as SkyDemon, show the traffic on a tablet.

> **WARNING**
> This system is not certified. Do not use it as the only source of navigation or traffic information.

## 1. System description

### 1.1 Data flow

```
Antenna -> RTL-SDR dongle -> Decoder -> Bridge -> UDP port 4000 -> Navigation app
                                          ^
                              NMEA GPS ---+
```

| Item | Function |
|---|---|
| RTL-SDR dongle | Receives the 1090 MHz radio signal. |
| Decoder | Converts the signal to Mode S frames. It is `RTL1090` on Windows and `dump1090-mutability` on the Raspberry Pi. |
| Bridge (`adsb2gdl90.py`) | Decodes the ADS-B frames and sends GDL90 messages. |
| GPS | Gives the position of your own aircraft (ownship). It is optional on Windows. It is necessary on the Raspberry Pi. |

### 1.2 Rules of operation

The bridge sends only data that it receives:

- It sends a traffic report one time, when it receives a new position. It never repeats an old report.
- It never calculates, estimates or simulates a position.
- It sends an ownship report one time for each new GPS position. Without a GPS fix, the ownship report is marked invalid.
- It sends a heartbeat message each second. The GDL90 protocol requires this message.
- It decodes only ADS-B messages (DF17, and DF18 from non-transponder devices) that have a correct CRC.

### 1.3 Files

| File | Function |
|---|---|
| `adsb2gdl90.py` | The bridge. It needs Python 3 and no other software. |
| `gdl90monitor.py` | Debug tool. It prints all GDL90 messages that it receives (section 2.4). |
| `traffic_test.py`, `altitude_test.py`, `internet_traffic_test.py` | Test senders. They send test ownship and traffic data to an app. |
| `start.bat` | Starts `RTL1090` and the bridge on Windows. |
| `tests/` | Automatic tests. |
| `pi/` | Scripts and service files for the Raspberry Pi. |
| `docs/specifications.md` | Facts about the external systems, with sources and verification status. |
| `docs/conformance.md` | How the bridge conforms to these systems. Test evidence and open deviations. |
| `docs/components.md` | Hardware and software that the project used in tests. |

## 2. Use on Windows

### 2.1 Start

1. Connect the RTL-SDR dongle and the antenna.
2. Start `RTL1090` and turn on its receiver.
3. Run `start.bat`, or run `python -I adsb2gdl90.py`.

The bridge sends GDL90 data to UDP port 4000 on all network adapters.

### 2.2 Options

| Option | Function |
|---|---|
| `--source HOST:PORT` | Address of the decoder. Default: `127.0.0.1:31001`. For `dump1090`, use `127.0.0.1:30005`. |
| `--format beast\|avr\|auto` | Data format of the decoder. Default: `auto`. |
| `--port PORT` | UDP port for GDL90. Default: `4000`. |
| `--target IP[:PORT]` | Sends the data also to one device. You can use this option more than one time. |
| `--no-broadcast` | Sends no broadcast. The data goes only to the `--target` addresses and to the devices found with `--unicast-subnet`. |
| `--unicast-subnet CIDR` | Sends the data also to each device in this network. The bridge finds the devices in the ARP table. Linux only. You can use this option more than one time. |
| `--dhcp-leases FILE` | dnsmasq lease file of the own hotspot. Each device with a lease gets the data, also while it sleeps. Linux only. |
| `--lat` and `--lon` | Position of the receiver. The bridge uses it to decode the first positions faster. |
| `--gps DEVICE` | NMEA GPS for the ownship position. Example: `/dev/ttyUSB0`. Linux only. |
| `--gps-baud RATE` | Data rate of the serial GPS. Default: `4800`. |
| `--airborne-speed KT` | Ground speed from which the ownship is airborne. Default: `30`. |
| `--gps-as-pressure-altitude` | **For ground tests only.** Sends the GPS altitude above MSL as the ownship pressure altitude. The relative altitudes of traffic are then wrong by about 27 ft per hPa of QNH difference from 1013.25 hPa. Remove this option before flight. |
| `--callsign TEXT` | Callsign of the ownship. |
| `--ownship-icao HEX` | ICAO address of the ownship. Default: `F00000`. |
| `--hide HEX` | Does not send the traffic of this ICAO address. Use it to hide your own transponder. You can use this option more than one time. |
| `--verbose` | Prints each ADS-B frame that the bridge receives. |

### 2.3 Tests

Run this command in the project folder. All tests must pass.

```
python -I -m unittest discover -s tests
```

### 2.4 GDL90 monitor

The monitor `gdl90monitor.py` receives GDL90 on a UDP port and prints each message with all its fields. It does not use the code of the bridge. Thus it also shows encoding errors of the bridge. A frame with a wrong CRC shows as `CRC ERROR`.

```
python -I gdl90monitor.py
```

| Option | Function |
|---|---|
| `--port PORT` | UDP port. Default: `4000`. |
| `--only TYPES` | Prints only these message types. Example: `--only traffic`. |
| `--exclude TYPES` | Does not print these message types. Example: `--exclude heartbeat,foreflight`. |
| `--raw` | Prints also each message in hexadecimal. |
| `--summary SECONDS` | Prints the rate and the longest gap of each message type at this interval. |
| `--quiet` | Does not print the messages. Use it with `--summary` or `--pi-power`. |
| `--pi-power SSH_HOST` | Reads also the power state of the Pi over SSH (`vcgencmd get_throttled`). The SSH key must work without a password. |
| `--pi-power-interval SECONDS` | Interval of the power state reading. Default: `10`. |

For `TYPES`, write a list with commas. Use the names `heartbeat`, `ownship`, `geoalt`, `traffic`, `foreflight` and `uplink`, or the message IDs. The summary always counts all messages.

The monitor receives unicast messages only when the bridge sends them to this computer. On the Pi hotspot, the computer must have an address `10.42.0.x` and accept incoming UDP on port 4000. On Windows, set the network profile to Private: the firewall blocks incoming UDP on a Public network.

## 3. Use on the Raspberry Pi

### 3.1 Hardware

- Raspberry Pi 2 Model B with Raspberry Pi OS
- RTL-SDR dongle with a 1090 MHz antenna
- USB Wi-Fi adapter that supports access point mode
- NMEA GPS: Bluetooth (Garmin GLO 2, section 3.7.1) or USB (4800 baud)
- Power supply: 5 V, minimum 2.4 A, with a short and thick USB cable

The verified components are in `docs/components.md`.

> **CAUTION**
> A weak power supply causes undervoltage. The system can then fail without warning. Run `vcgencmd get_throttled`. The result `0x0` is correct.

### 3.2 Services

Two user services start at power-on.

| Service | Function |
|---|---|
| `adsb-decoder` | Runs `dump1090-mutability`. It gives Beast data on `127.0.0.1:30005`. |
| `adsb-gdl90` | Runs the bridge. It reads the decoder and the GPS and sends GDL90 data. |

The settings are in `~/.config/adsb-gdl90/env` (example: `pi/adsb-gdl90.env`).

### 3.3 Installation

You need the SSH alias `raspberry` and the sudo password of the Pi user.

1. On the PC, run `bash pi/deploy.sh`. This command copies the files to the Pi.
2. On the Pi, run `sudo bash ~/adsb-gdl90/setup-root.sh`. This script installs the packages, sets the USB rules and makes the Pi hotspot.
3. On the PC, run `bash pi/deploy.sh` again. This command starts the services.
4. On the Pi, run `sudo bash ~/adsb-gdl90/setup-mobile.sh`. This script makes the start faster and installs the Wi-Fi fallback.
5. On the Pi, run `sudo bash ~/adsb-gdl90/setup-network.sh "HOTSPOT NAME"`. The script asks for the password of the phone hotspot.
6. Restart the Pi.

### 3.4 Scripts

| Script | Function |
|---|---|
| `pi/deploy.sh` | Copies the files from the PC to the Pi and restarts the services. |
| `pi/setup-root.sh` | One-time installation that needs root. |
| `pi/setup-mobile.sh` | Faster start and Wi-Fi fallback. |
| `pi/setup-network.sh` | Stores the phone hotspot. |
| `pi/setup-leases.sh` | Copies the DHCP leases of the Pi hotspot to `/run/adsb-gdl90/dhcp.leases` at each change. `pi/setup-root.sh` runs it. |
| `pi/setup-bluetooth.sh` | Pairs a Bluetooth GPS and makes `/dev/rfcomm0` at each start. |
| `pi/setup-clock.sh` | Stops the setting of the clock from the network, so that the clock does not jump while the bridge runs. `pi/setup-root.sh` runs it. |
| `pi/setup-sudo.sh` | Makes sudo ask for the password in each terminal. `pi/setup-root.sh` runs it. |
| `pi/run-decoder.sh` | Starts the decoder. The service `adsb-decoder` uses it. |
| `pi/fix-hotspot.sh` | Sets the Pi hotspot to WPA2. The option `--new-password` makes a new password. |
| `pi/test-hotspot.sh` | Tests the Pi hotspot for a set time. The Pi then returns to the normal network. |
| `pi/leds-on.sh` | Turns the status LEDs on. |
| `pi/lock.sh` and `pi/unlock.sh` | Turns the read-only root file system on and off. A restart is necessary after each script. |

### 3.5 Network selection

The Pi selects a network one time, at power-on. The order of priority is:

1. The phone hotspot.
2. The home network.
3. The Pi hotspot `ADSB-GDL90`. The Pi address is `10.42.0.1`. The password is in `~/adsb-gdl90/hotspot-wifi.txt` on the Pi.

If no known network connects in about 25 seconds (75 seconds while a connection is in progress), the Pi starts its hotspot. After that, the Pi does not change the network. Results:

- If the phone hotspot stops, the Pi tries to connect to the phone again. It does not start its own hotspot.
- If the Wi-Fi radio of the Pi stops, the Pi does not recover it. Switch the power of the Pi off and on, on the ground only.

The scripts set the Wi-Fi band to 2.4 GHz (`band bg`). This is a choice for maximum compatibility: all Wi-Fi adapters and devices support 2.4 GHz. The phone hotspot must therefore use 2.4 GHz.

### 3.5.1 Data transmission

The services send GDL90 data as unicast only, to each device in the three networks (`--no-broadcast --unicast-subnet`). Each device gets each message once. The reasons are in `docs/conformance.md` section 6.

A new device receives data after the bridge finds it:

- Pi hotspot: within 5 s after the device gets its address from the Pi. The device then gets the data also while it sleeps.
- Phone hotspot: within 5 s.
- Home network: within 1 minute, if the device answers.

The bridge keeps a found device while the Wi-Fi of the Pi is down. A device that is not seen for 10 minutes while the network is connected is removed.

### 3.6 Procedure for flight use

1. Turn on the phone hotspot.
2. Connect the tablet to the phone hotspot.
3. Make sure that the antenna and the GPS have a clear view of the sky.
4. Connect the power to the Pi.
5. Wait 90 seconds.
6. In the navigation app, select the GDL90 device.
7. Make sure that the app shows a GPS fix.

> **NOTE**
> Start the Pi after the phone hotspot. If the Pi starts first, it selects a different network. To correct this, restart the Pi.

### 3.7 GPS

The bridge sends the GPS position as the ownship position.

- The ownship pressure altitude is "not available", because the system has no barometric sensor. The bridge sends the GPS altitude (height above the WGS-84 ellipsoid) in the ownship geometric altitude message only.
- The bridge does not send the vertical speed. The GPS does not give this value.
- The bridge takes the accuracy category from the HDOP value. Without HDOP, it sends "unknown".
- The bridge uses only the time of day of the GPS, not the date.

### 3.7.1 Bluetooth GPS (Garmin GLO 2)

The GLO 2 sends NMEA over Bluetooth only. A USB Bluetooth adapter is necessary on the Raspberry Pi 2. The GLO 2 connects to one device at a time.

1. Connect the USB Bluetooth adapter to the Pi.
2. Switch on the GLO 2.
3. On the Pi, run `sudo bash ~/adsb-gdl90/setup-bluetooth.sh GPS-ADDRESS`. The number in the name of the GLO 2 is the end of its address: "Garmin GLO 2 #23456" has the address `0C:7E:24:12:34:56`.
4. In `~/.config/adsb-gdl90/env`, set `--gps /dev/rfcomm0`. Then run `systemctl --user restart adsb-gdl90`.

If the link is lost, the bridge opens `/dev/rfcomm0` again after 2 s. The GLO 2 sends 10 positions per second, so the bridge sends about 10 ownship reports per second.

### 3.8 Clock

The Pi has no battery clock. The log times come from the GPS when the GPS has a fix.

### 3.9 Maintenance commands

Run these commands on the Pi.

| Command | Function |
|---|---|
| `systemctl --user status adsb-decoder adsb-gdl90` | Shows the state of the services. |
| `journalctl _SYSTEMD_USER_UNIT=adsb-gdl90.service -n 20` | Shows the last 20 log lines of the bridge. |
| `nano ~/.config/adsb-gdl90/env` | Changes the settings (gain, bridge arguments). |
| `systemctl --user restart adsb-decoder adsb-gdl90` | Restarts the services. Do this after a change of the settings. |
| `vcgencmd get_throttled` | Shows the power state. `0x0` is correct. |

The log of the bridge shows one line each 5 seconds: the decoder state, the message rate, the number of aircraft, the GPS state and the number of Wi-Fi clients.

## 4. Fault isolation

| Symptom | Possible cause | Action |
|---|---|---|
| The app shows "waiting for device". | The tablet and the Pi are on different networks. | Start the phone hotspot first. Restart the Pi. |
| The app shows "Seeking GPS satellites". | The GPS has no fix, or the bridge does not read the GPS. | Move the GPS to a clear view of the sky. The log must show `GPS n sats`. |
| The log shows `0 ADS-B msg/s` and no aircraft. | The antenna is not connected. | Connect the antenna to the dongle. |
| The log shows `GPS fix LOST`. | The GPS has no view of the sky, or a bad connection. | Move the GPS. Examine the connection. |
| `vcgencmd get_throttled` does not show `0x0`. | Undervoltage. | Use a power supply with minimum 2.4 A and a short, thick cable. |
| All aircraft disappear at the same time. | The services restarted, or the decoder stopped. | Look at the log and at `systemctl --user status`. |
| The Pi cannot be reached by SSH. | The Pi is on a different network or has no power. | Connect to the Pi hotspot `ADSB-GDL90`. |

## 5. Limits

- The Pi selects the network only at power-on (section 3.5).
- The root file system of the Pi is writable by default. A power cut can damage the memory card. To prevent this, turn on the read-only mode with `pi/lock.sh`. In this mode, the Pi does not keep changes after a restart.
- The bridge shows only aircraft that send ADS-B.
