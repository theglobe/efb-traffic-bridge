# Verified hardware and software

This document lists the hardware and software components that the project used in a test. It
records the version or revision of each component and what the test showed. It does not list
components that the project did not use.

A component is verified when the project used it in a test of the system and it worked as the
Remarks column states. The date in the Remarks column is the date of the test.

"Not recorded" means that the person who did the test did not note the value. Do not assume a
value. Add the value when it becomes known.

The values come from the tests of 2026-10-11 and 2026-10-12. The software versions of the
Raspberry Pi (section 4) were read again on 2026-11-23 and had not changed.

Add a row when the project uses a new component. Record the version and the date of the test.

## 1. Hardware of the bridge system

| Component name | Version / revision | Remarks |
|---|---|---|
| Raspberry Pi 2 Model B | Rev 1.1. 1 GB RAM. 32-bit ARM (armv7l). | Host of the decoder and the bridge. It has no battery-backed clock (`specifications.md` section 8). Verified 2026-10-11. |
| RTL-SDR USB receiver | USB ID 0bda:2838 ("RTL2838UHIDIR"), serial 00000001. Tuner: Rafael Micro R820T. | Receives 1090 MHz. The Linux DVB driver modules `dvb_usb_rtl28xxu`, `rtl2832`, `rtl2832_sdr` and `r820t` must stay unloaded. In daylight it gave 6 to 40 ADS-B messages per second and 9 to 16 aircraft (2026-10-11). On 2026-10-12 it received no message in 30 s. See `conformance.md` section 9, item 11. |
| 1090 MHz antenna | Type and cable not recorded. | A fault of the antenna connection is suspected for the reception fault of 2026-10-12. |
| GPS receiver (NMEA 0183) | Make and model not recorded. | Gives ownship position. It sends the sentences `GGA`, `GSA`, `GSV` and `RMC` at 4800 baud. It reports the year 2007 (GPS week roll-over). Fix with 4 to 10 satellites and HDOP 0.8 to 4.1 on 2026-10-11. No fix inside the building on 2026-10-12. On 2026-11-23 the receiver was outdoors on a USB extension cord (type and length not recorded): 3D fix with 4 satellites and HDOP 5.4. Later 10 satellites, HDOP 0.9, VDOP 1.7: the altitude was 79 m to 93 m above MSL for 4 min, at a place about 35 m above MSL (estimate of the project owner). The error was 44 m to 58 m and did not decrease. The cause is not known. |
| GPS receiver Garmin GLO 2 | Firmware not recorded. | GPS and GLONASS receiver. Garmin documents NMEA over Bluetooth only. On USB the Pi detects it as USB ID 091e:0003 with no product name, and Linux attaches the driver `garmin_gps` (`/dev/ttyUSB0`). With the GLO 2 switched on, the USB port sent no data in 10 s, and it did not answer the Garmin USB commands Start Session, Product Request and Start PVT (2026-11-30). The USB port is therefore used for power only. Over Bluetooth (2026-11-30): name "Garmin GLO 2 #23456", address `0C:7E:24:12:34:56`, serial port profile on channel 1, pairing without a PIN. It sends `GPRMC`, `GPGGA` and `GPVTG` at 10 Hz, `GPGSA` at 1 Hz, `GPGSV`, and `PGRMT`. The date in `RMC` is correct. Indoors behind metallized windows: fix with 6 to 8 satellites, HDOP 1.0 to 1.4. In 60 s, 592 `RMC` and 592 `GGA`, all valid, no checksum error (`../README.md` section 3.7.1). |
| USB Bluetooth adapter | CSR, USB ID 0a12:0001, HCI version 3 (Bluetooth 2.0), revision 0c5c. | Linux driver `btusb`. Raspberry Pi OS blocks it at the first start (rfkill). `../pi/setup-bluetooth.sh` removes the block. Connects the GLO 2 (2026-11-30). Since 2026-12-01 it uses the USB port of the old GPS. The GLO 2 has its own power source, not from the Pi (project owner). |
| USB serial adapter | Prolific PL2303, USB ID 067b:2303. | Connects the GPS receiver. Linux driver `pl2303`. Device `/dev/ttyUSB0`. The stable name is `/dev/serial/by-id/usb-Prolific_Technology_Inc._USB-Serial_Controller-if00-port0`. Verified 2026-10-11. |
| USB Wi-Fi adapter | D-Link DWA-121 (chip Realtek RTL8188CUS), USB ID 2001:3308. | Linux driver `rtl8192cu`. 2.4 GHz only. It supports access-point mode, which gives the hotspot `ADSB-GDL90`. A test to a PC client received 14 998 of 15 000 packets in 25 min (2026-10-11). On the home network the connection was lost several times for some seconds during the update of 2026-11-23. |
| Power supply (wall) | Samsung charger with two output voltages. 5 V, 2 A (model not recorded). | The project owner measured 0.65 A at about 5 V (about 3.3 W) with the receiver, the GPS and the Wi-Fi adapter connected (2026-10-11). The Pi recorded undervoltage at each start with this supply (`throttled=0x50000`), also on 2026-11-28. Replaced on 2026-11-28. |
| Power supply (wall, second) | 5 V, 2.3 A (make and model not recorded). | First start on 2026-11-28: undervoltage (`0x50000`), and the Wi-Fi radio hung in hotspot mode (`conformance.md` section 8). After a reboot, without the GPS (its USB port was used for a keyboard): no undervoltage (`0x0`). When the GPS was plugged in while the Pi ran: undervoltage for 5 s, then normal. With all devices connected: GPS fix, 11 aircraft, SkyDemon connected with traffic (2026-11-28). |
| Power bank | Make, model and capacity not recorded. | A walk of 30 min (2026-10-11): the Raspberry Pi showed continuous undervoltage warnings. No USB device was lost. See `conformance.md` section 9, item 12. |

