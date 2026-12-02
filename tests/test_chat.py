import json

from daemon import chat


def test_channel():
    chat.join_channel("na", json.dumps({"channel": "general"}))
    chat.join_channel("dung", json.dumps({"channel": "general"}))

    chat.post_message("na", json.dumps({"channel": "general", "text": "hello"}))
    print("dung notifications:", chat.notifications("dung"))

    msgs = chat.get_messages("dung", "channel=general")["messages"]
    print("dung reads:", msgs[0]["text"])
    if msgs[0]["text"] != "hello":
        raise ValueError("wrong message")


test_channel()
