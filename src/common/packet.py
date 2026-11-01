import struct

HEADER_FORMAT = '!HBBIIIHH'
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
MAX_SEGMENT_SIZE = 1200
MSS = MAX_SEGMENT_SIZE - HEADER_SIZE

FLAG_FIN = 0x01
FLAG_SYN = 0x02
FLAG_RST = 0x04
FLAG_ACK = 0x08
FLAG_SACK = 0x10
FLAG_KEEPALIVE = 0x20
FLAG_ENCRYPTED = 0x40

SACK_BLOCK = struct.Struct('!II')
MAX_SACK_BLOCKS = MSS // SACK_BLOCK.size


def internet_checksum(data):
    if len(data) % 2:
        data += b'\x00'
    total = sum(struct.unpack('!{}H'.format(len(data) // 2), data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


class Segment:
    def __init__(self, stream_id, flags=0, seq=0, ack=0, rwnd=0, payload=b''):
        self.stream_id = stream_id
        self.flags = flags
        self.seq = seq
        self.ack = ack
        self.rwnd = rwnd
        self.payload = payload

    def __eq__(self, other):
        return vars(self) == vars(other)

    def has(self, flag):
        return self.flags & flag != 0

    def pack_header(self, checksum):
        return struct.pack(HEADER_FORMAT, self.stream_id, self.flags, 0,
                           self.seq, self.ack, self.rwnd, len(self.payload), checksum)


def encode_segment(segment):
    if len(segment.payload) > MSS:
        raise ValueError('payload exceeds MSS')
    checksum = internet_checksum(segment.pack_header(0) + segment.payload)
    return segment.pack_header(checksum) + segment.payload


def decode_segment(data):
    if len(data) < HEADER_SIZE:
        raise ValueError('segment shorter than header')
    stream_id, flags, _, seq, ack, rwnd, length, checksum = struct.unpack_from(HEADER_FORMAT, data)
    payload = data[HEADER_SIZE:]
    if len(payload) != length:
        raise ValueError('length mismatch')
    if internet_checksum(data[:HEADER_SIZE - 2] + b'\x00\x00' + payload) != checksum:
        raise ValueError('checksum mismatch')
    return Segment(stream_id, flags, seq, ack, rwnd, payload)


def encode_sack(blocks):
    if len(blocks) > MAX_SACK_BLOCKS:
        raise ValueError('too many SACK blocks')
    return b''.join(SACK_BLOCK.pack(start, end) for start, end in blocks)


def decode_sack(payload):
    if len(payload) % SACK_BLOCK.size:
        raise ValueError('bad SACK payload')
    return [SACK_BLOCK.unpack_from(payload, i) for i in range(0, len(payload), SACK_BLOCK.size)]
