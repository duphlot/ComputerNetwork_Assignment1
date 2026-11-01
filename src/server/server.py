from .state import ServerState
from src.common.messages import (MSG_AUTH_ERR, MSG_AUTH_OK, MSG_AUTH_REQ, MSG_BYE, MSG_ERROR)
from src.common.constants import DEFAULT_SERVER_PORT
from src.common.network import get_host_default_interface_ip


class Server:
    def __init__(self, ip: str = get_host_default_interface_ip(), port: int = DEFAULT_SERVER_PORT):
        self.ip = ip
        self.port = int(port)
        self.state = ServerState(ip, port)

    def handle_message(self, addr: tuple[str, int], msg_type: int, body: dict) -> list[tuple[int, dict]]:
        ip, port = addr
        if msg_type == MSG_AUTH_REQ:
            code, reason, token = self.state.authenticate(
                body.get("username", ""), body.get("password", ""), ip, port,
                register=bool(body.get("register")))
            if token is None:
                return [(MSG_AUTH_ERR, {"code": code, "reason": reason})]
            return [(MSG_AUTH_OK, {"token": token, "users": self.state.get_active_peer_list()})]
        if msg_type == MSG_BYE:
            self.state.disconnect_peer(ip, port)
            return []
        return [(MSG_ERROR, {"reason": f"unexpected message type {msg_type}"})]

    # wait to imple
    def run(self, ip: str | None = None, port: int | None = None):
        raise NotImplementedError
