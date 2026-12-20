#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_PY="$SCRIPT_DIR/server_linux.py"
PID_FILE="$SCRIPT_DIR/.server.pid"
LOG_FILE="$SCRIPT_DIR/server.log"

BACKGROUND=0
EXTRA_ARGS=()

for arg in "$@"; do
    case "$arg" in
        -d|--background)
            BACKGROUND=1
            ;;
        *)
            EXTRA_ARGS+=("$arg")
            ;;
    esac
done

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 not found." >&2
    exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "ERROR: ffmpeg not found." >&2
    echo "Install dependencies first with: $SCRIPT_DIR/install_deps_linux.sh" >&2
    exit 1
fi

if ! command -v xdotool >/dev/null 2>&1; then
    echo "WARNING: xdotool not found. Touch/mouse/keyboard input will be disabled." >&2
    echo "         Run $SCRIPT_DIR/install_deps_linux.sh to install it." >&2
fi

if [[ "${XDG_SESSION_TYPE:-}" == "wayland" ]]; then
    echo "INFO: Wayland session detected. Using native desktop portal (PipeWire) backend when available." >&2
    echo "      Approve the 'Share Screen' dialog on the first phone connection." >&2
fi

export DISPLAY="${DISPLAY:-:0}"

if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "MirrorTouch server is already running (PID $OLD_PID)."
        echo "Use $SCRIPT_DIR/status_server.sh or $SCRIPT_DIR/restart_server.sh."
        exit 0
    fi
    rm -f "$PID_FILE"
fi

if [[ "$BACKGROUND" -eq 1 ]]; then
    nohup python3 -u "$SERVER_PY" "${EXTRA_ARGS[@]}" >"$LOG_FILE" 2>&1 &
    NEW_PID=$!
    echo "$NEW_PID" >"$PID_FILE"
    sleep 0.5
    if kill -0 "$NEW_PID" 2>/dev/null; then
        echo "MirrorTouch server started in background (PID $NEW_PID)."
        echo "Logs: $LOG_FILE"
    else
        rm -f "$PID_FILE"
        echo "ERROR: Server failed to start. Recent logs:" >&2
        tail -n 20 "$LOG_FILE" >&2 || true
        exit 1
    fi
else
    echo "Starting MirrorTouch Linux Server (Ctrl+C to stop)..."
    exec python3 -u "$SERVER_PY" "${EXTRA_ARGS[@]}"
fi
