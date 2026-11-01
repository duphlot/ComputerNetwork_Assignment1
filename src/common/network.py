import socket
from random import choices

from src.common.constants import EPHEMERAL_PORT, LOOPBACK_IP, ROUTE_PROBE_IP, ROUTE_PROBE_PORT, TOKEN_LENGTH

def get_open_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", EPHEMERAL_PORT))
    port = s.getsockname()[1]
    s.close()
    return port

def get_host_default_interface_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
       s.connect((ROUTE_PROBE_IP, ROUTE_PROBE_PORT))
       ip = s.getsockname()[0]
    except Exception:
       ip = LOOPBACK_IP
    finally:
       s.close()
    return ip

def generate_token(k: int=TOKEN_LENGTH):
    return "".join(choices("0123456789abcdef", k=k))
