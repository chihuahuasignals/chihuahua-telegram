#!/usr/bin/env python3
"""Does a message really become a notification while the app is in the background, and how fast?

Runs inside the emulator step of smoke-notify.yml, with no Telegram account and no contact with
Telegram at all: mock_telegram.py on this machine plays Telegram, a copy of the app is made to trust
its key, and the phone's firewall lets the app talk to nothing else. The app gets two made-up
accounts; the one that notifies is in slot NOTIFY_SLOT and the other one, which is on the screen, is
silent. "Friend 1" then writes to the notifying one while the app is

  just left / left long ago / on a sleeping phone / without network for a while / not told by
  Telegram that there is news / killed by Android / updated / not opened since the phone restarted,

and the test measures how long the phone takes to show each message. At the end it switches
notifications off in different places and checks that opening the app says so and puts it right.
Results: notify-result/notify-test.txt, with screenshots.
"""
import asyncio
import base64
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), "smoke"]
os.environ["AUTO_JOIN"] = ""
import cache_test as c                                                                  # noqa: E402
from cache_test import adb, check, home, note, open_app, pid, screen, service, sh, shot, tap  # noqa: E402
from mock_telegram import FALSE, TRUE, MockTelegram, blob, tgnet_file, u32, u64, vector  # noqa: E402

PKG, DATA = c.PKG, c.DATA
SLOT = int(os.environ.get("NOTIFY_SLOT", "1"))
OUT = c.OUT = "notify-result"
HOST = "10.0.2.2"                       # this machine, as the emulator sees it
OURS, OTHER = 7000000002, 7000000001    # the account that notifies, and the silent one
results = []


# ---- a copy of the app that trusts the stand-in --------------------------------------------------------

def tool(name):
    folder = os.path.join(os.environ["ANDROID_HOME"], "build-tools")
    best = sorted((d for d in os.listdir(folder) if os.path.exists(f"{folder}/{d}/{name}")), key=lambda d: [int(n) for n in re.findall(r"\d+", d)])[-1]
    return f"{folder}/{best}/{name}"


def patched_copy(source, pem):
    """The app with the server's public key in its network library replaced by ours (same length)."""
    os.makedirs("out-test", exist_ok=True)
    begin, end = b"-----BEGIN RSA PUBLIC KEY-----\nMIIBCgKCAQEA6LszBcC1LGzyr992", b"-----END RSA PUBLIC KEY-----"
    changed = 0
    with zipfile.ZipFile(source) as z, zipfile.ZipFile("out-test/raw.apk", "w") as w:
        new = any(b"ChihuahuaNotifyBlockers" in z.read(i) for i in z.infolist() if i.filename.endswith(".dex"))
        for i in z.infolist():
            if re.fullmatch(r"META-INF/[^/]+\.(RSA|DSA|EC|SF|MF)", i.filename):
                continue
            data = z.read(i)
            if i.filename.endswith(".so") and begin in data:
                at = data.index(begin)
                to = data.index(end, at) + len(end)
                assert to - at == len(pem), "the keys differ in length"
                data = data[:at] + pem + data[to:]
                changed += 1
            info = zipfile.ZipInfo(i.filename, i.date_time)
            info.compress_type, info.external_attr = i.compress_type, i.external_attr
            w.writestr(info, data)
    assert changed, "Telegram's key was not found in the app"
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)
    run(tool("zipalign"), "-f", "-p", "4", "out-test/raw.apk", "out-test/app.apk")
    if not os.path.exists("out-test/test.jks"):
        run("keytool", "-genkeypair", "-keystore", "out-test/test.jks", "-storepass", "testtest", "-keypass", "testtest", "-alias", "t",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "100", "-dname", "CN=Test")
    run(tool("apksigner"), "sign", "--ks", "out-test/test.jks", "--ks-pass", "pass:testtest", "out-test/app.apk")
    return "out-test/app.apk", new


# ---- Telegram ------------------------------------------------------------------------------------------

