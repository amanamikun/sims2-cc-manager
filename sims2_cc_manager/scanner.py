"""Core scanner for Sims 2 Downloads directory.

Handles:
- Recursive discovery of .package files and leftover archives (.zip, .rar, .7z)
- Exact SHA-256 hashing & exact duplicate grouping
- Fuzzy similar-filename detection
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from .analyzer import analyze_conflicts, analyze_missing_meshes
from .dbpf import parse_dbpf
from .models import (
    ArchiveItem,
    DuplicateGroup,
    PackageInfo,
    ScanResult,
    SimilarNamePair,
)
from .organizer import (
    DEFAULT_CATEGORY_RULES,
    clean_filename,
    detect_category,
    has_mesh_keyword,
)

ARCHIVE_EXTENSIONS = {".zip", ".rar", ".7z"}
IGNORED_DIRS = {"_quarantine", "_extracted_archives_backup", ".git", "__pycache__"}

ProgressCallback = Optional[Callable[[int, int, str], None]]

_VERSION_NOISE_RE = re.compile(
    r"(?i)(?:\b(?:v\d+(?:\.\d+)?|copy|fixed|fix|final|edit|new|old|update|updated|recolor|rec)\b|\(\d+\))"
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest using buffered streaming."""
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(131072), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_for_similarity(filename: str) -> str:
    """Normalize a filename stem for fuzzy similarity comparison."""
    stem = Path(filename).stem.lower()
    stem = _VERSION_NOISE_RE.sub(" ", stem)
    stem = _NON_ALNUM_RE.sub(" ", stem).strip()
    return re.sub(r"\s+", " ", stem)


def find_exact_duplicates(packages: List[PackageInfo]) -> List[DuplicateGroup]:
    """Group .package files that share the exact same SHA-256 digest."""
    by_hash: Dict[str, List[PackageInfo]] = defaultdict(list)
    for pkg in packages:
        if pkg.sha256:
            by_hash[pkg.sha256].append(pkg)

    groups: List[DuplicateGroup] = []
    for digest, items in by_hash.items():
        if len(items) > 1:
            # Sort oldest/shortest path first so keeping index 0 is intuitive
            items_sorted = sorted(items, key=lambda p: (len(p.relative_path), p.relative_path.lower()))
            groups.append(
                DuplicateGroup(
                    sha256=digest,
                    size_bytes=items_sorted[0].size_bytes,
                    files=items_sorted,
                )
            )
    groups.sort(key=lambda g: g.wasted_bytes, reverse=True)
    return groups


def find_similar_filenames(
    packages: List[PackageInfo],
    threshold: float = 0.84,
    max_pairs: int = 500,
) -> List[SimilarNamePair]:
    """Detect distinct non-identical files whose names are very similar.

    Uses token bucketing + SequenceMatcher so it scales cleanly to thousands of files.
    """
    normalized: List[Tuple[PackageInfo, str, Set[str]]] = []
    token_buckets: Dict[str, List[int]] = defaultdict(list)

    for idx, pkg in enumerate(packages):
        norm = normalize_for_similarity(pkg.name)
        tokens = {t for t in norm.split() if len(t) >= 3}
        normalized.append((pkg, norm, tokens))
        if tokens:
            for tok in tokens:
                token_buckets[tok].append(idx)
        elif norm:
            token_buckets[norm[:4]].append(idx)

    candidate_pairs: Set[Tuple[int, int]] = set()
    for indices in token_buckets.values():
        # Skip overly generic buckets (e.g. "mesh" or "hair" matching 500 files)
        if len(indices) > 120:
            continue
        for i_pos in range(len(indices)):
            i = indices[i_pos]
            for j_pos in range(i_pos + 1, len(indices)):
                j = indices[j_pos]
                pair = (i, j) if i < j else (j, i)
                candidate_pairs.add(pair)

    results: List[SimilarNamePair] = []
    for i, j in candidate_pairs:
        pkg_a, norm_a, tok_a = normalized[i]
        pkg_b, norm_b, tok_b = normalized[j]

        # Skip exact SHA-256 duplicates (already reported in DuplicateGroup)
        if pkg_a.sha256 and pkg_a.sha256 == pkg_b.sha256:
            continue
        if not norm_a or not norm_b:
            continue

        # Avoid flagging obvious mesh + recolor companion pairs as accidental duplicates
        if pkg_a.filename_has_mesh_tag != pkg_b.filename_has_mesh_tag:
            continue

        if norm_a == norm_b:
            ratio = 0.99
            reason = "Tên gốc sau chuẩn hóa giống hệt nhau (khác phiên bản/ký tự)"
        else:
            ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
            if ratio < threshold:
                continue
            shared = sorted(tok_a & tok_b)
            reason = f"Tên gần giống ({int(ratio * 100)}%)"
            if shared:
                reason += f" — chung từ khóa: {', '.join(shared[:4])}"

        results.append(
            SimilarNamePair(
                file_a=pkg_a,
                file_b=pkg_b,
                similarity=ratio,
                reason=reason,
            )
        )

    results.sort(key=lambda p: p.similarity, reverse=True)
    return results[:max_pairs]


