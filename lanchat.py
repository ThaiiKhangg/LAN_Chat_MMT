"""Entry point cho ứng dụng LAN Chat P2P (TCP + UDP Native Socket)."""

from __future__ import annotations

import argparse
import sys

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
    """Cấu hình UTF-8 an toàn cho stdout/stderr trên Windows."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Phân tích tham số dòng lệnh (--name, --port)."""
    parser = argparse.ArgumentParser(
        prog="lanchat.py",
        description=f"{APP_NAME} - Ứng dụng Chat & Chia sẻ tệp P2P trên mạng LAN",
    )
    parser.add_argument(
        "--name",
        type=str,
        default="",
        help="Tên hiển thị (bỏ qua cửa sổ đăng nhập nếu được truyền)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Cổng TCP lắng nghe (tự động chọn cổng trống nếu bỏ qua)",
    )
    return parser.parse_args(argv)


def main() -> int:
    _configure_utf8_console()
    ensure_downloads_dir()

    args = parse_args()
    display_name = ""
    tcp_port = 0

    if args.name.strip():
        try:
            display_name = sanitize_name(args.name)
        except ValueError as exc:
            print(f"[!] Tên không hợp lệ: {exc}", file=sys.stderr)
            return 1

        if args.port and 1 <= args.port <= 65535:
            tcp_port = int(args.port)
        else:
            tcp_port = find_free_tcp_port(TCP_PORT_START, TCP_PORT_END)
    else:
        login = LoginWindow()
        login_res = login.run()
        if login_res is None:
            return 0
        display_name, tcp_port = login_res

    local_ip = get_local_ip()
    state = SharedState(my_name=display_name, my_port=tcp_port, my_ip=local_ip)

    file_transfer = FileTransferManager(state)
    tcp_manager = TCPManager(state, file_transfer)
    udp_listener = UDPListener(state)
    udp_broadcaster = UDPBroadcaster(state)

    try:
        tcp_manager.start()
    except OSError as exc:
        print(
            f"[!] Không thể mở cổng TCP {tcp_port}: {exc}. Hãy thử cổng khác.",
            file=sys.stderr,
        )
        return 1

    udp_listener.start()
    udp_broadcaster.start()

    app = MainWindow(state, tcp_manager)
    try:
        app.run()
    finally:
        tcp_manager.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
