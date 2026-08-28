#!/usr/bin/env bash
#
# Single entry point: build the venv if it isn't there yet, then run the viewer.
# Every argument is passed straight through to tof_viewer.py.
#
#   ./run.sh --demo                  # synthetic data, no hardware
#   ./run.sh --list                  # show serial ports
#   ./run.sh --port /dev/ttyACM0
#   ./run.sh --recreate --demo       # rebuild the venv first, then run
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$HERE/.venv"
VPY="$VENV/bin/python"
VIEWER="$HERE/tof_viewer.py"
SETUP="$HERE/setup_venv.sh"
REQS="$HERE/requirements.txt"
STAMP="$VENV/.requirements.sha256"

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m warn:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

[ -f "$VIEWER" ] || die "$VIEWER is missing"

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
    awk 'NR>2 && /^#/ { sub(/^# ?/, ""); print; next } NR>2 { exit }' "${BASH_SOURCE[0]}"
    echo "Options below are handled by tof_viewer.py:"
    echo
    [ -x "$VPY" ] && exec "$VPY" "$VIEWER" --help
    exit 0
fi

# --recreate is ours; everything else belongs to the viewer.
RECREATE=0
ARGS=()
for arg in "$@"; do
    case "$arg" in
        --recreate|--setup) RECREATE=1 ;;
        *) ARGS+=("$arg") ;;
    esac
done
set -- ${ARGS[@]+"${ARGS[@]}"}

# ------------------------------------------------------------- ensure the venv

# Re-install when requirements.txt has changed since the venv was built, so
# editing that file is enough to pick up a new dependency.
want_hash=""
[ -f "$REQS" ] && want_hash="$(sha256sum "$REQS" | cut -d' ' -f1)"

if [ "$RECREATE" -eq 1 ]; then
    reason="--recreate requested"
elif [ ! -x "$VPY" ]; then
    reason="no venv at $VENV"
elif [ -n "$want_hash" ] && [ "$(cat "$STAMP" 2>/dev/null || true)" != "$want_hash" ]; then
    reason="requirements.txt changed since the venv was built"
else
    reason=""
fi

if [ -n "$reason" ]; then
    say "Setting up the venv ($reason)"
    [ -x "$SETUP" ] || die "$SETUP is missing or not executable"
    if [ "$RECREATE" -eq 1 ]; then
        "$SETUP" --recreate
    else
        "$SETUP"
    fi
    echo
fi

[ -x "$VPY" ] || die "still no interpreter at $VPY"

# ------------------------------------------------------------ port sanity check

# tof_viewer.py only reports a bad port in the status bar, which is easy to
# miss, so say something up front while the terminal still has your attention.
check_port=1
port="/dev/ttyUSB0"
prev=""
for arg in "$@"; do
    case "$arg" in
        --demo|--list|-h|--help) check_port=0 ;;
        --port=*)                port="${arg#*=}" ;;
        *) [ "$prev" = "--port" ] && port="$arg" ;;
    esac
    prev="$arg"
done

if [ "$check_port" -eq 1 ] && [ ! -e "$port" ]; then
    warn "$port does not exist. Ports currently attached:"
    # Drop the three dozen motherboard ttyS* stubs, which are never the sensor,
    # unless that would leave nothing at all to show.
    ports="$("$VPY" "$VIEWER" --list 2>/dev/null || true)"
    real="$(printf '%s\n' "$ports" | awk -F'\t' 'NF > 1 && $2 != "n/a"')"
    printf '%s\n' "${real:-${ports:-  (none)}}" | sed 's/^/    /' >&2
    warn "pass --port <device>, or --demo to run without hardware."
elif [ "$check_port" -eq 1 ] && [ ! -r "$port" ]; then
    warn "$port exists but is not readable by you (dialout group?)."
fi

# ------------------------------------------------------------------------- go

say "Running: tof_viewer.py $*"
exec "$VPY" "$VIEWER" "$@"