def scan_downloads(
    root_dir: Path,
    category_rules: Optional[Dict[str, List[str]]] = None,
    progress_cb: ProgressCallback = None,
    similarity_threshold: float = 0.84,
) -> ScanResult:
    """Scan a Sims 2 Downloads directory completely and run all analyses."""
    root = Path(root_dir).resolve()
    rules = category_rules if category_rules is not None else DEFAULT_CATEGORY_RULES

    package_paths: List[Path] = []
    archives: List[ArchiveItem] = []
    other_count = 0

    if progress_cb:
        progress_cb(0, 1, "Đang liệt kê file trong thư mục...")

    for dirpath, dirnames, filenames in os.walk(root):
        # Prune internal backup/quarantine folders
        dirnames[:] = [d for d in dirnames if d.lower() not in IGNORED_DIRS]
        cur_dir = Path(dirpath)
        for fname in filenames:
            fpath = cur_dir / fname
            ext = fpath.suffix.lower()
            try:
                rel = str(fpath.relative_to(root))
            except ValueError:
                rel = fname

            if ext == ".package":
                package_paths.append(fpath)
            elif ext in ARCHIVE_EXTENSIONS:
                try:
                    st = fpath.stat()
                    archives.append(
                        ArchiveItem(
                            path=fpath,
                            relative_path=rel,
                            name=fname,
                            extension=ext,
                            size_bytes=st.st_size,
                            modified_time=datetime.fromtimestamp(st.st_mtime),
                        )
                    )
                except OSError:
                    pass
            else:
                other_count += 1

    total = max(len(package_paths), 1)
    packages: List[PackageInfo] = []

    for idx, fpath in enumerate(package_paths, start=1):
        if progress_cb and (idx == 1 or idx % 10 == 0 or idx == len(package_paths)):
            progress_cb(idx, total, f"Đang quét ({idx}/{len(package_paths)}): {fpath.name}")

        try:
            st = fpath.stat()
            size_bytes = st.st_size
            mtime = datetime.fromtimestamp(st.st_mtime)
            ctime = datetime.fromtimestamp(st.st_ctime)
        except OSError:
            continue

        try:
            rel = str(fpath.relative_to(root))
        except ValueError:
            rel = fpath.name

        try:
            sha = compute_sha256(fpath)
        except OSError:
            sha = ""

        dbpf = parse_dbpf(fpath)
        clean_name = clean_filename(fpath.name)
        bad_name = clean_name != fpath.name
        category = detect_category(fpath.name, dbpf, rules)

        packages.append(
            PackageInfo(
                path=fpath,
                relative_path=rel,
                name=fpath.name,
                size_bytes=size_bytes,
                modified_time=mtime,
                created_time=ctime,
                sha256=sha,
                dbpf=dbpf,
                detected_category=category,
                has_bad_filename=bad_name,
                suggested_clean_name=clean_name if bad_name else None,
                filename_has_mesh_tag=has_mesh_keyword(fpath.name),
            )
        )

    if progress_cb:
        progress_cb(total, total, "Đang phân tích trùng lặp, thiếu Mesh và xung đột...")

    duplicates = find_exact_duplicates(packages)
    similar_pairs = find_similar_filenames(packages, threshold=similarity_threshold)
    mesh_warnings = analyze_missing_meshes(packages)
    conflicts = analyze_conflicts(packages)

    return ScanResult(
        root_dir=root,
        scanned_at=datetime.now(),
        packages=packages,
        archives=sorted(archives, key=lambda a: a.relative_path.lower()),
        duplicates=duplicates,
        similar_pairs=similar_pairs,
        mesh_warnings=mesh_warnings,
        conflicts=conflicts,
        other_files_count=other_count,
    )
