#!/bin/bash
# One-time root setup for unattended use from a power bank (run after setup-root.sh):
#   sudo bash setup-mobile.sh   (then reboot)
# - faster boot (cloud-init is only needed for the very first boot)
# - a more patient/robust hotspot fallback: waits for the Wi-Fi adapter to appear, gives known
#   networks a short chance and otherwise starts the hotspot
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }
say() { printf '\n== %s\n' "$*"; }

say "Faster boot"
mkdir -p /etc/cloud
touch /etc/cloud/cloud-init.disabled
systemctl disable NetworkManager-wait-online.service >/dev/null 2>&1 || true

say "Wi-Fi fallback"
cat > /usr/local/sbin/adsb-wifi-fallback <<'SCRIPT'
#!/bin/bash
# Boot helper: use a known Wi-Fi network if one connects, otherwise start the hotspot.
# $1 = seconds to wait for a connection once the Wi-Fi adapter is present (default 25).
WAIT=${1:-25}
find_dev() { nmcli -t -f DEVICE,TYPE device 2>/dev/null | awk -F: '$2=="wifi"{print $1; exit}'; }
DEV=
for ((i = 0; i < 90; i++)); do
    DEV=$(find_dev)
    [ -n "$DEV" ] && break
    sleep 1
done
if [ -z "$DEV" ]; then
    logger -t adsb-wifi "no Wi-Fi adapter found"
    exit 0
fi
device_state() { nmcli -t -f DEVICE,STATE device 2>/dev/null | awk -F: -v dev="$DEV" '$1==dev{print $2; exit}'; }
for ((i = 0; i < WAIT; i++)); do
    if [ "$(device_state)" = connected ]; then
        logger -t adsb-wifi "$DEV connected, no hotspot needed"
        exit 0
    fi
    sleep 1
done
# A known network was found, but the connection is not complete (for example a slow DHCP
# server). Wait for the result. NetworkManager stops a DHCP attempt after 45 s.
for ((i = 0; i < 50; i++)); do
    case "$(device_state)" in
        connected)
            logger -t adsb-wifi "$DEV connected after $((WAIT + i)) s, no hotspot needed"
            exit 0 ;;
        connecting*)
            sleep 1 ;;
        *)
            break ;;
    esac
done
for attempt in 1 2 3; do
    logger -t adsb-wifi "no known Wi-Fi network, starting hotspot (attempt $attempt)"
    if nmcli connection up adsb-hotspot ifname "$DEV"; then
        logger -t adsb-wifi "hotspot is up"
        exit 0
    fi
    sleep 5
done
exit 1
SCRIPT
chmod 755 /usr/local/sbin/adsb-wifi-fallback
sed -i 's#^ExecStart=.*#ExecStart=/usr/local/sbin/adsb-wifi-fallback 25#' /etc/systemd/system/adsb-wifi-fallback.service
systemctl daemon-reload

say "Done - reboot to apply (sudo reboot)"
