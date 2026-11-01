import json
import struct

STREAM_CONTROL = 0
STREAM_CHAT = 1
FIRST_FILE_STREAM = 2

FRAME = struct.Struct('!BI')
MAX_BODY = 1 << 20

MSG_AUTH_REQ = 1
MSG_AUTH_OK = 2
MSG_AUTH_ERR = 3
MSG_USER_LIST = 4
MSG_PRESENCE = 5
MSG_CHAT_BROADCAST = 6
MSG_CHAT_DIRECT = 7
MSG_FILE_OFFER = 8
MSG_FILE_ACCEPT = 9
MSG_FILE_REJECT = 10
MSG_ERROR = 11
MSG_BYE = 12


def encode_message(msg_type, body=None):
    raw = json.dumps(body or {}, separators=(',', ':')).encode()
    if len(raw) > MAX_BODY:
        raise ValueError('message body too large')
    return FRAME.pack(msg_type, len(raw)) + raw


class MessageDecoder:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer += data
        messages = []
        while len(self.buffer) >= FRAME.size:
            msg_type, length = FRAME.unpack_from(self.buffer)
            if length > MAX_BODY:
                raise ValueError('message body too large')
            if len(self.buffer) < FRAME.size + length:
                break
            body = bytes(self.buffer[FRAME.size:FRAME.size + length])
            del self.buffer[:FRAME.size + length]
            messages.append((msg_type, json.loads(body)))
        return messages
