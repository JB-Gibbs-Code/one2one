#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# One_to_one_v3.2.pyw  --  profiles, one2one:// click-to-call, email invite, tray
# ===========================================================================
# v3.2 adds (call engine / screen-share / remote-control all unchanged):
#   • PROFILES replace contacts: the list shows full names; right-click a contact
#     for Open card / Edit / Call / Send Email / "This is me" / Delete. The
#     "This is me" profile (token 1) fills your name+email top-left -- enter data
#     once. Fields: Name, Nickname, Email, LAN IP, Public IP, Port. Seeded with
#     Jason (self) + Anita on first run; saved in profiles.json.
#   • one2one:// CLICK-TO-CALL link (registered URL scheme, HKCU, no admin).
#     "Send Email" opens a mailto draft (proposed time + clickable link). The
#     recipient clicks it -> their app launches, autosaves YOUR public IP to your
#     contact, and dials you -> your app rings -> Accept. A localhost single-
#     instance channel hands a clicked link to the already-running (tray) app.
#   • AUTOSAVE IPs: on link-click AND on every connect, both sides swap
#     name/nick/email/public_ip in the handshake and save it, so IPs self-heal.
#   • TRAY + START-WITH-WINDOWS: closing the window hides to tray and keeps
#     listening; tray = Open / Start with Windows / Quit. (Needs pystray.)
#   • Self-dial guard: calling your own address is blocked (your app IS the room).
#   NEW DEPS: pynput (control) + pystray (tray) -- both optional; the app still
#   runs without them (those features simply disable).
# ===========================================================================
# (Version renumbered: this is the former "v5" layout rebuild, rolled back to
#  v3.1. Engine/signaling/control are unchanged from the v4 work.)
# A LAYOUT-ONLY redesign over the call engine (engine/signaling/control untouched):
#   - Slim one-row top bar: Name / Email / Port, then LAN IP + Public IP to
#     the RIGHT of the port (the old stacked "My IP" box is gone).
#   - Contacts moved to the RIGHT side, above the chat.
#   - Video and chat fill the window; a DRAGGABLE sash between them resizes
#     camera vs chat (drag left/right). Starts ~66% video / 34% right column.
#   - Control buttons sit in a bottom bar (Zoom/Teams style); everything above
#     the video is condensed to the slim header + a one-line hint.
#   - Bigger default window (1320x880, min 980x620).
# ===========================================================================
# One_to_one_v4.pyw  --  WebRTC 1:1 video call + screen share + remote control
# ===========================================================================
# Designed by Jason, built by Claude.
#
# WHAT v4 ADDS vs v3  (Teams/Zoom-style screen sharing + remote control)
#   - BIDIRECTIONAL SCREEN SHARE on/off: either side can share their main
#     screen (Share Screen / Stop Sharing). Camera on/off and Mute unchanged.
#   - PER-PERSON POINTERS: while you view the other's shared screen, your
#     cursor position is sent to them and drawn as a labelled dot on their
#     actual screen (an always-on-top overlay) -- so each person sees the
#     other's pointer, like Teams/Zoom shared cursors. (You also see THEIR
#     real cursor, because it's captured in the shared video itself.)
#   - ASSUME / REQUEST CONTROL with explicit consent, mirroring Teams & Zoom:
#       * You can only request control of a screen that is BEING SHARED.
#       * The viewer clicks "Request Control"; the SHARER gets an Allow/Deny
#         prompt with a trust warning. NOTHING is injected until Allow.
#       * While granted, the controller's mouse move/click/scroll + keyboard
#         over the shared video drive the sharer's real mouse/keyboard (pynput).
#       * EITHER side ends it anytime: sharer "Stop Control (mine)", controller
#         "Release Control"; it also ends on Stop Sharing / Hang Up.
#   Consent is per-request and revocable; input is injected ONLY while an
#   active grant exists (T_INPUT received without a live grant is ignored).
#
#   NEW DEPENDENCY: pynput (injects mouse/keyboard on the shared machine). If
#   pynput is missing everything else still runs and control is just disabled.
#   The OVERLAY dot uses a Windows "transparent color" borderless window; on
#   other OSes it degrades to a small coloured box (harmless).
#
# WHAT v3 IS (unchanged core)
#   The one_to_one_v2.1 engine on a per-peer architecture (PeerSession objects
#   in self.sessions, MAX_PEERS gate, tile grid). The live media path -- WebRTC
#   VP8 video / Opus audio, auto-signaling over a direct TCP socket, ring /
#   answer / decline, chat -- is unchanged. Still 1:1 (MAX_PEERS = 1); the
#   GROUP-TODO seams from v3 remain in place.
#
# HOW IT CONNECTS  (unchanged)
#   Signaling + ring + chat + pointer + control: a direct TCP connection to the
#   person you call. The person BEING CALLED must be reachable -> forward port
#   5000 (TCP) on their router once per PC. Same home WiFi needs no router step.
#   Audio/video: WebRTC through a free public STUN server.
#
# DEPENDENCIES (install once):
#   pip install aiortc av opencv-python numpy pillow mss sounddevice pynput pystray
#   Runs text-only if a camera/mic/library is missing; control needs pynput.
# ===========================================================================

import os
import math
import socket
import struct
import threading
import queue
import json
import time
import asyncio
import fractions
import sys
import subprocess
import webbrowser
import datetime
import urllib.parse

import tkinter as tk
from tkinter import ttk, messagebox

# ---- WebRTC stack ---------------------------------------------------------
try:
    from aiortc import (RTCPeerConnection, RTCSessionDescription,
                        RTCConfiguration, RTCIceServer, VideoStreamTrack)
    from aiortc.mediastreams import AudioStreamTrack, MediaStreamError
    import av
    HAVE_AIORTC = True
except Exception as _e:
    HAVE_AIORTC = False
    _AIORTC_ERR = str(_e)

# ---- optional media libs --------------------------------------------------
try:
    import numpy as np
except Exception:
    np = None
try:
    import cv2
except Exception:
    cv2 = None
try:
    from PIL import Image, ImageTk
except Exception:
    Image = ImageTk = None
try:
    import mss
except Exception:
    mss = None
try:
    import sounddevice as sd
except Exception:
    sd = None
try:
    import winsound
except Exception:
    winsound = None

# ---- input injection for remote control (optional) ------------------------
try:
    from pynput.mouse import Controller as _MouseController, Button as _Button
    from pynput.keyboard import Controller as _KeyboardController, Key as _Key
    HAVE_PYNPUT = True
except Exception:
    HAVE_PYNPUT = False

# ---- optional: system tray + Windows registry (tray / autostart / URL scheme)
try:
    import pystray
    HAVE_PYSTRAY = True
except Exception:
    HAVE_PYSTRAY = False
try:
    import winreg
except Exception:
    winreg = None

STUN = RTCConfiguration(iceServers=[RTCIceServer(urls="stun:stun.l.google.com:19302")]) \
    if HAVE_AIORTC else None

# ---- signaling protocol over the TCP socket -------------------------------
T_HELLO = 4     # json {name, email}
T_TEXT  = 3     # utf-8 chat
T_SDP   = 5     # json {type: offer|answer, sdp}
T_BYE   = 9     # hang up / decline / busy
# --- v4 screen-control + pointer messages (over the same TCP socket) -------
T_POINTER     = 6    # json {nx, ny}  cursor over the shared view (0..1)
T_CTL_REQUEST = 7    # viewer asks the sharer for control
T_CTL_GRANT   = 8    # sharer approves control
T_CTL_DENY    = 10   # sharer denies control
T_CTL_REVOKE  = 11   # sharer takes control back
T_CTL_RELEASE = 12   # controller gives up control
T_INPUT       = 13   # json input event injected on the sharer's machine
T_SHARE       = 14   # json {sharing: bool}  I started/stopped sharing my screen

PORT_DEFAULT = 5000
AUDIO_RATE = 48000
AUDIO_SAMPLES = 960

# >>> GROUP SEAM: raise this (and do the 3 media GROUP-TODOs in the header)
#     to allow more than one simultaneous peer. Everything else below already
#     keys off per-peer sessions, so the UI/chat/connection layer scales.
MAX_PEERS = 1

APP_NAME = "One_to_one"
URL_SCHEME = "one2one"              # one2one://call?host=...&port=...&name=...
CTRL_PORT = 5051                    # localhost single-instance / link-handoff port
APP_DIR = os.path.join(os.path.expanduser("~"), ".one_to_one")
PROFILES_FILE = os.path.join(APP_DIR, "profiles.json")
SETTINGS_FILE = os.path.join(APP_DIR, "settings.json")

# Seed profiles on first run (token 1 = you / self).
DEFAULT_PROFILES = [
    {"token": 1, "name": "Jason Gibbs", "nick": "Jason",
     "email": "jason.gibbs2023@gmail.com", "lan_ip": "192.168.1.198",
     "public_ip": "138.88.158.29", "port": 5000, "is_self": True},
    {"token": 2, "name": "Anita Gibbs", "nick": "Mom",
     "email": "agibbs2987@hotmail.com", "lan_ip": "", "public_ip": "",
     "port": 5000, "is_self": False},
]


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def read_frame(sock):
    header = recv_exact(sock, 5)
    if header is None:
        return None
    ftype, length = struct.unpack(">BI", header)
    payload = recv_exact(sock, length) if length else b""
    if payload is None:
        return None
    return ftype, payload


def send_frame(sock, ftype, payload, lock=None):
    data = struct.pack(">BI", ftype, len(payload)) + payload
    if lock:
        with lock:
            sock.sendall(data)
    else:
        sock.sendall(data)


def load_profiles():
    try:
        with open(PROFILES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data:
            # Fill any missing keys so older files stay compatible.
            for p in data:
                for k, v in (("token", 0), ("name", ""), ("nick", ""),
                             ("email", ""), ("lan_ip", ""), ("public_ip", ""),
                             ("port", PORT_DEFAULT), ("is_self", False),
                             ("web_base", "")):
                    p.setdefault(k, v)
            return data
    except Exception:
        pass
    return [dict(p) for p in DEFAULT_PROFILES]


def save_profiles(profiles):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(PROFILES_FILE, "w", encoding="utf-8") as f:
            json.dump(profiles, f, indent=2)
    except Exception:
        pass


def load_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"email_reminder": True}


def save_settings(settings):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
    except Exception:
        pass


def _py_launcher(windowed=True):
    """Command prefix that launches Python, handling Microsoft Store Python
    (whose full WindowsApps path can't be invoked from the shell/registry)."""
    exe = sys.executable or "python"
    low = exe.lower()
    if "windowsapps" in low:
        return "pythonw" if windowed else "python"
    if windowed and low.endswith("python.exe"):
        cand = exe[:-len("python.exe")] + "pythonw.exe"
        if os.path.exists(cand):
            exe = cand
    return f'"{exe}"'


def _script_path():
    try:
        return os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0] else __file__)
    except Exception:
        return os.path.abspath(__file__)


