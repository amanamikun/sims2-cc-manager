"""Entry point for Sims 2 CC & Mod Library Manager (GUI + optional CLI)."""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path
from typing import Optional

from sims2_cc_manager import __app_name__, __version__
from sims2_cc_manager.reporter import export_html_report, export_markdown_report, format_size
from sims2_cc_manager.scanner import scan_downloads


def run_cli(folder: Path, html_out: Optional[Path], md_out: Optional[Path]) -> int:
    if not folder.is_dir():
        print(f"[ERROR] Thư mục không tồn tại: {folder}")
        return 1

    print(f"Đang quét: {folder} ...")
    res = scan_downloads(folder)
    print(f"- Tổng .package:        {len(res.packages)} ({format_size(res.total_size_bytes)})")
    print(f"- Nhóm trùng SHA-256:   {len(res.duplicates)} (dư {format_size(res.total_wasted_duplicate_bytes)})")
    print(f"- Cặp tên gần giống:    {len(res.similar_pairs)}")
    print(f"- File cần đổi tên:     {res.bad_filename_count}")
    print(f"- File nén sót lại:     {len(res.archives)}")
    print(f"- Cảnh báo thiếu MESH:  {len(res.mesh_warnings)}")
    print(f"- Xung đột DBPF TGI:    {len(res.conflicts)}")

    if html_out:
        saved = export_html_report(res, html_out)
        print(f"Đã xuất báo cáo HTML: {saved}")
    if md_out:
        saved = export_markdown_report(res, md_out)
        print(f"Đã xuất báo cáo Markdown: {saved}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{__app_name__} v{__version__}")
    parser.add_argument("folder", nargs="?", help="Thư mục Downloads của The Sims 2")
    parser.add_argument("--cli", action="store_true", help="Chạy chế độ dòng lệnh thay vì mở giao diện GUI")
    parser.add_argument("--html", type=Path, help="Đường dẫn lưu báo cáo HTML (dùng với --cli)")
    parser.add_argument("--md", type=Path, help="Đường dẫn lưu báo cáo Markdown (dùng với --cli)")
    args = parser.parse_args()

    if args.cli:
        if not args.folder:
            parser.error("Cần truyền đường dẫn thư mục khi dùng --cli")
        return run_cli(Path(args.folder), args.html, args.md)

    from sims2_cc_manager.gui import launch_gui

    try:
        launch_gui(initial_dir=args.folder)
    except Exception:
        tb = traceback.format_exc()
        if getattr(sys, "frozen", False):
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                f"Lỗi khởi chạy — {__app_name__}",
                f"Ứng dụng gặp lỗi không mong muốn:\n\n{tb}",
            )
            root.destroy()
            return 1
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
