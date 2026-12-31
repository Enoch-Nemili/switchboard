#!/usr/bin/env bash
# Compares three ways of sharing work between three real AI servers on this Mac.
#   bash run.sh check    a quick go, to see that everything works (a few minutes, plus a 1 GB download the first time)
#   bash run.sh          the real comparison (about 30 minutes). Close heavy apps first.
set -euo pipefail
cd "$(dirname "$0")"
PY=""; for p in python3.12 python3.13 python3.11 python3.10 python3; do
  if command -v $p >/dev/null && $p -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY=$p; break; fi; done
[[ -n "$PY" ]] || { echo "Python 3.10 or newer is needed. Install it with: brew install python@3.12"; exit 1; }
if ! command -v llama-server >/dev/null; then
  command -v brew >/dev/null || { echo "llama.cpp is needed. Install Homebrew from brew.sh, then run this again."; exit 1; }
  echo "Installing llama.cpp, which runs the AI servers"; brew install -q llama.cpp
fi
if [[ ! -f .venv/ready ]]; then echo "Setting up (once)"; "$PY" -m venv .venv; .venv/bin/pip install -q --upgrade pip; .venv/bin/pip install -q -e .; touch .venv/ready; fi
for p in 8460 8461 8462 8463; do ! (exec 3<>/dev/tcp/127.0.0.1/$p) 2>/dev/null || { echo "Something is already using port $p. Close it and run this again."; exit 1; }; done
command -v caffeinate >/dev/null && { caffeinate -i -w $$ & }
if [[ "${1:-}" == check ]]; then .venv/bin/switchboard bench --quick; echo; echo "It works. Now run it without the word check."; else .venv/bin/switchboard bench; fi
