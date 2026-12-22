"""
MirrorTouch Windows Server
Ultra-low-latency wireless H.264 screen streaming (NVIDIA NVENC) + Win32 touch/mouse control.
"""

import ctypes
import ctypes.wintypes
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import glob

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
VIDEO_PORT = 9998
INPUT_PORT = 9999
AUDIO_PORT = 9996
MIC_PORT = 9995
UPDATE_PORT = 9994
DISCOVERY_PORT = 9997
FPS = 60
BITRATE = "4M"
KEEP_HOTSPOT_ON = True
HOTSPOT_CHECK_INTERVAL = 30  # seconds (keeps Windows Mobile Hotspot always ON)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Binary input packet format: >BHHhh (1 + 2 + 2 + 2 + 2 = 9 bytes)
INPUT_STRUCT = struct.Struct(">BHHhh")
EVT_MOVE = 0
EVT_DOWN = 1
EVT_UP = 2
EVT_RIGHT_CLICK = 3
EVT_SCROLL = 4
EVT_KEY = 5
EVT_UNICODE = 6  # UTF-16 code unit in nx for direct tablet keyboard typing
EVT_KEY_DOWN = 7
EVT_KEY_UP = 8
EVT_REL_MOVE = 9  # Relative mouse delta (dx, dy) for 3D games like Minecraft
EVT_KEY_COMBO = 10  # Modifier VK in nx, key VK in ny (e.g. Ctrl+C, Alt+Tab)
EVT_DOWN_HERE = 11  # Left button down at current cursor position (real touchpad mode)
EVT_UP_HERE = 12  # Left button up at current cursor position (real touchpad mode)
EVT_RIGHT_CLICK_HERE = 13  # Right click at current cursor position (real touchpad mode)

# ---------------------------------------------------------------------------
# Windows DPI awareness & Win32 SendInput
# ---------------------------------------------------------------------------
user32 = ctypes.windll.user32

def enable_dpi_awareness():
    try:
        # Per-monitor DPI aware v2 (-4)
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass

enable_dpi_awareness()

def get_screen_size():
    w = user32.GetSystemMetrics(0)  # SM_CXSCREEN
    h = user32.GetSystemMetrics(1)  # SM_CYSCREEN
    return w, h

def get_virtual_screen():
    x = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    y = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    w = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
    h = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    return x, y, w, h

# SendInput structures
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.wintypes.DWORD), ("u", _INPUT_UNION)]

def _send_mouse(dx, dy, flags, mouse_data=0):
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=mouse_data, dwFlags=flags, time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def _send_key(vk):
    scan = user32.MapVirtualKeyW(vk, 0)
    down = INPUT(type=INPUT_KEYBOARD)
    down.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0, time=0, dwExtraInfo=None)
    up = INPUT(type=INPUT_KEYBOARD)
    up.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)
    arr = (INPUT * 2)(down, up)
    user32.SendInput(2, arr, ctypes.sizeof(INPUT))

def _send_key_state(vk, is_up=False):
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_KEYUP if is_up else 0
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def _send_key_combo(mod_vk, key_vk):
    _send_key_state(mod_vk, False)
    _send_key_state(key_vk, False)
    time.sleep(0.015)
    _send_key_state(key_vk, True)
    _send_key_state(mod_vk, True)

def _send_unicode(code_unit):
    down = INPUT(type=INPUT_KEYBOARD)
    down.ki = KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None)
    up = INPUT(type=INPUT_KEYBOARD)
    up.ki = KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)
    arr = (INPUT * 2)(down, up)
    user32.SendInput(2, arr, ctypes.sizeof(INPUT))

