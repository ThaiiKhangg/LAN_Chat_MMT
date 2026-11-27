# LAN Chat — Ứng dụng Chat & Chia sẻ tệp P2P trên mạng LAN (Python Native Socket)

Đồ án môn **Mạng Máy Tính**: Ứng dụng nhắn tin và truyền tệp ngang hàng (Peer-to-Peer) trên mạng LAN/Wi-Fi sử dụng trực tiếp **Python Native Socket API (`AF_INET`, `SOCK_DGRAM` + `SOCK_STREAM`)**, đa luồng (`threading`, `Lock`, `queue.Queue`) và giao diện `customtkinter` phong cách Zalo PC tích hợp **Terminal / Tài liệu**.

---

## 1. Kiến trúc giao thức & Tính năng chính

- **UDP Presence (`9999/udp`)**:
  - Định dạng: `HELLO <name>|<tcp_port>|<status>` (`status` thuộc `online` / `away`).
  - Tự động phân tích card mạng (`ipconfig` trên Windows) để tính **Subnet Broadcast** của toàn bộ card đang hoạt động, bỏ qua APIPA `169.254.x.x`, kèm `255.255.255.255` và `127.255.255.255`.
  - Chu kỳ phát 3 giây (và phát ngay lập tức khi đổi trạng thái); tự động xóa peer khỏi danh sách nếu mất tín hiệu quá **10 giây** (nhưng giữ nguyên lịch sử chat trong phiên).
- **TCP Chat & File Framing (`5000-5050/tcp`)**:
  - `IDENT <name>|<tcp_port>\n`: Định danh khi chủ động mở kết nối chat.
  - `MSG <byte_length>\n<utf8_bytes>`: Đóng khung theo đúng độ dài byte UTF-8 (hỗ trợ đầy đủ tiếng Việt có dấu, emoji).
  - `FILE <sender_name>|<filename>|<size_in_bytes>\n<raw_file_bytes>`: Truyền qua **kết nối TCP phụ** với chunk **64 KB**, không chặn luồng chat văn bản. Tự động đánh số tránh trùng tên trong `downloads/`, xóa sạch tệp tải dở nếu kết nối đứt giữa chừng.
  - `BYE\n`: Đóng phiên trò chuyện lịch sự.
- **Giao diện GUI + Terminal tích hợp**:
  - Luồng mạng tuyệt đối không chạm widget GUI; mọi cập nhật đi qua `gui_queue` và vòng rút `after(50, ...)` trên luồng chính.
  - Mục ghim **💻 Terminal / Tài liệu** hỗ trợ đầy đủ 7 lệnh: `/list`, `/chat`, `/send`, `/leave`, `/status`, `/help`, `/quit` và nhắn tin trực tiếp.
  - Nút **🔓 Mở quyền Firewall** tự động thêm quy tắc cho đúng `python.exe` (`LAN_Chat_Allow_UDP` và `LAN_Chat_Allow_TCP`) qua UAC mà không tắt Windows Firewall.

---

## 2. Cài đặt môi trường

Yêu cầu **Python 3.11+**. Di chuyển vào thư mục `LAN_Chat/` và cài thư viện:

```bash
cd LAN_Chat
python -m pip install -r requirements.txt
```

---

## 3. Hướng dẫn chạy thử nghiệm

### A. Chạy nhiều cửa sổ trên cùng 1 máy (Localhost Test)

Mở 2 hoặc nhiều cửa sổ Terminal khác nhau trong thư mục `LAN_Chat/`:

- **Cách 1 — Qua giao diện Login** (tự động tìm cổng TCP trống 5000, 5001...):
  ```bash
  python lanchat.py
  ```
- **Cách 2 — Truyền tham số CLI trực tiếp** (bỏ qua cửa sổ Login):
  - Cửa sổ 1:
    ```bash
    python lanchat.py --name Quan --port 5000
    ```
  - Cửa sổ 2:
    ```bash
    python lanchat.py --name Minh --port 5001
    ```

Sau ~3 giây, `Quan` và `Minh` sẽ tự động nhìn thấy nhau ở cột trái và trong lệnh `/list`.

### B. Chạy trên 2+ máy tính chung mạng Wi-Fi / LAN

1. Trên mỗi máy, chạy `python lanchat.py` (nhập tên khác nhau, giữ nguyên cổng TCP gợi ý).
2. Trên Windows, bấm nút **`🔓 Mở quyền Firewall`** ở thanh trên cùng và bấm **Yes** tại hộp thoại UAC (chỉ cần làm 1 lần cho trình thông dịch Python đó).
3. Đảm bảo các máy kết nối cùng mạng Wi-Fi (nếu dùng Wi-Fi công cộng/quán cà phê có bật *AP Isolation / Client Isolation* chặn gói broadcast giữa các máy, hãy thử dùng Hotspot điện thoại hoặc Router LAN nội bộ).
4. Không cần nhập thủ công IP hay `--broadcast`: phần mềm tự động dò Subnet Broadcast của Wi-Fi.

---

## 4. Kiểm thử tự động

Chạy kiểm tra cú pháp và bộ unit/integration test tại thư mục `LAN_Chat/`:

```bash
python -m py_compile lanchat.py config.py core/*.py network/*.py ui/*.py tests/*.py
python -m tests.test_core
```

---

## 5. Hướng dẫn bắt gói tin bằng Wireshark

1. Mở **Wireshark**, chọn card mạng **Wi-Fi** (hoặc **Adapter for loopback traffic capture** nếu test trên 1 máy).
2. Nhập bộ lọc hiển thị (Display Filter):
   ```text
   udp.port == 9999 || tcp.portrange 5000-5050
   ```
3. Thực hiện:
   - Đổi trạng thái `Online` ↔ `Away` để quan sát gói `HELLO <name>|<port>|<status>` gửi tới địa chỉ Subnet Broadcast.
   - Nhắn tin tiếng Việt để xem gói `IDENT` và `MSG <byte_length>\n<utf8_bytes>`.
   - Gửi tệp để quan sát luồng TCP phụ mang header `FILE <sender>|<filename>|<size>` truyền song song trong khi vẫn chat bình thường trên luồng TCP chính.
