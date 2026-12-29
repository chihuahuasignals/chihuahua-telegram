#!/usr/bin/env python3
"""Does "no cache" hold on a real Android, with accounts logged in, and does nothing else go with it?

Runs inside the emulator step of smoke-test.yml, after run.sh has installed and started the app.
The phone is taken offline first, and stays offline: the accounts are made up, and Telegram would
log them out. The test then fills the app the way a few busy weeks do (downloaded files, and
thousands of saved group posts per account), and checks that

  1. a minute after the app leaves the screen the files and the old group posts are gone,
  2. logins, private chats, unsent posts, drafts and what was saved to the gallery are not,
  3. an app without notifications is then really asleep: no service, no processor time,
  4. an update cleans up without the app being opened,
  5. leaving the app while it is still joining groups, and quick looks at it, do not crash it,
  6. "Clean up now" in Settings works, and
  7. after a restart of the phone an app without notifications does not start by itself.

Results: smoke/result/cache-test.txt, one line per check, with screenshots beside it.

    cache_test.py                     the test itself
    cache_test.py --selftest DIR      no phone: writes the made-up data into DIR/cache4.db
"""
import base64
import hashlib
import io
import os
import random
import re
import sqlite3
import struct
import subprocess
import sys
import tarfile
import time
from xml.sax.saxutils import escape

PKG = os.environ.get("APP_PACKAGE", "com.chihuahua.messenger").strip()
SILENT = os.environ.get("NOTIFICATIONS", "true").strip().lower() not in ("1", "true", "yes", "on")
JOINS = [n.strip().lstrip("@") for n in os.environ.get("AUTO_JOIN", "").split(",") if n.strip()]
ACCOUNTS = int(os.environ.get("SMOKE_ACCOUNTS", "32" if SILENT else "4"))
APK = next((os.path.join("out", f) for f in (sorted(os.listdir("out")) if os.path.isdir("out") else []) if f.endswith(".apk")), "")
OUT = "smoke/result"
GROUPS = 33
JOB_CLEAN = 38161
NOW = int(time.time())
DATA = f"/data/data/{PKG}"
OWN = f"/data/media/0/Android/data/{PKG}"
PUBLIC = f"/data/media/0/Android/media/{PKG}/Telegram"
MAIN = f"{PKG}/org.telegram.messenger.DefaultIcon"

failures = 0


def note(kind, what, detail=""):
    global failures
    if kind == "FAIL":
        failures += 1
    line = f"{time.strftime('%H:%M:%S')} {kind:4s} {what}" + (f": {detail}" if detail != "" else "")
    print(line, flush=True)
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/cache-test.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def check(ok, what, detail=""):
    note("PASS" if ok else "FAIL", what, detail)
    return ok


# ---- the phone ------------------------------------------------------------------------------------

def adb(*args, timeout=180, data=None):
    try:
        r = subprocess.run(["adb", *args], input=data, capture_output=True, timeout=timeout)
        return (r.stdout + (b"" if r.returncode == 0 else r.stderr)).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        note("INFO", "adb took too long", " ".join(args)[:120])
        return ""


def sh(command, timeout=180):
    return adb("shell", command, timeout=timeout).replace("\r", "").strip()


def number(command):
    m = re.search(r"-?\d+", sh(command))
    return int(m.group()) if m else 0


def pid():
    return sh(f"pidof {PKG}")


def shot(name):
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/{name}.png", "wb") as f:
        try:
            f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)
        except subprocess.TimeoutExpired:
            pass


def open_app():
    out = sh(f"am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {MAIN}", timeout=120)
    m = re.search(r"TotalTime: (\d+)", out)
    return int(m.group(1)) if m else -1


def home():
    sh("input keyevent KEYCODE_HOME")


def on_screen():
    return PKG in sh("dumpsys activity activities | grep -E 'topResumedActivity|ResumedActivity:' | head -2")


def service():
    """The keep-alive service as Android sees it: '' (none), 'started' or 'foreground'."""
    out = sh(f"dumpsys activity services {PKG}")
    m = re.search(r"ServiceRecord\{[^\n]*NotificationsService.*?(?=\n\s*\* ServiceRecord|\Z)", out, re.S)
    if not m:
        return ""
    return "foreground" if "isForeground=true" in m.group() else "started"


def job():
    """The clean-up job's lines in the scheduler, '' if none is planned."""
    out = sh(f"dumpsys jobscheduler {PKG}")
    m = re.search(rf"JOB #u0a\d+/{JOB_CLEAN}:.*?(?=\n\s*JOB #|\n\s*\n|\Z)", out, re.S)
    return m.group() if m else ""


def forget_job():
    sh(f"cmd jobscheduler cancel {PKG} {JOB_CLEAN}")


def stop_app():
    sh(f"am force-stop {PKG}")
    time.sleep(1)


def job_delay():
    m = re.search(r"(?:Run time: earliest|Minimum latency)[=:]\s*\+?([0-9dhms]+)", job())
    if not m:
        return None
    units = dict(d=86400, h=3600, m=60, s=1, ms=0.001)
    return round(sum(int(n) * units[u] for n, u in re.findall(r"(\d+)(ms|d|h|m|s)", m.group(1))))


def exits():
    """Why Android says the app's processes ended, newest first."""
    out = sh(f"dumpsys activity exit-info {PKG}")
    found = []
    for block in re.split(r"ApplicationExitInfo #\d+:", out)[1:]:
        m = re.search(r"reason=(\d+) \(([^)]*)\)", block)
        d = re.search(r"description=([^\n]*)", block)
        t = re.search(r"timestamp=(\S+ \S+)", block)
        if m:
            found.append((int(m.group(1)), m.group(2), (d.group(1) if d else "").strip()[:160], t.group(1) if t else ""))
    return found


last_exit = None


