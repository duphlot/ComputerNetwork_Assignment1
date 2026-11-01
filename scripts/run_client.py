import argparse

from src.client.gateway.gateway import Gateway
from src.client.gateway.state import ClientState
from src.common.network import get_host_default_interface_ip

if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog='Client')
    parser.add_argument('--ip', default=get_host_default_interface_ip())
    parser.add_argument('--port', type=int, default=9000)
    parser.add_argument('--server-ip', default=get_host_default_interface_ip())
    parser.add_argument('--server-port', type=int, default=8000)
    args = parser.parse_args()

    state = ClientState(args.ip, args.port, args.server_ip, args.server_port)
    Gateway(state).register()
