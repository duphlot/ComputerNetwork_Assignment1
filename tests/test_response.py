from daemon.response import Response

data = Response().assemble(200, b"hello", "text/plain")
print(data.decode())
if not data.startswith(b"HTTP/1.1 200 OK"):
    raise ValueError("wrong status")
