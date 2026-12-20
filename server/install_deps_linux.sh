#!/usr/bin/env bash
set -euo pipefail

echo "Installing MirrorTouch Linux server dependencies..."

if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y ffmpeg xdotool x11-xserver-utils x11-utils pulseaudio-utils
elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y ffmpeg xdotool xrandr xdpyinfo pulseaudio-utils
elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed ffmpeg xdotool xorg-xrandr xorg-xdpyinfo libpulse
elif command -v zypper >/dev/null 2>&1; then
    sudo zypper install -y ffmpeg xdotool xrandr xdpyinfo pulseaudio-utils
else
    echo "ERROR: Unsupported package manager. Please install manually:" >&2
    echo "  - ffmpeg" >&2
    echo "  - xdotool" >&2
    echo "  - xrandr / xdpyinfo" >&2
    echo "  - pulseaudio-utils (optional, for audio/mic streaming)" >&2
    exit 1
fi

echo "Done! Verify with:"
echo "  python3 $(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/server_linux.py --check"
