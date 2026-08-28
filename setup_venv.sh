#!/usr/bin/env bash
#
# Build a virtualenv with everything tof_viewer.py needs, then check it works.
# ./run.sh calls this for you, so you only need it directly to install without
# running, or to rebuild with a different interpreter.
#
#   ./setup_venv.sh                  # create ./.venv
#   ./setup_venv.sh --recreate       # throw the old one away first
#   ./setup_venv.sh --python 3.12    # pick a specific interpreter
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$HERE/.venv"
REQS="$HERE/requirements.txt"
PYTHON=""
RECREATE=0

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m warn:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --recreate|-f) RECREATE=1; shift ;;
        --python|-p)   PYTHON="${2:-}"; [ -n "$PYTHON" ] || die "--python needs a value"; shift 2 ;;
        --python=*)    PYTHON="${1#*=}"; shift ;;
        --help|-h)     awk 'NR>2 && /^#/ { sub(/^# ?/, ""); print; next } NR>2 { exit }' "${BASH_SOURCE[0]}"; exit 0 ;;
        *)             die "unknown option: $1 (try --help)" ;;
    esac
done

[ -f "$REQS" ] || die "$REQS is missing"

# ------------------------------------------------------------------ interpreter

# uv is a lot faster and can fetch an interpreter if the requested one is
# missing, but plain venv+pip is a fine fallback.
if command -v uv >/dev/null 2>&1; then
    BACKEND=uv
else
    BACKEND=pip
    if [ -z "$PYTHON" ]; then
        PYTHON=python3
    fi
    command -v "$PYTHON" >/dev/null 2>&1 || die "no such interpreter: $PYTHON"
fi

# ------------------------------------------------------------------------ venv

if [ -d "$VENV" ] && [ "$RECREATE" -eq 1 ]; then
    say "Removing existing $VENV"
    rm -rf "$VENV"
fi

if [ -d "$VENV" ]; then
    say "Reusing existing venv at $VENV"
else
    say "Creating venv at $VENV${PYTHON:+ (python $PYTHON)}"
    if [ "$BACKEND" = uv ]; then
        uv venv ${PYTHON:+--python "$PYTHON"} "$VENV"
    else
        "$PYTHON" -m venv "$VENV"
    fi
fi

VPY="$VENV/bin/python"
[ -x "$VPY" ] || die "venv looks broken: no $VPY"

# ------------------------------------------------------------------- packages

say "Installing dependencies from requirements.txt"
if [ "$BACKEND" = uv ]; then
    uv pip install --python "$VPY" -r "$REQS"
else
    "$VPY" -m pip install --upgrade pip
    "$VPY" -m pip install -r "$REQS"
fi

# Let run.sh know which requirements.txt this venv was built from.
sha256sum "$REQS" | cut -d' ' -f1 > "$VENV/.requirements.sha256"

# --------------------------------------------------------------------- verify

say "Verifying the install"
# Offscreen so this never pops a window, and so it also works over plain SSH.
QT_QPA_PLATFORM=offscreen "$VPY" - <<'PYCHECK' || die "verification failed, see above"
import sys

print(f"  python      {sys.version.split()[0]}  ({sys.executable})")

import numpy, pyqtgraph as pg, serial
from pyqtgraph.Qt import QtCore, QtWidgets

print(f"  numpy       {numpy.__version__}")
print(f"  pyqtgraph   {pg.__version__}")
print(f"  pyserial    {serial.__version__}")
print(f"  Qt binding  {pg.Qt.QT_LIB} (Qt {QtCore.QT_VERSION_STR})")

try:
    import pyqtgraph.opengl  # noqa: F401
    import OpenGL
    print(f"  PyOpenGL    {OpenGL.__version__}  (3D pane enabled)")
except Exception as exc:
    print(f"  PyOpenGL    unavailable: {exc} -- viewer will run 2D only")

# The colormap and the Qt platform plugin are the two things that tend to be
# missing at runtime rather than at import time, so poke both here.
assert pg.colormap.get("inferno") is not None, "inferno colormap missing"
app = QtWidgets.QApplication([])
app.quit()
print("  Qt platform plugin loads, colormap present")
PYCHECK

# Serial access is the other common stumbling block on Linux.
if ! id -nG | tr ' ' '\n' | grep -qx dialout; then
    warn "you are not in the 'dialout' group, so /dev/ttyUSB* will be unreadable."
    warn "fix with:  sudo usermod -aG dialout $USER   (then log out and back in)"
fi

cat <<EOF

$(say "Done.")

  Everyday use goes through run.sh, which re-runs this setup if it ever
  needs to:

      ./run.sh --demo                 # synthetic data, no hardware
      ./run.sh --list                 # show serial ports
      ./run.sh --port /dev/ttyUSB0

  Or use the venv directly:

      $VENV/bin/python tof_viewer.py --demo
      source $VENV/bin/activate       # then just ./tof_viewer.py
EOF
