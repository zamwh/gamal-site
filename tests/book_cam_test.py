"""The phone's camera in the book's screens: pieces into the bill, and one label into a box of a window (longer, shorter, outside shops)."""
import asyncio, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
src = open(os.path.join(ROOT, "tests", "phone_sale_test.py"), encoding="utf-8").read()
exec(compile(src[:src.index("async def main():")], "phone_sale_head", "exec"), dict(globals(), __file__=os.path.join(ROOT, "tests", "phone_sale_test.py")) if 0 else globals())
import book
assert api.shift_close(ops.current_shift(s, o)["expected_now"], "", "123456")["ok"]; go(2)
assert api.book_do("golive", {"price": 300000, "buy": 290000, "usd": 1600, "sar": 420, "open": {"safe:YER": 1e7, "cuts:g21": 20}})["ok"]; assert api.shift_open({"YER": 0})["ok"]; go(4)


async def main2():
    async with async_playwright() as p:
        d = tempfile.mkdtemp(); cb = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + film([P_[0], P_[1], P_[0]], d + "/v")])
        c = await cb.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True, permissions=["camera", "microphone"]); g = await c.new_page(); g.errs = []; g.on("pageerror", lambda e: g.errs.append(str(e)))
        await g.goto(URL + "/cashier"); await g.fill("#u", "sami"); await g.fill("#p", "123456"); await g.click("#f button"); await g.wait_for_timeout(700)
        w = (await asyncio.to_thread(api.desk_state))["data"]["live"]["wait"]; await asyncio.to_thread(api.desk_do, "dev_ok", {"id": w[-1]["id"]}); await g.wait_for_timeout(3300); await g.click("#v .bt.xl"); await g.wait_for_selector("#sK"); await g.click("#sK")
        for _ in range(100):
            await g.wait_for_timeout(100)
            if await g.evaluate("BK.count()") >= 2: break
        check("1 the camera puts pieces in the bill, each once", await g.evaluate("BK.count()") == 2); await g.click("#ce"); await g.wait_for_timeout(300)
        await g.click("#n [data-t=more]"); await g.click("[data-m=size]"); await g.click("#zS"); await g.click("[data-cam]")
        for _ in range(100):
            await g.wait_for_timeout(100)
            if await g.locator("#kG").count(): break
        t = await g.inner_text(".bk-ov"); check("2 in a window: one label, the camera closes by itself and the piece opens", "تقصير" in t and await g.locator("#cam").count() == 0 and (P_[0] in t or P_[1] in t), t); check("3 no error", not g.errs, g.errs)
        print("SUMMARY %d / %d" % (OK, N)); sys.stdout.flush(); os._exit(0 if OK == N else 1)
asyncio.run(main2())
