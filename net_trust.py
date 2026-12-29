# -*- coding: utf-8 -*-
"""How the shop program talks to the internet: under its own name, with its own list of certificate authorities, and with a plain reason when it fails.

The name: Cloudflare in front of the shop's site turns away Python's general name («Python-urllib», error 1010, 29 Dec 2026: no computer could fetch
updates or sync while the browser opened the site). The program now says who it is.

Python on Windows trusts only what the Windows store already holds, and a new Windows fetches an authority only when Windows' own parts need it: the browser
opens the site and the program does not (29 Dec 2026, a new laptop). The list browsers use (Mozilla's, assets/roots.pem from certifi) is
added to the store's. Every connection is still checked in full: name, dates and authority."""
import http.client
import os
import re
import socket
import ssl
import urllib.error
import urllib.request

NAME = "GamalAlmshrqi/1.0"
ROOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "roots.pem")
_default = ssl.create_default_context


def context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None, capath=None, cadata=None):
    if purpose is not ssl.Purpose.SERVER_AUTH or cafile or capath or cadata or not os.path.isfile(ROOTS):
        return _default(purpose, cafile=cafile, capath=capath, cadata=cadata)
    try:
        c = _default()
    except ssl.SSLError:                    # one damaged certificate in the Windows store stops Python from reading any of it
        return _default(cafile=ROOTS)
    c.load_verify_locations(cafile=ROOTS)
    return c


def install():
    ssl.create_default_context = context
    ssl._create_default_https_context = context
    o = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context()))
    o.addheaders = [("User-Agent", NAME)]
    urllib.request.install_opener(o)


def why(e):
    """(reason, short code for a photo) of a failed call. The reasons' sentences are UPD_MSG in the screen."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 403 and "cloudflare" in str((e.headers or {}).get("Server") or "").lower():
            try:
                n = re.search(rb"error code: (\d+)", e.read(400) or b"")       # the site's shield, not our server
            except Exception:
                n = None
            if n:
                return "shield", "HTTP-403-" + n.group(1).decode()
        return ("server" if e.code >= 500 else "refused"), "HTTP-%d" % e.code
    x = e.reason if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException) else e
    if isinstance(x, http.client.IncompleteRead):
        return "cut", "CUT-%d" % len(x.partial or b"")                       # the answer began and stopped on the way
    if isinstance(x, ssl.SSLCertVerificationError):
        n = getattr(x, "verify_code", 0)
        return ("clock" if n in (9, 10) else "cert"), "CERT-%s" % n          # 9 not valid yet, 10 expired: nearly always the computer's date
    if isinstance(x, ssl.SSLError):
        return "cert", "TLS-%s" % (getattr(x, "reason", None) or "ERROR")
    if isinstance(x, socket.gaierror):
        return "dns", "DNS-%s" % x.errno
    if isinstance(x, TimeoutError):
        return "slow", "TIMEOUT"
    if isinstance(x, ConnectionError) or getattr(x, "winerror", None) in (10013, 10051, 10065):
        return "blocked", "NET-%s" % (getattr(x, "winerror", None) or x.errno)
    if isinstance(x, OSError) and getattr(x, "filename", None):
        return "disk", "FILE-%s" % (getattr(x, "winerror", None) or x.errno)
    return "error", type(x).__name__