def move_mouse_norm(nx, ny):
    # nx, ny in 0..65535 -> hardware-level absolute SendInput event
    # Works universally for desktop drag boxes, text selection, browsers, and games!
    ax = max(0, min(65535, int(nx)))
    ay = max(0, min(65535, int(ny)))
    _send_mouse(ax, ay, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
    sw, sh = get_screen_size()
    px = max(0, min(sw - 1, int((ax / 65535.0) * (sw - 1))))
    py = max(0, min(sh - 1, int((ay / 65535.0) * (sh - 1))))
    return px, py

_input_log_count = 0

def handle_input_event(evt_type, nx, ny, dx, dy):
    global _input_log_count
    if _input_log_count < 8 and evt_type in (EVT_DOWN, EVT_RIGHT_CLICK, EVT_SCROLL):
        _input_log_count += 1
        print(f"[Input] evt={evt_type} norm=({nx},{ny}) delta=({dx},{dy})")
    if evt_type == EVT_MOVE:
        move_mouse_norm(nx, ny)
    elif evt_type == EVT_DOWN:
        move_mouse_norm(nx, ny)
        _send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
    elif evt_type == EVT_UP:
        move_mouse_norm(nx, ny)
        _send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
    elif evt_type == EVT_RIGHT_CLICK:
        move_mouse_norm(nx, ny)
        _send_mouse(0, 0, MOUSEEVENTF_RIGHTDOWN)
        time.sleep(0.02)
        _send_mouse(0, 0, MOUSEEVENTF_RIGHTUP)
    elif evt_type == EVT_SCROLL:
        if dy != 0:
            _send_mouse(0, 0, MOUSEEVENTF_WHEEL, ctypes.wintypes.DWORD(dy))
        if dx != 0:
            _send_mouse(0, 0, MOUSEEVENTF_HWHEEL, ctypes.wintypes.DWORD(dx))
    elif evt_type == EVT_KEY:
        _send_key(nx)
    elif evt_type == EVT_UNICODE:
        _send_unicode(nx)
    elif evt_type == EVT_KEY_DOWN:
        _send_key_state(nx, False)
    elif evt_type == EVT_KEY_UP:
        _send_key_state(nx, True)
    elif evt_type == EVT_REL_MOVE:
        _send_mouse(dx, dy, MOUSEEVENTF_MOVE)
    elif evt_type == EVT_KEY_COMBO:
        _send_key_combo(nx, ny)
    elif evt_type == EVT_DOWN_HERE:
        _send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
    elif evt_type == EVT_UP_HERE:
        _send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
    elif evt_type == EVT_RIGHT_CLICK_HERE:
        _send_mouse(0, 0, MOUSEEVENTF_RIGHTDOWN)
        time.sleep(0.02)
        _send_mouse(0, 0, MOUSEEVENTF_RIGHTUP)

# ---------------------------------------------------------------------------
# FFmpeg discovery & command builder
# ---------------------------------------------------------------------------
def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    # Check WinGet package directory in case PATH hasn't refreshed in current shell
    local_app = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "ffmpeg.exe"),
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    ]
    for pat in patterns:
        matches = glob.glob(pat, recursive=True)
        if matches:
            return matches[0]
    return None

def build_ffmpeg_cmd(ffmpeg_exe, width, height, encoder="nvenc", use_ddagrab=False):
    # Ensure even dimensions for H.264 yuv420p
    w = width - (width % 2)
    h = height - (height % 2)

    if use_ddagrab:
        # DXGI Desktop Duplication (GPU VRAM capture — Sunshine/Parsec style)
        input_args = [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel", "warning",
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-f", "lavfi",
            "-i", f"ddagrab=output_idx=0:framerate={FPS}:draw_mouse=0",
            "-an",
            "-vf", f"hwdownload,format=bgra,scale={w}:{h}",
        ]
    else:
        # GDI grab fallback (compatible with all laptops, including no-GPU PCs)
        input_args = [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel", "warning",
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-f", "gdigrab",
            "-framerate", str(FPS),
            "-draw_mouse", "0",
            "-offset_x", "0",
            "-offset_y", "0",
            "-video_size", f"{w}x{h}",
            "-i", "desktop",
            "-an",
            "-vf", f"scale={w}:{h}",
        ]

    base = input_args

    if encoder == "nvenc":
        enc = [
            "-c:v", "h264_nvenc",
            "-preset", "p1",
            "-tune", "ull",
            "-profile:v", "main",
            "-pix_fmt", "yuv420p",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-rc", "vbr",
            "-cq", "19",
            "-qmin", "16",
            "-qmax", "22",
            "-b:v", "10M",
            "-maxrate", "12M",
            "-bufsize", "2M",
            "-g", "60",
            "-bf", "0",
            "-zerolatency", "1",
            "-forced-idr", "1",
            "-aud", "1",
        ]
    elif encoder == "qsv":
        # Intel QuickSync hardware encoder (fast on Intel iGPU laptops with no NVIDIA)
        enc = [
            "-c:v", "h264_qsv",
            "-preset", "veryfast",
            "-look_ahead", "0",
            "-async_depth", "1",
            "-profile:v", "main",
            "-pix_fmt", "nv12",
            "-b:v", "8M",
            "-maxrate", "10M",
            "-bufsize", "2M",
            "-g", "60",
            "-bf", "0",
        ]
    elif encoder == "amf":
        # AMD AMF hardware encoder (fast on AMD Radeon / Ryzen iGPU laptops)
        enc = [
            "-c:v", "h264_amf",
            "-usage", "ultralowlatency",
            "-quality", "speed",
            "-rc", "vbr_latency",
            "-b:v", "8M",
            "-maxrate", "10M",
            "-bufsize", "2M",
            "-g", "60",
            "-bf", "0",
            "-pix_fmt", "yuv420p",
        ]
    else:
        # Ultra-fast zero-latency multithreaded CPU libx264 (no GPU required)
        enc = [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-profile:v", "main",
            "-pix_fmt", "yuv420p",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-threads", "0",
            "-crf", "22",
            "-maxrate", "10M",
            "-bufsize", "2M",
            "-g", "60",
            "-bf", "0",
            "-x264-params", "repeat-headers=1:scenecut=0:sync-lookahead=0:rc-lookahead=0:sliced-threads=1:slices=4",
        ]

    return base + enc + ["-f", "h264", "pipe:1"]

