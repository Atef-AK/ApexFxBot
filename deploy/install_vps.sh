#!/usr/bin/env bash
# =====================================================================
# Apex FX Bot - native VPS installer (Ubuntu 22.04+ / 24.04)
# Run as root or with sudo.
# =====================================================================
set -euo pipefail

APP_DIR="/opt/apex-fx-bot"
LOG_DIR="/var/log/apex-fx-bot"
APP_USER="apex"

echo "[1/7] Installing system packages..."
apt-get update
apt-get install -y python3.12 python3.12-venv python3.12-dev \
    build-essential git curl postgresql postgresql-contrib redis-server \
    ca-certificates tzdata

echo "[2/7] Creating service user..."
id -u "$APP_USER" >/dev/null 2>&1 || useradd -r -m -d "$APP_DIR" -s /bin/bash "$APP_USER"

echo "[3/7] Preparing directories..."
mkdir -p "$APP_DIR" "$LOG_DIR"
chown -R "$APP_USER:$APP_USER" "$APP_DIR" "$LOG_DIR"

echo "[4/7] Cloning / copying source..."
if [ ! -d "$APP_DIR/.git" ]; then
    if [ -d "/tmp/apex-fx-bot" ]; then
        cp -r /tmp/apex-fx-bot/. "$APP_DIR/"
    else
        echo "Place the project archive at /tmp/apex-fx-bot first, then re-run."
        exit 1
    fi
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

echo "[5/7] Creating Python venv & installing requirements..."
sudo -u "$APP_USER" bash <<EOF
cd "$APP_DIR"
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
EOF

echo "[6/7] Setting up Postgres database..."
sudo -u postgres psql <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_user WHERE usename = 'apexfx') THEN
    CREATE USER apexfx WITH PASSWORD 'apexfx';
  END IF;
END \$\$;
SELECT 'CREATE DATABASE apexfx OWNER apexfx'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'apexfx')\gexec
SQL

echo "[7/7] Installing systemd unit..."
install -m 644 "$APP_DIR/deploy/apex-fx-bot.service" /etc/systemd/system/apex-fx-bot.service
systemctl daemon-reload
systemctl enable apex-fx-bot.service

echo ""
echo "===================================================================="
echo " ✅ Install complete."
echo "    1) Edit:    sudo -u $APP_USER nano $APP_DIR/.env"
echo "    2) Start:   sudo systemctl start apex-fx-bot"
echo "    3) Status:  sudo systemctl status apex-fx-bot"
echo "    4) Logs:    sudo journalctl -u apex-fx-bot -f"
echo "===================================================================="
