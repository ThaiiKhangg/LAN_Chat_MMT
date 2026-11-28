# cac tien ich mang: tim port trong, tim ip lan, tinh subnet broadcast va xin quyen firewall
# tap hop cac ham thao tac voi card mang, he dieu hanh va lenh he thong

from __future__ import annotations

import ctypes
import ipaddress
import os
import re
import socket
import subprocess
import sys

# lay ten cac rule firewall va dai port tcp (5000-5050), port udp (9999) tu config.py
from config import (
    FIREWALL_RULE_TCP,
    FIREWALL_RULE_UDP,
    TCP_PORT_END,
    TCP_PORT_START,
    UDP_PORT,
)

# regex bat dia chi ipv4 dang x.x.x.x voi x tu 1 den 3 chu so (vd: 192.168.1.1)
_IPV4_PATTERN = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def _is_valid_ipv4(ip_str: str) -> bool:
    # kiem tra chuoi co dung la dia chi ipv4 chuan k bang thu vien chuan ipaddress cua python
    try:
        ipaddress.IPv4Address(ip_str)
        return True
    except ipaddress.AddressValueError:
        return False


def _is_valid_netmask(mask_str: str) -> bool:
    # kiem tra chuoi co phai subnet mask hop le k (dang 255.255.x.x)
    try:
        # IPv4Network chap nhan netmask lien tiep nhu 255.255.255.0
        net = ipaddress.IPv4Network(f"0.0.0.0/{mask_str}", strict=False)
        return int(net.netmask) > 0
    except ValueError:
        return False


def _run_silent_command(cmd: list[str]) -> str:
    # chay lenh he thong ngam bang subprocess, k bat cua so cmd den ngom len lam giat minh nguoi dung
    creation_flags = 0
    # tren windows bat co CREATE_NO_WINDOW (gia tri 0x08000000) de an hoan toan console window
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=creation_flags,
        )
        return completed.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _parse_windows_ipconfig() -> list[tuple[str, str, bool, bool]]:
    # doc va phan tich ket qua lenh ipconfig tren windows
    # tra ve danh sach cac tuple gom: (ipv4, subnet_mask, co_gateway_k, co_phai_wifi_k)
    output = _run_silent_command(["ipconfig"])
    if not output:
        return []

    results: list[tuple[str, str, bool, bool]] = []
    current_adapter = ""
    pending_ip: str | None = None
    pending_mask: str | None = None
    has_gateway = False

    def flush_block() -> None:
        # luu thong tin cua card mang vua doc xong vao danh sach ket qua
        nonlocal pending_ip, pending_mask, has_gateway
        if pending_ip and pending_mask:
            is_wifi = (
                "wi-fi" in current_adapter.lower()
                or "wireless" in current_adapter.lower()
            )
            results.append((pending_ip, pending_mask, has_gateway, is_wifi))
        pending_ip = None
        pending_mask = None
        has_gateway = False

    # duyet tung dong cua lenh ipconfig
    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue

        # ten card mang bat dau o dau dong va ket thuc bang dau hai cham :
        if not raw_line[0].isspace() and raw_line.rstrip().endswith(":"):
            flush_block()
            current_adapter = raw_line.strip().rstrip(":")
            continue

        if ":" not in raw_line:
            continue

        key_part, val_part = raw_line.split(":", 1)
        key_lower = key_part.strip().lower()
        match = _IPV4_PATTERN.search(val_part)
        if not match:
            continue
        addr_candidate = match.group(1)
        if not _is_valid_ipv4(addr_candidate):
            continue

        is_mask_key = "subnet mask" in key_lower or "mask" in key_lower
        is_gateway_key = "default gateway" in key_lower or "gateway" in key_lower
        is_ip_key = (
            "ipv4" in key_lower
            or "ip address" in key_lower
            or ("ip" in key_lower and not is_mask_key)
        )

        if is_gateway_key:
            has_gateway = True
        elif is_mask_key and _is_valid_netmask(addr_candidate):
            pending_mask = addr_candidate
        elif is_ip_key:
            pending_ip = addr_candidate
        else:
            # de phong may windows tieng viet or ngon ngu khac thi ghep cap theo thu tu xuat hien
            if pending_ip is None:
                pending_ip = addr_candidate
            elif pending_mask is None and _is_valid_netmask(addr_candidate):
                pending_mask = addr_candidate
            elif pending_ip and pending_mask:
                has_gateway = True

    flush_block()
    return results