def no_crash(when):
    """A crash or a freeze since the last call, by Android's own record and by the log."""
    global last_exit
    new = []
    for e in exits():
        if e == last_exit:
            break
        new.append(e)
    if new:
        last_exit = new[0]
    bad = [e for e in new if e[0] in (4, 5, 6, 7, 9)]
    ours = [l for l in adb("logcat", "-d", "-v", "threadtime").splitlines()
            if re.search(rf"(Process: |ANR in |Fatal signal.*|>>> ){re.escape(PKG)}(?![\w.])", l)]
    if bad or ours:
        save_log(f"crash-{when.replace(' ', '-')}")
    system_log(when)
    adb("logcat", "-c")
    return check(not bad and not ours, f"no crash or freeze {when}",
                 "; ".join([f"{e[1]}: {e[2]}" for e in bad] + [l[-160:] for l in ours][:4])
                 or ("process ended: " + ", ".join(e[1] for e in new) if new else ""))


def system_log(when):
    """What Android did with the app: why it was started, stopped, and its jobs."""
    lines = [l for l in adb("logcat", "-d", "-v", "threadtime").splitlines()
             if PKG in l and re.search(r" (ActivityManager|JobScheduler|ActivityTaskManager|am_\w+|BroadcastQueue)\s*:", l)]
    with open(f"{OUT}/cache-test-system.txt", "a", encoding="utf-8") as f:
        f.write(f"== {when}\n" + "\n".join(l[:330] for l in lines[-60:]) + "\n")
    return lines


def app_log():
    """The app writes down what it catches: every kind of error once, with where it came from."""
    os.makedirs("applogs", exist_ok=True)
    found = {}
    for f in sh(f"ls {OWN}/files/logs/*.txt").splitlines():
        adb("pull", f, f"applogs/{os.path.basename(f)}", timeout=300)
    for f in sorted(os.listdir("applogs")):
        lines = open(f"applogs/{f}", encoding="utf-8", errors="replace").read().splitlines()
        for i, l in enumerate(lines):
            if re.search(r"(Exception|Error)\b", l) and "\tat " not in l and "Config(" not in l and "Caused by" not in l:
                what = re.sub(r"^[\d\-: .]+", "", l)[:220]
                where = [re.sub(r"^.*\tat ", "", x) for x in lines[i + 1:i + 30] if "\tat " in x and "org.telegram" in x][:4]
                key = re.sub(r"\d+", "#", what) + "|" + (where[0] if where else "")
                n, _, _ = found.get(key, (0, "", ""))
                found[key] = (n + 1, what, " < ".join(where))
    with open(f"{OUT}/cache-test-app-log.txt", "w", encoding="utf-8") as g:
        for n, what, where in sorted(found.values(), reverse=True):
            g.write(f"{n:5d}  {what}\n       {where}\n")
    ours = [(n, what, where) for n, what, where in found.values() if "hihuahua" in where]
    note("INFO", "errors the app caught itself", f"{len(found)} kinds, {len(ours)} with our own code in them"
         + "".join(f"; {n}x {what[:120]} at {where[:160]}" for n, what, where in ours[:4]))


def save_log(name):
    with open(f"{OUT}/{name}.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(l for l in adb("logcat", "-d", "-v", "threadtime").splitlines()
                          if re.search(rf"AndroidRuntime|DEBUG   :|tmessages|ActivityManager.*{re.escape(PKG)}|JobScheduler|{re.escape(PKG)}", l))[-400000:])


# ---- the screen, by what a screen reader would hear --------------------------------------------------

