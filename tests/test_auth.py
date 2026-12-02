from daemon import auth


def test_login_logout():
    token = auth.create_session("na")
    print("logged in as:", auth.session_user(token))

    auth.destroy_session(token)
    print("after logout:", auth.session_user(token))
    if auth.session_user(token) is not None:
        raise ValueError("still logged in")


test_login_logout()