def _test_encoder(ffmpeg_exe, codec_name):
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
             "-c:v", codec_name, "-f", "null", "-"],
            capture_output=True,
            timeout=5,
            creationflags=_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception:
        return False

def detect_best_encoder(ffmpeg_exe):
    if _test_encoder(ffmpeg_exe, "h264_nvenc"):
        return "nvenc"
    if _test_encoder(ffmpeg_exe, "h264_qsv"):
        return "qsv"
    if _test_encoder(ffmpeg_exe, "h264_amf"):
        return "amf"
    return "x264"

# ---------------------------------------------------------------------------
# Networking: Local IPs & Discovery
# ---------------------------------------------------------------------------
def get_local_ips():
    ips = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip not in ips:
            ips.insert(0, ip)
    except Exception:
        pass
    return ips

def discovery_server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", DISCOVERY_PORT))
    hostname = socket.gethostname()
    print(f"[Discovery] Listening on UDP :{DISCOVERY_PORT}")
    while True:
        try:
            data, addr = sock.recvfrom(1024)
            msg = data.decode("utf-8", errors="ignore").strip()
            if msg == "TOUCHLINK_PING":
                reply = f"TOUCHLINK_PONG|{hostname}|{VIDEO_PORT}|{INPUT_PORT}".encode("utf-8")
                sock.sendto(reply, addr)
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Auto Laptop Screen Brightness Dim (0% on connect, restore on disconnect)
# ---------------------------------------------------------------------------
_saved_brightness = None
_active_video_clients = 0
_display_lock = threading.Lock()

def get_laptop_brightness():
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness"],
            capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW,
        )
        lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
        if not lines:
            return None
        val = int(lines[-1])
        return max(0, min(100, val))
    except Exception:
        return None

def set_laptop_brightness(level):
    try:
        lvl = max(0, min(100, int(level)))
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods; "
             f"if ($m) {{ Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness=[byte]{lvl}}} | Out-Null }}"],
            capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW,
        )
        if res.returncode != 0:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{lvl})"],
                capture_output=True, timeout=10,
                creationflags=_NO_WINDOW,
            )
    except Exception:
        pass

def dim_laptop_screen():
    global _saved_brightness, _active_video_clients
    with _display_lock:
        _active_video_clients += 1
        if _active_video_clients == 1:
            cur = get_laptop_brightness()
            _saved_brightness = cur if (cur is not None and cur >= 15) else 65
            set_laptop_brightness(0)
            print(f"[Display] Laptop brightness dimmed to 0% (saved: {_saved_brightness}%)")

def restore_laptop_screen(force=False):
    global _saved_brightness, _active_video_clients
    with _display_lock:
        if force:
            _active_video_clients = 0
        else:
            _active_video_clients = max(0, _active_video_clients - 1)
        if _active_video_clients == 0:
            target = _saved_brightness if (_saved_brightness is not None and _saved_brightness >= 15) else 65
            set_laptop_brightness(target)
            print(f"[Display] Laptop brightness restored to {target}%")
            _saved_brightness = None

