import threading
import unittest

from src.common.messages import MSG_AUTH_ERR, MSG_AUTH_OK, MSG_AUTH_REQ, MSG_BYE
from src.server.constants import (STATUS_BAD_REQUEST, STATUS_CONFLICT, STATUS_FORBIDDEN,
                                  STATUS_NOT_FOUND, STATUS_OK, STATUS_UNAUTHORIZED)
from src.server.server import Server
from src.server.state import ServerState

IP_A = '10.0.0.5'
IP_B = '10.0.0.6'
SERVER_IP = '127.0.0.1'
PORT_A = 9000
PORT_B = 9001
PASSWORD = 'pw'
WRONG_PASSWORD = 'bad'
CONCURRENT_LOGINS = 8
EXPECTED_WINNERS = 1
EXPECTED_PING_MISSES = 1


class StateTests(unittest.TestCase):
    def setUp(self):
        self.state = ServerState()

    def test_register_rejects_duplicate_and_empty(self):
        self.assertEqual(self.state.register_user('a', PASSWORD)[0], STATUS_OK)
        self.assertEqual(self.state.register_user('a', 'x')[0], STATUS_CONFLICT)
        self.assertEqual(self.state.register_user('', 'x')[0], STATUS_BAD_REQUEST)

    def test_wrong_password(self):
        self.state.register_user('a', PASSWORD)
        self.assertEqual(self.state.login_user('a', WRONG_PASSWORD)[0], STATUS_UNAUTHORIZED)
        self.assertEqual(self.state.login_user('ghost', PASSWORD)[0], STATUS_UNAUTHORIZED)

    def test_authenticate_tracks_ip_and_port(self):
        code, _, token = self.state.authenticate('a', PASSWORD, IP_A, PORT_A, register=True)
        self.assertEqual(code, STATUS_OK)
        self.assertTrue(self.state.validate_token(token))
        self.assertEqual(self.state.get_active_peer_list(),
                         [{'ip': IP_A, 'port': PORT_A, 'username': 'a'}])

    def test_second_login_rejected_until_disconnect(self):
        self.state.authenticate('a', PASSWORD, IP_A, PORT_A, register=True)
        self.assertEqual(self.state.authenticate('a', PASSWORD, IP_B, PORT_B)[0], STATUS_FORBIDDEN)
        self.assertTrue(self.state.disconnect_peer(IP_A, PORT_A))
        self.assertEqual(self.state.get_active_peer_list(), [])
        self.assertEqual(self.state.authenticate('a', PASSWORD, IP_B, PORT_B)[0], STATUS_OK)

    def test_address_in_use_by_other_user(self):
        self.state.authenticate('a', PASSWORD, IP_A, PORT_A, register=True)
        self.assertEqual(self.state.authenticate('b', PASSWORD, IP_A, PORT_A, register=True)[0],
                         STATUS_CONFLICT)
        self.assertEqual(self.state.get_active_peer_list(),
                         [{'ip': IP_A, 'port': PORT_A, 'username': 'a'}])
        self.assertEqual(self.state.authenticate('b', PASSWORD, IP_B, PORT_A)[0], STATUS_OK)

    def test_disconnect_unknown_peer(self):
        self.assertFalse(self.state.disconnect_peer(IP_A, PORT_A))

    def test_concurrent_logins_only_one_wins(self):
        self.state.register_user('a', PASSWORD)
        results = []
        threads = [threading.Thread(target=lambda i=i: results.append(
            self.state.authenticate('a', PASSWORD, SERVER_IP, PORT_A + i)[0]))
            for i in range(CONCURRENT_LOGINS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(STATUS_OK), EXPECTED_WINNERS)
        self.assertEqual(len(self.state.get_active_peer_list()), EXPECTED_WINNERS)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.state = ServerState()
        self.ta = self.state.authenticate('a', PASSWORD, IP_A, PORT_A, register=True)[2]
        self.tb = self.state.authenticate('b', PASSWORD, IP_B, PORT_B, register=True)[2]

    def test_deregister_peer_ends_session(self):
        self.assertEqual(self.state.deregister_peer(self.ta, IP_A, PORT_A)[0], STATUS_OK)
        self.assertFalse(self.state.validate_token(self.ta))
        self.assertEqual(self.state.login_user('a', PASSWORD)[0], STATUS_OK)

    def test_deregister_peer_wrong_token(self):
        self.assertEqual(self.state.deregister_peer(self.tb, IP_A, PORT_A)[0], STATUS_FORBIDDEN)
        self.assertTrue(self.state.validate_token(self.ta))

    def test_add_private_member_requires_existing_user(self):
        self.state.create_private_channel(self.ta, 'Secret')
        self.assertEqual(self.state.add_private_member(self.ta, 'Secret', 'ghost')[0], STATUS_NOT_FOUND)
        self.assertEqual(self.state.add_private_member(self.ta, 'Secret', 'b')[0], STATUS_OK)
        self.assertEqual(self.state.join_channel(self.tb, 'Secret')[0], STATUS_OK)

    def test_peer_removal_leaves_channels(self):
        self.state.join_channel(self.ta, 'Study')
        self.state.disconnect_peer(IP_A, PORT_A)
        self.assertEqual(self.state.channels['Study'], [])


class HealthCheckTests(unittest.TestCase):
    def test_ping_runs_without_holding_lock(self):
        state = ServerState()
        state.authenticate('a', PASSWORD, IP_A, PORT_A, register=True)
        lock_free = []

        def ping(ip, port, expected_username=None):
            lock_free.append(state.lock.acquire(blocking=False))
            if lock_free[-1]:
                state.lock.release()
            state.health_check_running = False
            return False

        state.ping_peer = ping
        state.health_check_running = True
        state._health_check_worker()
        self.assertEqual(lock_free, [True])
        self.assertEqual(state.active_peers[f'{IP_A}:{PORT_A}']['dead_counter'], EXPECTED_PING_MISSES)


class ServerHandlerTests(unittest.TestCase):
    def setUp(self):
        self.server = Server(SERVER_IP)
        self.addr_a = (SERVER_IP, PORT_A)
        self.addr_b = (SERVER_IP, PORT_B)

    def auth(self, addr, user, password=PASSWORD, register=True):
        return self.server.handle_message(
            addr, MSG_AUTH_REQ, {'username': user, 'password': password, 'register': register})

    def test_auth_ok_returns_token_and_user_list(self):
        self.auth(self.addr_a, 'a')
        [(msg_type, body)] = self.auth(self.addr_b, 'b')
        self.assertEqual(msg_type, MSG_AUTH_OK)
        self.assertEqual({u['username'] for u in body['users']}, {'a', 'b'})
        self.assertTrue(body['token'])

    def test_auth_error(self):
        self.auth(self.addr_a, 'a')
        [(msg_type, body)] = self.auth(self.addr_b, 'a', password=WRONG_PASSWORD, register=False)
        self.assertEqual(msg_type, MSG_AUTH_ERR)
        self.assertEqual(body['code'], STATUS_UNAUTHORIZED)

    def test_bye_removes_peer(self):
        self.auth(self.addr_a, 'a')
        self.server.handle_message(self.addr_a, MSG_BYE, {})
        self.assertEqual(self.server.state.get_active_peer_list(), [])


if __name__ == '__main__':
    unittest.main()