NOTHING_NEW = {                         # "not modified", or an empty list. Refused, the app asks again every second,
    0x64780B14: u32(0xC6DC0C66) + u32(0),       # which keeps it busier in the background than it is with Telegram
    0x0ECF6736: u32(0xC6DC0C66) + u32(0),       # featured stickers and emoji
    0x61E3F854: u32(0x7CDE641D),                # help.getAppConfig
    0xE2750328: u32(0x481EADFA),                # account.getDefaultProfilePhotoEmojis
    0x7206E458: u32(0xF41EB622),                # account.getThemes
    0xE1902288: u32(0xFBF6E8B1),                # account.getSavedRingtones
    0x39461DB2: u32(0xB06FDBDF),                # recent and top reactions
    0xBB8125BA: u32(0xB06FDBDF),
    0xDA80F42F: u32(0x2BA1F5CE),                # colours for names and profiles
    0xABCFA9FD: u32(0x2BA1F5CE),
    0x5DD69E12: u32(0xB74BA9D2),                # contacts.getContacts
    0xEFD48C89: u32(0x2AD93719) + u32(0) + vector([]),      # messages.getDialogFilters
}


class Server(MockTelegram):
    """The stand-in, with the few more answers the whole app wants to hear."""

    def more(self, a, session, what, r):
        if what in (0xA0F4CB4F, 0xD6B94DF2):                            # messages.getDialogs, getPinnedDialogs
            empty = vector([]) * 4
            return u32(0x15BA6C40) + empty if what == 0xA0F4CB4F else u32(0x3371C354) + empty + self.state(a)
        if what == 0x6628562C:                                          # account.updateStatus
            return u32(TRUE)
        if what == 0x12B3AD31:                                          # account.getNotifySettings
            return u32(0x99622C0C) + u32(0)
        if what == 0x84BE5B93:                                          # account.updateNotifySettings
            return u32(TRUE)
        if what == 0xC8A0EC74:                                          # messages.getStickerSet: one without stickers
            return u32(0x6E153F16) + u32(0x2DD14EDC) + u32(0) + u64(1) + u64(1) + blob("None") + blob("none") + u32(0) + u32(0) + vector([]) * 3
        return NOTHING_NEW.get(what)


class Telegram:
    """Runs the stand-in beside the test."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.server = self.on_loop(lambda: Server(speed=1))
        self.server.address = HOST

    def on_loop(self, f):
        async def wrapped():
            return f()
        return asyncio.run_coroutine_threadsafe(wrapped(), self.loop).result(60)

    def start(self):
        return asyncio.run_coroutine_threadsafe(self.server.start("0.0.0.0", self.server.port), self.loop).result(60)

    def message(self, account, words):
        return self.on_loop(lambda: self.server.message(account, words))


# ---- the two accounts, written into the app -------------------------------------------------------------

def name_of(slot, first, other):
    return first if slot == 0 else f"{other}{slot}"


def write_logins(tg, accounts):
    now = int(time.time())
    owner = sh(f"stat -c %u:%g {DATA}/shared_prefs")
    ours = {"cache_defaults_v1": True, "notify_migrated": True, "keep_connected": True}
    files = []
    sh(f"mkdir -p {DATA}/files/account1; chown {owner} {DATA}/files/account1")
    for slot, a in enumerate(accounts):
        me = MockTelegram.user(a.uid, a.name, a.phone, me=True, access_hash=a.access_hash)
        values = {"user": base64.b64encode(me).decode(), "loginTime": now - 86400, "syncContacts": False, "contactsReimported": True,
                  "notificationsSettingsLoaded4": True}
        if slot == 0:
            values["selectedAccount"] = 1 - SLOT
        files.append(c.preferences(name_of(slot, "userconfing", "userconfig"), values))
        files.append(c.preferences(name_of(slot, "Notifications", "Notifications"), {"pushService": True, "pushConnection": slot == SLOT}))
        ours[f"notify_user_{a.uid}"] = slot == SLOT
        for key in ("def_session_", "def_account_", "def_birthday_", "def_invites_"):
            ours[f"{key}{a.uid}"] = True
        folder = f"{DATA}/files" + (f"/account{slot}" if slot else "")
        files.append((f"{folder}/tgnet.dat", tgnet_file(a.key, HOST, tg.server.port)))
        sh(f"rm -f {folder}/tgnet.dat.bak {folder}/dc2conf.dat {folder}/cache4.db*")
    files.append(c.preferences("chihuahua", ours))
    files.append(c.preferences("systemConfig", {"logsEnabled": True}))
    c.push_tree([(path, body, now, owner, 0o660) for path, body in files])
    c.label_like(f"{DATA}/shared_prefs")
    c.label_like(f"{DATA}/files")


def set_pref(name, kind, key, value):
    """Changes one of the app's saved settings while it is not running."""
    path = f"{DATA}/shared_prefs/{name}.xml"
    local = "out-test/pref.xml"
    adb("pull", path, local)
    text = open(local, encoding="utf-8").read()
    text = re.sub(rf'\s*<\w+ name="{re.escape(key)}"[^>]*?/>', "", text)
    text = text.replace("</map>", f'    <{kind} name="{key}" value="{value}" />\n</map>')
    owner = sh(f"stat -c %u:%g {DATA}/shared_prefs")
    c.push_tree([(path, text.encode(), int(time.time()), owner, 0o660)])
    c.label_like(f"{DATA}/shared_prefs")


