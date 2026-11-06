import json
import struct
import threading
import time
from urllib.parse import parse_qs

from streaprous_socket import streaprous_udp_connection as udp

from . import chat
from .chat import ChatError, parse_address, parse_json, valid_channel

STREAM_ID = 1
LENGTH = struct.Struct("!I")
MAX_FRAME = 65536
POLL_SECONDS = 1

node = None
node_lock = threading.Lock()


def frame(message):
    body = json.dumps(message).encode("utf-8")
    return LENGTH.pack(len(body)) + body


class Deframer:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        messages = []
        while len(self.buffer) >= LENGTH.size:
            (size,) = LENGTH.unpack_from(self.buffer)
            if size > MAX_FRAME:
                raise ValueError("frame too large")
            end = LENGTH.size + size
            if len(self.buffer) < end:
                break
            body = bytes(self.buffer[LENGTH.size:end])
            del self.buffer[:end]
            messages.append(json.loads(body))
        return messages


def check_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "text must be a non-empty string")
    if len(text) > chat.MAX_MESSAGE_LENGTH:
        raise ChatError(413, "text too long")
    return text


class Peer:
    def __init__(self, username, host="0.0.0.0", port=0, **options):
        self.username = username
        self.options = options
        self.listener = udp.Listener(host, port, **options)
        self.port = self.listener.local_addr[1]
        self.lock = threading.Lock()
        self.links = {}
        self.connected = {}
        self.known = {}
        self.history = []
        self.cursors = {}
        self.running = True
        self.thread = threading.Thread(target=self.accept_loop, daemon=True)
        self.thread.start()

    def close(self):
        self.running = False
        self.listener.close()
        with self.lock:
            links = list(self.links.values())
        for link in links:
            link.close()

    def accept_loop(self):
        while self.running:
            accepted = self.listener.accept(POLL_SECONDS)
            if accepted is None:
                continue
            connection, addr = accepted
            threading.Thread(
                target=self.read_peer, args=(connection, addr), daemon=True
            ).start()

    def read_peer(self, connection, addr):
        deframer = Deframer()
        try:
            while self.running:
                data = connection.recv(STREAM_ID, timeout=POLL_SECONDS)
                if not data:
                    continue
                for message in deframer.feed(data):
                    self.receive(message, addr)
        except (ValueError, ConnectionError):
            pass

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
                return
            text = check_text(message["text"])
            channel = None
            if kind == "channel":
                channel = valid_channel(message["channel"])
            elif kind != "direct":
                return
            self.record(kind, sender, sender, channel, text, True)
        except (KeyError, TypeError, ValueError, ChatError):
            return

    def record(self, kind, peer, sender, channel, text, incoming):
        with self.lock:
            entry = {
                "id": len(self.history) + 1,
                "kind": kind,
                "peer": peer,
                "from": sender,
                "channel": channel,
                "text": text,
                "incoming": incoming,
                "at": time.time(),
            }
            self.history.append(entry)
            return dict(entry)

    def link(self, ip, port):
        with self.lock:
            if (ip, port) not in self.links:
                self.links[(ip, port)] = udp.Connection(
                    ("", 0), peer_addr=(ip, port), **self.options
                )
            return self.links[(ip, port)]

    def deliver(self, ip, port, message):
        try:
            self.link(ip, port).send(STREAM_ID, frame(message))
        except (ConnectionError, OSError):
            return False
        return True

    def connect(self, ip, port):
        hello = {"type": "hello", "from": self.username, "port": self.port}
        if not self.deliver(ip, port, hello):
            raise ChatError(502, "could not reach peer")
        with self.lock:
            self.connected[(ip, port)] = time.time()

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

    def broadcast(self, text):
        with self.lock:
            targets = list(self.connected)
        message = {"type": "direct", "from": self.username, "text": text}
        sent = sum(self.deliver(ip, port, message) for ip, port in targets)
        if targets:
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

    def flush(self, timeout=None):
        with self.lock:
            links = list(self.links.values())
        return all(link.flush(timeout) for link in links)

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
    if node is None:
        raise ChatError(409, "start-peer first")
    if node.username != user:
        raise ChatError(403, "this peer belongs to another user")
    return node


def start(user, body):
    global node
    payload = parse_json(body or "{}")
    port = payload.get("port", 0)
    if port:
        chat.check_port(port)
    with node_lock:
        if node is None:
            node = Peer(user, port=port)
        elif node.username != user:
            raise ChatError(409, "peer already started by another user")
        return {"username": user, "port": node.port}


def connect(user, body):
    owner = require(user)
    ip, port = parse_address(parse_json(body))
    owner.connect(ip, port)
    return {"connected": "{}:{}".format(ip, port)}


def send_direct(user, body):
    owner = require(user)
    payload = parse_json(body)
    ip, port = parse_address(payload)
    return owner.send_direct(ip, port, check_text(payload.get("text")))


def broadcast(user, body):
    owner = require(user)
    return owner.broadcast(check_text(parse_json(body).get("text")))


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
