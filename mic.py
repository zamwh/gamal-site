"""The cashier's microphone (Dec 2026): say the customer's name, it is written.

Recording uses Windows' own sound recorder (MCI, part of every Windows; nothing to install), 16 kHz mono, at most 12 s.
The recording goes to the shop's own server (with the branch key the sync already uses); the server writes it with the
shop's OpenAI key, so the key never sits on the shop computer. Every MCI call runs on one thread of its own."""
import base64
import json
import os
import queue
import tempfile
import threading
import time
import urllib.request

MAX_S = 12
_q = queue.Queue()
_worker = None
_started = 0.0


def _mci(cmd):
    import ctypes
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(cmd, buf, 255, 0)
    if err:
        msg = ctypes.create_unicode_buffer(256)
        ctypes.windll.winmm.mciGetErrorStringW(err, msg, 255)
        raise RuntimeError(msg.value or ("MCI %d" % err))
    return buf.value


def _loop():
    while True:
        fn, box = _q.get()
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e
        box["done"].set()


def _run(fn, timeout=15):
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_loop, daemon=True, name="mic")
        _worker.start()
    box = {"done": threading.Event()}
    _q.put((fn, box))
    if not box["done"].wait(timeout):
        raise RuntimeError("الميكروفون ما رد")
    if "e" in box:
        raise box["e"]
    return box.get("r")


def start():
    """Starts recording (an earlier one left open is dropped)."""
    global _started

    def f():
        try:
            _mci("close gmrec")
        except Exception:
            pass
        _mci("open new type waveaudio alias gmrec")
        try:
            _mci("set gmrec time format ms bitspersample 16 channels 1 samplespersec 16000 bytespersec 32000 alignment 2")
        except Exception:
            pass                                 # some sound cards refuse: their own format is still fine for transcription
        _mci("record gmrec")
    _run(f)
    _started = time.time()


def stop():
    """Stops and returns the recording as WAV bytes."""
    path = os.path.join(tempfile.gettempdir(), "gm_name_%d.wav" % os.getpid())

    def f():
        try:
            _mci("stop gmrec")
            _mci('save gmrec "%s"' % path)
        finally:
            try:
                _mci("close gmrec")
            except Exception:
                pass
        with open(path, "rb") as fh:
            return fh.read()
    try:
        return _run(f)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def cancel():
    try:
        _run(lambda: _mci("close gmrec"), 5)
    except Exception:
        pass


def transcribe(url, key, wav, kind="name", timeout=25):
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
