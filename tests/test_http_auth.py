import base64
import http
import http.client
import json
import socket
import threading
import time
import unittest

from apps import sampleapp
from daemon import auth
from daemon.backend import run_backend_standard
from daemon.httpadapter import HttpAdapter
from daemon.request import Request

USERNAME = "alice"
PASSWORD = "wonderland"
OTHER_USERNAME = "bob"
OTHER_PASSWORD = "builder"
WRONG_PASSWORD = "looking-glass"
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "password"
LOGIN_PAGE = "/login.html"
SESSION_COOKIE_NAME = "session"
OK = http.HTTPStatus.OK
SEE_OTHER = http.HTTPStatus.SEE_OTHER
UNAUTHORIZED = http.HTTPStatus.UNAUTHORIZED
NOT_FOUND = http.HTTPStatus.NOT_FOUND
SERVER_ERROR = http.HTTPStatus.INTERNAL_SERVER_ERROR
SERVER_STARTUP_SECONDS = 0.3
CLIENT_TIMEOUT_SECONDS = 5
LOCALHOST = "127.0.0.1"
JSON_BODY = b'{"ok": true}'
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
CLIENT_A = ("10.0.0.5", 5555)
CLIENT_B = ("10.0.0.6", 6666)
SALT = bytes(16)


class FakeConn:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = b""

    def recv(self, size):
        return self.chunks.pop(0) if self.chunks else b""

    def sendall(self, data):
        self.sent += data

    def close(self):
        pass


def raw_request(method, path, headers=None, body=""):
    lines = ["{} {} HTTP/1.1".format(method, path), "Host: localhost"]
    for key, value in (headers or {}).items():
        lines.append("{}: {}".format(key, value))
    if body:
        lines.append("Content-Length: {}".format(len(body.encode("utf-8"))))
    return "\r\n".join(lines) + "\r\n\r\n" + body


def parse_response(raw):
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("utf-8").split("\r\n")
    headers = {}
    for line in lines[1:]:
        key, _, value = line.partition(": ")
        headers[key.lower()] = value
    return int(lines[0].split()[1]), headers, body


def send(method, path, headers=None, body="", client=None, routes=None,
         split=False):
    routes = sampleapp.app.routes if routes is None else routes
    raw = raw_request(method, path, headers, body).encode("utf-8")
    head, separator, tail = raw.partition(b"\r\n\r\n")
    chunks = [head + separator, tail] if split else [raw]
    conn = FakeConn(chunks)
    adapter = HttpAdapter(LOCALHOST, 0, None, client, routes)
    adapter.handle_client(conn, client, routes)
    return parse_response(conn.sent)


def basic(username, password):
    pair = "{}:{}".format(username, password).encode()
    return "Basic " + base64.b64encode(pair).decode()


def login(username=USERNAME, password=PASSWORD, client=None, split=False):
    body = "username={}&password={}".format(username, password)
    return send("POST", "/login", FORM, body, client, split=split)


def cookie_of(headers):
    return {"Cookie": headers["set-cookie"].split(";")[0]}


def token_of(headers):
    return cookie_of(headers)["Cookie"].split("=", 1)[1]


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        auth.sessions.clear()
        for name, password in ((USERNAME, PASSWORD),
                               (OTHER_USERNAME, OTHER_PASSWORD)):
            auth.users[name] = (SALT, auth.hash_password(password, SALT))

    def tearDown(self):
        auth.sessions.clear()
        auth.users.pop(USERNAME, None)
        auth.users.pop(OTHER_USERNAME, None)


class TestPasswordStore(AuthTestCase):
    def test_correct_password_verifies(self):
        self.assertTrue(auth.verify_user(USERNAME, PASSWORD))

    def test_wrong_password_is_rejected(self):
        self.assertFalse(auth.verify_user(USERNAME, WRONG_PASSWORD))

    def test_unknown_user_is_rejected(self):
        self.assertFalse(auth.verify_user("nobody", PASSWORD))

    def test_password_is_not_stored_in_plain_text(self):
        salt, digest = auth.users[USERNAME]
        self.assertNotIn(PASSWORD.encode(), digest)
        self.assertNotIn(PASSWORD.encode(), salt)


