#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="/home/ubuntu/restaurant-menu"
BACKEND_DIR="$PROJECT_ROOT/backend"
FRONTEND_DIR="$PROJECT_ROOT/frontend"
PIDS_DIR="$PROJECT_ROOT/.pids"
LOGS_DIR="$PROJECT_ROOT/.logs"
API_HOST="${API_HOST:-0.0.0.0}"
API_PORT="${API_PORT:-8000}"

mkdir -p "$PIDS_DIR" "$LOGS_DIR"

stop_if_running() {
  local name="$1"
  local pid_file="$PIDS_DIR/${name}.pid"
  if [[ -f "$pid_file" ]]; then
    local pid
    pid="$(cat "$pid_file" || true)"
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      echo "[stop] Stopping ${name} (pid ${pid})..."
      kill "${pid}" 2>/dev/null || true
      sleep 1
      if kill -0 "${pid}" 2>/dev/null; then
        echo "[stop] Force killing ${name}..."
        kill -9 "${pid}" 2>/dev/null || true
      fi
    fi
    rm -f "$pid_file"
  fi
}

echo "[dev] Stopping any running processes..."
stop_if_running "backend"
stop_if_running "frontend"

echo "[dev] Starting backend (Django runserver)..."
(
  set -e
  cd "$BACKEND_DIR"
  # Load backend environment variables (e.g., OPENAI_API_KEY) if .env exists
  if [[ -f ".env" ]]; then
    set -a
    source ".env"
    set +a
  fi
  if [[ -f ".venv/bin/activate" ]]; then
    source ".venv/bin/activate"
  fi
  nohup python manage.py runserver "${API_HOST}:${API_PORT}" > "$LOGS_DIR/backend.log" 2>&1 &
  echo $! > "$PIDS_DIR/backend.pid"
)
echo "[dev] Backend started. Logs: $LOGS_DIR/backend.log"

echo "[dev] Starting frontend (Expo dev server)..."
(
  set -e
  cd "$FRONTEND_DIR"
  # Compute a browser-accessible API URL: if API_HOST is 0.0.0.0, use localhost
  if [[ "${API_HOST}" == "0.0.0.0" ]]; then
    FRONTEND_API_URL="http://127.0.0.1:${API_PORT}"
  else
    FRONTEND_API_URL="http://${API_HOST}:${API_PORT}"
  fi
  export EXPO_PUBLIC_API_URL="${FRONTEND_API_URL}"
  # Start Expo Web on port 3000 in non-blocking mode
  nohup npx --yes expo start --web --port 3000 > "$LOGS_DIR/frontend.log" 2>&1 &
  echo $! > "$PIDS_DIR/frontend.pid"
)
echo "[dev] Frontend started. Logs: $LOGS_DIR/frontend.log"

echo "[dev] Both servers restarted successfully."


