import argparse

from daemon import StreapRous
from daemon import auth
from daemon import chat

app = StreapRous()

@app.route('/login', methods=['POST'])
def login_user(headers, body):
    username, password = auth.read_credentials(headers, body)
    if not auth.verify_user(username, password):
        return auth.login_failed(headers)
    token = auth.create_session(
        username, headers.get("x-peer-ip"), headers.get("x-peer-port")
    )
    cookie = auth.session_cookie(token, 3600)
    return auth.redirect("/index.html", {"Set-Cookie": cookie})

@app.route('/logout', methods=['POST'])
def logout_user(headers, body):
    auth.destroy_session(headers.get("x-session"))
    cookie = auth.session_cookie("", 0)
    return auth.redirect("/login.html", {"Set-Cookie": cookie})

@app.route('/register', methods=['POST'])
def register_user(headers, body):
    username, password = auth.read_credentials(headers, body)
    return auth.register_page(*auth.create_user(username, password))

@app.route('/submit-info', methods=['POST'])
@auth.login_required
def submit_info(headers, body):
    return chat.handle(
        chat.submit_info, headers["x-user"], body, headers.get("x-peer-ip")
    )

@app.route('/add-list', methods=['POST'])
@auth.login_required
def add_list(headers, body):
    return chat.handle(chat.add_to_list, headers["x-user"])

@app.route('/get-list', methods=['GET'])
@auth.login_required
def get_list(headers, body):
    return chat.handle(chat.get_list)

@app.route('/channels', methods=['GET'])
@auth.login_required
def channels(headers, body):
    return chat.handle(chat.list_channels, headers["x-user"])

@app.route('/join-channel', methods=['POST'])
@auth.login_required
def join_channel(headers, body):
    return chat.handle(chat.join_channel, headers["x-user"], body)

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
    return chat.handle(chat.remove_from_list, headers["x-user"])

@app.route('/channel-members', methods=['GET'])
@auth.login_required
def channel_members(headers, body):
    return chat.handle(
        chat.channel_members, headers["x-user"], headers.get("x-query")
    )

if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog='Tracker', epilog='Tracker daemon')
    parser.add_argument('--server-ip', default='0.0.0.0')
    parser.add_argument('--server-port', type=int, default=8000)
    args = parser.parse_args()
    app.prepare_address(args.server_ip, args.server_port)
    app.run()
