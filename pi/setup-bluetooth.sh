#!/bin/bash
# Connect a Bluetooth NMEA GPS (Garmin GLO 2) to the bridge (root):
#   sudo bash setup-bluetooth.sh [GPS-ADDRESS]
#
# Before you start:
#   - Connect the USB Bluetooth adapter to the Pi.
#   - Remove the GLO 2 from the iPad (Settings > Bluetooth > GLO 2 > Forget This Device).
#     The GLO 2 connects to one device at a time.
#   - Switch on the GLO 2. Its Bluetooth light must flash (pairing mode).
#
# What it does (idempotent, safe to run again):
#   1. finds the GLO 2 (or uses the given address), pairs with it and trusts it
#   2. finds the serial port channel of the GLO 2
#   3. installs the service adsb-rfcomm, which makes /dev/rfcomm0 at each start
#
# The Bluetooth link is made when the bridge opens /dev/rfcomm0, and it closes when the bridge
# closes the device. When the link is lost, the bridge opens the device again after 2 s. Thus
# the GPS connects again by itself after it was switched off and on.
#
# Then set the GPS of the bridge in ~/.config/adsb-gdl90/env:  --gps /dev/rfcomm0
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }

GPS_ADDRESS=${1:-}
SCAN_SECONDS=30
DEVICE_NUMBER=0      # /dev/rfcomm0

say() { printf '\n== %s\n' "$*"; }

say "Bluetooth adapter"
if [ ! -d /sys/class/bluetooth/hci0 ]; then
    echo "No Bluetooth adapter found. Connect the USB Bluetooth adapter and try again." >&2
    exit 1
fi
# Raspberry Pi OS blocks Bluetooth radios by default (rfkill). systemd-rfkill keeps the new
# state over a restart.
for RFKILL_ENTRY in /sys/class/rfkill/rfkill*; do
    if [ "$(cat "$RFKILL_ENTRY/type")" = bluetooth ]; then
        echo 0 > "$RFKILL_ENTRY/soft"
    fi
done
systemctl enable --now bluetooth.service
sleep 2
bluetoothctl power on

# Always search: BlueZ forgets a device that it found about 30 s after the search ends, and
# it can pair only with a known device. The adapter does not always read the name of the GLO 2,
# so give the address if the name is not found. The number in the name is the end of the
# address: "Garmin GLO 2 #23456" has the address 0C:7E:24:12:34:56.
if ! bluetoothctl info "${GPS_ADDRESS:-none}" 2>/dev/null | grep -q "Paired: yes"; then
    say "Search for the GLO 2 ($SCAN_SECONDS s)"
    bluetoothctl --timeout "$SCAN_SECONDS" scan on >/dev/null || true
    bluetoothctl devices
    if [ -z "$GPS_ADDRESS" ]; then
        GPS_ADDRESS=$(bluetoothctl devices | awk 'toupper($0) ~ /GLO/ { print $2; exit }')
    fi
    if [ -z "$GPS_ADDRESS" ] || ! bluetoothctl devices | grep -qi "$GPS_ADDRESS"; then
        echo "The GLO 2 was not found. Make sure that it is on and that its Bluetooth light" >&2
        echo "flashes. If the list above shows it with no name, give its address:" >&2
        echo "  sudo bash $0 AA:BB:CC:DD:EE:FF" >&2
        exit 1
    fi
fi
echo "GPS address: $GPS_ADDRESS"

say "Pair and trust"
if ! bluetoothctl info "$GPS_ADDRESS" | grep -q "Paired: yes"; then
    bluetoothctl --agent NoInputNoOutput --timeout 30 pair "$GPS_ADDRESS" || true
fi
bluetoothctl trust "$GPS_ADDRESS" >/dev/null
if ! bluetoothctl info "$GPS_ADDRESS" | grep -q "Paired: yes"; then
    echo "Pairing failed. Put the GLO 2 in pairing mode and try again." >&2
    exit 1
fi
bluetoothctl info "$GPS_ADDRESS" | grep -E "Name|Paired|Trusted"

say "Serial port channel"
CHANNEL=$(sdptool browse "$GPS_ADDRESS" 2>/dev/null \
    | awk '/Serial Port/ { found = 1 } found && /Channel:/ { print $2; exit }')
if [ -z "$CHANNEL" ]; then
    CHANNEL=1
    echo "The GLO 2 did not report a serial port channel. Channel 1 is used."
fi
echo "Channel: $CHANNEL"

say "Service adsb-rfcomm (/dev/rfcomm$DEVICE_NUMBER)"
cat > /etc/systemd/system/adsb-rfcomm.service <<EOF
[Unit]
Description=Serial device /dev/rfcomm$DEVICE_NUMBER for the Bluetooth GPS $GPS_ADDRESS
After=bluetooth.service
Wants=bluetooth.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStartPre=-/usr/bin/rfcomm release $DEVICE_NUMBER
ExecStart=/usr/bin/rfcomm bind $DEVICE_NUMBER $GPS_ADDRESS $CHANNEL
ExecStop=/usr/bin/rfcomm release $DEVICE_NUMBER

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable adsb-rfcomm.service
systemctl restart adsb-rfcomm.service
rfcomm show "$DEVICE_NUMBER"

say "Test: read the GPS for 5 s"
timeout 5 head -c 400 "/dev/rfcomm$DEVICE_NUMBER" || true
echo
say "Done"
echo "Set the GPS in ~/.config/adsb-gdl90/env:  --gps /dev/rfcomm$DEVICE_NUMBER"
echo "Then:  systemctl --user restart adsb-gdl90"
