"""Auto-categorizer, batch filename sanitizer, safe quarantine, and undo manager."""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .models import DBPFInfo, DuplicateGroup, FileOperationPreview, PackageInfo

# Ordered keyword rules (first matching category wins)
DEFAULT_CATEGORY_RULES: Dict[str, List[str]] = {
    "MMD": ["mmd", "miku", "vocaloid", "tda", "yyb", "pmx", "pmd", "pjsk", "sekai"],
    "Anime": [
        "anime", "genshin", "honkai", "hsr", "starrail", "touhou", "naruto",
        "sailor", "eva", "hololive", "vtuber", "cosplay", "manga", "chibi", "kawaii",
    ],
    "Hair": [
        "hair", "bangs", "ponytail", "twintail", "braid", "bun", "wig", "ahoge",
        "locks", "fringe", "hairstyle", "toc",
    ],
    "Clothes": [
        "clothes", "cloth", "dress", "shirt", "skirt", "pants", "jeans", "jacket",
        "coat", "hoodie", "sweater", "uniform", "outfit", "top", "bottom", "shoe",
        "boots", "socks", "stockings", "lingerie", "swimwear", "kimono", "maid",
        "afbody", "ambody", "tfbody", "cfbody", "efbody", "aftop", "afbottom",
    ],
    "Makeup_Genetics": [
        "makeup", "lipstick", "blush", "eyeshadow", "eyeliner", "eyebrow", "brow",
        "eyes", "eye", "skin", "skintone", "freckles", "lashes", "eyelash", "face",
    ],
    "Accessories": [
        "acc", "accessory", "glasses", "hat", "ribbon", "bow", "earring", "necklace",
        "choker", "wings", "tail", "ears", "headphones", "bag", "bracelet", "ring",
    ],
    "Mesh": ["mesh", "m_"],
    "Recolor": ["recolor", "recolour", "rec_", "_rec", "txtr", "texture", "swatch"],
    "Mods_Hacks": ["mod", "hack", "fix", "override", "default", "noautonomous", "global"],
    "Objects_Build": ["object", "chair", "table", "bed", "wall", "floor", "window", "door", "plant", "decor", "lamp"],
}

# Characters that cause slow loading or path glitches in The Sims 2
_UNSAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")
_MULTI_HYPHEN_RE = re.compile(r"-+")
_MESH_KEYWORD_RE = re.compile(r"(?i)(?:^|[^a-z0-9])(mesh|m_)|(?:^m_[a-z0-9])")


def has_mesh_keyword(filename: str) -> bool:
    """Return True if the filename explicitly carries a MESH or M_ marker."""
    stem = Path(filename).stem
    lower = stem.lower()
    if "mesh" in lower:
        return True
    if lower.startswith("m_") or "_m_" in lower or "-m_" in lower or " m_" in lower:
        return True
    return bool(_MESH_KEYWORD_RE.search(stem))


def clean_filename(filename: str, max_stem_length: int = 80) -> str:
    """Sanitize a .package filename for fast, glitch-free loading in The Sims 2.

    - Converts accented / full-width Unicode characters to ASCII equivalents
    - Replaces spaces and special characters ([](){}~!@#$%^&*+,;='`) with underscores
    - Collapses repeated underscores/hyphens and trims edges
    - Enforces a safe maximum stem length
    """
    path = Path(filename)
    ext = path.suffix.lower() or ".package"
    stem = path.stem

    # Normalize Unicode (e.g., Vietnamese/Japanese fullwidth/accents -> ASCII)
    stem = stem.replace("đ", "d").replace("Đ", "D")
    stem = unicodedata.normalize("NFKD", stem)
    stem = stem.encode("ascii", "ignore").decode("ascii")

    # Replace spaces and special characters with underscores
    stem = _UNSAFE_CHARS_RE.sub("_", stem)
    stem = stem.replace(".", "_")
    stem = _MULTI_UNDERSCORE_RE.sub("_", stem)
    stem = _MULTI_HYPHEN_RE.sub("-", stem)
    stem = stem.strip("_-")

    if not stem:
        stem = "cc_item"

    if len(stem) > max_stem_length:
        stem = stem[:max_stem_length].rstrip("_-")

    return f"{stem}{ext}"