# ---------------------------------------------------------------------------
# Video streaming server
# ---------------------------------------------------------------------------
def test_ddagrab(ffmpeg_exe):
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-f", "lavfi", "-i", "ddagrab=output_idx=0:framerate=30",
             "-vf", "hwdownload,format=bgra", "-frames:v", "1", "-f", "null", "-"],
            capture_output=True,
            timeout=4,
            creationflags=_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception:
        return False

def handle_video_client(conn, addr, ffmpeg_exe, encoder):
    print(f"[Video] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    conn.settimeout(3.0)
    try:
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
    except Exception:
        pass

    sw, sh = get_screen_size()
    w = sw - (sw % 2)
    h = sh - (sh % 2)

    # Send 12-byte header: width, height, fps (uint32 BE)
    try:
        conn.sendall(struct.pack(">III", w, h, FPS))
    except Exception:
        conn.close()
        return

    use_ddagrab = test_ddagrab(ffmpeg_exe)
    cmd = build_ffmpeg_cmd(ffmpeg_exe, w, h, encoder=encoder, use_ddagrab=use_ddagrab)
    enc_labels = {
        "nvenc": "NVIDIA NVENC",
        "qsv": "Intel QuickSync (iGPU)",
        "amf": "AMD AMF (iGPU/GPU)",
        "x264": "CPU libx264 (Ultra-Fast Zero-Latency)",
    }
    enc_label = enc_labels.get(encoder, encoder)
    cap_label = "DXGI GPU" if use_ddagrab else "GDI"
    print(f"[Video] Streaming {w}x{h}@{FPS}fps via {cap_label} + {enc_label}...")
    dim_laptop_screen()

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        creationflags=_NO_WINDOW,
    )

    def log_stderr():
        assert proc.stderr is not None
        for line in proc.stderr:
            text = line.decode("utf-8", errors="ignore").strip()
            if text:
                print(f"[FFmpeg] {text}")

    t_err = threading.Thread(target=log_stderr, daemon=True)
    t_err.start()

    try:
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(32768)
            if not chunk:
                break
            conn.sendall(chunk)
    except (BrokenPipeError, ConnectionResetError, TimeoutError, socket.timeout, OSError):
        print(f"[Video] Client disconnected: {addr[0]}")
    finally:
        restore_laptop_screen()
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        conn.close()

def video_server(ffmpeg_exe, encoder):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", VIDEO_PORT))
    srv.listen(2)
    srv.settimeout(0.5)
    print(f"[Video] Listening on TCP :{VIDEO_PORT}")
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except (KeyboardInterrupt, OSError):
            break
        t = threading.Thread(
            target=handle_video_client,
            args=(conn, addr, ffmpeg_exe, encoder),
            daemon=True,
        )
        t.start()

# ---------------------------------------------------------------------------
# Input control server
# ---------------------------------------------------------------------------
def handle_input_client(conn, addr):
    print(f"[Input] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    buf = bytearray()
    pkt_size = INPUT_STRUCT.size
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                break
            buf.extend(data)
            while len(buf) >= pkt_size:
                evt_type, nx, ny, dx, dy = INPUT_STRUCT.unpack_from(buf, 0)
                del buf[:pkt_size]
                handle_input_event(evt_type, nx, ny, dx, dy)
    except (ConnectionResetError, OSError):
        pass
    finally:
        print(f"[Input] Client disconnected: {addr[0]}")
        conn.close()

def input_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", INPUT_PORT))
    srv.listen(4)
    print(f"[Input] Listening on TCP :{INPUT_PORT}")
    while True:
        conn, addr = srv.accept()
        t = threading.Thread(target=handle_input_client, args=(conn, addr), daemon=True)
        t.start()

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def _svv_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "SoundVolumeView.exe")
    return p if os.path.exists(p) else None

