import argparse

from src.common.constants import DEFAULT_SERVER_PORT
from src.common.network import get_host_default_interface_ip
from src.server.server import Server

if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog='Server')
    parser.add_argument('--ip', default=get_host_default_interface_ip())
    parser.add_argument('--port', type=int, default=DEFAULT_SERVER_PORT)
    args = parser.parse_args()
    Server(args.ip, args.port).run()
