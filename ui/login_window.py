# cua so dang nhap, tu dong do port tcp trong va nghe ngam udp check trung ten
# su dung thu vien customtkinter de tao giao dien dep, bo goc hien dai

from __future__ import annotations

import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox

# thu vien customtkinter giup tao giao dien dep hon tkinter truyen thong rat nhieu
import customtkinter as ctk

# lay ten ung dung va cac thiet lap port, timeout tu config.py
from config import APP_NAME, PEER_TIMEOUT_SECONDS, TCP_PORT_END, TCP_PORT_START, UDP_PORT
# lay ham giai ma goi tin hello va loc ten an toan tu core/protocol.py
from core.protocol import decode_hello, sanitize_name
# lay ham do port tcp trong va lay ip may tu network/net_utils.py
from network.net_utils import find_free_tcp_port, get_local_ip


class LoginWindow:
    # hop thoai de ng dung nhap ten va chon port tcp truoc khi vao giao dien chat
    # dc goi dau tien trong file lanchat.py

    def __init__(self) -> None:
        self.result: tuple[str, int] | None = None

        # dict luu may cai ten dang online tren mang lan de check xem co bi trung k: key la ten, value la thoi gian last_seen
        self._active_names: dict[str, float] = {}
        self._names_lock = threading.Lock()
        self._stop_sniff = threading.Event()
        self._sniff_sock: socket.socket | None = None

        # set giao dien che do sang light mode, tone mau chu dao mau xanh blue
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        # khoi tao cua so goc cua customtkinter
        self.root = ctk.CTk()
        self.root.title(APP_NAME)
        # k cho ng dung keo gian kich thuoc cua so login (co dinh rong 430 cao 390)
        self.root.resizable(False, False)

        # tinh toan toa do de can giua cua so tren man hinh
        # winfo_screenwidth va winfo_screenheight lay chieu rong va cao man hinh nguoi dung
        width, height = 430, 390
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        pos_x = max(0, (screen_w - width) // 2)
        pos_y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

        # bat su kien bam nut X tren goc phai cua so de dong an toan
        self.root.protocol("WM_DELETE_WINDOW", self._on_cancel)

        # tu dong tim mot port tcp con trong tu 5000 den 5050 bang ham find_free_tcp_port de dien san vao o port
        try:
            default_port = str(find_free_tcp_port(TCP_PORT_START, TCP_PORT_END))
        except RuntimeError:
            default_port = str(TCP_PORT_START)
        local_ip = get_local_ip()

        # khung container bo goc mau trang / toi (corner_radius=16 giup goc bo tron)
        container = ctk.CTkFrame(self.root, corner_radius=16, fg_color=("white", "#1E293B"))
        container.pack(fill="both", expand=True, padx=20, pady=20)

        # logo va tieu de app: dung emoji 💬 lam icon truc tiep tren nhan CTkLabel chu k can load file anh png
        title_lbl = ctk.CTkLabel(
            container,
            text=f"💬 {APP_NAME}",
            font=ctk.CTkFont(family="Segoe UI", size=24, weight="bold"),
            text_color=("#0068FF", "#38BDF8"),
        )
        title_lbl.pack(pady=(22, 4))

        subtitle_lbl = ctk.CTkLabel(
            container,
            text=f"Chat & Chia sẻ tệp P2P trên LAN  •  IP: {local_ip}",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=("#64748B", "#94A3B8"),
        )
        subtitle_lbl.pack(pady=(0, 18))

        # o nhap ten hien thi
        name_lbl = ctk.CTkLabel(
            container,
            text="Tên",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            anchor="w",
        )
        name_lbl.pack(fill="x", padx=24, pady=(0, 4))

        self.name_entry = ctk.CTkEntry(
            container,
            placeholder_text="Ví dụ: Quân, Minh, Lan...",
            height=38,
            corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.name_entry.pack(fill="x", padx=24, pady=(0, 2))
        # bam enter o o ten cung submit vao app luon
        self.name_entry.bind("<Return>", lambda _e: self._on_submit())
        # bat su kien KeyRelease: moi khi go xong 1 phim thi kiem tra xem co trung ten k de doi mau vien do ngay
        self.name_entry.bind("<KeyRelease>", lambda _e: self._update_name_warning())
        # luu lai mau vien va mau chu mac dinh de khi het trung ten thi tra ve binh thuong
        self._default_name_border = self.name_entry.cget("border_color")
        self._default_name_text_color = self.name_entry.cget("text_color")

        # nhan bao loi trung ten mau do, binh thuong de trong
        self.name_warn_lbl = ctk.CTkLabel(
            container,
            text="",
            height=16,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#EF4444",
            anchor="w",
        )
        self.name_warn_lbl.pack(fill="x", padx=26, pady=(0, 6))

        # o nhap cong tcp
        port_lbl = ctk.CTkLabel(
            container,
            text="Cổng TCP lắng nghe",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            anchor="w",
        )
        port_lbl.pack(fill="x", padx=24, pady=(0, 4))

        self.port_entry = ctk.CTkEntry(
            container,
            height=38,
            corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        # dien san port trong vua tim dc vao o entry
        self.port_entry.insert(0, default_port)
        self.port_entry.pack(fill="x", padx=24, pady=(0, 20))
        self.port_entry.bind("<Return>", lambda _e: self._on_submit())

        # nut bam xac nhan vao app (mau xanh duong #0068FF, hover mau #0052CC)
        enter_btn = ctk.CTkButton(
            container,
            text=f"Vào {APP_NAME}",
            height=42,
            corner_radius=10,
            fg_color="#0068FF",
            hover_color="#0052CC",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._on_submit,
        )
        enter_btn.pack(fill="x", padx=24, pady=(0, 18))

        # tu dong focus con tro vao o nhap ten sau 100ms de ng dung go dc luon ma k can click chuot
        self.root.after(100, self.name_entry.focus_set)

        # bat luong ngam bat goi udp hello de xem nhung ai dang online tren mang lan
        self._sniffer = threading.Thread(
            target=self._udp_sniff_worker,
            name="Login-UDP-Sniffer",
            daemon=True,
        )
        self._sniffer.start()
        # dinh ky moi 1s kiem tra lai ten de neu co goi tin hello moi thi canh bao ngay
        self._refresh_job = self.root.after(1000, self._periodic_name_check)

    def _udp_sniff_worker(self) -> None:
        # luong nay bind vao port 9999 udp de nghe ngam goi hello cua cac may khac trong lan
        # nho do ma biet truoc dc ai dang online de check trung ten ngay tai man hinh login
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.settimeout(0.5)
            try:
                sock.bind(("", UDP_PORT))
            except OSError:
                # neu port 9999 dang bi chiem thi bo qua, k lam crash app
                return

            with self._names_lock:
                if self._stop_sniff.is_set():
                    return
                self._sniff_sock = sock

            while not self._stop_sniff.is_set():
                try:
                    data, _addr = sock.recvfrom(4096)
                    parsed = decode_hello(data)
                    if parsed is not None:
                        peer_name, _port, _status = parsed
                        now = time.monotonic()
                        with self._names_lock:
                            # luu ten va thoi gian nhan dc goi hello
                            self._active_names[peer_name] = now
                except socket.timeout:
                    pass
                except OSError:
                    break

                self._prune_expired_names()
        finally:
            with self._names_lock:
                if self._sniff_sock is sock:
                    self._sniff_sock = None
            try:
                sock.close()
            except OSError:
                pass

    def _prune_expired_names(self) -> None:
        # xoa may cai ten da qua 10s (PEER_TIMEOUT_SECONDS) k thay phat tin hieu nua (ng ta da tat app)
        now = time.monotonic()
        with self._names_lock:
            expired = [
                name
                for name, last_seen in self._active_names.items()
                if (now - last_seen) > PEER_TIMEOUT_SECONDS
            ]
            for name in expired:
                del self._active_names[name]

    def _find_duplicate_name(self, candidate: str) -> str | None:
        # tim xem ten ng dung nhap co bi trung vs ten ai dang online k (k phan biet chu hoa chu thuong)
        self._prune_expired_names()
        target = candidate.lower()
        with self._names_lock:
            for existing in self._active_names:
                if existing.lower() == target:
                    return existing
        return None

    def _update_name_warning(self) -> str | None:
        # kiem tra va to mau do cho o nhap ten neu bi trung ten
        raw_name = self.name_entry.get().strip()
        existing_name: str | None = None
        clean_name = ""
        if raw_name:
            try:
                clean_name = sanitize_name(raw_name)
                existing_name = self._find_duplicate_name(clean_name)
            except ValueError:
                existing_name = None

        # neu bi trung thi doi vien o text sang do va hien dong canh bao (k dung popup bat len kho chiu)
        if existing_name is not None:
            warn_text = (
                f'Tên "{clean_name}" đã được sử dụng trên mạng.'
                if existing_name == clean_name
                else f'Tên "{clean_name}" trùng với "{existing_name}" đang dùng.'
            )
            self.name_entry.configure(border_color="#EF4444", text_color="#EF4444")
            self.name_warn_lbl.configure(text=warn_text)
            return existing_name

        # neu k trung thi tra lai mau mac dinh
        self.name_entry.configure(
            border_color=self._default_name_border,
            text_color=self._default_name_text_color,
        )
        self.name_warn_lbl.configure(text="")
        return None

    def _periodic_name_check(self) -> None:
        # cu moi giay lai goi check 1 lan de neu ng khac bat app len trung ten thi canh bao lien
        if self._stop_sniff.is_set():
            return
        self._update_name_warning()
        self._refresh_job = self.root.after(1000, self._periodic_name_check)

    def _stop_sniffer(self) -> None:
        # tat luong sniffer va dong socket truoc khi vao app chinh de giai phong port 9999 cho UDPListener
        self._stop_sniff.set()
        if getattr(self, "_refresh_job", None) is not None:
            try:
                self.root.after_cancel(self._refresh_job)
            except Exception:
                pass
            self._refresh_job = None
        with self._names_lock:
            sock = self._sniff_sock
            self._sniff_sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._sniffer.is_alive():
            self._sniffer.join(timeout=0.5)

    def _on_submit(self) -> None:
        # xu ly khi ng dung bam vao app or an enter tren ban phim
        raw_name = self.name_entry.get().strip()
        raw_port = self.port_entry.get().strip()

        # check ten k dc rong va loc ky tu | bang sanitize_name o core/protocol.py
        try:
            clean_name = sanitize_name(raw_name)
        except ValueError:
            messagebox.showwarning(
                APP_NAME,
                "Vui lòng nhập Tên hiển thị hợp lệ (không để trống).",
                parent=self.root,
            )
            self.name_entry.focus_set()
            return

        # neu ten bi trung thi chan k cho vao va giu focus o o nhap ten
        if self._update_name_warning() is not None:
            self.name_entry.focus_set()
            return

        # check port co phai la so nguyen tu 1 den 65535 k
        try:
            port_num = int(raw_port)
            if not (1 <= port_num <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                APP_NAME,
                "Cổng TCP phải là số nguyên từ 1 đến 65535.",
                parent=self.root,
            )
            self.port_entry.focus_set()
            return

        # tat luong sniffer va tra ve ket qua (ten, port) cho file lanchat.py
        self._stop_sniffer()
        self.result = (clean_name, port_num)
        self.root.quit()
        self.root.destroy()

    def _on_cancel(self) -> None:
        # ng dung bam X thoat cua so login thi tat sniffer va dat result la None
        self._stop_sniffer()
        self.result = None
        self.root.quit()
        self.root.destroy()

    def run(self) -> tuple[str, int] | None:
        # bat vong lap mainloop cua tkinter de hien thi cua so
        self.root.mainloop()
        return self.result