# =========================================================================
#  MEDIA TRACKS (outgoing)  --  carried over verbatim from v2.1.
#
#  GROUP-TODO (#1 / #2): these open their own camera/mic per connection. That
#  is correct for one peer. For group, replace the direct cv2/mss/sd access
#  here with reads from a single shared capture source owned by the app, so N
#  peer connections share one camera grab and one mic stream.
# =========================================================================
class CameraScreenTrack(VideoStreamTrack if HAVE_AIORTC else object):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.cap = cv2.VideoCapture(0) if cv2 else None
        if self.cap is not None and not self.cap.isOpened():
            self.cap = None
        self.sct = mss.mss() if mss else None

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        img = None
        if self.app.sharing_screen and self.sct is not None and np is not None:
            try:
                mon = self.sct.monitors[1]
                bgra = np.array(self.sct.grab(mon))
                img = cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGB)
                h, w = img.shape[:2]
                if w > 1280:
                    img = cv2.resize(img, (1280, int(1280 * h / w)))
            except Exception:
                img = None
        if img is None and self.cap is not None and self.app.camera_on:
            ok, bgr = self.cap.read()
            if ok:
                img = cv2.cvtColor(cv2.resize(bgr, (640, 480)), cv2.COLOR_BGR2RGB)
                # Stash the camera frame so the UI can show a local self-view
                # (the split screen / PiP). Only the camera, never the screen.
                try: self.app._local_cam_np = img
                except Exception: pass
        # Camera off (and not screen-sharing) -> send a black frame, so the
        # stream stays alive and synced but shows no video. Audio is separate.
        if img is None and np is not None:
            img = np.zeros((480, 640, 3), dtype=np.uint8)
        frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(img), format="rgb24")
        frame.pts = pts
        frame.time_base = time_base
        return frame


