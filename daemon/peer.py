import base64
import hashlib
import json
import os
import random
import re
import struct
import threading
import time
from urllib.parse import parse_qs

from cryptography.fernet import Fernet, InvalidToken

from streaprous_socket.streaprous_raw_connection import (
    accept, close_connection, connect as raw_connect, create_raw_socket,
    run_conn_recv, run_conn_send,
)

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
NAME_WAIT = 30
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
        self.raw = create_raw_socket()
        self.host = host
        self.port = port or random.randint(40000, 40999)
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
        threading.Thread(target=self.accept_loop, daemon=True).start()

    def close(self):
        self.running = False
        with self.lock:
            links = list(self.links.values()) + list(self.file_links.values())
        for link in links:
            close_connection(self.raw, link)

    def accept_loop(self):
        while self.running:
            link = accept(self.raw, self.host, self.port)
            if link is None:
                continue
            addr = (link.client_ip, link.client_port)
            threading.Thread(
                target=self.read_peer, args=(link, addr), daemon=True
            ).start()

    def read_peer(self, connection, addr):
        deframer = Deframer()
        receiver = None
        try:
            while self.running:
                data = run_conn_recv(self.raw, connection, float("inf"))
                if not data:
                    return
                for body in deframer.feed(data):
                    if body[0] == CHAT_FRAME:
                        self.receive(json.loads(body), addr)
                        continue
                    if receiver is None:
                        for _ in range(NAME_WAIT):
                            if self.names.get(addr):
                                break
                            time.sleep(0.1)
                        sender = self.names.get(addr) or "{}_{}".format(*addr)
                        folder = os.path.join(
                            DOWNLOAD_DIR, self.username, folder_name(sender)
                        )
                        os.makedirs(folder, exist_ok=True)
                        receiver = FileReceiver(folder)
                    try:
                        reply = receiver.handle(body[0], body[1:])
                    except (ValueError, KeyError, TypeError, OSError,
                            struct.error):
                        reply = make_json_frame(ERROR, {"reason": "bad frame"})
                    if reply is not None:
                        self.send(connection, encrypt_frame(reply))
        except (ValueError, OSError):
            pass
        finally:
            close_connection(self.raw, connection)

    def send(self, connection, data):
        if run_conn_send(self.raw, connection, data) != len(data):
            raise ConnectionError("send failed")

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
                table[(ip, port)] = raw_connect(self.raw, ip, port)
            return table[(ip, port)]

    def drop(self, ip, port, files=False):
        table = self.file_links if files else self.links
        with self.lock:
            link = table.pop((ip, port), None)
        if link is not None:
            close_connection(self.raw, link)

    def deliver(self, ip, port, message):
        try:
            with self.chat_lock:
                self.send(self.link(ip, port), frame(message))
        except (ConnectionError, OSError):
            self.drop(ip, port)
            return False
        return True

    def hello(self):
        return {"type": "hello", "from": self.username, "port": self.port}

    def name_of(self, ip, port):
        with self.lock:
            for name, address in self.known.items():
                if address == (ip, port):
                    return name
        return "{}:{}".format(ip, port)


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
    if not owner.deliver(ip, port, owner.hello()):
        raise ChatError(502, "could not reach peer")
    with owner.lock:
        owner.connected[(ip, port)] = time.time()
        if name:
            owner.known[name] = (ip, port)
    return {"connected": "{}:{}".format(ip, port)}


def send_direct(user, body):
    owner = require(user)
    payload = parse_json(body)
    ip, port = parse_address(payload)
    text = check_text(payload.get("text"))
    with owner.lock:
        if (ip, port) not in owner.connected:
            raise ChatError(409, "connect to the peer first")
    message = {"type": "direct", "from": owner.username, "text": text}
    if not owner.deliver(ip, port, message):
        raise ChatError(502, "could not reach peer")
    peer = owner.name_of(ip, port)
    return owner.record("direct", peer, owner.username, None, text, False)


def broadcast(user, body):
    owner = require(user)
    payload = parse_json(body)
    channel = payload.get("channel")
    if channel is not None:
        channel = valid_channel(channel)
    text = check_text(payload.get("text"))
    with owner.lock:
        targets = list(owner.connected)
    message = {"type": "direct", "from": owner.username, "text": text}
    if channel:
        message = {"type": "channel", "from": owner.username,
                   "channel": channel, "text": text}
    sent = sum(owner.deliver(ip, port, message) for ip, port in targets)
    if channel:
        owner.record("channel", None, owner.username, channel, text, False)
    elif targets:
        owner.record("direct", "*", owner.username, None, text, False)
    return {"sent": sent, "total": len(targets)}


