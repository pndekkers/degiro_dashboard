#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PORT="${PORT:-5055}"
FLASK_DEBUG="${FLASK_DEBUG:-1}"
export PORT
export FLASK_DEBUG
exec .venv/bin/python -m portfolio_dashboard.app
