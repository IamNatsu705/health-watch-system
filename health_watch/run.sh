#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

if [[ ! -f .env ]]; then
    echo "Thiếu $APP_DIR/.env. Hãy copy .env.example thành .env rồi cấu hình MQTT." >&2
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "Thiếu .venv. Hãy chạy: bash deploy/pi/setup.sh" >&2
    exit 1
fi
if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet health-watch.service; then
    echo "Service health-watch đang chạy và giữ GPIO. Muốn chạy tay, hãy dừng trước: sudo systemctl stop health-watch" >&2
    echo "Sau khi thử xong, bật lại service: sudo systemctl start health-watch" >&2
    exit 2
fi

set -a
# shellcheck disable=SC1091
source ./.env
set +a

export PYTHONUNBUFFERED=1
exec .venv/bin/python main.py