def send_channel(user, body):
    owner = require(user)
    payload = parse_json(body)
    channel = valid_channel(payload.get("channel"))
    text = check_text(payload.get("text"))
    if "members" in payload:
        if not isinstance(payload["members"], list):
            raise ChatError(400, "members must be a list")
        members = []
        for member in payload["members"]:
            if not isinstance(member, dict) or not isinstance(
                    member.get("username"), str):
                raise ChatError(400, "each member needs a username")
            ip, port = parse_address(member)
            members.append(
                {"username": member["username"], "ip": ip, "port": port}
            )
    else:
        members = chat.active_members(channel)
    targets = [m for m in members if m["username"] != owner.username]
    message = {"type": "channel", "from": owner.username,
               "channel": channel, "text": text}
    sent = sum(owner.deliver(m["ip"], m["port"], message) for m in targets)
    owner.record("channel", None, owner.username, channel, text, False)
    return {"sent": sent, "total": len(targets)}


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
    field = "channel" if kind == "channel" else "peer"
    with owner.lock:
        found = [
            dict(entry) for entry in owner.history
            if entry["id"] > after and entry["kind"] == kind
            and entry[field] == key
        ]
        if found:
            cursor = (kind, key)
            owner.cursors[cursor] = max(
                owner.cursors.get(cursor, 0), found[-1]["id"]
            )
        return {"messages": found}


def notifications(user):
    owner = require(user)
    unread = {"direct": {}, "channel": {}}
    with owner.lock:
        for entry in owner.history:
            if not entry["incoming"]:
                continue
            key = entry["channel"] or entry["peer"]
            seen = owner.cursors.get((entry["kind"], key), 0)
            if entry["id"] > seen:
                bucket = unread[entry["kind"]]
                bucket[key] = bucket.get(key, 0) + 1
    total = sum(sum(bucket.values()) for bucket in unread.values())
    return {"unread": unread, "total": total}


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
    own = payload.get("own") is not False
    with owner.lock:
        if (ip, port) not in owner.connected:
            raise ChatError(409, "connect to the peer first")
    folder = os.path.join(SHARE_DIR, owner.username)
    os.makedirs(folder, exist_ok=True)
    folder = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(folder, name))
    if os.path.dirname(path) != folder or not os.path.isfile(path):
        raise ChatError(404, "file not found in your share folder")
    size = os.path.getsize(path)
    if size > MAX_FILE:
        raise ChatError(413, "file too large")
    peer = owner.name_of(ip, port)
    with owner.lock:
        owner.next_file += 1
        tid = owner.next_file
        entry = {
            "id": tid, "name": name, "peer": peer, "size": size,
            "done": 0, "total": count_chunks(size),
            "state": "sending", "reason": None,
        }
        owner.transfers[tid] = entry
        gate = owner.gates.setdefault((ip, port), threading.Lock())

    def run():
        with gate:
            try:
                link = owner.link(ip, port, files=True)
                owner.send(link, frame(owner.hello()))
                for count, data in enumerate(file_to_frames(path, tid)):
                    owner.send(link, encrypt_frame(data))
                    entry["done"] = min(count, entry["total"])
                deframer = Deframer()
                while entry["state"] == "sending":
                    data = run_conn_recv(owner.raw, link)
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
                                    "from": owner.username, "text": notice,
                                    "file": name, "channel": channel,
                                }
                                owner.deliver(ip, port, message)
                                if own:
                                    owner.record(
                                        message["type"],
                                        None if channel else peer,
                                        owner.username, channel, notice,
                                        False, name,
                                    )
                owner.drop(ip, port, files=True)
            except (ConnectionError, OSError, ValueError) as error:
                owner.drop(ip, port, files=True)
                entry["state"] = "failed"
                entry["reason"] = str(error) or "error"

    threading.Thread(target=run, daemon=True).start()
    return dict(entry)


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
    owner = require(user)
    with owner.lock:
        return {"transfers": [dict(t) for t in owner.transfers.values()]}
