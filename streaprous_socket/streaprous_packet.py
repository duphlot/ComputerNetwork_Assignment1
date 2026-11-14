import struct
from collections import namedtuple
from .streaprous_raw_connection import checksum

HEADER_FORMAT = '!LLBHH'
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
MAX_SEGMENT_SIZE = 1200
MSS = MAX_SEGMENT_SIZE - HEADER_SIZE

ACK = 0x10
SACK = 0x20

SACK_BLOCK_FORMAT = '!LL'
MAX_SACK_BLOCKS = MSS // struct.calcsize(SACK_BLOCK_FORMAT)

segment = namedtuple('segment', [
    'seq',
    'ack_seq',
    'flags',
    'window',
    'payload'
])


def make_pkt(seq, ack_seq, payload=b'', ack=0, sack=0, window=0):
    if len(payload) > MSS:
        raise ValueError('payload exceeds MSS')
    flags = (sack << 5) + (ack << 4)
    window = min(window, 0xffff)
    draft_checksum = 0

    header_temp = struct.pack(HEADER_FORMAT,
        seq, ack_seq, flags, window, draft_checksum
    )

    segment_checksum = checksum(header_temp + payload)

    header = struct.pack(HEADER_FORMAT,
        seq, ack_seq, flags, window, segment_checksum
    )

    return header + payload


def corrupt(rcvpkt):
    if len(rcvpkt) < HEADER_SIZE:
        return True
    seq, ack_seq, flags, window, segment_checksum = struct.unpack(
        HEADER_FORMAT, rcvpkt[:HEADER_SIZE]
    )
    payload = rcvpkt[HEADER_SIZE:]

    header_temp = struct.pack(HEADER_FORMAT, seq, ack_seq, flags, window, 0)
    return checksum(header_temp + payload) != segment_checksum


def isACK(rcvpkt):
    flags = struct.unpack(HEADER_FORMAT, rcvpkt[:HEADER_SIZE])[2]
    return flags & ACK != 0


def extract(rcvpkt):
    seq, ack_seq, flags, window, _ = struct.unpack(
        HEADER_FORMAT, rcvpkt[:HEADER_SIZE]
    )
    return segment(seq, ack_seq, flags, window, rcvpkt[HEADER_SIZE:])


def build_sack(blocks):
    if len(blocks) > MAX_SACK_BLOCKS:
        raise ValueError('too many SACK blocks')
    return b''.join(struct.pack(SACK_BLOCK_FORMAT, start, end) for start, end in blocks)


def parse_sack(payload):
    size = struct.calcsize(SACK_BLOCK_FORMAT)
    if len(payload) % size:
        raise ValueError('bad SACK payload')
    return [struct.unpack(SACK_BLOCK_FORMAT, payload[i:i+size])
            for i in range(0, len(payload), size)]
