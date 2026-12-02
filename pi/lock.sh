#!/bin/bash
# Read-only root file system (root):  sudo bash lock.sh   then reboot.
# All writes go to RAM and vanish at reboot, so pulling the power plug can no longer corrupt the
# SD card. Changes to the Pi (config, scripts, packages) are only kept after  sudo bash unlock.sh
# + reboot, the change, and lock.sh + reboot again.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }
raspi-config nonint do_overlayfs 0
grep -q overlayroot=tmpfs /boot/firmware/cmdline.txt && echo "Overlay enabled: reboot to activate." \
    || { echo "Could not enable the overlay"; exit 1; }
