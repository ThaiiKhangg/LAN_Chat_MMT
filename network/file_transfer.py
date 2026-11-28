# quan ly viec gui va nhan file qua ket noi tcp phu rieng biet de k chan luong chat
# viec truyen file dung ket noi tcp doc lap giup truyen du lieu nhanh va k lam gian doan viec nhan tin nhan text

from __future__ import annotations

import os
import socket
import threading
import time
import uuid

# lay kich thuoc moi chunk (64KB), thu muc downloads mac dinh, timeout ket noi va ham tao thu muc tu config.py
from config import (
    CHUNK_SIZE,
    DOWNLOADS_DIR,
    TCP_CONNECT_TIMEOUT,
    ensure_downloads_dir,
)
# lay ham tao header file va loc ten file an toan tu core/protocol.py
from core.protocol import encode_file_header, sanitize_filename
# lay class SharedState tu core/state.py de cap nhat trang thai va the file
from core.state import SharedState


def format_file_size(size_bytes: int) -> str:
    # doi tu byte sang KB, MB, GB de ng dung de nhin chu de so byte dai loang ngoang
    # ham nay dc goi o giao dien ui/main_window.py de hien thi dung luong tren the file va trong log
    size = float(max(0, int(size_bytes)))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size_bytes} B"


def get_unique_download_path(
    filename: str, downloads_dir: str = DOWNLOADS_DIR
) -> str:
    # kiem tra neu trong thu muc downloads da co file trung ten thi tu danh so _1, _2...
    # vi du da co anh.png thi luu thanh anh_1.png, anh_2.png de tranh ghi de len file cu cua ng ta
    # os.makedirs exist_ok=True dam bao thu muc downloads ton tai
    os.makedirs(downloads_dir, exist_ok=True)
    clean_name = sanitize_filename(filename)
    candidate = os.path.join(downloads_dir, clean_name)
    if not os.path.exists(candidate):
        return candidate

    # tach phan ten va phan duoi mo rong (.pdf, .png...) bang os.path.splitext roi them so vao giua
    stem, ext = os.path.splitext(clean_name)
    counter = 1
    while True:
        numbered = f"{stem}_{counter}{ext}"
        candidate = os.path.join(downloads_dir, numbered)
        if not os.path.exists(candidate):
            return candidate
        counter += 1


