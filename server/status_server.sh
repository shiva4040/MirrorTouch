#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/.server.pid"
LOG_FILE="$SCRIPT_DIR/server.log"

RUNNING=0
if [[ -f "$PID_FILE" ]]; then
    PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
        echo "Status : RUNNING (PID $PID)"
        RUNNING=1
    else
        echo "Status : STOPPED (stale PID file found)"
    fi
else
    PIDS="$(pgrep -f "python[0-9.]* .*server_linux\.py" || true)"
    if [[ -n "$PIDS" ]]; then
        echo "Status : RUNNING (PID(s): $PIDS)"
        RUNNING=1
    else
        echo "Status : STOPPED"
    fi
fi

if [[ "$RUNNING" -eq 1 ]] && command -v ss >/dev/null 2>&1; then
    echo ""
    echo "Listening ports:"
    ss -tulpn 2>/dev/null | grep -E ":(999[4-9])\b" || echo "  (none detected yet)"
fi

if [[ -f "$LOG_FILE" ]]; then
    echo ""
    echo "Recent logs ($LOG_FILE):"
    tail -n 15 "$LOG_FILE"
fi
