#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="/home/ubuntu/restaurant-menu"
BACKEND_DIR="$PROJECT_ROOT/backend"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "[setup] Ensuring uv is installed..."
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
UV_BIN="$(command -v uv || echo "$HOME/.local/bin/uv")"

echo "[setup] Creating virtual environment with uv..."
cd "$BACKEND_DIR"
"$UV_BIN" venv "$BACKEND_DIR/.venv" --python "$PYTHON_BIN"

echo "[setup] Installing CPU-only torch (faster, smaller) from official index..."
"$UV_BIN" pip install --index-url https://download.pytorch.org/whl/cpu torch==2.3.1+cpu || true

echo "[setup] Installing backend requirements..."
"$UV_BIN" pip install -r requirements.txt

echo "[setup] Done. Activate with: source $BACKEND_DIR/.venv/bin/activate"







