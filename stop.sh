#!/usr/bin/env bash
# Stop the installed live-rec-pi service. The files of a session being recorded are
# finalized first. It starts again at the next boot, or with ./start.sh.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || exec sudo "$0" "$@"
systemctl stop live-rec-pi
echo "live-rec-pi: $(systemctl is-active live-rec-pi || true)"
