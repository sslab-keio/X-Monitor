#!/bin/bash
set -eu
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import matplotlib' 2>/dev/null; then
  .venv/bin/python -m pip install matplotlib
fi

exec .venv/bin/python figures/monitoring_interference.py "$@"
