#!/usr/bin/env python3
"""Opens screens that Chihuahua changes in an emulator, checks them and takes pictures.

Runs inside the emulator step of smoke-screens.yml. Like notify_test.py it needs no Telegram account
and has no contact with Telegram: mock_telegram.py plays Telegram, with two made-up accounts and
three made-up bots. For now: the list behind a bot's Menu button.

On GitHub's machines the emulator itself dies soon after a chat is opened, with Telegram's own menu
too: from Android 12 on the app blurs what is behind its panels. So this runs on Android 11, and each
PART in an emulator of its own.
Results: screens-result/screens-test.txt, with screenshots.
"""
import os
import re
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), "smoke"]
os.environ["NOTIFY_SLOT"] = "1"                 # account 0 is on the screen
import notify_test as n                                                                 # noqa: E402
from notify_test import adb, c, check, note, open_app, sh, shot, tap                    # noqa: E402
from mock_telegram import blob, u32, u64, vector                                        # noqa: E402

OUT = n.OUT = c.OUT = "screens-result"
PART = os.environ.get("PART", "many")
ROWS = 7                                        # commands to be seen when the menu opens
BOTS = {
    6000000001: ("Many commands", [
        ("start", "Now · every command · the help"), ("closest", "Closest to the limit right now"),
        ("screen", "The computer's screen now · a picture"), ("rooms", "All rooms now · /rooms 2 = room 2"),
        ("gardens", "All garden views now · /gardens 5 = garden 5 only"), ("today", "What happened today"),
        ("week", "The last seven days in numbers"), ("quiet", "No messages until tomorrow"),
        ("status", "How everything is doing"), ("limits", "Show or change the limits"),
        ("export", "A file with everything so far"), ("help", "What all of this means")]),
    6000000002: ("Few commands", [("start", "Start here"), ("today", "What happened today"), ("help", "What all of this means")]),
    6000000003: ("Long lines", [(f"command{i}", f"Number {i}, with so much to say about what it does that it takes two lines") for i in range(1, 10)]),
}


class Server(n.Server):
    """The stand-in, with bots."""

    @staticmethod
    def user(uid, name, phone="", me=False, access_hash=None):
        if uid not in BOTS:
            return n.MockTelegram.user(uid, name, phone, me, access_hash)
        return u32(0xB1B8CC83) + u32(1 | 2 | 1 << 14) + u32(0) + u64(uid) + u64(uid * 7 + 1) + blob(name) + u32(1)

    def more(self, a, session, what, r):
        if what == 0xB60F5918:                                          # users.getFullUser
            if r.u32() == 0xF21158C6:
                uid = r.u64()
                if uid in BOTS:
                    return self.full(uid)
            return None
        if what == 0x4423E6C5:                                          # messages.getHistory
            uid = r.u64() if r.u32() == 0xDDE8A54C else 0
            r.u64()
            before = r.i32()
            found = [m for m in reversed(a.messages) if m[2][0] == uid and (before == 0 or 1000 + m[0] < before)]
            return u32(0x1D73E7EA) + vector([m[1] for m in found]) + vector([]) + vector([]) + vector([self.user(uid, BOTS[uid][0])] if uid in BOTS else [])
        return super().more(a, session, what, r)

    def full(self, uid):
        name, commands = BOTS[uid]
        info = (u32(0x4D8A0299) + u32(1 | 4 | 8) + u64(uid)
                + vector([u32(0x9852D6D2) + u32(0) + blob(command) + blob(words) for command, words in commands]) + u32(0x4258C205))
        return (u32(0x3B6D152E) + u32(0x06CBE645) + u32(8) + u32(0) + u64(uid) + u32(0xF47741F7) + u32(0) + u32(0x99622C0C) + u32(0)
                + info + u32(0) + vector([]) + vector([self.user(uid, name)]))


def nodes():
    """Everything on the screen: text, left, top, right, bottom."""
    for _ in range(3):
        sh("rm -f /sdcard/ui.xml; uiautomator dump /sdcard/ui.xml", timeout=60)
        xml = sh("cat /sdcard/ui.xml")
        if "<hierarchy" in xml:
            found = []
            for m in re.finditer(r"<node ([^>]*?)/?>", xml):
                a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
                b = [int(v) for v in re.findall(r"-?\d+", a.get("bounds", ""))]
                if len(b) == 4:
                    found.append((a.get("text") or a.get("content-desc") or "", *b))
            return found
        time.sleep(2)
    return []


def rows(commands):
    """The menu's commands that can be seen: name, top, bottom."""
    names = {"/" + name for name, _ in commands}
    return [(t, top, bottom) for t, _, top, _, bottom in nodes() if t in names and bottom > top]


def open_chat(uid):
    """By link: the cells of the chat list do not tell uiautomator what is in them."""
    sh(f"am start -W -a android.intent.action.VIEW -d 'tg://openmessage?user_id={uid}' {n.PKG}", timeout=60)
    time.sleep(6)


