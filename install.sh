#!/usr/bin/env bash
# Install or upgrade live-rec-pi on an Armbian / Debian board. Over SSH:
#
#   curl -fsSL https://raw.githubusercontent.com/campidelli/live-rec-pi/main/install.sh | sudo bash
#
# A specific release instead of the latest:
#
#   curl -fsSL https://raw.githubusercontent.com/campidelli/live-rec-pi/main/install.sh | sudo LIVE_REC_PI_VERSION=v0.2.0 bash
#
# Re-running upgrades the app; /etc/live-rec-pi/config.toml and the logs are kept.

set -euo pipefail

REPO="campidelli/live-rec-pi"
ASSET="live-rec-pi.tar.gz"
APP_DIR="/opt/live-rec-pi"
CONFIG="/etc/live-rec-pi/config.toml"
LOG_DIR="/var/lib/live-rec-pi/logs"
UNIT="/etc/systemd/system/live-rec-pi.service"

fail() {
    echo "live-rec-pi install failed: $*" >&2
    exit 1
}

python_ok() {
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null
}

fetch() {
    curl -fsSL --proto '=https' --tlsv1.2 "$@"
}

main() {
    # Checks first: nothing on the board changes until they all pass.
    [ "$(id -u)" -eq 0 ] || fail "run it as root: curl -fsSL <url> | sudo bash"
    command -v systemctl >/dev/null || fail "systemd is required"
    [ -f /etc/debian_version ] || fail "a Debian-based system (Armbian, Raspberry Pi OS) is required"
    if command -v python3 >/dev/null && ! python_ok; then
        fail "Python 3.11 or newer is required (found $(python3 --version 2>&1))"
    fi
    fetch -I -o /dev/null https://github.com || fail "cannot reach https://github.com"

    local version="${LIVE_REC_PI_VERSION:-latest}" url
    if [ "$version" = "latest" ]; then
        url="https://github.com/$REPO/releases/latest/download/$ASSET"
    else
        url="https://github.com/$REPO/releases/download/$version/$ASSET"
    fi

    # apt's own output is left on, so the slow steps show what they are doing.
    local packages=(python3 python3-alsaaudio python3-numpy)
    echo "Refreshing the package lists..."
    apt-get update
    echo
    echo "Installing dependencies: ${packages[*]}"
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${packages[@]}"
    echo
    python_ok || fail "Python 3.11 or newer is required"

    echo "Downloading $url"
    local tmp
    tmp="$(mktemp -d)"
    # $tmp is expanded now: it is local to main, so it is gone when the EXIT trap runs.
    trap "rm -rf '$tmp'" EXIT
    fetch -o "$tmp/$ASSET" "$url" || fail "download failed: $url"
    mkdir "$tmp/app"
    tar -xzf "$tmp/$ASSET" -C "$tmp/app" || fail "the download is not a valid archive"
    [ -f "$tmp/app/src/live_rec_pi/__init__.py" ] || fail "the download is not a live-rec-pi release"

    # Stage next to APP_DIR so the swap is a rename; a failed download never touches the installed app.
    rm -rf "$APP_DIR.new" "$APP_DIR.old"
    cp -a "$tmp/app" "$APP_DIR.new"
    if [ -d "$APP_DIR" ]; then
        mv "$APP_DIR" "$APP_DIR.old"
    fi
    mv "$APP_DIR.new" "$APP_DIR"
    rm -rf "$APP_DIR.old"

    mkdir -p "$LOG_DIR" "$(dirname "$CONFIG")"
    if [ ! -e "$CONFIG" ]; then
        install -m 644 "$APP_DIR/config.default.toml" "$CONFIG"
    fi

    # The unit is enabled only now, once the app, config and log directory are in place.
    install -m 644 "$APP_DIR/live-rec-pi.service" "$UNIT"
    systemctl daemon-reload
    systemctl enable --quiet live-rec-pi
    systemctl restart live-rec-pi

    echo
    echo "live-rec-pi $(PYTHONPATH="$APP_DIR/src" python3 -m live_rec_pi --version) installed"
    echo "service: $(systemctl is-active live-rec-pi), $(systemctl is-enabled live-rec-pi) at boot"
    echo "config:  $CONFIG"
    echo "logs:    $LOG_DIR, and journalctl -u live-rec-pi"
}

# Everything runs from here, so a script cut off mid-download by the network runs nothing.
main "$@"
