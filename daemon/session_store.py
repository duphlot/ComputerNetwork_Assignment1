import secrets
import threading
import time


class SessionStore:
    def __init__(self, ttl=3600, clock=time.monotonic):
        self.ttl = ttl
        self.clock = clock
        self.lock = threading.Lock()
        self.sessions = {}

    def create(self, username, ip=None, port=None):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.sessions[token] = {
                "username": username,
                "ip": ip,
                "port": port,
                "expires_at": self.clock() + self.ttl,
                "logged_in_at": time.time(),
            }
        return token

    def lookup(self, token):
        if not token:
            return None
        with self.lock:
            entry = self.sessions.get(token)
            if entry is None:
                return None
            if entry["expires_at"] <= self.clock():
                del self.sessions[token]
                return None
            return entry["username"]

    def online(self):
        with self.lock:
            now = self.clock()
            expired = [token for token, entry in self.sessions.items() if entry["expires_at"] <= now]
            for token in expired:
                del self.sessions[token]
            return [
                {"username": entry["username"], "ip": entry["ip"], "port": entry["port"], "logged_in_at": entry["logged_in_at"]}
                for entry in self.sessions.values()
            ]

    def destroy(self, token):
        with self.lock:
            self.sessions.pop(token, None)
