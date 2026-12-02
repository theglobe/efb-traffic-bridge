#!/bin/bash
# One-time root setup of the Raspberry Pi for the ADS-B -> GDL90 bridge.
#
#   sudo bash setup-root.sh
#
# What it does (idempotent, safe to run again):
#   1. installs rtl-sdr + an ADS-B decoder (readsb, or dump1090-mutability if readsb lacks RTL-SDR)
#   2. frees the dongle from the kernel DVB-T driver and lets group "plugdev" use it
#   3. creates a Wi-Fi hotspot profile for the iPad and starts it at boot when no known
#      Wi-Fi network is in range (a known network such as home Wi-Fi still wins)
#   4. power / wear tweaks: audio off, volatile journal, no apt timers
#   5. lets the normal user run the decoder and bridge as user services at boot (linger)
#   6. makes sudo ask for the password in each terminal (setup-sudo.sh)
#   7. stops network time, so that the clock cannot jump while the bridge runs (setup-clock.sh)
#   8. lets the bridge read the DHCP leases of the Pi hotspot (setup-leases.sh)
#
# Optional environment: HOTSPOT_SSID, HOTSPOT_PASS, HOTSPOT_CHANNEL (1, 6 or 11), HOTSPOT_TXPOWER_MBM.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }
USER_NAME=${SUDO_USER:-user}
SSID=${HOTSPOT_SSID:-ADSB-GDL90}
CHANNEL=${HOTSPOT_CHANNEL:-6}
TXPOWER=${HOTSPOT_TXPOWER_MBM:-1000}   # 1000 mBm = 10 dBm (10 mW); plenty inside a cockpit
HOME_DIR=$(getent passwd "$USER_NAME" | cut -d: -f6)
export DEBIAN_FRONTEND=noninteractive

say() { printf '\n== %s\n' "$*"; }

say "Packages"
apt-get update -qq
apt-get install -y --no-install-recommends rtl-sdr readsb iw
if ldd /usr/bin/readsb 2>/dev/null | grep -q rtlsdr || grep -qa librtlsdr /usr/bin/readsb; then
    DECODER=readsb
else
    echo "readsb has no RTL-SDR support in this build, using dump1090-mutability instead"
    apt-get install -y --no-install-recommends dump1090-mutability
    DECODER=dump1090-mutability
fi
echo "Decoder: $DECODER"
# We run the decoder ourselves as a user service; keep the packaged services off.
for s in readsb dump1090-mutability; do
    systemctl disable --now "$s.service" >/dev/null 2>&1 || true
done

say "RTL-SDR dongle access"
cat > /etc/modprobe.d/blacklist-rtl-dvb.conf <<'EOF'
# Keep the DVB-T driver away from the RTL-SDR dongle so librtlsdr can use it.
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2832_sdr
blacklist r820t
EOF
for m in rtl2832_sdr dvb_usb_rtl28xxu rtl2832 r820t; do rmmod "$m" 2>/dev/null || true; done
cat > /etc/udev/rules.d/20-rtlsdr.rules <<'EOF'
SUBSYSTEM=="usb", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE="0660", GROUP="plugdev"
SUBSYSTEM=="usb", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE="0660", GROUP="plugdev"
EOF
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb --attr-match=idVendor=0bda || true
usermod -aG plugdev "$USER_NAME"

say "Services as $USER_NAME at boot (linger)"
loginctl enable-linger "$USER_NAME"

say "Wi-Fi hotspot profile (autoconnect off, started by the fallback service)"
SECRET_FILE="$HOME_DIR/adsb-gdl90/hotspot-wifi.txt"
if nmcli -t -f NAME connection show | grep -qx adsb-hotspot; then
    echo "adsb-hotspot already exists, left unchanged"
else
    PASS=${HOTSPOT_PASS:-$(python3 -c 'import secrets;a="abcdefghjkmnpqrstuvwxyz";print("".join(secrets.choice(a) for _ in range(12)))')}
    nmcli connection add type wifi con-name adsb-hotspot ssid "$SSID" \
        802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel "$CHANNEL" \
        ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
        wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp wifi-sec.group ccmp \
        wifi-sec.psk "$PASS" \
        connection.autoconnect no >/dev/null
    install -d -o "$USER_NAME" -g "$USER_NAME" "$HOME_DIR/adsb-gdl90"
    install -m 600 -o "$USER_NAME" -g "$USER_NAME" /dev/null "$SECRET_FILE"
    printf 'SSID: %s\nPassword: %s\nPi address on the hotspot: 10.42.0.1\n' "$SSID" "$PASS" > "$SECRET_FILE"
    echo "Hotspot created. SSID: $SSID   Password: $PASS   (saved in $SECRET_FILE)"
fi

cat > /usr/local/sbin/adsb-wifi-fallback <<'EOF'
#!/bin/bash
# At boot: if Wi-Fi has not joined a known network within $1 seconds, start the hotspot.
WAIT=${1:-45}
for ((i = 0; i < WAIT; i++)); do
    if nmcli -t -f TYPE,STATE device | grep -qx 'wifi:connected'; then exit 0; fi
    sleep 1
done
if nmcli -t -f TYPE device | grep -qx wifi; then
    logger -t adsb-wifi "no known Wi-Fi network, starting hotspot"
    nmcli connection up adsb-hotspot
else
    logger -t adsb-wifi "no Wi-Fi adapter found"
fi
EOF
chmod 755 /usr/local/sbin/adsb-wifi-fallback
cat > /etc/systemd/system/adsb-wifi-fallback.service <<'EOF'
[Unit]
Description=Start the ADS-B hotspot when no known Wi-Fi network is available
After=NetworkManager.service
Wants=NetworkManager.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/adsb-wifi-fallback 45

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/NetworkManager/dispatcher.d/90-adsb-txpower <<EOF
#!/bin/sh
# Low transmit power for the hotspot: the iPad is a metre or two away (saves power).
[ "\$2" = "up" ] && [ "\$CONNECTION_ID" = "adsb-hotspot" ] && iw dev "\$1" set txpower fixed $TXPOWER
exit 0
EOF
chmod 755 /etc/NetworkManager/dispatcher.d/90-adsb-txpower
systemctl daemon-reload
systemctl enable adsb-wifi-fallback.service

say "Power and wear"
CFG=/boot/firmware/config.txt
[ -f "$CFG.adsb-orig" ] || cp "$CFG" "$CFG.adsb-orig"
sed -i 's/^dtparam=audio=on/dtparam=audio=off/; s/^camera_auto_detect=1/camera_auto_detect=0/; s/^display_auto_detect=1/display_auto_detect=0/' "$CFG"
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' > /etc/systemd/journald.conf.d/adsb-volatile.conf
systemctl restart systemd-journald
systemctl disable --now apt-daily.timer apt-daily-upgrade.timer >/dev/null 2>&1 || true
systemctl mask --now udisks2.service >/dev/null 2>&1 || true

say "sudo"
bash "$(dirname "$0")/setup-sudo.sh"

say "Clock"
bash "$(dirname "$0")/setup-clock.sh"

say "DHCP leases for the bridge"
bash "$(dirname "$0")/setup-leases.sh"

echo "$DECODER" > /etc/adsb-gdl90.decoder
say "Done"
echo "Decoder: $DECODER"
echo "Now (re)deploy the user services from the PC with pi/deploy.sh, or just reboot the Pi."
echo "The kernel DVB driver was unloaded; if the dongle is still busy, unplug and replug it."
