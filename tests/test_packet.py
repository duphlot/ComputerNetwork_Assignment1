import unittest

from src.common.messages import MSG_BYE, MSG_CHAT_BROADCAST, MessageDecoder, encode_message
from src.common.packet import (FLAG_ACK, FLAG_FIN, HEADER_SIZE, MSS, Segment, decode_sack,
                               decode_segment, encode_sack, encode_segment, internet_checksum)
from src.common.transport.rtt import INITIAL_RTO, RttEstimator


class SegmentTests(unittest.TestCase):
    def test_roundtrip(self):
        s = Segment(3, FLAG_ACK | FLAG_FIN, seq=1000, ack=50, rwnd=4096, payload=b'hello')
        self.assertEqual(decode_segment(encode_segment(s)), s)

    def test_header_size(self):
        self.assertEqual(HEADER_SIZE, 20)

    def test_corruption_detected(self):
        raw = bytearray(encode_segment(Segment(1, seq=1, payload=b'abc')))
        raw[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            decode_segment(bytes(raw))

    def test_truncated_and_oversized(self):
        with self.assertRaises(ValueError):
            decode_segment(b'\x01\x02')
        with self.assertRaises(ValueError):
            encode_segment(Segment(1, payload=b'x' * (MSS + 1)))

    def test_checksum_verifies_to_zero(self):
        data = b'\x45\x00\x00\x1c\xab\xcd'
        checksum = internet_checksum(data)
        self.assertEqual(internet_checksum(data + checksum.to_bytes(2, 'big')), 0)

    def test_sack(self):
        blocks = [(2000, 3000), (4000, 4500)]
        self.assertEqual(decode_sack(encode_sack(blocks)), blocks)
        with self.assertRaises(ValueError):
            decode_sack(b'\x00' * 5)


class RttTests(unittest.TestCase):
    def test_ewma(self):
        rtt = RttEstimator()
        self.assertEqual(rtt.timeout_interval(), INITIAL_RTO)
        rtt.update(0.100)
        rtt.update(0.200)
        self.assertAlmostEqual(rtt.estimated_rtt, 0.1125)
        self.assertAlmostEqual(rtt.dev_rtt, 0.75 * 0.05 + 0.25 * 0.1)
        self.assertAlmostEqual(rtt.timeout_interval(), rtt.estimated_rtt + 4 * rtt.dev_rtt)


class MessageTests(unittest.TestCase):
    def test_fragmented_stream(self):
        data = encode_message(MSG_CHAT_BROADCAST, {'from': 'a', 'text': 'hi'}) + encode_message(MSG_BYE)
        decoder = MessageDecoder()
        out = []
        for i in range(len(data)):
            out += decoder.feed(data[i:i + 1])
        self.assertEqual(out, [(MSG_CHAT_BROADCAST, {'from': 'a', 'text': 'hi'}), (MSG_BYE, {})])

    def test_bad_length(self):
        with self.assertRaises(ValueError):
            MessageDecoder().feed(b'\x01\xff\xff\xff\xff')


if __name__ == '__main__':
    unittest.main()
