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

The bridge sends only data that it receives. It follows these rules:

- It sends a traffic report one time, when it receives a new position.
- It never repeats an old report.
- It never calculates, estimates or simulates a position.
- It sends an ownship report one time for each new GPS position.
- It sends a heartbeat message each second. The GDL90 protocol requires this message.
- When the GPS has no fix, it sends an ownship report that is marked invalid.
- It decodes only ADS-B messages (DF17, and DF18 from non-transponder devices) that have a correct CRC.

### 1.3 Files

| File | Function |
|---|---|
| `adsb2gdl90.py` | The bridge. It needs Python 3 and no other software. |
| `start.bat` | Starts `RTL1090` and the bridge on Windows. |
| `gdl90monitor.py` | Debug tool. It prints all GDL90 messages that it receives (see 2.4). |
| `tests/` | Automatic tests. |
| `pi/` | Scripts and service files for the Raspberry Pi. |
| `docs/specifications.md` | Facts about the external systems (GDL90, ForeFlight extension, SkyDemon, iOS, Wi-Fi, ADS-B, NMEA), with sources and verification status. |
| `docs/conformance.md` | How the bridge conforms to these systems: field contents, rates, evidence, open deviations. |

## 2. Use on Windows

### 2.1 Start

1. Connect the RTL-SDR dongle and the antenna.
2. Start `RTL1090`. Make sure that it shows `STOP` at the top right. This text shows that the receiver is on.
3. Double-click `start.bat`. You can also run `python -I adsb2gdl90.py`.

The bridge sends GDL90 data to UDP port 4000 on all network adapters. Apps on the same computer or the same network receive the data.

### 2.2 Options

| Option | Function |
|---|---|
| `--source HOST:PORT` | Address of the decoder. Default: `127.0.0.1:31001`. For `dump1090`, use `127.0.0.1:30005`. |
| `--format beast\|avr\|auto` | Data format of the decoder. Default: `auto`. |
| `--port PORT` | UDP port for GDL90. Default: `4000`. |
| `--target IP[:PORT]` | Sends the data also to one device. You can use this option more than one time. |
| `--no-broadcast` | Sends no broadcast. The data goes only by unicast to the `--target` addresses and to the devices found with `--unicast-subnet`. |
| `--unicast-subnet CIDR` | Sends the data also to each device in this network. The bridge finds the devices in the ARP table. To fill the table, it sends an empty datagram to each address: every 5 s in a network of up to 32 addresses, once per minute in a network of up to 256 addresses. Linux only. You can use this option more than one time. |
| `--dhcp-leases FILE` | dnsmasq lease file of the own hotspot. Each device with a lease in a `--unicast-subnet` network gets the data, also while it sleeps. On the Pi: `/run/adsb-gdl90/dhcp.leases` (made by `pi/setup-leases.sh`). Linux only. |
| `--lat` and `--lon` | Position of the receiver. The bridge uses it as a reference to decode the first positions faster. |
| `--gps DEVICE` | NMEA GPS for the ownship position. Example: `/dev/ttyUSB0`. Linux only. |
| `--gps-baud RATE` | Data rate of the serial GPS. Default: `4800`. |
| `--airborne-speed KT` | Ground speed from which the ownship is airborne. Default: `30`. |
| `--gps-as-pressure-altitude` | **For ground tests only.** Sends the GPS altitude above MSL as the ownship pressure altitude. The relative altitudes of traffic are then wrong by about 27 ft per hPa of QNH difference from 1013.25 hPa. Remove this option before flight. |
| `--callsign TEXT` | Callsign that shows for the ownship. |
| `--ownship-icao HEX` | ICAO address of the ownship. Default: `F00000`. |
| `--hide HEX` | Does not send the traffic of this ICAO address. Use it to hide your own transponder. You can use this option more than one time. |
| `--verbose` | Prints each ADS-B frame that the bridge receives. |

### 2.3 Tests

Run this command in the project folder:

```
python -I -m unittest discover -s tests
```