def pref(name, key):
    m = re.search(rf'name="{re.escape(key)}" value="([^"]*)"', sh(f"cat {DATA}/shared_prefs/{name}.xml"))
    return m.group(1) if m else None


# ---- what the phone shows --------------------------------------------------------------------------------

def shown(words):
    """Whether the phone has a notification of the app with these words in it."""
    out = adb("shell", "dumpsys notification --noredact", timeout=60)
    return any(f"pkg={PKG} " in block[:400] and words in block for block in re.split(r"NotificationRecord\(", out)[1:])


def net_log(lines=8):
    return sh(f"cat {c.OWN}/files/logs/*_net.txt 2>/dev/null | grep -i -E 'account{SLOT}.*(type 8|chihuahua|new session)|push ping|registered for|internal push|pausing' | tail -{lines}")


def expect(tg, account, what, within=20, wait=60, must=True):
    words = f"{what.split(':')[0]} {random.randint(100000, 999999)}"
    way = tg.message(account, words)
    sent = time.time()
    took = None
    while time.time() - sent < wait:
        if shown(words):
            took = round(time.time() - sent, 1)
            break
        time.sleep(1)
    results.append((what.split(":")[0], took))
    how = {"main": "sent down the open main connection", "signal": "signalled", "nothing": "not signalled"}[way]
    ok = took is not None and took <= within
    if must:
        check(ok, what, f"shown after {took} s ({how})" if took is not None else f"NOT shown within {wait} s ({how})")
    else:
        note("INFO", what, f"shown after {took} s ({how})" if took is not None else f"not shown within {wait} s ({how})")
    if not ok:
        note("INFO", "at that moment", f"process {pid() or 'none'}, service {service() or 'none'}, frozen {c.asleep() or '-'}; server: "
             + "; ".join(e[1] for e in tg.server.events[-5:]) + " | app: " + " | ".join(l[6:190] for l in net_log().splitlines()))
    return took


def rows_with(*parts):
    return [t for t, _, _ in screen() if t and any(p.lower() in t.lower() for p in parts)]


def check_page(name):
    """Pictures of Settings > Chihuahua > Notification check, and its rows as text."""
    open_app()
    time.sleep(5)
    found = tap("Settings")
    for label in ("Chihuahua", "Notification check"):
        for _ in range(12):
            if not found or tap(label, tries=1):
                break
            sh("input swipe 540 1700 540 900 300")
            time.sleep(1.5)
    time.sleep(3)
    rows = []
    for part in (1, 2):
        shot(f"{name}-{part}")
        rows += [t for t, _, _ in screen() if t and t not in rows]
        sh("input swipe 540 1900 540 500 250")
        time.sleep(2)
    note("INFO", f"{name}: the page says", " | ".join(rows)[:1900])
    for _ in range(4):
        sh("input keyevent KEYCODE_BACK")
        time.sleep(0.7)
    return rows


# ---- the test --------------------------------------------------------------------------------------------

