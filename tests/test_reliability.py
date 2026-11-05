import random
import unittest

from src.common.packet import MAX_SACK_BLOCKS, MSS
from src.common.transport.interfaces import LOSS_TIMEOUT
from src.common.transport.reliability import SelectiveRepeatReceiver, SelectiveRepeatSender
from src.common.transport.rtt import INITIAL_RTO

OUT_OF_ORDER_SEGMENTS = 5
ACK_DELAY = 0.01
ROUND_TIME = 0.5
MAX_ROUNDS = 50
OBSERVED_RETRIES = 5
TRANSFER_SEGMENTS = 6
RECEIVER_SEGMENTS = 3


class TestSelectiveRepeatSender(unittest.TestCase):
    def test_send_and_sack_and_timeout(self):
        s = SelectiveRepeatSender()
        s.write(b"a" * 1180 + b"b" * 1180 + b"c" * 640)
        self.assertEqual(s.next_segments(3000, 10),
                         [(0, b"a" * 1180), (1180, b"b" * 1180), (2360, b"c" * 640)])
        self.assertEqual(s.bytes_in_flight(), 3000)
        self.assertAlmostEqual(s.next_timeout(), 11)
        r = s.on_ack(1180, [(2360, 3000)], 10.2)
        self.assertEqual(r.acked_bytes, 1820)
        self.assertAlmostEqual(r.rtt_sample, 0.2)
        self.assertEqual(s.bytes_in_flight(), 1180)
        self.assertEqual(s.send_base, 1180)
        self.assertEqual(s.on_timeout(10.9), None)
        self.assertEqual(s.next_segments(3000, 10.9), [])
        self.assertEqual(s.on_timeout(11.01), LOSS_TIMEOUT)
        self.assertEqual(s.next_timeout(), None)
        self.assertEqual(s.next_segments(1180, 11.01), [(1180, b"b" * 1180)])
        self.assertEqual(s.on_ack(3000, [], 11.1).acked_bytes, 1180)
        self.assertEqual(s.bytes_in_flight(), 0)
        self.assertEqual(s.next_timeout(), None)

    def test_limited_window(self):
        s = SelectiveRepeatSender()
        s.write(b"x" * (MSS * 2 + 5))
        self.assertEqual(s.next_segments(100, 1), [(0, b"x" * 100)])
        self.assertEqual(s.next_segments(1200, 2), [(100, b"x" * MSS), (1280, b"x" * 20)])
        self.assertEqual(s.next_segments(10000, 3), [(1300, b"x" * 1065)])
        self.assertEqual(s.next_seq, MSS * 2 + 5)

    def test_duplicate_and_invalid_ack(self):
        s = SelectiveRepeatSender()
        s.write(b"abc")
        s.next_segments(3, 1)
        self.assertEqual(s.on_ack(999, [], 2).acked_bytes, 0)
        for n in range(3):
            result = s.on_ack(0, [], 2.1 + n)
            self.assertTrue(result.is_dup)
            self.assertEqual(result.triple_dup, n == 2)
        self.assertEqual(s.on_ack(3, [], 5).acked_bytes, 3)
        self.assertEqual(s.on_ack(0, [], 6).acked_bytes, 0)

    def test_partial_overlap(self):
        s = SelectiveRepeatSender()
        s.write(b"abcdefghij")
        s.next_segments(10, 0)
        self.assertEqual(s.on_ack(3, [(6, 8)], 0.1).acked_bytes, 5)
        self.assertEqual(s.bytes_in_flight(), 5)
        self.assertEqual(list(s.unacked), [3, 8])
        self.assertEqual(s.unacked[3]["data"], b"def")
        self.assertEqual(s.unacked[8]["data"], b"ij")
        self.assertEqual(s.on_ack(10, [], 0.2).acked_bytes, 5)

    def test_retry_and_no_budget(self):
        s = SelectiveRepeatSender(max_retries=1)
        s.write(b"x" * 10)
        s.next_segments(10, 0)
        self.assertEqual(s.on_timeout(1), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(0, 1), [])
        self.assertEqual(s.next_timeout(), None)
        self.assertEqual(s.next_segments(10, 1), [(0, b"x" * 10)])
        with self.assertRaises(TimeoutError):
            s.on_timeout(2)

    def test_sack_duplicate_overlap(self):
        s = SelectiveRepeatSender()
        s.write(b"1234567890")
        s.next_segments(10, 1)
        self.assertEqual(s.on_ack(2, [(4, 6), (5, 9)], 2).acked_bytes, 7)
        self.assertEqual(s.bytes_in_flight(), 3)
        self.assertEqual(s.on_ack(10, [], 3).acked_bytes, 3)

    def test_retransmission_with_smaller_window(self):
        s = SelectiveRepeatSender()
        s.write(b"x" * 1180)
        s.next_segments(1180, 0)
        self.assertEqual(s.on_timeout(1), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(100, 1), [(0, b"x" * 100)])
        self.assertEqual(s.bytes_in_flight(), 1180)
        self.assertEqual(s.unacked[100]["data"], b"x" * 1080)
        self.assertTrue(s.unacked[100]["due"])
        self.assertEqual(s.on_ack(100, [], 1.1).acked_bytes, 100)
        self.assertEqual(s.next_segments(100, 1.1), [(100, b"x" * 100)])

    def test_partial_ack_rtt_sample(self):
        s = SelectiveRepeatSender()
        s.write(b"abcdefghij")
        s.next_segments(10, 1)
        first = s.on_ack(3, [], 1.1)
        second = s.on_ack(6, [], 1.2)
        self.assertAlmostEqual(first.rtt_sample, 0.1)
        self.assertIsNone(second.rtt_sample)
        self.assertAlmostEqual(s.rtt.estimated_rtt, 0.1)

    def test_duplicate_ack_without_outstanding_data(self):
        s = SelectiveRepeatSender()
        s.write(b"abc")
        s.next_segments(3, 1)
        s.on_ack(3, [], 2)
        for _ in range(3):
            result = s.on_ack(3, [], 3)
            self.assertFalse(result.is_dup)
            self.assertFalse(result.triple_dup)
        self.assertEqual(s.dup_acks, 0)


