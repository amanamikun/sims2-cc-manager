"""Markdown and interactive HTML report generators for Sims 2 CC & Mod Library Manager."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Dict

from .models import ScanResult


def format_size(size_bytes: int) -> str:
    """Format byte size into a readable string."""
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} GB"


def export_markdown_report(result: ScanResult, output_path: Path) -> Path:
    """Generate a comprehensive Markdown report of the scanned CC library."""
    warning_by_path: Dict[Path, str] = {
        w.package.path: f"[{w.severity}] {w.reason}" for w in result.mesh_warnings
    }

    lines = [
        "# Báo Cáo Kho CC & Mod — The Sims 2",
        "",
        f"- **Thư mục quét:** `{result.root_dir}`",
        f"- **Thời gian quét:** {result.scanned_at.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Tổng số file `.package`:** {len(result.packages)} ({format_size(result.total_size_bytes)})",
        f"- **Nhóm trùng lặp chính xác (SHA-256):** {len(result.duplicates)} (lãng phí {format_size(result.total_wasted_duplicate_bytes)})",
        f"- **Cặp tên gần giống:** {len(result.similar_pairs)}",
        f"- **File lỗi tên (ký tự đặc biệt/khoảng trắng thừa):** {result.bad_filename_count}",
        f"- **File nén còn sót lại (`.zip`/`.rar`/`.7z`):** {len(result.archives)}",
        f"- **Cảnh báo thiếu MESH / file lỗi DBPF:** {len(result.mesh_warnings)}",
        f"- **Xung đột Resource (DBPF TGI):** {len(result.conflicts)}",
        "",
    ]

    if result.archives:
        lines.append("## 1. File nén còn sót lại trong Downloads")
        lines.append("")
        lines.append("| Đường dẫn | Định dạng | Dung lượng | Ngày sửa |")
        lines.append("| :--- | :---: | ---: | :--- |")
        for arc in result.archives:
            lines.append(
                f"| `{arc.relative_path}` | `{arc.extension}` | {format_size(arc.size_bytes)} | "
                f"{arc.modified_time.strftime('%Y-%m-%d %H:%M')} |"
            )
        lines.append("")

    if result.mesh_warnings:
        lines.append("## 2. Cảnh báo thiếu MESH / File lỗi DBPF")
        lines.append("")
        lines.append("| Mức độ | File | Loại DBPF | Lý do | Gợi ý |")
        lines.append("| :---: | :--- | :--- | :--- | :--- |")
        for w in result.mesh_warnings:
            lines.append(
                f"| **{w.severity}** | `{w.package.relative_path}` | {w.package.dbpf.role_label} | "
                f"{w.reason} | {w.suggestion} |"
            )
        lines.append("")

    if result.duplicates:
        lines.append("## 3. File trùng lặp chính xác (SHA-256)")
        lines.append("")
        for idx, grp in enumerate(result.duplicates, start=1):
            lines.append(
                f"### Nhóm #{idx} — `{grp.sha256[:12]}...` ({format_size(grp.size_bytes)} × {len(grp.files)} bản)"
            )
            for f in grp.files:
                lines.append(f"- `{f.relative_path}`")
            lines.append("")

    if result.conflicts:
        lines.append("## 4. Xung đột Mod / CC (Cùng Resource Key DBPF)")
        lines.append("")
        lines.append("| Mức độ | Loại Resource | Resource Key | Các file xung đột |")
        lines.append("| :---: | :--- | :--- | :--- |")
        for c in result.conflicts:
            files_str = "<br>".join(f"`{p.relative_path}`" for p in c.packages)
            lines.append(
                f"| **{c.severity}** | {c.type_name} | `{c.resource_key.short_str()}` | {files_str} |"
            )
        lines.append("")

    lines.append("## 5. Danh sách toàn bộ CC hiện có")
    lines.append("")
    lines.append("| File | Phân loại | Cấu trúc DBPF | Dung lượng | Ngày thêm | MESH Tag | Cảnh báo |")
    lines.append("| :--- | :--- | :--- | ---: | :--- | :---: | :--- |")
    for pkg in sorted(result.packages, key=lambda p: p.relative_path.lower()):
        mesh_flag = "Có" if (pkg.filename_has_mesh_tag or pkg.dbpf.has_mesh) else "Không"
        warn = warning_by_path.get(pkg.path, "OK")
        lines.append(
            f"| `{pkg.relative_path}` | {pkg.detected_category} | {pkg.dbpf.role_label} | "
            f"{format_size(pkg.size_bytes)} | {pkg.created_time.strftime('%Y-%m-%d %H:%M')} | "
            f"{mesh_flag} | {warn} |"
        )
    lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def export_html_report(result: ScanResult, output_path: Path) -> Path:
    """Generate a self-contained, searchable interactive HTML dashboard report."""
    esc = html.escape
    warning_map = {w.package.path: w for w in result.mesh_warnings}
    dup_paths = {f.path for g in result.duplicates for f in g.files}

    # Build archive rows
    archive_rows = []
    for arc in result.archives:
        archive_rows.append(
            f"<tr><td><code>{esc(arc.relative_path)}</code></td>"
            f"<td><span class='badge warn'>{esc(arc.extension)}</span></td>"
            f"<td>{esc(format_size(arc.size_bytes))}</td>"
            f"<td>{arc.modified_time.strftime('%Y-%m-%d %H:%M')}</td></tr>"
        )
    archive_html = (
        "\n".join(archive_rows)
        if archive_rows
        else "<tr><td colspan='4' class='muted'>Không có file nén sót lại. Tuyệt vời!</td></tr>"
    )

    # Build missing mesh warning rows
    warning_rows = []
    for w in result.mesh_warnings:
        cls = "danger" if w.severity == "HIGH" else "warn"
        warning_rows.append(
            f"<tr><td><span class='badge {cls}'>{esc(w.severity)}</span></td>"
            f"<td><code>{esc(w.package.relative_path)}</code></td>"
            f"<td>{esc(w.package.dbpf.role_label)}</td>"
            f"<td>{esc(w.reason)}</td>"
            f"<td>{esc(w.suggestion)}</td></tr>"
        )
    warning_html = (
        "\n".join(warning_rows)
        if warning_rows
        else "<tr><td colspan='5' class='muted'>Không phát hiện file nghi ngờ thiếu MESH hoặc lỗi DBPF.</td></tr>"
    )

    # Build conflict rows
    conflict_rows = []
    for c in result.conflicts:
        cls = "danger" if c.severity == "HIGH" else "warn"
        files_li = "".join(f"<li><code>{esc(p.relative_path)}</code></li>" for p in c.packages)
        conflict_rows.append(
            f"<tr><td><span class='badge {cls}'>{esc(c.severity)}</span></td>"
            f"<td>{esc(c.type_name)}</td>"
            f"<td><code>{esc(c.resource_key.short_str())}</code></td>"
            f"<td><ul class='compact'>{files_li}</ul></td></tr>"
        )
    conflict_html = (
        "\n".join(conflict_rows)
        if conflict_rows
        else "<tr><td colspan='4' class='muted'>Không phát hiện xung đột resource DBPF.</td></tr>"
    )

    # Build full CC inventory rows
    cc_rows = []
    for pkg in sorted(result.packages, key=lambda p: p.relative_path.lower()):
        w = warning_map.get(pkg.path)
        flags = []
        status_filter = "ok"
        if w:
            cls = "danger" if w.severity == "HIGH" else "warn"
            flags.append(f"<span class='badge {cls}' title='{esc(w.reason)}'>Thiếu MESH / Lỗi</span>")
            status_filter = "warning"
        if pkg.path in dup_paths:
            flags.append("<span class='badge warn'>Trùng SHA-256</span>")
            status_filter = "duplicate"
        if pkg.has_bad_filename:
            flags.append("<span class='badge info'>Tên cần dọn</span>")
        if not flags:
            flags.append("<span class='badge ok'>OK</span>")

        mesh_badge = (
            "<span class='badge ok'>Có Mesh</span>"
            if (pkg.dbpf.has_mesh or pkg.filename_has_mesh_tag)
            else "<span class='badge muted-b'>Không</span>"
        )

        cc_rows.append(
            f"<tr data-status='{status_filter}' data-cat='{esc(pkg.detected_category)}'>"
            f"<td><code>{esc(pkg.relative_path)}</code></td>"
            f"<td>{esc(pkg.detected_category)}</td>"
            f"<td>{esc(pkg.dbpf.role_label)}</td>"
            f"<td data-bytes='{pkg.size_bytes}'>{esc(format_size(pkg.size_bytes))}</td>"
            f"<td>{pkg.created_time.strftime('%Y-%m-%d %H:%M')}</td>"
            f"<td>{mesh_badge}</td>"
            f"<td>{' '.join(flags)}</td>"
            f"</tr>"
        )
    cc_html = "\n".join(cc_rows)

    doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Báo Cáo CC &amp; Mod — The Sims 2</title>
<style>
  :root {{
    --bg: #0f172a; --card: #1e293b; --border: #334155;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8;
    --ok: #22c55e; --warn: #f59e0b; --danger: #ef4444; --info: #818cf8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.5; padding: 24px;
  }}
  .container {{ max-width: 1360px; margin: 0 auto; }}
  h1 {{ margin: 0 0 6px; font-size: 1.75rem; color: #f8fafc; }}
  h2 {{ margin: 28px 0 12px; font-size: 1.2rem; color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: 6px; }}
  .meta {{ color: var(--muted); font-size: 0.92rem; margin-bottom: 20px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px; margin-bottom: 22px; }}
  .card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px;
  }}
  .card .label {{ font-size: 0.82rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .card .value {{ font-size: 1.55rem; font-weight: 700; margin-top: 4px; color: #fff; }}
  .card.danger .value {{ color: #fca5a5; }}
  .card.warn .value {{ color: #fcd34d; }}
  .toolbar {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }}
  input[type="search"], select {{
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 8px 12px; font-size: 0.92rem;
  }}
  input[type="search"] {{ flex: 1; min-width: 240px; }}
  .table-wrap {{ overflow-x: auto; background: var(--card); border: 1px solid var(--border); border-radius: 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ background: #162033; color: #cbd5e1; font-weight: 600; position: sticky; top: 0; }}
  tr:hover td {{ background: rgba(56, 189, 248, 0.06); }}
  code {{ font-family: Consolas, "Cascadia Code", monospace; font-size: 0.84rem; color: #bae6fd; word-break: break-all; }}
  .badge {{
    display: inline-block; padding: 2px 8px; border-radius: 999px;
    font-size: 0.76rem; font-weight: 600; white-space: nowrap;
  }}
  .badge.ok {{ background: rgba(34,197,94,0.18); color: #86efac; }}
  .badge.warn {{ background: rgba(245,158,11,0.2); color: #fcd34d; }}
  .badge.danger {{ background: rgba(239,68,68,0.22); color: #fca5a5; }}
  .badge.info {{ background: rgba(129,140,248,0.22); color: #c7d2fe; }}
  .badge.muted-b {{ background: rgba(148,163,184,0.16); color: #cbd5e1; }}
  .muted {{ color: var(--muted); text-align: center; padding: 18px; }}
  ul.compact {{ margin: 0; padding-left: 18px; }}
</style>
</head>
<body>
<div class="container">
  <h1>Sims 2 CC &amp; Mod Library Report</h1>
  <div class="meta">
    Thư mục: <code>{esc(str(result.root_dir))}</code> &bull;
    Quét lúc: {result.scanned_at.strftime('%Y-%m-%d %H:%M:%S')}
  </div>

  <div class="grid">
    <div class="card"><div class="label">Tổng file .package</div><div class="value">{len(result.packages)}</div><div class="meta" style="margin:2px 0 0">{esc(format_size(result.total_size_bytes))}</div></div>
    <div class="card warn"><div class="label">Nhóm trùng SHA-256</div><div class="value">{len(result.duplicates)}</div><div class="meta" style="margin:2px 0 0">Dư {esc(format_size(result.total_wasted_duplicate_bytes))}</div></div>
    <div class="card danger"><div class="label">Nghi ngờ thiếu MESH</div><div class="value">{len(result.mesh_warnings)}</div></div>
    <div class="card warn"><div class="label">File nén sót lại</div><div class="value">{len(result.archives)}</div></div>
    <div class="card danger"><div class="label">Xung đột DBPF</div><div class="value">{len(result.conflicts)}</div></div>
    <div class="card"><div class="label">File cần đổi tên</div><div class="value">{result.bad_filename_count}</div></div>
  </div>

  <h2>1. File nén còn sót lại (.zip / .rar / .7z)</h2>
  <div class="table-wrap">
    <table><thead><tr><th>Đường dẫn</th><th>Định dạng</th><th>Dung lượng</th><th>Ngày sửa</th></tr></thead>
    <tbody>{archive_html}</tbody></table>
  </div>

  <h2>2. Cảnh báo thiếu MESH &amp; Lỗi DBPF</h2>
  <div class="table-wrap">
    <table><thead><tr><th>Mức độ</th><th>File</th><th>Cấu trúc DBPF</th><th>Lý do</th><th>Gợi ý</th></tr></thead>
    <tbody>{warning_html}</tbody></table>
  </div>

  <h2>3. Xung đột Mod / CC (Cùng Resource Key DBPF)</h2>
  <div class="table-wrap">
    <table><thead><tr><th>Mức độ</th><th>Loại Resource</th><th>Resource Key</th><th>Các file xung đột</th></tr></thead>
    <tbody>{conflict_html}</tbody></table>
  </div>

  <h2>4. Toàn bộ kho CC ({len(result.packages)} file)</h2>
  <div class="toolbar">
    <input type="search" id="searchBox" placeholder="Tìm tên file, thư mục, phân loại..." oninput="filterTable()" />
    <select id="statusFilter" onchange="filterTable()">
      <option value="all">Tất cả trạng thái</option>
      <option value="warning">Chỉ file cảnh báo thiếu MESH / lỗi</option>
      <option value="duplicate">Chỉ file trùng SHA-256</option>
    </select>
  </div>
  <div class="table-wrap">
    <table id="ccTable">
      <thead><tr><th>File</th><th>Phân loại</th><th>Cấu trúc DBPF</th><th>Dung lượng</th><th>Ngày thêm</th><th>MESH</th><th>Trạng thái</th></tr></thead>
      <tbody>{cc_html}</tbody>
    </table>
  </div>
</div>
<script>
function filterTable() {{
  const q = document.getElementById('searchBox').value.toLowerCase();
  const st = document.getElementById('statusFilter').value;
  const rows = document.querySelectorAll('#ccTable tbody tr');
  for (const r of rows) {{
    const txt = r.textContent.toLowerCase();
    const rowStatus = r.getAttribute('data-status');
    const matchText = !q || txt.includes(q);
    const matchSt = st === 'all' || rowStatus === st;
    r.style.display = (matchText && matchSt) ? '' : 'none';
  }}
}}
</script>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path