class FileTransferManager:
    # class quan ly gui va nhan file
    # dc khoi tao trong TcpManager o file network/tcp_manager.py

    def __init__(self, state: SharedState) -> None:
        self.state = state
        ensure_downloads_dir()

    def send_file_async(
        self, peer_ip: str, peer_port: int, peer_name: str, filepath: str
    ) -> tuple[bool, str]:
        # bat luong rieng de gui file qua ket noi tcp phu, k lam do giao dien va k chan luong chat
        # dc goi tu ui/main_window.py khi ng dung bam nut chon file de gui hoac tu lenh /send tren terminal
        clean_path = filepath.strip().strip('"').strip("'")
        if not clean_path or not os.path.isfile(clean_path):
            msg = f"Tệp không tồn tại hoặc không phải tệp hợp lệ: {filepath}"
            self.state.log(f"[!] {msg}")
            return False, msg

        # lay dung luong file tinh bang byte bang os.path.getsize
        try:
            size_bytes = os.path.getsize(clean_path)
        except OSError as exc:
            msg = f"Không thể đọc kích thước tệp '{clean_path}': {exc}"
            self.state.log(f"[!] {msg}")
            return False, msg

        filename = sanitize_filename(clean_path)
        # tao transfer_id duy nhat bang uuid4 de dinh danh the file nay tren giao dien
        transfer_id = uuid.uuid4().hex

        # tao the file tren khung chat de hien thi thanh phan tram tien do
        self.state.add_file_card(
            peer_name=peer_name,
            transfer_id=transfer_id,
            sender=self.state.my_name,
            filename=filename,
            size_bytes=size_bytes,
            is_me=True,
            filepath=clean_path,
        )
        self.state.log(
            f"[*] Sending '{filename}' ({format_file_size(size_bytes)}) to {peer_name}..."
        )

        # khoi chay luong ngam gui file (daemon=True de tat app la luong tu tat)
        thread = threading.Thread(
            target=self._send_worker,
            args=(
                transfer_id,
                peer_ip,
                int(peer_port),
                peer_name,
                clean_path,
                filename,
                size_bytes,
            ),
            name=f"File-Sender-{transfer_id[:6]}",
            daemon=True,
        )
        thread.start()
        return True, transfer_id

    def _send_worker(
        self,
        transfer_id: str,
        peer_ip: str,
        peer_port: int,
        peer_name: str,
        filepath: str,
        filename: str,
        size_bytes: int,
    ) -> None:
        # mo ket noi tcp moi tinh den peer (day la ket noi rieng biet chi dung de truyen file nay)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(TCP_CONNECT_TIMEOUT)
            sock.connect((peer_ip, peer_port))
            # cho phep thoi gian cho truyen file len toi 30 giay phong khi mang cham
            sock.settimeout(30.0)

            # gui header thong bao: FILE <ten_ng_gui>|<ten_file>|<dung_luong>\n
            header = encode_file_header(self.state.my_name, filename, size_bytes)
            sock.sendall(header)

            sent_bytes = 0
            last_ui_pct = -1.0
            last_ui_time = 0.0
            next_log_milestone = 25

            # mo file ra doc tung cuc 64KB (CHUNK_SIZE) roi ban qua socket
            with open(filepath, "rb") as f:
                while not self.state.stop_event.is_set():
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        # doc het file thi thoat vong lap
                        break
                    sock.sendall(chunk)
                    sent_bytes += len(chunk)

                    # tinh phan tram de cap nhat len the file tren giao dien
                    pct = 100.0 if size_bytes <= 0 else (sent_bytes * 100.0) / size_bytes
                    now = time.monotonic()
                    # chi cap nhat gui khi tang it nhat 2% or cach nhau 80ms de tranh spam lam lag giao dien
                    if (
                        (pct - last_ui_pct) >= 2.0
                        or (now - last_ui_time) >= 0.08
                        or sent_bytes >= size_bytes
                    ):
                        self.state.update_file_progress(
                            peer_name, transfer_id, sent_bytes, size_bytes
                        )
                        last_ui_pct = pct
                        last_ui_time = now

                    # ghi log cac moc 25%, 50%, 75%, 100% vao tab terminal
                    while next_log_milestone <= 100 and pct >= next_log_milestone:
                        self.state.log(
                            f"[*] Upload '{filename}' -> {peer_name}: {next_log_milestone}%"
                        )
                        next_log_milestone += 25

            if self.state.stop_event.is_set():
                raise ConnectionError("Ứng dụng đã dừng giữa lúc đang gửi tệp.")

            # truong hop file 0 byte
            if size_bytes == 0:
                self.state.update_file_progress(peer_name, transfer_id, 0, 0)
                self.state.log(f"[*] Upload '{filename}' -> {peer_name}: 100%")

            # danh dau da gui xong thanh cong 100%
            self.state.complete_file_card(peer_name, transfer_id, filepath, is_me=True)
            self.state.log(f"[*] File sent successfully: '{filename}' -> {peer_name}")
        except Exception as exc:
            # co loi thi danh dau the file that bai de ng dung biet
            err_msg = f"Gửi tệp '{filename}' tới {peer_name} thất bại: {exc}"
            self.state.fail_file_card(peer_name, transfer_id, err_msg)
            self.state.add_text_message(
                peer_name, "system", err_msg, is_me=False, kind="system"
            )
            self.state.log(f"[!] {err_msg}")
        finally:
            # dong socket truyen file
            try:
                sock.close()
            except OSError:
                pass

    def receive_file(
        self,
        sock: socket.socket,
        sender_name: str,
        filename: str,
        size_in_bytes: int,
        downloads_dir: str = DOWNLOADS_DIR,
    ) -> tuple[bool, str]:
        # ham nhan file khi ben kia mo ket noi tcp den gui header FILE
        # dc goi ben network/tcp_manager.py trong luong doc _handle_incoming_connection
        save_path = get_unique_download_path(filename, downloads_dir)
        saved_name = os.path.basename(save_path)
        transfer_id = uuid.uuid4().hex

        # tao the file ben phia ng nhan tren giao dien
        self.state.add_file_card(
            peer_name=sender_name,
            transfer_id=transfer_id,
            sender=sender_name,
            filename=saved_name,
            size_bytes=size_in_bytes,
            is_me=False,
            filepath=save_path,
        )
        self.state.log(
            f"[*] Receiving '{saved_name}' ({format_file_size(size_in_bytes)}) from {sender_name}..."
        )

        # set timeout 1s de neu tat app thi k bi treo luong
        try:
            sock.settimeout(1.0)
        except OSError:
            pass

        received = 0
        remaining = int(size_in_bytes)
        last_ui_pct = -1.0
        last_ui_time = 0.0
        next_log_milestone = 25
        idle_seconds = 0

        try:
            # mo file ra ghi nhi phan (wb = write binary)
            with open(save_path, "wb") as f:
                while remaining > 0:
                    if self.state.stop_event.is_set():
                        raise ConnectionError("Ứng dụng đã đóng trong khi nhận tệp.")

                    # moi lan doc toi da 64KB (CHUNK_SIZE) or so byte con thieu
                    to_read = min(CHUNK_SIZE, remaining)
                    try:
                        chunk = sock.recv(to_read)
                        idle_seconds = 0
                    except socket.timeout:
                        idle_seconds += 1
                        # qua 30s k thay ben kia ban du lieu thi bao timeout
                        if idle_seconds >= 30:
                            raise TimeoutError("Hết thời gian chờ dữ liệu tệp từ người gửi.")
                        continue

                    # sock.recv tra ve chuoi byte rong b'' nghia la ben kia ngat ket noi bat ngo
                    if chunk == b"":
                        raise ConnectionError(
                            f"Mất kết nối giữa chừng khi nhận tệp '{saved_name}' "
                            f"({received}/{size_in_bytes} bytes)."
                        )

                    f.write(chunk)
                    received += len(chunk)
                    remaining -= len(chunk)

                    # cap nhat tien do phan tram len the file tren giao dien
                    pct = (
                        100.0
                        if size_in_bytes <= 0
                        else (received * 100.0) / size_in_bytes
                    )
                    now = time.monotonic()
                    if (
                        (pct - last_ui_pct) >= 2.0
                        or (now - last_ui_time) >= 0.08
                        or remaining == 0
                    ):
                        self.state.update_file_progress(
                            sender_name, transfer_id, received, size_in_bytes
                        )
                        last_ui_pct = pct
                        last_ui_time = now

                    while next_log_milestone <= 100 and pct >= next_log_milestone:
                        self.state.log(
                            f"[*] Download '{saved_name}' <- {sender_name}: {next_log_milestone}%"
                        )
                        next_log_milestone += 25

            # xu ly file rong 0 byte
            if size_in_bytes == 0:
                self.state.update_file_progress(sender_name, transfer_id, 0, 0)
                self.state.log(f"[*] Download '{saved_name}' <- {sender_name}: 100%")

            # danh dau nhan file thanh cong, the file se hien nut 'mo thu muc' de ng dung bam vao xem
            self.state.complete_file_card(sender_name, transfer_id, save_path, is_me=False)
            self.state.log(f"[*] Saved file from {sender_name} -> {save_path}")
            return True, save_path

        except Exception as exc:
            # quan trong: neu bi loi giua chung thi phai xoa sach file tai do di
            # de tranh sinh ra file hong k mo duoc trong thu muc downloads
            if os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except OSError:
                    pass

            err_msg = (
                f"Nhận tệp '{saved_name}' từ {sender_name} bị gián đoạn: {exc}. "
                "Đã xóa sạch tệp tải dở."
            )
            self.state.fail_file_card(sender_name, transfer_id, err_msg)
            self.state.add_text_message(
                sender_name, "system", err_msg, is_me=False, kind="system"
            )
            self.state.log(f"[!] {err_msg}")
            return False, err_msg
