import hashlib
import json
import os
import struct

CHUNK_SIZE = 32 * 1024   
MAX_FRAME = 64 * 1024 

META = 1   
DATA = 2  
DONE = 3   
OK = 4     
ERROR = 5 

def make_frame(kind, body):
    length = 1 + len(body)
    if length > MAX_FRAME:
        raise ValueError ("Invalid frame size")
    return struct.pack("!I", length) + bytes([kind]) + body

def make_json_frame(kind, info):
    return make_frame(kind, json.dumps(info).encode())

class Deframer:
    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        frame = []
        
        while len(self.buf) >= 4:
            size = struct.unpack("!I", self.buf[:4])[0]
            
            if size == 0 or size > MAX_FRAME:
                raise ValueError ("Invalid frame size")
            
            if len(self.buf) < 4 + size:
                break
            
            kind = self.buf[4]
            body = self.buf[5:4 + size]
            
            frame.append((kind,body))
            self.buf = self.buf [4 + size:]
            
        return frame

def count_chunks(size):
   if size == 0:
       return 0
   return (size + CHUNK_SIZE - 1) // CHUNK_SIZE


def file_to_frames(path, file_id):
    size = os.path.getsize(path)
    name =  os.path.basename(path)
    
    yield make_json_frame(META, {
        "id": file_id,
        "name": name,
        "size": size
    })
    
    sha = hashlib.sha256()
    
    with open(path, "rb") as f:
        index = 0
        
        while True:
            data = f.read(CHUNK_SIZE)
            
            if not data:
                break
            
            sha.update(data)
            
            body = struct.pack("!II", file_id, index) + data
            yield make_frame (DATA, body)
            
            index += 1
    yield make_json_frame(
        DONE,
        {"id": file_id, "sha256": sha.hexdigest()}
    )

class FileReceiver:
    def __init__(self, folder):
        self.folder = folder
        self.files = {} 

    def progress(self, file_id):
        if file_id not in self.files:
            return (0,0)
        
        info = self.files[file_id]
        
        return (
            len(info["received"]), count_chunks(info["size"])
        )

    def handle(self, kind, body):
        if kind == META:
            info = json.loads(body.decode())
            
            file_id = info["id"]
            name = os.path.basename(info["name"])
            size = info ["size"]
            
            path = os.path.join(self.folder, name)

            base, ext = os.path.splitext(name)
            i = 1
            while True:
                try:
                    f = open(path, "xb")
                    break
                except FileExistsError:
                    path = os.path.join(self.folder, f"{base}({i}){ext}")
                    i += 1
            
            self.files[file_id] = {
                "file": f,
                "path": path,
                "size": size,
                "received": set()
            }
            
            return None
        
        if kind == DATA:
            file_id, index = struct.unpack("!II", body[:8])
            data = body[8:]
            
            if file_id not in self.files:
                return make_json_frame(ERROR, {"id": file_id, "reason": "unknown file"})
            
            info = self.files[file_id]
            total = count_chunks(info["size"])
            
            if index >= total:
                return make_json_frame(ERROR, {"id": file_id, "reason": "invalid index"})
            
            if index in info["received"]:
                return None
            
            if index == total -1:
                expected = info["size"] - index * CHUNK_SIZE
            else:
                expected = CHUNK_SIZE
                
            if len(data) != expected:
                return make_json_frame(ERROR, {"id": file_id, "reason": "invalid size"})
            
            info["file"].seek(index * CHUNK_SIZE)
            info["file"].write(data)
            info["received"].add(index)
            
            return None
    
        if kind == DONE:
            info = json.loads(body.decode())
            file_id = info["id"]
            
            if file_id not in self.files:
                return make_json_frame(ERROR, {"id": file_id, "reason": "unknown file"})
            
            file_info = self.files[file_id]
            
            file_info["file"].close()
            
            if len(file_info["received"]) != count_chunks(file_info["size"]):
                return make_json_frame(ERROR, {"id": file_id, "reason": "missing chunks"})

            sha = hashlib.sha256()

            with open(file_info["path"], "rb") as f:
                sha.update(f.read())

            if sha.hexdigest() != info["sha256"]:
                return make_json_frame(ERROR, {"id": file_id, "reason": "wrong sha256"})

            del self.files[file_id]

            return make_json_frame(OK, {"id": file_id})