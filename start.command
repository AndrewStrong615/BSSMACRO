#!/bin/bash
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi
# Updates BSSMacro from GitHub (keeping your settings), then opens it.
.venv/bin/python -m bssmacro launch