class TestSelectiveRepeatReceiver(unittest.TestCase):
    def test_out_of_order_and_sack(self):
        r = SelectiveRepeatReceiver(capacity=4000)
        r.on_segment(0, b"a" * 1180)
        r.on_segment(2360, b"c" * 640)
        self.assertEqual(r.ack(), 1180)
        self.assertEqual(r.sack_blocks(), [(2360, 3000)])
        self.assertEqual(r.rwnd(), 4000 - 1820)
        self.assertEqual(r.read(1180), b"a" * 1180)
        self.assertEqual(r.ack(), 1180)
        r.on_segment(1180, b"b" * 1180)
        self.assertEqual(r.ack(), 3000)
        self.assertEqual(r.sack_blocks(), [])
        self.assertEqual(r.read(5000), b"b" * 1180 + b"c" * 640)
        self.assertEqual(r.rwnd(), 4000)

    def test_duplicates_and_partials(self):
        r = SelectiveRepeatReceiver(capacity=32)
        r.on_segment(10, b"klmnop")
        r.on_segment(13, b"nopqrst")
        r.on_segment(10, b"klmnop")
        self.assertEqual(r.sack_blocks(), [(10, 20)])
        self.assertEqual(r.rwnd(), 22)
        r.on_segment(0, b"abcdefghijkl")
        self.assertEqual(r.ack(), 20)
        self.assertEqual(r.read(32), b"abcdefghijklmnopqrst")
        r.on_segment(0, b"abcdefghijklmnopqrst")
        self.assertEqual(r.read(32), b"")
        self.assertEqual(r.rwnd(), 32)

    def test_first_received_bytes_win(self):
        r = SelectiveRepeatReceiver()
        r.on_segment(2, b"cd")
        r.on_segment(1, b"xyz")
        r.on_segment(0, b"a")
        self.assertEqual(r.read(10), b"axcd")

    def test_window_clipping_and_consumption(self):
        r = SelectiveRepeatReceiver(capacity=10)
        r.on_segment(8, b"123456")
        self.assertEqual(r.sack_blocks(), [(8, 10)])
        r.on_segment(0, b"abcdefgh")
        self.assertEqual(r.ack(), 10)
        self.assertEqual(r.rwnd(), 0)
        r.on_segment(10, b"zzzzz")
        self.assertEqual(r.ack(), 10)
        self.assertEqual(r.read(5), b"abcde")
        self.assertEqual(r.rwnd(), 5)
        r.on_segment(10, b"zzzzz")
        self.assertEqual(r.ack(), 15)
        self.assertEqual(r.read(100), b"fgh12zzzzz")
        self.assertEqual(r.rwnd(), 10)

    def test_invalid_capacity_and_empty(self):
        with self.assertRaises(ValueError):
            SelectiveRepeatReceiver(0)
        r = SelectiveRepeatReceiver(capacity=4)
        r.on_segment(5, b"x")
        r.on_segment(0, b"")
        self.assertEqual(r.read(-1), b"")
        self.assertEqual(r.ack(), 0)
        self.assertEqual(r.rwnd(), 4)

    def test_sack_merging_and_limit(self):
        r = SelectiveRepeatReceiver(capacity=1000)
        for n in range(1, 700, 2):
            r.on_segment(n, b"x")
        self.assertEqual(len(r.sack_blocks()), MAX_SACK_BLOCKS)
        self.assertEqual(r.sack_blocks()[0], (1, 2))
        r.on_segment(2, b"y")
        self.assertEqual(r.sack_blocks()[0], (1, 4))

    def test_sender_receiver_cooperation(self):
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver(capacity=4000)
        stream = b"a" * 1180 + b"b" * 1180 + b"c" * 640
        s.write(stream)
        a, b, c = s.next_segments(3000, 10)
        r.on_segment(*a)
        r.on_segment(*c)
        feedback = s.on_ack(r.ack(), r.sack_blocks(), 10.1)
        self.assertEqual(feedback.acked_bytes, 1820)
        self.assertEqual(s.bytes_in_flight(), 1180)
        s.on_timeout(11)
        self.assertEqual(s.next_segments(1180, 11), [b])
        r.on_segment(*b)
        self.assertEqual(r.ack(), 3000)
        self.assertEqual(r.read(4000), stream)
        s.on_ack(r.ack(), r.sack_blocks(), 11.2)
        self.assertEqual(s.bytes_in_flight(), 0)

    def test_randomized_reception(self):
        rng = random.Random(20261104)
        for _ in range(120):
            capacity = rng.randint(8, 50)
            stream = bytes((n * 41 + 7) % 256 for n in range(180))
            r = SelectiveRepeatReceiver(capacity=capacity)
            arrived = set()
            read_pos = 0
            for _ in range(200):
                seq = rng.randrange(0, 180)
                size = rng.randrange(1, 30)
                r.on_segment(seq, stream[seq : seq + size])
                arrived.update(
                    range(
                        max(seq, read_pos),
                        min(seq + size, 180, read_pos + capacity)
                    )
                )
                ack = 0
                while ack in arrived:
                    ack += 1
                self.assertEqual(r.ack(), ack)
                self.assertEqual(r.rwnd(), capacity - sum(n >= read_pos for n in arrived))
                expected_sack = []
                for n in sorted(n for n in arrived if n >= ack):
                    if expected_sack and expected_sack[-1][1] == n:
                        expected_sack[-1] = (expected_sack[-1][0], n + 1)
                    else:
                        expected_sack.append((n, n + 1))
                self.assertEqual(r.sack_blocks(), expected_sack[:MAX_SACK_BLOCKS])
                if rng.random() < 0.3:
                    count = rng.randint(1, capacity)
                    expected = stream[read_pos : min(ack, read_pos + count)]
                    self.assertEqual(r.read(count), expected)
                    read_pos += len(expected)


