import hashlib
import hmac
import os
import threading
import time
from typing import Tuple, List, Dict, Any, Optional
from src.common.network import generate_token

class ServerState:
    def __init__(self, ip: str = "0.0.0.0", port: int = 8000):
        self.ip = ip
        self.port = int(port)
        
        self.accounts = []
        self.credentials: Dict[str, Tuple[bytes, bytes]] = {}
        
        self.auth_token_storage: List[str] = []
        self.auth_peer: Dict[str, Optional[str]] = {}
        self.token_username: Dict[str, Optional[str]] = {}
        self.username_peer: Dict[str, Optional[str]] = {}
        self.username_token: Dict[str, Optional[str]] = {}
        
        
        self.active_peers: Dict[str, Dict[str, Any]] = {}
        self.channels: Dict[str, List[str]] = {"Gaming": [], "Study": [], "Chat chit": []}
        self.peer_channels: Dict[str, List[str]] = {}

        self.private_channels: Dict[str, Dict[str, Any]] = {}

        self.lock = threading.Lock()
        self.health_check_running: bool = False
        self.health_thread: Optional[threading.Thread] = None

    @staticmethod
    def _hash_password(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)

    def _check_password(self, username: str, password: str) -> bool:
        record = self.credentials.get(username)
        if record is None:
            return False
        salt, digest = record
        return hmac.compare_digest(digest, self._hash_password(password, salt))

    def register_user(self, username: str, password: str) -> Tuple[int, str]:
        if not username or not password:
            return 400, "Missing username or password"
        with self.lock:
            if username in self.accounts:
                return 409, "Username already exists"
            self.accounts.append(username)
            salt = os.urandom(16)
            self.credentials[username] = (salt, self._hash_password(password, salt))
        return 200, "Registered"

    def login_user(self, username: str, password: str) -> Tuple[int, str, str | None]:
        if not username or not password:
            return 400, "Missing username or password", None
        if not self._check_password(username, password):
            return 401, "Invalid credentials", None
        with self.lock:
            if username in self.username_peer and self.username_peer[username]:
                return 403, "User already logged in elsewhere", None
            if username in self.username_token and self.username_token[username]:
                return 403, "User already logged in elsewhere", None
        token = self.create_session()
        with self.lock:
            self.token_username[token] = username
            self.username_token[username] = token
        return 200, "Logged in", token

    def _remove_peer(self, peer_key: str):
        peer_info = self.active_peers.pop(peer_key, None)
        uname = peer_info.get("username") if peer_info else None
        if uname:
            if self.username_peer.get(uname) == peer_key:
                self.username_peer.pop(uname, None)
            for channel, members in self.channels.items():
                if uname in members:
                    members.remove(uname)
            self.peer_channels.pop(uname, None)
        for channel_name, members in self.channels.items():
            if peer_key in members:
                members.remove(peer_key)
        
        self.peer_channels.pop(peer_key, None)
        
        tokens_to_clear = [token for token, key in self.auth_peer.items() if key == peer_key]
        for token in tokens_to_clear:
            self.auth_peer[token] = None


    def validate_token(self, token: str) -> bool:
        with self.lock:
            return token in self.auth_token_storage

    def create_session(self) -> str:
        auth_token = generate_token()
        with self.lock:
            while auth_token in self.auth_token_storage:
                auth_token = generate_token()
            
            self.auth_token_storage.append(auth_token)
            self.auth_peer[auth_token] = None
            self.token_username[auth_token] = None
        return auth_token

    def destroy_session(self, token: str) -> Tuple[bool, str]:
        msg = "No session token found"
        success = False
        
        with self.lock:
            peer_key = self.auth_peer.pop(token, None)
            username = self.token_username.pop(token, None)
            
            if token in self.auth_token_storage:
                self.auth_token_storage.remove(token)
                msg = "Logged out successful"
                success = True
            
            if peer_key:
                self._remove_peer(peer_key)
                print(f"[SERVER] Peer at {peer_key} removed due to logout")
            
            if username and self.username_token.get(username) == token:
                self.username_token.pop(username, None)
                
        return success, msg

    def handle_login(self, username: str, password: str):
        auth_token = self.create_session()

    def add_peer(self, token: str, ip: str, port: int, username: str | None = None) -> Tuple[bool, str, str]:
        key = f"{ip}:{port}"
        with self.lock:
            if username and username in self.username_peer and self.username_peer[username]:
                old_key = self.username_peer[username]
                if old_key:
                    self._remove_peer(old_key)
            self.auth_peer[token] = key
            self.active_peers[key] = {
                "ip": ip,
                "port": int(port),
                "auth_token": token,
                "username": username,
                "dead_counter": 0,
            }
            if username:
                self.username_peer[username] = key
        print(f"[SERVER] Peer at {key} submitted info")
        return True, f"Peer {key} discoverable", key

    def register_peer(self, token: str, ip: str, port: int) -> Tuple[int, str, str]:
        with self.lock:
            if token not in self.auth_token_storage:
                return 401, "Unauthorized", ""
            username = self.token_username.get(token)
            if not username:
                return 403, "Forbidden", ""
        success, msg, key = self.add_peer(token, ip, port, username=username)
        if not success and msg == "Username already has an active peer":
            return 409, msg, ""
        return (200 if success else 500), msg, key

    def deregister_peer(self, token: str, ip: str, port: int) -> Tuple[int, str]:
        key = f"{ip}:{port}"
        with self.lock:
            if key not in self.active_peers:
                return 404, "Peer not found"
            
            if self.active_peers[key].get("auth_token") != token:
                return 403, "Auth token mismatch - cannot revoke"
            
            self._remove_peer(key)
        
        print(f"[SERVER] Peer at {ip}:{port} revoked info")
        return 200, "Peer no longer discoverable"

    def get_active_peer_list(self) -> List[Dict[str, Any]]:
        with self.lock:
            return [
                {"ip": p["ip"], "port": p["port"], "username": p.get("username")}
                for p in self.active_peers.values()
            ]

    def get_public_channels(self) -> List[str]:
        with self.lock:
            private_names = set(self.private_channels.keys())
            return [name for name in self.channels.keys() if name not in private_names]

    def get_user_channels(self, token: str) -> Optional[List[str]]:
        with self.lock:
            if token not in self.auth_token_storage:
                return None
            username = self.token_username.get(token)
            if not username:
                return None
            return self.peer_channels.get(username, [])

    def join_channel(self, token: str, channel_name: str) -> Tuple[int, str]:
        with self.lock:
            if token not in self.auth_token_storage:
                return 401, "Unauthorized"
            username = self.token_username.get(token)
            if not username:
                return 403, "Unknown user"
            peer_key = self.username_peer.get(username)
            if channel_name in self.private_channels:
                meta = self.private_channels[channel_name]
                allowed = meta.get("allowed", set())
                if username not in allowed and username != meta.get("owner"):
                    return 403, "Not allowed to join private channel"
                self.channels.setdefault(channel_name, [])
            else:
                if channel_name not in self.channels:
                    return 404, "Channel does not exist"

            peer_chans = self.peer_channels.setdefault(username, [])
            if channel_name not in peer_chans:
                peer_chans.append(channel_name)

            channel_peers = self.channels.setdefault(channel_name, [])
            if username not in channel_peers:
                channel_peers.append(username)
                
        print(f"[SERVER] User {username} joined channel '{channel_name}'")
        return 200, f"Joined channel '{channel_name}'"

    def create_private_channel(self, token: str, name: str) -> Tuple[int, str]:
        if not name:
            return 400, "Missing channel name"
        with self.lock:
            if token not in self.auth_token_storage:
                return 401, "Unauthorized"
            owner = self.token_username.get(token)
            if not owner:
                return 403, "Unknown user"
            if name in self.private_channels or name in self.channels:
                return 409, "Channel name already exists"
            allowed = set()
            allowed.add(owner)
            self.private_channels[name] = {"owner": owner, "allowed": allowed}
            self.channels.setdefault(name, [])
            self.peer_channels.setdefault(owner, []).append(name)
            self.channels[name].append(owner)
        return 200, "Private channel created"

    def add_private_member(self, token: str, channel_name: str, username_to_add: str) -> Tuple[int, str]:
        with self.lock:
            if token not in self.auth_token_storage:
                return 401, "Unauthorized"
            actor = self.token_username.get(token)
            if not actor:
                return 403, "Unknown user"
            meta = self.private_channels.get(channel_name)
            if not meta:
                return 404, "Private channel not found"
            if meta.get("owner") != actor:
                return 403, "Only owner can add members"
            meta.setdefault("allowed", set()).add(username_to_add)
        return 200, "Member added"

    def get_private_channels_for_user(self, token: str) -> Optional[List[Dict[str, Any]]]:
        with self.lock:
            if token not in self.auth_token_storage:
                return None
            username = self.token_username.get(token)
            if not username:
                return None
            visible: List[Dict[str, Any]] = []
            for name, meta in self.private_channels.items():
                allowed = meta.get("allowed", set())
                owner = meta.get("owner")
                if username in allowed or owner == username:
                    visible.append({"name": name, "owner": owner})
            return visible

    def get_channel_members(self, channel_name: str) -> List[Dict[str, Any]]:
        with self.lock:
            members = []
            if channel_name not in self.channels:
                return members
            for uname in self.channels[channel_name]:
                peer_key = self.username_peer.get(uname)
                if not peer_key:
                    continue
                peer_info = self.active_peers.get(peer_key)
                if not peer_info:
                    continue
                members.append({"username": uname, "ip": peer_info.get("ip"), "port": peer_info.get("port")})
            return members

    # wait to imple
    def ping_peer(self, ip: str, port: int, expected_username: str | None = None) -> bool:
        return True

    def _health_check_worker(self):
        while self.health_check_running:
            with self.lock:
                keys_to_remove = []
                for key, peer_info in list(self.active_peers.items()):
                    ip = peer_info["ip"]
                    port = peer_info["port"]
                    username = peer_info.get("username")
                    if self.ping_peer(ip, port, expected_username=username):
                        peer_info["dead_counter"] = 0
                    else:
                        peer_info["dead_counter"] = peer_info.get("dead_counter", 0) + 1
                        if peer_info["dead_counter"] >= 10:
                            keys_to_remove.append(key)
                            print(f"[SERVER] Peer at {key} removed due to health check failure")
                for key in keys_to_remove:
                    self._remove_peer(key)
            time.sleep(2)

    def start_health_check(self):
        if self.health_check_running:
            return
        self.health_check_running = True
        thread = threading.Thread(target=self._health_check_worker, daemon=True)
        thread.start()
        self.health_thread = thread
        print("[SERVER] Health check thread started")
