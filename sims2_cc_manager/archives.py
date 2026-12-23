"""Archive detection and safe extraction (.zip, .rar, .7z) for Sims 2 Downloads."""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .models import ArchiveItem


def detect_extractors() -> Dict[str, Optional[str]]:
    """Detect installed external archive extractors on Windows/Unix."""
    def _find(candidates: List[str]) -> Optional[str]:
        for item in candidates:
            if Path(item).is_file():
                return item
            found = shutil.which(item)
            if found:
                return found
        return None

    return {
        "unrar": _find([
            "UnRAR.exe",
            "unrar",
            r"C:\Program Files\WinRAR\UnRAR.exe",
            r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
        ]),
        "winrar": _find([
            "WinRAR.exe",
            r"C:\Program Files\WinRAR\WinRAR.exe",
            r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
        ]),
        "7z": _find([
            "7z.exe",
            "7z",
            r"C:\Program Files\7-Zip\7z.exe",
            r"C:\Program Files (x86)\7-Zip\7z.exe",
        ]),
        "tar": _find(["tar.exe", "tar"]),
    }


def _safe_extract_zip(archive_path: Path, dest_dir: Path) -> Tuple[bool, str, List[Path]]:
    """Extract a .zip archive with zip-slip path traversal protection."""
    dest_resolved = dest_dir.resolve()
    extracted_files: List[Path] = []

    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.infolist():
            member_path = Path(member.filename)
            # Strip drive letters / absolute paths and block '..' traversal
            if member_path.is_absolute() or ".." in member_path.parts:
                continue
            target = (dest_resolved / member_path).resolve()
            if not str(target).startswith(str(dest_resolved)):
                continue

            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
                extracted_files.append(target)

    return True, f"Đã giải nén {len(extracted_files)} file bằng Python zipfile.", extracted_files


def _run_external(cmd: List[str]) -> Tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True, (proc.stdout or "").strip()
        err = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
        return False, err
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def extract_archive(
    archive: ArchiveItem,
    root_dir: Path,
    backup_original: bool = True,
) -> Tuple[bool, str]:
    """Extract a single .zip, .rar, or .7z archive into a clean folder next to it."""
    dest_dir = archive.path.parent / archive.path.stem
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = archive.extension.lower()
    tools = detect_extractors()

    ok = False
    msg = ""

    if ext == ".zip":
        try:
            ok, msg, _ = _safe_extract_zip(archive.path, dest_dir)
        except (zipfile.BadZipFile, OSError) as exc:
            return False, f"File ZIP bị lỗi: {exc}"

    elif ext == ".rar":
        if tools["unrar"]:
            ok, msg = _run_external([tools["unrar"], "x", "-o+", "-y", str(archive.path), str(dest_dir) + "\\"])
            if ok:
                msg = f"Đã giải nén bằng UnRAR vào {dest_dir.name}/"
        elif tools["7z"]:
            ok, msg = _run_external([tools["7z"], "x", "-y", f"-o{dest_dir}", str(archive.path)])
            if ok:
                msg = f"Đã giải nén bằng 7-Zip vào {dest_dir.name}/"
        elif tools["winrar"]:
            ok, msg = _run_external([tools["winrar"], "x", "-o+", "-y", str(archive.path), str(dest_dir) + "\\"])
            if ok:
                msg = f"Đã giải nén bằng WinRAR vào {dest_dir.name}/"
        else:
            return False, "Không tìm thấy UnRAR / WinRAR / 7-Zip trên máy để giải nén .rar."

    elif ext == ".7z":
        if tools["7z"]:
            ok, msg = _run_external([tools["7z"], "x", "-y", f"-o{dest_dir}", str(archive.path)])
            if ok:
                msg = f"Đã giải nén bằng 7-Zip vào {dest_dir.name}/"
        elif tools["winrar"]:
            ok, msg = _run_external([tools["winrar"], "x", "-o+", "-y", str(archive.path), str(dest_dir) + "\\"])
            if ok:
                msg = f"Đã giải nén bằng WinRAR vào {dest_dir.name}/"
        elif tools["tar"]:
            ok, msg = _run_external([tools["tar"], "-xf", str(archive.path), "-C", str(dest_dir)])
            if ok:
                msg = f"Đã giải nén bằng Windows tar vào {dest_dir.name}/"
        else:
            return False, "Không tìm thấy 7-Zip / WinRAR / tar trên máy để giải nén .7z."
    else:
        return False, f"Định dạng không hỗ trợ: {ext}"

    if ok and backup_original:
        backup_dir = Path(root_dir).resolve() / "_Extracted_Archives_Backup"
        backup_dir.mkdir(parents=True, exist_ok=True)
        dest_backup = backup_dir / archive.path.name
        counter = 1
        while dest_backup.exists():
            dest_backup = backup_dir / f"{archive.path.stem}_{counter}{archive.path.suffix}"
            counter += 1
        try:
            shutil.move(str(archive.path), str(dest_backup))
            msg += f" (Đã cất file nén gốc vào _Extracted_Archives_Backup/{dest_backup.name})"
        except OSError as exc:
            msg += f" (Cảnh báo: không thể di chuyển file nén gốc: {exc})"

    return ok, msg
