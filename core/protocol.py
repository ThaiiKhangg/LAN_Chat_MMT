# file quy dinh format goi tin cho ca udp lan tcp

from __future__ import annotations

import os
import socket
from typing import Any

from config import STATUS_ONLINE, VALID_STATUSES


def sanitize_name(name: str) -> str:
    # loc bo may ky tu dac biet | va xuong dong de tranh lam vo cau truc goi tin khi ghep chuoi
    cleaned = name.replace("|", "").replace("\r", "").replace("\n", "").strip()
    if not cleaned:
        raise ValueError("Tên hiển thị không được rỗng sau khi làm sạch.")
    return cleaned


def sanitize_filename(filename: str) -> str:
    # chi lay phan ten file chu k lay duong dan thu muc, tranh bi loi path traversal
    base = os.path.basename(filename)
    # thay may ky tu nguy hiem bang dau gach duoi
    cleaned = base.replace("|", "_").replace("\r", "_").replace("\n", "_").strip()
    return cleaned or "unnamed_file"


# --------------------------------------------------
# phan udp: goi tin hello de cac may tim thay nhau trong mang lan
# dinh dang: HELLO <name>|<tcp_port>|<status>
# --------------------------------------------------

def encode_hello(name: str, tcp_port: int, status: str = STATUS_ONLINE) -> bytes:
    # dong goi ban tin hello thanh mang byte utf-8 de ban broadcast
    clean_name = sanitize_name(name)
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: {status}")
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    # ghep chuoi theo format dinh san roi encode utf-8
    packet = f"HELLO {clean_name}|{port_num}|{status}"
    return packet.encode("utf-8")


def decode_hello(data: bytes) -> tuple[str, int, str] | None:
    # giai ma goi tin udp nhan duoc, neu sai format or loi decode thi tra ve None cho an toan
    try:
        text = data.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None

    # bat buoc phai bat dau bang chu HELLO 
    if not text.startswith("HELLO "):
        return None

    # cat bo chu HELLO  o dau roi tach 3 phan bang dau gach dung |
    body = text[6:]
    parts = body.split("|")
    if len(parts) != 3:
        return None

    name_part, port_part, status_part = (p.strip() for p in parts)
    if not name_part or status_part not in VALID_STATUSES:
        return None

    # kiem tra port co phai la so nguyen hop le k
    try:
        port_num = int(port_part)
    except ValueError:
        return None

    if not (1 <= port_num <= 65535):
        return None

    return name_part, port_num, status_part


# --------------------------------------------------
# phan tcp: dong khung goi tin chat va gui file
# header ket thuc bang ky tu \n
# --------------------------------------------------

def encode_ident(name: str, tcp_port: int) -> bytes:
    # gui goi IDENT khi moi ket noi tcp de ben kia biet minh la ai va port cua minh la gi
    clean_name = sanitize_name(name)
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    return f"IDENT {clean_name}|{port_num}\n".encode("utf-8")


def encode_msg(text: str) -> bytes:
    # tinh do dai theo dung so byte utf-8 chu k dung len(text) cua python
    # vi tieng viet co dau moi ky tu chiem 2-3 byte, neu dem ky tu se bi thieu byte
    payload = text.encode("utf-8")
    byte_length = len(payload)
    # header chua dung so byte can doc, ket thuc bang \n roi noi tiep phan noi dung
    header = f"MSG {byte_length}\n".encode("utf-8")
    return header + payload


def encode_file_header(sender_name: str, filename: str, size_in_bytes: int) -> bytes:
    # tao header bao truoc thong tin file: ten ng gui, ten file, dung luong tinh bang byte
    clean_sender = sanitize_name(sender_name)
    clean_filename = sanitize_filename(filename)
    size_val = int(size_in_bytes)
    if size_val < 0:
        raise ValueError("Kích thước tệp không thể âm.")
    return f"FILE {clean_sender}|{clean_filename}|{size_val}\n".encode("utf-8")


def encode_bye() -> bytes:
    # goi tin chao tam biet de dong ket noi lich su
    return b"BYE\n"


def recv_line(sock: socket.socket, max_bytes: int = 65536) -> str:
    # doc tung byte mot cho toi khi gap dau \n
    # ly do phai doc tung byte ma k dung recv(1024): neu doc 1024 byte thi se doc lem vao
    # phan du lieu payload nhi phan cua tin nhan or file phia sau, lam sai lech du lieu
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        # nhan duoc chuoi rong nghia la ben kia da ngat ket noi
        if chunk == b"":
            if len(buf) == 0:
                return ""
            raise ConnectionError("Kết nối TCP bị ngắt giữa chừng khi đang đọc header.")
        # gap dau xuong dong la het header
        if chunk == b"\n":
            break
        buf.extend(chunk)
        # de phong ben kia gui header rac qua dai lam tran bo nho
        if len(buf) > max_bytes:
            raise ValueError("Header vượt quá độ dài tối đa cho phép.")

    # bo dau \r neu co o cuoi (kieu xuong dong \r\n cua windows)
    return buf.decode("utf-8", errors="replace").rstrip("\r")


def recv_exact(sock: socket.socket, n: int) -> bytes:
    # vong lap doc cho bang du dung n byte, vi trong tcp du lieu bi chia thanh nhieu goi nho
    # k phai cu goi recv(n) la se lay du n byte dau, nen phai while lien tuc toi khi du
    if n < 0:
        raise ValueError(f"Số byte cần đọc phải >= 0, nhận được {n}.")
    if n == 0:
        return b""

    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        # chi yeu cau doc so byte con thieu
        chunk = sock.recv(remaining)
        if chunk == b"":
            raise ConnectionError(
                f"Mất kết nối giữa chừng khi đọc payload (còn thiếu {remaining}/{n} bytes)."
            )
        chunks.append(chunk)
        remaining -= len(chunk)

    # ghep tat ca cac manh byte lai voi nhau
    return b"".join(chunks)


def parse_header(line: str) -> tuple[str, tuple[Any, ...]]:
    # phan tich dong header xem no la loai goi tin gi: BYE, IDENT, MSG or FILE
    if not line:
        raise ValueError("Header rỗng.")

    if line == "BYE":
        return "BYE", ()

    # goi dinh danh IDENT <name>|<tcp_port>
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

    # goi tin nhan MSG <byte_length>
    if line.startswith("MSG "):
        len_str = line[4:].strip()
        byte_len = int(len_str)
        if byte_len < 0:
            raise ValueError(f"Độ dài MSG âm: {byte_len}")
        return "MSG", (byte_len,)

    # goi thong tin file FILE <sender_name>|<filename>|<size_in_bytes>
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
    # doc dung byte_length byte phan than tin nhan roi decode utf-8 ra text
    raw = recv_exact(sock, byte_length)
    return raw.decode("utf-8", errors="replace")
