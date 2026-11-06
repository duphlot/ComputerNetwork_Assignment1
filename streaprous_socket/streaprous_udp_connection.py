import queue
import socket
import threading
import time

from .streaprous_congestion import create_controller
from .streaprous_flow_control import Window
from .streaprous_packet import (
    FLAG_ACK,
    FLAG_SACK,
    MAX_SEGMENT_SIZE,
    Segment,
    decode_sack,
    decode_segment,
    encode_sack,
    encode_segment,
)
from .streaprous_reliability import (
    LOSS_TRIPLE_DUP_ACK,
    SelectiveRepeatReceiver,
    SelectiveRepeatSender,
)


class Stream:
    def __init__(self, capacity):
        self.sender = SelectiveRepeatSender()
        self.receiver = SelectiveRepeatReceiver(capacity)
        self.flow = Window(capacity)
        self.error = None


class Connection:
    def __init__(self, local_addr=None, peer_addr=None, congestion="reno",
                 link=None, capacity=65536, tick=0.05, sock=None,
                 on_close=None):
        self.owns_socket = sock is None
        if sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(local_addr)
            sock.settimeout(tick)
        self.sock = sock
        self.local_addr = self.sock.getsockname()
        self.on_close = on_close
        self.peer_addr = peer_addr
        self.congestion = create_controller(congestion)
        self.link = link
        self.capacity = capacity
        self.tick = tick
        self.streams = {}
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

    def connect(self, peer_addr):
        self.peer_addr = peer_addr

    def stream(self, stream_id):
        with self.lock:
            if stream_id not in self.streams:
                self.streams[stream_id] = Stream(self.capacity)
            return self.streams[stream_id]

    def send(self, stream_id, data):
        with self.lock:
            state = self.stream(stream_id)
            self.check(state)
            state.sender.write(data)
            self.pump(stream_id, state)

    def recv(self, stream_id, max_bytes=65536, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.readable:
            state = self.stream(stream_id)
            while True:
                data = state.receiver.read(max_bytes)
                if data:
                    self.send_ack(stream_id, state)
                    return data
                self.check(state)
                if not self.running:
                    return b""
                remaining = None
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return b""
                self.readable.wait(remaining)

    def recv_exact(self, stream_id, size, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        chunks = []
        received = 0
        while received < size:
            remaining = None
            if deadline is not None:
                remaining = max(0, deadline - time.monotonic())
            chunk = self.recv(stream_id, size - received, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            received += len(chunk)
        return b"".join(chunks)

    def flush(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self.lock:
                idle = all(
                    not state.sender.pending and not state.sender.unacked
                    for state in self.streams.values()
                )
                for state in self.streams.values():
                    self.check(state)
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
        if self.on_close:
            self.on_close(self)

    def check(self, state):
        if state.error is not None:
            raise ConnectionError(str(state.error))

    def in_flight(self):
        return sum(
            state.sender.bytes_in_flight() for state in self.streams.values()
        )

    def room(self, state):
        congestion_room = max(
            0, self.congestion.cwnd() - self.in_flight()
        )
        flow_room = state.flow.allowed(state.sender.bytes_in_flight())
        return min(congestion_room, flow_room)

    def resend_bytes(self, state):
        return sum(
            len(record["data"])
            for record in state.sender.unacked.values()
            if record["due"]
        )

    def pump(self, stream_id, state):
        now = time.monotonic()
        if state.flow.rwnd == 0:
            return
        window = self.room(state) + self.resend_bytes(state)
        for seq, data in state.sender.next_segments(window, now):
            self.congestion.on_sent(len(data), now)
            self.transmit(Segment(stream_id, seq=seq, payload=data))

    def transmit(self, segment):
        if self.peer_addr is None:
            return
        data = encode_segment(segment)
        outputs = self.link(data) if self.link else [data]
        for output in outputs:
            try:
                self.sock.sendto(output, self.peer_addr)
            except OSError:
                return

    def send_ack(self, stream_id, state):
        blocks = state.receiver.sack_blocks()
        flags = FLAG_ACK | (FLAG_SACK if blocks else 0)
        self.transmit(Segment(
            stream_id, flags,
            ack=state.receiver.ack(),
            rwnd=max(0, state.receiver.rwnd()),
            payload=encode_sack(blocks),
        ))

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
            segment = decode_segment(data)
        except ValueError:
            return
        with self.lock:
            if self.peer_addr is None:
                self.peer_addr = addr
            elif addr != self.peer_addr:
                return
            state = self.stream(segment.stream_id)
            if segment.has(FLAG_ACK):
                self.read_ack(segment, state)
            else:
                self.read_data(segment, state)

    def read_data(self, segment, state):
        state.receiver.on_segment(segment.seq, segment.payload)
        self.send_ack(segment.stream_id, state)
        self.readable.notify_all()

    def read_ack(self, segment, state):
        try:
            sack = []
            if segment.has(FLAG_SACK):
                sack = decode_sack(segment.payload)
        except ValueError:
            return
        now = time.monotonic()
        state.flow.on_rwnd(segment.rwnd)
        result = state.sender.on_ack(segment.ack, sack, now)
        if result.acked_bytes:
            self.congestion.on_ack(result.acked_bytes, result.rtt_sample, now)
        if result.is_dup:
            self.congestion.on_dup_ack(now)
        if result.triple_dup:
            self.congestion.on_loss(LOSS_TRIPLE_DUP_ACK, now)
        self.pump(segment.stream_id, state)

    def timer_loop(self):
        while self.running:
            time.sleep(self.tick)
            with self.lock:
                for stream_id, state in list(self.streams.items()):
                    self.step(stream_id, state)

    def step(self, stream_id, state):
        if state.error is not None:
            return
        now = time.monotonic()
        try:
            kind = state.sender.on_timeout(now)
        except TimeoutError as error:
            state.error = error
            self.readable.notify_all()
            return
        if kind:
            self.congestion.on_loss(kind, now)
        waiting = state.sender.pending or state.sender.unacked
        if waiting and state.flow.probe_due(now):
            self.transmit(Segment(stream_id, seq=state.sender.next_seq))
        self.pump(stream_id, state)


class Listener:
    def __init__(self, host, port, congestion="reno", capacity=65536,
                 link=None, tick=0.05):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(tick)
        self.local_addr = self.sock.getsockname()
        self.congestion = congestion
        self.capacity = capacity
        self.link = link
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

    def drop(self, connection):
        with self.lock:
            if self.connections.get(connection.peer_addr) is connection:
                del self.connections[connection.peer_addr]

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
                decode_segment(data)
            except ValueError:
                return None
            connection = Connection(
                peer_addr=addr, congestion=self.congestion,
                link=self.link, capacity=self.capacity, tick=self.tick,
                sock=self.sock, on_close=self.drop,
            )
            self.connections[addr] = connection
        self.backlog.put((connection, addr))
        return connection