class TestRequestParsing(unittest.TestCase):
    def prepare(self, headers=None):
        request = Request()
        request.prepare(raw_request("GET", "/index.html", headers), {})
        return request

    def test_cookies_are_parsed(self):
        request = self.prepare({"Cookie": "theme=dark; session=abc; lang=vi"})
        self.assertEqual(request.cookies["session"], "abc")
        self.assertEqual(request.cookies["theme"], "dark")

    def test_cookie_without_value_is_ignored(self):
        request = self.prepare({"Cookie": "session"})
        self.assertEqual(request.cookies, {})

    def test_basic_credentials_are_parsed(self):
        request = self.prepare({"Authorization": basic(USERNAME, PASSWORD)})
        self.assertEqual(request.auth, (USERNAME, PASSWORD))

    def test_password_may_contain_colon(self):
        request = self.prepare({"Authorization": basic(USERNAME, "a:b")})
        self.assertEqual(request.auth, (USERNAME, "a:b"))

    def test_malformed_basic_is_ignored(self):
        request = self.prepare({"Authorization": "Basic !!!not-base64!!!"})
        self.assertIsNone(request.auth)

    def test_other_scheme_is_ignored(self):
        request = self.prepare({"Authorization": "Bearer abc"})
        self.assertIsNone(request.auth)

    def test_missing_header_gives_no_auth(self):
        self.assertIsNone(self.prepare().auth)

    def test_query_string_is_stripped_from_path(self):
        request = Request()
        request.prepare(raw_request("GET", "/index.html?x=1"), {})
        self.assertEqual(request.path, "/index.html")


class TestSessions(AuthTestCase):
    def test_session_expires(self):
        _, headers, _ = login()
        token = token_of(headers)
        self.assertEqual(auth.session_user(token), USERNAME)
        auth.sessions[token]["expires_at"] = 0
        self.assertIsNone(auth.session_user(token))

    def test_unknown_token_is_rejected(self):
        self.assertIsNone(auth.session_user("forged"))


class TestLogin(AuthTestCase):
    def test_valid_login_sets_cookie_and_redirects(self):
        status, headers, _ = login()
        self.assertEqual(status, SEE_OTHER)
        self.assertIn(SESSION_COOKIE_NAME + "=", headers["set-cookie"])
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertEqual(headers["location"], "/index.html")

    def test_login_body_arriving_in_second_packet(self):
        status, headers, _ = login(split=True)
        self.assertEqual(status, SEE_OTHER)
        self.assertIn("set-cookie", headers)

    def test_wrong_password_returns_401_without_cookie(self):
        status, headers, _ = login(password=WRONG_PASSWORD)
        self.assertEqual(status, UNAUTHORIZED)
        self.assertNotIn("set-cookie", headers)

    def test_unknown_user_returns_401(self):
        status, _, _ = login(username="nobody")
        self.assertEqual(status, UNAUTHORIZED)

    def test_missing_fields_return_401(self):
        status, _, _ = send("POST", "/login", body="")
        self.assertEqual(status, UNAUTHORIZED)

    def test_json_login_is_accepted(self):
        body = '{"username": "%s", "password": "%s"}' % (USERNAME, PASSWORD)
        status, headers, _ = send(
            "POST", "/login", {"Content-Type": "application/json"}, body
        )
        self.assertEqual(status, SEE_OTHER)
        self.assertIn("set-cookie", headers)

    def test_malformed_json_login_returns_401(self):
        status, _, _ = send(
            "POST", "/login", {"Content-Type": "application/json"}, "{bad"
        )
        self.assertEqual(status, UNAUTHORIZED)


