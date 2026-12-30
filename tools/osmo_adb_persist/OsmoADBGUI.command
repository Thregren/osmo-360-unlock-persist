#!/bin/bash
# Double-click launcher for macOS Finder.
# Finds a Python >= 3.10 interpreter that has tkinter and starts the GUI.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
GUI="$HERE/osmo_adb_persist_gui.py"
PY="${OSMO_PYTHON:-}"

if [ -z "$PY" ]; then
  for cand in \
    /Users/thregren/.local/bin/python3.12 \
    python3.12 \
    /opt/homebrew/bin/python3.12 \
    /usr/local/bin/python3.12 \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    /usr/bin/python3
  do
    if command -v "$cand" >/dev/null 2>&1 && \
       "$cand" -c 'import sys, tkinter; assert sys.version_info >= (3, 10)' >/dev/null 2>&1
    then
      PY="$cand"
      break
    fi
  done
fi

if [ -z "$PY" ]; then
  osascript -e 'display alert "需要 Python 3.10+ 与 tkinter" message "请安装 python.org 的 Python 3.12，或执行 brew install python@3.12 python-tk@3.12；也可设置 OSMO_PYTHON。"' >/dev/null 2>&1 || true
  echo "ERROR: need Python 3.10+ with tkinter; install python.org Python 3.12 or set OSMO_PYTHON." >&2
  exit 1
fi

export OSMO_PYTHON="$PY"
exec "$PY" "$GUI" "$@"
