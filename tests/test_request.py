from daemon.request import Request

msg = "GET /get-list?x=1 HTTP/1.1\r\nCookie: session=abc\r\n\r\n"

req = Request()
req.prepare(msg, routes={})

print("path:", req.path, ", query:", req.query, ", cookies:", req.cookies)
if req.path != "/get-list" or req.cookies.get("session") != "abc":
    raise ValueError("parse failed")
