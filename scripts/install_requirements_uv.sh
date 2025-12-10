#!/usr/bin/env bash
set -euo pipefail

# Determine project directories
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
proj_root="$(cd "$script_dir/.." && pwd)"
backend_dir="$proj_root/backend"

echo "[uv] Ensuring uv is installed..."
if ! command -v uv >/dev/null 2>&1; then
  echo "[uv] Installing uv to ~/.local/bin ..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

UV_BIN="${UV_BIN:-$(command -v uv || true)}"
if [ -z "${UV_BIN}" ]; then
  echo "[uv] ERROR: uv not found after installation attempt." >&2
  exit 1
fi

echo "[uv] Creating/using venv at $backend_dir/.venv ..."
"$UV_BIN" venv "$backend_dir/.venv"

echo "[uv] Installing backend requirements with uv pip ..."
"$UV_BIN" pip install -r "$backend_dir/requirements.txt" -p "$backend_dir/.venv/bin/python"

echo "[uv] Done."





