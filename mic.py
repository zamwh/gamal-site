"""The cashier's microphone (Dec 2026): say the customer's name and the words appear while you speak.

- Sound comes from Windows' own recorder (waveIn, part of every Windows; nothing to install): 24 kHz mono, in pieces of
  a tenth of a second.
- Live: the shop's server hands out a short-lived pass (it keeps the shop's OpenAI key to itself); with it this program
  streams the pieces straight to OpenAI's fastest live transcription and shows each word as it comes.
- If the live line cannot open (no internet to OpenAI, a refused pass), nothing is lost: the whole recording goes to the
  server when you stop and comes back written (the slower way).
All the sound work runs on one thread of its own; the screen only asks «what is written so far?»."""
import base64
import io
import json
import os
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
import wave

RATE = 24000
CHUNK = RATE * 2 // 10          # 100 ms of 16-bit mono
MAX_S = 12                      # the name; a question to the assistant may run longer (MAX_ASK_S)
MAX_ASK_S = 30
QUIET_S = 1.0                   # after speech, this much quiet ends the dictation by itself
NO_SPEECH_S = 6.0               # nothing said at all: stop


def level(piece):
    """How loud a piece is (average size of every 8th sample) — enough to tell speech from a quiet shop."""
    import array
    a = array.array("h")
    a.frombytes(piece[: len(piece) // 2 * 2])
    if not a:
        return 0
    smp = a[::8]
    return sum(abs(x) for x in smp) / len(smp)
LIVE_URL = "wss://api.openai.com/v1/realtime?intent=transcription"


# ---------------------------------------------------------------- Windows' recorder
class Recorder:
    """waveIn with a ring of buffers; read() gives each finished 100 ms piece."""
    WHDR_DONE = 1

    def __init__(self, winmm=None):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        self.mm = winmm or ctypes.windll.winmm

        class WAVEFORMATEX(ctypes.Structure):
            _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                        ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                        ("cbSize", wintypes.WORD)]

        class WAVEHDR(ctypes.Structure):
            _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                        ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                        ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]
        self.WAVEHDR = WAVEHDR
        self.fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        self.h = ctypes.c_void_p()
        self.bufs, self.hdrs, self.i = [], [], 0

    def _ok(self, rc, what):
        if rc:
            raise RuntimeError("%s (%d)" % (what, rc))

    def start(self):
        c = self.c
        self._ok(self.mm.waveInOpen(c.byref(self.h), 0xFFFFFFFF, c.byref(self.fmt), 0, 0, 0), "ما فيه ميكروفون")
        for _ in range(10):
            b = c.create_string_buffer(CHUNK)
            hd = self.WAVEHDR()
            hd.lpData = c.cast(b, c.c_void_p)
            hd.dwBufferLength = CHUNK
            self._ok(self.mm.waveInPrepareHeader(self.h, c.byref(hd), c.sizeof(hd)), "الميكروفون")
            self._ok(self.mm.waveInAddBuffer(self.h, c.byref(hd), c.sizeof(hd)), "الميكروفون")
            self.bufs.append(b)
            self.hdrs.append(hd)
        self._ok(self.mm.waveInStart(self.h), "الميكروفون")

    def read(self, timeout=0.5):
        """The next finished piece (bytes), or None when none is ready yet."""
        c, hd = self.c, self.hdrs[self.i]
        end = time.time() + timeout
        while not hd.dwFlags & self.WHDR_DONE:
            if time.time() > end:
                return None
            time.sleep(0.01)
        data = c.string_at(hd.lpData, hd.dwBytesRecorded)
        hd.dwFlags &= ~self.WHDR_DONE
        hd.dwBytesRecorded = 0
        self.mm.waveInAddBuffer(self.h, c.byref(hd), c.sizeof(hd))
        self.i = (self.i + 1) % len(self.hdrs)
        return data

    def close(self):
        c = self.c
        try:
            self.mm.waveInReset(self.h)
            for hd in self.hdrs:
                self.mm.waveInUnprepareHeader(self.h, c.byref(hd), c.sizeof(hd))
            self.mm.waveInClose(self.h)
        except Exception:
            pass


