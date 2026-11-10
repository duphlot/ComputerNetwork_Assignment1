#
# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM.
# All rights reserved.
# This file is part of the CO3093/CO3094 course,
# and is released under the "MIT License Agreement". Please see the LICENSE
# file that should have been included as part of this package.
#
# StreapRous release
#
# The authors hereby grant to Licensee personal permission to use
# and modify the Licensed Source Code for the sole purpose of studying
# while attending the course
#


"""
app.sampleapp
~~~~~~~~~~~~~~~~~

"""

import sys
import os
import importlib.util
import json

from   daemon import StreapRous
from   daemon import auth
from   daemon import chat
from   daemon import peer
from   daemon import uplink

app = StreapRous()

@app.route('/login', methods=['POST'])
def login(headers="guest", body="anonymous"):
    """
    Handle user login via POST request.

    This route simulates a login process and prints the provided headers and body
    to the console.

    :param headers (str): The request headers or user identifier.
    :param body (str): The request body or login payload.
    """
    print("[SampleApp] Logging in {} to {}".format(headers, body))
    data = {"message": "Welcome to the RESTful TCP WebApp"}

    # Convert to JSON string
    json_str = json.dumps(data)
    return (json_str.encode("utf-8"))

@app.route("/echo", methods=["POST"])
def echo(headers="guest", body="anonymous"):
    print("[SampleApp] received body {}".format(body))

    try:
        message = json.loads(body)
        data = {"received": message }
        # Convert to JSON string
        json_str = json.dumps(data)
        return (json_str.encode("utf-8"))
    except json.JSONDecodeError:
        data = {"error": "Invalid JSON"}
        # Convert to JSON string
        json_str = json.dumps(data)
        return (json_str.encode("utf-8"))


@app.route('/hello', methods=['PUT'])
async def hello(headers, body):
    """
    Handle greeting via PUT request.

    This route prints a greeting message to the console using the provided headers
    and body.

    :param headers (str): The request headers or user identifier.
    :param body (str): The request body or message payload.
    """
    print("[SampleApp] ['PUT'] **ASYNC** Hello in {} to {}".format(headers, body))
    data =  {"id": 1, "name": "Alice", "email": "alice@example.com"}

    # Convert to JSON string
    json_str = json.dumps(data)
    return (json_str.encode("utf-8"))

@app.route('/login', methods=['POST'])
def login_user(headers, body):
    # username, password = auth.read_credentials(headers, body)
    # if not auth.verify_user(username, password):
    #     return auth.login_failed(headers)
    # token = auth.create_session(
    #     username, headers.get("x-peer-ip"), headers.get("x-peer-port")
    # )
    # cookie = auth.session_cookie(token, 3600)
    # return auth.redirect("/index.html", {"Set-Cookie": cookie})
    status, kind, data = uplink.ask("POST", "/login", headers, body)
    token = kind.pop("Set-Cookie", "").split(";")[0].partition("=")[2]
    if status != 303 or not token:
        return status, kind, data
    username, _ = auth.read_credentials(headers, body)
    with uplink.lock:
        uplink.tokens[username] = token
    local = auth.create_session(username)
    cookie = auth.session_cookie(local, 3600)
    return auth.redirect("/index.html", {"Set-Cookie": cookie})

@app.route('/register', methods=['POST'])
def register_user(headers, body):
    return uplink.ask("POST", "/register", headers, body)

@app.route('/logout', methods=['POST'])
def logout_user(headers, body):
    # auth.destroy_session(headers.get("x-session"))
    # cookie = auth.session_cookie("", 0)
    # return auth.redirect("/login.html", {"Set-Cookie": cookie})
    uplink.ask("POST", "/logout", headers)
    with uplink.lock:
        uplink.tokens.pop(headers.get("x-user"), None)
    auth.destroy_session(headers.get("x-session"))
    cookie = auth.session_cookie("", 0)
    return auth.redirect("/login.html", {"Set-Cookie": cookie})

@app.route('/me', methods=['GET'])
def me(headers, body):
    return {"username": headers.get("x-user")}

@app.route('/online', methods=['GET'])
def online_users(headers, body):
    if headers.get("x-user") is None:
        return auth.unauthorized()
    return auth.online_sessions()






