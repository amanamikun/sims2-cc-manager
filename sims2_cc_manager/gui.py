"""Desktop Tkinter GUI for Sims 2 CC & Mod Library Manager."""

from __future__ import annotations

import copy
import ctypes
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Dict, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __app_name__, __repo__, __version__
from .archives import detect_extractors, extract_archive
from .models import FileOperationPreview, ScanResult
from .organizer import (
    DEFAULT_CATEGORY_RULES,
    execute_operations,
    preview_batch_rename,
    preview_categorize,
    preview_quarantine_duplicates,
    undo_last_batch,
)
from .reporter import export_html_report, export_markdown_report, format_size
from .scanner import ScanCancelled, scan_downloads
from .updater import ReleaseCheckResult, check_github_release

MAX_LIBRARY_ROWS = 3000

UNDO_HISTORY_FILENAME = ".sims2_cc_manager_undo.json"


def _resource_path(relative_path: str) -> Path:
    """Resolve bundled data paths for both PyInstaller --onefile and source runs."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / relative_path
    return Path(__file__).resolve().parent.parent / relative_path


def _detect_default_sims2_downloads() -> str:
    """Try to find the user's Sims 2 Downloads directory automatically."""
    docs = Path.home() / "Documents" / "EA Games"
    candidates = [
        docs / "The Sims 2" / "Downloads",
        docs / "The Sims 2 Ultimate Collection" / "Downloads",
        docs / "The Sims™ 2 Ultimate Collection" / "Downloads",
        docs / "The Sims 2 Legacy" / "Downloads",
    ]
    for path in candidates:
        if path.is_dir():
            return str(path)
    return ""


class KeywordRulesDialog(tk.Toplevel):
    """Modal dialog allowing users to customize auto-categorization keywords."""

    def __init__(self, parent: tk.Tk, rules: Dict[str, List[str]]) -> None:
        super().__init__(parent)
        self.title("Tùy chỉnh từ khóa phân loại CC")
        self.geometry("680x460")
        self.transient(parent)
        self.grab_set()
        self.result: Optional[Dict[str, List[str]]] = None

        ttk.Label(
            self,
            text="Mỗi dòng theo định dạng: TênThưMục: từ_khóa_1, từ_khóa_2, ...",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.text = tk.Text(self, wrap="word", font=("Consolas", 10))
        self.text.pack(fill="both", expand=True, padx=12, pady=6)

        lines = [f"{cat}: {', '.join(kws)}" for cat, kws in rules.items()]
        self.text.insert("1.0", "\n".join(lines))

        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill="x", padx=12, pady=(4, 12))
        ttk.Button(btn_frame, text="Khôi phục mặc định", command=self._reset_default).pack(side="left")
        ttk.Button(btn_frame, text="Hủy", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btn_frame, text="Lưu quy tắc", command=self._save).pack(side="right")

    def _reset_default(self) -> None:
        self.text.delete("1.0", "end")
        lines = [f"{cat}: {', '.join(kws)}" for cat, kws in DEFAULT_CATEGORY_RULES.items()]
        self.text.insert("1.0", "\n".join(lines))

    def _save(self) -> None:
        parsed: Dict[str, List[str]] = {}
        raw_text = self.text.get("1.0", "end").strip()
        for line in raw_text.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            cat, kw_part = line.split(":", 1)
            cat = cat.strip()
            kws = [k.strip() for k in kw_part.split(",") if k.strip()]
            if cat and kws:
                parsed[cat] = kws
        if not parsed:
            messagebox.showwarning("Quy tắc trống", "Cần ít nhất 1 danh mục hợp lệ.", parent=self)
            return
        self.result = parsed
        self.destroy()


