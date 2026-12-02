#!/bin/bash
# Let the bridge read the DHCP leases of the Pi hotspot (root):  sudo bash setup-leases.sh
#
# NetworkManager runs dnsmasq for the hotspot. dnsmasq writes the leases to
# /var/lib/NetworkManager/dnsmasq-wlan0.leases, in a folder that only root can read. This script
# installs a path unit: each time the lease file changes, systemd copies it to
# /run/adsb-gdl90/dhcp.leases, where the bridge can read it (option --dhcp-leases). The copy is
# made only on a change, so nothing runs while the leases stay the same. /run is in RAM, so
# nothing is written to the SD card. The script is idempotent.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }

LEASE_FILE=/var/lib/NetworkManager/dnsmasq-wlan0.leases
COPY_FILE=/run/adsb-gdl90/dhcp.leases

cat > /etc/systemd/system/adsb-leases.service <<EOF
[Unit]
Description=Copy the DHCP leases of the Pi hotspot for the GDL90 bridge

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'install -d -m 755 /run/adsb-gdl90; if [ -f $LEASE_FILE ]; then install -m 644 $LEASE_FILE $COPY_FILE; else : > $COPY_FILE; chmod 644 $COPY_FILE; fi'

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/adsb-leases.path <<EOF
[Unit]
Description=Watch the DHCP leases of the Pi hotspot for the GDL90 bridge

[Path]
PathChanged=$LEASE_FILE
Unit=adsb-leases.service

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable adsb-leases.service adsb-leases.path
systemctl start adsb-leases.service
systemctl restart adsb-leases.path
echo "Lease copy installed: $COPY_FILE"
ls -l "$COPY_FILE"
echo "Bridge option:  --dhcp-leases $COPY_FILE"
