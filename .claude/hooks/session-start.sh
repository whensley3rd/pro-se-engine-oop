#!/bin/bash
# Cloud-session setup so `python tools/validate_boundaries.py` and
# `python -m pytest` work from the first prompt. Local sessions skip it.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

cd "$CLAUDE_PROJECT_DIR"

# Python 3.12 matches CI (.github/workflows/validate-project.yml) and is the
# interpreter the container's python3-tk package serves.
PY=python3.12
if ! "$PY" -c "import tkinter" 2>/dev/null; then
  apt-get update -q >/dev/null
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-tk >/dev/null
fi

if [ ! -x .venv/bin/python ]; then
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install -q --disable-pip-version-check -e ".[dev]"

# Tk tests need a display; run a virtual one for the session.
DISPLAY_NUM=99
if ! pgrep -f "Xvfb :$DISPLAY_NUM" >/dev/null 2>&1; then
  nohup Xvfb ":$DISPLAY_NUM" -screen 0 1280x1024x24 >/dev/null 2>&1 &
fi

if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  {
    echo "export PATH=\"$CLAUDE_PROJECT_DIR/.venv/bin:\$PATH\""
    echo "export DISPLAY=:$DISPLAY_NUM"
  } >> "$CLAUDE_ENV_FILE"
fi
