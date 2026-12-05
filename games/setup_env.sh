#!/usr/bin/env bash
# Agentic Squid Game - one-time environment setup (Mac/Linux, for teammates).
# Creates .venv with Python 3.13 (or the newest python3 available) and installs requirements.
set -e
cd "$(dirname "$0")"
PY=""
for c in python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
[ -z "$PY" ] && { echo "Python 3 not found. Install Python 3.13 from python.org."; exit 1; }
echo "Using $($PY --version)"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip --quiet
.venv/bin/python -m pip install -r requirements.txt
echo
echo "Done. Next time:  source .venv/bin/activate"
echo "                  export ANTHROPIC_API_KEY=sk-ant-..."
echo "                  python red_light_green_light.py --agents agents.json --players 8"
