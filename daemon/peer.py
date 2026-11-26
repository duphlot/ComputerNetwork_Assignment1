import base64
import hashlib
import json
import os
import re
import socket
import struct
import threading
import time
from urllib.parse import parse_qs

from cryptography.fernet import Fernet, InvalidToken

from . import chat
from .chat import ChatError, parse_address, parse_json, valid_channel
from .file_transfer import (
    ERROR, OK, FileReceiver, count_chunks, file_to_frames,
    make_json_frame,
)
from .response import BASE_DIR

CHAT_FRAME = ord("{")
LENGTH = struct.Struct("!I")
MAX_FRAME = 65536
MAX_FILE = 100 * 1024 * 1024
MAX_UPLOAD = 2 * 1024 * 1024
REPLY_WAIT = 60
NAME_WAIT = 30
POLL_SECONDS = 1
SHARE_DIR = os.path.join(BASE_DIR, "share")
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")

nodes = {}
node_lock = threading.Lock()


def get_key():
    password = os.environ.get("STREAPROUS_KEY")
    if password is None:
        password = "demo-key"
    elif password == "":
        password = "demo-key"
    # Fernet need key 32 byte in base64
    key = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(key)


cipher = Fernet(get_key())


def encrypt_frame(data):
    # data have 4 byte length and then body, we encrypt the body only
    body = data[LENGTH.size:]
    secret = cipher.encrypt(body)
    # length is change after encrypt so pack it again
    return LENGTH.pack(len(secret)) + secret


def decrypt_body(body):
    try:
        return cipher.decrypt(body)
    except InvalidToken:
        raise ValueError("wrong key")


def frame(message):
    body = json.dumps(message).encode("utf-8")
    return encrypt_frame(LENGTH.pack(len(body)) + body)


class Deframer:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        while len(self.buffer) >= LENGTH.size:
            (size,) = LENGTH.unpack_from(self.buffer)
            if size == 0 or size > MAX_FRAME:
                raise ValueError("invalid frame size")
            end = LENGTH.size + size
            if len(self.buffer) < end:
                break
            frames.append(decrypt_body(bytes(self.buffer[LENGTH.size:end])))
            del self.buffer[:end]
        return frames


def check_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "text must be a non-empty string")
    if len(text) > chat.MAX_MESSAGE_LENGTH:
        raise ChatError(413, "text too long")
    return text


