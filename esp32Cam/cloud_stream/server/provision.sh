#!/usr/bin/env bash
# Provisions a fresh Debian/Ubuntu VM to run the FastAPI relay under systemd.
# Run this ON the VM (after `gcloud compute ssh`), not on your laptop.
#
# Installing into a venv (not system python) also sidesteps PEP 668, which
# blocks system-wide pip installs on Ubuntu 23.04+.
#
#   UPLOAD_TOKEN='...' bash provision.sh
#
# Needs server.py in the same directory. If you're pasting into a terminal
# rather than copying the file across, see the heredoc block in README.md.
set -euo pipefail

: "${UPLOAD_TOKEN:?set UPLOAD_TOKEN to the same value as UPLOAD_TOKEN in app_config.h}"

APP_DIR="$HOME/camera-server"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/server.py"

sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip

mkdir -p "$APP_DIR"
[ "$SRC" = "$APP_DIR/server.py" ] || cp "$SRC" "$APP_DIR/server.py"

python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q fastapi uvicorn

# Catches a truncated or mangled copy/paste before systemd tries to run it.
"$APP_DIR/venv/bin/python" -c "import ast; ast.parse(open('$APP_DIR/server.py').read())"
echo "server.py parses OK"

sudo tee /etc/systemd/system/esp32cam-relay.service > /dev/null <<UNIT
[Unit]
Description=ESP32-CAM relay
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000
Environment=UPLOAD_TOKEN=$UPLOAD_TOKEN
Restart=always
RestartSec=3
User=$USER

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now esp32cam-relay
sleep 2
sudo systemctl --no-pager status esp32cam-relay | head -12

echo
echo "relay running. logs:  sudo journalctl -u esp32cam-relay -f"