class TestKnownReliabilityIssues(unittest.TestCase):
    def send_with_first_segment_lost(self, count):
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver()
        s.write(bytes((count + 1) * MSS))
        segments = s.next_segments((count + 1) * MSS, 0)
        results = []
        for index, (seq, data) in enumerate(segments[1:], 1):
            r.on_segment(seq, data)
            results.append(s.on_ack(r.ack(), r.sack_blocks(), ACK_DELAY * index))
        return s, segments, results

    def test_retransmission_is_not_blocked_by_zero_window(self):
        s = SelectiveRepeatSender()
        s.write(bytes(4 * MSS))
        segments = s.next_segments(4 * MSS, 0)
        s.on_ack(0, [(MSS, 4 * MSS)], ACK_DELAY)
        retransmit_time = INITIAL_RTO + 1
        s.on_timeout(retransmit_time)
        self.assertEqual(s.next_segments(0, retransmit_time), [segments[0]])

    def test_transfer_completes_with_window_limited_by_receiver_space(self):
        capacity = RECEIVER_SEGMENTS * MSS
        stream = bytes(n % 251 for n in range(TRANSFER_SEGMENTS * MSS))
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver(capacity)
        s.write(stream)
        lost = {0}
        received = bytearray()
        rwnd = capacity
        now = 0.0
        for _ in range(MAX_ROUNDS):
            window = max(0, rwnd - s.bytes_in_flight())
            for seq, data in s.next_segments(window, now):
                if seq in lost:
                    lost.discard(seq)
                    continue
                r.on_segment(seq, data)
            received.extend(r.read(capacity))
            s.on_ack(r.ack(), r.sack_blocks(), now + ROUND_TIME)
            rwnd = r.rwnd()
            now += ROUND_TIME
            s.on_timeout(now)
            if len(received) == len(stream):
                break
        self.assertEqual(bytes(received), stream)

    def test_duplicate_acks_carrying_sack_are_counted(self):
        _, _, results = self.send_with_first_segment_lost(OUT_OF_ORDER_SEGMENTS)
        self.assertTrue(all(result.is_dup for result in results))
        self.assertTrue(any(result.triple_dup for result in results))

    def test_triple_duplicate_ack_retransmits_before_timeout(self):
        s, segments, _ = self.send_with_first_segment_lost(OUT_OF_ORDER_SEGMENTS)
        now = ACK_DELAY * OUT_OF_ORDER_SEGMENTS
        self.assertLess(now, INITIAL_RTO)
        self.assertEqual(s.next_segments(MSS, now), [segments[0]])

    def test_retransmission_timeout_doubles_after_each_retry(self):
        s = SelectiveRepeatSender(max_retries=OBSERVED_RETRIES + 1)
        s.write(bytes(MSS))
        s.next_segments(MSS, 0.0)
        intervals = []
        for _ in range(OBSERVED_RETRIES):
            deadline = s.next_timeout()
            s.on_timeout(deadline)
            s.next_segments(MSS, deadline)
            intervals.append(s.next_timeout() - deadline)
        for earlier, later in zip(intervals, intervals[1:]):
            self.assertAlmostEqual(later, earlier * 2)


if __name__ == "__main__":
    unittest.main()
