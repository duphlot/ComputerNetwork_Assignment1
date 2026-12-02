from streaprous_socket.streaprous_raw_connection import (
    build_sack_option, build_tcp_packet, parse_sack_option,
)

blocks = [(100, 200)]
opt = build_sack_option(blocks, base=0)
pkt = build_tcp_packet("10.0.0.1", "10.0.0.2", 1234, 80, 0, 0, ack=1, options=opt)

got = parse_sack_option(pkt, base=0)
print("sent sack", blocks, "-> parsed", got)
if got != blocks:
    raise ValueError("wrong sack")
