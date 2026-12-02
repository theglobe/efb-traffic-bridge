#!/bin/bash
# Run on the PC (Git Bash):  bash pi/deploy.sh [ssh-host]
# Copies the bridge and the user services to the Pi and (re)starts them.
set -euo pipefail
HOST=${1:-raspberry}
SSH_OPTS=${SSH_OPTS:-}
cd "$(dirname "$0")/.."
ssh $SSH_OPTS "$HOST" 'mkdir -p ~/adsb-gdl90 ~/.config/systemd/user ~/.config/adsb-gdl90'
scp -q $SSH_OPTS adsb2gdl90.py pi/run-decoder.sh pi/*.sh pi/adsb-gdl90.env "$HOST":adsb-gdl90/
scp -q $SSH_OPTS pi/systemd/adsb-decoder.service pi/systemd/adsb-gdl90.service "$HOST":.config/systemd/user/
ssh $SSH_OPTS "$HOST" 'chmod +x ~/adsb-gdl90/run-decoder.sh
[ -f ~/.config/adsb-gdl90/env ] || cp ~/adsb-gdl90/adsb-gdl90.env ~/.config/adsb-gdl90/env
systemctl --user daemon-reload
if [ -f /etc/adsb-gdl90.decoder ]; then
    systemctl --user enable adsb-decoder.service adsb-gdl90.service
    systemctl --user restart adsb-decoder.service adsb-gdl90.service
    sleep 3
    systemctl --user --no-pager status adsb-decoder.service adsb-gdl90.service | grep -E "●|Active:"
else
    echo "Files deployed. Services NOT started: run setup-root.sh with sudo on the Pi first."
fi'
