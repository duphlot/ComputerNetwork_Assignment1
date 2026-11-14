from .streaprous_rtt import MAX_RTO, RttEstimator
from .streaprous_packet import MAX_SACK_BLOCKS, MSS

LOSS_TRIPLE_DUP_ACK = 1
LOSS_TIMEOUT = 2
MAX_RETRIES = 10


class AckResult:
    def __init__(self, acked_bytes=0, rtt_sample=None, is_dup=False, triple_dup=False):
        self.acked_bytes = acked_bytes
        self.rtt_sample = rtt_sample
        self.is_dup = is_dup
        self.triple_dup = triple_dup


class SelectiveRepeatSender:
    def __init__(self, max_retries=MAX_RETRIES):
        """Set up the send buffer, the table of unacked segments and the RTT estimator."""
        self.pending = bytearray()
        self.send_base = 0
        self.next_seq = 0
        self.unacked = {}
        self.rtt = RttEstimator()
        self.max_retries = max_retries
        self.dup_acks = 0

    def write(self, data):
        """Queue application bytes to be sent later."""
        self.pending.extend(data)

    def next_segments(self, window, now):
        """Pick the segments to send now, retransmissions first and then new data, within the given window."""
        if window < 0:
            raise ValueError("window must be non-negative")

        segments = []

        for seq, record in sorted(self.unacked.items()):
            if window == 0:
                break
            if not record["due"]:
                continue
            size = min(window, len(record["data"]))
            if size < len(record["data"]):
                remainder = record.copy()
                remainder["data"] = record["data"][size:]
                remainder["retransmitted"] = True
                self.unacked[seq + size] = remainder
                record["data"] = record["data"][:size]
            window -= size
            record["sent_at"] = now
            rto = self.rtt.timeout_interval() * (2 ** record["backoff"])
            record["deadline"] = now + min(MAX_RTO, rto)
            record["retries"] += 1
            record["retransmitted"] = True
            record["due"] = False
            segments.append((seq, record["data"]))

        while window > 0 and self.pending:
            size = min(window, MSS, len(self.pending))
            if self.next_seq + size > 0xFFFFFFFF:
                raise OverflowError("sequence numbers overflowed")
            seq = self.next_seq
            data = bytes(self.pending[:size])
            del self.pending[:size]
            self.unacked[seq] = {
                "data": data,
                "sent_at": now,
                "deadline": now + self.rtt.timeout_interval(),
                "retries": 0,
                "backoff": 0,
                "retransmitted": False,
                "rtt_sampled": False,
                "due": False,
            }
            self.next_seq += size
            window -= size
            segments.append((seq, data))

        return segments

    def on_ack(self, ack, sack, now):
        """Process a cumulative ACK plus SACK blocks: drop acked data, take an RTT sample, detect 3 duplicate ACKs."""
        result = AckResult()

        if ack < self.send_base or ack > self.next_seq:
            return result

        acked_ranges = [(0, ack)]
        for start, end in sack or []:
            start = max(start, ack)
            end = min(end, self.next_seq)
            if start < end:
                acked_ranges.append((start, end))

        acked_ranges.sort()
        remaining = {}
        rtt_sample = None
        prev_base = self.send_base

        for seq, record in sorted(self.unacked.items()):
            left = seq
            right = seq + len(record["data"])
            unacked_parts = []

            for start, end in acked_ranges:
                if end <= left:
                    continue
                if start >= right:
                    break
                if start > left:
                    unacked_parts.append((left, start))
                left = min(end, right)
                if left == right:
                    break

            if left < right:
                unacked_parts.append((left, right))

            unacked_bytes = 0
            for start, end in unacked_parts:
                unacked_bytes += end - start
            new_acked_bytes = len(record["data"]) - unacked_bytes
            result.acked_bytes += new_acked_bytes

            if (
                new_acked_bytes
                and rtt_sample is None
                and not record["retransmitted"]
                and not record["rtt_sampled"]
            ):
                elapsed = now - record["sent_at"]
                if elapsed > 0:
                    rtt_sample = elapsed
                    record["rtt_sampled"] = True

            for start, end in unacked_parts:
                rest = record.copy()
                rest["data"] = record["data"][start - seq : end - seq]
                remaining[start] = rest

        self.unacked = remaining
        self.send_base = ack

        result.is_dup = bool(self.unacked) and ack == prev_base
        if result.is_dup:
            self.dup_acks += 1
        else:
            self.dup_acks = 0

        result.triple_dup = self.dup_acks == 3
        if result.triple_dup:
            min_seq = min(self.unacked)
            if self.unacked[min_seq]["retries"] < self.max_retries:
                self.unacked[min_seq]["due"] = True

        result.rtt_sample = rtt_sample
        if rtt_sample is not None:
            self.rtt.update(rtt_sample)

        return result

    def on_timeout(self, now):
        """Mark segments whose timer expired as due for retransmission and back off their timeout."""
        expired = False
        for seq, record in self.unacked.items():
            if record["due"] or now < record["deadline"]:
                continue
            if record["retries"] >= self.max_retries:
                raise TimeoutError(f"segment {seq} exceeded retry limit")
            record["due"] = True
            record["backoff"] += 1
            expired = True
        return LOSS_TIMEOUT if expired else None

    def next_timeout(self):
        """Return the earliest deadline among unacked segments, or None if nothing is waiting."""
        deadlines = []
        for record in self.unacked.values():
            if not record["due"]:
                deadlines.append(record["deadline"])
        return min(deadlines) if deadlines else None

    def bytes_in_flight(self):
        """Return how many bytes are sent but not yet acknowledged."""
        total_bytes = 0
        for record in self.unacked.values():
            total_bytes += len(record["data"])
        return total_bytes


