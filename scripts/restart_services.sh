#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
proj_root="$(cd "$script_dir/.." && pwd)"
backend_dir="$proj_root/backend"
frontend_dir="$proj_root/frontend"
pids_dir="$proj_root/.pids"
mkdir -p "$pids_dir"

kill_if_running() {
  local pid_file="$1"
  if [ -f "$pid_file" ]; then
    local pid
    pid="$(cat "$pid_file" || true)"
    if [ -n "${pid:-}" ] && ps -p "$pid" >/dev/null 2>&1; then
      echo "Killing PID $pid from $pid_file"
      kill "$pid" || true
      sleep 1
      if ps -p "$pid" >/dev/null 2>&1; then
        echo "Force killing PID $pid"
        kill -9 "$pid" || true
      fi
    fi
    rm -f "$pid_file"
  fi
}

echo "[restart] Stopping existing backend/frontend if running..."
kill_if_running "$pids_dir/django.pid"
kill_if_running "$pids_dir/expo.pid"
# Fallback best-effort
pkill -f "manage.py runserver" || true
pkill -f "expo start --web" || true

python_bin="$backend_dir/.venv/bin/python"
if [ ! -x "$python_bin" ]; then
  echo "[restart] Backend venv not found. Creating minimal venv with uv ..."
  if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
  uv venv "$backend_dir/.venv"
fi

echo "[restart] Starting backend (Django) ..."
cd "$backend_dir"
nohup "$python_bin" manage.py runserver 0.0.0.0:8000 > "$proj_root/django-8000.log" 2>&1 &
echo $! > "$pids_dir/django.pid"
echo "[restart] Backend PID: $(cat "$pids_dir/django.pid")"

echo "[restart] Starting frontend (Expo web) ..."
cd "$frontend_dir"
# Ensure local deps are installed (idempotent, fast if nothing changed)
npm install --silent
nohup npm run web -- --non-interactive > "$proj_root/expo-web.log" 2>&1 &
echo $! > "$pids_dir/expo.pid"
echo "[restart] Frontend PID: $(cat "$pids_dir/expo.pid")"

echo "[restart] Done. Logs:"
echo "  Backend: $proj_root/django-8000.log"
echo "  Frontend: $proj_root/expo-web.log"