class Peer:
    def __init__(self, username, host="0.0.0.0", port=0):
        self.username = username
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host, port))
        self.listener.listen()
        self.listener.settimeout(POLL_SECONDS)
        self.port = self.listener.getsockname()[1]
        self.lock = threading.Lock()
        self.chat_lock = threading.Lock()
        self.links = {}
        self.file_links = {}
        self.connected = {}
        self.known = {}
        self.history = []
        self.cursors = {}
        self.names = {}
        self.transfers = {}
        self.gates = {}
        self.next_file = 0
        self.running = True
        self.thread = threading.Thread(target=self.accept_loop, daemon=True)
        self.thread.start()

    def close(self):
        self.running = False
        self.listener.close()
        with self.lock:
            links = list(self.links.values()) + list(self.file_links.values())
        for link in links:
            link.close()

    def accept_loop(self):
        while self.running:
            try:
                sock, addr = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(
                target=self.read_peer, args=(sock, addr), daemon=True
            ).start()

    def read_peer(self, connection, addr):
        deframer = Deframer()
        receiver = None
        connection.settimeout(POLL_SECONDS)
        try:
            while self.running:
                try:
                    data = connection.recv(65536)
                except socket.timeout:
                    continue
                if not data:
                    return
                for body in deframer.feed(data):
                    if body[0] == CHAT_FRAME:
                        self.receive(json.loads(body), addr)
                        continue
                    if receiver is None:
                        receiver = self.file_receiver(addr)
                    try:
                        reply = receiver.handle(body[0], body[1:])
                    except (ValueError, KeyError, TypeError, OSError,
                            struct.error):
                        reply = make_json_frame(ERROR, {"reason": "bad frame"})
                    if reply is not None:
                        connection.sendall(encrypt_frame(reply))
        except (ValueError, OSError):
            pass
        finally:
            connection.close()

    def file_receiver(self, addr):
        sender = None
        for _ in range(NAME_WAIT):
            sender = self.names.get(addr)
            if sender:
                break
            time.sleep(0.1)
        sender = sender or "{}_{}".format(*addr)
        folder = os.path.join(DOWNLOAD_DIR, self.username, folder_name(sender))
        os.makedirs(folder, exist_ok=True)
        return FileReceiver(folder)

    def receive(self, message, addr):
        try:
            sender = message["from"]
            kind = message["type"]
            if not isinstance(sender, str) or not sender:
                return
            if kind == "hello":
                chat.check_port(message["port"])
                with self.lock:
                    self.known[sender] = (addr[0], message["port"])
                    self.names[addr] = sender
                return
            text = check_text(message["text"])
            channel = None
            if kind == "channel":
                channel = valid_channel(message["channel"])
            elif kind != "direct":
                return
            file = message.get("file")
            if isinstance(file, str):
                file = os.path.basename(file)
            else:
                file = None
            self.record(kind, sender, sender, channel, text, True, file)
        except (KeyError, TypeError, ValueError, ChatError):
            return

    def record(self, kind, peer, sender, channel, text, incoming, file=None):
        with self.lock:
            entry = {
                "id": len(self.history) + 1,
                "kind": kind,
                "peer": peer,
                "from": sender,
                "channel": channel,
                "text": text,
                "incoming": incoming,
                "file": file,
                "at": time.time(),
            }
            self.history.append(entry)
            return dict(entry)

    def link(self, ip, port, files=False):
        table = self.file_links if files else self.links
        with self.lock:
            if (ip, port) not in table:
                sock = socket.create_connection((ip, port), timeout=POLL_SECONDS)
                sock.settimeout(REPLY_WAIT)
                table[(ip, port)] = sock
            return table[(ip, port)]

    def drop(self, ip, port, files=False):
        table = self.file_links if files else self.links
        with self.lock:
            link = table.pop((ip, port), None)
        if link is not None:
            link.close()

    def deliver(self, ip, port, message):
        try:
            with self.chat_lock:
                self.link(ip, port).sendall(frame(message))
        except (ConnectionError, OSError):
            self.drop(ip, port)
            return False
        return True

    def connect(self, ip, port, name=None):
        if not self.deliver(ip, port, self.hello()):
            raise ChatError(502, "could not reach peer")
        with self.lock:
            self.connected[(ip, port)] = time.time()
            if name:
                self.known[name] = (ip, port)

    def hello(self):
        return {"type": "hello", "from": self.username, "port": self.port}

    def send_direct(self, ip, port, text):
        with self.lock:
            if (ip, port) not in self.connected:
                raise ChatError(409, "connect to the peer first")
        message = {"type": "direct", "from": self.username, "text": text}
        if not self.deliver(ip, port, message):
            raise ChatError(502, "could not reach peer")
        peer = self.name_of(ip, port)
        return self.record("direct", peer, self.username, None, text, False)

    def name_of(self, ip, port):
        with self.lock:
            for name, address in self.known.items():
                if address == (ip, port):
                    return name
        return "{}:{}".format(ip, port)

    def broadcast(self, text, channel=None):
        with self.lock:
            targets = list(self.connected)
        message = {"type": "direct", "from": self.username, "text": text}
        if channel:
            message = {"type": "channel", "from": self.username,
                       "channel": channel, "text": text}
        sent = sum(self.deliver(ip, port, message) for ip, port in targets)
        if channel:
            self.record("channel", None, self.username, channel, text, False)
        elif targets:
            self.record("direct", "*", self.username, None, text, False)
        return {"sent": sent, "total": len(targets)}

    def send_channel(self, channel, text, members):
        targets = [m for m in members if m["username"] != self.username]
        message = {"type": "channel", "from": self.username,
                   "channel": channel, "text": text}
        sent = sum(
            self.deliver(m["ip"], m["port"], message) for m in targets
        )
        self.record("channel", None, self.username, channel, text, False)
        return {"sent": sent, "total": len(targets)}

    def send_file(self, ip, port, name, channel=None, own=True):
        with self.lock:
            if (ip, port) not in self.connected:
                raise ChatError(409, "connect to the peer first")
        folder = os.path.join(SHARE_DIR, self.username)
        os.makedirs(folder, exist_ok=True)
        folder = os.path.realpath(folder)
        path = os.path.realpath(os.path.join(folder, name))
        if os.path.dirname(path) != folder or not os.path.isfile(path):
            raise ChatError(404, "file not found in your share folder")
        size = os.path.getsize(path)
        if size > MAX_FILE:
            raise ChatError(413, "file too large")
        peer = self.name_of(ip, port)
        with self.lock:
            self.next_file += 1
            tid = self.next_file
            entry = {
                "id": tid, "name": name, "peer": peer, "size": size,
                "done": 0, "total": count_chunks(size),
                "state": "sending", "reason": None,
            }
            self.transfers[tid] = entry
            gate = self.gates.setdefault((ip, port), threading.Lock())

        def run():
            with gate:
                try:
                    link = self.link(ip, port, files=True)
                    link.sendall(frame(self.hello()))
                    for count, data in enumerate(file_to_frames(path, tid)):
                        link.sendall(encrypt_frame(data))
                        entry["done"] = min(count, entry["total"])
                    deframer = Deframer()
                    link.settimeout(POLL_SECONDS)
                    end = time.monotonic() + REPLY_WAIT
                    while entry["state"] == "sending":
                        if time.monotonic() > end:
                            raise ConnectionError("no reply from peer")
                        try:
                            data = link.recv(65536)
                        except socket.timeout:
                            continue
                        if not data:
                            raise ConnectionError("peer closed")
                        for body in deframer.feed(data):
                            info = json.loads(body[1:])
                            if info.get("id") == tid:
                                ok = body[0] == OK
                                entry["state"] = "done" if ok else "failed"
                                entry["reason"] = info.get("reason")
                                if ok:
                                    notice = "sent the file " + name
                                    message = {
                                        "type": "channel" if channel else "direct",
                                        "from": self.username, "text": notice,
                                        "file": name, "channel": channel,
                                    }
                                    self.deliver(ip, port, message)
                                    if own:
                                        self.record(
                                            message["type"],
                                            None if channel else peer,
                                            self.username, channel, notice,
                                            False, name,
                                        )
                except (ConnectionError, OSError, ValueError) as error:
                    self.drop(ip, port, files=True)
                    entry["state"] = "failed"
                    entry["reason"] = str(error) or "error"

        threading.Thread(target=run, daemon=True).start()
        return dict(entry)

    def file_status(self):
        with self.lock:
            return {"transfers": [dict(t) for t in self.transfers.values()]}

    def messages(self, kind, key, after=0):
        with self.lock:
            found = [
                dict(entry) for entry in self.history
                if entry["id"] > after and self.belongs(entry, kind, key)
            ]
            if found:
                cursor = (kind, key)
                self.cursors[cursor] = max(
                    self.cursors.get(cursor, 0), found[-1]["id"]
                )
            return {"messages": found}

    def belongs(self, entry, kind, key):
        if entry["kind"] != kind:
            return False
        if kind == "channel":
            return entry["channel"] == key
        return entry["peer"] == key

    def notifications(self):
        unread = {"direct": {}, "channel": {}}
        with self.lock:
            for entry in self.history:
                if not entry["incoming"]:
                    continue
                key = entry["channel"] or entry["peer"]
                seen = self.cursors.get((entry["kind"], key), 0)
                if entry["id"] > seen:
                    bucket = unread[entry["kind"]]
                    bucket[key] = bucket.get(key, 0) + 1
        total = sum(sum(bucket.values()) for bucket in unread.values())
        return {"unread": unread, "total": total}


