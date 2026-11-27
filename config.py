"""Cấu hình hằng số toàn cục và đường dẫn thư mục dự án LAN Chat."""

import os

# Đường dẫn tuyệt đối tới thư mục gốc dự án LAN_Chat/
BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))

# Thư mục lưu tệp nhận được nằm bên trong dự án
DOWNLOADS_DIR: str = os.path.join(BASE_DIR, "downloads")


def ensure_downloads_dir() -> str:
    """Tạo thư mục downloads/ nếu chưa tồn tại và trả về đường dẫn tuyệt đối."""
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    return DOWNLOADS_DIR


# Tự động đảm bảo thư mục downloads/ luôn sẵn sàng khi import config
ensure_downloads_dir()

# Thông tin ứng dụng
APP_NAME: str = "LAN Chat"

# Cấu hình cổng mạng (Native Socket UDP + TCP)
UDP_PORT: int = 9999
TCP_PORT_START: int = 5000
TCP_PORT_END: int = 5050

# Chu kỳ và thời gian chờ mạng
UDP_BROADCAST_INTERVAL: float = 3.0
PEER_TIMEOUT_SECONDS: float = 10.0
UDP_SOCKET_TIMEOUT: float = 1.0
TCP_ACCEPT_TIMEOUT: float = 1.0
TCP_RECV_TIMEOUT: float = 1.0
TCP_CONNECT_TIMEOUT: float = 5.0

# Kích thước khối truyền tệp (64 KB)
CHUNK_SIZE: int = 65536

# Chu kỳ rút sự kiện từ gui_queue của luồng chính Tkinter (ms)
GUI_POLL_INTERVAL_MS: int = 50

# Trạng thái người dùng hợp lệ
STATUS_ONLINE: str = "online"
STATUS_AWAY: str = "away"
VALID_STATUSES: tuple[str, ...] = (STATUS_ONLINE, STATUS_AWAY)

# Tên quy tắc Windows Firewall cố định
FIREWALL_RULE_UDP: str = "LAN_Chat_Allow_UDP"
FIREWALL_RULE_TCP: str = "LAN_Chat_Allow_TCP"
