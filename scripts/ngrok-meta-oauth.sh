#!/usr/bin/env bash
# Expose local uvicorn (port 8000) over HTTPS for Meta Facebook Login.
# Meta blocks OAuth when redirect URIs use http:// (non-localhost apps in Live mode).
set -euo pipefail

PORT="${1:-8000}"

if ! command -v ngrok >/dev/null 2>&1; then
  echo "ngrok is not installed."
  echo "  brew install ngrok/ngrok/ngrok"
  echo "  or https://ngrok.com/download"
  exit 1
fi

echo "Starting ngrok on port ${PORT}..."
echo ""
echo "After ngrok starts, copy the https://…. URL and update .env:"
echo "  PUBLIC_BASE_URL=https://YOUR-SUBDOMAIN.ngrok-free.app"
echo "  META_REDIRECT_URI=https://YOUR-SUBDOMAIN.ngrok-free.app/auth/meta/callback"
echo ""
echo "Then in Meta Developer Console → Facebook Login → Settings, add the same"
echo "Valid OAuth Redirect URI, restart uvicorn, and open the app ONLY via the HTTPS URL."
echo ""

exec ngrok http "$PORT"
