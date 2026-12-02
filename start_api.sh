#!/usr/bin/env bash
# ============================================================
# start_api.sh — 阿里云境外服务器裸机部署脚本
# 适用于: Ubuntu 20.04/22.04/24.04 等 Debian 系
# ============================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

# ---- 1. 检查 Python ----
if ! command -v python3 &>/dev/null; then
    echo "[ERROR] python3 未安装"
    echo "        Ubuntu: sudo apt install python3 python3-venv python3-pip"
    exit 1
fi
echo "[OK] python3 $(python3 --version)"

# ---- 2. 创建 venv ----
if [ ! -d ".venv" ]; then
    echo "[SETUP] 创建虚拟环境 .venv"
    python3 -m venv .venv
fi
source .venv/bin/activate

# ---- 3. 安装依赖 ----
echo "[SETUP] 安装依赖"
pip install --upgrade pip --quiet
pip install -r requirements-api.txt --quiet
pip install -e . --quiet

# ---- 4. 加载 .env ----
if [ -f .env ]; then
    echo "[SETUP] 加载 .env"
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

# ---- 5. 启动 uvicorn ----
API_HOST="${API_HOST:-0.0.0.0}"
API_PORT="${API_PORT:-8026}"
WORKERS="${WORKERS:-1}"

echo "[RUN ] Starting Meta Ads REST API on ${API_HOST}:${API_PORT} (workers=${WORKERS})"
exec uvicorn api_server:app \
    --host "$API_HOST" \
    --port "$API_PORT" \
    --workers "$WORKERS" \
    --log-level info \
    --access-log
