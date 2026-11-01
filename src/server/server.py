from .state import ServerState
from src.common.network import get_host_default_interface_ip


class Server:
    def __init__(self, ip: str = get_host_default_interface_ip(), port: int = 8000):
        self.ip = ip
        self.port = int(port)
        self.state = ServerState(ip, port)

    # wait to imple
    def run(self, ip: str | None = None, port: int | None = None):
        raise NotImplementedError