class MicTrack(AudioStreamTrack if HAVE_AIORTC else object):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self._timestamp = 0
        self._start = None
        self.buf = queue.Queue(maxsize=50)
        self.stream = None
        if sd is not None and np is not None:
            try:
                self.stream = sd.InputStream(samplerate=AUDIO_RATE, channels=1, dtype="int16",
                                             blocksize=AUDIO_SAMPLES, callback=self._cb)
                self.stream.start()
            except Exception:
                self.stream = None

    def _cb(self, indata, frames, t, status):
        try:
            self.buf.put_nowait(indata.copy())
        except queue.Full:
            pass

    async def recv(self):
        if self._start is None:
            self._start = time.time(); self._timestamp = 0
        else:
            self._timestamp += AUDIO_SAMPLES
            wait = self._start + (self._timestamp / AUDIO_RATE) - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
        data = None
        if self.stream is not None and not self.app.muted:
            try:
                data = self.buf.get_nowait()
            except queue.Empty:
                data = None
        if data is None:
            data = np.zeros((AUDIO_SAMPLES, 1), dtype="int16")
        frame = av.AudioFrame.from_ndarray(data.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = AUDIO_RATE
        frame.pts = self._timestamp
        frame.time_base = fractions.Fraction(1, AUDIO_RATE)
        return frame


# =========================================================================
#  PEER SESSION  --  all per-peer state, extracted from v2.1's app.
# =========================================================================
class PeerSession:
    def __init__(self, app, conn, peer_name, is_offerer, peer_id):
        self.app = app
        self.sock = conn
        self.name = peer_name
        self.is_offerer = is_offerer
        self.peer_id = peer_id

        self.pc = None                       # this peer's RTCPeerConnection
        self.audio_out = None                # this peer's audio output stream
        self.remote_q = queue.Queue(maxsize=2)   # this peer's incoming frames
        self.send_lock = threading.Lock()
        self.alive = True

        # UI tile (set by the app when it creates the tile)
        self.tile_frame = None
        self.tile_label = None
        self._imgtk = None
        self._disp = None        # (off_x, off_y, w, h) of the drawn frame in the tile
        self._last_send = 0.0    # pointer/move send throttle

        # --- v4 screen-control state ---
        self.remote_sharing = False    # is the OTHER side sharing their screen?
        self.controlling = False       # am I controlling THEIR screen? (viewer)
        self.being_controlled = False  # is the OTHER side controlling MINE? (sharer)
        self.ctl_requested = False     # my outgoing request is pending
        self.remote_pointer = None     # (nx, ny) of their cursor over MY shared screen

    # ---- lifecycle --------------------------------------------------------
    def start(self):
        threading.Thread(target=self._reader_loop, daemon=True).start()
        if self.is_offerer:
            self.app.run(self._start_offer())   # caller kicks off WebRTC

    def _reader_loop(self):
        try:
            while self.alive:
                fr = read_frame(self.sock)
                if fr is None:
                    break
                ftype, payload = fr
                if ftype == T_TEXT:
                    self.app.log(self.name, payload.decode("utf-8", "replace"))
                elif ftype == T_SDP:
                    try:
                        obj = json.loads(payload.decode("utf-8"))
                        self.app.run(self._on_sdp(obj))
                    except Exception:
                        pass
                elif ftype == T_SHARE:
                    try: obj = json.loads(payload.decode("utf-8"))
                    except Exception: obj = {}
                    self.remote_sharing = bool(obj.get("sharing"))
                    self.app.on_remote_share_changed(self)
                elif ftype == T_POINTER:
                    try: obj = json.loads(payload.decode("utf-8"))
                    except Exception: obj = {}
                    self.remote_pointer = (obj.get("nx"), obj.get("ny"))
                    self.app.on_remote_pointer(self)
                elif ftype == T_CTL_REQUEST:
                    self.app.on_control_requested(self)
                elif ftype == T_CTL_GRANT:
                    self.controlling = True
                    self.app.on_control_granted(self)
                elif ftype == T_CTL_DENY:
                    self.app.on_control_denied(self)
                elif ftype == T_CTL_REVOKE:
                    self.controlling = False
                    self.app.on_control_revoked(self)
                elif ftype == T_CTL_RELEASE:
                    self.being_controlled = False
                    self.app.on_control_released(self)
                elif ftype == T_INPUT:
                    # SAFETY GATE: inject only while this peer holds a live grant.
                    if self.being_controlled:
                        try: ev = json.loads(payload.decode("utf-8"))
                        except Exception: ev = None
                        if ev:
                            self.app.inject_input(ev)
                elif ftype == T_BYE:
                    break
        except Exception:
            pass
        self.teardown("Call ended.")

    def send_tcp(self, ftype, payload):
        if not self.sock:
            return
        try:
            send_frame(self.sock, ftype, payload, lock=self.send_lock)
        except Exception:
            self.teardown("Connection lost.")

    # ---- WebRTC (per peer) ------------------------------------------------
    def _new_pc(self):
        pc = RTCPeerConnection(STUN)

        @pc.on("track")
        def on_track(track):
            if track.kind == "video":
                asyncio.ensure_future(self._consume_video(track))
            elif track.kind == "audio":
                asyncio.ensure_future(self._consume_audio(track))

        @pc.on("connectionstatechange")
        async def on_state():
            self.app.set_status(f"Media ({self.name}): {pc.connectionState}")
            if pc.connectionState in ("failed", "closed"):
                pass
        return pc

    def _add_media(self, pc):
        # GROUP-TODO (#1/#2): swap these two for shared-source tracks.
        pc.addTrack(MicTrack(self.app))
        pc.addTrack(CameraScreenTrack(self.app))

    async def _wait_ice(self, pc, timeout=10):
        start = time.time()
        while pc.iceGatheringState != "complete" and time.time() - start < timeout:
            await asyncio.sleep(0.1)

    async def _start_offer(self):
        self.pc = self._new_pc()
        self._add_media(self.pc)
        offer = await self.pc.createOffer()
        await self.pc.setLocalDescription(offer)
        await self._wait_ice(self.pc)
        self.send_tcp(T_SDP, json.dumps(
            {"type": self.pc.localDescription.type,
             "sdp": self.pc.localDescription.sdp}).encode("utf-8"))

    async def _on_sdp(self, obj):
        desc = RTCSessionDescription(sdp=obj["sdp"], type=obj["type"])
        if obj["type"] == "offer":
            self.pc = self._new_pc()
            self._add_media(self.pc)
            await self.pc.setRemoteDescription(desc)
            answer = await self.pc.createAnswer()
            await self.pc.setLocalDescription(answer)
            await self._wait_ice(self.pc)
            self.send_tcp(T_SDP, json.dumps(
                {"type": self.pc.localDescription.type,
                 "sdp": self.pc.localDescription.sdp}).encode("utf-8"))
        elif obj["type"] == "answer" and self.pc is not None:
            await self.pc.setRemoteDescription(desc)

    async def _consume_video(self, track):
        while True:
            try:
                frame = await track.recv()
            except MediaStreamError:
                break
            if Image is None:
                continue
            try:
                img = frame.to_ndarray(format="rgb24")
                if self.remote_q.full():
                    try: self.remote_q.get_nowait()
                    except queue.Empty: pass
                self.remote_q.put_nowait(Image.fromarray(img))
            except Exception:
                pass

    async def _consume_audio(self, track):
        while True:
            try:
                frame = await track.recv()
            except MediaStreamError:
                break
            if sd is None or np is None:
                continue
            try:
                data = frame.to_ndarray()
                ch = data.shape[0] if data.ndim == 2 else 1
                samples = data.T if data.ndim == 2 else data.reshape(-1, 1)
                rate = frame.sample_rate or AUDIO_RATE
                # GROUP-TODO (#3): for N peers, mix into ONE shared OutputStream
                # instead of a stream per session.
                if self.audio_out is None:
                    self.audio_out = sd.OutputStream(samplerate=rate, channels=ch, dtype="int16")
                    self.audio_out.start()
                self.audio_out.write(np.ascontiguousarray(samples))
            except Exception:
                pass

    # ---- teardown ---------------------------------------------------------
    def teardown(self, reason="Call ended."):
        if not self.alive:
            return
        self.alive = False
        self.controlling = False
        self.being_controlled = False
        if self.pc is not None:
            try:
                self.app.run(self.pc.close())
            except Exception:
                pass
            self.pc = None
        try:
            if self.audio_out:
                self.audio_out.stop(); self.audio_out.close()
        except Exception:
            pass
        self.audio_out = None
        self.app._safe_close(self.sock); self.sock = None
        try:
            while True:
                self.remote_q.get_nowait()
        except queue.Empty:
            pass
        self.app._on_session_ended(self, reason)


# =========================================================================
#  APP
# =========================================================================
class VideoChatV3_2:
    # keysym (Tk) -> pynput Key attribute name, for non-printable keys
    _KEYMAP = {
        "Return": "enter", "BackSpace": "backspace", "Tab": "tab",
        "Escape": "esc", "space": "space", "Delete": "delete",
        "Up": "up", "Down": "down", "Left": "left", "Right": "right",
        "Home": "home", "End": "end", "Prior": "page_up", "Next": "page_down",
        "Shift_L": "shift", "Shift_R": "shift", "Control_L": "ctrl",
        "Control_R": "ctrl", "Alt_L": "alt", "Alt_R": "alt_r",
        "Caps_Lock": "caps_lock",
    }

    def __init__(self, root, launch_url=None):
        self.root = root
        self.root.title("One_to_one v3.2 — WebRTC 1:1 + screen share + remote control")
        self.root.geometry("1320x880")
        self.root.minsize(980, 620)

        self.listener = None
        self.listen_on = True
        self._ringing = False

        # >>> GROUP SEAM: per-peer sessions keyed by id (one at a time for now)
        self.sessions = {}          # peer_id -> PeerSession
        self._next_id = 1

        self.sharing_screen = False
        self.camera_on = False   # default camera OFF at startup (click Camera On)
        self.muted = False
        self.room_open = False   # "room of one": auto-accept incoming while True
        self.always_on = False   # keep running in the tray / start with Windows

        # v4 remote-control plumbing
        self.mouse = _MouseController() if HAVE_PYNPUT else None
        self.keyboard = _KeyboardController() if HAVE_PYNPUT else None
        self.share_region = None     # (left, top, width, height) of the shared monitor
        self.pointer_overlay = None  # lazy (Toplevel, Canvas) showing their cursor
        # local self-view preview (shown while a room is open, before anyone joins)
        self._preview_cap = None
        self._preview_on = False
        self.preview_label = None
        self._preview_imgtk = None
        self._local_cam_np = None     # latest local camera frame (for self-view)
        self._last_full_disp = None   # drawn rect of the full-screen surface
        self._share_border = None     # green monitor border while sharing

        self.local_ip = get_local_ip()
        self.public_ip = None
        self.port = PORT_DEFAULT
        self.launch_url = launch_url
        self._tray = None

        self.profiles = load_profiles()
        self.settings = load_settings()
        # identity vars (filled from the "this is me" profile)
        self.name_var = tk.StringVar()
        self.email_var = tk.StringVar()
        self.nick_var = tk.StringVar()
        self.ident_var = tk.StringVar()
        self.lan_ip_var = tk.StringVar(value=self.local_ip)
        self.public_ip_var = tk.StringVar(value="looking up…")
        self.port_var = tk.StringVar(value=str(PORT_DEFAULT))

        # asyncio loop thread for aiortc
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self._run_loop, daemon=True).start()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._compose_video()
        self._apply_self_identity()
        self._refresh_profiles()

        # Best-effort OS integration (never fatal): click-to-call link + autostart.
        self._register_url_scheme()
        self._start_tray()
        threading.Thread(target=self._control_loop, daemon=True).start()

        if not HAVE_AIORTC:
            messagebox.showerror("Missing dependency",
                "WebRTC libraries not installed.\n\n"
                "pip install aiortc av opencv-python numpy pillow mss sounddevice pynput pystray\n\n"
                f"Detail: {_AIORTC_ERR}")
            return

        threading.Thread(target=self._fetch_public_ip, daemon=True).start()
        threading.Thread(target=self._listen_loop, daemon=True).start()

        # If launched from a one2one:// link, act on it; otherwise ask how to start.
        if self.launch_url:
            self.root.after(900, lambda: self._dispatch_url(self.launch_url))
        else:
            self.root.after(500, self._startup_choice)

    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    # -------------------------------------------------------- capacity / state
    def at_capacity(self):
        return len(self.sessions) >= MAX_PEERS

    def any_active(self):
        return len(self.sessions) > 0

    # ================================================================== UI
    def _build_ui(self):
        # ---- slim top bar: identity + IPs (LAN/Public to the RIGHT of port) --
        header = ttk.Frame(self.root, padding=(8, 6)); header.pack(fill="x")
        # Top-left identity comes from the "This is me" profile (set once, via
        # right-click a contact -> This is me).
        ttk.Label(header, textvariable=self.ident_var, font=("Segoe UI", 10, "bold"),
                  foreground="#1f4e79").pack(side="left")
        ttk.Separator(header, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Label(header, text="LAN IP:").pack(side="left")
        ttk.Label(header, textvariable=self.lan_ip_var, foreground="#06c").pack(side="left", padx=(2, 10))
        ttk.Label(header, text="Public IP:").pack(side="left")
        ttk.Label(header, textvariable=self.public_ip_var, foreground="#0a5").pack(side="left", padx=(2, 6))
        ttk.Button(header, text="Copy", width=6, command=self._copy_public_ip).pack(side="left")
        ttk.Label(header, text="Port:").pack(side="left", padx=(10, 0))
        ttk.Entry(header, textvariable=self.port_var, width=6).pack(side="left", padx=(2, 0))
        # Full instructions (the old long directions) live behind this top-right button.
        ttk.Button(header, text="Instructions", command=self._show_instructions).pack(side="right")
        # Setup sits to the LEFT of Instructions; installs the Python dependencies.
        ttk.Button(header, text="Setup", command=self._run_setup).pack(side="right", padx=(0, 6))

        # ---- one-line hint (condensed from the old directions block) ---------
        tip = ("Pair once (trade IPs; forward TCP 5000 on the router), add a Contact → Call.   "
               "Share Screen, then the viewer can Request Control (you Allow/Deny).   "
               "Drag the center bar to resize video vs chat.")
        tk.Label(self.root, text=tip, justify="left", anchor="w", bg="#f3f3f0", fg="#555",
                 font=("Segoe UI", 8), padx=10, pady=3, relief="groove", bd=1).pack(fill="x", padx=8)

        # ---- bottom control bar (Zoom/Teams-style) ---------------------------
        btns = ttk.Frame(self.root, padding=(8, 6)); btns.pack(fill="x")
        self.share_btn = ttk.Button(btns, text="Share Screen", command=self.toggle_screen, state="disabled")
        self.share_btn.pack(side="left")
        self.camera_btn = ttk.Button(btns, text="Camera On", command=self.toggle_camera, state="disabled")
        self.camera_btn.pack(side="left", padx=4)
        self.mute_btn = ttk.Button(btns, text="Mute", command=self.toggle_mute, state="disabled")
        self.mute_btn.pack(side="left", padx=4)
        self.control_btn = ttk.Button(btns, text="Request Control",
                                      command=self.toggle_control, state="disabled")
        self.control_btn.pack(side="left", padx=4)
        self.stopctl_btn = ttk.Button(btns, text="Stop Control (mine)",
                                      command=self.stop_being_controlled, state="disabled")
        self.stopctl_btn.pack(side="left", padx=4)
        self.hangup_btn = ttk.Button(btns, text="Hang Up", command=self.hangup, state="disabled")
        self.hangup_btn.pack(side="left", padx=4)
        self.status_var = tk.StringVar(value="Starting…")
        ttk.Label(btns, textvariable=self.status_var, foreground="#555").pack(side="right")

        # ---- main area: VIDEO | (CONTACTS + CHAT) with a draggable sash ------
        self.split = tk.PanedWindow(self.root, orient="horizontal", sashwidth=7,
                                    sashrelief="raised", bg="#b8bcc4", bd=0,
                                    showhandle=True)
        self.split.pack(fill="both", expand=True, padx=8, pady=(4, 4))

        # left pane: the big video stage
        # >>> GROUP SEAM: the remote video area is a grid container of tiles.
        self.stage = tk.Frame(self.split, bg="#101317")
        self.stage_hint = tk.Label(self.stage, text="(remote video appears here)",
                                   bg="#101317", fg="#888")
        self.stage_hint.place(relx=0.5, rely=0.5, anchor="center")
        # Composition surfaces (placed/hidden each frame by _compose_video):
        self.v_full = tk.Label(self.stage, bg="#101317", fg="#888", bd=0)
        self.v_left = tk.Label(self.stage, bg="#0b0d10", fg="#888", bd=0)
        self.v_right = tk.Label(self.stage, bg="#0b0d10", fg="#888", bd=0)
        self.pip = tk.Frame(self.stage, bg="#000000", bd=1, relief="solid")
        self.pip_a = tk.Label(self.pip, bg="#000000", fg="#ddd", font=("Segoe UI", 8))
        self.pip_a.pack(fill="both", expand=True)
        # Remote-control / pointer input happens over the shared screen (v_full).
        self.v_full.bind("<Motion>", self._on_tile_motion)
        self.v_full.bind("<Button-1>", lambda e: self._on_tile_click(e, "left", True))
        self.v_full.bind("<ButtonRelease-1>", lambda e: self._on_tile_click(e, "left", False))
        self.v_full.bind("<Button-3>", lambda e: self._on_tile_click(e, "right", True))
        self.v_full.bind("<ButtonRelease-3>", lambda e: self._on_tile_click(e, "right", False))
        self.v_full.bind("<MouseWheel>", self._on_tile_wheel)
        self.split.add(self.stage, minsize=420, stretch="always")

        # right pane: contacts on top, chat filling the rest
        right = ttk.Frame(self.split)
        self.split.add(right, minsize=280, stretch="never")

        pbox = ttk.LabelFrame(right, text="Contacts", padding=6)
        pbox.pack(fill="x", pady=(0, 6))
        self.contacts_list = tk.Listbox(pbox, height=6)
        self.contacts_list.pack(fill="x")
        self.contacts_list.bind("<Double-Button-1>", lambda e: self.call_selected())
        self.contacts_list.bind("<Button-3>", self._profile_menu)   # right-click menu
        prow = ttk.Frame(pbox); prow.pack(fill="x", pady=(6, 0))
        ttk.Button(prow, text="New", command=self._new_profile).pack(side="left")
        ttk.Button(prow, text="📞 Call", command=self.call_selected).pack(side="left", padx=3)
        ttk.Button(prow, text="✉ Email", command=self._email_selected).pack(side="left", padx=3)
        ttk.Label(pbox, text="Right-click a contact: Card · Edit · This-is-me · Delete",
                  font=("Segoe UI", 8), foreground="#777").pack(anchor="w", pady=(4, 0))

        chat = ttk.LabelFrame(right, text="Chat", padding=6)
        chat.pack(fill="both", expand=True)
        self.chat_log = tk.Text(chat, width=30, state="disabled", wrap="word")
        self.chat_log.pack(fill="both", expand=True, pady=(0, 4))
        row = ttk.Frame(chat); row.pack(fill="x")
        self.msg_var = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.msg_var); e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda ev: self.send_text())
        ttk.Button(row, text="Send", command=self.send_text).pack(side="left", padx=4)

        # Place the sash at ~66% once the window has a real width.
        self.root.after(250, self._init_sash)

    def _init_sash(self):
        try:
            self.split.update_idletasks()
            w = self.split.winfo_width()
            if w > 1:
                self.split.sash_place(0, int(w * 0.66), 1)
        except Exception:
            pass

    # ------------------------------------------------- tile grid (group-ready)
    def _make_tile(self, session):
        self.stage_hint.place_forget()
        frame = tk.Frame(self.stage, bg="black", bd=1, relief="solid")
        label = tk.Label(frame, bg="black", fg="#888",
                         text=f"{session.name}\n(connecting…)")
        label.pack(fill="both", expand=True)
        name = tk.Label(frame, text=session.name, bg="#000000", fg="#ddd",
                        font=("Segoe UI", 9), anchor="w")
        name.pack(fill="x", side="bottom")
        # v4: pointer + control input over the remote video view.
        label.bind("<Motion>", lambda e, s=session: self._on_tile_motion(s, e))
        label.bind("<Button-1>", lambda e, s=session: self._on_tile_click(s, e, "left", True))
        label.bind("<ButtonRelease-1>", lambda e, s=session: self._on_tile_click(s, e, "left", False))
        label.bind("<Button-3>", lambda e, s=session: self._on_tile_click(s, e, "right", True))
        label.bind("<ButtonRelease-3>", lambda e, s=session: self._on_tile_click(s, e, "right", False))
        label.bind("<MouseWheel>", lambda e, s=session: self._on_tile_wheel(s, e))
        session.tile_frame = frame
        session.tile_label = label
        self._relayout_tiles()

    def _remove_tile(self, session):
        if session.tile_frame is not None:
            try:
                session.tile_frame.destroy()
            except Exception:
                pass
            session.tile_frame = None
            session.tile_label = None
        self._relayout_tiles()
        if not self.sessions:
            self.stage_hint.place(relx=0.5, rely=0.5, anchor="center")

    def _relayout_tiles(self):
        tiles = [s.tile_frame for s in self.sessions.values() if s.tile_frame is not None]
        for c in range(8):
            self.stage.columnconfigure(c, weight=0)
            self.stage.rowconfigure(c, weight=0)
        n = len(tiles)
        if n == 0:
            return
        cols = max(1, math.ceil(math.sqrt(n)))
        rows = max(1, math.ceil(n / cols))
        for i, tf in enumerate(tiles):
            r, c = divmod(i, cols)
            tf.grid(row=r, column=c, sticky="nsew", padx=2, pady=2)
        for c in range(cols):
            self.stage.columnconfigure(c, weight=1)
        for r in range(rows):
            self.stage.rowconfigure(r, weight=1)

    # ------------------------------------------------------------- helpers
    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    def log(self, who, text):
        def _a():
            self.chat_log.configure(state="normal")
            self.chat_log.insert("end", f"{who}: {text}\n")
            self.chat_log.see("end")
            self.chat_log.configure(state="disabled")
        self.root.after(0, _a)

    def _fetch_public_ip(self):
        import urllib.request
        detected = None
        for url in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://icanhazip.com"):
            try:
                with urllib.request.urlopen(url, timeout=6) as r:
                    ip = r.read().decode("utf-8", "replace").strip()
                if ip:
                    detected = ip
                    break
            except Exception:
                continue
        me = self.self_profile()
        manual = (me.get("public_ip") or "").strip() if me else ""
        if not detected:
            if not manual:
                self.root.after(0, lambda: self.public_ip_var.set("(lookup failed — set it manually)"))
            return
        self.public_ip = detected
        if manual:
            # You set one by hand (e.g. 138.88.158.29) — keep it; don't overwrite.
            return
        if me is not None:
            me["public_ip"] = detected
            save_profiles(self.profiles)
        self.root.after(0, lambda i=detected: self.public_ip_var.set(i))

    def _copy_public_ip(self):
        if self.public_ip:
            self.root.clipboard_clear(); self.root.clipboard_append(self.public_ip)
            self.set_status("Public IP copied.")

    def _show_instructions(self):
        text = (
            "One_to_one v3.2 — 1:1 video calling with screen share, remote control,\n"
            "profiles, click-to-call links, and an email invite.\n"
            "=====================================================================\n\n"
            "FIRST-TIME SETUP\n"
            "   1. Click Setup (top-right) once to install the Python libraries.\n"
            "   2. Right-click your own contact → “This is me”. Your name + email show\n"
            "      top-left. Right-click → Edit to set your LAN IP and Public IP.\n"
            "   3. To be reachable over the internet, forward port 5000 (TCP) on your\n"
            "      router to this PC — once per PC. (Same-WiFi calls use the LAN IP and\n"
            "      need no forwarding.)\n\n"
            "CONTACTS (right side)\n"
            "   The list shows full names. RIGHT-CLICK a contact for:\n"
            "     • Open contact card — view name, nickname, email, IPs, user #.\n"
            "     • Edit… — change Name, Nickname, Email, LAN IP, Public IP, Port.\n"
            "     • Call / Send Email.\n"
            "     • “This is me” — make that profile you (top-left identity).\n"
            "     • Delete.\n"
            "   Buttons: New · Call · Email.  Double-click a contact to Call.\n\n"
            "TO CALL\n"
            "   Pick a contact → Call (or double-click).  They ring and see your name;\n"
            "   on Answer, video + audio connect automatically.  Chat works as soon as\n"
            "   you're connected, even before video.\n\n"
            "TWO WAYS TO CONNECT (1:1)\n"
            "   A) Direct ring — click the OTHER person's link (or Call them). Their app\n"
            "      rings; they click Accept. (Teams-style.)\n"
            "   B) Open a room — click YOUR OWN link, or select yourself → Call. Your room\n"
            "      opens and listens. Forward the link; while the room is open, whoever\n"
            "      clicks it JOINS AUTOMATICALLY (no Accept). Press “Close Room” (the Hang\n"
            "      Up button) to stop waiting. The same button ends a live call.\n\n"
            "EMAIL INVITE + CLICK-TO-CALL LINK  (like a Teams / Zoom link)\n"
            "   Select a contact → ✉ Email (or right-click → Send Email).  A pre-filled\n"
            "   email draft opens with a proposed time and a one2one:// link.  Hit Send.\n"
            "   When they click the link, their app opens, saves your current Public IP\n"
            "   to your contact automatically, and calls you — your app RINGS → Accept.\n"
            "   (If a webmail shows the link as plain text, copy it into the address bar.)\n\n"
            "IPs SELF-HEAL\n"
            "   Clicking a link, and every successful call, auto-saves the other person's\n"
            "   latest Public IP to their contact — so changing IPs mostly fix themselves.\n\n"
            "ALWAYS READY TO RING (tray)\n"
            "   Closing the window hides it to the system tray and keeps listening, so a\n"
            "   clicked link can still ring you.  Tray icon → Open / Start with Windows /\n"
            "   Quit.  (Needs pystray — included in Setup.)\n\n"
            "IN-CALL CONTROLS (bottom bar)\n"
            "     • Share Screen   — show your main screen instead of your camera.\n"
            "     • Camera Off/On  — stop / resume sending your camera video.\n"
            "     • Mute / Unmute  — stop / resume your microphone.\n"
            "     • Hang Up        — end the call.\n\n"
            "SCREEN SHARE + REMOTE CONTROL  (like Teams / Zoom)\n"
            "   1. One person clicks Share Screen.\n"
            "   2. The viewer sees that screen; moving their cursor over it shows a labelled\n"
            "      pointer dot on the sharer's screen.\n"
            "   3. The viewer clicks Request Control;  the sharer gets an Allow / Deny prompt.\n"
            "   4. Once allowed, the viewer's mouse (move / click / scroll) and keyboard over\n"
            "      the shared video drive the sharer's real computer.\n"
            "   5. Either side ends it anytime — sharer: “Stop Control (mine)”;\n"
            "      controller: “Release Control”.  It also ends on Stop Sharing / Hang Up.\n\n"
            "LAYOUT\n"
            "   Drag the center bar left / right to resize the video vs the chat / contacts side.\n\n"
            "REQUIREMENTS / INSTALL  (the Setup button runs this for you)\n"
            "   pip install aiortc av opencv-python numpy pillow mss sounddevice pynput pystray\n"
            "     • Camera / mic / video work without pynput;  REMOTE CONTROL needs pynput on\n"
            "       the machine being controlled.  TRAY needs pystray.\n"
            "     • The app still runs text-only (chat) if a camera / mic / library is missing.\n\n"
            "TROUBLESHOOTING\n"
            "     • Can't connect over the internet → confirm port 5000 TCP is forwarded on the\n"
            "       callee's router, and you're using their Public IP / DDNS (not the LAN IP).\n"
            "     • A clicked link does nothing → the other person must have run this app at\n"
            "       least once (it registers the one2one:// link) and have Python installed.\n"
            "     • “Couldn't reach …” → the other PC must have the app open (or in the tray).\n"
            "     • No video but chat works → a camera / media library is missing; run Setup.\n"
            "     • Control request auto-denied → pynput isn't installed on the sharer's PC.\n"
            "     • Control can't click UAC / admin windows → injected input can't operate\n"
            "       elevated prompts (same limit as Zoom / Teams without a special install)."
        )
        win = tk.Toplevel(self.root)
        win.title("Instructions & Help")
        win.geometry("700x660")
        win.transient(self.root)
        frame = ttk.Frame(win); frame.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(frame, orient="vertical")
        txt = tk.Text(frame, wrap="word", font=("Segoe UI", 10), padx=12, pady=12,
                      yscrollcommand=sb.set)
        sb.config(command=txt.yview)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", text)
        txt.configure(state="disabled")
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))

    def _run_setup(self):
        """Open a cmd window and run, literally:
            python -m pip install aiortc av opencv-python numpy pillow mss sounddevice pynput pystray
        The bare 'python' is used on purpose: it's what you'd type, and it also
        resolves Microsoft Store Python (whose full WindowsApps path can't be
        launched from cmd). Elevates to admin ONLY when site-packages isn't
        writable (system-wide Python); Store/per-user installs get no UAC prompt."""
        pkgs = "aiortc av opencv-python numpy pillow mss sounddevice pynput pystray"
        manual = f"python -m pip install {pkgs}"

        if os.name != "nt":
            messagebox.showinfo("Setup",
                "Run this in a terminal to install the dependencies:\n\n" + manual)
            return

        # Keep the window open (/k) and print a clear finish line.
        full = manual + " & echo. & echo ===== Done - you can close this window. ====="

        # Admin is needed only if site-packages isn't writable (Store/user: writable).
        need_admin = False
        try:
            import sysconfig
            target = sysconfig.get_paths().get("purelib", "")
            if target:
                need_admin = not os.access(target, os.W_OK)
        except Exception:
            need_admin = False

        try:
            if need_admin:
                import ctypes
                # 'runas' raises the UAC prompt; wrap the command in one quote pair.
                ctypes.windll.shell32.ShellExecuteW(
                    None, "runas", "cmd.exe", f'/k "{full}"', None, 1)
                self.set_status("Setup launched as administrator - watch the install window.")
            else:
                import subprocess
                # Pass ONE string (not a list) so cmd's quote rules aren't mangled.
                subprocess.Popen(f'cmd /k "{full}"')
                self.set_status("Setup launched - watch the install window for progress.")
        except Exception as e:
            messagebox.showerror("Setup",
                "Couldn't launch the installer automatically.\n\n"
                "Open Command Prompt and run:\n\n" + manual + f"\n\n({e})")

    # ======================================================= profiles / contacts
    def self_profile(self):
        for p in self.profiles:
            if p.get("is_self"):
                return p
        return None

    def _apply_self_identity(self):
        me = self.self_profile()
        if me:
            self.name_var.set(me.get("name", ""))
            self.nick_var.set(me.get("nick", ""))
            self.email_var.set(me.get("email", ""))
            nm = me.get("name") or "Me"
            em = me.get("email") or ""
            self.ident_var.set(f"You: {nm}" + (f"  —  {em}" if em else ""))
            self.lan_ip_var.set(me.get("lan_ip") or self.local_ip)
            pub = me.get("public_ip") or ""
            if pub:
                self.public_ip = pub
                self.public_ip_var.set(pub)
            try:
                self.port = int(me.get("port") or PORT_DEFAULT)
                self.port_var.set(str(self.port))
            except Exception:
                pass
        else:
            self.ident_var.set("You: (right-click a contact → “This is me”)")

    def _refresh_profiles(self):
        self.contacts_list.delete(0, "end")
        for p in self.profiles:
            tag = "   ★ (me)" if p.get("is_self") else ""
            self.contacts_list.insert("end", (p.get("name") or "(unnamed)") + tag)

    def _selected_profile(self):
        sel = self.contacts_list.curselection()
        if not sel:
            return None
        i = sel[0]
        return self.profiles[i] if 0 <= i < len(self.profiles) else None

    def _profile_menu(self, event):
        try:
            i = self.contacts_list.nearest(event.y)
            self.contacts_list.selection_clear(0, "end")
            self.contacts_list.selection_set(i)
            self.contacts_list.activate(i)
        except Exception:
            pass
        p = self._selected_profile()
        if p is None:
            return
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Open contact card", command=lambda: self._open_card(p))
        m.add_command(label="Edit…", command=lambda: self._edit_profile(p))
        m.add_separator()
        m.add_command(label="Call", command=self.call_selected)
        m.add_command(label="Send Email", command=lambda: self._email_profile(p))
        m.add_separator()
        lbl = "This is me ✓" if p.get("is_self") else "Set as “This is me”"
        m.add_command(label=lbl, command=lambda: self._set_as_me(p))
        m.add_command(label="Delete", command=lambda: self._delete_profile(p))
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    def _set_as_me(self, profile):
        for p in self.profiles:
            p["is_self"] = (p is profile)
        save_profiles(self.profiles)
        self._apply_self_identity()
        self._refresh_profiles()
        self.set_status(f"“{profile.get('name','?')}” is now you (shown top-left).")

    def _new_profile(self):
        token = (max([p.get("token", 0) for p in self.profiles] or [0]) + 1)
        p = {"token": token, "name": "", "nick": "", "email": "",
             "lan_ip": "", "public_ip": "", "port": PORT_DEFAULT, "is_self": False}
        self._edit_profile(p, is_new=True)

    def _delete_profile(self, profile):
        if not messagebox.askyesno("Delete", f"Delete “{profile.get('name','?')}”?"):
            return
        self.profiles = [p for p in self.profiles if p is not profile]
        save_profiles(self.profiles)
        self._apply_self_identity()
        self._refresh_profiles()

    def _edit_profile(self, profile, is_new=False):
        win = tk.Toplevel(self.root)
        win.title("New contact" if is_new else "Edit contact")
        win.transient(self.root); win.grab_set()
        win.geometry("560x300")
        win.minsize(420, 260)
        frm = ttk.Frame(win, padding=12); frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)   # let the entry column stretch with the window
        fields = [("Name", "name"), ("Nickname", "nick"), ("Email", "email"),
                  ("LAN IP", "lan_ip"), ("Public IP", "public_ip"), ("Port", "port"),
                  ("Web link (optional)", "web_base")]
        edit_vars = {}
        for r, (lab, key) in enumerate(fields):
            ttk.Label(frm, text=lab + ":").grid(row=r, column=0, sticky="e", pady=3, padx=(0, 6))
            v = tk.StringVar(value=str(profile.get(key, "")))
            # sticky="ew" + the column weight above makes each box grow when you
            # drag the window wider (so a long Web link URL is fully visible).
            ttk.Entry(frm, textvariable=v, width=40).grid(row=r, column=1, sticky="ew", pady=3)
            edit_vars[key] = v

        def do_save():
            for key, v in edit_vars.items():
                val = v.get().strip()
                if key == "port":
                    try:
                        profile["port"] = int(val or PORT_DEFAULT)
                    except ValueError:
                        profile["port"] = PORT_DEFAULT
                else:
                    profile[key] = val
            if is_new:
                self.profiles.append(profile)
            save_profiles(self.profiles)
            self._apply_self_identity()
            self._refresh_profiles()
            win.destroy()

        br = ttk.Frame(frm); br.grid(row=len(fields), column=0, columnspan=2, pady=(10, 0))
        ttk.Button(br, text="Save", command=do_save).pack(side="left")
        ttk.Button(br, text="Cancel", command=win.destroy).pack(side="left", padx=6)

    def _open_card(self, profile):
        win = tk.Toplevel(self.root)
        win.title("Contact card")
        win.transient(self.root)
        frm = ttk.Frame(win, padding=14); frm.pack(fill="both", expand=True)
        rows = [("Name", profile.get("name", "")),
                ("Nickname", profile.get("nick", "")),
                ("Email", profile.get("email", "")),
                ("LAN IP", profile.get("lan_ip", "")),
                ("Public IP", profile.get("public_ip", "")),
                ("Port", profile.get("port", PORT_DEFAULT)),
                ("User #", profile.get("token", "")),
                ("This is me", "Yes" if profile.get("is_self") else "No")]
        for r, (lab, val) in enumerate(rows):
            ttk.Label(frm, text=lab + ":", font=("Segoe UI", 9, "bold")).grid(
                row=r, column=0, sticky="e", padx=(0, 8), pady=2)
            ttk.Label(frm, text=(str(val) if str(val) else "—")).grid(
                row=r, column=1, sticky="w", pady=2)
        ttk.Button(frm, text="Close", command=win.destroy).grid(
            row=len(rows), column=0, columnspan=2, pady=(10, 0))

    def call_selected(self):
        p = self._selected_profile()
        if p is None:
            messagebox.showinfo("Call", "Pick a contact first."); return
        if p.get("is_self"):
            # Selecting yourself + Call opens your "room of one". Close it with the
            # Hang Up / Close Room button.
            self._open_my_room()
            return
        host = (p.get("public_ip") or p.get("lan_ip") or "").strip()
        if not host:
            messagebox.showinfo("Call",
                f"No IP saved for {p.get('name','?')}. Right-click → Edit to add their LAN "
                "or Public IP, or let them call/link you once (it autosaves)."); return
        try:
            port = int(p.get("port") or PORT_DEFAULT)
        except Exception:
            port = PORT_DEFAULT
        self._place_call(host, port, p.get("nick") or p.get("name") or host)

    def _open_my_room(self):
        """Open your 'room of one' — the app stays listening and auto-accepts the
        next person who calls/clicks your link (no Accept prompt)."""
        self.room_open = True
        self._show_window()
        self.set_status("Room OPEN — the other person joins automatically when they "
                        "click your link or Call you. (Press “Close Room” to stop.)")
        self._update_controls()
        self._start_self_preview()   # show your own camera while you wait

    def _email_selected(self):
        p = self._selected_profile()
        if p is None:
            messagebox.showinfo("Email", "Pick a contact first."); return
        self._email_profile(p)

    # ------------------------------------------------------- email invite (mailto)
    def _email_profile(self, profile):
        to = (profile.get("email") or "").strip()
        if not to:
            messagebox.showinfo("Email",
                f"No email saved for {profile.get('name','?')}. Right-click → Edit to add it.")
            return
        me = self.self_profile() or {}
        myname = me.get("name") or self.name_var.get() or "Me"
        host = (me.get("public_ip") or self.public_ip or "").strip()
        if not host:
            messagebox.showinfo("Email",
                "Your Public IP isn't set yet. Right-click your own contact → Edit to set it.")
            return
        port = me.get("port") or PORT_DEFAULT
        link = self._make_email_link(host, port, myname, me.get("nick", ""), me.get("email", ""))
        when = (datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%A %I:%M %p")
        subject = f"Video call with {myname}?"
        body = (f"Hi,\n\nWant to video chat? Proposed time: {when} (change it as you like).\n\n"
                f"When it's time, click this link to call me:\n{link}\n\n"
                "(If the link isn't clickable in your email, copy it into your browser.)\n\n"
                f"— {myname}\n")
        # Open the SENDER's webmail compose page in a new browser window. Which
        # webmail is chosen from the "This is me" profile's email domain, so it's
        # Gmail for jason...@gmail.com and Outlook/Hotmail for ...@hotmail.com.
        url = self._webmail_compose_url(me.get("email", ""), to, subject, body)
        # Heads-up (once, with "don't show again"); then open the compose page.
        if not self._email_heads_up(profile.get("name", "this contact")):
            return
        try:
            webbrowser.open(url, new=1)   # new=1 -> new window
            self.set_status(f"Opened an email to {profile.get('name','?')} in your browser.")
        except Exception as e:
            messagebox.showerror("Email", f"Couldn't open your email.\n{e}")

    @staticmethod
    def _webmail_compose_url(sender_email, to, subject, body):
        dom = sender_email.split("@")[-1].lower() if "@" in (sender_email or "") else ""
        if "gmail" in dom or "googlemail" in dom:
            params = urllib.parse.urlencode(
                {"view": "cm", "fs": "1", "to": to, "su": subject, "body": body})
            return "https://mail.google.com/mail/?" + params
        if any(x in dom for x in ("hotmail", "outlook", "live", "msn")):
            params = urllib.parse.urlencode({"to": to, "subject": subject, "body": body})
            return "https://outlook.live.com/mail/0/deeplink/compose?" + params
        if "yahoo" in dom:
            params = urllib.parse.urlencode({"to": to, "subject": subject, "body": body})
            return "https://compose.mail.yahoo.com/?" + params
        # Unknown provider -> fall back to a mailto link.
        return "mailto:" + urllib.parse.quote(to) + "?" + urllib.parse.urlencode(
            {"subject": subject, "body": body}, quote_via=urllib.parse.quote)

    def _make_link(self, host, port, name, nick="", email=""):
        q = urllib.parse.urlencode({"host": host, "port": port, "name": name,
                                    "nick": nick, "email": email})
        return f"{URL_SCHEME}://call?{q}"

    def _make_email_link(self, host, port, name, nick="", email=""):
        """The link used in the email body. If you set a 'Web link' on your own
        profile (a GitHub Pages redirect page), use that https URL -- webmail makes
        https links clickable and the page bounces to one2one://. Otherwise fall
        back to the raw one2one:// link (copy/paste in webmail)."""
        params = urllib.parse.urlencode({"host": host, "port": port, "name": name,
                                         "nick": nick, "email": email})
        base = ((self.self_profile() or {}).get("web_base") or "").strip()
        if base:
            joiner = "&" if "?" in base else "?"
            return base + joiner + params
        return f"{URL_SCHEME}://call?{params}"

    def _email_heads_up(self, name):
        """Return True to proceed. One-time reminder with OK + 'don't show again'."""
        if not self.settings.get("email_reminder", True):
            return True
        win = tk.Toplevel(self.root); win.title("Email")
        win.transient(self.root); win.grab_set()
        frm = ttk.Frame(win, padding=14); frm.pack(fill="both", expand=True)
        ttk.Label(frm, justify="left", text=(
            "Make sure you're signed into your webmail in your browser.\n\n"
            f"Click OK to open a new email to {name}.")).pack(anchor="w")
        dont = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="Don't show this again", variable=dont).pack(
            anchor="w", pady=(10, 0))
        res = {"ok": False}

        def _ok():
            res["ok"] = True
            if dont.get():
                self.settings["email_reminder"] = False
                save_settings(self.settings)
            win.destroy()

        br = ttk.Frame(frm); br.pack(pady=(12, 0))
        ttk.Button(br, text="OK", command=_ok).pack(side="left")
        ttk.Button(br, text="Cancel", command=win.destroy).pack(side="left", padx=6)
        win.wait_window()
        return res["ok"]

    # --------------------------------------------- one2one:// link handling
    def _dispatch_url(self, url):
        try:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme.lower() != URL_SCHEME:
                return
            q = urllib.parse.parse_qs(parsed.query)
        except Exception:
            return
        host = (q.get("host", [""])[0]).strip()
        if not host:
            return
        try:
            port = int(q.get("port", [PORT_DEFAULT])[0])
        except Exception:
            port = PORT_DEFAULT
        name = q.get("name", [""])[0]
        nick = q.get("nick", [""])[0]
        email = q.get("email", [""])[0]
        # Autosave: upsert the caller's profile with their current public IP.
        self._upsert_peer({"name": name, "nick": nick, "email": email,
                           "public_ip": host, "port": port}, host)
        me = self.self_profile() or {}
        my_ips = (me.get("public_ip") or "", me.get("lan_ip") or "",
                  self.local_ip, "127.0.0.1", "localhost")
        if host and host in my_ips:
            # Your OWN link -> open your "room of one" and wait. While the room is
            # open, whoever clicks your link joins AUTOMATICALLY (no Accept needed).
            self._open_my_room()
            messagebox.showinfo("Your room is open",
                "You're ready and listening.\n\nForward this link to whoever you want to "
                "join. While your room is open, they'll join automatically the moment they "
                "click it — no need for you to answer.")
            return
        self.set_status(f"Joining {nick or name or host} from link…")
        self._place_call(host, port, nick or name or host)

    def _upsert_peer(self, info, addr_ip=""):
        """Save/refresh a peer's profile from a link or a connected call."""
        email = (info.get("email") or "").strip().lower()
        name = (info.get("name") or "").strip()
        pub = (info.get("public_ip") or addr_ip or "").strip()
        match = None
        for p in self.profiles:
            if p.get("is_self"):
                continue
            if email and (p.get("email") or "").strip().lower() == email:
                match = p; break
            if name and (p.get("name") or "").strip().lower() == name.lower():
                match = p; break
        changed = False
        if match is None and (name or email):
            token = (max([p.get("token", 0) for p in self.profiles] or [0]) + 1)
            match = {"token": token, "name": name, "nick": info.get("nick", ""),
                     "email": info.get("email", ""), "lan_ip": "",
                     "public_ip": pub, "port": info.get("port", PORT_DEFAULT),
                     "is_self": False}
            self.profiles.append(match); changed = True
        elif match is not None:
            if pub and match.get("public_ip") != pub:
                match["public_ip"] = pub; changed = True
            if info.get("nick") and not match.get("nick"):
                match["nick"] = info["nick"]; changed = True
            if info.get("email") and not match.get("email"):
                match["email"] = info["email"]; changed = True
        if changed:
            save_profiles(self.profiles)
            self.root.after(0, self._refresh_profiles)

    def _my_hello(self):
        me = self.self_profile() or {}
        return {"name": me.get("name") or self.name_var.get() or "Me",
                "nick": me.get("nick", ""),
                "email": me.get("email", ""),
                "public_ip": me.get("public_ip") or self.public_ip or "",
                "token": me.get("token", 0)}

    # -------------------------------------------- OS integration (best-effort)
    def _register_url_scheme(self):
        if os.name != "nt" or winreg is None:
            return
        try:
            cmd = f'{_py_launcher(windowed=True)} "{_script_path()}" "%1"'
            base = fr"Software\Classes\{URL_SCHEME}"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
                winreg.SetValueEx(k, None, 0, winreg.REG_SZ, f"URL:{APP_NAME} call")
                winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                  base + r"\shell\open\command") as k:
                winreg.SetValueEx(k, None, 0, winreg.REG_SZ, cmd)
        except Exception:
            pass

    def _autostart_on(self):
        if os.name != "nt" or winreg is None:
            return False
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, APP_NAME)
            return True
        except Exception:
            return False

    def _set_autostart(self, enable):
        if os.name != "nt" or winreg is None:
            return
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                  r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                if enable:
                    cmd = f'{_py_launcher(windowed=True)} "{_script_path()}"'
                    winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(k, APP_NAME)
                    except FileNotFoundError:
                        pass
        except Exception:
            pass

    def _toggle_autostart(self, *_):
        self._set_autostart(not self._autostart_on())

    def _control_loop(self):
        """Single-instance channel: a running app receives clicked links here."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", CTRL_PORT))
            s.listen(5)
        except Exception:
            return
        self._ctrl_sock = s
        while self.listen_on:
            try:
                conn, _ = s.accept()
            except OSError:
                break
            try:
                data = conn.recv(4096).decode("utf-8", "replace").strip()
            except Exception:
                data = ""
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            if data.startswith(URL_SCHEME + "://"):
                self.root.after(0, lambda d=data: self._dispatch_url(d))
                self.root.after(0, self._show_window)
            elif data == "show":
                self.root.after(0, self._show_window)

    # ---------------------------------------------------- tray + window state
    def _make_tray_image(self):
        try:
            from PIL import Image as _Im, ImageDraw
            img = _Im.new("RGB", (64, 64), "#1f4e79")
            d = ImageDraw.Draw(img)
            d.ellipse((12, 12, 52, 52), fill="#ffffff")
            d.ellipse((22, 22, 42, 42), fill="#1f4e79")
            return img
        except Exception:
            return None

    def _start_tray(self):
        if not HAVE_PYSTRAY:
            return
        img = self._make_tray_image()
        if img is None:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem("Open", lambda *a: self.root.after(0, self._show_window),
                                 default=True),
                pystray.MenuItem("Start with Windows", self._toggle_autostart,
                                 checked=lambda item: self._autostart_on()),
                pystray.MenuItem("Quit", lambda *a: self.root.after(0, self._real_quit)))
            self._tray = pystray.Icon(APP_NAME, img, APP_NAME, menu)
            threading.Thread(target=self._tray.run, daemon=True).start()
        except Exception:
            self._tray = None

    def _show_window(self):
        try:
            self.root.deiconify(); self.root.lift(); self.root.focus_force()
        except Exception:
            pass

    def _hide_window(self):
        try:
            self.root.withdraw()
        except Exception:
            pass

    def _real_quit(self):
        self.listen_on = False
        self._stop_self_preview()
        self._hide_share_border()
        try:
            if self._tray:
                self._tray.stop()
        except Exception:
            pass
        try:
            self.hangup()
        except Exception:
            pass
        self._safe_close(self.listener)
        self._safe_close(getattr(self, "_ctrl_sock", None))
        try:
            self.loop.call_soon_threadsafe(self.loop.stop)
        except Exception:
            pass
        self.root.after(100, self.root.destroy)

    # ------------------------------------------------------------- listening
    def _listen_loop(self):
        try:
            self.port = int(self.port_var.get())
        except ValueError:
            self.port = PORT_DEFAULT
        try:
            self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind(("0.0.0.0", self.port))
            self.listener.listen(5)   # queue a few; MAX_PEERS still gates admission
        except Exception as e:
            self.set_status(f"Can't listen on port {self.port}: {e}")
            return
        self.set_status(f"Listening on port {self.port}. Pick a contact and Call, or wait for a call.")
        while self.listen_on:
            try:
                conn, addr = self.listener.accept()
            except OSError:
                break
            threading.Thread(target=self._incoming, args=(conn, addr), daemon=True).start()

    def _incoming(self, conn, addr):
        try:
            conn.settimeout(20); fr = read_frame(conn); conn.settimeout(None)
        except Exception:
            self._safe_close(conn); return
        if not fr or fr[0] != T_HELLO:
            self._safe_close(conn); return
        try:
            info = json.loads(fr[1].decode("utf-8") or "{}")
        except Exception:
            info = {}
        name = info.get("name", "Unknown"); email = info.get("email", "")

        # >>> GROUP SEAM: admission is gated by MAX_PEERS, not a single in_call.
        if self.at_capacity():
            try: send_frame(conn, T_BYE, b"busy")
            except Exception: pass
            self._safe_close(conn); return

        if self.room_open:
            # Room-of-one mode: auto-join an incoming call (no Accept needed).
            self.log("system", f"{name} is joining your open room…")
            accepted = True
        else:
            self._start_ring()
            result = {}; ev = threading.Event()

            def ask():
                who = name + (f" ({email})" if email else "")
                result["ok"] = messagebox.askyesno("Incoming call",
                    f"Incoming call from {who}\nfrom {addr[0]}\n\nAnswer?")
                ev.set()
            self.root.after(0, ask); ev.wait(); self._stop_ring()
            accepted = result.get("ok")

        if accepted:
            try:
                myhello = json.dumps(self._my_hello()).encode("utf-8")
                send_frame(conn, T_HELLO, myhello)
            except Exception:
                self._safe_close(conn); return
            self._upsert_peer(info, addr[0])   # autosave-on-connect
            peer = info.get("nick") or name
            self._enter_call(conn, peer=peer, is_offerer=False, peer_info=info)
        else:
            try: send_frame(conn, T_BYE, b"declined")
            except Exception: pass
            self._safe_close(conn)

    def _start_ring(self):
        self._ringing = True
        if winsound:
            def ring():
                while self._ringing:
                    try: winsound.Beep(880, 350)
                    except Exception: break
                    time.sleep(0.35)
            threading.Thread(target=ring, daemon=True).start()

    def _stop_ring(self):
        self._ringing = False

    # ------------------------------------------------------------- calling
    def _place_call(self, host, port, display):
        if self.at_capacity():
            if MAX_PEERS == 1:
                messagebox.showinfo("Busy", "You're already in a call.")
            else:
                messagebox.showinfo("Full", f"Call is full ({MAX_PEERS} peers).")
            return
        me = self.self_profile() or {}
        if host in (me.get("public_ip"), me.get("lan_ip"), self.local_ip,
                    "127.0.0.1", "localhost"):
            messagebox.showinfo("That's you",
                "That address is your own — your app is already the open room; have the "
                "other person Call you or click your link to join.")
            return
        self.set_status(f"Calling {display} ({host}:{port})…")
        threading.Thread(target=self._dial, args=(host, port, display), daemon=True).start()

    def _dial(self, host, port, display):
        try:
            conn = socket.create_connection((host, port), timeout=20)
        except Exception as e:
            self.set_status(f"Couldn't reach {display}: {e}"); return
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            hello = json.dumps(self._my_hello()).encode("utf-8")
            send_frame(conn, T_HELLO, hello)
            self.set_status(f"Ringing {display}… waiting for an answer.")
            conn.settimeout(70); fr = read_frame(conn); conn.settimeout(None)
            if not fr:
                self.set_status(f"No answer from {display}."); self._safe_close(conn); return
            if fr[0] == T_HELLO:
                try:
                    info = json.loads(fr[1].decode("utf-8") or "{}")
                except Exception:
                    info = {}
                peer = info.get("nick") or info.get("name") or display
                self._upsert_peer(info, host)   # autosave-on-connect
                self._enter_call(conn, peer=peer, is_offerer=True, peer_info=info)
            else:
                reason = fr[1].decode("utf-8", "replace") or "declined"
                self.set_status(f"{display} {reason} the call." if reason in ("declined", "busy")
                                else f"Call ended: {reason}")
                self._safe_close(conn)
        except Exception as e:
            self.set_status(f"Call failed: {e}"); self._safe_close(conn)

    # ------------------------------------------------------------- session mgmt
    def _enter_call(self, conn, peer, is_offerer, peer_info=None):
        if self.at_capacity():
            try: send_frame(conn, T_BYE, b"busy")
            except Exception: pass
            self._safe_close(conn); return

        self.room_open = False   # a joiner arrived -> the open room is now in use
        self._stop_self_preview()   # release the camera so the call can use it
        peer_id = self._next_id; self._next_id += 1
        session = PeerSession(self, conn, peer, is_offerer, peer_id)
        pi = peer_info or {}
        session.peer_token = pi.get("token", 0)      # for left/right ordering
        session.peer_email = pi.get("email", "")
        session.peer_name = pi.get("name", peer)
        session._last_remote = None
        self.sessions[peer_id] = session

        self.log("system", f"Connected to {peer}. Negotiating video/audio…")
        self.set_status(f"In call with {peer}.")
        self.root.after(0, self._update_controls)
        session.start()

    def _on_session_ended(self, session, reason):
        self.sessions.pop(session.peer_id, None)
        session.controlling = False
        session.being_controlled = False
        self._hide_overlay()
        self._hide_share_border()
        self.sharing_screen = False
        self.root.after(0, self._unbind_control_keys)
        tail = f"  Listening on port {self.port}."
        self.set_status(reason + tail)
        self.root.after(0, self._update_controls)

    def _update_controls(self):
        active = self.any_active()
        state = "normal" if active else "disabled"
        # Camera + Mute are usable during a call AND while a room is open (solo
        # preview / pre-set); Share + Control need a connected peer, so they stay
        # disabled until someone joins.
        solo_ok = "normal" if (active or self.room_open) else "disabled"
        self.share_btn.configure(state=state)
        self.camera_btn.configure(state=solo_ok)
        self.mute_btn.configure(state=solo_ok)
        # Share button label shows who (if anyone) is sharing.
        session0 = next(iter(self.sessions.values()), None)
        me0 = self.self_profile() or {}
        myname = me0.get("nick") or me0.get("name") or "You"
        if self.sharing_screen:
            self.share_btn.configure(text=f"Share Screen [on - {myname}]")
        elif session0 is not None and session0.remote_sharing:
            self.share_btn.configure(text=f"Share Screen [on - {session0.name}]")
        else:
            self.share_btn.configure(text="Share Screen [off]")
        # Hang Up doubles as "Close Room" when a room is open but no one's joined yet.
        if active:
            self.hangup_btn.configure(state="normal", text="Hang Up")
        elif self.room_open:
            self.hangup_btn.configure(state="normal", text="Close Room")
        else:
            self.hangup_btn.configure(state="disabled", text="Hang Up")
        # Request/Release control: only meaningful while viewing a shared screen.
        viewing_share = any(s.remote_sharing for s in self.sessions.values())
        controlling = any(s.controlling for s in self.sessions.values())
        if controlling:
            self.control_btn.configure(state="normal", text="Release Control")
        elif active and viewing_share:
            self.control_btn.configure(state="normal", text="Request Control")
        else:
            self.control_btn.configure(state="disabled", text="Request Control")
        being = any(s.being_controlled for s in self.sessions.values())
        self.stopctl_btn.configure(state="normal" if being else "disabled")
        if not active:
            self.share_btn.configure(text="Share Screen [off]")
            self.camera_btn.configure(text="Camera On")
            self.mute_btn.configure(text="Mute")
            self.sharing_screen = False
            self.camera_on = False
            self.muted = False
            self.share_region = None
            self._hide_overlay()

    # ------------------------------------------------------------- video pump
    def _compose_video(self):
        """One loop drives all video layouts: solo preview, split (two cameras
        ordered by id), and screen-share (shared screen fills, cameras in a PiP)."""
        in_call = self.any_active()
        session = next(iter(self.sessions.values()), None)

        # --- local camera frame (preview cap when idle; track stash when in call)
        if (not in_call and self._preview_on and self._preview_cap is not None
                and self.camera_on):
            try:
                ok, bgr = self._preview_cap.read()
                if ok:
                    self._local_cam_np = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            except Exception:
                pass
        local_pil = None
        if self.camera_on and self._local_cam_np is not None and Image is not None:
            try:
                local_pil = Image.fromarray(self._local_cam_np)
            except Exception:
                local_pil = None

        # --- remote frame (keep the last one between ticks) ---
        remote_pil = None
        if session is not None:
            try:
                remote_pil = session.remote_q.get_nowait()
            except queue.Empty:
                remote_pil = None
            if remote_pil is not None:
                session._last_remote = remote_pil
            else:
                remote_pil = getattr(session, "_last_remote", None)

        # --- pick a layout mode ---
        i_share = self.sharing_screen
        peer_share = bool(session and session.remote_sharing)
        if in_call and (i_share or peer_share):
            mode = "share"
        elif in_call:
            mode = "split"
        elif self._preview_on or self.room_open:
            mode = "solo"
        else:
            mode = "idle"

        self._render_video(mode, session, local_pil, remote_pil)
        self.root.after(40, self._compose_video)

    @staticmethod
    def _order_key(token, email, name):
        try:
            t = int(token)
        except Exception:
            t = 999
        return (t, (email or "").lower(), (name or "").lower())

    def _blit(self, label, pil, placeholder=""):
        """Stretch a PIL image to FILL the label (grows/shrinks with the window,
        no black bars); remember the rect for v_full pointer mapping."""
        if pil is None or ImageTk is None:
            label.configure(image="", text=placeholder)
            label._imgref = None
            return
        w = max(1, label.winfo_width() or 320)
        h = max(1, label.winfo_height() or 240)
        try:
            im = pil.resize((w, h), Image.BILINEAR)   # fill/stretch to the area
        except Exception:
            im = pil
        imgtk = ImageTk.PhotoImage(im)
        label._imgref = imgtk            # keep a reference so it isn't GC'd
        label.configure(image=imgtk, text="")
        if label is self.v_full:
            self._last_full_disp = (0, 0, w, h)   # image fills the whole surface

    def _render_video(self, mode, session, local_pil, remote_pil):
        for w in (self.v_full, self.v_left, self.v_right, self.pip):
            try: w.place_forget()
            except Exception: pass

        if mode == "idle":
            self.stage_hint.place(relx=0.5, rely=0.5, anchor="center")
            return
        self.stage_hint.place_forget()

        if mode == "solo":
            self.v_full.place(x=0, y=0, relwidth=1, relheight=1)
            self._blit(self.v_full, local_pil, placeholder="(camera off)")
            return

        if mode == "split":
            # Lower id (token, then email/name) goes on the LEFT — same on both
            # screens, so you're always on the left and your peer on the right.
            me = self.self_profile() or {}
            my_key = self._order_key(me.get("token"), me.get("email"), me.get("name"))
            pk = self._order_key(getattr(session, "peer_token", 0),
                                 getattr(session, "peer_email", ""),
                                 getattr(session, "peer_name", session.name))
            if my_key <= pk:
                left_img, left_ph = local_pil, "You"
                right_img, right_ph = remote_pil, session.name
            else:
                left_img, left_ph = remote_pil, session.name
                right_img, right_ph = local_pil, "You"
            self.v_left.place(x=0, y=0, relwidth=0.5, relheight=1)
            self.v_right.place(relx=0.5, y=0, relwidth=0.5, relheight=1)
            self._blit(self.v_left, left_img, placeholder=left_ph)
            self._blit(self.v_right, right_img, placeholder=right_ph)
            return

        if mode == "share":
            # Shared screen (the remote stream when the peer shares) fills the
            # area; the cameras shrink to a ~2x1.75in PiP bottom-right.
            self.v_full.place(x=0, y=0, relwidth=1, relheight=1)
            self._blit(self.v_full, remote_pil, placeholder="(waiting for shared screen…)")
            if session is not None:
                session._disp = self._last_full_disp   # for pointer/control mapping
            self.pip.place(relx=1.0, rely=1.0, anchor="se", x=-10, y=-10,
                           width=200, height=168)
            if self.sharing_screen:
                self.pip_a.configure(image="", text="(you — sharing your screen)")
                self.pip_a._imgref = None
            elif local_pil is not None:
                self._blit(self.pip_a, local_pil, placeholder="You")
            else:
                self.pip_a.configure(image="", text="You")
                self.pip_a._imgref = None
            return

    # ------------------------------------------------- local self-view preview
    def _start_self_preview(self):
        """Open the camera for the local self-view while a room is open (before a
        call). _compose_video renders the frames; the camera is released again the
        moment a call starts (the WebRTC track then owns it)."""
        if self.any_active() or cv2 is None or Image is None or ImageTk is None:
            return
        if self._preview_cap is None:
            try:
                cap = cv2.VideoCapture(0)
                if not cap.isOpened():
                    cap.release(); return
                self._preview_cap = cap
            except Exception:
                self._preview_cap = None
                return
        self._preview_on = True

    def _stop_self_preview(self):
        self._preview_on = False
        if self._preview_cap is not None:
            try:
                self._preview_cap.release()
            except Exception:
                pass
            self._preview_cap = None

    # ------------------------------------------------------------- chat / toggles
    def send_text(self):
        msg = self.msg_var.get().strip()
        if not msg:
            return
        # Send to any connected peer; if none (e.g. open room / solo test), just
        # echo locally so you can type and test the chat.
        for session in list(self.sessions.values()):
            session.send_tcp(T_TEXT, msg.encode("utf-8"))
        self.log("me", msg); self.msg_var.set("")

    def toggle_screen(self):
        if mss is None:
            messagebox.showinfo("Screen share", "Install 'mss':  pip install mss"); return
        self.sharing_screen = not self.sharing_screen
        if self.sharing_screen:
            self.share_region = self._shared_monitor_region()
            self._local_cam_np = None        # camera is busy with the screen now
            self._show_share_border()         # green border = this monitor is shared
        else:
            self.share_region = None
            self._hide_share_border()
            # Stopping the share ends any control of my screen and hides overlay.
            for s in list(self.sessions.values()):
                if s.being_controlled:
                    s.being_controlled = False
                    s.send_tcp(T_CTL_REVOKE, b"")
            self._hide_overlay()
        # Tell the peer whether they are now viewing my shared screen.
        for s in list(self.sessions.values()):
            s.send_tcp(T_SHARE, json.dumps({"sharing": self.sharing_screen}).encode("utf-8"))
        self._update_controls()

    def toggle_camera(self):
        self.camera_on = not self.camera_on
        self.camera_btn.configure(text="Camera Off" if self.camera_on else "Camera On")

    def toggle_mute(self):
        self.muted = not self.muted
        self.mute_btn.configure(text="Unmute" if self.muted else "Mute")

    def _shared_monitor_region(self):
        # CameraScreenTrack grabs the primary monitor (mss monitors[1]).
        try:
            if mss is not None:
                with mss.mss() as m:
                    mon = m.monitors[1]
                    return (mon["left"], mon["top"], mon["width"], mon["height"])
        except Exception:
            pass
        return (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    # ===================================================================
    #  v4 SCREEN CONTROL  (consent model mirrors Teams / Zoom)
    # ===================================================================
    def toggle_control(self):
        # Controller-side button: request if idle, release if already controlling.
        ctrl_sess = next((s for s in self.sessions.values() if s.controlling), None)
        if ctrl_sess is not None:
            ctrl_sess.controlling = False
            ctrl_sess.send_tcp(T_CTL_RELEASE, b"")
            self._unbind_control_keys()
            self.set_status(f"Released control of {ctrl_sess.name}.")
            self._update_controls()
            return
        target = next((s for s in self.sessions.values() if s.remote_sharing), None)
        if target is None:
            messagebox.showinfo("Request control",
                "You can only request control while the other person is sharing their screen.")
            return
        target.ctl_requested = True
        target.send_tcp(T_CTL_REQUEST, b"")
        self.set_status(f"Requested control of {target.name}'s screen…")

    def stop_being_controlled(self):
        for s in list(self.sessions.values()):
            if s.being_controlled:
                s.being_controlled = False
                s.send_tcp(T_CTL_REVOKE, b"")
        self._hide_overlay()
        self.set_status("You took back control of your screen.")
        self._update_controls()

    # -- incoming control events (called from a reader thread) --------------
    def on_remote_share_changed(self, session):
        state = "is now sharing their screen" if session.remote_sharing else "stopped sharing"
        self.log("system", f"{session.name} {state}.")
        self.root.after(0, self._update_controls)

    def on_control_requested(self, session):
        def ask():
            if not HAVE_PYNPUT:
                session.send_tcp(T_CTL_DENY, b"")
                messagebox.showinfo("Control request",
                    f"{session.name} asked to control your screen, but remote control "
                    "needs pynput installed here (pip install pynput). Request denied.")
                return
            ok = messagebox.askyesno("Allow remote control?",
                f"{session.name} is asking to control YOUR screen.\n\n"
                "If you allow this, they will be able to move your mouse, click, "
                "and type on your computer. Only allow people you trust.\n\n"
                "You can take control back anytime with “Stop Control (mine)”.\n\n"
                "Allow control?")
            if ok:
                session.being_controlled = True
                if not self.sharing_screen:
                    self.toggle_screen()   # they must see your screen to control it
                session.send_tcp(T_CTL_GRANT, b"")
                self.set_status(f"{session.name} now has control of your screen.")
            else:
                session.send_tcp(T_CTL_DENY, b"")
                self.set_status(f"Denied {session.name}'s control request.")
            self._update_controls()
        self.root.after(0, ask)

    def on_control_granted(self, session):
        def _a():
            self._bind_control_keys()
            self.set_status(f"You now have control of {session.name}'s screen. "
                            "Move / click / type over their video.")
            self._update_controls()
        self.root.after(0, _a)

    def on_control_denied(self, session):
        session.ctl_requested = False
        self.root.after(0, lambda: self.set_status(f"{session.name} denied your control request."))

    def on_control_revoked(self, session):
        # I was controlling; the sharer took control back.
        def _a():
            self._unbind_control_keys()
            self.set_status(f"{session.name} took back control.")
            self._update_controls()
        self.root.after(0, _a)

    def on_control_released(self, session):
        # I am the sharer; the controller gave up control.
        self._hide_overlay()
        def _a():
            self.set_status(f"{session.name} released control.")
            self._update_controls()
        self.root.after(0, _a)

    def on_remote_pointer(self, session):
        # Their cursor over MY shared screen -> move the overlay dot.
        if not self.sharing_screen or not session.remote_pointer:
            return
        nx, ny = session.remote_pointer
        if nx is None or ny is None:
            return
        region = self.share_region or self._shared_monitor_region()
        left, top, w, h = region
        x = int(left + max(0.0, min(1.0, nx)) * w)
        y = int(top + max(0.0, min(1.0, ny)) * h)
        self.root.after(0, lambda: self._show_overlay(session.name, x, y))

    # -- controller-side input capture over the remote video ----------------
    def _map_to_tile(self, session, e):
        disp = session._disp
        if not disp:
            return None
        off_x, off_y, dw, dh = disp
        if dw <= 0 or dh <= 0:
            return None
        nx = (e.x - off_x) / dw
        ny = (e.y - off_y) / dh
        if nx < 0 or nx > 1 or ny < 0 or ny > 1:
            return None
        return (nx, ny)

    def _on_tile_motion(self, e):
        session = next(iter(self.sessions.values()), None)
        if session is None or not session.remote_sharing:
            return
        now = time.time()
        if now - session._last_send < 0.03:   # throttle ~30/s
            return
        session._last_send = now
        nm = self._map_to_tile(session, e)
        if nm is None:
            return
        nx, ny = nm
        if session.controlling:
            session.send_tcp(T_INPUT, json.dumps({"kind": "move", "nx": nx, "ny": ny}).encode("utf-8"))
        else:
            session.send_tcp(T_POINTER, json.dumps({"nx": nx, "ny": ny}).encode("utf-8"))

    def _on_tile_click(self, e, button, down):
        session = next(iter(self.sessions.values()), None)
        if session is None or not session.controlling:
            return
        nm = self._map_to_tile(session, e)
        if nm is None:
            return
        nx, ny = nm
        session.send_tcp(T_INPUT, json.dumps(
            {"kind": "down" if down else "up", "button": button,
             "nx": nx, "ny": ny}).encode("utf-8"))

    def _on_tile_wheel(self, e):
        session = next(iter(self.sessions.values()), None)
        if session is None or not session.controlling:
            return
        dy = 1 if getattr(e, "delta", 0) > 0 else -1
        session.send_tcp(T_INPUT, json.dumps({"kind": "scroll", "dy": dy}).encode("utf-8"))

    # ------------------------------------------- "you are sharing" monitor border
    def _show_share_border(self):
        """Draw a green border around the whole monitor so you can tell it's being
        shared even with One_to_one minimized. Four thin always-on-top strips."""
        self._hide_share_border()
        try:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            t = 6
            color = "#17c964"   # green = you are sharing
            bars = []
            for (x, y, w, h) in [(0, 0, sw, t), (0, sh - t, sw, t),
                                 (0, 0, t, sh), (sw - t, 0, t, sh)]:
                win = tk.Toplevel(self.root)
                win.overrideredirect(True)
                win.attributes("-topmost", True)
                try: win.attributes("-alpha", 0.9)
                except Exception: pass
                win.configure(bg=color)
                win.geometry(f"{w}x{h}+{x}+{y}")
                bars.append(win)
            self._share_border = bars
        except Exception:
            self._share_border = None

    def _hide_share_border(self):
        if self._share_border:
            for win in self._share_border:
                try: win.destroy()
                except Exception: pass
        self._share_border = None

    def _bind_control_keys(self):
        # While controlling, keystrokes go to the remote machine. (This also
        # captures typing in this window, which is expected in a control session.)
        self.root.bind_all("<Key>", lambda e: self._on_key(e, True))
        self.root.bind_all("<KeyRelease>", lambda e: self._on_key(e, False))

    def _unbind_control_keys(self):
        try:
            self.root.unbind_all("<Key>")
            self.root.unbind_all("<KeyRelease>")
        except Exception:
            pass

    def _on_key(self, e, down):
        for s in self.sessions.values():
            if s.controlling:
                s.send_tcp(T_INPUT, json.dumps(
                    {"kind": "key", "key": e.keysym, "down": down}).encode("utf-8"))
                return "break"
        return None

    # -- sharer-side injection (pynput) -------------------------------------
    def inject_input(self, ev):
        if not HAVE_PYNPUT or self.mouse is None:
            return
        region = self.share_region or self._shared_monitor_region()
        left, top, w, h = region
        kind = ev.get("kind")
        try:
            if kind in ("move", "down", "up"):
                nx = ev.get("nx"); ny = ev.get("ny")
                if nx is not None and ny is not None:
                    x = int(left + max(0.0, min(1.0, nx)) * w)
                    y = int(top + max(0.0, min(1.0, ny)) * h)
                    self.mouse.position = (x, y)
                    self._update_overlay_screen(x, y)   # keep overlay on their cursor
                if kind in ("down", "up"):
                    btn = _Button.right if ev.get("button") == "right" else _Button.left
                    if kind == "down":
                        self.mouse.press(btn)
                    else:
                        self.mouse.release(btn)
            elif kind == "scroll":
                self.mouse.scroll(0, int(ev.get("dy", 0)))
            elif kind == "key":
                self._inject_key(ev.get("key"), ev.get("down", True))
        except Exception:
            pass

    def _inject_key(self, keysym, down):
        if not HAVE_PYNPUT or self.keyboard is None or not keysym:
            return
        try:
            if len(keysym) == 1:
                k = keysym
            else:
                name = self._KEYMAP.get(keysym)
                if name is None:
                    if keysym[0] == "F" and keysym[1:].isdigit():
                        k = getattr(_Key, "f" + keysym[1:], None)
                    else:
                        return
                else:
                    k = getattr(_Key, name, None)
                if k is None:
                    return
            if down:
                self.keyboard.press(k)
            else:
                self.keyboard.release(k)
        except Exception:
            pass

    # -- remote-pointer overlay (shown on the SHARER's desktop) --------------
    def _show_overlay(self, name, x, y):
        try:
            if self.pointer_overlay is None:
                ov = tk.Toplevel(self.root)
                ov.overrideredirect(True)
                ov.attributes("-topmost", True)
                try: ov.attributes("-alpha", 0.9)
                except Exception: pass
                cv = tk.Canvas(ov, width=140, height=26, highlightthickness=0, bg="#00ff00")
                try: ov.attributes("-transparentcolor", "#00ff00")  # Windows
                except Exception: pass
                cv.pack()
                self.pointer_overlay = (ov, cv)
            ov, cv = self.pointer_overlay
            cv.delete("all")
            cv.create_oval(3, 3, 17, 17, fill="#ff3b30", outline="#ffffff", width=2)
            cv.create_text(22, 11, anchor="w", text=name, fill="#ffd400",
                           font=("Segoe UI", 9, "bold"))
            ov.geometry(f"+{x}+{y}")
            ov.deiconify()
        except Exception:
            self.pointer_overlay = None

    def _update_overlay_screen(self, x, y):
        if self.pointer_overlay is not None:
            try:
                self.pointer_overlay[0].geometry(f"+{x}+{y}")
            except Exception:
                pass

    def _hide_overlay(self):
        if self.pointer_overlay is not None:
            try:
                self.pointer_overlay[0].withdraw()
            except Exception:
                pass

    # ------------------------------------------------------------- hang up
    def hangup(self):
        # Ends whatever is active: a live call AND/OR an open (waiting) room.
        had_call = bool(self.sessions)
        self.room_open = False
        self._stop_self_preview()
        self._hide_share_border()
        self.sharing_screen = False
        for session in list(self.sessions.values()):
            if session.sock:
                try:
                    send_frame(session.sock, T_BYE, b"hung up", lock=session.send_lock)
                except Exception:
                    pass
            session.teardown("You hung up.")
        if not had_call:
            # Only an open room was active -> nothing to tear down; just close it.
            self.set_status(f"Room closed.  Listening on port {self.port}.")
            self._update_controls()

    # ------------------------------------------------------------- misc
    def _safe_close(self, sock):
        try:
            sock.close()
        except Exception:
            pass

    def _startup_choice(self):
        """Ask how to start: a single session, or an always-on open line."""
        win = tk.Toplevel(self.root); win.title("Starting One_to_one")
        win.transient(self.root); win.grab_set()
        frm = ttk.Frame(win, padding=16); frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Starting One_to_one — how do you want to run?",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(frm, justify="left", foreground="#555", text=(
            "•  One session — just open the app to make or take a single call.\n\n"
            "•  Open line (always-on ringer) — open your room now and stay available:\n"
            "    whoever clicks your link or Calls you joins automatically, and the app\n"
            "    keeps running in the system tray and starts with Windows.")).pack(
            anchor="w", pady=(8, 14))
        br = ttk.Frame(frm); br.pack()

        def one():
            self.always_on = False
            win.destroy()

        def openline():
            win.destroy()
            self._open_persistent()

        ttk.Button(br, text="One session", command=one, width=16).pack(side="left", padx=6)
        ttk.Button(br, text="Open line (always-on)", command=openline,
                   width=22).pack(side="left", padx=6)

    def _open_persistent(self):
        self.always_on = True
        self._set_autostart(True)
        self._open_my_room()

    def _close_end_call(self):
        try: self.hangup()
        except Exception: pass
        self.always_on = True
        if self._tray is not None:
            self._hide_window()
            self.set_status("Running in the tray — still listening for calls.")
        else:
            self.set_status("Call ended — still running and listening. "
                            "(pystray not installed, so the window stays open.)")

    def _close_end_program(self):
        self._set_autostart(False)   # don't relaunch at Windows startup
        self._real_quit()

    def on_close(self):
        """Ask: end the call (keep running) or end the program."""
        win = tk.Toplevel(self.root); win.title("Close One_to_one")
        win.transient(self.root); win.grab_set()
        frm = ttk.Frame(win, padding=16); frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Close One_to_one", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(frm, justify="left", foreground="#555", text=(
            "•  End call — hang up any call but keep the program running and\n"
            "    listening (in the system tray) so you can still receive calls.\n\n"
            "•  End program — fully quit and stop receiving (also removes it from\n"
            "    the tray and from starting with Windows).")).pack(
            anchor="w", pady=(8, 14))
        br = ttk.Frame(frm); br.pack()
        ttk.Button(br, text="End call (keep running)",
                   command=lambda: (win.destroy(), self._close_end_call()),
                   width=24).pack(side="left", padx=6)
        ttk.Button(br, text="End program (quit)",
                   command=lambda: (win.destroy(), self._close_end_program()),
                   width=22).pack(side="left", padx=6)


def _extract_url(argv):
    for a in argv[1:]:
        if a.startswith(URL_SCHEME + "://"):
            return a
    return None


def _forward_to_running(payload):
    try:
        with socket.create_connection(("127.0.0.1", CTRL_PORT), timeout=2) as s:
            s.sendall(payload.encode("utf-8"))
        return True
    except Exception:
        return False


def main():
    url = _extract_url(sys.argv)
    # If an instance is already running, hand it the link (or "show") and exit,
    # so we never open a second window or fight over the listen port.
    if _forward_to_running(url or "show"):
        sys.exit(0)
    root = tk.Tk()
    VideoChatV3_2(root, launch_url=url)
    root.mainloop()


if __name__ == "__main__":
    main()
