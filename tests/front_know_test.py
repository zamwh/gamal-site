"""The assistant knows what is on the home page (owner, 2026-12-02): the hero pictures, the hero video and the «وصل حديثاً» photo, and which
piece each one opens. Vision reads each picture once; a note typed with the photo wins; a replaced picture is read again."""
import io, json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, urllib.request
from agent import SalesAgent
from PIL import Image
res = []
def check(n, ok, i=""): res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + n, "" if ok else "| " + str(i)[:300])
d = tempfile.mkdtemp(); s = core.Store("demo", d); s.set_setting("storefront", {"only": False})
ag = SalesAgent(s, threading.RLock())
mdir = os.path.join(s.base_dir, "media", s.mode); os.makedirs(mdir, exist_ok=True)
for n in ("h1.jpg", "h2.jpg", "poster.jpg", "ar1.jpg", "ar2.jpg"):
    Image.new("RGB", (400, 300), (200, 160, 60)).save(os.path.join(mdir, n))
pc = s.q("SELECT code,title FROM pieces WHERE status='available' AND show_online=1 LIMIT 2")
s.set_setting("hero", ["h1.jpg", "h2.jpg", ""])
s.set_setting("hero_video", {"file": "v.mp4", "poster": "poster.jpg", "code": pc[0]["code"]})
s.set_setting("arrival", {"file": "ar1.jpg", "code": pc[1]["code"]})
s.db.commit()
b0 = ag.front_block()
check("1 without a key the block still lists the three places and the linked pieces", "صورة الواجهة 1" in b0 and "فيديو الواجهة" in b0 and "وصل حديثاً" in b0 and pc[0]["code"] in b0 and pc[1]["code"] in b0, b0)
check("2 the empty third hero slot is not listed", "صورة الواجهة 3" not in b0)
calls = []
class R:
    def __init__(self, t): self.t = t
    def read(self): return json.dumps({"choices": [{"message": {"content": self.t}}]}).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False
orig = urllib.request.urlopen
urllib.request.urlopen = lambda req, timeout=0: (calls.append(1), R("طقم عروس ذهبي على مجسم أسود، إضاءة دافئة."))[1]
_cfg0 = ag.cfg
ag.cfg = lambda: dict(_cfg0(), enabled=True, api_key="k", model="m")
n = ag.describe_front()
check("3 vision described the 4 pictures (2 hero, video poster, arrival)", n == 4 and len(calls) == 4, (n, len(calls)))
b1 = ag.front_block()
check("4 the description is in the block", b1.count("طقم عروس ذهبي على مجسم أسود") == 4, b1)
check("5 read once: a second round makes no new calls", ag.describe_front() == 0 and len(calls) == 4)
ag.set_front_note("h1", "الصورة الأولى فيها عقد لؤلؤ وذهب", "staff")
check("6 a note typed with the photo wins over the machine", "عقد لؤلؤ وذهب" in ag.front_block() and ag.describe_front() == 0)
s.set_setting("arrival", {"file": "ar2.jpg", "code": pc[1]["code"]}); s.db.commit()
check("7 a replaced photo is not described by the old text", "حديثاً»: لم يُوصف بعد" in ag.front_block())
check("8 …and is read again", ag.describe_front() == 1 and "حديثاً»: طقم عروس" in ag.front_block())
urllib.request.urlopen = orig
# the block reaches the model on a real turn
seen = []
def fake(cfg, msgs):
    seen.append(" ".join(m["content"] for m in msgs if m["role"] == "system" and isinstance(m["content"], str)))
    return {"choices": [{"message": {"content": "أهلاً"}}], "usage": {}}, cfg
ag._call_any = fake
ag.cfg = lambda: dict(_cfg0(), enabled=True, api_key="k", model="m", brain=False)
ag.chat("kk", "وش الصورة اللي في الواجهة؟")
check("9 the block is in the prompt of a turn", any("واجهة الموقع الآن" in x for x in seen), len(seen))
sys.exit(0 if all(res) else 1)
