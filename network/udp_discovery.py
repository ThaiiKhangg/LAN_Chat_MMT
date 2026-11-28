# luong phat va lang nghe udp de tim peer trong mang lan
# dung giao thuc udp vi udp k can tao ket noi truoc, co the ban broadcast cho toan bo cac may trong lan

from __future__ import annotations

import os
import socket
import threading

# lay cac hang so cau hinh tu file config.py: thoi gian timeout, khoang thoi gian broadcast, port 9999
from config import (
    PEER_TIMEOUT_SECONDS,
    UDP_BROADCAST_INTERVAL,
    UDP_PORT,
    UDP_SOCKET_TIMEOUT,
)
# lay cac ham dong goi va giai ma goi tin hello tu file core/protocol.py
from core.protocol import decode_hello, encode_hello
# lay class SharedState tu file core/state.py de luu danh sach peer
from core.state import SharedState
# lay ham quet tat ca dia chi broadcast cac card mang tu file network/net_utils.py
from network.net_utils import get_broadcast_addresses


class UDPBroadcaster(threading.Thread):
    # luong chay ngam de cu 3 giay phat broadcast 1 goi hello bao danh
    # neu doi status thi danh thuc phat luon chu k can doi het 3s
    # class nay ke thua threading.Thread cua python de chay doc lap song song voi giao dien

    def __init__(self, state: SharedState) -> None:
        # daemon=True de khi luong chinh tat thi luong nay tu dong chet theo, k bi treo ung dung
        super().__init__(name="UDP-Broadcaster", daemon=True)
        self.state = state

    def run(self) -> None:
        # tao socket udp dung ipv4 (socket.AF_INET) va kieu goi tin khong huong ket noi (socket.SOCK_DGRAM)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # bat co SO_BROADCAST de he dieu hanh cho phep ban goi tin den dia chi broadcast (nhu 192.168.1.255 hoac 255.255.255.255)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.state.log(f"[*] UDP Broadcaster started (port {UDP_PORT}, interval {int(UDP_BROADCAST_INTERVAL)}s)")

            # vong lap chay lien tuc cho toi khi stop_event duoc set luc tat app
            while not self.state.stop_event.is_set():
                status = self.state.get_my_status()
                try:
                    # dong goi ban tin theo format: HELLO <name>|<tcp_port>|<status>
                    # goi ham encode_hello ben file core/protocol.py
                    packet = encode_hello(self.state.my_name, self.state.my_port, status)
                except ValueError as exc:
                    self.state.log(f"[!] Lỗi đóng gói UDP HELLO: {exc}")
                    break

                # lay danh sach tat ca dia chi broadcast (subnet broadcast cua cac card mang + 255.255.255.255)
                # goi ham get_broadcast_addresses ben file network/net_utils.py
                targets = get_broadcast_addresses()
                for bcast_ip in targets:
                    if self.state.stop_event.is_set():
                        break
                    try:
                        # ban goi tin qua cong udp 9999
                        sock.sendto(packet, (bcast_ip, UDP_PORT))
                    except OSError:
                        # neu mot card mang nao do bi loi sendto thi bo qua de cac card khac van gui tiep dc
                        continue

                # ngu toi da 3 giay (UDP_BROADCAST_INTERVAL), nhung neu co su kien doi status thi thuc day ngay lap tuc
                # ham wait cua Event giup tiet kiem cpu hon nhieu so voi viec sleep
                woken = self.state.status_wakeup_event.wait(timeout=UDP_BROADCAST_INTERVAL)
                if woken:
                    # reset lai co de cho lan tiep theo
                    self.state.status_wakeup_event.clear()
        finally:
            # dong socket khi ket thuc luong de giai phong tai nguyen he thong
            sock.close()


class UDPListener(threading.Thread):
    # luong lang nghe tren cong udp 9999 de nhan goi hello tu cac may khac trong mang lan

    def __init__(self, state: SharedState) -> None:
        # daemon=True de luong tu dong dung khi dong app
        super().__init__(name="UDP-Listener", daemon=True)
        self.state = state

    def run(self) -> None:
        # tao socket udp
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # bat SO_REUSEADDR de neu app vua tat mo lai k bi bao loi cong dang bi chiem (Address already in use)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # tren linux/mac neu co SO_REUSEPORT thi bat them cho chac
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass

            # bind vao tat ca cac card mang tren cong 9999 (chuoi rong "" tuong duong 0.0.0.0)
            try:
                sock.bind(("", UDP_PORT))
            except OSError as exc:
                self.state.log(
                    f"[!] Không thể bind UDP cổng {UDP_PORT}: {exc}. Kiểm tra tiến trình chiếm cổng hoặc Firewall."
                )
                return

            # set timeout 1 giay de recvfrom k bi block vo han, con co the thoat vong lap khi stop_event dc bat
            sock.settimeout(UDP_SOCKET_TIMEOUT)
            self.state.log(f"[*] UDP Listener bound on 0.0.0.0:{UDP_PORT}")

            while not self.state.stop_event.is_set():
                try:
                    # nhan toi da 4096 byte du lieu udp
                    # data la mang byte nhan dc, addr la tuple gom (ip_nguon, port_nguon)
                    data, addr = sock.recvfrom(4096)
                    # giai ma goi tin hello bang ham decode_hello o file core/protocol.py
                    parsed = decode_hello(data)
                    if parsed is not None:
                        peer_name, peer_port, peer_status = parsed
                        # addr[0] la dia chi ip cua ng gui, cap nhat vao danh sach peer trong SharedState
                        self.state.upsert_peer(peer_name, addr[0], peer_port, peer_status)
                except socket.timeout:
                    # timeout 1s het han ma k co goi tin thi bo qua, vong lap chay tiep de kiem tra stop_event
                    pass
                except OSError:
                    # neu socket bi dong bat ngo thi dung luon
                    if self.state.stop_event.is_set():
                        break

                # moi chu ky 1 giay thi quet xem co peer nao qua 10 giay k thay hello thi xoa khoi danh sach
                # ham remove_timed_out_peers dc dinh nghia ben file core/state.py
                self.state.remove_timed_out_peers(PEER_TIMEOUT_SECONDS)
        except Exception as exc:
            self.state.log(f"[!] Lỗi UDP Listener: {type(exc).__name__}: {exc}")
        finally:
            # giai phong socket
            sock.close()
