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
- `android-app/` — Full Android Studio / Gradle Kotlin source code

## How to Use (Best Speed — Direct 5 GHz Hotspot)

1. **Turn on Windows Mobile Hotspot** (Settings → Network & internet → Mobile hotspot → Band: **5 GHz**).
2. **Connect your Samsung tablet** to that hotspot (no internet needed!).
3. **Start the server** on your laptop by double-clicking `server/start_server.bat`.
   - Note the IP shown (usually `192.168.137.1` on Windows Hotspot, or your Wi-Fi IP like `192.168.31.74`).
4. **Open MirrorTouch APK** on your Samsung tablet:
   - Tap **Auto-Find Laptop on Wi-Fi** (or type the IP shown by the server).
   - Tap **Connect Fullscreen**.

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