class SelectiveRepeatReceiver:
    def __init__(self, capacity=65536):
        """Set up the receive buffer with the given capacity."""
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self.rcv_next = 0
        self.read_pos = 0
        self.ready = bytearray()
        self.out_of_order = {}

    def on_segment(self, seq, data):
        """Store a received segment, buffering out-of-order data and releasing in-order data."""
        if not data:
            return

        start = max(seq, self.rcv_next)
        end = min(seq + len(data), self.read_pos + self.capacity)
        if start >= end:
            return

        curr = start
        new_chunks = []

        for saved_start, saved_data in sorted(self.out_of_order.items()):
            saved_end = saved_start + len(saved_data)
            if saved_end <= curr:
                continue
            if saved_start >= end:
                break
            if saved_start > curr:
                new_chunks.append((curr, bytes(data[curr - seq : saved_start - seq])))
            curr = max(curr, saved_end)
            if curr >= end:
                break

        if curr < end:
            new_chunks.append((curr, bytes(data[curr - seq : end - seq])))

        for pos, chunk in new_chunks:
            self.out_of_order[pos] = chunk

        while self.rcv_next in self.out_of_order:
            chunk = self.out_of_order.pop(self.rcv_next)
            self.ready.extend(chunk)
            self.rcv_next += len(chunk)

    def read(self, max_bytes):
        """Give the application up to max_bytes of in-order data and free that buffer space."""
        if max_bytes <= 0:
            return b""
        data = bytes(self.ready[:max_bytes])
        del self.ready[:max_bytes]
        self.read_pos += len(data)
        return data

    def ack(self):
        """Return the cumulative ACK number: the next byte expected."""
        return self.rcv_next

    def sack_blocks(self):
        """Return the byte ranges received out of order so the sender can skip them."""
        blocks = []
        for start, data in sorted(self.out_of_order.items()):
            end = start + len(data)
            if blocks and start <= blocks[-1][1]:
                blocks[-1] = (blocks[-1][0], max(blocks[-1][1], end))
            else:
                blocks.append((start, end))
        return blocks[:MAX_SACK_BLOCKS]

    def rwnd(self):
        """Return the free buffer space to advertise as the receive window."""
        buffered = len(self.ready) + sum(len(data) for data in self.out_of_order.values())
        return self.capacity - buffered
