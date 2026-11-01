import threading
from time import time

class ClientState:
    def __init__(self, ip: str, port: int, server_ip: str, server_port: int):
        self.ip = ip
        self.port = int(port)

        self.server_ip = server_ip
        self.server_port = int(server_port)

        self.token: str | None = None
        self.username: str | None = None

        self.discoverable: bool = False
        self.messages: dict = {}
        self.messages_lock = threading.Lock()
        self.channels: dict = {}
        self.channels_lock = threading.Lock()
        self.message_noti: dict = {}
        self.channel_noti: dict = {}
        self.noti_lock = threading.Lock()

    def is_logged_in(self) -> bool:
        return self.token is not None

    # wait to imple
    def login(self, username: str, password: str) -> tuple[bool, str | None]:
        raise NotImplementedError

    # wait to imple
    def logout(self) -> bool:
        raise NotImplementedError

    # wait to imple
    def register(self, username: str, password: str) -> bool:
        raise NotImplementedError

    def join_channel_local(self, channel: str):
        with self.channels_lock:
            if channel not in self.channels:
                self.channels[channel] = []

    # wait to imple
    def send_channel(self, channel: str, content: str) -> tuple[bool, str]:
        raise NotImplementedError

    # wait to imple
    def create_private_channel(self, name: str):
        raise NotImplementedError

    # wait to imple
    def add_private_member(self, channel: str, username: str):
        raise NotImplementedError

    # wait to imple
    def get_private_channels(self):
        raise NotImplementedError
