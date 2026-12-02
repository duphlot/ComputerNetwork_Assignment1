from streaprous_socket.streaprous_rtt import RttEstimator


def test_rtt():
    rtt = RttEstimator()
    print("no sample yet, rto =", rtt.timeout_interval())

    rtt.update(0.2)
    print("got 0.2s sample, estimated =", rtt.estimated_rtt, "rto =", rtt.timeout_interval())
    if rtt.estimated_rtt != 0.2:
        raise ValueError("wrong rtt")


test_rtt()