def prepare(tg):
    app, new = patched_copy(c.APK, tg.server.public_pem().encode())
    note("INFO", PKG, f"Android {sh('getprop ro.build.version.release')}, the {'new' if new else 'previous'} code, the account that notifies is in slot {SLOT}")
    adb("root")
    time.sleep(3)
    adb("wait-for-device")
    sh("settings put global hide_error_dialogs 1; settings put global window_animation_scale 0; settings put global transition_animation_scale 0;"
       " settings put global animator_duration_scale 0; svc power stayon false; settings put system screen_off_timeout 1800000")
    adb("logcat", "-G", "16M")
    adb("uninstall", PKG)
    out = adb("install", "-r", "-g", app, timeout=600)
    if "Success" not in out:
        raise RuntimeError("could not install: " + out[-300:])
    firewall()
    sh(f"dumpsys deviceidle whitelist +{PKG}")              # "Battery unrestricted: yes"
    accounts = [tg.server.add_account(OURS if s == SLOT else OTHER, "Receiver" if s == SLOT else "Silent", f"99966200{s}{s}") for s in range(2)]
    tg.start()
    open_app()                                              # makes the app's folders
    time.sleep(12)
    c.stop_app()
    write_logins(tg, accounts)
    return app, new, accounts[SLOT]


def firewall():
    """The app may talk to the stand-in and to nobody else."""
    uid = c.number(f"stat -c %u {DATA}")
    if uid < 10000:
        return False                                        # too early after a restart
    for table in ("iptables", "ip6tables"):
        sh(f"while {table} -D OUTPUT -m owner --uid-owner {uid} -j REJECT 2>/dev/null; do :; done")
        sh(f"{table} -I OUTPUT -m owner --uid-owner {uid} -j REJECT")
    sh(f"iptables -I OUTPUT -m owner --uid-owner {uid} -d {HOST} -j ACCEPT; iptables -I OUTPUT -m owner --uid-owner {uid} -d 127.0.0.1 -j ACCEPT")
    return "REJECT" in sh("iptables -S OUTPUT")


def background(tg, a, new):
    open_app()
    time.sleep(25)
    names = [t for t, _, _ in screen() if t]
    shot("1-open")
    if not check(not any("Start Messaging" in t for t in names) and a.registrations > 0, "both accounts are logged in, and registered for signals",
                 f"{a.registrations} registrations; on the screen: " + " | ".join(names)[:200]):
        note("INFO", "server", "; ".join(e[1] for e in tg.server.events[-12:]) + f"; unknown calls {[(hex(k), v) for k, v in tg.server.unknown.items()][:12]}")
        note("INFO", "app", net_log(12))
    check(service() == "foreground", "the connection service runs", service() or "none")
    if new:
        check(not rows_with("Notifications are blocked", "come late"), "nothing blocked: the app says nothing on opening")
    c.no_crash("at the start")
    home()
    time.sleep(5)
    expect(tg, a, "Just left: 5 s after leaving the app")
    expect(tg, a, "Second message: right after the first")
    time.sleep(100)
    expect(tg, a, "Left long ago: 2 minutes after leaving")


