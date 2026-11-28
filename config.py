# file cấu hình mấy hằng số chung cho toàn bộ app lan chat

import os

# lấy đường dẫn tuyệt đối của thư mục chứa file config này để k bị lệch path khi chạy ở chỗ khác
BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))

# gom thư mục downloads vào trong thư mục gốc của project luôn cho gọn
DOWNLOADS_DIR: str = os.path.join(BASE_DIR, "downloads")


def ensure_downloads_dir() -> str:
    # tạo thư mục downloads nếu máy chưa có, exist_ok=True để nếu có rồi thì k bị báo lỗi văng app
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    return DOWNLOADS_DIR


# gọi luôn hàm này lúc import để chắc chắn có sẵn thư mục downloads lưu file
ensure_downloads_dir()

# tên hiển thị của app trên thanh tiêu đề và giao diện
APP_NAME: str = "Cá Mồi"

# mấy thông số cổng mạng dùng socket thuần
UDP_PORT: int = 9999          # cổng udp cố định để các máy bắn và lắng nghe gói hello tìm nhau
TCP_PORT_START: int = 5000    # dải cổng tcp bắt đầu dò từ 5000
TCP_PORT_END: int = 5050      # quét tới 5050 nếu mấy cổng trước bị chiếm

# các mốc thời gian timeout và chu kỳ lặp
UDP_BROADCAST_INTERVAL: float = 3.0  # cứ 3 giây bắn broadcast udp 1 lần báo danh
PEER_TIMEOUT_SECONDS: float = 10.0   # sau 10 giây mà k thấy ng ta bắn tin hello thì coi như ng ta offline
UDP_SOCKET_TIMEOUT: float = 1.0      # timeout đọc socket udp để vòng lặp k bị treo cứng ngắc
TCP_ACCEPT_TIMEOUT: float = 1.0      # timeout cho hàm accept kết nối tcp
TCP_RECV_TIMEOUT: float = 1.0        # timeout đọc dữ liệu tcp
TCP_CONNECT_TIMEOUT: float = 5.0     # thử kết nối tcp tới máy khác tối đa 5s, quá 5s k dc thì hủy

# kích thước mỗi cục dữ liệu cắt nhỏ khi gửi file, 64kb là vừa đẹp k bị nghẽn mạng
CHUNK_SIZE: int = 65536

# luồng gui tk/customtkinter cứ 50ms lại vào queue kiểm tra xem có tin nhắn or sự kiện mới k
GUI_POLL_INTERVAL_MS: int = 50

# trạng thái tài khoản, chỉ cho phép online or away
STATUS_ONLINE: str = "online"
STATUS_AWAY: str = "away"
VALID_STATUSES: tuple[str, ...] = (STATUS_ONLINE, STATUS_AWAY)

# tên rule để add vào firewall của windows k bị chặn cổng
FIREWALL_RULE_UDP: str = "LAN_Chat_Allow_UDP"
FIREWALL_RULE_TCP: str = "LAN_Chat_Allow_TCP"
