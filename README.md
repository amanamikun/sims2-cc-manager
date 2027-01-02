# Sims 2 CC & Mod Library Manager

Công cụ quản lý kho Custom Content (`.package`), phát hiện file trùng lặp, tự động phân loại, dọn tên file và kiểm tra **thiếu MESH / xung đột DBPF** dành cho **The Sims 2** — viết bằng Python (không cần cài thêm thư viện ngoài, có giao diện Desktop Tkinter trực quan).

## Tính năng chính

### 1. CC & Mod Library Manager (Quản lý kho `.package`)
- **Quét toàn bộ thư mục Downloads** đệ quy, hiển thị dung lượng, ngày thêm, mã băm SHA-256 và cấu trúc DBPF.
- **Phát hiện trùng lặp chính xác (SHA-256)** và hỗ trợ chuyển các bản thừa vào thư mục cách ly `_Quarantine/` (luôn giữ lại 1 bản gốc, không xóa vĩnh viễn đột ngột).
- **Phát hiện file có tên gần giống nhau** (ví dụ bản `v1`/`v2`, bản sửa tên khác ký tự đặc biệt).
- **Tự động phân loại vào thư mục con** theo từ khóa tùy chỉnh (`Hair`, `Clothes`, `MMD`, `Mesh`, `Recolor`, `Anime`, `Makeup_Genetics`, `Accessories`, `Mods_Hacks`, `Objects_Build`) kết hợp nhận diện cấu trúc DBPF.
- **Đổi tên hàng loạt (Batch Rename)** loại bỏ ký tự đặc biệt, dấu tiếng Việt/Unicode và khoảng trắng thừa giúp The Sims 2 load nhanh và tránh kẹt file.
- **An toàn tuyệt đối:** Luôn có **Xem trước (Dry-run)** trước khi áp dụng, tự tránh trùng tên và có nút **Hoàn tác (Undo)**.

### 2. Mod / CC Dependency & Conflict Checker (Báo cáo xung đột & thiếu MESH)
- **Đọc trực tiếp cấu trúc binary DBPF v1.x** của `.package`:
  - Phân biệt file có **3D Mesh** (`GMDC`, `CRES`, `SHPE`, `GMND`), **CAS / Recolor** (`GZPS`, `TXTR`, `TXMT`, `MMAT`), và **Gameplay Mod** (`BHAV`, `OBJD`, `TTAB`, `BCON`).
  - Phát hiện **file lỗi / bị hỏng**, file `.zip`/`.rar`/`.7z` bị đổi nhầm đuôi `.package`, và **file Sims 3/4 (DBPF v2.x)** bỏ nhầm vào Sims 2.
- **Cảnh báo nghi ngờ thiếu MESH**: Kết hợp kiểm tra DBPF (CAS/Recolor không có `GMDC`) + quy tắc tên file `MESH` / `M_` tương ứng để tránh lỗi nhấp nháy xanh dương hoặc tàng hình trong game.
- **Phát hiện xung đột Mod / CC (DBPF TGI)**: Tìm các file `.package` khác nhau cùng ghi đè 1 Resource Key (`BHAV`, `OBJD`, `TTAB`, `GZPS`, `TXTR`,...).
- **Phát hiện & giải nén file nén sót lại** (`.zip`, `.rar`, `.7z`):
  - `.zip`: giải nén trực tiếp bằng Python (có chống Zip-Slip).
  - `.rar` / `.7z`: tự động gọi `UnRAR.exe`, `WinRAR.exe`, `7z.exe` hoặc `tar.exe` có sẵn trên Windows và cất file nén gốc vào `_Extracted_Archives_Backup/`.
- **Xuất báo cáo HTML tương tác** (có ô tìm kiếm & bộ lọc trạng thái) và **báo cáo Markdown (`.md`)**.

## Tải file `.exe` (Không cần cài Python)

Vào mục **[GitHub Releases](https://github.com/amanamikun/sims2-cc-manager/releases/latest)**, tải **`Sims2CCManager.exe`** và nhấp đúp để mở ngay (có icon riêng, không hiện cửa sổ dòng lệnh đen, có nút **Cập nhật** kiểm tra bản mới trực tiếp từ GitHub).

Mỗi khi push code hoặc tạo tag `v*` (ví dụ `v1.0.0`), GitHub Actions (`.github/workflows/build-exe.yml`) tự động chạy test, đóng gói `Sims2CCManager.exe` bằng PyInstaller trên `windows-latest` và đăng lên Releases kèm file checksum `.sha256`.

## Cách chạy từ mã nguồn

### Giao diện Desktop (GUI)
- Nhấp đúp vào `run.bat`, hoặc chạy trong terminal:
```powershell
py main.py
```

### Chế độ dòng lệnh (CLI)
```powershell
py main.py "C:\Users\<User>\Documents\EA Games\The Sims 2\Downloads" --cli --html report.html --md report.md
```

## Chạy kiểm thử tự động
```powershell
py -m unittest discover -s tests -v
```
