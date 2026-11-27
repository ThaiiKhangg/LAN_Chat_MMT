"""Quản lý trạng thái dùng chung (Thread-safe SharedState) cho LAN Chat."""

from __future__ import annotations

import copy
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from config import PEER_TIMEOUT_SECONDS, STATUS_ONLINE, VALID_STATUSES


@dataclass
class PeerInfo:
    """Thông tin một peer đang hoạt động trên mạng LAN."""

    name: str
    ip: str
    port: int
    status: str
    last_seen: float = field(default_factory=time.monotonic)


class SharedState:
    """Lưu trữ và đồng bộ an toàn giữa luồng mạng và luồng GUI bằng Lock + Queue."""

    def __init__(self, my_name: str, my_port: int, my_ip: str = "127.0.0.1") -> None:
        self._lock = threading.Lock()
        self.my_name: str = my_name
        self.my_port: int = int(my_port)
        self.my_ip: str = my_ip
        self.my_status: str = STATUS_ONLINE

        # Hàng đợi sự kiện đẩy từ các luồng nền sang luồng chính GUI
        self.gui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        # Cờ báo hiệu dừng toàn bộ các luồng nền khi thoát ứng dụng
        self.stop_event: threading.Event = threading.Event()
        # Cờ đánh thức UDP Broadcaster phát ngay khi người dùng đổi trạng thái
        self.status_wakeup_event: threading.Event = threading.Event()

        # Danh sách peer đang online: key = peer_name
        self._peers: dict[str, PeerInfo] = {}
        # Lịch sử chat (tin nhắn + thẻ tệp + thông báo hệ thống) giữ lại cả phiên
        self._chat_history: dict[str, list[dict[str, Any]]] = {}
        # Chỉ mục tra nhanh thẻ tệp theo transfer_id để cập nhật % tiến độ
        self._file_cards: dict[str, dict[str, Any]] = {}
        # Số tin nhắn chưa đọc theo từng peer_name
        self._unread_counts: dict[str, int] = {}

        # Peer đang là đối tác chat hiện tại (dùng cho cả GUI Chat & Terminal /chat)
        self._active_peer: str | None = None
        # Tên màn hình đang hiển thị trên GUI ("terminal" hoặc tên peer)
        self._current_view: str = "terminal"

        # Lịch sử log hiển thị trong mục Terminal / Tài liệu
        self._terminal_logs: list[str] = []

    # ------------------------------------------------------------------
    # Hàng đợi sự kiện GUI & Log hệ thống
    # ------------------------------------------------------------------

    def emit_event(self, event_type: str, payload: Any = None) -> None:
        """Đẩy sự kiện an toàn vào gui_queue để luồng chính Tkinter xử lý."""
        self.gui_queue.put((event_type, payload))

    def log(self, message: str) -> None:
        """Ghi nhận một dòng log hệ thống và gửi về mục Terminal / Tài liệu."""
        timestamp = time.strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {message}"
        with self._lock:
            self._terminal_logs.append(formatted)
            if len(self._terminal_logs) > 2000:
                self._terminal_logs = self._terminal_logs[-1500:]
        self.emit_event("LOG", formatted)

    def get_terminal_logs(self) -> list[str]:
        """Trả về bản sao danh sách log hiện tại."""
        with self._lock:
            return list(self._terminal_logs)

    # ------------------------------------------------------------------
    # Trạng thái bản thân (Online / Away)
    # ------------------------------------------------------------------

    def get_my_status(self) -> str:
        """Lấy trạng thái hiện tại của người dùng."""
        with self._lock:
            return self.my_status

    def set_my_status(self, new_status: str, notify_ui: bool = True) -> bool:
        """Cập nhật trạng thái cá nhân, kích hoạt phát UDP ngay và đồng bộ UI."""
        if new_status not in VALID_STATUSES:
            return False
        with self._lock:
            changed = self.my_status != new_status
            self.my_status = new_status
        self.status_wakeup_event.set()
        if notify_ui:
            self.emit_event("STATUS_CHANGED", new_status)
        if changed:
            self.log(f"[*] Status changed to {new_status}")
        return True

    # ------------------------------------------------------------------
    # Quản lý Peer Discovery (UDP Presence)
    # ------------------------------------------------------------------

    @staticmethod
    def _is_better_ip(current_ip: str, candidate_ip: str) -> bool:
        """Ưu tiên địa chỉ LAN/Wi-Fi thật hơn loopback 127.x hoặc APIPA 169.254.x."""
        if current_ip == candidate_ip:
            return False
        if current_ip.startswith("127.") and not candidate_ip.startswith("127."):
            return True
        if current_ip.startswith("169.254.") and not candidate_ip.startswith("169.254."):
            return True
        return False

    def upsert_peer(self, name: str, ip: str, port: int, status: str) -> None:
        """Thêm mới hoặc cập nhật thông tin peer từ gói UDP HELLO."""
        # Lọc bỏ gói của chính bản thân dựa vào cặp (name, tcp_port)
        if name == self.my_name and int(port) == self.my_port:
            return

        now = time.monotonic()
        is_new = False
        status_changed = False
        old_status = ""
        port_changed = False

        with self._lock:
            existing = self._peers.get(name)
            if existing is None:
                self._peers[name] = PeerInfo(
                    name=name,
                    ip=ip,
                    port=int(port),
                    status=status,
                    last_seen=now,
                )
                is_new = True
            else:
                if existing.port != int(port):
                    existing.port = int(port)
                    existing.ip = ip
                    port_changed = True
                elif self._is_better_ip(existing.ip, ip):
                    existing.ip = ip
                if existing.status != status:
                    old_status = existing.status
                    existing.status = status
                    status_changed = True
                existing.last_seen = now

        if is_new:
            self.log(f"[*] {name} online ({ip}:{port}) [{status}]")
            self.emit_event("PEERS_CHANGED", None)
        elif status_changed or port_changed:
            if status_changed:
                self.log(f"[*] {name} status: {old_status} -> {status}")
            self.emit_event("PEERS_CHANGED", None)

    def remove_timed_out_peers(self, timeout_sec: float = PEER_TIMEOUT_SECONDS) -> list[str]:
        """Xóa các peer quá hạn không nhận được UDP HELLO; vẫn giữ lịch sử chat."""
        now = time.monotonic()
        removed: list[str] = []
        active_cleared = False

        with self._lock:
            expired_names = [
                name
                for name, peer in self._peers.items()
                if (now - peer.last_seen) > timeout_sec
            ]
            for name in expired_names:
                del self._peers[name]
                removed.append(name)
                if self._active_peer == name:
                    self._active_peer = None
                    active_cleared = True

        for name in removed:
            self.log(f"[*] {name} offline (timeout > {int(timeout_sec)}s)")

        if removed:
            if active_cleared:
                self.emit_event("ACTIVE_PEER_OFFLINE", removed)
            self.emit_event("PEERS_CHANGED", None)

        return removed

    def get_peers(self) -> list[PeerInfo]:
        """Trả về danh sách peer đang hoạt động sắp xếp ổn định theo tên."""
        with self._lock:
            items = [
                PeerInfo(
                    name=p.name,
                    ip=p.ip,
                    port=p.port,
                    status=p.status,
                    last_seen=p.last_seen,
                )
                for p in self._peers.values()
            ]
        items.sort(key=lambda p: p.name.lower())
        return items

    def get_peer(self, name: str) -> PeerInfo | None:
        """Tra cứu một peer đang online theo tên."""
        with self._lock:
            p = self._peers.get(name)
            if p is None:
                return None
            return PeerInfo(
                name=p.name,
                ip=p.ip,
                port=p.port,
                status=p.status,
                last_seen=p.last_seen,
            )

    def resolve_peer(self, query: str) -> PeerInfo | None:
        """Tìm peer theo tên chính xác (ưu tiên), không phân biệt hoa thường, hoặc số thứ tự 1-based."""
        q = query.strip()
        if not q:
            return None

        peers = self.get_peers()
        if q.isdigit():
            idx = int(q) - 1
            if 0 <= idx < len(peers):
                return peers[idx]
            return None

        for p in peers:
            if p.name == q:
                return p
        q_lower = q.lower()
        for p in peers:
            if p.name.lower() == q_lower:
                return p
        return None

    # ------------------------------------------------------------------
    # Đối tác chat & Màn hình hiện tại & Unread
    # ------------------------------------------------------------------

    def set_current_view(self, view_name: str) -> None:
        """Đặt màn hình đang xem ('terminal' hoặc tên peer)."""
        unread_cleared = False
        with self._lock:
            self._current_view = view_name
            if view_name != "terminal":
                self._active_peer = view_name
                if self._unread_counts.get(view_name, 0) > 0:
                    self._unread_counts[view_name] = 0
                    unread_cleared = True
        if unread_cleared:
            self.emit_event("PEERS_CHANGED", None)

    def get_current_view(self) -> str:
        """Lấy tên màn hình đang xem trên GUI."""
        with self._lock:
            return self._current_view

    def set_active_peer(self, peer_name: str | None) -> None:
        """Đặt đối tác chat hiện tại (dùng khi gọi /chat, /leave hoặc chọn trên sidebar)."""
        unread_cleared = False
        with self._lock:
            self._active_peer = peer_name
            if peer_name is not None and self._current_view == peer_name:
                if self._unread_counts.get(peer_name, 0) > 0:
                    self._unread_counts[peer_name] = 0
                    unread_cleared = True
        if unread_cleared:
            self.emit_event("PEERS_CHANGED", None)

    def get_active_peer(self) -> str | None:
        """Lấy tên đối tác chat hiện tại."""
        with self._lock:
            return self._active_peer

    def get_unread_count(self, peer_name: str) -> int:
        """Lấy số tin nhắn chưa đọc của một peer."""
        with self._lock:
            return self._unread_counts.get(peer_name, 0)

    def clear_unread(self, peer_name: str) -> None:
        """Xóa số tin nhắn chưa đọc của một peer."""
        changed = False
        with self._lock:
            if self._unread_counts.get(peer_name, 0) > 0:
                self._unread_counts[peer_name] = 0
                changed = True
        if changed:
            self.emit_event("PEERS_CHANGED", None)

    # ------------------------------------------------------------------
    # Lịch sử tin nhắn & Thẻ tệp
    # ------------------------------------------------------------------

    def add_text_message(
        self,
        peer_name: str,
        sender: str,
        text: str,
        is_me: bool,
        kind: str = "text",
    ) -> dict[str, Any]:
        """Thêm tin nhắn văn bản hoặc thông báo hệ thống vào lịch sử và báo GUI."""
        item: dict[str, Any] = {
            "item_id": uuid.uuid4().hex,
            "kind": kind,
            "sender": sender,
            "is_me": is_me,
            "text": text,
            "timestamp": time.strftime("%H:%M"),
        }

        unread_after = 0
        should_notify_unread = False
        is_terminal_active_peer = False

        with self._lock:
            self._chat_history.setdefault(peer_name, []).append(item)
            if not is_me and kind == "text":
                if self._current_view != peer_name:
                    unread_after = self._unread_counts.get(peer_name, 0) + 1
                    self._unread_counts[peer_name] = unread_after
                    should_notify_unread = True
                    if self._current_view == "terminal" and self._active_peer == peer_name:
                        is_terminal_active_peer = True

        self.emit_event("CHAT_MSG", {"peer": peer_name, "item": copy.deepcopy(item)})

        if should_notify_unread:
            if is_terminal_active_peer:
                self.log(f"[{peer_name}] {text}")
            else:
                self.log(f"[*] New message from {peer_name} ({unread_after} unread)")
            self.emit_event("PEERS_CHANGED", None)

        return item

    def add_file_card(
        self,
        peer_name: str,
        transfer_id: str,
        sender: str,
        filename: str,
        size_bytes: int,
        is_me: bool,
        filepath: str = "",
    ) -> dict[str, Any]:
        """Tạo thẻ tệp trong lịch sử chat của peer_name."""
        item: dict[str, Any] = {
            "item_id": transfer_id,
            "transfer_id": transfer_id,
            "kind": "file",
            "sender": sender,
            "is_me": is_me,
            "filename": filename,
            "size_bytes": int(size_bytes),
            "progress": 0.0,
            "status": "transferring",
            "filepath": filepath,
            "error_msg": "",
            "timestamp": time.strftime("%H:%M"),
        }

        unread_after = 0
        should_notify_unread = False

        with self._lock:
            self._chat_history.setdefault(peer_name, []).append(item)
            self._file_cards[transfer_id] = item
            if not is_me and self._current_view != peer_name:
                unread_after = self._unread_counts.get(peer_name, 0) + 1
                self._unread_counts[peer_name] = unread_after
                should_notify_unread = True

        self.emit_event("FILE_ADD", {"peer": peer_name, "item": copy.deepcopy(item)})

        if should_notify_unread:
            self.log(
                f"[*] Incoming file from {peer_name}: {filename} ({unread_after} unread)"
            )
            self.emit_event("PEERS_CHANGED", None)

        return item

    def update_file_progress(
        self, peer_name: str, transfer_id: str, transferred: int, total: int
    ) -> float:
        """Cập nhật phần trăm tiến độ của một thẻ tệp."""
        pct = 100.0 if total <= 0 else min(100.0, (transferred * 100.0) / total)
        with self._lock:
            card = self._file_cards.get(transfer_id)
            if card is not None:
                card["progress"] = pct

        self.emit_event(
            "FILE_PROGRESS",
            {
                "peer": peer_name,
                "transfer_id": transfer_id,
                "percent": pct,
                "transferred": transferred,
                "total": total,
            },
        )
        return pct

    def complete_file_card(
        self, peer_name: str, transfer_id: str, filepath: str, is_me: bool
    ) -> None:
        """Đánh dấu thẻ tệp hoàn tất 100%."""
        with self._lock:
            card = self._file_cards.get(transfer_id)
            if card is not None:
                card["progress"] = 100.0
                card["status"] = "done"
                card["filepath"] = filepath

        self.emit_event(
            "FILE_DONE",
            {
                "peer": peer_name,
                "transfer_id": transfer_id,
                "filepath": filepath,
                "is_me": is_me,
            },
        )

    def fail_file_card(self, peer_name: str, transfer_id: str, error_msg: str) -> None:
        """Đánh dấu thẻ tệp bị lỗi khi truyền/nhận."""
        with self._lock:
            card = self._file_cards.get(transfer_id)
            if card is not None:
                card["status"] = "error"
                card["error_msg"] = error_msg

        self.emit_event(
            "FILE_ERROR",
            {
                "peer": peer_name,
                "transfer_id": transfer_id,
                "error": error_msg,
            },
        )

    def get_chat_history(self, peer_name: str) -> list[dict[str, Any]]:
        """Trả về bản sao sâu lịch sử trò chuyện với một peer."""
        with self._lock:
            history = self._chat_history.get(peer_name, [])
            return copy.deepcopy(history)
