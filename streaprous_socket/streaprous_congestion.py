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
    SLOW_START = "SLOW_START"
    CONGESTION_AVOIDANCE = "CONGESTION_AVOIDANCE"
    FAST_RECOVERY = "FAST_RECOVERY"

    def __init__(self, initial_window=INITIAL_WINDOW , ssthresh = 64 * 1024):
        # cwnd = 1 MSS, ssthresh = 64 KB
        super().__init__(initial_window=float(initial_window))
        self.ssthresh = float(ssthresh)
        self.dup_ack_count = 0
        self.state = self.SLOW_START

    def on_ack(self, acked_bytes, rtt, now):
        """solve the event of receiving an ACK."""
        self.dup_ack_count = 0 #reset dup_ack = 0 

        if self.state == self.SLOW_START:
            self.window += MSS
            if self.window >= self.ssthresh:
                self.state = self.CONGESTION_AVOIDANCE

        elif self.state == self.CONGESTION_AVOIDANCE:
            self.window += (MSS * MSS) / self.window

        elif self.state == self.FAST_RECOVERY:
            self.window = self.ssthresh
            self.state = self.CONGESTION_AVOIDANCE

    def on_dup_ack(self, now):
        """solve the event of receiving a duplicate ACK."""
        if self.state == self.FAST_RECOVERY:
            self.window += MSS
        else:
            #Slow Start or Congestion Avoidance
            self.dup_ack_count += 1
            if self.dup_ack_count == 3:
                self.ssthresh = max(self.window / 2.0, float(MSS))
                self.window = self.ssthresh + 3 * MSS
                self.state = self.FAST_RECOVERY

    def on_loss(self, kind, now):
        """solve the event of packet loss (timeout)."""
        
        self.ssthresh = max(self.window / 2.0, float(MSS))
        self.window = float(1 * MSS)
        self.dup_ack_count = 0
        self.state = self.SLOW_START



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