def screen():
    for _ in range(3):
        sh("rm -f /sdcard/ui.xml; uiautomator dump /sdcard/ui.xml", timeout=60)
        xml = sh("cat /sdcard/ui.xml")
        if "<hierarchy" in xml:
            nodes = []
            for m in re.finditer(r"<node ([^>]*?)/?>", xml):
                a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
                b = re.findall(r"\d+", a.get("bounds", ""))
                if len(b) == 4:
                    text = (a.get("text") or a.get("content-desc") or "").replace("&#10;", " ").replace("&amp;", "&")
                    nodes.append((text, (int(b[0]) + int(b[2])) // 2, (int(b[1]) + int(b[3])) // 2))
            return nodes
        time.sleep(2)
    return []


def tap(label, exact=True, tries=3):
    for _ in range(tries):
        for text, x, y in screen():
            if text == label or not exact and label.lower() in text.lower():
                sh(f"input tap {x} {y}")
                time.sleep(2)
                return True
        time.sleep(1)
    return False


# ---- Telegram's own way of writing things down (TLRPC.java, version 12.10.1) ------------------------

def i32(v):
    return struct.pack("<I", v & 0xFFFFFFFF)


def i64(v):
    return struct.pack("<q", v)


def text(s):
    b = s.encode("utf-8")
    b = (bytes([len(b)]) if len(b) < 254 else b"\xfe" + len(b).to_bytes(3, "little")) + b
    return b + b"\0" * (-len(b) % 4)


def tl_user(uid, name, phone="", me=False):
    flags = 1 | 2 | (16 if phone else 0) | (1 << 10 if me else 0)
    return i32(0xB1B8CC83) + i32(flags) + i32(0) + i64(uid) + i64(uid * 7 + 1) + text(name) + (text(phone) if phone else b"")


def tl_group(cid, title):
    return (i32(0xD49F34C6) + i32(1 << 8 | 1 << 13 | 1 << 17) + i32(0) + i64(cid) + i64(cid * 3 + 1) + text(title)
            + i32(0x37C1011C) + i32(NOW - 90 * 86400) + i32(23000))


def tl_message(mid, sender, group, date, words):
    peer = i32(0xA2A5371E) + i64(group) if group else i32(0x59511722) + i64(sender)
    return i32(0x7600B9D3) + i32(1 << 8) + i32(0) + i32(mid) + i32(0x59511722) + i64(sender) + peer + i32(date) + text(words)


def my_id(account):
    return 7000000001 + account


def group_id(g):
    return 1500000001 + g


WORDS = "open now walk in only today new staff call before you come near the station until late thank you see you".split()


def fill(path, account, per_group, seed=0):
    """Puts groups full of posts, a few private chats, an unsent post and a secret chat into the
    database that the app itself created."""
    rnd = random.Random(account * 1000 + seed)
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("BEGIN")
    for t in ("messages_v2", "media_v4", "dialogs", "messages_holes", "chats", "users", "dialog_settings"):
        db.execute(f"DELETE FROM {t}")
    for u in range(5):
        db.execute("INSERT INTO users(uid, name, status, data) VALUES(?,?,?,?)",
                   (5000000001 + u, f"friend {u + 1};;;", 0, tl_user(5000000001 + u, f"Friend {u + 1}")))
    posts = []
    media = []

    def words(least, most):
        return " ".join(rnd.choice(WORDS) for _ in range(rnd.randint(least, most)))

    for g in range(GROUPS):
        gid = group_id(g)
        db.execute("INSERT INTO chats(uid, name, data) VALUES(?,?,?)", (gid, f"test group {g + 1}", tl_group(gid, f"Test group {g + 1}")))
        base = 1000 + rnd.randint(0, 900000)
        for m in range(per_group):
            mid, date = base + m, NOW - (per_group - m) * 60 - g * 5
            last = m == per_group - 1
            blob = tl_message(mid, 5000000001 + rnd.randint(0, 4), gid, date, f"Newest post of group {g + 1}" if last else words(20, 160))
            posts.append((mid, -gid, 2, 0, date, blob, 0, m % 2))
            if m % 2:
                media.append((mid, -gid, date, 0, blob))
        last = base + per_group - 1
        db.execute("INSERT INTO dialogs(did, date, unread_count, last_mid, inbox_max, outbox_max, last_mid_i, unread_count_i, pts, date_i,"
                   " pinned, flags, folder_id, data, unread_reactions, last_mid_group, ttl_period, unread_poll_votes)"
                   " VALUES(?,?,?,?,?,?,?,0,5000,0,0,0,0,NULL,0,NULL,0,0)", (-gid, NOW - 60 - g * 5, 12, last, last - 12, 0, last))
        db.execute("INSERT INTO dialog_settings(did, flags) VALUES(?, 1)", (-gid,))
        db.execute("INSERT INTO messages_holes(uid, start, end) VALUES(?, 0, ?)", (-gid, base))
    for u in range(5):
        uid = 5000000001 + u
        for m in range(40):
            mid, date = 100 + u * 100 + m, NOW - 86400 - (40 - m) * 60
            posts.append((mid, uid, 3, 0, date, tl_message(mid, uid, 0, date, f"Private message {m + 1} of friend {u + 1}. " + words(3, 30)), 0, 0))
        db.execute("INSERT INTO dialogs(did, date, unread_count, last_mid, inbox_max, outbox_max, last_mid_i, unread_count_i, pts, date_i,"
                   " pinned, flags, folder_id, data, unread_reactions, last_mid_group, ttl_period, unread_poll_votes)"
                   " VALUES(?,?,0,?,?,0,?,0,0,0,0,0,0,NULL,0,NULL,0,0)", (uid, NOW - 86400 - 60, 139 + u * 100, 139 + u * 100, 139 + u * 100))
    # a post that failed to send, and a secret chat (their messages have ids below zero)
    posts.append((-210500, -group_id(3), 2, 2, NOW - 3600, tl_message(-210500, my_id(account), group_id(3), NOW - 3600, "Not sent yet"), 1, 0))
    for m in range(20):
        posts.append((-300000 - m, 0x4000000000000000 | 77, 3, 0, NOW - 7200, os.urandom(300), 0, 0))
    db.executemany("INSERT OR REPLACE INTO messages_v2(mid, uid, read_state, send_state, date, data, out, ttl, media, imp, mention, forwards,"
                   " thread_reply_id, is_channel, reply_to_message_id, group_id, reply_to_story_id) VALUES(?,?,?,?,?,?,?,0,?,0,0,0,0,0,0,NULL,0)", posts)
    db.executemany("INSERT OR REPLACE INTO media_v4(mid, uid, date, type, data) VALUES(?,?,?,?,?)", media)
    db.execute("COMMIT")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.close()
    for end in ("-wal", "-shm"):
        if os.path.exists(path + end):
            os.remove(path + end)


def look(path):
    """What matters about one account's database."""
    db = sqlite3.connect(path)
    one = lambda q, *a: db.execute(q, a).fetchone()[0]
    digest = lambda q: hashlib.sha256(repr(db.execute(q).fetchall()).encode()).hexdigest()[:16]
    found = dict(
        posts=one("SELECT COUNT(*) FROM messages_v2 WHERE uid < 0 AND mid > 0"),
        most=one("SELECT COALESCE(MAX(n), 0) FROM (SELECT COUNT(*) n FROM messages_v2 WHERE uid < 0 AND mid > 0 GROUP BY uid)"),
        kept=digest("SELECT mid, uid, data FROM messages_v2 WHERE uid > 0 OR mid < 0 ORDER BY uid, mid"),
        kept_rows=one("SELECT COUNT(*) FROM messages_v2 WHERE uid > 0 OR mid < 0"),
        newest=digest("SELECT d.did, m.mid, m.data FROM dialogs d LEFT JOIN messages_v2 m ON m.mid = d.last_mid AND m.uid = d.did WHERE d.did < 0 ORDER BY d.did"),
        chats=one("SELECT COUNT(*) FROM dialogs"),
        no_gap=one("SELECT COUNT(*) FROM dialogs d WHERE d.did < 0 AND NOT EXISTS (SELECT 1 FROM messages_holes h WHERE h.uid = d.did AND h.start <= 1 AND h.end >= d.last_mid - 1)"),
        sound=one("PRAGMA integrity_check"),
        size=os.path.getsize(path))
    db.close()
    return found


# ---- moving things on and off the phone --------------------------------------------------------------

def push_tree(files):
    """files: (absolute path on the phone, bytes or size, seconds since 1970, owner "uid:gid", mode)."""
    pack = io.BytesIO()
    with tarfile.open(fileobj=pack, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path, body, when, owner, mode in files:
            info = tarfile.TarInfo(path.lstrip("/"))
            info.uid, info.gid = (int(n) for n in owner.split(":"))
            info.mode, info.mtime = mode, when
            if body is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                body = body if isinstance(body, bytes) else b"\x5a" * body
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
    with open("/tmp/push.tar", "wb") as f:
        f.write(pack.getvalue())
    adb("push", "/tmp/push.tar", "/data/local/tmp/push.tar", timeout=600)
    out = sh("cd / && tar -xpf /data/local/tmp/push.tar; rm /data/local/tmp/push.tar", timeout=600)
    if out:
        note("INFO", "unpacking on the phone said", out[:300])


def label_like(folder, *more):
    """New files get the security label of the folder they are in; without it the app cannot open them."""
    context = sh(f"stat -c %C '{folder}'")
    if context.startswith("u:"):
        for path in (folder, *more):
            sh(f"chcon -R {context} '{path}'")


def database(account):
    return f"{DATA}/files/" + (f"account{account}/" if account else "") + "cache4.db"


def pull_databases(folder, accounts):
    os.makedirs(folder, exist_ok=True)
    for a in accounts:
        for end in ("", "-wal"):
            local = f"{folder}/{a}.db{end}"
            if os.path.exists(local):
                os.remove(local)
            if sh(f"[ -f {database(a)}{end} ] && echo yes") == "yes":
                adb("pull", database(a) + end, local, timeout=300)


def push_databases(folder, accounts):
    owner = sh(f"stat -c %u:%g {DATA}/files")
    push_tree([(database(a), open(f"{folder}/{a}.db", "rb").read(), NOW, owner, 0o600) for a in accounts])
    for a in accounts:
        sh(f"rm -f {database(a)}-wal {database(a)}-shm")
    label_like(f"{DATA}/files")


def preferences(name, values):
    lines = ["<?xml version='1.0' encoding='utf-8' standalone='yes' ?>", "<map>"]
    for key, value in values.items():
        if isinstance(value, bool):
            lines.append(f'    <boolean name="{key}" value="{str(value).lower()}" />')
        elif isinstance(value, int):
            lines.append(f'    <{"int" if -2**31 <= value < 2**31 else "long"} name="{key}" value="{value}" />')
        else:
            lines.append(f'    <string name="{key}">{escape(value)}</string>')
    return f"{DATA}/shared_prefs/{name}.xml", ("\n".join(lines) + "\n</map>\n").encode()


def login_files(joined=True):
    """The settings files of accounts that are logged in, as the version before this one left them."""
    day = NOW - 86400
    files = []
    for a in range(ACCOUNTS):
        me = base64.b64encode(tl_user(my_id(a), f"Account {a + 1}", f"1555010{a:04d}", me=True)).decode()
        values = {"user": me, "registeredForPush": False, "lastSendMessageId": -210000, "loginTime": day - 30 * 86400,
                  "6migrateOffsetId": -1, "hasValidDialogLoadIds": True, "2dialogsLoadOffsetId": 2147483647,
                  "2dialogsLoadOffsetDate": 0, "unreadDialogsLoaded": True, "draftsLoaded": True, "filtersLoaded": True,
                  "contactsReimported": True, "syncContacts": False, "notificationsSettingsLoaded4": True}
        if a == 0:
            values["selectedAccount"] = 0
        files.append(preferences(f"userconfig{a}" if a else "userconfing", values))
        files.append(preferences(f"Notifications{a}" if a else "Notifications", {"pushService": True, "pushConnection": True}))
    ours = {"cache_defaults_v1": True, "notify_migrated": True, "keep_connected": True}
    for a in range(ACCOUNTS):
        ours[f"notify_user_{my_id(a)}"] = a == 0
        for key in ("def_session_", "def_account_", "def_birthday_", "def_invites_"):
            ours[f"{key}{my_id(a)}"] = True
        for n, name in enumerate(JOINS):
            if joined or a > 0 or n < len(JOINS) - 1:
                ours[f"joined_{my_id(a)}_{name}"] = True
    files.append(preferences("chihuahua", ours))
    files.append(preferences("systemConfig", {"logsEnabled": True}))
    return files


def set_logins(joined=True):
    owner = sh(f"stat -c %u:%g {DATA}/shared_prefs")
    push_tree([(path, body, NOW, owner, 0o660) for path, body in login_files(joined)])
    label_like(f"{DATA}/shared_prefs")


def logged_in():
    """How many accounts still have their login in the app's settings."""
    out = sh(f"grep -l 'name=\"user\"' {DATA}/shared_prefs/userconf*.xml | wc -l")
    return int(out or 0)


OLD, HOUR, FRESH = 2 * 86400, 3600, 5
GO, STAY = [], []


def plant():
    """Downloads of the last days, and next to them what must survive."""
    del GO[:], STAY[:]
    now = number("date +%s")
    own = sh(f"stat -c %u:%g {OWN}/cache")
    inside = sh(f"stat -c %u:%g {DATA}/cache")
    media = sh(f"stat -c %u:%g '{PUBLIC}'")
    tg = f"{OWN}/files/Telegram"
    files = []

    def put(where, path, size, age, owner):
        files.append((path, size, now - age, owner, 0o660))
        if where is not None:
            where.append(path)

    def folder(path, owner):
        files.append((path, None, now - OLD, owner, 0o2770 if owner == own else 0o771))

    for n in range(300):
        put(GO, f"{OWN}/cache/-5123456789012{n:06d}_{(121, 109, 120)[n % 3]}.jpg", 60000 + n * 100, OLD, own)
    put(GO, f"{OWN}/cache/5_123456789012345678.webp", 40000, HOUR, own)
    put(GO, f"{OWN}/cache/2_987654321098765432.temp", 3000000, OLD, own)
    put(GO, f"{OWN}/cache/-210077_temp.jpg", 500000, OLD, own)
    for n in range(20):
        put(GO, f"{tg}/Telegram Images/-5223456789012{n:06d}_121.jpg", 400000, OLD, own)
        put(GO, f"{tg}/Telegram Video/4_5323456789012{n:06d}.mp4", 6000000, OLD, own)
        put(GO, f"{tg}/Telegram Audio/2_5423456789012{n:06d}.oga", 150000, OLD, own)
        put(GO, f"{tg}/Telegram Documents/2_5523456789012{n:06d}.pdf", 900000, OLD, own)
        put(GO, f"{tg}/Telegram Stories/1_5623456789012{n:06d}.mp4", 1500000, OLD, own)
    put(GO, f"{tg}/Telegram Files/Price list.pdf", 700000, OLD, own)
    folder(f"{DATA}/cache/WebView", inside)
    put(GO, f"{DATA}/cache/WebView/page_1", 800000, OLD, inside)

    folder(f"{OWN}/cache/drafts", own)
    put(STAY, f"{OWN}/cache/drafts/story.mp4", 700000, OLD, own)
    folder(f"{OWN}/cache/sharing", own)
    put(STAY, f"{OWN}/cache/sharing/photo.jpg", 300000, HOUR, own)
    put(STAY, f"{OWN}/cache/-210123_temp.jpg", 300000, HOUR, own)
    put(STAY, f"{tg}/Telegram Video/4_5999999999999999999.mp4", 2000000, FRESH, own)      # goes in the second round
    put(STAY, f"{PUBLIC}/Telegram Images/IMG_saved.jpg", 300000, OLD, media)
    put(STAY, f"{PUBLIC}/Telegram Video/VID_saved.mp4", 900000, OLD, media)
    put(STAY if not SILENT else GO, f"{OWN}/cache/-5723456789012345678_97.jpg", 4000, OLD, own)
    push_tree(files)
    label_like(f"{OWN}/cache", f"{OWN}/files")
    label_like(PUBLIC)
    label_like(f"{DATA}/cache")
    there = missing(GO) + missing(STAY)
    if there:
        note("INFO", "could not put on the phone", ", ".join(there[:5]))
    return sum(f[1] for f in files if f[1])


def database_size(account):
    """With its journal: Android keeps new things there first."""
    return sum(int(n) for n in re.findall(r"^\d+$", sh(f"stat -c %s {database(account)} {database(account)}-wal 2>/dev/null"), re.M))


def asleep():
    """Whether Android has frozen the app's process: '1', '0', or '' when there is none."""
    p = pid().split(" ")[0]
    if not p:
        return ""
    m = re.search(r"frozen (\d)", sh(f"cat /sys/fs/cgroup$(sed -n 's/^0:://p' /proc/{p}/cgroup)/cgroup.events"))
    return m.group(1) if m else "?"


def why_awake():
    """What Android itself says about the app's process and about putting apps to sleep."""
    out = sh("dumpsys activity processes")
    m = re.search(rf"\*APP\* UID \d+ ProcessRecord\{{[^}}]*{re.escape(PKG)}/[^}}]*\}}.*?(?=\n\s*\*(?:APP|PERS)\*|\Z)", out, re.S)
    lines = [l.strip() for l in (m.group() if m else "").splitlines()
             if re.search(r"oom adj|curProcState|cached=|reeze|hasShownUi|curSchedGroup|mConnections|- ConnectionRecord|Services|isolat|curCapability", l)]
    phone = [l.strip() for l in sh("dumpsys activity settings").splitlines() if "freez" in l.lower()]
    also = sh("settings get global cached_apps_freezer"), sh("device_config get activity_manager_native_boot use_freezer")
    return " / ".join(lines)[:700] + " || phone: " + " / ".join(phone)[:120] + f" / global={also[0]} config={also[1]}"


def who_holds():
    """Which of the app's services Android runs and for whom, and the questions to its account entry still open."""
    held, name = [], ""
    for l in sh(f"dumpsys activity services {PKG}").splitlines():
        m = re.search(r"\* ServiceRecord\{\S+ \S+ [^/]+/(\S+)", l)
        if m:
            name = m.group(1).split(".")[-1].rstrip("}")
            held.append(name)
        m = re.search(r"AppBindRecord\{ProcessRecord\{\S+ \d+:([^/}]+)", l) or re.search(r"\* Client AppBindRecord\{[^}]*?(\d+:[^/}]+)", l)
        if m:
            held.append(f"{name} for {m.group(1)}")
    out = sh("dumpsys account")
    open_ones = [l.strip() for l in out[out.find("Active Sessions"):].splitlines()[1:40] if PKG in l] if "Active Sessions" in out else []
    return (", ".join(held) or "no service") + (f"; {len(open_ones)} open questions: " + " | ".join(open_ones[:3])[:500] if open_ones else "; no open questions")


def busiest(seconds=30):
    """Which threads used the processor in the last while: ticks of 10 ms, and how often each was woken."""
    p = pid().split(" ")[0]

    def look_now():
        found = {}
        for l in sh(f"for t in /proc/{p}/task/*; do cat $t/stat; grep voluntary_ctxt $t/status | tr '\\n' ' '; echo; done 2>/dev/null").splitlines():
            m = re.match(r"(\d+) \((.*)\) \S (.*)", l)
            if m:
                tid, rest = m.group(1), m.group(3).split()
                found[tid] = [m.group(2), int(rest[10]) + int(rest[11]), 0]
            elif "voluntary" in l and found:
                found[tid][2] = sum(int(n) for n in re.findall(r"ctxt_switches:\s*(\d+)", l))
        return found

    first = look_now()
    time.sleep(seconds)
    used = {}
    for tid, (name, ticks, wakes) in look_now().items():
        was = first.get(tid, [name, 0, 0])
        name = re.sub(r"[\d_]+$", "#", name)
        n = used.setdefault(name, [0, 0, 0])
        n[0] += 1
        n[1] += ticks - was[1]
        n[2] += wakes - was[2]
    top = sorted(used.items(), key=lambda x: (-x[1][1], -x[1][2]))[:12]
    return f"in {seconds} s: " + ", ".join(f"{name} x{n}: {t} ticks, {w} wake-ups" for name, (n, t, w) in top if t or w)


def loaded_accounts():
    """How many accounts the app has loaded, by the databases its process holds open."""
    p = pid().split(" ")[0]
    if not p:
        return 0
    return len({l.rsplit(" -> ", 1)[-1] for l in sh(f"ls -l /proc/{p}/fd").splitlines() if l.endswith("cache4.db")})


def missing(paths):
    listing = set(sh(f"find {OWN} {DATA}/cache '{PUBLIC}' -type f").splitlines())
    return [p for p in paths if p not in listing]


def left_to_delete():
    return len(GO) - len(missing(GO))


def used():
    return number(f"du -skc {OWN} {DATA} | tail -1 | cut -f1") / 1024


# ---- the test ------------------------------------------------------------------------------------------

def busy(seconds=30):
    """Processor time the app uses in the background, in percent of one core."""
    p = pid().split(" ")[0]
    if not p:
        return None
    ticks = lambda: sum(int(n) for n in (sh(f"cat /proc/{p}/stat").rsplit(")", 1)[-1].split() or ["0"] * 14)[11:13])
    first, t = ticks(), time.time()
    time.sleep(seconds)
    return round((ticks() - first) / (time.time() - t), 1)      # 100 ticks a second = percent


def wait_until(test, seconds, step=5):
    start = time.time()
    while time.time() - start < seconds:
        if test():
            return round(time.time() - start)
        time.sleep(step)
    return None


def check_databases(name, before, accounts, trimmed, small=()):
    pull_databases(name, accounts)
    wrong, posts, size = [], 0, 0
    for a in accounts:
        try:
            now = look(f"{name}/{a}.db")
        except sqlite3.Error as e:
            wrong.append(f"account {a + 1}: {e}")
            continue
        was = before[a]
        posts += now["posts"]
        size += now["size"]
        for key in ("kept", "newest", "chats"):
            if now[key] != was[key]:
                wrong.append(f"account {a + 1}: {key} changed ({now['kept_rows']} of {was['kept_rows']} private rows)")
        if now["sound"] != "ok":
            wrong.append(f"account {a + 1}: {now['sound']}")
        if trimmed and a not in small:
            if now["most"] > 3:
                wrong.append(f"account {a + 1}: {now['most']} posts left in one group")
            if now["no_gap"]:
                wrong.append(f"account {a + 1}: no gap recorded in {now['no_gap']} groups")
        elif now["posts"] != was["posts"]:
            wrong.append(f"account {a + 1}: {was['posts']} posts became {now['posts']}")
    total = sum(before[a]["posts"] for a in accounts)
    check(not wrong, "saved group posts " + ("cleared" if trimmed else "left alone") + ", private chats, unsent posts and newest posts intact",
          "; ".join(wrong[:6]) or f"{total} -> {posts} posts, {sum(before[a]['size'] for a in accounts) / 1e6:.0f} -> {size / 1e6:.1f} MB")


def after_leaving(what, limit=300):
    """From the moment the app leaves the screen: how long until it is clean, and what is left running."""
    total = len(GO)
    took = wait_until(lambda: left_to_delete() == 0, limit)
    check(took is not None, f"{what}: downloaded files gone", f"all {total} after {took} s" if took is not None else f"{left_to_delete()} of {total} still there after {limit} s; job: {job()[:600] or 'none'}")
    lost = missing(STAY)
    check(not lost, f"{what}: drafts, files being shared, gallery" + ("" if SILENT else ", small profile pictures") + " kept", ", ".join(lost))
    check(logged_in() == ACCOUNTS, f"{what}: still logged in", f"{logged_in()} of {ACCOUNTS} accounts")
    return took


def main():
    note("INFO", f"{PKG}, {'no notifications' if SILENT else 'with notifications'}, {ACCOUNTS} accounts",
         "Android " + sh("getprop ro.build.version.release") + ", " + os.path.basename(APK))
    adb("root")
    time.sleep(3)
    adb("wait-for-device")
    if sh("id -u") != "0":
        note("FAIL", "no root on this emulator")
        return
    sh("settings put global hide_error_dialogs 1; svc power stayon true; settings put global window_animation_scale 0;"
       " settings put global transition_animation_scale 0; settings put global animator_duration_scale 0")
    sh("cmd connectivity airplane-mode enable; svc wifi disable; svc data disable")
    uid = number(f"stat -c %u {DATA}")
    sh(f"iptables -I OUTPUT -m owner --uid-owner {uid} -j DROP; ip6tables -I OUTPUT -m owner --uid-owner {uid} -j DROP")
    adb("install", "-r", "-g", APK, timeout=600)
    adb("logcat", "-G", "16M")
    if not SILENT:
        sh(f"dumpsys deviceidle whitelist +{PKG}")      # what he allows on the first start

    # 1. log in, let the app create its databases, fill them
    stop_app()
    set_logins()
    note("INFO", "first start with these accounts", f"{open_app()} ms")
    took = wait_until(lambda: all(database_size(a) > 100000 for a in (ACCOUNTS - 1, ACCOUNTS // 2, 0)), 240)
    check(took is not None, "the app starts with all accounts", f"databases ready after {took} s")
    time.sleep(10)
    no_crash("at the first start")
    home()
    time.sleep(3)
    stop_app()
    accounts = list(range(ACCOUNTS))
    small = {2} if ACCOUNTS > 2 else set()
    pull_databases("db", accounts)
    for a in accounts:
        fill(f"db/{a}.db", a, 1200 if a == 1 else 10 if a in small else 100 if a == 0 else 60)
    before = {a: look(f"db/{a}.db") for a in accounts}
    push_databases("db", accounts)
    planted = plant()
    full = used()
    note("INFO", "filled", f"{planted / 1e6:.0f} MB of files, {sum(b['posts'] for b in before.values())} group posts in {ACCOUNTS} accounts; the app now uses {full:.0f} MB")
    seen_files = set(sh(f"find {DATA}/files {DATA}/shared_prefs -type f").splitlines())

    # 2. open it, look around, leave
    note("INFO", "started again", f"{open_app()} ms")
    time.sleep(20)
    shot("cache-1-before")
    names = [t for t, _, _ in screen() if t]
    note("INFO", "on the screen", " | ".join(names)[:500])
    check(not any("Start Messaging" in t for t in names), "opens logged in")
    if SILENT:
        check(service() == "", "no service while it is open and nothing is under way", service())
    home()
    left = time.time()
    time.sleep(12)
    if SILENT:
        check(service() == "", "no service 12 s after leaving", service())
    else:
        check(service() == "foreground", "the connection service runs in the background", service() or "none")
    note("INFO", "clean-up planned", (f"in {job_delay()} s" if job_delay() is not None else "") + (" (job found)" if job() else " NO JOB"))
    sh("am start -a android.settings.SETTINGS")
    after_leaving("after leaving")
    note("INFO", "seconds since leaving", round(time.time() - left))
    if SILENT:
        wait_until(lambda: number(f"grep -c last_clean {DATA}/shared_prefs/chihuahua.xml") > 0, 300)
        time.sleep(5)
    check_databases("after1", before, accounts, trimmed=SILENT, small=small)
    gone = [f for f in seen_files - set(sh(f"find {DATA}/files {DATA}/shared_prefs -type f").splitlines()) if not f.endswith(("-wal", "-shm", ".tmp", ".bak", "-journal"))]
    check(not gone, "nothing missing from the app's own folder", ", ".join(gone[:8]))
    note("INFO", "the app now uses", f"{used():.0f} MB (was {full:.0f} MB)")
    memory = re.search(r"TOTAL PSS:\s*(\d+)", sh(f"dumpsys meminfo {PKG}"))
    note("INFO", "memory in the background", f"{int(memory.group(1)) // 1024} MB" if memory else "not running")
    if SILENT:
        for other in ("android.intent.action.DIAL", "android.settings.SETTINGS", "android.settings.WIFI_SETTINGS"):
            sh(f"am start -a {other}")                  # the last app before the one in front is not frozen
            time.sleep(4)
        home()
        wait_until(lambda: asleep() != "0", 60)
        rest = busy()
        check(rest is None or rest < 1, "asleep in the background", "not running" if rest is None else f"{rest}% of one core; "
              + {"1": "frozen by Android", "0": "not frozen"}.get(asleep(), "frozen or not: unknown"))
        note("INFO", "who holds it", who_holds())
        if asleep() != "1" and rest is not None:
            note("INFO", "why it is not frozen", why_awake())
            note("INFO", "its busiest threads", busiest())
    else:
        note("INFO", "processor time in the background", f"{busy()}% of one core")
        check(service() == "foreground", "the connection service still runs", service() or "none")
    no_crash("while cleaning up")

    # 3. open again: everything is there
    note("INFO", "opened again", f"{open_app()} ms")
    time.sleep(12)
    shot("cache-2-after")
    names = [t for t, _, _ in screen() if t]
    note("INFO", "on the screen", " | ".join(names)[:500])
    check(logged_in() == ACCOUNTS and not any("Start Messaging" in t for t in names), "opens logged in after the clean-up", f"{logged_in()} accounts")
    if tap("Setup"):
        time.sleep(2)
        shot("cache-2-setup")
        rows = [t for t, _, _ in screen() if t]
        wanted = os.environ.get("PROMO_TITLE", "").strip() or os.environ.get("PROMO_GROUP", "").strip()
        there = [t for t in rows if "massageinsg" in t.lower().replace(" ", "")]
        check(any("Two-Step" in t for t in rows) and bool(there) == bool(wanted), "Setup tab: " + ("the group's row is there" if wanted else "no group's row"),
              ", ".join(there) or "first rows: " + " | ".join(rows[:8])[:260])
        tap("Chats")
    else:
        note("INFO", "the Setup tab was not found", " | ".join(names)[:300])
    no_crash("opening it again")

    # 4. quick looks
    for wait in (1, 2, 4, 8, 1, 3):
        home()
        time.sleep(wait)
        open_app()
        time.sleep(1)
    home()
    time.sleep(12)
    no_crash("after quick looks")
    if SILENT:
        check(service() == "", "no service after quick looks", service())

    # 5. an update, without opening the app
    # The process is killed rather than stopped: Android tells a stopped app nothing, not even this.
    sh(f"kill -9 {pid()}" if pid() else "true")
    forget_job()
    time.sleep(3)
    some = [a for a in accounts if a not in small][:6]
    if SILENT:                                          # the other one is running again by now
        push_databases("db", some)
    plant()
    check(job() == "", "nothing planned before the update", job()[:200])
    out = adb("install", "-r", APK, timeout=600)
    time.sleep(6)
    delay = job_delay()
    check("Success" in out and job() != "", "an update plans a clean-up", f"in {delay} s" if delay is not None else job()[:400] or "no job; " + out[-200:])
    note("INFO", "forced now", sh(f"cmd jobscheduler run -f {PKG} {JOB_CLEAN}"))
    after_leaving("after an update", 240)
    time.sleep(8)
    check_databases("after2", before, some, trimmed=SILENT)
    check(not on_screen(), "the update did not open the app")
    if SILENT:
        check(service() == "", "no service after the update", service())
    else:
        note("INFO", "service after the update", service() or "none")
    no_crash("after an update")

    # 6. an app that was not used for long: does its clean-up after an update still come?
    for bucket in ("rare", "restricted"):
        sh(f"kill -9 {pid()}" if pid() else "true")
        forget_job()
        sh(f"am set-standby-bucket {PKG} {bucket}")
        adb("install", "-r", APK, timeout=600)
        time.sleep(8)
        note("INFO", f"after an update of an app Android calls {bucket}", f"now bucket {sh(f'am get-standby-bucket {PKG}')}; "
             + " / ".join(l.strip() for l in job().splitlines() if re.search(r"onstraints|ucket|Ready|Run time|latency", l))[:900])
    sh(f"am set-standby-bucket {PKG} active")
    forget_job()
    plant()

    # 7. leaving while groups are still being joined
    if SILENT and JOINS:
        stop_app()
        set_logins(joined=False)
        open_app()
        time.sleep(9)
        check(service() == "foreground", "joining groups: the service runs while the app is open", service() or "none")
        home()
        time.sleep(12)
        check(service() == "foreground", "joining groups: goes on after leaving", service() or "none")
        took = wait_until(lambda: service() == "", 330)
        check(took is not None, "joining groups: the service ends when nothing moves any more", f"after {took} s" if took is not None else "still running")
        after_leaving("after joining stopped")
        no_crash("while joining groups")
        stop_app()
        set_logins()

    # 8. Settings: the numbers, and "Clean up now"
    stop_app()
    plant()
    push = [a for a in accounts if a < 3]
    push_databases("db", push)
    open_app()
    time.sleep(10)
    found = tap("Settings")
    for _ in range(14):                                 # the accounts come first, up to 32 of them
        if not found or tap("Chihuahua", tries=1):
            break
        sh("input swipe 540 1800 540 700 250")
        time.sleep(2)
        shot("cache-3-scrolled")
    else:
        found = False
    if found:
        time.sleep(3)
        shot("cache-3-settings")
        if tap("Clean up now", exact=False):
            shot("cache-4-ask")
            asked = tap("Clean up", tries=2) or tap("CLEAN UP", tries=1)
            took = wait_until(lambda: left_to_delete() == 0, 90)
            check(asked and took is not None, "Clean up now deletes the files", f"after {took} s" if took is not None else f"{left_to_delete()} left")
            time.sleep(10)
            shot("cache-5-cleaned")
            check_databases("after3", before, push, trimmed=True, small=small)     # chats with a dozen posts are left
        else:
            note("INFO", "Clean up now was not found on the screen", " | ".join(t for t, _, _ in screen() if t)[:500])
    else:
        shot("cache-3-settings")
        note("INFO", "Settings was not found on the screen", " | ".join(t for t, _, _ in screen() if t)[:500])
    no_crash("in Settings")
    home()
    time.sleep(12)

    # 9. the phone restarts
    app_log()
    forget_job()                                        # it would start the app for a moment
    time.sleep(8)                                       # Android writes its list of jobs down a little later
    adb("reboot")
    time.sleep(20)
    adb("wait-for-device", timeout=300)
    if wait_until(lambda: sh("getprop sys.boot_completed") == "1", 300) is None:
        note("INFO", "the emulator did not come back from its restart; that check is left out")
        return
    adb("root")
    time.sleep(3)
    adb("wait-for-device")
    if SILENT:
        time.sleep(120)
        running = pid()
        why = [l[-200:] for l in system_log("after the restart of the phone") if "Start proc" in l]
        # Android may look in for a moment (its account list, for one); that must not wake the accounts.
        open_now, sleeps = loaded_accounts(), asleep()
        check(open_now <= 1 and service() == "" and sleeps in ("", "1"), "stays asleep after the phone restarts",
              ("not running" if not running else f"started once by Android, {open_now} of {ACCOUNTS} accounts loaded, "
               + {"1": "frozen", "0": f"NOT frozen, {busy(15)}% of one core"}.get(sleeps, "frozen or not: unknown"))
              + "".join("; " + w[w.find(" for ") + 1:] for w in why) + "; held by: " + who_holds())
        adb("pull", f"{OWN}/files/logs", "applogs-restart", timeout=300)
        newest = sorted(f for f in (os.listdir("applogs-restart") if os.path.isdir("applogs-restart") else []) if re.match(r"\d{4}_[\d_\-]+\.txt$", f))[-1:]
        for f in newest:
            words = open(f"applogs-restart/{f}", encoding="utf-8", errors="replace").read().splitlines()
            with open(f"{OUT}/cache-test-restart-log.txt", "w", encoding="utf-8") as g:
                g.write(f"{f}, {len(words)} lines\n" + "\n".join(w[:260] for w in words[:150]))
    else:
        took = wait_until(lambda: service() == "foreground", 240)
        check(took is not None, "listens again after the phone restarts", f"within {took} s" if took is not None else service() or "none")
    note("INFO", "clean-up still planned after the restart", "yes" if job() else "no")


def selftest(folder):
    os.makedirs(folder, exist_ok=True)
    with open(f"{folder}/records.txt", "w") as f:
        for kind, blob in (("user", tl_user(my_id(3), "Account 4", "15550100003", me=True)), ("user", tl_user(5000000001, "Friend 1")),
                           ("chat", tl_group(group_id(0), "Test group 1")), ("message", tl_message(12345, 5000000002, group_id(0), NOW, "x" * 300)),
                           ("message", tl_message(77, 5000000002, 0, NOW, "Private message")), ("message", tl_message(-210500, my_id(0), group_id(3), NOW, "Not sent yet"))):
            f.write(f"{kind} {base64.b64encode(blob).decode()}\n")
    fill(f"{folder}/cache4.db", 0, 100)
    print(look(f"{folder}/cache4.db"))
    for path, body in login_files()[:3] + login_files()[-2:]:
        print(path, len(body), "bytes")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        sys.exit(0)
    try:
        main()
    except Exception as e:
        note("FAIL", "the test itself broke off", f"{type(e).__name__}: {e}")
        import traceback
        with open(f"{OUT}/cache-test.txt", "a", encoding="utf-8") as f:
            f.write(traceback.format_exc())
    note("INFO", "result", "all checks passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
