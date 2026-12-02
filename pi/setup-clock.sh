#!/bin/bash
# Let the system clock run freely after boot (root):  sudo bash setup-clock.sh
#
# The Pi has no battery clock. When it gets internet, systemd-timesyncd sets the clock, and the
# clock jumps (45 s and 3.5 days were seen). GDL90 does not need a correct system clock: the
# bridge takes the time of day for the heartbeat from the GPS. This script stops all setting of
# the clock while the Pi runs, so that the clock cannot jump. The script is idempotent.
#
# Effects: the dates in the system log are not correct. Package updates (apt) and other secure
# downloads check the date and can fail. Before maintenance, set the clock once:
#   sudo timedatectl set-ntp true     (wait until "System clock synchronized: yes")
#   sudo timedatectl set-ntp false    (after the maintenance)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }

timedatectl set-ntp false
systemctl disable --now systemd-timesyncd.service >/dev/null 2>&1 || true
echo "Network time is off. The clock runs freely after boot."
timedatectl | grep -E "NTP service|System clock synchronized"