def require(user):
    owner = nodes.get(user)
    if owner is None:
        raise ChatError(409, "start-peer first")
    return owner


def start(user, body):
    payload = parse_json(body or "{}")
    port = payload.get("port", 0)
    if port:
        chat.check_port(port)
    with node_lock:
        if user not in nodes:
            nodes[user] = Peer(user, port=port)
        return {"username": user, "port": nodes[user].port}


def connect(user, body):
    owner = require(user)
    payload = parse_json(body)
    ip, port = parse_address(payload)
    name = payload.get("username")
    if name is not None and not isinstance(name, str):
        raise ChatError(400, "username must be a string")
    owner.connect(ip, port, name)
    return {"connected": "{}:{}".format(ip, port)}


def send_direct(user, body):
    owner = require(user)
    payload = parse_json(body)
    ip, port = parse_address(payload)
    return owner.send_direct(ip, port, check_text(payload.get("text")))


def broadcast(user, body):
    owner = require(user)
    payload = parse_json(body)
    channel = payload.get("channel")
    if channel is not None:
        channel = valid_channel(channel)
    return owner.broadcast(check_text(payload.get("text")), channel)


def parse_members(members):
    if not isinstance(members, list):
        raise ChatError(400, "members must be a list")
    parsed = []
    for member in members:
        if not isinstance(member, dict) or not isinstance(
                member.get("username"), str):
            raise ChatError(400, "each member needs a username")
        ip, port = parse_address(member)
        parsed.append({"username": member["username"], "ip": ip, "port": port})
    return parsed


