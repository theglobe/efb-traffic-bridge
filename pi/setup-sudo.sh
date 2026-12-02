#!/bin/bash
# Make sudo ask for the password in each terminal (root):  sudo bash setup-sudo.sh
#
# Raspberry Pi OS installs /etc/sudoers.d/010_global-tty with "Defaults timestamp_type=global".
# With that setting, one correct password unlocks sudo for 15 min in all sessions of the user,
# also in programs that the user did not start in that terminal. This script adds a later file
# that sets the per-terminal timestamp. The file of the package is not changed, so a package
# update does not undo the setting. The script is idempotent.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash $0"; exit 1; }

SETTING_FILE=/etc/sudoers.d/020_tty-timestamp
NEW_FILE=$(mktemp)
trap 'rm -f "$NEW_FILE"' EXIT
printf '# adsb-gdl90: sudo asks for the password in each terminal (overrides 010_global-tty).\nDefaults timestamp_type=tty\n' > "$NEW_FILE"

# Check the new file alone and then the complete configuration before it takes effect.
# A sudoers file with an error can make sudo unusable.
visudo -c -q -f "$NEW_FILE"
install -m 0440 -o root -g root "$NEW_FILE" "$SETTING_FILE"
if ! visudo -c -q; then
    rm -f "$SETTING_FILE"
    echo "The sudo configuration did not pass the check. $SETTING_FILE was removed." >&2
    exit 1
fi
echo "sudo now asks for the password in each terminal ($SETTING_FILE)."
