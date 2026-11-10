import http.client
import json
import threading

address = None
tokens = {}
lock = threading.Lock()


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
    try:
        link = http.client.HTTPConnection(*address, timeout=30)
        link.request(method, path, body, sent)
        reply = link.getresponse()
        data = reply.read()
        link.close()
    except (OSError, http.client.HTTPException):
        error = json.dumps({"error": "tracker unreachable"}).encode()
        return 502, {"Content-Type": "application/json"}, error
    kind = reply.getheader("Content-Type") or "application/json"
    kind = {"Content-Type": kind}
    if reply.getheader("Set-Cookie"):
        kind["Set-Cookie"] = reply.getheader("Set-Cookie")
    return reply.status, kind, data
