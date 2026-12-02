#!/bin/bash
# Lock the hotspot to WPA2-AES (what iPhones/iPads accept) and (re)apply its password (root):
#   sudo bash fix-hotspot.sh                  keep the password in ~/adsb-gdl90/hotspot-wifi.txt
#   sudo bash fix-hotspot.sh --new-password   make a new easy one (12 lowercase letters)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0 [--new-password]"; exit 1; }
USER_NAME=${SUDO_USER:-user}
FILE=$(getent passwd "$USER_NAME" | cut -d: -f6)/adsb-gdl90/hotspot-wifi.txt
SSID=$(nmcli -g 802-11-wireless.ssid connection show adsb-hotspot)
if [ "${1:-}" = "--new-password" ]; then
    PASS=$(python3 -c 'import secrets;a="abcdefghjkmnpqrstuvwxyz";print("".join(secrets.choice(a) for _ in range(12)))')
    install -m 600 -o "$USER_NAME" -g "$USER_NAME" /dev/null "$FILE"
    printf 'SSID: %s\nPassword: %s\nPi address on the hotspot: 10.42.0.1\n' "$SSID" "$PASS" > "$FILE"
else
    PASS=$(sed -n 's/^Password: //p' "$FILE")
fi
[ -n "$PASS" ] || { echo "No password found in $FILE"; exit 1; }
nmcli connection modify adsb-hotspot \
    802-11-wireless-security.key-mgmt wpa-psk \
    802-11-wireless-security.proto rsn \
    802-11-wireless-security.pairwise ccmp \
    802-11-wireless-security.group ccmp \
    802-11-wireless-security.psk "$PASS"
echo "proto/pairwise/group: $(nmcli -g 802-11-wireless-security.proto,802-11-wireless-security.pairwise,802-11-wireless-security.group connection show adsb-hotspot | tr '\n' ' ')"
[ "$(nmcli -s -g 802-11-wireless-security.psk connection show adsb-hotspot)" = "$PASS" ] \
    && echo "Password in the profile matches the file ($FILE)" || echo "WARNING: password mismatch"
