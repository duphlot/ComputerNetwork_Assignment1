import json
import threading

from streaprous_socket.streaprous_raw_connection import (
    close_connection, connect, create_raw_socket, run_conn_recv,
    run_conn_send,
)

address = None
tokens = {}
lock = threading.Lock()
raw = None


def exchange(request):
    global raw
    raw = raw or create_raw_socket()
    link = connect(raw, *address)
    run_conn_send(raw, link, request)
    data = b""
    while True:
        head, separator, content = data.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")[1:]
        headers = dict(line.split(": ", 1) for line in lines if ": " in line)
        if separator and len(content) >= int(headers.get("Content-Length", 0)):
            close_connection(raw, link)
            return int(head.split()[1]), headers, content
        chunk = run_conn_recv(raw, link)
        if not chunk:
            raise ConnectionError("tracker closed")
        data += chunk


def ask(method, path, headers, body=None):
    if headers.get("x-query"):
        path += "?" + headers["x-query"]
    sent = {}
    with lock:
        token = tokens.get(headers.get("x-user"))
    if token:
        sent["Cookie"] = "session=" + token
    if headers.get("content-type"):
        sent["Content-Type"] = headers["content-type"]
    payload = body.encode() if isinstance(body, str) else body or b""
    sent["Content-Length"] = len(payload)
    request = "{} {} HTTP/1.1\r\n".format(method, path)
    request += "".join("{}: {}\r\n".format(*item) for item in sent.items())
    try:
        status, received, data = exchange((request + "\r\n").encode() + payload)
    except (OSError, ValueError):
        error = json.dumps({"error": "tracker unreachable"}).encode()
        return 502, {"Content-Type": "application/json"}, error
    kind = received.get("Content-Type") or "application/json"
    kind = {"Content-Type": kind}
    if received.get("Set-Cookie"):
        kind["Set-Cookie"] = received["Set-Cookie"]
    return status, kind, data