All tests must pass.

### 2.4 GDL90 monitor

The monitor `gdl90monitor.py` is a debug tool. It receives GDL90 on a UDP port and prints each message with all its fields. It does not use the code of the bridge. Thus it also shows encoding errors of the bridge.

Run this command on a computer in the same network as the bridge:

```
python -I gdl90monitor.py
```

Each line shows the local time, the address of the sender, the message type, the time since the last message of the same type from the same sender, and the decoded fields. A frame with a wrong CRC shows as `CRC ERROR`.

| Option | Function |
|---|---|
| `--port PORT` | UDP port. Default: `4000`. |
| `--only TYPES` | Prints only these message types. Example: `--only traffic`. |
| `--exclude TYPES` | Does not print these message types. Example: `--exclude heartbeat,foreflight`. |
| `--raw` | Prints also each message in hexadecimal. |
| `--summary SECONDS` | Prints the rate and the longest gap of each message type at this interval. |
| `--quiet` | Does not print the messages. Use it with `--summary` or `--pi-power`. |
| `--pi-power SSH_HOST` | Reads also the power state of the Pi over SSH. Example: `--pi-power raspberry`. |
| `--pi-power-interval SECONDS` | Interval of the power state reading. Default: `10`. |

For `TYPES`, write a list with commas. Use the names `heartbeat`, `ownship`, `geoalt`, `traffic`, `foreflight` and `uplink`, or the message IDs (decimal or `0x..`). The filters change only the printed lines. The summary always counts all messages.

> **NOTE**
> The monitor receives broadcast messages. It receives unicast messages only when the bridge sends them to the address of this computer (option `--target`). On Windows, a different program that uses the same port (for example SkyDemon Plan) can prevent the reception of unicast messages.

The monitor listens on all networks of the computer at the same time. At start it shows the addresses of the computer. When it receives no message for 10 seconds, it shows a warning.

**Power state of the Pi.** With `--pi-power`, the monitor runs this command on the Pi over SSH at each interval:

```
vcgencmd get_throttled; dmesg | grep -c 'Undervoltage detected'
```

It shows a `PI-POWER` line at the first reading and at each change. A line shows `UNDERVOLTAGE NOW` or `power OK`, the bits of the `throttled` value, and the number of undervoltage events in the kernel log since boot. The filters and `--quiet` do not hide these lines. The SSH key must work without a password: the monitor does not ask for one. When SSH fails, the monitor shows the error one time, and continues to receive GDL90. Example:

```
python -I gdl90monitor.py --exclude heartbeat,foreflight --pi-power raspberry
```

**Monitor on the Pi hotspot.** To receive the messages when the Pi uses its own hotspot `ADSB-GDL90`:

1. Connect the computer to the Wi-Fi network `ADSB-GDL90`. The password is in the file `~/adsb-gdl90/hotspot-wifi.txt` on the Pi. A second Wi-Fi adapter lets the computer stay on the home network at the same time.
2. Make sure that the computer has an address `10.42.0.x`. The monitor shows its addresses at start. The Pi gives this address by DHCP. If the address is `169.254.x.x`, the Wi-Fi adapter of the computer does not use DHCP. Set the adapter to "Obtain an IP address automatically". This needs administrator rights.
3. On Windows, set the network `ADSB-GDL90` to **Private**: Settings > Network & Internet > Wi-Fi > `ADSB-GDL90` > Network profile > Private. This needs administrator rights.
4. Start the monitor.

> **CAUTION**
> Windows sets a new network to Public. The firewall rule of Windows for Python can block incoming UDP on Public networks. The monitor then receives no message and shows the warning after 10 seconds. Do not turn off the firewall. Set the network to Private (step 3).

## 3. Use on the Raspberry Pi

### 3.1 Hardware

