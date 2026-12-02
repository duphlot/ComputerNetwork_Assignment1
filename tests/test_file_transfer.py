import os
import tempfile

from daemon.file_transfer import DATA, ERROR, OK, FileReceiver, file_to_frames


def test_send_file():
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "a.txt")
    with open(path, "wb") as f:
        f.write(b"hello file")
    out = os.path.join(folder, "out")
    os.makedirs(out)

    receiver = FileReceiver(out)
    for frame in file_to_frames(path, 1):
        reply = receiver.handle(frame[4], frame[5:])

    print("reply:", reply[4])
    with open(os.path.join(out, "a.txt"), "rb") as f:
        print("received:", f.read())
    if reply[4] != OK:
        raise ValueError("not ok")


def test_missing_chunk():
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "a.txt")
    with open(path, "wb") as f:
        f.write(b"hello file")
    out = os.path.join(folder, "out")
    os.makedirs(out)

    receiver = FileReceiver(out)
    for frame in file_to_frames(path, 2):
        if frame[4] == DATA:
            print("skip data")
            continue
        reply = receiver.handle(frame[4], frame[5:])

    print("reply:", reply[4], reply[5:].decode())
    if reply[4] != ERROR:
        raise ValueError("no error")


test_send_file()
test_missing_chunk()
