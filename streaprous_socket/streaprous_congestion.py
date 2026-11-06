from .streaprous_packet import MSS

INITIAL_WINDOW = 10 * MSS


class Fixed:
    def __init__(self, initial_window=INITIAL_WINDOW):
        self.window = initial_window

    def cwnd(self):
        return self.window

    def on_sent(self, size, now):
        pass

    def on_ack(self, acked_bytes, rtt, now):
        pass

    def on_dup_ack(self, now):
        pass

    def on_loss(self, kind, now):
        pass


class Reno(Fixed):
    pass


class Cubic(Fixed):
    pass


class Bbr(Fixed):
    pass


CONTROLLERS = {
    "reno": Reno,
    "cubic": Cubic,
    "bbr": Bbr,
}


def create_controller(name):
    return CONTROLLERS[name]()
