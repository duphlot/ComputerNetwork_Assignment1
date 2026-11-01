# Ứng dụng cộng tác Client-Server phân tán dựa trên streaming

Chat và truyền file qua một giao thức streaming tin cậy tự xây dựng trên raw UDP socket.

## Tính năng

### Xác thực và khám phá người dùng
- Đăng nhập bằng username và password
- Server theo dõi người dùng đang kết nối cùng địa chỉ IP và port
- Thông báo khi người dùng vào hoặc rời
- Danh sách người dùng đang hoạt động theo thời gian thực

### Nhắn tin dựa trên streaming
- Broadcast (chat chung)
- Unicast (nhắn riêng)
- Tin nhắn và file đi trên các stream riêng, nên file chậm không làm trễ chat

### Truyền file tin cậy
- File mọi định dạng và kích thước
- Chia chunk và ghép lại
- Kiểm tra toàn vẹn bằng SHA-256
- Hiển thị tiến độ truyền

### Tầng vận chuyển streaming tin cậy
- Bắt tay 3 bước và đóng kết nối nhẹ nhàng
- Số thứ tự, ACK và chỉ truyền lại các segment bị mất
- Flow control dạng cửa sổ trượt theo receive window
- Congestion control: Reno làm baseline, CUBIC và BBR
- Không bị head-of-line blocking giữa các stream

### Khả năng chịu lỗi kết nối
- Timeout và keepalive
- Xử lý client ngắt đột ngột mà không làm server crash
- Client thoát an toàn

### Bảo mật dữ liệu truyền
- Mã hoá payload bằng AES
- Kiểm tra toàn vẹn từng segment bằng Internet checksum

### Giao diện người dùng
- Web UI dựa trên HTTP với JavaScript phía client
- Hiển thị tin nhắn đến, thanh tiến độ truyền file và danh sách người dùng

### Khả năng mở rộng và kiểm thử
- Server xử lý ít nhất 10-20 client đồng thời
- Giả lập mạng: mất gói, trễ, đảo thứ tự
- Test nhiều client trên localhost

## Cài đặt và chạy

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.run_server --ip 127.0.0.1 --port 8000
python -m scripts.run_client --ip 127.0.0.1 --port 9000 --server-ip 127.0.0.1 --server-port 8000
```

Tầng transport chưa được cài đặt nên hai script server và client hiện sẽ báo `NotImplementedError`.

Mỗi lệnh chạy trong một terminal riêng. Mỗi client dùng một `--port` khác nhau.
