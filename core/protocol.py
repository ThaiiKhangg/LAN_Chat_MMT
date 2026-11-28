# file quy dinh format goi tin cho ca udp lan tcp
# cac ham o day quy dinh cach bien doi chuoi thanh byte de truyen di va nguoc lai

from __future__ import annotations

import os
import socket
from typing import Any

# lay bien trang thai online va list trang thai hop le tu file config.py sang
from config import STATUS_ONLINE, VALID_STATUSES


def sanitize_name(name: str) -> str:
    # ham nay loc bo may ky tu dac biet nhu | va xuong dong de tranh lam vo cau truc goi tin
    # vi goi tin cua minh phan tach cac truong bang dau gach dung |
    # ham nay dc goi o file ui/login_window.py (khi ng dung nhap ten) va o lanchat.py (khi chay che do cli)
    # va dc dung ben duoi trong cac ham encode_hello, encode_ident, encode_file_header
    cleaned = name.replace("|", "").replace("\r", "").replace("\n", "").strip()
    if not cleaned:
        raise ValueError("Tên hiển thị không được rỗng sau khi làm sạch.")
    return cleaned


def sanitize_filename(filename: str) -> str:
    # ham nay bao ve an toan thu muc, chi lay ten file chu k lay duong dan thu muc
    # dung os.path.basename de phong truong hop ben gui co tinh truyen ../../file_he_thong (loi path traversal)
    # sau do loc tiep ky tu | de k bi loi tach chuoi goi tin FILE
    # ham nay dc goi o encode_file_header, parse_header va trong file network/file_transfer.py
    base = os.path.basename(filename)
    # thay may ky tu nguy hiem bang dau gach duoi
    cleaned = base.replace("|", "_").replace("\r", "_").replace("\n", "_").strip()
    return cleaned or "unnamed_file"


# --------------------------------------------------
# phan udp: goi tin hello de cac may tim thay nhau trong mang lan
# dinh dang: HELLO <name>|<tcp_port>|<status>
# --------------------------------------------------

def encode_hello(name: str, tcp_port: int, status: str = STATUS_ONLINE) -> bytes:
    # ham nay dong goi ban tin hello thanh mang byte utf-8 de ban broadcast udp
    # dc goi ben file network/udp_discovery.py boi luong UdpBroadcaster moi 3 giay 1 lan
    # hoac goi ngay khi ng dung doi trang thai hoat dong (online/busy)
    clean_name = sanitize_name(name)
    if status not in VALID_STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: {status}")
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    # ghep chuoi theo format dinh san roi encode utf-8 ra mang byte de gui qua socket
    packet = f"HELLO {clean_name}|{port_num}|{status}"
    return packet.encode("utf-8")


def decode_hello(data: bytes) -> tuple[str, int, str] | None:
    # ham nay giai ma goi tin udp nhan dc, dc goi trong luong UdpListener o file network/udp_discovery.py
    # neu goi tin bi loi, sai cu phap or k phai utf-8 thi tra ve None de bo qua, k lam crash ung dung
    try:
        text = data.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None

    # bat buoc phai bat dau bang chu HELLO 
    if not text.startswith("HELLO "):
        return None

    # cat bo chu HELLO  o dau (lay tu ky tu thu 6 tro di) roi tach 3 phan bang dau gach dung |
    body = text[6:]
    parts = body.split("|")
    if len(parts) != 3:
        return None

    name_part, port_part, status_part = (p.strip() for p in parts)
    if not name_part or status_part not in VALID_STATUSES:
        return None

    # kiem tra port co phai la so nguyen hop le trong khoang 1-65535 hay k
    try:
        port_num = int(port_part)
    except ValueError:
        return None

    if not (1 <= port_num <= 65535):
        return None

    # tra ve tuple gom (ten, cong_tcp, trang_thai)
    return name_part, port_num, status_part


# --------------------------------------------------
# phan tcp: dong khung goi tin chat va gui file
# header ket thuc bang ky tu \n
# --------------------------------------------------

def encode_ident(name: str, tcp_port: int) -> bytes:
    # gui goi IDENT khi moi ket noi tcp xong de ben kia biet minh la ai va port lang nghe cua minh la gi
    # dc goi trong file network/tcp_manager.py o ham _peer_recv_loop ngay sau khi connect thanh cong
    # nho do ben kia biet ma luu thong tin vao danh sach ket noi
    clean_name = sanitize_name(name)
    port_num = int(tcp_port)
    if not (1 <= port_num <= 65535):
        raise ValueError(f"Cổng TCP không hợp lệ: {port_num}")
    return f"IDENT {clean_name}|{port_num}\n".encode("utf-8")