def detect_category(
    filename: str,
    dbpf: Optional[DBPFInfo] = None,
    rules: Optional[Dict[str, List[str]]] = None,
    mesh_priority: bool = False,
) -> str:
    """Classify a .package file into a subfolder using keywords + DBPF hints."""
    active_rules = rules if rules is not None else DEFAULT_CATEGORY_RULES
    lower_name = Path(filename).stem.lower()
    # Tokenized form for short keywords like "m_", "acc", "rec"
    tokens = set(re.split(r"[^a-z0-9]+", lower_name))

    if mesh_priority and has_mesh_keyword(filename):
        return "Mesh"

    for category, keywords in active_rules.items():
        for kw in keywords:
            kw_low = kw.lower().strip()
            if not kw_low:
                continue
            if kw_low.endswith("_") or kw_low.startswith("_"):
                if kw_low in lower_name:
                    return category
            elif len(kw_low) <= 3:
                if kw_low in tokens:
                    return category
            else:
                if kw_low in lower_name:
                    return category

    # Fallback to DBPF structural classification if filename had no known keyword
    if dbpf and dbpf.is_valid_dbpf and not dbpf.is_wrong_game_version:
        if dbpf.has_mod_code and not dbpf.has_cas:
            return "Mods_Hacks"
        if dbpf.has_mesh and not (dbpf.has_recolor or dbpf.has_cas):
            return "Mesh"
        if dbpf.has_recolor and not dbpf.has_mesh:
            return "Recolor"

    return "Uncategorized"


def _unique_destination(dest: Path, reserved: set) -> Path:
    """Return a non-colliding destination path without overwriting existing files."""
    candidate = dest
    counter = 1
    while candidate.resolve() in reserved or (candidate.exists() and candidate.resolve() != dest.resolve()):
        candidate = dest.with_name(f"{dest.stem}_{counter}{dest.suffix}")
        counter += 1
    reserved.add(candidate.resolve())
    return candidate


def preview_batch_rename(packages: Sequence[PackageInfo]) -> List[FileOperationPreview]:
    """Generate a dry-run preview of filename cleanups."""
    previews: List[FileOperationPreview] = []
    reserved = {p.path.resolve() for p in packages}

    for pkg in packages:
        cleaned = clean_filename(pkg.name)
        if cleaned == pkg.name:
            continue
        target = pkg.path.with_name(cleaned)
        # Allow case-only rename on Windows by removing source from reserved temporarily
        reserved.discard(pkg.path.resolve())
        if target.resolve() in reserved or (target.exists() and target.resolve() != pkg.path.resolve()):
            target = _unique_destination(target, reserved)
        else:
            reserved.add(target.resolve())

        previews.append(
            FileOperationPreview(
                source=pkg.path,
                destination=target,
                operation="rename",
                reason="Loại bỏ ký tự đặc biệt / khoảng trắng thừa",
            )
        )
    return previews


def preview_categorize(
    root_dir: Path,
    packages: Sequence[PackageInfo],
    rules: Optional[Dict[str, List[str]]] = None,
    include_uncategorized: bool = False,
    mesh_priority: bool = False,
) -> List[FileOperationPreview]:
    """Generate a dry-run preview for sorting .package files into category subfolders."""
    root = Path(root_dir).resolve()
    previews: List[FileOperationPreview] = []
    reserved = {p.path.resolve() for p in packages}

    for pkg in packages:
        cat = detect_category(pkg.name, pkg.dbpf, rules=rules, mesh_priority=mesh_priority)
        if cat == "Uncategorized" and not include_uncategorized:
            continue

        target_dir = root / cat
        target = target_dir / pkg.name
        if pkg.path.parent.resolve() == target_dir.resolve():
            continue

        reserved.discard(pkg.path.resolve())
        if target.resolve() in reserved or target.exists():
            target = _unique_destination(target, reserved)
        else:
            reserved.add(target.resolve())

        previews.append(
            FileOperationPreview(
                source=pkg.path,
                destination=target,
                operation="categorize",
                reason=f"Phân loại vào thư mục '{cat}'",
            )
        )
    return previews


