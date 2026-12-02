class Window:
    def __init__(self, initial_rwnd=65536, probe_interval=0.5):
        self.rwnd = initial_rwnd
        self.probe_interval = probe_interval
        self.last_probe = None

    def on_rwnd(self, rwnd):
        self.rwnd = rwnd
        if rwnd > 0:
            self.last_probe = None

    def allowed(self, bytes_in_flight):
        return max(0, self.rwnd - bytes_in_flight)

    def probe_due(self, now):
        if self.rwnd > 0:
            return False
        if self.last_probe is None:
            self.last_probe = now
            return True
        if now - self.last_probe >= self.probe_interval:
            self.last_probe = now
            return True
        return False
