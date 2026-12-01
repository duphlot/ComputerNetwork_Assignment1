import json
import threading

from daemon.peer import CHAT_FRAME, Deframer, frame
from streaprous_socket.streaprous_raw_connection import (
    accept, close_connection, connect, create_raw_socket, get_interface_ip,
    run_conn_recv, run_conn_send,
)

PORT = 40000

raw = create_raw_socket()


def read_peer():
    connection = accept(raw, "0.0.0.0", PORT)
    deframer = Deframer()
    while True:
        data = run_conn_recv(raw, connection, float("inf"))
        if not data:
            break
        for body in deframer.feed(data):
            if body[0] == CHAT_FRAME:
                print("received:", json.loads(body))
    close_connection(raw, connection)


reader = threading.Thread(target=read_peer, daemon=True)
reader.start()

link = connect(raw, get_interface_ip(), PORT)
for text in ("hi", "bye", "x" * 3000):
    data = frame({"type": "direct", "from": "an", "text": text})
    if run_conn_send(raw, link, data) != len(data):
        raise ConnectionError("send failed")
close_connection(raw, link)
reader.join(5)
