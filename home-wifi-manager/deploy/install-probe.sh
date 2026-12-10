#!/usr/bin/env bash
# Run on each room sensor (Raspberry Pi Zero 2 W with Raspberry Pi OS Lite):
#   sudo ./install-probe.sh http://HUB_IP:8080 PROBE_TOKEN bureau "Office"
set -euo pipefail
if [ $# -ne 4 ]; then echo "usage: $0 HUB_URL TOKEN PROBE_ID \"Room name\""; exit 1; fi
here="$(cd "$(dirname "$0")" && pwd)"
apt-get install -y iw iputils-ping
install -d /opt/wifimgr-probe
src="$here/../probe/wifimgr_probe.py"; [ -f "$src" ] || src="$here/wifimgr_probe.py"
install -m 755 "$src" /opt/wifimgr-probe/
umask 077
cat > /etc/wifimgr-probe.env <<ENV
HUB=$1
TOKEN=$2
PROBE_ID=$3
ROOM="$4"
ENV
svc="$here/wifimgr-probe.service"; [ -f "$svc" ] || svc="$here/../deploy/wifimgr-probe.service"
install -m 644 "$svc" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wifimgr-probe
echo "Sensor running. Logs: journalctl -u wifimgr-probe -f"