def _parse_unix_interfaces() -> list[tuple[str, str, bool, bool]]:
    # ham du phong cho may linux or macos dung lenh ip or ifconfig
    results: list[tuple[str, str, bool, bool]] = []

    # thu lenh 'ip -4 -o addr show' truoc (pho bien tren linux hien dai)
    ip_out = _run_silent_command(["ip", "-4", "-o", "addr", "show"])
    if ip_out:
        for line in ip_out.splitlines():
            m = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line)
            if m:
                ip_str, prefix_str = m.group(1), m.group(2)
                # bo qua loopback va apipa
                if not ip_str.startswith("127.") and not ip_str.startswith("169.254."):
                    try:
                        iface = ipaddress.IPv4Interface(f"{ip_str}/{prefix_str}")
                        is_wifi = "wl" in line.lower()
                        results.append((ip_str, str(iface.netmask), True, is_wifi))
                    except ValueError:
                        pass
        if results:
            return results

    # neu k co lenh ip thi fallback sang ifconfig (tren macos hoac linux cu)
    ifconfig_out = _run_silent_command(["ifconfig"])
    if ifconfig_out:
        for line in ifconfig_out.splitlines():
            m_linux = re.search(
                r"inet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+).*?(?:Mask:|netmask\s+)(\d+\.\d+\.\d+\.\d+)",
                line,
            )
            if m_linux:
                ip_str, mask_str = m_linux.group(1), m_linux.group(2)
                if not ip_str.startswith("127.") and not ip_str.startswith("169.254."):
                    results.append((ip_str, mask_str, True, False))
                continue

            # format tren macos netmask thuong viet o he hex 0xffffff00
            m_mac = re.search(
                r"inet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+0x([0-9a-fA-F]+)",
                line,
            )
            if m_mac:
                ip_str = m_mac.group(1)
                if not ip_str.startswith("127.") and not ip_str.startswith("169.254."):
                    try:
                        mask_int = int(m_mac.group(2), 16)
                        mask_str = str(ipaddress.IPv4Address(mask_int))
                        results.append((ip_str, mask_str, True, False))
                    except ValueError:
                        pass

    return results


def find_free_tcp_port(
    start_port: int = TCP_PORT_START, max_port: int = TCP_PORT_END
) -> int:
    # quet lan luot tu port 5000 den 5050, thu bind thu vao port do
    # neu bind thanh cong nghia la port chua ai dung -> dong lai va lay luon port do
    # ham nay dc goi o file lanchat.py khi khoi dong ung dung de chon port cho TcpManager
    for port in range(int(start_port), int(max_port) + 1):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # tren windows k bat SO_REUSEADDR luc do port vi co the chiem nham port dang lang nghe
            if os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            return port
        except OSError:
            # port da bi app khac chiem thi thu port tiep theo trong vong loop
            continue
        finally:
            sock.close()

    raise RuntimeError(
        f"Không tìm thấy cổng TCP trống nào trong khoảng {start_port}-{max_port}."
    )


def get_local_ip() -> str:
    # lay ip lan that cua may de hien thi tren title cua ung dung va gui ban tin
    # dc goi o lanchat.py khi khoi tao SharedState
    interfaces = (
        _parse_windows_ipconfig()
        if sys.platform == "win32"
        else _parse_unix_interfaces()
    )

    # loc bo may ip loopback 127.x va ip tu gan apipa 169.254.x
    valid_ifaces = [
        item
        for item in interfaces
        if not item[0].startswith("127.") and not item[0].startswith("169.254.")
    ]

    # thu tu uu tien: (1) wifi co gateway, (2) card mang co gateway, (3) bat ky card nao co ipv4 hop le
    for ip_str, _mask, has_gw, is_wifi in valid_ifaces:
        if has_gw and is_wifi:
            return ip_str
    for ip_str, _mask, has_gw, _is_wifi in valid_ifaces:
        if has_gw:
            return ip_str
    if valid_ifaces:
        return valid_ifaces[0][0]

    # meo du phong: tao socket udp ket noi ao toi 8.8.8.8 de hoi he dieu hanh xem card nao di ra ngoai
    # socket udp connect k he gui bat ky goi tin nao ra ngoai ca, chi de tra ip routing cua he dieu hanh
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        ip_candidate = probe.getsockname()[0]
        if ip_candidate and not ip_candidate.startswith("127."):
            return ip_candidate
    except OSError:
        pass
    finally:
        probe.close()

    try:
        host_ip = socket.gethostbyname(socket.gethostname())
        if host_ip and not host_ip.startswith("169.254."):
            return host_ip
    except OSError:
        pass

    return "127.0.0.1"


