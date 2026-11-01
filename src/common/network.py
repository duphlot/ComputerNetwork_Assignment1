import socket
from random import choices

def get_open_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("",0))
    port = s.getsockname()[1]
    s.close()
    return port

def get_host_default_interface_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
       s.connect(('8.8.8.8',1))
       ip = s.getsockname()[0]
    except Exception:
       ip = '127.0.0.1'
    finally:
       s.close()
    return ip

def generate_token(k: int=8):
    return "".join(choices("0123456789abcdef", k=k))
