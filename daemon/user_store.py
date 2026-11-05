import hashlib
import hmac
import json
import os
import threading

USERS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db", "users.json")

DIGEST_SIZE = hashlib.new("sha256").digest_size
MISSING_USER_ENTRY = (bytes(16), bytes(DIGEST_SIZE))


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)


class UserStore:
    def __init__(self, path=USERS_PATH):
        self.path = path
        self.lock = threading.Lock()
        self.users = {}
        if os.path.exists(path):
            self.load()
        else:
            self.add("admin", "password")

    def load(self):
        with open(self.path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        with self.lock:
            self.users = {
                name: (bytes.fromhex(entry["salt"]), bytes.fromhex(entry["hash"]))
                for name, entry in raw.items()
            }

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with self.lock:
            raw = {
                name: {"salt": salt.hex(), "hash": digest.hex()}
                for name, (salt, digest) in self.users.items()
            }
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)

    def add(self, username, password):
        salt = os.urandom(16)
        digest = hash_password(password, salt)
        with self.lock:
            self.users[username] = (salt, digest)

    def verify(self, username, password):
        with self.lock:
            entry = self.users.get(username)
        salt, expected = entry if entry else MISSING_USER_ENTRY
        digest = hash_password(password, salt)
        return hmac.compare_digest(digest, expected) and entry is not None
