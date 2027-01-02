# -*- coding: utf-8 -*-
"""The screens are drawn by Microsoft's WebView2. Some Windows 10 computers don't have it; the window then opens with the old Internet Explorer, which
can't run our screens: no names to sign in with, and dead buttons (29 Dec 2026, a ThinkPad T15). So it is looked for before the window opens, and
installed from the small Microsoft installer that came with ours. Whoever sits there gets one clear message, never a broken screen."""
import os
import subprocess
import sys

PAGE = "https://developer.microsoft.com/microsoft-edge/webview2"
TITLE = "جمال المشرقي للذهب والمجوهرات"
ASK = ("هذا الجهاز ينقصه مكوّن من مايكروسوفت يرسم شاشات البرنامج (WebView2).\n\n"
       "تأكد أن الإنترنت يعمل، واضغط «موافق» لكي يُركَّب. يأخذ بضع دقائق، وبعدها يفتح البرنامج تلقائياً.")
FAILED = ("لم يُركَّب المكوّن. غالباً الإنترنت مقطوع أو ضعيف.\n\nتأكد من الإنترنت وافتح البرنامج مرة أخرى.\n"
          "أو ركّبه من صفحة مايكروسوفت: اضغط «موافق» وتُفتح لك.")
OLD = "ويندوز في هذا الجهاز قديم ولا يستطيع أن يفتح شاشات البرنامج.\n\nشغّل تحديثات ويندوز، وأعد تشغيل الجهاز، وافتح البرنامج."


def _good():
    """Asks the window library itself, so the two never disagree. Anything unexpected: go on as always."""
    try:
        from webview.platforms import winforms
        return bool(winforms.is_chromium)
    except Exception:
        return True


def _there():
    import winreg
    k = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, p in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + k), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + k), (winreg.HKEY_CURRENT_USER, "SOFTWARE\\" + k)):
        try:
            with winreg.OpenKey(root, p) as h:
                if str(winreg.QueryValueEx(h, "pv")[0]) not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def _say(text, cancel=True):
    import ctypes
    # OK/Cancel, information, right to left, in front of everything
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, (1 if cancel else 0) | 0x40 | 0x80000 | 0x100000 | 0x50000) == 1


def _setup():
    p = os.path.join(os.path.dirname(sys.executable), "webview2setup.exe")
    return p if os.path.isfile(p) else ""


def _not_a_crash():
    """The launcher counts starts that end early and would take a good release back: this is not one."""
    try:
        import pos_update
        st = pos_update._state()
        if st.get("trial"):
            st["trial"]["boots"] = 0
            pos_update._save_state(st)
    except Exception:
        pass


def ready():
    """True: open the window. False: this start ends here (a message was shown, or the program was started again)."""
    if os.name != "nt" or _good():
        return True
    _not_a_crash()
    if _there():                                 # it is here and still not usable: Windows itself is too old
        _say(OLD, False)
        return False
    if _setup():
        if not _say(ASK):
            return False
        try:
            subprocess.run([_setup(), "/install"], timeout=3600)      # its own window shows how far it is
        except Exception as e:
            print("webview2:", repr(e), flush=True)
        if _there():
            args = [sys.executable] + ([] if getattr(sys, "frozen", False) else sys.argv)
            subprocess.Popen(args, close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            return False
    if _say(FAILED):
        import webbrowser
        webbrowser.open(PAGE)
    return False