def send_channel(user, body):
    owner = require(user)
    payload = parse_json(body)
    channel = valid_channel(payload.get("channel"))
    text = check_text(payload.get("text"))
    if "members" in payload:
        members = parse_members(payload["members"])
    else:
        members = chat.active_members(channel)
    return owner.send_channel(channel, text, members)


def read_messages(user, query):
    owner = require(user)
    params = parse_qs(query or "")
    kind = params.get("kind", [None])[0]
    try:
        after = int(params.get("after", ["0"])[0])
    except ValueError:
        raise ChatError(400, "after must be an integer")
    if after < 0:
        raise ChatError(400, "after must not be negative")
    if kind == "channel":
        key = valid_channel(params.get("channel", [None])[0])
    elif kind == "direct":
        key = params.get("peer", [None])[0]
        if not key:
            raise ChatError(400, "peer is required")
    else:
        raise ChatError(400, "kind must be direct or channel")
    return owner.messages(kind, key, after)


def notifications(user):
    return require(user).notifications()


def send_file(user, body):
    owner = require(user)
    payload = parse_json(body)
    ip, port = parse_address(payload)
    name = payload.get("name")
    if not isinstance(name, str) or not name:
        raise ChatError(400, "name is required")
    channel = payload.get("channel")
    if channel is not None:
        channel = valid_channel(channel)
    return owner.send_file(ip, port, name, channel, payload.get("own") is not False)


def upload_file(user, body):
    require(user)
    payload = parse_json(body)
    name = os.path.basename(str(payload.get("name", "")))
    try:
        data = base64.b64decode(payload.get("data", ""), validate=True)
    except ValueError:
        raise ChatError(400, "invalid file data")
    if not name or name.startswith("."):
        raise ChatError(400, "invalid file name")
    if len(data) > MAX_UPLOAD:
        raise ChatError(413, "file too large")
    folder = os.path.join(SHARE_DIR, user)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as handle:
        handle.write(data)
    return {"name": name, "size": len(data)}


def folder_name(name):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name).lstrip(".") or "peer"


def download_file(user, query):
    require(user)
    values = parse_qs(query or "")
    sender = values.get("from", [""])[0]
    name = os.path.basename(values.get("name", [""])[0])
    folder = os.path.realpath(
        os.path.join(DOWNLOAD_DIR, user, folder_name(sender))
    )
    path = os.path.join(folder, name)
    if not name or not os.path.isfile(path):
        raise ChatError(404, "file not found")
    with open(path, "rb") as handle:
        data = handle.read()
    headers = {
        "Content-Type": "application/octet-stream",
        "Content-Disposition": 'attachment; filename="{}"'.format(name),
    }
    return (200, headers, data)


def file_status(user):
    return require(user).file_status()
