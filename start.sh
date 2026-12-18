#!/usr/bin/env bash
# Start the installed live-rec-pi service (it also starts by itself at boot).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || exec sudo "$0" "$@"
systemctl start live-rec-pi
echo "live-rec-pi: $(systemctl is-active live-rec-pi)"
echo "follow the log with: tail -F /var/lib/live-rec-pi/logs/live-rec-pi.log"
