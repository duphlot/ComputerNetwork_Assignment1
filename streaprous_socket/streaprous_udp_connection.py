import queue
import socket
import threading
import time

from .streaprous_congestion import Reno
from .streaprous_flow_control import Window
from .streaprous_packet import (
    ACK,
    MAX_SEGMENT_SIZE,
    SACK,
    build_sack,
    build_segment,
    parse_sack,
    parse_segment,
)
from .streaprous_reliability import (
    SelectiveRepeatReceiver,
    SelectiveRepeatSender,
)


class Connection:
    def __init__(self, local_addr=None, peer_addr=None, capacity=65536,
                 tick=0.05, sock=None):
        self.owns_socket = sock is None
        if sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(local_addr)
            sock.settimeout(tick)
        self.sock = sock
        self.local_addr = self.sock.getsockname()
        self.peer_addr = peer_addr
        self.sender = SelectiveRepeatSender()
        self.receiver = SelectiveRepeatReceiver(capacity)
        self.flow = Window(capacity)
        self.congestion = Reno()
        self.error = None
        self.tick = tick
        self.lock = threading.RLock()
        self.readable = threading.Condition(self.lock)
        self.running = True
        self.threads = [threading.Thread(target=self.timer_loop, daemon=True)]
        if self.owns_socket:
            self.threads.append(
                threading.Thread(target=self.read_loop, daemon=True)
            )
        for thread in self.threads:
            thread.start()

    def send(self, data):
        with self.lock:
            self.check()
            self.sender.write(data)
            self.pump()

    def recv(self, max_bytes=65536, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.readable:
            while True:
                data = self.receiver.read(max_bytes)
                if data:
                    self.send_ack()
                    return data
                self.check()
                if not self.running:
                    return b""
                remaining = None
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return b""
                self.readable.wait(remaining)

    def flush(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self.lock:
                self.check()
                idle = not self.sender.pending and not self.sender.unacked
            if idle:
                return True
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(self.tick)

    def close(self):
        self.running = False
        with self.readable:
            self.readable.notify_all()
        if self.owns_socket:
            self.sock.close()

    def check(self):
        if self.error is not None:
            raise ConnectionError(str(self.error))

    def pump(self):
        now = time.monotonic()
        if self.flow.rwnd == 0:
            return
        in_flight = self.sender.bytes_in_flight()
        congestion_room = max(0, self.congestion.window - in_flight)
        flow_room = self.flow.allowed(in_flight)
        resend = sum(
            len(record["data"])
            for record in self.sender.unacked.values()
            if record["due"]
        )
        window = min(congestion_room, flow_room) + resend
        for seq, data in self.sender.next_segments(window, now):
            self.transmit(seq, 0, data)

    def transmit(self, seq, ack_seq, payload=b'', ack=0, sack=0, window=0):
        if self.peer_addr is None:
            return
        try:
            self.sock.sendto(
                build_segment(seq, ack_seq, payload, ack, sack, window),
                self.peer_addr
            )
        except OSError:
            return

    def send_ack(self):
        blocks = self.receiver.sack_blocks()
        self.transmit(
            0, self.receiver.ack(), build_sack(blocks),
            ack=1, sack=1 if blocks else 0,
            window=max(0, self.receiver.rwnd())
        )

    def read_loop(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(MAX_SEGMENT_SIZE)
            except socket.timeout:
                continue
            except OSError:
                return
            self.read_datagram(data, addr)

    def read_datagram(self, data, addr):
        try:
            segment = parse_segment(data)
        except ValueError:
            return
        with self.lock:
            if self.peer_addr is None:
                self.peer_addr = addr
            elif addr != self.peer_addr:
                return
            if segment.flags & ACK:
                self.read_ack(segment)
            else:
                self.read_data(segment)

    def read_data(self, segment):
        self.receiver.on_segment(segment.seq, segment.payload)
        self.send_ack()
        self.readable.notify_all()

    def read_ack(self, segment):
        try:
            sack = []
            if segment.flags & SACK:
                sack = parse_sack(segment.payload)
        except ValueError:
            return
        now = time.monotonic()
        self.flow.on_rwnd(segment.window)
        result = self.sender.on_ack(segment.ack_seq, sack, now)
        if result.acked_bytes:
            self.congestion.on_ack(result.acked_bytes, result.rtt_sample, now)
        if result.is_dup:
            self.congestion.on_dup_ack(now)
        self.pump()

    def timer_loop(self):
        while self.running:
            time.sleep(self.tick)
            with self.lock:
                self.step()

    def step(self):
        if self.error is not None:
            return
        now = time.monotonic()
        try:
            kind = self.sender.on_timeout(now)
        except TimeoutError as error:
            self.error = error
            self.readable.notify_all()
            return
        if kind:
            self.congestion.on_loss(now)
        waiting = self.sender.pending or self.sender.unacked
        if waiting and self.flow.probe_due(now):
            self.transmit(self.sender.next_seq, 0)
        self.pump()


class Listener:
    def __init__(self, host, port, capacity=65536, tick=0.05):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(tick)
        self.local_addr = self.sock.getsockname()
        self.capacity = capacity
        self.tick = tick
        self.connections = {}
        self.lock = threading.Lock()
        self.backlog = queue.Queue()
        self.running = True
        self.thread = threading.Thread(target=self.read_loop, daemon=True)
        self.thread.start()

    def accept(self, timeout=None):
        try:
            return self.backlog.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        self.running = False
        with self.lock:
            connections = list(self.connections.values())
        for connection in connections:
            connection.close()
        self.sock.close()

    def read_loop(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(MAX_SEGMENT_SIZE)
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                connection = self.lookup(data, addr)
            except OSError:
                return
            if connection is not None:
                connection.read_datagram(data, addr)

    def lookup(self, data, addr):
        with self.lock:
            connection = self.connections.get(addr)
            if connection is not None:
                return connection
            try:
                parse_segment(data)
            except ValueError:
                return None
            connection = Connection(
                peer_addr=addr, capacity=self.capacity,
                tick=self.tick, sock=self.sock,
            )
            self.connections[addr] = connection
        self.backlog.put((connection, addr))
        return connection
