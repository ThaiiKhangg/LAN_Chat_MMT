# LAN Chat — Cá mồi: Ứng dụng Chat & Chia sẻ tệp P2P trên mạng LAN

LAN Chat là ứng dụng nhắn tin và truyền tệp ngang hàng (Peer-to-Peer - P2P) hoạt động trong mạng nội bộ (LAN / Wi-Fi) sử dụng socket thuần trong Python, kết nối trực tiếp giữa các máy tính với nhau mà không cần máy chủ trung gian.

---

## 1. Kiến trúc & Chức năng chính

- **Tìm kiếm bạn bè (UDP Discovery)**: Sử dụng cổng `9999/udp` để tự động phát và lắng nghe gói tin `HELLO`, giúp các máy trong mạng tự nhận diện nhau mà không cần cấu hình IP thủ công.
- **Nhắn tin văn bản (TCP Chat)**: Sử dụng cổng TCP (trong dải `5000 - 5050`), hỗ trợ đầy đủ tiếng Việt có dấu và biểu tượng cảm xúc.
- **Truyền tệp tin (File Transfer)**: Tệp được gửi qua một luồng kết nối TCP phụ riêng biệt (chia nhỏ thành từng khối 64 KB), giúp việc gửi/nhận tệp không làm gián đoạn hay nghẽn luồng nhắn tin văn bản.
- **Giao diện & Tiện ích**: Cửa sổ đồ họa hỗ trợ đổi trạng thái (Online / Away), kiểm tra tránh trùng tên, tích hợp khung nhập lệnh (Terminal) và nút xin cấp quyền Firewall tiện lợi.

---

## 2. Cài đặt thư viện

Dự án sử dụng **Python 3.11+**. Toàn bộ phần xử lý mạng đều dùng các thư viện chuẩn tích hợp sẵn trong Python (`socket`, `threading`, `queue`, `ipaddress`, `subprocess`...), bạn chỉ cần cài đặt thêm thư viện giao diện:

- **Cài đặt CustomTkinter** (thư viện giao diện đồ họa):
  ```bash
  pip install customtkinter
  ```
  *Tác dụng: Cung cấp các thành phần giao diện hiện đại (nút bấm, khung cuộn, thanh tiến trình, chế độ Sáng/Tối) thay thế cho Tkinter cổ điển.*

> **Lưu ý riêng cho Linux (Ubuntu/Debian)**: Nếu hệ thống chưa có sẵn thư viện Tkinter cơ bản, chạy thêm lệnh:
> ```bash
> sudo apt install python3-tk
> ```

---

## 3. Hướng dẫn chạy ứng dụng

### Ý nghĩa của cờ `-B`
- Khi chạy Python thông thường (`python lanchat.py`), hệ thống sẽ tự động sinh ra các thư mục cache `__pycache__/`.
- Thêm cờ `-B` (`python -B lanchat.py`) để yêu cầu Python **không tạo thư mục cache `__pycache__/`**, giúp thư mục dự án luôn sạch sẽ. Bạn có thể chọn chạy có cờ `-B` hoặc không tùy ý.

---

### Lệnh chạy theo từng hệ điều hành

#### Trên Windows:
- **Chạy không tạo cache (gợi ý)**:
  ```bash
  python -B lanchat.py
  # hoặc dùng lệnh rút gọn py nếu máy cài Python Launcher:
  py -B lanchat.py
  ```
- **Chạy thông thường (tạo cache)**:
  ```bash
  python lanchat.py
  # hoặc:
  py lanchat.py
  ```

#### Trên macOS / Linux:
*(Hệ điều hành macOS và Linux thường dùng lệnh `python3`)*
- **Chạy không tạo cache (gợi ý)**:
  ```bash
  python3 -B lanchat.py
  ```
- **Chạy thông thường (tạo cache)**:
  ```bash
  python3 lanchat.py
  ```

---

### Các cách chạy thử nghiệm

#### Cách 1 — Mở qua giao diện đăng nhập (mặc định)
Chạy lệnh khởi động, ứng dụng sẽ mở hộp thoại để bạn nhập tên hiển thị và tự động dò tìm cổng TCP còn trống:
- Windows: `python -B lanchat.py`
- macOS / Linux: `python3 -B lanchat.py`

#### Cách 2 — Chạy nhanh qua dòng lệnh (CLI arguments)
Bạn có thể truyền trực tiếp tên và cổng để vào thẳng giao diện chat mà không cần qua bước đăng nhập (rất tiện khi cần mở nhanh nhiều cửa sổ để test trên cùng một máy):

- **Cửa sổ 1**:
  - Windows: `python -B lanchat.py --name Khang --port 5000`
  - macOS/Linux: `python3 -B lanchat.py --name Nghia --port 5000`
- **Cửa sổ 2**:
  - Windows: `python -B lanchat.py --name Kiet --port 5001`
  - macOS/Linux: `python3 -B lanchat.py --name Camoi --port 5001`

---

### Khi chạy trên 2 máy khác nhau qua mạng LAN / Wi-Fi
1. Đảm bảo cả hai máy cùng kết nối chung một mạng Wi-Fi hoặc mạng LAN nội bộ.
2. Trên mỗi máy, khởi động ứng dụng và nhập tên khác nhau.
3. Trên Windows, nếu có hộp thoại tường lửa xuất hiện (hoặc bấm nút **Mở Firewall** trên thanh công cụ), hãy chọn **Allow / Yes** để hệ điều hành cho phép nhận gói tin mạng.