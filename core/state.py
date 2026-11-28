# noi luu tru va dong bo trang thai toan bo ung dung (thread-safe dung lock va queue)
# tat ca cac luong mang (udp, tcp, file) va luong giao dien deu tuong tac voi file nay

from __future__ import annotations

import copy
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

# lay thoi gian timeout cua peer (10s), trang thai online mac dinh va danh sach trang thai tu config.py
from config import PEER_TIMEOUT_SECONDS, STATUS_ONLINE, VALID_STATUSES


@dataclass
class PeerInfo:
    # thong tin cua 1 peer trong mang lan gom ten, ip, port tcp, status va moc thoi gian nhan tin cuoi
    # class nay dung kieu dataclass de luu tru thong tin gon gang, de doc
    name: str
    ip: str
    port: int
    status: str
    # time.monotonic de tinh khoang thoi gian troi qua k bi anh huong neu he thong doi gio
    # dung default_factory de moi lan tao doi tuong PeerInfo moi thi lay gio he thong tai luc do
    last_seen: float = field(default_factory=time.monotonic)


class SharedState:
    # class trung tam quan ly du lieu, thread nao muon doc ghi deu qua day de k bi xung dot du lieu (race condition)
    # doi tuong nay dc khoi tao 1 lan duy nhat o file lanchat.py roi truyen tham chieu vao cac luong khac

    def __init__(self, my_name: str, my_port: int, my_ip: str = "127.0.0.1") -> None:
        # lock de tranh truong hop 2 thread cung sua dict hay bien cung mot luc lam hong bo nho
        self._lock = threading.Lock()
        self.my_name: str = my_name
        self.my_port: int = int(my_port)
        self.my_ip: str = my_ip
        self.my_status: str = STATUS_ONLINE

        # hang doi gui_queue de cac luong mang day su kien ve cho luong giao dien tk xu ly
        # luong mang tuyet doi k dc sua truc tiep vao widget giao dien de tranh bi crash (nguyen tac cua tkinter)
        # ben ui/main_window.py se co ham _poll_gui_queue chay moi 50ms de rut cac su kien tu hang doi nay ra cap nhat ui
        self.gui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        # co stop_event de bao tat ca cac luong ngam (broadcaster, listener, tcp, file) dung lai khi tat ung dung
        self.stop_event: threading.Event = threading.Event()
        # co nay dung de danh thuc luong udp broadcaster phat ngay goi hello moi khi user doi trang thai ma k can doi 3s
        self.status_wakeup_event: threading.Event = threading.Event()

        # danh sach may online trong lan: key la peer_name (str), value la doi tuong PeerInfo
        self._peers: dict[str, PeerInfo] = {}
        # lich su tin nhan (ca text, the file, thong bao he thong) luu theo peer_name
        self._chat_history: dict[str, list[dict[str, Any]]] = {}
        # luu tham chieu den the file theo transfer_id de cap nhat thanh % tien do cho nhanh (do phuc tap O(1))
        self._file_cards: dict[str, dict[str, Any]] = {}
        # dem so tin nhan chua doc cua tung ng de hien thi badge so do tren sidebar
        self._unread_counts: dict[str, int] = {}

        # ng minh dang mo chat (dung chung cho ca gui va lenh /chat tren terminal)
        self._active_peer: str | None = None
        # man hinh hien tai dang xem: co the la "terminal" or ten cua peer dang chat
        self._current_view: str = "terminal"

        # danh sach cac dong log he thong de hien thi len tab terminal
        self._terminal_logs: list[str] = []

    # --------------------------------------------------
    # hang doi su kien gui va ghi log he thong
    # --------------------------------------------------

    def emit_event(self, event_type: str, payload: Any = None) -> None:
        # nhet su kien vao hang doi de luong chinh tk doc ra xu ly
        # cac loai event_type gom: PEERS_CHANGED, CHAT_MSG, FILE_ADD, FILE_PROGRESS, FILE_DONE, FILE_ERROR, LOG, STATUS_CHANGED...
        self.gui_queue.put((event_type, payload))

    def log(self, message: str) -> None:
        # them moc thoi gian gio:phut:giay vao truoc noi dung log
        timestamp = time.strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {message}"
        with self._lock:
            self._terminal_logs.append(formatted)
            # neu log dai qua 2000 dong thi cat bot lay 1500 dong gan nhat cho nhe bo nho ram
            if len(self._terminal_logs) > 2000:
                self._terminal_logs = self._terminal_logs[-1500:]
        # ban su kien ve cho gui de no in dong log nay len man hinh terminal
        self.emit_event("LOG", formatted)

    def get_terminal_logs(self) -> list[str]:
        # lay ban copy danh sach log tranh bi loi khi thread khac dang append
        with self._lock:
            return list(self._terminal_logs)

    # --------------------------------------------------
    # trang thai cua ban than (online or away)
    # --------------------------------------------------

    def get_my_status(self) -> str:
        # lay trang thai hien tai cua minh co dung lock an toan
        with self._lock:
            return self.my_status

    def set_my_status(self, new_status: str, notify_ui: bool = True) -> bool:
        # cap nhat trang thai cua minh (online hoac away)
        # dc goi khi ng dung chon trang thai tren giao dien hoac go lenh /status
        if new_status not in VALID_STATUSES:
            return False
        with self._lock:
            changed = self.my_status != new_status
            self.my_status = new_status
        # danh thuc luong broadcaster phat goi hello ngay lap tuc ma k can cho het 3s
        self.status_wakeup_event.set()
        if notify_ui:
            self.emit_event("STATUS_CHANGED", new_status)
        if changed:
            self.log(f"[*] Status changed to {new_status}")
        return True

    # --------------------------------------------------
    # quan ly danh sach peer tim duoc qua udp
    # --------------------------------------------------

    @staticmethod
    def _is_better_ip(current_ip: str, candidate_ip: str) -> bool:
        # uu tien ip lan/wifi that hon la may dai 127.x or apipa 169.254.x
        # vi nhieu may chay may ao vmware co nhieu card mang ao phat ip ao
        if current_ip == candidate_ip:
            return False
        if current_ip.startswith("127.") and not candidate_ip.startswith("127."):
            return True
        if current_ip.startswith("169.254.") and not candidate_ip.startswith("169.254."):
            return True
        return False

    def upsert_peer(self, name: str, ip: str, port: int, status: str) -> None:
        # them hoac cap nhat thong tin peer khi nhan dc goi hello qua udp
        # ham nay dc goi o network/udp_discovery.py trong luong UDPListener
        # bo qua goi hello cua chinh may minh ban ra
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
                # chua co trong danh sach thi tao moi
                self._peers[name] = PeerInfo(
                    name=name,
                    ip=ip,
                    port=int(port),
                    status=status,
                    last_seen=now,
                )
                is_new = True
            else:
                # da co roi thi cap nhat lai port, ip, status va moc thoi gian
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

        # neu co peer moi or thay doi trang thai thi ban su kien de gui render lai sidebar danh sach ng dung
        if is_new:
            self.log(f"[*] {name} online ({ip}:{port}) [{status}]")
            self.emit_event("PEERS_CHANGED", None)
        elif status_changed or port_changed:
            if status_changed:
                self.log(f"[*] {name} status: {old_status} -> {status}")
            self.emit_event("PEERS_CHANGED", None)

    def remove_timed_out_peers(self, timeout_sec: float = PEER_TIMEOUT_SECONDS) -> list[str]:
        # xoa may peer qua 10s k thay phat tin hieu hello
        # dc goi dinh ky boi luong UDPListener o file network/udp_discovery.py
        now = time.monotonic()
        removed: list[str] = []
        active_cleared = False

        with self._lock:
            # tim danh sach peer da bi qua han timeout so voi moc now
            expired_names = [
                name
                for name, peer in self._peers.items()
                if (now - peer.last_seen) > timeout_sec
            ]
            for name in expired_names:
                del self._peers[name]
                removed.append(name)
                # neu dang chat vs ng nay ma ng ta offline thi reset active_peer
                if self._active_peer == name:
                    self._active_peer = None
                    active_cleared = True

        for name in removed:
            self.log(f"[*] {name} offline (timeout > {int(timeout_sec)}s)")

        # neu co ng bi xoa thi cap nhat lai giao dien
        if removed:
            if active_cleared:
                self.emit_event("ACTIVE_PEER_OFFLINE", removed)
            self.emit_event("PEERS_CHANGED", None)

        return removed

    def get_peers(self) -> list[PeerInfo]:
        # lay danh sach peer va sap xep theo bang chu cai a-z
        # tao ra ban sao cac doi tuong PeerInfo de giao dien doc an toan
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
        # tim peer theo ten chinh xac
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
        # ho tro tim peer bang ten chinh xac, or ten viet hoa/thuong, or so thu tu 1, 2, 3...
        # ham nay giup nguoi dung go lenh tren terminal de hon, vi du go /chat 1 thay vi /chat Khang
        q = query.strip()
        if not q:
            return None

        peers = self.get_peers()
        # neu nhap so thi lay theo index (bat dau tu 1)
        if q.isdigit():
            idx = int(q) - 1
            if 0 <= idx < len(peers):
                return peers[idx]
            return None

        # tim khop ten chinh xac truoc
        for p in peers:
            if p.name == q:
                return p
        # k dc thi tim k phan biet hoa thuong
        q_lower = q.lower()
        for p in peers:
            if p.name.lower() == q_lower:
                return p
        return None

    # --------------------------------------------------
    # quan ly nguoi dang chat, view hien tai va tin chua doc
    # --------------------------------------------------

    def set_current_view(self, view_name: str) -> None:
        # set man hinh dang xem, neu xem tin cua ai thi clear unread cua ng do luon
        # dc goi khi ng dung bam vao mot ng tren sidebar giao dien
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
        # lay ten view hien tai dang hien tren man hinh
        with self._lock:
            return self._current_view

    def set_active_peer(self, peer_name: str | None) -> None:
        # chon ng muon chat (dung cho lenh /chat tren terminal hoac khi click sidebar)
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
        # lay ten ng dang duoc chon de chat
        with self._lock:
            return self._active_peer

    def get_unread_count(self, peer_name: str) -> int:
        # lay so tin nhan chua doc cua 1 peer cu the
        with self._lock:
            return self._unread_counts.get(peer_name, 0)

    def clear_unread(self, peer_name: str) -> None:
        # xoa so tin nhan chua doc cua ng nay ve 0
        changed = False
        with self._lock:
            if self._unread_counts.get(peer_name, 0) > 0:
                self._unread_counts[peer_name] = 0
                changed = True
        if changed:
            self.emit_event("PEERS_CHANGED", None)

    # --------------------------------------------------
    # quan ly lich su tin nhan va the gui/nhan file
    # --------------------------------------------------

    def add_text_message(
        self,
        peer_name: str,
        sender: str,
        text: str,
        is_me: bool,
        kind: str = "text",
    ) -> dict[str, Any]:
        # tao mot item tin nhan text moi
        # dc goi o network/tcp_manager.py khi nhan tin nhan tu ng khac den, hoac gui tin di
        # uuid4().hex tao chuoi id ngau nhien duy nhat cho tin nhan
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
            # them vao lich su chat cua peer nay
            self._chat_history.setdefault(peer_name, []).append(item)
            # neu k phai minh gui va dang k mo xem chat cua ng do thi tang dem unread len
            if not is_me and kind == "text":
                if self._current_view != peer_name:
                    unread_after = self._unread_counts.get(peer_name, 0) + 1
                    self._unread_counts[peer_name] = unread_after
                    should_notify_unread = True
                    if self._current_view == "terminal" and self._active_peer == peer_name:
                        is_terminal_active_peer = True

        # ban su kien CHAT_MSG de giao dien render bong bong tin nhan
        self.emit_event("CHAT_MSG", {"peer": peer_name, "item": copy.deepcopy(item)})

        # thong bao tin moi ra tab log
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
        # tao the file tren giao dien de theo doi tien trinh upload/download
        # dc goi o file network/file_transfer.py khi bat dau truyen or nhan file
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
        # tinh phan tram tien do truyen file roi cap nhat vao the file
        # dc goi o network/file_transfer.py moi khi doc hoac ghi xong 1 chunk du lieu
        pct = 100.0 if total <= 0 else min(100.0, (transferred * 100.0) / total)
        with self._lock:
            card = self._file_cards.get(transfer_id)
            if card is not None:
                card["progress"] = pct

        # bao cho giao dien keo thanh progress bar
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
        # danh dau da truyen file thanh cong 100%
        # dc goi o network/file_transfer.py khi truyen xong toan bo file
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
        # danh dau file bi loi truyen giua chung (dut cap, dong ket noi...)
        # dc goi o network/file_transfer.py khi xay ra ngoai le trong luc truyen file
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
        # lay ban deepcopy lich su chat cua peer tranh bi thread khac sua lam loi giao dien
        # dc goi o ui/main_window.py khi nguoi dung bam chuyen qua xem cua so chat cua peer nay
        with self._lock:
            history = self._chat_history.get(peer_name, [])
            return copy.deepcopy(history)
