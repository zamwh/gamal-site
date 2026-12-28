import socket


def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def gold(app, n, w=2.0):
    s = app.store
    o = s.one("SELECT id FROM users WHERE username='owner'")["id"]; b = s.branches()[0]["id"]
    out = [s.add_piece(o, "خاتم", 21, w, "gram", 3000, b, title="خاتم اختبار") for _ in range(n)]
    return [p["code"] if isinstance(p, dict) else p for p in out]
