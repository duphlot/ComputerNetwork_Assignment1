from .streaprous_packet import MSS
from enum import Enum
INITIAL_WINDOW = 10 * MSS


class RenoState(Enum):
    SLOW_START = 1
    CONGESTION_AVOIDANCE = 2
    FAST_RECOVERY = 3
class Reno(Fixed):
    def __init__(self, initial_window=INITIAL_WINDOW , ssthresh = 64 * 1024):
        # cwnd = 1 MSS, ssthresh = 64 KB
        self.window = int(initial_window)
        self.ssthresh = int(ssthresh)
        self.dup_ack_count = 0
        self.state = RenoState.SLOW_START

    def on_ack(self, acked_bytes, rtt, now):
        """solve the event of receiving an ACK."""
        self.dup_ack_count = 0 #reset dup_ack = 0 

        if self.state == RenoState.SLOW_START:
            self.window += MSS
            if self.window >= self.ssthresh:
                self.state = RenoState.CONGESTION_AVOIDANCE

        elif self.state == RenoState.CONGESTION_AVOIDANCE:
            self.window += int(max((MSS * MSS) / self.window, 1))

        elif self.state == RenoState.FAST_RECOVERY:
            self.window = self.ssthresh
            self.state = RenoState.CONGESTION_AVOIDANCE

    def on_dup_ack(self, now):
        """solve the event of receiving a duplicate ACK."""
        if self.state == RenoState.FAST_RECOVERY:
            self.window += MSS 
        else:
            #Slow Start or Congestion Avoidance
            self.dup_ack_count += 1
            if self.dup_ack_count == 3:
                self.ssthresh = int(max(self.window / 2.0, 2 * MSS)) 
                self.window = self.ssthresh + 3 * MSS
                self.state = RenoState.FAST_RECOVERY

    def on_loss(self, now):
        """solve the event of packet loss (timeout)."""
        
        self.ssthresh = int(max(self.window / 2.0, 2 * MSS))
        self.window = int(1 * MSS)
        self.dup_ack_count = 0
        self.state = RenoState.SLOW_START
