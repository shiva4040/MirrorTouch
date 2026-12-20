#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/.server.pid"

STOPPED=0

if [[ -f "$PID_FILE" ]]; then
    PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
        echo "Stopping MirrorTouch server (PID $PID)..."
        kill -TERM "$PID" 2>/dev/null || true
        for _ in $(seq 1 10); do
            if ! kill -0 "$PID" 2>/dev/null; then
                break
            fi
            sleep 0.2
        done
        if kill -0 "$PID" 2>/dev/null; then
            echo "Force killing PID $PID..."
            kill -KILL "$PID" 2>/dev/null || true
        fi
        STOPPED=1
    fi
    rm -f "$PID_FILE"
fi

if [[ "$STOPPED" -eq 0 ]]; then
    if pgrep -f "python[0-9.]* .*server_linux\.py" >/dev/null 2>&1; then
        echo "Stopping running server_linux.py process(es)..."
        pkill -TERM -f "python[0-9.]* .*server_linux\.py" || true
        STOPPED=1
    fi
fi

if [[ "$STOPPED" -eq 1 ]]; then
    echo "MirrorTouch server stopped."
else
    echo "MirrorTouch server is not running."
fi
