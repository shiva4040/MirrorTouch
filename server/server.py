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
DISCOVERY_PORT = 9997
FPS = 60
BITRATE = "4M"
KEEP_HOTSPOT_ON = True
HOTSPOT_CHECK_INTERVAL = 30  # seconds (keeps Windows Mobile Hotspot always ON)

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
    # nx, ny in 0..65535 -> exact pixel position on primary monitor
    sw, sh = get_screen_size()
    px = max(0, min(sw - 1, int((nx / 65535.0) * (sw - 1))))
    py = max(0, min(sh - 1, int((ny / 65535.0) * (sh - 1))))
    user32.SetCursorPos(px, py)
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

def build_ffmpeg_cmd(ffmpeg_exe, width, height, use_nvenc=True, use_ddagrab=False):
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
        # GDI grab fallback (compatible with all hybrid Optimus laptops)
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

    if use_nvenc:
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
            "-cq", "21",
            "-qmin", "16",
            "-qmax", "28",
            "-b:v", "0",
            "-maxrate", "10M",
            "-bufsize", "1M",
            "-g", "60",
            "-bf", "0",
            "-zerolatency", "1",
            "-forced-idr", "1",
            "-aud", "1",
        ]
    else:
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
            "-crf", "23",
            "-maxrate", "8M",
            "-bufsize", "1M",
            "-g", "60",
            "-bf", "0",
            "-x264-params", "repeat-headers=1:scenecut=0",
        ]

    return base + enc + ["-f", "h264", "pipe:1"]

def test_nvenc(ffmpeg_exe):
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
             "-c:v", "h264_nvenc", "-f", "null", "-"],
            capture_output=True,
            timeout=5,
        )
        return res.returncode == 0
    except Exception:
        return False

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

def get_laptop_brightness():
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness"],
            capture_output=True, text=True, timeout=3,
        )
        val = int(res.stdout.strip().splitlines()[-1])
        return max(0, min(100, val))
    except Exception:
        return None

def set_laptop_brightness(level):
    try:
        lvl = max(0, min(100, int(level)))
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{lvl})"],
            capture_output=True, timeout=3,
        )
    except Exception:
        pass

def dim_laptop_screen():
    global _saved_brightness
    if _saved_brightness is None:
        _saved_brightness = get_laptop_brightness()
    set_laptop_brightness(0)
    print(f"[Display] Laptop brightness dimmed to 0% (saved: {_saved_brightness}%)")

def restore_laptop_screen():
    global _saved_brightness
    if _saved_brightness is not None:
        set_laptop_brightness(_saved_brightness)
        print(f"[Display] Laptop brightness restored to {_saved_brightness}%")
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
        )
        return res.returncode == 0
    except Exception:
        return False

def handle_video_client(conn, addr, ffmpeg_exe, use_nvenc):
    print(f"[Video] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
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
    cmd = build_ffmpeg_cmd(ffmpeg_exe, w, h, use_nvenc=use_nvenc, use_ddagrab=use_ddagrab)
    enc_label = "NVIDIA NVENC" if use_nvenc else "CPU libx264"
    cap_label = "DXGI GPU" if use_ddagrab else "GDI"
    print(f"[Video] Streaming {w}x{h}@{FPS}fps via {cap_label} + {enc_label}...")
    dim_laptop_screen()

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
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
    except (BrokenPipeError, ConnectionResetError, OSError):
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

def video_server(ffmpeg_exe, use_nvenc):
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
            args=(conn, addr, ffmpeg_exe, use_nvenc),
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

def set_default_audio(device_name, role="all"):
    svv = _svv_path()
    if not svv:
        return False
    try:
        subprocess.run([svv, "/SetDefault", device_name, role], capture_output=True, timeout=3)
        return True
    except Exception:
        return False

def switch_audio_to_tablet():
    # Silence laptop speakers by routing default playback into Hi-Fi Cable Input
    # (which our WASAPI loopback streams straight to the tablet speaker!)
    ok_out = set_default_audio("Hi-Fi Cable Input", "all")
    ok_in = set_default_audio("Hi-Fi Cable Output", "all")
    if ok_out or ok_in:
        print("[Audio] Auto-switched Windows audio -> Hi-Fi Cable (Laptop muted, routing to tablet)")

def restore_audio_to_laptop():
    ok_out = set_default_audio("Speaker", "all")
    ok_in = set_default_audio("Microphone Array", "all")
    if ok_out or ok_in:
        print("[Audio] Auto-restored Windows audio -> Laptop Speaker & Microphone Array")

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
            if "hi-fi cable input" in lb["name"].lower():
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
        while True:
            data = stream.read(chunk_frames, exception_on_overflow=False)
            conn.sendall(data)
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

        # IMPORTANT: Do NOT route tablet mic into the same Hi-Fi Cable Input
        # that audio_server is capturing (that creates an instant screeching feedback loop!).
        # Prefer a separate virtual mic playback device if available.
        target_out = None
        for i in range(p.get_device_count()):
            info = p.get_device_info_by_index(i)
            name_l = info["name"].lower()
            if info["maxOutputChannels"] > 0 and "virtual speakers" in name_l:
                target_out = info
                break
        if target_out is None:
            print("[Mic] Skipped loopback route to prevent feedback squeal/echo (no separate virtual mic output).")
            while conn.recv(4096):
                pass
            return

        out_channels = min(2, int(target_out["maxOutputChannels"])) or 1
        stream = p.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=rate,
            output=True,
            output_device_index=target_out["index"],
            frames_per_buffer=512,
        )
        print(f"[Mic] Routing tablet mic ({rate}Hz, {channels}ch) -> {target_out['name']} (out_ch={out_channels})")
        while True:
            data = conn.recv(4096)
            if not data:
                break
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

def main():
    ffmpeg_exe = find_ffmpeg()
    if not ffmpeg_exe:
        print("ERROR: ffmpeg not found! Please install FFmpeg or add it to PATH.")
        sys.exit(1)

    use_nvenc = test_nvenc(ffmpeg_exe)
    sw, sh = get_screen_size()
    ips = get_local_ips()

    print("=" * 60)
    print("  MirrorTouch Server - Ultra-Low-Latency Wireless Display")
    print("=" * 60)
    print(f"  FFmpeg   : {ffmpeg_exe}")
    print(f"  Encoder  : {'NVIDIA NVENC (Hardware)' if use_nvenc else 'libx264 (CPU Fallback)'}")
    print(f"  Screen   : {sw}x{sh} @ {FPS}fps")
    print(f"  Video    : TCP :{VIDEO_PORT}")
    print(f"  Input    : TCP :{INPUT_PORT}")
    print(f"  Audio    : TCP :{AUDIO_PORT}")
    print(f"  Mic      : TCP :{MIC_PORT}")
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
    if KEEP_HOTSPOT_ON:
        threading.Thread(target=hotspot_watchdog, daemon=True).start()
    video_server(ffmpeg_exe, use_nvenc)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        restore_laptop_screen()
        restore_audio_to_laptop()
        print("\n[MirrorTouch] Stopped.")
        os._exit(0)
