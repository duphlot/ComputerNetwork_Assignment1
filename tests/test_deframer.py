import json

from daemon.peer import CHAT_FRAME, Deframer, frame

first = frame({"type": "direct", "from": "an", "text": "hi"})
second = frame({"type": "direct", "from": "an", "text": "bye"})
deframer = Deframer()

for data in (first[:100], first[100:] + second):
    bodies = deframer.feed(data)
    print("feed:", len(data), "bytes ->", len(bodies), "frames")
    for body in bodies:
        if body[0] == CHAT_FRAME:
            print("received:", json.loads(body))
