"""WhatsApp (Dec 2026): the agent doesn't sell. It reads the customer's message (parts read together), rates the case, sends the
team a Telegram card, and by default sends no paid reply (the free app greeting already answers). The app's own greeting is not
taken as the team answering. Numbers typed without the country code get it. A shop sale's invoice goes to the customer once."""
import os, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from feat_kit import kit, check, done
import whatsapp, pos_sync
k = kit()
k.app.agent = getattr(k.app, "agent", None)
wa = whatsapp.WhatsApp(k.app); k.app.wa = wa
sent, cards = [], []
wa._api = lambda body, w, kind, text, by: (sent.append((w, kind, text, by)), {"ok": True, "id": "x"})[1]
wa._notify = lambda t: cards.append(t)
wa.save({"phone_number_id": "1", "token": "t", "enabled": True, "triage_wait_s": 0})
wa.save({"mode": "triage"})
check("1 triage mode: rating cases, no paid reply by default", wa.cfg()["mode"] == "triage" and wa.cfg()["triage_reply"] == "" and whatsapp.DEFAULT["mode"] == "hybrid")
check("2 numbers without the country code get it", [whatsapp.to_wa(x) for x in ("770088801", "0770088801", "0551234567", "+967 770 088 801")]
      == ["967770088801", "967770088801", "966551234567", "967770088801"])
def msg(text, frm="967771112222", mid=None):
    return {"from": frm, "id": mid or str(time.time()), "type": "text", "text": {"body": text}}
wa.save({"triage_wait_s": 1})
wa._on_message(msg("السلام عليكم"), "أبو محمد"); wa._on_message(msg("ابغى عقد لعروس بميزانية مليون اليوم"), "أبو محمد")
time.sleep(1.6)
check("3 the two parts are read together into one rating card", len(cards) == 1 and "عقد" in cards[0] and "السلام" in cards[0], cards)
check("4 rated as buying, serious", "شراء" in cards[0] and "★★★★" in cards[0], cards[0][:160])
check("5 no paid message went to the customer", not [s for s in sent if s[3] == "agent"], sent)
wa._on_message(msg("وعندي ذهب قديم"), "أبو محمد"); time.sleep(1.6)
check("6 later the same day: only a free note to the team", len(cards) == 2 and cards[1].startswith("↪️") and not [s for s in sent if s[3] == "agent"], cards[-1:])
wa.save({"triage_reply": "وصل استفسارك، نرد عليك قريب."})
wa._on_message(msg("كم سعر الجرام", frm="967773334444"), "سالم"); time.sleep(1.6)
check("7 a reply text set by the owner: exactly one paid reply", len([s for s in sent if s[3] == "agent"]) == 1, sent)
# the app's own greeting (echo right after the customer's first message) is not the team answering
wa._log("in1", "+967775556666", "in", "text", "مرحبا", "received", "x")
check("8 the app's automatic greeting is not taken as the team answering", wa._is_auto_greeting("+967775556666", "أهلاً بك في جمال المشرقي"))
# invoice after a shop sale
key = pos_sync.keys(k.store, k.owner)[0]["key"]
code = k.store.one("SELECT code FROM pieces WHERE status='available' ORDER BY code LIMIT 1")["code"]
pos_sync.sync(k.store, {"key": key, "sales": [{"ref": "R1", "codes": [code], "customer": "علي", "phone": "770000111", "number": "DS000123"}]})
check("9 the shop sale waits to send its invoice", (k.store.setting("wa_invoice_pending") or [{}])[0].get("number") == "DS000123")
n0 = wa.flush_invoices()
check("10 no invoice template yet: kept, nothing sent", n0 == 0)
wa.save({"template_invoice": "invoice_ar"})
n1 = wa.flush_invoices()
inv = [s for s in sent if s[3] == "invoice"]
check("11 with the template: one invoice to +967770000111 with the shop invoice number and the certificate link", n1 == 1 and inv and inv[0][0] == "+967770000111"
      and "DS000123" in inv[0][2] and "/C/" + code in inv[0][2], inv)
check("12 sent once only", wa.flush_invoices() == 0)
done()