def _svv_run(*args, timeout=4):
    svv = _svv_path()
    if not svv:
        return False
    try:
        res = subprocess.run(
            [svv, *args],
            capture_output=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception:
        return False

def set_default_audio(device_name, role="all"):
    return _svv_run("/SetDefault", device_name, role)

def unmute_and_ensure_volume(device_name):
    _svv_run("/Unmute", device_name)

_audio_lock = threading.Lock()
_active_audio_clients = 0
_mic_lock = threading.Lock()
_active_mic_clients = 0

def _get_default_render_name():
    svv = _svv_path()
    if not svv:
        return None
    tmp = os.path.join(os.environ.get("TEMP", "."), f"mt_svv_{os.getpid()}.csv")
    try:
        subprocess.run([svv, "/scomma", tmp], capture_output=True, timeout=4, creationflags=_NO_WINDOW)
        if not os.path.exists(tmp):
            return None
        import csv
        with open(tmp, "r", encoding="utf-8-sig", errors="ignore") as f:
            for row in csv.DictReader(f):
                if row.get("Type") == "Device" and row.get("Direction") == "Render" and row.get("Default") == "Render":
                    return row.get("Name", "")
    except Exception:
        return None
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
    return None

def switch_audio_to_tablet():
    # Silence laptop speakers by routing default playback into Virtual Speakers
    # (which our WASAPI loopback streams straight to the tablet speaker!)
    # This keeps Hi-Fi Cable completely free for the tablet mic (ZERO feedback!).
    global _active_audio_clients
    with _audio_lock:
        _active_audio_clients += 1
        unmute_and_ensure_volume("Virtual Speakers")
        ok_out = set_default_audio("Virtual Speakers", "all")
        if ok_out:
            print(f"[Audio] Auto-switched Windows playback -> Virtual Speakers (clients={_active_audio_clients})")

def restore_audio_to_laptop(force=False):
    global _active_audio_clients
    with _audio_lock:
        if force:
            _active_audio_clients = 0
        else:
            _active_audio_clients = max(0, _active_audio_clients - 1)
        if _active_audio_clients == 0:
            ok_out = set_default_audio("Speaker", "all")
            if ok_out:
                print("[Audio] Auto-restored Windows playback -> Laptop Speaker")
        if force:
            set_default_audio("Microphone Array", "all")

def ensure_audio_routing_active():
    with _audio_lock:
        if _active_audio_clients <= 0:
            return
    cur = _get_default_render_name()
    if cur is not None and "virtual speakers" not in cur.lower():
        unmute_and_ensure_volume("Virtual Speakers")
        if set_default_audio("Virtual Speakers", "all"):
            print(f"[Audio] Self-healed playback route from '{cur}' -> Virtual Speakers")

def switch_mic_to_tablet():
    global _active_mic_clients
    with _mic_lock:
        _active_mic_clients += 1
        unmute_and_ensure_volume("Hi-Fi Cable Input")
        unmute_and_ensure_volume("Hi-Fi Cable Output")
        ok_in = set_default_audio("Hi-Fi Cable Output", "all")
        if ok_in:
            print(f"[Mic] Auto-switched Windows recording -> Hi-Fi Cable Output (clients={_active_mic_clients})")

def restore_mic_to_laptop(force=False):
    global _active_mic_clients
    with _mic_lock:
        if force:
            _active_mic_clients = 0
        else:
            _active_mic_clients = max(0, _active_mic_clients - 1)
        if _active_mic_clients == 0:
            ok_in = set_default_audio("Microphone Array", "all")
            if ok_in:
                print("[Mic] Auto-restored Windows recording -> Microphone Array")

def handle_audio_client(conn, addr):
    print(f"[Audio] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        import pyaudiowpatch as pyaudio
    except Exception as e:
        print(f"[Audio] pyaudiowpatch missing: {e}")
        conn.close()
        return

    # Automatically switch default speaker to Hi-Fi Cable Input ONLY while connected
    switch_audio_to_tablet()
    time.sleep(0.25)

    p = pyaudio.PyAudio()
    stream = None
    try:
        wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
        target_lb = None
        for lb in p.get_loopback_device_info_generator():
            if "virtual speakers" in lb["name"].lower():
                target_lb = lb
                break
        if target_lb is None:
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"]:
                    target_lb = lb
                    break
        default_out = target_lb if target_lb else p.get_device_info_by_index(wasapi["defaultOutputDevice"])

        rate = int(default_out["defaultSampleRate"])
        channels = min(2, int(default_out["maxInputChannels"])) or 2
        conn.sendall(struct.pack(">II", rate, channels))
        print(f"[Audio] Streaming WASAPI loopback: {default_out['name']} ({rate}Hz, {channels}ch)")

        chunk_frames = 1024
        stream = p.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=rate,
            input=True,
            input_device_index=default_out["index"],
            frames_per_buffer=chunk_frames,
        )
        last_route_check = time.monotonic()
        while True:
            data = stream.read(chunk_frames, exception_on_overflow=False)
            conn.sendall(data)
            now = time.monotonic()
            if now - last_route_check >= 6.0:
                last_route_check = now
                threading.Thread(target=ensure_audio_routing_active, daemon=True).start()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    except Exception as e:
        print(f"[Audio] Error: {e}")
    finally:
        print(f"[Audio] Client disconnected: {addr[0]}")
        try:
            if stream:
                stream.stop_stream()
                stream.close()
        except Exception:
            pass
        p.terminate()
        conn.close()
        restore_audio_to_laptop()

def audio_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", AUDIO_PORT))
    srv.listen(2)
    srv.settimeout(0.5)
    print(f"[Audio] Listening on TCP :{AUDIO_PORT}")
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except (KeyboardInterrupt, OSError):
            break
        threading.Thread(target=handle_audio_client, args=(conn, addr), daemon=True).start()

def handle_mic_client(conn, addr):
    print(f"[Mic] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        import pyaudiowpatch as pyaudio
    except Exception as e:
        print(f"[Mic] pyaudiowpatch missing: {e}")
        conn.close()
        return

    p = pyaudio.PyAudio()
    stream = None
    try:
        # Read 8-byte header: sample_rate (uint32 BE), channels (uint32 BE)
        hdr = b""
        while len(hdr) < 8:
            chunk = conn.recv(8 - len(hdr))
            if not chunk:
                return
            hdr += chunk
        rate, channels = struct.unpack(">II", hdr)

        # Route tablet mic into VB-Audio Hi-Fi Cable Input (which cleanly feeds
        # Hi-Fi Cable Output!). Because audio_server captures Virtual Speakers [Loopback],
        # PC playback and tablet mic are 100% isolated -> ZERO feedback or echo!
        target_out = None
        wasapi_idx = None
        try:
            wasapi_idx = p.get_host_api_info_by_type(pyaudio.paWASAPI)["index"]
        except Exception:
            pass
        candidates = []
        for i in range(p.get_device_count()):
            info = p.get_device_info_by_index(i)
            name_l = info["name"].lower()
            if info["maxOutputChannels"] > 0 and "hi-fi cable input" in name_l:
                is_wasapi = (wasapi_idx is not None and info.get("hostApi") == wasapi_idx)
                candidates.append((0 if is_wasapi else 1, i, info))
        if candidates:
            candidates.sort(key=lambda x: x[0])
            target_out = candidates[0][2]
        if target_out is None:
            print("[Mic] Hi-Fi Cable Input not found! Cannot route tablet mic.")
            while conn.recv(4096):
                pass
            return

        out_channels = min(2, int(target_out["maxOutputChannels"])) or 1
        out_rate = int(target_out["defaultSampleRate"]) or rate
        stream = p.open(
            format=pyaudio.paInt16,
            channels=out_channels,
            rate=out_rate,
            output=True,
            output_device_index=target_out["index"],
            frames_per_buffer=512,
        )
        switch_mic_to_tablet()
        print(f"[Mic] Routing tablet mic ({rate}Hz, {channels}ch) -> {target_out['name']} ({out_rate}Hz, {out_channels}ch)")
        import array
        pending = b""
        while True:
            data = conn.recv(4096)
            if not data:
                break
            data = pending + data
            even_len = len(data) - (len(data) % 2)
            pending = data[even_len:]
            data = data[:even_len]
            if not data:
                continue
            if channels == 1 and out_channels == 2:
                mono = array.array("h")
                mono.frombytes(data)
                stereo = array.array("h", [0]) * (len(mono) * 2)
                stereo[0::2] = mono
                stereo[1::2] = mono
                stream.write(stereo.tobytes())
            else:
                stream.write(data)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    except Exception as e:
        print(f"[Mic] Error: {e}")
    finally:
        print(f"[Mic] Client disconnected: {addr[0]}")
        try:
            if stream:
                stream.stop_stream()
                stream.close()
        except Exception:
            pass
        p.terminate()
        conn.close()
        restore_mic_to_laptop()

def mic_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", MIC_PORT))
    srv.listen(2)
    srv.settimeout(0.5)
    print(f"[Mic] Listening on TCP :{MIC_PORT}")
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except (KeyboardInterrupt, OSError):
            break
        threading.Thread(target=handle_mic_client, args=(conn, addr), daemon=True).start()

def _ensure_hotspot_on():
    ps_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ensure_hotspot.ps1")
    if not os.path.exists(ps_script):
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=flags,
        )
        return (res.stdout or "").strip()
    except Exception as e:
        return f"ERROR:{e}"

def hotspot_watchdog():
    last_status = None
    while True:
        status = _ensure_hotspot_on()
        if status and status != last_status:
            print(f"[Hotspot] {status}")
            last_status = status
        time.sleep(HOTSPOT_CHECK_INTERVAL)

def _get_apk_info():
    import json, re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    apk_path = os.path.join(root, "MirrorTouch.apk")
    gradle_path = os.path.join(root, "android-app", "app", "build.gradle.kts")
    ver_code = 1
    ver_name = "1.0"
    if os.path.exists(gradle_path):
        try:
            with open(gradle_path, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
            m_code = re.search(r"versionCode\s*=\s*(\d+)", txt)
            m_name = re.search(r'versionName\s*=\s*"([^"]+)"', txt)
            if m_code:
                ver_code = int(m_code.group(1))
            if m_name:
                ver_name = m_name.group(1)
        except Exception:
            pass
    if os.path.exists(apk_path):
        st = os.stat(apk_path)
        return apk_path, {
            "versionCode": ver_code,
            "versionName": ver_name,
            "size": st.st_size,
            "mtime": int(st.st_mtime),
        }
    return None, None

def update_server():
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class UpdateHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            apk_path, info = _get_apk_info()
            if self.path.startswith("/version"):
                if not info:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(info).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/MirrorTouch.apk"):
                if not apk_path or not os.path.exists(apk_path):
                    self.send_response(404)
                    self.end_headers()
                    return
                try:
                    size = os.path.getsize(apk_path)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    with open(apk_path, "rb") as f:
                        while True:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                    print(f"[Update] Served MirrorTouch.apk ({size} bytes) to {self.client_address[0]}")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            else:
                self.send_response(404)
                self.end_headers()

    try:
        srv = ThreadingHTTPServer(("0.0.0.0", UPDATE_PORT), UpdateHandler)
        print(f"[Update] Serving APK updates on HTTP :{UPDATE_PORT}")
        srv.serve_forever()
    except Exception as e:
        print(f"[Update] Failed to start update server: {e}")

def main():
    ffmpeg_exe = find_ffmpeg()
    if not ffmpeg_exe:
        print("ERROR: ffmpeg not found! Please install FFmpeg or add it to PATH.")
        sys.exit(1)

    encoder = detect_best_encoder(ffmpeg_exe)
    sw, sh = get_screen_size()
    ips = get_local_ips()
    enc_labels = {
        "nvenc": "NVIDIA NVENC (Hardware)",
        "qsv": "Intel QuickSync (iGPU Hardware)",
        "amf": "AMD AMF (Hardware)",
        "x264": "libx264 (Ultra-Fast Multi-Thread CPU)",
    }

    print("=" * 60)
    print("  MirrorTouch Server - Ultra-Low-Latency Wireless Display")
    print("=" * 60)
    print(f"  FFmpeg   : {ffmpeg_exe}")
    print(f"  Encoder  : {enc_labels.get(encoder, encoder)}")
    print(f"  Screen   : {sw}x{sh} @ {FPS}fps")
    print(f"  Video    : TCP :{VIDEO_PORT}")
    print(f"  Input    : TCP :{INPUT_PORT}")
    print(f"  Audio    : TCP :{AUDIO_PORT}")
    print(f"  Mic      : TCP :{MIC_PORT}")
    print(f"  Update   : HTTP :{UPDATE_PORT}")
    print(f"  Discover : UDP :{DISCOVERY_PORT}")
    print("  Connect from Samsung Tablet using IP:")
    for ip in ips:
        print(f"    -> {ip}")
    print("=" * 60)
    print("Tip: Turn on Windows 5 GHz Mobile Hotspot for lowest lag!")
    print("Press Ctrl+C to stop.\n")

    threading.Thread(target=discovery_server, daemon=True).start()
    threading.Thread(target=input_server, daemon=True).start()
    threading.Thread(target=audio_server, daemon=True).start()
    threading.Thread(target=mic_server, daemon=True).start()
    threading.Thread(target=update_server, daemon=True).start()
    if KEEP_HOTSPOT_ON:
        threading.Thread(target=hotspot_watchdog, daemon=True).start()
    video_server(ffmpeg_exe, encoder)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        restore_laptop_screen(force=True)
        restore_audio_to_laptop(force=True)
        restore_mic_to_laptop(force=True)
        print("\n[MirrorTouch] Stopped.")
        os._exit(0)