- Raspberry Pi 2 Model B with Raspberry Pi OS
- RTL-SDR dongle with a 1090 MHz antenna
- USB Wi-Fi adapter. This installation uses a D-Link DWA-121. This adapter supports 2.4 GHz only.
- Bluetooth NMEA GPS (Garmin GLO 2) with a USB Bluetooth adapter (section 3.7.1), or a USB NMEA GPS (4800 baud). This installation uses the GLO 2 since 2026-12-01.
- Power supply: 5 V, minimum 2.4 A, with a short and thick USB cable

> **CAUTION**
> A weak power supply or a long thin cable causes undervoltage. The system can then fail without warning. Use this command to check: `vcgencmd get_throttled`. The result `0x0` is correct.

### 3.2 Software on the Pi

Two services start automatically at power-on. They run as user services.

| Service | Function |
|---|---|
| `adsb-decoder` | Runs `dump1090-mutability`. It gives Beast data on `127.0.0.1:30005`. |
| `adsb-gdl90` | Runs the bridge. It reads the decoder and the GPS. It sends GDL90 data. |

### 3.3 Installation

You need the SSH alias `raspberry` and the sudo password of the Pi user. Type the password yourself. Do not give it to other persons or programs.

1. On the PC, run `bash pi/deploy.sh`. This command copies the files to the Pi.
2. On the Pi, run `sudo bash ~/adsb-gdl90/setup-root.sh`. This script installs the packages, sets the USB rules and makes the Pi hotspot.
3. On the PC, run `bash pi/deploy.sh` again. This command starts the services.
4. On the Pi, run `sudo bash ~/adsb-gdl90/setup-mobile.sh`. This script makes the start faster and installs the Wi-Fi fallback.
5. On the Pi, run `sudo bash ~/adsb-gdl90/setup-network.sh "HOTSPOT NAME"`. The script asks for the password of your phone hotspot. Type the password at the prompt.
6. Restart the Pi.

### 3.4 Scripts

| Script | Function |
|---|---|
| `pi/deploy.sh` | Copies the files from the PC to the Pi and restarts the services. |
| `pi/setup-root.sh` | One-time installation that needs root. |
| `pi/setup-mobile.sh` | Faster start and Wi-Fi fallback. |
| `pi/setup-network.sh` | Stores the phone hotspot. Removes the Wi-Fi watchdog of earlier versions. |
| `pi/setup-leases.sh` | Copies the DHCP leases of the Pi hotspot to `/run/adsb-gdl90/dhcp.leases` at each change, so that the bridge can read them. `pi/setup-root.sh` runs it. |
| `pi/setup-bluetooth.sh` | Pairs a Bluetooth GPS (Garmin GLO 2) and makes `/dev/rfcomm0` at each start. |
| `pi/fix-hotspot.sh` | Sets the Pi hotspot to WPA2. Use the option `--new-password` to make a new password. |
| `pi/test-hotspot.sh` | Tests the Pi hotspot for a set time. The Pi then returns to the normal network. |
| `pi/leds-on.sh` | Turns the status LEDs on. |
| `pi/lock.sh` and `pi/unlock.sh` | Turns the read-only root file system on and off. A restart is necessary after each script. |

### 3.5 Network selection

The Pi selects a network at power-on. The order of priority is:

1. The phone hotspot.
2. The home network.
3. The Pi hotspot `ADSB-GDL90`. The Pi address on this network is `10.42.0.1`. The password is in the file `~/adsb-gdl90/hotspot-wifi.txt` on the Pi.

The Pi selects the network one time, at power-on. If no known network connects in about 25 seconds (75 seconds while a connection is in progress), the Pi starts its hotspot. After that, the Pi does not change the network. Thus the Pi never disconnects a connected device.

This has these results:

- If the phone hotspot stops while the Pi operates, the Pi tries to connect to the phone again. It does not start its own hotspot. For flight, the Pi hotspot is the most reliable network, because it does not depend on the phone.
- If the Wi-Fi radio of the Pi stops (this can occur after a voltage dip), the Pi does not recover it. SkyDemon shows "Device connection lost". Switch the power of the Pi off and on. Do this on the ground only.

