#!/usr/bin/env python3
"""
MirrorTouch Linux Server
Protocol-compatible Linux port of server.py for MirrorTouch.apk.

Backends:
  - wayland: Native xdg-desktop-portal (ScreenCast + RemoteDesktop) + PipeWire
             + GStreamer (x264enc Annex-B). Works on GNOME / KDE Wayland.
  - x11:     FFmpeg x11grab (h264_nvenc / h264_vaapi / libx264) + xdotool.
             Works on X11 sessions.

Auto-selects the best backend by default (--backend auto).
"""

import argparse
import glob
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
VIDEO_PORT = 9998
INPUT_PORT = 9999
AUDIO_PORT = 9996
MIC_PORT = 9995
UPDATE_PORT = 9994
DISCOVERY_PORT = 9997
DEFAULT_FPS = int(os.environ.get("MIRRORTOUCH_FPS", "60"))
DEFAULT_BITRATE = os.environ.get("MIRRORTOUCH_BITRATE", "8M")

# Binary input packet format: >BHHhh (1 + 2 + 2 + 2 + 2 = 9 bytes)
INPUT_STRUCT = struct.Struct(">BHHhh")
EVT_MOVE = 0
EVT_DOWN = 1
EVT_UP = 2
EVT_RIGHT_CLICK = 3
EVT_SCROLL = 4
EVT_KEY = 5
EVT_UNICODE = 6
EVT_KEY_DOWN = 7
EVT_KEY_UP = 8
EVT_REL_MOVE = 9
EVT_KEY_COMBO = 10
EVT_DOWN_HERE = 11
EVT_UP_HERE = 12
EVT_RIGHT_CLICK_HERE = 13

# Linux evdev mouse button codes (for Wayland RemoteDesktop portal)
BTN_LEFT = 272
BTN_RIGHT = 273

# Common Windows Virtual-Key (VK) codes -> X11 keysym names (for xdotool)
VK_TO_KEYSYM = {
    0x08: "BackSpace",
    0x09: "Tab",
    0x0D: "Return",
    0x10: "Shift_L",
    0x11: "Control_L",
    0x12: "Alt_L",
    0x13: "Pause",
    0x14: "Caps_Lock",
    0x1B: "Escape",
    0x20: "space",
    0x21: "Prior",
    0x22: "Next",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2C: "Print",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5B: "Super_L",
    0x5C: "Super_R",
    0xA0: "Shift_L",
    0xA1: "Shift_R",
    0xA2: "Control_L",
    0xA3: "Control_R",
    0xA4: "Alt_L",
    0xA5: "Alt_R",
    0xBA: "semicolon",
    0xBB: "equal",
    0xBC: "comma",
    0xBD: "minus",
    0xBE: "period",
    0xBF: "slash",
    0xC0: "grave",
    0xDB: "bracketleft",
    0xDC: "backslash",
    0xDD: "bracketright",
    0xDE: "apostrophe",
}
for _i in range(12):
    VK_TO_KEYSYM[0x70 + _i] = f"F{_i + 1}"
for _c in range(ord("A"), ord("Z") + 1):
    VK_TO_KEYSYM[_c] = chr(_c).lower()
for _c in range(ord("0"), ord("9") + 1):
    VK_TO_KEYSYM[_c] = chr(_c)

# Windows VK codes -> numeric X11 keysyms (for Wayland NotifyKeyboardKeysym)
VK_TO_XKEYSYM_NUM = {
    0x08: 0xFF08,  # BackSpace
    0x09: 0xFF09,  # Tab
    0x0D: 0xFF0D,  # Return
    0x10: 0xFFE1,  # Shift_L
    0x11: 0xFFE3,  # Control_L
    0x12: 0xFFE9,  # Alt_L
    0x13: 0xFF13,  # Pause
    0x14: 0xFFE5,  # Caps_Lock
    0x1B: 0xFF1B,  # Escape
    0x20: 0x0020,  # space
    0x21: 0xFF55,  # Prior
    0x22: 0xFF56,  # Next
    0x23: 0xFF57,  # End
    0x24: 0xFF50,  # Home
    0x25: 0xFF51,  # Left
    0x26: 0xFF52,  # Up
    0x27: 0xFF53,  # Right
    0x28: 0xFF54,  # Down
    0x2C: 0xFF61,  # Print
    0x2D: 0xFF63,  # Insert
    0x2E: 0xFFFF,  # Delete
    0x5B: 0xFFEB,  # Super_L
    0x5C: 0xFFEC,  # Super_R
    0xA0: 0xFFE1,  # Shift_L
    0xA1: 0xFFE2,  # Shift_R
    0xA2: 0xFFE3,  # Control_L
    0xA3: 0xFFE4,  # Control_R
    0xA4: 0xFFE9,  # Alt_L
    0xA5: 0xFFEA,  # Alt_R
    0xBA: 0x003B,  # semicolon
    0xBB: 0x003D,  # equal
    0xBC: 0x002C,  # comma
    0xBD: 0x002D,  # minus
    0xBE: 0x002E,  # period
    0xBF: 0x002F,  # slash
    0xC0: 0x0060,  # grave
    0xDB: 0x005B,  # bracketleft
    0xDC: 0x005C,  # backslash
    0xDD: 0x005D,  # bracketright
    0xDE: 0x0027,  # apostrophe
}
for _i in range(12):
    VK_TO_XKEYSYM_NUM[0x70 + _i] = 0xFFBE + _i