def menu(uid, picture):
    name, commands = BOTS[uid]
    open_chat(uid)
    if not tap("Bot menu"):
        shot(picture)
        return check(False, f"{name}: there is a Menu button", "on the screen: " + " | ".join(t for t, *_ in nodes() if t)[:400])
    time.sleep(2)
    shot(picture)
    seen = rows(commands)
    height = max([b - t for _, t, b in seen] or [0])
    whole = [r for r in seen if r[2] - r[1] >= height - 2]
    want = min(ROWS, len(commands))
    pitch = [b[1] - a[1] for a, b in zip(whole, whole[1:])]
    check(len(whole) == want, f"{name}: {want} of its {len(commands)} commands can be seen at once",
          f"{len(whole)}: " + " ".join(f"{t}@{top}-{bottom}" for t, top, bottom in seen) + f"; distance {pitch}")
    return True


def close():
    for _ in range(4):
        sh("input keyevent KEYCODE_BACK")
        time.sleep(1.2)
        if any("Search Chats" in t for t, *_ in nodes()):
            return
    open_app()
    time.sleep(3)


def alive():
    return adb("get-state", timeout=20).strip() == "device"


def main():
    n.Server = Server
    tg = n.Telegram()
    n.prepare(tg)
    # Without blur and glass effects, and in fewer pixels: less for the emulator to draw.
    n.set_pref("mainconfig", "int", "lite_mode6", 0)
    account = tg.server.accounts[0]
    # A phone 360 dp wide, as his is.
    sh("wm size 720x1600; wm density 320; settings put secure show_ime_with_hard_keyboard 1")
    open_app()
    time.sleep(20)
    for uid, (name, _) in BOTS.items():
        for words in ("Hello, I am made up.", "So is this one.", "Tap Menu to see what I can do."):
            tg.on_loop(lambda: tg.server.message(account, words, (uid, name)))
            time.sleep(0.5)
    time.sleep(8)
    many = 6000000001
    if PART == "many":
        menu(many, "menu")
        first = rows(BOTS[many][1])
        tap("Bot menu")                                                 # closes it
        tap("Bot menu")                                                 # and opens it once more
        shot("menu-second-time")
        second = rows(BOTS[many][1])
        check(first == second and second, "opened a second time it looks the same", " ".join(f"{t}@{top}-{bottom}" for t, top, bottom in second))
    elif PART == "others":
        menu(6000000002, "menu-few")
        close()
        menu(6000000003, "menu-long-lines")
    elif PART == "keyboard":
        open_chat(many)
        field = next((x for x in nodes() if x[0] == "Message"), None)
        if check(field is not None, "there is a field to write in", "" if field else " | ".join(t for t, *_ in nodes() if t)[:400]):
            sh(f"input tap {(field[1] + field[3]) // 2} {(field[2] + field[4]) // 2}")
            time.sleep(3)
            shot("keyboard")
            tap("Bot menu")
            shot("keyboard-menu")
            seen = rows(BOTS[many][1])
            check(len(seen) >= 4, "with the keyboard open the menu opens too", " ".join(f"{t}@{top}-{bottom}" for t, top, bottom in seen))
    elif PART == "scroll":
        open_chat(many)
        tap("Bot menu")
        sh("input swipe 360 1250 360 850 500", timeout=60)
        time.sleep(2)
        shot("scrolled")
        seen = rows(BOTS[many][1])
        check(any(t == "/help" for t, *_ in seen), "the last command is there after scrolling", " ".join(f"{t}@{top}-{bottom}" for t, top, bottom in seen))
        sh("input swipe 360 700 360 1300 500", timeout=60)              # and back
        time.sleep(2)
        shot("scrolled-back")
        note("INFO", "scrolled back", " ".join(f"{t}@{top}-{bottom}" for t, top, bottom in rows(BOTS[many][1])))
    if check(alive(), "the emulator survived"):
        c.no_crash("at the end")
    note("INFO", "calls the stand-in did not know", ", ".join(f"{k:#x} {v}x" for k, v in sorted(tg.server.unknown.items(), key=lambda x: -x[1])[:15]))


if __name__ == "__main__":
    import shutil
    shutil.rmtree(OUT, ignore_errors=True)
    try:
        main()
    except Exception:
        import traceback
        note("FAIL", "the test itself broke off", traceback.format_exc()[-1500:].replace("\n", " / "))
    note("INFO", "result", "all checks passed" if not c.failures else f"{c.failures} failed")
    failed = c.failures
    if alive():
        try:
            c.app_log()
            c.save_log("system-log")
        except Exception as e:
            note("INFO", "logs", str(e))
    os.replace(f"{OUT}/cache-test.txt", f"{OUT}/screens-test.txt")
    sys.exit(1 if failed else 0)
