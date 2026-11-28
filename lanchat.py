# file khoi dong chinh cua toan bo ung dung chat lan p2p qua socket
# day la entry point: file dau tien duoc goi khi ban go lenh python lanchat.py

from __future__ import annotations

# thu vien co san cua python de bat tham so dong lenh nhu --name, --port
import argparse
# thu vien sys de thao tac voi he thong, luong stdout/stderr va thoat chuong trinh
import sys

# lay may cai hang so tu file config.py sang
from config import APP_NAME, TCP_PORT_END, TCP_PORT_START, ensure_downloads_dir
# ham sanitize_name tu core/protocol.py de loc bo ky tu xau (| va \n) tranh lam rach format goi tin
from core.protocol import sanitize_name
# class SharedState tu core/state.py: noi luu tru toan bo bien trang thai, danh sach peer, lich su chat
from core.state import SharedState
# class FileTransferManager tu network/file_transfer.py: quan ly truyen nhan file qua ket noi tcp phu
from network.file_transfer import FileTransferManager
# 2 ham tien ich mang tu network/net_utils.py: tu tim port trong va lay ip wifi/lan that
from network.net_utils import find_free_tcp_port, get_local_ip
# class TCPManager tu network/tcp_manager.py: quan ly may socket tcp de chat va ket noi den may khac
from network.tcp_manager import TCPManager
# 2 luong udp tu network/udp_discovery.py: mot luong phat hello, mot luong nghe hello
from network.udp_discovery import UDPBroadcaster, UDPListener
# class LoginWindow tu ui/login_window.py: giao dien hop thoai dang nhap ban dau
from ui.login_window import LoginWindow
# class MainWindow tu ui/main_window.py: giao dien cua so chat chinh phong cach zalo
from ui.main_window import MainWindow


def _configure_utf8_console() -> None:
    # tren he dieu hanh windows, terminal cmd hoac powershell thuong dung ma trang cp1258 hoac cp437
    # nen khi in tieng viet co dau ra man hinh rat hay bi loi UnicodeEncodeError lam văng app
    # doan nay lap qua ca luong xuat chuan stdout va luong bao loi stderr de ep no dung utf-8
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                # ep encoding ve utf-8; errors="replace" de neu gap ky tu la thi thay bang dau cham hoi chu k văng loi
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # dung thu vien argparse de phan tich tham so neu nguoi dung chay lenh kem co trong terminal
    # vi du: python lanchat.py --name Quan --port 5000
    parser = argparse.ArgumentParser(
        prog="lanchat.py",
        description=f"{APP_NAME} - Ứng dụng Chat & Chia sẻ tệp P2P trên mạng LAN",
    )
    # co --name: truyen ten ng dung muon dat, neu co co nay thi app se bo qua cua so dang nhap
    parser.add_argument(
        "--name",
        type=str,
        default="",
        help="Tên hiển thị (bỏ qua cửa sổ đăng nhập nếu được truyền)",
    )
    # co --port: chi dinh cong tcp lang nghe ket noi chat
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Cổng TCP lắng nghe (tự động chọn cổng trống nếu bỏ qua)",
    )
    return parser.parse_args(argv)


def main() -> int:
    # 1. cau hinh console ve utf-8 tranh loi font tieng viet
    _configure_utf8_console()
    # 2. goi ham nay ben config.py de dam bao thu muc downloads/ da duoc tao san tren may
    ensure_downloads_dir()

    # 3. doc tham so dong lenh neu co
    args = parse_args()
    display_name = ""
    tcp_port = 0

    # neu ng dung da truyen ten qua dong lenh (--name)
    if args.name.strip():
        try:
            # goi ham sanitize_name ben protocol.py de lam sach ten
            display_name = sanitize_name(args.name)
        except ValueError as exc:
            # ten rong or chi toan dau cach thi in bao loi roi dung luon
            print(f"[!] Tên không hợp lệ: {exc}", file=sys.stderr)
            return 1

        # neu co truyen port hop le tu 1 den 65535 thi lay port do
        if args.port and 1 <= args.port <= 65535:
            tcp_port = int(args.port)
        else:
            # neu k truyen port thi goi ham find_free_tcp_port ben net_utils.py de tu tim port trong tu 5000 den 5050
            tcp_port = find_free_tcp_port(TCP_PORT_START, TCP_PORT_END)
    else:
        # neu k truyen tham so dong lenh thi bat hop thoai LoginWindow len
        login = LoginWindow()
        # ham login.run() se bat vong lap tkinter va block o day cho toi khi ng dung bam 'Vao' hoac tat cua so
        login_res = login.run()
        # neu login_res la None nghia la ng dung da bam X tat cua so login -> thoat chuong trinh
        if login_res is None:
            return 0
        # login_res tra ve tuple gom (ten_ng_dung, cong_tcp)
        display_name, tcp_port = login_res

    # 4. goi ham get_local_ip ben net_utils.py de lay dia chi ip lan/wifi that cua may
    local_ip = get_local_ip()

    # 5. khoi tao doi tuong SharedState tu core/state.py de luu toan bo thong tin cua may minh va ban be
    # doi tuong state nay se duoc truyen xuyen suot vao tat ca cac module de cac luong dung chung
    state = SharedState(my_name=display_name, my_port=tcp_port, my_ip=local_ip)

    # 6. khoi tao cac doi tuong quan ly mang:
    # quan ly truyen file qua ket noi tcp phu
    file_transfer = FileTransferManager(state)
    # quan ly server tcp lang nghe va cac ket noi chat van ban toi ban be
    tcp_manager = TCPManager(state, file_transfer)
    # luong ngam lang nghe goi tin broadcast hello tu cac may khac qua udp cong 9999
    udp_listener = UDPListener(state)
    # luong ngam cu 3s lai ban 1 goi tin hello bao danh qua udp cong 9999
    udp_broadcaster = UDPBroadcaster(state)

    # 7. mo socket server tcp lang nghe ket noi den tren cong tcp_port
    try:
        tcp_manager.start()
    except OSError as exc:
        print(
            f"[!] Không thể mở cổng TCP {tcp_port}: {exc}. Hãy thử cổng khác.",
            file=sys.stderr,
        )
        return 1

    # 8. khoi dong 2 luong udp chay ngam de tu dong tim kiem may ban be trong mang lan
    udp_listener.start()
    udp_broadcaster.start()

    # 9. khoi tao giao dien chinh cua ung dung tu ui/main_window.py
    app = MainWindow(state, tcp_manager)
    try:
        # chay vong lap su kien giao dien (mainloop cua tkinter) - ham nay se block o day cho den khi dong app
        app.run()
    finally:
        # khoi finally cuc ky quan trong: bat ke app tat binh thuong hay bi loi crash giua chung
        # thi doan nay LUON LUON chay de goi tcp_manager.stop() dong sach se tat ca socket,
        # tranh bi treo port 5000 va treo luong chay ngam trong he thong
        tcp_manager.stop()

    return 0


# diem khoi dau cua file python: kiem tra neu file nay duoc chay truc tiep (chu k phai duoc import boi file khac)
if __name__ == "__main__":
    raise SystemExit(main())
