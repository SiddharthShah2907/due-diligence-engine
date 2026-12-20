#!/usr/bin/env bash
# Launch ATLAS. Settings in .env (EDGAR_IDENTITY, optional API keys) are read by the app itself
# (python-dotenv), so values containing spaces need no shell quoting.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="${PYTHONPATH:-}:$(pwd)"
exec streamlit run atlas/ui/app.py "$@"
