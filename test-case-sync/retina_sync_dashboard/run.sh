#!/usr/bin/env sh
# Allure <-> RETINA Sync Dashboard - macOS/Linux launcher.
set -e
cd "$(dirname "$0")/.."
exec python3 -m retina_sync_dashboard --open "$@"
