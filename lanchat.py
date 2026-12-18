# file khoi dong chinh cua ung dung chat lan p2p qua socket

from __future__ import annotations

import argparse
import sys

# import may cai cau hinh co ban, ham kiem tra ten va may class quan ly mang, giao dien
from config import APP_NAME, TCP_PORT_END, TCP_PORT_START, ensure_downloads_dir
from core.protocol import sanitize_name
from core.state import SharedState
from network.file_transfer import FileTransferManager
from network.net_utils import find_free_tcp_port, get_local_ip
from network.tcp_manager import TCPManager
from network.udp_discovery import UDPBroadcaster, UDPListener
from ui.login_window import LoginWindow
from ui.main_window import MainWindow


def _configure_utf8_console() -> None:
    # may windows hay bi loi font tieng viet khi print ra terminal nen phai ep ve utf-8 cho chac an
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                # ep encoding utf-8 va loi thi thay bang ky tu thay the chu k văng loi crash chuong trinh
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # cho phep truyen tham so tu terminal neu muon chay nhanh test nhieu cua so
    parser = argparse.ArgumentParser(
        prog="lanchat.py",
        description=f"{APP_NAME} - Ứng dụng Chat & Chia sẻ tệp P2P trên mạng LAN",
    )
    # truyen --name de bo qua buoc nhap ten o man hinh login
    parser.add_argument(
        "--name",
        type=str,
        default="",
        help="Tên hiển thị (bỏ qua cửa sổ đăng nhập nếu được truyền)",
    )
    # truyen --port neu muon chi dinh luon cong tcp lang nghe
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Cổng TCP lắng nghe (tự động chọn cổng trống nếu bỏ qua)",
    )
    return parser.parse_args(argv)


def main() -> int:
    # chinh utf8 cho console windows khoi loi font
    _configure_utf8_console()
    # chac chan co thu muc downloads de luu file khi ng khac gui qua
    ensure_downloads_dir()

    # lay cac tham so truyen vao tu dong lenh neu co
    args = parse_args()
    display_name = ""
    tcp_port = 0

    # neu ng dung truyen san ten qua tham so dong lenh thi lay luon
    if args.name.strip():
        try:
            # loc sach may ky tu dac biet nhu | or xuong dong tranh lam hong goi tin
            display_name = sanitize_name(args.name)
        except ValueError as exc:
            # ten k hop le thi bao loi roi thoat luon
            print(f"[!] Tên không hợp lệ: {exc}", file=sys.stderr)
            return 1

        # neu co truyen port hop le tu 1 den 65535 thi lay, k thi tu do tim port con trong
        if args.port and 1 <= args.port <= 65535:
            tcp_port = int(args.port)
        else:
            tcp_port = find_free_tcp_port(TCP_PORT_START, TCP_PORT_END)
    else:
        # k truyen tham so thi bat cua so dang nhap len cho ng dung go ten va chon port
        login = LoginWindow()
        login_res = login.run()
        # neu tat cua so or bam huy thi login_res se la None -> thoat ung dung nhe nhang
        if login_res is None:
            return 0
        display_name, tcp_port = login_res

    # lay ip lan that cua may hien tai (uu tien wifi co gateway)
    local_ip = get_local_ip()
    # khoi tao bo quan ly trang thai dung chung thread-safe cho ca luong mang va gui
    state = SharedState(my_name=display_name, my_port=tcp_port, my_ip=local_ip)

    # khoi tao cac module quan ly mang
    file_transfer = FileTransferManager(state)           # quan ly truyen/nhan file qua luong tcp rieng
    tcp_manager = TCPManager(state, file_transfer)       # quan ly cac ket noi tcp chat van ban
    udp_listener = UDPListener(state)                    # luong lang nghe goi hello tu cac may khac trong lan
    udp_broadcaster = UDPBroadcaster(state)              # luong ban broadcast goi hello bao danh

    # bat server tcp lang nghe ket noi den, neu trung port bi loi thi in thong bao va dung
    try:
        tcp_manager.start()
    except OSError as exc:
        print(
            f"[!] Không thể mở cổng TCP {tcp_port}: {exc}. Hãy thử cổng khác.",
            file=sys.stderr,
        )
        return 1

    # bat cac luong ngam chay udp de tim kiem peer
    udp_listener.start()
    udp_broadcaster.start()

    # mo cua so giao dien chinh cua ung dung
    app = MainWindow(state, tcp_manager)
    try:
        # chay vong lap su kien giao dien tk/customtkinter
        app.run()
    finally:
        # khi tat app thi phai dong sach se toan bo socket dang mo de giai phong port
        tcp_manager.stop()

    return 0


# diem vao chuong trinh
if __name__ == "__main__":
    raise SystemExit(main())
