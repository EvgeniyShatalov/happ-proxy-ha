#!/usr/bin/env bash
set -euo pipefail

REPO_RAW="${REPO_RAW:-https://raw.githubusercontent.com/EvgeniyShatalov/happ-proxy-ha/main}"
ALLOWED_CLIENTS="${ALLOWED_CLIENTS:-192.168.1.222,127.0.0.1,::1}"
PORT="${PORT:-18080}"
TOKEN="${TOKEN:-}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --allowed-clients) ALLOWED_CLIENTS="$2"; shift 2 ;;
        --port) PORT="$2"; shift 2 ;;
        --token) TOKEN="$2"; shift 2 ;;
        --repo) REPO_RAW="$2"; shift 2 ;;
        *) echo "Unknown arg: $1"; exit 1 ;;
    esac
done

if [[ $EUID -ne 0 ]]; then
    echo "Запустите с sudo"
    exit 1
fi

if [[ -z "$TOKEN" ]]; then
    TOKEN=$(openssl rand -hex 24)
fi

apt-get update -qq
apt-get install -y -qq python3 curl ca-certificates

mkdir -p /opt/proxy-monitor
curl -fsSL "$REPO_RAW/scripts/monitor.py" -o /opt/proxy-monitor/monitor.py
chmod +x /opt/proxy-monitor/monitor.py

cat > /etc/proxy-monitor.env <<EOF
PROXY_API_TOKEN=${TOKEN}
ALLOWED_CLIENTS=${ALLOWED_CLIENTS}
EOF
chmod 600 /etc/proxy-monitor.env

cat > /etc/systemd/system/proxy-monitor.service <<'EOF'
[Unit]
Description=Local REST monitor/control for happ/proxy services
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/proxy-monitor.env
ExecStart=/usr/bin/python3 /opt/proxy-monitor/monitor.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now proxy-monitor

sleep 2
if systemctl is-active --quiet proxy-monitor; then
    echo "✓ proxy-monitor запущен"
else
    echo "✗ proxy-monitor не запустился, смотрите: journalctl -u proxy-monitor"
    exit 1
fi

curl -fsS "http://127.0.0.1:${PORT}/health" && echo ""

echo ""
echo "============================================"
echo "Happ Proxy Monitor установлен"
echo "URL: http://<IP-этой-VM>:${PORT}"
echo "Token: ${TOKEN}"
echo "ALLOWED_CLIENTS: ${ALLOWED_CLIENTS}"
echo "============================================"