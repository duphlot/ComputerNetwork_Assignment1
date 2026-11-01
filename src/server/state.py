import hashlib
import hmac
import os
import threading
import time
from typing import Tuple, List, Dict, Any, Optional
from src.common.constants import ANY_IP, DEFAULT_SERVER_PORT
from src.common.network import generate_token
from .constants import (HEALTH_CHECK_INTERVAL, HEALTH_CHECK_MAX_MISSES, PBKDF2_ITERATIONS, SALT_BYTES,
                        STATUS_BAD_REQUEST, STATUS_CONFLICT, STATUS_FORBIDDEN, STATUS_NOT_FOUND,
                        STATUS_OK, STATUS_SERVER_ERROR, STATUS_UNAUTHORIZED)

class ServerState:
    def __init__(self, ip: str = ANY_IP, port: int = DEFAULT_SERVER_PORT):
        self.ip = ip
        self.port = int(port)
        
        self.credentials: Dict[str, Tuple[bytes, bytes]] = {}
        
        self.auth_token_storage: set[str] = set()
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
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)

    def _check_password(self, username: str, password: str) -> bool:
        record = self.credentials.get(username)
        if record is None:
            return False
        salt, digest = record
        return hmac.compare_digest(digest, self._hash_password(password, salt))

    def register_user(self, username: str, password: str) -> Tuple[int, str]:
        if not username or not password:
            return STATUS_BAD_REQUEST, "Missing username or password"
        salt = os.urandom(SALT_BYTES)
        digest = self._hash_password(password, salt)
        with self.lock:
            if username in self.credentials:
                return STATUS_CONFLICT, "Username already exists"
            self.credentials[username] = (salt, digest)
        return STATUS_OK, "Registered"

    def login_user(self, username: str, password: str) -> Tuple[int, str, str | None]:
        if not username or not password:
            return STATUS_BAD_REQUEST, "Missing username or password", None
        if not self._check_password(username, password):
            return STATUS_UNAUTHORIZED, "Invalid credentials", None
        with self.lock:
            if self.username_token.get(username) or self.username_peer.get(username):
                return STATUS_FORBIDDEN, "User already logged in elsewhere", None
            token = self._create_session_locked()
            self.token_username[token] = username
            self.username_token[username] = token
        return STATUS_OK, "Logged in", token

    def authenticate(self, username: str, password: str, ip: str, port: int,
                     register: bool = False) -> Tuple[int, str, str | None]:
        if register:
            code, msg = self.register_user(username, password)
            if code != STATUS_OK:
                return code, msg, None
        code, msg, token = self.login_user(username, password)
        if code != STATUS_OK:
            return code, msg, None
        code, msg, _ = self.register_peer(token, ip, port)
        if code != STATUS_OK:
            self.destroy_session(token)
            return code, msg, None
        return STATUS_OK, "Logged in", token

    def disconnect_peer(self, ip: str, port: int) -> bool:
        with self.lock:
            info = self.active_peers.get(f"{ip}:{port}")
            token = info.get("auth_token") if info else None
        if token is None:
            return False
        return self.destroy_session(token)[0]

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

        tokens_to_clear = [token for token, key in self.auth_peer.items() if key == peer_key]
        for token in tokens_to_clear:
            self.auth_peer[token] = None


    def validate_token(self, token: str) -> bool:
        with self.lock:
            return token in self.auth_token_storage

    def _create_session_locked(self) -> str:
        auth_token = generate_token()
        while auth_token in self.auth_token_storage:
            auth_token = generate_token()
        self.auth_token_storage.add(auth_token)
        self.auth_peer[auth_token] = None
        self.token_username[auth_token] = None
        return auth_token

    def create_session(self) -> str:
        with self.lock:
            return self._create_session_locked()

    def destroy_session(self, token: str) -> Tuple[bool, str]:
        msg = "No session token found"
        success = False
        
        with self.lock:
            peer_key = self.auth_peer.pop(token, None)
            username = self.token_username.pop(token, None)
            
            if token in self.auth_token_storage:
                self.auth_token_storage.discard(token)
                msg = "Logged out successful"
                success = True
            
            if peer_key:
                self._remove_peer(peer_key)
                print(f"[SERVER] Peer at {peer_key} removed due to logout")
            
            if username and self.username_token.get(username) == token:
                self.username_token.pop(username, None)
                
        return success, msg

    def add_peer(self, token: str, ip: str, port: int, username: str | None = None) -> Tuple[bool, str, str]:
        key = f"{ip}:{port}"
        with self.lock:
            existing = self.active_peers.get(key)
            if existing and existing.get("username") != username:
                return False, "Address already in use", ""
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
                return STATUS_UNAUTHORIZED, "Unauthorized", ""
            username = self.token_username.get(token)
            if not username:
                return STATUS_FORBIDDEN, "Forbidden", ""
        success, msg, key = self.add_peer(token, ip, port, username=username)
        if not success:
            return STATUS_CONFLICT, msg, ""
        return STATUS_OK, msg, key

    def deregister_peer(self, token: str, ip: str, port: int) -> Tuple[int, str]:
        key = f"{ip}:{port}"
        with self.lock:
            if key not in self.active_peers:
                return STATUS_NOT_FOUND, "Peer not found"
            
            if self.active_peers[key].get("auth_token") != token:
                return STATUS_FORBIDDEN, "Auth token mismatch - cannot revoke"

        self.destroy_session(token)
        print(f"[SERVER] Peer at {ip}:{port} revoked info")
        return STATUS_OK, "Peer no longer discoverable"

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
                return STATUS_UNAUTHORIZED, "Unauthorized"
            username = self.token_username.get(token)
            if not username:
                return STATUS_FORBIDDEN, "Unknown user"
            if channel_name in self.private_channels:
                meta = self.private_channels[channel_name]
                allowed = meta.get("allowed", set())
                if username not in allowed and username != meta.get("owner"):
                    return STATUS_FORBIDDEN, "Not allowed to join private channel"
                self.channels.setdefault(channel_name, [])
            else:
                if channel_name not in self.channels:
                    return STATUS_NOT_FOUND, "Channel does not exist"

            peer_chans = self.peer_channels.setdefault(username, [])
            if channel_name not in peer_chans:
                peer_chans.append(channel_name)

            channel_peers = self.channels.setdefault(channel_name, [])
            if username not in channel_peers:
                channel_peers.append(username)
                
        print(f"[SERVER] User {username} joined channel '{channel_name}'")
        return STATUS_OK, f"Joined channel '{channel_name}'"

    def create_private_channel(self, token: str, name: str) -> Tuple[int, str]:
        if not name:
            return STATUS_BAD_REQUEST, "Missing channel name"
        with self.lock:
            if token not in self.auth_token_storage:
                return STATUS_UNAUTHORIZED, "Unauthorized"
            owner = self.token_username.get(token)
            if not owner:
                return STATUS_FORBIDDEN, "Unknown user"
            if name in self.private_channels or name in self.channels:
                return STATUS_CONFLICT, "Channel name already exists"
            allowed = set()
            allowed.add(owner)
            self.private_channels[name] = {"owner": owner, "allowed": allowed}
            self.channels.setdefault(name, [])
            self.peer_channels.setdefault(owner, []).append(name)
            self.channels[name].append(owner)
        return STATUS_OK, "Private channel created"

    def add_private_member(self, token: str, channel_name: str, username_to_add: str) -> Tuple[int, str]:
        with self.lock:
            if token not in self.auth_token_storage:
                return STATUS_UNAUTHORIZED, "Unauthorized"
            actor = self.token_username.get(token)
            if not actor:
                return STATUS_FORBIDDEN, "Unknown user"
            meta = self.private_channels.get(channel_name)
            if not meta:
                return STATUS_NOT_FOUND, "Private channel not found"
            if meta.get("owner") != actor:
                return STATUS_FORBIDDEN, "Only owner can add members"
            if username_to_add not in self.credentials:
                return STATUS_NOT_FOUND, "User not found"
            meta.setdefault("allowed", set()).add(username_to_add)
        return STATUS_OK, "Member added"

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
                snapshot = [(key, info["ip"], info["port"], info.get("username"), info["auth_token"])
                            for key, info in self.active_peers.items()]
            results = [(key, token, self.ping_peer(ip, port, expected_username=username))
                       for key, ip, port, username, token in snapshot]
            with self.lock:
                for key, token, alive in results:
                    peer_info = self.active_peers.get(key)
                    if peer_info is None or peer_info["auth_token"] != token:
                        continue
                    if alive:
                        peer_info["dead_counter"] = 0
                        continue
                    peer_info["dead_counter"] = peer_info.get("dead_counter", 0) + 1
                    if peer_info["dead_counter"] >= HEALTH_CHECK_MAX_MISSES:
                        print(f"[SERVER] Peer at {key} removed due to health check failure")
                        self._remove_peer(key)
            time.sleep(HEALTH_CHECK_INTERVAL)

    def start_health_check(self):
        if self.health_check_running:
            return
        self.health_check_running = True
        thread = threading.Thread(target=self._health_check_worker, daemon=True)
        thread.start()
        self.health_thread = thread
        print("[SERVER] Health check thread started")
