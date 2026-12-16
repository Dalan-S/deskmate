#!/usr/bin/env bash
# Deskmate launcher for macOS / Linux.  chmod +x start-mac-linux.sh && ./start-mac-linux.sh
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python)
if [ -z "$PY" ]; then echo "Python 3.9+ is required."; exit 1; fi
if ! "$PY" -c "import pyautogui, PIL, mss" 2>/dev/null; then
  echo "Installing the optional desktop-control packages (one time)..."
  "$PY" -m pip install --user --quiet pyautogui pillow mss 2>/dev/null || "$PY" -m pip install --user --quiet --break-system-packages pyautogui pillow mss
fi
exec "$PY" run.py "$@"
