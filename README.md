# MirrorTouch — Ultra-Low-Latency Wireless Touch Display (Windows → Samsung Android APK)

Turn your Samsung Android tablet into a **wireless, low-latency touchscreen display** for your Windows laptop using **NVIDIA NVENC H.264 hardware encoding** and **Android MediaCodec hardware decoding**.

## Architecture Diagrams

### 1. High-Level Flow

```mermaid
flowchart LR
    A["Windows लैपटॉप (RTX 3050)"] --> B["DXGI स्क्रीन कैप्चर"]
    B --> C["NVENC H.264 (Low-Latency)"]
    C -->|"5 GHz Hotspot / Direct Wi-Fi"| D["Samsung टैबलेट (डिस्प्ले)"]
    D -->|"टच / क्लिक / स्वाइप (TCP :9999)"| E["Win32 SendInput API"]
    E --> A
```

### 2. Detailed Dual-Channel Flow (Video vs Touch)

```mermaid
flowchart LR
    subgraph Laptop["Windows लैपटॉप"]
        S["स्क्रीन कैप्चर"] --> N["RTX 3050 (NVENC H.264)"]
        W["Win32 SendInput API"] --> OS["Windows क्लिक / स्क्रॉल"]
    end
    subgraph Tablet["Samsung टैबलेट (APK)"]
        M["MediaCodec (GPU डिकोड)"] --> D["फुल-स्क्रीन डिस्प्ले"]
        T["तुम्हारा टच / स्वाइप"]
    end
    N -->|"वीडियो: TCP :9998 (5 GHz Hotspot)"| M
    T -->|"9-byte टच डेटा: TCP :9999"| W
```

## Project Structure

- `MirrorTouch.apk` — Ready-to-install native Android APK (Kotlin + `SurfaceView` + hardware `MediaCodec` H.264 decoder)
- `server/server.py` — Windows streaming & Win32 touch/mouse server (RTX 3050 NVENC + auto-discovery)
- `server/start_server.bat` — One-click launcher for the Windows server
- `server/server_linux.py` — Linux streaming & input server (native Wayland PipeWire portal + GStreamer, or X11 `x11grab` + `xdotool`, plus optional PulseAudio/PipeWire audio)
- `server/install_deps_linux.sh` — Installs Linux dependencies (`ffmpeg`, `xdotool`, `xrandr`, `xdpyinfo`, `pulseaudio-utils`)
- `server/start_server.sh`, `stop_server.sh`, `restart_server.sh`, `status_server.sh` — Linux server management scripts
- `android-app/` — Full Android Studio / Gradle Kotlin source code

## How to Use on Windows (Best Speed — Direct 5 GHz Hotspot)

1. **Turn on Windows Mobile Hotspot** (Settings → Network & internet → Mobile hotspot → Band: **5 GHz**).
2. **Connect your Samsung tablet** to that hotspot (no internet needed!).
3. **Start the server** on your laptop by double-clicking `server/start_server.bat`.
   - Note the IP shown (usually `192.168.137.1` on Windows Hotspot, or your Wi-Fi IP like `192.168.31.74`).
4. **Open MirrorTouch APK** on your Samsung tablet:
   - Tap **Auto-Find Laptop on Wi-Fi** (or type the IP shown by the server).
   - Tap **Connect Fullscreen**.

## How to Use on Linux

### 1. Install dependencies

Supports `apt`, `dnf`, `pacman`, and `zypper`:

```bash
./server/install_deps_linux.sh
```

This installs `ffmpeg`, `xdotool`, `xrandr`, `xdpyinfo`, and `pulseaudio-utils` (optional, works with PipeWire via `pipewire-pulse`).

### 2. Verify your environment

```bash
python3 server/server_linux.py --check
```

This prints your detected display, session type, screen resolution, FFmpeg availability, selected encoder (`h264_nvenc` → `h264_vaapi` → `libx264`), `xdotool`, and `parecord`.

### 3. Run and manage the server

```bash
# Start in the foreground (Ctrl+C to stop)
./server/start_server.sh

# Start in the background (logs to server/server.log, PID in server/.server.pid)
./server/start_server.sh --background

# Check status, listening ports, and recent logs
./server/status_server.sh

# Restart in the background
./server/restart_server.sh

# Stop the server
./server/stop_server.sh
```

### 4. Useful options

Extra flags passed to `./server/start_server.sh` are forwarded to `server/server_linux.py`:

```bash
./server/start_server.sh --fps 60 --bitrate 10M --encoder auto --display :0
```

