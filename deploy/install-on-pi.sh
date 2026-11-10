#!/usr/bin/env bash
# Initial install only. Run locally ON the Pi from the prepared project checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'Run this script on the Linux Pi.'; exit 1; }
[[ $EUID -ne 0 ]] || { echo 'Run as your normal login user, with sudo available.'; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
command -v rsync >/dev/null
test -f frontend/dist/index.html || { echo 'Build frontend first: cd frontend && npm ci && npm run build'; exit 1; }
test ! -e /opt/pi-life-assistant || { echo '/opt/pi-life-assistant already exists. See README for update procedure.'; exit 1; }
test ! -e /etc/systemd/system/pi-life-assistant.service || { echo 'Service already exists; refusing initial install.'; exit 1; }
python3 deploy/check-port.py
echo 'Current listeners and services (inspection only):'
ss -ltn
systemctl list-units --type=service --state=running --no-pager
if command -v tailscale >/dev/null; then tailscale serve status; fi
if command -v ufw >/dev/null; then sudo ufw status; fi
echo 'Installing only pi-life-assistant. No firewall or Tailscale changes.'
sudo useradd --system --user-group --home-dir /var/lib/pi-life-assistant --shell /usr/sbin/nologin pi-life-assistant
sudo install -d -m 755 /opt/pi-life-assistant
sudo rsync -a --exclude=.git --exclude=.env --exclude=.venv --exclude=.bootstrap --exclude=.python --exclude=.uv-cache --exclude=data --exclude=node_modules --exclude=test-results --exclude=playwright-report ./ /opt/pi-life-assistant/
sudo python3 -m venv /opt/pi-life-assistant/.venv
sudo /opt/pi-life-assistant/.venv/bin/pip install -r /opt/pi-life-assistant/backend/requirements.lock
sudo install -d -o pi-life-assistant -g pi-life-assistant -m 700 /var/lib/pi-life-assistant
if [[ ! -e /etc/pi-life-assistant.env ]]; then
  sudo install -m 600 /dev/null /etc/pi-life-assistant.env
  printf '%s\n' 'DATA_DIR=/var/lib/pi-life-assistant' 'FRONTEND_DIR=/opt/pi-life-assistant/frontend/dist' 'OPENAI_API_KEY=' 'OPENAI_MODEL=gpt-4.1-mini' 'ALLOWED_ORIGINS=' 'APP_TOKEN=' | sudo tee /etc/pi-life-assistant.env >/dev/null
fi
sudo install -m 644 deploy/pi-life-assistant.service /etc/systemd/system/pi-life-assistant.service
sudo systemctl daemon-reload
sudo systemctl enable --now pi-life-assistant.service
sleep 2
curl --fail --silent --show-error http://127.0.0.1:8011/api/health
echo 'Installed. Add secrets with sudoedit /etc/pi-life-assistant.env, then restart only pi-life-assistant.'
