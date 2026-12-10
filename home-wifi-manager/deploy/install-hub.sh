#!/usr/bin/env bash
# Run on the hub (Raspberry Pi OS / Debian / Ubuntu) from the home-wifi-manager folder:
#   sudo ./deploy/install-hub.sh
set -euo pipefail
cd "$(dirname "$0")/.."
apt-get install -y python3-venv
id wifimgr >/dev/null 2>&1 || useradd --system --home /var/lib/wifimgr wifimgr
install -d -o wifimgr /var/lib/wifimgr
install -d /opt/wifimgr /etc/wifimgr
python3 -m venv /opt/wifimgr/venv
/opt/wifimgr/venv/bin/pip install --upgrade .
if [ ! -f /etc/wifimgr/config.toml ]; then
  token=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))")
  sed "s/^probe_token = \"change-me\"/probe_token = \"$token\"/" config.example.toml > /etc/wifimgr/config.toml
  chown root:wifimgr /etc/wifimgr/config.toml; chmod 640 /etc/wifimgr/config.toml
  echo "Created /etc/wifimgr/config.toml. Probe token: $token"
  echo "Now edit it (Deco IP, password, Wi-Fi name), then: sudo systemctl restart wifimgr-hub"
fi
install -m 644 deploy/wifimgr-hub.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wifimgr-hub
echo "Dashboard: http://$(hostname -I | awk '{print $1}'):8080"
