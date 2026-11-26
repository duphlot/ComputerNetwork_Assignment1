import unittest

from streaprous_socket.streaprous_packet import MAX_SACK_BLOCKS, MSS
from streaprous_socket.streaprous_reliability import (
    LOSS_TIMEOUT,
    SelectiveRepeatReceiver,
    SelectiveRepeatSender,
)


class TestSelectiveRepeatSender(unittest.TestCase):
    def test_send_with_limited_window(self):
        s = SelectiveRepeatSender()
        s.write(b"x" * (MSS * 2 + 5))  # MSS = 1180
        self.assertEqual(s.next_segments(100, 1), [(0, b"x" * 100)])
        self.assertEqual(s.next_segments(1200, 2), [(100, b"x" * MSS), (1280, b"x" * 20)])
        self.assertEqual(s.next_segments(10000, 3), [(1300, b"x" * 1065)])
        self.assertEqual(s.next_seq, MSS * 2 + 5)

    def test_partial_ack_with_sack(self):
        s = SelectiveRepeatSender()
        s.write(b"0123456789")
        s.next_segments(10, 0)
        self.assertEqual(s.on_ack(2, [(6, 8)], 0.1).acked_bytes, 4)
        self.assertEqual(s.bytes_in_flight(), 6)
        self.assertEqual(list(s.unacked), [2, 8])
        self.assertEqual(s.unacked[2]["data"], b"2345")
        self.assertEqual(s.unacked[8]["data"], b"89")
        self.assertEqual(s.on_ack(10, [], 0.2).acked_bytes, 6)

    def test_overlapping_sack_ranges(self):
        s = SelectiveRepeatSender()
        s.write(b"0123456789")
        s.next_segments(10, 1)
        self.assertEqual(s.on_ack(2, [(4, 6), (5, 9)], 2).acked_bytes, 7)
        self.assertEqual(s.bytes_in_flight(), 3)
        self.assertEqual(list(s.unacked), [2, 9])
        self.assertEqual(s.on_ack(10, [], 3).acked_bytes, 3)

    def test_partial_ack_rtt_sample(self):
        s = SelectiveRepeatSender()
        s.write(b"1234567890")
        s.next_segments(10, 1)
        first = s.on_ack(1, [], 1.1)
        second = s.on_ack(2, [], 1.2)
        third = s.on_ack(3, [], 1.3)
        fourth = s.on_ack(4, [], 1.4)
        self.assertAlmostEqual(first.rtt_sample, 0.1)
        self.assertIsNone(second.rtt_sample)
        self.assertIsNone(third.rtt_sample)
        self.assertIsNone(fourth.rtt_sample)
        self.assertAlmostEqual(s.rtt.estimated_rtt, 0.1)

    def test_invalid_and_duplicate_ack(self):
        s = SelectiveRepeatSender()
        s.write(b"012")
        s.next_segments(3, 1)
        self.assertEqual(s.on_ack(999, [], 1.05).acked_bytes, 0)
        for n in range(3):
            result = s.on_ack(0, [], 1.1 + n * 0.1)
            self.assertTrue(result.is_dup)
            self.assertEqual(result.triple_dup, n == 2)
        self.assertEqual(s.on_ack(3, [], 1.4).acked_bytes, 3)
        self.assertEqual(s.on_ack(0, [], 1.5).acked_bytes, 0)
        s.write(b"3456789")
        s.next_segments(7, 2)
        for n in range(4):
            result = s.on_ack(7, [], 2.1 + n * 0.1)
            if n == 0:
                self.assertEqual(result.acked_bytes, 4)
                self.assertFalse(result.is_dup)
                self.assertFalse(result.triple_dup)
                continue
            self.assertTrue(result.is_dup)
            self.assertEqual(result.triple_dup, n == 3)
        self.assertEqual(s.on_ack(10, [], 2.5).acked_bytes, 3)
        self.assertEqual(s.on_ack(0, [], 2.6).acked_bytes, 0)

    def test_duplicate_ack_without_outstanding_data(self):
        s = SelectiveRepeatSender()
        s.write(b"012")
        s.next_segments(3, 1)
        s.on_ack(3, [], 2)
        self.assertEqual(s.bytes_in_flight(), 0)
        for _ in range(3):
            result = s.on_ack(3, [], 3)
            self.assertFalse(result.is_dup)
            self.assertFalse(result.triple_dup)
        self.assertEqual(s.dup_acks, 0)

    def test_send_and_sack_and_timeout(self):
        s = SelectiveRepeatSender()
        s.write(b"a" * 1180 + b"b" * 1180 + b"c" * 640)
        self.assertEqual(s.next_segments(3000, 10), [(0, b"a" * 1180), (1180, b"b" * 1180), (2360, b"c" * 640)])
        self.assertEqual(s.bytes_in_flight(), 3000)
        self.assertAlmostEqual(s.next_timeout(), 11)
        result = s.on_ack(1180, [(2360, 3000)], 10.2)
        self.assertEqual(result.acked_bytes, 1820)
        self.assertAlmostEqual(result.rtt_sample, 0.2)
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

    def test_retry_limit_and_zero_budget(self):
        s = SelectiveRepeatSender(max_retries=2)
        s.write(b"x" * 10)
        s.next_segments(10, 0)
        self.assertEqual(s.on_timeout(1), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(0, 1), [])
        self.assertEqual(s.next_timeout(), None)
        self.assertEqual(s.next_segments(10, 1), [(0, b"x" * 10)])
        self.assertIsNone(s.on_timeout(2))
        self.assertEqual(s.on_timeout(3), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(10, 3), [(0, b"x" * 10)])
        self.assertEqual(s.next_timeout(), 7)
        self.assertIsNone(s.on_timeout(6))
        with self.assertRaises(TimeoutError):
            s.on_timeout(7)

    def test_exponential_rto_backoff_cap(self):
        s = SelectiveRepeatSender(max_retries=7)
        s.write(b"x")
        s.next_segments(1, 0)
        for expected_rto in (2, 4, 8, 16, 32, 60, 60):
            deadline = s.next_timeout()
            self.assertEqual(s.on_timeout(deadline), LOSS_TIMEOUT)
            self.assertEqual(s.next_segments(1, deadline), [(0, b"x")])
            self.assertAlmostEqual(s.next_timeout() - deadline, expected_rto)


