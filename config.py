# file cấu hình mấy hằng số chung cho toàn bộ app lan chat
# các file khác như lanchat.py, protocol.py, tcp_manager.py, main_window.py... deu import tu day qua de dung chung

import os

# __file__ la bien dac biet cua python chua duong dan cua chinh file config.py nay
# os.path.abspath bien no thanh duong dan tuyet doi day du tu o dia (vd: D:\...\LAN_Chat\config.py)
# os.path.dirname lay thu muc cha chua no, tuc la thu muc goc LAN_Chat/
# lam the nay de khi chay code o bat ky dau, terminal o thu muc nao thi app van tim dung thu muc goc
BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))

# gom thu muc downloads vao ngay ben trong thu muc goc du an cho de quan ly
# bien nay se duoc file_transfer.py lay de biet cho luu file va main_window.py lay de mo thu muc
DOWNLOADS_DIR: str = os.path.join(BASE_DIR, "downloads")


def ensure_downloads_dir() -> str:
    # ham nay dam bao thu muc downloads luon ton tai tren may
    # os.makedirs tao thu muc, con tham so exist_ok=True rat hay o cho: neu thu muc da co roi thi no bo qua k bao loi
    # neu k co exist_ok=True thi chay lan 2 se bi FileExistsError lam văng app
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    return DOWNLOADS_DIR


# goi luon ham nay ngay khi file config duoc import de thu muc downloads san sang truoc
ensure_downloads_dir()

# ten app dung lam tieu de tren thanh title bar, cua so login va giao dien chinh
# duoc lanchat.py, login_window.py va main_window.py lay qua de hien thi
APP_NAME: str = "Cá Mồi"

# --- cac thong so cong mang socket ---
# cong 9999 la cong udp co dinh, duoc udp_discovery.py va login_window.py dung de ban va bat goi tin hello
UDP_PORT: int = 9999
# dai cong tcp tu 5000 toi 5050 duoc net_utils.py (ham find_free_tcp_port) dung de quet tim port trong
# va tcp_manager.py dung lam cong lang nghe ket noi chat va truyen file
TCP_PORT_START: int = 5000
TCP_PORT_END: int = 5050

# --- cac moc thoi gian timeout va chu ky ---
# udp_discovery.py se dung bien nay lam chu ky ngu (3 giay) truoc khi ban goi hello tiep theo
UDP_BROADCAST_INTERVAL: float = 3.0
# udp_discovery.py va login_window.py dung moc 10 giay: neu qua 10s k thay may nao phat hello thi coi nhu offline
PEER_TIMEOUT_SECONDS: float = 10.0
# timeout cho socket udp khi goi recvfrom, de vong lap while k bi treo cung ngac ma sau 1s k co tin se chay tiep
UDP_SOCKET_TIMEOUT: float = 1.0
# timeout cho lenh accept() cua socket server tcp trong tcp_manager.py
TCP_ACCEPT_TIMEOUT: float = 1.0
# timeout cho lenh recv() doc du lieu tcp
TCP_RECV_TIMEOUT: float = 1.0
# thoi gian cho toi da khi goi connect() tcp sang may khac (qua 5s k duoc la bao loi chu k de treo)
TCP_CONNECT_TIMEOUT: float = 5.0

# kich thuoc moi cuc du lieu cat nho khi doc file va ban qua mang (65536 byte = dung 64 KB)
# duoc file_transfer.py lay dung trong vong lap f.read(CHUNK_SIZE)
CHUNK_SIZE: int = 65536

# chu ky tinh bang mili giay (ms) de main_window.py goi root.after(50, ...)
# cu 50ms luong gui lai vao hang doi rut tin nhan moi ra ve len man hinh
GUI_POLL_INTERVAL_MS: int = 50

# hai chuoi quy dinh trang thai cua ng dung, duoc protocol.py va state.py dung de kiem tra hop le
STATUS_ONLINE: str = "online"
STATUS_AWAY: str = "away"
# dung tuple gom cac status hop le de dung cau lenh 'if status not in VALID_STATUSES' kiem tra nhanh
VALID_STATUSES: tuple[str, ...] = (STATUS_ONLINE, STATUS_AWAY)

# ten 2 quy tac firewall dat tren windows duoc net_utils.py (ham allow_windows_firewall) dung khi goi netsh
# mot rule cho udp port 9999 va mot rule cho dai tcp port 5000-5050
FIREWALL_RULE_UDP: str = "LAN_Chat_Allow_UDP"
FIREWALL_RULE_TCP: str = "LAN_Chat_Allow_TCP"