for _c in range(ord("A"), ord("Z") + 1):
    VK_TO_XKEYSYM_NUM[_c] = ord(chr(_c).lower())
for _c in range(ord("0"), ord("9") + 1):
    VK_TO_XKEYSYM_NUM[_c] = _c


def vk_to_keysym(vk):
    return VK_TO_KEYSYM.get(vk)


def vk_to_xkeysym_num(vk):
    return VK_TO_XKEYSYM_NUM.get(vk)


def parse_bitrate_kbps(bitrate_str):
    s = str(bitrate_str).strip().upper()
    try:
        if s.endswith("M"):
            return max(500, int(float(s[:-1]) * 1000))
        if s.endswith("K"):
            return max(500, int(float(s[:-1])))
        val = int(float(s))
        return val // 1000 if val > 100000 else max(500, val)
    except Exception:
        return 8000


# ---------------------------------------------------------------------------
# Display & Environment Helpers
# ---------------------------------------------------------------------------
def is_wayland():
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


def get_display(override=None):
    return override or os.environ.get("MIRRORTOUCH_DISPLAY") or os.environ.get("DISPLAY") or ":0"


def get_x11_env(display=None):
    env = os.environ.copy()
    env["DISPLAY"] = get_display(display)
    if not env.get("XAUTHORITY"):
        uid = os.getuid()
        candidates = (
            glob.glob(f"/run/user/{uid}/.mutter-Xwaylandauth.*")
            + glob.glob(f"/run/user/{uid}/gdm/Xauthority")
            + [os.path.expanduser("~/.Xauthority")]
        )
        for p in candidates:
            if os.path.exists(p):
                env["XAUTHORITY"] = p
                break
    return env


def get_screen_size(display=None):
    env = get_x11_env(display)

    if shutil.which("xrandr"):
        try:
            res = subprocess.run(
                ["xrandr", "--current"],
                capture_output=True, text=True, timeout=3, env=env,
            )
            if res.returncode == 0:
                m = re.search(r"\b(\d+)x(\d+)\+0\+0\b", res.stdout)
                if m:
                    return int(m.group(1)), int(m.group(2))
                m = re.search(r"current\s+(\d+)\s*x\s*(\d+)", res.stdout)
                if m:
                    return int(m.group(1)), int(m.group(2))
        except Exception:
            pass

    if shutil.which("xdpyinfo"):
        try:
            res = subprocess.run(
                ["xdpyinfo"],
                capture_output=True, text=True, timeout=3, env=env,
            )
            if res.returncode == 0:
                m = re.search(r"dimensions:\s+(\d+)x(\d+)\s+pixels", res.stdout)
                if m:
                    return int(m.group(1)), int(m.group(2))
        except Exception:
            pass

    return 1920, 1080


# ---------------------------------------------------------------------------
# Wayland Backend: xdg-desktop-portal (ScreenCast + RemoteDesktop) + GStreamer
# ---------------------------------------------------------------------------
def probe_wayland_portal():
    """Return (ok, reason) indicating whether PipeWire/Portal + GStreamer can run."""
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gio, GLib, Gst  # noqa: F401
        Gst.init(None)
        missing = [
            el for el in ("pipewiresrc", "videoconvert", "x264enc", "h264parse", "appsink")
            if Gst.ElementFactory.find(el) is None
        ]
        if missing:
            return False, f"Missing GStreamer elements: {', '.join(missing)}"
        return True, "ok"
    except Exception as e:
        return False, str(e)


