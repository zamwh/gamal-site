"""Screen saver: present on every page, logo shipped, setting 5/10/off with 5 as default, first touch swallowed."""
import os, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ui = open(os.path.join(R, "ui", "index.html"), encoding="utf-8").read()
ok = 0
def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name); ok += bool(cond)
    if not cond: sys.exit(1)
check("overlay outside every page", ui.index('id="gmSS"') > ui.rindex('data-p="look"'))
check("gold logo shipped", os.path.getsize(os.path.join(R, "assets", "logo_gold.webp")) > 100000)
check("setting buttons 5/10/off", all(f'onclick="ssSet({v})"' in ui for v in (5, 10, 0)))
check("default 5 minutes", "v===null?5" in ui)
check("first touch swallowed", "stopImmediatePropagation" in ui and "swallowUntil" in ui)
check("no hint text", "gmss-hint" not in ui and "للمتابعة" not in ui)
check("30 fps cap", "if(now-last<31)return" in ui)
web = open(os.path.join(R, "web.py"), encoding="utf-8").read()
check("the program's local server serves .webp from assets", "png|woff2|jpg|webp" in web)
check("no sun rays", "RAYS" not in ui)
check("runs only while shown", "cancelAnimationFrame(raf)" in ui)
print(f"{ok}/{ok} passed")