class TestProtectedPages(AuthTestCase):
    def session_header(self):
        _, headers, _ = login()
        return cookie_of(headers)

    def test_page_without_credentials_redirects_to_login(self):
        status, headers, _ = send("GET", "/index.html")
        self.assertEqual(status, SEE_OTHER)
        self.assertEqual(headers["location"], LOGIN_PAGE)

    def test_root_path_is_protected(self):
        status, headers, _ = send("GET", "/")
        self.assertEqual(status, SEE_OTHER)
        self.assertEqual(headers["location"], LOGIN_PAGE)

    def test_login_page_is_public(self):
        status, _, body = send("GET", LOGIN_PAGE)
        self.assertEqual(status, OK)
        self.assertIn(b"<form", body)

    def test_page_with_valid_cookie_is_served(self):
        status, _, body = send("GET", "/index.html", self.session_header())
        self.assertEqual(status, OK)
        self.assertIn(b"bksysnet", body)

    def test_forged_cookie_is_rejected(self):
        cookie = {"Cookie": SESSION_COOKIE_NAME + "=forged"}
        status, _, _ = send("GET", "/index.html", cookie)
        self.assertEqual(status, SEE_OTHER)

    def test_cookie_among_other_cookies_is_found(self):
        cookie = self.session_header()["Cookie"]
        headers = {"Cookie": "theme=dark; {}; lang=vi".format(cookie)}
        status, _, _ = send("GET", "/index.html", headers)
        self.assertEqual(status, OK)

    def test_valid_basic_auth_is_accepted(self):
        headers = {"Authorization": basic(USERNAME, PASSWORD)}
        status, _, _ = send("GET", "/index.html", headers)
        self.assertEqual(status, OK)

    def test_wrong_basic_auth_gets_challenge(self):
        headers = {"Authorization": basic(USERNAME, WRONG_PASSWORD)}
        status, response, _ = send("GET", "/index.html", headers)
        self.assertEqual(status, UNAUTHORIZED)
        self.assertIn("Basic", response["www-authenticate"])

    def test_malformed_basic_auth_gets_challenge(self):
        headers = {"Authorization": "Basic !!!not-base64!!!"}
        status, _, _ = send("GET", "/index.html", headers)
        self.assertEqual(status, UNAUTHORIZED)

    def test_logout_invalidates_session(self):
        header = self.session_header()
        status, headers, _ = send("POST", "/logout", header)
        self.assertEqual(status, SEE_OTHER)
        self.assertIn("Max-Age=0", headers["set-cookie"])
        status, _, _ = send("GET", "/index.html", header)
        self.assertEqual(status, SEE_OTHER)

    def test_query_string_does_not_bypass_protection(self):
        status, _, _ = send("GET", "/index.html?next=/login.html")
        self.assertEqual(status, SEE_OTHER)

    def test_unknown_page_with_login_is_not_found(self):
        status, _, _ = send("GET", "/missing.html", self.session_header())
        self.assertEqual(status, NOT_FOUND)


class TestOnlineUsers(AuthTestCase):
    def online(self, headers):
        status, _, body = send("GET", "/online", headers)
        return status, json.loads(body)

    def test_login_records_ip_and_port(self):
        _, headers, _ = login(client=CLIENT_A)
        status, users = self.online(cookie_of(headers))
        self.assertEqual(status, OK)
        self.assertEqual(
            [(u["username"], u["ip"], u["port"]) for u in users],
            [(USERNAME, *CLIENT_A)],
        )

    def test_two_users_are_both_listed(self):
        _, first, _ = login(client=CLIENT_A)
        login(OTHER_USERNAME, OTHER_PASSWORD, CLIENT_B)
        _, users = self.online(cookie_of(first))
        names = sorted(u["username"] for u in users)
        self.assertEqual(names, [USERNAME, OTHER_USERNAME])

    def test_failed_login_is_not_listed(self):
        _, headers, _ = login(client=CLIENT_A)
        login(OTHER_USERNAME, WRONG_PASSWORD, CLIENT_B)
        _, users = self.online(cookie_of(headers))
        self.assertEqual([u["username"] for u in users], [USERNAME])

    def test_logout_removes_user(self):
        _, alice, _ = login(client=CLIENT_A)
        _, bob, _ = login(OTHER_USERNAME, OTHER_PASSWORD, CLIENT_B)
        send("POST", "/logout", cookie_of(bob))
        _, users = self.online(cookie_of(alice))
        self.assertEqual([u["username"] for u in users], [USERNAME])

    def test_expired_session_is_removed(self):
        _, alice, _ = login(client=CLIENT_A)
        _, bob, _ = login(OTHER_USERNAME, OTHER_PASSWORD, CLIENT_B)
        auth.sessions[token_of(alice)]["expires_at"] = 0
        _, users = self.online(cookie_of(bob))
        self.assertEqual([u["username"] for u in users], [OTHER_USERNAME])

    def test_online_requires_login(self):
        status, headers, _ = send("GET", "/online")
        self.assertEqual(status, UNAUTHORIZED)
        self.assertIn("www-authenticate", headers)

    def test_online_accepts_basic_auth(self):
        status, _ = self.online({"Authorization": basic(USERNAME, PASSWORD)})
        self.assertEqual(status, OK)

    def test_missing_client_address_is_recorded_as_none(self):
        _, headers, _ = login()
        _, users = self.online(cookie_of(headers))
        self.assertEqual((users[0]["ip"], users[0]["port"]), (None, None))

    def test_client_cannot_spoof_its_address(self):
        spoofed = dict(FORM, **{"X-Peer-Ip": "6.6.6.6", "X-Peer-Port": "1"})
        body = "username={}&password={}".format(USERNAME, PASSWORD)
        _, headers, _ = send("POST", "/login", spoofed, body, CLIENT_A)
        _, users = self.online(cookie_of(headers))
        self.assertEqual((users[0]["ip"], users[0]["port"]), CLIENT_A)

    def test_client_cannot_spoof_its_identity(self):
        status, _, _ = send("GET", "/online", {"X-User": USERNAME})
        self.assertEqual(status, UNAUTHORIZED)


