"""Quản lý truyền tệp không chặn luồng chat chính qua kết nối TCP phụ (chunk 64 KB)."""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid

from config import (
    CHUNK_SIZE,
    DOWNLOADS_DIR,
    TCP_CONNECT_TIMEOUT,
    ensure_downloads_dir,
)
from core.protocol import encode_file_header, sanitize_filename
from core.state import SharedState


def format_file_size(size_bytes: int) -> str:
    """Định dạng dung lượng tệp dễ đọc (B, KB, MB, GB)."""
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
    """Tạo đường dẫn lưu tệp không trùng lặp trong downloads/ (vd: slides_1.pdf)."""
    os.makedirs(downloads_dir, exist_ok=True)
    clean_name = sanitize_filename(filename)
    candidate = os.path.join(downloads_dir, clean_name)
    if not os.path.exists(candidate):
        return candidate

    stem, ext = os.path.splitext(clean_name)
    counter = 1
    while True:
        numbered = f"{stem}_{counter}{ext}"
        candidate = os.path.join(downloads_dir, numbered)
        if not os.path.exists(candidate):
            return candidate
        counter += 1


class FileTransferManager:
    """Điều phối luồng gửi tệp (File-Sender) và nhận tệp an toàn (xóa tệp dở khi lỗi)."""

    def __init__(self, state: SharedState) -> None:
        self.state = state
        ensure_downloads_dir()

    def send_file_async(
        self, peer_ip: str, peer_port: int, peer_name: str, filepath: str
    ) -> tuple[bool, str]:
        """Khởi chạy luồng File-Sender riêng mở TCP phụ gửi tệp tới peer."""
        clean_path = filepath.strip().strip('"').strip("'")
        if not clean_path or not os.path.isfile(clean_path):
            msg = f"Tệp không tồn tại hoặc không phải tệp hợp lệ: {filepath}"
            self.state.log(f"[!] {msg}")
            return False, msg

        try:
            size_bytes = os.path.getsize(clean_path)
        except OSError as exc:
            msg = f"Không thể đọc kích thước tệp '{clean_path}': {exc}"
            self.state.log(f"[!] {msg}")
            return False, msg

        filename = sanitize_filename(clean_path)
        transfer_id = uuid.uuid4().hex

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
        """Luồng nền mở kết nối TCP phụ, gửi header FILE và từng chunk 64 KB."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(TCP_CONNECT_TIMEOUT)
            sock.connect((peer_ip, peer_port))
            sock.settimeout(30.0)

            header = encode_file_header(self.state.my_name, filename, size_bytes)
            sock.sendall(header)

            sent_bytes = 0
            last_ui_pct = -1.0
            last_ui_time = 0.0
            next_log_milestone = 25

            with open(filepath, "rb") as f:
                while not self.state.stop_event.is_set():
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    sock.sendall(chunk)
                    sent_bytes += len(chunk)

                    pct = 100.0 if size_bytes <= 0 else (sent_bytes * 100.0) / size_bytes
                    now = time.monotonic()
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

                    while next_log_milestone <= 100 and pct >= next_log_milestone:
                        self.state.log(
                            f"[*] Upload '{filename}' -> {peer_name}: {next_log_milestone}%"
                        )
                        next_log_milestone += 25

            if self.state.stop_event.is_set():
                raise ConnectionError("Ứng dụng đã dừng giữa lúc đang gửi tệp.")

            if size_bytes == 0:
                self.state.update_file_progress(peer_name, transfer_id, 0, 0)
                self.state.log(f"[*] Upload '{filename}' -> {peer_name}: 100%")

            self.state.complete_file_card(peer_name, transfer_id, filepath, is_me=True)
            self.state.log(f"[*] File sent successfully: '{filename}' -> {peer_name}")
        except Exception as exc:
            err_msg = f"Gửi tệp '{filename}' tới {peer_name} thất bại: {exc}"
            self.state.fail_file_card(peer_name, transfer_id, err_msg)
            self.state.add_text_message(
                peer_name, "system", err_msg, is_me=False, kind="system"
            )
            self.state.log(f"[!] {err_msg}")
        finally:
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
        """Nhận luồng byte tệp từ socket và lưu vào downloads/; xóa sạch nếu đứt giữa chừng."""
        save_path = get_unique_download_path(filename, downloads_dir)
        saved_name = os.path.basename(save_path)
        transfer_id = uuid.uuid4().hex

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

        # Đặt timeout 1s để có thể phản hồi stop_event, nhưng chịu được khoảng lặng 30s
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
            with open(save_path, "wb") as f:
                while remaining > 0:
                    if self.state.stop_event.is_set():
                        raise ConnectionError("Ứng dụng đã đóng trong khi nhận tệp.")

                    to_read = min(CHUNK_SIZE, remaining)
                    try:
                        chunk = sock.recv(to_read)
                        idle_seconds = 0
                    except socket.timeout:
                        idle_seconds += 1
                        if idle_seconds >= 30:
                            raise TimeoutError("Hết thời gian chờ dữ liệu tệp từ người gửi.")
                        continue

                    if chunk == b"":
                        raise ConnectionError(
                            f"Mất kết nối giữa chừng khi nhận tệp '{saved_name}' "
                            f"({received}/{size_in_bytes} bytes)."
                        )

                    f.write(chunk)
                    received += len(chunk)
                    remaining -= len(chunk)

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

            if size_in_bytes == 0:
                self.state.update_file_progress(sender_name, transfer_id, 0, 0)
                self.state.log(f"[*] Download '{saved_name}' <- {sender_name}: 100%")

            self.state.complete_file_card(sender_name, transfer_id, save_path, is_me=False)
            self.state.log(f"[*] Saved file from {sender_name} -> {save_path}")
            return True, save_path

        except Exception as exc:
            # Đảm bảo đã đóng tệp (ra khỏi khối with) trước khi xóa sạch tệp tải dở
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