def asleep(tg, a):
    sh("dumpsys battery unplug; input keyevent KEYCODE_SLEEP")
    time.sleep(5)
    note("INFO", "the phone goes to sleep", sh("dumpsys deviceidle force-idle deep").replace("\n", " ")[-160:])
    time.sleep(60)
    expect(tg, a, "Phone asleep: one minute into deep sleep")
    time.sleep(400)
    note("INFO", "still asleep", "state " + sh("dumpsys deviceidle get deep"))
    expect(tg, a, "Phone asleep long: 8 minutes into deep sleep")
    sh("dumpsys deviceidle unforce; dumpsys battery reset; input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
    time.sleep(5)


def network(tg, a):
    sh("cmd connectivity airplane-mode enable; svc wifi disable; svc data disable")
    time.sleep(40)
    words = f"While offline {random.randint(100000, 999999)}"
    tg.message(a, words)
    sh("cmd connectivity airplane-mode disable; svc wifi enable; svc data enable")
    back = time.time()
    took = None
    while time.time() - back < 240 and took is None:
        time.sleep(1)
        took = round(time.time() - back, 1) if shown(words) else None
    results.append(("While offline", took))
    check(took is not None and took <= 60, "Network back: the message sent in between", f"shown {took} s after switching it on again" if took is not None else "NOT shown within 4 minutes")
    time.sleep(20)
    expect(tg, a, "Network back a while: signalled as before")


def without_signals(tg, a, new):
    """Telegram stops signalling: the 3-minute check has to find the messages, and the app has to
    notice and stay connected."""
    tg.server.signals = False
    for n in range(1, 6):               # two in a row make it stay connected; one found too early does not count
        time.sleep(30)                  # the main connection of the message before has to be closed again
        took = expect(tg, a, f"No signal {n}: found by the 3-minute check", within=200, wait=260)
        until = pref("chihuahua", f"signal_stay_until_{a.uid}")
        if took is None or until:
            break
    if new:
        check(bool(until), "the app noticed that signals are missing and stays connected", f"for {round((int(until) / 1000 - time.time()) / 3600, 1)} hours" if until else "")
    time.sleep(20)
    expect(tg, a, "No signal, noticed: straight down the main connection", wait=240)
    time.sleep(200)
    expect(tg, a, "No signal, later: still at once", wait=240)
    tg.server.signals = True
    c.stop_app()
    for key in ("signal_stay_until_", "signal_missed_"):
        set_pref("chihuahua", "long" if "until" in key else "int", f"{key}{a.uid}", 0)


def not_opened(tg, a, app):
    """The app is started by Android, not by its owner."""
    open_app()
    time.sleep(15)
    home()
    time.sleep(30)
    sh(f"kill -9 {pid()}" if pid() else "true")
    time.sleep(30)
    expect(tg, a, "Killed: 30 s after Android ended the app", within=200, wait=260)
    out = adb("install", "-r", app, timeout=600)
    check("Success" in out, "update installed", out[-100:].strip())
    time.sleep(30)
    expect(tg, a, "Updated: 30 s after an update, app not opened", wait=260)
    time.sleep(60)
    expect(tg, a, "Updated a while ago: app still not opened", wait=260)
    adb("reboot")
    time.sleep(25)
    adb("wait-for-device", timeout=300)
    adb("root")
    time.sleep(3)
    adb("wait-for-device", timeout=300)
    early = c.wait_until(lambda: sh("getprop init.svc.netd") == "running" and firewall(), 120, step=1)
    c.wait_until(lambda: sh("getprop sys.boot_completed") == "1", 300, step=2)
    note("INFO", "firewall up again", f"{early} s after the restart, before the phone was ready" if early is not None else "late")
    firewall()
    took = c.wait_until(lambda: service() == "foreground", 240)
    check(took is not None, "phone restarted: the connection service runs again", f"after {took} s" if took is not None else "")
    time.sleep(30)
    expect(tg, a, "Restarted: phone restarted, app not opened", wait=260)
    time.sleep(60)
    expect(tg, a, "Restarted a while ago: app still not opened", wait=260)


def press(label):
    return tap(label, tries=2) or tap(label.upper(), tries=1)


def prompt(name, *expected):
    """Opens the app and waits for its message; returns whether it says what it should."""
    open_app()
    found = c.wait_until(lambda: rows_with("Notifications are blocked", "Fix it"), 25, step=2)
    time.sleep(1)
    texts = rows_with("Notifications are", *expected)
    shot(name)
    return check(found is not None and all(any(e.lower() in t.lower() for t in texts) for e in expected), f"{name}: the app says so on opening",
                 " | ".join(texts)[:400] or "on the screen: " + " | ".join(t for t, _, _ in screen() if t)[:300])


def switched_off(tg, a):
    ours = name_of(SLOT, "Notifications", "Notifications")
    sh("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
    # 1. private chats off for the account, as Telegram leaves it after their category was switched off on the phone
    open_app()
    time.sleep(8)
    home()
    c.stop_app()
    set_pref(ours, "int", "EnableAll2", 2147483647)
    if prompt("5-private-chats-off", "Private chats are switched off for Receiver"):
        press("Fix it")
        time.sleep(4)
        shot("5-private-chats-fixed")
        check(pref(ours, "EnableAll2") == "0", "Fix it switches private chats on", f"EnableAll2 = {pref(ours, 'EnableAll2')}")
        home()
        time.sleep(8)
        expect(tg, a, "Private chats on again: shown")
    # 2. no account notifies
    c.stop_app()
    set_pref("chihuahua", "boolean", f"notify_user_{a.uid}", "false")
    if prompt("6-no-account", "every account in this app"):
        press("Not now")
        time.sleep(2)
        home()
        time.sleep(3)
        open_app()
        time.sleep(7)
        check(not rows_with("Notifications are blocked"), "Not now: it does not ask again the same day")
    c.stop_app()
    set_pref("chihuahua", "boolean", f"notify_user_{a.uid}", "true")
    # 3. the phone's own switch, the way its settings page leaves it
    sh(f"pm revoke {PKG} android.permission.POST_NOTIFICATIONS; pm set-permission-flags {PKG} android.permission.POST_NOTIFICATIONS user-set user-fixed")
    time.sleep(2)
    c.stop_app()
    set_pref("mainconfig", "long", "askNotificationsAfter", int(time.time() * 1000) + 86400000)     # Telegram's own question had its turn
    if prompt("7-phone-switch-off", "This phone has notifications switched off"):
        press("Fix it")
        time.sleep(5)
        shot("7-phone-settings")
        front = sh("dumpsys activity activities | grep -E 'topResumedActivity|ResumedActivity:' | head -1")
        check("settings" in front.lower(), "Fix it opens the phone's settings for it", front[-120:].strip())
        sh(f"pm set-permission-flags {PKG} android.permission.POST_NOTIFICATIONS user-set; pm grant {PKG} android.permission.POST_NOTIFICATIONS")
        open_app()
        time.sleep(3)
        shot("7-phone-fixed")
        check(not rows_with("Notifications are blocked"), "switched on there: nothing left to say", " | ".join(rows_with("Notifications are")))
        home()
        time.sleep(8)
        expect(tg, a, "Phone's switch on again: shown")
    c.no_crash("with notifications switched off")


def main():
    tg = Telegram()
    app, new, a = prepare(tg)
    background(tg, a, new)
    if new:
        rows = check_page("2-check-page")
        check(any("Nothing on this phone" in r for r in rows) and any("confirmed by Telegram" in r for r in rows), "the check page: nothing blocked, signals confirmed")
        home()
        time.sleep(15)
    asleep(tg, a)
    network(tg, a)
    without_signals(tg, a, new)
    not_opened(tg, a, app)
    c.no_crash("so far")
    if new:
        switched_off(tg, a)
        check_page("8-check-page-end")
    note("INFO", "calls the stand-in did not know", ", ".join(f"{k:#x} {v}x" for k, v in sorted(tg.server.unknown.items(), key=lambda x: -x[1])[:15]))
    note("INFO", "contact with the real Telegram", "none: the phone's firewall refused " + sh("iptables -L OUTPUT -v -n | grep REJECT | awk '{print $1}' | head -1") + " packets")


def finish(tg_events=()):
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/network-log.txt", "w", encoding="utf-8") as f:
        f.write(net_log(3000))
    try:
        c.app_log()
        c.save_log("system-log")
    except Exception as e:
        note("INFO", "logs", str(e))
    if os.path.exists(f"{OUT}/cache-test.txt"):
        os.replace(f"{OUT}/cache-test.txt", f"{OUT}/notify-test.txt")


if __name__ == "__main__":
    shutil.rmtree(OUT, ignore_errors=True)
    try:
        main()
    except Exception:
        import traceback
        note("FAIL", "the test itself broke off", traceback.format_exc()[-1500:].replace("\n", " / "))
    note("INFO", "seconds until shown", "; ".join(f"{w}: {t if t is not None else 'NEVER'}" for w, t in results) or "no message was measured")
    note("INFO", "result", "all checks passed" if not c.failures else f"{c.failures} failed")
    failed = c.failures
    finish()
    sys.exit(1 if failed else 0)