class TestHooks(AuthTestCase):
    def test_bytes_result_is_sent_as_json(self):
        routes = {("GET", "/ping"): lambda headers, body: JSON_BODY}
        status, headers, body = send("GET", "/ping", routes=routes)
        self.assertEqual(status, OK)
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(body, JSON_BODY)

    def test_async_hook_runs(self):
        async def ping(headers, body):
            return {"ok": True}

        status, _, body = send("GET", "/ping", routes={("GET", "/ping"): ping})
        self.assertEqual(status, OK)
        self.assertEqual(body, JSON_BODY)

    def test_tuple_result_sets_status_and_headers(self):
        def moved(headers, body):
            return (303, {"Location": "/x"}, b"")

        routes = {("GET", "/moved"): moved}
        status, headers, _ = send("GET", "/moved", routes=routes)
        self.assertEqual(status, SEE_OTHER)
        self.assertEqual(headers["location"], "/x")

    def test_hook_error_returns_500(self):
        def boom(headers, body):
            raise RuntimeError("boom")

        status, _, _ = send("GET", "/boom", routes={("GET", "/boom"): boom})
        self.assertEqual(status, SERVER_ERROR)


def free_port():
    with socket.socket() as probe:
        probe.bind((LOCALHOST, 0))
        return probe.getsockname()[1]


class TestOverRealSocket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        thread = threading.Thread(
            target=run_backend_standard,
            args=(LOCALHOST, cls.port, sampleapp.app.routes),
            daemon=True,
        )
        thread.start()
        time.sleep(SERVER_STARTUP_SECONDS)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(
            LOCALHOST, self.port, timeout=CLIENT_TIMEOUT_SECONDS
        )
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = response.read()
        headers = {k.lower(): v for k, v in response.getheaders()}
        connection.close()
        return response.status, headers, payload

    def test_full_login_flow(self):
        status, _, _ = self.request("GET", "/index.html")
        self.assertEqual(status, SEE_OTHER)
        form = "username={}&password={}".format(
            DEFAULT_USERNAME, DEFAULT_PASSWORD
        )
        status, headers, _ = self.request("POST", "/login", form, FORM)
        self.assertEqual(status, SEE_OTHER)
        cookie = {"Cookie": headers["set-cookie"].split(";")[0]}
        status, _, body = self.request("GET", "/index.html", headers=cookie)
        self.assertEqual(status, OK)
        self.assertIn(b"bksysnet", body)
        status, _, body = self.request("GET", "/online", headers=cookie)
        users = json.loads(body)
        self.assertEqual(status, OK)
        self.assertEqual(users[-1]["username"], DEFAULT_USERNAME)
        self.assertEqual(users[-1]["ip"], LOCALHOST)
        self.assertGreater(users[-1]["port"], 0)

    def test_wrong_password_over_socket(self):
        form = "username={}&password={}".format(
            DEFAULT_USERNAME, WRONG_PASSWORD
        )
        status, headers, _ = self.request("POST", "/login", form, FORM)
        self.assertEqual(status, UNAUTHORIZED)
        self.assertNotIn("set-cookie", headers)


if __name__ == "__main__":
    unittest.main()
