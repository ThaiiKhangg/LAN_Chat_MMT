"""Đặc tả giao thức UDP Presence và TCP Framing chuẩn byte UTF-8 cho LAN Chat."""

from __future__ import annotations

import os
import socket
from typing import Any

from config import STATUS_ONLINE, VALID_STATUSES


def sanitize_name(name: str) -> str:
    """Loại bỏ ký tự phân tách '|' và xuống dòng khỏi tên người dùng."""
    cleaned = name.replace("|", "").replace("\r", "").replace("\n", "").strip()
    if not cleaned:
        raise ValueError("Tên hiển thị không được rỗng sau khi làm sạch.")
    return cleaned


def sanitize_filename(filename: str) -> str:
    """Lấy tên tệp an toàn và thay thế ký tự '|' hoặc xuống dòng bằng '_'."""
    base = os.path.basename(filename)
    cleaned = base.replace("|", "_").replace("\r", "_").replace("\n", "_").strip()
    return cleaned or "unnamed_file"


# =====================================================================
# A. UDP Presence (mỗi 3 giây, cổng cố định 9999)
#    Định dạng: HELLO <name>|<tcp_port>|<status>
# =====================================================================

def encode_hello(name: str, tcp_port: int, status: str = STATUS_ONLINE) -> bytes:
    """Đóng gói bản tin UDP HELLO chuẩn UTF-8."""
    clean_name = sanitize_name(name)
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: {status}")
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    packet = f"HELLO {clean_name}|{port_num}|{status}"
    return packet.encode("utf-8")


def decode_hello(data: bytes) -> tuple[str, int, str] | None:
    """Giải mã bản tin UDP HELLO; trả về (name, tcp_port, status) hoặc None nếu sai định dạng."""
    try:
        text = data.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None

    if not text.startswith("HELLO "):
        return None

    body = text[6:]
    parts = body.split("|")
    if len(parts) != 3:
        return None

    name_part, port_part, status_part = (p.strip() for p in parts)
    if not name_part or status_part not in VALID_STATUSES:
        return None

    try:
        port_num = int(port_part)
    except ValueError:
        return None

    if not (1 <= port_num <= 65535):
        return None

    return name_part, port_num, status_part


# =====================================================================
# B. TCP Framing (Header kết thúc bằng '\n', đọc bằng recv_line & recv_exact)
# =====================================================================

def encode_ident(name: str, tcp_port: int) -> bytes:
    """Đóng gói khung IDENT <name>|<tcp_port>\\n."""
    clean_name = sanitize_name(name)
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    return f"IDENT {clean_name}|{port_num}\n".encode("utf-8")


def encode_msg(text: str) -> bytes:
    """Đóng gói khung MSG <byte_length>\\n<utf8_bytes> tính đúng độ dài byte UTF-8."""
    payload = text.encode("utf-8")
    byte_length = len(payload)
    header = f"MSG {byte_length}\n".encode("utf-8")
    return header + payload


def encode_file_header(sender_name: str, filename: str, size_in_bytes: int) -> bytes:
    """Đóng gói header FILE <sender_name>|<filename>|<size_in_bytes>\\n."""
    clean_sender = sanitize_name(sender_name)
    clean_filename = sanitize_filename(filename)
    size_val = int(size_in_bytes)
    if size_val < 0:
        raise ValueError("Kích thước tệp không thể âm.")
    return f"FILE {clean_sender}|{clean_filename}|{size_val}\n".encode("utf-8")


def encode_bye() -> bytes:
    """Đóng gói khung BYE\\n."""
    return b"BYE\n"


def recv_line(sock: socket.socket, max_bytes: int = 65536) -> str:
    """Đọc từng byte từ socket cho tới khi gặp '\\n' để tránh đọc lẹm vào payload nhị phân.

    Trả về chuỗi rỗng '' nếu socket đóng sạch trước khi đọc byte nào.
    Ném ConnectionError nếu socket đóng giữa chừng khi đang đọc header.
    """
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        if chunk == b"":
            if len(buf) == 0:
                return ""
            raise ConnectionError("Kết nối TCP bị ngắt giữa chừng khi đang đọc header.")
        if chunk == b"\n":
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ValueError("Header vượt quá độ dài tối đa cho phép.")

    return buf.decode("utf-8", errors="replace").rstrip("\r")


def recv_exact(sock: socket.socket, n: int) -> bytes:
    """Lặp sock.recv() cho tới khi nhận đủ chính xác n byte; ném ConnectionError nếu đứt kết nối."""
    if n < 0:
        raise ValueError(f"Số byte cần đọc phải >= 0, nhận được {n}.")
    if n == 0:
        return b""

    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        chunk = sock.recv(remaining)
        if chunk == b"":
            raise ConnectionError(
                f"Mất kết nối giữa chừng khi đọc payload (còn thiếu {remaining}/{n} bytes)."
            )
        chunks.append(chunk)
        remaining -= len(chunk)

    return b"".join(chunks)


def parse_header(line: str) -> tuple[str, tuple[Any, ...]]:
    """Phân tích một dòng header TCP thành (frame_type, args)."""
    if not line:
        raise ValueError("Header rỗng.")

    if line == "BYE":
        return "BYE", ()

    if line.startswith("IDENT "):
        body = line[6:]
        parts = body.split("|")
        if len(parts) != 2:
            raise ValueError(f"Header IDENT sai định dạng: {line}")
        name = parts[0].strip()
        port = int(parts[1].strip())
        if not name or not (1 <= port <= 65535):
            raise ValueError(f"Thông tin IDENT không hợp lệ: {line}")
        return "IDENT", (name, port)

    if line.startswith("MSG "):
        len_str = line[4:].strip()
        byte_len = int(len_str)
        if byte_len < 0:
            raise ValueError(f"Độ dài MSG âm: {byte_len}")
        return "MSG", (byte_len,)

    if line.startswith("FILE "):
        body = line[5:]
        parts = body.split("|")
        if len(parts) != 3:
            raise ValueError(f"Header FILE sai định dạng: {line}")
        sender_name = parts[0].strip()
        filename = sanitize_filename(parts[1])
        size_in_bytes = int(parts[2].strip())
        if not sender_name or size_in_bytes < 0:
            raise ValueError(f"Thông tin FILE không hợp lệ: {line}")
        return "FILE", (sender_name, filename, size_in_bytes)

    raise ValueError(f"Loại header không được hỗ trợ: {line}")


def recv_msg_payload(sock: socket.socket, byte_length: int) -> str:
    """Đọc chính xác byte_length byte payload của gói MSG và giải mã UTF-8."""
    raw = recv_exact(sock, byte_length)
    return raw.decode("utf-8", errors="replace")