def encode_msg(text: str) -> bytes:
    # ham nay tao goi tin nhan text gui qua tcp, dc goi trong file network/tcp_manager.py o ham send_chat_message
    # tinh do dai theo dung so byte utf-8 (len(payload)) chu k dung len(text) cua ky tu python
    # vi tieng viet co dau moi ky tu chiem 2-3 byte, neu dem ky tu se bi thieu byte lam cat tin nhan
    payload = text.encode("utf-8")
    byte_length = len(payload)
    # header chua dung so byte can doc, ket thuc bang ky tu xuong dong \n roi noi tiep phan du lieu
    header = f"MSG {byte_length}\n".encode("utf-8")
    return header + payload


def encode_file_header(sender_name: str, filename: str, size_in_bytes: int) -> bytes:
    # tao header bao truoc thong tin file: ten ng gui, ten file, dung luong tinh bang byte
    # dc goi o file network/file_transfer.py trong luong FileSenderThread truoc khi bom cac chunk du lieu
    # dong nay se bao ben nhan biet file ten gi va can doc bao nhieu byte duoi socket
    clean_sender = sanitize_name(sender_name)
    clean_filename = sanitize_filename(filename)
    size_val = int(size_in_bytes)
    if size_val < 0:
        raise ValueError("Kích thước tệp không thể âm.")
    return f"FILE {clean_sender}|{clean_filename}|{size_val}\n".encode("utf-8")


def encode_bye() -> bytes:
    # goi tin chao tam biet de dong ket noi tcp mot cach lich su
    # dc goi o network/tcp_manager.py khi thoat ung dung or ngat ket noi
    return b"BYE\n"


def recv_line(sock: socket.socket, max_bytes: int = 65536) -> str:
    # doc tung byte mot cho toi khi gap dau xuong dong \n
    # ly do phai doc tung byte ma k dung recv(1024): neu doc 1024 byte thi se doc lem vao
    # phan du lieu payload nhi phan cua tin nhan or file phia sau, lam sai lech du lieu
    # dc dung o ca network/tcp_manager.py lan network/file_transfer.py de boc tach dong header
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        # nhan dc chuoi rong nghia la ben kia da ngat ket noi socket
        if chunk == b"":
            if len(buf) == 0:
                return ""
            raise ConnectionError("Kết nối TCP bị ngắt giữa chừng khi đang đọc header.")
        # gap dau xuong dong la ket thuc header
        if chunk == b"\n":
            break
        buf.extend(chunk)
        # de phong ben kia gui header rac qua dai lam tran bo nho ram
        if len(buf) > max_bytes:
            raise ValueError("Header vượt quá độ dài tối đa cho phép.")

    # bo dau \r neu co o cuoi (kieu xuong dong \r\n cua windows) roi tra ve chuoi string utf-8
    return buf.decode("utf-8", errors="replace").rstrip("\r")


def recv_exact(sock: socket.socket, n: int) -> bytes:
    # vong lap doc cho bang du dung n byte, vi trong tcp du lieu bi chia thanh nhieu goi nho (fragmentation)
    # k phai cu goi recv(n) la se lay du n byte dau, co khi chi lay dc 50 byte nen phai while lien tuc toi khi du
    # ham nay dc dung ben duoi o recv_msg_payload va trong file_transfer.py khi can lay du lieu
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

    # ghep tat ca cac manh byte lai voi nhau thanh mang byte hoan chinh
    return b"".join(chunks)


def parse_header(line: str) -> tuple[str, tuple[Any, ...]]:
    # phan tich dong header vua doc dc xem no la loai goi tin gi: BYE, IDENT, MSG or FILE
    # ham nay dc goi o network/tcp_manager.py trong luong doc _peer_recv_loop va _handle_incoming_connection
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
    # dc goi o network/tcp_manager.py ngay sau khi parse_header tra ve loai "MSG"
    # nho dung recv_exact nen k bao gio bi thieu chu hay mat ky tu tieng viet
    raw = recv_exact(sock, byte_length)
    return raw.decode("utf-8", errors="replace")
