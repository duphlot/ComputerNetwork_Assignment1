import json
import threading

from daemon import uplink
from streaprous_socket.streaprous_raw_connection import get_interface_ip
from tracker import app


app.prepare_address("0.0.0.0", 8000)
threading.Thread(target=app.run, daemon=True).start()

ip = get_interface_ip()
uplink.address = (ip, 8000)
headers = {"content-type": "application/json"}
account = json.dumps({"username": "ptdung", "password": "test1234"})

status, kind, data = uplink.ask("POST", "/register", headers, account)
print("/register", status)

status, kind, data = uplink.ask("POST", "/login", headers, account)
token = kind.pop("Set-Cookie", "").split(";")[0].partition("=")[2]
print("/login", status)
with uplink.lock:
    uplink.tokens["ptdung"] = token

headers["x-user"] = "ptdung"
peer = json.dumps({"ip": ip, "port": 40000})

for method, path, body in (
    ("POST", "/submit-info", peer),
    ("POST", "/add-list", None),
    ("GET", "/get-list", None),
    ("POST", "/logout", None),
):
    status, kind, data = uplink.ask(method, path, headers, body)
    print(path, status, data.decode())
