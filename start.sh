#!/usr/bin/env bash
# Bumperline for Linux and macOS. The first run creates a private Python environment and installs what's needed.
#   ./start.sh           run it here, printing everything; the control panel is at http://127.0.0.1:8421/
#   ./start.sh --open    ... and open the control panel in a browser window
cd "$(dirname "$0")" || exit 1
PY=${PYTHON:-python3}
say() { printf '%s\n' "$*"; }
if ! command -v "$PY" >/dev/null 2>&1; then
  say "Python 3 isn't installed."
  say "  Debian / Ubuntu / Mint:  sudo apt install python3 python3-venv"
  say "  Fedora:                  sudo dnf install python3"
  say "  macOS:                   install it from https://www.python.org/downloads/ (or: brew install python)"
  exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  say "Bumperline needs Python 3.10 or newer; this is $("$PY" -c 'import sys; print(sys.version.split()[0])')."
  say "Install a newer Python (or run with PYTHON=python3.12 ./start.sh)."
  exit 1
fi
if [ -d .venv ] && ! .venv/bin/python -c 'import sys' >/dev/null 2>&1; then
  say "The Python environment is damaged (Python was upgraded?); setting it up again..."
  rm -rf .venv
fi
if [ ! -x .venv/bin/python ]; then
  say "Setting up Bumperline's Python environment (only the first time)..."
  if ! "$PY" -m venv .venv; then
    rm -rf .venv
    say "Python's venv module is missing. Install it, then run this again:"
    say "  Debian / Ubuntu / Mint:  sudo apt install python3-venv"
    exit 1
  fi
fi
# packages are only (re)installed when requirements.txt changed since the last successful install
if ! cmp -s requirements.txt .venv/requirements.installed; then
  say "Installing what Bumperline needs (a few minutes the first time; needs the internet)..."
  if .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt; then
    cp requirements.txt .venv/requirements.installed
  else
    say "Some packages could not be installed together; trying them one at a time (the app runs without the ones that fail)."
    grep -v '^[[:space:]]*#' requirements.txt | while read -r pkg; do
      [ -n "$pkg" ] && { .venv/bin/python -m pip install --disable-pip-version-check -q "$pkg" || say "  couldn't install $pkg"; }
    done
    .venv/bin/python -c 'import PIL' 2>/dev/null || { say "Pillow couldn't be installed, so Bumperline can't run. Check the internet connection and try again."; exit 1; }
  fi
fi
exec .venv/bin/python broadcast.py "$@"