The installed adapter (D-Link DWA-121) is able to use 2.4 GHz only. With this adapter, set **Maximize Compatibility** in the personal hotspot settings of the phone. A phone hotspot on 5 GHz is not visible to this adapter.

> **NOTE**
> The scripts `pi/setup-root.sh` and `pi/setup-network.sh` set the Wi-Fi band to 2.4 GHz (`band bg`). If you install an adapter that supports 5 GHz, remove this setting in the scripts. Then the setting **Maximize Compatibility** is not necessary.

### 3.5.1 Data transmission

The services send GDL90 data as unicast only, to each device in the three networks (`--no-broadcast --unicast-subnet`). Each device gets each message once. Stratux does the same.

Wi-Fi confirms and repeats unicast frames. It does not confirm or repeat broadcast frames, and iOS apps do not reliably receive broadcast. On 2026-11-30, SkyDemon did not use the ownship with broadcast only, and it did with unicast (`docs/conformance.md` section 9, item 17). Do not send broadcast and unicast together: the two copies of a message can arrive in a different order, and SkyDemon then shows aircraft jump between two positions (item 16).

A new device receives data after the bridge finds it:

- Pi hotspot: when the device gets its address from the Pi (DHCP lease), within 5 s. The device then gets the data also while it sleeps.
- iPhone hotspot: within 5 s.
- Home network: within 1 minute, if the device answers.

The bridge keeps a found device while the Wi-Fi of the Pi is down, for any length of time. When the Wi-Fi comes back, the device gets the data at once. A device that is not seen for 10 minutes while the network is connected is removed.

### 3.6 Procedure for flight use

1. Turn on the phone hotspot. Set **Maximize Compatibility**.
2. Connect the tablet to the phone hotspot.
3. Make sure that the antenna and the GPS have a clear view of the sky.
4. Connect the power to the Pi.
5. Wait 90 seconds.
6. In SkyDemon, select the GDL90 device on UDP.
7. Make sure that SkyDemon shows a GPS fix.

> **NOTE**
> Start the Pi after you turn on the phone hotspot. If the Pi starts first, it selects a different network. The tablet then does not receive data. To correct this, restart the Pi.

Set these items on the iPad:

- Auto-Lock: **Never**. A locked screen stops the app. SkyDemon then shows that the GPS connection is lost.
- Low Power Mode: **Off**.

### 3.7 GPS

SkyDemon shows "Seeking GPS satellites" if the GDL90 device does not give a GPS position. The bridge reads the GPS and sends the position as ownship.

- The GPS service argument is in the file `~/.config/adsb-gdl90/env`.
- The ownship pressure altitude is "not available", because the system has no barometric sensor. The bridge sends the GPS altitude (height above the WGS-84 ellipsoid) in the ownship geometric altitude message only.
- The bridge does not send the vertical speed. The GPS does not give this value.
- The bridge sends the accuracy as a category. It takes the category from the HDOP value. If the HDOP value is not available, it sends the category "unknown".
- Old GPS receivers can have an incorrect date. The bridge uses only the time of day.
- The GPS must be outside or at a window. A GPS inside a building has no fix.

### 3.7.1 Bluetooth GPS (Garmin GLO 2)

The GLO 2 sends NMEA over Bluetooth only. Its USB port supplies power. It does not send data (tested 2026-11-30). The Raspberry Pi 2 has no Bluetooth, so a USB Bluetooth adapter is necessary.

1. Connect the USB Bluetooth adapter to the Pi.
2. On the iPad, remove the GLO 2: Settings > Bluetooth > GLO 2 > **Forget This Device**. The GLO 2 connects to one device at a time. If the iPad also uses it, SkyDemon has two position sources.
3. Switch on the GLO 2. Its Bluetooth light must flash.
4. On the Pi, run `sudo bash ~/adsb-gdl90/setup-bluetooth.sh GPS-ADDRESS`. The number in the name of the GLO 2 is the end of its address: "Garmin GLO 2 #23456" has the address `0C:7E:24:12:34:56`. Without an address, the script searches for a name with "GLO", but the adapter does not always read the name. The script removes the Bluetooth block of Raspberry Pi OS (rfkill), pairs the GLO 2 and installs the service `adsb-rfcomm`, which makes the device `/dev/rfcomm0` at each start.
5. In `~/.config/adsb-gdl90/env`, set `--gps /dev/rfcomm0`. Then run `systemctl --user restart adsb-gdl90`.

