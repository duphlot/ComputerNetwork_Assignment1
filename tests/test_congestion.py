from streaprous_socket.streaprous_congestion import Reno, RenoState
from streaprous_socket.streaprous_reliability import MSS


def test_reno():
    reno = Reno()
    print("start, cwnd =", reno.window)

    reno.on_ack()
    print("got ack, cwnd =", reno.window, reno.state.name)

    reno.on_loss()
    print("lost packet, cwnd =", reno.window, reno.state.name)
    if reno.window != MSS:
        raise ValueError("wrong cwnd")


def test_dup_ack():
    reno = Reno(initial_window=10 * MSS)
    for i in range(3):
        reno.on_dup_ack()
        print("dup ack", i + 1, "cwnd =", reno.window, reno.state.name)
    print("ssthresh =", reno.ssthresh)
    if reno.state != RenoState.FAST_RECOVERY:
        raise ValueError("not fast recovery")


test_reno()
test_dup_ack()
