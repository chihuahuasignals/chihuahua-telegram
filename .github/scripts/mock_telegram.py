#!/usr/bin/env python3
"""A stand-in for Telegram's servers, so the app's notifications can be tested without any account.

It speaks as much MTProto as the app's network code needs: the obfuscated TCP transport, the key
exchange for the daily (temporary) keys, encrypted sessions, pings, and the few API calls that
decide whether a message becomes a notification. The account is made up here, together with its key.
The app only trusts Telegram's public key, so a test build or a patched copy has to trust ours.

How Telegram treats a phone in the background, as far as it matters here:
  * the main session gets every update at once while it is connected; what comes while it is not is
    kept for it (keep_queue) or left for updates.getDifference to find;
  * a second, quiet session that was registered with account.registerDevice(token_type 7) gets
    updatesTooLong when there is news and the main session is not connected (signals).
Both can be switched off, which is what the tests are about.
"""
import asyncio
import gzip
import hashlib
import os
import random
import struct
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PRIME = int("c71caeb9c6b1c9048e6c522f70f13f73980d40238e3e21c14934d037563d930f48198a0aa7c14058229493d22530f4db"
            "fa336f6e0ac925139543aed44cce7c3720fd51f69458705ac68cd4fe6b6b13abdc9746512969328454f18faf8c595f64"
            "2477fe96bb2a941d5bcd1d4ac8cc49880708fa9b378e3c4f3a9060bee67cf9a4a4a695811051907e162753b56b0f6b41"
            "0dba74d8a84b2a14b3144e0ef1284754fd17ed950d5965b4b9dd46582db1178d169c6bc465b0d6ff9ca3928fef5b9ae4"
            "e418fc15e83ebea0f87fa9ff5eed70050ded2849f47bf959d956850ce929851f0d8115f635b105ee2e4e15d04b2454bf"
            "6f4fadf034b10403119cd8e3b92fcc5b", 16)
PQ = bytes.fromhex("17ED48941A08F981")
VECTOR = 0x1CB5C415
TRUE, FALSE = 0x997275B5, 0xBC799737


def u32(v):
    return struct.pack("<I", v & 0xFFFFFFFF)


def u64(v):
    return struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF)


def blob(b):
    b = b.encode("utf-8") if isinstance(b, str) else b
    b = (bytes([len(b)]) if len(b) < 254 else b"\xfe" + len(b).to_bytes(3, "little")) + b
    return b + b"\0" * (-len(b) % 4)


def vector(items):
    return u32(VECTOR) + u32(len(items)) + b"".join(items)


def sha1(*parts):
    return hashlib.sha1(b"".join(parts)).digest()


def sha256(*parts):
    return hashlib.sha256(b"".join(parts)).digest()


def xor(a, b):
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def ige(data, key, iv, encrypt):
    ecb = Cipher(algorithms.AES(key), modes.ECB())
    step = (ecb.encryptor() if encrypt else ecb.decryptor()).update
    last_out, last_in = (iv[:16], iv[16:]) if encrypt else (iv[16:], iv[:16])
    out = []
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        made = xor(step(xor(block, last_out)), last_in)
        out.append(made)
        last_out, last_in = made, block
    return b"".join(out)


class Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def raw(self, n):
        part = self.data[self.pos:self.pos + n]
        if len(part) != n:
            raise ValueError("message ends too early")
        self.pos += n
        return part

    def u32(self):
        return struct.unpack("<I", self.raw(4))[0]

    def i32(self):
        return struct.unpack("<i", self.raw(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.raw(8))[0]

    def blob(self):
        n = self.raw(1)[0]
        head = 1
        if n == 254:
            n, head = int.from_bytes(self.raw(3), "little"), 4
        part = self.raw(n)
        self.raw(-(n + head) % 4)
        return part

    def rest(self):
        return self.data[self.pos:]


class RpcError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


class Key:
    def __init__(self, key, expires=0):
        self.key = key
        self.id = struct.unpack("<Q", sha1(key)[-8:])[0]
        self.expires = expires
        self.account = None


class Session:
    def __init__(self, server, sid, key):
        self.server, self.id, self.key = server, sid, key
        self.link = None
        self.sent = 0
        self.queue = []                 # what came while it was not connected
        self.left_at = 0

    def send(self, body, content=True, answer=False):
        if self.link is None:
            self.queue.append((body, content))
            return
        self.link.send(self, body, content, answer)


class Account:
    def __init__(self, uid, name, phone):
        self.uid, self.name, self.phone = uid, name, phone
        self.key = Key(os.urandom(256))
        self.key.account = self
        self.access_hash = random.getrandbits(62)
        self.pts, self.seq, self.date = 100, 1, int(time.time())
        self.messages = []              # (pts, message bytes, sender)
        self.main = None                # its main session
        self.push = 0                   # id of the session registered for signals
        self.registrations = 0
        self.calls = []                 # (time, what)


class Link:
    """One TCP connection from the app."""

    def __init__(self, server, reader, writer):
        self.server, self.reader, self.writer = server, reader, writer
        self.session = None
        self.deadline = None
        self.state = {}

    async def run(self):
        head = await self.reader.readexactly(64)
        back = head[::-1]
        self.decrypt = Cipher(algorithms.AES(head[8:40]), modes.CTR(head[40:56])).decryptor().update
        self.encrypt = Cipher(algorithms.AES(back[8:40]), modes.CTR(back[40:56])).encryptor().update
        if self.decrypt(head)[56:60] != b"\xef" * 4:
            raise ValueError("not the transport the app speaks")
        while True:
            n = self.decrypt(await self.reader.readexactly(1))[0] & 0x7F
            if n == 0x7F:
                n = int.from_bytes(self.decrypt(await self.reader.readexactly(3)), "little")
            self.frame(self.decrypt(await self.reader.readexactly(n * 4)))

    def write(self, packet):
        n = len(packet) // 4
        head = bytes([n]) if n < 0x7F else b"\x7f" + n.to_bytes(3, "little")
        self.writer.write(self.encrypt(head + packet))

    def close(self):
        if not self.writer.is_closing():
            self.writer.close()

    # ---- the key exchange ------------------------------------------------------------------------

    def plain(self, body):
        self.write(u64(0) + u64(self.server.message_id(1)) + u32(len(body)) + body)

    def exchange(self, r):
        r.u64()
        r.u32()
        what = r.u32()
        s = self.state
        if what == 0xBE7E8EF1 or what == 0x60469778:                    # req_pq_multi
            s["nonce"], s["server"] = r.raw(16), os.urandom(16)
            self.plain(u32(0x05162463) + s["nonce"] + s["server"] + blob(PQ) + vector([u64(self.server.fingerprint)]))
        elif what == 0xD712E4BE:                                        # req_DH_params
            r.raw(32), r.blob(), r.blob(), r.u64()
            inner = Reader(self.server.unpad(r.blob()))
            kind = inner.u32()
            inner.blob(), inner.blob(), inner.blob(), inner.raw(32)
            s["new"] = inner.raw(32)
            inner.i32()
            s["expires"] = time.time() + inner.i32() / self.server.speed if kind in (0x56FDDF88, 0x3C6A84D4) else 0
            s["a"] = int.from_bytes(os.urandom(256), "big")
            g_a = pow(3, s["a"], PRIME).to_bytes(256, "big")
            answer = (u32(0xB5890DBA) + s["nonce"] + s["server"] + u32(3) + blob(PRIME.to_bytes(256, "big")) + blob(g_a) + u32(int(time.time())))
            answer = sha1(answer) + answer
            answer += os.urandom(-len(answer) % 16)
            s["key"], s["iv"] = self.answer_key(s)
            self.plain(u32(0xD0E8075C) + s["nonce"] + s["server"] + blob(ige(answer, s["key"], s["iv"], True)))
        elif what == 0xF5045F1F:                                        # set_client_DH_params
            r.raw(32)
            inner = Reader(ige(r.blob(), s["key"], s["iv"], False)[20:])
            inner.u32(), inner.raw(32), inner.u64()
            made = pow(int.from_bytes(inner.blob(), "big"), s["a"], PRIME).to_bytes(256, "big")
            key = Key(made, s["expires"])
            self.server.keys[key.id] = key
            self.plain(u32(0x3BCBF734) + s["nonce"] + s["server"] + sha1(s["new"], b"\1", sha1(made)[:8])[-16:])
            self.server.log("a new daily key" if key.expires else "a new permanent key")

    @staticmethod
    def answer_key(s):
        a, b, c = sha1(s["new"], s["server"]), sha1(s["server"], s["new"]), sha1(s["new"], s["new"])
        return a + b[:12], b[12:] + c + s["new"][:4]

    # ---- encrypted messages ----------------------------------------------------------------------

    @staticmethod
    def message_key(key, msg_key, x):
        a, b = sha256(msg_key, key[x:x + 36]), sha256(key[40 + x:76 + x], msg_key)
        return a[:8] + b[8:24] + a[24:], b[:8] + a[8:24] + b[24:]

    def frame(self, packet):
        key_id = struct.unpack("<Q", packet[:8])[0]
        if key_id == 0:
            self.exchange(Reader(packet[8:]))
            return
        key = self.server.keys.get(key_id)
        if key is None or key.expires and key.expires < time.time():
            self.server.log("an unknown or expired key: -404")
            self.server.keys.pop(key_id, None)
            if not self.state.get("refused"):
                self.state["refused"] = True
                self.write(struct.pack("<i", -404))
            return
        msg_key = packet[8:24]
        body = packet[24:]
        r = Reader(ige(body[:len(body) // 16 * 16], *self.message_key(key.key, msg_key, 0), False))
        r.u64()
        sid, msg_id = r.u64(), r.u64()
        r.u32()
        length = r.u32()
        session = self.server.sessions.get(sid)
        fresh = session is None
        if fresh:
            session = self.server.sessions[sid] = Session(self.server, sid, key)
        session.key = key
        if session.link is not self:
            if session.link is not None:
                session.link.close()
            session.link = self
        self.session = session
        if fresh:
            session.send(u32(0x9EC20908) + u64(msg_id) + u64(random.getrandbits(64)) + u64(self.server.salt))
        waiting, session.queue = session.queue, []
        self.handle(session, msg_id, r.raw(length))
        for body, content in waiting:
            session.send(body, content)

    def send(self, session, body, content, answer):
        msg_id = self.server.message_id(1 if answer else 3)
        seq = session.sent * 2 + (1 if content else 0)
        session.sent += 1 if content else 0
        plain = u64(self.server.salt) + u64(session.id) + u64(msg_id) + u32(seq) + u32(len(body)) + body
        plain += os.urandom(12 + -(len(plain) + 12) % 16)
        key = session.key.key
        msg_key = sha256(key[96:128], plain)[8:24]
        self.write(u64(session.key.id) + msg_key + ige(plain, *self.message_key(key, msg_key, 8), True))

    def handle(self, session, msg_id, body):
        r = Reader(body)
        what = r.u32()
        if what == 0x73F1F8DC:                                          # msg_container
            for _ in range(r.u32()):
                inner_id = r.u64()
                r.u32()
                self.handle(session, inner_id, r.raw(r.u32()))
        elif what == 0x3072CFA1:                                        # gzip_packed
            self.handle(session, msg_id, gzip.decompress(r.blob()))
        elif what == 0x62D6B459:                                        # msgs_ack
            pass
        elif what in (0x7ABE77EC, 0xF3427B8C):                          # ping, ping_delay_disconnect
            ping_id = r.u64()
            if what == 0xF3427B8C:
                delay = r.i32()
                self.deadline = time.time() + delay / self.server.speed
                self.server.pings.append((time.time(), session.id, delay))
            session.send(u32(0x347773C5) + u64(msg_id) + u64(ping_id), content=False, answer=True)
        elif what == 0xE7512126:                                        # destroy_session
            sid = r.u64()
            self.server.sessions.pop(sid, None)
            session.send(u32(0xE22045FC) + u64(sid), answer=True)
        elif what == 0xB921BD04:                                        # get_future_salts
            now = int(time.time())
            session.send(u32(0xAE500895) + u64(msg_id) + u32(now) + u32(1) + u32(now - 60) + u32(now + 86400) + u64(self.server.salt), answer=True)
        elif what in (0xF35C6D01, 0xDA69FB52, 0x8CC0D131):              # its own answers and questions about messages
            pass
        else:
            r.pos -= 4
            self.call(session, msg_id, r)

    def call(self, session, msg_id, r):
        """An API call, out of its wrappers."""
        while True:
            what = r.u32()
            if what == 0xDA9B0D0D:                                      # invokeWithLayer
                r.u32()
            elif what == 0xC1CD5EA9:                                    # initConnection
                flags = r.u32()
                r.u32()
                for _ in range(6):
                    r.blob()
                if flags & 1:
                    r.u32(), r.blob(), r.u32()
                if flags & 2:
                    self.json(r)
            elif what in (0xBF9459B7,):                                 # invokeWithoutUpdates
                pass
            elif what == 0xCB9F372D:                                    # invokeAfterMsg
                r.u64()
            else:
                break
        try:
            result = self.server.answer(session, what, r)
        except RpcError as e:
            result = u32(0x2144CA19) + u32(e.code) + blob(e.text)
        if result is not None:
            session.send(u32(0xF35C6D01) + u64(msg_id) + result, answer=True)

    def json(self, r):
        what = r.u32()
        if what == 0x99C1D49D:                                          # jsonObject
            r.u32()
            for _ in range(r.u32()):
                r.u32(), r.blob()
                self.json(r)
        elif what == 0xF7444763:                                        # jsonArray
            r.u32()
            for _ in range(r.u32()):
                self.json(r)
        elif what == 0x2BE0DFA4:
            r.raw(8)
        elif what == 0xB71E767A:
            r.blob()
        elif what == 0xC7345E6A:
            r.u32()


class MockTelegram:
    def __init__(self, speed=1, dc=2, echo=False):
        self.speed, self.dc, self.echo = speed, dc, echo                # speed: this many seconds pass in one
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        n = self.private.public_key().public_numbers()
        self.n, self.d = n.n, self.private.private_numbers().d
        self.fingerprint = 0xD09D1D85DE64FD85                           # what the app expects beside its built-in key
        self.salt = random.getrandbits(64)
        self.keys, self.sessions, self.accounts, self.links = {}, {}, [], set()
        self.last_id = 0
        self.pings, self.events, self.unknown = [], [], {}
        self.signals = True                                             # updatesTooLong on the registered session
        self.keep_queue = True                                          # updates wait for a main session that is away
        self.forget_main = False                                        # a main session that leaves is forgotten
        self.address, self.port = "127.0.0.1", 0
        self.started = time.time()

    def public_pem(self):
        return self.private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.PKCS1).decode().strip()

    def log(self, what):
        self.events.append((time.time(), what))
        if self.echo:
            print(f"      server {time.time() - self.started:7.2f}  {what}", flush=True)

    def message_id(self, low):
        made = int(time.time() * 2 ** 32) & ~3
        self.last_id = max(made, self.last_id + 4 & ~3)
        return self.last_id | low

    def unpad(self, data):
        m = pow(int.from_bytes(data, "big"), self.d, self.n).to_bytes(256, "big")
        key = xor(m[:32], sha256(m[32:]))
        plain = ige(m[32:], key, bytes(32), False)
        data, check = plain[:192][::-1], plain[192:]
        if sha256(key, data) != check:
            raise ValueError("the app encrypted for another key")
        return data

    def add_account(self, uid, name, phone):
        account = Account(uid, name, phone)
        self.accounts.append(account)
        self.keys[account.key.id] = account.key
        return account

    async def start(self, host="127.0.0.1", port=0):
        self.listener = await asyncio.start_server(self.connected, host, port)
        self.port = self.listener.sockets[0].getsockname()[1]
        self.watch = asyncio.ensure_future(self.deadlines())
        return self.port

    async def connected(self, reader, writer):
        link = Link(self, reader, writer)
        self.links.add(link)
        try:
            await link.run()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        except ValueError as e:
            self.log(f"a connection that made no sense: {e}")
        finally:
            self.links.discard(link)
            link.close()
            s = link.session
            if s is not None and s.link is link:
                s.link, s.left_at = None, time.time()
                kind = self.kind(s)
                self.log(f"{kind} connection closed")
                if kind == "main" and self.forget_main:
                    self.sessions.pop(s.id, None)

    async def deadlines(self):
        while True:
            await asyncio.sleep(0.05)
            now = time.time()
            for link in list(self.links):
                if link.deadline is not None and link.deadline < now:
                    self.log("no check-in in time: connection closed by the server")
                    link.deadline = None
                    link.close()

    def cut(self):
        """The network goes away: every connection breaks."""
        for link in list(self.links):
            link.writer.transport.abort()

    def kind(self, session):
        for a in self.accounts:
            if a.push == session.id:
                return "signal"
            if a.main is session:
                return "main"
        return "other"

    def account_of(self, session):
        return session.key.account

    # ---- news ------------------------------------------------------------------------------------

    def state(self, a):
        return u32(0xA56C2A3E) + u32(a.pts) + u32(0) + u32(a.date) + u32(a.seq) + u32(0)

    @staticmethod
    def user(uid, name, phone="", me=False, access_hash=None):
        flags = 1 | 2 | (16 if phone else 0) | (1 << 10 if me else 0)
        return u32(0xB1B8CC83) + u32(flags) + u32(0) + u64(uid) + u64(uid * 7 + 1 if access_hash is None else access_hash) + blob(name) + (blob(phone) if phone else b"")

    def message(self, a, words, sender=(5000000001, "Friend 1")):
        """Somebody writes to this account."""
        a.pts += 1
        a.date = int(time.time())
        body = (u32(0x7600B9D3) + u32(0) + u32(0) + u32(1000 + a.pts) + u32(0x59511722) + u64(sender[0]) + u32(a.date) + blob(words))
        a.messages.append((a.pts, body, sender))
        update = (u32(0x74AE4240) + vector([u32(0x1F2B0AFD) + body + u32(a.pts) + u32(1)]) + vector([self.user(*sender)]) + vector([]) + u32(a.date) + u32(0))
        main = a.main if a.main is not None and a.main.id in self.sessions else None
        if main is not None and main.link is not None:
            self.log("news: straight down the main connection")
            main.send(update)
            return "main"
        if main is not None and self.keep_queue:
            main.queue.append((update, True))
        push = self.sessions.get(a.push)
        if self.signals and push is not None and push.link is not None:
            self.log("news: signal sent")
            push.send(u32(0xE317AF7E))
            return "signal"
        self.log("news: no way to say so" if self.signals else "news: signal withheld")
        return "nothing"

    # ---- the API ---------------------------------------------------------------------------------

    def answer(self, session, what, r):
        if what == 0xCDD42A05:                                          # auth.bindTempAuthKey
            owner = self.keys.get(r.u64())
            if owner is None or owner.account is None:
                raise RpcError(400, "ENCRYPTED_MESSAGE_INVALID")
            session.key.account = owner.account
            return u32(TRUE)
        a = self.account_of(session)
        if a is None:
            raise RpcError(401, "AUTH_KEY_PERM_EMPTY")
        name = {0x637EA878: "account.registerDevice", 0xEC86017A: "account.registerDevice", 0x19C2F763: "updates.getDifference",
                0x25939651: "updates.getDifference", 0xEDD4882A: "updates.getState", 0xC4F9186B: "help.getConfig"}.get(what)
        if name in ("updates.getDifference", "updates.getState", "account.registerDevice"):
            a.main = session
        if name:
            a.calls.append((time.time(), name))
        if name == "account.registerDevice":
            if what == 0xEC86017A:
                r.u32()
            kind, token = r.i32(), r.blob().decode()
            if kind != 7:
                raise RpcError(400, "TOKEN_INVALID")
            a.push = int(token)
            a.registrations += 1
            self.log("registered for signals")
            return u32(TRUE)
        if name == "updates.getState":
            return self.state(a)
        if name == "updates.getDifference":
            flags = r.u32()
            pts = r.i32()
            for bit in (2, 1):
                if flags & bit:
                    r.i32()
            missed = [m for m in a.messages if m[0] > pts]
            session.queue = []
            self.log(f"asked for news since {pts}: {len(missed)} messages")
            if not missed:
                return u32(0x5D75A138) + u32(a.date) + u32(a.seq)
            return (u32(0x00F49CA0) + vector([m[1] for m in missed]) + vector([]) + vector([]) + vector([])
                    + vector([self.user(*s) for s in {m[2] for m in missed}]) + self.state(a))
        if name == "help.getConfig":
            return self.config()
        more = self.more(a, session, what, r)
        if more is None:
            self.unknown[what] = self.unknown.get(what, 0) + 1
            raise RpcError(400, "NOT_IN_THIS_TEST")
        return more

    def more(self, a, session, what, r):
        return None

    def config(self):
        now = int(time.time())
        option = u32(0x18B7A10D) + u32(0) + u32(self.dc) + blob(self.address) + u32(self.port)
        numbers = lambda *v: b"".join(u32(n) for n in v)
        return (u32(0xCC1A241E) + u32(0) + u32(now) + u32(now + 3000) + u32(FALSE) + u32(self.dc) + vector([option]) + blob("")
                + numbers(200, 200000, 100, 210000, 5000, 30000, 300000, 30000, 1500, 60000, 2, 172800, 2147483647, 2147483647, 2419200, 200, 604800)
                + numbers(20000, 90000, 30000, 10000) + blob("https://t.me/") + numbers(1024, 4096, 4))


def tgnet_file(key, address, port, dc=2, test=False, registered=False, push_session=None):
    """The app's tgnet.dat with this account's key in it, as if it had logged in long ago
    (ConnectionsManager::saveConfigInternal and Datacenter::serializeToStream)."""
    yes, no = u32(TRUE), u32(FALSE)
    data = (u32(13) + u32(dc) + u32(0) + u32(0)
            + u32(1) + blob(address) + u32(port) + u32(0) + blob("") + u32(0) + u32(0) + u32(0)
            + no + u32(len(key.key)) + key.key + u64(key.id)
            + u32(0) + u64(0) + u32(0) + u64(0) + u32(1) + u32(0) + u32(0))
    body = (u32(5) + (yes if test else no) + no + blob("") + yes + u32(dc) + u32(0) + u32(0)
            + u64(push_session if push_session is not None else random.getrandbits(62)) + (yes if registered else no)
            + u32(int(time.time())) + u32(0) + u32(1) + data)
    return u32(len(body)) + body