The Bluetooth link starts when the bridge opens `/dev/rfcomm0`. If the link is lost, the bridge opens the device again after 2 s. For a long operation, connect the GLO 2 to a USB power source. It does not need to be the Pi: the USB port of the GLO 2 gives power only.

The GLO 2 sends 10 positions per second. The bridge sends one ownship report per position, so it sends about 10 ownship reports per second.

### 3.8 Clock

The Pi has no battery clock. Without a network connection, its clock is incorrect. The bridge writes log times that come from the GPS when the GPS has a fix. Do not use `date` on the Pi as a time reference.

### 3.9 Maintenance commands

Run these commands on the Pi.

| Command | Function |
|---|---|
| `systemctl --user status adsb-decoder adsb-gdl90` | Shows the state of the services. |
| `journalctl _SYSTEMD_USER_UNIT=adsb-gdl90.service -n 20` | Shows the last 20 log lines of the bridge. |
| `nano ~/.config/adsb-gdl90/env` | Changes the settings (gain, bridge arguments). |
| `systemctl --user restart adsb-decoder adsb-gdl90` | Restarts the services. Do this after a change of the settings. |
| `vcgencmd get_throttled` | Shows the power state. `0x0` is correct. |

> **NOTE**
> A restart of the services removes all aircraft from the display. The aircraft come back, one by one, when the bridge receives new positions.

The log of the bridge shows one line each 5 seconds. It shows the decoder state, the message rate, the number of aircraft, the GPS state and the number of Wi-Fi clients.

## 4. Fault isolation

| Symptom | Possible cause | Action |
|---|---|---|
| SkyDemon shows "waiting for device". | The tablet and the Pi are on different networks. | Make sure that both use the same network. Start the phone hotspot first. Restart the Pi. |
| SkyDemon shows "Seeking GPS satellites". | The GPS has no fix, or the bridge does not read the GPS. | Move the GPS to a clear view of the sky. Look at the log: it must show `GPS n sats`. |
| The log shows `0 ADS-B msg/s` and no aircraft. | The antenna is not connected, or it is not the 1090 MHz antenna. | Connect the antenna firmly to the dongle. Compare with a public traffic map to see if aircraft are near. |
| The log shows `GPS fix LOST`. | The GPS has no view of the sky, or the GPS has a bad connection. | Move the GPS. Examine the USB cable. |
| SkyDemon shows "GPS connection lost" after the screen is unlocked. | The iPad stopped the app while the screen was locked. | Set Auto-Lock to **Never**. |
| `vcgencmd get_throttled` does not show `0x0`. | Undervoltage. | Use a power supply with minimum 2.4 A and a short, thick cable. |
| All aircraft disappear at the same time. | The services restarted, or the decoder stopped. | Look at the log and at `systemctl --user status`. |
| The Pi cannot be reached by SSH. | The Pi has a different network or no power. | Connect to the Pi hotspot `ADSB-GDL90`, or look at the phone hotspot for the Pi address. |

## 5. Limits

- The Pi has no battery clock (see 3.8).
- The Pi selects the network only at power-on and after a connection loss (see 3.5).
- The root file system of the Pi is writable by default. A power cut can then cause damage to the memory card. To prevent this, turn on the read-only mode with `pi/lock.sh`. In this mode, the Pi does not keep changes after a restart.
- The bridge shows only aircraft that send ADS-B. Aircraft without ADS-B Out do not show.
- The range depends on the antenna position. Use a position with a clear view.