| Flag | Default | Description |
| --- | --- | --- |
| `--host` | `0.0.0.0` | Address to bind all server sockets |
| `--backend` | `auto` | `auto`, `wayland` (PipeWire portal + RemoteDesktop), or `x11` (`x11grab` + `xdotool`) (env: `MIRRORTOUCH_BACKEND`) |
| `--fps` | `60` | Target capture/stream frame rate (env: `MIRRORTOUCH_FPS`) |
| `--bitrate` | `8M` | Target H.264 bitrate (env: `MIRRORTOUCH_BITRATE`) |
| `--encoder` | `auto` | X11 encoder: `auto`, `h264_nvenc`, `h264_vaapi`, or `libx264` (env: `MIRRORTOUCH_ENCODER`) |
| `--display` | `$DISPLAY` or `:0` | X11 display to capture (env: `MIRRORTOUCH_DISPLAY`) |
| `--check` | — | Check dependencies, detected backend, and local IP(s) and exit |

> **Wayland note:** On GNOME/KDE Wayland, `server_linux.py` automatically uses `xdg-desktop-portal` (`ScreenCast` + `RemoteDesktop` + PipeWire + GStreamer `x264enc`) instead of `x11grab`, which hangs on Wayland. Approve the **Share Screen / Remote Interaction** dialog on your desktop the first time your phone connects.

> **Firewall note:** Allow TCP ports `9994`–`9999` and UDP port `9997` on your local network (e.g., `sudo ufw allow 9994:9999/tcp && sudo ufw allow 9997/udp`).

### 5. Connect from the Android app

Open **MirrorTouch APK** on your phone/tablet on the same Wi-Fi/hotspot, tap **Auto-Find Laptop on Wi-Fi** (or type the exact IP printed by the server, e.g. `192.168.1.8`), and tap **Connect Fullscreen**.

## Troubleshooting: Unable to Connect with Phone

1. **Check the server is running and listening:**
   - Linux: `./server/status_server.sh` (verify ports `9994`–`9999` are listed).
   - Windows: Confirm the `start_server.bat` window is open and shows `TCP :9998` and `TCP :9999`.
2. **Use the exact laptop IP printed by the server:**
   - The app defaults to `192.168.137.1` (Windows Mobile Hotspot). On regular Wi-Fi or Linux, your IP is usually different (e.g. `192.168.1.8`).
   - Run `python3 server/server_linux.py --check` on Linux or check the server startup banner to copy the right IP.
3. **Both devices must be on the same network:**
   - Make sure your phone is **not** on mobile data and **not** on a guest Wi-Fi with AP/client isolation.
   - For the lowest latency, connect your phone directly to your laptop's Wi-Fi hotspot.
4. **Allow ports through the firewall:**
   - Linux (`ufw`): `sudo ufw allow 9994:9999/tcp && sudo ufw allow 9997/udp`
   - Linux (`firewalld`): `sudo firewall-cmd --add-port=9994-9999/tcp --add-port=9997/udp --permanent && sudo firewall-cmd --reload`
   - Windows: Allow `python.exe` on **Private** networks in Windows Defender Firewall.
5. **Auto-Find doesn't find the laptop:**
   - Some routers block UDP broadcast (`255.255.255.255:9997`). Type the laptop IP manually and tap **Connect Fullscreen**.
6. **Connects but shows a black screen on Linux Wayland:**
   - Approve the desktop **Share Screen** prompt that appears on your laptop when the phone connects.
   - Force Wayland portal backend explicitly if needed: `./server/restart_server.sh --backend wayland`.
   - Ensure GStreamer PipeWire plugins are installed (`pipewiresrc`, `x264enc`, `h264parse`, `appsink`) — check with `python3 server/server_linux.py --check`.
7. **Quick network test from the phone/laptop:**
   - Open `http://<YOUR_LAPTOP_IP>:9994/version` in your phone's browser. If you see JSON (`versionCode`, `versionName`), your phone can reach the server over the network.

## Touch Controls (Built into APK)

- **Single tap / drag** → Left click / drag on laptop
- **Long press** → Right click
- **Two-finger swipe up/down** → Scroll wheel
- **Top-right `X` button** → Disconnect and return to connection screen

## Ports Used (Local Network Only)

- **TCP `9998`** — H.264 video stream (RTX 3050 NVENC → Android `MediaCodec`)
- **TCP `9999`** — Binary 9-byte touch/input events (Tablet → Win32 `SendInput`)
- **UDP `9997`** — Auto-discovery (`TOUCHLINK_PING` / `TOUCHLINK_PONG`)

> If Windows Firewall blocks the connection, allow Python on Private networks.
