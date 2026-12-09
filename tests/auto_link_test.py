"""A freshly installed program links itself: it asks the shop's server, the owner taps «اربطه» in Telegram, and the program
takes its key. Refusing stops it; a stranger can't read someone else's request; the owner is told once per install."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import pos_sync, sync_client, core
k = kit()                                    # the server
srv = k.store
def post(url, body):                         # the program talks to this server
    with k.app.lock:
        if url.endswith("/api/pos/pair_status"):
            return pos_sync.pair_status(srv, body)
        st, new = pos_sync.pair_request(srv, body)
        if new:
            cards.append(pos_sync.pair_card(srv, body["pid"], pos_sync._pairs(srv)[body["pid"]]))
        return {"status": st}
cards = []
shop = core.Store("demo", tempfile.mkdtemp())
r1 = sync_client.pair_round(shop, post=post)
check("1 a fresh install asks by itself and waits", r1 == "pending" and sync_client.status(shop)["pair"] == "pending", r1)
check("2 the owner gets one Telegram card with «اربطه» and «رفض»", len(cards) == 1 and "اربطه" in str(cards[0][1]) and "رفض" in str(cards[0][1]), cards)
sync_client.pair_round(shop, post=post)
check("3 asking again doesn't send another card", len(cards) == 1)
pid = shop.setting("pair")["pid"]
try:
    pos_sync.pair_status(srv, {"pid": pid, "secret": "guess"}); stranger = True
except core.GoldError:
    stranger = False
check("4 someone without the install's secret gets nothing", not stranger)
t, _ = k.press(cards[0][1][0][0]["callback_data"])
check("5 the owner taps «اربطه»", "انربط" in t, t)
r2 = sync_client.pair_round(shop, post=post)
c = sync_client._cfg(shop)
key = pos_sync.keys(srv, k.owner)[0]["key"]
check("6 the program takes its key and the shop's address by itself", r2 == "linked" and c.get("key") == key and c.get("url") == core.SITE_DEFAULT, (r2, c.get("url")))
check("7 the link chip says linked", sync_client.status(shop)["linked"])
check("7b the computer got its own letter for new piece codes (not the server's D/G)", (c.get("prefix") or "") not in ("", "D", "G") and shop.setting("code_prefix") == c.get("prefix"), c.get("prefix"))
shop2 = core.Store("demo", tempfile.mkdtemp())
cards.clear(); sync_client.pair_round(shop2, post=post)
t2, _ = k.press(cards[0][1][-1][0]["callback_data"])
r3 = sync_client.pair_round(shop2, post=post)
check("8 «رفض»: that install is not linked", r3 == "rejected" and not sync_client.status(shop2)["linked"] and "رفضت" in t2, (r3, t2))
done()