def wav_bytes(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------- a small websocket (no outside library)
class WS:
    def __init__(self, url, headers, timeout=8):
        u = urllib.parse.urlparse(url)
        host, port = u.hostname, u.port or (443 if u.scheme == "wss" else 80)
        raw = socket.create_connection((host, port), timeout)
        self.s = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if u.scheme == "wss" else raw
        key = base64.b64encode(os.urandom(16)).decode()
        req = ["GET %s HTTP/1.1" % ((u.path or "/") + (("?" + u.query) if u.query else "")), "Host: %s" % host,
               "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Key: " + key, "Sec-WebSocket-Version: 13"]
        req += ["%s: %s" % kv for kv in headers.items()]
        self.s.sendall(("\r\n".join(req) + "\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.s.recv(4096)
            if not chunk:
                raise ConnectionError("closed during handshake")
            head += chunk
        head, self.buf = head.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.split(b"\r\n", 1)[0].decode("latin-1")[:120])
        self.wl = threading.Lock()

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, op, data):
        n = len(data)
        hdr = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else
                                    bytes([0x80 | 126]) + n.to_bytes(2, "big") if n < 65536 else bytes([0x80 | 127]) + n.to_bytes(8, "big"))
        mask = os.urandom(4)
        m = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big") if n else b""
        with self.wl:
            self.s.sendall(hdr + mask + body)

    def send(self, obj):
        self._frame(1, json.dumps(obj, ensure_ascii=False).encode())

    def recv(self, timeout=0.2):
        self.s.settimeout(timeout)
        msg = b""
        while True:
            try:
                b1, b2 = self._read(2)
            except socket.timeout:
                if not msg:
                    return None
                raise ConnectionError("cut")
            self.s.settimeout(10)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = int.from_bytes(self._read(2), "big")
            elif n == 127:
                n = int.from_bytes(self._read(8), "big")
            mk = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mk:
                data = bytes(b ^ mk[i % 4] for i, b in enumerate(data))
            if op == 8:
                raise ConnectionError("closed by server")
            if op == 9:
                self._frame(10, data)
                continue
            if op in (0, 1, 2):
                msg += data
                if b1 & 0x80:
                    return msg.decode("utf-8", "ignore")

    def close(self):
        try:
            self._frame(8, b"")
        except Exception:
            pass
        try:
            self.s.close()
        except Exception:
            pass


