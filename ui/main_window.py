# giao dien chinh cua app phong cach zalo pc, co tab terminal va khung chat p2p
# toan bo giao dien viet bang customtkinter, ket hop he thong hang doi gui_queue de cap nhat an toan giua cac luong

from __future__ import annotations

import os
import queue
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any

# thu vien customtkinter giup tao giao dien dep, bo goc hien dai
import customtkinter as ctk

# lay ten app, thu muc downloads, thoi gian poll gui (50ms) va cac trang thai tu config.py
from config import (
    APP_NAME,
    DOWNLOADS_DIR,
    GUI_POLL_INTERVAL_MS,
    STATUS_AWAY,
    STATUS_ONLINE,
    ensure_downloads_dir,
)
# lay thong tin peer va doi tuong SharedState quan ly trang thai tu core/state.py
from core.state import PeerInfo, SharedState
# lay ham format dung luong file thanh B, KB, MB tu network/file_transfer.py
from network.file_transfer import format_file_size
# lay ham xin quyen mo windows firewall tu network/net_utils.py
from network.net_utils import allow_windows_firewall
# lay class TCPManager quan ly ket noi tcp tu network/tcp_manager.py
from network.tcp_manager import TCPManager

# bang mau giao dien phong cach zalo pc (ho tro ca che do sang va toi cua customtkinter)
COLOR_ZALO_BLUE = "#0068FF"
COLOR_ZALO_BLUE_HOVER = "#0052CC"
COLOR_ONLINE = "#22C55E"
COLOR_AWAY = "#F59E0B"
COLOR_OFFLINE = "#94A3B8"
COLOR_UNREAD = "#EF4444"


