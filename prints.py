# -*- coding: utf-8 -*-
"""Any laptop of the shop prints (1 Jan 2027): a paper or a label comes out of the laptop that has the printer, whichever one that is.

The laptop that holds the book draws it (`parcel`: the finished pages, or the labels' data), the one with the printer puts it on paper
(`put`). Who prints, in this order: the laptop where it was pressed, the main one, another linked one. Nothing is sent to a printer that
Windows says is unplugged while a working one is somewhere else."""
import base64
import functools
import io
import os
import threading
import time

KIND = {"print_invoice": "paper", "sheet_print": "paper", "print_label": "label", "print_trays": "label"}
GONE = ("no_printer", "printer_unavailable")                     # nothing came out: another laptop may try. Anything else may have printed: never twice
TAKE, DONE = 15, 90                                              # a linked laptop takes its paper within so many seconds, and answers within so many
_at, _list, _busy, _lk = 0.0, [], False, threading.Lock()
SINK = threading.local()


def _label(name):
    from app import Api
    return Api._is_label_printer(name)


def _look():
    global _at, _list, _busy
    import devices
    try:
        got = devices.printers()
        with _lk:
            _list, _at = got, time.time()
    finally:
        _busy = False


def mine(wait=True):
    """This laptop's real printers, as Windows listed them less than a minute ago. wait=False: what is known now, asked again behind."""
    global _busy
    import devices
    if time.time() - _at > 45:
        if wait:
            _look()
        elif not _busy:
            _busy = True
            threading.Thread(target=_look, daemon=True, name="printers").start()
    with _lk:
        return [p for p in _list if not any(v in p["name"].lower() for v in devices.VIRTUAL)]


def can(wait=True):
    """Which papers this laptop can print right now."""
    L = [p for p in mine(wait) if not p.get("offline")]
    return {"paper": any(not _label(p["name"]) for p in L), "label": any(_label(p["name"]) for p in L)}


def pick(kind, wanted=""):
    L = sorted((p for p in mine() if _label(p["name"]) == (kind == "label")), key=lambda p: (bool(p.get("offline")), p["name"] != wanted, not p.get("default")))
    return L[0]["name"] if L else ""


# ---------------------------------------------------------------- drawn here
def parcel(api, m, a):
    """What print_… would have sent to the printer, ready to travel. Raises GoldError with the same words as the button."""
    from core import GoldError
    SINK.jobs = []
    try:
        f = getattr(api, m)
        r = getattr(f, "__wrapped__", lambda _, *x: f(*x))(api, *a)
        jobs = SINK.jobs
    finally:
        SINK.jobs = None
    if not r.get("ok"):
        raise GoldError(r.get("error") or "ما انطبع")
    if not jobs:
        raise GoldError("ما قدرنا نجهز الورقة للطباعة. جرّب مرة ثانية")
    out = []
    for fn, x, k in jobs:
        if fn == "gdi_pages":
            pages = []
            for p in x[1]:
                b = io.BytesIO()
                p.save(b, "PNG", compress_level=3)
                pages.append(base64.b64encode(b.getvalue()).decode())
            out.append({"f": fn, "pr": x[0], "pages": pages, "a": list(x[2:]), "k": k})
        else:
            out.append({"f": fn, "lab": x[0], "pr": x[1], "a": list(x[2:]), "k": k})
    return {"m": m, "kind": KIND[m], "jobs": out}


def send(fn, *a, **k):
    """The last step of every print button: to the printer, or into the parcel being made."""
    jobs = getattr(SINK, "jobs", None)
    if jobs is None:
        import label_print
        return getattr(label_print, fn)(*a, **k)
    jobs.append((fn, a, k))
    return "sent"


def sinking():
    return getattr(SINK, "jobs", None) is not None


# ---------------------------------------------------------------- printed here
def put(p, log=None):
    """On this laptop's own printer: True, or a reason as the buttons give."""
    import label_print
    from app import Api
    pr, n, res = "", 0, "error"
    if not Api._print_gate.acquire(timeout=60):
        return "busy"
    try:
        for j in p["jobs"]:
            pr = pick(p["kind"], j.get("pr") or "")
            if not pr:
                raise OSError("no_printer")
            if j["f"] == "gdi_pages":
                from PIL import Image
                pages = [Image.open(io.BytesIO(base64.b64decode(x))) for x in j["pages"]]
                label_print.gdi_pages(pr, pages, *j["a"], **j["k"])
            else:
                label_print.print_tail(j["lab"], pr, *j["a"], **j["k"])
            n += 1
        res = True
    except OSError as e:
        res = str(e) if str(e) in GONE and not n else "error"
        if log:
            log("linked %s on %r: %s" % (p["m"], pr, e))
    except Exception as e:
        if log:
            log("linked %s on %r: %r" % (p["m"], pr, e))
    finally:
        Api._print_gate.release()
    if log:
        log("linked %s on %r -> %s (%d)" % (p["m"], pr, res, n))
    return res


def said(p, res):
    """The button's own answer: print_trays says how many came out."""
    return {"ok": True, "data": len(p["jobs"]) if res is True and p["m"] == "print_trays" else res}


# ---------------------------------------------------------------- the main laptop without the printer
def anywhere(fn):
    """A print button of the main laptop's program: when the printer is on a linked laptop, the paper comes out there."""
    m = fn.__name__

    @functools.wraps(fn)
    def go(self, *a, **k):
        hub = getattr(self._app, "_hub", None)
        if sinking() or hub is None or not self._uid or not hub.prints(KIND[m]):
            return fn(self, *a, **k)
        if k:                                          # named arguments: as the button itself takes them
            import inspect
            b = inspect.signature(fn).bind(self, *a, **k)
            a = b.args[1:]
        if can()[KIND[m]]:
            r = fn(self, *a)
            if not r.get("ok") or r.get("data") not in GONE:
                return r
        from core import GoldError
        try:
            p = parcel(self, m, a)
        except GoldError as e:
            return {"ok": False, "error": str(e)}
        res = hub.print_there(p)
        self._print_log("%s %s on a linked laptop -> %s" % (m, a[:1], res))
        return said(p, res)
    return go


def log_to(folder):
    def log(line):
        try:
            with open(os.path.join(folder, "print.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
        except OSError:
            pass
    return log
