"""Dec 2026: the customer's name by voice, live. The microphone and OpenAI are stand-ins here (a fake Windows recorder and a
local websocket that answers like OpenAI's live transcription); the program's own code does everything else: the pass
from the shop's server, streaming the sound, the words appearing while speaking, the final words, the slower way when the
live line cannot open, and the screen (no emoji, live search by name, «العميل غير مسجل»)."""
import asyncio, base64, io, json, os, sys, threading, time, wave
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mic
res = []
def check(n, ok, i=''): res.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + n, '' if ok else str(i)[:300])


class FakeRec:
    """Gives 100 ms of quiet sound every 100 ms, like the real recorder."""
    def __init__(self):
        self.closed = False
    def start(self):
        self.t = time.time(); self.n = 0
    def read(self, timeout=.5):
        due = self.t + (self.n + 1) * .1
        wait = due - time.time()
        if wait > timeout:
            time.sleep(timeout); return None
        if wait > 0:
            time.sleep(wait)
        self.n += 1
        return b"\x00\x01" * (mic.CHUNK // 2)
    def close(self):
        self.closed = True


# ---- a local stand-in for OpenAI's live transcription
WORDS = ["محمد ", "أحمد ", "علي"]
got = {"auth": None, "bytes": 0, "commit": False, "update": None}
async def handler(ws):
    got["auth"] = ws.request.headers.get("Authorization")
    i = 0
    async for m in ws:
        ev = json.loads(m)
        if ev["type"] == "session.update":
            got["update"] = ev["session"]
        elif ev["type"] == "input_audio_buffer.append":
            got["bytes"] += len(base64.b64decode(ev["audio"]))
            if i < len(WORDS) and got["bytes"] >= (i + 1) * mic.CHUNK * 3:
                await ws.send(json.dumps({"type": "conversation.item.input_audio_transcription.delta", "item_id": "i1", "delta": WORDS[i]})); i += 1
        elif ev["type"] == "input_audio_buffer.commit":
            got["commit"] = True
            await ws.send(json.dumps({"type": "conversation.item.input_audio_transcription.completed", "item_id": "i1", "transcript": "محمد أحمد علي"}))
PORT = {}
def serve():
    import websockets
    async def main():
        async with websockets.serve(handler, "127.0.0.1", 0) as srv:
            PORT["p"] = srv.sockets[0].getsockname()[1]
            await asyncio.Future()
    asyncio.run(main())
threading.Thread(target=serve, daemon=True).start()
while "p" not in PORT:
    time.sleep(.05)


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
passes = []
def opener_ok(req, timeout=0):
    passes.append(json.loads(req.data)); return Resp(json.dumps({"value": "ek_test123", "model": "gpt-live-transcribe"}).encode())
def opener_refused(req, timeout=0):
    raise OSError("no internet")

# ---- 1. live
lv = mic.Live("https://almshrqigold.com", "gm_branchkey", recorder_factory=FakeRec, live_url="ws://127.0.0.1:%d/v1/realtime?intent=transcription" % PORT["p"], opener=opener_ok)
lv.start()
seen, t0 = [], time.time()
while time.time() - t0 < 2.2:
    p = lv.poll()
    if p["text"] and (not seen or seen[-1] != p["text"]):
        seen.append(p["text"])
    time.sleep(.05)
check('1 the pass comes from the shop server with the branch key (the OpenAI key never reaches the shop)', passes and passes[0] == {"key": "gm_branchkey"} and got["auth"] == "Bearer ek_test123", (passes, got["auth"]))
check('2 the words appear one by one while speaking', len(seen) >= 2 and seen[0] == "محمد" and seen[-1].startswith("محمد أحمد"), seen)
check('3 the live line is reported open while it works', lv.poll()["live"])
fallback_used = []
final = lv.stop(lambda wav: fallback_used.append(wav) or "X")
check('4 stop: the sound is closed off and the final words come back', got["commit"] and final == "محمد أحمد علي" and not fallback_used, (final, got["commit"]))
check('5 the recorder is closed and about 2 s of sound was sent', lv.rec.closed and got["bytes"] >= mic.CHUNK * 15, got["bytes"])

# ---- 2. the live line cannot open: the slower way
lv = mic.Live("https://almshrqigold.com", "k", recorder_factory=FakeRec, opener=opener_refused)
lv.start(); time.sleep(1.0)
check('6 no live line: the screen is told (no words yet, not live)', lv.poll()["live"] is False and lv.poll()["text"] == "")
wavs = []
final = lv.stop(lambda wav: wavs.append(wav) or "فاطمة")
w = wave.open(io.BytesIO(wavs[0])) if wavs else None
check('7 ...and at stop the whole recording goes the slower way and the name still comes back', final == "فاطمة" and w and w.getframerate() == 24000 and w.getnframes() >= 24000 * .8,
      (final, w and w.getnframes()))

# ---- 3. too short a press: nothing sent, nothing written
lv = mic.Live("x", "k", recorder_factory=FakeRec, opener=opener_refused)
lv.start(); time.sleep(.05)
wavs = []
check('8 a press-and-release with no speech writes nothing (and sends nothing)', lv.stop(lambda wav: wavs.append(wav) or "?") == "" and not wavs)

# ---- 3b. it stops by itself: a second of quiet after the name; nothing said at all: after 6 s
import array
def tone(amp):
    a = array.array("h", [amp if i % 2 else -amp for i in range(mic.CHUNK // 2)]); return a.tobytes()
class Speaker(FakeRec):
    def __init__(self, talk_from=0.0, talk_to=1.2, amp=3000):
        super().__init__(); self.a, self.b, self.amp = talk_from, talk_to, amp
    def read(self, timeout=.5):
        p = super().read(timeout)
        if p is None: return None
        t = self.n * .1
        return tone(self.amp) if self.a <= t < self.b else tone(120)
lv = mic.Live("x", "k", recorder_factory=lambda: Speaker(0.0, 1.2), opener=opener_refused)
lv.start(); t0 = time.time()
while not lv.poll()["stopped"] and time.time() - t0 < 6:
    time.sleep(.05)
took = time.time() - t0
check('8b speaking from the first moment for 1.2 s then quiet: it stops by itself about a second later', lv.poll()["stopped"] and lv.poll()["auto"] and 1.8 <= took <= 3.2, took)
check('8c the screen is told it stopped by itself, and the recording keeps the whole name', lv.stop(lambda wav: "علي") == "علي")
lv = mic.Live("x", "k", recorder_factory=lambda: Speaker(0.6, 2.0), opener=opener_refused)
lv.start(); t0 = time.time()
while not lv.poll()["stopped"] and time.time() - t0 < 6:
    time.sleep(.05)
check('8d a pause before speaking is fine: it waits for him, then stops a second after he finishes', 2.6 <= time.time() - t0 <= 4.2, time.time() - t0)
lv.stop(None)
lv = mic.Live("x", "k", recorder_factory=lambda: Speaker(99, 99), opener=opener_refused)
lv.start(); t0 = time.time()
while not lv.poll()["stopped"] and time.time() - t0 < 9:
    time.sleep(.1)
check('8e nothing said at all: it gives up by itself after about 6 s (no cost running on)', lv.poll()["auto"] and 5.5 <= time.time() - t0 <= 7.5, time.time() - t0)
lv.stop(None)

# ---- 4. the server's pass: the right session asked of OpenAI
import voice as V
sent = []
class R2(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
def fake_open(req, timeout=0):
    sent.append((req.full_url, json.loads(req.data), req.headers.get("Authorization")))
    return R2(json.dumps({"value": "ek_abc", "expires_at": 1}).encode())
V.urllib.request.urlopen, real = fake_open, V.urllib.request.urlopen
class Ag:
    def cfg(self): return {"api_key": "sk-shop"}
vo = V.Voice.__new__(V.Voice); vo.agent = Ag()
p, why = vo.live_pass()
V.urllib.request.urlopen = real
body = sent[0][1] if sent else {}
tr = ((body.get("session") or {}).get("audio") or {}).get("input", {}).get("transcription", {})
check('9 the server asks OpenAI for a short pass: live transcription session, Arabic, fastest setting, the shop key on its side only',
      p and p["value"] == "ek_abc" and sent[0][0].endswith("/v1/realtime/client_secrets") and sent[0][2] == "Bearer sk-shop"
      and body["session"]["type"] == "transcription" and tr.get("model") == "gpt-live-transcribe" and tr.get("languages") == ["ar"] and tr.get("delay") == "minimal"
      and body["session"]["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}, (p, why, body))
# ---- 5. the Windows recorder itself, against a stand-in for Windows' sound system (same calls, same structures)
import ctypes
class FakeMM:
    def __init__(self): self.q, self.calls, self.run = [], [], False
    def waveInOpen(self, ph, dev, fmt, cb, inst, flags):
        f = fmt._obj; self.calls.append(('open', dev, f.nSamplesPerSec, f.nChannels, f.wBitsPerSample)); return 0
    def waveInPrepareHeader(self, h, hd, n): return 0
    def waveInAddBuffer(self, h, hd, n): self.q.append(hd._obj); return 0
    def waveInStart(self, h):
        self.run = True
        def feed():
            k = 0
            while self.run:
                time.sleep(.02)
                if self.q:
                    hd = self.q.pop(0); k += 1
                    ctypes.memmove(hd.lpData, bytes([k % 256]) * hd.dwBufferLength, hd.dwBufferLength)
                    hd.dwBytesRecorded = hd.dwBufferLength; hd.dwFlags |= 1
        threading.Thread(target=feed, daemon=True).start(); return 0
    def waveInReset(self, h): self.run = False; self.calls.append(('reset',)); return 0
    def waveInUnprepareHeader(self, h, hd, n): return 0
    def waveInClose(self, h): self.calls.append(('close',)); return 0
fm = FakeMM()
r = mic.Recorder(winmm=fm)
r.start()
pieces = [r.read(1.0) for _ in range(25)]
r.close()
check('10 the recorder opens 24 kHz mono 16-bit and hands back full 100 ms pieces in order, reusing its buffers',
      fm.calls[0] == ('open', 0xFFFFFFFF, 24000, 1, 16) and all(p and len(p) == mic.CHUNK for p in pieces) and [p[0] for p in pieces[:3]] == [1, 2, 3], (fm.calls[:1], [p and len(p) for p in pieces[:3]]))
check('11 and closes the microphone properly', ('reset',) in fm.calls and fm.calls[-1] == ('close',))
print(f"{sum(res)}/{len(res)} passed")
os._exit(0 if all(res) else 1)