class WaylandPortalSession:
    """
    Holds a single xdg-desktop-portal RemoteDesktop/ScreenCast session so the user
    only approves screen sharing once, and supports multiple client reconnects plus
    native Wayland mouse/touch/keyboard injection.
    """

    PORTAL_BUS = "org.freedesktop.portal.Desktop"
    PORTAL_PATH = "/org/freedesktop/portal/desktop"
    RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
    SC_IFACE = "org.freedesktop.portal.ScreenCast"
    REQ_IFACE = "org.freedesktop.portal.Request"

    def __init__(self, fps=60, bitrate="8M"):
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gio, GLib, Gst

        self._Gio = Gio
        self._GLib = GLib
        self._Gst = Gst
        Gst.init(None)

        self.fps = fps
        self.bitrate_kbps = parse_bitrate_kbps(bitrate)
        self.token_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".wayland_token")

        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.sender_name = self.bus.get_unique_name()[1:].replace(".", "_")
        self._token_counter = 0
        self.session_handle = None
        self.node_id = None
        self.pw_fd = None
        self.stream_w = 1920
        self.stream_h = 1080
        self.has_remote_input = False
        self._ready = False
        self._lock = threading.Lock()
        self._last_x = 0.0
        self._last_y = 0.0
        self._loop = GLib.MainLoop()
        self._loop_thread = threading.Thread(target=self._loop.run, daemon=True)
        self._loop_thread.start()

    def _next_token(self, prefix="mt"):
        self._token_counter += 1
        return f"{prefix}_{os.getpid()}_{self._token_counter}"

    def _portal_call(self, iface, method, build_args, timeout_sec=60):
        GLib = self._GLib
        Gio = self._Gio

        token = self._next_token("req")
        expected_path = f"/org/freedesktop/portal/desktop/request/{self.sender_name}/{token}"
        done = threading.Event()
        result_box = {"code": -1, "results": None}

        def on_response(conn, sender, path, interface, signal_name, params, user_data):
            code, results = params.unpack()
            result_box["code"] = code
            result_box["results"] = results
            done.set()

        sub_id = self.bus.signal_subscribe(
            self.PORTAL_BUS,
            self.REQ_IFACE,
            "Response",
            expected_path,
            None,
            Gio.DBusSignalFlags.NO_MATCH_RULE,
            on_response,
            None,
        )
        try:
            args = build_args(token)
            self.bus.call_sync(
                self.PORTAL_BUS,
                self.PORTAL_PATH,
                iface,
                method,
                args,
                None,
                Gio.DBusCallFlags.NONE,
                15000,
                None,
            )
            if not done.wait(timeout_sec):
                raise TimeoutError(f"Portal {iface}.{method} timed out waiting for user approval.")
            return result_box["code"], result_box["results"]
        finally:
            self.bus.signal_unsubscribe(sub_id)

    def _load_restore_token(self):
        try:
            if os.path.exists(self.token_file):
                tok = open(self.token_file, "r", encoding="utf-8").read().strip()
                return tok or None
        except Exception:
            pass
        return None

    def _save_restore_token(self, token):
        try:
            if token:
                with open(self.token_file, "w", encoding="utf-8") as f:
                    f.write(str(token))
        except Exception:
            pass

    def ensure_started(self):
        with self._lock:
            if self._ready:
                return True
            return self._start_locked()

    def _start_locked(self):
        GLib = self._GLib
        Gio = self._Gio

        print("[Wayland] Requesting screen-share permission via desktop portal...")
        print("[Wayland] (Approve the GNOME/KDE 'Share Screen' dialog if prompted.)")

        # Try RemoteDesktop (video + input) first, then fallback to ScreenCast (video only)
        use_rd = True
        try:
            sess_tok = self._next_token("sess")
            code, res = self._portal_call(
                self.RD_IFACE,
                "CreateSession",
                lambda tok: GLib.Variant("(a{sv})", ({
                    "handle_token": GLib.Variant("s", tok),
                    "session_handle_token": GLib.Variant("s", sess_tok),
                },)),
            )
            if code != 0 or not res or "session_handle" not in res:
                raise RuntimeError(f"RemoteDesktop.CreateSession failed (code={code})")
            self.session_handle = res["session_handle"]
        except Exception as e:
            print(f"[Wayland] RemoteDesktop unavailable ({e}); falling back to ScreenCast (video only).")
            use_rd = False
            sess_tok = self._next_token("sess")
            code, res = self._portal_call(
                self.SC_IFACE,
                "CreateSession",
                lambda tok: GLib.Variant("(a{sv})", ({
                    "handle_token": GLib.Variant("s", tok),
                    "session_handle_token": GLib.Variant("s", sess_tok),
                },)),
            )
            if code != 0 or not res or "session_handle" not in res:
                print(f"[Wayland] ERROR: ScreenCast.CreateSession failed (code={code})")
                return False
            self.session_handle = res["session_handle"]

        if use_rd:
            code, _ = self._portal_call(
                self.RD_IFACE,
                "SelectDevices",
                lambda tok: GLib.Variant("(oa{sv})", (self.session_handle, {
                    "handle_token": GLib.Variant("s", tok),
                    "types": GLib.Variant("u", 1 | 2),  # KEYBOARD | POINTER
                })),
            )
            if code != 0:
                print(f"[Wayland] WARNING: SelectDevices returned code={code}; input may be disabled.")

        restore_token = self._load_restore_token()

        def build_select_sources(tok):
            opts = {
                "handle_token": GLib.Variant("s", tok),
                "types": GLib.Variant("u", 1),        # MONITOR
                "multiple": GLib.Variant("b", False),
                "cursor_mode": GLib.Variant("u", 1),  # Hidden (matches draw_mouse=0)
            }
            if not use_rd:
                opts["persist_mode"] = GLib.Variant("u", 2)  # Only allowed for ScreenCast-only sessions
                if restore_token:
                    opts["restore_token"] = GLib.Variant("s", restore_token)
            return GLib.Variant("(oa{sv})", (self.session_handle, opts))

        code, _ = self._portal_call(self.SC_IFACE, "SelectSources", build_select_sources)
        if code != 0:
            print(f"[Wayland] ERROR: SelectSources failed (code={code})")
            return False

        start_iface = self.RD_IFACE if use_rd else self.SC_IFACE
        code, res = self._portal_call(
            start_iface,
            "Start",
            lambda tok: GLib.Variant("(osa{sv})", (self.session_handle, "", {
                "handle_token": GLib.Variant("s", tok),
            })),
            timeout_sec=120,
        )
        if code != 0 or not res:
            print(f"[Wayland] Screen share was cancelled or failed (code={code}).")
            return False

        if "restore_token" in res:
            self._save_restore_token(res["restore_token"])

        streams = res.get("streams") or []
        if not streams:
            print("[Wayland] ERROR: Portal returned no video streams.")
            return False

        node_id, props = streams[0]
        self.node_id = int(node_id)
        if isinstance(props, dict) and "size" in props:
            size = props["size"]
            if isinstance(size, (tuple, list)) and len(size) == 2:
                self.stream_w, self.stream_h = int(size[0]), int(size[1])
        else:
            self.stream_w, self.stream_h = get_screen_size()

        self.stream_w -= self.stream_w % 2
        self.stream_h -= self.stream_h % 2

        out_variant, fd_list = self.bus.call_with_unix_fd_list_sync(
            self.PORTAL_BUS,
            self.PORTAL_PATH,
            self.SC_IFACE,
            "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (self.session_handle, {})),
            None,
            Gio.DBusCallFlags.NONE,
            15000,
            None,
            None,
        )
        fd_idx = out_variant.unpack()[0]
        self.pw_fd = fd_list.get(fd_idx)
        self.has_remote_input = use_rd
        self._ready = True
        print(
            f"[Wayland] Portal ready: node_id={self.node_id}, "
            f"size={self.stream_w}x{self.stream_h}, remote_input={self.has_remote_input}"
        )
        return True

    def stream_to_socket(self, conn):
        Gst = self._Gst
        # Duplicate fd so closing one pipeline doesn't close our session's PipeWire fd
        fd_dup = os.dup(self.pw_fd)
        pipe_desc = (
            f"pipewiresrc fd={fd_dup} path={self.node_id} do-timestamp=true keepalive-time=1000 "
            f"! videoconvert "
            f"! video/x-raw,format=I420 "
            f"! x264enc tune=zerolatency speed-preset=ultrafast "
            f"bitrate={self.bitrate_kbps} key-int-max={self.fps} bframes=0 "
            f"byte-stream=true sliced-threads=false threads=4 "
            f"! h264parse config-interval=1 "
            f"! video/x-h264,stream-format=byte-stream,alignment=au "
            f"! appsink name=sink emit-signals=false sync=false drop=true max-buffers=2"
        )
        pipe = Gst.parse_launch(pipe_desc)
        sink = pipe.get_by_name("sink")
        bus = pipe.get_bus()

        pipe.set_state(Gst.State.PLAYING)
        try:
            while True:
                sample = sink.emit("try-pull-sample", 500_000_000)  # 0.5s
                if sample is None:
                    msg = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
                    if msg is not None:
                        if msg.type == Gst.MessageType.ERROR:
                            err, dbg = msg.parse_error()
                            print(f"[GStreamer] ERROR: {err} ({dbg})")
                        break
                    continue
                buf = sample.get_buffer()
                ok, mapinfo = buf.map(Gst.MapFlags.READ)
                if ok:
                    try:
                        conn.sendall(bytes(mapinfo.data))
                    finally:
                        buf.unmap(mapinfo)
        finally:
            pipe.set_state(Gst.State.NULL)
            try:
                os.close(fd_dup)
            except OSError:
                pass

    # --- Wayland RemoteDesktop input methods ---
    def _rd_call(self, method, variant):
        if not (self._ready and self.has_remote_input and self.session_handle):
            return
        try:
            self.bus.call_sync(
                self.PORTAL_BUS,
                self.PORTAL_PATH,
                self.RD_IFACE,
                method,
                variant,
                None,
                self._Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
        except Exception as e:
            print(f"[Wayland Input] {method} error: {e}")

    def move_abs(self, nx, ny):
        x = max(0.0, min(float(self.stream_w - 1), (nx / 65535.0) * (self.stream_w - 1)))
        y = max(0.0, min(float(self.stream_h - 1), (ny / 65535.0) * (self.stream_h - 1)))
        self._last_x, self._last_y = x, y
        self._rd_call(
            "NotifyPointerMotionAbsolute",
            self._GLib.Variant("(oa{sv}udd)", (self.session_handle, {}, self.node_id, x, y)),
        )

    def move_rel(self, dx, dy):
        self._rd_call(
            "NotifyPointerMotion",
            self._GLib.Variant("(oa{sv}dd)", (self.session_handle, {}, float(dx), float(dy))),
        )

    def button(self, btn, pressed):
        self._rd_call(
            "NotifyPointerButton",
            self._GLib.Variant("(oa{sv}iu)", (self.session_handle, {}, btn, 1 if pressed else 0)),
        )

    def scroll(self, dx, dy):
        GLib = self._GLib
        if dy != 0:
            steps = max(-10, min(10, -int(dy // 120) or (-1 if dy > 0 else 1)))
            self._rd_call(
                "NotifyPointerAxisDiscrete",
                GLib.Variant("(oa{sv}ui)", (self.session_handle, {}, 0, steps)),
            )
        if dx != 0:
            steps = max(-10, min(10, int(dx // 120) or (1 if dx > 0 else -1)))
            self._rd_call(
                "NotifyPointerAxisDiscrete",
                GLib.Variant("(oa{sv}ui)", (self.session_handle, {}, 1, steps)),
            )

    def key_keysym(self, keysym, pressed):
        self._rd_call(
            "NotifyKeyboardKeysym",
            self._GLib.Variant("(oa{sv}iu)", (self.session_handle, {}, int(keysym), 1 if pressed else 0)),
        )

    def close(self):
        try:
            self._loop.quit()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Input Controller (Wayland RemoteDesktop OR X11 xdotool)
# ---------------------------------------------------------------------------
class InputController:
    def __init__(self, display=None, wayland_session=None):
        self.display = get_display(display)
        self.wayland = wayland_session
        self.xdotool = shutil.which("xdotool")
        self.env = get_x11_env(self.display)
        self._warned = False
        self._log_count = 0

    def _run_xdotool(self, *args):
        if not self.xdotool:
            if not self._warned:
                self._warned = True
                print("[Input] WARNING: 'xdotool' not installed. Touch/mouse/keyboard input is disabled.")
            return
        try:
            subprocess.Popen(
                [self.xdotool, *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=self.env,
            )
        except Exception as e:
            print(f"[Input] xdotool error: {e}")

    def _norm_to_px(self, nx, ny):
        sw, sh = get_screen_size(self.display)
        ax = max(0, min(65535, int(nx)))
        ay = max(0, min(65535, int(ny)))
        px = max(0, min(sw - 1, int((ax / 65535.0) * (sw - 1))))
        py = max(0, min(sh - 1, int((ay / 65535.0) * (sh - 1))))
        return px, py

    def _handle_wayland(self, evt_type, nx, ny, dx, dy):
        wl = self.wayland
        if not (wl and wl.has_remote_input):
            return False
        if evt_type == EVT_MOVE:
            wl.move_abs(nx, ny)
        elif evt_type == EVT_DOWN:
            wl.move_abs(nx, ny)
            wl.button(BTN_LEFT, True)
        elif evt_type == EVT_UP:
            wl.move_abs(nx, ny)
            wl.button(BTN_LEFT, False)
        elif evt_type == EVT_RIGHT_CLICK:
            wl.move_abs(nx, ny)
            wl.button(BTN_RIGHT, True)
            time.sleep(0.02)
            wl.button(BTN_RIGHT, False)
        elif evt_type == EVT_SCROLL:
            wl.scroll(dx, dy)
        elif evt_type == EVT_KEY:
            ks = vk_to_xkeysym_num(nx)
            if ks is not None:
                wl.key_keysym(ks, True)
                wl.key_keysym(ks, False)
        elif evt_type == EVT_UNICODE:
            if nx > 0:
                ks = nx if nx < 0x100 else (0x01000000 | nx)
                wl.key_keysym(ks, True)
                wl.key_keysym(ks, False)
        elif evt_type == EVT_KEY_DOWN:
            ks = vk_to_xkeysym_num(nx)
            if ks is not None:
                wl.key_keysym(ks, True)
        elif evt_type == EVT_KEY_UP:
            ks = vk_to_xkeysym_num(nx)
            if ks is not None:
                wl.key_keysym(ks, False)
        elif evt_type == EVT_REL_MOVE:
            wl.move_rel(dx, dy)
        elif evt_type == EVT_KEY_COMBO:
            mks = vk_to_xkeysym_num(nx)
            kks = vk_to_xkeysym_num(ny)
            if mks is not None and kks is not None:
                wl.key_keysym(mks, True)
                wl.key_keysym(kks, True)
                time.sleep(0.015)
                wl.key_keysym(kks, False)
                wl.key_keysym(mks, False)
        elif evt_type == EVT_DOWN_HERE:
            wl.button(BTN_LEFT, True)
        elif evt_type == EVT_UP_HERE:
            wl.button(BTN_LEFT, False)
        elif evt_type == EVT_RIGHT_CLICK_HERE:
            wl.button(BTN_RIGHT, True)
            time.sleep(0.02)
            wl.button(BTN_RIGHT, False)
        return True

    def handle(self, evt_type, nx, ny, dx, dy):
        if self._log_count < 8 and evt_type in (EVT_DOWN, EVT_RIGHT_CLICK, EVT_SCROLL):
            self._log_count += 1
            print(f"[Input] evt={evt_type} norm=({nx},{ny}) delta=({dx},{dy})")

        if self._handle_wayland(evt_type, nx, ny, dx, dy):
            return

        if evt_type == EVT_MOVE:
            px, py = self._norm_to_px(nx, ny)
            self._run_xdotool("mousemove", str(px), str(py))
        elif evt_type == EVT_DOWN:
            px, py = self._norm_to_px(nx, ny)
            self._run_xdotool("mousemove", "--sync", str(px), str(py), "mousedown", "1")
        elif evt_type == EVT_UP:
            px, py = self._norm_to_px(nx, ny)
            self._run_xdotool("mousemove", "--sync", str(px), str(py), "mouseup", "1")
        elif evt_type == EVT_RIGHT_CLICK:
            px, py = self._norm_to_px(nx, ny)
            self._run_xdotool("mousemove", "--sync", str(px), str(py), "click", "3")
        elif evt_type == EVT_SCROLL:
            if dy != 0:
                btn = "4" if dy > 0 else "5"
                clicks = max(1, min(10, abs(dy) // 120 or 1))
                self._run_xdotool("click", "--repeat", str(clicks), btn)
            if dx != 0:
                btn = "7" if dx > 0 else "6"
                clicks = max(1, min(10, abs(dx) // 120 or 1))
                self._run_xdotool("click", "--repeat", str(clicks), btn)
        elif evt_type == EVT_KEY:
            sym = vk_to_keysym(nx)
            if sym:
                self._run_xdotool("key", sym)
        elif evt_type == EVT_UNICODE:
            if nx > 0:
                ch = chr(nx)
                self._run_xdotool("type", "--clearmodifiers", "--delay", "0", "--", ch)
        elif evt_type == EVT_KEY_DOWN:
            sym = vk_to_keysym(nx)
            if sym:
                self._run_xdotool("keydown", sym)
        elif evt_type == EVT_KEY_UP:
            sym = vk_to_keysym(nx)
            if sym:
                self._run_xdotool("keyup", sym)
        elif evt_type == EVT_REL_MOVE:
            self._run_xdotool("mousemove_relative", "--", str(dx), str(dy))
        elif evt_type == EVT_KEY_COMBO:
            mod = vk_to_keysym(nx)
            key = vk_to_keysym(ny)
            if mod and key:
                self._run_xdotool("key", f"{mod}+{key}")
        elif evt_type == EVT_DOWN_HERE:
            self._run_xdotool("mousedown", "1")
        elif evt_type == EVT_UP_HERE:
            self._run_xdotool("mouseup", "1")
        elif evt_type == EVT_RIGHT_CLICK_HERE:
            self._run_xdotool("click", "3")


# ---------------------------------------------------------------------------
# FFmpeg & Encoder Detection (X11 backend)
# ---------------------------------------------------------------------------
def find_ffmpeg():
    return shutil.which("ffmpeg")


def _find_vaapi_device():
    nodes = sorted(glob.glob("/dev/dri/renderD*"))
    return nodes[0] if nodes else None


def _test_encoder(ffmpeg_exe, encoder):
    cmd = [
        ffmpeg_exe, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
    ]
    if encoder == "h264_vaapi":
        vaapi_dev = _find_vaapi_device()
        if not vaapi_dev:
            return False
        cmd = [
            ffmpeg_exe, "-hide_banner", "-loglevel", "error",
            "-vaapi_device", vaapi_dev,
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
            "-vf", "format=nv12,hwupload",
            "-c:v", "h264_vaapi", "-f", "null", "-",
        ]
    else:
        cmd += ["-c:v", encoder, "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=6)
        return res.returncode == 0
    except Exception:
        return False


def select_encoder(ffmpeg_exe, preferred="auto"):
    pref = (preferred or os.environ.get("MIRRORTOUCH_ENCODER") or "auto").lower()
    if pref != "auto":
        return pref
    for enc in ("h264_nvenc", "h264_vaapi", "libx264"):
        if _test_encoder(ffmpeg_exe, enc):
            return enc
    return "libx264"


def build_ffmpeg_cmd(ffmpeg_exe, width, height, fps, encoder, display=None, bitrate=DEFAULT_BITRATE):
    w = width - (width % 2)
    h = height - (height % 2)
    disp = get_display(display)

    cmd = [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel", "warning",
        "-fflags", "nobuffer",
        "-flags", "low_delay",
        "-f", "x11grab",
        "-framerate", str(fps),
        "-draw_mouse", "0",
        "-video_size", f"{w}x{h}",
        "-i", f"{disp}+0,0",
        "-an",
    ]

    if encoder == "h264_nvenc":
        cmd += [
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
            "-cq", "20",
            "-b:v", bitrate,
            "-maxrate", "12M",
            "-bufsize", "2M",
            "-g", str(fps),
            "-bf", "0",
            "-zerolatency", "1",
            "-forced-idr", "1",
            "-aud", "1",
        ]
    elif encoder == "h264_vaapi":
        vaapi_dev = _find_vaapi_device() or "/dev/dri/renderD128"
        cmd = [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel", "warning",
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-vaapi_device", vaapi_dev,
            "-f", "x11grab",
            "-framerate", str(fps),
            "-draw_mouse", "0",
            "-video_size", f"{w}x{h}",
            "-i", f"{disp}+0,0",
            "-an",
            "-vf", "format=nv12,hwupload",
            "-c:v", "h264_vaapi",
            "-profile:v", "main",
            "-b:v", bitrate,
            "-g", str(fps),
            "-bf", "0",
        ]
    else:
        cmd += [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-profile:v", "main",
            "-pix_fmt", "yuv420p",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-crf", "21",
            "-maxrate", bitrate,
            "-bufsize", "2M",
            "-g", str(fps),
            "-bf", "0",
            "-x264-params", "repeat-headers=1:scenecut=0",
        ]

    cmd += ["-f", "h264", "pipe:1"]
    return cmd


# ---------------------------------------------------------------------------
# Networking: Local IPs & Discovery
# ---------------------------------------------------------------------------
def get_local_ips():
    ips = []
    # Primary outbound LAN IP first
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("127.") and ip not in ips:
            ips.append(ip)
    except Exception:
        pass
    # Additional IPv4 addresses via `hostname -I`
    if shutil.which("hostname"):
        try:
            res = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2)
            for tok in res.stdout.split():
                if ":" not in tok and not tok.startswith("127.") and tok not in ips:
                    # Put docker bridge IPs at the end
                    ips.append(tok)
        except Exception:
            pass
    # Fallback via getaddrinfo
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


def discovery_server(host):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    except Exception:
        pass
    sock.bind((host, DISCOVERY_PORT))
    hostname = socket.gethostname()
    print(f"[Discovery] Listening on UDP {host}:{DISCOVERY_PORT}")
    while True:
        try:
            data, addr = sock.recvfrom(1024)
            msg = data.decode("utf-8", errors="ignore").strip()
            if msg == "TOUCHLINK_PING":
                reply = f"TOUCHLINK_PONG|{hostname}|{VIDEO_PORT}|{INPUT_PORT}".encode("utf-8")
                sock.sendto(reply, addr)
                print(f"[Discovery] Responded to {addr[0]}:{addr[1]}")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Video Streaming Server
# ---------------------------------------------------------------------------
def handle_video_client(conn, addr, ffmpeg_exe, encoder, fps, display, bitrate, wayland_session):
    print(f"[Video] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    conn.settimeout(5.0)
    try:
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
    except Exception:
        pass

    if wayland_session is not None:
        if not wayland_session.ensure_started():
            print("[Video] Wayland portal session not ready; closing client.")
            conn.close()
            return
        w, h = wayland_session.stream_w, wayland_session.stream_h
        try:
            conn.sendall(struct.pack(">III", w, h, fps))
            print(f"[Video] Streaming {w}x{h}@{fps}fps via Wayland PipeWire + x264enc...")
            wayland_session.stream_to_socket(conn)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, socket.timeout, OSError):
            print(f"[Video] Client disconnected: {addr[0]}")
        except Exception as e:
            print(f"[Video] Wayland stream error: {e}")
        finally:
            conn.close()
        return

    # X11 FFmpeg x11grab path
    sw, sh = get_screen_size(display)
    w = sw - (sw % 2)
    h = sh - (sh % 2)

    try:
        conn.sendall(struct.pack(">III", w, h, fps))
    except Exception:
        conn.close()
        return

    cmd = build_ffmpeg_cmd(ffmpeg_exe, w, h, fps, encoder, display=display, bitrate=bitrate)
    print(f"[Video] Streaming {w}x{h}@{fps}fps via x11grab ({get_display(display)}) + {encoder}...")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        env=get_x11_env(display),
    )

    def log_stderr():
        assert proc.stderr is not None
        for line in proc.stderr:
            text = line.decode("utf-8", errors="ignore").strip()
            if text:
                print(f"[FFmpeg] {text}")

    threading.Thread(target=log_stderr, daemon=True).start()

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
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        conn.close()


def video_server(host, ffmpeg_exe, encoder, fps, display, bitrate, wayland_session):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, VIDEO_PORT))
    srv.listen(2)
    srv.settimeout(0.5)
    print(f"[Video] Listening on TCP {host}:{VIDEO_PORT}")
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except (KeyboardInterrupt, OSError):
            break
        threading.Thread(
            target=handle_video_client,
            args=(conn, addr, ffmpeg_exe, encoder, fps, display, bitrate, wayland_session),
            daemon=True,
        ).start()


# ---------------------------------------------------------------------------
# Input Control Server
# ---------------------------------------------------------------------------
def handle_input_client(conn, addr, controller):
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
                controller.handle(evt_type, nx, ny, dx, dy)
    except (ConnectionResetError, OSError):
        pass
    finally:
        print(f"[Input] Client disconnected: {addr[0]}")
        conn.close()


def input_server(host, display, wayland_session):
    controller = InputController(display=display, wayland_session=wayland_session)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, INPUT_PORT))
    srv.listen(4)
    print(f"[Input] Listening on TCP {host}:{INPUT_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_input_client, args=(conn, addr, controller), daemon=True).start()


# ---------------------------------------------------------------------------
# Audio / Mic Servers (PulseAudio / PipeWire via parecord/pacat if installed)
# ---------------------------------------------------------------------------
def _get_default_monitor_source():
    if not shutil.which("pactl"):
        return None
    try:
        res = subprocess.run(
            ["pactl", "get-default-sink"],
            capture_output=True, text=True, timeout=3,
        )
        sink = res.stdout.strip()
        if res.returncode == 0 and sink:
            return f"{sink}.monitor"
    except Exception:
        pass
    return None


def handle_audio_client(conn, addr):
    print(f"[Audio] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    parecord = shutil.which("parecord")
    monitor = _get_default_monitor_source()
    if not parecord or not monitor:
        print("[Audio] parecord/pactl or default sink monitor unavailable; closing audio stream.")
        conn.close()
        return

    rate, channels = 48000, 2
    proc = None
    try:
        conn.sendall(struct.pack(">II", rate, channels))
        print(f"[Audio] Streaming monitor source: {monitor} ({rate}Hz, {channels}ch)")
        proc = subprocess.Popen(
            [
                parecord,
                "--raw",
                "--device", monitor,
                "--format=s16le",
                f"--rate={rate}",
                f"--channels={channels}",
                "--latency-msec=20",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdout is not None
        while True:
            data = proc.stdout.read(4096)
            if not data:
                break
            conn.sendall(data)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    finally:
        print(f"[Audio] Client disconnected: {addr[0]}")
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
        conn.close()


def audio_server(host):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, AUDIO_PORT))
    srv.listen(2)
    print(f"[Audio] Listening on TCP {host}:{AUDIO_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_audio_client, args=(conn, addr), daemon=True).start()


def handle_mic_client(conn, addr):
    print(f"[Mic] Client connected: {addr[0]}:{addr[1]}")
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    proc = None
    try:
        hdr = b""
        while len(hdr) < 8:
            chunk = conn.recv(8 - len(hdr))
            if not chunk:
                return
            hdr += chunk
        rate, channels = struct.unpack(">II", hdr)
        pacat = shutil.which("pacat")
        if not pacat:
            print(f"[Mic] pacat not installed; draining tablet mic ({rate}Hz, {channels}ch) without playback.")
            while conn.recv(4096):
                pass
            return
        print(f"[Mic] Receiving tablet mic ({rate}Hz, {channels}ch) -> pacat")
        proc = subprocess.Popen(
            [
                pacat,
                "--raw",
                "--playback",
                "--format=s16le",
                f"--rate={rate}",
                f"--channels={channels}",
                "--latency-msec=20",
            ],
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdin is not None
        while True:
            data = conn.recv(4096)
            if not data:
                break
            proc.stdin.write(data)
            proc.stdin.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    finally:
        print(f"[Mic] Client disconnected: {addr[0]}")
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
        conn.close()


def mic_server(host):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, MIC_PORT))
    srv.listen(2)
    print(f"[Mic] Listening on TCP {host}:{MIC_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_mic_client, args=(conn, addr), daemon=True).start()


# ---------------------------------------------------------------------------
# HTTP APK Update Server
# ---------------------------------------------------------------------------
def _get_apk_info():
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


def update_server(host):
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
        srv = ThreadingHTTPServer((host, UPDATE_PORT), UpdateHandler)
        print(f"[Update] Serving APK updates on HTTP {host}:{UPDATE_PORT}")
        srv.serve_forever()
    except Exception as e:
        print(f"[Update] Failed to start update server: {e}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="MirrorTouch Linux Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help=f"Target FPS (default: {DEFAULT_FPS})")
    parser.add_argument("--bitrate", default=DEFAULT_BITRATE, help=f"Video bitrate (default: {DEFAULT_BITRATE})")
    parser.add_argument(
        "--encoder",
        default=os.environ.get("MIRRORTOUCH_ENCODER", "auto"),
        choices=["auto", "h264_nvenc", "h264_vaapi", "libx264"],
        help="H.264 encoder for X11 backend (default: auto)",
    )
    parser.add_argument(
        "--backend",
        default=os.environ.get("MIRRORTOUCH_BACKEND", "auto"),
        choices=["auto", "wayland", "x11"],
        help="Capture/input backend (default: auto)",
    )
    parser.add_argument("--display", default=None, help="X11 display (default: $DISPLAY or :0)")
    parser.add_argument("--check", action="store_true", help="Check dependencies and exit")
    args = parser.parse_args()

    disp = get_display(args.display)
    ffmpeg_exe = find_ffmpeg()
    xdotool_exe = shutil.which("xdotool")
    session_type = os.environ.get("XDG_SESSION_TYPE", "unknown")
    portal_ok, portal_msg = probe_wayland_portal()

    if args.backend == "auto":
        backend = "wayland" if (is_wayland() and portal_ok) else "x11"
    else:
        backend = args.backend

    if args.check:
        sw, sh = get_screen_size(disp)
        print(f"Session     : {session_type} (DISPLAY={disp})")
        print(f"Backend     : {backend}")
        print(f"Screen size : {sw}x{sh}")
        print(f"Wayland GSt : {'OK' if portal_ok else 'MISSING (' + portal_msg + ')'}")
        print(f"FFmpeg      : {ffmpeg_exe or 'MISSING'}")
        if ffmpeg_exe:
            print(f"X11 Encoder : {select_encoder(ffmpeg_exe, args.encoder)}")
        print(f"xdotool     : {xdotool_exe or 'MISSING (X11 input disabled)'}")
        print(f"parecord    : {shutil.which('parecord') or 'MISSING (audio disabled)'}")
        ips = get_local_ips()
        print(f"Local IP(s) : {', '.join(ips) if ips else 'none detected'}")
        ok = portal_ok if backend == "wayland" else bool(ffmpeg_exe)
        sys.exit(0 if ok else 1)

    wayland_session = None
    encoder = "x264enc (GStreamer)"

    if backend == "wayland":
        if not portal_ok:
            print(f"ERROR: Wayland backend unavailable ({portal_msg}).")
            print("       Try logging into an X11 session or installing GStreamer PipeWire plugins.")
            sys.exit(1)
        wayland_session = WaylandPortalSession(fps=args.fps, bitrate=args.bitrate)
        sw, sh = get_screen_size(disp)
    else:
        if not ffmpeg_exe:
            print("ERROR: ffmpeg not found! Run ./server/install_deps_linux.sh to install it.")
            sys.exit(1)
        encoder = select_encoder(ffmpeg_exe, args.encoder)
        sw, sh = get_screen_size(disp)

    ips = get_local_ips()

    print("=" * 60)
    print("  MirrorTouch Linux Server")
    print("=" * 60)
    print(f"  Session  : {session_type} (DISPLAY={disp})")
    print(f"  Backend  : {'Wayland Portal (PipeWire)' if wayland_session else 'X11 (x11grab)'}")
    print(f"  Encoder  : {encoder}")
    if wayland_session:
        print("  Input    : xdg-desktop-portal RemoteDesktop")
    else:
        print(f"  Input    : {'xdotool (' + xdotool_exe + ')' if xdotool_exe else 'DISABLED (install xdotool)'}")
    print(f"  Screen   : {sw}x{sh} @ {args.fps}fps ({args.bitrate})")
    print(f"  Video    : TCP {args.host}:{VIDEO_PORT}")
    print(f"  Input    : TCP {args.host}:{INPUT_PORT}")
    print(f"  Audio    : TCP {args.host}:{AUDIO_PORT}")
    print(f"  Mic      : TCP {args.host}:{MIC_PORT}")
    print(f"  Update   : HTTP {args.host}:{UPDATE_PORT}")
    print(f"  Discover : UDP {args.host}:{DISCOVERY_PORT}")
    print("  Enter one of these IPs in the MirrorTouch Android app:")
    for ip in ips:
        print(f"    -> {ip}")
    print("=" * 60)
    if wayland_session:
        print("TIP: On first phone connection, approve the desktop 'Share Screen'")
        print("     dialog to allow live video & touch control.")
    print("Press Ctrl+C to stop.\n")

    def _handle_sigterm(signum, frame):
        print("\n[MirrorTouch] Received stop signal, shutting down...")
        if wayland_session:
            wayland_session.close()
        os._exit(0)

    signal.signal(signal.SIGTERM, _handle_sigterm)

    threading.Thread(target=discovery_server, args=(args.host,), daemon=True).start()
    threading.Thread(target=input_server, args=(args.host, disp, wayland_session), daemon=True).start()
    threading.Thread(target=audio_server, args=(args.host,), daemon=True).start()
    threading.Thread(target=mic_server, args=(args.host,), daemon=True).start()
    threading.Thread(target=update_server, args=(args.host,), daemon=True).start()
    video_server(args.host, ffmpeg_exe, encoder, args.fps, disp, args.bitrate, wayland_session)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[MirrorTouch] Stopped.")
        os._exit(0)
