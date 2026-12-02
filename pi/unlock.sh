#!/bin/bash
# Make the root file system writable again (root):  sudo bash unlock.sh   then reboot.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }
raspi-config nonint do_overlayfs 1
grep -q overlayroot=tmpfs /boot/firmware/cmdline.txt && { echo "Could not disable the overlay"; exit 1; } \
    || echo "Overlay disabled: reboot to apply."