@app.route('/submit-info', methods=['POST'])
@auth.login_required
def submit_info(headers, body):
    # return chat.handle(
    #     chat.submit_info, headers["x-user"], body, headers.get("x-peer-ip")
    # )
    return uplink.ask("POST", "/submit-info", headers, body)

@app.route('/add-list', methods=['POST'])
@auth.login_required
def add_list(headers, body):
    # return chat.handle(chat.add_to_list, headers["x-user"])
    return uplink.ask("POST", "/add-list", headers, body)

@app.route('/get-list', methods=['GET'])
@auth.login_required
def get_list(headers, body):
    # return chat.handle(chat.get_list)
    return uplink.ask("GET", "/get-list", headers, body)

@app.route('/channels', methods=['GET'])
@auth.login_required
def channels(headers, body):
    # return chat.handle(chat.list_channels, headers["x-user"])
    return uplink.ask("GET", "/channels", headers, body)

@app.route('/join-channel', methods=['POST'])
@auth.login_required
def join_channel(headers, body):
    # return chat.handle(chat.join_channel, headers["x-user"], body)
    return uplink.ask("POST", "/join-channel", headers, body)

@app.route('/send-message', methods=['POST'])
@auth.login_required
def send_message(headers, body):
    return chat.handle(chat.post_message, headers["x-user"], body)

@app.route('/get-messages', methods=['GET'])
@auth.login_required
def get_messages(headers, body):
    return chat.handle(
        chat.get_messages, headers["x-user"], headers.get("x-query")
    )

@app.route('/notifications', methods=['GET'])
@auth.login_required
def notifications(headers, body):
    return chat.handle(chat.notifications, headers["x-user"])

@app.route('/remove-list', methods=['POST'])
@auth.login_required
def remove_list(headers, body):
    # return chat.handle(chat.remove_from_list, headers["x-user"])
    return uplink.ask("POST", "/remove-list", headers, body)

@app.route('/channel-members', methods=['GET'])
@auth.login_required
def channel_members(headers, body):
    # return chat.handle(
    #     chat.channel_members, headers["x-user"], headers.get("x-query")
    # )
    return uplink.ask("GET", "/channel-members", headers, body)

@app.route('/ping', methods=['GET'])
def ping(headers, body):
    return {"status": "ok"}

@app.route('/start-peer', methods=['POST'])
@auth.login_required
def start_peer(headers, body):
    return chat.handle(peer.start, headers["x-user"], body)

@app.route('/connect-peer', methods=['POST'])
@auth.login_required
def connect_peer(headers, body):
    return chat.handle(peer.connect, headers["x-user"], body)

@app.route('/send-peer', methods=['POST'])
@auth.login_required
def send_peer(headers, body):
    return chat.handle(peer.send_direct, headers["x-user"], body)

@app.route('/broadcast-peer', methods=['POST'])
@auth.login_required
def broadcast_peer(headers, body):
    return chat.handle(peer.broadcast, headers["x-user"], body)

@app.route('/send-channel', methods=['POST'])
@auth.login_required
def send_channel(headers, body):
    return chat.handle(peer.send_channel, headers["x-user"], body)

@app.route('/peer-messages', methods=['GET'])
@auth.login_required
def peer_messages(headers, body):
    return chat.handle(
        peer.read_messages, headers["x-user"], headers.get("x-query")
    )

@app.route('/peer-notifications', methods=['GET'])
@auth.login_required
def peer_notifications(headers, body):
    return chat.handle(peer.notifications, headers["x-user"])

@app.route('/send-file', methods=['POST'])
@auth.login_required
def send_file(headers, body):
    return chat.handle(peer.send_file, headers["x-user"], body)

@app.route('/upload-file', methods=['POST'])
@auth.login_required
def upload_file(headers, body):
    return chat.handle(peer.upload_file, headers["x-user"], body)

@app.route('/download-file', methods=['GET'])
@auth.login_required
def download_file(headers, body):
    return chat.handle(peer.download_file, headers["x-user"], headers.get("x-query"))

@app.route('/file-status', methods=['GET'])
@auth.login_required
def file_status(headers, body):
    return chat.handle(peer.file_status, headers["x-user"])

def create_sampleapp(ip, port, tracker="127.0.0.1:8000"):
    host, _, tracker_port = tracker.rpartition(":")
    uplink.address = (host, int(tracker_port))
    # Prepare and launch the RESTful application
    app.prepare_address(ip, port)
    app.run()

