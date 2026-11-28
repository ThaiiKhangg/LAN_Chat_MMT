"""Cửa sổ đăng nhập gọn đẹp cho LAN Chat (tự động điền cổng TCP trống)."""

from __future__ import annotations

import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from config import APP_NAME, PEER_TIMEOUT_SECONDS, TCP_PORT_END, TCP_PORT_START, UDP_PORT
from core.protocol import decode_hello, sanitize_name
from network.net_utils import find_free_tcp_port, get_local_ip


class LoginWindow:
    """Hiển thị hộp thoại nhập Tên hiển thị và Cổng TCP trước khi vào ứng dụng chính."""

    def __init__(self) -> None:
        self.result: tuple[str, int] | None = None

        # Lắng nghe ngầm gói UDP HELLO để phát hiện tên đang được sử dụng trên mạng
        self._active_names: dict[str, float] = {}
        self._names_lock = threading.Lock()
        self._stop_sniff = threading.Event()
        self._sniff_sock: socket.socket | None = None

        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title(APP_NAME)
        self.root.resizable(False, False)

        width, height = 430, 390
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        pos_x = max(0, (screen_w - width) // 2)
        pos_y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

        self.root.protocol("WM_DELETE_WINDOW", self._on_cancel)

        try:
            default_port = str(find_free_tcp_port(TCP_PORT_START, TCP_PORT_END))
        except RuntimeError:
            default_port = str(TCP_PORT_START)
        local_ip = get_local_ip()

        container = ctk.CTkFrame(self.root, corner_radius=16, fg_color=("white", "#1E293B"))
        container.pack(fill="both", expand=True, padx=20, pady=20)

        # Logo & Tiêu đề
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

        # Ô nhập Tên hiển thị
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
        self.name_entry.bind("<Return>", lambda _e: self._on_submit())
        self.name_entry.bind("<KeyRelease>", lambda _e: self._update_name_warning())
        self._default_name_border = self.name_entry.cget("border_color")
        self._default_name_text_color = self.name_entry.cget("text_color")

        self.name_warn_lbl = ctk.CTkLabel(
            container,
            text="",
            height=16,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#EF4444",
            anchor="w",
        )
        self.name_warn_lbl.pack(fill="x", padx=26, pady=(0, 6))

        # Ô nhập Cổng TCP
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
        self.port_entry.insert(0, default_port)
        self.port_entry.pack(fill="x", padx=24, pady=(0, 20))
        self.port_entry.bind("<Return>", lambda _e: self._on_submit())

        # Nút vào ứng dụng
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

        self.root.after(100, self.name_entry.focus_set)

        self._sniffer = threading.Thread(
            target=self._udp_sniff_worker,
            name="Login-UDP-Sniffer",
            daemon=True,
        )
        self._sniffer.start()
        self._refresh_job = self.root.after(1000, self._periodic_name_check)

    def _udp_sniff_worker(self) -> None:
        """Lắng nghe ngầm gói UDP HELLO trong suốt thời gian mở cửa sổ đăng nhập."""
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
        """Loại bỏ tên của các peer không còn gửi HELLO quá thời gian timeout."""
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
        """Trả về tên đang hoạt động trùng với candidate (không phân biệt hoa thường), hoặc None."""
        self._prune_expired_names()
        target = candidate.lower()
        with self._names_lock:
            for existing in self._active_names:
                if existing.lower() == target:
                    return existing
        return None

    def _update_name_warning(self) -> str | None:
        """Tô đỏ ô tên và hiện dòng cảnh báo inline nếu tên đang nhập trùng trên mạng."""
        raw_name = self.name_entry.get().strip()
        existing_name: str | None = None
        clean_name = ""
        if raw_name:
            try:
                clean_name = sanitize_name(raw_name)
                existing_name = self._find_duplicate_name(clean_name)
            except ValueError:
                existing_name = None

        if existing_name is not None:
            warn_text = (
                f'Tên "{clean_name}" đã được sử dụng trên mạng.'
                if existing_name == clean_name
                else f'Tên "{clean_name}" trùng với "{existing_name}" đang dùng.'
            )
            self.name_entry.configure(border_color="#EF4444", text_color="#EF4444")
            self.name_warn_lbl.configure(text=warn_text)
            return existing_name

        self.name_entry.configure(
            border_color=self._default_name_border,
            text_color=self._default_name_text_color,
        )
        self.name_warn_lbl.configure(text="")
        return None

    def _periodic_name_check(self) -> None:
        """Định kỳ cập nhật cảnh báo nếu có gói HELLO mới tới sau khi người dùng đã gõ."""
        if self._stop_sniff.is_set():
            return
        self._update_name_warning()
        self._refresh_job = self.root.after(1000, self._periodic_name_check)

    def _stop_sniffer(self) -> None:
        """Dừng luồng lắng nghe UDP và đóng socket ngay trước khi vào app chính."""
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
        raw_name = self.name_entry.get().strip()
        raw_port = self.port_entry.get().strip()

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

        if self._update_name_warning() is not None:
            self.name_entry.focus_set()
            return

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

        self._stop_sniffer()
        self.result = (clean_name, port_num)
        self.root.quit()
        self.root.destroy()

    def _on_cancel(self) -> None:
        self._stop_sniffer()
        self.result = None
        self.root.quit()
        self.root.destroy()

    def run(self) -> tuple[str, int] | None:
        """Chạy vòng lặp cửa sổ đăng nhập và trả về (name, port) hoặc None."""
        self.root.mainloop()
        return self.result
