import ipaddress
import json
import re
import threading
import time
from urllib.parse import parse_qs

from . import auth

CHANNEL_NAME = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_MESSAGE_LENGTH = 2000
MAX_PORT = 65535
JSON_TYPE = {"Content-Type": "application/json"}

lock = threading.Lock()
peers = {}
listed = set()
channels = {}
cursors = {}


class ChatError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def handle(function, *args):
    try:
        return function(*args)
    except ChatError as error:
        body = json.dumps({"error": error.message}).encode("utf-8")
        return (error.status, JSON_TYPE, body)


def parse_json(body):
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise ChatError(400, "body must be JSON")
    if not isinstance(payload, dict):
        raise ChatError(400, "body must be a JSON object")
    return payload


def valid_channel(name):
    if not isinstance(name, str) or not CHANNEL_NAME.match(name):
        raise ChatError(400, "invalid channel name")
    return name


def check_port(port):
    if isinstance(port, bool) or not isinstance(port, int):
        raise ChatError(400, "port must be an integer")
    if not 1 <= port <= MAX_PORT:
        raise ChatError(400, "port out of range")


def parse_address(payload, default_ip=None):
    ip = payload.get("ip", default_ip)
    port = payload.get("port")
    if not isinstance(ip, str):
        raise ChatError(400, "invalid ip")
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        raise ChatError(400, "invalid ip")
    check_port(port)
    return ip, port


def submit_info(user, body, peer_ip):
    ip, port = parse_address(parse_json(body), peer_ip)
    with lock:
        peers[user] = {
            "username": user,
            "ip": ip,
            "port": port,
            "registered_at": time.time(),
        }
        return {"username": user, "ip": ip, "port": port,
                "listed": user in listed}


def add_to_list(user):
    with lock:
        if user not in peers:
            raise ChatError(409, "submit-info first")
        listed.add(user)
        return {"username": user, "listed": True}


def remove_from_list(user):
    with lock:
        if user not in listed:
            raise ChatError(404, "not in the list")
        listed.discard(user)
        return {"username": user, "listed": False}


def get_list():
    online = {session["username"] for session in auth.online_sessions()}
    with lock:
        active = [
            dict(peers[name]) for name in sorted(listed)
            if name in peers and name in online
        ]
    return {"peers": active}


def unread_count(user, name, channel):
    cursor = cursors.get((user, name), 0)
    return sum(
        1 for message in channel["messages"]
        if message["id"] > cursor and message["sender"] != user
    )


def conversation(user, recipient):
    if not isinstance(recipient, str) or recipient not in auth.users:
        raise ChatError(404, "no such user")
    name = "@".join(sorted((user, recipient)))
    with lock:
        channel = channels.setdefault(
            name, {"members": set(), "messages": []}
        )
        channel["members"].update((user, recipient))
    return name


def join_channel(user, body):
    name = valid_channel(parse_json(body).get("channel"))
    with lock:
        channel = channels.setdefault(
            name, {"members": set(), "messages": []}
        )
        channel["members"].add(user)
        cursors.setdefault((user, name), 0)
        return {"channel": name, "members": len(channel["members"])}


def list_channels(user):
    with lock:
        return {
            "channels": [
                {
                    "channel": name,
                    "members": len(channel["members"]),
                    "messages": len(channel["messages"]),
                    "unread": unread_count(user, name, channel),
                }
                for name, channel in sorted(channels.items())
                if user in channel["members"] and "@" not in name
            ]
        }


def member_channel(user, name):
    channel = channels.get(name)
    if channel is None:
        raise ChatError(404, "no such channel")
    if user not in channel["members"]:
        raise ChatError(403, "join the channel first")
    return channel


def post_message(user, body):
    payload = parse_json(body)
    if "to" in payload:
        name = conversation(user, payload["to"])
    else:
        name = valid_channel(payload.get("channel"))
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "text must be a non-empty string")
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ChatError(413, "text too long")
    with lock:
        channel = member_channel(user, name)
        message = {
            "id": len(channel["messages"]) + 1,
            "sender": user,
            "text": text,
            "sent_at": time.time(),
        }
        channel["messages"].append(message)
        return dict(message)


def get_messages(user, query):
    params = parse_qs(query or "")
    if "to" in params:
        name = conversation(user, params["to"][0])
    else:
        name = valid_channel(params.get("channel", [None])[0])
    try:
        after = int(params.get("after", ["0"])[0])
    except ValueError:
        raise ChatError(400, "after must be an integer")
    if after < 0:
        raise ChatError(400, "after must not be negative")
    with lock:
        channel = member_channel(user, name)
        messages = [
            dict(message) for message in channel["messages"]
            if message["id"] > after
        ]
        if messages:
            key = (user, name)
            cursors[key] = max(cursors.get(key, 0), messages[-1]["id"])
        return {"channel": name, "messages": messages}


def notifications(user):
    with lock:
        unread = {}
        for name, channel in channels.items():
            if user in channel["members"]:
                count = unread_count(user, name, channel)
                if count:
                    unread[name] = count
        return {"unread": unread, "total": sum(unread.values())}


def active_members(name):
    online = {session["username"] for session in auth.online_sessions()}
    with lock:
        channel = channels.get(name)
        if channel is None:
            raise ChatError(404, "no such channel")
        return [
            {"username": member, "ip": peers[member]["ip"],
             "port": peers[member]["port"]}
            for member in sorted(channel["members"])
            if member in listed and member in peers and member in online
        ]


def channel_members(user, query):
    name = valid_channel(parse_qs(query or "").get("channel", [None])[0])
    with lock:
        member_channel(user, name)
    return {"channel": name, "members": active_members(name)}