# ---------------------------------------------------------------- one live dictation
class Live:
    def __init__(self, server_url, branch_key, recorder_factory=Recorder, live_url=LIVE_URL, opener=None, live=True, kind="name"):
        self.server, self.key = server_url.rstrip("/"), branch_key
        self.rec_factory, self.live_url = recorder_factory, live_url
        self.opener = opener or urllib.request.urlopen
        self.text, self.parts, self.done = "", {}, threading.Event()
        self.pcm = bytearray()
        self.live = False
        self.err = ""
        self.stop_ev = threading.Event()
        self.ws = None
        self.final = threading.Event()
        self.t0 = time.time()
        self.want_live, self.kind = live, kind      # live=False: no words while speaking, written once at the end (cheaper)
        self.auto = False                          # stopped by itself (quiet after speech, or nothing said)
        self.spoke = False

    # the pass from the shop's server (the key stays there)
    def _pass(self):
        body = json.dumps({"key": self.key}).encode()
        req = urllib.request.Request(self.server + "/api/pos/voice_live", body, {"Content-Type": "application/json"})
        with self.opener(req, timeout=6) as r:
            return json.loads(r.read())

    def start(self):
        self.rec = self.rec_factory()
        self.rec.start()                          # the microphone first: a refused microphone is the first thing to say
        threading.Thread(target=self._run, daemon=True, name="mic-live").start()

    def _connect(self):
        try:
            p = self._pass()
            ws = WS(self.live_url, {"Authorization": "Bearer " + p["value"]})
            if p.get("session"):
                ws.send({"type": "session.update", "session": p["session"]})
            self.ws, self.live = ws, True
            threading.Thread(target=self._listen, daemon=True, name="mic-listen").start()
        except Exception as e:                    # no live line: the recording still goes to the server at the end
            self.err = str(e)[:160]
            self.live = False

    def _listen(self):
        while self.ws and not self.final.is_set():
            try:
                m = self.ws.recv(0.3)
            except Exception as e:
                self.err = self.err or str(e)[:160]
                self.live = False
                return
            if not m:
                continue
            try:
                ev = json.loads(m)
            except ValueError:
                continue
            t = ev.get("type", "")
            if t.endswith("input_audio_transcription.delta"):
                self.text += ev.get("delta") or ""
            elif t.endswith("input_audio_transcription.completed"):
                self.text = ev.get("transcript") or self.text
                self.final.set()
            elif t == "error" or t.endswith("transcription.failed"):
                self.err = str((ev.get("error") or {}).get("message") or t)[:160]
                self.final.set()

    def _run(self):
        if self.want_live:
            threading.Thread(target=self._connect, daemon=True).start()
        sent = 0
        floor, quiet, n = None, 0.0, 0
        try:
            limit = MAX_S if self.kind == "name" else MAX_ASK_S
            while not self.stop_ev.is_set() and time.time() - self.t0 < limit:
                piece = self.rec.read(0.3)
                if not piece:
                    continue
                self.pcm += piece
                # by itself: the room's own noise is learnt from the first pieces; speech is clearly above it; once he has
                # spoken, a second of quiet means he finished
                lv, n = level(piece), n + 1
                floor = min(400.0, lv if floor is None else (min(floor, lv) if n <= 3 else floor))   # never above a quiet room's level
                if lv > max(floor * 3, 450):
                    self.spoke, quiet = True, 0.0
                elif self.spoke:
                    quiet += len(piece) / (RATE * 2)
                    if quiet >= (QUIET_S if self.kind == "name" else 1.4):
                        self.auto = True
                        self.stop_ev.set()
                elif time.time() - self.t0 > NO_SPEECH_S:
                    self.auto = True
                    self.stop_ev.set()
                if self.live and self.ws:          # catch up on what was recorded while the line was opening
                    try:
                        while sent < len(self.pcm):
                            self.ws.send({"type": "input_audio_buffer.append",
                                          "audio": base64.b64encode(bytes(self.pcm[sent:sent + CHUNK * 4])).decode()})
                            sent = min(len(self.pcm), sent + CHUNK * 4)
                    except Exception as e:
                        self.err, self.live = str(e)[:160], False
        finally:
            for _ in range(3):                     # the last pieces after «stop»
                piece = self.rec.read(0.05)
                if piece:
                    self.pcm += piece
            self.rec.close()
            if self.live and self.ws:
                try:
                    if sent < len(self.pcm):
                        self.ws.send({"type": "input_audio_buffer.append", "audio": base64.b64encode(bytes(self.pcm[sent:])).decode()})
                    self.ws.send({"type": "input_audio_buffer.commit"})
                except Exception:
                    self.live = False
            self.done.set()

    def poll(self):
        return {"text": self.text.strip(), "live": self.live, "secs": round(time.time() - self.t0, 1),
                "stopped": self.stop_ev.is_set() or self.done.is_set(), "auto": self.auto,
                "ended": self.done.is_set() and (self.final.is_set() or not self.live)}

    def stop(self, fallback=None):
        """Stops and returns the final words. fallback(wav) is used when the live line never worked."""
        self.stop_ev.set()
        self.done.wait(3)
        if self.live:
            self.final.wait(4)
        if self.ws:
            self.ws.close()
        txt = self.text.strip()
        if not txt and fallback and len(self.pcm) > RATE * 2 * 0.3:
            txt = fallback(wav_bytes(bytes(self.pcm)))
        return txt


def transcribe(url, key, wav, kind="name", timeout=25):
    """The slower way: the whole recording to the shop's server, written back."""
    body = json.dumps({"key": key, "audio": base64.b64encode(wav).decode(), "kind": kind}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/pos/voice_name", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return str(json.loads(r.read()).get("text") or "")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = None
        raise RuntimeError(msg or "السيرفر ما رد (%s)" % e.code)
    except OSError:
        raise RuntimeError("ما فيه إنترنت — اكتب الاسم بيدك")


_cur = None
_lock = threading.Lock()


def start(server_url, key, **kw):
    global _cur
    with _lock:
        if _cur:
            try:
                _cur.stop_ev.set()
            except Exception:
                pass
        _cur = Live(server_url, key, **kw)
        _cur.start()
        return _cur


def current():
    return _cur


def finish(fallback=None):
    global _cur
    with _lock:
        cur, _cur = _cur, None
    return cur.stop(fallback) if cur else ""