class TestSelectiveRepeatReceiver(unittest.TestCase):
    def test_out_of_order_and_sack(self):
        r = SelectiveRepeatReceiver(capacity=4000)
        r.on_segment(0, b"a" * 1180)
        r.on_segment(2360, b"c" * 640)
        self.assertEqual(r.ack(), 1180)
        self.assertEqual(r.sack_blocks(), [(2360, 3000)])
        self.assertEqual(r.rwnd(), 4000 - 1820)
        self.assertEqual(r.read(1180), b"a" * 1180)
        self.assertEqual(r.rwnd(), 4000 - 1820 + 1180)
        self.assertEqual(r.ack(), 1180)
        r.on_segment(1180, b"b" * 1180)
        self.assertEqual(r.ack(), 3000)
        self.assertEqual(r.sack_blocks(), [])
        self.assertEqual(r.read(5000), b"b" * 1180 + b"c" * 640)
        self.assertEqual(r.rwnd(), 4000)

    def test_first_received_bytes_win(self):
        r = SelectiveRepeatReceiver()
        r.on_segment(2, b"cd")
        r.on_segment(1, b"xyztw")
        r.on_segment(0, b"01234567")
        self.assertEqual(r.read(10), b"0xcdtw67")

    def test_duplicate_and_overlapping_segments(self):
        r = SelectiveRepeatReceiver(capacity=32)
        r.on_segment(10, b"klmnop")
        r.on_segment(13, b"abcdefg")
        r.on_segment(10, b"xyzt")
        self.assertEqual(r.sack_blocks(), [(10, 20)])
        self.assertEqual(r.rwnd(), 22)
        r.on_segment(0, b"abcdefghijkl")
        self.assertEqual(r.ack(), 20)
        self.assertEqual(r.sack_blocks(), [])
        self.assertEqual(r.read(32), b"abcdefghijklmnopdefg")
        r.on_segment(0, b"abcdefghijklmnopqrst")
        self.assertEqual(r.read(32), b"")
        self.assertEqual(r.rwnd(), 32)

    def test_receive_window_clipping_and_consumption(self):
        r = SelectiveRepeatReceiver(capacity=10)
        r.on_segment(8, b"89abcd")
        self.assertEqual(r.sack_blocks(), [(8, 10)])
        r.on_segment(0, b"01234567")
        self.assertEqual(r.ack(), 10)
        self.assertEqual(r.rwnd(), 0)
        r.on_segment(10, b"zzzzz")
        self.assertEqual(r.ack(), 10)
        self.assertEqual(r.read(5), b"01234")
        self.assertEqual(r.rwnd(), 5)
        r.on_segment(10, b"zzzzz")
        self.assertEqual(r.ack(), 15)
        self.assertEqual(r.read(100), b"56789zzzzz")
        self.assertEqual(r.rwnd(), 10)

    def test_invalid_inputs_and_empty_data(self):
        with self.assertRaises(ValueError):
            SelectiveRepeatReceiver(0)
        r = SelectiveRepeatReceiver(capacity=4)
        r.on_segment(5, b"x")
        r.on_segment(0, b"")
        self.assertEqual(r.read(-1), b"")
        self.assertEqual(r.read(0), b"")
        self.assertEqual(r.ack(), 0)
        self.assertEqual(r.rwnd(), 4)

    def test_sack_merging_and_limit(self):
        r = SelectiveRepeatReceiver(capacity=1000)
        for n in range(1, 2 * (MAX_SACK_BLOCKS + 1), 2):
            r.on_segment(n, b"x")
        self.assertEqual(len(r.sack_blocks()), MAX_SACK_BLOCKS)
        self.assertEqual(r.sack_blocks()[0], (1, 2))
        r.on_segment(2, b"y")
        self.assertEqual(r.sack_blocks()[0], (1, 4))