def _open_folder_in_explorer(folder_path: str) -> None:
    # mo thu muc downloads tren file explorer cua windows or mac or linux
    # ham nay dc goi khi ng dung bam nut "📂 Mo downloads" tren the file
    os.makedirs(folder_path, exist_ok=True)
    try:
        if sys.platform == "win32":
            # tren windows dung os.startfile de bat cua so explorer mo dung thu muc downloads
            os.startfile(folder_path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            # tren macos dung lenh open
            subprocess.Popen(["open", folder_path])
        else:
            # tren linux dung lenh xdg-open
            subprocess.Popen(["xdg-open", folder_path])
    except Exception as exc:
        messagebox.showerror(APP_NAME, f"Không thể mở thư mục {folder_path}: {exc}")


class MainWindow:
    # class giao dien chinh; nguyen tac bat di bat dich la luong mang k dc dong vao widget tk
    # tat ca du lieu deu phai day qua gui_queue roi luong chinh rut ra ve
    # bien state va tcp_manager dc truyen tu file lanchat.py vao day khi khoi tao

    def __init__(self, state: SharedState, tcp_manager: TCPManager) -> None:
        self.state = state
        self.tcp_manager = tcp_manager
        self._is_closing = False
        self._is_dark_mode = False
        self._suppress_switch_callback = False

        # luu tham chieu den widget the file dang hien thi theo transfer_id de cap nhat % tien do truc tiep
        self._file_card_widgets: dict[str, dict[str, Any]] = {}
        self._rendered_item_ids: set[str] = set()
        self._rendered_chat_peer: str | None = None

        # mac dinh khoi dau bang che do sang (light mode)
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title(f"{APP_NAME}") # — {state.my_name} ({state.my_ip}:{state.my_port})")
        # kich thuoc cua so mac dinh 1040x680, kich thuoc toi thieu 840x560
        self.root.geometry("1040x680")
        self.root.minsize(840, 560)
        # bat su kien nguoi dung bam nut X tren goc phai cua so de dong app an toan
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # dung layout giao dien: thanh header tren cung, sidebar ben trai va workspace ben phai
        self._build_top_header()
        self._build_body_layout()
        self._refresh_peer_list()
        self._show_terminal_view()

        # in banner huong dan len man hinh terminal
        self._print_terminal_banner()
        # bat dau vong lap cu 50ms (GUI_POLL_INTERVAL_MS) rut su kien tu gui_queue ra xu ly 1 lan
        self.root.after(GUI_POLL_INTERVAL_MS, self._poll_gui_queue)

    # --------------------------------------------------
    # xay dung bo cuc giao dien (top header, sidebar, workspace)
    # --------------------------------------------------

    def _build_top_header(self) -> None:
        # thanh header tren cung chua logo, ten ng dung, ip:port, nut firewall va doi theme
        header = ctk.CTkFrame(
            self.root,
            height=56,
            corner_radius=0,
            fg_color=("#FFFFFF", "#0F172A"),
            border_width=1,
            border_color=("#E2E8F0", "#1E293B"),
        )
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        left_box = ctk.CTkFrame(header, fg_color="transparent")
        left_box.pack(side="left", padx=16, pady=8)

        # logo app: dung emoji 💬 lam icon truc tiep tren nhan CTkLabel chu k can load file anh ngoai
        logo_lbl = ctk.CTkLabel(
            left_box,
            text=f"💬 {APP_NAME}",
            font=ctk.CTkFont(family="Segoe UI", size=19, weight="bold"),
            text_color=(COLOR_ZALO_BLUE, "#38BDF8"),
        )
        logo_lbl.pack(side="left")

        # thong tin ten ng dung va dia chi ip:port dang mo lang nghe (lay tu state.my_name, state.my_ip, state.my_port)
        info_text = f"   |   {self.state.my_name} ({self.state.my_ip}:{self.state.my_port})"
        self.user_info_lbl = ctk.CTkLabel(
            left_box,
            text=info_text,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=("#334155", "#CBD5E1"),
        )
        self.user_info_lbl.pack(side="left", padx=(4, 0))

        right_box = ctk.CTkFrame(header, fg_color="transparent")
        right_box.pack(side="right", padx=14, pady=8)

        # nut mo quyen firewall tren windows neu bi chan mang
        # goi ham allow_windows_firewall ben network/net_utils.py
        if sys.platform == "win32":
            self.firewall_btn = ctk.CTkButton(
                right_box,
                text="Mở Firewall",
                height=34,
                corner_radius=8,
                fg_color=("#EFF6FF", "#1E293B"),
                hover_color=("#DBEAFE", "#334155"),
                text_color=(COLOR_ZALO_BLUE, "#38BDF8"),
                border_width=1,
                border_color=("#BFDBFE", "#334155"),
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                command=self._on_allow_firewall,
            )
            self.firewall_btn.pack(side="left", padx=(0, 8))

        # nut chuyen qua lai giua giao dien sang va toi: dung emoji 🌙 lam icon
        self.theme_btn = ctk.CTkButton(
            right_box,
            text="🌙 Tối",
            width=82,
            height=34,
            corner_radius=8,
            fg_color=("#F1F5F9", "#1E293B"),
            hover_color=("#E2E8F0", "#334155"),
            text_color=("#1E293B", "#F8FAFC"),
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._toggle_theme,
        )
        self.theme_btn.pack(side="left")

    def _build_body_layout(self) -> None:
        body = ctk.CTkFrame(self.root, corner_radius=0, fg_color=("#F1F5F9", "#0B1120"))
        body.pack(fill="both", expand=True)

        # --------------------------------------------------
        # cot trai: sidebar rong khoang 275px chua danh sach online
        # --------------------------------------------------
        self.sidebar = ctk.CTkFrame(
            body,
            width=275,
            corner_radius=0,
            fg_color=("#FFFFFF", "#111827"),
            border_width=1,
            border_color=("#E2E8F0", "#1F2937"),
        )
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        # hop chon trang thai online or away
        status_card = ctk.CTkFrame(
            self.sidebar,
            corner_radius=12,
            fg_color=("#F8FAFC", "#1E293B"),
            border_width=1,
            border_color=("#E2E8F0", "#334155"),
        )
        status_card.pack(fill="x", padx=12, pady=(12, 10))

        status_row = ctk.CTkFrame(status_card, fg_color="transparent")
        status_row.pack(fill="x", padx=12, pady=10)

        # cham tron ● bieu thi trang thai (xanh = online, vang = away)
        self.my_status_dot = ctk.CTkLabel(
            status_row,
            text="●",
            font=ctk.CTkFont(size=16),
            text_color=COLOR_ONLINE,
        )
        self.my_status_dot.pack(side="left", padx=(0, 6))

        self.my_status_label = ctk.CTkLabel(
            status_row,
            text="Online",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        )
        self.my_status_label.pack(side="left")

        # cong tac gat online <-> away bang CTkSwitch
        self.status_switch = ctk.CTkSwitch(
            status_row,
            text="",
            width=46,
            onvalue=1,
            offvalue=0,
            progress_color=COLOR_ONLINE,
            fg_color=COLOR_AWAY,
            command=self._on_status_switch,
        )
        self.status_switch.select()
        self.status_switch.pack(side="right")

        # nut ghim cố định de mo tab terminal
        self.terminal_pin_btn = ctk.CTkButton(
            self.sidebar,
            text="Terminal",
            height=46,
            corner_radius=12,
            anchor="w",
            fg_color=("#EFF6FF", "#1E3A5F"),
            hover_color=("#DBEAFE", "#1E40AF"),
            text_color=(COLOR_ZALO_BLUE, "#93C5FD"),
            border_width=2,
            border_color=(COLOR_ZALO_BLUE, "#38BDF8"),
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._show_terminal_view,
        )
        self.terminal_pin_btn.pack(fill="x", padx=12, pady=(0, 12))

        # tieu de danh sach ng dung dang online
        self.active_count_lbl = ctk.CTkLabel(
            self.sidebar,
            text="ĐANG HOẠT ĐỘNG (0)",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=("#64748B", "#94A3B8"),
            anchor="w",
        )
        self.active_count_lbl.pack(fill="x", padx=16, pady=(0, 6))

        # danh sach cuon bang CTkScrollableFrame chua cac peer tim thay
        self.peer_scroll = ctk.CTkScrollableFrame(
            self.sidebar,
            corner_radius=0,
            fg_color="transparent",
        )
        self.peer_scroll.pack(fill="both", expand=True, padx=6, pady=(0, 8))

        # --------------------------------------------------
        # khu vuc chinh ben phai (workspace) chua terminal hoac khung chat
        # --------------------------------------------------
        self.workspace = ctk.CTkFrame(body, corner_radius=0, fg_color="transparent")
        self.workspace.pack(side="right", fill="both", expand=True)

        self._build_terminal_workspace()
        self._build_chat_workspace()

    def _build_terminal_workspace(self) -> None:
        # khung man hinh terminal
        self.terminal_frame = ctk.CTkFrame(
            self.workspace,
            corner_radius=0,
            fg_color=("#F8FAFC", "#0B1120"),
        )

        # thanh tieu de cua terminal
        term_header = ctk.CTkFrame(
            self.terminal_frame,
            height=54,
            corner_radius=0,
            fg_color=("#FFFFFF", "#111827"),
            border_width=1,
            border_color=("#E2E8F0", "#1F2937"),
        )
        term_header.pack(fill="x")
        term_header.pack_propagate(False)

        ctk.CTkLabel(
            term_header,
            text="Terminal",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
        ).pack(side="left", padx=16)

        # hien thi ng dang dc chon de chat qua terminal
        self.term_partner_lbl = ctk.CTkLabel(
            term_header,
            text="Bạn chat: Chưa chọn (/chat <tên | số>)",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=("#64748B", "#94A3B8"),
        )
        self.term_partner_lbl.pack(side="right", padx=16)

        # o textbox nen toi kieu console de in log va lenh
        self.terminal_textbox = ctk.CTkTextbox(
            self.terminal_frame,
            corner_radius=12,
            fg_color="#0F172A",
            text_color="#E2E8F0",
            font=ctk.CTkFont(family="Consolas", size=13),
            wrap="word",
            activate_scrollbars=True,
        )
        self.terminal_textbox.pack(fill="both", expand=True, padx=14, pady=(12, 10))
        # configure state="disabled" de ng dung k go sua lung tung vao khung log
        self.terminal_textbox.configure(state="disabled")

        # thanh nhap lenh o duoi cung terminal
        term_input_bar = ctk.CTkFrame(
            self.terminal_frame,
            height=56,
            corner_radius=12,
            fg_color=("#FFFFFF", "#111827"),
            border_width=1,
            border_color=("#CBD5E1", "#334155"),
        )
        term_input_bar.pack(fill="x", padx=14, pady=(0, 14))
        term_input_bar.pack_propagate(False)

        self.term_entry = ctk.CTkEntry(
            term_input_bar,
            placeholder_text="Nhập lệnh (/list, /chat, /send, /status, /leave, /help, /quit) hoặc tin nhắn...",
            border_width=0,
            fg_color="transparent",
            font=ctk.CTkFont(family="Consolas", size=13),
        )
        self.term_entry.pack(side="left", fill="both", expand=True, padx=(12, 8), pady=8)
        self.term_entry.bind("<Return>", lambda _e: self._on_terminal_submit())

        term_send_btn = ctk.CTkButton(
            term_input_bar,
            text="Gửi",
            width=96,
            height=36,
            corner_radius=8,
            fg_color=COLOR_ZALO_BLUE,
            hover_color=COLOR_ZALO_BLUE_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_terminal_submit,
        )
        term_send_btn.pack(side="right", padx=(0, 10), pady=8)

    def _build_chat_workspace(self) -> None:
        # khung man hinh chat truc tiep kieu zalo
        self.chat_frame = ctk.CTkFrame(
            self.workspace,
            corner_radius=0,
            fg_color=("#EEF2F7", "#0B1120"),
        )

        # header phia tren khung chat gom cham trang thai, ten peer, ip:port va nut thoat
        chat_header = ctk.CTkFrame(
            self.chat_frame,
            height=54,
            corner_radius=0,
            fg_color=("#FFFFFF", "#111827"),
            border_width=1,
            border_color=("#E2E8F0", "#1F2937"),
        )
        chat_header.pack(fill="x")
        chat_header.pack_propagate(False)

        left_info = ctk.CTkFrame(chat_header, fg_color="transparent")
        left_info.pack(side="left", padx=16)

        # cham ● bieu thi trang thai peer
        self.chat_dot_lbl = ctk.CTkLabel(
            left_info,
            text="●",
            font=ctk.CTkFont(size=16),
            text_color=COLOR_ONLINE,
        )
        self.chat_dot_lbl.pack(side="left", padx=(0, 8))

        self.chat_title_lbl = ctk.CTkLabel(
            left_info,
            text="Peer",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
        )
        self.chat_title_lbl.pack(side="left")

        self.chat_sub_lbl = ctk.CTkLabel(
            left_info,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=("#64748B", "#94A3B8"),
        )
        self.chat_sub_lbl.pack(side="left", padx=(10, 0))

        # nut thoat chat de gui BYE va ngat ket noi
        self.leave_chat_btn = ctk.CTkButton(
            chat_header,
            text="Thoát",
            width=86,
            height=32,
            corner_radius=8,
            fg_color=("#FEE2E2", "#450A0A"),
            hover_color=("#FECACA", "#7F1D1D"),
            text_color=("#DC2626", "#FCA5A5"),
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._on_leave_current_chat,
        )
        self.leave_chat_btn.pack(side="right", padx=14)

        # vung cuon chua cac tin nhan chat
        self.chat_scroll = ctk.CTkScrollableFrame(
            self.chat_frame,
            corner_radius=0,
            fg_color="transparent",
        )
        self.chat_scroll.pack(fill="both", expand=True, padx=12, pady=(8, 6))

        # thanh nhap tin nhan o duoi cung
        input_bar = ctk.CTkFrame(
            self.chat_frame,
            height=58,
            corner_radius=12,
            fg_color=("#FFFFFF", "#111827"),
            border_width=1,
            border_color=("#CBD5E1", "#334155"),
        )
        input_bar.pack(fill="x", padx=14, pady=(0, 14))
        input_bar.pack_propagate(False)

        # nut chon file gui: dung emoji 📎 (cai kep giay) lam icon nut bam
        attach_btn = ctk.CTkButton(
            input_bar,
            text="📎",
            width=44,
            height=38,
            corner_radius=8,
            fg_color=("#F1F5F9", "#1E293B"),
            hover_color=("#E2E8F0", "#334155"),
            text_color=("#1E293B", "#E2E8F0"),
            font=ctk.CTkFont(size=17),
            command=self._on_attach_file,
        )
        attach_btn.pack(side="left", padx=(10, 6), pady=8)

        self.chat_entry = ctk.CTkEntry(
            input_bar,
            placeholder_text="",    #"Nhập tin nhắn...",
            border_width=0,
            fg_color="transparent",
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.chat_entry.pack(side="left", fill="both", expand=True, padx=6, pady=8)
        self.chat_entry.bind("<Return>", lambda _e: self._on_send_chat_message())

        # nut gui tin nhan
        send_btn = ctk.CTkButton(
            input_bar,
            text="Gửi",
            width=82,
            height=38,
            corner_radius=8,
            fg_color=COLOR_ZALO_BLUE,
            hover_color=COLOR_ZALO_BLUE_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_send_chat_message,
        )
        send_btn.pack(side="right", padx=(6, 10), pady=8)

    # --------------------------------------------------
    # chuyen doi qua lai giua cac man hinh va cap nhat sidebar
    # --------------------------------------------------

    def _show_terminal_view(self) -> None:
        # an man hinh chat va hien thi man hinh terminal
        self.state.set_current_view("terminal")
        self._rendered_chat_peer = None
        self.chat_frame.pack_forget()
        self.terminal_frame.pack(fill="both", expand=True)
        self.terminal_pin_btn.configure(
            border_width=2,
            border_color=(COLOR_ZALO_BLUE, "#38BDF8"),
        )
        self._update_terminal_partner_label()
        self._refresh_peer_list()
        self.term_entry.focus_set()

    def _show_chat_view(self, peer_name: str, connect_tcp: bool = True) -> None:
        # an terminal va bat man hinh chat voi peer_name
        self.state.set_current_view(peer_name)
        # xoa so tin nhan chua doc cua ng nay ve 0
        self.state.clear_unread(peer_name)
        # neu can ket noi tcp thi day vao hang doi ket noi cua tcp_manager
        if connect_tcp:
            self.tcp_manager.enqueue_connect(peer_name)

        self.terminal_frame.pack_forget()
        self.chat_frame.pack(fill="both", expand=True)
        self.terminal_pin_btn.configure(
            border_width=1,
            border_color=("#BFDBFE", "#334155"),
        )

        self._update_chat_header(peer_name)
        # ve lai toan bo tin nhan cu cua ng nay tu lich su chat trong SharedState
        self._render_full_chat_history(peer_name)
        self._refresh_peer_list()
        self._update_terminal_partner_label()
        self.chat_entry.configure(placeholder_text=f"Nhập tin nhắn tới {peer_name}...")
        self.chat_entry.focus_set()

    def _update_chat_header(self, peer_name: str) -> None:
        # cap nhat thong tin peer len thanh tieu de chat
        peer = self.state.get_peer(peer_name)
        self.chat_title_lbl.configure(text=peer_name)
        if peer is None:
            self.chat_dot_lbl.configure(text_color=COLOR_OFFLINE)
            self.chat_sub_lbl.configure(text="Offline (giữ lịch sử phiên)")
        elif peer.status == STATUS_ONLINE:
            self.chat_dot_lbl.configure(text_color=COLOR_ONLINE)
            self.chat_sub_lbl.configure(text=f"{peer.ip}:{peer.port}  •  Online")
        else:
            self.chat_dot_lbl.configure(text_color=COLOR_AWAY)
            self.chat_sub_lbl.configure(text=f"{peer.ip}:{peer.port}  •  Away")

    def _update_terminal_partner_label(self) -> None:
        # cap nhat nhan hien thi nguoi dang chat len goc phai cua terminal
        active = self.state.get_active_peer()
        if not active:
            self.term_partner_lbl.configure(
                text="Bạn chat: Chưa chọn (/chat <tên | số>)"
            )
            return
        peer = self.state.get_peer(active)
        if peer is None:
            self.term_partner_lbl.configure(text=f"Bạn chat: {active} (Offline)")
        else:
            self.term_partner_lbl.configure(
                text=f"Bạn chat: {peer.name} ({peer.ip}:{peer.port})"
            )

    def _refresh_peer_list(self) -> None:
        # ve lai danh sach peer tren thanh sidebar
        # xoa sach cac dong cu truoc khi ve moi
        for child in self.peer_scroll.winfo_children():
            child.destroy()

        peers = self.state.get_peers()
        self.active_count_lbl.configure(text=f"ĐANG HOẠT ĐỘNG ({len(peers)})")

        # neu chua co ai thi hien dong thong bao dang do mang
        if not peers:
            empty_lbl = ctk.CTkLabel(
                self.peer_scroll,
                text="Đang dò người dùng trên mạng LAN...\n(Phát UDP mỗi 3 giây)",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=("#94A3B8", "#64748B"),
                justify="center",
            )
            empty_lbl.pack(pady=24, padx=8)
            return

        current_view = self.state.get_current_view()
        active_peer = self.state.get_active_peer()

        # tao tung dong cho tung peer trong danh sach
        for peer in peers:
            self._create_peer_row(peer, current_view, active_peer)

    def _create_peer_row(
        self, peer: PeerInfo, current_view: str, active_peer: str | None
    ) -> None:
        # tao 1 the peer o sidebar gom ten, ip, port, cham status va so tin chua doc
        is_selected = current_view == peer.name or (
            current_view == "terminal" and active_peer == peer.name
        )
        bg_color = (
            ("#DBEAFE", "#1E3A5F") if is_selected else ("#FFFFFF", "#111827")
        )
        hover_bg = ("#EFF6FF", "#1E293B")

        row = ctk.CTkFrame(
            self.peer_scroll,
            corner_radius=10,
            fg_color=bg_color,
            cursor="hand2",
        )
        row.pack(fill="x", padx=4, pady=3)

        dot_color = COLOR_ONLINE if peer.status == STATUS_ONLINE else COLOR_AWAY
        status_text = "Online" if peer.status == STATUS_ONLINE else "Away"

        # cham ● status
        dot_lbl = ctk.CTkLabel(
            row,
            text="●",
            font=ctk.CTkFont(size=15),
            text_color=dot_color,
            width=18,
        )
        dot_lbl.pack(side="left", padx=(10, 6), pady=10)

        text_box = ctk.CTkFrame(row, fg_color="transparent")
        text_box.pack(side="left", fill="x", expand=True, pady=6)

        name_lbl = ctk.CTkLabel(
            text_box,
            text=peer.name,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            anchor="w",
        )
        name_lbl.pack(fill="x")

        sub_lbl = ctk.CTkLabel(
            text_box,
            text=f"{peer.ip}:{peer.port} • {status_text}",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=("#64748B", "#94A3B8"),
            anchor="w",
        )
        sub_lbl.pack(fill="x")

        # neu co tin nhan chua doc thi ve badge mau do hien so tin
        unread = self.state.get_unread_count(peer.name)
        widgets_to_bind: list[Any] = [row, dot_lbl, text_box, name_lbl, sub_lbl]

        if unread > 0:
            badge = ctk.CTkLabel(
                row,
                text=f" {unread} ",
                fg_color=COLOR_UNREAD,
                text_color="#FFFFFF",
                corner_radius=10,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                height=22,
            )
            badge.pack(side="right", padx=(4, 10))
            widgets_to_bind.append(badge)

        # click vao the nay thi mo man hinh chat voi peer do
        def on_click(_event: Any, target_name: str = peer.name) -> None:
            self._show_chat_view(target_name, connect_tcp=True)

        # hieu ung hover chuot doi mau nen cho dep
        def on_enter(_event: Any) -> None:
            if not is_selected:
                row.configure(fg_color=hover_bg)

        def on_leave(_event: Any) -> None:
            if not is_selected:
                row.configure(fg_color=bg_color)

        for w in widgets_to_bind:
            w.bind("<Button-1>", on_click)
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)

    # --------------------------------------------------
    # render bong bong chat va the file
    # --------------------------------------------------

    def _render_full_chat_history(self, peer_name: str) -> None:
        # xoa sach khung chat roi ve lai toan bo tin nhan cua peer_name
        for child in self.chat_scroll.winfo_children():
            child.destroy()
        self._file_card_widgets.clear()
        self._rendered_item_ids.clear()
        self._rendered_chat_peer = peer_name

        history = self.state.get_chat_history(peer_name)
        if not history:
            hint = ctk.CTkLabel(
                self.chat_scroll,
                text=f"Bắt đầu trò chuyện P2P với {peer_name} 👋",
                font=ctk.CTkFont(family="Segoe UI", size=13),
                text_color=("#94A3B8", "#64748B"),
            )
            hint.pack(pady=30)
            return

        for item in history:
            self._append_chat_item_widget(item)
        self._scroll_chat_to_bottom()

    def _append_chat_item_widget(self, item: dict[str, Any]) -> None:
        # them 1 bong bong tin nhan or the file vao khung chat
        item_id = str(item.get("item_id", ""))
        # kiem tra tranh bi ve trung 2 lan cung mot tin nhan bang set _rendered_item_ids
        if item_id and item_id in self._rendered_item_ids:
            return
        if item_id:
            self._rendered_item_ids.add(item_id)

        # neu dang co dong chu 'Bat dau tro chuyen...' thi xoa di
        children = self.chat_scroll.winfo_children()
        if len(children) == 1 and isinstance(children[0], ctk.CTkLabel):
            txt = str(children[0].cget("text"))
            if txt.startswith("Bắt đầu trò chuyện P2P"):
                children[0].destroy()

        kind = item.get("kind", "text")
        # tin nhan he thong thi can giua, chu xam
        if kind == "system":
            sys_lbl = ctk.CTkLabel(
                self.chat_scroll,
                text=f"{item.get('timestamp', '')}  •  {item.get('text', '')}",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=("#64748B", "#94A3B8"),
                fg_color=("#E2E8F0", "#1E293B"),
                corner_radius=10,
                padx=12,
                pady=4,
                wraplength=500,
            )
            sys_lbl.pack(pady=6)
            return

        # neu la file thi ve the file kem progress bar
        if kind == "file":
            self._create_file_card_widget(item)
            return

        # tin nhan van ban: minh gui thi bong bong xanh can phai, ng khac gui thi mau trang/xam can trai
        is_me = bool(item.get("is_me"))
        row = ctk.CTkFrame(self.chat_scroll, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=4)

        bubble_bg = (
            (COLOR_ZALO_BLUE, "#1D4ED8") if is_me else ("#FFFFFF", "#1E293B")
        )
        text_fg = ("#FFFFFF", "#FFFFFF") if is_me else ("#0F172A", "#F8FAFC")
        time_fg = ("#DBEAFE", "#BFDBFE") if is_me else ("#64748B", "#94A3B8")

        bubble = ctk.CTkFrame(
            row,
            corner_radius=14,
            fg_color=bubble_bg,
            border_width=0 if is_me else 1,
            border_color=("#E2E8F0", "#334155"),
        )
        bubble.pack(side="right" if is_me else "left", padx=4)

        msg_lbl = ctk.CTkLabel(
            bubble,
            text=item.get("text", ""),
            font=ctk.CTkFont(family="Segoe UI", size=13),
            text_color=text_fg,
            justify="left",
            wraplength=440,
        )
        msg_lbl.pack(padx=12, pady=(8, 2), anchor="w")

        time_lbl = ctk.CTkLabel(
            bubble,
            text=item.get("timestamp", ""),
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=time_fg,
        )
        time_lbl.pack(padx=12, pady=(0, 6), anchor="e" if is_me else "w")

    def _create_file_card_widget(self, item: dict[str, Any]) -> None:
        # ve the file gom ten file, dung luong, thanh tien trinh chay va nut mo thu muc
        transfer_id = str(item.get("transfer_id") or item.get("item_id"))
        is_me = bool(item.get("is_me"))
        filename = str(item.get("filename", "file"))
        size_str = format_file_size(int(item.get("size_bytes", 0)))
        progress = float(item.get("progress", 0.0))
        status = str(item.get("status", "transferring"))
        timestamp = str(item.get("timestamp", ""))

        row = ctk.CTkFrame(self.chat_scroll, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=5)

        card = ctk.CTkFrame(
            row,
            width=340,
            corner_radius=14,
            fg_color=("#EFF6FF", "#172554") if is_me else ("#FFFFFF", "#1E293B"),
            border_width=1,
            border_color=("#BFDBFE", "#1D4ED8") if is_me else ("#CBD5E1", "#334155"),
        )
        card.pack(side="right" if is_me else "left", padx=4)

        top_line = ctk.CTkFrame(card, fg_color="transparent")
        top_line.pack(fill="x", padx=12, pady=(10, 6))

        # icon to giay tai lieu: dung emoji 📄 lam icon
        ctk.CTkLabel(
            top_line,
            text="📄",
            font=ctk.CTkFont(size=24),
        ).pack(side="left", padx=(0, 10))

        meta_box = ctk.CTkFrame(top_line, fg_color="transparent")
        meta_box.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            meta_box,
            text=filename,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            anchor="w",
            wraplength=245,
            justify="left",
        ).pack(fill="x")

        direction_lbl = "Đang gửi" if is_me else "Nhận từ peer"
        if status == "done":
            direction_lbl = "Đã gửi" if is_me else "Đã lưu vào downloads/"
        elif status == "error":
            direction_lbl = "Lỗi truyền tệp"

        ctk.CTkLabel(
            meta_box,
            text=f"{size_str}  •  {direction_lbl}  •  {timestamp}",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=("#64748B", "#94A3B8"),
            anchor="w",
        ).pack(fill="x")

        # thanh progress bar bieu thi % bang widget CTkProgressBar
        bar = ctk.CTkProgressBar(
            card,
            width=300,
            height=8,
            corner_radius=4,
            progress_color=COLOR_ONLINE if status == "done" else COLOR_ZALO_BLUE,
        )
        bar.set(max(0.0, min(1.0, progress / 100.0)))
        bar.pack(fill="x", padx=12, pady=(2, 4))

        bottom_line = ctk.CTkFrame(card, fg_color="transparent")
        bottom_line.pack(fill="x", padx=12, pady=(0, 10))

        pct_text = f"{int(round(progress))}%"
        if status == "done":
            pct_text = "100% • Hoàn tất"
        elif status == "error":
            pct_text = "Thất bại (đã hủy/xóa tệp dở)"

        pct_lbl = ctk.CTkLabel(
            bottom_line,
            text=pct_text,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=("#DC2626", "#FCA5A5")
            if status == "error"
            else ("#16A34A", "#4ADE80")
            if status == "done"
            else ("#334155", "#CBD5E1"),
        )
        pct_lbl.pack(side="left")

        # nut mo thu muc downloads khi nhan file xong: dung emoji 📂 lam icon nut bam
        open_btn = ctk.CTkButton(
            bottom_line,
            text="📂 Mở downloads",
            width=124,
            height=26,
            corner_radius=8,
            fg_color=("#E0F2FE", "#0C4A6E"),
            hover_color=("#BAE6FD", "#075985"),
            text_color=("#0369A1", "#7DD3FC"),
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=lambda: _open_folder_in_explorer(ensure_downloads_dir()),
        )
        if not is_me and status == "done":
            open_btn.pack(side="right")

        # luu lai cac widget de khi co event update thi sua truc tiep k can ve lai the
        self._file_card_widgets[transfer_id] = {
            "bar": bar,
            "pct_lbl": pct_lbl,
            "open_btn": open_btn,
            "is_me": is_me,
        }

    def _scroll_chat_to_bottom(self) -> None:
        # tu dong cuon khung chat xuong duoi cung bang yview_moveto(1.0)
        def _do_scroll() -> None:
            try:
                self.chat_scroll._parent_canvas.yview_moveto(1.0)
            except Exception:
                pass

        self.root.after(25, _do_scroll)

    # --------------------------------------------------
    # xu ly su kien ng dung bam nut, go lenh
    # --------------------------------------------------

    def _on_status_switch(self) -> None:
        # khi gat cong tac online / away
        if self._suppress_switch_callback:
            return
        new_status = STATUS_ONLINE if self.status_switch.get() == 1 else STATUS_AWAY
        self._apply_status_visuals(new_status)
        self.state.set_my_status(new_status, notify_ui=False)

    def _apply_status_visuals(self, status: str) -> None:
        # cap nhat mau sac cua dot va nhan trang thai
        self._suppress_switch_callback = True
        try:
            if status == STATUS_ONLINE:
                self.status_switch.select()
                self.my_status_dot.configure(text_color=COLOR_ONLINE)
                self.my_status_label.configure(text="Online")
            else:
                self.status_switch.deselect()
                self.my_status_dot.configure(text_color=COLOR_AWAY)
                self.my_status_label.configure(text="Away")
        finally:
            self._suppress_switch_callback = False

    def _toggle_theme(self) -> None:
        # doi qua lai giua dark mode va light mode
        self._is_dark_mode = not self._is_dark_mode
        if self._is_dark_mode:
            ctk.set_appearance_mode("dark")
            self.theme_btn.configure(text="☀️ Sáng")
        else:
            ctk.set_appearance_mode("light")
            self.theme_btn.configure(text="🌙 Tối")

    def _on_allow_firewall(self) -> None:
        # ng dung bam nut mo firewall tren header
        ok, msg = allow_windows_firewall()
        self.state.log(f"[*] Firewall: {msg}")
        if ok:
            messagebox.showinfo(APP_NAME, msg, parent=self.root)
        else:
            messagebox.showwarning(APP_NAME, msg, parent=self.root)

    def _on_send_chat_message(self) -> None:
        # gui tin nhan khi ng dung an enter or bam nut Gui
        peer_name = self.state.get_current_view()
        if peer_name == "terminal":
            return
        text = self.chat_entry.get().strip()
        if not text:
            return
        self.chat_entry.delete(0, "end")
        # day vao hang doi tcp_manager de gui bat dong bo o luong TCP-Sender
        self.tcp_manager.enqueue_send_text(peer_name, text)

    def _on_attach_file(self) -> None:
        # mo hop thoai chon file tren may de gui bang filedialog.askopenfilename
        peer_name = self.state.get_current_view()
        if peer_name == "terminal":
            return
        filepath = filedialog.askopenfilename(
            title=f"Chọn tệp gửi tới {peer_name}",
            parent=self.root,
        )
        if not filepath:
            return
        ok, err = self.tcp_manager.send_file(peer_name, filepath)
        if not ok:
            messagebox.showerror(APP_NAME, err, parent=self.root)

    def _on_leave_current_chat(self) -> None:
        # thoat khoi cuoc chat hien tai, gui BYE va quay ve man hinh terminal
        peer_name = self.state.get_current_view()
        if peer_name != "terminal":
            self.tcp_manager.enqueue_leave(peer_name)
        self._show_terminal_view()

    # --------------------------------------------------
    # tab terminal: in log va xu ly 7 lenh /
    # --------------------------------------------------

    def _append_terminal_line(self, line: str) -> None:
        # in 1 dong vao o textbox terminal
        self.terminal_textbox.configure(state="normal")
        self.terminal_textbox.insert("end", line + "\n")
        self.terminal_textbox.see("end")
        self.terminal_textbox.configure(state="disabled")

    def _print_terminal_banner(self) -> None:
        # in banner gioi thieu khi moi mo app
        self._append_terminal_line("=" * 90)
        self._append_terminal_line(
            f"  {APP_NAME} Terminal  |  User: {self.state.my_name} ({self.state.my_ip}:{self.state.my_port})"
        )
        self._append_terminal_line(
            f"  Downloads: {DOWNLOADS_DIR}"
        )
        self._append_terminal_line("  Gõ /help để xem danh sách lệnh đầy đủ.")
        self._append_terminal_line("=" * 90)

    def _print_help(self) -> None:
        # in bang tro giup huong dan 7 lenh
        lines = [
            "--- HƯỚNG DẪN ---------------------------------------------------------",
            "  /list                    : Liệt kê người dùng đang online có đánh số",
            "  /chat <tên or số>        : Kết nối TCP & chọn đối tác chat hiện tại",
            "  <văn bản bất kỳ>         : Gửi tin nhắn tới đối tác đang /chat",
            "  /send <đường_dẫn_tệp>    : Gửi tệp (TCP phụ 64KB, không chặn chat)",
            "  /leave                   : Gửi BYE và ngắt phiên chat hiện tại",
            "  /status <online or away> : Đổi trạng thái & đồng bộ Switch bên trái",
            "  /help                    : Hiển thị bảng hướng dẫn lệnh",
            "  /quit                    : Đóng tất cả socket và thoát ứng dụng",
            "-----------------------------------------------------------------------",
        ]
        for ln in lines:
            self._append_terminal_line(ln)

    def _on_terminal_submit(self) -> None:
        # xu ly khi ng dung go lenh vao o terminal roi bam enter
        raw = self.term_entry.get().strip()
        if not raw:
            return
        self.term_entry.delete(0, "end")
        self._append_terminal_line(f"> {raw}")

        # neu k bat dau bang dau / thi mac dinh la gui tin nhan toi ng dang dc chon
        if not raw.startswith("/"):
            active = self.state.get_active_peer()
            if not active:
                self._append_terminal_line(
                    "[!] Chưa chọn bạn chat. Hãy gõ /chat <tên or số> hoặc chọn peer ở cột trái."
                )
                return
            self.tcp_manager.enqueue_send_text(active, raw)
            self._append_terminal_line(f"[Me -> {active}] {raw}")
            return

        # tach phan ten lenh va tham so
        parts = raw.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        # lenh /list: liet ke cac peer online
        if cmd == "/list":
            peers = self.state.get_peers()
            if not peers:
                self._append_terminal_line("[*] Hiện chưa có peer nào khác online.")
            else:
                for idx, p in enumerate(peers, start=1):
                    self._append_terminal_line(
                        f"  {idx}. {p.name} ({p.ip}:{p.port}) {p.status}"
                    )
            return

        # lenh /chat: chon ng chat theo ten or so thu tu
        if cmd == "/chat":
            if not arg:
                self._append_terminal_line("[!] Cú pháp: /chat <name or number>")
                return
            peer = self.state.resolve_peer(arg)
            if peer is None:
                self._append_terminal_line(
                    f"[!] Không tìm thấy peer '{arg}'. Gõ /list để kiểm tra người đang online."
                )
                return
            self.state.set_active_peer(peer.name)
            self.state.clear_unread(peer.name)
            self.tcp_manager.enqueue_connect(peer.name)
            self._update_terminal_partner_label()
            self._refresh_peer_list()
            self._append_terminal_line(
                f"[*] Đã chọn bạn chat: {peer.name} ({peer.ip}:{peer.port}). "
                "Gõ tin nhắn hoặc /send <path> để gửi tệp."
            )
            return

        # lenh /send: gui file qua terminal
        if cmd == "/send":
            active = self.state.get_active_peer()
            if not active:
                self._append_terminal_line(
                    "[!] Chưa chọn bạn chat. Hãy gõ /chat <tên or số> trước khi /send."
                )
                return
            if not arg:
                self._append_terminal_line("[!] Cú pháp: /send <filepath>")
                return
            ok, info = self.tcp_manager.send_file(active, arg)
            if not ok:
                self._append_terminal_line(f"[!] {info}")
            return

        # lenh /leave: thoat chat voi peer hien tai
        if cmd == "/leave":
            active = self.state.get_active_peer()
            if not active:
                self._append_terminal_line("[*] Hiện không có phiên chat nào đang mở.")
                return
            self.tcp_manager.enqueue_leave(active)
            self.state.set_active_peer(None)
            self._update_terminal_partner_label()
            self._refresh_peer_list()
            return

        # lenh /status: doi status online or away
        if cmd == "/status":
            target_status = arg.lower()
            if target_status not in (STATUS_ONLINE, STATUS_AWAY):
                self._append_terminal_line("[!] Cú pháp: /status <online or away>")
                return
            self.state.set_my_status(target_status, notify_ui=True)
            return

        # lenh /help: in tro giup
        if cmd == "/help":
            self._print_help()
            return

        # lenh /quit: tat ung dung
        if cmd == "/quit":
            self._on_close()
            return

        self._append_terminal_line(
            f"[!] Lệnh không hợp lệ: '{cmd}'. Gõ /help để xem hướng dẫn."
        )

    # --------------------------------------------------
    # vong rut su kien gui_queue tren luong chinh (after 50ms)
    # --------------------------------------------------

    def _poll_gui_queue(self) -> None:
        # cu moi 50ms luong tk se goi ham nay de rut toi da 60 su kien tu queue ra ve len man hinh
        # day la ky thuat giup app chay muot ma, cac luong mang khong bao gio bi xung dot voi tkinter
        if self._is_closing:
            return

        processed = 0
        while processed < 60:
            try:
                event_type, payload = self.state.gui_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1
            self._handle_gui_event(event_type, payload)

        if not self._is_closing:
            self.root.after(GUI_POLL_INTERVAL_MS, self._poll_gui_queue)

    def _handle_gui_event(self, event_type: str, payload: Any) -> None:
        # phan loai tung su kien day ve tu luong mang de goi ham xu ly tuong ung
        if event_type == "LOG":
            self._append_terminal_line(str(payload))
            return

        if event_type == "STATUS_CHANGED":
            self._apply_status_visuals(str(payload))
            return

        if event_type == "PEERS_CHANGED":
            self._refresh_peer_list()
            current_view = self.state.get_current_view()
            if current_view != "terminal":
                self._update_chat_header(current_view)
            else:
                self._update_terminal_partner_label()
            return

        if event_type == "ACTIVE_PEER_OFFLINE":
            self._update_terminal_partner_label()
            current_view = self.state.get_current_view()
            if current_view != "terminal":
                self._update_chat_header(current_view)
            return

        if event_type == "CHAT_MSG":
            peer = payload["peer"]
            item = payload["item"]
            # neu dang mo dung tab chat cua peer nay thi ve tin nhan len
            if self.state.get_current_view() == peer:
                self._append_chat_item_widget(item)
                self._scroll_chat_to_bottom()
            return

        if event_type == "FILE_ADD":
            peer = payload["peer"]
            item = payload["item"]
            if self.state.get_current_view() == peer:
                self._append_chat_item_widget(item)
                self._scroll_chat_to_bottom()
            return

        if event_type == "FILE_PROGRESS":
            tid = payload["transfer_id"]
            pct = float(payload["percent"])
            widgets = self._file_card_widgets.get(tid)
            if widgets is not None:
                widgets["bar"].set(max(0.0, min(1.0, pct / 100.0)))
                widgets["pct_lbl"].configure(text=f"{int(round(pct))}%")
            return

        if event_type == "FILE_DONE":
            tid = payload["transfer_id"]
            is_me = bool(payload["is_me"])
            widgets = self._file_card_widgets.get(tid)
            if widgets is not None:
                widgets["bar"].set(1.0)
                widgets["bar"].configure(progress_color=COLOR_ONLINE)
                widgets["pct_lbl"].configure(
                    text="100% • Hoàn tất",
                    text_color=("#16A34A", "#4ADE80"),
                )
                if not is_me:
                    widgets["open_btn"].pack(side="right")
            return

        if event_type == "FILE_ERROR":
            tid = payload["transfer_id"]
            widgets = self._file_card_widgets.get(tid)
            if widgets is not None:
                widgets["bar"].configure(progress_color=COLOR_UNREAD)
                widgets["pct_lbl"].configure(
                    text="Thất bại (đã xóa tệp dở)",
                    text_color=("#DC2626", "#FCA5A5"),
                )
            return

    def _on_close(self) -> None:
        # xu ly khi ng dung tat cua so app (bam nut X hoac go /quit)
        if self._is_closing:
            return
        self._is_closing = True
        try:
            # dung server tcp va ngat toan bo socket an toan
            self.tcp_manager.stop()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        # bat dau vong lap xu ly giao dien tk
        # dc goi tu lanchat.py de mo cua so chinh
        self.root.mainloop()
