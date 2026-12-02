from streaprous_socket.streaprous_reliability import (
    SelectiveRepeatReceiver, SelectiveRepeatSender,
)


def test_send():
    s = SelectiveRepeatSender()
    s.write(b"hello")
    print("send:", s.next_segments(window=100, now=0))

    s.on_ack(5, [], now=0.1)
    print("ack 5, in flight:", s.bytes_in_flight())
    if s.bytes_in_flight() != 0:
        raise ValueError("still in flight")


def test_timeout():
    s = SelectiveRepeatSender()
    s.write(b"hello")
    s.next_segments(window=100, now=0)
    print("deadline:", s.next_timeout())

    print("timeout at t=5:", s.timeout(now=5))
    resend = s.next_segments(window=100, now=5)
    print("resend:", resend)
    if resend != [(0, b"hello")]:
        raise ValueError("no resend")


def test_recv():
    r = SelectiveRepeatReceiver()
    r.on_segment(6, b"world")
    r.on_segment(0, b"hello ")
    data = r.read(100)
    print("read:", data)
    if data != b"hello world":
        raise ValueError("bad order")


test_send()
test_timeout()
test_recv()
