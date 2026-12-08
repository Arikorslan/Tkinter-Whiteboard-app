#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --name Boardly main.py
echo "Built dist/Boardly"