class TestSelectiveRepeatIntegration(unittest.TestCase):
    def test_loss_recovery_with_sack_and_timeout(self):
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver(capacity=4000)
        stream = b"a" * 1180 + b"b" * 1180 + b"c" * 640
        s.write(stream)
        a, b, c = s.next_segments(3000, 10)
        r.on_segment(*a)
        r.on_segment(*c)
        self.assertEqual(r.ack(), 1180)
        self.assertEqual(r.sack_blocks(), [(2360, 3000)])
        result = s.on_ack(r.ack(), r.sack_blocks(), 10.1)
        self.assertEqual(result.acked_bytes, 1820)
        self.assertEqual(s.bytes_in_flight(), 1180)
        self.assertEqual(s.on_timeout(11), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(1180, 11), [b])
        r.on_segment(*b)
        self.assertEqual(r.ack(), 3000)
        self.assertEqual(r.read(4000), stream)
        s.on_ack(r.ack(), r.sack_blocks(), 11.2)
        self.assertEqual(s.bytes_in_flight(), 0)

    def test_loss_recovery_with_sack_and_fast_retransmit(self):
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver()
        stream = b"a" * MSS + b"b" * MSS + b"c" * MSS + b"d" * MSS
        s.write(stream)
        a, b, c, d = s.next_segments(4 * MSS, 0)
        for n, segment in enumerate((b, c, d), 1):
            r.on_segment(*segment)
            result = s.on_ack(r.ack(), r.sack_blocks(), 0.1 * n)
            self.assertTrue(result.is_dup)
            self.assertEqual(result.triple_dup, n == 3)
            self.assertEqual(result.acked_bytes, MSS)
        self.assertEqual(r.ack(), 0)
        self.assertEqual(r.sack_blocks(), [(MSS, 4 * MSS)])
        self.assertEqual(s.bytes_in_flight(), MSS)
        self.assertIsNone(s.on_timeout(0.3))
        self.assertEqual(s.next_segments(MSS, 0.3), [a])
        self.assertEqual(s.unacked[0]["backoff"], 0)
        r.on_segment(*a)
        self.assertEqual(r.ack(), 4 * MSS)
        self.assertEqual(r.read(4 * MSS), stream)
        self.assertEqual(s.on_ack(r.ack(), r.sack_blocks(), 0.4).acked_bytes, MSS)
        self.assertEqual(s.bytes_in_flight(), 0)

    def test_transfer_with_limited_receiver_capacity(self):
        s = SelectiveRepeatSender()
        r = SelectiveRepeatReceiver(capacity=3 * MSS)
        stream = (b"a" * MSS + b"b" * MSS + b"c" * MSS + b"d" * MSS + b"e" * MSS + b"f" * MSS)
        s.write(stream)
        a, b, c = s.next_segments(3 * MSS, 0)
        r.on_segment(*b)
        r.on_segment(*c)
        result = s.on_ack(r.ack(), r.sack_blocks(), 0.1)
        self.assertEqual(result.acked_bytes, 2 * MSS)
        self.assertEqual(r.rwnd(), MSS)
        self.assertEqual(s.bytes_in_flight(), MSS)
        self.assertEqual(s.next_segments(0, 0.2), [])
        self.assertEqual(s.on_timeout(1), LOSS_TIMEOUT)
        self.assertEqual(s.next_segments(MSS, 1), [a])
        r.on_segment(*a)
        self.assertEqual(r.rwnd(), 0)
        self.assertEqual(r.read(3 * MSS), stream[:3 * MSS])
        s.on_ack(r.ack(), r.sack_blocks(), 1.1)
        self.assertEqual(s.bytes_in_flight(), 0)
        d, e, f = s.next_segments(3 * MSS, 1.2)
        r.on_segment(*d)
        r.on_segment(*e)
        r.on_segment(*f)
        self.assertEqual(r.read(3 * MSS), stream[3 * MSS:])
        s.on_ack(r.ack(), r.sack_blocks(), 1.3)
        self.assertEqual(s.bytes_in_flight(), 0)


if __name__ == "__main__":
    unittest.main()
