# quan ly ket noi tcp chat: lang nghe ket noi den, ket noi di, gui tin nhan va dong socket
# day la trung tam xu ly ket noi tcp 2 chieu (full-duplex) giua cac may voi nhau

from __future__ import annotations

import os
import queue
import socket
import threading

# lay cac moc timeout ket noi tu config.py
from config import TCP_ACCEPT_TIMEOUT, TCP_CONNECT_TIMEOUT, TCP_RECV_TIMEOUT
# lay cac ham dong goi va giai ma header tcp tu core/protocol.py
from core.protocol import (
    encode_bye,
    encode_ident,
    encode_msg,
    parse_header,
    recv_line,
    recv_msg_payload,
)
# lay SharedState tu core/state.py de cap nhat danh sach peer va tin nhan
from core.state import SharedState
# lay FileTransferManager tu network/file_transfer.py de dieu phoi khi co file toi
from network.file_transfer import FileTransferManager


class TCPManager:
    # class dieu phoi toan bo ket noi tcp trong app: ca server lang nghe lan client chu dong ket noi
    # dc khoi tao trong file lanchat.py khi app bat dau chay

    def __init__(self, state: SharedState, file_transfer: FileTransferManager) -> None:
        self.state = state
        self.file_transfer = file_transfer

        self._lock = threading.Lock()
        # luu socket chat chinh theo ten peer: dict[peer_name, socket] de tai su dung ket noi 2 chieu, tranh tao nhieu socket rac
        self._peer_sockets: dict[str, socket.socket] = {}
        # theo doi tat ca cac socket dang mo de khi thoat app co the dong sach se 100%
        self._all_sockets: set[socket.socket] = set()
        self._server_socket: socket.socket | None = None
        self._acceptor_thread: threading.Thread | None = None
        # hang doi gui tin nhan va ket noi de xu ly bat dong bo o luong sender rieng
        self._send_queue: queue.Queue[tuple[str, tuple]] = queue.Queue()
        self._sender_thread: threading.Thread | None = None
        # RLock (reentrant lock) de tranh deadlock khi cung 1 luong goi long nhau mo or dong socket
        self._send_lock = threading.RLock()

    def start(self) -> None:
        # bat dau mo server tcp lang nghe va khoi dong luong sender
        # dc goi tu lanchat.py ngay sau khi dang nhap thanh cong
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # bind vao port tcp da chon luc login (0.0.0.0 nghia la lang nghe tren moi card mang cua may)
        server.bind(("0.0.0.0", self.state.my_port))
        # backlog 32: hang doi cho phep toi da 32 ket noi dang cho accept cung luc
        server.listen(32)
        # timeout 1s de vong lap accept k bi treo cung, con thoat dc khi dong app bang stop_event
        server.settimeout(TCP_ACCEPT_TIMEOUT)

        self._server_socket = server
        # luong chap nhan ket noi den chay ngam (daemon=True)
        self._acceptor_thread = threading.Thread(
            target=self._accept_loop,
            name="TCP-Acceptor",
            daemon=True,
        )
        self._acceptor_thread.start()

        # luong xu ly cac tac vu gui tin nhan / ket noi rut tu hang doi
        self._sender_thread = threading.Thread(
            target=self._sender_loop,
            name="TCP-Sender",
            daemon=True,
        )
        self._sender_thread.start()
        self.state.log(
            f"[*] Listening TCP on {self.state.my_ip}:{self.state.my_port}"
        )

    def _sender_loop(self) -> None:
        # luong chay ngam rut tung yeu cau gui tin tu hang doi ra de xu ly
        # muc dich: k de luong giao dien phai doi I/O mang lam do lag man hinh
        while not self.state.stop_event.is_set():
            try:
                action, args = self._send_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if action == "STOP":
                break
            if action == "CONNECT":
                (peer_name,) = args
                self.connect_to_peer(peer_name)
            elif action == "SEND_TEXT":
                peer_name, text = args
                self.send_text(peer_name, text)
            elif action == "LEAVE":
                (peer_name,) = args
                self.leave_chat(peer_name)

    def enqueue_connect(self, peer_name: str) -> None:
        # day yeu cau ket noi vao hang doi de luong sender xu ly
        self._send_queue.put(("CONNECT", (peer_name,)))

    def enqueue_send_text(self, peer_name: str, text: str) -> None:
        # day tin nhan can gui vao hang doi, dc goi tu ui/main_window.py khi nguoi dung an gui tin
        self._send_queue.put(("SEND_TEXT", (peer_name, text)))

    def enqueue_leave(self, peer_name: str) -> None:
        # day yeu cau roi chat vao hang doi khi ng dung go /leave hoac chuyen chat
        self._send_queue.put(("LEAVE", (peer_name,)))

    def _track_socket(self, sock: socket.socket) -> None:
        # ghi nhan socket vao set de khi app thoat se dong sach se tat ca socket dang mo
        with self._lock:
            self._all_sockets.add(sock)

    def _untrack_socket(self, sock: socket.socket) -> None:
        # xoa socket khoi set quan ly
        with self._lock:
            self._all_sockets.discard(sock)

    @staticmethod
    def _safe_close(sock: socket.socket | None) -> None:
        # dong socket an toan: shutdown ca 2 chieu doc ghi (SHUT_RDWR) truoc roi moi close
        # dat trong try-except de neu socket da bi dong roi thi k bi nem loi
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _register_peer_socket(self, peer_name: str, sock: socket.socket) -> None:
        # luu socket chat dung chung cho peer de lan sau gui tin thi tai su dung luon
        with self._lock:
            self._peer_sockets[peer_name] = sock

    def _unregister_peer_socket(
        self, peer_name: str, sock: socket.socket | None = None
    ) -> None:
        # xoa socket khoi danh sach khi bi ngat ket noi
        with self._lock:
            current = self._peer_sockets.get(peer_name)
            if current is None:
                return
            if sock is None or current is sock:
                del self._peer_sockets[peer_name]

    def _get_peer_socket(self, peer_name: str) -> socket.socket | None:
        # lay socket ket noi hien tai cua peer (neu co)
        with self._lock:
            return self._peer_sockets.get(peer_name)

    def _accept_loop(self) -> None:
        # vong lap cho ket noi moi den tu may khac qua ham accept()
        while not self.state.stop_event.is_set() and self._server_socket is not None:
            try:
                conn, addr = self._server_socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            self._track_socket(conn)
            # moi khi co 1 may ket noi den thi bat 1 luong rieng xu ly may do de k chan cac may khac
            handler = threading.Thread(
                target=self._handle_incoming_connection,
                args=(conn, addr),
                name=f"TCP-Incoming-{addr[0]}:{addr[1]}",
                daemon=True,
            )
            handler.start()

    def _handle_incoming_connection(
        self, conn: socket.socket, addr: tuple[str, int]
    ) -> None:
        # xu ly ket noi moi den: doc header dau tien xem la chat hay gui file
        # nho dung recv_line o file core/protocol.py nen chi doc het dong header chu k doc lem du lieu
        peer_name: str | None = None
        try:
            conn.settimeout(TCP_RECV_TIMEOUT)
            first_line = ""
            idle_ticks = 0
            while not self.state.stop_event.is_set():
                try:
                    first_line = recv_line(conn)
                    break
                except socket.timeout:
                    idle_ticks += 1
                    # cho toi da 10s neu ben kia k gui gi thi ngat ket noi
                    if idle_ticks >= 10:
                        return

            if not first_line:
                return

            frame_type, args = parse_header(first_line)

            # neu header la FILE thi day qua module truyen file FileTransferManager xu ly, k dung vao phan chat
            if frame_type == "FILE":
                sender_name, filename, size_in_bytes = args
                self.file_transfer.receive_file(
                    conn, sender_name, filename, size_in_bytes
                )
                return

            # neu la ket noi chat thi bat buoc goi dau phai la IDENT (IDENT <name>|<port>)
            if frame_type != "IDENT":
                self.state.log(
                    f"[!] Kết nối từ {addr[0]}:{addr[1]} gửi khung đầu không hợp lệ: {frame_type}"
                )
                return

            peer_name, peer_port = args
            # cap nhat peer vao state de phong truong hop tcp den truoc ca goi hello udp
            self.state.upsert_peer(peer_name, addr[0], peer_port, "online")
            self._register_peer_socket(peer_name, conn)
            self.state.log(f"[*] {peer_name} connected TCP ({addr[0]}:{addr[1]})")

            # chuyen vao vong lap lang nghe tin nhan chat tren socket nay
            self._peer_recv_loop(conn, peer_name)

        except (ConnectionError, OSError, ValueError) as exc:
            if peer_name and not self.state.stop_event.is_set():
                msg = f"Mất kết nối TCP với {peer_name} ({exc})."
                self.state.add_text_message(
                    peer_name, "system", msg, is_me=False, kind="system"
                )
                self.state.log(f"[!] {msg}")
        finally:
            if peer_name:
                self._unregister_peer_socket(peer_name, conn)
            self._untrack_socket(conn)
            self._safe_close(conn)

    def _peer_recv_loop(self, sock: socket.socket, peer_name: str) -> None:
        # vong lap nhan tin nhan tu 1 peer tren ket noi tcp da co
        sock.settimeout(TCP_RECV_TIMEOUT)
        while not self.state.stop_event.is_set():
            try:
                line = recv_line(sock)
            except socket.timeout:
                continue

            # nhan chuoi rong nghia la ben kia da dong socket
            if line == "":
                if not self.state.stop_event.is_set():
                    msg = f"{peer_name} đã đóng kết nối đột ngột."
                    self.state.add_text_message(
                        peer_name, "system", msg, is_me=False, kind="system"
                    )
                    self.state.log(f"[!] {msg}")
                break

            frame_type, args = parse_header(line)
            # neu la tin nhan van ban MSG thi doc du so byte va them vao lich su chat
            if frame_type == "MSG":
                (byte_length,) = args
                text = recv_msg_payload(sock, byte_length)
                self.state.add_text_message(
                    peer_name, peer_name, text, is_me=False, kind="text"
                )
            elif frame_type == "FILE":
                sender_name, filename, size_in_bytes = args
                self.file_transfer.receive_file(
                    sock, sender_name, filename, size_in_bytes
                )
            elif frame_type == "BYE":
                # ben kia chao tam biet de dong cuoc tro chuyen
                msg = f"{peer_name} đã rời cuộc trò chuyện."
                self.state.add_text_message(
                    peer_name, "system", msg, is_me=False, kind="system"
                )
                self.state.log(f"[*] {peer_name} sent BYE")
                break
            elif frame_type == "IDENT":
                continue

    def _open_outgoing_connection(self, peer_name: str) -> tuple[socket.socket | None, str]:
        # chu dong ket noi tcp toi may cua peer khi minh muon gui tin ma chua co ket noi
        peer = self.state.get_peer(peer_name)
        if peer is None:
            return None, f"Không thể kết nối: '{peer_name}' hiện đang offline."

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(TCP_CONNECT_TIMEOUT)
            # connect toi ip va port tcp cua peer lay tu PeerInfo
            sock.connect((peer.ip, peer.port))
            # gui ngay ban tin IDENT de bao cho ben kia biet minh la ai va port cua minh la bao nhieu
            sock.sendall(encode_ident(self.state.my_name, self.state.my_port))
            sock.settimeout(TCP_RECV_TIMEOUT)
        except OSError as exc:
            self._safe_close(sock)
            return None, f"Không thể kết nối TCP tới {peer.name} ({peer.ip}:{peer.port}): {exc}"

        self._track_socket(sock)
        self._register_peer_socket(peer.name, sock)

        # bat luong ngam de cho nhan tin nhan phan hoi tu peer nay tren socket vua mo
        recv_thread = threading.Thread(
            target=self._outgoing_recv_worker,
            args=(sock, peer.name),
            name=f"TCP-Receiver-{peer.name}",
            daemon=True,
        )
        recv_thread.start()
        self.state.log(f"[*] Connected TCP chat to {peer.name} ({peer.ip}:{peer.port})")
        return sock, ""

    def _outgoing_recv_worker(self, sock: socket.socket, peer_name: str) -> None:
        # luong nhan tin nhan cho ket noi do chinh may minh chu dong mo
        try:
            self._peer_recv_loop(sock, peer_name)
        except (ConnectionError, OSError, ValueError) as exc:
            if not self.state.stop_event.is_set():
                msg = f"Mất kết nối TCP với {peer_name} ({exc})."
                self.state.add_text_message(
                    peer_name, "system", msg, is_me=False, kind="system"
                )
                self.state.log(f"[!] {msg}")
        finally:
            self._unregister_peer_socket(peer_name, sock)
            self._untrack_socket(sock)
            self._safe_close(sock)

    def connect_to_peer(self, peer_name: str) -> tuple[bool, str]:
        # dam bao co san socket ket noi toi peer, co roi thi tai su dung chu k mo thua socket
        with self._send_lock:
            existing = self._get_peer_socket(peer_name)
            if existing is not None:
                return True, f"Đang tái sử dụng kết nối TCP với {peer_name}."

            sock, err = self._open_outgoing_connection(peer_name)
            if sock is None:
                self.state.log(f"[!] {err}")
                return False, err
            return True, f"Đã kết nối TCP tới {peer_name}."

    def send_text(self, peer_name: str, text: str) -> tuple[bool, str]:
        # gui tin nhan van ban toi peer
        if not text:
            return False, "Tin nhắn rỗng."

        payload = encode_msg(text)
        with self._send_lock:
            sock = self._get_peer_socket(peer_name)
            if sock is None:
                # chua co ket noi thi chu dong mo ket noi moi
                sock, err = self._open_outgoing_connection(peer_name)
                if sock is None:
                    self.state.add_text_message(
                        peer_name, "system", err, is_me=False, kind="system"
                    )
                    self.state.log(f"[!] {err}")
                    return False, err

            try:
                # ban goi tin qua socket
                sock.sendall(payload)
                # them tin nhan cua chinh minh vao khung chat de hien thi
                self.state.add_text_message(
                    peer_name, self.state.my_name, text, is_me=True, kind="text"
                )
                return True, ""
            except OSError:
                # neu socket cu bi dut giua chung thi don dep roi thu reconnect lai 1 lan tu dong
                self._unregister_peer_socket(peer_name, sock)
                self._untrack_socket(sock)
                self._safe_close(sock)

                new_sock, err = self._open_outgoing_connection(peer_name)
                if new_sock is None:
                    fail_msg = f"Không thể gửi tin nhắn tới {peer_name}: {err}"
                    self.state.add_text_message(
                        peer_name, "system", fail_msg, is_me=False, kind="system"
                    )
                    self.state.log(f"[!] {fail_msg}")
                    return False, fail_msg

                try:
                    new_sock.sendall(payload)
                    self.state.add_text_message(
                        peer_name, self.state.my_name, text, is_me=True, kind="text"
                    )
                    return True, ""
                except OSError as exc2:
                    self._unregister_peer_socket(peer_name, new_sock)
                    self._untrack_socket(new_sock)
                    self._safe_close(new_sock)
                    fail_msg = f"Gửi tin nhắn tới {peer_name} thất bại: {exc2}"
                    self.state.add_text_message(
                        peer_name, "system", fail_msg, is_me=False, kind="system"
                    )
                    self.state.log(f"[!] {fail_msg}")
                    return False, fail_msg

    def send_file(self, peer_name: str, filepath: str) -> tuple[bool, str]:
        # goi qua file_transfer de gui file bat dong bo tren ket noi tcp phu
        peer = self.state.get_peer(peer_name)
        if peer is None:
            msg = f"Không thể gửi tệp: '{peer_name}' hiện đang offline."
            self.state.log(f"[!] {msg}")
            return False, msg
        return self.file_transfer.send_file_async(
            peer.ip, peer.port, peer.name, filepath
        )

    def leave_chat(self, peer_name: str) -> None:
        # gui goi BYE de thong bao thoat chat roi dong socket
        # dc goi khi nguoi dung go /leave tren terminal
        with self._send_lock:
            sock = self._get_peer_socket(peer_name)
            if sock is not None:
                try:
                    sock.sendall(encode_bye())
                except OSError:
                    pass
                self._unregister_peer_socket(peer_name, sock)
                self._untrack_socket(sock)
                self._safe_close(sock)
                self.state.add_text_message(
                    peer_name,
                    "system",
                    "Bạn đã rời phiên chat (BYE).",
                    is_me=False,
                    kind="system",
                )
                self.state.log(f"[*] Left chat with {peer_name} (sent BYE)")

            if self.state.get_active_peer() == peer_name:
                self.state.set_active_peer(None)

    def stop(self) -> None:
        # dong toan bo cac socket va dung tat ca luong khi dong ung dung
        # dc goi tu lanchat.py trong khoi try ... finally
        self.state.stop_event.set()
        self.state.status_wakeup_event.set()
        self._send_queue.put(("STOP", ()))

        with self._lock:
            peer_items = list(self._peer_sockets.items())
            all_socks = list(self._all_sockets)
            self._peer_sockets.clear()
            self._all_sockets.clear()

        # gui BYE cho tat ca peer dang ket noi de bao minh da offline
        for _name, sock in peer_items:
            try:
                sock.settimeout(0.2)
                sock.sendall(encode_bye())
            except OSError:
                pass

        # dong tat ca cac socket con lai
        for sock in all_socks:
            self._safe_close(sock)

        # dong luon server socket lang nghe
        if self._server_socket is not None:
            self._safe_close(self._server_socket)
            self._server_socket = None
