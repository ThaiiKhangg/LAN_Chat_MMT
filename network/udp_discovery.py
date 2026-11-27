"""Luồng UDP Discovery: phát HELLO định kỳ mỗi 3s và lắng nghe peer với timeout 10s."""

from __future__ import annotations

import os
import socket
import threading

from config import (
    PEER_TIMEOUT_SECONDS,
    UDP_BROADCAST_INTERVAL,
    UDP_PORT,
    UDP_SOCKET_TIMEOUT,
)
from core.protocol import decode_hello, encode_hello
from core.state import SharedState
from network.net_utils import get_broadcast_addresses


class UDPBroadcaster(threading.Thread):
    """Luồng phát gói UDP HELLO mỗi 3 giây và phát ngay khi đổi trạng thái."""

    def __init__(self, state: SharedState) -> None:
        super().__init__(name="UDP-Broadcaster", daemon=True)
        self.state = state

    def run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.state.log(f"[*] UDP Broadcaster started (port {UDP_PORT}, interval {int(UDP_BROADCAST_INTERVAL)}s)")

            while not self.state.stop_event.is_set():
                status = self.state.get_my_status()
                try:
                    packet = encode_hello(self.state.my_name, self.state.my_port, status)
                except ValueError as exc:
                    self.state.log(f"[!] Lỗi đóng gói UDP HELLO: {exc}")
                    break

                targets = get_broadcast_addresses()
                for bcast_ip in targets:
                    if self.state.stop_event.is_set():
                        break
                    try:
                        sock.sendto(packet, (bcast_ip, UDP_PORT))
                    except OSError:
                        # Bỏ qua lỗi tạm thời trên một card mạng để các card khác vẫn gửi được
                        continue

                # Ngủ tối đa 3s nhưng thức dậy ngay khi có sự kiện đổi status hoặc thoát
                woken = self.state.status_wakeup_event.wait(timeout=UDP_BROADCAST_INTERVAL)
                if woken:
                    self.state.status_wakeup_event.clear()
        finally:
            sock.close()


class UDPListener(threading.Thread):
    """Luồng lắng nghe UDP trên cổng 9999 và loại bỏ peer quá hạn > 10s."""

    def __init__(self, state: SharedState) -> None:
        super().__init__(name="UDP-Listener", daemon=True)
        self.state = state

    def run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass

            try:
                sock.bind(("", UDP_PORT))
            except OSError as exc:
                self.state.log(
                    f"[!] Không thể bind UDP cổng {UDP_PORT}: {exc}. Kiểm tra tiến trình chiếm cổng hoặc Firewall."
                )
                return

            sock.settimeout(UDP_SOCKET_TIMEOUT)
            self.state.log(f"[*] UDP Listener bound on 0.0.0.0:{UDP_PORT}")

            while not self.state.stop_event.is_set():
                try:
                    data, addr = sock.recvfrom(4096)
                    parsed = decode_hello(data)
                    if parsed is not None:
                        peer_name, peer_port, peer_status = parsed
                        self.state.upsert_peer(peer_name, addr[0], peer_port, peer_status)
                except socket.timeout:
                    pass
                except OSError:
                    if self.state.stop_event.is_set():
                        break

                # Kiểm tra peer timeout > 10s mỗi chu kỳ 1s
                self.state.remove_timed_out_peers(PEER_TIMEOUT_SECONDS)
        except Exception as exc:
            self.state.log(f"[!] Lỗi UDP Listener: {type(exc).__name__}: {exc}")
        finally:
            sock.close()