class Sims2CCManagerApp(tk.Tk):
    """Main Tkinter desktop application."""

    def __init__(self, initial_dir: Optional[str] = None) -> None:
        self._set_windows_app_id()
        super().__init__()
        self._enable_hidpi()
        self.title(f"{__app_name__} v{__version__}")
        self._apply_window_icon()
        self.geometry("1260x780")
        self.minsize(1020, 640)

        self.scan_result: Optional[ScanResult] = None
        self.category_rules: Dict[str, List[str]] = copy.deepcopy(DEFAULT_CATEGORY_RULES)
        self.current_previews: List[FileOperationPreview] = []
        self._is_busy = False
        self._cancel_event = threading.Event()
        self._search_after_id: Optional[str] = None

        self.dir_var = tk.StringVar(value=initial_dir or _detect_default_sims2_downloads())
        self.search_var = tk.StringVar()
        self.category_filter_var = tk.StringVar(value="Tất cả")
        self.mesh_priority_var = tk.BooleanVar(value=False)
        self.backup_archive_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Chọn thư mục Downloads của The Sims 2 rồi bấm 'Quét ngay'.")

        self._configure_styles()
        self._build_ui()

    @staticmethod
    def _set_windows_app_id() -> None:
        if sys.platform == "win32":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("amanamikun.Sims2CCManager")

    def _apply_window_icon(self) -> None:
        if sys.platform != "win32":
            return
        ico = _resource_path("assets/app.ico")
        if ico.is_file():
            self.iconbitmap(default=str(ico))

    @staticmethod
    def _enable_hidpi() -> None:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        bg = "#f8fafc"
        card_bg = "#ffffff"
        accent = "#2563eb"
        self.configure(bg=bg)

        style.configure(".", font=("Segoe UI", 9))
        style.configure("TFrame", background=bg)
        style.configure("Card.TFrame", background=card_bg, relief="solid", borderwidth=1)
        style.configure("TLabel", background=bg, foreground="#0f172a")
        style.configure("CardTitle.TLabel", background=card_bg, foreground="#64748b", font=("Segoe UI", 8, "bold"))
        style.configure("CardValue.TLabel", background=card_bg, foreground="#0f172a", font=("Segoe UI", 14, "bold"))
        style.configure("Accent.TButton", background=accent, foreground="#ffffff", font=("Segoe UI", 9, "bold"))
        style.map("Accent.TButton", background=[("active", "#1d4ed8"), ("disabled", "#94a3b8")])
        style.configure("Treeview", rowheight=24, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    def _build_ui(self) -> None:
        # 1. Top Toolbar
        top = ttk.Frame(self, padding=(12, 10, 12, 6))
        top.pack(fill="x")

        ttk.Label(top, text="Thư mục Downloads:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        dir_entry = ttk.Entry(top, textvariable=self.dir_var)
        dir_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ttk.Button(top, text="Chọn thư mục...", command=self._browse_dir).pack(side="left", padx=2)
        self.scan_btn = ttk.Button(top, text="Quét ngay", style="Accent.TButton", command=self._start_scan)
        self.scan_btn.pack(side="left", padx=4)
        self.cancel_btn = ttk.Button(top, text="Dừng quét", command=self._cancel_scan, state="disabled")
        self.cancel_btn.pack(side="left", padx=2)
        ttk.Button(top, text="Xuất HTML", command=self._export_html).pack(side="left", padx=2)
        ttk.Button(top, text="Xuất Markdown", command=self._export_md).pack(side="left", padx=2)
        ttk.Button(top, text="Hoàn tác (Undo)", command=self._undo_last).pack(side="left", padx=(6, 2))
        ttk.Button(top, text="Cập nhật", command=self._check_updates).pack(side="left", padx=(2, 0))

        # 2. Summary KPI Cards
        kpi_frame = ttk.Frame(self, padding=(12, 4, 12, 8))
        kpi_frame.pack(fill="x")
        self.kpi_labels: Dict[str, ttk.Label] = {}
        kpi_specs = [
            ("packages", "Tổng .package"),
            ("duplicates", "Trùng SHA-256"),
            ("similar", "Tên gần giống"),
            ("bad_names", "Lỗi tên file"),
            ("archives", "File nén sót"),
            ("issues", "Thiếu MESH / Xung đột"),
        ]
        for col, (key, title) in enumerate(kpi_specs):
            kpi_frame.columnconfigure(col, weight=1)
            card = ttk.Frame(kpi_frame, style="Card.TFrame", padding=(10, 6))
            card.grid(row=0, column=col, sticky="ew", padx=4)
            ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
            val_lbl = ttk.Label(card, text="0", style="CardValue.TLabel")
            val_lbl.pack(anchor="w", pady=(2, 0))
            self.kpi_labels[key] = val_lbl

        # 3. Main Notebook Tabs
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 6))

        self._build_library_tab()
        self._build_duplicates_tab()
        self._build_organize_tab()
        self._build_diagnostics_tab()

        # 4. Bottom Status Bar
        bottom = ttk.Frame(self, padding=(12, 4, 12, 8))
        bottom.pack(fill="x")
        ttk.Label(bottom, textvariable=self.status_var).pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(bottom, mode="determinate", length=240)
        self.progress.pack(side="right")

    def _make_scrolled_tree(
        self,
        parent: tk.Widget,
        columns: List[tuple],
        selectmode: str = "extended",
    ) -> ttk.Treeview:
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True)

        col_ids = [c[0] for c in columns]
        tree = ttk.Treeview(container, columns=col_ids, show="headings", selectmode=selectmode)
        for col_id, heading, width, anchor in columns:
            tree.heading(col_id, text=heading, command=lambda cid=col_id, t=tree: self._sort_tree(t, cid, False))
            tree.column(col_id, width=width, anchor=anchor, minwidth=60)

        vsb = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(container, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)
        return tree

    def _sort_tree(self, tree: ttk.Treeview, col: str, reverse: bool) -> None:
        rows = [(tree.set(k, col), k) for k in tree.get_children("")]
        rows.sort(key=lambda item: item[0].lower(), reverse=reverse)
        for idx, (_, k) in enumerate(rows):
            tree.move(k, "", idx)
        tree.heading(col, command=lambda: self._sort_tree(tree, col, not reverse))

    # --- Tab 1: Library ---
    def _build_library_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="1. Kho CC (.package)")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Tìm kiếm:").pack(side="left", padx=(0, 6))
        search_entry = ttk.Entry(bar, textvariable=self.search_var, width=38)
        search_entry.pack(side="left", padx=(0, 12))
        self.search_var.trace_add("write", lambda *_: self._schedule_library_refresh())

        ttk.Label(bar, text="Phân loại:").pack(side="left", padx=(0, 6))
        self.cat_combo = ttk.Combobox(
            bar, textvariable=self.category_filter_var, state="readonly", width=20, values=["Tất cả"]
        )
        self.cat_combo.pack(side="left")
        self.cat_combo.bind("<<ComboboxSelected>>", lambda *_: self._refresh_library_table())

        self.library_tree = self._make_scrolled_tree(
            tab,
            [
                ("path", "File (.package)", 360, "w"),
                ("category", "Phân loại", 120, "w"),
                ("role", "Cấu trúc DBPF", 180, "w"),
                ("size", "Dung lượng", 95, "e"),
                ("date", "Ngày thêm", 130, "center"),
                ("sha", "SHA-256", 110, "center"),
                ("clean", "Tên đề xuất", 220, "w"),
            ],
        )

    # --- Tab 2: Duplicates & Similar ---
    def _build_duplicates_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="2. Trùng lặp & Tên gần giống")

        pane = ttk.PanedWindow(tab, orient="vertical")
        pane.pack(fill="both", expand=True)

        # Upper: Exact SHA-256 duplicates
        upper = ttk.Frame(pane, padding=(0, 0, 0, 6))
        pane.add(upper, weight=3)

        u_bar = ttk.Frame(upper)
        u_bar.pack(fill="x", pady=(0, 4))
        ttk.Label(
            u_bar,
            text="Trùng lặp chính xác (cùng mã băm SHA-256 — giữ lại 1 bản gốc):",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        ttk.Button(
            u_bar,
            text="Chuyển các bản trùng vào _Quarantine",
            style="Accent.TButton",
            command=self._quarantine_duplicates,
        ).pack(side="right")

        self.dup_tree = self._make_scrolled_tree(
            upper,
            [
                ("group", "Nhóm", 65, "center"),
                ("action", "Trạng thái", 110, "center"),
                ("path", "Đường dẫn file", 460, "w"),
                ("size", "Dung lượng", 100, "e"),
                ("sha", "SHA-256", 140, "center"),
            ],
        )

        # Lower: Similar filenames
        lower = ttk.Frame(pane, padding=(0, 6, 0, 0))
        pane.add(lower, weight=2)
        ttk.Label(
            lower,
            text="File có tên gần giống nhau (nghi ngờ trùng phiên bản/đổi tên):",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        self.sim_tree = self._make_scrolled_tree(
            lower,
            [
                ("sim", "Độ giống", 80, "center"),
                ("file_a", "File A", 320, "w"),
                ("file_b", "File B", 320, "w"),
                ("reason", "Ghi chú", 300, "w"),
            ],
        )

    # --- Tab 3: Auto-Categorize & Batch Rename ---
    def _build_organize_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="3. Phân loại & Đổi tên hàng loạt")

        ctrl = ttk.Frame(tab)
        ctrl.pack(fill="x", pady=(0, 6))

        ttk.Button(ctrl, text="Xem trước Đổi tên (Xóa ký tự lạ)", command=self._preview_rename).pack(
            side="left", padx=(0, 4)
        )
        ttk.Button(ctrl, text="Xem trước Phân loại thư mục", command=self._preview_categorize).pack(
            side="left", padx=4
        )
        ttk.Button(ctrl, text="Tùy chỉnh từ khóa...", command=self._edit_rules).pack(side="left", padx=4)
        ttk.Checkbutton(
            ctrl, text="Ưu tiên thư mục Mesh/ cho file MESH/M_", variable=self.mesh_priority_var
        ).pack(side="left", padx=10)

        self.apply_ops_btn = ttk.Button(
            ctrl,
            text="Áp dụng danh sách xem trước",
            style="Accent.TButton",
            command=self._apply_previews,
            state="disabled",
        )
        self.apply_ops_btn.pack(side="right")

        self.preview_info_lbl = ttk.Label(
            tab,
            text="Bấm 'Xem trước' để kiểm tra thay đổi trước khi áp dụng. Mọi thao tác đều có thể Hoàn tác (Undo).",
        )
        self.preview_info_lbl.pack(anchor="w", pady=(0, 4))

        self.preview_tree = self._make_scrolled_tree(
            tab,
            [
                ("op", "Thao tác", 100, "center"),
                ("src", "Đường dẫn hiện tại", 380, "w"),
                ("dst", "Đường dẫn mới", 380, "w"),
                ("reason", "Lý do", 260, "w"),
            ],
        )

    # --- Tab 4: Missing Mesh, Conflicts & Archives ---
    def _build_diagnostics_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="4. Thiếu MESH, Xung đột & File nén")

        sub_nb = ttk.Notebook(tab)
        sub_nb.pack(fill="both", expand=True)

        # Sub-tab 4A: Leftover Archives
        arc_tab = ttk.Frame(sub_nb, padding=8)
        sub_nb.add(arc_tab, text="File nén sót lại (.zip / .rar / .7z)")

        tools = detect_extractors()
        avail = ["zipfile (có sẵn)"] + [k for k, v in tools.items() if v]
        arc_bar = ttk.Frame(arc_tab)
        arc_bar.pack(fill="x", pady=(0, 6))
        ttk.Label(arc_bar, text=f"Công cụ giải nén sẵn có: {', '.join(avail)}").pack(side="left")
        ttk.Button(
            arc_bar, text="Giải nén TẤT CẢ", style="Accent.TButton", command=lambda: self._extract_archives(all_items=True)
        ).pack(side="right", padx=(4, 0))
        ttk.Button(
            arc_bar, text="Giải nén mục đã chọn", command=lambda: self._extract_archives(all_items=False)
        ).pack(side="right", padx=4)
        ttk.Checkbutton(
            arc_bar,
            text="Cất file nén gốc vào _Extracted_Archives_Backup",
            variable=self.backup_archive_var,
        ).pack(side="right", padx=10)

        self.archive_tree = self._make_scrolled_tree(
            arc_tab,
            [
                ("path", "Đường dẫn file nén", 460, "w"),
                ("ext", "Định dạng", 90, "center"),
                ("size", "Dung lượng", 110, "e"),
                ("date", "Ngày sửa", 150, "center"),
            ],
        )

        # Sub-tab 4B: Missing Mesh & Corrupt DBPF
        mesh_tab = ttk.Frame(sub_nb, padding=8)
        sub_nb.add(mesh_tab, text="Cảnh báo Thiếu MESH / Lỗi DBPF")

        self.mesh_tree = self._make_scrolled_tree(
            mesh_tab,
            [
                ("sev", "Mức độ", 80, "center"),
                ("path", "File (.package)", 280, "w"),
                ("role", "Cấu trúc DBPF", 170, "w"),
                ("reason", "Lý do nghi ngờ", 330, "w"),
                ("suggestion", "Gợi ý xử lý", 310, "w"),
            ],
        )

        # Sub-tab 4C: DBPF Conflicts
        conf_tab = ttk.Frame(sub_nb, padding=8)
        sub_nb.add(conf_tab, text="Xung đột Mod / CC (DBPF TGI)")

        self.conflict_tree = self._make_scrolled_tree(
            conf_tab,
            [
                ("sev", "Mức độ", 80, "center"),
                ("type", "Loại Resource", 150, "w"),
                ("key", "Resource Key (TGI)", 220, "w"),
                ("count", "Số file", 70, "center"),
                ("files", "Các file bị ghi đè lẫn nhau", 560, "w"),
            ],
        )

    # --- Actions ---
    def _browse_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Chọn thư mục Downloads của The Sims 2")
        if chosen:
            self.dir_var.set(chosen)

    def _set_busy(self, busy: bool, status_text: Optional[str] = None) -> None:
        self._is_busy = busy
        self.scan_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if status_text:
            self.status_var.set(status_text)

    def _start_scan(self) -> None:
        if self._is_busy:
            return
        folder_str = self.dir_var.get().strip()
        if not folder_str:
            messagebox.showwarning("Chưa chọn thư mục", "Vui lòng chọn thư mục Downloads trước khi quét.")
            return
        root = Path(folder_str)
        if not root.is_dir():
            messagebox.showerror("Thư mục không tồn tại", f"Không tìm thấy thư mục:\n{root}")
            return

        self._set_busy(True, "Đang bắt đầu quét...")
        self.progress.configure(value=0, maximum=100)
        self.current_previews = []
        self.apply_ops_btn.configure(state="disabled")
        self._clear_tree(self.preview_tree)

        rules_snapshot = copy.deepcopy(self.category_rules)
        self._cancel_event = threading.Event()
        cancel_event = self._cancel_event

        def _worker() -> None:
            def _progress(curr: int, total: int, msg: str) -> None:
                pct = int((curr / max(total, 1)) * 100)
                self.after(0, lambda: self._update_progress(pct, msg))

            try:
                res = scan_downloads(
                    root,
                    category_rules=rules_snapshot,
                    progress_cb=_progress,
                    cancel_event=cancel_event,
                )
                self.after(0, lambda: self._on_scan_complete(res))
            except ScanCancelled:
                self.after(0, lambda: self._set_busy(False, "Đã dừng quét theo yêu cầu."))
            except Exception as exc:
                self.after(0, lambda: self._on_scan_error(str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _cancel_scan(self) -> None:
        self._cancel_event.set()
        self.status_var.set("Đang dừng quét...")

    def _schedule_library_refresh(self) -> None:
        if self._search_after_id is not None:
            self.after_cancel(self._search_after_id)
        self._search_after_id = self.after(300, self._refresh_library_table)

    def _update_progress(self, pct: int, msg: str) -> None:
        self.progress.configure(value=pct)
        self.status_var.set(msg)

    def _on_scan_error(self, err: str) -> None:
        self._set_busy(False, f"Lỗi khi quét: {err}")
        messagebox.showerror("Lỗi quét thư mục", err)

    def _on_scan_complete(self, result: ScanResult) -> None:
        self.scan_result = result
        self._set_busy(
            False,
            f"Quét hoàn tất {len(result.packages)} file .package ({format_size(result.total_size_bytes)}) "
            f"lúc {result.scanned_at.strftime('%H:%M:%S')} — chỉ đọc toàn bộ {format_size(result.hashed_bytes)} "
            f"để tính SHA-256 (còn lại bỏ qua vì khác kích thước hoặc đã có cache).",
        )
        self.progress.configure(value=100)
        self._refresh_all_views()

    @staticmethod
    def _clear_tree(tree: ttk.Treeview) -> None:
        tree.delete(*tree.get_children())

    def _refresh_all_views(self) -> None:
        res = self.scan_result
        if not res:
            return

        # KPI Cards
        self.kpi_labels["packages"].configure(
            text=f"{len(res.packages)} ({format_size(res.total_size_bytes)})"
        )
        self.kpi_labels["duplicates"].configure(
            text=f"{len(res.duplicates)} ({format_size(res.total_wasted_duplicate_bytes)})"
        )
        self.kpi_labels["similar"].configure(text=str(len(res.similar_pairs)))
        self.kpi_labels["bad_names"].configure(text=str(res.bad_filename_count))
        self.kpi_labels["archives"].configure(text=str(len(res.archives)))
        self.kpi_labels["issues"].configure(text=f"{len(res.mesh_warnings)} / {len(res.conflicts)}")

        # Category filter list
        cats = sorted({p.detected_category for p in res.packages})
        self.cat_combo.configure(values=["Tất cả"] + cats)
        if self.category_filter_var.get() not in ["Tất cả"] + cats:
            self.category_filter_var.set("Tất cả")

        self._refresh_library_table()

        # Duplicates table
        self._clear_tree(self.dup_tree)
        for idx, grp in enumerate(res.duplicates, start=1):
            for pos, pkg in enumerate(grp.files):
                status = "Giữ lại (Gốc)" if pos == 0 else "Bản thừa"
                self.dup_tree.insert(
                    "",
                    "end",
                    values=(f"#{idx}", status, pkg.relative_path, format_size(pkg.size_bytes), pkg.sha256[:12]),
                )

        # Similar filenames table
        self._clear_tree(self.sim_tree)
        for pair in res.similar_pairs:
            self.sim_tree.insert(
                "",
                "end",
                values=(
                    f"{int(pair.similarity * 100)}%",
                    pair.file_a.relative_path,
                    pair.file_b.relative_path,
                    pair.reason,
                ),
            )

        # Archives table
        self._clear_tree(self.archive_tree)
        for idx, arc in enumerate(res.archives):
            self.archive_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    arc.relative_path,
                    arc.extension,
                    format_size(arc.size_bytes),
                    arc.modified_time.strftime("%Y-%m-%d %H:%M"),
                ),
            )

        # Missing mesh warnings table
        self._clear_tree(self.mesh_tree)
        for w in res.mesh_warnings:
            self.mesh_tree.insert(
                "",
                "end",
                values=(
                    w.severity,
                    w.package.relative_path,
                    w.package.dbpf.role_label,
                    w.reason,
                    w.suggestion,
                ),
            )

        # Conflicts table
        self._clear_tree(self.conflict_tree)
        for c in res.conflicts:
            files_joined = " | ".join(p.relative_path for p in c.packages)
            self.conflict_tree.insert(
                "",
                "end",
                values=(
                    c.severity,
                    c.type_name,
                    c.resource_key.short_str(),
                    len(c.packages),
                    files_joined,
                ),
            )

    def _refresh_library_table(self) -> None:
        self._search_after_id = None
        self._clear_tree(self.library_tree)
        if not self.scan_result:
            return
        q = self.search_var.get().strip().lower()
        cat_filter = self.category_filter_var.get()
        shown = 0
        matched = 0

        for pkg in sorted(self.scan_result.packages, key=lambda p: p.relative_path.lower()):
            if cat_filter != "Tất cả" and pkg.detected_category != cat_filter:
                continue
            if q and (
                q not in pkg.relative_path.lower()
                and q not in pkg.detected_category.lower()
                and q not in pkg.dbpf.role_label.lower()
            ):
                continue
            matched += 1
            if shown >= MAX_LIBRARY_ROWS:
                continue
            shown += 1
            self.library_tree.insert(
                "",
                "end",
                values=(
                    pkg.relative_path,
                    pkg.detected_category,
                    pkg.dbpf.role_label,
                    format_size(pkg.size_bytes),
                    pkg.created_time.strftime("%Y-%m-%d %H:%M"),
                    pkg.sha256[:12] if pkg.sha256 else "— (size duy nhất)",
                    pkg.suggested_clean_name or "OK",
                ),
            )
        if matched > shown:
            self.status_var.set(
                f"Đang hiển thị {shown}/{matched} file khớp. Gõ từ khóa hoặc chọn phân loại để lọc; "
                "báo cáo HTML chứa đầy đủ mọi file."
            )

    def _show_previews(self, previews: List[FileOperationPreview], label: str) -> None:
        self.current_previews = previews
        self._clear_tree(self.preview_tree)
        root = self.scan_result.root_dir if self.scan_result else Path(".")

        for op in previews:
            try:
                src_rel = str(op.source.relative_to(root))
            except ValueError:
                src_rel = str(op.source)
            try:
                dst_rel = str(op.destination.relative_to(root))
            except ValueError:
                dst_rel = str(op.destination)
            self.preview_tree.insert("", "end", values=(op.operation, src_rel, dst_rel, op.reason))

        if previews:
            self.preview_info_lbl.configure(
                text=f"{label}: {len(previews)} thay đổi sẵn sàng. Kiểm tra bảng bên dưới rồi bấm 'Áp dụng'."
            )
            self.apply_ops_btn.configure(state="normal")
        else:
            self.preview_info_lbl.configure(text=f"{label}: Không có file nào cần thay đổi.")
            self.apply_ops_btn.configure(state="disabled")

    def _preview_rename(self) -> None:
        if not self.scan_result:
            messagebox.showinfo("Chưa quét", "Hãy quét thư mục trước.")
            return
        previews = preview_batch_rename(self.scan_result.packages)
        self._show_previews(previews, "Xem trước Đổi tên hàng loạt")

    def _preview_categorize(self) -> None:
        if not self.scan_result:
            messagebox.showinfo("Chưa quét", "Hãy quét thư mục trước.")
            return
        previews = preview_categorize(
            self.scan_result.root_dir,
            self.scan_result.packages,
            rules=self.category_rules,
            mesh_priority=self.mesh_priority_var.get(),
        )
        self._show_previews(previews, "Xem trước Tự động phân loại")

    def _edit_rules(self) -> None:
        dlg = KeywordRulesDialog(self, self.category_rules)
        self.wait_window(dlg)
        if dlg.result:
            self.category_rules = dlg.result
            self.status_var.set("Đã cập nhật từ khóa phân loại. Bấm 'Quét ngay' hoặc 'Xem trước Phân loại'.")

    def _apply_previews(self) -> None:
        if not self.scan_result or not self.current_previews:
            return
        confirm = messagebox.askyesno(
            "Xác nhận áp dụng",
            f"Bạn có chắc muốn thực hiện {len(self.current_previews)} thao tác di chuyển/đổi tên?\n"
            "(Bạn luôn có thể bấm 'Hoàn tác (Undo)' để khôi phục.)",
        )
        if not confirm:
            return

        history_file = self.scan_result.root_dir / UNDO_HISTORY_FILENAME
        count, errors = execute_operations(self.current_previews, history_file=history_file)
        msg = f"Đã thực hiện thành công {count} thao tác."
        if errors:
            msg += f"\nCó {len(errors)} lỗi:\n" + "\n".join(errors[:8])
            messagebox.showwarning("Hoàn tất với cảnh báo", msg)
        else:
            messagebox.showinfo("Thành công", msg)

        self.current_previews = []
        self.apply_ops_btn.configure(state="disabled")
        self._start_scan()

    def _quarantine_duplicates(self) -> None:
        if not self.scan_result or not self.scan_result.duplicates:
            messagebox.showinfo("Không có trùng lặp", "Không tìm thấy file trùng lặp SHA-256 nào.")
            return
        previews = preview_quarantine_duplicates(self.scan_result.root_dir, self.scan_result.duplicates)
        if not previews:
            return
        confirm = messagebox.askyesno(
            "Xác nhận cách ly bản trùng",
            f"Di chuyển {len(previews)} file trùng lặp thừa vào thư mục '_Quarantine'?\n"
            f"(Giữ nguyên 1 bản gốc cho mỗi nhóm, tiết kiệm {format_size(self.scan_result.total_wasted_duplicate_bytes)}.)",
        )
        if not confirm:
            return

        history_file = self.scan_result.root_dir / UNDO_HISTORY_FILENAME
        count, errors = execute_operations(previews, history_file=history_file)
        msg = f"Đã chuyển {count} file trùng lặp vào _Quarantine/."
        if errors:
            msg += "\nLỗi:\n" + "\n".join(errors[:8])
            messagebox.showwarning("Hoàn tất với cảnh báo", msg)
        else:
            messagebox.showinfo("Hoàn tất", msg)
        self._start_scan()

    def _undo_last(self) -> None:
        folder_str = self.dir_var.get().strip()
        if not folder_str:
            return
        history_file = Path(folder_str) / UNDO_HISTORY_FILENAME
        if not history_file.exists():
            messagebox.showinfo("Hoàn tác", "Chưa có lịch sử thao tác nào trong thư mục này.")
            return
        if not messagebox.askyesno("Xác nhận hoàn tác", "Khôi phục lại đợt đổi tên / di chuyển gần nhất?"):
            return
        reverted, errors = undo_last_batch(history_file)
        msg = f"Đã hoàn tác {reverted} file."
        if errors:
            msg += "\nCảnh báo:\n" + "\n".join(errors[:8])
            messagebox.showwarning("Hoàn tác", msg)
        else:
            messagebox.showinfo("Hoàn tác thành công", msg)
        self._start_scan()

    def _extract_archives(self, all_items: bool) -> None:
        if not self.scan_result or not self.scan_result.archives:
            messagebox.showinfo("Không có file nén", "Không tìm thấy file .zip/.rar/.7z nào còn sót.")
            return

        if all_items:
            targets = list(self.scan_result.archives)
        else:
            sel = self.archive_tree.selection()
            if not sel:
                messagebox.showinfo("Chưa chọn file", "Hãy chọn ít nhất 1 file nén trong danh sách.")
                return
            targets = [self.scan_result.archives[int(iid)] for iid in sel]

        backup_orig = self.backup_archive_var.get()
        root = self.scan_result.root_dir

        self._set_busy(True, f"Đang giải nén {len(targets)} file...")

        def _worker() -> None:
            ok_count = 0
            logs: List[str] = []
            for idx, arc in enumerate(targets, start=1):
                self.after(0, lambda i=idx, n=arc.name: self._update_progress(int(i / len(targets) * 100), f"Giải nén ({i}/{len(targets)}): {n}"))
                ok, msg = extract_archive(arc, root_dir=root, backup_original=backup_orig)
                if ok:
                    ok_count += 1
                logs.append(f"[{'OK' if ok else 'LỖI'}] {arc.name}: {msg}")

            def _done() -> None:
                self._set_busy(False, f"Giải nén xong {ok_count}/{len(targets)} file.")
                messagebox.showinfo("Kết quả giải nén", "\n".join(logs[:15]))
                self._start_scan()

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _export_html(self) -> None:
        if not self.scan_result:
            messagebox.showinfo("Chưa có dữ liệu", "Hãy quét thư mục trước khi xuất báo cáo.")
            return
        default_name = f"sims2_cc_report_{self.scan_result.scanned_at.strftime('%Y%m%d_%H%M')}.html"
        out = filedialog.asksaveasfilename(
            title="Lưu báo cáo HTML",
            initialfile=default_name,
            defaultextension=".html",
            filetypes=[("HTML Report", "*.html")],
        )
        if not out:
            return
        saved = export_html_report(self.scan_result, Path(out))
        if messagebox.askyesno("Xuất HTML thành công", f"Đã lưu báo cáo tại:\n{saved}\n\nMở trên trình duyệt ngay?"):
            webbrowser.open(saved.as_uri())

    def _export_md(self) -> None:
        if not self.scan_result:
            messagebox.showinfo("Chưa có dữ liệu", "Hãy quét thư mục trước khi xuất báo cáo.")
            return
        default_name = f"sims2_cc_report_{self.scan_result.scanned_at.strftime('%Y%m%d_%H%M')}.md"
        out = filedialog.asksaveasfilename(
            title="Lưu báo cáo Markdown",
            initialfile=default_name,
            defaultextension=".md",
            filetypes=[("Markdown Report", "*.md")],
        )
        if not out:
            return
        saved = export_markdown_report(self.scan_result, Path(out))
        messagebox.showinfo("Xuất Markdown thành công", f"Đã lưu báo cáo tại:\n{saved}")

    def _check_updates(self) -> None:
        self.status_var.set("Đang kiểm tra bản mới trên GitHub...")

        def _worker() -> None:
            try:
                res = check_github_release(__repo__, __version__)
                self.after(0, lambda: self._show_update_result(res))
            except RuntimeError as exc:
                err_msg = str(exc)
                self.after(0, lambda: self._show_update_error(err_msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_update_result(self, res: ReleaseCheckResult) -> None:
        if res.has_update:
            self.status_var.set(f"Có phiên bản mới v{res.latest_version} trên GitHub.")
            target_url = res.exe_download_url or res.release_url
            if messagebox.askyesno(
                "Có bản cập nhật mới",
                f"Phiên bản hiện tại: v{res.current_version}\n"
                f"Phiên bản mới nhất: v{res.latest_version} ({res.release_name})\n\n"
                "Mở trình duyệt để tải file .exe mới nhất từ GitHub?",
            ):
                webbrowser.open(target_url)
        else:
            self.status_var.set(f"Đang dùng bản mới nhất (v{res.current_version}).")
            if messagebox.askyesno(
                "Đã là bản mới nhất",
                f"Bạn đang dùng phiên bản mới nhất (v{res.current_version}).\n\n"
                "Bạn có muốn mở trang GitHub Releases không?",
            ):
                webbrowser.open(res.release_url)

    def _show_update_error(self, err_msg: str) -> None:
        self.status_var.set(f"Kiểm tra cập nhật thất bại: {err_msg}")
        messagebox.showwarning("Không kiểm tra được cập nhật", err_msg)


def launch_gui(initial_dir: Optional[str] = None) -> None:
    app = Sims2CCManagerApp(initial_dir=initial_dir)
    app.mainloop()
