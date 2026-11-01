LOSS_TRIPLE_DUP_ACK = 1
LOSS_TIMEOUT = 2


class AckResult:
    def __init__(self, acked_bytes=0, rtt_sample=None, is_dup=False, triple_dup=False):
        self.acked_bytes = acked_bytes
        self.rtt_sample = rtt_sample
        self.is_dup = is_dup
        self.triple_dup = triple_dup


class ReliableSender:
    def write(self, data):
        raise NotImplementedError

    def next_segments(self, window, now):
        raise NotImplementedError

    def on_ack(self, ack, sack, now):
        raise NotImplementedError

    def on_timeout(self, now):
        raise NotImplementedError

    def next_timeout(self):
        raise NotImplementedError

    def bytes_in_flight(self):
        raise NotImplementedError


class ReliableReceiver:
    def on_segment(self, seq, data):
        raise NotImplementedError

    def read(self, max_bytes):
        raise NotImplementedError

    def ack(self):
        raise NotImplementedError

    def sack_blocks(self):
        raise NotImplementedError

    def rwnd(self):
        raise NotImplementedError


class FlowController:
    def on_rwnd(self, rwnd):
        raise NotImplementedError

    def allowed(self, bytes_in_flight):
        raise NotImplementedError

    def probe_due(self, now):
        raise NotImplementedError


class CongestionController:
    def cwnd(self):
        raise NotImplementedError

    def pacing_rate(self):
        return None

    def on_sent(self, size, now):
        raise NotImplementedError

    def on_ack(self, acked_bytes, rtt, now):
        raise NotImplementedError

    def on_dup_ack(self, now):
        raise NotImplementedError

    def on_loss(self, kind, now):
        raise NotImplementedError


class Stream:
    def send(self, data, end=False):
        raise NotImplementedError

    def recv(self, max_bytes=65536):
        raise NotImplementedError


class Connection:
    def open_stream(self, stream_id=None):
        raise NotImplementedError

    def accept_stream(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError
