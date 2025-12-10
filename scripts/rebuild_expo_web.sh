#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
proj_root="$(cd "$script_dir/.." && pwd)"
frontend_dir="$proj_root/frontend"

echo "[expo] Re-exporting and rebuilding Expo web app..."
cd "$frontend_dir"
npm install --silent
rm -rf dist
npx --yes expo export --platform web --output-dir dist --clear

echo "[expo] Build complete at: $frontend_dir/dist"

# Optional: deploy using EAS Update (requires EAS setup and auth)
npx --yes eas-cli@latest deploy --prod --non-interactive



