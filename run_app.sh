#!/usr/bin/env bash
# Launch ATLAS. Loads .env if present (EDGAR_IDENTITY, optional API keys).
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi
export PYTHONPATH="${PYTHONPATH:-}:$(pwd)"
exec streamlit run atlas/ui/app.py "$@"
