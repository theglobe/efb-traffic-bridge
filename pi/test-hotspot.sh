#!/bin/bash
# Safe hotspot test (root):  sudo bash test-hotspot.sh [minutes]
# Disconnects Wi-Fi, lets the boot fallback start the hotspot, keeps it for N minutes (default 10)
# and then reconnects to the normal Wi-Fi by itself. Your SSH session to the Pi will drop.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0 [minutes]"; exit 1; }
MIN=${1:-10}
cat > /usr/local/sbin/adsb-hotspot-test-run <<'SCRIPT'
#!/bin/bash
MIN=$1
DEV=$(nmcli -t -f DEVICE,TYPE device | awk -F: '$2=="wifi"{print $1; exit}')
BACK=$(nmcli -t -f NAME,TYPE connection show | awk -F: '$2=="802-11-wireless" && $1!="adsb-hotspot"{print $1; exit}')
nmcli device disconnect "$DEV"
/usr/local/sbin/adsb-wifi-fallback 25
sleep $((MIN * 60))
nmcli connection down adsb-hotspot
nmcli connection up "$BACK" ifname "$DEV"
SCRIPT
chmod 755 /usr/local/sbin/adsb-hotspot-test-run
systemd-run --unit=adsb-hotspot-test --collect /usr/local/sbin/adsb-hotspot-test-run "$MIN"
echo "Test started. In about 40 s join the Wi-Fi 'ADSB-GDL90' with the iPad and open SkyDemon."
echo "After $MIN minutes the Pi returns to the normal Wi-Fi (a power cycle also resets everything)."