## 2. Hardware of the operator

| Component name | Version / revision | Remarks |
|---|---|---|
| iPad | Model and iOS version not recorded. | Runs SkyDemon. It joined the hotspot of the Raspberry Pi and the iPhone hotspot. It uses a random Wi-Fi address. It has no GPS (project owner, 2026-11-23). Without the device option "GDL90 Compatible Device", SkyDemon uses the location service of the iPad and shows "This model of iPad does not have a GPS receiver" (2026-11-23). |
| iPhone | Model and iOS version not recorded. | Personal Hotspot with "Maximise Compatibility" on. It used 2.4 GHz channel 2 and subnet `172.20.10.0/28` (2026-10-12). |

## 3. Hardware of development and test

| Component name | Version / revision | Remarks |
|---|---|---|
| PC | Windows 10 Home, build 10.0.19045. | Development, unit tests and the first receiver tests. Its Wi-Fi adapter is an Intel Dual Band Wireless-AC 7260. |
| USB Wi-Fi adapter (test) | Realtek RTL8188SU, 802.11n, USB 2.0. | Test client of the PC on the hotspot of the Raspberry Pi and on the iPhone hotspot. 2.4 GHz only. Verified 2026-10-11 and 2026-10-12. |
| USB power meter | Make and model not recorded. | Owned by the project owner. Used for the measurement of the power supply (section 1). |

## 4. Software on the Raspberry Pi

| Component name | Version / revision | Remarks |
|---|---|---|
| Raspberry Pi OS | Raspbian GNU/Linux 13 (trixie). Kernel 6.18.50+rpt-rpi-v7. | Verified 2026-10-11. |
| Python | 3.13.5 | Runs the bridge. The bridge uses only the standard library. Verified 2026-10-11. |
| dump1090-mutability | 1.15~20180310.4a16df3+dfsg-8.1+b2 (Debian package). | ADS-B decoder. It runs as a user service with the options `--gain -10 --fix --net --net-bind-address 127.0.0.1 --net-bo-port 30005 --net-http-port 0 --quiet`. It gives Beast output on `127.0.0.1:30005`. The service of the package is disabled. Verified 2026-10-11. |
| librtlsdr0 and rtl-sdr | 2.0.2-2 (Debian packages). | Library and tools of the RTL-SDR. The tool `rtl_test` found the receiver and the R820T tuner. Verified 2026-10-11. |
| readsb | 3.14.1630+git20240609.adc080d-1+b1 (Debian package). | **Not used.** The setup script found no reference to `librtlsdr` in the program, so the build has no RTL-SDR support. The package is installed and its service is disabled. |
| NetworkManager | 1.52.1-1+rpt4 | Manages the Wi-Fi networks. The hotspot profile uses WPA2 with AES (CCMP) only. The default mixed WPA/WPA2 mode was refused by iOS (`specifications.md` section 4). Verified 2026-10-11. |
| dnsmasq-base | 2.91-1+deb13u2 | Gives the DHCP service of the hotspot, through NetworkManager. Verified 2026-10-11. |
| raspberrypi-sys-mods | 1:20260914 | Installs `/etc/sudoers.d/010_global-tty` (`Defaults timestamp_type=global`). With it, one sudo password unlocks sudo for 15 min in all sessions of the user. The file `/etc/sudoers.d/020_tty-timestamp` from `../pi/setup-sudo.sh` overrides this with `timestamp_type=tty`. Verified 2026-11-28: after a password in one session, sudo in a second session asked for the password. |
| iw | 6.9-1 | Shows the radio data of the hotspot clients (`/usr/sbin/iw`). Verified 2026-10-11. |

## 5. Software on the PC and the iPad

| Component name | Version / revision | Remarks |
|---|---|---|
| Python | 3.11.9 | Runs the unit tests and the bridge on the PC. Verified 2026-10-11. |
| RTL1090 | Build 103 (jetvision.de, window title "RTL1090 BETA 2"). | ADS-B decoder for Windows. It gives Beast output on TCP port 31001. Used in the first tests with the RTL-SDR on the PC (2026-10-11). |
| WinUSB driver (Zadig) | Version not recorded. | Gives RTL1090 access to the RTL-SDR on Windows. The program Zadig is in the RTL1090 folder. |
| SkyDemon (iPad) | Version not recorded. | Receives GDL90 on UDP port 4000 with the device option "GDL90 Compatible Device". It showed device, GPS position and traffic with the Raspberry Pi hotspot (2026-10-11). It showed device and GPS fix with the iPhone hotspot (2026-10-12). |
| SkyDemon Plan (Windows) | Version not recorded. | Listened on UDP port 4000 on the PC. It showed "Seeking GPS satellites" when the stream had no ownship report (2026-10-11). |
