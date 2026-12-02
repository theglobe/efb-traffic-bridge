#!/bin/bash
# Turn the Pi status LEDs back on (root):  sudo bash leds-on.sh
# Removes the LED lines setup-root.sh added to config.txt (effective after reboot) and switches the
# LEDs on right away.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }
sed -i '/adsb-gdl90 leds/,+2d' /boot/firmware/config.txt
for led in /sys/class/leds/ACT /sys/class/leds/led0; do
    [ -w "$led/trigger" ] && echo mmc0 > "$led/trigger" && break
done
for led in /sys/class/leds/PWR /sys/class/leds/led1; do
    [ -w "$led/trigger" ] && echo default-on > "$led/trigger" && break
done
echo "LEDs on. config.txt LED lines left: $(grep -c led_trigger /boot/firmware/config.txt || true)"
