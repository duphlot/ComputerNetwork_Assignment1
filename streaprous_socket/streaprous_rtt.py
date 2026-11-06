ALPHA = 0.125
BETA = 0.25
INITIAL_RTO = 1.0
MIN_RTO = 0.05
MAX_RTO = 60.0


class RttEstimator:
    def __init__(self):
        self.estimated_rtt = None
        self.dev_rtt = 0.0

    def update(self, sample_rtt):
        if self.estimated_rtt is None:
            self.estimated_rtt = sample_rtt
            self.dev_rtt = sample_rtt / 2
            return
        self.dev_rtt = (1 - BETA) * self.dev_rtt + BETA * abs(sample_rtt - self.estimated_rtt)
        self.estimated_rtt = (1 - ALPHA) * self.estimated_rtt + ALPHA * sample_rtt

    def timeout_interval(self):
        if self.estimated_rtt is None:
            return INITIAL_RTO
        return min(MAX_RTO, max(MIN_RTO, self.estimated_rtt + 4 * self.dev_rtt))
