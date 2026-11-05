import base64
import binascii

from .session_store import SessionStore
from .user_store import UserStore


class Authenticator:
    def __init__(self, users=None, sessions=None):
        self.users = users if users is not None else UserStore()
        self.sessions = sessions if sessions is not None else SessionStore()

    def login(self, username, password, ip=None, port=None):
        if self.users.verify(username, password):
            return self.sessions.create(username, ip, port)
        return None

    def online_users(self):
        return self.sessions.online()

    def logout(self, token):
        self.sessions.destroy(token)

    def from_cookie(self, cookies):
        return self.sessions.lookup(cookies.get("session"))

    def from_basic(self, header):
        if not header:
            return None
        scheme, _, encoded = header.partition(" ")
        if scheme.lower() != "basic":
            return None
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
        username, separator, password = decoded.partition(":")
        if not separator or not self.users.verify(username, password):
            return None
        return username

    def identify(self, headers, cookies):
        return self.from_cookie(cookies) or self.from_basic(headers.get("authorization"))


authenticator = Authenticator()
