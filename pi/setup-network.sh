#!/bin/bash
# Network setup for use on the move (root):   sudo bash setup-network.sh ["iPhone hotspot name"]
#
#  1. Remembers an iPhone Personal Hotspot as a Wi-Fi network (asks for its password, which is not
#     echoed and never written anywhere but the NetworkManager profile). The Pi prefers it over the
#     home network, so the Pi and the iPad join the same network, the iPad keeps its internet and the
#     GDL90 stream reaches it there. The iPhone must have "Maximise Compatibility" on (2.4 GHz).
#  2. Removes the Wi-Fi watchdog of earlier versions (adsb-wifi-watch). Decision of the project
#     owner, 2026-11-29: nothing changes the network while the Pi operates, so a connected iPad is
#     never disconnected by the Pi.
#
# Order of preference at boot: iPhone hotspot, home network, own hotspot.
# The network is chosen once at boot (adsb-wifi-fallback, setup-mobile.sh), not while running.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0 \"hotspot name\""; exit 1; }

APOS=$(printf '\047')               # '  straight apostrophe
CURLY=$(printf '\342\200\231')      # ’  typographic apostrophe (UTF-8, what iOS puts in its names)
SSID=${1:-}
[ -n "$SSID" ] || { echo "Give the name of the iPhone hotspot:  sudo bash $0 \"hotspot name\""; exit 1; }
# create both spellings; only the one that matches the real name can connect
SSID_ASCII=${SSID//"$CURLY"/"$APOS"}
SSID_CURLY=${SSID//"$APOS"/"$CURLY"}

read -rsp "Wi-Fi password for the iPhone hotspot '$SSID': " PW
echo
[ -n "$PW" ] || { echo "No password given"; exit 1; }

add_profile() {   # name ssid
    local name=$1 ssid=$2
    nmcli connection delete "$name" >/dev/null 2>&1 || true
    nmcli connection add type wifi con-name "$name" ssid "$ssid" \
        802-11-wireless.band bg \
        wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW" \
        connection.autoconnect yes connection.autoconnect-priority 10 >/dev/null
    echo "Profile $name created for SSID '$ssid'"
}
add_profile iphone-hotspot "$SSID_ASCII"
if [ "$SSID_CURLY" != "$SSID_ASCII" ]; then
    add_profile iphone-hotspot-curly "$SSID_CURLY"
fi
unset PW

echo "== remove the Wi-Fi watchdog of earlier versions"
systemctl disable --now adsb-wifi-watch.service >/dev/null 2>&1 || true
rm -f /etc/systemd/system/adsb-wifi-watch.service /usr/local/sbin/adsb-wifi-watch
rm -rf /var/lib/adsb-gdl90
systemctl daemon-reload

echo
echo "Done. Known Wi-Fi profiles (priority):"
nmcli -t -f NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show | grep wireless
echo "Turn on the iPhone hotspot (Maximise Compatibility) and reboot the Pi to use it."