def get_broadcast_addresses() -> list[str]:
    # tinh toan dia chi subnet broadcast cua tat ca cac card mang dang bat
    # vi du ip 192.168.1.5 netmask 255.255.255.0 thi broadcast la 192.168.1.255
    # ham nay dc goi o network/udp_discovery.py boi UdpBroadcaster de ban goi hello
    interfaces = (
        _parse_windows_ipconfig()
        if sys.platform == "win32"
        else _parse_unix_interfaces()
    )

    addresses: list[str] = []
    seen: set[str] = set()

    def add_unique(addr: str) -> None:
        if addr not in seen:
            seen.add(addr)
            addresses.append(addr)

    for ip_str, mask_str, _has_gw, _is_wifi in interfaces:
        if ip_str.startswith("169.254.") or ip_str.startswith("127."):
            continue
        try:
            # dung thu vien ipaddress de tinh chinh xac dia chi broadcast dua tren ip va netmask
            iface = ipaddress.IPv4Interface(f"{ip_str}/{mask_str}")
            bcast = str(iface.network.broadcast_address)
            add_unique(bcast)
        except ValueError:
            continue

    # them ca limited broadcast (255.255.255.255) va loopback (127.255.255.255) de neu chay 2 cua so tren 1 may van bat dc goi hello
    add_unique("255.255.255.255")
    add_unique("127.255.255.255")
    return addresses


def allow_windows_firewall() -> tuple[bool, str]:
    # them 2 rule vao windows firewall cho dung file python.exe dang chay chu k tat firewall toan bo
    # dc goi tu ui/main_window.py khi nguoi dung bam nut 'mo firewall' tren header
    if sys.platform != "win32":
        return True, "Chức năng mở quyền Windows Firewall chỉ áp dụng trên Windows."

    # lay duong dan tuyet doi den file python.exe dang thuc thi ung dung nay
    exe_path = os.path.abspath(sys.executable)
    quoted_exe = '"' + exe_path + '"'
    tcp_range = f"{TCP_PORT_START}-{TCP_PORT_END}"

    # lenh netsh xoa rule cu va them rule moi cho ca chieu vao (in) va chieu ra (out)
    commands = [
        f'netsh advfirewall firewall delete rule name="{FIREWALL_RULE_UDP}"',
        f'netsh advfirewall firewall delete rule name="{FIREWALL_RULE_TCP}"',
        (
            f'netsh advfirewall firewall add rule name="{FIREWALL_RULE_UDP}" '
            f"dir=in action=allow protocol=UDP localport={UDP_PORT} "
            f"program={quoted_exe} profile=private,public enable=yes"
        ),
        (
            f'netsh advfirewall firewall add rule name="{FIREWALL_RULE_UDP}" '
            f"dir=out action=allow protocol=UDP remoteport={UDP_PORT} "
            f"program={quoted_exe} profile=private,public enable=yes"
        ),
        (
            f'netsh advfirewall firewall add rule name="{FIREWALL_RULE_TCP}" '
            f"dir=in action=allow protocol=TCP localport={tcp_range} "
            f"program={quoted_exe} profile=private,public enable=yes"
        ),
        (
            f'netsh advfirewall firewall add rule name="{FIREWALL_RULE_TCP}" '
            f"dir=out action=allow protocol=TCP remoteport={tcp_range} "
            f"program={quoted_exe} profile=private,public enable=yes"
        ),
    ]

    # kiem tra xem process hien tai da co quyen administrator chua bang IsUserAnAdmin cua windows
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        is_admin = False

    if is_admin:
        # co quyen admin roi thi chay luon bang subprocess k can hoi UAC
        for idx, cmd_str in enumerate(commands):
            proc = subprocess.run(
                cmd_str,
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if idx >= 2 and proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                return False, f"Lỗi khi thêm rule Firewall: {detail}"
        return (
            True,
            f"Đã mở quyền Firewall ({FIREWALL_RULE_UDP}, {FIREWALL_RULE_TCP}) cho {exe_path}.",
        )

    # neu chua co quyen admin thi dung ShellExecuteW goi lenh runas de bat hop thoai UAC len xin quyen
    cmd_chain = " & ".join(commands)
    cmd_args = "/c " + cmd_chain
    try:
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "cmd.exe", cmd_args, None, 0
        )
    except Exception as exc:
        return False, f"Không thể gọi UAC để mở Firewall: {exc}"

    # ret > 32 theo chuan win32 api nghia la goi hop thoai UAC thanh cong
    if int(ret) > 32:
        return (
            True,
            (
                f"Đã gửi yêu cầu UAC thêm 2 quy tắc {FIREWALL_RULE_UDP} (UDP {UDP_PORT}) "
                f"và {FIREWALL_RULE_TCP} (TCP {tcp_range}) cho {exe_path}."
            ),
        )

    return (
        False,
        f"Không thể nâng quyền UAC (mã trả về {ret}). Vui lòng bấm Yes khi Windows hỏi.",
    )
