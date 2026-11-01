# Distributed Streaming-based Client-Server Collaboration Application

Chat and file transfer over a custom reliable streaming protocol built on raw UDP sockets.

## Features

### User Authentication and Discovery
- Login with username and password
- Server tracks connected users with their IP address and port
- Presence updates when a user joins or leaves
- Live list of active peers

### Streaming-based Messaging
- Broadcast (global chat)
- Unicast (private direct message)
- Messages and files travel on separate streams, so a slow file never delays chat

### Reliable File Transfer
- Files of any format and size
- Chunking and reassembly
- Integrity check with SHA-256
- Progress reporting

### Reliable Streaming Transport
- Three-way handshake and graceful close
- Sequence numbers, acknowledgements and retransmission of missing segments only
- Sliding window flow control driven by the receiver window
- Congestion control: Reno baseline, CUBIC and BBR
- No head-of-line blocking between streams

### Connection Resilience
- Timeouts and keepalive
- Handling of sudden client disconnects without crashing the server
- Graceful client exit

### Secure Data Transmission
- AES encryption of payloads
- Per-segment integrity with the Internet checksum

### User Interface
- HTTP-based web UI with client-side JavaScript
- Incoming messages, file transfer progress bars and active user list

### Scalability and Testing
- Server handles at least 10-20 concurrent clients
- Network simulation with packet loss, delay and reordering
- Multi-client tests on localhost

## Setup and Run

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.run_server --ip 127.0.0.1 --port 8000
python -m scripts.run_client --ip 127.0.0.1 --port 9000 --server-ip 127.0.0.1 --server-port 8000
```

The transport layer is not implemented yet, so the server and client scripts currently raise `NotImplementedError`.

Run each command in its own terminal. Start one client per terminal with a different `--port`.