def preview_quarantine_duplicates(
    root_dir: Path,
    duplicates: Sequence[DuplicateGroup],
) -> List[FileOperationPreview]:
    """Generate a safe preview moving extra duplicate copies to `_Quarantine` (keeps 1 copy)."""
    quarantine_root = Path(root_dir).resolve() / "_Quarantine"
    previews: List[FileOperationPreview] = []
    reserved: set = set()

    for group in duplicates:
        if len(group.files) <= 1:
            continue
        # Keep files[0], quarantine the rest
        keeper = group.files[0]
        for dup in group.files[1:]:
            target = quarantine_root / dup.name
            target = _unique_destination(target, reserved)
            previews.append(
                FileOperationPreview(
                    source=dup.path,
                    destination=target,
                    operation="quarantine",
                    reason=f"Trùng SHA-256 với {keeper.relative_path}",
                )
            )
    return previews


def execute_operations(
    operations: Sequence[FileOperationPreview],
    history_file: Optional[Path] = None,
) -> Tuple[int, List[str]]:
    """Execute planned file moves/renames safely and record an undo batch."""
    executed: List[Dict[str, str]] = []
    errors: List[str] = []

    for op in operations:
        try:
            if not op.source.exists():
                errors.append(f"Không tìm thấy file nguồn: {op.source}")
                continue
            op.destination.parent.mkdir(parents=True, exist_ok=True)

            # Handle Windows case-only rename via temporary intermediate filename
            if (
                op.source.parent.resolve() == op.destination.parent.resolve()
                and op.source.name.lower() == op.destination.name.lower()
                and op.source.name != op.destination.name
            ):
                tmp = op.source.with_name(op.source.name + ".__cc_tmp__")
                op.source.rename(tmp)
                tmp.rename(op.destination)
            else:
                shutil.move(str(op.source), str(op.destination))

            executed.append(
                {
                    "source": str(op.source),
                    "destination": str(op.destination),
                    "operation": op.operation,
                }
            )
        except OSError as exc:
            errors.append(f"Lỗi chuyển {op.source.name}: {exc}")

    if executed and history_file is not None:
        _append_undo_batch(history_file, executed)

    return len(executed), errors


def _append_undo_batch(history_file: Path, entries: List[Dict[str, str]]) -> None:
    batches: List[Dict] = []
    if history_file.exists():
        try:
            batches = json.loads(history_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            batches = []

    batches.append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "entries": entries,
        }
    )
    # Keep last 20 batches
    batches = batches[-20:]
    history_file.write_text(json.dumps(batches, indent=2, ensure_ascii=False), encoding="utf-8")


def undo_last_batch(history_file: Path) -> Tuple[int, List[str]]:
    """Revert the most recent batch of file moves/renames."""
    if not history_file.exists():
        return 0, ["Không có lịch sử thao tác nào để hoàn tác."]

    try:
        batches = json.loads(history_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return 0, [f"Không đọc được lịch sử hoàn tác: {exc}"]

    if not batches:
        return 0, ["Không có lịch sử thao tác nào để hoàn tác."]

    last_batch = batches.pop()
    entries = list(reversed(last_batch.get("entries", [])))
    reverted = 0
    errors: List[str] = []

    for item in entries:
        src = Path(item["source"])
        dst = Path(item["destination"])
        try:
            if not dst.exists():
                errors.append(f"Không tìm thấy file để hoàn tác: {dst}")
                continue
            src.parent.mkdir(parents=True, exist_ok=True)
            if (
                src.parent.resolve() == dst.parent.resolve()
                and src.name.lower() == dst.name.lower()
                and src.name != dst.name
            ):
                tmp = dst.with_name(dst.name + ".__cc_tmp__")
                dst.rename(tmp)
                tmp.rename(src)
            else:
                shutil.move(str(dst), str(src))
            reverted += 1
        except OSError as exc:
            errors.append(f"Lỗi hoàn tác {dst.name}: {exc}")

    history_file.write_text(json.dumps(batches, indent=2, ensure_ascii=False), encoding="utf-8")
    return reverted, errors
